"""Generates one incident in logs of a chosen size, with gold lines at known positions."""

from __future__ import annotations

import re
from collections import Counter, deque
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import accumulate, islice
from pathlib import Path
from random import Random
from typing import NamedTuple

from ..investigation import CitedLine, FaultCategory
from .scenario import Provenance, Scenario, Tier, logs_sha256

_ID = re.compile(r"long-(0|[1-9]\d*)-([1-9]\d*)", re.ASCII)
# With fewer lines, a warning can come before the failures that it reports.
_MIN_LINES = 10_000
_START = datetime(2026, 3, 17, 9, tzinfo=timezone.utc)
# Each size covers the same hour, so only the amount of traffic differs.
_WINDOW = timedelta(hours=1)
# The part of the hour before the onset.
_ONSETS = (0.2, 0.5, 0.8)
_FAILING_SHARE = 0.08
_TOLERANCE_S = 60

_GATEWAY = "api-gateway"
_ORDERS = "order-service"
_INVENTORY = "inventory-service"
_PAYMENT = "payment-service"
_DATABASE = "order-db"
_CACHE = "session-cache"


class _Message(NamedTuple):
    component: str
    level: str
    # The lines after the first one are a stack trace.
    text: str


@dataclass(frozen=True)
class _Incident:
    name: str
    component: str
    category: FaultCategory
    # The seconds after the onset, and the message. The first one is the cause.
    gold: tuple[tuple[int, _Message], ...]
    # The messages of one failed request.
    symptom: tuple[_Message, ...]


def _iso(time: datetime) -> str:
    return f"{time:%Y-%m-%dT%H:%M:%S}.{time.microsecond // 1000:03}Z"


def _postgres(time: datetime, level: str, text: str) -> str:
    severity = {"INFO": "LOG", "WARN": "WARNING"}.get(level, level)
    return f"{_iso(time)[:-1].replace('T', ' ')} UTC [77] {severity}:  {text}"


def _redis(time: datetime, level: str, text: str) -> str:
    mark = {"INFO": "*", "DEBUG": "-"}.get(level, "#")
    return f"1:M {time.day} Mar {time.year} {_iso(time)[11:-1]} {mark} {text}"


# Each component writes its own format. A message of the gateway is a list of logfmt fields.
_FORMATS: dict[str, Callable[[datetime, str, str], str]] = {
    _GATEWAY: lambda t, level, text: (
        f"ts={_iso(t)} level={level.lower()} service={_GATEWAY} {text}"
    ),
    _ORDERS: lambda t, level, text: (
        f"{_iso(t)} {level:>5} 1 --- [nio-8080-exec] shop.Orders : {text}"
    ),
    _INVENTORY: lambda t, level, text: f"{_iso(t)} [{level}] {text}",
    _PAYMENT: lambda t, level, text: f"{_iso(t)} {level} {text}",
    _DATABASE: _postgres,
    _CACHE: _redis,
}

_JAVA_TRACE = """
{cause}
\tat com.shop.orders.{client}.call({client}.java:88)
\tat com.shop.orders.OrderFlow.place(OrderFlow.java:141)
\t... 23 more"""
_PYTHON_TRACE = """
Traceback (most recent call last):
  File "/app/payment/charge.py", line {line}, in charge
    {code}
{error}"""


def _request(method: str, path: str, status: int, duration: str = "{ms}") -> _Message:
    level = "ERROR" if status >= 500 else "WARN" if status >= 400 else "INFO"
    fields = f"method={method} path={path} status={status} duration_ms={duration}"
    return _Message(_GATEWAY, level, f'msg="request completed" {fields} request_id={{id}}')


def _order_error(text: str, client: str, cause: str) -> _Message:
    trace = _JAVA_TRACE.format(client=client, cause=cause)
    return _Message(_ORDERS, "ERROR", f"{text} request_id={{id}}{trace}")


def _charge_error(text: str, line: int, code: str, error: str) -> _Message:
    trace = _PYTHON_TRACE.format(line=line, code=code, error=error)
    return _Message(_PAYMENT, "ERROR", f"charge failed order={{order}} {text}{trace}")


_RESERVED = _Message(_INVENTORY, "INFO", "reserved sku={sku} quantity={small} request_id={id}")
_CHARGED = _Message(_PAYMENT, "INFO", "charged order={order} provider_ms={ms} request_id={id}")
_ACCEPTED = _Message(_ORDERS, "INFO", "order {order} accepted request_id={id}")
_PLACED = _request("POST", "/api/v1/orders", 201)
_READ = _Message(_ORDERS, "DEBUG", "order {order} read from replica request_id={id}")
_DECLINED = _Message(_PAYMENT, "WARN", "card declined order={order} reason=insufficient_funds")
_PROVIDER_TIMEOUT = _charge_error(
    "request_id={id}",
    52,
    "reply = provider.post(body, timeout=3)",
    "payment.errors.ProviderTimeout: no reply after 3000 ms",
)
_MAIL_TIMEOUT = _order_error(
    "confirmation mail not sent for order {order}",
    "MailClient",
    "java.net.SocketTimeoutException: Read timed out",
)


def _failed_order(client: str, cause: str, status: int) -> tuple[_Message, ...]:
    # The retry gives order-service more errors than the faulty component.
    return (
        _order_error("order {order} failed, 1 retry left", client, cause),
        _order_error("order {order} not placed", client, cause),
        _request("POST", "/api/v1/orders", status),
    )


_PAYMENT_FAILED = _failed_order(
    "PaymentClient", "shop.RemoteException: payment-service replied 500", 502
)

# The healthy traffic: a weight, and the messages of one request or of one background event.
_TRAFFIC: tuple[tuple[int, tuple[_Message, ...]], ...] = (
    (3000, (_request("GET", "/api/v1/products/{sku}", 200),)),
    (2500, (_RESERVED, _CHARGED, _ACCEPTED, _PLACED)),
    (1500, (_request("GET", "/healthz", 200, "1"),)),
    (1200, (_READ, _request("GET", "/api/v1/orders/{order}", 200))),
    (500, (_Message(_CACHE, "INFO", "{ms} changes in 60 seconds. Saving..."),)),
    (400, (_Message(_DATABASE, "INFO", "checkpoint starting: time, {ms} dirty buffers"),)),
    (300, (_Message(_CACHE, "DEBUG", "DB 0: {order} keys ({small} volatile) in 65536 slots HT."),)),
    (150, (_request("GET", "/api/v1/products/{sku}", 404),)),
    (120, (_Message(_DATABASE, "INFO", "duration: {ms}.114 ms  statement: SELECT * FROM orders"),)),
    (100, (_RESERVED, _DECLINED, _request("POST", "/api/v1/orders", 402))),
    (90, (_request("POST", "/api/v1/login", 401),)),
    (30, (_RESERVED, _PROVIDER_TIMEOUT, *_PAYMENT_FAILED)),
    (25, (_Message(_INVENTORY, "ERROR", "reserve failed sku={sku}: version conflict"),)),
    (20, (_MAIL_TIMEOUT,)),
    (12, (_Message(_DATABASE, "ERROR", "deadlock detected in process {order}"),)),
)
_FLOWS = [flow for _, flow in _TRAFFIC]
_WEIGHTS = list(accumulate(weight for weight, _ in _TRAFFIC))


# The healthy events of the hour do not depend on the size. Each gold line has a healthy event of the
# same kind, so its level, its first words, or its low count alone do not give it away.
_REPEATED_EVENTS = (
    _Message(_ORDERS, "INFO", "Started OrderApplication in {small}.4 seconds"),
    _Message(_ORDERS, "WARN", "health check {order} of payment-service failed"),
    _Message(_ORDERS, "WARN", "health check {order} of inventory-service failed"),
    _Message(_ORDERS, "WARN", "health check {order} of order-db failed"),
    _Message(_INVENTORY, "INFO", "release 8.{small}.0 active, build {id}"),
    _Message(_INVENTORY, "WARN", "stock query timeouts above 5% of queries, limit 2000 ms"),
    _Message(_PAYMENT, "INFO", "release 5.2.{small} active, build {id}"),
    _Message(_PAYMENT, "WARN", "charge failures above 5% of charges since release 5.2.{small}"),
    _Message(_DATABASE, "WARN", "free space on /mnt/pg-us is {small} GB, tablespace orders_us"),
    _Message(_DATABASE, "WARN", "free space on /mnt/pg-eu is {small} GB, tablespace orders_eu"),
    _Message(_DATABASE, "ERROR", "canceling autovacuum of orders_us: conflicting lock"),
    _Message(_CACHE, "WARN", "Connection with replica 10.0.3.{small}:6379 lost."),
    _Message(_GATEWAY, "WARN", 'msg="alert {order}: error rate of POST /api/v1/login above 5%"'),
    _Message(_GATEWAY, "WARN", 'msg="alert {order}: error rate of POST /api/v1/orders above 1%"'),
    _Message(_GATEWAY, "WARN", 'msg="alert {order}: p99 of GET /api/v1/products above 1 s"'),
)


def _reloaded(component: str, change: str) -> _Message:
    return _Message(component, "INFO", f"config reloaded revision={{order}} changed: {change}")


_SINGLE_EVENTS = (
    _reloaded(_INVENTORY, "stock.page_size 200 -> 500"),
    _reloaded(_INVENTORY, "log.sample_rate 0.10 -> 0.25"),
    _reloaded(_INVENTORY, "http.keepalive_s 60 -> 75"),
    _reloaded(_PAYMENT, "provider.retries 2 -> 3"),
    _reloaded(_PAYMENT, "log.level debug -> info"),
    _Message(_ORDERS, "INFO", "job order-report finished, {order} rows"),
    _Message(_DATABASE, "INFO", 'parameter "work_mem" changed to "16MB"'),
    _Message(_DATABASE, "ERROR", "canceling statement of user report: user request"),
    _Message(_CACHE, "INFO", "Background append only file rewriting started by pid {order}"),
    _Message(_GATEWAY, "INFO", 'msg="certificate renewed for shop.example, valid for 90 days"'),
)
_EVENTS = _REPEATED_EVENTS * 3 + _SINGLE_EVENTS

_ALERT = _Message(
    _GATEWAY, "WARN", 'msg="alert 730518: error rate of POST /api/v1/orders above 5%"'
)

_INCIDENTS = (
    _Incident(
        "query-timeout-lowered",
        _INVENTORY,
        FaultCategory.CONFIGURATION_ERROR,
        (
            (
                0,
                _Message(
                    _INVENTORY,
                    "INFO",
                    "config reloaded revision=204178 changed: stock.query_timeout_ms 2000 -> 20",
                ),
            ),
            (
                30,
                _Message(
                    _INVENTORY, "WARN", "stock query timeouts above 5% of queries, limit 20 ms"
                ),
            ),
            (60, _Message(_ORDERS, "WARN", "health check 482130 of inventory-service failed")),
            (90, _ALERT),
        ),
        (
            _Message(
                _INVENTORY,
                "ERROR",
                "reserve failed sku={sku}: stock query canceled after 20 ms request_id={id}",
            ),
            *_failed_order(
                "InventoryClient", "shop.RemoteException: inventory-service replied 503", 503
            ),
        ),
    ),
    _Incident(
        "tablespace-disk-full",
        _DATABASE,
        FaultCategory.RESOURCE_EXHAUSTION,
        (
            (
                0,
                _Message(
                    _DATABASE, "WARN", "free space on /mnt/pg-eu is 0 GB, tablespace orders_eu"
                ),
            ),
            (
                30,
                _Message(
                    _DATABASE, "ERROR", "canceling autovacuum of orders_eu: No space left on device"
                ),
            ),
            (60, _Message(_ORDERS, "WARN", "health check 482130 of order-db failed")),
            (90, _ALERT),
        ),
        (
            _RESERVED,
            _Message(
                _DATABASE,
                "ERROR",
                'could not extend file "pg_tblspc/16391/{order}": No space left on device',
            ),
            *_failed_order(
                "OrderRepository", "shop.DataAccessException: insert into orders_eu", 500
            ),
        ),
    ),
    _Incident(
        "currency-rounding-release",
        _PAYMENT,
        FaultCategory.CODE_DEFECT,
        (
            (0, _Message(_PAYMENT, "INFO", "release 5.3.0 active, build 4f1c09be22d7")),
            (
                30,
                _Message(
                    _PAYMENT, "WARN", "charge failures above 5% of charges since release 5.3.0"
                ),
            ),
            (60, _Message(_ORDERS, "WARN", "health check 482130 of payment-service failed")),
            (90, _ALERT),
        ),
        (
            _RESERVED,
            _charge_error(
                "currency=JPY request_id={id}",
                71,
                "minor = amount * round_minor_units(currency)",
                "TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'",
            ),
            *_PAYMENT_FAILED,
        ),
    ),
)


def generate(scenario_id: str, out: Path) -> Scenario:
    """Write evidence/ID/COMPONENT.log files and ground_truth/ID.json below the folder.

    The id is long-SEED-LINES, and the same id always gives the same files.
    """
    match = _ID.fullmatch(scenario_id)
    if match is None or int(match[2]) < _MIN_LINES:
        raise ValueError(
            f"The id {scenario_id!r} is not valid. Use long-SEED-LINES, such as long-1-10000,"
            f" with {_MIN_LINES:,} lines or more."
        )
    seed, line_count = int(match[1]), int(match[2])
    rng = Random(seed)
    # 9 seeds in a row give each incident at each position. The size has no effect on them, so that
    # 2 sizes of one seed differ only in the traffic.
    block, kind = divmod(seed - 1, len(_INCIDENTS))
    incident = _INCIDENTS[kind]
    place = _ONSETS[(block + kind) % len(_ONSETS)] + rng.uniform(-0.03, 0.03)
    onset = _START + timedelta(milliseconds=round(_WINDOW.total_seconds() * place * 1000))

    folder = out / "evidence" / scenario_id
    folder.mkdir(parents=True, exist_ok=True)
    paths = {component: folder / f"{component}.log" for component in sorted(_FORMATS)}
    numbers, gold = Counter(), []
    with ExitStack() as stack:
        logs = {
            component: stack.enter_context(open(path, "w", encoding="utf-8", newline=""))
            for component, path in paths.items()
        }
        lines = _lines(rng, incident, onset, line_count)
        for component, text, is_gold in islice(lines, line_count):
            logs[component].write(f"{text}\n")
            numbers[component] += 1
            if is_gold:
                gold.append(CitedLine(source=paths[component].name, line=numbers[component]))
    scenario = Scenario(
        id=scenario_id,
        tier=Tier.LONG_EVIDENCE,
        components=tuple(paths),
        root_cause_component=incident.component,
        fault_category=incident.category,
        onset_time=onset,
        onset_tolerance_s=_TOLERANCE_S,
        gold_lines=tuple(gold),
        line_count=line_count,
        evidence_sha256=logs_sha256(paths.values()),
        provenance=Provenance(
            dataset="Generated long evidence",
            url="https://github.com/sdv1708/postmortem",
            license="Apache-2.0",
            archive="none",
            case=incident.name,
            fault_type=incident.name,
        ),
    )
    scenario.save(out / "ground_truth" / f"{scenario_id}.json")
    return scenario


def _lines(
    rng: Random, incident: _Incident, onset: datetime, line_count: int
) -> Iterator[tuple[str, str, bool]]:
    """Yield the component and the text of each line, and whether it is a gold line."""
    events = deque(_events(rng, incident, onset))
    waiting: deque[_Message] = deque()
    values = {}
    written = 0
    while True:
        # The time follows the line number, so the last line is at the end of the hour.
        time = _START + _WINDOW * ((written + rng.random()) / line_count)
        is_gold = False
        if events and events[0][0] <= time:
            time, (component, level, text), is_gold = events.popleft()
        else:
            if not waiting:
                fails = time > onset and rng.random() < _FAILING_SHARE
                waiting += (
                    incident.symptom if fails else rng.choices(_FLOWS, cum_weights=_WEIGHTS)[0]
                )
                values = _values(rng)
            component, level, text = waiting.popleft()
            text = text.format_map(values)
        first, *trace = text.split("\n")
        yield component, _FORMATS[component](time, level, first), is_gold
        for line in trace:
            yield component, line, False
        written += 1 + len(trace)


def _events(
    rng: Random, incident: _Incident, onset: datetime
) -> list[tuple[datetime, _Message, bool]]:
    """Return the gold lines and the healthy events of the hour, in time order."""
    events = []
    for message in _EVENTS:
        # A later healthy event of the faulty component, such as a new release, can deny the fault.
        is_faulty = message.component == incident.component
        time = _START + (onset - _START if is_faulty else _WINDOW) * rng.random()
        text = message.text.format_map(_values(rng))
        events.append((time, message._replace(text=text), False))
    for delay, message in incident.gold:
        # A round delay would make the gold lines easy to find by their time.
        jitter = rng.random() if delay else 0
        events.append((onset + timedelta(seconds=delay + jitter), message, True))
    return sorted(events)


def _values(rng: Random) -> dict[str, str | int]:
    return {
        "id": f"{rng.getrandbits(48):012x}",
        "order": rng.randrange(100_000, 1_000_000),
        "sku": rng.randrange(1_000, 10_000),
        "ms": rng.randrange(12, 900),
        "small": rng.randrange(1, 60),
    }
