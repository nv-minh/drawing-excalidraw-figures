"""Bi-directional `.excalidraw` reverse layout sync (`--sync-layout`) & node move helpers.

Pure Python 3 standard library + internal `ve_*` modules (zero Playwright dependency).

Matches edited Excalidraw elements back to spec items via a 3-tier cascade:
  1. Primary:   `customData.veId` (respecting `customData.veRole == "primary"`, else
                compiled-element delta or non-text shape geometry in that `veId` group).
  2. Secondary: Deterministic build match — compiles the original `spec` in memory via
                `ve_core.dung()` to recover exact emitted element `id`s, `groupIds`, and
                initial bounding boxes (works even on legacy `.excalidraw` files without
                `customData`!).
  3. Tertiary:  Normalized label + shape family fallback when unique (handles shapes
                recreated/duplicated by hand in Excalidraw).

Writeback never mutates the caller's input `spec`:
  - Ignores `isDeleted: true` elements and sub-tolerance jitter (`< tolerance`, default 1.5px).
  - Explicit-coordinate items update `x`, `y` (and `w`, `h` if resized & `sync_size=True`).
  - Relative-positioned items (`rightOf`, `below`, `alignX`, ...) accumulate `dx`/`dy`
    without destroying their relational constraints (unless `detach_relative=True`).
  - Auto-DAG specs (`layout: "dag-lr"` / `"dag-tb"`) cleanly pin moved nodes via explicit
    `x`/`y` (which `ve_autolayout.py` preserves natively) or preserve existing `dx`/`dy`.
  - Supports top-level `elements` / `components` / `shapes` and nested `group` children
    (respecting cumulative `prefix` and `(dx, dy)` origin offsets).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import json
import math
import pathlib
import re
import sys
from typing import Any

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_autolayout as VAUTO  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_fs_guard as FSG  # noqa: E402
import ve_layout as VLAY  # noqa: E402
import ve_lint as _vl  # noqa: E402

Rect = tuple[float, float, float, float]  # (x, y, w, h)

_SPEC_LIST_KEYS = ('elements', 'components', 'shapes')

_NON_MOVABLE_TYPES = frozenset({
    'arrow', 'line', 'fanout', 'fanin', 'pair', 'callout',
    'boundary', 'brace', 'axis', 'span', 'group',
})

_CONTAINS_TYPES = frozenset({'frame', 'cloudzone', 'k8s', 'state', 'c4'})

_NO_WH_TYPES = frozenset({
    'text', 'start', 'end', 'badge', 'cross', 'check', 'ring', 'donut',
    'table', 'cells', 'grid', 'sequence', 'swimlane', 'legend',
    'tree', 'mindmap', 'steps', 'flow', 'lanes', 'timeline',
    'gantt', 'bar', 'plot',
    'matrix', 'funnel', 'trace', 'sankey', 'wireframe',
})

_AUTO_H_TYPES = frozenset({'entity', 'uml', 'code'})

_RECT_FAMILY_TYPES = frozenset({
    'box', 'service', 'cache', 'window', 'monitor', 'ai', 'frame', 'cloudzone',
    'card', 'code', 'entity', 'uml', 'sticky', 'bubble', 'c4', 'k8s', 'state', 'stack',
})

_ELLIPSE_FAMILY_TYPES = frozenset({'ellipse', 'start', 'end', 'badge'})

_BINDABLE_EXCA_TYPES = frozenset({'rectangle', 'ellipse', 'diamond'})


# ───────────────────────── Public Dataclasses ─────────────────────────
@dataclass
class LayoutChange:
    """Single spec element coordinate/size update produced by layout sync."""
    item_id: str
    old_rect: Rect
    new_rect: Rect
    mode: str  # 'abs' | 'offset'
    fields_updated: list[str]


@dataclass
class SyncLayoutResult:
    """Result returned by `sync_layout_from_excalidraw` and `sync_layout_files`."""
    spec: dict
    changes: list[LayoutChange]
    matched: int
    unmatched_spec_ids: list[str]
    skipped_deleted: int
    changed: bool


# ───────────────────────── Internal Spec Item Descriptor ─────────────────────────
@dataclass
class _SpecItemRef:
    """Reference to a movable spec element inside a copied spec tree."""
    full_id: str
    raw_id: str
    item: dict
    list_key: str
    group_dx: float
    group_dy: float
    is_relative: bool
    is_dag_unpinned: bool
    shape_family: str
    norm_label: str


# ───────────────────────── Geometry & Formatting Helpers ─────────────────────────
def _snap(val: float) -> int | float:
    """Snap to nearest 0.5px, returning `int` when whole for clean JSON output."""
    s = round(float(val) * 2.0) / 2.0
    if abs(s - round(s)) < 1e-9:
        return int(round(s))
    return s


def _round_rect(r: Rect) -> Rect:
    return (round(float(r[0]), 2), round(float(r[1]), 2),
            round(float(r[2]), 2), round(float(r[3]), 2))


def _norm_label(txt: Any) -> str:
    if not txt or not isinstance(txt, str):
        return ''
    return re.sub(r'\s+', ' ', txt).strip().lower()


def _el_bbox(el: dict) -> Rect | None:
    """Compute axis-aligned `(x, y, w, h)` bounding box of an Excalidraw element."""
    if not isinstance(el, dict) or 'x' not in el or 'y' not in el:
        return None
    if isinstance(el['x'], bool) or isinstance(el['y'], bool):
        return None
    try:
        x = float(el['x'])
        y = float(el['y'])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    pts = el.get('points')
    if isinstance(pts, list) and pts:
        xs: list[float] = []
        ys: list[float] = []
        for p in pts:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                if isinstance(p[0], bool) or isinstance(p[1], bool):
                    return None
                try:
                    px = float(p[0])
                    py = float(p[1])
                except (TypeError, ValueError):
                    return None
                if not (math.isfinite(px) and math.isfinite(py)):
                    return None
                vx = x + px
                vy = y + py
                if not (math.isfinite(vx) and math.isfinite(vy)):
                    return None
                xs.append(vx)
                ys.append(vy)
        if xs and ys:
            x0, x1 = min(xs), max(xs)
            y0, y1 = min(ys), max(ys)
            bw, bh = x1 - x0, y1 - y0
            if not (math.isfinite(bw) and math.isfinite(bh)):
                return None
            return (x0, y0, bw, bh)
        return None
    raw_w = el.get('width', 0)
    raw_h = el.get('height', 0)
    if isinstance(raw_w, bool) or isinstance(raw_h, bool):
        return None
    try:
        w = 0.0 if raw_w is None else float(raw_w)
        h = 0.0 if raw_h is None else float(raw_h)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(w) and math.isfinite(h)):
        return None
    x0 = min(x, x + w)
    y0 = min(y, y + h)
    aw, ah = abs(w), abs(h)
    if not (math.isfinite(x0) and math.isfinite(y0) and math.isfinite(aw) and math.isfinite(ah)):
        return None
    return (x0, y0, aw, ah)


def _union_bbox(rects: list[Rect]) -> Rect | None:
    if not rects:
        return None
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[0] + r[2] for r in rects)
    y1 = max(r[1] + r[3] for r in rects)
    return (x0, y0, x1 - x0, y1 - y0)


def _is_decoration_id(eid: str) -> bool:
    return '~ico~' in eid or '~gly~tag' in eid or '~gly~zpill' in eid or '~hach' in eid


def _spec_item_label(item: dict) -> str:
    txt = item.get('text') or item.get('title') or item.get('name')
    if txt:
        return _norm_label(str(txt))
    if item.get('t') == 'node' and item.get('preset'):
        _, entry = VC.resolve_preset(item['preset'])
        if entry:
            return _norm_label(entry[3])
    return ''


def _spec_shape_family(item: dict) -> str:
    t = item.get('t') or 'box'
    if t == 'node' and item.get('preset'):
        _, entry = VC.resolve_preset(item['preset'])
        if entry:
            t = entry[0]
    if t in _RECT_FAMILY_TYPES:
        return 'rectangle'
    if t in _ELLIPSE_FAMILY_TYPES:
        return 'ellipse'
    if t == 'diamond':
        return 'diamond'
    if t == 'text':
        return 'text'
    return 'composite'


def _is_movable_spec_item(item: dict) -> bool:
    if not isinstance(item, dict):
        return False
    eid = item.get('id')
    if not isinstance(eid, str) or not eid.strip():
        return False
    t = item.get('t')
    if not t or t in _NON_MOVABLE_TYPES:
        return False
    if t in _CONTAINS_TYPES and item.get('contains'):
        return False
    if t in ('note', 'bubble') and item.get('to') and 'x' not in item and 'y' not in item:
        return False
    return True


def _is_dag_spec(spec: dict) -> bool:
    if not isinstance(spec, dict):
        return False
    lcfg = VAUTO.parse_layout_config(
        spec.get('layout'),
        layout_gap=spec.get('layoutGap'),
        layout_rank_gap=spec.get('layoutRankGap'),
        layout_align=spec.get('layoutAlign'),
    )
    return lcfg is not None


def _collect_spec_items(spec: dict) -> list[_SpecItemRef]:
    """Walk top-level `elements`/`components`/`shapes` and nested `group` children."""
    refs: list[_SpecItemRef] = []
    seen_ids: set[str] = set()
    dag_mode = _is_dag_spec(spec)

    def _walk(els: list, list_key: str, prefix: str, gdx: float, gdy: float, in_group: bool) -> None:
        for e in els:
            if not isinstance(e, dict):
                continue
            t = e.get('t')
            if t == 'group':
                sub = e.get('elements')
                if isinstance(sub, list):
                    sub_pref = prefix + str(e.get('prefix') or '')
                    sub_dx = gdx + float(e.get('dx', 0) or 0)
                    sub_dy = gdy + float(e.get('dy', 0) or 0)
                    _walk(sub, list_key, sub_pref, sub_dx, sub_dy, True)
                continue
            if not _is_movable_spec_item(e):
                continue
            raw_id = str(e['id'])
            full_id = prefix + raw_id
            if full_id in seen_ids:
                continue
            seen_ids.add(full_id)
            is_rel = any(k in e for k in VLAY.REL_KEYS)
            has_xy = ('x' in e and 'y' in e) or ('cx' in e and 'cy' in e)
            is_dag_unpinned = bool(dag_mode and not in_group and not is_rel and not has_xy)
            refs.append(_SpecItemRef(
                full_id=full_id,
                raw_id=raw_id,
                item=e,
                list_key=list_key,
                group_dx=gdx,
                group_dy=gdy,
                is_relative=is_rel,
                is_dag_unpinned=is_dag_unpinned,
                shape_family=_spec_shape_family(e),
                norm_label=_spec_item_label(e),
            ))

    if isinstance(spec, dict):
        for key in _SPEC_LIST_KEYS:
            arr = spec.get(key)
            if isinstance(arr, list):
                _walk(arr, key, '', 0.0, 0.0, False)
    return refs


def find_spec_item(spec: dict, item_id: str) -> tuple[dict | None, bool]:
    """Locate `item_id` anywhere in `spec`. Returns `(item_dict_or_None, is_movable)`."""
    if not isinstance(spec, dict) or not isinstance(item_id, str) or not item_id:
        return None, False

    def _search(els: list, prefix: str) -> tuple[dict | None, bool]:
        for e in els:
            if not isinstance(e, dict):
                continue
            if e.get('t') == 'group' and isinstance(e.get('elements'), list):
                found, mov = _search(e['elements'], prefix + str(e.get('prefix') or ''))
                if found is not None:
                    return found, mov
                continue
            raw_id = e.get('id')
            if isinstance(raw_id, str) and (prefix + raw_id) == item_id:
                return e, _is_movable_spec_item(e)
        return None, False

    for key in _SPEC_LIST_KEYS:
        arr = spec.get(key)
        if isinstance(arr, list):
            found, mov = _search(arr, '')
            if found is not None:
                return found, mov
    return None, False


# ───────────────────────── In-Memory Compilation & Initial Geometry ─────────────────────────
def _merged_spec_elements(spec: dict) -> list[dict]:
    """Return a deep-copied element list for compilation (supporting `elements`/`components`/`shapes`)."""
    if isinstance(spec.get('elements'), list):
        return copy.deepcopy(spec['elements'])
    merged: list[dict] = []
    for key in ('components', 'shapes'):
        arr = spec.get(key)
        if isinstance(arr, list):
            merged.extend(copy.deepcopy(arr))
    return merged


def _resolve_pre_macro_items(spec_els: list[dict], ctx: _vc.RenderContext) -> tuple[dict[str, dict], dict[str, tuple[float, float]]]:
    """Run DAG auto-layout + relative layout (without macro expansion) to obtain resolved spec-space
    coordinates `(x, y, w, h)` and resolved group offsets for every item."""
    resolved_by_id: dict[str, dict] = {}
    group_offsets: dict[str, tuple[float, float]] = {}

    tok = _vc._ACTIVE_CTX.set(ctx)
    try:
        els = copy.deepcopy(spec_els)
        lcfg = VAUTO.parse_layout_config(
            ctx.layout,
            layout_gap=ctx.layout_gap,
            layout_rank_gap=ctx.layout_rank_gap,
            layout_align=ctx.layout_align,
            chet=_vc.chet,
        )
        if lcfg is not None:
            els = VAUTO.apply_dag_layout(els, lcfg, _vc.bung, _vc.SHAPES, _vc.chet)
        els = VLAY.resolve_layout(els, _vc.bung, _vc.SHAPES, _vc.chet)

        def _collect(arr: list, prefix: str, gdx: float, gdy: float) -> None:
            for e in arr:
                if not isinstance(e, dict):
                    continue
                if e.get('t') == 'group' and isinstance(e.get('elements'), list):
                    sub_pref = prefix + str(e.get('prefix') or '')
                    sub_dx = gdx + float(e.get('dx', 0) or 0)
                    sub_dy = gdy + float(e.get('dy', 0) or 0)
                    sub_res = VLAY.resolve_layout(copy.deepcopy(e['elements']), _vc.bung, _vc.SHAPES, _vc.chet)
                    _collect(sub_res, sub_pref, sub_dx, sub_dy)
                    continue
                eid = e.get('id')
                if isinstance(eid, str) and eid:
                    fid = prefix + eid
                    resolved_by_id.setdefault(fid, e)
                    group_offsets.setdefault(fid, (gdx, gdy))

        _collect(els, '', 0.0, 0.0)
    finally:
        _vc._ACTIVE_CTX.reset(tok)

    return resolved_by_id, group_offsets


_REL_DEP_KEYS = tuple(VLAY.REL_KEYS) + ('sameW', 'sameH')


def _topo_sort_rel_refs(rel_refs: list[_SpecItemRef]) -> list[_SpecItemRef]:
    """Topologically sort relative items by dependency order (`rightOf`, `below`, `alignX`, `sameW`, ...)."""
    if len(rel_refs) <= 1:
        return list(rel_refs)
    rel_by_id = {r.full_id: r for r in rel_refs}
    order_idx = {r.full_id: i for i, r in enumerate(rel_refs)}
    adj: dict[str, list[str]] = {r.full_id: [] for r in rel_refs}
    indeg: dict[str, int] = {r.full_id: 0 for r in rel_refs}

    for ref in rel_refs:
        fid = ref.full_id
        prefix = fid[:-len(ref.raw_id)] if ref.raw_id and fid.endswith(ref.raw_id) else ''
        deps: set[str] = set()
        for k in _REL_DEP_KEYS:
            val = ref.item.get(k)
            if not val:
                continue
            raw_targets = val if isinstance(val, list) else [val]
            for tgt in raw_targets:
                if not isinstance(tgt, str) or not tgt:
                    continue
                cand = (prefix + tgt) if (prefix and (prefix + tgt) in rel_by_id) else tgt
                if cand in rel_by_id and cand != fid:
                    deps.add(cand)
        for dep in deps:
            adj[dep].append(fid)
            indeg[fid] += 1

    ready = sorted((fid for fid, deg in indeg.items() if deg == 0), key=lambda k: order_idx[k])
    ordered: list[_SpecItemRef] = []
    seen: set[str] = set()
    while ready:
        u = ready.pop(0)
        seen.add(u)
        ordered.append(rel_by_id[u])
        newly_ready = []
        for v in adj[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                newly_ready.append(v)
        if newly_ready:
            ready = sorted(ready + newly_ready, key=lambda k: order_idx[k])

    if len(ordered) < len(rel_refs):
        for ref in rel_refs:
            if ref.full_id not in seen:
                ordered.append(ref)
    return ordered


def _compile_initial_state(
    spec: dict,
    *,
    base_dir: str | pathlib.Path | None = None,
    rects_only: bool = False,
) -> dict[str, Any]:
    """Compile `spec` in memory to extract initial spec rects, compiled element bboxes, and ID/group ownership.

    Returns a dict with:
      - `ok`: bool
      - `spec_rects`: `{full_id: (x, y, w, h)}` in canvas coordinates (spec-space pre-macro origin + size)
      - `hinh`: `{full_id: anchor_dict}` from `ve_core.dung()`
      - `group_offsets`: `{full_id: (gdx, gdy)}` resolved enclosing group offsets
      - `init_el_bboxes`: `{exca_el_id: Rect}` for all deterministic compiled elements (incl. bind hitboxes)
      - `owned_el_ids`: `{full_id: list[str]}` compiled Excalidraw element IDs owned by `full_id`
      - `init_el_meta`: `{exca_el_id: dict}` synthetic compiled elements
    """
    result: dict[str, Any] = {
        'ok': False,
        'spec_rects': {},
        'hinh': {},
        'group_offsets': {},
        'init_el_bboxes': {},
        'owned_el_ids': {},
        'init_el_meta': {},
    }
    try:
        eff_base = pathlib.Path(base_dir).resolve() if base_dir is not None else None
        if spec.get('extends') and eff_base is not None:
            spec_els = _vc.nap(eff_base / '_inline_.json', preloaded=spec)
        else:
            spec_els = _merged_spec_elements(spec)
        if not spec_els:
            return result
        ctx = _vc.RenderContext.from_spec(spec, base_dir=eff_base)
        resolved_by_id, group_offsets = _resolve_pre_macro_items(spec_els, ctx)
        sk, raw, hinh, lint_arrows, _goc = _vc.dung(spec_els, ctx=ctx)
        if rects_only:
            exca_init = []
        else:
            conv = _vl._synth_conv(sk, raw)
            arrow_id_map = {idx: item[4].get('_el_id') for idx, item in enumerate(lint_arrows)}
            exca_init = VCONN.attach_excalidraw_editability(conv, hinh, lint_arrows, arrow_id_map)
    except (Exception, SystemExit):
        return result

    init_el_bboxes: dict[str, Rect] = {}
    init_el_meta: dict[str, dict] = {}
    for el in exca_init:
        eid = el.get('id')
        if not isinstance(eid, str) or not eid:
            continue
        bb = _el_bbox(el)
        if bb is not None:
            init_el_bboxes[eid] = bb
            init_el_meta[eid] = el

    # Build ownership map from full_id -> compiled element IDs
    spec_items = _collect_spec_items(spec)
    known_fids = {r.full_id for r in spec_items}
    owned_el_ids: dict[str, list[str]] = {fid: [] for fid in known_fids}

    for el in exca_init:
        eid = str(el.get('id') or '')
        if not eid:
            continue
        et = el.get('type')
        # Ignore bound text synthesized by _synth_conv (Excalidraw uses random nanoids for bound texts)
        if et == 'text' and el.get('containerId'):
            continue
        owner: str | None = None
        # 1. Exact ID match
        if eid in known_fids:
            owner = eid
        # 2. Group ID match (`grp_<full_id>`)
        if owner is None:
            for g in (el.get('groupIds') or []):
                if isinstance(g, str) and g.startswith('grp_'):
                    cand = g[4:]
                    if cand in known_fids:
                        owner = cand
                        break
        # 3. Prefix match (`<full_id>~...` or `<full_id>.<cell>`)
        if owner is None:
            if '~' in eid:
                base = eid.split('~', 1)[0]
                if base in known_fids:
                    owner = base
            elif '.' in eid:
                base = eid.split('.', 1)[0]
                if base in known_fids:
                    owner = base
        if owner is not None:
            owned_el_ids[owner].append(eid)

    # Compute spec-space initial canvas rect for each movable item
    spec_rects: dict[str, Rect] = {}
    for ref in spec_items:
        fid = ref.full_id
        res = resolved_by_id.get(fid)
        gdx, gdy = group_offsets.get(fid, (ref.group_dx, ref.group_dy))
        h_box = hinh.get(fid)

        x_val: float | None = None
        y_val: float | None = None
        w_val: float | None = None
        h_val: float | None = None

        if res is not None:
            if 'cx' in res and 'cy' in res:
                r_rad = float(res.get('r', 40))
                x_val = float(res['cx']) - r_rad + gdx
                y_val = float(res['cy']) - r_rad + gdy
                w_val = r_rad * 2.0
                h_val = r_rad * 2.0
            else:
                if 'x' in res:
                    x_val = float(res['x']) + gdx
                if 'y' in res:
                    y_val = float(res['y']) + gdy
                if 'w' in res:
                    w_val = float(res['w'])
                if 'h' in res:
                    h_val = float(res['h'])
                if res.get('t') == 'node' and res.get('preset'):
                    _, entry = VC.resolve_preset(res['preset'])
                    if entry:
                        if w_val is None and entry[0] != 'person':
                            w_val = float(entry[1])
                        if h_val is None:
                            h_val = float(entry[2])
                        if w_val is None and entry[0] == 'person':
                            w_val = float(h_val) * 0.5
                elif res.get('t') == 'person':
                    if h_val is None:
                        h_val = 70.0
                    if w_val is None:
                        w_val = h_val * 0.5

        if h_box is not None:
            if x_val is None:
                x_val = float(h_box['x'])
            if y_val is None:
                y_val = float(h_box['y'])
            if w_val is None:
                w_val = float(h_box['w'])
            if h_val is None:
                h_val = float(h_box['h'])

        # Fallback for free `text` elements (not placed in `hinh`)
        if (x_val is None or y_val is None or w_val is None or h_val is None) and fid in init_el_bboxes:
            ib = init_el_bboxes[fid]
            if x_val is None:
                x_val = ib[0]
            if y_val is None:
                y_val = ib[1]
            if w_val is None:
                w_val = ib[2]
            if h_val is None:
                h_val = ib[3]

        if x_val is not None and y_val is not None:
            spec_rects[fid] = (x_val, y_val, float(w_val or 0.0), float(h_val or 0.0))

    result['ok'] = True
    result['spec_rects'] = spec_rects
    result['hinh'] = hinh
    result['group_offsets'] = group_offsets
    result['init_el_bboxes'] = init_el_bboxes
    result['owned_el_ids'] = owned_el_ids
    result['init_el_meta'] = init_el_meta
    return result


def _fallback_old_rect(ref: _SpecItemRef) -> Rect:
    """Best-effort initial rect directly from a spec dict when compilation was unavailable."""
    e = ref.item
    if 'cx' in e and 'cy' in e:
        r = float(e.get('r', 40))
        return (float(e['cx']) - r + ref.group_dx, float(e['cy']) - r + ref.group_dy, r * 2.0, r * 2.0)
    x = float(e.get('x', 0)) + ref.group_dx
    y = float(e.get('y', 0)) + ref.group_dy
    w = e.get('w')
    h = e.get('h')
    if (w is None or h is None) and e.get('t') == 'node' and e.get('preset'):
        _, entry = VC.resolve_preset(e['preset'])
        if entry:
            w = entry[1] if w is None else w
            h = entry[2] if h is None else h
    return (x, y, float(w or 0), float(h or 0))


# ───────────────────────── Matching & Delta Calculation ─────────────────────────
def _select_core_elements(els: list[dict], item_id: str, item_type: str) -> list[dict]:
    """Filter a component's Excalidraw elements down to its core geometric body shapes."""
    if not els:
        return []
    if item_type == 'text':
        texts = [e for e in els if e.get('type') == 'text']
        return texts or els

    non_text = [e for e in els if e.get('type') != 'text']
    if not non_text:
        return els
    # Exclude corner icon badges, metric tags, and hachure overlays when main shapes exist
    core = [e for e in non_text if not _is_decoration_id(str(e.get('id') or ''))]
    return core or non_text


def _rect_from_matched_elements(
    matched_els: list[dict],
    ref: _SpecItemRef,
    old_rect: Rect,
    init_el_bboxes: dict[str, Rect],
    *,
    honor_primary_role: bool = False,
) -> Rect | None:
    """Compute the edited spec-space `(x, y, w, h)` from matched Excalidraw elements."""
    if not matched_els:
        return None

    # 1. Explicit `customData.veRole == "primary"` wins when requested
    if honor_primary_role:
        for el in matched_els:
            cd = el.get('customData')
            if isinstance(cd, dict) and cd.get('veRole') == 'primary':
                bb = _el_bbox(el)
                if bb is not None:
                    eid = str(el.get('id') or '')
                    if eid and eid in init_el_bboxes:
                        return _apply_compiled_delta(old_rect, init_el_bboxes[eid], bb)
                    return bb

    core = _select_core_elements(matched_els, ref.full_id, str(ref.item.get('t') or ''))

    # 2. If matched elements exist in compiled initial geometry, compute exact delta / scale
    #    relative to their compiled bboxes (zero drift on composite macros like db/cloud/person!)
    paired: list[tuple[dict, Rect, Rect]] = []
    for el in core:
        eid = str(el.get('id') or '')
        if eid and eid in init_el_bboxes:
            ebb = _el_bbox(el)
            if ebb is not None:
                paired.append((el, init_el_bboxes[eid], ebb))

    if paired:
        if len(paired) == 1:
            return _apply_compiled_delta(old_rect, paired[0][1], paired[0][2])

        # Check whether elements moved uniformly / as a group, or if only a single primary shape moved
        moved_items = [
            p for p in paired
            if (abs(p[2][0] - p[1][0]) > 1e-6 or abs(p[2][1] - p[1][1]) > 1e-6
                or abs(p[2][2] - p[1][2]) > 1e-6 or abs(p[2][3] - p[1][3]) > 1e-6)
        ]
        if not moved_items:
            return old_rect
        if len(moved_items) == 1:
            el0, ib0, eb0 = moved_items[0]
            eid0 = str(el0.get('id') or '')
            primary_ids = {ref.full_id, f'{ref.full_id}~body', f'{ref.full_id}~bind', f'{ref.full_id}~hdr'}
            if eid0 in primary_ids or el0.get('type') in _BINDABLE_EXCA_TYPES:
                return _apply_compiled_delta(old_rect, ib0, eb0)
            # Even if a single silhouette glyph (e.g. db~gly~body) was moved in isolation,
            # propagate its translation cleanly
            return (
                old_rect[0] + (eb0[0] - ib0[0]),
                old_rect[1] + (eb0[1] - ib0[1]),
                old_rect[2] + (eb0[2] - ib0[2]),
                old_rect[3] + (eb0[3] - ib0[3]),
            )

        init_u = _union_bbox([p[1] for p in paired])
        edit_u = _union_bbox([p[2] for p in paired])
        if init_u is not None and edit_u is not None:
            return _apply_compiled_delta(old_rect, init_u, edit_u)

    # 3. Direct geometry (synthetic `.excalidraw` or recreated elements without compiled ID matches)
    if len(core) == 1:
        return _el_bbox(core[0])

    # Prefer explicit primary-ID shape if present
    for el in core:
        eid = str(el.get('id') or '')
        if eid in (ref.full_id, f'{ref.full_id}~bind', f'{ref.full_id}~body'):
            bb = _el_bbox(el)
            if bb is not None:
                return bb

    # For single-container shape families (box/service/frame/etc.) with stray smaller decorative shapes,
    # pick the largest bindable container shape if it dominates (> 55% of total area); else union bbox.
    bboxes = [(el, _el_bbox(el)) for el in core]
    valid = [(el, bb) for el, bb in bboxes if bb is not None]
    if not valid:
        return None
    if ref.shape_family in ('rectangle', 'ellipse', 'diamond'):
        bindables = [(el, bb) for el, bb in valid if el.get('type') in _BINDABLE_EXCA_TYPES]
        if bindables:
            largest_el, largest_bb = max(bindables, key=lambda pair: pair[1][2] * pair[1][3])
            total_area = sum(bb[2] * bb[3] for _, bb in valid)
            if total_area > 0 and (largest_bb[2] * largest_bb[3]) >= total_area * 0.55:
                return largest_bb
    return _union_bbox([bb for _, bb in valid])


def _apply_compiled_delta(old_rect: Rect, init_bb: Rect, edit_bb: Rect) -> Rect:
    """Map an edit on compiled element(s) `init_bb -> edit_bb` cleanly back into spec-space `old_rect`."""
    dx = edit_bb[0] - init_bb[0]
    dy = edit_bb[1] - init_bb[1]
    new_x = old_rect[0] + dx
    new_y = old_rect[1] + dy

    if init_bb[2] > 1e-6 and old_rect[2] > 1e-6:
        if abs(init_bb[2] - old_rect[2]) < 1e-3:
            new_w = edit_bb[2]
        elif abs(edit_bb[2] - init_bb[2]) > 1e-6:
            new_w = old_rect[2] * (edit_bb[2] / init_bb[2])
        else:
            new_w = old_rect[2]
    else:
        new_w = edit_bb[2]

    if init_bb[3] > 1e-6 and old_rect[3] > 1e-6:
        if abs(init_bb[3] - old_rect[3]) < 1e-3:
            new_h = edit_bb[3]
        elif abs(edit_bb[3] - init_bb[3]) > 1e-6:
            new_h = old_rect[3] * (edit_bb[3] / init_bb[3])
        else:
            new_h = old_rect[3]
    else:
        new_h = edit_bb[3]

    return (new_x, new_y, new_w, new_h)


def _extract_label_candidates(active_els: list[dict], claimed_indices: set[int]) -> list[dict]:
    """Extract unclaimed labeled Excalidraw shapes/groups for Strategy 3 fallback matching."""
    idx_by_id: dict[str, int] = {}
    el_by_id: dict[str, dict] = {}
    for idx, el in enumerate(active_els):
        eid = el.get('id')
        if isinstance(eid, str) and eid:
            idx_by_id[eid] = idx
            el_by_id[eid] = el

    # Map containerId -> bound text strings & indices
    bound_texts: dict[str, list[tuple[int, str]]] = {}
    for idx, el in enumerate(active_els):
        if idx in claimed_indices:
            continue
        if el.get('type') == 'text' and el.get('containerId'):
            cid = str(el['containerId'])
            txt = _norm_label(el.get('text'))
            if txt:
                bound_texts.setdefault(cid, []).append((idx, txt))

    # Map groupId -> unclaimed element indices
    group_members: dict[str, list[int]] = {}
    for idx, el in enumerate(active_els):
        if idx in claimed_indices:
            continue
        for g in (el.get('groupIds') or []):
            if isinstance(g, str) and g:
                group_members.setdefault(g, []).append(idx)

    candidates: list[dict] = []
    consumed_text_indices: set[int] = set()

    # 1. Bindable shapes carrying bound text or skeleton `label`
    for idx, el in enumerate(active_els):
        if idx in claimed_indices:
            continue
        et = el.get('type')
        if et not in _BINDABLE_EXCA_TYPES:
            continue
        eid = str(el.get('id') or '')
        label = ''
        used_idxs = {idx}
        if eid and eid in bound_texts:
            label = ' '.join(t for _, t in bound_texts[eid])
            for tidx, _ in bound_texts[eid]:
                used_idxs.add(tidx)
                consumed_text_indices.add(tidx)
        elif isinstance(el.get('label'), dict) and el['label'].get('text'):
            label = _norm_label(el['label']['text'])
        if not label:
            continue
        bb = _el_bbox(el)
        if bb is None:
            continue
        candidates.append({
            'label': label,
            'family': et,
            'rect': bb,
            'indices': used_idxs,
        })

    # 2. Composite groups with free text + non-text shapes
    seen_groups: set[str] = set()
    for gid, idxs in group_members.items():
        if gid in seen_groups:
            continue
        seen_groups.add(gid)
        non_texts = [active_els[i] for i in idxs if active_els[i].get('type') != 'text']
        free_texts = [
            (i, _norm_label(active_els[i].get('text')))
            for i in idxs
            if active_els[i].get('type') == 'text' and not active_els[i].get('containerId') and i not in consumed_text_indices
        ]
        free_texts = [(i, t) for i, t in free_texts if t]
        if non_texts and free_texts:
            core_nt = [e for e in non_texts if not _is_decoration_id(str(e.get('id') or ''))] or non_texts
            bbs = [bb for e in core_nt if (bb := _el_bbox(e)) is not None]
            ub = _union_bbox(bbs)
            if ub is not None:
                for ti, _ in free_texts:
                    consumed_text_indices.add(ti)
                candidates.append({
                    'label': free_texts[0][1],
                    'family': 'composite',
                    'rect': ub,
                    'indices': set(idxs),
                })

    # 3. Standalone free text elements
    for idx, el in enumerate(active_els):
        if idx in claimed_indices or idx in consumed_text_indices:
            continue
        if el.get('type') == 'text' and not el.get('containerId'):
            label = _norm_label(el.get('text'))
            bb = _el_bbox(el)
            if label and bb is not None:
                candidates.append({
                    'label': label,
                    'family': 'text',
                    'rect': bb,
                    'indices': {idx},
                })

    return candidates


def _supports_size_update(item: dict) -> tuple[bool, bool]:
    """Return `(can_update_w, can_update_h)` for a spec item."""
    t = item.get('t') or ''
    if t in _NO_WH_TYPES:
        return False, False
    if t in _AUTO_H_TYPES:
        return True, False
    if t == 'card':
        return True, ('h' in item and item.get('h') is not None)
    if t == 'person':
        return ('w' in item), True
    if t == 'node' and item.get('preset'):
        _, entry = VC.resolve_preset(item['preset'])
        if entry and entry[0] == 'person':
            return ('w' in item), True
    return True, True


# ───────────────────────── Public Reverse Sync API ─────────────────────────
def sync_layout_from_excalidraw(
    spec: dict,
    excalidraw_doc: dict,
    *,
    tolerance: float = 1.5,
    sync_size: bool = True,
    detach_relative: bool = False,
    pin_dag: bool = True,
    base_dir: str | pathlib.Path | None = None,
) -> SyncLayoutResult:
    """Sync moved/resized positions from an edited `.excalidraw` document back into a deep-copied `spec`.

    Never mutates `spec` or `excalidraw_doc`.
    """
    if not isinstance(spec, dict):
        raise ValueError(f'spec must be a dict, got {type(spec).__name__}')
    if not isinstance(excalidraw_doc, dict) or not isinstance(excalidraw_doc.get('elements'), list):
        raise ValueError('excalidraw_doc must be a dict containing an "elements" list')
    tol = max(0.0, float(tolerance))

    new_spec = copy.deepcopy(spec)
    raw_exca = excalidraw_doc['elements']
    skipped_deleted = sum(1 for el in raw_exca if isinstance(el, dict) and bool(el.get('isDeleted')))
    active_els = [el for el in raw_exca if isinstance(el, dict) and not el.get('isDeleted')]

    spec_refs = _collect_spec_items(new_spec)
    compiled = _compile_initial_state(spec, base_dir=base_dir)
    init_spec_rects: dict[str, Rect] = compiled['spec_rects']
    init_el_bboxes: dict[str, Rect] = compiled['init_el_bboxes']
    owned_el_ids: dict[str, list[str]] = compiled['owned_el_ids']
    group_offsets: dict[str, tuple[float, float]] = compiled['group_offsets']

    # Build lookup indexes on active Excalidraw elements
    by_ve_id: dict[str, list[tuple[int, dict]]] = {}
    by_el_id: dict[str, tuple[int, dict]] = {}
    by_group_id: dict[str, list[tuple[int, dict]]] = {}

    for idx, el in enumerate(active_els):
        cd = el.get('customData')
        if isinstance(cd, dict):
            vid = cd.get('veId')
            if isinstance(vid, str) and vid:
                by_ve_id.setdefault(vid, []).append((idx, el))
        eid = el.get('id')
        if isinstance(eid, str) and eid:
            by_el_id[eid] = (idx, el)
        for g in (el.get('groupIds') or []):
            if isinstance(g, str) and g:
                by_group_id.setdefault(g, []).append((idx, el))

    claimed_indices: set[int] = set()
    matched_rects: dict[str, tuple[_SpecItemRef, Rect, Rect]] = {}  # fid -> (ref, old_rect, new_rect)
    unmatched_refs: list[_SpecItemRef] = []

    # ── Pass 1: Primary (`customData.veId`) & Secondary (Deterministic build ID / group match) ──
    for ref in spec_refs:
        fid = ref.full_id
        old_rect = init_spec_rects.get(fid) or _fallback_old_rect(ref)
        found_rect: Rect | None = None
        used_idxs: set[int] = set()

        # Strategy 1: Primary (`customData.veId`)
        ve_hits = by_ve_id.get(fid) or (by_ve_id.get(ref.raw_id) if ref.raw_id != fid and ref.raw_id not in init_spec_rects else None)
        if ve_hits:
            hit_els = [el for _, el in ve_hits]
            found_rect = _rect_from_matched_elements(
                hit_els, ref, old_rect, init_el_bboxes, honor_primary_role=True
            )
            if found_rect is not None:
                used_idxs = {idx for idx, _ in ve_hits}

        # Strategy 2: Secondary (Deterministic build element IDs & `grp_<full_id>` groupIds)
        if found_rect is None:
            sec_pairs: dict[int, dict] = {}
            # 2a. Exact compiled element IDs owned by `fid`
            for cid in owned_el_ids.get(fid, ()):
                hit = by_el_id.get(cid)
                if hit is not None:
                    sec_pairs[hit[0]] = hit[1]
            # 2b. Direct `fid` or `fid~bind` / `fid~body` match even if compile fell back
            for probe_id in (fid, f'{fid}~bind', f'{fid}~body'):
                hit = by_el_id.get(probe_id)
                if hit is not None and hit[1].get('type') != 'arrow':
                    sec_pairs[hit[0]] = hit[1]
            # 2c. Component group `grp_<fid>`
            grp_hits = by_group_id.get(f'grp_{fid}')
            if grp_hits:
                for g_idx, g_el in grp_hits:
                    sec_pairs[g_idx] = g_el

            if sec_pairs:
                found_rect = _rect_from_matched_elements(
                    list(sec_pairs.values()), ref, old_rect, init_el_bboxes, honor_primary_role=False
                )
                if found_rect is not None:
                    used_idxs = set(sec_pairs.keys())

        if found_rect is not None:
            claimed_indices |= used_idxs
            matched_rects[fid] = (ref, old_rect, found_rect)
        else:
            unmatched_refs.append(ref)

    # ── Pass 2: Tertiary (Unique normalized label + shape family fallback) ──
    still_unmatched: list[str] = []
    if unmatched_refs:
        candidates = _extract_label_candidates(active_els, claimed_indices)
        # Count label uniqueness among unmatched spec items
        label_counts: dict[str, int] = {}
        label_fam_counts: dict[tuple[str, str], int] = {}
        for ref in unmatched_refs:
            if ref.norm_label:
                label_counts[ref.norm_label] = label_counts.get(ref.norm_label, 0) + 1
                key = (ref.norm_label, ref.shape_family)
                label_fam_counts[key] = label_fam_counts.get(key, 0) + 1

        used_cand_idxs: set[int] = set()
        for ref in unmatched_refs:
            fid = ref.full_id
            old_rect = init_spec_rects.get(fid) or _fallback_old_rect(ref)
            lbl = ref.norm_label
            if not lbl:
                still_unmatched.append(fid)
                continue

            avail = [
                (ci, c) for ci, c in enumerate(candidates)
                if ci not in used_cand_idxs and not (c['indices'] & claimed_indices)
            ]
            exact = [
                (ci, c) for ci, c in avail
                if c['label'] == lbl and c['family'] == ref.shape_family
            ]
            chosen: tuple[int, dict] | None = None
            if len(exact) == 1 and label_fam_counts.get((lbl, ref.shape_family), 0) == 1:
                chosen = exact[0]
            elif not exact and ref.shape_family == 'composite' and label_counts.get(lbl, 0) == 1:
                # Recreated composite shape (e.g. user replaced a DB cylinder with a rectangle/ellipse)
                broad = [(ci, c) for ci, c in avail if c['label'] == lbl and c['family'] != 'text']
                if len(broad) == 1:
                    chosen = broad[0]

            if chosen is not None:
                ci, cand = chosen
                used_cand_idxs.add(ci)
                claimed_indices |= cand['indices']
                matched_rects[fid] = (ref, old_rect, cand['rect'])
            else:
                still_unmatched.append(fid)

    # ── Pass 3: Clean Coordinate Writeback ──
    # First apply non-relative items (explicit & Auto-DAG), then relative items (checking
    # residual delta after parent shifts so group-dragging A + rightOf(A) never double-counts!).
    changes_by_id: dict[str, LayoutChange] = {}

    def _apply_size_fields(item: dict, old_rect: Rect, new_rect: Rect, fields_updated: list[str]) -> None:
        if not sync_size:
            return
        can_w, can_h = _supports_size_update(item)
        if can_w and abs(new_rect[2] - old_rect[2]) >= tol and new_rect[2] >= 4.0:
            item['w'] = _snap(new_rect[2])
            fields_updated.append('w')
        if can_h and abs(new_rect[3] - old_rect[3]) >= tol and new_rect[3] >= 4.0:
            item['h'] = _snap(new_rect[3])
            fields_updated.append('h')

    # 3a. Non-relative items
    for ref in spec_refs:
        if ref.is_relative or ref.full_id not in matched_rects:
            continue
        _, old_rect, new_rect = matched_rects[ref.full_id]
        dx = new_rect[0] - old_rect[0]
        dy = new_rect[1] - old_rect[1]
        pos_changed = abs(dx) >= tol or abs(dy) >= tol
        can_w, can_h = _supports_size_update(ref.item)
        size_changed = bool(
            sync_size and (
                (can_w and abs(new_rect[2] - old_rect[2]) >= tol and new_rect[2] >= 4.0)
                or (can_h and abs(new_rect[3] - old_rect[3]) >= tol and new_rect[3] >= 4.0)
            )
        )
        if not pos_changed and not size_changed:
            continue

        item = ref.item
        gdx, gdy = group_offsets.get(ref.full_id, (ref.group_dx, ref.group_dy))
        fields_updated: list[str] = []
        mode = 'abs'

        if pos_changed:
            if ref.is_dag_unpinned and (not pin_dag or ('dx' in item or 'dy' in item)):
                mode = 'offset'
                if abs(dx) >= tol:
                    ndx = _snap(float(item.get('dx', 0) or 0) + dx)
                    item['dx'] = ndx
                    fields_updated.append('dx')
                if abs(dy) >= tol:
                    ndy = _snap(float(item.get('dy', 0) or 0) + dy)
                    item['dy'] = ndy
                    fields_updated.append('dy')
            elif 'cx' in item and 'cy' in item:
                if abs(dx) >= tol:
                    item['cx'] = _snap(float(item['cx']) + dx)
                    fields_updated.append('cx')
                if abs(dy) >= tol:
                    item['cy'] = _snap(float(item['cy']) + dy)
                    fields_updated.append('cy')
            else:
                if ref.is_dag_unpinned:
                    # Pin moved Auto-DAG node cleanly with explicit x & y (ve_autolayout preserves pinned nodes)
                    item['x'] = _snap(new_rect[0] - gdx)
                    item['y'] = _snap(new_rect[1] - gdy)
                    fields_updated.extend(('x', 'y'))
                else:
                    if abs(dx) >= tol or 'x' not in item:
                        item['x'] = _snap(new_rect[0] - gdx)
                        fields_updated.append('x')
                    if abs(dy) >= tol or 'y' not in item:
                        item['y'] = _snap(new_rect[1] - gdy)
                        fields_updated.append('y')

        _apply_size_fields(item, old_rect, new_rect, fields_updated)
        if fields_updated:
            eff_new = (
                new_rect[0] if pos_changed else old_rect[0],
                new_rect[1] if pos_changed else old_rect[1],
                new_rect[2] if ('w' in fields_updated) else old_rect[2],
                new_rect[3] if ('h' in fields_updated) else old_rect[3],
            )
            changes_by_id[ref.full_id] = LayoutChange(
                item_id=ref.full_id,
                old_rect=_round_rect(old_rect),
                new_rect=_round_rect(eff_new),
                mode=mode,
                fields_updated=fields_updated,
            )

    # 3b. Relative-positioned items (processed in topological dependency order,
    #     re-evaluating expected `base_rect` against the already-updated `new_spec`
    #     so chained relative drags never double-count AND parent-only drags
    #     compensate fixed relative children accurately!)
    rel_refs = _topo_sort_rel_refs([r for r in spec_refs if r.is_relative and r.full_id in matched_rects])
    if rel_refs:
        cur_rects: dict[str, Rect] = dict(init_spec_rects)
        spec_dirty = bool(changes_by_id)

        for ref in rel_refs:
            if spec_dirty:
                recomp = _compile_initial_state(new_spec, base_dir=base_dir, rects_only=True)
                if recomp['ok']:
                    cur_rects = recomp['spec_rects']
                spec_dirty = False

            _, old_rect, new_rect = matched_rects[ref.full_id]
            base_rect = cur_rects.get(ref.full_id, old_rect)
            res_dx = new_rect[0] - base_rect[0]
            res_dy = new_rect[1] - base_rect[1]
            res_pos_changed = abs(res_dx) >= tol or abs(res_dy) >= tol
            raw_pos_changed = abs(new_rect[0] - old_rect[0]) >= tol or abs(new_rect[1] - old_rect[1]) >= tol
            can_w, can_h = _supports_size_update(ref.item)
            size_changed = bool(
                sync_size and (
                    (can_w and abs(new_rect[2] - base_rect[2]) >= tol and new_rect[2] >= 4.0)
                    or (can_h and abs(new_rect[3] - base_rect[3]) >= tol and new_rect[3] >= 4.0)
                )
            )
            pos_needs_update = (raw_pos_changed or res_pos_changed) if detach_relative else res_pos_changed
            if not pos_needs_update and not size_changed:
                continue

            item = ref.item
            gdx, gdy = group_offsets.get(ref.full_id, (ref.group_dx, ref.group_dy))
            fields_updated = []

            if detach_relative:
                mode = 'abs'
                use_own_gap = item.get('t') in VLAY._MACRO_GAP_TYPES
                strip_ks = list(VLAY.REL_KEYS) + ['relGap', 'gapX', 'gapY', 'dx', 'dy']
                if not use_own_gap:
                    strip_ks.append('gap')
                for k in strip_ks:
                    item.pop(k, None)
                item['x'] = _snap(new_rect[0] - gdx)
                item['y'] = _snap(new_rect[1] - gdy)
                fields_updated.extend(('x', 'y'))
            else:
                mode = 'offset'
                if abs(res_dx) >= tol:
                    ndx = _snap(float(item.get('dx', 0) or 0) + res_dx)
                    if ndx == 0:
                        item.pop('dx', None)
                    else:
                        item['dx'] = ndx
                    fields_updated.append('dx')
                if abs(res_dy) >= tol:
                    ndy = _snap(float(item.get('dy', 0) or 0) + res_dy)
                    if ndy == 0:
                        item.pop('dy', None)
                    else:
                        item['dy'] = ndy
                    fields_updated.append('dy')

            _apply_size_fields(item, base_rect, new_rect, fields_updated)
            if fields_updated:
                spec_dirty = True
                eff_new = (
                    new_rect[0] if pos_needs_update else old_rect[0],
                    new_rect[1] if pos_needs_update else old_rect[1],
                    new_rect[2] if ('w' in fields_updated) else old_rect[2],
                    new_rect[3] if ('h' in fields_updated) else old_rect[3],
                )
                changes_by_id[ref.full_id] = LayoutChange(
                    item_id=ref.full_id,
                    old_rect=_round_rect(old_rect),
                    new_rect=_round_rect(eff_new),
                    mode=mode,
                    fields_updated=fields_updated,
                )

    ordered_changes = [changes_by_id[r.full_id] for r in spec_refs if r.full_id in changes_by_id]
    return SyncLayoutResult(
        spec=new_spec,
        changes=ordered_changes,
        matched=len(matched_rects),
        unmatched_spec_ids=still_unmatched,
        skipped_deleted=skipped_deleted,
        changed=bool(ordered_changes),
    )


def sync_layout_files(
    spec_path: str | pathlib.Path,
    excalidraw_path: str | pathlib.Path,
    *,
    output: str | pathlib.Path | None = None,
    in_place: bool = False,
    dry_run: bool = False,
    tolerance: float = 1.5,
    sync_size: bool = True,
    detach_relative: bool = False,
    pin_dag: bool = True,
) -> SyncLayoutResult:
    """Read `spec_path` and `excalidraw_path`, run layout sync, and optionally write updated JSON."""
    if output is not None and in_place:
        raise ValueError('Cannot specify both output and in_place=True')

    sp = FSG.validate_no_symlink_path(spec_path, label='spec_path')
    ep = FSG.validate_no_symlink_path(excalidraw_path, label='excalidraw_path')
    spec_obj = json.loads(FSG.open_readonly_nofollow(sp).decode('utf-8'))
    exca_obj = json.loads(FSG.open_readonly_nofollow(ep).decode('utf-8'))

    res = sync_layout_from_excalidraw(
        spec_obj,
        exca_obj,
        tolerance=tolerance,
        sync_size=sync_size,
        detach_relative=detach_relative,
        pin_dag=pin_dag,
        base_dir=sp.parent,
    )

    if not dry_run:
        formatted = json.dumps(res.spec, ensure_ascii=False, indent=2) + '\n'
        if output is not None:
            out_p = FSG.validate_no_symlink_path(output, label='output')
            out_p.parent.mkdir(parents=True, exist_ok=True)
            FSG.atomic_write_text_nofollow(out_p, formatted, encoding='utf-8')
        elif in_place and res.changed:
            FSG.atomic_write_text_nofollow(sp, formatted, encoding='utf-8')

    return res


def apply_node_move(
    spec: dict,
    item_id: str,
    dx: float,
    dy: float,
    *,
    new_w: float | None = None,
    new_h: float | None = None,
    base_dir: str | pathlib.Path | None = None,
) -> tuple[dict, bool]:
    """Apply a relative delta `(dx, dy)` (and optional resize `new_w`/`new_h`) to `item_id` in `spec`.

    Returns `(new_spec, changed)`. Never mutates the caller's `spec`.
    Designed for direct use by Live Studio v2's drag-to-move endpoint.
    """
    if not isinstance(spec, dict):
        raise ValueError(f'spec must be a dict, got {type(spec).__name__}')
    if not isinstance(item_id, str) or not item_id.strip():
        return copy.deepcopy(spec), False
    try:
        dx_f = float(dx)
        dy_f = float(dy)
    except (TypeError, ValueError) as exc:
        raise ValueError('dx and dy must be finite numbers') from exc
    if not (math.isfinite(dx_f) and math.isfinite(dy_f)):
        raise ValueError('dx and dy must be finite numbers')
    if new_w is not None:
        new_w = float(new_w)
        if not math.isfinite(new_w) or new_w < 4.0:
            raise ValueError('new_w must be a finite number >= 4')
    if new_h is not None:
        new_h = float(new_h)
        if not math.isfinite(new_h) or new_h < 4.0:
            raise ValueError('new_h must be a finite number >= 4')

    new_spec = copy.deepcopy(spec)
    refs = _collect_spec_items(new_spec)
    target_ref = next((r for r in refs if r.full_id == item_id), None)
    if target_ref is None:
        return new_spec, False

    item = target_ref.item
    moved = False

    if abs(dx_f) > 1e-9 or abs(dy_f) > 1e-9:
        if target_ref.is_relative:
            if abs(dx_f) > 1e-9:
                ndx = _snap(float(item.get('dx', 0) or 0) + dx_f)
                if ndx == 0:
                    item.pop('dx', None)
                else:
                    item['dx'] = ndx
                moved = True
            if abs(dy_f) > 1e-9:
                ndy = _snap(float(item.get('dy', 0) or 0) + dy_f)
                if ndy == 0:
                    item.pop('dy', None)
                else:
                    item['dy'] = ndy
                moved = True
        elif 'cx' in item and 'cy' in item:
            if abs(dx_f) > 1e-9:
                item['cx'] = _snap(float(item['cx']) + dx_f)
                moved = True
            if abs(dy_f) > 1e-9:
                item['cy'] = _snap(float(item['cy']) + dy_f)
                moved = True
        elif 'x' in item and 'y' in item:
            if abs(dx_f) > 1e-9:
                item['x'] = _snap(float(item['x']) + dx_f)
                moved = True
            if abs(dy_f) > 1e-9:
                item['y'] = _snap(float(item['y']) + dy_f)
                moved = True
        elif target_ref.is_dag_unpinned and ('dx' in item or 'dy' in item):
            # Preserve existing dx/dy offset style if user explicitly authored offsets on a DAG node
            if abs(dx_f) > 1e-9:
                item['dx'] = _snap(float(item.get('dx', 0) or 0) + dx_f)
                moved = True
            if abs(dy_f) > 1e-9:
                item['dy'] = _snap(float(item.get('dy', 0) or 0) + dy_f)
                moved = True
        else:
            # Auto-DAG or partially-positioned item: resolve current canvas rect and pin explicit x/y
            compiled = _compile_initial_state(spec, base_dir=base_dir, rects_only=True)
            cur_rect = compiled['spec_rects'].get(item_id) or _fallback_old_rect(target_ref)
            gdx, gdy = compiled['group_offsets'].get(item_id, (target_ref.group_dx, target_ref.group_dy))
            item['x'] = _snap((cur_rect[0] - gdx) + dx_f)
            item['y'] = _snap((cur_rect[1] - gdy) + dy_f)
            moved = True

    can_w, can_h = _supports_size_update(item)
    if new_w is not None and can_w:
        item['w'] = _snap(new_w)
        moved = True
    if new_h is not None and can_h:
        item['h'] = _snap(new_h)
        moved = True

    return new_spec, moved
