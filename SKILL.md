---
name: drawing-excalidraw-figures
description: Draws hand-drawn Excalidraw figures (real .excalidraw scenes plus themed SVG) that explain a technical mechanism, a business flow, or a rough idea written only in words - architecture and request flows, system design with read/write paths, sequence diagrams with alt/opt/loop, business processes in swimlanes, state machines and lifecycles, ER and class diagrams, data-structure anatomy, byte layouts, timelines, hash rings, decision trees, charts, layer stacks, before/after pairs, failure paths, causal loops, 2x2 matrices, funnels, concept maps, physical metaphors. Use this whenever a lesson, doc, note, pitch or answer needs a picture, when a page is a wall of text, when someone has a half-formed idea and wants to see its shape, when an existing figure is only generic boxes and arrows, or when asked to "vẽ hình", "vẽ sơ đồ", "vẽ Excalidraw", "vẽ sequence", "vẽ luồng nghiệp vụ", "vẽ swimlane", "vẽ state", "vẽ kiến trúc hệ thống", "minh hoạ cơ chế", "thêm hình cho bài", "mô hình hoá ý tưởng", "vẽ ý tưởng này", "biến note thành sơ đồ", "giải thích bằng hình", "diagram this", "visualize this idea", even if Excalidraw is not named.
---

# Drawing Excalidraw Figures

Turn one idea into a whiteboard-clarity Excalidraw figure: a real `.excalidraw` scene (editable on excalidraw.com with `groupIds` and native arrow bindings), a token-colored `.svg`, and light/dark `.png` previews.

Text inside figures follows the source language (Vietnamese explanations + English technical terms as written in the source). Skill docs are English; `examples/` labels are Vietnamese on purpose.

## The Load-Bearing Rule

**Draw the SHAPE of the idea, not the list of components.**
A row of boxes joined by arrows says only "A calls B". Turn time into length, data into cells holding real values, a limit into a dashed line, a failure into a red stroke.

## Workflow (6 Steps in Order)

### 1. Name the reader, strategy, and one sentence

1. **Pick the reader** (ask if unspecified; infer from the source if running unattended and state your assumption in hand-off):
   - **Newcomer** (non-specialist / student) → **Explainer mode**: start from an everyday example or metaphor (`08`, `30`), gloss every term, 3–5 clusters per figure, split into a progressive series (`17a`/`17b`) if needed.
   - **Developer** (software engineer outside this exact area) → **Compact mode**, glossing/explaining anything outside daily programming.
   - **Specialist** (domain expert) → **Compact mode**, native terms and real numbers.
2. **Write the "surely knows" list** (3–8 items the reader actively does). **Having used a library/runtime/protocol is NOT knowing how it works inside** — never assume internal mechanics for black-box APIs.
3. **Pick `"strategy"`** (one of 13 in `references/strategies.md`: `process-flow`, `interaction`, `incident`, `vulnerability`, `architecture`, `mechanism`, `data-model`, `decision`, `concept`, `knowledge-summary`, `note`, `life-problem`, `idea`) and set `"source"` when drawing from a file so `ve.py` checks numbers and strategy rules.
4. **Write a term list**: every unfamiliar term is either **explained in plain words beside it**, **replaced** with everyday language, or **left** only if on the "surely knows" list.
5. **Write one sentence** (goes into `"caption"`):
   **"Looking at this figure, the reader SEES ... that the paragraph does not show."**
   If you cannot write it, do not draw. For a rough idea/pitch, first write **"This idea really says that ..."** (≤20 words) to isolate one claim.

### 2. List facts and premises (in working notes)

- **Technical / process source:**
  - **Things:** actors, components, states, tables — tag each technical role with its **shape family + preset** (`postgres`, `redis`, `kafka`, `nginx`, `s3`, ...) so distinct roles never collapse into identical boxes.
  - **Main steps & branches:** real endpoints, commands, events, status codes; concrete alternatives (`A1`, `A2` with exact conditions/timeouts).
  - **Real values:** copied verbatim from the source (never invented; mark illustrative schema rows as examples in hand-off).
- **Rough idea:** **Concepts** (writer's own words, no added jargon), **Relations** (verbs or `+`/`-` signs), **Tension** (the trade-off/loop/gap), **Claim**.
- **Premises (both):** walk the fact list and list any normal-case rule a step relies on (`4 Base64 chars = 3 bytes`). If not on the "surely knows" list, state it in body-size `ink` text beside the step (or show the normal case first). Ask when the source omits who acts or what happens on failure; if unattended, state assumptions in hand-off.

### 3. Pick the figure type (45 templates in `examples/`)

| What the reader must see (or rough-idea shape) | Figure type | Template |
|---|---|---|
| Who calls whom in order (request path) | Request flow | `01-request-flow` |
| Steps in order with 1-line explanation + small example *(newcomer / "draw the flow")* | Explained flow | `30-explained-flow` |
| What is inside a process, node, or data structure | Anatomy / nested frames | `02-anatomy` |
| Physical layout on disk/RAM (padding, page, packet) | Byte cells | `03-byte-cells` |
| Duration, latency, lock, race, timeout over time | Timeline | `04-timeline` |
| Limit/quota crossed *(point of no return)* | Threshold bars | `05-threshold` |
| One change compared side by side *(before/after)* | Before & after | `06-before-after` |
| Same structure in two representations, matched by color | Two views | `07-two-views` |
| Intuition for an abstract mechanism *(metaphor)* | Physical metaphor | `08-metaphor-token-bucket` |
| Happy path + where steps break / compensate | Failure branch | `09-failure-branch` |
| Choice between options *(branching criteria)* | Decision tree | `10-decision-tree` |
| Message order between 2–4 parties (simple) | Sequence | `11-sequence` |
| Branching protocol (`alt`/`opt`/`loop`) | Sequence with fragments | `21-sequence-frames` |
| Sync/async calls, nested lifecycles, `lost` timeouts | Sequence activations | `33-sequence-activations` |
| Small state cycle (3–5 states) | State machine | `12-state-machine` |
| Entity lifecycle with nested & terminal states | Composite state | `23-composite-state` |
| Schema + real sample rows | ER & tables | `13-er-table` |
| Cardinality, PK/FK, join tables (or UML classes) | ER crow's foot | `24-er-crowfoot` |
| Ring partitioning / consistent hashing | Hash ring | `14-hash-ring` |
| Real payload, header, diff, or line-anchored code | Code evidence / diff | `15-code-evidence`, `40-dag-code-line-anchors` |
| Which architectural layer does which work | Layer lanes | `16-layer-lanes` |
| System growing step by step (`extends`) | Progressive series | `17a-progressive-1`, `17b-progressive-2` |
| Foundations stacked vertically *(layer comparison)* | Layer stack | `18-layer-stack` |
| Distribution, trend, long tail *(p99 / growth)* | Curve | `19-curve` |
| Hybrid icons + semantic infra shapes | Icons | `20-icon` |
| Multi-role business process *(who does what)* | Business swimlane | `22-swimlane` |
| Architecture with two paths (write/read, sync/async) | Two-flow system design | `25-system-two-flows` |
| Cloud VPC, subnets, trust boundaries, callout zoom | Cloud VPC & zones | `31-cloud-vpc-zones` |
| Event mesh, `fanout`/`fanin`, `pair`, `double`, `jumps` | Event mesh pipeline | `32-event-mesh-pipeline` |
| Slide-ready `clean`/`blueprint` architecture or swimlane | Clean slide / blueprint | `34-clean-slide-blueprint` |
| Feedback cycle that amplifies (`R`) or balances (`B`) *(idea)* | Causal loop | `26-causal-loop` |
| Options positioned across two trade-off forces *(idea)* | 2×2 matrix / wireframe | `27-matrix-2x2`, `43-priority-matrix-wireframe` |
| Drop-off / survival or weighted flows across stages *(idea)* | Funnel / Sankey | `28-funnel`, `42-sankey-conversion-funnel` |
| Named concepts joined by explicit verbs *(idea)* | Concept map | `29-concept-map` |
| Distributed trace waterfall (OpenTelemetry spans) | Trace waterfall | `41-distributed-trace-waterfall` |
| Auto-DAG architectures (K8s, RAG, C4, Saga, GitOps, story) | Auto-DAG templates | `35-dag-microservices-k8s`..`39`, `44` |

Read the chosen section in `references/figure-types.md` before writing the spec. Do not mix `sequence` (time interaction), `state` (one entity's lifecycle), and `swimlane` (who does what) in one diagram.

### 4. Write the spec (copy a template, never start blank)

Set `"strategy"` to your step-1 choice (optional `"$schema": "../assets/spec.schema.json"` enables editor autocomplete). Six things to remember:

1. **Auto-layout & smart routing/connectors:** Set `"layout": "dag-auto"` (auto-picks `dag-lr` vs `dag-tb` or serpentine folding with label-aware and channel-density-aware gaps plus compound cluster-aware zone packing), `"dag-lr"`, `"dag-tb"`, `"radial"` (`center`, `radius`, `ringGap`, `startAngle`), or `"grid"` (`cols`, `gapX`, `gapY`, `align`) to omit `x, y` and auto-arrange nodes, zones, and back-edges (pin `x, y` or nudge `dx`/`dy` anytime). Default spacing is generous (`rankGap: 112`, `nodeGap: 60`, relative `80`/`64`) so concurrent connectors have dedicated parallel lanes. Also use relative placement (`rightOf`/`leftOf`/`below`/`above`/`centerX`/`centerY`), auto-fit `frame`/`cloudzone` (`contains`, `zone`, `sub`), `boundary` (`between`), `callout`, `tag`/`tags`, `link`/`tooltip`, `elbow: true`, `route: "auto"` / `"astar"` (Orthogonal A* obstacle router with corridor separation) / `u-top` / `u-bottom`, `fanout`/`fanin`/`pair`, `double`, `step`/`protocol`/`pill`, `jumps: true`, `sequence` `activate`/`deactivate`/`sync`/`async`/`lost`, and horizontal/vertical `swimlane` with `preset`.
2. **Shape & icon match the role:** Never draw DBs, caches, queues, streams, LBs, buckets, monitors, or AI models as plain boxes. Use `{"t":"node","preset":"..."}` (**258 presets across 17 domains**, **194 brand SVG logos**, **188 vector icons**) or the **20 shape families** (`references/component-catalog.md`, `ve.py --presets`). Across **83 element types**, use specialized notation: `c4`, `k8s`, `cloudzone`, `uml`, `state`, `gantt`, `mindmap`, `bar`, `donut`, `brace`, `sticky`, `bubble`, framed `legend`, plus `matrix`, `funnel`, `trace`, `sankey`, `wireframe`, and smart `code` panels (`lineNumbers`, `startLine`, `highlight`, `diff`, `<id>.line.<N>` anchors). Type `sequence` actors and `swimlane` nodes too.
3. **Real values beat placeholders:** `user:1`, `429`, `POST /orders`, `TTL 60s` — never generic "key", "error", "request".
4. **Color is meaning:** Default `ink`, no fill; max **3 accent colors** (`err` broken, `node` good, `l4` focus/new, `warn` affected/waiting, `hot` active request). Use `lit-dark`/`lit-light` for literal physical brightness. Five WCAG-verified palettes: `default`, `warm`, `slate`, `ocean`, `pastel`.
5. **Guide the eye:** Number multi-region stories ① ② ③, link side panels with one dashed pointer, gloss terms in plain words, give abstract categories a concrete source example.
6. **Target width & legibility:** Default `article` column is 666px (keep width ≤ ~800u; stack vertically or split instead of shrinking text). Use `--target docs|slide|wide|og` (`og` = `1200x630` social share card) for wider canvases. Spec files accept `.json`, `.yaml`/`.yml`, or compact `.ve` Architecture DSL (`--emit-dsl`), plus repo-wide defaults in `ve.config.json`/`.verc.json` (`--config`).

**9-line pre-render checklist** (saves 1–2 rounds):
1. Every arrow carries a real fact; drop empty replies.
2. No unrequested actors unless a step needs a receiver.
3. Tallest column ≤ 7 rows (else use 2 columns or split).
4. Decisions: one outgoing edge per side; place targets on those sides.
5. Content width ≤ 780u (for default 666px column); keep ≥48–60u between blocks sharing a connector corridor so parallel lines never stack.
6. Free labels sit on straight segments, ≥12u clear of frames, lifelines, axes.
7. ≤3 accents; `err` only for broken/failed; frames stay `muted`.
8. Every term/premise is explained, replaced, or on the "surely knows" list.
9. Multi-region figures numbered ① ② ③; every side panel linked by one dashed line.

### 5. Validate and render

```bash
# Instant pure-Python validation (<0.2s, no Chromium)
python3 <skill-dir>/scripts/ve.py <spec.json> --dry-run --strict

# Render (.excalidraw + .svg + -light.png + -dark.png)
python3 <skill-dir>/scripts/ve.py <spec.json> [--out DIR] [--open]
```

First time on a machine: run `ve.py --check` (or `pipx install -e .` / Zero-Node wheel for global `ve` & `ve-mcp`). Key CLI options (`references/spec.md`):
- **Authoring, Config, Upgrade & Validation:** `.json`/`.yaml`/`.yml`/`.ve` spec inputs, `--emit-dsl [PATH|-]`, `--config PATH` (auto-discovers `ve.config.json`/`.verc.json`), `--upgrade-dir REPO_DIR [-o DIR] [--upgrade-preview] [--upgrade-fix] [--max-preview 20]`, `--dry-run` / `--validate` (<0.2s pure-Python lint with structured `Diagnostic` & `ve_metrics.py`), `--strict`, `--fix [--fix-in-place | -o PATH] [--fix-aggressive]`, `--audit-visual [light.png [dark.png]]`, `--visual-diff BASE CURR [-o diff.png]` & `--visual-diff-dir BASE_DIR CAND_DIR [--out-diff-dir DIR]`, `--daemon` / `--daemon-start|stop|status`, `--watch`, `--studio [--port 4321]`, `--sync-layout FILE.excalidraw`, `--json`.
- **Repo Scanner, 13+1 Importers, Diff & MD Dialects:** `--scan REPO_DIR [-o DIR] [--scan-render] [--scan-html]` (Living Architecture Pack + `ARCHITECTURE.md` + multi-view offline HTML Explorer), `--from mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|otel|excalidraw|drawio|dot|dbml|auto [--emit-spec PATH|-]` (9 Mermaid diagram types + 12 infra/trace/diagram formats), `--diff OLD NEW` & `--diff-git revA..revB:path [--diff-hide-unchanged]`, `--sync-md DOCS.md [--md-dialect github|obsidian|slidev|marp|docusaurus] [--include-mermaid] [--check]`, plus GitHub Action `action.yml` (`docs/github-action.md`).
- **Interactive Explorer, Storytelling, Animations & Exports:** `--interactive` (clickable SVG `link`/`tooltip` + offline HTML Explorer with pan/zoom/search/palettes), `--steps [--steps-dim] [--steps-pptx [--pptx-theme light|dark] [--pptx-aspect 16:9|4:3]] [--steps-apng] [--steps-gif] [--anim-delay 1200]` (HTML + `.pptx` + pure-Python APNG/GIF89a), `--animate [flow|pulse|steps]`, `--style sketch|clean|blueprint`, `--target article|docs|slide|wide|og`, `--palette default|warm|slate|ocean|pastel|<file.json>`, `--scale 2`, `--transparent`/`--frameless`, `--standalone-svg`, `--svg-only`, `--page out.html|out.pdf`.
- **Warm Multimodal MCP v3 & Localization:** `ve-mcp` / `scripts/mcp_server.py` (10 stdio JSON-RPC tools: `validate_spec`, `search_presets`, 14-format `import_source`, daemon-backed warm `render_diagram` with `include_images` base64 PNG blocks, `autofix_spec`, `diff_diagrams`, `scan_repository`, `audit_visual`, `get_template`, `polish_and_render`; Resources `ve://templates`, `ve://strategies`, `ve://schema`, `ve://cheatsheet`; Prompts `draw-figure`, `fresh-eyes-review`, `architecture-diff`; templates in `configs/mcp/`); `--extract-labels LANG`, `--lang LANG`, `--source FILE`, `--icons`, `--presets`, `--lib FILE`.

Fix every `✗` hard error; resolve every `•` nudge or justify keeping it.

### 6. Inspect both PNGs, review, and iterate

Open **both** `<name>-light.png` and `<name>-dark.png` with the image reader. Follow `references/review.md` (Pass 1 content/reader/premises → Fresh-eyes subagent review Parts A & B → Pass 2 layout → Pass 3 dark theme). Expect 2–4 rounds. For rough ideas with a human present, show the first clean draft and ask *"Is this what you meant?"* before polishing.

## Security & Sensitive Topics

Draw **mechanism and defence only** (what the weakness is, why it exists, what condition triggers it, where each defence stops it). Never include runnable exploits, payloads/shellcode, offsets/gadget chains, target commands, bypass recipes, or real secrets (`ve.py` fails on attack-shaped strings under `strategy: "vulnerability"`).

## When No Type Fits & Where Files Go

See `references/figure-types.md` ("Rare figure types" & "Building from primitives") for uncommon diagrams. Keep `<name>.json` beside its outputs:
- **Markdown / chat / slide / docs:** `-light.png` or `-dark.png` (`--transparent --scale 2` for crisp slides; `--standalone-svg` for auto light/dark SVG).
- **Controlled web page:** `.svg` + `dist/assets/tokens.css` (or `--standalone-svg`).
- **Hand editing:** `.excalidraw` on excalidraw.com.

## Bundled References

| File | Read when |
|---|---|
| `references/strategies.md` | Step 1: figure set, mandatory rules, and pitfalls for the 13 strategies |
| `references/figure-types.md` | Step 3: rules and gotchas for all 45 templates + rare types |
| `references/component-catalog.md` | Any technical/architecture/sequence figure: 17 domains, 20 shape families, 258 presets, 194 logos |
| `references/spec.md` | Exact JSON syntax, layout/connectors, CLI flags, and lint checks |
| `references/visual-language.md` | Shape semantics, color tokens/palettes, layout, arrows, guiding the eye |
| `references/review.md` | Step 6: 3-pass checklist, Fresh-eyes prompt (Parts A & B), common fixes |
| `references/lessons-from-runs.md` | Distilled empirical rules & pre-render checklist |
| `references/sources.md` | Licenses, icon/logo attributions, `references/samples/` |
| `docs/design-notes.md` | Background: 4-model trial logs, Java4Shell case study, renderer internals, extended recipes |
| `examples/*.json` | Always: copy one of the 45 templates as your starting point |
