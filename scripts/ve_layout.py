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

import ve_components as VC

REL_KEYS = ('rightOf', 'leftOf', 'below', 'above', 'alignX', 'alignY', 'alignLeft', 'alignRight',
            'alignTop', 'alignBottom', 'centerX', 'centerY')

# Macros that own their own internal `gap` spacing (do not consume/strip `gap` as relative offset)
_MACRO_GAP_TYPES = ('row', 'col', 'flow', 'grid', 'legend', 'steps', 'sequence', 'lanes', 'swimlane', 'tree',
                    'mindmap', 'brace')
# Multi-element composite macros whose natural body is their full bounding box (not child 0)
_COMPOSITE_MACRO_TYPES = ('plot', 'sequence', 'swimlane', 'tree', 'flow', 'lanes', 'legend',
                          'grid', 'table', 'cells', 'steps', 'row', 'col', 'group',
                          'gantt', 'mindmap', 'bar', 'donut',
                          'matrix', 'funnel', 'trace', 'sankey', 'wireframe',
                          'isostack', 'comparison')
# Container macros that support auto-fit `contains: [...]`
_CONTAINS_MACRO_TYPES = ('frame', 'cloudzone', 'k8s', 'state', 'c4')

ZONE_STYLES = {
    'vpc': {'color': 'l4', 'dashed': False},
    'subnet-public': {'color': 'node', 'dashed': True, 'fill': 'soft'},
    'subnet-private': {'color': 'l4', 'dashed': True, 'fill': 'soft'},
    'dmz': {'color': 'warn', 'dashed': True, 'fill': 'soft'},
    'cluster': {'color': 'l7', 'dashed': True},
    'region': {'color': 'l2', 'dashed': True},
    'az': {'color': 'l2', 'dashed': True, 'fill': 'soft'},
    'external': {'color': 'muted', 'dashed': True},
    # Cloud provider zones (Phase P4 + Phase P9B hierarchical multi-cloud zones)
    # AWS Hierarchy (10)
    'aws-cloud':           {'color': 'ink',     'dashed': False},
    'aws-account':         {'color': 'heap',    'dashed': False},
    'aws-region':          {'color': 'l2',      'dashed': True},
    'aws-vpc':             {'color': 'node',    'dashed': False, 'fill': 'soft'},
    'aws-az':              {'color': 'l4',      'dashed': True,  'fill': 'soft'},
    'aws-subnet-public':   {'color': 'emerald', 'dashed': False, 'fill': 'emerald'},
    'aws-subnet-private':  {'color': 'cyan',    'dashed': False, 'fill': 'cyan'},
    'aws-subnet-isolated': {'color': 'indigo',  'dashed': True,  'fill': 'indigo'},
    'aws-asg':             {'color': 'orange',  'dashed': True},
    'aws-sg':              {'color': 'err',     'dashed': True},
    # GCP Hierarchy (7)
    'gcp-org':            {'color': 'l4',      'dashed': False},
    'gcp-project':        {'color': 'l4',      'dashed': False},
    'gcp-region':         {'color': 'l2',      'dashed': True},
    'gcp-vpc':            {'color': 'l3',      'dashed': True,  'fill': 'soft'},
    'gcp-subnet':         {'color': 'l3',      'dashed': False, 'fill': 'soft'},
    'gcp-zone':           {'color': 'l4',      'dashed': True,  'fill': 'soft'},
    'gcp-gke-cluster':    {'color': 'indigo',  'dashed': True,  'fill': 'soft'},
    # Azure Hierarchy (7)
    'azure-tenant':       {'color': 'cyan',    'dashed': False},
    'azure-subscription': {'color': 'cyan',    'dashed': False, 'fill': 'soft'},
    'azure-rg':           {'color': 'l4',      'dashed': True},
    'azure-region':       {'color': 'l2',      'dashed': True},
    'azure-vnet':         {'color': 'l4',      'dashed': False, 'fill': 'soft'},
    'azure-subnet':       {'color': 'cyan',    'dashed': True,  'fill': 'soft'},
    'azure-nsg':          {'color': 'err',     'dashed': True},
    # Kubernetes & Hybrid / Multi-Cloud (3)
    'k8s-namespace':      {'color': 'l7',      'dashed': True,  'fill': 'soft'},
    'onprem':             {'color': 'l2',      'dashed': False, 'fill': 'soft'},
    'edge-pop':           {'color': 'l6',      'dashed': True,  'fill': 'soft'},
}

# Provider badge pill & optional default brand icon for Cloud Provider Zones
CLOUD_ZONE_META = {
    'aws-cloud':          {'pill': 'AWS Cloud',      'icon': 'aws',        'color': 'orange',  'fill': 'orange'},
    'aws-account':        {'pill': 'AWS Account',    'icon': 'aws',        'color': 'heap',    'fill': 'heap'},
    'aws-region':         {'pill': 'AWS Region',     'icon': 'aws',        'color': 'l2',      'fill': 'l2'},
    'aws-vpc':            {'pill': 'AWS VPC',        'icon': 'aws',        'color': 'node',    'fill': 'node'},
    'aws-az':             {'pill': 'AWS AZ',         'icon': None,         'color': 'l4',      'fill': 'l4'},
    'aws-subnet-public':   {'pill': 'Public Subnet',   'icon': None,         'color': 'emerald', 'fill': 'emerald'},
    'aws-subnet-private':  {'pill': 'Private Subnet',  'icon': None,         'color': 'cyan',    'fill': 'cyan'},
    'aws-subnet-isolated': {'pill': 'Isolated Subnet', 'icon': None,         'color': 'indigo',  'fill': 'indigo'},
    'aws-asg':             {'pill': 'Auto Scaling',    'icon': None,         'color': 'orange',  'fill': 'orange'},
    'aws-sg':             {'pill': 'Security Group', 'icon': None,         'color': 'err',     'fill': 'err'},
    'gcp-org':            {'pill': 'GCP Org',        'icon': 'gcp',        'color': 'l4',      'fill': 'l4'},
    'gcp-project':        {'pill': 'GCP Project',    'icon': 'gcp',        'color': 'l4',      'fill': 'l4'},
    'gcp-region':         {'pill': 'GCP Region',     'icon': 'gcp',        'color': 'l2',      'fill': 'l2'},
    'gcp-vpc':            {'pill': 'GCP VPC',        'icon': 'gcp',        'color': 'l3',      'fill': 'l3'},
    'gcp-subnet':         {'pill': 'GCP Subnet',     'icon': None,         'color': 'l3',      'fill': 'l3'},
    'gcp-zone':           {'pill': 'GCP Zone',       'icon': None,         'color': 'l4',      'fill': 'l4'},
    'gcp-gke-cluster':    {'pill': 'GKE Cluster',    'icon': 'kubernetes', 'color': 'indigo',  'fill': 'indigo'},
    'azure-tenant':       {'pill': 'Azure Tenant',   'icon': 'azure',      'color': 'cyan',    'fill': 'cyan'},
    'azure-subscription': {'pill': 'Subscription',   'icon': 'azure',      'color': 'cyan',    'fill': 'cyan'},
    'azure-rg':           {'pill': 'Resource Group', 'icon': 'azure',      'color': 'l4',      'fill': 'l4'},
    'azure-region':       {'pill': 'Azure Region',   'icon': 'azure',      'color': 'l2',      'fill': 'l2'},
    'azure-vnet':         {'pill': 'Azure VNet',     'icon': 'azure',      'color': 'l4',      'fill': 'l4'},
    'azure-subnet':       {'pill': 'Azure Subnet',   'icon': None,         'color': 'cyan',    'fill': 'cyan'},
    'azure-nsg':          {'pill': 'Azure NSG',      'icon': None,         'color': 'err',     'fill': 'err'},
    'k8s-namespace':      {'pill': 'k8s ns',         'icon': 'kubernetes', 'color': 'l7',      'fill': 'l7'},
    'onprem':             {'pill': 'On-Premises',    'icon': None,         'color': 'l2',      'fill': 'l2'},
    'edge-pop':           {'pill': 'Edge PoP',       'icon': None,         'color': 'l6',      'fill': 'l6'},
}

_CLOUDZONE_PROVIDER_MAP = {
    'aws': 'aws-vpc', 'gcp': 'gcp-vpc', 'google': 'gcp-vpc',
    'azure': 'azure-vnet', 'k8s': 'k8s-namespace', 'kubernetes': 'k8s-namespace',
}


def resolve_cloud_zone(f: dict) -> str | None:
    """Resolve effective `zone` key for a `frame` or `cloudzone` container (handling `provider -> zone`)."""
    z = f.get('zone')
    if z:
        return z
    if f.get('t') == 'cloudzone':
        prov = str(f.get('provider', 'aws')).strip().lower()
        return _CLOUDZONE_PROVIDER_MAP.get(prov, 'aws-vpc')
    return None


# ───────────────────────── bounding box helpers ─────────────────────────
def _measure_expanded_bounds(elem, bung_fn, shapes):
    """Measure `(body_box, full_box)` of an element placed at `(0, 0)` (or its own `x, y`).

    `body_box = (x, y, w, h)` is the main anchor/shape geometry (used to center silhouettes);
    `full_box = (x0, y0, x1, y1)` includes below-labels, icons, tags, etc. (used for `below` & `contains`).
    """
    tmp = copy.deepcopy(elem)
    et = tmp.get('t')
    strip_keys = list(REL_KEYS) + ['relGap', 'gapX', 'gapY', 'contains', 'padding', 'padX', 'padY',
                                   'padTop', 'padBottom', 'padLeft', 'padRight', 'between']
    if et not in _MACRO_GAP_TYPES:
        strip_keys.append('gap')
    if et != 'group':
        strip_keys.extend(('dx', 'dy'))
    for k in strip_keys:
        tmp.pop(k, None)
    x0_in = tmp.get('x', 0)
    y0_in = tmp.get('y', 0)
    if et != 'group':
        if 'x' not in tmp and 'cx' not in tmp and 'x1' not in tmp:
            tmp['x'] = 0
        if 'y' not in tmp and 'cy' not in tmp and 'y1' not in tmp:
            tmp['y'] = 0
    if et not in ('text', 'arrow', 'line', 'axis', 'span', 'boundary', 'callout', 'group') and not tmp.get('id'):
        tmp['id'] = '_meas'
    try:
        expanded = bung_fn([tmp])
    except Exception:
        w = tmp.get('w', 120)
        h = tmp.get('h', 56)
        return (x0_in, y0_in, w, h), (x0_in, y0_in, x0_in + w, y0_in + h)

    body = None
    tid = tmp.get('id')
    if et not in _COMPOSITE_MACRO_TYPES:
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
            or (e.get('t') in _CONTAINS_MACRO_TYPES and e.get('contains'))
            or (e.get('t') == 'boundary' and e.get('between'))
            or (e.get('t') == 'brace' and (e.get('targets') or e.get('target') or e.get('for')))
            or (e.get('t') == 'bubble' and e.get('to'))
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
        if t in _CONTAINS_MACRO_TYPES and e.get('contains') and ('x' not in e or 'w' not in e):
            return
        if t == 'boundary' and e.get('between') and 'x' not in e and 'y' not in e:
            return
        if t == 'brace' and (e.get('targets') or e.get('target') or e.get('for')):
            return
        if t == 'bubble' and e.get('to'):
            return
        # Record children of row/col/group too so later elements & auto-fit frames can align to their full bounds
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
                    by_id_sub.setdefault(sid, bx)
                    if st == 'anchor':
                        by_id_sub[sid] = bx
            # Re-measure each direct child at its resolved (x, y) so below-labels, icons, tags & stack offsets are included
            raw_kids = e.get('elements') or []
            pref = e.get('prefix', '') if t == 'group' else ''
            kid_by_id = {}
            for rk in raw_kids:
                if isinstance(rk, dict) and rk.get('id'):
                    kid_by_id[pref + str(rk['id'])] = rk
            for sid, bx in by_id_sub.items():
                rk = kid_by_id.get(sid)
                if rk is not None:
                    probe = copy.deepcopy(rk)
                    probe['id'] = sid
                    if probe.get('t') == 'group':
                        probe['dx'], probe['dy'] = 0, 0
                    else:
                        probe['x'], probe['y'] = 0, 0
                    kb0, kf0 = _measure_expanded_bounds(probe, bung_fn, shapes)
                    sh_x = bx[0] - kb0[0]
                    sh_y = bx[1] - kb0[1]
                    placed[sid] = (_shift_box(kb0, sh_x, sh_y), _shift_full(kf0, sh_x, sh_y))
                else:
                    placed[sid] = (bx, (bx[0], bx[1], bx[0] + bx[2], bx[1] + bx[3]))
            if e.get('id'):
                body, full = _measure_expanded_bounds(e, bung_fn, shapes)
                placed[e['id']] = (body, full)
            return
        has_pos = (
            ('x' in e and 'y' in e)
            or ('cx' in e and 'cy' in e)
            or ('x1' in e and 'y' in e)
            or ('y1' in e and 'x' in e)
        )
        if not has_pos:
            return
        body, full = _measure_expanded_bounds(e, bung_fn, shapes)
        if e.get('id'):
            placed[e['id']] = (body, full)

    def _ref_ids_for(e):
        refs = []
        for k in ('rightOf', 'leftOf', 'below', 'above', 'alignX', 'alignY',
                  'alignLeft', 'alignRight', 'alignTop', 'alignBottom'):
            if k in e and e[k]:
                refs.append((k, e[k]))
        for k in ('centerX', 'centerY'):
            if k in e and e[k]:
                ids = e[k] if isinstance(e[k], list) else [e[k]]
                for rid in ids:
                    refs.append((k, rid))
        return refs

    def _resolve_rel_elem(idx, e):
        eid = e.get('id') or f'#{idx}'
        t = e.get('t')
        has_x = 'x' in e
        has_y = 'y' in e
        e_zero = copy.deepcopy(e)
        if t == 'group':
            e_zero['dx'] = 0
            e_zero['dy'] = 0
        else:
            e_zero['x'] = 0
            e_zero['y'] = 0
        body0, full0 = _measure_expanded_bounds(e_zero, bung_fn, shapes)
        bw, bh = body0[2], body0[3]
        left_over = -full0[0]
        right_over = full0[2]
        top_over = -full0[1]
        bot_over = full0[3]
        body_cx_off = body0[0] + bw / 2
        body_cy_off = body0[1] + bh / 2

        nx = float(e['x']) if has_x else 0.0
        ny = float(e['y']) if has_y else 0.0
        use_own_gap = t in _MACRO_GAP_TYPES
        base_gap = e.get('relGap') if use_own_gap else e.get('relGap', e.get('gap'))
        gap_h = float(e.get('gapX', base_gap if base_gap is not None else 80))
        gap_v = float(e.get('gapY', base_gap if base_gap is not None else 64))

        has_h = ('rightOf' in e) or ('leftOf' in e)
        has_v = ('below' in e) or ('above' in e)

        if 'rightOf' in e:
            rb, rf = placed[e['rightOf']]
            if not has_x:
                nx = rf[2] + gap_h + left_over
            if not has_y and not has_v:
                ny = (rb[1] + rb[3] / 2) - body_cy_off
        elif 'leftOf' in e:
            rb, rf = placed[e['leftOf']]
            if not has_x:
                nx = rf[0] - gap_h - right_over
            if not has_y and not has_v:
                ny = (rb[1] + rb[3] / 2) - body_cy_off

        if 'below' in e:
            rb, rf = placed[e['below']]
            if not has_y:
                ny = rf[3] + gap_v + top_over
            if not has_x and not has_h:
                nx = (rb[0] + rb[2] / 2) - body_cx_off
        elif 'above' in e:
            rb, rf = placed[e['above']]
            if not has_y:
                ny = rf[1] - gap_v - bot_over
            if not has_x and not has_h:
                nx = (rb[0] + rb[2] / 2) - body_cx_off

        # Secondary alignment overrides
        if 'alignX' in e:
            rb, _ = placed[e['alignX']]
            nx = (rb[0] + rb[2] / 2) - body_cx_off
        if 'alignLeft' in e:
            rb, _ = placed[e['alignLeft']]
            nx = rb[0] - body0[0]
        if 'alignRight' in e:
            rb, _ = placed[e['alignRight']]
            nx = (rb[0] + rb[2]) - (body0[0] + bw)
        if 'alignY' in e:
            rb, _ = placed[e['alignY']]
            ny = (rb[1] + rb[3] / 2) - body_cy_off
        if 'alignTop' in e:
            rb, _ = placed[e['alignTop']]
            ny = rb[1] - body0[1]
        if 'alignBottom' in e:
            rb, _ = placed[e['alignBottom']]
            ny = (rb[1] + rb[3]) - (body0[1] + bh)

        if 'centerX' in e:
            ids = e['centerX'] if isinstance(e['centerX'], list) else [e['centerX']]
            refs = [placed[rid][0] for rid in ids]
            cx = (min(r[0] for r in refs) + max(r[0] + r[2] for r in refs)) / 2
            nx = cx - body_cx_off
        if 'centerY' in e:
            ids = e['centerY'] if isinstance(e['centerY'], list) else [e['centerY']]
            refs = [placed[rid][0] for rid in ids]
            cy = (min(r[1] for r in refs) + max(r[1] + r[3] for r in refs)) / 2
            ny = cy - body_cy_off

        nx += float(e.get('dx', 0))
        ny += float(e.get('dy', 0))
        if t == 'group':
            e['dx'] = round(nx, 2)
            e['dy'] = round(ny, 2)
        else:
            e['x'] = round(nx, 2)
            e['y'] = round(ny, 2)
        strip_after = list(REL_KEYS) + ['relGap', 'gapX', 'gapY']
        if not use_own_gap:
            strip_after.append('gap')
        if t != 'group':
            strip_after.extend(('dx', 'dy'))
        for k in strip_after:
            e.pop(k, None)
        if t in ('row', 'col', 'group'):
            _record_elem(e)
        elif e.get('id'):
            placed[e['id']] = (_shift_box(body0, e['x'], e['y']), _shift_full(full0, e['x'], e['y']))

    # Unified topological resolution for relative elements and auto-fit containers (`frame`/`cloudzone`/`k8s`/`state`/`c4`)
    pending_rel: list[tuple[int, dict]] = []
    pending_frames: list[tuple[int, dict]] = []
    for idx, e in enumerate(out):
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t in _CONTAINS_MACRO_TYPES and e.get('contains'):
            pending_frames.append((idx, e))
            continue
        if t == 'boundary' and e.get('between'):
            continue
        if t == 'brace' and (e.get('targets') or e.get('target') or e.get('for')):
            continue
        if t == 'bubble' and e.get('to'):
            continue
        if any(k in e for k in REL_KEYS):
            pending_rel.append((idx, e))
            continue
        _record_elem(e)

    frame_depth: dict[str, int] = {}
    resolved_frame_indices: list[tuple[int, int]] = []  # (out_idx, depth)
    max_iters = len(pending_rel) + len(pending_frames) + 2
    for _pass in range(max_iters):
        if not pending_rel and not pending_frames:
            break
        progressed = False

        next_rel = []
        for idx, e in pending_rel:
            refs = _ref_ids_for(e)
            if all(rid in placed for _, rid in refs):
                _resolve_rel_elem(idx, e)
                progressed = True
            else:
                next_rel.append((idx, e))
        pending_rel = next_rel

        next_frames = []
        for idx, f in pending_frames:
            kids = f['contains']
            if not isinstance(kids, list) or not kids:
                chet(f"frame '{f.get('id', '?')}': contains must be a non-empty list of ids")
            if not all(k in placed for k in kids):
                next_frames.append((idx, f))
                continue
            progressed = True
            fulls = [placed[k][1] for k in kids]
            pad = f.get('padding', 26)
            if isinstance(pad, (list, tuple)) and len(pad) == 2:
                px, py = float(pad[0]), float(pad[1])
            else:
                px = py = float(pad)
            if 'padX' in f:
                px = float(f['padX'])
            if 'padY' in f:
                py = float(f['padY'])
            eff_zone = resolve_cloud_zone(f)
            cmeta = CLOUD_ZONE_META.get(eff_zone) or {}
            has_cloud_meta = bool(cmeta)
            ft = f.get('t')
            head_title = f.get('title') or f.get('text') or f.get('name')
            has_head = bool(head_title or f.get('icon') or f.get('logo') or f.get('sub') or f.get('tag')
                            or has_cloud_meta or ft in ('k8s', 'state', 'c4', 'cloudzone'))
            extra_top = 34 if (has_cloud_meta or ft in ('k8s', 'state', 'c4', 'cloudzone')) else (24 if has_head else 0)
            pl = float(f.get('padLeft', px))
            pr = float(f.get('padRight', px))
            pt = float(f.get('padTop', py + extra_top))
            pb = float(f.get('padBottom', py))
            fx = round(min(b[0] for b in fulls) - pl, 2)
            fy = round(min(b[1] for b in fulls) - pt, 2)
            fw = round(max(b[2] for b in fulls) + pr - fx, 2)
            fh = round(max(b[3] for b in fulls) + pb - fy, 2)
            # Ensure auto-fit frame is always wide enough for its top-left pill/title/icon + top-right sub/tag
            pill_txt = cmeta.get('pill') or ('ns' if ft == 'k8s' else '')
            pill_w = (len(pill_txt) * 13 * 0.62 + 24) if pill_txt else 0
            title_w = len(str(head_title or '')) * f.get('size', 16) * 0.58 if head_title else 0
            raw_tag = f.get('tag')
            tag_txt = raw_tag if isinstance(raw_tag, str) else (raw_tag.get('text', '') if isinstance(raw_tag, dict) else '')
            sub_txt = f.get('sub') or tag_txt
            sub_w = len(str(sub_txt)) * 14 * 0.58 if sub_txt else 0
            has_ic = bool(f.get('icon') or f.get('logo') or cmeta.get('icon'))
            ic_w = 36 if has_ic else 12
            min_head_w = ic_w + pill_w + (10 if pill_w else 0) + title_w + (26 + sub_w if sub_w else 0) + 18
            if fw < min_head_w:
                cx_f = fx + fw / 2
                fw = round(min_head_w, 2)
                fx = round(cx_f - fw / 2, 2)
            f['x'], f['y'], f['w'], f['h'] = fx, fy, fw, fh
            f.setdefault('under', True)
            if ft == 'state' and not f.get('kind'):
                f['kind'] = 'composite'
            elif ft == 'k8s' and not f.get('kind'):
                f['kind'] = 'namespace'
            elif ft == 'c4' and not f.get('kind'):
                f['kind'] = 'boundary'
            depth = 1 + max((frame_depth.get(k, 0) for k in kids), default=0)
            if f.get('id'):
                frame_depth[f['id']] = depth
                box = (fx, fy, fw, fh)
                placed[f['id']] = (box, (fx, fy, fx + fw, fy + fh))
            resolved_frame_indices.append((idx, depth))
            for k in ('contains', 'padding', 'padX', 'padY', 'padLeft', 'padRight', 'padTop', 'padBottom'):
                f.pop(k, None)
        pending_frames = next_frames

        if not progressed:
            if pending_rel:
                idx0, e0 = pending_rel[0]
                eid0 = e0.get('id') or f'#{idx0}'
                for prop, rid in _ref_ids_for(e0):
                    if rid not in placed:
                        chet(f"element '{eid0}': {prop}='{rid}' matches no earlier placed element id")
            if pending_frames:
                _idx0, f0 = pending_frames[0]
                missing = [k for k in f0['contains'] if k not in placed]
                chet(f"frame '{f0.get('id', '?')}': contains references unknown or circular id(s): {', '.join(missing)}")

    # Ensure outer nested auto-fit frames precede inner frames in `out` so outer fills never cover inner borders
    if len(resolved_frame_indices) >= 2 and len({d for _, d in resolved_frame_indices}) > 1:
        frame_slots = sorted(idx for idx, _ in resolved_frame_indices)
        ordered_frames = [out[idx] for idx, _ in sorted(resolved_frame_indices, key=lambda x: (-x[1], x[0]))]
        for slot, f_obj in zip(frame_slots, ordered_frames):
            out[slot] = f_obj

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

    # Pass 4: Resolve `brace` with `targets` / `target` / `for` and `bubble` with `to`
    for e in out:
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t == 'brace':
            raw_tgts = e.get('targets') or e.get('target') or e.get('for')
            if not raw_tgts:
                continue
            tids = raw_tgts if isinstance(raw_tgts, list) else [raw_tgts]
            missing = [tid for tid in tids if tid not in placed]
            if missing:
                chet(f"brace '{e.get('id', '?')}': targets references unknown id(s): {', '.join(missing)}")
            fulls = [placed[tid][1] for tid in tids]
            x0 = min(b[0] for b in fulls)
            y0 = min(b[1] for b in fulls)
            x1 = max(b[2] for b in fulls)
            y1 = max(b[3] for b in fulls)
            side = str(e.get('side', 'right')).strip().lower()
            gap = float(e.get('gap', 12))
            depth = float(e.get('depth', 18))
            if side == 'right':
                e['x'] = round(x1 + gap, 2)
                e['y'] = round(y0, 2)
                e['w'] = round(depth, 2)
                e['h'] = round(max(28.0, y1 - y0), 2)
            elif side == 'left':
                e['x'] = round(x0 - gap - depth, 2)
                e['y'] = round(y0, 2)
                e['w'] = round(depth, 2)
                e['h'] = round(max(28.0, y1 - y0), 2)
            elif side == 'top':
                e['x'] = round(x0, 2)
                e['y'] = round(y0 - gap - depth, 2)
                e['w'] = round(max(28.0, x1 - x0), 2)
                e['h'] = round(depth, 2)
            else:  # bottom
                e['side'] = 'bottom'
                e['x'] = round(x0, 2)
                e['y'] = round(y1 + gap, 2)
                e['w'] = round(max(28.0, x1 - x0), 2)
                e['h'] = round(depth, 2)
            for k in ('targets', 'target', 'for', 'gap'):
                e.pop(k, None)
            if e.get('id'):
                _record_elem(e)
        elif t == 'bubble' and e.get('to'):
            tid = e['to']
            if tid not in placed:
                chet(f"bubble '{e.get('id', '?')}': to='{tid}' references unknown id")
            tb, tf = placed[tid]
            tcx, tcy = tb[0] + tb[2] / 2, tb[1] + tb[3] / 2
            # Auto-position bubble centered above target if x/y omitted (avoids adjacent DAG ranks)
            bw = float(e['w']) if e.get('w') is not None else None
            bh = float(e['h']) if e.get('h') is not None else None
            if 'x' not in e or 'y' not in e or (not e.get('tail') and not e.get('tailSide') and (bw is None or bh is None)):
                probe = copy.deepcopy(e)
                probe.pop('to', None)
                probe['x'], probe['y'] = 0, 0
                b0, _ = _measure_expanded_bounds(probe, bung_fn, shapes)
                if bw is None:
                    bw = max(b0[2], 140.0)
                if bh is None:
                    bh = max(b0[3], 56.0)
                e.setdefault('x', round(tcx - bw / 2, 2))
                e.setdefault('y', round(tf[1] - bh - 24, 2))
            if not e.get('tail') and not e.get('tailSide'):
                bx = float(e['x']) + (bw if bw is not None else 160.0) / 2
                by = float(e['y']) + (bh if bh is not None else 64.0) / 2
                dx_b, dy_b = tcx - bx, tcy - by
                if abs(dx_b) <= max(24.0, tb[2] * 0.35):
                    e['tail'] = 'bottom' if dy_b >= 0 else 'top'
                elif abs(dx_b) > abs(dy_b) * 1.4:
                    e['tail'] = 'right' if dx_b > 0 else 'left'
                elif dy_b >= 0:
                    e['tail'] = 'bl' if dx_b < 0 else 'br'
                else:
                    e['tail'] = 'tl' if dx_b < 0 else 'tr'
            e.pop('to', None)
            if e.get('id'):
                _record_elem(e)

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
                        'text': txt, 'size': sz, 'color': c, 'fill': fill_tok, 'weight': 1.5, 'rough': 0,
                        '_no_accent': True})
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
                        'text': txt, 'size': sz, 'color': c, 'fill': fill_tok, 'weight': 1.5, 'rough': 0,
                        '_no_accent': True})
    return out


def expand_callout(e, hinh, chet):
    """Expand `callout`: two dashed zoom-in projection cone lines from `from` to detail frame `to`."""
    a_id, b_id = e.get('from'), e.get('to')
    if a_id not in hinh:
        chet(f"callout: from='{a_id}' matches no id")
    if b_id not in hinh:
        chet(f"callout: to='{b_id}' matches no id")
    A, B = hinh[a_id], hinh[b_id]
    ax0, ay0 = A['x'], A['y'] - A.get('padT', 0)
    ax1, ay1 = A['x'] + A['w'] + A.get('padR', 0), A['y'] + A['h']
    bx0, by0 = B['x'], B['y'] - B.get('padT', 0)
    bx1, by1 = B['x'] + B['w'] + B.get('padR', 0), B['y'] + B['h']
    acx, acy = (ax0 + ax1) / 2, (ay0 + ay1) / 2
    bcx, bcy = (bx0 + bx1) / 2, (by0 + by1) / 2
    dx, dy = bcx - acx, bcy - acy
    c = e.get('color', 'muted')
    w = e.get('weight', 1.5)
    dashed = e.get('dashed', True)
    dotted = e.get('dotted')
    op = e.get('opacity')
    cid = e.get('id') or f'zoom_{a_id}_{b_id}'
    if abs(dx) >= abs(dy):
        if dx >= 0:  # B is right of A
            p1, q1 = (ax1, ay0), (bx0, by0)
            p2, q2 = (ax1, ay1), (bx0, by1)
        else:        # B is left of A
            p1, q1 = (ax0, ay0), (bx1, by0)
            p2, q2 = (ax0, ay1), (bx1, by1)
    else:
        if dy >= 0:  # B is below A
            p1, q1 = (ax0, ay1), (bx0, by0)
            p2, q2 = (ax1, ay1), (bx1, by0)
        else:        # B is above A
            p1, q1 = (ax0, ay0), (bx0, by1)
            p2, q2 = (ax1, ay0), (bx1, by1)
    extra = {'color': c, 'dashed': dashed, 'weight': w, 'under': True, '_groups': [f'grp_{cid}']}
    if dotted is not None:
        extra['dotted'] = dotted
    if op is not None:
        extra['opacity'] = op
    return [
        dict({'t': 'line', 'id': f'{cid}~gly~z0', 'points': [[p1[0], p1[1]], [q1[0], q1[1]]]}, **extra),
        dict({'t': 'line', 'id': f'{cid}~gly~z1', 'points': [[p2[0], p2[1]], [q2[0], q2[1]]]}, **extra),
    ]


# ───────────────────────── component corner/edge tags ─────────────────────────
# Component types with a top header strip / title bar where border-centered tags (`y - ph/2`) graze header text
_HEADER_STRIP_TYPES = frozenset({
    'entity', 'card', 'table', 'uml', 'swimlane', 'frame', 'cloudzone', 'window', 'code',
})


def _has_top_header_strip(e) -> bool:
    """Return True when component `e` renders a top header strip or title bar right below its top border."""
    if not isinstance(e, dict):
        return False
    et = str(e.get('t') or '').strip().lower()
    if et in _HEADER_STRIP_TYPES:
        return True
    if et == 'node' and e.get('preset'):
        try:
            _canon, entry = VC.resolve_preset(e['preset'])
        except Exception:
            entry = None
        if entry:
            base_t = str(entry[0] or '').strip().lower()
            if base_t in _HEADER_STRIP_TYPES:
                return True
            defaults = entry[4] if len(entry) > 4 and isinstance(entry[4], dict) else {}
            base_kind = str(e.get('kind') or defaults.get('kind') or '').strip().lower()
            if base_t == 'state' and (base_kind == 'composite' or any(e.get(k) for k in ('actions', 'entry', 'do', 'exit'))):
                return True
            if base_t == 'k8s' and base_kind in ('namespace', 'ns'):
                return True
            if base_t == 'c4' and base_kind == 'boundary':
                return True
        return False
    if et == 'state' and (
        str(e.get('kind', '')).strip().lower() == 'composite'
        or any(e.get(k) for k in ('actions', 'entry', 'do', 'exit'))
    ):
        return True
    if et == 'k8s' and str(e.get('kind', '')).strip().lower() in ('namespace', 'ns'):
        return True
    if et == 'c4' and str(e.get('kind', '')).strip().lower() == 'boundary':
        return True
    return False


def build_component_tags(e, body_box, accent_tokens):
    """Build compact status/metric pill boxes for `tag` / `tags` on a component.

    Automatically avoids the top-right corner when the component already carries an icon badge there,
    and perches top-edge tags cleanly on the top rim of header-strip components (`entity`, `card`,
    `table`, `uml`, `swimlane`, `frame`, `cloudzone`, etc.) so they never graze header titles.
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
    icon_pos = str(e.get('iconPos', '')).strip().lower()
    has_tr_icon = has_icon and icon_pos not in ('tl', 'top-left', 'bl', 'bottom-left', 'br', 'bottom-right', 'left')
    has_header_strip = _has_top_header_strip(e)
    default_col = e.get('color', 'l4')
    if default_col not in accent_tokens and default_col != 'muted':
        default_col = 'l4'

    # Pre-measure tags so multi-tag rows avoid overlapping corner icons and never stack on each other
    parsed = []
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
        raw_p = str(spec.get('pos', default_pos)).strip().lower()
        pos = {
            'top-left': 'tl', 'top-right': 'tr', 'top-center': 'top', 'tc': 'top',
            'bottom-left': 'bl', 'bottom-right': 'br', 'bottom-center': 'bottom', 'bc': 'bottom',
        }.get(raw_p, raw_p)
        if pos not in ('tl', 'tr', 'top', 'bl', 'br', 'bottom'):
            pos = 'tl'
        parsed.append((k, spec, txt, sz, tc, tf, pw, ph, pos))

    # Lift `tl` row clear above the shape if a wide/multi-tag row would collide with a top-right icon badge
    tl_items = [p for p in parsed if p[8] == 'tl']
    tl_total_w = sum(p[6] for p in tl_items) + 6 * max(0, len(tl_items) - 1)
    lift_tl = bool(has_tr_icon and tl_items and (4 + tl_total_w > w - 24))

    cursors = {
        'tl': (x + (w - tl_total_w) / 2) if lift_tl else (x + 4),
        'tr': x + w - 4,
        'bl': x + 4,
        'br': x + w - 4,
    }
    for edge in ('top', 'bottom'):
        e_items = [p for p in parsed if p[8] == edge]
        tot_w = sum(p[6] for p in e_items) + 6 * max(0, len(e_items) - 1)
        cursors[edge] = x + (w - tot_w) / 2

    out = []
    for k, spec, txt, sz, tc, tf, pw, ph, pos in parsed:
        if pos == 'tl':
            tx = cursors['tl']
            if lift_tl:
                ty = y - ph - 6
            elif has_header_strip:
                ty = y - ph + 3
            else:
                ty = y - ph / 2 - 2
            cursors['tl'] = tx + pw + 6
        elif pos == 'tr':
            tx = cursors['tr'] - pw
            ty = (y - ph + 3) if has_header_strip else (y - ph / 2 - 2)
            cursors['tr'] = tx - 6
        elif pos == 'top':
            tx = cursors['top']
            ty = y - ph - 4
            cursors['top'] = tx + pw + 6
        elif pos == 'bl':
            tx = cursors['bl']
            ty = y + h - ph / 2 + 2
            cursors['bl'] = tx + pw + 6
        elif pos == 'br':
            tx = cursors['br'] - pw
            ty = y + h - ph / 2 + 2
            cursors['br'] = tx - 6
        else:  # bottom
            tx = cursors['bottom']
            ty = y + h + 4
            cursors['bottom'] = tx + pw + 6

        out.append({
            't': 'box', 'id': f'{pid}~gly~tag{k}',
            'x': round(tx, 1), 'y': round(ty, 1), 'w': round(pw, 1), 'h': round(ph, 1),
            'text': txt, 'size': sz, 'color': tc, 'fill': tf,
            'weight': 1.5, 'rough': 0, '_no_accent': not bool(spec.get('color')),
        })
    return out
