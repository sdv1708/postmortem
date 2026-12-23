<!-- Maintainer notes (this comment is not loaded into context).
Keep this file to what an agent cannot find by reading the repository.
Delete the "Database override" section when issue #78 lands.
Delete the "Rebuild in progress" section when issue #112 lands.
-->

# Checks

| Scope | While you work | One time at the end |
| --- | --- | --- |
| `backend/` | `POSTMORTEM_DATABASE_URL=sqlite:// .venv/Scripts/python.exe -m pytest tests/<file>.py -q` | `.venv/Scripts/python.exe -m ruff check .` then `POSTMORTEM_DATABASE_URL=sqlite:// .venv/Scripts/python.exe -m pytest` |
| `frontend/` | `npm run typecheck` | `npm run lint` then `npm run build` |

Run each command from the folder in the Scope column. The backend has no type checker; `ruff` is its static check.

End-to-end tests: `scripts/e2e.sh` assumes the CI image. Before you run Playwright on this machine, read the `scripts/e2e.sh` entries in `tasks/lessons.md`.

# Database override

Set `POSTMORTEM_DATABASE_URL=sqlite://` on each pytest command and on each script that imports `postmortem.app`. That module builds an app at import. With no override it loads the hosted Postgres URL from `.env` and runs schema changes on that database.

# Rebuild in progress

A bounded investigator loop replaces the six-stage prompt chain. The old chain is the Baseline Chain: it stays runnable for comparison and gets no new features.

- Decisions: `tasks/todo.md`. Tickets: GitHub issues #78 to #112, with their order in `tasks/ticket-graph.md`.
- Before you change the design of an area, read its ADR in `docs/adr/`: 0046 the loop, 0047 the evidence store, 0048 the model client and context, 0049 the tools, 0050 scoring, 0051 benchmark scope.
- Before you name a type, a table, a screen, or a ticket, use the terms in `context.md`, section "Investigation language".

# Paid model calls

A command that calls a live model costs money. State the estimated cost in USD and wait for the owner's yes before you run it. Tests and CI use recorded trajectories and need no API key.

# Corrections

When the owner corrects an approach, add the rule and its reason to `tasks/lessons.md`. Agents on other tools read that file.

# Agent skills

issue_tracker: github
domain_docs: context.md, docs/adr/
triage_labels:
  needs-evaluation: needs-evaluation
  waiting-on-reporter: waiting-on-reporter
  ready-for-agent: ready-for-agent
  ready-for-human: ready-for-human
  wont-fix: wont-fix
