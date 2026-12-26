"""Console entry point for `ve-mcp` (`ve-mcp = "ve_cli.mcp:main"`).

Starts the zero-dependency stdio JSON-RPC 2.0 MCP server (`scripts/mcp_server.py`)
without writing anything extraneous to stdout.
"""
from __future__ import annotations

from collections.abc import Sequence
import sys
from types import ModuleType

from ve_cli import PACKAGE_NAME, __version__, bootstrap_paths

__all__ = ['load_mcp_server', 'main']

_USAGE = f"""{PACKAGE_NAME} MCP server ({__version__})

Usage:
    ve-mcp                Start the stdio JSON-RPC 2.0 MCP server
    ve-mcp --version      Print package version and exit
    ve-mcp --help         Show this help message and exit

Exposed MCP tools (10):
    validate_spec         Schema + macro compilation + static geometric lint (zero Chromium)
    search_presets        Search 452 presets (+225 aliases), 330 brand logos, 188 icons, 21 families
    import_source         Convert Mermaid, Compose, SQL, K8s, GHA, Prisma, OpenAPI, Terraform, CloudFormation, OTel, Excalidraw, Draw.io, DOT, or DBML to a spec
    render_diagram        Warm daemon-backed (with direct fallback) render (.excalidraw, .svg, PNGs, optional images & audit_visual)
    autofix_spec          Iteratively auto-repair geometric lint warnings without Chromium
    diff_diagrams         Diff two architectures into a color-coded diff spec, summary, and Markdown report
    scan_repository       Scan a local repository into a Living Architecture Pack + ARCHITECTURE.md index
    audit_visual          Pixel-level Visual QA audit on a single PNG or Light/Dark PNG pair
    get_template          Dynamically list or fetch built-in templates from examples/*.json
    polish_and_render     Single-shot self-healing pipeline (validate -> autofix -> warm render -> visual QA -> PNG images)

Exposed MCP resources:
    ve://templates, ve://templates/{{stem}}, ve://strategies, ve://schema, ve://cheatsheet

Exposed MCP prompts:
    draw-figure, fresh-eyes-review, architecture-diff
"""


def load_mcp_server() -> ModuleType:
    """Bootstrap runtime paths and import `scripts/mcp_server.py`."""
    bootstrap_paths()
    import mcp_server  # noqa: E402

    return mcp_server


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `ve-mcp` stdio MCP server entry point."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        if any(a in ('-h', '--help') for a in args):
            print(_USAGE.rstrip())
            return 0
        if any(a in ('-V', '--version') for a in args):
            print(f'{PACKAGE_NAME} mcp {__version__}')
            return 0
        print(f've-mcp: unknown option(s): {" ".join(args)}. Try `ve-mcp --help`.', file=sys.stderr)
        return 2

    mcp_mod = load_mcp_server()
    return int(mcp_mod.main() or 0)


if __name__ == '__main__':
    raise SystemExit(main())
