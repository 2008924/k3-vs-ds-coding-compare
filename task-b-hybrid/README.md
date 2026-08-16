# kvstore

带 WAL（write-ahead log）的持久化键值存储 Python 库。单文件实现（`kvstore.py`），
对外唯一入口为 `KVStore`：读操作直接命中内存索引（O(1)）；写操作先追加 WAL 并
`fsync` 落盘，再更新内存索引；WAL 超过阈值时触发快照压缩。

## 用法

```python
import kvstore

# 创建存储并写入数据（上下文管理器自动 close）
with kvstore.KVStore("data") as store:
    store.put("name", "alice")
    store.put("age", 30)
    store.put("city", "beijing")

# 关闭重开：数据从快照 + WAL 恢复，仍然完整
with kvstore.KVStore("data") as store:
    print(store.get("name"))   # alice
    print(store.get("age"))    # 30
    print(store.get("city"))   # beijing
```

基本操作：

| 方法 | 说明 |
| --- | --- |
| `put(key, value)` | 写入；`key` 必须为 `str`，`value` 仅支持 `str`/`int`/`float`/`bool`/`None`，否则抛 `TypeError` |
| `get(key, default=None)` | 读取；key 不存在时返回 `default`（纯内存操作） |
| `delete(key)` | 删除；返回是否实际删除了存在的 key（不存在的 key 返回 `False` 且不写日志） |
| `scan(prefix)` | 返回所有 key 以 `prefix` 开头、按字典序排序的 `(key, value)` 列表；空前缀返回全部 |
| `close()` | flush + fsync + 关闭 WAL 句柄；也支持 `with` 语句自动关闭 |

## 配置参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `data_dir` | （必填） | 数据目录，存放 WAL 与快照文件 |
| `wal_filename` | `"kvstore.wal"` | WAL 日志文件名 |
| `snapshot_filename` | `"kvstore.snapshot.json"` | 快照文件名 |
| `compaction_threshold` | `1048576`（1MB） | WAL 字节数阈值，达到即触发快照压缩 |

## 设计说明

### WAL 格式（JSON Lines）

一行一条记录、`\n` 结尾，追加后立即 `flush + fsync`（保证已写入记录不丢）：

```
{"op": "put", "key": "name", "value": "alice"}
{"op": "put", "key": "age", "value": 30}
{"op": "del", "key": "name"}
```

`op` 为 `"put"` / `"del"`；`put` 额外含 `value`。value 统一以 JSON 表示存储，
加载时 `json.loads` 还原类型（`int`/`float`/`str`/`bool` 各自还原）。

### 写入流程

- `put`：参数校验（key 必须为 `str`，value 必须为 `str/int/float/bool/None`）→
  追加 WAL 并 fsync → 触发 `_after_wal_append_hook` → 更新内存索引 →
  `_maybe_compact()`（检查是否触发压缩）。
- `delete`：key 不存在直接返回 `False` 且不写日志（避免日志膨胀）；存在则
  写 WAL → 更新内存 → 检查压缩。
- `get` / `scan` 为纯内存操作，不触碰磁盘。

### 启动恢复流程（`_load`）

1. 快照文件存在则 `json.load` 全量读入内存索引（解析失败抛 `RuntimeError`）；
2. WAL 逐行重放：`put` → `index[key] = value`，`del` → `index.pop(key, None)`；
   空行跳过；`json.loads` 失败的**最后一行**视为崩溃残留的半截记录，截断丢弃；
   失败行出现在中间则抛 `RuntimeError`（文件损坏）；
3. 重放完成后以追加模式重新打开 WAL，进入正常服务状态。

正确性依据：快照是"某一时刻的全量状态"，WAL 是"快照之后的增量操作序列"，
按"先快照后重放"叠加即得最新状态。半截尾行对应的操作从未完成内存更新，
丢弃该记录语义上等于操作从未生效。

### 快照压缩策略

每次 `put`/`delete` 后通过 `os.fstat` 检查 WAL 当前字节数，`>= compaction_threshold`
时触发压缩：

1. 内存索引全量序列化写入临时文件 `kvstore.snapshot.json.tmp`，flush + fsync；
2. 触发 `_before_snapshot_rename_hook`（测试注入点）；
3. `os.replace(tmp, snapshot)` 原子替换（Windows 与 POSIX 同卷 rename 均原子）；
4. 关闭当前 WAL 句柄，以 `"w"` 模式重开清空，fsync；
5. 目录 fsync（POSIX 保证 rename 元数据落盘；Windows 不支持则跳过）。

关键不变式：**必须先完成快照落盘（含 rename），再清空 WAL**。顺序颠倒会造成
"快照没写成功、日志又没了"的数据丢失窗口。压缩过程中任一步抛异常，WAL 保持
原样，下次启动仍可完整恢复。崩溃残留的 `.tmp` 文件在启动时顺手清理，不影响正确性。

### 崩溃注入钩子（测试用）

| 钩子 | 触发时机 |
| --- | --- |
| `_after_wal_append_hook` | WAL 追加并 fsync 之后、内存更新之前 |
| `_before_snapshot_rename_hook` | 快照临时文件写完、rename 之前 |

两者默认为 `None`，测试中赋值即可在关键路径注入异常模拟崩溃；生产代码路径上
仅多一次 `if hook is not None` 判断。`_before_data_persist_hook` 为早期文档
（PLAN §1）中对第二个注入点的旧命名，实现中作为等价别名保留（后者优先）。

## 已知限制

- 每次写操作同步 `flush + fsync`，写吞吐有限；
- 快照压缩同步阻塞在写路径上；
- 仅支持单进程单线程使用，无并发控制；
- value 仅支持 JSON 标量类型（`str`/`int`/`float`/`bool`/`None`）；
- 数据目录被外部篡改（快照损坏、WAL 中间行损坏）时抛 `RuntimeError` 拒绝启动。
