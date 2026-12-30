"""A Sweep: one version on a set of Scenarios with repeats. A folder holds it and can resume it."""

from __future__ import annotations

import sqlite3
import subprocess
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import islice
from pathlib import Path

from pydantic import Field, model_validator

from ..investigation import ErrorCode, Failed, Features, FileRecord, Record, Trajectory
from . import restart_rule
from .baseline_chain import ChainOptions, ChainRun, score_run
from .scenario import Scenario
from .scorer import Answer, Outcome, Score, score

_BACKEND = Path(__file__).parents[2]
_PLAN_FILE = "sweep.json"
_PROVIDER_FAULTS = {
    ErrorCode.RATE_LIMITED,
    ErrorCode.TIMEOUT,
    ErrorCode.CONNECTION_FAILED,
    ErrorCode.PROVIDER_ERROR,
    ErrorCode.REQUEST_REJECTED,
}


class Models(Record):
    """The model of each Reasoning Role. The Baseline Chain uses one model for all its roles."""

    investigator: str


class Version(FileRecord):
    name: str
    models: Models
    features: Features = Features()
    # If set, the version is the Baseline Chain and not the Investigator.
    baseline_chain: ChainOptions | None = None

    @model_validator(mode="after")
    def _check_features(self) -> Version:
        has_model = self.models.investigator != restart_rule.NAME and self.baseline_chain is None
        if self.features != Features() and not has_model:
            raise ValueError("The restart rule and the Baseline Chain have no switches.")
        return self


class CodeState(Record):
    commit: str
    uncommitted_changes: bool


class SweepPlan(FileRecord):
    version: Version
    repeats: int = Field(ge=1)
    scenarios: tuple[Scenario, ...] = Field(min_length=1)
    held_out: bool = False

    @property
    def keys(self) -> list[tuple[str, int]]:
        """The scenario id and the repeat number of each Investigation, in the order of work."""
        repeats = range(1, self.repeats + 1)
        return [(scenario.id, repeat) for repeat in repeats for scenario in self.scenarios]


class SweepResult(Score, CodeState, FileRecord):
    """One finished Investigation of a Sweep, or one finished run of the Baseline Chain."""

    version: str
    scenario_id: str
    repeat: int
    cost_usd: Decimal
    latency_s: float
    steps: int


class SweepStoppedError(ValueError):
    """The Sweep cannot continue now. A resume runs the Investigations that have no result."""


@dataclass
class Sweep:
    folder: Path
    plan: SweepPlan
    results: dict[tuple[str, int], SweepResult]

    @classmethod
    def load(cls, folder: Path) -> Sweep:
        return cls._with_stored_results(folder, SweepPlan.load(folder / _PLAN_FILE))

    @classmethod
    def join(cls, parts: Sequence[Sweep]) -> Sweep:
        """Return the complete Sweeps of the splits as one Sweep. It is not stored."""
        for part in parts:
            part.check_complete()
        plan = parts[0].plan
        if any((p.plan.version, p.plan.repeats) != (plan.version, plan.repeats) for p in parts):
            raise ValueError("The Sweeps do not have one version and the same repeats.")
        scenarios = tuple(scenario for part in parts for scenario in part.plan.scenarios)
        if len({scenario.id for scenario in scenarios}) < len(scenarios):
            raise ValueError("The Sweeps hold a scenario more than one time.")
        results = {key: result for part in parts for key, result in part.results.items()}
        joined = SweepPlan(version=plan.version, repeats=plan.repeats, scenarios=scenarios)
        return cls(parts[0].folder.parent, joined, results)

    @classmethod
    def start(cls, folder: Path, plan: SweepPlan) -> Sweep:
        """Return a new Sweep, or the stored one if the folder already holds this plan."""
        path = folder / _PLAN_FILE
        if path.exists() and SweepPlan.load(path) != plan:
            raise ValueError(
                f"{folder} holds a Sweep with another version, other repeats, or another scenario set."
            )
        return cls._with_stored_results(folder, plan)

    @classmethod
    def _with_stored_results(cls, folder: Path, plan: SweepPlan) -> Sweep:
        paths = {key: _file(folder, "results", *key) for key in plan.keys}
        results = {k: SweepResult.load(path) for k, path in paths.items() if path.is_file()}
        return cls(folder, plan, results)

    def by_size(self) -> dict[int, Sweep]:
        """Return one Sweep for each size, or none if a Scenario has no size. They are not stored."""
        groups = defaultdict(list)
        for scenario in self.plan.scenarios:
            groups[scenario.line_count].append(scenario)
        return {} if None in groups else {size: self._part(groups[size]) for size in sorted(groups)}

    def _part(self, scenarios: Sequence[Scenario]) -> Sweep:
        plan = self.plan.model_copy(update={"scenarios": tuple(scenarios)})
        results = {key: self.results[key] for key in plan.keys if key in self.results}
        return replace(self, plan=plan, results=results)

    @property
    def pending(self) -> list[tuple[str, int]]:
        return [key for key in self.plan.keys if key not in self.results]

    def check_complete(self) -> None:
        if self.pending:
            count = f"{len(self.results)} of {len(self.plan.keys)}"
            raise ValueError(f"{self.folder} has only {count} results. Resume that Sweep first.")

    @property
    def by_scenario(self) -> list[tuple[Scenario, list[SweepResult]]]:
        """The results of all repeats of each Scenario. The Sweep must have no pending result."""
        repeats = range(1, self.plan.repeats + 1)
        return [
            (scenario, [self.results[scenario.id, repeat] for repeat in repeats])
            for scenario in self.plan.scenarios
        ]

    def run(
        self, investigate: Callable[[str], Trajectory | ChainRun], code: CodeState, parallel: int
    ) -> Iterator[SweepResult]:
        """Run each pending Investigation, and yield each result after a file holds it."""
        self.plan.save(self.folder / _PLAN_FILE)
        scenarios = {scenario.id: scenario for scenario in self.plan.scenarios}

        def finish(scenario_id: str, repeat: int) -> SweepResult:
            run = investigate(scenario_id)
            # The trace page reads each file in the folder of the Trajectories.
            kind = "chain_runs" if isinstance(run, ChainRun) else "trajectories"
            run.save(_file(self.folder, kind, scenario_id, repeat))
            result = SweepResult(
                **dict(_score(run, scenarios[scenario_id])),
                **dict(code),
                version=self.plan.version.name,
                scenario_id=scenario_id,
                repeat=repeat,
                cost_usd=run.cost_usd,
                latency_s=run.duration_s,
                steps=len(run.steps),
            )
            result.save(_file(self.folder, "results", scenario_id, repeat))
            return result

        waiting, active = iter(self.pending), set()
        # After an error, no other Investigation starts, and those in progress store their result.
        with _lock(self.folder), ThreadPoolExecutor(parallel) as pool:
            while True:
                free = parallel - len(active)
                active |= {pool.submit(finish, *key) for key in islice(waiting, free)}
                if not active:
                    return
                # Windows delays Ctrl+C until a wait ends, so each wait is short.
                done, active = wait(active, timeout=0.5, return_when=FIRST_COMPLETED)
                for each in done:
                    result = each.result()
                    self.results[result.scenario_id, result.repeat] = result
                    yield result


def _file(folder: Path, kind: str, scenario_id: str, repeat: int) -> Path:
    return folder / kind / f"{scenario_id}-{repeat}.json"


@contextmanager
def _lock(folder: Path) -> Iterator[None]:
    """Keep other processes out. SQLite gives a file lock that ends with the process."""
    with closing(sqlite3.connect(folder / "sweep.lock", timeout=0)) as lock:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            raise SweepStoppedError(f"Another process runs the Sweep in {folder}.") from error
        yield


def _score(run: Trajectory | ChainRun, scenario: Scenario) -> Score:
    _check_provider(run)
    if isinstance(run, ChainRun):
        return score_run(run, scenario)
    result = run.result
    if not isinstance(result, Failed):
        return score(Answer.from_result(scenario.id, result), scenario)
    return Score(outcome=Outcome.FAILED, problem=f"{result.code}: {result.reason}")


def _check_provider(run: Trajectory | ChainRun) -> None:
    """Stop the Sweep on a fault such as a wrong key, which each next run would hit too."""
    calls = run.model_calls
    code = calls[-1].error_code if calls else None
    never_answered = code in _PROVIDER_FAULTS and all(call.error_code for call in calls)
    # One run of the chain can use the token quota of some minutes, so this is not its fault.
    chain_waits = isinstance(run, ChainRun) and code is ErrorCode.RATE_LIMITED
    if never_answered or chain_waits or code is ErrorCode.QUOTA_SPENT:
        raise SweepStoppedError(
            "The provider cannot answer now, and this run has no result."
            f" Last error: {calls[-1].error_message} Fix this, then run the same command again."
        )


def code_state(folder: Path = _BACKEND) -> CodeState:
    """Return the commit of the code, and whether the folder differs from it."""

    def git(*arguments: str) -> str:
        done = subprocess.run(["git", *arguments], cwd=folder, capture_output=True, text=True)
        if done.returncode:
            raise ValueError(f"git cannot read the commit of {folder}: {done.stderr.strip()}")
        return done.stdout.strip()

    changes = git("status", "--porcelain", "--untracked-files=normal", "--", ".")
    return CodeState(commit=git("rev-parse", "HEAD"), uncommitted_changes=bool(changes))
