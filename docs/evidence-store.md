# Evidence store

The evidence store holds the log lines of one Incident. It has four operations: ingest a log file, search its lines, fetch a range of lines, and list its [Log Templates](#log-templates). Ingest also parses the lines ([Intake](#intake)). The decision and the measured times are in [ADR 0047](adr/0047-evidence-lines-in-parquet-queried-by-duckdb.md).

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
- **`any_value`** returns the value of one row of a group. All lines of a template have the same pattern, so each row is correct.
- **`count(*) OVER ()`** adds the total number of rows to each row of one page. So one query gives the page and the total.
- **`IS NOT DISTINCT FROM`** is an `=` that also accepts 2 empty values. Many lines have no component.
- **`min(row, n)`** returns the `n` lowest rows. A search uses it with `count(*)`, so one scan of the file gives the page and the total count.

## What the store guarantees

- **A stored file does not change.** Ingest writes a draft in a temporary folder and then syncs the complete file to the disk and links it to its final name. The link step cannot replace a file. A second ingest of the same content keeps the first file. Other content under the same source name raises `SourceConflictError`.
- **The content hash** is the SHA-256 of the original bytes. The same content always gives the same hash.
- **Line text is the original text**, without the line ending (`\n` or `\r\n`) and without a byte order mark at the start of the file. Parquet text must be UTF-8, so an invalid byte appears as `\xNN`. This is the one case where the text is not equal to the original.
- **Line numbers start at 1.** Only `\n` ends a line.

## Intake

Intake reads each line one time, in file order. It finds the time, the level, and the component, and it groups the lines into Log Records. `ingest` prints the result as the Intake Report. `python -m postmortem.benchmark intake` prints it for scenarios ([benchmark](benchmark.md#commands)).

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
| `express` | `GET /catalogue 200 3.2 ms - -` | No time | No | No |
| `dotnet` | `fail: Grpc.AspNetCore.Server.ServerCallHandler[7]` | No time | Yes | No |
| `level` | `2026-05-09T14:00:01Z ERROR [order-db] pool exhausted` | From the ISO time | Yes | Yes, in brackets, with small letters only |
| `text` | Each other line | From the ISO time | No | No |

- An ISO time can come before each format. In RE3 it is the time of the log collector.
- A component is a service. The logger name of Spring and the subsystem of MongoDB, such as `STORAGE`, are not components. A bracketed name with a digit or a capital is not a component, because it can be a thread or a request id.
- If one log names more than 50 components, the store keeps none of them, because they are probably thread names or request ids. The lines then have only the log file name.
- The levels are `TRACE`, `DEBUG`, `INFO`, `WARN`, `ERROR`, and `FATAL`. Each format maps to these names.

### Rules for time

The store keeps a time in UTC, to the microsecond.

- A numeric offset such as `+02:00` converts to UTC. `Z`, `UTC`, and `GMT` are UTC.
- A time with no zone, or with a zone name such as `EST`, is **uncertain**. The store reads it as UTC and sets `time_uncertain`. The report counts these lines, and the tools of the Investigator say so on each page that shows one.
- If a line has 2 times, the first certain time wins. With no certain time, the first time wins. A certain time more than 14 hours from the first one is a part of the message.
- `14:00-15:30` can be a range of times. An offset with a minus sign after a clock with no seconds is thus not used, and the time is uncertain.
- An offset or a date that is not valid gives a line with no time.
- A time range includes its start and excludes its end.

### Rules for records

A Log Record is one log line with the lines that belong to it, such as a stack trace. Each line keeps its number and its text. It takes the time, the level, and the component of its record, so a time range that finds an error also finds its stack trace.

- A line with no time belongs to the record before it. If that record has no time, the line stands alone, unless it is a part of a stack trace.
- A line that starts with a time that intake cannot read, such as `2026/05/09 18:00:00`, also stands alone. It has no time, so the parse rate shows it.
- A collector can give each row of one stack trace its own time. A row that is a stack frame, or a `Caused by` line, belongs to the record before it, if the rows are 1 s apart or less.
- A row that starts an exception has 2 conditions. The record before it has a level, and the rows are 10 ms apart or less. In RE3 these rows are less than 1 ms apart.

### The parse rate

The parse rate is the share of lines that have a time or belong to the record of another line. Measured on 2026-12-28 on the 63 development cases of RE3:

- The parse rate is 100.00%: all 4,759,841 lines. The converter puts the collector time on each message, so this number is easy to reach on RE3.
- A harder check: 1,783,735 records also have a time inside the message, in 9 formats. We parsed that time alone and compared it with the collector time. Each one agrees to within 1.1 s.
- No line that looks like a stack frame starts a record. The cases have 557,850 of them.
- In 58 records of `adservice`, the frames belong to a request line. The collector stored the rows of 2 threads in mixed order, and the store does not change the order of the evidence.
- 2,183,783 records are `text`. Most services of RE3-OB, and the `front-end` of RE3-SS, write no time and no level.

### Known limits

- Intake reads the formats of RE3. Other layouts, such as `[main] ERROR`, PostgreSQL logs, and general JSON lines, are `text` with no level. Without an ISO time at the start, they also have no time.
- A Go panic, or a Python traceback that contains a second traceback, is one record only if its rows have no collector time.

## Log Templates

A Log Template is the pattern that a group of log lines shares, such as `order <*> took <*> ms`. **The method:** intake replaces the parts of a line that look variable, such as numbers and ids, with `<*>`, and keeps one copy of each masked line. Then it compares the copies word by word, and a word that has many different values also becomes `<*>`.

`python -m postmortem.benchmark templates ID` prints the templates of a scenario. Measured on 2026-12-29:

| Evidence | Lines in one case | Templates in one case (median) |
| --- | ---: | ---: |
| RE3-OB, 21 development cases | 61,839 to 97,016 | 58 to 70 (62) |
| RE3-SS, 21 development cases | 41,888 to 141,575 | 150 to 416 (275) |
| RE3-TT, 21 development cases | 17,250 to 95,916 | 206 to 478 (451) |
| Long evidence, incident 3 | 1,000,000 | 58 |

### Rules for templates

- **Each line has exactly one template,** so the counts add up to the line count.
- **A template has one source, one component, and one level.** A line that names no component has the name of its log file.
- **The id is stable.** It is a hash of the source, the component, the level, and the pattern. The store writes it with the lines, in a file that does not change. The same log under the same name gives the same ids in each store.
- **A pattern has no color codes, and no time at its start.** It has the first 100 words of the line.
- **Java, .NET, and Node.js stack frames share the template `(stack frame)`,** one for each component and level. An exception line has its own template. So has each line of a Python traceback.

### Which lines share a template

Lines share a template only if they have the same punctuation, and the same failure words in the same places. These rules prefer 2 templates to 1, because a rare failure must not hide in a frequent message.

- **A failure word never becomes `<*>`.** These are the level names, and words that contain a part such as `fail`, `timeout`, or `refused`. `_KEPT` in `line_templates.py` has the list.
- **A status never becomes `<*>`.** It is a number of 1 to 3 digits after `status`, `code`, `errno`, or `rc`, or an HTTP status after a request line or a word such as `returned`. A duration or a row count is not a status.
- **A word is variable if it has more than 100 values.** With 9 to 100 values, it is variable if most values are on 1 or 2 lines. So the names of users become `<*>`, and the names of events that come back do not.
- **Half of the words of a phrase must be equal.** A phrase is a run of words with no quote, bracket, colon, or `=` between them. So `"msg":"cache cleared"` and `"msg":"payment refused"` stay apart, although their JSON keys are equal. One word after a key, such as `user=ada`, does not need equal words.
- **After 3 splits on words with few values, the other words that vary become `<*>`.** Without this limit, a line with 10 flags would give 1,024 templates.
- **Each combination of such words needs 10 lines on average,** and 100 combinations is the limit for one kind of message. If there are more, the last words of the line become `<*>`. So an access log keeps its paths and loses its user agents.

### Known limits of templates

- These pairs share a template: `0 errors` and `812 errors`, `3/3` and `0/3`, `ORA-00000` and `ORA-01555`, `code 1000` and `code 1006`. So do the statuses of HAProxy, IIS, and AWS load balancer logs.
- A failure word that is not on the list, such as `terminated`, can become `<*>` in a line with more than 3 words that vary.
- A name with a failure word, such as `job-abc-failed`, gives one template for each name.
- An opaque id with one group of digits or none, such as `lCaBU`, stays if it comes back in many lines. RE3-SS has such session ids.
- One word after a key that has more than 8 values, each on 1 or 2 lines, becomes `<*>`. This can hide the name of a rare event.
- Messages with few fixed words, such as `login ada bob`, get almost as many templates as lines. Intake then takes longer: 200,000 lines of 12 random words took 17.7 s.
- The method finds values by their form. A name such as `Travel2` looks like an id, so its pattern has `<*>`.
