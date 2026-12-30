# Unslop audit 04: incidents/[id]/page.tsx, lines 2126 to 4251

File: `D:\postmortem\frontend\src\app\incidents\[id]\page.tsx` (4251 lines). All line numbers below are for this file.
Read-only audit. No source file was edited. Method: `.claude/skills/unslop` (SKILL.md, references/signs.md). Shared classes: `frontend/src/app/globals.css`.

## 0. Summary (top findings)

1. **Badge overload.** The `.badge` class (`rounded-full`, `ring-1`) is used 24 times in this range, in 6 hue families (slate, rose, amber, emerald, violet, indigo). One hypothesis card can show up to 7 badges in a row (2203 to 2229). Fix: quiet text status plus one status dot. Keep colour only for "unsupported / disputed".
2. **Hue sprawl.** Violet and indigo are not semantic. Violet = "superseded / added by falsifier". Indigo = "not finalized / plausibility / focus ring / hover". Remove both families from the chrome. Use slate ramp plus one accent plus rose/amber/emerald for meaning only.
3. **Tinted panel backgrounds.** About 25 `bg-<hue>-50/30..80` tints with a matching `border-<hue>-200` (e.g. 2799, 2837, 2863, 3000, 3118, 3133, 3156, 3300). The whole conclusion panel is tinted green/rose/violet at 2808 to 2810. Fix: neutral surface step plus hairline. Put state in the title text or one status dot.
4. **Uppercase-style tracked labels.** `text-xs font-semibold tracking-wide` at 6 sites (2137, 2145, 2810, 3000, 3320, 4202) and the shared `.label` (12 uses). Fix: weight 500, no tracking, sentence case. "Root Cause Conclusion" is Title Case at 2811 and 3325.
5. **Copy.** 14 em-dashes in UI copy (see section 7), 3 trailing-period strings on placeholders (2358, 3478, 3496), `...` vs `…` mixed (2365), `↳` glyph (2299, 2704). Several of these strings are selected by Playwright (section 9). Change only the ones marked safe.

## 1. Map of components in range

| Lines | Component / section | What the user sees |
|---|---|---|
| 2126-2155 | tail of `RunHypotheses` (starts 2010) | Collapsible "Hypotheses · N". Sub-headers "RCA hypotheses · N" and "Review findings · unsupported · N". Rose error box at 2131 |
| 2159-2374 | `HypothesisCard` | One hypothesis: rank circle, title, up to 7 badges, summary, Accept/Reject buttons. Inline "Details" accordion: evidence groups, challenge panel, ranking panel, suggested fixes, open questions, how to confirm, reviewer notes form |
| 2376-2381 | `CAUSAL_ROLE_OPTIONS` | Select options: Not a cause, Failure mechanism, Trigger, Amplifying condition |
| 2383-2390 | `hypothesisIsFinalizable` | Logic only |
| 2392-2521 | `RunConclusion` | Query shell. Shows loading line, error line, `ConclusionPanel` or `ConclusionForm` |
| 2523-2660 | `RunRemediation` | Collapsible "Remediation review · N". Intro paragraph, error box, list of proposals |
| 2662-2775 | `RemediationProposalRow` | One proposal: description, status badge, link, decision info, evidence list. Link select, Accept/Reject/Defer buttons, rationale input |
| 2777-2977 | `ConclusionPanel` | Tinted panel "Root Cause Conclusion" with badge, "disputed" and "superseded" alert boxes with inline SVG icons, summary, causal factor groups, human assumptions, discrepancies, chain, discrepancy form, nested `ConclusionForm` when disputed |
| 2979-3020 | `SupersedingChain` | Violet list of earlier or superseding conclusions |
| 3022-3084 | `DiscrepancyForm` | "Flag a discrepancy" textarea and button |
| 3086-3153 | `CausalFactorGroup` | Cards per factor: title, badges, summary, amber "Partial support" box, rose override box |
| 3155-3176 | `HumanAssumptionList` | Amber list with "not evidence-backed" badge |
| 3178-3192 | `pruneByEligible` | Logic only |
| 3194-3535 | `ConclusionForm` | "Root Cause Conclusion" or "Supersede this conclusion" form: finalize-as select, per-hypothesis role select, acknowledgment / override textareas, summary, assumptions, warnings, submit button |
| 3537-3552 | `EvidenceGroup` | Label plus evidence list |
| 3554-3581 | `EvidenceRefList` | Clickable citation rows (button, icon, source:line, mono snippet) |
| 3583-3589 | `CitationSnippet` | Mono snippet text |
| 3591-3647 | `CITATION_STATUS_LABEL`, `CitationStatusBadge` | 12px check or warning SVG (role=img, aria-label) |
| 3649-3663 | `BulletGroup` | Label and disc list |
| 3665-3714 | `RankingRationalePanel` | Indigo-tinted "How the agent ranked this" box, plausibility badge, 5-dimension `dl` |
| 3716-3773 | `ChallengePanel` | "Stress test" box, severity badge, counterclaims, "What's missing", "Ways to test this" |
| 3775-3862 | Badge maps and components | `ChallengeSeverityBadge`, `ReviewStatusBadge`, `RemediationStatusBadge`, `ClaimSupportBadge` |
| 3863-3882 | `SupportRationale` | Amber or rose bordered note |
| 3884-3961 | `RunTimeline` | Collapsible "Timeline candidates · N", rows with timestamp column, "inferred" badge, citation buttons |
| 3963-4031 | `RunImpact` | Collapsible "Impact · N", bullet rows with badges |
| 4033-4041 | `failureCodeLabel` | Failure code to text |
| 4043-4075 | `STAGE_WARNING`, `StageWarningBadge` | Amber warning pills with tooltip text |
| 4077-4085 | `RunStatusBadge` | queued/running/succeeded/failed pill |
| 4087-4107 | `StageStatusIcon` | Check, cross, spinner, or grey dot |
| 4109-4120 | `StageTiming` | "pending", "running…", "N ms" |
| 4122-4143 | `SectionToggleContext`, `Chevron` | 14px chevron, `transition-transform` |
| 4145-4214 | `CollapsibleSection` | Section header button (full row) or inline "Details" toggle |
| 4216-4236 | `Section` | `h2` text-xl semibold tracking-tight |
| 4238-4251 | `Spinner` | `animate-spin` SVG 14px |

## 2. Signs found (grouped as in signs.md)

### Surfaces and color
- Gradients, glows, blobs, glass, colored shadows: none in range (no `gradient`, `blur`, `shadow` match). The page background radial wash lives in globals.css:28-31, not in this range.
- Hue-tinted panel backgrounds and borders, state by colour (many near-identical tints of 5 hues): 2133 (`bg-rose-50 border-rose-200` error box), 2144 (`bg-slate-50/50`), 2799 (`bg-violet-50/30 / bg-rose-50/30 / bg-emerald-50/30` on whole panel), 2837 (`border-rose-300 bg-rose-50/80`), 2863 (`border-violet-300 bg-violet-50/80`), 2885 (`bg-violet-100` on code), 2925 and 2935 (rose discrepancy rows), 2995 (violet chain rows), 3118 (amber), 3133 (rose), 3156 and 3166 (amber), 3300 (violet/slate form wrapper), 3673 to 3680 (`border-indigo-100 bg-indigo-50/40`), 3730 (`border-rose-200 bg-rose-50/50` or `border-slate-200 bg-slate-50/60`), 3873 to 3875 (`border-rose-200 bg-rose-50/60 text-rose-700`). Fix: one raised surface, hairline border, state shown by one small dot or text colour on the title. Alert boxes (disputed, superseded) keep a single quiet left rule or a neutral box with icon.
- Violet and indigo have no semantic meaning in the system. Violet: 2210, 2811, 2814, 2823, 2863 to 2886, 2992 to 3010, 3300 to 3320. Indigo: 3327, 3690, 3568, 3945, 4182, 4198 (focus ring), 3568 (hover text). Fix: remove. Superseded = muted slate. Focus ring = accent.
- Many near-identical text tints for one role: text-slate-400 / 500 / 600 / 700 / 800 / 900 all used. Roles needed: primary, secondary, muted. Fix: 3 tokens.
- Neon or coloured ring on badges (`ring-1 ring-inset ring-<hue>-200`, globals.css:80). All 24 badges. Fix: no ring.
- Disabled dot `bg-slate-300` at 4106 (pending stage). OK, quiet.

### Type
- Weights 600 on labels and titles (11 uses), 500 on 14. Weight carries hierarchy at 2137, 2145, 2194 (rank circle), 2200 (h4), 2810, 2846, 2870, 3000, 3320, 4202, 4229. Fix: 400 and 500 only. Hierarchy by size and colour.
- Tracked small labels: `tracking-wide` at 2137, 2145, 2810, 3000, 3320, 4202, and `.label` (globals.css:90, `font-semibold tracking-wide`) used at 2288, 2328, 2924, 2992, 3058, 3097, 3158, 3548, 3653, 3686, 3731, 3740. Fix: `.label` becomes `text-xs font-medium text-slate-600` with no tracking.
- Title Case in sentence-case UI: "Root Cause Conclusion" at 2811 and 3325. Fix: "Root cause conclusion".
- Size sprawl: `text-xs` 59, `text-sm` 30, `text-xl` 1 (4229). Only 3 sizes, but 12px is the body size of most meta and warning copy. Fix: raise meta to 12/13 and body to 14 on a scale, keep to 4 steps.
- `tabular-nums` used only at 2194 and 3925. Fix: add to rank, counts ("· N"), `duration_ms` (4118), timestamp column.
- Italic: none. `underline decoration-dotted underline-offset-2` at 3697 (re-ranked from #N, tooltip hint). Fix: keep as tooltip hint or use a dotted-underline class once.
- `font-normal` at 3486 (optional hint inside medium label). OK.
- `tracking-tight` on h2 at 4229. Allowed for display size but `text-xl` is not display. Fix: remove.

### Icons
- No emoji. Good.
- Icon sizes: svg widths 12 (3608, 3629), 14 (4127 chevron, 4242 spinner), 16 (2841, 2864, 4090, 4097). Three sizes. Fix: 16 for alerts and status, 14 for chevron and spinner, drop 12 or make it 14.
- Stroke widths: 2, 2.2, 2.4, 2.6, 3 (five values; 3 used by spinner and verified check at 3607 ... `strokeWidth="3"`). Fix: one stroke 1.5 or 2.
- Icon colours per state: `text-emerald-600` (3608, 4090), `text-rose-600` (2839, 3626, 4097), `text-violet-600` (2862), `text-slate-400`. Fix: text-role colour, except the one status colour pair.
- Inline SVG paths copied 3 times (warning triangle at 2842, 3637, plus check at 3617 and 4092). Fix: shared icon component set (lucide per skill).
- Text glyph `↳` as an icon at 2299 and 2704. Fix: line icon or indent with a hairline.
- `·` middle dot as separator in 8 titles (see section 7). Fine in moderation. Count text should be muted mono, see Components.

### Spacing
- Half steps (6px, 10px, 2px) off the 4px grid: `mt-0.5` x14, `space-y-1.5` x9, `py-1.5` x5, `gap-1.5` x4, `px-2.5` x3, `h-2.5 w-2.5` x1 (4106), `py-2.5` x1 (3928 area, timeline row `py-2.5`), `mt-1.5` x1 (3872), `ml-1.5` x1 (3932), `gap-2.5` x1 (2192). Fix: 6px -> 4 or 8, 10px -> 8 or 12. `mt-0.5` (2px) is allowed only for nudges.
- Section padding mixed: `px-5 pt-1`, `px-5 pt-3`, `px-5 py-3`, `px-2 pb-3 pt-1`, `p-5`, `px-4 py-3`, `p-3`, `px-3 py-2`. Cards inside cards use 3 different paddings (2190 `px-4 py-3`, 2696 `px-4 py-3`, 3098 `px-3 py-2`, 3118 `px-2.5 py-1.5`). Fix: panel 20, nested card 12, chip 8.
- Rows of the timeline use `py-2.5` (10px) while other lists use `space-y-2`. Fix: one row gap per list type.
- Label to content gap: label then list is `space-y-1.5` in some groups, `space-y-2` in others (2288 vs 3095 vs 3548). Fix: one value.
- Unusual alignment: `align-[-1px]` on citation icons (3608, 3629). Fix: `align-text-bottom` or flex.
- Mismatched indentation in `HypothesisCard` details block (2255 to 2362): JSX is not indented under `CollapsibleSection`. Formatting only.

### Copy
- Em-dashes in UI copy: 14 sites, see section 7.
- Trailing periods on short labels or placeholders: placeholders at 2358 `"Add reviewer context."`, 3478 `"Summarize the causal account..."` (full sentence, ok), 3496 `"One assumption per line."`, 3446 and 3470 (sentences). Fix: no period on 2358, 3496.
- Warning line at 3504 `Choose exactly one failure mechanism.` is a single sentence label with a period. Tested exactly (section 9). Keep.
- Wordy copy and hedges: 3329 (long form intro, 3 sentences), 3375 (explains Finalize as), 2169 and 2145 helper paragraphs. Fix: shorten, keep facts.
- Hype words: none. Exclamation marks: none.
- Ellipsis: `"Saving..."` (2365, three ASCII dots) vs `…` everywhere else (3080, 3526, 3527, 2428, 2615, 2728, 3901, 3980, 4114). Fix: one style.
- Status words lowercase as labels ("supported", "needs your review", "disputed"). Fine in sentence case.
- Counts: `· N` suffix on titles (2129, 2138, 2146, 2623, 2924, 2992, 3924, 4003). Fix: mono muted count.

### Components
- Pills for status: every badge in this range (24 uses plus 5 maps). See section 5.
- Full-pill shape: `rounded-full` only at 2194 (rank circle) and 4106 (dot) plus `.badge`. Fix: badge radius 4 to 6 or text only.
- Mixed radius: `rounded` 2 (2885 code chip), `rounded-sm` 2 (3568, 3945), `rounded-md` 3 (3117, 3133, 3878), `rounded-lg` 17, `rounded-xl` 2 (2190, 2696), `rounded-full` 2. Fix: 3 values: 6 (chips, inputs), 8 (nested cards), 12 (panel). Nested check: 2190 `rounded-xl` (12) with inner `px-4` -> inner chips at `rounded-lg` (8), pad 16: inner should be 12 - 16 -> min 4. Use 4 to 6.
- Buttons: `button-secondary` x9 (Accept, Reject, Add note, Accept proposal, Reject proposal, Defer proposal, Flag discrepancy), `button-primary` x1 (3515). Real controls at 2725 and 2752 are raw inputs with their own `rounded-lg border-slate-300 px-2 py-1.5 text-sm`, which differs from the global input rule (`border-slate-200 px-3 py-2`). Fix: delete the inline overrides.
- Collapsible header is a full-width button with hover tint `hover:bg-slate-50/60`. OK, but "Hide/Show" text duplicates the chevron (4199). Fix: chevron only plus `aria-expanded`.
- Active, hover, focus: focus ring at 3568, 3945, 4182 is `ring-2 ring-indigo-500/30`; 4198 `focus:ring-inset`. Fix: one accent ring token.
- Empty state box at 3372 `border-dashed` (fine, plain).
- No keycaps, no stat cards, no charts in range.

### Visuals, Layout, Landing
- Not applicable in range. There is no visual moment in this region. Candidate "moment" for the redesign: the finalized conclusion (2777) as the one rich block of the page (see recommendation R1).

### Motion
- `animate-spin` on Spinner (4241). Used for running state only (4101 and 4 loading lines). Allowed (live). Keep, one duration.
- `transition` (bare, = `transition-all`) at 4198 on collapsible header. Fix: `transition-colors`.
- `transition-transform` at 4129 on chevron. Fine, name it with duration.
- `.button-*` use bare `transition` in globals.css:60, 64, 68, and the global input rule at globals.css:42. Fix there.
- No `animate-pulse`, `animate-ping`, `hover:scale`, `duration-*`, `ease-*`.

## 3. Arbitrary Tailwind values in range

| Line | Value |
|---|---|
| 3608 | `align-[-1px]` |
| 3629 | `align-[-1px]` |

No other `[...]` arbitrary utilities. Off-grid scale values are listed under Spacing.

## 4. Colour families with counts (token occurrences, range 2126-4251)

| Family | Count | Role in code |
|---|---|---|
| slate | 114 | text, borders, neutral badges |
| rose | 71 | error, unsupported, disputed, critical, rejected |
| amber | 43 | partial, assumption, warnings, running, deferred, inferred |
| violet | 25 | superseded, added by falsifier (not semantic) |
| emerald | 19 | supported, accepted, succeeded, finalized |
| indigo | 14 | focus ring, hover text, "not finalized", plausibility, ranking panel |
| white | 7 | card backgrounds (`bg-white`) |

Most used shade tokens: text-slate-500 x29, text-rose-700 x19, border-slate-200 x19, text-slate-700 x16, bg-rose-50 x14, text-amber-700 x12, text-slate-600 x10, ring-rose-200 x10, ring-amber-200 x10, bg-amber-50 x10, text-slate-400 x9, border-rose-200 x8, text-violet-700 x7.
Distinct opacity tints: `/30`, `/40`, `/50`, `/60`, `/70`, `/80` on bg (about 17 variants).
Hex colours: none in range (the scrollbar hex values are in globals.css:102, 108).

## 5. Font weights, sizes, radii, motion

- Weights: `font-medium` x14, `font-semibold` x11, `font-normal` x1, `font-mono` x1 (3585, snippet). No 700 to 900.
- Sizes: `text-xs` x59, `text-sm` x30, `text-xl` x1.
- Radii: `rounded-lg` x17, `rounded-md` x3, `rounded-full` x2 (2194, 4106) plus `.badge` rounded-full, `rounded-sm` x2, `rounded-xl` x2, `rounded` x2 (bare, at 2885 code chip and one more in same family).
- Motion classes: `animate-spin` x1 (4241), `transition` x1 bare (4198), `transition-transform` x1 (4129). Nothing else.
- Cursor: `cursor-help` x10 (2194, 2203, 2210, 2217, 3690, 3697, 3791, 3817, 3858, 4072) on every badge that has a `Tip`.

### Pill / badge usage (24 call sites with `badge`, plus map-driven ones)

Hand-written class strings with `badge`: 2203 (rose, "Leading, but challenged"), 2210 (violet, "added by falsifier"), 2217 (amber, "assumption"), 2814 (violet, "superseded"), 2816 (rose, "disputed"), 2818 (emerald, "finalized by human"), 2823 (violet, "superseding conclusion"), 3004 (rose, "disputed"), 3105 (rose, "critically challenged"), 3110 (slate, "advisory rank N"), 3160 (amber, "not evidence-backed"), 3327 (indigo, "not finalized"), 3395 (rose, "critically challenged"), 3690 (indigo, "plausibility #N"), 3749 (amber, "assumption"), 3933 (amber, "inferred"), 4010 (amber, "assumption"), 4072 (amber, StageWarningBadge).
Map-driven badges: `CHALLENGE_SEVERITY_BADGE` (3775, 3791), `ReviewStatusBadge` (3796, 3817), `REMEDIATION_STATUS_BADGE` (3822, 3831), `CLAIM_SUPPORT_BADGE` (3834, 3858), `RunStatusBadge` (4077, 4084).
Maximum badges in one row: `HypothesisCard` title row 2200 to 2229 can render: Leading but challenged, added by falsifier, assumption, support badge, review badge, severity badge (6 badges plus the rank circle).
Same-meaning duplicates: "assumption" amber badge appears 3 times (2217, 3749, 4010). "critically challenged" appears twice (3105, 3395) and "critical challenge" in map (3776). "disputed" twice (2816, 3004). Fix: one `StatusText` component.

## 6. Repeated class strings (3 or more times, then 2 times for reference)

| Count | className | Lines (approx) | Proposed shared class |
|---|---|---|---|
| 8 | `flex flex-wrap items-center gap-2` | 2200, 2808, 2992 row, 3100, 3398, 3684, 3716, 3862 (page lines vary) | `.row-wrap` |
| 6 | `border-t border-slate-200 px-5 py-3 text-xs text-slate-500` | 2427, 2614, 2664 area, 3900, 3925 empty, 3979, 4004 | `.section-note` |
| 4 | `badge bg-rose-50 text-rose-700 ring-rose-200` | 2816, 3004, 3105, 3395 | `.badge-danger` |
| 3 | `border-t border-slate-200 px-5 py-3 text-xs text-rose-600` | 2434, 3908, 3987 | `.section-error` |
| 3 | `badge bg-amber-50 text-amber-700 ring-amber-200` | 3160, 3749, 4010 (plus 3933, 2217 variants) | `.badge-warn` |
| 3 | `text-sm leading-relaxed text-slate-700` | 3690 area, 3745 area, 2900 | `.prose-body` |
| 3 | `text-sm font-medium text-slate-700` | 3365, 3470, 3484 form labels | `.field-label` |
| 3 | `px-5 pt-1 text-xs text-slate-500` | 2828, 2144 area, 3322 | `.panel-lede` |
| 3 | `flex items-center gap-1.5` | 2287, 3652, 3740 (label + InfoTip) | `.label-row` |
| 2 | `rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700` | 2132, 3062, 3510 (with `mx-5 mt-3` variant: 2131) | `.alert-error` |
| 2 | `space-y-2 border-t border-slate-100 pt-3` | 2324, 3036 | `.subsection` |
| 2 | `mt-0.5 text-xs text-slate-500` | 2299, 2704 | `.meta-line` |
| 2 | `mt-0.5 text-xs text-slate-400` | 2339, 3016 | `.meta-line-muted` |
| 2 | `badge bg-violet-50 text-violet-700 ring-violet-200` | 2814, 2823 | (remove) |
| 3 | `.label` (shared) | 12 uses | exists in globals.css |
| 3 | `button-secondary` | 9 uses | exists |

Row-level counts come from `grep -oE 'className="..."'` on lines 2126-4251; the line numbers in the "approx" column are first matches and may be off by a few lines. Re-run `grep -n` before editing.

## 7. Copy-rule violations (with line)

Em-dashes inside UI strings (14):
- 2829 `The human reviewer's decision — distinct from the advisory ranking above,` (prose paragraph, lower priority)
- 2847 `Disputed — returned to unresolved review` (heading h4, TESTED, see section 9)
- 2852 `…never edited — disagreement is recorded…` (prose)
- 2871 `Superseded — replaced by a newer conclusion` (heading, not tested)
- 3135 `Critical challenge unresolved — included with override (not definitive)`
- 3490 `…labeled as assumptions — they never render…` (prose)
- 3592, 3594, 3595, 3596 `Citation verified — …` / `Broken citation — …` (aria-label and `<title>` of citation icon; 3592 prefix "Citation verified" is TESTED via regex /Citation verified/)
- 3931 `"—"` as empty timestamp placeholder
- 4046, 4069 tooltip strings
Also `—` in comment-less strings: 2428 etc. use `…` which is fine.

Trailing period on short UI strings: 2358 (placeholder), 3496 (placeholder), 3504 (warning, tested, keep).
ASCII dots `Saving...` at 2365 (use `…`).
Uppercase tracked labels: none rendered uppercase (no `uppercase` class); but `tracking-wide` + semibold labels read as shouty. Title Case: 2811, 3325 "Root Cause Conclusion".
Hype words, exclamation marks, emoji, greeting: none.
Unverifiable claims: none.
Glyphs: `↳` (2299, 2704), `·` separators in titles.
Inconsistent terms: "Accept proposal" / "Accept" / "Accept link target"; "Flag a discrepancy" heading (3058) vs "Flag discrepancy" button; "Root Cause Conclusion" (title) vs "root cause conclusion" (button 3527); "Finalize superseding conclusion" vs "Superseding Conclusion" capitalised mid-sentence at 2874.

## 8. Other issues worth knowing

- 3118 to 3153 `CausalFactorGroup` nests up to 4 boxes (card, partial support box, challenge panel, override box). Reduce to one card plus flat notes.
- Whole page duplicates the same citation button markup at 3562 (EvidenceRefList) and 3945 (RunTimeline). Candidate for one `CitationRow`.
- Spinner has no `aria-label` or `role=status` (4238). Not a style issue; keep tests unchanged.
- `HypothesisCard` details block indentation broken from 2255 to 2362.
- Rank circle at 2194: `h-6 w-6 rounded-full bg-slate-100 font-semibold`. Fix: plain tabular number, no circle.
- Hypothesis card buttons "Accept" and "Reject" are secondary buttons of equal weight; no accent marks the selected decision except the badge. Candidate: selected state in button.

## 9. Playwright-selected strings in this range (MUST NOT CHANGE)

Tests: `frontend/e2e/incidents.spec.ts`, `frontend/e2e/conclusion-draft.spec.ts`. `getByText(string)` is a case-insensitive substring match unless `exact: true`. `getByRole(name)` is also substring and case-insensitive unless `exact`.

Buttons (role=button):
- `Accept` (2242, with `exact: true` and `.first()` in incidents.spec 199, 313, 367; substring in conclusion-draft 456, 512). The first Accept on the page must stay the hypothesis Accept at 2242, not "Accept proposal" (2746). Keep the DOM order.
- `Reject` (2250; conclusion-draft 442, 502, `.first()`)
- `Accept proposal` (2746; incidents 242)
- `Flag discrepancy` (3080; incidents 264, 324, 377; conclusion-draft 596). Text is the non-pending branch of the ternary at 3080.
- `Finalize root cause conclusion` (3530; incidents 209, 318, 372; conclusion-draft 452, 518, 555)
- `Finalize superseding conclusion` (3529; incidents 335, 400; conclusion-draft 599)
- `Timeline candidates · 6` (button name regex `/Timeline candidates · 6/`, incidents 501). The collapsible header button's accessible name must keep "Timeline candidates · N" at 3924, and the middle-dot character `·`.
- Citation buttons named by regex `/api-errors\.log:2/`, `/deploy-notes\.md:4/` (3562, 3945). Content `source_name:line_start` must stay inside the button text.

Labels (`getByLabel`, aria-label or label text):
- `Causal role for <hypothesis title>` (aria-label at 3410)
- `Partial-support acknowledgment for <title>` (aria-label at 3436)
- `Critical-challenge override for <title>` (aria-label at 3462)
- `Human assumptions` (aria-label at 3497)
- `Conclusion target` (aria-label at 3353)
- `Accept link target for <description>` (aria-label at 2723; regex `/Accept link target/`)

Placeholders (regex): `/Summarize the causal account/` (3478), `/Explain what is wrong with this conclusion/` (3063).

Text (getByText):
- `finalized by human` (2819, badge)
- `superseding conclusion` (2823, badge; substring also matches 3324 / 3529 and the form intro, existing behaviour)
- `Supersede this conclusion` (3324)
- `not evidence-backed` (3161)
- `Failure mechanism` (`.first()`, 3093 label via `CausalFactorGroup`, also option 2378)
- `Choose exactly one failure mechanism.` (3504)
- `/Add the required partial-support acknowledgment or critical-challenge override/` (3509)
- `/RCA hypotheses · 3/` and `/RCA hypotheses ·/` (2138; keep `·`)
- `/Review findings · unsupported · 1/` (2146)
- `/Remediation review ·/` (2623)
- `/Superseding chain ·/` (2992)
- `/Timeline candidates/` (3924)
- `inferred` (3933, `.first()`)
- `added by falsifier` (2210, `.first()`)
- `Stress test` (3731, `.first()`)
- `material challenge`, `critical challenge` (map labels at 3776 to 3777, `.first()`)
- `What's missing` (3762), `Ways to test this` (3766), `How the agent ranked this` (3686), `plausibility #1` (3690, text `plausibility #{advisoryRank}`)
- `/Decided by human/` (2708: text `Decided by {display}` must still produce "Decided by human")
- `succeeded` with `exact: true` (RunStatusBadge 4084 renders `{status}`; the text node must be exactly "succeeded"). Count test at incidents 383: `toHaveCount(2)`. (RunStatusBadge is in range; outside range the run list also shows it.)
- `Disputed — returned to unresolved review` (heading role, h4 at 2846; incidents 267, 326, 342, 379). The em-dash and exact wording must stay.
- `Citation verified` (img role, aria-label from 3592; `/Citation verified/`, incidents 76 and 146). Keep `role="img"` and aria-label prefix.
- Text from data (not code): hypothesis titles, `Role` etc.

Structure assumptions in tests (do not restructure):
- incidents.spec 501 to 504: `timelineToggle.locator("xpath=following-sibling::ol[1]/li")`. The `ol` of timeline rows must stay a direct next sibling of the collapsible header button (3924 to 3931, 4205 to 4210).
- incidents.spec 396 to 400: `locator("li").filter({ has: getByLabel("Conclusion target") })`. The `ConclusionForm` with the target select must stay inside an `li` (run card, outside range) and the select must keep `aria-label="Conclusion target"`.
- incidents.spec 81 to 82 expects classes `bg-amber-100` and `bg-amber-50` on the evidence viewer rows. Outside range (part 1), but it constrains part 1's palette change.
- `getByRole("option", { name: /Supersede disputed conclusion/ })` (incidents 391; option text at 3386).
- conclusion-draft 463: after finalize, the text "finalized by human" is visible and `toBeVisible` means it must not be hidden by collapse.

Strings in range that are NOT used by any test and are safe to reword: "Leading, but challenged" (2204), "needs your review", "Details" (2253; check: no test uses `name: "Details"`), "Suggested fixes", "Reviewer notes", "Add note", "Open questions", "How to confirm it", all `Loading …` lines, helper paragraphs, `Hide/Show` text (4199), "Hypotheses · N" title (2129; tests only match `RCA hypotheses`), "Impact · N" (4003), "Remediation" intro (2625).

Not used by tests but "diagnostic" regex: `/Run diagnostics/`, `/Model calls ·/` (outside range).

## 10. Recommendations for the redesign (specific to this range)

- R1. Make the finalized conclusion (`ConclusionPanel`, 2777) the one rich element: a quiet surface with the failure mechanism set in larger type, a small status dot beside the title, no tint. Everything else becomes quiet hairline rows.
- R2. Replace the `.badge` family with `StatusText` (muted 12px text with 6px dot) and keep colour for 3 states: supported, unsupported or disputed, partial. Drop violet and indigo entirely.
- R3. Rework the `.label` class once in globals.css (no tracking, weight 500) to fix 12 sites at once. Replace the 6 hand-written `tracking-wide font-semibold` labels with `.label`.
- R4. Add 6 shared classes from section 6 (`.row-wrap`, `.section-note`, `.alert-error`, `.field-label`, `.panel-lede`, `.label-row`) and a `CitationRow` component for 3562 and 3945.
- R5. Change `transition` to `transition-colors` in globals.css (60, 64, 68, 42) and at 4198.
- R6. Copy pass limited to strings listed as safe in section 9. Em-dashes in tested strings (2847, 3592) change only if the test files change in the same commit.
