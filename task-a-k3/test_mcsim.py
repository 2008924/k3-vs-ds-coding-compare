"""Unit tests for the mcsim Monte Carlo simulator.

Covers the four supported distributions, statistic correctness,
seed reproducibility, and rejection of invalid arguments, both at the
core-library level (mcsim_core) and at the CLI level (mcsim.main).
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import mcsim
from mcsim_core import DISTRIBUTIONS, compute_stats, run_experiment, sample

ALL_DISTRIBUTIONS = [
    ("uniform", {"a": 0.0, "b": 1.0}),
    ("normal", {"mu": 0.0, "sigma": 1.0}),
    ("exponential", {"lam": 1.0}),
    ("bernoulli", {"p": 0.5}),
]


def run_cli(args: list[str]) -> subprocess.CompletedProcess:
    """Run mcsim.py as a subprocess; skip if the sandbox forbids it."""
    try:
        return subprocess.run(
            [sys.executable, "mcsim.py", *args],
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=60,
        )
    except OSError as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"subprocess unavailable in this environment: {exc}")


class TestDistributionSampling:
    def test_all_four_distributions_registered(self):
        assert set(DISTRIBUTIONS) == {"uniform", "normal", "exponential", "bernoulli"}

    def test_uniform_draws_within_bounds(self):
        draws = sample("uniform", {"a": 2.0, "b": 5.0}, 1000, seed=1)
        assert len(draws) == 1000
        assert all(2.0 <= x <= 5.0 for x in draws)

    def test_normal_draws_count_and_type(self):
        draws = sample("normal", {"mu": 10.0, "sigma": 2.0}, 500, seed=2)
        assert len(draws) == 500
        assert all(isinstance(x, float) for x in draws)

    def test_exponential_draws_nonnegative(self):
        draws = sample("exponential", {"lam": 0.5}, 1000, seed=3)
        assert len(draws) == 1000
        assert all(x >= 0.0 for x in draws)

    def test_bernoulli_draws_binary(self):
        draws = sample("bernoulli", {"p": 0.3}, 1000, seed=4)
        assert len(draws) == 1000
        assert set(draws) <= {0.0, 1.0}

    def test_normal_moments_match_parameters(self):
        draws = sample("normal", {"mu": 5.0, "sigma": 2.0}, 100_000, seed=5)
        mean = sum(draws) / len(draws)
        var = sum((x - mean) ** 2 for x in draws) / (len(draws) - 1)
        assert abs(mean - 5.0) < 0.05
        assert abs(math.sqrt(var) - 2.0) < 0.05

    def test_exponential_mean_matches_rate(self):
        draws = sample("exponential", {"lam": 2.0}, 100_000, seed=6)
        assert abs(sum(draws) / len(draws) - 0.5) < 0.01

    def test_bernoulli_mean_matches_probability(self):
        draws = sample("bernoulli", {"p": 0.25}, 100_000, seed=7)
        assert abs(sum(draws) / len(draws) - 0.25) < 0.01

    def test_unknown_distribution_rejected(self):
        with pytest.raises(ValueError, match="unknown distribution"):
            sample("cauchy", {}, 10, seed=1)


class TestStatistics:
    def test_known_sample_statistics(self):
        stats = compute_stats([1.0, 2.0, 3.0, 4.0, 5.0])
        assert stats["mean"] == pytest.approx(3.0)
        assert stats["median"] == pytest.approx(3.0)
        assert stats["std_dev"] == pytest.approx(math.sqrt(2.5))

    def test_confidence_interval_formula(self):
        stats = compute_stats([1.0, 2.0, 3.0, 4.0, 5.0])
        half_width = 1.96 * math.sqrt(2.5) / math.sqrt(5)
        assert stats["ci95_low"] == pytest.approx(3.0 - half_width)
        assert stats["ci95_high"] == pytest.approx(3.0 + half_width)
        assert stats["ci95_low"] < stats["mean"] < stats["ci95_high"]

    def test_even_count_median(self):
        assert compute_stats([1.0, 2.0, 3.0, 10.0])["median"] == pytest.approx(2.5)

    def test_single_sample_has_zero_width_interval(self):
        stats = compute_stats([42.0])
        assert stats["mean"] == 42.0
        assert stats["std_dev"] == 0.0
        assert stats["ci95_low"] == stats["ci95_high"] == 42.0

    def test_empty_samples_rejected(self):
        with pytest.raises(ValueError):
            compute_stats([])


class TestReproducibility:
    @pytest.mark.parametrize("dist,params", ALL_DISTRIBUTIONS)
    def test_same_seed_same_draws(self, dist, params):
        first = sample(dist, params, 1000, seed=123)
        second = sample(dist, params, 1000, seed=123)
        assert first == second

    @pytest.mark.parametrize("dist,params", ALL_DISTRIBUTIONS)
    def test_same_seed_same_experiment(self, dist, params):
        r1 = run_experiment(dist, params, n=2000, seed=42)
        r2 = run_experiment(dist, params, n=2000, seed=42)
        assert r1.to_dict() == r2.to_dict()

    def test_cli_same_seed_same_output(self, capsys):
        argv = ["normal", "-n", "2000", "-s", "42"]
        assert mcsim.main(argv) == 0
        out1 = capsys.readouterr().out
        assert mcsim.main(argv) == 0
        out2 = capsys.readouterr().out
        assert out1 == out2


class TestInvalidArguments:
    @pytest.mark.parametrize("n", [0, -1, -1000])
    def test_non_positive_sample_count_rejected(self, n):
        with pytest.raises(ValueError, match="positive"):
            sample("normal", {"mu": 0.0, "sigma": 1.0}, n, seed=1)

    def test_non_integer_sample_count_rejected(self):
        with pytest.raises(TypeError):
            sample("normal", {"mu": 0.0, "sigma": 1.0}, 2.5, seed=1)

    @pytest.mark.parametrize(
        "dist,params",
        [
            ("uniform", {"a": 5.0, "b": 5.0}),
            ("uniform", {"a": 6.0, "b": 1.0}),
            ("normal", {"mu": 0.0, "sigma": 0.0}),
            ("normal", {"mu": 0.0, "sigma": -1.0}),
            ("exponential", {"lam": 0.0}),
            ("exponential", {"lam": -2.0}),
            ("bernoulli", {"p": -0.1}),
            ("bernoulli", {"p": 1.5}),
        ],
    )
    def test_invalid_distribution_params_rejected(self, dist, params):
        with pytest.raises(ValueError):
            sample(dist, params, 10, seed=1)

    def test_unknown_param_rejected(self):
        with pytest.raises(ValueError, match="unknown parameter"):
            sample("normal", {"mu": 0.0, "sigma": 1.0, "bogus": 1.0}, 10, seed=1)

    def test_cli_rejects_zero_samples(self, capsys):
        assert mcsim.main(["normal", "-n", "0"]) == 2
        assert "positive" in capsys.readouterr().err.lower()

    def test_cli_rejects_negative_samples(self, capsys):
        assert mcsim.main(["normal", "-n", "-5"]) == 2
        assert "positive" in capsys.readouterr().err.lower()

    def test_cli_rejects_bad_sigma(self, capsys):
        assert mcsim.main(["normal", "--sigma", "0"]) == 2
        assert "sigma" in capsys.readouterr().err.lower()

    def test_cli_missing_distribution_exits(self):
        with pytest.raises(SystemExit):
            mcsim.main([])


class TestCliOutput:
    def test_text_output_contains_all_statistics(self, capsys):
        rc = mcsim.main(["normal", "--mu", "0", "--sigma", "1", "-n", "1000", "-s", "7"])
        assert rc == 0
        out = capsys.readouterr().out
        for label in ("Distribution", "Samples", "Seed", "Mean", "Std Dev", "Median", "95% CI"):
            assert label in out
        assert "normal" in out and "1000" in out

    def test_json_output_is_parseable_and_complete(self, capsys):
        rc = mcsim.main(["exponential", "--lam", "2", "-n", "500", "-s", "9", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["distribution"] == "exponential"
        assert payload["params"] == {"lam": 2.0}
        assert payload["samples"] == 500
        assert payload["seed"] == 9
        for key in ("mean", "std_dev", "median", "ci95_low", "ci95_high"):
            assert isinstance(payload[key], float)
        assert payload["ci95_low"] <= payload["mean"] <= payload["ci95_high"]

    def test_json_output_reproducible_with_seed(self, capsys):
        argv = ["bernoulli", "--p", "0.5", "-n", "1000", "-s", "3", "--json"]
        mcsim.main(argv)
        first = capsys.readouterr().out
        mcsim.main(argv)
        second = capsys.readouterr().out
        assert first == second

    def test_subprocess_entry_point_smoke(self):
        proc = run_cli(["normal", "-n", "10000", "-s", "42"])
        assert proc.returncode == 0, proc.stderr
        assert "normal" in proc.stdout
