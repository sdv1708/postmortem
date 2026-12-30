# Unslop audit 02: incidents list and shared incident components

Read-only audit. No source file was edited. Paths are relative to D:\postmortem\frontend\src\app unless stated.
Files: `incidents/page.tsx` (P), `incidents/_components/badges.tsx` (B), `incidents/_components/InfoTip.tsx` (T), `incidents/_components/AnalysisEvidenceSelector.tsx` (S), `globals.css` (G).
Color counts are counts of Tailwind color utility tokens per file (approximate, from grep).

## 1. Signs by group (sign | file:line | current | fix)

### Surfaces and color
- Radial color wash on every page | G:28-30 | two `radial-gradient` of indigo 0.06 and sky 0.05, `background-attachment: fixed` | remove; flat neutral bg
- Cool slate/indigo page tint, one-hue app | G:7-16 | `--bg #f7f8fa`, `--accent #4f46e5` (indigo), `--ring` indigo | graphite or world-tinted neutral ramp; accent from the product world, not Tailwind indigo
- Indigo tinted demo panel | P:100 | `border-indigo-200 bg-indigo-50/40` | plain raised surface and hairline
- Indigo borders on inner demo cards | P:134 | `border-indigo-200 bg-white` | hairline neutral
- Indigo link-colored toggle | P:115 | `text-indigo-700 hover:text-indigo-900` | text-secondary role; hover to primary
- Indigo hover on incident title | P:193 | `hover:text-indigo-700` | hover to primary text color, or underline
- Rose-tinted error cards (3x) | P:168, P:179, S:186 | `border-rose-200 bg-rose-50/40` (S: `bg-rose-50/80`) | neutral card with a small red dot or red text only on the title
- Rose text trio in error cards | P:169-171,180-181, S:191,201,207,251 | rose-600/700/800/900 | one error text color, one muted role
- Shadow on every card/button | G:60,64,68,72,76; P:189 `shadow-sm`, `hover:shadow-md`; T:61 `shadow-lg` | `shadow-sm` | none on dark or quiet surface; hairline only
- Ring-4 focus halos | G:48 `ring-4 ring-indigo-500/15`; G:60 `focus:ring-4 focus:ring-slate-900/15`; G:64,68; P:193 | 4px soft ring | 2px ring with offset in accent, `focus-visible`
- Colored inset rings on every badge | G:80 `ring-1 ring-inset`; B:27-31,39-43,47,64-68; S:132,194,197,227 | tinted bg + tinted ring + tinted text (3 tints per badge) | text color plus a status dot; no bg tint, no ring
- Six near-identical tints for one hue per badge | B:27-31 | e.g. `bg-indigo-50 text-indigo-700 ring-indigo-200` | one neutral chip; color only in the dot
- Blue/indigo checkbox accent | S:123 | `text-indigo-600 focus:ring-indigo-500/30` | `accent-color` from the new accent
- Tooltip with colored ring | T:61 | `bg-slate-900 ... ring-1 ring-slate-900/10 shadow-lg` | inverted surface step, hairline, no shadow

### Type
- Uppercase-style label class (not uppercase now, but `font-semibold tracking-wide` small) | G:89-91 `.label`; P:84 `Workspace`, P:103 `Demo` | `text-xs font-semibold tracking-wide text-slate-600` | `text-xs font-medium`, no tracking, muted role; consider dropping eyebrow `Workspace` and `Demo`
- Tooltip forces `normal-case tracking-normal` (guards against inherited uppercase) | T:61 | fine, keep or drop once `.label` is fixed
- Heading weight 600 everywhere | P:85,104,137,169,180,263; S:191,207; G:90 | `font-semibold` | 500 for headings; hierarchy from size/color
- Tight tracking on h1 | P:85 | `text-3xl font-semibold tracking-tight` | `tracking-tight` ok only on large display; drop weight to 500
- 9px type | T:74 | `text-[9px] font-bold` | 11px minimum; replace `?` glyph with a line icon
- `font-bold` | T:74 | 700 | 500
- Numbers lack consistent tabular figures on list page | P:147 `{scenario.evidence_count} evidence files`, P:207 date | no `tabular-nums` | add `tabular-nums`; S already uses it at S:139,194,222
- Mixed number format | P:276-281 `3m ago`, `3h ago`, `3d ago`, `toLocaleDateString()` | locale-dependent date for >7d | one format, absolute short date e.g. `12 Mar`
- No italics found.

### Icons
- No emoji found in the four files.
- Inline hand-written SVGs, three sizes and three strokes | P:91 (14px, stroke 2.4), P:117-119 (14px, 2.2), P:256 (18px, 2) | mixed stroke | one set (lucide), 16px, stroke 1.5
- `?` glyph as help icon | T:72-77 | text char in a bordered circle | line icon `circle-help` at 16px, text secondary
- Icon in empty state sits in a filled circle | P:255 | `rounded-full bg-slate-100` | bare icon, or drop

### Spacing
- Half-step values off the 4px grid | P:83 `space-y-1` ok; P:241 `mt-1.5` (6px); P:239,240,242 `mt-3`,`mt-4` ok; S:76 `space-y-0.5` (2px); S:116 `px-3.5 py-2.5` (14/10); S:206 `space-y-1.5` (6px); S:210 `py-2` ok; T:61 `mb-1.5 px-2.5 py-1.5` (6/10/6); G:80 `px-2.5 py-0.5` (10/2); G:60 `gap-1.5` (6); G:52 `py-1.5` (6) | 6px and 10px steps | 4/8/12/16
- `html { font-size: 103% }` breaks the 4px grid (16.48px rem) | G:21-23 | all rem spacing scales by 1.03 | remove; set sizes explicitly
- Unequal padding between sibling cards | P:100 `card-padded` p-5, P:134 `p-4`, P:189 `p-5`, P:254 `p-10` | 20/16/20/40 | one card padding (20) and one inner padding (16)
- Odd control heights | G:60-68 `h-10` (40); S:93,101,260,270 `h-8` (32); S:236 `h-7` (28) | 40/32/28 | two sizes only (36 and 28 or 32)
- Odd arbitrary widths | T:61 `max-w-[16rem]`; T:74 `h-3.5 w-3.5` (14) | 256, 14 | 256 ok; 16
- `px-3` mismatches `px-2.5` on same row type | S:93 vs S:236 | 12 vs 10 | one value
- Page rhythm | P:81 `space-y-8` between header, demo, list; P:186 `gap-4` list grid, P:130 `gap-3`, P:236 `gap-3` skeleton | 16 vs 12 | one grid gap

### Copy (see section 3 for the full list)

### Components
- Pill badges everywhere | G:80 `.badge rounded-full`; B:34,47,55,70; S:132,194,197,227 | full pill with ring | 4px radius chip, or plain text with dot
- Glow-like dot + pill for severity | B:47-49,55-58; G:83-85 | dot `h-1.5 w-1.5` inside tinted pill | dot + mono text, no pill
- Status badge is a colored pill | B:70 | tinted pill with raw enum text | text with a status dot
- Pills for counts and meta | S:194 (`205 / 200 chunks`), S:197 (`font-mono` budget name), S:227 | tinted pill | muted mono text
- "Locked (prior run)" amber pill | S:132-134 | amber tinted badge | muted text with lock icon
- Every control is `rounded-lg` full-border with shadow | G:60,64,68 | `rounded-lg` (8) | keep 8, remove shadow
- Nested radius not computed | P:100 outer `rounded-xl` (12) with p-5 contains P:134 `rounded-xl` (12) | inner should be max(12-20,4)=4... or lower padding | inner 8 when outer 12 and gap 4; or make demo cards flat rows
- Equal cards side by side | P:186 `grid sm:grid-cols-2`; P:130 `grid sm:grid-cols-2` | 2 equal cards | consider a dense list (one row per incident: title, severity, status, time) instead of cards
- Two grids of identical cards stacked (scenarios then incidents) | P:130, P:186 | same card look | scenarios become a quiet collapsible list; incidents the main element

### Landing/hero
- Not applicable (app screen). The demo panel P:99-163 is promoted above the real list at the same visual weight; consider moving below the list or collapsing by default (P:18 `demoOpen` default `true`).

### Visuals
- None. Empty state P:252-269 uses a generic document icon in a circle with dashed border (P:254 `border-dashed bg-white/70`) | generic | remove dashed box; one line of text with the primary action

### Motion
- `animate-pulse` skeleton, not a live element | P:239,240,241,243,244 | 5x `animate-pulse` | static neutral blocks, or one slow opacity fade
- `transition` (all properties) | G:42 inputs, G:60,64,68 buttons; P:189 `transition hover:...shadow-md`; S:116 `transition`; T:74 `transition` | Tailwind `transition` = color, bg, border, text-decoration, fill, stroke, opacity, box-shadow, transform, filter | `transition-colors`
- `transition-all duration-150` with translate | T:61 | animates all incl. translate-y | `transition-[opacity,transform] duration-150`
- `transition-transform` chevron | P:118 | rotate 90 on toggle | fine, explains state; keep
- Card hover shadow | P:189 `hover:shadow-md` | shadow growth | surface step only
- No hover:scale found. No bounce found.

## 2. Inventories

### Arbitrary Tailwind values (exact)
- T:61 `max-w-[16rem]`
- T:74 `text-[9px]`
- G:56 `min-h-[6rem]` (via @apply)
- No other `[...]` values in the four files. `tailwind.config.ts` has no theme extension (`extend: {}`).
- Fractional steps (off the 4px grid, not arbitrary): `gap-1.5`, `mt-1.5`, `mb-1.5`, `px-2.5`, `px-3.5`, `py-0.5`, `py-1.5`, `py-2.5`, `space-y-0.5`, `space-y-1.5`, `h-3.5 w-3.5`, `h-1.5 w-1.5`.

### Color families and counts (tokens per file)
| family | P | B | T | S | total |
|---|---|---|---|---|---|
| slate | 23 | 20 | 7 | 12 | 62 |
| rose | 9 | 10 | 0 | 17 | 36 |
| indigo | 6 | 3 | 0 | 2 | 11 |
| amber | 0 | 7 | 0 | 4 | 11 |
| sky | 0 | 7 | 0 | 0 | 7 |
| emerald | 0 | 6 | 0 | 1 | 7 |
| orange | 0 | 4 | 0 | 0 | 4 |
| white | `bg-white` P:134,189; `bg-white/70` P:254 | `bg-white` S:197,210 | | | |
Globals add: indigo (G:14-16,48), slate (G:42,52,60-72,90,102,109), rose (G:68), sky (G:30).
Note: 7 hue families on one list screen. Only status needs hue.

### Font weights
- `font-medium` (500): P:115; B none; S:77,127,150,197-wait,219,241; G:60,64,68
- `font-semibold` (600): P:85,104,137,169,180,193,263; S:191,207; G:90 `.label`
- `font-bold` (700): T:74
- `font-normal`: T:61
- Default 400 elsewhere.
- Fix target: 400/500 only; remove 600 and 700.

### Radii
- `rounded-full`: P:243,255; B (via `.badge`); G:84,104; T:74
- `rounded-xl` (12): P:134,189,254; G:72,76
- `rounded-lg` (8): T:61; S:110,186,210; G:42,60,64,68
- `rounded-md` (6): G:52 (file input button)
- `rounded` (4): P:239-241,244; S:123
- Mix of 4/6/8/12/full. Target: 8 controls, 12 cards, 4 chips.

### Transitions and animations
- `animate-pulse`: P:239,240,241,243,244
- `transition` (bare): G:42,60,64,68; P:189; S:116; T:74
- `transition-all duration-150`: T:61
- `transition-transform`: P:118
- `group-hover/tip:translate-y-0 group-hover/tip:opacity-100 group-focus-within/tip:...`: T:61 (tooltip fade and rise, 4px; keep concept)
- `-translate-x-1/2 translate-y-1`: T:61

### Pill/badge usage
- `.badge` defined G:80-85 (`rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset`), `.badge-dot` G:83.
- B:34 `SourceTypeBadge` (5 color variants B:27-31)
- B:47 unspecified severity badge; B:55 severity badge (5 colors B:39-43)
- B:70 `StatusBadge` (5 colors B:64-68)
- P:138 SeverityBadge in demo card; P:197 SeverityBadge per incident; P:206 StatusBadge per incident
- S:130 SourceTypeBadge per artifact; S:132 `Locked (prior run)` amber pill; S:194 chunks pill; S:197 budget name pill; S:227 `exceeds N-chunk limit` pill
- Total pill instances rendered per incident card: 2. Per artifact row: up to 2.

## 3. Copy breaks (exact strings)
Trailing periods on non-paragraph strings, or single sentences that are UI labels:
- P:87-88 `All recorded incidents across this workspace. Open one to attach evidence.` (subhead; period; two sentences) rewrite to one phrase, no period, e.g. `Recorded incidents`
- P:106-109 `Load a realistic, file-based scenario with evidence and run the full analysis — multiple ranked hypotheses, exact citations, and an honest postmortem — without using real production logs.` em-dashes x2, period, vague adjectives (`realistic`, `honest`)
- P:171 `Failed to load incidents. Is the backend running, and is your API token configured?` rewrite
- P:265 `Create your first incident from the button above to start collecting evidence.` period, `Create your first` filler
- P:59 `Failed to seed the scenario` (no period; ok)
- P:74 `Failed to delete incident` ok
- S:62-63 `Add at least one piece of evidence before starting a run.`
- S:85 `Informational size only — retrieval chunk budgets are validated on the server.` em-dash, period (test depends on prefix `Informational size only`)
- S:151 `Select at least one artifact to start an analysis run.` period (exact text test)
- S:201 `{detail.message}` server text, out of scope
- S:252-253 `Deselect oversized or lower-priority artifacts above and retry without reloading or recreating the incident.`
- T:5 advisoryRank: `... — not a probability, and not ...` em-dash
- T:6-7 generatedOrder: period, `changed its mind` anthropomorphic
- T:8-9 whyThisRank: `The ranking guides your attention; it never replaces your judgment.`
- T:10-11 supported: period
- T:12-13 partial: period
- T:14-15 unsupported: period, contraction
- T:16-17 assumption: `Stated without ... — treat it ...` em-dash
- T:18-19 reviewProposed: `Waiting for your call.` period, colloquial
- T:20 `You marked this hypothesis as accepted.` / T:21 `... rejected.` (periods)
- T:22-23 proposedAlternative: em-dash
- T:24-25 leadingChallenged, T:26-27 challengeCritical, T:28-29 challengeMaterial, T:30-31 challengeMinor
- T:32-33 falsification: em-dash
- T:34-35 counterclaims, T:36-37 evidenceGaps, T:38-39 falsificationTests, T:40-41 remediation, T:42 unknowns, T:43 validationSteps
- Tooltip text is multi-sentence help text; periods acceptable on paragraphs. Em-dashes in T:5,16,22,32 must go.
- Hype or vague: P:106 `realistic`, `honest postmortem`; P:104 `Seed a synthetic incident` is fine but test-bound.
- Exclamation marks: none found in the four files.
- Ellipses: P:155 `Seeding…` (unicode ellipsis), P:221 `Deleting...` (three dots), S:272 `Retrying...` (three dots). Inconsistent. One style, or drop.
- Middle dot separators `·`: S:79,81, S:141, S:223 (not breaking rules, but tests match them; see section 5).
- Eyebrow labels: P:84 `Workspace`, P:103 `Demo` (filler labels; remove).
- Raw enum text in UI: B:49 `unspecified`, B:57 `sev0..sev4`, B:70 `open|investigating|mitigated|resolved|closed`, lower case. `sevN` text is test-bound (incidents.spec.ts:30).
- P:125 `Show ${scenarios.length}` / `Hide`: vague; `Show 2` has no noun. Suggest `Show 2 scenarios` (check tests first, none depend on it).
- P:147 `{n} evidence files` singular bug when n=1.
- S:78 `artifact{s}` pluralization handled; S:140-141 `line{s}` handled.

## 4. Component API (keep unchanged)

### `incidents/_components/badges.tsx`
- `export const ARTIFACT_SOURCE_TYPES: Array<{ value: ArtifactSourceType; label: string }>` (B:3). Values and labels: `incident_notes` `Incident notes`, `logs` `Logs`, `stack_trace` `Stack trace`, `deployment_notes` `Deployment notes`, `other` `Other`
- `export function artifactSourceTypeLabel(sourceType: ArtifactSourceType | string): string` (B:14)
- `export function SourceTypeBadge({ sourceType }: { sourceType: ArtifactSourceType | string })` (B:21)
- `export function SeverityBadge({ severity }: { severity: Severity | null })` (B:37)
- `export function StatusBadge({ status }: { status: IncidentStatus })` (B:62)
- Imports types `ArtifactSourceType, IncidentStatus, Severity` from `@/lib/api`.

### `incidents/_components/InfoTip.tsx`
- `export const GLOSSARY` (T:3), `as const`, keys: `advisoryRank, generatedOrder, whyThisRank, supported, partial, unsupported, assumption, reviewProposed, reviewAccepted, reviewRejected, proposedAlternative, leadingChallenged, challengeCritical, challengeMaterial, challengeMinor, falsification, counterclaims, evidenceGaps, falsificationTests, remediation, unknowns, validationSteps`
- `export function Tip({ text: string; children: ReactNode; className?: string })` (T:47). Renders focusable `<span tabIndex={0}>` plus `<span role="tooltip">`
- `export function InfoTip({ text: string; className?: string })` (T:69). Inner span has `aria-label={text}`
- Used in `incidents/[id]/page.tsx` (grep match).

### `incidents/_components/AnalysisEvidenceSelector.tsx` (client component)
- `export function formatInformationalSize(bytes: number): string` (S:12). Output formats `N B`, `N.N KiB`, `N.NN MiB`
- `export function AnalysisEvidenceSelector({ artifacts: Artifact[]; selectedIds: string[]; disabled?: boolean (default false); onToggle(artifactId: string): void; onSelectAll(): void; onClearSelection(): void })` (S:22)
- `export function RetrievalBudgetErrorPanel({ detail: RetrievalBudgetExceededDetail; selectedIds: string[]; onDeselectArtifacts(artifactIds: string[]): void; onRetryWithSelected?(): void; isRetrying?: boolean (default false) })` (S:158)
- Imports `SourceTypeBadge` from `./badges`.

### `incidents/page.tsx`
- `export default function IncidentsPage()` (P:9), no props. Local components `ListSkeleton` (P:234), `EmptyState` (P:252), helper `formatRelative(iso)` (P:271), not exported.
- Uses `api.listIncidents`, `api.listScenarios`, `api.seedScenario`, `api.deleteIncident`; routes `/incidents/new`, `/incidents/{id}`.

### Shared CSS classes in G that these files use
`button-primary`, `button-secondary`, `button-danger`, `card-padded`, `badge`, `badge-dot`, `label`, global `input` rules (G:39-57; checkbox in S:123 fights these: `w-full`, `px-3 py-2`, `shadow-sm`, hence S:123 overrides `p-0 shadow-none`). `.card` (G:71) not used in these four files.
Redesign hazard: global `input` rule gives checkboxes `w-full`, border, shadow; scope it to text-like inputs with `:where(input:not([type=checkbox]):not([type=radio]))`.

## 5. Strings and roles that Playwright tests depend on (do not change)
Specs: `frontend/e2e/*.spec.ts`. No `data-testid` exists in any of the four files and none is used in specs (`getByTestId` has 0 hits).

### Incident list page
- Role heading name `Incidents` (h1, P:85): incidents.spec.ts:17,466; bff-session-race.spec.ts:57,110,127,185
- Role link name `New incident` (P:90-96): incidents.spec.ts:19; bff-session-race.spec.ts:61,141. The SVG is decorative; keep link text exact
- Role heading name `Could not reach the backend` (P:169, h3): bff-session-race.spec.ts:179,186
- Role heading name `Seed a synthetic incident` (P:104, h2): incidents.spec.ts:128,437
- Role `listitem` filtered by hasText scenario title (P:132 `<li>` per scenario): incidents.spec.ts:132,306,361,441. Keep scenarios as `<li>` inside the page's lists, with title text inside the same li; titles used: `Ambiguous deploy-related API error spike`, `Insufficient evidence for confident postmortem`. Incident cards are also `<li>` (P:188); do not make the filter ambiguous
- Role button name `Seed demo scenario` inside that listitem (P:149-156): incidents.spec.ts:134,308,363,443. The label must stay exact while idle (it changes to `Seeding…` while pending)
- Visible scenario fixture titles must render in `<h3>` or any text in the li (P:137)
- `Demo` eyebrow, `Hide`/`Show N`, `evidence files`, `Open`, `Delete`, `Deleting...`, `No incidents yet`, `Workspace`: grep found no test dependence on the list page. Safe to change (re-check `Delete` below)
- Note: `Delete` exact button name is selected in specs on the detail page (see below), not the list page. The list page also has `Delete` buttons per incident (P:213-222); the specs use `getByRole("button", { name: "Delete", exact: true })` at analysis-budget-recovery.spec.ts:316,516 and `getByRole("button", { name: "Delete" })` at incidents.spec.ts:89 on the detail page only, but keep list `Delete` label unchanged to be safe

### Badges
- Raw severity text `sev2` rendered as visible text: incidents.spec.ts:30 `page.getByText("sev2")` (on the incident detail page, which uses `SeverityBadge`; getByText must match exactly one element). Keep the raw lowercase `sevN` string as the sole text node of one element. Do not add a second `sev2` text elsewhere on that page (strict mode)
- Raw status values `investigating`, `resolved` appear in fixtures and select options (`getByLabel("Incident status")`, bff-session-race.spec.ts:147); `StatusBadge` text is not selected by text in specs, but keep lowercase enum text
- Source type badge text `Logs`: incidents.spec.ts:87 matches a button accessible name `api-errors.log Logs 2 lines` (detail page artifact row, built from badge text `Logs` via `artifactSourceTypeLabel`). Keep labels `Incident notes`, `Logs`, `Stack trace`, `Deployment notes`, `Other`

### AnalysisEvidenceSelector
- Text `N of M artifacts selected` (S:78, plural rule `artifact`/`artifacts`): analysis-budget-recovery.spec.ts:292,303,310,317,322,330,424,446,522. The three parts are separate text nodes in one `<p>`; the test matches `2 of 2 artifacts selected` as substring of that `<p>`. Do not split into separate elements
- Text regex `/Informational size only/` (S:85): spec:293. Keep that prefix
- Role `list` accessible name `Evidence artifacts for analysis run` (S:108-109 `aria-label`): spec:295,448,519
- Checkboxes found by `getByLabel(/<filename>/)` (label wraps checkbox plus source name, so label text contains `source_name`): spec:296,297,311-313,318,449,521. Keep checkbox inside the `<label>` that contains `artifact.source_name`
- Button `Select all` (S:95): spec:329. Button `Clear selection` (S:103): spec:321
- Text `Select at least one artifact to start an analysis run.` (S:151, exact, period included): spec:324
- Text `Locked (prior run)` shown for artifacts with `included_in_analysis_run` (S:133): spec:461,520 (count 2 within selectorList)
- Role `alert` (S:185) on `RetrievalBudgetErrorPanel`: spec:433. Only one `role="alert"` may exist on that page at that time
- Role heading name `Retrieval budget exceeded` (S:191-193, h3 inside alert): spec:434
- Text `205 / 200 chunks` (S:195, rendered as `{actual} / {limit} chunks`, in a single element): spec:435
- Text `max_retrieval_chunks_per_role` exact (S:198 `{detail.budget}` in its own element): spec:436
- Text regex `/203 chunks/` (S:223 `{chunk_count} chunk{s} · {lines} lines`): spec:438
- Text `exceeds 200-chunk limit` exact (S:228 `exceeds {limit}-chunk limit`): spec:439
- Button name `Deselect oversized (1)` (S:262): spec:445
- Buttons `Retry with selected evidence` (S:272, label while idle), `Deselect {source_name}` (S:238), text `Deselected` (S:241): verified: no spec selects these three strings; safe to reword, but keep the `Deselect oversized (N)` label
- Text `huge-prod.log` exact inside alert (S:220 `item.source_name` own element, `truncate` span): spec:437
- Text `Add at least one piece of evidence before starting a run.` (S:63): not found in specs; low risk

### InfoTip / Tip
- No spec selects `role="tooltip"` or the `aria-label` on InfoTip (grep: no `tooltip` hits). Glossary strings are not asserted. Keep `role="tooltip"`, `tabIndex={0}`, and `aria-label` for accessibility regardless.

### Other strings in specs that live outside my four files (do not touch if redesign reaches them)
`Start analysis run`, `Create incident`, `Delete incident`, `Evidence` heading, `No analysis runs yet`, `Locked · in analysis`, `Allowed retrieval budget: 200 chunks per role`, labels `Title`, `Severity`, `Summary`, `Source type`, `Source name`, `Artifact text`, `Incident status`, `Causal role for ...`, `Partial-support acknowledgment for ...`, `Critical-challenge override for ...`, text `succeeded`.

## 6. Top fixes in priority order
1. Replace `.badge` pill with ring tints (G:80, B:27-70, S:132,194,197,227): neutral chip + status dot. Highest slop density, 7 hue families.
2. Remove radial wash (G:28-30), indigo accent family, `bg-indigo-50/40` demo panel (P:100,134), and rose-tinted error cards (P:168,179, S:186).
3. Drop `shadow-sm`, `ring-4` halos and bare `transition`; use `transition-colors` (G:42,60-72, P:189, S:116, T:61,74).
4. Rewrite copy: remove em-dashes (P:106-109, S:85, T:5,16,22,32), the `Workspace` and `Demo` eyebrows (P:84,103), and the filler subhead (P:87-88). Keep test-bound strings in section 5.
5. Fix grid: remove `font-size: 103%` (G:21-23), half-steps (`1.5`, `2.5`, `3.5`), `text-[9px]` (T:74), weights 600/700. Scope the global `input` rule so checkboxes do not need overrides (S:123).
