from __future__ import annotations

import pytest

from postmortem.benchmark.intervals import bootstrap_interval, share_interval


def test_the_interval_treats_a_cluster_as_one_observation():
    values = [("a", 0.0)] * 10 + [("b", 1.0)] * 10

    # A resample has only a (25%), only b (25%), or both. So both limits are at the ends.
    assert bootstrap_interval(values) == (0.0, 1.0)

    # The same values with no clusters have a standard error of 0.112, so the limits are near 0.28
    # and 0.72.
    low, high = bootstrap_interval([(index, value) for index, (_, value) in enumerate(values)])
    assert (low, high) == pytest.approx((0.28, 0.72), abs=0.05)


def test_the_interval_of_many_clusters_agrees_with_the_normal_interval():
    values = [(number, float(number)) for number in range(1, 101)]

    # The mean is 50.5 and the standard error is 28.87 / 10, so the interval is 50.5 +- 5.66.
    assert bootstrap_interval(values) == pytest.approx((44.84, 56.16), abs=0.3)


def test_the_same_values_give_the_same_interval():
    values = [(number % 7, number**0.5) for number in range(40)]

    assert bootstrap_interval(values) == bootstrap_interval(values)


def test_one_cluster_has_no_interval():
    assert bootstrap_interval([("a", 1.0), ("a", 3.0)]) is None


@pytest.mark.parametrize(
    ("clusters", "limit"),
    # Published Clopper-Pearson limits for 3 of 3 and 10 of 10.
    [(3, 0.2924), (10, 0.6915)],
)
def test_a_share_with_no_spread_does_not_claim_certainty(clusters, limit):
    # Each cluster has 3 cases, and only the number of clusters counts.
    ones = [(number, 1.0) for number in range(clusters)] * 3
    zeros = [(number, 0.0) for number in range(clusters)] * 3

    assert share_interval(ones) == pytest.approx((limit, 1.0), abs=1e-4)
    assert share_interval(zeros) == pytest.approx((0.0, 1 - limit), abs=1e-4)
