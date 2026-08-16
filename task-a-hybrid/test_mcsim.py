"""mcsim 单元测试 — 基于 unittest（标准库，零依赖）。

覆盖 PLAN.md 第 4 节的 12 个用例：
  1-4  四种分布的采样正确性
  5    compute_stats 手算样本校验
  6-7  种子复现性 / 不同种子结果不同
  8-9  非法分布 / 非法参数
  10-12 CLI 层（JSON schema、文本输出、错误退出码）
"""

import contextlib
import io
import json
import math
import random
import unittest

import mcsim_core
import mcsim


class TestSampling(unittest.TestCase):
    """用例 1-4：四种分布的采样行为。"""

    def test_uniform_range(self):
        """uniform(a=2, b=5) 采样 1000 次，所有样本落在 [2, 5] 内。"""
        rng = random.Random(1)
        samples = mcsim_core.sample("uniform", 1000, rng, a=2.0, b=5.0)
        self.assertEqual(len(samples), 1000)
        self.assertTrue(all(2.0 <= x <= 5.0 for x in samples))

    def test_normal_stats_convergence(self):
        """normal(mu=10, sigma=2) 采样 50000 次（固定种子），
        样本均值与 10 偏差 < 0.05，样本标准差与 2 偏差 < 0.05。"""
        rng = random.Random(42)
        samples = mcsim_core.sample("normal", 50000, rng, mu=10.0, sigma=2.0)
        stats = mcsim_core.compute_stats(samples)
        self.assertLess(abs(stats["mean"] - 10.0), 0.05)
        self.assertLess(abs(stats["std"] - 2.0), 0.05)

    def test_exponential_mean(self):
        """exponential(lambd=0.5) 大样本均值接近 1/λ = 2（容差 ±5%），且样本均 >= 0。"""
        rng = random.Random(1)
        samples = mcsim_core.sample("exponential", 100000, rng, lambd=0.5)
        self.assertTrue(all(x >= 0.0 for x in samples))
        mean = mcsim_core.compute_stats(samples)["mean"]
        self.assertLess(abs(mean - 2.0), 2.0 * 0.05)

    def test_bernoulli_values(self):
        """bernoulli(p=0.3) 样本只含 0/1，且均值（频率）与 0.3 偏差 < 0.03。"""
        rng = random.Random(1)
        samples = mcsim_core.sample("bernoulli", 10000, rng, p=0.3)
        self.assertTrue(set(samples) <= {0.0, 1.0})
        mean = mcsim_core.compute_stats(samples)["mean"]
        self.assertLess(abs(mean - 0.3), 0.03)


class TestStats(unittest.TestCase):
    """用例 5：统计量手算校验。"""

    def test_compute_stats_known_input(self):
        """对 [1, 2, 3, 4, 5]：mean=3、std=√2.5、median=3、
        ci95 = 3 ± 1.96·√2.5/√5。"""
        stats = mcsim_core.compute_stats([1.0, 2.0, 3.0, 4.0, 5.0])
        self.assertEqual(stats["n"], 5)
        self.assertAlmostEqual(stats["mean"], 3.0, places=12)
        self.assertAlmostEqual(stats["std"], math.sqrt(2.5), places=12)
        self.assertEqual(stats["median"], 3.0)
        margin = 1.96 * math.sqrt(2.5) / math.sqrt(5.0)
        self.assertAlmostEqual(stats["ci95"][0], 3.0 - margin, places=12)
        self.assertAlmostEqual(stats["ci95"][1], 3.0 + margin, places=12)


class TestReproducibility(unittest.TestCase):
    """用例 6-7：种子行为。"""

    def test_seed_reproducibility(self):
        """相同 distribution + n + seed + params 调两次 run_experiment，
        结果字典完全相等（含全部统计量）。"""
        kwargs = dict(distribution="normal", n=10000, seed=42, mu=1.0, sigma=0.5)
        r1 = mcsim_core.run_experiment(**kwargs)
        r2 = mcsim_core.run_experiment(**kwargs)
        self.assertEqual(r1, r2)

    def test_different_seeds_differ(self):
        """仅 seed 不同，统计量不完全相同（大样本下均值几乎必然不等）。"""
        r1 = mcsim_core.run_experiment("normal", 10000, seed=1)
        r2 = mcsim_core.run_experiment("normal", 10000, seed=2)
        self.assertNotEqual(r1["stats"]["mean"], r2["stats"]["mean"])


class TestValidation(unittest.TestCase):
    """用例 8-9：非法分布与非法参数。"""

    def test_invalid_distribution(self):
        """核心层抛 ValueError；CLI 传未知分布名退出码为 2。"""
        with self.assertRaises(ValueError):
            mcsim_core.sample("poisson", 100, random.Random(1))
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                mcsim.main(["poisson"])
        self.assertEqual(cm.exception.code, 2)

    def test_invalid_params(self):
        """sigma=0 / lambd=-1 / p=1.5 / a>=b / n=0 均抛 ValueError
        且消息包含对应参数名。"""
        cases = [
            (dict(distribution="normal", n=100, sigma=0.0), "sigma"),
            (dict(distribution="exponential", n=100, lambd=-1.0), "lambd"),
            (dict(distribution="bernoulli", n=100, p=1.5), "p"),
            (dict(distribution="uniform", n=100, a=5.0, b=2.0), "a"),
            (dict(distribution="normal", n=0), "n"),
        ]
        for kwargs, param_name in cases:
            with self.assertRaises(ValueError) as ctx:
                mcsim_core.run_experiment(**kwargs)
            self.assertIn(param_name, str(ctx.exception))


class TestCli(unittest.TestCase):
    """用例 10-12：CLI 层冒烟。"""

    def test_json_output_schema(self):
        """--json 输出的 stdout 可被 json.loads 解析，且字段齐全。"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mcsim.main(["normal", "-n", "100", "-s", "1", "--json"])
        data = json.loads(out.getvalue())
        for key in ("distribution", "params", "n", "seed", "stats"):
            self.assertIn(key, data)
        for key in ("mean", "std", "median", "ci95"):
            self.assertIn(key, data["stats"])

    def test_text_output_default(self):
        """不带 --json 时 stdout 含 "Mean:"、"95% CI:" 等关键行，且不是合法 JSON。"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mcsim.main(["normal", "-n", "100", "-s", "1"])
        text = out.getvalue()
        self.assertIn("Mean:", text)
        self.assertIn("95% CI:", text)
        with self.assertRaises(json.JSONDecodeError):
            json.loads(text)

    def test_cli_invalid_exit_code(self):
        """main(["normal", "--sigma", "0"]) 退出码非零且 stderr 有错误信息。"""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                mcsim.main(["normal", "--sigma", "0"])
        self.assertNotEqual(cm.exception.code, 0)
        self.assertIn("sigma", err.getvalue())


if __name__ == "__main__":
    unittest.main()
