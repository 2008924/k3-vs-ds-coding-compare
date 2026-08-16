"""mcsim 蒙特卡洛模拟器 — 核心逻辑层。

纯逻辑模块：不依赖 sys.argv、不做任何 print（返回字符串/字典由调用方输出），
保证可测试性与可复用性。仅使用标准库（random / statistics / math / json）。

随机源统一使用 random.Random(seed) 实例（而非全局 random 模块），
保证种子隔离与可复现。
"""

from __future__ import annotations

import json
import math
import random
import statistics

DISTRIBUTIONS = ("uniform", "normal", "exponential", "bernoulli")

# 每种分布的合法参数名与默认值
_DEFAULT_PARAMS: dict[str, dict[str, float]] = {
    "uniform": {"a": 0.0, "b": 1.0},
    "normal": {"mu": 0.0, "sigma": 1.0},
    "exponential": {"lambd": 1.0},
    "bernoulli": {"p": 0.5},
}


def validate_params(distribution: str, n: int, params: dict) -> dict:
    """校验并补全默认值，返回规范化后的 params。

    校验规则：
      - distribution 必须是 DISTRIBUTIONS 之一；
      - n >= 1（n == 1 时 std 按 0.0 处理，不报错）；
      - uniform:   a < b；
      - normal:    sigma > 0；
      - exponential: lambd > 0；
      - bernoulli: 0 <= p <= 1；
      - 不接受该分布之外的参数名。

    违规抛 ValueError，消息含参数名与合法范围。
    """
    if distribution not in DISTRIBUTIONS:
        raise ValueError(
            "未知分布: %r，合法值为 %s" % (distribution, ", ".join(DISTRIBUTIONS))
        )
    if not isinstance(n, int) or n < 1:
        raise ValueError("n 必须为 >= 1 的整数（当前: %r）" % (n,))

    merged = dict(_DEFAULT_PARAMS[distribution])
    for name, value in params.items():
        if name not in merged:
            raise ValueError(
                "参数 %r 不适用于分布 %r，合法参数为 %s"
                % (name, distribution, ", ".join(sorted(merged)))
            )
        merged[name] = value

    if distribution == "uniform":
        if not merged["a"] < merged["b"]:
            raise ValueError("参数 a 必须小于 b（当前 a=%r, b=%r）" % (merged["a"], merged["b"]))
    elif distribution == "normal":
        if not merged["sigma"] > 0:
            raise ValueError("参数 sigma 必须大于 0（当前: %r）" % (merged["sigma"],))
    elif distribution == "exponential":
        if not merged["lambd"] > 0:
            raise ValueError("参数 lambd 必须大于 0（当前: %r）" % (merged["lambd"],))
    elif distribution == "bernoulli":
        if not 0.0 <= merged["p"] <= 1.0:
            raise ValueError("参数 p 必须在 [0, 1] 区间内（当前: %r）" % (merged["p"],))
    return merged


def sample(distribution: str, n: int, rng: random.Random, **params) -> list[float]:
    """按指定分布采样 n 个样本。

    参数按分布约定：
      uniform:      a=0.0, b=1.0
      normal:       mu=0.0, sigma=1.0
      exponential:  lambd=1.0   (速率参数 λ，均值 = 1/λ)
      bernoulli:    p=0.5

    非法分布名或非法参数抛 ValueError。
    """
    p = validate_params(distribution, n, params)
    if distribution == "uniform":
        return [rng.uniform(p["a"], p["b"]) for _ in range(n)]
    if distribution == "normal":
        return [rng.gauss(p["mu"], p["sigma"]) for _ in range(n)]
    if distribution == "exponential":
        return [rng.expovariate(p["lambd"]) for _ in range(n)]
    # bernoulli
    prob = p["p"]
    return [1.0 if rng.random() < prob else 0.0 for _ in range(n)]


def compute_stats(samples: list[float]) -> dict:
    """对采样结果计算统计量。

    返回 {
        "n": int,
        "mean": float,
        "std": float,        # 样本标准差 (n-1)；n<2 时为 0.0
        "median": float,
        "ci95": [low, high]  # mean ± 1.96 * std / sqrt(n)
    }
    """
    n = len(samples)
    if n == 0:
        return {"n": 0, "mean": 0.0, "std": 0.0, "median": 0.0, "ci95": [0.0, 0.0]}
    mean = statistics.fmean(samples)
    std = statistics.stdev(samples) if n >= 2 else 0.0
    median = statistics.median(samples)
    margin = 1.96 * std / math.sqrt(n)
    return {
        "n": n,
        "mean": mean,
        "std": std,
        "median": median,
        "ci95": [mean - margin, mean + margin],
    }


def run_experiment(
    distribution: str, n: int, seed: int | None = None, **params
) -> dict:
    """完整实验入口。

    内部固定流程：validate_params → random.Random(seed) → sample → compute_stats → 组装结果。

    返回 {
        "distribution": str,
        "params": dict,       # 实际生效的参数（含默认值）
        "n": int,
        "seed": int | None,
        "stats": {...}        # compute_stats 的结果
    }
    seed 为 None 时使用系统熵源（结果不可复现，并在结果中如实记录 None）。
    """
    validated = validate_params(distribution, n, params)
    rng = random.Random(seed)
    samples = sample(distribution, n, rng, **validated)
    stats = compute_stats(samples)
    return {
        "distribution": distribution,
        "params": validated,
        "n": n,
        "seed": seed,
        "stats": stats,
    }


def format_text(result: dict) -> str:
    """生成人类可读文本输出。"""
    dist = result["distribution"]
    params_str = ", ".join("%s=%s" % (k, v) for k, v in result["params"].items())
    stats = result["stats"]
    lines = [
        "Distribution: %s (%s)" % (dist, params_str),
        "Samples:      %d" % result["n"],
        "Seed:         %s" % result["seed"],
        "Mean:         %.5f" % stats["mean"],
        "Std:          %.5f" % stats["std"],
        "Median:       %.5f" % stats["median"],
        "95%% CI:       [%.5f, %.5f]" % (stats["ci95"][0], stats["ci95"][1]),
    ]
    return "\n".join(lines)


def format_json(result: dict) -> str:
    """生成 JSON 字符串（浮点数不做截断）。"""
    return json.dumps(result, indent=2)
