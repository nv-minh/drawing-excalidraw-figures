# Spec Syntax & CLI Reference (`scripts/ve.py`)

Contents: [Skeleton and Top-Level Keys](#skeleton-and-top-level-keys) · [Common Properties](#common-properties) · [Primitives and Connectors](#primitives-and-connectors) · [System Components](#system-components) · [Data and Time](#data-and-time) · [Prebuilt Diagrams](#prebuilt-diagrams) · [Annotations](#annotations) · [Layout and Reuse](#layout-and-reuse) · [Icons and Presets](#icons-and-presets) · [Command Line](#command-line) · [Automated Checks](#automated-checks)

## Skeleton and Top-Level Keys

```json
{
  "$schema": "../assets/spec.schema.json",
  "_": "free comment, ignored by renderer",
  "caption": "Step 1 sentence printed under --page",
  "strategy": "architecture",
  "layout": "manual",
  "style": "sketch",
  "target": "article",
  "palette": "default",
  "iconStyle": "brand",
  "elbow": true,
  "autoRoute": false,
  "jumps": false,
  "source": "../source.md",
  "elements": [
    { "t": "box", "id": "a", "x": 0, "y": 0, "w": 120, "h": 56, "text": "API" }
  ]
}
```

- **Coordinates:** Excalidraw units, origin top-left (`x` right, `y` down). `x, y` is top-left on every element except `plot` (bottom-left). Draw order follows `elements` order.
- **`$schema`:** Optional `"../assets/spec.schema.json"` enables editor autocomplete and typo checks across all 452 presets, 330 brand logos, 188 icons, 21 shape families, 27 cloud zones, 8 styles, and 13 palettes.
- **`strategy`:** Optional content strategy (`process-flow` `interaction` `incident` `vulnerability` `architecture` `mechanism` `data-model` `decision` `concept` `knowledge-summary` `note` `life-problem` `idea`). See `references/strategies.md`.
- **`layout`:** Optional auto-layout: `"manual"` (default), `"dag-lr"` (left-to-right), `"dag-tb"` (top-to-bottom), `"dag-auto"` (simulates `dag-lr`, `dag-tb`, and serpentine folding against the target column width with label-aware/channel-density-aware gaps and compound cluster-aware zone packing to eliminate overlapping `contains` zones), `"radial"` (concentric BFS rings around explicit `center` or highest-degree hub), `"grid"` (balanced rows/columns with uniform cell sizing), or config object `{"mode":"dag-lr"|"dag-tb"|"dag-auto"|"radial"|"grid","rankGap":112,"nodeGap":60,"pad":24,"align":"center"|"start"|"end","labelAwareGap":true,"center":"hub","radius":220,"ringGap":160,"startAngle":-90,"cols":3,"gapX":80,"gapY":68}`. Lets nodes omit `x, y`; explicit `x, y` pins a node and `dx`/`dy` nudges it.
- **`style`:** `"sketch"` (default, Patrick Hand + `rough: 1`), `"clean"` (`rough: 0` + Nunito + auto 10px elbow corners), `"blueprint"` (`rough: 0` + sharp schematic rects + 4px corners), `"modern-saas"` (`rough: 0` + Nunito + 12px elbows + soft shadows + `dot-grid` canvas), `"whiteboard"` (Patrick Hand + `rough: 2`), `"polished"` (gradient cards + `elevation: 1`), `"hatch"` (hatched blocks and zones, colored icon tiles) or `"colorful"` (pastel blocks, dashed zones, automatic legend). The last two bring `palette: "excalidraw"` and `colorMode: "role"`; any key you write wins over what the style brings.
- **`target`:** `"article"` (default `666px` col, max `888×900`: README, lesson, report, wiki page), `"docs"` (`1040px`, max `1280×960`: a page as wide as the figure), `"slide"` (`1180px`, max `1280×680`), `"wide"` (`1200px`, max `1440×960`), `"og"` (`1200×630` social share card).
- **Multi-format specs & project config:** `ve.py` reads `.json`, `.yaml`/`.yml`, and compact `.ve` Architecture DSL files natively (`--emit-dsl [PATH|-]` converts any spec or import into `.ve` DSL). Place a `ve.config.json` or `.verc.json` in your repo root (or pass `--config PATH`) for default `style`, `palette`, `colorMode`, `canvasBg`, `variant`, `target`, `scale`, `standaloneSvg`, `transparent`, `frameless`, `mdDialect`, `auditVisual`, `strict`, `outDir`, `lang`, and `brand`.
- **`palette`:** `"default"`, `"warm"`, `"slate"`, `"ocean"`, `"pastel"`, `"cloud-vivid"`, `"nord"`, `"catppuccin"`, `"tokyo-night"`, `"solarized"`, `"forest"`, `"okabe-ito"`, `"excalidraw"` (white paper), or path to a custom WCAG-checked palette JSON file.
- **`colorMode` / `canvasBg` / `variant`:** `colorMode`: `"minimal"` (default, ≤3 accents) | `"cloud"` (auto category colors) | `"provider"` (AWS/GCP/Azure/K8s/OSS colors) | `"tier"` (client→edge→compute→data) | `"role"` (one hue per `category`, no cap); `canvasBg`: `"plain"` | `"dot-grid"` | `"grid"` | `"blueprint"`; `variant`: `"silhouette"` | `"tile"` | `"card"` | `"badge"` | `"iso"`.
- **`header` / `footer` / `autoLegend`:** `header`: string or `{"title","subtitle","badge","color"}` title banner above canvas; `footer`: string or `{"text","source","right","color"}` bar below canvas; `autoLegend`: `true | "bottom" | "right" | false` auto-builds a deduplicated legend from active categories (a category drawn in several colors is left out), colors, and `edgeKind`s.
- **`iconStyle`:** `"brand"` (default, offline colored SVG logos on dark-safe `lit-light` pills, fallback to vector), `"vector"` (recolored monochrome Excalidraw strokes), or `"none"` (silhouette only). Default of `hatch`: a line icon in the tile's hue (products without a drawing get the one of their kind); `"brand"` there puts the real logo on the tile, except logos the dark theme would swallow.
- **Connectors & export flags:** `elbow: true` / `corner: N` (round 90° turns), `autoRoute: true` (steers `from`/`to` arrows around obstacles), `autoSpread: true` (default on; spreads multiple unpinned arrows on one edge), `jumps: true` (6px bridge arcs at arrow crossings), `transparent: true`, `frameless: true`, `standaloneSvg: true`.
- **Series, storytelling & verification:** `extends`, `dimBase` (default `true`), `remove: ["id"]`; `steps` (array of step objects `{"title","show":[...],"highlight":[...],"dim":[...],"hide":[...],"cumulative":true,"replace":false}` for progressive `--steps` slide decks); `animate` (`"flow"|"pulse"|"steps"` or `true` for CSS-animated SVGs); `source` (relative path to source text for number verification); `caption`.

## Common Properties

| Property | Values | Notes |
|---|---|---|
| `color` | neutral: `ink` `muted` `line` `l2` · hues: `l3` teal, `l4` blue, `l6` violet, `l7` deep violet, `err` red, `warn` amber, `node` green, `heap` brown, `hot` pink, `orange` `cyan` `emerald` `indigo` `magenta` `gold` · `lit-dark` `lit-light` (+ aliases `aws`, `gcp`, `azure`, `blue`, `green`, `purple`, ...) | Token names & aliases only (no hex). Default `ink`. `warn` text renders as `ink` automatically for WCAG contrast |
| `fill` | `soft` or `l2` `l3` `l4` `l6` `l7` `err` `warn` `node` `heap` `hot` `orange` `cyan` `emerald` `indigo` `magenta` `gold` `lit-dark` `lit-light` (+ matching aliases) | Empty = transparent. Same-token label over a solid fill auto-switches to `ink` when contrast `< 3.5:1` in either theme. Never place text inside `lit-*` fills |
| `category` | any short text: `"compute"`, `"storage"`, `"Billing"` | What the hue of the shape stands for under `colorMode: "role"`. `node` presets and semantic shapes already have one. Members share one hue (a `color` on any member sets it) and one legend entry |
| `shadow` / `variant` | `shadow`: `true | "soft" | "hard" | false` · `variant`: `silhouette | tile | card | badge | iso` | Tokenized subtle drop shadow underneath shapes; switches display chrome on `node`/`cloudsvc` |
| `fillStyle` | `solid` (default) `hachure` `cross-hatch` | `hachure` for countable items / waste; `solid` for regions/states. With `surface: "hatch"` filled shapes are hatched unless you write `"solid"` |
| `dashed` / `dotted` | `true` | Stroke style |
| `weight` | number (default `2`) | Use `4` for bold emphasis; keep `2` on short arrows |
| `size` | number | Default `20` inside shapes, `16` on arrows |
| `textColor` / `labelColor` | token name | Overrides text color (use `"ink"` for multi-line text inside accented boxes/spans) |
| `rough` / `opacity` / `ghost` | `0–2` (default `1`) · `0–100` · `true` | `rough: 0` for straight level reference lines; `ghost: true` draws borderless background bands |
| `id` | unique string | Required on arrow targets and components/data blocks. Free `text` cannot be an arrow target |
| `icon` / `logo` | logo or icon name | Attaches badge on components, `box`, `frame`, `doc`, `sequence` actors, `swimlane` nodes |
| `iconPos` / `iconSize` | `tr` `tl` `br` `bl` `top-right` `top-left` `bottom-right` `bottom-left` `top` `left` `badge` · number | Controls badge placement and size |
| `tag` / `tags` | `"PRIMARY"` or `[{"text":"×3","color":"l4","pos":"tl"}]` | Status/metric pills auto-positioned clear of icons and grouped in `.excalidraw` |
| `step` | integer `≥ 1` or `[1, 3]` | Progressive `--steps` reveal order on any element/arrow (arrows also draw numbered badge; `sequence` keeps numeric px row spacing) |
| `link` | `https://...`, `#fragment`, or relative path (`<= 2048` chars) | Safe clickable SVG `<a>` link (`target="_blank" rel="noopener noreferrer"`) validated via `is_safe_svg_href` and propagated to `.excalidraw` |
| `tooltip` | plain text string (`<= 500` chars) | Native SVG `<title>` + floating hover card in `--interactive` HTML Explorer (`customData.veTooltip` in `.excalidraw`) |

## Primitives and Connectors

### `box`, `ellipse`, `diamond`
`{"t":"box","id":"svc","x":320,"y":78,"w":150,"h":64,"text":"Order Service","color":"l4","fill":"l4"}`
Optional: `text` (`\n` line breaks), `sub` (smaller grey line under the text), `textColor`, `sharp` (`box` only), `align` (`left|center|right`), `valign` (`top|middle|bottom`), `icon`/`logo`, `iconPos`, `iconSize`, `tag`/`tags`.
*Sizing:* Excalidraw expands undersized shapes (`✗`). Give `diamond`/`ellipse` `~2×` text width & height; count ALL-CAPS monospace/commands at `0.65 × size` per char.

### `arrow`
```json
{"t":"arrow","from":"svc","to":"pg","text":"2. INSERT","color":"hot","elbow":true,"step":2,"protocol":"SQL"}
{"t":"arrow","points":[[132,52],[210,60],[226,118]],"smooth":true,"color":"warn"}
```

| Property | Meaning |
|---|---|
| `from` `to` | Target IDs (endpoints clip accurately to box/ellipse/diamond borders; `from == to` draws top-right self-loop) |
| `fromSide` `toSide` | Pin edge: `top` `right` `bottom` `left` |
| `fromAt` `toAt` | `0..1` along edge (default `0.5`). Always pair with `fromSide`/`toSide` |
| `route` `shift` `clearance` | `hv` `vh` (one corner; without `fromSide`/`toSide` it uses the sides that face the corner), `hvh` `vhv`, U-detours `u-top` `u-bottom` `u-left` `u-right` (`clearance` default `36`), obstacle-avoiding `auto` (with A* fallback), or explicit Orthogonal A* `astar` (Hanan grid + corridor separation) |
| `elbow` `corner` | `elbow: true` (`corner: 10`) rounds 90° orthogonal bends with tangent arcs |
| `bend` | Curve offset in units (use identical `bend` on opposite pair arrows) |
| `step` `stepColor` `stepAt` | Circular numbered step badge on the edge (`① ②`); keeps off the arrow's own `text` unless `stepAt` places it |
| `pill` `protocol` `labelStyle` | Rounded chip on wire (`protocol: "gRPC"`, `pill: "TLS"`, or `labelStyle: "pill"`); auto-docks beside `step` |
| `double` `jump` | `double: true` dual-rail arrow (replication, mTLS); `jump: true` 6px crossing bridge arc |
| `edgeKind` `traffic` | `edgeKind`: `sync` `async` `stream` `mtls` `encrypted` `realtime` `replication` `fallback` `error` (`mtls`/`encrypted` draws padlock glyph) · `traffic`: `high` (`3.5`) `medium` (`2.2`) `low` (`1.2`) |
| `points` `smooth` | Explicit coordinate path (`smooth: true` rounds into curve) |
| `head` `tail` `both` | `arrow` `triangle` `dot` `bar` `none` · ER: `one` `many` `one-many` `zero-one` `zero-many` `exactly-one` (`barGap` default `22`) · UML: `inherit` `compose` `aggregate` `circle` · `both: true` |
| `text` `labelColor` | ≤3 words (`\n` allowed) |
| `labelAt` `labelDx` `labelDy` | Detaches label as free text beside path (`0..1` fraction or `>1` units from start; on horizontal segments use `|labelDy| ≥ half-height + 4`: `15` for 1 line, `26` for 2 lines at size 16) |
| `id` `axis` | `id` lets a `note` point at arrow midpoint; `axis: true` exempts scale arrows from relation-label lints |

### `fanout`, `fanin`, `pair` (High-Level Connectors)
```json
{"t":"fanout","from":"lb","to":[{"id":"s1","text":"/orders"},{"id":"s2","text":"/items"}],"color":"l4","step":2,"corner":10}
{"t":"fanin","from":["s1","s2","s3"],"to":"pg","text":"SQL","labelStyle":"pill"}
{"t":"pair","from":"api","to":"rd","req":"GET","res":"HIT 2ms","color":"l4","resColor":"node"}
```
- `fanout`: shared trunk + spine fanning to `to` (list of IDs or `{"id","text","color","dashed","step","pill","protocol","double","dotted"}`).
- `trunk`: a `fanout` drawn as a metro line, with a dot at each junction (`dir`: `right` `left` `up` `down`).
- `fanin`: merges `from` list into one spine entering `to` with a single bound trunk arrowhead.
- `pair`: parallel (or `curved: true` symmetric) request/reply arrows (`req`, `res`, `reqColor`, `resColor`, `reqDashed`, `resDashed`, `reqStep`, `resStep`, `reqPill`, `resPill`).

### `line`, `text`, `image`, `anchor`, `raw`
- `line`: `{"t":"line","points":[[x,y],...],"closed":true,"smooth":false,"fill":"soft","weight":3}`. Straight by default; `closed: true` makes fillable polygons (buckets, funnels, wedges).
- `text`: `{"t":"text","x":392,"y":22,"text":"...","align":"center","mono":true,"size":18}`. `align: "center"` anchors `x` at horizontal centre; `mono` width ≈ `chars × size × 0.6`.
- `image`: `{"t":"image","x":0,"y":0,"w":80,"h":50,"fileId":"shot","dataURL":"data:image/png;base64,..."}` embeds a picture. Arrows cannot end on it: lay an `anchor` over it.
- `anchor`: an invisible box (`x y w h`, `shape: "ellipse"`) that arrows and notes can point at by `id`.
- `raw`: `elements`, a list of native Excalidraw elements copied into the scene as they are (`x`, `y` required but unused).

## System Components

All components accept `id x y w h text sub color fill textColor icon/logo iconStyle iconPos iconSize tag/tags variant shadow`, emit native `.excalidraw` `groupIds`, and support arrow bindings. Full 22-domain / 452-preset table: `references/component-catalog.md`.

| `t` | Draws | Key Own Properties |
|---|---|---|
| `node` | Preset shorthand for **452 technologies** (+225 aliases, incl. 170 AWS/GCP/Azure) | `preset` (required), `variant` (`silhouette`/`tile`/`card`/`badge`/`iso`); overrides any prop |
| `cloudsvc` | Native AWS / GCP / Azure provider-idiom service | `provider` (`aws`/`gcp`/`azure`), `service`, `variant` (`silhouette`/`tile`/`card`/`badge`/`iso`) |
| `hexagon` `octagon` `parallelogram` `trapezoid` `chevron` `stadium`/`pill` `cylinder` `banner` | Geometric flowchart & architecture silhouettes | `kind` (`flat`/`pointy` on `hexagon`), `chamfer`, `skew`, `inset`/`inverted`, `dir` (`right`/`left`/`down`), `capRatio`, `both` |
| `isostack` `actor` `comparison` | 2.5D stacked isometric planes · 6 persona silhouettes · comparison matrix | `layers`/`planeH`/`depth`/`leaders` · `role` (`user`/`developer`/`admin`/`bot`/`team`/`attacker`) · `columns`/`rows` |
| `db` | Persistent data store | `kind`: `sql` (3 discs, default `tiers: 3`), `doc`, `kv`, `col`, `ts`, `blob`, `search`, `vector`, `graph`, `disk`; `labelPos: "below"|"inside"` |
| `cache` | In-memory RAM slab + bolt | `bolt` (default `true`), `sub` |
| `bucket` | Tapered trapezoid object bucket | `sub` |
| `queue` | Open-ended horizontal EIP channel | `kind`: `fifo` `pubsub` `dlq`; `items: [{"color":..,"text":..}]` or `n`; `labelPos: "above"` |
| `pipe` | Horizontal partitioned stream cylinder | `segments: N`, `labelPos` |
| `gateway` / `lb` | Edge / routing / security control | `kind`: `lb` `gateway` `waf` `auth` `dns` `mesh` `ratelimit` `breaker`; `sub` |
| `service` | Compute unit | `kind`: `api` `fn` `worker` `cron` `container` `cdc` `lock` `vault` `etl` `tool`; `replicas` (>1 draws offset stack), `sub` |
| `stack` | Offset replica stack | `n` (default `3`), `sub` (front anchor stays level; `right`/`top` clear offset backs) |
| `window` | Client UI / device | `kind`: `browser` `mobile` `terminal` `iot`; `title` |
| `cloud` | External SaaS / CDN | `kind`: `cloud` `cdn`; `dashed` |
| `monitor` | Observability sink | `kind`: `metrics` `logs` `trace` `alert`; `sub` |
| `ai` | AI / LLM / Agent card | `kind`: `llm` `agent` `embed` `guardrail`; `sub` |
| `rack` | Hardware / GPU / VM / Bastion | `kind`: `server` `gpu` `vm` `bastion`; `labelPos` |
| `net` | L2/L3 network & perimeter | `kind`: `router` `switch` `firewall` `vpn` `nat`; `labelPos` |
| `eip` | EIP messaging mechanics | `kind`: `router` `splitter` `aggregator` `filter` `wiretap` `webhook`; `labelPos` |
| `repo` | DevOps / Git / CI-CD / Registry / Flag | `kind`: `git` `pipeline` `registry` `flag`; `labelPos` |
| `lake` | Data platform / BI / Feature Store | `kind`: `warehouse` `lakehouse` `bi` `featurestore`; `labelPos` |
| `ledger` | Blockchain / WAL / Merkle tree | `kind`: `blockchain` `wal` `merkle`; `labelPos` |
| `cluster` | CNCF Pod / Control Plane / Node Group | `kind`: `pod` `controlplane` `nodegroup`; `labelPos` |
| `bus` | Event Bus / WebSocket / Ring Buffer | `kind`: `eventbus` `socket` `ipc`; `labelPos` |
| `person` / `doc` | Stick figure (`h` only) / folded sheet | Standalone macros (not `node` presets) |
| `frame` | Boundary / cloud zone container. In `colorful` a dashed outline, or a pale panel with `fill`; in `hatch` the innermost zones are hatched | `title` (`\n` line breaks) `titleColor` `sub` `zone` (`vpc` `subnet-public` `subnet-private` `dmz` `cluster` `region` `az` `external` `aws-account` `aws-vpc` `aws-az` `gcp-project` `gcp-vpc` `azure-vnet` `k8s-namespace`) `contains` (auto-fit child IDs, supports nesting!) `padding`/`padX`/`padY`/`padTop`/`padBottom`/`padLeft`/`padRight` `dashed` `icon` `tag` |
| `cloudzone` | Cloud provider zone alias (`frame`) | Same as `frame` with built-in provider logos & styling for `aws-account`, `aws-vpc`, `aws-az`, `gcp-project`, `gcp-vpc`, `azure-vnet`, `k8s-namespace` |
| `c4` | C4 Model element | `kind`: `person` `system` `container` `component` `external` `boundary`; `title`, `tech`, `desc`, `badge`, `tags`, `contains` (for `boundary`) |
| `k8s` | Kubernetes resource & namespace | `kind`: `ingress` `svc` `deployment` `pod` `statefulset` `pvc` `secret` `configmap` `cronjob` `namespace`; `title`, `replicas`, `contains` (for `namespace`) |
| `boundary` | Trust boundary divider + pill | Vertical (`x`, `y1`, `y2`), horizontal (`dir:"x"`, `x1`, `x2`, `y`), or `between: ["id1","id2"]` (`extend`, `text`, `color`, `labelPos`) |
| `callout` | Magnifier zoom cone | `from`, `to` (overview node → detail `frame`), `color`, `weight` |

## Data and Time

- **`cells`** (`<id>.<i>`): `cw`, `ch`, `dir` (`row`|`col`), `labels`, `widths`, `index` (`true` or list with `""` skips; leave 24u headroom), `marks: {"i": {"color","fill","fillStyle","dashed","textColor"}}`, `size` (18), `title`. Estimate `cw ≈ chars × size × 0.52 + 16`.
- **`grid`** (`<id>.<r>.<c>`): `cw`, `ch`, `rows`, `marks: {"r,c": {...}}`, `size` (16).
- **`table`** (`<id>.<r>`, `<id>.<r>.<c>`, header `<id>.h.<c>`): `cols`, `rh` (38), `head`, `rows`, `marks: {"r"` or `"r,c": {...}}` (prefer `fill`/`textColor`, keep borders `ink`), `title` (28u above top-left).
- **`entity`**: `w`, `name`, `fields` (height = `50 + max(24, round(size×1.45)) × len(fields)`; field `i` at default size 16 is centred at `y + 51 + 20i`).
- **`code`** (`<id>.line.<N>`): dark-theme code panel, `title`, `text`, `w` (auto `chars × 0.52 × size × 1.24 + 36`), `color` (border & highlight accent), `size` (15), `lineNumbers: true` (gutter + vertical divider), `startLine` (integer `≥ 1`, default `1`), `highlight: [N, ...]` (1-based line numbers shaded with accent left bar), `diff: true` (tints `+` in `node`, `-` in `err`, `@@` in `l4`/`l2`). Every line registers anchor `<id>.line.<N>` (starting at `startLine`) for direct arrow, `callout`, or `note` targeting. Line `i` centre ≈ `y + (38 if title else 12) + 18.75i + 9.4`.
- **`axis`**: `x`, `y`, `length`, `gap` (set explicitly to align with cells/bars), `ticks` (`""` draws bare tick), `label`, `dir: "x"|"y"`.
- **`span`**: horizontal (`x1`, `x2`, `y`, `side: "above"|"below"`) or vertical (`dir: "y"`, `x`, `y1`, `y2`, `side: "left"|"right"`), `text`, `color`, `textColor`.
- **`plot`**: `x, y` = **bottom-left**; `w`, `h`, `ylabel`, `max`, `xmax`, `bars: [{"label","value","color","fill","fillStyle","text","textColor"} | {"gap":true}]` (targets `<id>.<i>`), `lines: [{"points":[[x,y],...],"color","label","smooth":false}]`, `thresholds: [{"value","label"}]` (label extends right of `w`), `xticks: [{"at":0.5,"label"}]`, `yticks: [{"value":50,"label"} | {"at":1,"label"}]`.
- **`bar`**: Multi-series bar chart (`x, y` top-left): `w`, `h`, `dir: "vertical"|"horizontal"`, `stacked: true`, `title`, `unit`, `series: [{"label","color"}]`, `bars: [{"label","value"|"values","color"}]`.
- **`donut`**: Donut / pie chart (`x, y` top-left): `r`, `innerRatio` (`0` = full pie), `title`, `centerLabel`, `centerSub`, `legend: "right"|"bottom"|"none"`, `slices: [{"label","value","color"}]`.

## Prebuilt Diagrams

### `sequence`
`{"t":"sequence","x":0,"y":0,"gap":210,"step":54,"aw":130,"actors":[...],"messages":[...]}`
- **Actors:** `{"id","label","preset","kind","icon","color"}` (`\n` allowed; typed actors bottom-align lifelines).
- **Messages:** `{"from","to","text","n","dashed","color","head","weight","fail","self","lost","sync","async","activate","deactivate","activateColor"}`.
  - `sync: true` → filled UML `triangle` head; `async: true` → open dashed arrow; `lost: true` → stops short with X (timeout; does not open activation).
  - **Activation bars:** inline `"activate": true` (opens on target; or on sender for `self`) / `"deactivate": true` (closes on sender), OR standalone entries `{"activate":"id","color":"l4"}` / `{"deactivate":"id"}`. Nested activations stagger `+6px` horizontally; arrowheads auto-dock to bar edges.
- **Fragments & helpers (in `messages`):** `{"alt"|"opt"|"loop"|"par"|"group"|"break"|"critical": "cond", "over": [...], "color": "muted"}`, `{"else": "cond"}`, `{"end": true}`, `{"divider": "title"}`, `{"delay": "15m later"}`, `{"note": "text", "over": ["a","b"], "color", "fill"}` (`\n` auto-grows height). Use round brackets inside guard text, never `[...]`.

### `swimlane`
`{"t":"swimlane","x":0,"y":0,"dir":"vertical","laneW":210,"rowH":128,"headH":40,"lanes":[...],"nodes":[...],"edges":[...]}`
- **Direction:** `dir: "vertical"` (default, columns use `row`) or `dir: "horizontal"` (stacked rows use `col`, left-to-right flow).
- **Lanes:** `{"id","label","w","h","fill","color"}`.
- **Nodes:** `{"id","lane","row","col","kind","preset","icon","text","w","h","dx","dy","n","badgeColor","tag","tags","color","fill","dashed","textColor"}`.
  - `kind`: `step` (default), `decision`, `merge`, `start`, `end`, `bar` (parallel fork/join), `person`, or any semantic macro (`db`, `cache`, `bucket`, `queue`, `pipe`, `service`, `gateway`, `window`, `cloud`, `monitor`, `ai`, etc.). Two columns in one lane: widen lane + set `dx` `±offset`.
- **Edges:** accept all `arrow` props; auto-routed cleanly across lanes and around below-labels.

### `uml`, `state`, `gantt`, `mindmap`
- **`uml`**: Auto-sized 3-compartment UML box (`kind`: `class` | `interface` | `abstract` | `component`), `title`, `attributes: [...]`, `methods: [...]`, `stereotype`, `color`, `fill`.
- **`state`**: UML state machine primitive (`kind`: `state` | `initial` | `final` | `choice` | `composite`), `title`, `entry`, `do`, `exit`, `actions: [...]`, `contains: [...]` (auto-fit composite region), `history: true|"deep"` (property on `composite`, not a `kind`).
- **`gantt`**: Roadmap / schedule (`w`, `title`, `unit`, `today`, `tasks: [{"id","label","start","end","group","color","milestone":true,"dependsOn":...}]`). Task IDs are arrow-targetable.
- **`mindmap`**: Collision-free branching map (`layout: "radial"|"right"|"left"`, `root: {"id","label"}`, `children: [{"id","label","color","children":[...]}]`).

### `matrix`, `funnel`, `trace`, `sankey`, `wireframe`
- **`matrix`**: 2×2 quadrant / priority matrix (`w` default `520`, `h` default `380`, `title`, `titleColor`, `xAxis` / `yAxis` as string or `{"label","low","high"}`, `quadrants` as 4-item list `[tl,tr,bl,br]` or dict `{"tl"|"tr"|"bl"|"br": {"title","sub","color","fill"}}`, `items: [{"id","label"|"text","x","y","quadrant":"tl"|"tr"|"bl"|"br"|0..3,"color","fill"}]` with normalized `x, y` in `0..1`). Item anchors: `<item.id>` and `<id>.<item.id>` (or `<id>.<i>`).
- **`funnel`**: Tapered multi-stage conversion / pipeline funnel (`w` default `460`, `h`, `title`, `titleColor`, `showRates` default `true`, `unit`, `stages: [{"id","label"|"text","value","note","color","fill","textColor"}]`). Auto-computes stage-to-stage conversion rate pills and highlights the steepest drop-off in `err`. Stage anchors: `<id>.<i>`, `<stage.id>`, `<id>.<stage.id>`.
- **`trace`**: Distributed tracing / OpenTelemetry span waterfall (`w` default `680`, `title`, `titleColor`, `unit` default `"ms"`, `totalMs`, `labelW`, `rowH` default `34`, `spans: [{"id","service","op"|"label","start","duration","depth","status":"ok"|"error"|"warn","color","fill"}]`). Span anchors: `<id>.<i>`, `<span.id>`, `<id>.<span.id>`.
- **`sankey`**: Multi-column weighted flow diagram (`w` default `660`, `h` default `360`, `title`, `titleColor`, `unit`, `nodeW` default `22`, `nodes: [{"id","label"|"text","col","color","fill"}]`, `flows: [{"from","to","value","label","color","fill"}]`). Node anchors: `<node.id>`, `<id>.<node.id>`.
- **`wireframe`**: Low-fidelity UI mockup (`device`: `"browser"|"mobile"|"tablet"|"modal"`, `w`, `h`, `title`, `titleColor`, `url`, `sections` or `blocks`: `[{"id","kind":"nav"|"header"|"hero"|"sidebar"|"cards"|"form"|"table"|"chart"|"list"|"cta"|"footer"|"split","label"|"text","items":[...],"cols","h","color","fill"}]`). Section anchors: `<id>.<sec.id>` (or `<id>.<i>`).

### `context_window`, `packet`, `radar`, `datastruct`, `isoscene` (v7)
- **`context_window`**: LLM token budget & context window breakdown (`w` default `620`, `h` default `52`, `maxTokens`, `title`, `segments: [{"id","label","tokens","color","fill"}]`). Auto-emits callouts for narrow segments + `<id>.<seg.id>` anchors.
- **`packet`**: Binary protocol header / memory page dissector (`w` default `640`, `bitsPerRow` default `32`, `rowH` default `44`, `title`, `fields: [{"id","label","bits","sub","color","fill"}]`). Auto-draws bit ruler + `<id>.<field.id>` anchors.
- **`radar`**: Concentric Tech Radar quadrant (`r` default `165`, `title`, `rings`, `quadrants`, `legend` default `true`, `blips: [{"id","label","quadrant":0..3,"ring":0..3,"status":"stable"|"new"}]`).
- **`datastruct`**: Memory & pointer visualizer (`kind: "btree"|"lsm-levels"|"linked-list"|"ring-buffer"|"hash-table"`, `title`, plus `nodes`/`links` for `btree`, `levels` for `lsm-levels`, `items`/`head`/`tail` for `linked-list`/`ring-buffer`, `buckets` for `hash-table`).
- **`isoscene`**: True 2:1 dimetric 2.5D Cloudcraft-style multi-tier isometric scene (`originX`, `originY`, `cellW`, `cellH`, `slabDepth`, `tierGap`, `planes: [{"id","label","sub","cols","rows","color","fill","nodes":[...]}]`, `edges: [{"from","to","label","edgeKind","dashed","color"}]`). Painter-sorted 3-face extruded prisms + brand icons + cross-plane risers.

### `flow`, `tree`, `ring`, `lanes`, `start` / `end`
- **`flow`** (`<id>.<i>`): `title`, `w`, `gap` (56), `start` (1), `exampleX`, `exampleMono`, `steps: [{"title","text","example","color","fill","dashed","edge","edgeColor","edgeDashed","badgeColor","textColor"}]`.
- **`tree`**: `nw`, `nh` (= tallest node height), `dx`, `dy`, `dir: "down"|"right"`, `lines: true`, `edgeColor`, `root: {"text","shape","w","h","color","fill","edge","edgeColor","edgeDashed","id","children":[...]}`.
- **`ring`**: `cx`, `cy`, `r`, `ticks: [{"angle","label"}]`, `arcs: [{"from","to","color","label"}]`, `nodes: [{"id","angle","label","color","dashed","d"}]` (0° = top, clockwise).
- **`lanes`**: `w`, `labelW`, `lanes: [{"id","label","h","fill"}]`.
- **`start` / `end`**: pseudo-state filled dot (`d: 22`) and ringed dot (`d: 26`).

## Annotations

- **`note`**: `x, y, text, to, toSide, fromSide, fromAt, toAt, route, shift, head, weight, bend, align, color` (keep ≥45u from target).
- **`badge`**: `x, y, n, color, d` (default `30`; start at `x ≥ 6`; heading at `x + d + 6`).
- **`steps`**: `x, y, title, items` (strings or `{"text","color"}`).
- **`card`**: `x, y, title, text, mono` (auto-width covers 1× DPR monospace headroom).
- **`legend`**: `x, y, dir: "y"|"x", gap: 28, title, box: true, cols: N, items: [{"kind":"box"|"line"|"dashed"|"double"|"dot"|"icon","icon","color","fill","label"|"text","line","head","dashed","dotted","weight","shape"}]`.
- **`brace`**: Typographic curly brace `{ }` (`side: "left"|"right"|"top"|"bottom"`, explicit `x,y,w,h` or auto-spanning `targets: ["id1","id2"]`, `text`, `sub`, `color`).
- **`sticky`**: Folded-corner sticky note (`x, y, w, title, text, author, color, fill`).
- **`bubble`**: Speech or thought callout bubble (`x, y, w, text, to: "targetId"` or `tail: "tl"|"tr"|"bl"|"br"|"left"|"right"|"thought"`, `color`, `fill`).
- **`cross` / `check`**: place at shape corner clear of titles/text.

## Layout and Reuse

- **Auto-layout (`dag-auto`, `dag-lr`, `dag-tb`, `radial`, `grid`, `bento`):** Set top-level `"layout"` to `"dag-auto"`, `"dag-lr"`, `"dag-tb"`, `"radial"`, `"grid"`, or `"bento"` (or config dict `{"mode","rankGap","nodeGap","pad","align","labelAwareGap","center","radius","ringGap","startAngle","cols","gapX","gapY","rowH","width"}`) to lay out all nodes automatically without coordinates, including 12-column Bento grid occupancy packing (`colSpan`/`rowSpan`), DFS cycle breaking, crossing minimization, label-aware inter-layer gaps (`labelAwareGap`), compound cluster-aware zone packing (zero overlapping `contains` zones), concentric BFS `radial` rings, balanced `grid` columns, and back-edge routing. Explicit `x, y` pins specific nodes; `dx`/`dy` nudges auto-placed nodes.

- **Relative placement:** Any element can specify horizontal (`rightOf` / `leftOf`) AND/OR vertical (`below` / `above`) anchors simultaneously! Also supports `gap`, `gapX`, `gapY`, `relGap`, `alignX`/`alignY`/`alignLeft`/`alignRight`/`alignTop`/`alignBottom`, `centerX`/`centerY` (list of IDs), and `dx`/`dy`. `below` clears bottom labels on semantic shapes; auto-fit `frame(contains=[...])` resolves topologically so elements can anchor relative to a frame and outer frames always draw underneath inner frames.
- **`row` / `col`:** `{"t":"row","x":0,"y":110,"gap":50,"elements":[...]}` — auto-measures child macros and registers all child IDs for `frame(contains=...)` and `boundary(between=...)`.
- **`group`:** `{"t":"group","dx":420,"dy":0,"prefix":"2","dim":true,"elements":[...]}` — translates, prefixes IDs, and dims strokes/fills/badges/connectors together.
- **`extends`:** `{"extends":"base.json","dimBase":true,"remove":["id"],"elements":[...]}` — progressive series without moving base coordinates.

## Icons and Presets

- **`icon`** on its own: `{"t":"icon","id":"fw","name":"firewall","x":170,"y":30,"h":60,"text":"WAF","color":"err"}` (set `w` or `h`, aspect preserved).
- Catalogs: **452 presets** (`ve.py --presets`, across 22 domains incl. 170 AWS/GCP/Azure + 24 AI/Agentic & Edge Hardware), **330 brand SVG logos** (`assets/tech-logos.json`), **188 vector icons** (`assets/icons.json`), plus `--lib extra.excalidrawlib`.
- **v7 Surface, Anatomy & Smart Connectors:** Style `"polished"` (gradient + `elevation: 1` + `auto-halo` + `fontPreset: "technical"` + `dot-grid`), top-level/element `surface` (`"flat"|"gradient"|"glass"|"hatch"`), `elevation` (`0..3`), `glow`, `ribbon`, `fontPreset` (`"auto"|"technical"|"editorial"|"mono-tech"`), `fontWeight`, production card `metrics` / `tech` / `statusDot` / universal `replicas` / named `ports` (`nodeId:portId` anchors) / `badgePos` (`"corner"|"top-right"|"none"`) / ER field anchors (`entity.field`), plus `route: "spline"`, `labelStyle: "auto-halo"`, `t: "trunk"` metro bus, UML/ER heads (`hollow-triangle`, `diamond-filled`, `diamond-hollow`, `crow-*`, `cross`), and pure-CSS `--animate packets`.

## Command Line

Install console entry points once with `pipx install -e .` (or `uv tool install -e .` / `pip install -e .`) to invoke `ve` and `ve-mcp` anywhere, or run `python3 scripts/ve.py` directly (`configs/mcp/` ships ready-made client configs for Claude Desktop, Cursor, Antigravity, and VS Code).

```bash
python3 scripts/ve.py --check                         # verify Python, Node, bundle freshness, Playwright, Chromium
python3 scripts/ve.py a.json --dry-run --strict       # instant pure-Python validation incl. how small the text gets (<0.2s, no Chromium)
python3 scripts/ve.py a.json --fix [--fix-in-place | -o out.json] [--fix-aggressive] [--dry-run] [--json]
python3 scripts/ve.py a.json b.json --out DIR         # batch render (reuses single warm Excalidraw tab)
python3 scripts/ve.py --daemon-start                  # start warm Chromium daemon (--daemon-status / --daemon-stop)
python3 scripts/ve.py a.json --daemon [--daemon-idle-timeout 300]  # sub-second warm render (auto-starts daemon)
python3 scripts/ve.py a.json --watch                  # keep Chromium warm & auto-rebuild on save
python3 scripts/ve.py a.json --studio --port 4321     # Live Preview Studio v3 (drag, resize, connect, inspector with color and fill, undo/redo, Auto-Fix, import, .png)
python3 scripts/ve.py a.json --sync-layout a.excalidraw [--in-place | -o out.json] [--no-sync-size] [--detach-relative]
python3 scripts/ve.py --scan REPO_DIR [-o DIR] [--scan-render] [--scan-html] [--scan-max-modules 14] [--scan-diagrams overview,erd] [--dry-run] [--json]
python3 scripts/ve.py --upgrade-dir REPO_DIR [-o DIR] [--upgrade-preview] [--upgrade-fix] [--max-preview 20] [--dry-run] [--strict] [--json]
python3 scripts/ve.py --sync-md docs/*.md [--assets-dir DIR] [--include-mermaid] [--md-format png|svg] [--md-dialect github|obsidian|slidev|marp|docusaurus] [--collapse-source] [--check] [--force]
python3 scripts/ve.py arch.ve --config ve.config.json --interactive --out DIR  # .ve/.yaml/.json + offline Interactive HTML Explorer
python3 scripts/ve.py a.json --emit-dsl [out.ve | -]                           # emit compact .ve Architecture DSL
python3 scripts/ve.py deploy.yaml --from k8s --out DIR                         # 14+1 importers: mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|cloudformation|otel|excalidraw|drawio|dot|dbml|auto
python3 scripts/ve.py schema.prisma --from prisma --emit-spec -                # emit validated spec JSON to stdout (or file path)
python3 scripts/ve.py --diff old.json new.json [--diff-hide-unchanged] [--diff-title "T"] [--emit-spec - | --out DIR]
python3 scripts/ve.py --diff-git main..HEAD:docker-compose.yml [--diff-hide-unchanged] [--out DIR]
python3 scripts/ve.py a.json --steps [--steps-dim] [--no-steps-html] [--steps-pptx [--pptx-theme light|dark] [--pptx-aspect 16:9|4:3]] [--steps-apng] [--steps-gif] [--anim-delay 1200] [--animate flow|pulse|steps] [--out DIR]
python3 scripts/ve.py a.json --animate [flow|pulse|steps|packets]              # inject token-safe CSS animation into rendered SVG
python3 scripts/ve.py a.json --audit-visual [--strict] [--json]                # post-render pixel-level Visual QA audit (works with --daemon too)
python3 scripts/ve.py --audit-visual light.png [dark.png] [--json]             # standalone pixel-level PNG QA probe (exits 1 on blocking issues)
python3 scripts/ve.py --visual-diff base.png curr.png [-o diff.png] [--visual-tol 8] [--visual-max-diff 0.5] [--json]
python3 scripts/ve.py --visual-diff-dir base_dir/ cand_dir/ [--out-diff-dir diff_dir/] [--visual-diff-threshold 0.5] [--visual-tol 8] [--json]
python3 scripts/ve.py a.json --looks [--out DIR]       # <name>-looks.png: the figure in hatch, colorful, sketch and polished side by side, to choose "style" by eye
python3 scripts/ve.py a.json --style clean --target og --palette ocean --scale 2 --transparent
python3 scripts/ve.py a.json --standalone-svg --svg-only   # scoped light/dark SVG, skip PNG screenshots
python3 scripts/ve.py a.json --json                   # machine-readable JSON output + diagnostics
python3 scripts/ve.py a.json b.json --page deck.pdf --title "T" --caption "C"
python3 scripts/ve.py a.json --extract-labels en && python3 scripts/ve.py a.json --lang en
python3 scripts/ve.py a.json --source article.md      # flag numbers not present in source
python3 scripts/ve.py --explain arrow frame layout    # only the parts of this file about these types, keys or sections
python3 scripts/ve.py --presets [word ...]            # list 452 presets across 22 domains, or only those that match
python3 scripts/ve.py --icons [word ...]              # list 330 brand logos + 188 vector icons, or only those that match
python3 scripts/ve_pr_bot.py --mode pr-diff|docs-check|both        # PR Architecture Diff Bot & Docs Drift Gate (action.yml / docs/github-action.md)
python3 scripts/build_wheel_bundle.py build [--slim-only] [--sdist] # stage, build & verify Zero-Node wheel bundles
python3 scripts/mcp_server.py                         # Warm Multimodal MCP v3 stdio JSON-RPC 2.0 server (`ve-mcp`: 10 tools, Resources, Prompts)
```

Flag aliases & details: `-o` = `--out`, `--validate` = `--dry-run`, `--no-png` = `--svg-only`, `--in-place` = `--fix-in-place`, `--flag=value` and `--` separator supported. `--scale N` (default `1`, supports `2`/`3`) outputs Retina PNGs. `--standalone-svg` scopes tokens to `svg[data-ve-fig]` (never pollutes host page `:root`). `--fix` iteratively repairs geometric lint warnings (`--fix-rounds N` controls max passes; without `-o`/`--fix-in-place`/`--dry-run` writes `<stem>.fixed.json`). `--scan REPO_DIR` discovers stack manifests, static module dependencies, and infra/schema files to emit a validated Living Architecture Pack (`overview`, `module-deps`, `erd`, `ci-cd`, `infra`, `api`) plus `ARCHITECTURE.md` (add `-o DIR` to write, `--scan-render` to render all diagrams in one Playwright session, `--dry-run` to preview without writes). `--sync-md --check` exits `1` on Markdown diagram drift (standalone `ve.py --check` still verifies local environment, and treats Node.js as optional when running from a Zero-Node wheel with packaged `ve_cli/_bundles/`). `--daemon` auto-starts the warm Playwright socket server and falls back cleanly to local rendering on error unless `--strict` is set. `--from` accepts `mermaid`, `compose`, `sql`, `k8s`, `gha`, `prisma`, `openapi`, `terraform`, `cloudformation`, or `auto` (add `--emit-spec PATH` or `-` for stdout). `--diff OLD NEW` and `--diff-git revA..revB:path` (or 3-arg `revA revB path`) accept native specs or any importable format. `--sync-layout` reads moved coordinates via `customData.veId` back into the spec (`<stem>.synced.json` by default). `--steps` exports per-step slides + interactive HTML deck, and `--steps-pptx` (`--pptx-theme light|dark`, `--pptx-aspect 16:9|4:3`, incompatible with `--svg-only`) also emits a zero-dependency native `.pptx` PowerPoint deck with editable step headers and speaker notes; `--animate` defaults to `flow` and supports `flow`, `pulse`, or `steps`. `--audit-visual` runs pure-Python pixel-level QA (edge clipping, whitespace, margin balance, real WCAG 2.1 contrast) standalone on 1–2 PNGs (exits `1` if `not ok`) or post-render on specs (attaches `visualAudit` in `--json` and exits `1` under `--strict` when failing). `--visual-diff BASELINE CURRENT` computes pixel diff percentage, writes a magenta/amber highlight PNG via `-o`, and exits `1` when exceeding `--visual-max-diff` (default `0.5%`) or on dimension mismatch. `--visual-diff-dir BASELINE_DIR CANDIDATE_DIR` (also callable directly via `scripts/ve_visual_qa.py`) batch-compares matching `*.png` files, writes per-image `*-diff.png`, `visual-diff-report.json`, and `visual-diff-summary.md` when `--out-diff-dir` (or `-o`) is set, and exits `1` if any image exceeds `--visual-diff-threshold` (default `0.5%`) or is missing in candidate. `ve-mcp` / `scripts/mcp_server.py` (Warm Multimodal MCP v3) exposes **10 tools**: `validate_spec`, `search_presets`, `import_source` (all 14 format choices), daemon-backed warm `render_diagram` (answers with file paths; optional `animate`, `audit_visual`, `include_svg` text, and `include_images` base64 PNG blocks), `autofix_spec`, `diff_diagrams`, `scan_repository`, `audit_visual`, `get_template` (browse/fetch all 61 built-in templates), and `polish_and_render` (single-shot validate -> autofix -> warm render -> visual QA -> PNG images), plus **Resources** (`ve://templates`, `ve://templates/{stem}`, `ve://strategies`, `ve://schema`, `ve://cheatsheet`) and **Prompts** (`draw-figure`, `fresh-eyes-review`, `architecture-diff`). Programmatic Python callers can use `ve.RenderContext`, `ve.build_spec(spec, ctx=...)`, `ve.render_spec(spec, out_dir, ctx=...)`, structured `ve_lint.Diagnostic` records, and pure-stdlib `ve_metrics.compute_diagram_metrics(...)` without mutating globals. Exit code `1` on any `✗` error (or any `•` warning under `--strict`), `0` otherwise; hard errors print to `stderr`.

## Automated Checks

- **`✗` Hard Errors (exit 1):** invalid JSON; unknown element type / color / fill / preset / icon / enum (with `did you mean?` suggestions); invalid dimensions (`w ≤ 0` or `h ≤ 0`); duplicate ID; dangling `from`/`to`/`contains`/`between`/actor/node ID; unclosed sequence fragment or multi-line message text; Excalidraw shape expansion or mid-word wrap; text overflow; `code` width narrower than longest line/title; smallest on-screen text `< 8px`; non-token color leak; attack-shaped text under `strategy: "vulnerability"`; unknown keys under `--strict`.
- **`•` Nudges (exit 1 with `--strict`):** unknown top-level/element keys (with `difflib` suggestion); smallest text `< 12px`; width `> target max_w` or height `> target max_h`; arrow piercing any shape (including all 20 semantic shape anchors); arrow crossing another arrow (skips arrows with active `jump` bridge); parallel-overlapping arrows along a shared channel (`ARROW_PARALLEL_OVERLAP`); pointer arrow brushing another arrowhead; parallel-side `hv`/`vh` border-sliding or `fromAt`/`toAt` without side; overlapping same-direction port segments; arrowhead cut/grazed by border; very short arrow (`< 22u`, `< 64u` double-headed); arrow label clipping arrowhead or resting on line; free text overlapping text, straddling/grazing borders, crossing lines/guides, or failing `< 3.0:1` WCAG contrast over solid fill; `cross`/`check` on text; ER ring/crow label collision; sequence message/guard crossing lifeline; `> 3` accent colors (`role`: one hue for two categories, or `> 3` hand-set hues with neither `category` nor legend); unconnected side `code`/`card`; skipped/repeated badges; missing strategy checks (unnumbered regions, unlabelled arrows in `idea`/`life-problem`/`knowledge-summary`, `> 9` shapes, unverified `--source` numbers, untranslated Vietnamese in `--lang`, generic `box` for known tech components).
- **Structured Diagnostics & Telemetry:** `ve_lint.py` emits structured `Diagnostic` objects (`code`, `severity`, `element_id`, `target_id`, `message`, `patch`) consumed directly by `ve_autofix.py`, while `ve_metrics.py` provides canonical pure-stdlib text measurement and `compute_diagram_metrics()` (`quality_score` 0-100, crossings, overlaps, canvas density).
