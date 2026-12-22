"""Zero-dependency Live Preview Studio v3 for `scripts/ve.py --studio`.

Runs a local `http.server.ThreadingHTTPServer` bound to `127.0.0.1` serving:
  - `GET /`               Self-contained Studio v3 HTML UI: Light / Dark / Split view with the exact
                          `engine/theme.py` tokens, style & palette pickers (kept in the spec), pan/zoom,
                          click-to-jump SVG hit overlay, drag to move, corner handles to resize, edge dots
                          to connect two shapes, undo/redo, an inspector for label, color, fill style and
                          size, 1-click Auto-Fix, template / code import modal, searchable preset picker
                          (414 presets + 177 aliases), lint panel, PNG/SVG/Excalidraw/JSON downloads,
                          and a live JSON editor with Save.
  - `GET /api/state`      Current render state snapshot JSON (including `node_map`).
  - `GET /api/spec`       Current spec JSON.
  - `GET /api/presets`    Search the presets & aliases (`?q=...&domain=...&limit=...`).
  - `GET /api/templates`  List the built-in `examples/*.json` templates or fetch one (`?name=<slug>`).
  - `POST /api/render`    Update `style`, `palette`, or ad-hoc `spec` JSON and re-render.
  - `POST /api/move`      Move/resize a spec element by `(dx, dy, w?, h?)` and return updated JSON + SVG.
  - `POST /api/connect`   Add an arrow between two shapes.
  - `POST /api/update_item` Update allowlisted shape properties (`_ALLOWED_ITEM_PATCH_KEYS`).
  - `POST /api/png`       The figure as a PNG at twice its size, in `theme` light or dark.
  - `POST /api/autofix`   Run `ve_autofix.autofix_spec` on the active spec and re-render.
  - `POST /api/import`    Convert Mermaid, SQL, Terraform, draw.io and the other import formats into a live spec.
  - `POST /api/save`      Write the current spec back to the launched JSON spec file on disk.
  - `GET /events`         Server-Sent Events stream pushing version updates on file changes.
  - `GET /fonts/<f>`      Local repo WOFF2 fonts (`Patrick Hand`, `Nunito`, `IBM Plex Mono`).

Playwright's synchronous browser pages are owned by a single dedicated worker thread
so concurrent HTTP/SSE/watcher threads never violate greenlet thread affinity.
Pass `dry_run=True` or a custom `renderer` callable for fast headless unit testing.
"""
from __future__ import annotations

import copy
import datetime
import html as _html
import json
import math
import pathlib
import queue
import re
import signal
import sys
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import ve_autofix as VAF
import ve_components as VC
import ve_core as _vc
import ve_fs_guard as FSG
import ve_importers as VI
import ve_lint as _vl
import ve_render as _vr
import ve_schema as VS
import ve_sync_layout as VSYNC
from ve_core import GOC_WEB, ROOT, STYLES, T, Loi, RenderContext

MAX_SSE_SUBSCRIBERS = 16
MAX_CONCURRENT_REQUESTS = 32
STUDIO_REQUEST_TIMEOUT = 30.0
_STUDIO_CSP = (
    "default-src 'self'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'none'"
)


def _theme_tokens_css() -> str:
    """Emit exact light and dark CSS custom properties directly from `engine/theme.py`."""
    def _vars(idx: int) -> str:
        rows = [f'--{k}:{v[idx]}' for k, v in T.TOKENS.items()]
        rows += [f'--{k}:{v[idx]}' for k, v in T.UI_TOKENS.items()]
        rows += [f'--{k}:{v[idx]}' for k, v in T.FILL_TOKENS.items()]
        return ';'.join(rows)

    return (
        f':root,[data-theme="light"]{{{_vars(0)}}}\n'
        f'[data-theme="dark"]{{{_vars(1)}}}'
    )


def _studio_fonts_css() -> str:
    """Rewrite repo `assets/fonts/fonts.css` to point to Studio's `/fonts/` endpoint."""
    f = ROOT / 'assets' / 'fonts' / 'fonts.css'
    if not f.is_file():
        return ''
    css = f.read_text(encoding='utf-8')
    return css.replace('url(', 'url(/fonts/')


def _studio_palette_css(pal: dict | None) -> str:
    """Build palette CSS variable overrides scoped for Light, Dark, and Split panes."""
    if not pal or (not pal.get('tokens') and not pal.get('fills')):
        return ''
    light_parts = [f'--{k}:{v[0]}' for k, v in pal.get('tokens', {}).items()]
    light_parts += [f'--{k}:{v[0]}' for k, v in pal.get('fills', {}).items()]
    dark_parts = [f'--{k}:{v[1]}' for k, v in pal.get('tokens', {}).items()]
    dark_parts += [f'--{k}:{v[1]}' for k, v in pal.get('fills', {}).items()]
    l_css, d_css = ';'.join(light_parts), ';'.join(dark_parts)
    return (
        f':root,[data-theme="light"]{{{l_css}}}\n'
        f'[data-theme="dark"]{{{d_css}}}'
    )


def _placeholder_dry_run_svg(name: str, elems: int, ok: bool) -> str:
    """Compact tokenized placeholder SVG emitted when Studio runs in `dry_run=True` mode."""
    status = 'Validated (dry-run)' if ok else 'Validation failed (dry-run)'
    accent = 'var(--node)' if ok else 'var(--err)'
    return (
        f'<svg viewBox="0 0 480 140" xmlns="http://www.w3.org/2000/svg" class="dg" data-placeholder="1">'
        f'<rect x="8" y="8" width="464" height="124" rx="12" fill="var(--fill-soft)" '
        f'stroke="{accent}" stroke-width="2" stroke-dasharray="6 4"/>'
        f'<text x="240" y="58" text-anchor="middle" font-family="Nunito,sans-serif" '
        f'font-size="18" fill="var(--ink)">{_html.escape(name)}</text>'
        f'<text x="240" y="88" text-anchor="middle" font-family="Nunito,sans-serif" '
        f'font-size="14" fill="var(--muted)">{_html.escape(status)} — {elems} elements</text>'
        f'</svg>'
    )


_ID_LINE_RE = re.compile(r'"id"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _scan_spec_id_lines(spec: dict, spec_text: str | None = None) -> dict[str, int]:
    """Map every spec item `full_id` (including prefixed `group` children) to its 1-based JSON line."""
    if not isinstance(spec, dict):
        return {}
    text = spec_text if isinstance(spec_text, str) and spec_text else json.dumps(spec, ensure_ascii=False, indent=2)

    occ_by_raw: dict[str, list[int]] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in _ID_LINE_RE.finditer(line):
            try:
                raw_id = json.loads(f'"{m.group(1)}"')
            except Exception:
                raw_id = m.group(1)
            occ_by_raw.setdefault(raw_id, []).append(lineno)

    line_by_full: dict[str, int] = {}

    def _walk(arr: list, prefix: str) -> None:
        for e in arr:
            if not isinstance(e, dict):
                continue
            raw_id = e.get('id')
            if isinstance(raw_id, str) and raw_id:
                fid = prefix + raw_id
                lines = occ_by_raw.get(raw_id)
                if lines:
                    line_by_full.setdefault(fid, lines.pop(0))
                elif fid in occ_by_raw and occ_by_raw[fid]:
                    line_by_full.setdefault(fid, occ_by_raw[fid].pop(0))
            if e.get('t') == 'group' and isinstance(e.get('elements'), list):
                _walk(e['elements'], prefix + str(e.get('prefix') or ''))

    for key in ('elements', 'components', 'shapes'):
        arr = spec.get(key)
        if isinstance(arr, list):
            _walk(arr, '')

    # Include any remaining raw matches that didn't map through the walk
    for raw_id, lines in occ_by_raw.items():
        if lines and raw_id not in line_by_full:
            line_by_full[raw_id] = lines[0]
    return line_by_full


_EXPORT_MARGIN = _vc.LE_XUAT


def _scene_origin_from_elements(els: list[dict]) -> tuple[float, float]:
    """Compute top-left `(min_x, min_y)` of non-deleted Excalidraw scene elements."""
    min_x = float('inf')
    min_y = float('inf')
    for el in els:
        if not isinstance(el, dict) or el.get('isDeleted'):
            continue
        bb = VSYNC._el_bbox(el)
        if bb is not None:
            if bb[0] < min_x:
                min_x = bb[0]
            if bb[1] < min_y:
                min_y = bb[1]
    if not math.isfinite(min_x) or not math.isfinite(min_y):
        return 0.0, 0.0
    return min_x, min_y


def _drawn_fill_styles(els: list[dict]) -> dict[str, str]:
    """`{shape id: fill style of its largest filled part}` as drawn; a shape without any fill is left out."""
    largest: dict[str, tuple[float, str]] = {}
    for el in els:
        eid = str(el.get('id') or '')
        if el.get('backgroundColor') in (None, 'transparent') or eid.endswith('~hach~paper'):
            continue
        shape, area = eid.split('~')[0], (el.get('width') or 0) * (el.get('height') or 0)
        if area > largest.get(shape, (0, ''))[0]:
            largest[shape] = (area, str(el.get('fillStyle') or 'solid'))
    return {shape: look for shape, (_, look) in largest.items()}


def build_node_map(
    spec: dict,
    *,
    spec_text: str | None = None,
    ctx: RenderContext | None = None,
    excalidraw_doc: dict | None = None,
    base_dir: pathlib.Path | None = None,
) -> dict[str, dict]:
    """Build `item_id -> {x, y, w, h, svgX, svgY, line, kind, label, movable}` for Click-to-Jump & Drag-to-Move."""
    if not isinstance(spec, dict):
        return {}
    if spec.get('extends') and base_dir is not None:
        spec_els = _vc.nap(pathlib.Path(base_dir) / '_inline_.json', preloaded=spec, root_dir=base_dir)
    else:
        spec_els = VSYNC._merged_spec_elements(spec)
    if not spec_els:
        return {}

    line_map = _scan_spec_id_lines(spec, spec_text)
    active_ctx = ctx if ctx is not None else RenderContext.from_spec(spec)
    sk, raw, hinh, _lint_arrows, _goc = _vc.dung(spec_els, ctx=active_ctx)
    conv = _vl._synth_conv(sk, raw)
    fill_styles = _drawn_fill_styles(conv)

    exca_els = (excalidraw_doc.get('elements') if isinstance(excalidraw_doc, dict) else None) or []
    origin_x, origin_y = _scene_origin_from_elements(exca_els if exca_els else conv)
    conv_by_id = {str(e['id']): e for e in conv if isinstance(e, dict) and e.get('id')}

    # Walk spec elements (including auto-fit frames for Click-to-Jump) in document order
    spec_entries: list[tuple[str, dict, bool]] = []
    seen: set[str] = set()
    skip_types = frozenset({'arrow', 'line', 'fanout', 'fanin', 'pair', 'callout', 'boundary', 'brace', 'axis', 'span', 'group'})

    def _walk(arr: list, prefix: str) -> None:
        for e in arr:
            if not isinstance(e, dict):
                continue
            t = e.get('t')
            if t == 'group' and isinstance(e.get('elements'), list):
                _walk(e['elements'], prefix + str(e.get('prefix') or ''))
                continue
            raw_id = e.get('id')
            if not isinstance(raw_id, str) or not raw_id.strip() or not t or t in skip_types:
                continue
            fid = prefix + raw_id
            if fid in seen:
                continue
            seen.add(fid)
            spec_entries.append((fid, e, VSYNC._is_movable_spec_item(e)))

    for key in ('elements', 'components', 'shapes'):
        arr = spec.get(key)
        if isinstance(arr, list):
            _walk(arr, '')

    node_map: dict[str, dict] = {}
    for fid, item, is_movable in spec_entries:
        hb = hinh.get(fid)
        if hb is not None:
            bx = float(hb['x'])
            by = float(hb['y'])
            bw = float(hb.get('w', 0))
            bh = float(hb.get('h', 0))
        elif fid in conv_by_id:
            bb = VSYNC._el_bbox(conv_by_id[fid])
            if bb is None:
                continue
            bx, by, bw, bh = bb
        else:
            continue

        t = str(item.get('t') or 'shape')
        preset = item.get('preset')
        kind = f'node:{preset}' if (t == 'node' and preset) else t
        raw_lbl = item.get('text') or item.get('title') or item.get('name') or ''
        if not raw_lbl and t == 'node' and preset:
            _, entry = VC.resolve_preset(preset)
            if entry:
                raw_lbl = entry[3]
        label = str(raw_lbl).replace('\n', ' ').strip() or fid

        can_w, can_h = VSYNC._supports_size_update(item)
        can_resize_w = bool(is_movable and can_w)
        can_resize_h = bool(is_movable and can_h)
        node_map[fid] = {
            'x': round(bx, 2),
            'y': round(by, 2),
            'w': round(max(bw, 8.0), 2),
            'h': round(max(bh, 8.0), 2),
            'svgX': round(bx - origin_x + _EXPORT_MARGIN, 2),
            'svgY': round(by - origin_y + _EXPORT_MARGIN, 2),
            'line': int(line_map.get(fid, 0)),
            't': t,
            'kind': kind,
            'label': label,
            'sub': str(item.get('sub') or ''),
            'c': str(item.get('color') or ''),
            'fill': str(item.get('fill') or ''),
            'fillStyle': fill_styles.get(fid, ''),
            'dashed': bool(item.get('dashed', False)),
            'icon': str(item.get('icon') or item.get('logo') or ''),
            'movable': bool(is_movable),
            'resizable': bool(can_resize_w or can_resize_h),
            'resizableW': can_resize_w,
            'resizableH': can_resize_h,
        }
    return node_map


def search_presets_catalog(query: str = '', *, domain: str = '', provider: str = '', limit: int = 40) -> dict:
    """Search all presets & aliases in `ve_components.PRESETS` / `PRESET_ALIASES`."""
    q_raw = str(query or '').strip()
    q_low = q_raw.lower()
    dom_low = str(domain or '').strip().lower()
    prov_low = str(provider or '').strip().lower()
    eff_limit = max(1, min(300, int(limit)))

    aliases_by_preset: dict[str, list[str]] = {}
    for alias, canon in VC.PRESET_ALIASES.items():
        aliases_by_preset.setdefault(canon, []).append(alias)

    scored: list[tuple[int, int, dict]] = []
    for idx, (pkey, (shape_fam, dw, dh, def_label, props, dom)) in enumerate(VC.PRESETS.items()):
        p_prov, p_cat, _p_col = VC.preset_meta(pkey) or ('', '', '')
        if dom_low and dom_low not in dom.lower():
            continue
        if prov_low and p_prov.lower() != prov_low:
            continue
        aliases = sorted(aliases_by_preset.get(pkey, []))
        icon = str(props.get('icon') or '')
        kind = str(props.get('kind') or '')

        score = 1
        if q_low:
            score = 0
            pk_l = pkey.lower()
            lbl_l = def_label.replace('\n', ' ').lower()
            if pk_l == q_low:
                score = 100
            elif any(a.lower() == q_low for a in aliases):
                score = 95
            elif pk_l.startswith(q_low):
                score = 80
            elif any(a.lower().startswith(q_low) for a in aliases):
                score = 75
            elif q_low in pk_l:
                score = 60
            elif any(q_low in a.lower() for a in aliases):
                score = 55
            elif q_low in lbl_l:
                score = 50
            elif q_low == shape_fam.lower() or (kind and q_low == kind.lower()) or (icon and q_low == icon.lower()):
                score = 48
            elif q_low in shape_fam.lower() or (kind and q_low in kind.lower()) or (icon and q_low in icon.lower()) or q_low in dom.lower():
                score = 40
            else:
                toks = [t for t in q_low.split() if t]
                if len(toks) > 1:
                    hay = ' '.join([pk_l, lbl_l, shape_fam.lower(), kind.lower(), icon.lower(), dom.lower()] + [a.lower() for a in aliases])
                    if all(t in hay for t in toks):
                        score = 35
            if score == 0:
                continue

        scored.append((score, idx, {
            'name': pkey,
            'preset': pkey,
            'label': def_label,
            'category': dom,
            'domain': dom,
            'provider': p_prov or None,
            'roleCategory': p_cat or None,
            'shape': shape_fam,
            'kind': kind,
            'icon': icon,
            'w': dw,
            'h': dh,
            'aliases': aliases,
            'snippet': {
                't': 'node',
                'preset': pkey,
                'id': pkey,
                'text': def_label,
            },
        }))

    if q_low:
        scored.sort(key=lambda it: (-it[0], it[1]))
    items = [it[2] for it in scored[:eff_limit]]
    return {
        'ok': True,
        'query': q_raw,
        'totalPresets': len(VC.PRESETS),
        'totalAliases': len(VC.PRESET_ALIASES),
        'count': len(items),
        'presets': items,
    }


# ───────────────────────── Studio v3 Item Patch, Templates & Import Helpers ─────────────────────────
_ALLOWED_ITEM_PATCH_KEYS = frozenset({
    'label', 'text', 't', 'sub', 'c', 'color', 'fill', 'fillStyle', 'dashed', 'icon', 'w', 'h',
    'variant', 'shadow',
})
_COLOR_TOKEN_ALIASES: dict[str, str] = {
    **_vc.COLOR_ALIASES,
    'accent': 'l4',
    'sec': 'l3',
}
_VALID_COLOR_TOKENS = frozenset(_vc.MAU.keys()) | frozenset(_vc.LIT.keys()) | frozenset(_COLOR_TOKEN_ALIASES.keys()) | {'code-fg'}
_BASE_FILL_TOKENS = frozenset({'soft', 'code', 'ink'}) | frozenset(k[5:] for k in T.FILL_LIGHT) | frozenset(_vc.LIT.keys())
_VALID_FILL_TOKENS = _BASE_FILL_TOKENS | frozenset(k for k, v in _COLOR_TOKEN_ALIASES.items() if v in _BASE_FILL_TOKENS)
_VALID_PATCH_SHAPE_TYPES = frozenset({
    'box', 'ellipse', 'diamond', 'service', 'db', 'cache', 'bucket', 'queue',
    'gateway', 'lb', 'cloud', 'window', 'doc', 'person', 'monitor', 'ai',
    'card', 'sticky', 'frame', 'cloudzone', 'text', 'node', 'cloudsvc',
    'hexagon', 'octagon', 'parallelogram', 'trapezoid', 'chevron',
    'stadium', 'pill', 'cylinder', 'banner', 'actor', 'isostack', 'comparison',
    'context_window', 'packet', 'radar', 'datastruct', 'isoscene',
})
_ICON_TOKEN_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$')
_CTRL_CHAR_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_MAX_IMPORT_SOURCE_BYTES = 2 * 1024 * 1024
_MIN_ITEM_DIM = 20.0
_MAX_ITEM_DIM = 2400.0
_TITLE_LABEL_TYPES = frozenset({'frame', 'cloudzone', 'code'})


def _check_safe_string(val, field_name: str, max_len: int) -> str:
    if not isinstance(val, str):
        raise ValueError(f'{field_name} must be a string')
    if len(val) > max_len:
        raise ValueError(f'{field_name} exceeds maximum length of {max_len} characters')
    if _CTRL_CHAR_RE.search(val):
        raise ValueError(f'{field_name} contains disallowed control characters')
    return val


def _validate_item_icon_token(raw_val: str, *, libs: list[str] | None = None) -> str:
    s = raw_val.strip()
    if '/' in s or '\\' in s or '..' in s or '\x00' in s or not _ICON_TOKEN_RE.fullmatch(s):
        raise ValueError(f"Invalid icon token: '{raw_val}'")
    key = s.lower()
    logos = VC._nap_logos()
    logo_pool = set(logos.get('icons', {})) | set(logos.get('aliases', {})) | set(_vc._nap_icon(libs=libs))
    if key not in logo_pool:
        raise ValueError(f"Unknown icon token: '{raw_val}'")
    return key


def apply_item_patch(
    spec: dict,
    item_id: str,
    patch: dict,
    *,
    libs: list[str] | None = None,
) -> tuple[dict, list[str]]:
    """Validate and apply an allowlisted property patch to `item_id` in a deep copy of `spec`.

    Returns `(updated_spec, updated_fields)`. Raises `LookupError` if `item_id` is not found
    and `ValueError` for disallowed keys, invalid tokens, path traversal, or non-finite dims.
    """
    if not isinstance(spec, dict):
        raise ValueError('spec must be a JSON object')
    if not isinstance(item_id, str) or not item_id.strip() or len(item_id) > 200:
        raise ValueError('id must be a non-empty string')
    if not isinstance(patch, dict) or not patch:
        raise ValueError('patch must be a non-empty JSON object')

    disallowed = [k for k in patch if k not in _ALLOWED_ITEM_PATCH_KEYS]
    if disallowed:
        raise ValueError(f"Disallowed patch key(s): {', '.join(sorted(map(str, disallowed)))}")

    updated_spec = copy.deepcopy(spec)
    item, _movable = VSYNC.find_spec_item(updated_spec, item_id.strip())
    if item is None:
        raise LookupError(f"Unknown item id: '{item_id}'")

    updated_fields: list[str] = []

    # Validate & apply `t` first so subsequent `label` / `w` / `h` rules see the target type
    if 't' in patch:
        raw_t = patch['t']
        if not isinstance(raw_t, str) or raw_t.strip() not in _VALID_PATCH_SHAPE_TYPES:
            raise ValueError(f"Invalid or unsupported shape type: '{raw_t}'")
        new_t = raw_t.strip()
        if item.get('contains') and new_t not in ('frame', 'cloudzone'):
            raise ValueError("Cannot change type of an auto-fit container with 'contains'")
        if new_t == 'node' and not item.get('preset'):
            raise ValueError("Cannot switch type to 'node' without an existing 'preset'")
        item['t'] = new_t
        if new_t != 'node':
            item.pop('preset', None)
        allowed_for_t = VS.TYPE_KEYS.get(new_t, VS.COMMON_KEYS)
        if 'kind' in item and 'kind' not in allowed_for_t:
            item.pop('kind', None)
        updated_fields.append('t')

    # Label (`label` maps to `name`/`title`/`text` per element type; `text` updates `text` directly)
    if 'label' in patch:
        val = patch['label']
        cur_t = str(item.get('t') or '')
        if cur_t == 'entity' or ('name' in item and 'text' not in item and 'title' not in item):
            lbl_key = 'name'
        elif cur_t in _TITLE_LABEL_TYPES or ('title' in item and 'text' not in item):
            lbl_key = 'title'
        else:
            lbl_key = 'text'
        if val is None:
            item.pop(lbl_key, None)
        else:
            item[lbl_key] = _check_safe_string(val, 'label', 500)
        updated_fields.append(lbl_key)

    if 'text' in patch:
        val = patch['text']
        if val is None:
            item.pop('text', None)
        else:
            item['text'] = _check_safe_string(val, 'text', 500)
        if 'text' not in updated_fields:
            updated_fields.append('text')

    if 'sub' in patch:
        val = patch['sub']
        if val is None:
            item.pop('sub', None)
        else:
            s_val = _check_safe_string(val, 'sub', 240)
            if s_val.strip() == '':
                item.pop('sub', None)
            else:
                item['sub'] = s_val
        updated_fields.append('sub')

    # Color (`c` or `color`)
    for ck in ('c', 'color'):
        if ck not in patch:
            continue
        val = patch[ck]
        follows = 'fill' not in patch and _vc.resolve_color_token(item.get('fill')) in _vc.ACCENT      # a coloured fill goes with the outline
        if val is None or (isinstance(val, str) and val.strip() == ''):
            item.pop('color', None)
            if follows:
                item.pop('fill')
        else:
            if not isinstance(val, str):
                raise ValueError(f'{ck} must be a string color token')
            tok = val.strip()
            norm_tok = _COLOR_TOKEN_ALIASES.get(tok, tok)
            if norm_tok not in _VALID_COLOR_TOKENS:
                raise ValueError(f"Invalid color token: '{val}'")
            item['color'] = norm_tok
            if follows:
                item['fill'] = _vc.VC._safe_fill(norm_tok, 'soft')
        if 'color' not in updated_fields:
            updated_fields.append('color')

    # Fill
    if 'fill' in patch:
        val = patch['fill']
        if val is None or (isinstance(val, str) and val.strip() in ('', 'none')):
            item.pop('fill', None)
        else:
            if not isinstance(val, str):
                raise ValueError('fill must be a string fill token')
            tok = val.strip()
            norm_tok = _COLOR_TOKEN_ALIASES.get(tok, tok)
            if norm_tok not in _VALID_FILL_TOKENS:
                raise ValueError(f"Invalid fill token: '{val}'")
            item['fill'] = norm_tok
        updated_fields.append('fill')

    # Fill style: solid / hachure / cross-hatch; None hands the whole fill back to the style of the figure
    if 'fillStyle' in patch:
        val = patch['fillStyle']
        if val is None:
            item.pop('fillStyle', None)
            item.pop('fill', None)
        elif val in VS.VALID_FILL_STYLES:
            item['fillStyle'] = val
        else:
            raise ValueError(f"Invalid fillStyle: '{val}'. Use: {', '.join(VS.VALID_FILL_STYLES)}")
        updated_fields.append('fillStyle')

    # Dashed
    if 'dashed' in patch:
        val = patch['dashed']
        if not isinstance(val, bool):
            raise ValueError('dashed must be a boolean')
        if val:
            item['dashed'] = True
        else:
            item.pop('dashed', None)
        updated_fields.append('dashed')

    # Icon (strict allowlisted token, blocks path traversal)
    if 'icon' in patch:
        val = patch['icon']
        if val is None or (isinstance(val, str) and val.strip() == ''):
            item.pop('icon', None)
        else:
            if not isinstance(val, str):
                raise ValueError('icon must be a string token')
            item['icon'] = _validate_item_icon_token(val, libs=libs)
        updated_fields.append('icon')

    # Dimensions (`w`, `h`) — finite positive numbers clamped cleanly into [20, 2400]
    if 'w' in patch or 'h' in patch:
        can_w, can_h = VSYNC._supports_size_update(item)
        if not can_w and not can_h:
            raise ValueError(f"Item '{item_id}' does not support explicit w/h dimensions")
        for dk, allowed_dim in (('w', can_w), ('h', can_h)):
            if dk not in patch:
                continue
            raw_d = patch[dk]
            if isinstance(raw_d, bool) or not isinstance(raw_d, (int, float)):
                raise ValueError(f'{dk} must be a finite positive number')
            fval = float(raw_d)
            if not math.isfinite(fval) or fval <= 0:
                raise ValueError(f'{dk} must be a finite positive number')
            if allowed_dim:
                clamped = max(_MIN_ITEM_DIM, min(_MAX_ITEM_DIM, fval))
                item[dk] = VSYNC._snap(clamped)
                updated_fields.append(dk)

    return updated_spec, updated_fields


def _examples_template_map() -> dict[str, pathlib.Path]:
    """Return a strict `slug -> resolved_path` allowlist confined to repo `examples/*.json`."""
    ex_dir = (ROOT / 'examples').resolve()
    if not ex_dir.is_dir():
        return {}
    out: dict[str, pathlib.Path] = {}
    for p in sorted(ex_dir.glob('*.json')):
        try:
            rp = p.resolve()
        except OSError:
            continue
        if rp.is_file() and rp.parent == ex_dir:
            out[p.stem] = rp
    return out


def _derive_template_title(slug: str, data: dict) -> str:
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
    cleaned = re.sub(r'^\d+[a-z]?-', '', slug).replace('-', ' ').strip()
    return cleaned.title() if cleaned else slug


def list_builtin_templates() -> dict:
    """List all built-in templates from `examples/*.json` (slug, title, strategy, element count)."""
    tmap = _examples_template_map()
    items: list[dict] = []
    for slug, path in tmap.items():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        els = data.get('elements')
        elem_count = len(els) if isinstance(els, list) else 0
        raw_desc = str(data.get('_') or '').strip()
        desc = raw_desc if len(raw_desc) <= 180 else (raw_desc[:177].rstrip() + '...')
        items.append({
            'slug': slug,
            'name': slug,
            'title': _derive_template_title(slug, data),
            'strategy': str(data.get('strategy') or 'general'),
            'description': desc,
            'elements': elem_count,
            'elementCount': elem_count,
            'hasExtends': bool(data.get('extends')),
        })
    return {
        'ok': True,
        'count': len(items),
        'templates': items,
    }


def load_builtin_template(slug: str, *, standalone: bool = False) -> dict:
    """Load and validate one allowlisted template from `examples/*.json` by stem slug."""
    if not isinstance(slug, str) or not slug.strip():
        raise ValueError('Template name must be a non-empty string')
    s = slug.strip()
    if '/' in s or '\\' in s or '..' in s or '\x00' in s:
        raise ValueError(f"Invalid template name: '{slug}'")
    tmap = _examples_template_map()
    target = tmap.get(s)
    if target is None:
        raise LookupError(f"Unknown template: '{s}'")

    raw_text = target.read_text(encoding='utf-8')
    spec_obj = json.loads(raw_text)
    if not isinstance(spec_obj, dict):
        raise ValueError(f"Template '{s}' is not a valid JSON object")

    title = _derive_template_title(s, spec_obj)
    strategy = str(spec_obj.get('strategy') or 'general')

    if standalone and spec_obj.get('extends'):
        ex_dir = (ROOT / 'examples').resolve()
        merged_els = _vc.nap(target, preloaded=spec_obj, root_dir=ex_dir)
        inline_spec = {k: v for k, v in spec_obj.items() if k not in ('extends', 'remove', 'dimBase')}
        inline_spec['elements'] = merged_els
        spec_obj = inline_spec
        raw_text = json.dumps(spec_obj, ensure_ascii=False, indent=2)

    return {
        'ok': True,
        'slug': s,
        'name': s,
        'title': title,
        'strategy': strategy,
        'spec': spec_obj,
        'specText': raw_text,
    }


_ALLOWED_LOCAL_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1'})


def _extract_host_without_port(host_val: str | None) -> str | None:
    if not host_val:
        return None
    h = host_val.strip()
    if not h or any(c.isspace() for c in h) or '/' in h or '@' in h:
        return None
    if h.startswith('['):
        end_br = h.find(']')
        if end_br == -1:
            return None
        inner = h[1:end_br].lower()
        rest = h[end_br + 1:]
        if rest and (not rest.startswith(':') or not rest[1:].isdigit()):
            return None
        return inner
    if ':' in h:
        host_part, port_part = h.rsplit(':', 1)
        if not port_part.isdigit():
            return None
        h = host_part
    return h.lower()


def _is_allowed_local_host(host_val: str | None) -> bool:
    return _extract_host_without_port(host_val) in _ALLOWED_LOCAL_HOSTS


def _is_allowed_local_origin(origin_val: str | None, server_port: int | None = None) -> bool:
    if origin_val is None:
        return True
    s = origin_val.strip()
    if not s:
        return False
    parsed = urlparse(s)
    if parsed.scheme not in ('http', 'https'):
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if (parsed.hostname or '').lower() not in _ALLOWED_LOCAL_HOSTS:
        return False
    if server_port is not None:
        try:
            eff_port = parsed.port
        except ValueError:
            return False
        if eff_port is None:
            eff_port = 443 if parsed.scheme == 'https' else 80
        if eff_port != int(server_port):
            return False
    return True


def _validate_http_relative_path(raw_val, base_dir: pathlib.Path | None, field_name: str) -> pathlib.Path:
    if not isinstance(raw_val, str) or not raw_val.strip():
        raise ValueError(f'{field_name} must be a non-empty string path')
    s = raw_val.strip()
    if '\x00' in s or pathlib.Path(s).is_absolute():
        raise ValueError(f'{field_name} path must stay within the spec directory')
    if base_dir is None:
        raise ValueError(f'{field_name} file paths are not allowed without a spec base directory')
    base_resolved = base_dir.resolve()
    cand = FSG.resolve_confined_path(
        s,
        base_dir=base_resolved,
        root_dir=base_resolved,
        label=field_name,
    )
    if cand == base_resolved:
        raise ValueError(f'{field_name} path must stay within the spec directory')
    return cand


def _validate_http_palette(pal_val, base_dir: pathlib.Path | None):
    if pal_val is None or isinstance(pal_val, dict):
        return pal_val
    if not isinstance(pal_val, str):
        raise ValueError('palette must be a string or JSON object')
    s = pal_val.strip()
    if not s or s in VS.PALETTES:
        return s
    cand = _validate_http_relative_path(s, base_dir, 'palette')
    if not cand.is_file():
        raise ValueError(
            f"palette '{s}' is not a built-in palette ({' '.join(VS.PALETTES)}) "
            f'or an existing JSON file in the spec directory'
        )
    return str(cand)


def _validate_http_extends_chain(
    spec_dict: dict,
    base_dir: pathlib.Path | None,
    *,
    cur_dir: pathlib.Path | None = None,
    seen: set[pathlib.Path] | None = None,
) -> None:
    """Recursively verify every `extends` target in a spec chain stays within `base_dir` without symlinks."""
    ext_val = spec_dict.get('extends')
    if ext_val is None:
        return
    if not isinstance(ext_val, str) or not ext_val.strip():
        raise ValueError('extends must be a non-empty string path')
    s = ext_val.strip()
    if '\x00' in s or pathlib.Path(s).is_absolute():
        raise ValueError('extends path must stay within the spec directory')
    if base_dir is None:
        raise ValueError('extends file paths are not allowed without a spec base directory')
    root_resolved = base_dir.resolve()
    parent_resolved = (cur_dir or base_dir).resolve()
    cand = FSG.resolve_confined_path(
        s,
        base_dir=parent_resolved,
        root_dir=root_resolved,
        label='extends',
    )
    if cand == root_resolved:
        raise ValueError('extends path must stay within the spec directory')
    if seen is None:
        seen = set()
    if cand in seen:
        return
    seen.add(cand)
    if cand.is_file():
        try:
            next_spec = json.loads(FSG.open_readonly_nofollow(cand).decode('utf-8'))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return
        if isinstance(next_spec, dict):
            _validate_http_extends_chain(next_spec, root_resolved, cur_dir=cand.parent, seen=seen)


def _validate_http_spec_paths(spec_dict: dict | None, base_dir: pathlib.Path | None) -> dict | None:
    if spec_dict is None:
        return None
    sanitized = copy.deepcopy(spec_dict)
    if 'palette' in sanitized and sanitized['palette'] is not None:
        sanitized['palette'] = _validate_http_palette(sanitized['palette'], base_dir)
    if sanitized.get('source') is not None:
        _validate_http_relative_path(sanitized['source'], base_dir, 'source')
    if sanitized.get('extends') is not None:
        _validate_http_extends_chain(sanitized, base_dir)
    return sanitized


class StudioController:
    """Thread-safe controller managing spec state, warm Playwright rendering, watching, and SSE."""

    def __init__(
        self,
        spec_source,
        *,
        name: str | None = None,
        style: str | None = None,
        palette: str | dict | None = None,
        target: str | None = None,
        col: int | None = None,
        scale: float = 1.0,
        lang: str | None = None,
        strict: bool = False,
        libs: list[str] | None = None,
        import_format: str | None = None,
        dry_run: bool = False,
        renderer=None,
        watch: bool = True,
        poll_interval: float = 0.3,
        engine_fn=None,
        max_sse_subscribers: int = MAX_SSE_SUBSCRIBERS,
    ):
        self._lock = threading.RLock()
        self._png_lock = threading.Lock()       # one extra Chromium at a time
        self._sub_lock = threading.Lock()
        self._subscribers: list[queue.Queue] = []
        self._max_sse_subscribers = max(1, int(max_sse_subscribers))
        self._stop_evt = threading.Event()

        self._spec_path: pathlib.Path | None = None
        self._base_dir: pathlib.Path | None = None
        self._import_format = import_format
        self._lang = lang
        self._strict = bool(strict)
        self._libs = list(libs or [])
        self._target = target
        self._col = col
        self._scale = float(scale)
        self._dry_run = bool(dry_run)
        self._custom_renderer = renderer
        self._engine_fn = engine_fn
        self._watch = bool(watch)
        self._poll_interval = max(0.05, float(poll_interval))

        self._tmp_dir = tempfile.TemporaryDirectory(prefix='ve-studio-')
        self._out_dir = pathlib.Path(self._tmp_dir.name)

        self._spec: dict = {}
        self._spec_text: str = '{}'
        self._ignore_mtime: dict | None = None
        self._init_load_error: str | None = None
        if isinstance(spec_source, (str, pathlib.Path)):
            self._spec_path = pathlib.Path(spec_source).resolve()
            self._base_dir = self._spec_path.parent
            self._name = name or self._spec_path.stem
            try:
                self._spec, self._spec_text = self._load_spec_from_disk()
            except (Exception, SystemExit) as exc:
                msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                self._init_load_error = f'failed to load {self._spec_path.name}: {msg}'
                self._spec = {}
                self._spec_text = '{}'
        elif isinstance(spec_source, dict):
            self._name = name or 'figure'
            self._spec = copy.deepcopy(spec_source)
            self._spec_text = json.dumps(self._spec, ensure_ascii=False, indent=2)
        else:
            self._tmp_dir.cleanup()
            raise TypeError(f'spec_source must be a path or dict, got {type(spec_source).__name__}')

        # Picked outside the spec (CLI flag or API); None leaves the choice to the spec and its style
        self._style_pick: str | None = style if style in STYLES else None
        self._palette_pick: dict | None = None
        if palette:
            try:
                self._palette_pick = VS.load_palette(self._resolve_palette_arg(palette), _vc.chet)
            except Loi:
                pass
        self._cli_picks = (self._style_pick, self._palette_pick)

        self._version = 0
        self._state: dict = {
            'version': 0,
            'ok': True,
            'name': self._name,
            'style': self._style_pick or 'sketch',
            'palette': 'default',
            'paletteCss': '',
            'width': 0.0,
            'height': 0.0,
            'smallestText': 0.0,
            'errors': [],
            'warnings': [],
            'svg': '',
            'excalidraw': None,
            'node_map': {},
            'canSave': self.can_save,
            'updatedAt': '',
        }

        # Dedicated single-threaded Playwright worker (only when live browser rendering is active)
        self._pw_queue: queue.Queue | None = None
        self._pw_thread: threading.Thread | None = None
        if not self._dry_run and self._custom_renderer is None:
            self._pw_queue = queue.Queue()
            self._pw_thread = threading.Thread(
                target=self._playwright_worker, name='ve-studio-pw', daemon=True
            )
            self._pw_thread.start()

        # Initial render
        self.render_now(_initial_error=self._init_load_error)

        # File watcher thread
        self._watch_thread: threading.Thread | None = None
        self._init_watch_mtimes: dict | None = None
        if self._watch and self._spec_path is not None:
            try:
                self._init_watch_mtimes = _vr._mtimes(self._watch_paths())
            except (Exception, SystemExit):
                self._init_watch_mtimes = {}
            self._watch_thread = threading.Thread(
                target=self._watch_loop, name='ve-studio-watch', daemon=True
            )
            self._watch_thread.start()

    @property
    def stopped(self) -> threading.Event:
        return self._stop_evt

    @property
    def can_save(self) -> bool:
        return self._spec_path is not None and not self._import_format

    def _resolve_palette_arg(self, raw_pal):
        """Resolve relative spec/palette file paths against `self._base_dir`."""
        if isinstance(raw_pal, str):
            s = raw_pal.strip()
            if s and s not in VS.PALETTES and self._base_dir is not None:
                p = pathlib.Path(s)
                if not p.is_absolute():
                    rel = self._base_dir / s
                    if rel.is_file():
                        return str(rel)
                if not p.is_file():
                    rel = self._base_dir / s
                    if rel.is_file():
                        return str(rel)
        return raw_pal

    def _load_spec_from_disk(self) -> tuple[dict, str]:
        assert self._spec_path is not None
        raw_text = self._spec_path.read_text(encoding='utf-8')
        if self._import_format:
            import ve_importers as VI
            parsed = VI.import_source(self._import_format, raw_text, filename=self._spec_path.name)
            return parsed, json.dumps(parsed, ensure_ascii=False, indent=2)
        parsed = json.loads(raw_text)
        return parsed, raw_text

    def _build_ctx(self, spec_dict: dict, style: str | None, palette_dict: dict | None) -> RenderContext:
        cli_flags = {'--style': style} if style else {}
        if self._target:
            cli_flags['--target'] = self._target
        return RenderContext.from_spec(
            spec_dict if isinstance(spec_dict, dict) else {},
            cli_flags=cli_flags,
            cli_col=self._col,
            cli_pal=palette_dict,
            scale=self._scale,
            svg_only=True,
            libs=self._libs,
            base_dir=self._base_dir,
        )

    def _playwright_worker(self) -> None:
        """Own Playwright browser + dual pages on a single thread for the Studio lifetime."""
        assert self._pw_queue is not None
        pages = None
        pw_cm = None
        browser = None
        bctx = None

        def _teardown_pages():
            nonlocal pages, pw_cm, browser, bctx
            pages = None
            for obj in (bctx, browser):
                if obj is not None:
                    try:
                        obj.close()
                    except Exception:
                        pass
            bctx = None
            browser = None
            if pw_cm is not None:
                try:
                    pw_cm.stop()
                except Exception:
                    pass
                pw_cm = None

        def _ensure_pages():
            nonlocal pages, pw_cm, browser, bctx
            if pages is not None:
                return pages
            try:
                eng = (self._engine_fn or _vr._engine)()
                from playwright.sync_api import sync_playwright
                eng._ensure_bundle(prefer_slim=True)
                pw_cm = sync_playwright()
                p = pw_cm.start()
                browser = _vr._launch(p)
                bctx = browser.new_context(device_scale_factor=self._scale)
                loi: list[str] = []
                exca_pg, preview_pg = _vr._init_browser_pages(
                    bctx, GOC_WEB, eng, loi, cot=self._col or _vc.COT
                )
                pages = (exca_pg, preview_pg, bctx)
                return pages
            except BaseException:
                _teardown_pages()
                raise

        try:
            while True:
                item = self._pw_queue.get()
                if item is None:
                    break
                spec_dict, ctx, out_box, done_evt = item
                try:
                    pgs = _ensure_pages()
                    rec = _vr.render_spec(
                        spec_dict,
                        self._out_dir,
                        name=self._name,
                        ctx=ctx,
                        dry_run=False,
                        strict=self._strict,
                        base_dir=self._base_dir,
                        root_dir=self._base_dir,
                        lang=self._lang,
                        quiet=True,
                        engine_fn=self._engine_fn,
                        _pages=pgs,
                    )
                    out_box['result'] = rec
                except Loi as exc:
                    out_box['error'] = exc
                except (Exception, SystemExit) as exc:
                    out_box['error'] = exc
                    _teardown_pages()
                finally:
                    done_evt.set()
        finally:
            _teardown_pages()

    def _execute_render(self, spec_dict: dict, ctx: RenderContext) -> dict:
        if self._custom_renderer is not None:
            return self._custom_renderer(spec_dict, ctx, self._name)
        if self._dry_run:
            return _vr.render_spec(
                spec_dict,
                self._out_dir,
                name=self._name,
                ctx=ctx,
                dry_run=True,
                strict=self._strict,
                base_dir=self._base_dir,
                root_dir=self._base_dir,
                lang=self._lang,
                quiet=True,
                engine_fn=self._engine_fn,
            )
        assert self._pw_queue is not None
        if self._pw_thread is not None and not self._pw_thread.is_alive():
            raise RuntimeError('Playwright render worker is not running')
        out_box: dict = {}
        done_evt = threading.Event()
        self._pw_queue.put((spec_dict, ctx, out_box, done_evt))
        done_evt.wait()
        if 'error' in out_box:
            raise out_box['error']
        return out_box['result']

    def render_now(
        self,
        *,
        spec: dict | None = None,
        spec_text: str | None = None,
        style: str | None = None,
        palette: str | dict | None = None,
        reload_disk: bool = False,
        _initial_error: str | None = None,
    ) -> dict:
        """Re-render using updated spec/style/palette and notify all SSE subscribers."""
        with self._lock:
            load_err = _initial_error
            if reload_disk and self._spec_path is not None:
                try:
                    self._spec, self._spec_text = self._load_spec_from_disk()
                except (Exception, SystemExit) as exc:
                    msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                    load_err = f'failed to load {self._spec_path.name}: {msg}'
            elif spec is not None:
                cli_style, cli_palette = self._cli_picks        # they count again once the spec names none
                if spec.get('style') != self._spec.get('style'):            # written into the spec after it was picked
                    self._style_pick = None if spec.get('style') else cli_style
                if spec.get('palette') != self._spec.get('palette'):
                    self._palette_pick = None if spec.get('palette') else cli_palette
                self._spec = copy.deepcopy(spec)
                self._spec_text = (
                    spec_text
                    if isinstance(spec_text, str) and spec_text.strip()
                    else json.dumps(self._spec, ensure_ascii=False, indent=2)
                )

            if style is not None:
                if style not in STYLES:
                    raise ValueError(f"style '{style}' is not valid. Use: {' '.join(STYLES)}")
                self._style_pick = style

            if palette is not None:
                try:        # an empty palette takes the pick back: the spec and its style decide again
                    self._palette_pick = VS.load_palette(self._resolve_palette_arg(palette), _vc.chet) if palette else None
                except Loi as exc:
                    raise ValueError(str(exc).lstrip('✗ ')) from exc

            cur_spec = copy.deepcopy(self._spec)
            cur_spec_text = self._spec_text
            cur_style = self._style_pick
            cur_pal_dict = copy.deepcopy(self._palette_pick)

        updated_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
        ctx_built: RenderContext | None = None

        if load_err:
            rec = {
                'ok': False,
                'width': 0.0,
                'height': 0.0,
                'smallestText': 0.0,
                'errors': [load_err],
                'warnings': [],
                'svg': '',
                'outputs': {},
            }
            exca_obj = None
        else:
            try:
                ctx_built = self._build_ctx(cur_spec, cur_style, cur_pal_dict)
                rec = self._execute_render(cur_spec, ctx_built)
            except Loi as exc:
                msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
                rec = {
                    'ok': False,
                    'width': 0.0,
                    'height': 0.0,
                    'smallestText': 0.0,
                    'errors': [msg],
                    'warnings': [],
                    'svg': '',
                    'outputs': {},
                }
            except (Exception, SystemExit) as exc:
                rec = {
                    'ok': False,
                    'width': 0.0,
                    'height': 0.0,
                    'smallestText': 0.0,
                    'errors': [f'{type(exc).__name__}: {exc}'],
                    'warnings': [],
                    'svg': '',
                    'outputs': {},
                }

            exca_obj = rec.get('excalidraw')
            if exca_obj is None:
                exca_file = (rec.get('outputs') or {}).get('excalidraw')
                if exca_file and pathlib.Path(exca_file).is_file():
                    try:
                        exca_obj = json.loads(pathlib.Path(exca_file).read_text(encoding='utf-8'))
                    except Exception:
                        exca_obj = None

        node_map: dict[str, dict] = {}
        if not load_err and isinstance(cur_spec, dict) and cur_spec:
            try:
                node_map = build_node_map(
                    cur_spec,
                    spec_text=cur_spec_text,
                    ctx=ctx_built,
                    excalidraw_doc=exca_obj,
                    base_dir=self._base_dir,
                )
            except (Exception, SystemExit):
                node_map = {}

        svg_str = rec.get('svg') or ''
        if not svg_str and self._dry_run:
            svg_str = _placeholder_dry_run_svg(self._name, int(rec.get('elements', 0)), bool(rec.get('ok')))

        shown_pal = ctx_built.palette if ctx_built else (cur_pal_dict or _vc.default_palette())
        with self._lock:
            self._version += 1
            snapshot = {
                'version': self._version,
                'ok': bool(rec.get('ok')),
                'name': self._name,
                'style': ctx_built.style if ctx_built else (cur_style or 'sketch'),
                'palette': shown_pal.get('name', 'default'),
                'paletteCss': _studio_palette_css(shown_pal),
                'width': float(rec.get('width', 0.0) or 0.0),
                'height': float(rec.get('height', 0.0) or 0.0),
                'smallestText': float(rec.get('smallestText', 0.0) or 0.0),
                'errors': list(rec.get('errors') or []),
                'warnings': list(rec.get('warnings') or []),
                'svg': svg_str,
                'excalidraw': exca_obj,
                'node_map': node_map,
                'canSave': self.can_save,
                'updatedAt': updated_at,
            }
            self._state = snapshot

        self._broadcast({
            'version': snapshot['version'],
            'ok': snapshot['ok'],
            'updatedAt': snapshot['updatedAt'],
        })
        return copy.deepcopy(snapshot)

    def move_node(
        self,
        item_id: str,
        dx: float,
        dy: float,
        *,
        new_w: float | None = None,
        new_h: float | None = None,
    ) -> dict:
        """Move (and optionally resize) `item_id` in the active spec, re-render, and return snapshot + JSON."""
        with self._lock:
            found, movable = VSYNC.find_spec_item(self._spec, item_id)
            if found is None:
                raise LookupError(f"Unknown item id: '{item_id}'")
            if not movable:
                raise ValueError(f"Item '{item_id}' cannot be moved directly")
            updated_spec, _changed = VSYNC.apply_node_move(
                self._spec, item_id, dx, dy, new_w=new_w, new_h=new_h, base_dir=self._base_dir
            )
            formatted_text = json.dumps(updated_spec, ensure_ascii=False, indent=2)
            self._spec = updated_spec
            self._spec_text = formatted_text

        snap = self.render_now(spec=updated_spec, spec_text=formatted_text)
        snap['spec'] = copy.deepcopy(updated_spec)
        snap['specText'] = formatted_text
        moved_info: dict = {'id': item_id, 'dx': dx, 'dy': dy}
        if new_w is not None:
            moved_info['w'] = new_w
        if new_h is not None:
            moved_info['h'] = new_h
        snap['moved'] = moved_info
        return snap

    def update_item(self, item_id: str, patch: dict) -> dict:
        """Apply an allowlisted property patch to `item_id`, re-render, and return snapshot + JSON."""
        with self._lock:
            info = self._state['node_map'].get(item_id) or {}
            if isinstance(patch, dict) and patch.get('fillStyle') and 'fill' not in patch and not info.get('fillStyle'):
                stroke = patch.get('c') or patch.get('color') or info.get('c')
                patch = {**patch, 'fill': _vc.VC._safe_fill(_COLOR_TOKEN_ALIASES.get(stroke, stroke), 'soft')}
            updated_spec, updated_fields = apply_item_patch(
                self._spec, item_id, patch, libs=self._libs
            )
            formatted_text = json.dumps(updated_spec, ensure_ascii=False, indent=2)
            self._spec = updated_spec
            self._spec_text = formatted_text

        snap = self.render_now(spec=updated_spec, spec_text=formatted_text)
        snap['spec'] = copy.deepcopy(updated_spec)
        snap['specText'] = formatted_text
        snap['updated'] = {'id': item_id, 'fields': updated_fields}
        return snap

    def connect(self, start: str, end: str) -> dict:
        """Add an arrow from shape `start` to shape `end`, re-render, and return snapshot + JSON + the id of the arrow."""
        with self._lock:
            for shape in (start, end):
                if shape not in self._state['node_map']:
                    raise LookupError(f"Unknown item id: '{shape}'")
            if start == end:
                raise ValueError('An arrow needs two different shapes')
            spec = copy.deepcopy(self._spec)
            els = next(spec[k] for k in VSYNC._SPEC_LIST_KEYS if isinstance(spec.get(k), list))
            base, n = f'{start}-{end}', 1
            while VSYNC.find_spec_item(spec, arrow_id := base if n == 1 else f'{base}-{n}')[0] is not None:
                n += 1
            arrow = {'t': 'arrow', 'id': arrow_id, 'from': start, 'to': end}
            if not spec.get('layout'):          # an automatic layout routes its own arrows
                arrow['route'] = 'auto'
            els.append(arrow)
            text = json.dumps(spec, ensure_ascii=False, indent=2)
        snap = self.render_now(spec=spec, spec_text=text)
        return {**snap, 'spec': spec, 'specText': text, 'connected': arrow_id}

    def png(self, theme: str) -> bytes:
        """The figure on screen as a 2x PNG in `theme` (`light` or `dark`), as `ve.py --scale 2` writes it."""
        if theme not in ('light', 'dark'):
            raise ValueError(f"theme must be light or dark, got '{theme}'")
        if self._dry_run or self._custom_renderer is not None:
            raise ValueError('PNG needs Chromium: start the Studio without --dry-run')
        with self._lock:
            spec, style, pal = copy.deepcopy(self._spec), self._style_pick, copy.deepcopy(self._palette_pick)
        with self._png_lock, tempfile.TemporaryDirectory(prefix='ve-studio-png-') as tmp:
            rec = _vr.render_spec(spec, tmp, name='figure', ctx=self._build_ctx(spec, style, pal).copy(svg_only=False, scale=2.0),
                                  base_dir=self._base_dir, root_dir=self._base_dir, lang=self._lang, engine_fn=self._engine_fn)
            path = (rec.get('outputs') or {}).get(f'{theme}Png')
            if not path:
                raise ValueError('; '.join(rec.get('errors') or ['the figure could not be rendered']))
            return pathlib.Path(path).read_bytes()

    def autofix_current_spec(self, *, aggressive: bool = False, max_rounds: int = 4) -> dict:
        """Run `ve_autofix.autofix_spec` on the active spec, re-render if changed, and return summary."""
        eff_rounds = max(1, min(8, int(max_rounds)))
        with self._lock:
            cur_spec = copy.deepcopy(self._spec)
            cur_spec_text = self._spec_text
            cur_style = self._style_pick
            cur_pal_dict = copy.deepcopy(self._palette_pick)

        # Ensure any `extends`/`palette`/`source` paths stay strictly confined before autofix reads them
        _validate_http_spec_paths(cur_spec, self._base_dir)

        try:
            ctx_built = self._build_ctx(cur_spec, cur_style, cur_pal_dict)
            res = VAF.autofix_spec(
                cur_spec,
                max_rounds=eff_rounds,
                aggressive=bool(aggressive),
                ctx=ctx_built,
                base_dir=self._base_dir,
            )
        except (Exception, SystemExit) as exc:
            msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
            raise ValueError(f'Auto-fix failed: {msg}') from exc

        if res.compile_error:
            raise ValueError(f'Auto-fix failed: {res.compile_error}')

        if res.changed:
            formatted_text = json.dumps(res.spec, ensure_ascii=False, indent=2)
            snap = self.render_now(spec=res.spec, spec_text=formatted_text)
            out_spec = copy.deepcopy(res.spec)
        else:
            formatted_text = cur_spec_text
            snap = self.get_state()
            out_spec = cur_spec

        return {
            'ok': True,
            'changed': bool(res.changed),
            'rounds': int(res.rounds),
            'actions': [a.to_dict() for a in res.actions],
            'warningsBefore': list(res.warnings_before),
            'warningsAfter': list(res.warnings_after),
            'spec': out_spec,
            'specText': formatted_text,
            'state': snap,
        }

    def import_source_spec(self, source: str, *, fmt: str = 'auto', title: str | None = None) -> dict:
        """Convert external code (`mermaid`, `sql`, `k8s`, ...) into a live Studio spec."""
        if not isinstance(source, str) or not source.strip():
            raise ValueError('source must be a non-empty string')
        if len(source.encode('utf-8')) > _MAX_IMPORT_SOURCE_BYTES:
            raise OverflowError('Import source exceeds 2 MiB limit')
        if not isinstance(fmt, str) or not fmt.strip():
            raise ValueError('format must be a non-empty string')
        norm_fmt = fmt.strip().lower()
        if norm_fmt not in VI.SUPPORTED_FORMATS:
            raise ValueError(
                f"Unsupported import format '{fmt}'. Use: {', '.join(VI.SUPPORTED_FORMATS)}"
            )
        clean_title: str | None = None
        if title is not None:
            clean_title = _check_safe_string(title, 'title', 200).strip() or None

        try:
            detected_fmt = VI.detect_format(source) if norm_fmt == 'auto' else norm_fmt
            spec_dict = VI.import_source(detected_fmt, source, title=clean_title)
        except (Exception, SystemExit) as exc:
            msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
            raise ValueError(f'Import failed: {msg}') from exc

        if not isinstance(spec_dict, dict):
            raise ValueError('Import produced invalid spec')
        safe_spec = _validate_http_spec_paths(spec_dict, self._base_dir)
        assert safe_spec is not None
        formatted_text = json.dumps(safe_spec, ensure_ascii=False, indent=2)
        snap = self.render_now(spec=safe_spec, spec_text=formatted_text)
        return {
            'ok': True,
            'detectedFormat': detected_fmt,
            'spec': copy.deepcopy(safe_spec),
            'specText': formatted_text,
            'state': snap,
        }

    def save_spec(self, spec: dict | None = None, *, spec_text: str | None = None) -> dict:
        """Persist the active (or supplied) spec back to the launched JSON spec file."""
        if not self.can_save or self._spec_path is None:
            raise ValueError('Cannot save: Studio was not started with a writable JSON spec file')

        need_render = spec is not None
        with self._lock:
            if spec is not None:
                self._spec = copy.deepcopy(spec)
                self._spec_text = (
                    spec_text
                    if isinstance(spec_text, str) and spec_text.strip()
                    else json.dumps(self._spec, ensure_ascii=False, indent=2)
                )
            to_write = json.dumps(self._spec, ensure_ascii=False, indent=2) + '\n'
            FSG.atomic_write_text_nofollow(self._spec_path, to_write, encoding='utf-8')
            formatted_text = to_write.rstrip('\n')
            self._spec_text = formatted_text
            saved_spec = copy.deepcopy(self._spec)
            try:
                self._ignore_mtime = _vr._mtimes(self._watch_paths())
            except (Exception, SystemExit):
                self._ignore_mtime = None

        snap = None
        if need_render:
            snap = self.render_now(spec=saved_spec, spec_text=formatted_text)

        saved_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
        out = {
            'ok': True,
            'file': self._spec_path.name,
            'savedAt': saved_at,
        }
        if snap is not None:
            out['version'] = snap['version']
            out['state'] = snap
        return out

    def get_state(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._state)

    def get_spec(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._spec)

    def subscribe(self) -> queue.Queue | None:
        q: queue.Queue = queue.Queue(maxsize=32)
        with self._sub_lock:
            if len(self._subscribers) >= self._max_sse_subscribers:
                return None
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._sub_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, payload: dict) -> None:
        with self._sub_lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(payload)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except Exception:
                    pass

    def _watch_paths(self) -> set[pathlib.Path]:
        if self._spec_path is None:
            return set()
        if self._import_format:
            return {self._spec_path}
        return _vr._watch_deps(self._spec_path, self._lang)

    def _watch_loop(self) -> None:
        if self._init_watch_mtimes is not None:
            last = dict(self._init_watch_mtimes)
        else:
            try:
                last = _vr._mtimes(self._watch_paths())
            except (Exception, SystemExit):
                last = {}
        while not self._stop_evt.wait(self._poll_interval):
            try:
                cur = _vr._mtimes(self._watch_paths())
                if cur != last:
                    last = cur
                    with self._lock:
                        ign = self._ignore_mtime
                        if ign is not None and cur == ign:
                            self._ignore_mtime = None
                            continue
                        self._ignore_mtime = None
                    self.render_now(reload_disk=True)
            except (Exception, SystemExit):
                pass

    def close(self) -> None:
        self._stop_evt.set()
        self._broadcast({'closed': True})
        if self._watch_thread is not None and self._watch_thread.is_alive():
            self._watch_thread.join(timeout=1.5)
        if self._pw_queue is not None:
            self._pw_queue.put(None)
        if self._pw_thread is not None and self._pw_thread.is_alive():
            self._pw_thread.join(timeout=5.0)
        try:
            self._tmp_dir.cleanup()
        except Exception:
            pass


# ───────────────────────── Self-contained Studio v2 HTML App ─────────────────────────
_STUDIO_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ — Excalidraw Studio</title>
<style>
__TOKENS_CSS__
__FONTS_CSS__
</style>
<style id="ve-palette-css"></style>
<style>
*{box-sizing:border-box}
html,body{height:100%;margin:0;background:var(--bg);color:var(--ink);font-family:Nunito,system-ui,-apple-system,sans-serif;overflow:hidden}
.app{display:flex;flex-direction:column;height:100%}
.topbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 14px;background:var(--card);border-bottom:1px solid var(--line);z-index:20}
.brand{font-weight:700;font-size:15px;letter-spacing:-0.01em;margin-right:6px;display:flex;align-items:center;gap:6px}
.brand .dot{width:8px;height:8px;border-radius:999px;background:var(--node);display:inline-block}
.brand .dot.err{background:var(--err)}
.sep{width:1px;height:20px;background:var(--line);margin:0 2px}
.ctrl{display:inline-flex;align-items:center;gap:5px;font-size:13px;color:var(--muted)}
select,button,input[type="search"]{font:inherit;font-size:13px;color:var(--ink);background:var(--fill-soft);border:1px solid var(--line);border-radius:7px;padding:4px 9px;transition:background .12s,border-color .12s}
select,button{cursor:pointer}
button:hover:not(:disabled),select:hover{background:var(--hover);border-color:var(--line-strong)}
button:disabled{opacity:.45;cursor:not-allowed}
button.active{border-color:var(--l4);color:var(--l4);background:var(--fill-l4)}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--fill-soft)}
.seg button{border:none;border-radius:0;border-right:1px solid var(--line);padding:4px 9px;background:transparent}
.seg button:last-child{border-right:none}
.seg button.active{background:var(--fill-l4);color:var(--l4);font-weight:700}
.pill{display:inline-flex;align-items:center;gap:5px;font-weight:600;border-radius:999px;padding:4px 11px;font-size:12.5px}
.pill.ok{background:var(--ok-bg);color:var(--node);border-color:var(--ok-line)}
.pill.warn{background:var(--fill-warn);color:var(--ink);border-color:var(--warn)}
.pill.err{background:var(--hot-bg);color:var(--err);border-color:var(--hot-line)}
.spacer{flex:1}
.meta{font-size:12px;color:var(--muted);font-family:'IBM Plex Mono',monospace}
.lint-drawer{display:none;max-height:210px;overflow:auto;padding:10px 16px;background:var(--card);border-bottom:1px solid var(--line);font-size:13px}
.lint-drawer.open{display:block}
.lint-item{padding:4px 0;display:flex;gap:8px;align-items:flex-start}
.lint-item.err{color:var(--err)}
.lint-item.warn{color:var(--warn)}
.preset-drawer{display:none;flex-direction:column;gap:8px;padding:10px 14px;background:var(--card);border-bottom:1px solid var(--line);max-height:270px;z-index:15}
.preset-drawer.open{display:flex}
.preset-bar{display:flex;align-items:center;gap:10px}
.preset-bar input{flex:1;min-width:220px;padding:6px 10px;outline:none}
.preset-bar input:focus{border-color:var(--l4)}
.preset-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(195px,1fr));gap:7px;overflow:auto;padding:2px 0}
.preset-card{display:flex;flex-direction:column;align-items:flex-start;gap:2px;text-align:left;padding:7px 9px;border-radius:8px;background:var(--fill-soft);border:1px solid var(--line);cursor:pointer}
.preset-card:hover{border-color:var(--l4);background:var(--fill-l4)}
.preset-card .p-top{display:flex;width:100%;align-items:center;justify-content:space-between;gap:6px}
.preset-card .p-name{font-weight:700;font-size:13px;color:var(--ink)}
.preset-card .p-shape{font-size:10.5px;font-family:'IBM Plex Mono',monospace;color:var(--l4);background:var(--card);border:1px solid var(--line);border-radius:4px;padding:1px 5px}
.preset-card .p-sub{font-size:11.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;width:100%}
.preset-card .p-aliases{font-size:10.5px;font-family:'IBM Plex Mono',monospace;color:var(--muted);opacity:.85}
.workspace{flex:1;display:flex;min-height:0;position:relative}
.stage-container{flex:1;display:flex;min-width:0;min-height:0;position:relative}
.split-pane{flex:1;display:flex;flex-direction:column;min-width:0;min-height:0;position:relative;background:var(--bg);color:var(--ink)}
.split-pane.split-only{display:none}
.stage-container.split .split-pane.split-only{display:flex;border-left:1px solid var(--line)}
.pane-tag{display:none;position:absolute;top:10px;left:12px;z-index:6;font-size:11px;font-weight:700;letter-spacing:.03em;text-transform:uppercase;padding:2px 8px;border-radius:999px;background:var(--card);color:var(--muted);border:1px solid var(--line);pointer-events:none}
.stage-container.split .pane-tag{display:inline-block}
.stage-wrap{flex:1;overflow:auto;display:flex;align-items:center;justify-content:center;padding:24px;background-color:var(--bg);background-image:radial-gradient(var(--grid) 1px,transparent 1px);background-size:18px 18px}
.canvas-card{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:18px;box-shadow:0 4px 18px var(--shadow);transform-origin:center center;transition:transform .12s ease}
.canvas-card svg{display:block;max-width:none;user-select:none}
.ve-hit{fill:transparent;stroke:transparent;cursor:pointer;transition:stroke .1s,fill .1s}
.ve-hit[data-movable="1"]{cursor:grab}
.ve-hit:hover{stroke:var(--l4);stroke-width:1.6;stroke-dasharray:4 3;fill:var(--fill-l4);fill-opacity:.18}
.ve-hit.selected{stroke:var(--l4);stroke-width:2.2;stroke-dasharray:none;fill:var(--fill-l4);fill-opacity:.14}
.ve-drag-ghost{fill:var(--fill-l4);fill-opacity:.32;stroke:var(--l4);stroke-width:2;stroke-dasharray:5 3;pointer-events:none}
.ve-resize-handle{fill:var(--card);stroke:var(--l4);stroke-width:1.8;vector-effect:non-scaling-stroke}
.ve-resize-handle:hover{fill:var(--l4)}
.ve-resize-handle[data-handle="nw"],.ve-resize-handle[data-handle="se"]{cursor:nwse-resize}
.ve-resize-handle[data-handle="ne"],.ve-resize-handle[data-handle="sw"]{cursor:nesw-resize}
.drag-badge{display:none;position:fixed;z-index:50;pointer-events:none;padding:4px 9px;border-radius:7px;background:var(--pre-bg);color:var(--pre-fg);border:1px solid var(--l4);font-family:'IBM Plex Mono',monospace;font-size:12px;box-shadow:0 4px 12px rgba(0,0,0,.22)}
.drag-badge.show{display:block}
.badge-cnt{display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;padding:0 5px;margin-left:4px;border-radius:999px;background:var(--warn);color:var(--chip-fg);font-size:11px;font-weight:700;font-family:'IBM Plex Mono',monospace}
button.has-warns{border-color:var(--warn);background:var(--fill-warn)}
.inspector{display:none;position:absolute;left:14px;bottom:14px;z-index:18;width:328px;max-width:calc(100% - 28px);background:var(--card);border:1px solid var(--line-strong);border-radius:11px;box-shadow:0 8px 26px var(--shadow);padding:10px 12px;flex-direction:column;gap:8px;font-size:12.5px}
.inspector.open{display:flex}
.insp-head{display:flex;align-items:center;gap:6px}
.insp-id{font-family:'IBM Plex Mono',monospace;font-weight:700;font-size:12.5px;color:var(--ink);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.insp-kind{font-family:'IBM Plex Mono',monospace;font-size:10.5px;padding:1px 6px;border-radius:999px;background:var(--fill-l4);color:var(--l4);border:1px solid var(--line)}
.insp-row{display:flex;align-items:center;gap:6px}
.insp-row label{min-width:44px;color:var(--muted);font-size:11.5px;font-weight:600}
.insp-row input[type="text"],.insp-row input[type="number"]{flex:1;min-width:0;font:inherit;font-size:12.5px;color:var(--ink);background:var(--fill-soft);border:1px solid var(--line);border-radius:6px;padding:4px 7px;outline:none}
.insp-row input:focus{border-color:var(--l4)}
.insp-dims{display:flex;align-items:center;gap:5px;flex:1}
.insp-dims input{width:68px;flex:0 0 68px;font-family:'IBM Plex Mono',monospace}
.insp-swatches{display:flex;align-items:center;gap:5px;flex-wrap:wrap;flex:1}
.swatch{width:20px;height:20px;padding:0;border-radius:999px;border:2px solid var(--line);cursor:pointer;position:relative}
.swatch:hover{transform:scale(1.1)}
.swatch.active{border-color:var(--ink);box-shadow:0 0 0 2px var(--card),0 0 0 4px var(--l4)}
.swatch.swatch-clear{background:linear-gradient(135deg,var(--card) 45%,var(--err) 46%,var(--err) 54%,var(--card) 55%)}
.insp-fills{flex:1}
.insp-fills button{flex:1;padding:3px 6px;font-size:11.5px}
.ve-connect{fill:var(--card);stroke:var(--l4);stroke-width:2;cursor:crosshair}
.ve-connect:hover{fill:var(--l4)}
.ve-connect-line{stroke:var(--l4);stroke-width:2;stroke-dasharray:6 4;pointer-events:none}
.ve-hit.target{fill:var(--l4);fill-opacity:.14;stroke:var(--l4);stroke-width:2.5}
.insp-chk{display:inline-flex;align-items:center;gap:5px;cursor:pointer;color:var(--ink);font-size:12px;margin-left:auto}
.insp-foot{display:flex;align-items:center;justify-content:flex-end;gap:6px;padding-top:2px}
.studio-toast{display:none;position:fixed;right:18px;bottom:18px;z-index:60;align-items:center;gap:10px;padding:9px 13px;border-radius:9px;background:var(--pre-bg);color:var(--pre-fg);border:1px solid var(--l4);box-shadow:0 8px 24px rgba(0,0,0,.28);font-size:12.5px;max-width:460px}
.studio-toast.show{display:flex}
.studio-toast input{font:inherit;width:210px;padding:4px 8px;border-radius:6px;border:1px solid var(--l4);background:transparent;color:var(--pre-fg);outline:none}
.studio-toast button{padding:3px 9px;font-size:12px;border-color:var(--l4);background:transparent;color:var(--pre-fg)}
.studio-toast button:hover{background:var(--l4);color:var(--chip-fg)}
.modal-backdrop{display:none;position:fixed;inset:0;z-index:70;background:var(--overlay);align-items:center;justify-content:center;padding:20px}
.modal-backdrop.open{display:flex}
.modal-dialog{width:min(860px,96vw);max-height:86vh;display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line-strong);border-radius:14px;box-shadow:0 16px 48px rgba(0,0,0,.32);overflow:hidden}
.modal-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:12px 16px;border-bottom:1px solid var(--line)}
.modal-tabs{display:inline-flex;gap:6px}
.modal-tabs button{padding:5px 12px;font-weight:600}
.modal-body{flex:1;min-height:0;overflow:auto;padding:14px 16px;display:flex;flex-direction:column;gap:12px}
.modal-panel{display:none;flex-direction:column;gap:10px;min-height:0}
.modal-panel.active{display:flex}
.tpl-controls{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.tpl-controls input[type="search"]{flex:1;min-width:220px;padding:6px 10px;outline:none}
.tpl-controls input[type="search"]:focus{border-color:var(--l4)}
.tpl-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:8px;overflow:auto;max-height:54vh;padding:2px 0}
.tpl-card{display:flex;flex-direction:column;align-items:flex-start;gap:4px;text-align:left;padding:9px 11px;border-radius:9px;background:var(--fill-soft);border:1px solid var(--line);cursor:pointer}
.tpl-card:hover{border-color:var(--l4);background:var(--fill-l4)}
.tpl-top{display:flex;width:100%;align-items:center;justify-content:space-between;gap:6px}
.tpl-title{font-weight:700;font-size:13px;color:var(--ink)}
.tpl-strat{font-size:10.5px;font-family:'IBM Plex Mono',monospace;color:var(--l4);background:var(--card);border:1px solid var(--line);border-radius:4px;padding:1px 5px;white-space:nowrap}
.tpl-slug{font-size:11px;font-family:'IBM Plex Mono',monospace;color:var(--muted)}
.tpl-desc{font-size:11.5px;color:var(--muted);line-height:1.35;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.imp-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.imp-row input[type="text"]{flex:1;min-width:180px;font:inherit;font-size:13px;color:var(--ink);background:var(--fill-soft);border:1px solid var(--line);border-radius:7px;padding:5px 9px;outline:none}
.imp-row input[type="text"]:focus{border-color:var(--l4)}
.imp-source{width:100%;min-height:260px;resize:vertical;padding:10px 12px;border-radius:8px;border:1px solid var(--line);background:var(--pre-bg);color:var(--pre-fg);font-family:'IBM Plex Mono',monospace;font-size:12.5px;line-height:1.45;outline:none;tab-size:2}
.imp-source:focus{border-color:var(--l4)}
.imp-foot{display:flex;align-items:center;justify-content:space-between;gap:10px}
.imp-err{color:var(--err);font-size:12.5px;flex:1}
.editor-pane{width:0;overflow:hidden;border-left:0 solid var(--line);background:var(--card);display:flex;flex-direction:column;transition:width .16s ease}
.editor-pane.open{width:440px;border-left-width:1px}
.editor-pane>*{min-width:439px}  /* at its final width while the panel slides open: the editor scrolls to a shape by line */
.editor-head{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 12px;border-bottom:1px solid var(--line);font-size:13px;font-weight:600}
.editor-pane textarea{flex:1;width:100%;border:none;outline:none;resize:none;padding:12px;background:var(--pre-bg);color:var(--pre-fg);font-family:'IBM Plex Mono',monospace;font-size:12.5px;line-height:1.45;tab-size:2}
.editor-foot{display:flex;gap:6px;align-items:center;padding:8px 12px;border-top:1px solid var(--line);background:var(--card)}
.editor-err{color:var(--err);font-size:12px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.editor-err.ok-msg{color:var(--node)}
</style>
</head>
<body>
<div class="app">
  <header class="topbar">
    <span class="brand"><span class="dot" id="live-dot"></span><span id="fig-name">__TITLE__</span></span>
    <span class="sep"></span>
    <div class="seg" id="btn-theme" role="group" aria-label="Theme view mode">
      <button id="btn-mode-light" data-theme-mode="light" class="active" title="Light theme">Light</button>
      <button id="btn-mode-dark" data-theme-mode="dark" title="Dark theme">Dark</button>
      <button id="btn-mode-split" data-theme-mode="split" title="Side-by-side Light and Dark view">Split</button>
    </div>
    <label class="ctrl">Style <select id="sel-style">__STYLE_OPTS__</select></label>
    <label class="ctrl">Palette <select id="sel-palette"><option value="">from style</option>__PAL_OPTS__</select></label>
    <span class="sep"></span>
    <button id="btn-lint" class="pill ok" title="Show lint errors and warnings">✓ OK</button>
    <button id="btn-autofix" title="Auto-fix geometric lint warnings (Shift+click for aggressive)">Auto-Fix<span class="badge-cnt" id="autofix-badge" style="display:none">0</span></button>
    <span class="meta" id="fig-meta"></span>
    <span class="spacer"></span>
    <button id="btn-new-import" title="Load a built-in template or import code (Mermaid, SQL, Kubernetes, draw.io, ...)">New / Import</button>
    <button id="btn-presets" title="Search & insert presets (Ctrl/Cmd+K)">+ Preset</button>
    <span class="seg" role="group" aria-label="History">
    <button id="btn-undo" title="Undo last edit, move, resize, or auto-fix (Ctrl/Cmd+Z)" aria-label="Undo" disabled>↶</button>
    <button id="btn-redo" title="Redo (Ctrl/Cmd+Shift+Z or Ctrl+Y)" aria-label="Redo" disabled>↷</button>
    </span>
    <span class="sep"></span>
    <span class="seg" role="group" aria-label="Zoom">
    <button id="btn-zout" title="Zoom out">−</button>
    <button id="btn-zfit" title="Fit to viewport">Fit</button>
    <button id="btn-zin" title="Zoom in">+</button>
    </span>
    <span class="sep"></span>
    <button id="dl-png" title="Download a 2x PNG in the theme on screen">.png</button>
    <button id="dl-svg" title="Download SVG">.svg</button>
    <button id="dl-exca" title="Download Excalidraw scene">.excalidraw</button>
    <button id="dl-json" title="Download Spec JSON">.json</button>
    <button id="btn-editor" title="Toggle live JSON editor">JSON</button>
  </header>

  <section id="lint-drawer" class="lint-drawer" aria-live="polite"></section>

  <section id="preset-drawer" class="preset-drawer" aria-label="Preset Picker">
    <div class="preset-bar">
      <input type="search" id="preset-search" placeholder="Search __TOTAL_PRESETS__ presets & __TOTAL_ALIASES__ aliases (e.g. postgres, pg, kafka, k8s, redis)..." autocomplete="off">
      <span class="meta" id="preset-meta">__TOTAL_PRESETS__ presets · __TOTAL_ALIASES__ aliases</span>
      <button id="btn-close-presets" title="Close preset picker (Esc)">✕</button>
    </div>
    <div class="preset-grid" id="preset-grid"></div>
  </section>

  <main class="workspace">
    <div class="stage-container" id="stage-container">
      <div class="split-pane" id="pane-primary" data-theme="light">
        <span class="pane-tag">Light</span>
        <div class="stage-wrap" id="stage-wrap">
          <div class="canvas-card" id="canvas-card">
            <div id="svg-host"></div>
          </div>
        </div>
      </div>
      <div class="split-pane split-only" id="pane-dark" data-theme="dark">
        <span class="pane-tag">Dark</span>
        <div class="stage-wrap" id="stage-wrap-dark">
          <div class="canvas-card" id="canvas-card-dark">
            <div id="svg-host-dark"></div>
          </div>
        </div>
      </div>

      <section class="inspector" id="quick-inspector" aria-label="Shape Quick Inspector">
        <div class="insp-head">
          <span class="insp-id" id="insp-id"></span>
          <span class="insp-kind" id="insp-kind"></span>
          <span class="spacer"></span>
          <button type="button" id="insp-close" title="Close Inspector (Esc)">✕</button>
        </div>
        <div class="insp-row">
          <label for="insp-label">Label</label>
          <input type="text" id="insp-label" placeholder="Shape label" autocomplete="off">
        </div>
        <div class="insp-row">
          <label for="insp-sub">Sub</label>
          <input type="text" id="insp-sub" placeholder="Subtitle (optional)" autocomplete="off">
        </div>
        <div class="insp-row">
          <label>Color</label>
          <div class="insp-swatches" id="insp-colors" role="group" aria-label="Shape color swatches">
            __SWATCHES__
            <button type="button" class="swatch swatch-clear" data-color="" title="Default color"></button>
          </div>
        </div>
        <div class="insp-row">
          <label>Fill</label>
          <div class="seg insp-fills" id="insp-fills" role="group" aria-label="Fill style">
            <button type="button" data-fill="" title="Let the style of the figure decide">Auto</button>
            <button type="button" data-fill="solid" title="Solid fill">Solid</button>
            <button type="button" data-fill="hachure" title="Hatched fill">Hatch</button>
            <button type="button" data-fill="cross-hatch" title="Cross-hatched fill">Cross</button>
          </div>
        </div>
        <div class="insp-row">
          <label for="insp-w">Size</label>
          <div class="insp-dims">
            <input type="number" id="insp-w" min="20" max="2400" step="4" aria-label="Width">
            <span class="meta">×</span>
            <input type="number" id="insp-h" min="20" max="2400" step="4" aria-label="Height">
          </div>
          <label class="insp-chk"><input type="checkbox" id="insp-dashed"> Dashed</label>
        </div>
        <div class="insp-foot">
          <span class="meta" id="insp-status"></span>
          <span class="spacer"></span>
          <button type="button" id="insp-apply" class="active">Apply</button>
        </div>
      </section>
    </div>
    <aside class="editor-pane" id="editor-pane">
      <div class="editor-head">
        <span>Live Spec JSON</span>
        <span class="meta" id="editor-loc">Ctrl/Cmd + Enter to render</span>
      </div>
      <textarea id="spec-editor" spellcheck="false"></textarea>
      <div class="editor-foot">
        <span class="editor-err" id="editor-err"></span>
        <button id="btn-reload-spec" title="Reload spec from server">Reset</button>
        <button id="btn-save-spec" title="Write spec JSON back to disk">Save</button>
        <button id="btn-apply-spec" class="active" title="Apply JSON and re-render">Render</button>
      </div>
    </aside>
  </main>
</div>
<div class="drag-badge" id="drag-badge"></div>
<div class="studio-toast" id="studio-toast" role="status" aria-live="polite">
  <span id="toast-msg"></span>
  <input type="text" id="toast-label" placeholder="Label: what passes along it?" aria-label="Arrow label" autocomplete="off" style="display:none">
  <button type="button" id="toast-undo" style="display:none">Undo</button>
</div>
<div class="modal-backdrop" id="new-import-modal" role="dialog" aria-modal="true" aria-label="New from Template or Import Code">
  <div class="modal-dialog">
    <div class="modal-head">
      <div class="modal-tabs" role="tablist">
        <button type="button" id="tab-templates" class="active" role="tab" aria-selected="true">Templates (__TOTAL_TEMPLATES__)</button>
        <button type="button" id="tab-import" role="tab" aria-selected="false">Import Code</button>
      </div>
      <button type="button" id="btn-close-modal" title="Close modal (Esc)">✕</button>
    </div>
    <div class="modal-body">
      <div class="modal-panel active" id="panel-templates" role="tabpanel">
        <div class="tpl-controls">
          <input type="search" id="tpl-search" placeholder="Search __TOTAL_TEMPLATES__ templates by title, slug, or strategy..." autocomplete="off">
          <select id="tpl-strategy" aria-label="Filter by strategy">
            <option value="">All strategies</option>
          </select>
          <span class="meta" id="tpl-meta">__TOTAL_TEMPLATES__ templates</span>
        </div>
        <div class="tpl-grid" id="tpl-grid"></div>
      </div>
      <div class="modal-panel" id="panel-import" role="tabpanel">
        <div class="imp-row">
          <label class="ctrl">Format
            <select id="imp-format">
              __IMPORT_OPTS__
            </select>
          </label>
          <input type="text" id="imp-title" placeholder="Optional diagram title" autocomplete="off">
        </div>
        <textarea id="imp-source" class="imp-source" spellcheck="false" placeholder="Paste the source in any format of the list above..."></textarea>
        <div class="imp-foot">
          <span class="imp-err" id="imp-err"></span>
          <button type="button" id="btn-run-import" class="active">Convert &amp; Preview</button>
        </div>
      </div>
    </div>
  </div>
</div>
<script>
(() => {
  const SVG_NS = 'http://www.w3.org/2000/svg';
  let state = null;
  let specObj = null;
  let zoom = 1.0;
  let viewMode = 'light'; // 'light' | 'dark' | 'split'
  let selectedId = null;
  let syncingScroll = false;
  let presetTimer = null;
  const undoStack = [];
  let redoStack = [];
  let clearedRedo = [];   // what the last pushUndo() cleared, given back when that edit fails
  const MAX_UNDO = 50;

  const $ = id => document.getElementById(id);
  const host = $('svg-host');
  const hostDark = $('svg-host-dark');
  const card = $('canvas-card');
  const cardDark = $('canvas-card-dark');
  const stage = $('stage-wrap');
  const stageDark = $('stage-wrap-dark');
  const stageContainer = $('stage-container');
  const panePrimary = $('pane-primary');
  const selStyle = $('sel-style');
  const selPalette = $('sel-palette');
  const btnLint = $('btn-lint');
  const lintDrawer = $('lint-drawer');
  const presetDrawer = $('preset-drawer');
  const presetSearch = $('preset-search');
  const presetGrid = $('preset-grid');
  const presetMeta = $('preset-meta');
  const btnPresets = $('btn-presets');
  const btnUndo = $('btn-undo');
  const btnRedo = $('btn-redo');
  const figName = $('fig-name');
  const figMeta = $('fig-meta');
  const liveDot = $('live-dot');
  const palStyleEl = $('ve-palette-css');
  const editorPane = $('editor-pane');
  const specEditor = $('spec-editor');
  const editorErr = $('editor-err');
  const editorLoc = $('editor-loc');
  const btnSave = $('btn-save-spec');
  const dragBadge = $('drag-badge');
  const btnAutofix = $('btn-autofix');
  const autofixBadge = $('autofix-badge');
  const btnNewImport = $('btn-new-import');
  const inspector = $('quick-inspector');
  const inspId = $('insp-id');
  const inspKind = $('insp-kind');
  const inspLabel = $('insp-label');
  const inspSub = $('insp-sub');
  const inspW = $('insp-w');
  const inspH = $('insp-h');
  const inspDashed = $('insp-dashed');
  const inspStatus = $('insp-status');
  const inspColors = $('insp-colors');
  const inspFills = $('insp-fills');
  const toastLabel = $('toast-label');
  const toastEl = $('studio-toast');
  const toastMsg = $('toast-msg');
  const toastUndo = $('toast-undo');
  const newImportModal = $('new-import-modal');
  const tabTemplates = $('tab-templates');
  const tabImport = $('tab-import');
  const panelTemplates = $('panel-templates');
  const panelImport = $('panel-import');
  const tplSearch = $('tpl-search');
  const tplStrategy = $('tpl-strategy');
  const tplGrid = $('tpl-grid');
  const tplMeta = $('tpl-meta');
  const impFormat = $('imp-format');
  const impTitle = $('imp-title');
  const impSource = $('imp-source');
  const impErr = $('imp-err');
  const btnRunImport = $('btn-run-import');
  let toastTimer = null;
  let cachedTemplates = null;

  function setStatus(msg, isOk) {
    editorErr.textContent = msg || '';
    editorErr.className = 'editor-err' + (isOk ? ' ok-msg' : '');
  }

  function showToast(msg, canUndo) {
    clearTimeout(toastTimer);
    toastMsg.textContent = msg || '';
    toastLabel.style.display = 'none';
    toastUndo.style.display = (canUndo && undoStack.length > 0) ? 'inline-block' : 'none';
    toastEl.classList.add('show');
    toastTimer = setTimeout(() => {
      toastEl.classList.remove('show');
    }, 4500);
  }

  function isEditableFocused() {
    const el = document.activeElement;
    if (!el) return false;
    const tag = (el.tagName || '').toUpperCase();
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
  }

  function pushUndo() {
    if (!specObj) return;
    undoStack.push(JSON.stringify(specObj, null, 2));
    if (undoStack.length > MAX_UNDO) undoStack.shift();
    clearedRedo = redoStack;
    redoStack = [];
    syncHistory();
  }

  function dropUndo() {
    undoStack.pop();
    redoStack = clearedRedo;
    syncHistory();
  }

  function syncHistory() {
    btnUndo.disabled = undoStack.length === 0;
    btnRedo.disabled = redoStack.length === 0;
  }

  function applyZoom() {
    const tf = `scale(${zoom.toFixed(3)})`;
    card.style.transform = tf;
    cardDark.style.transform = tf;
  }

  function fitZoom() {
    const svg = host.querySelector('svg');
    if (!svg) { zoom = 1; applyZoom(); return; }
    const vb = svg.viewBox && svg.viewBox.baseVal;
    const sw = (vb && vb.width) || svg.clientWidth || 666;
    const sh = (vb && vb.height) || svg.clientHeight || 400;
    const availW = Math.max(180, stage.clientWidth - 72);
    const availH = Math.max(180, stage.clientHeight - 72);
    zoom = Math.min(1.5, Math.max(0.2, Math.min(availW / sw, availH / sh)));
    applyZoom();
  }

  function setViewMode(mode) {
    viewMode = mode;
    for (const m of ['light', 'dark', 'split']) {
      const btn = $(`btn-mode-${m}`);
      if (btn) btn.classList.toggle('active', m === mode);
    }
    if (mode === 'split') {
      document.documentElement.dataset.theme = 'light';
      panePrimary.dataset.theme = 'light';
      stageContainer.classList.add('split');
    } else {
      document.documentElement.dataset.theme = mode;
      panePrimary.dataset.theme = mode;
      stageContainer.classList.remove('split');
    }
    requestAnimationFrame(fitZoom);
  }

  const XLINK_NS = 'http://www.w3.org/1999/xlink';
  const XML_NS = 'http://www.w3.org/XML/1998/namespace';
  const ALLOWED_SVG_TAGS = new Set([
    'svg', 'g', 'defs', 'mask', 'clipPath', 'path', 'rect', 'circle',
    'ellipse', 'line', 'polyline', 'polygon', 'text', 'tspan', 'image',
    'title', 'desc', 'style', 'a', 'linearGradient', 'radialGradient',
    'stop', 'pattern', 'symbol', 'use', 'filter', 'feGaussianBlur',
    'feOffset', 'feMerge', 'feMergeNode', 'feDropShadow', 'marker', 'metadata',
  ]);
  const FORBIDDEN_SVG_ATTRS = new Set([
    'formaction', 'action', 'srcdoc', 'src', 'actuate', 'data',
    'codebase', 'background', 'ping', 'poster', 'dynsrc', 'lowsrc',
  ]);
  const URL_REF_ATTRS = new Set([
    'mask', 'clip-path', 'fill', 'stroke', 'filter',
    'marker', 'marker-start', 'marker-mid', 'marker-end', 'style',
  ]);

  const SAFE_RASTER_DATA_RE = /^data:image\/(png|jpeg|jpg|gif|webp);base64,[a-z0-9+/=\s]+$/i;
  const SAFE_SVG_DATA_RE = /^data:image\/svg\+xml(?:;[a-z0-9_.-]+=[a-z0-9_.-]+)*;base64,([a-z0-9+/=\s]+)$/i;
  const SAFE_LOCAL_FRAG_RE = /^#[A-Za-z0-9_.:-]+$/;

  function decodeCssEscapes(str) {
    return String(str || '').replace(/\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?|\\([^\r\n\f])/g, (_, hex, ch) => {
      if (hex) {
        const cp = parseInt(hex, 16);
        if (!cp || cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff) || cp < 0x20 || cp === 0x7f) return '';
        return String.fromCodePoint(cp);
      }
      if (!ch) return '';
      const code = ch.charCodeAt(0);
      return (code < 0x20 || code === 0x7f) ? '' : ch;
    });
  }

  function sanitizeCssText(css) {
    if (!css) return '';
    let s = String(css).replace(/\/\*[\s\S]*?(?:\*\/|$)/g, '');
    s = decodeCssEscapes(s);
    s = s.replace(/@import\b(?:[^;"']|"[^"]*"|'[^']*')*(?:;|$)/gi, '');
    s = s.replace(/(?:behavior|-moz-binding)\s*:[^;{}]*;?/gi, '');
    s = s.replace(/\bexpression\s*\([^)]*\)/gi, 'none');
    s = s.replace(/\burl\s*\(([^)]*)\)/gi, (full, inner) => {
      let target = String(inner || '').trim();
      if (target.length >= 2 && target[0] === target[target.length - 1] && (target[0] === "'" || target[0] === '"')) {
        target = target.slice(1, -1);
      }
      target = target.replace(/[\u0000-\u001f\u007f]+/g, '').trim();
      return SAFE_LOCAL_FRAG_RE.test(target) ? full : 'none';
    });
    s = s.replace(/<\s*\/?\s*(?:style|script)\b/gi, '');
    return s;
  }

  function isSafeSvgHref(tagName, attrVal, allowSvgData) {
    const tag = String(tagName || '').toLowerCase().replace(/^.*:/, '');
    const cleaned = String(attrVal || '').replace(/[\u0000-\u001f\u007f]+/g, '').trim();
    const low = cleaned.toLowerCase();
    if (!low) return false;
    if (low.startsWith('javascript:') || low.startsWith('vbscript:') || low.startsWith('data:text/html')) {
      return false;
    }
    if (cleaned.startsWith('#')) {
      return !/[\s<>"'\\]/.test(cleaned);
    }
    if (tag === 'a') {
      if (/[\s\\]/.test(cleaned) || cleaned.startsWith('//')) return false;
      if (low.startsWith('https://')) return cleaned.length > 8;
      const prefix = cleaned.split(/[/?#]/, 1)[0];
      return !prefix.includes(':');
    }
    if (tag !== 'image') return false;
    if (SAFE_RASTER_DATA_RE.test(cleaned)) return true;
    if (allowSvgData === false) return false;
    const mSvg = SAFE_SVG_DATA_RE.exec(cleaned);
    if (mSvg) {
      try {
        const decoded = atob(mSvg[1].replace(/\s+/g, ''));
        if (decoded.length > 2 * 1024 * 1024) return false;
        return isCleanEmbeddedSvg(decoded);
      } catch (_) {
        return false;
      }
    }
    return false;
  }

  function isCleanEmbeddedSvg(svgStr) {
    const src = String(svgStr || '').trim();
    if (!src || /<!\s*(?:DOCTYPE|ENTITY)\b|<\?\s*xml-stylesheet\b/i.test(src)) return false;
    const doc = new DOMParser().parseFromString(src, 'image/svg+xml');
    const rootEl = doc.documentElement;
    if (!rootEl || rootEl.namespaceURI !== SVG_NS || rootEl.localName !== 'svg' || doc.querySelector('parsererror')) {
      return false;
    }
    const stack = [rootEl];
    let count = 0;
    while (stack.length) {
      const n = stack.pop();
      count++;
      if (count > 20000) return false;
      if (n.namespaceURI !== SVG_NS || !ALLOWED_SVG_TAGS.has(n.localName)) return false;
      if (n.localName === 'style') {
        if (n.children.length > 0) return false;
        const origCss = n.textContent || '';
        const noComments = origCss.replace(/\/\*[\s\S]*?(?:\*\/|$)/g, '');
        if (sanitizeCssText(origCss) !== decodeCssEscapes(noComments)) return false;
      }
      for (const attr of Array.from(n.attributes)) {
        const rawName = attr.name || '';
        if ((rawName === 'xmlns' && attr.value === SVG_NS) || (rawName === 'xmlns:xlink' && attr.value === XLINK_NS)) {
          continue;
        }
        const ans = attr.namespaceURI || '';
        if (ans && ans !== SVG_NS && ans !== XLINK_NS && ans !== XML_NS) return false;
        const lname = (attr.localName || rawName).toLowerCase();
        if (lname.startsWith('on') || FORBIDDEN_SVG_ATTRS.has(lname)) return false;
        if (lname === 'href' || rawName.toLowerCase() === 'xlink:href' || rawName.toLowerCase().endsWith(':href')) {
          if (!isSafeSvgHref(n.localName, attr.value, false)) return false;
        } else if (URL_REF_ATTRS.has(lname)) {
          const noComments = String(attr.value || '').replace(/\/\*[\s\S]*?(?:\*\/|$)/g, '');
          if (sanitizeCssText(attr.value) !== decodeCssEscapes(noComments)) return false;
        }
      }
      for (const ch of Array.from(n.children)) stack.push(ch);
    }
    return true;
  }

  function sanitizeSvgSubtree(el, allowSvgData) {
    const localTag = el.localName || '';
    if (localTag === 'style') {
      for (const ch of Array.from(el.children)) ch.remove();
      el.textContent = sanitizeCssText(el.textContent || '');
    } else {
      for (const ch of Array.from(el.children)) {
        if (ch.namespaceURI !== SVG_NS || !ALLOWED_SVG_TAGS.has(ch.localName)) {
          ch.remove();
        } else {
          sanitizeSvgSubtree(ch, allowSvgData);
        }
      }
    }
    for (const attr of Array.from(el.attributes)) {
      const rawName = attr.name || '';
      if ((rawName === 'xmlns' && attr.value === SVG_NS) || (rawName === 'xmlns:xlink' && attr.value === XLINK_NS)) {
        continue;
      }
      const ans = attr.namespaceURI || '';
      const lname = (attr.localName || rawName).toLowerCase();
      if (ans && ans !== SVG_NS && ans !== XLINK_NS && ans !== XML_NS) {
        el.removeAttributeNS(attr.namespaceURI, attr.localName);
        continue;
      }
      if (lname.startsWith('on') || FORBIDDEN_SVG_ATTRS.has(lname)) {
        if (attr.namespaceURI) el.removeAttributeNS(attr.namespaceURI, attr.localName);
        else el.removeAttribute(attr.name);
        continue;
      }
      if (lname === 'href' || rawName.toLowerCase() === 'xlink:href' || rawName.toLowerCase().endsWith(':href')) {
        if (!isSafeSvgHref(localTag, attr.value, allowSvgData)) {
          if (attr.namespaceURI) el.removeAttributeNS(attr.namespaceURI, attr.localName);
          else el.removeAttribute(attr.name);
        }
        continue;
      }
      if (lname === 'style') {
        const cleanCss = sanitizeCssText(attr.value);
        if (cleanCss.trim()) el.setAttribute('style', cleanCss);
        else el.removeAttribute('style');
        continue;
      }
      if (URL_REF_ATTRS.has(lname) && attr.value.toLowerCase().includes('url(')) {
        const cleanVal = sanitizeCssText(attr.value);
        if (attr.namespaceURI) el.setAttributeNS(attr.namespaceURI, attr.name, cleanVal);
        else el.setAttribute(attr.name, cleanVal);
      }
    }
  }

  function parseSafeSvg(svgStr, allowSvgData) {
    const src = String(svgStr || '').trim();
    if (!src || /<!\s*(?:DOCTYPE|ENTITY)\b|<\?\s*xml-stylesheet\b/i.test(src)) return null;
    const doc = new DOMParser().parseFromString(src, 'image/svg+xml');
    const rootEl = doc.documentElement;
    if (!rootEl || rootEl.namespaceURI !== SVG_NS || rootEl.localName !== 'svg' || doc.querySelector('parsererror')) {
      return null;
    }
    sanitizeSvgSubtree(rootEl, allowSvgData !== false);
    return document.importNode(rootEl, true);
  }

  function prefixSvgIds(svgEl, prefix) {
    if (!svgEl || !prefix) return svgEl;
    const nodes = [svgEl, ...svgEl.querySelectorAll('*')];
    for (const n of nodes) {
      for (const attr of Array.from(n.attributes)) {
        const name = attr.name;
        const lname = name.toLowerCase();
        const val = attr.value;
        if (!val) continue;
        let nextVal = null;
        if (lname === 'id') {
          nextVal = `${prefix}${val}`;
        } else if ((lname === 'href' || lname === 'xlink:href' || lname.endsWith(':href')) && val.startsWith('#') && val.length > 1) {
          nextVal = `#${prefix}${val.slice(1)}`;
        } else if (URL_REF_ATTRS.has(lname) && val.toLowerCase().includes('url(')) {
          const updated = val.replace(/url\(\s*(["']?)#([^)"'\s]+)\1\s*\)/gi, (_, q, id) => `url(${q}#${prefix}${id}${q})`);
          if (updated !== val) nextVal = updated;
        }
        if (nextVal !== null) {
          if (attr.namespaceURI) n.setAttributeNS(attr.namespaceURI, name, nextVal);
          else n.setAttribute(name, nextVal);
        }
      }
    }
    return svgEl;
  }

  function syncScroll(src, dst) {
    if (syncingScroll || viewMode !== 'split') return;
    syncingScroll = true;
    dst.scrollLeft = src.scrollLeft;
    dst.scrollTop = src.scrollTop;
    requestAnimationFrame(() => { syncingScroll = false; });
  }
  stage.addEventListener('scroll', () => syncScroll(stage, stageDark));
  stageDark.addEventListener('scroll', () => syncScroll(stageDark, stage));

  function findLineForId(text, itemId) {
    const lines = text.split('\n');
    const escaped = itemId.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const rx = new RegExp(`"id"\\s*:\\s*"${escaped}"`);
    for (let i = 0; i < lines.length; i++) {
      if (rx.test(lines[i])) return i + 1;
    }
    return 0;
  }

  function openInspector(itemId, info) {
    if (!itemId || !info) {
      closeInspector(false);
      return;
    }
    inspId.textContent = itemId;
    inspKind.textContent = info.kind || info.t || 'shape';
    inspLabel.value = info.label || '';
    inspSub.value = info.sub || '';
    const canResize = info.resizable !== false && info.movable !== false;
    const canResizeW = typeof info.resizableW === 'boolean' ? info.resizableW : canResize;
    const canResizeH = typeof info.resizableH === 'boolean' ? info.resizableH : canResize;
    inspW.value = Math.round(info.w || 0) || '';
    inspH.value = Math.round(info.h || 0) || '';
    inspW.disabled = !canResizeW;
    inspW.readOnly = !canResizeW;
    inspH.disabled = !canResizeH;
    inspH.readOnly = !canResizeH;
    inspDashed.checked = !!info.dashed;
    inspStatus.textContent = '';
    const curC = String(info.c || '');
    inspColors.querySelectorAll('.swatch').forEach(sw => {
      const sc = sw.getAttribute('data-color') || '';
      const active = (sc === curC)
        || (sc === 'accent' && curC === 'l4')
        || (sc === 'sec' && curC === 'l3');
      sw.classList.toggle('active', active);
    });
    inspFills.querySelectorAll('button').forEach(b => {
      b.classList.toggle('active', !!info.fillStyle && b.getAttribute('data-fill') === info.fillStyle);
    });
    inspector.classList.add('open');
  }

  function closeInspector(clearSel) {
    inspector.classList.remove('open');
    if (clearSel) {
      selectedId = null;
      document.querySelectorAll('.ve-hit').forEach(el => el.classList.remove('selected'));
      document.querySelectorAll('.ve-resize-handle,.ve-connect').forEach(el => el.remove());
    }
  }

  function refreshSelectionOverlays() {
    document.querySelectorAll('.ve-hit').forEach(el => {
      el.classList.toggle('selected', el.getAttribute('data-ve-id') === selectedId);
    });
    for (const h of [host, hostDark]) {
      const svg = h.querySelector('svg');
      const layer = svg && svg.querySelector('g.ve-hit-layer');
      if (svg && layer) renderResizeHandles(layer, svg);
    }
  }

  function jumpToItemInEditor(itemId, info) {
    selectedId = itemId;
    refreshSelectionOverlays();
    openInspector(itemId, info || (state && state.node_map && state.node_map[itemId]));
    if (!editorPane.classList.contains('open')) {
      editorPane.classList.add('open');
      $('btn-editor').classList.add('active');
    }
    if (!specEditor.value && specObj) {
      specEditor.value = JSON.stringify(specObj, null, 2);
    }
    const text = specEditor.value || '';
    let lineNum = findLineForId(text, itemId);
    if (!lineNum && info && info.line > 0) lineNum = info.line;
    if (lineNum > 0) {
      const lines = text.split('\n');
      const idx = Math.min(lineNum - 1, Math.max(0, lines.length - 1));
      let start = 0;
      for (let i = 0; i < idx; i++) start += lines[i].length + 1;
      const end = start + lines[idx].length;
      specEditor.focus();
      specEditor.setSelectionRange(start, end);
      const lineHeight = parseFloat(getComputedStyle(specEditor).lineHeight) || 18;
      specEditor.scrollTop = Math.max(0, idx * lineHeight - specEditor.clientHeight * 0.38);
      editorLoc.textContent = `${itemId} · line ${idx + 1}`;
    } else {
      editorLoc.textContent = `${itemId}`;
    }
  }

  function clampDim(val, minV, maxV) {
    return Math.max(minV, Math.min(maxV, val));
  }

  function renderConnectDots(g, svg) {
    g.querySelectorAll('.ve-connect').forEach(el => el.remove());
    const info = selectedId && state && state.node_map && state.node_map[selectedId];
    if (!info) return;
    const from = selectedId;
    const [x, y, w, h] = [info.svgX, info.svgY, Math.max(info.w, 12), Math.max(info.h, 12)];
    const gap = 14;
    const dots = {right: [x + w + gap, y + h / 2], left: [x - gap, y + h / 2], top: [x + w / 2, y - gap]};
    if (info.t !== 'node') dots.bottom = [x + w / 2, y + h + gap];      // a node has its name there
    for (const [side, [cx, cy]] of Object.entries(dots)) {
      const dot = document.createElementNS(SVG_NS, 'circle');
      for (const [k, v] of Object.entries({class: 've-connect', 'data-side': side, cx, cy, r: 5.5})) dot.setAttribute(k, String(v));
      const tip = document.createElementNS(SVG_NS, 'title');
      tip.textContent = 'Drag onto another shape to connect';
      dot.appendChild(tip);
      dot.addEventListener('pointerdown', ev => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        ev.stopPropagation();
        dot.setPointerCapture(ev.pointerId);
        const line = document.createElementNS(SVG_NS, 'line');
        for (const [k, v] of Object.entries({class: 've-connect-line', x1: cx, y1: cy, x2: cx, y2: cy})) line.setAttribute(k, String(v));
        g.appendChild(line);
        let target = null;
        const aimAt = el => {
          if (target) target.classList.remove('target');
          target = el;
          if (target) target.classList.add('target');
        };
        const onMove = mv => {
          const d = svgPointDelta(svg, ev.clientX, ev.clientY, mv.clientX, mv.clientY);
          line.setAttribute('x2', String(cx + d.dx));
          line.setAttribute('y2', String(cy + d.dy));
          aimAt(document.elementsFromPoint(mv.clientX, mv.clientY).find(el => {
            const to = el.classList && el.classList.contains('ve-hit') && state.node_map[el.getAttribute('data-ve-id')];
            // the shape itself and the zones around it are no targets
            return to && !(to.svgX <= x + w / 2 && x + w / 2 <= to.svgX + to.w && to.svgY <= y + h / 2 && y + h / 2 <= to.svgY + to.h);
          }) || null);
        };
        const finish = up => {
          dot.removeEventListener('pointermove', onMove);
          dot.removeEventListener('pointerup', finish);
          dot.removeEventListener('pointercancel', finish);
          line.remove();
          const to = up.type === 'pointerup' && target && target.getAttribute('data-ve-id');
          aimAt(null);
          if (to) connectShapes(from, to);
        };
        dot.addEventListener('pointermove', onMove);
        dot.addEventListener('pointerup', finish);
        dot.addEventListener('pointercancel', finish);
      });
      g.appendChild(dot);
    }
  }

  function renderResizeHandles(g, svg) {
    renderConnectDots(g, svg);
    g.querySelectorAll('.ve-resize-handle').forEach(el => el.remove());
    if (!selectedId || !state || !state.node_map) return;
    const info = state.node_map[selectedId];
    if (!info || info.movable === false || info.resizable === false) return;
    const canResizeW = typeof info.resizableW === 'boolean' ? info.resizableW : true;
    const canResizeH = typeof info.resizableH === 'boolean' ? info.resizableH : true;
    if (!canResizeW && !canResizeH) return;

    const id = selectedId;
    const rx = typeof info.svgX === 'number' ? info.svgX : info.x;
    const ry = typeof info.svgY === 'number' ? info.svgY : info.y;
    const rw = Math.max(info.w || 40, 12);
    const rh = Math.max(info.h || 28, 12);
    const hs = 9;
    const corners = [
      {key: 'nw', cx: rx, cy: ry},
      {key: 'ne', cx: rx + rw, cy: ry},
      {key: 'sw', cx: rx, cy: ry + rh},
      {key: 'se', cx: rx + rw, cy: ry + rh},
    ];

    for (const c of corners) {
      const hRect = document.createElementNS(SVG_NS, 'rect');
      hRect.setAttribute('class', 've-resize-handle');
      hRect.setAttribute('data-handle', c.key);
      hRect.setAttribute('data-ve-id', id);
      hRect.setAttribute('x', String(c.cx - hs / 2));
      hRect.setAttribute('y', String(c.cy - hs / 2));
      hRect.setAttribute('width', String(hs));
      hRect.setAttribute('height', String(hs));
      hRect.setAttribute('rx', '2');

      hRect.addEventListener('pointerdown', ev => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        ev.stopPropagation();
        hRect.setPointerCapture(ev.pointerId);
        const startX = ev.clientX;
        const startY = ev.clientY;
        const MIN_W = 40;
        const MIN_H = 28;
        const MAX_DIM = 2400;
        let resizing = false;
        let ghost = null;
        let lastDx = 0;
        let lastDy = 0;
        let lastW = Math.round(rw);
        let lastH = Math.round(rh);

        const onMove = mv => {
          const dist = Math.hypot(mv.clientX - startX, mv.clientY - startY);
          if (!resizing && dist < 3) return;
          resizing = true;
          const d = svgPointDelta(svg, startX, startY, mv.clientX, mv.clientY);
          const snap = mv.shiftKey ? 8 : 1;
          let nextW = rw;
          let nextH = rh;
          let dx = 0;
          let dy = 0;
          if (canResizeW) {
            if (c.key.includes('e')) {
              nextW = clampDim(Math.round((rw + d.dx) / snap) * snap, MIN_W, MAX_DIM);
            } else if (c.key.includes('w')) {
              nextW = clampDim(Math.round((rw - d.dx) / snap) * snap, MIN_W, MAX_DIM);
              dx = Math.round(rw - nextW);
            }
          }
          if (canResizeH) {
            if (c.key.includes('s')) {
              nextH = clampDim(Math.round((rh + d.dy) / snap) * snap, MIN_H, MAX_DIM);
            } else if (c.key.includes('n')) {
              nextH = clampDim(Math.round((rh - d.dy) / snap) * snap, MIN_H, MAX_DIM);
              dy = Math.round(rh - nextH);
            }
          }
          lastDx = dx;
          lastDy = dy;
          lastW = Math.round(nextW);
          lastH = Math.round(nextH);

          if (!ghost) {
            ghost = document.createElementNS(SVG_NS, 'rect');
            ghost.setAttribute('class', 've-drag-ghost ve-resize-ghost');
            ghost.setAttribute('rx', '5');
            g.appendChild(ghost);
          }
          ghost.setAttribute('x', String(rx + lastDx));
          ghost.setAttribute('y', String(ry + lastDy));
          ghost.setAttribute('width', String(lastW));
          ghost.setAttribute('height', String(lastH));

          const gridTxt = mv.shiftKey ? ' [8px]' : '';
          dragBadge.textContent = `${id} · ${lastW}×${lastH}${gridTxt}`;
          dragBadge.style.left = `${mv.clientX + 14}px`;
          dragBadge.style.top = `${mv.clientY + 14}px`;
          dragBadge.classList.add('show');
        };

        const cleanup = () => {
          hRect.removeEventListener('pointermove', onMove);
          hRect.removeEventListener('pointerup', onUp);
          hRect.removeEventListener('pointercancel', onCancel);
          if (ghost) ghost.remove();
          dragBadge.classList.remove('show');
        };

        const onCancel = () => cleanup();

        const onUp = async () => {
          cleanup();
          if (!resizing || (Math.abs(lastW - rw) < 1 && Math.abs(lastH - rh) < 1)) return;
          await postMove(id, lastDx, lastDy, canResizeW ? lastW : undefined, canResizeH ? lastH : undefined);
        };

        hRect.addEventListener('pointermove', onMove);
        hRect.addEventListener('pointerup', onUp);
        hRect.addEventListener('pointercancel', onCancel);
      });

      g.appendChild(hRect);
    }
  }

  function svgPointDelta(svg, startClientX, startClientY, curClientX, curClientY) {
    const ctm = svg.getScreenCTM && svg.getScreenCTM();
    if (ctm && ctm.a) {
      return {
        dx: (curClientX - startClientX) / ctm.a,
        dy: (curClientY - startClientY) / ctm.d,
      };
    }
    const rect = svg.getBoundingClientRect();
    const vb = svg.viewBox && svg.viewBox.baseVal;
    const sx = (vb && vb.width && rect.width) ? (vb.width / rect.width) : 1;
    const sy = (vb && vb.height && rect.height) ? (vb.height / rect.height) : 1;
    return {
      dx: (curClientX - startClientX) * sx,
      dy: (curClientY - startClientY) * sy,
    };
  }

  function attachHitLayer(container) {
    const svg = container.querySelector('svg');
    if (!svg || svg.hasAttribute('data-placeholder')) return;
    const nodeMap = (state && state.node_map) || {};
    const entries = Object.entries(nodeMap);
    if (!entries.length) return;

    const oldLayer = svg.querySelector('g.ve-hit-layer');
    if (oldLayer) oldLayer.remove();

    const g = document.createElementNS(SVG_NS, 'g');
    g.setAttribute('class', 've-hit-layer');

    // Render larger containers first so smaller nodes inside frames receive clicks on top
    entries.sort((a, b) => ((b[1].w * b[1].h) - (a[1].w * a[1].h)));

    for (const [id, info] of entries) {
      const r = document.createElementNS(SVG_NS, 'rect');
      const rx = typeof info.svgX === 'number' ? info.svgX : info.x;
      const ry = typeof info.svgY === 'number' ? info.svgY : info.y;
      r.setAttribute('class', 've-hit' + (selectedId === id ? ' selected' : ''));
      r.setAttribute('data-ve-id', id);
      r.setAttribute('data-movable', info.movable ? '1' : '0');
      r.setAttribute('x', String(rx));
      r.setAttribute('y', String(ry));
      r.setAttribute('width', String(Math.max(info.w, 12)));
      r.setAttribute('height', String(Math.max(info.h, 12)));
      r.setAttribute('rx', '4');

      const t = document.createElementNS(SVG_NS, 'title');
      const lineTxt = info.line ? ` · line ${info.line}` : '';
      const actTxt = info.movable ? 'click to jump, drag to move' : 'click to jump';
      t.textContent = `${id} (${info.kind})${lineTxt} — ${actTxt}`;
      r.appendChild(t);

      r.addEventListener('pointerdown', ev => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        ev.stopPropagation();
        r.setPointerCapture(ev.pointerId);
        const startX = ev.clientX;
        const startY = ev.clientY;
        const movable = info.movable !== false;
        let dragging = false;
        let ghost = null;
        let lastDx = 0;
        let lastDy = 0;

        const onMove = mv => {
          const screenDist = Math.hypot(mv.clientX - startX, mv.clientY - startY);
          if (!movable || (!dragging && screenDist < 4)) return;
          dragging = true;
          const d = svgPointDelta(svg, startX, startY, mv.clientX, mv.clientY);
          const snap = mv.shiftKey ? 8 : 1;
          lastDx = Math.round(d.dx / snap) * snap;
          lastDy = Math.round(d.dy / snap) * snap;

          if (!ghost) {
            ghost = document.createElementNS(SVG_NS, 'rect');
            ghost.setAttribute('class', 've-drag-ghost');
            ghost.setAttribute('width', String(Math.max(info.w, 12)));
            ghost.setAttribute('height', String(Math.max(info.h, 12)));
            ghost.setAttribute('rx', '5');
            g.appendChild(ghost);
          }
          ghost.setAttribute('x', String(rx + lastDx));
          ghost.setAttribute('y', String(ry + lastDy));

          const sx = lastDx >= 0 ? `+${lastDx}` : `${lastDx}`;
          const sy = lastDy >= 0 ? `+${lastDy}` : `${lastDy}`;
          dragBadge.textContent = `${id} · Δx ${sx}, Δy ${sy}`;
          dragBadge.style.left = `${mv.clientX + 14}px`;
          dragBadge.style.top = `${mv.clientY + 14}px`;
          dragBadge.classList.add('show');
        };

        const cleanup = () => {
          r.removeEventListener('pointermove', onMove);
          r.removeEventListener('pointerup', onUp);
          r.removeEventListener('pointercancel', onCancel);
          if (ghost) ghost.remove();
          dragBadge.classList.remove('show');
        };

        const onCancel = () => cleanup();

        const onUp = async up => {
          cleanup();
          const screenDist = Math.hypot(up.clientX - startX, up.clientY - startY);
          if (!dragging || screenDist < 4 || (lastDx === 0 && lastDy === 0)) {
            jumpToItemInEditor(id, info);
            return;
          }
          await postMove(id, lastDx, lastDy);
        };

        r.addEventListener('pointermove', onMove);
        r.addEventListener('pointerup', onUp);
        r.addEventListener('pointercancel', onCancel);
      });

      g.appendChild(r);
    }
    renderResizeHandles(g, svg);
    svg.appendChild(g);
  }

  function renderState(s) {
    state = s;
    figName.textContent = s.name || 'figure';
    selStyle.value = s.style || 'sketch';
    if ([...selPalette.options].some(o => o.value === s.palette)) {
      selPalette.value = s.palette;
    }
    palStyleEl.textContent = s.paletteCss || '';

    host.replaceChildren();
    hostDark.replaceChildren();
    const safeSvg = parseSafeSvg(s.svg || '');
    if (safeSvg) {
      const darkSvg = prefixSvgIds(safeSvg.cloneNode(true), 'dk-');
      host.appendChild(safeSvg);
      hostDark.appendChild(darkSvg);
    }
    for (const h of [host, hostDark]) {
      const svg = h.querySelector('svg');
      if (svg && s.width) {
        svg.style.width = `${Math.round(s.width)}px`;
        svg.style.height = 'auto';
      }
      attachHitLayer(h);
    }

    if (btnSave) {
      btnSave.disabled = !s.canSave;
      btnSave.title = s.canSave ? 'Write spec JSON back to disk' : 'Save unavailable for imported or in-memory specs';
    }

    const errs = s.errors || [];
    const warns = s.warnings || [];
    liveDot.className = 'dot' + (s.ok ? '' : ' err');
    if (errs.length) {
      btnLint.className = 'pill err';
      btnLint.textContent = `✗ ${errs.length} error${errs.length > 1 ? 's' : ''}` + (warns.length ? ` · ${warns.length} warn` : '');
    } else if (warns.length) {
      btnLint.className = 'pill warn';
      btnLint.textContent = `• ${warns.length} warning${warns.length > 1 ? 's' : ''}`;
    } else {
      btnLint.className = 'pill ok';
      btnLint.textContent = '✓ OK';
    }
    if (btnAutofix && autofixBadge) {
      const wCnt = warns.length;
      autofixBadge.textContent = String(wCnt);
      autofixBadge.style.display = wCnt > 0 ? 'inline-flex' : 'none';
      btnAutofix.classList.toggle('has-warns', wCnt > 0);
    }
    if (selectedId && s.node_map && s.node_map[selectedId]) {
      if (inspector.classList.contains('open')) {
        openInspector(selectedId, s.node_map[selectedId]);
      }
    } else if (selectedId && (!s.node_map || !s.node_map[selectedId])) {
      closeInspector(true);
    }
    const dim = s.width ? `${Math.round(s.width)}×${Math.round(s.height)}` : '';
    const txt = s.smallestText ? ` · min ${s.smallestText}px` : '';
    figMeta.textContent = `v${s.version} ${dim}${txt}`;

    lintDrawer.innerHTML = '';
    if (!errs.length && !warns.length) {
      lintDrawer.innerHTML = '<div class="lint-item">✓ No lint errors or warnings.</div>';
    } else {
      for (const e of errs) {
        const div = document.createElement('div');
        div.className = 'lint-item err';
        div.textContent = '✗ ' + e;
        lintDrawer.appendChild(div);
      }
      for (const w of warns) {
        const div = document.createElement('div');
        div.className = 'lint-item warn';
        div.textContent = '• ' + w;
        lintDrawer.appendChild(div);
      }
    }
  }

  async function fetchState() {
    const r = await fetch('/api/state');
    if (r.ok) renderState(await r.json());
  }

  async function fetchSpec() {
    const r = await fetch('/api/spec');
    if (r.ok) {
      specObj = await r.json();
      specEditor.value = JSON.stringify(specObj, null, 2);
      setStatus('');
    }
  }

  async function postRender(body) {
    setStatus('');
    const r = await fetch('/api/render', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
    });
    const data = await r.json();
    if (!r.ok) {
      setStatus((data.errors || ['Render failed']).join('; '), false);
      return false;
    }
    renderState(data);
    return true;
  }

  async function postMove(itemId, dx, dy, newW, newH) {
    pushUndo();
    setStatus('');
    const reqBody = {id: itemId, dx, dy};
    if (typeof newW === 'number' && Number.isFinite(newW)) reqBody.w = newW;
    if (typeof newH === 'number' && Number.isFinite(newH)) reqBody.h = newH;
    const r = await fetch('/api/move', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(reqBody),
    });
    const data = await r.json();
    if (!r.ok) {
      dropUndo();
      setStatus((data.errors || ['Move failed']).join('; '), false);
      return;
    }
    if (data.spec) specObj = data.spec;
    if (data.specText) specEditor.value = data.specText;
    selectedId = itemId;
    renderState(data);
    const info = (data.node_map && data.node_map[itemId]) || {};
    editorLoc.textContent = `${itemId}` + (info.line ? ` · line ${info.line}` : '');
    if (inspector.classList.contains('open')) openInspector(itemId, info);
  }

  let updateInFlight = false;
  let applyPointerPending = false;

  async function postUpdateItem(itemId, patch) {
    if (!itemId || !patch || !Object.keys(patch).length || updateInFlight) return false;
    updateInFlight = true;
    const btnInspApply = $('insp-apply');
    if (btnInspApply) btnInspApply.disabled = true;
    const didPushUndo = !!specObj;
    if (didPushUndo) pushUndo();
    setStatus('');
    inspStatus.textContent = 'Updating...';
    try {
      const r = await fetch('/api/update_item', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id: itemId, patch}),
      });
      const data = await r.json();
      if (!r.ok) {
        if (didPushUndo) dropUndo();
        const errMsg = (data.errors || ['Update failed']).join('; ');
        inspStatus.textContent = errMsg;
        setStatus(errMsg, false);
        return false;
      }
      if (data.spec) specObj = data.spec;
      if (data.specText) specEditor.value = data.specText;
      selectedId = itemId;
      renderState(data);
      const info = (data.node_map && data.node_map[itemId]) || {};
      openInspector(itemId, info);
      inspStatus.textContent = '✓ Saved';
      setStatus(`✓ Updated ${itemId}`, true);
      return true;
    } finally {
      updateInFlight = false;
      if (btnInspApply) btnInspApply.disabled = false;
    }
  }

  function applyInspectorForm() {
    if (!selectedId || !state || !state.node_map) return;
    const info = state.node_map[selectedId];
    if (!info) return;
    const patch = {
      label: inspLabel.value,
      sub: inspSub.value,
      dashed: !!inspDashed.checked,
    };
    const origW = Math.round(info.w || 0);
    const origH = Math.round(info.h || 0);
    if (!inspW.disabled && inspW.value !== '') {
      const wVal = Number(inspW.value);
      if (Number.isFinite(wVal) && wVal > 0 && wVal !== origW) patch.w = wVal;
    }
    if (!inspH.disabled && inspH.value !== '') {
      const hVal = Number(inspH.value);
      if (Number.isFinite(hVal) && hVal > 0 && hVal !== origH) patch.h = hVal;
    }
    postUpdateItem(selectedId, patch);
  }

  async function runAutofix(aggressive) {
    if (!specObj) await fetchSpec();
    pushUndo();
    btnAutofix.disabled = true;
    setStatus('');
    try {
      const r = await fetch('/api/autofix', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({aggressive: !!aggressive}),
      });
      const data = await r.json();
      if (!r.ok) {
        dropUndo();
        const msg = (data.errors || ['Auto-fix failed']).join('; ');
        setStatus(msg, false);
        showToast(`✗ ${msg}`, false);
        return;
      }
      if (!data.changed) {
        dropUndo();
        const rem = (data.warningsAfter || []).length;
        showToast(`• Auto-Fix: no changes needed (${rem} warning${rem === 1 ? '' : 's'})`, false);
        return;
      }
      if (data.spec) specObj = data.spec;
      if (data.specText) specEditor.value = data.specText;
      if (data.state) renderState(data.state);
      const nAct = (data.actions || []).length;
      const wb = (data.warningsBefore || []).length;
      const wa = (data.warningsAfter || []).length;
      setStatus(`✓ Auto-Fix applied ${nAct} fix${nAct === 1 ? '' : 'es'}`, true);
      showToast(`✓ Applied ${nAct} fix${nAct === 1 ? '' : 'es'} (${wb} → ${wa} warnings)`, true);
    } finally {
      btnAutofix.disabled = false;
    }
  }

  function switchModalTab(tab) {
    const isTpl = tab === 'templates';
    tabTemplates.classList.toggle('active', isTpl);
    tabTemplates.setAttribute('aria-selected', isTpl ? 'true' : 'false');
    tabImport.classList.toggle('active', !isTpl);
    tabImport.setAttribute('aria-selected', !isTpl ? 'true' : 'false');
    panelTemplates.classList.toggle('active', isTpl);
    panelImport.classList.toggle('active', !isTpl);
    if (isTpl) {
      setTimeout(() => tplSearch.focus(), 20);
    } else {
      setTimeout(() => impSource.focus(), 20);
    }
  }

  function renderTemplatesGrid() {
    const all = cachedTemplates || [];
    const q = (tplSearch.value || '').trim().toLowerCase();
    const strat = tplStrategy.value || '';
    const filtered = all.filter(t => {
      if (strat && t.strategy !== strat) return false;
      if (!q) return true;
      const hay = `${t.slug} ${t.title} ${t.strategy} ${t.description || ''}`.toLowerCase();
      return hay.includes(q);
    });
    tplMeta.textContent = `${filtered.length} of ${all.length} templates`;
    tplGrid.replaceChildren();
    for (const t of filtered) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'tpl-card';
      btn.setAttribute('data-tpl-slug', t.slug);

      const top = document.createElement('span');
      top.className = 'tpl-top';
      const titleEl = document.createElement('span');
      titleEl.className = 'tpl-title';
      titleEl.textContent = t.title;
      const stratEl = document.createElement('span');
      stratEl.className = 'tpl-strat';
      stratEl.textContent = t.strategy;
      top.appendChild(titleEl);
      top.appendChild(stratEl);

      const slugEl = document.createElement('span');
      slugEl.className = 'tpl-slug';
      slugEl.textContent = `${t.slug} · ${t.elementCount} el${t.elementCount === 1 ? '' : 's'}`;

      const descEl = document.createElement('span');
      descEl.className = 'tpl-desc';
      descEl.textContent = t.description || '';

      btn.appendChild(top);
      btn.appendChild(slugEl);
      if (t.description) btn.appendChild(descEl);
      btn.addEventListener('click', () => loadTemplateIntoCanvas(t.slug));
      tplGrid.appendChild(btn);
    }
  }

  async function loadTemplatesList() {
    if (!cachedTemplates) {
      const r = await fetch('/api/templates');
      if (!r.ok) return;
      const data = await r.json();
      cachedTemplates = data.templates || [];
      tabTemplates.textContent = `Templates (${cachedTemplates.length})`;
      tplSearch.placeholder = `Search ${cachedTemplates.length} templates by title, slug, or strategy...`;
      const strats = Array.from(new Set(cachedTemplates.map(t => t.strategy))).sort();
      tplStrategy.replaceChildren();
      const optAll = document.createElement('option');
      optAll.value = '';
      optAll.textContent = 'All strategies';
      tplStrategy.appendChild(optAll);
      for (const s of strats) {
        const opt = document.createElement('option');
        opt.value = s;
        opt.textContent = s;
        tplStrategy.appendChild(opt);
      }
    }
    renderTemplatesGrid();
  }

  async function loadTemplateIntoCanvas(slug) {
    if (!specObj) await fetchSpec();
    const prevObj = specObj ? JSON.parse(JSON.stringify(specObj)) : null;
    const prevText = specEditor.value;
    const didPushUndo = !!specObj;
    if (didPushUndo) pushUndo();
    const r = await fetch(`/api/templates?name=${encodeURIComponent(slug)}&standalone=1`);
    const data = await r.json();
    if (!r.ok || !data.spec) {
      if (didPushUndo) dropUndo();
      setStatus((data.errors || ['Failed to load template']).join('; '), false);
      return;
    }
    specObj = data.spec;
    specEditor.value = data.specText || JSON.stringify(data.spec, null, 2);
    closeInspector(true);
    const ok = await postRender({spec: data.spec, specText: specEditor.value});
    if (ok) {
      closeNewImportModal();
      requestAnimationFrame(fitZoom);
      setStatus(`✓ Loaded template ${slug}`, true);
      showToast(`✓ Loaded template "${data.title || slug}"`, true);
    } else {
      specObj = prevObj;
      specEditor.value = prevText;
      if (didPushUndo) dropUndo();
    }
  }

  async function runCodeImport() {
    const src = impSource.value || '';
    if (!src.trim()) {
      impErr.textContent = 'Paste the source to convert first.';
      return;
    }
    if (!specObj) await fetchSpec();
    pushUndo();
    impErr.textContent = '';
    btnRunImport.disabled = true;
    try {
      const body = {format: impFormat.value || 'auto', source: src};
      if (impTitle.value.trim()) body.title = impTitle.value.trim();
      const r = await fetch('/api/import', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body),
      });
      const data = await r.json();
      if (!r.ok) {
        dropUndo();
        impErr.textContent = (data.errors || ['Import failed']).join('; ');
        return;
      }
      if (data.spec) specObj = data.spec;
      if (data.specText) specEditor.value = data.specText;
      closeInspector(true);
      if (data.state) renderState(data.state);
      closeNewImportModal();
      requestAnimationFrame(fitZoom);
      setStatus(`✓ Imported ${data.detectedFormat}`, true);
      showToast(`✓ Imported ${data.detectedFormat} diagram`, true);
    } finally {
      btnRunImport.disabled = false;
    }
  }

  function openNewImportModal(initialTab) {
    impErr.textContent = '';
    newImportModal.classList.add('open');
    btnNewImport.classList.add('active');
    switchModalTab(initialTab || 'templates');
    loadTemplatesList();
  }

  function closeNewImportModal() {
    newImportModal.classList.remove('open');
    btnNewImport.classList.remove('active');
  }

  async function postSave() {
    let payload = {};
    if (editorPane.classList.contains('open') && specEditor.value.trim()) {
      try {
        const parsed = JSON.parse(specEditor.value);
        specObj = parsed;
        payload = {spec: parsed};
      } catch (err) {
        setStatus('Invalid JSON: ' + err.message, false);
        return;
      }
    }
    const r = await fetch('/api/save', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const data = await r.json();
    if (!r.ok) {
      setStatus((data.errors || ['Save failed']).join('; '), false);
      return;
    }
    if (data.state) {
      renderState(data.state);
    }
    setStatus(`✓ Saved ${data.file}`, true);
  }

  async function loadPresets(q) {
    const r = await fetch(`/api/presets?q=${encodeURIComponent(q || '')}&limit=48`);
    if (!r.ok) return;
    const data = await r.json();
    presetMeta.textContent = q
      ? `${data.count} match${data.count === 1 ? '' : 'es'} of ${data.totalPresets} presets`
      : `${data.totalPresets} presets · ${data.totalAliases} aliases`;
    presetGrid.innerHTML = '';
    for (const p of (data.presets || [])) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'preset-card';
      const tag = p.kind ? `${p.shape}:${p.kind}` : p.shape;
      const aliasTxt = (p.aliases && p.aliases.length) ? `aliases: ${p.aliases.join(', ')}` : '';
      btn.innerHTML = `<span class="p-top"><span class="p-name"></span><span class="p-shape"></span></span><span class="p-sub"></span><span class="p-aliases"></span>`;
      btn.querySelector('.p-name').textContent = p.name;
      btn.querySelector('.p-shape').textContent = tag;
      btn.querySelector('.p-sub').textContent = `${p.label.replace(/\n/g, ' ')} · ${p.category}`;
      btn.querySelector('.p-aliases').textContent = aliasTxt;
      btn.addEventListener('click', () => insertPreset(p));
      presetGrid.appendChild(btn);
    }
  }

  function nextUniqueId(baseId) {
    const used = new Set();
    const walk = arr => {
      for (const e of (arr || [])) {
        if (e && typeof e === 'object') {
          if (e.id) used.add(String(e.id));
          if (e.t === 'group' && Array.isArray(e.elements)) walk(e.elements);
        }
      }
    };
    walk(specObj && specObj.elements);
    if (!used.has(baseId)) return baseId;
    let n = 2;
    while (used.has(`${baseId}_${n}`)) n++;
    return `${baseId}_${n}`;
  }

  async function insertPreset(p) {
    if (!specObj) await fetchSpec();
    const prevObj = specObj ? JSON.parse(JSON.stringify(specObj)) : null;
    const prevText = specEditor.value;
    if (!specObj || typeof specObj !== 'object') specObj = {elements: []};
    if (!Array.isArray(specObj.elements)) specObj.elements = [];
    const didPushUndo = !!specObj;
    if (didPushUndo) pushUndo();

    const uid = nextUniqueId(p.name);
    const elem = Object.assign({}, p.snippet, {id: uid});
    const layoutMode = String(
      typeof specObj.layout === 'string'
        ? specObj.layout
        : (specObj.layout && typeof specObj.layout === 'object' ? (specObj.layout.mode || 'dag-lr') : '')
    ).trim().toLowerCase();
    const isDag = layoutMode === 'dag-lr' || layoutMode === 'dag-tb' || layoutMode === 'dag-auto';
    if (!isDag) {
      const nodes = Object.values((state && state.node_map) || {});
      let nx = 40;
      let ny = 40;
      if (nodes.length) {
        const maxRight = Math.max(...nodes.map(n => (n.x || 0) + (n.w || 0)));
        const avgY = nodes.reduce((acc, n) => acc + (n.y || 0), 0) / nodes.length;
        nx = Math.round(maxRight + 72);
        ny = Math.round(avgY);
      }
      elem.x = nx;
      elem.y = ny;
    }

    specObj.elements.push(elem);
    specEditor.value = JSON.stringify(specObj, null, 2);
    const ok = await postRender({spec: specObj});
    if (ok) {
      setStatus(`✓ Inserted ${p.name} as "${uid}"`, true);
      if (editorPane.classList.contains('open')) {
        jumpToItemInEditor(uid, state && state.node_map && state.node_map[uid]);
      }
    } else {
      specObj = prevObj;
      specEditor.value = prevText;
      if (didPushUndo) dropUndo();
    }
  }

  async function stepHistory(from, to, done) {
    if (!from.length) return;
    const text = from.pop();
    if (specObj) to.push(JSON.stringify(specObj, null, 2));
    syncHistory();
    specObj = JSON.parse(text);
    specEditor.value = text;
    if (await postRender({spec: specObj})) setStatus(done, true);
  }
  const undoLast = () => stepHistory(undoStack, redoStack, '✓ Undone');
  const redoLast = () => stepHistory(redoStack, undoStack, '✓ Redone');

  // Style and palette picked in the toolbar become part of the spec, so Save, Undo and .json keep them
  async function pickForSpec(key, value) {
    if (!specObj) await fetchSpec();
    pushUndo();
    const before = specObj;
    specObj = {[key]: value, ...before, [key]: value};
    if (!value) delete specObj[key];
    specEditor.value = JSON.stringify(specObj, null, 2);
    if (!await postRender({spec: specObj, [key]: value})) {
      specObj = before;
      specEditor.value = JSON.stringify(before, null, 2);
      dropUndo();
    }
  }

  async function connectShapes(from, to) {
    pushUndo();
    setStatus('');
    const r = await fetch('/api/connect', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({from, to}),
    });
    const data = await r.json();
    if (!r.ok) {
      dropUndo();
      showToast('✗ ' + (data.errors || ['Could not connect']).join('; '), false);
      return;
    }
    specObj = data.spec;
    specEditor.value = data.specText;
    renderState(data);
    showToast(`✓ ${from} → ${to}`, true);
    clearTimeout(toastTimer);               // stays until the label is given or refused
    toastLabel.value = '';
    toastLabel.dataset.arrow = data.connected;
    toastLabel.style.display = 'inline-block';
    toastLabel.focus();
  }

  async function labelArrow() {
    const text = toastLabel.value.trim();
    toastEl.classList.remove('show');
    if (!text) return;
    pushUndo();
    const r = await fetch('/api/update_item', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id: toastLabel.dataset.arrow, patch: {text}}),
    });
    const data = await r.json();
    if (!r.ok) {
      dropUndo();
      showToast('✗ ' + (data.errors || ['Could not set the label']).join('; '), false);
      return;
    }
    specObj = data.spec;
    specEditor.value = data.specText;
    renderState(data);
  }

  function togglePresets(forceOpen) {
    const open = typeof forceOpen === 'boolean' ? forceOpen : !presetDrawer.classList.contains('open');
    presetDrawer.classList.toggle('open', open);
    btnPresets.classList.toggle('active', open);
    if (open) {
      loadPresets(presetSearch.value);
      setTimeout(() => presetSearch.focus(), 20);
    }
  }

  function downloadFile(filename, content, mime) {
    const blob = new Blob([content], {type: mime});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  }

  $('btn-mode-light').addEventListener('click', () => setViewMode('light'));
  $('btn-mode-dark').addEventListener('click', () => setViewMode('dark'));
  $('btn-mode-split').addEventListener('click', () => setViewMode('split'));
  selStyle.addEventListener('change', () => pickForSpec('style', selStyle.value));
  selPalette.addEventListener('change', () => pickForSpec('palette', selPalette.value));
  btnLint.addEventListener('click', () => lintDrawer.classList.toggle('open'));
  btnAutofix.addEventListener('click', ev => runAutofix(ev.shiftKey));
  btnNewImport.addEventListener('click', () => openNewImportModal('templates'));
  $('btn-close-modal').addEventListener('click', closeNewImportModal);
  newImportModal.addEventListener('click', ev => {
    if (ev.target === newImportModal) closeNewImportModal();
  });
  tabTemplates.addEventListener('click', () => switchModalTab('templates'));
  tabImport.addEventListener('click', () => switchModalTab('import'));
  tplSearch.addEventListener('input', renderTemplatesGrid);
  tplStrategy.addEventListener('change', renderTemplatesGrid);
  btnRunImport.addEventListener('click', runCodeImport);
  toastUndo.addEventListener('click', () => {
    toastEl.classList.remove('show');
    undoLast();
  });
  $('insp-close').addEventListener('click', () => closeInspector(true));
  const btnInspApplyEl = $('insp-apply');
  btnInspApplyEl.addEventListener('pointerdown', () => {
    applyPointerPending = true;
    setTimeout(() => { applyPointerPending = false; }, 400);
  });
  btnInspApplyEl.addEventListener('click', () => {
    applyPointerPending = false;
    applyInspectorForm();
  });
  inspDashed.addEventListener('change', () => {
    if (selectedId && !applyPointerPending && !updateInFlight) {
      postUpdateItem(selectedId, {dashed: !!inspDashed.checked});
    }
  });
  for (const [dimKey, dimInp] of [['w', inspW], ['h', inspH]]) {
    dimInp.addEventListener('change', () => {
      if (!selectedId || dimInp.disabled || applyPointerPending || updateInFlight) return;
      if (document.activeElement === btnInspApplyEl) return;
      const info = state && state.node_map && state.node_map[selectedId];
      const v = Number(dimInp.value);
      const origDim = info ? Math.round((dimKey === 'w' ? info.w : info.h) || 0) : null;
      if (Number.isFinite(v) && v > 0 && (origDim === null || v !== origDim)) {
        const p = {};
        p[dimKey] = v;
        postUpdateItem(selectedId, p);
      }
    });
  }
  inspColors.querySelectorAll('.swatch').forEach(sw => {
    sw.addEventListener('click', () => {
      if (!selectedId) return;
      const col = sw.getAttribute('data-color') || '';
      postUpdateItem(selectedId, {c: col});
    });
  });
  for (const inp of [inspLabel, inspSub, inspW, inspH]) {
    inp.addEventListener('keydown', ev => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        applyInspectorForm();
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        closeInspector(true);
      }
    });
  }
  for (const stWrap of [stage, stageDark]) {
    stWrap.addEventListener('pointerdown', ev => {
      if (ev.target === stWrap || ev.target.classList.contains('canvas-card')) {
        closeInspector(true);
      }
    });
  }
  btnPresets.addEventListener('click', () => togglePresets());
  $('btn-close-presets').addEventListener('click', () => togglePresets(false));
  presetSearch.addEventListener('input', () => {
    clearTimeout(presetTimer);
    presetTimer = setTimeout(() => loadPresets(presetSearch.value), 80);
  });
  btnUndo.addEventListener('click', undoLast);
  btnRedo.addEventListener('click', redoLast);
  toastLabel.addEventListener('keydown', ev => {
    if (ev.key === 'Enter') labelArrow();
    else if (ev.key === 'Escape') toastEl.classList.remove('show');
  });
  inspFills.querySelectorAll('button').forEach(b => {
    b.addEventListener('click', () => {
      if (selectedId) postUpdateItem(selectedId, {fillStyle: b.getAttribute('data-fill') || null});
    });
  });
  $('btn-zin').addEventListener('click', () => { zoom = Math.min(3.0, zoom * 1.15); applyZoom(); });
  $('btn-zout').addEventListener('click', () => { zoom = Math.max(0.2, zoom / 1.15); applyZoom(); });
  $('btn-zfit').addEventListener('click', fitZoom);
  $('btn-editor').addEventListener('click', () => {
    editorPane.classList.toggle('open');
    $('btn-editor').classList.toggle('active', editorPane.classList.contains('open'));
    if (editorPane.classList.contains('open')) fetchSpec();
  });
  $('btn-reload-spec').addEventListener('click', fetchSpec);
  btnSave.addEventListener('click', postSave);
  $('btn-apply-spec').addEventListener('click', async () => {
    try {
      const parsed = JSON.parse(specEditor.value);
      const prevObj = specObj ? JSON.parse(JSON.stringify(specObj)) : null;
      const prevText = prevObj ? JSON.stringify(prevObj, null, 2) : specEditor.value;
      const didPushUndo = !!specObj;
      if (didPushUndo) pushUndo();
      specObj = parsed;
      const ok = await postRender({spec: parsed, specText: specEditor.value});
      if (!ok) {
        specObj = prevObj;
        specEditor.value = prevText;
        if (didPushUndo) dropUndo();
      }
    } catch (err) {
      setStatus('Invalid JSON: ' + err.message, false);
    }
  });
  specEditor.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      $('btn-apply-spec').click();
    }
  });
  document.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      togglePresets();
    } else if (e.key === 'Escape') {
      if (newImportModal.classList.contains('open')) {
        closeNewImportModal();
      } else if (presetDrawer.classList.contains('open')) {
        togglePresets(false);
      } else if (inspector.classList.contains('open')) {
        closeInspector(true);
      }
    } else if ((e.metaKey || e.ctrlKey) && ['z', 'y'].includes(e.key.toLowerCase()) && !isEditableFocused()) {
      e.preventDefault();
      if (e.shiftKey || e.key.toLowerCase() === 'y') redoLast();
      else undoLast();
    }
  });
  $('dl-png').addEventListener('click', async () => {
    const btn = $('dl-png');
    const theme = viewMode === 'dark' ? 'dark' : 'light';
    btn.disabled = true;
    try {
      const r = await fetch('/api/png', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({theme}),
      });
      if (r.ok) downloadFile(`${(state && state.name) || 'figure'}-${theme}.png`, await r.blob(), 'image/png');
      else showToast('✗ ' + ((await r.json()).errors || ['PNG export failed']).join('; '), false);
    } finally {
      btn.disabled = false;
    }
  });
  $('dl-svg').addEventListener('click', () => {
    if (state && state.svg) downloadFile(`${state.name || 'figure'}.svg`, state.svg, 'image/svg+xml');
  });
  $('dl-exca').addEventListener('click', () => {
    if (state && state.excalidraw) {
      downloadFile(`${state.name || 'figure'}.excalidraw`, JSON.stringify(state.excalidraw, null, 1), 'application/json');
    }
  });
  $('dl-json').addEventListener('click', async () => {
    if (!specObj) await fetchSpec();
    if (specObj) downloadFile(`${(state && state.name) || 'figure'}.json`, JSON.stringify(specObj, null, 2), 'application/json');
  });

  fetchState().then(() => { fitZoom(); });
  fetchSpec();

  const ev = new EventSource('/events');
  ev.onmessage = () => {
    fetchState();
    if (!editorPane.classList.contains('open')) fetchSpec();
  };
})();
</script>
</body>
</html>"""


# (name sent to the server, CSS token) by hue: blues, greens, yellows to reds, purples, neutrals
_SWATCHES = (
    ('accent', 'l4'), ('cyan', 'cyan'), ('indigo', 'indigo'), ('sec', 'l3'), ('emerald', 'emerald'), ('node', 'node'),
    ('gold', 'gold'), ('warn', 'warn'), ('orange', 'orange'), ('heap', 'heap'), ('err', 'err'), ('hot', 'hot'),
    ('magenta', 'magenta'), ('l6', 'l6'), ('l7', 'l7'), ('muted', 'muted'), ('ink', 'ink'),
)
_IMPORT_LABELS = {
    'auto': 'Auto-detect', 'mermaid': 'Mermaid', 'compose': 'Docker Compose', 'sql': 'SQL DDL', 'k8s': 'Kubernetes YAML',
    'gha': 'GitHub Actions', 'prisma': 'Prisma Schema', 'openapi': 'OpenAPI / Swagger', 'terraform': 'Terraform HCL / JSON',
    'otel': 'OpenTelemetry trace', 'excalidraw': 'Excalidraw scene', 'drawio': 'draw.io XML', 'dot': 'Graphviz DOT', 'dbml': 'DBML',
}


def render_studio_html(title: str = 'Excalidraw Studio') -> str:
    """Return the self-contained Live Preview Studio v3 HTML application."""
    tokens_css = _theme_tokens_css()
    fonts_css = _studio_fonts_css()
    palettes = list(VS.PALETTES.keys())
    pal_opts = ''.join(f'<option value="{_html.escape(p)}">{_html.escape(p)}</option>' for p in palettes)
    style_opts = ''.join(f'<option value="{_html.escape(s)}">{_html.escape(s)}</option>' for s in STYLES)
    import_opts = ''.join(f'<option value="{f}">{_IMPORT_LABELS.get(f, f)}</option>'
                          for f in sorted(VI.SUPPORTED_FORMATS, key=lambda f: f != 'auto'))
    swatches = ''.join(f'<button type="button" class="swatch" data-color="{name}" title="{name}" style="background:var(--{token})"></button>'
                       for name, token in _SWATCHES)
    return (
        _STUDIO_HTML_TEMPLATE
        .replace('__TITLE__', _html.escape(title))
        .replace('__TOKENS_CSS__', tokens_css)
        .replace('__FONTS_CSS__', fonts_css)
        .replace('__STYLE_OPTS__', style_opts)
        .replace('__PAL_OPTS__', pal_opts)
        .replace('__IMPORT_OPTS__', import_opts)
        .replace('__SWATCHES__', swatches)
        .replace('__TOTAL_PRESETS__', str(len(VC.PRESETS)))
        .replace('__TOTAL_ALIASES__', str(len(VC.PRESET_ALIASES)))
        .replace('__TOTAL_TEMPLATES__', str(len(_examples_template_map())))
    )


# ───────────────────────── HTTP + SSE Server ─────────────────────────
class _StudioHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address,
        handler_cls,
        controller: StudioController,
        *,
        max_concurrent_requests: int = MAX_CONCURRENT_REQUESTS,
    ):
        self.controller = controller
        self._req_sem = threading.BoundedSemaphore(max(1, int(max_concurrent_requests)))
        super().__init__(server_address, handler_cls)

    def process_request(self, request, client_address):
        if not self._req_sem.acquire(blocking=False):
            try:
                request.settimeout(2.0)
                body = b'{"ok":false,"errors":["Too many concurrent Studio requests"]}'
                resp = (
                    b'HTTP/1.1 503 Service Unavailable\r\n'
                    b'Content-Type: application/json; charset=utf-8\r\n'
                    b'Content-Length: ' + str(len(body)).encode('ascii') + b'\r\n'
                    b'Cache-Control: no-store\r\n'
                    b'X-Content-Type-Options: nosniff\r\n'
                    b'X-Frame-Options: DENY\r\n'
                    b'Referrer-Policy: no-referrer\r\n'
                    b'Connection: close\r\n\r\n'
                    + body
                )
                request.sendall(resp)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._req_sem.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._req_sem.release()


class _StudioHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    request_timeout = STUDIO_REQUEST_TIMEOUT

    def setup(self) -> None:
        if self.request is not None:
            try:
                self.request.settimeout(self.request_timeout)
            except OSError:
                pass
        super().setup()

    def log_message(self, format, *args):  # noqa: A002 - silence noisy stdout/stderr request logs
        return

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', _STUDIO_CSP)
        if self.close_connection:
            self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self._send_bytes(status, 'application/json; charset=utf-8', raw)

    def _check_host(self) -> bool:
        if not _is_allowed_local_host(self.headers.get('Host')):
            self.close_connection = True
            self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'errors': ['Forbidden Host header']})
            return False
        return True

    def _check_origin_csrf(self) -> bool:
        srv_addr = getattr(self.server, 'server_address', None)
        srv_port = int(srv_addr[1]) if (isinstance(srv_addr, tuple) and len(srv_addr) >= 2) else None
        origin = self.headers.get('Origin')
        if not _is_allowed_local_origin(origin, server_port=srv_port):
            self.close_connection = True
            self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'errors': ['Forbidden Origin header']})
            return False
        referer = self.headers.get('Referer')
        if referer is not None and not _is_allowed_local_origin(referer, server_port=srv_port):
            self.close_connection = True
            self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'errors': ['Forbidden Referer header']})
            return False
        return True

    def _read_json_post_body(self) -> dict | None:
        """Enforce CSRF Origin/Referer, JSON Content-Type, Content-Length, and 8MB cap for POST routes."""
        if not self._check_origin_csrf():
            return None

        ctype_raw = (self.headers.get('Content-Type') or '').strip()
        ctype_media = ctype_raw.split(';', 1)[0].strip().lower()
        if ctype_media != 'application/json':
            self.close_connection = True
            self._send_json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {'ok': False, 'errors': ['Content-Type must be application/json']},
            )
            return None

        if self.headers.get('Transfer-Encoding') and 'Content-Length' not in self.headers:
            self.close_connection = True
            self._send_json(
                HTTPStatus.LENGTH_REQUIRED,
                {'ok': False, 'errors': ['Content-Length header is required']},
            )
            return None

        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            self.close_connection = True
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['Invalid Content-Length']})
            return None
        if length < 0:
            self.close_connection = True
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['Invalid Content-Length']})
            return None
        if length > 8 * 1024 * 1024:
            self.close_connection = True
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {'ok': False, 'errors': ['Payload too large']})
            return None

        raw_body = self.rfile.read(length) if length > 0 else b'{}'
        try:
            payload = json.loads(raw_body.decode('utf-8'))
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [f'Invalid JSON body: {exc}']})
            return None
        if not isinstance(payload, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['JSON body must be an object']})
            return None
        return payload

    def do_GET(self) -> None:  # noqa: N802
        if not self._check_host():
            return
        ctrl: StudioController = self.server.controller  # type: ignore[attr-defined]
        parsed_url = urlparse(self.path)
        path = parsed_url.path

        if path == '/' or path == '/index.html':
            html_doc = render_studio_html(title=ctrl.get_state().get('name', 'figure'))
            self._send_bytes(HTTPStatus.OK, 'text/html; charset=utf-8', html_doc.encode('utf-8'))
            return

        if path == '/api/state':
            self._send_json(HTTPStatus.OK, ctrl.get_state())
            return

        if path == '/api/spec':
            self._send_json(HTTPStatus.OK, ctrl.get_spec())
            return

        if path == '/api/presets':
            qs = parse_qs(parsed_url.query, keep_blank_values=True)
            q = (qs.get('q') or [''])[0]
            dom = (qs.get('domain') or qs.get('category') or [''])[0]
            prov = (qs.get('provider') or [''])[0]
            raw_lim = (qs.get('limit') or ['40'])[0]
            try:
                lim = int(raw_lim)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['limit must be an integer']})
                return
            self._send_json(HTTPStatus.OK, search_presets_catalog(q, domain=dom, provider=prov, limit=lim))
            return

        if path == '/api/templates':
            qs = parse_qs(parsed_url.query, keep_blank_values=True)
            raw_names = qs.get('name')
            if raw_names is not None:
                slug = raw_names[0]
                standalone_raw = (qs.get('standalone') or ['0'])[0].strip().lower()
                standalone = standalone_raw in ('1', 'true', 'yes')
                try:
                    res = load_builtin_template(slug, standalone=standalone)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                    return
                except LookupError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'errors': [str(exc)]})
                    return
                except (OSError, json.JSONDecodeError, Loi) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                    return
                self._send_json(HTTPStatus.OK, res)
                return
            self._send_json(HTTPStatus.OK, list_builtin_templates())
            return

        if path == '/events':
            q = ctrl.subscribe()
            if q is None:
                self.close_connection = True
                self._send_json(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {'ok': False, 'errors': ['Too many concurrent SSE subscribers']},
                )
                return

            try:
                self.send_response(HTTPStatus.OK)
                self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                self.send_header('Cache-Control', 'no-cache')
                self.send_header('Connection', 'keep-alive')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('X-Frame-Options', 'DENY')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.end_headers()

                cur = ctrl.get_state()
                init_ev = json.dumps({
                    'version': cur['version'],
                    'ok': cur['ok'],
                    'updatedAt': cur['updatedAt'],
                })
                self.wfile.write(f'data: {init_ev}\n\n'.encode('utf-8'))
                self.wfile.flush()

                idle_ticks = 0
                while not ctrl.stopped.is_set():
                    try:
                        evt = q.get(timeout=0.4)
                    except queue.Empty:
                        idle_ticks += 1
                        if idle_ticks >= 30:
                            idle_ticks = 0
                            self.wfile.write(b': keepalive\n\n')
                            self.wfile.flush()
                        continue
                    idle_ticks = 0
                    if evt.get('closed'):
                        break
                    msg = f'data: {json.dumps(evt)}\n\n'.encode('utf-8')
                    self.wfile.write(msg)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                ctrl.unsubscribe(q)
                self.close_connection = True
            return

        if path.startswith('/fonts/'):
            fname = pathlib.Path(path[len('/fonts/'):]).name
            fonts_dir = (ROOT / 'assets' / 'fonts').resolve()
            target = (fonts_dir / fname).resolve()
            if target.is_file() and fonts_dir in target.parents:
                ctype = 'font/woff2' if target.suffix == '.woff2' else 'application/octet-stream'
                self._send_bytes(HTTPStatus.OK, ctype, target.read_bytes())
                return

        self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'errors': [f'Not found: {path}']})

    def do_POST(self) -> None:  # noqa: N802
        if not self._check_host():
            return
        ctrl: StudioController = self.server.controller  # type: ignore[attr-defined]
        path = urlparse(self.path).path
        if path not in (
            '/api/render', '/api/move', '/api/save',
            '/api/update_item', '/api/autofix', '/api/import', '/api/connect', '/api/png',
        ):
            self.close_connection = True
            self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'errors': [f'Not found: {path}']})
            return

        payload = self._read_json_post_body()
        if payload is None:
            return

        if path == '/api/render':
            raw_spec_text = payload.get('specText') if isinstance(payload.get('specText'), str) else None
            new_spec = payload.get('spec')
            if isinstance(new_spec, str):
                raw_spec_text = new_spec
                try:
                    new_spec = json.loads(new_spec)
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [f'Invalid spec JSON: {exc}']})
                    return
            if new_spec is not None and not isinstance(new_spec, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['spec must be a JSON object']})
                return

            try:
                safe_palette = _validate_http_palette(payload.get('palette'), ctrl._base_dir)
                safe_spec = _validate_http_spec_paths(new_spec, ctrl._base_dir)
                snap = ctrl.render_now(
                    spec=safe_spec,
                    spec_text=raw_spec_text,
                    style=payload.get('style'),
                    palette=safe_palette,
                )
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                return
            self._send_json(HTTPStatus.OK, snap)
            return

        if path == '/api/move':
            item_id = payload.get('id')
            if not isinstance(item_id, str) or not item_id.strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['id must be a non-empty string']})
                return
            raw_dx = payload.get('dx', 0)
            raw_dy = payload.get('dy', 0)
            if isinstance(raw_dx, bool) or isinstance(raw_dy, bool):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['dx and dy must be numbers']})
                return
            try:
                dx = float(raw_dx)
                dy = float(raw_dy)
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['dx and dy must be finite numbers']})
                return
            if not (math.isfinite(dx) and math.isfinite(dy)):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['dx and dy must be finite numbers']})
                return

            new_w = payload.get('w')
            new_h = payload.get('h')
            if isinstance(new_w, bool) or isinstance(new_h, bool):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['w and h must be numbers']})
                return
            try:
                eff_w = float(new_w) if new_w is not None else None
                eff_h = float(new_h) if new_h is not None else None
            except (TypeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['w and h must be finite numbers']})
                return
            if (eff_w is not None and (not math.isfinite(eff_w) or eff_w < 4.0 or eff_w > 4000.0)) or (
                eff_h is not None and (not math.isfinite(eff_h) or eff_h < 4.0 or eff_h > 4000.0)
            ):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['w and h must be finite numbers in [4, 4000]']})
                return

            try:
                snap = ctrl.move_node(item_id.strip(), dx, dy, new_w=eff_w, new_h=eff_h)
            except LookupError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'errors': [str(exc)]})
                return
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                return
            self._send_json(HTTPStatus.OK, snap)
            return

        if path == '/api/update_item':
            item_id = payload.get('id')
            patch = payload.get('patch')
            if not isinstance(item_id, str) or not item_id.strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['id must be a non-empty string']})
                return
            if not isinstance(patch, dict) or not patch:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['patch must be a non-empty JSON object']})
                return
            try:
                snap = ctrl.update_item(item_id.strip(), patch)
            except LookupError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'errors': [str(exc)]})
                return
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                return
            self._send_json(HTTPStatus.OK, snap)
            return

        if path == '/api/connect':
            start, end = payload.get('from'), payload.get('to')
            if not (isinstance(start, str) and start and isinstance(end, str) and end):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['from and to must be shape ids']})
                return
            try:
                snap = ctrl.connect(start, end)
            except LookupError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'errors': [str(exc)]})
                return
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                return
            self._send_json(HTTPStatus.OK, snap)
            return

        if path == '/api/png':
            try:
                png = ctrl.png(str(payload.get('theme', 'light')))
            except (ValueError, Loi) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc).removeprefix('✗ ')]})
                return
            self._send_bytes(HTTPStatus.OK, 'image/png', png)
            return

        if path == '/api/autofix':
            raw_agg = payload.get('aggressive', False)
            if not isinstance(raw_agg, bool):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['aggressive must be a boolean']})
                return
            raw_rounds = payload.get('maxRounds', payload.get('max_rounds', 4))
            if isinstance(raw_rounds, bool) or not isinstance(raw_rounds, int):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['maxRounds must be an integer']})
                return
            try:
                res = ctrl.autofix_current_spec(aggressive=raw_agg, max_rounds=raw_rounds)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                return
            self._send_json(HTTPStatus.OK, res)
            return

        if path == '/api/import':
            source = payload.get('source')
            fmt = payload.get('format', 'auto')
            title = payload.get('title')
            if not isinstance(source, str) or not source.strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['source must be a non-empty string']})
                return
            if not isinstance(fmt, str) or not fmt.strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['format must be a non-empty string']})
                return
            if title is not None and not isinstance(title, str):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['title must be a string']})
                return
            try:
                res = ctrl.import_source_spec(source, fmt=fmt, title=title)
            except OverflowError as exc:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {'ok': False, 'errors': [str(exc)]})
                return
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                return
            self._send_json(HTTPStatus.OK, res)
            return

        if path == '/api/save':
            new_spec = payload.get('spec')
            raw_spec_text = payload.get('specText') if isinstance(payload.get('specText'), str) else None
            if isinstance(new_spec, str):
                raw_spec_text = new_spec
                try:
                    new_spec = json.loads(new_spec)
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [f'Invalid spec JSON: {exc}']})
                    return
            if new_spec is not None and not isinstance(new_spec, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['spec must be a JSON object']})
                return
            try:
                safe_spec = _validate_http_spec_paths(new_spec, ctrl._base_dir)
                res = ctrl.save_spec(safe_spec, spec_text=raw_spec_text)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
                return
            self._send_json(HTTPStatus.OK, res)
            return


class StudioServer:
    """High-level wrapper managing `StudioController` + `ThreadingHTTPServer` lifecycle."""

    def __init__(
        self,
        spec_source,
        *,
        host: str = '127.0.0.1',
        port: int = 4321,
        max_concurrent_requests: int = MAX_CONCURRENT_REQUESTS,
        **ctrl_kwargs,
    ):
        self.controller = StudioController(spec_source, **ctrl_kwargs)
        try:
            self.httpd = _StudioHTTPServer(
                (host, int(port)),
                _StudioHandler,
                self.controller,
                max_concurrent_requests=max_concurrent_requests,
            )
        except BaseException:
            self.controller.close()
            raise
        self.host, self.port = self.httpd.server_address[:2]
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f'http://{self.host}:{self.port}/'

    def start_background(self) -> StudioServer:
        self._thread = threading.Thread(target=self.httpd.serve_forever, kwargs={'poll_interval': 0.2},
                                        name='ve-studio-http', daemon=True)
        self._thread.start()
        return self

    def serve_forever(self) -> None:
        self.httpd.serve_forever(poll_interval=0.2)

    def close(self) -> None:
        self.controller.close()
        try:
            self.httpd.shutdown()
        except Exception:
            pass
        try:
            self.httpd.server_close()
        except Exception:
            pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def __enter__(self) -> StudioServer:
        return self.start_background()

    def __exit__(self, *_exc) -> None:
        self.close()


def run_studio(
    spec_path,
    *,
    port: int = 4321,
    host: str = '127.0.0.1',
    style: str | None = None,
    palette: str | dict | None = None,
    target: str | None = None,
    col: int | None = None,
    scale: float = 1.0,
    lang: str | None = None,
    strict: bool = False,
    libs: list[str] | None = None,
    import_format: str | None = None,
    open_browser: bool = False,
    dry_run: bool = False,
    engine_fn=None,
) -> int:
    """Start the Live Preview Studio server and block until `SIGINT` / `SIGTERM`."""
    srv = StudioServer(
        spec_path,
        host=host,
        port=port,
        style=style,
        palette=palette,
        target=target,
        col=col,
        scale=scale,
        lang=lang,
        strict=strict,
        libs=libs,
        import_format=import_format,
        dry_run=dry_run,
        engine_fn=engine_fn,
    )
    print(f'▸ Live Preview Studio running at {srv.url} (Ctrl+C to stop)')
    if open_browser:
        _vr.mo([srv.url])

    stop_called = threading.Event()

    def _on_signal(_signum, _frame):
        if not stop_called.is_set():
            stop_called.set()
            threading.Thread(target=srv.close, daemon=True).start()

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    try:
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, _on_signal)
            signal.signal(signal.SIGTERM, _on_signal)
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.close()
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)
    print('\n✓ Studio stopped')
    return 0
