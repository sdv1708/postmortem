"""Confidence intervals for values that come in clusters, such as the repeats of one fault."""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Hashable, Iterable
from math import sqrt
from statistics import NormalDist, fmean, quantiles

_RESAMPLES = 10_000
_Z = NormalDist().inv_cdf(0.975)

Interval = tuple[float, float]


def bootstrap_interval(values: Iterable[tuple[Hashable, float]]) -> Interval | None:
    """Return the 95% interval of the mean. It draws full clusters, so 1 cluster gives None."""
    clusters = _clusters(values)
    if len(clusters) < 2:
        return None
    totals = [(sum(cluster), len(cluster)) for cluster in clusters]
    # A fixed seed, so that the same results always print the same interval.
    draw = random.Random(0).choices
    means = []
    for _ in range(_RESAMPLES):
        sums, counts = zip(*draw(totals, k=len(totals)))
        means.append(sum(sums) / sum(counts))
    # Each of the 40 parts holds 2.5%.
    cuts = quantiles(means, n=40, method="inclusive")
    return cuts[0], cuts[-1]


def share_interval(values: Iterable[tuple[Hashable, float]]) -> Interval | None:
    """Return the 95% interval of a share, where each value is from 0 to 1."""
    values = list(values)
    means = [fmean(cluster) for cluster in _clusters(values)]
    if max(means) - min(means) > 1e-9:
        return bootstrap_interval(values)
    # Each resample is equal here, so a bootstrap would claim certainty. This is the Wilson
    # interval, with each cluster as 1 trial.
    share, trials, z2 = means[0], len(means), _Z**2
    center = share + z2 / (2 * trials)
    margin = _Z * sqrt(share * (1 - share) / trials + z2 / (4 * trials**2))
    scale = 1 + z2 / trials
    return max(0.0, (center - margin) / scale), min(1.0, (center + margin) / scale)


def _clusters(values: Iterable[tuple[Hashable, float]]) -> list[list[float]]:
    clusters = defaultdict(list)
    for cluster, value in values:
        clusters[cluster].append(value)
    return list(clusters.values())
