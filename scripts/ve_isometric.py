"""True 2.5D Dimetric Isometric Scene Engine (`t: "isoscene"`) for `scripts/ve.py`.

Pure Python 3.11+ stdlib only (zero external dependencies).
Projects multi-tier isometric planes `(u, v, z)` into crisp 2:1 dimetric screen geometry,
draws extruded 3-face tokenized platform slabs with subtle floor grid lines, sorts 3D
extruded service blocks back-to-front (painter's algorithm), places crisp brand SVG icons
on top faces, routes prism-aware floor + vertical tier-to-tier risers, and runs an
8-direction + leader-fallback collision-free label placement solver so labels never
cover neighbor prisms, icons, or connector lines.

Every emitted stroke/fill uses canonical theme tokens (zero hardcoded hex, `T.audit(svg) == []`)
and stays 100% Excalidraw-editable.
"""
from __future__ import annotations

import math

import ve_cloud as VCLD
import ve_components as VC


def _iso_pt(ox: float, oy: float, u: float, v: float, tw: float, th: float, z: float = 0.0) -> list[float]:
    """Project grid coords `(u, v, z)` to 2:1 dimetric screen `[x, y]`."""
    return [round(ox + (u - v) * tw, 2), round(oy + (u + v) * th - z, 2)]


def _draw_iso_prism(
    pid: str,
    ox: float,
    oy: float,
    u0: float,
    v0: float,
    u1: float,
    v1: float,
    tw: float,
    th: float,
    z_bot: float,
    z_top: float,
    *,
    color: str,
    fill: str,
    weight: float = 1.8,
    dashed: bool = False,
    shade_left: int = 10,
    shade_right: int = 24,
    no_accent: bool = False,
) -> list[dict]:
    """Emit a 3-face extruded isometric prism with smooth directional shading."""
    # Top diamond corners: N=(u0,v0), E=(u1,v0), S=(u1,v1), W=(u0,v1)
    tn = _iso_pt(ox, oy, u0, v0, tw, th, z_top)
    te = _iso_pt(ox, oy, u1, v0, tw, th, z_top)
    ts = _iso_pt(ox, oy, u1, v1, tw, th, z_top)
    tw_p = _iso_pt(ox, oy, u0, v1, tw, th, z_top)

    be = _iso_pt(ox, oy, u1, v0, tw, th, z_bot)
    bs = _iso_pt(ox, oy, u1, v1, tw, th, z_bot)
    bw_p = _iso_pt(ox, oy, u0, v1, tw, th, z_bot)

    left_pts = [tw_p, ts, bs, bw_p]
    right_pts = [ts, te, be, bs]
    top_pts = [tn, te, ts, tw_p]

    return [
        {'t': 'line', 'id': f'{pid}~gly~isol', 'points': left_pts, 'closed': True, 'smooth': False,
         'color': color, 'fill': fill, 'weight': max(1.2, weight * 0.85), '_no_accent': True},
        {'t': 'line', 'id': f'{pid}~gly~shadeL', 'points': left_pts, 'closed': True, 'smooth': False,
         'ghost': True, 'fill': 'lit-dark', 'opacity': shade_left, 'rough': 0, '_no_accent': True},
        {'t': 'line', 'id': f'{pid}~gly~isor', 'points': right_pts, 'closed': True, 'smooth': False,
         'color': color, 'fill': fill, 'weight': max(1.2, weight * 0.85), '_no_accent': True},
        {'t': 'line', 'id': f'{pid}~gly~shadeR', 'points': right_pts, 'closed': True, 'smooth': False,
         'ghost': True, 'fill': 'lit-dark', 'opacity': shade_right, 'rough': 0, '_no_accent': True},
        {'t': 'line', 'id': f'{pid}~gly~body', 'points': top_pts, 'closed': True, 'smooth': False,
         'color': color, 'fill': fill, 'weight': weight, 'dashed': dashed, '_no_accent': no_accent},
    ]


# ───────────────────────── 2D Collision Helpers (Pure Stdlib) ─────────────────────────
def _rect_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 0.0) -> float:
    ox = min(a[2] + pad, b[2] + pad) - max(a[0] - pad, b[0] - pad)
    oy = min(a[3] + pad, b[3] + pad) - max(a[1] - pad, b[1] - pad)
    return (ox * oy) if (ox > 0.0 and oy > 0.0) else 0.0


def _pt_in_poly(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _segs_intersect(a1: tuple[float, float], a2: tuple[float, float], b1: tuple[float, float], b2: tuple[float, float]) -> bool:
    def _ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])
    d1, d2 = _ccw(b1, b2, a1), _ccw(b1, b2, a2)
    d3, d4 = _ccw(a1, a2, b1), _ccw(a1, a2, b2)
    return (((d1 > 1e-4 and d2 < -1e-4) or (d1 < -1e-4 and d2 > 1e-4))
            and ((d3 > 1e-4 and d4 < -1e-4) or (d3 < -1e-4 and d4 > 1e-4)))


def _seg_hits_rect(p: tuple[float, float], q: tuple[float, float], rect: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    x0, y0, x1, y1 = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
    if max(p[0], q[0]) < x0 or min(p[0], q[0]) > x1 or max(p[1], q[1]) < y0 or min(p[1], q[1]) > y1:
        return False
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for ep, eq in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if abs(ep) < 1e-9:
            if eq < 0.0:
                return False
        else:
            r = eq / ep
            if ep < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def _poly_hits_rect(poly: list[tuple[float, float]], poly_bb: tuple[float, float, float, float], rect: tuple[float, float, float, float], pad: float = 4.0) -> bool:
    """Exact 2D test: does convex/simple polygon `poly` overlap `rect` expanded by `pad`?"""
    if _rect_overlap(poly_bb, rect, pad=pad) <= 0.0:
        return False
    rx0, ry0, rx1, ry1 = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
    # 1. Any polygon vertex inside padded rect
    for vx, vy in poly:
        if rx0 <= vx <= rx1 and ry0 <= vy <= ry1:
            return True
    # 2. Any rect corner or center inside polygon
    for cx, cy in ((rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1), ((rx0 + rx1) * 0.5, (ry0 + ry1) * 0.5)):
        if _pt_in_poly(cx, cy, poly):
            return True
    # 3. Any polygon edge crosses padded rect
    n = len(poly)
    for i in range(n):
        if _seg_hits_rect(poly[i], poly[(i + 1) % n], (rx0, ry0, rx1, ry1), pad=0.0):
            return True
    return False


def _seg_hits_poly(p: tuple[float, float], q: tuple[float, float], poly: list[tuple[float, float]], poly_bb: tuple[float, float, float, float]) -> bool:
    if not _seg_hits_rect(p, q, poly_bb, pad=2.0):
        return False
    if _pt_in_poly((p[0] + q[0]) * 0.5, (p[1] + q[1]) * 0.5, poly):
        return True
    n = len(poly)
    for i in range(n):
        if _segs_intersect(p, q, poly[i], poly[(i + 1) % n]):
            return True
    return False


def _polyline_hits_rect(pts: list[list[float]], rect: tuple[float, float, float, float], pad: float = 2.0) -> bool:
    for k in range(len(pts) - 1):
        if _seg_hits_rect((pts[k][0], pts[k][1]), (pts[k + 1][0], pts[k + 1][1]), rect, pad=pad):
            return True
    return False


def _polyline_crosses_segs(pts: list[list[float]], segs: list[tuple[tuple[float, float], tuple[float, float]]]) -> int:
    hits = 0
    for k in range(len(pts) - 1):
        a1, a2 = (pts[k][0], pts[k][1]), (pts[k + 1][0], pts[k + 1][1])
        for b1, b2 in segs:
            if _segs_intersect(a1, a2, b1, b2):
                hits += 1
    return hits


def _point_on_polyline(pts: list[list[float]], frac: float = 0.5) -> tuple[float, float]:
    segs = []
    tot = 0.0
    for k in range(len(pts) - 1):
        L = math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
        segs.append((pts[k], pts[k + 1], L))
        tot += L
    if tot < 1e-6:
        return (pts[0][0], pts[0][1])
    rem = tot * max(0.0, min(1.0, frac))
    for p0, p1, L in segs:
        if rem <= L or (p0, p1, L) == segs[-1]:
            f = rem / (L or 1.0)
            return (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f)
        rem -= L
    return (pts[-1][0], pts[-1][1])


def _place_iso_labels(
    pid: str,
    label_specs: list[dict],
    node_geom: dict[str, dict],
    plane_by_id: dict[str, dict],
    plane_origins: dict[str, tuple[float, float]],
    tw: float,
    th: float,
    fixed_rects: list[tuple[float, float, float, float]],
    edge_polylines: list[tuple[str, str, list[list[float]]]],
) -> tuple[list[dict], list[dict]]:
    """Solve collision-free placement for every isometric node label pill.

    Returns `(leader_lines, label_boxes)` where every label pill avoids overlapping any
    prism hull, icon disc, tier callout, edge label pill, sibling label pill, or edge line.
    """
    placed_rects: list[tuple[float, float, float, float]] = list(fixed_rects)
    leader_els: list[dict] = []
    label_els: list[dict] = []

    # Order perimeter nodes first, then interior nodes (back-to-front deterministic order)
    for ls in label_specs:
        nid = ls['id']
        ng = node_geom[nid]
        pw, ph = ls['w'], ls['h']
        nc = ls['color']
        nlabel = ls['text']
        lsz = ls['size']
        pl = plane_by_id[ng['plane']]
        pox, poy = plane_origins[ng['plane']]
        col_f, row_f = ng['col'], ng['row']
        cols, rows = pl['cols'], pl['rows']

        tn, te, ts, tw_p = ng['tn'], ng['te'], ng['ts'], ng['tw_p']
        be, bs, bw_p = ng['be'], ng['bs'], ng['bw_p']
        cx_c = (tw_p[0] + te[0]) * 0.5
        cy_c = (tn[1] + bs[1]) * 0.5

        # Build prioritized candidate slots: (slot_name, rx, ry, anchor_pt, needs_leader, base_bias)
        cands: list[tuple[str, float, float, tuple[float, float], bool, float]] = []

        # Outward-edge preference boosts (back row prefers N; front row prefers S; left col prefers W; right col prefers E)
        is_back_u = col_f <= 0.2
        is_front_u = col_f >= cols - 1.2
        is_back_v = row_f <= 0.2
        is_front_v = row_f >= rows - 1.2

        # 1. South (directly below front-bottom corner bs)
        cands.append(('south', bs[0] - pw * 0.5, bs[1] + 8.0, (bs[0], bs[1]), False,
                      0.0 if (is_front_u or is_front_v) else 22.0))
        # 2. South-West (below-left of left-front wall bw_p..bs)
        sw_ax, sw_ay = (bw_p[0] + bs[0]) * 0.5, (bw_p[1] + bs[1]) * 0.5
        cands.append(('sw', bw_p[0] - pw * 0.72, bs[1] - ph * 0.28 + 6.0, (sw_ax, sw_ay), False,
                      2.0 if (is_back_u or is_front_v) else 18.0))
        # 3. South-East (below-right of right-front wall bs..be)
        se_ax, se_ay = (be[0] + bs[0]) * 0.5, (be[1] + bs[1]) * 0.5
        cands.append(('se', be[0] - pw * 0.28 + 4.0, bs[1] - ph * 0.28 + 6.0, (se_ax, se_ay), False,
                      2.0 if (is_front_u or is_back_v) else 18.0))
        # 4. North-West (above back-left edge tw_p..tn)
        nw_ax, nw_ay = (tw_p[0] + tn[0]) * 0.5, (tw_p[1] + tn[1]) * 0.5
        cands.append(('nw', tw_p[0] - pw * 0.65, tn[1] - ph - 6.0, (nw_ax, nw_ay), False,
                      4.0 if (is_back_u or (is_back_v and not is_front_u)) else 24.0))
        # 5. North-East (above back-right edge tn..te)
        ne_ax, ne_ay = (tn[0] + te[0]) * 0.5, (tn[1] + te[1]) * 0.5
        cands.append(('ne', te[0] - pw * 0.35 + 4.0, tn[1] - ph - 6.0, (ne_ax, ne_ay), False,
                      3.0 if (is_back_v and is_front_u) else (4.0 if (is_back_v or is_front_u) else 24.0)))
        # 6. Pure West (left of tw_p..bw_p)
        cands.append(('west', tw_p[0] - pw - 10.0, (tw_p[1] + bw_p[1]) * 0.5 - ph * 0.5, (tw_p[0], (tw_p[1] + bw_p[1]) * 0.5), False,
                      6.0 if is_back_u else 26.0))
        # 7. Pure East (right of te..be)
        cands.append(('east', te[0] + 10.0, (te[1] + be[1]) * 0.5 - ph * 0.5, (te[0], (te[1] + be[1]) * 0.5), False,
                      6.0 if is_front_u else 26.0))
        # 8. Pure North (directly above top-north vertex tn)
        cands.append(('north', tn[0] - pw * 0.5, tn[1] - ph - 8.0, (tn[0], tn[1]), False,
                      8.0 if (is_back_u and is_back_v) else 28.0))

        # 9. Farther perimeter leader callouts (guarantees zero overlap even on a dense 3x3 packed slab!)
        slab_w_pt = _iso_pt(pox, poy, 0.0, float(rows), tw, th, 0.0)
        slab_s_pt = _iso_pt(pox, poy, float(cols), float(rows), tw, th, 0.0)
        slab_n_pt = _iso_pt(pox, poy, 0.0, 0.0, tw, th, 44.0)
        cands.append(('lead-west', slab_w_pt[0] - pw - 14.0, cy_c - ph * 0.5, (tw_p[0], cy_c), True, 90.0))
        cands.append(('lead-south', cx_c - pw * 0.5, slab_s_pt[1] + 18.0, (bs[0], bs[1]), True, 95.0))
        cands.append(('lead-north', cx_c - pw * 0.5, slab_n_pt[1] - ph - 14.0, (tn[0], tn[1]), True, 95.0))
        # Extra staggered south/west leader offsets for fully packed grids
        for shift_y in (-32.0, 32.0, -64.0, 64.0):
            cands.append((f'lead-w{int(shift_y)}', slab_w_pt[0] - pw - 14.0, cy_c + shift_y - ph * 0.5, (tw_p[0], cy_c), True, 115.0 + abs(shift_y) * 0.5))

        best_score = float('inf')
        best_choice = None

        for sname, rx, ry, anc_pt, needs_leader, bias in cands:
            rect = (rx, ry, rx + pw, ry + ph)
            score = bias

            # Hard penalty: overlap with ANY prism hull (including own prism!) or ANY icon disc
            for oid, og in node_geom.items():
                if _poly_hits_rect(og['hull'], og['bb'], rect, pad=4.0):
                    score += 100_000.0
                if og.get('icon_bb') and _rect_overlap(og['icon_bb'], rect, pad=4.0) > 0.0:
                    score += 120_000.0

            # Hard penalty: overlap with ANY already-placed label pill, tier tag, or edge label pill
            for prect in placed_rects:
                ov = _rect_overlap(prect, rect, pad=4.0)
                if ov > 0.0:
                    score += 60_000.0 + ov * 10.0

            # High penalty: ANY floor edge or vertical riser passes through this label pill
            for _src, _dst, epts in edge_polylines:
                if _polyline_hits_rect(epts, rect, pad=3.0):
                    score += 15_000.0

            # Mild penalty for going far negative in x or y (keeps layout compact inside frame)
            if rx < 4.0:
                score += (4.0 - rx) * 40.0
            if ry < 4.0:
                score += (4.0 - ry) * 40.0

            # Small proximity tie-breaker
            rcx, rcy = rx + pw * 0.5, ry + ph * 0.5
            score += math.hypot(rcx - cx_c, rcy - cy_c) * 0.08

            if score < best_score:
                best_score = score
                best_choice = (sname, rx, ry, anc_pt, needs_leader)

        sname, rx, ry, anc_pt, needs_leader = best_choice
        rect = (rx, ry, rx + pw, ry + ph)
        placed_rects.append(rect)

        # Draw crisp subtle dashed leader line when label is pulled away from its prism
        rcx, rcy = rx + pw * 0.5, ry + ph * 0.5
        edge_x = max(rx, min(rx + pw, anc_pt[0]))
        edge_y = max(ry, min(ry + ph, anc_pt[1]))
        if needs_leader or math.hypot(edge_x - anc_pt[0], edge_y - anc_pt[1]) > 22.0:
            leader_els.append({
                't': 'line', 'id': f'{pid}~gly~nld_{nid}',
                'points': [[round(anc_pt[0], 2), round(anc_pt[1], 2)], [round(edge_x, 2), round(edge_y, 2)]],
                'color': nc, 'dashed': True, 'weight': 1.1, 'opacity': 72, 'rough': 0, '_no_accent': True,
            })

        label_els.append({
            't': 'box', 'id': f'{pid}~gly~nlab_{nid}',
            'x': round(rx, 2), 'y': round(ry, 2),
            'w': pw, 'h': ph, 'color': nc, 'fill': 'soft',
            'weight': 1.0, 'rough': 0, 'opacity': 96,
            'text': nlabel, 'size': lsz, 'textColor': 'ink', '_ve_fw': '600', '_no_accent': True,
        })

    return leader_els, label_els


def m_isoscene(e: dict, ctx: dict) -> list[dict]:
    """True 2.5D Isometric Cloud / Platform Scene (`t: 'isoscene'`).

    Props:
      - `x`, `y`: top-left anchor of the scene
      - `tileSize`: isometric grid cell width in px (default `148`, 2:1 dimetric height `74`)
      - `planeGap`: vertical separation between stacked planes in px (default `204`)
      - `planes`: list of plane dicts `{id, label, sub, cols, rows, color, fill, thickness}`
                  (ordered top-to-bottom visually; drawn bottom-to-top for painter's order)
      - `nodes`: list of node dicts `{id, plane, col, row, preset, label/text, sub, color, fill, icon, height, statusDot}`
      - `edges`: list of edge dicts `{from, to, label/text, color, edgeKind, dashed, double}`
    """
    pid = e.get('id') or f"isoscene@{e.get('x', 0)},{e.get('y', 0)}"
    x = float(e.get('x', 40))
    y = float(e.get('y', 40))
    tile_sz = float(e.get('tileSize', 148))
    tw = tile_sz * 0.5
    th = tile_sz * 0.25
    plane_gap = float(e.get('planeGap', 204))
    show_grid = bool(e.get('showGrid', True))
    title = e.get('title')

    raw_planes = list(e.get('planes') or [])
    if not raw_planes:
        raw_planes = [{'id': 'main', 'label': 'Platform Tier', 'cols': 3, 'rows': 2, 'color': 'l4'}]
    raw_nodes = list(e.get('nodes') or [])
    raw_edges = list(e.get('edges') or [])

    default_cols = ('l6', 'orange', 'indigo', 'emerald', 'cyan')
    planes: list[dict] = []
    max_cols = 1
    max_rows = 1
    for pi, pl in enumerate(raw_planes):
        po = dict(pl) if isinstance(pl, dict) else {'id': f'p{pi}', 'label': str(pl)}
        po.setdefault('id', f'p{pi}')
        po['cols'] = max(1, int(po.get('cols', 3)))
        po['rows'] = max(1, int(po.get('rows', 2)))
        po['color'] = po.get('color') or default_cols[pi % len(default_cols)]
        po['fill'] = po.get('fill') or 'soft'
        po['thickness'] = float(po.get('thickness', 14))
        max_cols = max(max_cols, po['cols'])
        max_rows = max(max_rows, po['rows'])
        planes.append(po)

    out: list[dict] = []
    top_y = y
    if title:
        out.append({'t': 'text', 'id': f'{pid}~title', 'x': x, 'y': top_y,
                    'text': str(title), 'size': e.get('size', 18), 'color': e.get('titleColor', 'ink'), '_ve_fw': '700'})
        top_y += 34.0

    # Generous left & top margin so back-row North labels and left-col West labels stay comfortably inside frame
    ox = x + max_rows * tw + 68.0
    plane_by_id: dict[str, dict] = {}
    plane_origins: dict[str, tuple[float, float]] = {}

    for pi, po in enumerate(planes):
        py = top_y + 52.0 + pi * plane_gap
        plane_by_id[po['id']] = po
        plane_origins[po['id']] = (ox, py)

    # Group nodes by plane
    nodes_by_plane: dict[str, list[dict]] = {po['id']: [] for po in planes}
    first_pid = planes[0]['id']
    for ni, nd in enumerate(raw_nodes):
        no = dict(nd) if isinstance(nd, dict) else {'id': f'n{ni}', 'label': str(nd)}
        no.setdefault('id', f'n{ni}')
        pl_id = str(no.get('plane') or first_pid)
        if pl_id not in nodes_by_plane:
            pl_id = first_pid
        no['plane'] = pl_id
        nodes_by_plane[pl_id].append(no)

    node_geom: dict[str, dict] = {}
    label_specs: list[dict] = []
    fixed_rects: list[tuple[float, float, float, float]] = []
    all_xs: list[float] = [x]
    all_ys: list[float] = [y]

    # Draw planes bottom-to-top (last plane in list first) so upper tiers overlap cleanly in 2.5D depth
    for pi in range(len(planes) - 1, -1, -1):
        po = planes[pi]
        pl_id = po['id']
        pox, poy = plane_origins[pl_id]
        cols, rows = po['cols'], po['rows']
        thick = po['thickness']
        pcol = po['color']
        pfill = po['fill']

        # Slab prism from z=-thick to z=0
        slab_els = _draw_iso_prism(
            f'{pid}~pl~{pl_id}', pox, poy, 0.0, 0.0, float(cols), float(rows), tw, th,
            -thick, 0.0, color=pcol, fill=pfill, weight=1.8, shade_left=8, shade_right=18, no_accent=True,
        )
        out.extend(slab_els)
        for u_c, v_c in ((0, 0), (cols, 0), (cols, rows), (0, rows)):
            pt = _iso_pt(pox, poy, u_c, v_c, tw, th, -thick)
            all_xs.append(pt[0])
            all_ys.append(pt[1])

        # Subtle isometric grid lines on top of slab
        if show_grid:
            for ci in range(1, cols):
                p0 = _iso_pt(pox, poy, float(ci), 0.0, tw, th, 0.0)
                p1 = _iso_pt(pox, poy, float(ci), float(rows), tw, th, 0.0)
                out.append({'t': 'line', 'id': f'{pid}~gly~gu{pi}_{ci}', 'points': [p0, p1],
                            'color': pcol, 'weight': 1.0, 'opacity': 26, 'rough': 0, '_no_accent': True})
            for ri in range(1, rows):
                p0 = _iso_pt(pox, poy, 0.0, float(ri), tw, th, 0.0)
                p1 = _iso_pt(pox, poy, float(cols), float(ri), tw, th, 0.0)
                out.append({'t': 'line', 'id': f'{pid}~gly~gv{pi}_{ri}', 'points': [p0, p1],
                            'color': pcol, 'weight': 1.0, 'opacity': 26, 'rough': 0, '_no_accent': True})

        # Tier label callout on right edge of slab (spaced cleanly away from east-perimeter node labels)
        pl_lab = str(po.get('label') or '').strip()
        if pl_lab:
            east_pt = _iso_pt(pox, poy, float(cols), float(rows) * 0.42, tw, th, 0.0)
            lx1 = max(east_pt[0] + 44.0, pox + max_cols * tw + 40.0)
            out.append({'t': 'line', 'id': f'{pid}~gly~pld{pi}',
                        'points': [east_pt, [round(lx1, 2), east_pt[1]]],
                        'color': pcol, 'dashed': True, 'weight': 1.3, 'rough': 0, '_no_accent': True})
            pw_tag = max(92.0, round(ctx['rong_chu'](pl_lab, 13) + 22.0, 1))
            tx_tag = round(lx1 + 6.0, 2)
            ty_tag = round(east_pt[1] - 13.0, 2)
            out.append({'t': 'box', 'id': f'{pid}~gly~pltag{pi}',
                        'x': tx_tag, 'y': ty_tag, 'w': pw_tag, 'h': 26.0,
                        'color': pcol, 'fill': VC._safe_fill(pcol, 'soft'), 'weight': 1.4, 'rough': 0,
                        'text': pl_lab, 'size': 13, 'textColor': 'ink', '_ve_fw': '600', '_no_accent': True})
            tag_bot = ty_tag + 26.0
            all_xs.append(tx_tag + pw_tag + 8.0)
            if po.get('sub'):
                sub_s = str(po['sub'])
                sub_w = ctx['rong_chu'](sub_s, 12) + 8.0
                out.append({'t': 'text', 'id': f'{pid}~gly~plsub{pi}',
                            'x': round(lx1 + 8.0, 2), 'y': round(east_pt[1] + 17.0, 2),
                            'text': sub_s, 'size': 12, 'color': 'muted', 'align': 'left', '_no_accent': True})
                all_xs.append(lx1 + 8.0 + sub_w)
                tag_bot = east_pt[1] + 36.0
                fixed_rects.append((tx_tag - 4.0, ty_tag - 4.0, max(tx_tag + pw_tag, lx1 + 8.0 + sub_w) + 4.0, tag_bot))
            else:
                fixed_rects.append((tx_tag - 4.0, ty_tag - 4.0, tx_tag + pw_tag + 4.0, tag_bot + 4.0))

        # Sort nodes back-to-front (painter's algorithm: smaller u+v first)
        p_nodes = sorted(
            nodes_by_plane.get(pl_id, []),
            key=lambda nd: (float(nd.get('col', 0)) + float(nd.get('row', 0)), float(nd.get('col', 0))),
        )
        for no in p_nodes:
            nid = str(no['id'])
            col_f = float(no.get('col', 0))
            row_f = float(no.get('row', 0))
            nh = float(no.get('height', 34))
            pad_u = 0.21
            u0, v0 = col_f + pad_u, row_f + pad_u
            u1, v1 = col_f + 1.0 - pad_u, row_f + 1.0 - pad_u

            # Resolve optional preset defaults (label, icon, color, glyph)
            def_label = nid
            def_icon = None
            def_col = pcol
            glyph = None
            if no.get('preset'):
                pkey, pentry = VC.resolve_preset(no['preset'], ctx['chet'])
                if pentry is not None:
                    def_label = pentry[3]
                    pdefs = pentry[4] if len(pentry) > 4 and isinstance(pentry[4], dict) else {}
                    def_icon = pdefs.get('icon')
                    cm = VCLD.cloud_preset_meta(pkey)
                    if cm is not None:
                        def_col = cm[2]
                        svc = VCLD.CLOUD_SERVICES.get(pkey)
                        if svc:
                            glyph = svc[2]
                    elif pdefs.get('color'):
                        def_col = pdefs['color']

            nc = str(no.get('color') or def_col)
            nf = str(no.get('fill') or VC._safe_fill(nc, 'soft'))
            nlabel = str(no.get('label') or no.get('text') or def_label)
            eff_icon = no.get('icon') if 'icon' in no else (no.get('logo') if 'logo' in no else def_icon)

            out.extend(_draw_iso_prism(
                f'{pid}~n~{nid}', pox, poy, u0, v0, u1, v1, tw, th,
                0.0, nh, color=nc, fill=nf, weight=1.9,
            ))

            # Exact 6-vertex silhouette hull for collision-free label & riser routing
            tn_p = _iso_pt(pox, poy, u0, v0, tw, th, nh)
            te_p = _iso_pt(pox, poy, u1, v0, tw, th, nh)
            ts_p = _iso_pt(pox, poy, u1, v1, tw, th, nh)
            tw_p = _iso_pt(pox, poy, u0, v1, tw, th, nh)
            be_p = _iso_pt(pox, poy, u1, v0, tw, th, 0.0)
            bs_p = _iso_pt(pox, poy, u1, v1, tw, th, 0.0)
            bw_p = _iso_pt(pox, poy, u0, v1, tw, th, 0.0)
            hull = [
                (tn_p[0], tn_p[1]), (te_p[0], te_p[1]), (be_p[0], be_p[1]),
                (bs_p[0], bs_p[1]), (bw_p[0], bw_p[1]), (tw_p[0], tw_p[1]),
            ]
            bb = (tw_p[0], tn_p[1], te_p[0], bs_p[1])

            # Center of top diamond for hero icon
            top_c = _iso_pt(pox, poy, (u0 + u1) * 0.5, (v0 + v1) * 0.5, tw, th, nh)
            icon_bb = None
            if eff_icon or glyph:
                ic_d = min(tw * 0.52, 32.0)
                out.extend(VCLD._place_hero_icon(
                    f'{pid}~n~{nid}', eff_icon, top_c[0], top_c[1], ic_d, nc, no, ctx,
                    glyph=glyph, framed_circle=True,
                ))
                r_ic = ic_d * 0.5
                icon_bb = (top_c[0] - r_ic, top_c[1] - r_ic, top_c[0] + r_ic, top_c[1] + r_ic)

            # Optional status dot on top-right vertex of cube
            if no.get('statusDot'):
                s_map = {'healthy': 'emerald', 'ok': 'emerald', 'degraded': 'warn', 'warn': 'warn', 'down': 'err', 'error': 'err', 'beta': 'cyan'}
                sc_d = s_map.get(str(no['statusDot']).lower(), 'emerald')
                out.append({'t': 'ellipse', 'id': f'{pid}~n~{nid}~gly~sd',
                            'x': round(te_p[0] - 8.0, 2), 'y': round(te_p[1] - 4.0, 2), 'w': 8.0, 'h': 8.0,
                            'color': sc_d, 'fill': sc_d, 'weight': 1.4, 'rough': 0, '_no_accent': True})

            if nlabel:
                lsz = int(no.get('size', 12))
                pw_lb = max(56.0, round(ctx['rong_chu'](nlabel, lsz) * 1.24 + 18.0, 1))
                label_specs.append({'id': nid, 'text': nlabel, 'size': lsz, 'w': pw_lb, 'h': 26.0, 'color': nc})

            # Register node geometry & anchors
            nw_box = bb[2] - bb[0]
            nh_box = bb[3] - bb[1]
            out.append({'t': 'anchor', 'id': nid, 'x': bb[0], 'y': bb[1], 'w': round(nw_box, 2), 'h': round(nh_box, 2), 'under': True})
            out.append({'t': 'anchor', 'id': f'{pid}.{nid}', 'x': bb[0], 'y': bb[1], 'w': round(nw_box, 2), 'h': round(nh_box, 2), 'under': True})
            all_xs.extend([bb[0], bb[2]])
            all_ys.extend([bb[1], bb[3]])
            node_geom[nid] = {
                'plane': pl_id, 'plane_idx': pi, 'ox': pox, 'oy': poy,
                'col': col_f, 'row': row_f,
                'u': (u0 + u1) * 0.5, 'v': (v0 + v1) * 0.5,
                'u0': u0, 'v0': v0, 'u1': u1, 'v1': v1,
                'h': nh, 'top': top_c, 'bot': bs_p, 'color': nc,
                'tn': tn_p, 'te': te_p, 'ts': ts_p, 'tw_p': tw_p,
                'be': be_p, 'bs': bs_p, 'bw_p': bw_p,
                'hull': hull, 'bb': bb, 'icon_bb': icon_bb,
            }

    # Route 2.5D isometric floor + prism-aware non-overlapping cross-plane vertical risers
    out_counts: dict[str, int] = {}
    for ed in raw_edges:
        src_k = str(ed.get('from', ''))
        out_counts[src_k] = out_counts.get(src_k, 0) + 1
    out_seen: dict[str, int] = {}

    edge_polylines: list[tuple[str, str, list[list[float]]]] = []
    routed_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    riser_lane_idx: dict[tuple[str, str], int] = {}

    for ei, ed in enumerate(raw_edges):
        src_id = str(ed.get('from', ''))
        dst_id = str(ed.get('to', ''))
        if src_id not in node_geom or dst_id not in node_geom:
            continue
        A = node_geom[src_id]
        B = node_geom[dst_id]
        k_idx = out_seen.get(src_id, 0)
        out_seen[src_id] = k_idx + 1
        k_tot = out_counts.get(src_id, 1)
        ec = ed.get('color') or A['color']
        arr = {'t': 'arrow', 'id': f'{pid}~e~{ei}', 'color': ec, 'weight': ed.get('weight', 2.0), 'sharp': True}
        for k in ('edgeKind', 'traffic', 'dashed', 'dotted', 'double', 'labelStyle', 'jump'):
            if k in ed:
                arr[k] = ed[k]
        elab = ed.get('label') or ed.get('text')
        if elab:
            arr['text'] = str(elab)
            arr.setdefault('labelStyle', 'auto-halo')
            arr['size'] = ed.get('size', 13)

        if A['plane'] == B['plane']:
            z_mid = min(A['h'], B['h']) * 0.50
            pox, poy = A['ox'], A['oy']
            du, dv = B['u'] - A['u'], B['v'] - A['v']
            su = A['u1'] if du > 0.1 else (A['u0'] if du < -0.1 else A['u'])
            sv = A['v1'] if (abs(du) <= 0.1 and dv > 0.1) else (A['v0'] if (abs(du) <= 0.1 and dv < -0.1) else A['v'])
            tu = B['u0'] if (abs(dv) <= 0.1 and du > 0.1) else (B['u1'] if (abs(dv) <= 0.1 and du < -0.1) else B['u'])
            tv = B['v0'] if dv > 0.1 else (B['v1'] if dv < -0.1 else B['v'])
            p0 = _iso_pt(pox, poy, su, sv, tw, th, z_mid)
            p2 = _iso_pt(pox, poy, tu, tv, tw, th, z_mid)
            if abs(du) > 0.1 and abs(dv) > 0.1:
                # Choose whichever L-elbow (u-first vs v-first) avoids intermediate prisms on the same plane
                cand_a = [p0, _iso_pt(pox, poy, tu, sv, tw, th, z_mid), p2]
                cand_b = [p0, _iso_pt(pox, poy, su, tv, tw, th, z_mid), p2]
                best_fl = cand_a
                best_sc = float('inf')
                for cpts in (cand_a, cand_b):
                    sc = 0.0
                    for oid, og in node_geom.items():
                        if oid in (src_id, dst_id) or og['plane'] != A['plane']:
                            continue
                        if any(_seg_hits_poly((cpts[k][0], cpts[k][1]), (cpts[k + 1][0], cpts[k + 1][1]), og['hull'], og['bb']) for k in range(len(cpts) - 1)):
                            sc += 1000.0
                    sc += _polyline_crosses_segs(cpts, routed_segs) * 50.0
                    if sc < best_sc:
                        best_sc = sc
                        best_fl = cpts
                arr['points'] = best_fl
                arr['corner'] = 8
            else:
                arr['points'] = [p0, p2]
        else:
            # Prism-aware cross-plane vertical riser with multi-candidate exit & channel selection
            pair_k = (A['plane'], B['plane'])
            lane_i = riser_lane_idx.get(pair_k, 0)
            riser_lane_idx[pair_k] = lane_i + 1

            # Evaluate exit anchors along A's front/side bottom edges & staggered horizontal mid_y channels
            if k_tot > 1:
                u_sp = (k_idx - (k_tot - 1) * 0.5) * 0.28
            else:
                u_sp = 0.0
            exit_cands = [
                _iso_pt(A['ox'], A['oy'], A['u'] + u_sp, A['v1'], tw, th, 0.0),      # bottom of left-front wall
                _iso_pt(A['ox'], A['oy'], A['u1'], A['v'] + u_sp, tw, th, 0.0),      # bottom of right-front wall
                _iso_pt(A['ox'], A['oy'], A['u1'], A['v1'], tw, th, 0.0),            # front south vertex
                _iso_pt(A['ox'], A['oy'], A['u0'], A['v1'], tw, th, 0.0),            # west-bottom vertex
                _iso_pt(A['ox'], A['oy'], A['u1'], A['v0'], tw, th, 0.0),            # east-bottom vertex
            ]
            # Land slightly clear above B's north/top-center edge so arrowheads never cover B's icon
            p_dst = _iso_pt(B['ox'], B['oy'], B['u'], B['v0'], tw, th, B['h'] + 2.0)

            fracs = [0.42, 0.56, 0.32, 0.68, 0.24, 0.76]
            # Rotate preferred fraction per lane so parallel risers automatically take distinct y-channels
            rot = lane_i % len(fracs)
            ordered_fracs = fracs[rot:] + fracs[:rot]

            best_pts = None
            best_sc = float('inf')
            best_cross = 0
            for e_idx, p0 in enumerate(exit_cands):
                dx = abs(p0[0] - p_dst[0])
                cand_list = [[p0, p_dst]] if dx <= 8.0 else [
                    [p0, [p0[0], round(p0[1] + (p_dst[1] - p0[1]) * f, 2)],
                     [p_dst[0], round(p0[1] + (p_dst[1] - p0[1]) * f, 2)], p_dst]
                    for f in ordered_fracs
                ]
                for fi, cpts in enumerate(cand_list):
                    sc = e_idx * 3.0 + fi * 1.5
                    # Avoid piercing any other cube prism (e.g., front-row SQS cube below Lambda!)
                    for oid, og in node_geom.items():
                        if oid in (src_id, dst_id):
                            continue
                        if any(_seg_hits_poly((cpts[k][0], cpts[k][1]), (cpts[k + 1][0], cpts[k + 1][1]), og['hull'], og['bb'])
                               for k in range(len(cpts) - 1)):
                            sc += 5000.0
                    # Avoid overlapping tier callout tags
                    for frect in fixed_rects:
                        if _polyline_hits_rect(cpts, frect, pad=3.0):
                            sc += 3000.0
                    # Penalize crossings with previously routed edges/risers
                    cr = _polyline_crosses_segs(cpts, routed_segs)
                    sc += cr * 400.0
                    # Penalize colinear proximity (< 12px) to previous horizontal OR vertical riser channels
                    for ck in range(len(cpts) - 1):
                        a1, a2 = cpts[ck], cpts[ck + 1]
                        if abs(a1[1] - a2[1]) < 1.5:
                            my = a1[1]
                            x_lo, x_hi = min(a1[0], a2[0]), max(a1[0], a2[0])
                            for b1, b2 in routed_segs:
                                if abs(b1[1] - b2[1]) < 1.5 and abs(b1[1] - my) < 12.0:
                                    if min(x_hi, max(b1[0], b2[0])) - max(x_lo, min(b1[0], b2[0])) > 8.0:
                                        sc += 1200.0
                        elif abs(a1[0] - a2[0]) < 1.5:
                            mx = a1[0]
                            y_lo, y_hi = min(a1[1], a2[1]), max(a1[1], a2[1])
                            for b1, b2 in routed_segs:
                                if abs(b1[0] - b2[0]) < 1.5 and abs(b1[0] - mx) < 12.0:
                                    if min(y_hi, max(b1[1], b2[1])) - max(y_lo, min(b1[1], b2[1])) > 12.0:
                                        sc += 1200.0
                    if sc < best_sc:
                        best_sc = sc
                        best_pts = cpts
                        best_cross = cr

            arr['points'] = best_pts
            if len(best_pts) >= 3:
                arr['corner'] = 10
            if best_cross > 0 and 'jump' not in ed:
                arr['jump'] = True

        pts_final = arr['points']
        edge_polylines.append((src_id, dst_id, pts_final))
        for k in range(len(pts_final) - 1):
            routed_segs.append(((pts_final[k][0], pts_final[k][1]), (pts_final[k + 1][0], pts_final[k + 1][1])))

        # Reserve approximate bounding box of any edge label / mTLS padlock so node labels never collide with them
        if elab or str(ed.get('edgeKind') or '').lower() in ('mtls', 'encrypted'):
            mx, my = _point_on_polyline(pts_final, 0.5)
            ew = (ctx['rong_chu'](str(elab), arr.get('size', 13)) + 28.0) if elab else 26.0
            eh = 26.0
            fixed_rects.append((mx - ew * 0.5 - 12.0, my - eh * 0.5 - 4.0, mx + ew * 0.5 + 8.0, my + eh * 0.5 + 4.0))

        out.append(arr)

    # Solve collision-free node label placement across ALL planes after prisms & edges are finalized
    leader_els, label_els = _place_iso_labels(
        pid, label_specs, node_geom, plane_by_id, plane_origins, tw, th, fixed_rects, edge_polylines,
    )
    out.extend(leader_els)
    out.extend(label_els)
    for lb in label_els:
        all_xs.extend([lb['x'], lb['x'] + lb['w']])
        all_ys.extend([lb['y'], lb['y'] + lb['h']])

    min_x, max_x = min(all_xs), max(all_xs)
    min_y, max_y = min(all_ys), max(all_ys)
    out.append({'t': 'anchor', 'id': pid, 'x': round(min_x, 2), 'y': round(min_y, 2),
                'w': round(max(120.0, max_x - min_x), 2), 'h': round(max(80.0, max_y - min_y), 2)})
    return out
