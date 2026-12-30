# Redesign brief for implementers

Read this file first. Then read the audit files that your task names.

## Direction
- Product: a workspace where on-call engineers turn incident evidence into a postmortem. Every claim cites a source line.
- Character: forensic, exact, unhurried.
- World: a case file on the reviewer's desk. Ruled paper, line-numbered printouts, an ink pen that marks the one line that proves a claim.
- Moments: (1) the cited log line, marked in ink in a line-numbered printout; (2) the postmortem claim that carries its citation keycaps.
- Signature: the citation keycap (`.cite`), a small mono `L12` tag in ink. Use it only where a claim points at evidence lines.

## Foundation (already done, do not edit these files)
- `frontend/tailwind.config.ts`: adds the `ink` color ramp (50 to 900, accent is `ink-600` #2f4ea3), `font-sans` (IBM Plex Sans), `font-mono` (IBM Plex Mono), `font-display` (Newsreader), and a default easing.
- `frontend/src/app/globals.css`: read it. Shared classes: `button-primary`, `button-secondary`, `button-danger` (h-9, rounded-lg), `card`, `card-padded` (rounded-xl), `badge` (a small tag, radius 5px, h-5), `badge-dot`, `label` (text-xs, medium, stone-500, no tracking), `page-title` (serif, for the one h1 per page), `section-title`, `meta` (mono xs stone-500 tabular), `cite` (the signature keycap), `line-cited` (an ink rule and an ink wash for a cited line), `link`.
- `frontend/src/app/layout.tsx` and `frontend/src/app/_components/AppNav.tsx`: the app shell (sidebar on desktop, top bar on mobile).
- A codemod already replaced every `slate-` with `stone-` and every `indigo-` with `ink-`.
- If you need a new shared class, do not edit globals.css. Use Tailwind utilities, and name the class you would add in your final report.

## Rules
1. Color
   - Neutrals: `stone` only. Text roles: `text-stone-900` primary, `text-stone-600` secondary, `text-stone-500` muted (meta and captions only).
   - Accent: `ink` only, and rarely: primary selection, links, focus, citations, the one figure that matters.
   - Semantic colors carry meaning only. `red` for errors, rejected, disputed, and sev0/sev1. `amber` for warnings and attention. `emerald` for verified, accepted, and passing. Replace `rose-` with `red-`. Use the -50 background, the -200 ring or border, and the -700 text.
   - `violet` and `sky` have no meaning. Remove them. "Superseded" becomes neutral stone. A supersede or reinterpretation chain uses `ink`.
   - Remove tinted panel backgrounds with opacity (like `bg-emerald-50/30`). A panel is white or `bg-stone-50`. Show state with a dot, a 2px left rule, or a tag, not by tinting the whole panel.
   - No gradients, no glows, no colored shadows. Replace `shadow-sm` with nothing, or with `shadow-[0_1px_2px_rgba(28,25,23,0.04)]` for a floating item.
2. Badges and tags
   - Fewer tags. A count is mono text (`meta`), not a tag. A status is a `badge-dot` plus text, or one quiet `badge`.
   - At most 2 tags in one row. Keep a tag only if it carries a state the user acts on.
3. Type
   - Weights 400 and 500. Use 600 only for rare emphasis. No `font-bold`, no `tracking-wide`, no `uppercase` labels, no `italic`.
   - The page h1 uses `page-title`. Section headings use `section-title` or `text-sm font-medium text-stone-900`.
   - Ids, hashes, line numbers, counts, timestamps, scores: `font-mono tabular-nums`. One number format per screen (`3 / 5`, with spaces, everywhere).
4. Spacing: 4px grid. Replace half steps (`gap-1.5`, `py-2.5`, `mt-0.5`, `space-y-1.5`) with full steps where the change does not break alignment. Equal things get equal padding. Card padding 20 (`p-5`). Card headers `px-5 py-3` everywhere.
5. Icons: one set (lucide style, inline SVG), 16px, `strokeWidth` 1.5, color `text-stone-400` or `text-stone-500`. Replace text glyphs `✓ ✗ ▸ ↳` with SVG icons or remove them. Keep any glyph that a test asserts.
6. Copy
   - No exclamation marks. No trailing period on labels, buttons, tags, or headings. Paragraphs keep their periods.
   - Use `…` (one character) for every ellipsis.
   - Remove em-dashes from UI copy that you write or change. Use a period, a colon, or a comma. EXCEPTION: keep every string a test asserts, even with an em-dash.
   - Sentence case. Remove filler eyebrows (like "Workspace", "Demo", "Internal · demo fixtures"). Do not show internal slice or milestone labels.
   - Do not invent facts, numbers, or features.
7. Motion: `transition-colors` (or a named property list), never `transition` or `transition-all`. Remove `animate-pulse` from things that are not live. A skeleton loader can stay static (`bg-stone-100`). Keep `animate-spin` only on a real in-progress spinner. No `hover:scale`.
8. Radius: controls `rounded-lg`, cards `rounded-xl`, nested items `rounded-md` or `rounded-lg`. Tags use `badge`. No `rounded-full` except dots and avatars.

## Hard constraints
- Do not change behavior, data flow, hooks, API calls, state, or props. Change only markup classes, small markup structure, and copy.
- Keep every string, role, aria-label, and DOM-order rule that the audit files list as a Playwright dependency. Grep `frontend/e2e/*.spec.ts` before you change any visible string.
- `frontend/e2e/incidents.spec.ts:81-82` asserts the classes `bg-amber-100` (the cited row header) and `bg-amber-50` (the cited cell). Keep those two classes on those elements. You may add `line-cited` or other classes next to them.
- Light theme only. Do not add dark mode.
- Edit only the files your task names. Another agent edits the other files at the same time.
- Do not run `npm run build` or `next build`. A dev server uses `frontend/.next`. Run `npm --prefix D:/postmortem/frontend run typecheck` when you finish, and fix every error you caused.
- Do not commit.

## Final report (15 lines or fewer)
- What changed, per pass, in short lines.
- Each Playwright string you kept on purpose.
- Any shared class you want added to globals.css.
- The typecheck result.
