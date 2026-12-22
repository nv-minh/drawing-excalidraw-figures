---
name: drawing-excalidraw-figures
description: Draws hand-drawn Excalidraw figures (editable .excalidraw scenes plus themed SVG and Light/Dark PNGs) explaining technical architectures, mechanisms, business flows, or rough ideas — system design, AWS/GCP/Azure cloud, AI/Agentic RAG, 2.5D isometric VPCs, Bento & Tech Radar, sequence diagrams, swimlanes, state machines, ER/class diagrams, byte/packet layouts, timelines, hash rings, trees, charts, funnels, matrices, concept maps, metaphors. Use whenever a doc, lesson, note, or answer needs a clear diagram, or when asked to "vẽ hình", "vẽ sơ đồ", "vẽ Excalidraw", "vẽ sequence", "vẽ swimlane", "vẽ state", "vẽ kiến trúc hệ thống", "minh hoạ cơ chế", "thêm hình cho bài", "mô hình hoá ý tưởng", "diagram this", "visualize this idea".
---

# Drawing Excalidraw Figures

Turn one idea into a whiteboard-clarity Excalidraw figure: an editable `.excalidraw` scene (`groupIds` + native arrow bindings), a token-colored `.svg` (zero hardcoded hex), and Light/Dark `.png` previews.

Text inside figures follows the source language (Vietnamese explanations + English technical terms as written). Skill docs are English; `examples/` labels are Vietnamese on purpose.

## The Load-Bearing Rule

**Draw the SHAPE of the idea, not a list of boxes.**
Turn time into length, data into cells holding real values, limits into dashed lines, failures into `err` strokes, and roles into distinct component silhouettes.

## Workflow (6 Steps in Order)

### 1. Ask what is unclear, then name reader, strategy & one sentence

**Ask once, before drawing.** When the reader, the scope, the look or a number is open *and* the answer would change the figure, ask one round of **≤3 questions** (`AskUserQuestion` if you have it, else a numbered list), each with 2–4 concrete suggestions taken from the request, the recommended one first (question bank: `references/strategies.md`). For the look, show `docs/images/looks.png`, or `--looks` once a draft exists. Clear request → draw right away. Nobody to answer → take the recommended options and list them as assumptions at hand-over.

1. **Pick reader:**
   - **Newcomer** → *Explainer mode*: everyday example/metaphor (`08`, `30`), gloss every term, 3–5 clusters, split via `extends` (`17a`/`17b`).
   - **Developer** → *Compact mode*, glossing anything outside daily coding.
   - **Specialist** → *Compact mode*, native terms and real numbers.
2. **Write "surely knows" list** (3–8 items the reader actively does; using an API ≠ knowing its internals).
3. **Pick `"strategy"`** (13 options in `references/strategies.md`: `process-flow`, `interaction`, `incident`, `vulnerability`, `architecture`, `mechanism`, `data-model`, `decision`, `concept`, `knowledge-summary`, `note`, `life-problem`, `idea`) and set `"source"` when drawing from a file.
4. **Term list:** every unfamiliar term is glossed beside it, replaced, or on the "surely knows" list.
5. **Caption test:** write `"Looking at this figure, the reader SEES ... that the paragraph does not show"` (goes into `"caption"`). For rough ideas, first isolate one ≤20-word claim.

### 2. List facts and premises
- **Technical/process:** list components (tagged with semantic preset `postgres`/`redis`/`kafka`/`aws-lambda`/`ai-agent`...), real endpoints/commands/events/timeouts, exact numbers copied verbatim, and normal-case premises.
- **Rough idea:** concepts (writer's words), relations (verbs or `+`/`-`), core tension/loop, claim.

### 3. Pick a template (58 templates in `examples/`)

| Goal / Figure Family | Starter Templates (`examples/<stem>.json`) |
|---|---|
| Request flow, explained steps, failure branch, decision | `01-request-flow`, `30-explained-flow`, `09-failure-branch`, `10-decision-tree` |
| Anatomy, byte/packet layout, B+Tree/LSM, code evidence | `02-anatomy`, `03-byte-cells`, `15-code-evidence`, `40-dag-code-line-anchors`, `53-systems-packet-and-btree` |
| Time, latency, trace waterfall, thresholds, curves | `04-timeline`, `41-distributed-trace-waterfall`, `05-threshold`, `19-curve` |
| Comparisons, progressive growth, layer stacks/lanes | `06-before-after`, `07-two-views`, `16-layer-lanes`, `17a-progressive-1`/`17b`, `18-layer-stack` |
| Sequence protocols (`alt`/`opt`/`loop`, activations) | `11-sequence`, `21-sequence-frames`, `33-sequence-activations` |
| State machines, business swimlanes, ER/UML, hash ring | `12-state-machine`, `23-composite-state`, `22-swimlane`, `13-er-table`, `24-er-crowfoot`, `14-hash-ring` |
| System design, VPC zones, event mesh, clean slides | `56-ride-hailing-hatched`, `57-eks-ai-platform-colorful`, `20-icon`, `25-system-two-flows`, `31-cloud-vpc-zones`, `32-event-mesh-pipeline`, `34-clean-slide-blueprint` |
| Auto-DAG architectures (K8s, RAG, C4, Saga, GitOps) | `35-dag-microservices-k8s` .. `39-dag-cicd-gitops-deploy`, `44-dag-progressive-cloud-story` |
| AWS / GCP / Azure cloud & multi-cloud DR | `45-aws-serverless-ecommerce`, `46-gcp-data-ai-lakehouse`, `47-azure-enterprise-landing-zone`, `48-multicloud-dr-active-active` |
| Polished production cards, AI/Agentic Glass, 2.5D Iso | `49-isometric-cloud-platform`, `50-cloud-visual-showcase`, `51-polished-production-microservices`, `52-ai-agentic-rag-platform`, `54-isometric-cloudcraft-vpc` |
| Bento overview & Tech Radar | `55-platform-bento-and-tech-radar` |
| Ideas, strategy, funnels, Sankey, 2×2, wireframes, metaphors | `08-metaphor-token-bucket`, `26-causal-loop`, `27-matrix-2x2`, `28-funnel`, `29-concept-map`, `42-sankey-conversion-funnel`, `43-priority-matrix-wireframe` |

Read the matching section of `references/figure-types.md` before authoring. Never mix `sequence`, `state`, and `swimlane` in one diagram.

### 4. Author the spec (copy a template, never start blank)

Look things up, do not read whole references: `ve.py --explain arrow frame layout` prints just those types, keys or sections of `spec.md`; `ve.py --presets <word>` and `--icons <word>` search the catalog. Specs accept `.json`, `.yaml`/`.yml`, or `.ve` DSL (`--emit-dsl`), plus repo defaults in `ve.config.json`. Core rules:
1. **Layout & smart routing:** Use `"layout": "dag-auto" | "dag-lr" | "dag-tb" | "radial" | "grid" | "bento"` (`colSpan`/`rowSpan`), or relative anchors (`rightOf`/`below`/`centerX`), auto-fit `frame`/`cloudzone` (`contains`), `boundary` (`between`), `callout`, `route: "auto" | "astar" | "spline" | "u-top" | "u-bottom"`, `fanout`/`fanin`/`trunk` (metro bus)/`pair`, `labelStyle: "auto-halo"`, named `ports` (`api:gRPC -> orders:gRPC`), ER field anchors (`orders.user_id -> users.id`), `jumps: true`, and `--animate flow|pulse|steps|packets`.
2. **Semantic shapes & anatomy:** Use `{"t":"node","preset":"..."}` (**414 presets / 22 domains** incl. 132 AWS/GCP/Azure + 24 AI/Hardware, **294 offline logos**, **188 vector icons**; `references/component-catalog.md`), 5 variants (`silhouette`/`tile`/`card`/`badge`/`iso`), card anatomy (`metrics`, `statusDot`, `tech`, `ribbon`, `replicas`, `badgePos`), and systems macros (`context_window`, `packet`, `radar`, `datastruct`, `isoscene`).
3. **Real values:** `user:1`, `429`, `POST /orders`, `TTL 60s` — never placeholders.
4. **Look & color:** Architecture, cloud and platform figures are colorful by default: `"style": "hatch"` when blocks carry icons (hatched zones, colored icon tiles; `"autoLegend": true` if hues need a key), `"style": "colorful"` when they are mostly text boxes (pastel blocks, dashed nested frames, automatic legend). Give each plain box a `category` (a preset has one): **one hue, one meaning**, no cap. Add `"iconStyle": "brand"` when the products themselves matter. Lessons, mechanisms and notes stay in `sketch` with `ink` + ≤3 accents (`colorMode: "minimal"`). Also: `clean`, `blueprint`, `modern-saas`, `whiteboard`, `polished`; `colorMode: "cloud"|"provider"|"tier"` (≤8 accents); **13 WCAG palettes**; `surface` (`flat`/`gradient`/`glass`/`hatch`), `elevation` (`0..3`), `glow`, `fontPreset`, `edgeKind`, `canvasBg`, `header`/`footer`, `autoLegend`.
5. **Guide the eye:** Number multi-region stories ① ② ③; connect side panels with one dashed pointer; gloss terms.
6. **Target width:** a document, README, lesson or report is `article` (default, `666px`; drop a copied template's `target`; stack instead of shrinking). Only a page as wide as the figure is `--target docs`; also `slide|wide|og`.

**9-line pre-render checklist:**
1. Every arrow carries a real fact; drop empty replies.
2. No unrequested actors unless a step needs a receiver.
3. Tallest column ≤ 7 rows (else 2 columns or split).
4. Decisions: one outgoing edge per side; place targets on those sides.
5. Width ≤ 700u (`article`); ≥48–60u between blocks; a labelled arrow needs `8u × characters + 55` between its shapes (76u when stacked).
6. Free labels sit on straight segments, ≥12u clear of frames, lifelines, axes.
7. ≤3 accents and `muted` frames, or one hue per category (`hatch`/`colorful`); `err` marks what is broken.
8. Every term/premise is explained, replaced, or on the "surely knows" list.
9. Multi-region figures numbered ① ② ③; every side panel linked by one dashed line.

### 5. Validate and render

```bash
python3 <skill-dir>/scripts/ve.py <spec.json> --dry-run --strict            # instant pure-Python lint (<0.2s)
python3 <skill-dir>/scripts/ve.py <spec.json> --fix --fix-in-place          # auto-repair geometric lint warnings
python3 <skill-dir>/scripts/ve.py <spec.json> --looks --out DIR             # one picture, four styles: the user picks by eye
python3 <skill-dir>/scripts/ve.py <spec.json> --out DIR --audit-visual      # render (.excalidraw/.svg/PNGs) + pixel QA
python3 <skill-dir>/scripts/ve.py <spec.json> --daemon --out DIR            # warm Chromium daemon (5-8x faster)
```

First-time setup: `ve.py --check`. Full CLI & MCP reference (`--from`, `--scan`, `--diff`, `--sync-md`, `--studio`, `--steps`, `--interactive`, `ve-mcp`): see `references/spec.md`. Fix every `✗` hard error and resolve or justify every `•` nudge.

### 6. Inspect both PNGs and iterate

Open **both** `<name>-light.png` and `<name>-dark.png` with the image reader and verify against `references/review.md` (Pass 1 content/premises → Fresh-eyes review → Pass 2 layout → Pass 3 dark theme). Expect 2–4 rounds.

## Security & Sensitive Topics

Draw **mechanism and defence only** (weakness, trigger condition, stopping defence). Never include runnable exploits, payloads/shellcode, gadget chains, target commands, bypass recipes, or real secrets (`ve.py` blocks attack-shaped strings under `strategy: "vulnerability"`).

## Where Files Go

Keep `<name>.json` beside its outputs:
- **Markdown / chat / slides / docs:** `-light.png` or `-dark.png` (`--transparent --scale 2`, or `--standalone-svg`).
- **Web page:** `.svg` + `dist/assets/tokens.css` (or `--standalone-svg`).
- **Hand editing:** `.excalidraw` on excalidraw.com.

## Bundled References

| File | Read when |
|---|---|
| `references/strategies.md` | Step 1: question bank, rules and pitfalls for the 13 strategies |
| `references/figure-types.md` | Step 3: rules & gotchas for all 58 templates + rare types |
| `references/component-catalog.md` | When `--presets <word>` is not enough: 22 domains, 21 families, 414 presets, 294 logos |
| `references/spec.md` | When `--explain` is not enough: full CLI/MCP flags, lint rules |
| `references/visual-language.md` | Shape semantics, color tokens, 13 palettes, 8 styles, arrow rules |
| `references/review.md` | Step 6: 3-pass checklist, Fresh-eyes prompt, common fixes |
| `references/lessons-from-runs.md` | Distilled empirical rules & pre-render checklist |
| `references/sources.md` | Licenses, attributions, `references/samples/` |
| `docs/design-notes.md` | Renderer internals, 4-model trial logs, extended recipes |
| `examples/*.json` | Always: copy one of the 58 templates as your starting point |
