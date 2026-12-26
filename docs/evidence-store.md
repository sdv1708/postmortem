# Evidence store

The evidence store holds the log lines of one Incident. It has three operations: ingest a log file, search its lines, and fetch a range of lines. The decision and the measured times are in [ADR 0047](adr/0047-evidence-lines-in-parquet-queried-by-duckdb.md).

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
- **`unnest`** turns a list into rows. Ingest passes the lines to DuckDB as lists of about 4 MB, which is much faster than one `INSERT` for each line.
- **`min(row, n)`** returns the `n` lowest rows. A search uses it with `count(*)`, so one scan of the file gives the page and the total count.

## What the store guarantees

- **A stored file does not change.** Ingest writes a draft in a temporary folder and then syncs the complete file to the disk and links it to its final name. The link step cannot replace a file. A second ingest of the same content keeps the first file. Other content under the same source name raises `SourceConflictError`.
- **The content hash** is the SHA-256 of the original bytes. The same content always gives the same hash.
- **Line text is the original text**, without the line ending (`\n` or `\r\n`) and without a byte order mark at the start of the file. Parquet text must be UTF-8, so an invalid byte appears as `\xNN`. This is the one case where the text is not equal to the original.
- **Line numbers start at 1.** Only `\n` ends a line.

## Rules for time

The time of a line comes from an ISO timestamp at the start of the line. The store keeps it in UTC, to the microsecond.

- A numeric offset such as `+02:00` converts to UTC.
- A time with no zone is read as UTC. Issue #89 changes this: it marks such a time as uncertain.
- An invalid zone, or a zone name attached to the time such as `14:28:31EST`, gives a line with no time.
- A zone name after a space, such as `14:28:31 EST`, is not detected. The time is read as UTC until issue #89.
- A time range includes its start and excludes its end. A line with no time, such as a stack trace line, is outside each time range until issue #89 attaches it to the record before it.
