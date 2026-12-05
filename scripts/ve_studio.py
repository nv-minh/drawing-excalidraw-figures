"""Zero-dependency Live Preview Studio v2 for `scripts/ve.py --studio`.

Runs a local `http.server.ThreadingHTTPServer` bound to `127.0.0.1` serving:
  - `GET /`            Self-contained Studio v2 HTML UI: Light / Dark / Split side-by-side
                       view mode using exact `engine/theme.py` CSS tokens, style & palette
                       pickers, synchronized pan/zoom, click-to-jump SVG hit overlay,
                       direct drag-to-move with live delta badge & undo stack, searchable
                       preset picker (258 presets + 85 aliases), expandable lint panel,
                       SVG/Excalidraw/JSON downloads, and live JSON editor with Save.
  - `GET /api/state`   Current render state snapshot JSON (including `node_map`).
  - `GET /api/spec`    Current spec JSON.
  - `GET /api/presets` Search 258 technical presets & 85 aliases (`?q=...&domain=...&limit=...`).
  - `POST /api/render` Update `style`, `palette`, or ad-hoc `spec` JSON and re-render.
  - `POST /api/move`   Move/resize a spec element by `(dx, dy)` and return updated JSON + SVG.
  - `POST /api/save`   Write the current spec back to the launched JSON spec file on disk.
  - `GET /events`      Server-Sent Events stream pushing version updates on file changes.
  - `GET /fonts/<f>`   Local repo WOFF2 fonts (`Patrick Hand`, `Nunito`, `IBM Plex Mono`).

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

import ve_components as VC
import ve_core as _vc
import ve_lint as _vl
import ve_render as _vr
import ve_schema as VS
import ve_sync_layout as VSYNC
from ve_core import GOC_WEB, ROOT, STYLES, T, Loi, RenderContext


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

        node_map[fid] = {
            'x': round(bx, 2),
            'y': round(by, 2),
            'w': round(max(bw, 8.0), 2),
            'h': round(max(bh, 8.0), 2),
            'svgX': round(bx - origin_x + 16.0, 2),
            'svgY': round(by - origin_y + 16.0, 2),
            'line': int(line_map.get(fid, 0)),
            'kind': kind,
            'label': label,
            'movable': bool(is_movable),
        }
    return node_map


def search_presets_catalog(query: str = '', *, domain: str = '', limit: int = 40) -> dict:
    """Search all 258 presets & 85 aliases in `ve_components.PRESETS` / `PRESET_ALIASES`."""
    q_raw = str(query or '').strip()
    q_low = q_raw.lower()
    dom_low = str(domain or '').strip().lower()
    eff_limit = max(1, min(300, int(limit)))

    aliases_by_preset: dict[str, list[str]] = {}
    for alias, canon in VC.PRESET_ALIASES.items():
        aliases_by_preset.setdefault(canon, []).append(alias)

    scored: list[tuple[int, int, dict]] = []
    for idx, (pkey, (shape_fam, dw, dh, def_label, props, dom)) in enumerate(VC.PRESETS.items()):
        if dom_low and dom_low not in dom.lower():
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


def _is_allowed_local_origin(origin_val: str | None) -> bool:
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
    return (parsed.hostname or '').lower() in _ALLOWED_LOCAL_HOSTS


def _validate_http_relative_path(raw_val, base_dir: pathlib.Path | None, field_name: str) -> pathlib.Path:
    if not isinstance(raw_val, str) or not raw_val.strip():
        raise ValueError(f'{field_name} must be a non-empty string path')
    s = raw_val.strip()
    if '\x00' in s or pathlib.Path(s).is_absolute():
        raise ValueError(f'{field_name} path must stay within the spec directory')
    if base_dir is None:
        raise ValueError(f'{field_name} file paths are not allowed without a spec base directory')
    base_resolved = base_dir.resolve()
    cand = (base_resolved / s).resolve()
    if cand == base_resolved or not cand.is_relative_to(base_resolved):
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
    """Recursively verify every `extends` target in a spec chain stays within `base_dir`."""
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
    cand = (parent_resolved / s).resolve()
    if cand == root_resolved or not cand.is_relative_to(root_resolved):
        raise ValueError('extends path must stay within the spec directory')
    if seen is None:
        seen = set()
    if cand in seen:
        return
    seen.add(cand)
    if cand.is_file():
        try:
            next_spec = json.loads(cand.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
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
    ):
        self._lock = threading.RLock()
        self._sub_lock = threading.Lock()
        self._subscribers: list[queue.Queue] = []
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

        self._style = style or (self._spec.get('style') if isinstance(self._spec, dict) else None) or 'sketch'
        if self._style not in STYLES:
            self._style = 'sketch'

        self._palette_explicit = palette is not None
        raw_pal = palette if palette is not None else (
            self._spec.get('palette') if isinstance(self._spec, dict) else None
        )
        self._palette_name = 'default'
        self._palette_dict = _vc.default_palette()
        if raw_pal:
            try:
                loaded = VS.load_palette(self._resolve_palette_arg(raw_pal), _vc.chet)
                self._palette_dict = loaded
                self._palette_name = loaded.get('name', 'default')
            except Loi:
                pass

        self._version = 0
        self._state: dict = {
            'version': 0,
            'ok': True,
            'name': self._name,
            'style': self._style,
            'palette': self._palette_name,
            'paletteCss': _studio_palette_css(self._palette_dict),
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

    def _build_ctx(self, spec_dict: dict, style: str, palette_dict: dict) -> RenderContext:
        cli_flags = {'--style': style}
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
                    if (
                        not self._palette_explicit
                        and isinstance(self._spec, dict)
                        and self._spec.get('palette')
                    ):
                        try:
                            loaded = VS.load_palette(
                                self._resolve_palette_arg(self._spec['palette']), _vc.chet
                            )
                            self._palette_dict = loaded
                            self._palette_name = loaded.get('name', 'default')
                        except Loi:
                            pass
                except (Exception, SystemExit) as exc:
                    msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                    load_err = f'failed to load {self._spec_path.name}: {msg}'
            elif spec is not None:
                self._spec = copy.deepcopy(spec)
                self._spec_text = (
                    spec_text
                    if isinstance(spec_text, str) and spec_text.strip()
                    else json.dumps(self._spec, ensure_ascii=False, indent=2)
                )

            if style is not None:
                if style not in STYLES:
                    raise ValueError(f"style '{style}' is not valid. Use: {' '.join(STYLES)}")
                self._style = style

            if palette is not None:
                try:
                    loaded = VS.load_palette(self._resolve_palette_arg(palette), _vc.chet)
                except Loi as exc:
                    raise ValueError(str(exc).lstrip('✗ ')) from exc
                self._palette_dict = loaded
                self._palette_name = loaded.get('name', 'default')
                self._palette_explicit = True

            cur_spec = copy.deepcopy(self._spec)
            cur_spec_text = self._spec_text
            cur_style = self._style
            cur_pal_dict = copy.deepcopy(self._palette_dict)
            cur_pal_name = self._palette_name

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

        with self._lock:
            self._version += 1
            snapshot = {
                'version': self._version,
                'ok': bool(rec.get('ok')),
                'name': self._name,
                'style': cur_style,
                'palette': cur_pal_name,
                'paletteCss': _studio_palette_css(cur_pal_dict),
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
        snap['moved'] = {'id': item_id, 'dx': dx, 'dy': dy}
        return snap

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
            self._spec_path.write_text(to_write, encoding='utf-8')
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

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=32)
        with self._sub_lock:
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
.drag-badge{display:none;position:fixed;z-index:50;pointer-events:none;padding:4px 9px;border-radius:7px;background:var(--pre-bg);color:var(--pre-fg);border:1px solid var(--l4);font-family:'IBM Plex Mono',monospace;font-size:12px;box-shadow:0 4px 12px rgba(0,0,0,.22)}
.drag-badge.show{display:block}
.editor-pane{width:0;overflow:hidden;border-left:0 solid var(--line);background:var(--card);display:flex;flex-direction:column;transition:width .16s ease}
.editor-pane.open{width:440px;border-left-width:1px}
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
    <label class="ctrl">Palette <select id="sel-palette">__PAL_OPTS__</select></label>
    <span class="sep"></span>
    <button id="btn-lint" class="pill ok" title="Show lint errors and warnings">✓ OK</button>
    <span class="meta" id="fig-meta"></span>
    <span class="spacer"></span>
    <button id="btn-presets" title="Search & insert presets (Ctrl/Cmd+K)">+ Preset</button>
    <button id="btn-undo" title="Undo last move or insert (Ctrl/Cmd+Z)" disabled>Undo</button>
    <span class="sep"></span>
    <button id="btn-zout" title="Zoom out">−</button>
    <button id="btn-zfit" title="Fit to viewport">Fit</button>
    <button id="btn-zin" title="Zoom in">+</button>
    <span class="sep"></span>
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

  function setStatus(msg, isOk) {
    editorErr.textContent = msg || '';
    editorErr.className = 'editor-err' + (isOk ? ' ok-msg' : '');
  }

  function pushUndo() {
    if (!specObj) return;
    undoStack.push(JSON.stringify(specObj, null, 2));
    if (undoStack.length > MAX_UNDO) undoStack.shift();
    btnUndo.disabled = undoStack.length === 0;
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

  const UNSAFE_SVG_TAGS = 'script,foreignObject,iframe,object,embed,animate,set,animateTransform,animateMotion,handler';
  const URL_REF_ATTRS = new Set([
    'mask', 'clip-path', 'fill', 'stroke', 'filter',
    'marker', 'marker-start', 'marker-mid', 'marker-end', 'style',
  ]);

  function isSafeSvgHref(val) {
    const cleaned = String(val || '').replace(/[\u0000-\u001f\u007f]+/g, '').trim();
    const low = cleaned.toLowerCase();
    if (!low) return true;
    if (low.startsWith('javascript:') || low.startsWith('vbscript:') || low.startsWith('data:text/html')) {
      return false;
    }
    return cleaned.startsWith('#') || low.startsWith('data:image/');
  }

  function parseSafeSvg(svgStr) {
    if (!svgStr || !String(svgStr).trim()) return null;
    const doc = new DOMParser().parseFromString(String(svgStr).trim(), 'image/svg+xml');
    const rootEl = doc.documentElement;
    if (!rootEl || rootEl.nodeName.toLowerCase() !== 'svg' || doc.querySelector('parsererror')) {
      return null;
    }
    rootEl.querySelectorAll(UNSAFE_SVG_TAGS).forEach(n => n.remove());
    const nodes = [rootEl, ...rootEl.querySelectorAll('*')];
    for (const n of nodes) {
      for (const attr of Array.from(n.attributes)) {
        const lname = attr.name.toLowerCase();
        if (lname.startsWith('on')) {
          if (attr.namespaceURI) n.removeAttributeNS(attr.namespaceURI, attr.localName);
          else n.removeAttribute(attr.name);
          continue;
        }
        if (lname === 'href' || lname === 'xlink:href' || lname === 'src' || lname.endsWith(':href')) {
          if (!isSafeSvgHref(attr.value)) {
            if (attr.namespaceURI) n.removeAttributeNS(attr.namespaceURI, attr.localName);
            else n.removeAttribute(attr.name);
          }
        }
      }
    }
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

  function jumpToItemInEditor(itemId, info) {
    selectedId = itemId;
    document.querySelectorAll('.ve-hit').forEach(el => {
      el.classList.toggle('selected', el.getAttribute('data-ve-id') === itemId);
    });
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

  async function postMove(itemId, dx, dy) {
    pushUndo();
    setStatus('');
    const r = await fetch('/api/move', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id: itemId, dx, dy}),
    });
    const data = await r.json();
    if (!r.ok) {
      undoStack.pop();
      btnUndo.disabled = undoStack.length === 0;
      setStatus((data.errors || ['Move failed']).join('; '), false);
      return;
    }
    if (data.spec) specObj = data.spec;
    if (data.specText) specEditor.value = data.specText;
    selectedId = itemId;
    renderState(data);
    const info = (data.node_map && data.node_map[itemId]) || {};
    editorLoc.textContent = `${itemId}` + (info.line ? ` · line ${info.line}` : '');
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
    if (!specObj || typeof specObj !== 'object') specObj = {elements: []};
    if (!Array.isArray(specObj.elements)) specObj.elements = [];
    pushUndo();

    const uid = nextUniqueId(p.name);
    const elem = Object.assign({}, p.snippet, {id: uid});
    const layoutMode = typeof specObj.layout === 'string'
      ? specObj.layout
      : (specObj.layout && specObj.layout.mode);
    const isDag = layoutMode === 'dag-lr' || layoutMode === 'dag-tb';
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
    }
  }

  async function undoLast() {
    if (!undoStack.length) return;
    const prevText = undoStack.pop();
    btnUndo.disabled = undoStack.length === 0;
    try {
      const parsed = JSON.parse(prevText);
      specObj = parsed;
      specEditor.value = prevText;
      await postRender({spec: parsed});
      setStatus('✓ Undone', true);
    } catch (_) {}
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
  selStyle.addEventListener('change', () => postRender({style: selStyle.value}));
  selPalette.addEventListener('change', () => postRender({palette: selPalette.value}));
  btnLint.addEventListener('click', () => lintDrawer.classList.toggle('open'));
  btnPresets.addEventListener('click', () => togglePresets());
  $('btn-close-presets').addEventListener('click', () => togglePresets(false));
  presetSearch.addEventListener('input', () => {
    clearTimeout(presetTimer);
    presetTimer = setTimeout(() => loadPresets(presetSearch.value), 80);
  });
  btnUndo.addEventListener('click', undoLast);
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
  $('btn-apply-spec').addEventListener('click', () => {
    try {
      const parsed = JSON.parse(specEditor.value);
      pushUndo();
      specObj = parsed;
      postRender({spec: parsed, specText: specEditor.value});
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
    } else if (e.key === 'Escape' && presetDrawer.classList.contains('open')) {
      togglePresets(false);
    } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z' && !e.shiftKey && document.activeElement !== specEditor && document.activeElement !== presetSearch) {
      if (undoStack.length) {
        e.preventDefault();
        undoLast();
      }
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


def render_studio_html(title: str = 'Excalidraw Studio') -> str:
    """Return the self-contained Live Preview Studio v2 HTML application."""
    tokens_css = _theme_tokens_css()
    fonts_css = _studio_fonts_css()
    palettes = list(VS.PALETTES.keys())
    pal_opts = ''.join(f'<option value="{_html.escape(p)}">{_html.escape(p)}</option>' for p in palettes)
    style_opts = ''.join(f'<option value="{_html.escape(s)}">{_html.escape(s)}</option>' for s in STYLES)
    return (
        _STUDIO_HTML_TEMPLATE
        .replace('__TITLE__', _html.escape(title))
        .replace('__TOKENS_CSS__', tokens_css)
        .replace('__FONTS_CSS__', fonts_css)
        .replace('__STYLE_OPTS__', style_opts)
        .replace('__PAL_OPTS__', pal_opts)
        .replace('__TOTAL_PRESETS__', str(len(VC.PRESETS)))
        .replace('__TOTAL_ALIASES__', str(len(VC.PRESET_ALIASES)))
    )


# ───────────────────────── HTTP + SSE Server ─────────────────────────
class _StudioHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, handler_cls, controller: StudioController):
        self.controller = controller
        super().__init__(server_address, handler_cls)


class _StudioHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, format, *args):  # noqa: A002 - silence noisy stdout/stderr request logs
        return

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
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
        origin = self.headers.get('Origin')
        if not _is_allowed_local_origin(origin):
            self.close_connection = True
            self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'errors': ['Forbidden Origin header']})
            return False
        referer = self.headers.get('Referer')
        if referer is not None and not _is_allowed_local_origin(referer):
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
            raw_lim = (qs.get('limit') or ['40'])[0]
            try:
                lim = int(raw_lim)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['limit must be an integer']})
                return
            self._send_json(HTTPStatus.OK, search_presets_catalog(q, domain=dom, limit=lim))
            return

        if path == '/events':
            self.send_response(HTTPStatus.OK)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'keep-alive')
            self.end_headers()

            q = ctrl.subscribe()
            try:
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
        if path not in ('/api/render', '/api/move', '/api/save'):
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

    def __init__(self, spec_source, *, host: str = '127.0.0.1', port: int = 4321, **ctrl_kwargs):
        self.controller = StudioController(spec_source, **ctrl_kwargs)
        try:
            self.httpd = _StudioHTTPServer((host, int(port)), _StudioHandler, self.controller)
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
