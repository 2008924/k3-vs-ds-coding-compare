# kvstore —— 带 WAL 的持久化键值存储

一个零依赖的 Python 持久化键值存储库：写操作先写 WAL（write-ahead log），崩溃后重放日志恢复，日志过大时压缩为快照。

## 用法

```python
from kvstore import KVStore

# 打开（或创建）存储目录；目录下生成 kvstore.wal 与 kvstore.snapshot
store = KVStore("./data", wal_threshold_bytes=4 * 1024 * 1024)  # 阈值可配，默认 4 MiB

store.put("name", "alice")     # 值支持字符串
store.put("count", 42)         # 值支持数字（int / float，JSON 序列化）

store.get("name")              # -> "alice"
store.get("missing")           # -> None（键不存在返回 None）

store.scan("na")               # -> [("name", "alice")]，按字典序返回前缀匹配的 (key, value)

store.delete("count")          # 删除；键不存在时幂等不报错

store.close()                  # 关闭；之后 KVStore("./data") 重开即可恢复全部数据
```

也支持上下文管理器：`with KVStore("./data") as store: ...`。

## API

| 方法 | 说明 |
| --- | --- |
| `KVStore(directory, wal_threshold_bytes=4MiB)` | 打开存储目录并恢复（快照 + WAL 重放） |
| `put(key, value)` | 写入键值（value 为 str / int / float） |
| `get(key)` | 读取值；不存在返回 `None` |
| `delete(key)` | 删除键，幂等 |
| `scan(prefix)` | 按字典序返回前缀匹配的 `(key, value)` 列表 |
| `close()` | 关闭文件句柄 |

## 设计说明

### 文件布局

- `kvstore.wal`：追加式日志，每行一条 JSON 记录，如 `{"op": "put", "key": "k", "value": 1}` 或 `{"op": "delete", "key": "k"}`。
- `kvstore.snapshot`：压缩后的全量数据快照（单个 JSON 对象）。

### 写路径（WAL）

`put` / `delete` 的执行顺序：

1. 把操作记录追加到 `kvstore.wal`，`flush()` + `os.fsync()` 强制落盘；
2. 应用到内存索引（dict）；
3. 检查 WAL 大小，超过阈值则触发快照压缩。

因为日志先于状态落盘，进程在任意时刻崩溃都不会丢失已确认的写入——重开时重放 WAL 即可恢复。

### 崩溃恢复

启动时 `_recover()`：

1. 若存在 `kvstore.snapshot`，先加载快照作为基础状态；
2. 按行顺序重放 `kvstore.wal` 中的 put/delete 记录；
3. 若 WAL 最后一行因崩溃只写了一半（JSON 解析失败），忽略该行并停止重放，其余记录不受影响。

测试通过 `_crash_hook` 注入崩溃：该钩子在"WAL 已落盘、内存状态尚未应用"之间被调用并抛出异常，模拟最真实的崩溃窗口；对应测试见 `test_crash_after_wal_before_apply_recovers`。

### 快照压缩

WAL 字节数超过 `wal_threshold_bytes` 时：

1. 把当前内存状态写入 `kvstore.snapshot.tmp`，`flush` + `fsync`；
2. `os.replace()` 原子替换正式快照文件（写快照中途崩溃不会留下半个快照）；
3. 截断清空 `kvstore.wal`。

压缩后重开 = 快照 + 空 WAL，数据保持完整。

### 值类型

值通过 JSON 序列化，支持字符串（含中文，`ensure_ascii=False` 存储）与数字（`int` / `float`），读写与压缩后类型保持不变。`bool` 会被拒绝（避免与 `int` 混淆）。

### 限制

单进程设计，无并发锁；不提供网络接口。

## 运行测试

```bash
python -m pytest test_kvstore.py -q
```

覆盖：基本 put/get/delete/scan、重启持久化、WAL 追加顺序、崩溃恢复（钩子注入 + 截断 WAL 尾部）、快照压缩后数据完整、JSON 值类型。
