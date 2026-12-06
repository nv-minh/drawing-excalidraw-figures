"""Sparse visibility-grid Orthogonal A* Obstacle Router for scripts/ve.py.

Pure Python standard-library geometry router (zero third-party dependencies):
- Builds a compact non-uniform orthogonal Hanan/visibility coordinate grid from
  start/end launch stubs, midpoints, obstacle clearance perimeters, narrow-corridor
  centerlines, and shifted parallel tracks derived from existing routed segments.
- Deterministic A* search with admissible Manhattan + lower-bound bend heuristic,
  explicit 90-degree turn penalty, existing-segment crossing penalty, parallel
  corridor overlap penalty, and hard `max_expansions` cap so routing can never hang.
- Strictly forbids crossing the interior of any obstacle rectangle and honors
  `start_side` / `end_side` launch and approach stubs.
- Post-processes collinear waypoints into minimal crisp orthogonal polylines.
"""
from __future__ import annotations

import heapq
import math
from typing import Any, Iterable, Sequence

# ───────────────────────── constants ─────────────────────────
VALID_SIDES = ('top', 'bottom', 'left', 'right')

_DIR_E = 0  # +x (right)
_DIR_W = 1  # -x (left)
_DIR_S = 2  # +y (bottom)
_DIR_N = 3  # -y (top)
_DIR_NONE = -1

_SIDE_TO_DIR: dict[str, int] = {
    'right': _DIR_E,
    'left': _DIR_W,
    'bottom': _DIR_S,
    'top': _DIR_N,
}
_OPP_DIR: dict[int, int] = {
    _DIR_E: _DIR_W,
    _DIR_W: _DIR_E,
    _DIR_S: _DIR_N,
    _DIR_N: _DIR_S,
}
_DIR_VEC: dict[int, tuple[int, int]] = {
    _DIR_E: (1, 0),
    _DIR_W: (-1, 0),
    _DIR_S: (0, 1),
    _DIR_N: (0, -1),
}

# Cost parameters
BEND_PENALTY = 45.0
CROSSING_PENALTY = 120.0
PARALLEL_OVERLAP_BASE = 160.0
PARALLEL_OVERLAP_PER_PX = 2.5
PARALLEL_PROXIMITY_TOL = 9.0
SOFT_CLEARANCE_BASE = 28.0
SOFT_CLEARANCE_PER_PX = 1.5

_MAX_GRID_AXIS = 96
_COORD_MERGE_EPS = 0.5
_INF = float('inf')

# Shape types treated as solid obstacles when routing from a `hinh` map
_SOLID_SHAPE_TYPES = frozenset({'box', 'ellipse', 'diamond', 'rectangle'})


# ───────────────────────── validation & geometry helpers ─────────────────────────
def _check_finite_num(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f'{name} must be a finite number, got {val!r}')
    fval = float(val)
    if not math.isfinite(fval):
        raise ValueError(f'{name} must be a finite number, got {val!r}')
    return fval


def _normalize_point(pt: Sequence[Any], name: str) -> tuple[float, float]:
    if not isinstance(pt, (tuple, list)) or len(pt) != 2:
        raise ValueError(f'{name} must be a 2-tuple of finite numbers, got {pt!r}')
    return (_check_finite_num(pt[0], f'{name}[0]'), _check_finite_num(pt[1], f'{name}[1]'))


def _normalize_side(side: str | None, name: str) -> str | None:
    if side is None:
        return None
    s = str(side).strip().lower()
    if s not in VALID_SIDES:
        raise ValueError(f"{name} must be one of {VALID_SIDES} or None, got {side!r}")
    return s


def _normalize_obstacles(obstacles: Iterable[Any] | None) -> list[tuple[float, float, float, float]]:
    """Convert obstacle dicts/tuples into canonical `(x0, y0, x1, y1)` rectangles."""
    if not obstacles:
        return []
    rects: list[tuple[float, float, float, float]] = []
    for obs in obstacles:
        if isinstance(obs, dict):
            if 'x0' in obs and 'y0' in obs and 'x1' in obs and 'y1' in obs:
                x0 = _check_finite_num(obs['x0'], 'obstacle.x0')
                y0 = _check_finite_num(obs['y0'], 'obstacle.y0')
                x1 = _check_finite_num(obs['x1'], 'obstacle.x1')
                y1 = _check_finite_num(obs['y1'], 'obstacle.y1')
            elif 'x' in obs and 'y' in obs and 'w' in obs and 'h' in obs:
                x0 = _check_finite_num(obs['x'], 'obstacle.x')
                y0 = _check_finite_num(obs['y'], 'obstacle.y')
                w = _check_finite_num(obs['w'], 'obstacle.w')
                h = _check_finite_num(obs['h'], 'obstacle.h')
                x1, y1 = x0 + w, y0 + h
            else:
                continue
        elif isinstance(obs, (tuple, list)) and len(obs) == 4:
            x0 = _check_finite_num(obs[0], 'obstacle[0]')
            y0 = _check_finite_num(obs[1], 'obstacle[1]')
            w = _check_finite_num(obs[2], 'obstacle[2]')
            h = _check_finite_num(obs[3], 'obstacle[3]')
            x1, y1 = x0 + w, y0 + h
        else:
            continue
        if x1 - x0 > 1e-6 and y1 - y0 > 1e-6:
            rects.append((x0, y0, x1, y1))
    return rects


def _point_strictly_inside_rect(pt: tuple[float, float], rect: tuple[float, float, float, float], eps: float = 0.5) -> bool:
    x0, y0, x1, y1 = rect
    return (x0 + eps) < pt[0] < (x1 - eps) and (y0 + eps) < pt[1] < (y1 - eps)


def _horiz_hits_rect(y: float, xa: float, xb: float, rect: tuple[float, float, float, float], pad: float) -> bool:
    """Return True if horizontal segment `(xa..xb, y)` intersects `rect` expanded by `pad`."""
    x0, y0, x1, y1 = rect
    return (y0 - pad) < y < (y1 + pad) and xb > (x0 - pad) and xa < (x1 + pad)


def _vert_hits_rect(x: float, ya: float, yb: float, rect: tuple[float, float, float, float], pad: float) -> bool:
    """Return True if vertical segment `(x, ya..yb)` intersects `rect` expanded by `pad`."""
    x0, y0, x1, y1 = rect
    return (x0 - pad) < x < (x1 + pad) and yb > (y0 - pad) and ya < (y1 + pad)


def _horiz_overlap_rect(y: float, xa: float, xb: float, rect: tuple[float, float, float, float], pad: float) -> float:
    x0, y0, x1, y1 = rect
    if not ((y0 - pad) < y < (y1 + pad)):
        return 0.0
    ov = min(xb, x1 + pad) - max(xa, x0 - pad)
    return ov if ov > 0.0 else 0.0


def _vert_overlap_rect(x: float, ya: float, yb: float, rect: tuple[float, float, float, float], pad: float) -> float:
    x0, y0, x1, y1 = rect
    if not ((x0 - pad) < x < (x1 + pad)):
        return 0.0
    ov = min(yb, y1 + pad) - max(ya, y0 - pad)
    return ov if ov > 0.0 else 0.0


def _seg_cross_diag(a0: tuple[float, float], a1: tuple[float, float],
                    b0: tuple[float, float], b1: tuple[float, float]) -> bool:
    """Return True if open interiors of segments `a0-a1` and `b0-b1` intersect."""
    dx1, dy1 = a1[0] - a0[0], a1[1] - a0[1]
    dx2, dy2 = b1[0] - b0[0], b1[1] - b0[1]
    det = dx1 * dy2 - dy1 * dx2
    if abs(det) < 1e-9:
        return False
    t = ((b0[0] - a0[0]) * dy2 - (b0[1] - a0[1]) * dx2) / det
    u = ((b0[0] - a0[0]) * dy1 - (b0[1] - a0[1]) * dx1) / det
    return 0.01 < t < 0.99 and 0.01 < u < 0.99


def _parse_existing_segments(
    existing_segments: Iterable[Any] | None,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[tuple[tuple[float, float], tuple[float, float]]]]:
    """Partition existing segments into horizontal `(y, x0, x1)`, vertical `(x, y0, y1)`, and diagonal lists."""
    horiz: list[tuple[float, float, float]] = []
    vert: list[tuple[float, float, float]] = []
    diag: list[tuple[tuple[float, float], tuple[float, float]]] = []
    if not existing_segments:
        return horiz, vert, diag
    for seg in existing_segments:
        if not isinstance(seg, (tuple, list)) or len(seg) < 2:
            continue
        q0, q1 = seg[0], seg[1]
        if not (isinstance(q0, (tuple, list)) and isinstance(q1, (tuple, list)) and len(q0) == 2 and len(q1) == 2):
            continue
        try:
            x0, y0 = _check_finite_num(q0[0], 'seg'), _check_finite_num(q0[1], 'seg')
            x1, y1 = _check_finite_num(q1[0], 'seg'), _check_finite_num(q1[1], 'seg')
        except ValueError:
            continue
        if math.hypot(x1 - x0, y1 - y0) < 1.0:
            continue
        if abs(y1 - y0) < 1.0:
            horiz.append(((y0 + y1) * 0.5, min(x0, x1), max(x0, x1)))
        elif abs(x1 - x0) < 1.0:
            vert.append(((x0 + x1) * 0.5, min(y0, y1), max(y0, y1)))
        else:
            diag.append(((x0, y0), (x1, y1)))
    return horiz, vert, diag


def _compute_stub_point(
    pt: tuple[float, float],
    side: str | None,
    other_pt: tuple[float, float],
    other_side: str | None,
    obstacles: list[tuple[float, float, float, float]],
    clearance: float,
) -> tuple[tuple[float, float] | None, int]:
    """Compute a clean outward launch/approach stub point `(sx, sy)` and its direction code.

    Returns `(None, dir)` if an obstacle sits flush against `pt` in the launch direction.
    """
    if side is None:
        return pt, _DIR_NONE
    d = _SIDE_TO_DIR[side]
    if clearance <= 0.0:
        return pt, d

    vx, vy = _DIR_VEC[d]
    # Use a compact launch stub (up to 8px when clearance >= 8) so multi-lane parallel tracks
    # have room to nest cleanly between the stub and obstacle clearance borders.
    stub_len = min(clearance, max(6.0, clearance * 0.55))

    # Avoid overshooting the opposite endpoint when source and target face each other closely
    if other_side is not None and _SIDE_TO_DIR[other_side] == _OPP_DIR[d]:
        ahead = (other_pt[0] - pt[0]) * vx + (other_pt[1] - pt[1]) * vy
        if ahead > 0.0 and ahead < 2.0 * stub_len:
            stub_len = min(stub_len, ahead * 0.45)

    # Respect any obstacle lying directly ahead along the launch ray
    px, py = pt
    nearest_hit: float | None = None
    for ox0, oy0, ox1, oy1 in obstacles:
        if vx != 0:
            if not (oy0 - 0.5 < py < oy1 + 0.5):
                continue
            dist = (ox0 - px) if vx > 0 else (px - ox1)
        else:
            if not (ox0 - 0.5 < px < ox1 + 0.5):
                continue
            dist = (oy0 - py) if vy > 0 else (py - oy1)
        if dist >= -1e-6:
            if nearest_hit is None or dist < nearest_hit:
                nearest_hit = dist

    if nearest_hit is not None:
        if nearest_hit <= 0.5:
            return None, d
        if nearest_hit < stub_len + 1.0:
            stub_len = min(stub_len, nearest_hit * 0.5)

    if stub_len < 0.25:
        return pt, d
    return (px + vx * stub_len, py + vy * stub_len), d


def _dedup_and_cap_coords(
    required: list[float],
    optional: list[float],
    max_axis: int = _MAX_GRID_AXIS,
) -> list[float]:
    """Build sorted, deduplicated coordinate axis preserving all `required` anchor coordinates."""
    req_sorted = sorted(required)
    req_clean: list[float] = []
    for c in req_sorted:
        if not req_clean or abs(c - req_clean[-1]) > 1e-4:
            req_clean.append(c)

    # Filter optional coordinates that nearly duplicate a required coordinate or each other
    opt_clean: list[float] = []
    for c in sorted(optional):
        if any(abs(c - r) < _COORD_MERGE_EPS for r in req_clean):
            continue
        if opt_clean and abs(c - opt_clean[-1]) < _COORD_MERGE_EPS:
            continue
        opt_clean.append(c)

    budget = max(0, max_axis - len(req_clean))
    if len(opt_clean) > budget and budget > 0:
        # Uniform deterministic thinning while preserving outer extremes
        if budget == 1:
            opt_clean = [opt_clean[len(opt_clean) // 2]]
        else:
            step = (len(opt_clean) - 1) / float(budget - 1)
            opt_clean = [opt_clean[round(i * step)] for i in range(budget)]
    elif budget == 0:
        opt_clean = []

    merged = sorted(req_clean + opt_clean)
    return merged


def _build_visibility_grid(
    p0: tuple[float, float],
    p1: tuple[float, float],
    s0: tuple[float, float],
    s1: tuple[float, float],
    obstacles: list[tuple[float, float, float, float]],
    exist_h: list[tuple[float, float, float]],
    exist_v: list[tuple[float, float, float]],
    clearance: float,
) -> tuple[list[float], list[float]]:
    """Construct compact non-uniform orthogonal Hanan/visibility coordinates `(xs, ys)`."""
    clr = max(clearance, 2.0)
    track_step = max(12.0, min(16.0, clr * 0.9))

    req_x = [p0[0], p1[0], s0[0], s1[0]]
    req_y = [p0[1], p1[1], s0[1], s1[1]]
    opt_x: list[float] = [
        (p0[0] + p1[0]) * 0.5,
        (s0[0] + s1[0]) * 0.5,
        p0[0] - clr, p0[0] + clr,
        p1[0] - clr, p1[0] + clr,
    ]
    opt_y: list[float] = [
        (p0[1] + p1[1]) * 0.5,
        (s0[1] + s1[1]) * 0.5,
        p0[1] - clr, p0[1] + clr,
        p1[1] - clr, p1[1] + clr,
    ]

    all_x0 = [p0[0], p1[0], s0[0], s1[0]]
    all_x1 = [p0[0], p1[0], s0[0], s1[0]]
    all_y0 = [p0[1], p1[1], s0[1], s1[1]]
    all_y1 = [p0[1], p1[1], s0[1], s1[1]]

    for ox0, oy0, ox1, oy1 in obstacles:
        opt_x.append(ox0 - clr)
        opt_x.append(ox1 + clr)
        opt_y.append(oy0 - clr)
        opt_y.append(oy1 + clr)
        all_x0.append(ox0)
        all_x1.append(ox1)
        all_y0.append(oy0)
        all_y1.append(oy1)

    # Outer envelope channels so paths can always wrap cleanly around the entire obstacle field
    env_min_x, env_max_x = min(all_x0), max(all_x1)
    env_min_y, env_max_y = min(all_y0), max(all_y1)
    req_x.extend([env_min_x - clr, env_max_x + clr])
    req_y.extend([env_min_y - clr, env_max_y + clr])
    opt_x.extend([env_min_x - clr - track_step, env_max_x + clr + track_step])
    opt_y.extend([env_min_y - clr - track_step, env_max_y + clr + track_step])

    # Corridor centerlines and multi-lane tracks between narrow adjacent obstacle gaps (0 < gap < 2.2 * clr)
    if len(obstacles) >= 2:
        x_edges = sorted({ox0 for ox0, _, _, _ in obstacles} | {ox1 for _, _, ox1, _ in obstacles})
        for i in range(len(x_edges) - 1):
            gap = x_edges[i + 1] - x_edges[i]
            if 1.0 < gap < 2.2 * clr:
                opt_x.append((x_edges[i] + x_edges[i + 1]) * 0.5)
                if gap >= 16.0:
                    opt_x.append(x_edges[i] + gap / 3.0)
                    opt_x.append(x_edges[i] + 2.0 * gap / 3.0)
        y_edges = sorted({oy0 for _, oy0, _, _ in obstacles} | {oy1 for _, _, _, oy1 in obstacles})
        for i in range(len(y_edges) - 1):
            gap = y_edges[i + 1] - y_edges[i]
            if 1.0 < gap < 2.2 * clr:
                opt_y.append((y_edges[i] + y_edges[i + 1]) * 0.5)
                if gap >= 16.0:
                    opt_y.append(y_edges[i] + gap / 3.0)
                    opt_y.append(y_edges[i] + 2.0 * gap / 3.0)

    # Shifted parallel corridor tracks so bundled arrows separate onto distinct non-overlapping lanes
    if exist_h:
        seen_hy: list[float] = []
        for sy, _sx0, _sx1 in sorted(exist_h, key=lambda it: it[0]):
            if not seen_hy or abs(sy - seen_hy[-1]) >= 2.0:
                seen_hy.append(sy)
        for sy in seen_hy[:24]:
            opt_y.append(sy - track_step)
            opt_y.append(sy + track_step)

    if exist_v:
        seen_vx: list[float] = []
        for sx, _sy0, _sy1 in sorted(exist_v, key=lambda it: it[0]):
            if not seen_vx or abs(sx - seen_vx[-1]) >= 2.0:
                seen_vx.append(sx)
        for sx in seen_vx[:24]:
            opt_x.append(sx - track_step)
            opt_x.append(sx + track_step)

    xs = _dedup_and_cap_coords(req_x, opt_x)
    ys = _dedup_and_cap_coords(req_y, opt_y)
    return xs, ys


def _nearest_index(coords: list[float], val: float) -> int:
    best_i = 0
    best_d = abs(coords[0] - val)
    for i, c in enumerate(coords):
        d = abs(c - val)
        if d < best_d:
            best_d = d
            best_i = i
    return best_i


def _simplify_orthogonal_polyline(
    pts: list[tuple[float, float]],
    exact_start: tuple[float, float],
    exact_end: tuple[float, float],
) -> list[tuple[float, float]]:
    """Collapse consecutive duplicates and collinear intermediate points into minimal crisp vertices."""
    if not pts:
        return []
    # Remove near-duplicate consecutive vertices
    dedup: list[tuple[float, float]] = [pts[0]]
    for pt in pts[1:]:
        if math.hypot(pt[0] - dedup[-1][0], pt[1] - dedup[-1][1]) > 1e-5:
            dedup.append(pt)
    if len(dedup) <= 2:
        return [exact_start, exact_end]

    # Collapse collinear runs along X or Y
    out: list[tuple[float, float]] = [dedup[0]]
    for i in range(1, len(dedup) - 1):
        a = out[-1]
        b = dedup[i]
        c = dedup[i + 1]
        same_x = abs(a[0] - b[0]) < 1e-4 and abs(b[0] - c[0]) < 1e-4
        same_y = abs(a[1] - b[1]) < 1e-4 and abs(b[1] - c[1]) < 1e-4
        if same_x or same_y:
            continue
        out.append(b)
    out.append(dedup[-1])

    # Preserve exact endpoints and align shared-axis internal coordinates to avoid sub-pixel skew
    res: list[tuple[float, float]] = [exact_start]
    for p in out[1:-1]:
        px = round(p[0], 2)
        py = round(p[1], 2)
        if abs(p[0] - exact_start[0]) < 1e-4:
            px = exact_start[0]
        elif abs(p[0] - exact_end[0]) < 1e-4:
            px = exact_end[0]
        if abs(p[1] - exact_start[1]) < 1e-4:
            py = exact_start[1]
        elif abs(p[1] - exact_end[1]) < 1e-4:
            py = exact_end[1]
        res.append((px, py))
    res.append(exact_end)

    # Final pass in case rounding made adjacent points collinear
    final: list[tuple[float, float]] = [res[0]]
    for i in range(1, len(res) - 1):
        a = final[-1]
        b = res[i]
        c = res[i + 1]
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-4:
            continue
        same_x = abs(a[0] - b[0]) < 1e-4 and abs(b[0] - c[0]) < 1e-4
        same_y = abs(a[1] - b[1]) < 1e-4 and abs(b[1] - c[1]) < 1e-4
        if same_x or same_y:
            continue
        final.append(b)
    if math.hypot(res[-1][0] - final[-1][0], res[-1][1] - final[-1][1]) > 1e-5 or len(final) == 1:
        final.append(res[-1])
    return final


def _heuristic(x: float, y: float, d: int, gx: float, gy: float, end_approach_dir: int) -> float:
    """Admissible Manhattan distance + minimum required bend penalty lower bound."""
    dx = gx - x
    dy = gy - y
    manhattan = abs(dx) + abs(dy)
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        if end_approach_dir != _DIR_NONE and d != _DIR_NONE and d != end_approach_dir:
            if d == _OPP_DIR[end_approach_dir]:
                return 2.0 * BEND_PENALTY
            return BEND_PENALTY
        return 0.0

    min_bends = 0
    if abs(dx) > 1e-6 and abs(dy) > 1e-6:
        min_bends = 1
    elif d != _DIR_NONE:
        if d == _DIR_E and dx < -1e-6:
            min_bends = 2
        elif d == _DIR_W and dx > 1e-6:
            min_bends = 2
        elif d == _DIR_S and dy < -1e-6:
            min_bends = 2
        elif d == _DIR_N and dy > 1e-6:
            min_bends = 2
        elif (d in (_DIR_E, _DIR_W) and abs(dy) > 1e-6) or (d in (_DIR_S, _DIR_N) and abs(dx) > 1e-6):
            min_bends = 1
    return manhattan + min_bends * BEND_PENALTY


# ───────────────────────── public A* router ─────────────────────────
def _route_orthogonal_astar_core(
    p0: tuple[float, float],
    p1: tuple[float, float],
    start_side: str | None,
    end_side: str | None,
    obstacles: list[tuple[float, float, float, float]],
    *,
    clearance: float = 14.0,
    existing_segments: Iterable[Any] | None = None,
    max_expansions: int = 4000,
    endpoint_boxes: list[tuple[float, float, float, float]] | None = None,
) -> list[tuple[float, float]] | None:
    if max_expansions <= 0:
        return None

    # Reject impossible start/end points strictly inside any obstacle interior
    for rect in obstacles:
        if _point_strictly_inside_rect(p0, rect) or _point_strictly_inside_rect(p1, rect):
            return None

    if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 1e-5:
        return [p0, p1]

    s0, start_dir = _compute_stub_point(p0, start_side, p1, end_side, obstacles, clearance)
    s1, end_out_dir = _compute_stub_point(p1, end_side, p0, start_side, obstacles, clearance)
    if s0 is None or s1 is None:
        return None
    end_approach_dir = _OPP_DIR[end_out_dir] if end_out_dir != _DIR_NONE else _DIR_NONE

    # Include endpoint source/target boxes as middle-route obstacles (only if s0 and s1 lie outside them)
    mid_obstacles = list(obstacles)
    if endpoint_boxes:
        for eb in endpoint_boxes:
            if not _point_strictly_inside_rect(s0, eb, eps=-0.25) and not _point_strictly_inside_rect(s1, eb, eps=-0.25):
                mid_obstacles.append(eb)

    exist_h, exist_v, exist_diag = _parse_existing_segments(existing_segments)

    # Validate launch and approach stub segments themselves do not pierce any obstacle
    hard_pad = min(1.0, clearance * 0.25) if clearance > 0.0 else 0.0
    if hard_pad > 0.0 and mid_obstacles:
        # Ensure tight gaps near s0/s1 remain navigable without allowing interior crossings
        min_stub_gap = hard_pad
        for r in mid_obstacles:
            rx0, ry0, rx1, ry1 = r
            for sp in (s0, s1):
                dx = max(rx0 - sp[0], 0.0, sp[0] - rx1)
                dy = max(ry0 - sp[1], 0.0, sp[1] - ry1)
                d_box = math.hypot(dx, dy)
                if d_box < min_stub_gap:
                    min_stub_gap = max(0.0, d_box * 0.5)
        hard_pad = min_stub_gap
    soft_pad = max(0.0, clearance - 1.0) if clearance > 1.0 else 0.0

    def _segment_blocked(a: tuple[float, float], b: tuple[float, float], rects: list[tuple[float, float, float, float]]) -> bool:
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-6:
            return False
        if abs(a[1] - b[1]) < 1e-6:
            y = a[1]
            xa, xb = (a[0], b[0]) if a[0] <= b[0] else (b[0], a[0])
            for r in rects:
                if _horiz_hits_rect(y, xa, xb, r, 0.25):
                    return True
        else:
            x = a[0]
            ya, yb = (a[1], b[1]) if a[1] <= b[1] else (b[1], a[1])
            for r in rects:
                if _vert_hits_rect(x, ya, yb, r, 0.25):
                    return True
        return False

    if _segment_blocked(p0, s0, obstacles) or _segment_blocked(s1, p1, obstacles):
        return None

    # Build compact visibility grid
    xs, ys = _build_visibility_grid(p0, p1, s0, s1, mid_obstacles, exist_h, exist_v, clearance)
    nx, ny = len(xs), len(ys)
    sx_i, sy_i = _nearest_index(xs, s0[0]), _nearest_index(ys, s0[1])
    gx_i, gy_i = _nearest_index(xs, s1[0]), _nearest_index(ys, s1[1])
    gx_val, gy_val = xs[gx_i], ys[gy_i]

    # Trivial coincident stub case (s0 == s1)
    if sx_i == gx_i and sy_i == gy_i:
        raw_pts = [p0, s0, p1]
        return _simplify_orthogonal_polyline(raw_pts, p0, p1)

    edge_cache: dict[tuple[bool, int, int, int], tuple[bool, float]] = {}

    def _eval_edge(is_horiz: bool, fixed_i: int, lo_i: int, hi_i: int) -> tuple[bool, float]:
        key = (is_horiz, fixed_i, lo_i, hi_i)
        cached = edge_cache.get(key)
        if cached is not None:
            return cached

        penalty = 0.0
        if is_horiz:
            y = ys[fixed_i]
            xa, xb = xs[lo_i], xs[hi_i]
            for rect in mid_obstacles:
                if _horiz_hits_rect(y, xa, xb, rect, hard_pad):
                    edge_cache[key] = (True, 0.0)
                    return True, 0.0
                if soft_pad > hard_pad:
                    ov_s = _horiz_overlap_rect(y, xa, xb, rect, soft_pad)
                    if ov_s > 0.0:
                        penalty += SOFT_CLEARANCE_BASE + SOFT_CLEARANCE_PER_PX * ov_s
            for sy, sx0, sx1 in exist_h:
                if abs(y - sy) < PARALLEL_PROXIMITY_TOL:
                    ov = min(xb, sx1) - max(xa, sx0)
                    if ov > 1.0:
                        penalty += PARALLEL_OVERLAP_BASE + PARALLEL_OVERLAP_PER_PX * ov
            for sx, sy0, sy1 in exist_v:
                if xa + 1.0 < sx < xb - 1.0 and sy0 + 1.0 < y < sy1 - 1.0:
                    penalty += CROSSING_PENALTY
            if exist_diag:
                a0, a1 = (xa, y), (xb, y)
                for b0, b1 in exist_diag:
                    if _seg_cross_diag(a0, a1, b0, b1):
                        penalty += CROSSING_PENALTY
        else:
            x = xs[fixed_i]
            ya, yb = ys[lo_i], ys[hi_i]
            for rect in mid_obstacles:
                if _vert_hits_rect(x, ya, yb, rect, hard_pad):
                    edge_cache[key] = (True, 0.0)
                    return True, 0.0
                if soft_pad > hard_pad:
                    ov_s = _vert_overlap_rect(x, ya, yb, rect, soft_pad)
                    if ov_s > 0.0:
                        penalty += SOFT_CLEARANCE_BASE + SOFT_CLEARANCE_PER_PX * ov_s
            for sx, sy0, sy1 in exist_v:
                if abs(x - sx) < PARALLEL_PROXIMITY_TOL:
                    ov = min(yb, sy1) - max(ya, sy0)
                    if ov > 1.0:
                        penalty += PARALLEL_OVERLAP_BASE + PARALLEL_OVERLAP_PER_PX * ov
            for sy, sx0, sx1 in exist_h:
                if ya + 1.0 < sy < yb - 1.0 and sx0 + 1.0 < x < sx1 - 1.0:
                    penalty += CROSSING_PENALTY
            if exist_diag:
                a0, a1 = (x, ya), (x, yb)
                for b0, b1 in exist_diag:
                    if _seg_cross_diag(a0, a1, b0, b1):
                        penalty += CROSSING_PENALTY

        edge_cache[key] = (False, penalty)
        return False, penalty

    # A* priority queue: (f_rounded, h_rounded, bends, ix, iy, direction)
    # State key: (ix, iy, direction)
    start_state = (sx_i, sy_i, start_dir)
    h0 = _heuristic(xs[sx_i], ys[sy_i], start_dir, gx_val, gy_val, end_approach_dir)
    open_heap: list[tuple[float, float, int, int, int, int]] = [(round(h0, 6), round(h0, 6), 0, sx_i, sy_i, start_dir)]
    best_g: dict[tuple[int, int, int], float] = {start_state: 0.0}
    came_from: dict[tuple[int, int, int], tuple[int, int, int]] = {}

    goal_best_cost = _INF
    goal_best_state: tuple[int, int, int] | None = None
    expansions = 0

    while open_heap:
        f_cur, _h_cur, bends_cur, ix, iy, cur_dir = heapq.heappop(open_heap)
        if f_cur >= goal_best_cost - 1e-6:
            break
        state = (ix, iy, cur_dir)
        g_cur = best_g.get(state, _INF)
        # Skip stale heap entries
        if f_cur > round(g_cur + _heuristic(xs[ix], ys[iy], cur_dir, gx_val, gy_val, end_approach_dir), 6) + 1e-5:
            continue

        expansions += 1
        if expansions > max_expansions:
            return None

        if ix == gx_i and iy == gy_i:
            # Complete final approach into p1 along `end_approach_dir`
            if end_approach_dir != _DIR_NONE:
                if cur_dir == _OPP_DIR[end_approach_dir]:
                    # Arriving directly backward over the approach stub is disallowed
                    continue
                end_turn = BEND_PENALTY if (cur_dir != _DIR_NONE and cur_dir != end_approach_dir) else 0.0
            else:
                end_turn = 0.0
            total_cost = g_cur + end_turn
            if total_cost < goal_best_cost - 1e-6:
                goal_best_cost = total_cost
                goal_best_state = state
            continue

        for ndir in (_DIR_E, _DIR_W, _DIR_S, _DIR_N):
            if cur_dir != _DIR_NONE and ndir == _OPP_DIR[cur_dir]:
                continue
            if ndir == _DIR_E:
                nix, niy = ix + 1, iy
                if nix >= nx:
                    continue
                blocked, pen = _eval_edge(True, iy, ix, nix)
                step_dist = xs[nix] - xs[ix]
            elif ndir == _DIR_W:
                nix, niy = ix - 1, iy
                if nix < 0:
                    continue
                blocked, pen = _eval_edge(True, iy, nix, ix)
                step_dist = xs[ix] - xs[nix]
            elif ndir == _DIR_S:
                nix, niy = ix, iy + 1
                if niy >= ny:
                    continue
                blocked, pen = _eval_edge(False, ix, iy, niy)
                step_dist = ys[niy] - ys[iy]
            else:
                nix, niy = ix, iy - 1
                if niy < 0:
                    continue
                blocked, pen = _eval_edge(False, ix, niy, iy)
                step_dist = ys[iy] - ys[niy]

            if blocked:
                continue

            is_bend = (cur_dir != _DIR_NONE and ndir != cur_dir)
            ng = g_cur + step_dist + pen + (BEND_PENALTY if is_bend else 0.0)
            nstate = (nix, niy, ndir)
            if ng < best_g.get(nstate, _INF) - 1e-6:
                best_g[nstate] = ng
                came_from[nstate] = state
                nh = _heuristic(xs[nix], ys[niy], ndir, gx_val, gy_val, end_approach_dir)
                nf = ng + nh
                if nf < goal_best_cost - 1e-6:
                    heapq.heappush(
                        open_heap,
                        (round(nf, 6), round(nh, 6), bends_cur + (1 if is_bend else 0), nix, niy, ndir),
                    )

    if goal_best_state is None:
        return None

    # Reconstruct grid path from s0 to s1
    grid_pts: list[tuple[float, float]] = []
    cur: tuple[int, int, int] | None = goal_best_state
    while cur is not None:
        grid_pts.append((xs[cur[0]], ys[cur[1]]))
        cur = came_from.get(cur)
    grid_pts.reverse()

    full_pts = [p0] + grid_pts + [p1]
    return _simplify_orthogonal_polyline(full_pts, p0, p1)


def route_orthogonal_astar(
    p0: Sequence[float],
    p1: Sequence[float],
    start_side: str | None,
    end_side: str | None,
    obstacles: Iterable[Any] | None,
    *,
    clearance: float = 14.0,
    existing_segments: Iterable[Any] | None = None,
    max_expansions: int = 4000,
) -> list[tuple[float, float]] | None:
    """Compute an obstacle-free orthogonal polyline from `p0` to `p1` via sparse visibility-grid A*.

    Parameters
    ----------
    p0, p1:
        Start and end `(x, y)` coordinates.
    start_side, end_side:
        Optional port sides (`'left' | 'right' | 'top' | 'bottom' | None`) determining launch
        and approach stub directions.
    obstacles:
        Iterable of obstacle rectangles (`{'x', 'y', 'w', 'h'}`, `{'x0', 'y0', 'x1', 'y1'}`, or
        `(x, y, w, h)`), excluding source/target boxes.
    clearance:
        Preferred clearance margin around obstacle boxes in diagram units (default `14.0`).
    existing_segments:
        Optional iterable of previously routed segments `((x0, y0), (x1, y1))` (or 3-tuples with
        a tag) used to penalize crossings (`+120.0`) and encourage parallel corridor track separation.
    max_expansions:
        Hard expansion cap guaranteeing deterministic termination (default `4000`).

    Returns
    -------
    list[tuple[float, float]] | None
        Minimal orthogonal polyline starting at `p0` and ending at `p1`, or `None` if no valid
        obstacle-free route exists within `max_expansions`.
    """
    pt0 = _normalize_point(p0, 'p0')
    pt1 = _normalize_point(p1, 'p1')
    s_side = _normalize_side(start_side, 'start_side')
    e_side = _normalize_side(end_side, 'end_side')
    clr = _check_finite_num(clearance, 'clearance')
    if clr < 0.0:
        raise ValueError(f'clearance must be >= 0, got {clearance!r}')
    if isinstance(max_expansions, bool) or not isinstance(max_expansions, int):
        raise ValueError(f'max_expansions must be an int, got {max_expansions!r}')

    obs_rects = _normalize_obstacles(obstacles)
    return _route_orthogonal_astar_core(
        pt0, pt1, s_side, e_side, obs_rects,
        clearance=clr,
        existing_segments=existing_segments,
        max_expansions=max_expansions,
    )


# ───────────────────────── high-level shape helper ─────────────────────────
def _infer_side(shape: dict[str, Any], tx: float, ty: float) -> str:
    cx = float(shape['x']) + float(shape['w']) * 0.5
    cy = float(shape['y']) + float(shape['h']) * 0.5
    dx, dy = tx - cx, ty - cy
    hw = max(float(shape['w']) * 0.5, 1.0)
    hh = max(float(shape['h']) * 0.5, 1.0)
    if abs(dx) / hw >= abs(dy) / hh:
        return 'right' if dx >= 0.0 else 'left'
    return 'bottom' if dy >= 0.0 else 'top'


def _shape_port_point(b: dict[str, Any], side: str, at: float = 0.5) -> tuple[float, float]:
    """Compute exact border attachment point on shape `b` (matching `ve_core.mep`)."""
    x, y, w, h = float(b['x']), float(b['y']), float(b['w']), float(b['h'])
    pr = float(b.get('padR', 0))
    pt = float(b.get('padT', 0))
    pb = float(b.get('padB', 0))
    kind = b.get('shape', b.get('t'))
    u = max(0.0, min(1.0, float(at)))
    if kind in ('ellipse', 'diamond'):
        cx, cy = x + w * 0.5, y + h * 0.5
        rx, ry = w * 0.5, h * 0.5
        if kind == 'ellipse':
            t = 2.0 * u - 1.0
            fac = math.sqrt(max(0.0, 1.0 - t * t))
        else:
            fac = max(0.0, 1.0 - abs(2.0 * u - 1.0))
        if side == 'top':
            return (x + w * u, cy - ry * fac - pt)
        if side == 'bottom':
            return (x + w * u, cy + ry * fac + pb)
        if side == 'left':
            return (cx - rx * fac, y + h * u)
        return (cx + rx * fac + pr, y + h * u)
    if side == 'top':
        return (x + w * u, y - pt)
    if side == 'bottom':
        return (x + w * u, y + h + pb)
    if side == 'left':
        return (x, y + h * u)
    return (x + w + pr, y + h * u)


def _retract_outward(pt: tuple[float, float], side: str, dist: float) -> tuple[float, float]:
    if dist <= 0.0:
        return pt
    vx, vy = _DIR_VEC[_SIDE_TO_DIR[side]]
    return (pt[0] + vx * dist, pt[1] + vy * dist)


def _rect_encloses(outer: dict[str, Any], inner: dict[str, Any]) -> bool:
    ox0, oy0 = float(outer['x']), float(outer['y'])
    ox1, oy1 = ox0 + float(outer['w']), oy0 + float(outer['h'])
    ix0, iy0 = float(inner['x']), float(inner['y'])
    ix1, iy1 = ix0 + float(inner['w']), iy0 + float(inner['h'])
    return ox0 - 4.0 <= ix0 and oy0 - 4.0 <= iy0 and ox1 + 4.0 >= ix1 and oy1 + 4.0 >= iy1


def _collect_arrow_obstacles(
    hinh: dict[str, dict[str, Any]],
    frm_id: str,
    to_id: str,
    a: dict[str, Any],
    b: dict[str, Any],
    obstacles: Iterable[Any] | None,
) -> list[tuple[float, float, float, float]]:
    """Collect solid obstacle rects excluding `a`, `b`, and any container enclosing `a` or `b`."""
    raw: list[Any] = []
    if obstacles is not None:
        for h in obstacles:
            if h is a or h is b:
                continue
            if isinstance(h, dict):
                hid = h.get('id')
                if hid in (frm_id, to_id):
                    continue
                if 'x' in h and 'y' in h and 'w' in h and 'h' in h:
                    if _rect_encloses(h, a) or _rect_encloses(h, b):
                        continue
            raw.append(h)
    else:
        for hid, h in hinh.items():
            if hid in (frm_id, to_id) or h is a or h is b:
                continue
            if not isinstance(h, dict):
                continue
            if h.get('ghost') or h.get('under') or '~' in str(hid):
                continue
            ht = h.get('t')
            if ht in _SOLID_SHAPE_TYPES:
                pass
            elif ht == 'anchor' and not str(hid).startswith('note@') and float(h.get('w', 0)) >= 24.0 and float(h.get('h', 0)) >= 24.0:
                pass
            else:
                continue
            if _rect_encloses(h, a) or _rect_encloses(h, b):
                continue
            raw.append(h)
    return _normalize_obstacles(raw)


def route_arrow_astar(
    hinh: dict[str, dict[str, Any]],
    frm_id: str,
    to_id: str,
    *,
    from_side: str | None = None,
    to_side: str | None = None,
    from_at: float = 0.5,
    to_at: float = 0.5,
    clearance: float = 14.0,
    existing_segments: Iterable[Any] | None = None,
    obstacles: Iterable[Any] | None = None,
    max_expansions: int = 4000,
    retract: float = 6.0,
) -> list[tuple[float, float]] | None:
    """Route an orthogonal obstacle-avoiding arrow between `hinh[frm_id]` and `hinh[to_id]`.

    Respects explicit `from_side` / `to_side` (or infers clean facing sides when omitted),
    retracts endpoints outward by `retract` units (matching `ve_core.lui`), avoids all other
    solid shapes in `hinh` (or `obstacles`), and prevents wrap-around routes from slicing
    back through the source or target boxes.
    """
    if not isinstance(hinh, dict) or frm_id not in hinh or to_id not in hinh or frm_id == to_id:
        return None
    a = hinh[frm_id]
    b = hinh[to_id]
    clr = _check_finite_num(clearance, 'clearance')
    if clr < 0.0:
        raise ValueError(f'clearance must be >= 0, got {clearance!r}')
    fa = _check_finite_num(from_at, 'from_at')
    ta = _check_finite_num(to_at, 'to_at')
    ret = max(0.0, _check_finite_num(retract, 'retract'))
    if isinstance(max_expansions, bool) or not isinstance(max_expansions, int):
        raise ValueError(f'max_expansions must be an int, got {max_expansions!r}')

    acx, acy = float(a['x']) + float(a['w']) * 0.5, float(a['y']) + float(a['h']) * 0.5
    bcx, bcy = float(b['x']) + float(b['w']) * 0.5, float(b['y']) + float(b['h']) * 0.5

    fs_explicit = _normalize_side(from_side, 'from_side')
    ts_explicit = _normalize_side(to_side, 'to_side')
    fs0 = fs_explicit or _infer_side(a, bcx, bcy)
    ts0 = ts_explicit or _infer_side(b, acx, acy)

    obs_rects = _collect_arrow_obstacles(hinh, frm_id, to_id, a, b, obstacles)
    end_boxes = _normalize_obstacles([a, b])

    side_pairs: list[tuple[str, str, float, float]] = [(fs0, ts0, fa, ta)]
    if fs_explicit is None or ts_explicit is None:
        # Prepare fallback side pairs if the default facing side is boxed in by adjacent obstacles
        dx, dy = bcx - acx, bcy - acy
        horiz = abs(dx) >= abs(dy)
        alt_from = [fs_explicit] if fs_explicit else (
            ['top', 'bottom', 'left' if dx >= 0 else 'right'] if horiz else ['left', 'right', 'top' if dy >= 0 else 'bottom']
        )
        alt_to = [ts_explicit] if ts_explicit else (
            ['top', 'bottom', 'right' if dx >= 0 else 'left'] if horiz else ['left', 'right', 'bottom' if dy >= 0 else 'top']
        )
        for sf in alt_from:
            for st in alt_to:
                cand = (sf, st, fa if sf == fs0 else 0.5, ta if st == ts0 else 0.5)
                if cand not in side_pairs:
                    side_pairs.append(cand)
        side_pairs = side_pairs[:6]

    for sf, st, u_f, u_t in side_pairs:
        pa_raw = _shape_port_point(a, sf, u_f)
        pb_raw = _shape_port_point(b, st, u_t)
        # Shrink retraction if endpoints directly face each other across a very narrow gap
        gap_dist = math.hypot(pb_raw[0] - pa_raw[0], pb_raw[1] - pa_raw[1])
        eff_ret = min(ret, gap_dist * 0.25) if gap_dist > 1e-3 else 0.0
        pa = _retract_outward(pa_raw, sf, eff_ret)
        pb = _retract_outward(pb_raw, st, eff_ret)
        pts = _route_orthogonal_astar_core(
            pa, pb, sf, st, obs_rects,
            clearance=clr,
            existing_segments=existing_segments,
            max_expansions=max_expansions,
            endpoint_boxes=end_boxes,
        )
        if pts is not None:
            return pts
    return None
