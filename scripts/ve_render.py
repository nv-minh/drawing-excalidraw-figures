"""Browser rendering, SVG post-processing, standalone/page export, watch loop, and `render_spec` API.

All rendering routines accept an explicit `ctx: RenderContext | None = None` so callers
(such as Phase P4's Live Studio or MCP server) can render diagrams cleanly in-process
without mutating module-level globals.
"""
from __future__ import annotations

import base64
import copy
import html as _html
import inspect
import json
import math
import mimetypes
import os
import pathlib
import re
import subprocess
import sys
import time
from urllib.parse import unquote, urlparse

import ve_core as _vc
import ve_fs_guard as _fsg
import ve_svg_sanitize as _svgsan
from ve_core import (
    CANH_CHU,
    CANH_NEN,
    COT,
    GOC_WEB,
    INSTALL,
    LIT,
    Loi,
    MAU,
    ROOT,
    STRATEGIES,
    STYLES,
    T,
    TARGETS,
    VC,
    VCONN,
    VS,
    RenderContext,
    apply_ctx_to_module,
    build_spec,
    chet,
    default_palette,
    dich,
    dung,
    file_nhan,
    nap,
    rut_nhan,
    _chua_dich,
    _load_labels,
    _nap_icon,
    _normalize_spec_input,
    _tach_files,
)
import ve_lint as _vl
from ve_lint import DO, _synth_conv, co_chu, kich_thuoc, so_voi_nguon, soat, soat_kich_thuoc


# ───────────────────────── Playwright engine & browser lifecycle ─────────────────────────
X = None  # engine/excalidraw.py, loaded lazily by _engine()


def _load_engine():
    """Import engine/excalidraw.py, translating a missing Playwright install into a friendly `Loi`."""
    try:
        import excalidraw
    except ModuleNotFoundError as e:
        if (e.name or '').split('.')[0] != 'playwright':
            raise
        raise Loi(f'✗ Playwright is not installed for {sys.executable}. Install it with one command:\n'
                  f'    {INSTALL}\n  Then run `ve.py --check` to confirm.')
    return excalidraw


def _engine():
    """Load engine/excalidraw.py on first use and cache it on this module."""
    global X
    if X is None:
        X = _load_engine()
    return X


def _khong_chay(e):
    """Chromium is installed but exits at launch (e.g. macOS MachPortRendezvousServer sandbox error)."""
    ly_do = next((l.strip() for l in str(e).splitlines() if 'Permission denied' in l or 'Operation not permitted' in l),
                 str(e).splitlines()[0][:200])
    raise Loi(f'✗ The browser is installed but could not start: {ly_do[:220]}\n'
              f'  A sandbox that forbids the browser\'s system calls causes this; rendering needs to run outside it.')


def _launch(p):
    """Start Playwright's Chromium; fall back to system Chrome or Edge if Chromium is missing."""
    try:
        return p.chromium.launch()
    except Exception as e:
        if "Executable doesn't exist" not in str(e) and 'playwright install' not in str(e):
            _khong_chay(e)
    for kenh in ('chrome', 'msedge'):
        try:
            b = p.chromium.launch(channel=kenh)
            print(f'  • Playwright has no Chromium, so this run uses the installed {kenh}', file=sys.stderr)
            return b
        except Exception:
            continue
    raise Loi(f'✗ No browser to render with: Playwright has no Chromium, and no Chrome or Edge starts. Install it with:\n'
              f'    {sys.executable} -m playwright install chromium')


_BUNDLE_ROUTE_PATHS = frozenset({
    '/.cache/exca.bundle.js',
    '/.cache/ve.bundle.js',
    '/ve_cli/_bundles/exca.bundle.js',
    '/ve_cli/_bundles/ve.bundle.js',
})

_ALLOWED_WEB_PREFIXES: tuple[str, ...] = (
    '/assets/',
    '/dist/',
    '/node_modules/@excalidraw/',
)


def _phuc_vu(pg, *, bundle_dir=None):
    """Serve allowlisted repo web assets (Excalidraw bundle, fonts, tokens) via route interception.

    Intercepts ALL requests (`**/*`):
      - Allows inline `data:` URLs (`route.continue_()`).
      - Aborts ALL non-`http://ve.local/` origins (`route.abort('blockedbyclient')`) to block SSRF.
      - Serves ONLY resolved bundle routes and `_ALLOWED_WEB_PREFIXES` under `ROOT`,
        reading every file via `ve_fs_guard.open_readonly_nofollow()` after confinement verification.
    """
    goc = ROOT.resolve()
    if bundle_dir is not None:
        eff_bundle_dir = pathlib.Path(bundle_dir).expanduser().resolve()
    else:
        eff_bundle_dir = None
        try:
            eng = _engine()
            if hasattr(eng, 'resolve_bundle_dir'):
                eff_bundle_dir = pathlib.Path(eng.resolve_bundle_dir()).expanduser().resolve()
        except Exception:
            eff_bundle_dir = None
        if eff_bundle_dir is None:
            env_dir = os.environ.get('VE_BUNDLE_DIR', '').strip()
            eff_bundle_dir = pathlib.Path(env_dir).expanduser().resolve() if env_dir else (goc / '.cache').resolve()

    bundle_route_paths = set(_BUNDLE_ROUTE_PATHS)
    try:
        rel_b = eff_bundle_dir.relative_to(goc).as_posix().strip('/')
        if rel_b and rel_b != '.':
            bundle_route_paths.add(f'/{rel_b}/ve.bundle.js')
            bundle_route_paths.add(f'/{rel_b}/exca.bundle.js')
    except ValueError:
        pass

    def tra(route):
        url = str(route.request.url or '')
        if url.lower().startswith('data:'):
            route.continue_()
            return
        if not url.startswith(GOC_WEB + '/'):
            route.abort('blockedbyclient')
            return

        raw_path = unquote(urlparse(url).path)
        if '\x00' in raw_path or '\\' in raw_path:
            route.fulfill(status=404, body='')
            return
        parts: list[str] = []
        for seg in raw_path.split('/'):
            if seg in ('', '.'):
                continue
            if seg == '..':
                route.fulfill(status=404, body='')
                return
            parts.append(seg)
        norm_path = '/' + '/'.join(parts)

        if norm_path in bundle_route_paths and parts:
            fname = parts[-1]
            body = None
            try:
                safe_cand = _fsg.resolve_confined_path(
                    fname, base_dir=eff_bundle_dir, root_dir=eff_bundle_dir, label='bundle'
                )
                body = _fsg.open_readonly_nofollow(safe_cand)
            except (ValueError, OSError):
                body = None
            if body is None:
                try:
                    safe_root_b = _fsg.resolve_confined_path(
                        norm_path.lstrip('/'), base_dir=goc, root_dir=goc, label='bundle'
                    )
                    body = _fsg.open_readonly_nofollow(safe_root_b)
                except (ValueError, OSError):
                    body = None
            if body is not None:
                route.fulfill(body=body, content_type='text/javascript')
                return
            route.fulfill(status=404, body='')
            return

        if not any(norm_path.startswith(pfx) for pfx in _ALLOWED_WEB_PREFIXES):
            route.fulfill(status=404, body='')
            return

        try:
            safe_f = _fsg.resolve_confined_path(
                norm_path.lstrip('/'), base_dir=goc, root_dir=goc, label='web asset'
            )
            body = _fsg.open_readonly_nofollow(safe_f)
        except (ValueError, OSError):
            route.fulfill(status=404, body='')
            return

        kieu = mimetypes.guess_type(safe_f.name)[0] or 'application/octet-stream'
        if safe_f.suffix in ('.js', '.mjs'):
            kieu = 'text/javascript'
        route.fulfill(body=body, content_type=kieu)

    pg.route('**/*', tra)
    return tra


# ───────────────────────── browser JS & HTML templates ─────────────────────────
_JS_RENDER_BODY = """const F = window.__FF.Nunito, M = window.__FF.Cascadia;
    const skGroups = {}, skCustom = {};
    for (const e of sk) {
      if (e.type === 'text') e.fontFamily = e._mono ? M : F;
      if (e.label) e.label.fontFamily = F;
      if (e.id && e.groupIds && e.groupIds.length) skGroups[e.id] = e.groupIds;
      if (e.id && e.customData) skCustom[e.id] = e.customData;
      delete e._mono;
    }
    const convEls = window.__conv(sk, {regenerateIds: false});
    for (const e of convEls) {
      if ((!e.groupIds || !e.groupIds.length) && e.id && skGroups[e.id]) e.groupIds = [...skGroups[e.id]];
      if (!e.customData && e.id && skCustom[e.id]) e.customData = Object.assign({}, skCustom[e.id]);
      if (!e.customData && e.containerId && skCustom[e.containerId]) e.customData = Object.assign({}, skCustom[e.containerId]);
    }
    const base = {angle: 0, groupIds: [], frameId: null, boundElements: null, link: null, locked: false,
                  isDeleted: false, version: 1, fillStyle: 'solid', strokeStyle: 'solid', opacity: 100,
                  backgroundColor: 'transparent', roundness: null};
    const rawUnder = [], rawOver = [];
    raw.forEach((r, i) => {
      const isUnder = Boolean(r.under || r._under);
      const rc = Object.assign({}, r);
      delete rc._k; delete rc.under; delete rc._under;
      const o = Object.assign({}, base, rc, {id: '_ic_' + i});
      if (o.type === 'text') { o.fontFamily = o._mono ? M : F; }
      delete o._mono;
      if (o.type === 'line' || o.type === 'arrow') {
        o.lastCommittedPoint = null;
        o.startArrowhead = o.startArrowhead === undefined ? null : o.startArrowhead;
        o.endArrowhead = o.type === 'arrow' ? (o.endArrowhead === undefined ? 'arrow' : o.endArrowhead) : null;
      }
      (isUnder ? rawUnder : rawOver).push(o);
    });
    const els = rawUnder.concat(convEls, rawOver);
    els.forEach((e, i) => { e.seed = 1000 + i * 37; e.versionNonce = 1; e.updated = 1; });
    const hasFiles = files && Object.keys(files).length > 0;
    const svg = await window.__toSvg({elements: els, appState: {exportBackground: false, exportPadding: 16}, files: hasFiles ? files : null, skipInliningFonts: true});
    if (svg && svg.children) {
      const byId = new Map(els.map(e => [e.id, e]));
      const ordered = [];
      for (const e of els) {
        if (e.isDeleted) continue;
        if (e.type === 'text' && e.containerId) continue;
        ordered.push(e);
        if (Array.isArray(e.boundElements)) {
          for (const be of e.boundElements) {
            if (be.type === 'text') {
              const te = byId.get(be.id);
              if (te && !te.isDeleted) ordered.push(te);
            }
          }
        }
      }
      const visual = Array.from(svg.children).filter(c => !['metadata', 'defs', 'style', 'mask', 'title', 'desc'].includes((c.tagName || '').toLowerCase()));
      if (ordered.length === visual.length) {
        for (let i = 0; i < ordered.length; i++) {
          const cd = ordered[i].customData;
          if (!cd) continue;
          const isTxt = ordered[i].type === 'text';
          if (cd.veId && !visual[i].getAttribute('data-ve-id')) visual[i].setAttribute('data-ve-id', String(cd.veId));
          if (!isTxt) {
            if (cd.veElev) visual[i].setAttribute('data-ve-elev', String(cd.veElev));
            if (cd.veSurf) visual[i].setAttribute('data-ve-surf', String(cd.veSurf));
            if (cd.veGlow) visual[i].setAttribute('data-ve-glow', String(cd.veGlow));
          } else {
            if (cd.veFw) visual[i].setAttribute('data-ve-fw', String(cd.veFw));
            if (cd.veTab) visual[i].setAttribute('data-ve-tab', '1');
            if (cd.veHalo) visual[i].setAttribute('data-ve-halo', '1');
          }
        }
      }
    }
    return {els, svg: svg.outerHTML};"""

JS_INIT_RENDERER = f"""async () => {{
  await document.fonts.load("400 16px Nunito", 'Ăâề đư 100');
  await document.fonts.ready;
  window.__ve_render = async (sk, raw, files) => {{
    {_JS_RENDER_BODY}
  }};
  return true;
}}"""

JS = f"""async ([sk, raw, files]) => {{
  if (window.__ve_render) return await window.__ve_render(sk, raw, files);
  await document.fonts.load("400 16px Nunito", 'Ăâề đư 100'); await document.fonts.ready;
  {_JS_RENDER_BODY}
}}"""

XEM_SHELL = """<!doctype html><html data-theme="light"><meta charset="utf-8">
<link rel="stylesheet" href="/dist/assets/tokens.css"><link rel="stylesheet" href="/assets/fonts/fonts.css">
<style id="ve-pal"></style>
<style id="ve-layout">body{margin:0;background:var(--bg)}#fig{width:666px;margin:16px;padding:16px;background:var(--paper);
border:1px solid var(--line);border-radius:12px}#fig svg{display:block;width:100%;height:auto;margin:0 auto}</style>
<div id="fig"></div></html>"""

XEM = """<!doctype html><html data-theme="light"><meta charset="utf-8">
<link rel="stylesheet" href="/dist/assets/tokens.css"><link rel="stylesheet" href="/assets/fonts/fonts.css">
<style>body{margin:0;background:var(--bg)}#k{width:%dpx;margin:16px;padding:16px;background:var(--paper);
border:1px solid var(--line);border-radius:12px}#k svg{display:block;width:100%%;height:auto;max-width:%dpx;margin:0 auto}</style>
<div id="k">%s</div></html>"""

XEM_FRAMELESS = """<!doctype html><html data-theme="light"><meta charset="utf-8">
<link rel="stylesheet" href="/dist/assets/tokens.css"><link rel="stylesheet" href="/assets/fonts/fonts.css">
<style>body{margin:0;background:%s}#k{width:%dpx;margin:0;padding:12px;background:%s;
border:none;border-radius:0}#k svg{display:block;width:100%%;height:auto;max-width:%dpx;margin:0 auto}</style>
<div id="k">%s</div></html>"""


def _canvas_bg_css(canvas_bg: str | None) -> str:
    """Return tokenized CSS background pattern snippet for `canvasBg` (`plain`/`dot-grid`/`grid`/`blueprint`)."""
    bg = str(canvas_bg or 'plain').strip().lower()
    if bg == 'dot-grid':
        return 'background-image:radial-gradient(var(--grid) 1.3px,transparent 1.3px);background-size:20px 20px;'
    if bg == 'grid':
        return ('background-image:linear-gradient(var(--grid) 1px,transparent 1px),'
                'linear-gradient(90deg,var(--grid) 1px,transparent 1px);'
                'background-size:24px 24px;background-position:12px 12px;')
    if bg == 'blueprint':
        return ('background-image:linear-gradient(var(--grid) 1px,transparent 1px),'
                'linear-gradient(90deg,var(--grid) 1px,transparent 1px),'
                'linear-gradient(var(--line) 1px,transparent 1px),'
                'linear-gradient(90deg,var(--line) 1px,transparent 1px);'
                'background-size:16px 16px,16px 16px,80px 80px,80px 80px;'
                'background-position:8px 8px;')
    return ''


def _canvas_bg_svg_layer(canvas_bg: str | None) -> str:
    """Return a tokenized SVG `<defs>` + background `<rect>` for standalone SVG `canvasBg` patterns."""
    bg = str(canvas_bg or 'plain').strip().lower()
    if bg == 'dot-grid':
        return (
            '<defs><pattern id="ve-cbg" width="20" height="20" patternUnits="userSpaceOnUse">'
            '<circle cx="2" cy="2" r="1.2" fill="var(--grid)"/></pattern></defs>'
            '<rect width="100%" height="100%" fill="var(--paper)"/>'
            '<rect width="100%" height="100%" fill="url(#ve-cbg)"/>'
        )
    if bg == 'grid':
        return (
            '<defs><pattern id="ve-cbg" width="24" height="24" patternUnits="userSpaceOnUse">'
            '<path d="M 24 0 L 0 0 0 24" fill="none" stroke="var(--grid)" stroke-width="1"/></pattern></defs>'
            '<rect width="100%" height="100%" fill="var(--paper)"/>'
            '<rect width="100%" height="100%" fill="url(#ve-cbg)"/>'
        )
    if bg == 'blueprint':
        return (
            '<defs>'
            '<pattern id="ve-cbg-s" width="16" height="16" patternUnits="userSpaceOnUse">'
            '<path d="M 16 0 L 0 0 0 16" fill="none" stroke="var(--grid)" stroke-width="0.8"/></pattern>'
            '<pattern id="ve-cbg" width="80" height="80" patternUnits="userSpaceOnUse">'
            '<rect width="80" height="80" fill="url(#ve-cbg-s)"/>'
            '<path d="M 80 0 L 0 0 0 80" fill="none" stroke="var(--line)" stroke-width="1.1"/></pattern>'
            '</defs>'
            '<rect width="100%" height="100%" fill="var(--paper)"/>'
            '<rect width="100%" height="100%" fill="url(#ve-cbg)"/>'
        )
    return ''


# ───────────────────────── SVG post-processing ─────────────────────────
def embed_standalone_tokens(svg, pal=None, *, ctx: RenderContext | None = None):
    """Inline light + dark CSS custom properties scoped to `svg[data-ve-fig]` so standalone SVGs
    switch themes cleanly under both `@media (prefers-color-scheme: dark)` and `[data-theme="dark"]`
    without polluting the host page's `:root`."""
    active_pal = pal if pal is not None else (ctx.palette if ctx is not None else default_palette())
    active_cbg = ctx.canvas_bg if ctx is not None else 'plain'

    def _vars(idx):
        parts = [f'--{k}:{v[idx]}' for k, v in T.TOKENS.items()]
        parts += [f'--{k}:{v[idx]}' for k, v in T.UI_TOKENS.items() if k in ('pre-bg', 'pre-fg', 'lit-dark', 'lit-light', 'line-strong', 'grid', 'bg')]
        parts += [f'--{k}:{v[idx]}' for k, v in T.FILL_TOKENS.items()]
        return ';'.join(parts)

    light_vars = _vars(0)
    dark_vars = _vars(1)
    css = (f'svg[data-ve-fig]{{{light_vars}}}'
           f'@media (prefers-color-scheme:dark){{svg[data-ve-fig]{{{dark_vars}}}}}'
           f'[data-theme="light"] svg[data-ve-fig],svg[data-ve-fig][data-theme="light"]{{{light_vars}}}'
           f'[data-theme="dark"] svg[data-ve-fig],svg[data-ve-fig][data-theme="dark"]{{{dark_vars}}}')
    pal_css = VS.palette_css(active_pal, scoped_svg=True)
    if pal_css:
        css += pal_css
    cbg_layer = _canvas_bg_svg_layer(active_cbg)

    def _inject(m):
        tag = m.group(1)
        if 'data-ve-fig' not in tag:
            tag = tag[:-1] + ' data-ve-fig="1">'
        return f'{tag}<style>{css}</style>{cbg_layer}'

    return re.sub(r'(<svg\b[^>]*>)', _inject, svg, count=1)


_MASK_RE = re.compile(r'(<mask id="[^"]*">).*?</mask>', re.S)
_RECT_RE = re.compile(r'<rect\b([^>]*)>(?:</rect>)?')


def mask_rects_to_paths(svg):
    """Redraw the rects of each arrow mask as one even-odd path: the visible area minus vertically padded label holes.

    A hole painted `--pre-bg` is not black: a tenth of the arrow still showed behind its label.
    """
    def rects_to_path(m):
        area, holes = [], []
        for attrs in _RECT_RE.findall(m.group(0)):
            a = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            x, y, w, h = (float(a.get(k, 0)) for k in ('x', 'y', 'width', 'height'))
            if a.get('fill') == 'var(--pre-bg)':
                holes.append(f'M{x:g} {y - 2:g}h{w:g}v{h + 4:g}h{-w:g}Z')
            else:
                area.append(f'M{x:g} {y:g}h{w:g}v{h:g}h{-w:g}Z')
        if not area:
            return m.group(0)
        return f'{m.group(1)}<path d="{" ".join(area + holes)}" fill-rule="evenodd" fill="var(--pre-fg)"></path></mask>'
    return _MASK_RE.sub(rects_to_path, svg)


_TEXT_G_RE = re.compile(r'<g((?: [\w-]+="[^"]*")*?) transform="translate\(([-\d.e]+) ([-\d.e]+)\) rotate\(0 [^)]*\)"'
                        r'((?: [\w-]+="[^"]*")*)>((?:<text\b[^>]*>.*?</text>)+)</g>', re.S)
_CODE_G_RE = re.compile(
    r'<g\b([^>]*?)transform="translate\(([-\d.e]+) ([-\d.e]+)\) rotate\(0 ([-\d.e]+) ([-\d.e]+)\)"([^>]*)>'
    r'(?=<path\b([^>]*fill="var\(--pre-bg\)"[^>]*)>)'
)
_OPACITY_ATTR_RE = re.compile(r'\b(?:fill-|stroke-)?opacity="([-\d.e]+)"', re.I)


def code_bg_rects(svg):
    """Bake unrotated text-group translates into text x/y and place an inset `--pre-bg` <rect> under each code block."""
    def text_abs(m):
        tx, ty = float(m.group(2)), float(m.group(3))

        def move(t):
            t = re.sub(r'(<text\b[^>]*?\s)x="([-\d.e]+)"', lambda k: f'{k.group(1)}x="{float(k.group(2)) + tx:g}"', t, count=1)
            return re.sub(r'(<text\b[^>]*?\s)y="([-\d.e]+)"', lambda k: f'{k.group(1)}y="{float(k.group(2)) + ty:g}"', t, count=1)
        return f'<g{m.group(1)}{m.group(4)}>' + re.sub(r'<text\b[^>]*>', lambda k: move(k.group(0)), m.group(5)) + '</g>'

    def rect(m):
        g_attrs = m.group(1) + ' ' + m.group(6)
        p_attrs = m.group(7)
        if 'stroke-linecap="round"' not in g_attrs:
            return m.group(0)
        for om in _OPACITY_ATTR_RE.finditer(g_attrs + ' ' + p_attrs):
            try:
                if float(om.group(1)) < 1.0:
                    return m.group(0)
            except ValueError:
                pass
        x, y, w, h = float(m.group(2)), float(m.group(3)), 2 * float(m.group(4)), 2 * float(m.group(5))
        if w <= 16 or h <= 16:
            return m.group(0)
        return (f'<rect x="{x + 8:g}" y="{y + 8:g}" width="{w - 16:g}" height="{h - 16:g}" rx="8" '
                f'fill="var(--pre-bg)"></rect>' + m.group(0))
    return _CODE_G_RE.sub(rect, _TEXT_G_RE.sub(text_abs, svg))


_HAND_TEXT_RE = re.compile(r'(<text\b[^>]*font-family="\'Patrick Hand\'[^>]*>)([^<]*[\d¹²³][^<]*)(</text>)')
_RUN_RE = re.compile(r'(&#?\w+;)|([\d¹²³]+)|([^&\d¹²³]+|&)')
DIGIT_FONT = 'font-family="Nunito" font-weight="600" font-size="0.92em"'


def digits_to_tspans(svg):
    """Draw digits and superscripts ¹ ² ³ in Nunito 600 inside Patrick Hand text elements."""
    def split(m):
        runs = []
        for ent, dig, rest in _RUN_RE.findall(m.group(2)):
            runs.append(f'<tspan {DIGIT_FONT}>{dig}</tspan>' if dig else f'<tspan>{ent or rest}</tspan>')
        return m.group(1) + ''.join(runs) + m.group(3)
    return _HAND_TEXT_RE.sub(split, svg)


def _swap_svg_attr_hex(svg, old_hex, replacement):
    """Replace a sentinel/literal hex only inside SVG tags/attributes, never inside <text>/<title>/<desc> content."""
    skip = T._text_spans(svg) if hasattr(T, '_text_spans') else []
    rx = re.compile(re.escape(old_hex), re.I)

    def repl(m):
        s, e = m.start(), m.end()
        if any(a <= s and e <= b for a, b in skip):
            return m.group(0)
        return replacement
    return rx.sub(repl, svg)


def _swap_exca_sentinels(els):
    """Replace sentinel hexes only in color fields of Excalidraw elements, preserving any user text containing those hexes."""
    out = []
    for e in els:
        ne = dict(e)
        for k in ('strokeColor', 'backgroundColor'):
            v = ne.get(k)
            if isinstance(v, str):
                if v.lower() == CANH_NEN.lower():
                    ne[k] = MAU['ink']
                elif v.lower() == CANH_CHU.lower():
                    ne[k] = '#DCE6F5'
        out.append(ne)
    return out


# ───────────────────────── multi-figure HTML page & viewer ─────────────────────────
def _font_css():
    """fonts.css with every font inlined, so the page stays one self-contained file."""
    d = ROOT / 'assets' / 'fonts'
    css = (d / 'fonts.css').read_text(encoding='utf-8')
    return re.sub(r'url\(([^)]+\.woff2)\)', lambda m: 'url(data:font/woff2;base64,'
                  + base64.b64encode((d / m.group(1)).read_bytes()).decode() + ')', css)


_SAFE_LANG_RE = re.compile(r'^[A-Za-z0-9_-]{1,24}$')

TRANG = """<!doctype html><html lang="%(lang)s"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">%(csp)s<title>%(title)s</title>
<style>%(tokens)s%(palette)s
%(fonts)s
body{margin:0;background:var(--bg);color:var(--ink);font-family:Nunito,system-ui,sans-serif;line-height:1.5}
main{max-width:%(col)dpx;margin:0 auto;padding:32px 16px}
h1{font-size:26px;margin:0 0 6px}
.lead{color:var(--muted);margin:0 0 8px}
figure{margin:24px 0 0;padding:16px;background:var(--paper);border:1px solid var(--line);border-radius:12px;break-inside:avoid}
figure svg{display:block;width:100%%;height:auto;margin:0 auto}
figcaption{margin-top:10px;font-size:15px;color:var(--muted)}
figcaption b{color:var(--ink)}
@media print{body{background:var(--card)}main{padding:0;max-width:none}}
</style></head><body><main>
%(head)s%(figs)s
</main></body></html>"""


_ELEV_FILTER_PARAMS = {
    '1': ('0', '2.5', '2.8', '0.12'),
    '2': ('0', '5', '4.8', '0.16'),
    '3': ('0', '8', '7.5', '0.20'),
}
_SAFE_TOK_RE = re.compile(r'^[a-z0-9-]+$')


def _apply_v7_svg_fx(svg: str, ctx: RenderContext | None = None) -> str:
    """Apply tokenized v7 SVG elevation `<filter>`, surface `<linearGradient>`/`glass`, glow, text halo, and font-weight."""
    fp = (ctx.font_preset if ctx is not None else 'auto') or 'auto'
    has_attrs = any(
        k in svg for k in ('data-ve-elev=', 'data-ve-surf=', 'data-ve-glow=', 'data-ve-fw=', 'data-ve-tab=', 'data-ve-halo=')
    )
    if not has_attrs and fp not in ('editorial', 'mono-tech'):
        return svg
    import xml.etree.ElementTree as ET
    SVG_NS = 'http://www.w3.org/2000/svg'
    ET.register_namespace('', SVG_NS)
    ET.register_namespace('xlink', 'http://www.w3.org/1999/xlink')
    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        return svg

    def _tag(local: str) -> str:
        return f'{{{SVG_NS}}}{local}'

    def _local(el) -> str:
        t = el.tag
        return t.split('}', 1)[1] if '}' in t else t

    used_elevs: set[str] = set()
    used_glows: set[str] = set()
    used_grads: set[str] = set()
    shape_tags = {'path', 'rect', 'ellipse', 'circle', 'polygon'}

    for el in root.iter():
        elev = el.attrib.pop('data-ve-elev', None)
        surf = el.attrib.pop('data-ve-surf', None)
        glow = el.attrib.pop('data-ve-glow', None)
        fw = el.attrib.pop('data-ve-fw', None)
        tab = el.attrib.pop('data-ve-tab', None)
        halo = el.attrib.pop('data-ve-halo', None)

        if glow and _SAFE_TOK_RE.match(glow):
            used_glows.add(glow)
            el.set('filter', f'url(#ve-glow-{glow})')
        elif elev in _ELEV_FILTER_PARAMS:
            used_elevs.add(elev)
            el.set('filter', f'url(#ve-elev-{elev})')

        if surf == 'glass':
            for sub in el.iter():
                if _local(sub) in shape_tags:
                    fv = (sub.get('fill') or '').strip()
                    if fv and fv not in ('none', 'transparent'):
                        sub.set('fill-opacity', '0.82')
        elif isinstance(surf, str) and surf.startswith('gradient:'):
            tok = surf.split(':', 1)[1]
            if _SAFE_TOK_RE.match(tok):
                target_fill = f'var(--fill-{tok})'
                matched = False
                for sub in el.iter():
                    if _local(sub) in shape_tags and (sub.get('fill') or '').strip() == target_fill:
                        sub.set('fill', f'url(#ve-grad-{tok})')
                        matched = True
                if matched:
                    used_grads.add(tok)

        if halo:
            for sub in el.iter():
                if _local(sub) == 'text':
                    sub.attrib.update({'stroke': 'var(--paper)', 'stroke-width': '5', 'stroke-linejoin': 'round',
                                       'paint-order': 'stroke'})
        if fw:
            for sub in el.iter():
                if _local(sub) == 'text':
                    sub.set('font-weight', fw)
                    if fp == 'editorial' and fw == '700':
                        sub.set('letter-spacing', '-0.015em')
        if tab == '1':
            for sub in el.iter():
                if _local(sub) == 'text':
                    st = sub.get('style') or ''
                    if 'tabular-nums' not in st:
                        sep = ';' if (st and not st.rstrip().endswith(';')) else ''
                        sub.set('style', f'{st}{sep}font-variant-numeric:tabular-nums')

    if fp == 'mono-tech':
        for sub in root.iter():
            if _local(sub) == 'text':
                ff = sub.get('font-family') or ''
                if 'Nunito' in ff and 'IBM Plex Mono' not in ff:
                    sub.set('font-family', "'IBM Plex Mono', monospace")
    elif fp == 'editorial':
        for sub in root.iter():
            if _local(sub) == 'text' and sub.get('font-weight') == '700' and not sub.get('letter-spacing'):
                sub.set('letter-spacing', '-0.015em')

    if used_elevs or used_glows or used_grads:
        defs_el = None
        for child in list(root):
            if _local(child) == 'defs':
                defs_el = child
                break
        if defs_el is None:
            defs_el = ET.Element(_tag('defs'))
            root.insert(0, defs_el)
        for ev in sorted(used_elevs):
            dx, dy, sd, op = _ELEV_FILTER_PARAMS[ev]
            flt = ET.SubElement(defs_el, _tag('filter'), {
                'id': f've-elev-{ev}', 'x': '-20%', 'y': '-20%', 'width': '144%', 'height': '152%',
            })
            ET.SubElement(flt, _tag('feDropShadow'), {
                'dx': dx, 'dy': dy, 'stdDeviation': sd,
                'flood-color': 'var(--pre-bg)', 'flood-opacity': op,
            })
        for gk in sorted(used_glows):
            flt = ET.SubElement(defs_el, _tag('filter'), {
                'id': f've-glow-{gk}', 'x': '-32%', 'y': '-32%', 'width': '164%', 'height': '164%',
            })
            ET.SubElement(flt, _tag('feDropShadow'), {
                'dx': '0', 'dy': '0', 'stdDeviation': '6.5',
                'flood-color': f'var(--{gk})', 'flood-opacity': '0.48',
            })
        for tok in sorted(used_grads):
            lg = ET.SubElement(defs_el, _tag('linearGradient'), {
                'id': f've-grad-{tok}', 'x1': '0%', 'y1': '0%', 'x2': '22%', 'y2': '100%',
            })
            if tok == 'soft':
                ET.SubElement(lg, _tag('stop'), {'offset': '0%', 'stop-color': 'var(--paper)'})
                ET.SubElement(lg, _tag('stop'), {'offset': '100%', 'stop-color': 'var(--fill-soft)'})
            else:
                ET.SubElement(lg, _tag('stop'), {'offset': '0%', 'stop-color': 'var(--fill-soft)'})
                ET.SubElement(lg, _tag('stop'), {'offset': '46%', 'stop-color': f'var(--fill-{tok})'})
                ET.SubElement(lg, _tag('stop'), {'offset': '100%', 'stop-color': f'var(--fill-{tok})'})

    return ET.tostring(root, encoding='unicode')


_SVG_FLOAT_RE = re.compile(r'(-?\d+\.\d{3,})')
_SVG_PATH_D_RE = re.compile(r'\bd="([^"]+)"')
_SVG_INTERTAG_WS_RE = re.compile(r'>\s+<')
# the hatching of a shape: an unfilled path of many strokes, written just before the outline
_SVG_HATCH_RE = re.compile(r'(<path d=")((?:M[^"M]*){9,})("[^>]* fill="none" ?/><path\b)')


def _minify_svg_safe(svg: str) -> str:
    """Lossless SVG compaction preserving all visual geometry, text content, tokens, and sanitizer compliance."""
    if not svg:
        return svg
    def _compact_path_d(m):
        d = m.group(1)
        d = _SVG_FLOAT_RE.sub(lambda nm: f'{float(nm.group(1)):.2f}'.rstrip('0').rstrip('.'), d)
        d = re.sub(r'\s*,\s*', ',', d)
        d = re.sub(r'[ \t\r\n]+', ' ', d).strip()
        d = re.sub(r'\.0+(?=[ ,A-Za-z]|$)', '', d)
        return f'd="{d}"'
    out = _SVG_PATH_D_RE.sub(_compact_path_d, svg)
    out = out.replace(' stroke-opacity="1"', '').replace(' fill-opacity="1"', '')
    out = _SVG_INTERTAG_WS_RE.sub('><', out)
    tenth = lambda n: f'{round(float(n[0]), 1) + 0:g}'
    return _SVG_HATCH_RE.sub(lambda m: m[1] + re.sub(r'-?\d+\.\d+', tenth, m[2]) + m[3], out)


def _inject_svg_max_width(svg: str, w: float) -> str:
    if not svg:
        return ''
    m_svg = re.match(r'^<svg\b([^>]*)(/?)>', svg)
    if not m_svg:
        return svg
    attrs, self_close = m_svg.group(1), m_svg.group(2)
    if re.search(r'\bstyle="', attrs):
        attrs = re.sub(
            r'\bstyle="([^"]*)"',
            lambda mm: f'style="max-width:{w:.0f}px;{mm.group(1)}"',
            attrs,
            count=1,
        )
    else:
        attrs = f' style="max-width:{w:.0f}px"{attrs}'
    return f'<svg{attrs}{self_close}>' + svg[m_svg.end():]


def trang(hinh, out, title, caption, lang, pal=None, *, ctx: RenderContext | None = None):
    """One self-contained HTML page holding every rendered figure, sanitized & with prefixed SVG IDs."""
    active_pal = pal if pal is not None else (ctx.palette if ctx is not None else default_palette())
    cot_val = ctx.cot if ctx is not None else COT
    pal_css = VS.palette_css(active_pal)
    raw_lang = str(lang or 'vi').strip()
    safe_lang = _html.escape(raw_lang if _SAFE_LANG_RE.fullmatch(raw_lang) else 'vi', quote=True)
    figs = []
    for n, (ten, svg, w, cap) in enumerate(hinh, 1):
        svg_safe = _svgsan.sanitize_svg_for_html(str(svg or ''))
        svg_prefixed = _svgsan.prefix_svg_ids(svg_safe, f'h{n}-') if svg_safe else ''
        svg_styled = _inject_svg_max_width(svg_prefixed, float(w)) if svg_prefixed else ''
        nhan = f'<b>{"Hình" if safe_lang == "vi" else "Figure"} {n}.</b> ' + _html.escape(str(cap), quote=True) if cap else ''
        figs.append(
            f'<figure id="{_html.escape(str(ten), quote=True)}">{svg_styled}'
            + (f'<figcaption>{nhan}</figcaption>' if nhan else '')
            + '</figure>'
        )
    head = (
        (f'<h1>{_html.escape(str(title), quote=True)}</h1>\n' if title else '')
        + (f'<p class="lead">{_html.escape(str(caption), quote=True)}</p>\n' if caption else '')
    )
    return TRANG % {'lang': safe_lang, 'csp': _svgsan.HTML_CSP_META_NOSCRIPT,
                    'title': _html.escape(str(title or out.stem), quote=True), 'col': cot_val + 66,
                    'tokens': (ROOT / 'dist' / 'assets' / 'tokens.css').read_text(encoding='utf-8'),
                    'palette': ('\n' + pal_css) if pal_css else '',
                    'fonts': _font_css(), 'head': head, 'figs': '\n'.join(figs)}


def mo(paths):
    """Open files in the system viewer: `open` on macOS, `xdg-open` on Linux, default app on Windows."""
    for f in paths:
        if sys.platform == 'darwin':
            subprocess.run(['open', str(f)], check=False)
        elif os.name == 'nt':
            os.startfile(str(f))
        else:
            subprocess.run(['xdg-open', str(f)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ───────────────────────── environment check ─────────────────────────
def _resolve_check_bundles(eng=None):
    """Return `(using_prebuilt, slim_bundle, full_bundle)` for `ve.py --check`.

    Treats an existing `ve.bundle.js` under explicit `VE_BUNDLE_DIR` or packaged
    `ve_cli/_bundles` as prebuilt so `ve --check` passes without Node.js.
    """
    env_raw = os.environ.get('VE_BUNDLE_DIR', '').strip()
    env_dir = pathlib.Path(env_raw).expanduser().resolve() if env_raw else None

    if eng is not None:
        if hasattr(eng, '_active_bundle_paths'):
            _bdir, full_b, slim_b = eng._active_bundle_paths()
        elif hasattr(eng, 'resolve_bundle_dir'):
            bdir = pathlib.Path(eng.resolve_bundle_dir())
            slim_b = bdir / 've.bundle.js'
            full_b = bdir / 'exca.bundle.js'
        else:
            slim_b = pathlib.Path(getattr(eng, 'VE_BUNDLE', ROOT / '.cache' / 've.bundle.js'))
            full_b = pathlib.Path(getattr(eng, 'BUNDLE', ROOT / '.cache' / 'exca.bundle.js'))
        is_pkg_fn = getattr(eng, '_is_packaged_bundle', None)
        if callable(is_pkg_fn):
            is_pkg = bool(is_pkg_fn(slim_b) and slim_b.is_file())
        else:
            is_pkg = slim_b.parent.name == '_bundles' and slim_b.parent.parent.name == 've_cli' and slim_b.is_file()
        is_env = False
        if env_dir is not None and slim_b.is_file():
            try:
                is_env = slim_b.resolve().parent == env_dir
            except OSError:
                is_env = False
        return (is_pkg or is_env), slim_b, full_b

    if env_dir is not None:
        slim_b = env_dir / 've.bundle.js'
        full_b = env_dir / 'exca.bundle.js'
        return slim_b.is_file(), slim_b, full_b

    pkg_dir = None
    try:
        import ve_cli as _ve_cli
        resolver = getattr(_ve_cli, 'resolve_packaged_bundle_dir', None)
        if callable(resolver):
            pkg_dir = resolver()
    except Exception:
        pkg_dir = None
    if pkg_dir is not None and (pathlib.Path(pkg_dir) / 've.bundle.js').is_file():
        pdir = pathlib.Path(pkg_dir).resolve()
        return True, pdir / 've.bundle.js', pdir / 'exca.bundle.js'
    direct_pkg = ROOT / 've_cli' / '_bundles'
    if (direct_pkg / 've.bundle.js').is_file():
        return True, direct_pkg / 've.bundle.js', direct_pkg / 'exca.bundle.js'
    return False, ROOT / '.cache' / 've.bundle.js', ROOT / '.cache' / 'exca.bundle.js'


def kiem_tra(*, engine_fn=None):
    """`ve.py --check`: verify Python, Node, fonts/tokens, Playwright, bundle freshness, and Chromium."""
    tot = True

    def dong(ok, msg, fix=''):
        nonlocal tot
        tot = tot and ok
        print(('✓ ' if ok else '✗ ') + msg + (f'\n    fix: {fix}' if fix and not ok else ''))

    dong(sys.version_info >= (3, 11), f'Python {sys.version.split()[0]} at {sys.executable} (3.11+)',
         'install Python 3.11 or newer')

    pw_ver = None
    eng = None
    try:
        from importlib.metadata import version
        import playwright  # noqa: F401
        pw_ver = version('playwright')
        eng = (engine_fn or _engine)()
    except ImportError:
        pw_ver = None

    using_packaged, slim_bundle, full_bundle = _resolve_check_bundles(eng)

    node_ok, node_ver = False, 'not found'
    try:
        nr = subprocess.run(['node', '--version'], capture_output=True, text=True, timeout=5)
        if nr.returncode == 0:
            node_ver = nr.stdout.strip()
            m_nv = re.match(r'^v?(\d+)\.(\d+)', node_ver)
            if m_nv:
                node_ok = (int(m_nv.group(1)), int(m_nv.group(2))) >= (20, 11)
    except OSError:
        pass
    if node_ok:
        dong(True, f'Node.js {node_ver} (>= 20.11)')
    elif using_packaged:
        dong(True, f'Node.js {node_ver} (optional: prebuilt bundle in {slim_bundle.parent})')
    else:
        dong(False, f'Node.js {node_ver} (>= 20.11)', 'install Node.js 20.11 or newer')

    for f, ten in ((ROOT / 'assets' / 'fonts' / 'fonts.css', 'fonts'), (ROOT / 'dist' / 'assets' / 'tokens.css', 'color tokens')):
        dong(f.exists(), f'{ten}: {f}', 'these ship with the repo: clone it again or `git checkout -- .`')

    if pw_ver is None:
        dong(slim_bundle.exists(), f'Excalidraw slim bundle: {slim_bundle}',
             'build it once with `npm install && npm run bundle`')
        dong(False, 'Playwright is not installed for this Python', INSTALL)
        return 1

    dong(True, f'Playwright {pw_ver}')
    ve_fresh = not eng._bundle_stale(slim_bundle)
    if not slim_bundle.exists():
        dong(False, f'Excalidraw slim bundle missing: {slim_bundle}', 'build it once with `npm install && npm run bundle`')
    else:
        dong(ve_fresh, f'Excalidraw slim bundle (fresh): {slim_bundle}' if ve_fresh else f'Excalidraw slim bundle is stale: {slim_bundle}',
             'rebuild with `npm run bundle`')
    if full_bundle.exists():
        dong(True, f'Excalidraw full bundle: {full_bundle}')
    elif using_packaged:
        print(f'• Excalidraw full bundle not bundled (slim-only wheel; ve uses {slim_bundle.name})')
    else:
        dong(False, f'Excalidraw full bundle: {full_bundle}',
             'build it once with `npm install && npm run bundle`')
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            _launch(p).close()
        dong(True, 'a browser starts (Playwright Chromium, else the installed Chrome or Edge)')
    except Loi as e:
        msg = str(e)
        if 'could not start' in msg or 'sandbox' in msg.lower():
            clean = msg[2:] if msg.startswith('✗ ') else msg
            lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
            first = lines[0] if lines else 'The browser is installed but could not start'
            hint = lines[1] if len(lines) > 1 else 'run rendering outside the restricted sandbox'
            dong(False, first, hint)
        else:
            dong(False, 'no browser: Playwright has no Chromium and no Chrome or Edge is installed',
                 f'{sys.executable} -m playwright install chromium')
    except Exception as e:
        dong(False, f'Chromium does not start: {str(e)[:200]}',
             f'{sys.executable} -m playwright install --with-deps chromium   (Linux: needs sudo for system libraries)')
    print('ready: render with `ve.py <spec.json>`' if tot else 'not ready: run the fix lines above, then `ve.py --check` again')
    return 0 if tot else 1


def _resolve_animate_mode(cli_animate, spec_dict=None):
    """Resolve effective CSS animation mode (`'flow'|'pulse'|'steps'|None`) from CLI or spec."""
    raw = cli_animate
    if raw is None and isinstance(spec_dict, dict):
        raw = spec_dict.get('animate')
    if raw is None or raw is False:
        return None
    if raw is True:
        return 'flow'
    if isinstance(raw, str):
        mv = raw.strip().lower()
        if mv in ('flow', 'pulse', 'steps', 'packets'):
            return mv
    chet(f"--animate '{raw}' is not valid. Use: flow pulse steps packets")


# ───────────────────────── single-figure render `ve()` ─────────────────────────
def ve(pg, base, ten, els, ra, strat=None, nguon=None, them_nhac=(), *,
       preview_pg=None, strict=False, precomputed=None, json_records=None,
       ctx: RenderContext | None = None, engine_fn=None, animate=None, stream=None):
    """Render one compiled figure to `.excalidraw`, `.svg`, and (unless `svg_only`) light/dark PNGs."""
    active = ctx if ctx is not None else RenderContext()
    anim_mode = _resolve_animate_mode(animate)
    if precomputed is not None:
        sk, raw, hinh, lint_arrows, goc = precomputed
    else:
        sk, raw, hinh, lint_arrows, goc = dung(els, ctx=active)
    files = _tach_files(sk)
    sk0 = copy.deepcopy(sk)
    if preview_pg is not None:
        r = pg.evaluate("async ([sk, raw, files]) => window.__ve_render ? window.__ve_render(sk, raw, files) : null",
                        [sk, raw, files])
        if r is None:
            r = pg.evaluate(JS, [sk, raw, files])
    else:
        r = pg.evaluate(JS, [sk, raw, files])
    svg = re.sub(r'<style.*?</style>', '', r['svg'], flags=re.S)
    vb = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
    w, h = (max(float(vb.group(1)), 1.0), max(float(vb.group(2)), 1.0)) if vb else (1.0, 1.0)
    svg = re.sub(r'<svg\b[^>]*>', f'<svg viewBox="0 0 {w:g} {h:g}" xmlns="http://www.w3.org/2000/svg" class="dg">', svg, count=1)
    if active.is_sketch:
        svg = svg.replace('font-family="Nunito,', "font-family=\"'Patrick Hand', Nunito,")
    else:
        svg = svg.replace('font-family="Nunito,', 'font-family="Nunito, system-ui,')
    svg = re.sub(r'font-family="Cascadia[^"]*"', "font-family=\"'IBM Plex Mono', monospace\"", svg)
    svg = _swap_svg_attr_hex(svg, CANH_NEN, 'var(--pre-bg)')
    svg = _swap_svg_attr_hex(svg, CANH_CHU, 'var(--pre-fg)')
    for k, hx in LIT.items():
        svg = _swap_svg_attr_hex(svg, hx, f'var(--{k})')
    eng = (engine_fn or _engine)()
    svg = eng._fix_mask_luminance(T.tokenize(svg))
    svg = code_bg_rects(mask_rects_to_paths(svg))
    if active.is_sketch:
        svg = digits_to_tspans(svg)
    svg = _apply_v7_svg_fx(svg, active)
    svg = _minify_svg_safe(svg)
    static_svg = svg
    el_meta = _vc.extract_element_meta(sk0, raw)
    if el_meta:
        import ve_explorer as _vexp
        svg = _vexp.inject_svg_interactivity(svg, el_meta)
    if anim_mode:
        import ve_story as _vstory
        svg = _vstory.animate_svg(svg, mode=anim_mode)
    sot = T.audit(svg)
    svg_out = embed_standalone_tokens(svg, pal=active.palette, ctx=active) if active.standalone_svg else svg
    arrow_id_map = {idx: item[4].get('_el_id') for idx, item in enumerate(lint_arrows)}
    exca_els = _swap_exca_sentinels(VCONN.attach_excalidraw_editability(r['els'], hinh, lint_arrows, arrow_id_map))
    exca_els = VS.remap_exca_palette(exca_els, active.palette)
    view_bg = (active.palette.get('tokens') or {}).get('paper', ('#ffffff',))[0]
    exca_path = ra / f'{ten}.excalidraw'
    svg_path = ra / f'{ten}.svg'
    exca_path.write_text(json.dumps(
        {'type': 'excalidraw', 'version': 2, 'source': 'drawing-excalidraw-figures', 'elements': exca_els,
         'appState': {'viewBackgroundColor': view_bg, 'gridSize': None}, 'files': files},
        ensure_ascii=False, indent=1), encoding='utf-8')
    svg_path.write_text(svg_out, encoding='utf-8')
    pal_css = VS.palette_css(active.palette)
    cot_val = active.cot
    do = None
    if preview_pg is not None:
        vp = preview_pg.viewport_size
        if not vp or vp.get('width') != cot_val + 66:
            preview_pg.set_viewport_size({'width': cot_val + 66, 'height': 400})
        cbg_css = _canvas_bg_css(active.canvas_bg) if not active.transparent_png else ''
        if active.transparent_png or active.frameless_png:
            bg_val = 'transparent' if active.transparent_png else 'var(--paper)'
            layout_css = (f'body{{margin:0;background:{bg_val}}}#fig{{width:{cot_val}px;margin:0;padding:12px;'
                          f'background:{bg_val};{cbg_css}border:none;border-radius:0}}'
                          f'#fig svg{{display:block;width:100%;height:auto;max-width:{int(w)}px;margin:0 auto}}')
        else:
            layout_css = (f'body{{margin:0;background:var(--bg)}}#fig{{width:{cot_val}px;margin:16px;padding:16px;'
                          f'background:var(--paper);{cbg_css}border:1px solid var(--line);border-radius:12px}}'
                          f'#fig svg{{display:block;width:100%;height:auto;max-width:{int(w)}px;margin:0 auto}}')
        do = preview_pg.evaluate("""async ([svg, palCss, layoutCss]) => {
          document.getElementById('ve-pal').textContent = palCss;
          document.getElementById('ve-layout').textContent = layoutCss;
          const fig = document.getElementById('fig');
          fig.innerHTML = svg;
          document.documentElement.dataset.theme = 'light';
          await document.fonts.ready;
          void fig.offsetHeight;
          await new Promise(r => requestAnimationFrame(r));
          const s = fig.querySelector('svg'), k = s.getBoundingClientRect(), bad = [];
          const vbW = (s.viewBox && s.viewBox.baseVal && s.viewBox.baseVal.width) || k.width || 1;
          const ty = k.width / vbW; let nho = Infinity, nhoTxt = '';
          for (const t of s.querySelectorAll('text')) { const r = t.getBoundingClientRect();
            const fs = parseFloat(t.getAttribute('font-size') || 20) * ty;
            if (fs < nho) { nho = fs; nhoTxt = t.textContent.slice(0, 24); }
            if (r.left < k.left - 1 || r.right > k.right + 1) bad.push(t.textContent.slice(0, 30)); }
          return {nho: nho === Infinity ? 99 : Math.round(nho * 10) / 10, nhoTxt, bad};
        }""", [static_svg, pal_css, layout_css])
        if not active.svg_only:
            preview_pg.locator('#fig').screenshot(path=str(ra / f'{ten}-light.png'), omit_background=active.transparent_png)
            preview_pg.evaluate("""async () => {
              document.documentElement.dataset.theme = 'dark';
              void document.getElementById('fig').offsetHeight;
              await new Promise(r => requestAnimationFrame(r));
            }""")
            preview_pg.locator('#fig').screenshot(path=str(ra / f'{ten}-dark.png'), omit_background=active.transparent_png)
    else:
        if active.transparent_png or active.frameless_png:
            bg_val = 'transparent' if active.transparent_png else 'var(--paper)'
            xem_html = XEM_FRAMELESS % (bg_val, cot_val, bg_val, int(w), '')
        else:
            xem_html = XEM % (cot_val, int(w), '')
        if pal_css:
            xem_html = xem_html.replace('<style>', f'<style id="ve-pal">{pal_css}</style><style>', 1)
        pg.route('**/__xem.html*', lambda rt: rt.fulfill(body=xem_html, content_type='text/html'))
        try:
            pg.set_viewport_size({'width': cot_val + 66, 'height': 400})
            pg.goto(f'{base}/__xem.html?{ten}')
            pg.evaluate("s => { document.getElementById('k').innerHTML = s }", static_svg)
            pg.evaluate("""async () => {
              await Promise.all([
                document.fonts.load("16px 'Patrick Hand'"),
                document.fonts.load("15px 'IBM Plex Mono'"),
                document.fonts.load("500 15px 'IBM Plex Mono'"),
                document.fonts.load('400 16px Nunito', 'Ăâề đư'),
                document.fonts.load('600 16px Nunito', '0123456789'),
                document.fonts.load('700 16px Nunito', 'Header Title')
              ]);
              await document.fonts.ready;
              await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            }""")
            do = pg.evaluate(DO)
            if not active.svg_only:
                pg.locator('#k').screenshot(path=str(ra / f'{ten}-light.png'), omit_background=active.transparent_png)
                pg.evaluate("""async () => {
                  document.documentElement.dataset.theme = 'dark';
                  await document.fonts.ready;
                  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                }""")
                pg.locator('#k').screenshot(path=str(ra / f'{ten}-dark.png'), omit_background=active.transparent_png)
        finally:
            pg.unroute('**/__xem.html*')
    cung, nhac = soat(r['els'], hinh, lint_arrows, goc, sk0, strat, spec_raw=els, ctx=active)
    cung += [f'text “{b}” overflows the figure frame' for b in do['bad']]
    ty = min(cot_val / w, 1.0)
    loi_chu, nhac_chu = co_chu(do['nho'], do['nhoTxt'], w)
    cung += loi_chu
    nhac += nhac_chu
    if sot:
        cung.append(f'non-token colors left: {sorted(sot)}')
    nhac += kich_thuoc(r['els'], w, h, cot_val, max_w=active.max_w, max_h=active.max_h, ctx=active)
    if nguon:
        nhac += so_voi_nguon(r['els'], *nguon)
    elif strat in ('incident', 'vulnerability'):
        nhac.append(f"strategy '{strat}': numbers here are claims about a real event; pass the article with "
                    f"--source (or \"source\" in the spec) so the tool lists any number the article does not contain")
    nhac = list(them_nhac) + nhac
    is_ok = (not cung and not nhac) if strict else (not cung)
    if json_records is not None:
        outputs = {'svg': str(svg_path), 'excalidraw': str(exca_path)}
        if not active.svg_only:
            outputs['lightPng'] = str(ra / f'{ten}-light.png')
            outputs['darkPng'] = str(ra / f'{ten}-dark.png')
        json_records.append({
            'name': ten,
            'ok': is_ok,
            'dryRun': False,
            'elements': len(r['els']),
            'width': round(w, 1),
            'height': round(h, 1),
            'scale': round(ty, 2),
            'smallestText': do['nho'],
            'palette': (active.palette or {}).get('name', 'default'),
            'style': active.style,
            'errors': cung,
            'warnings': nhac,
            'outputs': outputs,
        })
    else:
        out_stream = stream if stream is not None else sys.stdout
        print(f"{'✗' if not is_ok else '✓'} {ten}: {len(r['els'])} elements · {w:.0f}×{h:.0f} · scale {ty:.2f}× · smallest text {do['nho']}px", file=out_stream)
        for c in cung:
            print('  ✗', c, file=out_stream)
        for c in nhac:
            print('  •', c, file=out_stream)
        if active.svg_only:
            print(f'  → SVG: {svg_path}', file=out_stream)
        else:
            print(f'  → LOOK: {ra / (ten + "-light.png")}', file=out_stream)
            print(f'          {ra / (ten + "-dark.png")}', file=out_stream)
    return is_ok, svg, w


# ───────────────────────── pre-flight, dry-run, watch, batch `chay()` ─────────────────────────
def _resolve_spec_palette(spec, src, cli_pal):
    if cli_pal is not None:
        return cli_pal
    pv = spec.get('palette')
    if not pv:
        return default_palette()
    if isinstance(pv, str) and pv not in VS.PALETTES and not pathlib.Path(pv).is_file():
        rel = src.parent / pv
        if rel.is_file():
            pv = str(rel)
    return VS.load_palette(pv, chet)


def _validate_spec_with_libs(spec, ve_mod, *, strict_keys=False, base_dir=None, libs=None):
    """Call `VS.validate_spec`, forwarding `libs` when non-empty and supported."""
    if libs:
        try:
            return VS.validate_spec(spec, ve_mod, strict_keys=strict_keys, base_dir=base_dir, libs=libs)
        except TypeError as exc:
            if 'libs' not in str(exc):
                raise
    return VS.validate_spec(spec, ve_mod, strict_keys=strict_keys, base_dir=base_dir)


def _prepare_spec(src, co, cli_col, cli_pal, lang, strict, *,
                  scale: float = 1.0, svg_only: bool = False, libs=None,
                  base_ctx: RenderContext | None = None, schema_mod=None,
                  preloaded_spec: dict | None = None, compile_spec: bool = True):
    """Single-pass JSON parse + schema validation + `nap` + `dung` completely without Chromium."""
    schema_warns = []
    ve_mod = schema_mod if schema_mod is not None else _vc
    try:
        if preloaded_spec is not None:
            spec = copy.deepcopy(preloaded_spec)
        else:
            try:
                spec = _vc._load_spec_path(src, json_err_prefix='not valid JSON: ')
            except OSError as e:
                chet(f'failed to read {src.name}: {e}')
        if not isinstance(spec, dict) or not ('elements' in spec or 'extends' in spec):
            chet('not a spec: it has no "elements" (a *.labels.json file goes to --lang, not to the renderer)')
        eff_libs = list(libs) if libs is not None else (list(base_ctx.libs) if base_ctx else [])
        schema_errs, schema_warns = _validate_spec_with_libs(
            spec, ve_mod, strict_keys=strict, base_dir=src.parent, libs=eff_libs
        )
        if schema_errs:
            return {'ok': False, 'src': src, 'errors': schema_errs, 'warnings': schema_warns}
        strat = spec.get('strategy')
        if strat is not None and strat not in STRATEGIES:
            chet(f"strategy '{strat}' is not known. Use one of: {' '.join(STRATEGIES)} (references/strategies.md)")
        job_ctx = RenderContext.from_spec(
            spec, cli_flags=co, cli_col=cli_col, cli_pal=cli_pal,
            scale=scale, svg_only=svg_only, libs=libs, base_dir=src.parent, base_ctx=base_ctx,
        )
        nguon = None
        f_nguon = co.get('--source') or (str(src.parent / spec['source']) if spec.get('source') else None)
        if f_nguon:
            fp = pathlib.Path(f_nguon)
            if not fp.is_file():
                chet(f'source file not found: {f_nguon}')
            nguon = (fp.read_text(encoding='utf-8', errors='replace'), fp.name)
        els, cap = nap(src, preloaded=spec), spec.get('caption')
        them_nhac = list(schema_warns)
        bang = None
        if lang:
            bang = _load_labels(src, lang)
            els, cap, thieu, dai = dich(src, lang, els, cap, bang=bang)
            chua = _chua_dich(bang, lang)
            if dai:
                them_nhac.append(
                    f"{len(dai)} translations are 30%+ wider than the label they replace, and the layout is shared "
                    f"with the original: shorten them or give the shape more room: "
                    + ', '.join(f'“{v[:24]}”' for _, v in dai[:4]) + (' …' if len(dai) > 4 else ''))
            if thieu:
                them_nhac.append(
                    f"{len(thieu)} labels have no translation in {file_nhan(src, lang).name}, kept as written: "
                    + ', '.join(f'“{t[:20]}”' for t in thieu[:5]) + (' …' if len(thieu) > 5 else ''))
            if chua:
                them_nhac.append(
                    f"{len(chua)} labels in {file_nhan(src, lang).name} still have untranslated Vietnamese text: "
                    + ', '.join(f'“{t[:24]}”' for t in chua[:4]) + (' …' if len(chua) > 4 else ''))
        precomputed = dung(els, ctx=job_ctx) if compile_spec else None
        return {
            'ok': True, 'src': src, 'spec': spec, 'els': els, 'cap': cap, 'labels': bang,
            'ctx': job_ctx, 'strat': strat, 'nguon': nguon, 'them_nhac': them_nhac,
            'precomputed': precomputed, 'errors': [], 'warnings': schema_warns,
        }
    except Loi as e:
        msg = str(e)[2:] if str(e).startswith('✗ ') else str(e)
        return {'ok': False, 'src': src, 'errors': [msg], 'warnings': schema_warns}
    except OSError as e:
        return {'ok': False, 'src': src, 'errors': [f'failed to read file: {e}'], 'warnings': schema_warns}


def _dry_run_job(job, ten, strict, json_records, *, stream=None):
    """Run static pure-Python lint on a pre-flight job without launching Chromium."""
    out_stream = stream if stream is not None else sys.stdout
    if not job['ok']:
        errs, warns = job['errors'], job['warnings']
        if json_records is not None:
            json_records.append({
                'spec': str(job['src']), 'name': ten, 'ok': False, 'dryRun': True,
                'elements': 0, 'errors': errs, 'warnings': warns, 'outputs': {},
            })
        else:
            for e in errs:
                print(f'✗ {ten}: {e}', file=out_stream)
            for w in warns:
                print(f'  • {w}', file=out_stream)
        return False
    job_ctx = job['ctx']
    sk, raw, hinh, lint_arrows, goc = job['precomputed']
    conv = _synth_conv(sk, raw)
    cung, nhac = soat(conv, hinh, lint_arrows, goc, sk, job['strat'], spec_raw=job['els'], ctx=job_ctx)
    loi_co, nhac_co = soat_kich_thuoc(conv, job_ctx)
    cung += loi_co
    nhac += nhac_co
    if job['nguon']:
        nhac += so_voi_nguon(conv, *job['nguon'])
    nhac = list(job['them_nhac']) + nhac
    is_ok = (not cung and not nhac) if strict else (not cung)
    if json_records is not None:
        json_records.append({
            'spec': str(job['src']), 'name': ten, 'ok': is_ok, 'dryRun': True,
            'elements': len(sk) + len(raw),
            'palette': job_ctx.palette.get('name', 'default'),
            'style': job_ctx.style,
            'errors': cung, 'warnings': nhac, 'outputs': {},
        })
    else:
        said = '✓', 'validated'
        if not is_ok:
            said = '✗', 'not valid' if cung else 'only reminders, which --strict counts as errors'
        print(f"{said[0]} {ten}: {len(sk) + len(raw)} elements · {said[1]} (dry-run)", file=out_stream)
        for c in cung:
            print('  ✗', c, file=out_stream)
        for c in nhac:
            print('  •', c, file=out_stream)
    return is_ok


def _watch_deps(src, lang=None, seen=None, cli_palette=None):
    """Collect all files that affect `src`: itself, its `extends` chain, `source`, custom palette, and labels file."""
    if seen is None:
        seen = set()
    p = pathlib.Path(src).resolve()
    if p in seen:
        return seen
    seen.add(p)
    if lang:
        seen.add(file_nhan(p, lang).resolve())
    if isinstance(cli_palette, (str, pathlib.Path)):
        cp_str = str(cli_palette).strip()
        if cp_str and cp_str not in VS.PALETTES:
            cp = pathlib.Path(cp_str)
            if cp.is_file():
                seen.add(cp.resolve())
    try:
        if p.suffix.lower() in ('.yaml', '.yml', '.ve'):
            import ve_dsl as _vdsl
            spec = _vdsl.load_spec_file(p)
        else:
            spec = json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        return seen
    if isinstance(spec, dict):
        ext_val = spec.get('extends')
        if isinstance(ext_val, str) and ext_val.strip():
            _watch_deps(p.parent / ext_val.strip(), lang=None, seen=seen)
        src_val = spec.get('source')
        if isinstance(src_val, str) and src_val.strip():
            seen.add((p.parent / src_val.strip()).resolve())
        pv = spec.get('palette')
        if isinstance(pv, str) and pv.strip() and pv.strip() not in VS.PALETTES:
            pp = pathlib.Path(pv.strip())
            if not pp.is_file():
                pp = p.parent / pv.strip()
            if pp.is_file():
                seen.add(pp.resolve())
    return seen


def _mtimes(paths):
    out = {}
    for p in paths:
        try:
            st = p.stat()
            out[p] = (st.st_mtime_ns, st.st_size)
        except OSError:
            out[p] = (0, 0)
    return out


def _init_browser_pages(bctx, base, eng, loi, *, cot: int = COT):
    """Initialize persistent `exca_pg` (loads active bundle page once) and `preview_pg` (loads XEM_SHELL + 4 fonts once)."""
    if hasattr(eng, '_active_bundle_paths'):
        bdir, _full_b, slim_b = eng._active_bundle_paths()
    else:
        slim_b = pathlib.Path(getattr(eng, 'VE_BUNDLE', ROOT / '.cache' / 've.bundle.js'))
        bdir = slim_b.parent
    tra = _phuc_vu(bctx, bundle_dir=bdir)
    bctx.route(base + '/**', tra)
    exca_pg = bctx.new_page()
    exca_pg.on('pageerror', lambda e: loi.append(str(e)))
    bundle_name = 've.bundle.js' if slim_b.is_file() else 'exca.bundle.js'
    if hasattr(eng, '_make_bundle_page'):
        ve_html = eng._make_bundle_page(bundle_name, bundle_dir=bdir)
    else:
        ve_html = eng.VE_PAGE if slim_b.is_file() else eng.PAGE
    exca_pg.route('**/__ve.html', lambda r: r.fulfill(body=ve_html, content_type='text/html'))
    exca_pg.goto(base + '/__ve.html', wait_until='commit')      # goes on loading while the preview page is set up

    preview_pg = bctx.new_page()
    preview_pg.on('pageerror', lambda e: loi.append(str(e)))
    preview_pg.route('**/__xem_shell.html', lambda r: r.fulfill(body=XEM_SHELL, content_type='text/html'))
    preview_pg.set_viewport_size({'width': cot + 66, 'height': 400})
    preview_pg.goto(base + '/__xem_shell.html')
    preview_pg.evaluate("""async () => {
      await Promise.all([
        document.fonts.load("16px 'Patrick Hand'"),
        document.fonts.load("15px 'IBM Plex Mono'"),
        document.fonts.load("500 15px 'IBM Plex Mono'"),
        document.fonts.load('400 16px Nunito', 'Ăâề đư'),
        document.fonts.load('600 16px Nunito', '0123456789'),
        document.fonts.load('700 16px Nunito', 'Header Title')
      ]);
      await document.fonts.ready;
      return true;
    }""")
    exca_pg.wait_for_function('window.__ready === true', timeout=90000)
    exca_pg.evaluate(JS_INIT_RENDERER)
    return exca_pg, preview_pg


def _run_post_render_visual_audit(
    light_png: str | pathlib.Path | None,
    dark_png: str | pathlib.Path | None,
    *,
    svg_only: bool,
    strict: bool,
    json_record: dict | None,
    stream,
) -> bool:
    """Run pixel-level Visual QA audit on rendered Light/Dark PNGs.

    Attaches `visualAudit` to `json_record` when present (or prints a concise summary to `stream`).
    Returns False only when `strict=True` and the visual audit reports blocking issues.
    """
    if (
        svg_only
        or not light_png
        or not dark_png
        or not pathlib.Path(light_png).is_file()
        or not pathlib.Path(dark_png).is_file()
    ):
        if json_record is None:
            print('  • visual QA skipped: PNG outputs not available (--svg-only)', file=stream)
        return True

    import ve_visual_qa as _vvqa

    try:
        vqa = _vvqa.audit_diagram_pair(light_png, dark_png)
    except (ValueError, OSError) as exc:
        msg = f'visual QA failed: {exc}'
        if json_record is not None:
            json_record.setdefault('warnings', []).append(msg)
        else:
            print(f'  • {msg}', file=stream)
        return not strict

    if json_record is not None:
        json_record['visualAudit'] = vqa
        if strict and not vqa.get('ok'):
            json_record['ok'] = False
            errs_list = json_record.setdefault('errors', [])
            for iss in vqa.get('issues') or ():
                entry = f'visual QA: {iss}'
                if entry not in errs_list:
                    errs_list.append(entry)
    else:
        mark = '✓' if vqa.get('ok') else '✗'
        print(f"  {mark} visual QA: {vqa.get('summary', '')}", file=stream)
        for iss in vqa.get('issues') or ():
            print(f'    ✗ {iss}', file=stream)
        for warn in vqa.get('warnings') or ():
            print(f'    • {warn}', file=stream)

    return not (strict and not vqa.get('ok'))


def _handle_scan_cli(co, scale, svg_only, dry_run, strict, json_mode, engine_fn=None):
    """Handle `ve.py --scan <repo_dir>`."""
    import ve_scanner as _vscan

    repo_dir = co['--scan']
    max_modules = _vscan.DEFAULT_MAX_MODULES
    if co.get('--scan-max-modules') is not None:
        raw_mm = str(co['--scan-max-modules']).strip()
        if not raw_mm.isdigit() or int(raw_mm) < 2:
            chet(f"--scan-max-modules takes an integer >= 2, got '{co['--scan-max-modules']}'")
        max_modules = int(raw_mm)

    include_diagrams = co.get('--scan-diagrams')
    scan_render = bool(co.get('--scan-render'))
    scan_html = bool(co.get('--scan-html'))
    out_raw = co.get('--out')
    if scan_render and not out_raw and not dry_run:
        chet('--scan-render requires --out / -o <dir>')
    if scan_html and not out_raw and not dry_run:
        chet('--scan-html requires --out / -o <dir>')

    try:
        scan_res = _vscan.scan_repository(
            repo_dir,
            max_modules=max_modules,
            include_diagrams=include_diagrams,
        )
    except (ValueError, FileNotFoundError, NotADirectoryError, OSError) as exc:
        chet(str(exc))

    if dry_run or not out_raw:
        if json_mode:
            payload = {
                'ok': True,
                'dryRun': bool(dry_run),
                **scan_res.to_dict(include_specs=True),
            }
            if scan_html:
                payload['scanHtml'] = True
                payload['interactiveHtml'] = None
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(_vscan.format_scan_summary(scan_res))
            if scan_html:
                print('  • interactive HTML explorer enabled (--scan-html)')
            if dry_run:
                print('  → dry-run: no files written')
        return 0

    try:
        pack_res = _vscan.write_scan_pack(
            scan_res,
            out_raw,
            render=scan_render,
            interactive_html=scan_html,
            style=co.get('--style'),
            palette=co.get('--palette'),
            svg_only=svg_only,
            strict=strict,
            scale=scale,
            target=co.get('--target'),
            lang=co.get('--lang') or 'en',
            engine_fn=engine_fn,
        )
    except (Loi, ValueError, OSError) as exc:
        msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
        chet(msg)

    ok_pack = bool(pack_res.get('ok'))
    if json_mode:
        payload = {
            'ok': ok_pack,
            'dryRun': False,
            **scan_res.to_dict(include_specs=True),
            'pack': pack_res,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_vscan.format_scan_summary(scan_res, pack_result=pack_res))
        for e in pack_res.get('errors') or ():
            print(f'  ✗ {e}')
        if co.get('--open') and pack_res.get('interactiveHtml'):
            mo([pathlib.Path(pack_res['interactiveHtml'])])
    return 0 if ok_pack else 1


def _handle_upgrade_dir_cli(co, dry_run, strict, json_mode):
    """Handle `ve.py --upgrade-dir <repo_dir>`."""
    import ve_upgrade as _vupg

    repo_dir = co['--upgrade-dir']
    max_preview = 20
    if co.get('--max-preview') is not None:
        raw_mp = str(co['--max-preview']).strip()
        if not raw_mp.isdigit():
            chet(f"--max-preview takes a non-negative integer, got '{co['--max-preview']}'")
        max_preview = int(raw_mp)

    out_report_dir = None if dry_run else co.get('--out')
    preview_render = bool(co.get('--upgrade-preview')) and not dry_run
    apply_autofix = bool(co.get('--upgrade-fix')) and not dry_run

    try:
        report = _vupg.assess_upgrade_dir(
            repo_dir,
            out_report_dir=out_report_dir,
            preview_render=preview_render,
            apply_autofix=apply_autofix,
            max_preview=max_preview,
        )
    except (_vupg.UpgradeError, FileNotFoundError, ValueError, OSError) as exc:
        chet(str(exc))

    has_group_d = int((report.get('summary') or {}).get('group_d_count', 0)) > 0
    is_ok = not (strict and has_group_d)

    if json_mode:
        payload = {'ok': is_ok, 'dryRun': bool(dry_run), **report}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_vupg.format_upgrade_report_md(report))
        rep_files = report.get('report_files') or {}
        for rk in ('md', 'markdown', 'html', 'json'):
            if rep_files.get(rk):
                lbl = 'markdown' if rk == 'md' else rk
                print(f'  → {lbl}: {rep_files[rk]}')
        if dry_run:
            print('  → dry-run: no report files written')
        elif co.get('--open') and rep_files.get('html'):
            mo([pathlib.Path(rep_files['html'])])
    return 0 if is_ok else 1


def _load_project_config_for_cli(co, specs):
    """Discover or explicitly load `ve.config.json` / `.verc.json` and merge with explicit CLI overrides.

    Returns `(proj_cfg, cfg_dir, merged_cfg)`. Never fails when no config file exists.
    """
    if co.get('--no-config'):
        return {}, None, {}
    if any(co.get(k) for k in ('--explain', '--presets', '--icons', '--daemon-status', '--daemon-start', '--daemon-stop')):
        return {}, None, {}
    if co.get('--check') and not co.get('--sync-md'):
        return {}, None, {}

    import ve_config as _vcfg

    explicit_cfg = co.get('--config')
    cfg_dir: pathlib.Path | None = None
    proj_cfg: dict = {}

    if explicit_cfg is not None:
        try:
            cfg_file = _fsg.validate_no_symlink_path(explicit_cfg, label='config_path')
            proj_cfg = _vcfg.load_project_config(config_path=cfg_file)
            cfg_dir = cfg_file.parent
        except (FileNotFoundError, _vcfg.ConfigError, ValueError, OSError) as exc:
            chet(str(exc))
    else:
        start_dir: pathlib.Path | None = None
        if co.get('--scan'):
            cand = pathlib.Path(str(co['--scan']))
            if cand.exists() and cand.is_dir():
                start_dir = cand
        elif co.get('--upgrade-dir'):
            cand = pathlib.Path(str(co['--upgrade-dir']))
            if cand.exists() and cand.is_dir():
                start_dir = cand
        elif isinstance(co.get('--diff'), list) and co['--diff']:
            cand = pathlib.Path(str(co['--diff'][0])).parent
            if cand.exists() and cand.is_dir():
                start_dir = cand
        elif specs:
            cand = pathlib.Path(str(specs[0])).parent
            if cand.exists() and cand.is_dir():
                start_dir = cand
        if start_dir is None:
            start_dir = pathlib.Path.cwd()

        cfg_file = None
        try:
            cfg_file = _vcfg.find_config_path(start_dir)
        except _vcfg.ConfigError as exc:
            # Surface symlinked/invalid config files loudly; ignore symlinked start_dir in unrelated tests
            if 'config file' in str(exc).lower() or 'config path' in str(exc).lower():
                chet(str(exc))
            cfg_file = None
        if cfg_file is not None:
            try:
                proj_cfg = _vcfg.load_project_config(config_path=cfg_file, root_dir=cfg_file.parent)
                cfg_dir = cfg_file.parent
            except (FileNotFoundError, _vcfg.ConfigError, ValueError, OSError) as exc:
                chet(str(exc))

    if not proj_cfg:
        return {}, None, {}

    cli_overrides: dict = {}
    for flag in (
        '--palette', '--color-mode', '--canvas-bg', '--variant', '--style', '--target', '--scale', '--md-dialect', '--out', '--lang',
        '--standalone-svg', '--transparent', '--frameless', '--audit-visual', '--strict',
    ):
        val = co.get(flag)
        if val is not None:
            cli_overrides[flag] = val
    merged = _vcfg.merge_cli_defaults(proj_cfg, cli_overrides)
    return proj_cfg, cfg_dir, merged


def _handle_standalone_audit_visual_cli(specs, json_mode):
    """Handle standalone `ve.py --audit-visual <light.png> [dark.png]`."""
    import ve_visual_qa as _vvqa

    if not specs or len(specs) > 2 or not all(str(p).lower().endswith('.png') for p in specs):
        chet('--audit-visual standalone mode takes 1 or 2 PNG paths: ve.py --audit-visual <light.png> [dark.png]')
    for p in specs:
        if not pathlib.Path(p).is_file():
            chet(f'PNG file not found: {p}')
    try:
        if len(specs) == 1:
            res = _vvqa.audit_png(specs[0])
            is_ok = bool(res.ok)
        else:
            res = _vvqa.audit_diagram_pair(specs[0], specs[1])
            is_ok = bool(res.get('ok'))
    except (ValueError, OSError) as exc:
        chet(f'visual audit failed: {exc}')

    print(_vvqa.format_visual_audit(res, as_json=json_mode))
    return 0 if is_ok else 1


def _handle_visual_diff_cli(co, specs, json_mode):
    """Handle `ve.py --visual-diff <baseline.png> <current.png>`."""
    import ve_visual_qa as _vvqa

    vdiff_opt = co.get('--visual-diff')
    if isinstance(vdiff_opt, list) and len(vdiff_opt) == 2:
        base_arg, curr_arg = vdiff_opt
    elif vdiff_opt is True and len(specs) == 2:
        base_arg, curr_arg = specs[0], specs[1]
    else:
        chet('--visual-diff requires two PNG file paths: ve.py --visual-diff <baseline.png> <current.png>')

    for p in (base_arg, curr_arg):
        if not pathlib.Path(p).is_file():
            chet(f'PNG file not found: {p}')

    visual_tol = 8
    if co.get('--visual-tol') is not None:
        raw_tol = str(co['--visual-tol']).strip()
        if not raw_tol.isdigit():
            chet(f"--visual-tol takes a non-negative integer, got '{co['--visual-tol']}'")
        visual_tol = int(raw_tol)

    visual_max_diff = 0.5
    if co.get('--visual-max-diff') is not None:
        try:
            visual_max_diff = float(co['--visual-max-diff'])
        except ValueError:
            chet(f"--visual-max-diff takes a non-negative number, got '{co['--visual-max-diff']}'")
        if not math.isfinite(visual_max_diff) or visual_max_diff < 0.0:
            chet(f"--visual-max-diff must be a finite number >= 0, got '{co['--visual-max-diff']}'")

    out_diff_path = None
    if co.get('--out'):
        raw_out = str(co['--out'])
        op = pathlib.Path(raw_out).resolve()
        if op.is_dir() or raw_out.endswith(('/', os.sep)):
            op.mkdir(parents=True, exist_ok=True)
            base_stem = pathlib.Path(base_arg).stem
            curr_stem = pathlib.Path(curr_arg).stem
            out_diff_path = op / f'{base_stem}-vs-{curr_stem}-diff.png'
        else:
            out_diff_path = op
    try:
        res = _vvqa.visual_diff_png(
            base_arg,
            curr_arg,
            out_diff_path=out_diff_path,
            channel_tol=visual_tol,
            max_diff_pct=visual_max_diff,
        )
    except (ValueError, OSError) as exc:
        chet(f'visual diff failed: {exc}')

    print(_vvqa.format_visual_diff(res, as_json=json_mode))
    return 0 if res.passed else 1


def _handle_visual_diff_dir_cli(co, specs, json_mode):
    """Handle `ve.py --visual-diff-dir <baseline_dir> <candidate_dir>`."""
    import ve_visual_qa as _vvqa

    vdir_opt = co.get('--visual-diff-dir')
    if isinstance(vdir_opt, list) and len(vdir_opt) == 2:
        base_arg, cand_arg = vdir_opt
    elif vdir_opt is True and len(specs) == 2:
        base_arg, cand_arg = specs[0], specs[1]
    else:
        chet('--visual-diff-dir requires two directory paths: ve.py --visual-diff-dir <baseline_dir> <candidate_dir>')

    visual_tol = 8
    if co.get('--visual-tol') is not None:
        raw_tol = str(co['--visual-tol']).strip()
        if not raw_tol.isdigit():
            chet(f"--visual-tol takes a non-negative integer, got '{co['--visual-tol']}'")
        visual_tol = int(raw_tol)

    threshold_flag = '--visual-diff-threshold' if co.get('--visual-diff-threshold') is not None else '--visual-max-diff'
    raw_thresh = co.get('--visual-diff-threshold') if co.get('--visual-diff-threshold') is not None else co.get('--visual-max-diff')
    fail_threshold_pct = 0.5
    if raw_thresh is not None:
        try:
            fail_threshold_pct = float(raw_thresh)
        except ValueError:
            chet(f"{threshold_flag} takes a non-negative number, got '{raw_thresh}'")
        if not math.isfinite(fail_threshold_pct) or fail_threshold_pct < 0.0:
            chet(f"{threshold_flag} must be a finite number >= 0, got '{raw_thresh}'")

    out_diff_dir = co.get('--out-diff-dir') or co.get('--out')
    try:
        report = _vvqa.visual_diff_dirs(
            base_arg,
            cand_arg,
            out_diff_dir=out_diff_dir,
            channel_tol=visual_tol,
            fail_threshold_pct=fail_threshold_pct,
        )
    except (ValueError, FileNotFoundError, OSError) as exc:
        chet(f'visual diff dir failed: {exc}')

    print(_vvqa.format_visual_diff_dirs(report, as_json=json_mode))
    return 0 if report.get('ok') else 1


def _render_via_daemon_batch(jobs_targets, co, cli_col, cli_pal, lang, scale, svg_only,
                             strict, json_mode, eff_libs, imported_specs,
                             idle_timeout, sock_path, cli_animate, out_stream=None,
                             diff_result=None, diff_title=None, emit_to_stdout: bool = False,
                             audit_visual: bool = False):
    """Attempt rendering all prepared jobs through the warm Playwright daemon.

    Returns `(handled: bool, exit_code: int)`. If daemon connection fails and `not strict`,
    prints a concise fallback notice to `sys.stderr` and returns `(False, 0)` so caller
    falls back cleanly to direct local Playwright rendering.
    """
    if co.get('--page') and len(jobs_targets) > 1 and pathlib.Path(co['--page']).suffix.lower() == '.pdf':
        print(
            '  • multi-spec --page *.pdf is not supported in --daemon mode; falling back to direct render',
            file=sys.stderr,
        )
        return False, 0

    import ve_daemon as _vd

    # Pre-check inline dict specs and single-spec --page metadata compatibility BEFORE sending RPCs
    for src, _out, _ten, _job in jobs_targets:
        if src in imported_specs:
            sp_inline = imported_specs[src]
            cli_pal_opt = co.get('--palette')
            sp_pal_opt = sp_inline.get('palette') if isinstance(sp_inline, dict) else None
            has_file_pal = (
                (isinstance(cli_pal_opt, str) and bool(cli_pal_opt.strip()) and cli_pal_opt.strip() not in VS.PALETTES)
                or (isinstance(sp_pal_opt, str) and bool(sp_pal_opt.strip()) and sp_pal_opt.strip() not in VS.PALETTES)
            )
            has_inline_unsupported = (
                bool(eff_libs)
                or bool(co.get('--source'))
                or bool(isinstance(sp_inline, dict) and (sp_inline.get('source') or sp_inline.get('extends') or sp_inline.get('libs') or sp_inline.get('lib')))
                or has_file_pal
                or bool(lang)
            )
            if has_inline_unsupported:
                print(
                    '  • inline spec with external file/palette/source/lib/lang options is not supported in --daemon mode; '
                    'falling back to direct render',
                    file=sys.stderr,
                )
                return False, 0

    single_page_title = co.get('--title') if (co.get('--page') and len(jobs_targets) == 1) else None
    single_page_caption = co.get('--caption') if (co.get('--page') and len(jobs_targets) == 1) else None
    if single_page_title is not None or single_page_caption is not None:
        try:
            sig_params = inspect.signature(_vd.render_via_daemon).parameters
        except (TypeError, ValueError):
            sig_params = {}
        accepts_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values())
        supports_title = accepts_kw or ('title' in sig_params)
        supports_caption = accepts_kw or ('caption' in sig_params)
        if (single_page_title is not None and not supports_title) or (single_page_caption is not None and not supports_caption):
            print(
                '  • --page with --title/--caption is not supported by daemon RPC; falling back to direct render',
                file=sys.stderr,
            )
            return False, 0

    stream = out_stream if out_stream is not None else sys.stdout
    json_records = [] if json_mode else None
    all_ok = True
    xem = []
    hinh = []
    last_ctx = None

    for idx, (src, out, ten, job) in enumerate(jobs_targets):
        out.mkdir(parents=True, exist_ok=True)
        job_ctx = job['ctx']
        last_ctx = job_ctx
        eff_anim = _resolve_animate_mode(cli_animate, job.get('spec'))
        if src in imported_specs:
            spec_arg = imported_specs[src]
        elif src.suffix.lower() in ('.yaml', '.yml', '.ve'):
            spec_arg = job['spec']
        else:
            spec_arg = src
        page_opt = None
        if co.get('--page') and len(jobs_targets) == 1:
            page_opt = str(pathlib.Path(co['--page']).resolve())
        eff_daemon_pal = co.get('--palette')
        if eff_daemon_pal is None and isinstance(job_ctx.palette, dict):
            jp_name = job_ctx.palette.get('name')
            if jp_name in VS.PALETTES and jp_name != 'default':
                eff_daemon_pal = jp_name
            elif job_ctx.palette.get('tokens') or job_ctx.palette.get('fills'):
                eff_daemon_pal = {
                    'tokens': {k: list(v) for k, v in (job_ctx.palette.get('tokens') or {}).items()},
                    'fills': {k: list(v) for k, v in (job_ctx.palette.get('fills') or {}).items()},
                }
        daemon_kw = dict(
            out_dir=out,
            name=ten,
            style=co.get('--style') or job_ctx.style,
            palette=eff_daemon_pal,
            scale=scale if (co.get('--scale') is not None or scale != 1.0) else None,
            svg_only=svg_only,
            strict=strict,
            target=co.get('--target') or job_ctx.target,
            col=cli_col,
            lang=lang,
            libs=eff_libs or None,
            standalone=bool(co.get('--standalone-svg') or job_ctx.standalone_svg),
            transparent=bool(co.get('--transparent') or job_ctx.transparent_png),
            frameless=bool(co.get('--frameless') or job_ctx.frameless_png),
            source=co.get('--source'),
            page=page_opt,
            include_svg=bool((co.get('--page') and len(jobs_targets) > 1) or co.get('--interactive')),
            auto_start=True,
            socket_path=sock_path,
            idle_timeout=idle_timeout,
        )
        if eff_anim is not None:
            daemon_kw['animate'] = eff_anim
        if co.get('--aws-check') or getattr(job_ctx, 'aws_check', False):
            daemon_kw['aws_check'] = True
        if page_opt is not None:
            if single_page_title is not None:
                daemon_kw['title'] = single_page_title
            if single_page_caption is not None:
                daemon_kw['caption'] = single_page_caption
        try:
            try:
                resp = _vd.render_via_daemon(spec_arg, **daemon_kw)
            except TypeError as exc:
                err_s = str(exc)
                if ('title' in daemon_kw or 'caption' in daemon_kw) and ('title' in err_s or 'caption' in err_s):
                    print(
                        '  • --page with --title/--caption is not supported by daemon RPC; falling back to direct render',
                        file=sys.stderr,
                    )
                    return False, 0
                if 'animate' in daemon_kw and 'animate' in err_s:
                    daemon_kw.pop('animate', None)
                    resp = _vd.render_via_daemon(spec_arg, **daemon_kw)
                elif 'aws_check' in daemon_kw and 'aws_check' in err_s:
                    daemon_kw.pop('aws_check', None)
                    resp = _vd.render_via_daemon(spec_arg, **daemon_kw)
                else:
                    raise
            if resp.get('code') == 'BUSY':
                raise _vd.DaemonError(str(resp.get('error') or 'Server busy'))
        except (OSError, _vd.DaemonError, TimeoutError) as exc:
            if strict:
                msg = f'warm daemon failed: {exc}'
                if json_records is not None:
                    json_records.append({
                        'spec': str(src), 'name': ten, 'ok': False, 'dryRun': False,
                        'elements': 0, 'errors': [msg], 'warnings': [], 'outputs': {},
                    })
                    print(json.dumps(json_records, ensure_ascii=False, indent=2))
                else:
                    print(f'✗ {ten}: {msg}', file=sys.stderr)
                return True, 1
            if idx == 0:
                print(f'  • warm daemon unavailable ({exc}); falling back to direct render', file=sys.stderr)
                return False, 0
            # Mid-batch failure: still fall back cleanly
            print(f'  • warm daemon failed mid-batch ({exc}); falling back to direct render', file=sys.stderr)
            return False, 0

        errs = list(resp.get('errors') or [])
        if not resp.get('ok') and resp.get('error') and resp['error'] not in errs:
            errs.insert(0, str(resp['error']))
        warns = list(resp.get('warnings') or [])
        outputs = dict(resp.get('outputs') or {})

        # Fallback SVG animation post-process if daemon/mock did not already inject animation CSS
        if eff_anim and outputs.get('svg'):
            svg_p = pathlib.Path(outputs['svg'])
            if svg_p.is_file():
                import ve_story as _vstory
                raw_svg = svg_p.read_text(encoding='utf-8')
                if _vstory.ANIMATE_STYLE_ID not in raw_svg:
                    anim_svg = _vstory.animate_svg(raw_svg, mode=eff_anim)
                    if not job_ctx.standalone_svg:
                        anim_sot = T.audit(anim_svg)
                        if anim_sot:
                            errs.append(f'non-token colors left after animate: {sorted(anim_sot)}')
                    svg_p.write_text(anim_svg, encoding='utf-8')
                    if resp.get('svg'):
                        resp['svg'] = anim_svg
        if eff_anim and resp.get('svg'):
            import ve_story as _vstory
            if _vstory.ANIMATE_STYLE_ID not in resp['svg']:
                resp['svg'] = _vstory.animate_svg(resp['svg'], mode=eff_anim)

        if co.get('--interactive'):
            svg_for_exp = resp.get('svg')
            if not svg_for_exp and outputs.get('svg') and pathlib.Path(outputs['svg']).is_file():
                svg_for_exp = pathlib.Path(outputs['svg']).read_text(encoding='utf-8')
            if svg_for_exp:
                import ve_explorer as _vexp
                sp_d = job.get('spec') if isinstance(job.get('spec'), dict) else {}
                exp_p = _vexp.write_interactive_html(
                    out / f'{ten}-interactive.html',
                    svg_for_exp,
                    title=str(co.get('--title') or sp_d.get('title') or ten),
                    caption=str(job.get('cap') or ''),
                    palette=job_ctx.palette,
                    lang=lang or 'en',
                    root_dir=out,
                )
                outputs['interactiveHtml'] = str(exp_p)
                xem.append(exp_p)

        rec_ok = bool(resp.get('ok')) and not errs and (not strict or not warns)
        all_ok = all_ok and rec_ok
        w_val = float(resp.get('width') or 0)
        h_val = float(resp.get('height') or 0)
        if resp.get('svg') and co.get('--page') and len(jobs_targets) > 1:
            hinh.append((ten, resp['svg'], w_val or 666.0, job.get('cap')))
        if not job_ctx.svg_only:
            if outputs.get('lightPng'):
                xem.append(pathlib.Path(outputs['lightPng']))
            if outputs.get('darkPng'):
                xem.append(pathlib.Path(outputs['darkPng']))

        if json_records is not None:
            rec_out = {
                'spec': str(src),
                'name': ten,
                'ok': rec_ok,
                'dryRun': False,
                'daemon': True,
                'elements': int(resp.get('elements') or 0),
                'width': w_val,
                'height': h_val,
                'scale': resp.get('scale'),
                'smallestText': resp.get('smallestText'),
                'palette': resp.get('palette', (job_ctx.palette or {}).get('name', 'default')),
                'style': resp.get('style', job_ctx.style),
                'errors': errs,
                'warnings': warns,
                'outputs': outputs,
            }
            if diff_result is not None:
                rec_out['diffSummary'] = diff_result.summary.to_dict()
                rec_out['markdown'] = diff_result.summary.format_markdown(diff_title)
            if audit_visual:
                vqa_ok = _run_post_render_visual_audit(
                    outputs.get('lightPng'),
                    outputs.get('darkPng'),
                    svg_only=job_ctx.svg_only,
                    strict=strict,
                    json_record=rec_out,
                    stream=stream,
                )
                all_ok = all_ok and vqa_ok
            json_records.append(rec_out)
        else:
            ms_val = resp.get('elapsed_ms')
            if ms_val is None:
                ms_val = resp.get('render_ms')
            ms_tag = f' ({ms_val}ms daemon)' if ms_val is not None else ' (daemon)'
            print(
                f"{'✗' if not rec_ok else '✓'} {ten}: {int(resp.get('elements') or 0)} elements · "
                f"{w_val:.0f}×{h_val:.0f} · scale {resp.get('scale', 1)}× · "
                f"smallest text {resp.get('smallestText', 0)}px{ms_tag}",
                file=stream,
            )
            for c in errs:
                print('  ✗', c, file=stream)
            for c in warns:
                print('  •', c, file=stream)
            if job_ctx.svg_only and outputs.get('svg'):
                print(f"  → SVG: {outputs['svg']}", file=stream)
            elif outputs.get('lightPng'):
                print(f"  → LOOK: {outputs['lightPng']}", file=stream)
                if outputs.get('darkPng'):
                    print(f"          {outputs['darkPng']}", file=stream)
            if outputs.get('interactiveHtml'):
                print(f"  → EXPLORER: {outputs['interactiveHtml']}", file=stream)
            if diff_result is not None:
                print(f'  • diff: {diff_result.summary.headline()}', file=stream)
            if audit_visual:
                vqa_ok = _run_post_render_visual_audit(
                    outputs.get('lightPng'),
                    outputs.get('darkPng'),
                    svg_only=job_ctx.svg_only,
                    strict=strict,
                    json_record=None,
                    stream=stream,
                )
                all_ok = all_ok and vqa_ok

    if co.get('--page') and len(jobs_targets) > 1 and hinh:
        f = pathlib.Path(co['--page']).resolve()
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.suffix.lower() != '.pdf':
            page_ctx = last_ctx or RenderContext()
            doc = trang(hinh, f, co.get('--title'), co.get('--caption'), lang or 'vi',
                        pal=cli_pal or page_ctx.palette, ctx=page_ctx)
            f.write_text(doc, encoding='utf-8')
            if not json_mode:
                print(f'✓ page with {len(hinh)} figures: {f}', file=stream)
            xem = [f]

    if json_mode:
        print(json.dumps(json_records, ensure_ascii=False, indent=2))
    elif co.get('--open') and xem:
        mo(xem)
    return True, (0 if all_ok else 1)


def _handle_fix_cli(co, specs, cli_col, cli_pal, dry_run, strict, json_mode):
    """Handle `ve.py <spec.json> [...] --fix`."""
    import ve_autofix as _vaf

    if not specs:
        chet('no spec file given for --fix: ve.py <spec.json> --fix')
    for a in specs:
        if not pathlib.Path(a).is_file():
            chet(f'spec file not found: {a}')

    in_place = bool(co.get('--fix-in-place') or co.get('--in-place'))
    out_raw = co.get('--out')
    if in_place and out_raw:
        chet('cannot combine --fix-in-place / --in-place with --out / -o')

    aggressive = bool(co.get('--fix-aggressive'))
    max_rounds = 4
    if co.get('--fix-rounds') is not None:
        if not str(co['--fix-rounds']).isdigit() or int(co['--fix-rounds']) < 1:
            chet(f"--fix-rounds takes a positive integer, got '{co['--fix-rounds']}'")
        max_rounds = int(co['--fix-rounds'])

    has_ctx_override = any(co.get(k) is not None for k in ('--style', '--target', '--col', '--palette'))
    records = []
    all_ok = True

    for a in specs:
        src = pathlib.Path(a).resolve()
        out_target = None
        if not dry_run and not in_place:
            if out_raw:
                op = pathlib.Path(out_raw).resolve()
                if len(specs) > 1 or op.is_dir():
                    op.mkdir(parents=True, exist_ok=True)
                    out_target = op / f'{src.stem}.fixed.json'
                else:
                    out_target = op
            else:
                out_target = src.with_name(f'{src.stem}.fixed.json')

        spec_ctx = None
        if has_ctx_override:
            try:
                sp_loaded = json.loads(src.read_text(encoding='utf-8'))
                if isinstance(sp_loaded, dict):
                    spec_ctx = RenderContext.from_spec(
                        sp_loaded, cli_flags=co, cli_col=cli_col, cli_pal=cli_pal, base_dir=src.parent
                    )
            except Exception:
                spec_ctx = None

        res = _vaf.autofix_file(
            src,
            output=out_target,
            in_place=in_place,
            dry_run=dry_run,
            max_rounds=max_rounds,
            aggressive=aggressive,
            ctx=spec_ctx,
        )
        written = None
        if not dry_run and res.compile_error is None:
            if out_target is not None:
                written = str(out_target)
            elif in_place and res.changed:
                written = str(src)

        load_failed = bool(res.compile_error) or (not res.spec and bool(res.warnings_after))
        item_ok = (not load_failed) and (not strict or not res.warnings_after)
        all_ok = all_ok and item_ok

        rec = {
            'spec': str(src),
            'output': written,
            'dryRun': dry_run,
            'ok': item_ok,
            **_vaf.AutoFixResult.to_dict(res),
        }
        records.append(rec)

        if not json_mode:
            hdr = f'{src.name} (dry-run)' if dry_run else src.name
            print(f'── {hdr} ──')
            print(_vaf.format_fix_report(res))
            if written:
                label = 'updated in place' if in_place else 'wrote'
                print(f'  → {label}: {written}')
            elif dry_run and res.changed:
                print('  → dry-run: no files written')

    if json_mode:
        payload = records[0] if len(records) == 1 else records
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


def _handle_sync_layout_cli(co, specs, dry_run, json_mode):
    """Handle `ve.py <spec.json> --sync-layout <file.excalidraw>`."""
    import ve_sync_layout as _vsync

    if len(specs) != 1:
        chet('--sync-layout requires exactly one spec JSON file: ve.py <spec.json> --sync-layout <file.excalidraw>')
    spec_p = pathlib.Path(specs[0]).resolve()
    exca_p = pathlib.Path(co['--sync-layout']).resolve()
    if not spec_p.is_file():
        chet(f'spec file not found: {specs[0]}')
    if not exca_p.is_file():
        chet(f'excalidraw file not found: {co["--sync-layout"]}')

    in_place = bool(co.get('--in-place') or co.get('--fix-in-place'))
    out_raw = co.get('--out')
    if in_place and out_raw:
        chet('cannot combine --in-place / --fix-in-place with --out / -o')

    out_target = None
    if not dry_run and not in_place:
        if out_raw:
            op = pathlib.Path(out_raw).resolve()
            out_target = (op / f'{spec_p.stem}.synced.json') if op.is_dir() else op
        else:
            out_target = spec_p.with_name(f'{spec_p.stem}.synced.json')

    try:
        res = _vsync.sync_layout_files(
            spec_p,
            exca_p,
            output=out_target,
            in_place=in_place,
            dry_run=dry_run,
            sync_size=not bool(co.get('--no-sync-size')),
            detach_relative=bool(co.get('--detach-relative')),
            pin_dag=not bool(co.get('--no-pin-dag')),
        )
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        chet(f'sync-layout failed: {exc}')

    written = None
    if not dry_run:
        if out_target is not None:
            written = str(out_target)
        elif in_place and res.changed:
            written = str(spec_p)

    if json_mode:
        payload = {
            'ok': True,
            'spec': str(spec_p),
            'excalidraw': str(exca_p),
            'output': written,
            'dryRun': dry_run,
            'changed': res.changed,
            'matched': res.matched,
            'unmatchedSpecIds': list(res.unmatched_spec_ids),
            'skippedDeleted': res.skipped_deleted,
            'changes': [
                {
                    'id': c.item_id,
                    'mode': c.mode,
                    'oldRect': list(c.old_rect),
                    'newRect': list(c.new_rect),
                    'fieldsUpdated': list(c.fields_updated),
                }
                for c in res.changes
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        tag = ' (dry-run)' if dry_run else ''
        print(
            f'✓ sync-layout{tag}: matched {res.matched} item(s) · '
            f'{len(res.changes)} updated'
            + (f' · {len(res.unmatched_spec_ids)} unmatched' if res.unmatched_spec_ids else '')
        )
        for ch in res.changes:
            flds = ', '.join(ch.fields_updated)
            print(f'  • {ch.item_id} ({ch.mode}: {flds}): {ch.old_rect} -> {ch.new_rect}')
        if written:
            label = 'updated in place' if in_place else 'wrote'
            print(f'  → {label}: {written}')
        elif dry_run and res.changed:
            print('  → dry-run: no files written')
    return 0


def _handle_steps_cli(targets_list, imported_specs, co, cli_col, cli_pal, lang, scale,
                      svg_only, dry_run, strict, json_mode, eff_libs, ctx,
                      schema_mod, engine_fn, cli_animate, out_stream=None):
    """Handle `ve.py <spec.json> --steps` (dry-run planning or single-session batch render)."""
    import ve_story as _vstory

    stream = out_stream if out_stream is not None else sys.stdout
    dim_future = bool(co.get('--steps-dim'))
    html_deck = not bool(co.get('--no-steps-html'))
    standalone = bool(co.get('--standalone-svg'))
    pptx_enabled = bool(co.get('--steps-pptx'))
    pptx_theme = str(co.get('--pptx-theme') or 'light').strip().lower()
    pptx_aspect = str(co.get('--pptx-aspect') or '16:9').strip()
    apng_enabled = bool(co.get('--steps-apng'))
    gif_enabled = bool(co.get('--steps-gif'))
    anim_delay = 1200
    if co.get('--anim-delay') is not None:
        raw_ad = str(co['--anim-delay']).strip()
        if not raw_ad.isdigit() or not (10 <= int(raw_ad) <= 60_000):
            chet(f"--anim-delay takes an integer in 10..60000 ms, got '{co['--anim-delay']}'")
        anim_delay = int(raw_ad)
    anim_theme = str(co.get('--anim-theme') or co.get('--pptx-theme') or 'light').strip().lower()
    if pptx_theme not in ('light', 'dark'):
        chet(f"--pptx-theme '{pptx_theme}' is not valid. Use: light dark")
    if anim_theme not in ('light', 'dark'):
        chet(f"--anim-theme '{anim_theme}' is not valid. Use: light dark")
    if pptx_aspect not in ('16:9', '4:3'):
        chet(f"--pptx-aspect '{pptx_aspect}' is not valid. Use: 16:9 4:3")
    if pptx_enabled and svg_only:
        chet('--steps-pptx requires PNG screenshots and cannot be combined with --svg-only / --no-png')
    if (apng_enabled or gif_enabled) and svg_only:
        chet('--steps-apng / --steps-gif require PNG screenshots and cannot be combined with --svg-only / --no-png')
    all_ok = True
    json_records = []
    open_paths = []

    for src, out, ten in targets_list:
        job = _prepare_spec(
            src, co, cli_col, cli_pal, lang, strict,
            scale=scale, svg_only=svg_only, libs=eff_libs,
            base_ctx=ctx, schema_mod=schema_mod,
            preloaded_spec=imported_specs.get(src),
        )
        if not job['ok']:
            all_ok = False
            if json_mode:
                json_records.append({
                    'spec': str(src), 'name': ten, 'ok': False, 'dryRun': dry_run,
                    'errors': job['errors'], 'warnings': job['warnings'], 'steps': [],
                })
            else:
                for err in job['errors']:
                    print(f'✗ {ten}: {err}', file=stream)
                for w in job['warnings']:
                    print(f'  • {w}', file=stream)
            continue

        spec_dict = copy.deepcopy(job['spec'])
        if lang:
            spec_dict['elements'] = copy.deepcopy(job['els'])
            for _k in ('extends', 'remove', 'dimBase'):
                spec_dict.pop(_k, None)
            if job.get('cap') is not None:
                spec_dict['caption'] = job['cap']
            bang = job.get('labels') or {}
            if bang:
                if isinstance(spec_dict.get('title'), str) and spec_dict['title'] in bang:
                    spec_dict['title'] = bang[spec_dict['title']]
                if isinstance(spec_dict.get('steps'), list):
                    for st_item in spec_dict['steps']:
                        if isinstance(st_item, dict):
                            for fk in ('title', 'notes'):
                                if isinstance(st_item.get(fk), str) and st_item[fk] in bang:
                                    st_item[fk] = bang[st_item[fk]]
        job_ctx = job['ctx']
        eff_anim = _resolve_animate_mode(cli_animate, spec_dict)

        if dry_run:
            try:
                step_specs = _vstory.build_step_specs(
                    spec_dict,
                    dim_future=dim_future,
                    ctx=job_ctx,
                    base_dir=src.parent,
                )
            except (Loi, ValueError) as exc:
                msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
                all_ok = False
                if json_mode:
                    json_records.append({
                        'spec': str(src), 'name': ten, 'ok': False, 'dryRun': True,
                        'errors': [msg], 'warnings': [], 'steps': [],
                    })
                else:
                    print(f'✗ {ten}: {msg}', file=stream)
                continue

            step_rows = []
            spec_ok = True
            step_ctx = job_ctx.copy(layout=None)
            for ss in step_specs:
                s_errs, s_warns = _validate_spec_with_libs(
                    ss.spec, schema_mod, strict_keys=strict, base_dir=src.parent, libs=eff_libs
                )
                if not s_errs:
                    try:
                        dung(ss.spec['elements'], ctx=step_ctx)
                    except Loi as exc:
                        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
                        s_errs.append(msg)
                s_ok = (not s_errs and not s_warns) if strict else (not s_errs)
                spec_ok = spec_ok and s_ok
                step_rows.append({
                    'step': ss.step,
                    'total': ss.total,
                    'title': ss.title,
                    'subtitle': ss.subtitle,
                    'show': list(ss.plan.show),
                    'highlight': list(ss.plan.highlight),
                    'dim': list(ss.plan.dim),
                    'bounds': list(ss.bounds),
                    'ok': s_ok,
                    'errors': s_errs,
                    'warnings': s_warns,
                })
            all_ok = all_ok and spec_ok
            rec = {
                'spec': str(src),
                'name': ten,
                'ok': spec_ok,
                'dryRun': True,
                'stepCount': len(step_specs),
                'dimFuture': dim_future,
                'htmlDeck': html_deck,
                'pptx': None,
                'apng': None,
                'gif': None,
                'animate': eff_anim,
                'steps': step_rows,
            }
            if pptx_enabled:
                rec['pptxTheme'] = pptx_theme
                rec['pptxAspect'] = pptx_aspect
            if apng_enabled or gif_enabled:
                rec['animDelayMs'] = anim_delay
                rec['animTheme'] = anim_theme
            json_records.append(rec)
            if not json_mode:
                icon = '✓' if spec_ok else '✗'
                print(f'{icon} {ten}: {len(step_specs)} steps validated (dry-run)', file=stream)
                for row in step_rows:
                    print(f"  Step {row['step']}/{row['total']}: {row['title']} ({len(row['show'])} shown)", file=stream)
                    for e_msg in row['errors']:
                        print(f'    ✗ {e_msg}', file=stream)
                    for w_msg in row['warnings']:
                        print(f'    • {w_msg}', file=stream)
        else:
            try:
                res = _vstory.render_steps(
                    spec_dict,
                    out,
                    name=ten,
                    ctx=job_ctx,
                    dim_future=dim_future,
                    html_deck=html_deck,
                    pptx=pptx_enabled,
                    pptx_theme=pptx_theme,
                    pptx_aspect=pptx_aspect,
                    apng=apng_enabled,
                    gif=gif_enabled,
                    anim_delay_ms=anim_delay,
                    anim_theme=anim_theme,
                    animate=eff_anim,
                    svg_only=svg_only,
                    standalone=standalone,
                    strict=strict,
                    base_dir=src.parent,
                    lang=lang,
                    quiet=True,
                    engine_fn=engine_fn,
                )
            except (Loi, ValueError) as exc:
                msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                chet(msg)
            all_ok = all_ok and bool(res.get('ok'))
            if res.get('html_deck'):
                open_paths.append(pathlib.Path(res['html_deck']))
            if res.get('pptx'):
                open_paths.append(pathlib.Path(res['pptx']))
            if res.get('apng'):
                open_paths.append(pathlib.Path(res['apng']))
            if res.get('gif'):
                open_paths.append(pathlib.Path(res['gif']))
            compact_steps = [
                {k: v for k, v in sr.items() if k != 'svg'}
                for sr in res.get('steps', [])
            ]
            step_rec = {
                'spec': str(src),
                'name': ten,
                'ok': bool(res.get('ok')),
                'dryRun': False,
                'outDir': res.get('out_dir'),
                'stepCount': res.get('step_count', 0),
                'htmlDeck': res.get('html_deck'),
                'pptx': res.get('pptx'),
                'apng': res.get('apng'),
                'gif': res.get('gif'),
                'animate': eff_anim,
                'steps': compact_steps,
                'outputs': res.get('outputs'),
            }
            if res.get('pptx_error'):
                step_rec['pptxError'] = res['pptx_error']
            if res.get('apng_error'):
                step_rec['apngError'] = res['apng_error']
            if res.get('gif_error'):
                step_rec['gifError'] = res['gif_error']
            json_records.append(step_rec)
            if not json_mode:
                icon = '✓' if res.get('ok') else '✗'
                print(f"{icon} {ten}: {res.get('step_count', 0)} steps rendered -> {res.get('out_dir')}", file=stream)
                for sr in compact_steps:
                    print(f"  Step {sr['step']}/{sr['total']}: {sr['title']}", file=stream)
                    for e_msg in sr.get('errors', []):
                        print(f'    ✗ {e_msg}', file=stream)
                    for w_msg in sr.get('warnings', []):
                        print(f'    • {w_msg}', file=stream)
                if res.get('pptx_error'):
                    print(f"  ✗ {res['pptx_error']}", file=stream)
                if res.get('apng_error'):
                    print(f"  ✗ {res['apng_error']}", file=stream)
                if res.get('gif_error'):
                    print(f"  ✗ {res['gif_error']}", file=stream)
                if res.get('html_deck'):
                    print(f"  → DECK: {res['html_deck']}", file=stream)
                if res.get('pptx'):
                    print(f"  → PPTX: {res['pptx']}", file=stream)
                if res.get('apng'):
                    print(f"  → APNG: {res['apng']}", file=stream)
                if res.get('gif'):
                    print(f"  → GIF:  {res['gif']}", file=stream)

    if json_mode:
        payload = json_records[0] if len(json_records) == 1 else json_records
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif co.get('--open') and open_paths:
        mo(open_paths)
    return 0 if all_ok else 1


def chay(co, specs, *, ctx: RenderContext | None = None, engine_fn=None, legacy_mod=None):
    """Execute a CLI-parsed flag dict `co` over `specs`.

    When `ctx` is supplied explicitly, module globals on `legacy_mod` are never touched.
    """
    sync_legacy = legacy_mod is not None and ctx is None
    proj_cfg, cfg_dir, _merged_cfg = _load_project_config_for_cli(co, specs)
    cfg_pal_val = proj_cfg.get('palette')
    if isinstance(cfg_pal_val, str) and cfg_pal_val.strip() not in VS.PALETTES and cfg_dir is not None:
        cand_cfg_pal = pathlib.Path(cfg_pal_val.strip())
        if not cand_cfg_pal.is_absolute():
            cfg_pal_val = str((cfg_dir / cand_cfg_pal).resolve())
    cfg_out_dir = None
    if proj_cfg.get('outDir'):
        raw_cfg_out = pathlib.Path(str(proj_cfg['outDir']).strip())
        if not raw_cfg_out.is_absolute() and cfg_dir is not None:
            cfg_out_dir = (cfg_dir / raw_cfg_out).resolve()
        else:
            cfg_out_dir = raw_cfg_out.resolve()

    eff_ctx = ctx
    if eff_ctx is None and proj_cfg:
        cfg_ctx_kw: dict = {}
        if proj_cfg.get('style') is not None:
            cfg_ctx_kw['style'] = proj_cfg['style']
        if proj_cfg.get('target') is not None:
            cfg_ctx_kw['target'] = proj_cfg['target']
        if cfg_pal_val is not None:
            cfg_ctx_kw['palette'] = cfg_pal_val
        if proj_cfg.get('colorMode') is not None:
            cfg_ctx_kw['color_mode'] = proj_cfg['colorMode']
        if proj_cfg.get('canvasBg') is not None:
            cfg_ctx_kw['canvas_bg'] = proj_cfg['canvasBg']
        if proj_cfg.get('variant') is not None:
            cfg_ctx_kw['variant'] = proj_cfg['variant']
        if proj_cfg.get('scale') is not None:
            cfg_ctx_kw['scale'] = float(proj_cfg['scale'])
        if proj_cfg.get('standaloneSvg') is not None:
            cfg_ctx_kw['standalone_svg'] = bool(proj_cfg['standaloneSvg'])
        if proj_cfg.get('transparent') is not None:
            cfg_ctx_kw['transparent_png'] = bool(proj_cfg['transparent'])
        if proj_cfg.get('frameless') is not None:
            cfg_ctx_kw['frameless_png'] = bool(proj_cfg['frameless'])
        if cfg_ctx_kw:
            eff_ctx = RenderContext(**cfg_ctx_kw)

    cli_col = None
    if co.get('--col') is not None:
        if not str(co['--col']).isdigit() or int(co['--col']) < 100:
            chet(f"--col takes a width in px >= 100, got '{co['--col']}'")
        cli_col = int(co['--col'])
        if sync_legacy:
            legacy_mod.COT = cli_col
    if co.get('--style') and co['--style'] not in STYLES:
        chet(f"--style '{co['--style']}' is not valid. Use: {' '.join(STYLES)}")
    if co.get('--color-mode') and co['--color-mode'] not in _vc.VALID_COLOR_MODES:
        chet(f"--color-mode '{co['--color-mode']}' is not valid. Use: {' '.join(_vc.VALID_COLOR_MODES)}")
    if co.get('--canvas-bg') and co['--canvas-bg'] not in _vc.VALID_CANVAS_BGS:
        chet(f"--canvas-bg '{co['--canvas-bg']}' is not valid. Use: {' '.join(_vc.VALID_CANVAS_BGS)}")
    if co.get('--variant') and co['--variant'] not in _vc.VALID_VARIANTS:
        chet(f"--variant '{co['--variant']}' is not valid. Use: {' '.join(_vc.VALID_VARIANTS)}")
    if co.get('--target') and co['--target'] not in TARGETS:
        chet(f"--target '{co['--target']}' is not valid. Use: {' '.join(TARGETS)}")
    scale = eff_ctx.scale if eff_ctx is not None else 1.0
    if co.get('--scale') is not None:
        try:
            sc = float(co['--scale'])
        except ValueError:
            chet(f"--scale takes a number between 0.5 and 4, got '{co['--scale']}'")
        if not math.isfinite(sc) or not (0.5 <= sc <= 4.0):
            chet(f"--scale must be a finite number between 0.5 and 4, got '{co['--scale']}'")
        scale = sc
    if sync_legacy:
        legacy_mod.SCALE = scale
    cli_pal_raw = co.get('--palette')
    cli_pal_file = None
    if isinstance(cli_pal_raw, str) and cli_pal_raw.strip() not in VS.PALETTES:
        cand_pal = pathlib.Path(cli_pal_raw.strip())
        if cand_pal.is_file():
            cli_pal_file = cand_pal.resolve()
    cli_pal = VS.load_palette(cli_pal_raw, chet) if cli_pal_raw else None
    svg_only = bool(co.get('--svg-only') or co.get('--no-png') or (eff_ctx.svg_only if eff_ctx is not None else False))
    if sync_legacy:
        legacy_mod.SVG_ONLY = svg_only
    dry_run = bool(co.get('--validate') or co.get('--dry-run'))
    strict = bool(co.get('--strict') or proj_cfg.get('strict'))
    json_mode = bool(co.get('--json'))
    watch_mode = bool(co.get('--watch'))
    studio_mode = bool(co.get('--studio'))
    import_fmt = co.get('--from')
    emit_spec = co.get('--emit-spec')
    emit_dsl = co.get('--emit-dsl')
    emit_dsl_to_stdout = emit_dsl == '-'
    emit_to_stdout = (emit_spec == '-') or emit_dsl_to_stdout
    status_stream = sys.stderr if emit_to_stdout else sys.stdout
    cli_animate = _resolve_animate_mode(co.get('--animate-mode') or co.get('--animate'))
    daemon_idle_timeout = 300.0
    if co.get('--daemon-idle-timeout') is not None:
        try:
            daemon_idle_timeout = float(co['--daemon-idle-timeout'])
        except ValueError:
            chet(f"--daemon-idle-timeout takes seconds >= 0, got '{co['--daemon-idle-timeout']}'")
        if not math.isfinite(daemon_idle_timeout) or daemon_idle_timeout < 0:
            chet(f"--daemon-idle-timeout must be >= 0, got '{co['--daemon-idle-timeout']}'")
    daemon_sock = co.get('--daemon-socket')
    studio_port = 4321
    if co.get('--port') is not None:
        if not str(co['--port']).isdigit():
            chet(f"--port takes an integer 0..65535, got '{co['--port']}'")
        studio_port = int(co['--port'])
        if not (0 <= studio_port <= 65535):
            chet(f"--port must be between 0 and 65535, got {studio_port}")
    extra_libs = list(co.get('--lib', []))
    if sync_legacy:
        eff_libs = list(getattr(legacy_mod, 'LIBS', [])) + extra_libs
    elif ctx is not None:
        eff_libs = list(ctx.libs) + extra_libs
    else:
        eff_libs = extra_libs

    # ── Info & daemon lifecycle commands (no positional spec required) ──
    if co.get('--explain'):
        import ve_explain as _vex
        print(_vex.explain(specs))
        return 0
    if co.get('--presets') or co.get('--icons'):
        kind = 'preset' if co.get('--presets') else 'icon'
        lg = VC._nap_logos().get('icons', {})
        ic = _nap_icon(libs=eff_libs)
        if kind == 'preset':
            found = [VC.format_presets_cli(specs)]
        else:
            wanted = [w.lower() for w in specs]
            found = [
                f'{len(rows)} {title}:\n' + '\n'.join(f"  {k:28} {v.get('src', '')}" for k, v in rows)
                for title, db in (('brand SVG logos (assets/tech-logos.json)', lg), ('hand-drawn vector icons (assets/icons.json)', ic))
                if (rows := [(k, v) for k, v in sorted(db.items()) if not wanted or any(w in k for w in wanted)])
            ]
        if not any(found):
            word = ' '.join(specs)
            chet(f"no {kind} matches '{word}'.{VC.name_hint(word, kind, [*lg, *ic])}")
        print('\n\n'.join(found))
        return 0
    if co.get('--daemon-status'):
        import ve_daemon as _vd
        st = _vd.daemon_status(socket_path=daemon_sock)
        if json_mode:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        elif st['running']:
            print(
                f"✓ daemon running: pid={st['pid']} · uptime={st['uptime_s']:.1f}s · "
                f"renders={st['renders']} · idle={st['idle_s']:.1f}s · socket={st['socket']}"
            )
        else:
            print(f"• daemon stopped (socket={st['socket']})")
        return 0
    if co.get('--daemon-start'):
        import ve_daemon as _vd
        try:
            st = _vd.start_daemon_background(socket_path=daemon_sock, idle_timeout=daemon_idle_timeout)
        except Exception as exc:
            if json_mode:
                print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False, indent=2))
            else:
                print(f'✗ failed to start daemon: {exc}', file=sys.stderr)
            return 1
        if json_mode:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            print(f"✓ daemon running (pid={st['pid']}, socket={st['socket']})")
        return 0
    if co.get('--daemon-stop'):
        import ve_daemon as _vd
        stopped = _vd.stop_daemon(socket_path=daemon_sock)
        sock_s = str(pathlib.Path(daemon_sock) if daemon_sock else _vd.default_socket_path())
        if json_mode:
            print(json.dumps({'stopped': stopped, 'socket': sock_s}, ensure_ascii=False, indent=2))
        elif stopped:
            print(f'✓ daemon stopped ({sock_s})')
        else:
            print(f'• daemon was not running ({sock_s})')
        return 0

    # ── Markdown Auto-Sync (--sync-md MUST precede standalone --check!) ──
    if co.get('--sync-md'):
        import ve_sync_md as _vsmd
        if not specs:
            chet('no Markdown file given for --sync-md: ve.py --sync-md <file.md> [...]')
        md_fmt = str(co.get('--md-format') or 'png').strip().lower()
        if md_fmt not in _vsmd.VALID_FORMATS:
            chet(f"--md-format '{md_fmt}' is not valid. Use: {' '.join(_vsmd.VALID_FORMATS)}")
        md_dialect = str(co.get('--md-dialect') or proj_cfg.get('mdDialect') or 'github').strip().lower()
        if md_dialect not in _vsmd.VALID_DIALECTS:
            chet(f"--md-dialect '{md_dialect}' is not valid. Use: {' '.join(_vsmd.VALID_DIALECTS)}")
        summary = _vsmd.sync_markdown_files(
            specs,
            assets_dir=co.get('--assets-dir'),
            format=md_fmt,
            dialect=md_dialect,
            include_mermaid=bool(co.get('--include-mermaid')),
            check=bool(co.get('--check')),
            dry_run=dry_run,
            force=bool(co.get('--force')),
            default_style=co.get('--style') or proj_cfg.get('style'),
            default_palette=co.get('--palette') or cfg_pal_val,
            default_target=co.get('--target') or proj_cfg.get('target'),
            collapse_source=bool(co.get('--collapse-source')),
            strict=strict,
            scale=scale,
            engine_fn=engine_fn,
        )
        if json_mode:
            print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(_vsmd.format_sync_summary(summary))
        return summary.exit_code

    # ── Standalone environment readiness check (--check without --sync-md) ──
    if co.get('--check'):
        return kiem_tra(engine_fn=engine_fn)

    # ── Repo-to-Architecture Scanner (--scan REPO_DIR) ──
    if co.get('--scan') is not None:
        co_scan = dict(co)
        if co_scan.get('--style') is None and proj_cfg.get('style') is not None:
            co_scan['--style'] = proj_cfg['style']
        if co_scan.get('--palette') is None and cfg_pal_val is not None:
            co_scan['--palette'] = cfg_pal_val
        if co_scan.get('--target') is None and proj_cfg.get('target') is not None:
            co_scan['--target'] = proj_cfg['target']
        if co_scan.get('--lang') is None and proj_cfg.get('lang') is not None:
            co_scan['--lang'] = proj_cfg['lang']
        return _handle_scan_cli(co_scan, scale, svg_only, dry_run, strict, json_mode, engine_fn=engine_fn)

    # ── Batch Repository Diagram Upgrade & Cost Assessment (--upgrade-dir REPO_DIR) ──
    if co.get('--upgrade-dir') is not None:
        return _handle_upgrade_dir_cli(co, dry_run, strict, json_mode)

    # ── Pixel-Level Visual Regression Diff (--visual-diff BASELINE CURRENT) ──
    if co.get('--visual-diff'):
        return _handle_visual_diff_cli(co, specs, json_mode)

    # ── Batch Pixel-Level Visual Regression Diff (--visual-diff-dir BASELINE_DIR CANDIDATE_DIR) ──
    if co.get('--visual-diff-dir'):
        return _handle_visual_diff_dir_cli(co, specs, json_mode)

    # ── Standalone Pixel-Level Visual QA Probe (--audit-visual light.png [dark.png]) ──
    audit_visual = bool(co.get('--audit-visual') or proj_cfg.get('auditVisual'))
    if co.get('--audit-visual') and specs and any(str(p).lower().endswith('.png') for p in specs):
        return _handle_standalone_audit_visual_cli(specs, json_mode)

    # ── Architecture Diff (--diff OLD NEW or --diff-git ...) ──
    diff_opt = co.get('--diff')
    diff_git_opt = co.get('--diff-git')
    diff_result = None
    diff_title = co.get('--diff-title') or (co.get('--title') if not co.get('--page') else None)
    hide_unchanged = bool(co.get('--diff-hide-unchanged'))
    lang = co.get('--lang') or proj_cfg.get('lang')
    ra = pathlib.Path(co['--out']).resolve() if co.get('--out') else cfg_out_dir
    imported_specs: dict[pathlib.Path, dict] = {}
    targets_list = []

    if diff_opt and diff_git_opt:
        chet('specify either --diff or --diff-git, not both')
    if (diff_opt or diff_git_opt) and watch_mode:
        chet('--watch cannot be combined with --diff or --diff-git')

    if diff_opt or diff_git_opt:
        import ve_diff as _vdiff
        if diff_opt:
            if isinstance(diff_opt, list) and len(diff_opt) == 2:
                old_arg, new_arg = diff_opt
            elif diff_opt is True and len(specs) == 2:
                old_arg, new_arg = specs[0], specs[1]
            else:
                chet('--diff requires two file paths: ve.py --diff <old> <new>')
            try:
                diff_result = _vdiff.diff_files(
                    old_arg,
                    new_arg,
                    fmt=import_fmt,
                    title=diff_title,
                    hide_unchanged=hide_unchanged,
                )
            except (ValueError, FileNotFoundError, OSError) as exc:
                chet(str(exc))
            op = pathlib.Path(old_arg).resolve()
            np = pathlib.Path(new_arg).resolve()
            v_src = np
            out_dir = ra or np.parent
            stem = f'{op.stem}-vs-{np.stem}-diff'
        else:
            g_args = list(diff_git_opt) if isinstance(diff_git_opt, list) else [str(diff_git_opt)]
            try:
                if len(g_args) == 1:
                    rev_a, rev_b, rel_path = _vdiff.parse_git_diff_arg(g_args[0])
                elif len(g_args) == 3:
                    rev_a, rev_b, rel_path = g_args[0], g_args[1], g_args[2]
                else:
                    chet('--diff-git takes <revA>..<revB>:<path> or <revA> <revB> <path>')
                diff_result = _vdiff.diff_git(
                    rev_a,
                    rev_b,
                    rel_path,
                    fmt=import_fmt,
                    title=diff_title,
                    hide_unchanged=hide_unchanged,
                )
            except (ValueError, FileNotFoundError, OSError) as exc:
                chet(str(exc))
            v_src = (pathlib.Path.cwd() / rel_path).resolve()
            out_dir = ra or pathlib.Path.cwd()
            stem = f'{pathlib.Path(rel_path).stem}-diff'

        if lang:
            stem = f'{stem}-{lang}'
        emit_to_stdout = emit_spec == '-'
        if emit_to_stdout and json_mode:
            chet('--emit-spec - cannot be combined with --json')
        if emit_spec:
            if emit_to_stdout:
                print(json.dumps(diff_result.spec, ensure_ascii=False, indent=2))
            else:
                ep = pathlib.Path(emit_spec).resolve()
                if ep.is_dir():
                    ep.mkdir(parents=True, exist_ok=True)
                    ep = ep / f'{stem}.json'
                else:
                    ep.parent.mkdir(parents=True, exist_ok=True)
                ep.write_text(json.dumps(diff_result.spec, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        imported_specs[v_src] = diff_result.spec
        targets_list = [(v_src, out_dir, stem)]
        # If --emit-spec - was requested without explicit render output flags, validate only so stdout stays pure JSON
        if emit_to_stdout and not ra and not co.get('--page') and not co.get('--open') and not co.get('--steps') and not co.get('--steps-pptx'):
            dry_run = True
    else:
        if not specs:
            chet('no spec file given: ve.py <spec.json> [...]')
        for a in specs:
            if not pathlib.Path(a).is_file():
                chet(f'spec file not found: {a}')
        if co.get('--extract-labels'):
            for a in specs:
                rut_nhan(pathlib.Path(a).resolve(), co['--extract-labels'])
            return 0
        if co.get('--fix'):
            return _handle_fix_cli(co, specs, cli_col, cli_pal, dry_run, strict, json_mode)
        if co.get('--sync-layout'):
            return _handle_sync_layout_cli(co, specs, dry_run, json_mode)
        if studio_mode:
            import ve_studio as _vs_ui
            return _vs_ui.run_studio(
                pathlib.Path(specs[0]).resolve(),
                port=studio_port,
                style=co.get('--style'),
                palette=cli_pal,
                target=co.get('--target'),
                col=cli_col,
                scale=scale,
                lang=co.get('--lang'),
                strict=strict,
                libs=eff_libs,
                import_format=import_fmt,
                open_browser=bool(co.get('--open')),
                dry_run=dry_run,
                engine_fn=engine_fn,
            )

        seen_out = set()
        for a in specs:
            src = pathlib.Path(a).resolve()
            out = ra or src.parent
            ten = f'{src.stem}-{lang}' if lang else src.stem
            out_key = (out, ten)
            if out_key in seen_out:
                alt = f'{src.parent.name}-{ten}'
                n_dup = 2
                while (out, alt) in seen_out:
                    alt = f'{src.parent.name}-{ten}-{n_dup}'
                    n_dup += 1
                if not json_mode:
                    print(f'  • duplicate output stem "{ten}" in {out}: writing {src} as "{alt}" to avoid overwriting', file=status_stream)
                ten = alt
            seen_out.add((out, ten))
            targets_list.append((src, out, ten))

        emit_to_stdout = (emit_spec == '-') or emit_dsl_to_stdout
        if emit_spec and not import_fmt:
            chet(
                '--emit-spec requires --from '
                '<mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|cloudformation|otel|excalidraw|drawio|dot|dbml|auto> '
                'or --diff/--diff-git'
            )
        if emit_spec == '-' and json_mode:
            chet('--emit-spec - cannot be combined with --json (both write JSON to stdout; pass a file path to --emit-spec <file.json>)')
        if watch_mode and dry_run:
            chet('--watch cannot be combined with --dry-run / --validate (use --studio --dry-run for live validation)')
        if import_fmt:
            import ve_importers as _vi
            emitted_payloads = []
            for src, _out, ten in targets_list:
                raw_text = src.read_text(encoding='utf-8')
                imp_title = co.get('--title') if (co.get('--title') and not co.get('--page')) else None
                sp_obj = _vi.import_source(import_fmt, raw_text, filename=src.name, title=imp_title)
                imported_specs[src] = sp_obj
                emitted_payloads.append((ten, sp_obj))
            if emit_spec:
                if emit_spec == '-':
                    out_obj = emitted_payloads[0][1] if len(emitted_payloads) == 1 else [p[1] for p in emitted_payloads]
                    print(json.dumps(out_obj, ensure_ascii=False, indent=2))
                    if (not ra and not co.get('--page') and not co.get('--open') and not watch_mode
                            and not co.get('--steps') and not co.get('--steps-pptx')
                            and not co.get('--steps-apng') and not co.get('--steps-gif')
                            and not co.get('--interactive')):
                        dry_run = True
                else:
                    ep = pathlib.Path(emit_spec).resolve()
                    if len(emitted_payloads) > 1 or ep.is_dir():
                        ep.mkdir(parents=True, exist_ok=True)
                        for ten, sp_obj in emitted_payloads:
                            (ep / f'{ten}.json').write_text(
                                json.dumps(sp_obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
                            )
                    else:
                        ep.parent.mkdir(parents=True, exist_ok=True)
                        ep.write_text(
                            json.dumps(emitted_payloads[0][1], ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
                        )

    if emit_dsl:
        if emit_dsl_to_stdout and json_mode:
            chet('--emit-dsl - cannot be combined with --json (both write to stdout; pass a file path to --emit-dsl <file.ve>)')
        if emit_dsl_to_stdout and emit_spec == '-':
            chet('cannot combine --emit-dsl - and --emit-spec - (both write to stdout)')
        import ve_dsl as _vdsl
        dsl_payloads = []
        for src, _out, ten in targets_list:
            sp_obj = imported_specs.get(src)
            if sp_obj is None:
                sp_obj = _vc._load_spec_path(src, json_err_prefix='not valid JSON: ')
            try:
                dsl_text = _vdsl.emit_dsl(sp_obj)
            except (_vdsl.DSLParseError, ValueError, TypeError) as exc:
                chet(f'{ten}: failed to emit DSL: {exc}')
            dsl_payloads.append((ten, dsl_text))
        if emit_dsl_to_stdout:
            print('\n\n'.join(txt.rstrip() for _, txt in dsl_payloads))
        else:
            try:
                ep = _fsg.validate_no_symlink_path(emit_dsl, label='--emit-dsl output')
            except ValueError as exc:
                chet(str(exc))
            if len(dsl_payloads) > 1 or ep.is_dir():
                ep.mkdir(parents=True, exist_ok=True)
                for ten, dsl_text in dsl_payloads:
                    _fsg.atomic_write_text_nofollow(ep / f'{ten}.ve', dsl_text)
            else:
                ep.parent.mkdir(parents=True, exist_ok=True)
                _fsg.atomic_write_text_nofollow(ep, dsl_payloads[0][1])
        has_render_req = bool(
            co.get('--out') or co.get('--page') or co.get('--open') or watch_mode
            or co.get('--steps') or co.get('--steps-pptx') or co.get('--steps-apng') or co.get('--steps-gif')
            or co.get('--interactive') or co.get('--daemon') or co.get('--audit-visual') or co.get('--svg-only')
        )
        if not has_render_req:
            dry_run = True

    schema_mod = legacy_mod if legacy_mod is not None else _vc

    # ── The same figure in four styles, one picture (--looks) ──
    if co.get('--looks'):
        import ve_looks as _vlooks

        _vlooks.refuse_clashes(co)

        def _prepare_look(src, style):
            return _prepare_spec(src, {**co, '--style': style}, cli_col, cli_pal, lang, strict, scale=scale, svg_only=True,
                                 libs=eff_libs, base_ctx=eff_ctx, schema_mod=schema_mod, preloaded_spec=imported_specs.get(src))
        return _vlooks.run(targets_list, _prepare_look, scale=scale, dry_run=dry_run, json_mode=json_mode,
                           open_after=bool(co.get('--open')), engine_fn=engine_fn)

    # ── Progressive Storytelling Slides (--steps / --steps-pptx / --steps-apng / --steps-gif) ──
    if co.get('--steps') or co.get('--steps-pptx') or co.get('--steps-apng') or co.get('--steps-gif'):
        return _handle_steps_cli(
            targets_list, imported_specs, co, cli_col, cli_pal, lang, scale,
            svg_only, dry_run, strict, json_mode, eff_libs, eff_ctx,
            schema_mod, engine_fn, cli_animate, out_stream=status_stream,
        )

    json_records = [] if json_mode else None

    # Pre-flight: parse JSON/YAML/DSL, validate schema, resolve `extends`, and run `dung` BEFORE launching Chromium!
    # Skip redundant local `dung()` for file-based JSON specs when dispatching to `--daemon`.
    if not watch_mode:
        use_daemon = bool(co.get('--daemon')) and not dry_run
        jobs = [(src, out, ten, _prepare_spec(src, co, cli_col, cli_pal, lang, strict,
                                              scale=scale, svg_only=svg_only, libs=eff_libs,
                                              base_ctx=eff_ctx, schema_mod=schema_mod,
                                              preloaded_spec=imported_specs.get(src),
                                              compile_spec=not (use_daemon and src not in imported_specs and src.suffix.lower() == '.json')))
                for src, out, ten in targets_list]
        if dry_run:
            ok = True
            dry_stream = status_stream
            for _src, _out, ten, job in jobs:
                if sync_legacy and job['ok']:
                    apply_ctx_to_module(job['ctx'], legacy_mod)
                ok = _dry_run_job(job, ten, strict, json_records, stream=dry_stream) and ok
                if diff_result is not None and json_records is not None and json_records:
                    json_records[-1]['diffSummary'] = diff_result.summary.to_dict()
                    json_records[-1]['markdown'] = diff_result.summary.format_markdown(diff_title)
            if diff_result is not None and not json_mode:
                print(f'  • diff: {diff_result.summary.headline()}', file=dry_stream)
            if json_mode and not emit_to_stdout:
                print(json.dumps(json_records, ensure_ascii=False, indent=2))
            return 0 if ok else 1
        if any(not job['ok'] for _, _, _, job in jobs):
            for src, _out, ten, job in jobs:
                if json_mode:
                    json_records.append({
                        'spec': str(src), 'name': ten, 'ok': job['ok'], 'dryRun': False,
                        'elements': 0, 'errors': job['errors'], 'warnings': job['warnings'], 'outputs': {},
                    })
                elif not job['ok']:
                    for err in job['errors']:
                        print(f'✗ {ten}: {err}', file=status_stream)
                    for w in job['warnings']:
                        print(f'  • {w}', file=status_stream)
            if json_mode:
                print(json.dumps(json_records, ensure_ascii=False, indent=2))
            return 1

        # ── Warm Playwright Daemon Route (--daemon) ──
        if co.get('--daemon'):
            handled, rc = _render_via_daemon_batch(
                jobs, co, cli_col, cli_pal, lang, scale, svg_only, strict,
                json_mode, eff_libs, imported_specs, daemon_idle_timeout,
                daemon_sock, cli_animate, out_stream=status_stream,
                diff_result=diff_result, diff_title=diff_title,
                emit_to_stdout=emit_to_stdout,
                audit_visual=audit_visual,
            )
            if handled:
                return rc

    eng = (engine_fn or _engine)()
    from playwright.sync_api import sync_playwright
    eng._ensure_bundle(prefer_slim=True)
    ok, hinh, xem = True, [], []
    base = GOC_WEB
    init_cot = cli_col if cli_col is not None else (eff_ctx.cot if eff_ctx is not None else COT)
    last_ctx = eff_ctx

    with sync_playwright() as p:
        b = _launch(p)
        bctx = None
        loi = []
        try:
            bctx = b.new_context(device_scale_factor=scale)
            exca_pg, preview_pg = _init_browser_pages(bctx, base, eng, loi, cot=init_cot)
            if watch_mode:
                active_cli_pal = cli_pal

                def _reload_cli_pal():
                    nonlocal active_cli_pal
                    if cli_pal_file is None:
                        return True
                    try:
                        active_cli_pal = VS.load_palette(str(cli_pal_file), chet)
                        return True
                    except Loi as e:
                        print(f'✗ palette {cli_pal_file.name}: {str(e)[2:]}')
                        return False
                    except OSError as e:
                        print(f'✗ palette {cli_pal_file.name}: {e}')
                        return False

                def _render_watch_one(src, out, ten):
                    if not _reload_cli_pal():
                        return
                    out.mkdir(parents=True, exist_ok=True)
                    pre_sp = None
                    if import_fmt:
                        import ve_importers as _vi
                        try:
                            imp_title = co.get('--title') if (co.get('--title') and not co.get('--page')) else None
                            pre_sp = _vi.import_source(import_fmt, src.read_text(encoding='utf-8'),
                                                       filename=src.name, title=imp_title)
                        except Loi as e:
                            print(f'✗ {ten}: {str(e)[2:]}')
                            return
                        except OSError as e:
                            print(f'✗ {ten}: failed to read {src.name}: {e}')
                            return
                    job = _prepare_spec(src, co, cli_col, active_cli_pal, lang, strict,
                                        scale=scale, svg_only=svg_only, libs=eff_libs,
                                        base_ctx=eff_ctx, schema_mod=schema_mod,
                                        preloaded_spec=pre_sp)
                    if not job['ok']:
                        for err in job['errors']:
                            print(f'✗ {ten}: {err}')
                        for w in job['warnings']:
                            print(f'  • {w}')
                        return
                    try:
                        if sync_legacy:
                            apply_ctx_to_module(job['ctx'], legacy_mod)
                        eff_anim = _resolve_animate_mode(cli_animate, job.get('spec'))
                        _w_ok, w_svg, _w_w = ve(exca_pg, base, ten, job['els'], out, job['strat'], job['nguon'], job['them_nhac'],
                           preview_pg=preview_pg, strict=strict, precomputed=job['precomputed'],
                           ctx=job['ctx'], engine_fn=engine_fn, animate=eff_anim, stream=status_stream)
                        if co.get('--interactive') and w_svg:
                            import ve_explorer as _vexp
                            sp_d = job.get('spec') if isinstance(job.get('spec'), dict) else {}
                            exp_p = _vexp.write_interactive_html(
                                out / f'{ten}-interactive.html',
                                w_svg,
                                title=str(co.get('--title') or sp_d.get('title') or ten),
                                caption=str(job.get('cap') or ''),
                                palette=job['ctx'].palette,
                                lang=lang or 'en',
                                root_dir=out,
                            )
                            print(f'  → EXPLORER: {exp_p}', file=status_stream)
                        if audit_visual:
                            _run_post_render_visual_audit(
                                out / f'{ten}-light.png',
                                out / f'{ten}-dark.png',
                                svg_only=job['ctx'].svg_only,
                                strict=strict,
                                json_record=None,
                                stream=status_stream,
                            )
                    except Loi as e:
                        print(f'✗ {ten}: {str(e)[2:]}', file=status_stream)
                    except Exception as e:
                        print(f'✗ {ten}: {type(e).__name__}: {str(e)[:300]}' + (f' | {loi[-1][:200]}' if loi else ''), file=status_stream)

                last_mt = {}
                for src, out, ten in targets_list:
                    _render_watch_one(src, out, ten)
                    last_mt[src] = _mtimes(_watch_deps(src, lang, cli_palette=cli_pal_file))
                print(f'▸ watching {len(targets_list)} spec(s) for changes (Ctrl+C to stop)', file=status_stream)
                try:
                    while True:
                        time.sleep(0.25)
                        for src, out, ten in targets_list:
                            cur = _mtimes(_watch_deps(src, lang, cli_palette=cli_pal_file))
                            if cur != last_mt[src]:
                                last_mt[src] = cur
                                _render_watch_one(src, out, ten)
                except KeyboardInterrupt:
                    print('\n✓ watch stopped', file=status_stream)
                return 0

            # Pipeline Visual QA on a background worker thread across batch jobs so Chromium rendering
            # of figure k+1 overlaps cleanly with Python Visual QA of figure k (deterministic output order).
            from concurrent.futures import ThreadPoolExecutor as _TPE
            import io as _io_mod
            use_vqa_pipe = bool(audit_visual and len(jobs) > 1)
            vqa_pool = _TPE(max_workers=1) if use_vqa_pipe else None
            pending_vqa = None

            def _flush_pending_vqa():
                nonlocal pending_vqa, ok
                if pending_vqa is None:
                    return
                fut, jrec_ref, buffered_txt = pending_vqa
                pending_vqa = None
                vqa_ok, vqa_txt = fut.result()
                if buffered_txt:
                    print(buffered_txt, end='', file=status_stream)
                if vqa_txt:
                    print(vqa_txt, end='', file=status_stream)
                ok = ok and vqa_ok

            def _run_vqa_buffered(lp, dp, svg_only_f, strict_f, jrec_ref):
                buf_v = _io_mod.StringIO()
                v_ok = _run_post_render_visual_audit(
                    lp, dp, svg_only=svg_only_f, strict=strict_f, json_record=jrec_ref, stream=buf_v,
                )
                return v_ok, buf_v.getvalue()

            try:
                for src, out, ten, job in jobs:
                    out.mkdir(parents=True, exist_ok=True)
                    item_stream = _io_mod.StringIO() if use_vqa_pipe else status_stream
                    try:
                        job_ctx = job['ctx']
                        last_ctx = job_ctx
                        if sync_legacy:
                            apply_ctx_to_module(job_ctx, legacy_mod)
                        eff_anim = _resolve_animate_mode(cli_animate, job.get('spec'))
                        good, svg, w = ve(exca_pg, base, ten, job['els'], out, job['strat'], job['nguon'], job['them_nhac'],
                                          preview_pg=preview_pg, strict=strict, precomputed=job['precomputed'],
                                          json_records=json_records, ctx=job_ctx, engine_fn=engine_fn, animate=eff_anim,
                                          stream=item_stream)
                        exp_p = None
                        if co.get('--interactive') and svg:
                            import ve_explorer as _vexp
                            sp_d = job.get('spec') if isinstance(job.get('spec'), dict) else {}
                            exp_p = _vexp.write_interactive_html(
                                out / f'{ten}-interactive.html',
                                svg,
                                title=str(co.get('--title') or sp_d.get('title') or ten),
                                caption=str(job.get('cap') or ''),
                                palette=job_ctx.palette,
                                lang=lang or 'en',
                                root_dir=out,
                            )
                        if json_records is not None and json_records:
                            json_records[-1]['spec'] = str(src)
                            if exp_p is not None:
                                json_records[-1].setdefault('outputs', {})['interactiveHtml'] = str(exp_p)
                            if diff_result is not None:
                                json_records[-1]['diffSummary'] = diff_result.summary.to_dict()
                                json_records[-1]['markdown'] = diff_result.summary.format_markdown(diff_title)
                        else:
                            if exp_p is not None:
                                print(f'  → EXPLORER: {exp_p}', file=item_stream)
                            if diff_result is not None:
                                print(f'  • diff: {diff_result.summary.headline()}', file=item_stream)
                        if audit_visual:
                            if use_vqa_pipe and vqa_pool is not None:
                                _flush_pending_vqa()
                                jrec_ref = json_records[-1] if (json_records is not None and json_records) else None
                                fut = vqa_pool.submit(
                                    _run_vqa_buffered,
                                    out / f'{ten}-light.png',
                                    out / f'{ten}-dark.png',
                                    job_ctx.svg_only,
                                    strict,
                                    jrec_ref,
                                )
                                pending_vqa = (fut, jrec_ref, item_stream.getvalue())
                            else:
                                vqa_ok = _run_post_render_visual_audit(
                                    out / f'{ten}-light.png',
                                    out / f'{ten}-dark.png',
                                    svg_only=job_ctx.svg_only,
                                    strict=strict,
                                    json_record=json_records[-1] if (json_records is not None and json_records) else None,
                                    stream=status_stream,
                                )
                                good = good and vqa_ok
                        elif use_vqa_pipe:
                            _flush_pending_vqa()
                            print(item_stream.getvalue(), end='', file=status_stream)
                        ok = good and ok
                        hinh.append((ten, svg, w, job['cap']))
                        if not job_ctx.svg_only:
                            xem += [out / f'{ten}-light.png', out / f'{ten}-dark.png']
                        if exp_p is not None:
                            xem.append(exp_p)
                    except Loi as e:
                        _flush_pending_vqa()
                        if use_vqa_pipe and item_stream.getvalue():
                            print(item_stream.getvalue(), end='', file=status_stream)
                        msg = str(e)[2:] if str(e).startswith('✗ ') else str(e)
                        if json_records is not None:
                            json_records.append({
                                'spec': str(src), 'name': ten, 'ok': False, 'dryRun': False,
                                'elements': 0, 'errors': [msg], 'warnings': [], 'outputs': {},
                            })
                        else:
                            print(f'✗ {ten}: {msg}', file=status_stream)
                        ok = False
                    except Exception as e:
                        _flush_pending_vqa()
                        if use_vqa_pipe and item_stream.getvalue():
                            print(item_stream.getvalue(), end='', file=status_stream)
                        msg = f'{type(e).__name__}: {str(e)[:300]}' + (f' | {loi[-1][:200]}' if loi else '')
                        if json_records is not None:
                            json_records.append({
                                'spec': str(src), 'name': ten, 'ok': False, 'dryRun': False,
                                'elements': 0, 'errors': [msg], 'warnings': [], 'outputs': {},
                            })
                        else:
                            print(f'✗ {ten}: {msg}', file=status_stream)
                        ok = False
                _flush_pending_vqa()
            finally:
                if vqa_pool is not None:
                    vqa_pool.shutdown(wait=True)
            if co.get('--page') and hinh:
                f = pathlib.Path(co['--page']).resolve()
                f.parent.mkdir(parents=True, exist_ok=True)
                page_ctx = last_ctx or RenderContext()
                doc = trang(hinh, f, co.get('--title'), co.get('--caption'), lang or 'vi',
                            pal=cli_pal or page_ctx.palette, ctx=page_ctx)
                if f.suffix.lower() == '.pdf':
                    pdf_pg = bctx.new_page()
                    try:
                        pdf_pg.set_content(doc.replace('<html ', '<html data-theme="light" ', 1))
                        pdf_pg.evaluate('document.fonts.ready')
                        pdf_pg.pdf(path=str(f), format='A4', print_background=True,
                                   margin={'top': '14mm', 'bottom': '14mm', 'left': '12mm', 'right': '12mm'})
                    finally:
                        pdf_pg.close()
                else:
                    f.write_text(doc, encoding='utf-8')
                if not json_mode:
                    print(f'✓ page with {len(hinh)} figure{"s" if len(hinh) > 1 else ""}: {f}', file=status_stream)
                xem = [f]
        finally:
            if bctx is not None:
                try:
                    bctx.close()
                except Exception:
                    pass
            try:
                b.close()
            except Exception:
                pass
    if json_mode:
        print(json.dumps(json_records, ensure_ascii=False, indent=2))
    elif co.get('--open') and xem:
        mo(xem)
    return 0 if ok else 1


# ───────────────────────── programmatic render API ─────────────────────────
def render_spec(spec, out_dir, *, name: str = 'figure', ctx: RenderContext | None = None,
                page: bool | str | pathlib.Path = False, standalone: bool = False,
                interactive: bool = False,
                dry_run: bool = False, strict: bool = False, base_dir=None,
                lang: str | None = None, labels: dict | None = None,
                source=None, quiet: bool = True, engine_fn=None, _pages=None,
                animate: str | bool | None = None, root_dir=None) -> dict:
    """Render a spec (dict, element list, or JSON path) to `out_dir` cleanly without mutating globals.

    Designed for in-process callers (Live Studio, MCP servers, tests, pipelines).
    Pass `dry_run=True` to run schema + pure-Python lint without launching Chromium.
    Pass `standalone=True` to inline scoped light/dark CSS tokens inside `<name>.svg`.
    Pass `page=True` (or a target HTML/PDF path) to also emit a self-contained HTML/PDF page.
    """
    out_path = pathlib.Path(out_dir).resolve()
    try:
        spec_dict, src_path, eff_base = _normalize_spec_input(spec, base_dir=base_dir)
    except Loi as e:
        msg = str(e)[2:] if str(e).startswith('✗ ') else str(e)
        return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                'errors': [msg], 'warnings': [], 'svg': None, 'outputs': {}, 'ctx': ctx or RenderContext()}

    # Enforce root_dir confinement on file-based palette BEFORE schema/context probing
    if root_dir is not None:
        pv_raw = spec_dict.get('palette')
        if isinstance(pv_raw, str) and pv_raw.strip() and pv_raw.strip() not in VS.PALETTES:
            pal_base = eff_base if eff_base is not None else pathlib.Path(root_dir)
            try:
                safe_pal = _fsg.resolve_confined_path(
                    pv_raw.strip(), base_dir=pal_base, root_dir=root_dir, label='palette'
                )
            except ValueError as exc:
                fb_ctx = ctx.copy() if ctx is not None else RenderContext()
                return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                        'style': fb_ctx.style, 'palette': fb_ctx.palette.get('name', 'default'),
                        'errors': [str(exc)], 'warnings': [], 'svg': None, 'outputs': {}, 'ctx': fb_ctx}
            if safe_pal.is_file():
                spec_dict = dict(spec_dict, palette=str(safe_pal))

    eff_libs = list(ctx.libs) if ctx is not None else []
    schema_errs, schema_warns = _validate_spec_with_libs(
        spec_dict, _vc, strict_keys=strict, base_dir=eff_base, libs=eff_libs
    )
    if schema_errs:
        fb_ctx = ctx.copy() if ctx is not None else RenderContext()
        return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                'style': fb_ctx.style, 'palette': fb_ctx.palette.get('name', 'default'),
                'errors': schema_errs, 'warnings': schema_warns, 'svg': None, 'outputs': {}, 'ctx': fb_ctx}

    try:
        if ctx is not None:
            active_ctx = ctx.copy()
        else:
            from_spec_kw: dict = {'base_dir': eff_base}
            if 'root_dir' in inspect.signature(RenderContext.from_spec).parameters:
                from_spec_kw['root_dir'] = root_dir
            active_ctx = RenderContext.from_spec(spec_dict, **from_spec_kw)
        if standalone:
            active_ctx = active_ctx.copy(standalone_svg=True)
        eff_anim = _resolve_animate_mode(animate, spec_dict)
    except Loi as e:
        msg = str(e)[2:] if str(e).startswith('✗ ') else str(e)
        return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                'errors': [msg], 'warnings': schema_warns, 'svg': None, 'outputs': {}, 'ctx': ctx}

    try:
        built = build_spec(src_path if src_path is not None else spec_dict, ctx=active_ctx,
                           base_dir=eff_base, lang=lang, labels=labels, strict=strict, validate=False,
                           root_dir=root_dir)
    except Loi as e:
        msg = str(e)[2:] if str(e).startswith('✗ ') else str(e)
        return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                'errors': [msg], 'warnings': schema_warns, 'svg': None, 'outputs': {}, 'ctx': active_ctx}

    nguon = None
    if source is not None:
        if isinstance(source, tuple) and len(source) == 2:
            nguon = source
        else:
            if root_dir is not None:
                src_base = eff_base if eff_base is not None else pathlib.Path(root_dir)
                try:
                    fp = _fsg.resolve_confined_path(source, base_dir=src_base, root_dir=root_dir, label='source')
                except ValueError as exc:
                    return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                            'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                            'errors': [str(exc)], 'warnings': built['warnings'],
                            'svg': None, 'outputs': {}, 'ctx': active_ctx}
            else:
                fp = pathlib.Path(source)
            if not fp.is_file():
                return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                        'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                        'errors': [f'source file not found: {source}'], 'warnings': built['warnings'],
                        'svg': None, 'outputs': {}, 'ctx': active_ctx}
            try:
                src_bytes = _fsg.open_readonly_nofollow(fp) if root_dir is not None else fp.read_bytes()
            except (ValueError, OSError) as exc:
                return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                        'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                        'errors': [str(exc)], 'warnings': built['warnings'],
                        'svg': None, 'outputs': {}, 'ctx': active_ctx}
            nguon = (src_bytes.decode('utf-8', errors='replace'), fp.name)
    elif spec_dict.get('source') and (eff_base is not None or root_dir is not None):
        if root_dir is not None:
            src_base = eff_base if eff_base is not None else pathlib.Path(root_dir)
            try:
                fp = _fsg.resolve_confined_path(
                    spec_dict['source'], base_dir=src_base, root_dir=root_dir, label='source'
                )
            except ValueError as exc:
                return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                        'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                        'errors': [str(exc)], 'warnings': built['warnings'],
                        'svg': None, 'outputs': {}, 'ctx': active_ctx}
        else:
            fp = eff_base / spec_dict['source']
        if not fp.is_file():
            return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                    'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                    'errors': [f'source file not found: {fp}'], 'warnings': built['warnings'],
                    'svg': None, 'outputs': {}, 'ctx': active_ctx}
        try:
            src_bytes = _fsg.open_readonly_nofollow(fp) if root_dir is not None else fp.read_bytes()
        except (ValueError, OSError) as exc:
            return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                    'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                    'errors': [str(exc)], 'warnings': built['warnings'],
                    'svg': None, 'outputs': {}, 'ctx': active_ctx}
        nguon = (src_bytes.decode('utf-8', errors='replace'), fp.name)

    if dry_run:
        sk, raw, hinh, lint_arrows, goc = built['precomputed']
        conv = _synth_conv(sk, raw)
        cung, nhac = soat(conv, hinh, lint_arrows, goc, sk, built['strategy'], spec_raw=built['elements'], ctx=active_ctx)
        if nguon:
            nhac += so_voi_nguon(conv, *nguon)
        nhac = list(built['warnings']) + nhac
        is_ok = (not cung and not nhac) if strict else (not cung)
        return {
            'ok': is_ok, 'name': name, 'dryRun': True, 'elements': len(sk) + len(raw),
            'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
            'errors': cung, 'warnings': nhac, 'svg': None, 'outputs': {}, 'ctx': active_ctx,
        }

    out_path.mkdir(parents=True, exist_ok=True)
    records = []

    def _run_with_pages(exca_pg, preview_pg, bctx=None):
        is_ok, svg_raw, w = ve(
            exca_pg, GOC_WEB, name, built['elements'], out_path, built['strategy'], nguon, built['warnings'],
            preview_pg=preview_pg, strict=strict, precomputed=built['precomputed'],
            json_records=records, ctx=active_ctx, engine_fn=engine_fn, animate=eff_anim,
        )
        rec = dict(records[-1]) if records else {'ok': is_ok, 'name': name, 'outputs': {}}
        svg_final = embed_standalone_tokens(svg_raw, pal=active_ctx.palette, ctx=active_ctx) if active_ctx.standalone_svg else svg_raw
        rec['svg'] = svg_final
        rec['ctx'] = active_ctx
        if interactive and svg_raw:
            import ve_explorer as _vexp
            exp_path = _vexp.write_interactive_html(
                out_path / f'{name}-interactive.html',
                svg_raw,
                title=str(spec_dict.get('title') or name),
                caption=str(built['caption'] or ''),
                palette=active_ctx.palette,
                lang=lang or 'en',
                root_dir=out_path,
            )
            rec.setdefault('outputs', {})['interactiveHtml'] = str(exp_path)
        if page:
            page_path = (pathlib.Path(page).resolve() if isinstance(page, (str, pathlib.Path))
                         else (out_path / f'{name}.html'))
            page_path.parent.mkdir(parents=True, exist_ok=True)
            doc = trang([(name, svg_raw, w, built['caption'])], page_path,
                        spec_dict.get('title'), None, lang or 'vi', pal=active_ctx.palette, ctx=active_ctx)
            if page_path.suffix.lower() == '.pdf':
                eff_bctx = bctx if bctx is not None else getattr(exca_pg, 'context', None)
                if eff_bctx is None:
                    chet('PDF export requires a browser context')
                pdf_pg = eff_bctx.new_page()
                try:
                    pdf_pg.set_content(doc.replace('<html ', '<html data-theme="light" ', 1))
                    pdf_pg.evaluate('document.fonts.ready')
                    pdf_pg.pdf(path=str(page_path), format='A4', print_background=True,
                               margin={'top': '14mm', 'bottom': '14mm', 'left': '12mm', 'right': '12mm'})
                finally:
                    pdf_pg.close()
            else:
                page_path.write_text(doc, encoding='utf-8')
            rec.setdefault('outputs', {})['page'] = str(page_path)
        return rec

    if _pages is not None:
        exca_pg, preview_pg = _pages[0], _pages[1]
        bctx = _pages[2] if len(_pages) > 2 else getattr(exca_pg, 'context', None)
        rec = _run_with_pages(exca_pg, preview_pg, bctx=bctx)
    else:
        eng = (engine_fn or _engine)()
        from playwright.sync_api import sync_playwright
        eng._ensure_bundle(prefer_slim=True)
        with sync_playwright() as p:
            b = _launch(p)
            bctx = None
            loi = []
            try:
                bctx = b.new_context(device_scale_factor=active_ctx.scale)
                exca_pg, preview_pg = _init_browser_pages(bctx, GOC_WEB, eng, loi, cot=active_ctx.cot)
                rec = _run_with_pages(exca_pg, preview_pg, bctx=bctx)
            finally:
                if bctx is not None:
                    try:
                        bctx.close()
                    except Exception:
                        pass
                try:
                    b.close()
                except Exception:
                    pass

    if not quiet:
        print(f"{'✗' if not rec['ok'] else '✓'} {name}: {rec.get('elements', 0)} elements · "
              f"{rec.get('width', 0):.0f}×{rec.get('height', 0):.0f} · scale {rec.get('scale', 1):.2f}× · "
              f"smallest text {rec.get('smallestText', 0)}px")
        for c in rec.get('errors', []):
            print('  ✗', c)
        for w_msg in rec.get('warnings', []):
            print('  •', w_msg)
    return rec


# ───────────────────────── Unified CLI Option Parsing & Main ─────────────────────────
CO = {
    # Single-value options
    '--out': 1, '--col': 1, '--lib': 1, '--lang': 1, '--extract-labels': 1, '--page': 1,
    '--title': 1, '--caption': 1, '--source': 1, '--style': 1, '--target': 1, '--scale': 1,
    '--palette': 1, '--color-mode': 1, '--canvas-bg': 1, '--variant': 1, '--surface': 1, '--elevation': 1, '--font-preset': 1, '--from': 1, '--emit-spec': 1, '--port': 1, '--config': 1,
    '--daemon-idle-timeout': 1, '--daemon-socket': 1,
    '--assets-dir': 1, '--md-format': 1, '--md-dialect': 1,
    '--diff-title': 1, '--sync-layout': 1, '--fix-rounds': 1, '--animate-mode': 1,
    '--scan': 1, '--scan-max-modules': 1, '--scan-diagrams': 1,
    '--upgrade-dir': 1, '--max-preview': 1,
    '--pptx-theme': 1, '--pptx-aspect': 1, '--anim-delay': 1, '--anim-theme': 1,
    '--visual-tol': 1, '--visual-max-diff': 1,
    '--out-diff-dir': 1, '--visual-diff-threshold': 1,
    # Multi-value / optional-value options
    '--diff': 'diff',
    '--diff-git': 'diff-git',
    '--animate': 'animate',
    '--emit-dsl': 'emit-dsl',
    '--visual-diff': 'visual-diff',
    '--visual-diff-dir': 'visual-diff-dir',
    # Boolean flags
    '--explain': 0, '--icons': 0, '--presets': 0, '--check': 0, '--open': 0, '--no-config': 0,
    '--transparent': 0, '--frameless': 0, '--standalone-svg': 0, '--interactive': 0,
    '--validate': 0, '--dry-run': 0, '--strict': 0, '--watch': 0, '--studio': 0,
    '--svg-only': 0, '--no-png': 0, '--json': 0,
    '--fix': 0, '--fix-in-place': 0, '--in-place': 0, '--fix-aggressive': 0,
    '--daemon': 0, '--daemon-start': 0, '--daemon-stop': 0, '--daemon-status': 0,
    '--sync-md': 0, '--include-mermaid': 0, '--force': 0, '--collapse-source': 0,
    '--diff-hide-unchanged': 0,
    '--no-sync-size': 0, '--detach-relative': 0, '--no-pin-dag': 0,
    '--steps': 0, '--steps-dim': 0, '--steps-html': 0, '--no-steps-html': 0,
    '--steps-pptx': 0, '--steps-apng': 0, '--steps-gif': 0,
    '--scan-render': 0, '--scan-html': 0, '--audit-visual': 0, '--looks': 0,
    '--upgrade-preview': 0, '--upgrade-fix': 0, '--aws-check': 0,
}

_ANIMATE_CHOICES = frozenset({'flow', 'pulse', 'steps', 'packets'})


def _is_cli_flag(tok: str) -> bool:
    return tok.startswith('--') or tok in ('-o', '-h')


def doc_co(args):
    """Split argv into `(flags, positional_paths)`.

    Handles:
      - `-o` alias for `--out`, `--flag=value`, and `--` end-of-flags separator
      - `--diff OLD NEW` (2 args, or trailing `--diff` with 2 positional paths)
      - `--diff-git revA..revB:path` (1 arg) OR `--diff-git revA revB path` (3 args)
      - `--animate [flow|pulse|steps]` (never consumes positional spec paths like `spec.json`)
    """
    co, specs, i = {'--lib': []}, [], 0
    end_flags = False
    while i < len(args):
        a = args[i]
        if end_flags:
            specs.append(a)
            i += 1
            continue
        if a == '--':
            end_flags = True
            i += 1
            continue
        if a == '-o':
            a = '--out'
        if not a.startswith('--'):
            specs.append(a)
            i += 1
            continue
        eq_val = None
        if '=' in a:
            flag, eq_val = a.split('=', 1)
            if flag in CO and CO[flag]:
                a = flag
        if a not in CO:
            chet(f"unknown option {a}. Options: {' '.join(CO)}{VS._suggest(a, CO)}")
        spec_kind = CO[a]
        if spec_kind == 'animate':
            if eq_val is not None:
                mv = eq_val.strip().lower()
                if mv not in _ANIMATE_CHOICES:
                    chet(f"--animate '{eq_val}' is not valid. Use: flow pulse steps")
                co[a] = mv
            elif (
                i + 1 < len(args)
                and args[i + 1].strip().lower() in _ANIMATE_CHOICES
                and not pathlib.Path(args[i + 1]).is_file()
            ):
                i += 1
                co[a] = args[i].strip().lower()
            else:
                co[a] = 'flow'
        elif spec_kind == 'emit-dsl':
            if eq_val is not None:
                co[a] = eq_val or '-'
            elif i + 1 < len(args) and args[i + 1] == '-':
                i += 1
                co[a] = '-'
            elif i + 1 < len(args) and not _is_cli_flag(args[i + 1]):
                nxt = args[i + 1]
                nxt_p = pathlib.Path(nxt)
                has_more_pos = (i + 2 < len(args) and not _is_cli_flag(args[i + 2]))
                is_target_path = (
                    nxt.lower().endswith('.ve')
                    or nxt_p.is_dir()
                    or not nxt_p.is_file()
                    or bool(specs)
                    or has_more_pos
                )
                if is_target_path:
                    i += 1
                    co[a] = nxt
                else:
                    co[a] = '-'
            else:
                co[a] = '-'
        elif spec_kind in ('diff', 'visual-diff', 'visual-diff-dir'):
            if spec_kind == 'visual-diff-dir':
                pair_hint = '<baseline_dir> <candidate_dir>'
            elif spec_kind == 'visual-diff':
                pair_hint = '<baseline.png> <current.png>'
            else:
                pair_hint = '<old> <new>'
            if eq_val is not None:
                chet(f'{a} takes two paths: {a} {pair_hint}')
            if (
                i + 2 < len(args)
                and not _is_cli_flag(args[i + 1])
                and not _is_cli_flag(args[i + 2])
            ):
                co[a] = [args[i + 1], args[i + 2]]
                i += 2
            elif i + 1 < len(args) and not _is_cli_flag(args[i + 1]):
                kind_lbl = 'directory paths' if spec_kind == 'visual-diff-dir' else 'file paths'
                chet(f'{a} needs two {kind_lbl}: {a} {pair_hint}')
            else:
                co[a] = True
        elif spec_kind == 'diff-git':
            if eq_val is not None:
                co[a] = [eq_val]
            else:
                if i + 1 >= len(args) or _is_cli_flag(args[i + 1]):
                    chet('--diff-git needs <revA>..<revB>:<path> or <revA> <revB> <path>')
                first_v = args[i + 1]
                if ':' in first_v:
                    co[a] = [first_v]
                    i += 1
                elif (
                    i + 3 < len(args)
                    and not _is_cli_flag(args[i + 2])
                    and not _is_cli_flag(args[i + 3])
                ):
                    co[a] = [first_v, args[i + 2], args[i + 3]]
                    i += 3
                else:
                    co[a] = [first_v]
                    i += 1
        elif spec_kind == 1:
            if eq_val is not None:
                val = eq_val
            else:
                if i + 1 >= len(args) or _is_cli_flag(args[i + 1]):
                    chet(f'{a} needs a value' + (': the source text file. A spec with a "source" key is already checked'
                                                 ' against that file, no flag needed' if a == '--source' else ''))
                i += 1
                val = args[i]
            if a == '--lib':
                co[a].append(val)
            else:
                co[a] = val
        else:
            co[a] = True
        i += 1
    return co, specs


def main(argv: list[str] | None = None, *, help_text: str | None = None, engine_fn=None, legacy_mod=None) -> int:
    """Unified CLI entrypoint for `ve` / `scripts/ve.py` / `scripts/ve_render.py`."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or '-h' in args or '--help' in args:
        if help_text is not None:
            print(help_text)
        else:
            print(__doc__)
        return 0
    try:
        co, specs = doc_co(args)
        return chay(co, specs, engine_fn=engine_fn, legacy_mod=legacy_mod)
    except Loi as e:
        print(e, file=sys.stderr)
        return 1
