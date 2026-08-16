#!/usr/bin/env python3
"""mcsim -- Monte Carlo simulator command line tool.

Sample N times from a probability distribution (uniform, normal,
exponential or bernoulli) and print summary statistics (mean, standard
deviation, median, 95% confidence interval of the mean) as human-readable
text or JSON.

Examples:
    python mcsim.py normal --mu 0 --sigma 1 -n 10000 -s 42
    python mcsim.py exponential --lam 2 -n 5000 -s 7 --json
    python mcsim.py bernoulli --p 0.3 -n 1000
    python mcsim.py uniform --a 2 --b 5 -n 1000 -s 1
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Optional

from mcsim_core import DISTRIBUTIONS, ExperimentResult, run_experiment

EXIT_USAGE_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the mcsim CLI."""
    parser = argparse.ArgumentParser(
        prog="mcsim",
        description=(
            "Monte Carlo simulator: sample N times from a probability "
            "distribution and report mean, std dev, median and the 95% "
            "confidence interval of the mean."
        ),
        epilog=(
            "examples:\n"
            "  python mcsim.py normal --mu 0 --sigma 1 -n 10000 -s 42\n"
            "  python mcsim.py exponential --lam 2 -n 5000 -s 7 --json\n"
            "  python mcsim.py bernoulli --p 0.3 -n 1000\n"
            "  python mcsim.py uniform --a 2 --b 5 -n 1000 -s 1"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "distribution",
        choices=DISTRIBUTIONS,
        help="probability distribution to sample from",
    )
    parser.add_argument(
        "-n",
        "--samples",
        type=int,
        default=1000,
        metavar="N",
        help="number of samples; positive integer (default: 1000)",
    )
    parser.add_argument(
        "-s",
        "--seed",
        type=int,
        default=None,
        metavar="SEED",
        help="random seed; the same seed reproduces the same output "
        "(default: none, non-deterministic)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the result as JSON instead of human-readable text",
    )
    params = parser.add_argument_group(
        "distribution parameters",
        "only the parameters of the chosen distribution are used; "
        "defaults are shown below",
    )
    params.add_argument("--a", type=float, default=None, help="uniform lower bound (default: 0.0)")
    params.add_argument("--b", type=float, default=None, help="uniform upper bound (default: 1.0)")
    params.add_argument("--mu", type=float, default=None, help="normal mean (default: 0.0)")
    params.add_argument("--sigma", type=float, default=None, help="normal std dev, must be > 0 (default: 1.0)")
    params.add_argument("--lam", type=float, default=None, help="exponential rate, must be > 0 (default: 1.0)")
    params.add_argument("--p", type=float, default=None, help="bernoulli success probability, 0..1 (default: 0.5)")
    return parser


def collect_params(args: argparse.Namespace) -> dict:
    """Pick the explicitly provided distribution parameters from CLI args."""
    provided = {
        "a": args.a,
        "b": args.b,
        "mu": args.mu,
        "sigma": args.sigma,
        "lam": args.lam,
        "p": args.p,
    }
    return {key: value for key, value in provided.items() if value is not None}


def format_text(result: ExperimentResult) -> str:
    """Render an experiment result as human-readable ASCII text."""
    params_str = ", ".join(f"{key}={value}" for key, value in result.params.items())
    seed_str = str(result.seed) if result.seed is not None else "None (non-deterministic)"
    lines = [
        f"Distribution : {result.distribution}({params_str})",
        f"Samples      : {result.samples}",
        f"Seed         : {seed_str}",
        f"Mean         : {result.mean:.6f}",
        f"Std Dev      : {result.std_dev:.6f}",
        f"Median       : {result.median:.6f}",
        f"95% CI (mean): [{result.ci95_low:.6f}, {result.ci95_high:.6f}]",
    ]
    return "\n".join(lines)


def main(argv: Optional[list] = None) -> int:
    """CLI entry point.

    Args:
        argv: Argument list excluding the program name; ``None`` reads
            ``sys.argv``.

    Returns:
        0 on success; 2 on invalid arguments or parameters.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = run_experiment(
            args.distribution,
            collect_params(args),
            n=args.samples,
            seed=args.seed,
        )
    except (ValueError, TypeError) as exc:
        print(f"mcsim: error: {exc}", file=sys.stderr)
        return EXIT_USAGE_ERROR
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(format_text(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
