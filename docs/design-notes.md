# Design Notes, Benchmark Logs & Extended Recipes

Historical trial logs, empirical rationale, renderer internals, and deep specialized figure recipes moved out of `SKILL.md` and `references/*.md` so routine diagramming sessions stay compact.

---

## 1. Origin of the Premises & Fresh-Eyes Part B Rules (Java4Shell, 2026-11-25)

A figure can be factually true in every detail and still teach nothing when it leans on unstated premises.

- **Trigger:** A Java developer read four Java4Shell slides where every low-level term (`intrinsic`, `heap`, `mask`) was glossed and five fresh-eyes rounds had returned OK, yet reported: *"looking at the figure I do not understand; it lacks information; I had to go and read up on JDK vs Base64 vs padding"*.
- **Reproduction:** Three fresh reviewers answered the original 4-question prompt (verdicts: OK, OK, CHƯA OK). None named the missing facts; one even wrote *"I do not understand why it comes to 50 bytes"* and still concluded OK.
- **Root causes:**
  1. **Words vs. premises:** Term lists catch unknown vocabulary, not unstated rules of how a familiar black-box component works (`4 Base64 characters carry 3 bytes`, `=` is padding, the JDK allocates the output array before decoding).
  2. **Model reviewer blind spot:** A model reviewer already knows every concept, so asked "what did you not understand?" it answers "nothing".
- **Fix that worked:**
  - Step 1 requires listing what the reader *surely knows*, with the explicit rule: **having used a library/runtime/protocol is not knowing how it works inside**.
  - Step 2 adds a **Premises** checklist: any normal-case rule not on the "surely knows" list goes on the figure in body-size `ink` text, and normal behaviour appears before the fault.
  - Fresh eyes adds **Part B**: the reviewer walks the figure in reading order, lists every assumption (`STATED`/`ASSUMED` → `ON LIST`/`NOT ON LIST` → `BLOCKS`/`DETAIL`), and stops only when zero `BLOCKS` items remain.
  - Testing Part B on the old Java4Shell figure immediately caught the 2 `BLOCKS` items (Base64 decoding rule, CPU condition) on round 1. Five iterative rounds on a single figure went `4 → 2 → 1 → 2 → 2` deeper `BLOCKS` items and pushed answers into tiny text, proving the rule: **if round 2 still surfaces deeper `BLOCKS` layers, split into two figures** (effect + normal case first; deep mechanism second).
  - `BLOCKS` now names who can close the item: `BLOCKS FIGURE` (a clearer word, label or arrow) is fixed in one edit; `BLOCKS AUTHOR` (a number, a reason or a name only the author has) is asked or listed at hand-off. In a trial run on a five-line note, all 5 `BLOCKS` items were facts only the author had, and nothing in the answer format said so.
  - Running Part B across a 5-slide deck also caught cross-slide contradictions (a footer citing JDK 17 vs. another slide claiming older JDKs were unaffected).

---

## 2. Four-Model Benchmark Trials (2026-11-17)

**Setup:** 8 technical tasks (sequence, swimlane, state, ER, system design, byte cells, threshold, timeline), each drawn once by Sonnet 5.5, Opus 5.5, Fable 5.2, and GLM 5.3 with zero hand edits. Every run passed `ve.py` cleanly, proving `✓` alone does not separate strong figures from mediocre ones.

| Metric | Sonnet 5.5 | Opus 5.5 | Fable 5.2 | GLM 5.3 |
|---|---:|---:|---:|---:|
| Mean time per figure | 76s | 132s | 114s | not comparable* |
| Mean tokens | 105k | 112k | 109k | not comparable* |
| Mean render rounds | 2.5 | 3.5 | 2.6 | 3.9 |
| Mean smallest text | 13.1px | 13.1px | 12.7px | 13.6px |
| Mean width (units) | — | — | — | 699 |

*\*GLM 5.3 ran in a separate interrupted session via a vision tool; only render round counts are directly comparable.*

### Observed per-model habits

- **Opus 5.5:** Strongest at annotating *why* (4-byte alignment rulers, rich `cells`/`code`/time-plot evidence, catches semantic slips by eye). Costs: adds unrequested actors/replies, stacks branches vertically too tall (1,117u KYC swimlane), spends 5–6 rounds nudging free labels instead of restructuring, occasionally styles containers (`alt` frame in `node`).
- **Sonnet 5.5:** Fastest (76s), compact, picks templates cleanly, does not invent actors. Costs: stops at "correct" without reasons or config names, drops time axes for simpler bar charts, uses `err` for emphasis, sometimes skips final `-dark.png` check.
- **Fable 5.2:** Best balance of compact + rich, explicit assumptions, countable bars (14 connection bars), dashed intermediate flags (`cancel_at_period_end`). Costs: runs slightly wide (805–820u), packs >80 elements into dense figures, once handed off a known flaw ("two arrows cross plot axis, kept").
- **GLM 5.3:** Preserves source dimensions and verbatim settings, restructures layouts rather than nudging coordinates, fixes every flaw it notices. Costs: initially oversized notes/diamonds and converged arrows onto one edge point without `toAt`.

### Rough ideas & non-technical batch (2026-11-17)

Four non-technical briefs (coffee-shop pricing pitch, natural selection / peppered moths, 2 a.m. startup note, expense approval) drawn once each by Sonnet 5.5 and Opus 5.5:
- Writing **"This idea really says that ..."** kept every run focused on one core tension.
- Writer's own verbs on arrows (`kéo tới`, `thành khách quen`) read better than `+`/`-` signs on narrative pitches; countable moth grids (1/10 → 2/10 → 4/10 → 50-moth 98% grid) showed ratio change without any individual moth changing colour.
- **Bug exposed & fixed:** Both moth runs drew dark moths and sooty tree trunks in `ink`, which inverted to light in dark mode. This motivated adding non-inverting literal tokens `lit-dark` (`#24272D`) and `lit-light` (`#F4EFE4`).

---

## 3. Thirteen-Strategy Gallery & Autonomous Loop Logs (2026-11-24 – 2026-11-27)

- **13-strategy gallery (`docs/images/chien-luoc/`):** Every strategy got a brief and 3–5 blind fresh-eyes rounds (new reviewer per round seeing only `-light.png` + reader level). Round 1 passed 9/13; specialist reviewers caught domain errors without reading the brief (TCP Reno `cwnd`/`ssthresh` at RTO expiry, OAuth `state`/`S256`, `DEFERRABLE`). Re-review is required after *any* structural polish (an extra branch broke an already-OK `process-flow` in round 4).
- **Held-out test (13 new briefs, 1 pass, no fresh eyes):** Passed 8/13 under the strict gallery prompt (13/13 under a softer prompt — confirming reviewer prompts must stay fixed when comparing runs). The 5 failures produced the **four misreads** in `references/review.md` plus a tone rule for `life-problem` (name behaviours, not blaming people).
- **2026-11-27 engine & 3-eval blind loop (`mat-khau-salt`, `oom-killer-137`, `kafka-lag-partition`):**
  - Closed `--source` false positives on `cells` ruler indices, strictly intermediate axis/plot ticks, 0-based bar endpoints `N-1` when `N` is in source, and intermediate values of contiguous ranges.
  - Added Lint 2f (pointer arrows brushing another arrow's arrowhead), `fromAt`/`toAt` without side, parallel-side `hv`/`vh` border-sliding, centred label clipping its own arrowhead, arrowhead wing grazing (`±8.5u`), WCAG `< 3.0:1` free-text contrast over fills, and untranslated Vietnamese diacritics in `--lang`.
  - FreeType 1× DPR monospace hinting on Linux expands IBM Plex Mono ~5% wider than logical `0.60em`, so `m_code` auto-width uses `1.24× + 36` and mono `m_card` uses `1.24× + 34`.
  - `m_stack` preserves front-box `(x, y, w, h)` anchor while clearing offset back layers on `right`/`top` via `padR`/`padT`.

---

## 4. Renderer Internals & Visual Engineering Rationales

- **Arrow label `<mask>` uses `<path>`, never `<rect>`:** Automated contrast checkers inspect `<rect>` elements as possible backgrounds, which previously failed dark-mode text under labelled arrows at ~1.2:1.
- **Unwrapping `<g transform="translate(..)">` & `code` `<rect>` backing:** `getBBox()` operates in local coordinates; moving unrotated translates onto `<text x y>` and placing an inset `--pre-bg` `<rect>` under each `code` block ensures accurate contrast measurement against dark code backgrounds.
- **Nunito digits inside Patrick Hand text:** Patrick Hand's `9` and small numerals misread at 8–14px (`4096` reads `40%`). `ve.py` automatically splits every non-mono text containing digits into `<tspan>` runs where digit runs render in `Nunito` (`font-weight="600" font-size="0.92em"`) and prose stays in Patrick Hand.
- **Fill-tint text contrast (`TINT_TEXT_MIN = 3.5:1`):** Solid accent fills (`fill-l4`, `fill-err`, `fill-warn`, etc.) automatically switch same-token label text to `ink` so both light and dark themes remain legible above WCAG thresholds; strokes retain the accent token.
- **Narrow `hachure` visibility:** Excalidraw spaces hachure lines 8 units apart in pale fill tints, which makes narrow cells (`< 30u` short side) or `soft` fills look empty. `ve.py` maps `soft` hachure to `line` and adds a 55%-opacity saturated under-layer at 6-unit spacing on empty narrow cells.
- **Vector icon bounds:** Excalidraw libraries often include invisible click-hitbox rectangles and leftward line vectors. `ve.py` strips hitboxes and measures true drawn stroke bounds so `{"t":"icon"}` scales accurately and centres its below-label.

---

## 5. Source Research Measurements & Conflict Resolutions

### Corpus Measurements
Measured on 438 Hello Interview figures:
- Width: median 1,106u, P90 1,938u; median W:H ratio 2.0 (too wide for a 666px article column — hence our ~800u guideline).
- Text lines/figure: median 17, P90 40; words/line: median 2, P90 3.
- Font sizes: 20 (74%), 16 (18%), 28/36 for titles. Stroke weight: 2 (67%), 1 (27%).
- Colors/figure: median 1, P90 4. Dashed lines present in 141/439 figures.
- Measured on 158 `.excalidraw` files from 5 authors: bound arrows at both ends 24–83% (3 authors >75%), elbow arrows <2%, bound arrow labels 0–30%.

### Where Sources Conflict & What This Skill Chooses

| Question | Conflicting sources | Skill choice & reason |
|---|---|---|
| Data store & infra shapes | Hello Interview uses circles; others use cylinders | **20 semantic shape families + brand logos** (`db` 3-disc cylinder, `cache`, `bucket`, `queue`, `pipe`, `gateway`, etc.) so architectures scan in 2s with text erased |
| Stroke roughness | coleam00 uses `roughness 0`; most real scenes use `1` | **`sketch` (`rough: 1`) default**, plus opt-in `--style clean` (`rough: 0` + Nunito) and `--style blueprint` for slides/RFCs |
| Double-headed arrows | Hello Interview uses them; handbook-hld flags them | **One arrowhead per direction** (use `pair` for request/reply) so direction and payload stay explicit |
| Arrow labels | handbook-hld: always; algomaster: when unclear | **Always when multiple arrows link two shapes**, and always in `knowledge-summary`/`life-problem`/`idea` |
| Detail level | coleam00: real code/JSON; algomaster: strip everything | **By purpose**: conceptual figures stay stripped; technical figures carry real values/commands |
| Color budget | karanpratapsingh: color per service; Hello Interview: near B&W | **Max 3 accents, 1 meaning each** (`ink` default); decorative color carries no signal. In `hatch` and `colorful` **one hue per role**, so the color itself is the signal |
| Progressive deltas | Hello Interview: unmarked; Everoot: colored new items | **`extends` auto-dims base to `muted`**, marks new items `l4` |

---

## 6. Extended Specialized Figure Recipes

Distilled patterns from complex real-world engineering diagrams (referenced concisely from `references/figure-types.md`):

### Anatomy Variants
- **Shared-memory ownership (SPSC ring buffer):** Place one owner bar above and one below the untitled shared `frame` so writes (solid, owner's accent) and reads (dashed) stay strictly vertical without crossing. Put slot numbers inside cells; label frame in a gap.
- **Paged trees (B-Tree vs B+Tree):** Fixed-width `cells` strip per page so fanout is visually countable (`l4` hachure cells for inline values crowding out keys). Stack the two trees at the same root `x`. For leaf sibling links, use two opposite arrows at 1/3 and 2/3 height (min 35u gap).
- **Cluster slots (Flink task slots / K8s pods per node):** Coordinator frame on top (`stack` operators), untitled worker frames below (labels at bottom edge) holding a 2×2 grid of sharp boxes (`l4` used with hachure subtasks vs dashed `muted` `rảnh`). Start units 40u below worker frame top to clear incoming arrowheads.
- **Listing snapshot (what `KEYS`/`ls` returns vs hides):** Stack solid `muted` frame (present items) over dashed `muted` frame (missing/ghost items with reasons under a `span` and an `err` consequence).

### Byte-Cell & Data-Structure Variants
- **Cursor/pass walker (`SCAN`, `XAUTOCLAIM`):** Stacked `cells` strips at identical `x`/`widths`; full `mono` command + `l4` `badge` between strips; vertical `l4` arrow connecting returned cursor slot from pass `k` to `k+1`.
- **Cleaned dedup window (inbox/seen-id):** Two side-by-side columns with identical `cw`; cleaned slots dashed `muted` with `span` naming TTL/cleanup; late duplicate arrow stops on kept cell (left) vs shoots straight through empty slot to `err` verdict (right).
- **Distributed top-N cut (`shard_size`):** Split each shard row into TWO `cells` strips separated by ≥30u gap with a dashed `l4` vertical cut line in the gap; coordinator merge `table` below with `err` dashed `-` cells aligned by partition column.
- **Sparse index lookup (Kafka `.index` → `.log`, SSTable):** Stack dense index strip over byte-proportional data strip; fan `points` arrows to block starts (`l4` for matched entry, `muted` others); `span` beneath subtracts positions to show index interval. Put step headings left of the data strip, clear of the arrow fan.

### Timeline & Concurrency Variants
- **Race / two orderings (subscribe-then-read vs read-then-subscribe):** Stacked blocks with identical step `x`; shared dashed `l4` vertical guide marks the concurrent event falling in the `span` gap; `cross`/`check` on the guide + resulting client `cells` strip under each block. For one-shot watches (ZooKeeper), add a thin armed-interval lane (`weight: 4` `l4`).
- **Dual failure detectors (heartbeat vs poll timeout):** Stacked blocks on one axis; periodic signals drawn as a script-generated `line` comb (for 100+ pulses, one `sharp` pulsing polyline `(x, base)→(x, top)→(x, base)`); dashed `err` deadline + detection delay `span`.
- **Data-driven clock / watermark:** Arrival rows top-to-bottom on data-time `x`; `l4` staircase `line` advances rightward so late events visually fall left of the staircase; state band (Open/Grace/Closed) above with vertical guides.
- **Lock duration across RTTs:** App lane over DB lane; statements as V-shaped `points` arrow pairs to DB and back; `sharp` `l4` lock box on DB lane + `span` below; 16u `diamond` marks where check runs (`node` inside lock, `err` outside).
- **Check-then-pay vs hold-then-pay:** Party lanes over a bottom `cells` strip for the contested DB row whose cell widths shift at the exact write timestamp.
- **Sticky queue after worker death:** Shared top block (dead worker `cross` + durable server), then one block per timeout value showing a box staircase (dead queue `warn` → shared queue → new worker `node`).
- **Copy staleness (TTL vs invalidate vs lost invalidation):** Source version `cells` strip on top; stacked approach blocks below with `err` hachure stale regions and a vertical read-comb above each copy (`muted` fresh, `err` stale, taller `ink` reload miss).

### Before/After & Two-Views Variants
- **Query plan rewrite (predicate pushdown):** Absolute coordinates with shared level `y`; arrows point up from leaves to root; `weight: 4` for millions of rows vs `2` for thousands; dashed `muted` ghost box at old Filter position with dashed `l4` arrow to pushed-down leaf.
- **App check vs schema constraint:** Stack horizontally full-width before/after halves; multiple entry boxes → table rows (`err` bad rows) vs tall `node` constraint bar blocking all paths with error code (`23503`) and dashed empty rows.
- **Coarse-key upsert merge:** Before table drawn as `dir: "col"` `cells` with `widths` = merged rows × source `ch` so horizontal arrows show N→1 collapse without diagonal crowding.
- **Shared-pool stampede / victim:** Sources left → `cells` queue (`err` victim at tail, `warn` duplicates ahead) → `grid` pool (countable slots) → after half coalesces requests so victim lands on free slot.
- **Paired ladders (CPU memory model ↔ distributed consistency):** Align rungs by row, join with dashed `l4` double-headed arrows stating the shared property; one vertical `muted` arrow along the side for direction.
- **O2N vs N2O version chains:** Stacked engine frames with shared item columns; `t_ctid` rightward vs `roll_ptr` leftward; vertical `cells` per tuple; `hot` arrow shows walk cost.
- **Multi-numbering & collation sort orders:** Single `table` with one column per numbering + outer/inner `sharp` `[` brackets for off-by-one bounds; or side-by-side vertical `cells` strips for collation vs byte order.

### Rare Systems & Process Patterns
- **Saga backwards compensation:** Two rows (forward steps top, compensations below); `cross` on failed step → dashed `err` arrow to previous compensation → right-to-left `l4` arrows with `badge`s; dashed `warn` vertical pivot line splits compensable vs non-compensable steps.
- **Where state / atomic boundary lives (option comparison):** Stack full-width identical-slot bands; accent only the moving component or atomic `l4` frame; end each band with `✓`/`✗` outcome.
- **Key partitioning skew:** Mixed input `cells` → hash box → per-target `table` columns → per-target `cells` strips (length = load) + dashed `muted` idle target (`0`).
- **Promotion pipeline (`sha256` immutability):** Vertical spine so width stays <800u; repeat invariant digest `l4` on every promotion arrow; dashed `err` bypass shows forbidden rebuild.
- **Dual-trigger buffer flush (size OR time):** Side-by-side equal-length `cells` strips (full vs partly full) converging to one vertical flush spine instead of a wide Mermaid loop.
- **Chandy-Lamport checkpoint barrier:** Freeze one moment with two inputs carrying `cells` records and a `weight: 5` `l4` vertical barrier line; snapshot assembly `table` underneath.
- **Unrolled retry loop & quadratic optimistic contention:** Unroll retries into one row per attempt (or round × client triangle grid for CAS/WATCH contention) so count and quadratic growth are seen directly.
