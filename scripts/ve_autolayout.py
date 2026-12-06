"""Zero-dependency Sugiyama-style layered DAG auto-layout engine for `scripts/ve.py`.

Triggered when a spec specifies `"layout": "dag-lr"`, `"layout": "dag-tb"`, or
`"layout": "dag-auto"` (or a config dict
`{"mode": "dag-lr"|"dag-tb"|"dag-auto", "rankGap": 90, "nodeGap": 44, "pad": 24, "align": "center", "labelAwareGap": true}`).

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
  6. For `"dag-auto"`, simulate both `dag-lr` and `dag-tb` (plus 2+ row serpentine folding for
     ultra-long pure chains that overflow both width and height) against the target column budget
     to maximize readability scale while keeping smallest text >= 8.5px.
  7. Compute collision-free coordinates with label-aware per-boundary inter-layer gaps and
     zone-aware extra spacing so auto-fit `frame`/`cloudzone`/`k8s`/`state` wrappers never collide.
  8. Assign clean default `fromSide`/`toSide`/`route`/`elbow` hints on forward, same-rank, and
     back-edges (routing back-edges cleanly outside intermediate ranks).
"""
from __future__ import annotations

import copy
import math
import sys
from collections import defaultdict, deque

import ve_components as VC
import ve_layout as VLAY

VALID_LAYOUT_MODES = ('manual', 'dag-lr', 'dag-tb', 'dag-auto')
VALID_LAYOUT_ALIGNS = ('center', 'start', 'end')

_TARGET_BUDGETS: dict[str, dict[str, float]] = {
    'article': {'col': 666.0,  'max_w': 888.0,  'max_h': 900.0},
    'blog':    {'col': 666.0,  'max_w': 888.0,  'max_h': 900.0},
    'paper':   {'col': 540.0,  'max_w': 780.0,  'max_h': 840.0},
    'docs':    {'col': 1040.0, 'max_w': 1280.0, 'max_h': 960.0},
    'slide':   {'col': 1180.0, 'max_w': 1280.0, 'max_h': 680.0},
    'wide':    {'col': 1200.0, 'max_w': 1440.0, 'max_h': 960.0},
}
_EXPORT_PAD_TOTAL = 32.0        # Excalidraw exportPadding: 16 on each side
_MAX_LABEL_RANK_GAP = 240.0     # Cap label-driven rank gap so absurd labels don't explode canvas
_MIN_LABELED_TB_GAP = 68.0      # Minimum vertical rank gap when edges between tiers carry labels
_AUTO_TB_DEFAULT_RANK_GAP = 72.0
_READABLE_FONT_HARD = 8.0       # Hard readability floor (ve_core.CHU_MIN)
_READABLE_FONT_PREF = 8.5       # Preferred smallest rendered text floor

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
            chet(f"layout must be 'manual', 'dag-lr', 'dag-tb', 'dag-auto', or an object, got {type(layout).__name__}")
        return None

    if mode == 'manual':
        return None
    if mode not in ('dag-lr', 'dag-tb', 'dag-auto'):
        if chet:
            chet(f"layout mode '{mode}' is not valid. Use: manual dag-lr dag-tb dag-auto")
        return None

    rank_gap_explicit = (cfg.get('rankGap') is not None) or (layout_rank_gap is not None)
    rank_gap_raw = cfg.get('rankGap') if cfg.get('rankGap') is not None else (
        layout_rank_gap if layout_rank_gap is not None else 90
    )
    node_gap_raw = cfg.get('nodeGap') if cfg.get('nodeGap') is not None else (
        layout_gap if layout_gap is not None else 44
    )
    pad_raw = cfg.get('pad') if cfg.get('pad') is not None else 24

    def _validate_gap_num(raw_v, field_name: str) -> float:
        if isinstance(raw_v, bool):
            msg = f"layout {field_name} must be a finite number >= 0, got {raw_v!r}"
            if chet:
                chet(msg)
            raise ValueError(msg)
        try:
            fval = float(raw_v)
        except (TypeError, ValueError) as exc:
            msg = f"layout {field_name} must be a finite number >= 0, got {raw_v!r}"
            if chet:
                chet(msg)
            raise ValueError(msg) from exc
        if not (math.isfinite(fval) and fval >= 0.0):
            msg = f"layout {field_name} must be a finite number >= 0, got {raw_v!r}"
            if chet:
                chet(msg)
            raise ValueError(msg)
        return fval

    rank_gap = _validate_gap_num(rank_gap_raw, 'rankGap')
    node_gap = _validate_gap_num(node_gap_raw, 'nodeGap')
    pad = _validate_gap_num(pad_raw, 'pad')

    align = str(cfg.get('align') if cfg.get('align') is not None else (
        layout_align if layout_align is not None else 'center'
    )).strip().lower()
    if align not in VALID_LAYOUT_ALIGNS:
        if chet:
            chet(f"layout align '{align}' is not valid. Use: center start end")
        align = 'center'

    label_aware = cfg.get('labelAwareGap')
    if label_aware is not None:
        label_aware = bool(label_aware)

    return {
        'mode': mode,
        'rankGap': rank_gap,
        'nodeGap': node_gap,
        'pad': pad,
        'align': align,
        'rankGapExplicit': rank_gap_explicit,
        'labelAwareGap': label_aware,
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
            t_pre, dw, dh, def_lab, defs, _grp = entry
            eff_sz = e.get('size', 16)
            eff_txt = e.get('text', def_lab)
            eff_sub = e.get('sub')
            etw = _est_text_w(eff_txt, eff_sz)
            sub_sz = max(13, eff_sz - 3)
            sub_tw = _est_text_w(eff_sub, sub_sz) if eff_sub else 0.0
            max_tw = max(etw, sub_tw)
            el = max(1, str(eff_txt).count('\n') + 1)
            sub_lines = (str(eff_sub).count('\n') + 1) if eff_sub else 0
            eff_kind = e.get('kind', defs.get('kind'))
            lp = e.get('labelPos')
            if lp == 'inside':
                below_t = False
            elif lp == 'below':
                below_t = True
            elif t_pre == 'gateway':
                below_t = eff_kind != 'gateway'
            elif t_pre == 'bus':
                below_t = eff_kind in ('socket', 'ipc')
            else:
                below_t = t_pre in ('db', 'bucket', 'lb', 'rack', 'net', 'eip',
                                    'repo', 'lake', 'ledger', 'cluster', 'person')
            if t_pre != 'person':
                e.setdefault('w', max(dw, round(max_tw + 38)) if ((eff_txt or eff_sub) and not below_t) else dw)
            txt_h = el * eff_sz * 1.35 + (sub_lines * sub_sz * 1.35 + 8 if eff_sub else 0)
            extra_h = 30 if (t_pre == 'gateway' and eff_kind == 'gateway') else 24
            e.setdefault('h', max(dh, round(txt_h + extra_h)) if ((eff_txt or eff_sub) and not below_t) else dh)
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
    if probe.get('t') == 'group':
        probe['dx'] = 0
        probe['dy'] = 0
        probe.pop('x', None)
        probe.pop('y', None)
    else:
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


def _resolve_target_budget(*, col=None, target=None, spec=None, layout_cfg=None) -> tuple[float, float, float, str]:
    """Resolve `(eff_col, eff_max_w, eff_max_h, eff_target)` from explicit args, spec, or active RenderContext."""
    spec_d = spec if isinstance(spec, dict) else {}
    lcfg_d = layout_cfg if isinstance(layout_cfg, dict) else {}

    active = None
    vc_mod = sys.modules.get('ve_core')
    if vc_mod is not None and hasattr(vc_mod, '_ACTIVE_CTX'):
        try:
            active = vc_mod._ACTIVE_CTX.get()
        except Exception:
            active = None

    raw_target = (
        target
        or lcfg_d.get('target')
        or spec_d.get('target')
        or (getattr(active, 'target', None) if active is not None else None)
        or 'article'
    )
    eff_target = str(raw_target).strip().lower()
    base = _TARGET_BUDGETS.get(eff_target, _TARGET_BUDGETS['article'])

    explicit_col = col
    if explicit_col is None:
        explicit_col = lcfg_d.get('col')
    if explicit_col is None:
        explicit_col = spec_d.get('col')

    if explicit_col is not None:
        eff_col = max(240.0, float(explicit_col))
        # When caller overrides col explicitly, scale readable width budget proportionally
        eff_max_w = max(eff_col * 1.25, round(eff_col / 0.75, 1))
        if eff_target in _TARGET_BUDGETS and eff_col >= base['col']:
            eff_max_w = max(eff_max_w, base['max_w'])
        eff_max_h = base['max_h']
    elif active is not None and target is None and 'target' not in spec_d and 'target' not in lcfg_d:
        eff_col = max(240.0, float(getattr(active, 'cot', None) or base['col']))
        ctx_max_w = float(getattr(active, 'max_w', None) or base['max_w'])
        ctx_max_h = float(getattr(active, 'max_h', None) or base['max_h'])
        # If CLI `--col N` overrode active.cot away from target's default col, adjust max_w accordingly
        if abs(eff_col - base['col']) > 1.0:
            eff_max_w = round(eff_col / 0.75, 1)
        else:
            eff_max_w = ctx_max_w
        eff_max_h = ctx_max_h
    else:
        eff_col = base['col']
        eff_max_w = base['max_w']
        eff_max_h = base['max_h']

    return eff_col, eff_max_w, eff_max_h, eff_target


def _estimate_min_font_size(els: list) -> float:
    """Estimate the smallest rendered text fontSize (in scene units) across all spec elements."""
    min_fs = 20.0
    found = False
    for e in els or ():
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t == 'k8s':
            min_fs = min(min_fs, 13.0)
            found = True
        elif t == 'cloudzone' or (t == 'frame' and e.get('zone') in VLAY.CLOUD_ZONE_META):
            min_fs = min(min_fs, 13.0)
            found = True
        elif t == 'c4':
            fs = float(e.get('size', 17))
            min_fs = min(min_fs, max(13.0, fs - 3.0))
            found = True
        elif t == 'arrow':
            if e.get('text'):
                min_fs = min(min_fs, float(e.get('size', 16)))
                found = True
            if e.get('pill') or e.get('protocol'):
                min_fs = min(min_fs, float(e.get('pillSize', 13)))
                found = True
        elif t == 'pair':
            if e.get('req') or e.get('res'):
                min_fs = min(min_fs, float(e.get('size', 15)))
                found = True
        elif t in ('box', 'ellipse', 'diamond', 'service', 'cache', 'queue', 'pipe', 'cloud',
                   'doc', 'card', 'entity', 'uml', 'state', 'node', 'window', 'monitor', 'ai'):
            if e.get('text') or e.get('title') or e.get('name'):
                default_sz = 17.0 if t in ('box', 'ellipse', 'diamond') else 16.0
                min_fs = min(min_fs, float(e.get('size', default_sz)))
                found = True
        if e.get('sub'):
            min_fs = min(min_fs, 13.0)
            found = True
        if e.get('tag') or e.get('tags'):
            min_fs = min(min_fs, 12.5)
            found = True
    return max(10.0, min(20.0, min_fs if found else 16.0))


def _est_edge_label_dims(txt: str, sz: float = 16.0, *, is_pill: bool = False) -> tuple[float, float]:
    """Estimate rendered `(width, height)` of an edge label (conservative across Nunito & _synth_conv)."""
    if not txt:
        return 0.0, 0.0
    lines = str(txt).split('\n')
    max_len = max((len(l) for l in lines), default=0)
    # Match both ~7.4px/char at 14px and proportional Nunito glyph width (~0.56*sz)
    w_est = max(_est_text_w(txt, sz), max_len * max(7.4, sz * 0.56))
    if is_pill:
        w_est += 18.0
    h_est = len(lines) * sz * 1.35 + (8.0 if is_pill else 0.0)
    return w_est, h_est


def _extract_labeled_edges(els: list, layable_set: set[str]) -> list[tuple[str, str, str, float, bool, bool]]:
    """Extract `(u, v, text, font_size, is_bidirectional, is_pill)` for every labeled connector."""
    labeled: list[tuple[str, str, str, float, bool, bool]] = []
    for e in els or ():
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t == 'arrow':
            u, v = e.get('from'), e.get('to')
            if not (isinstance(u, str) and isinstance(v, str) and u != v and u in layable_set and v in layable_set):
                continue
            txt = e.get('text')
            if txt:
                labeled.append((u, v, str(txt), float(e.get('size', 16)), False, e.get('labelStyle') == 'pill'))
            pill = e.get('pill') or e.get('protocol')
            if pill:
                labeled.append((u, v, str(pill), float(e.get('pillSize', 13)), False, True))
        elif t == 'pair':
            u, v = e.get('from'), e.get('to')
            if not (isinstance(u, str) and isinstance(v, str) and u != v and u in layable_set and v in layable_set):
                continue
            sz = float(e.get('size', 15))
            for k in ('req', 'res'):
                if e.get(k):
                    labeled.append((u, v, str(e[k]), sz, True, False))
            for k in ('reqPill', 'resPill'):
                if e.get(k):
                    labeled.append((u, v, str(e[k]), float(e.get('pillSize', 13)), True, True))
        elif t == 'fanout':
            u = e.get('from')
            if isinstance(u, str) and u in layable_set and isinstance(e.get('to'), list):
                top_txt = e.get('text')
                sz = float(e.get('size', 16))
                for item in e['to']:
                    v = item.get('id') if isinstance(item, dict) else item
                    it_txt = (item.get('text') if isinstance(item, dict) else None) or top_txt
                    if isinstance(v, str) and v != u and v in layable_set and it_txt:
                        labeled.append((u, v, str(it_txt), sz, False, False))
        elif t == 'fanin':
            v = e.get('to')
            if isinstance(v, str) and v in layable_set and isinstance(e.get('from'), list):
                top_txt = e.get('text')
                sz = float(e.get('size', 16))
                for item in e['from']:
                    u = item.get('id') if isinstance(item, dict) else item
                    it_txt = (item.get('text') if isinstance(item, dict) else None) or top_txt
                    if isinstance(u, str) and u != v and u in layable_set and it_txt:
                        labeled.append((u, v, str(it_txt), sz, False, False))
    return labeled


def _compute_boundary_rank_gaps(
    labeled_edges: list[tuple[str, str, str, float, bool, bool]],
    c_rank: dict[str, int],
    n_ranks: int,
    base_rank_gap: float,
    *,
    is_lr: bool,
    enabled: bool,
) -> list[float]:
    """Compute per-boundary inter-layer rank gaps `[gap_0, ..., gap_{n_ranks-2}]`."""
    if n_ranks <= 1:
        return []
    gaps = [float(base_rank_gap)] * (n_ranks - 1)
    if not enabled or not labeled_edges:
        return gaps

    for u, v, txt, sz, is_bidir, is_pill in labeled_edges:
        if u not in c_rank or v not in c_rank:
            continue
        ru, rv = c_rank[u], c_rank[v]
        if rv == ru + 1:
            b_idx = ru
        elif is_bidir and ru == rv + 1:
            b_idx = rv
        else:
            continue
        lw, lh = _est_edge_label_dims(txt, sz, is_pill=is_pill)
        if is_lr:
            # 12px end-retraction (6px each side) + 44px arrowhead clearance (>= 42px required by ve_lint)
            needed = lw + 56.0
            gaps[b_idx] = max(gaps[b_idx], min(needed, _MAX_LABEL_RANK_GAP))
        else:
            # Vertical arrow: label height + 56px end-retraction & arrowhead clearance, >= 68px when labeled
            needed = max(_MIN_LABELED_TB_GAP, lh + 56.0)
            gaps[b_idx] = max(gaps[b_idx], min(needed, _MAX_LABEL_RANK_GAP))
    return gaps


def _estimate_canvas_bounds_with_zones(
    els: list,
    placed_full: dict[str, tuple[float, float, float, float]],
) -> tuple[float, float]:
    """Estimate rendered SVG `(width, height)` including auto-fit zone frames and exportPadding."""
    if not placed_full:
        return _EXPORT_PAD_TOTAL, _EXPORT_PAD_TOTAL

    boxes: dict[str, tuple[float, float, float, float]] = dict(placed_full)
    pending = [
        e for e in (els or ())
        if isinstance(e, dict) and _is_contains_container(e) and isinstance(e.get('contains'), list) and e['contains']
    ]
    for _ in range(len(pending) + 1):
        if not pending:
            break
        nxt = []
        progressed = False
        for f in pending:
            kids = [k for k in f['contains'] if isinstance(k, str)]
            if not kids or not all(k in boxes for k in kids):
                nxt.append(f)
                continue
            progressed = True
            fulls = [boxes[k] for k in kids]
            pad_raw = f.get('padding', 26)
            if isinstance(pad_raw, (list, tuple)) and len(pad_raw) == 2:
                px, py = float(pad_raw[0]), float(pad_raw[1])
            else:
                px = py = float(pad_raw)
            px = float(f.get('padX', px))
            py = float(f.get('padY', py))
            eff_zone = VLAY.resolve_cloud_zone(f)
            cmeta = VLAY.CLOUD_ZONE_META.get(eff_zone) or {}
            has_cloud_meta = bool(cmeta)
            ft = f.get('t')
            head_title = f.get('title') or (f.get('text') if ft in ('k8s', 'state', 'c4', 'cloudzone') else None) or f.get('name')
            has_head = bool(head_title or f.get('icon') or f.get('logo') or f.get('sub') or f.get('tag')
                            or has_cloud_meta or ft in ('k8s', 'state', 'c4', 'cloudzone'))
            extra_top = 34.0 if (has_cloud_meta or ft in ('k8s', 'state', 'c4', 'cloudzone')) else (24.0 if has_head else 0.0)
            pl = float(f.get('padLeft', px))
            pr = float(f.get('padRight', px))
            pt = float(f.get('padTop', py + extra_top))
            pb = float(f.get('padBottom', py))
            fx = min(b[0] for b in fulls) - pl
            fy = min(b[1] for b in fulls) - pt
            fw = max(b[2] for b in fulls) + pr - fx
            fh = max(b[3] for b in fulls) + pb - fy
            pill_txt = cmeta.get('pill') or ('ns' if ft == 'k8s' else '')
            pill_w = (len(pill_txt) * 13 * 0.62 + 24.0) if pill_txt else 0.0
            title_w = len(str(head_title or '')) * float(f.get('size', 16)) * 0.58 if head_title else 0.0
            ic_w = 36.0 if (f.get('icon') or f.get('logo') or cmeta.get('icon')) else 12.0
            min_head_w = ic_w + pill_w + (10.0 if pill_w else 0.0) + title_w + 18.0
            if fw < min_head_w:
                cx_f = fx + fw / 2.0
                fw = min_head_w
                fx = cx_f - fw / 2.0
            fid = f.get('id') or f'__sim_zone_{id(f)}'
            boxes[fid] = (fx, fy, fx + fw, fy + fh)
        pending = nxt
        if not progressed:
            break

    min_x = min(b[0] for b in boxes.values())
    min_y = min(b[1] for b in boxes.values())
    max_x = max(b[2] for b in boxes.values())
    max_y = max(b[3] for b in boxes.values())
    return (max_x - min_x) + _EXPORT_PAD_TOTAL, (max_y - min_y) + _EXPORT_PAD_TOTAL


def _score_candidate_layout(
    total_w: float,
    total_h: float,
    *,
    is_lr: bool,
    eff_col: float,
    eff_max_w: float,
    eff_max_h: float,
    eff_target: str,
    min_fs: float,
) -> float:
    """Score a candidate DAG layout `(total_w, total_h)` for readability, fit, and aspect ratio."""
    w = max(total_w, 1.0)
    h = max(total_h, 1.0)
    scale = min(1.0, eff_col / w)
    eff_min_fs = min_fs * scale
    rendered_h = h * scale
    aspect = w / h

    # Primary objective: maximize readability scale (0..60)
    score = 60.0 * scale

    # Hard & preferred readability floors on smallest text
    if eff_min_fs < _READABLE_FONT_HARD:
        score -= 100.0 + (_READABLE_FONT_HARD - eff_min_fs) * 40.0
    elif eff_min_fs < _READABLE_FONT_PREF:
        score -= 25.0 * (_READABLE_FONT_PREF - eff_min_fs) / (_READABLE_FONT_PREF - _READABLE_FONT_HARD)

    # Target width & height budget penalties
    if w > eff_max_w:
        score -= 35.0 * (w - eff_max_w) / max(eff_max_w, 1.0)
    if rendered_h > eff_max_h:
        score -= 30.0 * (rendered_h - eff_max_h) / max(eff_max_h, 1.0)

    # Gentle aspect-ratio preference (0.45..2.4 for docs/articles; wider landscape OK for slides)
    is_wide_target = eff_target in ('slide', 'wide')
    lo_asp = 0.55 if is_wide_target else 0.45
    hi_asp = 3.6 if is_wide_target else 2.4
    if aspect > hi_asp:
        score -= min(10.0, 2.5 * math.log2(aspect / hi_asp))
    elif aspect < lo_asp:
        score -= min(10.0, 2.5 * math.log2(lo_asp / aspect))

    # Natural left-to-right reading preference when horizontal layout already fits comfortably
    if is_lr and w <= eff_max_w and eff_min_fs >= _READABLE_FONT_PREF:
        if scale >= 0.80:
            score += 14.0 if is_wide_target else 10.0
        else:
            score += 3.0

    return score


def _zone_boundary_extra(sig_a: tuple[str, ...], sig_b: tuple[str, ...]) -> float:
    if sig_a == sig_b:
        return 0.0
    diff = len(set(sig_a) ^ set(sig_b))
    return min(76.0, 32.0 + 18.0 * max(0, diff - 1))


def _place_layered_components(
    comp_plans: list[tuple[list[list[str]], dict[str, int]]],
    geom: dict[str, dict],
    node_map: dict[str, dict],
    pinned_ids: set[str],
    node_zone_sig: dict[str, tuple[str, ...]],
    labeled_edges: list[tuple[str, str, str, float, bool, bool]],
    *,
    is_lr: bool,
    base_rank_gap: float,
    node_gap: float,
    pad: float,
    align: str,
    label_aware: bool,
):
    """Compute coordinates & full bounding boxes for all components in a given orientation without mutating nodes."""
    global_rank: dict[str, int] = {}
    global_layer_pos: dict[str, int] = {}
    global_comp: dict[str, int] = {}
    coords: dict[str, tuple[float, float]] = {}
    placed_full: dict[str, tuple[float, float, float, float]] = {}

    comp_cross_offset = pad
    comp_gap = max(node_gap + 44.0, 88.0)

    for comp_idx, (layers, c_rank) in enumerate(comp_plans):
        for r, lay in enumerate(layers):
            for pos_i, nid in enumerate(lay):
                global_rank[nid] = r
                global_layer_pos[nid] = pos_i
                global_comp[nid] = comp_idx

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
        boundary_gaps = _compute_boundary_rank_gaps(
            labeled_edges, c_rank, n_ranks, base_rank_gap, is_lr=is_lr, enabled=label_aware,
        )

        # Primary axis rank start positions (per-boundary label-aware + zone transition spacing)
        rank_pos = [pad]
        for r in range(1, n_ranks):
            prev_zones = {z for n in layers[r - 1] for z in node_zone_sig.get(n, ())}
            cur_zones = {z for n in layers[r] for z in node_zone_sig.get(n, ())}
            extra_rg = 26.0 if (prev_zones != cur_zones and (prev_zones or cur_zones)) else 0.0
            if not is_lr and (cur_zones - prev_zones):
                extra_rg += 24.0
            rank_pos.append(rank_pos[-1] + rank_primary[r - 1] + boundary_gaps[r - 1] + extra_rg)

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
                    if node_map[nid].get('t') == 'group':
                        px, py = float(node_map[nid]['dx']), float(node_map[nid]['dy'])
                    else:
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
                    coords[nid] = (round(nx, 2), round(ny, 2))
                    placed_full[nid] = (fx + dx_nudge, fy + dy_nudge,
                                        fx + dx_nudge + g['fw'], fy + dy_nudge + g['fh'])
                    comp_max_cross = max(
                        comp_max_cross,
                        (fy + dy_nudge + g['fh']) if is_lr else (fx + dx_nudge + g['fw']),
                    )

                c_cursor += (g['fh'] if is_lr else g['fw']) + (rank_inner_gaps[r][i] if i < len(lay) - 1 else 0.0)

        comp_cross_offset = max(comp_max_cross, comp_cross_offset + max_cross_span) + comp_gap

    return coords, placed_full, global_rank, global_layer_pos, global_comp


def _place_edgeless(
    node_ids: list[str],
    geom: dict[str, dict],
    node_map: dict[str, dict],
    pinned_ids: set[str],
    *,
    is_lr: bool,
    rank_gap: float,
    pad: float,
    align: str,
):
    """Compute coordinates & full boxes for an edgeless graph (single row or column)."""
    cursor = pad
    max_cross = max((geom[n]['fh'] if is_lr else geom[n]['fw']) for n in node_ids)
    coords: dict[str, tuple[float, float]] = {}
    placed_full: dict[str, tuple[float, float, float, float]] = {}
    for nid in node_ids:
        g = geom[nid]
        if nid in pinned_ids:
            if node_map[nid].get('t') == 'group':
                px, py = float(node_map[nid]['dx']), float(node_map[nid]['dy'])
            else:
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
        coords[nid] = (round(nx, 2), round(ny, 2))
        placed_full[nid] = (fx + dx_nudge, fy + dy_nudge,
                            fx + dx_nudge + g['fw'], fy + dy_nudge + g['fh'])
    return coords, placed_full


def _try_serpentine_chain(
    out: list,
    chain: list[str],
    geom: dict[str, dict],
    node_map: dict[str, dict],
    labeled_edges: list[tuple[str, str, str, float, bool, bool]],
    *,
    base_lr_gap: float,
    base_tb_gap: float,
    pad: float,
    label_aware: bool,
    eff_col: float,
    eff_max_w: float,
    eff_max_h: float,
    eff_target: str,
    min_fs: float,
):
    """Build a clean multi-row serpentine (snake) layout for ultra-long pure chains that exceed both W & H."""
    n = len(chain)
    if n < 6:
        return None

    idx_of = {nid: i for i, nid in enumerate(chain)}
    # Per-step horizontal/vertical label gap requirements for chain step i -> i+1
    step_h_gap = [float(base_lr_gap)] * (n - 1)
    step_v_gap = [float(base_tb_gap)] * (n - 1)
    if label_aware:
        for u, v, txt, sz, is_bidir, is_pill in labeled_edges:
            if u not in idx_of or v not in idx_of:
                continue
            iu, iv = idx_of[u], idx_of[v]
            if iv == iu + 1:
                si = iu
            elif is_bidir and iu == iv + 1:
                si = iv
            else:
                continue
            lw, lh = _est_edge_label_dims(txt, sz, is_pill=is_pill)
            step_h_gap[si] = max(step_h_gap[si], min(lw + 56.0, _MAX_LABEL_RANK_GAP))
            step_v_gap[si] = max(step_v_gap[si], min(max(_MIN_LABELED_TB_GAP, lh + 56.0), _MAX_LABEL_RANK_GAP))

    best = None
    best_score = -1e18

    # Try 2 to 4 rows (minimum 2 columns per row)
    for n_rows in range(2, min(5, n // 2 + 1)):
        cols = math.ceil(n / n_rows)
        if cols < 2:
            continue
        # Map each chain index to (row, col) in serpentine order
        grid_pos: list[tuple[int, int]] = []
        for i in range(n):
            r = i // cols
            c_raw = i % cols
            c = c_raw if (r % 2 == 0) else (cols - 1 - c_raw)
            grid_pos.append((r, c))

        col_w = [0.0] * cols
        row_h = [0.0] * n_rows
        for i, nid in enumerate(chain):
            r, c = grid_pos[i]
            col_w[c] = max(col_w[c], geom[nid]['fw'])
            row_h[r] = max(row_h[r], geom[nid]['fh'])

        col_gaps = [float(base_lr_gap)] * (cols - 1)
        row_gaps = [float(base_tb_gap)] * (n_rows - 1)
        for i in range(n - 1):
            r1, c1 = grid_pos[i]
            r2, c2 = grid_pos[i + 1]
            if r1 == r2:
                gap_c = min(c1, c2)
                col_gaps[gap_c] = max(col_gaps[gap_c], step_h_gap[i])
            else:
                gap_r = min(r1, r2)
                row_gaps[gap_r] = max(row_gaps[gap_r], step_v_gap[i])

        col_x = [pad]
        for c in range(1, cols):
            col_x.append(col_x[-1] + col_w[c - 1] + col_gaps[c - 1])
        row_y = [pad]
        for r in range(1, n_rows):
            row_y.append(row_y[-1] + row_h[r - 1] + row_gaps[r - 1])

        coords: dict[str, tuple[float, float]] = {}
        placed_full: dict[str, tuple[float, float, float, float]] = {}
        for i, nid in enumerate(chain):
            r, c = grid_pos[i]
            g = geom[nid]
            fx = col_x[c] + (col_w[c] - g['fw']) / 2.0
            fy = row_y[r] + (row_h[r] - g['fh']) / 2.0
            dx_nudge = float(node_map[nid].get('dx', 0))
            dy_nudge = float(node_map[nid].get('dy', 0))
            coords[nid] = (round(fx + g['left_over'] + dx_nudge, 2), round(fy + g['top_over'] + dy_nudge, 2))
            placed_full[nid] = (fx + dx_nudge, fy + dy_nudge,
                                fx + dx_nudge + g['fw'], fy + dy_nudge + g['fh'])

        tw, th = _estimate_canvas_bounds_with_zones(out, placed_full)
        sc = _score_candidate_layout(
            tw, th, is_lr=True,
            eff_col=eff_col, eff_max_w=eff_max_w, eff_max_h=eff_max_h,
            eff_target=eff_target, min_fs=min_fs,
        )
        # Mild preference for fewer row turns when scores are close
        sc -= (n_rows - 2) * 2.0
        if sc > best_score:
            best_score = sc
            best = (coords, placed_full, {chain[i]: grid_pos[i] for i in range(n)}, sc)

    return best


def _prepare_dag_graph(out: list, bung_fn, shapes):
    """Collect layable nodes, ensure default dims, measure bounds, extract edges, and compute components/layers."""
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
            if ('dx' in e and 'dy' in e) if e.get('t') == 'group' else ('x' in e and 'y' in e):
                pinned_ids.add(nid)

    if not node_ids:
        return None

    order_idx = {nid: i for i, nid in enumerate(node_ids)}
    node_zone_sig, zone_kids = _collect_zone_membership(out)
    layable_set = set(node_ids)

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

    raw_edges = _extract_edges(out, layable_set)
    edge_pairs = [(u, v) for u, v, _, _ in raw_edges]
    dag_edges, back_pairs = _break_cycles_dfs(node_ids, edge_pairs)
    labeled_edges = _extract_labeled_edges(out, layable_set)

    comp_plans: list[tuple[list[list[str]], dict[str, int]]] = []
    if edge_pairs:
        comps = _connected_components(node_ids, edge_pairs, zone_kids)
        for comp in comps:
            comp_set = set(comp)
            comp_dag = [(u, v) for u, v in dag_edges if u in comp_set and v in comp_set]
            c_rank = _assign_ranks(comp, comp_dag, order_idx)
            layers = _minimize_crossings(comp, c_rank, comp_dag, order_idx, node_zone_sig, passes=6)
            comp_plans.append((layers, c_rank))

    return {
        'node_map': node_map,
        'node_ids': node_ids,
        'pinned_ids': pinned_ids,
        'node_zone_sig': node_zone_sig,
        'geom': geom,
        'edge_pairs': edge_pairs,
        'dag_edges': dag_edges,
        'back_pairs': back_pairs,
        'labeled_edges': labeled_edges,
        'comp_plans': comp_plans,
    }


def _default_bung_and_shapes(bung_fn=None, shapes=None, chet=None):
    """Resolve `bung_fn`, `shapes`, `chet` lazily from `ve_core` with re-entry protection for standalone calls."""
    import ve_core as _vc  # lazy import avoids top-level circular dependency

    eff_shapes = shapes if shapes is not None else _vc.SHAPES
    eff_chet = chet if chet is not None else _vc.chet
    if bung_fn is not None:
        return bung_fn, eff_shapes, eff_chet

    def _safe_probe_bung(probe_els):
        # Always suppress top-level autolayout during node-size probing to prevent recursion
        tok = _vc._IN_BUNG.set(True)
        try:
            return _vc.bung(probe_els)
        finally:
            _vc._IN_BUNG.reset(tok)

    return _safe_probe_bung, eff_shapes, eff_chet


def choose_dag_orientation(
    spec,
    *,
    col: float | None = None,
    target: str | None = None,
    bung_fn=None,
    shapes=None,
    chet=None,
) -> str:
    """Choose `'dag-lr'` or `'dag-tb'` for `spec` based on target column width, readability, and aspect ratio.

    Accepts either a full spec dict (`{'elements': [...], ...}`) or a raw list of element dicts.
    """
    spec_d = spec if isinstance(spec, dict) else {'elements': list(spec or [])}
    els = spec_d.get('elements') or []
    if not els:
        return 'dag-lr'

    lcfg = parse_layout_config(
        spec_d.get('layout') or 'dag-auto',
        layout_gap=spec_d.get('layoutGap'),
        layout_rank_gap=spec_d.get('layoutRankGap'),
        layout_align=spec_d.get('layoutAlign'),
    ) or {
        'mode': 'dag-auto', 'rankGap': 90.0, 'nodeGap': 44.0, 'pad': 24.0,
        'align': 'center', 'rankGapExplicit': False, 'labelAwareGap': True,
    }
    eff_bung, eff_shapes, _ = _default_bung_and_shapes(bung_fn, shapes, chet)
    out = [copy.deepcopy(e) if isinstance(e, dict) else e for e in els]
    prep = _prepare_dag_graph(out, eff_bung, eff_shapes)
    if prep is None:
        return 'dag-lr'

    eff_col, eff_max_w, eff_max_h, eff_target = _resolve_target_budget(
        col=col, target=target, spec=spec_d, layout_cfg=lcfg,
    )
    min_fs = _estimate_min_font_size(out)
    label_aware = True if lcfg.get('labelAwareGap') is None else bool(lcfg['labelAwareGap'])
    lr_gap = float(lcfg['rankGap'])
    tb_gap = float(lcfg['rankGap']) if lcfg.get('rankGapExplicit') else _AUTO_TB_DEFAULT_RANK_GAP

    if not prep['edge_pairs']:
        _, pf_lr = _place_edgeless(
            prep['node_ids'], prep['geom'], prep['node_map'], prep['pinned_ids'],
            is_lr=True, rank_gap=lr_gap, pad=lcfg['pad'], align=lcfg['align'],
        )
        _, pf_tb = _place_edgeless(
            prep['node_ids'], prep['geom'], prep['node_map'], prep['pinned_ids'],
            is_lr=False, rank_gap=tb_gap, pad=lcfg['pad'], align=lcfg['align'],
        )
    else:
        _, pf_lr, _, _, _ = _place_layered_components(
            prep['comp_plans'], prep['geom'], prep['node_map'], prep['pinned_ids'],
            prep['node_zone_sig'], prep['labeled_edges'],
            is_lr=True, base_rank_gap=lr_gap, node_gap=lcfg['nodeGap'],
            pad=lcfg['pad'], align=lcfg['align'], label_aware=label_aware,
        )
        _, pf_tb, _, _, _ = _place_layered_components(
            prep['comp_plans'], prep['geom'], prep['node_map'], prep['pinned_ids'],
            prep['node_zone_sig'], prep['labeled_edges'],
            is_lr=False, base_rank_gap=tb_gap, node_gap=lcfg['nodeGap'],
            pad=lcfg['pad'], align=lcfg['align'], label_aware=label_aware,
        )

    w_lr, h_lr = _estimate_canvas_bounds_with_zones(out, pf_lr)
    w_tb, h_tb = _estimate_canvas_bounds_with_zones(out, pf_tb)
    sc_lr = _score_candidate_layout(
        w_lr, h_lr, is_lr=True,
        eff_col=eff_col, eff_max_w=eff_max_w, eff_max_h=eff_max_h,
        eff_target=eff_target, min_fs=min_fs,
    )
    sc_tb = _score_candidate_layout(
        w_tb, h_tb, is_lr=False,
        eff_col=eff_col, eff_max_w=eff_max_w, eff_max_h=eff_max_h,
        eff_target=eff_target, min_fs=min_fs,
    )
    return 'dag-lr' if sc_lr >= sc_tb else 'dag-tb'


def apply_dag_layout(
    spec_els: list,
    layout_cfg: dict,
    bung_fn,
    shapes,
    chet,
    *,
    col: float | None = None,
    target: str | None = None,
):
    """Apply Sugiyama DAG auto-layout (`dag-lr`, `dag-tb`, or `dag-auto`) to `spec_els`."""
    if not layout_cfg or not spec_els:
        return spec_els

    out = [copy.deepcopy(e) if isinstance(e, dict) else e for e in spec_els]
    mode = layout_cfg['mode']  # 'dag-lr' | 'dag-tb' | 'dag-auto'
    rank_gap = float(layout_cfg['rankGap'])
    node_gap = float(layout_cfg['nodeGap'])
    pad = float(layout_cfg['pad'])
    align = layout_cfg['align']
    rank_gap_explicit = bool(layout_cfg.get('rankGapExplicit', False))
    label_aware_opt = layout_cfg.get('labelAwareGap')
    if label_aware_opt is not None:
        label_aware = bool(label_aware_opt)
    elif mode == 'dag-auto':
        label_aware = True
    else:
        # Preserve exact pinned rankGap in explicit dag-lr/dag-tb; widen automatically when default
        label_aware = not rank_gap_explicit

    prep = _prepare_dag_graph(out, bung_fn, shapes)
    if prep is None:
        return out

    node_map = prep['node_map']
    node_ids = prep['node_ids']
    pinned_ids = prep['pinned_ids']
    node_zone_sig = prep['node_zone_sig']
    geom = prep['geom']
    edge_pairs = prep['edge_pairs']
    back_pairs = prep['back_pairs']
    labeled_edges = prep['labeled_edges']
    comp_plans = prep['comp_plans']

    def _apply_coords(coords: dict[str, tuple[float, float]]) -> None:
        for nid, (nx, ny) in coords.items():
            if node_map[nid].get('t') == 'group':
                node_map[nid]['dx'] = nx
                node_map[nid]['dy'] = ny
                node_map[nid].pop('x', None)
                node_map[nid].pop('y', None)
            else:
                node_map[nid]['x'] = nx
                node_map[nid]['y'] = ny
                node_map[nid].pop('dx', None)
                node_map[nid].pop('dy', None)

    def _place_overlays(
        placed_boxes: dict[str, tuple[float, float, float, float]],
        *,
        is_lr_flag: bool,
        back_lanes: int = 0,
    ) -> None:
        if not placed_boxes:
            return
        min_x = min(b[0] for b in placed_boxes.values())
        max_y = max(b[3] for b in placed_boxes.values())
        has_zones = any(isinstance(e, dict) and _is_contains_container(e) and e.get('contains') for e in out)
        extra_zone_pad = 48.0 if has_zones else 0.0
        extra_back_pad = (64.0 + max(0, back_lanes - 1) * 26.0) if (back_lanes and is_lr_flag) else 0.0
        overlay_y = round(max_y + 44.0 + extra_zone_pad + extra_back_pad, 2)
        for e in out:
            if not isinstance(e, dict):
                continue
            if e.get('t') == 'legend' and 'x' not in e and 'y' not in e and not any(k in e for k in VLAY.REL_KEYS):
                e['x'] = round(min_x, 2)
                e['y'] = overlay_y
                e.setdefault('dir', 'x')
                overlay_y += 64.0

    # Special case: edgeless graph (single row or column)
    if not edge_pairs:
        if mode == 'dag-auto':
            eff_col, eff_max_w, eff_max_h, eff_target = _resolve_target_budget(
                col=col, target=target, layout_cfg=layout_cfg,
            )
            min_fs = _estimate_min_font_size(out)
            tb_gap = rank_gap if rank_gap_explicit else _AUTO_TB_DEFAULT_RANK_GAP
            c_lr, pf_lr = _place_edgeless(
                node_ids, geom, node_map, pinned_ids, is_lr=True, rank_gap=rank_gap, pad=pad, align=align,
            )
            c_tb, pf_tb = _place_edgeless(
                node_ids, geom, node_map, pinned_ids, is_lr=False, rank_gap=tb_gap, pad=pad, align=align,
            )
            w_lr, h_lr = _estimate_canvas_bounds_with_zones(out, pf_lr)
            w_tb, h_tb = _estimate_canvas_bounds_with_zones(out, pf_tb)
            sc_lr = _score_candidate_layout(
                w_lr, h_lr, is_lr=True, eff_col=eff_col, eff_max_w=eff_max_w,
                eff_max_h=eff_max_h, eff_target=eff_target, min_fs=min_fs,
            )
            sc_tb = _score_candidate_layout(
                w_tb, h_tb, is_lr=False, eff_col=eff_col, eff_max_w=eff_max_w,
                eff_max_h=eff_max_h, eff_target=eff_target, min_fs=min_fs,
            )
            is_lr = sc_lr >= sc_tb
            coords, placed_full = (c_lr, pf_lr) if is_lr else (c_tb, pf_tb)
        else:
            is_lr = (mode == 'dag-lr')
            coords, placed_full = _place_edgeless(
                node_ids, geom, node_map, pinned_ids, is_lr=is_lr, rank_gap=rank_gap, pad=pad, align=align,
            )
        _apply_coords(coords)
        _place_overlays(placed_full, is_lr_flag=is_lr, back_lanes=0)
        return out

    serpentine_grid: dict[str, tuple[int, int]] | None = None
    if mode == 'dag-auto':
        eff_col, eff_max_w, eff_max_h, eff_target = _resolve_target_budget(
            col=col, target=target, layout_cfg=layout_cfg,
        )
        min_fs = _estimate_min_font_size(out)
        tb_gap = rank_gap if rank_gap_explicit else _AUTO_TB_DEFAULT_RANK_GAP

        c_lr, pf_lr, gr_lr, glp_lr, gc_lr = _place_layered_components(
            comp_plans, geom, node_map, pinned_ids, node_zone_sig, labeled_edges,
            is_lr=True, base_rank_gap=rank_gap, node_gap=node_gap,
            pad=pad, align=align, label_aware=label_aware,
        )
        c_tb, pf_tb, gr_tb, glp_tb, gc_tb = _place_layered_components(
            comp_plans, geom, node_map, pinned_ids, node_zone_sig, labeled_edges,
            is_lr=False, base_rank_gap=tb_gap, node_gap=node_gap,
            pad=pad, align=align, label_aware=label_aware,
        )
        w_lr, h_lr = _estimate_canvas_bounds_with_zones(out, pf_lr)
        w_tb, h_tb = _estimate_canvas_bounds_with_zones(out, pf_tb)
        sc_lr = _score_candidate_layout(
            w_lr, h_lr, is_lr=True, eff_col=eff_col, eff_max_w=eff_max_w,
            eff_max_h=eff_max_h, eff_target=eff_target, min_fs=min_fs,
        )
        sc_tb = _score_candidate_layout(
            w_tb, h_tb, is_lr=False, eff_col=eff_col, eff_max_w=eff_max_w,
            eff_max_h=eff_max_h, eff_target=eff_target, min_fs=min_fs,
        )
        is_lr = sc_lr >= sc_tb
        best_score = sc_lr if is_lr else sc_tb
        coords, placed_full, global_rank, global_layer_pos, global_comp = (
            (c_lr, pf_lr, gr_lr, glp_lr, gc_lr) if is_lr else (c_tb, pf_tb, gr_tb, glp_tb, gc_tb)
        )

        # Ultra-long pure chain fallback: fold into 2+ serpentine rows when LR is too wide AND TB is too tall
        scale_lr = min(1.0, eff_col / max(w_lr, 1.0))
        scale_tb = min(1.0, eff_col / max(w_tb, 1.0))
        lr_too_wide = (w_lr > eff_max_w) or (min_fs * scale_lr < _READABLE_FONT_PREF)
        tb_too_tall = (h_tb * scale_tb) > eff_max_h
        has_bus = any(isinstance(e, dict) and e.get('t') in ('fanout', 'fanin') for e in out)
        if (lr_too_wide and tb_too_tall and len(comp_plans) == 1 and not pinned_ids and not back_pairs and not has_bus):
            only_layers, only_ranks = comp_plans[0]
            if len(only_layers) >= 6 and all(len(lay) == 1 for lay in only_layers):
                chain = [lay[0] for lay in only_layers]
                uniform_zone = len({node_zone_sig.get(nid, ()) for nid in chain}) <= 1
                only_adjacent = all(
                    abs(only_ranks[u] - only_ranks[v]) == 1
                    for u, v in edge_pairs if u in only_ranks and v in only_ranks
                )
                if uniform_zone and only_adjacent:
                    serp = _try_serpentine_chain(
                        out, chain, geom, node_map, labeled_edges,
                        base_lr_gap=rank_gap, base_tb_gap=tb_gap, pad=pad,
                        label_aware=label_aware, eff_col=eff_col,
                        eff_max_w=eff_max_w, eff_max_h=eff_max_h,
                        eff_target=eff_target, min_fs=min_fs,
                    )
                    if serp is not None and serp[3] > best_score:
                        coords, placed_full, serpentine_grid, _ = serp
                        is_lr = True
    else:
        is_lr = (mode == 'dag-lr')
        coords, placed_full, global_rank, global_layer_pos, global_comp = _place_layered_components(
            comp_plans, geom, node_map, pinned_ids, node_zone_sig, labeled_edges,
            is_lr=is_lr, base_rank_gap=rank_gap, node_gap=node_gap,
            pad=pad, align=align, label_aware=label_aware,
        )

    _apply_coords(coords)

    # 6. Assign clean default routing hints (`fromSide`, `toSide`, `route`, `elbow`) on auto-laid-out edges
    if serpentine_grid is not None:
        for e in out:
            if not isinstance(e, dict):
                continue
            if e.get('t') in ('arrow', 'pair'):
                u, v = e.get('from'), e.get('to')
                if u not in serpentine_grid or v not in serpentine_grid or u == v:
                    continue
                ru, cu = serpentine_grid[u]
                rv, cv = serpentine_grid[v]
                if rv > ru:
                    e.setdefault('fromSide', 'bottom')
                    e.setdefault('toSide', 'top')
                elif rv < ru:
                    e.setdefault('fromSide', 'top')
                    e.setdefault('toSide', 'bottom')
                elif cv > cu:
                    e.setdefault('fromSide', 'right')
                    e.setdefault('toSide', 'left')
                else:
                    e.setdefault('fromSide', 'left')
                    e.setdefault('toSide', 'right')
        _place_overlays(placed_full, is_lr_flag=True, back_lanes=0)
        return out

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
                    if not has_user_route and rv - ru > 1:
                        e['fromSide'] = 'right'
                        e['toSide'] = 'left'
                        e['_spread_from'] = True
                        e['_spread_to'] = True
                        e['route'] = 'auto'
                    else:
                        e.setdefault('fromSide', 'right')
                        e.setdefault('toSide', 'left')
                        if not has_user_route and abs(vcy - ucy) > 10:
                            e['route'] = 'hvh'
                            e.setdefault('elbow', True)
                else:
                    if not has_user_route and rv - ru > 1:
                        e['fromSide'] = 'bottom'
                        e['toSide'] = 'top'
                        e['_spread_from'] = True
                        e['_spread_to'] = True
                        e['route'] = 'auto'
                    else:
                        e.setdefault('fromSide', 'bottom')
                        e.setdefault('toSide', 'top')
                        if not has_user_route and abs(vcx - ucx) > 10:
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
                        e['_spread_from'] = True
                        e['_spread_to'] = True
                        e['route'] = 'auto'
            else:
                # Back-edge (cycle return edge: rv < ru) — route cleanly outside intermediate nodes!
                if not has_user_route:
                    lo_r, hi_r = rv, ru
                    comp_u = global_comp.get(u)
                    inter_boxes = [
                        placed_full[n] for n, rk in global_rank.items()
                        if global_comp.get(n) == comp_u and lo_r <= rk <= hi_r
                    ] or [placed_full[u], placed_full[v]]
                    comp_boxes = [
                        placed_full[n] for n, cid in global_comp.items() if cid == comp_u
                    ] or inter_boxes
                    lane_off = back_edge_lane * 26.0
                    back_edge_lane += 1
                    u_ox = float(node_map[u]['dx']) if node_map[u].get('t') == 'group' else float(node_map[u]['x'])
                    u_oy = float(node_map[u]['dy']) if node_map[u].get('t') == 'group' else float(node_map[u]['y'])
                    v_ox = float(node_map[v]['dx']) if node_map[v].get('t') == 'group' else float(node_map[v]['x'])
                    v_oy = float(node_map[v]['dy']) if node_map[v].get('t') == 'group' else float(node_map[v]['y'])
                    if is_lr:
                        body_u = geom[u]['body']
                        body_v = geom[v]['body']
                        ub_top = u_oy + body_u[1]
                        ub_bot = ub_top + body_u[3]
                        vb_top = v_oy + body_v[1]
                        vb_bot = vb_top + body_v[3]
                        has_below_lab = (bu[3] - ub_bot > 8.0) or (bv[3] - vb_bot > 8.0)
                        comp_min_y = min(b[1] for b in comp_boxes)
                        comp_max_y = max(b[3] for b in comp_boxes)
                        mid_y = (comp_min_y + comp_max_y) / 2.0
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
                        ub_right = u_ox + body_u[0] + body_u[2]
                        vb_right = v_ox + body_v[0] + body_v[2]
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
    _place_overlays(placed_full, is_lr_flag=is_lr, back_lanes=back_edge_lane)

    return out


def apply_autolayout(
    spec: dict,
    *,
    col: float | None = None,
    target: str | None = None,
    bung_fn=None,
    shapes=None,
    chet=None,
) -> dict:
    """High-level helper: apply `layout` (`dag-lr` / `dag-tb` / `dag-auto`) directly to a spec dict.

    Returns a new spec dict with concrete laid-out `'elements'` without mutating the input `spec`.
    """
    if not isinstance(spec, dict):
        raise TypeError(f'spec must be a dict, got {type(spec).__name__}')
    out_spec = copy.deepcopy(spec)
    els = out_spec.get('elements')
    if not isinstance(els, list) or not els:
        return out_spec

    eff_bung, eff_shapes, eff_chet = _default_bung_and_shapes(bung_fn, shapes, chet)
    lcfg = parse_layout_config(
        out_spec.get('layout'),
        layout_gap=out_spec.get('layoutGap'),
        layout_rank_gap=out_spec.get('layoutRankGap'),
        layout_align=out_spec.get('layoutAlign'),
        chet=eff_chet,
    )
    if lcfg is None:
        return out_spec

    eff_col = col if col is not None else out_spec.get('col')
    eff_target = target if target is not None else out_spec.get('target')
    out_spec['elements'] = apply_dag_layout(
        els, lcfg, eff_bung, eff_shapes, eff_chet,
        col=eff_col, target=eff_target,
    )
    return out_spec
