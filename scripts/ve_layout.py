"""Smart layout, auto-fit frames, trust boundaries, zoom callouts, and node tags for scripts/ve.py.

Pure-Python module (zero Playwright dependencies, fully unit-testable):
- Relative positioning (`rightOf`, `leftOf`, `below`, `above`, `alignX`, `alignY`, `centerX`, `centerY`)
- Auto-fit `frame` containers (`contains: [...]`, topological nested resolution, `zone` presets, top-right `sub`/`tag`)
- `boundary` macro (Trust Boundary / security perimeter divider with optional `between: [a, b]`)
- `callout` macro (Zoom-in magnifier cone joining an overview element to a detail frame)
- Corner/edge metric & status pills (`tag` / `tags` on any component)
"""
from __future__ import annotations

import copy
import math

REL_KEYS = ('rightOf', 'leftOf', 'below', 'above', 'alignX', 'alignY', 'alignLeft', 'alignRight',
            'alignTop', 'alignBottom', 'centerX', 'centerY')

ZONE_STYLES = {
    'vpc': {'color': 'l4', 'dashed': False},
    'subnet-public': {'color': 'node', 'dashed': True, 'fill': 'soft'},
    'subnet-private': {'color': 'l4', 'dashed': True, 'fill': 'soft'},
    'dmz': {'color': 'warn', 'dashed': True, 'fill': 'soft'},
    'cluster': {'color': 'l7', 'dashed': True},
    'region': {'color': 'l2', 'dashed': True},
    'az': {'color': 'l2', 'dashed': True, 'fill': 'soft'},
    'external': {'color': 'muted', 'dashed': True},
}


# ───────────────────────── bounding box helpers ─────────────────────────
def _measure_expanded_bounds(elem, bung_fn, shapes):
    """Measure `(body_box, full_box)` of an element placed at `(0, 0)` (or its own `x, y`).

    `body_box = (x, y, w, h)` is the main anchor/shape geometry (used to center silhouettes);
    `full_box = (x0, y0, x1, y1)` includes below-labels, icons, tags, etc. (used for `below` & `contains`).
    """
    tmp = copy.deepcopy(elem)
    for k in REL_KEYS + ('gap', 'dx', 'dy', 'contains', 'padding', 'padX', 'padY',
                         'padTop', 'padBottom', 'padLeft', 'padRight', 'between'):
        tmp.pop(k, None)
    x0_in = tmp.get('x', 0)
    y0_in = tmp.get('y', 0)
    tmp['x'] = x0_in
    tmp['y'] = y0_in
    if tmp.get('t') not in ('text', 'arrow', 'line', 'axis', 'span', 'boundary', 'callout') and not tmp.get('id'):
        tmp['id'] = '_meas'
    try:
        expanded = bung_fn([tmp])
    except Exception:
        w = tmp.get('w', 120)
        h = tmp.get('h', 56)
        return (x0_in, y0_in, w, h), (x0_in, y0_in, x0_in + w, y0_in + h)

    body = None
    tid = tmp.get('id')
    for c in expanded:
        if c.get('t') == 'anchor' and c.get('id') == tid:
            body = (c['x'], c['y'], c['w'], c['h'])
            break
    if body is None:
        for c in expanded:
            if c.get('t') in shapes and not c.get('ghost') and '~' not in str(c.get('id', '')):
                body = (c['x'], c['y'], c['w'], c['h'])
                break

    xs, ys = [], []
    for c in expanded:
        ct = c.get('t')
        if ct in shapes + ('anchor', 'image'):
            xs += [c['x'], c['x'] + c['w']]
            ys += [c['y'], c['y'] + c['h']]
        elif ct == 'text':
            sz = c.get('size', 16)
            txt = str(c.get('text', ''))
            tw = max((len(l) for l in txt.split('\n')), default=0) * sz * 0.54
            th = (txt.count('\n') + 1) * sz * 1.35
            al = c.get('align', 'left')
            tx = c['x'] - (tw / 2 if al == 'center' else (tw if al == 'right' else 0))
            xs += [tx, tx + tw]
            ys += [c['y'], c['y'] + th]
        elif c.get('points'):
            xs += [p[0] for p in c['points']]
            ys += [p[1] for p in c['points']]
    if not xs:
        w = tmp.get('w', 0)
        h = tmp.get('h', 0)
        return (x0_in, y0_in, w, h), (x0_in, y0_in, x0_in + w, y0_in + h)
    full = (min(xs), min(ys), max(xs), max(ys))
    if body is None:
        body = (full[0], full[1], full[2] - full[0], full[3] - full[1])
    return body, full


def _shift_box(box, dx, dy):
    if len(box) == 4:
        return (box[0] + dx, box[1] + dy, box[2], box[3])
    return box


def _shift_full(full, dx, dy):
    return (full[0] + dx, full[1] + dy, full[2] + dx, full[3] + dy)


# ───────────────────────── relative positioning & auto-fit frames ─────────────────────────
def resolve_layout(spec_els, bung_fn, shapes, chet):
    """Pre-pass resolving relative coordinates, auto-fit `frame.contains`, and `boundary.between`.

    Returns a new list of spec dicts with concrete `x, y` (and `w, h` on auto-fit frames).
    Does nothing (O(n) check) if no element uses relative/contains/between directives.
    """
    needs = any(
        isinstance(e, dict) and (
            any(k in e for k in REL_KEYS)
            or (e.get('t') == 'frame' and e.get('contains'))
            or (e.get('t') == 'boundary' and e.get('between'))
        )
        for e in spec_els
    )
    if not needs:
        return spec_els

    out = [copy.deepcopy(e) if isinstance(e, dict) else e for e in spec_els]
    # placed[id] = (body_box=(x,y,w,h), full_box=(x0,y0,x1,y1))
    placed: dict[str, tuple[tuple[float, float, float, float], tuple[float, float, float, float]]] = {}

    def _record_elem(e):
        if not isinstance(e, dict):
            return
        t = e.get('t')
        if t in ('arrow', 'line', 'fanout', 'fanin', 'pair', 'callout'):
            return
        if t == 'frame' and e.get('contains') and ('x' not in e or 'w' not in e):
            return
        if t == 'boundary' and e.get('between') and 'x' not in e and 'y' not in e:
            return
        # Record children of row/col/group too so later elements can align relative to them
        if t in ('row', 'col', 'group'):
            try:
                sub = bung_fn([e])
            except Exception:
                return
            by_id_sub = {}
            for s in sub:
                sid = s.get('id')
                if not sid or '~' in str(sid):
                    continue
                st = s.get('t')
                if st in shapes + ('anchor',):
                    bx = (s['x'], s['y'], s['w'], s['h'])
                    by_id_sub.setdefault(sid, [bx, [bx[0], bx[1], bx[0] + bx[2], bx[1] + bx[3]]])
                    if st == 'anchor':
                        by_id_sub[sid][0] = bx
            for sid, (bx, fb) in by_id_sub.items():
                placed[sid] = (bx, tuple(fb))
            if e.get('id'):
                body, full = _measure_expanded_bounds(e, bung_fn, shapes)
                placed[e['id']] = (body, full)
            return
        if 'x' not in e or 'y' not in e:
            return
        body, full = _measure_expanded_bounds(e, bung_fn, shapes)
        if e.get('id'):
            placed[e['id']] = (body, full)

    def _get_ref(eid, prop, ref_id):
        if ref_id not in placed:
            chet(f"element '{eid or '?'}': {prop}='{ref_id}' matches no earlier placed element id")
        return placed[ref_id]

    # Pass 1: Resolve relative coordinates in declaration order
    for idx, e in enumerate(out):
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t == 'frame' and e.get('contains'):
            continue
        if t == 'boundary' and e.get('between'):
            continue
        has_rel = any(k in e for k in REL_KEYS)
        if not has_rel:
            _record_elem(e)
            continue
        eid = e.get('id') or f'#{idx}'
        has_x = 'x' in e
        has_y = 'y' in e
        # Measure intrinsic size at (0, 0)
        e_zero = copy.deepcopy(e)
        e_zero['x'] = 0
        e_zero['y'] = 0
        body0, full0 = _measure_expanded_bounds(e_zero, bung_fn, shapes)
        bw, bh = body0[2], body0[3]
        # Offsets from nominal (0, 0) to body and full edges
        left_over = -full0[0]          # how far full sticks left of x
        right_over = full0[2]          # how far full sticks right of x
        top_over = -full0[1]           # how far full sticks above y
        bot_over = full0[3]            # how far full sticks below y
        body_cx_off = body0[0] + bw / 2
        body_cy_off = body0[1] + bh / 2

        nx = float(e['x']) if has_x else 0.0
        ny = float(e['y']) if has_y else 0.0
        gap_h = float(e.get('gap', 64))
        gap_v = float(e.get('gap', 48))

        if 'rightOf' in e:
            rb, rf = _get_ref(eid, 'rightOf', e['rightOf'])
            if not has_x:
                nx = rf[2] + gap_h + left_over
            if not has_y:
                ny = (rb[1] + rb[3] / 2) - body_cy_off
        elif 'leftOf' in e:
            rb, rf = _get_ref(eid, 'leftOf', e['leftOf'])
            if not has_x:
                nx = rf[0] - gap_h - right_over
            if not has_y:
                ny = (rb[1] + rb[3] / 2) - body_cy_off
        elif 'below' in e:
            rb, rf = _get_ref(eid, 'below', e['below'])
            if not has_y:
                ny = rf[3] + gap_v + top_over
            if not has_x:
                nx = (rb[0] + rb[2] / 2) - body_cx_off
        elif 'above' in e:
            rb, rf = _get_ref(eid, 'above', e['above'])
            if not has_y:
                ny = rf[1] - gap_v - bot_over
            if not has_x:
                nx = (rb[0] + rb[2] / 2) - body_cx_off

        # Secondary alignment overrides
        if 'alignX' in e:
            rb, _ = _get_ref(eid, 'alignX', e['alignX'])
            nx = (rb[0] + rb[2] / 2) - body_cx_off
        if 'alignLeft' in e:
            rb, _ = _get_ref(eid, 'alignLeft', e['alignLeft'])
            nx = rb[0] - body0[0]
        if 'alignRight' in e:
            rb, _ = _get_ref(eid, 'alignRight', e['alignRight'])
            nx = (rb[0] + rb[2]) - (body0[0] + bw)
        if 'alignY' in e:
            rb, _ = _get_ref(eid, 'alignY', e['alignY'])
            ny = (rb[1] + rb[3] / 2) - body_cy_off
        if 'alignTop' in e:
            rb, _ = _get_ref(eid, 'alignTop', e['alignTop'])
            ny = rb[1] - body0[1]
        if 'alignBottom' in e:
            rb, _ = _get_ref(eid, 'alignBottom', e['alignBottom'])
            ny = (rb[1] + rb[3]) - (body0[1] + bh)

        if 'centerX' in e:
            ids = e['centerX'] if isinstance(e['centerX'], list) else [e['centerX']]
            refs = [_get_ref(eid, 'centerX', rid)[0] for rid in ids]
            cx = (min(r[0] for r in refs) + max(r[0] + r[2] for r in refs)) / 2
            nx = cx - body_cx_off
        if 'centerY' in e:
            ids = e['centerY'] if isinstance(e['centerY'], list) else [e['centerY']]
            refs = [_get_ref(eid, 'centerY', rid)[0] for rid in ids]
            cy = (min(r[1] for r in refs) + max(r[1] + r[3] for r in refs)) / 2
            ny = cy - body_cy_off

        nx += float(e.get('dx', 0))
        ny += float(e.get('dy', 0))
        e['x'] = round(nx, 2)
        e['y'] = round(ny, 2)
        for k in REL_KEYS + ('gap', 'dx', 'dy'):
            e.pop(k, None)
        if e.get('id'):
            placed[e['id']] = (_shift_box(body0, e['x'], e['y']), _shift_full(full0, e['x'], e['y']))

    # Pass 2: Auto-fit `frame` with `contains` (topological passes for nested frames)
    pending_frames = [e for e in out if isinstance(e, dict) and e.get('t') == 'frame' and e.get('contains')]
    for _pass in range(len(pending_frames) + 1):
        if not pending_frames:
            break
        still = []
        progressed = False
        for f in pending_frames:
            kids = f['contains']
            if not isinstance(kids, list) or not kids:
                chet(f"frame '{f.get('id', '?')}': contains must be a non-empty list of ids")
            if not all(k in placed for k in kids):
                still.append(f)
                continue
            progressed = True
            fulls = [placed[k][1] for k in kids]
            pad = f.get('padding', 26)
            if isinstance(pad, (list, tuple)) and len(pad) == 2:
                px, py = float(pad[0]), float(pad[1])
            else:
                px = py = float(pad)
            has_head = bool(f.get('title') or f.get('icon') or f.get('logo') or f.get('sub') or f.get('tag'))
            pl = float(f.get('padLeft', px))
            pr = float(f.get('padRight', px))
            pt = float(f.get('padTop', py + (24 if has_head else 0)))
            pb = float(f.get('padBottom', py))
            fx = round(min(b[0] for b in fulls) - pl, 2)
            fy = round(min(b[1] for b in fulls) - pt, 2)
            fw = round(max(b[2] for b in fulls) + pr - fx, 2)
            fh = round(max(b[3] for b in fulls) + pb - fy, 2)
            # Ensure auto-fit frame is always wide enough for its top-left title/icon + top-right sub/tag
            title_w = len(str(f.get('title', ''))) * f.get('size', 16) * 0.56 if f.get('title') else 0
            sub_txt = f.get('sub') or (f['tag'] if isinstance(f.get('tag'), str) else '')
            sub_w = len(str(sub_txt)) * 14 * 0.58 if sub_txt else 0
            ic_w = 38 if (f.get('icon') or f.get('logo')) else 12
            min_head_w = ic_w + title_w + (24 + sub_w if sub_w else 0) + 16
            if fw < min_head_w:
                cx_f = fx + fw / 2
                fw = round(min_head_w, 2)
                fx = round(cx_f - fw / 2, 2)
            f['x'], f['y'], f['w'], f['h'] = fx, fy, fw, fh
            f.setdefault('under', True)
            for k in ('contains', 'padding', 'padX', 'padY', 'padLeft', 'padRight', 'padTop', 'padBottom'):
                f.pop(k, None)
            if f.get('id'):
                box = (fx, fy, fw, fh)
                placed[f['id']] = (box, (fx, fy, fx + fw, fy + fh))
        if not progressed and still:
            f0 = still[0]
            missing = [k for k in f0['contains'] if k not in placed]
            chet(f"frame '{f0.get('id', '?')}': contains references unknown or circular id(s): {', '.join(missing)}")
        pending_frames = still

    # Pass 3: Resolve `boundary` with `between: [a, b]`
    all_fulls = [v[1] for v in placed.values()]
    for e in out:
        if not isinstance(e, dict) or e.get('t') != 'boundary' or not e.get('between'):
            continue
        pair = e['between']
        if not isinstance(pair, list) or len(pair) != 2:
            chet("boundary: 'between' must be a list of two element ids [id1, id2]")
        a_id, b_id = pair
        if a_id not in placed or b_id not in placed:
            chet(f"boundary: between='{pair}' references unknown id")
        ab, af = placed[a_id]
        bb, bf = placed[b_id]
        dx = abs((bb[0] + bb[2] / 2) - (ab[0] + ab[2] / 2))
        dy = abs((bb[1] + bb[3] / 2) - (ab[1] + ab[3] / 2))
        is_horiz = e.get('dir') == 'x' or (e.get('dir') != 'y' and dy > dx)
        pad = float(e.get('extend', 18))
        if is_horiz:
            e['dir'] = 'x'
            top_f, bot_f = (af, bf) if af[1] <= bf[1] else (bf, af)
            e.setdefault('y', round((top_f[3] + bot_f[1]) / 2, 2))
            e.setdefault('x1', round(min(b[0] for b in all_fulls) - pad, 2) if all_fulls else 0)
            e.setdefault('x2', round(max(b[2] for b in all_fulls) + pad, 2) if all_fulls else 400)
        else:
            e['dir'] = 'y'
            left_f, right_f = (af, bf) if af[0] <= bf[0] else (bf, af)
            e.setdefault('x', round((left_f[2] + right_f[0]) / 2, 2))
            e.setdefault('y1', round(min(b[1] for b in all_fulls) - pad, 2) if all_fulls else 0)
            e.setdefault('y2', round(max(b[3] for b in all_fulls) + pad, 2) if all_fulls else 300)
        e.pop('between', None)
        e.pop('extend', None)

    return out


# ───────────────────────── boundary & callout macros ─────────────────────────
def m_boundary(e, ctx):
    """Trust Boundary / Security Perimeter divider line + badge pill.

    Vertical (default): `{"t": "boundary", "x": 160, "y1": 0, "y2": 360, "text": "DMZ", "color": "err"}`
    Horizontal:         `{"t": "boundary", "dir": "x", "x1": 0, "x2": 640, "y": 180, "text": "VPC", "color": "warn"}`
    """
    c = e.get('color', 'err')
    w = e.get('weight', 2)
    is_horiz = e.get('dir') == 'x'
    bid = e.get('id') or f"bnd@{e.get('x', e.get('x1', 0))},{e.get('y', e.get('y1', 0))}"
    out = []
    if is_horiz:
        x1, x2, y = float(e['x1']), float(e['x2']), float(e['y'])
        out.append({'t': 'line', 'id': f'{bid}~gly~ln', 'points': [[x1, y], [x2, y]],
                    'color': c, 'dashed': e.get('dashed', True), 'dotted': e.get('dotted'), 'weight': w,
                    'under': True})
        if e.get('text'):
            sz = e.get('size', 14)
            txt = str(e['text'])
            tw = max(sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in txt.split('\n')) * sz + 26
            th = max(26, round((txt.count('\n') + 1) * sz * 1.35 + 10))
            pos = e.get('labelPos', 'left')
            lx = (x1 + 14) if pos == 'left' else ((x2 - tw - 14) if pos == 'right' else (x1 + x2 - tw) / 2)
            fill_tok = e.get('fill', c if c in ctx['accent'] else 'soft')
            out.append({'t': 'box', 'id': f'{bid}~gly~pill', 'x': lx, 'y': y - th / 2, 'w': tw, 'h': th,
                        'text': txt, 'size': sz, 'color': c, 'fill': fill_tok, 'weight': 1.5, 'rough': 0})
    else:
        x, y1, y2 = float(e['x']), float(e['y1']), float(e['y2'])
        out.append({'t': 'line', 'id': f'{bid}~gly~ln', 'points': [[x, y1], [x, y2]],
                    'color': c, 'dashed': e.get('dashed', True), 'dotted': e.get('dotted'), 'weight': w,
                    'under': True})
        if e.get('text'):
            sz = e.get('size', 14)
            txt = str(e['text'])
            tw = max(sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in txt.split('\n')) * sz + 26
            th = max(26, round((txt.count('\n') + 1) * sz * 1.35 + 10))
            pos = e.get('labelPos', 'top')
            ly = (y1 - th - 4) if pos == 'top' else ((y2 + 4) if pos == 'bottom' else (y1 + y2 - th) / 2)
            fill_tok = e.get('fill', c if c in ctx['accent'] else 'soft')
            out.append({'t': 'box', 'id': f'{bid}~gly~pill', 'x': x - tw / 2, 'y': ly, 'w': tw, 'h': th,
                        'text': txt, 'size': sz, 'color': c, 'fill': fill_tok, 'weight': 1.5, 'rough': 0})
    return out


def expand_callout(e, hinh, chet):
    """Expand `callout`: two dashed zoom-in projection cone lines from `from` to detail frame `to`."""
    a_id, b_id = e.get('from'), e.get('to')
    if a_id not in hinh or b_id not in hinh:
        chet(f"callout: from='{a_id}' or to='{b_id}' matches no id")
    A, B = hinh[a_id], hinh[b_id]
    acx, acy = A['x'] + A['w'] / 2, A['y'] + A['h'] / 2
    bcx, bcy = B['x'] + B['w'] / 2, B['y'] + B['h'] / 2
    dx, dy = bcx - acx, bcy - acy
    c = e.get('color', 'muted')
    w = e.get('weight', 1.5)
    cid = e.get('id') or f'zoom_{a_id}_{b_id}'
    if abs(dx) >= abs(dy):
        if dx >= 0:  # B is right of A
            p1, q1 = (A['x'] + A['w'], A['y']), (B['x'], B['y'])
            p2, q2 = (A['x'] + A['w'], A['y'] + A['h']), (B['x'], B['y'] + B['h'])
        else:        # B is left of A
            p1, q1 = (A['x'], A['y']), (B['x'] + B['w'], B['y'])
            p2, q2 = (A['x'], A['y'] + A['h']), (B['x'] + B['w'], B['y'] + B['h'])
    else:
        if dy >= 0:  # B is below A
            p1, q1 = (A['x'], A['y'] + A['h']), (B['x'], B['y'])
            p2, q2 = (A['x'] + A['w'], A['y'] + A['h']), (B['x'] + B['w'], B['y'])
        else:        # B is above A
            p1, q1 = (A['x'], A['y']), (B['x'], B['y'] + B['h'])
            p2, q2 = (A['x'] + A['w'], A['y']), (B['x'] + B['w'], B['y'] + B['h'])
    return [
        {'t': 'line', 'id': f'{cid}~gly~z0', 'points': [[p1[0], p1[1]], [q1[0], q1[1]]],
         'color': c, 'dashed': True, 'weight': w, 'under': True},
        {'t': 'line', 'id': f'{cid}~gly~z1', 'points': [[p2[0], p2[1]], [q2[0], q2[1]]],
         'color': c, 'dashed': True, 'weight': w, 'under': True},
    ]


# ───────────────────────── component corner/edge tags ─────────────────────────
def build_component_tags(e, body_box, accent_tokens):
    """Build compact status/metric pill boxes for `tag` / `tags` on a component.

    Automatically avoids the top-right corner when the component already carries an icon badge there.
    """
    raw_tags = []
    if e.get('tag') is not None:
        raw_tags.append(e['tag'])
    if e.get('tags'):
        raw_tags.extend(e['tags'])
    if not raw_tags:
        return []

    x, y, w, h = body_box
    pid = e.get('id') or f"tag@{x:.0f},{y:.0f}"
    has_icon = bool(e.get('icon') or e.get('logo') or e.get('t') == 'node')
    default_col = e.get('color', 'l4')
    if default_col not in accent_tokens and default_col != 'muted':
        default_col = 'l4'

    out = []
    # Stack multiple tags cleanly along top edge if user supplies >1 without explicit pos
    cursor_x = x
    for k, item in enumerate(raw_tags):
        if isinstance(item, str):
            spec = {'text': item}
        elif isinstance(item, dict):
            spec = dict(item)
        else:
            continue
        txt = str(spec.get('text', '')).strip()
        if not txt:
            continue
        sz = spec.get('size', 14)
        tc = spec.get('color', default_col)
        tf = spec.get('fill', tc if tc in accent_tokens else 'soft')
        pw = max(sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in txt.split('\n')) * sz + 18
        ph = max(22, round((txt.count('\n') + 1) * sz * 1.35 + 8))
        # Default placement: top-left if icon badge sits at top-right, else top-right; subsequent tags flow right
        default_pos = 'tl' if (has_icon or len(raw_tags) > 1) else 'tr'
        pos = spec.get('pos', default_pos)
        if pos == 'tl':
            tx = cursor_x if k > 0 else (x + 4)
            ty = y - ph / 2 - 2
            cursor_x = tx + pw + 6
        elif pos == 'tr':
            tx = x + w - pw - 4
            ty = y - ph / 2 - 2
        elif pos == 'top':
            tx = x + (w - pw) / 2
            ty = y - ph - 4
        elif pos == 'bl':
            tx = x + 4
            ty = y + h - ph / 2 + 2
        elif pos == 'br':
            tx = x + w - pw - 4
            ty = y + h - ph / 2 + 2
        elif pos == 'bottom':
            tx = x + (w - pw) / 2
            ty = y + h + 4
        else:
            tx = x + 4
            ty = y - ph / 2 - 2

        out.append({
            't': 'box', 'id': f'{pid}~gly~tag{k}',
            'x': round(tx, 1), 'y': round(ty, 1), 'w': round(pw, 1), 'h': round(ph, 1),
            'text': txt, 'size': sz, 'color': tc, 'fill': tf,
            'weight': 1.5, 'rough': 0,
        })
    return out
