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
  3. `import_source`   — convert Mermaid / Docker Compose / SQL DDL into validated spec JSON
  4. `render_diagram`  — isolated `RenderContext` render via `ve_render.render_spec`
"""
from __future__ import annotations

import contextlib
import json
import pathlib
import re
import sys
import tempfile

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_components as VC  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_lint as _vl  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_schema as VS  # noqa: E402
from ve_core import STYLES, Loi, RenderContext, build_spec  # noqa: E402

SERVER_NAME = 'drawing-excalidraw-figures'
SERVER_VERSION = '2.0.0'
DEFAULT_PROTOCOL_VERSION = '2024-11-05'
MAX_CONTENT_LENGTH = 16 * 1024 * 1024
_SAFE_NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')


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
            'Convert Mermaid (flowchart/sequence), Docker Compose YAML, or SQL DDL (CREATE TABLE) '
            'into an idiomatic, schema-valid Excalidraw diagram spec JSON.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'source': {
                    'type': 'string',
                    'description': 'Raw Mermaid, Docker Compose YAML, or SQL DDL source text.',
                },
                'format': {
                    'type': 'string',
                    'enum': ['mermaid', 'compose', 'sql', 'auto'],
                    'default': 'auto',
                    'description': 'Source format (or "auto" to auto-detect).',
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
            'to .excalidraw, tokenized .svg, and light/dark PNGs (or fast dry_run validation).'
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
                    'description': 'Color palette name (default, warm, slate, ocean, pastel), file path, or custom object.',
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
            },
            'required': ['spec'],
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


def _tool_render_diagram(args: dict) -> tuple[dict, bool]:
    if 'spec' not in args:
        return {'ok': False, 'errors': ['missing required argument: spec']}, True
    try:
        spec_dict = _parse_spec_arg(args['spec'])
    except ValueError as exc:
        return {'ok': False, 'errors': [str(exc)]}, True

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

    cli_flags: dict = {}
    if args.get('style') is not None:
        cli_flags['--style'] = str(args['style'])
    cli_pal = None
    try:
        if args.get('palette') is not None:
            cli_pal = VS.load_palette(args['palette'], _vc.chet)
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
    if args.get('out_dir'):
        out_dir = pathlib.Path(str(args['out_dir'])).resolve()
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
        return payload, False
    finally:
        if tmp_obj is not None:
            tmp_obj.cleanup()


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
                if tname == 'validate_spec':
                    payload, is_err = _tool_validate_spec(targs)
                elif tname == 'search_presets':
                    payload, is_err = _tool_search_presets(targs)
                elif tname == 'import_source':
                    payload, is_err = _tool_import_source(targs)
                elif tname == 'render_diagram':
                    payload, is_err = _tool_render_diagram(targs)
                else:  # pragma: no cover
                    return self._err(req_id, -32602, f'Unknown tool: {tname!r}')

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
