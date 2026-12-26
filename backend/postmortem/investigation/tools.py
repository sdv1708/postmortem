"""The typed tools of the Investigator, with strict inputs and bounded output (ADR 0049)."""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from ..evidence import EvidenceLine, EvidenceStore
from .model_client import ToolDefinition
from .records import FaultCategory, Hypothesis, ToolCall, ToolResult

_SEARCH_LINES = 50
_SEARCH_LINE_CHARS = 300
_FETCH_LINES = 200
_FETCH_CHARS = 16_000
_ERROR_CHARS = 2_000

# A line can hold characters that start a new line on a screen or control a terminal.
_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f\u2028\u2029]")


def _to_utc(time: datetime) -> datetime:
    try:
        return time.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError("The time is out of range.") from None


def _not_blank(text: str) -> str:
    if not text.strip():
        raise ValueError("The text is blank.")
    return text


# A JSON Schema number or length limit is not portable across providers, so code checks those.
_Time = Annotated[AwareDatetime, AfterValidator(_to_utc)]
_TIME_FORMAT = "ISO 8601 with a zone, such as 2026-05-09T14:00:00Z"
_CATEGORIES = (
    "code_defect: the code of the component is wrong."
    " configuration_error: a setting, a flag, or a credential is wrong."
    " resource_exhaustion: the component has no more CPU, memory, disk, or connections."
    " network_fault: messages between components are late or lost."
    " dependency_failure: a service outside the system fails."
)
_CURSOR = "The cursor from the last page of this same input. Null gets the first page."


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


@dataclass(frozen=True)
class _Tool:
    name: str
    description: str
    input_model: type[_Input]
    example: dict[str, Any]
    run: Callable[[Any], str | Hypothesis]


class InvestigationTools:
    """The fixed tool set of one Investigation, on the evidence of one Incident."""

    def __init__(self, store: EvidenceStore, components: Sequence[str]) -> None:
        self._store = store
        self._line_counts = store.line_counts()
        if not self._line_counts:
            raise ValueError("The evidence store has no lines to investigate.")
        if not components:
            raise ValueError("An Investigation needs one component or more.")
        source = next(iter(self._line_counts))
        search, fetch, propose = _input_models(tuple(self._line_counts), tuple(components))
        tools = (
            _Tool(
                "lines_search",
                f"Find evidence lines that match a pattern. A page has {_SEARCH_LINES} lines or"
                " fewer, each with its source and line number, and the total count of matches."
                " A line with no time is outside each time range.",
                search,
                {
                    "pattern": "(?i)error",
                    "source": source,
                    "start": None,
                    "end": None,
                    "cursor": None,
                },
                self._search,
            ),
            _Tool(
                "lines_fetch",
                "Read a range of lines of one source, for example the lines near a match."
                f" A page has {_FETCH_LINES} lines or fewer.",
                fetch,
                {"source": source, "first": 1, "last": 20, "cursor": None},
                self._fetch,
            ),
            _Tool(
                "hypothesis_propose",
                "Propose the RCA Hypothesis and conclude. A valid hypothesis ends the"
                " Investigation. An invalid one is rejected with the fields to fix.",
                propose,
                {
                    "component": components[0],
                    "fault_category": FaultCategory.CODE_DEFECT.value,
                    "onset_time": "2026-05-09T14:00:00Z",
                    "statement": "One to three sentences.",
                    "cited_lines": [{"source": source, "line": 1}],
                },
                self._propose,
            ),
        )
        self._tools = {tool.name: tool for tool in tools}
        self.definitions = tuple(
            ToolDefinition(
                name=tool.name,
                description=tool.description,
                input_schema=tool.input_model.model_json_schema(),
            )
            for tool in tools
        )

    def run(self, call: ToolCall) -> tuple[ToolResult, Hypothesis | None]:
        """Run one call. An accepted hypothesis comes back as the second value."""
        tool = self._tools.get(call.name)
        if tool is None:
            first, names = self._tools["lines_search"], ", ".join(self._tools)
            message = f"The tool {call.name[:100]!r} does not exist. Use one of: {names}."
            return _error(f"{message} An example for {first.name} follows.", first.example), None
        try:
            output = tool.run(tool.input_model.model_validate_json(json.dumps(call.input)))
        except ValidationError as error:
            return _error(_problems(error), tool.example), None
        except ValueError as error:
            return _error(str(error), tool.example), None
        if isinstance(output, Hypothesis):
            return ToolResult(text="The hypothesis is recorded. The Investigation ends."), output
        return ToolResult(text=output), None

    def _search(self, query: Any) -> str:
        page = self._store.search(**dict(query), limit=_SEARCH_LINES)
        lines = [_printable(line) for line in page.lines]
        notices = []
        if page.next_cursor:
            notices.append(
                f"{_next_page(page.next_cursor)} Cheaper: lines_search with a narrower pattern,"
                " one source, or a shorter time range."
            )
        if any(len(line.text) > _SEARCH_LINE_CHARS for line in lines):
            notices.append("A [+N characters] mark shows a cut line. lines_fetch shows more of it.")
        rows = [_row(line, _SEARCH_LINE_CHARS) for line in lines]
        return _page(f"{len(rows)} of {page.total:,} matches.", rows, notices)

    def _fetch(self, query: Any) -> str:
        self._check_line(query.source, query.first)
        if query.last < query.first:
            raise ValueError(f"The range {query.first} to {query.last} is not valid.")
        total = self._line_counts[query.source]
        first, last = query.first, min(query.last, total)
        if query.cursor is not None:
            if not re.fullmatch("[0-9]{1,18}", query.cursor) or not (
                first <= int(query.cursor) <= last
            ):
                raise ValueError(f"The cursor {query.cursor!r} is not in the line range.")
            first = int(query.cursor)

        rows, size = [], 0
        for line in self._store.fetch(query.source, first, min(last, first + _FETCH_LINES - 1)):
            row = _row(_printable(line), _FETCH_CHARS)
            size += len(row)
            if rows and size > _FETCH_CHARS:
                break
            rows.append(row)
        shown = first + len(rows) - 1
        notices = []
        if shown < last:
            notices.append(
                f"{_next_page(str(shown + 1))} Cheaper: lines_search with source"
                f" {_quote(query.source)} and a pattern."
            )
        return _page(f"Lines {first} to {shown} of {total:,} in {query.source}.", rows, notices)

    def _propose(self, proposal: Any) -> Hypothesis:
        for cited in proposal.cited_lines:
            self._check_line(cited.source, cited.line)
        return Hypothesis.model_validate(proposal.model_dump())

    def _check_line(self, source: str, number: int) -> None:
        count = self._line_counts[source]
        if not 1 <= number <= count:
            raise ValueError(f"{source} has {count} lines, so line {number} does not exist.")


def _input_models(
    sources: tuple[str, ...], components: tuple[str, ...]
) -> tuple[type[_Input], type[_Input], type[_Input]]:
    Source = Literal[sources]

    class SearchInput(_Input):
        pattern: str = Field(description="RE2 regular expression. (?i) at the start ignores case.")
        source: Source | None = Field(description="Search one source. Null searches all.")
        start: _Time | None = Field(description=f"First time, included. {_TIME_FORMAT}.")
        end: _Time | None = Field(description=f"Last time, excluded. {_TIME_FORMAT}.")
        cursor: str | None = Field(description=_CURSOR)

        @model_validator(mode="after")
        def _check_range(self):
            if self.start and self.end and self.start >= self.end:
                raise ValueError("start must be before end.")
            return self

    class FetchInput(_Input):
        source: Source
        first: int = Field(description="First line number, from 1.")
        last: int = Field(description="Last line number, included.")
        cursor: str | None = Field(description=_CURSOR)

    class Citation(_Input):
        source: Source
        line: int

    class HypothesisInput(_Input):
        component: Literal[components] = Field(description="The place of the fault.")
        fault_category: FaultCategory = Field(description=_CATEGORIES)
        onset_time: _Time = Field(description=f"When the fault began. {_TIME_FORMAT}.")
        statement: Annotated[str, AfterValidator(_not_blank)] = Field(
            description="What failed, and why, in one to three sentences."
        )
        cited_lines: list[Citation] = Field(
            min_length=1, description="The evidence lines that support the statement."
        )

    return SearchInput, FetchInput, HypothesisInput


def _problems(error: ValidationError) -> str:
    return "\n".join(
        f"{'.'.join(map(str, problem['loc'])) or 'input'}:"
        f" {problem['msg'].removeprefix('Value error, ')}"
        for problem in error.errors()
    )


def _printable(line: EvidenceLine) -> EvidenceLine:
    text = _CONTROL.sub(lambda match: match[0].encode("unicode_escape").decode(), line.text)
    return replace(line, text=text)


def _row(line: EvidenceLine, limit: int) -> str:
    omitted = len(line.text) - limit
    mark = f" [+{omitted:,} characters]" if omitted > 0 else ""
    return f"{line.source}:{line.number}: {line.text[:limit]}{mark}"


def _page(summary: str, rows: list[str], notices: list[str]) -> str:
    return "\n".join([summary, "<evidence>", *rows, "</evidence>", *notices])


def _next_page(cursor: str) -> str:
    return f"Next page: the same input with cursor {_quote(cursor)}."


def _error(message: str, example: dict[str, Any]) -> ToolResult:
    text = f"{message[:_ERROR_CHARS]}\nValid input: {_quote(example)}"
    return ToolResult(text=text, is_error=True)


def _quote(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
