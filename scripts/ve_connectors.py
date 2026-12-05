"""Connector, routing, edge-decoration, and Excalidraw editability engine for scripts/ve.py.

Pure-Python geometry module (zero Playwright/browser dependencies, fully unit-testable):
- Rounded orthogonal corners (`fillet_corners`) with straight legs and smooth quarter-circle arcs
- Line-jump bridge humps (`apply_line_jumps`) at orthogonal arrow intersections
- U-turn detours (`u-top`, `u-bottom`, `u-left`, `u-right`) and obstacle-avoiding `route: "auto"`
- Automatic port spreading (`spread_arrow_ports`) when multiple unpinned arrows share a shape edge
- High-level connector macros: `fanout` (1 -> N bus), `fanin` (N -> 1 merge bus), `pair` (bidirectional req/res)
- Edge decorations: `double` strokes, circular `step` badges, and `pill` / `protocol` chips
- Excalidraw v2 `groupIds` + native `startBinding`/`endBinding` + `boundElements` post-processor
"""
from __future__ import annotations

import copy
import math

ORTHO_ROUTES = ('hv', 'vh', 'hvh', 'vhv', 'u-top', 'u-bottom', 'u-left', 'u-right')
U_ROUTES = {'u-top': 'top', 'u-bottom': 'bottom', 'u-left': 'left', 'u-right': 'right'}
BINDABLE_TYPES = ('rectangle', 'ellipse', 'diamond')


# ───────────────────────── geometry helpers ─────────────────────────
def fillet_corners(pts, radius=10):
    """Replace sharp corners in a 3+ point polyline with smooth tangent quadratic-Bezier arcs.

    Straight segments stay dead-straight (unlike Excalidraw's spline roundness which bows legs),
    while each turn receives a crisp arc of radius `r = min(radius, 0.42 * min(L1, L2))`.
    """
    if not radius or radius <= 0 or len(pts) < 3:
        return [tuple(p) for p in pts]
    out = [tuple(pts[0])]
    for i in range(1, len(pts) - 1):
        p0, pc, p1 = pts[i - 1], pts[i], pts[i + 1]
        dx1, dy1 = pc[0] - p0[0], pc[1] - p0[1]
        dx2, dy2 = p1[0] - pc[0], p1[1] - pc[1]
        l1, l2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
        if l1 < 1e-6 or l2 < 1e-6:
            out.append(tuple(pc))
            continue
        u1x, u1y = dx1 / l1, dy1 / l1
        u2x, u2y = dx2 / l2, dy2 / l2
        # Skip nearly collinear points
        if abs(u1x * u2y - u1y * u2x) < 0.12:
            out.append(tuple(pc))
            continue
        r = min(float(radius), l1 * 0.42, l2 * 0.42)
        if r < 2.0:
            out.append(tuple(pc))
            continue
        ax, ay = pc[0] - u1x * r, pc[1] - u1y * r
        bx, by = pc[0] + u2x * r, pc[1] + u2y * r
        for t in (0.0, 0.25, 0.5, 0.75, 1.0):
            mt = 1.0 - t
            qx = mt * mt * ax + 2 * mt * t * pc[0] + t * t * bx
            qy = mt * mt * ay + 2 * mt * t * pc[1] + t * t * by
            out.append((qx, qy))
    out.append(tuple(pts[-1]))
    return out


def _seg_intersect(p1, p2, q1, q2, end_margin=14.0):
    """Strict interior intersection `(t, x, y)` of segments p1-p2 and q1-q2 with endpoint clearance."""
    dx1, dy1 = p2[0] - p1[0], p2[1] - p1[1]
    dx2, dy2 = q2[0] - q1[0], q2[1] - q1[1]
    l1, l2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
    if l1 < end_margin * 2 + 2 or l2 < 8:
        return None
    det = dx1 * dy2 - dy1 * dx2
    if abs(det) / (l1 * l2) < 0.4:  # ignore shallow/parallel (< ~24 deg)
        return None
    t = ((q1[0] - p1[0]) * dy2 - (q1[1] - p1[1]) * dx2) / det
    u = ((q1[0] - p1[0]) * dy1 - (q1[1] - p1[1]) * dx1) / det
    m1 = end_margin / l1
    m2 = min(6.0 / l2, 0.2)
    if m1 < t < 1.0 - m1 and m2 < u < 1.0 - m2:
        return t, p1[0] + t * dx1, p1[1] + t * dy1
    return None


def apply_line_jumps(pts, other_segments, radius=6.0):
    """Insert small semicircular bridge arcs wherever `pts` crosses `other_segments`."""
    if not other_segments or len(pts) < 2 or radius <= 0:
        return [tuple(p) for p in pts]
    out = [tuple(pts[0])]
    for i in range(len(pts) - 1):
        p0, p1 = pts[i], pts[i + 1]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        L = math.hypot(dx, dy)
        if L < radius * 4 + 8:
            out.append(tuple(p1))
            continue
        hits = []
        for q0, q1 in other_segments:
            res = _seg_intersect(p0, p1, q0, q1, end_margin=radius + 8.0)
            if res is not None:
                hits.append(res)
        if not hits:
            out.append(tuple(p1))
            continue
        hits.sort(key=lambda h: h[0])
        # Deduplicate hits too close to each other
        kept = []
        for h in hits:
            if not kept or (h[0] - kept[-1][0]) * L >= radius * 2.6:
                kept.append(h)
        ux, uy = dx / L, dy / L
        # Perpendicular normal pointing visually "up" for horizontal or "left" for vertical
        nx, ny = -uy, ux
        if abs(dx) >= abs(dy):
            if ny > 0:
                nx, ny = -nx, -ny
        else:
            if nx > 0:
                nx, ny = -nx, -ny
        for _t, ix, iy in kept:
            for ang in (180, 135, 90, 45, 0):
                rad = math.radians(ang)
                ca, sa = math.cos(rad), math.sin(rad)
                out.append((ix + ux * (ca * radius) + nx * (sa * radius),
                            iy + uy * (ca * radius) + ny * (sa * radius)))
        out.append(tuple(p1))
    return out


def offset_polyline(pts, d):
    """Offset a polyline perpendicular to its segments by `d` units (for `double: true` edges)."""
    if len(pts) < 2:
        return [tuple(p) for p in pts]
    norms = []
    for i in range(len(pts) - 1):
        dx, dy = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
        L = math.hypot(dx, dy) or 1.0
        norms.append((-dy / L, dx / L))
    out = []
    for i, (px, py) in enumerate(pts):
        if i == 0:
            nx, ny = norms[0]
        elif i == len(pts) - 1:
            nx, ny = norms[-1]
        else:
            nx = norms[i - 1][0] + norms[i][0]
            ny = norms[i - 1][1] + norms[i][1]
            L = math.hypot(nx, ny)
            if L < 1e-4:
                nx, ny = norms[i]
            else:
                # Miter limit to prevent spikes at acute angles
                dot = norms[i - 1][0] * (nx / L) + norms[i - 1][1] * (ny / L)
                scale = min(1.0 / max(dot, 0.5), 1.6)
                nx, ny = (nx / L) * scale, (ny / L) * scale
        out.append((px + nx * d, py + ny * d))
    return out


def path_length(pts):
    return sum(math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(len(pts) - 1))


def point_along(pts, at=0.5):
    """Return `(x, y, is_horizontal)` at fraction (`<= 1`) or distance (`> 1`) along `pts`."""
    segs = [(pts[k], pts[k + 1], math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]))
            for k in range(len(pts) - 1)]
    tot = sum(s[2] for s in segs) or 1.0
    rem = at * tot if at <= 1.0 else min(float(at), tot)
    for p0, p1, L in segs:
        if rem <= L or (p0, p1, L) == segs[-1]:
            f = rem / (L or 1.0)
            lx = p0[0] + (p1[0] - p0[0]) * f
            ly = p0[1] + (p1[1] - p0[1]) * f
            return lx, ly, abs(p1[0] - p0[0]) >= abs(p1[1] - p0[1])
        rem -= L
    return pts[0][0], pts[0][1], True


# ───────────────────────── routing: u-turns & auto ─────────────────────────
def _u_route_pts(e, a, b, mep, lui):
    """Compute U-turn detour points (`u-top`, `u-bottom`, `u-left`, `u-right`)."""
    r = e['route']
    side = U_ROUTES[r]
    fs = e.get('fromSide', side)
    ts = e.get('toSide', side)
    p = mep(a, fs, e.get('fromAt', 0.5))
    q = mep(b, ts, e.get('toAt', 0.5))
    clr = e.get('clearance', 36)
    sh = e.get('shift', 0)
    if r == 'u-top':
        my = min(a['y'] - a.get('padT', 0), b['y'] - b.get('padT', 0), p[1], q[1]) - clr + sh
        mid = [(p[0], my), (q[0], my)]
    elif r == 'u-bottom':
        my = max(a['y'] + a['h'], b['y'] + b['h'], p[1], q[1]) + clr + sh
        mid = [(p[0], my), (q[0], my)]
    elif r == 'u-left':
        mx = min(a['x'], b['x'], p[0], q[0]) - clr + sh
        mid = [(mx, p[1]), (mx, q[1])]
    else:  # u-right
        mx = max(a['x'] + a['w'] + a.get('padR', 0), b['x'] + b['w'] + b.get('padR', 0), p[0], q[0]) + clr + sh
        mid = [(mx, p[1]), (mx, q[1])]
    p2, q2 = lui(p, mid[0]), lui(q, mid[-1])
    return [p2] + mid + [q2], True


def auto_route_arrow(e, a, b, than, base_duong, xuyen_fn):
    """Choose the shortest obstacle-free route for `route: "auto"`."""
    base = {k: v for k, v in e.items() if k not in ('route', 'shift', 'bend', 'clearance')}
    # 1. Straight path first if completely unobstructed
    p_str, _ = base_duong(base, a, b)
    if xuyen_fn(p_str, a, b, than, co=-8) is None:
        return p_str, False

    ca_x, ca_y = a['x'] + a['w'] / 2, a['y'] + a['h'] / 2
    cb_x, cb_y = b['x'] + b['w'] / 2, b['y'] + b['h'] / 2
    horiz = abs(cb_x - ca_x) >= abs(cb_y - ca_y)

    cands = []
    if horiz:
        primary = ('hvh', 'hv', 'vh', 'vhv')
        u_dirs = ('u-top', 'u-bottom', 'u-left', 'u-right')
    else:
        primary = ('vhv', 'vh', 'hv', 'hvh')
        u_dirs = ('u-left', 'u-right', 'u-top', 'u-bottom')

    for r in primary:
        cands.append({'route': r})
    for sh in (-44, 44, -88, 88, -132, 132):
        cands.append({'route': 'hvh' if horiz else 'vhv', 'shift': sh})
    for u in u_dirs:
        for clr in (36, 68, 104, 144):
            cands.append({'route': u, 'clearance': clr})

    best = None
    best_len = 1e18
    for cand in cands:
        spec_c = dict(base, **cand)
        pts, sharp = base_duong(spec_c, a, b)
        if xuyen_fn(pts, a, b, than, co=-10) is None:
            # Prefer fewer turns slightly (tie-break by total length + small penalty per segment)
            score = path_length(pts) + (len(pts) - 2) * 14
            if score < best_len:
                best_len = score
                best = (pts, sharp)
    if best is not None:
        return best

    # Fallback: curved bend detours
    for bnd in (55, -55, 95, -95, 145, -145):
        pts, sharp = base_duong(dict(base, bend=bnd), a, b)
        if xuyen_fn(pts, a, b, than, co=-8) is None:
            return pts, sharp

    # Final fallback: standard orthogonal route
    return base_duong(dict(base, route='hvh' if horiz else 'vhv'), a, b)


# ───────────────────────── auto port spread ─────────────────────────
def _infer_side(shape, tx, ty):
    """Determine which side of `shape` a ray toward `(tx, ty)` exits through."""
    cx, cy = shape['x'] + shape['w'] / 2, shape['y'] + shape['h'] / 2
    dx, dy = tx - cx, ty - cy
    hw = max(shape['w'] / 2, 1.0)
    hh = max(shape['h'] / 2, 1.0)
    if abs(dx) / hw >= abs(dy) / hh:
        return 'right' if dx >= 0 else 'left'
    return 'bottom' if dy >= 0 else 'top'


def spread_arrow_ports(els, hinh):
    """Auto-distribute `fromAt`/`toAt` when multiple unpinned arrows share one side of a shape.

    Mutates shallow copies of arrow dicts in a returned list so original spec dicts stay intact.
    Skips arrows with explicit `fromAt`/`toAt`, self-loops, `bend`, `bar`, `note_ptr`, `axis`,
    `legend`, or `_no_spread` (such as tree branches).
    """
    out = [dict(e) if isinstance(e, dict) and e.get('t') == 'arrow' else e for e in els]
    # Map (shape_id, side) -> list of (arrow_idx, role 'from'|'to', other_center, other_id, has_explicit_side, is_ortho)
    groups: dict[tuple[str, str], list] = {}
    for idx, e in enumerate(out):
        if not isinstance(e, dict) or e.get('t') != 'arrow' or 'points' in e:
            continue
        a_id, b_id = e.get('from'), e.get('to')
        if not a_id or not b_id or a_id == b_id or a_id not in hinh or b_id not in hinh:
            continue
        if e.get('bend') or e.get('bar') or e.get('note_ptr') or e.get('axis') or e.get('legend') or e.get('_no_spread'):
            continue
        A, B = hinh[a_id], hinh[b_id]
        ca = (A['x'] + A['w'] / 2, A['y'] + A['h'] / 2)
        cb = (B['x'] + B['w'] / 2, B['y'] + B['h'] / 2)
        r = e.get('route')
        is_ortho = r in ORTHO_ROUTES or r == 'auto'
        # Source end
        if e.get('fromAt') is None:
            fs = e.get('fromSide') or (U_ROUTES[r] if r in U_ROUTES else _infer_side(A, *cb))
            groups.setdefault((a_id, fs), []).append((idx, 'from', cb, b_id, bool(e.get('fromSide')), is_ortho))
        # Target end
        if e.get('toAt') is None:
            ts = e.get('toSide') or (U_ROUTES[r] if r in U_ROUTES else _infer_side(B, *ca))
            groups.setdefault((b_id, ts), []).append((idx, 'to', ca, a_id, bool(e.get('toSide')), is_ortho))

    # Track already-pinned ports on the same (shape, side) to avoid landing on them
    pinned: dict[tuple[str, str], list[float]] = {}
    for e in out:
        if not isinstance(e, dict) or e.get('t') != 'arrow' or 'points' in e:
            continue
        if e.get('from') and e.get('fromSide') and e.get('fromAt') is not None:
            pinned.setdefault((e['from'], e['fromSide']), []).append(float(e['fromAt']))
        if e.get('to') and e.get('toSide') and e.get('toAt') is not None:
            pinned.setdefault((e['to'], e['toSide']), []).append(float(e['toAt']))

    for (sid, side), items in groups.items():
        if len(items) < 2:
            continue
        # Only spread if arrows would actually share a port (explicit same side, orthogonal,
        # opposite pair a<->b, or multiple arrows hitting the same side of a box/component).
        # Skip pure straight radial fan-out from a diamond (decision points look better from tips).
        shape = hinh[sid]
        if shape.get('shape', shape.get('t')) == 'diamond' and not any(it[4] or it[5] for it in items):
            continue
        # Check if any pair in items is opposing (a->b and b->a), explicit side, orthogonal, or within tight angle
        has_explicit = any(it[4] for it in items)
        has_ortho = any(it[5] for it in items)
        other_ids = [it[3] for it in items]
        has_opposite_pair = len(other_ids) != len(set(other_ids))
        # Also spread whenever >= 2 arrows enter/leave the same side and their targets aren't widely splayed
        # (e.g. two services pointing into Postgres left side)
        axis = 1 if side in ('left', 'right') else 0
        coords = [it[2][axis] for it in items]
        span = max(coords) - min(coords)
        shape_span = shape['h'] if axis == 1 else shape['w']
        should_spread = has_explicit or has_ortho or has_opposite_pair or (span < shape_span * 3.5)
        if not should_spread:
            continue

        # Sort by opposite endpoint coordinate along edge, breaking ties consistently by
        # canonical edge pair so opposing arrows a->b and b->a stay parallel (never cross!).
        def _sort_key(it):
            idx, role, oc, oid, _ex, _or = it
            e_ref = out[idx]
            # For opposing pair (a->b vs b->a), put canonical a->b first on BOTH ends so lines stay parallel
            pair_ord = 0 if e_ref['from'] < e_ref['to'] else 1
            return (round(oc[axis], 1), pair_ord, idx)

        items.sort(key=_sort_key)
        k = len(items)
        if k == 2:
            slots = [0.32, 0.68]
        else:
            lo, hi = (0.18, 0.82) if k >= 4 else (0.22, 0.78)
            slots = [round(lo + (hi - lo) * i / (k - 1), 3) for i in range(k)]

        # Gently nudge away from any explicitly pinned port on this side
        used = pinned.get((sid, side), [])
        if used:
            adj = []
            for s in slots:
                for u in used:
                    if abs(s - u) < 0.08:
                        s = min(0.88, s + 0.1) if s >= u else max(0.12, s - 0.1)
                adj.append(round(s, 3))
            slots = adj

        for (idx, role, _oc, _oid, _ex, _or), at in zip(items, slots):
            e_mut = out[idx]
            if role == 'from':
                e_mut['fromSide'] = side
                e_mut['fromAt'] = at
            else:
                e_mut['toSide'] = side
                e_mut['toAt'] = at
    return out


# ───────────────────────── high-level connector macros ─────────────────────────
def _resolve_dir(src_box, dst_boxes, explicit_dir=None):
    if explicit_dir in ('right', 'left', 'down', 'up'):
        return explicit_dir
    sx, sy = src_box['x'] + src_box['w'] / 2, src_box['y'] + src_box['h'] / 2
    tx = sum(b['x'] + b['w'] / 2 for b in dst_boxes) / len(dst_boxes)
    ty = sum(b['y'] + b['h'] / 2 for b in dst_boxes) / len(dst_boxes)
    dx, dy = tx - sx, ty - sy
    if abs(dx) >= abs(dy):
        return 'right' if dx >= 0 else 'left'
    return 'down' if dy >= 0 else 'up'


def _expand_bus(e, hinh, mep, lui, chet, mode='fanout'):
    """Expand `fanout` (1 -> N trunk-and-branch bus) or `fanin` (N -> 1 merge bus)."""
    is_out = mode == 'fanout'
    hub_id = e['from'] if is_out else e['to']
    raw_peers = e['to'] if is_out else e['from']
    if not isinstance(raw_peers, list) or not raw_peers:
        chet(f"{mode}: {'to' if is_out else 'from'} must be a non-empty list of shape ids")
    if hub_id not in hinh:
        chet(f"{mode}: {'from' if is_out else 'to'}='{hub_id}' matches no id")
    peers = []
    for item in raw_peers:
        spec = {'id': item} if isinstance(item, str) else dict(item)
        pid = spec.get('id')
        if pid not in hinh:
            chet(f"{mode}: target '{pid}' matches no id")
        peers.append(spec)

    hub = hinh[hub_id]
    peer_boxes = [hinh[p['id']] for p in peers]
    d = _resolve_dir(hub, peer_boxes, e.get('dir'))
    if not is_out:
        # For fanin, `dir` describes flow direction (peers -> hub), so invert hub-to-peers vector
        if not e.get('dir'):
            inv = {'right': 'left', 'left': 'right', 'down': 'up', 'up': 'down'}
            d = inv[d]
    # Normalize geometric orientation: hub_side is the side of hub facing the spine
    if is_out:
        hub_side = {'right': 'right', 'left': 'left', 'down': 'bottom', 'up': 'top'}[d]
        peer_side = {'right': 'left', 'left': 'right', 'down': 'top', 'up': 'bottom'}[d]
    else:
        hub_side = {'right': 'left', 'left': 'right', 'down': 'top', 'up': 'bottom'}[d]
        peer_side = {'right': 'right', 'left': 'left', 'down': 'bottom', 'up': 'top'}[d]

    horiz = hub_side in ('left', 'right')
    c = e.get('color', 'ink')
    w = e.get('weight', 2)
    dashed = e.get('dashed')
    dotted = e.get('dotted')
    corner = e.get('corner', 8 if e.get('elbow', True) else 0)
    sh = e.get('shift', 0)

    hp = mep(hub, hub_side, e.get('fromAt' if is_out else 'toAt', 0.5))
    peer_pts = [mep(hinh[p['id']], p.get('toSide' if is_out else 'fromSide', peer_side),
                    p.get('toAt' if is_out else 'fromAt', 0.5)) for p in peers]

    out = []
    if horiz:
        # Place spine halfway between hub edge and nearest peer edge
        if hub_side == 'right':
            near_x = min(q[0] for q in peer_pts)
        else:
            near_x = max(q[0] for q in peer_pts)
        sx = (hp[0] + near_x) / 2 + sh
        hp_c = lui(hp, (sx, hp[1]))
        ys = [hp[1]] + [q[1] for q in peer_pts]
        # Trunk (hub <-> spine)
        if is_out:
            trunk = {'t': 'line', 'points': [[hp_c[0], hp_c[1]], [sx, hp[1]]],
                     'color': c, 'weight': w, 'dashed': dashed, 'dotted': dotted}
            out.append(trunk)
            if e.get('text'):
                sz = e.get('size', 15)
                out.append({'t': 'text', 'x': (hp_c[0] + sx) / 2, 'y': hp[1] - sz * 1.35 - 4,
                            'text': str(e['text']), 'size': sz, 'color': e.get('labelColor', c), 'align': 'center'})
            if e.get('step') is not None:
                out.append({'t': 'badge', 'x': (hp_c[0] + sx) / 2 - 12, 'y': hp[1] - 12, 'd': 24,
                            'n': e['step'], 'size': 14, 'color': e.get('stepColor', c)})
        else:
            trunk_arr = {'t': 'arrow', 'points': [[sx, hp[1]], [hp_c[0], hp_c[1]]],
                         'color': c, 'weight': w, 'dashed': dashed, 'dotted': dotted,
                         'head': e.get('head', 'arrow'), 'bar': True}
            for k in ('text', 'size', 'labelColor', 'labelAt', 'labelDx', 'labelDy', 'step', 'stepColor', 'pill', 'protocol', 'labelStyle', 'double'):
                if k in e:
                    trunk_arr[k] = e[k]
            out.append(trunk_arr)
        # Spine (vertical) + branches (with smooth rounded elbows on outermost branches when corner > 0)
        y_lo, y_hi = min(ys), max(ys)
        peer_ys = [q[1] for q in peer_pts]
        p_lo, p_hi = min(peer_ys), max(peer_ys)
        r_top = min(corner, abs(near_x - sx) * 0.45, (p_hi - p_lo) * 0.3) if (corner > 0 and p_lo == y_lo and hp[1] > p_lo + 4 and len(peers) >= 2) else 0
        r_bot = min(corner, abs(near_x - sx) * 0.45, (p_hi - p_lo) * 0.3) if (corner > 0 and p_hi == y_hi and hp[1] < p_hi - 4 and len(peers) >= 2) else 0
        if r_top < 3:
            r_top = 0
        if r_bot < 3:
            r_bot = 0
        sp_lo, sp_hi = y_lo + r_top, y_hi - r_bot
        if sp_hi - sp_lo > 2:
            out.append({'t': 'line', 'points': [[sx, sp_lo], [sx, sp_hi]],
                        'color': c, 'weight': w, 'dashed': dashed, 'dotted': dotted})
        used_top, used_bot = False, False
        for spec, q in zip(peers, peer_pts):
            qc = lui(q, (sx, q[1]))
            bc = spec.get('color', c)
            bd = spec.get('dashed', dashed)
            if r_top and not used_top and abs(q[1] - p_lo) < 1e-6:
                used_top = True
                br_pts = [[sx, sp_lo], [sx, q[1]], [qc[0], qc[1]]]
                br_cr = r_top
            elif r_bot and not used_bot and abs(q[1] - p_hi) < 1e-6:
                used_bot = True
                br_pts = [[sx, sp_hi], [sx, q[1]], [qc[0], qc[1]]]
                br_cr = r_bot
            else:
                br_pts = [[sx, q[1]], [qc[0], qc[1]]]
                br_cr = 0
            if is_out:
                br = {'t': 'arrow', 'points': br_pts,
                      'color': bc, 'weight': spec.get('weight', w), 'dashed': bd, 'dotted': dotted,
                      'head': spec.get('head', e.get('head', 'arrow')), 'bar': True,
                      '_bind_to': spec['id']}
                if br_cr:
                    br['corner'] = br_cr
                if spec.get('text'):
                    br['text'] = spec['text']
                    br['size'] = spec.get('size', e.get('size', 15))
                    br.setdefault('labelDy', spec.get('labelDy', -14))
                    if 'labelAt' in spec:
                        br['labelAt'] = spec['labelAt']
                    elif br_cr:
                        # Place label centered over the horizontal leg (not at the corner turn!)
                        horiz_len = abs(qc[0] - sx)
                        tot_len = br_cr + horiz_len
                        br['labelAt'] = round((br_cr + horiz_len * 0.5) / max(tot_len, 1), 3)
                for k in ('labelColor', 'step', 'stepColor', 'pill', 'protocol', 'labelStyle', 'double'):
                    if k in spec:
                        br[k] = spec[k]
                out.append(br)
            else:
                in_pts = list(reversed(br_pts))
                br = {'t': 'line', 'points': in_pts,
                      'color': bc, 'weight': spec.get('weight', w), 'dashed': bd, 'dotted': dotted}
                if br_cr:
                    br['corner'] = br_cr
                out.append(br)
                if spec.get('text'):
                    sz = spec.get('size', e.get('size', 15))
                    out.append({'t': 'text', 'x': (qc[0] + sx) / 2, 'y': q[1] - sz * 1.35 - 4,
                                'text': str(spec['text']), 'size': sz, 'color': spec.get('labelColor', bc), 'align': 'center'})
    else:
        # Vertical flow (down/up): horizontal spine at sy
        if hub_side == 'bottom':
            near_y = min(q[1] for q in peer_pts)
        else:
            near_y = max(q[1] for q in peer_pts)
        sy = (hp[1] + near_y) / 2 + sh
        hp_c = lui(hp, (hp[0], sy))
        xs = [hp[0]] + [q[0] for q in peer_pts]
        if is_out:
            out.append({'t': 'line', 'points': [[hp_c[0], hp_c[1]], [hp[0], sy]],
                        'color': c, 'weight': w, 'dashed': dashed, 'dotted': dotted})
            if e.get('text'):
                sz = e.get('size', 15)
                out.append({'t': 'text', 'x': hp[0] + 10, 'y': (hp_c[1] + sy) / 2 - sz * 0.65,
                            'text': str(e['text']), 'size': sz, 'color': e.get('labelColor', c), 'align': 'left'})
            if e.get('step') is not None:
                out.append({'t': 'badge', 'x': hp[0] - 11, 'y': (hp_c[1] + sy) / 2 - 11, 'd': 22,
                            'n': e['step'], 'size': 13, 'color': e.get('stepColor', c)})
        else:
            trunk_arr = {'t': 'arrow', 'points': [[hp[0], sy], [hp_c[0], hp_c[1]]],
                         'color': c, 'weight': w, 'dashed': dashed, 'dotted': dotted,
                         'head': e.get('head', 'arrow'), 'bar': True}
            for k in ('text', 'size', 'labelColor', 'labelAt', 'labelDx', 'labelDy', 'step', 'stepColor', 'pill', 'protocol', 'labelStyle', 'double'):
                if k in e:
                    trunk_arr[k] = e[k]
            out.append(trunk_arr)
        x_lo, x_hi = min(xs), max(xs)
        if x_hi - x_lo > 2:
            out.append({'t': 'line', 'points': [[x_lo, sy], [x_hi, sy]],
                        'color': c, 'weight': w, 'dashed': dashed, 'dotted': dotted})
        for spec, q in zip(peers, peer_pts):
            qc = lui(q, (q[0], sy))
            bc = spec.get('color', c)
            bd = spec.get('dashed', dashed)
            if is_out:
                br = {'t': 'arrow', 'points': [[q[0], sy], [qc[0], qc[1]]],
                      'color': bc, 'weight': spec.get('weight', w), 'dashed': bd, 'dotted': dotted,
                      'head': spec.get('head', e.get('head', 'arrow')), 'bar': True,
                      '_bind_to': spec['id']}
                if spec.get('text'):
                    br['text'] = spec['text']
                    br['size'] = spec.get('size', e.get('size', 15))
                    br.setdefault('labelDx', spec.get('labelDx', 12))
                for k in ('labelColor', 'step', 'stepColor', 'pill', 'protocol', 'labelStyle', 'double'):
                    if k in spec:
                        br[k] = spec[k]
                out.append(br)
            else:
                out.append({'t': 'line', 'points': [[qc[0], qc[1]], [q[0], sy]],
                            'color': bc, 'weight': spec.get('weight', w), 'dashed': bd, 'dotted': dotted})
                if spec.get('text'):
                    sz = spec.get('size', e.get('size', 15))
                    out.append({'t': 'text', 'x': q[0] + 10, 'y': (qc[1] + sy) / 2 - sz * 0.65,
                                'text': str(spec['text']), 'size': sz, 'color': spec.get('labelColor', bc), 'align': 'left'})
    return out


def _expand_pair(e, hinh, chet):
    """Expand `pair`: two parallel (or symmetrically curved) request/reply arrows between `from` and `to`."""
    a_id, b_id = e.get('from'), e.get('to')
    if a_id not in hinh or b_id not in hinh:
        chet(f"pair: from='{a_id}' or to='{b_id}' matches no id")
    A, B = hinh[a_id], hinh[b_id]
    dx = (B['x'] + B['w'] / 2) - (A['x'] + A['w'] / 2)
    dy = (B['y'] + B['h'] / 2) - (A['y'] + A['h'] / 2)
    horiz = abs(dx) >= abs(dy)

    c_req = e.get('reqColor', e.get('color', 'ink'))
    c_res = e.get('resColor', e.get('color', 'muted'))
    sz = e.get('size', 15)
    w = e.get('weight', 2)
    curved = bool(e.get('curved'))
    spread = float(e.get('spread', 0.30))
    at_a, at_b = max(0.15, min(0.45, spread)), min(0.85, max(0.55, 1.0 - spread))

    req = {'t': 'arrow', 'from': a_id, 'to': b_id, 'color': c_req, 'weight': w, 'size': sz,
           'dashed': e.get('reqDashed', False), '_no_spread': True}
    res = {'t': 'arrow', 'from': b_id, 'to': a_id, 'color': c_res, 'weight': e.get('resWeight', w), 'size': sz,
           'dashed': e.get('resDashed', True), '_no_spread': True}

    if curved:
        bnd = e.get('bend', 24)
        req['bend'] = bnd
        res['bend'] = bnd
    elif horiz:
        fs, ts = ('right', 'left') if dx >= 0 else ('left', 'right')
        req.update(fromSide=fs, toSide=ts, fromAt=at_a, toAt=at_a)
        res.update(fromSide=ts, toSide=fs, fromAt=at_b, toAt=at_b)
    else:
        fs, ts = ('bottom', 'top') if dy >= 0 else ('top', 'bottom')
        req.update(fromSide=fs, toSide=ts, fromAt=at_a, toAt=at_a)
        res.update(fromSide=ts, toSide=fs, fromAt=at_b, toAt=at_b)

    if e.get('req'):
        req['text'] = e['req']
        lines_req = str(e['req']).count('\n') + 1
        if not curved:
            if horiz:
                req['labelDy'] = -(round(lines_req * sz * 1.35 / 2) + 6)
            else:
                req['labelDx'] = -(round(max(len(l) for l in str(e['req']).split('\n')) * sz * 0.52 / 2) + 12)
    if e.get('res'):
        res['text'] = e['res']
        lines_res = str(e['res']).count('\n') + 1
        if not curved:
            if horiz:
                res['labelDy'] = round(lines_res * sz * 1.35 / 2) + 6
            else:
                res['labelDx'] = round(max(len(l) for l in str(e['res']).split('\n')) * sz * 0.52 / 2) + 12

    for k, dst_k in (('reqStep', 'step'), ('reqPill', 'pill'), ('reqHead', 'head'), ('labelStyle', 'labelStyle')):
        if k in e:
            req[dst_k] = e[k]
    for k, dst_k in (('resStep', 'step'), ('resPill', 'pill'), ('resHead', 'head'), ('labelStyle', 'labelStyle')):
        if k in e:
            res[dst_k] = e[k]
    return [req, res]


def expand_high_level_connectors(els, hinh, mep, lui, chet, bung_fn):
    """Expand `fanout`, `fanin`, and `pair` entries after `hinh` is built."""
    out = []
    for e in els:
        t = e.get('t') if isinstance(e, dict) else None
        if t in ('fanout', 'fanin'):
            out.extend(bung_fn(_expand_bus(e, hinh, mep, lui, chet, mode=t)))
        elif t == 'pair':
            out.extend(_expand_pair(e, hinh, chet))
        else:
            out.append(e)
    return out


# ───────────────────────── edge decorations ─────────────────────────
def build_edge_decorations(e, i, pts, c_hex, mau, nen, rong_chu, tint_fails, accent_tokens):
    """Build optional `step` circular badge and `pill`/`protocol` chip on an arrow.

    Returns `(extra_skeleton_elements, suppress_default_label)`.
    All emitted shapes carry `~gly~` in their IDs so geometric lints do not treat them as stray boxes.
    """
    extras = []
    suppress_label = False
    color_tok = e.get('color', 'ink')
    op = e.get('opacity', 100)

    # 1. Protocol / pill chip (either standalone `pill`/`protocol`, or `labelStyle: "pill"` replacing text)
    pill_txt = e.get('pill') or e.get('protocol')
    is_label_pill = (e.get('labelStyle') == 'pill' and bool(e.get('text')))
    if is_label_pill and not pill_txt:
        pill_txt = str(e['text'])
        suppress_label = True

    pill_box = None
    if pill_txt:
        sz = e.get('pillSize', min(e.get('size', 15), 15))
        lines = str(pill_txt).split('\n')
        pw = max((sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in lines), default=1) * sz + 24
        ph = max(26, round(len(lines) * sz * 1.35 + 12))
        default_at = 0.5 if (suppress_label or not e.get('text')) else 0.28
        at = e.get('pillAt', e.get('labelAt', default_at) if suppress_label else default_at)
        px, py, _horiz = point_along(pts, at)
        px += e.get('pillDx', e.get('labelDx', 0) if suppress_label else 0)
        py += e.get('pillDy', e.get('labelDy', 0) if suppress_label else 0)
        pfill = e.get('pillFill', 'soft')
        pcol = e.get('pillColor', color_tok)
        p_bg = nen(pfill)
        p_sc = mau(pcol)
        # Ensure text inside pill has crisp contrast in both themes
        t_sc = mau(e.get('labelColor', pcol))
        if pfill != 'soft' and (p_bg.lower(), t_sc.lower()) in tint_fails:
            t_sc = mau('ink')
        pill_box = (px - pw / 2, py - ph / 2, pw, ph)
        extras.append({
            'type': 'rectangle', 'id': f'_ar{i}~gly~pl',
            'x': pill_box[0], 'y': pill_box[1], 'width': pw, 'height': ph,
            'strokeColor': p_sc, 'backgroundColor': p_bg, 'fillStyle': 'solid',
            'strokeWidth': 1.5, 'roughness': 0, 'opacity': op, 'strokeStyle': 'solid',
            'roundness': {'type': 3},
            'label': {'text': str(pill_txt), 'fontSize': sz, 'strokeColor': t_sc,
                      'textAlign': 'center', 'verticalAlign': 'middle'},
        })

    # 2. Circular step badge on the edge (`step: 1` or `edgeBadge: 1`)
    step_val = e.get('step') if e.get('step') is not None else e.get('edgeBadge')
    if step_val is not None:
        d = e.get('stepSize', 24)
        sc_tok = e.get('stepColor', color_tok if color_tok in accent_tokens else 'l4')
        sf_tok = sc_tok if sc_tok in accent_tokens else 'soft'
        s_bg = nen(sf_tok)
        s_sc = mau(sc_tok)
        t_sc = mau('ink') if (sf_tok != 'soft' and (s_bg.lower(), s_sc.lower()) in tint_fails) else s_sc
        has_mid = bool(e.get('text') or pill_txt)
        p_len = path_length(pts)
        default_at = 0.18 if (has_mid and p_len >= 95) else 0.5
        at = e.get('stepAt', e.get('badgeAt', default_at))
        bx, by, _ = point_along(pts, at)
        # If step badge would collide with the pill on the same arrow, dock it cleanly to the pill's left edge
        if pill_box is not None and e.get('stepAt') is None and e.get('badgeAt') is None:
            px0, py0, pw0, ph0 = pill_box
            if px0 - d / 2 - 4 <= bx <= px0 + pw0 + d / 2 + 4 and py0 - d / 2 - 4 <= by <= py0 + ph0 + d / 2 + 4:
                bx = px0 - d / 2 - 4
                by = py0 + ph0 / 2
        extras.append({
            'type': 'ellipse', 'id': f'_ar{i}~gly~sb',
            'x': bx - d / 2, 'y': by - d / 2, 'width': d, 'height': d,
            'strokeColor': s_sc, 'backgroundColor': s_bg, 'fillStyle': 'solid',
            'strokeWidth': 2, 'roughness': 1, 'opacity': op, 'strokeStyle': 'solid',
        })
        extras.append({
            'type': 'rectangle', 'id': f'_ar{i}~gly~sbt',
            'x': bx - d / 2 - 4, 'y': by - d / 2, 'width': d + 8, 'height': d,
            'strokeColor': 'transparent', 'backgroundColor': 'transparent', 'fillStyle': 'solid',
            'strokeWidth': 1, 'roughness': 0, 'opacity': op, 'strokeStyle': 'solid',
            'label': {'text': str(step_val), 'fontSize': 14, 'strokeColor': t_sc,
                      'textAlign': 'center', 'verticalAlign': 'middle'},
        })

    return extras, suppress_label


# ───────────────────────── Excalidraw v2 grouping & bindings ─────────────────────────
def _clamp01(v):
    return round(max(0.0, min(1.0, float(v))), 4)


def attach_excalidraw_editability(rendered_els, hinh, lint_arrows, arrow_id_map):
    """Return a deep-copied `.excalidraw` element list with proper `groupIds` & arrow bindings.

    - Propagates container `groupIds` to auto-generated bound text elements.
    - Wires `startBinding` / `endBinding` (with exact `fixedPoint`) and `boundElements` on
      every `from`/`to` arrow so moving any component on excalidraw.com moves its arrows too!
    - For line-only semantic silhouettes (db, bucket, queue, pipe, cloud, etc.) that lack a
      full-size bindable rectangle/ellipse/diamond, inserts a transparent grouped hit-box
      ONLY inside the `.excalidraw` file (never touching the rendered SVG).
    """
    els = copy.deepcopy(rendered_els)
    by_id = {el['id']: el for el in els if el.get('id')}

    # 1. Propagate groupIds from containers to bound text elements
    for el in els:
        cid = el.get('containerId')
        if cid and cid in by_id:
            parent_grps = by_id[cid].get('groupIds') or []
            if parent_grps:
                cur = list(el.get('groupIds') or [])
                for g in parent_grps:
                    if g not in cur:
                        cur.append(g)
                el['groupIds'] = cur

    # Index elements by groupId for finding primary bindable shape of a component
    by_group: dict[str, list] = {}
    for el in els:
        for g in (el.get('groupIds') or []):
            by_group.setdefault(g, []).append(el)

    hitboxes_to_insert: list[tuple[int, dict]] = []
    bind_target_cache: dict[str, dict | None] = {}

    def _find_or_make_target(sid):
        if sid in bind_target_cache:
            return bind_target_cache[sid]
        if sid not in hinh:
            bind_target_cache[sid] = None
            return None
        anchor = hinh[sid]
        # Direct bindable shape
        direct = by_id.get(sid)
        if direct and direct.get('type') in BINDABLE_TYPES:
            bind_target_cache[sid] = direct
            return direct
        # Primary bindable shape inside the component's group covering >= 55% of anchor
        gid = f'grp_{sid}'
        grp_els = by_group.get(gid, [])
        best = None
        best_area = 0.0
        for g_el in grp_els:
            if g_el.get('type') not in BINDABLE_TYPES:
                continue
            eid = str(g_el.get('id', ''))
            if '~ico~' in eid or '~gly~' in eid:
                continue
            area = float(g_el.get('width', 0)) * float(g_el.get('height', 0))
            if (g_el.get('width', 0) >= anchor['w'] * 0.55
                    and g_el.get('height', 0) >= anchor['h'] * 0.55
                    and area > best_area):
                best = g_el
                best_area = area
        if best is not None:
            bind_target_cache[sid] = best
            return best
        # Pure-line silhouette (db, bucket, queue, pipe, cloud, gateway, etc.):
        # create a transparent bindable rectangle in the same group (ONLY in .excalidraw!)
        hb_id = sid if sid not in by_id else f'{sid}~bind'
        seed_val = (abs(hash(hb_id)) % 900000) + 1000
        hb = {
            'id': hb_id, 'type': 'rectangle',
            'x': anchor['x'], 'y': anchor['y'],
            'width': max(anchor['w'], 4), 'height': max(anchor['h'], 4),
            'angle': 0, 'strokeColor': 'transparent', 'backgroundColor': 'transparent',
            'fillStyle': 'solid', 'strokeWidth': 1, 'strokeStyle': 'solid',
            'roughness': 0, 'opacity': 100,
            'groupIds': [gid] if grp_els else [],
            'frameId': None, 'roundness': None,
            'seed': seed_val, 'version': 1, 'versionNonce': 1, 'isDeleted': False,
            'boundElements': [], 'updated': 1, 'link': None, 'locked': False,
        }
        # Insert right before first element of group (so it sits beneath strokes visually)
        ins_idx = 0
        if grp_els:
            first_id = grp_els[0]['id']
            for k_idx, existing in enumerate(els):
                if existing.get('id') == first_id:
                    ins_idx = k_idx
                    break
        hitboxes_to_insert.append((ins_idx, hb))
        by_id[hb_id] = hb
        bind_target_cache[sid] = hb
        return hb

    def _add_bound(target, arrow_id):
        be = list(target.get('boundElements') or [])
        if not any(x.get('id') == arrow_id for x in be):
            be.append({'id': arrow_id, 'type': 'arrow'})
        target['boundElements'] = be

    def _make_binding(target, pt):
        tw = max(float(target.get('width', 1)), 1.0)
        th = max(float(target.get('height', 1)), 1.0)
        fx = _clamp01((pt[0] - float(target['x'])) / tw)
        fy = _clamp01((pt[1] - float(target['y'])) / th)
        return {'elementId': target['id'], 'focus': 0, 'gap': 6, 'fixedPoint': [fx, fy]}

    for idx, (a_id, b_id, pts, _dau, spec) in enumerate(lint_arrows):
        ar_id = arrow_id_map.get(idx)
        ar = by_id.get(ar_id) if ar_id else None
        if not ar or ar.get('type') != 'arrow' or len(pts) < 2:
            continue
        if a_id and a_id in hinh:
            t_start = _find_or_make_target(a_id)
            if t_start is not None:
                ar['startBinding'] = _make_binding(t_start, pts[0])
                _add_bound(t_start, ar['id'])
        target_b = b_id or spec.get('_bind_to')
        if target_b and target_b in hinh:
            t_end = _find_or_make_target(target_b)
            if t_end is not None:
                ar['endBinding'] = _make_binding(t_end, pts[-1])
                _add_bound(t_end, ar['id'])

    # Insert any synthesized hitboxes back-to-front so indices stay valid
    for ins_idx, hb in sorted(hitboxes_to_insert, key=lambda x: x[0], reverse=True):
        els.insert(ins_idx, hb)
    return els
