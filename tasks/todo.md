# PM-007: Fix Timestamp Offset and Malformed Zone Parsing

## Plan
- [x] Run baseline timestamp and timeline tests to confirm environment and reproduce PM-007.
- [x] Update `backend/postmortem/timestamps.py` to parse the entire leading timestamp token before accepting it, support minute and second precision with positive/negative offsets and `Z`/`z`, preserve exact `original_text`, and return `normalized=None, inferred=True` for invalid offsets / malformed zones instead of falling through to confident UTC.
- [x] Add unit tests in `backend/tests/test_timestamps.py` and timeline integration tests in `backend/tests/test_stages_timeline.py` covering minute and second precision, positive and negative offsets, original spelling preservation, chronological ordering, and malformed zones.
- [x] Add a Playwright E2E test in `frontend/e2e/incidents.spec.ts` verifying UTC normalization, chronological ordering across offsets, preserved spelling, and `inferred` ambiguity badge for malformed zones.
- [x] Run backend tests and Playwright verification against live backend + frontend servers, then clean up temporary servers and `_e2e.db`.

## Review
- Replaced the split `_OFFSET_PATTERN` + `_ABSOLUTE_PATTERNS` fallthrough in `backend/postmortem/timestamps.py` with a single-pass leading ISO timestamp token parser (`_ISO_TOKEN_PATTERN`, `_SPACED_OFFSET_PATTERN`, `_parse_zone`).
  - Parses minute precision (`HH:MM`) and second precision (`HH:MM:SS`, optional fractional seconds) with `Z`/`z`, explicit positive/negative numeric offsets (`±HH:MM` or `±HHMM`, attached or space-separated), or naive UTC.
  - Preserves the full original token spelling in `ParsedTimestamp.original_text`.
  - Surfaces invalid numeric offsets (e.g., `+25:00`, `-24:00`, `+02:99`, `+02`, `+2:00`) and malformed zones (e.g., `EST`, `ZZ`, `BADZONE`, `+bad`) as `ParsedTimestamp(original_text=raw_token, normalized=None, inferred=True)` instead of falling through to a confident UTC result.
  - Rejects invalid calendar dates/times (e.g., `14:28:99+02:00`, `2026-02-31T14:28+02:00`) with `None` without falling back to minute-only parsing.
- Verification run:
  - `pytest backend/tests/test_timestamps.py backend/tests/test_stages_timeline.py backend/tests/test_chunking.py`: 36 passed.
  - `pytest backend/tests/test_drafting.py backend/tests/test_evaluation.py backend/tests/test_scenarios.py`: 61 passed.
  - `pytest backend/tests/test_verification.py backend/tests/test_claim_support.py backend/tests/test_provenance.py backend/tests/test_ranking.py backend/tests/test_falsification.py backend/tests/test_reasoning.py`: 43 passed.
  - Playwright E2E (`timeline preserves explicit offsets across precisions and flags malformed zones`): passed against both `next start` (6.7s) and `next dev` (7.5s), verifying chronological UTC ordering, preserved original spellings, `inferred` badges for `+25:00` and `BADZONE`, and exported audit Markdown.
  - Full Playwright suite (`frontend/e2e/incidents.spec.ts`): 6 passed (including the new PM-007 test); 3 pre-existing unrelated failures (`Upload text file`, `Falsification challenge`, and strict-mode `Incidents` heading selector on empty state).
  - Confirmed temporary `backend/_e2e.db` removed and servers terminated cleanly.
