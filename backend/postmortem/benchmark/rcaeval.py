"""Turns a case of an RCAEval RE3 archive into a Scenario and its evidence files (ADR 0051)."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

from ..investigation import FaultCategory
from .scenario import Provenance, Scenario, Tier

DATASET = "RCAEval RE3"
RECORD_URL = "https://zenodo.org/records/14590730"
# The md5 of each archive that the Zenodo record publishes.
ARCHIVE_MD5 = {
    "RE3-OB.zip": "96947589084348f9d12cba370313458e",
    "RE3-SS.zip": "467964eddb2a4fef4d6486c4679e749b",
    "RE3-TT.zip": "ae1eb5906fb4d13a16a6a5e58faaf30b",
}

# All 5 are faults in the source code, and logs cannot separate them (ADR 0050).
FAULT_CATEGORIES = {
    "f1": FaultCategory.CODE_DEFECT,  # incorrect parameter values
    "f2": FaultCategory.CODE_DEFECT,  # missing parameters
    "f3": FaultCategory.CODE_DEFECT,  # missing function call
    "f4": FaultCategory.CODE_DEFECT,  # incorrect return values
    "f5": FaultCategory.CODE_DEFECT,  # missing exception handlers
}
CATEGORY_NOTE = (
    f"All RE3 cases share one Fault Category ({FaultCategory.CODE_DEFECT}),"
    " so the category does not separate answers on RE3."
)
# In 26 of the 30 RE3-OB cases, a new error message appears 7 to 42 s after the injection.
ONSET_TOLERANCE_S = 60

# RE3-TT holds a second batch of one fault in a folder such as ts-route-service_f3_1.
_CASE_FILE = re.compile(
    r"(?P<path>[^/]+/(?P<service>[^/_]+)_(?P<fault>f\d)(?:_\d+)?/\d+)/inject_time\.txt"
)


@dataclass(frozen=True)
class Case:
    path: str
    service: str
    fault: str

    @property
    def scenario_id(self) -> str:
        # Digits only: a hexadecimal id can hold "f1" by chance.
        digest = hashlib.sha256(self.path.encode()).digest()
        return f"re3-{int.from_bytes(digest[:8]) % 10**10:010}"


class UnknownCaseError(LookupError):
    """The archive has no case with this scenario id."""


class Archive:
    def __init__(self, zip_file: ZipFile, name: str) -> None:
        self._zip = zip_file
        self._name = name
        matches = (_CASE_FILE.fullmatch(entry) for entry in sorted(zip_file.namelist()))
        cases = [Case(m["path"], m["service"], m["fault"]) for m in matches if m]
        self.cases = {case.scenario_id: case for case in cases}

    def convert(self, scenario_id: str, out: Path) -> Scenario:
        """Write evidence/ID/CONTAINER.log files and ground_truth/ID.json below the folder."""
        case = self.cases.get(scenario_id)
        if case is None:
            raise UnknownCaseError(f"The archive has no case with the id {scenario_id!r}.")
        logs = self._logs(case)
        truth = out / "ground_truth" / f"{scenario_id}.json"
        scenario = Scenario(
            id=scenario_id,
            tier=Tier.REAL_TELEMETRY,
            components=tuple(sorted(logs)),
            root_cause_component=case.service,
            fault_category=FAULT_CATEGORIES[case.fault],
            onset_time=self._inject_time(case),
            onset_tolerance_s=ONSET_TOLERANCE_S,
            # A person selects gold lines after the conversion (#100).
            gold_lines=Scenario.load(truth).gold_lines if truth.exists() else None,
            provenance=Provenance(
                dataset=DATASET,
                url=RECORD_URL,
                license="CC BY 4.0",
                archive=self._name,
                case=case.path,
                fault_type=case.fault,
            ),
        )
        evidence = out / "evidence" / scenario_id
        evidence.mkdir(parents=True, exist_ok=True)
        for container, lines in logs.items():
            text = "".join(f"{_iso(time)} {message}\n" for time, message in lines)
            (evidence / f"{container}.log").write_text(text, encoding="utf-8", newline="")
        scenario.save(truth)
        return scenario

    def _logs(self, case: Case) -> dict[str, list[tuple[int, str]]]:
        """Return the messages of each container in time order, with the time in nanoseconds."""
        logs = defaultdict(list)
        # The default limit of 131,072 characters is too low for a long stack trace.
        csv.field_size_limit(2**31 - 1)
        with self._zip.open(f"{case.path}/logs.csv") as raw:
            for row in csv.DictReader(io.TextIOWrapper(raw, "utf-8", newline="")):
                # A row with no message field gives None.
                message = (row["message"] or "").removesuffix("\n")
                logs[row["container_name"]].append((int(row["timestamp"]), message))
        for lines in logs.values():
            lines.sort(key=lambda line: line[0])
        return logs

    def _inject_time(self, case: Case) -> datetime:
        seconds = int(self._zip.read(f"{case.path}/inject_time.txt"))
        return datetime.fromtimestamp(seconds, timezone.utc)


@contextmanager
def open_archive(path: Path) -> Iterator[Archive]:
    """Open an archive after a check of its published md5."""
    published = ARCHIVE_MD5.get(path.name)
    if published is None:
        raise ValueError(f"{path.name} is not a known archive. Known: {', '.join(ARCHIVE_MD5)}.")
    with open(path, "rb") as file:
        md5 = hashlib.file_digest(file, "md5").hexdigest()
    if md5 != published:
        raise ValueError(f"{path.name} has the md5 {md5}, but {RECORD_URL} publishes {published}.")
    with ZipFile(path) as zip_file:
        yield Archive(zip_file, path.name)


def _iso(nanoseconds: int) -> str:
    seconds, fraction = divmod(nanoseconds, 10**9)
    return f"{datetime.fromtimestamp(seconds, timezone.utc):%Y-%m-%dT%H:%M:%S}.{fraction:09}Z"
