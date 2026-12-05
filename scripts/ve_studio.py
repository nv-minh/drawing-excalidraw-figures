"""Zero-dependency Live Preview Studio for `scripts/ve.py --studio`.

Runs a local `http.server.ThreadingHTTPServer` bound to `127.0.0.1` serving:
  - `GET /`            Self-contained Studio HTML UI (light/dark toggle using exact
                       `engine/theme.py` CSS tokens, style & palette pickers, zoom/fit,
                       expandable lint warnings/errors panel, SVG/Excalidraw/JSON downloads,
                       and a collapsible live JSON editor).
  - `GET /api/state`   Current render state snapshot JSON.
  - `GET /api/spec`    Current spec JSON.
  - `POST /api/render` Update `style`, `palette`, or ad-hoc `spec` JSON and re-render.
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
import pathlib
import queue
import signal
import sys
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import ve_core as _vc
import ve_render as _vr
import ve_schema as VS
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


def _placeholder_dry_run_svg(name: str, elems: int, ok: bool) -> str:
    """Compact tokenized placeholder SVG emitted when Studio runs in `dry_run=True` mode."""
    status = 'Validated (dry-run)' if ok else 'Validation failed (dry-run)'
    accent = 'var(--node)' if ok else 'var(--err)'
    return (
        f'<svg viewBox="0 0 480 140" xmlns="http://www.w3.org/2000/svg" class="dg">'
        f'<rect x="8" y="8" width="464" height="124" rx="12" fill="var(--fill-soft)" '
        f'stroke="{accent}" stroke-width="2" stroke-dasharray="6 4"/>'
        f'<text x="240" y="58" text-anchor="middle" font-family="Nunito,sans-serif" '
        f'font-size="18" fill="var(--ink)">{_html.escape(name)}</text>'
        f'<text x="240" y="88" text-anchor="middle" font-family="Nunito,sans-serif" '
        f'font-size="14" fill="var(--muted)">{_html.escape(status)} — {elems} elements</text>'
        f'</svg>'
    )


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


def _validate_http_spec_paths(spec_dict: dict | None, base_dir: pathlib.Path | None) -> dict | None:
    if spec_dict is None:
        return None
    sanitized = copy.deepcopy(spec_dict)
    if 'palette' in sanitized and sanitized['palette'] is not None:
        sanitized['palette'] = _validate_http_palette(sanitized['palette'], base_dir)
    for fld in ('source', 'extends'):
        if sanitized.get(fld) is not None:
            _validate_http_relative_path(sanitized[fld], base_dir, fld)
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
        self._init_load_error: str | None = None
        if isinstance(spec_source, (str, pathlib.Path)):
            self._spec_path = pathlib.Path(spec_source).resolve()
            self._base_dir = self._spec_path.parent
            self._name = name or self._spec_path.stem
            try:
                self._spec = self._load_spec_from_disk()
            except (Exception, SystemExit) as exc:
                msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                self._init_load_error = f'failed to load {self._spec_path.name}: {msg}'
                self._spec = {}
        elif isinstance(spec_source, dict):
            self._name = name or 'figure'
            self._spec = copy.deepcopy(spec_source)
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
            'paletteCss': VS.palette_css(self._palette_dict),
            'width': 0.0,
            'height': 0.0,
            'smallestText': 0.0,
            'errors': [],
            'warnings': [],
            'svg': '',
            'excalidraw': None,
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
        if self._watch and self._spec_path is not None:
            self._watch_thread = threading.Thread(
                target=self._watch_loop, name='ve-studio-watch', daemon=True
            )
            self._watch_thread.start()

    @property
    def stopped(self) -> threading.Event:
        return self._stop_evt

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

    def _load_spec_from_disk(self) -> dict:
        assert self._spec_path is not None
        raw_text = self._spec_path.read_text(encoding='utf-8')
        if self._import_format:
            import ve_importers as VI
            return VI.import_source(self._import_format, raw_text, filename=self._spec_path.name)
        return json.loads(raw_text)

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
                    self._spec = self._load_spec_from_disk()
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
            cur_style = self._style
            cur_pal_dict = copy.deepcopy(self._palette_dict)
            cur_pal_name = self._palette_name

        updated_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')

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
                ctx = self._build_ctx(cur_spec, cur_style, cur_pal_dict)
                rec = self._execute_render(cur_spec, ctx)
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
                'paletteCss': VS.palette_css(cur_pal_dict),
                'width': float(rec.get('width', 0.0) or 0.0),
                'height': float(rec.get('height', 0.0) or 0.0),
                'smallestText': float(rec.get('smallestText', 0.0) or 0.0),
                'errors': list(rec.get('errors') or []),
                'warnings': list(rec.get('warnings') or []),
                'svg': svg_str,
                'excalidraw': exca_obj,
                'updatedAt': updated_at,
            }
            self._state = snapshot

        self._broadcast({
            'version': snapshot['version'],
            'ok': snapshot['ok'],
            'updatedAt': snapshot['updatedAt'],
        })
        return copy.deepcopy(snapshot)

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
        try:
            last = _vr._mtimes(self._watch_paths())
        except (Exception, SystemExit):
            last = {}
        while not self._stop_evt.wait(self._poll_interval):
            try:
                cur = _vr._mtimes(self._watch_paths())
                if cur != last:
                    last = cur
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


# ───────────────────────── Self-contained Studio HTML App ─────────────────────────
def render_studio_html(title: str = 'Excalidraw Studio') -> str:
    """Return the self-contained Live Preview Studio HTML application."""
    tokens_css = _theme_tokens_css()
    fonts_css = _studio_fonts_css()
    palettes = list(VS.PALETTES.keys())
    pal_opts = ''.join(f'<option value="{_html.escape(p)}">{_html.escape(p)}</option>' for p in palettes)
    style_opts = ''.join(f'<option value="{_html.escape(s)}">{_html.escape(s)}</option>' for s in STYLES)

    return f"""<!doctype html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_html.escape(title)} — Excalidraw Studio</title>
<style>
{tokens_css}
{fonts_css}
</style>
<style id="ve-palette-css"></style>
<style>
*{{box-sizing:border-box}}
html,body{{height:100%;margin:0;background:var(--bg);color:var(--ink);font-family:Nunito,system-ui,-apple-system,sans-serif;overflow:hidden}}
.app{{display:flex;flex-direction:column;height:100%}}
.topbar{{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 14px;background:var(--card);border-bottom:1px solid var(--line);z-index:10}}
.brand{{font-weight:700;font-size:15px;letter-spacing:-0.01em;margin-right:6px;display:flex;align-items:center;gap:6px}}
.brand .dot{{width:8px;height:8px;border-radius:999px;background:var(--node);display:inline-block}}
.brand .dot.err{{background:var(--err)}}
.sep{{width:1px;height:20px;background:var(--line);margin:0 2px}}
.ctrl{{display:inline-flex;align-items:center;gap:5px;font-size:13px;color:var(--muted)}}
select,button{{font:inherit;font-size:13px;color:var(--ink);background:var(--fill-soft);border:1px solid var(--line);border-radius:7px;padding:4px 9px;cursor:pointer;transition:background .12s,border-color .12s}}
button:hover,select:hover{{background:var(--hover);border-color:var(--line-strong)}}
button.active{{border-color:var(--l4);color:var(--l4);background:var(--fill-l4)}}
.pill{{display:inline-flex;align-items:center;gap:5px;font-weight:600;border-radius:999px;padding:4px 11px;font-size:12.5px}}
.pill.ok{{background:var(--ok-bg);color:var(--node);border-color:var(--ok-line)}}
.pill.warn{{background:var(--fill-warn);color:var(--ink);border-color:var(--warn)}}
.pill.err{{background:var(--hot-bg);color:var(--err);border-color:var(--hot-line)}}
.spacer{{flex:1}}
.meta{{font-size:12px;color:var(--muted);font-family:'IBM Plex Mono',monospace}}
.lint-drawer{{display:none;max-height:210px;overflow:auto;padding:10px 16px;background:var(--card);border-bottom:1px solid var(--line);font-size:13px}}
.lint-drawer.open{{display:block}}
.lint-item{{padding:4px 0;display:flex;gap:8px;align-items:flex-start}}
.lint-item.err{{color:var(--err)}}
.lint-item.warn{{color:var(--warn)}}
.workspace{{flex:1;display:flex;min-height:0;position:relative}}
.stage-wrap{{flex:1;overflow:auto;display:flex;align-items:center;justify-content:center;padding:24px;background-color:var(--bg);background-image:radial-gradient(var(--grid) 1px,transparent 1px);background-size:18px 18px}}
.canvas-card{{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:18px;box-shadow:0 4px 18px var(--shadow);transform-origin:center center;transition:transform .12s ease}}
.canvas-card svg{{display:block;max-width:none}}
.editor-pane{{width:0;overflow:hidden;border-left:0 solid var(--line);background:var(--card);display:flex;flex-direction:column;transition:width .16s ease}}
.editor-pane.open{{width:420px;border-left-width:1px}}
.editor-head{{display:flex;align-items:center;justify-content:space-between;padding:8px 12px;border-bottom:1px solid var(--line);font-size:13px;font-weight:600}}
.editor-pane textarea{{flex:1;width:100%;border:none;outline:none;resize:none;padding:12px;background:var(--pre-bg);color:var(--pre-fg);font-family:'IBM Plex Mono',monospace;font-size:12.5px;line-height:1.45;tab-size:2}}
.editor-foot{{display:flex;gap:8px;align-items:center;padding:8px 12px;border-top:1px solid var(--line);background:var(--card)}}
.editor-err{{color:var(--err);font-size:12px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
</style>
</head>
<body>
<div class="app">
  <header class="topbar">
    <span class="brand"><span class="dot" id="live-dot"></span><span id="fig-name">{_html.escape(title)}</span></span>
    <span class="sep"></span>
    <button id="btn-theme" title="Toggle Light / Dark theme">Light / Dark</button>
    <label class="ctrl">Style <select id="sel-style">{style_opts}</select></label>
    <label class="ctrl">Palette <select id="sel-palette">{pal_opts}</select></label>
    <span class="sep"></span>
    <button id="btn-lint" class="pill ok" title="Show lint errors and warnings">✓ OK</button>
    <span class="meta" id="fig-meta"></span>
    <span class="spacer"></span>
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

  <main class="workspace">
    <div class="stage-wrap" id="stage-wrap">
      <div class="canvas-card" id="canvas-card">
        <div id="svg-host"></div>
      </div>
    </div>
    <aside class="editor-pane" id="editor-pane">
      <div class="editor-head">
        <span>Live Spec JSON</span>
        <span class="meta">Ctrl/Cmd + Enter to render</span>
      </div>
      <textarea id="spec-editor" spellcheck="false"></textarea>
      <div class="editor-foot">
        <span class="editor-err" id="editor-err"></span>
        <button id="btn-reload-spec">Reset</button>
        <button id="btn-apply-spec" class="active">Render</button>
      </div>
    </aside>
  </main>
</div>
<script>
(() => {{
  let state = null;
  let specObj = null;
  let zoom = 1.0;

  const $ = id => document.getElementById(id);
  const host = $('svg-host');
  const card = $('canvas-card');
  const stage = $('stage-wrap');
  const selStyle = $('sel-style');
  const selPalette = $('sel-palette');
  const btnLint = $('btn-lint');
  const lintDrawer = $('lint-drawer');
  const figName = $('fig-name');
  const figMeta = $('fig-meta');
  const liveDot = $('live-dot');
  const palStyleEl = $('ve-palette-css');
  const editorPane = $('editor-pane');
  const specEditor = $('spec-editor');
  const editorErr = $('editor-err');

  function applyZoom() {{
    card.style.transform = `scale(${{zoom.toFixed(3)}})`;
  }}

  function fitZoom() {{
    const svg = host.querySelector('svg');
    if (!svg) {{ zoom = 1; applyZoom(); return; }}
    const vb = svg.viewBox && svg.viewBox.baseVal;
    const sw = (vb && vb.width) || svg.clientWidth || 666;
    const sh = (vb && vb.height) || svg.clientHeight || 400;
    const availW = Math.max(200, stage.clientWidth - 88);
    const availH = Math.max(200, stage.clientHeight - 88);
    zoom = Math.min(1.5, Math.max(0.25, Math.min(availW / sw, availH / sh)));
    applyZoom();
  }}

  function renderState(s) {{
    state = s;
    figName.textContent = s.name || 'figure';
    selStyle.value = s.style || 'sketch';
    if ([...selPalette.options].some(o => o.value === s.palette)) {{
      selPalette.value = s.palette;
    }}
    palStyleEl.textContent = s.paletteCss || '';
    host.innerHTML = s.svg || '';
    const svg = host.querySelector('svg');
    if (svg && s.width) {{
      svg.style.width = `${{Math.round(s.width)}}px`;
      svg.style.height = 'auto';
    }}
    const errs = s.errors || [];
    const warns = s.warnings || [];
    liveDot.className = 'dot' + (s.ok ? '' : ' err');
    if (errs.length) {{
      btnLint.className = 'pill err';
      btnLint.textContent = `✗ ${{errs.length}} error${{errs.length > 1 ? 's' : ''}}` + (warns.length ? ` · ${{warns.length}} warn` : '');
    }} else if (warns.length) {{
      btnLint.className = 'pill warn';
      btnLint.textContent = `• ${{warns.length}} warning${{warns.length > 1 ? 's' : ''}}`;
    }} else {{
      btnLint.className = 'pill ok';
      btnLint.textContent = '✓ OK';
    }}
    const dim = s.width ? `${{Math.round(s.width)}}×${{Math.round(s.height)}}` : '';
    const txt = s.smallestText ? ` · min ${{s.smallestText}}px` : '';
    figMeta.textContent = `v${{s.version}} ${{dim}}${{txt}}`;

    lintDrawer.innerHTML = '';
    if (!errs.length && !warns.length) {{
      lintDrawer.innerHTML = '<div class="lint-item">✓ No lint errors or warnings.</div>';
    }} else {{
      for (const e of errs) {{
        const div = document.createElement('div');
        div.className = 'lint-item err';
        div.textContent = '✗ ' + e;
        lintDrawer.appendChild(div);
      }}
      for (const w of warns) {{
        const div = document.createElement('div');
        div.className = 'lint-item warn';
        div.textContent = '• ' + w;
        lintDrawer.appendChild(div);
      }}
    }}
  }}

  async function fetchState() {{
    const r = await fetch('/api/state');
    if (r.ok) renderState(await r.json());
  }}

  async function fetchSpec() {{
    const r = await fetch('/api/spec');
    if (r.ok) {{
      specObj = await r.json();
      specEditor.value = JSON.stringify(specObj, null, 2);
      editorErr.textContent = '';
    }}
  }}

  async function postRender(body) {{
    editorErr.textContent = '';
    const r = await fetch('/api/render', {{
      method: 'POST',
      headers: {{'Content-Type': 'application/json'}},
      body: JSON.stringify(body),
    }});
    const data = await r.json();
    if (!r.ok) {{
      editorErr.textContent = (data.errors || ['Render failed']).join('; ');
      return;
    }}
    renderState(data);
  }}

  function downloadFile(filename, content, mime) {{
    const blob = new Blob([content], {{type: mime}});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  }}

  $('btn-theme').addEventListener('click', () => {{
    const root = document.documentElement;
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
  }});
  selStyle.addEventListener('change', () => postRender({{style: selStyle.value}}));
  selPalette.addEventListener('change', () => postRender({{palette: selPalette.value}}));
  btnLint.addEventListener('click', () => lintDrawer.classList.toggle('open'));
  $('btn-zin').addEventListener('click', () => {{ zoom = Math.min(3.0, zoom * 1.15); applyZoom(); }});
  $('btn-zout').addEventListener('click', () => {{ zoom = Math.max(0.2, zoom / 1.15); applyZoom(); }});
  $('btn-zfit').addEventListener('click', fitZoom);
  $('btn-editor').addEventListener('click', () => {{
    editorPane.classList.toggle('open');
    $('btn-editor').classList.toggle('active', editorPane.classList.contains('open'));
    if (editorPane.classList.contains('open')) fetchSpec();
  }});
  $('btn-reload-spec').addEventListener('click', fetchSpec);
  $('btn-apply-spec').addEventListener('click', () => {{
    try {{
      const parsed = JSON.parse(specEditor.value);
      specObj = parsed;
      postRender({{spec: parsed}});
    }} catch (err) {{
      editorErr.textContent = 'Invalid JSON: ' + err.message;
    }}
  }});
  specEditor.addEventListener('keydown', e => {{
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {{
      e.preventDefault();
      $('btn-apply-spec').click();
    }}
  }});
  $('dl-svg').addEventListener('click', () => {{
    if (state && state.svg) downloadFile(`${{state.name || 'figure'}}.svg`, state.svg, 'image/svg+xml');
  }});
  $('dl-exca').addEventListener('click', () => {{
    if (state && state.excalidraw) {{
      downloadFile(`${{state.name || 'figure'}}.excalidraw`, JSON.stringify(state.excalidraw, null, 1), 'application/json');
    }}
  }});
  $('dl-json').addEventListener('click', async () => {{
    if (!specObj) await fetchSpec();
    if (specObj) downloadFile(`${{(state && state.name) || 'figure'}}.json`, JSON.stringify(specObj, null, 2), 'application/json');
  }});

  fetchState().then(() => {{ fitZoom(); }});
  fetchSpec();

  const ev = new EventSource('/events');
  ev.onmessage = () => {{
    fetchState();
    if (!editorPane.classList.contains('open')) fetchSpec();
  }};
}})();
</script>
</body>
</html>"""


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

    def do_GET(self) -> None:  # noqa: N802
        if not self._check_host():
            return
        ctrl: StudioController = self.server.controller  # type: ignore[attr-defined]
        path = urlparse(self.path).path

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
        if path != '/api/render':
            self.close_connection = True
            self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'errors': [f'Not found: {path}']})
            return

        origin = self.headers.get('Origin')
        if not _is_allowed_local_origin(origin):
            self.close_connection = True
            self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'errors': ['Forbidden Origin header']})
            return

        ctype_raw = (self.headers.get('Content-Type') or '').strip()
        ctype_media = ctype_raw.split(';', 1)[0].strip().lower()
        if ctype_media != 'application/json':
            self.close_connection = True
            self._send_json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {'ok': False, 'errors': ['Content-Type must be application/json']},
            )
            return

        if self.headers.get('Transfer-Encoding') and 'Content-Length' not in self.headers:
            self.close_connection = True
            self._send_json(
                HTTPStatus.LENGTH_REQUIRED,
                {'ok': False, 'errors': ['Content-Length header is required']},
            )
            return

        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            self.close_connection = True
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['Invalid Content-Length']})
            return
        if length < 0:
            self.close_connection = True
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['Invalid Content-Length']})
            return
        if length > 8 * 1024 * 1024:
            self.close_connection = True
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {'ok': False, 'errors': ['Payload too large']})
            return

        raw_body = self.rfile.read(length) if length > 0 else b'{}'
        try:
            payload = json.loads(raw_body.decode('utf-8'))
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [f'Invalid JSON body: {exc}']})
            return
        if not isinstance(payload, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': ['JSON body must be an object']})
            return

        new_spec = payload.get('spec')
        if isinstance(new_spec, str):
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
                style=payload.get('style'),
                palette=safe_palette,
            )
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'errors': [str(exc)]})
            return
        self._send_json(HTTPStatus.OK, snap)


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
