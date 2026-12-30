# Unslop audit 05: frontend/src/app/evaluations/page.tsx

Scope: D:\postmortem\frontend\src\app\evaluations\page.tsx (853 lines). Read-only audit. No source file was edited.
Shared classes come from frontend/src/app/globals.css. Line references are to page.tsx unless a file is named.

## 1. Map

| Lines | Component | What it shows |
|---|---|---|
| 12-215 | `EvaluationsPage` | State, data load, grouping of runs by scenario and mode. Header, error card, loading text, empty state, "Demo scenarios" group, "Your incidents" group |
| 133-153 | header | Eyebrow "Internal · demo fixtures", h1 "Evaluations", intro paragraph, "Run all evaluations" button |
| 155-164 | error card | Rose card with error text and Retry |
| 168-173 | empty state | Dashed box "No demo scenarios available" |
| 175-210 | Demo scenarios group | Collapsible card, count badge, right-side label, Legend, list of ComparisonCard |
| 218-251 | `IncidentEvaluations` | Collapsible "Your incidents" group, count badge, label, empty text or IncidentEvalCard list |
| 253-311 | `IncidentEvalCard` | One real-incident eval: title, "Incident" badge, PassBadge, date, Open incident link, ChecksPanel, Citation validity metric, Judge metric |
| 314-319 | `REFERENCE_FREE_DIMENSIONS` | Four judge dimension keys and labels |
| 321-363 | `ReferenceFreeJudgeBreakdown` | Toggle, explanatory paragraph, 2-col list of "n/5" scores, italic rationale quote |
| 365-382 | `Legend` | Key: dot colors, check mark, judge definition |
| 384-465 | `ComparisonCard` | One scenario: toggle button (title, "Demo scenario" badge, id, two VerdictPills), Run/Re-run button, expanded body with two ConfigColumns, DeltaRow, Provenance |
| 467-478 | `VerdictPill` | "multi-pass: passing/failing/not run" pill |
| 480-512 | `DeltaRow` | Three deltas: judge overall, failing checks, model calls |
| 514-530 | `DeltaCell` | Centered signed number and label |
| 532-605 | `ConfigColumn` | One mode column: title, PassBadge, ChecksPanel, two Metrics, JudgeBreakdown, WarningCodes, cost row (calls, tokens, latency) |
| 607-665 | `ChecksPanel` | "n/m passing", info button "i", failing list or full list of checks with explanations |
| 668-692 | `CHECK_INFO` | Copy for 13 check names (strings, user visible) |
| 694-741 | `JudgeBreakdown` + `JUDGE_DIMENSIONS` | Six judge dimension scores, italic rationale |
| 743-759 | `WarningCodes` | Amber pills with warning code and count |
| 761-799 | `Provenance` | `<details>` with 9 mono key/value rows |
| 801-808 | `Metric` | Bordered mini card with label and value |
| 810-829 | `Cost` | Center-aligned number and label |
| 831-837 | `PassBadge` | Green "passing" or red "failing" pill |
| 839-848 | `Chevron` | "▸" text glyph, rotates 90deg |
| 850-853 | `signed` | Format helper for +/- numbers |

## 2. Overall verdict

Heavy-ish slop. The page has no emoji, no gradients, no glows and no 700+ weights in this file. The slop is in the shared classes and in structure:
- Pills everywhere (10 `badge` uses plus 4 verdict/pass pills).
- Uppercase-style `.label` used as a micro heading on 12 sites.
- Slate default palette plus indigo accent (Tailwind default, nobody chose it).
- Equal cards inside equal cards, 3 levels deep, every level with a border and radius.
- Text glyphs (`▸`, `✓`, `✗`, `i`) as icons.
- Pass/fail shown as colored pills, not as a scannable table.
- Copy has internal jargon and trailing periods.

## 3. Findings by group in signs.md

### Surfaces and color
- Indigo as accent on the "multi-pass" word. 139-140: `font-medium text-indigo-700`. Fix: one accent from the direction (page uses it only for multi-pass identity); darken to 4.5:1 if used as text.
- Indigo tinted multi-pass column. 542: `border-indigo-200 bg-indigo-50/40`. Fix: neutral surface; mark multi-pass with a 2px accent top rule or accent dot only.
- Indigo dot in Legend. 369: `bg-indigo-500`. Fix: keep as the single accent mark, same dot used in the column header.
- Tinted fills at 40% and 60% opacity on surfaces. 156 `bg-rose-50/40`, 194 and 237 `bg-slate-50/40`, 494 `bg-slate-50/60`, 542 `bg-slate-50/60`, 169 and 239 `bg-white/70`. Fix: use solid ramp steps, no fractional-opacity fills.
- Near identical text greys. Slate steps used: 400, 500, 600, 700, 800, 900 (lines 138, 166, 171, 263, 338, 344, 424, 655-657, 790-791, 823). Fix: three text roles (primary, secondary, muted).
- Status color on text and fill at once. 173 more: `text-emerald-700` on `bg-emerald-50` on `ring-emerald-200` (474, 476, 833, 835). Fix: one dot plus plain text, no fill.
- Border color 12 distinct per-component choices: `border-slate-200` (many), `border-slate-300` (239, 169, 626), `border-indigo-200` (542), `border-rose-200` (156). Fix: one hairline token (text color at 6 to 10%).
- Global (globals.css:29-30): two radial color washes on body (indigo 6% top right, sky 5% bottom left), `background-attachment: fixed`. Affects this page. Fix: remove.
- Shadows: `shadow-sm` on `.card` (globals.css:72), `.button-*` and the two inline buttons (270, 435). Fix: hairline plus surface step, no shadow.

### Type
- Eyebrow `.label` is semibold with `tracking-wide` (globals.css:90). Used at 135, 190, 233, 527, 615, 748, 804, 826. Fix: sentence case, weight 400 or 500, normal tracking, muted color. (Line 527 already overrides with `normal-case tracking-normal`, proof the base is wrong.)
- `.label` is used for long descriptive strings at 190 and 233 ("graded against ground truth · multi-pass vs baseline"). Fix: muted small text, not a label.
- H1 `text-3xl font-semibold tracking-tight` at 136. Fix: weight 500; tight tracking is fine only on large display text.
- `font-semibold` x12 (136, 185, 230, 259, 351, 419, 526, 546, 729, 823, 626, 170). Fix: weight 500 max; hierarchy from size and color.
- `font-medium` x14 on small text and inline emphasis (138, 140, 241, 333, 447, 639, 653, 715, 784, 805, plus `.badge` and buttons). Fix: keep 500 only on interactive labels and values.
- `italic` for the judge rationale. 357 and 735: `text-xs italic leading-relaxed`. Fix: regular style with muted color and a left hairline rule, or a plain quote.
- Number formats are mixed and not tabular:
  - 290, 567: `{n}/{m} verified`.
  - 295, 572: `{x.toFixed(2)} / 5` (spaces around slash).
  - 351, 729: `{score}/5` (no spaces).
  - 618: `{passed}/{total} passing`.
  - 597: `{latency} ms`.
  - 588: `n/a` or raw number with no thousands separator (585-594). `total_tokens` is printed with no grouping.
  - 497, 502, 507: `signed()` with 2 and 0 digits.
  - None has `tabular-nums`. Fix: one format (`4/5`, `0.92`), `tabular-nums`, `font-mono` for figures.
- Sizes: `text-3xl`, `text-lg` (526), `text-sm`, `text-xs`, `text-[11px]` (626). Fix: 4 sizes from a scale; drop the 11px.
- Small text with tracking: `.label` `tracking-wide` on text-xs. Fix: normal tracking.

### Icons
- Text glyph `▸` as chevron. 845. Used 5 times (184, 229, 335, 416, 717). Fix: lucide `ChevronRight` 16px, stroke 1.5, muted.
- `✓` and `✗` glyphs. 375, 639, 651. Fix: lucide `Check` and `X` 16px, or a small status dot. Text glyph weight and size differ per font.
- Info button is a letter "i" in a circle. 620-629: `h-5 w-5 rounded-full border-slate-300 text-[11px] font-semibold`. Fix: lucide `Info` 16px inside a 24px hit area (`h-6 w-6`), rounded-md.
- No icon box with a fixed width in rows. Chevron and title are aligned by `gap-2` only (183-185, 228-230).

### Spacing
- No arbitrary spacing values (`[Npx]`) in this file. The only arbitrary value is `text-[11px]` at 626.
- Off-grid steps (not multiples of 4): `gap-1.5` (6px) at 333, 368, 371, 435, 749 and in `.badge`; `py-2.5` (10px) 367; `mt-0.5` (2px) 263, 422, 655; `gap-x-5 gap-y-1.5` 367; `px-2.5 py-0.5` `.badge`; `h-5 w-5` (20px, fine); `h-8` (32px, fine).
- 2px nudges are allowed inside small controls but `mt-0.5` between title and meta is a stray nudge. Fix: `gap-1` (4px).
- Mixed paddings between sibling surfaces: group header `px-5 py-4` (180, 225), scenario card header `px-4 py-3` (409), group body `p-3` (194, 237), card body `p-4` (444), IncidentEvalCard `p-4` (255), ConfigColumn `p-4` (544), Metric `p-3` (803), DeltaRow `p-3` (494), checks list `p-3` (646). Fix: panel 16 or 20 in one place, cards 16, tight items 12.
- Nesting depth: page card (176) > group body (194) > ComparisonCard (408) > ConfigColumn (544) > Metric (803) / checks list (646). Five bordered boxes deep. Fix: flatten (see section 7).
- Vertical rhythm: `space-y-8` page, `space-y-3` list, `space-y-4` column (553), `space-y-2` checks, `mt-1`, `mt-1.5`, `mt-2`, `mt-3`, `mt-4`. Eight different top margins. Fix: 4, 8, 16, 24, 32 only.

### Copy
- Internal eyebrow. 135: "Internal · demo fixtures". Fix: remove (page title carries context). Also an em-dash-like middle dot separator.
- Trailing periods on non-paragraph strings:
  - 171: "No scenario fixtures were found to evaluate." (one sentence under a heading, treat as caption; drop period).
  - 264: no period but uses " · " joiner and "floor only (no ground truth)".
  - 447: "Not run yet. Use Run to evaluate this scenario." (two sentences, ok as paragraph).
  - 551: "Not run yet." Fix: "Not run".
  - 657: "This run:" label is fine.
- Em-dashes in UI copy: 497 `"—"` (value placeholder, ok as a figure placeholder; keep or use "n/a"), 779 `"—"` (same), 339-340 "honesty — not whether", 670 "floor — the judge", 676 "insufficient — and does", 680 "signal: the baseline" (colon ok), 690 "output" after "overclaim phrases — penalizes". Fix: replace prose em-dashes with periods or commas.
- Hype and jargon: 142 "earns its cost", 140 "causal analysis", 369 "= the product", 190 "graded against ground truth", 233 "deterministic floor · reference-free judge (no ground truth)", 241-242 "deterministic trust floor", 376 "deterministic trust floor". Fix: plain words, one term per concept. "Trust floor", "floor", "deterministic checks" and "mechanical citation-validity floor" (670) name the same thing four ways.
- Wordy or defensive strings: 166 "Loading evaluations…" (fine, short; keep as "Loading"), 299 title tooltip (long), 598 tooltip (long), 592 tooltip (long). Fix: shorten.
- Unicode ellipsis "…" in 151, 166, 439: allowed, consistent. Keep.
- Parenthetical qualifiers in labels: 496 "Judge overall (multi-pass − baseline)", 501 "Failing checks (multi-pass − baseline)", 506 "Model calls (cost of the extra passes)", 293 "Judge (reference-free)", 570 "Judge (semantic)", 590 "not scored (no model)". Fix: label plus separate compare text ("vs builder-only").
- Change text has no reference phrase. DeltaRow shows `+0.40`, `-2`, `+14` with labels in parentheses. Fix: "+0.40 vs builder-only".
- Inconsistent casing and names: "Multi-pass causal analysis" (452) vs "multi-pass" (426) vs "Builder-only baseline" (453) vs "builder-only" (427). OK as names, but pills use lowercase mode names.
- Badge "Demo scenario" (420) repeats on every row in a list already titled "Demo scenarios" (185). Badge "Incident" (260) repeats in a list titled "Your incidents" (230). Fix: remove both.
- Placeholder-like proof: none. No exclamation marks found. No emoji found.

### Components
- Pills for everything. `.badge` is `rounded-full ... ring-1` (globals.css:80). Uses in page.tsx: 186 count, 231 count, 260 "Incident", 420 "Demo scenario", 470 VerdictPill not run, 474 VerdictPill passing, 476 VerdictPill failing, 751 warning codes, 833 PassBadge passing, 835 PassBadge failing. Fix: counts become muted mono text; status becomes a 6px dot plus text; warning codes become mono text list; "Incident" and "Demo scenario" are removed.
- Duplicate verdict. The scenario header (426-427) shows two VerdictPills, and each column shows a PassBadge (547) for the same value. Fix: show once.
- Pill text repeats the mode name: "multi-pass: passing" (474). Fix: a two-row mini table (see section 6).
- Equal cards side by side. Two `ConfigColumn`s (451-454) have the same structure and the same size. This is the intended comparison but it is built as two stacked card trees. Fix: one comparison table with two value columns.
- Mini card per metric. 803: `Metric` is a bordered card with a label and a value. Used 4 times (280, 293, 557, 570). Fix: plain rows in a definition list.
- Stat-style delta strip with `text-center` (525) and equal thirds (494). Fix: three figures, left aligned or in table form, aligned right in mono.
- Info button is a round pill with a letter (626). Fix: icon button with the control radius.
- Buttons not on the shared classes. 270 (Open incident link) and 435 (Run / Re-run) repeat a hand-written copy of `.button-secondary` at `h-8 text-xs`. Fix: add one `button-sm` variant in globals.css and use it.
- `.dot` class used at 369 and 372 (`<span className="dot bg-...">`) has no definition in any file under frontend/src (grep for `.dot` finds only `.badge-dot` at globals.css:83). The legend dots likely do not render (zero size). Verify in browser. Fix: use `badge-dot` or a defined `size-1.5 rounded-full`.
- Radius set is rounded-full x1 (626), rounded-lg x6 (180? no: 239, 270, 367, 435, 646, 803), rounded-xl x5 (169, 255, 408, 494, 544), plus `.card` rounded-xl and `.badge` rounded-full. Nested radii: card (xl, 12) > ComparisonCard (xl, 12) > ConfigColumn (xl, 12) > Metric (lg, 8) with 12 to 16px padding between. Inner radius should be outer minus padding. Fix: panel 16, card 12, control 8, inner row 4 to 8; remove the extra levels.

### Landing/heroes
- Not applicable. No hero. The header is a plain page header.

### Visuals
- None. No decorative blobs or images in this page. A rich chart is a missing moment (see section 6).

### Motion
- No `animate-*` classes in this file.
- `transition` (bare, which is `transition-all`-like: Tailwind `transition` covers color, background, border, text decoration, fill, stroke, opacity, shadow, transform, filter, backdrop-filter) at 180, 225, 270, 333, 435, 626, 715 and in `.button-*`, `.badge` none, inputs (globals.css:42). Fix: `transition-colors` by name.
- `transition-transform` at 843 for the chevron: fine; keep with a named duration.
- No `hover:scale`. No entrance animation.
- `<details>` for Provenance (783) has no animation. Fine.

## 4. Required inventories

### Arbitrary Tailwind values
- 626: `text-[11px]` (only one in the file).
- Inherited: `min-h-[6rem]` at globals.css:56 on textarea. Not on this page.

### Color families (count of utility uses in page.tsx)
- slate: 91
- rose: 15 (156, 157, 285-ish `text-rose-700` 287, 565, 617, 638, 650, 470-476 pill, 523, 835)
- emerald: 12
- amber: 6 (420, 751, plus badge ring)
- indigo: 4 (140, 369, 542 x2)
- sky: 3 (260 x3)
- Total families: 6. Intended after redesign: one neutral ramp, one accent, red and green only for status, toned down. Amber and sky should be removed.

### Font weights
- `font-semibold` x12 (136, 170, 185, 230, 259, 351, 419, 526, 546, 626, 729, 823)
- `font-medium` x14 (138, 140, 241, 333, 447, 639, 653, 715, 784, 805, `.button-*`, `.badge`)
- `font-mono` x3 (423, 653, 792)
- Inherited: `.label` `font-semibold` (globals.css:90).
- Target: 400 and 500 only.

### Radii
- `rounded-full`: 626 (info button), `.badge` (10 uses), `.badge-dot`, scrollbar.
- `rounded-lg`: 239, 270, 367, 435, 646, 803, `.button-*`, inputs.
- `rounded-xl`: 169, 255, 408, 494, 544, `.card`, `.card-padded`.
- Three radii at 8, 12 and full. No 16. No nested math.

### Transitions and animation
- `transition`: 180, 225, 270, 333, 435, 626, 715 (7), plus shared classes.
- `transition-transform`: 843 (1).
- `animate-*`: none. `hover:scale`: none.
- Hover rules present: `hover:bg-slate-50` (180, 225, 270, 435), `hover:text-slate-700` (333, 715, 784), `hover:border-slate-300` (270, 435, 626), `hover:border-slate-400` (626).
- Focus: the page-level buttons at 177, 222, 329, 410, 620, 711 have no `focus-visible` style. The shared `.button-*` classes use `focus:ring-4` (heavy ring, not `focus-visible`). Fix: add `focus-visible:ring-2` to all.

### Pill and badge usage
- Listed under Components: 10 `badge` uses, plus the round info button at 626 (11 pill shapes).

### Copy-rule breaks (user-visible strings)
| Line | String | Break | Fix |
|---|---|---|---|
| 135 | `Internal · demo fixtures` | internal label | remove |
| 139-142 | "analyzed twice under matched constraints... earns its cost." | long, abstract; "earns its cost" is a claim | "Each scenario runs with and without the falsification pass. Compare results and cost." |
| 171 | `No scenario fixtures were found to evaluate.` | trailing period on a one-line caption, "fixtures" jargon | `No scenarios to evaluate` |
| 190 | `graded against ground truth · multi-pass vs baseline` | `.label` with long text | `Graded against ground truth` (muted, not label) |
| 233 | `deterministic floor · reference-free judge (no ground truth)` | jargon, long | `Checks and judge, no ground truth` |
| 239-243 | "No incident evaluations yet. Open an incident ... trust floor." | jargon "trust floor" | keep as paragraph; replace "trust floor" with "checks" |
| 260 | `Incident` badge | redundant | remove |
| 264 | `Evaluated ... · floor only (no ground truth)` | jargon | `Evaluated 12 Dec 2026, no ground truth` (fixed date format) |
| 299 | title tooltip | long | shorten |
| 339-340 | "...honesty — not whether the root cause is objectively correct." | em-dash | use a period |
| 369 | `multi-pass = the product` | "= the product" is hype-ish | `Multi-pass` |
| 372 | `builder-only = baseline (no falsification)` | ok | `Builder-only baseline` |
| 375 | `✓ checks = deterministic trust floor` | glyph, jargon | `Checks: rule-based, pass or fail` |
| 378 | `judge = semantic quality only (never decides citations)` | ok | `Judge: model score, never decides citations` |
| 420 | `Demo scenario` badge | redundant | remove |
| 447 | `Not run yet. Use Run to evaluate this scenario.` | fine paragraph | keep |
| 496-507 | DeltaCell labels with parentheses | see Copy section | rewrite |
| 551 | `Not run yet.` | trailing period on label | `Not run` |
| 574, 301 | `not scored (no model)` | parenthetical | keep string (test selects on it) |
| 592 | tooltip "No tokens recorded: demo scenarios run on offline replay..." | long | shorten |
| 598 | tooltip "Wall-clock time of the offline replay..." | long | shorten |
| 670, 676, 690 | CHECK_INFO strings with em-dashes | em-dash | periods |
| 680 | "This is the headline multi-pass-vs-baseline signal" | internal framing | "Baseline fails here by design" |

Exclamation marks: none. Emoji: none. Hype words: "earns its cost" (142) only.

## 5. How data is shown now

- Pass or fail: colored pills ("passing", "failing") at 833-836, repeated per column (547) and again in the card header (426-427), plus `n/m passing` text (618) and a red bullet list of failures (633-643).
- Checks: a collapsed one-line `n/m passing`, a hidden "i" button that expands a list with name, explanation, and "This run:" detail (645-662). The list is vertical, with two lines of grey text per check. 13 checks are not comparable between multi-pass and builder-only unless the reader opens both columns.
- Scores: judge overall `x.xx / 5` (295, 572); per-dimension `n/5` in a two-column grid (344-354, 722-732). No visual scale.
- Citation: `v/t verified` in colored text (290, 567).
- Delta: three centered numbers in a gray strip (494-510).
- Cost: three centered numbers (584-600).
- The reader must compare two stacked column trees by eye. Matching rows are not aligned.

### Suggested form (Details pass)
- One comparison table per scenario with three columns: Metric, Multi-pass, Builder-only (and an optional "Difference" column). Rows, in this order:
  1. Result (dot plus "Passing" or "Failing")
  2. Checks passed (`12/13` mono, right aligned)
  3. Citations verified (`8/8`)
  4. Judge overall (`4.25`)
  5. Model calls
  6. Tokens (`12,480`, grouped)
  7. Replay latency (`182 ms`)
- Under the table, one row per failing check name (mono) with the detail, so the difference between the two modes is visible without clicking. The "Explain checks" control stays as it is.
- Aligned mono figures: `font-mono tabular-nums text-right`. One decimal rule: scores to 2 decimals, counts as integers, tokens with grouping.
- One accent only: the accent marks the multi-pass column header (2px top rule or dot) and the win in the Difference column. Everything else neutral. Status uses a 6px dot (green, red) with neutral text.
- Delta column: `+0.40 vs builder-only`, green only when good, red only when bad, neutral for model calls.
- Replace per-dimension score text with a thin 4px bar (neutral track, accent fill for multi-pass, grey fill for builder-only), one bar per dimension in a 6-row table. This is the one small chart on the page. Keep it small; no rainbow.
- Page level moment (one only): a compact scenario overview strip at the top of "Demo scenarios" showing, for each scenario, two dots (multi-pass, builder-only) in a grid of rows. It answers "does falsification pay off" in one glance and is built from the same data. Do not add a second chart.
- Provenance stays in a `<details>`; keep it mono and muted.
- Group headers: replace the two bordered collapsible cards (176, 221) with flat section headings plus a hairline, keep the toggles (`aria-expanded`).

## 6. Direction hints for this page (for the coordinator to align with the other audits)
- Product: a quiet instrument panel that proves the falsification pass makes postmortems more reliable.
- Moment: the comparison table with aligned figures and the small bar per judge dimension.
- Signature suggestion: a status dot (6px) used for pass/fail on every row across the app.
- Keep the surface neutral; accent used on the multi-pass identity only.

## 7. Playwright constraints (must not change)

Only frontend/e2e/incidents.spec.ts:404-430 touches this page. No other spec visits `/evaluations`. (conclusion-draft.spec.ts:236 only mocks an API path, not this page.)

| Spec line | Selector | Source in page.tsx |
|---|---|---|
| 405 | URL `/evaluations` | route path |
| 406 | `getByRole("heading", { name: "Evaluations" })` | h1 at 136. Must stay the only heading whose accessible name matches "Evaluations" (Playwright matches substrings, case-insensitive: do not add another heading containing "Evaluations", for example "Your incidents" is fine but "Incident evaluations" would break strict mode) |
| 408 | `getByRole("button", { name: "Run all evaluations" })` | button text at 151, exact label "Run all evaluations" (idle state). Must not be the only text of another button |
| 411 | `getByRole("button", { name: /Ambiguous deploy-related API error spike/ })` | scenario toggle button at 410-432; its accessible name is built from its content (title text at 419 plus badge, id, pills). The title text must stay inside the toggle button. Any new content in the button is fine as long as the regex still matches |
| 414 | `getByRole("button", { name: /Checkout failures from a degraded payments provider/ })` | same button |
| 417 | `getByRole("button", { name: /Latency spike from a drifted cache configuration/ })` | same button; clicked at 421 to expand. Must stay a `button` that toggles the card (`aria-expanded`, 413) |
| 423 | `getByText("passing").first()` | substring match on any element text with "passing": PassBadge (833), VerdictPill (474), `n/m passing` (618). After expand, at least one element must contain the word "passing" visible. Keep the word "passing" (lowercase match is case-insensitive substring in Playwright `getByText` with a string, so "Passing" works too, but keep at least one) |
| 424 | `getByText(/\d+\/\d+ verified/).first()` | 290 and 567 `{verified}/{total} verified`. Keep the pattern `N/M verified` in one text node (JSX renders `{a}/{b} verified` as one element text) |
| 426 | `getByText("not scored (no model)").first()` | 301 and 574. Exact words must remain, in one element |
| 428 | `getByRole("button", { name: "Explain checks" }).first()` | 620-629, `aria-label="Explain checks"`. This must stay on a `button`. The visible "i" can change to an icon; the `aria-label` must stay |
| 429 | `getByText("citation_integrity").first()` | 653 `{check.name}` shown only after the info button opens the list (645). Names come from the API. The list must remain behind the info button and show the raw check name text |

Strings and attributes that must not change:
- `Evaluations` (h1), `Run all evaluations` (button), the three scenario titles (from fixtures, not in this file), `passing`, `N/M verified`, `not scored (no model)`, `Explain checks` (aria-label on a button), the raw check name `citation_integrity` (from API), and `aria-expanded` on the scenario toggle.
- Also keep: `Seed demo scenario` is on the incidents page, not here. Do not confuse.
- Role `heading` for h1, role `button` for the toggles and the info button.
- No `data-testid` is used in this page or in the spec for it. No `role=` attributes are set in page.tsx. No other aria-labels exist on this page besides `Explain checks` (624), plus `aria-expanded` on 178, 224, 332, 413, 623, 714 and `aria-hidden` on Chevron (842).
- Caution for the redesign: if the VerdictPill or the PassBadge is replaced with a dot plus text, the page must still contain at least one visible "passing" after the scenario expands. Test 423 would otherwise fail. With the table form in section 5, the "Result" row should read "Passing" or the text "passing" (substring match is case-insensitive, so "Passing" matches).
- Caution: if the card header loses its pills, the toggle button name still has to match the title regexes. Keep the title in the button.
- Caution: "Demo scenario" badge removal is safe. The test on the incidents page uses `Seed demo scenario`, a different page.

## 8. Top 5 findings
1. Pass/fail is spread over four places (header pills, column badges, `n/m passing`, failing list). Replace with one aligned comparison table per scenario (section 5).
2. Pill overload: 10 `badge` uses, two of them redundant ("Demo scenario" at 420, "Incident" at 260). Counts and status become mono text and a 6px dot.
3. `.label` (semibold, `tracking-wide`) used on 12 sites, including long descriptive strings at 190 and 233. Sentence case, weight 400 to 500, muted.
4. Five nested bordered boxes (176, 194, 408, 544, 803), three radii, no nested math, slate-tinted 40% to 70% opacity fills. Flatten to a section plus hairline rows.
5. Text glyph icons (`▸` 845, `✓`/`✗` 375, 639, 651, round "i" 626), mixed number formats (`/ 5` vs `/5`, no `tabular-nums`), and `.dot` at 369 and 372 has no CSS definition.
