# Kimi K3 vs DeepSeek V4 Pro — 同 harness 编程对照

同一 agent 框架（dsh）下，Kimi K3 与 DeepSeek V4 Pro 的编程能力对照实验，外加社区「K3 规划 + DS 执行」混合模式的验证。

**先说清楚**：样本量很小（每线单次实测、中小任务、成本估算）——这是一份**观察记录**，不是权威结论。但它是市面上第一份同 harness 的公开对照（检索确认），欢迎复跑指正。

## 快速结果

| 任务 | 纯 Pro | 纯 K3 | 混合（K3方案+Pro执行） |
|------|--------|-------|------------------------|
| mcsim（需求发散） | **230s** / 32✅ | 598s / 44✅ | ~354s / 12✅ |
| kvstore（需求具体） | 318s / 15✅ | **230s** / 18✅ | 450s+方案 / 14✅（崩溃测试密度最高） |

**三条初步观察**：

1. 「K3 慢」不是铁律——需求越清晰 K3 越快（kvstore 反超 Pro 27%）
2. 混合线价值 = **规格提升**：K3 方案让执行端实现标准更高（崩溃恢复测试密度 4 倍于纯 K3），不是省时间
3. 社区「K3 planner + DS 执行」部分得到支持：Pro 无缝执行 K3 方案，但简单任务无增量

## 设计要点

- **同 harness 双跑**：统一 dsh，K3 走 moonshot 路由接入——消除 harness 变量（官方数字分别出自 Kimi Code 与 dsh，不可直接比）
- **2 任务 × 3 线**：mcsim（发散）/ kvstore（具体）× 纯 Pro / 纯 K3 / 混合
- **独立验收**：所有测试由实验方重跑确认，不采用模型自报

## 为什么用 dsh？（编排说明，主动坦白）

**dsh（DeepSeek Harness）是 DeepSeek 官方 agent harness——它是 V4 Pro 的主场**（DeepSeek V4 Flash 的 Terminal-Bench 82.7% 就是 dsh 测的）。K3 在 dsh 里只是通用 OpenAI 兼容接入，并非它的主场（K3 官方 harness 是 Kimi Code）。

**这是有意为之**：K3 官方分数（DeepSWE 67.5 / TB 88.3，Kimi Code harness）与 V4 Pro 官方分数（TB 87.9，dsh）出自不同 harness，直接对比会混淆「模型能力」与「harness 适配」。要公平比模型，就必须让两模型跑同一个 harness——**哪怕这个 harness 对 K3 不算主场**。代价是 K3 可能被低估（dsh 的提示词与工具循环是为 DeepSeek 调优的），但这比「各用各的 harness、赢了也说不清」更接近真相。

## 复现

见 [K3_VS_DS_REPORT.md](K3_VS_DS_REPORT.md) 第七节。任务产物与 K3 方案（PLAN.md）全部在仓库内。

## License

MIT

---

*作者：升高三的暑假，忙里偷闲做的第一份模型评测实验。数据可能不完美，但都是真跑的。*
