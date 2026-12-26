"""Linting, reading-path checks, text-width estimation, size/source checks, and browser audit script.

All style- and target-dependent checks (`soat`, `ngang_ve`, `kich_thuoc`) accept an optional
`ctx: RenderContext | None = None` so they run cleanly without reading module globals.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
from typing import Any

import ve_core as _vc
from ve_core import (
    ACCENT,
    CANH_NEN,
    CHU_MIN,
    CHU_NEN,
    LE_XUAT,
    LIT,
    MAN_CAO,
    MAN_RONG,
    MAU,
    RenderContext,
    SHAPES,
    STRATEGIES,
    T,
    VC,
    VCONN,
    _cat_doan_hcn,
    _duong,
    _tuong_phan,
    _xuyen,
    resolve_color_token,
    rong_chu,
)
import ve_aws_rules as _var
import ve_metrics as _vm


# ───────────────────────── Structured Diagnostics ─────────────────────────
DIAGNOSTIC_CODES: tuple[str, ...] = (
    'TEXT_OVERFLOW',
    'ARROW_TOO_SHORT',
    'ARROW_CROSS_SHAPE',
    'ARROW_CROSS_TEXT',
    'ARROW_CROSS_ARROW',
    'ARROW_PARALLEL_OVERLAP',
    'ROUTE_SLIDE',
    'BOX_OVERLAP',
    'LABEL_COLLISION',
    'OVERSIZED_WIDTH',
    'SMALL_FONT',
    'MISSING_ARROWHEAD',
    'BAD_COORD',
    'OVERFLOW_CANVAS',
    'GENERIC_WARNING',
    'GENERIC_ERROR',
    *_var.AWS_DIAGNOSTIC_CODES,
)


@dataclass(frozen=True)
class Diagnostic:
    """Structured lint finding emitted alongside legacy `(cung, nhac)` message lists."""
    code: str
    severity: str
    element_id: str | None = None
    target_id: str | None = None
    message: str = ''
    patch: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            'code': self.code,
            'severity': self.severity,
            'element_id': self.element_id,
            'target_id': self.target_id,
            'message': self.message,
            'patch': dict(self.patch) if self.patch is not None else None,
        }


# Browser-side DOM measurement script injected on preview page to verify font scaling & frame bounds
DO = """() => {
  const s = document.querySelector('#fig svg, #k svg'), k = s.getBoundingClientRect(), bad = [];
  const vbW = (s.viewBox && s.viewBox.baseVal && s.viewBox.baseVal.width) || k.width || 1;
  const ty = k.width / vbW; let nho = Infinity, nhoTxt = '';
  for (const t of s.querySelectorAll('text')) { const r = t.getBoundingClientRect();
    const fs = parseFloat(t.getAttribute('font-size') || 20) * ty;
    if (fs < nho) { nho = fs; nhoTxt = t.textContent.slice(0, 24); }
    if (r.left < k.left - 1 || r.right > k.right + 1) bad.push(t.textContent.slice(0, 30)); }
  return {nho: nho === Infinity ? 99 : Math.round(nho * 10) / 10, nhoTxt, bad};
}"""


def _is_curved_3pt(pts, spec) -> bool:
    if len(pts) != 3 or not isinstance(spec, dict) or spec.get('sharp'):
        return False
    if 'smooth' in spec:
        return bool(spec['smooth'])
    return bool(spec.get('bend')) or ('points' not in spec)


def _sample_arrow_pts(pts, spec):
    """The line of an arrow as it is drawn: a bent one in short chords."""
    return VCONN.drawn_line(pts, _is_curved_3pt(pts, spec))


def _goi_y_duong_dict(e, A, B, than) -> dict[str, Any] | None:
    """Try the usual detours on a crossing `from`/`to` arrow and return the first clean patch dict."""
    goc = {k: v for k, v in e.items() if k not in ('route', 'shift', 'bend', 'clearance')}
    thu = [{'route': r} for r in ('hvh', 'vhv', 'hv', 'vh')]
    thu += [{'bend': d} for d in (40, -40, 80, -80, 140, -140)]
    thu += [{'route': r, 'shift': d} for r in ('hvh', 'vhv') for d in (-60, 60, -120, 120)]
    thu += [{'route': r} for r in ('u-top', 'u-bottom', 'u-left', 'u-right')]
    for t in thu:
        cand = dict(goc, **t)
        pts, sharp = _duong(cand, A, B)
        if sharp:
            cand['sharp'] = True
        if not _xuyen(_sample_arrow_pts(pts, cand), A, B, than, co=-10):
            return dict(t)
    return None


def _goi_y_duong(e, A, B, than):
    """Try the usual detours on a crossing `from`/`to` arrow and name the first one that crosses nothing,
    as the exact spec text to add, so the nudge says where the fix is instead of only that there is a problem."""
    t = _goi_y_duong_dict(e, A, B, than)
    if t is None:
        return None
    return ', '.join(f'"{k}": {json.dumps(v)}' for k, v in t.items())


def _ra_vao_coords(f, s) -> list[tuple[str, float]]:
    """Return suggested `(axis, coord)` positions that place free text `f` fully outside or inside shape `s`."""
    m = 6
    if f['y'] < s['y'] < f['y'] + f['height']:
        return [('y', round(s['y'] - f['height'] - m, 1)), ('y', round(s['y'] + m, 1))]
    yb = s['y'] + s['height']
    if f['y'] < yb < f['y'] + f['height']:
        return [('y', round(yb + m, 1)), ('y', round(yb - f['height'] - m, 1))]
    if f['x'] < s['x'] < f['x'] + f['width']:
        return [('x', round(s['x'] - f['width'] - m, 1)), ('x', round(s['x'] + m, 1))]
    return [('x', round(s['x'] + s['width'] + m, 1)), ('x', round(s['x'] + s['width'] - f['width'] - m, 1))]


def _ra_vao(f, s):
    """Where free text f can go to sit fully inside or fully outside the shape s whose border it crosses."""
    m = 6
    if f['y'] < s['y'] < f['y'] + f['height']:
        return f"y≈{s['y'] - f['height'] - m:.0f} puts it above, y≈{s['y'] + m:.0f} inside"
    yb = s['y'] + s['height']
    if f['y'] < yb < f['y'] + f['height']:
        return f"y≈{yb + m:.0f} puts it below, y≈{yb - f['height'] - m:.0f} inside"
    if f['x'] < s['x'] < f['x'] + f['width']:
        return f"x≈{s['x'] - f['width'] - m:.0f} puts it left, x≈{s['x'] + m:.0f} inside"
    return f"x≈{s['x'] + s['width'] + m:.0f} puts it right, x≈{s['x'] + s['width'] - f['width'] - m:.0f} inside"


def _mono_that(e):
    """Free `mono` text as the SVG draws it. Excalidraw measures it in Cascadia at ~0.50em per glyph,
    but the SVG swaps in IBM Plex Mono at 0.60em."""
    if e['type'] != 'text' or e.get('containerId') or e.get('fontFamily') != 3:
        return e
    w = _vm.est_text_width(str(e['text']), size=float(e['fontSize']), mono=True)
    d = w - e['width']
    if d <= 0:
        return e
    lech = {'center': d / 2, 'right': d}.get(e.get('textAlign'), 0)
    return dict(e, width=w, x=e['x'] - lech)


# ───────────────────────── strategy and reading path ─────────────────────────
PAYLOAD = [(re.compile(r'([A-Za-z0-9])\1{15,}'), 'a run of 16+ identical characters'),
           (re.compile(r'(?:\\x[0-9a-fA-F]{2}){4,}'), 'escaped bytes (\\x..)'),
           (re.compile(r'/bin/(?:ba)?sh|\bnc\s+-e\b|curl[^|\n]*\|\s*(?:ba)?sh', re.I), 'a shell command'),
           (re.compile(r'\$\{jndi:', re.I), 'a JNDI lookup string')]


def _vung(conv, khe=30):
    """Vertical regions of the figure: groups of elements separated by an empty horizontal band of `khe` units."""
    hop = []
    for e in conv:
        if e.get('isDeleted'):
            continue
        ys = [e['y'] + q[1] for q in e['points']] if e.get('points') else [e['y'], e['y'] + e.get('height', 0)]
        hop.append((min(ys), max(ys)))
    hop.sort()
    vung = []
    for a, b in hop:
        if vung and a - vung[-1][1] < khe:
            vung[-1][1] = max(vung[-1][1], b)
        else:
            vung.append([a, b])
    return vung


def duong_doc(conv, goc, lint_arrows, strat):
    """Reading-path nudges (references/visual-language.md, "Guiding the eye"). Returns (hard errors, nudges)."""
    cung, nhac = [], []
    cfg = STRATEGIES.get(strat, {})
    panels = [e for e in goc if e.get('panel')]
    chinh = [e for e in goc if e['t'] in SHAPES and not e.get('panel') and not e.get('ghost') and not e.get('under')
             and 'so' not in e and not e.get('chart') and '~' not in str(e.get('id', ''))]
    dau_mut = [q for x in lint_arrows for q in (x[2][0], x[2][-1])]
    noi = lambda pn: any(pn['x'] - 10 <= qx <= pn['x'] + pn['w'] + 10 and pn['y'] - 10 <= qy <= pn['y'] + pn['h'] + 10
                         for qx, qy in dau_mut)
    cap = lambda a, b: a is not b and abs(a['y'] - b['y']) <= 4 and abs(a['h'] - b['h']) <= 4
    if len(chinh) >= 2 and panels:
        for pn in panels:
            if not noi(pn) and not any(cap(pn, o) and noi(o) for o in panels):
                nhac.append(f"panel “{str(pn['panel'])[:28]}” at ({pn['x']:.0f},{pn['y']:.0f}) has no arrow or note to the "
                            f"part it explains: add one dashed arrow from it to that part, or drop the panel")
    so = [e['so'] for e in goc if 'so' in e] + [
        x[4]['step'] for x in lint_arrows if x[4].get('step') is not None
    ] + [
        x[4]['edgeBadge'] for x in lint_arrows if x[4].get('edgeBadge') is not None and x[4].get('step') is None
    ]
    so_int = sorted(int(n) for n in so if str(n).isdigit())
    if len(so_int) >= 2:
        thieu = sorted(set(range(so_int[0], so_int[-1] + 1)) - set(so_int))
        lap = sorted({n for n in so_int if so_int.count(n) > 1})
        if thieu:
            nhac.append(f"badges skip {', '.join(map(str, thieu))}: number the regions in one unbroken story order")
        if lap:
            nhac.append(f"badge {', '.join(map(str, lap))} is used twice: fine only if both mark the same step")
    vung = _vung(conv)
    nhieu_phan = len(vung) >= 3 or (panels and len(chinh) >= 2)
    if cfg.get('order') and nhieu_phan and not so:
        nhac.append(f"the figure has several parts ({len(vung)} regions, {len(panels)} side panels) and no badge: "
                    f"strategy '{strat}' tells a story in order, so put ① ② ③ at the top-left of each part in story order")
    if cfg.get('relation'):
        def chi_tro(a):
            return a.get('dashed') and (a.get('weight', 2) <= 1 or a.get('color', 'ink') == 'muted')
        cam = [x[4] for x in lint_arrows if x[4].get('t') == 'arrow' and not x[4].get('axis')
               and not x[4].get('legend') and not chi_tro(x[4])]
        rong = [x for x in cam if not (x.get('text') or x.get('pill') or x.get('protocol'))]
        if rong:
            nhac.append(f"{len(rong)} of {len(cam)} arrows carry no label: strategy '{strat}' needs each to say its "
                        f"relation (a verb like `làm tăng`, `cần`, or + / -), otherwise it only says \"related\"")
    if cfg.get('parts') and len(chinh) > cfg['parts']:
        nhac.append(f"{len(chinh)} main shapes, above {cfg['parts']} for strategy '{strat}': keep the 4 to 7 on the "
                    f"main claim, or split into an overview and a zoom figure")
    for t in (e for e in conv if e['type'] == 'text'):
        for rx, ten in PAYLOAD:
            if rx.search(t['text']):
                msg = (f"text “{t['text'][:30]}” contains {ten}, which works as attack input: name the class "
                       f"instead (`64 ký tự + \"=\"`, `<payload>`), SKILL.md \"Security and other sensitive topics\"")
                (cung if cfg.get('payload') == 'hard' else nhac).append(msg)
                break
    return cung, nhac


# ───────────────────────── source number verification ─────────────────────────
_SO_RE = re.compile(r'0x[0-9a-fA-F_]+|\d+(?:[ _.,]\d{3})*(?:[.,]\d+)?')


def _so(text):
    """Numbers in a text in one canonical form."""
    out = set()
    for m in _SO_RE.finditer(text):
        v = m.group(0)
        out.add(v.replace('_', '').upper() if v.lower().startswith('0x') else re.sub(r'[ _.,]', '', v))
    return out


_QUY_MO = {'nghìn': 10**3, 'ngàn': 10**3, 'k': 10**3, 'thousand': 10**3, 'triệu': 10**6, 'million': 10**6,
           'tỷ': 10**9, 'tỉ': 10**9, 'billion': 10**9}
_QUY_MO_RE = re.compile(r'(\d+(?:[.,]\d+)?)\s*(' + '|'.join(_QUY_MO) + r')(?![^\W\d_])', re.I)


def _quy_mo(text):
    """Numbers written with a scale word, as (canonical form as written, full value)."""
    out = []
    for m in _QUY_MO_RE.finditer(text):
        v = m.group(1)
        so = int(re.sub(r'[.,]', '', v)) if re.fullmatch(r'\d+[.,]\d{3}', v) else float(v.replace(',', '.'))
        out.append((re.sub(r'[.,]', '', v), str(round(so * _QUY_MO[m.group(2).lower()]))))
    return out


def _bo_qua_thuoc(conv, co=()):
    """Ids of ruler/scale text elements to skip in `--source`."""
    bo = set()
    truc, o_so = {}, {}
    for e in conv:
        if e['type'] != 'text' or e.get('isDeleted'):
            continue
        eid = str(e.get('id', ''))
        if '~idx~' in eid:
            bo.add(eid)
        elif '~tick~' in eid:
            goc, _, idx = eid.partition('~tick~')
            if idx.isdigit():
                truc.setdefault(goc, []).append((int(idx), eid, str(e.get('text', '')).strip()))
        else:
            cid, sep, idx = str(e.get('containerId') or '').rpartition('.')
            txt = str(e.get('text', '')).strip()
            if sep and cid and idx.isdigit() and re.fullmatch(r'-?\d+', txt):
                o_so.setdefault(cid, []).append((int(idx), eid, int(txt)))
    for goc, ds in truc.items():
        if len(ds) >= 3:
            ds.sort()
            for _, eid, _ in ds[1:-1]:
                bo.add(eid)
            if goc.endswith(':b') and str(len(ds)) in co:
                m0, m1 = re.search(r'(\d+)$', ds[0][2]), re.search(r'(\d+)$', ds[-1][2])
                if m0 and m1 and int(m0.group(1)) == 0 and int(m1.group(1)) == len(ds) - 1:
                    bo.add(ds[-1][1])
    for ds in o_so.values():
        if len(ds) >= 3:
            ds.sort()
            step = ds[1][2] - ds[0][2]
            if step and all(ds[k][0] == ds[0][0] + k and ds[k][2] == ds[0][2] + k * step for k in range(len(ds))):
                for _, eid, _ in ds[1:-1]:
                    bo.add(eid)
    return bo


def so_voi_nguon(conv, nguon, ten_nguon):
    """Numbers in the figure that the source text does not contain."""
    co = _so(nguon)
    co |= set(re.findall(r'\d+', nguon))
    thang = ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec')
    co |= {str(i + 1) for i, t in enumerate(thang)
           if re.search(rf'\b{t}[a-z]*\.?\s+\d{{1,2}}\b|\b\d{{1,2}}\s+{t}', nguon, re.I)}
    co |= {du for _, du in _quy_mo(nguon)}
    thuoc = _bo_qua_thuoc(conv, co)
    hinh = set()
    for e in conv:
        if e['type'] == 'text' and not e.get('isDeleted') and str(e.get('id', '')) not in thuoc:
            t = e['text']
            ket = {viet for viet, du in _quy_mo(t) if du in co}
            for dong in [t.replace('\n', ' ')]:
                if re.search(r'[×x*+/−-]\s*\d', dong):
                    for m in re.finditer(r'[=≈]\s*(' + _SO_RE.pattern + ')', dong):
                        ket |= _so(m.group(1))
            hinh |= {n for n in _so(t) - ket if len(n.lstrip('0')) >= 2 or n.startswith('0X')}
    la = sorted(hinh - co, key=lambda n: (len(n), n))
    if not la:
        return []
    return [f"{len(la)} number(s) in the figure are not in {ten_nguon}: {', '.join(la[:12])}" + (' …' if len(la) > 12 else '')
            + ". Keep one only if its arithmetic is shown in the figure (17 × 3 - 1 = 50); otherwise fix it from the source"]


# ───────────────────────── main linter `soat` ─────────────────────────
_FILL_BY_HEX = {v.lower(): k for k, v in T.FILL_LIGHT.items()}
_FILL_BY_HEX.update({v.lower(): k for k, v in LIT.items()})
_TOK_BY_HEX = {v.lower(): k for k, v in T.LIGHT.items()}
_TOK_BY_HEX.update({v.lower(): k for k, v in LIT.items()})


def _trong_da_giac(px, py, pts):
    """Ray-casting point-in-polygon test for a closed Excalidraw `line`."""
    inside = False
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def ngang_ve(e, *, style: str | None = None, ctx: RenderContext | None = None):
    """x span of the glyphs as the SVG draws them. Mono and clean/blueprint Nunito boxes are already real.
    In sketch mode, Nunito boxes are measured by Excalidraw but drawn in the narrower Patrick Hand:
    keep 0.88 of the box, anchored by align."""
    eff_style = style if style is not None else (ctx.style if ctx is not None else 'sketch')
    is_hand = bool(_vc.STYLE_PRESETS.get(eff_style, {}).get('hand_font', eff_style == 'sketch'))
    if e.get('fontFamily') == 3 or not is_hand:
        return e['x'], e['x'] + e['width']
    w = e['width'] * 0.88
    x = e['x'] + {'center': (e['width'] - w) / 2, 'right': e['width'] - w}.get(e.get('textAlign'), 0)
    return x, x + w


def _over_paper(hex_color: str, opacity: float, paper: str) -> str:
    """The color a translucent fill shows on the paper."""
    k = opacity / 100
    return '#' + ''.join(f'{round(int(hex_color[i:i + 2], 16) * k + int(paper[i:i + 2], 16) * (1 - k)):02x}' for i in (1, 3, 5))


def _role_color_nudges(spec_els: list) -> list[str]:
    """colorMode `role` allows many hues as long as each one means a single thing."""
    everything = list(_vc._iter_spec_dicts(spec_els))
    if any(e.get('t') == 'legend' for e in everything):         # the author says what the colors mean, as a diff does
        return []
    flat = [e for e in everything if e.get('t') in _vc._ROLE_SHAPES]
    by_hand = {resolve_color_token(e['color']) for e in flat if e.get('color')} & ACCENT
    meaning: dict[str, list[str]] = {}
    for label, hue in _vc.role_hues(flat).values():
        meaning.setdefault(hue, []).append(label)
    out = [f"color {hue} stands for {len(labels)} categories ({', '.join(labels)}): give each its own color, "
           f"or drop `color` and let `category` pick one" for hue, labels in meaning.items() if len(labels) > 1 and hue in by_hand]
    loose = {resolve_color_token(e['color']) for e in flat if e.get('color') and _vc.role_category(e) is None} & ACCENT
    if len(loose) > 3:
        out.append(f"{len(loose)} colors set by hand ({' '.join(sorted(loose))}) with no stated meaning: "
                   f"give each shape a `category`, which picks its color and fills the legend")
    return out


def soat(
    conv,
    hinh,
    lint_arrows,
    goc,
    sk=(),
    strat=None,
    spec_raw=None,
    *,
    ctx: RenderContext | None = None,
    diagnostics_out: list[Diagnostic] | None = None,
    compute_detours: bool = True,
):
    """Run all geometric, overlap, contrast, accent, reading-path, and semantic-shape lint rules."""
    eff_style = ctx.style if ctx is not None else 'sketch'
    cung: list[str] = []
    nhac: list[str] = []
    raw_diags: list[Diagnostic] = []

    def _add_err(
        code: str,
        msg: str,
        *,
        element_id: str | None = None,
        target_id: str | None = None,
        patch: dict[str, Any] | None = None,
    ) -> None:
        cung.append(msg)
        raw_diags.append(Diagnostic(
            code=code,
            severity='error',
            element_id=(str(element_id) if element_id is not None else None),
            target_id=(str(target_id) if target_id is not None else None),
            message=msg,
            patch=patch,
        ))

    def _add_warn(
        code: str,
        msg: str,
        *,
        element_id: str | None = None,
        target_id: str | None = None,
        patch: dict[str, Any] | None = None,
    ) -> None:
        nhac.append(msg)
        raw_diags.append(Diagnostic(
            code=code,
            severity='warning',
            element_id=(str(element_id) if element_id is not None else None),
            target_id=(str(target_id) if target_id is not None else None),
            message=msg,
            patch=patch,
        ))

    conv = [_mono_that(e) for e in conv]
    by = {e['id']: e for e in conv}
    arrow_meta: dict[str, tuple[Any, Any, dict]] = {}
    for _a, _b, _pts, _dau, _sp in lint_arrows:
        if isinstance(_sp, dict) and _sp.get('_el_id'):
            arrow_meta[str(_sp['_el_id'])] = (_a, _b, _sp)

    # 0 · Excalidraw silently GROWS a shape when its text does not fit
    for s in sk:
        c = by.get(s.get('id'))
        if c and s.get('label') and s['type'] in ('rectangle', 'ellipse', 'diamond') and s.get('strokeColor') != 'transparent':
            if c['width'] > s['width'] + 2 or c['height'] > s['height'] + 2:
                t, fs = s['label']['text'], s['label'].get('fontSize', 20)
                bt = next((e for e in conv if e['type'] == 'text' and e.get('containerId') == c['id']), None)
                quan = bt is not None and bt['text'].count('\n') > t.count('\n')
                he, pad = {'diamond': (2.0, 24), 'ellipse': (1.42, 20)}.get(s['type'], (0, 0))
                patch_p: dict[str, Any] = {'op': 'widen', 'id': s.get('id')}
                if he:
                    rong = _vm.est_text_width(t, fs, conservative=True)
                    cao = _vm.est_text_height(t, fs, line_h=1.35)
                    need_w = max(he * rong + pad, s['width'] + 6)
                    need_h = he * cao + pad
                    patch_p['needed_w'] = round(need_w)
                    patch_p['needed_h'] = round(need_h)
                    fix = (f"a {s['type']} fits its text only in its middle {'half' if he == 2 else '70%'}: "
                           f"`w` at least {he:g} × text width + {pad} = {need_w:.0f}, "
                           f"`h` at least {he:g} × lines × size × 1.35 + {pad} = {need_h:.0f}; "
                           f"or shorten the text, or break it into two lines")
                elif c['width'] <= s['width'] + 2 and quan:
                    can = max(_vm.est_text_width(t, fs, conservative=True) + 16, s['width'] + 6)
                    patch_p['needed_w'] = round(can)
                    fix = (f"the text wrapped, so widen it, not heighten it: `w` (`cw` in a cells strip) at least "
                           f"(lowercase × 0.52 + capitals × 0.65) × size + 16, and more than the current w: {can:.0f}")
                elif c['width'] <= s['width'] + 2:
                    need_h = _vm.est_text_height(t, fs, line_h=1.35) + 11
                    patch_p['needed_h'] = round(need_h)
                    fix = (f"the text did not wrap, the box is too short for its lines: `h` (`ch`) at least "
                           f"lines × size × 1.35 + 11 = {need_h:.0f}")
                else:
                    patch_p['needed_w'] = round(c['width'])
                    patch_p['needed_h'] = round(c['height'])
                    fix = "set a larger w/h"
                _add_err(
                    'TEXT_OVERFLOW',
                    f"shape '{s['id']}' grew from {s['width']:.0f}×{s['height']:.0f} to {c['width']:.0f}×{c['height']:.0f} "
                    f"because text “{s['label']['text'][:20]}” does not fit: {fix}",
                    element_id=s.get('id'),
                    patch=patch_p,
                )
            else:
                t, fs = s['label']['text'], s['label'].get('fontSize', 20)
                bt = next((e for e in conv if e['type'] == 'text' and e.get('containerId') == c['id']), None)
                if bt is not None and bt['text'].count('\n') > t.count('\n'):
                    can = max(_vm.est_text_width(t, fs, conservative=True) + 16, s['width'] + 6)
                    loi = f"text “{t[:20]}” in shape '{s['id']}' wrapped to “{bt['text'][:24]}” without growing the box"
                    patch_w = {'op': 'widen', 'id': s.get('id'), 'needed_w': round(can)}
                    if set(bt['text'].split()) - set(t.split()):
                        _add_err(
                            'TEXT_OVERFLOW',
                            f"{loi}, splitting a word: widen `w` (`cw`) to about {can:.0f}",
                            element_id=s.get('id'),
                            patch=patch_w,
                        )
                    else:
                        _add_warn(
                            'TEXT_OVERFLOW',
                            f"{loi}: widen `w` (`cw`) to about {can:.0f}, or put the `\\n` in the spec yourself",
                            element_id=s.get('id'),
                            patch=patch_w,
                        )
    # 0b · a label with a `sub` is placed as one block, which grows nothing
    for eid, h in hinh.items():
        if h.get('_need'):
            need_w, need_h = h['_need']
            _add_err(
                'TEXT_OVERFLOW',
                f"shape '{eid}' is {h['w']:.0f}×{h['h']:.0f}, but its text and `sub` need {need_w}×{need_h}: "
                f"enlarge `w`/`h`, or shorten them",
                element_id=eid,
                patch={'op': 'widen', 'id': eid, 'needed_w': need_w, 'needed_h': need_h},
            )
    # 1 · text overflows the shape that contains it
    for e in conv:
        if e['type'] == 'text' and e.get('containerId') and e['containerId'] in by:
            c = by[e['containerId']]
            if c['type'] in ('rectangle', 'ellipse', 'diamond') and c.get('strokeColor') != 'transparent':
                he = {'rectangle': 1.0, 'ellipse': 0.72, 'diamond': 0.52}[c['type']]
                if e['width'] > c['width'] * he + 2 or e['height'] > c['height'] * he + 2:
                    _add_err(
                        'TEXT_OVERFLOW',
                        f"text “{e['text'][:28]}” overflows its shape: enlarge the shape's w/h, do not shrink the font",
                        element_id=c.get('id'),
                        patch={
                            'op': 'widen',
                            'id': c.get('id'),
                            'needed_w': round((e['width'] + 10) / he),
                            'needed_h': round((e['height'] + 8) / he),
                        },
                    )
    # 2 · arrow passes through a shape (or semantic component anchor) that is not one of its two ends
    than = [h for h in hinh.values()
            if not h.get('ghost') and not h.get('under') and '~' not in str(h.get('id', ''))
            and (h['t'] in SHAPES or (h['t'] == 'anchor' and not str(h.get('id', '')).startswith('note@')
                                      and h.get('w', 0) >= 24 and h.get('h', 0) >= 24))]
    for a, b, pts, dau, spec in lint_arrows:
        raw_a, raw_b = a, b
        if a is None:
            A = {'x': pts[0][0], 'y': pts[0][1], 'w': 0, 'h': 0}
            B = {'x': pts[-1][0], 'y': pts[-1][1], 'w': 0, 'h': 0}
            a, b = f"({pts[0][0]:.0f},{pts[0][1]:.0f})", f"({pts[-1][0]:.0f},{pts[-1][1]:.0f})"
        else:
            A, B = hinh[a], hinh[b]
            for at_k, side_k in (('fromAt', 'fromSide'), ('toAt', 'toSide')):
                if spec.get(at_k) is not None and not spec.get(side_k):
                    _add_warn(
                        'GENERIC_WARNING',
                        f"arrow {a} → {b} sets {at_k} without {side_k}, so {at_k} is ignored: add {side_k}",
                        element_id=a,
                        target_id=b,
                        patch={'op': 'add_side', 'from': a, 'to': b, 'at_key': at_k, 'side_key': side_k},
                    )
            fs, ts, rt = spec.get('fromSide'), spec.get('toSide'), spec.get('route')
            if rt in ('hv', 'vh') and fs and ts:
                if fs in ('top', 'bottom') and ts in ('top', 'bottom'):
                    _add_warn(
                        'ROUTE_SLIDE',
                        f"arrow {a} → {b} uses route='{rt}' between two vertical sides ({fs}/{ts}), which slides along a border: use 'vhv'",
                        element_id=a,
                        target_id=b,
                        patch={'op': 'reroute', 'from': a, 'to': b, 'old_route': rt, 'route': 'vhv'},
                    )
                elif fs in ('left', 'right') and ts in ('left', 'right'):
                    _add_warn(
                        'ROUTE_SLIDE',
                        f"arrow {a} → {b} uses route='{rt}' between two horizontal sides ({fs}/{ts}), which slides along a border: use 'hvh'",
                        element_id=a,
                        target_id=b,
                        patch={'op': 'reroute', 'from': a, 'to': b, 'old_route': rt, 'route': 'hvh'},
                    )
        dai = sum(math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(len(pts) - 1))
        if a != b and dai < (22 if dau < 2 else 64):
            _add_warn(
                'ARROW_TOO_SHORT',
                f"arrow {a} → {b} is only {dai:.0f} long for {dau} head(s), the heads hide the line: move the two shapes "
                f"apart (each end stops 6 units off its shape, so leave {(22 if dau < 2 else 64) + 12} or more between them)",
                element_id=raw_a or a,
                target_id=raw_b or b,
                patch={
                    'op': 'grow_gap',
                    'from': raw_a or a,
                    'to': raw_b or b,
                    'length': round(dai, 1),
                    'heads': int(dau),
                    'needed_gap': (84 if dau >= 2 else 44),
                },
            )
        h = _xuyen(_sample_arrow_pts(pts, spec), A, B, than)
        if h:
            detour = (
                _goi_y_duong_dict(spec, A, B, than)
                if (compute_detours and spec.get('from') and spec['from'] != spec.get('to'))
                else None
            )
            goi = ', '.join(f'"{k}": {json.dumps(v)}' for k, v in detour.items()) if detour else None
            _add_warn(
                'ARROW_CROSS_SHAPE',
                f"arrow {a} → {b} crosses shape '{h.get('id')}': "
                + (f"{goi} clears it" if goi else "use bend, route, or move the shape"),
                element_id=raw_a or a,
                target_id=raw_b or b,
                patch={
                    'op': 'reroute',
                    'from': raw_a or a,
                    'to': raw_b or b,
                    'obstacle': h.get('id'),
                    'route_patch': detour,
                },
            )
    # 2a · one arrow's head lands where another arrow starts
    def _tren_vien(p):
        return any(h['x'] - 4 <= p[0] <= h['x'] + h['w'] + 4 and h['y'] - 4 <= p[1] <= h['y'] + h['h'] + 4
                   and not (h['x'] + 4 < p[0] < h['x'] + h['w'] - 4 and h['y'] + 4 < p[1] < h['y'] + h['h'] - 4)
                   for h in than)

    def _re(p1, p2):
        u = (p1[-1][0] - p1[-2][0], p1[-1][1] - p1[-2][1])
        v = (p2[1][0] - p2[0][0], p2[1][1] - p2[0][1])
        L = math.hypot(*u) * math.hypot(*v)
        return (u[0] * v[0] + u[1] * v[1]) / L if L else 1

    for i, (a1, b1, p1, *_) in enumerate(lint_arrows):
        for j, (a2, b2, p2, *_) in enumerate(lint_arrows):
            if i == j or len(p1) < 2 or len(p2) < 2 or (a1 is not None and a1 == b2 and b1 == a2):
                continue
            (hx, hy), (sx, sy) = p1[-1], p2[0]
            if a1 is None and a2 is None and abs(_re(p1, p2)) < 0.8 and not _tren_vien(p1[-1]):
                continue
            if math.hypot(hx - sx, hy - sy) < 6:
                _add_warn(
                    'ROUTE_SLIDE',
                    f"an arrow ends where another starts ({hx:.0f},{hy:.0f}): give one of them fromAt/toAt "
                    f"or another side so each end has its own spot",
                    element_id=a1,
                    target_id=b1,
                    patch={
                        'op': 'offset_endpoint',
                        'from': a1,
                        'to': b1,
                        'other_from': a2,
                        'other_to': b2,
                        'x': round(hx),
                        'y': round(hy),
                    },
                )
    # 2d · two arrows leave (or reach) the same spot in the same direction
    def _dir(p, q):
        L = math.hypot(q[0] - p[0], q[1] - p[1])
        return ((q[0] - p[0]) / L, (q[1] - p[1]) / L, L) if L else (0, 0, 0)

    rule_2d_pairs: set[tuple[int, int]] = set()
    for i, (a1, b1, p1, _d1, sp1) in enumerate(lint_arrows):
        for j in range(i + 1, len(lint_arrows)):
            a2, b2, p2, _d2, sp2 = lint_arrows[j]
            if len(p1) < 2 or len(p2) < 2:
                continue
            for k1, k2, n1, n2, ten in ((p1[0], p2[0], p1[1], p2[1], 'leave'), (p1[-1], p2[-1], p1[-2], p2[-2], 'reach')):
                ux, uy, l1 = _dir(k1, n1)
                vx, vy, l2 = _dir(k2, n2)
                bar = sp1.get('bar') and sp2.get('bar')
                if not bar and math.hypot(k1[0] - k2[0], k1[1] - k2[1]) < 6 and ux * vx + uy * vy > 0.985 and min(l1, l2) > 12:
                    rule_2d_pairs.add((i, j))
                    _add_warn(
                        'ROUTE_SLIDE',
                        f"arrows {a1} → {b1} and {a2} → {b2} {ten} ({k1[0]:.0f},{k1[1]:.0f}) in the same direction and "
                        f"share {min(l1, l2):.0f} units of stroke: give one fromAt/toAt or another side",
                        element_id=a1,
                        target_id=b1,
                        patch={
                            'op': 'offset_endpoint',
                            'from': a1,
                            'to': b1,
                            'other_from': a2,
                            'other_to': b2,
                            'shared_length': round(min(l1, l2), 1),
                        },
                    )
    # 2f · a note/pointer arrow lands on or shoots across another arrow's arrowhead
    def _la_mui_chi(sp):
        return bool(sp.get('note_ptr') or (sp.get('dashed') and (sp.get('weight', 2) <= 1 or sp.get('color') == 'muted')))

    def _kc_diem_doan(pt, q0, q1):
        dx, dy = q1[0] - q0[0], q1[1] - q0[1]
        L2 = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((pt[0] - q0[0]) * dx + (pt[1] - q0[1]) * dy) / L2)) if L2 else 0.0
        return math.hypot(pt[0] - (q0[0] + t * dx), pt[1] - (q0[1] + t * dy))

    for i, (a1, b1, p1, d1, sp1) in enumerate(lint_arrows):
        if not d1 or not _la_mui_chi(sp1) or len(p1) < 2:
            continue
        tx, ty = p1[-1]
        for j, (a2, b2, p2, d2, sp2) in enumerate(lint_arrows):
            if i == j or not d2 or len(p2) < 2 or sp2.get('axis') or sp2.get('legend'):
                continue
            if b1 is not None and b1 == b2:
                continue
            ends2 = [(p2[-1], p2[-2])] + ([(p2[0], p2[1])] if d2 >= 2 else [])
            hit = False
            for (qx, qy), (px, py) in ends2:
                L = math.hypot(px - qx, py - qy) or 1
                mx, my = qx + (px - qx) / L * min(13, L / 2), qy + (py - qy) / L * min(13, L / 2)
                if (math.hypot(tx - qx, ty - qy) < 24 or math.hypot(tx - mx, ty - my) < 28
                        or any(_kc_diem_doan((qx, qy), p1[k], p1[k + 1]) < 12 for k in range(len(p1) - 1))):
                    hit = True
                    break
            if hit:
                _add_warn(
                    'ARROW_CROSS_ARROW',
                    f"pointer arrow at ({tx:.0f},{ty:.0f}) crosses or lands on another arrow's arrowhead: "
                    f"point at the middle of that arrow's shaft instead",
                    element_id=a1,
                    target_id=b1,
                    patch={'op': 'reroute', 'from': a1, 'to': b1, 'x': round(tx), 'y': round(ty)},
                )
                break
    # 2e · two arrows cross each other
    def _cat_nhau(p1, p2, q1, q2, m1_lo=None, m1_hi=None, m2_lo=None, m2_hi=None):
        d = (p2[0] - p1[0]) * (q2[1] - q1[1]) - (p2[1] - p1[1]) * (q2[0] - q1[0])
        if abs(d) < 1e-9:
            return None
        t = ((q1[0] - p1[0]) * (q2[1] - q1[1]) - (q1[1] - p1[1]) * (q2[0] - q1[0])) / d
        u = ((q1[0] - p1[0]) * (p2[1] - p1[1]) - (q1[1] - p1[1]) * (p2[0] - p1[0])) / d
        L1, L2 = math.hypot(p2[0] - p1[0], p2[1] - p1[1]), math.hypot(q2[0] - q1[0], q2[1] - q1[1])
        t_lo = (4 / (L1 or 1)) if m1_lo is None else m1_lo
        t_hi = (1 - 4 / (L1 or 1)) if m1_hi is None else m1_hi
        u_lo = (4 / (L2 or 1)) if m2_lo is None else m2_lo
        u_hi = (1 - 4 / (L2 or 1)) if m2_hi is None else m2_hi
        if t_lo < t < t_hi and u_lo < u < u_hi:
            return p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1])

    ra = [(idx, *x) for idx, x in enumerate(lint_arrows) if len(x[2]) >= 2 and not x[4].get('axis') and not x[4].get('legend')
          and not x[4].get('bar') and x[4].get('t') == 'arrow'
          and not (x[0] is None and x[4].get('color') == 'muted')]
    for i, (idx1, a1, b1, p1, _d1, sp1) in enumerate(ra):
        jumped1 = sp1.get('_jumped_with') or ()
        s1 = _sample_arrow_pts(p1, sp1)
        c1 = s1 is not p1
        n1 = len(s1) - 1
        xs1 = [pt[0] for pt in s1]
        ys1 = [pt[1] for pt in s1]
        bb1 = (min(xs1), min(ys1), max(xs1), max(ys1))
        for idx2, a2, b2, p2, _d2, sp2 in ra[i + 1:]:
            if a1 is not None and a1 == a2 or a1 is not None and b1 == b2:
                continue
            if idx2 in jumped1:
                continue
            s2 = _sample_arrow_pts(p2, sp2)
            xs2 = [pt[0] for pt in s2]
            ys2 = [pt[1] for pt in s2]
            if max(xs2) < bb1[0] or min(xs2) > bb1[2] or max(ys2) < bb1[1] or min(ys2) > bb1[3]:
                continue
            c2 = s2 is not p2
            n2 = len(s2) - 1
            for k in range(n1):
                m1_lo = None if (not c1 or k == 0) else -1e-6
                m1_hi = None if (not c1 or k == n1 - 1) else 1.0 + 1e-6
                for m in range(n2):
                    m2_lo = None if (not c2 or m == 0) else -1e-6
                    m2_hi = None if (not c2 or m == n2 - 1) else 1.0 + 1e-6
                    xy = _cat_nhau(s1[k], s1[k + 1], s2[m], s2[m + 1], m1_lo, m1_hi, m2_lo, m2_hi)
                    if xy:
                        _add_warn(
                            'ARROW_CROSS_ARROW',
                            f"arrow {a1 or 'points'} → {b1 or 'points'} crosses arrow {a2 or 'points'} → {b2 or 'points'} "
                            f"at ({xy[0]:.0f},{xy[1]:.0f}): reroute one (bend, route, fromSide) or move a shape",
                            element_id=a1,
                            target_id=b1,
                            patch={
                                'op': 'reroute',
                                'from': a1,
                                'to': b1,
                                'other_from': a2,
                                'other_to': b2,
                                'x': round(xy[0]),
                                'y': round(xy[1]),
                            },
                        )
                        break
                else:
                    continue
                break
    # 2g · two arrows run parallel on top of each other along a shared channel (H, V, or diagonal/2.5D)
    for i, (idx1, a1, b1, p1, _d1, sp1) in enumerate(ra):
        if _is_curved_3pt(p1, sp1):
            continue
        segs1 = []
        for k in range(len(p1) - 1):
            x0, y0 = float(p1[k][0]), float(p1[k][1])
            x1, y1 = float(p1[k + 1][0]), float(p1[k + 1][1])
            L1 = math.hypot(x1 - x0, y1 - y0)
            if L1 < 12.0:
                continue
            if abs(y1 - y0) < 1.5:
                segs1.append(('H', (y0 + y1) * 0.5, min(x0, x1), max(x0, x1), x0, y0, (x1 - x0) / L1, (y1 - y0) / L1, L1))
            elif abs(x1 - x0) < 1.5:
                segs1.append(('V', (x0 + x1) * 0.5, min(y0, y1), max(y0, y1), x0, y0, (x1 - x0) / L1, (y1 - y0) / L1, L1))
            else:
                segs1.append(('D', 0.0, 0.0, L1, x0, y0, (x1 - x0) / L1, (y1 - y0) / L1, L1))
        if not segs1:
            continue
        for idx2, a2, b2, p2, _d2, sp2 in ra[i + 1:]:
            if (min(idx1, idx2), max(idx1, idx2)) in rule_2d_pairs:
                continue
            if _is_curved_3pt(p2, sp2):
                continue
            if sp1.get('bar') and sp2.get('bar'):
                continue
            share_end_diag = (
                math.hypot(p1[0][0] - p2[0][0], p1[0][1] - p2[0][1]) < 10.0
                or math.hypot(p1[-1][0] - p2[-1][0], p1[-1][1] - p2[-1][1]) < 10.0
            )
            best_hit = None
            for m in range(len(p2) - 1):
                x0, y0 = float(p2[m][0]), float(p2[m][1])
                x1, y1 = float(p2[m + 1][0]), float(p2[m + 1][1])
                L2 = math.hypot(x1 - x0, y1 - y0)
                if L2 < 12.0:
                    continue
                ux2, uy2 = (x1 - x0) / L2, (y1 - y0) / L2
                if abs(y1 - y0) < 1.5:
                    ax2, c2, lo2, hi2 = 'H', (y0 + y1) * 0.5, min(x0, x1), max(x0, x1)
                elif abs(x1 - x0) < 1.5:
                    ax2, c2, lo2, hi2 = 'V', (x0 + x1) * 0.5, min(y0, y1), max(y0, y1)
                else:
                    ax2, c2, lo2, hi2 = 'D', 0.0, 0.0, L2
                for ax1, c1, lo1, hi1, sx1, sy1, ux1, uy1, sl1 in segs1:
                    if ax1 != ax2:
                        continue
                    if ax1 in ('H', 'V'):
                        dist = abs(c1 - c2)
                        if dist >= 8.0:
                            continue
                        ov = min(hi1, hi2) - max(lo1, lo2)
                        if ov > 12.0 and (best_hit is None or ov > best_hit[2]):
                            best_hit = (ax1, dist, ov)
                    else:
                        if share_end_diag or abs(ux1 * uy2 - uy1 * ux2) > 0.08:
                            continue
                        dist = abs((x0 - sx1) * (-uy1) + (y0 - sy1) * ux1)
                        if dist >= 7.0:
                            continue
                        t3 = (x0 - sx1) * ux1 + (y0 - sy1) * uy1
                        t4 = (x1 - sx1) * ux1 + (y1 - sy1) * uy1
                        ov = min(sl1, max(t3, t4)) - max(0.0, min(t3, t4))
                        if ov > 14.0 and (best_hit is None or ov > best_hit[2]):
                            best_hit = ('D', dist, ov)
            if best_hit is not None:
                ax_h, dist_h, ov_h = best_hit
                _add_warn(
                    'ARROW_PARALLEL_OVERLAP',
                    f"arrow {a1 or 'points'} → {b1 or 'points'} overlaps arrow {a2 or 'points'} → {b2 or 'points'} "
                    f"in parallel ({ov_h:.0f} units at {dist_h:.0f}px apart): widen gap, add shift, or use route: \"astar\"",
                    element_id=a1,
                    target_id=b1,
                    patch={
                        'op': 'separate_parallel',
                        'from': a1,
                        'to': b1,
                        'other_from': a2,
                        'other_to': b2,
                        'axis': ax_h,
                        'dist': round(dist_h, 1),
                        'overlap': round(ov_h, 1),
                    },
                )
    # 2b · label longer than the arrow carrying it, or overlapping its own arrowhead
    _HEAD_LONG = {'arrow', 'triangle', 'triangle_outline', 'diamond', 'diamond_outline'}
    tren_nen = {sp['_halo'][0]: (by.get(sp['_el_id'], {}), sp['_halo'][1]) for *_, sp in lint_arrows if sp.get('_halo')}
    for e in conv:
        o_chua = by.get(e.get('containerId'), {})
        ar, duong = tren_nen.get(o_chua.get('id'), (o_chua, None))
        span = VCONN.line_in_box(duong, o_chua, inset=5) if duong else None         # words on a background: they hide this stretch
        if e['type'] == 'text' and ar.get('type') == 'arrow' and (span or not duong):
            pts_a = ar.get('points') or []
            if span:
                dai, doc = VCONN.path_length(duong), span[1] - span[0]
            elif len(pts_a) >= 2:
                segs_a = [(pts_a[k], pts_a[k + 1], math.hypot(pts_a[k + 1][0] - pts_a[k][0], pts_a[k + 1][1] - pts_a[k][1]))
                          for k in range(len(pts_a) - 1)]
                dai = sum(sg[2] for sg in segs_a)
                half = dai / 2
                acc = 0.0
                mdx, mdy, ml = ar['width'], ar['height'], math.hypot(ar['width'], ar['height'])
                for p0, p1, sl in segs_a:
                    if acc + sl >= half or (p0, p1, sl) == segs_a[-1]:
                        if sl > 1e-6:
                            mdx, mdy, ml = abs(p1[0] - p0[0]), abs(p1[1] - p0[1]), sl
                        break
                    acc += sl
                doc = (e['width'] * mdx / ml + e['height'] * mdy / ml) if ml else e['width']
            else:
                dai = math.hypot(ar['width'], ar['height'])
                doc = e['width'] * ar['width'] / dai + e['height'] * ar['height'] / dai if dai else e['width']
            co_dau = ar.get('endArrowhead') in _HEAD_LONG or ar.get('startArrowhead') in _HEAD_LONG
            ameta = arrow_meta.get(str(ar.get('id', '')))
            a_from = ameta[0] if ameta else None
            b_to = ameta[1] if ameta else None
            shown = ' '.join(e['text'].split())[:24]
            truoc, sau = (span[0], dai - span[1]) if span else ((dai - doc) / 2, (dai - doc) / 2)
            room = 10 * math.ceil((doc + (42 if co_dau else 14) - dai) / 10)
            ways = ((f"move the two shapes {room} further apart, shorten the label" if room > 0 else "slide it back with labelAt")
                    + ", or let --fix float it beside the line")
            if doc > dai - 14:
                _add_warn(
                    'ARROW_TOO_SHORT',
                    f"label “{shown}” spans {doc:.0f} along an arrow only {dai:.0f} long, no room left for the line: {ways}",
                    element_id=a_from or ar.get('id'),
                    target_id=b_to,
                    patch={
                        'op': 'grow_gap',
                        'from': a_from,
                        'to': b_to,
                        'arrow_id': ar.get('id'),
                        'text_id': e.get('id'),
                        'text': e['text'][:24],
                        'span_doc': round(doc, 1),
                        'arrow_len': round(dai, 1),
                        'crowded': True,
                        'too_short': True,
                    },
                )
            elif (ar.get('endArrowhead') in _HEAD_LONG and sau < 21) or (ar.get('startArrowhead') in _HEAD_LONG and truoc < 21):
                _add_warn(
                    'LABEL_COLLISION',
                    f"label “{shown}” ({doc:.0f} along a {dai:.0f}-long arrow) overlaps its own arrowhead: {ways}",
                    element_id=a_from or ar.get('id'),
                    target_id=b_to,
                    patch={
                        'op': 'shift_label',
                        'from': a_from,
                        'to': b_to,
                        'arrow_id': ar.get('id'),
                        'text_id': e.get('id'),
                        'text': e['text'][:24],
                        'span_doc': round(doc, 1),
                        'arrow_len': round(dai, 1),
                        'crowded': True,
                        'arrowhead_overlap': True,
                    },
                )
    # 2c · an arrowhead straddles the border of a box it does not land on
    for a, b, pts, _dau_cnt, sp in lint_arrows:
        if len(pts) < 2:
            continue
        has_head = sp.get('head', 'arrow') != 'none'
        has_tail = sp.get('tail', 'arrow' if sp.get('both') else 'none') not in ('none', 'dot')
        ends = ([(pts[-1], pts[-2])] if has_head else []) + ([(pts[0], pts[1])] if has_tail else [])
        for (px, py), (qx, qy) in ends:
            L = math.hypot(qx - px, qy - py) or 1
            ux, uy = (qx - px) / L, (qy - py) / L
            d = min(26, L)
            hb = (px + ux * d, py + uy * d)
            dw = min(22, L)
            w1 = (px + ux * dw - uy * 8.5, py + uy * dw + ux * 8.5)
            w2 = (px + ux * dw + uy * 8.5, py + uy * dw - ux * 8.5)
            for h in than:
                if h['t'] not in ('box', 'anchor') or h.get('shape') in ('ellipse', 'diamond') or h.get('id') in (a, b):
                    continue
                x0, y0, x1, y1 = h['x'], h['y'], h['x'] + h['w'], h['y'] + h['h']
                trong = lambda x, y: x0 < x < x1 and y0 < y < y1
                bien = min(abs(px - x0), abs(px - x1), abs(py - y0), abs(py - y1))
                if bien > 2 and trong(px, py) != trong(*hb):
                    _add_warn(
                        'ARROW_CROSS_SHAPE',
                        f"the arrowhead at ({px:.0f},{py:.0f}) is cut by the border of '{h.get('id')}' "
                        f"{bien:.0f} units away: move that border 30+ units clear of the tip, or move the head",
                        element_id=a,
                        target_id=h.get('id'),
                        patch={'op': 'reroute', 'from': a, 'to': b, 'obstacle': h.get('id'), 'x': round(px), 'y': round(py)},
                    )
                    break
                if not trong(px, py) and (trong(*w1) or trong(*w2)):
                    _add_warn(
                        'ARROW_CROSS_SHAPE',
                        f"an arrowhead wing at ({px:.0f},{py:.0f}) cuts into '{h.get('id')}': "
                        f"approach it more squarely or move the arrow tip clear of its border",
                        element_id=a,
                        target_id=h.get('id'),
                        patch={'op': 'reroute', 'from': a, 'to': b, 'obstacle': h.get('id'), 'x': round(px), 'y': round(py)},
                    )
                    break
    # 3 · free text overlaps other text or cuts a shape border
    free = [e for e in conv if e['type'] == 'text' and not e.get('containerId')]
    alltext = [e for e in conv if e['type'] == 'text']

    def giao(p, q):
        w = min(p['x'] + p['width'], q['x'] + q['width']) - max(p['x'], q['x'])
        h = min(p['y'] + p['height'], q['y'] + q['height']) - max(p['y'], q['y'])
        return max(w, 0) * max(h, 0)

    is_hand_style = bool(_vc.STYLE_PRESETS.get(eff_style, {}).get('hand_font', eff_style == 'sketch'))

    def _text_geom(e):
        x0 = e['x']
        y0 = e['y']
        w = e['width']
        h = e['height']
        if e.get('fontFamily') == 3 or not is_hand_style:
            nx0, nx1 = x0, x0 + w
        else:
            nw = w * 0.88
            al = e.get('textAlign')
            nx0 = x0 + ((w - nw) / 2 if al == 'center' else (w - nw if al == 'right' else 0))
            nx1 = nx0 + nw
        tp = h * 0.15
        return (e, x0, y0, x0 + w, y0 + h, w * h, nx0, nx1, y0 + tp, y0 + h - tp)

    alltext_geom = [_text_geom(e) for e in alltext]
    free_geom = [g for g in alltext_geom if not g[0].get('containerId')]
    bound_geom = [g for g in alltext_geom if g[0].get('containerId')]
    bound_texts = [g[0] for g in bound_geom]

    seen = set()
    for f, fx0, fy0, fx1, fy1, f_area, fnx0, fnx1, fny0, fny1 in free_geom:
        fid = f['id']
        for o, ox0, oy0, ox1, oy1, o_area, onx0, onx1, ony0, ony1 in alltext_geom:
            if o is f or fx1 <= ox0 or ox1 <= fx0 or fy1 <= oy0 or oy1 <= fy0:
                continue
            oid = o['id']
            if (oid, fid) in seen:
                continue
            ow = (fx1 if fx1 < ox1 else ox1) - (fx0 if fx0 > ox0 else ox0)
            oh = (fy1 if fy1 < oy1 else oy1) - (fy0 if fy0 > oy0 else oy0)
            ov_area = ow * oh
            min_area = f_area if f_area < o_area else o_area
            hit = ov_area > 0.18 * min_area
            if not hit:
                dw = (fnx1 if fnx1 < onx1 else onx1) - (fnx0 if fnx0 > onx0 else onx0)
                if dw >= 6:
                    dh = (fny1 if fny1 < ony1 else ony1) - (fny0 if fny0 > ony0 else ony0)
                    hit = dh >= 6
            if hit:
                seen.add((fid, oid))
                xuong, len_ = oy1 + 4 - fy0, fy1 + 4 - oy0
                y_down, y_up = round(fy0 + xuong, 1), round(fy0 - len_, 1)
                _add_warn(
                    'LABEL_COLLISION',
                    f"text “{f['text'][:22]}” overlaps text “{o['text'][:22]}”: move it to y≈{fy0 + xuong:.0f} "
                    f"(down {xuong:.0f}) or y≈{fy0 - len_:.0f} (up {len_:.0f})",
                    element_id=f.get('id'),
                    target_id=o.get('id'),
                    patch={
                        'op': 'shift_label',
                        'text_id': f.get('id'),
                        'other_id': o.get('id'),
                        'text': f['text'][:22],
                        'other_text': o['text'][:22],
                        'suggested_coords': [('y', y_down), ('y', y_up)],
                        'obstacle': True,
                    },
                )
    for i_bt, (p, px0, py0, px1, py1, p_area, pnx0, pnx1, pny0, pny1) in enumerate(bound_geom):
        pid, pcid = p['id'], p['containerId']
        for q, qx0, qy0, qx1, qy1, q_area, qnx0, qnx1, qny0, qny1 in bound_geom[i_bt + 1:]:
            if px1 <= qx0 or qx1 <= px0 or py1 <= qy0 or qy1 <= py0:
                continue
            if pcid == q['containerId']:
                continue
            qid = q['id']
            if (pid, qid) in seen or (qid, pid) in seen:
                continue
            ow = (px1 if px1 < qx1 else qx1) - (px0 if px0 > qx0 else qx0)
            oh = (py1 if py1 < qy1 else qy1) - (py0 if py0 > qy0 else qy0)
            min_area = p_area if p_area < q_area else q_area
            hit = (ow * oh) > 0.18 * min_area
            if not hit:
                dw = (pnx1 if pnx1 < qnx1 else qnx1) - (pnx0 if pnx0 > qnx0 else qnx0)
                if dw >= 6:
                    dh = (pny1 if pny1 < qny1 else qny1) - (pny0 if pny0 > qny0 else qny0)
                    hit = dh >= 6
            if hit:
                seen.add((pid, qid))
                _add_warn(
                    'LABEL_COLLISION',
                    f"bound label “{p['text'][:22]}” overlaps bound label “{q['text'][:22]}”: "
                    f"adjust stepAt/pillAt/labelDy or widen spacing",
                    element_id=p.get('id'),
                    target_id=q.get('id'),
                    patch={
                        'op': 'shift_label',
                        'text_id': p.get('id'),
                        'other_id': q.get('id'),
                        'text': p['text'][:22],
                        'other_text': q['text'][:22],
                        'bound': True,
                        'obstacle': True,
                    },
                )
    rect_shapes = [
        (s, s['x'], s['y'], s['x'] + s['width'], s['y'] + s['height'])
        for s in conv
        if s['type'] == 'rectangle' and s.get('strokeColor') != 'transparent'
        and '~ico~' not in str(s.get('id', '')) and '~gly~' not in str(s.get('id', ''))
    ]
    for f, _fx0, fy0, _fx1, fy1, _fa, fx0, fx1, _fny0, _fny1 in free_geom:
        fw = fx1 - fx0
        fh = fy1 - fy0
        dt = fw * fh
        if dt < 1e-9:
            dt = 1e-9
        f_ve = None
        for s, sx0, sy0, sx1, sy1 in rect_shapes:
            if fx1 <= sx0 or sx1 <= fx0 or fy1 <= sy0 or sy1 <= fy0:
                continue
            ow = (fx1 if fx1 < sx1 else sx1) - (fx0 if fx0 > sx0 else sx0)
            oh = (fy1 if fy1 < sy1 else sy1) - (fy0 if fy0 > sy0 else sy0)
            g = ow * oh
            if 0.12 * dt < g < 0.88 * dt:
                if f_ve is None:
                    f_ve = dict(f, x=fx0, width=fw)
                bx = (f" (box x {sx0:.0f}-{sx1:.0f}, y {sy0:.0f}-{sy1:.0f})"
                      if str(s['id']).startswith('_') else '')
                _add_warn(
                    'LABEL_COLLISION',
                    f"text “{f['text'][:22]}” straddles the border of shape '{s['id']}'{bx}: {_ra_vao(f_ve, s)}",
                    element_id=f.get('id'),
                    target_id=s.get('id'),
                    patch={
                        'op': 'shift_label',
                        'text_id': f.get('id'),
                        'shape_id': s.get('id'),
                        'text': f['text'][:22],
                        'border': True,
                        'obstacle': True,
                        'suggested_coords': _ra_vao_coords(f_ve, s),
                    },
                )
            elif g >= 0.88 * dt and s['width'] >= 3 * fw and s['height'] >= 3 * fh \
                    and not str(f['id']).startswith(f"{s['id']}.") \
                    and (ke := min(fx0 - sx0, fy0 - sy0, sx1 - fx1, sy1 - fy1)) > -3:       # further out it "crosses", below
                if ke < 4:
                    _add_warn(
                        'LABEL_COLLISION',
                        f"text “{f['text'][:22]}” touches the border of shape '{s['id']}' "
                        f"({abs(ke):.0f} units {'inside' if ke >= 0 else 'outside'}): keep 6+ units clear",
                        element_id=f.get('id'),
                        target_id=s.get('id'),
                        patch={
                            'op': 'shift_label',
                            'text_id': f.get('id'),
                            'shape_id': s.get('id'),
                            'text': f['text'][:22],
                            'border': True,
                            'obstacle': True,
                        },
                    )
            elif 0 < g < dt * 0.995 and not str(f['id']).startswith(f"{s['id']}."):
                if g >= 0.88 * dt:
                    vuot = max(0, sx0 - fx0, fx1 - sx1, sy0 - fy0, fy1 - sy1)
                else:
                    vuot = ow if ow < oh else oh
                if vuot >= 3:
                    if f_ve is None:
                        f_ve = dict(f, x=fx0, width=fw)
                    _add_warn(
                        'LABEL_COLLISION',
                        f"text “{f['text'][:22]}” crosses the border of shape '{s['id']}' by {vuot:.0f} units: "
                        f"{_ra_vao(f_ve, s)}",
                        element_id=f.get('id'),
                        target_id=s.get('id'),
                        patch={
                            'op': 'shift_label',
                            'text_id': f.get('id'),
                            'shape_id': s.get('id'),
                            'text': f['text'][:22],
                            'border': True,
                            'obstacle': True,
                            'suggested_coords': _ra_vao_coords(f_ve, s),
                        },
                    )
    # 3a · a label touching the hollow ring of a `zero-one`/`zero-many` end
    for r in (e for e in conv if e['type'] == 'ellipse' and str(e.get('id', '')).startswith('_zero')):
        vong = {'x': r['x'] - 3, 'y': r['y'] - 3, 'width': r['width'] + 6, 'height': r['height'] + 6}
        for f in alltext:
            if giao(f, vong) > 0:
                _add_warn(
                    'LABEL_COLLISION',
                    f"label “{f['text'][:22]}” touches the ring of a zero-one/zero-many end: "
                    f"raise it with labelDy, slide it with labelAt, or lengthen the edge",
                    element_id=f.get('id'),
                    target_id=r.get('id'),
                    patch={
                        'op': 'shift_label',
                        'text_id': f.get('id'),
                        'text': f['text'][:22],
                        'er_end': True,
                    },
                )
    # 3b · a free label touching the bar or crow of an ER end
    da_bao = set()
    for ar in (e for e in conv if e['type'] == 'arrow' and len(e.get('points', [])) >= 2):
        P = [(ar['x'] + p[0], ar['y'] + p[1]) for p in ar['points']]
        for kieu, tip, prev in ((ar.get('endArrowhead'), P[-1], P[-2]), (ar.get('startArrowhead'), P[0], P[1])):
            if not str(kieu or '').startswith('crowfoot'):
                continue
            L = math.hypot(prev[0] - tip[0], prev[1] - tip[1]) or 1
            ux, uy = (prev[0] - tip[0]) / L, (prev[1] - tip[1]) / L
            q = (tip[0] + ux * min(24, L), tip[1] + uy * min(24, L))
            xs = [tip[0] - uy * 8, tip[0] + uy * 8, q[0] - uy * 8, q[0] + uy * 8]
            ys = [tip[1] + ux * 8, tip[1] - ux * 8, q[1] + ux * 8, q[1] - ux * 8]
            vung = {'x': min(xs) - 1, 'y': min(ys) - 1, 'width': max(xs) - min(xs) + 2, 'height': max(ys) - min(ys) + 2}
            for f in free:
                if f['id'] not in da_bao and giao(f, vung) > 0:
                    da_bao.add(f['id'])
                    _add_warn(
                        'LABEL_COLLISION',
                        f"label “{f['text'][:22]}” touches the bar or crow of an ER end at ({tip[0]:.0f},{tip[1]:.0f}): "
                        f"slide it with labelAt toward the middle of the edge, or raise it with labelDy",
                        element_id=f.get('id'),
                        target_id=ar.get('id'),
                        patch={
                            'op': 'shift_label',
                            'text_id': f.get('id'),
                            'text': f['text'][:22],
                            'er_end': True,
                        },
                    )
    # 3c · a sequence message label runs across a lifeline
    song = [e for e in conv if e['type'] == 'line' and '~life~' in str(e.get('id'))]
    for t in conv:
        if t['type'] != 'text' or '~lab~' not in str(t.get('id')):
            continue
        for L in song:
            ys = [L['y'] + p[1] for p in L['points']]
            if t['x'] < L['x'] < t['x'] + t['width'] and min(ys) < t['y'] + t['height'] and t['y'] < max(ys):
                ai = str(L['id']).split('~life~')[1]
                if '~lab~g' in str(t['id']):
                    _add_warn(
                        'ARROW_CROSS_TEXT',
                        f"fragment guard “{t['text'][:26]}” runs across the lifeline of '{ai}': shorten the "
                        f"condition, or raise `gap` by about {t['x'] + t['width'] - L['x'] + 8:.0f}",
                        element_id=t.get('id'),
                        target_id=ai,
                        patch={'op': 'grow_gap', 'text_id': t.get('id'), 'actor': ai},
                    )
                else:
                    _add_warn(
                        'ARROW_CROSS_TEXT',
                        f"sequence label “{t['text'][:26]}” runs across the lifeline of '{ai}': shorten it, "
                        f"or raise `gap` (this label needs about {t['width'] + 30:.0f})",
                        element_id=t.get('id'),
                        target_id=ai,
                        patch={'op': 'grow_gap', 'text_id': t.get('id'), 'actor': ai},
                    )
    # 3g · label pills or free text overlapping unrelated brand icons or 2.5D isometric prisms
    def _visual_owner(eid: str) -> str:
        s = str(eid or '')
        if '~gly~nlab_' in s:
            pref, rest = s.split('~gly~nlab_', 1)
            return pref + '~n~' + rest
        if '~n~' in s:
            parts = s.split('~')
            return '~'.join(parts[:3])
        return s.split('~', 1)[0]

    vis_icons = [e for e in conv if e['type'] == 'image' and float(e.get('width', 0)) > 0 and float(e.get('height', 0)) > 0]
    iso_prisms = []
    for e in conv:
        eid = str(e.get('id', ''))
        if e['type'] == 'line' and '~n~' in eid and ('~gly~body' in eid or '~gly~isol' in eid or '~gly~isor' in eid):
            pts_p = e.get('points') or []
            if len(pts_p) >= 3:
                xs_p = [e['x'] + pt[0] for pt in pts_p]
                ys_p = [e['y'] + pt[1] for pt in pts_p]
                iso_prisms.append((eid, {'x': min(xs_p), 'y': min(ys_p), 'width': max(xs_p) - min(xs_p), 'height': max(ys_p) - min(ys_p)}))

    pill_boxes = [
        (e, by[e['containerId']])
        for e in bound_texts
        if e.get('containerId') in by and any(tag in str(e['containerId']) for tag in ('~gly~nlab_', '~gly~pl', '~gly~rib', '~gly~rep'))
    ]
    seen_vis = set()
    for txt_el, box_el in pill_boxes:
        bid = str(box_el.get('id', ''))
        own_b = _visual_owner(bid)
        for ic in vis_icons:
            iid = str(ic.get('id', ''))
            if own_b == _visual_owner(iid) or (bid, iid) in seen_vis:
                continue
            if giao(box_el, ic) > 12.0:
                seen_vis.add((bid, iid))
                _add_warn(
                    'LABEL_COLLISION',
                    f"label pill “{txt_el['text'][:22]}” overlaps icon '{iid}': reposition label or widen spacing",
                    element_id=bid,
                    target_id=iid,
                    patch={'op': 'shift_label', 'text_id': bid, 'target_id': iid, 'visual_overlap': True},
                )
        for pid_p, pbox in iso_prisms:
            if own_b == _visual_owner(pid_p) or (bid, _visual_owner(pid_p)) in seen_vis:
                continue
            if giao(box_el, pbox) > 36.0:
                seen_vis.add((bid, _visual_owner(pid_p)))
                _add_warn(
                    'LABEL_COLLISION',
                    f"label pill “{txt_el['text'][:22]}” overlaps 2.5D prism '{_visual_owner(pid_p)}': adjust tileSize/planeGap or label slot",
                    element_id=bid,
                    target_id=_visual_owner(pid_p),
                    patch={'op': 'shift_label', 'text_id': bid, 'target_id': _visual_owner(pid_p), 'visual_overlap': True},
                )

    # 3d · an arrow's stroke runs through free text or unrelated node label pills
    _thu_tu = {id(e): i for i, e in enumerate(conv)}
    _theo_id = {e.get('id'): e for e in conv}
    _che_hinh = [e for e in conv if e['type'] in ('rectangle', 'ellipse')
                 and e.get('backgroundColor') not in (None, 'transparent')
                 and e.get('fillStyle', 'solid') == 'solid']

    def _che(f, ln):
        c = _theo_id.get(f.get('containerId')) if f.get('containerId') else None
        if (c is not None and c['type'] != 'arrow' and _thu_tu[id(c)] > _thu_tu[id(ln)]
                and c.get('backgroundColor') not in (None, 'transparent')):
            return True
        fx, fy = f['x'] + f['width'] / 2, f['y'] + f['height'] / 2
        li = _thu_tu[id(ln)]
        return any(_thu_tu[id(s)] > li and s['x'] <= fx <= s['x'] + s['width'] and s['y'] <= fy <= s['y'] + s['height']
                   for s in _che_hinh)

    def _la_dau_nho(e):
        xs = [p[0] for p in e['points']]
        ys = [p[1] for p in e['points']]
        return max(xs) - min(xs) <= 30 and max(ys) - min(ys) <= 30

    nlab_pills = [
        (e, by[e['containerId']], by[e['containerId']]['x'], by[e['containerId']]['y'],
         by[e['containerId']]['x'] + by[e['containerId']]['width'],
         by[e['containerId']]['y'] + by[e['containerId']]['height'])
        for e in bound_texts
        if e.get('containerId') in by and '~gly~nlab_' in str(e['containerId'])
    ]
    free_3d = [
        (f, f['x'], f['y'], f['x'] + f['width'], f['y'] + f['height'], str(f.get('id', '')).startswith('_lab'))
        for f in free
    ]
    alltext_3d = None

    for ar in (e for e in conv if len(e.get('points', [])) >= 2 and (e['type'] == 'arrow' or
               (e['type'] == 'line' and '~life~' not in str(e.get('id', '')) and '~gly~' not in str(e.get('id', ''))
                and not _la_dau_nho(e)))):
        P = VCONN.drawn_line([(ar['x'] + p[0], ar['y'] + p[1]) for p in ar['points']], bool(ar.get('roundness')))
        n_p = len(P) - 1
        if n_p <= 0:
            continue
        p_min_x = p_max_x = P[0][0]
        p_min_y = p_max_y = P[0][1]
        for k in range(1, n_p + 1):
            px, py = P[k]
            if px < p_min_x:
                p_min_x = px
            elif px > p_max_x:
                p_max_x = px
            if py < p_min_y:
                p_min_y = py
            elif py > p_max_y:
                p_max_y = py
        is_arrow_el = ar['type'] == 'arrow'
        ameta = arrow_meta.get(str(ar.get('id', '')))
        a_from = ameta[0] if ameta else None
        b_to = ameta[1] if ameta else None
        if is_arrow_el:
            targets_3d = free_3d
        else:
            if alltext_3d is None:
                alltext_3d = [(g, g['x'], g['y'], g['x'] + g['width'], g['y'] + g['height'], False) for g in alltext]
            targets_3d = alltext_3d
        for f, fx0, fy0, fx1, fy1, is_lab in targets_3d:
            nhan = is_arrow_el and is_lab
            co_t = -1 if nhan else 2
            if p_max_x < fx0 + co_t or p_min_x > fx1 - co_t or p_max_y < fy0 + co_t or p_min_y > fy1 - co_t:
                continue
            if not is_arrow_el and _che(f, ar):
                continue
            r = {'x': fx0, 'y': fy0, 'w': f['width'], 'h': f['height']}
            hit_k = -1
            for k in range(n_p):
                if _cat_doan_hcn(P[k], P[k + 1], r, co=co_t):
                    hit_k = k
                    break
            if hit_k >= 0:
                (x1, y1), (x2, y2) = P[hit_k], P[hit_k + 1]
                doc = abs(y2 - y1) / max(abs(x2 - x1), 1e-6)
                min_dx = 0.0
                min_dy = 0.0
                if doc > 3:
                    min_dx = f['width'] / 2 + 6
                    can = (f"the line is near vertical, so shift it sideways: labelDx at least "
                           f"{min_dx:.0f} (half its width + 6)")
                elif doc > 0.05:
                    min_dy = f['height'] / 2 + f['width'] / 2 * doc + 4
                    can = (f"on this slope (1:{1 / doc:.1f}) give it labelDy of at least "
                           f"{min_dy:.0f} (half its height + half its width × slope + 4)")
                else:
                    min_dy = f['height'] / 2 + 4
                    can = f"give it at least {min_dy:.0f} units of labelDy (half its height + 4)"
                msg = (
                    f"arrow label “{f['text'][:22].replace(chr(10), ' ')}” rests on an arrow's line: {can}, or move it"
                    if nhan else
                    (f"an arrow's line runs through text “{f['text'][:22]}”: move the text, or the arrow's side/route"
                     if is_arrow_el else
                     f"a `line` runs through text “{f['text'][:22]}”: move the text, or end the line before it")
                )
                patch_3d: dict[str, Any] = {
                    'op': 'shift_label' if nhan else 'reroute',
                    'from': a_from,
                    'to': b_to,
                    'arrow_id': ar.get('id'),
                    'text_id': f.get('id'),
                    'text': f['text'][:22],
                    'arrow_shaft': bool(nhan),
                }
                if min_dx > 0:
                    patch_3d['min_dx'] = round(min_dx, 1)
                if min_dy > 0:
                    patch_3d['min_dy'] = round(min_dy, 1)
                _add_warn(
                    'ARROW_CROSS_TEXT',
                    msg,
                    element_id=f.get('id'),
                    target_id=ar.get('id'),
                    patch=patch_3d,
                )
        if is_arrow_el and nlab_pills:
            for txt_el, box_el, bx0, by0, bx1, by1 in nlab_pills:
                if p_max_x < bx0 + 2 or p_min_x > bx1 - 2 or p_max_y < by0 + 2 or p_min_y > by1 - 2:
                    continue
                rb = {'x': bx0, 'y': by0, 'w': box_el['width'], 'h': box_el['height']}
                if any(_cat_doan_hcn(P[k], P[k + 1], rb, co=2) for k in range(n_p)):
                    _add_warn(
                        'ARROW_CROSS_TEXT',
                        f"an arrow's line runs through label pill “{txt_el['text'][:22]}”: reroute the arrow or reposition the label",
                        element_id=box_el.get('id'),
                        target_id=ar.get('id'),
                        patch={'op': 'reroute', 'arrow_id': ar.get('id'), 'text_id': box_el.get('id'), 'text': txt_el['text'][:22]},
                    )
    # 3e · a hand-placed `cross`/`check` lies on free text
    _bao = set()
    for mk in (e for e in conv if e['type'] == 'line' and '~mark~' in str(e.get('id', ''))):
        P = [(mk['x'] + p[0], mk['y'] + p[1]) for p in mk['points']]
        for f in free:
            r = {'x': f['x'], 'y': f['y'], 'w': f['width'], 'h': f['height']}
            goc_mk = str(mk['id']).rsplit('~', 1)[0]
            if (goc_mk, id(f)) not in _bao and any(_cat_doan_hcn(P[k], P[k + 1], r, co=2) for k in range(len(P) - 1)):
                _bao.add((goc_mk, id(f)))
                _add_warn(
                    'LABEL_COLLISION',
                    f"a cross/check mark lies on text “{f['text'][:22]}”: put the mark at a shape's corner "
                    f"clear of any text, or move the text",
                    element_id=f.get('id'),
                    target_id=goc_mk,
                )
    # 3f · free text sitting over a solid tinted background
    nen_dac = []
    for idx, bg in enumerate(conv):
        if bg.get('fillStyle', 'solid') != 'solid':
            continue
        btok = _FILL_BY_HEX.get(str(bg.get('backgroundColor', '')).lower())
        if not btok:
            continue
        if bg['type'] in ('rectangle', 'ellipse', 'diamond'):
            nen_dac.append((idx, bg, btok, bg['type']))
        elif bg['type'] == 'line' and len(bg.get('points', [])) >= 4 and bg['points'][0] == bg['points'][-1]:
            nen_dac.append((idx, bg, btok, [(bg['x'] + p[0], bg['y'] + p[1]) for p in bg['points']]))

    def _pair_for_tok(tok):
        if tok in T.TOKENS:
            return T.TOKENS[tok]
        if tok in T.FILL_TOKENS:
            return T.FILL_TOKENS[tok]
        return T.UI_TOKENS.get(tok)

    for f in free:
        ftok = _TOK_BY_HEX.get(str(f.get('strokeColor', '')).lower())
        if not ftok or ftok == 'ink':
            continue
        fx, fy = f['x'] + f['width'] / 2, f['y'] + f['height'] / 2
        fi = _thu_tu[id(f)]
        duoi_f = None
        for idx, bg, btok, geom in nen_dac:
            if idx >= fi:
                break
            if geom == 'rectangle':
                if bg['x'] <= fx <= bg['x'] + bg['width'] and bg['y'] <= fy <= bg['y'] + bg['height']:
                    duoi_f = (bg, btok)
            elif geom == 'ellipse':
                rx, ry = max(bg['width'] / 2, 1e-6), max(bg['height'] / 2, 1e-6)
                ecx, ecy = bg['x'] + rx, bg['y'] + ry
                if ((fx - ecx) / rx) ** 2 + ((fy - ecy) / ry) ** 2 <= 1.0:
                    duoi_f = (bg, btok)
            elif geom == 'diamond':
                rx, ry = max(bg['width'] / 2, 1e-6), max(bg['height'] / 2, 1e-6)
                dcx, dcy = bg['x'] + rx, bg['y'] + ry
                if abs(fx - dcx) / rx + abs(fy - dcy) / ry <= 1.0:
                    duoi_f = (bg, btok)
            elif _trong_da_giac(fx, fy, geom):
                duoi_f = (bg, btok)
        if duoi_f:
            bg, btok = duoi_f
            fp, bp = _pair_for_tok(ftok), _pair_for_tok(btok)
            if fp and bp:
                bp = [_over_paper(h, bg.get('opacity', 100), p) for h, p in zip(bp, _pair_for_tok('paper'))]
                c0 = _tuong_phan(fp[0], bp[0])
                c1 = _tuong_phan(fp[1], bp[1])
                if min(c0, c1) < 3.0:
                    th = 'dark' if c1 < c0 else 'light'
                    _add_warn(
                        'GENERIC_WARNING',
                        f"text “{f['text'][:22]}” ({ftok}) over filled shape '{bg.get('id')}' ({btok}) has "
                        f"{min(c0, c1):.2f}:1 contrast in {th} mode (below 3:1): use color 'ink' or move off the fill",
                        element_id=f.get('id'),
                        target_id=bg.get('id'),
                    )
    # 4 · too many accent colors
    dung_mau = set()
    for e in goc:
        if e.get('_no_accent'):
            continue
        for ck in ('color', 'fill'):
            cv = e.get(ck)
            if cv is not None:
                c_res = resolve_color_token(cv)
                if c_res in ACCENT:
                    dung_mau.add(c_res)
    eff_color_mode = ctx.color_mode if ctx is not None else 'minimal'
    max_accents = 3 if eff_color_mode == 'minimal' else 8
    if eff_color_mode == 'role':
        for msg in _role_color_nudges(spec_raw or []):
            _add_warn('GENERIC_WARNING', msg)
    elif len(dung_mau) > max_accents:
        _add_warn(
            'GENERIC_WARNING',
            f"{len(dung_mau)} accent colors used ({' '.join(sorted(dung_mau))}): above {max_accents}, none stands out",
        )
    # 5 · only boxes joined by arrows
    cam = [x[4] for x in lint_arrows]
    loai = {e['type'] for e in conv}
    hop = [e for e in conv if e['type'] == 'rectangle' and e.get('backgroundColor') != CANH_NEN]
    colorful = ctx is not None and ctx.style == 'colorful'      # there the hue tells the roles apart, not the shape
    if not colorful and loai <= {'rectangle', 'arrow', 'text'} and len(hop) >= 4 and 'arrow' in loai \
            and not (cam and all(a.get('text') for a in cam)) \
            and not any(e.get('strokeStyle') == 'dashed' or (e['type'] == 'rectangle' and e.get('roundness') is None) for e in conv):
        _add_warn(
            'GENERIC_WARNING',
            'figure is only rounded boxes joined by arrows: check references/figure-types.md for a figure type '
            'that SHOWS the mechanism better',
        )
    c2, n2 = duong_doc(conv, goc, lint_arrows, strat)
    for msg in c2:
        _add_err('GENERIC_ERROR', msg)
    for msg in n2:
        _add_warn('GENERIC_WARNING', msg)
    n3 = VC.lint_semantic_shapes(spec_raw, goc, strat, plain_boxes=colorful) if spec_raw is not None else []
    for msg in n3:
        _add_warn('GENERIC_WARNING', msg)
    if spec_raw is not None and (ctx is None or getattr(ctx, 'aws_lint', True)):
        aws_wa = bool(ctx is not None and getattr(ctx, 'aws_check', False))
        aws_title = getattr(ctx, 'doc_title', None) if ctx is not None else None
        for af in _var.lint_aws_spec(spec_raw, include_wa=aws_wa, title=aws_title):
            _add_warn(af.code, af.message, element_id=af.element_id, target_id=af.target_id, patch=af.patch)

    dedup_nhac = list(dict.fromkeys(nhac))
    if diagnostics_out is not None:
        # Preserve exact 1-to-1 message parity with (cung, dedup_nhac) while keeping first-seen structured patch
        seen_warn: set[str] = set()
        for d in raw_diags:
            if d.severity == 'warning':
                if d.message in seen_warn:
                    continue
                seen_warn.add(d.message)
            diagnostics_out.append(d)
    return cung, dedup_nhac


_ORIG_SOAT = soat


def soat_diagnostics(
    conv,
    hinh,
    lint_arrows,
    goc,
    sk=(),
    strat=None,
    spec_raw=None,
    *,
    ctx: RenderContext | None = None,
    compute_detours: bool = True,
) -> tuple[list[str], list[str], list[Diagnostic]]:
    """Run all lint rules and return `(hard_errors, nudges, diagnostics)` from a single source of truth."""
    diags: list[Diagnostic] = []
    if soat is _ORIG_SOAT:
        cung, nhac = soat(
            conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=ctx,
            diagnostics_out=diags, compute_detours=compute_detours,
        )
        return cung, nhac, diags

    # Honor monkeypatched `ve_lint.soat` (e.g. unit-test safety guards) while still returning Diagnostics
    try:
        cung, nhac = soat(
            conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=ctx, diagnostics_out=diags,
        )
    except TypeError:
        cung, nhac = soat(
            conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=ctx,
        )
    recorded = {(d.severity, d.message) for d in diags}
    for msg in cung:
        if ('error', msg) not in recorded:
            recorded.add(('error', msg))
            diags.append(Diagnostic(code='GENERIC_ERROR', severity='error', message=msg))
    for msg in nhac:
        if ('warning', msg) not in recorded:
            recorded.add(('warning', msg))
            diags.append(Diagnostic(code='GENERIC_WARNING', severity='warning', message=msg))
    return cung, nhac, diags


collect_diagnostics = soat_diagnostics


# ───────────────────────── size & dry-run synthesis ─────────────────────────
def _cat(conv, truc):
    """Empty bands across the middle half of the figure along axis 'x' or 'y', nearest the middle first."""
    hop = []
    for e in conv:
        if e.get('isDeleted') or '~life~' in str(e.get('id')):
            continue
        k = 0 if truc == 'x' else 1
        vs = ([e[truc] + p[k] for p in e['points']] if e.get('points')
              else [e[truc], e[truc] + e.get('width' if truc == 'x' else 'height', 0)])
        hop.append((min(vs), max(vs)))
    if not hop:
        return []
    hop.sort()
    lo, hi = hop[0][0], max(b for _, b in hop)
    a0, a1 = lo + (hi - lo) * .25, lo + (hi - lo) * .75
    bang, toi = [], hop[0][1]
    for a, b in hop[1:]:
        if a - toi >= 24 and a0 <= (a + toi) / 2 <= a1:
            bang.append(((a + toi) / 2, a - toi))
        toi = max(toi, b)
    giua = (lo + hi) / 2
    return sorted(bang, key=lambda t: abs(t[0] - giua))


def kich_thuoc(
    conv,
    w,
    h,
    cot,
    max_w=None,
    max_h=None,
    *,
    ctx: RenderContext | None = None,
    diagnostics_out: list[Diagnostic] | None = None,
):
    """• nudges for a figure taller than one screen or too wide for the column, each saying WHERE it can split."""
    lim_h = max_h if max_h is not None else (ctx.max_h if ctx is not None else MAN_CAO)
    lim_w = max_w if max_w is not None else (ctx.max_w if ctx is not None else MAN_RONG)
    nhac, ty = [], min(cot / max(w, 1.0), 1.0)
    chu = [e for e in conv if e['type'] == 'text' and not e.get('isDeleted')]
    if h * ty > lim_h:
        cuts = _cat(conv, 'y')
        seq = any('~life~' in str(e.get('id')) for e in conv)
        if cuts:
            y = cuts[0][0]
            tren = [t for t in chu if t['y'] + t['height'] < y]
            duoi = [t for t in chu if t['y'] > y]
            o = f": an empty band runs across at y≈{y:.0f}"
            if tren and duoi:
                o += (f", between “{max(tren, key=lambda t: t['y'] + t['height'])['text'][:24]}” and "
                      f"“{min(duoi, key=lambda t: t['y'])['text'][:24]}”")
            if seq:
                o += "; repeat the actor row at the top of the second figure"
        else:
            o = ": no empty band crosses its middle, so regroup it (progressive series, or overview plus zoom)"
        msg_h = (f"figure shows {h * ty:.0f}px tall in the {cot}px column, more than one screen ({lim_h}px): "
                 f"split it into {math.ceil(h * ty / max(lim_h - 100, 400))} figures{o}")
        nhac.append(msg_h)
        if diagnostics_out is not None:
            diagnostics_out.append(Diagnostic(
                code='OVERFLOW_CANVAS',
                severity='warning',
                message=msg_h,
                patch={'op': 'split_height', 'diagram_h': round(h * ty, 1), 'max_h': lim_h},
            ))
    if w > lim_w:
        cuts = _cat(conv, 'x')
        o = (f": an empty band runs down at x≈{cuts[0][0]:.0f}, so the two halves can stack or become two figures"
             if cuts else ": stack its parts vertically, or split it")
        msg_w = f"figure is {w:.0f} units wide, so its text shrinks to {ty:.2f}× in the {cot}px column{o}"
        nhac.append(msg_w)
        if diagnostics_out is not None:
            diagnostics_out.append(Diagnostic(
                code='OVERSIZED_WIDTH',
                severity='warning',
                message=msg_w,
                patch={'op': 'compact_width', 'diagram_w': round(w, 1), 'max_w': lim_w, 'scale': round(ty, 3)},
            ))
    return nhac


def kich_thuoc_diagnostics(
    conv,
    w,
    h,
    cot,
    max_w=None,
    max_h=None,
    *,
    ctx: RenderContext | None = None,
) -> tuple[list[str], list[Diagnostic]]:
    """Run `kich_thuoc()` and return `(nudges, diagnostics)`."""
    diags: list[Diagnostic] = []
    nhac = kich_thuoc(conv, w, h, cot, max_w=max_w, max_h=max_h, ctx=ctx, diagnostics_out=diags)
    return nhac, diags


def co_chu(px, mau_chu, w):
    """`(errors, nudges)` about the smallest text of a figure `w` units wide, `px` tall on the page."""
    if px < CHU_MIN:
        return [f"smallest text {px}px (“{mau_chu}”) is below the {CHU_MIN}px limit: figure is {w:.0f} wide, "
                f"stack it vertically or split the figure, do not shrink the text"], []
    if px < CHU_NEN:
        return [], [f"smallest text {px}px (“{mau_chu}”): readable but tight. Figure is {w:.0f} wide, try to make it narrower"]
    return [], []


def uoc_kich_thuoc(conv):
    """`(width, height, smallest font size, its text)` of the exported figure, estimated without a browser.

    Within 2 units of the real height and 4% of the real width on every bundled template.
    """
    xs, ys, font, text = [], [], math.inf, ''
    for e in conv:
        if e.get('isDeleted'):
            continue
        x, y = float(e.get('x', 0)), float(e.get('y', 0))
        for px, py in e.get('points') or [(0, 0), (e.get('width', 0), e.get('height', 0))]:
            xs.append(x + float(px))
            ys.append(y + float(py))
        if e.get('type') == 'text' and str(e.get('text', '')).strip() and float(e.get('fontSize', 16)) < font:
            font, text = float(e.get('fontSize', 16)), str(e['text']).replace('\n', ' ')[:24]
    if not xs:
        return 1.0, 1.0, font, text
    return max(xs) - min(xs) + 2 * LE_XUAT, max(ys) - min(ys) + 2 * LE_XUAT, font, text


def soat_kich_thuoc(conv, ctx: RenderContext):
    """`(errors, nudges)` about text size, width and height, as the render reports them, but without a browser."""
    w, h, font, text = uoc_kich_thuoc(conv)
    loi, nhac = co_chu(round(font * min(ctx.cot / w, 1.0), 1), text, w)
    return loi, nhac + kich_thuoc(conv, w, h, ctx.cot, max_w=ctx.max_w, max_h=ctx.max_h, ctx=ctx)


def _synth_conv(sk, raw, *, conservative: bool = False):
    """Approximate Excalidraw converted elements in pure Python so `--dry-run` / `--validate`
    can execute `soat()`, `duong_doc()`, and `so_voi_nguon()` without launching Chromium.

    Uses `ve_metrics.est_text_box()` so `ve_lint` and `ve_autofix` share identical Nunito/Mono
    bounding-box estimates. Pass `conservative=True` to include the `0.52em` upper bound.
    """
    conv = []
    for idx, o in enumerate(list(sk) + list(raw)):
        e = dict(o)
        e.setdefault('id', f'ic{idx}')
        e.setdefault('isDeleted', False)
        t = e.get('type')
        if t == 'text':
            fs = float(e.get('fontSize', 16))
            mono = bool(e.get('_mono') or e.get('fontFamily') == 3)
            lh = 1.25 if mono else 1.35
            w, h = _vm.est_text_box(e.get('text', ''), size=fs, mono=mono, line_h=lh, conservative=conservative)
            e.setdefault('width', w)
            e.setdefault('height', h)
            al = e.get('textAlign', 'left')
            if al == 'center':
                e['x'] = e['x'] - w / 2
            elif al == 'right':
                e['x'] = e['x'] - w
            if e.get('_mono'):
                e['fontFamily'] = 3
        elif t in ('arrow', 'line') and e.get('points'):
            xs = [p[0] for p in e['points']]
            ys = [p[1] for p in e['points']]
            e.setdefault('width', max(xs) - min(xs))
            e.setdefault('height', max(ys) - min(ys))
        else:
            e.setdefault('width', 0)
            e.setdefault('height', 0)
        conv.append(e)
        lab = o.get('label')
        if isinstance(lab, dict) and lab.get('text'):
            fs = float(lab.get('fontSize', 16))
            est_w, est_h = _vm.est_text_box(
                lab['text'], size=fs, mono=False, line_h=1.35, conservative=conservative,
            )
            if t in ('rectangle', 'ellipse', 'diamond'):
                he = {'rectangle': 1.0, 'ellipse': 0.72, 'diamond': 0.52}[t]
                bw = min(est_w, e['width'] * he)
                bh = min(est_h, e['height'] * he)
                bx = e['x'] + (e['width'] - bw) / 2
                by = e['y'] + (e['height'] - bh) / 2
            elif t in ('arrow', 'line') and e.get('points'):
                abs_pts = [(e['x'] + p[0], e['y'] + p[1]) for p in e['points']]
                mx, my, _ = VCONN.point_along(abs_pts, 0.5, curved=bool(e.get('roundness')))
                bw, bh = est_w, est_h
                bx, by = mx - bw / 2, my - bh / 2
            else:
                bw, bh = est_w, est_h
                bx, by = e['x'], e['y']
            conv.append({
                'type': 'text', 'id': f"{e['id']}~txt", 'containerId': e['id'],
                'text': str(lab['text']), 'fontSize': fs,
                'strokeColor': lab.get('strokeColor', MAU['ink']),
                'x': bx, 'y': by, 'width': bw, 'height': bh, 'isDeleted': False,
            })
    return conv
