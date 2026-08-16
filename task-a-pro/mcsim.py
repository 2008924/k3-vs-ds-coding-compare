"""mcsim.py — 蒙特卡洛模拟器命令行工具。

按指定概率分布采样 N 次，计算并输出统计量（均值、标准差、中位数、95% 置信区间）。

用法示例:
    python mcsim.py normal --mean 0 --std 1 --samples 10000 --seed 42
    python mcsim.py uniform --low 0 --high 10 -n 1000 -s 1
    python mcsim.py exponential --rate 2 -n 5000 -s 3
    python mcsim.py bernoulli --p 0.5 -n 10000 -s 7 --json

详见 README.md。
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional

from mcsim_core import DISTRIBUTIONS, run_experiment

# 默认采样次数（未通过 -n/--samples 指定时使用）
DEFAULT_SAMPLES: int = 1000

# 输出数值的小数位数（人类可读文本格式）
OUTPUT_PRECISION: int = 6


def _configure_stdio() -> None:
    """将 stdout/stderr 重配置为 UTF-8，避免 Windows 控制台 GBK 兼容问题。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def _build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        prog="mcsim",
        description=(
            "蒙特卡洛模拟器：按指定概率分布采样 N 次，"
            "计算均值、标准差、中位数与 95% 置信区间。"
        ),
    )
    parser.add_argument(
        "distribution",
        choices=DISTRIBUTIONS,
        help="概率分布名称: " + ", ".join(DISTRIBUTIONS),
    )
    parser.add_argument(
        "-n",
        "--samples",
        type=int,
        default=DEFAULT_SAMPLES,
        help=f"采样次数（正整数，默认 {DEFAULT_SAMPLES}）",
    )
    parser.add_argument(
        "-s",
        "--seed",
        type=int,
        default=None,
        help="随机种子；固定种子后结果可复现",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出结果（默认人类可读文本）",
    )
    # 分布参数（各分布只使用自己对应的参数，其余忽略）
    parser.add_argument("--low", type=float, default=0.0, help="uniform: 区间下界（默认 0.0）")
    parser.add_argument("--high", type=float, default=1.0, help="uniform: 区间上界（默认 1.0）")
    parser.add_argument("--mean", type=float, default=0.0, help="normal: 均值（默认 0.0）")
    parser.add_argument("--std", type=float, default=1.0, help="normal: 标准差（默认 1.0，须为正数）")
    parser.add_argument("--rate", type=float, default=1.0, help="exponential: 速率参数 λ（默认 1.0，须为正数）")
    parser.add_argument("--p", type=float, default=0.5, help="bernoulli: 成功概率 p（默认 0.5，须在 [0,1]）")
    return parser


def _distribution_params(args: argparse.Namespace) -> Dict[str, float]:
    """从命令行参数中提取当前分布实际使用的参数。"""
    if args.distribution == "uniform":
        return {"low": args.low, "high": args.high}
    if args.distribution == "normal":
        return {"mean": args.mean, "std": args.std}
    if args.distribution == "exponential":
        return {"rate": args.rate}
    return {"p": args.p}  # bernoulli


def _format_text(
    dist: str,
    params: Dict[str, float],
    count: int,
    seed: Optional[int],
    stats: Dict[str, float],
) -> str:
    """格式化人类可读的文本输出。"""
    param_str = ", ".join(f"{k}={v:g}" for k, v in params.items())
    seed_str = str(seed) if seed is not None else "random (unseeded)"
    ci_percent = int(round(stats["confidence_level"] * 100))
    lines = [
        "Monte Carlo simulation",
        "======================",
        f"Distribution : {dist}({param_str})",
        f"Samples      : {count}",
        f"Seed         : {seed_str}",
        f"Mean         : {stats['mean']:.{OUTPUT_PRECISION}f}",
        f"Std          : {stats['std']:.{OUTPUT_PRECISION}f}",
        f"Median       : {stats['median']:.{OUTPUT_PRECISION}f}",
        f"{ci_percent}% CI       : "
        f"[{stats['ci_low']:.{OUTPUT_PRECISION}f}, {stats['ci_high']:.{OUTPUT_PRECISION}f}]",
    ]
    return "\n".join(lines)


def _format_json(
    dist: str,
    params: Dict[str, float],
    count: int,
    seed: Optional[int],
    stats: Dict[str, float],
) -> str:
    """格式化 JSON 输出。"""
    payload: Dict[str, Any] = {
        "distribution": dist,
        "params": params,
        "samples": count,
        "seed": seed,
        "statistics": stats,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def main(argv: Optional[List[str]] = None) -> int:
    """命令行入口。

    Args:
        argv: 命令行参数列表；None 表示使用 sys.argv[1:]。

    Returns:
        进程退出码：0 成功，1 参数校验失败。
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    params = _distribution_params(args)
    try:
        result = run_experiment(
            args.distribution, args.samples, seed=args.seed, **params
        )
    except ValueError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    stats = result["statistics"]
    if args.json:
        print(_format_json(args.distribution, params, result["count"], args.seed, stats))
    else:
        print(_format_text(args.distribution, params, result["count"], args.seed, stats))
    return 0


if __name__ == "__main__":
    _configure_stdio()
    raise SystemExit(main())
