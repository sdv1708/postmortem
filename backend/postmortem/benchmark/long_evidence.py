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
from .scenario import Provenance, Scenario, Tier

_ID = re.compile(r"long-(0|[1-9]\d*)-([1-9]\d*)", re.ASCII)
# Below this size, a gold line can come after the end of the logs.
_MIN_LINES = 1_000
_START = datetime(2026, 3, 17, 9, tzinfo=timezone.utc)
# Each size covers the same hour, so only the amount of traffic differs.
_WINDOW = timedelta(hours=1)
# The part of the hour before the onset. The seed and the size select one.
_ONSETS = (0.2, 0.5, 0.8)
_FAILING_SHARE = 0.08
_TOLERANCE_S = 60

GATEWAY = "api-gateway"
ORDERS = "order-service"
INVENTORY = "inventory-service"
PAYMENT = "payment-service"
DATABASE = "order-db"
CACHE = "session-cache"


class _Message(NamedTuple):
    component: str
    level: str
    # The lines after the first one are a stack trace.
    text: str


class _GoldMessage(NamedTuple):
    """A message that no other line of the logs has."""

    delay_s: int
    component: str
    level: str
    text: str


@dataclass(frozen=True)
class _Incident:
    name: str
    component: str
    category: FaultCategory
    # The first one is the cause, at the onset. The others are its effects in time order.
    gold: tuple[_GoldMessage, ...]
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
    GATEWAY: lambda t, level, text: f"ts={_iso(t)} level={level.lower()} service={GATEWAY} {text}",
    ORDERS: lambda t, level, text: (
        f"{_iso(t)} {level:>5} 1 --- [nio-8080-exec] shop.Orders : {text}"
    ),
    INVENTORY: lambda t, level, text: f"{_iso(t)} [{level}] {text}",
    PAYMENT: lambda t, level, text: f"{_iso(t)} {level} {text}",
    DATABASE: _postgres,
    CACHE: _redis,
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
    return _Message(GATEWAY, level, f'msg="request completed" {fields} request_id={{id}}')


def _order_error(text: str, client: str, cause: str) -> _Message:
    trace = _JAVA_TRACE.format(client=client, cause=cause)
    return _Message(ORDERS, "ERROR", f"{text} request_id={{id}}{trace}")


def _charge_error(text: str, line: int, code: str, error: str) -> _Message:
    trace = _PYTHON_TRACE.format(line=line, code=code, error=error)
    return _Message(PAYMENT, "ERROR", f"charge failed order={{order}} {text}{trace}")


_RESERVED = _Message(INVENTORY, "INFO", "reserved sku={sku} quantity={small} request_id={id}")
_CHARGED = _Message(PAYMENT, "INFO", "charged order={order} provider_ms={ms} request_id={id}")
_ACCEPTED = _Message(ORDERS, "INFO", "order {order} accepted request_id={id}")
_PLACED = _request("POST", "/api/v1/orders", 201)
_READ = _Message(ORDERS, "DEBUG", "order {order} read from replica request_id={id}")
_DECLINED = _Message(PAYMENT, "WARN", "card declined order={order} reason=insufficient_funds")
_PROVIDER_TIMEOUT = _charge_error(
    "request_id={id}, will retry",
    52,
    "reply = provider.post(body, timeout=3)",
    "payment.errors.ProviderTimeout: no reply after 3000 ms",
)
_MAIL_TIMEOUT = _order_error(
    "confirmation mail not sent for order {order}",
    "MailClient",
    "java.net.SocketTimeoutException: Read timed out",
)
_RELOADED = "config reloaded revision={order} changed: log.sample_rate 0.10 -> 0.{small}"

# The healthy traffic: a weight and the messages of one request or of one background event. It has
# errors, restarts, releases, and changes of the settings, so none of these alone names the cause.
_TRAFFIC: tuple[tuple[int, tuple[_Message, ...]], ...] = (
    (3000, (_request("GET", "/api/v1/products/{sku}", 200),)),
    (2500, (_RESERVED, _CHARGED, _ACCEPTED, _PLACED)),
    (1500, (_request("GET", "/healthz", 200, "1"),)),
    (1200, (_READ, _request("GET", "/api/v1/orders/{order}", 200))),
    (500, (_Message(CACHE, "INFO", "{ms} changes in 60 seconds. Saving..."),)),
    (400, (_Message(DATABASE, "INFO", "checkpoint starting: time, {ms} dirty buffers"),)),
    (300, (_Message(CACHE, "DEBUG", "DB 0: {order} keys ({small} volatile) in 65536 slots HT."),)),
    (150, (_request("GET", "/api/v1/products/{sku}", 404),)),
    (120, (_Message(DATABASE, "INFO", "duration: {ms}.114 ms  statement: SELECT * FROM orders"),)),
    (100, (_RESERVED, _DECLINED, _request("POST", "/api/v1/orders", 402))),
    (90, (_request("POST", "/api/v1/login", 401),)),
    (25, (_RESERVED, _PROVIDER_TIMEOUT, _CHARGED, _ACCEPTED, _PLACED)),
    (25, (_Message(INVENTORY, "ERROR", "reserve failed sku={sku}: version conflict, will retry"),)),
    (20, (_MAIL_TIMEOUT,)),
    (12, (_Message(DATABASE, "ERROR", "deadlock detected in process {order}"),)),
    (12, (_Message(CACHE, "WARN", "Connection with replica 10.0.3.{small}:6379 lost."),)),
    (6, (_Message(ORDERS, "INFO", "Started OrderApplication in {small}.4 seconds"),)),
    (3, (_Message(INVENTORY, "INFO", "release 8.{small}.0 active, build {id}"),)),
    (3, (_Message(PAYMENT, "INFO", "release 5.2.{small} active, build {id}"),)),
    (3, (_Message(INVENTORY, "INFO", _RELOADED),)),
    (3, (_Message(PAYMENT, "INFO", _RELOADED),)),
)
_FLOWS = [flow for _, flow in _TRAFFIC]
_WEIGHTS = list(accumulate(weight for weight, _ in _TRAFFIC))


def _failed_order(client: str, cause: str) -> tuple[_Message, ...]:
    # The retry gives order-service more errors than the faulty component.
    return (
        _order_error("order {order} failed, 1 retry left", client, cause),
        _order_error("order {order} not placed", client, cause),
    )


_INCIDENTS = (
    _Incident(
        "currency-rounding-release",
        PAYMENT,
        FaultCategory.CODE_DEFECT,
        (
            _GoldMessage(0, PAYMENT, "INFO", "release 5.3.0 active, new module charge.rounding"),
            _GoldMessage(8, PAYMENT, "ERROR", "round_minor_units returned None for JPY"),
            _GoldMessage(40, ORDERS, "WARN", "circuit breaker for payment-service opened for 5 s"),
            _GoldMessage(75, GATEWAY, "WARN", 'msg="error rate of POST /api/v1/orders above 5%"'),
        ),
        (
            _RESERVED,
            _charge_error(
                "currency=JPY request_id={id}",
                71,
                "minor = amount * round_minor_units(currency)",
                "TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'",
            ),
            *_failed_order("PaymentClient", "shop.RemoteException: payment-service replied 500"),
            _request("POST", "/api/v1/orders", 502),
        ),
    ),
    _Incident(
        "pool-size-lowered",
        INVENTORY,
        FaultCategory.CONFIGURATION_ERROR,
        (
            _GoldMessage(
                0,
                INVENTORY,
                "INFO",
                "config reloaded revision=20417 changed: db.pool.max_size 40 -> 4",
            ),
            _GoldMessage(9, INVENTORY, "WARN", "connection pool full: active=4 max=4 waiting=57"),
            _GoldMessage(
                45, ORDERS, "WARN", "circuit breaker for inventory-service opened for 5 s"
            ),
            _GoldMessage(80, GATEWAY, "WARN", 'msg="p99 of POST /api/v1/orders above 3 s"'),
        ),
        (
            _Message(
                INVENTORY,
                "ERROR",
                "reserve failed sku={sku}: no connection after 3000 ms request_id={id}",
            ),
            *_failed_order("InventoryClient", "java.net.SocketTimeoutException: Read timed out"),
            _request("POST", "/api/v1/orders", 504, "6{ms}"),
        ),
    ),
    _Incident(
        "database-disk-full",
        DATABASE,
        FaultCategory.RESOURCE_EXHAUSTION,
        (
            _GoldMessage(
                0, DATABASE, "WARN", "free space on /var/lib/postgresql/data is below 16 MB"
            ),
            _GoldMessage(
                7,
                DATABASE,
                "ERROR",
                'could not write "pg_wal/xlogtemp.812": No space left on device',
            ),
            _GoldMessage(50, ORDERS, "WARN", "OrderRepository degraded: repeated insert failures"),
            _GoldMessage(85, GATEWAY, "WARN", 'msg="error rate of POST /api/v1/orders above 5%"'),
        ),
        (
            _RESERVED,
            _Message(
                DATABASE,
                "ERROR",
                'could not extend file "base/16384/{order}": No space left on device',
            ),
            *_failed_order("OrderRepository", "shop.DataAccessException: insert into orders"),
            _request("POST", "/api/v1/orders", 500),
        ),
    ),
)


def generate(scenario_id: str, out: Path) -> tuple[Scenario, list[Path]]:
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
    incident = _INCIDENTS[seed % len(_INCIDENTS)]
    # Seeds 1 to 3 at 3 sizes give each position to each size and to each incident one time.
    place = _ONSETS[(seed + len(match[2])) % len(_ONSETS)] + rng.uniform(-0.03, 0.03)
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
    return scenario, list(paths.values())


def _lines(
    rng: Random, incident: _Incident, onset: datetime, line_count: int
) -> Iterator[tuple[str, str, bool]]:
    """Yield the component and the text of each line, and whether it is a gold line."""
    # A round delay would make the gold lines easy to find by their time.
    gold = deque(
        (onset + timedelta(seconds=delay and delay + rng.random()), message)
        for delay, *message in incident.gold
    )
    # The requests fail after the second gold line, so that each gold line comes before its effect.
    healthy_until = gold[1][0]
    waiting: deque[_Message] = deque()
    values = {}
    written = 0
    while True:
        # The time follows the line number, so the last line is at the end of the hour.
        time = _START + _WINDOW * ((written + rng.random()) / line_count)
        is_gold = bool(gold) and gold[0][0] <= time
        if is_gold:
            time, (component, level, text) = gold.popleft()
        else:
            if not waiting:
                fails = time > healthy_until and rng.random() < _FAILING_SHARE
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


def _values(rng: Random) -> dict[str, str | int]:
    return {
        "id": f"{rng.getrandbits(48):012x}",
        "order": rng.randrange(100_000, 1_000_000),
        "sku": rng.randrange(1_000, 10_000),
        "ms": rng.randrange(12, 900),
        "small": rng.randrange(1, 60),
    }
