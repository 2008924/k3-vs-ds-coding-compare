"""kvstore 单元测试：对应 PLAN.md 第 6 节的 14 个用例清单。

每个用例使用独立的临时目录（tempfile.TemporaryDirectory），互不污染。
崩溃场景（用例 8 / 11）通过测试钩子注入异常模拟崩溃，崩溃后不调用
close()，直接丢弃旧对象、用同一数据目录重新实例化验证恢复。
"""

import json
import os
import tempfile
import unittest

import kvstore


class CrashError(Exception):
    """模拟崩溃时注入的异常。"""


class KVStoreTestBase(unittest.TestCase):
    """基类：每个用例独立临时目录 + 统一资源清理。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = self._tmp.name
        self._stores = []
        # addCleanup 后注册先执行：先回收文件句柄，再删临时目录（Windows 下
        # 被占用的文件无法删除）
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._close_all_stores)

    def make_store(self, **kwargs):
        """在独立数据目录上创建一个 KVStore，并登记以便统一关闭。

        注意：崩溃场景（用例 8 / 11）故意不调用 close()，仅由本清理
        钩子在全部断言之后回收文件句柄，不影响恢复语义。
        """
        store = kvstore.KVStore(self.data_dir, **kwargs)
        self._stores.append(store)
        return store

    def _close_all_stores(self):
        for store in self._stores:
            try:
                store.close()
            except Exception:
                pass

    @property
    def wal_path(self):
        return os.path.join(self.data_dir, "kvstore.wal")

    @property
    def snapshot_path(self):
        return os.path.join(self.data_dir, "kvstore.snapshot.json")

    def wal_size(self):
        if os.path.exists(self.wal_path):
            return os.path.getsize(self.wal_path)
        return 0


class TestBasicOps(KVStoreTestBase):
    """用例 1–6：内存基本操作。"""

    def test_put_and_get(self):
        # 用例 1：put 字符串与数字，get 能取回且类型正确（"30" 与 30 区分）
        store = self.make_store()
        store.put("name", "alice")
        store.put("age", 30)
        store.put("score", "30")
        self.assertEqual(store.get("name"), "alice")
        self.assertEqual(store.get("age"), 30)
        self.assertIsInstance(store.get("age"), int)
        self.assertEqual(store.get("score"), "30")
        self.assertIsInstance(store.get("score"), str)
        self.assertNotEqual(store.get("age"), store.get("score"))

    def test_get_missing_key_returns_default(self):
        # 用例 2：get 不存在的 key 返回 None 或自定义 default
        store = self.make_store()
        self.assertIsNone(store.get("missing"))
        self.assertEqual(store.get("missing", "fallback"), "fallback")
        self.assertEqual(store.get("missing", 0), 0)

    def test_overwrite_existing_key(self):
        # 用例 3：同 key 重复 put，get 返回最新值
        store = self.make_store()
        store.put("k", "v1")
        store.put("k", "v2")
        self.assertEqual(store.get("k"), "v2")

    def test_delete_existing_key(self):
        # 用例 4：delete 后 get 返回 default，delete 返回 True
        store = self.make_store()
        store.put("k", "v")
        self.assertTrue(store.delete("k"))
        self.assertIsNone(store.get("k"))
        self.assertEqual(store.get("k", "d"), "d")

    def test_delete_missing_key(self):
        # 用例 5：delete 不存在的 key 返回 False，且 WAL 文件不增长
        store = self.make_store()
        before = self.wal_size()
        self.assertFalse(store.delete("missing"))
        self.assertEqual(self.wal_size(), before)

    def test_scan_prefix(self):
        # 用例 6：scan 只返回匹配项且按字典序排列；空前缀返回全部
        store = self.make_store()
        for k, v in (
            ("apple", 1), ("app", 2), ("banana", 3),
            ("application", 4), ("cherry", 5),
        ):
            store.put(k, v)
        self.assertEqual(
            store.scan("app"),
            [("app", 2), ("apple", 1), ("application", 4)],
        )
        self.assertEqual(
            store.scan(""),
            [("app", 2), ("apple", 1), ("application", 4), ("banana", 3), ("cherry", 5)],
        )
        self.assertEqual(store.scan("zzz"), [])


class TestPersistenceAndRecovery(KVStoreTestBase):
    """用例 7–9、14：持久化与崩溃恢复。"""

    def test_persistence_across_reopen(self):
        # 用例 7：put 若干数据后 close()，重新实例化，数据全部还在
        store = self.make_store()
        store.put("a", 1)
        store.put("b", "two")
        store.put("c", 3.5)
        store.close()

        store2 = self.make_store()
        self.assertEqual(store2.get("a"), 1)
        self.assertEqual(store2.get("b"), "two")
        self.assertEqual(store2.get("c"), 3.5)

    def test_recovery_after_crash_before_apply(self):
        # 用例 8（场景 A）：WAL 已 fsync、内存未更新时崩溃，
        # 重开后该次 put 的数据经 WAL 重放恢复
        store = self.make_store()
        store.put("before", "ok")

        def crash():
            raise CrashError()

        store._after_wal_append_hook = crash
        with self.assertRaises(CrashError):
            store.put("crashy", "value")
        # 不调用 close()：模拟进程崩溃，直接丢弃旧对象

        store2 = self.make_store()
        self.assertEqual(store2.get("before"), "ok")
        self.assertEqual(store2.get("crashy"), "value")

    def test_recovery_with_torn_wal_tail(self):
        # 用例 9（场景 B）：WAL 写了一半（半截行），重开启动成功、
        # 旧数据完整、残缺记录被忽略，且后续可正常 put
        store = self.make_store()
        store.put("good", "data")
        store.close()
        # 绕过公开 API 手工追加一条不含换行的残缺 JSON，模拟写到一半断电
        with open(self.wal_path, "a", encoding="utf-8", newline="\n") as f:
            f.write('{"op": "put", "key": "x')

        store2 = self.make_store()
        self.assertEqual(store2.get("good"), "data")
        self.assertIsNone(store2.get("x"))
        store2.put("after", "works")
        store2.close()

        # 残缺记录已被截断，再次重开仍可完整恢复且可继续读写
        store3 = self.make_store()
        self.assertEqual(store3.get("good"), "data")
        self.assertEqual(store3.get("after"), "works")
        self.assertIsNone(store3.get("x"))

    def test_delete_replay_after_reopen(self):
        # 用例 14：put 后 delete，重开 store，被删的 key 不存在
        # （验证 del 日志重放正确）
        store = self.make_store()
        store.put("temp", "value")
        store.put("keep", "data")
        self.assertTrue(store.delete("temp"))
        store.close()

        store2 = self.make_store()
        self.assertIsNone(store2.get("temp"))
        self.assertEqual(store2.get("keep"), "data")


class TestCompaction(KVStoreTestBase):
    """用例 10–12：快照压缩。"""

    def test_compaction_triggered_by_threshold(self):
        # 用例 10：设小阈值，多次 put 后断言 WAL 被清空（远小于阈值）、
        # 快照文件存在且数据完整
        store = self.make_store(compaction_threshold=100)
        for i in range(20):
            store.put(f"key{i}", f"value{i}")

        self.assertTrue(os.path.exists(self.snapshot_path))
        self.assertLess(self.wal_size(), 100)
        with open(self.snapshot_path, encoding="utf-8") as f:
            snapshot = json.load(f)
        for i in range(20):
            self.assertEqual(snapshot.get(f"key{i}"), f"value{i}")
            self.assertEqual(store.get(f"key{i}"), f"value{i}")

    def test_recovery_after_crash_during_compaction(self):
        # 用例 11（场景 C）：快照 rename 前注入崩溃，重开后数据完整；
        # 残留的 .tmp 文件在启动时被清理
        store = self.make_store(compaction_threshold=100)
        store.put("seed", "value")

        def crash():
            raise CrashError()

        store._before_snapshot_rename_hook = crash

        committed = []
        crash_key = None
        try:
            for i in range(200):
                store.put(f"key{i}", f"value{i}")
                committed.append(f"key{i}")
        except CrashError:
            # 崩溃发生在某次 put 的压缩阶段：该 put 的 WAL 记录已写入
            crash_key = f"key{len(committed)}"
        # 不调用 close()：模拟进程崩溃

        self.assertIsNotNone(crash_key)
        store2 = self.make_store()
        self.assertEqual(store2.get("seed"), "value")
        for k in committed:
            self.assertEqual(store2.get(k), "value" + k[3:])
        # 崩溃时正在写入的那个 key 也已在 WAL 中，重放恢复
        self.assertEqual(store2.get(crash_key), "value" + crash_key[3:])
        # 崩溃点之后的 key 从未写入，不应存在
        self.assertIsNone(store2.get(f"key{len(committed) + 1}"))
        # 残留的 .tmp 文件不影响正确性，且启动时已被清理
        self.assertFalse(os.path.exists(self.snapshot_path + ".tmp"))

    def test_data_survives_compaction_and_reopen(self):
        # 用例 12：压缩发生后重开 store，压缩前写入的所有数据仍在，
        # 且能继续正常读写
        store = self.make_store(compaction_threshold=100)
        for i in range(10):
            store.put(f"key{i}", i)
        self.assertTrue(os.path.exists(self.snapshot_path))
        self.assertLess(self.wal_size(), 100)
        store.close()

        store2 = self.make_store()
        for i in range(10):
            self.assertEqual(store2.get(f"key{i}"), i)
        store2.put("new", "data")
        self.assertEqual(store2.get("new"), "data")


class TestValidation(KVStoreTestBase):
    """用例 13：参数校验。"""

    def test_invalid_value_type_rejected(self):
        # 用例 13：put list/dict 类型的 value 抛 TypeError，且 WAL 不新增记录
        store = self.make_store()
        before = self.wal_size()
        with self.assertRaises(TypeError):
            store.put("bad", [1, 2, 3])
        with self.assertRaises(TypeError):
            store.put("bad2", {"a": 1})
        with self.assertRaises(TypeError):
            store.put(123, "value")  # key 非 str 同样拒绝
        self.assertEqual(self.wal_size(), before)
        store.put("good", "ok")
        self.assertEqual(store.get("good"), "ok")


if __name__ == "__main__":
    unittest.main()
