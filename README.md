# drawing-excalidraw-figures

**English** · [Tiếng Việt](README.vi.md)

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/11-sequence-en-dark.png"><img src="docs/images/examples/11-sequence-en-light.png" alt="Sequence figure drawn by the skill" width="620"></picture></p>

Turn a technical passage, or a rough idea that exists only as words, into a hand-drawn Excalidraw figure - not a row of boxes joined by arrows, but a figure where time becomes length, data becomes cells with real values, and a limit becomes a line.
A skill for Claude Code, Codex CLI, or any agent that can read SKILL.md: you hand over the text, the agent writes a short JSON spec, runs one command, and gets four files.

```
fig.excalidraw   the source scene - drop it on excalidraw.com to keep editing
fig.svg          static SVG, colors as var(--token), correct in light and dark mode
fig-light.png    preview in the 666px reading column, light theme
fig-dark.png     preview, dark theme
```

**Why it is worth using:**

- **Keeps editing smoothly & syncs back** - `.excalidraw` opens on excalidraw.com with composite components grouped (`groupIds`), reciprocal native arrow bindings (`startBinding`/`endBinding`), deterministic seeds, and `customData.veId` tags so dragging any node moves its parts and arrows together — and `--sync-layout` (or Live Studio v3 drag-to-move & corner resize) writes manual edits back into the JSON spec
- **Two correct themes, 3 visual styles & 5 WCAG palettes** - SVG colored by tokens (plus scoped `--standalone-svg` using `svg[data-ve-fig]` for self-contained light/dark SVG on GitHub/Notion without polluting `:root`), `--style sketch | clean | blueprint`, `--palette default | warm | slate | ocean | pastel | <custom.json>`, `--target article | docs | slide | wide | og` (`1200x630` social share card), `--scale 2` HiDPI Retina PNGs, `--transparent` / `--frameless` PNGs, and repo-wide defaults via `ve.config.json` / `.verc.json` (`--config`)
- **Auto-layout (`dag-auto`, `radial`, `grid`), Orthogonal A* routing, compact `.ve` DSL & 83 element types** - author specs in JSON, YAML (`.yaml`/`.yml`), or compact 1:1 `.ve` Architecture DSL (`--emit-dsl`), omit coordinates with compound cluster-aware Sugiyama auto-layout (`dag-auto` / `dag-lr` / `dag-tb`), concentric `radial`, or balanced `grid`, route around dense obstacles with Orthogonal A* (`route: "astar"` + `SegmentTracker` corridor separation) or `route: "auto"`, attach clickable `link` / `tooltip` metadata, or refine with relative placement (`rightOf`/`below`/`centerY`), auto-fit `frame`/`cloudzone` (`contains`, `zone`, `sub`), header-strip `tag` polish on `entity`/`table`, `boundary`, `callout` zoom cones, rounded `elbow` bends, U-turn detours, automatic port spreading, `fanout`/`fanin`/`pair`/`double`, `step`/`protocol` pills, line-jump bridges, `sequence` activations, horizontal & vertical `swimlane`, smart `code` panels (`lineNumbers`, `startLine`, `highlight`, `diff`, `<id>.line.<N>` anchors), plus **17+ extended primitives**: `c4`, `k8s`, cloud provider zones, 3-compartment `uml`, composite `state`, framed `legend`, `brace`, `sticky`, `bubble`, `gantt`, `mindmap`, horizontal/stacked `bar`, `donut`, `matrix`, `funnel`, `trace`, `sankey`, and `wireframe`
- **20 semantic technical shape families & 194 offline brand logos** - databases draw as 3-disc cylinders (`db`), caches as layered RAM slabs (`cache`), object stores as buckets (`bucket`), queues as EIP open-ended channels (`queue`), streams as partitioned pipes (`pipe`), load balancers as fan-out hexagons (`gateway`), plus hardware/GPU racks (`rack`), Cisco L2/L3 network symbols (`net`), EIP routers/splitters/filters/webhooks (`eip`), DevOps Git/CI-CD/registry/flags (`repo`), data warehouse/lakehouse/BI (`lake`), blockchain/WAL/Merkle (`ledger`), CNCF pods/fleets (`cluster`), and event buses/WebSockets/ring buffers (`bus`) — with **258 one-line `node` presets across 17 domains** and typed sequence actors
- **Repo Scanner, 13+1 Importers (9 Mermaid types), Batch Upgrade, Interactive Explorer, Pure-Python APNG/GIF & 5 MD Dialects** - scan any local repository into a Living Architecture Pack + `ARCHITECTURE.md` + multi-view offline HTML Explorer (`--scan <repo> --scan-html`), audit and upgrade repo diagrams with Groups A/B/C/D cost reports (`--upgrade-dir <repo>`), convert **13 formats** (9 Mermaid diagram types, Docker Compose, SQL DDL, Kubernetes YAML, GitHub Actions, Prisma, OpenAPI/Swagger, Terraform, OpenTelemetry/Jaeger traces, Excalidraw, Draw.io XML, Graphviz DOT, and DBML) directly into specs (`--from ...`), auto-repair geometric/layout warnings (`--fix` v2), visualize architectural changes across files, git refs, or PRs (`--diff` / `--diff-git` + GitHub Action [`action.yml`](docs/github-action.md)), keep Markdown docs synced across 5 dialects (`--sync-md --md-dialect github|obsidian|slidev|marp|docusaurus`), export single-file clickable Interactive HTML Explorers (`--interactive`), and build progressive HTML decks, native PowerPoint `.pptx` slides (`--steps --steps-pptx`), pure-Python APNG/GIF89a animations (`--steps-apng` / `--steps-gif`), or CSS-animated SVGs (`--animate flow|pulse|steps`)
- **Pixel Visual QA, Warm Daemon, Studio v3, Zero-Node Wheels & Warm Multimodal MCP v3** - audit rendered PNGs for edge clipping, whitespace balance, and real WCAG 2.1 contrast (`--audit-visual`), gate single-image (`--visual-diff`) or batch directory (`--visual-diff-dir`) visual regressions with CI Visual QA Gate, consume structured `Diagnostic` records + pure-stdlib `ve_metrics.py` telemetry, install `ve` & `ve-mcp` via `pipx` or Zero-Node prebuilt wheels (`.github/workflows/release.yml`, ready-made configs in [`configs/mcp/`](configs/mcp/README.md)), keep Chromium warm (`--daemon`), edit visually in Live Studio v3 (`--studio`), validate in <0.2s without Chromium via `--dry-run` / `--strict` + `assets/spec.schema.json`, or call `ve-mcp` over stdio JSON-RPC 2.0 (**10 tools** including daemon-backed `render_diagram` with `include_images` base64 PNG blocks, `get_template`, and `polish_and_render`, plus MCP Resources & Prompts)
- **Fully offline after setup & interactive gallery** - engine, fonts, 194 brand SVG logos, and 188 vector icons live in the repo; try live style, palette, and theme switching in the [Interactive Gallery Playground](https://drawing-excalidraw-figures.vercel.app/#playground)
- **A gatekeeping tool** - blocks overflowing text, arrows through boxes, off-token colors, and schema typos (`did you mean?`) at render time, catches pixel-level clipping/contrast regressions with `--audit-visual` / `--visual-diff`, and auto-fixes most geometric collisions with `--fix`; the rest is your eye's call

Try live style, palette, and theme switching in the [Interactive Gallery Playground](https://drawing-excalidraw-figures.vercel.app/#playground), or see what happens when four AI models race on the same brief: [32 figures, eight cases](https://drawing-excalidraw-figures.vercel.app/#so-sanh).

## Not only for engineering

A business pitch, a concept that needs teaching, a tangled 2 a.m. note, an internal process: every idea has its own shape.
For a rough idea, the skill first writes one sentence - "this idea really says that..." - lists the concepts, relations and tensions in the writer's own words, then picks the figure type from the idea's structure: causal loop, 2x2 matrix, funnel, concept map, timeline, swimlane.
When there is someone to ask, the skill shows the first draft and asks "is this what you meant?" before polishing.

<table>
<tr><td width="50%" valign="top"><a href="evals/ghi-chu-ca-nhan/prompt.md"><img src="docs/images/y-tuong/ghi-chu-light.png" alt="A quitting-decision note drawn as a timeline" width="380"></a><br><b>personal note</b> (reader: the writer, re-reading a week later)<br>quitting to join a startup: the real fear is five static years, not eight months of savings · <a href="evals/ghi-chu-ca-nhan/prompt.md">brief</a></td><td width="50%" valign="top"><a href="evals/giang-day-khai-niem/prompt.md"><img src="docs/images/y-tuong/giang-day-light.png" alt="Industrial moths drawn as four countable moth rows" width="380"></a><br><b>teaching a concept</b> (reader: a student meeting evolution for the first time)<br>industrial moths: no moth changes colour, the population's ratio does · <a href="evals/giang-day-khai-niem/prompt.md">brief</a></td></tr>
<tr><td width="50%" valign="top"><a href="evals/quy-trinh-to-chuc/prompt.md"><img src="docs/images/y-tuong/quy-trinh-light.png" alt="Expense approval as a three-role swimlane" width="380"></a><br><b>organizational process</b> (reader: an employee filing a first expense claim)<br>expense approval: team lead, accountant, a 2 million threshold and a red invoice · <a href="evals/quy-trinh-to-chuc/prompt.md">brief</a></td><td width="50%" valign="top"><a href="evals/y-tuong-kinh-doanh/prompt.md"><img src="docs/images/y-tuong/kinh-doanh-light.png" alt="Cut the price or hold it: which branch has a loop" width="380"></a><br><b>business idea</b> (reader: the coffee-shop owner, before the pricing meeting)<br>a rival cuts 10k a cup: hold the price because the regulars loop runs on its own · <a href="evals/y-tuong-kinh-doanh/prompt.md">brief</a></td></tr>
</table>

The four cases above live in `evals/`, with results and lessons in `references/lessons-from-runs.md`.
The `nguoi-moi-mat-khau-salt` case measures whether a newcomer understands the figure: the judge looks at the PNG as a parent who never programmed and answers three questions from the image alone.
Run it as a controlled comparison (with and without the skill, reported as `Δ`) as described in `evals/README.md`.

## The rules that carry weight

**Draw the SHAPE of an idea, not the list of its parts.**
A row of rectangles joined by arrows only says "A calls B" - something one sentence already said.
A good figure makes time into length, data into cells with real values, a limit into a line, an incident into a red stroke.

The skill was distilled from about 600 real Excalidraw figures from Hello Interview plus the owner's own corpus:
nothing guessed, every rule has its source recorded in `references/sources.md`.

## The six-step workflow

1. Ask who the reader is and what they already know (newcomer, developer, specialist), list the terms the figure must explain, and pick compact or newcomer-explainer mode. Then write exactly one sentence: "Looking at this figure, the reader SEES ... which the passage does not show." If you cannot write that sentence, do not draw.
2. List the facts: actors, steps, failure branches, real numbers taken verbatim from the source. For a rough idea: concepts, relations, tensions, and what the writer wants the reader to believe.
3. Pick the figure type by what must be seen (sequence, swimlane, state, ER, byte cells, timeline, threshold...).
4. Write the JSON spec - copy a template from `examples/`, never start from scratch.
5. Render with `ve.py`.
6. Open both PNGs and look until the figure can say the sentence from step 1 to that reader. A green tool does not yet mean a readable figure.

A figure can be right in every fact and still useless if it assumes the reader knows Base64, the heap or JIT: that is why step 1 asks about the reader first, and writes down what the reader surely knows.
Having used a thing every day is not knowing how it works inside: a Java developer who calls `Base64.decode` all day may still not know that 4 characters turn into 3 bytes, so step 2 also lists what the figure takes for granted and never says.
For newcomers the skill goes from an everyday example to the mechanism, puts a plain sentence beside each part, and has a ready "explained flow" type (`30-explained-flow`): a number, one line and a small example per step.
For security topics it draws the mechanism and the defence, and stops before anything that works as attack instructions (details in `SKILL.md`).

Each kind of content has its own strategy (`references/strategies.md`): process flow, interaction, incident, vulnerability, architecture, mechanism, data model, decision, concept, knowledge summary, note, everyday-life problem, rough idea.
A strategy says how many figures to draw, in what order, which types, and which reading-path rules are mandatory; put `"strategy"` in the spec and the tool checks for that kind.
Once the tool is clean, the skill hands the PNG to "fresh eyes" (a subagent that knows only the reader level, not the source) with four questions: where the eye starts, what the figure says, which words are unclear, which part seems unrelated.
Then the reviewer changes role: it understands every word on the figure, so instead of only asking what it did not understand, the skill has it list what the figure takes for granted; whatever the reader does not know and the figure never says is a hole, worse than an unknown word.

## Install

Requirements: Python 3.11+, Node.js 20.11+ (to build the Excalidraw bundle once), Playwright Chromium, and the fonts already in `assets/fonts/` (nothing is fetched from the network while rendering).

```bash
git clone https://github.com/nv-minh/drawing-excalidraw-figures.git
cd drawing-excalidraw-figures
npm install && npm run bundle
python3 -m pip install -r requirements.txt && python3 -m playwright install chromium

# check the environment: Python, bundle, Playwright, Chromium; prints the install command for anything missing
python3 scripts/ve.py --check

# optional: install global `ve` and `ve-mcp` CLI commands (see configs/mcp/ for IDE/desktop MCP configs)
pipx install -e .             # or: uv tool install -e .  /  pip install -e .

# try a bundled example right away and open what it rendered
python3 scripts/ve.py examples/03-byte-cells.json --out /tmp/fig --open
```

A missing Playwright makes `ve.py` print the one command that installs it, not a traceback.
Without Playwright's Chromium, `ve.py` uses the Chrome or Edge already installed (identical SVG); it asks you to install Chromium only when there is no browser at all.
There is no browser-free mode: the shapes, the text measuring and the SVG all come from the real Excalidraw library running in a browser.

For Claude Code to use it as a skill, put the whole folder into your skills directory:

```bash
mkdir -p ~/.claude/skills
cp -R drawing-excalidraw-figures ~/.claude/skills/
```

Codex CLI reads the same `SKILL.md` standard - only the install folder differs.
One clone serves both through a symlink:

```bash
mkdir -p ~/.codex/skills
ln -s ~/.claude/skills/drawing-excalidraw-figures ~/.codex/skills/drawing-excalidraw-figures
```

## Other agents: Antigravity, Cursor, Gemini CLI, Copilot

At its core the skill is a Markdown brief plus a Python CLI, so any agent that can read files and run commands can use it - Antigravity, Cursor, Windsurf, Gemini CLI, the GitHub Copilot coding agent.
For tools without a skills folder, add a few lines to their rules file (`AGENTS.md`, `.cursor/rules`, `.windsurfrules`, `.github/copilot-instructions.md`):

```text
When asked to draw a diagram, read <path-to-the-repo>/SKILL.md
and follow its six-step workflow exactly.
```

Step 6 (looking at both PNGs) needs a multimodal agent; every major model qualifies.
A text-only model can still draw - you just open the PNGs yourself.

`ve.py` walks up from its own location to find `engine/`, so it works placed under `~/.claude/skills/` or inside a larger project's `.claude/skills/`.

## The spec in 30 seconds

```json
{
  "_": "The reader SEES that a pool of 10 connections cannot serve 14 requests: 4 requests time out at second 2, before the first connection comes back at second 3.",
  "elements": [
    {"t":"axis","x":60,"y":352,"length":510,"gap":170,"ticks":["0s","1s","2s","3s"],"label":"t"},
    {"t":"span","x1":60,"x2":570,"y":28,"text":"10 requests hold a connection 3s per query · pool = 10","color":"muted"},
    {"t":"cells","id":"q","x":60,"y":46,"cw":510,"ch":13,"labels":["","","","","","","","","",""],"fill":"warn","fillStyle":"hachure"}
  ]
}
```

Run `python3 scripts/ve.py spec.json` and the four files appear.
Full syntax of every element: `references/spec.md`.

A few utilities come with it:

```bash
python3 scripts/ve.py --presets                              # list 258 technical presets across 17 domains
python3 scripts/ve.py --icons                                # list 194 offline brand SVG logos + 188 vector icons
python3 scripts/ve.py spec.json --dry-run --strict           # instant pure-Python schema + geometry validation (<0.2s, no Chromium)
python3 scripts/ve.py spec.json --fix --dry-run              # preview auto-repairs for overlaps, tight boxes & colliding labels
python3 scripts/ve.py spec.json --fix --fix-in-place         # apply deterministic auto-fixes directly in place
python3 scripts/ve.py --daemon-start && python3 scripts/ve.py spec.json --daemon   # warm Chromium daemon for sub-second renders
python3 scripts/ve.py spec.json --watch                      # keep Chromium warm & auto-rebuild on save
python3 scripts/ve.py spec.json --studio --port 4321         # Live Preview Studio v3 (drag/resize, floating inspector, 1-click Auto-Fix, templates)
python3 scripts/ve.py spec.json --sync-layout spec.excalidraw --in-place           # sync manual Excalidraw drags back into spec
python3 scripts/ve.py --scan . -o docs/arch --scan-render --scan-html  # Living Architecture Pack + multi-view Interactive HTML Explorer
python3 scripts/ve.py --upgrade-dir . -o /tmp/upgrade --json           # classify repo specs (Groups A/B/C/D) + JSON/MD/HTML cost reports
python3 scripts/ve.py --sync-md README.md docs/*.md --md-dialect github --assets-dir docs/img --check  # 5 dialects: github|obsidian|slidev|marp|docusaurus
python3 scripts/ve.py arch.ve --config ve.config.json --interactive --out /tmp/fig  # .ve/.yaml/.json + clickable Interactive HTML Explorer
python3 scripts/ve.py spec.json --emit-dsl arch.ve                     # emit compact 1:1 .ve Architecture DSL
python3 scripts/ve.py spec.json --open                                 # render, then open both PNGs
python3 scripts/ve.py spec.json --audit-visual --strict                # pixel-level Visual QA (clipping, whitespace, real WCAG contrast)
python3 scripts/ve.py --visual-diff base.png curr.png -o diff.png      # pixel visual regression diff (CI exit 0/1)
python3 scripts/ve.py --visual-diff-dir base/ cand/ --out-diff-dir diff/ --json    # batch PNG regression diff + JSON/MD summary
python3 scripts/ve.py spec.json --style clean --target og --palette ocean --scale 2 --transparent
python3 scripts/ve.py spec.json --style blueprint --frameless --standalone-svg --svg-only --json
python3 scripts/ve.py deploy.yaml --from k8s --out /tmp/fig  # 13+1 importers: mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|otel|excalidraw|drawio|dot|dbml|auto
python3 scripts/ve.py schema.prisma --from prisma --emit-spec -        # emit validated spec JSON to stdout
python3 scripts/ve.py --diff v1.json v2.json --out /tmp/diff           # color-coded architecture diff diagram
python3 scripts/ve.py --diff-git main..HEAD:docker-compose.yml --diff-hide-unchanged --out /tmp/diff
python3 scripts/ve.py spec.json --steps --steps-dim --steps-pptx --steps-apng --steps-gif --anim-delay 1000 --animate flow --out /tmp/deck
ve-mcp                                                       # Warm Multimodal MCP v3 server (10 tools, Resources, Prompts; configs/mcp/)
python3 scripts/ve.py a.json b.json --page post.html \
    --title "Base64 for newcomers" --caption "Two figures, read in order"   # several figures on one page; .pdf works too
python3 scripts/ve.py spec.json --extract-labels en          # pull every label into spec.en.labels.json to translate
python3 scripts/ve.py spec.json --lang en                    # render the English version, spec untouched
python3 scripts/ve.py spec.json --source post.md             # list numbers in the figure that the source lacks
```

Add `"$schema": "../assets/spec.schema.json"` to any spec for editor autocomplete and typo hints across all 258 presets, 194 brand logos, 188 icons, 20 shape families, zones, styles, and palettes. Programmatic Python callers can use `ve.RenderContext`, `ve.build_spec(spec, ctx=...)`, and `ve.render_spec(spec, out_dir, ctx=...)` without touching module globals.

A spec's `"caption"` (the step 1 sentence) is printed under its figure on the `--page` page and is translated with the labels.

## 20 semantic technical shape families & 194 offline brand logos

In technical and system-design figures, databases, caches, object buckets, queues, streams, load balancers, routers, CI/CD pipelines, lakehouses, and Kubernetes pods should never collapse into identical rectangles.
Every component maps to one of **20 unmistakable hand-drawn shape families** (~65 visual silhouettes across **17 domains**) paired with **194 offline brand SVG logos** (`assets/tech-logos.json`) rendered on dark-mode-safe pills — plus typed `sequence` actors (`preset`/`kind`/`icon`) and `"iconStyle": "brand" | "vector" | "none"`.

<table>
<tr>
<td width="50%" valign="top"><a href="references/component-catalog.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/components/core-12-dark.png"><img src="docs/images/components/core-12-light.png" alt="12 core technical shape families: clients, edge/LB, services, 3-disc SQL DB, RAM cache, S3 bucket, EIP queue, partitioned stream, observability, AI" width="380"></picture></a><br><b>12 core families (domains 1–9)</b><br><code>window</code> · <code>gateway</code> · <code>service</code> · <code>stack</code> · <code>db</code> (3-disc SQL, search, graph, vector, disk) · <code>cache</code> · <code>bucket</code> · <code>queue</code> · <code>pipe</code> · <code>cloud</code> · <code>monitor</code> · <code>ai</code></td>
<td width="50%" valign="top"><a href="references/component-catalog.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/components/extended-8-dark.png"><img src="docs/images/components/extended-8-light.png" alt="8 extended technical shape families: hardware/GPU rack, Cisco router/switch/firewall/VPN, EIP patterns, DevOps Git/CI-CD/registry/flag, data warehouse/lakehouse/BI, blockchain/WAL/Merkle, K8s pod/fleet, event bus/WebSocket/ring buffer" width="380"></picture></a><br><b>8 extended families (domains 10–17)</b><br><code>rack</code> (server, GPU, VM, bastion) · <code>net</code> (router, switch, firewall, VPN, NAT) · <code>eip</code> (splitter, filter, wiretap, webhook) · <code>repo</code> (Git, CI/CD, registry, flag) · <code>lake</code> (warehouse, lakehouse, BI) · <code>ledger</code> (blockchain, WAL, Merkle) · <code>cluster</code> (pod, control plane, ASG) · <code>bus</code> (event bus, WebSocket, ring buffer)</td>
</tr>
</table>

Use `{"t": "node", "preset": "..."}` to emit the right shape, subtype mark, and brand logo in one line (`python3 scripts/ve.py --presets` lists all **258 presets**; full guide in [references/component-catalog.md](references/component-catalog.md)):

```json
{"t":"node","preset":"nginx","id":"lb","x":0,"y":20}
{"t":"node","preset":"nestjs","id":"api","x":160,"y":24,"replicas":3,"color":"l4"}
{"t":"node","preset":"redis","id":"rd","x":360,"y":0,"sub":"TTL 60s"}
{"t":"node","preset":"postgres","id":"pg","x":360,"y":100,"text":"orders"}
```

## Forty-five figure types with ready templates

`examples/` holds **45 templates** across **83 element types**: request flow, anatomy, byte cells, timeline, threshold, before/after, two views, physical metaphor, failure branch, decision tree, sequence (including `alt`/`opt`/`loop` and `33-sequence-activations`), state machine, ER table, hash ring, code evidence, layer lanes, progressive series, layer stack, curve, icon, swimlane, composite state, ER crow's foot, system two flows, causal loop, 2x2 matrix, funnel, concept map, explained step-by-step flow, `31-cloud-vpc-zones` (VPC/subnet/DMZ auto-fit zones, boundaries, callout zoom), `32-event-mesh-pipeline` (`fanout`/`fanin`/`pair`/`double`/line jumps), `34-clean-slide-blueprint` (`clean` slide layout, relative placement, preset swimlane), plus **10 new Wave 1 golden templates** (`35-dag-microservices-k8s`..`44-dag-progressive-cloud-story`) covering 7 Auto-DAG cloud/RAG/C4/Saga/GitOps/storytelling blueprints, smart `code` line anchors (`<id>.line.<N>`, `lineNumbers`, `highlight`, `diff`), and the 5 new primitives (`matrix`, `funnel`, `trace`, `sankey`, `wireframe`).

Each template is a runnable JSON spec with Vietnamese labels and a `"strategy"` field; `--extract-labels en` and `--lang en` render it in English without editing it.

<table>
<tr>
<td width="50%" valign="top"><a href="examples/40-dag-code-line-anchors.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/40-dag-code-line-anchors-dark.png"><img src="docs/images/showcase/40-dag-code-line-anchors-light.png" alt="Smart code block with lineNumbers, diff, highlight and arrows anchored to line numbers" width="380"></picture></a><br><b>smart <code>code</code> line anchors &amp; diff</b> - <code>lineNumbers</code>, <code>diff</code>, <code>highlight</code>, and arrows anchored directly to <code>&lt;id&gt;.line.&lt;N&gt;</code> - <a href="examples/40-dag-code-line-anchors.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/41-distributed-trace-waterfall.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/41-distributed-trace-waterfall-dark.png"><img src="docs/images/showcase/41-distributed-trace-waterfall-light.png" alt="Distributed trace waterfall with nested spans and timeout callout" width="380"></picture></a><br><b>distributed trace waterfall (<code>trace</code>)</b> - nested OpenTelemetry spans, error timeout highlight, and span-anchored callout - <a href="examples/41-distributed-trace-waterfall.json">spec</a></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="examples/42-sankey-conversion-funnel.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/42-sankey-conversion-funnel-dark.png"><img src="docs/images/showcase/42-sankey-conversion-funnel-light.png" alt="Sankey weighted traffic ribbons paired with tapered conversion funnel" width="380"></picture></a><br><b>sankey &amp; conversion funnel (<code>sankey</code> + <code>funnel</code>)</b> - proportional flow ribbons paired with auto-computed <code>%</code> drop-off badges - <a href="examples/42-sankey-conversion-funnel.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/43-priority-matrix-wireframe.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/43-priority-matrix-wireframe-dark.png"><img src="docs/images/showcase/43-priority-matrix-wireframe-light.png" alt="2x2 priority matrix linked to a browser UI wireframe with sub-anchor callout" width="380"></picture></a><br><b>2x2 matrix &amp; UI wireframe (<code>matrix</code> + <code>wireframe</code>)</b> - quadrant chips linked directly into a low-fi browser mockup and sub-anchors - <a href="examples/43-priority-matrix-wireframe.json">spec</a></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="examples/35-dag-microservices-k8s.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/35-dag-microservices-k8s-dark.png"><img src="docs/images/showcase/35-dag-microservices-k8s-light.png" alt="Auto-DAG microservices architecture on Kubernetes with zero manual coordinates" width="380"></picture></a><br><b>auto-DAG Kubernetes microservices (<code>dag-auto</code>)</b> - zero manual coordinates, K8s namespace, scaled deployments, Postgres/Kafka/Redis - <a href="examples/35-dag-microservices-k8s.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/36-dag-rag-agent-pipeline.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/36-dag-rag-agent-pipeline-dark.png"><img src="docs/images/showcase/36-dag-rag-agent-pipeline-light.png" alt="RAG and tool-calling AI agent pipeline inside a GCP VPC cloudzone" width="380"></picture></a><br><b>RAG &amp; tool-calling AI agent (<code>dag-lr</code> + <code>cloudzone</code>)</b> - guardrails, vector DB, LLM orchestrator, MCP tool server, and GCP VPC boundary - <a href="examples/36-dag-rag-agent-pipeline.json">spec</a></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="examples/31-cloud-vpc-zones.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/31-cloud-vpc-zones-en-dark.png"><img src="docs/images/examples/31-cloud-vpc-zones-en-light.png" alt="Cloud VPC with auto-fit DMZ and subnet zones, trust boundary, and callout zoom" width="380"></picture></a><br><b>cloud VPC zones &amp; callout zoom</b> - auto-fit <code>frame</code>/<code>cloudzone</code> subnets, trust <code>boundary</code>, and detail zoom cone - <a href="examples/31-cloud-vpc-zones.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/32-event-mesh-pipeline.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/32-event-mesh-pipeline-en-dark.png"><img src="docs/images/examples/32-event-mesh-pipeline-en-light.png" alt="Event mesh pipeline with fanout, fanin, pair, double connectors, and line jumps" width="380"></picture></a><br><b>event mesh smart connectors</b> - <code>fanout</code>, <code>fanin</code>, request/response <code>pair</code>, <code>double</code> arrows, and line-jump bridges - <a href="examples/32-event-mesh-pipeline.json">spec</a></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="examples/33-sequence-activations.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/33-sequence-activations-en-dark.png"><img src="docs/images/examples/33-sequence-activations-en-light.png" alt="Sequence diagram with typed semantic actors and activation bars" width="380"></picture></a><br><b>typed sequence &amp; activations</b> - semantic DB/gateway/queue actors paired with lifeline activation bars - <a href="examples/33-sequence-activations.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/34-clean-slide-blueprint.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/34-clean-slide-blueprint-en-dark.png"><img src="docs/images/examples/34-clean-slide-blueprint-en-light.png" alt="Clean presentation slide blueprint rendered with crisp geometric strokes" width="380"></picture></a><br><b>clean slide style (<code>--style clean</code>)</b> - crisp presentation aesthetic (not only hand-drawn sketch), relative layout, and preset swimlanes - <a href="examples/34-clean-slide-blueprint.json">spec</a></td>
</tr>
</table>

### Auto-Layout (`dag-auto`, `radial`, `grid`), Orthogonal A* Router, `.ve` DSL, 13+1 Importers, Interactive Explorer, Pure-Python APNG/GIF & Warm Multimodal MCP v3

- **Auto-Layout (`dag-auto`, `dag-lr`, `dag-tb`, `radial`, `grid`), Orthogonal A* Router & Auto-Fix v2:** List nodes, edges, and `contains` zones without coordinates; compound cluster-aware Sugiyama packing eliminates zone overlap while `radial` (concentric BFS rings) and `grid` (uniform rows/cols) cover hub-and-spoke and catalog layouts. `route: "astar"` (and automatic A* fallback in `route: "auto"`) routes orthogonal edges on a Hanan visibility grid with `SegmentTracker` corridor separation, `ve_lint.py` emits structured `Diagnostic` objects consumed by `--fix` v2, and `ve_metrics.py` computes pure-stdlib quality telemetry (`quality_score` 0-100).
- **Compact `.ve` Architecture DSL, Native YAML, Project Config & Batch Upgrade Engine:** Write diagrams in JSON, `.yaml`/`.yml`, or concise 1:1 `.ve` DSL (`--emit-dsl`), share repo-wide styling and defaults in `ve.config.json`/`.verc.json` (`--config`), and run `--upgrade-dir <repo>` to classify existing diagrams into Groups A/B/C/D with token/cost estimates, optional autofix, preview Visual QA, and JSON/Markdown/HTML reports.
- **83 Element Types, Smart `code` Line Anchors & 13+1 Smart Importers (9 Mermaid Types):** Includes `c4`, `k8s`, `cloudzone`, `uml`, `state`, `swimlane`, `legend`, `brace`, `sticky`, `bubble`, `gantt`, `mindmap`, `bar`, `donut`, `matrix`, `funnel`, `trace`, `sankey`, `wireframe`, and smart `code` panels (`lineNumbers`, `startLine`, `highlight`, `diff`, `<id>.line.<N>` anchors) — paired with 13 zero-dependency converters plus `auto` (`--from mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|otel|excalidraw|drawio|dot|dbml|auto`, with Mermaid covering flowchart, sequence, ER, state, class, gantt, mindmap, pie, and timeline).
- **Interactive SVG Explorer (`--interactive` / `--scan-html`), Repo Scanner, 5 MD Dialects & GitHub Action:** Add safe clickable `link` and `tooltip` metadata to any element, export a single-file offline HTML Architecture Explorer (pan/zoom, instant node search, Light/Dark + 5 WCAG palettes, hover tooltip cards, multi-view `--scan --scan-html` tabs, strict CSP), sync Markdown across `github`, `obsidian`, `slidev`, `marp`, and `docusaurus` (`--md-dialect`), and run PR diff / docs drift gates via [`action.yml`](docs/github-action.md).
- **Native PPTX (`--steps-pptx`), Pure-Python APNG/GIF89a (`--steps-apng`/`--steps-gif`), OG Cards & Live Studio v3:** Package progressive `--steps` into zero-dependency ECMA-376 `.pptx` decks, W3C RGBA `.apng`, CompuServe `.gif`, interactive HTML decks, or CSS-animated SVGs (`--animate flow|pulse|steps`), render `1200x630` social share cards with `--target og`, or edit visually in Live Studio v3 (`--studio`).
- **Pixel-Level Visual QA (`--audit-visual`), Batch Regression Diff (`--visual-diff-dir`), Zero-Node Wheels & Warm Multimodal MCP v3:** Pure-Python PNG QA checks edge clipping, whitespace, margin balance, and real WCAG 2.1 contrast standalone or post-render, gates regressions with `--visual-diff` / `--visual-diff-dir`, ships Zero-Node prebuilt wheels (`.github/workflows/release.yml`), and exposes **10 MCP tools** via `ve-mcp` (incl. 14-format `import_source`, daemon-backed `render_diagram` with `include_images`, `get_template`, `polish_and_render`, Resources & Prompts; configs in [`configs/mcp/`](configs/mcp/README.md)).

## Thirteen strategies, one sample each

Each kind of content has its own way to be told: a process goes step by step, an incident goes along time, a concept needs a familiar picture.
Step 1 of the skill picks the strategy from the content; details in `references/strategies.md`.
The thirteen figures below each have their own brief (made up, except the real Java4Shell incident) and their own reader.
Each went through at least three review rounds: each round a new reviewer, given only the image and the reader's level, retold what the figure says and listed the words it could not follow.
A figure stopped when the reviewer retold the main point correctly.
A Java developer on the team then still said the Java4Shell figures "do not make sense, they lack information about JDK, Base64 and padding", although every term on them had a gloss.
So the reviewer now also changes role and lists what the figure takes for granted; the vulnerability sample is a set of two figures, the first showing the normal case and pointing to the second.
Click a figure to read its brief (in Vietnamese).
To see whether this generalizes, four new agents drew 13 other briefs, once each, with no feedback: 8 of 13 passed a strict reviewer on the first look, and the rest need the fresh-eyes step of step 6 (details in `references/lessons-from-runs.md`).

<table>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/process-flow/de-bai.md"><img src="docs/images/chien-luoc/process-flow/process-flow-en-light.png" alt="process flow: a return across 4 roles, refund without waiting for the shelf" width="380"></a><br><b>process flow</b> (reader: a new online shop assistant)<br>a return across 4 roles, refund without waiting for the shelf · <a href="docs/images/chien-luoc/process-flow/de-bai.md">brief</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/interaction/de-bai.md"><img src="docs/images/chien-luoc/interaction/interaction-en-light.png" alt="interaction: the token is swapped backend to Google, with PKCE" width="380"></a><br><b>interaction</b> (reader: a web dev new to Google sign-in)<br>the token is swapped backend to Google, with PKCE · <a href="docs/images/chien-luoc/interaction/de-bai.md">brief</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/architecture/de-bai.md"><img src="docs/images/chien-luoc/architecture/architecture-en-light.png" alt="architecture: 9 reads in 10 stop at the fast copy" width="380"></a><br><b>architecture</b> (reader: a first-year economics student)<br>9 reads in 10 stop at the fast copy · <a href="docs/images/chien-luoc/architecture/de-bai.md">brief</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/data-model/de-bai.md"><img src="docs/images/chien-luoc/data-model/data-model-en-light.png" alt="data model: which primary key lets a playlist repeat a song" width="380"></a><br><b>data model</b> (reader: a PostgreSQL DBA)<br>which primary key lets a playlist repeat a song · <a href="docs/images/chien-luoc/data-model/de-bai.md">brief</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/incident/de-bai.md"><img src="docs/images/chien-luoc/incident/incident-en-light.png" alt="incident: one config line fills the Postgres disk in 8 hours" width="380"></a><br><b>incident</b> (reader: a backend dev who is not on call)<br>one config line fills the Postgres disk in 8 hours · <a href="docs/images/chien-luoc/incident/de-bai.md">brief</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/mechanism/de-bai.md"><img src="docs/images/chien-luoc/mechanism/mechanism-en-light.png" alt="mechanism: TCP Reno: 3 dup ACKs and a timeout leave different marks" width="380"></a><br><b>mechanism</b> (reader: a TCP specialist)<br>TCP Reno: 3 dup ACKs and a timeout leave different marks · <a href="docs/images/chien-luoc/mechanism/de-bai.md">brief</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/vulnerability/de-bai.md"><img src="docs/images/chien-luoc/vulnerability/vulnerability-en-light.png" alt="vulnerability: Java4Shell: a 62-byte write past the array" width="380"></a><br><b>vulnerability</b> (reader: a Java dev with little security background)<br>Java4Shell: a 62-byte write past the array · <a href="docs/images/chien-luoc/vulnerability/de-bai.md">brief</a> · <a href="docs/images/chien-luoc/vulnerability/vulnerability-2-vi-sao-en-light.png">figure 2: why</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/decision/de-bai.md"><img src="docs/images/chien-luoc/decision/decision-en-light.png" alt="decision: a bonus goes through three questions in order" width="380"></a><br><b>decision</b> (reader: an accountant who has never invested)<br>a bonus goes through three questions in order · <a href="docs/images/chien-luoc/decision/de-bai.md">brief</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/concept/de-bai.md"><img src="docs/images/chien-luoc/concept/concept-en-light.png" alt="concept: compound interest: the interest on interest grows" width="380"></a><br><b>concept</b> (reader: a first-job saver)<br>compound interest: the interest on interest grows · <a href="docs/images/chien-luoc/concept/de-bai.md">brief</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/knowledge-summary/de-bai.md"><img src="docs/images/chien-luoc/knowledge-summary/knowledge-summary-en-light.png" alt="knowledge summary: Newton's three laws answer one question: what a force does" width="380"></a><br><b>knowledge summary</b> (reader: a 10th grader revising)<br>Newton's three laws answer one question: what a force does · <a href="docs/images/chien-luoc/knowledge-summary/de-bai.md">brief</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/note/de-bai.md"><img src="docs/images/chien-luoc/note/note-en-light.png" alt="note: the latest night is the night the phone came in" width="380"></a><br><b>note</b> (reader: the writer, a week later)<br>the latest night is the night the phone came in · <a href="docs/images/chien-luoc/note/de-bai.md">brief</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/life-problem/de-bai.md"><img src="docs/images/chien-luoc/life-problem/life-problem-en-light.png" alt="life problem: short of money, charged interest, shorter still, and the break" width="380"></a><br><b>life problem</b> (reader: the couple themselves)<br>short of money, charged interest, shorter still, and the break · <a href="docs/images/chien-luoc/life-problem/de-bai.md">brief</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/idea/de-bai.md"><img src="docs/images/chien-luoc/idea/idea-en-light.png" alt="idea: a shared cabinet only pays for costly, rarely used tools" width="380"></a><br><b>idea</b> (reader: the building management board)<br>a shared cabinet only pays for costly, rarely used tools · <a href="docs/images/chien-luoc/idea/de-bai.md">brief</a></td></tr>
</table>

## Color is meaning

Default `ink` strokes, no fill.
At most three accent colors per figure: `err` for what breaks, `node` for the correct result, `l4` for the thing under discussion, `warn` for the affected region, `hot` for the path of one request.
Colors accept token names only - the tool refuses hex codes - so a figure can never drift off the palette and flips correctly in dark mode.

## What the tool checks by itself

Hard errors (`✗`): a box expanded by Excalidraw because its text did not fit, text overflowing its frame, text under 8px on screen, colors that are not tokens, spec errors (naming the element: index, `t`, `id`, start of its text).
Soft reminders (`•`): an arrow crossing a box, a label as long as its arrow, an arrowhead landing on another arrow's start point, more than three accents, a figure that is only boxes and arrows, a technical component drawn as a generic plain box (or untyped `db` / untyped technical `sequence` actors), a figure taller than one screen or wider than the column.
Many reminders carry the fix: a crossing arrow gets a `route`/`bend` already tested to clear it, overlapping text gets a new `y`, a too-tall figure gets the place where it splits.
The reading path is checked too: a side panel not joined to what it explains, badge numbers that skip, a multi-part figure with no numbers (for ordered strategies), unlabelled arrows (for knowledge summaries, life problems, ideas), and text that looks like an attack payload (a hard error under `vulnerability`).
Text in a figure such as `lỗi #1480` is never mistaken for a color code.
Whether the figure tells the right story is something only a human eye can check - that is step 6, and `evals/` measures it across runs.

## Four models, one brief

Four models (Sonnet 5.5, Opus 5.5, Fable 5.2, GLM 5.3) drew the same eight cases with this skill - a sequence with a branch, a business swimlane, nested states, ER crow's foot, a two-flow system design, a byte-cell strip, threshold and time, a timeline.
See all 32 figures on the [comparison page](https://drawing-excalidraw-figures.vercel.app/#so-sanh), with render rounds and figure sizes.

## Repo layout

```
SKILL.md            lean agent skill brief (progressive disclosure)
action.yml          reusable composite GitHub Action (PR Architecture Diff Bot & Docs Drift Gate)
pyproject.toml      PEP 621 package exposing `ve` and `ve-mcp` console scripts (supports Zero-Node wheels)
.github/workflows/  CI (`tests.yml`) and Zero-Node Wheel + OIDC PyPI release workflow (`release.yml`)
ve_cli/             packaged CLI & MCP entry points (`ve_cli.cli`, `ve_cli.mcp`, zero-node bundle loader)
configs/mcp/        ready-made MCP client configs (Claude Desktop, Cursor, Antigravity, VS Code)
scripts/ve.py       CLI entrypoint & backward-compatible facade over modular packages:
                    ve_core.py (RenderContext, build_spec, veId tagging, core macros), ve_components.py (20 families, 258 presets, 194 logos),
                    ve_connectors.py + ve_routing.py (Orthogonal A* router, SegmentTracker, elbows, jumps, Excalidraw bindings), ve_layout.py (relative layout, zones, header-strip tags),
                    ve_lint.py (static & reading-path checks + structured Diagnostic), ve_metrics.py (canonical text metrics & diagram telemetry),
                    ve_render.py (render_spec, unified CLI incl. --config/--emit-dsl/--upgrade-dir/--interactive/--scan-html/--steps-apng/--steps-gif/--md-dialect, dual-page Playwright renderer),
                    ve_schema.py (JSON Schema validator for 83 element types, radial/grid/astar/og/link/tooltip & 5 WCAG palettes), ve_autolayout.py (compound cluster-aware DAG, dag-auto, radial & grid layouts),
                    ve_config.py (`ve.config.json`/`.verc.json`), ve_dsl.py (compact `.ve` DSL & YAML loader), ve_upgrade.py (`--upgrade-dir` batch assessment & reports),
                    ve_extended.py (extended primitives: c4/k8s/cloudzone/uml/state/gantt/mindmap/bar/donut/brace/sticky/bubble/matrix/funnel/trace/sankey/wireframe),
                    ve_importers.py + ve_importers_infra.py + ve_importers_diagrams.py (13+1 importers: 9 Mermaid types, Compose/SQL/K8s/GHA/Prisma/OpenAPI/Terraform/OTel/Excalidraw/Draw.io/DOT/DBML),
                    ve_autofix.py (Auto-Fix v2 structured Diagnostic repair), ve_daemon.py (warm Playwright daemon),
                    ve_sync_md.py (Markdown auto-sync across 5 dialects), ve_diff.py (architecture & git diff diagrams),
                    ve_sync_layout.py (bi-directional Excalidraw layout sync), ve_story.py (progressive steps, HTML/PPTX/APNG/GIF & animated SVGs),
                    ve_explorer.py (clickable SVG & offline HTML Architecture Explorer), ve_anim_export.py (pure-stdlib W3C APNG & GIF89a encoders),
                    ve_pptx.py (pure-stdlib OOXML PowerPoint `.pptx` exporter), ve_scanner.py (Repo-to-Architecture Living Pack & Explorer scanner),
                    ve_pr_bot.py (PR Architecture Diff Bot & Docs Drift Gate CLI), ve_visual_qa.py (pixel Visual QA, single & batch dir diff),
                    ve_studio.py (Live Preview Studio v3: drag/resize, inspector, Auto-Fix, import modal),
                    build_wheel_bundle.py (Zero-Node wheel bundler & verifier), mcp_server.py (Warm Multimodal MCP v3: 10 tools incl. 14-format import_source, Resources, Prompts)
engine/             real render engine (Excalidraw + Playwright Chromium + theme tokens + Iconify helper + wheel bundle resolver)
.cache/             local Excalidraw bundles (`ve.bundle.js` slim + `exca.bundle.js`) built via `npm install && npm run bundle`
assets/             spec.schema.json + tech-logos.json (194 brand SVG logos) + icons.json (188 vector icons) + Nunito, Patrick Hand, IBM Plex Mono fonts
references/         figure-type rules, component catalog (17 domains / 20 families), spec syntax & CLI, visual language, review checklist
examples/           45 template spec JSONs (all validated & golden-tested, incl. 7 Auto-DAG templates)
evals/              evaluation briefs (including visual PNG graders)
tests/              unit & integration tests (engine, theme, compiler, schema, refactor, P4, P5, P6, P7, P8) + Chromium golden/E2E suite
docs/               landing page, Interactive Gallery Playground (`#playground`), four-model comparison, `github-action.md`, and `design-notes.md`
```

## Tests

Setup: `npm install && npm run bundle` and `pip install -r requirements.txt pytest` (the golden render additionally needs `playwright install chromium`).
`python3 -m pytest` runs **1,568 tests** (1,554 fast unit/integration tests + 14 slow Chromium E2E suites): units for the color system (`engine/theme.py`), engine bundles/masks/icons (`engine/excalidraw.py`, `engine/icons.py`), spec compiler & token gate (`scripts/ve_core.py`), semantic shapes/presets/logos/typed sequence actors/lints (`scripts/ve_components.py`, `scripts/build_logos.py`), connectors/routing/auto-spread/edge-pills/Excalidraw bindings (`scripts/ve_connectors.py`), smart layout/zones/tags/sequence activations/swimlane presets (`scripts/ve_layout.py`), P1 hardening regressions, P2 JSON Schema/palettes/CLI DX (`scripts/ve_schema.py`), P3 `RenderContext`/`build_spec`/`render_spec` isolation & docs/gallery parity, P4 Auto-DAG layout, extended primitives, importers, Studio & MCP, P5 Auto-Fix, Warm Daemon, Markdown Auto-Sync, `pipx`/`ve`/`ve-mcp` packaging, 5 infra importers (`k8s`/`gha`/`prisma`/`openapi`/`terraform`), Architecture & Git Diff, Bi-Directional Layout Sync, Progressive Storytelling & SVG Animation, Interactive Gallery Playground (`tests/test_p5_*.py`), P6 `dag-auto` & label-aware gaps, header-strip tag polish & Auto-Fix v2, Repo-to-Architecture Scanner, GitHub Action PR Bot (`action.yml` / `ve_pr_bot.py`), native `.pptx` PowerPoint export, Live Studio v3, pixel Visual QA & regression diff, Zero-Node wheel distribution & CI release workflow, and unified CLI/MCP integration (`tests/test_p6_*.py`), P7 security & core layout hardening, Warm Multimodal MCP v3 (`10` tools, daemon-backed `render_diagram`, `include_images` base64 PNGs, Resources & Prompts), smart `code` line anchors, 5 new primitives (`matrix`/`funnel`/`trace`/`sankey`/`wireframe`), 10 golden templates (`35`..`44`), pure-stdlib `ve_metrics.py`, structured `Diagnostic` in `ve_lint.py`/`ve_autofix.py`, batch `--visual-diff-dir`, and CI Visual QA Gate (`tests/test_p7_*.py`), plus P8 Wave 2 project config (`ve_config.py`), compact `.ve` DSL & YAML loader (`ve_dsl.py`), `--upgrade-dir` assessment engine (`ve_upgrade.py`), 9-type Mermaid + 5 diagram/trace importers (`otel`/`excalidraw`/`drawio`/`dot`/`dbml`), Orthogonal A* router & compound cluster-aware DAG / `radial` / `grid` layouts (`ve_routing.py`, `ve_autolayout.py`), interactive SVG `link`/`tooltip` & offline HTML Explorer (`ve_explorer.py`), pure-Python APNG/GIF89a (`ve_anim_export.py`), `--target og`, 5 Markdown sync dialects, and full CLI/MCP integration (`tests/test_p8_*.py`), alongside Chromium golden & E2E suites rendering all **45 examples** (verifying `T.audit(svg) == []`, `.excalidraw` v2 schema, `customData.veId`, reciprocal `groupIds`/`boundElements`/`containerId` bindings, deterministic seeds, embedded SVG logos, and PNG dimensions) plus `--scale 2`, `--standalone-svg`, `--transparent` RGBA alpha, `--palette ocean`, `--svg-only`, `--json`, and `--from` importers.
Skip the Chromium render (~10 seconds): `python3 -m pytest -m "not slow"`.
GitHub Actions runs fast `unit-tests`, cached `golden-render`, and the `@1x`/`@2x` CI Visual QA Gate in `.github/workflows/tests.yml`.

## Sources and license

- The [Excalidraw](https://excalidraw.com) library and `@excalidraw/mermaid-to-excalidraw`: MIT.
- Icons in `assets/`: see `assets/ICONS-LICENSE.txt`.
- Sources for the geometry and style rules: `references/sources.md`.
- Every rule in this skill is recorded next to a real measurement taken on the corpus, never a guess.
