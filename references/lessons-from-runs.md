# Empirical Rules & Pre-Render Checklist

Distilled from multi-model benchmark runs, blind fresh-eyes reviews, and real-world evals. Full 4-model trial logs, per-model habits, and historical journals live in `docs/design-notes.md`.

## 9-Line Pre-Render Checklist (30 seconds, saves 1–2 rounds)

1. Every arrow carries a real fact; drop replies that repeat an `alt` or request label.
2. No unrequested actors unless a named step needs a receiver (and list assumptions in hand-off).
3. Tallest column ≤ 7 rows (otherwise use 2 columns in a lane or split into 2 figures).
4. Each decision diamond: one outgoing edge per side (`left`/`bottom`/`right`), targets placed on those sides.
5. Content spans ≤ 700 units (for the default 666px article column): wider, and the size-13 line under a tile's name drops below 12px.
6. Free labels sit on straight segments, ≥12u clear of frames, lifelines, and axes.
7. ≤3 accents and `muted` frames, or one hue per category (`hatch`/`colorful`); `err` only on what is broken/failed.
8. Every term and premise is explained in plain words, replaced, or on the reader's "surely knows" list.
9. Multi-region figures are numbered ① ② ③ in story order; every side panel joins its subject with one dashed line.

## 25 Actionable Rules

### Choosing & Grounding Content
1. **Keep the source's dimension:** a time-bound incident needs a time axis, never just three static bars.
2. **Draw countable things countably:** 14 thin bars ("10 hold, 4 wait") beat two boxes labelled `10` and `4`; state the scale when grouping (`mỗi thanh = 50`).
3. **Write the reason beside the thing:** padding cells say *why* (`để b vào offset 4`), not just `đệm 3`.
4. **Copy real settings verbatim:** `connectionTimeoutMillis = 2000`, `SET lock NX EX 5`, `max_connections = 200`.
5. **A flag is not a state:** draw `cancel_at_period_end` as a dashed intermediate box or edge note, never a solid state.
6. **Show missing relations explicitly** when teaching *why* a structure exists (e.g., dashed `muted` N:N line beside a join table, with legend).
7. **Never invent actors, messages, or measurements:** illustrative schema rows are fine if declared in hand-off; derived numbers must show their arithmetic (`20 + 1`, `111 - 49 = 62`).
8. **Skip empty replies** (keep a reply only when a later step uses its returned value, e.g., `payUrl`).
9. **Keep the source's branch wording:** `"thành công"` / `"hết 3 lần"`, not generic `"OK"` / `"lỗi"`.
10. **Rough ideas & newcomers:** keep the writer's own verbs on narrative arrows; keep glosses jargon-free (don't explain one jargon term using another).

### Color & Dark Mode
11. **`err` means broken — nothing else:** warning notes are `warn`, neutral terminal states are `ink`, merely larger options are `ink`/`l4`.
12. **Do not tint container frames with semantic outcomes:** keep `alt`/`opt`/group frames `muted` and color the messages inside. (In `hatch`/`colorful` a zone's hue only tells zones apart.)
13. **One accent for the subject under discussion** (`l4` on the join table, the `DEL` path, or the newly added cache).
14. **Use `lit-dark`/`lit-light` for literal physical brightness** (dark moths, night sky, white paper) so dark mode never inverts the lesson.
15. **Keep multi-line body prose and table borders clean:** use `textColor: "ink"` inside accented boxes/spans and over solid fills; highlight `table` cells with `fill`/`textColor` (never colored borders).

### Geometry & Layout
16. **No diagonal edges in swimlanes and no edges starting inside a diamond:** give diamonds `w ≈ 2 × text width` and route cleanly per side (or use `autoRoute: true` / `elbow: true`).
17. **Use two columns inside one lane** rather than letting a diagram exceed one screen tall.
18. **Keep labels off borders, lifelines, axes, and arrowheads:** sequence messages crossing multiple lifelines sit in the first gap; short labels fit one gap.
19. **Enter `db`/`gateway`/`rack`/`person` from top or sides** when they have a below-label so arrows never strike the text.
20. **Plan width for the reported size (≤720u)** and keep ≥45u between a `note` and its target, ≥48–60u between stacked or adjacent blocks when connectors pass between them (`rankGap >= 112`, `nodeGap >= 60`, relative `gap >= 64–80`), `weight: 2` on short arrows, and stop plot thresholds at `x + w`.
21. **Separate converging ports & parallel channels** with `fromAt`/`toAt` (always paired with `fromSide`/`toSide`), `shift`, `route: "astar"`, or `autoSpread` / `fanin` / `fanout` so concurrent lines never stack on top of each other.

### Iteration & Stopping
22. **Round 1 is always a draft** even when `ve.py` is silent — inspect both `-light.png` and `-dark.png` after the *final* render.
23. **If round 3 still nudges labels, change the structure** (split lanes, move details to `steps`, or split into two figures).
24. **Never hand off a flaw you can name,** and re-run fresh-eyes review after any structural change.
25. **Every success path in a process flow terminates at an `end` node,** and causal verification flows branch *down* from the check command into its outcomes.
