"""test_mcsim.py — mcsim 蒙特卡洛模拟器的单元测试。

覆盖:
- 四种分布（uniform/normal/exponential/bernoulli）的采样
- 统计量（均值、标准差、中位数、95% 置信区间）的正确性
- 相同随机种子两次运行结果一致（可复现性）
- 非法参数（采样次数 0/负数、非法分布名、非法分布参数）报错
- 命令行入口冒烟测试（文本/JSON 输出、种子复现、非法输入退出码）
"""

import json
import random
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

import mcsim_core
from mcsim_core import (
    DISTRIBUTIONS,
    compute_statistics,
    run_experiment,
    sample_bernoulli,
    sample_distribution,
    sample_exponential,
    sample_normal,
    sample_uniform,
)

PROJECT_DIR = Path(__file__).resolve().parent
MCSIM_SCRIPT = PROJECT_DIR / "mcsim.py"


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    """以子进程方式运行 mcsim.py，返回 CompletedProcess。"""
    return subprocess.run(
        [sys.executable, str(MCSIM_SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=PROJECT_DIR,
        timeout=120,
    )


class TestSampling:
    """四种分布的采样：数量、取值范围、统计特征。"""

    def test_uniform_sample_count_and_range(self):
        rng = random.Random(123)
        samples = sample_uniform(rng, 1000, low=2.0, high=5.0)
        assert len(samples) == 1000
        assert all(2.0 <= x <= 5.0 for x in samples)

    def test_uniform_default_range_is_unit_interval(self):
        rng = random.Random(1)
        samples = sample_uniform(rng, 500)
        assert all(0.0 <= x <= 1.0 for x in samples)

    def test_normal_mean_and_std_close_to_params(self):
        rng = random.Random(42)
        samples = sample_normal(rng, 10000, mean=0.0, std=1.0)
        assert len(samples) == 10000
        assert statistics.mean(samples) == pytest.approx(0.0, abs=0.05)
        assert statistics.stdev(samples) == pytest.approx(1.0, abs=0.05)

    def test_normal_shifted_params(self):
        rng = random.Random(7)
        samples = sample_normal(rng, 10000, mean=5.0, std=2.0)
        assert statistics.mean(samples) == pytest.approx(5.0, abs=0.1)
        assert statistics.stdev(samples) == pytest.approx(2.0, abs=0.1)

    def test_exponential_nonnegative_and_mean_is_one_over_rate(self):
        rng = random.Random(9)
        samples = sample_exponential(rng, 10000, rate=2.0)
        assert len(samples) == 10000
        assert all(x >= 0.0 for x in samples)
        assert statistics.mean(samples) == pytest.approx(0.5, abs=0.05)

    def test_bernoulli_values_and_mean_approx_p(self):
        rng = random.Random(11)
        samples = sample_bernoulli(rng, 20000, p=0.3)
        assert len(samples) == 20000
        assert set(samples) <= {0, 1}
        assert statistics.mean(samples) == pytest.approx(0.3, abs=0.02)

    def test_sample_distribution_dispatches_all_distributions(self):
        for dist in DISTRIBUTIONS:
            samples = sample_distribution(dist, random.Random(5), 100)
            assert len(samples) == 100


class TestStatistics:
    """统计量计算：已知数据集的精确值与边界情况。"""

    def test_statistics_known_dataset(self):
        stats = compute_statistics([1, 2, 3, 4, 5])
        assert stats["mean"] == 3.0
        assert stats["std"] == pytest.approx(statistics.stdev([1, 2, 3, 4, 5]))
        assert stats["median"] == 3.0
        # 线性插值分位数: 2.5% -> 1.1, 97.5% -> 4.9
        assert stats["ci_low"] == pytest.approx(1.1)
        assert stats["ci_high"] == pytest.approx(4.9)
        assert stats["confidence_level"] == 0.95

    def test_statistics_single_sample(self):
        stats = compute_statistics([7.0])
        assert stats["mean"] == 7.0
        assert stats["std"] == 0.0
        assert stats["median"] == 7.0
        assert stats["ci_low"] == stats["ci_high"] == 7.0

    def test_statistics_empty_samples_raises(self):
        with pytest.raises(ValueError):
            compute_statistics([])

    def test_confidence_interval_contains_mean(self):
        rng = random.Random(3)
        samples = sample_normal(rng, 1000)
        stats = compute_statistics(samples)
        assert stats["ci_low"] <= stats["mean"] <= stats["ci_high"]


class TestReproducibility:
    """相同随机种子必须产生相同结果。"""

    def test_same_seed_same_samples(self):
        assert sample_normal(random.Random(42), 1000) == sample_normal(
            random.Random(42), 1000
        )

    def test_run_experiment_same_seed_same_statistics(self):
        first = run_experiment("normal", 1000, seed=42)
        second = run_experiment("normal", 1000, seed=42)
        assert first["samples"] == second["samples"]
        assert first["statistics"] == second["statistics"]

    def test_different_seed_different_samples(self):
        assert sample_normal(random.Random(1), 100) != sample_normal(
            random.Random(2), 100
        )


class TestValidation:
    """非法参数必须报错。"""

    @pytest.mark.parametrize("dist", DISTRIBUTIONS)
    def test_zero_samples_raises(self, dist):
        with pytest.raises(ValueError):
            sample_distribution(dist, random.Random(1), 0)

    @pytest.mark.parametrize("dist", DISTRIBUTIONS)
    def test_negative_samples_raises(self, dist):
        with pytest.raises(ValueError):
            sample_distribution(dist, random.Random(1), -5)

    def test_unknown_distribution_raises(self):
        with pytest.raises(ValueError, match="不支持的分布"):
            sample_distribution("poisson", random.Random(1), 10)

    def test_normal_nonpositive_std_raises(self):
        with pytest.raises(ValueError):
            sample_normal(random.Random(1), 10, std=0.0)
        with pytest.raises(ValueError):
            sample_normal(random.Random(1), 10, std=-1.0)

    def test_exponential_nonpositive_rate_raises(self):
        with pytest.raises(ValueError):
            sample_exponential(random.Random(1), 10, rate=0.0)
        with pytest.raises(ValueError):
            sample_exponential(random.Random(1), 10, rate=-2.0)

    def test_bernoulli_p_out_of_range_raises(self):
        with pytest.raises(ValueError):
            sample_bernoulli(random.Random(1), 10, p=1.5)
        with pytest.raises(ValueError):
            sample_bernoulli(random.Random(1), 10, p=-0.1)

    def test_uniform_low_above_high_raises(self):
        with pytest.raises(ValueError):
            sample_uniform(random.Random(1), 10, low=5.0, high=1.0)


class TestCli:
    """命令行入口冒烟测试。"""

    def test_cli_normal_smoke_output_contains_statistics(self):
        proc = _run_cli(
            "normal", "--mean", "0", "--std", "1", "--samples", "10000", "--seed", "42"
        )
        assert proc.returncode == 0, proc.stderr
        for key in ("Distribution", "Samples", "Seed", "Mean", "Std", "Median", "95% CI"):
            assert key in proc.stdout

    def test_cli_same_seed_identical_output(self):
        args = ("normal", "-n", "10000", "-s", "42")
        first = _run_cli(*args)
        second = _run_cli(*args)
        assert first.returncode == 0, first.stderr
        assert first.stdout == second.stdout

    def test_cli_json_output(self):
        proc = _run_cli("bernoulli", "--p", "0.5", "-n", "1000", "-s", "7", "--json")
        assert proc.returncode == 0, proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["distribution"] == "bernoulli"
        assert payload["samples"] == 1000
        assert payload["seed"] == 7
        assert payload["params"] == {"p": 0.5}
        for key in ("mean", "std", "median", "ci_low", "ci_high", "confidence_level"):
            assert key in payload["statistics"]

    def test_cli_zero_samples_exits_nonzero_with_message(self):
        proc = _run_cli("normal", "-n", "0", "-s", "1")
        assert proc.returncode != 0
        assert "必须为正整数" in proc.stderr

    def test_cli_unknown_distribution_exits_nonzero(self):
        proc = _run_cli("poisson", "-n", "10")
        assert proc.returncode != 0
