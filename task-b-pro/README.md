# kvstore

带 WAL（Write-Ahead Log，预写日志）的持久化键值存储库，纯 Python 实现，无第三方依赖。

## 功能

- 基本操作：`put(key, value)`、`get(key)`、`delete(key)`、`scan(prefix)`
- 持久化：数据保存到磁盘，进程重启后数据不丢失
- WAL：每次写操作先追加日志文件并 fsync，崩溃后重放日志恢复
- 崩溃恢复：模拟"日志已写、数据文件未更新"时崩溃，恢复后数据完整
- 快照压缩：日志超过阈值自动压缩为数据快照并清空日志（也可手动 `compact()`）
- 值类型：字符串与数字（str / int / float / bool），JSON 序列化

## 用法

```python
import kvstore

# 创建存储（目录不存在会自动创建，内含 data.json 快照与 wal.log 日志）
store = kvstore.KVStore("data/mystore")

store.put("name", "alice")
store.put("age", 30)
store.put("pi", 3.14)

print(store.get("name"))          # alice
print(store.get("missing"))       # None
print(store.scan("a"))            # {'age': 30}（键按字典序排序）

store.delete("name")
store.close()

# 模拟进程重启：重新打开，数据仍在
store2 = kvstore.KVStore("data/mystore")
print(store2.get("age"))          # 30
store2.close()
```

也支持 `with` 语句，退出时自动关闭：

```python
with kvstore.KVStore("data/mystore") as store:
    store.put("k", 1)
```

### API 一览

| 方法 | 说明 |
| --- | --- |
| `KVStore(path, wal_threshold=65536, crash_hook=None)` | 打开/创建存储。`wal_threshold` 为 WAL 字节阈值，超过即自动压缩；`crash_hook` 为测试钩子（见下） |
| `put(key, value)` | 写入/覆盖；`key` 必须是 str，`value` 必须是 str/int/float/bool，否则抛 `TypeError` |
| `get(key)` | 读取；键不存在返回 `None` |
| `delete(key)` | 删除；键不存在时静默忽略 |
| `scan(prefix="")` | 返回键以 `prefix` 开头的条目 dict（按字典序排序）；空前缀匹配全部 |
| `compact()` | 手动触发快照压缩（写快照并清空日志） |
| `close()` | 刷新并关闭；关闭后继续操作抛 `RuntimeError` |

`crash_hook` 是测试/扩展钩子：每次 WAL 追加并 fsync 之后被调用，若抛出异常即模拟
"日志已写、快照未更新"的崩溃场景，测试据此验证崩溃恢复。

## 设计说明

### 文件布局

每个存储是一个目录，包含两个文件：

- `data.json`：全量键值快照（JSON 对象）。
- `wal.log`：JSON Lines 格式的预写日志，每行一条记录：
  - 写入：`{"op":"put","key":"...","value":...}`
  - 删除：`{"op":"delete","key":"..."}`

### 写入路径（先写日志）

1. `put`/`delete` 先把操作记录追加到 `wal.log` 并 `fsync`（保证落盘）；
2. 再更新内存字典；
3. 若 `wal.log` 大小 ≥ `wal_threshold`，触发压缩：
   - 将内存字典原子写入 `data.json.tmp`，`fsync` 后 `os.replace` 为 `data.json`；
   - 截断清空 `wal.log`。

任何已确认（fsync 完成）的写操作都必然在日志中，因此快照只是加速加载的缓存，
可由"旧快照 + WAL 重放"随时重建。

### 崩溃恢复

打开存储时：

1. 加载 `data.json` 快照（若存在）；
2. 按顺序重放 `wal.log` 中全部记录（put 覆盖、delete 删除）。

三种崩溃窗口都安全：

- **日志已写、快照未更新**：新写入只存在于 WAL，重放即恢复，数据不丢；
- **压缩中"快照已写、WAL 未清"**：重放旧 WAL 是幂等的（put 覆盖、delete 删除），结果一致；
- **WAL 尾部半行（torn write）**：写入中断留下的残缺 JSON 行被忽略，不影响已完整写入的记录。

## 测试

```bash
python -m pytest test_kvstore.py -v
```

15 个用例覆盖：基本 put/get/delete/scan、持久化重启不丢数据、WAL 追加顺序、
崩溃恢复（写日志后/数据文件更新前中断，含 delete 与无快照场景）、
快照压缩（自动阈值触发与手动 `compact()`）、JSON 值序列化与类型保持、
类型校验、torn write 容错、上下文管理器。
