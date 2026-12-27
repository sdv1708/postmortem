"""Confidence intervals for values that come in clusters, such as the repeats of one fault."""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Hashable, Iterable
from statistics import quantiles

_RESAMPLES = 10_000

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
    distinct = {value for _, value in values}
    if distinct not in ({0.0}, {1.0}):
        return bootstrap_interval(values)
    # All resamples are equal here, so a bootstrap would claim certainty. This is the exact
    # binomial limit, with each cluster as 1 trial.
    limit = 0.025 ** (1 / len(_clusters(values)))
    return (limit, 1.0) if distinct == {1.0} else (0.0, 1 - limit)


def _clusters(values: Iterable[tuple[Hashable, float]]) -> list[list[float]]:
    clusters = defaultdict(list)
    for cluster, value in values:
        clusters[cluster].append(value)
    return list(clusters.values())
