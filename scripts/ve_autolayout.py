"""Zero-dependency auto-layout engine (`dag-lr`, `dag-tb`, `dag-auto`, `radial`, `grid`) for `scripts/ve.py`.

Triggered when a spec specifies `"layout": "dag-lr" | "dag-tb" | "dag-auto" | "radial" | "grid"`
(or a config dict such as:
  `{"mode": "dag-lr"|"dag-tb"|"dag-auto", "rankGap": 112, "nodeGap": 60, "pad": 24, "align": "center", "labelAwareGap": true}`
  `{"mode": "radial", "center": "<node_id>", "radius": 220, "ringGap": 160}`
  `{"mode": "grid", "cols": 3, "gapX": 80, "gapY": 68}`).

Pipeline:
  1. Collect layable nodes (elements with an `id`, excluding connectors, zones, overlays, and
     relative-positioned elements) and measure their full visual bounds (including below-labels,
     icons, tags, and preset defaults).
  2. Extract directed edges from `arrow`, `pair`, `fanout`, and `fanin`.
  3. For `radial` mode: pick explicit `center` or highest-degree hub node, partition BFS depth rings,
     and place rings evenly on collision-free concentric circles.
  4. For `grid` mode: arrange nodes in a balanced `cols`-column grid with uniform column widths
     and uniform row heights.
  5. For DAG modes (`dag-lr`, `dag-tb`, `dag-auto`):
     - Break cycles via deterministic DFS back-edge reversal strictly for topological ranking
       (actual arrow `from`/`to` directions are never altered).
     - When compound containers (`frame`, `cloudzone`, `k8s`, `state`, `c4` with `contains: [...]`)
       form multiple disjoint clusters or would otherwise interleave with outside nodes, run
       recursive bottom-up compound cluster-aware Sugiyama packing so auto-fit zone bounding boxes
       NEVER overlap each other.
     - Minimize edge crossings via >= 6 forward/backward cluster-contiguous barycenter sweeps
       plus adjacent transpose swaps.
     - For `"dag-auto"`, simulate both `dag-lr` and `dag-tb` (plus serpentine folding for
       ultra-long pure chains) against the target column budget to maximize readability scale.
     - Assign clean default `fromSide`/`toSide`/`route`/`elbow` hints on forward, same-rank,
       cross-cluster, and back-edges.
"""
from __future__ import annotations

import copy
import math
import sys
from collections import defaultdict, deque

import ve_components as VC
import ve_layout as VLAY

VALID_LAYOUT_MODES = ('manual', 'dag-lr', 'dag-tb', 'dag-auto', 'radial', 'grid', 'bento')
VALID_LAYOUT_ALIGNS = ('center', 'start', 'end')

_TARGET_BUDGETS: dict[str, dict[str, float]] = {
    'article': {'col': 666.0,  'max_w': 888.0,  'max_h': 900.0},
    'blog':    {'col': 666.0,  'max_w': 888.0,  'max_h': 900.0},
    'paper':   {'col': 540.0,  'max_w': 780.0,  'max_h': 840.0},
    'docs':    {'col': 1040.0, 'max_w': 1280.0, 'max_h': 960.0},
    'slide':   {'col': 1180.0, 'max_w': 1280.0, 'max_h': 680.0},
    'wide':    {'col': 1200.0, 'max_w': 1440.0, 'max_h': 960.0},
    'og':      {'col': 1200.0, 'max_w': 1200.0, 'max_h': 630.0},
}
_EXPORT_PAD_TOTAL = 32.0        # Excalidraw exportPadding: 16 on each side
_MAX_LABEL_RANK_GAP = 240.0     # Cap label-driven rank gap so absurd labels don't explode canvas
_MIN_LABELED_TB_GAP = 84.0      # Minimum vertical rank gap when edges between tiers carry labels
_AUTO_TB_DEFAULT_RANK_GAP = 92.0
_DEFAULT_RANK_GAP = 112.0
_DEFAULT_NODE_GAP = 60.0
_DEFAULT_GRID_GAP_X = 80.0
_DEFAULT_GRID_GAP_Y = 68.0
_CHANNEL_LANE_PITCH = 16.0      # Spacing per additional parallel lane sharing a rank boundary
_CHANNEL_END_MARGIN = 28.0      # Clearance on each end of a multi-lane rank boundary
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
    if mode not in ('dag-lr', 'dag-tb', 'dag-auto', 'radial', 'grid', 'bento'):
        if chet:
            chet(f"layout mode '{mode}' is not valid. Use: manual dag-lr dag-tb dag-auto radial grid bento")
        return None

    rank_gap_explicit = (cfg.get('rankGap') is not None) or (layout_rank_gap is not None)
    rank_gap_raw = cfg.get('rankGap') if cfg.get('rankGap') is not None else (
        layout_rank_gap if layout_rank_gap is not None else _DEFAULT_RANK_GAP
    )
    node_gap_raw = cfg.get('nodeGap') if cfg.get('nodeGap') is not None else (
        layout_gap if layout_gap is not None else _DEFAULT_NODE_GAP
    )
    pad_raw = cfg.get('pad') if cfg.get('pad') is not None else 24

    def _validate_gap_num(raw_v, field_name: str, *, allow_zero: bool = True) -> float:
        if isinstance(raw_v, bool):
            msg = f"layout {field_name} must be a finite number {'>=' if allow_zero else '>'} 0, got {raw_v!r}"
            if chet:
                chet(msg)
            raise ValueError(msg)
        try:
            fval = float(raw_v)
        except (TypeError, ValueError) as exc:
            msg = f"layout {field_name} must be a finite number {'>=' if allow_zero else '>'} 0, got {raw_v!r}"
            if chet:
                chet(msg)
            raise ValueError(msg) from exc
        ok = math.isfinite(fval) and (fval >= 0.0 if allow_zero else fval > 0.0)
        if not ok:
            msg = f"layout {field_name} must be a finite number {'>=' if allow_zero else '>'} 0, got {raw_v!r}"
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

    parsed: dict = {
        'mode': mode,
        'rankGap': rank_gap,
        'nodeGap': node_gap,
        'pad': pad,
        'align': align,
        'rankGapExplicit': rank_gap_explicit,
        'labelAwareGap': label_aware,
    }

    if mode == 'radial':
        center_raw = cfg.get('center')
        if center_raw is not None:
            if not isinstance(center_raw, str) or not center_raw.strip():
                msg = f"layout center must be a non-empty string node id, got {center_raw!r}"
                if chet:
                    chet(msg)
                raise ValueError(msg)
            center_val: str | None = center_raw.strip()
        else:
            center_val = None
        radius_val = _validate_gap_num(cfg.get('radius') if cfg.get('radius') is not None else 220, 'radius', allow_zero=False)
        ring_gap_val = _validate_gap_num(cfg.get('ringGap') if cfg.get('ringGap') is not None else 160, 'ringGap', allow_zero=False)
        start_angle_raw = cfg.get('startAngle') if cfg.get('startAngle') is not None else -90.0
        if isinstance(start_angle_raw, bool):
            msg = f"layout startAngle must be a finite number, got {start_angle_raw!r}"
            if chet:
                chet(msg)
            raise ValueError(msg)
        try:
            start_angle_val = float(start_angle_raw)
        except (TypeError, ValueError) as exc:
            msg = f"layout startAngle must be a finite number, got {start_angle_raw!r}"
            if chet:
                chet(msg)
            raise ValueError(msg) from exc
        if not math.isfinite(start_angle_val):
            msg = f"layout startAngle must be a finite number, got {start_angle_raw!r}"
            if chet:
                chet(msg)
            raise ValueError(msg)
        parsed.update({
            'center': center_val,
            'radius': radius_val,
            'ringGap': ring_gap_val,
            'startAngle': start_angle_val,
        })
    elif mode == 'grid':
        cols_raw = cfg.get('cols')
        if cols_raw is not None:
            if isinstance(cols_raw, bool) or not isinstance(cols_raw, int) or cols_raw < 1:
                msg = f"layout cols must be an integer >= 1, got {cols_raw!r}"
                if chet:
                    chet(msg)
                raise ValueError(msg)
            cols_val: int | None = int(cols_raw)
        else:
            cols_val = None
        gap_x_raw = cfg.get('gapX') if cfg.get('gapX') is not None else (
            layout_gap if layout_gap is not None else _DEFAULT_GRID_GAP_X
        )
        gap_y_raw = cfg.get('gapY') if cfg.get('gapY') is not None else (
            layout_gap if layout_gap is not None else _DEFAULT_GRID_GAP_Y
        )
        parsed.update({
            'cols': cols_val,
            'gapX': _validate_gap_num(gap_x_raw, 'gapX'),
            'gapY': _validate_gap_num(gap_y_raw, 'gapY'),
        })

    return parsed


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
        raw_bary: dict[str, float] = {}
        for n in layers[r]:
            nbrs = [pos_nbr[x] for x in nbr_map.get(n, ()) if x in pos_nbr]
            raw_bary[n] = (sum(nbrs) / len(nbrs)) if nbrs else float(cur_pos[n])

        real_sigs = {node_zone_sig.get(n, ()) for n in layers[r] if n not in dummy_set}
        enforce_clusters = len(real_sigs) > 1 and any(bool(s) for s in real_sigs)

        if enforce_clusters:
            # Keep every container's nodes strictly contiguous within the layer by sorting
            # clusters as blocks using each cluster's mean barycenter.
            sig_vals: dict[tuple[str, ...], list[float]] = defaultdict(list)
            for n in layers[r]:
                if n not in dummy_set:
                    sig_vals[node_zone_sig.get(n, ())].append(raw_bary[n])
            sig_bary = {s: (sum(vs) / len(vs)) for s, vs in sig_vals.items()}
            scored = []
            for n in layers[r]:
                sig = node_zone_sig.get(n, ())
                grp_b = raw_bary[n] if n in dummy_set else sig_bary[sig]
                scored.append((grp_b, sig, raw_bary[n], ext_order.get(n, 0), n))
            scored.sort(key=lambda it: (it[0], it[1], it[2], it[3]))
            layers[r] = [it[4] for it in scored]
        else:
            scored = [
                (raw_bary[n], node_zone_sig.get(n, ()), ext_order.get(n, 0), n)
                for n in layers[r]
            ]
            scored.sort(key=lambda it: (it[0], it[1], it[2]))
            layers[r] = [it[3] for it in scored]

    def _transpose_layer(r: int):
        lay = layers[r]
        if len(lay) < 2:
            return
        real_sigs = {node_zone_sig.get(n, ()) for n in lay if n not in dummy_set}
        enforce_clusters = len(real_sigs) > 1 and any(bool(s) for s in real_sigs)
        improved = True
        while improved:
            improved = False
            for i in range(len(lay) - 1):
                if enforce_clusters:
                    u_n, v_n = lay[i], lay[i + 1]
                    if u_n not in dummy_set and v_n not in dummy_set:
                        if node_zone_sig.get(u_n, ()) != node_zone_sig.get(v_n, ()):
                            continue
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
    edge_pairs: list[tuple[str, str]] | None = None,
) -> list[float]:
    """Compute per-boundary inter-layer rank gaps `[gap_0, ..., gap_{n_ranks-2}]`.

    Accounts for both edge label width/height and channel density (number of edges
    crossing the same rank boundary so parallel orthogonal lanes never stack).
    """
    if n_ranks <= 1:
        return []
    gaps = [float(base_rank_gap)] * (n_ranks - 1)
    if not enabled:
        return gaps

    if labeled_edges:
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
                # Vertical arrow: label height + 56px end-retraction & arrowhead clearance, >= 84px when labeled
                needed = max(_MIN_LABELED_TB_GAP, lh + 56.0)
                gaps[b_idx] = max(gaps[b_idx], min(needed, _MAX_LABEL_RANK_GAP))

    if edge_pairs:
        boundary_load = [0] * (n_ranks - 1)
        for u, v in edge_pairs:
            if u not in c_rank or v not in c_rank:
                continue
            ru, rv = c_rank[u], c_rank[v]
            if ru == rv:
                continue
            lo, hi = (ru, rv) if ru < rv else (rv, ru)
            for b_idx in range(lo, hi):
                if 0 <= b_idx < n_ranks - 1:
                    boundary_load[b_idx] += 1
        for b_idx, cnt in enumerate(boundary_load):
            if cnt >= 2:
                needed_ch = 2.0 * _CHANNEL_END_MARGIN + (cnt - 1) * _CHANNEL_LANE_PITCH
                gaps[b_idx] = max(gaps[b_idx], min(needed_ch, _MAX_LABEL_RANK_GAP))

    return gaps


def _compute_container_metrics(f: dict) -> tuple[float, float, float, float, float]:
    """Return `(padLeft, padRight, padTop, padBottom, min_head_w)` matching `ve_layout.resolve_layout`."""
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
    head_title = f.get('title') or f.get('text') or f.get('name')
    has_head = bool(head_title or f.get('icon') or f.get('logo') or f.get('sub') or f.get('tag')
                    or has_cloud_meta or ft in ('k8s', 'state', 'c4', 'cloudzone'))
    extra_top = 34.0 if (has_cloud_meta or ft in ('k8s', 'state', 'c4', 'cloudzone')) else (24.0 if has_head else 0.0)
    pl = float(f.get('padLeft', px))
    pr = float(f.get('padRight', px))
    pt = float(f.get('padTop', py + extra_top))
    pb = float(f.get('padBottom', py))

    pill_txt = cmeta.get('pill') or ('ns' if ft == 'k8s' else '')
    pill_w = (len(pill_txt) * 13 * 0.62 + 24.0) if pill_txt else 0.0
    title_w = len(str(head_title or '')) * float(f.get('size', 16)) * 0.58 if head_title else 0.0
    raw_tag = f.get('tag')
    tag_txt = raw_tag if isinstance(raw_tag, str) else (raw_tag.get('text', '') if isinstance(raw_tag, dict) else '')
    sub_txt = f.get('sub') or tag_txt
    sub_w = len(str(sub_txt)) * 14 * 0.58 if sub_txt else 0.0
    ic_w = 36.0 if (f.get('icon') or f.get('logo') or cmeta.get('icon')) else 12.0
    min_head_w = ic_w + pill_w + (10.0 if pill_w else 0.0) + title_w + (26.0 + sub_w if sub_w else 0.0) + 18.0
    return pl, pr, pt, pb, min_head_w


def _compute_zone_bboxes(
    els: list,
    placed_full: dict[str, tuple[float, float, float, float]],
) -> dict[str, tuple[float, float, float, float]]:
    """Compute auto-fit bounding boxes `(x0, y0, x1, y1)` for all `contains` containers bottom-up."""
    boxes: dict[str, tuple[float, float, float, float]] = dict(placed_full)
    zone_boxes: dict[str, tuple[float, float, float, float]] = {}
    pending = [
        (idx, e) for idx, e in enumerate(els or ())
        if isinstance(e, dict) and _is_contains_container(e) and isinstance(e.get('contains'), list) and e['contains']
    ]
    for _ in range(len(pending) + 1):
        if not pending:
            break
        nxt = []
        progressed = False
        for idx, f in pending:
            kids = [k for k in f['contains'] if isinstance(k, str)]
            if not kids or not all(k in boxes for k in kids):
                nxt.append((idx, f))
                continue
            progressed = True
            fulls = [boxes[k] for k in kids]
            pl, pr, pt, pb, min_head_w = _compute_container_metrics(f)
            fx = min(b[0] for b in fulls) - pl
            fy = min(b[1] for b in fulls) - pt
            fw = max(b[2] for b in fulls) + pr - fx
            fh = max(b[3] for b in fulls) + pb - fy
            if fw < min_head_w:
                cx_f = fx + fw / 2.0
                fw = min_head_w
                fx = cx_f - fw / 2.0
            fid = f.get('id') or f'__zone_{idx}'
            zbox = (fx, fy, fx + fw, fy + fh)
            boxes[fid] = zbox
            zone_boxes[fid] = zbox
        pending = nxt
        if not progressed:
            break
    return zone_boxes


def _estimate_canvas_bounds_with_zones(
    els: list,
    placed_full: dict[str, tuple[float, float, float, float]],
) -> tuple[float, float]:
    """Estimate rendered SVG `(width, height)` including auto-fit zone frames and exportPadding."""
    if not placed_full:
        return _EXPORT_PAD_TOTAL, _EXPORT_PAD_TOTAL
    all_boxes = dict(placed_full)
    all_boxes.update(_compute_zone_bboxes(els, placed_full))
    min_x = min(b[0] for b in all_boxes.values())
    min_y = min(b[1] for b in all_boxes.values())
    max_x = max(b[2] for b in all_boxes.values())
    max_y = max(b[3] for b in all_boxes.values())
    return (max_x - min_x) + _EXPORT_PAD_TOTAL, (max_y - min_y) + _EXPORT_PAD_TOTAL


def _boxes_overlap(
    b1: tuple[float, float, float, float],
    b2: tuple[float, float, float, float],
    margin: float = 4.0,
) -> bool:
    ov_x = min(b1[2], b2[2]) - max(b1[0], b2[0])
    ov_y = min(b1[3], b2[3]) - max(b1[1], b2[1])
    return ov_x > -margin and ov_y > -margin


def _segment_crosses_box(
    p: tuple[float, float],
    q: tuple[float, float],
    box: tuple[float, float, float, float],
    margin: float = 4.0,
) -> bool:
    """Return True if segment `p-q` intersects rectangle `box` expanded outward by `margin`."""
    x0, y0, x1, y1 = box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin
    if x1 <= x0 or y1 <= y0:
        return False
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for d, a, b in ((dx, x0 - p[0], x1 - p[0]), (dy, y0 - p[1], y1 - p[1])):
        if abs(d) < 1e-9:
            if a > 0.0 or b < 0.0:
                return False
        else:
            ta, tb = a / d, b / d
            if ta > tb:
                ta, tb = tb, ta
            t0, t1 = max(t0, ta), min(t1, tb)
            if t0 > t1:
                return False
    return (t1 - t0) > 0.01


_COMPOUND_ROOT = '__compound_root__'


def _collect_container_hierarchy(els: list, node_ids: list[str]) -> dict | None:
    """Build rooted container hierarchy for compound cluster-aware DAG layout."""
    layable_set = set(node_ids)
    zone_elems: dict[str, dict] = {}
    zone_order: list[str] = []
    direct_contains: dict[str, list[str]] = {}

    for idx, e in enumerate(els or ()):
        if isinstance(e, dict) and _is_contains_container(e) and isinstance(e.get('contains'), list) and e['contains']:
            zid = e.get('id') or f'__zone_{idx}'
            if zid in zone_elems:
                continue
            zone_elems[zid] = e
            zone_order.append(zid)
            direct_contains[zid] = [k for k in e['contains'] if isinstance(k, str)]

    if not zone_order:
        return None

    # Resolve transitive layable leaf descendants for each container (cycle-safe)
    zone_leaves: dict[str, set[str]] = {}
    visiting: set[str] = set()

    def _resolve_leaves(zid: str) -> set[str]:
        if zid in zone_leaves:
            return zone_leaves[zid]
        if zid in visiting:
            return set()
        visiting.add(zid)
        leaves: set[str] = set()
        for k in direct_contains.get(zid, ()):
            if k in layable_set:
                leaves.add(k)
            elif k in zone_elems:
                leaves |= _resolve_leaves(k)
        visiting.discard(zid)
        zone_leaves[zid] = leaves
        return leaves

    for zid in zone_order:
        _resolve_leaves(zid)

    # Keep only containers that wrap at least one layable node
    active_zones = [zid for zid in zone_order if zone_leaves.get(zid)]
    if not active_zones:
        return None
    active_set = set(active_zones)

    # Identify disjoint container pairs (must never overlap each other)
    disjoint_pairs: list[tuple[str, str]] = []
    for i in range(len(active_zones)):
        z1 = active_zones[i]
        l1 = zone_leaves[z1]
        for j in range(i + 1, len(active_zones)):
            z2 = active_zones[j]
            l2 = zone_leaves[z2]
            if l1.isdisjoint(l2):
                disjoint_pairs.append((z1, z2))

    # Build strict tree parent for each container (smallest strict superset container, else root)
    z_rank = {zid: i for i, zid in enumerate(active_zones)}
    parent_of: dict[str, str] = {}
    for zid in active_zones:
        l_cur = zone_leaves[zid]
        cands = []
        for other in active_zones:
            if other == zid:
                continue
            l_oth = zone_leaves[other]
            is_direct_parent = zid in direct_contains.get(other, ())
            if is_direct_parent or (l_cur < l_oth) or (l_cur == l_oth and is_direct_parent):
                cands.append((len(l_oth), 0 if is_direct_parent else 1, z_rank[other], other))
        parent_of[zid] = min(cands)[3] if cands else _COMPOUND_ROOT

    # Guard against accidental cycles in parent_of
    for zid in active_zones:
        seen = {zid}
        cur = parent_of[zid]
        while cur != _COMPOUND_ROOT:
            if cur in seen:
                parent_of[zid] = _COMPOUND_ROOT
                break
            seen.add(cur)
            cur = parent_of.get(cur, _COMPOUND_ROOT)

    # Assign each layable node to its deepest (smallest-cardinality) containing container
    owner_of: dict[str, str] = {}
    for nid in node_ids:
        holders = [
            (len(zone_leaves[zid]), z_rank[zid], zid)
            for zid in active_zones
            if nid in zone_leaves[zid]
        ]
        owner_of[nid] = min(holders)[2] if holders else _COMPOUND_ROOT

    # Direct ordered children of each container (both sub-containers and direct leaf nodes)
    children_of: dict[str, list[str]] = defaultdict(list)
    # Order items inside each parent by earliest leaf order in spec
    node_pos = {nid: i for i, nid in enumerate(node_ids)}
    item_order: dict[str, int] = dict(node_pos)
    for zid in active_zones:
        item_order[zid] = min((node_pos[n] for n in zone_leaves[zid]), default=len(node_ids) + z_rank[zid])

    for zid in active_zones:
        children_of[parent_of[zid]].append(zid)
    for nid in node_ids:
        children_of[owner_of[nid]].append(nid)
    for pid in list(children_of.keys()):
        children_of[pid].sort(key=lambda it: (item_order.get(it, 0), 0 if it in active_set else 1, it))

    return {
        'active_zones': active_zones,
        'active_set': active_set,
        'zone_elems': zone_elems,
        'zone_leaves': zone_leaves,
        'disjoint_pairs': disjoint_pairs,
        'parent_of': parent_of,
        'owner_of': owner_of,
        'children_of': dict(children_of),
        'item_order': item_order,
    }


def _has_zone_overlap(
    els: list,
    placed_full: dict[str, tuple[float, float, float, float]],
    hierarchy: dict | None,
    *,
    margin: float = 4.0,
) -> bool:
    """Return True if any disjoint auto-fit containers overlap, or any outside node intrudes into a container."""
    if not hierarchy or not placed_full:
        return False
    zone_boxes = _compute_zone_bboxes(els, placed_full)
    if not zone_boxes:
        return False

    for z1, z2 in hierarchy['disjoint_pairs']:
        b1 = zone_boxes.get(z1)
        b2 = zone_boxes.get(z2)
        if b1 is not None and b2 is not None and _boxes_overlap(b1, b2, margin=margin):
            return True

    for zid in hierarchy['active_zones']:
        zb = zone_boxes.get(zid)
        if zb is None:
            continue
        inside = hierarchy['zone_leaves'][zid]
        for nid, nb in placed_full.items():
            if nid not in inside and _boxes_overlap(zb, nb, margin=margin):
                return True
    return False


def _place_compound_clusters(
    hierarchy: dict,
    geom: dict[str, dict],
    node_map: dict[str, dict],
    pinned_ids: set[str],
    edge_pairs: list[tuple[str, str]],
    labeled_edges: list[tuple[str, str, str, float, bool, bool]],
    *,
    is_lr: bool,
    base_rank_gap: float,
    node_gap: float,
    pad: float,
    align: str,
    label_aware: bool,
):
    """Recursive bottom-up compound cluster-aware Sugiyama placement.

    Treats every auto-fit container (`frame`, `cloudzone`, `k8s`, `state`, `c4`) as a compound
    supernode whose exact auto-fit dimensions (including padding and header width) are respected
    during parent ranking and packing, guaranteeing zero bounding-box overlap between disjoint
    containers and zero intrusion of outside nodes into any container.
    """
    active_set = hierarchy['active_set']
    zone_elems = hierarchy['zone_elems']
    zone_leaves = hierarchy['zone_leaves']
    children_of = hierarchy['children_of']
    item_order = hierarchy['item_order']

    # Memoized layout result per container: (outer_w, outer_h, rel_leaf_boxes, rel_leaf_coords)
    # where rel_leaf_boxes[nid] = (x0, y0, x1, y1) relative to container outer top-left (0, 0)
    sub_cache: dict[str, tuple[float, float, dict[str, tuple[float, float, float, float]]]] = {}

    def _layout_container(cid: str) -> tuple[float, float, dict[str, tuple[float, float, float, float]]]:
        if cid in sub_cache:
            return sub_cache[cid]

        items = list(children_of.get(cid, ()))
        if not items:
            sub_cache[cid] = (0.0, 0.0, {})
            return sub_cache[cid]

        # 1. Recursively lay out child containers first and gather exact item dimensions
        item_size: dict[str, tuple[float, float]] = {}
        item_rel_leaves: dict[str, dict[str, tuple[float, float, float, float]]] = {}
        desc_to_item: dict[str, str] = {}
        for it in items:
            if it in active_set:
                sw, sh, s_leaves = _layout_container(it)
                item_size[it] = (sw, sh)
                item_rel_leaves[it] = s_leaves
                for lf in zone_leaves[it]:
                    desc_to_item[lf] = it
            else:
                g = geom[it]
                item_size[it] = (g['fw'], g['fh'])
                item_rel_leaves[it] = {it: (0.0, 0.0, g['fw'], g['fh'])}
                desc_to_item[it] = it

        # 2. Lift edges & labeled edges to direct items of `cid`
        edge_counts: dict[tuple[str, str], int] = defaultdict(int)
        lifted_edge_pairs: list[tuple[str, str]] = []
        for u, v in edge_pairs:
            iu = desc_to_item.get(u)
            iv = desc_to_item.get(v)
            if iu and iv and iu != iv:
                edge_counts[(iu, iv)] += 1
                lifted_edge_pairs.append((iu, iv))

        local_edges: list[tuple[str, str]] = []
        seen_unordered: set[tuple[str, str]] = set()
        for (a_it, b_it), cnt_ab in list(edge_counts.items()):
            pair_key = (a_it, b_it) if a_it < b_it else (b_it, a_it)
            if pair_key in seen_unordered:
                continue
            seen_unordered.add(pair_key)
            cnt_ba = edge_counts.get((b_it, a_it), 0)
            if cnt_ab > 0 and cnt_ba == 0:
                local_edges.append((a_it, b_it))
            elif cnt_ba > 0 and cnt_ab == 0:
                local_edges.append((b_it, a_it))
            else:
                # Bidirectional cross-edges: stack sibling containers in parallel (same rank),
                # while keeping leaf-to-leaf cycles for DFS cycle-breaking.
                if a_it in active_set and b_it in active_set:
                    continue
                if cnt_ab >= cnt_ba:
                    local_edges.append((a_it, b_it))
                    local_edges.append((b_it, a_it))
                else:
                    local_edges.append((b_it, a_it))
                    local_edges.append((a_it, b_it))

        lifted_labeled: list[tuple[str, str, str, float, bool, bool]] = []
        for u, v, txt, sz, is_bidir, is_pill in labeled_edges:
            iu = desc_to_item.get(u)
            iv = desc_to_item.get(v)
            if iu and iv and iu != iv:
                lifted_labeled.append((iu, iv, txt, sz, is_bidir, is_pill))

        # 3. Boundary flow bias & Sugiyama / compact shelf placement (inspired by prompt2aws p2a-layout)
        ext_in: dict[str, int] = defaultdict(int)
        ext_out: dict[str, int] = defaultdict(int)
        if cid != _COMPOUND_ROOT:
            for u, v in edge_pairs:
                iu = desc_to_item.get(u)
                iv = desc_to_item.get(v)
                if iu is None and iv is not None:
                    ext_in[iv] += 1
                elif iu is not None and iv is None:
                    ext_out[iu] += 1

        def _flow_bucket(it: str) -> int:
            ein, eout = ext_in.get(it, 0), ext_out.get(it, 0)
            if ein > 0 and eout == 0:
                return 0
            if eout > 0 and ein == 0:
                return 2
            return 1

        raw_order = {it: item_order.get(it, i) for i, it in enumerate(items)}
        flow_sorted_items = sorted(items, key=lambda it: (_flow_bucket(it), raw_order[it]))
        local_order = {it: idx for idx, it in enumerate(flow_sorted_items)}
        local_dag, _ = _break_cycles_dfs(flow_sorted_items, local_edges)

        def _pack_items_shelf(shelf_items: list[str], y_start: float) -> dict[str, tuple[float, float]]:
            """Pack unlinked items onto compact ~1.2:1 horizontal shelves (pure bounding-box math)."""
            gx_s = max(node_gap, 44.0)
            gy_s = max(node_gap * 0.85, 38.0)
            max_iw = max((item_size[it][0] for it in shelf_items), default=0.0)
            eff_gxs = {it: (max(gx_s, 56.0) if it in active_set else gx_s) for it in shelf_items}
            tot_area = sum((item_size[it][0] + eff_gxs[it]) * (item_size[it][1] + gy_s) for it in shelf_items)
            ratio = 1.2 if len(shelf_items) >= 4 else 1.5
            target_w = max(max_iw, math.sqrt(max(1.0, tot_area * ratio)))
            pos_out: dict[str, tuple[float, float]] = {}
            cur_x = 0.0
            cur_y = y_start
            row_h = 0.0
            for it in shelf_items:
                iw, ih = item_size[it]
                eff_gx = eff_gxs[it]
                if cur_x > 0.0 and cur_x + iw > target_w:
                    cur_x = 0.0
                    cur_y += row_h + gy_s
                    row_h = 0.0
                pos_out[it] = (cur_x, cur_y)
                row_h = max(row_h, ih)
                cur_x += iw + eff_gx
            return pos_out

        local_pos: dict[str, tuple[float, float]] = {}
        comp_cross_offset = 0.0
        comp_gap = max(node_gap + 36.0, 64.0)

        if not local_edges and cid != _COMPOUND_ROOT and len(flow_sorted_items) >= 4:
            # Compact ~1.2:1 shelf grid for multi-service AWS zones with no internal edges
            local_pos.update(_pack_items_shelf(flow_sorted_items, 0.0))
            comp_plans_loc = []
            shelf_singletons: list[str] = []
        elif local_edges:
            comps = _connected_components(flow_sorted_items, local_edges, {})
            # Separate multi-node DAG components from >= 3 isolated singletons inside a container
            connected_comps = [c for c in comps if len(c) > 1]
            singleton_comps = [c[0] for c in comps if len(c) == 1]
            if cid != _COMPOUND_ROOT and connected_comps and len(singleton_comps) >= 3:
                active_comps = connected_comps
                shelf_singletons = singleton_comps
            else:
                active_comps = comps
                shelf_singletons = []
            comp_plans_loc = []
            for comp in active_comps:
                cset = set(comp)
                cdag = [(u, v) for u, v in local_dag if u in cset and v in cset]
                crk = _assign_ranks(comp, cdag, local_order)
                clays = _minimize_crossings(comp, crk, cdag, local_order, {}, passes=6)
                comp_plans_loc.append((clays, crk))
        else:
            # Small edgeless container (<= 3 items) or root: single clean rank ordered by boundary flow
            comp_plans_loc = [([list(flow_sorted_items)], {it: 0 for it in flow_sorted_items})]
            shelf_singletons = []

        # 4. Compute exact non-overlapping local item top-left coordinates `(lx, ly)`
        for clays, crk in comp_plans_loc:
            n_ranks = len(clays)
            rank_primary: list[float] = []
            rank_cross_spans: list[float] = []
            rank_inner_gaps: list[list[float]] = []

            for lay in clays:
                if not lay:
                    rank_primary.append(0.0)
                    rank_cross_spans.append(0.0)
                    rank_inner_gaps.append([])
                    continue
                rp = max((item_size[it][0] if is_lr else item_size[it][1]) for it in lay)
                rank_primary.append(rp)
                gaps_r: list[float] = []
                tot_c = 0.0
                for idx_i, it in enumerate(lay):
                    tot_c += item_size[it][1] if is_lr else item_size[it][0]
                    if idx_i < len(lay) - 1:
                        nxt_it = lay[idx_i + 1]
                        is_zone_adj = (it in active_set) or (nxt_it in active_set)
                        g_val = max(node_gap, 56.0) if is_zone_adj else node_gap
                        gaps_r.append(g_val)
                        tot_c += g_val
                rank_cross_spans.append(tot_c)
                rank_inner_gaps.append(gaps_r)

            max_cross = max(rank_cross_spans, default=0.0)
            b_gaps = _compute_boundary_rank_gaps(
                lifted_labeled, crk, n_ranks, base_rank_gap,
                is_lr=is_lr, enabled=label_aware, edge_pairs=lifted_edge_pairs,
            )
            rank_pos = [0.0]
            for r in range(1, n_ranks):
                has_zone_boundary = any(it in active_set for it in clays[r - 1]) or any(it in active_set for it in clays[r])
                rg = b_gaps[r - 1]
                if has_zone_boundary:
                    rg = max(rg, min(base_rank_gap, 76.0) if base_rank_gap < 76.0 else max(rg, 68.0))
                rank_pos.append(rank_pos[-1] + rank_primary[r - 1] + rg)

            for r, lay in enumerate(clays):
                span = rank_cross_spans[r]
                if align == 'start':
                    c_cur = comp_cross_offset
                elif align == 'end':
                    c_cur = comp_cross_offset + (max_cross - span)
                else:
                    c_cur = comp_cross_offset + (max_cross - span) / 2.0
                for idx_i, it in enumerate(lay):
                    iw, ih = item_size[it]
                    if is_lr:
                        ix = rank_pos[r] + (rank_primary[r] - iw) / 2.0
                        iy = c_cur
                    else:
                        ix = c_cur
                        iy = rank_pos[r] + (rank_primary[r] - ih) / 2.0
                    local_pos[it] = (ix, iy)
                    c_cur += (ih if is_lr else iw) + (rank_inner_gaps[r][idx_i] if idx_i < len(lay) - 1 else 0.0)

            comp_cross_offset += max_cross + comp_gap

        if shelf_singletons:
            y_base = max((pos[1] + item_size[k][1] for k, pos in local_pos.items()), default=0.0)
            y_shelf = (y_base + max(node_gap, 48.0)) if local_pos else 0.0
            local_pos.update(_pack_items_shelf(shelf_singletons, y_shelf))

        # 5. Shift child leaf boxes into `cid`'s coordinate frame and wrap with `cid`'s auto-fit padding
        raw_leaves: dict[str, tuple[float, float, float, float]] = {}
        item_boxes: list[tuple[float, float, float, float]] = []
        for it in items:
            ox, oy = local_pos[it]
            iw, ih = item_size[it]
            item_boxes.append((ox, oy, ox + iw, oy + ih))
            for lf, (lx0, ly0, lx1, ly1) in item_rel_leaves[it].items():
                raw_leaves[lf] = (ox + lx0, oy + ly0, ox + lx1, oy + ly1)

        min_x = min(b[0] for b in item_boxes)
        min_y = min(b[1] for b in item_boxes)
        max_x = max(b[2] for b in item_boxes)
        max_y = max(b[3] for b in item_boxes)

        if cid == _COMPOUND_ROOT:
            origin_x, origin_y = min_x, min_y
            out_w = max_x - min_x
            out_h = max_y - min_y
        else:
            pl, pr, pt, pb, min_head_w = _compute_container_metrics(zone_elems[cid])
            fx = min_x - pl
            fy = min_y - pt
            fw = (max_x + pr) - fx
            fh = (max_y + pb) - fy
            if fw < min_head_w:
                cx_f = fx + fw / 2.0
                fw = min_head_w
                fx = cx_f - fw / 2.0
            origin_x, origin_y = fx, fy
            out_w, out_h = fw, fh

        shifted_leaves = {
            lf: (b[0] - origin_x, b[1] - origin_y, b[2] - origin_x, b[3] - origin_y)
            for lf, b in raw_leaves.items()
        }
        sub_cache[cid] = (out_w, out_h, shifted_leaves)
        return sub_cache[cid]

    _, _, root_leaves = _layout_container(_COMPOUND_ROOT)

    coords: dict[str, tuple[float, float]] = {}
    placed_full: dict[str, tuple[float, float, float, float]] = {}
    for nid, (lx0, ly0, lx1, ly1) in root_leaves.items():
        g = geom[nid]
        if nid in pinned_ids:
            if node_map[nid].get('t') == 'group':
                px, py = float(node_map[nid]['dx']), float(node_map[nid]['dy'])
            else:
                px, py = float(node_map[nid]['x']), float(node_map[nid]['y'])
            placed_full[nid] = (px - g['left_over'], py - g['top_over'],
                                px - g['left_over'] + g['fw'], py - g['top_over'] + g['fh'])
            continue
        dx_nudge = float(node_map[nid].get('dx', 0)) if node_map[nid].get('t') != 'group' else 0.0
        dy_nudge = float(node_map[nid].get('dy', 0)) if node_map[nid].get('t') != 'group' else 0.0
        fx = pad + lx0 + dx_nudge
        fy = pad + ly0 + dy_nudge
        nx = fx + g['left_over']
        ny = fy + g['top_over']
        coords[nid] = (round(nx, 2), round(ny, 2))
        placed_full[nid] = (fx, fy, fx + g['fw'], fy + g['fh'])

    return coords, placed_full


def _assign_compound_edge_hints(
    out: list,
    placed_full: dict[str, tuple[float, float, float, float]],
    *,
    is_lr: bool,
) -> None:
    """Assign clean geometric `fromSide`/`toSide`/`route`/`elbow` hints after compound cluster placement."""
    def _poly_obstructed(pts: list[tuple[float, float]], u_id: str, v_id: str) -> bool:
        for wid, ob in placed_full.items():
            if wid == u_id or wid == v_id:
                continue
            for k in range(len(pts) - 1):
                if _segment_crosses_box(pts[k], pts[k + 1], ob, margin=8.0):
                    return True
        return False

    for e in out:
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t in ('arrow', 'pair'):
            u, v = e.get('from'), e.get('to')
            if u not in placed_full or v not in placed_full or u == v:
                continue
            if any(k in e for k in ('route', 'bend', 'fromSide', 'toSide')):
                continue
            bu, bv = placed_full[u], placed_full[v]
            ucx, ucy = (bu[0] + bu[2]) / 2.0, (bu[1] + bu[3]) / 2.0
            vcx, vcy = (bv[0] + bv[2]) / 2.0, (bv[1] + bv[3]) / 2.0
            if is_lr:
                if bv[0] >= bu[2] - 4.0:
                    e['fromSide'], e['toSide'] = 'right', 'left'
                    mx = (bu[2] + bv[0]) / 2.0
                    cand = [(bu[2], ucy), (mx, ucy), (mx, vcy), (bv[0], vcy)] if abs(vcy - ucy) > 10.0 else [(bu[2], ucy), (bv[0], vcy)]
                    if _poly_obstructed(cand, u, v):
                        e['_spread_from'] = True
                        e['_spread_to'] = True
                        e['route'] = 'auto'
                        e.setdefault('elbow', True)
                    elif abs(vcy - ucy) > 10.0:
                        e['route'] = 'hvh'
                        e.setdefault('elbow', True)
                elif bu[0] >= bv[2] - 4.0:
                    e['fromSide'], e['toSide'] = 'left', 'right'
                    e['_spread_from'] = True
                    e['_spread_to'] = True
                    e['route'] = 'auto'
                    e.setdefault('elbow', True)
                else:
                    if vcy >= ucy:
                        e['fromSide'], e['toSide'] = 'bottom', 'top'
                        my = (bu[3] + bv[1]) / 2.0
                        cand = [(ucx, bu[3]), (ucx, my), (vcx, my), (vcx, bv[1])] if abs(vcx - ucx) > 10.0 else [(ucx, bu[3]), (vcx, bv[1])]
                    else:
                        e['fromSide'], e['toSide'] = 'top', 'bottom'
                        my = (bu[1] + bv[3]) / 2.0
                        cand = [(ucx, bu[1]), (ucx, my), (vcx, my), (vcx, bv[3])] if abs(vcx - ucx) > 10.0 else [(ucx, bu[1]), (vcx, bv[3])]
                    if _poly_obstructed(cand, u, v):
                        e['_spread_from'] = True
                        e['_spread_to'] = True
                        e['route'] = 'auto'
                        e.setdefault('elbow', True)
                    elif abs(vcx - ucx) > 10.0:
                        e['route'] = 'vhv'
                        e.setdefault('elbow', True)
            else:
                if bv[1] >= bu[3] - 4.0:
                    e['fromSide'], e['toSide'] = 'bottom', 'top'
                    my = (bu[3] + bv[1]) / 2.0
                    cand = [(ucx, bu[3]), (ucx, my), (vcx, my), (vcx, bv[1])] if abs(vcx - ucx) > 10.0 else [(ucx, bu[3]), (vcx, bv[1])]
                    if _poly_obstructed(cand, u, v):
                        e['_spread_from'] = True
                        e['_spread_to'] = True
                        e['route'] = 'auto'
                        e.setdefault('elbow', True)
                    elif abs(vcx - ucx) > 10.0:
                        e['route'] = 'vhv'
                        e.setdefault('elbow', True)
                elif bu[1] >= bv[3] - 4.0:
                    e['fromSide'], e['toSide'] = 'top', 'bottom'
                    e['_spread_from'] = True
                    e['_spread_to'] = True
                    e['route'] = 'auto'
                    e.setdefault('elbow', True)
                else:
                    if vcx >= ucx:
                        e['fromSide'], e['toSide'] = 'right', 'left'
                        mx = (bu[2] + bv[0]) / 2.0
                        cand = [(bu[2], ucy), (mx, ucy), (mx, vcy), (bv[0], vcy)] if abs(vcy - ucy) > 10.0 else [(bu[2], ucy), (bv[0], vcy)]
                    else:
                        e['fromSide'], e['toSide'] = 'left', 'right'
                        mx = (bu[0] + bv[2]) / 2.0
                        cand = [(bu[0], ucy), (mx, ucy), (mx, vcy), (bv[2], vcy)] if abs(vcy - ucy) > 10.0 else [(bu[0], ucy), (bv[2], vcy)]
                    if _poly_obstructed(cand, u, v):
                        e['_spread_from'] = True
                        e['_spread_to'] = True
                        e['route'] = 'auto'
                        e.setdefault('elbow', True)
                    elif abs(vcy - ucy) > 10.0:
                        e['route'] = 'hvh'
                        e.setdefault('elbow', True)
        elif t == 'fanout':
            u = e.get('from')
            if u in placed_full:
                e.setdefault('dir', 'right' if is_lr else 'down')
                e.setdefault('elbow', True)
        elif t == 'fanin':
            v = e.get('to')
            if v in placed_full:
                e.setdefault('dir', 'right' if is_lr else 'down')
                e.setdefault('elbow', True)


def _apply_radial_layout(
    out: list,
    prep: dict,
    layout_cfg: dict,
    apply_coords_fn,
    place_overlays_fn,
) -> list:
    """Place root/highest-degree hub at center and lay out BFS depth rings evenly around concentric circles."""
    node_map = prep['node_map']
    node_ids = prep['node_ids']
    pinned_ids = prep['pinned_ids']
    geom = prep['geom']
    edge_pairs = prep['edge_pairs']

    pad = float(layout_cfg['pad'])
    node_gap = float(layout_cfg['nodeGap'])
    radius = float(layout_cfg.get('radius', 220.0))
    ring_gap = float(layout_cfg.get('ringGap', 160.0))
    start_angle_rad = math.radians(float(layout_cfg.get('startAngle', -90.0)))
    order_idx = {nid: i for i, nid in enumerate(node_ids)}

    # Build undirected adjacency & degree counts
    undir: dict[str, list[str]] = defaultdict(list)
    seen_undir: set[tuple[str, str]] = set()
    in_deg: dict[str, int] = {nid: 0 for nid in node_ids}
    out_deg: dict[str, int] = {nid: 0 for nid in node_ids}
    for u, v in edge_pairs:
        if u not in node_map or v not in node_map or u == v:
            continue
        out_deg[u] += 1
        in_deg[v] += 1
        pair = (u, v) if u < v else (v, u)
        if pair not in seen_undir:
            seen_undir.add(pair)
            undir[u].append(v)
            undir[v].append(u)
    for nid in node_ids:
        undir[nid].sort(key=lambda x: order_idx[x])

    # Choose center hub: explicit `center` id if present, else highest total degree (root tie-break)
    explicit_center = layout_cfg.get('center')
    if explicit_center and explicit_center in node_map:
        center_id = explicit_center
    else:
        center_id = max(
            node_ids,
            key=lambda n: (in_deg[n] + out_deg[n], -in_deg[n], out_deg[n], -order_idx[n]),
        )

    # Partition nodes into BFS depth rings starting from `center_id`
    depth: dict[str, int] = {center_id: 0}
    q = deque([center_id])
    while q:
        cur = q.popleft()
        for nb in undir[cur]:
            if nb not in depth:
                depth[nb] = depth[cur] + 1
                q.append(nb)

    max_d = max(depth.values(), default=0)
    rings: list[list[str]] = [[] for _ in range(max_d + 1)]
    for nid in node_ids:
        if nid in depth:
            rings[depth[nid]].append(nid)
    unreachable = [nid for nid in node_ids if nid not in depth]
    if unreachable:
        rings.append(unreachable)

    # Place ring 0 at origin (0, 0), then each concentric ring d >= 1 collision-free
    centers: dict[str, tuple[float, float]] = {center_id: (0.0, 0.0)}
    node_angle: dict[str, float] = {center_id: start_angle_rad}
    ring_radii: list[float] = [0.0]

    def _box_at(nid: str, cx: float, cy: float) -> tuple[float, float, float, float]:
        fw, fh = geom[nid]['fw'], geom[nid]['fh']
        return (cx - fw * 0.5, cy - fh * 0.5, cx + fw * 0.5, cy + fh * 0.5)

    placed_raw: dict[str, tuple[float, float, float, float]] = {
        center_id: _box_at(center_id, 0.0, 0.0),
    }
    min_clear = max(8.0, min(18.0, node_gap * 0.45))

    for d in range(1, len(rings)):
        ring = list(rings[d])
        if not ring:
            ring_radii.append(ring_radii[-1])
            continue

        # Order nodes in ring d >= 2 by circular mean angle of already-placed neighbors in ring d - 1
        if d >= 2:
            prev_set = set(rings[d - 1])

            def _ring_sort_key(nid: str) -> tuple[float, int]:
                angs = [node_angle[nb] for nb in undir[nid] if nb in prev_set and nb in node_angle]
                if not angs:
                    return (1e9, order_idx[nid])
                mx = sum(math.cos(a) for a in angs)
                my = sum(math.sin(a) for a in angs)
                ang = math.atan2(my, mx) - start_angle_rad
                ang = ang % (2.0 * math.pi)
                return (round(ang, 6), order_idx[nid])

            ring.sort(key=_ring_sort_key)

        prev_ring = rings[d - 1]
        prev_r = ring_radii[-1]
        max_half_prev = max((0.5 * math.hypot(geom[n]['fw'], geom[n]['fh']) for n in prev_ring), default=0.0)
        max_half_cur = max((0.5 * math.hypot(geom[n]['fw'], geom[n]['fh']) for n in ring), default=0.0)
        nom_r = radius if d == 1 else (prev_r + ring_gap)
        min_radial = prev_r + max_half_prev + max_half_cur + max(20.0, node_gap * 0.5)
        r_cur = max(nom_r, min_radial)

        k = len(ring)
        if k >= 2:
            circum = sum(max(geom[n]['fw'], geom[n]['fh']) + node_gap for n in ring)
            r_cur = max(r_cur, circum / (2.0 * math.pi))

        # Guarantee exact zero overlap with inner rings and within ring `d`
        ring_boxes: dict[str, tuple[float, float, float, float]] = {}
        ring_centers: dict[str, tuple[float, float]] = {}
        ring_angles: dict[str, float] = {}
        for _attempt in range(18):
            ring_boxes.clear()
            ring_centers.clear()
            ring_angles.clear()
            for idx_i, nid in enumerate(ring):
                theta = start_angle_rad + (2.0 * math.pi * idx_i) / float(k)
                cx = r_cur * math.cos(theta)
                cy = r_cur * math.sin(theta)
                ring_centers[nid] = (cx, cy)
                ring_angles[nid] = theta
                ring_boxes[nid] = _box_at(nid, cx, cy)

            collides = False
            # Intra-ring overlap check
            for i in range(k):
                bi = ring_boxes[ring[i]]
                for j in range(i + 1, k):
                    if _boxes_overlap(bi, ring_boxes[ring[j]], margin=min_clear):
                        collides = True
                        break
                if collides:
                    break
            # Cross-ring overlap check against already-placed inner rings
            if not collides:
                for nid_r, br in ring_boxes.items():
                    for _pid, bp in placed_raw.items():
                        if _boxes_overlap(br, bp, margin=min_clear):
                            collides = True
                            break
                    if collides:
                        break
            if not collides:
                break
            r_cur = r_cur * 1.14 + 10.0

        ring_radii.append(r_cur)
        centers.update(ring_centers)
        node_angle.update(ring_angles)
        placed_raw.update(ring_boxes)

    # Shift all unpinned boxes so min_x == pad and min_y == pad
    unpinned_boxes = [placed_raw[nid] for nid in node_ids if nid not in pinned_ids and nid in placed_raw]
    if unpinned_boxes:
        shift_x = pad - min(b[0] for b in unpinned_boxes)
        shift_y = pad - min(b[1] for b in unpinned_boxes)
    else:
        shift_x, shift_y = 0.0, 0.0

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
        bx0, by0, bx1, by1 = placed_raw[nid]
        dx_nudge = float(node_map[nid].get('dx', 0)) if node_map[nid].get('t') != 'group' else 0.0
        dy_nudge = float(node_map[nid].get('dy', 0)) if node_map[nid].get('t') != 'group' else 0.0
        fx = bx0 + shift_x + dx_nudge
        fy = by0 + shift_y + dy_nudge
        coords[nid] = (round(fx + g['left_over'], 2), round(fy + g['top_over'], 2))
        placed_full[nid] = (fx, fy, fx + g['fw'], fy + g['fh'])

    apply_coords_fn(coords)

    # Route obstructed chords around intermediate boxes while keeping unobstructed spokes straight
    for e in out:
        if not isinstance(e, dict) or e.get('t') not in ('arrow', 'pair'):
            continue
        u, v = e.get('from'), e.get('to')
        if u not in placed_full or v not in placed_full or u == v:
            continue
        if any(k in e for k in ('route', 'bend', 'fromSide', 'toSide')):
            continue
        bu, bv = placed_full[u], placed_full[v]
        p_u = ((bu[0] + bu[2]) / 2.0, (bu[1] + bu[3]) / 2.0)
        p_v = ((bv[0] + bv[2]) / 2.0, (bv[1] + bv[3]) / 2.0)
        if any(_segment_crosses_box(p_u, p_v, ob, margin=6.0) for wid, ob in placed_full.items() if wid != u and wid != v):
            e['route'] = 'auto'
            e.setdefault('elbow', True)

    place_overlays_fn(placed_full, is_lr_flag=False, back_lanes=0)
    return out


def _apply_grid_layout(
    out: list,
    prep: dict,
    layout_cfg: dict,
    apply_coords_fn,
    place_overlays_fn,
) -> list:
    """Arrange layable nodes in a balanced `cols`-column grid with uniform column widths & row heights."""
    node_map = prep['node_map']
    node_ids = prep['node_ids']
    pinned_ids = prep['pinned_ids']
    geom = prep['geom']

    pad = float(layout_cfg['pad'])
    align = layout_cfg['align']
    gap_x = float(layout_cfg.get('gapX', _DEFAULT_GRID_GAP_X))
    gap_y = float(layout_cfg.get('gapY', _DEFAULT_GRID_GAP_Y))
    cols_cfg = layout_cfg.get('cols')

    coords: dict[str, tuple[float, float]] = {}
    placed_full: dict[str, tuple[float, float, float, float]] = {}
    grid_pos: dict[str, tuple[int, int]] = {}

    unpinned = [nid for nid in node_ids if nid not in pinned_ids]
    for nid in pinned_ids:
        g = geom[nid]
        if node_map[nid].get('t') == 'group':
            px, py = float(node_map[nid]['dx']), float(node_map[nid]['dy'])
        else:
            px, py = float(node_map[nid]['x']), float(node_map[nid]['y'])
        placed_full[nid] = (px - g['left_over'], py - g['top_over'],
                            px - g['left_over'] + g['fw'], py - g['top_over'] + g['fh'])

    if unpinned:
        n = len(unpinned)
        cols = int(cols_cfg) if cols_cfg is not None else max(1, math.ceil(math.sqrt(n)))
        cell_w = max(geom[nid]['fw'] for nid in unpinned)
        cell_h = max(geom[nid]['fh'] for nid in unpinned)

        for idx, nid in enumerate(unpinned):
            r, c = divmod(idx, cols)
            grid_pos[nid] = (r, c)
            g = geom[nid]
            cell_x = pad + c * (cell_w + gap_x)
            cell_y = pad + r * (cell_h + gap_y)
            if align == 'start':
                fx, fy = cell_x, cell_y
            elif align == 'end':
                fx, fy = cell_x + (cell_w - g['fw']), cell_y + (cell_h - g['fh'])
            else:
                fx, fy = cell_x + (cell_w - g['fw']) * 0.5, cell_y + (cell_h - g['fh']) * 0.5
            dx_nudge = float(node_map[nid].get('dx', 0)) if node_map[nid].get('t') != 'group' else 0.0
            dy_nudge = float(node_map[nid].get('dy', 0)) if node_map[nid].get('t') != 'group' else 0.0
            fx += dx_nudge
            fy += dy_nudge
            coords[nid] = (round(fx + g['left_over'], 2), round(fy + g['top_over'], 2))
            placed_full[nid] = (fx, fy, fx + g['fw'], fy + g['fh'])

    apply_coords_fn(coords)

    # Clean default routing hints for edges between grid cells
    for e in out:
        if not isinstance(e, dict) or e.get('t') not in ('arrow', 'pair'):
            continue
        u, v = e.get('from'), e.get('to')
        if u not in placed_full or v not in placed_full or u == v:
            continue
        if any(k in e for k in ('route', 'bend', 'fromSide', 'toSide')):
            continue
        if u in grid_pos and v in grid_pos:
            ru, cu = grid_pos[u]
            rv, cv = grid_pos[v]
            if ru == rv and abs(cu - cv) == 1:
                e['fromSide'], e['toSide'] = ('right', 'left') if cv > cu else ('left', 'right')
                continue
            if cu == cv and abs(ru - rv) == 1:
                e['fromSide'], e['toSide'] = ('bottom', 'top') if rv > ru else ('top', 'bottom')
                continue
        bu, bv = placed_full[u], placed_full[v]
        p_u = ((bu[0] + bu[2]) / 2.0, (bu[1] + bu[3]) / 2.0)
        p_v = ((bv[0] + bv[2]) / 2.0, (bv[1] + bv[3]) / 2.0)
        if any(_segment_crosses_box(p_u, p_v, ob, margin=6.0) for wid, ob in placed_full.items() if wid != u and wid != v):
            e['route'] = 'auto'
            e.setdefault('elbow', True)

    place_overlays_fn(placed_full, is_lr_flag=False, back_lanes=0)
    return out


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
    is_wide_target = eff_target in ('slide', 'wide', 'og')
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
    return min(88.0, 44.0 + 18.0 * max(0, diff - 1))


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
    edge_pairs: list[tuple[str, str]] | None = None,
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
            labeled_edges, c_rank, n_ranks, base_rank_gap,
            is_lr=is_lr, enabled=label_aware, edge_pairs=edge_pairs,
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


def _should_force_compound(hierarchy: dict | None, edge_pairs: list, pinned_ids: set[str]) -> bool:
    """Return True when compound cluster placement should run upfront (disjoint zones or edgeless shelf zone)."""
    if not hierarchy:
        return False
    has_pinned_in_zone = any(
        nid in pinned_ids
        for leaves in hierarchy['zone_leaves'].values()
        for nid in leaves
    )
    if has_pinned_in_zone:
        return False
    has_edgeless_shelf_zone = not edge_pairs and any(
        len(hierarchy['children_of'].get(zid, ())) >= 4 for zid in hierarchy['active_zones']
    )
    return bool(hierarchy['disjoint_pairs'] or has_edgeless_shelf_zone)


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
        'mode': 'dag-auto', 'rankGap': _DEFAULT_RANK_GAP, 'nodeGap': _DEFAULT_NODE_GAP, 'pad': 24.0,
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

    hierarchy = _collect_container_hierarchy(out, prep['node_ids'])
    has_pinned_in_zone = bool(
        hierarchy and any(
            nid in prep['pinned_ids']
            for leaves in hierarchy['zone_leaves'].values()
            for nid in leaves
        )
    )
    force_compound = _should_force_compound(hierarchy, prep['edge_pairs'], prep['pinned_ids'])

    if force_compound:
        _, pf_lr = _place_compound_clusters(
            hierarchy, prep['geom'], prep['node_map'], prep['pinned_ids'],
            prep['edge_pairs'], prep['labeled_edges'],
            is_lr=True, base_rank_gap=lr_gap, node_gap=lcfg['nodeGap'],
            pad=lcfg['pad'], align=lcfg['align'], label_aware=label_aware,
        )
        _, pf_tb = _place_compound_clusters(
            hierarchy, prep['geom'], prep['node_map'], prep['pinned_ids'],
            prep['edge_pairs'], prep['labeled_edges'],
            is_lr=False, base_rank_gap=tb_gap, node_gap=lcfg['nodeGap'],
            pad=lcfg['pad'], align=lcfg['align'], label_aware=label_aware,
        )
    elif not prep['edge_pairs']:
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
            edge_pairs=prep['edge_pairs'],
        )
        _, pf_tb, _, _, _ = _place_layered_components(
            prep['comp_plans'], prep['geom'], prep['node_map'], prep['pinned_ids'],
            prep['node_zone_sig'], prep['labeled_edges'],
            is_lr=False, base_rank_gap=tb_gap, node_gap=lcfg['nodeGap'],
            pad=lcfg['pad'], align=lcfg['align'], label_aware=label_aware,
            edge_pairs=prep['edge_pairs'],
        )
        if hierarchy and not has_pinned_in_zone:
            if _has_zone_overlap(out, pf_lr, hierarchy):
                _, pf_lr = _place_compound_clusters(
                    hierarchy, prep['geom'], prep['node_map'], prep['pinned_ids'],
                    prep['edge_pairs'], prep['labeled_edges'],
                    is_lr=True, base_rank_gap=lr_gap, node_gap=lcfg['nodeGap'],
                    pad=lcfg['pad'], align=lcfg['align'], label_aware=label_aware,
                )
            if _has_zone_overlap(out, pf_tb, hierarchy):
                _, pf_tb = _place_compound_clusters(
                    hierarchy, prep['geom'], prep['node_map'], prep['pinned_ids'],
                    prep['edge_pairs'], prep['labeled_edges'],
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


def _apply_bento_layout(out: list, layout_cfg: dict) -> list:
    """Arrange top-level elements in a deterministic Apple/Linear-style Bento grid (`colSpan`, `rowSpan`)."""
    cols = max(1, int(layout_cfg.get('cols') or 12))
    gap_x = float(layout_cfg.get('gapX') if layout_cfg.get('gapX') is not None else 18.0)
    gap_y = float(layout_cfg.get('gapY') if layout_cfg.get('gapY') is not None else 18.0)
    pad = float(layout_cfg.get('pad') if layout_cfg.get('pad') is not None else 24.0)
    total_w = float(layout_cfg.get('width') or 1080.0)
    row_h = float(layout_cfg.get('rowH') or 148.0)
    col_w = (total_w - gap_x * (cols - 1)) / cols

    _BENTO_SKIP = frozenset({'arrow', 'line', 'fanout', 'fanin', 'trunk', 'pair', 'callout', 'boundary', 'brace', 'anchor'})
    _RESIZABLE = frozenset({'box', 'card', 'frame', 'cloudzone', 'service', 'node', 'cloudsvc', 'c4', 'k8s', 'code', 'sticky'})

    # Occupancy grid: list of boolean rows of length `cols`
    occ: list[list[bool]] = []

    def _fits(r0: int, c0: int, rs: int, cs: int) -> bool:
        if c0 + cs > cols:
            return False
        for r in range(r0, r0 + rs):
            if r >= len(occ):
                continue
            for c in range(c0, c0 + cs):
                if occ[r][c]:
                    return False
        return True

    def _mark(r0: int, c0: int, rs: int, cs: int) -> None:
        while len(occ) < r0 + rs:
            occ.append([False] * cols)
        for r in range(r0, r0 + rs):
            for c in range(c0, c0 + cs):
                occ[r][c] = True

    for e in out:
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t in _BENTO_SKIP or (t in ('frame', 'cloudzone') and e.get('contains')):
            continue
        if any(k in e for k in VLAY.REL_KEYS):
            continue
        if 'x' in e and 'y' in e and 'colSpan' not in e and 'rowSpan' not in e:
            continue
        cs = max(1, min(cols, int(e.get('colSpan', min(4, cols)))))
        rs = max(1, int(e.get('rowSpan', 1)))
        placed_rc = None
        r = 0
        while placed_rc is None:
            for c in range(0, cols - cs + 1):
                if _fits(r, c, rs, cs):
                    placed_rc = (r, c)
                    break
            if placed_rc is None:
                r += 1
        r0, c0 = placed_rc
        _mark(r0, c0, rs, cs)
        bx = round(pad + c0 * (col_w + gap_x), 2)
        by = round(pad + r0 * (row_h + gap_y), 2)
        bw = round(cs * col_w + (cs - 1) * gap_x, 2)
        bh = round(rs * row_h + (rs - 1) * gap_y, 2)
        e['x'] = bx
        e['y'] = by
        if t in _RESIZABLE:
            e.setdefault('w', bw)
            e.setdefault('h', bh)
        elif t in ('context_window', 'packet', 'comparison'):
            e.setdefault('w', bw)
    return out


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
    """Apply auto-layout (`dag-lr`, `dag-tb`, `dag-auto`, `radial`, or `grid`) to `spec_els`."""
    if not layout_cfg or not spec_els:
        return spec_els

    out = [copy.deepcopy(e) if isinstance(e, dict) else e for e in spec_els]
    mode = layout_cfg['mode']  # 'dag-lr' | 'dag-tb' | 'dag-auto' | 'radial' | 'grid' | 'bento'
    if mode == 'bento':
        return _apply_bento_layout(out, layout_cfg)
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

    # Non-DAG layout modes: `radial` and `grid`
    if mode == 'radial':
        return _apply_radial_layout(out, prep, layout_cfg, _apply_coords, _place_overlays)
    if mode == 'grid':
        return _apply_grid_layout(out, prep, layout_cfg, _apply_coords, _place_overlays)

    # Compound cluster-aware hierarchy check for DAG modes
    hierarchy = _collect_container_hierarchy(out, node_ids)
    has_pinned_in_zone = bool(
        hierarchy and any(
            nid in pinned_ids
            for leaves in hierarchy['zone_leaves'].values()
            for nid in leaves
        )
    )
    force_compound = _should_force_compound(hierarchy, edge_pairs, pinned_ids)

    def _place_dag_orientation(orient_lr: bool, orient_rank_gap: float):
        """Place DAG in one orientation, using compound cluster packing whenever disjoint zones exist or overlap."""
        if force_compound:
            c_c, pf_c = _place_compound_clusters(
                hierarchy, geom, node_map, pinned_ids, edge_pairs, labeled_edges,
                is_lr=orient_lr, base_rank_gap=orient_rank_gap, node_gap=node_gap,
                pad=pad, align=align, label_aware=label_aware,
            )
            return c_c, pf_c, {}, {}, {}, True

        if not edge_pairs:
            c_e, pf_e = _place_edgeless(
                node_ids, geom, node_map, pinned_ids,
                is_lr=orient_lr, rank_gap=orient_rank_gap, pad=pad, align=align,
            )
            if hierarchy and not has_pinned_in_zone and _has_zone_overlap(out, pf_e, hierarchy):
                c_c, pf_c = _place_compound_clusters(
                    hierarchy, geom, node_map, pinned_ids, edge_pairs, labeled_edges,
                    is_lr=orient_lr, base_rank_gap=orient_rank_gap, node_gap=node_gap,
                    pad=pad, align=align, label_aware=label_aware,
                )
                return c_c, pf_c, {}, {}, {}, True
            return c_e, pf_e, {}, {}, {}, False

        c_l, pf_l, gr_l, glp_l, gc_l = _place_layered_components(
            comp_plans, geom, node_map, pinned_ids, node_zone_sig, labeled_edges,
            is_lr=orient_lr, base_rank_gap=orient_rank_gap, node_gap=node_gap,
            pad=pad, align=align, label_aware=label_aware,
            edge_pairs=edge_pairs,
        )
        if hierarchy and not has_pinned_in_zone and _has_zone_overlap(out, pf_l, hierarchy):
            c_c, pf_c = _place_compound_clusters(
                hierarchy, geom, node_map, pinned_ids, edge_pairs, labeled_edges,
                is_lr=orient_lr, base_rank_gap=orient_rank_gap, node_gap=node_gap,
                pad=pad, align=align, label_aware=label_aware,
            )
            return c_c, pf_c, {}, {}, {}, True
        return c_l, pf_l, gr_l, glp_l, gc_l, False

    # Special case: edgeless graph
    if not edge_pairs:
        if mode == 'dag-auto':
            eff_col, eff_max_w, eff_max_h, eff_target = _resolve_target_budget(
                col=col, target=target, layout_cfg=layout_cfg,
            )
            min_fs = _estimate_min_font_size(out)
            tb_gap = rank_gap if rank_gap_explicit else _AUTO_TB_DEFAULT_RANK_GAP
            c_lr, pf_lr, _, _, _, _ = _place_dag_orientation(True, rank_gap)
            c_tb, pf_tb, _, _, _, _ = _place_dag_orientation(False, tb_gap)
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
            coords, placed_full, _, _, _, _ = _place_dag_orientation(is_lr, rank_gap)
        _apply_coords(coords)
        _place_overlays(placed_full, is_lr_flag=is_lr, back_lanes=0)
        return out

    serpentine_grid: dict[str, tuple[int, int]] | None = None
    used_compound = False
    if mode == 'dag-auto':
        eff_col, eff_max_w, eff_max_h, eff_target = _resolve_target_budget(
            col=col, target=target, layout_cfg=layout_cfg,
        )
        min_fs = _estimate_min_font_size(out)
        tb_gap = rank_gap if rank_gap_explicit else _AUTO_TB_DEFAULT_RANK_GAP

        c_lr, pf_lr, gr_lr, glp_lr, gc_lr, cmp_lr = _place_dag_orientation(True, rank_gap)
        c_tb, pf_tb, gr_tb, glp_tb, gc_tb, cmp_tb = _place_dag_orientation(False, tb_gap)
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
        coords, placed_full, global_rank, global_layer_pos, global_comp, used_compound = (
            (c_lr, pf_lr, gr_lr, glp_lr, gc_lr, cmp_lr) if is_lr else (c_tb, pf_tb, gr_tb, glp_tb, gc_tb, cmp_tb)
        )

        # Ultra-long pure chain fallback: fold into 2+ serpentine rows when LR is too wide AND TB is too tall
        scale_lr = min(1.0, eff_col / max(w_lr, 1.0))
        scale_tb = min(1.0, eff_col / max(w_tb, 1.0))
        lr_too_wide = (w_lr > eff_max_w) or (min_fs * scale_lr < _READABLE_FONT_PREF)
        tb_too_tall = (h_tb * scale_tb) > eff_max_h
        has_bus = any(isinstance(e, dict) and e.get('t') in ('fanout', 'fanin') for e in out)
        if (not used_compound and lr_too_wide and tb_too_tall and len(comp_plans) == 1
                and not pinned_ids and not back_pairs and not has_bus):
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
        coords, placed_full, global_rank, global_layer_pos, global_comp, used_compound = _place_dag_orientation(
            is_lr, rank_gap,
        )

    _apply_coords(coords)

    if used_compound:
        _assign_compound_edge_hints(out, placed_full, is_lr=is_lr)
        _place_overlays(placed_full, is_lr_flag=is_lr, back_lanes=0)
        return out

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
    """High-level helper: apply `layout` (`dag-lr`/`dag-tb`/`dag-auto`/`radial`/`grid`) directly to a spec dict.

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


def apply_layout(
    spec_or_els,
    layout_cfg=None,
    bung_fn=None,
    shapes=None,
    chet=None,
    *,
    col: float | None = None,
    target: str | None = None,
):
    """Unified layout entrypoint supporting both `apply_layout(spec_dict)` and `apply_layout(els, cfg, ...)`."""
    if isinstance(spec_or_els, dict):
        if layout_cfg is not None:
            patched = copy.deepcopy(spec_or_els)
            patched['layout'] = layout_cfg
            return apply_autolayout(
                patched, col=col, target=target, bung_fn=bung_fn, shapes=shapes, chet=chet,
            )
        return apply_autolayout(
            spec_or_els, col=col, target=target, bung_fn=bung_fn, shapes=shapes, chet=chet,
        )

    if not isinstance(spec_or_els, list):
        raise TypeError(f'spec_or_els must be a dict or list, got {type(spec_or_els).__name__}')
    eff_bung, eff_shapes, eff_chet = _default_bung_and_shapes(bung_fn, shapes, chet)
    cfg = parse_layout_config(layout_cfg, chet=eff_chet) if not (
        isinstance(layout_cfg, dict) and 'rankGap' in layout_cfg and 'nodeGap' in layout_cfg and 'pad' in layout_cfg
    ) else layout_cfg
    if cfg is None:
        return [copy.deepcopy(e) if isinstance(e, dict) else e for e in spec_or_els]
    return apply_dag_layout(
        spec_or_els, cfg, eff_bung, eff_shapes, eff_chet, col=col, target=target,
    )
