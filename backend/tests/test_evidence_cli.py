from __future__ import annotations

import os
import re
import subprocess
import sys
from itertools import islice, pairwise

import pytest

from postmortem.evidence import EvidenceStore, bench
from postmortem.evidence.__main__ import main
from postmortem.evidence.generator import generate_log

LOG = (
    b"2026-05-09T14:00:00Z INFO  started \xe2\x9c\x93\r\n"
    b"2026-05-09T14:00:01Z ERROR first\r\n"
    b"\tat com.shop.Payment.charge(Payment.java:42)\r\n"
    b"2026-05-09T14:00:02Z ERROR second\r\n"
)


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "api.log").write_bytes(LOG)

    def run(*arguments: str) -> tuple[int, str, str]:
        code = main(arguments)
        out, err = capsys.readouterr()
        return code, out, err

    return run


def test_ingest_prints_line_count_time_range_and_stored_size(run, tmp_path):
    code, out, _ = run("ingest", "api.log")

    (stored,) = (tmp_path / ".evidence").iterdir()
    assert code == 0
    assert re.search(r"^lines +4$", out, re.M)
    assert "2026-05-09T14:00:00+00:00 to 2026-05-09T14:00:02+00:00" in out
    assert f"{stored.stat().st_size:,} bytes" in out


def test_ingest_prints_the_intake_report(run, tmp_path):
    (tmp_path / "app.log").write_text(
        "2026-05-09 14:00:00 ERROR [cart] failed\n\tat a.B.c(B.java:1)\n"
        "2026-05-09T14:00:01Z ts=1 caller=x\n"
    )

    _, out, _ = run("ingest", "app.log")

    assert re.search(r"^records +2$", out, re.M)
    assert re.search(r"^parse rate +100.00%$", out, re.M)
    assert re.search(r"^formats +level 1, logfmt 1$", out, re.M)
    assert re.search(r"^components +cart$", out, re.M)
    assert re.search(r"^warning +The time zone of 2 lines is not known", out, re.M)


def test_search_prints_matches_total_and_the_cursor_of_the_next_page(run):
    run("ingest", "api.log")

    code, out, _ = run("search", "ERROR", "--limit", "1")
    assert code == 0
    assert out.splitlines() == [
        "api.log:2: 2026-05-09T14:00:01Z ERROR first",
        '1 of 2 matches. Next page: --cursor "2:api.log"',
    ]

    _, out, _ = run("search", "ERROR", "--limit", "1", "--cursor", "2:api.log")
    assert out.splitlines() == [
        "api.log:4: 2026-05-09T14:00:02Z ERROR second",
        "1 of 2 matches. No next page.",
    ]


def test_search_takes_a_time_range_and_a_source(run):
    run("ingest", "api.log", "--source", "checkout")

    _, out, _ = run(
        "search",
        "ERROR",
        "--source",
        "checkout",
        "--from",
        "2026-05-09T14:00:01Z",
        "--to",
        "2026-05-09T16:00:02+02:00",
    )

    assert out.splitlines()[0] == "checkout:2: 2026-05-09T14:00:01Z ERROR first"
    assert "1 of 1 matches" in out


def test_fetch_prints_only_the_original_lines(run):
    run("ingest", "api.log")

    code, out, _ = run("fetch", "api.log", "1", "3")

    assert code == 0
    assert out.splitlines() == LOG.decode().splitlines()[:3]


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("ingest", "missing.log"), "missing.log"),
        (("fetch", "missing.log", "1", "2"), "missing.log"),
        (("search", "("), "pattern"),
    ],
)
def test_a_bad_input_prints_one_error_line(run, arguments, message):
    run("ingest", "api.log")

    code, out, err = run(*arguments)

    assert (code, out) == (2, "")
    assert message in err
    assert "Traceback" not in err


def test_the_module_prints_utf8_when_the_console_encoding_is_not(tmp_path):
    (tmp_path / "api.log").write_bytes(LOG)
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}

    def command(*arguments: str) -> bytes:
        return subprocess.run(
            [sys.executable, "-m", "postmortem.evidence", *arguments],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout

    command("ingest", "api.log")
    assert command("fetch", "api.log", "1", "1").decode().strip() == LOG.decode().splitlines()[0]


def test_generated_log_is_repeatable_and_has_the_requested_size():
    lines = list(generate_log(5_000))

    assert len(lines) == 5_000
    assert lines == list(generate_log(5_000))
    assert lines != list(generate_log(5_000, seed=1))
    assert lines[:100] == list(islice(generate_log(1_000_000), 100))


def test_generated_log_has_components_noise_and_stack_traces(tmp_path):
    body = "\n".join(generate_log(20_000)).encode()
    (tmp_path / "service.log").write_bytes(body)

    with EvidenceStore(tmp_path / "store") as store, open(tmp_path / "service.log", "rb") as log:
        store.ingest("service.log", log)
        lines = store.fetch("service.log", 1, 20_000)

    traces = [line for line in lines if line.number > line.record]
    assert len({line.component for line in lines}) >= 5
    assert all(line.level and line.component for line in lines)
    assert all(earlier.time <= later.time for earlier, later in pairwise(lines))
    assert any(line.text.startswith("\tat ") for line in traces)
    assert any(line.text.startswith("Caused by: ") for line in traces)
    assert 0.01 < len(traces) / len(lines) < 0.2
    assert sum("/healthz" in line.text for line in lines) > 100


def test_generate_writes_a_log_file(run, tmp_path):
    assert run("generate", "250", "service.log")[0] == 0

    assert (tmp_path / "service.log").read_bytes().count(b"\n") == 250


def test_bench_prints_three_timings_against_their_limits(run):
    code, out, _ = run("bench", "--lines", "3000")

    assert code == 0
    for name, limit in (("ingest", "60,000"), ("pattern search", "500"), ("line fetch", "50")):
        assert re.search(rf"^{name} +[\d,.]+ ms +{limit} ms +pass$", out, re.M), out


def test_bench_accepts_a_small_log(run):
    assert run("bench", "--lines", "1")[0] == 0


def test_bench_fails_when_a_limit_is_not_met(run, monkeypatch):
    monkeypatch.setattr(bench, "LIMITS_MS", {**bench.LIMITS_MS, "line fetch": 0})

    code, out, _ = run("bench", "--lines", "3000")

    assert code == 1
    assert re.search(r"^line fetch .*FAIL$", out, re.M)
