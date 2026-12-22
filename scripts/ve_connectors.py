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
import zlib

import ve_routing as VROUTE

ORTHO_ROUTES = ('hv', 'vh', 'hvh', 'vhv', 'u-top', 'u-bottom', 'u-left', 'u-right')
ASTAR_ROUTE = 'astar'
U_ROUTES = {'u-top': 'top', 'u-bottom': 'bottom', 'u-left': 'left', 'u-right': 'right'}
BINDABLE_TYPES = ('rectangle', 'ellipse', 'diamond')

VALID_EDGE_KINDS = (
    'sync', 'async', 'stream', 'mtls', 'encrypted',
    'realtime', 'replication', 'fallback', 'error',
)
VALID_TRAFFIC_LEVELS = ('high', 'medium', 'low')
TRAFFIC_WEIGHTS = {'high': 3.5, 'medium': 2.2, 'low': 1.2}

EDGE_KIND_PRESETS: dict[str, dict] = {
    'sync':        {'weight': 2, 'head': 'arrow'},
    'async':       {'dashed': True, 'weight': 2, 'head': 'arrow', 'color': 'magenta'},
    'stream':      {'double': True, 'weight': 2.4, 'head': 'arrow', 'color': 'cyan'},
    'mtls':        {'weight': 2, 'head': 'arrow', 'color': 'emerald', '_padlock': True},
    'encrypted':   {'weight': 2, 'head': 'arrow', 'color': 'emerald', '_padlock': True},
    'realtime':    {'both': True, 'weight': 2, 'head': 'arrow', 'color': 'l6'},
    'replication': {'dashed': True, 'double': True, 'weight': 1.8, 'head': 'arrow', 'color': 'indigo'},
    'fallback':    {'dotted': True, 'weight': 1.8, 'head': 'arrow', 'color': 'warn'},
    'error':       {'dashed': True, 'weight': 2, 'head': 'arrow', 'color': 'err'},
}


def apply_edge_semantics(e: dict, *, color_mode: str = 'minimal') -> dict:
    """Return a shallow copy of connector dict `e` with `edgeKind` and `traffic` defaults applied.

    Explicit user properties (`color`, `weight`, `dashed`, `dotted`, `double`, `both`, `head`)
    always take precedence over semantic preset defaults.
    """
    if not isinstance(e, dict):
        return e
    ek = e.get('edgeKind')
    tr = e.get('traffic')
    if not ek and not tr:
        return e
    out = dict(e)
    if isinstance(ek, str):
        preset = EDGE_KIND_PRESETS.get(ek.strip().lower())
        if preset:
            for k, v in preset.items():
                if k == 'color':
                    if 'color' not in out or out['color'] is None:
                        out['color'] = v
                elif k not in out or out[k] is None:
                    out[k] = v
    if isinstance(tr, str):
        tw = TRAFFIC_WEIGHTS.get(tr.strip().lower())
        if tw is not None and ('weight' not in e or e['weight'] is None):
            out['weight'] = tw
    return out


def polyline_segments(pts):
    """Return consecutive `(p0, p1)` segments from a polyline `pts`."""
    if not pts or len(pts) < 2:
        return []
    return [(tuple(pts[k]), tuple(pts[k + 1])) for k in range(len(pts) - 1)]


class SegmentTracker:
    """Mutable tracker of already-routed arrow segments for parallel channel separation."""

    def __init__(self, initial=None):
        self._segments = list(initial) if initial else []

    def add_polyline(self, pts):
        self._segments.extend(polyline_segments(pts))

    def __iter__(self):
        return iter(self._segments)

    def __len__(self):
        return len(self._segments)

    def __bool__(self):
        return bool(self._segments)


# ───────────────────────── geometry helpers ─────────────────────────
def fillet_corners(pts, radius=10, skip_indices=None):
    """Replace sharp corners in a 3+ point polyline with smooth tangent quadratic-Bezier arcs.

    Straight segments stay dead-straight (unlike Excalidraw's spline roundness which bows legs),
    while each turn receives a crisp arc of radius `r = min(radius, 0.42 * min(L1, L2))`.
    Vertices in `skip_indices` (e.g. jump bridge arcs inserted beforehand) are left untouched.
    """
    if not radius or radius <= 0 or len(pts) < 3:
        return [tuple(p) for p in pts]
    skip = set(skip_indices) if skip_indices else set()
    out = [tuple(pts[0])]
    for i in range(1, len(pts) - 1):
        p0, pc, p1 = pts[i - 1], pts[i], pts[i + 1]
        if i in skip:
            out.append(tuple(pc))
            continue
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


def apply_line_jumps(pts, other_segments, radius=6.0, return_meta=False):
    """Insert small semicircular bridge arcs wherever `pts` crosses `other_segments`.

    Items in `other_segments` may be `(q0, q1)` or `(q0, q1, tag)`.
    When `return_meta=True`, returns `(new_pts, jump_vertex_indices, hit_tags)`.
    """
    if not other_segments or len(pts) < 2 or radius <= 0:
        res_pts = [tuple(p) for p in pts]
        return (res_pts, set(), set()) if return_meta else res_pts
    out = [tuple(pts[0])]
    jump_indices: set[int] = set()
    hit_tags: set = set()
    for i in range(len(pts) - 1):
        p0, p1 = pts[i], pts[i + 1]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        L = math.hypot(dx, dy)
        if L < radius * 4 + 8:
            out.append(tuple(p1))
            continue
        hits = []
        for seg in other_segments:
            q0, q1 = seg[0], seg[1]
            tag = seg[2] if len(seg) > 2 else None
            res = _seg_intersect(p0, p1, q0, q1, end_margin=radius + 8.0)
            if res is not None:
                hits.append((res[0], res[1], res[2], tag))
        if not hits:
            out.append(tuple(p1))
            continue
        hits.sort(key=lambda h: h[0])
        kept = []
        for h in hits:
            if not kept or (h[0] - kept[-1][0]) * L >= radius * 2.6:
                kept.append(h)
        ux, uy = dx / L, dy / L
        nx, ny = -uy, ux
        if abs(dx) >= abs(dy):
            if ny > 0:
                nx, ny = -nx, -ny
        else:
            if nx > 0:
                nx, ny = -nx, -ny
        for _t, ix, iy, tag in kept:
            if tag is not None:
                hit_tags.add(tag)
            for ang in (180, 135, 90, 45, 0):
                rad = math.radians(ang)
                ca, sa = math.cos(rad), math.sin(rad)
                jump_indices.add(len(out))
                out.append((ix + ux * (ca * radius) + nx * (sa * radius),
                            iy + uy * (ca * radius) + ny * (sa * radius)))
        out.append(tuple(p1))
    return (out, jump_indices, hit_tags) if return_meta else out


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


def point_along(pts, at=0.5, curved=False):
    """Return `(x, y, is_horizontal)` at fraction (`<= 1`) or distance (`> 1`) along `pts`.

    When `curved=True` and `len(pts) == 3`, evaluates the quadratic Bezier curve so badges/pills
    sit directly on Excalidraw's curved spline instead of floating on the unsmoothed control point.
    """
    if curved and len(pts) == 3:
        p0, p1, p2 = pts
        # Approximate curve arc length via 12 subdivisions
        samples = []
        for k in range(13):
            u = k / 12.0
            mu = 1.0 - u
            samples.append((mu * mu * p0[0] + 2 * mu * u * p1[0] + u * u * p2[0],
                            mu * mu * p0[1] + 2 * mu * u * p1[1] + u * u * p2[1]))
        return point_along(samples, at, curved=False)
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


def drawn_line(pts, curved=False):
    """`pts` as Excalidraw draws them: a rounded line of three points is a curve that runs through the middle one."""
    if not curved or len(pts) != 3:
        return pts
    a, m, b = pts
    line = []
    for p, q, before, after in ((a, m, a, b), (m, b, a, b)):
        for t in (k / 12 for k in range(12)):
            u = 1 - t
            line.append(tuple(u ** 3 * p[i] + 3 * u * u * t * (p[i] + (q[i] - before[i]) / 6)
                              + 3 * u * t * t * (q[i] - (after[i] - p[i]) / 6) + t ** 3 * q[i] for i in (0, 1)))
    return [*line, b]


def line_in_box(pts, box, inset=0):
    """Distances along `pts` where the line enters and last leaves element `box`, shrunk by `inset` units; None when it stays outside."""
    x0, y0 = box['x'] + inset, box['y'] + inset
    x1, y1 = box['x'] + box['width'] - inset, box['y'] + box['height'] - inset
    gone, inside = 0.0, []
    for p, q in zip(pts, pts[1:]):
        length, t0, t1 = math.dist(p, q), 0.0, 1.0
        for a, d, lo, hi in ((p[0], q[0] - p[0], x0, x1), (p[1], q[1] - p[1], y0, y1)):
            if abs(d) < 1e-9:
                t1 = t1 if lo < a < hi else -1.0
            else:
                ta, tb = sorted(((lo - a) / d, (hi - a) / d))
                t0, t1 = max(t0, ta), min(t1, tb)
        if t0 < t1:
            inside += [gone + t0 * length, gone + t1 * length]
        gone += length
    return (inside[0], inside[-1]) if inside else None


def pick_clean_segment_point(pts, at=0.5, curved=False, corner_margin=18.0):
    """Return `(x, y, horiz)` along `pts`, snapping away from sharp corners (>45 deg) onto the longest straight leg.

    Smooth sampled curves (e.g. `cubic_spline_points` where every interior turn is < 45 deg)
    keep their exact arc-length `point_along(pts, at)` position rather than jumping to a sub-segment.
    """
    if curved or len(pts) <= 2:
        return point_along(pts, at, curved=curved)
    px, py, horiz = point_along(pts, at, curved=False)
    # Identify genuine sharp corner vertices (turn angle > 45 deg => dot / (L1*L2) < 0.707)
    sharp_corners = []
    for k in range(1, len(pts) - 1):
        v1x, v1y = pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1]
        v2x, v2y = pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]
        l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if l1 < 1e-6 or l2 < 1e-6:
            continue
        cos_a = (v1x * v2x + v1y * v2y) / (l1 * l2)
        if cos_a < 0.707:
            sharp_corners.append(pts[k])
    if not sharp_corners:
        return px, py, horiz
    too_close = any(math.hypot(px - vx, py - vy) < corner_margin for vx, vy in sharp_corners)
    if not too_close:
        return px, py, horiz
    # Snap onto the longest straight segment, safely inset from both ends
    best_seg = None
    best_len = -1.0
    for k in range(len(pts) - 1):
        a, b = pts[k], pts[k + 1]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L > best_len:
            best_len = L
            best_seg = (a, b, L)
    if best_seg is None or best_len < 1e-6:
        return px, py, horiz
    a, b, L = best_seg
    t_s = max(0.0, min(1.0, float(at)))
    # Clamp inside [margin, L-margin] when segment is long enough
    if L > 2.0 * corner_margin:
        dist = max(corner_margin, min(L - corner_margin, L * t_s))
        t_s = dist / L
    else:
        t_s = 0.5
    sx = a[0] + (b[0] - a[0]) * t_s
    sy = a[1] + (b[1] - a[1]) * t_s
    return sx, sy, abs(b[0] - a[0]) >= abs(b[1] - a[1])


def cubic_spline_points(p, q, from_side=None, to_side=None, tension=0.45, samples=16):
    """Generate smooth S-curve Cubic Bezier sample points leaving `from_side` and entering `to_side` orthogonally."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return [p, q]
    if not from_side:
        from_side = ('right' if dx >= 0 else 'left') if abs(dx) >= abs(dy) else ('bottom' if dy >= 0 else 'top')
    if not to_side:
        to_side = ('left' if dx >= 0 else 'right') if abs(dx) >= abs(dy) else ('top' if dy >= 0 else 'bottom')
    vec = {'right': (1.0, 0.0), 'left': (-1.0, 0.0), 'bottom': (0.0, 1.0), 'top': (0.0, -1.0)}
    vx1, vy1 = vec.get(from_side, (1.0, 0.0))
    vx2, vy2 = vec.get(to_side, (-1.0, 0.0))
    h_len = max(32.0, min(dist * max(0.15, min(0.85, float(tension))), dist * 0.65))
    c1 = (p[0] + vx1 * h_len, p[1] + vy1 * h_len)
    c2 = (q[0] + vx2 * h_len, q[1] + vy2 * h_len)
    n = max(6, int(samples))
    pts = []
    for k in range(n + 1):
        t = k / n
        mt = 1.0 - t
        bx = (mt ** 3) * p[0] + 3 * (mt ** 2) * t * c1[0] + 3 * mt * (t ** 2) * c2[0] + (t ** 3) * q[0]
        by = (mt ** 3) * p[1] + 3 * (mt ** 2) * t * c1[1] + 3 * mt * (t ** 2) * c2[1] + (t ** 3) * q[1]
        pts.append((round(bx, 2), round(by, 2)))
    return pts


# ───────────────────────── routing: u-turns & auto ─────────────────────────
def _u_route_pts(e, a, b, mep, lui):
    """Compute U-turn detour points (`u-top`, `u-bottom`, `u-left`, `u-right`)."""
    r = e['route']
    side = U_ROUTES[r]
    # Only honor explicit user-pinned sides; auto-spread sides must never force a U-turn to slide along a border
    fs = side if (e.get('_spread_from') or not e.get('fromSide')) else e['fromSide']
    ts = side if (e.get('_spread_to') or not e.get('toSide')) else e['toSide']
    fa = e.get('fromAt', 0.5) if (not e.get('_spread_from') or e.get('fromSide') == side) else 0.5
    ta = e.get('toAt', 0.5) if (not e.get('_spread_to') or e.get('toSide') == side) else 0.5
    p = mep(a, fs, fa)
    q = mep(b, ts, ta)
    clr = e.get('clearance', 36)
    sh = e.get('shift', 0)
    if r == 'u-top':
        my = min(a['y'] - a.get('padT', 0), b['y'] - b.get('padT', 0), p[1], q[1]) - clr + sh
        mid = [(p[0], my), (q[0], my)]
    elif r == 'u-bottom':
        my = max(a['y'] + a['h'] + a.get('padB', 0), b['y'] + b['h'] + b.get('padB', 0), p[1], q[1]) + clr + sh
        mid = [(p[0], my), (q[0], my)]
    elif r == 'u-left':
        mx = min(a['x'], b['x'], p[0], q[0]) - clr + sh
        mid = [(mx, p[1]), (mx, q[1])]
    else:  # u-right
        mx = max(a['x'] + a['w'] + a.get('padR', 0), b['x'] + b['w'] + b.get('padR', 0), p[0], q[0]) + clr + sh
        mid = [(mx, p[1]), (mx, q[1])]
    p_ref = mid[0] if math.hypot(mid[0][0] - p[0], mid[0][1] - p[1]) > 1e-3 else mid[-1]
    q_ref = mid[-1] if math.hypot(mid[-1][0] - q[0], mid[-1][1] - q[1]) > 1e-3 else mid[0]
    p2, q2 = lui(p, p_ref), lui(q, q_ref)
    return [p2] + mid + [q2], True


def _slides_along_border(pts, a, b):
    """Detect orthogonal candidate whose first/last leg slides parallel along a/b's border."""
    if len(pts) < 3:
        return False

    def _near_edge(p0, p1, box):
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        if math.hypot(dx, dy) < 6:
            return False
        bx0, by0, bx1, by1 = box['x'], box['y'], box['x'] + box['w'], box['y'] + box['h']
        if abs(dx) < 2:  # vertical segment near left/right border of box overlapping y range
            if (abs(p0[0] - bx0) < 9 or abs(p0[0] - bx1) < 9) and min(p0[1], p1[1]) < by1 - 2 and max(p0[1], p1[1]) > by0 + 2:
                return True
        elif abs(dy) < 2:  # horizontal segment near top/bottom border of box overlapping x range
            if (abs(p0[1] - by0) < 9 or abs(p0[1] - by1) < 9) and min(p0[0], p1[0]) < bx1 - 2 and max(p0[0], p1[0]) > bx0 + 2:
                return True
        return False

    return _near_edge(pts[0], pts[1], a) or _near_edge(pts[-2], pts[-1], b)


def _record_routed_segments(pts, existing_segments, record_segments):
    if not pts or len(pts) < 2:
        return
    if isinstance(existing_segments, SegmentTracker):
        existing_segments.add_polyline(pts)
    elif record_segments and isinstance(existing_segments, list):
        existing_segments.extend(polyline_segments(pts))


def _partition_ortho_segments(existing_segments):
    """Split `existing_segments` into axis-aligned `(coord, lo, hi)` horizontal and vertical lists."""
    horiz = []
    vert = []
    if not existing_segments:
        return horiz, vert
    for seg in existing_segments:
        if not isinstance(seg, (tuple, list)) or len(seg) < 2:
            continue
        q0, q1 = seg[0], seg[1]
        if not (isinstance(q0, (tuple, list)) and isinstance(q1, (tuple, list)) and len(q0) == 2 and len(q1) == 2):
            continue
        x0, y0 = float(q0[0]), float(q0[1])
        x1, y1 = float(q1[0]), float(q1[1])
        if math.hypot(x1 - x0, y1 - y0) < 2.0:
            continue
        if abs(y1 - y0) < 1.0:
            horiz.append(((y0 + y1) * 0.5, min(x0, x1), max(x0, x1)))
        elif abs(x1 - x0) < 1.0:
            vert.append(((x0 + x1) * 0.5, min(y0, y1), max(y0, y1)))
    return horiz, vert


def parallel_overlap_metrics(pts, existing_segments, tol=10.0, min_overlap=8.0):
    """Return `(overlap_count, total_overlap_len)` for axis-aligned segments in `pts` vs `existing_segments`."""
    if not pts or len(pts) < 2 or not existing_segments:
        return 0, 0.0
    exist_h, exist_v = _partition_ortho_segments(existing_segments)
    if not exist_h and not exist_v:
        return 0, 0.0
    cnt = 0
    tot_ov = 0.0
    for k in range(len(pts) - 1):
        x0, y0 = float(pts[k][0]), float(pts[k][1])
        x1, y1 = float(pts[k + 1][0]), float(pts[k + 1][1])
        if math.hypot(x1 - x0, y1 - y0) < 2.0:
            continue
        if abs(y1 - y0) < 1.0:
            y = (y0 + y1) * 0.5
            xa, xb = (x0, x1) if x0 <= x1 else (x1, x0)
            for ey, ex0, ex1 in exist_h:
                if abs(y - ey) < tol:
                    ov = min(xb, ex1) - max(xa, ex0)
                    if ov > min_overlap:
                        cnt += 1
                        tot_ov += ov
        elif abs(x1 - x0) < 1.0:
            x = (x0 + x1) * 0.5
            ya, yb = (y0, y1) if y0 <= y1 else (y1, y0)
            for ex, ey0, ey1 in exist_v:
                if abs(x - ex) < tol:
                    ov = min(yb, ey1) - max(ya, ey0)
                    if ov > min_overlap:
                        cnt += 1
                        tot_ov += ov
    return cnt, tot_ov


def parallel_overlap_penalty(pts, existing_segments, tol=10.0, min_overlap=8.0):
    """Scalar cost penalty when `pts` runs parallel on top of already-routed segments."""
    cnt, tot_ov = parallel_overlap_metrics(pts, existing_segments, tol=tol, min_overlap=min_overlap)
    if cnt == 0:
        return 0.0
    return cnt * 180.0 + tot_ov * 3.0


def _count_segment_crossings(pts, existing_segments):
    """Count strict interior crossings between `pts` and `existing_segments`."""
    if not pts or len(pts) < 2 or not existing_segments:
        return 0
    hits = 0
    for k in range(len(pts) - 1):
        p0, p1 = pts[k], pts[k + 1]
        for seg in existing_segments:
            if not isinstance(seg, (tuple, list)) or len(seg) < 2:
                continue
            if _seg_intersect(p0, p1, seg[0], seg[1], end_margin=6.0) is not None:
                hits += 1
    return hits


def pick_clear_mid_coord(
    axis,
    base_mid,
    p_pt,
    q_pt,
    existing_segments,
    *,
    obstacles=None,
    a=None,
    b=None,
    xuyen_fn=None,
    step=14.0,
    tol=10.0,
    end_margin=16.0,
):
    """Choose the nearest clean channel lane for an `hvh` (`axis='V'`) or `vhv` (`axis='H'`) middle leg.

    Returns `base_mid` unchanged when it already has zero parallel overlap with `existing_segments`
    or when the corridor between `p_pt` and `q_pt` has no room to offset.
    """
    if not existing_segments:
        return base_mid
    px, py = float(p_pt[0]), float(p_pt[1])
    qx, qy = float(q_pt[0]), float(q_pt[1])
    if axis == 'V':
        if abs(qy - py) <= 8.0:
            return base_mid
        a_lo, a_hi = (px, qx) if px <= qx else (qx, px)
    else:
        if abs(qx - px) <= 8.0:
            return base_mid
        a_lo, a_hi = (py, qy) if py <= qy else (qy, py)

    corridor = a_hi - a_lo
    if corridor < 12.0:
        return base_mid

    def _build_pts(c):
        if axis == 'V':
            return [(px, py), (c, py), (c, qy), (qx, qy)]
        return [(px, py), (px, c), (qx, c), (qx, qy)]

    def _eval_cand(c):
        cand_pts = _build_pts(c)
        obs_hit = 0
        if obstacles is not None and xuyen_fn is not None and a is not None and b is not None:
            if xuyen_fn(cand_pts, a, b, obstacles, co=-8) is not None:
                obs_hit = 1
        ov_cnt, ov_len = parallel_overlap_metrics(cand_pts, existing_segments, tol=tol)
        return (obs_hit, ov_cnt, round(ov_len, 2), round(abs(c - base_mid), 2))

    base_score = _eval_cand(base_mid)
    if base_score[0] == 0 and base_score[1] == 0:
        return base_mid

    eff_margin = min(float(end_margin), corridor * 0.22)
    lo_bound = a_lo + eff_margin
    hi_bound = a_hi - eff_margin
    usable = hi_bound - lo_bound
    if usable < 6.0:
        return base_mid

    eff_step = float(step)
    if usable < eff_step and usable >= 10.0:
        eff_step = max(10.0, usable * 0.45)

    max_k = max(1, int(usable // max(eff_step, 1.0)) + 1)
    cands = []
    for k in range(1, min(max_k, 16) + 1):
        for sign in (1.0, -1.0):
            c = base_mid + sign * k * eff_step
            if lo_bound - 0.5 <= c <= hi_bound + 0.5:
                cands.append(c)
    # Include tight-corridor third points when multiple lanes share a narrow gap
    if usable >= 16.0:
        for frac in (0.25, 0.75, 0.15, 0.85):
            c = lo_bound + usable * frac
            if all(abs(c - prev) > 3.0 for prev in cands) and abs(c - base_mid) > 3.0:
                cands.append(c)

    best_c = base_mid
    best_score = base_score
    for c in cands:
        sc = _eval_cand(c)
        if sc < best_score:
            best_score = sc
            best_c = c
            if sc[0] == 0 and sc[1] == 0:
                break
    return best_c


def _try_astar_route(e, a, b, than, *, existing_segments=None, hinh=None, allow_strip_spread=True):
    """Invoke `ve_routing.route_arrow_astar` for arrow spec `e` between shapes `a` and `b`."""
    frm_id = e.get('from') or '__src'
    to_id = e.get('to') or '__dst'
    if frm_id == to_id:
        return None
    if isinstance(hinh, dict) and frm_id in hinh and to_id in hinh:
        hinh_map = hinh
    else:
        hinh_map = {frm_id: a, to_id: b}

    clr_raw = e.get('clearance', 14.0)
    try:
        clr = float(clr_raw) if not isinstance(clr_raw, bool) else 14.0
        if not math.isfinite(clr) or clr < 0.0:
            clr = 14.0
    except (TypeError, ValueError):
        clr = 14.0

    max_exp = e.get('maxExpansions', 4000)
    if isinstance(max_exp, bool) or not isinstance(max_exp, int) or max_exp <= 0:
        max_exp = 4000

    def _safe_at(raw_v):
        if isinstance(raw_v, bool):
            return 0.5
        try:
            fv = float(raw_v)
            return fv if math.isfinite(fv) else 0.5
        except (TypeError, ValueError):
            return 0.5

    fs = e.get('fromSide')
    ts = e.get('toSide')
    fa = _safe_at(e.get('fromAt', 0.5))
    ta = _safe_at(e.get('toAt', 0.5))
    pts = VROUTE.route_arrow_astar(
        hinh_map,
        frm_id,
        to_id,
        from_side=fs,
        to_side=ts,
        from_at=fa,
        to_at=ta,
        clearance=clr,
        existing_segments=existing_segments,
        obstacles=than,
        max_expansions=max_exp,
    )
    if pts is not None and len(pts) >= 2:
        return pts

    if allow_strip_spread and (e.get('_spread_from') or e.get('_spread_to')):
        fs2 = None if e.get('_spread_from') else fs
        ts2 = None if e.get('_spread_to') else ts
        fa2 = 0.5 if e.get('_spread_from') else fa
        ta2 = 0.5 if e.get('_spread_to') else ta
        pts2 = VROUTE.route_arrow_astar(
            hinh_map,
            frm_id,
            to_id,
            from_side=fs2,
            to_side=ts2,
            from_at=fa2,
            to_at=ta2,
            clearance=clr,
            existing_segments=existing_segments,
            obstacles=than,
            max_expansions=max_exp,
        )
        if pts2 is not None and len(pts2) >= 2:
            return pts2
    return None


def astar_route_arrow(
    e,
    a,
    b,
    than,
    base_duong,
    xuyen_fn,
    *,
    existing_segments=None,
    hinh=None,
    record_segments=False,
):
    """Route an arrow explicitly using Orthogonal A* (`route: "astar"`), falling back to `auto_route_arrow`."""
    pts = _try_astar_route(e, a, b, than, existing_segments=existing_segments, hinh=hinh)
    if pts is not None:
        _record_routed_segments(pts, existing_segments, record_segments)
        return pts, True
    fallback = {k: v for k, v in e.items() if k != 'route'}
    return auto_route_arrow(
        fallback,
        a,
        b,
        than,
        base_duong,
        xuyen_fn,
        existing_segments=existing_segments,
        hinh=hinh,
        record_segments=record_segments,
        _skip_astar=True,
    )


def auto_route_arrow(
    e,
    a,
    b,
    than,
    base_duong,
    xuyen_fn,
    *,
    existing_segments=None,
    hinh=None,
    record_segments=False,
    _skip_astar=False,
):
    """Choose the shortest obstacle-free route for `route: "auto"` (or dispatch `route: "astar"`)."""
    if e.get('route') == ASTAR_ROUTE and not _skip_astar:
        return astar_route_arrow(
            e,
            a,
            b,
            than,
            base_duong,
            xuyen_fn,
            existing_segments=existing_segments,
            hinh=hinh,
            record_segments=record_segments,
        )

    base = {k: v for k, v in e.items() if k not in ('route', 'shift', 'bend', 'clearance')}
    # 1. Straight path first if completely unobstructed and not stacked on an existing arrow
    p_str, _ = base_duong(base, a, b)
    str_clear = xuyen_fn(p_str, a, b, than, co=-8) is None
    str_par_pen = parallel_overlap_penalty(p_str, existing_segments, tol=10.0) if existing_segments else 0.0
    if str_clear and str_par_pen == 0.0:
        _record_routed_segments(p_str, existing_segments, record_segments)
        return p_str, False

    # Strip auto-spread synthetic sides when exploring alternate routing families so they never slide along borders
    alt_base = dict(base)
    if alt_base.get('_spread_from'):
        alt_base.pop('fromSide', None)
        alt_base.pop('fromAt', None)
    if alt_base.get('_spread_to'):
        alt_base.pop('toSide', None)
        alt_base.pop('toAt', None)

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

    ortho_cands = [{'route': r} for r in primary]
    for sh in (-16, 16, -32, 32, -48, 48, -64, 64, -96, 96, -132, 132):
        ortho_cands.append({'route': 'hvh' if horiz else 'vhv', 'shift': sh})
    if existing_segments:
        for sh in (-16, 16, -32, 32, -48, 48):
            ortho_cands.append({'route': 'vhv' if horiz else 'hvh', 'shift': sh})

    has_spread = bool(base.get('_spread_from') or base.get('_spread_to'))
    if has_spread:
        for oc in ortho_cands:
            cands.append((base, oc))
    for oc in ortho_cands:
        cands.append((alt_base, oc))
    for u in u_dirs:
        for clr in (36, 54, 72, 92, 114, 144):
            cands.append((alt_base, {'route': u, 'clearance': clr}))

    best = None
    best_len = 1e18
    best_par_pen = 1e18
    if str_clear:
        str_cross_pen = (_count_segment_crossings(p_str, existing_segments) * 90.0) if existing_segments else 0.0
        best = (p_str, False)
        best_len = path_length(p_str) + str_par_pen + str_cross_pen
        best_par_pen = str_par_pen

    for src_base, cand in cands:
        spec_c = dict(src_base, **cand)
        pts, sharp = base_duong(spec_c, a, b)
        if _slides_along_border(pts, a, b):
            continue
        if xuyen_fn(pts, a, b, than, co=-10) is None:
            par_pen = parallel_overlap_penalty(pts, existing_segments, tol=10.0) if existing_segments else 0.0
            cross_pen = (_count_segment_crossings(pts, existing_segments) * 90.0) if existing_segments else 0.0
            score = path_length(pts) + (len(pts) - 2) * 14 + par_pen + cross_pen
            if score < best_len:
                best_len = score
                best = (pts, sharp)
                best_par_pen = par_pen

    # If templates still leave a parallel overlap or found no clear route, consult Orthogonal A*
    if not _skip_astar and (best is None or best_par_pen > 0.0):
        astar_pts = _try_astar_route(
            base if has_spread else alt_base,
            a,
            b,
            than,
            existing_segments=existing_segments,
            hinh=hinh,
            allow_strip_spread=True,
        )
        if astar_pts is not None and xuyen_fn(astar_pts, a, b, than, co=0) is None:
            a_par_pen = parallel_overlap_penalty(astar_pts, existing_segments, tol=10.0) if existing_segments else 0.0
            a_cross_pen = (_count_segment_crossings(astar_pts, existing_segments) * 90.0) if existing_segments else 0.0
            a_score = path_length(astar_pts) + (len(astar_pts) - 2) * 14 + a_par_pen + a_cross_pen
            if best is None or a_score < best_len:
                best = (astar_pts, True)
                best_len = a_score
                best_par_pen = a_par_pen

    if best is not None:
        _record_routed_segments(best[0], existing_segments, record_segments)
        return best

    # Fallback: curved bend detours -- test sampled quadratic Bezier curve (not just control polygon)
    for bnd in (55, -55, 95, -95, 145, -145, 200, -200):
        pts, sharp = base_duong(dict(alt_base, bend=bnd), a, b)
        if len(pts) == 3:
            p0, p1, p2 = pts
            curve_pts = [((1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u * u * p2[0],
                          (1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u * u * p2[1])
                         for u in (0.0, 0.25, 0.5, 0.75, 1.0)]
        else:
            curve_pts = pts
        if xuyen_fn(curve_pts, a, b, than, co=-8) is None:
            _record_routed_segments(pts, existing_segments, record_segments)
            return pts, sharp

    # Final fallback: standard orthogonal route
    pts_fb, sharp_fb = base_duong(dict(alt_base, route='hvh' if horiz else 'vhv'), a, b)
    _record_routed_segments(pts_fb, existing_segments, record_segments)
    return pts_fb, sharp_fb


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


def corner_sides(route, a, b, leave, enter):
    """The sides an `hv`/`vh` route leaves and enters by. Where the spec names none: the ones that face its corner.

    Shapes that already face each other have no corner clear of both, so nothing is chosen for them.
    """
    (ax, ay), (bx, by) = ((s['x'] + s['w'] / 2, s['y'] + s['h'] / 2) for s in (a, b))
    if route == 'hv':
        out, into = 'right' if bx >= ax else 'left', 'top' if by >= ay else 'bottom'
        is_clear = not (a['x'] <= bx <= a['x'] + a['w'] or b['y'] <= ay <= b['y'] + b['h'])
    else:
        out, into = 'bottom' if by >= ay else 'top', 'left' if bx >= ax else 'right'
        is_clear = not (b['x'] <= ax <= b['x'] + b['w'] or a['y'] <= by <= a['y'] + a['h'])
    opposite = {'left': 'right', 'right': 'left', 'top': 'bottom', 'bottom': 'top'}
    if is_clear and leave in (None, out, opposite[out]) and enter in (None, into, opposite[into]):
        return leave or out, enter or into
    return leave, enter


def spread_arrow_ports(els, hinh, auto_route=False):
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
        is_ortho = (r in ORTHO_ROUTES) or (r in ('auto', ASTAR_ROUTE)) or (auto_route and r is None)
        from_side, to_side = e.get('fromSide'), e.get('toSide')
        if r in ('hv', 'vh'):
            from_side, to_side = corner_sides(r, A, B, from_side, to_side)
        # Source end
        if e.get('fromAt') is None:
            fs = from_side or (U_ROUTES[r] if r in U_ROUTES else _infer_side(A, *cb))
            groups.setdefault((a_id, fs), []).append((idx, 'from', cb, b_id, bool(e.get('fromSide')), is_ortho))
        # Target end
        if e.get('toAt') is None:
            ts = to_side or (U_ROUTES[r] if r in U_ROUTES else _infer_side(B, *ca))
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

        # Gently nudge away from any explicitly pinned port on this side while preserving monotonic spacing
        used = sorted(pinned.get((sid, side), []))
        if used:
            adj = []
            for s in slots:
                for u in used:
                    if abs(s - u) < 0.08:
                        s = min(0.88, u + 0.09) if s >= u else max(0.12, u - 0.09)
                if adj and s < adj[-1] + 0.06:
                    s = min(0.90, adj[-1] + 0.06)
                adj.append(round(s, 3))
            slots = adj

        for (idx, role, _oc, _oid, has_ex, _or), at in zip(items, slots):
            e_mut = out[idx]
            if role == 'from':
                if not has_ex:
                    e_mut['_spread_from'] = True
                e_mut['fromSide'] = side
                e_mut['fromAt'] = at
            else:
                if not has_ex:
                    e_mut['_spread_to'] = True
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
    e = apply_edge_semantics(e)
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
    is_metro = str(e.get('busStyle') or '').strip().lower() == 'metro' or e.get('t') == 'trunk'
    spine_w = round(w + 0.6, 2) if is_metro else w
    dashed = e.get('dashed')
    dotted = e.get('dotted')
    corner = e.get('corner', 14 if is_metro else (8 if e.get('elbow', True) else 0))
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
                lines_t = str(e['text']).count('\n') + 1
                out.append({'t': 'text', 'x': (hp_c[0] + sx) / 2 + e.get('labelDx', 0),
                            'y': hp[1] - lines_t * sz * 1.35 - 4 + e.get('labelDy', 0),
                            'text': str(e['text']), 'size': sz, 'color': e.get('labelColor', c), 'align': 'center'})
            if e.get('step') is not None:
                out.append({'t': 'badge', 'x': (hp_c[0] + sx) / 2 - 12, 'y': hp[1] - 12, 'd': 24,
                            'n': e['step'], 'size': 14, 'color': e.get('stepColor', c)})
            if e.get('pill') or e.get('protocol'):
                ptxt = str(e.get('pill') or e.get('protocol'))
                psz = e.get('pillSize', 14)
                pw = max(sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in ptxt.split('\n')) * psz + 20
                ph = max(24, round((ptxt.count('\n') + 1) * psz * 1.35 + 10))
                out.append({'t': 'box', 'id': f'fo_{hub_id}~gly~pl',
                            'x': (hp_c[0] + sx) / 2 - pw / 2 + e.get('pillDx', 0),
                            'y': hp[1] - ph / 2 + e.get('pillDy', 0), 'w': pw, 'h': ph,
                            'text': ptxt, 'size': psz, 'color': e.get('pillColor', c),
                            'fill': e.get('pillFill', 'soft'), 'weight': 1.5, 'rough': 0})
        else:
            trunk_arr = {'t': 'arrow', 'points': [[sx, hp[1]], [hp_c[0], hp_c[1]]],
                         'color': c, 'weight': w, 'dashed': dashed, 'dotted': dotted,
                         'head': e.get('head', 'arrow'), 'bar': True, '_bind_to': hub_id}
            for k in ('text', 'size', 'labelColor', 'labelAt', 'labelDx', 'labelDy', 'step', 'stepColor', 'pill', 'protocol', 'labelStyle', 'double', 'edgeKind', 'traffic', '_padlock'):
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
                        'color': c, 'weight': spine_w, 'dashed': dashed, 'dotted': dotted})
        if is_metro:
            # Crisp metro trunk junction dot where hub meets spine + inner branch T-junctions
            j_ys = [hp[1]] + [q[1] for q in peer_pts if abs(q[1] - p_lo) > 1e-3 and abs(q[1] - p_hi) > 1e-3]
            for ji, jy in enumerate(j_ys):
                if y_lo - 1 <= jy <= y_hi + 1:
                    out.append({'t': 'ellipse', 'id': f'tr_{hub_id}~gly~jd{ji}',
                                'x': round(sx - 3.5, 2), 'y': round(jy - 3.5, 2), 'w': 7.0, 'h': 7.0,
                                'color': c, 'fill': c if c not in ('ink', 'muted', 'line') else 'soft',
                                'weight': 1.4, 'rough': 0, '_no_accent': True})
        used_top, used_bot = False, False
        for spec, q in zip(peers, peer_pts):
            qc = lui(q, (sx, q[1]))
            bc = spec.get('color', c)
            bd = spec.get('dashed', dashed)
            bdot = spec.get('dotted', dotted)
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
                      'color': bc, 'weight': spec.get('weight', w), 'dashed': bd, 'dotted': bdot,
                      'head': spec.get('head', e.get('head', 'arrow')), 'bar': True,
                      '_bind_to': spec['id']}
                if br_cr:
                    br['corner'] = br_cr
                if spec.get('text'):
                    sz_b = spec.get('size', e.get('size', 15))
                    lines_b = str(spec['text']).count('\n') + 1
                    br['text'] = spec['text']
                    br['size'] = sz_b
                    br.setdefault('labelDy', spec.get('labelDy', -(round(lines_b * sz_b * 1.35 / 2) + 4)))
                    if 'labelAt' in spec:
                        br['labelAt'] = spec['labelAt']
                    elif br_cr:
                        horiz_len = abs(qc[0] - sx)
                        tot_len = br_cr + horiz_len
                        br['labelAt'] = round((br_cr + horiz_len * 0.5) / max(tot_len, 1), 3)
                for k in ('labelColor', 'labelDx', 'step', 'stepColor', 'pill', 'protocol', 'labelStyle', 'double', 'edgeKind', 'traffic', '_padlock'):
                    if k in spec:
                        br[k] = spec[k]
                out.append(br)
            else:
                in_pts = list(reversed(br_pts))
                br = {'t': 'line', 'points': in_pts,
                      'color': bc, 'weight': spec.get('weight', w), 'dashed': bd, 'dotted': bdot}
                if br_cr:
                    br['corner'] = br_cr
                out.append(br)
                if spec.get('text'):
                    sz = spec.get('size', e.get('size', 15))
                    lines_b = str(spec['text']).count('\n') + 1
                    out.append({'t': 'text', 'x': (qc[0] + sx) / 2 + spec.get('labelDx', 0),
                                'y': q[1] - lines_b * sz * 1.35 - 4 + spec.get('labelDy', 0),
                                'text': str(spec['text']), 'size': sz, 'color': spec.get('labelColor', bc), 'align': 'center'})
                if spec.get('step') is not None:
                    out.append({'t': 'badge', 'x': (qc[0] + sx) / 2 - 11, 'y': q[1] - 11, 'd': 22,
                                'n': spec['step'], 'size': 13, 'color': spec.get('stepColor', bc)})
                if spec.get('pill') or spec.get('protocol'):
                    ptxt = str(spec.get('pill') or spec.get('protocol'))
                    psz = spec.get('pillSize', 14)
                    pw = max(sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in ptxt.split('\n')) * psz + 20
                    ph = max(24, round((ptxt.count('\n') + 1) * psz * 1.35 + 10))
                    out.append({'t': 'box', 'id': f"fi_{spec['id']}~gly~pl",
                                'x': (qc[0] + sx) / 2 - pw / 2, 'y': q[1] - ph / 2, 'w': pw, 'h': ph,
                                'text': ptxt, 'size': psz, 'color': spec.get('pillColor', bc),
                                'fill': spec.get('pillFill', 'soft'), 'weight': 1.5, 'rough': 0})
    else:
        # Vertical flow (down/up): horizontal spine at sy (with rounded outermost elbows when corner > 0)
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
                lines_t = str(e['text']).count('\n') + 1
                out.append({'t': 'text', 'x': hp[0] + 10 + e.get('labelDx', 0),
                            'y': (hp_c[1] + sy) / 2 - lines_t * sz * 0.65 + e.get('labelDy', 0),
                            'text': str(e['text']), 'size': sz, 'color': e.get('labelColor', c), 'align': 'left'})
            if e.get('step') is not None:
                out.append({'t': 'badge', 'x': hp[0] - 11, 'y': (hp_c[1] + sy) / 2 - 11, 'd': 22,
                            'n': e['step'], 'size': 13, 'color': e.get('stepColor', c)})
            if e.get('pill') or e.get('protocol'):
                ptxt = str(e.get('pill') or e.get('protocol'))
                psz = e.get('pillSize', 14)
                pw = max(sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in ptxt.split('\n')) * psz + 20
                ph = max(24, round((ptxt.count('\n') + 1) * psz * 1.35 + 10))
                out.append({'t': 'box', 'id': f'fo_{hub_id}~gly~pl',
                            'x': hp[0] - pw / 2 + e.get('pillDx', 0),
                            'y': (hp_c[1] + sy) / 2 - ph / 2 + e.get('pillDy', 0), 'w': pw, 'h': ph,
                            'text': ptxt, 'size': psz, 'color': e.get('pillColor', c),
                            'fill': e.get('pillFill', 'soft'), 'weight': 1.5, 'rough': 0})
        else:
            trunk_arr = {'t': 'arrow', 'points': [[hp[0], sy], [hp_c[0], hp_c[1]]],
                         'color': c, 'weight': w, 'dashed': dashed, 'dotted': dotted,
                         'head': e.get('head', 'arrow'), 'bar': True, '_bind_to': hub_id}
            for k in ('text', 'size', 'labelColor', 'labelAt', 'labelDx', 'labelDy', 'step', 'stepColor', 'pill', 'protocol', 'labelStyle', 'double', 'edgeKind', 'traffic', '_padlock'):
                if k in e:
                    trunk_arr[k] = e[k]
            out.append(trunk_arr)
        x_lo, x_hi = min(xs), max(xs)
        peer_xs = [q[0] for q in peer_pts]
        p_lo, p_hi = min(peer_xs), max(peer_xs)
        r_left = min(corner, abs(near_y - sy) * 0.45, (p_hi - p_lo) * 0.3) if (corner > 0 and p_lo == x_lo and hp[0] > p_lo + 4 and len(peers) >= 2) else 0
        r_right = min(corner, abs(near_y - sy) * 0.45, (p_hi - p_lo) * 0.3) if (corner > 0 and p_hi == x_hi and hp[0] < p_hi - 4 and len(peers) >= 2) else 0
        if r_left < 3:
            r_left = 0
        if r_right < 3:
            r_right = 0
        sp_lo, sp_hi = x_lo + r_left, x_hi - r_right
        if sp_hi - sp_lo > 2:
            out.append({'t': 'line', 'points': [[sp_lo, sy], [sp_hi, sy]],
                        'color': c, 'weight': spine_w, 'dashed': dashed, 'dotted': dotted})
        if is_metro:
            j_xs = [hp[0]] + [q[0] for q in peer_pts if abs(q[0] - p_lo) > 1e-3 and abs(q[0] - p_hi) > 1e-3]
            for ji, jx in enumerate(j_xs):
                if x_lo - 1 <= jx <= x_hi + 1:
                    out.append({'t': 'ellipse', 'id': f'tr_{hub_id}~gly~jdv{ji}',
                                'x': round(jx - 3.5, 2), 'y': round(sy - 3.5, 2), 'w': 7.0, 'h': 7.0,
                                'color': c, 'fill': c if c not in ('ink', 'muted', 'line') else 'soft',
                                'weight': 1.4, 'rough': 0, '_no_accent': True})
        used_l, used_r = False, False
        for spec, q in zip(peers, peer_pts):
            qc = lui(q, (q[0], sy))
            bc = spec.get('color', c)
            bd = spec.get('dashed', dashed)
            bdot = spec.get('dotted', dotted)
            if r_left and not used_l and abs(q[0] - p_lo) < 1e-6:
                used_l = True
                br_pts = [[sp_lo, sy], [q[0], sy], [qc[0], qc[1]]]
                br_cr = r_left
            elif r_right and not used_r and abs(q[0] - p_hi) < 1e-6:
                used_r = True
                br_pts = [[sp_hi, sy], [q[0], sy], [qc[0], qc[1]]]
                br_cr = r_right
            else:
                br_pts = [[q[0], sy], [qc[0], qc[1]]]
                br_cr = 0
            if is_out:
                br = {'t': 'arrow', 'points': br_pts,
                      'color': bc, 'weight': spec.get('weight', w), 'dashed': bd, 'dotted': bdot,
                      'head': spec.get('head', e.get('head', 'arrow')), 'bar': True,
                      '_bind_to': spec['id']}
                if br_cr:
                    br['corner'] = br_cr
                if spec.get('text'):
                    sz_b = spec.get('size', e.get('size', 15))
                    tw_b = max((len(l) for l in str(spec['text']).split('\n')), default=1) * sz_b * 0.56
                    br['text'] = spec['text']
                    br['size'] = sz_b
                    br['labelDx'] = spec.get('labelDx', round(tw_b / 2 + 8))
                    if 'labelAt' in spec:
                        br['labelAt'] = spec['labelAt']
                    elif br_cr:
                        vert_len = abs(qc[1] - sy)
                        br['labelAt'] = round((br_cr + vert_len * 0.5) / max(br_cr + vert_len, 1), 3)
                for k in ('labelColor', 'labelDy', 'step', 'stepColor', 'pill', 'protocol', 'labelStyle', 'double', 'edgeKind', 'traffic', '_padlock'):
                    if k in spec:
                        br[k] = spec[k]
                out.append(br)
            else:
                in_pts = list(reversed(br_pts))
                br = {'t': 'line', 'points': in_pts,
                      'color': bc, 'weight': spec.get('weight', w), 'dashed': bd, 'dotted': bdot}
                if br_cr:
                    br['corner'] = br_cr
                out.append(br)
                if spec.get('text'):
                    sz = spec.get('size', e.get('size', 15))
                    lines_b = str(spec['text']).count('\n') + 1
                    out.append({'t': 'text', 'x': q[0] + 10 + spec.get('labelDx', 0),
                                'y': (qc[1] + sy) / 2 - lines_b * sz * 0.65 + spec.get('labelDy', 0),
                                'text': str(spec['text']), 'size': sz, 'color': spec.get('labelColor', bc), 'align': 'left'})
                if spec.get('step') is not None:
                    out.append({'t': 'badge', 'x': q[0] - 11, 'y': (qc[1] + sy) / 2 - 11, 'd': 22,
                                'n': spec['step'], 'size': 13, 'color': spec.get('stepColor', bc)})
                if spec.get('pill') or spec.get('protocol'):
                    ptxt = str(spec.get('pill') or spec.get('protocol'))
                    psz = spec.get('pillSize', 14)
                    pw = max(sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in ptxt.split('\n')) * psz + 20
                    ph = max(24, round((ptxt.count('\n') + 1) * psz * 1.35 + 10))
                    out.append({'t': 'box', 'id': f"fi_{spec['id']}~gly~pl",
                                'x': q[0] - pw / 2 + spec.get('pillDx', 0),
                                'y': (qc[1] + sy) / 2 - ph / 2 + spec.get('pillDy', 0), 'w': pw, 'h': ph,
                                'text': ptxt, 'size': psz, 'color': spec.get('pillColor', bc),
                                'fill': spec.get('pillFill', 'soft'), 'weight': 1.5, 'rough': 0})
    return out


def _expand_pair(e, hinh, chet):
    """Expand `pair`: two parallel (or symmetrically curved) request/reply arrows between `from` and `to`."""
    e = apply_edge_semantics(e)
    a_id, b_id = e.get('from'), e.get('to')
    if a_id not in hinh:
        chet(f"pair: from='{a_id}' matches no id")
    if b_id not in hinh:
        chet(f"pair: to='{b_id}' matches no id")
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

    explicit_fs = e.get('fromSide')
    explicit_ts = e.get('toSide')
    same_side = bool(explicit_fs and explicit_ts and explicit_fs == explicit_ts)
    label_horiz = (explicit_fs in ('top', 'bottom')) if same_side else horiz

    if curved:
        bnd = e.get('bend', 24)
        req['bend'] = bnd
        res['bend'] = bnd
    elif same_side:
        # Nest parallel same-side U-turns so req & res never cross or overlap each other
        is_u = e.get('route') in U_ROUTES
        base_clr = float(e.get('clearance', 36))
        if explicit_fs in ('top', 'bottom'):
            a_first = dx >= 0
            a_in, b_in = (at_b, at_a) if a_first else (at_a, at_b)
            a_out, b_out = (at_a, at_b) if a_first else (at_b, at_a)
            req_is_outer = explicit_fs == 'top'
        else:
            a_first = dy >= 0
            a_in, b_in = (at_b, at_a) if a_first else (at_a, at_b)
            a_out, b_out = (at_a, at_b) if a_first else (at_b, at_a)
            req_is_outer = explicit_fs == 'left'
        if req_is_outer:
            req.update(fromSide=explicit_fs, toSide=explicit_ts, fromAt=a_out, toAt=b_out)
            res.update(fromSide=explicit_ts, toSide=explicit_fs, fromAt=b_in, toAt=a_in)
            if is_u or 'clearance' in e:
                req['clearance'] = round(base_clr + 22.0, 1)
                res['clearance'] = round(base_clr, 1)
        else:
            req.update(fromSide=explicit_fs, toSide=explicit_ts, fromAt=a_in, toAt=b_in)
            res.update(fromSide=explicit_ts, toSide=explicit_fs, fromAt=b_out, toAt=a_out)
            if is_u or 'clearance' in e:
                req['clearance'] = round(base_clr, 1)
                res['clearance'] = round(base_clr + 22.0, 1)
    elif explicit_fs or explicit_ts:
        if horiz:
            def_fs, def_ts = ('right', 'left') if dx >= 0 else ('left', 'right')
        else:
            def_fs, def_ts = ('bottom', 'top') if dy >= 0 else ('top', 'bottom')
        fs = explicit_fs or def_fs
        ts = explicit_ts or def_ts
        req.update(fromSide=fs, toSide=ts, fromAt=at_a, toAt=at_a)
        res.update(fromSide=ts, toSide=fs, fromAt=at_b, toAt=at_b)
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
            if label_horiz:
                req['labelDy'] = -(round(lines_req * sz * 1.35 / 2) + 6)
            else:
                req['labelDx'] = -(round(max(len(l) for l in str(e['req']).split('\n')) * sz * 0.52 / 2) + 12)
    if e.get('res'):
        res['text'] = e['res']
        lines_res = str(e['res']).count('\n') + 1
        if not curved:
            if label_horiz:
                res['labelDy'] = round(lines_res * sz * 1.35 / 2) + 6
            else:
                res['labelDx'] = round(max(len(l) for l in str(e['res']).split('\n')) * sz * 0.52 / 2) + 12

    for k, dst_k in (('reqStep', 'step'), ('reqPill', 'pill'), ('reqHead', 'head'), ('labelStyle', 'labelStyle')):
        if k in e:
            req[dst_k] = e[k]
    for k, dst_k in (('resStep', 'step'), ('resPill', 'pill'), ('resHead', 'head'), ('labelStyle', 'labelStyle')):
        if k in e:
            res[dst_k] = e[k]
    _ROUTE_INV = {'hv': 'vh', 'vh': 'hv'}
    for k in ('route', 'elbow', 'corner', 'double', 'jump', 'opacity', 'labelColor', 'clearance', 'traffic'):
        if k in e:
            req.setdefault(k, e[k])
            res_v = _ROUTE_INV.get(e[k], e[k]) if k == 'route' else e[k]
            res.setdefault(k, res_v)
    if e.get('edgeKind') in ('mtls', 'encrypted') or e.get('_padlock'):
        req.setdefault('_padlock', True)
    return [req, res]


def expand_high_level_connectors(els, hinh, mep, lui, chet, bung_fn):
    """Expand `fanout`, `fanin`, and `pair` entries after `hinh` is built."""
    out = []
    for e in els:
        t = e.get('t') if isinstance(e, dict) else None
        if t in ('fanout', 'fanin', 'trunk'):
            bus_mode = 'fanin' if t == 'fanin' else 'fanout'
            e_bus = dict(e, busStyle=e.get('busStyle', 'metro')) if t == 'trunk' else e
            kids = bung_fn(_expand_bus(e_bus, hinh, mep, lui, chet, mode=bus_mode))
            ve_id = e.get('_ve_id')
            if ve_id:
                kids = [dict(k, _ve_id=ve_id) if isinstance(k, dict) and '_ve_id' not in k else k for k in kids]
            out.extend(kids)
        elif t == 'pair':
            kids = _expand_pair(e, hinh, chet)
            ve_id = e.get('_ve_id')
            if ve_id:
                kids = [dict(k, _ve_id=ve_id) if isinstance(k, dict) and '_ve_id' not in k else k for k in kids]
            out.extend(kids)
        else:
            out.append(e)
    return out


# ───────────────────────── edge decorations ─────────────────────────
# Characters far from the average width of their kind in Nunito, in em, as Excalidraw measures them
_NUNITO_EM = {ch: em for em, chars in ((0.32, "iíìỉĩịjlI.,:;'|!/\u00b7 "), (0.6, '0123456789'), (0.75, 'ADGHNOQUVĐ'), (0.86, 'mwM'), (1.1, 'W%@→'))
              for ch in chars}


def label_box(e, pts, rong_chu, curved=False):
    """`(center_x, center_y, w, h)` of the plain text of an arrow.

    Excalidraw centers it on the line; `labelAt`, `labelDx`, `labelDy` and `double` float it beside the line.
    """
    size = e.get('size', 16)
    w, h = rong_chu(e['text'], size), (str(e['text']).count('\n') + 1) * size * 1.35
    if not (e.get('double') or any(k in e for k in ('labelAt', 'labelDx', 'labelDy'))):
        x, y, _ = point_along(pts, 0.5, curved=curved)
        return x, y, w, h
    x, y, horizontal = point_along(pts, e.get('labelAt', 0.5), curved=curved)
    dx = e.get('labelDx', 0 if horizontal else w / 2 + 8)
    dy = e.get('labelDy', -(h / 2 + (7 if e.get('double') else 4)) if horizontal else 0)
    return x + dx, y + dy, w, h


def _badge_spot(pts, at, label, r, curved=False):
    """Where a round badge of radius `r` goes on the line: `at`, or the nearest place that keeps off the label.

    Without such a place it goes beside the label: above it on a horizontal line, left of it on a vertical one.
    """
    spot = pick_clean_segment_point(pts, at, curved=curved)
    if label is None:
        return spot[:2]
    cx, cy, w, h = label

    def is_clear(p):
        return math.hypot(max(abs(p[0] - cx) - w / 2, 0), max(abs(p[1] - cy) - h / 2, 0)) >= r + 3

    length = max(path_length(pts), 1.0)
    start = at if at <= 1 else at / length
    toward_the_start = [start - k / length for k in range(int(start * length) - 5)]
    toward_the_head = [start + k / length for k in range(int((1 - start) * length - r - 26))]
    for a in toward_the_start + toward_the_head:
        p = pick_clean_segment_point(pts, a, curved=curved)
        if is_clear(p):
            return p[:2]
    return (cx, cy - h / 2 - r - 3) if spot[2] else (cx - w / 2 - r - 3, cy)


def build_edge_decorations(e, i, pts, c_hex, mau, nen, rong_chu, tint_fails, accent_tokens, curved=False):
    """Build optional `step` circular badge and `pill`/`protocol` chip on an arrow.

    Returns `(extra_skeleton_elements, suppress_default_label)`.
    All emitted shapes carry `~gly~` in their IDs so geometric lints do not treat them as stray boxes.
    """
    extras = []
    suppress_label = False
    color_tok = e.get('color', 'ink')
    op = e.get('opacity', 100)

    # 1. Protocol / pill chip OR borderless `auto-halo` / `halo` edge label
    pill_txt = e.get('pill') or e.get('protocol')
    lstyle = str(e.get('labelStyle') or '').strip().lower()
    is_label_pill = (lstyle == 'pill' and bool(e.get('text')))
    is_label_halo = (lstyle in ('auto-halo', 'halo') and bool(e.get('text')) and not pill_txt)
    if is_label_pill and not pill_txt:
        pill_txt = str(e['text'])
        suppress_label = True
    elif is_label_halo:
        pill_txt = str(e['text'])
        suppress_label = True

    pill_box = None
    if pill_txt:
        sz = e.get('pillSize', min(e.get('size', 15), 15))
        lines = str(pill_txt).split('\n')
        # Excalidraw keeps 5 units around a text in a box: it breaks a wider word and grows a lower box. A pill has room to spare.
        pad_x_p, pad_y_p, em = (14, 11, _NUNITO_EM) if is_label_halo else (24, 12, {})
        pw = max((sum(em.get(ch, 0.66 if ch.isupper() else 0.54) for ch in l) for l in lines), default=1) * sz + pad_x_p
        ph = max(22 if is_label_halo else 26, round(len(lines) * sz * 1.35 + pad_y_p))
        default_at = 0.5 if (suppress_label or not e.get('text')) else 0.24
        at = e.get('pillAt', e.get('labelAt', default_at) if suppress_label else default_at)
        px, py, _horiz = pick_clean_segment_point(pts, at, curved=curved)
        px += e.get('pillDx', e.get('labelDx', 0) if suppress_label else 0)
        py += e.get('pillDy', e.get('labelDy', 0) if suppress_label else 0)
        pfill = e.get('pillFill', 'soft')
        pcol = e.get('pillColor', color_tok)
        p_bg = nen(pfill)
        p_sc = 'transparent' if is_label_halo else mau(pcol)
        t_sc = mau(e.get('labelColor', pcol))
        if pfill != 'soft' and (p_bg.lower(), t_sc.lower()) in tint_fails:
            t_sc = mau('ink')
        pill_box = (px - pw / 2, py - ph / 2, pw, ph)
        extras.append({
            'type': 'rectangle', 'id': f'_ar{i}~gly~pl',
            'x': pill_box[0], 'y': pill_box[1], 'width': pw, 'height': ph,
            'strokeColor': p_sc, 'backgroundColor': p_bg, 'fillStyle': 'solid',
            'strokeWidth': 0 if is_label_halo else 1.5, 'roughness': 0,
            'opacity': min(op, 94) if is_label_halo else op, 'strokeStyle': 'solid',
            'roundness': {'type': 3},
            'label': {'text': str(pill_txt), 'fontSize': sz, 'strokeColor': t_sc,
                      'textAlign': 'center', 'verticalAlign': 'middle'},
        })

    # 2. Circular step badge on the edge (`step: 1` or `edgeBadge: 1`)
    step_val = e.get('step') if e.get('step') is not None else e.get('edgeBadge')
    if isinstance(step_val, (list, tuple)):
        step_val = step_val[0] if step_val else None
    if step_val is not None:
        d = e.get('stepSize', 24)
        sc_tok = e.get('stepColor', color_tok if color_tok in accent_tokens else 'l4')
        sf_tok = sc_tok if sc_tok in accent_tokens else 'soft'
        s_bg = nen(sf_tok)
        s_sc = mau(sc_tok)
        t_sc = mau('ink') if (sf_tok != 'soft' and (s_bg.lower(), s_sc.lower()) in tint_fails) else s_sc
        has_text = bool(e.get('text')) and not suppress_label
        has_mid = bool(has_text or pill_txt)
        p_len = path_length(pts)
        if has_mid and p_len >= 95:
            default_at = 0.18
        elif has_text and not pill_txt:
            # Avoid landing directly on top of the centered bound arrow label on short arrows
            default_at = 0.22
        else:
            default_at = 0.5
        by_hand = e.get('stepAt') is not None or e.get('badgeAt') is not None
        label = label_box(e, pts, rong_chu, curved=curved) if has_text and not by_hand else None
        bx, by = _badge_spot(pts, e.get('stepAt', e.get('badgeAt', default_at)), label, d / 2, curved=curved)
        # If step badge would collide with the pill on the same arrow, dock it cleanly to the pill's left edge
        if pill_box is not None and not by_hand:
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

    # 3. Hand-drawn padlock badge for `edgeKind: "mtls" | "encrypted"`
    ek_norm = str(e.get('edgeKind') or '').strip().lower()
    if ek_norm in ('mtls', 'encrypted') or e.get('_padlock'):
        lk_sc = mau(color_tok)
        lk_bg = nen('soft')
        has_text = bool(e.get('text')) and not suppress_label
        if pill_box is not None:
            px0, py0, pw0, ph0 = pill_box
            # Dock on right edge of pill if step badge is present, else left edge
            if step_val is not None:
                lx, ly = px0 + pw0 + 11, py0 + ph0 / 2
            else:
                lx, ly = px0 - 11, py0 + ph0 / 2
        elif has_text:
            at_lk = 0.78 if step_val is not None else 0.22
            lx, ly, _ = pick_clean_segment_point(pts, at_lk, curved=curved)
        else:
            at_lk = 0.72 if step_val is not None else 0.5
            lx, ly, _ = pick_clean_segment_point(pts, at_lk, curved=curved)
        d_lk = 18
        # Backing disc so padlock pops crisply over the arrow stroke
        extras.append({
            'type': 'ellipse', 'id': f'_ar{i}~gly~lk0',
            'x': lx - d_lk / 2, 'y': ly - d_lk / 2, 'width': d_lk, 'height': d_lk,
            'strokeColor': lk_sc, 'backgroundColor': lk_bg, 'fillStyle': 'solid',
            'strokeWidth': 1.4, 'roughness': 0, 'opacity': op, 'strokeStyle': 'solid',
        })
        # Padlock body
        bw_lk, bh_lk = 9.0, 6.5
        bx_lk, by_lk = lx - bw_lk / 2, ly - 0.5
        extras.append({
            'type': 'rectangle', 'id': f'_ar{i}~gly~lk1',
            'x': bx_lk, 'y': by_lk, 'width': bw_lk, 'height': bh_lk,
            'strokeColor': lk_sc, 'backgroundColor': lk_sc, 'fillStyle': 'solid',
            'strokeWidth': 1.2, 'roughness': 0, 'opacity': op, 'strokeStyle': 'solid',
            'roundness': {'type': 3},
        })
        # Shackle arch
        sh_x0, sh_y0 = lx - 2.8, by_lk
        extras.append({
            'type': 'line', 'id': f'_ar{i}~gly~lk2',
            'x': sh_x0, 'y': sh_y0,
            'points': [[0, 0], [0, -3.2], [1.4, -4.6], [4.2, -4.6], [5.6, -3.2], [5.6, 0]],
            'strokeColor': lk_sc, 'backgroundColor': 'transparent', 'fillStyle': 'solid',
            'strokeWidth': 1.5, 'roughness': 0, 'opacity': op, 'strokeStyle': 'solid',
            'roundness': None,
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

    # 1. Propagate groupIds and customData.veId from containers to bound text elements
    for el in els:
        cid = el.get('containerId')
        if cid and cid in by_id:
            parent_el = by_id[cid]
            parent_grps = parent_el.get('groupIds') or []
            if parent_grps:
                cur = list(el.get('groupIds') or [])
                for g in parent_grps:
                    if g not in cur:
                        cur.append(g)
                el['groupIds'] = cur
            parent_cd = parent_el.get('customData')
            if isinstance(parent_cd, dict) and parent_cd.get('veId'):
                cur_cd = el.get('customData')
                if not (isinstance(cur_cd, dict) and cur_cd.get('veId')):
                    el['customData'] = {**(cur_cd or {}), 'veId': parent_cd['veId'], 'veRole': 'part'}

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
        # Primary bindable shape inside the component's group covering >= 55% of anchor.
        # Skip multi-compartment entities (`~hdr` + fields) so a full-height hitbox is synthesized instead.
        gid = f'grp_{sid}'
        grp_els = by_group.get(gid, [])
        is_entity = any(str(g_el.get('id', '')).endswith('~hdr') for g_el in grp_els)
        best = None
        best_area = 0.0
        if not is_entity:
            for g_el in grp_els:
                if g_el.get('type') not in BINDABLE_TYPES:
                    continue
                eid = str(g_el.get('id', ''))
                if '~ico~' in eid or '~gly~' in eid:
                    continue
                area = float(g_el.get('width', 0)) * float(g_el.get('height', 0))
                # Use `>=` so back-to-front `m_stack` selects the front-most box (`id~0`)
                if (g_el.get('width', 0) >= anchor['w'] * 0.55
                        and g_el.get('height', 0) >= anchor['h'] * 0.55
                        and area >= best_area):
                    best = g_el
                    best_area = area
        if best is not None:
            bind_target_cache[sid] = best
            return best
        # Pure-line silhouette (db, bucket, queue, pipe, cloud, gateway, entity, etc.):
        # create a transparent bindable rectangle in the same group (ONLY in .excalidraw!)
        hb_id = sid if sid not in by_id else f'{sid}~bind'
        seed_val = (zlib.crc32(hb_id.encode('utf-8')) % 900000) + 1000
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
            'customData': {'veId': sid, 'veRole': 'primary'},
        }
        for g_el in grp_els:
            gcd = g_el.get('customData')
            if isinstance(gcd, dict) and gcd.get('veId') == sid and gcd.get('veRole') == 'primary':
                g_el['customData'] = {**gcd, 'veRole': 'part'}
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
        is_double = bool(spec.get('double'))
        if is_double:
            # Group the two parallel rails with the tip arrow; never bind startBinding onto the 18px end-tip stub!
            dgid = f'grp_dbl_{idx}'
            for part_id in (ar_id, f'{ar_id}~gly~d0', f'{ar_id}~gly~d1', f'{ar_id}~gly~tail'):
                pel = by_id.get(part_id)
                if pel is not None:
                    cur = list(pel.get('groupIds') or [])
                    if dgid not in cur:
                        cur.append(dgid)
                    pel['groupIds'] = cur
            tail_el = by_id.get(f'{ar_id}~gly~tail')
            if tail_el is not None and a_id and a_id in hinh:
                t_start = _find_or_make_target(a_id)
                if t_start is not None:
                    tail_el['startBinding'] = _make_binding(t_start, pts[0])
                    _add_bound(t_start, tail_el['id'])
        else:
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
