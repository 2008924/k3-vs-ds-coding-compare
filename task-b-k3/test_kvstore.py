# -*- coding: utf-8 -*-
"""kvstore 单元测试：基本操作、持久化、WAL、崩溃恢复、快照压缩、JSON 序列化。"""

import json
import os

import pytest

from kvstore import KVStore


@pytest.fixture()
def store(tmp_path):
    """提供一个基于临时目录的 KVStore，测试结束后关闭。"""
    s = KVStore(str(tmp_path))
    yield s
    s.close()


# ---------- 基本操作 ----------

def test_put_get_string(store):
    store.put("name", "alice")
    assert store.get("name") == "alice"


def test_put_get_number(store):
    store.put("count", 42)
    store.put("pi", 3.14)
    assert store.get("count") == 42
    assert store.get("pi") == pytest.approx(3.14)


def test_get_missing_key_returns_none(store):
    assert store.get("nope") is None


def test_put_overwrite(store):
    store.put("k", "v1")
    store.put("k", "v2")
    assert store.get("k") == "v2"


def test_delete(store):
    store.put("k", "v")
    store.delete("k")
    assert store.get("k") is None


def test_delete_missing_key_is_idempotent(store):
    store.delete("never-existed")  # 不应抛异常


def test_scan_prefix(store):
    store.put("user:1", "a")
    store.put("user:2", "b")
    store.put("order:1", "x")
    assert store.scan("user:") == [("user:1", "a"), ("user:2", "b")]


def test_scan_empty_prefix_returns_all_sorted(store):
    store.put("b", 2)
    store.put("a", 1)
    assert store.scan("") == [("a", 1), ("b", 2)]


def test_scan_no_match(store):
    store.put("a", 1)
    assert store.scan("zzz") == []


# ---------- 持久化：重启不丢数据 ----------

def test_persistence_across_reopen(tmp_path):
    s = KVStore(str(tmp_path))
    s.put("name", "alice")
    s.put("count", 42)
    s.close()

    s2 = KVStore(str(tmp_path))
    assert s2.get("name") == "alice"
    assert s2.get("count") == 42
    s2.close()


def test_persistence_delete_replayed(tmp_path):
    s = KVStore(str(tmp_path))
    s.put("k", "v")
    s.delete("k")
    s.close()

    s2 = KVStore(str(tmp_path))
    assert s2.get("k") is None
    s2.close()


# ---------- WAL 追加顺序 ----------

def test_wal_append_order(tmp_path):
    s = KVStore(str(tmp_path))
    s.put("a", 1)
    s.put("b", 2)
    s.delete("a")
    s.close()

    wal_path = os.path.join(str(tmp_path), "kvstore.wal")
    with open(wal_path, "r", encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]

    assert [r["op"] for r in records] == ["put", "put", "delete"]
    assert records[0]["key"] == "a" and records[0]["value"] == 1
    assert records[1]["key"] == "b" and records[1]["value"] == 2
    assert records[2]["key"] == "a"


# ---------- 崩溃恢复 ----------

def test_crash_after_wal_before_apply_recovers(tmp_path):
    """模拟：WAL 已落盘、内存状态尚未应用即崩溃；重开后日志重放，数据完整。"""
    s = KVStore(str(tmp_path))
    s.put("stable", "old")

    def boom():
        raise RuntimeError("simulated crash")

    s._crash_hook = boom  # 测试钩子：WAL 写入后、状态应用前触发
    with pytest.raises(RuntimeError):
        s.put("pending", "new")
    s._crash_hook = None
    # 模拟进程崩溃：不调用 close()，直接丢弃实例
    del s

    s2 = KVStore(str(tmp_path))
    assert s2.get("stable") == "old"
    assert s2.get("pending") == "new"  # WAL 重放恢复
    s2.close()


def test_crash_recovery_with_truncated_wal_tail(tmp_path):
    """模拟崩溃导致 WAL 最后一行写了一半：恢复时忽略坏行，不抛异常。"""
    s = KVStore(str(tmp_path))
    s.put("a", 1)
    s.close()

    wal_path = os.path.join(str(tmp_path), "kvstore.wal")
    with open(wal_path, "a", encoding="utf-8") as f:
        f.write('{"op": "put", "key": "b", "val')  # 截断的半行

    s2 = KVStore(str(tmp_path))
    assert s2.get("a") == 1
    s2.close()


# ---------- 快照压缩 ----------

def test_compaction_snapshot_and_wal_cleared(tmp_path):
    s = KVStore(str(tmp_path), wal_threshold_bytes=200)
    for i in range(20):
        s.put(f"key:{i}", f"value-{i}")
    s.close()

    wal_path = os.path.join(str(tmp_path), "kvstore.wal")
    snap_path = os.path.join(str(tmp_path), "kvstore.snapshot")
    assert os.path.exists(snap_path)
    assert os.path.getsize(wal_path) < 200  # 日志已被清空/重写

    # 快照压缩后重开，数据仍完整
    s2 = KVStore(str(tmp_path))
    for i in range(20):
        assert s2.get(f"key:{i}") == f"value-{i}"
    s2.close()


def test_compaction_preserves_deletes(tmp_path):
    s = KVStore(str(tmp_path), wal_threshold_bytes=100)
    s.put("dead", "x")
    s.delete("dead")
    for i in range(10):
        s.put(f"k{i}", i)
    s.close()

    s2 = KVStore(str(tmp_path))
    assert s2.get("dead") is None
    assert s2.get("k0") == 0
    s2.close()


# ---------- JSON 值序列化 ----------

def test_json_value_types(tmp_path):
    s = KVStore(str(tmp_path))
    s.put("s", "hello 中文")
    s.put("i", 7)
    s.put("f", 2.5)
    s.close()

    s2 = KVStore(str(tmp_path))
    assert s2.get("s") == "hello 中文"
    assert isinstance(s2.get("i"), int) and s2.get("i") == 7
    assert isinstance(s2.get("f"), float) and s2.get("f") == 2.5
    s2.close()


def test_value_type_preserved_after_compaction(tmp_path):
    s = KVStore(str(tmp_path), wal_threshold_bytes=50)
    s.put("n", 123)
    for i in range(10):  # 触发压缩
        s.put(f"pad{i}", "x" * 20)
    s.close()

    s2 = KVStore(str(tmp_path))
    assert s2.get("n") == 123 and isinstance(s2.get("n"), int)
    s2.close()
