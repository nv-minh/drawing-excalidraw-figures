"""Zero-dependency diagram & telemetry importers (Wave 2 Track B).

Converts five high-value diagram/telemetry formats into idiomatic, schema-valid
Excalidraw diagram specs using 100% Python 3 stdlib + sibling `ve_*` modules:

  - `import_otel`       -- OpenTelemetry OTLP JSON, Jaeger JSON, or flat span arrays -> `t: "trace"` waterfall
  - `import_excalidraw` -- `.excalidraw` JSON scenes -> clean tokenized `ve` spec (nearest theme token snapping)
  - `import_drawio`     -- Draw.io / diagrams.net XML (`<mxfile>` / `<mxGraphModel>`, plain or deflate-compressed)
  - `import_dot`        -- Graphviz DOT (`digraph` / `graph`, `subgraph cluster_*`, attrs) -> `dag-auto` spec
  - `import_dbml`       -- DBML (`Table`, `Ref`, `Enum`, `TableGroup`) -> crow's-foot `entity` ERD

Security & theme invariants:
  - Strictly enforces `MAX_INPUT_BYTES` (4 MiB) input & decompressed output caps.
  - Enforces container/XML/block nesting depth caps (`MAX_YAML_DEPTH`).
  - Rejects `<!DOCTYPE` and `<!ENTITY` before `ElementTree` XML parsing (XXE-safe).
  - Emits ONLY semantic theme tokens from `engine/theme.py` (ZERO raw hex colors).
  - Never emits the middle dot character (U+00B7) in code or generated labels.
"""
from __future__ import annotations

import base64
import html
import json
import math
import pathlib
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from collections import OrderedDict
from typing import Any

_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(_ROOT / 'engine'))

import theme as T  # noqa: E402
import ve_aws_rules as _VAR  # noqa: E402
import ve_components as VC  # noqa: E402
from ve_yaml import MAX_INPUT_BYTES, MAX_YAML_DEPTH  # noqa: E402

MAX_XML_ELEMENTS = 10_000
MAX_DECOMPRESSED_BYTES = MAX_INPUT_BYTES  # 4 MiB hard cap against zip bombs

_XXE_RE = re.compile(r'<!\s*(?:DOCTYPE|ENTITY)\b', re.I)

# Named CSS / Graphviz / Draw.io color words -> canonical semantic theme tokens
_NAMED_COLOR_TOKENS: dict[str, str] = {
    'black': 'ink',
    'charcoal': 'ink',
    'darkgray': 'muted',
    'darkgrey': 'muted',
    'dimgray': 'muted',
    'dimgrey': 'muted',
    'gray': 'muted',
    'grey': 'muted',
    'slate': 'l2',
    'slategray': 'l2',
    'slategrey': 'l2',
    'lightgray': 'line',
    'lightgrey': 'line',
    'silver': 'line',
    'white': 'card',
    'whitesmoke': 'fill-soft',
    'ivory': 'fill-soft',
    'beige': 'fill-soft',
    'red': 'err',
    'crimson': 'err',
    'firebrick': 'err',
    'indianred': 'err',
    'salmon': 'err',
    'lightcoral': 'err',
    'tomato': 'err',
    'rose': 'err',
    'pink': 'hot',
    'hotpink': 'hot',
    'deeppink': 'hot',
    'magenta': 'hot',
    'fuchsia': 'hot',
    'orange': 'warn',
    'darkorange': 'warn',
    'gold': 'warn',
    'amber': 'warn',
    'yellow': 'warn',
    'lightyellow': 'warn',
    'khaki': 'warn',
    'brown': 'heap',
    'sienna': 'heap',
    'chocolate': 'heap',
    'peru': 'heap',
    'tan': 'heap',
    'green': 'node',
    'darkgreen': 'node',
    'forestgreen': 'node',
    'limegreen': 'node',
    'lightgreen': 'node',
    'palegreen': 'node',
    'seagreen': 'node',
    'emerald': 'node',
    'olive': 'node',
    'teal': 'l3',
    'cyan': 'l3',
    'darkcyan': 'l3',
    'lightcyan': 'l3',
    'aqua': 'l3',
    'turquoise': 'l3',
    'mintcream': 'l3',
    'blue': 'l4',
    'royalblue': 'l4',
    'dodgerblue': 'l4',
    'steelblue': 'l4',
    'cornflowerblue': 'l4',
    'deepskyblue': 'l4',
    'skyblue': 'l4',
    'lightblue': 'l4',
    'lightsteelblue': 'l4',
    'aliceblue': 'l4',
    'navy': 'l4',
    'darkblue': 'l4',
    'indigo': 'l7',
    'blueviolet': 'l7',
    'slateblue': 'l7',
    'darkviolet': 'l7',
    'purple': 'l6',
    'mediumpurple': 'l6',
    'violet': 'l6',
    'plum': 'l6',
    'lavender': 'l6',
    'orchid': 'l6',
    'thistle': 'l6',
}

# Stroke/text semantic tokens from engine/theme.py (excluding pure background surfaces)
_STROKE_TOKENS: tuple[str, ...] = (
    'ink', 'muted', 'line', 'l2', 'l3', 'l4', 'l6', 'l7', 'err', 'warn', 'node', 'heap', 'hot',
)

# Valid fill tokens accepted by ve_schema.py (matching T.FILL_TOKENS + soft/ink)
_FILL_TOKENS_ORDER: tuple[str, ...] = (
    'soft', 'ink', 'l2', 'l3', 'l4', 'l6', 'l7', 'err', 'warn', 'node', 'heap', 'hot',
)


def _hex_to_rgb(hx: str) -> tuple[int, int, int]:
    h = hx.lstrip('#')
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _redmean_dist(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    """Perceptual redmean RGB distance between two 8-bit sRGB triples."""
    r1, g1, b1 = c1
    r2, g2, b2 = c2
    rmean = (r1 + r2) * 0.5
    dr = r1 - r2
    dg = g1 - g2
    db = b1 - b2
    return math.sqrt(
        (2.0 + rmean / 256.0) * dr * dr
        + 4.0 * dg * dg
        + (2.0 + (255.0 - rmean) / 256.0) * db * db
    )


# Precompute Light + Dark reference RGB tables from engine/theme.py
_STROKE_REFS: list[tuple[str, tuple[int, int, int]]] = []
for _tok in _STROKE_TOKENS:
    if _tok in T.TOKENS:
        _l_hex, _d_hex = T.TOKENS[_tok]
        _STROKE_REFS.append((_tok, _hex_to_rgb(_l_hex)))
        _STROKE_REFS.append((_tok, _hex_to_rgb(_d_hex)))

_FILL_REFS: list[tuple[str, tuple[int, int, int]]] = []
for _ftok in _FILL_TOKENS_ORDER:
    if _ftok == 'soft':
        _lh, _dh = T.TOKENS['fill-soft']
        _FILL_REFS.append(('soft', _hex_to_rgb(_lh)))
        _FILL_REFS.append(('soft', _hex_to_rgb(_dh)))
        # Also snap light neutral grays near `paper` or `line` to `soft` for fills
        _FILL_REFS.append(('soft', _hex_to_rgb(T.TOKENS['paper'][0])))
        _FILL_REFS.append(('soft', _hex_to_rgb(T.TOKENS['paper'][1])))
    elif _ftok == 'ink':
        _lh, _dh = T.TOKENS['ink']
        _FILL_REFS.append(('ink', _hex_to_rgb(_lh)))
        _FILL_REFS.append(('ink', _hex_to_rgb(_dh)))
    else:
        _fk = f'fill-{_ftok}'
        if _fk in T.FILL_TOKENS:
            _lh, _dh = T.FILL_TOKENS[_fk]
            _FILL_REFS.append((_ftok, _hex_to_rgb(_lh)))
            _FILL_REFS.append((_ftok, _hex_to_rgb(_dh)))
        if _ftok in T.TOKENS:
            _lh2, _dh2 = T.TOKENS[_ftok]
            _FILL_REFS.append((_ftok, _hex_to_rgb(_lh2)))
            _FILL_REFS.append((_ftok, _hex_to_rgb(_dh2)))


def _snap_hex_to_token(raw_color: str | None, *, is_fill: bool = False) -> str | None:
    """Snap any raw `#rgb`/`#rrggbb`/`rgb()`/named color to the nearest `engine/theme.py` semantic token.

    Returns `None` for transparent/none/unfilled backgrounds (including pure `#ffffff` fills).
    Guaranteed to return either `None` or a valid semantic token accepted by `ve_schema.validate_spec`.
    """
    if not raw_color or not isinstance(raw_color, str):
        return None
    s = raw_color.strip()
    if not s:
        return None
    sl = s.lower()
    if sl in ('transparent', 'none', 'auto', 'default', 'inherit', 'currentcolor'):
        return None

    # Already a valid semantic token?
    if is_fill:
        if sl in _FILL_TOKENS_ORDER or sl == 'code':
            return sl
        if sl.startswith('fill-') and sl[5:] in _FILL_TOKENS_ORDER:
            return sl[5:]
        if sl == 'fill-soft':
            return 'soft'
    else:
        if sl in _STROKE_TOKENS:
            return sl

    # Named CSS/Graphviz colors
    if sl in _NAMED_COLOR_TOKENS:
        mapped = _NAMED_COLOR_TOKENS[sl]
        if is_fill:
            if mapped == 'card':
                return None
            if mapped in ('fill-soft', 'paper', 'line', 'muted'):
                return 'soft'
            return mapped if mapped in _FILL_TOKENS_ORDER else 'soft'
        if mapped in ('card', 'fill-soft', 'paper'):
            return 'muted'
        return mapped if mapped in _STROKE_TOKENS else 'ink'

    # Parse hex / rgb() / rgba() via engine/theme._canon
    if s.startswith('#') or sl.startswith('rgb'):
        hx, alpha = T._canon(s)
        if not hx or len(hx) != 7 or not re.fullmatch(r'#[0-9A-F]{6}', hx):
            return None
        if alpha <= 0.02:
            return None
        rgb = _hex_to_rgb(hx)
        r, g, b = rgb
        if is_fill:
            # Pure white / near-white card background -> transparent/unfilled
            if r >= 252 and g >= 252 and b >= 252:
                return None
            # Exact Light fill token hit
            if hx in T._BY_HEX:
                tname = T._BY_HEX[hx]
                if tname == 'card':
                    return None
                if tname in ('fill-soft', 'paper', 'line', 'muted'):
                    return 'soft'
                if tname.startswith('fill-') and tname[5:] in _FILL_TOKENS_ORDER:
                    return tname[5:]
                if tname in _FILL_TOKENS_ORDER:
                    return tname
            best_tok = 'soft'
            best_d = 1e18
            for tok, ref_rgb in _FILL_REFS:
                d = _redmean_dist(rgb, ref_rgb)
                if d < best_d:
                    best_d = d
                    best_tok = tok
            return best_tok

        # Stroke/text exact match check
        if hx in T._BY_HEX:
            tname = T._BY_HEX[hx]
            if tname in _STROKE_TOKENS:
                return tname
        # Very dark/black strokes -> ink; near-white strokes (dark-mode text/lines) -> ink
        if max(r, g, b) <= 45:
            return 'ink'
        if min(r, g, b) >= 242:
            return 'ink'
        best_tok = 'ink'
        best_d = 1e18
        for tok, ref_rgb in _STROKE_REFS:
            d = _redmean_dist(rgb, ref_rgb)
            if d < best_d:
                best_d = d
                best_tok = tok
        return best_tok

    return None


# ───────────────────────── shared safety & normalization helpers ─────────────────────────

def _check_input_size(text: str, label: str = 'Input') -> None:
    """Enforce `MAX_INPUT_BYTES` (4 MiB) cap before parsing untrusted input."""
    if not isinstance(text, str):
        raise ValueError(f'{label} must be a string')
    if len(text) > MAX_INPUT_BYTES or len(text.encode('utf-8')) > MAX_INPUT_BYTES:
        raise ValueError(f'{label} exceeds maximum allowed size of {MAX_INPUT_BYTES} bytes')


def _check_nesting_depth(obj: Any, max_depth: int = MAX_YAML_DEPTH, label: str = 'Input') -> None:
    """Iteratively verify parsed JSON container nesting depth does not exceed `max_depth`."""
    stack: list[tuple[Any, int]] = [(obj, 0)]
    while stack:
        cur, depth = stack.pop()
        if depth > max_depth:
            raise ValueError(f'{label} nesting depth exceeds maximum of {max_depth}')
        if isinstance(cur, dict):
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))


def _strip_code_fence(text: str) -> str:
    t = text.strip()
    m = re.match(r'^```[a-zA-Z0-9_-]*\s*\n(.*?)\n```\s*$', t, flags=re.S)
    return m.group(1) if m else text


def _sanitize_id(raw: str, used: set[str] | None = None, prefix: str = 'n') -> str:
    """Turn an arbitrary identifier into a clean Excalidraw spec ID (no `~`, spaces, or leading digit)."""
    s = re.sub(r'[^a-zA-Z0-9_.-]+', '_', str(raw or '').strip()).strip('_.-')
    if not s:
        s = prefix
    if s[0].isdigit():
        s = f'{prefix}_{s}'
    if used is None:
        return s
    cand = s
    k = 2
    while cand in used:
        cand = f'{s}_{k}'
        k += 1
    used.add(cand)
    return cand


def _trunc(s: str, max_len: int) -> str:
    cleaned = re.sub(r'\s+', ' ', str(s or '').replace('\u00b7', ' - ')).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max(1, max_len - 1)].rstrip() + '…'


def _clean_multiline(s: str) -> str:
    """Normalize line breaks and ensure zero U+00B7 middle-dot characters in emitted labels."""
    txt = str(s or '').replace('\r\n', '\n').replace('\r', '\n').replace('\u00b7', ' - ')
    lines = [ln.strip() for ln in txt.split('\n')]
    # Collapse leading/trailing empty lines while keeping intentional internal breaks
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return '\n'.join(lines)


def _infer_preset(
    text: str = '',
    node_id: str = '',
    image: str = '',
    *,
    allow_generic: bool = True,
    db_only: bool = False,
) -> str | None:
    """Lazily delegate to `ve_importers.infer_preset` without circular top-level imports."""
    import ve_importers as _vi
    return _vi.infer_preset(
        text=text,
        node_id=node_id,
        image=image,
        allow_generic=allow_generic,
        db_only=db_only,
    )


def _safe_num(val: Any) -> float | None:
    """Parse a finite real number (rejecting booleans, NaN, Inf)."""
    if isinstance(val, bool) or val is None:
        return None
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return None
    return fv if math.isfinite(fv) else None


def _parse_xml_safe(xml_text: str, label: str = 'XML input') -> ET.Element:
    """Parse XML fail-closed: enforce 4 MiB cap, reject DOCTYPE/ENTITY (XXE), cap depth & element count."""
    _check_input_size(xml_text, label)
    xml_clean = xml_text.lstrip('\ufeff')
    if _XXE_RE.search(xml_clean):
        raise ValueError(f'{label} rejected: DOCTYPE and ENTITY declarations are disallowed (XXE protection)')
    try:
        root = ET.fromstring(xml_clean)
    except ET.ParseError as exc:
        raise ValueError(f'{label} is not valid XML: {exc}') from exc

    # Iterative depth + element count guard
    stack: list[tuple[ET.Element, int]] = [(root, 0)]
    count = 0
    while stack:
        el, depth = stack.pop()
        count += 1
        if count > MAX_XML_ELEMENTS:
            raise ValueError(f'{label} exceeds maximum allowed element count of {MAX_XML_ELEMENTS}')
        if depth > MAX_YAML_DEPTH:
            raise ValueError(f'{label} nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
        for child in el:
            stack.append((child, depth + 1))
    return root


def _bounded_deflate_decompress(raw_bytes: bytes, max_bytes: int = MAX_DECOMPRESSED_BYTES) -> bytes:
    """Decompress raw-deflate (or zlib) bytes with a strict streaming `max_length` cap against zip bombs."""
    last_err: Exception | None = None
    for wbits in (-15, 15):
        decomp = zlib.decompressobj(wbits)
        chunks: list[bytes] = []
        total = 0
        chunk_size = 65536
        try:
            for offset in range(0, len(raw_bytes), chunk_size):
                piece = raw_bytes[offset : offset + chunk_size]
                remaining = max_bytes - total
                out = decomp.decompress(piece, remaining + 1)
                total += len(out)
                if total > max_bytes or decomp.unconsumed_tail:
                    raise ValueError(
                        f'Draw.io compressed diagram exceeds maximum allowed decompressed size of {max_bytes} bytes'
                    )
                if out:
                    chunks.append(out)
            remaining = max_bytes - total
            tail = decomp.flush(remaining + 1)
            total += len(tail)
            if total > max_bytes:
                raise ValueError(
                    f'Draw.io compressed diagram exceeds maximum allowed decompressed size of {max_bytes} bytes'
                )
            if tail:
                chunks.append(tail)
            return b''.join(chunks)
        except zlib.error as exc:
            last_err = exc
            continue
    raise ValueError(f'Draw.io compressed diagram could not be decompressed: {last_err}')


# ═══════════════════════════ 1. OPENTELEMETRY / JAEGER IMPORTER ═══════════════════════════

def _otel_attr_value(val_obj: Any) -> Any:
    """Unwrap an OTLP AnyValue dict (`stringValue`, `intValue`, `boolValue`, `doubleValue`)."""
    if not isinstance(val_obj, dict):
        return val_obj
    for k in ('stringValue', 'boolValue', 'intValue', 'doubleValue'):
        if k in val_obj:
            return val_obj[k]
    return None


def _otel_attrs_to_dict(attrs: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(attrs, dict):
        return dict(attrs)
    if isinstance(attrs, list):
        for item in attrs:
            if isinstance(item, dict) and isinstance(item.get('key'), str):
                if 'value' in item:
                    out[item['key']] = _otel_attr_value(item['value'])
    return out


def _otel_status_from_raw(raw_span: dict[str, Any], attrs: dict[str, Any]) -> tuple[str, str]:
    """Derive `(status, message)` where status is `'ok' | 'error' | 'warn'`."""
    st_obj = raw_span.get('status')
    msg = ''
    if isinstance(st_obj, dict):
        code = st_obj.get('code')
        msg = str(st_obj.get('message') or '').strip()
        if code in (2, '2', 'ERROR', 'STATUS_CODE_ERROR', 'error'):
            return 'error', msg
        if str(code or '').strip().lower() in ('warn', 'warning'):
            return 'warn', msg
    elif isinstance(st_obj, str):
        sl = st_obj.strip().lower()
        if sl in ('error', 'err', 'failed', 'status_code_error'):
            return 'error', msg
        if sl in ('warn', 'warning'):
            return 'warn', msg

    if raw_span.get('error') is True or str(raw_span.get('error', '')).lower() == 'true':
        return 'error', msg or str(raw_span.get('errorMessage') or '')

    if attrs.get('error') is True or str(attrs.get('error', '')).lower() == 'true':
        return 'error', msg or str(attrs.get('otel.status_description') or attrs.get('error.message') or '')
    if str(attrs.get('otel.status_code', '')).upper() == 'ERROR':
        return 'error', msg or str(attrs.get('otel.status_description') or '')

    http_code = _safe_num(attrs.get('http.status_code') or attrs.get('http.response.status_code'))
    if http_code is not None:
        if http_code >= 500:
            return 'error', msg or f'HTTP {int(http_code)}'
        if http_code >= 400:
            return 'warn', msg or f'HTTP {int(http_code)}'

    return 'ok', msg


def _safe_int(val: Any) -> int | None:
    """Parse an exact integer (for nanosecond/microsecond timestamps without float64 precision loss)."""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        s = val.strip()
        if re.fullmatch(r'-?\d+', s):
            return int(s)
    return None


def _extract_otel_spans(doc: Any) -> tuple[list[dict[str, Any]], str | None]:
    """Extract normalized raw spans from OTLP JSON, Jaeger JSON, or flat span arrays."""
    raw_records: list[dict[str, Any]] = []
    trace_id_hint: str | None = None

    # Format A: OpenTelemetry OTLP JSON (`resourceSpans`)
    if isinstance(doc, dict) and isinstance(doc.get('resourceSpans'), list):
        for rs in doc['resourceSpans']:
            if not isinstance(rs, dict):
                continue
            res = rs.get('resource') if isinstance(rs.get('resource'), dict) else {}
            res_attrs = _otel_attrs_to_dict(res.get('attributes'))
            svc_default = str(res_attrs.get('service.name') or 'service').strip()
            scope_list = rs.get('scopeSpans')
            if not isinstance(scope_list, list):
                scope_list = rs.get('instrumentationLibrarySpans')
            if not isinstance(scope_list, list):
                continue
            for ss in scope_list:
                if not isinstance(ss, dict) or not isinstance(ss.get('spans'), list):
                    continue
                for sp in ss['spans']:
                    if not isinstance(sp, dict):
                        continue
                    tid = str(sp.get('traceId') or '').strip()
                    if tid and not trace_id_hint:
                        trace_id_hint = tid
                    attrs = _otel_attrs_to_dict(sp.get('attributes'))
                    svc = str(attrs.get('service.name') or svc_default or 'service').strip()
                    op = str(sp.get('name') or sp.get('operationName') or 'span').strip()
                    st_ns_i = _safe_int(sp.get('startTimeUnixNano'))
                    en_ns_i = _safe_int(sp.get('endTimeUnixNano'))
                    if st_ns_i is not None:
                        st_ns_exact: int | None = st_ns_i
                        st_ms = st_ns_i / 1_000_000.0
                        if en_ns_i is not None and en_ns_i >= st_ns_i:
                            dur_ms = (en_ns_i - st_ns_i) / 1_000_000.0
                        else:
                            dur_ms = _safe_num(sp.get('durationMs') or sp.get('duration') or 0.0) or 0.0
                    else:
                        st_ns_exact = None
                        st_ns = _safe_num(sp.get('startTimeUnixNano'))
                        en_ns = _safe_num(sp.get('endTimeUnixNano'))
                        if st_ns is None:
                            st_ms = _safe_num(sp.get('startMs') or sp.get('start') or 0.0) or 0.0
                            dur_ms = _safe_num(sp.get('durationMs') or sp.get('duration') or 0.0) or 0.0
                        else:
                            st_ms = st_ns / 1_000_000.0
                            dur_ms = ((en_ns - st_ns) / 1_000_000.0) if (en_ns is not None and en_ns >= st_ns) else (
                                _safe_num(sp.get('durationMs') or sp.get('duration') or 0.0) or 0.0
                            )
                    status, err_msg = _otel_status_from_raw(sp, attrs)
                    note = str(sp.get('note') or '').strip()
                    if not note and status == 'ok' and attrs.get('cache.hit') is False:
                        note = 'miss'
                    raw_records.append({
                        'span_id': str(sp.get('spanId') or f's{len(raw_records)}').strip(),
                        'parent_id': str(sp.get('parentSpanId') or '').strip(),
                        'service': svc,
                        'op': op,
                        'start_ns': st_ns_exact,
                        'start_ms': st_ms,
                        'dur_ms': max(0.0, dur_ms),
                        'status': status,
                        'err_msg': err_msg,
                        'note': note,
                    })
        return raw_records, trace_id_hint

    # Format B: Jaeger JSON (`data[].spans[]` + `processes` OR single trace `{traceID, spans, processes}`)
    jaeger_traces: list[dict[str, Any]] = []
    if isinstance(doc, dict) and isinstance(doc.get('data'), list):
        jaeger_traces = [tr for tr in doc['data'] if isinstance(tr, dict) and isinstance(tr.get('spans'), list)]
    elif isinstance(doc, dict) and 'traceID' in doc and isinstance(doc.get('spans'), list):
        jaeger_traces = [doc]

    if jaeger_traces:
        tr = jaeger_traces[0]
        trace_id_hint = str(tr.get('traceID') or '').strip() or None
        procs = tr.get('processes') if isinstance(tr.get('processes'), dict) else {}
        for sp in tr.get('spans') or []:
            if not isinstance(sp, dict):
                continue
            pid = str(sp.get('processID') or '')
            p_info = procs.get(pid) if isinstance(procs.get(pid), dict) else {}
            svc = str(p_info.get('serviceName') or sp.get('service') or pid or 'service').strip()
            op = str(sp.get('operationName') or sp.get('name') or 'span').strip()
            # Jaeger timestamps & durations are in microseconds
            st_us = _safe_num(sp.get('startTime'))
            dur_us = _safe_num(sp.get('duration'))
            st_ms = (st_us / 1000.0) if st_us is not None else 0.0
            dur_ms = (dur_us / 1000.0) if dur_us is not None else 0.0
            parent_id = str(sp.get('parentSpanID') or sp.get('parentSpanId') or '').strip()
            if not parent_id and isinstance(sp.get('references'), list):
                for ref in sp['references']:
                    if isinstance(ref, dict) and ref.get('spanID'):
                        if str(ref.get('refType', 'CHILD_OF')).upper() in ('CHILD_OF', 'FOLLOWS_FROM'):
                            parent_id = str(ref['spanID']).strip()
                            break
            tags = _otel_attrs_to_dict(sp.get('tags'))
            status, err_msg = _otel_status_from_raw(sp, tags)
            raw_records.append({
                'span_id': str(sp.get('spanID') or sp.get('spanId') or f's{len(raw_records)}').strip(),
                'parent_id': parent_id,
                'service': svc,
                'op': op,
                'start_ms': st_ms,
                'dur_ms': max(0.0, dur_ms),
                'status': status,
                'err_msg': err_msg,
                'note': str(sp.get('note') or '').strip(),
            })
        return raw_records, trace_id_hint

    # Format C: Flat span array (bare list or `{spans: [...]}`)
    flat_list: list[Any] = []
    if isinstance(doc, list):
        flat_list = doc
    elif isinstance(doc, dict) and isinstance(doc.get('spans'), list):
        flat_list = doc['spans']
        if isinstance(doc.get('traceId') or doc.get('traceID'), str):
            trace_id_hint = str(doc.get('traceId') or doc.get('traceID')).strip()

    for sp in flat_list:
        if not isinstance(sp, dict):
            continue
        attrs = _otel_attrs_to_dict(sp.get('attributes') or sp.get('tags'))
        svc = str(sp.get('service') or sp.get('serviceName') or attrs.get('service.name') or 'service').strip()
        op = str(sp.get('op') or sp.get('name') or sp.get('operationName') or sp.get('label') or 'span').strip()
        st_ns = _safe_num(sp.get('startTimeUnixNano'))
        en_ns = _safe_num(sp.get('endTimeUnixNano'))
        if st_ns is not None:
            st_ms = st_ns / 1_000_000.0
            dur_ms = ((en_ns - st_ns) / 1_000_000.0) if (en_ns is not None and en_ns >= st_ns) else (
                _safe_num(sp.get('durationMs') or sp.get('duration') or 0.0) or 0.0
            )
        else:
            st_ms = _safe_num(
                sp.get('start') if 'start' in sp else (
                    sp.get('startMs') if 'startMs' in sp else (
                        sp.get('startTimeMs') if 'startTimeMs' in sp else sp.get('startTime')
                    )
                )
            )
            st_ms = st_ms if st_ms is not None else 0.0
            dur_v = _safe_num(sp.get('duration') if 'duration' in sp else sp.get('durationMs'))
            if dur_v is None:
                en_v = _safe_num(sp.get('end') if 'end' in sp else sp.get('endMs'))
                dur_v = max(0.0, en_v - st_ms) if en_v is not None else 0.0
            dur_ms = max(0.0, dur_v)
        status, err_msg = _otel_status_from_raw(sp, attrs)
        raw_records.append({
            'span_id': str(sp.get('spanId') or sp.get('spanID') or sp.get('span_id') or sp.get('id') or f's{len(raw_records)}').strip(),
            'parent_id': str(sp.get('parentSpanId') or sp.get('parentSpanID') or sp.get('parent_id') or sp.get('parentId') or '').strip(),
            'service': svc,
            'op': op,
            'start_ms': st_ms,
            'dur_ms': max(0.0, dur_ms),
            'status': status,
            'err_msg': err_msg,
            'note': str(sp.get('note') or '').strip(),
        })
    return raw_records, trace_id_hint


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f'Non-standard JSON constant {token!r} is disallowed')


def _parse_strict_json(raw: str, label: str) -> Any:
    try:
        return json.loads(raw, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f'{label} is not valid JSON: {exc}') from exc


def import_otel(text: str, *, title: str | None = None, max_spans: int = 40) -> dict[str, Any]:
    """Parse OpenTelemetry OTLP JSON, Jaeger JSON, or flat span arrays into a native `t: "trace"` spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('OpenTelemetry trace input is empty')
    _check_input_size(text, 'OpenTelemetry trace input')
    if isinstance(max_spans, bool) or not isinstance(max_spans, int) or max_spans < 1:
        raise ValueError(f'max_spans must be a positive integer, got {max_spans!r}')

    raw = _strip_code_fence(text).strip()
    doc = _parse_strict_json(raw, 'OpenTelemetry trace input')
    _check_nesting_depth(doc, label='OpenTelemetry trace input')

    records, trace_id_hint = _extract_otel_spans(doc)
    if not records:
        raise ValueError('OpenTelemetry trace input contains no parseable spans')

    # Compute relative millisecond offsets from earliest span start (exact int ns when available)
    if all(r.get('start_ns') is not None for r in records):
        min_start_ns = min(int(r['start_ns']) for r in records)
        for idx, r in enumerate(records):
            r['orig_idx'] = idx
            r['rel_start'] = round(max(0.0, (int(r['start_ns']) - min_start_ns) / 1_000_000.0), 3)
            r['rel_dur'] = round(max(0.0, r['dur_ms']), 3)
    else:
        min_start = min(r['start_ms'] for r in records)
        for idx, r in enumerate(records):
            r['orig_idx'] = idx
            r['rel_start'] = round(max(0.0, r['start_ms'] - min_start), 2)
            r['rel_dur'] = round(max(0.0, r['dur_ms']), 2)

    # Deduplicate span IDs defensively & build parent -> children tree
    by_sid: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for idx, r in enumerate(records):
        sid = r['span_id'] or f'span_{idx}'
        if sid in by_sid:
            sid = f'{sid}_{idx}'
            r['span_id'] = sid
        by_sid[sid] = r

    children_map: dict[str, list[dict[str, Any]]] = {sid: [] for sid in by_sid}
    roots: list[dict[str, Any]] = []
    for sid, r in by_sid.items():
        pid = r['parent_id']
        if pid and pid != sid and pid in by_sid:
            children_map[pid].append(r)
        else:
            roots.append(r)

    # Sort roots & each parent's children chronologically
    roots.sort(key=lambda x: (x['rel_start'], x['orig_idx']))
    for ch_list in children_map.values():
        ch_list.sort(key=lambda x: (x['rel_start'], x['orig_idx']))

    # Iterative DFS tree traversal (cycle-safe) to compute depth and waterfall order
    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()

    def _walk(start_nodes: list[dict[str, Any]]) -> None:
        stack: list[tuple[dict[str, Any], int]] = [(nd, 0) for nd in reversed(start_nodes)]
        while stack:
            cur, depth = stack.pop()
            sid = cur['span_id']
            if sid in visited:
                continue
            visited.add(sid)
            cur['depth'] = min(depth, 8)
            ordered.append(cur)
            kids = children_map.get(sid, [])
            for kid in reversed(kids):
                if kid['span_id'] not in visited:
                    stack.append((kid, depth + 1))

    _walk(roots)
    # Catch any disconnected cycle components
    remaining = [r for sid, r in by_sid.items() if sid not in visited]
    if remaining:
        remaining.sort(key=lambda x: (x['rel_start'], x['orig_idx']))
        _walk(remaining)

    truncated = len(ordered) > max_spans
    ordered = ordered[:max_spans]

    # Service -> semantic theme color mapping (keep total explicit accent tokens <= 3)
    has_err = any(r['status'] == 'error' for r in ordered)
    has_warn = any(r['status'] == 'warn' for r in ordered)
    if has_err and has_warn:
        svc_palette = ('l4', 'l2')
    elif has_err or has_warn:
        svc_palette = ('l4', 'l3', 'l2')
    else:
        svc_palette = ('l4', 'l3', 'l6', 'l2')

    svc_colors: dict[str, str] = {}
    used_ids: set[str] = {'tr', 'trace_note'}
    spec_spans: list[dict[str, Any]] = []

    for r in ordered:
        svc = _trunc(r['service'], 28)
        if svc not in svc_colors:
            svc_colors[svc] = svc_palette[len(svc_colors) % len(svc_palette)]
        sp_id = _sanitize_id(f'sp_{r["span_id"][:16]}', used_ids, prefix='sp')
        sp_obj: dict[str, Any] = {
            'id': sp_id,
            'service': svc,
            'op': _trunc(r['op'], 44),
            'start': r['rel_start'],
            'duration': r['rel_dur'],
            'depth': r['depth'],
        }
        if r['status'] == 'error':
            sp_obj['status'] = 'error'
            sp_obj['color'] = 'err'
        elif r['status'] == 'warn':
            sp_obj['status'] = 'warn'
            sp_obj['color'] = 'warn'
        else:
            sp_obj['color'] = svc_colors[svc]
        if r['note']:
            sp_obj['note'] = _trunc(r['note'], 24)
        spec_spans.append(sp_obj)

    total_ms = max((sp['start'] + sp['duration'] for sp in spec_spans), default=1.0)
    if total_ms <= 0:
        total_ms = 1.0
    total_ms = round(total_ms, 2)

    root_sp = spec_spans[0]
    short_tid = f'#{trace_id_hint[:8]}' if trace_id_hint else ''
    default_title = (
        f"Trace {short_tid} - {root_sp['service']}: {root_sp['op']} ({total_ms:g}ms)"
        if short_tid else
        f"Trace - {root_sp['service']}: {root_sp['op']} ({total_ms:g}ms)"
    )
    eff_title = _trunc(title or default_title, 80)

    trace_el: dict[str, Any] = {
        't': 'trace',
        'id': 'tr',
        'x': 20,
        'y': 20,
        'w': 780,
        'title': eff_title,
        'unit': 'ms',
        'totalMs': total_ms,
        'spans': spec_spans,
    }
    elements: list[dict[str, Any]] = [trace_el]

    # Callout note highlighting the first error span (or slowest leaf/non-root span if no error)
    err_pairs = [(r, sp) for r, sp in zip(ordered, spec_spans) if r['status'] == 'error']
    if err_pairs:
        err_r, err_sp = err_pairs[0]
        detail = f" - {_trunc(err_r['err_msg'], 48)}" if err_r['err_msg'] else ''
        note_txt = f"Error in {err_sp['service']}: {err_sp['op']} ({err_sp['duration']:g}ms){detail}"
        if truncated:
            note_txt += f'\n(Showing top {len(spec_spans)} spans)'
        elements.append({
            't': 'note',
            'id': 'trace_note',
            'below': 'tr',
            'alignLeft': 'tr',
            'gapY': 28,
            'dx': 40,
            'text': note_txt,
            'to': f"tr.{err_sp['id']}",
            'toSide': 'bottom',
            'color': 'err',
        })
    else:
        candidates = spec_spans[1:] if len(spec_spans) > 1 else spec_spans
        slow_sp = max(candidates, key=lambda s: s['duration'])
        pct = round(100.0 * slow_sp['duration'] / total_ms) if total_ms > 0 else 0
        note_txt = f"Slowest span: {slow_sp['service']}: {slow_sp['op']} ({slow_sp['duration']:g}ms, {pct}% of trace)"
        if truncated:
            note_txt += f'\n(Showing top {len(spec_spans)} spans)'
        elements.append({
            't': 'note',
            'id': 'trace_note',
            'below': 'tr',
            'alignLeft': 'tr',
            'gapY': 28,
            'dx': 40,
            'text': note_txt,
            'to': f"tr.{slow_sp['id']}",
            'toSide': 'bottom',
            'color': 'l4',
        })

    spec: dict[str, Any] = {
        'strategy': 'mechanism',
        'target': 'docs',
        'title': eff_title,
        'elements': elements,
    }
    return spec


# ═══════════════════════════ 2. EXCALIDRAW REVERSE IMPORTER ═══════════════════════════

_EXCA_HEAD_MAP: dict[str | None, str] = {
    None: 'none',
    '': 'none',
    'arrow': 'arrow',
    'triangle': 'triangle',
    'triangle_outline': 'inherit',
    'bar': 'bar',
    'dot': 'dot',
    'circle': 'dot',
    'circle_outline': 'circle',
    'diamond': 'compose',
    'diamond_outline': 'aggregate',
    'crowfoot_one': 'one',
    'crowfoot_many': 'many',
    'crowfoot_one_or_many': 'one-many',
    'crowfoot_zero_or_one': 'zero-one',
    'crowfoot_zero_or_many': 'zero-many',
}

_EXCA_FILL_STYLE_MAP: dict[str, str] = {
    'solid': 'solid',
    'hachure': 'hachure',
    'cross-hatch': 'cross-hatch',
    'zigzag': 'hachure',
}


def import_excalidraw(text: str, *, title: str | None = None) -> dict[str, Any]:
    """Reverse-import an `.excalidraw` JSON scene into a clean tokenized `ve` spec dict."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Excalidraw input is empty')
    _check_input_size(text, 'Excalidraw input')

    raw = _strip_code_fence(text).strip()
    doc = _parse_strict_json(raw, 'Excalidraw input')
    _check_nesting_depth(doc, label='Excalidraw input')

    if isinstance(doc, dict):
        raw_els = doc.get('elements')
    elif isinstance(doc, list):
        raw_els = doc
    else:
        raw_els = None

    if not isinstance(raw_els, list) or not raw_els:
        raise ValueError('Excalidraw input contains no elements')

    live_els = [el for el in raw_els if isinstance(el, dict) and not el.get('isDeleted')]
    if not live_els:
        raise ValueError('Excalidraw input contains no non-deleted elements')

    # 1. Index bound text elements by `containerId`
    bound_texts: dict[str, list[dict[str, Any]]] = {}
    for el in live_els:
        if el.get('type') == 'text' and el.get('containerId'):
            cid = str(el['containerId'])
            bound_texts.setdefault(cid, []).append(el)
    for tlist in bound_texts.values():
        tlist.sort(key=lambda t: _safe_num(t.get('y')) or 0.0)

    # 2. Compute canvas normalization offset so top-left starts cleanly at (40, 40)
    xs: list[float] = []
    ys: list[float] = []
    for el in live_els:
        etype = str(el.get('type') or '')
        if etype == 'text' and el.get('containerId'):
            continue
        ex = _safe_num(el.get('x'))
        ey = _safe_num(el.get('y'))
        if ex is None or ey is None:
            continue
        if etype in ('arrow', 'line') and isinstance(el.get('points'), list) and el['points']:
            for pt in el['points']:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    px, py = _safe_num(pt[0]), _safe_num(pt[1])
                    if px is not None and py is not None:
                        xs.append(ex + px)
                        ys.append(ey + py)
        else:
            xs.append(ex)
            ys.append(ey)
    off_x = (40.0 - min(xs)) if xs else 0.0
    off_y = (40.0 - min(ys)) if ys else 0.0

    used_ids: set[str] = set()
    id_map: dict[str, str] = {}
    emitted_shape_ids: set[str] = set()
    frame_members: dict[str, list[str]] = {}
    frame_raw_els: list[dict[str, Any]] = []
    shape_raw_els: list[dict[str, Any]] = []
    text_raw_els: list[dict[str, Any]] = []
    edge_raw_els: list[dict[str, Any]] = []

    for el in live_els:
        etype = str(el.get('type') or '').lower()
        if etype in ('frame', 'magicframe'):
            frame_raw_els.append(el)
        elif etype in ('rectangle', 'diamond', 'ellipse'):
            shape_raw_els.append(el)
        elif etype == 'text':
            text_raw_els.append(el)
        elif etype in ('arrow', 'line'):
            edge_raw_els.append(el)

    # Pre-assign clean deterministic IDs for frames & shapes
    for idx, el in enumerate(frame_raw_els):
        orig_id = str(el.get('id') or f'frame_{idx}')
        sid = _sanitize_id(f'frame_{el.get("name") or orig_id[:12]}', used_ids, prefix='frame')
        id_map[orig_id] = sid
        emitted_shape_ids.add(sid)
        frame_members[orig_id] = []

    for idx, el in enumerate(shape_raw_els):
        orig_id = str(el.get('id') or f'shape_{idx}')
        sid = _sanitize_id(orig_id[:20], used_ids, prefix='n')
        id_map[orig_id] = sid
        emitted_shape_ids.add(sid)
        fid = el.get('frameId')
        if fid and str(fid) in frame_members:
            frame_members[str(fid)].append(sid)

    out_frames: list[dict[str, Any]] = []
    out_shapes: list[dict[str, Any]] = []
    out_texts: list[dict[str, Any]] = []
    out_edges: list[dict[str, Any]] = []

    # 3. Emit frames (with `contains` when members exist, else explicit normalized geometry)
    for idx, el in enumerate(frame_raw_els):
        orig_id = str(el.get('id') or f'frame_{idx}')
        sid = id_map[orig_id]
        fx = round((_safe_num(el.get('x')) or 0.0) + off_x, 1)
        fy = round((_safe_num(el.get('y')) or 0.0) + off_y, 1)
        fw = round(max(80.0, _safe_num(el.get('width')) or 240.0), 1)
        fh = round(max(60.0, _safe_num(el.get('height')) or 160.0), 1)
        col = _snap_hex_to_token(el.get('strokeColor'), is_fill=False) or 'muted'
        fill = _snap_hex_to_token(el.get('backgroundColor'), is_fill=True)
        fr: dict[str, Any] = {
            't': 'frame',
            'id': sid,
            'title': _clean_multiline(str(el.get('name') or 'Frame')) or 'Frame',
            'color': col,
            'dashed': True,
            'under': True,
        }
        if fill:
            fr['fill'] = fill
        mems = frame_members.get(orig_id) or []
        if mems:
            fr['contains'] = mems
        else:
            fr['x'] = fx
            fr['y'] = fy
            fr['w'] = fw
            fr['h'] = fh
        out_frames.append(fr)

    # 4. Emit shapes (upgrading recognizable rectangle labels to semantic `node` presets)
    consumed_text_containers: set[str] = set()
    for idx, el in enumerate(shape_raw_els):
        orig_id = str(el.get('id') or f'shape_{idx}')
        sid = id_map[orig_id]
        etype = str(el.get('type') or 'rectangle').lower()
        raw_x = _safe_num(el.get('x')) or 0.0
        raw_y = _safe_num(el.get('y')) or 0.0
        raw_w = _safe_num(el.get('width'))
        raw_h = _safe_num(el.get('height'))
        if raw_w is not None and raw_w < 0:
            raw_x += raw_w
            raw_w = -raw_w
        if raw_h is not None and raw_h < 0:
            raw_y += raw_h
            raw_h = -raw_h
        sx = round(raw_x + off_x, 1)
        sy = round(raw_y + off_y, 1)
        sw = round(max(44.0, raw_w if raw_w is not None else 140.0), 1)
        sh = round(max(36.0, raw_h if raw_h is not None else 64.0), 1)

        # Reconstruct bound label (bound `text` element OR inline Excalidraw skeleton `label`)
        b_texts = bound_texts.get(orig_id) or []
        label = ''
        label_size: float | None = None
        label_col: str | None = None
        if b_texts:
            consumed_text_containers.add(orig_id)
            label = _clean_multiline('\n'.join(str(t.get('text') or '') for t in b_texts))
            fs = _safe_num(b_texts[0].get('fontSize'))
            if fs is not None and fs >= 10:
                label_size = round(min(32.0, max(12.0, fs)), 1)
            label_col = _snap_hex_to_token(b_texts[0].get('strokeColor'), is_fill=False)
        elif isinstance(el.get('label'), dict) and el['label'].get('text'):
            label = _clean_multiline(str(el['label']['text']))
            fs = _safe_num(el['label'].get('fontSize'))
            if fs is not None and fs >= 10:
                label_size = round(min(32.0, max(12.0, fs)), 1)
            label_col = _snap_hex_to_token(el['label'].get('strokeColor'), is_fill=False)

        stroke_tok = _snap_hex_to_token(el.get('strokeColor'), is_fill=False) or 'ink'
        fill_tok = _snap_hex_to_token(el.get('backgroundColor'), is_fill=True)
        stroke_style = str(el.get('strokeStyle') or 'solid').lower()
        fill_style = _EXCA_FILL_STYLE_MAP.get(str(el.get('fillStyle') or 'solid').lower(), 'solid')
        sw_wt = _safe_num(el.get('strokeWidth'))
        op = _safe_num(el.get('opacity'))

        # Upgrade recognizable rectangle labels to semantic `node` presets
        preset: str | None = None
        if etype == 'rectangle' and label:
            preset = _infer_preset(text=label, allow_generic=False)
            if not preset and len(label.split()) <= 3:
                preset = _infer_preset(text=label, allow_generic=True)

        if preset:
            node_el: dict[str, Any] = {
                't': 'node',
                'preset': preset,
                'id': sid,
                'x': sx,
                'y': sy,
                'text': label,
            }
            if sw >= 100.0:
                node_el['w'] = sw
            if sh >= 50.0:
                node_el['h'] = sh
            if stroke_tok and stroke_tok != 'ink':
                node_el['color'] = stroke_tok
            if fill_tok:
                node_el['fill'] = fill_tok
            out_shapes.append(node_el)
            continue

        t_name = 'box' if etype == 'rectangle' else etype
        sh_el: dict[str, Any] = {
            't': t_name,
            'id': sid,
            'x': sx,
            'y': sy,
            'w': sw,
            'h': sh,
            'color': stroke_tok,
        }
        if fill_tok:
            sh_el['fill'] = fill_tok
            if fill_style != 'solid':
                sh_el['fillStyle'] = fill_style
        if t_name == 'box' and el.get('roundness') is None:
            sh_el['sharp'] = True
        if stroke_style == 'dashed':
            sh_el['dashed'] = True
        elif stroke_style == 'dotted':
            sh_el['dotted'] = True
        if sw_wt is not None and sw_wt > 0 and abs(sw_wt - 2.0) > 0.2:
            sh_el['weight'] = round(min(6.0, max(0.5, sw_wt)), 1)
        if op is not None and 0 <= op < 100:
            sh_el['opacity'] = round(op)
        if label:
            sh_el['text'] = label
            if label_size is not None:
                sh_el['size'] = label_size
            if label_col and label_col != stroke_tok:
                sh_el['textColor'] = label_col
        out_shapes.append(sh_el)

    # 5. Emit arrows & lines (preserving `from`/`to` bindings + bound labels)
    for idx, el in enumerate(edge_raw_els):
        orig_id = str(el.get('id') or f'edge_{idx}')
        etype = str(el.get('type') or 'arrow').lower()
        stroke_tok = _snap_hex_to_token(el.get('strokeColor'), is_fill=False) or 'ink'
        stroke_style = str(el.get('strokeStyle') or 'solid').lower()
        sw_wt = _safe_num(el.get('strokeWidth'))

        b_texts = bound_texts.get(orig_id) or []
        elabel = ''
        if b_texts:
            consumed_text_containers.add(orig_id)
            elabel = _clean_multiline('\n'.join(str(t.get('text') or '') for t in b_texts))

        sb = el.get('startBinding') if isinstance(el.get('startBinding'), dict) else None
        eb = el.get('endBinding') if isinstance(el.get('endBinding'), dict) else None
        src_orig = str(sb.get('elementId') or '') if sb else ''
        dst_orig = str(eb.get('elementId') or '') if eb else ''
        src_id = id_map.get(src_orig)
        dst_id = id_map.get(dst_orig)

        if etype == 'arrow' and src_id in emitted_shape_ids and dst_id in emitted_shape_ids and src_id != dst_id:
            arr: dict[str, Any] = {
                't': 'arrow',
                'from': src_id,
                'to': dst_id,
                'color': stroke_tok,
            }
            s_head = _EXCA_HEAD_MAP.get(el.get('startArrowhead'), 'none')
            e_head = _EXCA_HEAD_MAP.get(el.get('endArrowhead', 'arrow'), 'arrow')
            if s_head != 'none' and e_head == s_head and s_head == 'arrow':
                arr['both'] = True
            else:
                if s_head != 'none':
                    arr['tail'] = s_head
                if e_head != 'arrow':
                    arr['head'] = e_head
            if stroke_style == 'dashed':
                arr['dashed'] = True
            elif stroke_style == 'dotted':
                arr['dotted'] = True
            if sw_wt is not None and sw_wt > 0 and abs(sw_wt - 2.0) > 0.2:
                arr['weight'] = round(min(6.0, max(0.5, sw_wt)), 1)
            if elabel:
                arr['text'] = elabel
                arr['size'] = 15
            out_edges.append(arr)
            continue

        # Fallback: preserve raw geometry polyline points
        ex = (_safe_num(el.get('x')) or 0.0) + off_x
        ey = (_safe_num(el.get('y')) or 0.0) + off_y
        raw_pts = el.get('points')
        pts: list[list[float]] = []
        if isinstance(raw_pts, list):
            for pt in raw_pts:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    px, py = _safe_num(pt[0]), _safe_num(pt[1])
                    if px is not None and py is not None:
                        pts.append([round(ex + px, 1), round(ey + py, 1)])
        if len(pts) < 2:
            continue
        if etype == 'arrow':
            arr = {'t': 'arrow', 'points': pts, 'color': stroke_tok}
            s_head = _EXCA_HEAD_MAP.get(el.get('startArrowhead'), 'none')
            e_head = _EXCA_HEAD_MAP.get(el.get('endArrowhead', 'arrow'), 'arrow')
            if s_head != 'none':
                arr['tail'] = s_head
            if e_head != 'arrow':
                arr['head'] = e_head
            if stroke_style == 'dashed':
                arr['dashed'] = True
            elif stroke_style == 'dotted':
                arr['dotted'] = True
            if elabel:
                arr['text'] = elabel
                arr['size'] = 15
            out_edges.append(arr)
        else:
            ln: dict[str, Any] = {'t': 'line', 'points': pts, 'color': stroke_tok}
            if stroke_style == 'dashed':
                ln['dashed'] = True
            elif stroke_style == 'dotted':
                ln['dotted'] = True
            if len(pts) >= 3 and pts[0] == pts[-1]:
                ln['closed'] = True
                lfill = _snap_hex_to_token(el.get('backgroundColor'), is_fill=True)
                if lfill:
                    ln['fill'] = lfill
            out_edges.append(ln)

    # 6. Emit standalone (unbound) texts
    for idx, el in enumerate(text_raw_els):
        cid = el.get('containerId')
        if cid and str(cid) in consumed_text_containers:
            continue
        txt = _clean_multiline(str(el.get('text') or ''))
        if not txt:
            continue
        tx = round((_safe_num(el.get('x')) or 0.0) + off_x, 1)
        ty = round((_safe_num(el.get('y')) or 0.0) + off_y, 1)
        tcol = _snap_hex_to_token(el.get('strokeColor'), is_fill=False) or 'ink'
        fs = _safe_num(el.get('fontSize'))
        t_el: dict[str, Any] = {
            't': 'text',
            'x': tx,
            'y': ty,
            'text': txt,
            'color': tcol,
            'size': round(min(32.0, max(12.0, fs)), 1) if fs is not None else 16,
        }
        al = str(el.get('textAlign') or '').lower()
        if al in ('left', 'center', 'right'):
            t_el['align'] = al
        if el.get('fontFamily') == 3:
            t_el['mono'] = True
        out_texts.append(t_el)

    elements = out_frames + out_shapes + out_texts + out_edges
    if not elements:
        raise ValueError('Excalidraw input contains no convertible diagram elements')

    spec: dict[str, Any] = {
        'strategy': 'architecture',
        'elements': elements,
    }
    if title:
        spec['title'] = _trunc(title, 100)
    return spec


# ═══════════════════════════ 3. DRAW.IO / DIAGRAMS.NET IMPORTER ═══════════════════════════

def _clean_drawio_html(raw: str) -> str:
    """Convert Draw.io HTML-formatted cell values into clean multiline plain text."""
    if not raw:
        return ''
    s = html.unescape(str(raw))
    s = re.sub(r'<br\s*/?>', '\n', s, flags=re.I)
    s = re.sub(r'</(?:div|p|li|tr|h[1-6])>', '\n', s, flags=re.I)
    s = re.sub(r'<[^>]+>', '', s)
    s = html.unescape(s)
    s = s.replace('\u00a0', ' ')
    return _clean_multiline(s)


def _parse_drawio_style(style_str: str) -> dict[str, str]:
    """Parse Draw.io `key=value;flag;...` style string into a lowercase dict."""
    out: dict[str, str] = {}
    if not style_str:
        return out
    for part in style_str.split(';'):
        seg = part.strip()
        if not seg:
            continue
        if '=' in seg:
            k, v = seg.split('=', 1)
            out[k.strip().lower()] = v.strip()
        else:
            out[seg.lower()] = '1'
    return out


def _extract_drawio_graph_model(root: ET.Element) -> tuple[ET.Element, str | None]:
    """Locate or safely decompress `<mxGraphModel>` from `<mxfile>` or direct `<mxGraphModel>`."""
    tag = root.tag.split('}')[-1]
    if tag == 'mxGraphModel':
        return root, None
    if tag != 'mxfile':
        raise ValueError(f"Draw.io XML root must be <mxfile> or <mxGraphModel>, got <{tag}>")

    diagrams = [ch for ch in root if ch.tag.split('}')[-1] == 'diagram']
    if not diagrams:
        raise ValueError('Draw.io <mxfile> contains no <diagram> elements')

    diag = diagrams[0]
    diag_name = (diag.attrib.get('name') or '').strip() or None
    if diag_name and diag_name.lower() in ('page-1', 'page 1', 'untitled'):
        diag_name = None

    # Case 1: Direct uncompressed <mxGraphModel> child
    for ch in diag:
        if ch.tag.split('}')[-1] == 'mxGraphModel':
            return ch, diag_name

    # Case 2 / 3: Text payload (either escaped XML or base64 + raw-deflate + URL-encoded XML)
    body = (diag.text or '').strip()
    if not body:
        raise ValueError('Draw.io <diagram> element is empty')

    unescaped = html.unescape(body).strip()
    if unescaped.startswith('<'):
        inner = _parse_xml_safe(unescaped, 'Draw.io inner diagram XML')
        if inner.tag.split('}')[-1] != 'mxGraphModel':
            raise ValueError('Draw.io <diagram> XML payload does not contain <mxGraphModel>')
        return inner, diag_name

    # Base64 decode (strip line wraps, enforce bounded raw size BEFORE decoding)
    compact_b64 = re.sub(r'\s+', '', body)
    if len(compact_b64) > int(MAX_INPUT_BYTES * 1.4):
        raise ValueError(f'Draw.io compressed diagram exceeds maximum allowed size of {MAX_INPUT_BYTES} bytes')
    try:
        compressed = base64.b64decode(compact_b64, validate=True)
    except Exception as exc:
        raise ValueError(f'Draw.io compressed diagram is not valid base64: {exc}') from exc

    decompressed = _bounded_deflate_decompress(compressed, max_bytes=MAX_DECOMPRESSED_BYTES)
    try:
        decoded_str = decompressed.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise ValueError(f'Draw.io decompressed diagram is not valid UTF-8: {exc}') from exc

    xml_str = urllib.parse.unquote(decoded_str).strip()
    inner = _parse_xml_safe(xml_str, 'Draw.io decompressed diagram XML')
    if inner.tag.split('}')[-1] != 'mxGraphModel':
        raise ValueError('Draw.io decompressed payload does not contain <mxGraphModel>')
    return inner, diag_name


def import_drawio(text: str, *, title: str | None = None) -> dict[str, Any]:
    """Parse Draw.io / diagrams.net XML (`<mxfile>` / `<mxGraphModel>`) into a clean `ve` spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Draw.io input is empty')
    raw = _strip_code_fence(text).strip()
    root = _parse_xml_safe(raw, 'Draw.io input')
    graph_model, diag_name = _extract_drawio_graph_model(root)

    mx_root = None
    for ch in graph_model:
        if ch.tag.split('}')[-1] == 'root':
            mx_root = ch
            break
    if mx_root is None:
        raise ValueError('Draw.io <mxGraphModel> is missing <root> element')

    # Collect all <mxCell> entries (unwrapping <object> / <UserObject> wrappers that hold label/id)
    cells: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for ch in mx_root:
        ctag = ch.tag.split('}')[-1]
        if ctag == 'mxCell':
            cid = ch.attrib.get('id')
            if not cid:
                continue
            cell_el = ch
            val = ch.attrib.get('value', '')
        elif ctag in ('object', 'UserObject'):
            cid = ch.attrib.get('id')
            inner_cell = next((sub for sub in ch if sub.tag.split('}')[-1] == 'mxCell'), None)
            if inner_cell is None:
                continue
            if not cid:
                cid = inner_cell.attrib.get('id')
            if not cid:
                continue
            cell_el = inner_cell
            val = ch.attrib.get('label', inner_cell.attrib.get('value', ''))
        else:
            continue

        geom = next((sub for sub in cell_el if sub.tag.split('}')[-1] == 'mxGeometry'), None)
        gw = _safe_num(geom.attrib.get('width')) if geom is not None else None
        gh = _safe_num(geom.attrib.get('height')) if geom is not None else None
        if geom is not None and gw is not None and gh is not None and gw > 0 and gh > 0:
            gx_raw = _safe_num(geom.attrib.get('x'))
            gy_raw = _safe_num(geom.attrib.get('y'))
            gx = gx_raw if gx_raw is not None else 0.0
            gy = gy_raw if gy_raw is not None else 0.0
        else:
            gx, gy = None, None

        style_map = _parse_drawio_style(cell_el.attrib.get('style', ''))
        cells[cid] = {
            'id': cid,
            'value': _clean_drawio_html(val),
            'style': style_map,
            'vertex': cell_el.attrib.get('vertex') == '1',
            'edge': cell_el.attrib.get('edge') == '1',
            'parent': cell_el.attrib.get('parent', ''),
            'source': cell_el.attrib.get('source', ''),
            'target': cell_el.attrib.get('target', ''),
            'connectable': cell_el.attrib.get('connectable', '1'),
            'geom': (gx, gy, gw, gh),
        }

    # Identify edge-label child cells (`connectable="0"` or `edgeLabel` whose parent is an edge)
    edge_labels: dict[str, list[str]] = {}
    skip_cell_ids: set[str] = set()
    for cid, c in cells.items():
        par = cells.get(c['parent'])
        if par and par['edge']:
            if c['value']:
                edge_labels.setdefault(par['id'], []).append(c['value'])
            skip_cell_ids.add(cid)

    # Identify vertices and containers (swimlane / container=1 / group OR vertex owning child vertices)
    child_vertices: dict[str, list[str]] = {}
    for cid, c in cells.items():
        if cid in skip_cell_ids or not c['vertex']:
            continue
        par_id = c['parent']
        if par_id in cells and cells[par_id]['vertex']:
            child_vertices.setdefault(par_id, []).append(cid)

    container_ids: set[str] = set()
    node_ids_raw: list[str] = []
    aws_zone_by_cid: dict[str, str] = {}
    aws_node_by_cid: dict[str, str] = {}
    flat_aws_group_cids: list[str] = []

    for cid, c in cells.items():
        if cid in skip_cell_ids or not c['vertex']:
            continue
        st = c['style']
        aws_hit = _VAR.lookup_drawio_aws(st, c['value'])
        if aws_hit and aws_hit[0] == 'zone':
            aws_zone_by_cid[cid] = aws_hit[1]
        elif aws_hit and aws_hit[0] == 'node':
            aws_node_by_cid[cid] = aws_hit[1]
        is_container = (
            'swimlane' in st
            or st.get('container') == '1'
            or 'group' in st
            or cid in aws_zone_by_cid
            or cid in child_vertices
        )
        if is_container and child_vertices.get(cid):
            container_ids.add(cid)
        elif cid in aws_zone_by_cid:
            # Flat Draw.io AWS group rectangle (`parent="1"`): resolve geometric containment below
            flat_aws_group_cids.append(cid)
        elif not ('group' in st and not c['value']):
            node_ids_raw.append(cid)

    # Geometric containment fallback for flat Draw.io AWS group frames (`mxgraph.aws4.group*` with parent="1")
    if flat_aws_group_cids:
        cand_pool = list(container_ids) + list(flat_aws_group_cids) + list(node_ids_raw)
        flat_boxes: dict[str, tuple[float, float, float, float]] = {}
        for cid in cand_pool:
            gx, gy, gw, gh = cells[cid]['geom']
            par_id = cells[cid]['parent']
            if (par_id not in cells or not cells[par_id]['vertex']) and gx is not None and gy is not None and gw and gh:
                flat_boxes[cid] = (gx, gy, gw, gh)
        # Sort smallest-area group first so inner subnets claim nodes before outer VPCs/Regions
        flat_sorted = sorted(
            (cid for cid in flat_aws_group_cids if cid in flat_boxes),
            key=lambda k: flat_boxes[k][2] * flat_boxes[k][3],
        )
        claimed_parent: dict[str, str] = {}
        for gcid in flat_sorted:
            gx, gy, gw, gh = flat_boxes[gcid]
            gkids: list[str] = []
            for ocid, (ox, oy, ow, oh) in flat_boxes.items():
                if ocid == gcid or ocid in claimed_parent:
                    continue
                if ow * oh >= gw * gh:
                    continue
                ocx, ocy = ox + ow * 0.5, oy + oh * 0.5
                if gx <= ocx <= gx + gw and gy <= ocy <= gy + gh:
                    claimed_parent[ocid] = gcid
                    gkids.append(ocid)
            if gkids:
                child_vertices[gcid] = gkids
                container_ids.add(gcid)

    if not node_ids_raw and not container_ids:
        raise ValueError('Draw.io diagram contains no parseable vertices')

    # Assign sanitized spec IDs
    used_ids: set[str] = set()
    id_map: dict[str, str] = {}
    for cid in list(container_ids) + node_ids_raw:
        c = cells[cid]
        base = c['value'].split('\n', 1)[0][:18] if c['value'] else cid
        pref = 'grp' if cid in container_ids else 'n'
        id_map[cid] = _sanitize_id(base, used_ids, prefix=pref)

    # Guard against adversarial deep flat vertex parent chains (e.g., 1,500+ linked mxCells)
    # and resolve cumulative absolute geometries strictly iteratively (zero Python recursion).
    depth_cache: dict[str, int] = {}
    for cid in cells:
        if cid in skip_cell_ids or not cells[cid]['vertex']:
            continue
        cur = cid
        trail: list[str] = []
        seen_d: set[str] = set()
        base_depth = 0
        while cur and cur not in depth_cache:
            if cur in seen_d:
                raise ValueError('Draw.io diagram contains a circular parent cell reference')
            seen_d.add(cur)
            trail.append(cur)
            if len(trail) > MAX_YAML_DEPTH:
                raise ValueError(f'Draw.io cell parent nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
            par_id = cells[cur]['parent']
            if par_id in cells and cells[par_id]['vertex']:
                cur = par_id
            else:
                cur = ''
        if cur in depth_cache:
            base_depth = depth_cache[cur]
        if base_depth + len(trail) > MAX_YAML_DEPTH:
            raise ValueError(f'Draw.io cell parent nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
        for offset, node_id in enumerate(reversed(trail), start=1):
            depth_cache[node_id] = base_depth + offset

    abs_pos: dict[str, tuple[float, float, float, float]] = {}

    def _resolve_abs(start_cid: str) -> tuple[float, float, float, float] | None:
        if start_cid in abs_pos:
            return abs_pos[start_cid]
        chain: list[str] = []
        seen: set[str] = set()
        cur = start_cid
        while cur and cur not in abs_pos:
            if cur in seen or cur not in cells:
                return None
            seen.add(cur)
            c = cells[cur]
            gx, gy, gw, gh = c['geom']
            if gx is None or gy is None or gw is None or gh is None or gw <= 0 or gh <= 0:
                return None
            chain.append(cur)
            par_id = c['parent']
            if par_id in cells and cells[par_id]['vertex']:
                cur = par_id
            else:
                cur = ''
        px, py = (abs_pos[cur][0], abs_pos[cur][1]) if cur in abs_pos else (0.0, 0.0)
        for node_id in reversed(chain):
            gx, gy, gw, gh = cells[node_id]['geom']
            px += gx
            py += gy
            abs_pos[node_id] = (px, py, gw, gh)
        return abs_pos.get(start_cid)

    all_have_geom = bool(node_ids_raw) and all(_resolve_abs(cid) is not None for cid in node_ids_raw)
    if all_have_geom:
        min_x = min(abs_pos[cid][0] for cid in node_ids_raw)
        min_y = min(abs_pos[cid][1] for cid in node_ids_raw)
        off_x = 40.0 - min_x
        off_y = 40.0 - min_y
    else:
        off_x = 0.0
        off_y = 0.0

    elements: list[dict[str, Any]] = []

    # Emit container frames strictly outer-to-inner using precomputed `depth_cache`
    has_aws_semantic = bool(aws_zone_by_cid or aws_node_by_cid)
    zone_cols = ('l4', 'l3', 'l6')
    ordered_containers = sorted(container_ids, key=lambda cid: depth_cache.get(cid, 0))
    for c_idx, cid in enumerate(ordered_containers):
        c = cells[cid]
        kids = [id_map[k] for k in child_vertices.get(cid, []) if k in id_map]
        if not kids:
            continue
        st = c['style']
        aws_z = aws_zone_by_cid.get(cid)
        if aws_z:
            default_title = _VAR.AWS_ZONE_PILLS.get(aws_z, aws_z)
            cz_el: dict[str, Any] = {
                't': 'cloudzone',
                'id': id_map[cid],
                'zone': aws_z,
                'title': c['value'] or default_title,
                'contains': kids,
            }
            elements.append(cz_el)
            continue
        col = _snap_hex_to_token(st.get('strokecolor'), is_fill=False) or zone_cols[c_idx % len(zone_cols)]
        fill = _snap_hex_to_token(st.get('fillcolor'), is_fill=True) or 'soft'
        fr: dict[str, Any] = {
            't': 'frame',
            'id': id_map[cid],
            'title': c['value'] or f'Group {c_idx + 1}',
            'contains': kids,
            'color': col,
            'dashed': st.get('dashed') == '1' or True,
            'fill': fill,
        }
        elements.append(fr)

    # Emit leaf vertex nodes
    for cid in node_ids_raw:
        c = cells[cid]
        sid = id_map[cid]
        st = c['style']
        label = c['value'] or cid
        shape_name = st.get('shape', '').lower()
        stroke_tok = _snap_hex_to_token(st.get('strokecolor'), is_fill=False)
        fill_tok = _snap_hex_to_token(st.get('fillcolor'), is_fill=True)

        el: dict[str, Any]
        aws_pre = aws_node_by_cid.get(cid)
        if aws_pre:
            el = {'t': 'node', 'preset': aws_pre, 'id': sid, 'text': label}
        elif 'rhombus' in st or 'rhombus' in shape_name:
            el = {'t': 'diamond', 'id': sid, 'text': label, 'color': stroke_tok or 'l4', 'fill': fill_tok or 'soft'}
        elif 'cylinder' in shape_name or 'cylinder' in st or 'datastore' in shape_name:
            pre = _infer_preset(text=label, node_id=cid, db_only=True)
            if pre:
                el = {'t': 'node', 'preset': pre, 'id': sid, 'text': label}
            else:
                el = {'t': 'db', 'kind': 'sql', 'id': sid, 'text': label}
        elif 'cloud' in shape_name or 'cloud' in st:
            el = {'t': 'cloud', 'id': sid, 'text': label, 'color': stroke_tok or 'l4', 'fill': fill_tok or 'soft'}
        elif 'actor' in shape_name or 'umlactor' in st:
            el = {'t': 'node', 'preset': 'user', 'id': sid, 'text': label}
        elif 'ellipse' in st or 'ellipse' in shape_name:
            pre = _infer_preset(text=label, node_id=cid, allow_generic=False)
            if pre:
                el = {'t': 'node', 'preset': pre, 'id': sid, 'text': label}
            else:
                el = {'t': 'ellipse', 'id': sid, 'text': label, 'color': stroke_tok or 'ink', 'fill': fill_tok or 'soft'}
        else:
            pre = _infer_preset(text=label, node_id=cid, allow_generic=True)
            if pre:
                el = {'t': 'node', 'preset': pre, 'id': sid, 'text': label}
                if stroke_tok and stroke_tok != 'ink':
                    el['color'] = stroke_tok
            else:
                el = {'t': 'box', 'id': sid, 'text': label, 'color': stroke_tok or 'ink', 'fill': fill_tok or 'soft'}
                if st.get('rounded') == '0':
                    el['sharp'] = True

        if st.get('dashed') == '1':
            el['dashed'] = True

        if all_have_geom and cid in abs_pos:
            ax, ay, aw, ah = abs_pos[cid]
            el['x'] = round(ax + off_x, 1)
            el['y'] = round(ay + off_y, 1)
            if el['t'] in ('box', 'ellipse', 'diamond', 'cloud'):
                el['w'] = round(max(60.0, aw), 1)
                el['h'] = round(max(40.0, ah), 1)
        elements.append(el)

    # Emit edges
    valid_targets = set(id_map.values())
    for cid, c in cells.items():
        if not c['edge']:
            continue
        src_id = id_map.get(c['source'])
        dst_id = id_map.get(c['target'])
        if not src_id or not dst_id or src_id not in valid_targets or dst_id not in valid_targets or src_id == dst_id:
            continue
        st = c['style']
        arr: dict[str, Any] = {'t': 'arrow', 'from': src_id, 'to': dst_id}
        if st.get('dashed') == '1':
            arr['dashed'] = True
        col = _snap_hex_to_token(st.get('strokecolor'), is_fill=False)
        if col and col != 'ink':
            arr['color'] = col
        end_arrow = st.get('endarrow', '').lower()
        start_arrow = st.get('startarrow', '').lower()
        if end_arrow == 'none':
            arr['head'] = 'none'
        if start_arrow and start_arrow != 'none':
            if end_arrow != 'none':
                arr['both'] = True
            else:
                arr['tail'] = 'arrow'
        lbl_parts = ([c['value']] if c['value'] else []) + edge_labels.get(cid, [])
        elabel = ' '.join(p for p in lbl_parts if p).strip()
        if elabel:
            arr['text'] = _trunc(elabel, 48)
            arr['size'] = 15
        elements.append(arr)

    spec: dict[str, Any] = {
        'strategy': 'architecture',
        'elements': elements,
    }
    if has_aws_semantic:
        spec['colorMode'] = 'cloud'
    if not all_have_geom:
        spec['layout'] = 'dag-auto'
        spec['layoutRankGap'] = 112
        spec['layoutGap'] = 58
    eff_title = title or diag_name
    if eff_title:
        spec['title'] = _trunc(eff_title, 100)
    return spec


# ═══════════════════════════ 4. GRAPHVIZ DOT IMPORTER ═══════════════════════════

def _strip_dot_comments(src: str) -> str:
    """Strip `//`, `/* ... */`, and leading `#` preprocessor lines from DOT source in O(N), preserving strings."""
    out: list[str] = []
    i, n = 0, len(src)
    in_dq = False
    html_depth = 0
    at_line_start = True
    last_non_ws = ''
    while i < n:
        ch = src[i]
        if in_dq:
            out.append(ch)
            if ch == '\\' and i + 1 < n:
                nxt = src[i + 1]
                out.append(nxt)
                if not nxt.isspace():
                    last_non_ws = nxt
                i += 2
                continue
            if ch == '"':
                in_dq = False
            if not ch.isspace():
                last_non_ws = ch
            i += 1
            continue
        if html_depth > 0:
            out.append(ch)
            if ch == '<':
                html_depth += 1
            elif ch == '>':
                html_depth -= 1
            if not ch.isspace():
                last_non_ws = ch
            i += 1
            continue
        if ch == '"':
            in_dq = True
            at_line_start = False
            last_non_ws = '"'
            out.append(ch)
            i += 1
            continue
        if ch == '<':
            # HTML-like string in DOT starts after `=` (tracked in O(1) via last_non_ws)
            if last_non_ws == '=':
                html_depth = 1
                at_line_start = False
                last_non_ws = '<'
                out.append(ch)
                i += 1
                continue
        if ch == '/' and i + 1 < n and src[i + 1] == '/':
            while i < n and src[i] != '\n':
                i += 1
            continue
        if ch == '/' and i + 1 < n and src[i + 1] == '*':
            i += 2
            while i + 1 < n and not (src[i] == '*' and src[i + 1] == '/'):
                i += 1
            i += 2
            out.append(' ')
            continue
        if at_line_start and ch == '#':
            while i < n and src[i] != '\n':
                i += 1
            continue
        if ch == '\n':
            at_line_start = True
        elif not ch.isspace():
            at_line_start = False
            last_non_ws = ch
        out.append(ch)
        i += 1
    return ''.join(out)


def _tokenize_dot(src: str) -> list[tuple[str, str]]:
    """Lex DOT source into `(kind, value)` tokens: `'ID'`, `'STR'`, `'HTML'`, `'OP'`, `'PUNC'`."""
    tokens: list[tuple[str, str]] = []
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch == '"':
            buf: list[str] = []
            i += 1
            while i < n:
                c = src[i]
                if c == '\\' and i + 1 < n:
                    nxt = src[i + 1]
                    if nxt in ('n', 'l', 'r'):
                        buf.append('\n')
                    elif nxt in ('"', '\\'):
                        buf.append(nxt)
                    else:
                        buf.append(nxt)
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            tokens.append(('STR', ''.join(buf)))
            continue
        if ch == '<':
            depth = 1
            start = i + 1
            i += 1
            while i < n and depth > 0:
                if src[i] == '<':
                    depth += 1
                elif src[i] == '>':
                    depth -= 1
                i += 1
            raw_html = src[start : i - 1] if depth == 0 else src[start:]
            tokens.append(('HTML', _clean_drawio_html(raw_html)))
            continue
        if src.startswith('->', i) or src.startswith('--', i):
            tokens.append(('OP', src[i : i + 2]))
            i += 2
            continue
        if ch in '{}[]=,;:':
            tokens.append(('PUNC', ch))
            i += 1
            continue
        # Identifier or number (allowing `-`, `.`, `_` inside unquoted values like `#1e5ae8` or `1.5`)
        start = i
        while i < n and not src[i].isspace() and src[i] not in '{}[]=,;:"<>':
            if src.startswith('->', i) or src.startswith('--', i):
                break
            i += 1
        tok = src[start:i]
        if tok:
            tokens.append(('ID', tok))
        else:
            i += 1
    return tokens


def _clean_dot_record_label(raw: str) -> str:
    """Clean DOT record labels (`{<f0> API | <f1> Worker}`) into crisp multiline text."""
    s = raw.strip()
    if '{' in s or '|' in s or '<' in s:
        s = re.sub(r'<[A-Za-z0-9_.-]+>\s*', '', s)
        s = s.replace('{', '').replace('}', '')
        parts = [p.strip() for p in s.split('|') if p.strip()]
        if parts:
            s = '\n'.join(parts)
    return _clean_multiline(s)


def import_dot(text: str, *, title: str | None = None) -> dict[str, Any]:
    """Parse Graphviz DOT (`digraph`/`graph`, `subgraph cluster_*`, attrs) into a `dag-auto` spec."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Graphviz DOT input is empty')
    _check_input_size(text, 'Graphviz DOT input')

    cleaned = _strip_dot_comments(_strip_code_fence(text))
    tokens = _tokenize_dot(cleaned)
    if not tokens:
        raise ValueError('Graphviz DOT input is empty')

    pos = 0
    n = len(tokens)

    def _peek(offset: int = 0) -> tuple[str, str] | None:
        return tokens[pos + offset] if 0 <= pos + offset < n else None

    def _take() -> tuple[str, str]:
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        return tok

    # Header: [strict] (digraph|graph) [name] {
    if _peek() and _peek()[0] == 'ID' and _peek()[1].lower() == 'strict':
        _take()
    hdr = _peek()
    if not hdr or hdr[0] != 'ID' or hdr[1].lower() not in ('digraph', 'graph'):
        raise ValueError('Graphviz DOT input must start with `digraph` or `graph`')
    is_directed = _take()[1].lower() == 'digraph'

    graph_name = ''
    if _peek() and _peek()[0] in ('ID', 'STR'):
        graph_name = _take()[1]
    if not _peek() or _peek() != ('PUNC', '{'):
        raise ValueError('Graphviz DOT graph is missing opening `{`')
    _take()  # consume `{`

    used_ids: set[str] = set()
    id_map: dict[str, str] = {}
    nodes: OrderedDict[str, dict[str, Any]] = OrderedDict()
    edges: list[dict[str, Any]] = []
    clusters: list[dict[str, Any]] = []
    cluster_stack: list[dict[str, Any]] = []
    graph_title: str | None = None

    def _ensure_node(raw_id: str, attrs: dict[str, str] | None = None) -> str:
        is_new = raw_id not in id_map
        if is_new:
            cid = _sanitize_id(raw_id, used_ids, prefix='n')
            id_map[raw_id] = cid
            nodes[cid] = {
                'id': cid,
                'raw_id': raw_id,
                'label': raw_id,
                'shape': '',
                'color': '',
                'fillcolor': '',
                'style': '',
                'in_cluster': False,
            }
        else:
            cid = id_map[raw_id]
        nd = nodes[cid]
        if attrs:
            if 'label' in attrs and attrs['label']:
                nd['label'] = attrs['label']
            if 'shape' in attrs and attrs['shape']:
                nd['shape'] = attrs['shape'].lower()
            if 'color' in attrs and attrs['color']:
                nd['color'] = attrs['color']
            if 'fillcolor' in attrs and attrs['fillcolor']:
                nd['fillcolor'] = attrs['fillcolor']
            if 'style' in attrs and attrs['style']:
                nd['style'] = attrs['style'].lower()
        if cluster_stack and (is_new or (not nd['in_cluster'] and attrs)):
            cl = cluster_stack[-1]
            if cid not in cl['members']:
                cl['members'].append(cid)
            nd['in_cluster'] = True
        return cid

    def _parse_attr_list() -> dict[str, str]:
        attrs: dict[str, str] = {}
        while _peek() == ('PUNC', '['):
            _take()  # `[`
            while _peek() and _peek() != ('PUNC', ']'):
                kt = _take()
                key = kt[1].lower()
                if _peek() == ('PUNC', '='):
                    _take()
                    if _peek() and _peek() != ('PUNC', ']'):
                        vt = _take()
                        attrs[key] = vt[1]
                if _peek() in (('PUNC', ','), ('PUNC', ';')):
                    _take()
            if _peek() == ('PUNC', ']'):
                _take()
        return attrs

    def _parse_node_id_with_port() -> str | None:
        tok = _peek()
        if not tok or tok[0] not in ('ID', 'STR'):
            return None
        rid = _take()[1]
        # Consume optional :port[:compass]
        while _peek() == ('PUNC', ':'):
            _take()
            if _peek() and _peek()[0] in ('ID', 'STR'):
                _take()
        return rid

    def _parse_endpoint() -> list[str]:
        if _peek() == ('PUNC', '{'):
            _take()
            group_ids: list[str] = []
            while _peek() and _peek() != ('PUNC', '}'):
                if _peek() in (('PUNC', ';'), ('PUNC', ',')):
                    _take()
                    continue
                rid = _parse_node_id_with_port()
                if rid is None:
                    _take()
                    continue
                group_ids.append(_ensure_node(rid))
            if _peek() == ('PUNC', '}'):
                _take()
            return group_ids
        rid = _parse_node_id_with_port()
        return [_ensure_node(rid)] if rid is not None else []

    def _parse_block(depth: int) -> None:
        nonlocal graph_title
        if depth > MAX_YAML_DEPTH:
            raise ValueError(f'Graphviz DOT subgraph nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
        while _peek() and _peek() != ('PUNC', '}'):
            tok = _peek()
            if tok in (('PUNC', ';'), ('PUNC', ',')):
                _take()
                continue
            # Subgraph
            if tok[0] == 'ID' and tok[1].lower() == 'subgraph':
                _take()
                sg_name = ''
                if _peek() and _peek()[0] in ('ID', 'STR'):
                    sg_name = _take()[1]
                if _peek() != ('PUNC', '{'):
                    continue
                _take()  # `{`
                is_cluster = sg_name.lower().startswith('cluster')
                cl_obj: dict[str, Any] | None = None
                if is_cluster:
                    clean_cl = re.sub(r'^cluster[_-]?', '', sg_name, flags=re.I) or sg_name
                    cl_id = _sanitize_id(f'cl_{clean_cl}', used_ids, prefix='cl')
                    cl_obj = {'id': cl_id, 'title': clean_cl, 'members': [], 'children': [], 'color': ''}
                    if cluster_stack:
                        cluster_stack[-1]['children'].append(cl_id)
                    cluster_stack.append(cl_obj)
                    clusters.append(cl_obj)
                _parse_block(depth + 1)
                if _peek() == ('PUNC', '}'):
                    _take()
                if cl_obj is not None:
                    cluster_stack.pop()
                continue
            # Bare brace block (e.g. `{ rank=same; a; b; }` or `{ a b } -> c`)
            if tok == ('PUNC', '{'):
                # Peek ahead past matching `}` to see if followed by `->` / `--`
                saved = pos
                b_depth = 0
                scan = pos
                while scan < n:
                    if tokens[scan] == ('PUNC', '{'):
                        b_depth += 1
                    elif tokens[scan] == ('PUNC', '}'):
                        b_depth -= 1
                        if b_depth == 0:
                            scan += 1
                            break
                    scan += 1
                if scan < n and tokens[scan][0] == 'OP':
                    left = _parse_endpoint()
                    chain: list[tuple[list[str], str]] = []
                    while _peek() and _peek()[0] == 'OP':
                        op_v = _take()[1]
                        right = _parse_endpoint()
                        if not right:
                            break
                        chain.append((right, op_v))
                    e_attrs = _parse_attr_list()
                    cur_left = left
                    for right, op_v in chain:
                        for u in cur_left:
                            for v in right:
                                edges.append({'from': u, 'to': v, 'op': op_v, 'attrs': dict(e_attrs)})
                        cur_left = right
                    continue
                pos = saved
                _take()  # `{`
                _parse_block(depth + 1)
                if _peek() == ('PUNC', '}'):
                    _take()
                continue

            # Default attribute statements: `graph [...]`, `node [...]`, `edge [...]`
            if tok[0] == 'ID' and tok[1].lower() in ('graph', 'node', 'edge') and _peek(1) == ('PUNC', '['):
                kw = _take()[1].lower()
                d_attrs = _parse_attr_list()
                if kw == 'graph' and d_attrs.get('label'):
                    if cluster_stack:
                        cluster_stack[-1]['title'] = _clean_multiline(d_attrs['label'])
                    elif not graph_title:
                        graph_title = _clean_multiline(d_attrs['label'])
                continue

            # Key = Value graph/cluster attribute (e.g. `rankdir=LR;`, `label="VPC";`, `color=blue;`)
            if tok[0] in ('ID', 'STR') and _peek(1) == ('PUNC', '='):
                k = _take()[1].lower()
                _take()  # `=`
                v = _take()[1] if _peek() else ''
                if k == 'label' and v:
                    if cluster_stack:
                        cluster_stack[-1]['title'] = _clean_multiline(v)
                    elif not graph_title:
                        graph_title = _clean_multiline(v)
                elif k == 'color' and v and cluster_stack:
                    cluster_stack[-1]['color'] = v
                continue

            # Node or edge statement
            left = _parse_endpoint()
            if not left:
                _take()
                continue

            if _peek() and _peek()[0] == 'OP':
                chain_pairs: list[tuple[list[str], str]] = []
                while _peek() and _peek()[0] == 'OP':
                    op_v = _take()[1]
                    right = _parse_endpoint()
                    if not right:
                        break
                    chain_pairs.append((right, op_v))
                e_attrs = _parse_attr_list()
                cur_left = left
                for right, op_v in chain_pairs:
                    for u in cur_left:
                        for v in right:
                            edges.append({'from': u, 'to': v, 'op': op_v, 'attrs': dict(e_attrs)})
                    cur_left = right
            else:
                n_attrs = _parse_attr_list()
                if len(left) == 1 and n_attrs:
                    nd = nodes[left[0]]
                    if 'label' in n_attrs and n_attrs['label']:
                        nd['label'] = n_attrs['label']
                    if 'shape' in n_attrs and n_attrs['shape']:
                        nd['shape'] = n_attrs['shape'].lower()
                    if 'color' in n_attrs and n_attrs['color']:
                        nd['color'] = n_attrs['color']
                    if 'fillcolor' in n_attrs and n_attrs['fillcolor']:
                        nd['fillcolor'] = n_attrs['fillcolor']
                    if 'style' in n_attrs and n_attrs['style']:
                        nd['style'] = n_attrs['style'].lower()
                    if cluster_stack and not nd['in_cluster']:
                        cl = cluster_stack[-1]
                        if left[0] not in cl['members']:
                            cl['members'].append(left[0])
                        nd['in_cluster'] = True

    _parse_block(0)
    if not nodes:
        raise ValueError('Graphviz DOT input contains no parseable nodes')

    elements: list[dict[str, Any]] = []

    # Bottom-up non-empty cluster check
    non_empty_cl: set[str] = set()
    for cl in reversed(clusters):
        valid_kids = [c for c in cl['children'] if c in non_empty_cl]
        if cl['members'] or valid_kids:
            non_empty_cl.add(cl['id'])

    zone_cols = ('l4', 'l3', 'l6')
    for idx, cl in enumerate(clusters):
        if cl['id'] not in non_empty_cl:
            continue
        contains = list(cl['members']) + [c for c in cl['children'] if c in non_empty_cl]
        cl_col = _snap_hex_to_token(cl['color'], is_fill=False) or zone_cols[idx % len(zone_cols)]
        elements.append({
            't': 'frame',
            'id': cl['id'],
            'title': cl['title'] or 'Cluster',
            'contains': contains,
            'color': cl_col,
            'dashed': True,
            'fill': 'soft',
        })

    # Emit nodes with shape mapping & preset inference
    for cid, nd in nodes.items():
        shape = nd['shape']
        raw_lbl = nd['label']
        label = _clean_dot_record_label(raw_lbl) if shape in ('record', 'mrecord') else _clean_multiline(raw_lbl)
        if not label:
            label = nd['raw_id']
        stroke_tok = _snap_hex_to_token(nd['color'], is_fill=False)
        fill_tok = _snap_hex_to_token(nd['fillcolor'], is_fill=True)

        el: dict[str, Any]
        if shape in ('diamond', 'mdiamond'):
            el = {'t': 'diamond', 'id': cid, 'text': label, 'color': stroke_tok or 'l4', 'fill': fill_tok or 'soft'}
        elif shape in ('cylinder', 'folder', 'box3d'):
            pre = _infer_preset(text=label, node_id=nd['raw_id'], db_only=True)
            if pre:
                el = {'t': 'node', 'preset': pre, 'id': cid, 'text': label}
            else:
                el = {'t': 'db', 'kind': 'sql', 'id': cid, 'text': label}
        elif shape in ('ellipse', 'oval', 'circle', 'doublecircle'):
            pre = _infer_preset(text=label, node_id=nd['raw_id'], allow_generic=False)
            if pre:
                el = {'t': 'node', 'preset': pre, 'id': cid, 'text': label}
            else:
                el = {'t': 'ellipse', 'id': cid, 'text': label, 'color': stroke_tok or 'ink', 'fill': fill_tok or 'soft'}
        else:
            pre = _infer_preset(text=label, node_id=nd['raw_id'], allow_generic=True)
            if pre:
                el = {'t': 'node', 'preset': pre, 'id': cid, 'text': label}
                if stroke_tok and stroke_tok != 'ink':
                    el['color'] = stroke_tok
            else:
                el = {'t': 'box', 'id': cid, 'text': label, 'color': stroke_tok or 'ink', 'fill': fill_tok or 'soft'}
                if shape in ('box', 'rect', 'rectangle', 'record'):
                    el['sharp'] = False
        if 'dashed' in nd['style']:
            el['dashed'] = True
        elif 'dotted' in nd['style']:
            el['dotted'] = True
        elements.append(el)

    # Emit edges
    for ed in edges:
        if ed['from'] not in nodes or ed['to'] not in nodes:
            continue
        attrs = ed['attrs']
        u, v = ed['from'], ed['to']
        dir_val = attrs.get('dir', '').lower()
        if dir_val == 'back':
            u, v = v, u
        arr: dict[str, Any] = {'t': 'arrow', 'from': u, 'to': v}
        style_s = attrs.get('style', '').lower()
        if 'dashed' in style_s:
            arr['dashed'] = True
        elif 'dotted' in style_s:
            arr['dotted'] = True
        if 'bold' in style_s:
            arr['weight'] = 3
        if not is_directed or ed['op'] == '--' or dir_val == 'none':
            arr['head'] = 'none'
        elif dir_val == 'both':
            arr['both'] = True
        ecol = _snap_hex_to_token(attrs.get('color'), is_fill=False)
        if ecol and ecol != 'ink':
            arr['color'] = ecol
        elbl = _clean_multiline(attrs.get('label', ''))
        if elbl:
            arr['text'] = _trunc(elbl.replace('\n', ' '), 48)
            arr['size'] = 15
        elements.append(arr)

    spec: dict[str, Any] = {
        'strategy': 'architecture',
        'layout': 'dag-auto',
        'layoutRankGap': 112,
        'layoutGap': 58,
        'elements': elements,
    }
    eff_title = title or graph_title or (graph_name if graph_name and graph_name.lower() not in ('g', 'graph', 'digraph') else None)
    if eff_title:
        spec['title'] = _trunc(eff_title, 100)
    return spec


# ═══════════════════════════ 5. DBML IMPORTER ═══════════════════════════

def _strip_dbml_comments(src: str) -> str:
    """Strip `//` and `/* ... */` comments from DBML while preserving quotes & triple-quoted notes."""
    out: list[str] = []
    i, n = 0, len(src)
    while i < n:
        if src.startswith("'''", i):
            end = src.find("'''", i + 3)
            if end == -1:
                out.append(src[i:])
                break
            out.append(src[i : end + 3])
            i = end + 3
            continue
        ch = src[i]
        if ch in ('"', "'", '`'):
            q = ch
            out.append(ch)
            i += 1
            while i < n:
                c = src[i]
                out.append(c)
                if c == '\\' and i + 1 < n:
                    out.append(src[i + 1])
                    i += 2
                    continue
                i += 1
                if c == q:
                    break
            continue
        if ch == '/' and i + 1 < n and src[i + 1] == '/':
            while i < n and src[i] != '\n':
                i += 1
            continue
        if ch == '/' and i + 1 < n and src[i + 1] == '*':
            i += 2
            while i + 1 < n and not (src[i] == '*' and src[i + 1] == '/'):
                i += 1
            i += 2
            out.append(' ')
            continue
        out.append(ch)
        i += 1
    return ''.join(out)


def _extract_dbml_balanced(src: str, open_idx: int, open_ch: str, close_ch: str) -> tuple[str, int] | None:
    """Extract balanced `{...}` or `[...]` block in DBML respecting quotes and depth caps."""
    if open_idx >= len(src) or src[open_idx] != open_ch:
        return None
    depth = 0
    i, n = open_idx, len(src)
    while i < n:
        if src.startswith("'''", i):
            end = src.find("'''", i + 3)
            i = (end + 3) if end != -1 else n
            continue
        ch = src[i]
        if ch in ('"', "'", '`'):
            q = ch
            i += 1
            while i < n:
                if src[i] == '\\' and i + 1 < n:
                    i += 2
                    continue
                if src[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if ch == open_ch:
            depth += 1
            if depth > MAX_YAML_DEPTH:
                raise ValueError(f'DBML nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return src[open_idx + 1 : i], i
        i += 1
    return None


def _unquote_dbml_ident(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] in ('"', "'", '`') and s[-1] == s[0]:
        s = s[1:-1]
    return s.strip()


def _split_dbml_table_col(ref_expr: str) -> tuple[str, str]:
    """Parse `[schema.]table.column` (with optional quotes) into `(table_name, col_name)`."""
    parts = [p for p in re.findall(r'"[^"]+"|`[^`]+`|[^.\s()]+', ref_expr.strip()) if p]
    if len(parts) >= 2:
        return _unquote_dbml_ident(parts[-2]), _unquote_dbml_ident(parts[-1])
    if len(parts) == 1:
        return _unquote_dbml_ident(parts[0]), 'id'
    return '', ''


def _split_dbml_settings(settings_str: str) -> list[str]:
    """Split DBML `[pk, not null, ref: > users.id]` settings on top-level commas."""
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    in_q: str | None = None
    i, n = 0, len(settings_str)
    while i < n:
        ch = settings_str[i]
        if in_q:
            cur.append(ch)
            if ch == '\\' and i + 1 < n:
                cur.append(settings_str[i + 1])
                i += 2
                continue
            if ch == in_q:
                in_q = None
            i += 1
            continue
        if ch in ('"', "'", '`'):
            in_q = ch
            cur.append(ch)
        elif ch in '([{':
            depth += 1
            cur.append(ch)
        elif ch in ')]}' and depth > 0:
            depth -= 1
            cur.append(ch)
        elif ch == ',' and depth == 0:
            seg = ''.join(cur).strip()
            if seg:
                parts.append(seg)
            cur = []
        else:
            cur.append(ch)
        i += 1
    tail = ''.join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


_DBML_REF_EXPR_RE = re.compile(
    r'^\s*([^\s<>-]+(?:\.[^\s<>-]+)+)\s*(<>|[><-])\s*([^\s<>-\[]+(?:\.[^\s<>-\[]+)+)'
)


def import_dbml(text: str, *, title: str | None = None) -> dict[str, Any]:
    """Parse DBML (`Table`, `Ref`, `Enum`, `TableGroup`, `Project`) into a crow's-foot `entity` ERD."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('DBML input is empty')
    _check_input_size(text, 'DBML input')

    cleaned = _strip_dbml_comments(_strip_code_fence(text))
    project_name: str | None = None
    tables: OrderedDict[str, dict[str, Any]] = OrderedDict()  # lower_name -> table info
    alias_to_key: dict[str, str] = {}
    enums: OrderedDict[str, list[str]] = OrderedDict()
    groups: OrderedDict[str, list[str]] = OrderedDict()
    refs: list[dict[str, str]] = []

    _BLOCK_RE = re.compile(
        r'\b(Project|TableGroup|Table|Enum|Ref)\b',
        re.I,
    )

    pos = 0
    n = len(cleaned)
    while pos < n:
        m = _BLOCK_RE.search(cleaned, pos)
        if not m:
            break
        kw = m.group(1).lower()
        cur = m.end()

        if kw == 'ref':
            # Two forms:
            # 1) `Ref [name]: a.id < b.a_id [delete: cascade]`
            # 2) `Ref [name] { a.id < b.a_id }`
            # Scan to first `:` or `{` or newline
            m_delim = re.search(r'[:{\n]', cleaned[cur:])
            if not m_delim:
                pos = cur
                continue
            dch = m_delim.group(0)
            dpos = cur + m_delim.start()
            if dch == '{':
                bal = _extract_dbml_balanced(cleaned, dpos, '{', '}')
                if bal is None:
                    raise ValueError('DBML Ref block has unclosed `{`')
                body, close_i = bal
                for ln in body.splitlines():
                    mr = _DBML_REF_EXPR_RE.match(ln.strip())
                    if mr:
                        lt, lc = _split_dbml_table_col(mr.group(1))
                        op = mr.group(2)
                        rt, rc = _split_dbml_table_col(mr.group(3))
                        refs.append({'lt': lt, 'lc': lc, 'op': op, 'rt': rt, 'rc': rc})
                pos = close_i + 1
            elif dch == ':':
                line_end = cleaned.find('\n', dpos + 1)
                if line_end == -1:
                    line_end = n
                expr = cleaned[dpos + 1 : line_end].strip()
                mr = _DBML_REF_EXPR_RE.match(expr)
                if mr:
                    lt, lc = _split_dbml_table_col(mr.group(1))
                    op = mr.group(2)
                    rt, rc = _split_dbml_table_col(mr.group(3))
                    refs.append({'lt': lt, 'lc': lc, 'op': op, 'rt': rt, 'rc': rc})
                pos = line_end + 1
            else:
                pos = dpos + 1
            continue

        # Find opening `{` for Project / Table / Enum / TableGroup
        brace_idx = cleaned.find('{', cur)
        if brace_idx == -1:
            break
        header = cleaned[cur:brace_idx].strip()
        bal = _extract_dbml_balanced(cleaned, brace_idx, '{', '}')
        if bal is None:
            raise ValueError(f"DBML {kw} block '{header}' has unclosed `{{`")
        body, close_i = bal
        pos = close_i + 1

        if kw == 'project':
            pname = _unquote_dbml_ident(header)
            if pname and not project_name:
                project_name = pname
            continue

        if kw == 'enum':
            # Optional schema prefix `public.status`
            ename = _unquote_dbml_ident(header.split('.')[-1])
            vals: list[str] = []
            for raw_ln in body.splitlines():
                ln = raw_ln.strip()
                if not ln:
                    continue
                # Strip `[note: '...']`
                ln_clean = re.sub(r'\[.*\]\s*$', '', ln).strip()
                val = _unquote_dbml_ident(ln_clean)
                if val:
                    vals.append(val)
            if ename:
                enums[ename] = vals
            continue

        if kw == 'tablegroup':
            gname = _unquote_dbml_ident(re.sub(r'\[.*\]\s*$', '', header).strip()) or 'Group'
            members: list[str] = []
            for raw_ln in body.splitlines():
                ln = raw_ln.strip()
                if not ln or ln.lower().startswith('note'):
                    continue
                tref = _unquote_dbml_ident(ln.split('.')[-1])
                if tref:
                    members.append(tref.lower())
            if members:
                groups[gname] = members
            continue

        if kw == 'table':
            # Header: `[schema.]name [as alias] [headercolor: #...]`
            hdr_no_attr = re.sub(r'\[.*\]', '', header).strip()
            m_as = re.match(r'^(.+?)\s+as\s+([A-Za-z_][A-Za-z0-9_]*)$', hdr_no_attr, re.I)
            if m_as:
                raw_tname = m_as.group(1).strip()
                t_alias = m_as.group(2).strip()
            else:
                raw_tname = hdr_no_attr
                t_alias = ''
            # Take last dot segment if schema-qualified
            t_parts = [p for p in re.findall(r'"[^"]+"|`[^`]+`|[^.\s]+', raw_tname) if p]
            tname = _unquote_dbml_ident(t_parts[-1]) if t_parts else _unquote_dbml_ident(raw_tname)
            if not tname:
                continue
            tkey = tname.lower()
            if t_alias:
                alias_to_key[t_alias.lower()] = tkey

            cols: OrderedDict[str, dict[str, Any]] = OrderedDict()
            # Walk body lines, skipping nested `indexes { ... }` and `Note { ... }` blocks
            b_pos = 0
            b_len = len(body)
            while b_pos < b_len:
                # Skip whitespace
                while b_pos < b_len and body[b_pos].isspace():
                    b_pos += 1
                if b_pos >= b_len:
                    break
                # Detect sub-block (`indexes { ... }` or `Note { ... }` or `Note: '''...'''`)
                m_sub = re.match(r'(indexes|note|checks)\b', body[b_pos:], re.I)
                if m_sub:
                    after_kw = b_pos + m_sub.end()
                    # Check if followed by `{` on same line or `:`
                    m_next = re.match(r'\s*([:{])', body[after_kw:])
                    if m_next:
                        if m_next.group(1) == '{':
                            sb = _extract_dbml_balanced(body, after_kw + m_next.start(1), '{', '}')
                            b_pos = (sb[1] + 1) if sb else b_len
                            continue
                        else:
                            # `Note: '''...'''` or `Note: '...'`
                            val_start = after_kw + m_next.end()
                            while val_start < b_len and body[val_start] in ' \t':
                                val_start += 1
                            if body.startswith("'''", val_start):
                                end_q = body.find("'''", val_start + 3)
                                b_pos = (end_q + 3) if end_q != -1 else b_len
                                continue
                            nl = body.find('\n', val_start)
                            b_pos = (nl + 1) if nl != -1 else b_len
                            continue

                # Read one column line (respecting `[...]` that may span spaces/commas)
                line_start = b_pos
                nl = body.find('\n', b_pos)
                line_end = nl if nl != -1 else b_len
                line_s = body[line_start:line_end].strip()
                b_pos = line_end + 1 if nl != -1 else b_len
                if not line_s:
                    continue

                # Extract optional trailing `[settings]`
                settings_raw = ''
                br_i = line_s.find('[')
                if br_i != -1:
                    sbal = _extract_dbml_balanced(line_s, br_i, '[', ']')
                    if sbal is not None:
                        settings_raw = sbal[0]
                        col_decl = line_s[:br_i].strip()
                    else:
                        col_decl = line_s
                else:
                    col_decl = line_s

                # Parse `col_name col_type` (supporting quoted col name or quoted/parameterized type)
                m_col = re.match(
                    r'^("[^"]+"|`[^`]+`|[A-Za-z_][A-Za-z0-9_]*)\s+(.+)$',
                    col_decl,
                )
                if not m_col:
                    continue
                cname = _unquote_dbml_ident(m_col.group(1))
                ctype = _unquote_dbml_ident(m_col.group(2).strip())
                ctype = re.sub(r'\s*\(\s*', '(', ctype)
                ctype = re.sub(r'\s*,\s*', ',', ctype)
                ctype = re.sub(r'\s*\)', ')', ctype)

                is_pk = False
                is_uq = False
                is_not_null = False
                is_fk = False

                if settings_raw:
                    for item in _split_dbml_settings(settings_raw):
                        il = item.lower().strip()
                        if il in ('pk', 'primary key'):
                            is_pk = True
                            is_not_null = True
                        elif il == 'unique':
                            is_uq = True
                        elif il == 'not null':
                            is_not_null = True
                        elif il.startswith('ref:'):
                            ref_rhs = item[4:].strip()
                            m_ir = re.match(r'^(<>|[><-])\s*(.+)$', ref_rhs)
                            if m_ir:
                                op = m_ir.group(1)
                                rt, rc = _split_dbml_table_col(m_ir.group(2))
                                if rt:
                                    refs.append({'lt': tname, 'lc': cname, 'op': op, 'rt': rt, 'rc': rc})
                                    if op in ('>', '-'):
                                        is_fk = True

                cols[cname.lower()] = {
                    'name': cname,
                    'type': ctype,
                    'pk': is_pk,
                    'fk': is_fk,
                    'unique': is_uq,
                    'not_null': is_not_null,
                }

            tables[tkey] = {'name': tname, 'cols': cols}

    if not tables and not enums:
        raise ValueError('DBML input contains no Table or Enum definitions')

    def _resolve_tkey(raw_name: str) -> str:
        low = raw_name.lower()
        return alias_to_key.get(low, low)

    # Mark FK columns & identify referenced parent tables
    referenced_parents: set[str] = set()
    resolved_refs: list[dict[str, Any]] = []
    for r in refs:
        lk = _resolve_tkey(r['lt'])
        rk = _resolve_tkey(r['rt'])
        if lk not in tables or rk not in tables:
            continue
        op = r['op']
        if op == '>':
            # left (many/FK) -> right (one/PK)
            parent_k, child_k, fk_col = rk, lk, r['lc']
            card = '1:n'
        elif op == '<':
            # left (one/PK) -> right (many/FK)
            parent_k, child_k, fk_col = lk, rk, r['rc']
            card = '1:n'
        elif op == '-':
            parent_k, child_k, fk_col = rk, lk, r['lc']
            card = '1:1'
        else:  # '<>'
            parent_k, child_k, fk_col = lk, rk, r['lc']
            card = 'm:n'

        if card in ('1:n', '1:1'):
            cobj = tables[child_k]['cols'].get(fk_col.lower())
            if cobj:
                cobj['fk'] = True
            referenced_parents.add(parent_k)
        resolved_refs.append({
            'parent': parent_k,
            'child': child_k,
            'fk_col': fk_col,
            'card': card,
        })

    # Assign IDs
    used_ids: set[str] = set()
    tid_map: dict[str, str] = {}
    eid_map: dict[str, str] = {}
    for tkey, info in tables.items():
        tid_map[tkey] = _sanitize_id(info['name'], used_ids, prefix='tbl')
    for ename in enums:
        eid_map[ename.lower()] = _sanitize_id(f'enum_{ename}', used_ids, prefix='en')

    elements: list[dict[str, Any]] = []

    # Emit TableGroup frames
    grp_cols = ('l4', 'l3', 'l6')
    for g_idx, (gname, mem_keys) in enumerate(groups.items()):
        resolved_mems = [tid_map[_resolve_tkey(mk)] for mk in mem_keys if _resolve_tkey(mk) in tid_map]
        if not resolved_mems:
            continue
        gid = _sanitize_id(f'tg_{gname}', used_ids, prefix='tg')
        elements.append({
            't': 'frame',
            'id': gid,
            'title': gname,
            'contains': resolved_mems,
            'color': grp_cols[g_idx % len(grp_cols)],
            'dashed': True,
            'fill': 'soft',
        })

    # Emit Table entities
    enum_edges: list[tuple[str, str, str]] = []
    for tkey, info in tables.items():
        field_lines: list[str] = []
        for col in info['cols'].values():
            flags: list[str] = []
            if col['pk']:
                flags.append('PK')
            if col['fk']:
                flags.append('FK')
            if col['unique'] and not col['pk']:
                flags.append('UQ')
            flag_s = f"  {', '.join(flags)}" if flags else ''
            field_lines.append(f"{col['name']}: {col['type']}{flag_s}")
            base_t = col['type'].split('(')[0].strip().lower()
            if base_t in eid_map:
                enum_edges.append((tid_map[tkey], eid_map[base_t], col['name']))
        if not field_lines:
            field_lines.append('(no columns)')
        ent: dict[str, Any] = {
            't': 'entity',
            'id': tid_map[tkey],
            'name': info['name'],
            'fields': field_lines,
        }
        if tkey in referenced_parents:
            ent['color'] = 'l4'
        elements.append(ent)

    # Emit Enum entities
    for ename, evals in enums.items():
        show_vals = evals[:10]
        if len(evals) > 10:
            show_vals.append(f'+{len(evals) - 10} more')
        if not show_vals:
            show_vals = ['(empty)']
        elements.append({
            't': 'entity',
            'id': eid_map[ename.lower()],
            'name': f'«enum» {ename}',
            'fields': show_vals,
            'color': 'l6',
        })

    # Emit crow's-foot relationship arrows
    seen_fk: set[tuple[str, str, str]] = set()
    for rel in resolved_refs:
        p_id = tid_map[rel['parent']]
        c_id = tid_map[rel['child']]
        if p_id == c_id:
            continue
        fk_col = rel['fk_col']
        dedup = (p_id, c_id, fk_col.lower())
        if dedup in seen_fk:
            continue
        seen_fk.add(dedup)

        col_obj = tables[rel['child']]['cols'].get(fk_col.lower(), {})
        is_not_null = bool(col_obj.get('not_null'))
        card = rel['card']
        if card == '1:1':
            tail_k = 'one'
            head_k = 'one' if is_not_null else 'zero-one'
        elif card == 'm:n':
            tail_k = 'many'
            head_k = 'many'
        else:
            tail_k = 'one'
            head_k = 'one-many' if is_not_null else 'zero-many'

        arr: dict[str, Any] = {
            't': 'arrow',
            'from': p_id,
            'to': c_id,
            'tail': tail_k,
            'head': head_k,
            'size': 15,
            'labelDy': -22,
        }
        if fk_col:
            arr['text'] = fk_col
        elements.append(arr)

    seen_en: set[tuple[str, str]] = set()
    for src_id, dst_id, col_name in enum_edges:
        if (src_id, dst_id) in seen_en:
            continue
        seen_en.add((src_id, dst_id))
        elements.append({
            't': 'arrow',
            'from': src_id,
            'to': dst_id,
            'dashed': True,
            'color': 'muted',
            'text': col_name,
            'size': 14,
        })

    spec: dict[str, Any] = {
        'strategy': 'data-model',
        'layout': 'dag-lr',
        'layoutRankGap': 124,
        'layoutGap': 56,
        'elements': elements,
    }
    eff_title = title or project_name
    if eff_title:
        spec['title'] = _trunc(eff_title, 100)
    return spec


__all__ = [
    'MAX_DECOMPRESSED_BYTES',
    'MAX_INPUT_BYTES',
    'MAX_XML_ELEMENTS',
    '_snap_hex_to_token',
    'import_dbml',
    'import_dot',
    'import_drawio',
    'import_excalidraw',
    'import_otel',
]
