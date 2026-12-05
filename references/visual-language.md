# Visual language: which shape for what, color, layout, arrows, text

Contents: [Shape vocabulary](#shape-vocabulary) · [Color](#color) · [Layout](#layout) · [Arrows and labels](#arrows-and-labels) · [Text](#text) · [Level of detail](#level-of-detail) · [Site constraints](#site-constraints)

Every rule here comes with a reason.
When two rules pull against each other, the reason is what helps you choose.

## Shape vocabulary

Keep to about six shapes per figure, each with exactly one meaning.
The source figure sets fail here most often: a diamond is a load balancer in one place, a cache in another, Elasticsearch in a third, so shape no longer carries information.

| Thing to draw | Use | Why |
|---|---|---|
| Named tech component (fastest) | `node` with `preset` (`postgres`, `redis`, `kafka`, `rabbitmq`, `nginx`, `s3`, `nvidia`, `cisco`, `wireguard`, `argocd`, `databricks`, `pod`, `openai`...) | Automatically picks the exact silhouette, subtype glyph, and offline brand logo badge across 15 domains / 20 shape families (see `references/component-catalog.md`, `ve.py --presets`) |
| Service, API, worker, serverless, container, lock, ETL | `service` (`api` `fn` `worker` `cron` `container` `cdc` `lock` `vault` `etl` `tool`) + `icon` | Rounded compute box (or chamfered octagon for serverless `fn`, chevron for `etl`) with clear role glyph & tech logo |
| Place that holds persistent data (SQL, NoSQL, search, graph, vector, TSDB) | `db` with `kind` + `icon` | Upright cylinder: `sql` draws **3 stacked circular discs**; `search` draws a magnifying glass, `graph` 3 connected nodes, `vector` vector axes, `col` vertical bars, `ts` sparkline, `doc` `{ }`, `kv` `k → v`, `disk` shallow drive |
| In-memory cache (Redis, Memcached, Valkey) | `cache` + `icon` | Layered RAM slab with a lightning bolt: visually distinct from durable disk `db` cylinders even with text erased |
| Object / blob storage (S3, GCS, MinIO) | `bucket` + `icon` | Tapered trapezoid bucket: instantly recognized as object storage, never confused with a SQL cylinder |
| Message queue, Pub/Sub, DLQ | `queue` (`fifo` `pubsub` `dlq`) + `icon` | Open-ended horizontal EIP channel with queued hachure messages (not a closed box); `pubsub` adds 1→3 fan-out, `dlq` adds dashed `err` rails + `×` |
| Event stream, partitioned log, topic | `pipe` (`segments`) + `icon` | A standing cylinder is a store, a lying partitioned cylinder is a flow: told apart by orientation |
| Load balancer, API gateway, WAF, DNS, rate limiter, circuit breaker, IdP | `gateway` (`lb` `gateway` `waf` `dns` `mesh` `ratelimit` `breaker` `auth`) + `icon` | Distinct edge/routing/security/resilience silhouettes: hexagon w/ 1→3 fan-out (`lb`), vertical portal (`gateway`), shield crest (`waf`/`auth`), globe (`dns`), throttle bars (`ratelimit`), switch (`breaker`) |
| Many identical instances / replicas | `stack` (or `service` with `replicas: N`) + `icon` | Do not draw three separate boxes; write `×3` with a bottom-right logo badge clear of offset back layers |
| Client UI / device | `window` (`browser` `mobile` `terminal` `iot`) + `icon` | Separates end-user surfaces (3-dot browser, phone bezel, `>_` CLI, 12-pin IoT chip) from backend services |
| Human | `person` or the `user` icon | |
| External SaaS, third party, CDN | `cloud` (`kind: "cdn"` for CDN edge dots) + `icon` (`dashed` when outside our system) | Dashed means "not ours" or "does not exist yet" |
| Observability (metrics, logs, traces, alerts) | `monitor` (`metrics` `logs` `trace` `alert`) + `icon` | Telemetry screen with mini chart bars, log lines, waterfall spans, or alert triangle |
| AI / LLM / RAG / Agent | `ai` (`llm` `agent` `embed` `guardrail`) + `icon` | Sparkle `✦` / agent loop / vector strip / guardrail shield — visually separates AI inference from CRUD services |
| Hardware, bare-metal, VM, GPU, Bastion | `rack` (`server` `gpu` `vm` `bastion`) + `icon` | 3-bay 1U rack tower, 3×2 tensor-core GPU chip with pins, hypervisor VM slices, hardened rack + shield |
| Network topology (Router, Switch, Firewall, VPN, NAT) | `net` (`router` `switch` `firewall` `vpn` `nat`) + `icon` | Cisco 4-arrow disc (`router`), opposing arrows + ports (`switch`), brick wall (`firewall`), locked cylinder (`vpn`), IP translator (`nat`) |
| EIP messaging mechanics & Webhook | `eip` (`router` `splitter` `aggregator` `filter` `wiretap` `webhook`) + `icon` | Hohpe & Woolf integration symbols: 1→3 router, splitter/aggregator cards, horizontal funnel filter, T-branch wiretap, 3-node webhook |
| DevOps, Git, CI/CD, Registry, Feature Flag | `repo` (`git` `pipeline` `registry` `flag`) + `icon` | Branch folder (`git`), 3 interlocked chevrons (`pipeline`), 3D cube (`registry`), ON/OFF pill toggle (`flag`) |
| Data Warehouse, Lakehouse, BI, Feature Store | `lake` (`warehouse` `lakehouse` `bi` `featurestore`) + `icon` | Pitched-roof warehouse / wave lakehouse, pie+bar+sparkline BI dashboard, lightning + matrix feature store |
| Immutable Ledger, WAL, Consensus, Merkle | `ledger` (`blockchain` `wal` `merkle`) + `icon` | 3 chained blocks (`blockchain`), open-right append tape (`wal`), binary hash tree (`merkle`) |
| Cloud-Native / CNCF Orchestration | `cluster` (`pod` `controlplane` `nodegroup`) + `icon` | CNCF hexagon pod with containers, 6-spoke control plane hub, dashed elastic auto-scaling group (`↔`) |
| Event Bus, WebSocket / Bi-Di Channel, Ring Buffer | `bus` (`eventbus` `socket` `ipc`) + `icon` | Double-railed backbone bus with tap stubs, full-duplex `⇄` pill conduit, 6-slot circular ring buffer |
| Boundary, VPC, subnet, group | `frame` (optional `icon`) | Solid border is real containment (process, VPC, machine), dashed border is a logical group |
| Sequence actors | `sequence` actor `preset` / `kind` / `icon` | Clients, gateways, services, caches, queues, and DBs keep their recognizable shapes at the top of each lifeline |
| Array, log, disk page, row | square-cornered `cells` | Square corners are for data, rounded corners are for things that run |
| Decision point | `diamond` | ONLY decision points |
| State | filled rounded `box` | |
| File, page, document | `doc` | |
| Schema | `entity`, or bare text next to the store | Name, then column lines, only columns relevant to the current point |
| Payload, command, config | `code` | The real thing is more convincing than a box named "Request" |
| Countable thing (token, request, event) | `ellipse` or small `box` filled `hachure` | Countable by eye |

Not every piece of text needs a box.
Titles, notes, units and axis names are bare text.
Box something only when it is a "thing" in the system, or when an arrow needs to bind to it.

## Color

Default: `ink` stroke, no fill.
Measured on 438 Hello Interview figures: half use a single color, 90% use at most four.
The karanpratapsingh set gives every service an arbitrary color, which looks nice but the color no longer says anything.

| Token | Its one meaning |
|---|---|
| `ink` | Everything normal |
| `muted` | Secondary notes, parts already explained in an earlier figure |
| `err` | Broken, rejected, lost, costly path |
| `node` | Correct result, good path (or `l3` if the lesson already uses `node` for Node.js) |
| `l4` | The thing under discussion, the thing NEWLY added at this step |
| `warn` | Affected region, thing that is waiting, thing being counted |
| `hot` | The path of exactly one request through the figure |
| `l2` | Neutral structure that must separate from the background: frames, buckets, unemphasized bars |
| `l6` `l7` `heap` | Only when the lesson has already assigned a meaning to that color |
| `lit-dark` `lit-light` | The real brightness of a physical thing when that brightness is the point (camouflage, day and night, ink on paper). Same in both themes, never carries text, not an accent |

Usage rules:

- At most three accent colors per figure. `ink` `muted` `l2` are neutral and do not count. Beyond three, no color stands out.
- An entity keeps one color everywhere it appears: when a cell in the array and a node in the tree share a color, the reader connects the two views unaided.
- Color must not be the only signal for something important. A broken thing is both red and dashed, or has an X mark, so it still reads in black-and-white print.
- Color by requirement: when a figure serves three requirements, write each requirement in one color, then color the components and arrows serving it the same.
- `hachure` for countable things and for "waste" (padding, waiting regions). `solid` for regions, states, bands.
- Red is always reserved for failure. The Everoot source uses red for "requirement 1" in one frame and "failure" in another, so the reader can no longer trust the color.
- Causal signs are not colors. In a causal loop or concept map, `+` and `-` go as text on the arrow (`+` same direction, `-` opposite), and every arrow stays `ink`. Color goes only on the one loop or path the idea is about (`l4`), and `err` only on a loop that ends in harm. Coloring every `-` red would tell the reader that every slowing effect is a failure, which is rarely what the writer meant.
- Free text placed over a tinted background band (`fill-l2`, `fill-warn`, etc.) and multi-line prose inside accented boxes or spans should stay in `ink` (`textColor: "ink"`): accent-colored text looks dim on dark fills even when it clears 3:1 on plain paper.
- In a `table`, highlight cells with `fill` and/or `textColor` rather than overriding border `color`, so neighbouring cells share clean uniform `ink` borders instead of clashing colored strokes.

## Layout

- **One flow direction per figure.** Requests go left to right: client, gateway, service, store. Layers and hierarchies go top to bottom.
- **The main axis lies on a straight line.** Side paths, bypasses and return paths curve above or below the axis.
- **Split the read path and the write path** into two lanes when they differ.
- **3 to 7 clusters.** A strip of 8 cells is one cluster. A summary figure has at most 10. Beyond that, split into an overview figure and a zoomed-in figure of the part under discussion.
- **The most important thing is the biggest and has the most empty space around it.**
- **Align.** Boxes with the same role have the same size and the same `y`. Use `row`/`col` to avoid computing by hand.
- **Draw only what affects the current point.** No load balancer in front of every service, no logging and monitoring, no replicas for every store.
- **A figure discussing a choice is cropped** to exactly the parts that differ between options, drawn large.

## Arrows and labels

- Every relation needs an arrow. Two boxes placed side by side say nothing.
- **One arrowhead, in the request direction.** A double-headed arrow hides the direction and hides what is flowing. When both directions matter, draw two arrows, each with its own label.
- **Solid is synchronous, dashed is asynchronous** or a reply. Use this consistently across the figure, and if the figure has both, add a one-line legend.
- **Labels are verbs or real names**: `POST /orders`, `CDC`, `getFareEstimate()`, `2. INSERT`. At most three words (measured on the sources: median two words per text line).
- **Number the steps** when order is the point: `1.` `2.` in the labels, or a `badge`, plus a `steps` list on the right if each step needs a sentence of explanation. This is the most effective technique and the one the sources use least.
- **A number on the edge** when it is the reason: `5ms`, `2GB`, `×1000`.
- A long bypass (direct upload to S3, SSE back to the client) is a curve going around above or below, not cutting across the figure.
- Arrows do not pass through boxes or over text. If one does, move the box, do not force a bend.
- A note pointing at something uses `note` with a thin dashed `muted` line, so it is not mistaken for data flow. Land pointer arrows on the middle of a target arrow's shaft (never within ~28 units of its arrowhead) and stop horizontal plot threshold lines at the plot's right edge so they never collide with neighbouring arrows.
- Keep `weight: 2` on standard arrows; `weight: 3` or `4` scales Excalidraw's arrowhead up proportionally, which looks oversized on short arrows.

## Guiding the eye

A figure whose facts are all right can still leave the reader asking "where do I start, and how do these parts relate".
These rules make the reading path visible, so a reader outside the field follows the story in a few seconds.
They come from a team review of a security figure (a byte strip, two code panels, a closing sentence): every part was correct, and a non-Java reader still could not tell the order or which panel caused what.

- **Number the reading order across regions.** When the figure has two or more separate regions that tell one story (input, cause, effect, outcome), put a `badge` ① ② ③ at the top-left of each region, in the order the story happens, not the order they sit on the page.
  Following only the numbers must retell the step 1 sentence.
  Skip it when the figure is one structure read in one glance (a single strip, one ring) or already reads along one arrow chain.
- **Join every explanation to what it explains.** A side panel (a `code` block, a `card`, a comparison pair, a callout) that explains one part of the main structure gets one dashed `muted` arrow or `note` pointer to that exact part: the cause panel points at the span it causes, the config card at the box it configures.
  A panel with no line to its subject reads as a second, unrelated figure.
  One line is enough; if a panel needs three, it explains too much: split it.
- **Gloss each term in plain words, under it.** Keep the exact term (it is what the reader will search for), and put a short plain-language gloss right below or beside it in smaller `muted` text, in parentheses: `intrinsic AVX-512` / `(đường tắt của CPU, không kiểm tra biên)`.
  The gloss says what the thing does IN THIS FIGURE, in at most about eight words, not a dictionary definition.
  This is how the step 1 term list lands in the figure; a gloss that is not true for this figure is worse than none, so check it against the source.
- **Give every abstract category one concrete example from the source.** A label that names a kind of thing (`object khác trên heap`, `dữ liệu nhạy cảm`, `downstream service`, `khách hàng`) gets one real instance under it: `(vd: token, khoá bí mật, dữ liệu cá nhân)`, `(vd: Payment API)`.
  The example comes from the source; never invent one to sound alarming. If the source has none, ask or leave the category alone.
  The example is what makes the severity or the scale land for a reader who cannot picture the category.
- **Show a change of state as before and after, stacked.** When the point is that one thing changes (memory overwritten, a row updated, a cache invalidated, a queue drained), draw the same strip twice on the same scale and the same `x`: the upper one labelled `trước`, the lower one `sau`, and color only what changed.
  One strip carrying both states plus annotations makes the reader reconstruct the before in their head.
  Skip it when the change is one cell among many and a single `err` mark on it is clear, or when room is short: then the before goes in a one-line note.
- **Mark the start and the end.** The first region a reader should look at is the top-left one or carries ①; the last carries the conclusion as one plain sentence (the outcome, the takeaway), not a further detail.

Order of priority when room is short: reading order and the joining line first (they cost one badge and one arrow each), the glosses next, before/after last (it costs the most height).

## Text

- A figure holds only labels, numbers and short phrases. Sentences belong in the lesson, not in the figure.
- A box label states responsibility and technology: `Feed Cache (Redis)`, not `Cache`.
- Detail inside a box is one or two `- ...` lines.
- Font sizes: 20 for main labels, 16 to 18 for notes and arrow labels, 14 to 15 for indexes and axis ticks. Use at most three sizes per figure.
- Vietnamese for explanations, with English terms kept as they appear in the lesson.
- Spell-check every label. The source figure sets are full of errors like "Messsages", "Inteventory": errors in a figure are harder to spot than errors in text, and nobody fixes them.

## Level of detail

Ask first: is this figure for grasping structure, or for learning details?

- **Conceptual figure**: abstract shapes are enough. Readable in 30 seconds.
- **Technical figure**: must contain real evidence. Real event names, real endpoints, real payloads, real measurements from the lesson's lab.

The "remove the text" test: delete all text, and does the remaining structure still suggest the idea?
A row of five equal boxes does not.
A bucket, a circle with a bold arc, two layer stacks of different heights do.

The "what is learned" test: does the reader learn one concrete thing from the figure, or does it only name the boxes?

## Default constraints

- The default reading column is 666px wide, the width of a typical article or docs column. A wider figure is scaled down, and its text with it. For a slide, a wiki page or a wide screen, preview with `--col N` and keep the same rule at that width.
- Keep width under about 800 units: size-16 text then stays above 13px on screen and the size-15 labels of the prebuilt macros at 12.5px. The source figures have a median width of 1,106, so their layouts cannot be copied as is.
- When short on room, stack vertically (height does not shrink text) or split into two figures.
- Colors come only from token names. Tokens invert their values in the dark theme, so the figure fits both themes automatically.
- Text renders in Patrick Hand (handwritten, full Vietnamese diacritics), code blocks in IBM Plex Mono.
- The output page loads nothing from the network: no external images, no raster vendor logos. Bundled SVG brand logos (`assets/tech-logos.json`) are embedded offline as base64 `image/svg+xml` dataURLs over a theme-safe `lit-light` circular pill (and can be switched to pure monochrome hand-drawn vectors via `"iconStyle": "vector"`).
