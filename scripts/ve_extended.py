"""Extended semantic & diagram primitives for `scripts/ve.py` (Phase P4).

Pure-Python macros using ONLY canonical `engine/theme.py` light tokens (via `ve_core.mau`/`nen`)
so `T.audit(svg)` always returns `[]` in both light and dark modes:
  - `c4`        — C4 Model (person, system, container, component, external, boundary)
  - `k8s`       — Kubernetes resources (ingress, svc, deployment, pod, statefulset, pvc, secret, configmap, cronjob, namespace)
  - `cloudzone` — Cloud Provider Zone alias delegating to `frame` (`aws-account`, `aws-vpc`, `aws-az`, `gcp-project`, `gcp-vpc`, `azure-vnet`, `k8s-namespace`)
  - `uml`       — UML Class / Interface / Abstract / Component (auto-sized 3-compartment box + dual-tab icon)
  - `state`     — UML State / Initial / Final / Choice / Composite State (with entry/do/exit & history)
  - `brace`     — Typographic curly brace annotation (`left`/`right`/`top`/`bottom`, explicit or auto-spanning `targets`)
  - `sticky`    — Sticky note card with folded corner detail
  - `bubble`    — Speech / thought callout bubble with seamless directional tail
  - `gantt`     — Gantt / project roadmap timeline (groups, milestones, today marker, dependencies)
  - `mindmap`   — Branching radial / left / right mindmap with organic curved branches & zero collisions
  - `bar`       — Horizontal / vertical / stacked multi-series bar chart with value labels & legend
  - `donut`     — Donut / pie chart rendered as smooth closed polygon arcs with center readout & legend
"""
from __future__ import annotations

import math

import ve_components as VC
import ve_layout as VLAY


# ───────────────────────── shared text & geometry helpers ─────────────────────────
_DEFAULT_SERIES_COLORS = ('l4', 'l3', 'l6', 'node', 'heap', 'warn', 'err', 'l7')
_FILLABLE = frozenset({'l2', 'l3', 'l4', 'l6', 'l7', 'err', 'warn', 'node', 'heap', 'hot'})


def _est_w(txt, sz=16) -> float:
    """Estimate rendered text width in Nunito/Patrick Hand."""
    if not txt:
        return 0.0
    return max((sum(0.66 if ch.isupper() else 0.54 for ch in line) for line in str(txt).split('\n')), default=0.0) * sz


def _est_h(txt, sz=16, lh=1.35) -> float:
    if not txt:
        return 0.0
    return (str(txt).count('\n') + 1) * sz * lh


def _wrap_text(txt: str, max_w: float, sz: float) -> str:
    """Word-wrap `txt` cleanly to fit within `max_w` at font size `sz`, preserving explicit newlines."""
    if not txt:
        return ''
    max_w = max(max_w, sz * 4.0)
    out_lines: list[str] = []
    for para in str(txt).split('\n'):
        words = para.split(' ')
        cur = ''
        for w in words:
            cand = f'{cur} {w}'.strip() if cur else w
            if _est_w(cand, sz) <= max_w or not cur:
                cur = cand
            else:
                out_lines.append(cur)
                cur = w
        out_lines.append(cur)
    return '\n'.join(out_lines)


def _safe_fill_tok(c: str, default: str = 'soft') -> str:
    if c in _FILLABLE:
        return c
    return default


def _text_on_fill(fill_tok: str | None, explicit_text_color: str | None = None, default: str = 'ink') -> str:
    """Always use high-contrast `ink` on solid tinted fills unless caller overrides safely."""
    if explicit_text_color:
        return explicit_text_color
    if fill_tok and fill_tok not in ('', 'soft', 'paper', 'card'):
        return 'ink'
    return default


def _secondary_on_fill(fill_tok: str | None) -> tuple[str, int]:
    """Return `(color_token, opacity)` for secondary/subtitle text that stays >= 4.5:1 on tinted fills."""
    if fill_tok and fill_tok not in ('', 'soft', 'paper', 'card'):
        return 'ink', 80
    return 'muted', 100


def _fmt_num(val) -> str:
    if isinstance(val, int) or (isinstance(val, float) and val.is_integer()):
        return str(int(val))
    return f'{val:.1f}'


def _cubic_pts(p0, p1, p2, p3, steps=8):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append([round(x, 2), round(y, 2)])
    return pts


def _quad_pts(p0, p1, p2, steps=5):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
        pts.append([round(x, 2), round(y, 2)])
    return pts


def _pill_pair(ctx, box_id: str, x: float, y: float, w: float, h: float, text: str,
               size: int, color: str, fill: str, *, text_color: str = 'ink',
               weight: float = 1.4, under: bool = False, no_accent: bool = True,
               chart: bool = False) -> list[dict]:
    """Render a compact pill badge using a border box + centered ghost label so Excalidraw never stretches its height."""
    box = {'t': 'box', 'id': box_id, 'x': x, 'y': y, 'w': w, 'h': h,
           'color': color, 'fill': fill, 'weight': weight, 'rough': 0, '_no_accent': no_accent}
    if under:
        box['under'] = True
    if chart:
        box['chart'] = True
    lbl = ctx['khung']({'x': x, 'y': y - 4, 'w': max(8.0, w), 'h': h + 8,
                        'text': text, 'size': size, 'color': text_color})
    return [box, lbl]


# ───────────────────────── 1. C4 Model (`c4`) ─────────────────────────
_C4_DEFAULTS = {
    'person':    {'color': 'l4',    'fill': 'l4',   'dashed': False, 'tag': 'Person'},
    'system':    {'color': 'l4',    'fill': 'l4',   'dashed': False, 'tag': 'Software System'},
    'container': {'color': 'l3',    'fill': 'l3',   'dashed': False, 'tag': 'Container'},
    'component': {'color': 'l4',    'fill': 'soft', 'dashed': False, 'tag': 'Component'},
    'external':  {'color': 'muted', 'fill': 'soft', 'dashed': True,  'tag': 'External System'},
    'boundary':  {'color': 'l2',    'fill': 'soft', 'dashed': True,  'tag': 'Boundary'},
}


def m_c4(e, ctx):
    """C4 Model element (`person`, `system`, `container`, `component`, `external`, or boundary with `contains`)."""
    x, y = float(e['x']), float(e['y'])
    pid = e.get('id') or f'c4@{x:.0f},{y:.0f}'
    kind = str(e.get('kind', 'container')).strip().lower()
    if kind not in _C4_DEFAULTS:
        kind = 'container'
    is_ext = bool(e.get('external')) or kind == 'external'
    defs = _C4_DEFAULTS['external' if is_ext else kind]

    user_colored = ('color' in e) or ('fill' in e)
    c = e.get('color', defs['color'])
    f = e.get('fill', defs['fill'])
    dashed = e.get('dashed', defs['dashed'])
    wt = e.get('weight', 2)
    fs = e.get('size', 17)
    no_acc = not user_colored

    title = str(e.get('title') or e.get('text') or '')
    desc = str(e.get('desc') or (e.get('text') if e.get('title') else '') or e.get('sub') or '')
    raw_tech = e.get('tech')
    if raw_tech:
        t_str = str(raw_tech).strip()
        tech_line = t_str if (t_str.startswith('[') and t_str.endswith(']')) else f'[{t_str}]'
    elif kind in ('person', 'system', 'external') or is_ext:
        lbl = 'External Person' if (kind == 'person' and is_ext) else defs['tag']
        tech_line = f'[{lbl}]'
    else:
        tech_line = f"[{defs['tag']}]"

    # C4 Boundary frame (`kind: "boundary"`, or resolved via `contains` / `under: True` with explicit w/h)
    if kind == 'boundary' or (e.get('under') and 'w' in e and 'h' in e):
        head_txt = f'{title}  {tech_line}'.strip() if title else tech_line
        min_bw = max(220.0, _est_w(head_txt, 15) + 32.0)
        w = float(e['w']) if e.get('w') is not None else min_bw
        h = float(e['h']) if e.get('h') is not None else 140.0
        out = [
            {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
             'color': c, 'fill': e.get('fill', 'soft'), 'dashed': e.get('dashed', True),
             'weight': e.get('weight', 1.5), 'under': True, '_no_accent': no_acc},
            {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'under': True},
        ]
        out.append({'t': 'text', 'x': x + 14, 'y': y + 8, 'text': head_txt, 'size': 15,
                    'color': 'ink' if c == 'warn' else c})
        if desc:
            if '\n' not in desc and _est_w(head_txt, 15) + _est_w(desc, 13) + 42.0 <= w:
                out.append({'t': 'text', 'x': x + w - 14, 'y': y + 9, 'text': desc, 'size': 13,
                            'color': 'muted', 'align': 'right'})
            else:
                wrapped_sub = _wrap_text(desc, max(120.0, w - 28.0), 13)
                out.append({'t': 'text', 'x': x + 14, 'y': y + 29, 'text': wrapped_sub, 'size': 13,
                            'color': 'muted', 'align': 'left'})
        return out

    # Auto-size card width & height cleanly
    tech_sz = max(13, fs - 3)
    desc_sz = max(13, fs - 2)
    min_w = max(176.0, _est_w(title, fs) + 40.0, _est_w(tech_line, tech_sz) + 34.0)
    w = float(e['w']) if e.get('w') else min(max(min_w, 196.0), 280.0)
    wrapped_desc = _wrap_text(desc, w - 28.0, desc_sz) if desc else ''

    title_h = _est_h(title, fs, 1.32) if title else 0.0
    tech_h = _est_h(tech_line, tech_sz, 1.30) if tech_line else 0.0
    desc_h = _est_h(wrapped_desc, desc_sz, 1.32) if wrapped_desc else 0.0

    head_d = min(40.0, max(30.0, round(w * 0.20))) if kind == 'person' else 0.0
    body_top_off = round(head_d * 0.72) if kind == 'person' else 0.0
    top_pad = (round(head_d * 0.36) + 10.0) if kind == 'person' else (24.0 if e.get('badge') else 14.0)
    bot_pad = 14.0
    gap1 = 4.0 if (title and tech_line) else 0.0
    gap2 = 8.0 if (wrapped_desc and (title or tech_line)) else 0.0
    needed_body_h = top_pad + title_h + gap1 + tech_h + gap2 + desc_h + bot_pad
    min_total_h = body_top_off + max(needed_body_h, 76.0)
    h = max(float(e['h']), min_total_h) if e.get('h') else round(min_total_h, 1)

    body_y = y + body_top_off
    body_h = h - body_top_off
    tc = _text_on_fill(f, e.get('textColor'))
    sc, sc_op = _secondary_on_fill(f)

    out = [
        {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': body_y, 'w': w, 'h': body_h,
         'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
         'dashed': dashed, 'weight': wt, '_no_accent': no_acc},
    ]

    if kind == 'person':
        # Signature C4 person circular head sitting cleanly on top shoulder
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~head',
                    'x': x + (w - head_d) / 2, 'y': y, 'w': head_d, 'h': head_d,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'dashed': dashed, 'weight': wt, '_no_accent': no_acc})

    # Optional badge pill (top-left, avoiding icon badge at top-right)
    raw_badge = e.get('badge')
    if raw_badge:
        bspec = {'text': str(raw_badge)} if not isinstance(raw_badge, dict) else dict(raw_badge)
        btxt = str(bspec.get('text', '')).strip()
        if btxt:
            bsz = bspec.get('size', 13)
            bw = _est_w(btxt, bsz) + 18
            bh = 22
            bc = bspec.get('color', c)
            bf = bspec.get('fill', 'soft')
            out.extend(_pill_pair(ctx, f'{pid}~gly~bdg', x + 8, body_y - bh / 2, bw, bh,
                                  btxt, bsz, bc, bf, text_color=_text_on_fill(bf), weight=1.5))

    # Vertically centered text block inside card body
    content_h = title_h + gap1 + tech_h + gap2 + desc_h
    cy = body_y + top_pad + max(0.0, (body_h - top_pad - bot_pad - content_h) / 2.0)
    if title:
        out.append(ctx['khung']({'x': x + 10, 'y': cy, 'w': w - 20, 'h': title_h + 4,
                                 'text': title, 'size': fs, 'color': tc}))
        cy += title_h + gap1
    if tech_line:
        out.append(ctx['khung']({'x': x + 10, 'y': cy, 'w': w - 20, 'h': tech_h + 4,
                                 'text': tech_line, 'size': tech_sz, 'color': sc, 'opacity': sc_op}))
        cy += tech_h + gap2
    if wrapped_desc:
        out.append(ctx['khung']({'x': x + 12, 'y': cy, 'w': w - 24, 'h': desc_h + 4,
                                 'text': wrapped_desc, 'size': desc_sz, 'color': tc}))

    if e.get('icon') or e.get('logo'):
        d = min(28, max(22, round(min(w, body_h) * 0.28)))
        out.extend(VC._place_badge(e, pid, x + w - 4, body_y + 4, d, c, ctx))

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
    return out


# ───────────────────────── 2. Kubernetes (`k8s`) ─────────────────────────
_K8S_ALIASES = {
    'ing': 'ingress', 'service': 'svc', 'deploy': 'deployment',
    'sts': 'statefulset', 'cm': 'configmap', 'cj': 'cronjob', 'ns': 'namespace',
}

_K8S_META = {
    'ingress':     {'pill': 'ing',     'color': 'l3',   'fill': 'soft'},
    'svc':         {'pill': 'svc',     'color': 'l4',   'fill': 'soft'},
    'deployment':  {'pill': 'deploy',  'color': 'l4',   'fill': 'l4'},
    'pod':         {'pill': 'pod',     'color': 'node', 'fill': 'node'},
    'statefulset': {'pill': 'sts',     'color': 'l6',   'fill': 'l6'},
    'pvc':         {'pill': 'pvc',     'color': 'l7',   'fill': 'soft'},
    'secret':      {'pill': 'secret',  'color': 'err',  'fill': 'err'},
    'configmap':   {'pill': 'cm',      'color': 'l2',   'fill': 'soft'},
    'cronjob':     {'pill': 'cronjob', 'color': 'l6',   'fill': 'soft'},
    'namespace':   {'pill': 'ns',      'color': 'l7',   'fill': 'soft'},
}


def _gly_k8s_mark(pid, kind, gx, gy, s, c):
    """Crisp compact geometric K8s kind glyph rendered inside top-right corner."""
    cx, cy = gx + s / 2, gy + s / 2
    if kind == 'secret':
        return VC._gly_lock(pid, gx, gy, s, c)
    if kind == 'cronjob':
        return VC._gly_clock(pid, gx, gy, s, c)
    if kind == 'pod':
        r = s * 0.48
        pts = [[cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))]
               for a in range(-90, 270, 60)]
        return [{'t': 'line', 'id': f'{pid}~gly~kp', 'points': pts, 'closed': True, 'smooth': False,
                 'color': c, 'fill': 'soft', 'weight': 1.5, '_no_accent': True}]
    if kind == 'svc':
        pts = [[cx, gy], [gx + s, cy], [cx, gy + s], [gx, cy]]
        return [{'t': 'line', 'id': f'{pid}~gly~ks', 'points': pts, 'closed': True, 'smooth': False,
                 'color': c, 'fill': 'soft', 'weight': 1.5, '_no_accent': True}]
    if kind == 'ingress':
        return [
            {'t': 'line', 'id': f'{pid}~gly~ki0', 'points': [[gx, cy], [gx + s * 0.78, cy]], 'color': c, 'weight': 1.8},
            {'t': 'line', 'id': f'{pid}~gly~ki1',
             'points': [[gx + s * 0.48, gy + s * 0.22], [gx + s * 0.80, cy], [gx + s * 0.48, gy + s * 0.78]],
             'color': c, 'weight': 1.8},
            {'t': 'line', 'id': f'{pid}~gly~ki2', 'points': [[gx + s, gy + 2], [gx + s, gy + s - 2]],
             'color': c, 'weight': 1.8},
        ]
    if kind in ('pvc', 'statefulset'):
        ry = max(3.0, s * 0.20)
        return [
            {'t': 'ellipse', 'id': f'{pid}~gly~kd0', 'x': gx + 1, 'y': gy, 'w': s - 2, 'h': ry * 2,
             'color': c, 'fill': 'soft', 'weight': 1.3},
            {'t': 'line', 'id': f'{pid}~gly~kd1',
             'points': [[gx + 1, gy + ry], [gx + 1, gy + s - ry], [gx + s - 1, gy + s - ry], [gx + s - 1, gy + ry]],
             'smooth': False, 'color': c, 'weight': 1.3},
        ]
    if kind == 'configmap':
        return [
            {'t': 'box', 'id': f'{pid}~gly~kc0', 'x': gx + 1, 'y': gy + 1, 'w': s - 2, 'h': s - 2,
             'color': c, 'fill': 'soft', 'sharp': True, 'weight': 1.2},
            {'t': 'line', 'id': f'{pid}~gly~kc1', 'points': [[gx + 4, gy + s * 0.36], [gx + s - 4, gy + s * 0.36]],
             'color': c, 'weight': 1.2},
            {'t': 'line', 'id': f'{pid}~gly~kc2', 'points': [[gx + 4, gy + s * 0.66], [gx + s - 6, gy + s * 0.66]],
             'color': c, 'weight': 1.2},
        ]
    # deployment: stacked mini squares
    return [
        {'t': 'box', 'id': f'{pid}~gly~kdp0', 'x': gx + 4, 'y': gy, 'w': s - 5, 'h': s - 5,
         'color': c, 'fill': 'soft', 'sharp': True, 'weight': 1.2},
        {'t': 'box', 'id': f'{pid}~gly~kdp1', 'x': gx, 'y': gy + 4, 'w': s - 5, 'h': s - 5,
         'color': c, 'fill': 'soft', 'sharp': True, 'weight': 1.3},
    ]


def m_k8s(e, ctx):
    """Kubernetes resource/workload (`ingress`, `svc`, `deployment`, `pod`, `statefulset`, `pvc`, `secret`, `configmap`, `cronjob`, `namespace`)."""
    x, y = float(e['x']), float(e['y'])
    pid = e.get('id') or f'k8s@{x:.0f},{y:.0f}'
    raw_kind = str(e.get('kind', 'pod')).strip().lower()
    kind = _K8S_ALIASES.get(raw_kind, raw_kind)
    meta = _K8S_META.get(kind, _K8S_META['pod'])

    user_colored = ('color' in e) or ('fill' in e)
    c = e.get('color', meta['color'])
    f = e.get('fill', meta['fill'])
    wt = e.get('weight', 2)
    fs = e.get('size', 16)
    no_acc = not user_colored
    title = str(e.get('title') or e.get('text') or '')
    sub = str(e.get('sub') or '')

    # Namespace auto-fit / dashed container zone
    if kind == 'namespace':
        w = float(e.get('w', max(220.0, _est_w(title, fs) + 110.0)))
        h = float(e.get('h', 140.0))
        pill_txt = 'ns'
        pw = _est_w(pill_txt, 13) + 18
        ph = 22
        has_ic = bool(e.get('icon') or e.get('logo'))
        out = [
            {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
             'color': c, 'fill': f, 'dashed': e.get('dashed', True), 'weight': e.get('weight', 1.8),
             'under': e.get('under', True), '_no_accent': no_acc},
            {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'under': e.get('under', True)},
        ]
        out.extend(_pill_pair(ctx, f'{pid}~gly~pill', x + (34 if has_ic else 10), y + 7, pw, ph,
                              pill_txt, 13, c, _safe_fill_tok(c, 'soft'), weight=1.5))
        if has_ic:
            out.extend(VC._badge_icon(pid, e.get('icon') or e.get('logo'), x + 20, y + 18, 20, c,
                                      e.get('iconStyle', ctx['icon_style']),
                                      ctx['mau'], ctx['nen'], ctx['nap_icon'], ctx['engine_icons'], ctx['chet']))
        if title:
            out.append({'t': 'text', 'x': x + (34 if has_ic else 10) + pw + 8, 'y': y + 8,
                        'text': title, 'size': fs, 'color': 'ink' if c == 'warn' else c})
        if sub:
            out.append({'t': 'text', 'x': x + w - 12, 'y': y + 9, 'text': sub, 'size': 14,
                        'color': 'muted', 'align': 'right'})
        return out

    # Workload / resource card
    pill_txt = meta['pill']
    pw = _est_w(pill_txt, 13) + 16
    ph = 22
    replicas = e.get('replicas')
    has_stack = kind in ('deployment', 'statefulset') or (isinstance(replicas, int) and replicas > 1)
    min_w = max(152.0, _est_w(title, fs) + 38.0, _est_w(sub, max(13, fs - 3)) + 34.0, pw + 56.0)
    w = float(e['w']) if e.get('w') else round(min_w, 1)
    title_h = _est_h(title, fs, 1.32) if title else 22.0
    sub_h = _est_h(sub, max(13, fs - 3), 1.30) if sub else 0.0
    min_h = max(72.0, 26.0 + title_h + (4.0 + sub_h if sub else 0.0) + 14.0)
    h = max(float(e['h']), min_h) if e.get('h') else round(min_h, 1)

    out = []
    pad_r = pad_t = 0
    if has_stack:
        pad_r = pad_t = 6
        out.append({'t': 'box', 'id': f'{pid}~gly~st', 'x': x + 6, 'y': y - 6, 'w': w, 'h': h,
                    'color': c, 'fill': 'soft', 'weight': max(1.2, wt - 0.5), 'dashed': e.get('dashed'),
                    '_no_accent': no_acc})

    out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                'dashed': e.get('dashed'), 'weight': wt, '_no_accent': no_acc})

    # Top-left K8s kind badge pill
    p_fill = _safe_fill_tok(c, 'soft')
    out.extend(_pill_pair(ctx, f'{pid}~gly~pill', x + 8, y - ph / 2 + 1, pw, ph,
                          pill_txt, 13, c, p_fill, weight=1.5))

    # Top-right icon badge or geometric K8s glyph
    if e.get('icon') or e.get('logo'):
        d = min(26, max(20, round(min(w, h) * 0.32)))
        out.extend(VC._place_badge(e, pid, x + w - 4, y + 4, d, c, ctx))
    else:
        gc = _text_on_fill(f) if f != 'soft' else c
        out.extend(_gly_k8s_mark(pid, kind, x + w - 24, y + 7, 16, gc))

    # Centered title & optional sub
    tc = _text_on_fill(f, e.get('textColor'))
    sc, sc_op = _secondary_on_fill(f)
    body_top = y + 18.0
    body_avail = h - 24.0
    tot_th = title_h + (3.0 + sub_h if sub else 0.0)
    ty = body_top + max(0.0, (body_avail - tot_th) / 2.0)
    if title:
        out.append(ctx['khung']({'x': x + 8, 'y': ty, 'w': w - 16, 'h': title_h + 4,
                                 'text': title, 'size': fs, 'color': tc}))
        ty += title_h + 3.0
    if sub:
        out.append(ctx['khung']({'x': x + 8, 'y': ty, 'w': w - 16, 'h': sub_h + 4,
                                 'text': sub, 'size': max(13, fs - 3), 'color': sc, 'opacity': sc_op}))

    # Optional replicas pill at bottom-right
    if replicas is not None:
        rtxt = f'×{replicas}' if isinstance(replicas, int) or str(replicas).isdigit() else str(replicas)
        rw = max(30.0, _est_w(rtxt, 13) + 16.0)
        rh = 22.0
        out.extend(_pill_pair(ctx, f'{pid}~gly~rep', x + w - rw - 6, y + h - rh / 2, rw, rh,
                              rtxt, 13, c, 'soft', weight=1.3))

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'padR': pad_r, 'padT': pad_t})
    return out


# ───────────────────────── 3. Cloud Provider Zone alias (`cloudzone`) ─────────────────────────
def m_cloudzone(e, ctx):
    """Cloud Provider Zone alias delegating cleanly to `frame` with provider badge & icon defaults."""
    out_e = dict(e, t='frame')
    if not out_e.get('zone'):
        prov = str(out_e.pop('provider', 'aws')).strip().lower()
        out_e['zone'] = {
            'aws': 'aws-vpc', 'gcp': 'gcp-vpc', 'google': 'gcp-vpc',
            'azure': 'azure-vnet', 'k8s': 'k8s-namespace', 'kubernetes': 'k8s-namespace',
        }.get(prov, 'aws-vpc')
    else:
        out_e.pop('provider', None)
    if 'text' in out_e and 'title' not in out_e:
        out_e['title'] = out_e.pop('text')
    return [out_e]


# ───────────────────────── 4. UML Class & Component (`uml`) ─────────────────────────
def m_uml(e, ctx):
    """UML Class / Interface / Abstract / Component box with auto-computed compartment heights."""
    x, y = float(e['x']), float(e['y'])
    pid = e.get('id') or f'uml@{x:.0f},{y:.0f}'
    kind = str(e.get('kind', 'class')).strip().lower()
    if kind not in ('class', 'interface', 'abstract', 'component'):
        kind = 'class'

    title = str(e.get('title') or e.get('name') or e.get('text') or 'Class')
    raw_st = e.get('stereotype')
    if raw_st:
        st_s = str(raw_st).strip()
        stereo = st_s if (st_s.startswith('«') and st_s.endswith('»')) else f'«{st_s}»'
    elif kind in ('interface', 'abstract', 'component'):
        stereo = f'«{kind}»'
    else:
        stereo = None

    attrs = [str(a) for a in (e.get('attributes') or e.get('attrs') or e.get('fields') or [])]
    methods = [str(m) for m in (e.get('methods') or [])]
    ports = list(e.get('ports') or [])

    c = e.get('color', 'l4' if kind == 'interface' else ('l6' if kind == 'component' else 'ink'))
    no_acc = 'color' not in e and 'fill' not in e
    hdr_fill = e.get('fill', _safe_fill_tok(c, 'soft') if kind != 'class' else 'soft')
    wt = e.get('weight', 2)
    fs = e.get('size', 15)
    ts = fs + 1
    st_sz = max(13, fs - 2)
    lh = max(22.0, round(fs * 1.45))

    comp_ic_pad = 34.0 if kind == 'component' else 0.0
    max_line_w = max(
        [_est_w(title, ts) + comp_ic_pad + 28.0,
         (_est_w(stereo, st_sz) + comp_ic_pad + 28.0) if stereo else 0.0]
        + [_est_w(a, fs) + 28.0 for a in attrs]
        + [_est_w(m, fs) + 28.0 for m in methods]
    )
    w = max(float(e.get('w', 0)), max(168.0, round(max_line_w + 8.0)))

    hdr_h = 54.0 if stereo else 38.0
    if kind == 'component' and not attrs and not methods:
        hdr_h = max(hdr_h, 66.0)
    show_attr_box = bool(attrs)
    attr_h = (len(attrs) * lh + 16.0) if attrs else (22.0 if show_attr_box else 0.0)
    meth_h = (len(methods) * lh + 16.0) if methods else 0.0
    min_h = hdr_h + attr_h + meth_h
    h = max(float(e.get('h', 0)), min_h)
    # Allocate any extra explicit height into bottom compartment
    extra_h = h - min_h
    if extra_h > 0:
        if meth_h:
            meth_h += extra_h
        elif attr_h:
            attr_h += extra_h
        else:
            hdr_h += extra_h

    tc_hdr = _text_on_fill(hdr_fill, e.get('textColor'))
    sc_hdr, sc_op = _secondary_on_fill(hdr_fill)

    out = [
        # Header compartment
        {'t': 'box', 'id': f'{pid}~gly~hdr', 'x': x, 'y': y, 'w': w, 'h': hdr_h, 'sharp': True,
         'color': c, 'fill': hdr_fill, 'fillStyle': e.get('fillStyle', 'solid'),
         'dashed': e.get('dashed'), 'weight': wt, '_no_accent': no_acc},
    ]

    # UML Component dual-tab icon top-right
    if kind == 'component':
        ix, iy = x + w - 26, y + 10
        out.extend([
            {'t': 'box', 'id': f'{pid}~gly~cp0', 'x': ix + 4, 'y': iy, 'w': 14, 'h': 18,
             'sharp': True, 'color': tc_hdr, 'fill': 'soft', 'weight': 1.3, 'rough': 0},
            {'t': 'box', 'id': f'{pid}~gly~cp1', 'x': ix, 'y': iy + 3, 'w': 8, 'h': 4,
             'sharp': True, 'color': tc_hdr, 'fill': 'soft', 'weight': 1.2, 'rough': 0},
            {'t': 'box', 'id': f'{pid}~gly~cp2', 'x': ix, 'y': iy + 11, 'w': 8, 'h': 4,
             'sharp': True, 'color': tc_hdr, 'fill': 'soft', 'weight': 1.2, 'rough': 0},
        ])

    # Header text (stereotype + title)
    tx_w = w - (30.0 if kind == 'component' else 16.0)
    tx_x = x + 8.0
    if stereo:
        out.append(ctx['khung']({'x': tx_x, 'y': y + 5, 'w': tx_w, 'h': 20,
                                 'text': stereo, 'size': st_sz, 'color': sc_hdr, 'opacity': sc_op}))
        out.append(ctx['khung']({'x': tx_x, 'y': y + 24, 'w': tx_w, 'h': max(24, hdr_h - 28),
                                 'text': title, 'size': ts, 'color': tc_hdr}))
    else:
        out.append(ctx['khung']({'x': tx_x, 'y': y + 4, 'w': tx_w, 'h': hdr_h - 8,
                                 'text': title, 'size': ts, 'color': tc_hdr}))

    cur_y = y + hdr_h
    if show_attr_box:
        out.append({'t': 'box', 'id': f'{pid}~gly~att', 'x': x, 'y': cur_y, 'w': w, 'h': attr_h,
                    'sharp': True, 'color': c, 'dashed': e.get('dashed'), 'weight': wt, '_no_accent': no_acc})
        if attrs:
            out.append(ctx['khung']({'x': x + 10, 'y': cur_y + 7, 'w': w - 20, 'h': attr_h - 12,
                                     'text': '\n'.join(attrs), 'size': fs, 'color': e.get('textColor', 'ink'),
                                     'align': 'left', 'valign': 'top'}))
        cur_y += attr_h

    if meth_h > 0:
        out.append({'t': 'box', 'id': f'{pid}~gly~mth', 'x': x, 'y': cur_y, 'w': w, 'h': meth_h,
                    'sharp': True, 'color': c, 'dashed': e.get('dashed'), 'weight': wt, '_no_accent': no_acc})
        out.append(ctx['khung']({'x': x + 10, 'y': cur_y + 7, 'w': w - 20, 'h': meth_h - 12,
                                 'text': '\n'.join(methods), 'size': fs, 'color': e.get('textColor', 'ink'),
                                 'align': 'left', 'valign': 'top'}))

    # Optional component ports on left/right edges
    for pi, p in enumerate(ports):
        pspec = {'label': str(p)} if not isinstance(p, dict) else dict(p)
        pside = pspec.get('side', 'left' if pi % 2 == 0 else 'right')
        py = y + (pi + 1) * h / (len(ports) + 1) - 5
        px = (x - 5) if pside == 'left' else (x + w - 5)
        out.append({'t': 'box', 'id': f'{pid}~gly~pt{pi}', 'x': px, 'y': py, 'w': 10, 'h': 10,
                    'sharp': True, 'color': c, 'fill': 'soft', 'weight': 1.5, 'rough': 0})

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
    return out


# ───────────────────────── 5. UML State / Composite State (`state`) ─────────────────────────
def m_state(e, ctx):
    """UML State Machine node (`state`, `initial`, `final`, `choice`, `composite`)."""
    x, y = float(e['x']), float(e['y'])
    pid = e.get('id') or f'state@{x:.0f},{y:.0f}'
    if e.get('initial'):
        kind = 'initial'
    elif e.get('final'):
        kind = 'final'
    else:
        kind = str(e.get('kind', 'state')).strip().lower()
    if kind not in ('state', 'initial', 'final', 'choice', 'composite'):
        kind = 'state'

    c = e.get('color', 'ink')
    wt = e.get('weight', 2)
    fs = e.get('size', 16)
    title = str(e.get('title') or e.get('name') or e.get('text') or '')

    if kind == 'initial':
        d = float(e.get('d', e.get('w', 24)))
        out = [
            {'t': 'ellipse', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': d, 'h': d,
             'color': c, 'fill': c if c in _FILLABLE else 'ink', 'rough': 0},
            {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': d, 'h': d, 'shape': 'ellipse'},
        ]
        if title:
            out.append({'t': 'text', 'x': x + d / 2, 'y': y + d + 5, 'align': 'center',
                        'text': title, 'size': max(13, fs - 2), 'color': 'muted'})
        return out

    if kind == 'final':
        d = float(e.get('d', e.get('w', 28)))
        inner = max(10.0, d - 12.0)
        off = (d - inner) / 2.0
        out = [
            {'t': 'ellipse', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': d, 'h': d,
             'color': c, 'fill': 'soft', 'weight': wt},
            {'t': 'ellipse', 'id': f'{pid}~gly~in', 'x': x + off, 'y': y + off, 'w': inner, 'h': inner,
             'color': c, 'fill': c if c in _FILLABLE else 'ink', 'rough': 0},
            {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': d, 'h': d, 'shape': 'ellipse'},
        ]
        if title:
            out.append({'t': 'text', 'x': x + d / 2, 'y': y + d + 5, 'align': 'center',
                        'text': title, 'size': max(13, fs - 2), 'color': 'muted'})
        return out

    if kind == 'choice':
        w = float(e.get('w', max(44.0, _est_w(title, fs) * 2.0 + 28.0) if title else 44.0))
        h = float(e.get('h', max(44.0, _est_h(title, fs) * 2.0 + 24.0) if title else 44.0))
        f = e.get('fill', 'soft')
        out = [
            {'t': 'diamond', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
             'color': c, 'fill': f, 'weight': wt,
             'text': title or None, 'size': fs, 'textColor': _text_on_fill(f, e.get('textColor'))},
            {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'shape': 'diamond'},
        ]
        return out

    # Collect internal actions (`actions` list and/or `entry`, `do`, `exit`)
    actions: list[str] = []
    if isinstance(e.get('actions'), list):
        actions.extend(str(a) for a in e['actions'])
    for ak in ('entry', 'do', 'exit'):
        if e.get(ak):
            val = str(e[ak]).strip()
            actions.append(val if val.lower().startswith(f'{ak} ') or val.lower().startswith(f'{ak}/') else f'{ak} / {val}')

    f = e.get('fill', 'soft')
    act_sz = max(13, fs - 2)
    lh = max(20.0, round(act_sz * 1.42))

    if kind == 'composite':
        w = float(e.get('w', max(220.0, _est_w(title, fs) + 64.0)))
        h = float(e.get('h', 150.0))
        hdr_h = 34.0
        out = [
            {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h, 'sharp': False,
             'color': c, 'fill': f, 'dashed': e.get('dashed'), 'weight': wt,
             'under': e.get('under', True)},
            {'t': 'line', 'id': f'{pid}~gly~div', 'points': [[x, y + hdr_h], [x + w, y + hdr_h]],
             'color': c, 'weight': 1.5, 'under': e.get('under', True)},
            {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'under': e.get('under', True)},
        ]
        if title:
            out.append(ctx['khung']({'x': x + 12, 'y': y + 4, 'w': w - 44, 'h': hdr_h - 8,
                                     'text': title, 'size': fs, 'color': _text_on_fill(f, e.get('textColor')),
                                     'align': 'left'}))
        if e.get('history'):
            htxt = 'H*' if str(e['history']).lower() == 'deep' else 'H'
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~hist', 'x': x + w - 30, 'y': y + 5, 'w': 22, 'h': 22,
                        'color': c, 'fill': 'soft', 'weight': 1.5, 'rough': 0})
            out.append(ctx['khung']({'x': x + w - 32, 'y': y + 5, 'w': 26, 'h': 22,
                                     'text': htxt, 'size': 13, 'color': 'ink'}))
        if actions:
            act_txt = '  |  '.join(actions)
            out.append({'t': 'text', 'x': x + w - (40 if e.get('history') else 14), 'y': y + 8,
                        'text': act_txt, 'size': 13, 'color': 'muted', 'align': 'right'})
        return out

    # Regular UML State box (rounded)
    max_w = max([_est_w(title, fs) + 34.0] + [_est_w(a, act_sz) + 28.0 for a in actions] + [124.0])
    w = max(float(e.get('w', 0)), round(max_w))
    if actions:
        hdr_h = max(34.0, _est_h(title, fs, 1.32) + 14.0)
        act_h = len(actions) * lh + 14.0
        h = max(float(e.get('h', 0)), hdr_h + act_h)
        tc = _text_on_fill(f, e.get('textColor'))
        out = [
            {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h, 'sharp': False,
             'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
             'dashed': e.get('dashed'), 'weight': wt},
            {'t': 'line', 'id': f'{pid}~gly~div', 'points': [[x + 4, y + hdr_h], [x + w - 4, y + hdr_h]],
             'color': c, 'weight': 1.4},
            ctx['khung']({'x': x + 10, 'y': y + 4, 'w': w - 20, 'h': hdr_h - 8,
                          'text': title, 'size': fs, 'color': tc}),
            ctx['khung']({'x': x + 12, 'y': y + hdr_h + 6, 'w': w - 24, 'h': h - hdr_h - 10,
                          'text': '\n'.join(actions), 'size': act_sz, 'color': tc,
                          'align': 'left', 'valign': 'top'}),
            {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h},
        ]
        return out

    h = max(float(e.get('h', 0)), max(50.0, _est_h(title, fs, 1.35) + 22.0))
    tc = _text_on_fill(f, e.get('textColor'))
    return [
        {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h, 'sharp': False,
         'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
         'dashed': e.get('dashed'), 'weight': wt, 'text': title or None, 'size': fs, 'textColor': tc},
        {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h},
    ]


# ───────────────────────── 6. Curly Brace (`brace`) ─────────────────────────
def m_brace(e, ctx):
    """Typographic curly brace annotation (`left`, `right`, `top`, `bottom`) drawn as Excalidraw curved lines."""
    c = e.get('color', 'muted')
    wt = e.get('weight', 2)
    sz = e.get('size', 16)
    side = str(e.get('side', '')).strip().lower()
    depth = float(e.get('depth', 18))

    # Normalize explicit coordinate forms (`x1`/`x2`/`y`, `y1`/`y2`/`x`, or `x`/`y`/`w`/`h`)
    if 'y1' in e and 'y2' in e:
        y0, y1 = min(float(e['y1']), float(e['y2'])), max(float(e['y1']), float(e['y2']))
        x0 = float(e['x'])
        if side not in ('left', 'right'):
            side = 'right'
        w, h = depth, max(24.0, y1 - y0)
    elif 'x1' in e and 'x2' in e:
        x0, x1 = min(float(e['x1']), float(e['x2'])), max(float(e['x1']), float(e['x2']))
        y0 = float(e['y'])
        if side not in ('top', 'bottom'):
            side = 'bottom'
        w, h = max(24.0, x1 - x0), depth
    else:
        x0, y0 = float(e['x']), float(e['y'])
        w = float(e.get('w', depth if side in ('left', 'right') else 160))
        h = float(e.get('h', 120 if side in ('left', 'right') else depth))
        if not side:
            side = 'right' if h >= w else 'bottom'

    pid = e.get('id') or f'brace@{x0:.0f},{y0:.0f}'
    out = []

    if side in ('right', 'left'):
        d = min(w, depth) if w > 0 else depth
        span = max(24.0, h)
        ym = y0 + span / 2.0
        r = min(d * 0.65, span * 0.22)
        if side == 'right':
            bx, mx, tx = x0, x0 + d * 0.5, x0 + d
        else:
            bx, mx, tx = x0 + w, x0 + w - d * 0.5, x0 + w - d
        # Top half: (bx, y0) -> shoulder -> straight stem -> cusp tip (tx, ym)
        top_pts = _quad_pts((bx, y0), (mx, y0), (mx, y0 + r), 4)
        top_pts.extend(_quad_pts((mx, ym - r), (mx, ym), (tx, ym), 4))
        # Bottom half: (tx, ym) -> straight stem -> bottom shoulder -> (bx, y0 + span)
        bot_pts = _quad_pts((tx, ym), (mx, ym), (mx, ym + r), 4)
        bot_pts.extend(_quad_pts((mx, y0 + span - r), (mx, y0 + span), (bx, y0 + span), 4))
        out.append({'t': 'line', 'id': f'{pid}~gly~b0', 'points': top_pts, 'smooth': False,
                    'color': c, 'weight': wt, 'dashed': e.get('dashed')})
        out.append({'t': 'line', 'id': f'{pid}~gly~b1', 'points': bot_pts, 'smooth': False,
                    'color': c, 'weight': wt, 'dashed': e.get('dashed')})
        if e.get('text'):
            txt = str(e['text'])
            sub = str(e.get('sub') or '')
            th = _est_h(txt, sz, 1.30)
            sh = _est_h(sub, max(13, sz - 3), 1.30) if sub else 0.0
            tot_h = th + (2.0 + sh if sub else 0.0)
            tc = e.get('textColor') or ('ink' if c == 'warn' else c)
            lx = (tx + 10.0) if side == 'right' else (tx - 10.0)
            al = 'left' if side == 'right' else 'right'
            out.append({'t': 'text', 'x': lx, 'y': ym - tot_h / 2.0, 'text': txt, 'size': sz,
                        'color': tc, 'align': al})
            if sub:
                out.append({'t': 'text', 'x': lx, 'y': ym - tot_h / 2.0 + th + 2.0, 'text': sub,
                            'size': max(13, sz - 3), 'color': 'muted', 'align': al})
        if e.get('id'):
            out.append({'t': 'anchor', 'id': pid, 'x': x0, 'y': y0, 'w': max(w, d), 'h': span})
    else:
        d = min(h, depth) if h > 0 else depth
        span = max(24.0, w)
        xm = x0 + span / 2.0
        r = min(d * 0.65, span * 0.22)
        if side == 'bottom':
            by, my, ty = y0, y0 + d * 0.5, y0 + d
        else:
            by, my, ty = y0 + h, y0 + h - d * 0.5, y0 + h - d
        left_pts = _quad_pts((x0, by), (x0, my), (x0 + r, my), 4)
        left_pts.extend(_quad_pts((xm - r, my), (xm, my), (xm, ty), 4))
        right_pts = _quad_pts((xm, ty), (xm, my), (xm + r, my), 4)
        right_pts.extend(_quad_pts((x0 + span - r, my), (x0 + span, my), (x0 + span, by), 4))
        out.append({'t': 'line', 'id': f'{pid}~gly~b0', 'points': left_pts, 'smooth': False,
                    'color': c, 'weight': wt, 'dashed': e.get('dashed')})
        out.append({'t': 'line', 'id': f'{pid}~gly~b1', 'points': right_pts, 'smooth': False,
                    'color': c, 'weight': wt, 'dashed': e.get('dashed')})
        if e.get('text'):
            txt = str(e['text'])
            sub = str(e.get('sub') or '')
            th = _est_h(txt, sz, 1.30)
            sh = _est_h(sub, max(13, sz - 3), 1.30) if sub else 0.0
            tot_h = th + (2.0 + sh if sub else 0.0)
            tc = e.get('textColor') or ('ink' if c == 'warn' else c)
            ly = (ty + 8.0) if side == 'bottom' else (ty - tot_h - 8.0)
            out.append({'t': 'text', 'x': xm, 'y': ly, 'text': txt, 'size': sz,
                        'color': tc, 'align': 'center'})
            if sub:
                out.append({'t': 'text', 'x': xm, 'y': ly + th + 2.0, 'text': sub,
                            'size': max(13, sz - 3), 'color': 'muted', 'align': 'center'})
        if e.get('id'):
            out.append({'t': 'anchor', 'id': pid, 'x': x0, 'y': y0, 'w': span, 'h': max(h, d)})

    return out


# ───────────────────────── 7. Sticky Note (`sticky`) ─────────────────────────
def m_sticky(e, ctx):
    """Sticky note card with folded bottom-right corner detail and clean wrapped text."""
    x, y = float(e['x']), float(e['y'])
    pid = e.get('id') or f'sticky@{x:.0f},{y:.0f}'
    user_colored = ('color' in e) or ('fill' in e)
    c = e.get('color', 'warn')
    f = e.get('fill', c if c in _FILLABLE else 'warn')
    wt = e.get('weight', 1.5)
    fs = e.get('size', 15)
    no_acc = not user_colored

    title = str(e.get('title') or '')
    body = str(e.get('text') or '')
    author = str(e.get('author') or '')

    w = float(e.get('w', max(176.0, min(240.0, _est_w(title, fs + 1) + 34.0))))
    fold = min(float(e.get('fold', 18.0)), min(w * 0.22, 26.0))
    wrapped = _wrap_text(body, w - 26.0, fs) if body else ''

    title_h = (_est_h(title, fs + 1, 1.32) + 8.0) if title else 0.0
    body_h = _est_h(wrapped, fs, 1.35) if wrapped else 0.0
    auth_h = 20.0 if author else 0.0
    min_h = max(84.0, 14.0 + title_h + body_h + (8.0 + auth_h if author else 0.0) + max(16.0, fold))
    h = max(float(e.get('h', 0)), round(min_h, 1))

    # Main card polygon with bottom-right folded corner
    body_pts = [[x, y], [x + w, y], [x + w, y + h - fold], [x + w - fold, y + h], [x, y + h]]
    fold_pts = [[x + w - fold, y + h], [x + w - fold, y + h - fold], [x + w, y + h - fold]]

    tc = _text_on_fill(f, e.get('textColor'))
    auth_c, auth_op = _secondary_on_fill(f)

    out = [
        {'t': 'line', 'id': f'{pid}~gly~body', 'points': body_pts, 'closed': True, 'smooth': False,
         'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, '_no_accent': no_acc},
        {'t': 'line', 'id': f'{pid}~gly~fold', 'points': fold_pts, 'closed': True, 'smooth': False,
         'color': c, 'fill': 'soft', 'weight': wt, '_no_accent': no_acc},
        {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h},
    ]

    cy = y + 10.0
    if title:
        out.append(ctx['khung']({'x': x + 12, 'y': cy, 'w': w - 24, 'h': title_h - 4,
                                 'text': title, 'size': fs + 1, 'color': _text_on_fill(f, e.get('titleColor')),
                                 'align': 'left', 'valign': 'top'}))
        out.append({'t': 'line', 'id': f'{pid}~gly~rule',
                    'points': [[x + 12, cy + title_h - 3], [x + w - 12, cy + title_h - 3]],
                    'color': c, 'weight': 1, 'opacity': 65, '_no_accent': True})
        cy += title_h + 2.0
    if wrapped:
        out.append(ctx['khung']({'x': x + 12, 'y': cy, 'w': w - 24, 'h': body_h + 4,
                                 'text': wrapped, 'size': fs, 'color': tc, 'align': 'left', 'valign': 'top'}))
    if author:
        out.append(ctx['khung']({'x': x + 12, 'y': y + h - 24, 'w': w - fold - 18, 'h': 18,
                                 'text': author, 'size': 13, 'color': auth_c, 'opacity': auth_op,
                                 'align': 'left', 'valign': 'bottom'}))
    return out


# ───────────────────────── 8. Speech / Thought Bubble (`bubble`) ─────────────────────────
def _rounded_bubble_polygon(x, y, w, h, r, tail):
    """Build a single closed rounded-rectangle polygon with a seamless directional triangular tail."""
    r = min(r, w * 0.25, h * 0.30)
    tl_len = 15.0
    tl_w = min(16.0, w * 0.22)
    tl_h = min(14.0, h * 0.30)

    def arc(cx, cy, a0, a1, steps=4):
        return [[round(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)), 2),
                 round(cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps)), 2)]
                for i in range(steps + 1)]

    pts = []
    # Top-left corner (-180 to -90)
    pts.extend(arc(x + r, y + r, 180, 270))
    # Top edge (optional tail: tl, top, tr)
    if tail == 'tl':
        tx = x + r + 10
        pts.extend([[tx, y], [tx - 4, y - tl_len], [tx + tl_w, y]])
    elif tail == 'top':
        xm = x + w / 2
        pts.extend([[xm - tl_w / 2, y], [xm, y - tl_len], [xm + tl_w / 2, y]])
    elif tail == 'tr':
        tx = x + w - r - 10
        pts.extend([[tx - tl_w, y], [tx + 4, y - tl_len], [tx, y]])
    # Top-right corner (-90 to 0)
    pts.extend(arc(x + w - r, y + r, 270, 360))
    # Right edge (optional tail: right)
    if tail == 'right':
        ym = y + h / 2
        pts.extend([[x + w, ym - tl_h / 2], [x + w + tl_len, ym], [x + w, ym + tl_h / 2]])
    # Bottom-right corner (0 to 90)
    pts.extend(arc(x + w - r, y + h - r, 0, 90))
    # Bottom edge (optional tail: br, bottom, bl)
    if tail == 'br':
        tx = x + w - r - 10
        pts.extend([[tx, y + h], [tx + 4, y + h + tl_len], [tx - tl_w, y + h]])
    elif tail == 'bottom':
        xm = x + w / 2
        pts.extend([[xm + tl_w / 2, y + h], [xm, y + h + tl_len], [xm - tl_w / 2, y + h]])
    elif tail == 'bl':
        tx = x + r + 10
        pts.extend([[tx + tl_w, y + h], [tx - 4, y + h + tl_len], [tx, y + h]])
    # Bottom-left corner (90 to 180)
    pts.extend(arc(x + r, y + h - r, 90, 180))
    # Left edge (optional tail: left)
    if tail == 'left':
        ym = y + h / 2
        pts.extend([[x, ym + tl_h / 2], [x - tl_len, ym], [x, ym - tl_h / 2]])
    return pts


def m_bubble(e, ctx):
    """Speech or thought callout bubble with seamless directional tail."""
    x, y = float(e['x']), float(e['y'])
    pid = e.get('id') or f'bubble@{x:.0f},{y:.0f}'
    c = e.get('color', 'l4')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 1.8)
    fs = e.get('size', 15)
    no_acc = 'color' not in e and 'fill' not in e
    tail = str(e.get('tail') or e.get('tailSide') or 'bl').strip().lower()
    if tail not in ('bl', 'br', 'tl', 'tr', 'left', 'right', 'top', 'bottom', 'thought'):
        tail = 'bl'

    txt = str(e.get('text') or '')
    w = float(e.get('w', max(136.0, min(250.0, _est_w(txt, fs) + 34.0))))
    wrapped = _wrap_text(txt, w - 26.0, fs) if txt else ''
    th = _est_h(wrapped, fs, 1.34) if wrapped else 20.0
    h = max(float(e.get('h', 0)), max(50.0, round(th + 24.0, 1)))
    tc = _text_on_fill(f, e.get('textColor'))

    out = []
    if tail == 'thought':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h, 'sharp': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'dashed': e.get('dashed'), 'weight': wt, '_no_accent': no_acc})
        for k, (ox, oy, d) in enumerate(((18, h + 5, 11), (10, h + 18, 7), (4, h + 27, 4))):
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~th{k}', 'x': x + ox, 'y': y + oy, 'w': d, 'h': d,
                        'color': c, 'fill': f, 'weight': 1.4, '_no_accent': no_acc})
    else:
        pts = _rounded_bubble_polygon(x, y, w, h, 12.0, tail)
        out.append({'t': 'line', 'id': f'{pid}~gly~bub', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'dashed': e.get('dashed'), 'weight': wt, '_no_accent': no_acc})

    if wrapped:
        out.append(ctx['khung']({'x': x + 10, 'y': y + 8, 'w': w - 20, 'h': h - 16,
                                 'text': wrapped, 'size': fs, 'color': tc}))
    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
    return out


# ───────────────────────── 9. Gantt / Roadmap (`gantt`) ─────────────────────────
def m_gantt(e, ctx):
    """Gantt / project timeline with groups, milestone diamonds, today marker, and dependency connectors."""
    x, y = float(e['x']), float(e['y'])
    pid = e.get('id') or f'gantt@{x:.0f},{y:.0f}'
    tasks = list(e.get('tasks') or [])
    if not tasks:
        return [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': 200, 'h': 60}]

    fs = e.get('size', 15)
    row_h = float(e.get('rowH', 36))
    grp_h = 26.0
    title = e.get('title')
    unit = str(e.get('unit') or '')

    # Determine timeline range [t0, t1]
    starts = [float(t.get('start', 0)) for t in tasks]
    ends = [float(t.get('end', t.get('start', 0))) for t in tasks]
    t0 = float(e['start']) if e.get('start') is not None else min(starts)
    t1 = float(e['end']) if e.get('end') is not None else max(ends)
    if t1 <= t0:
        t1 = t0 + 1.0
    span = t1 - t0

    # Tick labels
    raw_ticks = e.get('ticks')
    if isinstance(raw_ticks, list) and raw_ticks:
        ticks = [str(tk) for tk in raw_ticks]
    else:
        n_ticks = max(2, min(14, int(math.ceil(span)) + 1))
        step_v = span / max(n_ticks - 1, 1)
        ticks = []
        for i in range(n_ticks):
            v = t0 + i * step_v
            s_v = _fmt_num(v)
            if unit and (unit.endswith(' ') or unit[0].isupper()):
                ticks.append(f'{unit}{s_v}')
            elif unit:
                ticks.append(f'{s_v}{unit}')
            else:
                ticks.append(s_v)

    # Measure label column width
    max_lab = max([_est_w(t.get('label', ''), fs) for t in tasks] + [90.0])
    label_w = float(e.get('labelW', max(136.0, round(max_lab + 26.0))))
    tot_w = float(e.get('w', max(620.0, label_w + max(len(ticks) * 62.0, 360.0))))
    chart_x = x + label_w
    chart_w = max(200.0, tot_w - label_w)

    def tx_of(val: float) -> float:
        return chart_x + ((val - t0) / span) * chart_w

    out = []
    cur_y = y
    if title:
        out.append({'t': 'text', 'x': x, 'y': cur_y, 'text': str(title), 'size': fs + 2,
                    'color': e.get('titleColor', 'ink')})
        cur_y += max(32.0, round(_est_h(str(title), fs + 2, 1.32) + 10.0))

    # Reserve a dedicated top lane for the optional `Today` pill so it stays inside [y, bot_y]
    # and never overlaps the chart title or header ticks.
    has_today = e.get('today') is not None
    today_pill_y = cur_y
    if has_today:
        cur_y += 26.0

    # Header band with ticks
    hdr_y = cur_y
    hdr_h = 28.0
    cur_y += hdr_h

    # Build visual row list (inserting group header bands when group changes)
    rows_layout: list[tuple[str, object, float, float]] = []  # ('group'|'task', obj, row_y, h)
    last_group = None
    for t in tasks:
        grp = t.get('group')
        if grp and grp != last_group:
            rows_layout.append(('group', str(grp), cur_y, grp_h))
            cur_y += grp_h
            last_group = grp
        rows_layout.append(('task', t, cur_y, row_h))
        cur_y += row_h
    bot_y = cur_y

    # Outer frame & header background (drawn first so grid/bars sit cleanly on top)
    out.append({'t': 'box', 'id': f'{pid}~gly~frame', 'x': x, 'y': hdr_y, 'w': tot_w, 'h': bot_y - hdr_y,
                'sharp': True, 'color': 'line', 'weight': 1.2, 'under': True})
    out.append({'t': 'box', 'id': f'{pid}~gly~hdrbg', 'x': x, 'y': hdr_y, 'w': tot_w, 'h': hdr_h,
                'sharp': True, 'color': 'line', 'fill': 'soft', 'weight': 1, 'under': True})
    out.append({'t': 'line', 'id': f'{pid}~gly~lsep', 'points': [[chart_x, hdr_y], [chart_x, bot_y]],
                'color': 'line', 'weight': 1.2, 'under': True})

    # Ticks & vertical gridlines
    n_tk = len(ticks)
    for i, tk in enumerate(ticks):
        gx = chart_x + (chart_w * i / max(n_tk - 1, 1)) if n_tk > 1 else chart_x
        if i > 0 and i < n_tk - 1:
            out.append({'t': 'line', 'id': f'{pid}~gly~gv{i}', 'points': [[gx, hdr_y + hdr_h], [gx, bot_y]],
                        'color': 'line', 'dashed': True, 'weight': 1, 'opacity': 70, 'under': True})
        al = 'left' if i == 0 else ('right' if i == n_tk - 1 else 'center')
        ox = gx + 4 if i == 0 else (gx - 4 if i == n_tk - 1 else gx)
        out.append({'t': 'text', 'id': f'{pid}~tick~{i}', 'x': ox, 'y': hdr_y + 5,
                    'text': tk, 'size': 13, 'color': 'muted', 'align': al})

    # Group bands & task bars
    task_boxes: dict[str, tuple[float, float, float, float]] = {}  # id -> (bx, by, bw, bh)
    color_idx = 0
    for r_i, (rtype, obj, ry, rh) in enumerate(rows_layout):
        if rtype == 'group':
            out.append({'t': 'box', 'id': f'{pid}~gly~grp{r_i}', 'x': x, 'y': ry, 'w': tot_w, 'h': rh,
                        'sharp': True, 'color': 'line', 'fill': 'soft', 'weight': 1, 'under': True})
            out.append(ctx['khung']({'x': x + 10, 'y': ry + 3, 'w': label_w - 16, 'h': rh - 6,
                                     'text': str(obj), 'size': 14, 'color': 'ink', 'align': 'left'}))
            continue

        t = obj
        out.append({'t': 'line', 'id': f'{pid}~gly~gh{r_i}', 'points': [[x, ry + rh], [x + tot_w, ry + rh]],
                    'color': 'line', 'weight': 1, 'opacity': 50, 'under': True})
        lab = str(t.get('label') or t.get('id') or f'Task {r_i}')
        out.append(ctx['khung']({'x': x + 8, 'y': ry + 4, 'w': label_w - 18, 'h': rh - 8,
                                 'text': lab, 'size': fs, 'color': 'ink', 'align': 'right'}))

        ts_v = float(t.get('start', t0))
        te_v = float(t.get('end', ts_v))
        is_ms = bool(t.get('milestone')) or (te_v <= ts_v)
        has_user_col = 'color' in t or 'fill' in t
        tc = t.get('color') or ('warn' if is_ms else _DEFAULT_SERIES_COLORS[color_idx % 4])
        tf = t.get('fill') or _safe_fill_tok(tc, 'l4')
        if not is_ms:
            color_idx += 1
        tid = str(t.get('id') or f'{pid}.t{r_i}')

        if is_ms:
            md = 18.0
            mx = min(chart_x + chart_w - md / 2 - 4.0, max(chart_x + md / 2 + 4.0, tx_of(ts_v)))
            my = ry + rh / 2.0
            out.append({'t': 'diamond', 'id': f'{pid}~gly~ms{r_i}', 'x': mx - md / 2, 'y': my - md / 2,
                        'w': md, 'h': md, 'color': tc, 'fill': tf, 'weight': 1.8, 'chart': True,
                        '_no_accent': not has_user_col})
            task_boxes[tid] = (mx - md / 2, my - md / 2, md, md)
            if t.get('id'):
                out.append({'t': 'anchor', 'id': tid, 'x': mx - md / 2, 'y': my - md / 2, 'w': md, 'h': md})
            ms_txt = t.get('text')
            if ms_txt:
                out.append({'t': 'text', 'x': mx + md / 2 + 8, 'y': my - 8, 'text': str(ms_txt),
                            'size': 13, 'color': 'ink' if tc == 'warn' else tc})
        else:
            bx = max(chart_x, min(chart_x + chart_w - 16.0, tx_of(ts_v)))
            bx2 = max(bx + 16.0, min(chart_x + chart_w, tx_of(te_v)))
            bw = max(16.0, bx2 - bx)
            bh = max(18.0, rh - 12.0)
            by = ry + (rh - bh) / 2.0
            bar_txt = t.get('text')
            in_txt = None
            out_txt = None
            if bar_txt:
                if _est_w(str(bar_txt), 13) + 14 <= bw:
                    in_txt = str(bar_txt)
                else:
                    out_txt = str(bar_txt)
            out.append({'t': 'box', 'id': f'{pid}~gly~bar{r_i}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': tc, 'fill': tf, 'fillStyle': t.get('fillStyle', 'solid'),
                        'weight': 1.5, 'chart': True, '_no_accent': not has_user_col})
            if in_txt:
                out.append(ctx['khung']({'x': bx, 'y': by - 4, 'w': max(8.0, bw), 'h': bh + 8,
                                         'text': in_txt, 'size': 13, 'color': 'ink'}))
            if t.get('id'):
                out.append({'t': 'anchor', 'id': tid, 'x': bx, 'y': by, 'w': bw, 'h': bh})
            if out_txt:
                out.append({'t': 'text', 'x': bx + bw + 6, 'y': by + 2, 'text': out_txt,
                            'size': 13, 'color': 'muted'})
            task_boxes[tid] = (bx, by, bw, bh)

    # Dependency connectors (`dependsOn`)
    dep_k = 0
    for t in tasks:
        deps = t.get('dependsOn')
        if not deps:
            continue
        dep_list = deps if isinstance(deps, list) else [deps]
        tid = str(t.get('id', ''))
        if tid not in task_boxes:
            continue
        dst = task_boxes[tid]
        for d_id in dep_list:
            if str(d_id) not in task_boxes:
                continue
            src = task_boxes[str(d_id)]
            sx, sy = src[0] + src[2], src[1] + src[3] / 2.0
            dx_, dy_ = dst[0], dst[1] + dst[3] / 2.0
            if dx_ >= sx + 10:
                mid_x = (sx + dx_) / 2.0
                pts = [[sx + 2, sy], [mid_x, sy], [mid_x, dy_], [dx_ - 3, dy_]]
            else:
                jog_x = sx + 10.0
                mid_y = (sy + dy_) / 2.0
                pts = [[sx + 2, sy], [jog_x, sy], [jog_x, mid_y], [dx_ - 12.0, mid_y], [dx_ - 12.0, dy_], [dx_ - 3, dy_]]
            out.append({'t': 'arrow', 'id': f'{pid}~gly~dep{dep_k}', 'points': pts,
                        'color': 'muted', 'weight': 1.5, 'head': 'arrow', 'elbow': True, 'bar': True})
            dep_k += 1

    # Today vertical dashed marker
    if has_today:
        td_v = float(e['today'])
        td_x = tx_of(td_v)
        out.append({'t': 'line', 'id': f'{pid}~gly~today', 'points': [[td_x, today_pill_y + 22.0], [td_x, bot_y]],
                    'color': 'err', 'dashed': True, 'weight': 2, '_no_accent': True})
        tw = _est_w('Today', 12) + 16
        pill_x = max(x, min(x + tot_w - tw, td_x - tw / 2))
        out.extend(_pill_pair(ctx, f'{pid}~gly~tdp', pill_x, today_pill_y, tw, 22,
                              'Today', 12, 'err', 'err', weight=1.2, chart=True))

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': tot_w, 'h': bot_y - y})
    return out


# ───────────────────────── 10. Branching Mindmap (`mindmap`) ─────────────────────────
def m_mindmap(e, ctx):
    """Radial / left / right branching mindmap with depth-coded colors and zero collisions."""
    x0, y0 = float(e['x']), float(e['y'])
    pid = e.get('id') or f'mindmap@{x0:.0f},{y0:.0f}'
    raw_root = e.get('root')
    if isinstance(raw_root, dict):
        root = dict(raw_root)
    else:
        root = {'text': str(raw_root or e.get('text') or 'Topic'), 'children': list(e.get('children') or [])}
    if e.get('children') and not root.get('children'):
        root['children'] = list(e['children'])

    layout = str(e.get('layout') or e.get('dir') or 'radial').strip().lower()
    if layout not in ('radial', 'right', 'left'):
        layout = 'radial'

    dx = float(e.get('dx', 58))
    dy = float(e.get('dy', 18))
    base_sz = float(e.get('size', 15))
    branch_palette = ('l4', 'l3', 'l6', 'node', 'heap')

    # Assign unique node IDs & measure each node's box (w, h)
    ctr = [0]
    node_info: dict[int, dict] = {}

    def _prep(nd, depth, branch_col):
        k = ctr[0]
        ctr[0] += 1
        sz = (base_sz + 3) if depth == 0 else ((base_sz + 1) if depth == 1 else max(13.0, base_sz - 1))
        txt = str(nd.get('text') or nd.get('label') or nd.get('title') or '')
        nw = float(nd.get('w', max(84.0 if depth >= 2 else 112.0, round(_est_w(txt, sz) + (36 if depth == 0 else 28)))))
        nh = float(nd.get('h', max(34.0 if depth >= 2 else 44.0, round(_est_h(txt, sz, 1.32) + (20 if depth == 0 else 16)))))
        user_col = nd.get('color')
        col = user_col or (e.get('color', 'l4') if depth == 0 else branch_col)
        fill = nd.get('fill') or (_safe_fill_tok(col, 'l4') if depth <= 1 else 'soft')
        nid = nd.get('id') or f'{pid}.{k}'
        kids_raw = list(nd.get('children') or [])
        kids = []
        for ci, ch in enumerate(kids_raw):
            ch_dict = {'text': str(ch)} if isinstance(ch, str) else dict(ch)
            bcol = branch_palette[ci % len(branch_palette)] if depth == 0 else col
            kids.append(_prep(ch_dict, depth + 1, bcol))
        info = {
            'k': k, 'id': nid, 'text': txt, 'depth': depth, 'w': nw, 'h': nh, 'sz': sz,
            'color': col, 'fill': fill, 'no_acc': not bool(user_col or (depth == 0 and e.get('color'))),
            'kids': kids, 'sub_h': nh,
        }
        node_info[k] = info
        return info

    tree = _prep(root, 0, e.get('color', 'l4'))

    def _calc_sub_h(info):
        if not info['kids']:
            info['sub_h'] = info['h']
            return info['sub_h']
        tot = sum(_calc_sub_h(c) for c in info['kids']) + dy * (len(info['kids']) - 1)
        info['sub_h'] = max(info['h'], tot)
        return info['sub_h']

    # Split root children for radial mode by subtree height balance
    all_kids = tree['kids']
    for c in all_kids:
        _calc_sub_h(c)

    if layout == 'right':
        right_kids, left_kids = all_kids, []
    elif layout == 'left':
        right_kids, left_kids = [], all_kids
    else:
        right_kids, left_kids = [], []
        rh_sum, lh_sum = 0.0, 0.0
        for c in all_kids:
            if rh_sum <= lh_sum:
                right_kids.append(c)
                rh_sum += c['sub_h'] + dy
            else:
                left_kids.append(c)
                lh_sum += c['sub_h'] + dy

    placed: list[tuple[dict, float, float]] = []  # (info, cx, cy)
    edges_drawn: list[tuple[tuple[float, float], tuple[float, float], str, float, bool]] = []

    def _place_side(kids, parent_edge_x, parent_cy, direction: int):
        if not kids:
            return
        total_h = sum(c['sub_h'] for c in kids) + dy * (len(kids) - 1)
        cur_y = parent_cy - total_h / 2.0
        for c in kids:
            cy = cur_y + c['sub_h'] / 2.0
            cx = parent_edge_x + direction * (dx + c['w'] / 2.0)
            placed.append((c, cx, cy))
            child_attach_x = cx - direction * (c['w'] / 2.0)
            wt = 2.4 if c['depth'] == 1 else 1.7
            edges_drawn.append(((parent_edge_x, parent_cy), (child_attach_x, cy), c['color'], wt, c['no_acc']))
            if c['kids']:
                next_edge_x = cx + direction * (c['w'] / 2.0)
                _place_side(c['kids'], next_edge_x, cy, direction)
            cur_y += c['sub_h'] + dy

    # Place root at (0, 0) initially, then translate full diagram so top-left == (x0, y0)
    placed.append((tree, 0.0, 0.0))
    _place_side(right_kids, tree['w'] / 2.0, 0.0, +1)
    _place_side(left_kids, -tree['w'] / 2.0, 0.0, -1)

    min_x = min(cx - inf['w'] / 2.0 for inf, cx, _ in placed)
    min_y = min(cy - inf['h'] / 2.0 for inf, _, cy in placed)
    max_x = max(cx + inf['w'] / 2.0 for inf, cx, _ in placed)
    max_y = max(cy + inf['h'] / 2.0 for inf, _, cy in placed)
    sx, sy = x0 - min_x, y0 - min_y

    out = []
    # Draw organic S-curve branches first so nodes sit cleanly on top
    for ei, (p0, p1, col, wt, no_acc) in enumerate(edges_drawn):
        ax, ay = p0[0] + sx, p0[1] + sy
        bx, by = p1[0] + sx, p1[1] + sy
        mx = (ax + bx) / 2.0
        pts = _cubic_pts((ax, ay), (mx, ay), (mx, by), (bx, by), steps=8)
        out.append({'t': 'line', 'id': f'{pid}~gly~br{ei}', 'points': pts, 'smooth': False,
                    'color': col, 'weight': wt, '_no_accent': no_acc})

    # Draw nodes
    for inf, cx, cy in placed:
        nx = round(cx + sx - inf['w'] / 2.0, 2)
        ny = round(cy + sy - inf['h'] / 2.0, 2)
        wt = 2.5 if inf['depth'] == 0 else (2.0 if inf['depth'] == 1 else 1.5)
        out.append({'t': 'box', 'id': inf['id'], 'x': nx, 'y': ny, 'w': inf['w'], 'h': inf['h'],
                    'sharp': False, 'color': inf['color'], 'fill': inf['fill'], 'weight': wt,
                    'text': inf['text'], 'size': inf['sz'], 'textColor': _text_on_fill(inf['fill']),
                    '_no_accent': inf['no_acc']})

    out.append({'t': 'anchor', 'id': pid, 'x': x0, 'y': y0, 'w': round(max_x - min_x, 2), 'h': round(max_y - min_y, 2)})
    return out


# ───────────────────────── 11. Enhanced Bar Chart (`bar`) ─────────────────────────
def m_bar(e, ctx):
    """Horizontal / vertical / stacked multi-series bar chart with value labels and optional legend."""
    x, y = float(e['x']), float(e['y'])
    pid = e.get('id') or f'bar@{x:.0f},{y:.0f}'
    bars = list(e.get('bars') or e.get('items') or e.get('data') or [])
    if not bars:
        return [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': 200, 'h': 100}]

    direction = str(e.get('dir', 'vertical')).strip().lower()
    is_horiz = direction in ('horizontal', 'h', 'x')
    stacked = bool(e.get('stacked')) or any(isinstance(b, dict) and ('segments' in b or 'values' in b) for b in bars)
    unit = str(e.get('unit') or '')
    show_vals = bool(e.get('showValues', True))
    fs = e.get('size', 15)
    fill_style = e.get('fillStyle', 'solid' if stacked else 'hachure')
    series_meta = list(e.get('series') or [])

    # Normalize each bar into (label, segments=[(seg_label, val, col, fill, explicit_col)], text_override)
    norm_bars = []
    legend_entries: dict[str, tuple[str, str]] = {}
    for bi, b in enumerate(bars):
        if b.get('gap'):
            norm_bars.append(None)
            continue
        lab = str(b.get('label') or f'#{bi + 1}')
        segs = []
        if isinstance(b.get('segments'), list):
            for si, sg in enumerate(b['segments']):
                scol = sg.get('color') or _DEFAULT_SERIES_COLORS[si % len(_DEFAULT_SERIES_COLORS)]
                sfill = sg.get('fill') or _safe_fill_tok(scol, 'l4')
                slab = str(sg.get('label') or f'S{si + 1}')
                segs.append((slab, float(sg.get('value', 0)), scol, sfill, 'color' in sg))
                legend_entries.setdefault(slab, (scol, sfill))
        elif isinstance(b.get('values'), list):
            for si, val in enumerate(b['values']):
                sm = series_meta[si] if si < len(series_meta) else {}
                scol = sm.get('color') or _DEFAULT_SERIES_COLORS[si % len(_DEFAULT_SERIES_COLORS)]
                sfill = sm.get('fill') or _safe_fill_tok(scol, 'l4')
                slab = str(sm.get('label') or f'S{si + 1}')
                segs.append((slab, float(val), scol, sfill, 'color' in sm))
                legend_entries.setdefault(slab, (scol, sfill))
        else:
            scol = b.get('color') or 'l4'
            sfill = b.get('fill') or _safe_fill_tok(scol, 'l4')
            segs.append((lab, float(b.get('value', 0)), scol, sfill, 'color' in b))
        norm_bars.append((lab, segs, b.get('text')))

    totals = [sum(max(0.0, s[1]) for s in nb[1]) for nb in norm_bars if nb is not None]
    max_tot = max(totals, default=0.0)
    vmax = float(e['max']) if e.get('max') else (max_tot if max_tot > 0 else 1.0)
    if vmax <= 0:
        vmax = 1.0

    out = []
    cur_y = y
    if e.get('title'):
        out.append({'t': 'text', 'x': x, 'y': cur_y, 'text': str(e['title']), 'size': fs + 2,
                    'color': e.get('titleColor', 'ink')})
        cur_y += 32.0

    raw_legend = e.get('legend', stacked and len(legend_entries) > 1)
    if isinstance(raw_legend, str):
        show_legend = raw_legend.strip().lower() not in ('none', 'false', '0', '')
    else:
        show_legend = bool(raw_legend)
    if is_horiz:
        max_lab_w = max([_est_w(nb[0], fs) for nb in norm_bars if nb is not None] + [60.0])
        label_w = float(e.get('labelW', max(96.0, round(max_lab_w + 18.0))))
        val_pad = 58.0 if show_vals else 16.0
        tot_w = float(e.get('w', max(400.0, label_w + 260.0 + val_pad)))
        plot_x = x + label_w
        plot_w = max(140.0, tot_w - label_w - val_pad)
        row_h = float(e.get('rowH', 38.0))
        bar_h = min(26.0, row_h * 0.68)
        plot_h = len(norm_bars) * row_h + 12.0
        plot_y = cur_y

        # Y axis & light X gridlines
        out.append({'t': 'line', 'id': f'{pid}~gly~axy', 'points': [[plot_x, plot_y], [plot_x, plot_y + plot_h]],
                    'color': 'ink', 'weight': 1.8})
        out.append({'t': 'line', 'id': f'{pid}~gly~axx', 'points': [[plot_x, plot_y + plot_h], [plot_x + plot_w, plot_y + plot_h]],
                    'color': 'line', 'weight': 1.2})
        for tk_i in (1, 2, 3, 4):
            gx = plot_x + plot_w * tk_i / 4.0
            out.append({'t': 'line', 'id': f'{pid}~gly~grd{tk_i}', 'points': [[gx, plot_y], [gx, plot_y + plot_h]],
                        'color': 'line', 'dashed': True, 'weight': 1, 'opacity': 55, 'under': True})
            tv = _fmt_num(vmax * tk_i / 4.0) + unit
            out.append({'t': 'text', 'id': f'{pid}~tick~x{tk_i}', 'x': gx, 'y': plot_y + plot_h + 6,
                        'text': tv, 'size': 13, 'color': 'muted', 'align': 'center'})

        for bi, nb in enumerate(norm_bars):
            if nb is None:
                continue
            lab, segs, txt_ov = nb
            ry = plot_y + 6.0 + bi * row_h
            by = ry + (row_h - bar_h) / 2.0
            out.append(ctx['khung']({'x': x, 'y': ry, 'w': label_w - 10, 'h': row_h,
                                     'text': lab, 'size': fs, 'color': 'ink', 'align': 'right'}))
            cx = plot_x
            tot_v = 0.0
            for si, (_slab, val, scol, sfill, exp_col) in enumerate(segs):
                v = max(0.0, val)
                if v <= 0:
                    continue
                sw = max(3.0, plot_w * v / vmax)
                in_txt = (_fmt_num(v) + unit) if (stacked and show_vals and sw >= _est_w(_fmt_num(v) + unit, 12) + 10) else None
                out.append({'t': 'box', 'id': f'{pid}.{bi}' if not stacked else f'{pid}.{bi}.{si}',
                            'x': cx, 'y': by, 'w': sw, 'h': bar_h, 'sharp': True, 'chart': True,
                            'color': scol, 'fill': sfill, 'fillStyle': fill_style, 'weight': 1.5,
                            'text': in_txt, 'size': 12, 'textColor': 'ink', '_no_accent': not exp_col})
                cx += sw
                tot_v += v
            if show_vals:
                v_str = str(txt_ov) if txt_ov is not None else (_fmt_num(tot_v) + unit)
                out.append({'t': 'text', 'x': cx + 8, 'y': by + (bar_h - 17) / 2.0,
                            'text': v_str, 'size': 14, 'color': 'ink'})
        bot_y = plot_y + plot_h + 26.0
    else:
        # Vertical bar chart
        y_axis_pad = 52.0
        tot_w = float(e.get('w', max(360.0, y_axis_pad + len(norm_bars) * 76.0)))
        plot_x = x + y_axis_pad
        plot_w = max(180.0, tot_w - y_axis_pad - 12.0)
        plot_h = float(e.get('h', 210.0))
        plot_top = cur_y + 18.0
        plot_bot = plot_top + plot_h

        # Axes + horizontal gridlines
        out.append({'t': 'line', 'id': f'{pid}~gly~axx', 'points': [[plot_x, plot_bot], [plot_x + plot_w, plot_bot]],
                    'color': 'ink', 'weight': 1.8})
        out.append({'t': 'line', 'id': f'{pid}~gly~axy', 'points': [[plot_x, plot_top], [plot_x, plot_bot]],
                    'color': 'ink', 'weight': 1.8})
        for tk_i in range(1, 5):
            gy = plot_bot - plot_h * tk_i / 4.0
            out.append({'t': 'line', 'id': f'{pid}~gly~grd{tk_i}', 'points': [[plot_x, gy], [plot_x + plot_w, gy]],
                        'color': 'line', 'dashed': True, 'weight': 1, 'opacity': 55, 'under': True})
            tv = _fmt_num(vmax * tk_i / 4.0) + unit
            out.append({'t': 'text', 'id': f'{pid}~tick~y{tk_i}', 'x': plot_x - 8, 'y': gy - 8,
                        'text': tv, 'size': 13, 'color': 'muted', 'align': 'right'})

        slot = plot_w / max(len(norm_bars), 1)
        bw = min(slot * 0.62, 68.0)
        for bi, nb in enumerate(norm_bars):
            if nb is None:
                continue
            lab, segs, txt_ov = nb
            bx = plot_x + slot * bi + (slot - bw) / 2.0
            cy_cur = plot_bot
            tot_v = 0.0
            for si, (_slab, val, scol, sfill, exp_col) in enumerate(segs):
                v = max(0.0, val)
                if v <= 0:
                    continue
                sh = max(3.0, plot_h * v / vmax)
                in_txt = (_fmt_num(v) + unit) if (stacked and show_vals and sh >= 22 and bw >= _est_w(_fmt_num(v) + unit, 12) + 8) else None
                out.append({'t': 'box', 'id': f'{pid}.{bi}' if not stacked else f'{pid}.{bi}.{si}',
                            'x': bx, 'y': cy_cur - sh, 'w': bw, 'h': sh, 'sharp': True, 'chart': True,
                            'color': scol, 'fill': sfill, 'fillStyle': fill_style, 'weight': 1.5,
                            'text': in_txt, 'size': 12, 'textColor': 'ink', '_no_accent': not exp_col})
                cy_cur -= sh
                tot_v += v
            out.append({'t': 'text', 'id': f'{pid}~tick~b{bi}', 'x': bx + bw / 2.0, 'y': plot_bot + 8,
                        'text': lab, 'size': 14, 'color': 'muted', 'align': 'center'})
            if show_vals:
                v_str = str(txt_ov) if txt_ov is not None else (_fmt_num(tot_v) + unit)
                out.append({'t': 'text', 'x': bx + bw / 2.0, 'y': cy_cur - 22,
                            'text': v_str, 'size': 14, 'color': 'ink', 'align': 'center'})
        bot_y = plot_bot + 34.0

    # Compact series legend below chart when stacked
    if show_legend and legend_entries:
        lx = x + 6.0
        ly = bot_y + 4.0
        for li, (slab, (scol, sfill)) in enumerate(legend_entries.items()):
            out.append({'t': 'box', 'id': f'{pid}~gly~lg{li}', 'x': lx, 'y': ly + 2, 'w': 16, 'h': 14,
                        'sharp': True, 'chart': True, 'color': scol, 'fill': sfill, 'fillStyle': fill_style,
                        'weight': 1.4, '_no_accent': True})
            out.append({'t': 'text', 'x': lx + 22, 'y': ly, 'text': slab, 'size': 14, 'color': 'muted'})
            lx += 22.0 + _est_w(slab, 14) + 20.0
        bot_y = ly + 26.0

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': tot_w, 'h': bot_y - y})
    return out


# ───────────────────────── 12. Donut / Pie Chart (`donut`) ─────────────────────────
def _annulus_sector_pts(cx, cy, r_out, r_in, a0_deg, a1_deg, step_deg=6.0):
    """Build smooth closed polygon points for a donut (r_in > 0) or pie (r_in == 0) slice."""
    span = max(0.5, a1_deg - a0_deg)
    n = max(3, int(math.ceil(span / step_deg)))
    pts = []
    for i in range(n + 1):
        rad = math.radians(a0_deg + span * i / n)
        pts.append([round(cx + r_out * math.cos(rad), 2), round(cy + r_out * math.sin(rad), 2)])
    if r_in > 0.5:
        for i in range(n, -1, -1):
            rad = math.radians(a0_deg + span * i / n)
            pts.append([round(cx + r_in * math.cos(rad), 2), round(cy + r_in * math.sin(rad), 2)])
    else:
        pts.append([round(cx, 2), round(cy, 2)])
    return pts


def m_donut(e, ctx):
    """Donut / pie chart rendered as smooth closed polygon arcs using canonical theme fills."""
    slices = list(e.get('slices') or [])
    r = float(e.get('r', 88.0))
    title = e.get('title')
    title_h = 32.0 if title else 0.0

    if 'cx' in e and 'cy' in e:
        cx, cy = float(e['cx']), float(e['cy'])
        x0, y0 = cx - r, cy - r - title_h
    else:
        x0, y0 = float(e.get('x', 0)), float(e.get('y', 0))
        cx, cy = x0 + r, y0 + title_h + r

    pid = e.get('id') or f'donut@{cx:.0f},{cy:.0f}'
    if 'innerR' in e and e['innerR'] is not None:
        r_in = max(0.0, min(float(e['innerR']), r * 0.85))
    else:
        ratio = float(e.get('innerRatio', 0.56))
        r_in = max(0.0, min(r * ratio, r * 0.85))

    total = sum(max(0.0, float(s.get('value', 0))) for s in slices)
    if total <= 0:
        return [{'t': 'ellipse', 'id': f'{pid}~gly~empty', 'x': cx - r, 'y': cy - r, 'w': 2 * r, 'h': 2 * r,
                 'color': 'line', 'fill': 'soft'},
                {'t': 'anchor', 'id': pid, 'x': x0, 'y': y0, 'w': 2 * r, 'h': 2 * r + title_h}]

    out = []
    if title:
        out.append({'t': 'text', 'x': x0, 'y': y0, 'text': str(title), 'size': e.get('size', 16) + 1,
                    'color': e.get('titleColor', 'ink')})

    show_pct = bool(e.get('showPct', True))
    unit = str(e.get('unit') or '')
    legend_opt = e.get('legend', 'right')
    if isinstance(legend_opt, bool):
        has_legend = legend_opt
        legend_pos = 'right'
    elif legend_opt is None:
        has_legend = False
        legend_pos = 'right'
    else:
        lg_s = str(legend_opt).strip().lower()
        has_legend = lg_s not in ('none', 'false', '0', '')
        legend_pos = 'bottom' if lg_s == 'bottom' else 'right'

    ang = -90.0  # start at 12 o'clock
    slice_meta = []
    for i, sl in enumerate(slices):
        val = max(0.0, float(sl.get('value', 0)))
        if val <= 0:
            continue
        frac = val / total
        sweep = frac * 360.0
        exp_col = 'color' in sl or 'fill' in sl
        scol = sl.get('color') or _DEFAULT_SERIES_COLORS[i % len(_DEFAULT_SERIES_COLORS)]
        sfill = sl.get('fill') or _safe_fill_tok(scol, 'l4')
        slab = str(sl.get('label') or f'Slice {i + 1}')

        # Single 100% slice splits into 2 clean 180-deg halves to avoid degenerate seam
        if sweep >= 359.5:
            for half_i, (a0, a1) in enumerate(((-90.0, 90.0), (90.0, 270.0))):
                pts = _annulus_sector_pts(cx, cy, r, r_in, a0, a1)
                out.append({'t': 'line', 'id': f'{pid}~gly~sl{i}_{half_i}', 'points': pts,
                            'closed': True, 'smooth': False, 'color': scol, 'fill': sfill,
                            'fillStyle': e.get('fillStyle', 'solid'), 'weight': 1.5, '_no_accent': not exp_col})
        else:
            pts = _annulus_sector_pts(cx, cy, r, r_in, ang, ang + sweep)
            out.append({'t': 'line', 'id': f'{pid}~gly~sl{i}', 'points': pts,
                        'closed': True, 'smooth': False, 'color': scol, 'fill': sfill,
                        'fillStyle': e.get('fillStyle', 'solid'), 'weight': 1.5, '_no_accent': not exp_col})

        # Optional inside slice percentage when slice is roomy enough
        pct_str = f'{round(frac * 100)}%'
        ring_thick = r - r_in
        if show_pct and frac >= 0.14 and ring_thick >= 30.0:
            mid_rad = math.radians(ang + sweep / 2.0)
            r_mid = (r + r_in) / 2.0
            lx = cx + r_mid * math.cos(mid_rad)
            ly = cy + r_mid * math.sin(mid_rad)
            out.append(ctx['khung']({'x': lx - 22, 'y': ly - 10, 'w': 44, 'h': 20,
                                     'text': pct_str, 'size': 13, 'color': 'ink'}))

        slice_meta.append((slab, val, pct_str, scol, sfill))
        ang += sweep

    # Center label & subtitle inside donut hole
    c_lab = e.get('centerLabel') if e.get('centerLabel') is not None else e.get('centerText')
    c_sub = e.get('centerSub')
    if r_in >= 24.0 and (c_lab or c_sub):
        hole_w = r_in * 1.7
        if c_lab and c_sub:
            out.append(ctx['khung']({'x': cx - hole_w / 2, 'y': cy - 22, 'w': hole_w, 'h': 24,
                                     'text': str(c_lab), 'size': 18, 'color': 'ink'}))
            out.append(ctx['khung']({'x': cx - hole_w / 2, 'y': cy + 2, 'w': hole_w, 'h': 20,
                                     'text': str(c_sub), 'size': 13, 'color': 'muted'}))
        elif c_lab:
            out.append(ctx['khung']({'x': cx - hole_w / 2, 'y': cy - 14, 'w': hole_w, 'h': 28,
                                     'text': str(c_lab), 'size': 18, 'color': 'ink'}))

    # Legend (side or bottom)
    tot_w = 2 * r
    tot_h = title_h + 2 * r
    if has_legend and slice_meta:
        lg_lines = []
        for slab, val, pct_str, scol, sfill in slice_meta:
            val_s = f'{_fmt_num(val)}{unit}'
            disp = f'{slab}  {pct_str}' if show_pct else f'{slab}  {val_s}'
            lg_lines.append((disp, scol, sfill))

        if legend_pos == 'right':
            lg_x = cx + r + 26.0
            row_sp = 26.0
            lg_h = len(lg_lines) * row_sp
            lg_y0 = cy - lg_h / 2.0 + 3.0
            max_tw = 0.0
            for li, (disp, scol, sfill) in enumerate(lg_lines):
                ry = lg_y0 + li * row_sp
                out.append({'t': 'box', 'id': f'{pid}~gly~lg{li}', 'x': lg_x, 'y': ry + 2, 'w': 16, 'h': 15,
                            'sharp': True, 'chart': True, 'color': scol, 'fill': sfill, 'weight': 1.4, '_no_accent': True})
                out.append({'t': 'text', 'x': lg_x + 24, 'y': ry, 'text': disp, 'size': 14, 'color': 'ink'})
                max_tw = max(max_tw, _est_w(disp, 14))
            tot_w = (lg_x + 24.0 + max_tw + 8.0) - x0
            top_y = min(y0, lg_y0)
            bot_y = max(y0 + tot_h, lg_y0 + lg_h)
            y0 = top_y
            tot_h = bot_y - top_y
        else:
            lg_x = x0
            lg_y = cy + r + 18.0
            for li, (disp, scol, sfill) in enumerate(lg_lines):
                out.append({'t': 'box', 'id': f'{pid}~gly~lg{li}', 'x': lg_x, 'y': lg_y + 2, 'w': 16, 'h': 14,
                            'sharp': True, 'chart': True, 'color': scol, 'fill': sfill, 'weight': 1.4, '_no_accent': True})
                out.append({'t': 'text', 'x': lg_x + 22, 'y': lg_y, 'text': disp, 'size': 14, 'color': 'ink'})
                lg_x += 22.0 + _est_w(disp, 14) + 18.0
            tot_w = max(tot_w, lg_x - x0)
            tot_h = (lg_y + 24.0) - y0

    out.append({'t': 'anchor', 'id': pid, 'x': x0, 'y': y0, 'w': round(tot_w, 2), 'h': round(tot_h, 2)})
    return out
