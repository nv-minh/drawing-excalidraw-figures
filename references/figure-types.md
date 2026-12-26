# Figure Types: All 61 Templates + Rare Types

Copy the matching file from `examples/` and edit it. Extended specialized recipes (SPSC ownership, paged B-Trees, Flink slots, cursor walkers, watermarks, query-plan rewrites, saga compensation, Chandy-Lamport barriers, etc.) live in `docs/design-notes.md`.

---

## Core & Mechanism Types (1–20)

### 1. Request flow — `01-request-flow.json`
**Use when** who calls whom and in what order is the point.
- Flow left-to-right using semantic presets (`browser`/`mobile`, `nginx`/`apigateway`, `nestjs`/`service`, `postgres`/`redis`/`s3`, `kafka`/`rabbitmq`).
- Highlight the active request path in `hot` with numbered steps (`step: 1` or `1.` `2.`); dash async steps and explain with a `note` or `legend`.
- **Pitfall:** drawing every service in the company instead of only the path under discussion.

### 2. Anatomy — `02-anatomy.json`
**Use when** showing what lives inside a process, node, or data structure.
- Outermost `frame` names the subject (nest ≤3 levels, 1 title per level); `cells` for arrays, `hachure` boxes for data items, real values (`user:1`), `span` for sizes.
- Leave ≥60u on the left for `dir: "col"` `cells` with `index` so indices clear the `frame` border.

### 3. Byte cells — `03-byte-cells.json`
**Use when** physical layout matters (padding, alignment, headers, packets, IDs).
- `cells` with byte-proportional `widths` (e.g., 10u/byte); `err` `hachure` for wasted padding; stack before/after at identical `x` and scale; `axis` below with `gap` = 1 step width; dashed `node` box for saved space.
- If a 1-byte cell is too narrow for text, increase scale or leave empty + point a `note`.

### 4. Timeline — `04-timeline.json`
**Use when** duration, ordering, timeouts, races, or windows matter.
- `axis` at bottom with unit; 1 horizontal lane per participant; box width = duration (computed from axis `gap`); `err` `span` for danger windows; dashed vertical `line` with verbatim setting (`connectionTimeoutMillis = 2000`). Draw countable bars when count matters (e.g. 10 hold + 4 wait).

### 5. Threshold — `05-threshold.json`
**Use when** a limit, SLO, or quota is exceeded.
- `plot` with `bars` (`l2` normal, `err` only on breaching bar + real offender name like `user:celeb`) and `thresholds` (leave room right of `w` for threshold label). Always put a unit on `ylabel`.

### 6. Before and after — `06-before-after.json`
**Use when** the lesson is one specific change.
- Build the base once with semantic shapes, clone with `group` + `dx` + `prefix` + `dim: true` (dims strokes, fills, and logos together), then highlight only the delta in `l4`. Separate halves with a thin dashed `line`. Two changes = two figure pairs.

### 7. Two views — `07-two-views.json`
**Use when** one structure has two representations (space vs tree, table vs index, logical vs physical).
- Side by side (or stacked with aligned columns); **the same entity keeps the exact same color and name in both views**.

### 8. Physical metaphor — `08-metaphor-token-bucket.json`
**Use when** a newcomer needs intuition before mechanics (token bucket, leaky bucket, backpressure).
- Build the real object with `closed: true` `line` polygons, countable `hachure` `ellipse`s, and 3 crisp notes (enter, leave, full). Use only when the physical object truly matches the mechanism.

### 9. Failure branch — `09-failure-branch.json`
**Use when** showing where a multi-step flow breaks or rolls back.
- Happy path as a horizontal `row` of `ink` boxes; hang dashed `err` failure `diamond`s staggered above/below (`w ≈ 2×` text width) with real failure causes on edges. *(For backwards Saga compensation + pivot line, see `docs/design-notes.md`.)*

### 10. Decision tree — `10-decision-tree.json`
**Use when** choosing between options (≤3 levels of questions).
- `tree` with `diamond` questions (`nh` = diamond height), concrete filled `box` leaves (smaller explicit `h`), and `có`/`không` edge labels.

### 11. Sequence (simple) — `11-sequence.json`
**Use when** linear message ordering + an error note between 2–4 parties (≤4 actors in 666px column; use `--target docs`/`--col 1100` for wider business sequences).
- Type technical actors with `preset`/`kind`/`icon`; solid = call, dashed = reply, `fail: true` = red X, `lost: true` = timeout X.
- Keep message text single-line and short enough for one `gap` (move long payloads to a `note` or side `code` block; split long actor names with `\n`).
- **Native activation bars:** Use `activate`/`deactivate` (inline on messages or standalone entries) — nested activations stagger `+6px` automatically, and arrowheads dock cleanly to bar edges (see Type 33).
- **Race window across lifelines:** Place a `sharp` `dashed` `warn` box (`fill: "warn"`, `opacity: 45`) *before* the `sequence` element so messages draw over it.

### 12. State machine — `12-state-machine.json`
**Use when** 3–5 states cycle on events (circuit breaker, lock, connection).
- Filled rounded `box`es (`node` healthy, `err` broken, `warn` probing) arranged in a triangle/ring (not a flat row); identical `bend` for opposite transitions; `from == to` for self-loops. *(2 states only → write prose/table, not a figure.)*

### 13. ER and tables — `13-er-table.json`
**Use when** table schemas plus real sample rows explain keys, joins, or indexes.
- `entity` for schema (list only relevant columns) + `table` for real rows; plain edges (`head: "none"`) with cardinality text (`1 - N`); highlight only rows the query touches via `fill`/`textColor` (keep borders `ink`).

### 14. Hash ring — `14-hash-ring.json`
**Use when** consistent hashing, ring partitioning, or vnodes.
- `ring` (`ticks`, `nodes`, `arcs` for moved key ranges), dead node `err` + `dashed` + `cross`, `steps` list on right. Drop crowded ticks that collide with arc labels.

### 15. Code evidence — `15-code-evidence.json`
**Use when** a real payload, header, command, or config (2–6 lines) beats any abstract box.
- Stack request/response `code` blocks with equal `w`; point `note`s at specific lines (`fromAt` via line formula in `references/spec.md`); border `color` (`err`/`node`/`l4`) marks outcome.

### 16. Layer lanes — `16-layer-lanes.json`
**Use when** showing which architectural layer (app/kernel/disk, client/edge/origin) performs each step.
- Background `lanes` + elements on top; arrows crossing lanes; `note` pointing at the incident layer. For 5+ steps through subsystems, pivot to vertical columns with `swimlane`.

### 17. Progressive build — `17a-progressive-1.json`, `17b-progressive-2.json`
**Use when** a system evolves across sections (add 1–3 elements per step).
- Step `N+1` uses `"extends": "step-N.json"`: base elements (and their logos) auto-dim to `muted`, new items highlight in `l4`. Never move base coordinates; split to a zoomed view once width exceeds ~800u.

### 18. Layer stack — `18-layer-stack.json`
**Use when** comparing vertical stacks (OSI, VM vs Container, storage engine).
- Side-by-side `dir: "col"` `cells` strips; stack height encodes layer count; color only differing layers.

### 19. Curve — `19-curve.json`
**Use when** the shape of a distribution or trend (p99 long tail, growth) is the point.
- `plot` with `lines`, `xticks`, `yticks`, and SLO `thresholds` + one explanatory `note`. Use real charting tools for dense exact datasets.

### 20. Icons — `20-icon.json`
**Use when** combining conceptual icons (`user`, `firewall`, `key`, `clock`, `mail`) or cloud service topologies with semantic shapes.
- Bundled catalogs: **330 brand SVG logos** (`assets/tech-logos.json`), **188 hand-drawn vector icons** (`assets/icons.json`), and **452 technical presets across 22 domains** (`ve.py --presets`, `ve.py --icons`).
- **Hybrid rule:** System components (DBs, caches, queues, streams, LBs, services, monitors, AI) MUST use semantic macros/`node` presets with embedded logo badges; reserve standalone `{"t":"icon"}` for human/conceptual symbols, `frame` corner markers, or AWS/Azure/GCP deployment grids (≤4–5 icon kinds per figure, always labelled below with service + role). Place Internet Gateways just outside the VPC `frame` border so hollow icons don't show the border inside.

---

## Business, System & Idea Types (21–30)

### 21. Sequence with fragments — `21-sequence-frames.json`
**Use when** interactions branch (`alt`/`else`), have optional steps (`opt`), retry (`loop`), or run concurrently (`par`).
- Put happy path and failure in one `alt`/`else` frame; `loop` only around real messages; `divider` separates two scenarios on the same lifelines; use round brackets inside condition text (`(...)`, never `[...]`).
- Limits: ≤15 messages, ≤4 actors (`article`) or ≤8 (`--col 1100`), nesting ≤2.

### 22. Business flow in swimlanes — `22-swimlane.json`
**Use when** a process crosses 2–4 roles/systems and ownership per step matters.
- One lane per role in first-touch order; flow top-to-bottom; `start`/`end` dots; converge shared tails before branching again; `kind: "bar"` for parallel fork/join; `n` for step badges.
- **Technical swimlanes:** nodes directly accept `preset` (e.g., `"preset": "postgres"`), semantic `kind`, `icon`, `tag`/`tags`; edges auto-route around other lanes and below-labels.
- **Not a swimlane:** 1 role only (use `30` or `10`) or tech layers (use `16`).

### 23. Composite state — `23-composite-state.json`
**Use when** an entity lifecycle has ≥3 states, sub-states (`frame`), and terminal states.
- `start` dot → main states down the middle, failures right, cancellations left; **one `end` node per terminal state**; real event labels; `node` good, `err` failed, `warn` degraded composite, `ink` neutral terminal; `note` for forbidden transitions.

### 24. ER with crow's foot — `24-er-crowfoot.json`
**Use when** cardinality and optionality (`one`, `many`, `one-many`, `zero-one`, `zero-many`, `exactly-one`) matter.
- Align FK column rows horizontally (`y + 51 + 20k` at size 16) with `fromSide`/`toSide` + `fromAt`/`toAt`; leave ≥110u between entities (≥150u on `dashed` missing-FK edges so dashes show past the 40u solid ER ends); float verb labels with `labelDy: -24` or `labelAt` clear of `zero-` rings. Class diagrams use the same build with UML heads (`inherit`, `compose`, `aggregate`).

### 25. System design with two flows — `25-system-two-flows.json`
**Use when** one architecture has two contrasting paths (write vs read, online vs batch).
- One dashed `frame` per path; number flow 1 (`1.` `2.` `3.`) and letter flow 2 (`A.` `B.` `C.`); one accent color per flow; semantic shapes + logos for every role; shared stores outside frames; design decisions in labels (`TTL 1h`, `base62`).

### 26. Causal loop — `26-causal-loop.json`
**Use when** causes form a reinforcing (`R`) or balancing (`B`) feedback cycle.
- 4–6 writer-worded noun phrases on a ring; same `bend` sign around the ring; every arrow `ink` with size-24 `+`/`-` (or plain verbs for newcomers); color only the focal loop name (`l4`); route secondary balancing loops outside the ring with `points`.

### 27. Matrix 2×2 — `27-matrix-2x2.json`
**Use when** options sit across two independent trade-off axes.
- Shared-origin axes (`thấp`/`cao`); 4 boxes titled with verdicts (`làm ngay`, `bỏ qua`) containing real bullet items; accent only the target quadrant (`l4`, `weight: 3`, no fill) and dash/mute the avoid quadrant. *(Dependent axes → draw a 1D spectrum.)*

### 28. Funnel — `28-funnel.json`
**Use when** tracking drop-off across stages.
- Stacked `closed: true` `line` trapezoids (fixed width step, not literal scale so the bottom remains legible); big count + stage name inside; dotted leaders right with explicit pass rates (`12% đi tiếp`); `err` on biggest drop, `l4` fill + `ink` text on target stage.

### 29. Concept map — `29-concept-map.json`
**Use when** connecting 5–7 concepts with explicit relation verbs.
- Flow causes left → effects right; label **every** edge with its verb (`làm tăng`, `cần`, ≥120u horizontal gap); central concept `l4` (`weight: 3`); harm end `err`.

### 30. Explained flow — `30-explained-flow.json`
**Use when** teaching a sequential flow to newcomers (3–6 steps, no branching).
- `flow` macro: ① numbered verb-phrase step, 1-line explanation (with plain glosses), and 1 small concrete example carried through every step (`exampleMono: false` for everyday topics). Highlight only the key outcome (`node`/`err`) and place any misconception correction underneath.

---

## Modern Architecture, Connectors & Presentation Types (31–34)

### 31. Cloud VPC & Zones — `31-cloud-vpc-zones.json`
**Use when** showing cloud network isolation, nested subnets, trust perimeters, and infrastructure zoom-ins.
- Build bottom-up with relative layout (`rightOf`, `below`, `centerY`) so elements stay aligned without manual coordinate arithmetic.
- Wrap layers with auto-fit `frame` (`zone: "vpc"` / `"subnet-public"` / `"subnet-private"` / `"dmz"` / `"cluster"` / `"az"`, `sub: "10.0.0.0/16"`, `contains: [...]` — outer frames auto-draw underneath inner frames!).
- Separate security perimeters with `boundary` (`between: ["id1", "id2"]`, pill badge), attach status pills via `tag`/`tags` (`"PRIMARY"`, `"AZ-a"`), use `elbow: true` + `autoRoute: true`, and optionally connect an overview node to a zoomed detail frame via `callout`.

### 32. Event Mesh Pipeline — `32-event-mesh-pipeline.json`
**Use when** showing multi-consumer event pipelines, broker fan-out/fan-in, request/reply pairs, replication channels, and telemetry sinks.
- Showcase high-level connectors: `fanout` (one broker/router cleanly fanning to N consumers), `fanin` (multiple workers converging into one store/sink), `pair` (parallel sync request + reply), `double: true` (replicated stream / mTLS), `step` + `protocol`/`pill` badges on wires, and `jumps: true` for clean 6px crossing bridges.
- Pair core + extended families (`gateway`, `service`, `pipe`, `queue`, `eip`, `lake`, `ai`, `monitor`, `bus`, `ledger`, `repo`).

### 33. Sequence Activations — `33-sequence-activations.json`
**Use when** visualizing overlapping server execution spans, nested calls, sync vs async hand-offs, and timeout failures (`lost`).
- Use typed semantic actors (`browser`, `apigateway`, `nestjs`, `postgres`, `stripe`), inline & standalone `activate`/`deactivate` (nested calls auto-stagger `+6px`), `sync: true` (filled UML triangle) vs `async: true` (open dashed), self-calls, `lost: true` (timeout X without opening activation), `alt`/`opt` fragments, and `note`.

### 34. Clean Slide / Blueprint — `34-clean-slide-blueprint.json`
**Use when** producing slide decks, RFC/PRD diagrams, or crisp schematic architectures (`style: "clean"` or `"blueprint"`, `target: "slide"` or `"docs"`, custom `palette`).
- Combines `style: "clean"` (crisp `rough: 0`, Nunito, auto rounded `10px` elbows) or `"blueprint"` (sharp `4px` corners), `palette` (`ocean`/`slate`/`warm`/`pastel`), relative placement (`rightOf`/`below`), `tag`/`tags` metrics, and crisp `legend` — ready for `--scale 2 --transparent` export.

---

## Auto-Layout DAG, Code Anchors & Next-Gen Primitives (35–44)

### 35. Kubernetes Microservices Platform (DAG) — `35-dag-microservices-k8s.json`
**Use when** laying out multi-tier Kubernetes workloads and stateful backing stores without manual coordinates (`layout: {"mode": "dag-auto", "labelAwareGap": true}`).
- Combines `k8s` (`ingress`, `deployment`, `pod`, `svc`), semantic `node` presets (PostgreSQL, Redis, Kafka), and auto-fit `cloudzone` containers.

### 36. RAG & Tool-Calling Agent Pipeline — `36-dag-rag-agent-pipeline.json`
**Use when** illustrating AI retrieval, guardrails, orchestrator loops, bounded MCP tool calls, and grounded evaluation (`layout: {"mode": "dag-lr"}`).
- Pairs `ai` and `service` primitives with vector store `node` presets and `cloudzone` trust boundaries.

### 37. C4 Container Architecture on AWS — `37-dag-c4-container-aws.json`
**Use when** communicating C4 Model actors, software systems, and deployable containers hosted on AWS (`layout: {"mode": "dag-tb"}`).
- Uses `c4` (`person`, `container`, `external`) nested inside AWS `cloudzone` frames with RDS, S3, and SQS presets.

### 38. Outbox Pattern & Compensating Saga — `38-dag-event-driven-saga.json`
**Use when** explaining transactional outbox commits, CDC streaming, event routing, worker consumers, and DLQ recovery (`layout: {"mode": "dag-lr"}`).
- Connects `service` and `node` presets (PostgreSQL, Debezium, Kafka, EIP router, DLQ) with explicit step labels and failure paths.

### 39. CI/CD GitOps Delivery Pipeline — `39-dag-cicd-gitops-deploy.json`
**Use when** showing PR build/test/sign stages, registry artifacts, ArgoCD reconciliation, Kubernetes rollout, and SLO checks (`layout: {"mode": "dag-lr"}`).
- Combines CI/CD `node` presets, `k8s` deployments, and environment `cloudzone` frames.

### 40. Code Diff & Line Anchors — `40-dag-code-line-anchors.json`
**Use when** annotating exact lines in a real code diff or security patch directly from architecture nodes and callout notes.
- Uses `code` with `lineNumbers: true`, `startLine`, `diff: true`, and `highlight` plus `<id>.line.<N>` anchors targeted by `arrow` and `note`.

### 41. Distributed Trace Waterfall — `41-distributed-trace-waterfall.json`
**Use when** breaking down OpenTelemetry / RPC request latency across nested service spans, retries, and error stalls.
- Uses `trace` (`spans` with `service`, `op`, `start`, `duration`, `depth`, `status`, `note`, `totalMs`) with per-span `<id>.<span.id>` anchors for failure callouts.

### 42. Sankey Flow & Conversion Funnel — `42-sankey-conversion-funnel.json`
**Use when** pairing multi-column weighted traffic/resource allocation with a stage-by-stage conversion drop-off view.
- Combines `sankey` (`nodes` by `col`, proportional Bezier `flows`) side-by-side with `funnel` (`stages`, automatic pass-through rates, steepest drop in `err`).

### 43. Priority Matrix & UI Wireframe — `43-priority-matrix-wireframe.json`
**Use when** mapping initiatives on a 2x2 trade-off grid and linking a top initiative straight into a low-fidelity product mockup.
- Combines `matrix` (`xAxis`, `yAxis`, 4 `quadrants`, positioned `items`) with `wireframe` (`device`, `sections` such as `nav`, `sidebar`, `cards`, `chart`, `footer`) and cross-anchored `arrow`/`note`.

### 44. Progressive Cloud Evolution Story — `44-dag-progressive-cloud-story.json`
**Use when** walking readers or slides through an architecture evolving across 4 annotated stages (`--steps`, `--steps-html`, `--steps-pptx`).
- Combines `layout: {"mode": "dag-auto"}` with top-level `steps` (`title`, `notes`, `show`, `highlight`) across `k8s`, `db`, `queue`, `node`, and `cloudzone` elements.

---

## Cloud Platforms, AI & Systems (45–55)

### 45. AWS serverless pipeline — `45-aws-serverless-ecommerce.json`
**Use when** an AWS system must show its services in AWS shapes inside Cloud / Region / VPC / Subnet boundaries.
- Nested `cloudzone`s with `contains`, `colorMode: "cloud"`, `edgeKind` for the meaning of each line, `header`, `autoLegend: "bottom"`.

### 46. GCP data and ML lakehouse — `46-gcp-data-ai-lakehouse.json`
**Use when** events stream on Google Cloud into a warehouse that feeds model training and reports.
- Same skeleton as 45 with GCP hexagons, `style: "clean"`, `palette: "nord"`.

### 47. Azure landing zone — `47-azure-enterprise-landing-zone.json`
**Use when** an Azure setup is about trust: identity and gateway first, then Subscription / Resource Group / VNet.
- Same skeleton as 45 with Azure frames and `canvasBg: "grid"`.

### 48. Multi-cloud failover — `48-multicloud-dr-active-active.json`
**Use when** one system runs in two or three clouds and the point is replication and failover.
- `colorMode: "provider"` gives each cloud one hue, `variant: "tile"` one size; replication and fallback differ by `edgeKind`; RPO / RTO go in `footer`.

### 49. Isometric platform stack — `49-isometric-cloud-platform.json`
**Use when** the layers of a platform and who uses each one matter more than every connection.
- `isostack` draws the planes (≤4), `actor` the people, `node` with `variant: "iso"` the services beside them.

### 50. Shape sampler — `50-cloud-visual-showcase.json`
**Use when** you look for a shape: provider nodes as silhouette / card / badge, geometric shapes and a `comparison` table on one page. It explains nothing by itself, so do not copy its layout.

### 51. Service cards with metrics — `51-polished-production-microservices.json`
**Use when** services are read together with their numbers (p99, RPS) and stack.
- `variant: "card"` with `metrics`, `tech`, `statusDot`, `ribbon`; `ports` name the interface an arrow uses (`api:gRPC`); `trunk` joins many services to one bus.

### 52. AI agent and RAG platform — `52-ai-agentic-rag-platform.json`
**Use when** an agent, its tools, retrieval and the token budget of the prompt belong in one picture.
- AI presets (`ai-agent`, `llm-core`, `vector-db`, `mcp-server`), `glow` on the one focal node, `context_window` for the budget.

### 53. Packet, index and field lineage — `53-systems-packet-and-btree.json`
**Use when** bits, pages or columns matter: a protocol header, a B+Tree or LSM layout, foreign keys by field.
- `packet` (bit ruler), `datastruct` (`btree`, `lsm-levels`), `entity` with arrows from `orders.user_id` to `users.id`.

### 54. Isometric VPC — `54-isometric-cloudcraft-vpc.json`
**Use when** a slide or landing page needs a 2.5D overview of edge, compute and data planes.
- One `isoscene` holds planes, services and risers. Its text is small: pair it with a flat figure for the detail.

### 55. Bento overview and tech radar — `55-platform-bento-and-tech-radar.json`
**Use when** one page sums up a platform: cards of unequal size, plus adopt / trial / assess / hold.
- `layout: {"mode": "bento", "cols": 12}` with `colSpan` / `rowSpan` per card; `radar` for the technology rings.

---

## Rare Figure Types & Primitives

| Need | How to build |
|---|---|
| Fan-out / fan-in | `fanout` / `fanin` connectors (Type 32) |
| Venn / intersection | 2–3 overlapping `ellipse`s + bare text |
| Event beads on a line | `pipe` or long `arrow` with small colored `ellipse` beads |
| Requirements / notes page | `card` blocks above/left of main diagram |
| Multi-part token (JWT/URL) | Colored `text` segments + matching explanation boxes below |
| Mind map / org chart | `tree` with `dir: "right"` (or `"down"`) and `lines: true` |
| DFD / Use Case | DFD: `box` external, `ellipse` process, `db` store; Use Case: `person` outside `frame`, `ellipse` inside |
| User journey / Roadmap | `axis` with milestones (+ `plot` satisfaction line for journey) |

## Colorful Architecture Looks (56–57)

### 56. Hatched zones and icon tiles — `56-ride-hailing-hatched.json`
**Use when** a system design is made of services with icons and two or three responsibility zones matter.
- `style: "hatch"`; `frame`s first in `elements` with a two-line `title` (name, then what the zone does); `node` + `preset` without `w`/`h` gives the 64u tile with name and grey `sub` below; own services are plain `box`es with `text` + `sub`.
- Leave 60u under each tile for the two lines, and ≥150u between tiles joined by a labelled arrow. Dash async arrows only.
- **Pitfall:** a long line that passes a zone or a label; route it with `points` + `corner: 10` through the free corridor.

### 57. Pastel blocks by role — `57-eks-ai-platform-colorful.json`
**Use when** an inventory of many named parts (add-ons, node groups, managed services) sits in nested boundaries.
- `style: "colorful"`; every `box` has a `category`; set `color` once per category to choose its hue; the legend at the bottom writes itself.
- Outer `frame`s stay empty (dashed outline, one hue each); inner groups take a `fill` (pale panel) or `dashed: false`. Nest ≤4 levels and inset each level by 14–20u.
- **Pitfall:** a second hue for the same role, or two roles in one hue: the lint reports both.

---

## AWS Reference Architectures (58–60)

### 58. AWS 3-tier Multi-AZ HA — `58-aws-ha-three-tier-multiaz.json`
**Use when** an AWS workload spans two Availability Zones with strict Public / Private / Isolated subnet separation and private S3 egress.
- Canonical nesting (`aws-cloud` → `aws-region` → `aws-vpc` → 2× `aws-az` → `aws-subnet-public` / `aws-subnet-private` / `aws-subnet-isolated`), `aws-vpc-endpoint` for S3 without NAT data charges, global `Route 53` + `AWS WAF` outside `aws-region`.
- Passes `ve.py --dry-run --strict --aws-check` (see `references/aws-guide.md`).

### 59. AWS multi-region disaster recovery — `59-aws-multi-region-dr.json`
**Use when** active-passive failover across two AWS Regions (`us-east-1` → `us-west-2`), RPO/RTO, Aurora Global Database replication, and S3 CRR must be shown side by side.
- Global DNS/WAF outside both regions; `edgeKind: "fallback"` marks standby DNS failover and `edgeKind: "replication"` marks cross-region database and object sync.

### 60. AWS Bedrock serverless RAG — `60-aws-bedrock-rag-genai.json`
**Use when** an enterprise GenAI RAG pipeline on AWS needs guardrails, least-privilege IAM, OAC-protected S3 corpus, OpenSearch vector retrieval, DLQ resilience, and parallel observability.
- `style: "hatch"`; global `CloudFront` + `WAF` + `IAM Role` outside `us-east-1`; regional `API Gateway`, `Cognito`, `Lambda`, `Bedrock Guardrail`, `Amazon Bedrock`, `OpenSearch`, `SQS` DLQ, and parallel `CW Logs` + `CW Alarm`.

---

**Building from primitives:** use `line` (`closed: true`) for custom polygons, `smooth: true` for arcs, Python scripts to generate >10 repeated cells/bars, `group` for reusable clusters, and declare background fills first.
