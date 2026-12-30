# Evidence lines live in Parquet files that DuckDB queries

Decided 2026-12-23. Final since 2026-12-26: the prototype meets all 3 limits on the reference machine (see "Acceptance").

Evidence lines are stored as immutable Parquet files and queried with DuckDB inside the process, behind one evidence store interface. Postgres holds all other state and the queue. We chose this because each query covers the evidence of one Incident, the files cannot change after they are written, and one row for each line in a transactional database did not scale in our measurements.

## Two terms, for a reader who is new to them

- **Parquet** is a file format that stores each column apart from the others and compresses it. A query that needs 2 columns reads 2 columns.
- **DuckDB** is a database engine that runs inside the application process, as SQLite does, but it is built for scans and aggregations over columns. It reads Parquet files directly.

## Evidence for the change

Measured on commit `bb978a6`, recorded in `tasks/architecture-review.md`:

- The Baseline Chain writes one timeline row and one citation row for each timestamped line. A 9.5 MB log produced a 107 MB database.
- Citation verification splits the full artifact text for each citation. It took 9.6 s at 10,000 lines and 35.7 s at 20,000 lines.
- The timeline endpoint ran 5,005 SQL statements and returned 3.0 MB at 5,000 lines.

## Why this fits

- **Scope.** Each query is limited to one Incident, which is at most some millions of lines. A column scan of that size needs no index to build or maintain.
- **Immutability.** A citation must always resolve to the same text. A file that is written one time gives that property by construction.
- **Time ranges.** Lines are stored in file order, which for a log is almost time order. The engine skips blocks whose time range is outside the query. File order also makes a fetch by line number fast.
- **Tables later.** Metrics are tables. The same engine reads them, so a second evidence type does not need a second store.

## Acceptance

The condition was that the prototype meets all 3 limits on the reference machine, or we use the fallback. It meets them, so we do not use the fallback.

| Operation | Limit | CI runner (reference) | Development machine |
| --- | --- | --- | --- |
| Ingest 1,000,000 lines, with parsing | 60 s or less | 4.5 s | 7.2 s |
| Pattern search over 1,000,000 lines | 500 ms or less | 120 ms | 91 ms |
| Fetch a range of 100 lines by line number | 50 ms or less | 7.6 ms | 10.7 ms |

How we measured, with `python -m postmortem.evidence bench`:

- The log is generated: 1,000,000 lines, 87 MB, stored in 17 MB.
- Search and fetch show the slowest call: 25 searches with 5 patterns, and 15 fetches at the start, the middle, and the end of the file.
- One caller runs at a time, and the operating system has the file in its cache. We did not measure a cold disk or load from many callers.
- The CI runner is GitHub Actions `ubuntu-26.04` with Python 3.12, 1 run ([run 51891437143](https://github.com/sdv1708/postmortem/actions/runs/51891437143)). The development machine is an Intel i7-8750H with Python 3.13, and the table shows the slowest of 3 runs. Both use DuckDB 2.0.1.
- Each CI run repeats the benchmark and fails if a limit is not met.
- Since 2026-12-28 (#89), ingest also detects the format, groups records, and stores 5 more columns. It takes 16.0 s on the CI runner (1 run) and 21.0 s on the development machine (the slowest of 3 runs). The table shows the times before #89.
- Since 2026-12-29 (#90), ingest also makes the Log Templates. This takes about 1 s of the 21.9 s on the development machine (the slowest of 2 runs).

## Considered options

- **One Postgres row for each line**, with text and time indexes. This is the fallback. It keeps one engine, which is simpler to operate. Rejected as the first choice: the index build is slow at ingest, hosted Postgres storage is small and costly for raw logs, and it puts high-volume immutable data in the transactional database.
- **A search or analytics server** such as ClickHouse or OpenSearch. Rejected. It is one more service to run and test, and one Incident is small enough for an in-process engine.
- **Stay on SQLite.** Rejected. The project leaves SQLite for all state.

## Consequences

- Two stores must agree. The Postgres row of an artifact holds the content hash and the file location. The file is written before the row commits, and a cleanup task removes a file that has no row.
- The API process and the worker both read lines through the evidence store interface. No other code opens a Parquet file.
- Production needs file storage that outlives a deploy. The interface is where an object store attaches.
- The owner is new to DuckDB. Tickets that touch it explain each concept in one or two sentences where it first appears.
