#!/usr/bin/env python3
"""Zero-dependency stdio JSON-RPC 2.0 MCP Server for `drawing-excalidraw-figures`.

Runnable directly via:
    python3 scripts/mcp_server.py

Auto-detects BOTH framing conventions per incoming message and responds in matching framing:
  - LSP-style `Content-Length: N\\r\\n\\r\\n<body>` framing
  - Newline-delimited JSON-RPC (`<json>\\n`, MCP stdio transport)

All diagnostic output goes strictly to `stderr`; `stdout` is reserved exclusively for
JSON-RPC protocol frames.

Exposed MCP tools:
  1. `validate_spec`   — schema + build + static geometric lint (zero Chromium)
  2. `search_presets`  — search all 258 presets (+85 aliases), 194 brand logos, 188 icons, 20 families
  3. `import_source`   — convert Mermaid / Compose / SQL / K8s / GHA / Prisma / OpenAPI / Terraform to spec JSON
  4. `render_diagram`  — isolated `RenderContext` render via `ve_render.render_spec` (supports `animate` & `audit_visual`)
  5. `autofix_spec`    — iteratively auto-repair geometric lint warnings without Chromium
  6. `diff_diagrams`   — color-coded architecture diff spec, structured summary, and Markdown report
  7. `scan_repository` — zero-dependency repo-to-architecture Living Architecture Pack generator
  8. `audit_visual`    — pixel-level Visual QA probe for single PNG or Light/Dark PNG pair
"""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import stat
import sys
import tempfile

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_autofix as VAF  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_diff as VDIFF  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_lint as _vl  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_scanner as VSCAN  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402
from ve_core import STYLES, Loi, RenderContext, build_spec  # noqa: E402

SERVER_NAME = 'drawing-excalidraw-figures'
SERVER_VERSION = '2.0.0'
DEFAULT_PROTOCOL_VERSION = '2024-11-05'
MAX_CONTENT_LENGTH = 16 * 1024 * 1024
_SAFE_NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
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
        'description': (
            'Validate an Excalidraw figure spec (JSON object or string) without launching Chromium: '
            'runs strict schema validation, macro/auto-layout compilation, and pure-Python geometric linting.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'spec': {
                    'description': 'Spec JSON object or JSON string containing "elements".',
                    'oneOf': [{'type': 'object'}, {'type': 'string'}],
                },
                'strict': {
                    'type': 'boolean',
                    'description': 'Treat warnings and unknown keys as hard errors.',
                    'default': False,
                },
            },
            'required': ['spec'],
        },
    },
    {
        'name': 'search_presets',
        'description': (
            'Search across all 258 technical presets (+85 aliases), 194 offline brand SVG logos, '
            '188 hand-drawn vector icons, and 20 semantic shape families.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'query': {
                    'type': 'string',
                    'description': 'Search keyword (e.g. "postgres", "kafka", "cache", "gateway", "aws"). Empty lists top items.',
                    'default': '',
                },
                'domain': {
                    'type': 'string',
                    'description': 'Optional domain filter substring (e.g. "Databases", "Observability", "AI").',
                },
                'kind': {
                    'type': 'string',
                    'enum': ['presets', 'logos', 'icons', 'all'],
                    'default': 'all',
                    'description': 'Which catalog(s) to search.',
                },
                'limit': {
                    'type': 'integer',
                    'minimum': 1,
                    'maximum': 200,
                    'default': 25,
                    'description': 'Maximum results returned per category.',
                },
            },
        },
    },
    {
        'name': 'import_source',
        'description': (
            'Convert Mermaid (flowchart/sequence), Docker Compose YAML, SQL DDL, Kubernetes YAML, '
            'GitHub Actions workflows, Prisma schemas, OpenAPI/Swagger specs, or Terraform HCL/JSON '
            'into an idiomatic, schema-valid Excalidraw diagram spec JSON.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'source': {
                    'type': 'string',
                    'description': (
                        'Raw Mermaid, Docker Compose, SQL DDL, Kubernetes YAML, GitHub Actions YAML, '
                        'Prisma schema, OpenAPI/Swagger, or Terraform HCL/JSON source text.'
                    ),
                },
                'format': {
                    'type': 'string',
                    'enum': list(VI.SUPPORTED_FORMATS),
                    'default': 'auto',
                    'description': 'Source format (or "auto" to auto-detect across all 8 formats).',
                },
                'title': {
                    'type': 'string',
                    'description': 'Optional diagram title.',
                },
                'filename': {
                    'type': 'string',
                    'description': 'Optional source filename hint for auto-detection.',
                },
            },
            'required': ['source'],
        },
    },
    {
        'name': 'render_diagram',
        'description': (
            'Compile and render an Excalidraw figure spec cleanly in an isolated RenderContext '
            'to .excalidraw, tokenized .svg (optionally animated), and light/dark PNGs (or fast dry_run validation).'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'spec': {
                    'description': 'Spec JSON object or JSON string.',
                    'oneOf': [{'type': 'object'}, {'type': 'string'}],
                },
                'out_dir': {
                    'type': 'string',
                    'description': 'Output directory path (defaults to a temporary directory).',
                },
                'name': {
                    'type': 'string',
                    'default': 'figure',
                    'description': 'Base filename stem for emitted outputs.',
                },
                'style': {
                    'type': 'string',
                    'enum': list(STYLES),
                    'description': 'Rendering style override (sketch, clean, blueprint).',
                },
                'palette': {
                    'description': 'Color palette name (default, warm, slate, ocean, pastel) or custom inline object.',
                    'oneOf': [{'type': 'string'}, {'type': 'object'}],
                },
                'scale': {
                    'type': 'number',
                    'minimum': 0.5,
                    'maximum': 4.0,
                    'default': 1.0,
                    'description': 'PNG device scale factor (e.g. 2 for HiDPI).',
                },
                'svg_only': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Skip PNG screenshots and emit only .svg + .excalidraw.',
                },
                'standalone': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Inline scoped light/dark CSS tokens inside the emitted SVG.',
                },
                'animate': {
                    'description': 'Optional CSS animation mode ("flow", "pulse", "steps", or true for "flow") applied to the rendered SVG.',
                    'oneOf': [
                        {'type': 'string', 'enum': ['flow', 'pulse', 'steps']},
                        {'type': 'boolean'},
                    ],
                },
                'dry_run': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Run full validation + static geometric lint without launching Chromium.',
                },
                'strict': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Fail if any warnings or unknown keys are present.',
                },
                'include_svg': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Include the raw SVG string in the JSON response.',
                },
                'audit_visual': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Run pixel-level Visual QA audit on rendered Light/Dark PNGs and include visualAudit in the response.',
                },
            },
            'required': ['spec'],
        },
    },
    {
        'name': 'autofix_spec',
        'description': (
            'Iteratively auto-repair geometric lint warnings (tight boxes, sibling overlaps, negative coordinates, '
            'colliding arrow labels/routes, free-text collisions) in an Excalidraw spec JSON without launching Chromium.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'spec': {
                    'description': 'Spec JSON object or JSON string containing "elements".',
                    'oneOf': [{'type': 'object'}, {'type': 'string'}],
                },
                'max_rounds': {
                    'type': 'integer',
                    'minimum': 1,
                    'maximum': 10,
                    'default': 4,
                    'description': 'Maximum iterative lint-and-repair rounds.',
                },
                'aggressive': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Allow more aggressive dx/dy node nudging to clear stubborn collisions.',
                },
            },
            'required': ['spec'],
        },
    },
    {
        'name': 'diff_diagrams',
        'description': (
            'Diff two architectures (native Excalidraw spec JSON or any supported source format: '
            'Mermaid, Compose, SQL, K8s, GHA, Prisma, OpenAPI, Terraform) in-memory and return '
            'a color-coded diff spec, structured summary, and Markdown report.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'old_spec': {
                    'description': 'Baseline diagram spec (JSON object or JSON string).',
                    'oneOf': [{'type': 'object'}, {'type': 'string'}],
                },
                'old_source': {
                    'type': 'string',
                    'description': 'Baseline architecture source text (Mermaid/Compose/SQL/K8s/GHA/Prisma/OpenAPI/Terraform).',
                },
                'new_spec': {
                    'description': 'Updated diagram spec (JSON object or JSON string).',
                    'oneOf': [{'type': 'object'}, {'type': 'string'}],
                },
                'new_source': {
                    'type': 'string',
                    'description': 'Updated architecture source text (Mermaid/Compose/SQL/K8s/GHA/Prisma/OpenAPI/Terraform).',
                },
                'format': {
                    'type': 'string',
                    'enum': ['auto', 'json', *[f for f in VI.SUPPORTED_FORMATS if f != 'auto']],
                    'default': 'auto',
                    'description': 'Optional source format override for old_source / new_source.',
                },
                'hide_unchanged': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Hide unchanged nodes while retaining immediate neighbors of changed edges.',
                },
                'title': {
                    'type': 'string',
                    'description': 'Optional title for the diff diagram and Markdown report.',
                },
            },
        },
    },
    {
        'name': 'scan_repository',
        'description': (
            'Scan a local code repository (100% pure Python, zero Chromium) to extract tech stack, '
            'module dependencies, and infra/schema artifacts into a validated Living Architecture Pack '
            '(overview, module-deps, erd, ci-cd, infra, api) plus an ARCHITECTURE.md index.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'repo_dir': {
                    'type': 'string',
                    'description': 'Path to a local repository directory within allowed scan roots.',
                },
                'max_modules': {
                    'type': 'integer',
                    'minimum': 2,
                    'maximum': 40,
                    'default': 14,
                    'description': 'Maximum nodes in the module-deps DAG before grouping by package (clamped 2..40).',
                },
                'include_diagrams': {
                    'type': 'array',
                    'items': {'type': 'string', 'enum': list(VSCAN.VALID_DIAGRAM_SLUGS)},
                    'description': 'Optional subset of diagram slugs to generate (overview, module-deps, erd, ci-cd, infra, api).',
                },
                'include_specs': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Include full generated diagram spec JSON objects in the response.',
                },
            },
            'required': ['repo_dir'],
        },
    },
    {
        'name': 'audit_visual',
        'description': (
            'Run pixel-level Visual QA audit (edge clipping, whitespace, margin balance, real rendered '
            'WCAG 2.1 contrast, and 0-100 score) on a single rendered PNG or a Light/Dark PNG pair '
            '(100% pure Python, zero Pillow/Chromium).'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'light_png': {
                    'type': 'string',
                    'description': 'Path to a rendered PNG (or the light-theme PNG when auditing a Light/Dark pair).',
                },
                'dark_png': {
                    'type': 'string',
                    'description': 'Optional path to the dark-theme PNG to audit as a Light/Dark pair.',
                },
            },
            'required': ['light_png'],
        },
    },
]

_TOOL_NAMES = {t['name'] for t in TOOLS}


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
    schema_errs, schema_warns = VS.validate_spec(spec_dict, _vc, strict_keys=strict)
    if schema_errs:
        return {
            'ok': False,
            'elements': 0,
            'errors': schema_errs,
            'warnings': schema_warns,
        }, False

    try:
        ctx = RenderContext.from_spec(spec_dict)
        built = build_spec(spec_dict, ctx=ctx, strict=strict, validate=False)
        sk, raw, hinh, lint_arrows, goc = built['precomputed']
        conv = _vl._synth_conv(sk, raw)
        cung, nhac = _vl.soat(
            conv, hinh, lint_arrows, goc, sk, built['strategy'], spec_raw=built['elements'], ctx=ctx
        )
    except Loi as exc:
        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
        return {
            'ok': False,
            'elements': 0,
            'errors': [msg],
            'warnings': schema_warns,
        }, False

    warns = list(built['warnings']) + list(nhac)
    ok = (not cung and not warns) if strict else (not cung)
    return {
        'ok': ok,
        'elements': len(sk) + len(raw),
        'style': ctx.style,
        'palette': (ctx.palette or {}).get('name', 'default'),
        'errors': cung,
        'warnings': warns,
    }, False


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
    kind = str(args.get('kind') or 'all').strip().lower()
    if kind not in ('presets', 'logos', 'icons', 'all'):
        return {'ok': False, 'errors': [f"invalid kind '{kind}' (use: presets logos icons all)"]}, True
    try:
        limit = max(1, min(200, int(args.get('limit', 25))))
    except (TypeError, ValueError):
        return {'ok': False, 'errors': ['limit must be an integer']}, True

    # Reverse alias index: canonical preset -> list of aliases
    aliases_by_preset: dict[str, list[str]] = {}
    for alias, canon in VC.PRESET_ALIASES.items():
        aliases_by_preset.setdefault(canon, []).append(alias)

    # Family summary (20 semantic shape families)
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
            if domain_filter and domain_filter not in dom.lower():
                continue
            al = sorted(aliases_by_preset.get(pkey, ()))
            extras = [label, fam, dom, str(props.get('kind', '')), str(props.get('icon', ''))] + al
            sc = _score_match(q_low, pkey, extras)
            if sc > 0:
                entry = {
                    'preset': pkey,
                    'family': fam,
                    'kind': props.get('kind'),
                    'label': label,
                    'domain': dom,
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

    # Reject direct symlink target unless it is an allowed OS root alias (e.g. macOS `/tmp` -> `/private/tmp`)
    try:
        st_direct = os.lstat(raw_abs)
    except FileNotFoundError:
        st_direct = None
    except OSError as exc:
        raise ValueError(f'invalid out_dir {raw_out_dir!r}: {exc}') from exc
    if st_direct is not None and stat.S_ISLNK(st_direct.st_mode):
        if not _is_ancestor_or_equal(raw_abs, raw_roots):
            raise ValueError(f'refusing to write outputs to symlink out_dir: {raw_out_dir}')

    resolved = raw_abs.resolve()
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

    if not any(resolved == root or resolved.is_relative_to(root) for root in resolved_roots):
        raise ValueError(f'out_dir {resolved} is outside allowed MCP output roots')

    # Check every existing path component for user-controlled parent symlinks (ignoring OS root aliases
    # such as macOS `/var -> /private/var` or `/tmp -> /private/tmp` that are ancestors of allowed roots).
    root_ancestors = raw_roots + resolved_roots
    parts = raw_abs.parts
    if parts:
        cur = pathlib.Path(parts[0])
        for part in parts[1:]:
            if part == '..':
                cur = cur.parent
                continue
            if part == '.':
                continue
            cur = cur / part
            try:
                st_cur = os.lstat(cur)
            except FileNotFoundError:
                break
            except OSError as exc:
                raise ValueError(f'invalid out_dir component {cur}: {exc}') from exc
            if stat.S_ISLNK(st_cur.st_mode):
                if (cur == raw_abs and not _is_ancestor_or_equal(raw_abs, raw_roots)) or not _is_ancestor_or_equal(cur, root_ancestors):
                    raise ValueError(f'refusing to traverse symlink in out_dir: {cur}')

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

    try:
        st_direct = os.lstat(raw_abs)
    except FileNotFoundError as exc:
        raise ValueError(f'repo_dir does not exist: {raw_repo_dir}') from exc
    except OSError as exc:
        raise ValueError(f'invalid repo_dir {raw_repo_dir!r}: {exc}') from exc
    if stat.S_ISLNK(st_direct.st_mode):
        if not _is_ancestor_or_equal(raw_abs, raw_roots):
            raise ValueError(f'refusing to scan symlink repo_dir: {raw_repo_dir}')
    elif not stat.S_ISDIR(st_direct.st_mode):
        raise ValueError(f'repo_dir is not a directory: {raw_repo_dir}')

    resolved = raw_abs.resolve()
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

    root_ancestors = raw_roots + resolved_roots
    parts = raw_abs.parts
    if parts:
        cur = pathlib.Path(parts[0])
        for part in parts[1:]:
            if part == '..':
                cur = cur.parent
                continue
            if part == '.':
                continue
            cur = cur / part
            try:
                st_cur = os.lstat(cur)
            except FileNotFoundError:
                break
            except OSError as exc:
                raise ValueError(f'invalid repo_dir component {cur}: {exc}') from exc
            if stat.S_ISLNK(st_cur.st_mode):
                if (cur == raw_abs and not _is_ancestor_or_equal(raw_abs, raw_roots)) or not _is_ancestor_or_equal(cur, root_ancestors):
                    raise ValueError(f'refusing to traverse symlink in repo_dir: {cur}')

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

    try:
        st_direct = os.lstat(raw_abs)
    except FileNotFoundError as exc:
        raise ValueError(f'{label} does not exist: {raw_png_path}') from exc
    except OSError as exc:
        raise ValueError(f'invalid {label} {raw_png_path!r}: {exc}') from exc
    if stat.S_ISLNK(st_direct.st_mode):
        raise ValueError(f'refusing to read symlink {label}: {raw_png_path}')
    if not stat.S_ISREG(st_direct.st_mode):
        raise ValueError(f'{label} is not a regular file: {raw_png_path}')

    resolved = raw_abs.resolve()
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

    for secret_dir in _mcp_sensitive_home_prefixes():
        if resolved == secret_dir or resolved.is_relative_to(secret_dir):
            raise ValueError(f'refusing to read restricted credential path for {label}: {resolved}')

    resolved_roots, raw_roots = _mcp_allowed_out_roots()
    if not resolved_roots:
        raise ValueError('VE_MCP_ALLOWED_OUT_ROOTS contains no valid directories')
    if not any(resolved == root or resolved.is_relative_to(root) for root in resolved_roots):
        raise ValueError(f'{label} {resolved} is outside allowed MCP roots')

    root_ancestors = raw_roots + resolved_roots
    parts = raw_abs.parts
    if parts:
        cur = pathlib.Path(parts[0])
        for part in parts[1:]:
            if part == '..':
                cur = cur.parent
                continue
            if part == '.':
                continue
            cur = cur / part
            try:
                st_cur = os.lstat(cur)
            except FileNotFoundError:
                break
            except OSError as exc:
                raise ValueError(f'invalid {label} component {cur}: {exc}') from exc
            if stat.S_ISLNK(st_cur.st_mode):
                if cur == raw_abs or not _is_ancestor_or_equal(cur, root_ancestors):
                    raise ValueError(f'refusing to traverse symlink in {label}: {cur}')

    if not resolved.is_file():
        raise ValueError(f'{label} does not exist as a regular file: {resolved}')
    return resolved


def _tool_render_diagram(args: dict) -> tuple[dict, bool]:
    if 'spec' not in args:
        return {'ok': False, 'errors': ['missing required argument: spec']}, True
    try:
        spec_dict = _parse_spec_arg(args['spec'])
        _guard_mcp_in_memory_spec(spec_dict)
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)], 'warnings': []}, True

    raw_name = args.get('name')
    if raw_name is None:
        name = 'figure'
    elif not isinstance(raw_name, str):
        return {'ok': False, 'errors': ['name must be a string'], 'warnings': []}, True
    else:
        name = raw_name.strip() or 'figure'
    if (
        '\x00' in name
        or '/' in name
        or '\\' in name
        or '..' in name
        or pathlib.Path(name).name != name
        or not _SAFE_NAME_RE.fullmatch(name)
    ):
        return {
            'ok': False,
            'name': name,
            'errors': [
                f"invalid name '{name}': must match [A-Za-z0-9][A-Za-z0-9._-]* "
                f"without '/', '\\\\', '..', or NUL"
            ],
            'warnings': [],
        }, True
    dry_run = bool(args.get('dry_run', False))
    strict = bool(args.get('strict', False))
    standalone = bool(args.get('standalone', False))
    svg_only = bool(args.get('svg_only', False))
    include_svg = bool(args.get('include_svg', True))
    do_audit_visual = bool(args.get('audit_visual', False))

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

    cli_flags: dict = {}
    if args.get('style') is not None:
        cli_flags['--style'] = str(args['style'])
    cli_pal = None
    try:
        safe_pal = _validate_mcp_palette(args.get('palette'))
        if safe_pal is not None:
            cli_pal = VS.load_palette(safe_pal, _vc.chet)
        scale_val = float(args.get('scale', 1.0))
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

    tmp_obj = None
    has_out_dir = 'out_dir' in args and args['out_dir'] is not None
    if has_out_dir:
        try:
            out_dir = _validate_mcp_out_dir(args['out_dir'])
        except ValueError as exc:
            return {'ok': False, 'name': name, 'errors': [str(exc)], 'warnings': []}, True
    else:
        tmp_obj = tempfile.TemporaryDirectory(prefix='ve-mcp-')
        out_dir = pathlib.Path(tmp_obj.name)

    try:
        try:
            rec = _vr.render_spec(
                spec_dict,
                out_dir,
                name=name,
                ctx=ctx,
                standalone=standalone,
                dry_run=dry_run,
                strict=strict,
                quiet=True,
                animate=raw_animate,
            )
        except Loi as exc:
            msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
            return {'ok': False, 'name': name, 'errors': [msg], 'warnings': []}, True
        except (Exception, SystemExit) as exc:
            return {'ok': False, 'name': name, 'errors': [f'{type(exc).__name__}: {exc}'], 'warnings': []}, True

        payload = {
            'ok': bool(rec.get('ok')),
            'name': rec.get('name', name),
            'dryRun': bool(rec.get('dryRun', dry_run)),
            'elements': int(rec.get('elements', 0)),
            'style': rec.get('style', ctx.style),
            'palette': rec.get('palette', (ctx.palette or {}).get('name', 'default')),
            'errors': list(rec.get('errors') or []),
            'warnings': list(rec.get('warnings') or []),
            'outputs': dict(rec.get('outputs') or {}) if args.get('out_dir') else {},
        }
        for k in ('width', 'height', 'scale', 'smallestText'):
            if k in rec:
                payload[k] = rec[k]
        if include_svg and rec.get('svg') is not None:
            payload['svg'] = rec['svg']
        if do_audit_visual and not dry_run and not svg_only:
            rec_outputs = rec.get('outputs') or {}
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
        return payload, False
    finally:
        if tmp_obj is not None:
            tmp_obj.cleanup()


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

    return {
        'ok': True,
        'spec': res.spec,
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
                'capabilities': {'tools': {}},
                'serverInfo': {'name': self.name, 'version': self.version},
            })

        if method in ('notifications/initialized', 'notifications/cancelled'):
            return None

        if method == 'ping':
            return None if is_notification else self._ok(req_id, {})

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
                    else:  # pragma: no cover
                        return self._err(req_id, -32602, f'Unknown tool: {tname!r}')
                except (Exception, SystemExit) as exc:
                    payload, is_err = {'ok': False, 'errors': [f'{type(exc).__name__}: {exc}']}, True

            return self._ok(req_id, {
                'content': [{'type': 'text', 'text': json.dumps(payload, ensure_ascii=False, indent=2)}],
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
