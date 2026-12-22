# Visual Language: Shapes, Color, Layout, Arrows, Text

Contents: [Shape vocabulary](#shape-vocabulary) · [Color and palettes](#color-and-palettes) · [Layout](#layout) · [Arrows and labels](#arrows-and-labels) · [Guiding the eye](#guiding-the-eye) · [Text and detail](#text-and-detail) · [Default constraints](#default-constraints)

## Shape Vocabulary

Keep to **≤ ~6 distinct shape families per figure**, each with one consistent meaning (never overload diamonds or generic boxes across different roles).

| Role / Concept | Macro / Preset | Visual Cue |
|---|---|---|
| Named technology (fastest) | `node` + `preset` (`postgres`, `redis`, `kafka`, `aws-lambda`, `ai-agent`, `mcp-server`, ...) | Auto-selects from **21 shape families / 414 presets / 22 domains** (incl. **132 AWS/GCP/Azure** + **24 AI/Agentic & Hardware**) + **294 offline brand logos** (`references/component-catalog.md`) |
| Native AWS / GCP / Azure cloud service | `cloudsvc` or `node` (`aws-*`, `gcp-*`, `azure-*`) + `variant` (`silhouette`/`tile`/`card`/`badge`/`iso`) | Distinct provider idioms + rich `card` anatomy (`metrics`, `tech`, `statusDot`, `ribbon`, `replicas`, `ports`) |
| Geometric, 2.5D & v7 technical macros | `hexagon`..`banner`, `isostack`, `isoscene`, `actor`, `comparison`, `context_window`, `packet`, `radar`, `datastruct` | True 2:1 dimetric 2.5D multi-tier scenes (`isoscene`), token budgets, binary bit headers, Tech Radar, B+Tree/LSM data structures |
| Compute / API / Worker / Serverless / Container | `service` (`api` `fn` `worker` `cron` `container` `cdc` `lock` `vault` `etl` `tool`) + `icon` | Rounded box, chamfered octagon (`fn`), chevron (`etl`), role glyph + logo |
| Replicated instances (`×N`) | `stack` (or `service` `replicas: N`) | Offset layered stack instead of repeating boxes |
| Persistent database / store | `db` (`sql` `doc` `kv` `col` `search` `graph` `ts` `vector` `disk`) | 3-disc cylinder (`sql`) or cylinder + specialized internal mark |
| In-memory cache | `cache` | Layered RAM slab + lightning bolt (distinct from disk `db`) |
| Object / blob storage | `bucket` | Tapered trapezoid bucket |
| Queue / Pub-Sub / DLQ | `queue` (`fifo` `pubsub` `dlq`) | Open-ended horizontal EIP channel + message slots |
| Partitioned event stream | `pipe` (`segments`) | Lying partitioned cylinder (flow vs standing store) |
| Edge / LB / Gateway / WAF / DNS / Mesh / Auth | `gateway` (`lb` `gateway` `waf` `dns` `mesh` `ratelimit` `breaker` `auth`) | Hexagon LB, portal gate, shield crest, globe, throttle bars, switch |
| Client UI / device | `window` (`browser` `mobile` `terminal` `iot`) | 3-dot browser, phone bezel, `>_` CLI, 12-pin IoT chip |
| Human | `person` or `user` icon | Stick figure |
| External SaaS / CDN | `cloud` (`dashed` when external; `kind: "cdn"` for PoPs) | Cloud silhouette |
| Observability / AI | `monitor` (`metrics` `logs` `trace` `alert`) · `ai` (`llm` `agent` `embed` `guardrail`) | Telemetry screen · sparkle/agent/vector/shield card |
| Extended infra | `rack` · `net` · `eip` · `repo` · `lake` · `ledger` · `cluster` · `bus` | Hardware/GPU, L2/L3 net, EIP, DevOps, lakehouse/BI, WAL/ledger, CNCF, realtime bus |
| Boundary / VPC / Subnet / Perimeter | `frame` (`zone`, `contains`, `sub`) · `boundary` (`between`) · `callout` | Solid = real containment; dashed = logical group; pill divider = trust boundary |
| Sequence actors & Swimlane nodes | `preset` / `kind` / `icon` directly on actor or node | Preserves component identity on lifelines and lanes |
| Data array / page / schema / payload | `cells` (square corners) · `table` · `entity` · `code` · `doc` | Square corners = data; rounded = running code; dark `code` = real snippet |
| Decision / State / Countable item | `diamond` (decisions ONLY) · filled rounded `box` · `hachure` `ellipse`/small `box` | Countable by eye |

Do not box titles, units, axis names, or short notes — box only system entities or arrow targets.

## Color and Palettes

Pick the look first; it decides the color rule:

| Figure | Look | Color rule |
|---|---|---|
| Architecture, cloud, platform, tech stack | `"style": "hatch"` when blocks carry icons, `"style": "colorful"` when they are mostly text boxes | **One hue, one meaning:** every `category` gets its own hue, no cap. Labels stay `ink`; the icon or the legend says what a hue means |
| Lesson, mechanism, timeline, note, idea | `sketch` (default) or any other style | **`ink` stroke, no fill, ≤3 accents** on what the figure is about |

Accept **token names & semantic aliases only** (no hex). Switch brand/mood across **13 WCAG-verified palettes** via `"palette"` / `--palette`: `default`, `warm`, `slate`, `ocean`, `pastel`, `cloud-vivid`, `nord`, `catppuccin`, `tokyo-night`, `solarized`, `forest`, `okabe-ito` (colorblind-safe), `excalidraw` (white paper, the palette of `hatch` and `colorful`), or custom JSON path. `colorMode`: `"minimal"` (default, caps at 3) · `"role"` (one hue per `category`, the mode of `hatch` and `colorful`) · `"cloud" | "provider" | "tier"` (automatic cloud coloring, up to 8 accents).

| Token | Meaning |
|---|---|
| `ink` / `muted` / `l2` | Normal / secondary or prior-step dimmed / neutral frame or unemphasized structure *(do not count toward accent cap)* |
| `err` (red) | Broken, rejected, lost, failure path *(never use red for neutral emphasis)* |
| `node` (green) | Good outcome / healthy path *(use `l3` if lesson uses `node` for Node.js)* |
| `l4` (blue) | Subject under discussion, newly added element (`extends`), primary lever |
| `warn` (amber) | Affected region, waiting/throttled state, countable buffer |
| `hot` (pink) | Active trace path of one request |
| `orange` / `cyan` / `emerald` / `indigo` / `magenta` / `gold` | Expanded WCAG AA spectrum: compute/AWS (`orange`), AI/stream/Azure (`cyan`), storage/success (`emerald`), DB/K8s (`indigo`), messaging/events (`magenta`), DevOps/highlights (`gold`); aliases like `aws`, `gcp`, `azure`, `blue`, `green`, `purple` resolve automatically |
| `l6` `l7` `heap` | Edge/networking (`l6`, violet), auxiliary (`l7`, deep violet), memory/heap (`heap`, brown) |
| `lit-dark` `lit-light` | Literal physical brightness (dark moth, white paper) — **does not invert in dark mode; never put text inside** |

**Color discipline:**
- **Max 3 accent colors per figure** in `minimal`. Keep one entity in one color across paired views.
- **In `hatch` / `colorful`:** write a `category` on every plain box (`node` presets and semantic shapes already have one) and let it pick the hue; a `color` on one member colors the whole category. A hue on a zone only tells zones apart. Red blocks are the security category there, so show a failure with a `cross` or a dashed `err` arrow.
- **Never rely on color alone:** pair `err` with `dashed` or `cross`.
- **`hachure`** for countable items and waste (padding, waiting); **`solid`** for regions, states, bands.
- **Causal signs (`+`/`-`) stay `ink` text** — coloring every `-` red misreads balancing loops as failures.
- **Dark-mode contrast:** use `textColor: "ink"` on multi-line prose inside accented boxes/spans and on free text over solid fills; highlight `table` cells via `fill`/`textColor` (leave borders `ink`).

## Layout

- **One primary flow direction:** requests left-to-right; layers/hierarchies top-to-bottom. Main axis straight; bypasses/returns curve above or below (`u-top`/`u-bottom` or `bend`).
- **3 to 7 clusters** (max ~10 on a summary); beyond that, split into overview + zoomed `callout` or second figure.
- **Separate read and write paths** into distinct lanes/frames when they differ.
- **Align equal roles** with `row`/`col` or relative layout (`rightOf`/`below`/`alignY`/`centerY`) + auto-fit `frame(contains=[...])`.
- **Crop to the point:** omit generic boilerplate (unmentioned LBs, monitoring, replicas).

## Arrows and Labels

- **One arrowhead per direction** (for request + reply, use `pair` or two opposite curved arrows).
- **Solid = synchronous; dashed = async or reply.** Add a one-line `legend` when mixing both.
- **Short concrete labels (≤3 words):** verbs, endpoints, commands, or metrics (`POST /orders`, `CDC`, `5ms`).
- **Use smart connectors:** `elbow: true`, `route: "auto" | "spline"`, `fanout`/`fanin`/`trunk` (metro bus), `double: true` (mTLS/replication), `step`/`protocol`/`pill`/`labelStyle: "auto-halo"`, `jumps: true`, `animate: "packets"`.
- **Keep `weight: 2`** on short arrows (weight 3–4 bloats arrowheads); land dashed `note` pointers on the middle of a target arrow's shaft (≥28u clear of its arrowhead); stop plot threshold lines at `x + w`.

## Guiding the Eye

1. **Number multi-region stories** ① ② ③ (`badge`) at each region's top-left in narrative order (skip for a single structure or linear chain).
2. **Join every side panel** (`code`, `card`, callout) to the exact part it explains with one dashed `muted` arrow.
3. **Gloss unfamiliar terms** in plain words right underneath in parentheses (`≤8 words`, scoped to this figure).
4. **Give abstract categories one source example** (`(vd: token, khoá bí mật)`).
5. **Stack before/after** at identical `x` and scale when showing state mutation, coloring only the delta.
6. **Mark start and conclusion:** top-left or ① begins; the last region ends with one plain takeaway line.

## Text and Detail

- **Labels and phrases only** (prose belongs in the article). Box labels state role + tech (`Feed Cache (Redis)`).
- **At most 3 font sizes:** 20 main, 16–18 notes/edges, 14–15 ticks/indices. Spell-check every label.
- **Conceptual figures** stay stripped to structure; **technical figures** carry real commands, keys, and lab numbers.
- **Two sanity tests:** *Remove the text* (does the silhouette still communicate the idea?) and *What is learned* (does it teach concrete evidence beyond naming boxes?).

## Default Constraints

- **Targets & column widths:** `article` (default **666px** column, plan content **≤ 700u** so size-13 text still shows at 12px), `docs` (1040px), `slide` (1180×680, 16:9), `wide` (1200px). Stack vertically or split when out of horizontal room — never shrink text.
- **8 visual styles (`--style`):** `hatch` (Excalidraw-library look: light hachure in blocks and innermost zones, `node`s as square cross-hatched tiles whose outline, icon and hatching share one hue, name below), `colorful` (solid pastel blocks, zones as dashed outlines or, with a `fill`, pale panels, automatic legend), `sketch` (default Patrick Hand + `rough: 1`), `clean` (Nunito + `rough: 0` + rounded 10px elbows), `blueprint` (Nunito + sharp schematic `4px` corners), `modern-saas` (Nunito + `rough: 0` + `12px` elbows + soft shadows + dot-grid canvas), `polished` (Nunito + `gradient` surfaces + `elevation: 1` soft drop-shadow + `auto-halo` labels + `fontPreset: "technical"` + `dot-grid`), `whiteboard` (Patrick Hand + `rough: 2`). Digits render in Nunito automatically; `code` and tabular metrics render in IBM Plex Mono.
- **100% offline & theme-safe:** colors emit `var(--token)` CSS variables; 294 brand SVG logos embed offline as base64 dataURLs on dark-safe `lit-light` pills (or recolored line icons with `"iconStyle": "vector"`, the default of `hatch`).
