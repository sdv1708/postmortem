# Unslop audit 03: incident detail page, part 1 (lines 1 to 2125)

File: `frontend/src/app/incidents/[id]/page.tsx` (referred to as `page.tsx`). All line numbers are in that file.
Method: unslop `SKILL.md` and `references/signs.md`. Shared classes come from `frontend/src/app/globals.css`.
Read-only audit. No source file was edited.

## 0. Overall verdict

Light to medium slop. The file has no emoji, no gradients on its own markup, no glows, no gradient text, and no exclamation marks. The main problems are:

1. The color system is not chosen. 133 slate uses, 38 rose, 21 amber, 15 indigo, 12 emerald, 6 violet. Six semantic hues are used as decoration on badges, not as meaning.
2. 20 `badge` pills. The pill is the main component for status, counts, model names, hashes and chunk numbers. The signs list calls this "glowing pills for counts".
3. Inline status text uses `text-xs text-slate-500`. This one string is used 14 times as an exact className and appears in 27 lines.
4. Loading and motion: 6 `animate-pulse` skeleton bars (lines 478 to 486), plus the shared `Spinner`.
5. Copy: "..." versus "…" is mixed, em-dashes are in 12 UI strings, and `Back to all incidents` and `Evidence` sections use long wordy descriptions.
6. Everything sits on indigo/slate defaults from `globals.css` (`--accent: #4f46e5`, background radial washes). That is a Tailwind-default look, not a product direction.

Inherited from `globals.css` (affects every line in this range, listed once):
- `globals.css:28-30` two radial color washes on `body` (indigo 6% at top right, sky 5% at bottom left). Remove.
- `globals.css:21-23` `html { font-size: 103% }` creates non-4px rem values.
- `globals.css:42` inputs: `rounded-lg`, `shadow-sm`, `transition` (bare), `ring-4` focus at `globals.css:48`.
- `globals.css:60,64,68` buttons: `shadow-sm`, `transition` (bare), `ring-4`. All buttons are `h-10 rounded-lg`.
- `globals.css:72,76` cards: `rounded-xl shadow-sm`.
- `globals.css:80` badge: `rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset`. This is the pill.
- `globals.css:90` label: `text-xs font-semibold tracking-wide text-slate-600`. Small text with wide tracking and weight 600.

## 1. Map of components and sections in range

| Lines | Component | What the user sees |
|---|---|---|
| 1-67 | imports | none |
| 69-81 | types | none |
| 83-416 | `IncidentOverviewPage` (default export) | Loading skeleton, error card, then the page: back link (322-331), h1 title (335), severity badge + status control + created date (337-341), "Delete incident" button (344-353), delete error (356-360), summary card (362-367), then 3 sections: Evidence (370-391), Analysis runs (393-405), Postmortem blurb (407-413) |
| 419-425 | `INCIDENT_STATUS_OPTIONS` | none |
| 427-473 | `StatusControl` | Status badge, native select (aria-label "Incident status", 457), spinner, error text |
| 475-490 | `DetailSkeleton` | 6 pulsing grey bars (478-486) |
| 492-943 | `EvidenceManager` | "Add evidence" form card (681-803): source type select, source name, file upload with bulk status list, artifact textarea, submit. Empty state (805-812). Artifact list sidebar (816-852). Selected artifact card with line viewer and Delete (856-888). "Edit evidence" form (890-936) |
| 945-1000 | `LineViewer` | Monospace table of numbered lines, cited lines highlighted amber |
| 1002-1014 | `inferSourceType` | none |
| 1016-1208 | `AnalysisRuns` | "Run analysis on selected evidence" card (1125-1167) with Refresh status + Start analysis run buttons and the evidence selector, budget error panel (1169), fallback error (1179-1183), empty state "No analysis runs yet" (1185-1191), list of run cards (1193-1204) |
| 1210-1418 | `RunStatusCard` | Run card: header (1240-1267) with status badge, artifact count, pipeline version, budget badge, "Updating…"; error block (1269-1329) with failure-code badge and recovery boxes; 8-row stage list (1331-1357); expand/collapse bar (1389-1405); child sections (1406-1413) |
| 1420-1593 | `RunPostmortem` | Collapsible "Postmortem": status badges (1479-1498), Export clean / Export audit (1501-1517), notices (1532-1585), summary text (1586), open questions (1587-1589) |
| 1595-1770 | `RunEvaluationPanel` | Collapsible "Evaluation": explainer, Run/Re-run evaluation button, pass/fail badge, check list with ✓ ✗ (1696-1704), 3 stat cells (1707-1742), judge scores grid (1744-1764) |
| 1772-1863 | `RunDiagnosticsPanel` | Collapsible "Run diagnostics": model call rows and retrieval trace rows |
| 1865-1887 | `ROLE_LABELS`, `roleLabel`, `usageSummary` | none |
| 1889-1947 | `ModelCallRow` | Row with 3 to 4 badges, mono substep, hashes, collapsible JSON |
| 1949-1996 | `RetrievalTraceRow` | Row with role badge, cited count badge, uncited badge, one pill per chunk |
| 1998-2008 | `downloadMarkdown` | none |
| 2010-2125 | `RunHypotheses` (start; JSX continues after 2125) | Loading, error and empty states (2076-2099), then the hypothesis list |

Defined outside range but used here: `Section` (4216), `CollapsibleSection` (4145), `Spinner` (4238), `RunStatusBadge` (4077), `StageStatusIcon` (4087), `BulletGroup` (3649). The other auditor owns these.

## 2. Signs, by group

Format: sign | `page.tsx:line` | current | fix.

### Surfaces and color

- Six hue families used as decoration, nothing leads | whole range | slate 133, rose 38, amber 21, indigo 15, emerald 12, violet 6, white 7 | One neutral ramp. Accent once or twice per screen. Semantic colors only for pass/fail/warn.
- Indigo used as an accent on chrome, not meaning | `830-832` | active artifact row `bg-indigo-50/60 ring-1 ring-inset ring-indigo-200`, `text-indigo-900`, focus `ring-indigo-500/30` | Active = one surface step plus hairline, `text-primary`. Accent only for the selection marker.
- Indigo "provisional" notice box | `1533-1553` | `border-indigo-200 bg-indigo-50/70`, `text-indigo-600`, `text-indigo-900`, `text-indigo-800` | Neutral raised surface with hairline. Quiet icon.
- Indigo and violet badges for role names | `1480`, `1490`, `1900`, `1954` | `bg-indigo-50 text-indigo-700 ring-indigo-200`, `bg-violet-50 text-violet-700 ring-violet-200` | Plain mono or text role label. Violet has no meaning here and is a single use for "trace" versus "call".
- Many near-identical tints of slate for text | whole range | text-slate-400, 500, 600, 700, 800, 900 (and 300 at `1397`) | Three roles only: primary, secondary, muted.
- Tinted danger boxes repeated | `305`, `357`, `1180`, `1270`, `1285`, `1311`, `1526` | `border-rose-200 bg-rose-50` (plus `/40`, `/60`, `/70`, `bg-white/80`) | One `.notice-danger` class: hairline, neutral surface, small rose marker.
- Amber highlight for cited lines | `980`, `988` | `bg-amber-100/70 text-amber-800` row header, `bg-amber-50` cell. Tests assert these classes (see section 8). | Keep amber as the one highlight. Test must be updated if the class changes.
- Header bands tinted | `688`, `817`, `857`, `897`, `1240` | `border-b border-slate-200 bg-slate-50/60` | Plain surface step with hairline at 6 to 10% opacity.
- Dashed empty-state boxes with translucent white | `806`, `1186` | `border-dashed border-slate-300 bg-white/70` | Solid hairline, no translucency (it blends with the body washes).
- Slate borders at full strength | whole range | `border-slate-200`, `divide-slate-100`, `border-slate-300` | Hairline from the text color at 6 to 10%.
- `shadow-sm` on every card, button, input | via `.card`, `.card-padded`, `.button-*`, inputs | `shadow-sm` | Remove. Depth from surface steps and hairlines.
- Focus uses 4px colored ring | via `globals.css:48,60` and `830` (`ring-2 ring-inset ring-indigo-500/30`) | `ring-4 ring-indigo-500/15` | One 2px focus ring in the accent, same on every control.

No gradients, glows, blobs, neon borders, glass cards or gradient text exist in this range's own markup.

### Type

- Uppercase tracked labels: none in range (no `uppercase`). 
- Tracked small text | `818` | `text-xs font-semibold tracking-wide text-slate-500` on "Artifacts · N" | Sentence case is already used. Drop `tracking-wide` and use weight 500.
- `.label` class is `text-xs font-semibold tracking-wide` | used at `364`, `1709`, `1722`, `1728`, `1827`, `1847` (6 uses, 18 total in the file) | Weight 500, normal tracking, secondary color.
- Heading weight 600 everywhere | `335` h1 `text-3xl font-semibold tracking-tight`; 12 `font-semibold` | Tight tracking is allowed on the large h1 only. Set headings to weight 500.
- Too many type sizes | whole range | `text-3xl` 1, `text-sm` 35, `text-xs` 53, `text-[11px]` 2 (`1277`, `1940`), `text-[13px]` 1 (`963`) | Scale: 12, 13, 14, 16, 28. Fold 11px up to 12 (skill says nothing under 11 and prefers bigger for small text). 13px is on the scale.
- 53 uses of `text-xs` means most of the UI is 12px | whole range | `text-xs` | Move body-level notes (`1520`, `1629`, `1809`, `1571`) to 13px secondary.
- Weight mix | whole range | `font-medium` 16, `font-semibold` 12, `font-normal` 1 (`978`), `font-mono` 7 | Use 400 and 500 only. Retire 12 `font-semibold`.
- Italic for emphasis | `1759` | `text-xs italic leading-relaxed text-slate-600` on judge rationale | The text is a quote. Use curly quotes and secondary color, drop italic.
- Numbers not tabular | `1337` has `tabular-nums` (good). Missing on `819` count, `1718` `x/y verified`, `1731` score, `1754` score, `845` `N lines`, `1828`, `1848` counts, `1931`, `1960` | Add `tabular-nums` to all figures.
- Mixed number formats | `1731` `toFixed(2) / 5` next to `1754` `{score}/5` | One format: `4.25 / 5` and `4 / 5` with the same spacing, or `/5` everywhere.
- Mixed `Updating…` / `Loading evidence...` ellipsis | `787` uses `...`, `1260`, `1456`, `1647`, `1670`, `1817`, `2079` use `…`, `352`, `783`, `884`, `927`, `1143`, `1152` use `...` | Choose one. See section 5.

### Icons

- No emoji. Text glyphs used as icons | `1699` `✓` / `✗`, `1989` `✓` | Replace with 16px line icons (check, x), 1.5 stroke, in text role color.
- Hand-written inline SVGs with 4 different sizes and 5 stroke widths | `326` 14px stroke 2.2, `792` 14px stroke 2.4, `867` 10px stroke 2.4, `1534` 16px stroke 2, `1558` 16px stroke 2 | Use one icon set (lucide), one size (16), one stroke (1.5), color from text role.
- Icons get their own colors | `1535` `text-indigo-600`, `1559` `text-amber-600` | Take the text role color.
- Icon-to-label gap varies | `324` `gap-1.5`, `791` `gap-1.5`, `743` `gap-2` | One gap (8).
- Middle-dot `·` used as a separator inside text | `819`, `871`, `1244`, `1397`, `1828`, `1848`, `1967` | Fine as punctuation in meta. In the expand/collapse bar (`1397`) replace with a gap.

### Spacing

- Arbitrary values: `max-h-[28rem]` `962`, `text-[13px]` `963`, `text-[11px]` `1277` and `1940`, `grid-cols-[minmax(0,1fr)_minmax(0,2fr)]` `692`, `grid-cols-[minmax(240px,300px)_minmax(0,1fr)]` `815`. | Replace `max-h-[28rem]` (448px) with `max-h-[28rem]` is already on 4px grid, keep. The grid templates are layout, keep.
- Half-steps off the 4px grid, many | `mt-0.5` (2px), `gap-1.5` (6px), `py-1.5` (6px), `space-y-1.5` (6px), `py-2.5` (10px), `px-2.5` (10px), `space-y-0.5`, `gap-y-1`, `pt-1` (4px ok) | Move to 4, 8, 12, 16. Counts: `gap-1.5` 8, `py-1.5` 4, `space-y-1.5` 4, `py-2.5` 3, `mt-0.5` 9.
- Header and footer padding differs between sibling cards | `688` `px-5 py-3`, `817` `px-4 py-2.5`, `857` `px-5 py-3`, `1240` `px-5 py-3`, `1389` `px-5 py-2`, `1335` `px-5 py-2.5` | One header padding (px-5 py-3). Stage row 40px: `py-2` is 8px so use `py-2`.
- Stage rows use `py-2.5` while list rows in the artifact aside use `py-3` | `1335` vs `830` | One row height per list.
- Buttons forced to custom heights | `1303`, `1321` `h-7 px-2.5`, `1641` `h-8 px-3 text-xs` | Provide `button-sm` (32px) class. `h-7` is 28px and breaks the control size set (40/32).
- Page vertical rhythm | `320` `space-y-10`, `321` `space-y-4`, `680` `space-y-6`, `1124` `space-y-4`, `1531` `space-y-3` | Pick 24 inside sections, 40 between sections, 12 inside groups.
- Section margin `mx-5 mt-2` / `mx-5 mt-3` differ | `1526` `mt-2`, other error boxes `mt-3` (see repeat list) | One value.

### Copy

- Greeting headlines: none.
- Exclamation marks in UI text: none in this range.
- Trailing periods on short labels (should be none) | `809` "No evidence has been added to this incident yet." (duplicates heading `807` "No evidence yet") | Remove the duplicate sentence or reduce to "Add a log, note or trace above".
- Trailing periods on notes under 2 sentences | `1189` "Start a run to lock the selected evidence and track its status here." (single sentence, in empty-state paragraph) | OK as paragraph, but cut: "Start a run to lock evidence and track progress".
- Trailing period on microcopy | `1313-1315`, `1295-1297`, `1521-1522`, `1664` "Evaluation failed.", `1447` "Export failed.", `2045` "Hypothesis review could not be saved." , `2071` "Reviewer note could not be saved." | Fine in paragraphs. For error strings under 6 words (`1447`, `1664`) drop the period.
- Hype or filler words: none of the listed words. The word "automated" at `1548` is plain.
- Wordy section descriptions | `372` "Attach logs, notes, and traces. Each line gets a permanent address you can cite from." | Keep if wanted. Shorten: "Logs, notes and traces. Every line can be cited".
- Wordy section description | `395` "Select which evidence artifacts to include and start an async run. Included evidence locks so citations stay anchored." | "Choose evidence for a run. Included evidence locks."
- Wordy placeholder | `773` "Paste incident notes, logs, stack traces, or deployment notes." | "Paste text".
- Wordy helper | `730-731` "Pick several at once to add them all — one file drops into the box to edit first. .log, .txt, .md, .json, .csv" | "One file opens in the editor. Several are added at once. Accepts .log .txt .md .json .csv" (no em-dash).
- Back link wording | `330` "Back to all incidents" | Keep (tests select on it). Do not change.
- Mixed "..." and "…" | see Type section | One character: "…".
- Placeholder file name used as real value | `713` `api-errors.log` | Fine, plausible.
- Dated and locale-dependent timestamps | `340`, `1265`, `1657` `toLocaleString()` | Use one format with `tabular-nums`, for example `2026-12-19 14:32`.
- Badge text lowercase tags | `1496` "insufficient evidence", `1688` "passing", `1691` "failing", `1624` "floor + reference-free", `1804` "restricted" | Sentence case is the rule: "Insufficient evidence". But tests select on "passing" and "failing" (see section 8). Keep those two.
- Failure-badge label | `1274` `failureCodeLabel(...)`, `1344` "retried" | Fine.
- "Draft: Root cause not finalized" appears twice (`1481`, `1545`) | duplicate message as a badge and as a heading | Keep the heading (test), turn the badge into a plain status dot with text, or drop it.
- Callout repetition | `1486`/`1491` "Disputed — not authoritative", "Superseded — not authoritative" | Replace em-dash with colon or comma: "Disputed, not authoritative". No test selects these in range (grep `Disputed — returned to unresolved review` is a different string).

### Components

- Pills for counts, status, model names, hashes, chunk numbers | 20 `badge` uses | `badge bg-X-50 text-X-700 ring-X-200` | One quiet badge style: no ring, no tint, text plus 6px dot where color means state. Counts and meta become plain mono text.
- Pill list: `866` Locked, `1253` budget, `1273` failure code, `1343` retried, `1480` Draft, `1485` Disputed, `1490` Superseded, `1495` insufficient evidence, `1621` floor + reference-free, `1687` passing, `1691` failing, `1801` restricted, `1900` role, `1906` usage, `1909` no model call, `1954` role, `1959` cited, `1964` uncited, `1977` per-chunk pill.
- A pill per chunk | `1973-1991` | `badge ... emerald/slate` with `✓` text | Mono text `#3 L12-18` with a small dot for cited. No fill.
- Every badge fully round | `.badge` `rounded-full` | Use `rounded-md` (6px or 8px by control scale) so not everything is a pill.
- Equal cards side by side | `1707-1742` three stat cells in a 3-column grid each `label` plus a figure | Fine for three figures. `Model calls` is plain count and `Judge` is a score. Vary weights: make citation validity the lead figure.
- Stat figure uses color for meaning on one cell only | `1711-1716` emerald when all verified else slate | Keep as semantic. Tone down to ramp green.
- Radius layers not nested | `681`/`816`/`856` `.card` `rounded-xl` (12px) containing `rounded-lg` (8px) boxes with `p-4` padding at `1533`, `1556`, `1681` | Inner = outer minus padding, never below 4. Card 12 with 16 padding then inner 4 to 8: use `rounded-md` (6) or `rounded` (4).
- Radius set | `rounded` 5, `rounded-md` 2, `rounded-lg` 9, `rounded-xl` 2, `rounded-full` 2 | Reduce to 3 values: 6 (controls, badges), 8 (inner panels), 12 (cards).
- Active list item state | `830-834` | `ring-1 ring-inset ring-indigo-200` plus `bg-indigo-50/60` | Surface step plus hairline highlight.
- No visible hover on some clickable text | `1393`, `1401` | `transition hover:text-slate-800` | Fine. Make it `transition-colors`.
- Native `<select>` styled with its own classes while others use the global rule | `461` `rounded-lg border border-slate-300 px-2 py-1 text-xs` | Global rule sets `w-full`, which forces inline selects wide. Use a shared `select-sm` class and a distinct control height.
- Skeleton pulse bars | `478-486` | `animate-pulse` x6 | Static `bg-slate-100` bars, or none. Loading state is under 200ms in most cases.
- Stage row numbering | `1337` `w-4 text-right text-xs tabular-nums` | Good. Keep.
- Table zebra/hover for line viewer | `974`, `981`, `988` | `group-hover:bg-slate-50/40`, `group-hover:text-slate-500` | Quiet hover. Keep. Add a keyboard focus state for a row (none exists).

### Landing pages and heroes

Not applicable. This is an app screen. The page has no hero and no marketing. No "Trusted by" claims.

### Visuals

- No decorative filler. No generated images.
- The page has no memorable moment. The one object that could carry the product is the evidence line viewer with cited lines (`945-1000`) and the stage list (`1331-1357`). Recommendation: make the line viewer the "bright" moment (mono set carefully, amber citation band with the citation id in the gutter) and keep everything else neutral.

### Motion

- `animate-pulse` on non-live skeleton | `478`, `479`, `481`, `482`, `485`, `486` (6 uses) | Remove, or `transition-opacity` fade-in once.
- Bare `transition` (animates all transitionable properties) | `830`, `1393`, `1401`; also via `globals.css:42,60,64,68` | `transition-colors` with one duration and easing.
- `hover:scale`: none in range. `transition-all`: none in range.
- Shared `Spinner` is used 11 times in range (`469`, `744`, `787`, `1260`, `1456`, `1647`, `1670`, `1817`, `2079`, and others) | It is live feedback, so it stays. Keep one size. Confirm its class at `page.tsx:4238` (other auditor).
- Smooth scroll to evidence | `958`, `1109` `scrollIntoView({behavior:"smooth"})` | Keep. It explains where focus went. Respect `prefers-reduced-motion`.

### Right to left

Not applicable (English only, no `dir`). Note `ml-`/`mr-` classes are not used in this range; the file uses `px`/`gap`/`text-left`, `text-right` at `830` and `978`.

### Template look

- Slate and indigo Tailwind defaults with Inter or system sans. This is the fallback look unslop warns about: neutral grey plus an indigo accent chosen by nobody (`--accent: #4f46e5`).
- The incident page could be any CRUD app. The product world is production incidents: terminals, on-call, night shift. A direction is needed. The line viewer, stage list and citation highlight are the signature candidates: a live status dot for run stage, mono line numbers with the exact `file:line` address.

## 3. Arbitrary Tailwind values in range (complete)

| Line | Value |
|---|---|
| 692 | `md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]` |
| 815 | `lg:grid-cols-[minmax(240px,300px)_minmax(0,1fr)]` |
| 962 | `max-h-[28rem]` |
| 963 | `text-[13px]` |
| 1277 | `text-[11px]` |
| 1940 | `text-[11px]` |

No `mt-[13px]`-style spacing hacks. The half-steps listed under Spacing are the real spacing debt.

## 4. Counts

Color families (utility count, prefix `bg|text|border|ring|divide|decoration`):
slate 133, rose 38, amber 21, indigo 15, emerald 12, violet 6, white 7 (white includes `bg-white`, `bg-white/70`, `bg-white/80`).

Font weights: `font-medium` 16, `font-semibold` 12, `font-normal` 1, `font-mono` 7 (family, not weight). No 700 to 900.

Radius: `rounded-lg` 9, `rounded` 5, `rounded-xl` 2, `rounded-md` 2, `rounded-full` 2. Plus `.card` (12px) and `.badge` (full) from CSS.

Text sizes: `text-xs` 53, `text-sm` 35, `text-3xl` 1, `text-[11px]` 2, `text-[13px]` 1.

Transitions and animation:
- `animate-pulse`: 478, 479, 481, 482, 485, 486
- `transition` (bare): 830, 1393, 1401
- Spinner component: 469, 744, 787, 1260, 1456, 1647, 1670, 1817, 2079
- `scrollIntoView smooth`: 958, 1109
- `animate-spin`, `animate-ping`, `transition-all`, `hover:scale`: none in range

Pills and badges: 20 lines contain `badge` (list under Components). By hue: amber 4, slate 4, rose 2, indigo 2, emerald 2, violet 2, plus per-chunk dynamic (emerald or slate) and failure badge (rose-100).

## 5. Copy-rule violations (user-visible strings)

| Line | String | Rule | Fix |
|---|---|---|---|
| 352 | `Deleting...` | three dots | `Deleting…` |
| 783 | `Adding...` | three dots | `Adding…` |
| 787 | `Loading evidence...` | three dots | `Loading evidence…` |
| 884 | `Deleting...` | three dots | `Deleting…` |
| 927 | `Replacing...` | three dots | `Replacing…` |
| 1143 | `Refreshing...` | three dots | `Refreshing…` |
| 1152 | `Starting...` | three dots | `Starting…` |
| 409-410 | `...postmortem — summary, timeline, impact, ... open questions — with clean and audit` | em-dash x2 | use colon and comma |
| 730 | `Pick several at once to add them all — one file drops...` | em-dash | period or comma |
| 1252 | Tip text `...the causal-analysis step may do — at most...` | em-dash | comma |
| 1486 | `Disputed — not authoritative` | em-dash | `Disputed, not authoritative` |
| 1491 | `Superseded — not authoritative` | em-dash | same |
| 1569 | `Insufficient evidence — no confident root cause asserted` | em-dash. Tests select this exact text (see section 8) | keep, or change test in same commit |
| 1630 | `...trust floor — exact citations, ...` | em-dash | colon |
| 1702 | `— {check.detail}` | em-dash prefix | `{check.detail}` in secondary color after a gap |
| 1747 | `Reference-free judge — scored against...` | em-dash | colon |
| 1802 | title `...provenance — versions...` | em-dash | colon |
| 1811 | `References and hashes only — no prompts...` | em-dash | period |
| 1965 | title `...cited by nothing — a model omission...` | em-dash | period |
| 1624 | `floor + reference-free` | lowercase label | `Floor and reference-free` |
| 1496 | `insufficient evidence` | lowercase label | `Insufficient evidence` |
| 1804 | `restricted` | lowercase label | `Restricted` |
| 1912 | `no model call` | lowercase label | `No model call` |
| 1738 | `not scored` | lowercase label (test expects `not scored (no model)`, see section 8) | check |
| 1699, 1989 | `✓`, `✗` | glyph icons | line icons |
| 1760 | `“…”` curly quotes plus italic | italic | drop italic |
| 1244 | `· ` joins `N artifacts` and version | fine | fine |
| 1397 | `·` between buttons | decoration | gap |
| 809 | `No evidence has been added to this incident yet.` | repeats heading `807` | remove |
| 1664 | `Evaluation failed.` | trailing period, short | none |
| 1447 | `Export failed.` | trailing period, short | none |
| 1464, 1621-ish | `Postmortem could not be loaded.` (1464) | trailing period, label-length | none |
| 1821 | `Diagnostics could not be loaded.` | trailing period | none |
| 2087 | `Hypotheses could not be loaded.` | trailing period | none |

Exclamation marks: none in range. Hype words: none. Uppercase tracked labels: none (the `label` class and `818` use `tracking-wide` but sentence case). Emoji: none.

## 6. Repeated class strings (3 or more uses)

Exact `className` strings (counted in lines 1 to 2125):

| Count | className | Candidate shared class |
|---|---|---|
| 14 | `text-xs text-slate-500` | `.meta` (12px, secondary) |
| 5 | `text-sm font-semibold text-slate-900` | `.title-sm` |
| 5 | `text-sm font-medium text-slate-700` | `.field-label` (lines 695, 709, 719, 767, 905) |
| 5 | `card overflow-hidden` | `.panel` |
| 4 | `flex flex-wrap items-center gap-2` | `.row-wrap` |
| 4 | `badge bg-amber-50 text-amber-700 ring-amber-200` | `.badge-warn` |
| 3 | `text-xs text-rose-600` | `.text-error-sm` |
| 3 | `flex items-center gap-3` | `.row` |
| 3 | `flex items-center gap-2` | `.row-sm` |
| 3 | `border-t border-slate-200 px-5 py-3 text-xs text-slate-500` | `.status-strip` (lines 2078 and 2095 and 1455 region: loading / empty strips) |
| 3 | `badge bg-slate-100 text-slate-600 ring-slate-200` | `.badge-neutral` |

Partial-string repeats (substring match, line counts):
- `border-t border-slate-200 px-5 py-3 text-xs` appears in 5 lines (1455, 1463, 2078, 2086, 2095) with color variants rose or slate: `.status-strip`, `.status-strip-error`.
- `border-b border-slate-200 bg-slate-50/60` in 5 lines (688, 817, 857, 897, 1240): `.panel-header`.
- `rounded-lg border border-rose-200 bg-rose-50` in 3 lines (357, 1180, 1526 with `px-3 py-2`): `.notice-danger`.
- `rounded-lg border border-slate-200 bg-white` in 3 lines (1681, 1898, 1952): `.inset-panel`.
- `block space-y-1.5` (field wrapper) in 4 lines (694, 708, 718, 904) with `text-sm font-medium text-slate-700` label: `.field`, `.field-label`.
- `text-xs leading-relaxed` in 4 lines: `.note`.
- `badge bg-emerald-50 text-emerald-700 ring-emerald-200`: 2 exact plus dynamic (1687, 1906, 1979).
- Back-arrow SVG, error-circle SVG and warning SVG are hand-inlined: replace with an `<Icon>` component.

## 7. Other findings worth acting on

- Local helper repetition: loading, error and empty "strip" in `RunPostmortem` (1453-1467), `RunHypotheses` (2076-2099), and per-section components in part 2 share one pattern. Build one `<StatusStrip kind="loading|error|empty">`.
- `RunStatusCard` has two near-identical recovery boxes (`1284-1309`, `1310-1327`). One component.
- `DetailSkeleton` (475-490) does not match the real layout (it shows a title and 2 badges, not sections).
- Page spacing `space-y-10` (320) with `Section` titles defined elsewhere; header h1 is the only `text-3xl`.
- Line viewer: `th` row header has `w-14` (56px) and `px-3`; numbers right-aligned in one column (good). Add `tabular-nums` and `select-none` is already set.
- `text-left` at `830` and `text-right` at `978`, `1337` are not mirrored (no RTL requirement).
- `window.confirm` at `275` for delete: native dialog is not styled. Out of scope for style, but a design decision.
- Native `<details>` at `1936` for structured outcome: test selects "Structured outcome". Keep the summary text.

## 8. Strings Playwright selects on (must not change)

Grep of `frontend/e2e/*.spec.ts`. Only items that appear in lines 1 to 2125 of `page.tsx` are listed.

### Roles, names and labels

| Selector | Source | Line in page.tsx |
|---|---|---|
| `getByLabel("Incident status")` (aria-label, also `selectOption("resolved")`, `toHaveValue`) | `aria-label="Incident status"` on select | 457 |
| `getByRole("link", { name: "Back to all incidents" })` | link text | 330 (also 309 in the error state) |
| `getByRole("heading", { name: title })` and `Evidence persistence test incident` | h1 | 335 |
| `getByRole("heading", { name: "Evidence", exact: true })` | `Section` title prop | 371 |
| `getByRole("heading", { name: "Analysis runs", exact: true })` | `Section` title prop | 394 |
| `getByRole("heading", { name: "Postmortem" })` | `Section` title (407) and `CollapsibleSection title="Postmortem"` (1476) | 407, 1476 |
| `getByRole("heading", { name: "No analysis runs yet" })` | h3 | 1187 |
| `getByRole("heading", { name: "Draft: Root cause not finalized" })` | h4 | 1544 |
| `getByRole("button", { name: "Delete incident" })` | button text | 352 |
| `getByRole("button", { name: "Delete" })` and `{ name: "Delete", exact: true }` (also `toBeDisabled`) | button text | 884 |
| `getByRole("button", { name: "Add evidence" })` | submit button | 783 (note the h3 at 689 is a heading, so the role query does not clash) |
| `getByRole("button", { name: "Replace evidence" })` | submit button | 927 |
| `getByRole("button", { name: "Start analysis run" })` | button text | 1152 |
| `getByRole("button", { name: "Export clean" })` and `"Export audit"` | button text | 1507, 1515 |
| `getByRole("button", { name: "Review evidence selection" })` | button text | 1305, 1323 |
| `getByRole("button", { name: /api-errors\.log/ })`, `/second\.md/`, `/ok-1\.log/`, `/ok-2\.txt/`, `/sparse-notes\.md/`, `/mixed-offsets\.log/` | artifact list buttons; accessible name = source name + badge + `N lines` | 827-847 |
| `getByLabel("Source type")` (select, `selectOption`, `toHaveValue`) | label span text | 695 |
| `getByLabel("Source name")` | label span text | 709 |
| `getByLabel("Upload files")` | label span text | 719 |
| `getByLabel("Artifact text")` | label span text | 767 |
| `getByLabel("Replacement text")` | label span text | 905 |
| `getByPlaceholder` for artifact text: not used in range (tests use label). | | |
| `getByRole("rowheader", { name: "1" / "2" })` | `th scope="row"` | 976-985 |
| `getByRole("cell", { name: "14:28 deploy started" })`, `"14:32 api 500s spike"`, `citedSnippet` | `td` | 986-992 |
| `getByRole("list", { name: "Evidence artifacts for analysis run" })` | in `AnalysisEvidenceSelector` (other file) | not in range |

Role semantics to preserve: `<table>`, `<th scope="row">`, `<td>` in `LineViewer` (963-997). Do not change to divs.

### Class-coupled assertions (tests check CSS classes)

`incidents.spec.ts:81`: `getByRole("rowheader", { name: "2" })` `toHaveClass(/bg-amber-100/)`. Source `page.tsx:980` `bg-amber-100/70`.
`incidents.spec.ts:82`: `getByRole("cell", { name: citedSnippet })` `toHaveClass(/bg-amber-50/)`. Source `page.tsx:988` `bg-amber-50`.
If the highlight color or class changes, update these two lines in the same commit, or keep the class names on those two elements.

### Visible text

| Text | Line |
|---|---|
| `Locked · in analysis` (exact, with middle dot) | 871 |
| `Unsaved changes` | 900 |
| `Added 2 of 4 files (2 failed).` (exact, with period) | 748 |
| `empty.txt: File is empty`, `bad.log: Unsupported log encoding` (span `font-medium` name, then `: reason`) | 755 |
| `2 artifacts` | 1244 (`N artifact{s}` then ` ·`) |
| `succeeded` (exact), `failed` (exact) | `RunStatusBadge` (4077), outside range |
| `at builder:generate` | 1277-1279 (`at {run.failed_substep}`) |
| `Reasoning budget exhausted` | failure label (`failureCodeLabel`, outside range), rendered at 1274 |
| `Allowed retrieval budget: 200 chunks per role` | 1290-1292 (regex over split text nodes: `Allowed retrieval budget:{" "}{N}{" "}chunks per role.`) |
| `This is an automated provisional postmortem` (regex) | 1548 |
| `Insufficient evidence — no confident root cause asserted` | 1569 (em-dash is in the test) |
| `What's missing`, `Suggested next evidence` | 1579, 1582 (label props to `BulletGroup`) |
| `Model calls ·` (regex), `Retrieval traces ·` (regex) | 1828, 1848 |
| `Structured outcome` | 1938 |
| `Builder`, `Falsifier` (first match) | `ROLE_LABELS` 1867-1868 |
| `passing` (first match) | 1688 |
| `citation_integrity` | `check.name` at 1701 |
| `\d+/\d+ verified` (regex) | 1718 |
| `/cited/` (regex) | 1960 and others |
| `not scored (no model)` | test expects this. Range has `not scored` at 1738. The string `(no model)` is not in the range. Check whether it lives in part 2 or the test is stale. Do not shorten the text until confirmed |
| `getByText("Summary")` / `getByLabel("Summary")` | create-incident form, not this page |
| `sev2` | `SeverityBadge`, outside range |
| `Added all N files.` | 749: not selected by tests in grep, safe |

### Strings from other files that the tests also hit but that this range only wraps

`N of M artifacts selected`, `Informational size only`, `Retrieval budget exceeded`, `Locked (prior run)`, `Accept`, `Reject`, `Finalize root cause conclusion`, `Flag discrepancy`, `Disputed — returned to unresolved review`, `finalized by human`, `Superseding chain ·`, `Remediation review ·`, `RCA hypotheses ·`, `Review findings · unsupported · 1`, `Timeline candidates`: owned by `AnalysisEvidenceSelector.tsx` or part 2. Not in this range.

### data-testid

None in lines 1 to 2125. `grep data-testid` on the page file returns no hits in range, and the specs use no `getByTestId`.

## 9. Suggested order of fixes for this range

1. Add shared classes first (`.meta`, `.field`, `.field-label`, `.panel`, `.panel-header`, `.status-strip`, `.notice-danger`, `.badge-quiet`, `button-sm`) in `globals.css`. Then replace the repeated strings in section 6.
2. Replace 20 `badge` uses with a quiet badge (no ring, no tint, dot for state). Keep text for the tested strings: `passing`, `failing` if present in tests, `Locked · in analysis`.
3. Replace inline SVGs (326, 792, 867, 1534, 1558) and glyphs (1699, 1989) with one icon set at 16px, 1.5 stroke.
4. Remove `animate-pulse` (478-486), bare `transition` (830, 1393, 1401), `shadow-sm` on cards and buttons, body radial washes.
5. Normalize ellipses to `…`, remove em-dashes from UI copy that no test selects, and sentence-case the 4 lowercase badge labels. Leave tested strings alone until the tests change in the same commit.
6. Make the line viewer (945-1000) the single rich moment, and update `incidents.spec.ts:81-82` if the amber classes change.
