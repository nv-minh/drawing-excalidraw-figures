# Reviewing Rendered Figures

Open **both** `<name>-light.png` and `<name>-dark.png` and run three passes in order. Never stop after round 1 just because `ve.py` exited 0 (expect 2–4 rounds).

## Pass 1: Content, Reader & Structure (Most Important)

1. **Reader, terms & premises:** Read knowing *only* what the Step 1 reader knows. Every term on the term list is glossed, replaced, or on the "surely knows" list. Every Step 2 premise (rule of how a part normally works) is stated in body-size `ink` text or on the list. For newcomers (Explainer mode): starts from a familiar example/metaphor before mechanics.
2. **Retell test (30s):** With the source covered, write 2–3 sentences the reader gets from the image alone. If they miss the Step 1 sentence or say something false, change structure/type — do not nudge coordinates.
3. **Reading path (10s):** Clear start point (top-left or ①), numbered regions, every side panel linked by one dashed arrow, abstract categories given one concrete source example.
4. **Coverage:** Check off every actor, step, branch (`A1`, `A2` with exact source wording), and real value from Step 2.
5. **Drop-the-text & semantic shapes:** Mentally erase all text. Does the geometry still suggest the idea? In technical figures, can you distinguish DBs, caches, buckets, queues, streams, LBs/gateways, services/stacks, clients, monitors, AI, and extended infra families (`references/component-catalog.md`) by silhouette + logo badge?
6. **Evidence & hierarchy:** Real values (not `k → v` placeholders) or writer's own words/tension (rough ideas). Eye lands on the single main point first; delete any part you'd have to say "ignore".
7. **Four classic misreads to catch:**
   - Legend style reused for an unkeyed thing (e.g., solid arrow used for heat when solid = water).
   - Placeholder (`k → v`) where real data belongs.
   - Delta claim not measured against today's baseline on the figure.
   - Dropped reply whose value (`payUrl`) a later step consumes.
8. **Pointer accuracy:** Verify every `note` pointer lands on the exact cell, box, or edge it describes.

## Fresh-Eyes Review (Subagent / Stranger)

Once `ve.py` is clean and before polishing, give a **new** reviewer **ONLY** `-light.png`, the reader level, and the "surely knows" list — never the source text or your notes. (Background on why Part B catches hidden premise gaps: `docs/design-notes.md`.)

```text
You review one figure and have only the image at <absolute path to name-light.png>: read no other file and do not search for the subject.

Reader: <the reader from step 1, e.g. "a Java developer with little security background, at a team talk">.
The reader surely knows only this:
<the "surely knows" list from step 1, one item per line>

Part A, as the reader. You have not read any article about the subject.
1. Where did your eye start, and in what order did you read the parts?
2. In one or two sentences, what does this figure say?
3. Which words or marks did you not understand?
4. Which part seemed unrelated to the rest?

Part B, as yourself: someone who understands the subject.
The reader of Part A is played by you, who understands every word, so Part A cannot show what a real reader lacks. Find that another way: list what the figure takes for granted.
5. Walk the figure in reading order. At each step, write what the reader must already accept for the step to make sense: a term, a rule of how a part normally works, a relation between two things the figure names, a convention or a sign.
6. For each item, quote the words of the figure that state it, or write ASSUMED when the figure uses it without saying it.
7. For each ASSUMED item write ON LIST when it follows from what the reader surely knows, and NOT ON LIST otherwise. Do not excuse an item because the reader probably knows it: what is not on the list is NOT ON LIST.
8. For each NOT ON LIST item write BLOCKS when a step of the figure cannot be followed without it (a number that cannot be checked, a step whose reason is missing), and DETAIL when the figure still reads without it. After BLOCKS add FIGURE when a clearer word, label or arrow would close it, or AUTHOR when only the author can: a number, a reason or a name that the figure does not have.

Answer in <the figure's language>, briefly: the four answers of Part A; then for Part B one line per item (step, what it assumes, STATED with its quote or ASSUMED, ON LIST or NOT ON LIST, and BLOCKS FIGURE, BLOCKS AUTHOR or DETAIL); then the BLOCKS items in the order the reader meets them, each as one line of plain words that would close the gap.
```

**Acting on results:**
- **Part A misses the Step 1 sentence / wrong order:** fix structure, badges, or joining arrows; gloss/replace unknown words; join or drop unrelated parts.
- **Part B `BLOCKS FIGURE` items:** close all of them in one edit, each with one plain body-size line beside its step, or drop the non-essential step. **`BLOCKS AUTHOR` items:** ask the user for all of them in one message, or list them at hand-off; never invent an answer, and do not redraw for them. An item only a fact can close that the source does not state is `BLOCKS AUTHOR`, whatever the reviewer called it. Reserve `BLOCKS` for real domain gaps/unverifiable numbers; standard diagram conventions belong in `DETAIL`.
- **Splitting rule:** if round 2 still surfaces deeper `BLOCKS` layers ("the reason of the reason"), split into two figures rather than cramming tiny footnotes. For multi-figure decks, review all PNGs together in order and keep slide headers/accents/ranges consistent.
- After any structural edit, use a **new** reviewer.

## Pass 2: Visible Layout Errors

- Clipped, overflowing, or overlapping text; spelling mistakes; inconsistent font sizes (merge near-duplicates like 17 & 18).
- Arrows crossing boxes, text, axes, or other arrows; parallel arrows stacking on top of each other in narrow gaps (`ARROW_PARALLEL_OVERLAP`); short arrows hidden behind arrowheads; pointers landing near arrowheads.
- `cross`/`check` marks overlapping labels; misaligned siblings; lopsided whitespace.
- Smallest on-screen text `< 12px` (stack vertically or split rather than shrinking).

## Pass 3: Dark Theme & Tool Gate

- Every stroke, label, and `solid` fill reads cleanly in `-dark.png` (use `textColor: "ink"` on multi-line text inside accented boxes/spans and free text over fills; keep `table` borders `ink` and highlight via `fill`/`textColor`).
- Literal brightness items (`lit-dark`/`lit-light`) did not invert.
- Embedded brand logo badges (`lit-light` pills) stay crisp, clear of text, and dim properly in `group(dim: true)` / `extends`.
- Zero `✗` errors; every `•` nudge fixed or explicitly justified (check `--strict` when aiming for zero warnings).

## When to Stop

Stop when: (1) the image retells the Step 1 sentence without a caption and has zero open `BLOCKS FIGURE` items (`BLOCKS AUTHOR` items are listed in hand-off), (2) zero Pass 2/3 defects remain, and (3) you can hand it over with no "except this bit".

## Quick Symptom → Fix Table

| Symptom | Fix |
|---|---|
| Generic boxes + arrows for a mechanism | Switch figure type (`SKILL.md` Step 3) |
| DB/cache/queue/LB/S3 look identical | Use `{"t":"node","preset":"..."}` or semantic macros (`ve.py --presets`) |
| Tiny text (`< 12px`) or >1 screen tall | Stack vertically, drop noise, split into 2 figures, or use `--target` |
| Every box filled / color noise | `minimal`: strip all fills, keep max 3 semantic accents. `hatch`/`colorful`: give every block a `category` so one hue means one thing |
| Unclear delta in series | Use `extends` (`l4` new, base auto-dimmed `muted`) |
| Distorted diamond / ellipse | Set `w` and `h` to `~2 ×` text dimensions |
| Arrow label clips boxes/head | Widen gap, shorten label, float with `labelDy`/`labelDx`, or use `pill`/`note` |
| Misaligned axis ticks | Set `gap` = exact unit cell/bar width |
| Winding or overlapping parallel arrows | Widen block spacing (`rankGap`/`nodeGap`/`gap`), reorder shapes closer, add `shift`, or use `route: "astar"` / `route: "auto"`, `elbow: true`, `fanout`/`fanin`, or `jumps: true` |
| Facts right, reader still lost | Add Step 1 glosses, Step 2 normal-case premises, ① ② ③ badges, dashed pointers; run Fresh-eyes Part B |
| Security diagram reads as how-to | Cut to mechanism + defence only (`SKILL.md` Security) |
