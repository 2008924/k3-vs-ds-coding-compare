"""kvstore 的单元测试。

运行方式：
    python -m pytest test_kvstore.py -v

覆盖：基本 put/get/delete/scan、持久化重启、WAL 追加顺序、
崩溃恢复（模拟写入中断）、快照压缩、JSON 值序列化。
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import kvstore  # noqa: E402

DATA_FILE = "data.json"
WAL_FILE = "wal.log"


# ---------------------------------------------------------------- 基本操作

def test_put_get_delete_basic(tmp_path):
    store = kvstore.KVStore(str(tmp_path))
    store.put("name", "alice")
    store.put("age", 30)
    assert store.get("name") == "alice"
    assert store.get("age") == 30
    assert store.get("missing") is None
    store.delete("name")
    assert store.get("name") is None
    store.delete("missing")  # 删除不存在的键是静默 no-op
    store.close()


def test_scan_prefix(tmp_path):
    store = kvstore.KVStore(str(tmp_path))
    store.put("user:1", "a")
    store.put("user:2", "b")
    store.put("post:1", "c")
    assert store.scan("user:") == {"user:1": "a", "user:2": "b"}
    assert store.scan("") == {"post:1": "c", "user:1": "a", "user:2": "b"}
    assert store.scan("nope") == {}
    store.close()


def test_value_and_key_type_validation(tmp_path):
    store = kvstore.KVStore(str(tmp_path))
    with pytest.raises(TypeError):
        store.put("bad", ["not", "allowed"])
    with pytest.raises(TypeError):
        store.put("bad", {"nested": 1})
    with pytest.raises(TypeError):
        store.put(123, "key must be a string")
    store.close()


def test_operations_after_close_raise(tmp_path):
    store = kvstore.KVStore(str(tmp_path))
    store.put("a", 1)
    store.close()
    with pytest.raises(RuntimeError):
        store.put("b", 2)
    with pytest.raises(RuntimeError):
        store.get("a")


def test_context_manager(tmp_path):
    with kvstore.KVStore(str(tmp_path)) as store:
        store.put("a", 1)
    with kvstore.KVStore(str(tmp_path)) as store:
        assert store.get("a") == 1


# ---------------------------------------------------------------- 持久化

def test_persistence_across_restart(tmp_path):
    path = str(tmp_path)
    store = kvstore.KVStore(path)
    store.put("a", 1)
    store.put("b", "two")
    store.put("c", 3.5)
    store.close()

    store2 = kvstore.KVStore(path)  # 模拟进程重启
    assert store2.get("a") == 1
    assert store2.get("b") == "two"
    assert store2.get("c") == 3.5
    assert store2.scan("") == {"a": 1, "b": "two", "c": 3.5}
    store2.delete("a")
    store2.close()

    store3 = kvstore.KVStore(path)
    assert store3.get("a") is None
    assert store3.get("b") == "two"
    store3.close()


# ---------------------------------------------------------------- WAL 顺序

def test_wal_append_order(tmp_path):
    path = str(tmp_path)
    store = kvstore.KVStore(path, wal_threshold=10 ** 9)  # 阈值极大，不触发自动压缩
    for i in range(5):
        store.put("k%d" % i, i)
    store.delete("k1")
    store.close()

    with open(os.path.join(path, WAL_FILE), encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    assert [r["op"] for r in records] == ["put", "put", "put", "put", "put", "delete"]
    assert [r["key"] for r in records] == ["k0", "k1", "k2", "k3", "k4", "k1"]
    assert [r["value"] for r in records[:5]] == [0, 1, 2, 3, 4]


# ---------------------------------------------------------------- 崩溃恢复

def test_crash_recovery_after_wal_write(tmp_path):
    """模拟"日志已写、数据文件（快照）未更新"时崩溃：恢复后数据完整。"""
    path = str(tmp_path)
    calls = {"n": 0}

    def crash_hook():
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("simulated crash after WAL append")

    store = kvstore.KVStore(path, crash_hook=crash_hook)
    store.put("a", 1)
    store.put("b", 2)
    store.compact()  # 快照此时为 {a:1, b:2}
    with pytest.raises(RuntimeError):
        store.put("c", 3)  # WAL 已追加，随后"进程崩溃"
    store.close()

    # 数据文件（快照）没有被更新，仍只有 a、b ...
    with open(os.path.join(path, DATA_FILE), encoding="utf-8") as f:
        assert json.load(f) == {"a": 1, "b": 2}
    # ... 而 WAL 中保存了崩溃前未落盘快照的写入。
    with open(os.path.join(path, WAL_FILE), encoding="utf-8") as f:
        wal_records = [json.loads(line) for line in f if line.strip()]
    assert [r["key"] for r in wal_records] == ["c"]

    # 重启后重放 WAL，数据完整。
    store2 = kvstore.KVStore(path)
    assert store2.scan("") == {"a": 1, "b": 2, "c": 3}
    store2.close()


def test_crash_recovery_replays_all_wal_records(tmp_path):
    """崩溃前已有多次写入、且从未压缩（无快照文件）：全部由 WAL 重放恢复。"""
    path = str(tmp_path)
    calls = {"n": 0}

    def crash_hook():
        calls["n"] += 1
        if calls["n"] == 5:
            raise RuntimeError("crash")

    store = kvstore.KVStore(path, crash_hook=crash_hook)
    for i in range(5):
        try:
            store.put("k%d" % i, i)
        except RuntimeError:
            break
    store.close()

    assert not os.path.exists(os.path.join(path, DATA_FILE))  # 从未压缩

    store2 = kvstore.KVStore(path)
    assert store2.scan("") == {"k%d" % i: i for i in range(5)}
    store2.close()


def test_crash_recovery_after_delete_wal_write(tmp_path):
    path = str(tmp_path)
    store = kvstore.KVStore(path)
    store.put("a", 1)
    store.put("b", 2)
    store.compact()
    store.close()

    calls = {"n": 0}

    def crash_hook():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("crash after delete WAL append")

    store2 = kvstore.KVStore(path, crash_hook=crash_hook)
    with pytest.raises(RuntimeError):
        store2.delete("a")
    store2.close()

    store3 = kvstore.KVStore(path)
    assert store3.get("a") is None  # delete 被重放
    assert store3.get("b") == 2
    store3.close()


def test_torn_wal_tail_line_is_ignored(tmp_path):
    """WAL 尾部半行（写入中断留下的残缺 JSON）应被忽略。"""
    path = str(tmp_path)
    store = kvstore.KVStore(path)
    store.put("a", 1)
    store.close()

    with open(os.path.join(path, WAL_FILE), "a", encoding="utf-8") as f:
        f.write('{"op": "put", "key": "b", "valu')

    store2 = kvstore.KVStore(path)
    assert store2.get("a") == 1
    assert store2.get("b") is None
    store2.close()


# ---------------------------------------------------------------- 快照压缩

def test_auto_compaction_when_wal_grows(tmp_path):
    """日志超过阈值后自动压缩：WAL 保持很小，快照包含全部数据。"""
    path = str(tmp_path)
    threshold = 150
    store = kvstore.KVStore(path, wal_threshold=threshold)
    for i in range(50):
        store.put("key%03d" % i, i)
    store.close()

    wal_size = os.path.getsize(os.path.join(path, WAL_FILE))
    assert wal_size < threshold  # 压缩已把日志控制在阈值之下
    assert os.path.exists(os.path.join(path, DATA_FILE))

    store2 = kvstore.KVStore(path)
    assert store2.scan("") == {"key%03d" % i: i for i in range(50)}
    store2.close()


def test_manual_compact_clears_wal(tmp_path):
    path = str(tmp_path)
    store = kvstore.KVStore(path, wal_threshold=10 ** 9)
    for i in range(10):
        store.put("k%d" % i, i)
    assert os.path.getsize(os.path.join(path, WAL_FILE)) > 0

    store.compact()
    assert os.path.getsize(os.path.join(path, WAL_FILE)) == 0
    with open(os.path.join(path, DATA_FILE), encoding="utf-8") as f:
        assert json.load(f) == {"k%d" % i: i for i in range(10)}
    store.close()

    store2 = kvstore.KVStore(path)
    assert store2.scan("") == {"k%d" % i: i for i in range(10)}
    store2.close()


def test_replay_is_idempotent_after_crash_during_compaction(tmp_path):
    """压缩中"快照已写、WAL 未清"时崩溃：重放旧 WAL 是幂等的，数据一致。"""
    path = str(tmp_path)
    store = kvstore.KVStore(path)
    store.put("a", 1)
    store.put("b", 2)
    store.compact()
    # 模拟崩溃窗口：快照已更新，但 WAL 尚未清空（仍含旧记录）
    with open(os.path.join(path, WAL_FILE), "a", encoding="utf-8") as f:
        f.write(json.dumps({"op": "put", "key": "a", "value": 1}) + "\n")
        f.write(json.dumps({"op": "put", "key": "b", "value": 2}) + "\n")
    store.close()

    store2 = kvstore.KVStore(path)
    assert store2.scan("") == {"a": 1, "b": 2}
    store2.close()


# ---------------------------------------------------------------- JSON 序列化

def test_json_value_serialization_preserves_types(tmp_path):
    path = str(tmp_path)
    store = kvstore.KVStore(path)
    store.put("str", "héllo wörld")
    store.put("int", 42)
    store.put("neg", -7)
    store.put("float", 3.14159)
    store.put("bool", True)
    store.compact()
    store.close()

    with open(os.path.join(path, DATA_FILE), encoding="utf-8") as f:
        snapshot = json.load(f)  # 快照是合法 JSON
    assert snapshot["int"] == 42 and isinstance(snapshot["int"], int)
    assert snapshot["float"] == 3.14159 and isinstance(snapshot["float"], float)
    assert snapshot["bool"] is True

    store2 = kvstore.KVStore(path)
    assert store2.get("str") == "héllo wörld"
    assert store2.get("int") == 42 and isinstance(store2.get("int"), int)
    assert store2.get("neg") == -7
    assert store2.get("float") == 3.14159 and isinstance(store2.get("float"), float)
    assert store2.get("bool") is True
    store2.close()
