"""Linting, reading-path checks, text-width estimation, size/source checks, and browser audit script.

All style- and target-dependent checks (`soat`, `ngang_ve`, `kich_thuoc`) accept an optional
`ctx: RenderContext | None = None` so they run cleanly without reading module globals.
"""
from __future__ import annotations

import json
import math
import re

import ve_core as _vc
from ve_core import (
    ACCENT,
    CANH_NEN,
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
    rong_chu,
)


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


def _sample_arrow_pts(pts, spec, steps: int = 8):
    """Sample a curved 3-point quadratic Bezier arrow into `steps` chords for accurate collision checks."""
    if not _is_curved_3pt(pts, spec):
        return pts
    p0, p1, p2 = pts
    return [
        (
            ((1.0 - k / steps) ** 2) * p0[0] + 2 * (1.0 - k / steps) * (k / steps) * p1[0] + ((k / steps) ** 2) * p2[0],
            ((1.0 - k / steps) ** 2) * p0[1] + 2 * (1.0 - k / steps) * (k / steps) * p1[1] + ((k / steps) ** 2) * p2[1],
        )
        for k in range(steps + 1)
    ]


def _goi_y_duong(e, A, B, than):
    """Try the usual detours on a crossing `from`/`to` arrow and name the first one that crosses nothing,
    as the exact spec text to add, so the nudge says where the fix is instead of only that there is a problem."""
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
            return ', '.join(f'"{k}": {json.dumps(v)}' for k, v in t.items())
    return None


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
    w = max((len(l) for l in str(e['text']).split('\n')), default=0) * e['fontSize'] * 0.6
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
    if e.get('fontFamily') == 3 or eff_style != 'sketch':
        return e['x'], e['x'] + e['width']
    w = e['width'] * 0.88
    x = e['x'] + {'center': (e['width'] - w) / 2, 'right': e['width'] - w}.get(e.get('textAlign'), 0)
    return x, x + w


def soat(conv, hinh, lint_arrows, goc, sk=(), strat=None, spec_raw=None, *, ctx: RenderContext | None = None):
    """Run all geometric, overlap, contrast, accent, reading-path, and semantic-shape lint rules."""
    eff_style = ctx.style if ctx is not None else 'sketch'
    cung, nhac = [], []
    conv = [_mono_that(e) for e in conv]
    by = {e['id']: e for e in conv}
    # 0 · Excalidraw silently GROWS a shape when its text does not fit
    for s in sk:
        c = by.get(s.get('id'))
        if c and s.get('label') and s['type'] in ('rectangle', 'ellipse', 'diamond') and s.get('strokeColor') != 'transparent':
            if c['width'] > s['width'] + 2 or c['height'] > s['height'] + 2:
                t, fs = s['label']['text'], s['label'].get('fontSize', 20)
                bt = next((e for e in conv if e['type'] == 'text' and e.get('containerId') == c['id']), None)
                quan = bt is not None and bt['text'].count('\n') > t.count('\n')
                he, pad = {'diamond': (2.0, 24), 'ellipse': (1.42, 20)}.get(s['type'], (0, 0))
                if he:
                    rong = max((sum(0.65 if ch.isupper() else 0.52 for ch in l) for l in t.split('\n')), default=0) * fs
                    cao = (t.count('\n') + 1) * fs * 1.35
                    fix = (f"a {s['type']} fits its text only in its middle {'half' if he == 2 else '70%'}: "
                           f"`w` at least {he:g} × text width + {pad} = {max(he * rong + pad, s['width'] + 6):.0f}, "
                           f"`h` at least {he:g} × lines × size × 1.35 + {pad} = {he * cao + pad:.0f}; "
                           f"or shorten the text, or break it into two lines")
                elif c['width'] <= s['width'] + 2 and quan:
                    can = max((sum(0.65 if ch.isupper() else 0.52 for ch in l) for l in t.split('\n')), default=0)
                    can = max(can * fs + 16, s['width'] + 6)
                    fix = (f"the text wrapped, so widen it, not heighten it: `w` (`cw` in a cells strip) at least "
                           f"(lowercase × 0.52 + capitals × 0.65) × size + 16, and more than the current w: {can:.0f}")
                elif c['width'] <= s['width'] + 2:
                    fix = (f"the text did not wrap, the box is too short for its lines: `h` (`ch`) at least "
                           f"lines × size × 1.35 + 11 = {(t.count(chr(10)) + 1) * fs * 1.35 + 11:.0f}")
                else:
                    fix = "set a larger w/h"
                cung.append(f"shape '{s['id']}' grew from {s['width']:.0f}×{s['height']:.0f} to {c['width']:.0f}×{c['height']:.0f} "
                            f"because text “{s['label']['text'][:20]}” does not fit: {fix}")
            else:
                t, fs = s['label']['text'], s['label'].get('fontSize', 20)
                bt = next((e for e in conv if e['type'] == 'text' and e.get('containerId') == c['id']), None)
                if bt is not None and bt['text'].count('\n') > t.count('\n'):
                    can = max((sum(0.65 if ch.isupper() else 0.52 for ch in l) for l in t.split('\n')), default=0)
                    can = max(can * fs + 16, s['width'] + 6)
                    loi = f"text “{t[:20]}” in shape '{s['id']}' wrapped to “{bt['text'][:24]}” without growing the box"
                    if set(bt['text'].split()) - set(t.split()):
                        cung.append(f"{loi}, splitting a word: widen `w` (`cw`) to about {can:.0f}")
                    else:
                        nhac.append(f"{loi}: widen `w` (`cw`) to about {can:.0f}, or put the `\\n` in the spec yourself")
    # 1 · text overflows the shape that contains it
    for e in conv:
        if e['type'] == 'text' and e.get('containerId') and e['containerId'] in by:
            c = by[e['containerId']]
            if c['type'] in ('rectangle', 'ellipse', 'diamond') and c.get('strokeColor') != 'transparent':
                he = {'rectangle': 1.0, 'ellipse': 0.72, 'diamond': 0.52}[c['type']]
                if e['width'] > c['width'] * he + 2 or e['height'] > c['height'] * he + 2:
                    cung.append(f"text “{e['text'][:28]}” overflows its shape: enlarge the shape's w/h, do not shrink the font")
    # 2 · arrow passes through a shape (or semantic component anchor) that is not one of its two ends
    than = [h for h in hinh.values()
            if not h.get('ghost') and not h.get('under') and '~' not in str(h.get('id', ''))
            and (h['t'] in SHAPES or (h['t'] == 'anchor' and not str(h.get('id', '')).startswith('note@')
                                      and h.get('w', 0) >= 24 and h.get('h', 0) >= 24))]
    for a, b, pts, dau, spec in lint_arrows:
        if a is None:
            A = {'x': pts[0][0], 'y': pts[0][1], 'w': 0, 'h': 0}
            B = {'x': pts[-1][0], 'y': pts[-1][1], 'w': 0, 'h': 0}
            a, b = f"({pts[0][0]:.0f},{pts[0][1]:.0f})", f"({pts[-1][0]:.0f},{pts[-1][1]:.0f})"
        else:
            A, B = hinh[a], hinh[b]
            for at_k, side_k in (('fromAt', 'fromSide'), ('toAt', 'toSide')):
                if spec.get(at_k) is not None and not spec.get(side_k):
                    nhac.append(f"arrow {a} → {b} sets {at_k} without {side_k}, so {at_k} is ignored: add {side_k}")
            fs, ts, rt = spec.get('fromSide'), spec.get('toSide'), spec.get('route')
            if rt in ('hv', 'vh') and fs and ts:
                if fs in ('top', 'bottom') and ts in ('top', 'bottom'):
                    nhac.append(f"arrow {a} → {b} uses route='{rt}' between two vertical sides ({fs}/{ts}), which slides along a border: use 'vhv'")
                elif fs in ('left', 'right') and ts in ('left', 'right'):
                    nhac.append(f"arrow {a} → {b} uses route='{rt}' between two horizontal sides ({fs}/{ts}), which slides along a border: use 'hvh'")
        dai = sum(math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(len(pts) - 1))
        if a != b and dai < (22 if dau < 2 else 64):
            nhac.append(f"arrow {a} → {b} is only {dai:.0f} long for {dau} head(s), the heads hide the line: move the two shapes "
                        f"apart (each end stops 6 units off its shape, so leave {(22 if dau < 2 else 64) + 12} or more between them)")
        h = _xuyen(_sample_arrow_pts(pts, spec), A, B, than)
        if h:
            goi = _goi_y_duong(spec, A, B, than) if spec.get('from') and spec['from'] != spec.get('to') else None
            nhac.append(f"arrow {a} → {b} crosses shape '{h.get('id')}': "
                        + (f"{goi} clears it" if goi else "use bend, route, or move the shape"))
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
                nhac.append(f"an arrow ends where another starts ({hx:.0f},{hy:.0f}): give one of them fromAt/toAt "
                            f"or another side so each end has its own spot")
    # 2d · two arrows leave (or reach) the same spot in the same direction
    def _dir(p, q):
        L = math.hypot(q[0] - p[0], q[1] - p[1])
        return ((q[0] - p[0]) / L, (q[1] - p[1]) / L, L) if L else (0, 0, 0)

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
                    nhac.append(f"arrows {a1} → {b1} and {a2} → {b2} {ten} ({k1[0]:.0f},{k1[1]:.0f}) in the same direction and "
                                f"share {min(l1, l2):.0f} units of stroke: give one fromAt/toAt or another side")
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
                nhac.append(f"pointer arrow at ({tx:.0f},{ty:.0f}) crosses or lands on another arrow's arrowhead: "
                            f"point at the middle of that arrow's shaft instead")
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
        for idx2, a2, b2, p2, _d2, sp2 in ra[i + 1:]:
            if a1 is not None and a1 == a2 or a1 is not None and b1 == b2:
                continue
            if idx2 in jumped1:
                continue
            s2 = _sample_arrow_pts(p2, sp2)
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
                        nhac.append(f"arrow {a1 or 'points'} → {b1 or 'points'} crosses arrow {a2 or 'points'} → {b2 or 'points'} "
                                    f"at ({xy[0]:.0f},{xy[1]:.0f}): reroute one (bend, route, fromSide) or move a shape")
                        break
                else:
                    continue
                break
    # 2b · label longer than the arrow carrying it, or overlapping its own arrowhead
    _HEAD_LONG = {'arrow', 'triangle', 'triangle_outline', 'diamond', 'diamond_outline'}
    for e in conv:
        if e['type'] == 'text' and e.get('containerId') and by.get(e['containerId'], {}).get('type') == 'arrow':
            ar = by[e['containerId']]
            pts_a = ar.get('points') or []
            if len(pts_a) >= 2:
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
            if doc > dai - 14:
                nhac.append(f"label “{e['text'][:24]}” spans {doc:.0f} along an arrow only {dai:.0f} long, no room left for the line: "
                            f"move the two shapes apart, shorten the label, or make it a note")
            elif co_dau and (dai - doc) / 2 < 21:
                nhac.append(f"label “{e['text'][:24]}” ({doc:.0f} along a {dai:.0f}-long arrow) overlaps its own arrowhead: "
                            f"use labelDy/labelDx to float it beside the line, shorten it, or widen the gap")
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
                    nhac.append(f"the arrowhead at ({px:.0f},{py:.0f}) is cut by the border of '{h.get('id')}' "
                                f"{bien:.0f} units away: move that border 30+ units clear of the tip, or move the head")
                    break
                if not trong(px, py) and (trong(*w1) or trong(*w2)):
                    nhac.append(f"an arrowhead wing at ({px:.0f},{py:.0f}) cuts into '{h.get('id')}': "
                                f"approach it more squarely or move the arrow tip clear of its border")
                    break
    # 3 · free text overlaps other text or cuts a shape border
    free = [e for e in conv if e['type'] == 'text' and not e.get('containerId')]
    alltext = [e for e in conv if e['type'] == 'text']

    def giao(p, q):
        w = min(p['x'] + p['width'], q['x'] + q['width']) - max(p['x'], q['x'])
        h = min(p['y'] + p['height'], q['y'] + q['height']) - max(p['y'], q['y'])
        return max(w, 0) * max(h, 0)

    def dung_chu(p, q):
        (p0, p1), (q0, q1) = ngang_ve(p, style=eff_style), ngang_ve(q, style=eff_style)
        tp, tq = p['height'] * 0.15, q['height'] * 0.15
        w = min(p1, q1) - max(p0, q0)
        h = min(p['y'] + p['height'] - tp, q['y'] + q['height'] - tq) - max(p['y'] + tp, q['y'] + tq)
        return w >= 6 and h >= 6

    seen = set()
    for f in free:
        for o in alltext:
            if o is f or (o['id'], f['id']) in seen:
                continue
            if giao(f, o) > 0.18 * min(f['width'] * f['height'], o['width'] * o['height']) or dung_chu(f, o):
                seen.add((f['id'], o['id']))
                xuong, len_ = o['y'] + o['height'] + 4 - f['y'], f['y'] + f['height'] + 4 - o['y']
                nhac.append(f"text “{f['text'][:22]}” overlaps text “{o['text'][:22]}”: move it to y≈{f['y'] + xuong:.0f} "
                            f"(down {xuong:.0f}) or y≈{f['y'] - len_:.0f} (up {len_:.0f})")
    bound_texts = [e for e in conv if e['type'] == 'text' and e.get('containerId')]
    for i_bt, p in enumerate(bound_texts):
        for q in bound_texts[i_bt + 1:]:
            if p['containerId'] == q['containerId'] or (p['id'], q['id']) in seen or (q['id'], p['id']) in seen:
                continue
            if giao(p, q) > 0.18 * min(p['width'] * p['height'], q['width'] * q['height']) or dung_chu(p, q):
                seen.add((p['id'], q['id']))
                nhac.append(f"bound label “{p['text'][:22]}” overlaps bound label “{q['text'][:22]}”: "
                            f"adjust stepAt/pillAt/labelDy or widen spacing")
    for f in free:
        fx0, fx1 = ngang_ve(f, style=eff_style)
        f_ve = dict(f, x=fx0, width=fx1 - fx0)
        for s in conv:
            if s['type'] != 'rectangle' or s.get('strokeColor') == 'transparent' \
                    or '~ico~' in str(s.get('id', '')) or '~gly~' in str(s.get('id', '')):
                continue
            g, dt = giao(f_ve, s), max(f_ve['width'] * f_ve['height'], 1e-9)
            if 0.12 * dt < g < 0.88 * dt:
                bx = (f" (box x {s['x']:.0f}-{s['x'] + s['width']:.0f}, y {s['y']:.0f}-{s['y'] + s['height']:.0f})"
                      if str(s['id']).startswith('_') else '')
                nhac.append(f"text “{f['text'][:22]}” straddles the border of shape '{s['id']}'{bx}: {_ra_vao(f_ve, s)}")
            elif g >= 0.88 * dt and s['width'] >= 3 * f_ve['width'] and s['height'] >= 3 * f_ve['height'] \
                    and not str(f['id']).startswith(f"{s['id']}."):
                ke = min(f_ve['x'] - s['x'], f_ve['y'] - s['y'], s['x'] + s['width'] - f_ve['x'] - f_ve['width'],
                         s['y'] + s['height'] - f_ve['y'] - f_ve['height'])
                if -1 < ke < 4:
                    nhac.append(f"text “{f['text'][:22]}” touches the border of shape '{s['id']}' "
                                f"({ke:.0f} units inside): keep 6+ units clear")
            elif 0 < g < dt * 0.995 and not str(f['id']).startswith(f"{s['id']}."):
                if g >= 0.88 * dt:
                    vuot = max(0, s['x'] - f_ve['x'], f_ve['x'] + f_ve['width'] - (s['x'] + s['width']),
                               s['y'] - f_ve['y'], f_ve['y'] + f_ve['height'] - (s['y'] + s['height']))
                else:
                    ow = min(f_ve['x'] + f_ve['width'], s['x'] + s['width']) - max(f_ve['x'], s['x'])
                    oh = min(f_ve['y'] + f_ve['height'], s['y'] + s['height']) - max(f_ve['y'], s['y'])
                    vuot = min(ow, oh)
                if vuot >= 3:
                    nhac.append(f"text “{f['text'][:22]}” crosses the border of shape '{s['id']}' by {vuot:.0f} units: "
                                f"{_ra_vao(f_ve, s)}")
    # 3a · a label touching the hollow ring of a `zero-one`/`zero-many` end
    for r in (e for e in conv if e['type'] == 'ellipse' and str(e.get('id', '')).startswith('_zero')):
        vong = {'x': r['x'] - 3, 'y': r['y'] - 3, 'width': r['width'] + 6, 'height': r['height'] + 6}
        for f in alltext:
            if giao(f, vong) > 0:
                nhac.append(f"label “{f['text'][:22]}” touches the ring of a zero-one/zero-many end: "
                            f"raise it with labelDy, slide it with labelAt, or lengthen the edge")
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
                    nhac.append(f"label “{f['text'][:22]}” touches the bar or crow of an ER end at ({tip[0]:.0f},{tip[1]:.0f}): "
                                f"slide it with labelAt toward the middle of the edge, or raise it with labelDy")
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
                    nhac.append(f"fragment guard “{t['text'][:26]}” runs across the lifeline of '{ai}': shorten the "
                                f"condition, or raise `gap` by about {t['x'] + t['width'] - L['x'] + 8:.0f}")
                else:
                    nhac.append(f"sequence label “{t['text'][:26]}” runs across the lifeline of '{ai}': shorten it, "
                                f"or raise `gap` (this label needs about {t['width'] + 30:.0f})")
    # 3d · an arrow's stroke runs through free text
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

    for ar in (e for e in conv if len(e.get('points', [])) >= 2 and (e['type'] == 'arrow' or
               (e['type'] == 'line' and '~life~' not in str(e.get('id', '')) and '~gly~' not in str(e.get('id', ''))
                and not _la_dau_nho(e)))):
        P = [(ar['x'] + p[0], ar['y'] + p[1]) for p in ar['points']]
        for f in (free if ar['type'] == 'arrow' else [g for g in alltext if not _che(g, ar)]):
            r = {'x': f['x'], 'y': f['y'], 'w': f['width'], 'h': f['height']}
            nhan = ar['type'] == 'arrow' and str(f.get('id', '')).startswith('_lab')
            cat = [k for k in range(len(P) - 1) if _cat_doan_hcn(P[k], P[k + 1], r, co=-1 if nhan else 2)]
            if cat:
                (x1, y1), (x2, y2) = P[cat[0]], P[cat[0] + 1]
                doc = abs(y2 - y1) / max(abs(x2 - x1), 1e-6)
                if doc > 3:
                    can = (f"the line is near vertical, so shift it sideways: labelDx at least "
                           f"{f['width'] / 2 + 6:.0f} (half its width + 6)")
                elif doc > 0.05:
                    can = (f"on this slope (1:{1 / doc:.1f}) give it labelDy of at least "
                           f"{f['height'] / 2 + f['width'] / 2 * doc + 4:.0f} (half its height + half its width × slope + 4)")
                else:
                    can = f"give it at least {f['height'] / 2 + 4:.0f} units of labelDy (half its height + 4)"
                nhac.append(f"arrow label “{f['text'][:22].replace(chr(10), ' ')}” rests on an arrow's line: {can}, or move it"
                            if nhan else
                            (f"an arrow's line runs through text “{f['text'][:22]}”: move the text, or the arrow's side/route"
                             if ar['type'] == 'arrow' else
                             f"a `line` runs through text “{f['text'][:22]}”: move the text, or end the line before it"))
    # 3e · a hand-placed `cross`/`check` lies on free text
    _bao = set()
    for mk in (e for e in conv if e['type'] == 'line' and '~mark~' in str(e.get('id', ''))):
        P = [(mk['x'] + p[0], mk['y'] + p[1]) for p in mk['points']]
        for f in free:
            r = {'x': f['x'], 'y': f['y'], 'w': f['width'], 'h': f['height']}
            goc_mk = str(mk['id']).rsplit('~', 1)[0]
            if (goc_mk, id(f)) not in _bao and any(_cat_doan_hcn(P[k], P[k + 1], r, co=2) for k in range(len(P) - 1)):
                _bao.add((goc_mk, id(f)))
                nhac.append(f"a cross/check mark lies on text “{f['text'][:22]}”: put the mark at a shape's corner "
                            f"clear of any text, or move the text")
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
                c0 = _tuong_phan(fp[0], bp[0])
                c1 = _tuong_phan(fp[1], bp[1])
                if min(c0, c1) < 3.0:
                    th = 'dark' if c1 < c0 else 'light'
                    nhac.append(f"text “{f['text'][:22]}” ({ftok}) over filled shape '{bg.get('id')}' ({btok}) has "
                                f"{min(c0, c1):.2f}:1 contrast in {th} mode (below 3:1): use color 'ink' or move off the fill")
    # 4 · too many accent colors
    dung_mau = ({e.get('color') for e in goc if not e.get('_no_accent') and e.get('color') in ACCENT}
                | {e.get('fill') for e in goc if not e.get('_no_accent') and e.get('fill') in ACCENT})
    if len(dung_mau) > 3:
        nhac.append(f"{len(dung_mau)} accent colors used ({' '.join(sorted(dung_mau))}): above 3, none stands out")
    # 5 · only boxes joined by arrows
    cam = [x[4] for x in lint_arrows]
    loai = {e['type'] for e in conv}
    hop = [e for e in conv if e['type'] == 'rectangle' and e.get('backgroundColor') != CANH_NEN]
    if loai <= {'rectangle', 'arrow', 'text'} and len(hop) >= 4 and 'arrow' in loai \
            and not (cam and all(a.get('text') for a in cam)) \
            and not any(e.get('strokeStyle') == 'dashed' or (e['type'] == 'rectangle' and e.get('roundness') is None) for e in conv):
        nhac.append('figure is only rounded boxes joined by arrows: check references/figure-types.md for a figure type '
                    'that SHOWS the mechanism better')
    c2, n2 = duong_doc(conv, goc, lint_arrows, strat)
    n3 = VC.lint_semantic_shapes(spec_raw, goc, strat) if spec_raw is not None else []
    return cung + c2, list(dict.fromkeys(nhac + n2 + n3))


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


def kich_thuoc(conv, w, h, cot, max_w=None, max_h=None, *, ctx: RenderContext | None = None):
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
        nhac.append(f"figure shows {h * ty:.0f}px tall in the {cot}px column, more than one screen ({lim_h}px): "
                    f"split it into {math.ceil(h * ty / max(lim_h - 100, 400))} figures{o}")
    if w > lim_w:
        cuts = _cat(conv, 'x')
        o = (f": an empty band runs down at x≈{cuts[0][0]:.0f}, so the two halves can stack or become two figures"
             if cuts else ": stack its parts vertically, or split it")
        nhac.append(f"figure is {w:.0f} units wide, so its text shrinks to {ty:.2f}× in the {cot}px column{o}")
    return nhac


def _synth_conv(sk, raw):
    """Approximate Excalidraw converted elements in pure Python so `--dry-run` / `--validate`
    can execute `soat()`, `duong_doc()`, and `so_voi_nguon()` without launching Chromium."""
    conv = []
    for idx, o in enumerate(list(sk) + list(raw)):
        e = dict(o)
        e.setdefault('id', f'ic{idx}')
        e.setdefault('isDeleted', False)
        t = e.get('type')
        if t == 'text':
            fs = e.get('fontSize', 16)
            w = rong_chu(e.get('text', ''), fs) * (1.16 if e.get('_mono') else 1.0)
            h = (str(e.get('text', '')).count('\n') + 1) * fs * (1.25 if e.get('_mono') else 1.35)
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
            fs = lab.get('fontSize', 16)
            est_w = rong_chu(lab['text'], fs)
            est_h = (str(lab['text']).count('\n') + 1) * fs * 1.35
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
