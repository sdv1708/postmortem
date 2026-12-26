from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from itertools import accumulate, islice
from pathlib import Path
from random import Random

_START = datetime(2026, 5, 9, 14, tzinfo=timezone.utc)

_JAVA_TRACE = """\
java.net.SocketTimeoutException: Read timed out
\tat java.base/sun.nio.ch.NioSocketImpl.timedRead(NioSocketImpl.java:288)
\tat com.shop.payment.GatewayClient.charge(GatewayClient.java:{n})
\tat com.shop.payment.PaymentService.pay(PaymentService.java:87)
Caused by: java.io.IOException: upstream closed request {id}
\tat com.shop.payment.GatewayClient.read(GatewayClient.java:{n})
\t... 14 more"""

_PYTHON_TRACE = """\
Traceback (most recent call last):
  File "/app/inventory/reserve.py", line {n}, in reserve
    row = self.pool.acquire(timeout=3)
inventory.errors.PoolTimeout: no connection after 3000 ms"""

# (weight, level, component, message, stack trace)
_RECORDS = [
    (240, "INFO", "api-gateway", "GET /healthz 200 latency_ms={small}", ""),
    (200, "INFO", "api-gateway", "POST /api/v1/orders 201 latency_ms={ms} request_id={id}", ""),
    (120, "INFO", "checkout", "order {n} accepted for user {user} request_id={id}", ""),
    (100, "DEBUG", "inventory", "reserved sku-{n} quantity={small} request_id={id}", ""),
    (
        90,
        "INFO",
        "payment",
        "charged order {n} provider=stripe latency_ms={ms} request_id={id}",
        "",
    ),
    (80, "DEBUG", "auth", "token verified user={user} ttl_s={ms}", ""),
    (60, "DEBUG", "cache", "evicted {small} keys used_mb={ms}", ""),
    (50, "INFO", "order-db", "checkpoint complete: wrote {n} buffers in {ms} ms", ""),
    (24, "WARN", "order-db", "slow query duration_ms={n} statement=SELECT * FROM orders", ""),
    (18, "WARN", "auth", "login rejected user={user} reason=bad_password", ""),
    (10, "ERROR", "payment", "charge failed request_id={id} timeout after {n} ms", _JAVA_TRACE),
    (6, "ERROR", "inventory", "reserve failed sku-{n} request_id={id}", _PYTHON_TRACE),
    (2, "ERROR", "order-db", "connection pool exhausted active=20 waiting={small}", ""),
]


def generate_log(line_count: int, seed: int = 79) -> Iterator[str]:
    """Yield the lines of a service log. The same seed gives the same log."""
    return islice(_lines(Random(seed)), line_count)


def write_log(path: Path, line_count: int) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as log:
        log.writelines(f"{line}\n" for line in generate_log(line_count))


def _lines(rng: Random) -> Iterator[str]:
    weights = list(accumulate(record[0] for record in _RECORDS))
    time = _START
    while True:
        time += timedelta(milliseconds=rng.randrange(1, 40))
        _, level, component, message, trace = rng.choices(_RECORDS, cum_weights=weights)[0]
        values = {
            "id": f"{rng.getrandbits(32):08x}",
            "user": rng.randrange(50_000),
            "n": rng.randrange(100, 10_000),
            "ms": rng.randrange(5, 900),
            "small": rng.randrange(1, 60),
        }
        stamp = time.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        yield f"{stamp} {level:<5} [{component}] {message.format_map(values)}"
        if trace:
            yield from trace.format_map(values).split("\n")
