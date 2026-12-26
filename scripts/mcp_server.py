#!/usr/bin/env python3
"""Zero-dependency stdio JSON-RPC 2.0 MCP Server for `drawing-excalidraw-figures`.

Runnable directly via:
    python3 scripts/mcp_server.py

Auto-detects BOTH framing conventions per incoming message and responds in matching framing:
  - LSP-style `Content-Length: N\\r\\n\\r\\n<body>` framing
  - Newline-delimited JSON-RPC (`<json>\\n`, MCP stdio transport)

All diagnostic output goes strictly to `stderr`; `stdout` is reserved exclusively for
JSON-RPC protocol frames.

Exposed MCP tools (10):
  1. `validate_spec`     — schema + build + static geometric lint (zero Chromium)
  2. `search_presets`    — search all 452 presets (+225 aliases), 330 brand logos, 188 icons, 21 families (with provider & category filters)
  3. `import_source`     — convert Mermaid (9 types) / Compose / SQL / K8s / GHA / Prisma / OpenAPI / Terraform / CloudFormation / OTel / Excalidraw / Draw.io / DOT / DBML to spec JSON
  4. `render_diagram`    — warm daemon-backed (with direct fallback) render to .excalidraw, .svg, PNGs, optional images & audit_visual
  5. `autofix_spec`      — iteratively auto-repair geometric lint warnings without Chromium
  6. `diff_diagrams`     — color-coded architecture diff spec, structured summary, and Markdown report
  7. `scan_repository`   — zero-dependency repo-to-architecture Living Architecture Pack generator
  8. `audit_visual`      — pixel-level Visual QA probe for single PNG or Light/Dark PNG pair
  9. `get_template`      — dynamically browse or fetch built-in templates from `examples/*.json`
 10. `polish_and_render` — single-shot self-healing pipeline (validate -> autofix -> warm render -> visual QA -> PNG images)

Exposed MCP resources:
  - `ve://templates` (+ `ve://templates/{stem}`), `ve://strategies`, `ve://schema`, `ve://cheatsheet`

Exposed MCP prompts:
  - `draw-figure`, `fresh-eyes-review`, `architecture-diff`
"""
from __future__ import annotations

import base64
import contextlib
import difflib
import json
import math
import os
import pathlib
import re
import shutil
import stat
import sys
import tempfile

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)
_REPO_ROOT = str(pathlib.Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.append(_REPO_ROOT)

import ve_autofix as VAF  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_daemon as VDAEMON  # noqa: E402
import ve_diff as VDIFF  # noqa: E402
import ve_fs_guard as FSG  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_lint as _vl  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_scanner as VSCAN  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402
from ve_core import STYLES, Loi, RenderContext, build_spec  # noqa: E402

try:
    from ve_cli import __version__ as _VE_CLI_VERSION  # noqa: E402
except ImportError:
    _VE_CLI_VERSION = '3.0.0'

SERVER_NAME = 'drawing-excalidraw-figures'
SERVER_VERSION = _VE_CLI_VERSION
DEFAULT_PROTOCOL_VERSION = '2024-11-05'
MAX_CONTENT_LENGTH = 16 * 1024 * 1024
DEFAULT_MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_BYTES_CAP = 10 * 1024 * 1024
_VALID_IMAGE_THEMES: tuple[str, ...] = ('light', 'dark')
_PNG_MAGIC = b'\x89PNG\r\n\x1a\n'
_SAFE_NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
_LANG_RE = re.compile(r'^[A-Za-z0-9_-]{1,24}$')
_TEMPLATE_STEM_RE = re.compile(r'^[A-Za-z0-9._-]+$')
_MCP_FORBIDDEN_OUT_PREFIXES: tuple[pathlib.Path, ...] = tuple(
    pathlib.Path(p) for p in (
        '/etc', '/private/etc', '/usr', '/bin', '/sbin',
        '/System', '/Library', '/private/var', '/var',
        '/proc', '/sys', '/dev', '/boot', '/root',
    )
)
_MCP_WIN_FORBIDDEN_RE = re.compile(
    r'^[A-Za-z]:[\\/](?:windows|program files(?: \(x86\))?|programdata|system volume information)(?:[\\/]|$)',
    re.I,
)


class FrameTooLargeError(ValueError):
    """Raised when an incoming stdio JSON-RPC frame exceeds `MAX_CONTENT_LENGTH`."""

    def __init__(self, message: str, *, framing: str = 'lsp'):
        super().__init__(message)
        self.framing = framing


# ───────────────────────── Tool JSON Schemas ─────────────────────────
TOOLS: list[dict] = [
    {
        'name': 'validate_spec',
        'description': 'Validate spec JSON/string without Chromium: schema, compilation, and static geometric lint.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'spec': {'description': 'Spec JSON object or string with "elements".', 'oneOf': [{'type': 'object'}, {'type': 'string'}]},
                'strict': {'type': 'boolean', 'description': 'Treat warnings and unknown keys as errors.', 'default': False},
                'aws_check': {'type': 'boolean', 'description': 'AWS Well-Architected checks.', 'default': False},
                'compact': {'type': 'boolean', 'description': 'Omit empty fields for minimal token output.', 'default': False},
            },
            'required': ['spec'],
        },
    },
    {
        'name': 'search_presets',
        'description': 'Search 452 technical/cloud/AI presets (+225 aliases), 330 offline logos, 188 vector icons, and 21 shape families.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'query': {'type': 'string', 'description': 'Keyword (e.g. "postgres", "aws-lambda", "ai-agent"). Empty lists top items.', 'default': ''},
                'domain': {'type': 'string', 'description': 'Domain substring filter (e.g. "AWS", "GCP", "Azure", "AI").'},
                'provider': {'type': 'string', 'enum': ['aws', 'gcp', 'azure', 'k8s', 'oss'], 'description': 'Provider filter.'},
                'category': {'type': 'string', 'description': 'Role filter (compute, database, storage, networking, messaging, security, ai).'},
                'kind': {'type': 'string', 'enum': ['presets', 'logos', 'icons', 'all'], 'default': 'all', 'description': 'Catalog scope.'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200, 'default': 25, 'description': 'Max results per category.'},
            },
        },
    },
    {
        'name': 'import_source',
        'description': 'Convert Mermaid/Compose/SQL/K8s/GHA/Prisma/OpenAPI/Terraform/CloudFormation/OTel/Excalidraw/Draw.io/DOT/DBML to spec JSON.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'source': {'type': 'string', 'description': 'Raw source text to import.'},
                'format': {'type': 'string', 'enum': list(VI.SUPPORTED_FORMATS), 'default': 'auto', 'description': 'Source format or "auto".'},
                'title': {'type': 'string', 'description': 'Optional diagram title.'},
                'filename': {'type': 'string', 'description': 'Optional filename hint for auto-detect.'},
            },
            'required': ['source'],
        },
    },
    {
        'name': 'render_diagram',
        'description': 'Compile and render a spec to .excalidraw, tokenized .svg, and Light/Dark PNGs (or fast dry_run).',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'spec': {'description': 'Spec JSON object or string.', 'oneOf': [{'type': 'object'}, {'type': 'string'}]},
                'out_dir': {'type': 'string', 'description': 'Output directory (default: a new temp dir).'},
                'name': {'type': 'string', 'default': 'figure', 'description': 'Output filename stem.'},
                'style': {'type': 'string', 'enum': list(STYLES), 'description': 'Visual style override.'},
                'palette': {'description': 'Palette name (13 WCAG palettes) or custom object.', 'oneOf': [{'type': 'string'}, {'type': 'object'}]},
                'color_mode': {'type': 'string', 'enum': list(VS.VALID_COLOR_MODES), 'description': 'Semantic coloring mode.'},
                'canvas_bg': {'type': 'string', 'enum': list(VS.VALID_CANVAS_BGS), 'description': 'Canvas background pattern.'},
                'variant': {'type': 'string', 'enum': list(VS.VALID_VARIANTS), 'description': 'Default node display variant.'},
                'surface': {'type': 'string', 'enum': list(VS.VALID_SURFACES), 'description': 'Surface material.'},
                'elevation': {'type': 'integer', 'minimum': 0, 'maximum': 3, 'description': 'SVG elevation depth (0..3).'},
                'font_preset': {'type': 'string', 'enum': list(VS.VALID_FONT_PRESETS), 'description': 'Typography preset.'},
                'scale': {'type': 'number', 'minimum': 0.5, 'maximum': 4.0, 'default': 1.0, 'description': 'PNG DPR scale.'},
                'svg_only': {'type': 'boolean', 'default': False, 'description': 'Emit .svg + .excalidraw only.'},
                'standalone': {'type': 'boolean', 'default': False, 'description': 'Inline scoped light/dark CSS tokens in SVG.'},
                'standalone_svg': {'type': 'boolean', 'default': False, 'description': 'Alias for standalone.'},
                'lang': {'type': 'string', 'description': 'Localization code (inline specs also need "labels").'},
                'labels': {'type': 'object', 'additionalProperties': {'type': 'string'}, 'description': 'Source-to-localized label map.'},
                'animate': {
                    'description': 'CSS animation mode (flow, pulse, steps, packets, or true).',
                    'oneOf': [{'type': 'string', 'enum': ['flow', 'pulse', 'steps', 'packets']}, {'type': 'boolean'}],
                },
                'dry_run': {'type': 'boolean', 'default': False, 'description': 'Validate + static lint without Chromium.'},
                'strict': {'type': 'boolean', 'default': False, 'description': 'Fail on warnings or unknown keys.'},
                'aws_check': {'type': 'boolean', 'default': False, 'description': 'AWS Well-Architected checks.'},
                'include_svg': {'type': 'boolean', 'default': False, 'description': 'Also return the SVG text (large; its path is in "outputs").'},
                'use_daemon': {'type': 'boolean', 'default': True, 'description': 'Use warm ve_daemon (falls back directly; VE_MCP_NO_DAEMON=1 disables).'},
                'include_images': {'type': 'boolean', 'default': False, 'description': 'Attach Light/Dark PNGs as MCP image blocks.'},
                'image_themes': {'type': 'array', 'items': {'type': 'string', 'enum': ['light', 'dark']}, 'default': ['light', 'dark'], 'description': 'Themes to attach.'},
                'max_image_bytes': {'type': 'integer', 'minimum': 1, 'maximum': MAX_IMAGE_BYTES_CAP, 'default': DEFAULT_MAX_IMAGE_BYTES, 'description': 'Max bytes per image block.'},
                'audit_visual': {'type': 'boolean', 'default': False, 'description': 'Run pixel-level Visual QA on rendered PNGs.'},
                'compact': {'type': 'boolean', 'default': False, 'description': 'Omit empty fields for minimal token output.'},
            },
            'required': ['spec'],
        },
    },
    {
        'name': 'autofix_spec',
        'description': 'Iteratively auto-repair geometric lint warnings (overlaps, tight boxes, crossings, colliding labels) without Chromium. Returns "spec" only if it changed.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'spec': {'description': 'Spec JSON object or string.', 'oneOf': [{'type': 'object'}, {'type': 'string'}]},
                'max_rounds': {'type': 'integer', 'minimum': 1, 'maximum': 10, 'default': 4, 'description': 'Max repair rounds.'},
                'aggressive': {'type': 'boolean', 'default': False, 'description': 'Allow larger node nudges.'},
            },
            'required': ['spec'],
        },
    },
    {
        'name': 'diff_diagrams',
        'description': 'Diff two architectures (spec JSON or any supported source format) into a color-coded diff spec, summary, and Markdown report.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'old_spec': {'description': 'Baseline spec JSON/string.', 'oneOf': [{'type': 'object'}, {'type': 'string'}]},
                'old_source': {'type': 'string', 'description': 'Baseline source text.'},
                'new_spec': {'description': 'Updated spec JSON/string.', 'oneOf': [{'type': 'object'}, {'type': 'string'}]},
                'new_source': {'type': 'string', 'description': 'Updated source text.'},
                'format': {'type': 'string', 'enum': ['auto', 'json', *[f for f in VI.SUPPORTED_FORMATS if f != 'auto']], 'default': 'auto', 'description': 'Source format override.'},
                'hide_unchanged': {'type': 'boolean', 'default': False, 'description': 'Hide unchanged non-neighbor nodes.'},
                'title': {'type': 'string', 'description': 'Optional diff title.'},
            },
        },
    },
    {
        'name': 'scan_repository',
        'description': 'Scan a local repo (pure Python) into a validated Living Architecture Pack (overview, module-deps, erd, ci-cd, infra, api) + ARCHITECTURE.md.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'repo_dir': {'type': 'string', 'description': 'Local repo path within allowed scan roots.'},
                'max_modules': {'type': 'integer', 'minimum': 2, 'maximum': 40, 'default': 14, 'description': 'Max module-deps nodes.'},
                'include_diagrams': {'type': 'array', 'items': {'type': 'string', 'enum': list(VSCAN.VALID_DIAGRAM_SLUGS)}, 'description': 'Subset of diagram slugs.'},
                'include_specs': {'type': 'boolean', 'default': True, 'description': 'Include generated spec JSON objects.'},
            },
            'required': ['repo_dir'],
        },
    },
    {
        'name': 'audit_visual',
        'description': 'Run pure-Python pixel-level Visual QA (clipping, whitespace, balance, WCAG 2.1 contrast, 0-100 score) on 1 PNG or Light/Dark pair.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'light_png': {'type': 'string', 'description': 'Path to PNG (or Light PNG in pair).'},
                'dark_png': {'type': 'string', 'description': 'Optional Dark PNG path.'},
            },
            'required': ['light_png'],
        },
    },
    {
        'name': 'get_template',
        'description': 'List or fetch built-in templates from examples/*.json by stem, filename, or keyword.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'name': {'type': 'string', 'description': 'Template stem, prefix, or keyword. Omit to list all.'},
                'list_only': {'type': 'boolean', 'default': False, 'description': 'Return index only.'},
            },
        },
    },
    {
        'name': 'polish_and_render',
        'description': 'Single-shot agent pipeline: validate -> autofix (returns "spec" only if it changed) -> warm render -> Light/Dark Visual QA -> inline PNG blocks.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'spec': {'description': 'Spec JSON object or string.', 'oneOf': [{'type': 'object'}, {'type': 'string'}]},
                'spec_path': {'type': 'string', 'description': 'Local spec .json path (alternative to inline spec).'},
                'name': {'type': 'string', 'default': 'diagram', 'description': 'Output filename stem.'},
                'out_dir': {'type': 'string', 'description': 'Output directory (default: a new temp dir).'},
                'max_iters': {'type': 'integer', 'minimum': 1, 'maximum': 5, 'default': 3, 'description': 'Max autofix rounds (1..5).'},
                'aggressive': {'type': 'boolean', 'default': False, 'description': 'Allow larger autofix nudges.'},
                'style': {'type': 'string', 'enum': list(STYLES), 'description': 'Visual style override.'},
                'palette': {'description': 'Palette name or custom object.', 'oneOf': [{'type': 'string'}, {'type': 'object'}]},
                'color_mode': {'type': 'string', 'enum': list(VS.VALID_COLOR_MODES), 'description': 'Semantic coloring mode.'},
                'canvas_bg': {'type': 'string', 'enum': list(VS.VALID_CANVAS_BGS), 'description': 'Canvas background pattern.'},
                'variant': {'type': 'string', 'enum': list(VS.VALID_VARIANTS), 'description': 'Default node display variant.'},
                'surface': {'type': 'string', 'enum': list(VS.VALID_SURFACES), 'description': 'Surface material.'},
                'elevation': {'type': 'integer', 'minimum': 0, 'maximum': 3, 'description': 'SVG elevation depth (0..3).'},
                'font_preset': {'type': 'string', 'enum': list(VS.VALID_FONT_PRESETS), 'description': 'Typography preset.'},
                'scale': {'type': 'number', 'minimum': 0.5, 'maximum': 4.0, 'default': 1.0, 'description': 'PNG DPR scale.'},
                'lang': {'type': 'string', 'description': 'Localization code.'},
                'labels': {'type': 'object', 'additionalProperties': {'type': 'string'}, 'description': 'Label translation map.'},
                'use_daemon': {'type': 'boolean', 'default': True, 'description': 'Use warm ve_daemon.'},
                'audit_visual': {'type': 'boolean', 'default': True, 'description': 'Run Light/Dark Visual QA.'},
                'min_visual_score': {'type': 'integer', 'minimum': 0, 'maximum': 100, 'default': 85, 'description': 'Minimum Visual QA score.'},
                'include_images': {'type': 'boolean', 'default': True, 'description': 'Attach Light/Dark PNG image blocks.'},
                'image_themes': {'type': 'array', 'items': {'type': 'string', 'enum': ['light', 'dark']}, 'default': ['light', 'dark'], 'description': 'Themes to attach.'},
                'max_image_bytes': {'type': 'integer', 'minimum': 1, 'maximum': MAX_IMAGE_BYTES_CAP, 'default': DEFAULT_MAX_IMAGE_BYTES, 'description': 'Max bytes per image block.'},
                'include_svg': {'type': 'boolean', 'default': False, 'description': 'Include raw SVG in JSON summary.'},
                'compact': {'type': 'boolean', 'default': False, 'description': 'Omit empty fields for minimal token output.'},
            },
        },
    },
]

_TOOL_NAMES = {t['name'] for t in TOOLS}

# ───────────────────────── MCP Resources & Prompts Metadata ─────────────────────────
RESOURCES: list[dict] = [
    {
        'uri': 've://templates',
        'name': 'Diagram Templates Index',
        'description': 'Dynamic index of all built-in Excalidraw figure templates in examples/*.json.',
        'mimeType': 'application/json',
    },
    {
        'uri': 've://strategies',
        'name': 'Visual Strategies Guide',
        'description': 'Guide to the 13 visual strategies and figure-selection patterns for planning Excalidraw figures.',
        'mimeType': 'text/markdown',
    },
    {
        'uri': 've://schema',
        'name': 'Figure Spec JSON Schema',
        'description': 'Authoritative JSON Schema (assets/spec.schema.json) for Excalidraw figure specs.',
        'mimeType': 'application/schema+json',
    },
    {
        'uri': 've://cheatsheet',
        'name': 'Authoring Cheat Sheet',
        'description': 'Concise Excalidraw authoring workflow, template matrix, and 9-line pre-render checklist from SKILL.md.',
        'mimeType': 'text/markdown',
    },
]

RESOURCE_TEMPLATES: list[dict] = [
    {
        'uriTemplate': 've://templates/{stem}',
        'name': 'Diagram Template Spec',
        'description': 'Full Excalidraw spec JSON for a built-in example template by stem (e.g. ve://templates/31-cloud-vpc-zones).',
        'mimeType': 'application/json',
    },
]

PROMPTS: list[dict] = [
    {
        'name': 'draw-figure',
        'description': (
            'Plan, author, self-heal, and render a publication-grade Excalidraw figure '
            'from a topic or technical description using semantic presets and Visual QA.'
        ),
        'arguments': [
            {
                'name': 'topic',
                'description': 'Topic, system, protocol, workflow, or concept to visualize.',
                'required': True,
            },
            {
                'name': 'style',
                'description': f"Optional visual style: {', '.join(STYLES)}.",
                'required': False,
            },
            {
                'name': 'layout',
                'description': 'Optional layout engine hint: dag-auto, dag-lr, or dag-tb.',
                'required': False,
            },
        ],
    },
    {
        'name': 'fresh-eyes-review',
        'description': (
            'Run a fresh-eyes visual and structural critique of an Excalidraw diagram spec '
            'and its rendered Light/Dark PNGs to catch overlaps, clipping, weak contrast, or missing facts.'
        ),
        'arguments': [
            {
                'name': 'topic',
                'description': 'Optional diagram subject or reader goal to evaluate against.',
                'required': False,
            },
            {
                'name': 'spec_path',
                'description': 'Optional path to the diagram spec JSON file to review.',
                'required': False,
            },
        ],
    },
    {
        'name': 'architecture-diff',
        'description': (
            'Compare two architecture states (specs or source files) into a color-coded diff diagram, '
            'Markdown summary, and Light/Dark visual verification.'
        ),
        'arguments': [
            {
                'name': 'base_ref',
                'description': 'Optional baseline git ref, branch, tag, or version label (e.g. main, v1.0).',
                'required': False,
            },
            {
                'name': 'head_ref',
                'description': 'Optional target git ref, branch, or working-tree label (e.g. HEAD, feat/cache).',
                'required': False,
            },
            {
                'name': 'source_path',
                'description': 'Optional path to the architecture file (spec JSON, Mermaid, Compose, SQL, K8s, Terraform, OpenAPI, Prisma).',
                'required': False,
            },
        ],
    },
]

_PROMPT_NAMES = {p['name'] for p in PROMPTS}


# ───────────────────────── Tool Implementations ─────────────────────────
def _parse_spec_arg(raw_spec) -> dict:
    if isinstance(raw_spec, dict):
        return raw_spec
    if isinstance(raw_spec, str):
        try:
            obj = json.loads(raw_spec)
        except json.JSONDecodeError as exc:
            raise ValueError(f'spec is not valid JSON: {exc}') from exc
        if not isinstance(obj, dict):
            raise ValueError('spec JSON must be an object')
        return obj
    raise ValueError(f'spec must be a JSON object or string, got {type(raw_spec).__name__}')


def _tool_validate_spec(args: dict) -> tuple[dict, bool]:
    if 'spec' not in args:
        return {'ok': False, 'errors': ['missing required argument: spec'], 'warnings': []}, True
    try:
        spec_dict = _parse_spec_arg(args['spec'])
        _guard_mcp_in_memory_spec(spec_dict)
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)], 'warnings': []}, True

    strict = bool(args.get('strict', False))
    aws_check = bool(args.get('aws_check', False))
    schema_errs, schema_warns = VS.validate_spec(spec_dict, _vc, strict_keys=strict)
    if schema_errs:
        return {
            'ok': False,
            'elements': 0,
            'errors': schema_errs,
            'warnings': schema_warns,
        }, False

    try:
        ctx = RenderContext.from_spec(
            spec_dict,
            cli_flags={'--aws-check': True} if aws_check else None,
        )
        built = build_spec(spec_dict, ctx=ctx, strict=strict, validate=False)
        sk, raw, hinh, lint_arrows, goc = built['precomputed']
        conv = _vl._synth_conv(sk, raw)
        cung, nhac = _vl.soat(
            conv, hinh, lint_arrows, goc, sk, built['strategy'], spec_raw=built['elements'], ctx=ctx
        )
        size_errs, size_warns = _vl.soat_kich_thuoc(conv, ctx)
    except Loi as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {
            'ok': False,
            'elements': 0,
            'errors': [msg],
            'warnings': schema_warns,
        }, False

    cung = cung + size_errs
    warns = list(built['warnings']) + list(nhac) + size_warns
    ok = (not cung and not warns) if strict else (not cung)
    res = {
        'ok': ok,
        'elements': len(sk) + len(raw),
        'style': ctx.style,
        'palette': (ctx.palette or {}).get('name', 'default'),
        'errors': cung,
        'warnings': warns,
    }
    if args.get('compact'):
        res = {k: v for k, v in res.items() if v not in ([], {}, None, '')}
        res['ok'] = ok
    return res, False


def _score_match(query_l: str, primary: str, extras: list[str]) -> int:
    """Return relevance score (higher is better; 0 means no match)."""
    if not query_l:
        return 1
    p = primary.lower()
    if p == query_l:
        return 100
    if p.startswith(query_l):
        return 80
    if query_l in p:
        return 60
    for ex in extras:
        ex_l = ex.lower()
        if ex_l == query_l:
            return 90
        if ex_l.startswith(query_l):
            return 70
        if query_l in ex_l:
            return 45
    # Multi-word query: match if every token matches somewhere
    q_toks = [t for t in query_l.split() if t]
    if len(q_toks) > 1:
        hay = ' '.join([p] + [e.lower() for e in extras])
        if all(t in hay for t in q_toks):
            return 50
    return 0


def _tool_search_presets(args: dict) -> tuple[dict, bool]:
    query = str(args.get('query') or '').strip()
    q_low = query.lower()
    domain_filter = str(args.get('domain') or '').strip().lower()
    provider_filter = str(args.get('provider') or '').strip().lower()
    category_filter = str(args.get('category') or '').strip().lower()
    kind = str(args.get('kind') or 'all').strip().lower()
    if kind not in ('presets', 'logos', 'icons', 'all'):
        return {'ok': False, 'errors': [f"invalid kind '{kind}' (use: presets logos icons all)"]}, True
    if provider_filter and provider_filter not in ('aws', 'gcp', 'azure', 'k8s', 'oss'):
        return {'ok': False, 'errors': [f"invalid provider '{provider_filter}' (use: aws gcp azure k8s oss)"]}, True
    try:
        limit = max(1, min(200, int(args.get('limit', 25))))
    except (TypeError, ValueError):
        return {'ok': False, 'errors': ['limit must be an integer']}, True

    # Reverse alias index: canonical preset -> list of aliases
    aliases_by_preset: dict[str, list[str]] = {}
    for alias, canon in VC.PRESET_ALIASES.items():
        aliases_by_preset.setdefault(canon, []).append(alias)

    # Family summary (semantic shape families)
    family_map: dict[str, dict] = {}
    all_domains: set[str] = set()
    for pkey, (fam, dw, dh, label, props, dom) in VC.PRESETS.items():
        all_domains.add(dom)
        finfo = family_map.setdefault(fam, {'family': fam, 'count': 0, 'domains': set(), 'samples': []})
        finfo['count'] += 1
        finfo['domains'].add(dom)
        if len(finfo['samples']) < 6:
            finfo['samples'].append(pkey)

    families_matched = []
    for fam, finfo in sorted(family_map.items()):
        dom_list = sorted(finfo['domains'])
        if domain_filter and not any(domain_filter in d.lower() for d in dom_list):
            continue
        sc = _score_match(q_low, fam, dom_list + finfo['samples'])
        if sc > 0:
            families_matched.append((sc, fam, {
                'family': fam,
                'count': finfo['count'],
                'domains': dom_list,
                'samples': finfo['samples'],
            }))
    families_matched.sort(key=lambda it: (-it[0], it[1]))

    logos_db = VC._nap_logos()
    logos_icons = logos_db.get('icons', {})
    logos_aliases = logos_db.get('aliases', {})
    vec_icons = _vc._nap_icon()

    presets_out = []
    if kind in ('presets', 'all'):
        scored_p = []
        for pkey, (fam, dw, dh, label, props, dom) in VC.PRESETS.items():
            p_prov, p_cat, p_col = VC.preset_meta(pkey) or ('', '', '')
            if domain_filter and domain_filter not in dom.lower():
                continue
            if provider_filter and p_prov.lower() != provider_filter:
                continue
            if category_filter and category_filter not in p_cat.lower():
                continue
            al = sorted(aliases_by_preset.get(pkey, ()))
            extras = [label, fam, dom, p_prov, p_cat, str(props.get('kind', '')), str(props.get('icon', ''))] + al
            sc = _score_match(q_low, pkey, extras)
            if sc > 0:
                entry = {
                    'preset': pkey,
                    'family': fam,
                    'kind': props.get('kind'),
                    'label': label,
                    'domain': dom,
                    'provider': p_prov or None,
                    'category': p_cat or None,
                    'defaultColor': p_col or (_vc._CLOUD_CATEGORY_COLORS.get(p_cat, 'l4') if p_cat else None),
                    'icon': props.get('icon'),
                    'defaultSize': [dw, dh],
                }
                if al:
                    entry['aliases'] = al
                scored_p.append((sc, pkey, entry))
        scored_p.sort(key=lambda it: (-it[0], it[1]))
        presets_out = [it[2] for it in scored_p[:limit]]

    logos_out = []
    if kind in ('logos', 'all'):
        logo_al_rev: dict[str, list[str]] = {}
        for a, c in logos_aliases.items():
            logo_al_rev.setdefault(c, []).append(a)
        scored_l = []
        for lkey, linfo in logos_icons.items():
            al = sorted(logo_al_rev.get(lkey, ()))
            extras = [str(linfo.get('src', ''))] + al
            sc = _score_match(q_low, lkey, extras)
            if sc > 0:
                item = {'logo': lkey, 'source': linfo.get('src', '')}
                if al:
                    item['aliases'] = al
                scored_l.append((sc, lkey, item))
        scored_l.sort(key=lambda it: (-it[0], it[1]))
        logos_out = [it[2] for it in scored_l[:limit]]

    icons_out = []
    if kind in ('icons', 'all'):
        scored_i = []
        for ikey, iinfo in vec_icons.items():
            sc = _score_match(q_low, ikey, [str(iinfo.get('src', ''))])
            if sc > 0:
                scored_i.append((sc, ikey, {'icon': ikey, 'source': iinfo.get('src', '')}))
        scored_i.sort(key=lambda it: (-it[0], it[1]))
        icons_out = [it[2] for it in scored_i[:limit]]

    result = {
        'ok': True,
        'query': query,
        'kind': kind,
        'counts': {
            'totalPresets': len(VC.PRESETS),
            'totalAliases': len(VC.PRESET_ALIASES),
            'totalLogos': len(logos_icons),
            'totalIcons': len(vec_icons),
            'totalFamilies': len(family_map),
            'domains': sorted(all_domains),
        },
        'families': [it[2] for it in families_matched[:limit]],
        'presets': presets_out,
        'logos': logos_out,
        'icons': icons_out,
    }
    return result, False


def _tool_import_source(args: dict) -> tuple[dict, bool]:
    source = args.get('source')
    if not isinstance(source, str) or not source.strip():
        return {'ok': False, 'errors': ['missing required non-empty string argument: source']}, True
    fmt = str(args.get('format') or 'auto').strip().lower()
    title = args.get('title')
    filename = args.get('filename')
    try:
        detected = VI.detect_format(source, filename=filename) if fmt == 'auto' else fmt
        spec = VI.import_source(fmt, source, filename=filename, title=title)
    except Loi as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {'ok': False, 'errors': [msg]}, True
    except Exception as exc:
        return {'ok': False, 'errors': [f'{type(exc).__name__}: {exc}']}, True

    errs, warns = VS.validate_spec(spec, _vc, strict_keys=True)
    return {
        'ok': not errs,
        'format': detected,
        'spec': spec,
        'errors': errs,
        'warnings': warns,
    }, bool(errs)


def _mcp_allowed_roots_from_env(env_var: str) -> tuple[list[pathlib.Path], list[pathlib.Path]]:
    """Return `(resolved_roots, raw_roots)` permitted by `env_var` (or safe workspace/temp defaults)."""
    env_roots = os.environ.get(env_var, '').strip()
    raw_candidates: list[pathlib.Path] = []
    if env_roots:
        for entry in env_roots.split(os.pathsep):
            s = entry.strip()
            if s:
                raw_candidates.append(pathlib.Path(os.path.abspath(os.path.expanduser(s))))
    else:
        raw_candidates.append(pathlib.Path(os.path.abspath(str(pathlib.Path.cwd()))))
        raw_candidates.append(pathlib.Path(os.path.abspath(tempfile.gettempdir())))
        if os.name != 'nt':
            raw_candidates.append(pathlib.Path('/tmp'))
        raw_candidates.append(pathlib.Path(os.path.abspath(str(_vc.ROOT))))

    resolved_roots: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()
    for cand in raw_candidates:
        try:
            r = cand.resolve()
        except OSError:
            continue
        if r not in seen:
            seen.add(r)
            resolved_roots.append(r)
    return resolved_roots, raw_candidates


def _mcp_allowed_out_roots() -> tuple[list[pathlib.Path], list[pathlib.Path]]:
    """Return `(resolved_roots, raw_roots)` permitted for MCP `render_diagram` `out_dir` and `audit_visual`."""
    return _mcp_allowed_roots_from_env('VE_MCP_ALLOWED_OUT_ROOTS')


def _mcp_allowed_scan_roots() -> tuple[list[pathlib.Path], list[pathlib.Path]]:
    """Return `(resolved_roots, raw_roots)` permitted for MCP `scan_repository` `repo_dir`."""
    return _mcp_allowed_roots_from_env('VE_MCP_ALLOWED_SCAN_ROOTS')


def _mcp_sensitive_home_prefixes() -> list[pathlib.Path]:
    """Return sensitive credential/key subdirectories under the current user's home directory."""
    out: list[pathlib.Path] = []
    try:
        home = pathlib.Path.home().resolve()
    except (RuntimeError, OSError):
        return out
    for rel in ('.ssh', '.gnupg', '.aws', '.kube', '.docker', '.azure', '.config/gcloud'):
        cand = home / rel
        try:
            out.append(cand.resolve())
        except OSError:
            out.append(cand)
    return out


def _is_ancestor_or_equal(cand: pathlib.Path, roots: list[pathlib.Path]) -> bool:
    for r in roots:
        if r == cand or r.is_relative_to(cand):
            return True
    return False


def _validate_mcp_palette(raw_pal) -> str | dict | None:
    """Validate `render_diagram` `palette` arg: allow None, built-in name, or inline dict only."""
    if raw_pal is None:
        return None
    if isinstance(raw_pal, dict):
        return raw_pal
    if isinstance(raw_pal, str):
        if '\x00' in raw_pal:
            raise ValueError('palette contains NUL byte')
        s = raw_pal.strip()
        if not s:
            return None
        if s not in VS.PALETTES:
            raise ValueError(
                f"unknown built-in palette '{raw_pal}'; external palette file paths are not allowed over MCP "
                f"(use one of: {' '.join(VS.PALETTES)}, or pass an inline palette object)"
            )
        return s
    raise ValueError('palette must be a built-in palette name or inline object')


def _resolve_mcp_no_symlinks(
    raw_abs: pathlib.Path,
    raw_roots: list[pathlib.Path],
    *,
    label: str,
    allow_os_root_leaf: bool = False,
) -> pathlib.Path:
    """Validate `raw_abs` via `ve_fs_guard.validate_no_symlink_path()`, exempting exact allowed OS root aliases."""
    norm_abs = pathlib.Path(os.path.abspath(str(raw_abs)))
    if (
        allow_os_root_leaf
        and '..' not in raw_abs.parts
        and norm_abs in FSG.os_root_symlink_aliases()
        and _is_ancestor_or_equal(norm_abs, raw_roots)
    ):
        return FSG.validate_no_symlink_path(norm_abs.resolve(), label=label)
    return FSG.validate_no_symlink_path(raw_abs, label=label)


def _validate_mcp_out_dir(raw_out_dir) -> pathlib.Path:
    """Validate and confine MCP `render_diagram` `out_dir` against system paths, symlinks, and escape."""
    if not isinstance(raw_out_dir, str) or not raw_out_dir.strip():
        raise ValueError('out_dir must be a non-empty string path')
    if '\x00' in raw_out_dir:
        raise ValueError('out_dir contains NUL byte')
    if _MCP_WIN_FORBIDDEN_RE.match(raw_out_dir.strip()):
        raise ValueError(f'refusing to write outputs inside restricted system directory: {raw_out_dir}')

    expanded = pathlib.Path(raw_out_dir).expanduser()
    raw_abs = expanded if expanded.is_absolute() else (pathlib.Path.cwd() / expanded)

    resolved_roots, raw_roots = _mcp_allowed_out_roots()
    if not resolved_roots:
        raise ValueError('VE_MCP_ALLOWED_OUT_ROOTS contains no valid directories')

    resolved = _resolve_mcp_no_symlinks(raw_abs, raw_roots, label='out_dir', allow_os_root_leaf=True)
    if resolved == pathlib.Path('/') or (resolved.drive and resolved == pathlib.Path(resolved.anchor)):
        raise ValueError('refusing to write outputs to filesystem root')

    # Allow OS user temp dir (e.g. macOS `/private/var/folders/.../T`) while blocking all other `/var` paths
    temp_root = pathlib.Path(tempfile.gettempdir()).resolve()
    in_system_temp = (
        temp_root not in (pathlib.Path('/var'), pathlib.Path('/private/var'))
        and (resolved == temp_root or resolved.is_relative_to(temp_root))
    )
    for forbidden in _MCP_FORBIDDEN_OUT_PREFIXES:
        if resolved == forbidden or resolved.is_relative_to(forbidden):
            if forbidden in (pathlib.Path('/var'), pathlib.Path('/private/var')) and in_system_temp:
                continue
            raise ValueError(f'refusing to write outputs inside restricted system directory: {resolved}')

    if FSG.is_blocked_default_out_dir(resolved) or FSG.is_sensitive_home_path(resolved):
        raise ValueError(f'refusing to write outputs inside restricted or sensitive directory: {resolved}')

    if not any(resolved == root or resolved.is_relative_to(root) for root in resolved_roots):
        raise ValueError(f'out_dir {resolved} is outside allowed MCP output roots')

    if resolved.exists() and not resolved.is_dir():
        raise ValueError(f'out_dir exists and is not a directory: {resolved}')
    return resolved


def _validate_mcp_scan_dir(raw_repo_dir) -> pathlib.Path:
    """Validate and confine MCP `scan_repository` `repo_dir` against system paths, secrets, symlinks, and escape."""
    if not isinstance(raw_repo_dir, str) or not raw_repo_dir.strip():
        raise ValueError('repo_dir must be a non-empty string path')
    if '\x00' in raw_repo_dir:
        raise ValueError('repo_dir contains NUL byte')
    if _MCP_WIN_FORBIDDEN_RE.match(raw_repo_dir.strip()):
        raise ValueError(f'refusing to scan restricted system directory: {raw_repo_dir}')

    expanded = pathlib.Path(raw_repo_dir).expanduser()
    raw_abs = expanded if expanded.is_absolute() else (pathlib.Path.cwd() / expanded)

    resolved_roots, raw_roots = _mcp_allowed_scan_roots()
    if not resolved_roots:
        raise ValueError('VE_MCP_ALLOWED_SCAN_ROOTS contains no valid directories')

    resolved = _resolve_mcp_no_symlinks(raw_abs, raw_roots, label='repo_dir', allow_os_root_leaf=True)
    try:
        st_res = os.lstat(resolved)
    except FileNotFoundError as exc:
        raise ValueError(f'repo_dir does not exist: {raw_repo_dir}') from exc
    except OSError as exc:
        raise ValueError(f'invalid repo_dir {raw_repo_dir!r}: {exc}') from exc
    if stat.S_ISLNK(st_res.st_mode):
        raise ValueError(f'refusing to scan symlink repo_dir: {raw_repo_dir}')
    if not stat.S_ISDIR(st_res.st_mode):
        raise ValueError(f'repo_dir is not a directory: {raw_repo_dir}')

    if resolved == pathlib.Path('/') or (resolved.drive and resolved == pathlib.Path(resolved.anchor)):
        raise ValueError('refusing to scan filesystem root')

    temp_root = pathlib.Path(tempfile.gettempdir()).resolve()
    in_system_temp = (
        temp_root not in (pathlib.Path('/var'), pathlib.Path('/private/var'))
        and (resolved == temp_root or resolved.is_relative_to(temp_root))
    )
    for forbidden in _MCP_FORBIDDEN_OUT_PREFIXES:
        if resolved == forbidden or resolved.is_relative_to(forbidden):
            if forbidden in (pathlib.Path('/var'), pathlib.Path('/private/var')) and in_system_temp:
                continue
            raise ValueError(f'refusing to scan restricted system directory: {resolved}')

    try:
        home_resolved = pathlib.Path.home().resolve()
    except (RuntimeError, OSError):
        home_resolved = None
    if home_resolved is not None and (resolved == home_resolved or home_resolved.is_relative_to(resolved)):
        raise ValueError(f'refusing to scan home directory or ancestor: {resolved}')

    for secret_dir in _mcp_sensitive_home_prefixes():
        if resolved == secret_dir or resolved.is_relative_to(secret_dir) or secret_dir.is_relative_to(resolved):
            raise ValueError(f'refusing to scan restricted credential directory or ancestor: {resolved}')

    if not any(resolved == root or resolved.is_relative_to(root) for root in resolved_roots):
        raise ValueError(f'repo_dir {resolved} is outside allowed MCP scan roots')

    if not resolved.is_dir():
        raise ValueError(f'repo_dir is not a directory: {resolved}')
    return resolved


def _validate_mcp_png_path(raw_png_path, *, label: str = 'light_png') -> pathlib.Path:
    """Validate and confine MCP `audit_visual` PNG file paths against non-PNGs, symlinks, and root escape."""
    if not isinstance(raw_png_path, str) or not raw_png_path.strip():
        raise ValueError(f'{label} must be a non-empty string path')
    if '\x00' in raw_png_path:
        raise ValueError(f'{label} contains NUL byte')
    if _MCP_WIN_FORBIDDEN_RE.match(raw_png_path.strip()):
        raise ValueError(f'refusing to read restricted system path for {label}: {raw_png_path}')
    if pathlib.Path(raw_png_path.strip()).suffix.lower() != '.png':
        raise ValueError(f'{label} must have a .png file extension: {raw_png_path}')

    expanded = pathlib.Path(raw_png_path).expanduser()
    raw_abs = expanded if expanded.is_absolute() else (pathlib.Path.cwd() / expanded)

    resolved = FSG.validate_no_symlink_path(raw_abs, label=label)
    try:
        st_res = os.lstat(resolved)
    except FileNotFoundError as exc:
        raise ValueError(f'{label} does not exist: {raw_png_path}') from exc
    except OSError as exc:
        raise ValueError(f'invalid {label} {raw_png_path!r}: {exc}') from exc
    if stat.S_ISLNK(st_res.st_mode):
        raise ValueError(f'refusing to read symlink {label}: {raw_png_path}')
    if not stat.S_ISREG(st_res.st_mode):
        raise ValueError(f'{label} is not a regular file: {raw_png_path}')

    if resolved.suffix.lower() != '.png':
        raise ValueError(f'{label} must resolve to a .png file: {resolved}')

    temp_root = pathlib.Path(tempfile.gettempdir()).resolve()
    in_system_temp = (
        temp_root not in (pathlib.Path('/var'), pathlib.Path('/private/var'))
        and (resolved == temp_root or resolved.is_relative_to(temp_root))
    )
    for forbidden in _MCP_FORBIDDEN_OUT_PREFIXES:
        if resolved == forbidden or resolved.is_relative_to(forbidden):
            if forbidden in (pathlib.Path('/var'), pathlib.Path('/private/var')) and in_system_temp:
                continue
            raise ValueError(f'refusing to read restricted system path for {label}: {resolved}')

    if FSG.is_sensitive_home_path(resolved):
        raise ValueError(f'refusing to read restricted system or credential path for {label}: {resolved}')

    for secret_dir in _mcp_sensitive_home_prefixes():
        if resolved == secret_dir or resolved.is_relative_to(secret_dir):
            raise ValueError(f'refusing to read restricted credential path for {label}: {resolved}')

    resolved_roots, _raw_roots = _mcp_allowed_out_roots()
    if not resolved_roots:
        raise ValueError('VE_MCP_ALLOWED_OUT_ROOTS contains no valid directories')
    if not any(resolved == root or resolved.is_relative_to(root) for root in resolved_roots):
        raise ValueError(f'{label} {resolved} is outside allowed MCP roots')

    if not resolved.is_file():
        raise ValueError(f'{label} does not exist as a regular file: {resolved}')
    return resolved


def _parse_safe_name(raw_name, *, default: str = 'figure') -> str:
    """Validate a single-segment safe output filename stem without path traversal."""
    if raw_name is None:
        name = default
    elif not isinstance(raw_name, str):
        raise ValueError('name must be a string')
    else:
        name = raw_name.strip() or default
    if (
        '\x00' in name
        or '/' in name
        or '\\' in name
        or '..' in name
        or pathlib.Path(name).name != name
        or not _SAFE_NAME_RE.fullmatch(name)
    ):
        raise ValueError(
            f"invalid name '{name}': must match [A-Za-z0-9][A-Za-z0-9._-]* "
            f"without '/', '\\\\', '..', or NUL"
        )
    return name


def _parse_lang_arg(raw_lang) -> str | None:
    """Validate optional localization language code."""
    if raw_lang is None:
        return None
    if not isinstance(raw_lang, str) or '\x00' in raw_lang:
        raise ValueError('lang must be a string')
    s = raw_lang.strip()
    if not s:
        return None
    if not _LANG_RE.fullmatch(s):
        raise ValueError(f'invalid lang {raw_lang!r}: must match ^[A-Za-z0-9_-]{{1,24}}$')
    return s


def _parse_labels_arg(raw_labels) -> dict[str, str] | None:
    """Validate optional localization `labels` dictionary mapping source strings to translated strings."""
    if raw_labels is None:
        return None
    if not isinstance(raw_labels, dict):
        raise ValueError('labels must be a JSON object mapping label keys to translated strings')
    cleaned: dict[str, str] = {}
    for k, v in raw_labels.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise ValueError('labels must map string keys to string values')
        if '\x00' in k or '\x00' in v:
            raise ValueError('labels entries must not contain NUL bytes')
        cleaned[k] = v
    return cleaned


def _load_confined_sibling_labels(spec_path: pathlib.Path, lang: str) -> dict[str, str]:
    """Safely load sibling `<stem>.<lang>.labels.json` confined to `spec_path.parent`."""
    labels_name = f'{spec_path.stem}.{lang}.labels.json'
    labels_path = FSG.resolve_confined_path(
        labels_name,
        base_dir=spec_path.parent,
        root_dir=spec_path.parent,
        label='labels file',
    )
    if FSG.is_sensitive_home_path(labels_path):
        raise ValueError(f'refusing to read restricted system or credential path for labels file: {labels_path}')
    try:
        raw_bytes = FSG.open_readonly_nofollow(labels_path, max_bytes=MAX_CONTENT_LENGTH)
    except FileNotFoundError as exc:
        raise ValueError(
            f'missing sibling labels file {labels_name} next to {spec_path.name}; '
            f'create it or pass an inline "labels" dict'
        ) from exc
    except OSError as exc:
        raise ValueError(f'unable to read labels file {labels_name}: {exc}') from exc
    try:
        obj = json.loads(raw_bytes.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'{labels_name} is not valid UTF-8 JSON: {exc}') from exc
    parsed = _parse_labels_arg(obj)
    assert parsed is not None
    return parsed


def _parse_scale_arg(raw_scale, *, default: float = 1.0) -> float:
    """Validate PNG device scale factor (finite number in [0.5, 4.0])."""
    val = default if raw_scale is None else raw_scale
    if isinstance(val, bool):
        raise ValueError('scale must be a number between 0.5 and 4.0')
    try:
        sc = float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'scale must be a number between 0.5 and 4.0, got {val!r}') from exc
    if not math.isfinite(sc) or not (0.5 <= sc <= 4.0):
        raise ValueError(f'scale must be a finite number between 0.5 and 4.0, got {val!r}')
    return sc


def _parse_image_options(args: dict, *, default_include: bool) -> tuple[bool, list[str], int]:
    """Validate multimodal `include_images`, `image_themes`, and `max_image_bytes` arguments."""
    raw_inc = args.get('include_images', default_include)
    if not isinstance(raw_inc, bool):
        raise ValueError('include_images must be a boolean')

    raw_themes = args.get('image_themes')
    if raw_themes is None:
        themes = list(_VALID_IMAGE_THEMES)
    else:
        if not isinstance(raw_themes, list) or not raw_themes:
            raise ValueError('image_themes must be a non-empty list containing "light" and/or "dark"')
        themes = []
        for item in raw_themes:
            if not isinstance(item, str):
                raise ValueError('image_themes entries must be strings ("light" or "dark")')
            t = item.strip().lower()
            if t not in _VALID_IMAGE_THEMES:
                raise ValueError(f"invalid image_themes entry {item!r}: use 'light' or 'dark'")
            if t not in themes:
                themes.append(t)

    raw_cap = args.get('max_image_bytes', DEFAULT_MAX_IMAGE_BYTES)
    if isinstance(raw_cap, bool) or not isinstance(raw_cap, int) or not (1 <= raw_cap <= MAX_IMAGE_BYTES_CAP):
        raise ValueError(f'max_image_bytes must be an integer between 1 and {MAX_IMAGE_BYTES_CAP}')

    return raw_inc, themes, raw_cap


def _load_png_image_blocks(
    outputs: dict,
    themes: list[str],
    max_image_bytes: int,
    warnings: list[str],
    *,
    out_dir: pathlib.Path | None = None,
) -> list[dict]:
    """Safely read rendered PNGs via `ve_fs_guard.open_readonly_nofollow` into MCP image blocks."""
    theme_to_key = {'light': 'lightPng', 'dark': 'darkPng'}
    blocks: list[dict] = []
    for theme in themes:
        raw_path = outputs.get(theme_to_key[theme])
        if not raw_path:
            continue
        try:
            safe_p = FSG.validate_no_symlink_path(raw_path, root_dir=out_dir, label=f'{theme} PNG')
            raw_bytes = FSG.open_readonly_nofollow(safe_p, max_bytes=max_image_bytes)
            if not raw_bytes.startswith(_PNG_MAGIC):
                warnings.append(f'skipped {theme} image block: file is not a valid PNG')
                continue
            blocks.append({
                'type': 'image',
                'data': base64.b64encode(raw_bytes).decode('ascii'),
                'mimeType': 'image/png',
            })
        except (ValueError, OSError) as exc:
            warnings.append(f'skipped {theme} image block: {exc}')
    return blocks


def _use_daemon_enabled(args: dict, *, dry_run: bool, has_unsupported: bool = False) -> bool:
    """Return True when warm daemon rendering should be attempted."""
    raw_flag = args.get('use_daemon')
    if raw_flag is not None and not isinstance(raw_flag, bool):
        raise ValueError('use_daemon must be a boolean')
    if dry_run or has_unsupported:
        return False
    if os.environ.get('VE_MCP_NO_DAEMON', '').strip().lower() in ('1', 'true', 'yes', 'on'):
        return False
    if raw_flag is False:
        return False
    # Preserve monkeypatched unit tests that replace `ve_render.render_spec` directly
    if getattr(_vr.render_spec, '__module__', '') != 've_render':
        return False
    return True


_DAEMON_FALLBACK_CODES: frozenset[str] = frozenset({
    'BUSY',
    'PAYLOAD_TOO_LARGE',
    'INVALID_JSON',
    'INVALID_REQUEST',
    'UNKNOWN_COMMAND',
    'INVALID_FRAME',
    'WORKER_CRASH',
})


def _extract_render_errors(rec: dict) -> list[str]:
    """Return structured render error strings, preserving scalar `error` when `errors` is empty."""
    errs = [str(e) for e in (rec.get('errors') or []) if e]
    if not errs and rec.get('error'):
        errs = [str(rec['error'])]
    return errs


def _render_with_backend(
    spec_dict: dict,
    out_dir: pathlib.Path,
    *,
    name: str,
    ctx: RenderContext,
    style: str | None = None,
    palette: str | dict | None = None,
    scale: float = 1.0,
    svg_only: bool = False,
    standalone: bool = False,
    dry_run: bool = False,
    strict: bool = False,
    aws_check: bool = False,
    lang: str | None = None,
    labels: dict[str, str] | None = None,
    animate: str | bool | None = None,
    include_svg: bool = True,
    use_daemon: bool = True,
) -> tuple[dict, str]:
    """Render `spec_dict` via warm `ve_daemon` when enabled, transparently falling back to `ve_render.render_spec`."""
    if use_daemon and labels is None:
        sock_override = os.environ.get('VE_MCP_DAEMON_SOCKET', '').strip() or None
        try:
            resp = VDAEMON.render_via_daemon(
                spec_dict,
                out_dir=out_dir.resolve(),
                name=name,
                style=style,
                palette=palette,
                scale=scale,
                svg_only=svg_only,
                strict=strict,
                standalone=standalone,
                lang=lang,
                animate=animate,
                aws_check=aws_check,
                include_svg=include_svg,
                auto_start=True,
                socket_path=sock_override,
            )
            if isinstance(resp, dict) and resp.get('code') not in _DAEMON_FALLBACK_CODES:
                return resp, 'daemon'
        except (Exception, SystemExit):
            pass

    render_kw: dict = dict(
        name=name,
        ctx=ctx,
        standalone=standalone,
        dry_run=dry_run,
        strict=strict,
        quiet=True,
        animate=animate,
    )
    if lang is not None:
        render_kw['lang'] = lang
    if labels is not None:
        render_kw['labels'] = labels
    rec = _vr.render_spec(spec_dict, out_dir, **render_kw)
    return rec, 'direct'


def _load_confined_spec_json(raw_spec_path) -> tuple[dict, pathlib.Path]:
    """Load and confine a local `.json` spec file within allowed MCP roots without following symlinks."""
    if not isinstance(raw_spec_path, str) or not raw_spec_path.strip():
        raise ValueError('spec_path must be a non-empty string path')
    if '\x00' in raw_spec_path:
        raise ValueError('spec_path contains NUL byte')
    if _MCP_WIN_FORBIDDEN_RE.match(raw_spec_path.strip()):
        raise ValueError(f'refusing to read restricted system path for spec_path: {raw_spec_path}')
    if pathlib.Path(raw_spec_path.strip()).suffix.lower() != '.json':
        raise ValueError(f'spec_path must have a .json file extension: {raw_spec_path}')

    expanded = pathlib.Path(raw_spec_path).expanduser()
    raw_abs = expanded if expanded.is_absolute() else (pathlib.Path.cwd() / expanded)
    resolved = FSG.validate_no_symlink_path(raw_abs, label='spec_path')

    try:
        st_res = os.lstat(resolved)
    except FileNotFoundError as exc:
        raise ValueError(f'spec_path does not exist: {raw_spec_path}') from exc
    except OSError as exc:
        raise ValueError(f'invalid spec_path {raw_spec_path!r}: {exc}') from exc
    if stat.S_ISLNK(st_res.st_mode):
        raise ValueError(f'refusing to read symlink spec_path: {raw_spec_path}')
    if not stat.S_ISREG(st_res.st_mode):
        raise ValueError(f'spec_path is not a regular file: {raw_spec_path}')
    if resolved.suffix.lower() != '.json':
        raise ValueError(f'spec_path must resolve to a .json file: {resolved}')

    if FSG.is_sensitive_home_path(resolved):
        raise ValueError(f'refusing to read restricted system or credential path for spec_path: {resolved}')

    temp_root = pathlib.Path(tempfile.gettempdir()).resolve()
    in_system_temp = (
        temp_root not in (pathlib.Path('/var'), pathlib.Path('/private/var'))
        and (resolved == temp_root or resolved.is_relative_to(temp_root))
    )
    for forbidden in _MCP_FORBIDDEN_OUT_PREFIXES:
        if resolved == forbidden or resolved.is_relative_to(forbidden):
            if forbidden in (pathlib.Path('/var'), pathlib.Path('/private/var')) and in_system_temp:
                continue
            raise ValueError(f'refusing to read restricted system path for spec_path: {resolved}')

    resolved_roots, _raw_roots = _mcp_allowed_out_roots()
    if not resolved_roots:
        raise ValueError('VE_MCP_ALLOWED_OUT_ROOTS contains no valid directories')
    if not any(resolved == root or resolved.is_relative_to(root) for root in resolved_roots):
        raise ValueError(f'spec_path {resolved} is outside allowed MCP roots')

    raw_bytes = FSG.open_readonly_nofollow(resolved, max_bytes=MAX_CONTENT_LENGTH)
    try:
        obj = json.loads(raw_bytes.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'spec_path is not valid UTF-8 JSON: {exc}') from exc
    if not isinstance(obj, dict):
        raise ValueError('spec_path JSON must be an object')
    _guard_mcp_in_memory_spec(obj)
    return obj, resolved


def _may_keep_temp_files(out_dir: pathlib.Path, outputs: dict, warnings: list[str]) -> bool:
    """A figure rendered without `out_dir` stays in its temp folder, unless the server's owner allows other places only."""
    if not outputs:
        return False
    try:
        _validate_mcp_out_dir(str(out_dir))
    except ValueError:
        warnings.append('the files were not kept: pass "out_dir" (a folder this server may write to) to keep them')
        return False
    return True


def _tool_render_diagram(args: dict) -> tuple[dict, bool]:
    if 'spec' not in args:
        return {'ok': False, 'errors': ['missing required argument: spec']}, True
    try:
        spec_dict = _parse_spec_arg(args['spec'])
        _guard_mcp_in_memory_spec(spec_dict)
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)], 'warnings': []}, True

    try:
        name = _parse_safe_name(args.get('name'), default='figure')
    except ValueError as exc:
        raw_n = args.get('name')
        return {
            'ok': False,
            'name': raw_n if isinstance(raw_n, str) else 'figure',
            'errors': [str(exc)],
            'warnings': [],
        }, True

    dry_run = bool(args.get('dry_run', False))
    strict = bool(args.get('strict', False))
    aws_check = bool(args.get('aws_check', False))
    standalone = bool(args.get('standalone', args.get('standalone_svg', False)))
    svg_only = bool(args.get('svg_only', False))
    include_svg = bool(args.get('include_svg', False))
    do_audit_visual = bool(args.get('audit_visual', False))

    try:
        lang = _parse_lang_arg(args.get('lang'))
        labels = _parse_labels_arg(args.get('labels'))
        if lang is not None and labels is None:
            raise ValueError(
                f'lang={lang!r} on an inline spec requires a "labels" dict mapping source labels to translated strings'
            )
        include_images, image_themes, max_image_bytes = _parse_image_options(args, default_include=False)
        use_daemon = _use_daemon_enabled(
            args,
            dry_run=dry_run,
            has_unsupported=bool(args.get('steps')) or (labels is not None),
        )
    except ValueError as exc:
        return {'ok': False, 'name': name, 'errors': [str(exc)], 'warnings': []}, True

    raw_animate = args.get('animate')
    if raw_animate is not None:
        if not isinstance(raw_animate, (bool, str)):
            return {
                'ok': False,
                'name': name,
                'errors': ['animate must be "flow", "pulse", "steps", or a boolean'],
                'warnings': [],
            }, True
        try:
            _vr._resolve_animate_mode(raw_animate)
        except Loi as exc:
            msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
            return {'ok': False, 'name': name, 'errors': [msg], 'warnings': []}, True

    style_arg = str(args['style']) if args.get('style') is not None else None
    cli_flags: dict = {}
    if style_arg is not None:
        cli_flags['--style'] = style_arg
    if args.get('color_mode') is not None:
        cli_flags['--color-mode'] = str(args['color_mode'])
    if args.get('canvas_bg') is not None:
        cli_flags['--canvas-bg'] = str(args['canvas_bg'])
    if args.get('variant') is not None:
        cli_flags['--variant'] = str(args['variant'])
    if args.get('surface') is not None:
        cli_flags['--surface'] = str(args['surface'])
    if args.get('elevation') is not None:
        cli_flags['--elevation'] = str(args['elevation'])
    if args.get('font_preset') is not None:
        cli_flags['--font-preset'] = str(args['font_preset'])
    cli_pal = None
    try:
        safe_pal = _validate_mcp_palette(args.get('palette'))
        if safe_pal is not None:
            cli_pal = VS.load_palette(safe_pal, _vc.chet)
        scale_val = _parse_scale_arg(args.get('scale', 1.0))
        if aws_check:
            cli_flags['--aws-check'] = True
        ctx = RenderContext.from_spec(
            spec_dict,
            cli_flags=cli_flags,
            cli_pal=cli_pal,
            scale=scale_val,
            svg_only=svg_only,
        )
        if standalone:
            ctx = ctx.copy(standalone_svg=True)
    except (Loi, ValueError, TypeError) as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {'ok': False, 'name': name, 'errors': [msg], 'warnings': []}, True

    keep_files = args.get('out_dir') is not None
    if keep_files:
        try:
            out_dir = _validate_mcp_out_dir(args['out_dir'])
        except ValueError as exc:
            return {'ok': False, 'name': name, 'errors': [str(exc)], 'warnings': []}, True
    else:
        out_dir = pathlib.Path(tempfile.mkdtemp(prefix='ve-mcp-'))

    try:
        try:
            rec, render_backend = _render_with_backend(
                spec_dict,
                out_dir,
                name=name,
                ctx=ctx,
                style=style_arg,
                palette=safe_pal,
                scale=scale_val,
                svg_only=svg_only,
                standalone=standalone,
                dry_run=dry_run,
                strict=strict,
                aws_check=aws_check,
                lang=lang,
                labels=labels,
                animate=raw_animate,
                include_svg=include_svg,
                use_daemon=use_daemon,
            )
        except Loi as exc:
            msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
            return {'ok': False, 'name': name, 'errors': [msg], 'warnings': []}, True
        except (Exception, SystemExit) as exc:
            return {'ok': False, 'name': name, 'errors': [f'{type(exc).__name__}: {exc}'], 'warnings': []}, True

        rec_outputs = dict(rec.get('outputs') or {})
        warnings = list(rec.get('warnings') or [])
        keep_files = keep_files or _may_keep_temp_files(out_dir, rec_outputs, warnings)
        payload: dict = {
            'ok': bool(rec.get('ok')),
            'name': rec.get('name', name),
            'dryRun': bool(rec.get('dryRun', dry_run)),
            'render_backend': render_backend,
            'elements': int(rec.get('elements', 0)),
            'style': rec.get('style', ctx.style),
            'palette': rec.get('palette', (ctx.palette or {}).get('name', 'default')),
            'errors': _extract_render_errors(rec),
            'warnings': warnings,
            'outputs': rec_outputs if keep_files else {},
        }
        for k in ('width', 'height', 'scale', 'smallestText'):
            if k in rec:
                payload[k] = rec[k]
        if include_svg and rec.get('svg') is not None:
            payload['svg'] = rec['svg']
        if do_audit_visual and not dry_run and not svg_only:
            lp = rec_outputs.get('lightPng')
            dp = rec_outputs.get('darkPng')
            if lp and dp and pathlib.Path(lp).is_file() and pathlib.Path(dp).is_file():
                try:
                    vqa = VVQA.audit_diagram_pair(lp, dp)
                    payload['visualAudit'] = vqa
                    if strict and not vqa.get('ok'):
                        payload['ok'] = False
                        for iss in vqa.get('issues') or ():
                            payload['errors'].append(f'visual QA: {iss}')
                except (ValueError, OSError) as exc:
                    payload['warnings'].append(f'visual QA failed: {exc}')
        if include_images and not dry_run and not svg_only:
            img_blocks = _load_png_image_blocks(
                rec_outputs, image_themes, max_image_bytes, payload['warnings'], out_dir=out_dir
            )
            if img_blocks:
                payload['_mcp_images'] = img_blocks
        if args.get('compact'):
            img_b = payload.pop('_mcp_images', None)
            payload = {k: v for k, v in payload.items() if v not in ([], {}, None, '')}
            payload['ok'] = bool(rec.get('ok')) and not payload.get('errors')
            if img_b:
                payload['_mcp_images'] = img_b
        return payload, bool(not payload['ok'] and rec.get('code') == 'INVALID_PARAMS')
    finally:
        if not keep_files:
            shutil.rmtree(out_dir, ignore_errors=True)


def _guard_mcp_in_memory_spec(spec_dict: dict) -> None:
    """Block host-filesystem references inside inline MCP specs (palette paths, extends, source, libs)."""
    pal = spec_dict.get('palette')
    if isinstance(pal, str):
        if '\x00' in pal:
            raise ValueError('palette contains NUL byte')
        if pal.strip() and pal.strip() not in VS.PALETTES:
            raise ValueError(
                f"unknown built-in palette '{pal}'; external palette file paths are not allowed over MCP "
                f"(use one of: {' '.join(VS.PALETTES)}, or pass an inline palette object)"
            )
    if spec_dict.get('extends'):
        raise ValueError('"extends" file references are not allowed over MCP; provide a self-contained spec')
    if spec_dict.get('source'):
        raise ValueError('"source" file references are not allowed over MCP')
    if spec_dict.get('libs') or spec_dict.get('lib'):
        raise ValueError('"libs" file references are not allowed over MCP')


def _tool_autofix_spec(args: dict) -> tuple[dict, bool]:
    if 'spec' not in args:
        return {'ok': False, 'errors': ['missing required argument: spec']}, True
    try:
        spec_dict = _parse_spec_arg(args['spec'])
        _guard_mcp_in_memory_spec(spec_dict)
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)]}, True

    raw_rounds = args.get('max_rounds', 4)
    if isinstance(raw_rounds, bool) or not isinstance(raw_rounds, int) or not (1 <= raw_rounds <= 10):
        return {'ok': False, 'errors': ['max_rounds must be an integer between 1 and 10']}, True
    aggressive = bool(args.get('aggressive', False))

    try:
        res = VAF.autofix_spec(
            spec_dict,
            max_rounds=raw_rounds,
            aggressive=aggressive,
            base_dir=None,
        )
    except Loi as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {'ok': False, 'errors': [msg]}, True
    except (Exception, SystemExit) as exc:
        return {'ok': False, 'errors': [f'{type(exc).__name__}: {exc}']}, True


    if res.compile_error:
        return {
            'ok': False,
            'errors': [res.compile_error],
            'spec': res.spec,
            'actions': [],
            'warnings_before': [],
            'warnings_after': [],
            'rounds': res.rounds,
            'changed': False,
        }, True

    return {
        'ok': True,
        **({'spec': res.spec} if res.changed else {}),
        'actions': [a.to_dict() for a in res.actions],
        'warnings_before': list(res.warnings_before),
        'warnings_after': list(res.warnings_after),
        'rounds': res.rounds,
        'changed': bool(res.changed),
    }, False


_VALID_DIFF_FORMATS = frozenset({'auto', 'json', *VI.SUPPORTED_FORMATS})


def _tool_diff_diagrams(args: dict) -> tuple[dict, bool]:
    raw_fmt = args.get('format')
    fmt: str | None = None
    if raw_fmt is not None:
        if not isinstance(raw_fmt, str):
            return {'ok': False, 'errors': ['format must be a string']}, True
        fmt = raw_fmt.strip().lower() or 'auto'
        if fmt not in _VALID_DIFF_FORMATS:
            return {
                'ok': False,
                'errors': [f"invalid format '{fmt}' (use: {' '.join(sorted(_VALID_DIFF_FORMATS))})"],
            }, True

    hide_unchanged = bool(args.get('hide_unchanged', False))
    raw_title = args.get('title')
    if raw_title is not None and not isinstance(raw_title, str):
        return {'ok': False, 'errors': ['title must be a string']}, True
    title = raw_title.strip() if isinstance(raw_title, str) and raw_title.strip() else None

    def _load_side(spec_key: str, src_key: str) -> dict:
        has_spec = args.get(spec_key) is not None
        has_src = args.get(src_key) is not None
        if has_spec and has_src:
            raise ValueError(f'provide either {spec_key} or {src_key}, not both')
        if not has_spec and not has_src:
            raise ValueError(f'missing required argument: provide {spec_key} or {src_key}')
        if has_spec:
            sp = _parse_spec_arg(args[spec_key])
            _guard_mcp_in_memory_spec(sp)
            return sp
        src_text = args[src_key]
        if not isinstance(src_text, str) or not src_text.strip():
            raise ValueError(f'{src_key} must be a non-empty string')
        parsed = VDIFF.parse_spec_or_import(src_text, fmt=fmt, src_path=None)
        _guard_mcp_in_memory_spec(parsed)
        return parsed

    try:
        old_s = _load_side('old_spec', 'old_source')
        new_s = _load_side('new_spec', 'new_source')
        diff_res = VDIFF.diff_specs(
            old_s,
            new_s,
            title=title,
            hide_unchanged=hide_unchanged,
        )
    except Loi as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {'ok': False, 'errors': [msg]}, True
    except (Exception, SystemExit) as exc:
        return {'ok': False, 'errors': [f'{type(exc).__name__}: {exc}']}, True


    return {
        'ok': True,
        'spec': diff_res.spec,
        'summary': diff_res.summary.to_dict(),
        'markdown': diff_res.summary.format_markdown(title),
    }, False


def _tool_scan_repository(args: dict) -> tuple[dict, bool]:
    if 'repo_dir' not in args:
        return {'ok': False, 'errors': ['missing required argument: repo_dir']}, True
    try:
        safe_repo = _validate_mcp_scan_dir(args['repo_dir'])
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)]}, True

    raw_max = args.get('max_modules', VSCAN.DEFAULT_MAX_MODULES)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int):
        return {'ok': False, 'errors': ['max_modules must be an integer']}, True
    max_modules = max(2, min(40, raw_max))

    raw_inc = args.get('include_diagrams')
    include_diagrams = None
    if raw_inc is not None:
        if not isinstance(raw_inc, list) or not all(isinstance(x, str) for x in raw_inc):
            return {'ok': False, 'errors': ['include_diagrams must be an array of diagram slug strings']}, True
        include_diagrams = raw_inc

    include_specs = bool(args.get('include_specs', True))

    try:
        res = VSCAN.scan_repository(
            safe_repo,
            max_modules=max_modules,
            include_diagrams=include_diagrams,
        )
    except Loi as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {'ok': False, 'errors': [msg]}, True
    except (Exception, SystemExit) as exc:
        return {'ok': False, 'errors': [f'{type(exc).__name__}: {exc}']}, True


    return {
        'ok': True,
        'inventory': res.inventory.to_dict(),
        'diagramSlugs': list(res.diagrams.keys()),
        'sources': dict(res.sources),
        'diagrams': dict(res.diagrams) if include_specs else {},
        'markdownIndex': res.format_markdown_index(),
        'warnings': list(res.warnings),
        'elapsedMs': round(res.elapsed_ms, 2),
    }, False


def _tool_audit_visual(args: dict) -> tuple[dict, bool]:
    if 'light_png' not in args:
        return {'ok': False, 'errors': ['missing required argument: light_png']}, True
    try:
        light_path = _validate_mcp_png_path(args['light_png'], label='light_png')
        dark_path = None
        if args.get('dark_png') is not None:
            dark_path = _validate_mcp_png_path(args['dark_png'], label='dark_png')
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)]}, True

    try:
        if dark_path is not None:
            report = VVQA.audit_diagram_pair(light_path, dark_path)
            return report, False
        res = VVQA.audit_png(light_path)
        return res.to_dict(), False
    except (ValueError, OSError) as exc:
        return {'ok': False, 'errors': [str(exc)]}, True
    except (Exception, SystemExit) as exc:
        return {'ok': False, 'errors': [f'{type(exc).__name__}: {exc}']}, True


# ───────────────────────── Templates, Polish-and-Render, Resources & Prompts ─────────────────────────
def _derive_template_title(stem: str, data: dict) -> str:
    raw_title = data.get('title')
    if isinstance(raw_title, str) and raw_title.strip():
        return raw_title.strip()
    desc = data.get('_')
    if isinstance(desc, str) and desc.strip():
        head = desc.strip().split('\n', 1)[0]
        if ':' in head:
            prefix = head.split(':', 1)[0].strip()
            if 2 <= len(prefix) <= 64:
                return prefix
    cleaned = re.sub(r'^\d+[a-z]?-', '', stem).replace('-', ' ').strip()
    return cleaned.title() if cleaned else stem


def _extract_template_layout(data: dict) -> str:
    raw_layout = data.get('layout')
    if isinstance(raw_layout, dict):
        mode = raw_layout.get('mode')
        if isinstance(mode, str) and mode.strip():
            return mode.strip()
    if isinstance(raw_layout, str) and raw_layout.strip():
        return raw_layout.strip()
    return 'manual'


def _scan_example_templates() -> list[dict]:
    """Dynamically scan `examples/*.json` with symlink confinement and return metadata entries."""
    examples_dir = (pathlib.Path(_vc.ROOT) / 'examples').resolve()
    if not examples_dir.is_dir():
        return []
    entries: list[dict] = []
    for p in sorted(examples_dir.glob('*.json')):
        try:
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                continue
            rp = p.resolve()
            if rp.parent != examples_dir:
                continue
            raw_bytes = FSG.open_readonly_nofollow(rp, max_bytes=2 * 1024 * 1024)
            data = json.loads(raw_bytes.decode('utf-8'))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        els = data.get('elements')
        el_list = els if isinstance(els, list) else []
        types = sorted({str(e.get('t')) for e in el_list if isinstance(e, dict) and isinstance(e.get('t'), str)})
        presets = sorted({
            str(e.get('preset')) for e in el_list
            if isinstance(e, dict) and isinstance(e.get('preset'), str)
        })
        raw_desc = str(data.get('_') or '').strip()
        desc = raw_desc if len(raw_desc) <= 180 else (raw_desc[:177].rstrip() + '...')
        entries.append({
            'stem': p.stem,
            'filename': p.name,
            'title': _derive_template_title(p.stem, data),
            'strategy': str(data.get('strategy') or 'general'),
            'layout': _extract_template_layout(data),
            'element_count': len(el_list),
            'types': types,
            'description': desc,
            '_presets': presets,
            '_spec': data,
        })
    return entries


def _public_template_meta(entry: dict) -> dict:
    return {
        'stem': entry['stem'],
        'filename': entry['filename'],
        'title': entry['title'],
        'strategy': entry['strategy'],
        'layout': entry['layout'],
        'element_count': entry['element_count'],
        'types': entry['types'],
    }


def _score_template_entry(query: str, entry: dict) -> int:
    q = query.strip()
    q_stem = q[:-5] if q.lower().endswith('.json') else q
    q_low = q_stem.lower()
    stem_low = entry['stem'].lower()
    fname_low = entry['filename'].lower()
    if stem_low == q_low or fname_low == q.lower():
        return 1000
    # Strip numeric prefix (e.g. "31-cloud-vpc-zones" -> "cloud-vpc-zones")
    bare_stem = re.sub(r'^\d+[a-z]?-', '', stem_low)
    if bare_stem == q_low:
        return 950
    if stem_low.startswith(f'{q_low}-'):
        return 900
    stem_tokens = [tok for tok in re.split(r'[-_\s]+', bare_stem) if tok]
    if q_low in stem_tokens:
        # Prefer shorter stems when an exact token matches (e.g. "sequence" -> "11-sequence")
        return max(700, 860 - 10 * len(stem_tokens))

    extras = [
        bare_stem,
        entry['title'],
        entry['strategy'],
        entry['layout'],
        entry['description'],
        *entry['types'],
        *entry.get('_presets', ()),
    ]
    base_sc = _score_match(q_low, stem_low, extras)
    if base_sc > 0:
        return base_sc
    # Also allow hyphen/underscore-delimited multi-token queries (e.g. "cloud-vpc" or "event_mesh")
    q_toks = [t for t in re.split(r'[-_\s]+', q_low) if t]
    if len(q_toks) > 1:
        hay = ' '.join([stem_low] + [str(x).lower() for x in extras])
        if all(t in hay for t in q_toks):
            return 55
    return 0


def _tool_get_template(args: dict) -> tuple[dict, bool]:
    raw_list_only = args.get('list_only', False)
    if not isinstance(raw_list_only, bool):
        return {'ok': False, 'errors': ['list_only must be a boolean']}, True

    raw_name = args.get('name')
    if raw_name is not None:
        if not isinstance(raw_name, str):
            return {'ok': False, 'errors': ['name must be a string']}, True
        if (
            '\x00' in raw_name
            or '/' in raw_name
            or '\\' in raw_name
            or '..' in raw_name
            or raw_name.strip().startswith('.')
        ):
            return {
                'ok': False,
                'errors': [f"invalid template name {raw_name!r}: path traversal or hidden path is not allowed"],
            }, True
        name = raw_name.strip()
    else:
        name = ''

    entries = _scan_example_templates()
    if raw_list_only or not name:
        return {
            'ok': True,
            'count': len(entries),
            'templates': [_public_template_meta(e) for e in entries],
        }, False

    scored = []
    for entry in entries:
        sc = _score_template_entry(name, entry)
        if sc > 0:
            scored.append((sc, entry['stem'], entry))
    scored.sort(key=lambda it: (-it[0], it[1]))

    if not scored:
        all_stems = [e['stem'] for e in entries]
        suggestions = difflib.get_close_matches(name.lower(), all_stems, n=5, cutoff=0.3)
        if not suggestions:
            suggestions = all_stems[:5]
        return {
            'ok': False,
            'errors': [f"no template matching '{name}'"],
            'suggestions': suggestions,
        }, True

    best = scored[0][2]
    return {
        'ok': True,
        'stem': best['stem'],
        'filename': best['filename'],
        'title': best['title'],
        'strategy': best['strategy'],
        'layout': best['layout'],
        'element_count': best['element_count'],
        'types': best['types'],
        'spec': best['_spec'],
    }, False


def _tool_polish_and_render(args: dict) -> tuple[dict, bool]:
    has_spec = args.get('spec') is not None
    has_path = args.get('spec_path') is not None
    if has_spec == has_path:
        return {
            'ok': False,
            'errors': ['provide exactly one of "spec" or "spec_path"'],
        }, True

    default_name = 'diagram'
    resolved_spec_path: pathlib.Path | None = None
    try:
        if has_spec:
            spec_dict = _parse_spec_arg(args['spec'])
            _guard_mcp_in_memory_spec(spec_dict)
        else:
            spec_dict, resolved_spec_path = _load_confined_spec_json(args['spec_path'])
            cand_stem = resolved_spec_path.stem
            if _SAFE_NAME_RE.fullmatch(cand_stem):
                default_name = cand_stem
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)]}, True

    try:
        name = _parse_safe_name(args.get('name'), default=default_name)
        lang = _parse_lang_arg(args.get('lang'))
        labels = _parse_labels_arg(args.get('labels'))
        if lang is not None and labels is None:
            if resolved_spec_path is not None:
                labels = _load_confined_sibling_labels(resolved_spec_path, lang)
            else:
                raise ValueError(
                    f'lang={lang!r} on an inline spec requires a "labels" dict mapping source labels to translated strings'
                )
        scale_val = _parse_scale_arg(args.get('scale', 1.0))
        include_images, image_themes, max_image_bytes = _parse_image_options(args, default_include=True)
        use_daemon = _use_daemon_enabled(
            args,
            dry_run=False,
            has_unsupported=bool(args.get('steps')) or (labels is not None),
        )
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)]}, True

    raw_iters = args.get('max_iters', 3)
    if isinstance(raw_iters, bool) or not isinstance(raw_iters, int):
        return {'ok': False, 'errors': ['max_iters must be an integer (1..5)']}, True
    max_iters = max(1, min(5, raw_iters))

    aggressive = bool(args.get('aggressive', False))
    audit_visual = bool(args.get('audit_visual', True))
    include_svg = bool(args.get('include_svg', False))

    raw_min_score = args.get('min_visual_score', 85)
    if isinstance(raw_min_score, bool) or not isinstance(raw_min_score, int) or not (0 <= raw_min_score <= 100):
        return {'ok': False, 'errors': ['min_visual_score must be an integer between 0 and 100']}, True
    min_visual_score = raw_min_score

    style_arg = str(args['style']) if args.get('style') is not None else None
    cli_flags: dict = {}
    if style_arg is not None:
        cli_flags['--style'] = style_arg
    if args.get('color_mode') is not None:
        cli_flags['--color-mode'] = str(args['color_mode'])
    if args.get('canvas_bg') is not None:
        cli_flags['--canvas-bg'] = str(args['canvas_bg'])
    if args.get('variant') is not None:
        cli_flags['--variant'] = str(args['variant'])
    if args.get('surface') is not None:
        cli_flags['--surface'] = str(args['surface'])
    if args.get('elevation') is not None:
        cli_flags['--elevation'] = str(args['elevation'])
    if args.get('font_preset') is not None:
        cli_flags['--font-preset'] = str(args['font_preset'])
    cli_pal = None
    try:
        safe_pal = _validate_mcp_palette(args.get('palette'))
        if safe_pal is not None:
            cli_pal = VS.load_palette(safe_pal, _vc.chet)
        ctx = RenderContext.from_spec(
            spec_dict,
            cli_flags=cli_flags,
            cli_pal=cli_pal,
            scale=scale_val,
        )
    except (Loi, ValueError, TypeError) as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {'ok': False, 'name': name, 'errors': [msg]}, True

    # Step 1: Validate schema & run iterative autofix (zero Chromium)
    schema_errs, schema_warns = VS.validate_spec(spec_dict, _vc, strict_keys=False)
    if schema_errs:
        return {
            'ok': False,
            'name': name,
            'errors': schema_errs,
            'warnings': schema_warns,
            'spec': spec_dict,
        }, True

    try:
        af_res = VAF.autofix_spec(
            spec_dict,
            max_rounds=max_iters,
            aggressive=aggressive,
            ctx=ctx,
            base_dir=None,
        )
    except Loi as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {'ok': False, 'name': name, 'errors': [msg], 'spec': spec_dict}, True
    except (Exception, SystemExit) as exc:
        return {'ok': False, 'name': name, 'errors': [f'{type(exc).__name__}: {exc}'], 'spec': spec_dict}, True

    autofix_summary = {
        'changed': bool(af_res.changed),
        'warnings_before': list(af_res.warnings_before),
        'warnings_after': list(af_res.warnings_after),
        'actions': [a.to_dict() for a in af_res.actions],
        'iterations': int(af_res.rounds),
    }

    if af_res.compile_error:
        return {
            'ok': False,
            'name': name,
            'errors': [af_res.compile_error],
            'autofix': autofix_summary,
            'spec': af_res.spec,
        }, True

    polished_spec = af_res.spec

    # Rebuild ctx cleanly from polished_spec so any layout/sizing edits take effect
    try:
        ctx_polished = RenderContext.from_spec(
            polished_spec,
            cli_flags=cli_flags,
            cli_pal=cli_pal,
            scale=scale_val,
        )
    except (Loi, ValueError, TypeError) as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {
            'ok': False,
            'name': name,
            'errors': [msg],
            'autofix': autofix_summary,
            'spec': polished_spec,
        }, True

    keep_files = args.get('out_dir') is not None
    if keep_files:
        try:
            out_dir = _validate_mcp_out_dir(args['out_dir'])
        except ValueError as exc:
            return {
                'ok': False,
                'name': name,
                'errors': [str(exc)],
                'autofix': autofix_summary,
                'spec': polished_spec,
            }, True
    else:
        out_dir = pathlib.Path(tempfile.mkdtemp(prefix='ve-mcp-'))

    try:
        # Step 2: Render polished spec (warm daemon with transparent direct fallback)
        try:
            rec, render_backend = _render_with_backend(
                polished_spec,
                out_dir,
                name=name,
                ctx=ctx_polished,
                style=style_arg,
                palette=safe_pal,
                scale=scale_val,
                svg_only=False,
                standalone=False,
                dry_run=False,
                strict=False,
                lang=lang,
                labels=labels,
                animate=None,
                include_svg=include_svg,
                use_daemon=use_daemon,
            )
        except Loi as exc:
            msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
            return {
                'ok': False,
                'name': name,
                'errors': [msg],
                'autofix': autofix_summary,
                'spec': polished_spec,
            }, True
        except (Exception, SystemExit) as exc:
            return {
                'ok': False,
                'name': name,
                'errors': [f'{type(exc).__name__}: {exc}'],
                'autofix': autofix_summary,
                'spec': polished_spec,
            }, True

        rec_outputs = dict(rec.get('outputs') or {})
        extra_warnings: list[str] = []
        keep_files = keep_files or _may_keep_temp_files(out_dir, rec_outputs, extra_warnings)

        # Step 3: Pixel-level Visual QA on Light/Dark PNG pair
        visual_qa: dict | None = None
        if audit_visual:
            lp = rec_outputs.get('lightPng')
            dp = rec_outputs.get('darkPng')
            if lp and dp and pathlib.Path(lp).is_file() and pathlib.Path(dp).is_file():
                try:
                    raw_vqa = VVQA.audit_diagram_pair(lp, dp)
                    score = int(raw_vqa.get('score', 0))
                    light_score = int((raw_vqa.get('light') or {}).get('score', score))
                    dark_score = int((raw_vqa.get('dark') or {}).get('score', score))
                    vqa_issues = list(raw_vqa.get('issues') or [])
                    vqa_ok = bool(raw_vqa.get('ok', False)) and score >= min_visual_score
                    if score < min_visual_score:
                        vqa_issues.append(
                            f'visual QA score {score} is below min_visual_score ({min_visual_score})'
                        )
                    visual_qa = {
                        'ok': vqa_ok,
                        'score': score,
                        'light_score': light_score,
                        'dark_score': dark_score,
                        'issues': vqa_issues,
                        'warnings': list(raw_vqa.get('warnings') or []),
                    }
                except (ValueError, OSError) as exc:
                    extra_warnings.append(f'visual QA failed: {exc}')

        # Step 4: Attach Light/Dark PNG image blocks BEFORE temp dir cleanup
        img_blocks: list[dict] = []
        if include_images:
            img_blocks = _load_png_image_blocks(
                rec_outputs, image_themes, max_image_bytes, extra_warnings, out_dir=out_dir
            )

        render_ok = bool(rec.get('ok'))
        overall_ok = render_ok and (visual_qa['ok'] if visual_qa is not None else True)
        files_out = rec_outputs if keep_files else {}
        payload: dict = {
            'ok': overall_ok,
            'name': rec.get('name', name),
            'render_backend': render_backend,
            'files': files_out,
            'outputs': files_out,
            'style': rec.get('style', ctx_polished.style),
            'palette': rec.get('palette', (ctx_polished.palette or {}).get('name', 'default')),
            'elements': int(rec.get('elements', 0)),
            'autofix': autofix_summary,
            'visual_qa': visual_qa,
            'errors': _extract_render_errors(rec),
            'warnings': list(rec.get('warnings') or []) + extra_warnings,
        }
        if af_res.changed:
            payload['spec'] = polished_spec
        for k in ('width', 'height', 'scale', 'smallestText'):
            if k in rec:
                payload[k] = rec[k]
        if include_svg and rec.get('svg') is not None:
            payload['svg'] = rec['svg']
        if args.get('compact'):
            payload.pop('files', None)
            payload = {k: v for k, v in payload.items() if v not in ([], {}, None, '')}
            payload['ok'] = overall_ok
        if img_blocks:
            payload['_mcp_images'] = img_blocks
        return payload, (not render_ok)
    finally:
        if not keep_files:
            shutil.rmtree(out_dir, ignore_errors=True)


_FALLBACK_STRATEGIES_MD = (
    '# Visual Strategies (13 Strategies)\n\n'
    '- `process-flow`: numbered steps, concrete state changes, failure detours.\n'
    '- `interaction`: typed sequence actors, real endpoints, alt/opt/loop fragments, lost timeouts.\n'
    '- `incident`: numbered regions ①②③, trigger vs root cause, verified numbers.\n'
    '- `vulnerability`: mechanism and defence only (no runnable payloads).\n'
    '- `architecture`: ≤7 clusters, semantic presets/logos, active path highlighted.\n'
    '- `mechanism`: real values in cells/labels, before/after mutation.\n'
    '- `data-model`: ER entities with PK/FK and crow-foot cardinality.\n'
    '- `decision`: decision tree or 2x2 matrix with concrete leaves.\n'
    '- `concept`: metaphor + concrete mechanism + glossed terms.\n'
    '- `knowledge-summary`: ≤9 main shapes, every edge labelled.\n'
    '- `note`: single accent on open question or decision.\n'
    '- `life-problem`: causal loop, trade-off, or funnel with actionable lever.\n'
    '- `idea`: isolate one claim (≤20 words) and draw the core tension as geometry.\n'
)

_FALLBACK_CHEATSHEET_MD = (
    '# Drawing Excalidraw Figures — Quick Authoring Cheat Sheet\n\n'
    '1. Pick strategy (`ve://strategies`) and template (`get_template`).\n'
    '2. Use semantic presets (`search_presets`) instead of generic boxes.\n'
    '3. Prefer `"layout": "dag-auto"` / `"dag-lr"` / `"dag-tb"` for graphs.\n'
    '4. Use real values; `style: "hatch"`/`"colorful"` + a `category` per block for architecture, else ≤3 accent colors.\n'
    '5. Call `polish_and_render` to auto-fix lint warnings, render via warm daemon, '
    'audit Light/Dark visual QA, and inspect the rendered PNG images.\n'
)


def _read_repo_text_confined(rel_candidates: tuple[tuple[str, str], ...]) -> str | None:
    """Read the first existing repo file under `(subdir_rel, filename)` strictly confined via `ve_fs_guard`."""
    repo_root = pathlib.Path(_vc.ROOT).resolve()
    for subdir_rel, filename in rel_candidates:
        base_dir = (repo_root / subdir_rel).resolve() if subdir_rel else repo_root
        if not base_dir.is_dir():
            continue
        try:
            resolved = FSG.resolve_confined_path(
                filename, base_dir=base_dir, root_dir=base_dir, label='resource'
            )
            if not resolved.is_file():
                continue
            raw = FSG.open_readonly_nofollow(resolved, max_bytes=4 * 1024 * 1024)
            return raw.decode('utf-8')
        except (ValueError, OSError, UnicodeDecodeError):
            continue
    return None


_COMPACT_CHEATSHEET_MD = """# Excalidraw Figure Authoring Cheat Sheet (v7/v8)

## Core Rule
Draw the **shape of the idea**, not identical boxes: time → length, data → cells, limits → dashed lines, failures → `err`, roles → semantic `preset` silhouettes.

## Ask Once, Before Drawing
Reader, scope, look or a key number unclear → one round of ≤3 questions, each with 2–4 suggestions, the recommended one first. Clear, or nobody to answer → draw, and list the assumptions at the end.

## Top-Level Spec Keys
- `strategy`: `architecture` | `mechanism` | `process-flow` | `interaction` | `data-model` | `decision` | `incident` | `vulnerability` | `concept` | `knowledge-summary` | `note` | `life-problem` | `idea`
- `style`: architecture/cloud/platform → `hatch` (hatched blocks, colored icon tiles) or `colorful` (pastel text boxes + legend); lessons/notes → `sketch`; also `clean` | `blueprint` | `modern-saas` | `whiteboard` | `polished`
- `palette`: `default` | `warm` | `slate` | `ocean` | `pastel` | `cloud-vivid` | `nord` | `catppuccin` | `tokyo-night` | `solarized` | `forest` | `okabe-ito` | `excalidraw`
- `colorMode`: `minimal` (≤3 accents) | `role` (one hue per `category`; set by `hatch`/`colorful`) | `cloud` | `provider` | `tier` (≤8 accents)
- `surface`: `flat` | `gradient` | `glass` | `hatch` · `iconStyle`: `brand` | `vector` | `none` · `elevation`: `0..3` · `fontPreset`: `auto` | `sketch` | `technical` | `editorial` | `mono-tech`
- `layout`: `"dag-auto"` | `"dag-lr"` | `"dag-tb"` | `"radial"` | `"grid"` | `"bento"` (`colSpan`/`rowSpan`)
- `canvasBg`: `plain` | `dot-grid` | `grid` | `blueprint` · `target`: `article` | `docs` | `slide` | `wide` | `og`
- `header`: `{"title","subtitle","badge","color"}` · `footer`: `{"text","right"}` · `autoLegend`: `true | "bottom" | "right"`

## High-Signal Elements & Macros
- `node` + `preset` (452 presets: `aws-*`, `gcp-*`, `azure-*`, `ai-agent`, `llm-core`, `mcp-server`, `vector-db`, `postgres`, `redis`, `kafka`...) + `variant`: `silhouette` | `tile` | `card` | `badge` | `iso`
- Production card anatomy: `metrics: [["p99","6ms"]]`, `tech: ["Go","gRPC"]`, `statusDot: "healthy"|"degraded"|"down"|"beta"`, `ribbon: "v2.4"`, `replicas: 3`, `glow: true`, `ports: {"left":["HTTP"],"right":["SQL"]}` (`api:HTTP -> orders:HTTP`)
- Systems & 2.5D macros: `context_window`, `packet` (bit ruler), `radar` (Tech Radar), `datastruct` (`btree`/`lsm-levels`/`linked-list`/`ring-buffer`/`hash-table`), `isoscene` (2.5D dimetric multi-tier cloud planes + prisms + risers)
- Diagrams: `sequence`, `swimlane`, `state`, `entity` (field anchors `orders.user_id -> users.id`), `frame`/`cloudzone` (`contains`), `boundary` (`between`), `code`, `trace`, `sankey`, `funnel`, `matrix`, `wireframe`, `gantt`, `mindmap`
- Connectors: `route`: `auto` | `astar` | `spline` | `hv` | `hvh` | `u-top` | `u-bottom`; `edgeKind`: `sync` | `async` | `stream` | `mtls` | `realtime` | `replication` | `fallback` | `error`; `labelStyle: "auto-halo"`; `trunk` (metro bus); `fanout`/`fanin`/`pair`; `jump: true`; `animate: "flow"|"pulse"|"steps"|"packets"`

## 9-Line Pre-Render Checklist
1. Every arrow carries a real fact; drop empty replies.
2. No unrequested actors unless needed by a step.
3. Tallest column ≤ 7 rows; width ≤ 700u (`article`) or use `wide`/`docs`.
4. Decisions: 1 outgoing edge per side; targets on those sides.
5. Keep ≥48–60u corridors between blocks sharing parallel wires.
6. Free labels on straight segments, ≥12u clear of frames/lifelines/axes.
7. ≤3 accents + `muted` frames, or one hue per `category` (`hatch`/`colorful`); `err` only for broken/failed.
8. Real values (`TTL 60s`, `429`), no placeholders; gloss unfamiliar terms.
9. Validate (`validate_spec` / `--dry-run --strict`), auto-fix (`autofix_spec`), inspect Light & Dark PNGs.
"""

_SCHEMA_COMPACT_CACHE: dict[str, str] = {}


def _read_resource(uri: str) -> tuple[dict | None, tuple[int, str] | None]:
    """Resolve an MCP `resources/read` URI into `(result_dict, error_tuple)`."""
    if not isinstance(uri, str) or not uri.strip() or '\x00' in uri:
        return None, (-32602, 'Invalid params: uri must be a non-empty string without NUL bytes')
    u = uri.strip()

    if u == 've://templates':
        entries = _scan_example_templates()
        body = {
            'count': len(entries),
            'templates': [_public_template_meta(e) for e in entries],
        }
        return {
            'contents': [{
                'uri': u,
                'mimeType': 'application/json',
                'text': json.dumps(body, ensure_ascii=False, separators=(',', ':')),
            }],
        }, None

    if u.startswith('ve://templates/'):
        raw_stem = u[len('ve://templates/'):]
        if (
            not raw_stem
            or '/' in raw_stem
            or '\\' in raw_stem
            or '..' in raw_stem
            or raw_stem.startswith('.')
            or not _TEMPLATE_STEM_RE.fullmatch(raw_stem)
        ):
            return None, (-32602, f'Invalid template URI stem: {u}')
        clean_stem = raw_stem[:-5] if raw_stem.lower().endswith('.json') else raw_stem
        if not clean_stem or clean_stem.startswith('.') or '..' in clean_stem:
            return None, (-32602, f'Invalid template URI stem: {u}')
        examples_dir = (pathlib.Path(_vc.ROOT) / 'examples').resolve()
        if not examples_dir.is_dir():
            return None, (-32002, f'Resource not found: {u}')
        try:
            resolved = FSG.resolve_confined_path(
                f'{clean_stem}.json',
                base_dir=examples_dir,
                root_dir=examples_dir,
                label='template resource',
            )
            if not resolved.is_file():
                return None, (-32002, f'Resource not found: {u}')
            raw_bytes = FSG.open_readonly_nofollow(resolved, max_bytes=2 * 1024 * 1024)
            text = raw_bytes.decode('utf-8')
        except ValueError as exc:
            return None, (-32602, f'Invalid template resource URI ({u}): {exc}')
        except (OSError, UnicodeDecodeError):
            return None, (-32002, f'Resource not found: {u}')
        return {
            'contents': [{
                'uri': u,
                'mimeType': 'application/json',
                'text': text,
            }],
        }, None

    if u == 've://strategies':
        text = _read_repo_text_confined((
            ('references', 'visual-strategies.md'),
            ('references', 'strategies.md'),
        )) or _FALLBACK_STRATEGIES_MD
        return {
            'contents': [{
                'uri': u,
                'mimeType': 'text/markdown',
                'text': text,
            }],
        }, None

    if u == 've://schema':
        text = _read_repo_text_confined((('assets', 'spec.schema.json'),))
        if text is None:
            return None, (-32002, f'Resource not found: {u}')
        # Compact JSON serialization saves ~27% tokens while remaining 100% semantically identical
        ck = str(hash(text))
        compact_text = _SCHEMA_COMPACT_CACHE.get(ck)
        if compact_text is None:
            try:
                compact_text = json.dumps(json.loads(text), ensure_ascii=False, separators=(',', ':'))
            except json.JSONDecodeError:
                compact_text = text
            _SCHEMA_COMPACT_CACHE.clear()
            _SCHEMA_COMPACT_CACHE[ck] = compact_text
        return {
            'contents': [{
                'uri': u,
                'mimeType': 'application/schema+json',
                'text': compact_text,
            }],
        }, None

    if u == 've://cheatsheet':
        return {
            'contents': [{
                'uri': u,
                'mimeType': 'text/markdown',
                'text': _COMPACT_CHEATSHEET_MD,
            }],
        }, None

    return None, (-32002, f'Resource not found: {u}')


def _get_prompt(name: str, arguments: dict) -> tuple[dict | None, tuple[int, str] | None]:
    """Render one of the curated MCP prompts into `(result_dict, error_tuple)`."""
    if not isinstance(name, str) or name not in _PROMPT_NAMES:
        return None, (-32602, f'Unknown prompt: {name!r}')
    if not isinstance(arguments, dict):
        return None, (-32602, 'Prompt arguments must be a JSON object')

    prompt_meta = next(p for p in PROMPTS if p['name'] == name)

    if name == 'draw-figure':
        topic = arguments.get('topic')
        if not isinstance(topic, str) or not topic.strip():
            return None, (-32602, 'Missing required prompt argument: topic')
        topic_s = topic.strip()

        style = arguments.get('style')
        style_s = None
        if style is not None:
            if not isinstance(style, str) or style.strip() not in STYLES:
                return None, (-32602, f"Invalid style {style!r}; expected one of: {', '.join(STYLES)}")
            style_s = style.strip()

        layout = arguments.get('layout')
        layout_s = None
        if layout is not None:
            if not isinstance(layout, str) or not layout.strip():
                return None, (-32602, 'layout must be a non-empty string')
            layout_s = layout.strip()

        open_look = '' if style_s else 'the look (`hatch`, `colorful`, `sketch`, `polished`) '
        lines = [
            f'Draw a publication-grade Excalidraw figure explaining: {topic_s}',
            '',
            'Follow this closed-loop workflow using the drawing-excalidraw-figures MCP tools & resources:',
            f'1. If the reader, the scope, {open_look}or a number that carries the figure is unclear, ask the user once, before drawing: at most 3 questions, each with 2-4 concrete suggestions, the recommended one first. If all is clear, or nobody can answer, go on with the recommended options and list them as assumptions at the end.',
            '2. Read `ve://strategies` and `ve://cheatsheet` if needed, then pick the matching visual strategy and reader level.',
            '3. Call `get_template` (list or fuzzy search) to start from an idiomatic template rather than a blank spec.',
            '4. Call `search_presets` to choose real semantic presets/logos/icons (never draw databases, queues, caches, or gateways as generic boxes).',
            '5. Author a self-contained spec JSON with concrete real values and crisp edge labels. Architecture, cloud and platform figures: `"style": "hatch"` (blocks with icons) or `"colorful"` (text boxes) and a `category` per block, one hue per category. Other figures: `ink` + <=3 accents (`hot`, `l4`, `node`, `warn`, `err`).',
        ]
        if layout_s:
            lines.append(f'   - Use layout: `"{layout_s}"`.')
        else:
            lines.append('   - Prefer `"layout": "dag-auto"` (or `"dag-lr"` / `"dag-tb"`) for node-edge graphs.')
        if style_s:
            lines.append(f'   - Render with style: `"{style_s}"`.')
        lines.extend([
            '6. Call `polish_and_render` (with `audit_visual=true` and `include_images=true`) to auto-fix geometric warnings, render via the warm daemon, and inspect the attached Light & Dark PNGs.',
            '7. If `visual_qa.ok` is false or anything looks cramped in the PNGs, refine the spec and call `polish_and_render` once more.',
        ])
        return {
            'description': prompt_meta['description'],
            'messages': [{
                'role': 'user',
                'content': {'type': 'text', 'text': '\n'.join(lines)},
            }],
        }, None

    if name == 'fresh-eyes-review':
        topic = arguments.get('topic')
        spec_path = arguments.get('spec_path')
        if topic is not None and not isinstance(topic, str):
            return None, (-32602, 'topic must be a string')
        if spec_path is not None and not isinstance(spec_path, str):
            return None, (-32602, 'spec_path must be a string')

        header = 'Conduct a rigorous fresh-eyes review of this Excalidraw diagram'
        if isinstance(topic, str) and topic.strip():
            header += f' about "{topic.strip()}"'
        if isinstance(spec_path, str) and spec_path.strip():
            header += f' (`{spec_path.strip()}`)'
        header += '.'

        text = '\n'.join([
            header,
            '',
            'Checklist to evaluate:',
            '1. **Static & Auto-Fix Check:** Run `validate_spec` (strict=true) and inspect any geometric lint warnings (tight boxes, overlaps, arrow crossings, label collisions).',
            '2. **Visual QA & Light/Dark Inspection:** Run `polish_and_render` or `audit_visual` with `include_images=true` and visually inspect BOTH Light and Dark PNG renders for edge clipping, contrast, margin balance, and font legibility.',
            '3. **Semantic Fidelity:** Confirm every database, cache, queue, gateway, and actor uses its semantic preset/shape family rather than generic rectangles.',
            '4. **Clarity & Concrete Facts:** Verify every arrow carries a real payload/action/status, <=3 accents are used consistently, unfamiliar terms are glossed, and there are no placeholder labels.',
            '5. **Actionable Diff:** Output a concise list of prioritized fixes and apply them directly if edits are requested.',
        ])
        return {
            'description': prompt_meta['description'],
            'messages': [{
                'role': 'user',
                'content': {'type': 'text', 'text': text},
            }],
        }, None

    # name == 'architecture-diff'
    base_ref = arguments.get('base_ref')
    head_ref = arguments.get('head_ref')
    source_path = arguments.get('source_path')
    for k, v in (('base_ref', base_ref), ('head_ref', head_ref), ('source_path', source_path)):
        if v is not None and not isinstance(v, str):
            return None, (-32602, f'{k} must be a string')

    base_s = base_ref.strip() if isinstance(base_ref, str) and base_ref.strip() else 'baseline'
    head_s = head_ref.strip() if isinstance(head_ref, str) and head_ref.strip() else 'current'
    src_s = source_path.strip() if isinstance(source_path, str) and source_path.strip() else None

    lines = [
        f'Generate a color-coded architecture diff comparing `{base_s}` -> `{head_s}`'
        + (f' for `{src_s}`' if src_s else '') + '.',
        '',
        'Workflow:',
        '1. Obtain the baseline and updated specs or architecture sources (spec JSON, Mermaid, Docker Compose, SQL, K8s, GitHub Actions, Prisma, OpenAPI, or Terraform).',
        '2. Call `diff_diagrams` with `old_spec`/`old_source` and `new_spec`/`new_source` to produce the color-coded diff spec, structured summary, and Markdown change report.',
        '3. Call `polish_and_render` on the resulting diff spec with `audit_visual=true` and `include_images=true` to produce clean Light & Dark visual previews.',
        '4. Summarize added, removed, and modified components/connections alongside any architectural risks or breaking changes.',
    ]
    return {
        'description': prompt_meta['description'],
        'messages': [{
            'role': 'user',
            'content': {'type': 'text', 'text': '\n'.join(lines)},
        }],
    }, None


# ───────────────────────── MCP JSON-RPC Server Core ─────────────────────────
class MCPServer:
    """Pure-Python JSON-RPC 2.0 MCP protocol handler (testable both in-process and over stdio)."""

    def __init__(self, *, name: str = SERVER_NAME, version: str = SERVER_VERSION):
        self.name = name
        self.version = version
        self.initialized = False

    @staticmethod
    def _ok(req_id, result: dict) -> dict:
        return {'jsonrpc': '2.0', 'id': req_id, 'result': result}

    @staticmethod
    def _err(req_id, code: int, message: str, data=None) -> dict:
        err: dict = {'code': code, 'message': message}
        if data is not None:
            err['data'] = data
        return {'jsonrpc': '2.0', 'id': req_id, 'error': err}

    def handle_message(self, msg) -> dict | None:
        """Process a decoded JSON-RPC 2.0 message dict; return a response dict or None for notifications."""
        if not isinstance(msg, dict):
            return self._err(None, -32600, 'Invalid Request: message must be a JSON object')

        if msg.get('jsonrpc') != '2.0':
            return self._err(msg.get('id'), -32600, 'Invalid Request: jsonrpc must be "2.0"')

        method = msg.get('method')
        if not isinstance(method, str) or not method:
            return self._err(msg.get('id'), -32600, 'Invalid Request: missing method')

        is_notification = 'id' not in msg
        req_id = msg.get('id')
        params = msg.get('params')
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            if is_notification:
                return None
            return self._err(req_id, -32602, 'Invalid params: params must be an object')

        if method == 'initialize':
            proto = params.get('protocolVersion') or DEFAULT_PROTOCOL_VERSION
            self.initialized = True
            if is_notification:
                return None
            return self._ok(req_id, {
                'protocolVersion': str(proto),
                'capabilities': {'tools': {}, 'resources': {}, 'prompts': {}},
                'serverInfo': {'name': self.name, 'version': self.version},
            })

        if method in ('notifications/initialized', 'notifications/cancelled'):
            return None

        if method == 'ping':
            return None if is_notification else self._ok(req_id, {})

        if method == 'resources/list':
            if is_notification:
                return None
            return self._ok(req_id, {'resources': RESOURCES})

        if method == 'resources/templates/list':
            if is_notification:
                return None
            return self._ok(req_id, {'resourceTemplates': RESOURCE_TEMPLATES})

        if method == 'resources/read':
            if is_notification:
                return None
            res_body, err_info = _read_resource(params.get('uri'))
            if err_info is not None:
                return self._err(req_id, err_info[0], err_info[1])
            return self._ok(req_id, res_body)

        if method == 'prompts/list':
            if is_notification:
                return None
            return self._ok(req_id, {'prompts': PROMPTS})

        if method == 'prompts/get':
            if is_notification:
                return None
            p_args = params.get('arguments')
            if p_args is None:
                p_args = {}
            res_body, err_info = _get_prompt(params.get('name'), p_args)
            if err_info is not None:
                return self._err(req_id, err_info[0], err_info[1])
            return self._ok(req_id, res_body)

        if method == 'tools/list':
            if is_notification:
                return None
            return self._ok(req_id, {'tools': TOOLS})

        if method == 'tools/call':
            if is_notification:
                return None
            tname = params.get('name')
            targs = params.get('arguments')
            if targs is None:
                targs = {}
            if not isinstance(tname, str) or tname not in _TOOL_NAMES:
                return self._err(req_id, -32602, f'Unknown tool: {tname!r}')
            if not isinstance(targs, dict):
                return self._err(req_id, -32602, 'Tool arguments must be a JSON object')

            # Never let any helper write stray output to stdout
            with contextlib.redirect_stdout(sys.stderr):
                try:
                    if tname == 'validate_spec':
                        payload, is_err = _tool_validate_spec(targs)
                    elif tname == 'search_presets':
                        payload, is_err = _tool_search_presets(targs)
                    elif tname == 'import_source':
                        payload, is_err = _tool_import_source(targs)
                    elif tname == 'render_diagram':
                        payload, is_err = _tool_render_diagram(targs)
                    elif tname == 'autofix_spec':
                        payload, is_err = _tool_autofix_spec(targs)
                    elif tname == 'diff_diagrams':
                        payload, is_err = _tool_diff_diagrams(targs)
                    elif tname == 'scan_repository':
                        payload, is_err = _tool_scan_repository(targs)
                    elif tname == 'audit_visual':
                        payload, is_err = _tool_audit_visual(targs)
                    elif tname == 'get_template':
                        payload, is_err = _tool_get_template(targs)
                    elif tname == 'polish_and_render':
                        payload, is_err = _tool_polish_and_render(targs)
                    else:  # pragma: no cover
                        return self._err(req_id, -32602, f'Unknown tool: {tname!r}')
                except (Exception, SystemExit) as exc:
                    payload, is_err = {'ok': False, 'errors': [f'{type(exc).__name__}: {exc}']}, True

            images: list[dict] = []
            if isinstance(payload, dict) and '_mcp_images' in payload:
                payload = dict(payload)
                raw_imgs = payload.pop('_mcp_images')
                if isinstance(raw_imgs, list):
                    images = [
                        img for img in raw_imgs
                        if isinstance(img, dict)
                        and img.get('type') == 'image'
                        and isinstance(img.get('data'), str)
                        and isinstance(img.get('mimeType'), str)
                    ]

            content: list[dict] = [{'type': 'text', 'text': json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}]
            content.extend(images)

            return self._ok(req_id, {
                'content': content,
                'structuredContent': payload,
                'isError': bool(is_err),
            })

        if method.startswith('notifications/'):
            return None

        if is_notification:
            return None
        return self._err(req_id, -32601, f'Method not found: {method}')


# ───────────────────────── Dual-Framing Stdio Loop ─────────────────────────
def _read_exact(stream, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


def read_frame(in_stream) -> tuple[str | None, bytes | None]:
    """Read one JSON-RPC message from `in_stream`, auto-detecting `'lsp'` vs `'ndjson'` framing.

    Returns `(framing, raw_json_bytes)` or `(None, None)` at EOF.
    Raises `FrameTooLargeError` if `Content-Length` or an NDJSON line exceeds `MAX_CONTENT_LENGTH`.
    """
    while True:
        line = in_stream.readline(MAX_CONTENT_LENGTH + 1)
        if not line:
            return None, None
        if len(line) > MAX_CONTENT_LENGTH and not line.endswith(b'\n'):
            raise FrameTooLargeError(
                f'Frame exceeds maximum size of {MAX_CONTENT_LENGTH} bytes', framing='ndjson'
            )
        stripped = line.strip()
        if not stripped:
            continue

        low = stripped.lower()
        if low.startswith(b'content-length:') or low.startswith(b'content-type:'):
            headers: dict[str, str] = {}
            cur_line = line
            header_count = 0
            while True:
                s = cur_line.strip()
                if not s:
                    break
                header_count += 1
                if header_count > 64:
                    raise FrameTooLargeError('Too many framing headers', framing='lsp')
                if b':' in s:
                    k, v = s.split(b':', 1)
                    headers[k.decode('ascii', errors='replace').strip().lower()] = (
                        v.decode('ascii', errors='replace').strip()
                    )
                cur_line = in_stream.readline(MAX_CONTENT_LENGTH + 1)
                if not cur_line:
                    return None, None
                if len(cur_line) > MAX_CONTENT_LENGTH and not cur_line.endswith(b'\n'):
                    raise FrameTooLargeError(
                        f'Header line exceeds maximum size of {MAX_CONTENT_LENGTH} bytes', framing='lsp'
                    )
            cl_str = headers.get('content-length')
            if cl_str is None or not (cl_str.isascii() and cl_str.isdigit()):
                return 'lsp', b''
            cl = int(cl_str)
            if cl > MAX_CONTENT_LENGTH:
                raise FrameTooLargeError(
                    f'Content-Length {cl} exceeds maximum of {MAX_CONTENT_LENGTH} bytes', framing='lsp'
                )
            if cl == 0:
                return 'lsp', b''
            body = _read_exact(in_stream, cl)
            if len(body) < cl:
                return None, None
            return 'lsp', body

        if len(stripped) > MAX_CONTENT_LENGTH:
            raise FrameTooLargeError(
                f'Frame exceeds maximum size of {MAX_CONTENT_LENGTH} bytes', framing='ndjson'
            )
        return 'ndjson', stripped


def write_frame(out_stream, framing: str, obj: dict) -> None:
    """Write a JSON-RPC response in either `'lsp'` (`Content-Length`) or `'ndjson'` framing."""
    raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    if framing == 'lsp':
        header = f'Content-Length: {len(raw)}\r\n\r\n'.encode('ascii')
        out_stream.write(header + raw)
    else:
        out_stream.write(raw + b'\n')
    out_stream.flush()


def serve_stdio(in_stream=None, out_stream=None, server: MCPServer | None = None) -> int:
    """Run the blocking stdio JSON-RPC 2.0 loop until EOF."""
    inp = in_stream if in_stream is not None else sys.stdin.buffer
    out = out_stream if out_stream is not None else sys.stdout.buffer
    srv = server if server is not None else MCPServer()

    try:
        while True:
            try:
                framing, payload = read_frame(inp)
            except FrameTooLargeError as exc:
                write_frame(out, exc.framing, srv._err(None, -32600, f'Invalid Request: {exc}'))
                break
            if framing is None or payload is None:
                break
            try:
                msg = json.loads(payload.decode('utf-8'))
            except Exception as exc:
                write_frame(out, framing, srv._err(None, -32700, f'Parse error: {exc}'))
                continue

            resp = srv.handle_message(msg)
            if resp is not None:
                write_frame(out, framing, resp)
    except BrokenPipeError:
        return 0
    return 0


def main() -> int:
    try:
        return serve_stdio()
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f'mcp_server fatal error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
