"""Zero-dependency Sugiyama-style layered DAG auto-layout engine for `scripts/ve.py`.

Triggered when a spec specifies `"layout": "dag-lr"` or `"layout": "dag-tb"` (or a config dict
`{"mode": "dag-lr"|"dag-tb", "rankGap": 90, "nodeGap": 44, "pad": 24, "align": "center"}`).

Pipeline:
  1. Collect layable nodes (elements with an `id`, excluding connectors, zones, overlays, and
     relative-positioned elements) and measure their full visual bounds (including below-labels,
     icons, tags, and preset defaults).
  2. Extract directed edges from `arrow`, `pair`, `fanout`, and `fanin`.
  3. Break cycles via deterministic DFS back-edge reversal strictly for topological ranking
     (actual arrow `from`/`to` directions are never altered).
  4. Partition weakly connected components, assign longest-path ranks (with source tightening),
     and insert virtual dummy nodes for multi-rank edges.
  5. Minimize edge crossings via >= 6 forward/backward barycenter sweeps + adjacent transpose swaps.
  6. Compute collision-free coordinates (`dag-lr` left->right or `dag-tb` top->bottom) with
     zone-aware extra spacing so auto-fit `frame`/`cloudzone`/`k8s`/`state` wrappers never collide.
  7. Assign clean default `fromSide`/`toSide`/`route`/`elbow` hints on forward, same-rank, and
     back-edges (routing back-edges cleanly outside intermediate ranks).
"""
from __future__ import annotations

import copy
import math
from collections import defaultdict, deque

import ve_components as VC
import ve_layout as VLAY

VALID_LAYOUT_MODES = ('manual', 'dag-lr', 'dag-tb')
VALID_LAYOUT_ALIGNS = ('center', 'start', 'end')

_NON_LAYABLE_TYPES = frozenset({
    'arrow', 'line', 'fanout', 'fanin', 'pair', 'callout',
    'frame', 'cloudzone', 'boundary', 'brace', 'legend', 'axis', 'span',
})

_CONTAINS_TYPES = frozenset({'frame', 'cloudzone', 'k8s', 'state', 'c4'})


def parse_layout_config(layout, *, layout_gap=None, layout_rank_gap=None, layout_align=None, chet=None):
    """Normalize top-level `layout` (str or dict) + optional top-level overrides into a dict or None.

    Returns None when layout is absent or `'manual'`.
    """
    if not layout or layout == 'manual':
        return None
    if isinstance(layout, str):
        mode = layout.strip().lower()
        cfg = {'mode': mode}
    elif isinstance(layout, dict):
        mode = str(layout.get('mode', 'dag-lr')).strip().lower()
        cfg = dict(layout, mode=mode)
    else:
        if chet:
            chet(f"layout must be 'manual', 'dag-lr', 'dag-tb', or an object, got {type(layout).__name__}")
        return None

    if mode == 'manual':
        return None
    if mode not in ('dag-lr', 'dag-tb'):
        if chet:
            chet(f"layout mode '{mode}' is not valid. Use: manual dag-lr dag-tb")
        return None

    rank_gap = cfg.get('rankGap', layout_rank_gap if layout_rank_gap is not None else 90)
    node_gap = cfg.get('nodeGap', layout_gap if layout_gap is not None else 44)
    pad = cfg.get('pad', 24)
    align = str(cfg.get('align', layout_align if layout_align is not None else 'center')).strip().lower()
    if align not in VALID_LAYOUT_ALIGNS:
        if chet:
            chet(f"layout align '{align}' is not valid. Use: center start end")
        align = 'center'

    return {
        'mode': mode,
        'rankGap': float(rank_gap),
        'nodeGap': float(node_gap),
        'pad': float(pad),
        'align': align,
    }


def _is_contains_container(e: dict) -> bool:
    t = e.get('t')
    if t in ('frame', 'cloudzone'):
        return True
    if t in _CONTAINS_TYPES and e.get('contains'):
        return True
    return False


def _is_layable_node(e: dict) -> bool:
    if not isinstance(e, dict):
        return False
    t = e.get('t')
    if not e.get('id'):
        return False
    if t in _NON_LAYABLE_TYPES:
        return False
    if _is_contains_container(e):
        return False
    if t in ('note', 'bubble') and e.get('to'):
        return False
    if t == 'text':
        return False
    if any(k in e for k in VLAY.REL_KEYS):
        return False
    return True


def _est_text_w(txt, sz=16):
    if not txt:
        return 0.0
    return max((sum(0.66 if ch.isupper() else 0.54 for ch in l) for l in str(txt).split('\n')), default=0.0) * sz


def _ensure_default_dims(e: dict) -> None:
    """Populate sensible default `w`/`h` on elements that omit them under auto-layout."""
    t = e.get('t')
    sz = e.get('size', 17 if t in ('box', 'ellipse', 'diamond') else 16)
    txt = e.get('text') or e.get('title') or e.get('name') or ''
    lines = max(1, str(txt).count('\n') + 1)
    tw = _est_text_w(txt, sz)

    if t == 'node' and e.get('preset'):
        _, entry = VC.resolve_preset(e['preset'])
        if entry:
            t_pre, dw, dh, def_lab, _defs, _grp = entry
            eff_txt = e.get('text', def_lab)
            etw = _est_text_w(eff_txt, e.get('size', 16))
            el = max(1, str(eff_txt).count('\n') + 1)
            below_t = t_pre in ('db', 'bucket', 'gateway', 'lb', 'rack', 'net', 'eip',
                                'repo', 'lake', 'ledger', 'cluster', 'person')
            if t_pre != 'person':
                e.setdefault('w', max(dw, round(etw + 38)) if (eff_txt and not below_t) else dw)
            e.setdefault('h', max(dh, round(el * 16 * 1.35 + 24)) if (eff_txt and not below_t) else dh)
        return

    if t == 'box':
        pad_x = 40 + (28 if (e.get('icon') or e.get('logo')) else 0)
        e.setdefault('w', max(128, round(tw + pad_x)))
        e.setdefault('h', max(56, round(lines * sz * 1.35 + 22)))
    elif t == 'ellipse':
        e.setdefault('w', max(136, round(tw * 1.44 + 34)))
        e.setdefault('h', max(64, round(lines * sz * 1.35 * 1.44 + 26)))
    elif t == 'diamond':
        e.setdefault('w', max(144, round(tw * 2.0 + 40)))
        e.setdefault('h', max(84, round(lines * sz * 1.35 * 2.0 + 30)))
    elif t == 'db':
        e.setdefault('w', 88)
        e.setdefault('h', 74)
    elif t == 'bucket':
        e.setdefault('w', 86)
        e.setdefault('h', 72)
    elif t in ('cache', 'service', 'stack', 'window', 'monitor', 'ai'):
        e.setdefault('w', max(148, round(tw + 44)))
        e.setdefault('h', max(64, round(lines * sz * 1.35 + (38 if e.get('sub') else 24))))
    elif t in ('queue', 'pipe'):
        e.setdefault('w', max(156, round(tw + 40)))
        e.setdefault('h', 48)
    elif t in ('gateway', 'lb'):
        e.setdefault('w', 88)
        e.setdefault('h', 76)
    elif t == 'cloud':
        e.setdefault('w', max(150, round(tw + 56)))
        e.setdefault('h', max(82, round(lines * sz * 1.35 + 38)))
    elif t == 'doc':
        e.setdefault('w', max(124, round(tw + 32)))
        e.setdefault('h', max(72, round(lines * sz * 1.35 + 32)))
    elif t == 'person':
        e.setdefault('h', 70)
    elif t in ('rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'bus'):
        e.setdefault('w', 96)
        e.setdefault('h', 68)
    elif t == 'entity':
        flds = e.get('fields') or []
        mw = max([_est_text_w(e.get('name', ''), 18)] + [_est_text_w(f, e.get('size', 16)) for f in flds])
        e.setdefault('w', max(160, round(mw + 34)))


def _measure_node_bounds(e: dict, bung_fn, shapes):
    """Measure `(body_box, full_box)` of node `e` placed at `(0, 0)`."""
    probe = copy.deepcopy(e)
    probe['x'] = 0
    probe['y'] = 0
    probe.pop('dx', None)
    probe.pop('dy', None)
    return VLAY._measure_expanded_bounds(probe, bung_fn, shapes)


def _extract_edges(els: list, layable_set: set[str]):
    """Extract directed edges `(u, v, spec_idx, kind)` referencing layable nodes."""
    edges = []
    for idx, e in enumerate(els):
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t in ('arrow', 'pair'):
            u, v = e.get('from'), e.get('to')
            if isinstance(u, str) and isinstance(v, str) and u != v and u in layable_set and v in layable_set:
                edges.append((u, v, idx, t))
        elif t == 'fanout':
            u = e.get('from')
            if isinstance(u, str) and u in layable_set and isinstance(e.get('to'), list):
                for item in e['to']:
                    v = item.get('id') if isinstance(item, dict) else item
                    if isinstance(v, str) and v != u and v in layable_set:
                        edges.append((u, v, idx, 'fanout'))
        elif t == 'fanin':
            v = e.get('to')
            if isinstance(v, str) and v in layable_set and isinstance(e.get('from'), list):
                for item in e['from']:
                    u = item.get('id') if isinstance(item, dict) else item
                    if isinstance(u, str) and u != v and u in layable_set:
                        edges.append((u, v, idx, 'fanin'))
    return edges


def _break_cycles_dfs(node_ids: list[str], edges: list[tuple[str, str]]):
    """Return `(dag_edges, back_edge_set)` via deterministic 3-color DFS.

    Back-edges are logically reversed for ranking only; actual spec arrow directions are never changed.
    """
    adj = defaultdict(list)
    indeg = {nid: 0 for nid in node_ids}
    for u, v in edges:
        adj[u].append(v)
        indeg[v] = indeg.get(v, 0) + 1

    color = {nid: 0 for nid in node_ids}  # 0=white, 1=gray, 2=black
    back_pairs: set[tuple[str, str]] = set()

    def dfs(u):
        color[u] = 1
        for v in adj[u]:
            if color[v] == 1:
                back_pairs.add((u, v))
            elif color[v] == 0:
                dfs(v)
        color[u] = 2

    # Start from natural sources (indegree 0) first for cleanest flow direction
    roots = [n for n in node_ids if indeg[n] == 0]
    for r in roots + node_ids:
        if color[r] == 0:
            dfs(r)

    dag_edges = []
    seen = set()
    for u, v in edges:
        if (u, v) in back_pairs:
            # Reverse purely for acyclic ranking
            if (v, u) not in seen and v != u:
                dag_edges.append((v, u))
                seen.add((v, u))
        else:
            if (u, v) not in seen:
                dag_edges.append((u, v))
                seen.add((u, v))
    return dag_edges, back_pairs


def _assign_ranks(comp_nodes: list[str], dag_edges: list[tuple[str, str]], order_idx: dict[str, int]):
    """Longest-path topological ranking + gentle source tightening to minimize edge spans."""
    out_adj = defaultdict(list)
    in_adj = defaultdict(list)
    indeg = {n: 0 for n in comp_nodes}
    comp_set = set(comp_nodes)
    for u, v in dag_edges:
        if u in comp_set and v in comp_set:
            out_adj[u].append(v)
            in_adj[v].append(u)
            indeg[v] += 1

    # Kahn topological sort (deterministic priority by original spec order)
    ready = sorted([n for n in comp_nodes if indeg[n] == 0], key=lambda x: order_idx[x])
    q = deque(ready)
    topo = []
    while q:
        u = q.popleft()
        topo.append(u)
        newly = []
        for v in out_adj[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                newly.append(v)
        if newly:
            newly.sort(key=lambda x: order_idx[x])
            q.extend(newly)
    # Safety fallback if any node remained (should never happen after cycle breaking)
    if len(topo) < len(comp_nodes):
        rem = [n for n in comp_nodes if n not in set(topo)]
        topo.extend(rem)

    rank = {n: 0 for n in comp_nodes}
    for u in topo:
        for v in out_adj[u]:
            if rank[v] < rank[u] + 1:
                rank[v] = rank[u] + 1

    # Pull pure sources forward to just before their earliest successor so spans stay compact
    for u in reversed(topo):
        if not in_adj[u] and out_adj[u]:
            min_child = min(rank[v] for v in out_adj[u])
            if min_child - 1 > rank[u]:
                rank[u] = min_child - 1

    # Normalize minimum rank to 0
    if rank:
        r0 = min(rank.values())
        if r0:
            for k in rank:
                rank[k] -= r0
    return rank


def _count_layer_crossings(layer_a: list[str], layer_b: list[str], edges_ab: list[tuple[str, str]]) -> int:
    """Count edge crossings between two adjacent layers."""
    pos_a = {n: i for i, n in enumerate(layer_a)}
    pos_b = {n: i for i, n in enumerate(layer_b)}
    pairs = [(pos_a[u], pos_b[v]) for u, v in edges_ab if u in pos_a and v in pos_b]
    crossings = 0
    m = len(pairs)
    for i in range(m):
        a1, b1 = pairs[i]
        for j in range(i + 1, m):
            a2, b2 = pairs[j]
            if (a1 < a2 and b1 > b2) or (a1 > a2 and b1 < b2):
                crossings += 1
    return crossings


def _minimize_crossings(
    comp_nodes: list[str],
    rank: dict[str, int],
    dag_edges: list[tuple[str, str]],
    order_idx: dict[str, int],
    node_zone_sig: dict[str, tuple[str, ...]],
    passes: int = 6,
) -> list[list[str]]:
    """Sugiyama barycenter crossing minimization with dummy nodes and adjacent transpose refinement."""
    max_r = max(rank.values(), default=0)
    layers: list[list[str]] = [[] for _ in range(max_r + 1)]
    for n in sorted(comp_nodes, key=lambda x: order_idx[x]):
        layers[rank[n]].append(n)

    if max_r == 0:
        return layers

    # Expand multi-rank edges through virtual dummy nodes for accurate crossing counts
    step_edges: list[list[tuple[str, str]]] = [[] for _ in range(max_r)]
    dummy_ctr = 0
    dummy_set: set[str] = set()
    ext_order = dict(order_idx)
    base_ord = len(order_idx) + 1

    for u, v in dag_edges:
        if u not in rank or v not in rank:
            continue
        ru, rv = rank[u], rank[v]
        if rv == ru + 1:
            step_edges[ru].append((u, v))
        elif rv > ru + 1:
            prev = u
            for r in range(ru + 1, rv):
                d_id = f'__dum_{dummy_ctr}'
                dummy_ctr += 1
                dummy_set.add(d_id)
                layers[r].append(d_id)
                ext_order[d_id] = base_ord + dummy_ctr
                step_edges[r - 1].append((prev, d_id))
                prev = d_id
            step_edges[rv - 1].append((prev, v))

    # Build neighbor lookups per layer gap
    in_nbrs: list[dict[str, list[str]]] = [defaultdict(list) for _ in range(max_r + 1)]
    out_nbrs: list[dict[str, list[str]]] = [defaultdict(list) for _ in range(max_r + 1)]
    for r in range(max_r):
        for u, v in step_edges[r]:
            out_nbrs[r][u].append(v)
            in_nbrs[r + 1][v].append(u)

    def _total_crossings(lays):
        return sum(_count_layer_crossings(lays[r], lays[r + 1], step_edges[r]) for r in range(max_r))

    def _bary_sort(r: int, neighbor_layer: list[str], nbr_map: dict[str, list[str]]):
        pos_nbr = {n: i for i, n in enumerate(neighbor_layer)}
        cur_pos = {n: i for i, n in enumerate(layers[r])}
        scored = []
        for n in layers[r]:
            nbrs = [pos_nbr[x] for x in nbr_map.get(n, ()) if x in pos_nbr]
            bary = (sum(nbrs) / len(nbrs)) if nbrs else float(cur_pos[n])
            scored.append((bary, node_zone_sig.get(n, ()), ext_order.get(n, 0), n))
        scored.sort(key=lambda it: (it[0], it[1], it[2]))
        layers[r] = [it[3] for it in scored]

    def _transpose_layer(r: int):
        lay = layers[r]
        if len(lay) < 2:
            return
        improved = True
        while improved:
            improved = False
            for i in range(len(lay) - 1):
                before = 0
                if r > 0:
                    before += _count_layer_crossings(layers[r - 1], lay, step_edges[r - 1])
                if r < max_r:
                    before += _count_layer_crossings(lay, layers[r + 1], step_edges[r])
                lay[i], lay[i + 1] = lay[i + 1], lay[i]
                after = 0
                if r > 0:
                    after += _count_layer_crossings(layers[r - 1], lay, step_edges[r - 1])
                if r < max_r:
                    after += _count_layer_crossings(lay, layers[r + 1], step_edges[r])
                if after < before:
                    improved = True
                else:
                    lay[i], lay[i + 1] = lay[i + 1], lay[i]

    best_layers = [list(l) for l in layers]
    best_x = _total_crossings(layers)

    for _ in range(max(4, passes)):
        # Forward sweep (top/left -> bottom/right)
        for r in range(1, max_r + 1):
            _bary_sort(r, layers[r - 1], in_nbrs[r])
            _transpose_layer(r)
        cx = _total_crossings(layers)
        if cx < best_x:
            best_x = cx
            best_layers = [list(l) for l in layers]
        # Backward sweep (bottom/right -> top/left)
        for r in range(max_r - 1, -1, -1):
            _bary_sort(r, layers[r + 1], out_nbrs[r])
            _transpose_layer(r)
        cx = _total_crossings(layers)
        if cx < best_x:
            best_x = cx
            best_layers = [list(l) for l in layers]
        if best_x == 0:
            break

    # Strip virtual dummy nodes
    return [[n for n in lay if n not in dummy_set] for lay in best_layers]


def _collect_zone_membership(els: list) -> tuple[dict[str, tuple[str, ...]], dict[str, set[str]]]:
    """Map each node id to the sorted tuple of auto-fit container ids wrapping it."""
    node_zones: dict[str, list[str]] = defaultdict(list)
    zone_kids: dict[str, set[str]] = {}
    for idx, e in enumerate(els):
        if isinstance(e, dict) and _is_contains_container(e) and isinstance(e.get('contains'), list):
            zid = e.get('id') or f'__zone_{idx}'
            kids = [k for k in e['contains'] if isinstance(k, str)]
            zone_kids[zid] = set(kids)
            for k in kids:
                node_zones[k].append(zid)

    # Propagate nested zones (e.g. VPC contains AZ which contains nodes)
    changed = True
    while changed:
        changed = False
        for zid, kids in list(zone_kids.items()):
            extra = set()
            for k in kids:
                if k in zone_kids:
                    extra |= zone_kids[k]
            if extra - kids:
                zone_kids[zid] |= extra
                for nk in extra - kids:
                    if zid not in node_zones[nk]:
                        node_zones[nk].append(zid)
                changed = True

    sig = {k: tuple(sorted(v)) for k, v in node_zones.items()}
    return sig, zone_kids


def _connected_components(node_ids: list[str], edges: list[tuple[str, str]], zone_kids: dict[str, set[str]]):
    """Split nodes into weakly connected components (keeping nodes in the same leaf zone connected)."""
    undir = defaultdict(set)
    for u, v in edges:
        undir[u].add(v)
        undir[v].add(u)
    # Nodes sharing a direct `contains` zone stay together in the same layout component
    node_set = set(node_ids)
    for kids in zone_kids.values():
        direct = [k for k in node_ids if k in kids and k in node_set]
        for i in range(len(direct) - 1):
            undir[direct[i]].add(direct[i + 1])
            undir[direct[i + 1]].add(direct[i])

    visited = set()
    comps = []
    for n in node_ids:
        if n in visited:
            continue
        comp = []
        q = deque([n])
        visited.add(n)
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nb in undir[cur]:
                if nb not in visited:
                    visited.add(nb)
                    q.append(nb)
        comps.append(comp)
    return comps


def apply_dag_layout(spec_els: list, layout_cfg: dict, bung_fn, shapes, chet):
    """Apply Sugiyama DAG auto-layout to `spec_els` and return a new list with concrete coordinates."""
    if not layout_cfg or not spec_els:
        return spec_els

    out = [copy.deepcopy(e) if isinstance(e, dict) else e for e in spec_els]
    mode = layout_cfg['mode']  # 'dag-lr' | 'dag-tb'
    rank_gap = layout_cfg['rankGap']
    node_gap = layout_cfg['nodeGap']
    pad = layout_cfg['pad']
    align = layout_cfg['align']
    is_lr = (mode == 'dag-lr')

    # 1. Identify layable nodes & ensure default dimensions
    node_map: dict[str, dict] = {}
    node_ids: list[str] = []
    pinned_ids: set[str] = set()
    for e in out:
        if _is_layable_node(e):
            nid = e['id']
            if nid in node_map:
                continue
            _ensure_default_dims(e)
            node_map[nid] = e
            node_ids.append(nid)
            if 'x' in e and 'y' in e:
                pinned_ids.add(nid)

    if not node_ids:
        return out

    order_idx = {nid: i for i, nid in enumerate(node_ids)}
    node_zone_sig, zone_kids = _collect_zone_membership(out)
    layable_set = set(node_ids)

    # 2. Measure every node's (body, full) geometry at (0, 0)
    geom: dict[str, dict] = {}
    for nid in node_ids:
        body, full = _measure_node_bounds(node_map[nid], bung_fn, shapes)
        fw = max(full[2] - full[0], body[2], 16.0)
        fh = max(full[3] - full[1], body[3], 16.0)
        geom[nid] = {
            'body': body,
            'full': full,
            'fw': fw,
            'fh': fh,
            'left_over': -full[0],
            'top_over': -full[1],
        }

    # 3. Extract directed edges & break cycles for ranking only
    raw_edges = _extract_edges(out, layable_set)
    edge_pairs = [(u, v) for u, v, _, _ in raw_edges]
    dag_edges, back_pairs = _break_cycles_dfs(node_ids, edge_pairs)

    def _place_overlays(placed_boxes: dict[str, tuple[float, float, float, float]], back_lanes: int = 0) -> None:
        if not placed_boxes:
            return
        min_x = min(b[0] for b in placed_boxes.values())
        max_y = max(b[3] for b in placed_boxes.values())
        has_zones = any(isinstance(e, dict) and _is_contains_container(e) and e.get('contains') for e in out)
        extra_zone_pad = 48.0 if has_zones else 0.0
        extra_back_pad = (64.0 + max(0, back_lanes - 1) * 26.0) if (back_lanes and is_lr) else 0.0
        overlay_y = round(max_y + 44.0 + extra_zone_pad + extra_back_pad, 2)
        for e in out:
            if not isinstance(e, dict):
                continue
            if e.get('t') == 'legend' and 'x' not in e and 'y' not in e and not any(k in e for k in VLAY.REL_KEYS):
                e['x'] = round(min_x, 2)
                e['y'] = overlay_y
                e.setdefault('dir', 'x')
                overlay_y += 64.0

    # 4. Partition weakly connected components
    # Special case: if there are NO edges at all, lay nodes out cleanly in a single row (dag-lr) or column (dag-tb)
    if not edge_pairs:
        cursor = pad
        max_cross = max((geom[n]['fh'] if is_lr else geom[n]['fw']) for n in node_ids)
        global_rank: dict[str, int] = {}
        placed_full: dict[str, tuple[float, float, float, float]] = {}
        for i, nid in enumerate(node_ids):
            g = geom[nid]
            global_rank[nid] = i
            if nid in pinned_ids:
                px, py = float(node_map[nid]['x']), float(node_map[nid]['y'])
                placed_full[nid] = (px - g['left_over'], py - g['top_over'],
                                    px - g['left_over'] + g['fw'], py - g['top_over'] + g['fh'])
                continue
            if is_lr:
                fx = cursor
                fy = pad + ((max_cross - g['fh']) / 2 if align == 'center' else (max_cross - g['fh'] if align == 'end' else 0))
                cursor += g['fw'] + rank_gap
            else:
                fx = pad + ((max_cross - g['fw']) / 2 if align == 'center' else (max_cross - g['fw'] if align == 'end' else 0))
                fy = cursor
                cursor += g['fh'] + rank_gap
            dx_nudge = float(node_map[nid].get('dx', 0))
            dy_nudge = float(node_map[nid].get('dy', 0))
            nx = fx + g['left_over'] + dx_nudge
            ny = fy + g['top_over'] + dy_nudge
            node_map[nid]['x'] = round(nx, 2)
            node_map[nid]['y'] = round(ny, 2)
            if node_map[nid].get('t') != 'group':
                node_map[nid].pop('dx', None)
                node_map[nid].pop('dy', None)
            placed_full[nid] = (fx + dx_nudge, fy + dy_nudge,
                                fx + dx_nudge + g['fw'], fy + dy_nudge + g['fh'])
        _place_overlays(placed_full, back_lanes=0)
        return out

    comps = _connected_components(node_ids, edge_pairs, zone_kids)

    # 5. Lay out each component with Sugiyama & stack components cleanly along the cross-axis
    global_rank: dict[str, int] = {}
    global_layer_pos: dict[str, int] = {}
    placed_full: dict[str, tuple[float, float, float, float]] = {}

    comp_cross_offset = pad
    comp_gap = max(node_gap + 44.0, 88.0)

    def _zone_boundary_extra(sig_a: tuple[str, ...], sig_b: tuple[str, ...]) -> float:
        if sig_a == sig_b:
            return 0.0
        # Count distinct zone walls crossed between two adjacent nodes/ranks
        diff = len(set(sig_a) ^ set(sig_b))
        return min(76.0, 32.0 + 18.0 * max(0, diff - 1))

    for comp in comps:
        comp_set = set(comp)
        comp_dag = [(u, v) for u, v in dag_edges if u in comp_set and v in comp_set]
        c_rank = _assign_ranks(comp, comp_dag, order_idx)
        layers = _minimize_crossings(comp, c_rank, comp_dag, order_idx, node_zone_sig, passes=6)
        for r, lay in enumerate(layers):
            for pos_i, nid in enumerate(lay):
                global_rank[nid] = r
                global_layer_pos[nid] = pos_i

        # Compute per-rank primary thickness & cross span
        n_ranks = len(layers)
        rank_primary = []
        rank_cross_spans = []
        rank_inner_gaps: list[list[float]] = []

        for r, lay in enumerate(layers):
            if not lay:
                rank_primary.append(0.0)
                rank_cross_spans.append(0.0)
                rank_inner_gaps.append([])
                continue
            rp = max((geom[n]['fw'] if is_lr else geom[n]['fh']) for n in lay)
            rank_primary.append(rp)
            gaps_r = []
            tot_c = 0.0
            for i, nid in enumerate(lay):
                tot_c += geom[nid]['fh'] if is_lr else geom[nid]['fw']
                if i < len(lay) - 1:
                    extra_z = _zone_boundary_extra(node_zone_sig.get(nid, ()), node_zone_sig.get(lay[i + 1], ()))
                    g_val = node_gap + extra_z
                    gaps_r.append(g_val)
                    tot_c += g_val
            rank_cross_spans.append(tot_c)
            rank_inner_gaps.append(gaps_r)

        max_cross_span = max(rank_cross_spans, default=0.0)

        # Primary axis rank start positions (with gentle extra gap when a zone starts/ends across ranks)
        rank_pos = [pad]
        for r in range(1, n_ranks):
            prev_zones = {z for n in layers[r - 1] for z in node_zone_sig.get(n, ())}
            cur_zones = {z for n in layers[r] for z in node_zone_sig.get(n, ())}
            extra_rg = 26.0 if (prev_zones != cur_zones and (prev_zones or cur_zones)) else 0.0
            # In dag-tb, a newly opening zone needs header clearance above its top rank
            if not is_lr and (cur_zones - prev_zones):
                extra_rg += 24.0
            rank_pos.append(rank_pos[-1] + rank_primary[r - 1] + rank_gap + extra_rg)

        # Place every node in this component
        comp_max_cross = comp_cross_offset
        for r, lay in enumerate(layers):
            span = rank_cross_spans[r]
            if align == 'start':
                c_cursor = comp_cross_offset
            elif align == 'end':
                c_cursor = comp_cross_offset + (max_cross_span - span)
            else:
                c_cursor = comp_cross_offset + (max_cross_span - span) / 2.0

            for i, nid in enumerate(lay):
                g = geom[nid]
                if nid in pinned_ids:
                    px, py = float(node_map[nid]['x']), float(node_map[nid]['y'])
                    full_box = (px - g['left_over'], py - g['top_over'],
                                px - g['left_over'] + g['fw'], py - g['top_over'] + g['fh'])
                    placed_full[nid] = full_box
                    comp_max_cross = max(comp_max_cross, full_box[3] if is_lr else full_box[2])
                else:
                    if is_lr:
                        fx = rank_pos[r] + (rank_primary[r] - g['fw']) / 2.0
                        fy = c_cursor
                    else:
                        fx = c_cursor
                        fy = rank_pos[r] + (rank_primary[r] - g['fh']) / 2.0
                    dx_nudge = float(node_map[nid].get('dx', 0))
                    dy_nudge = float(node_map[nid].get('dy', 0))
                    nx = fx + g['left_over'] + dx_nudge
                    ny = fy + g['top_over'] + dy_nudge
                    node_map[nid]['x'] = round(nx, 2)
                    node_map[nid]['y'] = round(ny, 2)
                    if node_map[nid].get('t') != 'group':
                        node_map[nid].pop('dx', None)
                        node_map[nid].pop('dy', None)
                    placed_full[nid] = (fx + dx_nudge, fy + dy_nudge,
                                        fx + dx_nudge + g['fw'], fy + dy_nudge + g['fh'])
                    comp_max_cross = max(comp_max_cross, (fy + dy_nudge + g['fh']) if is_lr else (fx + dx_nudge + g['fw']))

                c_cursor += (g['fh'] if is_lr else g['fw']) + (rank_inner_gaps[r][i] if i < len(lay) - 1 else 0.0)

        comp_cross_offset = max(comp_max_cross, comp_cross_offset + max_cross_span) + comp_gap

    # 6. Assign clean default routing hints (`fromSide`, `toSide`, `route`, `elbow`) on auto-laid-out edges
    # Precompute diagram extents to route back-edges cleanly outside intermediate ranks
    all_min_x = min(b[0] for b in placed_full.values())
    all_min_y = min(b[1] for b in placed_full.values())
    all_max_x = max(b[2] for b in placed_full.values())
    all_max_y = max(b[3] for b in placed_full.values())

    back_edge_lane = 0
    for e in out:
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t in ('arrow', 'pair'):
            u, v = e.get('from'), e.get('to')
            if u not in global_rank or v not in global_rank or u == v:
                continue
            ru, rv = global_rank[u], global_rank[v]
            bu, bv = placed_full[u], placed_full[v]
            ucx, ucy = (bu[0] + bu[2]) / 2.0, (bu[1] + bu[3]) / 2.0
            vcx, vcy = (bv[0] + bv[2]) / 2.0, (bv[1] + bv[3]) / 2.0
            has_user_route = any(k in e for k in ('route', 'bend', 'fromSide', 'toSide'))

            if rv > ru:
                # Forward edge
                if is_lr:
                    e.setdefault('fromSide', 'right')
                    e.setdefault('toSide', 'left')
                    if not has_user_route:
                        if rv - ru > 1:
                            e['route'] = 'auto'
                            e.setdefault('elbow', True)
                        elif abs(vcy - ucy) > 10:
                            e['route'] = 'hvh'
                            e.setdefault('elbow', True)
                else:
                    e.setdefault('fromSide', 'bottom')
                    e.setdefault('toSide', 'top')
                    if not has_user_route:
                        if rv - ru > 1:
                            e['route'] = 'auto'
                            e.setdefault('elbow', True)
                        elif abs(vcx - ucx) > 10:
                            e['route'] = 'vhv'
                            e.setdefault('elbow', True)
            elif rv == ru:
                # Same-rank edge
                if not has_user_route:
                    if is_lr:
                        if vcy >= ucy:
                            e['fromSide'], e['toSide'] = 'bottom', 'top'
                        else:
                            e['fromSide'], e['toSide'] = 'top', 'bottom'
                    else:
                        if vcx >= ucx:
                            e['fromSide'], e['toSide'] = 'right', 'left'
                        else:
                            e['fromSide'], e['toSide'] = 'left', 'right'
                    if abs(global_layer_pos.get(u, 0) - global_layer_pos.get(v, 0)) > 1:
                        e['route'] = 'auto'
                        e.setdefault('elbow', True)
            else:
                # Back-edge (cycle return edge: rv < ru) — route cleanly outside intermediate nodes!
                if not has_user_route:
                    lo_r, hi_r = rv, ru
                    inter_boxes = [placed_full[n] for n, rk in global_rank.items() if lo_r <= rk <= hi_r]
                    lane_off = back_edge_lane * 26.0
                    back_edge_lane += 1
                    if is_lr:
                        body_u = geom[u]['body']
                        body_v = geom[v]['body']
                        ub_top = float(node_map[u]['y']) + body_u[1]
                        ub_bot = ub_top + body_u[3]
                        vb_top = float(node_map[v]['y']) + body_v[1]
                        vb_bot = vb_top + body_v[3]
                        has_below_lab = (bu[3] - ub_bot > 8.0) or (bv[3] - vb_bot > 8.0)
                        mid_y = (all_min_y + all_max_y) / 2.0
                        go_top = has_below_lab or (ucy < mid_y - 20 and vcy < mid_y - 20)
                        if go_top:
                            top_lim = min(b[1] for b in inter_boxes)
                            clr = max(44.0, min(ub_top, vb_top) - top_lim + 44.0 + lane_off)
                            e['fromSide'] = 'top'
                            e['toSide'] = 'top'
                            e['route'] = 'u-top'
                            e['clearance'] = round(clr, 1)
                        else:
                            bot_lim = max(b[3] for b in inter_boxes)
                            clr = max(44.0, bot_lim - max(ub_bot, vb_bot) + 44.0 + lane_off)
                            e['fromSide'] = 'bottom'
                            e['toSide'] = 'bottom'
                            e['route'] = 'u-bottom'
                            e['clearance'] = round(clr, 1)
                    else:
                        body_u = geom[u]['body']
                        body_v = geom[v]['body']
                        ub_right = float(node_map[u]['x']) + body_u[0] + body_u[2]
                        vb_right = float(node_map[v]['x']) + body_v[0] + body_v[2]
                        right_lim = max(b[2] for b in inter_boxes)
                        clr = max(44.0, right_lim - max(ub_right, vb_right) + 46.0 + lane_off)
                        e['fromSide'] = 'right'
                        e['toSide'] = 'right'
                        e['route'] = 'u-right'
                        e['clearance'] = round(clr, 1)
                    e.setdefault('elbow', True)
        elif t == 'fanout':
            u = e.get('from')
            if u in global_rank:
                e.setdefault('dir', 'right' if is_lr else 'down')
                e.setdefault('elbow', True)
        elif t == 'fanin':
            v = e.get('to')
            if v in global_rank:
                # For fanin, `dir` is flow direction (peers -> hub), matching `_expand_bus`
                e.setdefault('dir', 'right' if is_lr else 'down')
                e.setdefault('elbow', True)

    # 7. Auto-place unpositioned standalone overlays (e.g. `legend` without x/y) cleanly below the DAG
    _place_overlays(placed_full, back_lanes=back_edge_lane)

    return out
