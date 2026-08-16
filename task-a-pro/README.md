# mcsim — 蒙特卡洛模拟器命令行工具

按指定的概率分布重复采样 N 次，计算并输出统计量（均值、样本标准差、中位数、95% 置信区间）。
支持固定随机种子，相同种子必定产生相同结果（可复现）。

- 纯 Python 标准库实现（`random` / `statistics`），无第三方运行依赖
- 测试使用 [pytest](https://docs.pytest.org/)（`pip install pytest`）

## 文件结构

| 文件 | 说明 |
| --- | --- |
| `mcsim.py` | 命令行入口（argparse） |
| `mcsim_core.py` | 核心逻辑：分布采样与统计计算，可被 import 复用 |
| `test_mcsim.py` | 单元测试（pytest） |
| `README.md` | 本文档 |

## 支持的分布与参数

| 分布 | 命令行名称 | 参数（均为可选，带默认值） |
| --- | --- | --- |
| 均匀分布 | `uniform` | `--low`（下界，默认 0.0）、`--high`（上界，默认 1.0） |
| 正态分布 | `normal` | `--mean`（均值，默认 0.0）、`--std`（标准差，默认 1.0，须 > 0） |
| 指数分布 | `exponential` | `--rate`（速率 λ，默认 1.0，须 > 0；均值 = 1/λ） |
| 伯努利分布 | `bernoulli` | `--p`（成功概率，默认 0.5，须在 [0, 1]） |

## 命令行参数

```
usage: mcsim.py [-h] [-n SAMPLES] [-s SEED] [--json]
                [--low LOW] [--high HIGH] [--mean MEAN] [--std STD]
                [--rate RATE] [--p P]
                {uniform,normal,exponential,bernoulli}
```

| 参数 | 说明 |
| --- | --- |
| `distribution` | 分布名称（位置参数，必填）：`uniform` / `normal` / `exponential` / `bernoulli` |
| `-n, --samples` | 采样次数（正整数，默认 1000）；`0` 或负数会报错 |
| `-s, --seed` | 随机种子（整数）；固定种子后结果完全可复现，缺省为随机 |
| `--json` | 以 JSON 格式输出（默认人类可读文本） |
| 分布参数 | 见上表；各分布只读取自己对应的参数，其余忽略 |

退出码：`0` 成功；`1` 参数校验失败（如采样次数非正、分布参数非法）；`2` 命令行语法错误（如未知分布名）。

## 统计量定义

- **Mean**：算术均值。
- **Std**：样本标准差（`ddof=1`）；样本数 < 2 时记为 0.0。
- **Median**：中位数。
- **95% CI**：经验分位数置信区间，取样本的 2.5% 与 97.5% 分位数（线性插值，numpy 默认方式）。

## 运行示例

```bash
# 正态分布：均值 0、标准差 1，采样 10000 次，种子 42（可复现）
python mcsim.py normal --mean 0 --std 1 --samples 10000 --seed 42
```

输出：

```
Monte Carlo simulation
======================
Distribution : normal(mean=0, std=1)
Samples      : 10000
Seed         : 42
Mean         : -0.011742
Std          : 0.999606
Median       : -0.011736
95% CI       : [-1.976070, 1.937601]
```

相同命令再运行一次，输出完全一致（种子固定保证可复现）。

```bash
# 均匀分布 U(0, 10)
python mcsim.py uniform --low 0 --high 10 -n 1000 -s 1

# 指数分布 Exp(2)（均值 = 0.5）
python mcsim.py exponential --rate 2 -n 5000 -s 3

# 伯努利分布 p=0.5，JSON 输出
python mcsim.py bernoulli --p 0.5 -n 10000 -s 7 --json
```

JSON 输出示例：

```json
{
  "distribution": "bernoulli",
  "params": {
    "p": 0.5
  },
  "samples": 1000,
  "seed": 7,
  "statistics": {
    "mean": 0.537,
    "std": 0.4988786223921405,
    "median": 1.0,
    "ci_low": 0.0,
    "ci_high": 1.0,
    "confidence_level": 0.95
  }
}
```

非法参数示例（采样次数为 0）：

```bash
$ python mcsim.py normal -n 0 -s 1
错误: 采样次数 n 必须为正整数，收到 0
（退出码 1）
```

## 作为库复用

```python
import random
import mcsim_core

rng = random.Random(42)
samples = mcsim_core.sample_normal(rng, n=10000, mean=0.0, std=1.0)
stats = mcsim_core.compute_statistics(samples)  # mean/std/median/ci_low/ci_high

# 或一次完整实验
result = mcsim_core.run_experiment("normal", 10000, seed=42)
```

## 运行测试

```bash
python -m pytest -q
# 期望结果：32 passed
```
