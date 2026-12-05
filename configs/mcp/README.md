# MCP Server Setup (`ve-mcp`)

Exposes `validate_spec`, `search_presets`, `import_source`, `render_diagram`, `autofix_spec`, and `diff_diagrams` over stdio JSON-RPC 2.0.

## 1. Install `ve` and `ve-mcp`

```bash
# Editable install from a repo checkout (recommended for full Chromium rendering)
npm install && npm run bundle
pipx install -e .          # or: uv tool install -e .  /  pip install -e .
python3 -m playwright install chromium

# Or isolated tool install (all pure-Python validation/import/search tools work immediately;
# set VE_ROOT=/path/to/repo in env if you want full rendering against a built bundle)
pipx install .             # or: uv tool install .
```

## 2. Copy a client config

| Client | Config template | Target file |
| --- | --- | --- |
| Claude Desktop | `configs/mcp/claude_desktop.json` | `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) · `%APPDATA%\Claude\claude_desktop_config.json` (Windows) |
| Cursor | `configs/mcp/cursor.json` | `.cursor/mcp.json` (project) or `~/.cursor/mcp.json` (global) |
| Antigravity | `configs/mcp/antigravity.json` | `~/.gemini/config/mcp_config.json` |
| VS Code | `configs/mcp/vscode.json` | `.vscode/mcp.json` |

## 3. Direct Python fallback (no global install)

Replace `"command"` / `"args"` in any template with:

```json
"command": "python3",
"args": ["/abs/path/to/drawing-excalidraw-figures/scripts/mcp_server.py"]
```
