"""The tables of a Sweep, of the comparison of 2 Sweeps, and of many versions."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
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
    # The Baseline Chain has no typed fields, so code cannot score a strict match.
    needs_typed_fields: bool = False
    needs_gold_lines: bool = False
    # The table of versions is too wide to show each interval.
    interval_in_table: bool = False

    def scores(self, sweep: Sweep) -> bool:
        if self.needs_typed_fields and sweep.plan.version.baseline_chain:
            return False
        return not self.needs_gold_lines or all(each.gold_lines for each in sweep.plan.scenarios)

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
    _Metric(
        "strict match",
        lambda result: result.strict_match,
        needs_typed_fields=True,
        interval_in_table=True,
    ),
    _Metric("component@1", lambda result: result.component_match_at_1, interval_in_table=True),
    _Metric(
        "consistency", lambda result: result.strict_match, combine=min, needs_typed_fields=True
    ),
    _Metric(
        "gold line recall",
        # An Investigation with no hypothesis cites no gold line.
        lambda result: result.gold_line_recall or 0.0,
        needs_typed_fields=True,
        needs_gold_lines=True,
    ),
    _Metric("inconclusive", lambda result: result.outcome is Outcome.INCONCLUSIVE),
    _Metric("failed", lambda result: result.outcome is Outcome.FAILED),
    _Metric("rejected", lambda result: result.outcome is Outcome.REJECTED),
    _Metric("cost", lambda result: float(result.cost_usd), text="USD {:{sign}.5f}", is_share=False),
    _Metric("latency", lambda result: result.latency_s, text="{:{sign}.1f} s", is_share=False),
)
_NOT_SCORED = "not scored"
# "z" prints a negative zero as +0.0.
_SIGN = "+z"


def sweep_report(sweeps: Sequence[Sweep]) -> str:
    """Show each Sweep in its own columns, or each size of one Sweep.

    With 2 or more of them, the last columns show all.
    """
    names = [sweep.folder.resolve().name for sweep in sweeps]
    if len({*names, _ALL}) <= len(names):
        raise ValueError(f"Each Sweep folder needs its own name, and not {_ALL!r}.")
    joined = Sweep.join(sweeps)
    sizes = sweeps[0].by_size() if len(sweeps) == 1 else {}
    columns = {f"{size:,} lines": part for size, part in sizes.items()} or dict(zip(names, sweeps))
    if len(columns) > 1:
        columns[_ALL] = joined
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
            *_chain_notes(sweeps),
        ]
    )


def _cells(metric: _Metric, sweep: Sweep) -> tuple[str, str]:
    """Return the value of a metric and its interval."""
    if not metric.scores(sweep):
        return _NOT_SCORED, ""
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
    _check_scenarios((before, after))
    if before.plan.repeats != after.plan.repeats:
        raise ValueError("The Sweeps do not have the same repeats.")

    rows = [("metric", "before", "after", "difference", "95% interval")]
    for metric in _METRICS:
        if not (metric.scores(before) and metric.scores(after)):
            values = (_cells(metric, sweep)[0] for sweep in (before, after))
            rows.append((metric.name, *values, _NOT_SCORED, ""))
            continue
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
            *_chain_notes((before, after)),
        ]
    )


def table_report(sweeps: Sequence[Sweep]) -> str:
    """Show one row for each version, on the same scenarios. The repeats can differ."""
    _check_scenarios(sweeps)
    header = ["version", "repeats"]
    for metric in _METRICS:
        header += [metric.name, "95% interval"] if metric.interval_in_table else [metric.name]
    rows = [header]
    for sweep in sweeps:
        row = [sweep.plan.version.name, str(sweep.plan.repeats)]
        for metric in _METRICS:
            value, interval = _cells(metric, sweep)
            row += [value, interval or "-"] if metric.interval_in_table else [value]
        rows.append(row)
    return "\n".join(
        [
            *map(_describe, sweeps),
            "",
            *_table(rows),
            "",
            *(f"{sweep.plan.version.name}: {_totals(sweep)}" for sweep in sweeps),
            *_notes({"each row": sweeps[0]}),
            *_chain_notes(sweeps),
        ]
    )


def _check_scenarios(sweeps: Sequence[Sweep]) -> None:
    for sweep in sweeps:
        sweep.check_complete()
        if sweep.plan.scenarios != sweeps[0].plan.scenarios:
            raise ValueError("The Sweeps do not have the same scenarios.")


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


def _chain_notes(sweeps: Iterable[Sweep]) -> list[str]:
    chains = (sweep.plan.version.baseline_chain for sweep in sweeps)
    return list(dict.fromkeys(note for chain in chains if chain for note in chain.notes))


def _table(rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(map(len, column)) for column in zip(*rows)]
    return [
        "  ".join(f"{cell:<{width}}" for cell, width in zip(row, widths)).rstrip() for row in rows
    ]
