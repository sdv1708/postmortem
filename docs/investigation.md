# Investigation loop

An Investigation is a loop. In each Step, the model returns one turn, and the loop runs the tool calls of that turn on the evidence store. The loop ends with a hypothesis or as an Inconclusive Investigation. The decisions are in [ADR 0046](adr/0046-investigator-loop-replaces-fixed-prompt-chain.md) (the loop), [ADR 0048](adr/0048-own-model-loop-and-context-management.md) (the model client), and [ADR 0049](adr/0049-typed-tools-only-no-sql-or-python-tool.md) (the tools).

At this time the only model client is a scripted model: it returns prepared turns, so no command needs an API key.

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
- The commands use each log file name without its extension as a component name.

## How an Investigation ends

| End | Result |
| --- | --- |
| The tools accept a hypothesis | The hypothesis |
| 40 tool calls ran | Inconclusive Investigation, with the reason |
| 10 minutes passed | Inconclusive Investigation, with the reason |
| A turn has no tool call | Inconclusive Investigation, with the reason |

A rejected call counts as a call. The loop reads the clock when a turn arrives and after each call, and it starts no call after a limit. It does not stop a model call that is in progress, so a provider adapter must set its own timeout.

## Tools

| Tool | Input | Limit of one output |
| --- | --- | --- |
| `lines_search` | An RE2 pattern, a source, a time range, a cursor | 50 lines of 300 characters |
| `lines_fetch` | A source, the first and the last line number, a cursor | 200 lines and 16,000 characters |
| `hypothesis_propose` | The hypothesis | 1 sentence |

- Each field is required, and an optional field accepts null, because the strict mode of OpenAI needs this. The schemas have no numeric limits, because the strict mode of Anthropic rejects them. The code checks those limits.
- The schemas list the valid sources, components, and Fault Categories.
- A page gives the total count. If more lines exist, it also gives the cursor of the next page and a cheaper call.
- An error says which field is wrong and shows a valid input.
- Log text is between `<evidence>` tags. A control character appears as an escape such as `\x1b`, so one log line cannot look like two. A `<` that could start an evidence tag appears as `\x3c`.
- A line of more than 16,000 characters continues on the next page of `lines_fetch`.
- A source or component name with a control character, with `<`, or with more than 200 characters is rejected before the Investigation starts.

## Fault Categories

| Category | Meaning |
| --- | --- |
| `code_defect` | The code of the component is wrong. |
| `configuration_error` | A setting, a flag, or a credential is wrong. |
| `resource_exhaustion` | The component has no more CPU, memory, disk, or connections. |
| `network_fault` | Messages between components are late or lost. |
| `dependency_failure` | A service outside the system fails. |

## Trajectory

The Trajectory file holds the limits, each Step, and the result. A Step holds the model turn, the result of each call, and the times in seconds from the start: when the turn arrived, then when each call ended. The replay reads these times in place of the clock, so an Investigation that ended at its time limit replays to the same end.

## Trace page

The page `/investigations` lists each Trajectory file in the Trajectory folder, newest first. A click opens one Investigation, with its totals, its result, and each Step. The pages need no model, no queue, and no database row.

- The folder is `trajectories/` in the folder where the backend starts. `POSTMORTEM_TRAJECTORY_DIR` selects another one. The `run` command and the API read the same setting.
- The id of an Investigation is its file name without `.json`. The saved time is the time of the last change of the file.
- A file that is not a valid Trajectory does not stop the page. The list page shows its name.
- All visitors of one backend see the same files, because a Trajectory file belongs to no Workspace.

| Endpoint | Output |
| --- | --- |
| `GET /api/investigations` | The status, the result, and the totals of each Investigation, and the names of the unreadable files |
| `GET /api/investigations/{id}` | The same fields for one Investigation, with its limits and Steps |
