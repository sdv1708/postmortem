# Investigation loop

An Investigation is a loop. In each Step, the model returns one turn, and the loop runs the tool calls of that turn on the evidence store. The loop ends with a hypothesis, as an Inconclusive Investigation, or as a Failed Investigation. The decisions are in [ADR 0046](adr/0046-investigator-loop-replaces-fixed-prompt-chain.md) (the loop), [ADR 0048](adr/0048-own-model-loop-and-context-management.md) (the model client), and [ADR 0049](adr/0049-typed-tools-only-no-sql-or-python-tool.md) (the tools).

Two model clients exist. A scripted model returns prepared turns, so it needs no API key. The [live model](#live-model) calls a provider, and each call costs money.

## Commands

Run each command from `backend/`.

```sh
python -m postmortem.investigation run tests/fixtures/deploy_ambiguity_script.json \
    scenarios/deploy-ambiguity/evidence/api-gateway.log \
    scenarios/deploy-ambiguity/evidence/db-pool.log
python -m postmortem.investigation replay trajectories/deploy_ambiguity_script.json \
    scenarios/deploy-ambiguity/evidence/api-gateway.log \
    scenarios/deploy-ambiguity/evidence/db-pool.log
```

- `run` prints each Step and the result, then saves the Trajectory as `SCRIPT.json` in the Trajectory folder. `--save FILE` selects another file. The command replaces an existing Trajectory, but not its own script.
- `replay` runs the recorded turns through the same loop and the same tools. It exits with code 2 and names the first Step that differs if the evidence or the code gives another result.
- A script is a JSON list of model turns. Each turn has `text`, `tool_calls`, or both.
- The components are the log file names without their extension, and the component names that [intake](evidence-store.md#intake) finds in the lines.

## How an Investigation ends

| End | Result |
| --- | --- |
| The tools accept a hypothesis | The hypothesis |
| 40 tool calls ran | Inconclusive Investigation, with the reason |
| 10 minutes passed | Inconclusive Investigation, with the reason |
| A turn has no tool call | Inconclusive Investigation, with the reason |
| The model call fails and no retry is left | Failed Investigation, with the error code and the reason |
| The model made 5 malformed tool calls | Failed Investigation, with the code `malformed_tool_calls` and the reason |

A Failed Investigation says nothing about the evidence. Its Trajectory keeps each Step up to the failure.

A rejected call counts as a call. The loop reads the clock when a turn arrives and after each call, and it starts no call after a limit. It does not stop a model call that is in progress, so an attempt of the live model has a [time limit](#retries).

A malformed call has arguments that are not a JSON object. It returns a tool error to the model, and it also counts as one of the 40 calls. A call with a wrong field is a rejected call, not a malformed one.

## Tools

| Tool | Input | Limit of one output |
| --- | --- | --- |
| `templates_list` ([optional](#optional-tools)) | An order, a component, a time range, a cursor | 50 Log Templates of 200 characters |
| `lines_search` | An RE2 pattern, a source, a time range, a cursor. With the template tool, also a template id | 50 lines of 300 characters |
| `lines_fetch` | A source, the first and the last line number, a cursor | 200 lines and 16,000 characters |
| `finding_record` ([optional](#optional-tools)) | A [Finding](#findings) | 1 sentence |
| `hypothesis_propose` | The hypothesis | 1 sentence |

- Each field is required, and an optional field accepts null, because the strict mode of OpenAI needs this. The schemas have no numeric limits, because the strict mode of Anthropic rejects them. The code checks those limits.
- The schemas list the valid sources, components, and Fault Categories.
- A page gives the total count. If more lines exist, it also gives the cursor of the next page and a cheaper call.
- A stack trace line has the time of its record, so a time range that holds an error also holds its stack trace.
- A page that shows a time with an unknown zone says that the time is read as UTC.
- An error says which field is wrong and shows a valid input.
- Log text is between `<evidence>` tags. A control character appears as an escape such as `\x1b`, so one log line cannot look like two. A `<` that could start an evidence tag appears as `\x3c`.
- A line of more than 16,000 characters continues on the next page of `lines_fetch`.
- A source or component name with a control character, with `<`, or with more than 200 characters is rejected before the Investigation starts.

### Optional tools

A switch adds a tool, so that a [Sweep](benchmark.md#run-a-sweep) can measure its effect. With the switch off, the model gets the same tools and the same text as before the tool existed.

| Switch | Effect | Default |
| --- | --- | --- |
| `log_templates` | Adds `templates_list`, and a `template` filter to `lines_search` | Off |
| `findings` | Adds `finding_record`. `hypothesis_propose` then takes a causal chain in place of cited lines. The system text asks for Findings. | Off |

- The `features` field of a version file sets the switches. The `run` command, and `benchmark investigate`, take `--log-templates` and `--findings`.
- The Trajectory records the switches, so a replay gets the same tools.
- `templates_list` shows each kind of message one time ([Log Templates](evidence-store.md#log-templates)). Each row has the numbers of the first 3 lines, so that `lines_fetch` can read them.
- The counts and the times of a template are those of its lines in the time range.

| Order of `templates_list` | First row |
| --- | --- |
| `count` | The template with the most lines |
| `rarity` | The template with the fewest lines |
| `first_time` | The template with the latest first time. With no start of the time range, this is the newest message. |

## Findings

With the switch `findings`, a hypothesis rests on Findings, and code checks each one before the Investigation records it. This is 2 of the 3 checks of the Finding Gate ([ADR 0046](adr/0046-investigator-loop-replaces-fixed-prompt-chain.md)). No check reads the statement yet, so a Finding can still cite real lines that do not support it.

```sh
python -m postmortem.investigation run tests/fixtures/findings_script.json --findings \
    scenarios/deploy-ambiguity/evidence/api-gateway.log \
    scenarios/deploy-ambiguity/evidence/db-pool.log
```

A Finding has an id that the model selects, a statement, a start and an end, and 1 to 20 cited lines. A hypothesis has a causal chain that names Findings by id:

| Part | Content |
| --- | --- |
| `mechanism` | How the fault causes the failure. Required. |
| `trigger` | The event that started the mechanism, or null |
| `amplifying_conditions` | What made the failure worse or longer. The list can be empty. |
| `symptoms` | The Findings that show the failure. Required. |

The first 3 parts each have a statement and 1 Finding or more. Code takes the cited lines of the hypothesis from its Findings.

| Check | Rejects |
| --- | --- |
| Citation check | A Finding with a cited line that does not exist |
| Time check | A Finding whose start is not the time of its earliest cited line, or whose end is not the time of its latest one. The tolerance is 1 s. If no cited line has a time, both must be null. |
| Finding check | A hypothesis that names a Finding which is not recorded |
| Order check | The first hypothesis whose cause begins more than 1 s after the first symptom. The cause is the mechanism and the trigger together. |

- A rejection names the check and says what to fix. It shows no example of a valid input. The Investigator can send a rejected Finding again 2 times with the same id. After that, the gate rejects each Finding with this id. A new id is a new Finding, and the limit of 40 calls still applies.
- An input with a wrong field, such as a source or a time that is not valid, is not a sent Finding. It counts as a call only.
- A recorded Finding does not change.
- The order check uses the times of the cited lines, not the times that the model states. The cause begins at the earliest Finding of the mechanism and the trigger, so later evidence of the same cause is allowed. The next points give the exception for a shared Finding. For example, a service stops (the trigger), its caller fails (the symptom), and the service logs the reason after its restart (the mechanism).
- One Finding can show both the cause and a symptom. The order check ignores it as a sign of the cause if another cause Finding has a comparable time. A comparable time is a time on a clock that the symptoms also have.
- If no other cause Finding has a comparable time, the shared Finding counts. An exception that is the only sign of the fault therefore passes with no mark, but the check proves nothing about the order. If the cause also has a later Finding, such as the same exception 5 s later, the check rejects the hypothesis and then marks it.
- An amplifying condition can begin at any time, so the order check does not read it.
- Each log with no known time zone has its own clock, and all known times share one clock. The order check rejects a cause only if it is later on each clock that the cause and the symptoms share. It skips a line with no time.
- If they share no clock, the order is not known, and the check accepts it.
- The order check rejects 1 time in an Investigation, so that the Investigator looks for an earlier sign of the cause. If the next hypothesis also has a late cause, the gate accepts it and sets `late_cause` in the causal chain. The printed result and the trace page then show that the order is not supported. A log can show a cause only after its symptoms, and the Investigator must not need an unrelated line to pass.
- The order check does not judge the roles. If one part of the cause is early, a late mechanism or a late trigger passes, also if the early line has no relation to the fault.
- The Trajectory holds the recorded Findings, also when the Investigation has no hypothesis.

## Fault Categories

| Category | Meaning |
| --- | --- |
| `code_defect` | The code of the component is wrong. |
| `configuration_error` | A setting, a flag, or a credential is wrong. |
| `resource_exhaustion` | The component has no more CPU, memory, disk, or connections. |
| `network_fault` | Messages between components are late or lost. |
| `dependency_failure` | A service outside the system fails. |

## Live model

`python -m postmortem.benchmark investigate` runs an Investigation with a live model on one scenario, then scores it. See [Benchmark scenarios](benchmark.md#investigate-a-scenario).

| Setting | Meaning |
| --- | --- |
| `POSTMORTEM_LLM_BASE_URL` | An endpoint that accepts the OpenAI Chat Completions format |
| `POSTMORTEM_LLM_API_KEY` | The key of that endpoint. For an endpoint with no key, set any text. |
| `POSTMORTEM_LLM_MODEL` | A model name that has an entry in `backend/models.json` |

- `backend/models.json` holds the price of each model in USD for 1,000,000 tokens, and the `reasoning_effort` that a model needs. To use another model, add an entry. A model with no entry stops the command before a call.
- We read the prices from the [OpenAI pricing page](https://developers.openai.com/api/docs/pricing) on 2026-12-26. `long_prompt` holds the higher price of the Luna and Terra models: for a prompt of more than 272,000 tokens, the full request costs 2 times the input price and 1.5 times the output price.
- `gpt-6-luna` calls tools in this format only with `reasoning_effort` set to `none`. `gpt-6.1-terra` cannot call tools in this format, so it has no entry. OpenAI stops `gpt-4o-mini` on 2027-01-14.
- Evidence text goes to the model only as tool output. The other parts of a request are the system text, the tool definitions, and the turns of the model. The tool definitions name the sources and the components.
- Each request starts with the full content of the last one, so the provider cache can serve that part.

### Retries

An attempt that fails does not end the Investigation. The loop sends the same request again, so the model never sees the error.

- One turn has 5 attempts at most.
- The loop waits the time that the provider sends (`retry-after-ms` or `retry-after`). If that time is absent, 0, or not valid, the longest wait is 2 s, then 4 s, 8 s, and 16 s. The real wait is a random time from half of that value to all of it.
- If the wait does not end before the 10-minute limit, the Investigation fails immediately.
- An attempt has a limit of 60 s with no data. If the reply still arrives after 60 s in total, the attempt also ends.

| Error code | Cause | Retry |
| --- | --- | --- |
| `rate_limited` | HTTP 429 | Yes |
| `timeout` | The attempt reached its time limit, or HTTP 408 | Yes |
| `connection_failed` | No connection, or the connection closed before the full reply | Yes |
| `provider_error` | HTTP 500 or higher | Yes |
| `output_truncated` | The output stopped at the token limit. The loop does not use a part of it. | Yes |
| `reply_unusable` | The reply does not have the Chat Completions format, or it has no token usage, so its cost is not known | Yes |
| `quota_spent` | The account has no credit left | No |
| `input_too_long` | The prompt is larger than the context window of the model | No |
| `request_rejected` | Each other HTTP error, such as a wrong key | No |
| `malformed_tool_calls` | The limit of malformed calls. This is the code of a result, not of an attempt. | No |

### Model call records

Each attempt has one record in its Step. If each attempt fails, the last Step holds only these records.

| Field | Meaning |
| --- | --- |
| `model` | The model id that the provider returned |
| `attempt` | The number of the attempt in its Step, from 1 |
| `latency_s` | The time from the request to the full reply or to the error. It does not include the wait before a retry. |
| `input_tokens` | All input tokens. The next 2 counts are parts of it. |
| `cached_tokens` | Input tokens that the provider read from its cache |
| `cache_write_tokens` | Input tokens that the provider wrote to its cache. The Luna and Terra models have a separate price for them. |
| `output_tokens` | The tokens that the model wrote |
| `stop_reason` | The reason that the provider gave, such as `tool_calls`, `stop`, or `length`. It is `unknown` if the provider gave none, and null if no usable reply arrived. |
| `cost_usd` | The cost of the call, from the price table |
| `error_code` | The code from the table above, or null if the attempt gave a turn |
| `error_message` | The first 500 characters of the error, with the API key removed |

An attempt with no usage from the provider has 0 tokens and a cost of 0. A provider can still bill an attempt that timed out, so the total can be too low.

## Trajectory

The Trajectory file holds the limits, the switches, each Step, the recorded Findings, and the result. A Step holds the model turn with its model call records, the result of each call, and the times in seconds from the start: when the turn arrived, then when each call ended. The replay reads these times in place of the clock, so an Investigation that ended at its time limit replays to the same end.

## Trace page

The page `/investigations` lists each Trajectory file in the Trajectory folder, newest first. A click opens one Investigation, with its totals, its result, its Findings, and each Step. In the causal chain, a click on a Finding id shows that Finding. The pages need no model, no queue, and no database row.

- The folder is `trajectories/` in the folder where the backend starts. `POSTMORTEM_TRAJECTORY_DIR` selects another one. The `run` command and the API read the same setting.
- The id of an Investigation is its file name without `.json`. The saved time is the time of the last change of the file.
- A file that is not a valid Trajectory does not stop the page. The list page shows its name.
- All visitors of one backend see the same files, because a Trajectory file belongs to no Workspace.

| Endpoint | Output |
| --- | --- |
| `GET /api/investigations` | The status, the result, and the totals of each Investigation, and the names of the unreadable files |
| `GET /api/investigations/{id}` | The same fields for one Investigation, with its limits, Findings, and Steps |
