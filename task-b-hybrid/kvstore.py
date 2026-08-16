"""kvstore: 带 WAL（write-ahead log）的持久化键值存储库。

单文件实现，对外唯一入口是 :class:`KVStore`。
内部按职责划分：内存索引、WAL 管理、快照压缩、崩溃恢复，以及
两个测试注入钩子（_after_wal_append_hook / _before_snapshot_rename_hook）。
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional

__all__ = ["KVStore"]

#: put 允许的 value 类型（JSON 标量）
_ALLOWED_VALUE_TYPES = (str, int, float, bool)


class KVStore:
    """带 WAL 的持久化键值存储。

    所有读操作直接命中内存索引（O(1)）；写操作先追加 WAL 并 fsync，
    再更新内存索引；WAL 超过阈值时触发快照压缩。
    """

    # ---- 测试钩子（类属性，默认为 None，测试时赋值即可注入崩溃） ----
    _after_wal_append_hook = None        # WAL 追加并 fsync 之后、内存更新之前调用
    _before_snapshot_rename_hook = None  # 快照临时文件写完、rename 之前调用
    _before_data_persist_hook = None     # PLAN §1 中的旧命名，等价别名（后者优先）

    def __init__(
        self,
        data_dir: str,
        *,
        wal_filename: str = "kvstore.wal",
        snapshot_filename: str = "kvstore.snapshot.json",
        compaction_threshold: int = 1024 * 1024,  # 日志字节数阈值，默认 1MB
    ) -> None:
        self._data_dir = data_dir
        self._wal_path = os.path.join(data_dir, wal_filename)
        self._snapshot_path = os.path.join(data_dir, snapshot_filename)
        self._compaction_threshold = compaction_threshold
        self._index: dict[str, Any] = {}
        self._wal: Optional[Any] = None
        os.makedirs(data_dir, exist_ok=True)
        self._cleanup_stale_tmp()
        self._load()

    # ------------------------------------------------------------------ #
    # 基本操作
    # ------------------------------------------------------------------ #

    def put(self, key: str, value: str | int | float) -> None:
        """写入 key → value。

        value 仅支持 str/int/float/bool/None，其他类型抛 TypeError。
        流程：参数校验 → 追加 WAL 并 fsync → 更新内存索引 → 检查压缩。
        """
        if not isinstance(key, str):
            raise TypeError(f"key 必须是 str，got {type(key).__name__}")
        if value is not None and not isinstance(value, _ALLOWED_VALUE_TYPES):
            raise TypeError(
                f"value 必须是 str/int/float/bool/None，got {type(value).__name__}"
            )
        self._append_wal("put", key, value)
        self._index[key] = value
        self._maybe_compact()

    def get(self, key: str, default=None):
        """读取；key 不存在时返回 default。纯内存操作。"""
        return self._index.get(key, default)

    def delete(self, key: str) -> bool:
        """删除；返回是否实际删除了存在的 key。

        key 不存在时直接返回 False 且不写日志（避免日志膨胀）。
        """
        if key not in self._index:
            return False
        self._append_wal("del", key)
        self._index.pop(key, None)
        self._maybe_compact()
        return True

    def scan(self, prefix: str) -> list[tuple[str, object]]:
        """返回所有 key 以 prefix 开头、按字典序排序的 (key, value) 列表。

        空前缀返回全部。纯内存操作，结果确定，便于测试断言。
        """
        if not isinstance(prefix, str):
            raise TypeError(f"prefix 必须是 str，got {type(prefix).__name__}")
        return sorted(
            (k, v) for k, v in self._index.items() if k.startswith(prefix)
        )

    # ------------------------------------------------------------------ #
    # 生命周期
    # ------------------------------------------------------------------ #

    def close(self) -> None:
        """flush + fsync + 关闭 WAL 文件句柄。"""
        if self._wal is not None and not self._wal.closed:
            self._wal.flush()
            os.fsync(self._wal.fileno())
            self._wal.close()
            self._wal = None

    def __enter__(self) -> "KVStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ #
    # WAL 管理
    # ------------------------------------------------------------------ #

    def _append_wal(self, op: str, key: str, value=None) -> None:
        """将一条操作记录追加到日志文件，并立即 flush + fsync。"""
        record = {"op": op, "key": key}
        if op == "put":
            record["value"] = value
        line = json.dumps(record, ensure_ascii=False) + "\n"
        self._wal.write(line)
        self._wal.flush()
        os.fsync(self._wal.fileno())
        if self._after_wal_append_hook is not None:
            self._after_wal_append_hook()

    def _replay_wal(self) -> None:
        """启动时逐行读取日志，按顺序重放 put/delete 操作。

        - 空行跳过；
        - json.loads 失败的最后一行视为崩溃残留的半截记录：截断丢弃；
        - json.loads 失败且不是最后一行，说明文件损坏，抛 RuntimeError。
        """
        if not os.path.exists(self._wal_path):
            return
        with open(self._wal_path, "rb") as f:
            raw_lines = f.readlines()
        offset = 0  # 当前行在文件中的字节偏移
        for i, raw in enumerate(raw_lines):
            line = raw.decode("utf-8", errors="replace")
            if line.strip() == "":
                offset += len(raw)
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                if i == len(raw_lines) - 1:
                    # 崩溃残留的半截记录：截断丢弃，语义上该操作从未生效
                    with open(self._wal_path, "r+b") as wf:
                        wf.truncate(offset)
                    break
                raise RuntimeError(
                    f"WAL 文件损坏（第 {i + 1} 行不是合法 JSON）: {self._wal_path}"
                )
            op = record.get("op")
            key = record.get("key")
            if op == "put":
                self._index[key] = record.get("value")
            elif op == "del":
                self._index.pop(key, None)
            else:
                raise RuntimeError(
                    f"WAL 文件损坏（未知 op: {op!r}）: {self._wal_path}"
                )
            offset += len(raw)

    def _truncate_wal(self) -> None:
        """快照完成后清空日志（关闭句柄并以 "w" 模式重开 + fsync）。"""
        self._wal.close()
        self._wal = open(self._wal_path, "w", encoding="utf-8", newline="\n")
        self._wal.flush()
        os.fsync(self._wal.fileno())

    # ------------------------------------------------------------------ #
    # 快照与压缩
    # ------------------------------------------------------------------ #

    def _write_snapshot(self) -> None:
        """将当前内存索引全量序列化写入快照文件。

        先写临时文件并 fsync，触发 _before_snapshot_rename_hook（测试注入点），
        再 os.replace 原子替换，避免快照写一半损坏。
        """
        tmp_path = self._snapshot_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._index, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        hook = self._before_snapshot_rename_hook
        if hook is None:
            hook = self._before_data_persist_hook  # PLAN §1 旧命名别名
        if hook is not None:
            hook()
        os.replace(tmp_path, self._snapshot_path)

    def _compact(self) -> None:
        """压缩：先落快照（含 rename），再清空 WAL。顺序不可颠倒。

        压缩过程中任一步抛异常，WAL 保持原样，下次启动仍可完整恢复。
        """
        self._write_snapshot()
        self._truncate_wal()
        self._fsync_dir()

    def _maybe_compact(self) -> None:
        """每次写操作后检查日志大小，超过阈值则触发快照压缩。"""
        if os.fstat(self._wal.fileno()).st_size >= self._compaction_threshold:
            self._compact()

    def _fsync_dir(self) -> None:
        """对目录执行一次 fsync（POSIX 保证 rename 元数据落盘；Windows 跳过）。"""
        try:
            flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
            fd = os.open(self._data_dir, flags)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass

    # ------------------------------------------------------------------ #
    # 启动恢复
    # ------------------------------------------------------------------ #

    def _load(self) -> None:
        """启动恢复：快照全量读入 + WAL 重放 + 追加模式重开日志。"""
        if os.path.exists(self._snapshot_path):
            try:
                with open(self._snapshot_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (json.JSONDecodeError, OSError) as exc:
                raise RuntimeError(
                    f"快照文件损坏，数据目录无法恢复: {self._snapshot_path}"
                ) from exc
            if not isinstance(data, dict):
                raise RuntimeError(
                    f"快照文件损坏（顶层不是对象）: {self._snapshot_path}"
                )
            self._index = data
        self._replay_wal()
        # 重放完成后以追加模式重新打开 WAL 文件，进入正常服务状态
        self._wal = open(self._wal_path, "a", encoding="utf-8", newline="\n")

    def _cleanup_stale_tmp(self) -> None:
        """启动时顺手清理上次压缩崩溃残留的 .tmp 文件。"""
        tmp_path = self._snapshot_path + ".tmp"
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
