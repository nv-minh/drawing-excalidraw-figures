# drawing-excalidraw-figures

**English** · [Tiếng Việt](README.vi.md)

Hand over a few lines of notes or a technical passage and get a hand-drawn Excalidraw figure back: drop it on excalidraw.com to keep editing, with the right colors in light and dark mode.

<table>
<tr>
<td width="50%" valign="top"><a href="docs/images/reference/hatch-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/hatch-dark.png"><img src="docs/images/reference/hatch-light.png" alt="Ride hailing backend: hatched zones, cross-hatched tiles with icons in their own hue" width="430"></picture></a><br><b><code>hatch</code></b> - hatched zones, icons in the hue of their tile - <a href="examples/56-ride-hailing-hatched.json">spec</a></td>
<td width="50%" valign="top"><a href="docs/images/reference/colorful-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/colorful-dark.png"><img src="docs/images/reference/colorful-light.png" alt="AI platform on Amazon EKS: pastel blocks colored by role, with a legend" width="430"></picture></a><br><b><code>colorful</code></b> - pastel blocks, one hue per role - <a href="examples/57-eks-ai-platform-colorful.json">spec</a></td>
</tr>
</table>

More: [install](#install), [the spec in 30 seconds](#the-spec-in-30-seconds), [visual reference](#visual-reference), [change the style and palette on the live page](https://drawing-excalidraw-figures.vercel.app/#playground), [four AI models on the same eight briefs](https://drawing-excalidraw-figures.vercel.app/#so-sanh).

## From a note to a figure

An agent drew this figure with the skill from four sentences, while nobody was there to answer questions (note and labels translated from Vietnamese):

> app calls the payment API, the API calls an external payment gateway. the gateway often times out, so there are a few retries. once that is done it sends an event to a queue, and both invoicing and accounting listen. at the end of the day a job reconciles with the gateway, and a mismatch alerts the on-call person.

<p align="center"><a href="docs/images/reference/note-en-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/note-en-dark.png"><img src="docs/images/reference/note-en-light.png" alt="The payment flow drawn from the note: take the payment, after the payment, end-of-day reconciliation" width="900"></picture></a></p>

It took two renders. "A few retries" stayed as it is, because the note gives no number. The message that came with the figure said what the agent had assumed, and listed what the note leaves open, such as whether a retry can charge the customer twice.

## Pick a look by eye

<p align="center"><img src="docs/images/looks.png" alt="The same system in the hatch, colorful, sketch and polished styles" width="900"></p>

`python3 scripts/ve.py fig.json --looks` puts the same figure in four styles on one picture; the agent sends it when you have not named a style, and asks at most three questions, each with suggestions, before it draws from a vague request.

## 58 figure types with ready templates

<p align="center"><a href="docs/images/reference/templates-hatch-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/templates-hatch-dark.png"><img src="docs/images/reference/templates-hatch-light.png" alt="Twelve ready templates in the hatch style, with their file names" width="900"></picture></a></p>
<p align="center"><a href="docs/images/reference/templates-colorful-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/templates-colorful-dark.png"><img src="docs/images/reference/templates-colorful-light.png" alt="The same twelve templates in the colorful style" width="900"></picture></a></p>

Each of the 58 templates in `examples/` takes either style, for example `python3 scripts/ve.py examples/45-aws-serverless-ecommerce.json --style hatch`. A template that sets its own palette, surface or colors keeps them.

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

`examples/` holds **58 templates** across **102 element types**: request flow, anatomy, byte cells, timeline, threshold, before/after, two views, physical metaphor, failure branch, decision tree, sequence (including `alt`/`opt`/`loop` and `33-sequence-activations`), state machine, ER table, hash ring, code evidence, layer lanes, progressive series, layer stack, curve, icon, swimlane, composite state, ER crow's foot, system two flows, causal loop, 2x2 matrix, funnel, concept map, explained step-by-step flow, `31-cloud-vpc-zones` (VPC/subnet/DMZ auto-fit zones, boundaries, callout zoom), `32-event-mesh-pipeline` (`fanout`/`fanin`/`pair`/`double`/line jumps), `34-clean-slide-blueprint` (`clean` slide layout, relative placement, preset swimlane), `35`–`44` (auto-layout for cloud, RAG, C4, saga and GitOps, `code` line anchors, `trace`, `sankey`, `matrix`, `wireframe`), `45`–`50` (AWS, GCP, Azure, multi-cloud, isometric stack, shape sampler), `51`–`55` (metric cards, agentic RAG, packet and B+Tree, isometric VPC, bento and tech radar), and `56`–`57` (hatched zones with colored icons, pastel blocks by role).

Each template is a runnable JSON spec with Vietnamese labels and a `"strategy"` field; `--extract-labels en` and `--lang en` render it in English without editing it.

## Not only for engineering

A business pitch, a concept that needs teaching, a tangled 2 a.m. note, an internal process: every idea has its own shape.

<table>
<tr><td width="50%" valign="top"><a href="evals/ghi-chu-ca-nhan/prompt.md"><img src="docs/images/y-tuong/ghi-chu-light.png" alt="A quitting-decision note drawn as a timeline" width="380"></a><br><b>personal note</b> (reader: the writer, re-reading a week later)<br>quitting to join a startup: the real fear is five static years, not eight months of savings · <a href="evals/ghi-chu-ca-nhan/prompt.md">brief</a></td><td width="50%" valign="top"><a href="evals/giang-day-khai-niem/prompt.md"><img src="docs/images/y-tuong/giang-day-light.png" alt="Industrial moths drawn as four countable moth rows" width="380"></a><br><b>teaching a concept</b> (reader: a student meeting evolution for the first time)<br>industrial moths: no moth changes colour, the population's ratio does · <a href="evals/giang-day-khai-niem/prompt.md">brief</a></td></tr>
<tr><td width="50%" valign="top"><a href="evals/quy-trinh-to-chuc/prompt.md"><img src="docs/images/y-tuong/quy-trinh-light.png" alt="Expense approval as a three-role swimlane" width="380"></a><br><b>organizational process</b> (reader: an employee filing a first expense claim)<br>expense approval: team lead, accountant, a 2 million threshold and a red invoice · <a href="evals/quy-trinh-to-chuc/prompt.md">brief</a></td><td width="50%" valign="top"><a href="evals/y-tuong-kinh-doanh/prompt.md"><img src="docs/images/y-tuong/kinh-doanh-light.png" alt="Cut the price or hold it: which branch has a loop" width="380"></a><br><b>business idea</b> (reader: the coffee-shop owner, before the pricing meeting)<br>a rival cuts 10k a cup: hold the price because the regulars loop runs on its own · <a href="evals/y-tuong-kinh-doanh/prompt.md">brief</a></td></tr>
</table>

For a rough idea, the skill first writes one sentence - "this idea really says that..." - lists the concepts, relations and tensions in the writer's own words, then picks the figure type from the idea's structure: causal loop, 2x2 matrix, funnel, concept map, timeline, swimlane.
When there is someone to ask, the skill shows the first draft and asks "is this what you meant?" before polishing.

The four cases above live in `evals/`, with results and lessons in `references/lessons-from-runs.md`.
The `nguoi-moi-mat-khau-salt` case measures whether a newcomer understands the figure: the judge looks at the PNG as a parent who never programmed and answers three questions from the image alone.
Run it as a controlled comparison (with and without the skill, reported as `Δ`) as described in `evals/README.md`.

## What you get

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/11-sequence-en-dark.png"><img src="docs/images/examples/11-sequence-en-light.png" alt="Sequence figure drawn by the skill" width="620"></picture></p>

Turn a technical passage, or a rough idea that exists only as words, into a hand-drawn Excalidraw figure - not a row of boxes joined by arrows, but a figure where time becomes length, data becomes cells with real values, and a limit becomes a line.
A skill for Claude Code, Codex CLI, or any agent that can read SKILL.md: you hand over the text, the agent writes a short JSON spec, runs one command, and gets four files.

```
fig.excalidraw   the source scene - drop it on excalidraw.com to keep editing
fig.svg          static SVG, colors as var(--token), correct in light and dark mode
fig-light.png    preview in the 666px reading column, light theme
fig-dark.png     preview, dark theme
```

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

A few utilities come with it (grouped by workflow; see the [Complete Feature Guide](#complete-feature-guide) below for full tables and recipes):

```bash
# Discover presets & offline assets
python3 scripts/ve.py --explain arrow frame layout           # only the parts of the reference about these types, keys or sections
python3 scripts/ve.py --presets redis                        # search the 414 technical presets (no word: list them all)
python3 scripts/ve.py --icons mail                           # search the 294 offline brand SVG logos + 188 vector icons

# Authoring (.json / .yaml / .ve), validation & Auto-Fix v2
python3 scripts/ve.py arch.ve --config ve.config.json --out /tmp/fig --open
python3 scripts/ve.py spec.json --emit-dsl arch.ve           # export compact 1:1 .ve Architecture DSL
python3 scripts/ve.py spec.json --dry-run --strict           # instant pure-Python schema + geometry check (<0.2s)
python3 scripts/ve.py spec.json --fix --dry-run              # preview deterministic Auto-Fix v2 repairs
python3 scripts/ve.py spec.json --fix --fix-in-place         # apply Auto-Fix v2 directly in place

# Warm Chromium daemon, Live Studio v3 & bi-directional layout sync
python3 scripts/ve.py --daemon-start && python3 scripts/ve.py spec.json --daemon
python3 scripts/ve.py spec.json --watch                      # keep Chromium warm & auto-rebuild on save
python3 scripts/ve.py spec.json --studio --port 4321         # Live Preview Studio v3 (drag, connect, inspector, Auto-Fix)
python3 scripts/ve.py spec.json --sync-layout spec.excalidraw --in-place

# Importers (13 formats + auto), Repo Scanner, Diff & Batch Upgrade
python3 scripts/ve.py deploy.yaml --from auto --out /tmp/fig # mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|otel|excalidraw|drawio|dot|dbml|auto
python3 scripts/ve.py schema.prisma --from prisma --emit-spec -
python3 scripts/ve.py --scan . -o docs/arch --scan-render --scan-html
python3 scripts/ve.py --diff v1.json v2.json --out /tmp/diff
python3 scripts/ve.py --diff-git main..HEAD:docker-compose.yml --diff-hide-unchanged --out /tmp/diff
python3 scripts/ve.py --upgrade-dir . -o /tmp/upgrade --json # classify repo specs (Groups A/B/C/D) + JSON/MD/HTML reports

# Styles, targets, Interactive Explorer, storytelling, animations & Markdown sync
python3 scripts/ve.py spec.json --style clean --target og --palette ocean --scale 2 --transparent
python3 scripts/ve.py spec.json --style blueprint --frameless --standalone-svg --interactive --svg-only --json
python3 scripts/ve.py spec.json --steps --steps-dim --steps-pptx --steps-apng --steps-gif --anim-delay 1000 --animate flow --out /tmp/deck
python3 scripts/ve.py --sync-md README.md docs/*.md --md-dialect github --assets-dir docs/img --check

# Pixel Visual QA, multi-figure pages, localization & MCP server
python3 scripts/ve.py spec.json --audit-visual --strict
python3 scripts/ve.py --visual-diff base.png curr.png -o diff.png
python3 scripts/ve.py --visual-diff-dir base/ cand/ --out-diff-dir diff/ --json
python3 scripts/ve.py a.json b.json --page post.html \
    --title "Base64 for newcomers" --caption "Two figures, read in order"   # several figures on one page; .pdf works too
python3 scripts/ve.py spec.json --extract-labels en          # pull every label into spec.en.labels.json to translate
python3 scripts/ve.py spec.json --lang en                    # render the English version, spec untouched
python3 scripts/ve.py spec.json --source post.md             # list numbers in the figure that the source lacks
ve-mcp                                                       # Warm Multimodal MCP v3 server (10 tools, 5 resources, 3 prompts)
```

Add `"$schema": "../assets/spec.schema.json"` to any spec for editor autocomplete and typo hints across all 414 presets, 294 brand logos, 188 icons, 21 shape families, zones, styles, and palettes. Programmatic Python callers can use `ve.RenderContext`, `ve.build_spec(spec, ctx=...)`, and `ve.render_spec(spec, out_dir, ctx=...)` without touching module globals.

A spec's `"caption"` (the step 1 sentence) is printed under its figure on the `--page` page and is translated with the labels.

## Visual reference

The current code draws these pictures (`python3 scripts/build_reference_sheets.py`), so they show what you will get. Click one to open it at full size.

### Styles

Set `"style"` in the spec or `--style <name>`. `hatch` and `colorful` bring their own palette, `excalidraw`; the others start from `default`. `--palette` changes it for any style.

<p align="center"><a href="docs/images/reference/styles.png"><img src="docs/images/reference/styles.png" alt="One small system drawn in all eight styles: hatch, colorful, sketch, polished, clean, blueprint, modern-saas, whiteboard" width="900"></a></p>

### Shapes

The word on each shape is its `"t"`. `"fillStyle"` is `hachure`, `cross-hatch` or `solid`, on any filled shape and in any style.

<p align="center"><a href="docs/images/reference/shapes-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/shapes-dark.png"><img src="docs/images/reference/shapes-light.png" alt="Forty block types in the hatch style, and the three fill styles" width="900"></picture></a></p>

### Arrows

An arrow needs `"from"` and `"to"`. The words under each picture are what you add to get it. `python3 scripts/ve.py --explain arrow` prints the other keys.

<p align="center"><a href="docs/images/reference/arrows-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/arrows-dark.png"><img src="docs/images/reference/arrows-light.png" alt="Lines and labels, nine edge kinds, twelve routes, fifteen arrowheads, and the elements fanout, fanin, trunk and pair" width="900"></picture></a></p>

### Colors by role

In `hatch` and `colorful` the role of a shape picks its hue: a preset knows its role, any other shape takes `"category"`. The small word is the name to write in `"color"`, which wins over the role. `colorful` also draws the legend.

<p align="center"><a href="docs/images/reference/roles-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/roles-dark.png"><img src="docs/images/reference/roles-light.png" alt="Twelve roles with their hue, as hatched tiles and as pastel blocks" width="900"></picture></a></p>

### Icons

An icon is a line drawing in the hue of its tile. `"iconStyle": "brand"`, on one node or on the whole spec, shows the real logo; a logo that would vanish on the dark theme stays a drawing.

<p align="center"><a href="docs/images/reference/icons-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/icons-dark.png"><img src="docs/images/reference/icons-light.png" alt="Twelve products with iconStyle vector and with iconStyle brand" width="900"></picture></a></p>

### Presets

`{"t": "node", "preset": "<name>"}` draws the tile; cloud names take the prefix in the heading, as in `aws-lambda`. `python3 scripts/ve.py --presets` lists them as text.

<details>
<summary><b>All 414 presets by domain</b></summary>
<br>

<p align="center"><a href="docs/images/reference/presets-1-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/presets-1-dark.png"><img src="docs/images/reference/presets-1-light.png" alt="Presets for clients, edge and networking, compute, databases and storage, caching" width="900"></picture></a></p>
<p align="center"><a href="docs/images/reference/presets-2-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/presets-2-dark.png"><img src="docs/images/reference/presets-2-light.png" alt="Presets for messaging, security, observability, AI, hardware, network topology, integration patterns" width="900"></picture></a></p>
<p align="center"><a href="docs/images/reference/presets-3-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/presets-3-dark.png"><img src="docs/images/reference/presets-3-light.png" alt="Presets for DevOps, data platforms, ledgers, orchestration, channels, agentic AI, edge hardware" width="900"></picture></a></p>
<p align="center"><a href="docs/images/reference/presets-4-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/presets-4-dark.png"><img src="docs/images/reference/presets-4-light.png" alt="Presets for AWS, Google Cloud and Azure services" width="900"></picture></a></p>

</details>

### Two versions, and step by step

`python3 scripts/ve.py --diff old.json new.json` colors what was added, removed or modified, and leaves the rest grey.

<p align="center"><a href="docs/images/reference/diff-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/diff-dark.png"><img src="docs/images/reference/diff-light.png" alt="A small system against its next version: one part added, one removed, one modified, the rest grey" width="900"></picture></a></p>

`"step"` on the elements and `--steps --steps-dim` make one slide per step. What is still to come is grey, and a shape keeps its color from slide to slide.

<p align="center"><a href="docs/images/reference/steps-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/steps-dark.png"><img src="docs/images/reference/steps-light.png" alt="The same small system told in three slides" width="900"></picture></a></p>

### Live Studio

`python3 scripts/ve.py fig.json --studio` opens the figure in the browser. Select a shape to change its text, color, fill and size. Drag a dot on its edge onto another shape to connect the two, then type the label. The toolbar has undo and redo, all 13 import formats, and downloads as `.png`, `.svg`, `.excalidraw` or `.json`.

<p align="center"><a href="docs/images/reference/studio-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/studio-dark.png"><img src="docs/images/reference/studio-light.png" alt="Live Studio with one tile selected: label, 17 colors, fill style, size, and the spec beside the figure" width="900"></picture></a></p>

## 21 semantic technical shape families & 294 offline brand logos

In technical and system-design figures, databases, caches, object buckets, queues, streams, load balancers, routers, CI/CD pipelines, lakehouses, and Kubernetes pods should never collapse into identical rectangles.
Every component maps to one of **21 unmistakable hand-drawn shape families** (~65 visual silhouettes across **22 domains**) paired with **294 offline brand SVG logos** (`assets/tech-logos.json`) rendered on dark-mode-safe pills — plus typed `sequence` actors (`preset`/`kind`/`icon`) and `"iconStyle": "brand" | "vector" | "none"`.

<table>
<tr>
<td width="50%" valign="top"><a href="references/component-catalog.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/components/core-12-dark.png"><img src="docs/images/components/core-12-light.png" alt="12 core technical shape families: clients, edge/LB, services, 3-disc SQL DB, RAM cache, S3 bucket, EIP queue, partitioned stream, observability, AI" width="380"></picture></a><br><b>12 core families (domains 1–9)</b><br><code>window</code> · <code>gateway</code> · <code>service</code> · <code>stack</code> · <code>db</code> (3-disc SQL, search, graph, vector, disk) · <code>cache</code> · <code>bucket</code> · <code>queue</code> · <code>pipe</code> · <code>cloud</code> · <code>monitor</code> · <code>ai</code></td>
<td width="50%" valign="top"><a href="references/component-catalog.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/components/extended-8-dark.png"><img src="docs/images/components/extended-8-light.png" alt="8 extended technical shape families: hardware/GPU rack, Cisco router/switch/firewall/VPN, EIP patterns, DevOps Git/CI-CD/registry/flag, data warehouse/lakehouse/BI, blockchain/WAL/Merkle, K8s pod/fleet, event bus/WebSocket/ring buffer" width="380"></picture></a><br><b>8 extended families (domains 10–17)</b><br><code>rack</code> (server, GPU, VM, bastion) · <code>net</code> (router, switch, firewall, VPN, NAT) · <code>eip</code> (splitter, filter, wiretap, webhook) · <code>repo</code> (Git, CI/CD, registry, flag) · <code>lake</code> (warehouse, lakehouse, BI) · <code>ledger</code> (blockchain, WAL, Merkle) · <code>cluster</code> (pod, control plane, ASG) · <code>bus</code> (event bus, WebSocket, ring buffer)</td>
</tr>
</table>

Use `{"t": "node", "preset": "..."}` to emit the right shape, subtype mark, and brand logo in one line (`python3 scripts/ve.py --presets` lists all **414 presets**; full guide in [references/component-catalog.md](references/component-catalog.md)):

```json
{"t":"node","preset":"nginx","id":"lb","x":0,"y":20}
{"t":"node","preset":"nestjs","id":"api","x":160,"y":24,"replicas":3,"color":"l4"}
{"t":"node","preset":"redis","id":"rd","x":360,"y":0,"sub":"TTL 60s"}
{"t":"node","preset":"postgres","id":"pg","x":360,"y":100,"text":"orders"}
```

## The rules that carry weight

**Draw the SHAPE of an idea, not the list of its parts.**
A row of rectangles joined by arrows only says "A calls B" - something one sentence already said.
A good figure makes time into length, data into cells with real values, a limit into a line, an incident into a red stroke.

The skill was distilled from about 600 real Excalidraw figures from Hello Interview plus the owner's own corpus:
nothing guessed, every rule has its source recorded in `references/sources.md`.

## The six-step workflow

1. If something unclear would change the figure (reader, scope, look, numbers), ask once before drawing, with suggestions; draw right away when the request is clear; when nobody can answer, choose and state the assumption. Settle what the reader already knows (newcomer, developer, specialist), list the terms the figure must explain, and pick compact or newcomer-explainer mode. Then write exactly one sentence: "Looking at this figure, the reader SEES ... which the passage does not show." If you cannot write that sentence, do not draw.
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

## Complete Feature Guide

Every v5 capability below is implemented in pure Python 3.11+ stdlib on top of the local Excalidraw bundle, verified against live CLI flags and JSON Schema.

### Authoring Formats & Project Configuration

| Format / Config | File Extensions | Key Capabilities |
| --- | --- | --- |
| **JSON + JSON Schema** | `.json` | Canonical declarative spec with editor autocomplete and typo hints via `"$schema": "../assets/spec.schema.json"` across all **102** element types, **414** presets, **294** brand logos, and **188** icons. |
| **Native YAML** | `.yaml`, `.yml` | Pure-Python YAML loader (`ve_yaml.py`, zero PyYAML dependency) accepting the exact same schema as JSON. |
| **Compact `.ve` Architecture DSL** | `.ve` | Concise 1:1 round-trip DSL (`ve_dsl.py`) with directives, nested `zone`/`frame` blocks, semantic presets, and semantic-token-only color checks; reverse-emit any spec with `--emit-dsl [PATH\|-]`. |
| **Project Configuration** | `ve.config.json`, `.verc.json` | Auto-discovered upward to repo root (override via `--config PATH`, bypass via `--no-config`) to share repo-wide `style`, `palette`, `target`, `scale`, `standaloneSvg`, `transparent`, `frameless`, `mdDialect`, `auditVisual`, `strict`, `outDir`, `lang`, and `brand`. |

Compact 8-line `.ve` Architecture DSL example (validates and round-trips 1:1 with `--emit-dsl`):

```text
title "Order API"
layout dag-auto
style clean
zone vpc[aws-vpc] "Production VPC" {
  api[nestjs, replicas=3]: "Order API"
  pg[postgres]: "Orders DB"
}
api -> pg: "SQL" {color: l4}
```

```bash
python3 scripts/ve.py arch.ve --out /tmp/fig                 # render .ve, .yaml, or .json directly
python3 scripts/ve.py spec.json --emit-dsl arch.ve           # convert any JSON/YAML spec to compact .ve DSL
```

Repo-wide defaults in `ve.config.json` (or `.verc.json`):

```json
{
  "style": "clean",
  "palette": "ocean",
  "target": "docs",
  "scale": 2,
  "standaloneSvg": true,
  "mdDialect": "github",
  "auditVisual": true,
  "outDir": "docs/images",
  "brand": { "name": "Acme Engineering", "accent": "l4" }
}
```

### Layout Engines, Smart Routing & 102 Element Types

**Layout modes (`"layout"` in spec):** omit coordinates and let `ve_autolayout.py` place nodes, zones, and edges cleanly; or mix with explicit coordinates (`manual`) and relative placement (`rightOf`, `below`, `leftOf`, `above`, `centerX`, `centerY`, `alignLeft`/`alignRight`/`alignTop`/`alignBottom`).

| Layout Mode | Best For | Key Options & Behavior |
| --- | --- | --- |
| `dag-auto` | Most architecture & pipeline graphs | Simulates both `dag-lr` and `dag-tb` (plus serpentine folding for long chains) against the `--target` column budget to maximize readable text scale; supports `labelAwareGap`. |
| `dag-lr` | Left-to-right data/request pipelines | Layered Sugiyama layout with deterministic cycle breaking, barycenter crossing reduction, and `rankGap`/`nodeGap`/`align`. |
| `dag-tb` | Vertical stacks, org flows, narrow articles | Top-to-bottom layered Sugiyama layout ideal for 666px reading columns. |
| `radial` | Hub-and-spoke, event meshes, star topologies | Concentric BFS rings around an explicit `center` node or highest-degree hub (`radius`, `ringGap`, `startAngle`). |
| `grid` | Service catalogs & component matrices | Uniform-width columns and uniform-height rows (`cols`, `gapX`, `gapY`). |
| Compound zones + relative layout | Multi-VPC, K8s namespaces, C4 boundaries | `frame`, `cloudzone`, `k8s`, `state`, and `c4` with `contains: [...]` use bottom-up cluster-aware Sugiyama packing so auto-fit zone bounds never overlap; refine individual nodes with `rightOf`, `below`, `centerY`, and header-strip `tag` badges on `entity`/`table`. |

**Smart routing & connectors (`ve_connectors.py` + `ve_routing.py`):**

| Routing / Connector Feature | Syntax / Keys | What It Does |
| --- | --- | --- |
| **Orthogonal A* Obstacle Router** | `route: "astar"` | Sparse Hanan visibility-grid A* router with 90-degree bend penalty, crossing avoidance, and `SegmentTracker` parallel corridor separation so edges never cut through boxes or overlap each other. |
| **Auto & Orthogonal Routes** | `route: "auto"`, `hv`, `vh`, `hvh`, `vhv` | Picks clean obstacle-clearing paths with automatic A* fallback on dense graphs. |
| **Rounded Elbows & U-Turns** | `elbow: true`, `corner`, `u-top` / `u-bottom` / `u-left` / `u-right` | Straight legs joined by crisp quarter-circle arcs plus obstacle-clearing U-turn detours. |
| **Multi-Edge Macros** | `fanout`, `fanin`, `pair`, `double: true` | 1-to-N distribution bus (`fanout`), N-to-1 merge bus (`fanin`), parallel request/response arrows (`pair`), and dual-stroke channels (`double`). |
| **Port Spreading, Jumps & Edge Pills** | `autoSpread`, `jumps: true`, `step`, `protocol`, `pill` | Automatically fans out ports on shared box edges, draws bridge humps at crossings, and attaches circular step numbers or protocol chips. |
| **Excalidraw v2 Bindings** | Automatic on `.excalidraw` export | Composite `groupIds`, reciprocal `startBinding`/`endBinding`/`boundElements`, deterministic seeds, and `customData.veId` tags so dragging on excalidraw.com stays intact. |

**All 102 element types at a glance** (every type also accepts universal clickable `link` and hover `tooltip` metadata):

| Category | Count | Element Types (`"t"`) |
| --- | --- | --- |
| **Core Shapes & Primitives** | 23 | `box`, `card`, `ellipse`, `diamond`, `person`, `actor`, `doc`, `lb`, `text`, `icon`, `image`, `start`, `end`, `raw`, and geometric `hexagon`, `octagon`, `parallelogram`, `trapezoid`, `chevron`, `stadium`, `cylinder`, `banner`, `pill` |
| **21 Semantic Technical Families + `node`** | 22 | `node` (**414** presets across 22 domains, **294** brand SVG logos, **188** icons), plus direct families: `window`, `gateway`, `service`, `stack`, `db`, `cache`, `bucket`, `queue`, `pipe`, `cloud`, `monitor`, `ai`, `rack`, `net`, `eip`, `repo`, `lake`, `ledger`, `cluster`, `bus`, and `cloudsvc` (AWS / GCP / Azure shapes) |
| **Connectors & Macros** | 6 | `arrow`, `line`, `pair`, `fanout`, `fanin`, `trunk` |
| **Containers, Zones & Layout** | 12 | `frame`, `cloudzone`, `k8s`, `c4`, `boundary`, `group`, `row`, `col`, `grid`, `anchor`, `isostack`, `isoscene` (2.5D planes) |
| **Smart `code`, Data & Quantitative** | 19 | `code` (`lineNumbers`, `startLine`, `highlight`, `diff`, line anchors `<id>.line.<N>`), `cells`, `table`, `entity`, `axis`, `span`, `plot`, `bar`, `donut`, `ring`, `matrix`, `funnel`, `trace`, `sankey`, `packet`, `datastruct`, `context_window`, `radar`, `comparison` |
| **Structured Diagrams & Extended Modeling** | 12 | `sequence` (typed actors + activations), `swimlane` (horizontal & vertical), `lanes`, `state` (composite), `uml` (3-compartment), `flow`, `steps`, `tree`, `gantt`, `mindmap`, `wireframe` (UI mockups + sub-anchors), `legend` |
| **Annotations & Callouts** | 8 | `note`, `callout` (zoom cones), `badge`, `brace`, `sticky`, `bubble`, `check`, `cross` |

### 13+1 Zero-Dependency Importers & 9-Type Mermaid Suite

Convert existing diagrams, schemas, IaC, or telemetry directly into tokenized, schema-valid specs with `--from <format>` (100% Python stdlib, XXE-safe XML, 4 MiB input caps). Pass `--from auto` to auto-detect across all **13** formats, `--emit-spec <path|->` to export JSON, or `--emit-dsl <path|->` to export `.ve` DSL.

| Group | `--from` Format | Input Sources & Output Mapping |
| --- | --- | --- |
| **Mermaid Suite (9 types)** | `mermaid` | `flowchart`/`graph`, `sequenceDiagram`, `erDiagram`, `stateDiagram-v2`, `classDiagram`, `gantt`, `mindmap`, `pie`, and `timeline` mapped to native `ve` primitives (`dag-auto`, `sequence`, `entity`, `state`, `uml`, `gantt`, `mindmap`, `donut`, `steps`). |
| **Infrastructure & Code (7)** | `compose` | Docker Compose YAML (`services`, `depends_on`, networks, volumes) -> semantic presets (`postgres`, `redis`, `nginx`, ...) + zones. |
| | `sql` | SQL DDL (`CREATE TABLE`, `PRIMARY KEY`, `FOREIGN KEY`) -> crow's-foot `entity` ERD. |
| | `k8s` | Kubernetes YAML (Deployments, Services, Ingress, ConfigMaps, StatefulSets, Namespaces) -> `k8s` + `cloudzone` topology. |
| | `gha` | GitHub Actions workflows (`on`, `jobs`, `needs`, `steps`) -> multi-stage CI/CD graph. |
| | `prisma` | Prisma `schema.prisma` models, relations, and enums -> crow's-foot `entity` ERD. |
| | `openapi` | OpenAPI 3.x / Swagger 2.0 JSON or YAML -> API endpoint & service map. |
| | `terraform` | Terraform `.tf` HCL or `terraform show -json` -> cloud provider `cloudzone` + resource graph. |
| **Telemetry & Diagrams (5)** | `otel` | OpenTelemetry OTLP JSON, Jaeger JSON, or flat span arrays -> nested `trace` waterfall with error highlights. |
| | `excalidraw` | Existing `.excalidraw` JSON scenes -> reverse-compiled clean `ve` spec with nearest hex-to-token color snapping. |
| | `drawio` | Draw.io / diagrams.net XML (`<mxfile>` / `<mxGraphModel>`, plain or deflate-compressed) -> tokenized `ve` spec. |
| | `dot` | Graphviz DOT (`digraph`/`graph`, `subgraph cluster_*`) -> compound `dag-auto` spec. |
| | `dbml` | DBML (`Table`, `Ref`, `Enum`, `TableGroup`) -> crow's-foot `entity` ERD. |
| **Auto-Detect (+1)** | `auto` | Inspects file content and dispatches cleanly across all **13** formats above. |

```bash
python3 scripts/ve.py diagram.mmd --from auto --out /tmp/fig             # auto-detect any of 13 formats
python3 scripts/ve.py trace.json --from otel --emit-spec trace.spec.json # OTLP/Jaeger JSON -> trace waterfall spec
python3 scripts/ve.py schema.prisma --from prisma --emit-spec -          # emit validated JSON spec to stdout
python3 scripts/ve.py legacy.excalidraw --from excalidraw --emit-dsl -   # reverse-compile to compact .ve DSL
```

### Publishing, Interactive Explorer, Storytelling & Animated Exports

| Capability | CLI Flags | Details |
| --- | --- | --- |
| **Themes, 8 Styles & 13 WCAG Palettes** | `--style sketch\|clean\|blueprint\|modern-saas\|whiteboard\|polished\|hatch\|colorful`, `--palette <name>\|<file.json>`, `--standalone-svg` | Dual Light/Dark token SVGs & PNGs; `--standalone-svg` scopes variables under `svg[data-ve-fig]` with embedded `@media (prefers-color-scheme: dark)` so GitHub/Notion embeds never pollute `:root`. |
| **Layout Targets & Print/Social Polish** | `--target article\|docs\|slide\|wide\|og`, `--scale 2`, `--transparent`, `--frameless`, `--svg-only`, `--page out.html\|out.pdf` | Responsive column budgets (`article` 666px, `docs` 1040px, `slide` 1180x680, `wide` 1200px, `og` `1200x630` social share card), Retina `@2x` PNGs, transparent RGBA PNGs, and multi-figure HTML/PDF pages. |
| **Clickable SVG & Offline HTML Explorer** | `link` / `tooltip` on elements, `--interactive`, `--scan-html` | Injects safe `<a target="_blank" rel="noopener noreferrer">` links and `<title>` tooltips into SVG (`T.audit(svg) == []`), and exports a single-file offline HTML Explorer with pan/zoom, instant node search, Light/Dark + 13-palette switcher, hover cards, cross-view `--scan-html` tabs, and strict CSP. |
| **Progressive Storytelling & PPTX Decks** | `--steps`, `--steps-dim`, `--steps-html` / `--no-steps-html`, `--steps-pptx`, `--pptx-theme light\|dark`, `--pptx-aspect 16:9\|4:3` | Reveals complex architectures frame by frame as an interactive HTML deck or zero-dependency ECMA-376 PowerPoint `.pptx` presentation. |
| **Pure-Python APNG / GIF89a & CSS SVG** | `--steps-apng`, `--steps-gif`, `--anim-delay <ms>`, `--anim-theme light\|dark`, `--animate flow\|pulse\|steps` | Zero Pillow/ffmpeg stdlib W3C RGBA `.apng` and CompuServe `.gif` encoders (`ve_anim_export.py`), plus token-aware CSS-animated SVGs. |
| **Markdown Auto-Sync (5 Dialects)** | `--sync-md <files>`, `--md-dialect github\|obsidian\|slidev\|marp\|docusaurus`, `--md-format png\|svg`, `--include-mermaid`, `--assets-dir`, `--collapse-source`, `--check` | Renders only changed fenced `excalidraw`/`ve` (and optional Mermaid) blocks into idempotent `<!-- ve:begin -->`/`<!-- ve:end -->` embeds: GitHub `<picture>`, Obsidian `![[...]]`, Slidev UnoCSS `<img>`, Marp `![w:900 center]`, or Docusaurus `<ThemedImage>`. |

```bash
python3 scripts/ve.py spec.json --style clean --target og --palette ocean --scale 2 --transparent
python3 scripts/ve.py spec.json --standalone-svg --interactive --out /tmp/explorer
python3 scripts/ve.py spec.json --steps --steps-dim --steps-pptx --steps-apng --steps-gif --anim-delay 1000 --animate flow --out /tmp/deck
python3 scripts/ve.py --sync-md docs/*.md --md-dialect docusaurus --assets-dir docs/img --check
```

### Automation, Migration, Pixel Visual QA & Live Studio v3

| Capability | CLI / Files | Details |
| --- | --- | --- |
| **Repo-to-Architecture Scanner** | `--scan <repo>`, `--scan-render`, `--scan-html`, `--scan-diagrams`, `--scan-max-modules` | Pure-Python static repository analyzer generating a Living Architecture Pack (`overview`, `module-deps`, `erd`, `ci-cd`, `infra`, `api`), `ARCHITECTURE.md`, and an optional tabbed multi-view offline HTML Explorer. |
| **Architecture & Git Diff + GitHub Action** | `--diff <old> <new>`, `--diff-git <revA..revB:path>`, `--diff-hide-unchanged`, [`action.yml`](docs/github-action.md) | Color-coded visual diff across two specs/sources or git refs; reusable composite GitHub Action (`mode: pr-diff \| docs-check \| both`) automates PR architecture diff comments and CI docs drift gates. |
| **Batch Repo Upgrade & Cost Auditor** | `--upgrade-dir <repo>`, `--upgrade-preview`, `--upgrade-fix`, `--max-preview`, `--out`, `--json` | Classifies every diagram in a repo into **Group A** (clean re-render, 0 AI tokens), **Group B** (deterministic autofixable warnings), **Group C** (manual-to-v5 upgrade candidates), and **Group D** (schema/compile errors), outputting JSON, Markdown, and CSP-hardened HTML reports with token/cost estimates. |
| **Structured Lint, Telemetry & Auto-Fix v2** | `ve_lint.py`, `ve_metrics.py`, `--fix`, `--fix-in-place`, `--fix-aggressive`, `--fix-rounds`, `--dry-run`, `--strict` | Emits structured `Diagnostic` objects consumed deterministically by Auto-Fix v2, paired with pure-stdlib `ve_metrics.py` quality telemetry (`quality_score` 0-100, crossings, overlaps, aspect ratio). |
| **Pixel Visual QA & CI Visual QA Gate** | `--audit-visual`, `--visual-diff`, `--visual-diff-dir`, `--visual-tol`, `--visual-max-diff`, `--visual-diff-threshold` | Pure-Python PNG pixel probe (`ve_visual_qa.py`) checking edge clipping, whitespace/margin balance, and real rendered WCAG 2.1 contrast (0-100 score); single-image and batch directory visual regression diffing wired into the `@1x`/`@2x` CI Visual QA Gate. |
| **Warm Daemon, Studio v3 & Layout Sync** | `--daemon-start` / `--daemon`, `--watch`, `--studio --port 4321`, `--sync-layout <file.excalidraw> --in-place` | Warm Playwright Chromium daemon for sub-second renders; Live Preview Studio v3 with Light/Dark/Split view, drag to move, resize or connect shapes, an inspector for label, color and fill style, undo and redo, 1-click Auto-Fix, import from all 13 formats, and `.png` download; bi-directional `--sync-layout` syncing Excalidraw drags back into spec JSON. |
| **Zero-Node Wheels & `pipx` Packaging** | `pyproject.toml`, `scripts/build_wheel_bundle.py`, `.github/workflows/release.yml` | Ships global `ve` and `ve-mcp` console scripts via `pipx` / `uv tool` / `pip`, with prebuilt Zero-Node wheel support so consumers need no local Node.js toolchain. |

```bash
python3 scripts/ve.py --scan . -o docs/arch --scan-render --scan-html
python3 scripts/ve.py --upgrade-dir . -o /tmp/upgrade --upgrade-preview --json
python3 scripts/ve.py spec.json --audit-visual --strict && python3 scripts/ve.py --visual-diff-dir base/ cand/ --out-diff-dir diff/ --json
python3 scripts/ve.py --daemon-start && python3 scripts/ve.py spec.json --studio --port 4321
```

**Why it is worth using:**

- **Keeps editing smoothly & syncs back** - `.excalidraw` opens on excalidraw.com with composite components grouped (`groupIds`), reciprocal native arrow bindings (`startBinding`/`endBinding`), deterministic seeds, and `customData.veId` tags so dragging any node moves its parts and arrows together — and `--sync-layout` (or Live Studio v3 drag-to-move & corner resize) writes manual edits back into the JSON spec
- **Two correct themes, 8 visual styles, surface depth, 13 WCAG palettes & semantic `colorMode`** - SVG colored by **15 WCAG AA accent tokens + intuitive/cloud aliases** (plus scoped `--standalone-svg` using `svg[data-ve-fig]`), `--style hatch` (hatched zones, colored icon tiles) and `--style colorful` (pastel blocks, one hue per role, automatic legend) next to `sketch | clean | blueprint | modern-saas | whiteboard | polished`, tokenized `--surface flat | gradient | glass | hatch`, true SVG silhouette `--elevation 0..3`, focal `glow`, `--font-preset auto | sketch | technical | editorial | mono-tech`, `--palette default | warm | slate | ocean | pastel | cloud-vivid | nord | catppuccin | tokyo-night | solarized | forest | okabe-ito | excalidraw | <custom.json>`, `--color-mode minimal | role | cloud | provider | tier`, `--canvas-bg plain | dot-grid | grid | blueprint`, `--variant silhouette | tile | card | badge | iso`, `header`/`footer`, `autoLegend`, `--target article | docs | slide | wide | og`, `--scale 2` HiDPI Retina PNGs, and repo-wide defaults via `ve.config.json` / `.verc.json` (`--config`)
- **Auto-layout (`dag-auto`, `radial`, `grid`, `bento`), Orthogonal A* & Cubic S-Spline routing, compact `.ve` DSL & 102 element types** - author specs in JSON, YAML, or `.ve` DSL (`--emit-dsl`), omit coordinates with compound cluster-aware Sugiyama (`dag-auto`/`dag-lr`/`dag-tb`), concentric `radial`, balanced `grid`, or 12-column asymmetric `bento` (`colSpan`/`rowSpan`), route with Orthogonal A* (`route: "astar"`), smooth Cubic S-Splines (`route: "spline"`), or Metro Trunk-Bus (`t: "trunk"`), wire named interface `ports` (`api:gRPC -> orders:gRPC`) and field-level ER anchors (`orders.user_id -> users.id`), enrich cards with `metrics`, `statusDot`, `tech` pills, `ribbon`, and universal `replicas`, plus **extended, geometric & systems primitives**: `cloudsvc`, `isoscene` (true 2.5D dimetric multi-tier cloud scenes), `context_window` (LLM token budget), `packet` (bit-level protocol dissector), `radar` (Tech Radar), `datastruct` (B+Tree/LSM/ring-buffer/linked-list/hash-table), `isostack`, `actor`, `comparison`, `hexagon`, `octagon`, `parallelogram`, `trapezoid`, `chevron`, `stadium`, `cylinder`, `banner`, `c4`, `k8s`, `cloudzone` (**26 hierarchical zones**), `uml`, `state`, `gantt`, `mindmap`, `bar`, `donut`, `matrix`, `funnel`, `trace`, `sankey`, and `wireframe`
- **21 semantic technical & cloud shape families, 414 presets & 294 offline brand logos** - AWS, GCP, and Azure services render with unmistakable **provider-native visual idioms** (**132 cloud presets**), alongside **14 bespoke AI/Agentic silhouettes** (`llm-core`, `ai-agent`, `vector-db`, `tensor`, `mcp-server`, `rag-chunker`, `eval-judge`, `gpu-cluster`, ...), **10 Hardware/Edge silhouettes** (`laptop`, `tablet`, `desktop`, `firewall-wall`, `satellite`, ...), databases, caches, queues, streams, LBs, racks, Cisco L2/L3 network symbols, EIP, DevOps, lakehouse/BI, blockchain/WAL, CNCF, and event buses — **414 one-line `node` presets across 22 domains** and typed sequence actors
- **Repo Scanner, 13+1 Importers (9 Mermaid types), Batch Upgrade, Interactive Explorer, Pure-Python APNG/GIF & 5 MD Dialects** - scan any local repository into a Living Architecture Pack + `ARCHITECTURE.md` + multi-view offline HTML Explorer (`--scan <repo> --scan-html`), audit and upgrade repo diagrams with Groups A/B/C/D cost reports (`--upgrade-dir <repo>`), convert **13 formats** (9 Mermaid diagram types, Docker Compose, SQL DDL, Kubernetes YAML, GitHub Actions, Prisma, OpenAPI/Swagger, Terraform, OpenTelemetry/Jaeger traces, Excalidraw, Draw.io XML, Graphviz DOT, and DBML) directly into specs (`--from ...`), auto-repair geometric/layout warnings (`--fix` v2), visualize architectural changes across files, git refs, or PRs (`--diff` / `--diff-git` + GitHub Action [`action.yml`](docs/github-action.md)), keep Markdown docs synced across 5 dialects (`--sync-md --md-dialect github|obsidian|slidev|marp|docusaurus`), export single-file clickable Interactive HTML Explorers (`--interactive`), and build progressive HTML decks, native PowerPoint `.pptx` slides (`--steps --steps-pptx`), pure-Python APNG/GIF89a animations (`--steps-apng` / `--steps-gif`), or CSS-animated SVGs (`--animate flow|pulse|steps|packets`)
- **Pixel Visual QA, Warm Daemon, Studio v3, Zero-Node Wheels & Warm Multimodal MCP v3** - audit rendered PNGs for edge clipping, whitespace balance, and real WCAG 2.1 contrast (`--audit-visual`), gate single-image (`--visual-diff`) or batch directory (`--visual-diff-dir`) visual regressions with CI Visual QA Gate, consume structured `Diagnostic` records + pure-stdlib `ve_metrics.py` telemetry, install `ve` & `ve-mcp` via `pipx` or Zero-Node prebuilt wheels (`.github/workflows/release.yml`, ready-made configs in [`configs/mcp/`](configs/mcp/README.md)), keep Chromium warm (`--daemon`), edit visually in Live Studio v3 (`--studio`), validate in <0.2s without Chromium via `--dry-run` / `--strict` + `assets/spec.schema.json`, or call `ve-mcp` over stdio JSON-RPC 2.0 (**10 tools** including daemon-backed `render_diagram` with `include_images` base64 PNG blocks, `get_template`, and `polish_and_render`, plus MCP Resources & Prompts)
- **Fully offline after setup & interactive gallery** - engine, fonts, 294 brand SVG logos, and 188 vector icons live in the repo; try live style, palette, and theme switching in the [Interactive Gallery Playground](https://drawing-excalidraw-figures.vercel.app/#playground)
- **A gatekeeping tool** - blocks overflowing text, arrows through boxes, off-token colors, and schema typos (`did you mean?`) at render time, catches pixel-level clipping/contrast regressions with `--audit-visual` / `--visual-diff`, and auto-fixes most geometric collisions with `--fix`; the rest is your eye's call

### Warm Multimodal MCP v3 (`ve-mcp`)

Run `ve-mcp` (or `python3 scripts/mcp_server.py`) over stdio JSON-RPC 2.0 (auto-detects NDJSON and LSP `Content-Length` framing). Renders route through the warm Chromium daemon by default (`use_daemon: true`, with automatic direct fallback; set `VE_MCP_NO_DAEMON=1` to strictly disable daemon usage), support inline multimodal base64 `image/png` blocks (`include_images`, `image_themes`, `max_image_bytes`) and localization (`lang`, `labels`), and enforce strict filesystem confinement (`VE_MCP_ALLOWED_OUT_ROOTS`, `VE_MCP_ALLOWED_SCAN_ROOTS`). Ready-made configs for Claude Desktop, Cursor, Antigravity, and VS Code live in [`configs/mcp/README.md`](configs/mcp/README.md).

**MCP Tools (10):**

| Tool | Purpose |
| --- | --- |
| `validate_spec` | Strict schema validation, macro/auto-layout compilation, and pure-Python geometric lint (zero Chromium). |
| `search_presets` | Search all **414** semantic presets, **294** offline brand SVG logos, **188** vector icons, and **21** shape families. |
| `import_source` | Convert any of **13** source formats (`mermaid`, `compose`, `sql`, `k8s`, `gha`, `prisma`, `openapi`, `terraform`, `otel`, `excalidraw`, `drawio`, `dot`, `dbml`, or `auto`) into a validated spec JSON. |
| `render_diagram` | Warm daemon-backed render (direct fallback) to `.excalidraw`, tokenized `.svg` (standalone/animated), Light/Dark PNGs, optional `include_images` base64 PNG blocks, `lang`/`labels`, and optional `audit_visual`. Answers with file paths (in a new temp folder unless you pass `out_dir`); add `include_svg` for the SVG text. |
| `autofix_spec` | Iteratively auto-repair geometric lint warnings (tight boxes, overlaps, collisions) without Chromium. |
| `diff_diagrams` | Diff two specs or architecture sources into a color-coded diff spec, structured summary, and Markdown report. |
| `scan_repository` | Pure-Python repository scanner producing a Living Architecture Pack (`overview`, `module-deps`, `erd`, `ci-cd`, `infra`, `api`) and `ARCHITECTURE.md`. |
| `audit_visual` | Pure-Python pixel-level Visual QA (edge clipping, whitespace, margin balance, WCAG 2.1 contrast, 0-100 score) on a PNG or Light/Dark pair. |
| `get_template` | Dynamically list or fetch any of the **58** built-in templates in `examples/*.json` by stem, filename, numeric prefix, or keyword. |
| `polish_and_render` | Single-shot self-healing pipeline: validate, iteratively autofix, warm-daemon render (`lang`/`labels`), Light/Dark Visual QA, and attach inline `include_images` PNG blocks. |

**MCP Resources (5) & Prompts (3):**

| Resource URI | MIME Type | Description |
| --- | --- | --- |
| `ve://templates` | `application/json` | Dynamic index of all **58** built-in templates in `examples/*.json`. |
| `ve://templates/{stem}` | `application/json` | Full spec JSON for a built-in template (e.g. `ve://templates/31-cloud-vpc-zones`). |
| `ve://strategies` | `text/markdown` | Guide to the 13 visual strategies and figure-selection patterns. |
| `ve://schema` | `application/schema+json` | Authoritative JSON Schema (`assets/spec.schema.json`) for figure specs. |
| `ve://cheatsheet` | `text/markdown` | Concise authoring workflow, template matrix, and pre-render checklist. |

| Prompt | Arguments | Description |
| --- | --- | --- |
| `draw-figure` | `topic` (required), `style`, `layout` | Plan, author, self-heal, and render a publication-grade Excalidraw figure. |
| `fresh-eyes-review` | `topic`, `spec_path` | Run a fresh-eyes structural and Light/Dark visual critique of a figure. |
| `architecture-diff` | `base_ref`, `head_ref`, `source_path` | Compare two architecture states into a color-coded diff diagram and Markdown summary. |

## Color is meaning

Default `ink` strokes, no fill.
At most three accent colors per figure: `err` for what breaks, `node` for the correct result, `l4` for the thing under discussion, `warn` for the affected region, `hot` for the path of one request.
`hatch` and `colorful` color by role instead: one hue per role, with no cap. Red blocks are security there, so a failure is a red dashed arrow or a `cross`.
Colors accept token names only - the tool refuses hex codes - so a figure can never drift off the palette and flips correctly in dark mode.

## What the tool checks by itself

Hard errors (`✗`): a box expanded by Excalidraw because its text did not fit, text overflowing its frame, text under 8px on screen, colors that are not tokens, spec errors (naming the element: index, `t`, `id`, start of its text).
Soft reminders (`•`): an arrow crossing a box, a label as long as its arrow, an arrowhead landing on another arrow's start point, more than three accents (in `hatch` and `colorful`: one hue for two roles), a figure that is only boxes and arrows, a technical component drawn as a generic plain box (or untyped `db` / untyped technical `sequence` actors), a figure taller than one screen or wider than the column.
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
                    ve_core.py (RenderContext, build_spec, veId tagging, core macros), ve_components.py (21 families, 414 presets, 294 logos),
                    ve_connectors.py + ve_routing.py (Orthogonal A* router, SegmentTracker, elbows, jumps, Excalidraw bindings), ve_layout.py (relative layout, zones, header-strip tags),
                    ve_lint.py (static & reading-path checks + structured Diagnostic), ve_metrics.py (canonical text metrics & diagram telemetry),
                    ve_render.py (render_spec, unified CLI incl. --config/--emit-dsl/--upgrade-dir/--interactive/--scan-html/--steps-apng/--steps-gif/--md-dialect, dual-page Playwright renderer),
                    ve_schema.py (JSON Schema validator for 102 element types, radial/grid/astar/og/link/tooltip & 13 WCAG palettes), ve_autolayout.py (compound cluster-aware DAG, dag-auto, radial & grid layouts),
                    ve_explain.py (`--explain`: one type, key or section of the reference), ve_config.py (`ve.config.json`/`.verc.json`), ve_dsl.py (compact `.ve` DSL & YAML loader), ve_upgrade.py (`--upgrade-dir` batch assessment & reports),
                    ve_extended.py (extended primitives: c4/k8s/cloudzone/uml/state/gantt/mindmap/bar/donut/brace/sticky/bubble/matrix/funnel/trace/sankey/wireframe),
                    ve_importers.py + ve_importers_infra.py + ve_importers_diagrams.py (13+1 importers: 9 Mermaid types, Compose/SQL/K8s/GHA/Prisma/OpenAPI/Terraform/OTel/Excalidraw/Draw.io/DOT/DBML),
                    ve_autofix.py (Auto-Fix v2 structured Diagnostic repair), ve_daemon.py (warm Playwright daemon),
                    ve_sync_md.py (Markdown auto-sync across 5 dialects), ve_diff.py (architecture & git diff diagrams),
                    ve_sync_layout.py (bi-directional Excalidraw layout sync), ve_story.py (progressive steps, HTML/PPTX/APNG/GIF & animated SVGs),
                    ve_explorer.py (clickable SVG & offline HTML Architecture Explorer), ve_anim_export.py (pure-stdlib W3C APNG & GIF89a encoders),
                    ve_pptx.py (pure-stdlib OOXML PowerPoint `.pptx` exporter), ve_scanner.py (Repo-to-Architecture Living Pack & Explorer scanner),
                    ve_pr_bot.py (PR Architecture Diff Bot & Docs Drift Gate CLI), ve_visual_qa.py (pixel Visual QA, single & batch dir diff),
                    ve_studio.py (Live Preview Studio v3: drag, resize, connect, inspector, undo/redo, Auto-Fix, import),
                    build_wheel_bundle.py (Zero-Node wheel bundler & verifier), mcp_server.py (Warm Multimodal MCP v3: 10 tools incl. import_source, Resources, Prompts)
engine/             real render engine (Excalidraw + Playwright Chromium + theme tokens + Iconify helper + wheel bundle resolver)
.cache/             local Excalidraw bundles (`ve.bundle.js` slim + `exca.bundle.js`) built via `npm install && npm run bundle`
assets/             spec.schema.json + tech-logos.json (294 brand SVG logos) + icons.json (188 vector icons) + Nunito, Patrick Hand, IBM Plex Mono fonts
references/         figure-type rules, component catalog (22 domains / 21 families), spec syntax & CLI, visual language, review checklist
examples/           58 template spec JSONs (all validated and rendered in the tests)
evals/              evaluation briefs (including visual PNG graders)
tests/              unit & integration tests (engine, theme, compiler, schema, refactor, P4, P5, P6, P7, P8) + Chromium golden/E2E suite
docs/               landing page, Interactive Gallery Playground (`#playground`), four-model comparison, `github-action.md`, and `design-notes.md`
```

## Tests

Setup: `npm install && npm run bundle` and `pip install -r requirements.txt pytest` (the golden render additionally needs `playwright install chromium`).
`python3 -m pytest` runs the fast unit and integration tests and the slow Chromium end-to-end tests: units for the color system (`engine/theme.py`), engine bundles/masks/icons (`engine/excalidraw.py`, `engine/icons.py`), spec compiler & token gate (`scripts/ve_core.py`), semantic shapes/presets/logos/typed sequence actors/lints (`scripts/ve_components.py`, `scripts/build_logos.py`), connectors/routing/auto-spread/edge-pills/Excalidraw bindings (`scripts/ve_connectors.py`), smart layout/zones/tags/sequence activations/swimlane presets (`scripts/ve_layout.py`), P1 hardening regressions, P2 JSON Schema/palettes/CLI DX (`scripts/ve_schema.py`), P3 `RenderContext`/`build_spec`/`render_spec` isolation & docs/gallery parity, P4 Auto-DAG layout, extended primitives, importers, Studio & MCP, P5 Auto-Fix, Warm Daemon, Markdown Auto-Sync, `pipx`/`ve`/`ve-mcp` packaging, 5 infra importers (`k8s`/`gha`/`prisma`/`openapi`/`terraform`), Architecture & Git Diff, Bi-Directional Layout Sync, Progressive Storytelling & SVG Animation, Interactive Gallery Playground (`tests/test_p5_*.py`), P6 `dag-auto` & label-aware gaps, header-strip tag polish & Auto-Fix v2, Repo-to-Architecture Scanner, GitHub Action PR Bot (`action.yml` / `ve_pr_bot.py`), native `.pptx` PowerPoint export, Live Studio v3, pixel Visual QA & regression diff, Zero-Node wheel distribution & CI release workflow, and unified CLI/MCP integration (`tests/test_p6_*.py`), P7 security & core layout hardening, Warm Multimodal MCP v3 (`10` tools, daemon-backed `render_diagram`, `include_images` base64 PNGs, Resources & Prompts), smart `code` line anchors, 5 new primitives (`matrix`/`funnel`/`trace`/`sankey`/`wireframe`), 10 golden templates (`35`..`44`), pure-stdlib `ve_metrics.py`, structured `Diagnostic` in `ve_lint.py`/`ve_autofix.py`, batch `--visual-diff-dir`, and CI Visual QA Gate (`tests/test_p7_*.py`), plus P8 Wave 2 project config (`ve_config.py`), compact `.ve` DSL & YAML loader (`ve_dsl.py`), `--upgrade-dir` assessment engine (`ve_upgrade.py`), 9-type Mermaid + 5 diagram/trace importers (`otel`/`excalidraw`/`drawio`/`dot`/`dbml`), Orthogonal A* router & compound cluster-aware DAG / `radial` / `grid` layouts (`ve_routing.py`, `ve_autolayout.py`), interactive SVG `link`/`tooltip` & offline HTML Explorer (`ve_explorer.py`), pure-Python APNG/GIF89a (`ve_anim_export.py`), `--target og`, 5 Markdown sync dialects, and full CLI/MCP integration (`tests/test_p8_*.py`), alongside Chromium golden & E2E suites rendering all **45 examples** (verifying `T.audit(svg) == []`, `.excalidraw` v2 schema, `customData.veId`, reciprocal `groupIds`/`boundElements`/`containerId` bindings, deterministic seeds, embedded SVG logos, and PNG dimensions) plus `--scale 2`, `--standalone-svg`, `--transparent` RGBA alpha, `--palette ocean`, `--svg-only`, `--json`, and `--from` importers.
Skip the Chromium render (~10 seconds): `python3 -m pytest -m "not slow"`.
GitHub Actions runs fast `unit-tests`, cached `golden-render`, and the `@1x`/`@2x` CI Visual QA Gate in `.github/workflows/tests.yml`.

## Sources and license

- The [Excalidraw](https://excalidraw.com) library and `@excalidraw/mermaid-to-excalidraw`: MIT.
- Icons in `assets/`: see `assets/ICONS-LICENSE.txt`.
- Sources for the geometry and style rules: `references/sources.md`.
- Every rule in this skill is recorded next to a real measurement taken on the corpus, never a guess.
