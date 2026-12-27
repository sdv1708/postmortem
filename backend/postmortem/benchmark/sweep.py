"""A Sweep: one version on a set of Scenarios with repeats. A folder holds it and can resume it."""

from __future__ import annotations

import sqlite3
import subprocess
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
from decimal import Decimal
from itertools import islice
from pathlib import Path

from pydantic import Field

from ..investigation import ErrorCode, Failed, FileRecord, Record, Trajectory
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
    """The model of each Reasoning Role."""

    investigator: str


class Features(Record):
    """The switches of the optional parts. No part is optional yet, so each switch is an error."""


class Version(FileRecord):
    name: str
    models: Models
    features: Features = Features()


class CodeState(Record):
    commit: str
    uncommitted_changes: bool


class SweepPlan(FileRecord):
    version: Version
    repeats: int = Field(ge=1)
    scenarios: tuple[Scenario, ...] = Field(min_length=1)

    @property
    def keys(self) -> list[tuple[str, int]]:
        """The scenario id and the repeat number of each Investigation, in the order of work."""
        repeats = range(1, self.repeats + 1)
        return [(scenario.id, repeat) for repeat in repeats for scenario in self.scenarios]


class SweepResult(Score, CodeState, FileRecord):
    """One finished Investigation of a Sweep."""

    version: str
    scenario_id: str
    repeat: int
    cost_usd: Decimal
    latency_s: float
    steps: int


class SweepStoppedError(ValueError):
    """The Sweep cannot continue now. A resume runs the Investigations that have no result."""


class Sweep:
    def __init__(self, folder: Path, plan: SweepPlan) -> None:
        self.folder = folder
        self.plan = plan
        self.results = {
            key: SweepResult.load(path)
            for key in plan.keys
            if (path := self._path("results", *key)).is_file()
        }

    @classmethod
    def load(cls, folder: Path) -> Sweep:
        return cls(folder, SweepPlan.load(folder / _PLAN_FILE))

    @classmethod
    def start(cls, folder: Path, plan: SweepPlan) -> Sweep:
        """Return a new Sweep, or the stored one if the folder already holds this plan."""
        path = folder / _PLAN_FILE
        if path.exists() and SweepPlan.load(path) != plan:
            raise ValueError(
                f"{folder} holds a Sweep with another version, other scenarios, or other repeats."
            )
        return cls(folder, plan)

    @property
    def pending(self) -> list[tuple[str, int]]:
        return [key for key in self.plan.keys if key not in self.results]

    @property
    def by_scenario(self) -> list[tuple[Scenario, list[SweepResult]]]:
        """The results of all repeats of each Scenario. The Sweep must have no pending result."""
        repeats = range(1, self.plan.repeats + 1)
        return [
            (scenario, [self.results[scenario.id, repeat] for repeat in repeats])
            for scenario in self.plan.scenarios
        ]

    def run(
        self, investigate: Callable[[str], Trajectory], code: CodeState, parallel: int
    ) -> Iterator[SweepResult]:
        """Run each pending Investigation, and yield each result after a file holds it."""
        self.plan.save(self.folder / _PLAN_FILE)
        scenarios = {scenario.id: scenario for scenario in self.plan.scenarios}

        def finish(scenario_id: str, repeat: int) -> SweepResult:
            trajectory = investigate(scenario_id)
            trajectory.save(self._path("trajectories", scenario_id, repeat))
            result = SweepResult(
                **dict(_score(trajectory, scenarios[scenario_id])),
                **dict(code),
                version=self.plan.version.name,
                scenario_id=scenario_id,
                repeat=repeat,
                cost_usd=trajectory.cost_usd,
                latency_s=trajectory.duration_s,
                steps=len(trajectory.steps),
            )
            result.save(self._path("results", scenario_id, repeat))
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

    def _path(self, kind: str, scenario_id: str, repeat: int) -> Path:
        return self.folder / kind / f"{scenario_id}-{repeat}.json"


@contextmanager
def _lock(folder: Path) -> Iterator[None]:
    """Keep other processes out. SQLite gives a file lock that ends with the process."""
    with closing(sqlite3.connect(folder / "sweep.lock", timeout=0)) as lock:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            raise SweepStoppedError(f"Another process runs the Sweep in {folder}.") from error
        yield


def _score(trajectory: Trajectory, scenario: Scenario) -> Score:
    result = trajectory.result
    if not isinstance(result, Failed):
        return score(Answer.from_result(scenario.id, result), scenario)
    never_answered = len(trajectory.steps) == 1 and result.code in _PROVIDER_FAULTS
    if never_answered or result.code is ErrorCode.QUOTA_SPENT:
        # Such as a wrong key. Each next Investigation would fail too, whatever the version does.
        raise SweepStoppedError(f"{result.reason} Fix this, then run the same command again.")
    return Score(outcome=Outcome.FAILED, problem=f"{result.code}: {result.reason}")


def code_state(folder: Path = _BACKEND) -> CodeState:
    """Return the commit of the code, and whether the folder differs from it."""

    def git(*arguments: str) -> str:
        done = subprocess.run(["git", *arguments], cwd=folder, capture_output=True, text=True)
        if done.returncode:
            raise ValueError(f"git cannot read the commit of {folder}: {done.stderr.strip()}")
        return done.stdout.strip()

    changes = git("status", "--porcelain", "--untracked-files=normal", "--", ".")
    return CodeState(commit=git("rev-parse", "HEAD"), uncommitted_changes=bool(changes))
