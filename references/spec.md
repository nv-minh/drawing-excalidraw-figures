# Spec syntax of `scripts/ve.py`

Contents: [File skeleton](#file-skeleton) · [Common properties](#common-properties) · [Primitive elements](#primitive-elements) · [System components](#system-components) · [Data](#data) · [Time and measurements](#time-and-measurements) · [Prebuilt diagrams](#prebuilt-diagrams) · [Annotations](#annotations) · [Layout and reuse](#layout-and-reuse) · [Icon](#icon) · [Command line](#command-line) · [What the tool checks](#what-the-tool-checks)

## File skeleton

```json
{
  "_": "ghi chú tự do, công cụ bỏ qua",
  "caption": "câu 'người đọc THẤY ...' của bước 1",
  "strategy": "vulnerability",
  "iconStyle": "brand",
  "style": "sketch",
  "target": "article",
  "elbow": true,
  "autoRoute": false,
  "jumps": false,
  "source": "../bai-goc.md",
  "extends": "buoc-1.json",
  "dimBase": true,
  "remove": ["id-cũ"],
  "elements": [ { "t": "box", "id": "a", "x": 0, "y": 0, "w": 120, "h": 56, "text": "API" } ]
}
```

- Coordinates are Excalidraw units, origin at top-left, `x` to the right, `y` downward.
- `x`,`y` of every element is its **top-left corner**. Negative coordinates work, the frame fits the content tightly.
- Order in `elements` is draw order: a later element sits on top of an earlier one.
- `extends`, `dimBase`, `remove` are only for progressive figure series, see [Layout and reuse](#layout-and-reuse).
- `strategy` is optional: the kind of content (`process-flow` `interaction` `incident` `vulnerability` `architecture` `mechanism` `data-model` `decision` `concept` `knowledge-summary` `note` `life-problem` `idea`). It switches on that kind's checks; see `references/strategies.md`.
- `iconStyle` is optional: `"brand"` (default — embeds crisp offline SVG brand logos from `assets/tech-logos.json` on a dark-mode-safe `lit-light` pill, falling back to hand-drawn vectors in `assets/icons.json`), `"vector"` (prefers hand-drawn Excalidraw strokes recolored to the active token), or `"none"` (suppresses logo badges, keeping only the geometric silhouette and internal glyph).
- `style` is optional: `"sketch"` (default — hand-drawn Patrick Hand + `rough: 1`), `"clean"` (crisp architectural `rough: 0` + Nunito + auto rounded `10px` elbow corners, ideal for RFCs, PRDs, slides), or `"blueprint"` (crisp `rough: 0` + sharp schematic rectangles + chamfered `4px` corners). Also settable via `--style`.
- `target` is optional: `"article"` (default `666px` column, max 888×900), `"docs"` (`1040px`, max 1280×960 for Confluence/Notion/README), `"slide"` (`1180px`, max 1280×680 for 16:9 decks), or `"wide"` (`1200px`, max 1440×960). Also settable via `--target`.
- `elbow` / `corner` (spec-level or per-arrow): rounds orthogonal turns (`hv`, `vh`, `hvh`, `vhv`, `u-*`, `auto`) with smooth tangent arcs while keeping straight legs dead-straight (`elbow: true` → radius `10`).
- `autoRoute` (spec-level `true`) / `autoSpread` (default `true`): automatically steers unobstructed `from`/`to` arrows around shapes and distributes multiple unpinned arrows sharing one edge cleanly without overlapping strokes.
- `jumps` (spec-level `true`) / `jump: true` (per-arrow): inserts a crisp 6px bridge arc where an arrow crosses another arrow.
- `transparent` / `frameless` / `standaloneSvg` (or CLI `--transparent`, `--frameless`, `--standalone-svg`): export alpha-transparent PNGs (for slides/Figma/Notion), frameless solid PNGs, or self-contained SVGs with inline `@media (prefers-color-scheme: dark)` CSS tokens.
- `source` is optional: the source text, relative to the spec. The tool lists every number in the figure that it does not contain.
- `caption` is optional: the step 1 sentence. `--page` prints it under the figure; it is translated with the labels.

## Common properties

| Property | Value | Notes |
|---|---|---|
| `color` | `ink` `muted` `line` `l2` `l3` `l4` `l6` `l7` `err` `warn` `node` `heap` `hot` | Stroke and text color. Default `ink`. Accepts token names only, no hex codes. Text never renders in `warn`: amber text is 2.44:1 on the light page, under the site's 3:1 gate, so the tool draws it in `ink` and keeps `warn` for strokes and fills |
| `fill` | `soft` or `l2` `l3` `l4` `l6` `l7` `err` `warn` `node` `heap` `hot` | Light background color of that token. Empty means no fill. A label in the same token on its own solid tint is drawn in `ink` when that pair is under 3.5:1 in either theme (`TINT_TEXT_MIN`, a margin over the site's 3:1 gate): `l4` on `fill-l4` is 2.58:1 in dark, and `l2` `l6` `l7` `err` `warn` fail too; `node` at 3.27 in dark and `l3` at 3.13 in light passed 3:1 but read dim, so they turn `ink` too. The same holds for the label inside a `db` `pipe` `cloud` `doc`, which sits in a ghost box over the fill (an `l4` `db` filled `l4` kept `l4` text until this rule existed). The stroke keeps the token |
| `lit-dark` / `lit-light` | as `color` or `fill` | A literal object color that stays the same in both themes: a dark moth, a soot-black trunk, white paper, a dark night sky. Every other token flips in the dark theme, so a "dark" thing drawn in `ink` turns light there (both moth eval runs hit this). Never put text inside a `lit-*` fill: `ink` text flips and vanishes in one of the two themes. Label it beside or below |
| `fillStyle` | `solid` (default) `hachure` `cross-hatch` | `hachure` for countable things and the "lost" part, `solid` for regions. Excalidraw draws hachure lines in the pale fill tint, 8 units apart, so the tool helps two cases: `soft` hachure lines use the `line` token (in `fill-soft` they vanished at any width), and a shape with no text whose short side is under 30 units gets its lines from an under-layer in the saturated fill token at 55% opacity, 6 apart (cw 13 and cw 18 hachure cells read as empty). Cells with text keep the tint |
| `dashed` / `dotted` | `true` | Dashed / dotted stroke |
| `weight` | number | Stroke weight, default 2. Use 4 to emphasize one line |
| `size` | number | Font size. Default 20 for text in shapes, 16 for arrow labels |
| `opacity` | 0-100 | Rarely needed |
| `rough` | 0-2 | Hand-drawn roughness, default 1. `0` draws a clean straight stroke: use it for a level reference line (a threshold, an `ssthresh` level, a capacity line) that the hand-drawn wobble would make read as sloping |
| `ghost` | `true` | A `box` with no border, only its fill: a background band (a data region under a growing area, a highlighted time window). The tool skips it in the overflow and crossing checks, so keep text off its edges yourself |
| `id` | string | Target for arrows and notes. Must be unique. A free `text` is never a target, even with an `id`: point a `points` arrow at it |

## Primitive elements

### `box` `ellipse` `diamond`

```json
{"t":"box","id":"svc","x":320,"y":78,"w":150,"h":64,"text":"Order Service","color":"l4","fill":"l4"}
```

`x y w h` are required.
Optional: `text` (line break with `\n`), `textColor` (text color when it should differ from the border: an accent border on a tinted box keeps `ink` text readable in both themes), `sharp` (square corners, `box` only), `align` (`left|center|right`), `valign` (`top|middle|bottom`), `icon`/`logo` (attaches a corner badge from `assets/tech-logos.json` or `assets/icons.json` on a `box`), `iconPos` (`tr|tl|br|bl|left|top`), `iconSize`.

Excalidraw auto-expands a shape when its text does not fit, which shifts the whole layout, and the tool reports `✗`.
A diamond or ellipse needs about twice the text width and twice the text height.
An all-caps label such as a Redis command is wider than the 0.52 rule: count capitals at 0.65 × size (`XREADGROUP` at size 14 needs `w` 107, not 89).

### `arrow`

```json
{"t":"arrow","from":"svc","to":"pg","text":"2. INSERT","color":"hot"}
{"t":"arrow","points":[[132,52],[210,60],[226,118]],"color":"warn"}
```

| Property | Meaning |
|---|---|
| `from` `to` | ids of the two ends. Endpoints are clipped at the shape edge. `from` equal to `to` gives a self-loop at the top-right corner |
| `fromSide` `toSide` | Force an edge: `top` `right` `bottom` `left` |
| `fromAt` `toAt` | Position along the edge, 0 to 1, default 0.5. Always name the side too (`fromSide`/`toSide`) when you pin a position: with `fromAt` alone the tool picks the side itself and the arrow can leave from a different edge than planned (three arrows left a container frame from mid-bottom at wrong x and one crossed a neighbouring label) Use when several arrows share one edge. When only one end is pinned, the free end aims at that pinned point, so `toSide: "left"` + `toAt` on a tall target gives a level arrow from a box at that height (before this rule the free end aimed at the target's centre and the arrow sloped) |
| `bend` | Offset in units to curve the arrow, negative curves the other way. Two opposite arrows between two shapes: give both the same `bend` |
| `route` | Orthogonal routing: `hv` `vh` `hvh` `vhv`, U-turn detours `u-top` `u-bottom` `u-left` `u-right` (with `clearance`, default 36), or obstacle-avoiding `auto`. Add `shift` to move the middle segment |
| `elbow` `corner` | `elbow: true` (or `corner: 10`) rounds 90° turns on routed/multi-point arrows with smooth tangent arcs while keeping straight segments straight |
| `step` `pill` `protocol` | `step: 1` (optional `stepColor`/`stepAt`) draws a circular numbered step badge on the edge; `protocol: "gRPC"` / `pill: "TLS"` (or `labelStyle: "pill"`) renders a crisp rounded protocol chip on the wire (auto-docks beside `step` on short arrows) |
| `double` `jump` | `double: true` draws a dual parallel-rail arrow (replication, mTLS tunnel, high-bandwidth channel); `jump: true` inserts a 6px bridge arc over crossing arrows |
| `points` | Replaces `from`/`to`: a list of absolute coordinates. The path is straight between its points (a flow with corners); add `smooth: true` to round it into a curve |
| `labelColor` | Color of the label when it should differ from the line (a `muted` amount on a `hot` path) |
| `text` | Label at the middle of the arrow. Three words at most; an identifier, an endpoint or a step number counts as one word. `\n` gives a second line |
| `head` `tail` | `arrow` `triangle` `dot` `bar` `none`. ER ends: `one` `many` `one-many` `zero-one` `zero-many` `exactly-one` (crow's foot; `exactly-one` is Mermaid `||`: Excalidraw has only one bar for "one", so the tool lays a second bar `barGap`, default 22, units inside it; the two `zero-` ends add the hollow ring of an optional side, which Excalidraw lacks, so Mermaid `|o` and `o{` keep their meaning). On a `dashed` or `dotted` arrow the ER ends and rings stay solid: Excalidraw would dash them into stubs, so the tool draws each ER end on its own solid 40-unit segment. UML ends: `inherit` (hollow triangle) `compose` (filled diamond) `aggregate` (hollow diamond) `circle`. `both: true` gives arrowheads at both ends |
| `labelAt` `labelDx` `labelDy` | Any of these turns the label into free text beside the line instead of a label that breaks the line. `labelAt` is a position along the whole drawn path, corners included: 0 to 1 is a fraction of its length, above 1 is units from the start (default 0.5). On a routed arrow check which segment that lands on. `labelDx` `labelDy` offset the label centre from that point; the default puts it above a horizontal segment (4 units clear, measured on Excalidraw's real 1.35 line height) and right of a vertical one. A hand-set `labelDy` on a horizontal segment needs at least half the label's height + 4: 15 for one line at size 16, 26 for two lines. Use on short arrows, on routed arrows whose midpoint is a corner, and on ER edges so the feet stay visible |
| `id` | With an id, a `note` can point at the arrow's midpoint. Declare the arrow before the note |
| `axis` | `true` marks the arrow as an axis (a scale, not a relation), so the unlabelled-arrow check of strategies `knowledge-summary`, `life-problem`, `idea` skips it. The `axis` and `plot` macros set it |

### `fanout` `fanin` `pair`: high-level architecture connectors

```json
{"t":"fanout","from":"lb","to":[{"id":"s1","text":"/orders"},{"id":"s2","text":"/items"}],"color":"l4","step":2,"corner":10}
{"t":"fanin","from":["s1","s2","s3"],"to":"pg","text":"SQL","labelStyle":"pill"}
{"t":"pair","from":"api","to":"rd","req":"GET","res":"HIT 2ms","color":"l4","resColor":"node"}
```

- `fanout` draws one shared trunk + spine with cleanly aligned rounded branches to `to: [...]` (strings or `{"id", "text", "color", "dashed", "step", "pill"}`).
- `fanin` mirrors it: merges `from: [...]` into one spine and enters `to` with a single clean trunk arrowhead.
- `pair` draws two parallel (or `curved: true` symmetric) request/reply arrows (`req`, `res`, `reqColor`, `resColor`, `reqDashed`, `resDashed`, `reqStep`, `resStep`, `reqPill`, `resPill`).

### `line`

```json
{"t":"line","points":[[170,130],[330,130],[300,270],[200,270]],"closed":true,"fill":"soft","weight":3}
```

A stroke without arrowheads.
`closed: true` makes a closed, fillable polygon: a bucket, a funnel, a trapezoid, a block arrow.
Straight between its points by default; `smooth: true` rounds it into a curve.
A `[` bracket drawn as four points used to come out as a parenthesis that bulged into the table beside it, back when open lines were smoothed by default.

### `text`

```json
{"t":"text","x":392,"y":22,"text":"mỗi request lấy 1 token","color":"node","size":18}
```

Free text.
`mono: true` for monospace text.
Plan its width as characters × size × 0.6: the SVG draws it in IBM Plex Mono, wider than the 0.52 rule for Nunito text.
`align` also changes the meaning of `x`: with `left` (default) `x` is the left edge, with `center` `x` is the **center** of the text block, with `right` `x` is the right edge.
Use `center` to put text exactly at the middle of a column or a tick without measuring the text width.
A `text` cannot be the `from` or `to` of an arrow (the tool says so and stops); for an arrow ending at a bare label such as a plan tree's "kết quả", use `points` and stop about 6 units short of the text.

## System components

Every component below accepts `id x y w h text color fill`, optional `icon` (or `logo`), `iconStyle` (`brand|vector|none`), `iconPos`, `iconSize`, and can be an arrow target.
`id` is required on these components and on `cells` `grid` `table` `entity` `code`.
See `references/component-catalog.md` and `python3 scripts/ve.py --presets` for the full 15-domain / 20-family / 258-preset catalog.

| `t` | Draws | Own properties |
|---|---|---|
| `node` | **Smart preset shorthand**: expands to the exact semantic shape + `kind` + brand `icon` for 258 technologies (`postgres`, `redis`, `kafka`, `rabbitmq`, `nginx`, `s3`, `nvidia`, `cisco`, `wireguard`, `argocd`, `databricks`, `ethereum`, `pod`, `websocket`, `openai`, etc.) | `preset` (required; aliases like `postgresql`, `pg`, `k8s`, `rmq`, `wg`, `dwh`, `cicd` work). Any other prop (`w`, `h`, `text`, `sub`, `color`, `fill`, `icon`, `kind`, `replicas`) overrides the preset default |
| `db` | Data store cylinder / specialized store silhouette | `kind`: `sql` (3 stacked circular discs with curved dividers, default when `tiers: 3` or `kind: "sql"`), `doc` (document sheet glyph), `kv` (key/bolt mark), `col` (vertical columns), `ts` (time-series waveform), `blob`, `search` (magnifying glass), `vector` (embedding axes + points), `graph` (3 connected nodes), `disk` (platter + LED). With `kind`, label sits below (or `labelPos: "inside"`/`"below"`). `tiers` (default 3 for `sql`, 1 for plain cylinder) |
| `cache` | Layered in-memory RAM slab + lightning bolt (Redis, Memcached, Dragonfly, CDN cache) | `bolt` (default `true`), `sub` (e.g. `TTL 60s`), `icon` |
| `bucket` | Tapered trapezoid object-storage bucket (S3, GCS, R2, MinIO) | `sub`, `icon` |
| `queue` | EIP open-ended horizontal channel with message slots (RabbitMQ, SQS, BullMQ, Celery) | `kind`: `fifo` (default), `pubsub` (fan-out mark), `dlq` (dead-letter marker). `items`: list of `{"color":..,"text":..}`, or `n` for empty slots. `labelPos: "above"` (default when slots fill the body) |
| `pipe` | Horizontal partitioned stream tube (Kafka, Pulsar, Kinesis, Redpanda, Flink) | `segments`: number of partitions. With `segments`, label sits above; `icon` badge sits bottom-right |
| `gateway` (or `lb`) | Edge & network control shapes | `kind`: `lb` (hexagon + 1→3 fan-out), `gateway` (tall portal with double bars), `waf` / `auth` (shield + lock), `dns` (globe), `mesh` (service mesh proxy), `ratelimit` (throttled gate), `breaker` (circuit breaker switch). `sub`, `icon` |
| `service` | Compute unit (API, microservice, serverless fn, worker, cron, container, CDC, vault, ETL, MCP tool) | `kind`: `api` (default), `fn` (serverless bolt), `worker` (gear), `cron` (clock), `container` (shipping bars), `cdc` (change stream), `lock` / `vault` (lock), `etl` (pipeline), `tool` (wrench/MCP). `replicas` (>1 automatically draws an offset `stack`), `sub`, `icon` |
| `stack` | Offset stack of boxes: multiple replicas / autoscaling group / K8s pods | `n` (default 3), `icon` (anchored bottom-right clear of back boxes). Anchor keeps the front box's `(x, y, w, h)` while `right`/`top` clear all offset back boxes automatically |
| `window` | Client device silhouette | `kind`: `browser` (default, title bar + 3 traffic dots), `mobile` (phone frame + notch/home bar), `terminal` (dark CLI prompt `>_`), `iot` (hardware sensor chip). `title`, `icon` |
| `cloud` | Cloud silhouette: external SaaS, internet, CDN | `kind`: `cloud` (default) or `cdn` (edge dots around perimeter). `dashed`, `icon` |
| `monitor` | Observability sink / telemetry component | `kind`: `metrics` (sparkline chart), `logs` (stacked log lines), `trace` (waterfall spans), `alert` (bell/pulse). `sub`, `icon` |
| `ai` | AI / LLM / Agent component (sparkle header + distinctive frame) | `kind`: `llm` (model), `agent` (agentic loop), `embed` (embedding encoder), `guardrail` (safety filter). `sub`, `icon` |
| `rack` | Hardware, bare-metal, VM & GPU compute | `kind`: `server` (3-bay 1U rack tower + LEDs), `gpu` (3×2 tensor-core chip + heatsink pins), `vm` (hypervisor + 2 VM slices), `bastion` (rack + shield/lock). `labelPos`, `icon` |
| `net` | Core network topology (Cisco/RFC L2/L3) | `kind`: `router` (round disc + 4 diagonal arrows), `switch` (opposing `⇄` arrows + ports), `firewall` (staggered brick wall), `vpn` (cylindrical tunnel + padlock), `nat` (split IP translation box). `labelPos`, `icon` |
| `eip` | Enterprise Integration Patterns (Hohpe & Woolf) | `kind`: `router` (1→diamond→3), `splitter` (1→3 cards), `aggregator` (3→1 card), `filter` (horizontal funnel), `wiretap` (T-branch pipe), `webhook` (3-node callback hook). `labelPos`, `icon` |
| `repo` | DevOps, Git, CI/CD, artifacts & feature flags | `kind`: `git` (tabbed folder + branch graph), `pipeline` (3 interlocked chevrons `▶▶▶`), `registry` (3D isometric cube), `flag` (ON/OFF pill toggle switch). `labelPos`, `icon` |
| `lake` | Data platform, analytics & MLOps storage | `kind`: `warehouse` (pitched roof + 3 column bays), `lakehouse` (pitched roof + water waves), `bi` (pie/bar/sparkline dashboard), `featurestore` (lightning + 3×3 matrix). `labelPos`, `icon` |
| `ledger` | Immutable ledgers, WAL & consensus | `kind`: `blockchain` (3 chained blocks `[■]═[■]═[■]`), `wal` (open-right append tape + arrow), `merkle` (binary hash tree). `labelPos`, `icon` |
| `cluster` | Cloud-native / CNCF orchestration | `kind`: `pod` (hexagon enclosing 2 containers), `controlplane` (hexagon hub + 6 spokes), `nodegroup` (dashed elastic frame + `↔` scale bar). `labelPos`, `icon` |
| `bus` | Realtime channels, event backbones & IPC | `kind`: `eventbus` (thick double-railed bar + top/bottom tap stubs), `socket` (full-duplex `⇄` pill conduit), `ipc` (6-slot circular ring buffer). `labelPos`, `icon` |
| `person` | Stick figure | No `w`, only `h`. Label sits below |
| `doc` | Sheet with a folded corner: file, config, schema, document | `icon` (anchored bottom-right), `tag`/`tags` |
| `frame` | Boundary frame (VPC, K8s cluster, Region, Subnet, Zone), title at top-left | `title` `titleColor` `sub` (top-right CIDR/region tag) `zone` (`vpc` `subnet-public` `subnet-private` `dmz` `cluster` `region` `az` `external`) `contains` (auto-fit list of child ids, supports nesting + `padding`) `dashed` `icon` |
| `boundary` | Trust Boundary / security perimeter divider line with pill badge | Vertical (`x`, `y1`, `y2`), horizontal (`dir: "x"`, `x1`, `x2`, `y`), or auto-placed `between: ["id1", "id2"]` (`extend`, `text`, `color`, `labelPos`) |
| `callout` | Zoom-in magnifier cone joining an overview element to a detail `frame` | `from`, `to`, `color`, `weight` (emits two dashed corner-to-corner projection lines) |

Every component and shape (`node`, `box`, `db`, `cache`, `service`, etc.) also accepts **`tag` / `tags`** (`"tag": "PRIMARY"` or `"tags": [{"text": "×3", "color": "l4", "pos": "tl"}]`) to attach compact status/metric pills that auto-avoid corner icons and group with the component in `.excalidraw`. Every composite component automatically receives Excalidraw `groupIds` and every `from`/`to` arrow receives native `startBinding`/`endBinding` + `boundElements` in `.excalidraw` so dragging any component on excalidraw.com moves its parts and arrows together.

```json
{"t":"node","preset":"postgres","id":"pg","x":560,"y":14,"text":"PostgreSQL\norders"}
{"t":"node","preset":"redis","id":"rd","x":360,"y":14,"sub":"TTL 60s"}
{"t":"node","preset":"s3","id":"s3","x":560,"y":140,"text":"S3 · ảnh gốc"}
{"t":"gateway","kind":"lb","id":"lb","x":160,"y":40,"w":110,"h":76,"icon":"nginx","text":"Nginx LB"}
{"t":"pipe","id":"k","x":0,"y":170,"w":300,"h":50,"icon":"kafka","text":"topic orders","segments":4}
{"t":"queue","id":"q","x":540,"y":150,"w":170,"h":46,"icon":"rabbitmq","text":"events","items":[{"color":"hot"},{},{}]}
{"t":"frame","id":"f","x":0,"y":0,"w":330,"h":210,"title":"K8s Cluster","icon":"kubernetes","dashed":true,"color":"l4"}
```

## Data

### `cells`: strip of cells

```json
{"t":"cells","id":"bk","x":60,"y":70,"cw":64,"ch":40,"dir":"col",
 "labels":["","","","","…"],"index":["0","1","2","3","1023"],"title":"mảng bucket",
 "marks":{"1":{"color":"hot","fill":"hot"}}}
```

- `labels`: text of each cell, `""` is an empty cell.
- `cw` `ch`: size of one cell. `dir`: `row` (default) or `col`.
- `widths`: per-cell width when cells differ in size (bytes, durations). With `dir: "col"` this is the height.
- `index`: `true` to number from 0, or a list of labels. Numbers sit ABOVE the cell (horizontal strip) or LEFT of the cell (vertical strip), size 15, color `muted`: leave 24 units on that side.
  A `""` in the list draws nothing, so a long strip can number only the cells the text names (a 32-bit Bloom filter labelled at 3, 5, 14, ...); each `""` used to make an empty text element, 48 of them on two 32-cell strips.
- Estimate text width to pick `cw`: character count × font size × 0.52, plus 16 units of padding. `order-1001` at size 16 needs `cw` around 100.
- `marks`: style individual cells by index. Each mark accepts `color`, `fill`, `fillStyle`, `dashed`, `textColor`.
- `size`: font size in cells (default 18 for a strip, 16 for `grid`).
- `title`: small title above.
- Cell i has id `<id>.<i>`, the whole strip has id `<id>`.

### `grid`: two-dimensional grid

```json
{"t":"grid","id":"g","x":0,"y":0,"cw":44,"ch":40,"rows":[["0","1"],["2","3"]],"marks":{"1,0":{"fill":"err"}}}
```

A cell has id `<id>.<row>.<col>`. Marks accept `color`, `fill`, `fillStyle`, `dashed`, `textColor`.

### `table`: table with a header and real rows

```json
{"t":"table","id":"t","x":300,"y":190,"cols":[60,90,90],"head":["id","user_id","total"],
 "rows":[["1","7","120"],["2","7","80"]],"marks":{"0":{"fill":"l4"},"1,2":{"fill":"err","textColor":"ink"}},"title":"orders"}
```

`cols` is the width of each column, `rh` is the row height (default 38).
`marks` accepts `"row"` or `"row,col"`, each with `color`, `fill`, `fillStyle`, `dashed`, `textColor`. Prefer `fill` and `textColor` (leaving cell borders at the table's default `ink`) so neighbouring cells never draw two differently colored rough strokes on top of each other.
A `dashed` `muted` row with empty cells is a row that never got written, for the "after" half of a figure where a constraint stopped the insert.
Row i has id `<id>.<i>`, a cell has id `<id>.<i>.<col>`.
A header cell has id `<id>.h.<col>`: aim an edge at it with `toSide: "top"` when the edge stands for a whole column, not one row.
The `title` sits 28 units above the top-left corner, so an edge entering the top of the first column runs through it: move that edge with `toAt`.

### `entity`: entity with a column list

```json
{"t":"entity","id":"o","x":300,"y":0,"w":190,"name":"orders","fields":["id  PK","user_id  FK","total"]}
```

An entity is `50 + max(24, round(size × 1.45)) × fields` tall: a 36-unit header, then the fields (default size 16, 24 units per line).
Field i (from 0) is centred `51 + 20 i` units below `y` at default size 16; to land an edge on that row, `fromAt`/`toAt` = that offset / the height, with `fromSide`/`toSide` set (a held-out run read the `.excalidraw` to find this).

### `code`: dark-background code block

```json
{"t":"code","id":"req","x":0,"y":0,"title":"request","text":"POST /payments HTTP/1.1\nIdempotency-Key: 7f3a-91c2"}
```

Dark background in both themes, monospace text.
Width is computed from the longest line, or set `w` (equal `w` lines up several blocks so arrows leave them at one x).
Auto width is `characters × 0.52 × size × 1.24 + 36` (covering 1× DPR FreeType/Skia glyph hinting expansion in IBM Plex Mono; explicit `w` must be at least `1.17× + 32`). Plan two blocks side by side with this before choosing the size; going below 14 to fit trips the small-text nudge in a 666 column.
The `title` counts as a line (opacity 80%): a `w` narrower than the longest line or title stops the tool, since text over the box is free text and no overflow check sees it leave the box.
`color` (`err` `node` `l4`) draws the border in that accent at weight 2; the text stays light on dark, so the border is the only way to mark one block as the failing run, the silent run or the diff under discussion.
`size` sets the code font; the `title` follows it down (never above 15), so a size-12 block does not sit under a bigger heading.
Line i (from 0) of `text` is centred at `y + 38 + 18.75 i + 9.4` with a `title` (`y + 12 + ...` without), at the default size 15: use it with `fromAt` = that offset / block height to start an arrow level with one line.

## Time and measurements

### `axis`: axis with ticks

```json
{"t":"axis","x":80,"y":200,"length":620,"gap":140,"ticks":["0s","10s","20s","30s","40s"],"label":"t"}
```

`dir: "y"` for a vertical axis (arrowhead pointing up).
A tick labelled `""` draws the mark with no text, for a scale whose every step does not need a number.
`gap` is the distance between two ticks, counted from the origin: **set it when ticks must line up with the edge of a cell or bar above**, otherwise ticks are spread evenly.

### `span`: bracket measuring a range

```json
{"t":"span","x1":290,"x2":380,"y":150,"text":"mất tin nếu có ở đây","color":"err"}
```

`side: "above"` puts the text above; `textColor` overrides the label color (e.g. `"ink"` on an `l4` or `warn` bracket for crisp contrast in both themes).
Vertical: `{"t":"span","dir":"y","x":340,"y1":60,"y2":260,"text":"200 ms"}` measures a height; the text goes to the right, `side: "left"` to the left.

### `plot`: chart

```json
{"t":"plot","id":"p","x":60,"y":230,"w":420,"h":180,"ylabel":"request/giây","max":120,
 "bars":[{"label":"shard 1","value":38,"color":"l2","fill":"l2"},{"label":"shard 3","value":112,"color":"err","text":"user:celeb"}],
 "thresholds":[{"value":80,"label":"sức chứa một node"}]}
```

- `x`,`y` is the **bottom-left corner** of the plot area (the only exception to the top-left rule).
- `bars`: `label` below the bar, `text` above the bar (`textColor` overrides the value label color). Bars are filled `hachure` with the `fill` color by default (no `fill` means the bar's own `color`); set `"fillStyle":"solid"` per bar for a solid fill. Use solid for bars under about 15 units tall: 27 hachure bars of value 1 at 7 units read as one dashed strip, not as countable bars.
- `lines`: `[{"points":[[x,y],...],"color":..,"label":..}]`, coordinates in data units. Set `xmax` and `max` to fix the scale.
- `thresholds`: dashed horizontal lines. The label is drawn to the RIGHT of the plot area, outside `w`: leave room for it. Bar labels and `ylabel` also fall outside the `x`/`w` box.
- `{"gap": true}` in `bars` leaves one empty slot: put it before a total bar so it does not read as one more part (a `value` 0 bar still draws a 2-unit stub that looks like an unlabelled part).
- Each bar is an arrow target with id `<plot id>.<i>`; the plot id itself is not.
- Lines are smoothed by default; `"smooth": false` on a line keeps straight segments (use it for a flat-then-ramp shape).
- `xticks`: `[{"at":0.5,"label":"p50"}]`, `at` from 0 to 1.
- `yticks`: `[{"value":50,"label":"50"},{"at":1,"label":"100"}]`, a mark and a label left of the y axis. `value` is in the same units as `bars` and `max`; `at` is a 0 to 1 fraction of the height. Set `max` so the top tick is a round number.

## Prebuilt diagrams

### `sequence`

```json
{"t":"sequence","x":0,"y":0,"gap":220,
 "actors":[{"id":"c","label":"Client"},{"id":"lb","label":"ALB","color":"l4"}],
 "messages":[
   {"from":"c","to":"lb","text":"GET /orders","n":1},
   {"from":"lb","self":true,"text":"tra bảng route"},
   {"note":"timeout 30s","over":["c","lb"],"color":"err","fill":"err"},
   {"from":"lb","to":"c","text":"502","dashed":true,"color":"err","fail":true}]}
```

`gap` is the distance between two lifelines, `step` is the distance between two messages.
`n` numbers the step.
`fail: true` adds an X next to the label.
`note` spans across the actors listed in `over`.

Fragments and separators are entries in the same `messages` list:

```json
{"alt":"thanh toán được duyệt"},
{"from":"pay","to":"ord","text":"approved","dashed":true},
{"else":"bị từ chối"},
{"from":"pay","to":"ord","text":"declined","dashed":true,"color":"err"},
{"end":true},
{"divider":"Ghi"},
{"delay":"15 phút sau"}
```

- A fragment opens with one of `alt` `opt` `loop` `par` `group` `break` `critical` (the value is the condition shown in brackets) and closes with `{"end":true}`.
- `{"else":"condition"}` adds a dashed separator inside the open fragment.
- Every guard label (`[condition]` of the opening entry and of each `else`) starts right of the header box, so it sits in the gap after the frame's first lifeline and the `else` guards line up under the opening one.
  Before the template 21 fix an `else` guard started at the frame's left edge and "[bị từ chối]" sat across the Web App lifeline.
  A guard longer than that gap runs across the next lifeline and gets a nudge: shorten the condition or raise `gap`.
- `divider` draws a full-width titled rule between two scenarios; use it outside frames only. `delay` writes a time gap between two messages.
- Frames span every lifeline and inset by nesting depth, so sibling frames line up. `"over":["a","b"]` on the opening entry narrows one.
  A self-message label widens the frame that holds it; top-level sibling frames then all take the widest right edge, so an `opt` under an `alt` with self-messages still lines up.
- Fragments nest: an `alt` inside a `loop` is the retry pattern. A fragment inside a parent narrowed with `over` stays inside it.
- Defaults: `gap` 190, `step` 54. The opening entry takes `color` (default `muted`). Messages take `head` and `weight`.
- The actor box widens to fit its label (`aw` is the minimum, default 130) and `gap` grows with it.
- **Typed sequence actors:** Each entry in `actors` accepts optional `preset` (e.g. `"alb"`, `"nestjs"`, `"postgres"`, `"redis"`, `"kafka"`), `kind` (`window`, `mobile`, `service`, `db`, `cache`, `bucket`, `queue`, `pipe`, `gateway`, `lb`, `cloud`, `monitor`, `ai`, `person`), and `icon`/`logo`. Typed actors draw a compact semantic silhouette with their logo badge at the top of the column, bottom-aligned to the tallest actor header (`head_h`) so every lifeline starts at the exact same y. Plain actors without `preset`/`kind`/`icon` remain standard boxes.
- An actor label may take `\n` (`"Role admin\naccount 123"`): the column is then as wide as the longest line, and every actor box grows to the tallest label (17 × 1.35 per line + 11).
  A one-line `Role app-admin · account 456` made the column 277 wide and four actors 1 200.
- Message `text` is one line. A header, payload or rule that does not fit goes in a `note` entry or a `code` block beside the diagram.
- A message label is centred over its arrow, anchored at its centre so the Patrick Hand swap does not shift it.
  A message that crosses other lifelines gets its label over the first gap from the sender (lessons rule 17), so that gap, not the whole arrow, must hold it.
  A self-message label starts 56 units right of its lifeline and must end before the next one.
  A self-message right after a frame opens moves up 20 units, since it has no label above its line (ds3 queue 2: a `break` holding one self-message had an empty band under its header).
  Anywhere else it moves up 12 units, so the loop sits as close to the call that triggers it as to the reply after it.
- `"lost": true` on a message draws a request that stops short with an X: the call that never gets a reply. Use it for timeouts, then a self-message or a `note` for what the caller does next.
- **Activation bars & sync/async arrowheads:** Add `{"activate": "api", "color": "l4"}` / `{"deactivate": "api"}` entries, or inline `"activate": true` / `"deactivate": true` on call/reply messages to draw crisp 12px vertical activation bars centered on the lifeline (arrowheads auto-dock to the bar's outer edge). Set `"sync": true` for filled UML `triangle` arrowheads or `"async": true` for open dashed arrowheads.
- A `note` entry takes `over` (default: first to last actor), `color` and `fill`. It is a dashed `muted` box reaching 40 units past the lifelines it covers on each side; inside a fragment it shrinks to stay within the frame.
  Its width comes from `over`, not from the text: over one actor it is only 80 wide, so a longer note needs a second actor in `over`.
  Note text may take `\n`: the box grows by 15 × 1.35 per line and the next message moves down with it (before the aws1 run it stayed 34 tall and Excalidraw grew it over the next message).

### `flow`: explained step-by-step flow

```json
{"t":"flow","id":"b64","x":0,"y":0,"title":"Base64 mã hoá chữ \"Man\"",
 "steps":[
   {"title":"Lấy 3 byte","text":"mỗi lần đọc 3 ký tự\n= 24 bit","example":"M→77  a→97\nn→110"},
   {"title":"Ghép lại","text":"3 byte thành 4 ký tự","example":"\"TWFu\"","color":"node","edge":"đủ 24 bit"}]}
```

Steps run top to bottom, one row each: a numbered `badge`, a box with `title`, the `text` line beside it, the `example` card at the right.
Consecutive boxes are joined by straight arrows.

- A step takes `title` (required), `text`, `example`, `color`, `fill`, `dashed`, `edge` (label on the arrow coming into this step), `edgeColor`, `edgeDashed`, `badgeColor`, `textColor`.
- `example` is a string (a dashed `l2` mono card) or a `card` object: `{"text":..,"title":"ví dụ","mono":false,"color":"l4"}`. `exampleMono: false` on the flow makes every example plain text, for everyday examples.
- Flow options: `title`, `w` (box width, default fits the longest title), `gap` (between rows, default 44), `size` (title, 17), `textSize` (15), `exampleX` (x of the example column), `start` (first number, default 1).
- Step i is the box with id `<id>.<i>`: notes and other arrows can point at it.
- A colored step (`node`, `err`, `l4`) fills its box with that tint and colors its badge; the others stay `ink` with an `l2` badge.

### `tree`

```json
{"t":"tree","id":"d","x":0,"y":0,"nw":170,"nh":110,"dx":30,"dy":56,
 "root":{"shape":"diamond","text":"cần đẩy?","w":250,"children":[
   {"edge":"không","text":"polling","h":56},
   {"edge":"có","text":"WebSocket","color":"l4","fill":"l4","h":56}]}}
```

- `nw` `nh`: default node size. `dx`: distance between two nodes on the same level. `dy`: distance between two levels.
- Each node: `text`, `shape` (`box` `ellipse` `diamond`), its own `w` `h`, `color` `fill`, `edge` (label on the edge from the parent), `edgeDashed`, `edgeColor` (that edge's color, for one example's path through the tree), `id`. `edgeColor` on the tree itself sets every edge.
- A `diamond` holds its text in its middle half: about `2 × text width + 24` wide (a 160-unit one-liner at size 16 needs 320). Break a question into two short lines, or use a rounded box with the question for a non-technical reader.
- `dir: "right"` for a tree growing sideways. `lines: true` for edges without arrowheads.
- `nh` must equal the height of the TALLEST node, because level spacing is computed from it.

### `ring`

```json
{"t":"ring","id":"r","cx":190,"cy":170,"r":120,
 "ticks":[{"angle":0,"label":"0"},{"angle":90,"label":"25"}],
 "arcs":[{"from":140,"to":250,"color":"warn","label":"dời sang A"}],
 "nodes":[{"id":"a","angle":310,"label":"node A","color":"node"}]}
```

Angle 0 is at the top, increasing clockwise.
`arcs` highlights an arc.
A node accepts `dashed`, `fillStyle`, `d` (diameter).
A tick within 12 degrees of a node gets its label pushed inward by half the node's `d`, so a node "at position 25" can carry the tick "25" without the two touching.

### `lanes`

```json
{"t":"lanes","x":0,"y":0,"w":700,"labelW":120,
 "lanes":[{"id":"app","label":"ứng dụng","h":80},{"id":"ker","label":"kernel","h":100,"fill":"soft"}]}
```

Horizontal lanes stacked top to bottom.
Place other elements on top using normal coordinates.

### `swimlane`: business flow, one column per role

```json
{"t":"swimlane","x":0,"y":0,"laneW":175,"rowH":100,
 "lanes":[{"id":"nv","label":"Nhân viên"},{"id":"sys","label":"Hệ thống","w":215}],
 "nodes":[
   {"id":"s","lane":"nv","row":0,"kind":"start"},
   {"id":"gui","lane":"nv","row":1,"text":"Gửi đơn nghỉ"},
   {"id":"du","lane":"sys","row":2,"kind":"decision","text":"đủ ngày?"},
   {"id":"tc","lane":"sys","row":3,"text":"Tự từ chối","color":"err","dashed":true},
   {"id":"e","lane":"nv","row":4,"kind":"end"}],
 "edges":[
   {"from":"s","to":"gui"},
   {"from":"gui","to":"du"},
   {"from":"du","to":"tc","text":"không","color":"err"}]}
```

- A node sits at the centre of its `lane` column on grid row `row`. `dx` `dy` nudge it. Two nodes may share a row in different lanes.
- `kind`: `step` (default, rounded box), `decision` (diamond), `merge` (small diamond), `start` (filled dot), `end` (ringed dot), `bar` (a solid fork/join bar, 90 × 8 unless `w` `h` say otherwise), or any semantic component kind (`db`, `cache`, `bucket`, `queue`, `pipe`, `service`, `gateway`, `window`, `cloud`, `monitor`, `ai`, etc.). Nodes also accept `preset` (e.g. `"preset": "postgres"`), `icon`/`logo`, and `tag`/`tags`.
- A `bar` marks work that runs in parallel: one edge into it and several out is a fork, several in and one out is a join. Centre it on the middle of the branches with `dx` and widen it with `w` so it spans them. Edges that meet at a bar share the trunk on purpose, so the same-direction nudge skips them.
- Nodes take `text w h size color fill fillStyle dashed textColor`. Macro defaults: `nw` 150, `nh` 56, `size` 16; `nh` is a minimum, a node grows with its lines (two lines at size 15 come out 64 tall), so compute row gaps from the grown height.
- `n` on a node puts a numbered `badge` on its top-left corner (`badgeColor`, default `l2`; `badgeSize`, default 15, which stays at 12px or more up to about 830 units wide): the step numbers strategy `process-flow` asks for, without writing `1.` into the text.
- Without `w`/`h` a node sizes itself to its text, including multi-line text. A diamond needs about twice its text width, so keep decision text to two or three words or the diamond outgrows its lane. An explicit `w`/`h` always wins.
- Two columns in one lane: widen the lane, set `w` on both nodes and give them `dx` (for example lane `w` 320, node `w` 120, `dx` -75 and +75). `fromAt`/`toAt` on an edge are fractions along the chosen side, measured from the left or the top.
- Edges are arrows and take every `arrow` property. Without `route`/`fromSide`/`toSide`/`bend` the macro routes them: straight between nodes on the same centre line or the same row, `vhv` from a step to a node in another column, `hv` out of the side of a decision that faces the target.
- A labelled edge leaving a decision gets its label 30 units from the diamond. On a short edge set `labelAt` or `labelDx` yourself.
- Lanes take `w` (default `laneW`, 190), `fill`, `color`. `rowH` (default 110) is the row pitch: it must leave 25 units or more between stacked nodes, so raise it when two decisions follow each other. `headH` is the header height (default 40).
- The lanes end just below the lowest node (26 units under its bottom edge). Free text under the figure, such as a one-line conclusion, goes 16 or more units below that edge; if it straddles it, the nudge prints the lanes box (`_s2 (box x 0-756, y 0-605)`), so read the bottom off it.

### `start` `end`: pseudo-states

```json
{"t":"start","id":"s","x":54,"y":40}
{"t":"end","id":"e1","x":712,"y":20}
```

A filled dot (22 units) and a ringed dot (26 units) for state machines and activity flows; `d` sets the diameter.
Both are arrow targets.

## Annotations

| `t` | Use for | Example |
|---|---|---|
| `note` | Free note, can point a dashed line at something. `color` colors the pointer too; `align` aligns text (`left|center|right`). Keep the note 45 units or more from its target or the pointer is too short | `{"t":"note","x":330,"y":60,"text":"đụng độ","to":"e2","color":"err"}` |
| `badge` | Numbered step circle. Disc filled with its color's tint; `muted` and `ink` have no tint and get `soft` (a muted badge stopped the render until this fallback was added). Badge numbers drop to `ink` automatically when the tint/color pair fails contrast in either theme. Its number's box reaches 6 units left of `x`, so a badge at `x` 0 widens the figure: start it at `x` 6 or more. Put the heading text beside it at `x + d + 6` (36 for the default `d` 30); closer, the text touches the disc | `{"t":"badge","x":276,"y":4,"n":1,"color":"node"}` |
| `steps` | Numbered step list placed beside the figure | `{"t":"steps","x":400,"y":60,"title":"Khi node C chết","items":["...", {"text":"...","color":"muted"}]}` |
| `card` | Card with an underlined title: API, requirements, figures. `mono: true` uses FreeType 1×-DPR headroom (`1.24× + 34`) so monospace lines stay clear of the right border | `{"t":"card","x":340,"y":250,"title":"API","text":"POST /orders","mono":true}` |
| `legend` | Legend for colors and stroke styles | `{"t":"legend","x":560,"y":330,"items":[{"color":"hot","fill":"hot","text":"đường đi"},{"color":"err","line":true,"dashed":true,"text":"lỗi"}]}` |
| `cross` | Red X | `{"t":"cross","x":596,"y":296}` |
| `check` | Green check mark | `{"t":"check","x":430,"y":250}` |

`note` accepts `to` (id of a shape or of an arrow), `toSide`, `fromSide`, `fromAt`, `toAt`, `route`, `shift`, `head`, `weight`, `bend`, and `align`.
A `legend` takes `dir: "x"` to lay its items in one row instead of a column, `gap` units apart (default 28); use it under a wide figure whose key would otherwise add 30 units of height per item.
A `legend` item with `line: true` draws a short arrow; add `"head":"none"` when the edges it explains have no head (tree `lines`, ER lines), or the key and the figure disagree (td2 closure table run).
A `legend` item takes `dashed`, `dotted` and `weight`, on a `line` item and on a box swatch alike: `"weight": 4` keys a thick border such as the leader of each step (`weight` and `dotted` used to be dropped, so a thick-border key had to be built by hand).
A `legend` item's swatch is a `box` by default; `shape` takes any element name, so `"shape":"check","color":"node"` or `"shape":"cross","color":"err"` keys the `check`/`cross` marks of the figure (a run built that key by hand because this was not written down).
Put `cross` and `check` at a shape's **corner**, never on top of text.
A top-right corner sits right under any title written above the box: the tool reports a mark lying on free text (the cross ran over the end of a section title).

## Layout and reuse

### Relative positioning & auto-fit `frame`

Instead of hand-computing every `x, y`, any element can position relative to an earlier placed element's `id`:

```json
{"t":"node","preset":"browser","id":"cl","x":0,"y":100}
{"t":"node","preset":"nginx","id":"lb","rightOf":"cl","gap":80}
{"t":"node","preset":"nestjs","id":"api","rightOf":"lb","gap":80}
{"t":"node","preset":"postgres","id":"pg","below":"api","gap":40}
{"t":"frame","id":"vpc","zone":"vpc","title":"Prod VPC","sub":"10.0.0.0/16","contains":["lb","api","pg"],"padding":24}
```

- Directives: `rightOf`, `leftOf`, `below`, `above` (with `gap`, default 64 horizontal / 48 vertical), `alignX`/`alignY`/`alignLeft`/`alignRight`/`alignTop`/`alignBottom`, `centerX`/`centerY` (list of ids), plus `dx`/`dy` fine nudge. `below` automatically clears bottom labels on shapes like `db`/`gateway`.
- Auto-fit `frame` with `contains: [...]` computes its own bounding box (including top header headroom and minimum header width for `title` + `sub`), supports nested frames topologically, and draws behind its children (`under: true`).

### `row` / `col`: even spacing

```json
{"t":"row","x":0,"y":110,"gap":50,"elements":[
  {"t":"box","id":"p1","w":110,"h":56,"text":"Trừ tiền"},
  {"t":"box","id":"p2","w":110,"h":56,"text":"Giữ hàng"}]}
```

Child elements do not need `x`,`y`. Macros (`card`, `code`, `db`, `cells`, `table`, etc.) are auto-measured when placed inside `row`/`col`.
Use for same-kind boxes placed in a line.

### `group`: move a whole cluster, dim a whole cluster

```json
{"t":"group","dx":420,"prefix":"2","dim":true,"elements":[ ... ]}
```

`dx` `dy` move the whole cluster.
`prefix` is prepended to every id in the cluster, so two copies of the same frame can be drawn without id clashes.
`dim: true` drops the whole cluster (including `textColor`/`labelColor`) to `muted` while keeping `code` block foregrounds legible (`opacity: 65`).

### `extends`: progressive figure series

```json
{"extends":"17a-progressive-1.json","elements":[ {"t":"db","id":"rd", ... ,"color":"l4","fill":"l4"} ]}
```

The new figure takes all elements of the base file, drops them to `muted`, then draws the new elements on top.
`dimBase: false` keeps the base colors.
`remove: ["id"]` drops some base elements.
Do not move old elements: a fixed position is what lets the reader see what is new.

## Icon

```json
{"t":"icon","id":"fw","name":"firewall","x":170,"y":30,"h":60,"text":"WAF","color":"err"}
{"t":"icon","id":"pg","name":"postgres","x":290,"y":30,"h":54,"text":"PostgreSQL"}
```

- `python3 scripts/ve.py --icons` lists both the **194 offline brand SVG logos** (`assets/tech-logos.json`, embedded as base64 dataURL on a dark-mode-safe `lit-light` pill) and the **188 hand-drawn vector icons** (`assets/icons.json`, recolored to the active token).
- `python3 scripts/ve.py --presets` lists the **258 `node` presets** that pair each technology with its domain silhouette and brand logo.
- Inside semantic shapes (`db`, `cache`, `bucket`, `queue`, `pipe`, `gateway`, `service`, `stack`, `window`, `cloud`, `monitor`, `ai`, `frame`, `box`), attach an icon with `"icon": "postgres"` (or `"logo": "postgres"`). Top-level `"iconStyle"` chooses `"brand"` (default), `"vector"`, or `"none"`.
- For standalone `{"t":"icon"}`: set `h` or `w`, the other follows the aspect ratio. `text` is the label below the icon, each line centred under it (`\n` for a second line).
- The vector size is measured on the drawn strokes (invisible click-hitbox rectangles are stripped automatically). Before this fix the tool added a line's `width` to its `x` even when its points ran leftward, so 63 of the 130 icons came out up to half the requested size with the label off-centre or far below.
- `--lib path/to/file.excalidrawlib` loads any extra library, the icon name is the item name in that library.
- Vector icons are recolored to `color` (preserving white inner cutouts in `paper`), so they always match the theme; brand SVG logos sit on a `lit-light` backing pill so dark marks (Kafka, OpenAI, Bash, Apple) stay readable in dark mode without failing `T.audit(svg)`.

## Command line

```bash
python3 scripts/ve.py --check                  # environment: Python, Playwright, Chromium, with the fix command for each
python3 scripts/ve.py a.json b.json            # outputs next to the spec
python3 scripts/ve.py a.json --out /tmp/figs   # outputs elsewhere
python3 scripts/ve.py a.json --open            # render, then open both PNGs in the system viewer
python3 scripts/ve.py a.json --lib aws.excalidrawlib
python3 scripts/ve.py --icons                   # list 194 brand SVG logos + 188 vector icons
python3 scripts/ve.py --presets                 # list 258 technical presets grouped by domain
python3 scripts/ve.py a.json --col 1100          # preview and font check at another column width
python3 scripts/ve.py a.json --style clean --target slide --transparent   # crisp Nunito style, 16:9 slide bounds, alpha PNG
python3 scripts/ve.py a.json --style blueprint --frameless                # sharp CAD schematic, solid frameless PNG
python3 scripts/ve.py a.json --standalone-svg    # embed light/dark CSS tokens directly inside .svg (works on GitHub/Notion)
python3 scripts/ve.py a.json b.json --page bai.html --title "Base64" --caption "Hai hình cho người mới"
python3 scripts/ve.py a.json --extract-labels en # writes a.en.labels.json
python3 scripts/ve.py a.json --lang en           # renders a-en.svg, a-en-light.png ... from that file
python3 scripts/ve.py a.json --source bai.md     # lists numbers in the figure that bai.md does not contain
```

`--col` is for figures that will not sit in the default 666px reading column (a business document, a slide, a wiki page).
Never use it to silence the font check on a figure meant for the site.

`--page out.html` writes one self-contained page (fonts and color tokens inlined, follows the system light or dark theme) with every figure of the run in order, each under "Hình n." and its spec's `caption`, the whole under `--title` and `--caption`.
A `.pdf` name prints the same page to A4 PDF in the light theme.

`--extract-labels LANG` writes `<spec>.<LANG>.labels.json`: a JSON object whose keys are every reader-visible string in the spec (and its `extends` base) and whose values start as the same string.
Translate the values and keep the keys; running it again keeps translations already made and adds new labels.
`--lang LANG` renders with that file, so the spec stays in one language and the output is `<spec>-<LANG>.*` (`a-en-light.png`, the same suffix the docs images use).
Ids, colors, sides and icon names are never translated.
A translated label is often longer: the usual checks (overflow, lifeline crossing) flag it, so widen in the spec, which serves both languages.

`--open` opens the two PNGs of every figure (or the `--page` file) with `open` on macOS, `xdg-open` on Linux, the default app on Windows.

Each figure prints one summary line, its `✗` and `•` lines, then a `→ LOOK:` block with the two PNG paths to open.
Exit code 1 when there is at least one `✗` line, a spec error, or a missing dependency.

A missing Playwright prints the one command that installs it, never a traceback.
Without Playwright's Chromium the tool uses the Chrome or Edge already installed (same SVG; PNG antialiasing may differ by a pixel); only when neither exists does it ask to install Chromium.
The page loads the repo's bundle and fonts through request interception, not a local server, so it renders where binding a port is forbidden (the plugin-eval sandbox).
There is no browser-free mode: the shapes, the text measuring and the SVG come from the real Excalidraw library, which runs in a browser.

## What the tool checks

| Mark | Condition | Fix |
|---|---|---|
| `✗` | Shape expanded by Excalidraw because text does not fit | Set a larger `w`/`h`. When only the height grew, the message tells two cases apart by counting the lines Excalidraw drew: more lines than the spec text means it wrapped, so widen (minimum `w`/`cw` given; a larger `h`/`ch` does not help); the same line count means the box is just too short, so raise `h` to lines × size × 1.35 + 11 (Excalidraw sets Nunito at 1.35 line height: two lines at size 15 need 52, not 48) |
| `✗` / `•` | Text wrapped inside a shape that was tall enough, so the shape did not grow: `✗` when the wrap splits a word (`→16` in a 38-wide cell drew as `→1` over `6`), `•` when it breaks at a space | Widen `w` (`cw`) to the width given, or write the `\n` in the spec where you want the break |
| `✗` | Text overflows its containing shape or the frame | Enlarge the shape, shorten the text |
| `✗` | Smallest text below 8px on screen | Figure too wide: stack vertically or split the figure |
| `✗` | A `code` block's `w` is narrower than its longest line or title | Raise `w` or shorten the line |
| `✗` | A non-token color remains | Only happens with unknown icons: report it |
| `✗` | Spec error: invalid JSON, unknown color or fill token, unknown `t`, missing property, a property of the wrong type (`"w": "120"`), `points` that are not `[x, y]` pairs, duplicate id, arrow end or sequence actor or swimlane node that matches no id, unknown `head`/`tail`, unclosed or stray fragment entry, multi-line message text, unknown icon, circular `extends` | The message names the element (index, `t`, `id`, start of its text) and the valid values |
| `•` | Smallest text below 12px | Compact the figure if possible |
| `•` | Arrow sets `fromAt`/`toAt` without `fromSide`/`toSide`, or uses `route: "hv"`/`"vh"` between parallel sides (`top`/`bottom` or `left`/`right`, causing border-sliding) | Add `fromSide`/`toSide`; use `vhv` between top/bottom edges and `hvh` between left/right edges |
| `•` | Arrow passes through a shape that is not one of its two ends. A `points` arrow counts too: the shapes its first and last points touch are its ends. A `badge` without an `id` counts too (it gets the auto id `badge@x,y`; an id-less badge sitting on an arrow used to be skipped) | For a `from`/`to` arrow the nudge names the first `route`, `bend` or `shift` that clears every shape by 10 units; otherwise `bend`, `route`, or move the shape |
| `•` | One arrow's head lands where another arrow starts (a pair `a → b`, `b → a` is exempt, and so is a chain of two `points` arrows that turns at a joint off every shape border, such as a timeline V where a request reaches the DB lane and the reply leaves at once: 22 such nudges hid the real ones in the timeline lock run) | `fromAt`/`toAt`, another side, or different `points` so in and out have separate spots |
| `•` | A dashed pointer arrow lands on or brushes another arrow's arrowhead (tip/barb within 24–28 units, or shaft within 12 units of the target tip) | Land the pointer near the middle of the target arrow's shaft, well clear of its arrowhead |
| `•` | Two arrows leave the same spot, or reach the same spot, in the same direction, so their first or last segments share one stroke for more than 12 units (a swimlane `vhv` edge and a straight edge both leaving the bottom centre of one node, dbi3 hero run) | `fromSide`/`fromAt` on one of them, or `toAt` for two arriving |
| `•` | An arrowhead is cut or grazed by the border of a box it does not land on (probing both 26 units behind the tip along the shaft and `±8.5` units out along its wings) | Move the frame border 30 or more units clear of the tip, or move the target |
| `•` | Arrow shorter than 22 units, or 64 with `both` or a `tail` (a 50-long two-headed arrow still reads as a diamond): the heads hide the line. A `dot` tail is a pointer's origin and counts as no head, here and in the cut-arrowhead check above, so a `ptr` arrow may start inside its own cell | Move the two shapes apart |
| `•` | Label nearly as long as the arrow carrying it, or a centred bound label overlapping its own arrowhead (leaving under 21 units at the head end) | Move the two shapes apart, shorten the label, float it with `labelDy`/`labelDx`, or turn it into a `note` |
| `•` | Free text overlaps other text or straddles a box border. Two texts also count as overlapping when their drawn glyphs collide by 6+ units both ways, even under the 18% area share: a 47-char `mono` line ran 13 units into a short table title and the tool was silent. Free `mono` text is measured at the width the SVG draws (IBM Plex Mono, 0.6 × size per character), about 20% wider than Excalidraw reports | The nudge gives the `y` (or `x`) that puts it clear: above, below or inside. Or shorten the `mono` line |
| `•` | Free text sits inside a frame-sized shape (3x the text or larger) less than 4 units from its edge: the rough stroke runs through the glyphs and the straddle test misses it | Keep 6+ units clear of the edge, or grow the frame |
| `•` | Free text placed over a solid filled shape or closed polygon fails 3.0:1 contrast in light or dark mode (e.g. `err` or `muted` over `fill-l2` / `fill-warn` in dark mode) | Change the free text's `color` to `ink` |
| `•` | An arrow's line runs through a free text (a `vh` arrow leaving the bottom of a `cells` strip ran down through the strip's caption). A plain `line` counts too, except sequence lifelines (checked by the lifeline row below) and lines inside a 30-unit square (`cross`, `check`): a dashed time guide across every block of a timeline ran through the outcome text placed past its x. A plain `line` is also checked against text inside a shape, such as a `cells` label: a deadline guide ran down through the label of the strip under it; a filled shape drawn after the line hides it and is skipped, so a lane baseline under a filled box stays silent | Move the text beside the strip, or leave from another side; for a guide, end the text 6+ units before the guide's x or end the guide above it |
| `•` | A detached arrow label (`labelAt`/`labelDx`/`labelDy`) rests on an arrow's line, its own or another's, within 1 unit (a two-line label at `labelDy` -22 hung over its own line and the shrunk-box check above hid it) | Raise `labelDy` to the value the message gives (half the label's height + 4) |
| `•` | A hand-placed `cross` or `check` lies on free text (the sequence `fail` X is exempt, it sits in its label's box on purpose) | Move the mark to another corner, or move or shorten the text |
| `•` | Two arrows cross (axes, legend, fork/join bars, arrows into the same shape and muted free lines such as a timeline are exempt) | Reroute one with `bend`, `route` or `fromSide`, or move a shape so the paths do not meet; keep a crossing only when no layout avoids it, and then it is the one thing the reader must not follow by mistake |
| `•` | Free text crosses a shape's border by 3+ units, even when most of it is inside or outside (a table cell's edge through the end of a number) | The nudge gives the `x` or `y` that puts it clear; widen the cell or shorten the text |
| `•` | `--lang`: a translation is 30%+ (and 30+ units) wider than the label it replaces, or a non-`vi` label file still leaves Vietnamese diacritics untouched | Shorten the translation or widen the shape; translate the untouched Vietnamese labels listed |
| `•` | A label lies within 3 units of the hollow ring of a `zero-one`/`zero-many` end | Raise it with `labelDy`, slide it with `labelAt`, or lengthen the edge |
| `•` | A free label touches the bar or crow of an ER end (the last ~24 units of the edge, ~8 units either side of the line) | Slide it with `labelAt` toward the middle, raise it with `labelDy` (-22 on a horizontal edge under ~130 units), or lengthen the edge |
| `•` | A `sequence` message or self-message label runs across a lifeline (measured on Excalidraw's Nunito box, ~20% wider than the drawn glyphs). Fragment guard labels count too (an `else` guard sat on the first lifeline of template 21 and this check missed it) | Shorten the label, drop `n` numbers the text does not cite, or raise `gap` to the width the message gives |
| `•` | More than three accent colors | Remove some colors |
| `•` | A `code` block or `card` beside the main structure has no arrow or note reaching it; a side-by-side pair (same top, same height) counts as one group | Add one dashed arrow from the panel to the part it explains, or drop the panel |
| `•` | Badge numbers skip or repeat | Renumber in one unbroken story order; a repeat is fine only when both badges mark the same step |
| `•` | Strategy `process-flow` `incident` `vulnerability` `concept`: a figure of several parts (3+ regions, or side panels beside a main structure) with no badge | Put ① ② ③ at the top-left of each part, in story order |
| `•` | Text that works as attack input: 16+ identical characters, `\x..` bytes, a shell command, `${jndi:`. `✗` under strategy `vulnerability` | Write the shape of the input (`64 ký tự + "="`, `<payload>`) |
| `•` | Strategy `knowledge-summary` `life-problem` `idea`: an arrow with no label (dashed note pointers excepted) | Label it with the relation (`làm tăng`, `cần`) or the sign (`+`, `-`) |
| `•` | Strategy `knowledge-summary` `note`: more than 9 main shapes | Keep the 4 to 7 on the main claim, or split into overview and zoom |
| `•` | With `--source` or `"source"`: numbers in the figure that the source does not contain (single digits, `cells` ruler indices, strictly intermediate axis/plot ticks, 0-based plot bar endpoint `N-1` when `N` is in source, and strictly intermediate integers of a contiguous `cells` range are skipped while endpoints stay checked; `200 000`, `200_000` and `200,000` match, and so do `200 nghìn` and `200,000`, `3,6 triệu` and `3,600,000`, in either direction). Strategy `incident` or `vulnerability` without a source asks for one | Keep a number only if its arithmetic is in the figure; otherwise take it from the source |
| `•` | Figure shows taller than one screen (900px in the column) | Split it: the nudge names an empty band near the middle where the figure can be cut, between which two labels; for a sequence, repeat the actor row in the second figure |
| `•` | Figure wider than 888 units, so text shrinks below 3/4 | Stack the parts vertically or split: the nudge names an empty vertical band if there is one |
| `•` | Only rounded boxes joined by arrows, and at least one arrow carries no label (`code` blocks do not count; a figure whose every edge names its relation, like a concept map or causal loop, passes) | Reconsider the figure type, or say on each arrow what flows or changes |
| `•` | Semantic shape mismatch: a plain `box` whose label names a known technical component/brand (Postgres, Redis, Kafka, RabbitMQ, Nginx, S3, Prometheus, OpenAI, etc.), an untyped `db` without `kind`/`icon`/`tiers`, an untyped technical `sequence` actor, or an `architecture` figure built solely from generic boxes (non-technical strategies and kernel `lanes` like `page cache` are exempt) | Replace with the suggested semantic macro or `{"t":"node","preset":"..."}` (see `ve.py --presets`), or add `preset`/`kind`/`icon` on the `sequence` actor |

The tool cannot check: whether the figure says the right thing, whether the reader understands it, whether the layout is balanced, whether labels are true.
Those must be checked by eye and by the retell test in `references/review.md`; `evals/` measures the first two across runs.

Text in a figure is never read as a color: `lỗi #1480` or `issue #123` stay as written (they used to crash the render or turn into `var(--ink)`).

An arrow `text` label cuts a gap in its line with an SVG `<mask>`.
The tool writes the shapes inside that mask as `<path>`, not `<rect>`: `precheck.py` reads every `<rect>` as a possible background, mask content included, and failed every dark-mode text under a labelled arrow's box at about 1.2:1.
Do not turn them back into `<rect>`.

That same gate compares `getBBox()` boxes, which are in each element's local space, and Excalidraw wraps every text in a `<g transform="translate(..)">`.
So the tool moves each unrotated text group's translate into the text's own `x`/`y` (same pixels), and puts a `<rect>` in `--pre-bg`, inset 8 units under the rough outline, beneath each `code` block.
Without both, the light text of a `code` block was measured against the page and failed at 1.26:1.

Digits are drawn in Nunito, not Patrick Hand.
Patrick Hand's 9 is a small loop on a short stem: at 8-14px on screen `4096` reads `40%` and `aB3xK9p` is ambiguous (two runs hit it).
So every text that holds a digit becomes a row of `<tspan>` runs: each digit run gets `font-family="Nunito" font-weight="600" font-size="0.92em"`, the rest stays in plain `<tspan>`s in Patrick Hand.
Weight 600 matches Patrick Hand's stroke and 0.92em its digit height, so `4096 byte` still looks like one line of handwriting.
The width stays inside Excalidraw's layout box, which was measured in Nunito 400 (digits 0.60em; here 0.55em), so the overflow checks above still hold.
Every run is a `<tspan>`, not only the digits: `precheck.py`'s contrast and occlusion gates skip a `<text>` that holds a `<tspan>` and measure the tspans, so a bare text node beside one would go unchecked.
Nothing to do in the spec; write numbers as usual.
`code` blocks (IBM Plex Mono) are not touched.
