"""Core Monte Carlo sampling and statistics logic for mcsim.

This module is dependency-free (standard library only) and can be imported
and reused independently of the command line interface in ``mcsim.py``::

    from mcsim_core import run_experiment

    result = run_experiment("normal", {"mu": 0.0, "sigma": 1.0}, n=10000, seed=42)
    print(result.mean, result.ci95_low, result.ci95_high)

Supported distributions: ``uniform``, ``normal``, ``exponential``,
``bernoulli``. Sampling is driven by a dedicated ``random.Random(seed)``
instance, so the same seed always produces the same draws and statistics.
"""
from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass
from typing import Optional

#: z-score of a two-sided 95% confidence interval (normal approximation).
Z_95 = 1.96

#: Names of the supported probability distributions.
DISTRIBUTIONS = ("uniform", "normal", "exponential", "bernoulli")

#: Default parameters applied when the caller omits them.
DEFAULT_PARAMS = {
    "uniform": {"a": 0.0, "b": 1.0},
    "normal": {"mu": 0.0, "sigma": 1.0},
    "exponential": {"lam": 1.0},
    "bernoulli": {"p": 0.5},
}


@dataclass(frozen=True)
class ExperimentResult:
    """Outcome of one Monte Carlo experiment.

    Attributes:
        distribution: Name of the sampled distribution.
        params: Effective (validated, defaults merged) distribution parameters.
        samples: Number of draws (N).
        seed: Random seed used; ``None`` means non-deterministic.
        mean: Sample mean.
        std_dev: Sample standard deviation (Bessel-corrected, n-1).
        median: Sample median.
        ci95_low: Lower bound of the 95% confidence interval of the mean.
        ci95_high: Upper bound of the 95% confidence interval of the mean.
    """

    distribution: str
    params: dict
    samples: int
    seed: Optional[int]
    mean: float
    std_dev: float
    median: float
    ci95_low: float
    ci95_high: float

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary of the result."""
        return {
            "distribution": self.distribution,
            "params": dict(self.params),
            "samples": self.samples,
            "seed": self.seed,
            "mean": self.mean,
            "std_dev": self.std_dev,
            "median": self.median,
            "ci95_low": self.ci95_low,
            "ci95_high": self.ci95_high,
        }


def validate_params(distribution: str, params: Optional[dict] = None) -> dict:
    """Validate and normalize parameters for a distribution.

    Missing keys are filled from ``DEFAULT_PARAMS``; all values are
    converted to ``float``.

    Args:
        distribution: One of ``DISTRIBUTIONS``.
        params: Caller-supplied parameter overrides, or ``None``.

    Returns:
        A new dict with the complete, validated float parameters.

    Raises:
        ValueError: If the distribution name is unknown, an unknown
            parameter key is given, or a constraint is violated
            (``a < b``, ``sigma > 0``, ``lam > 0``, ``0 <= p <= 1``).
    """
    if distribution not in DISTRIBUTIONS:
        raise ValueError(
            f"unknown distribution {distribution!r}; "
            f"choose from: {', '.join(DISTRIBUTIONS)}"
        )
    merged = dict(DEFAULT_PARAMS[distribution])
    if params:
        unknown = sorted(set(params) - set(merged))
        if unknown:
            raise ValueError(
                f"unknown parameter(s) for {distribution}: {', '.join(unknown)}"
            )
        merged.update(params)
    merged = {key: float(value) for key, value in merged.items()}

    if distribution == "uniform" and not merged["a"] < merged["b"]:
        raise ValueError(f"uniform requires a < b, got a={merged['a']}, b={merged['b']}")
    if distribution == "normal" and not merged["sigma"] > 0.0:
        raise ValueError(f"normal requires sigma > 0, got sigma={merged['sigma']}")
    if distribution == "exponential" and not merged["lam"] > 0.0:
        raise ValueError(f"exponential requires lam > 0, got lam={merged['lam']}")
    if distribution == "bernoulli" and not 0.0 <= merged["p"] <= 1.0:
        raise ValueError(f"bernoulli requires 0 <= p <= 1, got p={merged['p']}")
    return merged


def _validate_n(n: int) -> int:
    """Check that the sample count is a positive integer.

    Raises:
        TypeError: If ``n`` is not an ``int`` (booleans included).
        ValueError: If ``n`` is not positive.
    """
    if isinstance(n, bool) or not isinstance(n, int):
        raise TypeError(f"n must be an integer, got {type(n).__name__}")
    if n <= 0:
        raise ValueError(f"n must be a positive integer, got {n}")
    return n


def sample(
    distribution: str,
    params: Optional[dict] = None,
    n: int = 1,
    seed: Optional[int] = None,
) -> list:
    """Draw ``n`` samples from a probability distribution.

    Args:
        distribution: One of ``DISTRIBUTIONS``.
        params: Parameter overrides (see ``DEFAULT_PARAMS``); ``None`` for defaults.
        n: Number of draws; must be a positive integer.
        seed: Random seed. The same seed always yields the same draws;
            ``None`` gives non-deterministic output.

    Returns:
        A list of ``n`` floats (1.0/0.0 for bernoulli).

    Raises:
        TypeError: If ``n`` is not an integer.
        ValueError: If ``n`` is not positive or parameters are invalid.
    """
    n = _validate_n(n)
    p = validate_params(distribution, params)
    rng = random.Random(seed)
    if distribution == "uniform":
        return [rng.uniform(p["a"], p["b"]) for _ in range(n)]
    if distribution == "normal":
        return [rng.gauss(p["mu"], p["sigma"]) for _ in range(n)]
    if distribution == "exponential":
        return [rng.expovariate(p["lam"]) for _ in range(n)]
    # bernoulli
    probability = p["p"]
    return [1.0 if rng.random() < probability else 0.0 for _ in range(n)]


def compute_stats(samples: list) -> dict:
    """Compute summary statistics for a list of samples.

    The 95% confidence interval is the normal-approximation interval of
    the sample mean: ``mean +/- 1.96 * std_dev / sqrt(n)``.

    Args:
        samples: Non-empty sequence of numbers.

    Returns:
        Dict with keys ``mean``, ``std_dev``, ``median``, ``ci95_low``,
        ``ci95_high``.

    Raises:
        ValueError: If ``samples`` is empty.
    """
    data = list(samples)
    if not data:
        raise ValueError("cannot compute statistics of an empty sample set")
    count = len(data)
    mean = statistics.fmean(data)
    std_dev = statistics.stdev(data) if count >= 2 else 0.0
    median = statistics.median(data)
    half_width = Z_95 * std_dev / math.sqrt(count)
    return {
        "mean": mean,
        "std_dev": std_dev,
        "median": median,
        "ci95_low": mean - half_width,
        "ci95_high": mean + half_width,
    }


def run_experiment(
    distribution: str,
    params: Optional[dict] = None,
    n: int = 1000,
    seed: Optional[int] = None,
) -> ExperimentResult:
    """Run one Monte Carlo experiment: sample N times and summarize.

    Args:
        distribution: One of ``DISTRIBUTIONS``.
        params: Parameter overrides; ``None`` for defaults.
        n: Number of samples; must be a positive integer.
        seed: Random seed for reproducibility.

    Returns:
        An ``ExperimentResult`` with the effective parameters and statistics.

    Raises:
        TypeError: If ``n`` is not an integer.
        ValueError: If ``n`` is not positive or parameters are invalid.
    """
    validated = validate_params(distribution, params)
    draws = sample(distribution, validated, n, seed)
    stats = compute_stats(draws)
    return ExperimentResult(
        distribution=distribution,
        params=validated,
        samples=len(draws),
        seed=seed,
        **stats,
    )
