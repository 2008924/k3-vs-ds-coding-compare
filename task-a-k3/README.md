# mcsim — 蒙特卡洛模拟器命令行工具

`mcsim` 是一个零第三方依赖（仅 Python 标准库）的蒙特卡洛模拟器：按指定概率分布重复采样 N 次，
计算并输出统计量（均值、标准差、中位数、均值的 95% 置信区间），支持固定随机种子以保证结果可复现。

## 环境要求

- Python 3.9+（开发环境验证于 Python 3.11）
- 运行工具本身**无需安装任何依赖**；仅运行测试需要 `pytest`

## 文件结构

| 文件 | 说明 |
| --- | --- |
| `mcsim.py` | 主程序，argparse 命令行入口 |
| `mcsim_core.py` | 核心逻辑：分布采样与统计计算，可被 `import` 复用 |
| `test_mcsim.py` | pytest 单元测试（44 个用例） |
| `README.md` | 本文件 |

## 命令行用法

```text
python mcsim.py <distribution> [分布参数] [-n N] [-s SEED] [--json]
```

### 位置参数

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| `distribution` | `uniform` / `normal` / `exponential` / `bernoulli` | 要采样的概率分布（必选） |

### 可选参数

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `-n, --samples N` | int | `1000` | 采样次数，必须为正整数 |
| `-s, --seed SEED` | int | 无 | 随机种子；相同种子产生完全相同的结果，不指定则不可复现 |
| `--json` | 开关 | 关闭 | 以 JSON 格式输出结果（默认为人类可读文本） |

### 分布参数（只生效于所选分布，均有默认值）

| 分布 | 参数 | 默认值 | 约束 |
| --- | --- | --- | --- |
| `uniform` | `--a` 下界，`--b` 上界 | `0.0`, `1.0` | `a < b` |
| `normal` | `--mu` 均值，`--sigma` 标准差 | `0.0`, `1.0` | `sigma > 0` |
| `exponential` | `--lam` 速率 λ | `1.0` | `lam > 0`（均值为 `1/λ`） |
| `bernoulli` | `--p` 成功概率 | `0.5` | `0 <= p <= 1` |

### 输出统计量

- **Mean**：样本均值
- **Std Dev**：样本标准差（n-1 贝塞尔校正）
- **Median**：样本中位数
- **95% CI (mean)**：均值的 95% 置信区间，正态近似 `mean ± 1.96 · std_dev / √n`

## 运行示例

### 1. 正态分布，10000 次采样，固定种子（人类可读输出）

```text
$ python mcsim.py normal --mu 0 --sigma 1 -n 10000 -s 42
Distribution : normal(mu=0.0, sigma=1.0)
Samples      : 10000
Seed         : 42
Mean         : -0.011742
Std Dev      : 0.999606
Median       : -0.011736
95% CI (mean): [-0.031335, 0.007850]
```

相同种子重跑，输出逐字节一致（可复现）。

### 2. 指数分布，JSON 输出

```text
$ python mcsim.py exponential --lam 2 -n 5000 -s 7 --json
{
  "distribution": "exponential",
  "params": {
    "lam": 2.0
  },
  "samples": 5000,
  "seed": 7,
  "mean": 0.4936246252468628,
  "std_dev": 0.49324739811523305,
  "median": 0.3368438912018685,
  "ci95_low": 0.47995250491047464,
  "ci95_high": 0.507296745583251
}
```

### 3. 伯努利分布与均匀分布

```text
$ python mcsim.py bernoulli --p 0.3 -n 100000 -s 1
$ python mcsim.py uniform --a 2 --b 5 -n 1000 -s 1
```

### 4. 非法参数

```text
$ python mcsim.py normal -n 0
mcsim: error: n must be a positive integer, got 0
（退出码 2）

$ python mcsim.py normal --sigma -1
mcsim: error: normal requires sigma > 0, got sigma=-1.0
（退出码 2）
```

## 作为库复用

```python
from mcsim_core import run_experiment, sample, compute_stats

result = run_experiment("normal", {"mu": 0.0, "sigma": 1.0}, n=10000, seed=42)
print(result.mean, result.ci95_low, result.ci95_high)

draws = sample("exponential", {"lam": 2.0}, 1000, seed=7)
stats = compute_stats(draws)
```

## 可复现性

采样由独立的 `random.Random(seed)` 实例驱动（不受全局随机状态影响），
浮点统计量由相同样本确定性地计算，因此**相同分布 + 相同参数 + 相同种子**必然产生完全相同的输出
（文本与 JSON 均逐字节一致）。不指定 `-s/--seed` 时结果不可复现。

## 运行测试

```text
python -m pytest test_mcsim.py -v
```

测试覆盖：4 种分布采样（取值范围/类型/大样本矩）、统计量正确性（已知数据集 + CI 公式）、
相同种子两次运行结果一致（核心层与 CLI 层）、非法参数报错（n 为 0/负数/非整数、sigma≤0、
lam≤0、p 越界、a≥b、未知分布/参数）、文本与 JSON 输出结构、子进程入口冒烟。
