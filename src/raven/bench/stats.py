"""Paired bootstrap for comparing two variants question by question. Pure, seeded."""

import numpy as np


def paired_bootstrap(
    a: list[float], b: list[float], resamples: int = 10_000, seed: int = 0
) -> tuple[float, float, float]:
    """(mean of a - b, 2.5th percentile, 97.5th percentile) over questions resampled with
    replacement. An interval that does not contain zero is a real difference."""
    if len(a) != len(b):
        raise ValueError("a and b must score the same questions")
    if not a:
        return 0.0, 0.0, 0.0
    diff = np.asarray(a, dtype=float) - np.asarray(b, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(diff), size=(resamples, len(diff)))
    means = diff[idx].mean(axis=1)
    return float(diff.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def bootstrap_mean(
    values: list[float], resamples: int = 10_000, seed: int = 0
) -> tuple[float, float, float]:
    """(mean, 2.5th percentile, 97.5th percentile) of the mean over resampled questions."""
    if not values:
        return 0.0, 0.0, 0.0
    arr = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    means = arr[rng.integers(0, len(arr), size=(resamples, len(arr)))].mean(axis=1)
    return float(arr.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))
