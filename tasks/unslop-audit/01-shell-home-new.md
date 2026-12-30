# Unslop audit 01: shell, home, new incident

Files: globals.css (G), layout.tsx (L), page.tsx (H), incidents/new/page.tsx (N), tailwind.config.ts (T).
Paths are under D:\postmortem\frontend\ (src\app\... for G, L, H, N).
Read-only audit. No source edited. Line numbers are from the files as read.

Verdict: heavy-ish slop on H, light slop on L, N and G. Direction step still needed before edits.

## Surfaces and color

- Gradient text on the headline. H:14. `bg-gradient-to-r from-indigo-600 to-sky-500 bg-clip-text text-transparent`. Fix: remove, use solid text-primary.
- Blurred color glow behind the log card. H:37. `absolute -inset-4 -z-10 rounded-2xl bg-gradient-to-br from-indigo-500/10 via-sky-400/5 to-transparent blur-2xl`. Fix: delete the div.
- Radial color washes on page background. G:28-31. Indigo `rgba(79,70,229,.06)` and sky `rgba(14,165,233,.05)`, `background-attachment: fixed`. Fix: delete, flat neutral `--bg`.
- Indigo accent dot in the pill badge. H:9. `bg-indigo-500`. Fix: removed with the badge.
- Indigo focus ring and border on all inputs. G:48. `border-indigo-500 ring-4 ring-indigo-500/15`. Fix: accent from the direction, 2px ring, no 4px halo.
- `--accent`, `--accent-hover`, `--ring` are indigo. G:14-16. Fix: new accent from the world.
- Ring halos `ring-4` on every button. G:60, 64, 68. Fix: `focus-visible:ring-2` with offset, neutral or accent.
- Colored tint on danger border/hover. G:68. `border-rose-200 hover:bg-rose-50 text-rose-600`. Fix: toned semantic red, quiet hairline.
- Frosted header. L:23. `bg-white/80 backdrop-blur supports-[backdrop-filter]:bg-white/60`. Fix: solid surface plus hairline.
- Translucent footer. L:68. `bg-white/40`, `border-slate-200/70`. Fix: solid surface step.
- Colored traffic-light dots (rose/amber/emerald). H:40-42. Fix: remove, window chrome decoration, macOS trope.
- Rose row highlight in the log. H:59. `bg-rose-50 text-rose-700`. Keep meaning (the cited line), tone it down: neutral surface step plus accent bar on the cited line.
- Gradient logo tile. L:28. `bg-gradient-to-br from-slate-900 to-slate-700 shadow-sm`. Same-neutral tone shift is allowed, but the tile plus shield-check glyph is generic. Fix: wordmark alone or a flat glyph, no tile.
- Slate ramp is the stock Tailwind slate (blue-grey) with hex duplicated in CSS vars. G:7-13 vs class `slate-*` in G:42-90. Fix: one custom neutral ramp as CSS vars plus Tailwind theme tokens.
- Nearly all borders are `slate-200` solid. G:42, 64, 72, 76; H:8, 39, 54, 67. Fix: hairline at 6-10% text color.
- Shadows on cards and controls. G:42, 60, 64, 68, 72, 76; H:8; L:28. `shadow-sm`. Fix: none on controls; surface step plus hairline on cards.
- Stray `slate-100` divider. N:114. Fix: use the hairline token.

## Type

- No custom font. L:7-10, L:19. Inter via next/font, no weights set. Fix: choose family for the direction (see tokens.md). Inter is the "default nobody chose".
- Large heading with tight tracking. H:12 `tracking-tight text-4xl sm:text-5xl`; N:58 `tracking-tight text-3xl`. OK for display, keep, set explicit value.
- Weight 600 on headings, labels and brand. H:12, 81; L:45; N:58; G:90. Fix: 400/500, hierarchy by size and color.
- Label class uses weight 600 and `tracking-wide` on 12px text. G:90. Fix: 500, normal tracking, sentence case (already sentence case).
- `html { font-size: 103% }`. G:21-23. Breaks the 4px grid (every rem step becomes x1.03). Fix: remove, set base size in tokens.
- Tiny text 11px. L:46 `text-[11px]`. Fix: 12px minimum, or drop the tagline.
- 12px used for meta and helper text. G:80, 90; L:69; H:8, 43, 54, 67; N:79, 105. Fix: one small size token (12 or 13).
- Mono log lines at 13px arbitrary. H:45 `text-[13px] leading-6`. Fix: scale token, tabular-nums.
- Line numbers have no `tabular-nums`. H:54-56. Fix: add `tabular-nums`, right aligned (already `text-right`).
- Timestamps in the log lines are plain text. H:47-51. Fix: mono muted, tabular-nums.
- Font weights found: `font-medium` G:52, 60, 64, 68, 80; L:52, 58; H:8; N:72, 83, 98. `font-semibold` G:90; L:45; H:12, 81; N:58. No 700+. No italic. No uppercase.
- Text sizes found: text-xs, text-sm, text-base, text-3xl, text-4xl, sm:text-5xl, plus `text-[11px]`, `text-[13px]`. 8 sizes, 2 arbitrary.

## Icons

- No emoji found in the 4 files. No sparkle.
- One shield-check glyph in logo tile. L:30-42. `strokeWidth="2.2"`, 16px. Fix: stroke 1.5 if kept.
- Inline hand-written SVG arrows, stroke 2.4 and 2.2, 14px. H:25 (`2.4`), N:52 (`2.2`). Fix: one icon set (lucide), 16px, 1.5 stroke, text-role color.
- Icon stroke widths differ: 2.2 (L:36, N:52), 2.4 (H:25). Fix: one stroke.
- No icons on the three feature cards. H:79-84. Fine, keep none.

## Spacing

- Off-grid header padding. L:24 `py-3.5` (14px). Fix: py-3 (12) or py-4 (16).
- Off-grid gaps. L:25 `gap-2.5` (10). H:40-42 `h-2.5 w-2.5` (10), H:39 `py-2.5` (10), H:67 `py-2.5`. Fix: 8 or 12.
- Half steps on controls. G:42 `py-2`, `px-3` fine. G:52 `py-1.5` (6), `px-3`. G:60/64/68 `gap-1.5` (6). G:80 `px-2.5 py-0.5` (10, 2), `gap-1.5`. H:8 `px-3 py-1`. H:82 `mt-1.5`. N:71, 82, 97 `space-y-1.5`. N:50 `gap-1.5`. Fix: 4 or 8.
- Dot sizes 6px. G:84 `h-1.5 w-1.5`; H:9. Fix: 6 is a 2px nudge, allowed only inside small controls.
- Arbitrary spacing values: none of the `mt-[13px]` kind. See arbitrary list below.
- `html` 103% scale shifts all spacing off 4px. G:21-23.
- Header 14px vertical vs footer `py-4` vs main `py-10`. L:24, 69, 66. Fix: set page rhythm (24/32 edges).
- Hero to features gap `mt-16` (64) while hero grid `gap-10` (40). H:74, 6. Fine, on grid. Check group rule after the redesign.
- Narrow column for the form. N:46 `max-w-2xl` (672). It is a form page, so acceptable.
- Container `max-w-6xl` (1152) on header, main, footer. L:24, 66, 69. Fix: choose one app width (1280 to 1440) and align.
- Log card row padding `py-1 px-4` and gutter `px-3` do not align. H:54, 58. Fix: one row height (24 or 28) and matching padding.
- Gutter width `3rem` is 48 (on grid, x1.03 scale). H:45.
- Home card padding `p-5` (20) in `.card-padded`. G:76. OK for cards; keep as 20 or 24.

## Copy

- Pill badge above headline. H:8-11 "Evidence-backed incident reviews". Fix: remove (the headline already says it).
- Trailing period in a headline. H:15 `line by line.` Fix: no period.
- Headline is generic-ish. H:13-16 "Postmortems with evidence, line by line." Fix: name what it does and for whom (on-call engineers, incident reviewers). Do not invent claims.
- Subhead has a vague tail. H:19-20 "...a cited postmortem you can trust." "you can trust" is a soft claim. Fix: say what is checkable (every claim links to a log line). Paragraph of one sentence; end without period if kept as a subhead.
- Feature card bodies end with periods. H:76 "...quick summary.", H:78 "...source lines." Fix: no periods on one-line captions. H:77 has two sentences, keep periods or merge.
- Feature card titles are single verbs. H:76-78 Capture, Attach, Cite. OK, specific.
- Footer text is the same pitch again. L:71 "Line-addressable evidence and cited postmortems". Header tagline L:46 "Evidence-backed reviews". Three versions of the same claim (L:46, L:71, H:10). Fix: one tagline or none.
- Log-card caption uses a hyphen as separator. H:68 "L3 - 500s spike". Fix: en dash or colon, and match the row text.
- Log line mock says "L3" but the highlighted row is idx 2 (line 3). OK. Mock data is plausible.
- Back link wordy. N:56 "Back to all incidents". Fix: "Incidents".
- Intro paragraph with em dash. N:59-61 "Record the basics now — you can attach evidence right after." Fix: drop the em dash, drop the trailing period.
- Helper under title ends with period. N:79 "A short, scannable headline." Fix: "A short headline" or remove.
- Helper with em dash. N:105 "Optional — a few sentences of context." Fix: "Optional".
- Placeholder ends with period. N:103 "Short description of the incident." Fix: example text like the title placeholder, no period.
- Select empty option is lowercase. N:88 "unspecified". Fix: "Not set" or "Unspecified" (sentence case).
- Severity labels lowercase codes. N:9-13 `sev0` ... `sev4`, with "·" separator in hints N:9-10, 12 and plain hints N:11, 13. Fix: one hint format, no mixed separators. Codes may stay lowercase if they match the data.
- Option text uses an em dash. N:91 `{s.label} — {s.hint}`. Fix: colon or two columns (custom select).
- Loading label uses three dots. N:120 "Creating..." Fix: "Creating" or a spinner with fixed width, or single ellipsis character.
- Error fallback. N:40 "Failed to create incident". Fine, no period. Error box shows raw `error.message` N:110. Check wording at the API layer.
- Exclamation marks: none found in the 4 files. Hype words: none found. Greeting: none.
- Metadata. L:13-14 "Postmortem Agent" / "Evidence-backed incident postmortems". Same pitch again.
- Product name "Postmortem Agent". L:45, L:70, L:13. Do not rename.

## Components

- `.button-primary` G:59-61. `rounded-lg h-10 bg-slate-900 text-white shadow-sm transition hover:bg-slate-700 focus:ring-4`. New values: radius 8, no shadow, accent or off-white per direction, `transition-colors`, `focus-visible`.
- `.button-secondary` G:63-65. Same radius and shadow. New values: hairline border token, no shadow, surface-step hover.
- `.button-danger` G:67-69. Rose family. New values: toned red from the new ramp, hairline.
- `.card` and `.card-padded` G:71-77. `rounded-xl border-slate-200 bg-white shadow-sm`. New values: radius 12, hairline, surface step, no shadow. Padding 20 or 24 (G:76 `p-5`).
- `.badge` G:79-81. Full pill `rounded-full px-2.5 py-0.5 ring-1`. Used elsewhere (not in these 4 files). New values: radius 6 or quiet text, 4px steps. Need to check other screens.
- `.badge-dot` G:83-85. 6px dot. Keep as status dot (signature candidate), set size 8 or 6 deliberately.
- `.label` G:89-91. `font-semibold tracking-wide text-slate-600`. New values: 500, normal tracking, muted token. Comment above (G:87-88) mentions "Review Surface".
- Base `input, textarea, select` G:39-43. `rounded-lg shadow-sm transition`, blanket element selectors. New values: radius 8, no shadow, `transition-colors`, hairline border, height 36 or 40 in the steps.
- Focus. G:45-49. `ring-4 ring-indigo-500/15`. New values: 2px accent ring.
- File input. G:51-53. `file:bg-slate-900 file:rounded-md file:text-xs`. New values: match button radius (8), text-sm.
- Textarea. G:55-57. `min-h-[6rem]`. Fix: `min-h-24` (96).
- Scrollbar. G:93-111. Thumb `#e2e8f0` and `#cbd5e1` hardcoded, radius 999px. Fix: ramp tokens. Pill thumb is fine for scrollbars.
- Header nav links. L:50-61. Duplicate class strings, no active state, no focus-visible. Fix: one nav-link class, active step, focus ring.
- Logo mark and wordmark. L:25-48. See Surfaces. Two-line brand (name plus tagline).
- Log card as a "window". H:38-70. Fake window chrome, gutter, footer citation bar. Keep the content idea (it shows the real product), remove the chrome dots and glow. Candidate for the one bright moment.
- Radius mismatch between card and button. Cards `rounded-xl` (G:72), buttons `rounded-lg` (G:60), nav `rounded-md` (L:52), glow `rounded-2xl` (H:37). Fix: nested radius scale (controls 8, cards 12, panels 16).
- No focus-visible on back link or nav links. N:48-51, L:50-61. Fix: add.
- Layout: three equal feature cards. H:74-85 `grid sm:grid-cols-3`. Equal cards with the same shape read as template. Fix: vary, or a numbered list, or tie to the log card.
- Hero layout. H:6 `grid lg:grid-cols-[1.1fr_1fr]`. Already a split with a real product visual. Text side narrower than visual is fine, visual should get at least half. Keep split, but vertical centering is set (`lg:items-center`).
- Hero fill. H:5-6, L:66. Hero has no viewport-fill. Content is shorter than the screen, then the three cards. Check the empty band under the cards.
- Hero CTAs: one primary, one secondary. H:22-33. Correct count. Fix only style. The primary arrow icon is extra.
- Landing nav: logo, 2 links. L:49-62. No CTA button. Acceptable.
- Mobile. H:45 fixed `3rem_1fr` grid and `font-mono` lines wrap or overflow at narrow width (no `overflow-x-auto`). Check on 375px.

## Visuals

- Glow behind hero visual. H:37. See color.
- Fake window chrome. H:40-42.
- Product preview is real and relevant (log lines, cited line). H:38-70. Keep as the moment. Make it richer: real rendered citation link to a claim, not just a footer line.
- No decorative blobs, orbs, stock robots. No hero image. Landing has no scene, which is fine for an app.
- No generated image needed for N or the shell.

## Motion

- `transition` (generic, covers color, shadow, transform, filter, backdrop-filter) on: G:42 (inputs), G:60, 64, 68 (buttons), L:28 (logo tile), L:52, 58 (nav links). Fix: `transition-colors`, one duration (120 to 160ms), one ease-out.
- `group-hover:shadow` on logo tile. L:28. Fix: remove.
- No `animate-*` classes. No `hover:scale`. No `transition-all`. No parallax. No entrance animation.
- Link hover on N:50 has `hover:text-slate-900` and no transition. Fix: `transition-colors`.
- No `prefers-reduced-motion` handling anywhere in G. Fix: add once if any motion is added.
- Allowed addition: one fade and rise on the hero (optional).

## Template look

- Inter + slate-900 button + indigo accent + indigo-sky gradient on one word = the stock Tailwind SaaS landing. H:12-16, G:14, L:7.
- Headline could fit any "AI report" product by swapping the name. Needs the product's own nouns: incident, evidence line, claim, citation.
- Light theme only. G:6 `color-scheme: light`. No dark theme. The world (on-call, night shifts, terminals, instruments) points to a dark or warm-paper ramp. Direction call.
- `tailwind.config.ts` T:5-7 `extend: {}`. No tokens at all. Colors, radii, font, spacing steps are all stock. Fix: add ramp, accent, radius, font family, ease and duration tokens here and read them from CSS vars.

## Lists

### Arbitrary Tailwind values (all in the 5 files)
- G:56 `min-h-[6rem]`
- L:23 `supports-[backdrop-filter]:bg-white/60` (variant, not a size)
- L:46 `text-[11px]`
- H:6 `lg:grid-cols-[1.1fr_1fr]`
- H:45 `grid-cols-[3rem_1fr]`
- H:45 `text-[13px]`
- Non-4px scale utilities (not arbitrary but off grid): `py-3.5` L:24; `gap-2.5` L:25; `h-2.5 w-2.5` H:40-42; `py-2.5` H:39, 67; `px-2.5` G:80; `py-1.5` G:52, L:52, 58; `gap-1.5` G:60, 64, 68, 80, N:50; `space-y-1.5` N:71, 82, 97; `mt-1.5` H:82; `h-1.5 w-1.5` G:84, H:9; `py-0.5` G:80.

### Color families (count of class tokens, per file: G / L / H / N = total)
- slate: 23 / 13 / 17 / 10 = 63
- white (bg/text-white, with opacity): 2 (G:52 file:text-white, bg-white G:42 64 68 72 76 => 5) ... approx G 8 / L 4 / H 1 / N 0 = 13
- indigo: 2 / 0 / 3 / 0 = 5 (plus hex `#4f46e5`, `#4338ca`, `rgba(79,70,229)` G:14-16, 29)
- sky: 0 / 0 / 2 / 0 = 2 (plus `rgba(14,165,233)` G:30)
- rose: 5 / 0 / 3 / 3 = 11
- amber: H:41 = 1
- emerald: H:42 = 1
- Hex neutrals in CSS: G:7-13 (`#f7f8fa`, `#fff`, `#e5e7eb`, `#d4d4d8`, `#0f172a`, `#64748b`, `#94a3b8`), G:102, 108 (`#e2e8f0`, `#cbd5e1`).
- Counts are by class token, hand counted. Treat as approximate within about 2.

### Font weights
- 500 (`font-medium`): 11 uses (G:52, 60, 64, 68, 80; L:52, 58; H:8; N:72, 83, 98)
- 600 (`font-semibold`): 5 uses (G:90; L:45; H:12, 81; N:58)
- 400 default. No 700, 800, 900.

### Radii
- `rounded-lg` (8): G:42, 60, 64, 68; L:28; N:109 = 6
- `rounded-md` (6): G:52 (file:); L:52, 58 = 3
- `rounded-xl` (12): G:72, 76 = 2
- `rounded-2xl` (16): H:37 = 1
- `rounded-full`: G:80, 84; H:8, 9, 40, 41, 42 = 7
- `999px`: G:104 (scrollbar)
- Six distinct values: 6, 8, 12, 16, full, 999px. Nesting check: none nested in a way that matters except the card header strip in H:39 inside H:38 `rounded-xl overflow-hidden` (clipped, fine).

### Transitions and animations
- `transition` (bare): G:42, 60, 64, 68; L:28, 52, 58 = 7
- `group-hover:shadow`: L:28
- `hover:` color changes: G:52, 60, 64, 68; L:52, 58; N:50
- `animate-*`: none
- `backdrop-blur`: L:23. `blur-2xl`: H:37
- Duration/easing: none set (Tailwind default 150ms, ease cubic)
- No `hover:scale`, no `transition-all`

### Copy-rule breaks (user-visible strings)
- Exclamation marks: none
- Hype words: none
- Pill badge: H:10
- Trailing period on headline: H:15
- Trailing periods on short captions: H:76, 78; N:79, 103
- Vague or soft: H:19-20 ("you can trust"), H:13-16 headline
- Repeated pitch: L:14, L:46, L:71, H:10
- Em dashes in UI text: N:60, 91, 105
- Wordy back link: N:56
- Loading ellipsis: N:120
- Lowercase or mixed: N:88 "unspecified", N:9-13 mixed separators
- Hyphen as separator: H:68

## Five fixes to do first
1. Remove the gradient text (H:14), the blurred glow (H:37), the radial washes (G:28-31) and the pill badge (H:8-11).
2. Replace stock slate, indigo and Inter with a ramp, accent and font from the direction. Put them in tailwind.config.ts T:5-7 as tokens.
3. Remove `html { font-size: 103% }` (G:21-23) and put all spacing on the 4px grid (L:24, 25; H:39-42, 67, 82; G:52, 60, 64, 68, 80; N:71, 82, 97).
4. Rewrite `.button-*`, `.card*`, `.badge`, `.label`, inputs in G:39-91: no shadow, hairline border, `transition-colors`, `focus-visible` ring, one radius scale.
5. Fix copy: headline without period (H:15) and with the product's own nouns, one tagline instead of three, no em dashes, no trailing periods on short strings (N:59-61, 79, 103, 105).
