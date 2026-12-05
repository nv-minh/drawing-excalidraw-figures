"""Browser rendering, SVG post-processing, standalone/page export, watch loop, and `render_spec` API.

All rendering routines accept an explicit `ctx: RenderContext | None = None` so callers
(such as Phase P4's Live Studio or MCP server) can render diagrams cleanly in-process
without mutating module-level globals.
"""
from __future__ import annotations

import base64
import copy
import html as _html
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
from ve_core import (
    CANH_CHU,
    CANH_NEN,
    CHU_MIN,
    CHU_NEN,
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
from ve_lint import DO, _synth_conv, kich_thuoc, so_voi_nguon, soat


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


def _phuc_vu(pg):
    """Serve repo files (Excalidraw bundle, fonts, tokens) via route interception (no local HTTP port)."""
    goc = ROOT.resolve()

    def tra(route):
        f = (goc / unquote(urlparse(route.request.url).path).lstrip('/')).resolve()
        if f.is_file() and goc in f.parents:
            kieu = mimetypes.guess_type(f.name)[0] or 'application/octet-stream'
            if f.suffix in ('.js', '.mjs'):
                kieu = 'text/javascript'
            route.fulfill(body=f.read_bytes(), content_type=kieu)
        else:
            route.fulfill(status=404, body='')
    pg.route(GOC_WEB + '/**', tra)


# ───────────────────────── browser JS & HTML templates ─────────────────────────
JS_INIT_RENDERER = """async () => {
  await document.fonts.load("400 16px Nunito", 'Ăâề đư 100');
  await document.fonts.ready;
  window.__ve_render = async (sk, raw, files) => {
    const F = window.__FF.Nunito, M = window.__FF.Cascadia;
    const skGroups = {};
    for (const e of sk) {
      if (e.type === 'text') e.fontFamily = e._mono ? M : F;
      if (e.label) e.label.fontFamily = F;
      if (e.id && e.groupIds && e.groupIds.length) skGroups[e.id] = e.groupIds;
      delete e._mono;
    }
    const els = window.__conv(sk, {regenerateIds: false});
    for (const e of els) {
      if ((!e.groupIds || !e.groupIds.length) && e.id && skGroups[e.id]) e.groupIds = [...skGroups[e.id]];
    }
    const base = {angle: 0, groupIds: [], frameId: null, boundElements: null, link: null, locked: false,
                  isDeleted: false, version: 1, fillStyle: 'solid', strokeStyle: 'solid', opacity: 100,
                  backgroundColor: 'transparent', roundness: null};
    raw.forEach((r, i) => { const k = r._k; delete r._k;
      const o = Object.assign({}, base, r, {id: 'ic' + i});
      if (o.type === 'line' || o.type === 'arrow') { o.lastCommittedPoint = null; o.startArrowhead = o.startArrowhead || null;
        o.endArrowhead = o.type === 'arrow' ? (o.endArrowhead || 'arrow') : null; }
      els.push(o); });
    els.forEach((e, i) => { e.seed = 1000 + i * 37; e.versionNonce = 1; e.updated = 1; });
    const hasFiles = files && Object.keys(files).length > 0;
    const svg = await window.__toSvg({elements: els, appState: {exportBackground: false, exportPadding: 16}, files: hasFiles ? files : null});
    return {els, svg: svg.outerHTML};
  };
  return true;
}"""

JS = """async ([sk, raw, files]) => {
  if (window.__ve_render) return await window.__ve_render(sk, raw, files);
  await document.fonts.load("400 16px Nunito", 'Ăâề đư 100'); await document.fonts.ready;
  const F = window.__FF.Nunito, M = window.__FF.Cascadia;
  const skGroups = {};
  for (const e of sk) {
    if (e.type === 'text') e.fontFamily = e._mono ? M : F;
    if (e.label) e.label.fontFamily = F;
    if (e.id && e.groupIds && e.groupIds.length) skGroups[e.id] = e.groupIds;
    delete e._mono;
  }
  const els = window.__conv(sk, {regenerateIds: false});
  for (const e of els) {
    if ((!e.groupIds || !e.groupIds.length) && e.id && skGroups[e.id]) e.groupIds = [...skGroups[e.id]];
  }
  const base = {angle: 0, groupIds: [], frameId: null, boundElements: null, link: null, locked: false,
                isDeleted: false, version: 1, fillStyle: 'solid', strokeStyle: 'solid', opacity: 100,
                backgroundColor: 'transparent', roundness: null};
  raw.forEach((r, i) => { const k = r._k; delete r._k;
    const o = Object.assign({}, base, r, {id: 'ic' + i});
    if (o.type === 'line' || o.type === 'arrow') { o.lastCommittedPoint = null; o.startArrowhead = o.startArrowhead || null;
      o.endArrowhead = o.type === 'arrow' ? (o.endArrowhead || 'arrow') : null; }
    els.push(o); });
  els.forEach((e, i) => { e.seed = 1000 + i * 37; e.versionNonce = 1; e.updated = 1; });
  const hasFiles = files && Object.keys(files).length > 0;
  const svg = await window.__toSvg({elements: els, appState: {exportBackground: false, exportPadding: 16}, files: hasFiles ? files : null});
  return {els, svg: svg.outerHTML};
}"""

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


# ───────────────────────── SVG post-processing ─────────────────────────
def embed_standalone_tokens(svg, pal=None, *, ctx: RenderContext | None = None):
    """Inline light + dark CSS custom properties scoped to `svg[data-ve-fig]` so standalone SVGs
    switch themes cleanly under both `@media (prefers-color-scheme: dark)` and `[data-theme="dark"]`
    without polluting the host page's `:root`."""
    active_pal = pal if pal is not None else (ctx.palette if ctx is not None else default_palette())

    def _vars(idx):
        parts = [f'--{k}:{v[idx]}' for k, v in T.TOKENS.items()]
        parts += [f'--{k}:{v[idx]}' for k, v in T.UI_TOKENS.items() if k in ('pre-bg', 'pre-fg', 'lit-dark', 'lit-light', 'line-strong')]
        parts += [f'--{k}:{v[idx]}' for k, v in T.FILL_TOKENS.items()]
        return ';'.join(parts)

    css = (f'svg[data-ve-fig]{{{_vars(0)}}}'
           f'@media (prefers-color-scheme:dark){{svg[data-ve-fig]{{{_vars(1)}}}}}'
           f'[data-theme="dark"] svg[data-ve-fig],svg[data-ve-fig][data-theme="dark"]{{{_vars(1)}}}')
    pal_css = VS.palette_css(active_pal, scoped_svg=True)
    if pal_css:
        css += pal_css

    def _inject(m):
        tag = m.group(1)
        if 'data-ve-fig' not in tag:
            tag = tag[:-1] + ' data-ve-fig="1">'
        return f'{tag}<style>{css}</style>'

    return re.sub(r'(<svg\b[^>]*>)', _inject, svg, count=1)


_MASK_RE = re.compile(r'<mask id="[^"]*">.*?</mask>', re.S)
_RECT_RE = re.compile(r'<rect\b([^>]*)>(?:</rect>)?')


def mask_rects_to_paths(svg):
    """Convert <rect> inside <mask> to <path> with vertical padding on label holes."""
    def rect_to_path(m):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(1)))
        x, y = float(a.get('x', 0)), float(a.get('y', 0))
        w, h = float(a.get('width', 0)), float(a.get('height', 0))
        if a.get('fill') == 'var(--pre-bg)':
            y -= 2
            h += 4
        extra = ''.join(f' {k}="{a[k]}"' for k in ('fill', 'opacity') if k in a)
        return f'<path d="M{x:g} {y:g}h{w:g}v{h:g}h{-w:g}Z"{extra}></path>'
    return _MASK_RE.sub(lambda m: _RECT_RE.sub(rect_to_path, m.group(0)), svg)


_TEXT_G_RE = re.compile(r'<g((?: [\w-]+="[^"]*")*?) transform="translate\(([-\d.e]+) ([-\d.e]+)\) rotate\(0 [^)]*\)"'
                        r'((?: [\w-]+="[^"]*")*)>((?:<text\b[^>]*>.*?</text>)+)</g>', re.S)
_CODE_G_RE = re.compile(r'<g stroke-linecap="round" transform="translate\(([-\d.e]+) ([-\d.e]+)\) rotate\(0 ([-\d.e]+) ([-\d.e]+)\)">'
                        r'(?=<path[^>]*fill="var\(--pre-bg\)")')


def code_bg_rects(svg):
    """Bake unrotated text-group translates into text x/y and place an inset `--pre-bg` <rect> under each code block."""
    def text_abs(m):
        tx, ty = float(m.group(2)), float(m.group(3))

        def move(t):
            t = re.sub(r'(<text\b[^>]*?\s)x="([-\d.e]+)"', lambda k: f'{k.group(1)}x="{float(k.group(2)) + tx:g}"', t, count=1)
            return re.sub(r'(<text\b[^>]*?\s)y="([-\d.e]+)"', lambda k: f'{k.group(1)}y="{float(k.group(2)) + ty:g}"', t, count=1)
        return f'<g{m.group(1)}{m.group(4)}>' + re.sub(r'<text\b[^>]*>', lambda k: move(k.group(0)), m.group(5)) + '</g>'

    def rect(m):
        x, y, w, h = float(m.group(1)), float(m.group(2)), 2 * float(m.group(3)), 2 * float(m.group(4))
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


TRANG = """<!doctype html><html lang="%(lang)s"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>%(title)s</title>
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


def trang(hinh, out, title, caption, lang, pal=None, *, ctx: RenderContext | None = None):
    """One self-contained HTML page holding every rendered figure, each with prefixed SVG IDs."""
    active_pal = pal if pal is not None else (ctx.palette if ctx is not None else default_palette())
    cot_val = ctx.cot if ctx is not None else COT
    pal_css = VS.palette_css(active_pal)
    figs = []
    for n, (ten, svg, w, cap) in enumerate(hinh, 1):
        svg = re.sub(r'(\bid="|url\(#|href="#)', lambda m, n=n: f'{m.group(1)}h{n}-', svg)
        svg = svg.replace('<svg ', f'<svg style="max-width:{w:.0f}px" ', 1)
        nhan = f'<b>{"Hình" if lang == "vi" else "Figure"} {n}.</b> ' + _html.escape(cap) if cap else ''
        figs.append(f'<figure id="{_html.escape(ten)}">{svg}' + (f'<figcaption>{nhan}</figcaption>' if nhan else '') + '</figure>')
    head = (f'<h1>{_html.escape(title)}</h1>\n' if title else '') + (f'<p class="lead">{_html.escape(caption)}</p>\n' if caption else '')
    return TRANG % {'lang': lang, 'title': _html.escape(title or out.stem), 'col': cot_val + 66,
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
def kiem_tra(*, engine_fn=None):
    """`ve.py --check`: verify Python, Node, fonts/tokens, Playwright, bundle freshness, and Chromium."""
    tot = True

    def dong(ok, msg, fix=''):
        nonlocal tot
        tot = tot and ok
        print(('✓ ' if ok else '✗ ') + msg + (f'\n    fix: {fix}' if fix and not ok else ''))

    dong(sys.version_info >= (3, 11), f'Python {sys.version.split()[0]} at {sys.executable} (3.11+)',
         'install Python 3.11 or newer')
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
    dong(node_ok, f'Node.js {node_ver} (>= 20.11)', 'install Node.js 20.11 or newer')
    for f, ten in ((ROOT / 'assets' / 'fonts' / 'fonts.css', 'fonts'), (ROOT / 'dist' / 'assets' / 'tokens.css', 'color tokens')):
        dong(f.exists(), f'{ten}: {f}', 'these ship with the repo: clone it again or `git checkout -- .`')
    try:
        from importlib.metadata import version
        import playwright  # noqa: F401
        dong(True, f'Playwright {version("playwright")}')
    except ImportError:
        dong((ROOT / '.cache' / 've.bundle.js').exists(), f"Excalidraw slim bundle: {ROOT / '.cache' / 've.bundle.js'}",
             'build it once with `npm install && npm run bundle`')
        dong(False, 'Playwright is not installed for this Python', INSTALL)
        return 1
    eng = (engine_fn or _engine)()
    ve_fresh = not eng._bundle_stale(eng.VE_BUNDLE)
    if not eng.VE_BUNDLE.exists():
        dong(False, f'Excalidraw slim bundle missing: {eng.VE_BUNDLE}', 'build it once with `npm install && npm run bundle`')
    else:
        dong(ve_fresh, f'Excalidraw slim bundle (fresh): {eng.VE_BUNDLE}' if ve_fresh else f'Excalidraw slim bundle is stale: {eng.VE_BUNDLE}',
             'rebuild with `npm run bundle`')
    dong(eng.BUNDLE.exists(), f'Excalidraw full bundle: {eng.BUNDLE}',
         'build it once with `npm install && npm run bundle`')
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            _launch(p).close()
        dong(True, 'a browser starts (Playwright Chromium, else the installed Chrome or Edge)')
    except Loi:
        dong(False, 'no browser: Playwright has no Chromium and no Chrome or Edge is installed',
             f'{sys.executable} -m playwright install chromium')
    except Exception as e:
        dong(False, f'Chromium does not start: {str(e)[:200]}',
             f'{sys.executable} -m playwright install --with-deps chromium   (Linux: needs sudo for system libraries)')
    print('ready: render with `ve.py <spec.json>`' if tot else 'not ready: run the fix lines above, then `ve.py --check` again')
    return 0 if tot else 1


# ───────────────────────── single-figure render `ve()` ─────────────────────────
def ve(pg, base, ten, els, ra, strat=None, nguon=None, them_nhac=(), *,
       preview_pg=None, strict=False, precomputed=None, json_records=None,
       ctx: RenderContext | None = None, engine_fn=None):
    """Render one compiled figure to `.excalidraw`, `.svg`, and (unless `svg_only`) light/dark PNGs."""
    active = ctx if ctx is not None else RenderContext()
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
        if active.transparent_png or active.frameless_png:
            bg_val = 'transparent' if active.transparent_png else 'var(--paper)'
            layout_css = (f'body{{margin:0;background:{bg_val}}}#fig{{width:{cot_val}px;margin:0;padding:12px;'
                          f'background:{bg_val};border:none;border-radius:0}}'
                          f'#fig svg{{display:block;width:100%;height:auto;max-width:{int(w)}px;margin:0 auto}}')
        else:
            layout_css = (f'body{{margin:0;background:var(--bg)}}#fig{{width:{cot_val}px;margin:16px;padding:16px;'
                          f'background:var(--paper);border:1px solid var(--line);border-radius:12px}}'
                          f'#fig svg{{display:block;width:100%;height:auto;max-width:{int(w)}px;margin:0 auto}}')
        preview_pg.evaluate("""async ([svg, palCss, layoutCss]) => {
          document.getElementById('ve-pal').textContent = palCss;
          document.getElementById('ve-layout').textContent = layoutCss;
          document.getElementById('fig').innerHTML = svg;
          document.documentElement.dataset.theme = 'light';
          await document.fonts.ready;
          await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
        }""", [svg, pal_css, layout_css])
        do = preview_pg.evaluate(DO)
        if not active.svg_only:
            preview_pg.locator('#fig').screenshot(path=str(ra / f'{ten}-light.png'), omit_background=active.transparent_png)
            preview_pg.evaluate("""async () => {
              document.documentElement.dataset.theme = 'dark';
              await document.fonts.ready;
              await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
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
            pg.evaluate("s => { document.getElementById('k').innerHTML = s }", svg)
            pg.evaluate("""async () => {
              await Promise.all([
                document.fonts.load("16px 'Patrick Hand'"),
                document.fonts.load("15px 'IBM Plex Mono'"),
                document.fonts.load('400 16px Nunito', 'Ăâề đư'),
                document.fonts.load('600 16px Nunito', '0123456789')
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
    if do['nho'] < CHU_MIN:
        cung.append(f"smallest text {do['nho']}px (“{do['nhoTxt']}”) is below the {CHU_MIN}px limit: figure is {w:.0f} wide, "
                    f"stack it vertically or split the figure, do not shrink the text")
    elif do['nho'] < CHU_NEN:
        nhac.append(f"smallest text {do['nho']}px (“{do['nhoTxt']}”): readable but tight. Figure is {w:.0f} wide, try to make it narrower")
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
        print(f"{'✗' if not is_ok else '✓'} {ten}: {len(r['els'])} elements · {w:.0f}×{h:.0f} · scale {ty:.2f}× · smallest text {do['nho']}px")
        for c in cung:
            print('  ✗', c)
        for c in nhac:
            print('  •', c)
        if active.svg_only:
            print(f'  → SVG: {svg_path}')
        else:
            print(f'  → LOOK: {ra / (ten + "-light.png")}')
            print(f'          {ra / (ten + "-dark.png")}')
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
                  preloaded_spec: dict | None = None):
    """Single-pass JSON parse + schema validation + `nap` + `dung` completely without Chromium."""
    schema_warns = []
    ve_mod = schema_mod if schema_mod is not None else _vc
    try:
        if preloaded_spec is not None:
            spec = copy.deepcopy(preloaded_spec)
        else:
            try:
                spec = json.loads(src.read_text(encoding='utf-8'))
            except OSError as e:
                chet(f'failed to read {src.name}: {e}')
            except json.JSONDecodeError as e:
                chet(f'not valid JSON: {e}')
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
        precomputed = dung(els, ctx=job_ctx)
        return {
            'ok': True, 'src': src, 'spec': spec, 'els': els, 'cap': cap,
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
        print(f"{'✗' if not is_ok else '✓'} {ten}: {len(sk) + len(raw)} elements · validated (dry-run)", file=out_stream)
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
        spec = json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        return seen
    if isinstance(spec, dict):
        if isinstance(spec.get('extends'), str):
            _watch_deps(p.parent / spec['extends'], lang=None, seen=seen)
        if isinstance(spec.get('source'), str):
            seen.add((p.parent / spec['source']).resolve())
        pv = spec.get('palette')
        if isinstance(pv, str) and pv not in VS.PALETTES:
            pp = pathlib.Path(pv)
            if not pp.is_file():
                pp = p.parent / pv
            if pp.is_file():
                seen.add(pp.resolve())
    return seen


def _mtimes(paths):
    out = {}
    for p in paths:
        try:
            out[p] = p.stat().st_mtime_ns
        except OSError:
            out[p] = 0
    return out


def _init_browser_pages(bctx, base, eng, loi, *, cot: int = COT):
    """Initialize persistent `exca_pg` (loads VE_PAGE once) and `preview_pg` (loads XEM_SHELL + 4 fonts once)."""
    _phuc_vu(bctx)
    exca_pg = bctx.new_page()
    exca_pg.on('pageerror', lambda e: loi.append(str(e)))
    ve_html = eng.VE_PAGE if eng.VE_BUNDLE.exists() else eng.PAGE
    exca_pg.route('**/__ve.html', lambda r: r.fulfill(body=ve_html, content_type='text/html'))
    exca_pg.goto(base + '/__ve.html')
    exca_pg.wait_for_function('window.__ready === true', timeout=90000)
    exca_pg.evaluate(JS_INIT_RENDERER)

    preview_pg = bctx.new_page()
    preview_pg.on('pageerror', lambda e: loi.append(str(e)))
    preview_pg.route('**/__xem_shell.html', lambda r: r.fulfill(body=XEM_SHELL, content_type='text/html'))
    preview_pg.set_viewport_size({'width': cot + 66, 'height': 400})
    preview_pg.goto(base + '/__xem_shell.html')
    preview_pg.evaluate("""async () => {
      await Promise.all([
        document.fonts.load("16px 'Patrick Hand'"),
        document.fonts.load("15px 'IBM Plex Mono'"),
        document.fonts.load('400 16px Nunito', 'Ăâề đư'),
        document.fonts.load('600 16px Nunito', '0123456789')
      ]);
      await document.fonts.ready;
      return true;
    }""")
    return exca_pg, preview_pg


def chay(co, specs, *, ctx: RenderContext | None = None, engine_fn=None, legacy_mod=None):
    """Execute a CLI-parsed flag dict `co` over `specs`.

    When `ctx` is supplied explicitly, module globals on `legacy_mod` are never touched.
    """
    sync_legacy = legacy_mod is not None and ctx is None
    cli_col = None
    if co.get('--col'):
        if not str(co['--col']).isdigit():
            chet(f"--col takes a width in px, got '{co['--col']}'")
        cli_col = int(co['--col'])
        if sync_legacy:
            legacy_mod.COT = cli_col
    if co.get('--style') and co['--style'] not in STYLES:
        chet(f"--style '{co['--style']}' is not valid. Use: {' '.join(STYLES)}")
    if co.get('--target') and co['--target'] not in TARGETS:
        chet(f"--target '{co['--target']}' is not valid. Use: {' '.join(TARGETS)}")
    scale = ctx.scale if ctx is not None else 1.0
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
    svg_only = bool(co.get('--svg-only') or co.get('--no-png') or (ctx.svg_only if ctx is not None else False))
    if sync_legacy:
        legacy_mod.SVG_ONLY = svg_only
    dry_run = bool(co.get('--validate') or co.get('--dry-run'))
    strict = bool(co.get('--strict'))
    json_mode = bool(co.get('--json'))
    watch_mode = bool(co.get('--watch'))
    studio_mode = bool(co.get('--studio'))
    import_fmt = co.get('--from')
    emit_spec = co.get('--emit-spec')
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
    if co.get('--presets'):
        print(VC.format_presets_cli())
        return 0
    if co.get('--icons'):
        lg = VC._nap_logos().get('icons', {})
        ic = _nap_icon(libs=eff_libs)
        print(f'{len(lg)} brand SVG logos (assets/tech-logos.json):\n'
              + '\n'.join(f"  {k:28} {v.get('src', '')}" for k, v in sorted(lg.items())))
        print(f'\n{len(ic)} hand-drawn vector icons (assets/icons.json):\n'
              + '\n'.join(f"  {k:28} {v.get('src', '')}" for k, v in sorted(ic.items())))
        return 0
    if co.get('--check'):
        return kiem_tra(engine_fn=engine_fn)
    if not specs:
        chet('no spec file given: ve.py <spec.json> [...]')
    for a in specs:
        if not pathlib.Path(a).is_file():
            chet(f'spec file not found: {a}')
    if co.get('--extract-labels'):
        for a in specs:
            rut_nhan(pathlib.Path(a).resolve(), co['--extract-labels'])
        return 0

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

    lang = co.get('--lang')
    ra = pathlib.Path(co['--out']).resolve() if co.get('--out') else None
    targets_list = []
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
                print(f'  • duplicate output stem "{ten}" in {out}: writing {src} as "{alt}" to avoid overwriting')
            ten = alt
        seen_out.add((out, ten))
        targets_list.append((src, out, ten))

    imported_specs: dict[pathlib.Path, dict] = {}
    emit_to_stdout = emit_spec == '-'
    if emit_spec and not import_fmt:
        chet('--emit-spec requires --from <mermaid|compose|sql|auto>')
    if emit_to_stdout and json_mode:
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
            if emit_to_stdout:
                out_obj = emitted_payloads[0][1] if len(emitted_payloads) == 1 else [p[1] for p in emitted_payloads]
                print(json.dumps(out_obj, ensure_ascii=False, indent=2))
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

    json_records = [] if json_mode else None
    schema_mod = legacy_mod if legacy_mod is not None else _vc

    # Pre-flight: parse JSON, validate schema, resolve `extends`, and run `dung` BEFORE launching Chromium!
    if not watch_mode:
        jobs = [(src, out, ten, _prepare_spec(src, co, cli_col, cli_pal, lang, strict,
                                              scale=scale, svg_only=svg_only, libs=eff_libs,
                                              base_ctx=ctx, schema_mod=schema_mod,
                                              preloaded_spec=imported_specs.get(src)))
                for src, out, ten in targets_list]
        if dry_run:
            ok = True
            dry_stream = sys.stderr if emit_to_stdout else sys.stdout
            for _src, _out, ten, job in jobs:
                if sync_legacy and job['ok']:
                    apply_ctx_to_module(job['ctx'], legacy_mod)
                ok = _dry_run_job(job, ten, strict, json_records, stream=dry_stream) and ok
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
                        print(f'✗ {ten}: {err}')
                    for w in job['warnings']:
                        print(f'  • {w}')
            if json_mode:
                print(json.dumps(json_records, ensure_ascii=False, indent=2))
            return 1

    eng = (engine_fn or _engine)()
    from playwright.sync_api import sync_playwright
    eng._ensure_bundle(prefer_slim=True)
    ok, hinh, xem = True, [], []
    base = GOC_WEB
    init_cot = cli_col if cli_col is not None else (ctx.cot if ctx is not None else COT)
    last_ctx = ctx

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
                                        base_ctx=ctx, schema_mod=schema_mod,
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
                        ve(exca_pg, base, ten, job['els'], out, job['strat'], job['nguon'], job['them_nhac'],
                           preview_pg=preview_pg, strict=strict, precomputed=job['precomputed'],
                           ctx=job['ctx'], engine_fn=engine_fn)
                    except Loi as e:
                        print(f'✗ {ten}: {str(e)[2:]}')
                    except Exception as e:
                        print(f'✗ {ten}: {type(e).__name__}: {str(e)[:300]}' + (f' | {loi[-1][:200]}' if loi else ''))

                last_mt = {}
                for src, out, ten in targets_list:
                    _render_watch_one(src, out, ten)
                    last_mt[src] = _mtimes(_watch_deps(src, lang, cli_palette=cli_pal_file))
                print(f'▸ watching {len(targets_list)} spec(s) for changes (Ctrl+C to stop)')
                try:
                    while True:
                        time.sleep(0.25)
                        for src, out, ten in targets_list:
                            cur = _mtimes(_watch_deps(src, lang, cli_palette=cli_pal_file))
                            if cur != last_mt[src]:
                                last_mt[src] = cur
                                _render_watch_one(src, out, ten)
                except KeyboardInterrupt:
                    print('\n✓ watch stopped')
                return 0

            for src, out, ten, job in jobs:
                out.mkdir(parents=True, exist_ok=True)
                try:
                    job_ctx = job['ctx']
                    last_ctx = job_ctx
                    if sync_legacy:
                        apply_ctx_to_module(job_ctx, legacy_mod)
                    good, svg, w = ve(exca_pg, base, ten, job['els'], out, job['strat'], job['nguon'], job['them_nhac'],
                                      preview_pg=preview_pg, strict=strict, precomputed=job['precomputed'],
                                      json_records=json_records, ctx=job_ctx, engine_fn=engine_fn)
                    if json_records is not None and json_records:
                        json_records[-1]['spec'] = str(src)
                    ok = good and ok
                    hinh.append((ten, svg, w, job['cap']))
                    if not job_ctx.svg_only:
                        xem += [out / f'{ten}-light.png', out / f'{ten}-dark.png']
                except Loi as e:
                    msg = str(e)[2:] if str(e).startswith('✗ ') else str(e)
                    if json_records is not None:
                        json_records.append({
                            'spec': str(src), 'name': ten, 'ok': False, 'dryRun': False,
                            'elements': 0, 'errors': [msg], 'warnings': [], 'outputs': {},
                        })
                    else:
                        print(f'✗ {ten}: {msg}')
                    ok = False
                except Exception as e:
                    msg = f'{type(e).__name__}: {str(e)[:300]}' + (f' | {loi[-1][:200]}' if loi else '')
                    if json_records is not None:
                        json_records.append({
                            'spec': str(src), 'name': ten, 'ok': False, 'dryRun': False,
                            'elements': 0, 'errors': [msg], 'warnings': [], 'outputs': {},
                        })
                    else:
                        print(f'✗ {ten}: {msg}')
                    ok = False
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
                    print(f'✓ page with {len(hinh)} figure{"s" if len(hinh) > 1 else ""}: {f}')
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
                dry_run: bool = False, strict: bool = False, base_dir=None,
                lang: str | None = None, labels: dict | None = None,
                source=None, quiet: bool = True, engine_fn=None, _pages=None) -> dict:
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

    eff_libs = list(ctx.libs) if ctx is not None else []
    schema_errs, schema_warns = _validate_spec_with_libs(
        spec_dict, _vc, strict_keys=strict, base_dir=eff_base, libs=eff_libs
    )
    try:
        active_ctx = ctx.copy() if ctx is not None else RenderContext.from_spec(spec_dict, base_dir=eff_base)
        if standalone:
            active_ctx = active_ctx.copy(standalone_svg=True)
    except Loi as e:
        msg = str(e)[2:] if str(e).startswith('✗ ') else str(e)
        return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                'errors': schema_errs + [msg], 'warnings': schema_warns, 'svg': None, 'outputs': {}, 'ctx': ctx}

    if schema_errs:
        return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                'errors': schema_errs, 'warnings': schema_warns, 'svg': None, 'outputs': {}, 'ctx': active_ctx}

    try:
        built = build_spec(src_path if src_path is not None else spec_dict, ctx=active_ctx,
                           base_dir=eff_base, lang=lang, labels=labels, strict=strict, validate=False)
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
            fp = pathlib.Path(source)
            if not fp.is_file():
                return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                        'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                        'errors': [f'source file not found: {source}'], 'warnings': built['warnings'],
                        'svg': None, 'outputs': {}, 'ctx': active_ctx}
            nguon = (fp.read_text(encoding='utf-8', errors='replace'), fp.name)
    elif spec_dict.get('source') and eff_base is not None:
        fp = eff_base / spec_dict['source']
        if not fp.is_file():
            return {'ok': False, 'name': name, 'dryRun': dry_run, 'elements': 0,
                    'style': active_ctx.style, 'palette': active_ctx.palette.get('name', 'default'),
                    'errors': [f'source file not found: {fp}'], 'warnings': built['warnings'],
                    'svg': None, 'outputs': {}, 'ctx': active_ctx}
        nguon = (fp.read_text(encoding='utf-8', errors='replace'), fp.name)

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
            json_records=records, ctx=active_ctx, engine_fn=engine_fn,
        )
        rec = dict(records[-1]) if records else {'ok': is_ok, 'name': name, 'outputs': {}}
        svg_final = embed_standalone_tokens(svg_raw, pal=active_ctx.palette, ctx=active_ctx) if active_ctx.standalone_svg else svg_raw
        rec['svg'] = svg_final
        rec['ctx'] = active_ctx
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
