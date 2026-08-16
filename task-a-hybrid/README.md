# mcsim — 蒙特卡洛模拟器命令行工具

mcsim 是一个纯标准库实现的蒙特卡洛模拟器：按指定概率分布采样 N 次，计算样本统计量（均值、标准差、中位数、95% 置信区间），支持人类可读文本与 JSON 两种输出格式。

## 运行环境

- Python 3.10+（类型标注使用 `int | None` 语法）
- 仅使用标准库（`random`、`statistics`、`math`、`json`、`argparse`、`unittest`），无需安装任何第三方依赖，开箱即用。

## 四种分布

| 分布 | CLI 参数 | 默认值 | 约束 | 说明 |
| --- | --- | --- | --- | --- |
| `uniform` | `--a`, `--b` | `a=0.0`, `b=1.0` | `a < b` | 区间 `[a, b]` 上的均匀分布 |
| `normal` | `--mu`, `--sigma` | `mu=0.0`, `sigma=1.0` | `sigma > 0` | 正态分布 |
| `exponential` | `--lambd` | `lambd=1.0` | `lambd > 0` | 指数分布，速率参数 λ，均值 = 1/λ |
| `bernoulli` | `--p` | `p=0.5` | `0 <= p <= 1` | 伯努利分布，成功概率 p，样本取值 0 或 1 |

统计量约定：

- `std` 为样本标准差（分母 n−1）；n < 2 时为 `0.0`。
- `ci95` 采用正态近似 `mean ± 1.96·std/√n`（大样本下由中心极限定理保证，该假设适用于大 n 场景）。

## 命令行用法

```
usage: mcsim.py [-h] [-n N] [-s SEED] [--json]
                {uniform,normal,exponential,bernoulli}
                [分布参数...]
```

| 选项 | 说明 |
| --- | --- |
| `distribution` | 必选位置参数，四选一：`uniform` / `normal` / `exponential` / `bernoulli` |
| `-n, --samples INT` | 采样次数，默认 `10000`，必须 `>= 1` |
| `-s, --seed INT` | 随机种子；缺省时结果不可复现（此时 JSON 输出中 `seed` 为 `null`） |
| `--json` | 以 JSON 格式输出（默认人类可读文本） |
| `-h, --help` | 显示帮助 |

退出码约定：

- 正常执行：结果打印到 stdout，退出码 `0`。
- 参数非法（未知分布、`n < 1`、`sigma <= 0`、`lambd <= 0`、`p` 越界、`a >= b`、给错分布的专属参数等）：错误信息打印到 stderr，退出码 `2`（argparse 惯例）。

### 示例（文本输出）

```
$ python mcsim.py normal -n 100000 -s 42
Distribution: normal (mu=0.0, sigma=1.0)
Samples:      100000
Seed:         42
Mean:         0.00226
Std:          1.00263
Median:       0.00187
95% CI:       [-0.00395, 0.00848]
```

### 示例（JSON 输出）

```
$ python mcsim.py uniform --a 2 --b 5 -n 5000 --json
{
  "distribution": "uniform",
  "params": {
    "a": 2.0,
    "b": 5.0
  },
  "n": 5000,
  "seed": null,
  "stats": {
    "n": 5000,
    "mean": 3.499781379623663,
    "std": 0.8652220097107977,
    "median": 3.502699714567825,
    "ci95": [
      3.4757986490919675,
      3.523764110155359
    ]
  }
}
```

### 更多示例

```
$ python mcsim.py bernoulli --p 0.3 -s 7
$ python mcsim.py exponential --lambd 2.0 -n 1000 -s 123 --json
```

## 种子复现说明

- 相同 `分布 + n + seed + 参数` 的两次运行结果完全一致（含全部统计量），因为随机源使用独立的 `random.Random(seed)` 实例，不依赖全局随机状态。
- 不传 `-s/--seed` 时使用系统熵源，结果不可复现，JSON 输出中 `seed` 如实记录为 `null`。
- 不同 seed 产生不同结果（大样本下均值几乎必然不同）。

## 运行测试

基于 `unittest`（标准库，零依赖），共 12 个用例：

```
python -m unittest test_mcsim.py -v
```

覆盖：四种分布的采样行为（用例 1–4）、统计量手算校验（用例 5）、种子复现性与差异性（用例 6–7）、非法分布与非法参数（用例 8–9）、CLI 的 JSON schema / 文本输出 / 错误退出码（用例 10–12）。

## 作为库使用

核心逻辑在 `mcsim_core.py`，可被直接 import（纯逻辑层，不做任何打印）：

```python
import mcsim_core

result = mcsim_core.run_experiment("normal", n=10000, seed=42, mu=5.0, sigma=1.5)
print(result["stats"]["mean"])          # 样本均值
print(result["stats"]["ci95"])          # 95% 置信区间

# 或直接采样与算统计量
import random
samples = mcsim_core.sample("exponential", 1000, random.Random(1), lambd=0.5)
stats = mcsim_core.compute_stats(samples)

# 格式化输出
print(mcsim_core.format_text(result))
print(mcsim_core.format_json(result))
```

## 项目结构

| 文件 | 职责 |
| --- | --- |
| `mcsim_core.py` | 核心逻辑：参数校验、分布采样、统计量计算、实验编排、文本/JSON 格式化（可被 import，零打印） |
| `mcsim.py` | 命令行入口：argparse 解析 → 调用 `run_experiment` → 输出；`main(argv=None)` 便于测试 |
| `test_mcsim.py` | 12 个单元测试用例（unittest） |
| `README.md` | 本文档 |
