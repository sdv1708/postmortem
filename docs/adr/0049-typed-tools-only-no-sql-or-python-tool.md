# The model gets typed tools only, with no SQL tool and no Python tool

Decided 2026-12-23.

The **Investigator** and the **Falsifier** read evidence through about 10 typed tools with strict input schemas and bounded output. The model cannot run SQL or Python. We chose this because a typed tool has a known output size, a known cost, and a contract that a test can check, and because log text is untrusted input.

## The decision

- Each tool does one whole task for the model: search lines, fetch a range of lines, list **Log Templates**, compare two time windows, count lines in time buckets, list **Change Events**, record a **Finding**, propose an RCA Hypothesis, send an **Evidence Request**, conclude.
- Each tool input is a strict schema. Enumerated values and required fields make an invalid call impossible where they can.
- Each tool output has a size limit, a total count, and a cursor. A truncation notice tells the model a cheaper next call.
- Each tool error says what was wrong and shows a valid input. A tool does not return a stack trace.
- Results carry stable identifiers that the next call can use, such as a source name with a line number.
- Tool names have a prefix for the thing that they act on.

These rules follow the tool guidance that Anthropic and OpenAI publish, read on 2026-12-23.

## Considered options

- **A read-only SQL tool over the evidence store.** This is the most flexible option, and DuckDB makes it easy to build. Rejected for the first version: the output size and the cost of one call have no bound, the model must learn the table layout, and it needs sandbox settings to block file and network access. It stays as a planned experiment: the same **Sweep** with typed tools alone and with typed tools plus SQL.
- **A Python sandbox**, as the published RCA-Agent for OpenRCA uses. Rejected. That agent's best published result is 11.34%, and a later study of its runs reports a wrong reading of the data in 71.2% of them. A sandbox also widens what an instruction hidden in a log line can do.
- **One tool for each store operation.** Rejected. The published guidance says to build a small number of tools for whole tasks, not a wrapper for each low-level call.

## Consequences

- A question that the tools cannot express cannot be asked. We read Trajectories for these cases and record each one as a tool gap. A tool gap is the evidence for a new tool or for the SQL experiment.
- Each tool has contract tests on a fixed case with known output.
- Log text reaches the model only inside tool output, marked as data. The adversarial scenario set includes a log line that contains an instruction.
- The tool set is fixed during one Investigation, which also keeps the provider cache valid (ADR 0048).
