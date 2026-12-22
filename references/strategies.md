# Strategies: Planning by Content Type (13 Strategies)

Pick one `"strategy"` in Step 1 right after naming the reader. Set `"strategy"` and (when drawing from a file) `"source"` in the spec so `ve.py` applies strategy checks and flags numbers absent from the source.

Contents: [Ask before drawing](#ask-before-drawing) · [Pick a strategy](#pick-a-strategy) · [Technical strategies](#technical-strategies) · [Knowledge, notes, life, ideas](#knowledge-notes-life-ideas) · [Medium and targets](#medium-and-targets) · [Automated checks](#automated-checks)

## Ask Before Drawing

One round, at most 3 questions, only for points whose answer changes the figure. Look in the request, its files and the repo first: never ask what they already say. Write in the user's language.

| Open point | Ask when | Suggestions to offer, recommended first | If nobody answers |
|---|---|---|---|
| **Reader** | Nothing says who will read it | A developer on the team · someone new to the topic · a manager or customer | Developer |
| **Scope** | More than ~7 parts, or a system is named without a question about it | The main path end to end · an overview of every part · one part in depth (name it) | The main path |
| **Numbers** | A timeout, size or count carries the figure and the source does not give it | The user's real value · leave it out · an example marked as an example | Leave it out; never invent one |
| **Look** | The request hints at a look without naming one ("đẹp", "nhiều màu", "cho slide") | The look the figure type gets by default (`visual-language.md`) · the other looks in `docs/images/looks.png` | The default look |

A good question names the options and what each one changes: *"Ai sẽ đọc hình này? 1) Dev trong team (nên chọn): giữ tên service và mã lỗi. 2) Người mới: thêm giải thích cho từng thuật ngữ. 3) Khách hàng: chỉ còn các bước họ thấy."* A bad one hands the work back: *"Bạn muốn hình trông thế nào?"*

A second round is allowed only for the look: draw the draft, run `ve.py <spec.json> --looks`, send the picture and ask for a number from 1 to 4.

At hand-over, list every assumption you made in one line each, so that the user can correct it with one reply.

## Pick a Strategy

| Prompt / Source | Strategy | Primary templates |
|---|---|---|
| "vẽ flow", business process, approvals, SOP | `process-flow` | `30`, `22`, `09`, `34` |
| "sequence", protocol handshake, API exchange | `interaction` | `11`, `21`, `33` |
| Postmortem, outage, bug investigation | `incident` | `04`, `05`, `06`, `19` |
| CVE, security advisory, attack & defence | `vulnerability` | `03`, `06`, `10`, `30` |
| System design, cloud VPC, pipelines, services | `architecture` | `01`, `16`, `18`, `20`, `25`, `31`, `32`, `34` |
| Internals: data structure, algorithm, protocol, index | `mechanism` | `02`, `03`, `04`, `07`, `08`, `14`, `17a`/`17b` |
| Tables, schema, ER, keys | `data-model` | `13`, `24` |
| Trade-offs, choosing options against criteria | `decision` | `10`, `27`, `06` |
| Teaching one concept to someone new | `concept` | `08`, `30`, `29`, `19` |
| Chapter/course summary, cheat sheet | `knowledge-summary` | `29`, `18`, `17a`/`17b`, `04` |
| Personal note, meeting note, thinking aloud | `note` | `04`, `06`, `27`, `26` |
| Everyday recurring problem, habit, team friction | `life-problem` | `26`, `27`, `28`, `08`, `05` |
| Rough idea, business pitch, claim | `idea` | `26`, `27`, `28`, `29`, `06` |

Two kinds at once (e.g., incident caused by vulnerability): draw the primary question first and link to the second.

## Technical Strategies

### `process-flow`
- **Question:** what happens, in what order, and who does each step?
- **Set:** 1 figure (2 if failure paths dominate). Use `30` (1 actor), `22`/`34` (multiple roles), `09` (errors/saga). One actor with one yes/no detour: numbered box column + `diamond` + side detour rejoining main column.
- **Mandatory:** numbered steps; every step states what *changes* (value, status, document); every arrow says what passes.
- **Pitfall:** department-name boxes joined by bare arrows.

### `interaction`
- **Question:** who sends what to whom, in what order, and what happens on failure/timeout?
- **Set:** 1 sequence (`11`, `21`, `33`); split if >12–15 messages or >1 complex `alt`.
- **Mandatory:** real message names (`POST /token`, `302 Location`), typed semantic actors (`preset`/`kind`/`icon`), `activate`/`deactivate` where lifecycles overlap, `lost: true` for timeouts. Keep replies whose return value is used later (`payUrl`); drop empty replies.

### `incident`
- **Question:** what broke, why, how bad, and what changes now?
- **Set:** 2–4 figures (timeline/before-after → mechanism → impact threshold/curve → fix/decision), or 1 stacked figure with numbered regions ①–④ (give ④ a full title beside its badge).
- **Mandatory:** regions numbered ① ② ③; every number verified against `"source"`; distinct marks for **trigger** vs **root cause**.
- **Capacity-filling recipe:** `x` = time, `y` = resource; steady baseline `box` + `err` hachure growth wedge (`closed` `line`) + dashed limit + alert line + `span` for time remaining.
- **Pitfall:** blaming people instead of missing guards.

### `vulnerability`
- **Question:** what is the weakness, am I affected, and what do I do?
- **Set:** 3–5 figures (0: normal case when inside a black-box API; 1: memory/data effect before/after; 2: faulty computation `30`; 3: am I affected `10` with check command & mitigation; 4: timeline). If deep causes exceed 2 layers, state immediate cause in fig 1 and link to fig 2 in body-size text.
- **Mandatory:** mechanism & defence ONLY (`ve.py` hard-fails `✗` on attack-shaped strings); write input *shape* (`64 ký tự Base64 + "="`), never runnable payloads; numbered regions + joined cause panel + plain glosses + real affected-data example from advisory + stated normal-case premises + operational defence steps people skip (restart processes, rotate keys).

### `architecture`
- **Question:** which parts exist, and which path does a request/event take?
- **Set:** 1 overview (`25`, `31`, `32`, `34`) + optional zoom (`callout` or second figure).
- **Mandatory:** ≤7 clusters; active path in `hot` or numbered `step`s, off-path `muted`; every tech component uses its semantic shape + logo (`node` `preset` or a family macro); show the real payloads and keys the source gives (`aZ3k9Qx → https://...`), never bare `k → v` and never invented ones.
- **Pitfall:** drawing every service the company owns instead of only what serves the claim.

### `mechanism`
- **Question:** how does it work inside with real values?
- **Set:** 1 figure (`02`, `03`, `04`, `07`, `14`) or progressive `17a`/`17b` (metaphor `08` first for newcomers).
- **Mandatory:** real values in cells/labels; stack before/after for state mutation; **show the normal case first** when the fault lives inside a library/runtime/protocol the reader only calls (e.g., `4 Base64 chars → 3 bytes` before showing padding overflow).
- **Pitfall:** defaulting to a request flow.

### `data-model`
- **Question:** what is stored and how do tables relate?
- **Types:** `24` (crow's foot) or `13` (ER + real rows).
- **Mandatory:** cardinality on every edge (`zero-one`/`zero-many` for nullable FKs); sample rows when a join table or constraint is the surprise.
- **Pitfall:** using a dashed ER line to mean "NOT joined" (dashed = non-identifying relation in ER); state missing links in text.

### `decision`
- **Question:** which option under which condition?
- **Types:** `10` (tree, ≤3 question levels), `27` (2×2 matrix), `06` (before/after).
- **Mandatory:** filled concrete leaves (`SSE`, `cập nhật JDK ngay`). For ordered allocation ("ladder": debt → emergency → invest), stack 1 question row top-to-bottom with "yes" right to answer and remainder down.

## Knowledge, Notes, Life, Ideas

### `concept`
- **Set (Explainer mode):** (1) familiar everyday example/metaphor (`08`); (2) real mechanism (`30`/`29`/`19`) with glossed terms; (3) optional misconception vs truth (`06`). Single-figure fallback: ① metaphor, ②–③ two real cases with numbers.
- **Pitfall:** boxing a textbook definition.

### `knowledge-summary`
- **Set:** 1 overview map (`29`/`18`/`17`/`04`) + separate mechanism figures for deep topics.
- **Mandatory:** ≤9 main shapes; every edge labelled with its relation verb; central anchor in `l4`; optional 1 concrete example per node. Never reuse a legend's stroke style for non-legend items (give unkeyed items a distinct thin curved `muted` style).

### `note`
- **Mandatory:** 1 figure in the writer's own words; 1 accent on the decision/open question (set the trigger apart via weight or neutral fill, not a second accent); number tags (`VĐ1`, `HĐ2`) in reading order. Ask *"is this what you meant?"* before polishing.

### `life-problem`
- **Mandatory:** model the loop (`26`), trade-off (`27`), leak (`28`), or overload (`08`); label every arrow (`+`/`-`, or plain phrases for newcomers); mark the actionable lever `l4` (optional dashed `l4` intervention cutting the link). Name **behaviours**, not blaming specific people.

### `idea`
- **Mandatory:** write **"This idea really says that ..."** first; keep writer's words; draw the tension as geometry (loop, opposing arrows, gap); label every arrow; compute arguing numbers as deltas against today directly from the figure; put the ask prominently, never in footnote size. Show draft before polishing.

## Medium and Targets

- **A document, README, lesson, report or wiki page (`--target article`, 666px, the default):** the figure sits in a column of text. Stay ≤700u wide and ≤1 screen tall (900px); a template copied for it may carry `"target": "docs"`: drop that key.
- **A page as wide as the figure (`--target docs`, 1040px):** design doc or architecture page without a side column. Stay ≤1200u wide; ask only if the user named neither.
- **Slides (`--target slide` 1180×680, `--style clean --transparent --scale 2`):** 1 figure/slide, numbered regions ① ② ③, consistent accent meanings and slide headers (`Hình 1 của 2`), check `-dark.png` for dark decks; bundle handouts with `--page deck.pdf`.
- **Wide wiki (`--target wide` 1200px or `--col 1100`):** never use `--col` to hide small text meant for a 666px column.

## Automated Checks

General checks run always; strategy-specific checks (`•` nudge unless `✗`):

| Check | Trigger |
|---|---|
| Unconnected side `code`/`card` panel; skipped/repeated badge numbers | Always |
| Multi-region figure (3+ regions or side panels) missing ① ② ③ badges | `process-flow`, `incident`, `vulnerability`, `concept` |
| Attack-shaped text (16+ repeated chars, `\x..`, shell cmd, `${jndi:`) | Always `•`; **`✗` under `vulnerability`** |
| Unlabelled relation arrow (excludes axes, legend, thin/muted note pointers) | `knowledge-summary`, `life-problem`, `idea` |
| >9 main shapes | `knowledge-summary`, `note` |
| Numbers absent from source file (or missing `"source"`) | Any spec with `source`/`--source`; nudges if omitted in `incident`/`vulnerability` |
| Generic `box` for known tech brand/role, untyped `db`, or untyped tech `sequence` actors | `architecture`, `interaction`, and technical figures |
