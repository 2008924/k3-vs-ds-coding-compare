# -*- coding: utf-8 -*-
"""kvstore —— 带 WAL 的持久化键值存储。

用法::

    from kvstore import KVStore

    store = KVStore("./data")          # 目录下存放 kvstore.wal 与 kvstore.snapshot
    store.put("name", "alice")         # 先写 WAL，再应用状态
    store.put("count", 42)             # 值支持字符串与数字（JSON 序列化）
    print(store.get("name"))           # -> "alice"
    print(store.scan("na"))            # -> [("name", "alice")]
    store.delete("count")
    store.close()                      # 关闭后可用 KVStore("./data") 重开恢复

设计要点：
- 写操作先追加 JSON 行到 WAL 并 flush + fsync，再应用到内存索引，保证崩溃可重放。
- 启动时先加载快照，再按顺序重放 WAL；WAL 末尾截断的坏行被忽略。
- WAL 超过阈值时触发压缩：内存状态原子写入快照（tmp + os.replace），随后清空 WAL。
- ``_crash_hook`` 为测试钩子：若设置为可调用对象，会在 WAL 落盘后、状态应用前调用，
  用于模拟"日志已写、数据未应用"的崩溃场景。
"""

import json
import os
from typing import Callable, Dict, List, Optional, Tuple, Union

Value = Union[str, int, float]

WAL_FILENAME = "kvstore.wal"
SNAPSHOT_FILENAME = "kvstore.snapshot"
SNAPSHOT_TMP_SUFFIX = ".tmp"
DEFAULT_WAL_THRESHOLD_BYTES = 4 * 1024 * 1024  # 4 MiB


class KVStore:
    """基于 WAL + 快照的持久化键值存储（单进程，无并发控制）。"""

    def __init__(
        self,
        directory: str,
        wal_threshold_bytes: int = DEFAULT_WAL_THRESHOLD_BYTES,
    ) -> None:
        """打开（必要时创建）一个存储目录，并从快照 + WAL 恢复状态。

        Args:
            directory: 存放 kvstore.wal / kvstore.snapshot 的目录。
            wal_threshold_bytes: WAL 超过该字节数时触发快照压缩。

        Raises:
            OSError: 目录无法创建或文件无法读写时抛出。
        """
        self._dir = directory
        self._wal_path = os.path.join(directory, WAL_FILENAME)
        self._snapshot_path = os.path.join(directory, SNAPSHOT_FILENAME)
        self._wal_threshold = wal_threshold_bytes
        self._data: Dict[str, Value] = {}
        self._wal_file = None
        # 测试钩子：WAL 落盘后、状态应用前调用，用于注入崩溃
        self._crash_hook: Optional[Callable[[], None]] = None

        os.makedirs(directory, exist_ok=True)
        self._recover()
        self._wal_file = open(self._wal_path, "a", encoding="utf-8")

    # ---------- 公共 API ----------

    def put(self, key: str, value: Value) -> None:
        """写入键值。先追加 WAL（flush + fsync），再更新内存索引。

        Args:
            key: 键，字符串。
            value: 值，字符串或数字（int/float），JSON 序列化。

        Raises:
            TypeError: key 非字符串或 value 类型不受支持时抛出。
        """
        if not isinstance(key, str):
            raise TypeError(f"key 必须是字符串，得到 {type(key).__name__}")
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise TypeError(f"value 只支持字符串/数字，得到 {type(value).__name__}")
        self._append_wal({"op": "put", "key": key, "value": value})
        if self._crash_hook is not None:
            self._crash_hook()
        self._data[key] = value
        self._maybe_compact()

    def get(self, key: str) -> Optional[Value]:
        """读取键对应的值；键不存在返回 None。"""
        return self._data.get(key)

    def delete(self, key: str) -> None:
        """删除键；键不存在时幂等不报错。"""
        self._append_wal({"op": "delete", "key": key})
        if self._crash_hook is not None:
            self._crash_hook()
        self._data.pop(key, None)
        self._maybe_compact()

    def scan(self, prefix: str) -> List[Tuple[str, Value]]:
        """按字典序返回所有键以 prefix 开头的 (key, value) 列表。"""
        return sorted(
            (k, v) for k, v in self._data.items() if k.startswith(prefix)
        )

    def close(self) -> None:
        """关闭 WAL 文件句柄。状态已持久化，重开目录即可恢复。"""
        if self._wal_file is not None:
            self._wal_file.close()
            self._wal_file = None

    # ---------- 内部实现 ----------

    def _append_wal(self, record: Dict[str, object]) -> None:
        """向 WAL 追加一条 JSON 行并强制落盘。"""
        assert self._wal_file is not None, "store 已关闭"
        self._wal_file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._wal_file.flush()
        os.fsync(self._wal_file.fileno())

    def _recover(self) -> None:
        """启动恢复：加载快照，再按顺序重放 WAL（忽略末尾坏行）。"""
        if os.path.exists(self._snapshot_path):
            with open(self._snapshot_path, "r", encoding="utf-8") as f:
                self._data = json.load(f)

        if not os.path.exists(self._wal_path):
            return
        with open(self._wal_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    # 崩溃可能导致最后一行只写了一半：忽略，停止重放
                    break
                if record["op"] == "put":
                    self._data[record["key"]] = record["value"]
                elif record["op"] == "delete":
                    self._data.pop(record["key"], None)

    def _maybe_compact(self) -> None:
        """WAL 超过阈值时压缩：原子写快照，随后清空 WAL。"""
        if self._wal_file is None:
            return
        if self._wal_file.tell() < self._wal_threshold:
            return
        self._write_snapshot()
        # 清空 WAL：截断后回到文件开头继续追加
        self._wal_file.seek(0)
        self._wal_file.truncate(0)
        self._wal_file.flush()
        os.fsync(self._wal_file.fileno())

    def _write_snapshot(self) -> None:
        """把当前内存状态原子写入快照文件（tmp + os.replace）。"""
        tmp_path = self._snapshot_path + SNAPSHOT_TMP_SUFFIX
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, self._snapshot_path)

    # ---------- 上下文管理器 ----------

    def __enter__(self) -> "KVStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
