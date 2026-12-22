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
  - `matrix`    — 2x2 quadrant / priority matrix with axes, subtle panes, and positioned item pills
  - `funnel`    — Multi-stage conversion / pipeline funnel with tapered stages and auto-computed rates
  - `trace`     — Distributed tracing / OpenTelemetry span waterfall with time axis and nested hierarchy
  - `sankey`    — Multi-column weighted flow diagram with proportional smooth Bezier ribbons
  - `wireframe` — Low-fidelity UI / product wireframe mockup (browser, mobile, tablet, modal chrome)
"""
from __future__ import annotations

import math

import ve_components as VC
import ve_layout as VLAY


# ───────────────────────── shared text & geometry helpers ─────────────────────────
_DEFAULT_SERIES_COLORS = ('l4', 'l3', 'l6', 'node', 'heap', 'warn', 'err', 'l7', 'orange', 'cyan', 'emerald', 'indigo', 'magenta', 'gold')
_FILLABLE = frozenset({
    'l2', 'l3', 'l4', 'l6', 'l7', 'err', 'warn', 'node', 'heap', 'hot',
    'orange', 'cyan', 'emerald', 'indigo', 'magenta', 'gold',
})


def _est_w(txt, sz=16) -> float:
    """Estimate rendered text width in Nunito/Patrick Hand."""
    if not txt:
        return 0.0
    return max((sum(0.66 if ch.isupper() else 0.54 for ch in line) for line in str(txt).split('\n')), default=0.0) * sz


def _est_h(txt, sz=16, lh=1.35) -> float:
    if not txt:
        return 0.0
    return (str(txt).count('\n') + 1) * sz * lh


def _wrap_text(txt: str, max_w: float, sz: float, width=_est_w) -> str:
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
            if width(cand, sz) <= max_w or not cur:
                cur = cand
            else:
                out_lines.append(cur)
                cur = w
        out_lines.append(cur)
    return '\n'.join(out_lines)


def _safe_fill_tok(c: str, default: str = 'soft') -> str:
    try:
        import ve_core as _vc
        c = _vc.resolve_color_token(c)
    except Exception:
        pass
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
    if isinstance(val, bool) or val is None:
        return '0'
    if isinstance(val, float) and not math.isfinite(val):
        return '0'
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
        gc = c if f == 'soft' or ctx['surface'] == 'hatch' else _text_on_fill(f)
        out.extend(_gly_k8s_mark(pid, kind, x + w - 24, y + 7, 16, gc))

    # Centered title & optional sub (reserve bottom clearance when replicas pill is shown)
    tc = _text_on_fill(f, e.get('textColor'))
    sc, sc_op = _secondary_on_fill(f)
    body_top = y + 18.0
    body_avail = h - (32.0 if replicas is not None else 24.0)
    tot_th = title_h + (3.0 + sub_h if sub else 0.0)
    ty = body_top + max(0.0, (body_avail - tot_th) / 2.0)
    if title:
        out.append(ctx['khung']({'x': x + 8, 'y': ty, 'w': w - 16, 'h': title_h + 4,
                                 'text': title, 'size': fs, 'color': tc}))
        ty += title_h + 3.0
    if sub:
        out.append(ctx['khung']({'x': x + 8, 'y': ty, 'w': w - 16, 'h': sub_h + 4,
                                 'text': sub, 'size': max(13, fs - 3), 'color': sc, 'opacity': sc_op}))

    # Optional replicas pill at bottom-right (protruding cleanly below border so sub never collides)
    pad_b = 0.0
    if replicas is not None:
        rtxt = f'×{replicas}' if isinstance(replicas, int) or str(replicas).isdigit() else str(replicas)
        rw = max(30.0, _est_w(rtxt, 13) + 16.0)
        rh = 22.0
        ry_p = round(y + h - rh * 0.32, 2)
        pad_b = round(rh * 0.68, 1)
        out.extend(_pill_pair(ctx, f'{pid}~gly~rep', x + w - rw - 6, ry_p, rw, rh,
                              rtxt, 13, c, 'soft', weight=1.3))

    anc_k8s = {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'padR': pad_r, 'padT': pad_t}
    if pad_b > 0:
        anc_k8s['padB'] = pad_b
    out.append(anc_k8s)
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


# ───────────────────────── shared P7 helpers ─────────────────────────
def _trunc_text(txt: str, max_w: float, sz: float) -> str:
    """Truncate single-line text with '...' so it never overflows `max_w`."""
    s = str(txt or '').replace('\n', ' ').strip()
    if not s or max_w <= 0:
        return ''
    if _est_w(s, sz) <= max_w:
        return s
    ell_w = _est_w('...', sz)
    budget = max(0.0, max_w - ell_w)
    acc = 0.0
    out_chars = []
    for ch in s:
        cw = (0.66 if ch.isupper() else 0.54) * sz
        if acc + cw > budget:
            break
        out_chars.append(ch)
        acc += cw
    res = ''.join(out_chars).rstrip()
    return (res + '...') if res else '...'


def _fmt_metric_val(val) -> str:
    """Format numeric funnel/sankey values cleanly with thousands separators while preserving strings."""
    if isinstance(val, bool) or val is None:
        return ''
    if isinstance(val, int):
        return f'{val:,}'
    if isinstance(val, float):
        if not math.isfinite(val):
            return ''
        if val.is_integer():
            return f'{int(val):,}'
        return f'{val:,.1f}'
    return str(val)


def _is_finite_real(val) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _safe_nonneg_float(val, default: float = 0.0) -> float:
    return max(0.0, float(val)) if _is_finite_real(val) else default


def _safe_pos_float(val) -> float | None:
    if _is_finite_real(val) and float(val) > 0.0:
        return float(val)
    return None


def _safe_nonneg_int(val, default: int = 0) -> int:
    if isinstance(val, int) and not isinstance(val, bool):
        return max(0, val)
    if isinstance(val, float) and math.isfinite(val):
        return max(0, int(val))
    return default


def _emit_sub_anchor(out: list, emitted: set[str], aid: str, x: float, y: float, w: float, h: float):
    """Emit a deduplicated `under: True` sub-anchor into `out`."""
    if not aid or aid in emitted:
        return
    emitted.add(aid)
    out.append({
        't': 'anchor', 'id': aid,
        'x': round(x, 2), 'y': round(y, 2), 'w': round(max(4.0, w), 2), 'h': round(max(4.0, h), 2),
        'under': True,
    })


# ───────────────────────── 13. 2x2 Quadrant Matrix (`matrix`) ─────────────────────────
_QUAD_KEYS = ('tl', 'tr', 'bl', 'br')
_QUAD_DEFAULT_COLORS = ('l4', 'node', 'l2', 'muted')


def m_matrix(e, ctx):
    """2x2 quadrant / priority matrix with axes, tinted panes, corner headings, and positioned item pills."""
    x, y = float(e['x']), float(e['y'])
    raw_id = e.get('id')
    pid = raw_id or f'matrix@{x:.0f},{y:.0f}'
    fs = int(e.get('size', 15))
    title = e.get('title')
    title_h = 34.0 if title else 0.0

    # Parse xAxis / yAxis (str or dict with label/low/high)
    def _parse_axis(raw_ax):
        if not raw_ax:
            return None
        if isinstance(raw_ax, str):
            return {'label': raw_ax, 'low': '', 'high': ''}
        if isinstance(raw_ax, dict):
            return {
                'label': str(raw_ax.get('label') or ''),
                'low': str(raw_ax.get('low') or ''),
                'high': str(raw_ax.get('high') or ''),
            }
        return None

    x_ax = _parse_axis(e.get('xAxis'))
    y_ax = _parse_axis(e.get('yAxis'))

    y_lab_max = 0.0
    if y_ax:
        y_lab_max = max(
            _est_w(y_ax['label'], 14),
            _est_w(y_ax['low'], 13),
            _est_w(y_ax['high'], 13),
        )
    left_pad = round(max(78.0, min(132.0, y_lab_max + 30.0))) if y_ax else 0.0
    bot_pad = 48.0 if x_ax else 0.0

    req_w = float(e.get('w', 520.0))
    req_h = float(e.get('h', 380.0))
    grid_w = max(320.0, req_w - left_pad)
    grid_h = max(240.0, req_h - title_h - bot_pad)
    tot_w = left_pad + grid_w
    tot_h = title_h + grid_h + bot_pad

    gx = x + left_pad
    gy = y + title_h
    qw = grid_w / 2.0
    qh = grid_h / 2.0

    # Parse 4 quadrants in [tl, tr, bl, br] order
    raw_quads = e.get('quadrants')
    quad_list: list[dict] = [{}, {}, {}, {}]
    if isinstance(raw_quads, list):
        for qi in range(min(4, len(raw_quads))):
            if isinstance(raw_quads[qi], dict):
                quad_list[qi] = dict(raw_quads[qi])
    elif isinstance(raw_quads, dict):
        lower_q = {str(k).strip().lower(): v for k, v in raw_quads.items() if isinstance(v, dict)}
        for qi, qk in enumerate(_QUAD_KEYS):
            if qk in lower_q:
                quad_list[qi] = dict(lower_q[qk])

    out = []
    if title:
        out.append({'t': 'text', 'x': gx, 'y': y, 'text': str(title), 'size': fs + 2,
                    'color': e.get('titleColor', 'ink')})

    # Render 4 quadrant background panes + corner headings
    quad_rects = [
        (gx, gy, qw, qh),              # 0: tl
        (gx + qw, gy, qw, qh),         # 1: tr
        (gx, gy + qh, qw, qh),         # 2: bl
        (gx + qw, gy + qh, qw, qh),    # 3: br
    ]
    quad_hdr_h = [30.0, 30.0, 30.0, 30.0]

    for qi, (qx, qy, q_w, q_h) in enumerate(quad_rects):
        qd = quad_list[qi]
        exp_col = 'color' in qd or 'fill' in qd
        qcol = qd.get('color') or _QUAD_DEFAULT_COLORS[qi]
        qfill = qd.get('fill') if 'fill' in qd else ('soft' if qi in (0, 3) else None)
        out.append({
            't': 'box', 'id': f'{pid}~gly~q{qi}',
            'x': round(qx, 2), 'y': round(qy, 2), 'w': round(q_w, 2), 'h': round(q_h, 2),
            'sharp': True, 'ghost': True, 'fill': qfill,
            'under': True, '_no_accent': not exp_col,
        })
        q_title = str(qd.get('title') or '')
        q_sub = str(qd.get('sub') or '')
        hdr_used = 12.0
        if q_title:
            qt_col = _text_on_fill(qfill, default=('ink' if qcol == 'warn' else qcol))
            out.append({
                't': 'text', 'id': f'{pid}~gly~qt{qi}',
                'x': round(qx + 12.0, 2), 'y': round(qy + 9.0, 2),
                'text': _trunc_text(q_title, q_w - 24.0, 14),
                'size': 14, 'color': qt_col,
            })
            hdr_used = 32.0
        if q_sub:
            sc_c, sc_op = _secondary_on_fill(qfill)
            out.append({
                't': 'text', 'id': f'{pid}~gly~qs{qi}',
                'x': round(qx + 12.0, 2), 'y': round(qy + (28.0 if q_title else 10.0), 2),
                'text': _trunc_text(q_sub, q_w - 24.0, 12),
                'size': 12, 'color': sc_c, 'opacity': sc_op,
            })
            hdr_used = 48.0 if q_title else 30.0
        quad_hdr_h[qi] = hdr_used

    # Outer frame & center dashed crosshair axes
    frame_col = e.get('color', 'ink')
    out.append({
        't': 'box', 'id': f'{pid}~gly~frame',
        'x': round(gx, 2), 'y': round(gy, 2), 'w': round(grid_w, 2), 'h': round(grid_h, 2),
        'sharp': True, 'color': frame_col, 'weight': 1.8, 'under': True,
    })
    out.append({
        't': 'line', 'id': f'{pid}~gly~cx',
        'points': [[round(gx, 2), round(gy + qh, 2)], [round(gx + grid_w, 2), round(gy + qh, 2)]],
        'color': 'muted', 'dashed': True, 'weight': 1.4, 'under': True,
    })
    out.append({
        't': 'line', 'id': f'{pid}~gly~cy',
        'points': [[round(gx + qw, 2), round(gy, 2)], [round(gx + qw, 2), round(gy + grid_h, 2)]],
        'color': 'muted', 'dashed': True, 'weight': 1.4, 'under': True,
    })

    # Y-axis arrow & labels
    if y_ax:
        ax_x = round(gx - 14.0, 2)
        out.append({
            't': 'arrow', 'id': f'{pid}~gly~axy',
            'points': [[ax_x, round(gy + grid_h - 2.0, 2)], [ax_x, round(gy + 4.0, 2)]],
            'color': 'muted', 'weight': 1.5, 'axis': True,
        })
        if y_ax['high']:
            out.append({'t': 'text', 'x': round(ax_x - 8.0, 2), 'y': round(gy + 2.0, 2),
                        'text': y_ax['high'], 'size': 13, 'color': 'muted', 'align': 'right'})
        if y_ax['low']:
            out.append({'t': 'text', 'x': round(ax_x - 8.0, 2), 'y': round(gy + grid_h - 18.0, 2),
                        'text': y_ax['low'], 'size': 13, 'color': 'muted', 'align': 'right'})
        if y_ax['label']:
            yl = _wrap_text(y_ax['label'], max(54.0, left_pad - 24.0), 14)
            yl_h = _est_h(yl, 14, 1.3)
            out.append({'t': 'text', 'x': round(ax_x - 8.0, 2), 'y': round(gy + (grid_h - yl_h) / 2.0, 2),
                        'text': yl, 'size': 14, 'color': 'ink', 'align': 'right'})

    # X-axis arrow & labels
    if x_ax:
        ax_y = round(gy + grid_h + 14.0, 2)
        out.append({
            't': 'arrow', 'id': f'{pid}~gly~axx',
            'points': [[round(gx + 2.0, 2), ax_y], [round(gx + grid_w - 4.0, 2), ax_y]],
            'color': 'muted', 'weight': 1.5, 'axis': True,
        })
        lab_y = round(ax_y + 10.0, 2)
        if x_ax['low']:
            out.append({'t': 'text', 'x': round(gx + 4.0, 2), 'y': lab_y,
                        'text': x_ax['low'], 'size': 13, 'color': 'muted', 'align': 'left'})
        if x_ax['high']:
            out.append({'t': 'text', 'x': round(gx + grid_w - 4.0, 2), 'y': lab_y,
                        'text': x_ax['high'], 'size': 13, 'color': 'muted', 'align': 'right'})
        if x_ax['label']:
            out.append({'t': 'text', 'x': round(gx + grid_w / 2.0, 2), 'y': lab_y,
                        'text': x_ax['label'], 'size': 14, 'color': 'ink', 'align': 'center'})

    # Position and render item pills (x: 0..1 left-to-right, y: 0..1 bottom-to-top)
    items = [it for it in (e.get('items') or []) if isinstance(it, dict)]
    quad_auto_buckets: dict[int, list[int]] = {0: [], 1: [], 2: [], 3: []}
    q_name_to_idx = {'tl': 0, 'tr': 1, 'bl': 2, 'br': 3}
    for idx, it in enumerate(items):
        if not (_is_finite_real(it.get('x')) and _is_finite_real(it.get('y'))):
            raw_q = it.get('quadrant', 'tl')
            if isinstance(raw_q, int) and not isinstance(raw_q, bool) and 0 <= raw_q <= 3:
                qi = raw_q
            else:
                qi = q_name_to_idx.get(str(raw_q).strip().lower(), 0)
            quad_auto_buckets[qi].append(idx)

    placed_pills: list[tuple[float, float, float, float]] = []  # (px0, py0, px1, py1)
    emitted_anchors: set[str] = {pid}

    for idx, it in enumerate(items):
        label = str(it.get('label') or it.get('text') or f'Item {idx + 1}')
        it_sz = int(it.get('size', max(13, fs - 1)))
        max_pill_w = max(84.0, qw - 24.0)
        disp_lab = _trunc_text(label, max_pill_w - 20.0, it_sz)
        pw = max(56.0, min(max_pill_w, round(_est_w(disp_lab, it_sz) + 22.0, 1)))
        ph = max(26.0, round(it_sz * 1.35 + 10.0, 1))

        if _is_finite_real(it.get('x')) and _is_finite_real(it.get('y')):
            nx = max(0.0, min(1.0, float(it['x'])))
            ny = max(0.0, min(1.0, float(it['y'])))
            qi = (0 if nx < 0.5 else 1) + (0 if ny >= 0.5 else 2)
            cx_it = gx + nx * grid_w
            cy_it = gy + (1.0 - ny) * grid_h
        else:
            raw_q = it.get('quadrant', 'tl')
            qi = (
                raw_q
                if (isinstance(raw_q, int) and not isinstance(raw_q, bool) and 0 <= raw_q <= 3)
                else q_name_to_idx.get(str(raw_q).strip().lower(), 0)
            )
            bucket = quad_auto_buckets[qi]
            pos_in_q = bucket.index(idx)
            qx, qy, q_w, q_h = quad_rects[qi]
            top_lim = qy + quad_hdr_h[qi] + 6.0
            avail_h = max(ph, q_h - quad_hdr_h[qi] - 14.0)
            step_y = min(ph + 10.0, avail_h / max(len(bucket), 1))
            cx_it = qx + q_w / 2.0
            cy_it = top_lim + ph / 2.0 + pos_in_q * step_y

        # Clamp inside the item's quadrant safe content region so pills never overlap headings or outer frame
        qx, qy, q_w, q_h = quad_rects[qi]
        min_px = qx + 8.0
        max_px = max(min_px, qx + q_w - pw - 8.0)
        min_py = qy + quad_hdr_h[qi] + 4.0
        max_py = max(min_py, qy + q_h - ph - 8.0)
        px = max(min_px, min(max_px, cx_it - pw / 2.0))
        py = max(min_py, min(max_py, cy_it - ph / 2.0))

        # Gentle vertical de-collision against previously placed pills
        for _attempt in range(8):
            hit = False
            for ox0, oy0, ox1, oy1 in placed_pills:
                if px < ox1 + 5.0 and px + pw + 5.0 > ox0 and py < oy1 + 5.0 and py + ph + 5.0 > oy0:
                    hit = True
                    cand_down = oy1 + 6.0
                    cand_up = oy0 - ph - 6.0
                    if cand_down <= max_py:
                        py = cand_down
                    elif cand_up >= min_py:
                        py = cand_up
                    else:
                        # Shift horizontally if vertically tight
                        cand_r = ox1 + 6.0
                        cand_l = ox0 - pw - 6.0
                        if cand_r <= max_px:
                            px = cand_r
                        elif cand_l >= min_px:
                            px = cand_l
                    break
            if not hit:
                break

        placed_pills.append((px, py, px + pw, py + ph))
        exp_it = 'color' in it or 'fill' in it
        it_col = it.get('color') or quad_list[qi].get('color') or _QUAD_DEFAULT_COLORS[qi]
        it_fill = it.get('fill') or _safe_fill_tok(it_col, 'soft')
        out.extend(_pill_pair(
            ctx, f'{pid}~gly~it{idx}', round(px, 2), round(py, 2), pw, ph,
            disp_lab, it_sz, it_col, it_fill,
            text_color=_text_on_fill(it_fill), weight=1.6, no_accent=not exp_it, chart=True,
        ))

        it_id = it.get('id')
        if isinstance(it_id, str) and it_id:
            if raw_id and not it_id.startswith(f'{raw_id}.'):
                _emit_sub_anchor(out, emitted_anchors, f'{raw_id}.{it_id}', px, py, pw, ph)
            _emit_sub_anchor(out, emitted_anchors, it_id, px, py, pw, ph)
        elif raw_id:
            _emit_sub_anchor(out, emitted_anchors, f'{raw_id}.{idx}', px, py, pw, ph)

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(tot_w, 2), 'h': round(tot_h, 2)})
    return out


# ───────────────────────── 14. Conversion / Pipeline Funnel (`funnel`) ─────────────────────────
_FUNNEL_COLORS = ('l4', 'l3', 'l6', 'node', 'heap', 'l7')


def m_funnel(e, ctx):
    """Multi-stage conversion / pipeline funnel with tapered trapezoids and auto-computed conversion rates."""
    x, y = float(e['x']), float(e['y'])
    raw_id = e.get('id')
    pid = raw_id or f'funnel@{x:.0f},{y:.0f}'
    stages = [st for st in (e.get('stages') or []) if isinstance(st, dict)]
    if not stages:
        return [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': 320, 'h': 120}]

    fs = int(e.get('size', 15))
    title = e.get('title')
    title_h = 34.0 if title else 0.0
    show_rates = bool(e.get('showRates', True))
    unit = str(e.get('unit') or '')

    # Parse numeric values for proportional width & conversion rate computation
    num_vals: list[float | None] = []
    for st in stages:
        v = st.get('value')
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0:
            num_vals.append(float(v))
        else:
            num_vals.append(None)

    rates: list[float | None] = []
    for i in range(len(stages) - 1):
        va, vb = num_vals[i], num_vals[i + 1]
        if show_rates and va is not None and vb is not None and va > 0:
            rates.append(100.0 * vb / va)
        else:
            rates.append(None)
    has_any_rate = any(r is not None for r in rates)
    has_any_note = any(bool(st.get('note')) for st in stages)

    max_note_w = max((_est_w(str(st.get('note') or ''), 13) for st in stages), default=0.0)
    rate_col_w = round(max(118.0, min(176.0, max_note_w + 26.0))) if (has_any_rate or has_any_note) else 0.0

    # Ensure funnel top width fits widest label + value even at narrowest stage
    max_stage_txt_w = 0.0
    for st in stages:
        lab = str(st.get('label') or st.get('text') or '')
        val_s = (_fmt_metric_val(st.get('value')) + unit) if st.get('value') is not None else ''
        max_stage_txt_w = max(max_stage_txt_w, _est_w(lab, max(13, fs - 1)), _est_w(val_s, fs + 2))

    req_w = float(e.get('w', 460.0))
    funnel_w = max(260.0, req_w - rate_col_w, round(max_stage_txt_w + 56.0))
    tot_w = funnel_w + rate_col_w
    cx = x + funnel_w / 2.0

    n = len(stages)
    has_val_and_lab = any(st.get('value') is not None and (st.get('label') or st.get('text')) for st in stages)
    default_sh = 56.0 if has_val_and_lab else 44.0
    sgap = 12.0 if has_any_rate else 8.0
    if e.get('h') is not None:
        avail_h = max(default_sh * n, float(e['h']) - title_h - sgap * max(n - 1, 0))
        stage_h = max(44.0, avail_h / n)
    else:
        stage_h = default_sh

    # Tapered widths (clamped to min width so labels never overflow)
    min_top_w = min(funnel_w * 0.84, max(140.0, round(max_stage_txt_w + 36.0)))
    v0 = num_vals[0] if (num_vals and num_vals[0] and num_vals[0] > 0) else None
    all_pos_nums = v0 is not None and all(v is not None and v >= 0 for v in num_vals)

    w_tops: list[float] = []
    for i in range(n):
        lin = 1.0 - (i / max(n - 1, 1)) if n > 1 else 1.0
        if all_pos_nums:
            ratio_v = max(0.0, min(1.0, (num_vals[i] / v0) ** 0.45))
            r_eff = 0.55 * ratio_v + 0.45 * lin
        else:
            r_eff = 0.48 + 0.52 * lin
        w_tops.append(round(min_top_w + (funnel_w - min_top_w) * r_eff, 2))
    # Enforce monotonically non-increasing top widths for a clean funnel silhouette
    for i in range(1, n):
        if w_tops[i] > w_tops[i - 1]:
            w_tops[i] = w_tops[i - 1]
    w_bots = [w_tops[i + 1] for i in range(n - 1)] + [round(max(min_top_w * 0.84, w_tops[-1] * 0.84), 2)]

    # Identify steepest drop-off rate to accent in `err`
    valid_rates = [(i, r) for i, r in enumerate(rates) if r is not None]
    min_rate_idx = min(valid_rates, key=lambda pair: pair[1])[0] if len(valid_rates) >= 2 else -1

    out = []
    cur_y = y
    if title:
        out.append({'t': 'text', 'x': x, 'y': cur_y, 'text': str(title), 'size': fs + 2,
                    'color': e.get('titleColor', 'ink')})
        cur_y += title_h

    rate_x = round(x + funnel_w + 18.0, 2)
    emitted_anchors: set[str] = {pid}

    for i, st in enumerate(stages):
        wt = w_tops[i]
        wb = w_bots[i]
        sy = round(cur_y + i * (stage_h + sgap), 2)
        exp_col = 'color' in st or 'fill' in st
        sc = st.get('color') or _FUNNEL_COLORS[i % len(_FUNNEL_COLORS)]
        sf = st.get('fill') or _safe_fill_tok(sc, 'soft')

        pts = [
            [round(cx - wt / 2.0, 2), sy],
            [round(cx + wt / 2.0, 2), sy],
            [round(cx + wb / 2.0, 2), round(sy + stage_h, 2)],
            [round(cx - wb / 2.0, 2), round(sy + stage_h, 2)],
        ]
        out.append({
            't': 'line', 'id': f'{pid}~gly~st{i}', 'points': pts,
            'closed': True, 'smooth': False, 'color': sc, 'fill': sf,
            'fillStyle': e.get('fillStyle', 'solid'), 'weight': 1.8, '_no_accent': not exp_col,
        })

        lab = str(st.get('label') or st.get('text') or '')
        raw_val_s = _fmt_metric_val(st.get('value'))
        has_val = bool(raw_val_s)
        val_s = (raw_val_s + unit) if has_val else ''
        tc = _text_on_fill(sf, st.get('textColor'))
        inner_w = max(80.0, wb - 14.0)

        if has_val and lab:
            val_sz = fs + 2
            lab_sz = max(13, fs - 1)
            out.append(ctx['khung']({
                'x': round(cx - inner_w / 2.0, 2), 'y': round(sy + 5.0, 2),
                'w': round(inner_w, 2), 'h': round(stage_h * 0.46, 2),
                'text': _trunc_text(val_s, inner_w, val_sz), 'size': val_sz, 'color': tc,
            }))
            out.append(ctx['khung']({
                'x': round(cx - inner_w / 2.0, 2), 'y': round(sy + stage_h * 0.50, 2),
                'w': round(inner_w, 2), 'h': round(stage_h * 0.44, 2),
                'text': _trunc_text(lab, inner_w, lab_sz), 'size': lab_sz, 'color': tc, 'opacity': 85,
            }))
        elif has_val or lab:
            disp = val_s if has_val else lab
            out.append(ctx['khung']({
                'x': round(cx - inner_w / 2.0, 2), 'y': round(sy + 4.0, 2),
                'w': round(inner_w, 2), 'h': round(stage_h - 8.0, 2),
                'text': _trunc_text(disp, inner_w, fs), 'size': fs, 'color': tc,
            }))

        # Optional right-side note for this stage (aligned cleanly with stage center)
        note = str(st.get('note') or '').strip()
        if note:
            mid_edge_x = cx + (wt + wb) / 4.0
            note_y = round(sy + stage_h / 2.0 - 9.0, 2)
            out.append({
                't': 'line', 'id': f'{pid}~gly~nl{i}',
                'points': [[round(mid_edge_x + 6.0, 2), round(sy + stage_h / 2.0, 2)],
                           [round(rate_x - 6.0, 2), round(sy + stage_h / 2.0, 2)]],
                'color': 'line', 'dotted': True, 'weight': 1, 'under': True,
            })
            out.append({
                't': 'text', 'id': f'{pid}~gly~nt{i}',
                'x': rate_x, 'y': note_y,
                'text': _trunc_text(note, max(60.0, rate_col_w - 22.0), 13),
                'size': 13, 'color': 'muted',
            })

        # Conversion rate pill between stage i and stage i+1
        if i < n - 1 and rates[i] is not None:
            pct = rates[i]
            pct_str = f'{pct:.1f}%' if (pct < 10.0 and abs(pct - round(pct)) >= 0.05) else f'{pct:.0f}%'
            is_drop = (i == min_rate_idx)
            r_col = 'err' if is_drop else 'muted'
            r_fill = 'err' if is_drop else 'soft'
            mid_y = round(sy + stage_h + sgap / 2.0, 2)
            edge_x = round(cx + wb / 2.0 + 6.0, 2)
            pill_w = max(54.0, round(_est_w(pct_str, 13) + 18.0, 1))
            pill_h = 22.0
            out.append({
                't': 'line', 'id': f'{pid}~gly~rl{i}',
                'points': [[edge_x, mid_y], [round(rate_x - 4.0, 2), mid_y]],
                'color': r_col, 'dotted': True, 'weight': 1.2, 'under': True, '_no_accent': True,
            })
            out.extend(_pill_pair(
                ctx, f'{pid}~gly~rp{i}', rate_x, round(mid_y - pill_h / 2.0, 2), pill_w, pill_h,
                pct_str, 13, r_col, r_fill, text_color='ink', weight=1.3, no_accent=True, chart=True,
            ))

        # Per-stage anchors
        anc_x = cx - wt / 2.0
        if raw_id:
            _emit_sub_anchor(out, emitted_anchors, f'{raw_id}.{i}', anc_x, sy, wt, stage_h)
        st_id = st.get('id')
        if isinstance(st_id, str) and st_id:
            _emit_sub_anchor(out, emitted_anchors, st_id, anc_x, sy, wt, stage_h)
            if raw_id and not st_id.startswith(f'{raw_id}.'):
                _emit_sub_anchor(out, emitted_anchors, f'{raw_id}.{st_id}', anc_x, sy, wt, stage_h)

    tot_h = title_h + n * stage_h + max(n - 1, 0) * sgap
    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(tot_w, 2), 'h': round(tot_h, 2)})
    return out


# ───────────────────────── 15. Distributed Trace Waterfall (`trace`) ─────────────────────────
_TRACE_SVC_COLORS = ('l4', 'l3', 'l6', 'node', 'heap', 'l7')


def m_trace(e, ctx):
    """Distributed tracing / OpenTelemetry span waterfall with time ticks, nested tree, and error highlights."""
    x, y = float(e['x']), float(e['y'])
    raw_id = e.get('id')
    pid = raw_id or f'trace@{x:.0f},{y:.0f}'
    spans = [sp for sp in (e.get('spans') or []) if isinstance(sp, dict)]
    if not spans:
        return [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': 400, 'h': 100}]

    fs = int(e.get('size', 14))
    title = e.get('title')
    unit = str(e.get('unit') or 'ms')
    raw_row_h = e.get('rowH', 34.0)
    row_h = max(18.0, float(raw_row_h)) if _is_finite_real(raw_row_h) else 34.0
    hdr_h = 28.0
    indent_px = 14.0

    # Derive total duration (guard finite non-negative start & duration for direct Python callers)
    max_end = max(
        (_safe_nonneg_float(sp.get('start', 0.0)) + _safe_nonneg_float(sp.get('duration', 0.0)) for sp in spans),
        default=1.0,
    )
    raw_tot = _safe_pos_float(e.get('totalMs'))
    total_ms = raw_tot if raw_tot is not None else max(max_end, 1.0)
    if not math.isfinite(total_ms) or total_ms <= 0:
        total_ms = 1.0

    # Build display labels using `service: op` (NEVER middle dot character)
    disp_labels: list[str] = []
    max_lab_need = 140.0
    for sp in spans:
        svc = str(sp.get('service') or '').strip()
        op = str(sp.get('op') or sp.get('label') or '').strip()
        lab = f'{svc}: {op}' if (svc and op) else (svc or op or 'span')
        disp_labels.append(lab)
        depth = _safe_nonneg_int(sp.get('depth', 0))
        max_lab_need = max(max_lab_need, depth * indent_px + _est_w(lab, fs) + 34.0)

    raw_w = e.get('w', 680.0)
    req_w = max(240.0, float(raw_w)) if _is_finite_real(raw_w) else 680.0
    max_lw = max(80.0, req_w - 120.0)
    if e.get('labelW') is not None and _is_finite_real(e['labelW']):
        label_w = max(80.0, min(float(e['labelW']), max_lw))
    else:
        auto_lw = round(max(168.0, min(max_lab_need, max(220.0, req_w * 0.44))))
        label_w = max(80.0, min(auto_lw, max_lw))
    tot_w = max(req_w, label_w + 120.0)
    chart_x = x + label_w
    chart_w = max(120.0, tot_w - label_w)

    out = []
    cur_y = y
    if title:
        out.append({'t': 'text', 'x': x, 'y': cur_y, 'text': str(title), 'size': fs + 3,
                    'color': e.get('titleColor', 'ink')})
        cur_y += 32.0

    hdr_y = cur_y
    body_y = hdr_y + hdr_h
    body_h = len(spans) * row_h
    bot_y = body_y + body_h

    # Frame, header band, vertical separator (use `muted` for crisp >=4.5:1 WCAG AA in Light & Dark)
    out.append({'t': 'box', 'id': f'{pid}~gly~frame', 'x': x, 'y': hdr_y, 'w': tot_w, 'h': bot_y - hdr_y,
                'sharp': True, 'color': 'muted', 'weight': 1.5, 'under': True})
    out.append({'t': 'box', 'id': f'{pid}~gly~hdrbg', 'x': x, 'y': hdr_y, 'w': tot_w, 'h': hdr_h,
                'sharp': True, 'color': 'muted', 'fill': 'soft', 'weight': 1.2, 'under': True})
    out.append({'t': 'line', 'id': f'{pid}~gly~csep', 'points': [[chart_x, hdr_y], [chart_x, bot_y]],
                'color': 'muted', 'weight': 1.2, 'under': True})
    out.append({'t': 'text', 'x': x + 10.0, 'y': hdr_y + 6.0, 'text': 'Service / Operation',
                'size': 13, 'color': 'muted'})

    # Time axis ticks (0%, 25%, 50%, 75%, 100%) + crisp dashed vertical gridlines
    for ti in range(5):
        frac = ti / 4.0
        gx = round(chart_x + chart_w * frac, 2)
        if 0 < ti < 4:
            out.append({'t': 'line', 'id': f'{pid}~gly~gv{ti}',
                        'points': [[gx, body_y], [gx, bot_y]],
                        'color': 'muted', 'dashed': True, 'weight': 1, 'opacity': 75, 'under': True})
        tk_txt = f'{_fmt_num(total_ms * frac)}{unit}'
        al = 'left' if ti == 0 else ('right' if ti == 4 else 'center')
        ox = gx + 4.0 if ti == 0 else (gx - 4.0 if ti == 4 else gx)
        out.append({'t': 'text', 'id': f'{pid}~tick~{ti}', 'x': ox, 'y': hdr_y + 6.0,
                    'text': tk_txt, 'size': 12, 'color': 'muted', 'align': al})

    # Assign stable per-service palette colors
    svc_color_map: dict[str, str] = {}
    emitted_anchors: set[str] = {pid}

    for i, sp in enumerate(spans):
        ry = round(body_y + i * row_h, 2)
        if i % 2 == 1:
            out.append({'t': 'box', 'id': f'{pid}~gly~zb{i}',
                        'x': round(x + 1.0, 2), 'y': ry, 'w': round(tot_w - 2.0, 2), 'h': row_h,
                        'sharp': True, 'ghost': True, 'fill': 'soft', 'under': True})

        svc = str(sp.get('service') or f'svc{i}')
        if svc not in svc_color_map:
            svc_color_map[svc] = _TRACE_SVC_COLORS[len(svc_color_map) % len(_TRACE_SVC_COLORS)]

        status = str(sp.get('status') or 'ok').strip().lower()
        exp_col = 'color' in sp or 'fill' in sp or status in ('error', 'warn')
        if status == 'error':
            sc = sp.get('color', 'err')
            sf = sp.get('fill', 'err')
        elif status == 'warn':
            sc = sp.get('color', 'warn')
            sf = sp.get('fill', 'warn')
        else:
            sc = sp.get('color') or svc_color_map[svc]
            sf = sp.get('fill') or _safe_fill_tok(sc, 'l4')

        # Left column: depth tree tick + colored dot + flush-left truncated service/op label
        depth = _safe_nonneg_int(sp.get('depth', 0))
        ind_x = x + 10.0 + min(depth * indent_px, max(0.0, label_w - 90.0))
        if depth > 0:
            tick_x = ind_x - 8.0
            mid_ry = round(ry + row_h / 2.0, 2)
            out.append({'t': 'line', 'id': f'{pid}~gly~tr{i}',
                        'points': [[tick_x, round(ry + 2.0, 2)], [tick_x, mid_ry], [ind_x - 2.0, mid_ry]],
                        'color': 'muted', 'weight': 1.2, 'under': True})

        dot_y = round(ry + (row_h - 8.0) / 2.0, 2)
        out.append({'t': 'box', 'id': f'{pid}~gly~dt{i}', 'x': round(ind_x, 2), 'y': dot_y,
                    'w': 8, 'h': 8, 'sharp': True, 'rough': 0, 'color': sc, 'fill': sf,
                    'weight': 1.3, 'chart': True, '_no_accent': not exp_col})

        lab_x = round(ind_x + 13.0, 2)
        lab_budget = max(40.0, (chart_x - 10.0) - lab_x)
        lab_txt = _trunc_text(disp_labels[i], lab_budget, fs)
        lab_col = 'err' if status == 'error' else 'ink'
        out.append({
            't': 'text', 'id': f'{pid}~gly~lb{i}',
            'x': lab_x, 'y': round(ry + (row_h - fs * 1.32) / 2.0, 2),
            'text': lab_txt, 'size': fs, 'color': lab_col, 'align': 'left',
        })

        # Right timeline column: scaled horizontal span bar
        st_ms = _safe_nonneg_float(sp.get('start', 0.0))
        dur_ms = _safe_nonneg_float(sp.get('duration', 0.0))
        pad_l = 4.0
        usable_w = max(40.0, chart_w - 8.0)
        bx = chart_x + pad_l + min(1.0, st_ms / total_ms) * usable_w
        raw_bw = (dur_ms / total_ms) * usable_w
        bw = max(8.0, min(raw_bw, (chart_x + chart_w - 4.0) - bx))
        if bx + bw > chart_x + chart_w - 4.0:
            bx = max(chart_x + pad_l, chart_x + chart_w - 4.0 - bw)
        bh = min(20.0, max(14.0, row_h - 12.0))
        by = round(ry + (row_h - bh) / 2.0, 2)

        out.append({
            't': 'box', 'id': f'{pid}~gly~sp{i}',
            'x': round(bx, 2), 'y': by, 'w': round(bw, 2), 'h': round(bh, 2),
            'color': sc, 'fill': sf, 'weight': 1.5, 'chart': True, '_no_accent': not exp_col,
        })

        # Duration (+ optional status/note) label positioned inside, right, or left of bar without clipping
        dur_str = f'{_fmt_num(dur_ms)}{unit}'
        if status == 'error':
            dur_str = f'{dur_str} [ERR]'
        elif sp.get('note'):
            dur_str = f"{dur_str} ({str(sp['note']).strip()})"

        dur_sz = 12
        dur_w = _est_w(dur_str, dur_sz)
        right_room = (chart_x + chart_w - 6.0) - (bx + bw + 6.0)
        left_room = (bx - 6.0) - (chart_x + 6.0)
        if bw >= dur_w + 14.0:
            out.append(ctx['khung']({
                'x': round(bx, 2), 'y': round(by - 3.0, 2), 'w': round(bw, 2), 'h': round(bh + 6.0, 2),
                'text': dur_str, 'size': dur_sz, 'color': _text_on_fill(sf),
            }))
        elif right_room >= dur_w + 2.0:
            out.append({
                't': 'text', 'id': f'{pid}~gly~du{i}',
                'x': round(bx + bw + 6.0, 2), 'y': round(by + (bh - 15.0) / 2.0, 2),
                'text': dur_str, 'size': dur_sz,
                'color': 'err' if status == 'error' else 'muted', 'align': 'left',
            })
        elif left_room >= dur_w + 2.0:
            out.append({
                't': 'text', 'id': f'{pid}~gly~du{i}',
                'x': round(bx - 6.0, 2), 'y': round(by + (bh - 15.0) / 2.0, 2),
                'text': dur_str, 'size': dur_sz,
                'color': 'err' if status == 'error' else 'muted', 'align': 'right',
            })
        else:
            # Compact fallback with just duration if note didn't fit
            short_dur = f'{_fmt_num(dur_ms)}{unit}'
            if bw >= _est_w(short_dur, dur_sz) + 10.0:
                out.append(ctx['khung']({
                    'x': round(bx, 2), 'y': round(by - 3.0, 2), 'w': round(bw, 2), 'h': round(bh + 6.0, 2),
                    'text': short_dur, 'size': dur_sz, 'color': _text_on_fill(sf),
                }))
            elif right_room >= _est_w(short_dur, dur_sz):
                out.append({
                    't': 'text', 'id': f'{pid}~gly~du{i}',
                    'x': round(bx + bw + 6.0, 2), 'y': round(by + (bh - 15.0) / 2.0, 2),
                    'text': short_dur, 'size': dur_sz, 'color': 'muted', 'align': 'left',
                })

        # Per-span anchors (covering span bar)
        if raw_id:
            _emit_sub_anchor(out, emitted_anchors, f'{raw_id}.{i}', bx, by, max(bw, 16.0), bh)
        sp_id = sp.get('id')
        if isinstance(sp_id, str) and sp_id:
            _emit_sub_anchor(out, emitted_anchors, sp_id, bx, by, max(bw, 16.0), bh)
            if raw_id and not sp_id.startswith(f'{raw_id}.'):
                _emit_sub_anchor(out, emitted_anchors, f'{raw_id}.{sp_id}', bx, by, max(bw, 16.0), bh)

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(tot_w, 2), 'h': round(bot_y - y, 2)})
    return out


# ───────────────────────── 16. Weighted Flow Sankey (`sankey`) ─────────────────────────
_SANKEY_COLORS = ('l4', 'l3', 'l6', 'node', 'heap', 'l7', 'warn', 'err')


def m_sankey(e, ctx):
    """Multi-column weighted flow diagram with smooth Bezier ribbons and proportional node bars."""
    x, y = float(e['x']), float(e['y'])
    raw_id = e.get('id')
    pid = raw_id or f'sankey@{x:.0f},{y:.0f}'
    # Deduplicate node IDs preserving first-seen order for direct Python callers
    nodes: list[dict] = []
    seen_nids: set[str] = set()
    for nd in (e.get('nodes') or []):
        if not isinstance(nd, dict) or not nd.get('id'):
            continue
        nid = str(nd['id'])
        if nid in seen_nids:
            continue
        seen_nids.add(nid)
        nodes.append(nd)
    flows = [fl for fl in (e.get('flows') or []) if isinstance(fl, dict) and _safe_pos_float(fl.get('value')) is not None]
    if not nodes:
        return [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': 360, 'h': 200}]

    fs = int(e.get('size', 14))
    title = e.get('title')
    title_h = 34.0 if title else 0.0
    unit = str(e.get('unit') or '')
    raw_nw = e.get('nodeW', 22.0)
    node_w = max(8.0, float(raw_nw)) if _is_finite_real(raw_nw) else 22.0
    req_w = float(e.get('w', 660.0))
    req_h = float(e.get('h', 360.0))

    # Group nodes by column index
    cols_map: dict[int, list[dict]] = {}
    node_by_id: dict[str, dict] = {}
    for ni, nd in enumerate(nodes):
        nid = str(nd['id'])
        node_by_id[nid] = nd
        raw_col = nd.get('col', 0)
        c_idx = raw_col if (isinstance(raw_col, int) and not isinstance(raw_col, bool)) else 0
        cols_map.setdefault(c_idx, []).append(nd)
    cols_sorted = sorted(cols_map.keys())
    n_cols = len(cols_sorted)

    # Compute node throughput values = max(in_sum, out_sum)
    in_sum: dict[str, float] = {nid: 0.0 for nid in node_by_id}
    out_sum: dict[str, float] = {nid: 0.0 for nid in node_by_id}
    valid_flows: list[dict] = []
    for fl in flows:
        u, v = str(fl.get('from', '')), str(fl.get('to', ''))
        val = _safe_pos_float(fl.get('value'))
        if u in node_by_id and v in node_by_id and val is not None:
            out_sum[u] += val
            in_sum[v] += val
            valid_flows.append(fl)
    node_val = {nid: max(in_sum[nid], out_sum[nid], 1.0) for nid in node_by_id}

    def _node_parts(nd: dict) -> tuple[str, str]:
        lab = str(nd.get('label') or nd.get('text') or nd['id'])
        val_s = _fmt_metric_val(node_val[str(nd['id'])]) + (f' {unit}' if unit and not unit.startswith('%') else unit)
        return lab, val_s

    def _node_need_w(nd: dict) -> float:
        lab, val_s = _node_parts(nd)
        return max(_est_w(lab, fs), _est_w(val_s, max(12, fs - 1)))

    # Reserve left & right label gutters outside outer node bars so edge labels never overlap ribbons or truncate
    first_col_nodes = cols_map[cols_sorted[0]]
    last_col_nodes = cols_map[cols_sorted[-1]] if n_cols > 1 else []
    left_lab_w = round(max([_node_need_w(nd) for nd in first_col_nodes] + [72.0]) + 18.0)
    left_lab_w = min(left_lab_w, 168.0)
    right_lab_w = round(max([_node_need_w(nd) for nd in last_col_nodes] + [72.0]) + 18.0) if last_col_nodes else 0.0
    right_lab_w = min(right_lab_w, 168.0)

    inner_min = max(180.0, (n_cols - 1) * 140.0 + node_w)
    tot_w = max(req_w, left_lab_w + inner_min + right_lab_w)
    inner_x = x + left_lab_w
    inner_w = tot_w - left_lab_w - right_lab_w

    col_x: dict[int, float] = {}
    if n_cols == 1:
        col_x[cols_sorted[0]] = inner_x + (inner_w - node_w) / 2.0
    else:
        span_x = max(node_w, inner_w - node_w)
        for ci, c_key in enumerate(cols_sorted):
            col_x[c_key] = inner_x + span_x * (ci / (n_cols - 1))

    plot_y = y + title_h + 6.0
    plot_h = max(180.0, req_h - title_h - 14.0)
    node_gap = 18.0
    min_node_h = 20.0

    # Determine unified vertical scale across columns so ribbon heights match both endpoints
    scales = []
    for c_key in cols_sorted:
        cnodes = cols_map[c_key]
        avail = max(40.0, plot_h - node_gap * max(len(cnodes) - 1, 0))
        tot_v = sum(node_val[str(nd['id'])] for nd in cnodes)
        scales.append(avail / max(tot_v, 1e-6))
    px_per_unit = min(scales) if scales else 1.0

    # Precompute all column heights & final plot_h BEFORE centering so every column centers on the exact same plot_h
    col_heights: dict[int, list[float]] = {}
    col_tot_heights: dict[int, float] = {}
    for c_key in cols_sorted:
        cnodes = cols_map[c_key]
        heights = [max(min_node_h, round(node_val[str(nd['id'])] * px_per_unit, 2)) for nd in cnodes]
        col_heights[c_key] = heights
        col_tot_heights[c_key] = sum(heights) + node_gap * max(len(cnodes) - 1, 0)
    if col_tot_heights:
        plot_h = max(plot_h, max(col_tot_heights.values()))

    # Layout node rectangles centered vertically per column against unified plot_h
    node_geom: dict[str, tuple[float, float, float, float, str, str, bool]] = {}  # id -> (nx, ny, nw, nh, col, fill, exp)
    for ci, c_key in enumerate(cols_sorted):
        cnodes = cols_map[c_key]
        heights = col_heights[c_key]
        col_tot_h = col_tot_heights[c_key]
        cy_cur = plot_y + max(0.0, (plot_h - col_tot_h) / 2.0)
        for ni, (nd, nh) in enumerate(zip(cnodes, heights)):
            nid = str(nd['id'])
            exp_col = 'color' in nd or 'fill' in nd
            nc = nd.get('color') or _SANKEY_COLORS[(ci * 3 + ni) % len(_SANKEY_COLORS)]
            nf = nd.get('fill') or _safe_fill_tok(nc, 'l4')
            node_geom[nid] = (round(col_x[c_key], 2), round(cy_cur, 2), node_w, nh, nc, nf, exp_col)
            cy_cur += nh + node_gap

    out = []
    if title:
        out.append({'t': 'text', 'x': x, 'y': y, 'text': str(title), 'size': fs + 2,
                    'color': e.get('titleColor', 'ink')})

    # Order flows cleanly to minimize ribbon crossings (by source y, then target y)
    ordered_flows = sorted(
        enumerate(valid_flows),
        key=lambda pair: (node_geom[str(pair[1]['from'])][1], node_geom[str(pair[1]['to'])][1], pair[0]),
    )
    out_cursor = {nid: node_geom[nid][1] for nid in node_geom}
    in_cursor = {nid: node_geom[nid][1] for nid in node_geom}

    # Pre-sort target port allocation by source y so incoming ports also never twist unnecessarily
    in_order_by_dst: dict[str, list[tuple[int, float]]] = {nid: [] for nid in node_geom}
    for orig_i, fl in ordered_flows:
        in_order_by_dst[str(fl['to'])].append((orig_i, node_geom[str(fl['from'])][1]))
    in_slot_y: dict[tuple[int, str], tuple[float, float]] = {}
    for dst_id, entries in in_order_by_dst.items():
        entries.sort(key=lambda pair: (pair[1], pair[0]))
        cur_iy = node_geom[dst_id][1]
        dst_h = node_geom[dst_id][3]
        dst_tot = max(in_sum[dst_id], node_val[dst_id], 1e-6)
        for orig_i, _ in entries:
            val = float(valid_flows[orig_i]['value'])
            fh = max(3.0, dst_h * (val / dst_tot))
            y1 = min(node_geom[dst_id][1] + dst_h, cur_iy + fh)
            in_slot_y[(orig_i, dst_id)] = (cur_iy, max(cur_iy + 2.0, y1))
            cur_iy = y1

    placed_fl_labels: list[tuple[float, float, float, float]] = []

    # Render ribbons first (under: True) so crisp node bars & labels sit cleanly on top
    for fi, (orig_i, fl) in enumerate(ordered_flows):
        u, v = str(fl['from']), str(fl['to'])
        val = float(fl['value'])
        ux, uy, uw, uh, u_col, u_fill, _ = node_geom[u]
        vx, vy, vw, vh, v_col, v_fill, _ = node_geom[v]

        src_tot = max(out_sum[u], node_val[u], 1e-6)
        sh = max(3.0, uh * (val / src_tot))
        sy0 = out_cursor[u]
        sy1 = min(uy + uh, sy0 + sh)
        sy1 = max(sy0 + 2.0, sy1)
        out_cursor[u] = sy1

        ty0, ty1 = in_slot_y[(orig_i, v)]
        sx = ux + uw
        tx = vx
        mx = (sx + tx) / 2.0

        top_curve = _cubic_pts((sx, sy0), (mx, sy0), (mx, ty0), (tx, ty0), steps=10)
        bot_curve = _cubic_pts((tx, ty1), (mx, ty1), (mx, sy1), (sx, sy1), steps=10)
        poly_pts = top_curve + bot_curve

        exp_fl = 'color' in fl or 'fill' in fl
        fc = fl.get('color') or u_col
        ff = fl.get('fill') or _safe_fill_tok(fc, u_fill)
        out.append({
            't': 'line', 'id': f'{pid}~gly~fl{fi}', 'points': poly_pts,
            'closed': True, 'smooth': False,
            'color': fc, 'fill': ff, 'fillStyle': 'solid',
            'weight': 1, 'opacity': 48, 'under': True, '_no_accent': not exp_fl,
        })

        fl_lab = str(fl.get('label') or '').strip()
        avg_thick = ((sy1 - sy0) + (ty1 - ty0)) / 2.0
        if fl_lab and avg_thick >= 16.0:
            lsz = 12
            lw = _est_w(fl_lab, lsz) + 6.0
            lh = 17.0
            lx = mx - lw / 2.0
            ly = (sy0 + sy1 + ty0 + ty1) / 4.0 - lh / 2.0
            if not any(lx < ox1 + 4 and lx + lw + 4 > ox0 and ly < oy1 + 3 and ly + lh + 3 > oy0
                       for ox0, oy0, ox1, oy1 in placed_fl_labels):
                placed_fl_labels.append((lx, ly, lx + lw, ly + lh))
                out.append({
                    't': 'text', 'id': f'{pid}~gly~fll{fi}',
                    'x': round(mx, 2), 'y': round(ly, 2),
                    'text': fl_lab, 'size': lsz, 'color': 'ink', 'align': 'center',
                })

    # Render node bars, labels, and anchors
    emitted_anchors: set[str] = {pid}
    placed_mid_pills: list[tuple[float, float, float, float]] = []
    for ci, c_key in enumerate(cols_sorted):
        is_first = (ci == 0)
        is_last = (ci == n_cols - 1 and n_cols > 1)
        for ni, nd in enumerate(cols_map[c_key]):
            nid = str(nd['id'])
            nx, ny, nw, nh, nc, nf, exp_col = node_geom[nid]
            out.append({
                't': 'box', 'id': f'{pid}~gly~nd{ci}_{ni}',
                'x': nx, 'y': ny, 'w': nw, 'h': nh, 'sharp': True, 'chart': True,
                'color': nc, 'fill': nf, 'weight': 1.8, '_no_accent': not exp_col,
            })

            lab_s, val_s = _node_parts(nd)
            val_sz = max(12, fs - 1)
            if is_first:
                two_h = fs * 1.3 + val_sz * 1.3
                ly0 = round(ny + (nh - two_h) / 2.0, 2)
                lx = round(nx - 10.0, 2)
                out.append({'t': 'text', 'id': f'{pid}~gly~nl{ci}_{ni}', 'x': lx, 'y': ly0,
                            'text': lab_s, 'size': fs, 'color': 'ink', 'align': 'right'})
                out.append({'t': 'text', 'id': f'{pid}~gly~nv{ci}_{ni}', 'x': lx, 'y': round(ly0 + fs * 1.3, 2),
                            'text': val_s, 'size': val_sz, 'color': 'muted', 'align': 'right'})
            elif is_last:
                two_h = fs * 1.3 + val_sz * 1.3
                ly0 = round(ny + (nh - two_h) / 2.0, 2)
                lx = round(nx + nw + 10.0, 2)
                out.append({'t': 'text', 'id': f'{pid}~gly~nl{ci}_{ni}', 'x': lx, 'y': ly0,
                            'text': lab_s, 'size': fs, 'color': 'ink', 'align': 'left'})
                out.append({'t': 'text', 'id': f'{pid}~gly~nv{ci}_{ni}', 'x': lx, 'y': round(ly0 + fs * 1.3, 2),
                            'text': val_s, 'size': val_sz, 'color': 'muted', 'align': 'left'})
            else:
                # Middle column: compact pill centered on node bar so it sits cleanly above ribbons
                short_lab = str(nd.get('label') or nd.get('text') or nid)
                psz = 12
                p_txt = _trunc_text(short_lab, 118.0, psz)
                pw = max(56.0, round(_est_w(p_txt, psz) + 16.0, 1))
                ph = 22.0
                px = round(nx + nw / 2.0 - pw / 2.0, 2)
                py = round(ny + nh / 2.0 - ph / 2.0, 2)
                for ox0, oy0, ox1, oy1 in placed_mid_pills:
                    if px < ox1 + 4 and px + pw + 4 > ox0 and py < oy1 + 4 and py + ph + 4 > oy0:
                        py = round(oy1 + 5.0, 2)
                placed_mid_pills.append((px, py, px + pw, py + ph))
                out.extend(_pill_pair(
                    ctx, f'{pid}~gly~mp{ci}_{ni}', px, py, pw, ph,
                    p_txt, psz, nc, 'soft', text_color='ink', weight=1.3, no_accent=True, chart=True,
                ))

            # Register node id anchor
            _emit_sub_anchor(out, emitted_anchors, nid, nx, ny, nw, nh)
            if raw_id and not nid.startswith(f'{raw_id}.'):
                _emit_sub_anchor(out, emitted_anchors, f'{raw_id}.{nid}', nx, ny, nw, nh)

    bot_y = max((ny + nh for _nx, ny, _nw, nh, *_ in node_geom.values()), default=plot_y + plot_h)
    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(tot_w, 2), 'h': round(bot_y - y, 2)})
    return out


# ───────────────────────── 17. Low-Fi UI Wireframe (`wireframe`) ─────────────────────────
_WIREFRAME_DEVICES = ('browser', 'mobile', 'tablet', 'modal')
_WIREFRAME_KINDS = ('nav', 'header', 'hero', 'sidebar', 'cards', 'form', 'table', 'chart', 'list', 'cta', 'footer', 'split')


def _wf_clamp_cols(
    raw_cols,
    default_cols: int,
    bw: float,
    *,
    cg: float = 8.0,
    min_col_w: float = 24.0,
    min_cols: int = 1,
) -> int:
    """Clamp wireframe section column count so every rendered column width stays strictly positive."""
    if isinstance(raw_cols, int) and not isinstance(raw_cols, bool) and raw_cols >= 1:
        cols = raw_cols
    elif isinstance(raw_cols, float) and math.isfinite(raw_cols) and raw_cols >= 1.0:
        cols = int(raw_cols)
    else:
        cols = default_cols
    max_cols = max(1, int((bw + cg) // (min_col_w + cg)))
    eff_min = min(min_cols, max_cols)
    return max(eff_min, min(cols, max_cols))


def _wf_block_default_h(blk: dict, device: str, avail_w: float | None = None) -> float:
    if blk.get('h') is not None and _is_finite_real(blk['h']):
        return max(26.0, float(blk['h']))
    kind = str(blk.get('kind', 'cards')).strip().lower()
    items = list(blk.get('items') or [])
    if kind in ('nav', 'header'):
        return 34.0
    if kind == 'footer':
        return 28.0
    if kind == 'hero':
        return 68.0 if device != 'mobile' else 62.0
    if kind == 'cta':
        return 42.0
    if kind == 'cards':
        def_cols = 2 if device == 'mobile' else min(max(len(items), 2), 3)
        if avail_w is not None:
            cols = _wf_clamp_cols(blk.get('cols'), def_cols, avail_w, cg=8.0, min_col_w=24.0, min_cols=1)
        else:
            raw_c = blk.get('cols')
            cols = raw_c if (isinstance(raw_c, int) and not isinstance(raw_c, bool) and raw_c >= 1) else def_cols
        n_rows = max(1, math.ceil(max(len(items), cols) / cols))
        return n_rows * 56.0 + max(0, n_rows - 1) * 8.0 + (22.0 if blk.get('label') or blk.get('text') else 0.0)
    if kind == 'form':
        n_f = max(2, len(items))
        return 22.0 + n_f * 28.0 + 30.0
    if kind == 'table':
        n_r = max(2, len(items))
        return 26.0 + n_r * 24.0 + (18.0 if blk.get('label') or blk.get('text') else 0.0)
    if kind == 'chart':
        return 84.0
    if kind == 'list':
        n_i = max(2, len(items))
        return 18.0 + n_i * 24.0 + (18.0 if blk.get('label') or blk.get('text') else 0.0)
    if kind == 'split':
        return 76.0
    if kind == 'sidebar':
        return max(120.0, 24.0 + len(items) * 26.0)
    return 56.0


def m_wireframe(e, ctx):
    """Low-fidelity UI / product wireframe mockup (browser, mobile, tablet, modal) with per-section anchors."""
    x, y = float(e['x']), float(e['y'])
    raw_id = e.get('id')
    pid = raw_id or f'wireframe@{x:.0f},{y:.0f}'
    device = str(e.get('device', 'browser')).strip().lower()
    if device not in _WIREFRAME_DEVICES:
        device = 'browser'

    fs = int(e.get('size', 14))
    c = e.get('color', 'ink')
    user_colored = 'color' in e or 'fill' in e
    title = str(e.get('title') or '')
    url = str(e.get('url') or '')
    sections = [s for s in (e.get('sections') or e.get('blocks') or []) if isinstance(s, dict)]

    default_w = 240.0 if device == 'mobile' else (420.0 if device == 'modal' else 460.0)
    default_h = 420.0 if device == 'mobile' else (280.0 if device == 'modal' else 320.0)
    w = max(180.0, float(e.get('w', default_w)))

    chrome_top = {'browser': 34.0, 'mobile': (44.0 if title else 28.0), 'tablet': 24.0, 'modal': 36.0}[device]
    chrome_bot = {'browser': 8.0, 'mobile': 22.0, 'tablet': 18.0, 'modal': 10.0}[device]
    pad_x = 12.0
    gap = 8.0

    # Partition sections into top full-width (nav/header), optional sidebar, main body, and bottom full-width (footer)
    top_secs, side_secs, main_secs, bot_secs = [], [], [], []
    for idx, sec in enumerate(sections):
        k = str(sec.get('kind', 'cards')).strip().lower()
        if k in ('nav', 'header') and not main_secs and not side_secs:
            top_secs.append((idx, sec))
        elif k == 'footer':
            bot_secs.append((idx, sec))
        elif k == 'sidebar' and device != 'mobile' and not side_secs:
            side_secs.append((idx, sec))
        else:
            main_secs.append((idx, sec))

    vw = w - 2.0 * pad_x
    sw_est = round(max(84.0, min(124.0, vw * 0.26)), 1) if side_secs else 0.0
    mw_est = (vw - sw_est - gap) if side_secs else vw

    top_h = sum(_wf_block_default_h(s, device, avail_w=vw) for _, s in top_secs) + gap * len(top_secs)
    bot_h = sum(_wf_block_default_h(s, device, avail_w=vw) for _, s in bot_secs) + gap * len(bot_secs)
    main_h = sum(_wf_block_default_h(s, device, avail_w=mw_est) for _, s in main_secs) + gap * max(0, len(main_secs) - 1)
    side_h = _wf_block_default_h(side_secs[0][1], device, avail_w=sw_est) if side_secs else 0.0
    mid_h = max(main_h, side_h)
    needed_h = chrome_top + 10.0 + top_h + mid_h + (gap if (mid_h > 0 and bot_secs) else 0.0) + bot_h + chrome_bot + 10.0
    h = max(float(e.get('h', default_h)), round(needed_h, 1))

    out = []
    # Outer device frame
    out.append({
        't': 'box', 'id': f'{pid}~gly~frame', 'x': x, 'y': y, 'w': w, 'h': h,
        'sharp': False, 'color': c, 'fill': e.get('fill'), 'weight': 2, '_no_accent': not user_colored,
    })

    # Device chrome details
    if device == 'browser':
        out.append({'t': 'box', 'id': f'{pid}~gly~bar', 'x': x, 'y': y, 'w': w, 'h': chrome_top,
                    'sharp': True, 'color': c, 'fill': 'soft', 'weight': 1.4, '_no_accent': True})
        for di, dc in enumerate(('err', 'warn', 'node')):
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~dot{di}',
                        'x': x + 12 + di * 14, 'y': y + 13, 'w': 8, 'h': 8,
                        'color': dc, 'fill': dc, 'rough': 0, 'weight': 1, '_no_accent': True})
        url_x = x + 60.0
        url_w = max(80.0, w - 74.0)
        out.append({'t': 'box', 'id': f'{pid}~gly~url', 'x': url_x, 'y': y + 6, 'w': url_w, 'h': 22,
                    'color': 'muted', 'weight': 1.2, 'rough': 0, '_no_accent': True})
        url_txt = url or title or 'https://app.example.com'
        out.append({
            't': 'text', 'id': f'{pid}~gly~urlt',
            'x': round(url_x + 10.0, 2), 'y': round(y + 9.0, 2),
            'text': _trunc_text(url_txt, url_w - 20, 12), 'size': 12, 'color': 'muted', 'align': 'left',
        })
    elif device == 'mobile':
        # Top notch pill + optional status title + bottom home bar
        nw = 64.0
        out.append({'t': 'box', 'id': f'{pid}~gly~notch', 'x': round(x + (w - nw) / 2.0, 2), 'y': y + 8,
                    'w': nw, 'h': 8, 'color': 'muted', 'fill': 'soft', 'weight': 1.2, 'rough': 0, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~home',
                    'points': [[round(x + w * 0.34, 2), round(y + h - 10.0, 2)],
                               [round(x + w * 0.66, 2), round(y + h - 10.0, 2)]],
                    'color': 'muted', 'weight': 3, '_no_accent': True})
        if title:
            out.append(ctx['khung']({
                'x': x + 10.0, 'y': y + 20.0, 'w': w - 20.0, 'h': 22.0,
                'text': _trunc_text(title, w - 24.0, 13), 'size': 13,
                'color': e.get('titleColor', 'ink'),
            }))
    elif device == 'tablet':
        out.append({'t': 'line', 'id': f'{pid}~gly~tsep',
                    'points': [[x, y + chrome_top], [x + w, y + chrome_top]],
                    'color': 'muted', 'weight': 1.2, '_no_accent': True})
        if title or url:
            out.append({'t': 'text', 'x': x + 12, 'y': y + 4, 'text': _trunc_text(title or url, w - 24, 12),
                        'size': 12, 'color': 'muted'})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~tbtn', 'x': round(x + w / 2.0 - 4.0, 2),
                    'y': round(y + h - 13.0, 2), 'w': 8, 'h': 8, 'color': 'muted', 'weight': 1.2, 'rough': 0})
    else:  # modal
        out.append({'t': 'box', 'id': f'{pid}~gly~mhdr', 'x': x, 'y': y, 'w': w, 'h': chrome_top,
                    'sharp': True, 'color': c, 'fill': 'soft', 'weight': 1.4, '_no_accent': True})
        out.append({
            't': 'text', 'id': f'{pid}~gly~mtit',
            'x': round(x + 12.0, 2), 'y': round(y + (chrome_top - fs * 1.3) / 2.0, 2),
            'text': _trunc_text(title or 'Dialog', w - 50, fs), 'size': fs, 'color': 'ink', 'align': 'left',
        })
        cx_x, cx_y = x + w - 22.0, y + 12.0
        out.append({'t': 'line', 'id': f'{pid}~gly~mx0', 'points': [[cx_x, cx_y], [cx_x + 10, cx_y + 10]],
                    'color': 'muted', 'weight': 1.6})
        out.append({'t': 'line', 'id': f'{pid}~gly~mx1', 'points': [[cx_x + 10, cx_y], [cx_x, cx_y + 10]],
                    'color': 'muted', 'weight': 1.6})

    emitted_anchors: set[str] = {pid}

    def _render_section(sec_idx: int, sec: dict, bx: float, by: float, bw: float, bh: float):
        kind = str(sec.get('kind', 'cards')).strip().lower()
        exp_col = 'color' in sec or 'fill' in sec
        sc = sec.get('color') or ('l4' if kind in ('hero', 'cta') else 'muted')
        sf = sec.get('fill') if 'fill' in sec else (
            _safe_fill_tok(sc, 'l4') if kind in ('hero', 'cta') else 'soft'
        )
        lab = str(sec.get('label') or sec.get('text') or '')
        items = [str(it) for it in (sec.get('items') or [])]
        tc = _text_on_fill(sf)

        if kind in ('nav', 'header'):
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': sc, 'fill': sf, 'weight': 1.3, 'rough': 0, '_no_accent': not exp_col})
            brand = lab or 'App'
            b_w = min(bw * 0.42, _est_w(brand, 13) + 14.0)
            out.append({
                't': 'text', 'id': f'{pid}~gly~s{sec_idx}nb',
                'x': round(bx + 10.0, 2), 'y': round(by + (bh - 13 * 1.3) / 2.0, 2),
                'text': _trunc_text(brand, b_w, 13), 'size': 13, 'color': tc, 'align': 'left',
            })
            if items:
                nav_str = '   '.join(items)
                avail_nav = max(30.0, bw - b_w - 28.0)
                out.append({
                    't': 'text', 'id': f'{pid}~gly~s{sec_idx}ni',
                    'x': round(bx + bw - 10.0, 2), 'y': round(by + (bh - 12 * 1.3) / 2.0, 2),
                    'text': _trunc_text(nav_str, avail_nav, 12), 'size': 12,
                    'color': _secondary_on_fill(sf)[0], 'align': 'right',
                })
        elif kind == 'hero':
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': sc, 'fill': sf, 'weight': 1.6, '_no_accent': not exp_col})
            h_txt = lab or 'Hero Banner'
            sub_txt = '  |  '.join(items) if items else ''
            if sub_txt:
                out.append(ctx['khung']({
                    'x': bx + 10, 'y': by + 8, 'w': bw - 20, 'h': bh * 0.48,
                    'text': _trunc_text(h_txt, bw - 24, fs + 1), 'size': fs + 1, 'color': tc,
                }))
                out.append(ctx['khung']({
                    'x': bx + 10, 'y': by + bh * 0.54, 'w': bw - 20, 'h': bh * 0.36,
                    'text': _trunc_text(sub_txt, bw - 24, 12), 'size': 12, 'color': tc, 'opacity': 80,
                }))
            else:
                out.append(ctx['khung']({
                    'x': bx + 10, 'y': by + 6, 'w': bw - 20, 'h': bh - 12,
                    'text': _trunc_text(h_txt, bw - 24, fs + 1), 'size': fs + 1, 'color': tc,
                }))
        elif kind == 'cards':
            hdr_off = 0.0
            if lab:
                out.append({'t': 'text', 'x': bx + 2, 'y': by, 'text': _trunc_text(lab, bw - 4, 13),
                            'size': 13, 'color': 'muted'})
                hdr_off = 22.0
            card_items = items or ['Card A', 'Card B', 'Card C'][:(2 if device == 'mobile' else 3)]
            cg = 8.0
            def_cols = 2 if device == 'mobile' else min(len(card_items), 3)
            cols = _wf_clamp_cols(sec.get('cols'), def_cols, bw, cg=cg, min_col_w=24.0, min_cols=1)
            n_rows = max(1, math.ceil(len(card_items) / cols))
            cw = max(8.0, (bw - cg * (cols - 1)) / cols)
            ch = max(36.0, (bh - hdr_off - cg * (n_rows - 1)) / n_rows)
            for ci, c_txt in enumerate(card_items):
                r_i, col_i = divmod(ci, cols)
                cx0 = bx + col_i * (cw + cg)
                cy0 = by + hdr_off + r_i * (ch + cg)
                out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}c{ci}', 'x': round(cx0, 2), 'y': round(cy0, 2),
                            'w': round(cw, 2), 'h': round(ch, 2), 'color': sc, 'fill': sf,
                            'weight': 1.3, 'rough': 0, '_no_accent': not exp_col})
                out.append(ctx['khung']({
                    'x': round(cx0 + 6, 2), 'y': round(cy0 + 4, 2), 'w': round(max(12.0, cw - 12), 2), 'h': 22.0,
                    'text': _trunc_text(c_txt, max(12.0, cw - 14), 12), 'size': 12, 'color': tc, 'align': 'left',
                }))
                # Two wireframe skeleton lines inside each card
                if ch >= 44.0 and cw >= 24.0:
                    out.append({'t': 'line', 'id': f'{pid}~gly~s{sec_idx}cl{ci}a',
                                'points': [[round(cx0 + 8, 2), round(cy0 + ch - 16, 2)],
                                           [round(cx0 + max(10.0, cw - 12), 2), round(cy0 + ch - 16, 2)]],
                                'color': 'muted', 'weight': 1.5, 'opacity': 70})
                    out.append({'t': 'line', 'id': f'{pid}~gly~s{sec_idx}cl{ci}b',
                                'points': [[round(cx0 + 8, 2), round(cy0 + ch - 9, 2)],
                                           [round(cx0 + max(10.0, cw * 0.65), 2), round(cy0 + ch - 9, 2)]],
                                'color': 'muted', 'weight': 1.5, 'opacity': 55})
        elif kind == 'form':
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': sc, 'fill': None, 'weight': 1.2, 'dashed': True, '_no_accent': True})
            fy = by + 6.0
            if lab:
                out.append({'t': 'text', 'x': bx + 10, 'y': fy, 'text': _trunc_text(lab, bw - 20, 13),
                            'size': 13, 'color': 'ink'})
                fy += 20.0
            fields = items or ['Email', 'Password']
            for fi, flab in enumerate(fields):
                out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}f{fi}', 'x': bx + 10, 'y': fy,
                            'w': bw - 20, 'h': 22, 'color': 'muted', 'fill': 'soft', 'weight': 1.2, 'rough': 0})
                out.append({
                    't': 'text', 'id': f'{pid}~gly~s{sec_idx}ft{fi}',
                    'x': bx + 16, 'y': round(fy + 3.0, 2),
                    'text': _trunc_text(flab, bw - 34, 12), 'size': 12, 'color': 'muted', 'align': 'left',
                })
                fy += 28.0
            btn_w = min(110.0, bw - 24.0)
            out.extend(_pill_pair(
                ctx, f'{pid}~gly~s{sec_idx}btn', bx + 10, min(fy, by + bh - 26.0), btn_w, 22,
                'Submit', 12, 'l4', 'l4', text_color='ink', weight=1.4, no_accent=True, chart=True,
            ))
        elif kind == 'table':
            hdr_off = 0.0
            if lab:
                out.append({'t': 'text', 'x': bx + 2, 'y': by, 'text': _trunc_text(lab, bw - 4, 13),
                            'size': 13, 'color': 'muted'})
                hdr_off = 22.0
            tb_y = by + hdr_off
            tb_h = max(44.0, bh - hdr_off)
            rows = items or ['Row 1', 'Row 2']
            rh_t = tb_h / (len(rows) + 1)
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}', 'x': bx, 'y': tb_y, 'w': bw, 'h': tb_h,
                        'sharp': True, 'color': sc, 'weight': 1.3, 'rough': 0, '_no_accent': not exp_col})
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}th', 'x': bx, 'y': tb_y, 'w': bw, 'h': rh_t,
                        'sharp': True, 'color': sc, 'fill': sf, 'weight': 1.2, 'rough': 0, '_no_accent': True})
            out.append({
                't': 'text', 'id': f'{pid}~gly~s{sec_idx}tht',
                'x': round(bx + 10.0, 2), 'y': round(tb_y + (rh_t - 12 * 1.3) / 2.0, 2),
                'text': _trunc_text('Columns', bw - 20, 12), 'size': 12, 'color': tc, 'align': 'left',
            })
            for ri, rtxt in enumerate(rows):
                ry_t = tb_y + (ri + 1) * rh_t
                out.append({'t': 'line', 'id': f'{pid}~gly~s{sec_idx}r{ri}',
                            'points': [[bx, ry_t], [bx + bw, ry_t]], 'color': 'muted', 'weight': 1})
                out.append({
                    't': 'text', 'id': f'{pid}~gly~s{sec_idx}rt{ri}',
                    'x': round(bx + 10.0, 2), 'y': round(ry_t + (rh_t - 12 * 1.3) / 2.0, 2),
                    'text': _trunc_text(rtxt, bw - 20, 12), 'size': 12, 'color': 'ink', 'align': 'left',
                })
        elif kind == 'chart':
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': sc, 'fill': sf, 'weight': 1.3, 'rough': 0, '_no_accent': not exp_col})
            if lab:
                out.append({'t': 'text', 'x': bx + 10, 'y': by + 6, 'text': _trunc_text(lab, bw - 20, 12),
                            'size': 12, 'color': tc})
            # 5 wireframe mini bars
            bar_ratios = (0.35, 0.58, 0.46, 0.78, 0.92)
            bar_area_y = by + 26.0
            bar_area_h = max(20.0, bh - 34.0)
            b_slot = (bw - 24.0) / len(bar_ratios)
            b_w = max(8.0, b_slot * 0.56)
            for bi, br in enumerate(bar_ratios):
                b_h = max(6.0, bar_area_h * br)
                b_x = bx + 12.0 + bi * b_slot + (b_slot - b_w) / 2.0
                b_y = bar_area_y + bar_area_h - b_h
                bcol = 'l4' if bi == len(bar_ratios) - 1 else 'l2'
                out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}b{bi}', 'x': round(b_x, 2), 'y': round(b_y, 2),
                            'w': round(b_w, 2), 'h': round(b_h, 2), 'sharp': True, 'rough': 0,
                            'color': bcol, 'fill': bcol, 'weight': 1, 'chart': True, '_no_accent': True})
        elif kind == 'list':
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': sc, 'fill': sf, 'weight': 1.2, 'rough': 0, '_no_accent': not exp_col})
            ly = by + 6.0
            if lab:
                out.append({'t': 'text', 'x': bx + 10, 'y': ly, 'text': _trunc_text(lab, bw - 20, 13),
                            'size': 13, 'color': tc})
                ly += 20.0
            l_items = items or ['Item 1', 'Item 2', 'Item 3']
            step_l = max(18.0, (by + bh - 6.0 - ly) / max(len(l_items), 1))
            for li, ltxt in enumerate(l_items):
                iy = ly + li * step_l
                out.append({'t': 'ellipse', 'id': f'{pid}~gly~s{sec_idx}ld{li}', 'x': bx + 10, 'y': iy + 6,
                            'w': 6, 'h': 6, 'color': 'l4', 'fill': 'l4', 'rough': 0, 'weight': 1, '_no_accent': True})
                out.append({
                    't': 'text', 'id': f'{pid}~gly~s{sec_idx}lt{li}',
                    'x': round(bx + 22.0, 2), 'y': round(iy + 1.0, 2),
                    'text': _trunc_text(ltxt, bw - 32, 12), 'size': 12, 'color': tc, 'align': 'left',
                })
        elif kind == 'cta':
            btn_txt = lab or (items[0] if items else 'Get Started')
            btn_w = min(bw - 12.0, max(110.0, round(_est_w(btn_txt, 13) + 32.0, 1)))
            btn_h = min(32.0, max(26.0, bh - 8.0))
            out.extend(_pill_pair(
                ctx, f'{pid}~gly~s{sec_idx}', round(bx + (bw - btn_w) / 2.0, 2),
                round(by + (bh - btn_h) / 2.0, 2), btn_w, btn_h,
                _trunc_text(btn_txt, btn_w - 16, 13), 13, sc, sf,
                text_color=tc, weight=1.6, no_accent=not exp_col, chart=True,
            ))
        elif kind == 'footer':
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': sc, 'fill': sf, 'weight': 1.1, 'rough': 0, '_no_accent': True})
            ft_txt = lab or ('  |  '.join(items) if items else 'Footer')
            out.append(ctx['khung']({
                'x': bx + 8, 'y': by + 2, 'w': bw - 16, 'h': bh - 4,
                'text': _trunc_text(ft_txt, bw - 18, 12), 'size': 12, 'color': 'muted',
            }))
        elif kind == 'split':
            panes = items or ['Left Pane', 'Right Pane']
            cg = 8.0
            cols = _wf_clamp_cols(sec.get('cols'), max(2, len(panes)), bw, cg=cg, min_col_w=24.0, min_cols=2)
            pw_s = max(8.0, (bw - cg * (cols - 1)) / cols)
            for pi_s in range(cols):
                px_s = bx + pi_s * (pw_s + cg)
                ptxt = panes[pi_s] if pi_s < len(panes) else f'Pane {pi_s + 1}'
                out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}p{pi_s}', 'x': round(px_s, 2), 'y': by,
                            'w': round(pw_s, 2), 'h': bh, 'color': sc, 'fill': sf,
                            'weight': 1.3, 'rough': 0, '_no_accent': not exp_col})
                out.append(ctx['khung']({
                    'x': round(px_s + 6, 2), 'y': by + 6, 'w': round(max(12.0, pw_s - 12), 2), 'h': bh - 12,
                    'text': _trunc_text(ptxt, max(12.0, pw_s - 14), 12), 'size': 12, 'color': tc,
                }))
        else:  # sidebar or generic block
            out.append({'t': 'box', 'id': f'{pid}~gly~s{sec_idx}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': sc, 'fill': sf, 'weight': 1.3, 'rough': 0, '_no_accent': not exp_col})
            sy_cur = by + 8.0
            if lab:
                out.append({'t': 'text', 'x': bx + 8, 'y': sy_cur, 'text': _trunc_text(lab, bw - 16, 12),
                            'size': 12, 'color': tc})
                sy_cur += 20.0
            s_items = items or ['Home', 'Analytics', 'Settings']
            for si, stxt in enumerate(s_items):
                if sy_cur + 18.0 > by + bh - 4.0:
                    break
                out.append({
                    't': 'text', 'id': f'{pid}~gly~s{sec_idx}si{si}',
                    'x': round(bx + 10.0, 2), 'y': round(sy_cur + 2.0, 2),
                    'text': _trunc_text(stxt, bw - 20, 12), 'size': 12, 'color': 'muted', 'align': 'left',
                })
                sy_cur += 22.0

        # Register section sub-anchor (`{pid}.{block_id}` or `{pid}.{idx}`)
        sec_id = sec.get('id')
        if isinstance(sec_id, str) and sec_id:
            if raw_id:
                aid = sec_id if sec_id.startswith(f'{raw_id}.') else f'{raw_id}.{sec_id}'
                _emit_sub_anchor(out, emitted_anchors, aid, bx, by, bw, bh)
            else:
                _emit_sub_anchor(out, emitted_anchors, sec_id, bx, by, bw, bh)
        elif raw_id:
            _emit_sub_anchor(out, emitted_anchors, f'{raw_id}.{sec_idx}', bx, by, bw, bh)

    # Layout sections inside content viewport
    vx = x + pad_x
    vw = w - 2.0 * pad_x
    cur_y = y + chrome_top + 10.0

    for sec_idx, sec in top_secs:
        sh = _wf_block_default_h(sec, device, avail_w=vw)
        _render_section(sec_idx, sec, vx, cur_y, vw, sh)
        cur_y += sh + gap

    if side_secs:
        s_idx, s_sec = side_secs[0]
        sw = sw_est
        mw = mw_est
        mx = vx + sw + gap
        avail_mid_h = max(mid_h, (y + h - chrome_bot - 10.0) - bot_h - cur_y - (gap if bot_secs else 0.0))
        _render_section(s_idx, s_sec, vx, cur_y, sw, avail_mid_h)
        my = cur_y
        for m_idx, m_sec in main_secs:
            mh = _wf_block_default_h(m_sec, device, avail_w=mw)
            _render_section(m_idx, m_sec, mx, my, mw, mh)
            my += mh + gap
        cur_y += avail_mid_h + (gap if bot_secs else 0.0)
    else:
        for m_idx, m_sec in main_secs:
            mh = _wf_block_default_h(m_sec, device, avail_w=vw)
            _render_section(m_idx, m_sec, vx, cur_y, vw, mh)
            cur_y += mh + gap

    for sec_idx, sec in bot_secs:
        sh = _wf_block_default_h(sec, device, avail_w=vw)
        _render_section(sec_idx, sec, vx, cur_y, vw, sh)
        cur_y += sh + gap

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(w, 2), 'h': round(h, 2)})
    return out


# ───────────────────────── Phase P9C: Geometric Shapes, 2.5D IsoStack, Actor & Comparison ─────────────────────────
def _poly_shape_emit(
    e: dict,
    pts: list[list[float]],
    ctx: dict,
    *,
    shape_prefix: str,
    pad_x_frac: float = 0.14,
    pad_y_frac: float = 0.12,
    extra: list[dict] | None = None,
    anchor_shape: str | None = None,
) -> list[dict]:
    pid = e.get('id') or f"{shape_prefix}@{e['x']},{e['y']}"
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    c = e.get('color', 'ink')
    fill = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    out: list[dict] = [{
        't': 'line', 'id': f'{pid}~gly~body',
        'points': [[round(px, 2), round(py, 2)] for px, py in pts],
        'closed': True, 'smooth': False,
        'color': c, 'fill': fill, 'fillStyle': e.get('fillStyle', 'solid'),
        'weight': wt, 'dashed': e.get('dashed'), 'dotted': e.get('dotted'),
    }]
    if extra:
        out.extend(extra)
    anc = {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}
    if anchor_shape:
        anc['shape'] = anchor_shape
    out.append(anc)
    if e.get('icon') or e.get('logo'):
        d = min(26, max(20, round(min(w, h) * 0.34)))
        out.extend(VC._place_badge(e, pid, x + w - 6, y + 6, d, c, ctx))
    if e.get('text'):
        tc = e.get('textColor') or ctx['mau_nhan'](e)
        out.append(ctx['khung']({
            'x': round(x + w * pad_x_frac, 2), 'y': round(y + h * pad_y_frac, 2),
            'w': round(w * (1.0 - 2 * pad_x_frac), 2), 'h': round(h * (1.0 - 2 * pad_y_frac), 2),
            'text': str(e['text']), 'size': e.get('size', 16), 'color': tc,
            'align': e.get('align', 'center'), 'valign': e.get('valign', 'middle'),
        }))
    return out


def m_hexagon(e: dict, ctx: dict) -> list[dict]:
    """6-vertex hexagon (`kind="flat"` default or `kind="pointy"`)."""
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    if str(e.get('kind', 'flat')).lower() == 'pointy':
        dy = h * 0.25
        pts = [[x + w * 0.5, y], [x + w, y + dy], [x + w, y + h - dy],
               [x + w * 0.5, y + h], [x, y + h - dy], [x, y + dy]]
    else:
        dx = w * 0.22
        pts = [[x + dx, y], [x + w - dx, y], [x + w, y + h * 0.5],
               [x + w - dx, y + h], [x + dx, y + h], [x, y + h * 0.5]]
    return _poly_shape_emit(e, pts, ctx, shape_prefix='hex', pad_x_frac=0.18, anchor_shape='ellipse')


def m_octagon(e: dict, ctx: dict) -> list[dict]:
    """8-vertex chamfered octagon (gates, firewalls, stop nodes)."""
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    k = min(w, h) * float(e.get('chamfer', 0.24))
    pts = [[x + k, y], [x + w - k, y], [x + w, y + k], [x + w, y + h - k],
           [x + w - k, y + h], [x + k, y + h], [x, y + h - k], [x, y + k]]
    return _poly_shape_emit(e, pts, ctx, shape_prefix='oct', pad_x_frac=0.15)


def m_parallelogram(e: dict, ctx: dict) -> list[dict]:
    """Slanted flowchart I/O / data parallelogram."""
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    sk = min(w * 0.28, max(12.0, w * float(e.get('skew', 0.16))))
    pts = [[x + sk, y], [x + w, y], [x + w - sk, y + h], [x, y + h]]
    return _poly_shape_emit(e, pts, ctx, shape_prefix='para', pad_x_frac=0.18)


def m_trapezoid(e: dict, ctx: dict) -> list[dict]:
    """Tapered trapezoid (funnel / manual operation; `inverted: true` flips narrow edge down)."""
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    inset = w * float(e.get('inset', 0.16))
    if e.get('inverted'):
        pts = [[x, y], [x + w, y], [x + w - inset, y + h], [x + inset, y + h]]
    else:
        pts = [[x + inset, y], [x + w - inset, y], [x + w, y + h], [x, y + h]]
    return _poly_shape_emit(e, pts, ctx, shape_prefix='trap', pad_x_frac=0.16)


def m_chevron(e: dict, ctx: dict) -> list[dict]:
    """Directional process chevron block (`dir`: `'right'` | `'left'` | `'down'`)."""
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    d = str(e.get('dir', 'right')).lower()
    tip = min(w * 0.25, h * 0.45)
    if d == 'left':
        pts = [[x + tip, y], [x + w, y], [x + w - tip, y + h * 0.5], [x + w, y + h], [x + tip, y + h], [x, y + h * 0.5]]
    elif d == 'down':
        tip = min(h * 0.28, w * 0.4)
        pts = [[x, y], [x + w * 0.5, y + tip], [x + w, y], [x + w, y + h - tip], [x + w * 0.5, y + h], [x, y + h - tip]]
    else:
        pts = [[x, y], [x + w - tip, y], [x + w, y + h * 0.5], [x + w - tip, y + h], [x, y + h], [x + tip, y + h * 0.5]]
    return _poly_shape_emit(e, pts, ctx, shape_prefix='chev', pad_x_frac=0.14)


def m_stadium(e: dict, ctx: dict) -> list[dict]:
    """Full rounded pill / terminator capsule (`stadium` / `pill`)."""
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    rr = min(h * 0.5, w * 0.45)
    n_arc = 7
    pts = []
    for k in range(n_arc + 1):
        a = -math.pi / 2 + math.pi * k / n_arc
        pts.append([x + w - rr + rr * math.cos(a), y + rr + rr * math.sin(a)])
    for k in range(n_arc + 1):
        a = math.pi / 2 + math.pi * k / n_arc
        pts.append([x + rr + rr * math.cos(a), y + rr + rr * math.sin(a)])
    return _poly_shape_emit(e, pts, ctx, shape_prefix='pill', pad_x_frac=0.12)


def m_cylinder(e: dict, ctx: dict) -> list[dict]:
    """Standalone 3D vertical cylinder (generic storage / drum / buffer)."""
    pid = e.get('id') or f"cyl@{e['x']},{e['y']}"
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    c = e.get('color', 'ink')
    fill = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    ey = min(h * float(e.get('capRatio', 0.24)), 28.0)
    out = [
        {'t': 'ellipse', 'id': f'{pid}~gly~bot', 'x': x, 'y': round(y + h - ey, 2), 'w': w, 'h': round(ey, 2),
         'color': c, 'fill': fill, 'weight': wt, '_no_accent': True, '_body': True},
        {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': round(y + ey * 0.5, 2), 'w': w, 'h': round(h - ey, 2),
         'ghost': True, 'fill': fill, '_no_accent': True, '_body': True},
        {'t': 'line', 'id': f'{pid}~gly~l', 'points': [[x, round(y + ey * 0.5, 2)], [x, round(y + h - ey * 0.5, 2)]],
         'color': c, 'weight': wt, '_no_accent': True},
        {'t': 'line', 'id': f'{pid}~gly~r', 'points': [[x + w, round(y + ey * 0.5, 2)], [x + w, round(y + h - ey * 0.5, 2)]],
         'color': c, 'weight': wt, '_no_accent': True},
        {'t': 'ellipse', 'id': f'{pid}~gly~top', 'x': x, 'y': y, 'w': w, 'h': round(ey, 2),
         'color': c, 'fill': fill, 'weight': wt, '_no_accent': True},
        {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h},
    ]
    if e.get('text'):
        tc = e.get('textColor') or ctx['mau_nhan'](e)
        out.append(ctx['khung']({
            'x': round(x + 8, 2), 'y': round(y + ey, 2), 'w': round(w - 16, 2), 'h': round(h - ey * 1.4, 2),
            'text': str(e['text']), 'size': e.get('size', 16), 'color': tc,
        }))
    return out


def m_banner(e: dict, ctx: dict) -> list[dict]:
    """Notched milestone / phase ribbon banner (`both: true` notches both ends)."""
    x, y, w, h = float(e['x']), float(e['y']), float(e['w']), float(e['h'])
    notch = min(w * 0.16, h * 0.42)
    if e.get('both'):
        pts = [[x, y], [x + w, y], [x + w - notch, y + h * 0.5], [x + w, y + h],
               [x, y + h], [x + notch, y + h * 0.5]]
    else:
        pts = [[x, y], [x + w, y], [x + w - notch, y + h * 0.5], [x + w, y + h], [x, y + h]]
    return _poly_shape_emit(e, pts, ctx, shape_prefix='bnr', pad_x_frac=0.14)


def m_isostack(e: dict, ctx: dict) -> list[dict]:
    """2.5D Isometric Layer Stack (3-6 extruded diamond planes with leader callout labels).

    Ideal for OSI layers, Cloud Stack (IaaS/PaaS/SaaS), Storage Engines, and K8s architecture.
    """
    pid = e.get('id') or f"isostack@{e['x']},{e['y']}"
    x, y = float(e['x']), float(e['y'])
    layers = e.get('layers') or []
    if not layers:
        ctx['chet'](f"isostack '{pid}': requires non-empty 'layers' list")
    pw = float(e.get('w', 240))
    plane_h = float(e.get('planeH', 74))
    thick = float(e.get('depth', 14))
    step_y = float(e.get('gap', 44))
    show_leaders = bool(e.get('leaders', True))
    title = e.get('title')
    out: list[dict] = []

    top_y = y
    if title:
        out.append({'t': 'text', 'id': f'{pid}~title', 'x': x, 'y': top_y,
                    'text': str(title), 'size': e.get('size', 18), 'color': e.get('titleColor', 'ink')})
        top_y += 32

    n = len(layers)
    default_cols = ('l4', 'cyan', 'orange', 'emerald', 'l6', 'indigo')
    max_right = x + pw
    # Draw bottom-to-top so upper layers naturally overlap lower planes in 2.5D depth order!
    for idx in range(n - 1, -1, -1):
        lay = layers[idx] if isinstance(layers[idx], dict) else {'label': str(layers[idx])}
        ly = top_y + idx * step_y
        lc = lay.get('color') or default_cols[idx % len(default_cols)]
        lf = lay.get('fill') or _safe_fill_tok(lc, 'soft')
        cx = x + pw * 0.5
        cy_m = ly + plane_h * 0.5
        top_pts = [[cx, ly], [x + pw, cy_m], [cx, ly + plane_h], [x, cy_m]]
        left_pts = [[x, cy_m], [cx, ly + plane_h], [cx, ly + plane_h + thick], [x, cy_m + thick]]
        right_pts = [[cx, ly + plane_h], [x + pw, cy_m], [x + pw, cy_m + thick], [cx, ly + plane_h + thick]]
        l_pts = [[round(px, 2), round(py, 2)] for px, py in left_pts]
        r_pts = [[round(px, 2), round(py, 2)] for px, py in right_pts]
        t_pts = [[round(px, 2), round(py, 2)] for px, py in top_pts]
        out.append({'t': 'line', 'id': f'{pid}~gly~l{idx}L', 'points': l_pts,
                    'closed': True, 'smooth': False, 'color': lc, 'fill': lf, 'weight': 1.6, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~shadeL{idx}', 'points': l_pts,
                    'closed': True, 'smooth': False, 'ghost': True, 'fill': 'lit-dark', 'opacity': 10, 'rough': 0, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~l{idx}R', 'points': r_pts,
                    'closed': True, 'smooth': False, 'color': lc, 'fill': lf, 'weight': 1.6, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~shadeR{idx}', 'points': r_pts,
                    'closed': True, 'smooth': False, 'ghost': True, 'fill': 'lit-dark', 'opacity': 24, 'rough': 0, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~l{idx}T', 'points': t_pts,
                    'closed': True, 'smooth': False, 'color': lc, 'fill': lf, 'weight': 2.0})
        lab_txt = str(lay.get('label') or lay.get('text') or f'Layer {idx + 1}')
        sub_txt = lay.get('sub')
        # Leader line + right-hand callout label so isometric faces never clip text
        if show_leaders:
            lx0 = x + pw * 0.82
            ly0 = ly + plane_h * 0.34
            lx1 = x + pw + 34
            out.append({'t': 'line', 'id': f'{pid}~gly~ld{idx}',
                        'points': [[round(lx0, 2), round(ly0, 2)], [round(lx1, 2), round(ly0, 2)]],
                        'color': lc, 'dashed': True, 'weight': 1.3, '_no_accent': True})
            full_lab = f'{lab_txt} — {sub_txt}' if sub_txt else lab_txt
            lsz = e.get('labelSize', 15)
            out.append({'t': 'text', 'id': f'{pid}~lab~{idx}', 'x': round(lx1 + 8, 2), 'y': round(ly0 - 10, 2),
                        'text': full_lab, 'size': lsz, 'color': 'ink', 'align': 'left'})
            lay_right = lx1 + 8 + _est_w(full_lab, lsz) + 6
            max_right = max(max_right, lay_right)
            lay_w = lay_right - x
        else:
            out.append(ctx['khung']({
                'x': round(x + pw * 0.2, 2), 'y': round(ly + plane_h * 0.22, 2),
                'w': round(pw * 0.6, 2), 'h': round(plane_h * 0.56, 2),
                'text': lab_txt, 'size': 14, 'color': 'ink',
            }))
            lay_w = pw
        lid = lay.get('id') or f'{pid}.{idx}'
        out.append({'t': 'anchor', 'id': lid, 'x': x, 'y': round(ly, 2), 'w': round(lay_w, 2), 'h': round(plane_h + thick, 2), 'under': True})

    tot_h = (top_y - y) + (n - 1) * step_y + plane_h + thick
    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(max_right - x, 2), 'h': round(tot_h, 2)})
    return out


def m_actor(e: dict, ctx: dict) -> list[dict]:
    """Rich persona silhouette (`role`/`kind`: `user`, `developer`, `admin`, `bot`, `team`, `attacker`)."""
    pid = e.get('id') or f"actor@{e['x']},{e['y']}"
    x, y = float(e['x']), float(e['y'])
    w = float(e.get('w', 68))
    h = float(e.get('h', 78))
    c = e.get('color', 'ink')
    fill = e.get('fill', 'soft')
    role = str(e.get('role') or e.get('kind') or 'user').strip().lower()
    sf = _safe_fill_tok(c, 'l4')
    cx = x + w * 0.5
    out: list[dict] = []

    def _bust(tag: str, bx: float, by: float, bw: float, bh: float, *, head_fill=fill, body_fill=fill):
        hr = min(bw * 0.26, bh * 0.22)
        bcx = bx + bw * 0.5
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~{tag}h', 'x': round(bcx - hr, 2), 'y': round(by, 2),
                    'w': round(hr * 2, 2), 'h': round(hr * 2, 2), 'color': c, 'fill': head_fill, 'weight': 2, '_no_accent': True, '_body': True})
        top_b = by + hr * 2.15
        pts = [
            [bx + bw * 0.10, by + bh],
            [bx + bw * 0.14, top_b + bh * 0.14],
            [bx + bw * 0.32, top_b],
            [bx + bw * 0.68, top_b],
            [bx + bw * 0.86, top_b + bh * 0.14],
            [bx + bw * 0.90, by + bh],
        ]
        out.append({'t': 'line', 'id': f'{pid}~gly~{tag}b', 'points': [[round(px, 2), round(py, 2)] for px, py in pts],
                    'closed': True, 'smooth': True, 'color': c, 'fill': body_fill, 'weight': 2, '_no_accent': True, '_body': True})

    if role == 'bot':
        # Friendly robot head with antenna + visor eyes
        out.append({'t': 'line', 'id': f'{pid}~gly~ant', 'points': [[cx, y + h * 0.18], [cx, y + 4]], 'color': c, 'weight': 2, '_no_accent': True})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~atip', 'x': round(cx - 4, 2), 'y': round(y, 2), 'w': 8, 'h': 8, 'color': c, 'fill': sf, 'weight': 1.5, '_no_accent': True})
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': round(x + w * 0.10, 2), 'y': round(y + h * 0.18, 2),
                    'w': round(w * 0.80, 2), 'h': round(h * 0.52, 2), 'color': c, 'fill': fill, 'weight': 2})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~e1', 'x': round(cx - w * 0.22, 2), 'y': round(y + h * 0.34, 2), 'w': 9, 'h': 9, 'color': c, 'fill': sf, 'weight': 1.4, '_no_accent': True})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~e2', 'x': round(cx + w * 0.10, 2), 'y': round(y + h * 0.34, 2), 'w': 9, 'h': 9, 'color': c, 'fill': sf, 'weight': 1.4, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~mo', 'points': [[round(cx - w * 0.14, 2), round(y + h * 0.56, 2)], [round(cx + w * 0.14, 2), round(y + h * 0.56, 2)]], 'color': c, 'weight': 1.8, '_no_accent': True})
        out.append({'t': 'box', 'id': f'{pid}~gly~sh', 'x': round(x + w * 0.22, 2), 'y': round(y + h * 0.74, 2), 'w': round(w * 0.56, 2), 'h': round(h * 0.24, 2), 'color': c, 'fill': sf, 'weight': 1.8, '_no_accent': True})
    elif role == 'team':
        # 3 overlapping user silhouettes (left & right recessed, center foreground)
        _bust('tl', x, y + h * 0.12, w * 0.54, h * 0.82, head_fill='soft', body_fill='soft')
        _bust('tr', x + w * 0.46, y + h * 0.12, w * 0.54, h * 0.82, head_fill='soft', body_fill='soft')
        _bust('tc', x + w * 0.18, y, w * 0.64, h, head_fill=fill, body_fill=sf)
    elif role == 'developer':
        _bust('dv', x, y, w, h * 0.86)
        # Compact laptop bar across bottom foreground
        out.append({'t': 'box', 'id': f'{pid}~gly~lap', 'x': round(x + w * 0.12, 2), 'y': round(y + h * 0.66, 2),
                    'w': round(w * 0.76, 2), 'h': round(h * 0.32, 2), 'color': c, 'fill': sf, 'weight': 1.8, 'sharp': True, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~lp1', 'points': [[round(x + w * 0.04, 2), round(y + h, 2)], [round(x + w * 0.96, 2), round(y + h, 2)]], 'color': c, 'weight': 2.2, '_no_accent': True})
    elif role == 'admin':
        _bust('ad', x, y, w, h)
        # Corner security shield emblem on bottom-right
        sx, sy, sw, sh = x + w * 0.58, y + h * 0.52, w * 0.42, h * 0.46
        spts = [[sx + sw * 0.5, sy], [sx + sw, sy + sh * 0.22], [sx + sw * 0.86, sy + sh * 0.72],
                [sx + sw * 0.5, sy + sh], [sx + sw * 0.14, sy + sh * 0.72], [sx, sy + sh * 0.22]]
        out.append({'t': 'line', 'id': f'{pid}~gly~shd', 'points': [[round(px, 2), round(py, 2)] for px, py in spts],
                    'closed': True, 'smooth': False, 'color': c, 'fill': sf, 'weight': 1.7, '_no_accent': True})
    elif role == 'attacker':
        # Hooded figure + warning triangle badge
        hpts = [[cx, y], [x + w * 0.82, y + h * 0.24], [x + w * 0.90, y + h], [x + w * 0.10, y + h], [x + w * 0.18, y + h * 0.24]]
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': [[round(px, 2), round(py, 2)] for px, py in hpts],
                    'closed': True, 'smooth': True, 'color': c, 'fill': fill, 'weight': 2})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~fc', 'x': round(cx - w * 0.18, 2), 'y': round(y + h * 0.16, 2),
                    'w': round(w * 0.36, 2), 'h': round(h * 0.28, 2), 'color': c, 'fill': 'lit-dark', 'weight': 1.5, '_no_accent': True})
        tx, ty, ts = x + w * 0.60, y + h * 0.58, w * 0.40
        out.append({'t': 'line', 'id': f'{pid}~gly~wrn', 'points': [[round(tx + ts * 0.5, 2), round(ty, 2)], [round(tx + ts, 2), round(ty + ts * 0.86, 2)], [round(tx, 2), round(ty + ts * 0.86, 2)]],
                    'closed': True, 'smooth': False, 'color': 'err', 'fill': 'err', 'weight': 1.5, '_no_accent': True})
    else:  # 'user'
        _bust('us', x, y, w, h)

    anc = {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}
    out.append(anc)
    label = e.get('text')
    if label:
        sz = e.get('size', 15)
        lh = round((str(label).count('\n') + 1) * sz * 1.35)
        out.append({'t': 'text', 'id': f'{pid}~lab', 'x': round(cx, 2), 'y': round(y + h + 7, 2),
                    'align': 'center', 'text': str(label), 'size': sz, 'color': e.get('textColor', 'ink')})
        anc['padB'] = 7 + lh
    return out


def m_comparison(e: dict, ctx: dict) -> list[dict]:
    """2-4 column Feature / Architecture Comparison Matrix with colored headers, ✓/✗ pills & score bars."""
    pid = e.get('id') or f"cmp@{e['x']},{e['y']}"
    x, y = float(e['x']), float(e['y'])
    cols_spec = e.get('columns') or e.get('cols') or []
    rows_spec = e.get('rows') or []
    if not cols_spec:
        ctx['chet'](f"comparison '{pid}': requires non-empty 'columns' list")
    label_w = float(e.get('labelW', 165))
    col_w = float(e.get('colW', 150))
    row_h = float(e.get('rowH', 42))
    head_h = float(e.get('headH', 52))
    sz = e.get('size', 15)
    title = e.get('title')
    out: list[dict] = []

    cur_y = y
    if title:
        out.append({'t': 'text', 'id': f'{pid}~title', 'x': x, 'y': cur_y,
                    'text': str(title), 'size': sz + 3, 'color': e.get('titleColor', 'ink')})
        cur_y += 32

    total_w = label_w + len(cols_spec) * col_w
    default_cols = ('l4', 'emerald', 'orange', 'l6')

    # Top-left corner header cell
    out.append({'t': 'box', 'id': f'{pid}~gly~h0', 'x': x, 'y': cur_y, 'w': label_w, 'h': head_h,
                'sharp': True, 'color': 'line', 'fill': 'soft', 'weight': 1.2,
                'text': str(e.get('cornerLabel', 'Criteria')), 'size': sz, 'textColor': 'muted', '_no_accent': True})
    for ci, col in enumerate(cols_spec):
        cobj = col if isinstance(col, dict) else {'title': str(col)}
        cc = cobj.get('color') or default_cols[ci % len(default_cols)]
        cf = cobj.get('fill') or _safe_fill_tok(cc, 'soft')
        cx = x + label_w + ci * col_w
        hl = bool(cobj.get('highlight'))
        out.append({'t': 'box', 'id': f'{pid}~h{ci}', 'x': round(cx, 2), 'y': round(cur_y, 2),
                    'w': col_w, 'h': head_h, 'sharp': True, 'color': cc, 'fill': cf,
                    'weight': 2.5 if hl else 1.6, 'text': str(cobj.get('title', f'Option {ci + 1}')),
                    'size': sz + 1, 'textColor': 'ink'})

    cur_y += head_h
    for ri, row in enumerate(rows_spec):
        robj = row if isinstance(row, dict) else {'label': str(row), 'values': []}
        rlab = str(robj.get('label') or robj.get('name') or '')
        vals = robj.get('values') or []
        rf = 'soft' if ri % 2 == 1 else None
        out.append({'t': 'box', 'id': f'{pid}~r{ri}~lbl', 'x': x, 'y': round(cur_y, 2),
                    'w': label_w, 'h': row_h, 'sharp': True, 'color': 'line', 'fill': rf,
                    'weight': 1.0, 'text': rlab, 'size': sz, 'textColor': 'ink', 'align': 'left', '_no_accent': True})
        for ci in range(len(cols_spec)):
            cx = x + label_w + ci * col_w
            val = vals[ci] if ci < len(vals) else ''
            cobj = cols_spec[ci] if isinstance(cols_spec[ci], dict) else {}
            col_c = cobj.get('color') or default_cols[ci % len(default_cols)]
            out.append({'t': 'box', 'id': f'{pid}~r{ri}~c{ci}', 'x': round(cx, 2), 'y': round(cur_y, 2),
                        'w': col_w, 'h': row_h, 'sharp': True, 'color': 'line', 'fill': rf, 'weight': 1.0, '_no_accent': True})
            # Render semantic value: boolean / ✓ / ✗ / numeric score bar / text
            if val is True or (isinstance(val, str) and val.strip().lower() in ('✓', 'yes', 'true')):
                out.append({'t': 'text', 'id': f'{pid}~r{ri}~v{ci}', 'x': round(cx + col_w * 0.5, 2), 'y': round(cur_y + row_h * 0.5 - 10, 2),
                            'align': 'center', 'text': '✓', 'size': sz + 4, 'color': 'emerald'})
            elif val is False or (isinstance(val, str) and val.strip().lower() in ('✗', 'no', 'false')):
                out.append({'t': 'text', 'id': f'{pid}~r{ri}~v{ci}', 'x': round(cx + col_w * 0.5, 2), 'y': round(cur_y + row_h * 0.5 - 10, 2),
                            'align': 'center', 'text': '✗', 'size': sz + 3, 'color': 'err'})
            elif (
                (isinstance(val, (int, float)) and not isinstance(val, bool) and 0 <= float(val) <= 100)
                or (isinstance(val, dict) and isinstance(val.get('score'), (int, float)) and not isinstance(val.get('score'), bool) and 0 <= float(val['score']) <= 100)
            ):
                raw_score = val['score'] if isinstance(val, dict) else val
                pct = max(0.0, min(100.0, float(raw_score)))
                bw_max = col_w - 58
                out.append({'t': 'box', 'id': f'{pid}~gly~btr{ri}_{ci}', 'x': round(cx + 12, 2), 'y': round(cur_y + row_h * 0.5 - 5, 2),
                            'w': round(bw_max, 2), 'h': 10, 'sharp': True, 'rough': 0, 'color': 'line', 'fill': 'soft', 'weight': 1, '_no_accent': True})
                if pct > 0:
                    out.append({'t': 'box', 'id': f'{pid}~gly~bfl{ri}_{ci}', 'x': round(cx + 12, 2), 'y': round(cur_y + row_h * 0.5 - 5, 2),
                                'w': round(max(4.0, bw_max * pct / 100.0), 2), 'h': 10, 'sharp': True, 'rough': 0,
                                'color': col_c, 'fill': _safe_fill_tok(col_c, 'l4'), 'weight': 1, '_no_accent': True})
                out.append({'t': 'text', 'id': f'{pid}~r{ri}~v{ci}', 'x': round(cx + 12 + bw_max + 8, 2), 'y': round(cur_y + row_h * 0.5 - 9, 2),
                            'align': 'left', 'text': f'{int(pct)}%', 'size': max(12, sz - 2), 'color': 'muted'})
            else:
                out.append(ctx['khung']({
                    'x': round(cx + 6, 2), 'y': round(cur_y + 3, 2), 'w': round(col_w - 12, 2), 'h': round(row_h - 6, 2),
                    'text': str(val), 'size': sz, 'color': 'ink',
                }))
        cur_y += row_h

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(total_w, 2), 'h': round(cur_y - y, 2)})
    return out


# ───────────────────────── Phase P10C: Systems & AI Architecture Diagrams ─────────────────────────
def _fmt_tokens(n) -> str:
    if isinstance(n, str):
        return n
    try:
        v = float(n)
    except (TypeError, ValueError):
        return str(n)
    if v >= 1_000_000:
        s = f'{v / 1_000_000:.1f}'.rstrip('0').rstrip('.')
        return f'{s}M'
    if v >= 1000:
        s = f'{v / 1000:.1f}'.rstrip('0').rstrip('.')
        return f'{s}k'
    return str(int(v))


def m_context_window(e: dict, ctx: dict) -> list[dict]:
    """LLM Context Window & Token Budget Bar (`t: 'context_window'`)."""
    pid = e.get('id') or f"ctxw@{e['x']},{e['y']}"
    x, y = float(e['x']), float(e['y'])
    w = float(e.get('w', 620))
    h = float(e.get('h', 52))
    segs = e.get('segments') or []
    if not segs:
        ctx['chet'](f"context_window '{pid}': requires non-empty 'segments' list")
    title = e.get('title')
    out: list[dict] = []

    used_total = 0.0
    norm_segs = []
    default_cols = ('l4', 'orange', 'emerald', 'l6', 'cyan', 'magenta', 'gold')
    for idx, seg in enumerate(segs):
        so = seg if isinstance(seg, dict) else {'label': str(seg), 'tokens': 1}
        tok_v = float(so.get('tokens', so.get('value', 1)) or 0)
        if tok_v <= 0:
            tok_v = 1.0
        used_total += tok_v
        sc = so.get('color') or default_cols[idx % len(default_cols)]
        sf = so.get('fill') or _safe_fill_tok(sc, 'soft')
        norm_segs.append({
            'id': so.get('id') or str(idx),
            'label': str(so.get('label') or so.get('name') or f'Seg {idx + 1}'),
            'tokens': tok_v,
            'color': sc,
            'fill': sf,
        })

    raw_max = e.get('maxTokens')
    max_tok = float(raw_max) if isinstance(raw_max, (int, float)) and float(raw_max) >= used_total else used_total
    bar_y = y
    if title:
        out.append({'t': 'text', 'id': f'{pid}~title', 'x': x, 'y': bar_y,
                    'text': str(title), 'size': e.get('size', 16), 'color': e.get('titleColor', 'ink'), '_ve_fw': '600'})
        pct_used = round(100.0 * used_total / max(max_tok, 1.0))
        summary = f"{_fmt_tokens(used_total)} / {_fmt_tokens(max_tok)} tokens ({pct_used}%)"
        out.append({'t': 'text', 'id': f'{pid}~sum', 'x': round(x + w, 2), 'y': round(bar_y + 2, 2),
                    'text': summary, 'size': 13, 'color': 'muted', 'align': 'right', 'mono': True, '_ve_tab': True, '_no_accent': True})
        bar_y += 28.0

    # Outer capacity track
    out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': round(bar_y, 2), 'w': w, 'h': h,
                'color': 'line', 'fill': 'soft', 'weight': 1.4, 'rough': 0, '_no_accent': True})

    cur_x = x
    callout_count = 0
    bottom_max = bar_y + h
    for idx, sg in enumerate(norm_segs):
        sw = max(8.0, w * (sg['tokens'] / max(max_tok, 1.0)))
        if cur_x + sw > x + w:
            sw = max(4.0, x + w - cur_x)
        out.append({'t': 'box', 'id': f'{pid}~seg~{idx}', 'x': round(cur_x, 2), 'y': round(bar_y, 2),
                    'w': round(sw, 2), 'h': h, 'sharp': True, 'rough': 0,
                    'color': sg['color'], 'fill': sg['fill'], 'weight': 1.6})
        out.append({'t': 'anchor', 'id': f"{pid}.{sg['id']}", 'x': round(cur_x, 2), 'y': round(bar_y, 2),
                    'w': round(sw, 2), 'h': h, 'under': True})
        if sg['id'] != str(idx):
            out.append({'t': 'anchor', 'id': f'{pid}.{idx}', 'x': round(cur_x, 2), 'y': round(bar_y, 2),
                        'w': round(sw, 2), 'h': h, 'under': True})
        lbl = sg['label']
        t_lbl = _fmt_tokens(sg['tokens'])
        need_w = max(_est_w(lbl, 13), _est_w(t_lbl, 12)) + 12.0
        if sw >= need_w:
            out.append(ctx['khung']({'x': round(cur_x + 4, 2), 'y': round(bar_y + 4, 2), 'w': round(sw - 8, 2),
                                     'h': round(h * 0.52, 2), 'text': lbl, 'size': 13, 'color': 'ink', '_ve_fw': '600'}))
            out.append(ctx['khung']({'x': round(cur_x + 4, 2), 'y': round(bar_y + h * 0.52, 2), 'w': round(sw - 8, 2),
                                     'h': round(h * 0.42, 2), 'text': t_lbl, 'size': 12, 'color': 'muted', 'mono': True, '_ve_tab': True}))
        else:
            cx_s = cur_x + sw * 0.5
            tier_dy = 16.0 + (callout_count % 2) * 20.0
            out.append({'t': 'line', 'id': f'{pid}~gly~ct{idx}',
                        'points': [[round(cx_s, 2), round(bar_y + h, 2)], [round(cx_s, 2), round(bar_y + h + tier_dy - 2, 2)]],
                        'color': sg['color'], 'weight': 1.2, 'rough': 0, '_no_accent': True})
            out.append({'t': 'text', 'id': f'{pid}~lab~{idx}', 'x': round(cx_s, 2), 'y': round(bar_y + h + tier_dy, 2),
                        'text': f'{lbl} ({t_lbl})', 'size': 12, 'color': sg['color'], 'align': 'center', '_no_accent': True})
            bottom_max = max(bottom_max, bar_y + h + tier_dy + 18.0)
            callout_count += 1
        cur_x += sw

    # Optional free-space caption inside remaining track
    rem_w = x + w - cur_x
    if rem_w >= 64.0 and max_tok > used_total:
        rem_tok = _fmt_tokens(max_tok - used_total)
        out.append(ctx['khung']({'x': round(cur_x + 4, 2), 'y': round(bar_y + 4, 2), 'w': round(rem_w - 8, 2),
                                 'h': round(h - 8, 2), 'text': f'Free · {rem_tok}', 'size': 12, 'color': 'muted'}))

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(w, 2), 'h': round(bottom_max - y, 2)})
    return out


def m_packet(e: dict, ctx: dict) -> list[dict]:
    """Binary Protocol Frame / Header / Memory Page Dissector (`t: 'packet'`)."""
    pid = e.get('id') or f"pkt@{e['x']},{e['y']}"
    x, y = float(e['x']), float(e['y'])
    w = float(e.get('w', 640))
    bits_per_row = max(4, int(e.get('bitsPerRow', 32)))
    row_h = float(e.get('rowH', 44))
    fields = e.get('fields') or []
    if not fields:
        ctx['chet'](f"packet '{pid}': requires non-empty 'fields' list")
    title = e.get('title')
    out: list[dict] = []

    cur_y = y
    if title:
        out.append({'t': 'text', 'id': f'{pid}~title', 'x': x, 'y': cur_y,
                    'text': str(title), 'size': e.get('size', 17), 'color': e.get('titleColor', 'ink'), '_ve_fw': '700'})
        cur_y += 28.0

    # Top bit-index ruler
    ruler_h = 22.0
    bit_w = w / bits_per_row
    step_b = max(1, bits_per_row // 4)
    tick_bits = list(range(0, bits_per_row, step_b))
    if (bits_per_row - 1) not in tick_bits:
        tick_bits.append(bits_per_row - 1)
    for b_idx in tick_bits:
        tx = x + b_idx * bit_w + (bit_w * 0.5 if b_idx == bits_per_row - 1 else 2.0)
        al = 'right' if b_idx == bits_per_row - 1 else 'left'
        out.append({'t': 'text', 'id': f'{pid}~gly~rk{b_idx}',
                    'x': round(x + w if b_idx == bits_per_row - 1 else x + b_idx * bit_w, 2),
                    'y': round(cur_y, 2), 'text': str(b_idx), 'size': 12, 'color': 'muted',
                    'align': al, 'mono': True, '_ve_tab': True, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~rt{b_idx}',
                    'points': [[round(x + b_idx * bit_w, 2), round(cur_y + 17, 2)],
                               [round(x + b_idx * bit_w, 2), round(cur_y + ruler_h, 2)]],
                    'color': 'line', 'weight': 1.0, 'rough': 0, '_no_accent': True})
    cur_y += ruler_h

    default_cols = ('l4', 'cyan', 'orange', 'emerald', 'l6', 'indigo', 'magenta', 'gold')
    bit_cursor = 0
    row_idx = 0
    for fi, fld in enumerate(fields):
        fo = fld if isinstance(fld, dict) else {'label': str(fld), 'bits': 8}
        fbits = max(1, int(fo.get('bits', 8)))
        fid = str(fo.get('id') or fi)
        flab = str(fo.get('label') or fo.get('name') or f'Field {fi}')
        fsub = fo.get('sub') or f'{fbits}b'
        fc = fo.get('color') or default_cols[fi % len(default_cols)]
        ff = fo.get('fill') or _safe_fill_tok(fc, 'soft')
        # Wrap to next row if this field won't fit on current row and is <= bits_per_row
        if bit_cursor > 0 and fbits <= bits_per_row and (bit_cursor + fbits) > bits_per_row:
            bit_cursor = 0
            row_idx += 1
        span_rows = max(1, math.ceil(fbits / bits_per_row)) if fbits > bits_per_row else 1
        if span_rows > 1 and bit_cursor > 0:
            bit_cursor = 0
            row_idx += 1
        fx = x + bit_cursor * bit_w
        fy = cur_y + row_idx * row_h
        fw = w if span_rows > 1 else min(w - bit_cursor * bit_w, fbits * bit_w)
        fh = row_h * span_rows
        out.append({'t': 'box', 'id': f'{pid}~f~{fi}', 'x': round(fx, 2), 'y': round(fy, 2),
                    'w': round(fw, 2), 'h': round(fh, 2), 'sharp': True, 'rough': 0,
                    'color': fc, 'fill': ff, 'weight': 1.6})
        out.append({'t': 'anchor', 'id': f'{pid}.{fid}', 'x': round(fx, 2), 'y': round(fy, 2),
                    'w': round(fw, 2), 'h': round(fh, 2), 'under': True})
        if fid != str(fi):
            out.append({'t': 'anchor', 'id': f'{pid}.{fi}', 'x': round(fx, 2), 'y': round(fy, 2),
                        'w': round(fw, 2), 'h': round(fh, 2), 'under': True})
        if fw >= 52 and fh >= 36:
            out.append(ctx['khung']({'x': round(fx + 3, 2), 'y': round(fy + 3, 2), 'w': round(fw - 6, 2),
                                     'h': round(fh * 0.56, 2), 'text': flab, 'size': 13, 'color': 'ink', '_ve_fw': '600'}))
            out.append(ctx['khung']({'x': round(fx + 3, 2), 'y': round(fy + fh * 0.54, 2), 'w': round(fw - 6, 2),
                                     'h': round(fh * 0.40, 2), 'text': str(fsub), 'size': 12, 'color': 'muted', 'mono': True, '_ve_tab': True}))
        else:
            out.append(ctx['khung']({'x': round(fx + 2, 2), 'y': round(fy + 2, 2), 'w': round(fw - 4, 2),
                                     'h': round(fh - 4, 2), 'text': flab, 'size': 12, 'color': 'ink'}))
        if span_rows > 1:
            row_idx += span_rows
            bit_cursor = 0
        else:
            bit_cursor += fbits
            if bit_cursor >= bits_per_row:
                bit_cursor = 0
                row_idx += 1

    total_rows = row_idx + (1 if bit_cursor > 0 else 0)
    tot_h = (cur_y - y) + max(1, total_rows) * row_h
    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(w, 2), 'h': round(tot_h, 2)})
    return out


def m_radar(e: dict, ctx: dict) -> list[dict]:
    """Tech Radar / Concentric Capability Quadrant (`t: 'radar'`)."""
    pid = e.get('id') or f"radar@{e['x']},{e['y']}"
    x, y = float(e['x']), float(e['y'])
    r = float(e.get('r', 165))
    rings = list(e.get('rings') or ['Adopt', 'Trial', 'Assess', 'Hold'])
    quads = list(e.get('quadrants') or ['Platforms', 'Tools', 'Techniques', 'Languages'])
    blips = list(e.get('blips') or [])
    show_legend = bool(e.get('legend', True))
    title = e.get('title')
    out: list[dict] = []

    top_y = y
    if title:
        out.append({'t': 'text', 'id': f'{pid}~title', 'x': x, 'y': top_y,
                    'text': str(title), 'size': e.get('size', 18), 'color': e.get('titleColor', 'ink'), '_ve_fw': '700'})
        top_y += 34.0

    pad_top = 24.0
    cx = x + r + 14.0
    cy = top_y + pad_top + r
    q_cols = ('l4', 'emerald', 'orange', 'l6')
    n_rings = max(1, len(rings))

    # Non-linear ring radii so innermost Adopt ring has generous blip breathing room & outer bands fit names cleanly
    if n_rings == 4:
        r_fracs = [0.33, 0.55, 0.77, 1.0]
    else:
        r_fracs = [(ri + 1.0) / n_rings for ri in range(n_rings)]

    # Concentric rings outermost -> innermost (high-contrast muted strokes pass WCAG on all light/dark palettes)
    for ri in range(n_rings - 1, -1, -1):
        rr = r * r_fracs[ri]
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~ring{ri}',
                    'x': round(cx - rr, 2), 'y': round(cy - rr, 2), 'w': round(rr * 2, 2), 'h': round(rr * 2, 2),
                    'color': 'muted', 'fill': 'soft' if ri % 2 == 0 else None,
                    'dashed': ri < n_rings - 1, 'weight': 1.5 if ri == n_rings - 1 else 1.2,
                    'opacity': 100 if ri == n_rings - 1 else 78, 'rough': 0, '_no_accent': True})

    # Crosshair quadrant axes
    out.append({'t': 'line', 'id': f'{pid}~gly~axh', 'points': [[round(cx - r - 6, 2), round(cy, 2)], [round(cx + r + 6, 2), round(cy, 2)]],
                'color': 'muted', 'weight': 1.3, 'opacity': 82, 'rough': 0, '_no_accent': True})
    out.append({'t': 'line', 'id': f'{pid}~gly~axv', 'points': [[round(cx, 2), round(cy - r - 6, 2)], [round(cx, 2), round(cy + r + 6, 2)]],
                'color': 'muted', 'weight': 1.3, 'opacity': 82, 'rough': 0, '_no_accent': True})

    # Ring names along the cleared +x horizontal axis corridor with soft paper halo so ring strokes never cut text
    for ri, rname in enumerate(rings):
        r_prev = r * (r_fracs[ri - 1] if ri > 0 else 0.0)
        r_cur = r * r_fracs[ri]
        r_mid = (r_prev + r_cur) * 0.5
        rtxt = str(rname)
        hw = round(max(30.0, _est_w(rtxt, 12) + 8.0), 1)
        out.append({'t': 'box', 'id': f'{pid}~gly~rlh{ri}', 'x': round(cx + r_mid - hw * 0.5, 2), 'y': round(cy - 10, 2),
                    'w': hw, 'h': 20.0, 'ghost': True, 'fill': 'soft', 'rough': 0, '_no_accent': True})
        out.append({'t': 'text', 'id': f'{pid}~gly~rl{ri}', 'x': round(cx + r_mid, 2), 'y': round(cy - 8.5, 2),
                    'text': rtxt, 'size': 12, 'color': 'muted', 'align': 'center', '_ve_fw': '600', '_no_accent': True})

    # Quadrant corner headings (0: TL, 1: TR, 2: BL, 3: BR)
    q_pos = [
        (cx - r + 4, cy - r - 18, 'left'),
        (cx + r - 4, cy - r - 18, 'right'),
        (cx - r + 4, cy + r + 8, 'left'),
        (cx + r - 4, cy + r + 8, 'right'),
    ]
    for qi, qname in enumerate(quads[:4]):
        qx, qy, qal = q_pos[qi]
        out.append({'t': 'text', 'id': f'{pid}~gly~ql{qi}', 'x': round(qx, 2), 'y': round(qy, 2),
                    'text': str(qname), 'size': 14, 'color': q_cols[qi % 4], 'align': qal, '_ve_fw': '600', '_no_accent': True})

    # Deterministic non-overlapping blip placement per (quadrant, ring) bucket (keeps +x axis label corridor clear!)
    q_angles = [
        (200.0, 250.0),   # 0: top-left
        (284.0, 326.0),   # 1: top-right (34deg clear above +x axis)
        (110.0, 160.0),   # 2: bottom-left
        (36.0, 78.0),     # 3: bottom-right (36deg clear below +x axis)
    ]
    buckets: dict[tuple[int, int], list[tuple[int, dict]]] = {}
    for bi, blip in enumerate(blips):
        bo = blip if isinstance(blip, dict) else {'label': str(blip), 'quadrant': bi % 4, 'ring': 0}
        qi = int(bo.get('quadrant', 0)) % 4
        ri = max(0, min(n_rings - 1, int(bo.get('ring', 0))))
        buckets.setdefault((qi, ri), []).append((bi, bo))

    legend_entries: dict[int, list[tuple[int, str, str]]] = {0: [], 1: [], 2: [], 3: []}
    for (qi, ri), items in buckets.items():
        a0, a1 = q_angles[qi]
        r_prev = r * (r_fracs[ri - 1] if ri > 0 else 0.0)
        r_cur = r * r_fracs[ri]
        r_in = r_prev + (16.0 if ri == 0 else 10.0)
        r_out = r_cur - 10.0
        r_mid = max(18.0, (r_in + r_out) * 0.5)
        cnt = len(items)
        qcol = q_cols[qi % 4]
        qfill = _safe_fill_tok(qcol, 'l4')
        for k, (bi, bo) in enumerate(items):
            if cnt == 1:
                frac = 0.5
                rad_b = r_mid
            else:
                frac = 0.14 + 0.72 * (k / max(1, cnt - 1))
                rad_b = (r_in + (r_out - r_in) * (0.28 if k % 2 == 0 else 0.82)) if ri == 0 else (
                    r_mid + (((k % 2) * 2 - 1) * min(8.0, max(0.0, (r_out - r_in) * 0.28)))
                )
            ang = math.radians(a0 + (a1 - a0) * frac)
            rad_b = max(18.0, rad_b)
            bx = cx + rad_b * math.cos(ang)
            by = cy + rad_b * math.sin(ang)
            num_s = str(bi + 1)
            status = str(bo.get('status') or 'stable').lower()
            if status == 'new':
                tpts = [[round(bx, 2), round(by - 12, 2)], [round(bx + 12, 2), round(by + 10, 2)], [round(bx - 12, 2), round(by + 10, 2)]]
                out.append({'t': 'line', 'id': f'{pid}~gly~bl{bi}', 'points': tpts, 'closed': True, 'smooth': False,
                            'color': qcol, 'fill': qfill, 'weight': 1.6, 'rough': 0})
            else:
                out.append({'t': 'ellipse', 'id': f'{pid}~gly~bl{bi}', 'x': round(bx - 11, 2), 'y': round(by - 11, 2),
                            'w': 22, 'h': 22, 'color': qcol, 'fill': qfill, 'weight': 1.6, 'rough': 0})
            out.append({'t': 'text', 'id': f'{pid}~gly~bn{bi}', 'x': round(bx, 2), 'y': round(by - 7.5, 2),
                        'text': num_s, 'size': 12, 'color': 'ink', 'align': 'center', '_ve_fw': '700', '_ve_tab': True, '_no_accent': True})
            bid = bo.get('id')
            if isinstance(bid, str) and bid:
                out.append({'t': 'anchor', 'id': f'{pid}.{bid}', 'x': round(bx - 10, 2), 'y': round(by - 10, 2), 'w': 20, 'h': 20, 'under': True})
            out.append({'t': 'anchor', 'id': f'{pid}.{bi}', 'x': round(bx - 10, 2), 'y': round(by - 10, 2), 'w': 20, 'h': 20, 'under': True})
            legend_entries[qi].append((bi + 1, str(bo.get('label') or f'Item {bi + 1}'), rings[ri]))

    max_right = cx + r + 14.0
    max_bot = cy + r + 32.0
    if show_legend and blips:
        lx = cx + r + 36.0
        ly = top_y + 10.0
        leg_w = 195.0
        for qi in range(4):
            q_items = legend_entries[qi]
            if not q_items:
                continue
            out.append({'t': 'text', 'id': f'{pid}~leg~qh{qi}', 'x': round(lx, 2), 'y': round(ly, 2),
                        'text': str(quads[qi] if qi < len(quads) else f'Q{qi + 1}'), 'size': 13,
                        'color': q_cols[qi % 4], 'align': 'left', '_ve_fw': '700', '_no_accent': True})
            ly += 20.0
            for num_i, blab, rname in q_items:
                entry_s = f'{num_i}. {blab} ({rname})'
                leg_w = max(leg_w, _est_w(entry_s, 12) + 12.0)
                out.append({'t': 'text', 'id': f'{pid}~leg~i{num_i}', 'x': round(lx + 4, 2), 'y': round(ly, 2),
                            'text': entry_s, 'size': 12, 'color': 'ink', 'align': 'left', '_no_accent': True})
                ly += 18.0
            ly += 8.0
        max_right = max(max_right, lx + leg_w)
        max_bot = max(max_bot, ly)

    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(max_right - x, 2), 'h': round(max_bot - y, 2)})
    return out


def m_datastruct(e: dict, ctx: dict) -> list[dict]:
    """Pointer & Memory Data Structure Visualizer (`kind`: `btree`, `linked-list`, `ring-buffer`, `hash-table`, `lsm-levels`)."""
    pid = e.get('id') or f"ds@{e['x']},{e['y']}"
    x, y = float(e['x']), float(e['y'])
    kind = str(e.get('kind') or 'btree').strip().lower()
    c = e.get('color', 'l4')
    title = e.get('title')
    out: list[dict] = []

    top_y = y
    if title:
        out.append({'t': 'text', 'id': f'{pid}~title', 'x': x, 'y': top_y,
                    'text': str(title), 'size': e.get('size', 17), 'color': e.get('titleColor', 'ink'), '_ve_fw': '700'})
        top_y += 30.0

    if kind == 'btree':
        nodes = list(e.get('nodes') or [])
        links = list(e.get('links') or [])
        cell_w = float(e.get('cellW', 46))
        cell_h = float(e.get('cellH', 36))
        gap_x = float(e.get('gapX', 26))
        gap_y = float(e.get('gapY', 56))
        by_lvl: dict[int, list[dict]] = {}
        for ni, nd in enumerate(nodes):
            no = dict(nd) if isinstance(nd, dict) else {'id': f'n{ni}', 'keys': [str(nd)], 'level': 0}
            no.setdefault('id', f'n{ni}')
            lvl = int(no.get('level', 0))
            by_lvl.setdefault(lvl, []).append(no)
        # Compute widths per level to center hierarchy cleanly
        lvl_widths: dict[int, float] = {}
        for lvl, lnodes in by_lvl.items():
            tot_w = sum(max(1, len(n.get('keys') or [])) * cell_w for n in lnodes) + max(0, len(lnodes) - 1) * gap_x
            lvl_widths[lvl] = tot_w
        max_w = max(lvl_widths.values()) if lvl_widths else 180.0
        node_geom: dict[str, tuple[float, float, float, float, int]] = {}
        max_bot = top_y + cell_h
        for lvl in sorted(by_lvl):
            lnodes = by_lvl[lvl]
            nx = x + (max_w - lvl_widths[lvl]) * 0.5
            ny = top_y + lvl * (cell_h + gap_y)
            for no in lnodes:
                keys = list(no.get('keys') or [''])
                nw = max(1, len(keys)) * cell_w
                nc = no.get('color') or c
                nf = no.get('fill') or (_safe_fill_tok(nc, 'soft') if lvl == 0 else 'soft')
                nid = str(no['id'])
                for ki, kval in enumerate(keys):
                    out.append({'t': 'box', 'id': f'{pid}~{nid}~k{ki}', 'x': round(nx + ki * cell_w, 2), 'y': round(ny, 2),
                                'w': cell_w, 'h': cell_h, 'sharp': True, 'rough': 0,
                                'color': nc, 'fill': nf, 'weight': 1.6,
                                'text': str(kval), 'size': 14, 'textColor': 'ink', 'mono': True, '_ve_tab': True})
                out.append({'t': 'anchor', 'id': f'{pid}.{nid}', 'x': round(nx, 2), 'y': round(ny, 2),
                            'w': round(nw, 2), 'h': cell_h, 'under': True})
                node_geom[nid] = (nx, ny, nw, cell_h, len(keys))
                nx += nw + gap_x
            max_bot = max(max_bot, ny + cell_h)

        # Draw slot pointer dots & crisp pointer arrows between parent slots and children
        for li, lk in enumerate(links):
            src_id = str(lk.get('from', ''))
            dst_id = str(lk.get('to', ''))
            if src_id not in node_geom or dst_id not in node_geom:
                continue
            sx, sy, sw, sh, nkeys = node_geom[src_id]
            dx, dy, dw, _dh, _ = node_geom[dst_id]
            slot = max(0, min(nkeys, int(lk.get('slot', 0))))
            px = sx + slot * cell_w
            py = sy + sh
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~pd{li}', 'x': round(px - 3.5, 2), 'y': round(py - 3.5, 2),
                        'w': 7, 'h': 7, 'color': c, 'fill': _safe_fill_tok(c, 'l4'), 'weight': 1.2, 'rough': 0, '_no_accent': True})
            out.append({'t': 'arrow', 'id': f'{pid}~ptr~{li}',
                        'points': [[round(px, 2), round(py + 3.5, 2)], [round(dx + dw * 0.5, 2), round(dy - 3.0, 2)]],
                        'color': lk.get('color') or c, 'weight': 1.6, 'sharp': True})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(max_w, 2), 'h': round(max_bot - y, 2)})
        return out

    if kind == 'lsm-levels':
        levels = list(e.get('levels') or ['MemTable (RAM)', 'L0 · 4 MB', 'L1 · 40 MB', 'L2 · 400 MB'])
        base_w = float(e.get('w', 380))
        lh = float(e.get('rowH', 36))
        gap_y = 38.0
        l_cols = ('orange', 'cyan', 'l4', 'indigo', 'emerald')
        cur_y = top_y
        max_lw = base_w
        for idx, lv in enumerate(levels):
            lo = lv if isinstance(lv, dict) else {'label': str(lv)}
            lbl_s = str(lo.get('label') or f'L{idx}')
            frac = min(1.0, 0.58 + idx * (0.42 / max(1, len(levels) - 1))) if len(levels) > 1 else 1.0
            lw = round(max(base_w * frac, _est_w(lbl_s, 14) + 34.0), 2)
            max_lw = max(max_lw, lw)
            lx = round(x + (base_w - lw) * 0.5, 2)
            lc = lo.get('color') or l_cols[idx % len(l_cols)]
            lf = lo.get('fill') or _safe_fill_tok(lc, 'soft')
            out.append({'t': 'box', 'id': f'{pid}~lv~{idx}', 'x': lx, 'y': round(cur_y, 2), 'w': lw, 'h': lh,
                        'sharp': False, 'rough': 0, 'color': lc, 'fill': lf, 'weight': 1.6,
                        'text': lbl_s, 'size': 14, 'textColor': 'ink', '_ve_fw': '600'})
            lid = str(lo.get('id') or f'L{idx}')
            out.append({'t': 'anchor', 'id': f'{pid}.{lid}', 'x': lx, 'y': round(cur_y, 2), 'w': lw, 'h': lh, 'under': True})
            if idx < len(levels) - 1:
                cx_m = round(x + base_w * 0.5, 2)
                out.append({'t': 'arrow', 'id': f'{pid}~cmp~{idx}',
                            'points': [[cx_m, round(cur_y + lh + 2, 2)], [cx_m, round(cur_y + lh + gap_y - 2, 2)]],
                            'color': 'muted', 'weight': 1.5, 'sharp': True})
            cur_y += lh + gap_y
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(max_lw, 2), 'h': round(cur_y - gap_y - y, 2)})
        return out

    if kind == 'hash-table':
        buckets = list(e.get('buckets') or [])
        bw, bh = 54.0, 34.0
        cw = 86.0
        max_right = x + bw
        cur_y = top_y
        for bi, b in enumerate(buckets):
            bo = b if isinstance(b, dict) else {'index': bi, 'chain': b if isinstance(b, list) else [b]}
            idx_lbl = str(bo.get('index', bi))
            chain = list(bo.get('chain') or [])
            out.append({'t': 'box', 'id': f'{pid}~bk~{bi}', 'x': x, 'y': round(cur_y, 2), 'w': bw, 'h': bh,
                        'sharp': True, 'rough': 0, 'color': c, 'fill': 'soft', 'weight': 1.5,
                        'text': idx_lbl, 'size': 13, 'mono': True, '_ve_tab': True})
            cx_c = x + bw + 32.0
            prev_x = x + bw
            for ci, item in enumerate(chain):
                out.append({'t': 'arrow', 'id': f'{pid}~ha~{bi}_{ci}',
                            'points': [[round(prev_x + 2, 2), round(cur_y + bh * 0.5, 2)], [round(cx_c - 2, 2), round(cur_y + bh * 0.5, 2)]],
                            'color': c, 'weight': 1.4, 'sharp': True})
                out.append({'t': 'box', 'id': f'{pid}~hc~{bi}_{ci}', 'x': round(cx_c, 2), 'y': round(cur_y + 2, 2),
                            'w': cw, 'h': bh - 4, 'sharp': True, 'rough': 0,
                            'color': c, 'fill': _safe_fill_tok(c, 'soft'), 'weight': 1.4,
                            'text': str(item), 'size': 12, 'mono': True})
                prev_x = cx_c + cw
                max_right = max(max_right, prev_x)
                cx_c += cw + 26.0
            cur_y += bh
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(max_right - x, 2), 'h': round(cur_y - y, 2)})
        return out

    # Default: 'linked-list' or 'ring-buffer'
    items = list(e.get('items') or ['A', 'B', 'C'])
    nw, nh = float(e.get('cellW', 76)), float(e.get('cellH', 38))
    if kind == 'ring-buffer':
        head_i = int(e.get('head', 0))
        tail_i = int(e.get('tail', max(0, len(items) - 1)))
        for idx, val in enumerate(items):
            sx = x + idx * nw
            is_act = (head_i <= idx <= tail_i) if head_i <= tail_i else (idx >= head_i or idx <= tail_i)
            out.append({'t': 'box', 'id': f'{pid}~rb~{idx}', 'x': round(sx, 2), 'y': round(top_y + 24, 2),
                        'w': nw, 'h': nh, 'sharp': True, 'rough': 0,
                        'color': c if is_act else 'line', 'fill': _safe_fill_tok(c, 'soft') if is_act else 'soft',
                        'weight': 1.6 if is_act else 1.2, 'text': str(val), 'size': 14, 'mono': True})
            out.append({'t': 'anchor', 'id': f'{pid}.{idx}', 'x': round(sx, 2), 'y': round(top_y + 24, 2), 'w': nw, 'h': nh, 'under': True})
        hx = x + head_i * nw + nw * 0.5
        tx = x + tail_i * nw + nw * 0.5
        out.append({'t': 'text', 'id': f'{pid}~rb~h', 'x': round(hx, 2), 'y': round(top_y - 2, 2), 'text': 'HEAD', 'size': 12, 'color': 'emerald', 'align': 'center', '_ve_fw': '700'})
        out.append({'t': 'arrow', 'id': f'{pid}~rb~ha', 'points': [[round(hx, 2), round(top_y + 14, 2)], [round(hx, 2), round(top_y + 23, 2)]], 'color': 'emerald', 'weight': 1.5, 'sharp': True})
        out.append({'t': 'text', 'id': f'{pid}~rb~t', 'x': round(tx, 2), 'y': round(top_y + 24 + nh + 18, 2), 'text': 'TAIL', 'size': 12, 'color': 'orange', 'align': 'center', '_ve_fw': '700'})
        out.append({'t': 'arrow', 'id': f'{pid}~rb~ta', 'points': [[round(tx, 2), round(top_y + 24 + nh + 15, 2)], [round(tx, 2), round(top_y + 24 + nh + 2, 2)]], 'color': 'orange', 'weight': 1.5, 'sharp': True})
        tot_w = len(items) * nw
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(tot_w, 2), 'h': round((top_y - y) + 24 + nh + 36, 2)})
        return out

    # linked-list: [val | ptr] -> ... -> NULL
    pw = 24.0
    gap = 34.0
    cur_x = x
    for idx, val in enumerate(items):
        out.append({'t': 'box', 'id': f'{pid}~ll~{idx}', 'x': round(cur_x, 2), 'y': round(top_y, 2),
                    'w': nw, 'h': nh, 'sharp': True, 'rough': 0, 'color': c, 'fill': _safe_fill_tok(c, 'soft'),
                    'weight': 1.6, 'text': str(val), 'size': 14, 'mono': True})
        out.append({'t': 'box', 'id': f'{pid}~gly~lp{idx}', 'x': round(cur_x + nw, 2), 'y': round(top_y, 2),
                    'w': pw, 'h': nh, 'sharp': True, 'rough': 0, 'color': c, 'fill': 'soft', 'weight': 1.5, '_no_accent': True})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~ld{idx}', 'x': round(cur_x + nw + pw * 0.5 - 3, 2), 'y': round(top_y + nh * 0.5 - 3, 2),
                    'w': 6, 'h': 6, 'color': c, 'fill': _safe_fill_tok(c, 'l4'), 'weight': 1.2, 'rough': 0, '_no_accent': True})
        out.append({'t': 'anchor', 'id': f'{pid}.{idx}', 'x': round(cur_x, 2), 'y': round(top_y, 2), 'w': nw + pw, 'h': nh, 'under': True})
        nx_x = cur_x + nw + pw + gap
        out.append({'t': 'arrow', 'id': f'{pid}~la~{idx}',
                    'points': [[round(cur_x + nw + pw * 0.5 + 3, 2), round(top_y + nh * 0.5, 2)],
                               [round(nx_x - 2, 2), round(top_y + nh * 0.5, 2)]],
                    'color': c, 'weight': 1.5, 'sharp': True})
        cur_x = nx_x
    out.append({'t': 'text', 'id': f'{pid}~null', 'x': round(cur_x + 4, 2), 'y': round(top_y + nh * 0.5 - 9, 2),
                'text': 'NULL', 'size': 13, 'color': 'muted', 'mono': True, '_ve_fw': '600'})
    out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': round(cur_x + 44 - x, 2), 'h': round((top_y - y) + nh, 2)})
    return out
