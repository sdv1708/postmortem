"""The tables of a Sweep and of the comparison of 2 Sweeps, each value with its interval."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from statistics import fmean

from .intervals import Interval, bootstrap_interval, share_interval
from .scorer import Outcome, score_notes
from .sweep import Sweep, SweepResult

# Below about 20 clusters, a cluster bootstrap gives an interval that is too narrow.
_FEW_CLUSTERS = 20
# The title of the columns that join all Sweeps of a report.
_ALL = "all"


@dataclass(frozen=True)
class _Metric:
    name: str
    read: Callable[[SweepResult], float]
    # How the repeats of one Scenario become 1 value.
    combine: Callable[[Sequence[float]], float] = fmean
    text: str = "{:{sign}.1%}"
    is_share: bool = True

    def values(self, sweep: Sweep) -> list[float]:
        """Return 1 value for each Scenario."""
        return [
            float(self.combine([self.read(result) for result in results]))
            for _, results in sweep.by_scenario
        ]

    def show(self, value: float, sign: str = "") -> str:
        return self.text.format(value, sign=sign)

    def show_interval(self, interval: Interval | None, sign: str = "") -> str:
        if interval is None:
            return "none: 1 cluster"
        return " to ".join(self.show(limit, sign) for limit in interval)


_METRICS = (
    _Metric("strict match", lambda result: result.strict_match),
    _Metric("component@1", lambda result: result.component_match_at_1),
    _Metric("consistency", lambda result: result.strict_match, combine=min),
    _Metric("inconclusive", lambda result: result.outcome is Outcome.INCONCLUSIVE),
    _Metric("failed", lambda result: result.outcome is Outcome.FAILED),
    _Metric("cost", lambda result: float(result.cost_usd), text="USD {:{sign}.5f}", is_share=False),
    _Metric("latency", lambda result: result.latency_s, text="{:{sign}.1f} s", is_share=False),
)
# "z" prints a negative zero as +0.0.
_SIGN = "+z"


def sweep_report(sweeps: Sequence[Sweep]) -> str:
    """Show each Sweep in its own columns. With 2 Sweeps or more, the last columns show all."""
    names = [sweep.folder.resolve().name for sweep in sweeps]
    if len({*names, _ALL}) <= len(names):
        raise ValueError(f"Each Sweep folder needs its own name, and not {_ALL!r}.")
    joined = Sweep.join(sweeps)
    columns = dict(zip(names, sweeps)) | ({_ALL: joined} if len(sweeps) > 1 else {})
    rows = [("metric", *(cell for name in columns for cell in (name, "95% interval")))]
    for metric in _METRICS:
        cells = (cell for sweep in columns.values() for cell in _cells(metric, sweep))
        rows.append((metric.name, *cells))
    return "\n".join(
        [
            *map(_describe, sweeps),
            "",
            *_table(rows),
            "",
            *(f"{name}: {_totals(sweep)}" for name, sweep in columns.items()),
            *_notes(columns),
        ]
    )


def _cells(metric: _Metric, sweep: Sweep) -> tuple[str, str]:
    """Return the value of a metric and its interval."""
    values = metric.values(sweep)
    interval_of = share_interval if metric.is_share else bootstrap_interval
    interval = interval_of(zip(_cluster_labels(sweep), values))
    return metric.show(fmean(values)), metric.show_interval(interval)


def _totals(sweep: Sweep) -> str:
    results = sweep.results.values()
    outcomes = Counter(result.outcome for result in results)
    counts = ", ".join(f"{outcomes[outcome]} {outcome}" for outcome in Outcome)
    cost = sum((result.cost_usd for result in results), Decimal(0))
    return f"{_size(sweep)} Outcomes: {counts}. Total cost: USD {cost:f}"


def comparison_report(before: Sweep, after: Sweep) -> str:
    """Compare 2 Sweeps with the difference of each Scenario, so its difficulty has no effect."""
    for sweep in (before, after):
        sweep.check_complete()
    if (before.plan.scenarios, before.plan.repeats) != (after.plan.scenarios, after.plan.repeats):
        raise ValueError("The Sweeps do not have the same scenarios and the same repeats.")

    rows = [("metric", "before", "after", "difference", "95% interval")]
    for metric in _METRICS:
        old, new = metric.values(before), metric.values(after)
        differences = [b - a for a, b in zip(old, new)]
        interval = bootstrap_interval(zip(_cluster_labels(before), differences))
        rows.append(
            (
                metric.name,
                metric.show(fmean(old)),
                metric.show(fmean(new)),
                metric.show(fmean(differences), _SIGN),
                metric.show_interval(interval, _SIGN),
            )
        )
    return "\n".join(
        [
            f"Before: {_describe(before)}",
            f"After:  {_describe(after)}",
            _size(before),
            "",
            *_table(rows),
            "",
            "The difference is after minus before. For a share, it is in percentage points.",
            *_notes({"both Sweeps": before}),
        ]
    )


def _cluster_labels(sweep: Sweep) -> list[tuple[str, str]]:
    """Cases with the same component and fault type repeat one fault, so they are 1 cluster."""
    return [
        (scenario.root_cause_component, scenario.provenance.fault_type)
        for scenario in sweep.plan.scenarios
    ]


def _describe(sweep: Sweep) -> str:
    states = dict.fromkeys(
        f"{result.commit[:8]}{' with uncommitted changes' if result.uncommitted_changes else ''}"
        for result in sweep.results.values()
    )
    mixed = " (more than one state of the code)" if len(states) > 1 else ""
    return f"{sweep.plan.version.name}, commit {', '.join(states)}{mixed}, in {sweep.folder}"


def _size(sweep: Sweep) -> str:
    counts = len(sweep.plan.scenarios), sweep.plan.repeats, len(set(_cluster_labels(sweep)))
    return "Scenarios: {}. Repeats: {}. Clusters: {}.".format(*counts)


def _notes(columns: dict[str, Sweep]) -> list[str]:
    scenarios = (scenario for sweep in columns.values() for scenario in sweep.plan.scenarios)
    notes = list(score_notes(scenarios))
    few = [n for n, sweep in columns.items() if len(set(_cluster_labels(sweep))) < _FEW_CLUSTERS]
    if few:
        notes.append(
            f"Fewer than {_FEW_CLUSTERS} clusters in {', '.join(few)}:"
            " the real intervals are probably wider."
        )
    return notes


def _table(rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(map(len, column)) for column in zip(*rows)]
    return [
        "  ".join(f"{cell:<{width}}" for cell, width in zip(row, widths)).rstrip() for row in rows
    ]
