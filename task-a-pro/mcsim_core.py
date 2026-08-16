"""mcsim_core.py — 蒙特卡洛模拟器核心逻辑（可被 import 复用）。

提供：
- 四种概率分布采样：uniform / normal / exponential / bernoulli
- 统计量计算：均值、样本标准差、中位数、95% 置信区间（经验分位数法）
- 一次完整实验 run_experiment()：采样 + 统计，支持固定随机种子保证可复现

示例:
    import random
    import mcsim_core

    rng = random.Random(42)
    samples = mcsim_core.sample_normal(rng, n=10000, mean=0.0, std=1.0)
    stats = mcsim_core.compute_statistics(samples)
    print(stats)
"""

from __future__ import annotations

import math
import random
import statistics
from typing import Any, Dict, List, Optional, Sequence, Union

# 支持的分布名称（同时作为命令行 distribution 参数的可选值）
DISTRIBUTIONS: tuple[str, ...] = ("uniform", "normal", "exponential", "bernoulli")

# 置信区间置信水平（95%）
CONFIDENCE_LEVEL: float = 0.95
_ALPHA: float = (1.0 - CONFIDENCE_LEVEL) / 2.0  # 单侧尾概率 0.025

# 数值类型别名：采样结果可为 int（bernoulli）或 float
Number = Union[int, float]


def _validate_count(n: int) -> None:
    """校验采样次数必须为正整数，否则抛出 ValueError。"""
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        raise ValueError(f"采样次数 n 必须为正整数，收到 {n!r}")


def sample_uniform(
    rng: random.Random, n: int, low: float = 0.0, high: float = 1.0
) -> List[float]:
    """从均匀分布 U(low, high) 采样 n 个独立样本。

    Args:
        rng: 随机数生成器（random.Random 实例），固定种子可复现。
        n: 采样次数，必须为正整数。
        low: 区间下界。
        high: 区间上界。

    Returns:
        落在 [low, high] 区间内的 n 个浮点样本列表。

    Raises:
        ValueError: n 不是正整数，或 low > high。
    """
    _validate_count(n)
    if low > high:
        raise ValueError(f"uniform 参数非法: low({low}) 不能大于 high({high})")
    return [rng.uniform(low, high) for _ in range(n)]


def sample_normal(
    rng: random.Random, n: int, mean: float = 0.0, std: float = 1.0
) -> List[float]:
    """从正态分布 N(mean, std^2) 采样 n 个独立样本。

    Args:
        rng: 随机数生成器。
        n: 采样次数，必须为正整数。
        mean: 正态分布均值。
        std: 正态分布标准差，必须为正数。

    Returns:
        n 个浮点样本列表。

    Raises:
        ValueError: n 不是正整数，或 std <= 0。
    """
    _validate_count(n)
    if std <= 0:
        raise ValueError(f"normal 参数非法: std({std}) 必须为正数")
    return [rng.gauss(mean, std) for _ in range(n)]


def sample_exponential(
    rng: random.Random, n: int, rate: float = 1.0
) -> List[float]:
    """从指数分布 Exp(rate) 采样 n 个独立样本（均值 = 1/rate）。

    Args:
        rng: 随机数生成器。
        n: 采样次数，必须为正整数。
        rate: 速率参数 λ，必须为正数。

    Returns:
        n 个非负浮点样本列表。

    Raises:
        ValueError: n 不是正整数，或 rate <= 0。
    """
    _validate_count(n)
    if rate <= 0:
        raise ValueError(f"exponential 参数非法: rate({rate}) 必须为正数")
    return [rng.expovariate(rate) for _ in range(n)]


def sample_bernoulli(
    rng: random.Random, n: int, p: float = 0.5
) -> List[int]:
    """从伯努利分布 Bernoulli(p) 采样 n 个独立样本。

    Args:
        rng: 随机数生成器。
        n: 采样次数，必须为正整数。
        p: 成功概率，必须落在 [0, 1] 区间。

    Returns:
        n 个 0/1 整数样本列表。

    Raises:
        ValueError: n 不是正整数，或 p 不在 [0, 1] 区间。
    """
    _validate_count(n)
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"bernoulli 参数非法: p({p}) 必须在 [0, 1] 区间内")
    return [1 if rng.random() < p else 0 for _ in range(n)]


def sample_distribution(
    dist: str, rng: random.Random, n: int, **params: Any
) -> List[Number]:
    """按分布名称分发到对应的采样函数。

    Args:
        dist: 分布名称，取值见 DISTRIBUTIONS。
        rng: 随机数生成器。
        n: 采样次数，必须为正整数。
        **params: 分布参数（uniform: low/high；normal: mean/std；
            exponential: rate；bernoulli: p）。

    Returns:
        采样得到的样本列表。

    Raises:
        ValueError: 分布名称不支持，或分布参数非法。
    """
    if dist == "uniform":
        return sample_uniform(rng, n, params.get("low", 0.0), params.get("high", 1.0))
    if dist == "normal":
        return sample_normal(rng, n, params.get("mean", 0.0), params.get("std", 1.0))
    if dist == "exponential":
        return sample_exponential(rng, n, params.get("rate", 1.0))
    if dist == "bernoulli":
        return sample_bernoulli(rng, n, params.get("p", 0.5))
    raise ValueError(f"不支持的分布 {dist!r}，可选: {', '.join(DISTRIBUTIONS)}")


def _percentile(sorted_data: Sequence[Number], p: float) -> float:
    """计算已排序数据的 p 分位数（0 <= p <= 1，线性插值，numpy 默认方式）。

    Args:
        sorted_data: 已升序排序的样本序列。
        p: 分位数（0~1）。

    Returns:
        分位数值。

    Raises:
        ValueError: 数据为空或 p 超出 [0, 1]。
    """
    if not sorted_data:
        raise ValueError("无法计算空数据的分位数")
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"分位数 p({p}) 必须在 [0, 1] 区间内")
    k = (len(sorted_data) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(sorted_data[int(k)])
    d0 = float(sorted_data[int(f)]) * (c - k)
    d1 = float(sorted_data[int(c)]) * (k - f)
    return d0 + d1


def compute_statistics(samples: Sequence[Number]) -> Dict[str, float]:
    """计算样本统计量：均值、样本标准差、中位数、95% 置信区间。

    Args:
        samples: 样本序列（不能为空）。

    Returns:
        包含以下键的字典：
        - mean: 均值
        - std: 样本标准差（ddof=1；样本数 < 2 时记为 0.0）
        - median: 中位数
        - ci_low / ci_high: 95% 置信区间下/上界
          （经验分位数法：2.5% 与 97.5% 分位数，线性插值）
        - confidence_level: 置信水平（0.95）

    Raises:
        ValueError: 样本为空。
    """
    if len(samples) == 0:
        raise ValueError("无法对空样本计算统计量")
    mean = statistics.mean(samples)
    if len(samples) < 2:
        std = 0.0
    else:
        std = statistics.stdev(samples)
    median = statistics.median(samples)
    sorted_data = sorted(samples)
    ci_low = _percentile(sorted_data, _ALPHA)
    ci_high = _percentile(sorted_data, 1.0 - _ALPHA)
    return {
        "mean": mean,
        "std": std,
        "median": median,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "confidence_level": CONFIDENCE_LEVEL,
    }


def run_experiment(
    dist: str, n: int, seed: Optional[int] = None, **params: Any
) -> Dict[str, Any]:
    """执行一次完整的蒙特卡洛实验：采样 + 统计量计算。

    Args:
        dist: 分布名称。
        n: 采样次数，必须为正整数。
        seed: 随机种子；固定种子时结果完全可复现，None 表示非确定性。
        **params: 分布参数。

    Returns:
        包含 distribution、params、seed、count、samples、statistics 的字典。

    Raises:
        ValueError: 分布名称不支持，或分布参数非法。
    """
    rng = random.Random(seed)
    samples = sample_distribution(dist, rng, n, **params)
    return {
        "distribution": dist,
        "params": dict(params),
        "seed": seed,
        "count": n,
        "samples": samples,
        "statistics": compute_statistics(samples),
    }
