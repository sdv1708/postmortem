# Evidence store

The evidence store holds the log lines of one Incident. It has three operations: ingest a log file, search its lines, and fetch a range of lines. Ingest also parses the lines ([Intake](#intake)). The decision and the measured times are in [ADR 0047](adr/0047-evidence-lines-in-parquet-queried-by-duckdb.md).

## Commands

Run each command from `backend/`. Each command except `generate` and `bench` takes `--store DIR`, the folder of one Incident. The default is `.evidence`.

```sh
python -m postmortem.evidence generate 1000000 service.log
python -m postmortem.evidence ingest service.log
python -m postmortem.evidence search "timeout after \d+ ms" --source service.log \
    --from 2026-05-09T14:10:00Z --to 2026-05-09T14:20:00Z --limit 20
python -m postmortem.evidence fetch service.log 1200 1260
python -m postmortem.evidence bench
```

`bench` makes a log of 1,000,000 lines in the temporary folder and prints 3 timings. It exits with code 1 if a timing is over its limit. CI runs it on each pull request.

## Concepts, in the order that the code uses them

- **Parquet** is a file format that stores each column apart from the others and compresses it. A query reads only the columns that it names, so a count of the matches in the `text` column does not load the other columns.
- **DuckDB** is a database engine that runs inside the Python process, as SQLite does. It is built to scan columns, and it reads a Parquet file directly, so there is no server and no import step.
- **A row group** is a block of rows inside a Parquet file. Ours hold about 20,000 lines each, because DuckDB decodes a whole group to read one line from it.
- **Group statistics** are the lowest and the highest value of each column, stored with each row group. DuckDB skips a group that cannot hold a match, so a fetch by line number, or a search with a time range, reads only a part of the file.
- **`read_parquet`** is the DuckDB function that queries a Parquet file as if it were a table. It accepts a file pattern, so one query can read all the sources of an Incident.
- **`COPY ... TO`** is the DuckDB statement that writes the result of a query to a file. Ingest collects the lines in a temporary table, which exists only for that ingest, then writes the Parquet file with one `COPY`.
- **zstd** is the compression method of the files. In our measurement the file was 25 MB in place of 42 MB with the DuckDB default, and a search took about 20 ms longer.
- **Key-value metadata** is a set of named values stored in a Parquet file next to its rows. Ours holds the content hash.
- **`unnest`** turns a list into rows. Ingest passes each column of about 4 MB of lines to DuckDB as a list, which is much faster than one `INSERT` for each line.
- **`min(row, n)`** returns the `n` lowest rows. A search uses it with `count(*)`, so one scan of the file gives the page and the total count.

## What the store guarantees

- **A stored file does not change.** Ingest writes a draft in a temporary folder and then syncs the complete file to the disk and links it to its final name. The link step cannot replace a file. A second ingest of the same content keeps the first file. Other content under the same source name raises `SourceConflictError`.
- **The content hash** is the SHA-256 of the original bytes. The same content always gives the same hash.
- **Line text is the original text**, without the line ending (`\n` or `\r\n`) and without a byte order mark at the start of the file. Parquet text must be UTF-8, so an invalid byte appears as `\xNN`. This is the one case where the text is not equal to the original.
- **Line numbers start at 1.** Only `\n` ends a line.

## Intake

Intake reads each line one time, in file order. It finds the time, the level, and the component, and it groups the lines into log records. `ingest` prints the result as the intake report. `python -m postmortem.benchmark intake` prints it for scenarios ([benchmark](benchmark.md#commands)).

### Formats

| Format | Example | Zone in the line | Level | Component |
| --- | --- | --- | --- | --- |
| `spring` | `2024-11-23 19:15:02.290  INFO [orders,,,] 7 --- [main] c.s.Orders : ok` | No | Yes | Yes, if it has the `[name,` part |
| `logfmt` | `ts=2024-11-23T19:13:53Z caller=logging.go:62 took=3ms` | Yes | `level=` | `component=` or `service=` |
| `mongodb-json` | `{"t":{"$date":"2024-11-23T19:13:58.254+00:00"},"s":"I", ...` | Yes | Yes | No |
| `mongodb-text` | `2024-11-23T19:21:32.483+0000 I NETWORK  [conn1] end` | Yes | Yes | No |
| `redis` | `1:M 18 Nov 2024 04:40:47.068 * Background saving started` | No | Yes | No |
| `java-logging` | `Nov 18, 2024 4:52:01 AM io.grpc.Executor run`, then `SEVERE: failed` | No | On line 2 | No |
| `opentelemetry` | `[otel.javaagent 2024-12-08 15:44:55:206 +0000] [main] INFO ...` | Yes | Yes | No |
| `rabbitmq` | `=INFO REPORT==== 22-Nov-2024::02:28:24 ===` | No | Yes | No |
| `access-log` | `127.0.0.1 - - [08/Dec/2024:23:29:30 +0800] "POST /login HTTP/1.1" 200 353` | Yes | No | No |
| `dotnet` | `fail: Grpc.AspNetCore.Server.ServerCallHandler[7]` | No time | Yes | No |
| `level` | `2026-05-09T14:00:01Z ERROR [order-db] pool exhausted` | From the ISO time | Yes | Yes, in brackets |
| `text` | Each other line | From the ISO time | No | No |

- An ISO time can come before each format. In RE3 it is the time of the log collector.
- A component is a service. The logger name of Spring and the subsystem of MongoDB, such as `STORAGE`, are not components. A bracketed name that ends in a digit, such as `[exec-7]`, is a thread.
- The levels are `TRACE`, `DEBUG`, `INFO`, `WARN`, `ERROR`, and `FATAL`. Each format maps to these names.

### Rules for time

The store keeps a time in UTC, to the microsecond.

- A numeric offset such as `+02:00` converts to UTC. `Z`, `UTC`, and `GMT` are UTC.
- A time with no zone, or with a zone name such as `EST`, is **uncertain**. The store reads it as UTC and sets `time_uncertain`. The report counts these lines, and the tools of the Investigator say so on each page that shows one.
- If a line has 2 times, the first certain time wins. With no certain time, the first time wins.
- An offset or a date that is not valid gives a line with no time.
- A time range includes its start and excludes its end.

### Rules for records

A log record is one log line with the lines that belong to it, such as a stack trace. Each line keeps its number and its text. It takes the time, the level, and the component of its record, so a time range that finds an error also finds its stack trace.

- A line with no time belongs to the record before it. If that record has no time, the line stands alone, unless it is a part of a stack trace.
- A collector can give each row of one stack trace its own time. A row that is a stack frame, or a `Caused by` line, belongs to the record before it.
- A row that starts an exception belongs to the record before it if a logger wrote that record, and if the rows are 10 ms apart or less. In RE3 these rows are less than 1 ms apart.

### The parse rate

The parse rate is the share of lines that have a time or belong to the record of another line. Measured on 2026-12-28 on the 63 development cases of RE3:

- The parse rate is 100.00%: all 4,759,841 lines. The converter puts the collector time on each message, so this number is easy to reach on RE3.
- A harder check: 1,783,735 records also have a time inside the message, in 9 formats. We parsed that time alone and compared it with the collector time. Each one agrees to within 1.1 s.
- No line that looks like a stack frame starts a record. The cases have 557,850 of them.
- 2,386,780 records are `text`. Most services of RE3-OB, and the `front-end` of RE3-SS, write no time and no level.
