# MCP Server Setup (`ve-mcp`)

Zero-dependency stdio JSON-RPC 2.0 MCP v3 server for `drawing-excalidraw-figures` (auto-detects both NDJSON and LSP `Content-Length` framing).

## 1. Exposed MCP Capabilities

### Tools (10)

| Tool | Purpose |
| --- | --- |
| `validate_spec` | Strict schema validation, macro/auto-layout compilation, and pure-Python geometric lint (zero Chromium). |
| `search_presets` | Search all 452 semantic presets (+225 aliases), 330 offline brand SVG logos, 188 icons, and 21 shape families. |
| `import_source` | Convert Mermaid, Docker Compose, SQL DDL, Kubernetes YAML, GitHub Actions, Prisma, OpenAPI/Swagger, Terraform HCL/JSON, or CloudFormation YAML/JSON into a validated spec JSON. |
| `render_diagram` | Warm daemon-backed (with direct fallback) render to `.excalidraw`, tokenized `.svg` (optionally animated), Light/Dark PNGs, optional inline multimodal PNG image blocks (`include_images`), and optional `audit_visual`. |
| `autofix_spec` | Iteratively auto-repair geometric lint warnings (tight boxes, overlaps, collisions) without Chromium. |
| `diff_diagrams` | Diff two specs or architecture sources into a color-coded diff spec, structured summary, and Markdown report. |
| `scan_repository` | Pure-Python repository scanner producing a Living Architecture Pack (`overview`, `module-deps`, `erd`, `ci-cd`, `infra`, `api`) and `ARCHITECTURE.md`. |
| `audit_visual` | Pure-Python pixel-level Visual QA audit (edge clipping, whitespace, margin balance, WCAG 2.1 contrast, 0-100 score) on a single PNG or Light/Dark PNG pair. |
| `get_template` | Dynamically list or fetch built-in Excalidraw figure templates from `examples/*.json` by stem, filename, numeric prefix, or fuzzy keyword. |
| `polish_and_render` | Single-shot self-healing pipeline: validate, iteratively autofix, warm-daemon render, Light/Dark Visual QA, and attach inline PNG image blocks. |

### Resources and Resource Templates

| URI | MIME Type | Description |
| --- | --- | --- |
| `ve://templates` | `application/json` | Dynamic index of all built-in templates in `examples/*.json`. |
| `ve://templates/{stem}` | `application/json` | Full Excalidraw spec JSON for a built-in template (e.g. `ve://templates/31-cloud-vpc-zones`). |
| `ve://strategies` | `text/markdown` | Guide to the 13 visual strategies and figure-selection patterns. |
| `ve://schema` | `application/schema+json` | Authoritative JSON Schema (`assets/spec.schema.json`) for figure specs. |
| `ve://cheatsheet` | `text/markdown` | Concise authoring workflow, template matrix, and pre-render checklist. |

### Prompts (3)

| Prompt | Arguments | Description |
| --- | --- | --- |
| `draw-figure` | `topic` (required), `style`, `layout` | Plan, author, self-heal, and render a publication-grade Excalidraw figure. |
| `fresh-eyes-review` | `topic`, `spec_path` | Run a fresh-eyes structural and Light/Dark visual critique of a figure. |
| `architecture-diff` | `base_ref`, `head_ref`, `source_path` | Compare two architecture states into a color-coded diff diagram and Markdown report. |

## 2. Warm Daemon, Multimodal Images, Localization & Security Env Vars

- **Warm daemon (`use_daemon`):** `render_diagram` and `polish_and_render` route Chromium renders through `ve_daemon` by default (`use_daemon: true`) for faster repeated renders, automatically falling back to direct rendering on transport/infra errors (`BUSY`, `PAYLOAD_TOO_LARGE`, `INVALID_JSON`, `WORKER_CRASH`, or socket failures). Set `VE_MCP_NO_DAEMON=1` (or `true`/`yes`/`on`) to strictly disable daemon usage even if a client passes `use_daemon: true`. Set `VE_MCP_DAEMON_SOCKET` to override the Unix socket path.
- **Multimodal PNG images (`include_images`):** Set `include_images: true` on `render_diagram` (default `false`) or keep `include_images: true` on `polish_and_render` (default `true`) to attach rendered PNGs as native MCP `image/png` content blocks. Customize with `image_themes` (`["light", "dark"]`, `["light"]`, or `["dark"]`) and `max_image_bytes` (default 5 MiB, max 10 MiB).
- **Localization (`lang` and `labels`):** Pass `lang` together with a `labels` object (`{"Source": "Translated"}`) on inline specs in `render_diagram` or `polish_and_render`. For disk-backed `polish_and_render` (`spec_path`), sibling `<stem>.<lang>.labels.json` is automatically loaded when `labels` is omitted.
- **Filesystem confinement:** Set `VE_MCP_ALLOWED_OUT_ROOTS` and `VE_MCP_ALLOWED_SCAN_ROOTS` (path-separated) to restrict allowed directories for outputs, `spec_path`, `audit_visual`, and `scan_repository`. System directories, `$HOME` root, sensitive home credential paths (`~/.ssh`, `~/.aws`, `~/.gnupg`, etc.), and symlinks are always blocked.

## 3. Install `ve` and `ve-mcp`

```bash
# Editable install from a repo checkout (recommended for full Chromium rendering)
npm install && npm run bundle
pipx install -e .          # or: uv tool install -e .  /  pip install -e .
python3 -m playwright install chromium

# Or isolated tool install (all pure-Python validation/import/search tools work immediately;
# set VE_ROOT=/path/to/repo in env if you want full rendering against a built bundle)
pipx install .             # or: uv tool install .
```

## 4. Copy a client config

| Client | Config template | Target file |
| --- | --- | --- |
| Claude Desktop | `configs/mcp/claude_desktop.json` | `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS), `%APPDATA%\Claude\claude_desktop_config.json` (Windows) |
| Cursor | `configs/mcp/cursor.json` | `.cursor/mcp.json` (project) or `~/.cursor/mcp.json` (global) |
| Antigravity | `configs/mcp/antigravity.json` | `~/.gemini/config/mcp_config.json` |
| VS Code | `configs/mcp/vscode.json` | `.vscode/mcp.json` |

## 5. Direct Python fallback (no global install)

Replace `"command"` / `"args"` in any template with:

```json
"command": "python3",
"args": ["/abs/path/to/drawing-excalidraw-figures/scripts/mcp_server.py"]
```
