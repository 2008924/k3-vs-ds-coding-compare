"""kvstore —— 带 WAL（write-ahead log）的持久化键值存储。

磁盘上每个存储使用一个目录，包含两个文件：

* ``data.json`` —— 全量键值快照（JSON 对象）。
* ``wal.log``   —— JSON Lines 格式的预写日志，每行一条写操作记录。

写入路径：put/delete 先把记录追加到 ``wal.log`` 并 fsync（先写日志），
再更新内存；当日志大小超过 ``wal_threshold`` 时自动压缩为 ``data.json``
快照并清空日志。打开存储时按"快照 + WAL 重放"恢复，保证"日志已写、
数据文件未更新"时崩溃也不丢数据。

值类型：str / int / float / bool（JSON 序列化）。
"""

from __future__ import annotations

import json
import math
import os
import threading
from typing import Any, Callable, Dict, Optional

DATA_FILE = "data.json"
WAL_FILE = "wal.log"
_TMP_SUFFIX = ".tmp"

_ALLOWED_VALUE_TYPES = (str, int, float, bool)


class KVStore:
    """基于快照文件 + WAL 的持久化键值存储。

    Args:
        path: 存储目录；不存在时自动创建。目录内使用 ``data.json``
            （快照）与 ``wal.log``（预写日志）。
        wal_threshold: WAL 超过该字节数后自动触发快照压缩，默认 64 KiB。
        crash_hook: 测试钩子。每次 WAL 追加并 fsync 之后被调用；若它抛出
            异常，即模拟"日志已写、快照未更新"的崩溃场景。调用方应丢弃
            当前实例并重新打开存储以触发恢复。

    Raises:
        TypeError: 键不是字符串，或值不是 str/int/float/bool 时。
        ValueError: float 值为 NaN/Inf 时。
        RuntimeError: 存储关闭后继续操作时。
    """

    def __init__(
        self,
        path: str,
        wal_threshold: int = 64 * 1024,
        crash_hook: Optional[Callable[[], None]] = None,
    ) -> None:
        self.path = os.path.abspath(path)
        os.makedirs(self.path, exist_ok=True)
        self._data_path = os.path.join(self.path, DATA_FILE)
        self._wal_path = os.path.join(self.path, WAL_FILE)
        self._wal_threshold = max(1, int(wal_threshold))
        self._crash_hook = crash_hook
        self._lock = threading.RLock()
        self._closed = False
        self._data: Dict[str, Any] = {}
        self._wal_size = 0

        self._recover()
        self._wal = open(self._wal_path, "a", encoding="utf-8")

    # ------------------------------------------------------------------
    # 公共 API
    # ------------------------------------------------------------------

    def put(self, key: str, value: Any) -> None:
        """写入（或覆盖）``key``。

        Args:
            key: 字符串键。
            value: 值，必须是 str/int/float/bool。
        """
        self._validate_key(key)
        self._validate_value(value)
        with self._lock:
            self._check_open()
            self._append_wal({"op": "put", "key": key, "value": value})
            self._data[key] = value
            self._maybe_compact()

    def get(self, key: str) -> Optional[Any]:
        """读取 ``key`` 对应的值。

        Args:
            key: 字符串键。

        Returns:
            键对应的值；键不存在时返回 None。
        """
        self._validate_key(key)
        with self._lock:
            self._check_open()
            return self._data.get(key)

    def delete(self, key: str) -> None:
        """删除 ``key``；键不存在时静默忽略。

        Args:
            key: 字符串键。
        """
        self._validate_key(key)
        with self._lock:
            self._check_open()
            self._append_wal({"op": "delete", "key": key})
            self._data.pop(key, None)
            self._maybe_compact()

    def scan(self, prefix: str = "") -> Dict[str, Any]:
        """返回所有键以 ``prefix`` 开头的条目。

        Args:
            prefix: 前缀字符串，空字符串匹配全部键。

        Returns:
            匹配条目的 dict，键按字典序排序。
        """
        if not isinstance(prefix, str):
            raise TypeError("prefix must be a string")
        with self._lock:
            self._check_open()
            return {
                k: self._data[k] for k in sorted(self._data) if k.startswith(prefix)
            }

    def compact(self) -> None:
        """手动触发一次快照压缩：原子写快照并清空 WAL。"""
        with self._lock:
            self._check_open()
            self._compact()

    def close(self) -> None:
        """刷新并关闭底层文件。关闭后任何操作都会抛出 RuntimeError。"""
        with self._lock:
            if self._closed:
                return
            self._wal.flush()
            os.fsync(self._wal.fileno())
            self._wal.close()
            self._closed = True

    def __len__(self) -> int:
        with self._lock:
            self._check_open()
            return len(self._data)

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        with self._lock:
            self._check_open()
            return key in self._data

    def __enter__(self) -> "KVStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.close()
        return False

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------

    def _recover(self) -> None:
        """加载快照并按顺序重放 WAL，重建内存状态。"""
        if os.path.exists(self._data_path):
            with open(self._data_path, "r", encoding="utf-8") as f:
                self._data = json.load(f)
        if os.path.exists(self._wal_path):
            with open(self._wal_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        # WAL 尾部半行（torn write）：忽略其后所有内容
                        break
                    self._apply(record)
            self._wal_size = os.path.getsize(self._wal_path)

    def _apply(self, record: Dict[str, Any]) -> None:
        op = record.get("op")
        if op == "put":
            self._data[record["key"]] = record["value"]
        elif op == "delete":
            self._data.pop(record["key"], None)

    def _append_wal(self, record: Dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        self._wal.write(line)
        self._wal.flush()
        os.fsync(self._wal.fileno())
        self._wal_size += len(line.encode("utf-8"))
        if self._crash_hook is not None:
            # 测试钩子：模拟"日志已写、数据文件未更新"时崩溃
            self._crash_hook()

    def _maybe_compact(self) -> None:
        if self._wal_size >= self._wal_threshold:
            self._compact()

    def _compact(self) -> None:
        # 1) 原子写快照：先写临时文件，再 os.replace 到 data.json。
        tmp_path = self._data_path + _TMP_SUFFIX
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, self._data_path)
        # 2) 快照已持久化，安全清空 WAL；即使崩溃发生在两步之间，
        #    重放旧 WAL 也是幂等的（put 覆盖、delete 删除）。
        self._wal.seek(0)
        self._wal.truncate()
        self._wal.flush()
        os.fsync(self._wal.fileno())
        self._wal_size = 0

    def _validate_key(self, key: Any) -> None:
        if not isinstance(key, str):
            raise TypeError(
                "key must be a string, got %r" % type(key).__name__
            )

    def _validate_value(self, value: Any) -> None:
        if not isinstance(value, _ALLOWED_VALUE_TYPES):
            raise TypeError(
                "value must be a string or number (str/int/float/bool), "
                "got %r" % type(value).__name__
            )
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("float value must be finite (no NaN/Inf)")

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("KVStore is closed")
