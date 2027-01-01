"""The typed tools of the Investigator, with strict inputs and bounded output (ADR 0049)."""

from __future__ import annotations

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
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from ..evidence import (
    TEMPLATE_HEADERS,
    EvidenceLine,
    EvidenceStore,
    TemplateOrder,
    format_time,
    template_cells,
)
from .finding_gate import FindingGate, GateError, missing_line
from .model_client import ToolDefinition
from .records import (
    CausalChain,
    FaultCategory,
    Features,
    Finding,
    Hypothesis,
    ToolCall,
    ToolResult,
    validation_problems,
)

_SEARCH_LINES = 50
_SEARCH_LINE_CHARS = 300
_TEMPLATES = 50
_PATTERN_CHARS = 200
_FETCH_LINES = 200
_FETCH_CHARS = 16_000
_ERROR_CHARS = 2_000
_NAME_CHARS = 200
_CITED_LINES = 20

EVIDENCE_TAGS = ("<evidence>", "</evidence>")
# Log text that could start a new line, control a terminal, or forge an evidence tag.
_UNSAFE = re.compile(
    r"[\x00-\x08\x0a-\x1f\x7f-\x9f\u2028\u2029]|<(?=\s*/?\s*evidence)", re.IGNORECASE
)
_FETCH_CURSOR = re.compile(r"([0-9]+):([0-9]+)")


def _check_date(value: Any) -> Any:
    # Without this check, pydantic reads 20260509 as seconds from 1970.
    if value is not None and not re.match(r"\d{4}-\d\d-\d\d", str(value)):
        raise ValueError(f"Use {_TIME_FORMAT}.")
    return value


def _to_utc(time: datetime) -> datetime:
    try:
        return time.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError("The time is out of range.") from None


def _not_blank(text: str) -> str:
    if not text.strip():
        raise ValueError("The text is blank.")
    return text


def _check_id(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", text):
        raise ValueError("Use 1 to 40 letters, digits, - or _.")
    return text


def _check_count(cited_lines: list) -> list:
    if len(cited_lines) > _CITED_LINES:
        raise ValueError(f"Cite {_CITED_LINES} lines or fewer.")
    return cited_lines


_Time = Annotated[
    AwareDatetime, Field(strict=False), BeforeValidator(_check_date), AfterValidator(_to_utc)
]
_TIME_FORMAT = "ISO 8601 with a zone, such as 2026-05-09T14:00:00Z"
_CATEGORIES = {
    FaultCategory.CODE_DEFECT: "the code of the component is wrong",
    FaultCategory.CONFIGURATION_ERROR: "a setting, a flag, or a credential is wrong",
    FaultCategory.RESOURCE_EXHAUSTION: "the component has no more CPU, memory, disk, or connections",
    FaultCategory.NETWORK_FAULT: "messages between components are late or lost",
    FaultCategory.DEPENDENCY_FAILURE: "a service outside the system fails",
}
_ROLES = (
    " The causal_chain gives each Finding its role. mechanism: how the fault causes the failure."
    " trigger: the event that started the mechanism, or null if the evidence shows none."
    " amplifying_conditions: what made the failure worse or longer, or an empty list."
    " symptoms: the Findings that show the failure. If no Finding of the mechanism or the trigger"
    " begins before the first symptom, look for an earlier sign of the cause."
)
_UNCERTAIN = "Some lines have no known time zone. Their times are read as UTC."
_Start = Annotated[
    _Time | None, Field(description=f"First time, included. {_TIME_FORMAT}.")
]
_End = Annotated[_Time | None, Field(description=f"Last time, excluded. {_TIME_FORMAT}.")]
_Cursor = Annotated[
    str | None,
    Field(description="The cursor from the last page of this same input. Null gets the first page."),
]

_FindingIds = Annotated[
    list[Annotated[str, AfterValidator(_check_id)]],
    Field(min_length=1, description="The ids of recorded Findings.")
]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _RangeInput(_Input):
    """An input with the fields start and end."""

    @model_validator(mode="after")
    def _check_range(self):
        if self.start and self.end and self.start >= self.end:
            raise ValueError("start must be before end.")
        return self


class CausalFactorInput(_Input):
    statement: Annotated[str, AfterValidator(_not_blank)] = Field(description="One sentence.")
    findings: _FindingIds


class CausalChainInput(_Input):
    mechanism: CausalFactorInput
    trigger: CausalFactorInput | None
    amplifying_conditions: list[CausalFactorInput]
    symptoms: _FindingIds


@dataclass(frozen=True)
class _Tool:
    name: str
    description: str
    input_model: type[_Input]
    example: dict[str, Any]
    run: Callable[[Any], str | Hypothesis]


class InvestigationTools:
    """The fixed tool set of one Investigation, on the evidence of one Incident."""

    def __init__(
        self, store: EvidenceStore, components: Sequence[str], features: Features = Features()
    ) -> None:
        self._store = store
        self.features = features
        self._line_counts = store.line_counts()
        self._gate = FindingGate(store, self._line_counts)
        if not self._line_counts:
            raise ValueError("The evidence store has no lines to investigate.")
        if not components:
            raise ValueError("An Investigation needs one component or more.")
        for name in (*self._line_counts, *components):
            if not name.isprintable() or "<" in name or len(name) > _NAME_CHARS:
                raise ValueError(
                    f"The source or component name {name[:_NAME_CHARS]!r} is not safe."
                )
        source = next(iter(self._line_counts))
        search, fetch, finding, propose = _input_models(
            tuple(self._line_counts), tuple(components), features.findings
        )
        search_example = {
            "pattern": "(?i)error",
            "source": source,
            "start": None,
            "end": None,
            "cursor": None,
        }
        template_tools = ()
        if features.log_templates:
            list_templates, search = _template_models(tuple(components), search)
            search_example["template"] = None
            template_tools = (
                _Tool(
                    "templates_list",
                    "List the Log Templates of the evidence. A Log Template is the pattern that a"
                    " group of lines shares, with <*> for each part that varies. The list shows"
                    " each kind of message one time, so it is much shorter than the logs."
                    f" A page has {_TEMPLATES} templates or fewer. The counts and the times are"
                    " those of the lines in the time range.",
                    list_templates,
                    {
                        "order": TemplateOrder.COUNT.value,
                        "component": None,
                        "start": None,
                        "end": None,
                        "cursor": None,
                    },
                    self._list_templates,
                ),
            )
        finding_tools, roles = (), ""
        evidence = cited = {"cited_lines": [{"source": source, "line": 1}]}
        if features.findings:
            first = store.fetch(source, 1, 1)[0].time
            time = first and format_time(first)
            finding_tools = (
                _Tool(
                    "finding_record",
                    "Record a Finding: one observation that the evidence supports. Code checks that"
                    " each cited line exists, and that the times agree with the cited lines. A"
                    " rejected Finding is not recorded. The hypothesis can use recorded Findings"
                    " only. One turn can record more than one Finding.",
                    finding,
                    {
                        "id": "F1",
                        "statement": "One sentence.",
                        "start": time,
                        "end": time,
                        **cited,
                    },
                    self._record,
                ),
            )
            roles = _ROLES
            factor = {"statement": "One sentence.", "findings": ["F1"]}
            evidence = {
                "causal_chain": {
                    "mechanism": factor,
                    "trigger": None,
                    "amplifying_conditions": [],
                    "symptoms": ["F2"],
                }
            }
        tools = (
            *template_tools,
            _Tool(
                "lines_search",
                f"Find evidence lines that match a pattern. A page has {_SEARCH_LINES} lines or"
                " fewer, each with its source and line number, and the total count of matches."
                " A stack trace line has the time of its log record. A record with no time is"
                " outside each time range.",
                search,
                search_example,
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
            *finding_tools,
            _Tool(
                "hypothesis_propose",
                "Propose the RCA Hypothesis and conclude. A valid hypothesis ends the"
                f" Investigation. An invalid one is rejected with the fields to fix.{roles}",
                propose,
                {
                    "component": components[0],
                    "fault_category": FaultCategory.CODE_DEFECT.value,
                    "onset_time": "2026-05-09T14:00:00Z",
                    "statement": "One to three sentences.",
                    **evidence,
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

    @property
    def findings(self) -> tuple[Finding, ...]:
        """The Findings that the calls recorded so far."""
        return self._gate.findings

    def run(self, call: ToolCall) -> tuple[ToolResult, Hypothesis | None]:
        """Run one call. An accepted hypothesis comes back as the second value."""
        tool = self._tools.get(call.name)
        if tool is None:
            search = self._tools["lines_search"]
            message = (
                f"The tool {call.name[:_NAME_CHARS]!r} does not exist."
                f" Use one of: {', '.join(self._tools)}. An example for {search.name} follows."
            )
            return _error(message, search.example), None
        if isinstance(call.input, str):
            message = f"The arguments are not a JSON object: {call.input!r}"
            return _error(message, tool.example), None
        try:
            output = tool.run(tool.input_model.model_validate(call.input))
        except GateError as error:
            # The input is valid, and the message says what to fix, so an example can only mislead.
            return ToolResult(text=_cut_error(str(error)), is_error=True), None
        except ValidationError as error:
            return _error(validation_problems(error), tool.example), None
        except ValueError as error:
            return _error(str(error), tool.example), None
        if isinstance(output, Hypothesis):
            return ToolResult(text="The hypothesis is recorded. The Investigation ends."), output
        return ToolResult(text=output), None

    def _list_templates(self, query: Any) -> str:
        values = dict(query) | {"order": TemplateOrder(query.order)}
        page = self._store.templates(**values, limit=_TEMPLATES)
        patterns = [_escape(each.pattern) for each in page.templates]
        within = " in the time range" if query.start or query.end else ""
        notices = []
        if page.next_cursor:
            notices.append(
                f"{_next_page(page.next_cursor)} Cheaper: templates_list with one component or a"
                " shorter time range."
            )
        if any(len(pattern) > _PATTERN_CHARS for pattern in patterns):
            notices.append(
                "A [+N characters] mark shows a cut pattern. lines_fetch shows a full line."
            )
        if any(each.time_uncertain for each in page.templates):
            notices.append(_UNCERTAIN)
        rows = [
            " | ".join((*template_cells(each), _cut(pattern, _PATTERN_CHARS)))
            for each, pattern in zip(page.templates, patterns)
        ]
        summary = f"{len(rows)} of {page.total:,} Log Templates{within}."
        return _page(f"{summary}\n{' | '.join(TEMPLATE_HEADERS)}", rows, notices)

    def _search(self, query: Any) -> str:
        page = self._store.search(**dict(query), limit=_SEARCH_LINES)
        if query.cursor and not page.lines:
            raise ValueError(f"The cursor {query.cursor!r} is after the last match.")
        lines = [_printable(line) for line in page.lines]
        notices = []
        if page.next_cursor:
            notices.append(
                f"{_next_page(page.next_cursor)} Cheaper: lines_search with a narrower pattern,"
                " one source, or a shorter time range."
            )
            if self.features.log_templates:
                notices.append("templates_list shows each kind of message one time.")
        if any(len(line.text) > _SEARCH_LINE_CHARS for line in lines):
            notices.append("A [+N characters] mark shows a cut line. lines_fetch shows the rest.")
        if any(line.time_uncertain for line in lines):
            notices.append(_UNCERTAIN)
        rows = [_row(line, _SEARCH_LINE_CHARS) for line in lines]
        return _page(f"{len(rows)} of {page.total:,} matches.", rows, notices)

    def _fetch(self, query: Any) -> str:
        self._check_line(query.source, query.first)
        if query.last < query.first:
            raise ValueError(f"The range {query.first} to {query.last} is not valid.")
        total = self._line_counts[query.source]
        first, last, offset = query.first, min(query.last, total), 0
        if query.cursor is not None:
            match = _FETCH_CURSOR.fullmatch(query.cursor)
            if not match or not first <= int(match[1]) <= last:
                raise ValueError(f"The cursor {query.cursor!r} is not in the line range.")
            first, offset = int(match[1]), int(match[2])

        rows, size, following, uncertain = [], 0, (first, offset), False
        for line in self._store.fetch(query.source, first, min(last, first + _FETCH_LINES - 1)):
            line = _printable(line)
            if offset and offset >= len(line.text):
                raise ValueError(f"The cursor {query.cursor!r} is after the end of the line.")
            row = _row(line, _FETCH_CHARS, offset)
            size += len(row)
            if rows and size > _FETCH_CHARS:
                break
            rows.append(row)
            uncertain |= line.time_uncertain
            if offset + _FETCH_CHARS < len(line.text):
                following = (line.number, offset + _FETCH_CHARS)
                break
            following, offset = (line.number + 1, 0), 0
        shown = first + len(rows) - 1
        notices = []
        if following[0] <= last:
            notices.append(
                f"{_next_page('{}:{}'.format(*following))} Cheaper: lines_search with source"
                f" {_json(query.source)} and a pattern."
            )
        if uncertain:
            notices.append(_UNCERTAIN)
        return _page(f"Lines {first} to {shown} of {total:,} in {query.source}.", rows, notices)

    def _record(self, query: Any) -> str:
        self._gate.record(Finding.model_validate(query.model_dump()))
        return f"Finding {query.id} is recorded."

    def _propose(self, proposal: Any) -> Hypothesis:
        values = proposal.model_dump()
        if self.features.findings:
            chain = self._gate.check(CausalChain.model_validate(values["causal_chain"]))
            values.update(causal_chain=chain, cited_lines=self._gate.cited_lines(chain))
        else:
            for cited in proposal.cited_lines:
                self._check_line(cited.source, cited.line)
        return Hypothesis.model_validate(values)

    def _check_line(self, source: str, number: int) -> None:
        if problem := missing_line(source, number, self._line_counts[source]):
            raise ValueError(problem)


def _template_models(
    components: tuple[str, ...], search: type[_Input]
) -> tuple[type[_Input], type[_Input]]:
    """Return the input of templates_list, and the search input with a template filter."""

    class TemplatesInput(_RangeInput):
        order: Literal[tuple(order.value for order in TemplateOrder)] = Field(
            description="count: the most lines first. rarity: the fewest lines first."
            " first_time: the latest first time first. With no start, new messages are at the top."
        )
        component: Literal[components] | None = Field(
            description="The templates of one component. Null lists all."
        )
        start: _Start
        end: _End
        cursor: _Cursor

    class TemplateSearchInput(search):
        template: str | None = Field(
            description="Search the lines of one Log Template, by its id from templates_list."
            " Null searches all."
        )

    return TemplatesInput, TemplateSearchInput


def _input_models(
    sources: tuple[str, ...], components: tuple[str, ...], findings: bool
) -> tuple[type[_Input], ...]:
    """Return the inputs of lines_search, lines_fetch, finding_record, and hypothesis_propose."""
    Source = Literal[sources]

    class SearchInput(_RangeInput):
        pattern: str = Field(description="RE2 regular expression. (?i) at the start ignores case.")
        source: Source | None = Field(description="Search one source. Null searches all.")
        start: _Start
        end: _End
        cursor: _Cursor

    class FetchInput(_Input):
        source: Source
        # Anthropic rejects a schema with a number limit, so _check_line checks the numbers.
        first: int = Field(description="First line number, from 1.")
        last: int = Field(description="Last line number, included.")
        cursor: _Cursor

    class CitedLineInput(_Input):
        source: Source
        line: int

    class FindingInput(_Input):
        id: Annotated[str, AfterValidator(_check_id)] = Field(
            description="A short id that you select, such as F1. To correct a rejected Finding,"
            " send it again with the same id."
        )
        statement: Annotated[str, AfterValidator(_not_blank)] = Field(
            description="What the cited lines show, in one sentence."
        )
        start: _Time | None = Field(
            description="The time of the earliest cited line. Null if no cited line has a time."
            f" {_TIME_FORMAT}."
        )
        end: _Time | None = Field(
            description=f"The time of the latest cited line, or null. {_TIME_FORMAT}."
        )
        cited_lines: Annotated[list[CitedLineInput], AfterValidator(_check_count)] = Field(
            min_length=1,
            description=f"The lines that show it, {_CITED_LINES} or fewer. For a period, cite its"
            " first line and its last line.",
        )

    class HypothesisBase(_Input):
        component: Literal[components] = Field(description="The place of the fault.")
        # OpenAI rejects a described field that is a reference to an enum, so this is a Literal.
        fault_category: Literal[tuple(category.value for category in FaultCategory)] = Field(
            description=" ".join(f"{name}: {meaning}." for name, meaning in _CATEGORIES.items())
        )
        onset_time: _Time = Field(description=f"When the fault began. {_TIME_FORMAT}.")
        statement: Annotated[str, AfterValidator(_not_blank)] = Field(
            description="What failed, and why, in one to three sentences."
        )

    if findings:

        class HypothesisInput(HypothesisBase):
            causal_chain: CausalChainInput
    else:

        class HypothesisInput(HypothesisBase):
            cited_lines: list[CitedLineInput] = Field(
                min_length=1, description="The evidence lines that support the statement."
            )

    return SearchInput, FetchInput, FindingInput, HypothesisInput


def _escape(text: str) -> str:
    def escape(match: re.Match) -> str:
        code = ord(match[0])
        return f"\\x{code:02x}" if code < 256 else f"\\u{code:04x}"

    return _UNSAFE.sub(escape, text)


def _printable(line: EvidenceLine) -> EvidenceLine:
    return replace(line, text=_escape(line.text))


def _cut(text: str, limit: int, offset: int = 0) -> str:
    omitted = len(text) - offset - limit
    mark = f" [+{omitted:,} characters]" if omitted > 0 else ""
    return f"{text[offset : offset + limit]}{mark}"


def _row(line: EvidenceLine, limit: int, offset: int = 0) -> str:
    start = f"[from character {offset + 1:,}] " if offset else ""
    return f"{line.source}:{line.number}: {start}{_cut(line.text, limit, offset)}"


def _page(summary: str, rows: list[str], notices: list[str]) -> str:
    return "\n".join([summary, EVIDENCE_TAGS[0], *rows, EVIDENCE_TAGS[1], *notices])


def _next_page(cursor: str) -> str:
    return f"Next page: the same input with cursor {_json(cursor)}."


def _error(message: str, example: dict[str, Any]) -> ToolResult:
    text = f"{_cut_error(message)}\nValid input: {_json(example)}"
    return ToolResult(text=text, is_error=True)


def _cut_error(message: str) -> str:
    return message if len(message) <= _ERROR_CHARS else f"{message[:_ERROR_CHARS]}... (cut)"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
