"""mcsim 蒙特卡洛模拟器 — 命令行入口（薄壳层）。

只做三件事：
  1. 用 argparse 定义并解析命令行参数；
  2. 把解析结果转成对 mcsim_core.run_experiment() 的调用；
  3. 捕获 ValueError 转为 parser.error()（退出码 2），把格式化结果打印到 stdout。

正常执行退出码 0；参数非法退出码 2（argparse 惯例），错误信息写 stderr。
"""

from __future__ import annotations

import argparse
import sys

import mcsim_core

# 每种分布允许的专属参数（用于拒绝"给错分布的专属参数"）
_DIST_PARAMS: dict[str, set[str]] = {
    "uniform": {"a", "b"},
    "normal": {"mu", "sigma"},
    "exponential": {"lambd"},
    "bernoulli": {"p"},
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcsim.py",
        description="mcsim 蒙特卡洛模拟器：按指定分布采样并计算统计量。",
    )
    parser.add_argument(
        "distribution",
        choices=mcsim_core.DISTRIBUTIONS,
        metavar="{uniform,normal,exponential,bernoulli}",
        help="分布类型，四选一：uniform | normal | exponential | bernoulli",
    )
    parser.add_argument(
        "-n", "--samples",
        type=int,
        default=10000,
        help="采样次数，默认 10000，必须 >= 1",
    )
    parser.add_argument(
        "-s", "--seed",
        type=int,
        default=None,
        help="随机种子；缺省时不可复现",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 格式输出（默认人类可读文本）",
    )
    # 分布专属选项：default=argparse.SUPPRESS 使"未显式传入"与
    # "显式传入"可区分，从而能对给错分布的参数报错。
    parser.add_argument("--a", type=float, default=argparse.SUPPRESS,
                        help="uniform 下界，默认 0.0（要求 a < b）")
    parser.add_argument("--b", type=float, default=argparse.SUPPRESS,
                        help="uniform 上界，默认 1.0")
    parser.add_argument("--mu", type=float, default=argparse.SUPPRESS,
                        help="normal 均值，默认 0.0")
    parser.add_argument("--sigma", type=float, default=argparse.SUPPRESS,
                        help="normal 标准差，默认 1.0（要求 > 0）")
    parser.add_argument("--lambd", type=float, default=argparse.SUPPRESS,
                        help="exponential 速率 λ，默认 1.0（要求 > 0）")
    parser.add_argument("--p", type=float, default=argparse.SUPPRESS,
                        help="bernoulli 成功概率，默认 0.5（要求 0 <= p <= 1）")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 入口。正常返回 0；参数非法时抛 SystemExit(2)（argparse 惯例）。"""
    parser = build_parser()
    args = parser.parse_args(argv)

    # 收集显式传入的分布专属参数
    dist_params: dict[str, float] = {}
    for name in ("a", "b", "mu", "sigma", "lambd", "p"):
        if hasattr(args, name):
            dist_params[name] = getattr(args, name)

    # 拒绝给错分布的专属参数
    for name in dist_params:
        if name not in _DIST_PARAMS[args.distribution]:
            parser.error("参数 --%s 不适用于分布 %s" % (name, args.distribution))

    try:
        result = mcsim_core.run_experiment(
            args.distribution, args.samples, seed=args.seed, **dist_params
        )
    except ValueError as exc:
        parser.error(str(exc))

    if args.json:
        print(mcsim_core.format_json(result))
    else:
        print(mcsim_core.format_text(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
