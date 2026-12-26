"""Auto-Fix Geometric Linter (`ve.py --fix`) for Excalidraw figure specs.

Pure Python 3 stdlib module (zero Playwright/external dependencies) that detects
and deterministically repairs common geometric lint issues in diagram specs:
- Tight or overflowing boxes (`w` / `h` / `cw` / `ch` / `cols` expansion)
- Colliding arrow labels (`labelDy` / `labelDx` / `labelAt` adjustment) & arrow route detours
- Overlapping sibling explicit-coordinate nodes (minimal separation along smallest penetration axis)
- Negative explicit canvas coordinates (safe uniform shift) and free-text border/overlap collisions

Every candidate mutation is verified against `ve_core.dung()` + `ve_lint.soat()`
under a strict monotonic safety guard: mutations that raise `Loi`/errors or increase
warning counts are never accepted, and the caller's input spec dict is never mutated.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import json
import math
import pathlib
import re
import sys
from typing import Any

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)
_ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
_ENG_DIR = str(_ROOT_DIR / 'engine')
if _ENG_DIR not in sys.path:
    sys.path.insert(0, _ENG_DIR)

import ve_autolayout as VAL  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_fs_guard as FSG  # noqa: E402
import ve_layout as VLAY  # noqa: E402
import ve_lint as _vl  # noqa: E402
import ve_metrics as _vm  # noqa: E402


# ───────────────────────── constants & regexes ─────────────────────────
_SHAPE_CONTAINER_KEYS = ('elements', 'components', 'thanhPhan', 'shapes')
_ARROW_CONTAINER_KEYS = ('arrows', 'muiTen')

# Non-node / container / overlay element types excluded from sibling overlap checks
_NON_SIBLING_OVERLAP_TYPES = frozenset({
    'frame', 'cloudzone', 'arrow', 'line', 'text', 'boundary', 'callout', 'note',
    'group', 'row', 'col', 'brace', 'axis', 'span', 'legend',
    'fanout', 'fanin', 'pair', 'badge', 'cross', 'check', 'anchor', 'raw',
})

# Types whose dimensions are controlled via `w` and `h`
_WH_SIZABLE_TYPES = frozenset({
    'box', 'ellipse', 'diamond', 'card', 'frame', 'cloudzone',
    'db', 'cache', 'bucket', 'queue', 'pipe', 'gateway', 'lb', 'service',
    'stack', 'window', 'cloud', 'doc', 'monitor', 'ai', 'rack',
    'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'bus', 'node',
    'c4', 'k8s', 'uml', 'state', 'sticky', 'bubble', 'code',
})

_REL_POS_KEYS = frozenset(VLAY.REL_KEYS)

# Regex parsers for actionable hints inside `ve_lint.soat()` messages
_RE_LAB_AT_LEAST_DY = re.compile(r'labelDy(?:\s+of)?\s+at\s+least\s+(\d+(?:\.\d+)?)|at\s+least\s+(\d+(?:\.\d+)?)\s+units\s+of\s+labelDy', re.I)
_RE_LAB_AT_LEAST_DX = re.compile(r'labelDx\s+at\s+least\s+(\d+(?:\.\d+)?)', re.I)
_RE_LABEL_SPANS = re.compile(r'spans\s+(\d+(?:\.\d+)?)\s+along\s+an\s+arrow\s+only\s+(\d+(?:\.\d+)?)\s+long', re.I)
_RE_LABEL_OVERLAPS_HEAD = re.compile(r'\((\d+(?:\.\d+)?)\s+along\s+a\s+(\d+(?:\.\d+)?)-long\s+arrow\)\s+overlaps\s+its\s+own\s+arrowhead', re.I)
_RE_ARROW_TOO_SHORT = re.compile(r'^arrow (.+?) → (.+?) is only (\d+(?:\.\d+)?) long for (\d+) head\(s\)')
_RE_WIDTH_TOO_WIDE = re.compile(r'too\s+wide|text\s+shrinks\s+to\s+0\.\d+|smallest\s+text\s+[\d.]+px\s*\([^)]*\)\s*is\s+below', re.I)
_RE_SHAPE_GREW = re.compile(r"^shape '([^']+)' grew from (\d+)×(\d+) to (\d+)×(\d+)")
_RE_SHAPE_WRAPPED = re.compile(r"in shape '([^']+)' wrapped .*?widen `w` \(`cw`\) to about (\d+)")
_RE_ROUTE_SLIDE = re.compile(r"^arrow (.+?) → (.+?) uses route='(hv|vh)' .*?: use '(vhv|hvh)'")
_RE_ARROW_CROSS_SHAPE = re.compile(r"^arrow (.+?) → (.+?) crosses shape '([^']+)': (.+) clears it$")
_RE_TEXT_OVERLAP = re.compile(r"^text “([^”]+)” overlaps text “([^”]+)”:\s*move it to y≈(-?\d+(?:\.\d+)?) \(down [^)]+\) or y≈(-?\d+(?:\.\d+)?)")
_RE_TEXT_BORDER = re.compile(r"^text “([^”]+)” (?:straddles|crosses|touches) the border of shape '([^']+)'[^:]*:\s*(.+)$")
_RE_COORD_SUGGEST = re.compile(r'([xy])≈(-?\d+(?:\.\d+)?)')
_RE_QUOTED_KV = re.compile(r'"(\w+)":\s*("(?:[^"]*)"|-?\d+(?:\.\d+)?)')

# Composite/macro types whose full X-span must never be split during horizontal gap compaction
_ATOMIC_HORIZONTAL_TYPES = frozenset({
    'group', 'row', 'col', 'table', 'cells', 'grid', 'sequence', 'swimlane',
    'lanes', 'tree', 'flow', 'gantt', 'mindmap', 'plot', 'bar', 'donut', 'legend',
})
_CONTAINER_BG_TYPES = frozenset({'frame', 'cloudzone'})


# ───────────────────────── Public Dataclasses ─────────────────────────
@dataclass
class FixAction:
    """Single deterministic geometric mutation applied during auto-fix."""
    target_id: str | int
    field: str
    old_value: Any
    new_value: Any
    reason: str
    round_num: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            'target_id': self.target_id,
            'field': self.field,
            'old_value': self.old_value,
            'new_value': self.new_value,
            'reason': self.reason,
            'round_num': self.round_num,
        }


@dataclass
class AutoFixResult:
    """Outcome of running `autofix_spec()` or `autofix_file()`."""
    spec: dict[str, Any]
    actions: list[FixAction] = field(default_factory=list)
    warnings_before: list[str] = field(default_factory=list)
    warnings_after: list[str] = field(default_factory=list)
    rounds: int = 0
    changed: bool = False
    compile_error: str | None = None
    diagnostics_before: list[dict[str, Any]] = field(default_factory=list)
    diagnostics_after: list[dict[str, Any]] = field(default_factory=list)
    metrics_before: dict[str, Any] | None = None
    metrics_after: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        mb = self.metrics_before.to_dict() if hasattr(self.metrics_before, 'to_dict') else self.metrics_before
        ma = self.metrics_after.to_dict() if hasattr(self.metrics_after, 'to_dict') else self.metrics_after
        return {
            'changed': self.changed,
            'rounds': self.rounds,
            'compile_error': self.compile_error,
            'warnings_before_count': len(self.warnings_before),
            'warnings_after_count': len(self.warnings_after),
            'warnings_before': list(self.warnings_before),
            'warnings_after': list(self.warnings_after),
            'actions_count': len(self.actions),
            'actions': [a.to_dict() for a in self.actions],
            'diagnostics_before': list(self.diagnostics_before),
            'diagnostics_after': list(self.diagnostics_after),
            'metrics_before': dict(mb) if isinstance(mb, dict) else None,
            'metrics_after': dict(ma) if isinstance(ma, dict) else None,
        }


# ───────────────────────── Numeric & Text Metrics ─────────────────────────
def _snap_up(val: float, step: int = 4) -> int:
    return int(math.ceil(val / step) * step)


def _snap_nearest(val: float, step: int = 4) -> int:
    return int(round(val / step) * step)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _est_line_w(line: str, fs: float, *, mono: bool = False) -> float:
    """Estimate rendered Nunito (or IBM Plex Mono) pixel width of one line of text via `ve_metrics`."""
    return _vm.est_text_width(line, size=fs, mono=mono)


def _est_text_w(text: str, fs: float, *, mono: bool = False) -> float:
    return _vm.est_text_width(text, size=fs, mono=mono)


def _est_text_h(text: str, fs: float, *, line_height: float = 1.25) -> float:
    return _vm.est_text_height(text, size=fs, line_h=line_height)


def _build_lint_conv(sk: list[dict], raw: list[dict]) -> list[dict]:
    """Pure-Python Excalidraw `conv` synthesizer with realistic Nunito widths & shape growth.

    Starts from `ve_lint._synth_conv()` (which uses `ve_metrics.est_text_box`) and simulates
    Excalidraw's bound-text box auto-growth so `ve_lint.soat()` Rules 0, 1, and 3d fire
    accurately without launching Chromium.
    """
    conv = _vl._synth_conv(sk, raw)
    by_id = {e.get('id'): e for e in conv}
    sk_by_id = {s.get('id'): s for s in sk if s.get('id')}

    # Simulate Excalidraw bound-text fit & shape auto-growth for solid shapes
    for e in conv:
        if e.get('type') != 'text' or not e.get('containerId'):
            continue
        cid = e['containerId']
        container = by_id.get(cid)
        if not container:
            continue
        ctype = container.get('type')
        if ctype in ('rectangle', 'ellipse', 'diamond') and container.get('strokeColor') != 'transparent':
            orig = sk_by_id.get(cid, container)
            sw = float(orig.get('width', container.get('width', 0)))
            sh = float(orig.get('height', container.get('height', 0)))
            txt = str(e.get('text', ''))
            fs = float(e.get('fontSize', 20))
            tw, th = _vm.est_text_box(txt, size=fs, mono=False, line_h=1.25)
            he = {'rectangle': 1.0, 'ellipse': 0.72, 'diamond': 0.52}[ctype]
            pad_w = {'rectangle': 10.0, 'ellipse': 12.0, 'diamond': 16.0}[ctype]
            pad_h = {'rectangle': 8.0, 'ellipse': 10.0, 'diamond': 12.0}[ctype]
            need_w = (tw + pad_w) / he
            need_h = (th + pad_h) / he
            if tw + pad_w > sw * he + 2.0 or th + pad_h > sh * he + 2.0:
                new_cw = max(sw, need_w)
                new_ch = max(sh, need_h)
                container['width'] = new_cw
                container['height'] = new_ch
                e['width'] = tw
                e['height'] = th
                e['x'] = float(container['x']) + (new_cw - tw) / 2.0
                e['y'] = float(container['y']) + (new_ch - th) / 2.0

    return conv


# ───────────────────────── Spec Element Indexing ─────────────────────────
@dataclass
class _SpecEntry:
    entry_idx: int
    elem: dict[str, Any]
    container: list[Any]
    list_idx: int
    container_key: str
    parent_type: str | None = None
    prefix: str = ''
    is_arrow_bucket: bool = False

    @property
    def resolved_id(self) -> str | None:
        eid = self.elem.get('id')
        if isinstance(eid, str) and eid:
            return f'{self.prefix}{eid}' if self.prefix else eid
        return None

    @property
    def target_label(self) -> str | int:
        rid = self.resolved_id
        if rid:
            return rid
        if self.elem.get('t') == 'arrow' or self.is_arrow_bucket:
            fr, to = self.elem.get('from'), self.elem.get('to')
            if fr and to:
                return f'{fr}->{to}'
        return self.entry_idx

    @property
    def effective_type(self) -> str:
        t = self.elem.get('t')
        if isinstance(t, str) and t:
            return t
        return 'arrow' if self.is_arrow_bucket else 'box'


def _collect_spec_entries(spec: dict[str, Any]) -> list[_SpecEntry]:
    """Collect mutable references to every spec element across `elements` and legacy keys."""
    entries: list[_SpecEntry] = []

    def _walk_list(lst: list[Any], ckey: str, *, parent_type: str | None = None,
                   prefix: str = '', is_arrow_bucket: bool = False) -> None:
        for idx, item in enumerate(lst):
            if not isinstance(item, dict):
                continue
            ent = _SpecEntry(
                entry_idx=len(entries),
                elem=item,
                container=lst,
                list_idx=idx,
                container_key=ckey,
                parent_type=parent_type,
                prefix=prefix,
                is_arrow_bucket=is_arrow_bucket,
            )
            entries.append(ent)
            t = item.get('t')
            if t in ('group', 'row', 'col') and isinstance(item.get('elements'), list):
                child_pref = (prefix + str(item.get('prefix', ''))) if t == 'group' else prefix
                _walk_list(item['elements'], f'{ckey}[{idx}].elements',
                           parent_type=t, prefix=child_pref, is_arrow_bucket=False)

    for key in _SHAPE_CONTAINER_KEYS:
        val = spec.get(key)
        if isinstance(val, list):
            _walk_list(val, key, is_arrow_bucket=False)
    for key in _ARROW_CONTAINER_KEYS:
        val = spec.get(key)
        if isinstance(val, list):
            _walk_list(val, key, is_arrow_bucket=True)
    return entries


def _build_compile_elements(spec: dict[str, Any], entries: list[_SpecEntry],
                            base_dir: pathlib.Path | None = None) -> list[dict[str, Any]]:
    """Build a throwaway deep-copied element list tagged with `_af_idx` for `ve_core.dung()`."""
    id_to_entry_idx: dict[int, int] = {id(ent.elem): ent.entry_idx for ent in entries}

    def _clone_tagged(item: Any, *, default_t: str | None = None) -> Any:
        if not isinstance(item, dict):
            return copy.deepcopy(item)
        cloned = copy.deepcopy(item)
        if default_t and 't' not in cloned:
            cloned['t'] = default_t
        eidx = id_to_entry_idx.get(id(item))
        if eidx is not None:
            cloned['_af_idx'] = eidx
        t = cloned.get('t')
        if t in ('group', 'row', 'col') and isinstance(item.get('elements'), list):
            cloned['elements'] = [_clone_tagged(ch) for ch in item['elements']]
        return cloned

    els: list[Any] = []
    if 'elements' in spec and isinstance(spec['elements'], list):
        els.extend(_clone_tagged(it) for it in spec['elements'])
    for key in ('components', 'thanhPhan', 'shapes'):
        if isinstance(spec.get(key), list):
            els.extend(_clone_tagged(it, default_t='box') for it in spec[key])
    for key in _ARROW_CONTAINER_KEYS:
        if isinstance(spec.get(key), list):
            els.extend(_clone_tagged(it, default_t='arrow') for it in spec[key])

    if spec.get('extends') is not None:
        ext_raw = spec['extends']
        if not isinstance(ext_raw, str) or not ext_raw.strip():
            raise ValueError('extends must be a non-empty string path')
        if base_dir is None:
            raise ValueError(f"cannot resolve extends '{ext_raw}' without base_dir")
        ext_path = FSG.resolve_confined_path(
            ext_raw.strip(),
            base_dir=base_dir,
            root_dir=base_dir,
            label='extends',
        )
        if not ext_path.is_file():
            raise ValueError(f"extends file not found: '{ext_raw}'")
        base_els = _vc.nap(ext_path, root_dir=base_dir)
        bo = set(spec.get('remove', []))
        kept = [x for x in base_els if x.get('id') not in bo]
        if spec.get('dimBase', True):
            kept = [{'t': 'group', 'dim': True, 'elements': kept}]
        els = kept + els
    return els


# ───────────────────────── Evaluation & Supplemental Geometry Audit ─────────────────────────
@dataclass
class _OverlapIssue:
    entry_a: int
    entry_b: int
    id_a: str | int
    id_b: str | int
    box_a: tuple[float, float, float, float]
    box_b: tuple[float, float, float, float]
    ow: float
    oh: float
    warning: str


@dataclass
class _TightBoxIssue:
    entry_idx: int
    target_id: str | int
    elem_type: str
    cur_w: float
    cur_h: float
    req_w: float
    req_h: float
    sub_index: int | None = None
    warning: str = ''


@dataclass
class _ScaleMetrics:
    diagram_w: float
    diagram_h: float
    col: float
    max_w: float
    max_h: float
    scale: float
    min_font: float
    min_font_text: str
    smallest_px: float


@dataclass
class _EvalReport:
    compile_error: str | None = None
    hard_errors: list[str] = field(default_factory=list)
    soft_warnings: list[str] = field(default_factory=list)
    geo_warnings: list[str] = field(default_factory=list)
    diagnostics: list[_vl.Diagnostic] = field(default_factory=list)
    metrics: _vm.DiagramMetrics | None = None
    sk: list[dict] = field(default_factory=list)
    raw: list[dict] = field(default_factory=list)
    conv: list[dict] = field(default_factory=list)
    hinh: dict[str, dict] = field(default_factory=dict)
    lint_arrows: list[tuple] = field(default_factory=list)
    goc: list[dict] = field(default_factory=list)
    entries: list[_SpecEntry] = field(default_factory=list)
    overlaps: list[_OverlapIssue] = field(default_factory=list)
    tight_boxes: list[_TightBoxIssue] = field(default_factory=list)
    neg_bounds: tuple[float, float] | None = None
    scale_metrics: _ScaleMetrics | None = None
    has_detours: bool = True

    @property
    def all_warnings(self) -> list[str]:
        if self.compile_error:
            return [self.compile_error]
        return list(dict.fromkeys(self.hard_errors + self.soft_warnings + self.geo_warnings))


def _check_composite_and_primitive_boxes(
    sk: list[dict],
    hinh: dict[str, dict],
    entries: list[_SpecEntry],
) -> tuple[list[_TightBoxIssue], list[str]]:
    """Detect tight/overflowing boxes on primitives, composite macros, entities, cards, and cells."""
    issues: list[_TightBoxIssue] = []
    extra_warns: list[str] = []
    by_res_id = {e.resolved_id: e for e in entries if e.resolved_id}
    seen_targets: set[tuple[int, int | None]] = set()

    # Map anonymous skeleton shapes back via coordinates if no id
    def _find_entry_for_shape(sid: str | None, s: dict) -> tuple[_SpecEntry | None, int | None]:
        if sid:
            if sid in by_res_id:
                return by_res_id[sid], None
            # Composite sub-id like `eid~hdr`, `eid~fields`, `eid~body`
            if '~' in sid:
                root_id = sid.split('~', 1)[0]
                if root_id in by_res_id:
                    return by_res_id[root_id], None
            # Cell/table/grid sub-id like `cellsId.2`, `gridId.0.1`, `tblId.h.1`
            if '.' in sid:
                root_id, _, tail = sid.partition('.')
                if root_id in by_res_id:
                    if tail.isdigit():
                        return by_res_id[root_id], int(tail)
                    parts = tail.split('.')
                    if len(parts) == 2 and parts[1].isdigit():
                        return by_res_id[root_id], int(parts[1])
        # Check groupIds `grp_<id>` for ghost label boxes inside composite shapes
        for gid in s.get('groupIds') or ():
            if isinstance(gid, str) and gid.startswith('grp_'):
                root_id = gid[4:]
                if root_id in by_res_id:
                    return by_res_id[root_id], None
        # Fallback: match anonymous primitive shape by exact x, y, w, h, text
        stxt = (s.get('label') or {}).get('text')
        for ent in entries:
            el = ent.elem
            if ent.resolved_id is not None:
                continue
            if (el.get('t') in ('box', 'ellipse', 'diamond')
                    and _is_num(el.get('x')) and _is_num(el.get('y'))
                    and _is_num(el.get('w')) and _is_num(el.get('h'))
                    and abs(float(el['x']) - float(s.get('x', -1e9))) < 1e-3
                    and abs(float(el['y']) - float(s.get('y', -1e9))) < 1e-3
                    and abs(float(el['w']) - float(s.get('width', -1e9))) < 1e-3
                    and abs(float(el['h']) - float(s.get('height', -1e9))) < 1e-3
                    and (stxt is None or str(el.get('text', '')) == str(stxt))):
                return ent, None
        return None, None

    for ent in entries:             # a label with a `sub`: the size was worked out when the two were placed
        el = ent.elem
        shape = hinh.get(ent.resolved_id or f"{el.get('t')}@{el.get('x')},{el.get('y')}") or {}
        if shape.get('_need'):
            seen_targets.add((ent.entry_idx, None))
            issues.append(_TightBoxIssue(
                entry_idx=ent.entry_idx, target_id=ent.target_label, elem_type=ent.effective_type,
                cur_w=float(shape['w']), cur_h=float(shape['h']), req_w=float(shape['_need'][0]), req_h=float(shape['_need'][1]),
            ))

    for s in sk:
        stype = s.get('type')
        lab = s.get('label')
        if stype not in ('rectangle', 'ellipse', 'diamond') or not isinstance(lab, dict) or not lab.get('text'):
            continue
        sid = s.get('id')
        if isinstance(sid, str) and ('~gly~' in sid or '~ico~' in sid):
            continue
        is_ghost = s.get('strokeColor') == 'transparent'
        ent, sub_idx = _find_entry_for_shape(sid, s)
        if ent is None:
            continue
        if is_ghost and not (s.get('groupIds') or (ent.effective_type in _WH_SIZABLE_TYPES)):
            continue
        txt = str(lab['text'])
        fs = float(lab.get('fontSize', 20))
        tw = _est_text_w(txt, fs, mono=False)
        th = _est_text_h(txt, fs, line_height=1.25)
        sw = float(s.get('width', 0))
        sh = float(s.get('height', 0))
        he = {'rectangle': 1.0, 'ellipse': 0.72, 'diamond': 0.52}[stype]
        if is_ghost:
            pad_w, pad_h = 4.0, 4.0
            overflows_w = tw + pad_w > sw + 2.0
            overflows_h = th + pad_h > sh + 2.0
        else:
            pad_w = {'rectangle': 10.0, 'ellipse': 12.0, 'diamond': 16.0}[stype]
            pad_h = {'rectangle': 8.0, 'ellipse': 10.0, 'diamond': 12.0}[stype]
            overflows_w = tw + pad_w > sw * he + 2.0
            overflows_h = th + pad_h > sh * he + 2.0
        if not overflows_w and not overflows_h:
            continue

        et = ent.effective_type
        anchor = hinh.get(ent.resolved_id) if ent.resolved_id else None
        if et in ('cells', 'grid', 'table'):
            is_col = et == 'cells' and ent.elem.get('dir') == 'col'
            cur_w = float(sw)
            cur_h = float(sh)
            req_w = _snap_up(tw + 20.0, 4) if overflows_w else cur_w
            req_h = _snap_up(th + 14.0, 4) if overflows_h else cur_h
            use_sub = (et == 'table') or (et == 'cells' and bool(ent.elem.get('widths')) and not is_col)
            key = (ent.entry_idx, sub_idx if use_sub else None)
            if key in seen_targets:
                for prev in issues:
                    if prev.entry_idx == ent.entry_idx and prev.sub_index == (sub_idx if use_sub else None):
                        prev.req_w = max(prev.req_w, req_w)
                        prev.req_h = max(prev.req_h, req_h)
                        break
            else:
                seen_targets.add(key)
                issues.append(_TightBoxIssue(
                    entry_idx=ent.entry_idx, target_id=ent.target_label, elem_type=et,
                    cur_w=cur_w, cur_h=cur_h, req_w=req_w, req_h=req_h,
                    sub_index=sub_idx if use_sub else None,
                ))
            continue

        base_w = float(ent.elem.get('w', anchor['w'] if anchor else sw))
        base_h = float(ent.elem.get('h', anchor['h'] if anchor else sh))
        if is_ghost:
            dw = max(0.0, (tw + 14.0) - sw) if overflows_w else 0.0
            dh = max(0.0, (th + 12.0) - sh) if overflows_h else 0.0
            req_w = float(_snap_up(base_w + dw, 4)) if dw > 0 else base_w
            req_h = float(_snap_up(base_h + dh, 4)) if dh > 0 else base_h
            warn = (
                f"shape '{ent.target_label}' text “{txt[:22]}” overflows its inner box "
                f"({sw:.0f}×{sh:.0f} < needed {tw + 10:.0f}×{th + 8:.0f}): enlarge w/h"
            )
            extra_warns.append(warn)
        else:
            extra_pad_w = {'rectangle': 20.0, 'ellipse': 24.0, 'diamond': 28.0}[stype]
            extra_pad_h = {'rectangle': 16.0, 'ellipse': 20.0, 'diamond': 24.0}[stype]
            target_sw = float(_snap_up((tw + extra_pad_w) / he, 4)) if overflows_w else sw
            target_sh = float(_snap_up((th + extra_pad_h) / he, 4)) if overflows_h else sh
            req_w = max(base_w, target_sw)
            req_h = max(base_h, target_sh)
            warn = ''

        key = (ent.entry_idx, None)
        if key in seen_targets:
            # Merge with an earlier sub-box (e.g., entity hdr + fields)
            for prev in issues:
                if prev.entry_idx == ent.entry_idx and prev.sub_index is None:
                    prev.req_w = max(prev.req_w, req_w)
                    prev.req_h = max(prev.req_h, req_h)
                    break
        else:
            seen_targets.add(key)
            issues.append(_TightBoxIssue(
                entry_idx=ent.entry_idx,
                target_id=ent.target_label,
                elem_type=et,
                cur_w=base_w,
                cur_h=base_h,
                req_w=req_w,
                req_h=req_h,
                warning=warn,
            ))

    # Also check `card` elements whose explicit w/h is smaller than their title + body content
    for ent in entries:
        if ent.effective_type != 'card' or (ent.entry_idx, None) in seen_targets:
            continue
        el = ent.elem
        if not (_is_num(el.get('w')) or _is_num(el.get('h'))):
            continue
        title = str(el.get('title') or '')
        body = str(el.get('text') or '')
        fs = float(el.get('size', 15))
        mono = bool(el.get('mono'))
        tw_need = max(
            _est_text_w(title, 17, mono=False) if title else 0.0,
            _est_text_w(body, fs, mono=mono) if body else 0.0,
        ) + (34.0 if mono else 28.0)
        lh = 1.25 if mono else 1.35
        th_need = (42.0 if title else 10.0) + (_est_text_h(body, fs, line_height=lh) if body else 0.0) + 12.0
        anchor = hinh.get(ent.resolved_id) if ent.resolved_id else None
        cur_w = float(el.get('w', anchor['w'] if anchor else tw_need))
        cur_h = float(el.get('h', anchor['h'] if anchor else th_need))
        if cur_w + 2.0 < tw_need or cur_h + 2.0 < th_need:
            req_w = float(_snap_up(max(cur_w, tw_need), 4)) if cur_w + 2.0 < tw_need else cur_w
            req_h = float(_snap_up(max(cur_h, th_need), 4)) if cur_h + 2.0 < th_need else cur_h
            warn = f"card '{ent.target_label}' ({cur_w:.0f}×{cur_h:.0f}) is too small for its text (needs {req_w:.0f}×{req_h:.0f})"
            extra_warns.append(warn)
            seen_targets.add((ent.entry_idx, None))
            issues.append(_TightBoxIssue(
                entry_idx=ent.entry_idx, target_id=ent.target_label, elem_type='card',
                cur_w=cur_w, cur_h=cur_h, req_w=req_w, req_h=req_h, warning=warn,
            ))

    return issues, extra_warns


def _is_overlap_candidate(ent: _SpecEntry) -> bool:
    el = ent.elem
    et = ent.effective_type
    if et in _NON_SIBLING_OVERLAP_TYPES:
        return False
    if ent.parent_type in ('row', 'col'):
        return False
    if el.get('under') or el.get('ghost') or el.get('contains'):
        return False
    if et in ('k8s', 'state', 'c4') and str(el.get('kind', '')).lower() in ('namespace', 'ns', 'composite', 'boundary'):
        return False
    return True


def _node_box(ent: _SpecEntry, hinh: dict[str, dict]) -> tuple[float, float, float, float] | None:
    rid = ent.resolved_id
    if rid and rid in hinh:
        h = hinh[rid]
        if all(_is_num(h.get(k)) for k in ('x', 'y', 'w', 'h')) and h['w'] > 0 and h['h'] > 0:
            return (float(h['x']), float(h['y']), float(h['w']), float(h['h']))
    el = ent.elem
    if all(_is_num(el.get(k)) for k in ('x', 'y', 'w', 'h')) and el['w'] > 0 and el['h'] > 0:
        return (float(el['x']), float(el['y']), float(el['w']), float(el['h']))
    return None


def _check_sibling_overlaps(
    entries: list[_SpecEntry],
    hinh: dict[str, dict],
) -> tuple[list[_OverlapIssue], list[str]]:
    """Detect overlapping sibling non-container nodes (excluding intentional containment)."""
    by_parent: dict[int, list[tuple[_SpecEntry, tuple[float, float, float, float]]]] = {}
    for ent in entries:
        if not _is_overlap_candidate(ent):
            continue
        box = _node_box(ent, hinh)
        if box is None:
            continue
        # Group siblings by container list identity (note: shapes/components share canvas when top-level)
        bucket = 0 if ent.parent_type is None else id(ent.container)
        by_parent.setdefault(bucket, []).append((ent, box))

    issues: list[_OverlapIssue] = []
    warns: list[str] = []
    for siblings in by_parent.values():
        n = len(siblings)
        for i in range(n):
            ea, ba = siblings[i]
            ax, ay, aw, ah = ba
            for j in range(i + 1, n):
                eb, bb = siblings[j]
                bx, by, bw, bh = bb
                ow = min(ax + aw, bx + bw) - max(ax, bx)
                oh = min(ay + ah, by + bh) - max(ay, by)
                if ow <= 2.0 or oh <= 2.0:
                    continue
                # Skip intentional full containment only when the outer box looks like a backdrop/container
                # (strictly larger on both axes with padding, and not a centered-label peer swallowing a sibling)
                a_is_backdrop = (not ea.elem.get('text') or ea.elem.get('valign') == 'top')
                b_is_backdrop = (not eb.elem.get('text') or eb.elem.get('valign') == 'top')
                a_contains_b = (
                    a_is_backdrop and aw >= bw + 16.0 and ah >= bh + 16.0
                    and ax <= bx + 2.0 and ay <= by + 2.0
                    and ax + aw >= bx + bw - 2.0 and ay + ah >= by + bh - 2.0
                )
                b_contains_a = (
                    b_is_backdrop and bw >= aw + 16.0 and bh >= ah + 16.0
                    and bx <= ax + 2.0 and by <= ay + 2.0
                    and bx + bw >= ax + aw - 2.0 and by + bh >= ay + ah - 2.0
                )
                if a_contains_b or b_contains_a:
                    continue
                warn = f"elements '{ea.target_label}' and '{eb.target_label}' overlap by {ow:.0f}×{oh:.0f}px"
                issues.append(_OverlapIssue(
                    entry_a=ea.entry_idx, entry_b=eb.entry_idx,
                    id_a=ea.target_label, id_b=eb.target_label,
                    box_a=ba, box_b=bb, ow=ow, oh=oh, warning=warn,
                ))
                warns.append(warn)
    return issues, warns


def _check_negative_coords(
    spec: dict[str, Any],
    entries: list[_SpecEntry],
) -> tuple[tuple[float, float] | None, list[str]]:
    """Detect explicit negative coordinates on standalone (non-extends, non-DAG) specs."""
    if spec.get('extends'):
        return None, []
    if _get_dag_layout_mode(spec) is not None:
        return None, []

    min_x = 0.0
    min_y = 0.0
    for ent in entries:
        if ent.parent_type is not None:
            continue
        el = ent.elem
        for k in ('x', 'x1', 'x2'):
            if _is_num(el.get(k)):
                min_x = min(min_x, float(el[k]))
        for k in ('y', 'y1', 'y2'):
            if _is_num(el.get(k)):
                min_y = min(min_y, float(el[k]))
        if _is_num(el.get('cx')) and _is_num(el.get('r')):
            min_x = min(min_x, float(el['cx']) - float(el['r']))
        elif _is_num(el.get('cx')):
            min_x = min(min_x, float(el['cx']))
        if _is_num(el.get('cy')) and _is_num(el.get('r')):
            min_y = min(min_y, float(el['cy']) - float(el['r']))
        elif _is_num(el.get('cy')):
            min_y = min(min_y, float(el['cy']))
        pts = el.get('points')
        if isinstance(pts, list):
            for pt in pts:
                if isinstance(pt, (list, tuple)) and len(pt) == 2 and _is_num(pt[0]) and _is_num(pt[1]):
                    min_x = min(min_x, float(pt[0]))
                    min_y = min(min_y, float(pt[1]))

    if min_x < 0.0 or min_y < 0.0:
        warn = f"spec has negative explicit coordinates (min_x={min_x:.0f}, min_y={min_y:.0f}): shift canvas to non-negative coordinates"
        return (min_x, min_y), [warn]
    return None, []


def _get_dag_layout_mode(spec: dict[str, Any]) -> str | None:
    """Return normalized DAG layout mode (`'dag-lr'`, `'dag-tb'`, `'dag-auto'`) or None."""
    lay = spec.get('layout')
    if isinstance(lay, str):
        m = lay.strip().lower()
        return m if m in ('dag-lr', 'dag-tb', 'dag-auto') else None
    if isinstance(lay, dict):
        m = str(lay.get('mode', 'dag-lr')).strip().lower()
        return m if m in ('dag-lr', 'dag-tb', 'dag-auto') else None
    return None


def _compute_scale_metrics(
    spec: dict[str, Any],
    conv: list[dict],
    active_ctx: _vc.RenderContext,
) -> _ScaleMetrics:
    """Estimate rendered SVG dimensions, column scale factor, and smallest rendered text size (px)."""
    raw_col = spec.get('col')
    if _is_num(raw_col) and float(raw_col) > 0:
        col = float(raw_col)
        max_w = round(col / 0.75)
    else:
        col = float(active_ctx.cot or _vc.COT)
        max_w = float(active_ctx.max_w or _vc.MAN_RONG)
    max_h = float(active_ctx.max_h or _vc.MAN_CAO)

    diagram_w, diagram_h, min_font, min_font_text = _vl.uoc_kich_thuoc(conv)
    scale = min(1.0, col / diagram_w)
    smallest_px = (min_font * scale) if min_font < float('inf') else 99.0
    return _ScaleMetrics(
        diagram_w=diagram_w,
        diagram_h=diagram_h,
        col=col,
        max_w=max_w,
        max_h=max_h,
        scale=scale,
        min_font=(min_font if min_font < float('inf') else 16.0),
        min_font_text=min_font_text,
        smallest_px=smallest_px,
    )


def _check_conservative_er_end_warnings(
    sk: list[dict],
    raw: list[dict],
    existing: list[str],
) -> tuple[list[str], list[_vl.Diagnostic]]:
    """Check ER zero-one/zero-many ring and crow's-foot end clearance against conservative `_synth_conv`
    widths so specs like `24-er-crowfoot.json` maintain generous clearance around ER endpoint symbols."""
    has_er = any(
        str(s.get('id', '')).startswith('_zero')
        or str(s.get('endArrowhead') or '').startswith('crowfoot')
        or str(s.get('startArrowhead') or '').startswith('crowfoot')
        for s in sk
    )
    if not has_er:
        return [], []
    synth = _vl._synth_conv(sk, raw, conservative=True)
    alltext = [e for e in synth if e.get('type') == 'text' and not e.get('isDeleted')]
    free = [e for e in alltext if not e.get('containerId')]
    seen = set(existing)
    extra: list[str] = []
    extra_diags: list[_vl.Diagnostic] = []

    def _giao(p: dict, q: dict) -> float:
        w = min(p['x'] + p['width'], q['x'] + q['width']) - max(p['x'], q['x'])
        h = min(p['y'] + p['height'], q['y'] + q['height']) - max(p['y'], q['y'])
        return max(w, 0.0) * max(h, 0.0)

    for r in (e for e in synth if e.get('type') == 'ellipse' and str(e.get('id', '')).startswith('_zero')):
        vong = {'x': r['x'] - 3, 'y': r['y'] - 3, 'width': r['width'] + 6, 'height': r['height'] + 6}
        for f in alltext:
            if _giao(f, vong) > 0:
                msg = (
                    f"label “{f['text'][:22]}” touches the ring of a zero-one/zero-many end: "
                    f"raise it with labelDy, slide it with labelAt, or lengthen the edge"
                )
                if msg not in seen:
                    seen.add(msg)
                    extra.append(msg)
                    extra_diags.append(_vl.Diagnostic(
                        code='LABEL_COLLISION',
                        severity='warning',
                        element_id=(str(f.get('id')) if f.get('id') is not None else None),
                        target_id=(str(r.get('id')) if r.get('id') is not None else None),
                        message=msg,
                        patch={
                            'op': 'shift_label',
                            'text_id': f.get('id'),
                            'text': str(f['text'])[:22],
                            'er_end': True,
                        },
                    ))

    da_bao: set[str] = set()
    for ar in (e for e in synth if e.get('type') == 'arrow' and len(e.get('points', [])) >= 2):
        pts = [(ar['x'] + p[0], ar['y'] + p[1]) for p in ar['points']]
        for kieu, tip, prev in ((ar.get('endArrowhead'), pts[-1], pts[-2]), (ar.get('startArrowhead'), pts[0], pts[1])):
            if not str(kieu or '').startswith('crowfoot'):
                continue
            L = math.hypot(prev[0] - tip[0], prev[1] - tip[1]) or 1.0
            ux, uy = (prev[0] - tip[0]) / L, (prev[1] - tip[1]) / L
            q = (tip[0] + ux * min(24.0, L), tip[1] + uy * min(24.0, L))
            xs = [tip[0] - uy * 8, tip[0] + uy * 8, q[0] - uy * 8, q[0] + uy * 8]
            ys = [tip[1] + ux * 8, tip[1] - ux * 8, q[1] + ux * 8, q[1] - ux * 8]
            vung = {
                'x': min(xs) - 1, 'y': min(ys) - 1,
                'width': max(xs) - min(xs) + 2, 'height': max(ys) - min(ys) + 2,
            }
            for f in free:
                if f['id'] not in da_bao and _giao(f, vung) > 0:
                    da_bao.add(f['id'])
                    msg = (
                        f"label “{f['text'][:22]}” touches the bar or crow of an ER end at ({tip[0]:.0f},{tip[1]:.0f}): "
                        f"slide it with labelAt toward the middle of the edge, or raise it with labelDy"
                    )
                    if msg not in seen:
                        seen.add(msg)
                        extra.append(msg)
                        extra_diags.append(_vl.Diagnostic(
                            code='LABEL_COLLISION',
                            severity='warning',
                            element_id=(str(f.get('id')) if f.get('id') is not None else None),
                            target_id=(str(ar.get('id')) if ar.get('id') is not None else None),
                            message=msg,
                            patch={
                                'op': 'shift_label',
                                'text_id': f.get('id'),
                                'text': str(f['text'])[:22],
                                'er_end': True,
                            },
                        ))
    return extra, extra_diags


def _evaluate_spec(
    spec: dict[str, Any],
    *,
    ctx: _vc.RenderContext | None = None,
    base_dir: pathlib.Path | None = None,
    compute_detours: bool = True,
) -> _EvalReport:
    """Compile and lint a spec dict cleanly, catching `(Exception, SystemExit)` (incl. `Loi`)."""
    if not isinstance(spec, dict):
        return _EvalReport(compile_error='spec must be a JSON object')
    entries = _collect_spec_entries(spec)
    has_any_container = any(isinstance(spec.get(k), list) for k in _SHAPE_CONTAINER_KEYS + _ARROW_CONTAINER_KEYS)
    if not has_any_container and not spec.get('extends'):
        return _EvalReport(compile_error='not a spec: missing "elements"')

    try:
        if ctx is not None:
            active_ctx = ctx.copy(
                layout=spec.get('layout', ctx.layout),
                layout_gap=spec.get('layoutGap', ctx.layout_gap),
                layout_rank_gap=spec.get('layoutRankGap', ctx.layout_rank_gap),
                layout_align=spec.get('layoutAlign', ctx.layout_align),
            )
        else:
            active_ctx = _vc.RenderContext.from_spec(spec, base_dir=base_dir)
        strat = spec.get('strategy')
        if strat is not None and strat not in _vc.STRATEGIES:
            return _EvalReport(compile_error=f"strategy '{strat}' is not known")
        els = _build_compile_elements(spec, entries, base_dir=base_dir)
        sk, raw, hinh, lint_arrows, goc = _vc.dung(els, ctx=active_ctx)
        conv = _build_lint_conv(sk, raw)
        cung, nhac, soat_diags = _vl.soat_diagnostics(
            conv, hinh, lint_arrows, goc, sk, strat, spec_raw=els, ctx=active_ctx,
            compute_detours=compute_detours,
        )
    except (Exception, SystemExit) as exc:
        msg = str(exc)
        if msg.startswith('✗ '):
            msg = msg[2:]
        return _EvalReport(compile_error=msg or type(exc).__name__)

    hard_list = list(cung)
    soft_list = list(nhac)
    all_diags: list[_vl.Diagnostic] = list(soat_diags)

    er_warns, er_diags = _check_conservative_er_end_warnings(sk, raw, soft_list)
    soft_list.extend(er_warns)
    all_diags.extend(er_diags)

    tight_boxes, box_warns = _check_composite_and_primitive_boxes(sk, hinh, entries)
    for tb in tight_boxes:
        if tb.warning:
            all_diags.append(_vl.Diagnostic(
                code='TEXT_OVERFLOW',
                severity='warning',
                element_id=str(tb.target_id),
                message=tb.warning,
                patch={
                    'op': 'widen',
                    'id': str(tb.target_id),
                    'entry_idx': tb.entry_idx,
                    'needed_w': tb.req_w,
                    'needed_h': tb.req_h,
                },
            ))

    overlaps, ov_warns = _check_sibling_overlaps(entries, hinh)
    for ov in overlaps:
        all_diags.append(_vl.Diagnostic(
            code='BOX_OVERLAP',
            severity='warning',
            element_id=str(ov.id_a),
            target_id=str(ov.id_b),
            message=ov.warning,
            patch={
                'op': 'separate',
                'entry_a': ov.entry_a,
                'entry_b': ov.entry_b,
                'ow': round(ov.ow, 1),
                'oh': round(ov.oh, 1),
            },
        ))

    neg_bounds, neg_warns = _check_negative_coords(spec, entries)
    if neg_bounds is not None and neg_warns:
        all_diags.append(_vl.Diagnostic(
            code='BAD_COORD',
            severity='warning',
            element_id='canvas',
            message=neg_warns[0],
            patch={'op': 'shift_canvas', 'min_x': round(neg_bounds[0], 1), 'min_y': round(neg_bounds[1], 1)},
        ))

    scale_metrics = _compute_scale_metrics(spec, conv, active_ctx)
    width_warns: list[str] = []
    if scale_metrics.smallest_px < _vc.CHU_MIN:
        sf_msg = (
            f"smallest text {scale_metrics.smallest_px:.1f}px (“{scale_metrics.min_font_text}”) "
            f"is below the {_vc.CHU_MIN}px limit: figure is {scale_metrics.diagram_w:.0f} wide, "
            f"stack it vertically or split the figure, do not shrink the text"
        )
        hard_list.append(sf_msg)
        all_diags.append(_vl.Diagnostic(
            code='SMALL_FONT',
            severity='error',
            message=sf_msg,
            patch={
                'op': 'compact_width',
                'diagram_w': round(scale_metrics.diagram_w, 1),
                'smallest_px': round(scale_metrics.smallest_px, 2),
                'min_limit': _vc.CHU_MIN,
            },
        ))
    if scale_metrics.diagram_w > scale_metrics.max_w:
        kt_diags: list[_vl.Diagnostic] = []
        width_warns.extend(_vl.kich_thuoc(
            conv, scale_metrics.diagram_w, scale_metrics.diagram_h,
            int(round(scale_metrics.col)),
            max_w=scale_metrics.max_w, max_h=10**9, ctx=active_ctx,
            diagnostics_out=kt_diags,
        ))
        all_diags.extend(kt_diags)

    # Deduplicate diagnostics by (severity, message) while preserving first-seen structured metadata
    dedup_diags: list[_vl.Diagnostic] = []
    seen_diag_keys: set[tuple[str, str]] = set()
    for d in all_diags:
        key = (d.severity, d.message)
        if key not in seen_diag_keys:
            seen_diag_keys.add(key)
            dedup_diags.append(d)

    metrics = _vm.compute_diagram_metrics(
        sk, raw, hinh, lint_arrows, goc, diagnostics=dedup_diags, conv=conv,
    )

    return _EvalReport(
        hard_errors=list(dict.fromkeys(hard_list)),
        soft_warnings=list(dict.fromkeys(soft_list)),
        geo_warnings=list(dict.fromkeys(box_warns + ov_warns + neg_warns + width_warns)),
        diagnostics=dedup_diags,
        metrics=metrics,
        sk=sk,
        raw=raw,
        conv=conv,
        hinh=hinh,
        lint_arrows=lint_arrows,
        goc=goc,
        entries=entries,
        overlaps=overlaps,
        tight_boxes=tight_boxes,
        neg_bounds=neg_bounds,
        scale_metrics=scale_metrics,
        has_detours=compute_detours,
    )


# ───────────────────────── Monotonic Safety Guard ─────────────────────────
def _non_scale_hard_errors(rep: _EvalReport) -> list[str]:
    """Return `soat()` hard errors excluding synthetic scale `smallest text < 8.0px` errors."""
    return [e for e in rep.hard_errors if 'is below the ' not in e or not e.startswith('smallest text ')]


def _is_strictly_better(before: _EvalReport, after: _EvalReport) -> bool:
    """Return True iff `after` compiled cleanly, did not worsen errors/warnings, and improved."""
    if after.compile_error is not None:
        return False
    w_before = len(before.all_warnings)
    w_after = len(after.all_warnings)
    h_before = len(before.hard_errors)
    h_after = len(after.hard_errors)
    if h_after > h_before or w_after > w_before:
        return False
    # Never trade a scale `smallest text` hard error for a brand-new `soat()` hard lint error
    if len(_non_scale_hard_errors(after)) > len(_non_scale_hard_errors(before)):
        return False
    return (w_after < w_before) or (h_after < h_before)


def _score_report(rep: _EvalReport) -> tuple[int, int, int]:
    """Lower is better: (compile_failed, total_warnings, hard_errors)."""
    if rep.compile_error is not None:
        return (1, 10**9, 10**9)
    return (0, len(rep.all_warnings), len(rep.hard_errors))


# ───────────────────────── Fixer Phase A: Tight / Overflowing Boxes ─────────────────────────
def _fix_tight_boxes(
    working: dict[str, Any],
    cur_eval: _EvalReport,
    round_num: int,
    *,
    aggressive: bool,
    ctx: _vc.RenderContext | None,
    base_dir: pathlib.Path | None,
) -> tuple[dict[str, Any], _EvalReport, list[FixAction]]:
    actions: list[FixAction] = []
    max_dw = 520 if aggressive else 340
    max_dh = 320 if aggressive else 220

    # Collect target indices in deterministic order
    box_issues = list(cur_eval.tight_boxes)
    if not box_issues:
        # Also handle `card` / `frame` free-text border overflow reported by `soat()` Rule 3
        box_issues = _infer_card_overflows(cur_eval)

    for issue in box_issues:
        cand = copy.deepcopy(working)
        cand_entries = _collect_spec_entries(cand)
        if issue.entry_idx >= len(cand_entries):
            continue
        ent = cand_entries[issue.entry_idx]
        el = ent.elem
        et = ent.effective_type
        proposed: list[FixAction] = []

        if et == 'cells':
            is_col = el.get('dir') == 'col'
            if issue.req_w > issue.cur_w + 1:
                new_w = min(int(issue.req_w), int(issue.cur_w) + max_dw)
                if not is_col and isinstance(el.get('widths'), list) and issue.sub_index is not None and issue.sub_index < len(el['widths']):
                    old_v = el['widths'][issue.sub_index]
                    if new_w > old_v:
                        el['widths'][issue.sub_index] = new_w
                        proposed.append(FixAction(
                            ent.target_label, f'widths[{issue.sub_index}]', old_v, new_w,
                            'expand cell width to fit label text', round_num,
                        ))
                elif _is_num(el.get('cw')):
                    old_v = el['cw']
                    if new_w > old_v:
                        el['cw'] = new_w
                        proposed.append(FixAction(
                            ent.target_label, 'cw', old_v, new_w,
                            'expand cell width to fit label text', round_num,
                        ))
            if issue.req_h > issue.cur_h + 1:
                new_h = min(int(issue.req_h), int(issue.cur_h) + max_dh)
                if is_col and isinstance(el.get('widths'), list) and issue.sub_index is not None and issue.sub_index < len(el['widths']):
                    old_v = el['widths'][issue.sub_index]
                    if new_h > old_v:
                        el['widths'][issue.sub_index] = new_h
                        proposed.append(FixAction(
                            ent.target_label, f'widths[{issue.sub_index}]', old_v, new_h,
                            'expand cell height to fit label text', round_num,
                        ))
                elif _is_num(el.get('ch')):
                    old_v = el['ch']
                    if new_h > old_v:
                        el['ch'] = new_h
                        proposed.append(FixAction(
                            ent.target_label, 'ch', old_v, new_h,
                            'expand cell height to fit label text', round_num,
                        ))
        elif et == 'grid':
            if issue.req_w > issue.cur_w + 1 and _is_num(el.get('cw')):
                old_v = el['cw']
                new_w = min(int(issue.req_w), int(issue.cur_w) + max_dw)
                if new_w > old_v:
                    el['cw'] = new_w
                    proposed.append(FixAction(ent.target_label, 'cw', old_v, new_w, 'expand grid cell width to fit text', round_num))
            if issue.req_h > issue.cur_h + 1 and _is_num(el.get('ch')):
                old_v = el['ch']
                new_h = min(int(issue.req_h), int(issue.cur_h) + max_dh)
                if new_h > old_v:
                    el['ch'] = new_h
                    proposed.append(FixAction(ent.target_label, 'ch', old_v, new_h, 'expand grid cell height to fit text', round_num))
        elif et == 'table':
            if issue.req_w > issue.cur_w + 1 and isinstance(el.get('cols'), list) and issue.sub_index is not None and issue.sub_index < len(el['cols']):
                old_v = el['cols'][issue.sub_index]
                new_w = min(int(issue.req_w), int(issue.cur_w) + max_dw)
                if new_w > old_v:
                    el['cols'][issue.sub_index] = new_w
                    proposed.append(FixAction(ent.target_label, f'cols[{issue.sub_index}]', old_v, new_w, 'expand table column width to fit text', round_num))
            if issue.req_h > issue.cur_h + 1:
                old_v = el.get('rh')
                cur_rh = float(old_v) if _is_num(old_v) else issue.cur_h
                new_h = min(int(issue.req_h), int(cur_rh) + max_dh)
                if new_h > cur_rh:
                    el['rh'] = new_h
                    proposed.append(FixAction(ent.target_label, 'rh', old_v, new_h, 'expand table row height to fit text', round_num))
        elif et == 'entity':
            if issue.req_w > issue.cur_w + 1:
                old_w = el.get('w')
                new_w = min(int(issue.req_w), int(issue.cur_w) + max_dw)
                if new_w > float(old_w or issue.cur_w):
                    el['w'] = new_w
                    proposed.append(FixAction(
                        ent.target_label, 'w', old_w, new_w,
                        'expand entity width to fit text', round_num,
                    ))
        elif et in _WH_SIZABLE_TYPES:
            if issue.req_w > issue.cur_w + 1:
                old_w = el.get('w')
                new_w = min(int(issue.req_w), int(issue.cur_w) + max_dw)
                if new_w > float(old_w if _is_num(old_w) else issue.cur_w):
                    el['w'] = new_w
                    proposed.append(FixAction(
                        ent.target_label, 'w', old_w, new_w,
                        f"expand box width ({issue.cur_w:.0f} -> {new_w}) to fit text", round_num,
                    ))
            if issue.req_h > issue.cur_h + 1:
                old_h = el.get('h')
                new_h = min(int(issue.req_h), int(issue.cur_h) + max_dh)
                if new_h > float(old_h if _is_num(old_h) else issue.cur_h):
                    el['h'] = new_h
                    proposed.append(FixAction(
                        ent.target_label, 'h', old_h, new_h,
                        f"expand box height ({issue.cur_h:.0f} -> {new_h}) to fit text", round_num,
                    ))

        if not proposed:
            continue

        # Test keeping origin stable vs preserving horizontal center (only if non-negative)
        best_cand = cand
        best_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir, compute_detours=False)
        best_actions = proposed

        w_act = next((a for a in proposed if a.field == 'w'), None)
        if w_act is not None and _is_num(el.get('x')) and not any(k in el for k in _REL_POS_KEYS):
            dw = float(w_act.new_value) - float(issue.cur_w)
            centered_x = float(el['x']) - dw / 2.0
            if centered_x >= 0.0:
                cand2 = copy.deepcopy(cand)
                c2_ent = _collect_spec_entries(cand2)[issue.entry_idx]
                old_x = c2_ent.elem['x']
                new_x = _snap_nearest(centered_x, 2)
                if new_x >= 0 and new_x != old_x:
                    c2_ent.elem['x'] = new_x
                    eval2 = _evaluate_spec(cand2, ctx=ctx, base_dir=base_dir, compute_detours=False)
                    if _score_report(eval2) < _score_report(best_eval):
                        best_cand = cand2
                        best_eval = eval2
                        best_actions = list(proposed) + [
                            FixAction(ent.target_label, 'x', old_x, new_x, 'preserve center while widening box', round_num)
                        ]

        if _is_strictly_better(cur_eval, best_eval):
            working = best_cand
            cur_eval = best_eval
            actions.extend(best_actions)

    return working, cur_eval, actions


def _infer_card_overflows(cur_eval: _EvalReport) -> list[_TightBoxIssue]:
    """Detect `card` / `frame` containers whose internal free text crosses their right/bottom edge.

    Consumes structured `LABEL_COLLISION` diagnostics (`patch['border']`) directly, falling back
    to `_RE_TEXT_BORDER` only when structured metadata is absent.
    """
    issues: list[_TightBoxIssue] = []
    by_id = {e.resolved_id: e for e in cur_eval.entries if e.resolved_id}
    conv_by_id = {e.get('id'): e for e in cur_eval.conv if e.get('id')}
    seen: set[int] = set()

    candidates: list[tuple[str | None, str | None, str]] = []
    for d in cur_eval.diagnostics:
        p = d.patch if isinstance(d.patch, dict) else None
        if d.code == 'LABEL_COLLISION' and p and p.get('border') and p.get('shape_id'):
            candidates.append((str(p['shape_id']), str(p['text_id']) if p.get('text_id') else None, str(p.get('text', ''))))
        elif p is None:
            m = _RE_TEXT_BORDER.match(d.message)
            if m:
                candidates.append((m.group(2), None, m.group(1)))

    if not cur_eval.diagnostics:
        for w in cur_eval.soft_warnings:
            m = _RE_TEXT_BORDER.match(w)
            if m:
                candidates.append((m.group(2), None, m.group(1)))

    for sid, text_id, txt_snip in candidates:
        if not sid:
            continue
        ent = by_id.get(sid)
        if ent is None or ent.entry_idx in seen:
            continue
        if ent.effective_type not in ('card', 'frame') or ent.elem.get('contains'):
            continue
        box_el = conv_by_id.get(sid)
        if not box_el:
            continue
        bx, by, bw, bh = float(box_el['x']), float(box_el['y']), float(box_el['width']), float(box_el['height'])
        req_w, req_h = bw, bh
        text_matches: list[dict] = []
        if text_id and text_id in conv_by_id:
            text_matches = [conv_by_id[text_id]]
        else:
            text_matches = [
                f for f in cur_eval.conv
                if f.get('type') == 'text' and not f.get('containerId')
                and txt_snip and txt_snip in str(f.get('text', ''))
            ]
        for f in text_matches:
            fx, fy, fw, fh = float(f['x']), float(f['y']), float(f['width']), float(f['height'])
            if bx - 4 <= fx <= bx + bw and by - 4 <= fy <= by + bh:
                if fx + fw + 14 > bx + bw:
                    req_w = max(req_w, float(_snap_up((fx + fw + 16) - bx, 4)))
                if fy + fh + 10 > by + bh:
                    req_h = max(req_h, float(_snap_up((fy + fh + 12) - by, 4)))
        if req_w > bw + 1 or req_h > bh + 1:
            seen.add(ent.entry_idx)
            issues.append(_TightBoxIssue(
                entry_idx=ent.entry_idx,
                target_id=ent.target_label,
                elem_type=ent.effective_type,
                cur_w=bw,
                cur_h=bh,
                req_w=req_w,
                req_h=req_h,
            ))
    return issues


# ───────────────────────── Fixer Phase B: Overlapping Sibling Nodes ─────────────────────────
def _connected_arrow_gap(id_a: str | None, id_b: str | None, lint_arrows: list[tuple]) -> int:
    """Return desired clearance margin between two sibling nodes (wider if directly connected by an arrow)."""
    if not id_a or not id_b:
        return 20
    for a, b, _pts, dau, _sp in lint_arrows:
        if (a == id_a and b == id_b) or (a == id_b and b == id_a):
            return 80 if dau >= 2 else 44
    return 20


def _fix_sibling_overlaps(
    working: dict[str, Any],
    cur_eval: _EvalReport,
    round_num: int,
    *,
    aggressive: bool,
    ctx: _vc.RenderContext | None,
    base_dir: pathlib.Path | None,
) -> tuple[dict[str, Any], _EvalReport, list[FixAction]]:
    actions: list[FixAction] = []
    # Re-read live overlaps sequentially so cascading separations use fresh coordinates
    max_pairs = max(len(cur_eval.overlaps) + 2, 4)
    attempted: set[tuple[int, int]] = set()

    for _ in range(max_pairs):
        if not cur_eval.overlaps:
            break
        issue = next((ov for ov in cur_eval.overlaps if (ov.entry_a, ov.entry_b) not in attempted), None)
        if issue is None:
            break
        attempted.add((issue.entry_a, issue.entry_b))

        ea0 = cur_eval.entries[issue.entry_a]
        eb0 = cur_eval.entries[issue.entry_b]
        a_rel = any(k in ea0.elem for k in _REL_POS_KEYS)
        b_rel = any(k in eb0.elem for k in _REL_POS_KEYS)
        if (a_rel or b_rel) and not aggressive:
            # Skip relative-positioned pairs in conservative mode unless both have explicit x/y
            if not (_is_num(ea0.elem.get('x')) and _is_num(ea0.elem.get('y'))
                    and _is_num(eb0.elem.get('x')) and _is_num(eb0.elem.get('y'))):
                continue

        ax, ay, aw, ah = issue.box_a
        bx, by, bw, bh = issue.box_b
        acx, acy = ax + aw / 2.0, ay + ah / 2.0
        bcx, bcy = bx + bw / 2.0, by + bh / 2.0
        margin = _connected_arrow_gap(ea0.resolved_id, eb0.resolved_id, cur_eval.lint_arrows)

        # Build ordered separation options: smallest penetration axis first, then alternate axis
        axes = ('x', 'y') if issue.ow <= issue.oh else ('y', 'x')
        proposals: list[tuple[int, str, float, str]] = []
        for axis in axes:
            if axis == 'x':
                if bcx >= acx:
                    delta = float(_snap_up((ax + aw + margin) - bx, 4))
                    proposals.append((issue.entry_b, 'x', delta, f"separate '{issue.id_b}' right of '{issue.id_a}' (overlap {issue.ow:.0f}px)"))
                else:
                    delta = float(_snap_up((bx + bw + margin) - ax, 4))
                    proposals.append((issue.entry_a, 'x', delta, f"separate '{issue.id_a}' right of '{issue.id_b}' (overlap {issue.ow:.0f}px)"))
            else:
                if bcy >= acy:
                    delta = float(_snap_up((ay + ah + margin) - by, 4))
                    proposals.append((issue.entry_b, 'y', delta, f"separate '{issue.id_b}' below '{issue.id_a}' (overlap {issue.oh:.0f}px)"))
                else:
                    delta = float(_snap_up((by + bh + margin) - ay, 4))
                    proposals.append((issue.entry_a, 'y', delta, f"separate '{issue.id_a}' below '{issue.id_b}' (overlap {issue.oh:.0f}px)"))

        best_cand = None
        best_eval = cur_eval
        best_action: FixAction | None = None

        for target_idx, axis, delta, reason in proposals:
            if delta <= 0:
                continue
            cand = copy.deepcopy(working)
            c_ent = _collect_spec_entries(cand)[target_idx]
            el = c_ent.elem
            if _is_num(el.get(axis)) and not any(k in el for k in _REL_POS_KEYS):
                fld = axis
                old_v = el[fld]
                new_v = _snap_nearest(float(old_v) + delta, 4)
                el[fld] = new_v
            else:
                fld = 'dx' if axis == 'x' else 'dy'
                old_v = el.get(fld)
                new_v = _snap_nearest(float(old_v or 0) + delta, 4)
                el[fld] = new_v
            c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir, compute_detours=False)
            if _is_strictly_better(cur_eval, c_eval):
                if best_cand is None or _score_report(c_eval) < _score_report(best_eval):
                    best_cand = cand
                    best_eval = c_eval
                    best_action = FixAction(c_ent.target_label, fld, old_v, new_v, reason, round_num)
                if not c_eval.overlaps:
                    break

        if best_cand is not None and best_action is not None:
            working = best_cand
            cur_eval = best_eval
            actions.append(best_action)

    return working, cur_eval, actions


# ───────────────────────── Fixer Phase C: Negative Coordinates ─────────────────────────
def _shift_spec_canvas(spec: dict[str, Any], shift_x: int, shift_y: int) -> None:
    """Uniformly shift every top-level explicit coordinate in `spec` by `(shift_x, shift_y)`."""
    for key in _SHAPE_CONTAINER_KEYS + _ARROW_CONTAINER_KEYS:
        lst = spec.get(key)
        if not isinstance(lst, list):
            continue
        for el in lst:
            if not isinstance(el, dict):
                continue
            t = el.get('t')
            if t == 'group':
                if shift_x:
                    el['dx'] = round(float(el.get('dx', 0)) + shift_x, 2)
                if shift_y:
                    el['dy'] = round(float(el.get('dy', 0)) + shift_y, 2)
                continue
            if shift_x:
                for k in ('x', 'x1', 'x2', 'cx'):
                    if _is_num(el.get(k)):
                        v = float(el[k]) + shift_x
                        el[k] = int(v) if v.is_integer() else round(v, 2)
            if shift_y:
                for k in ('y', 'y1', 'y2', 'cy'):
                    if _is_num(el.get(k)):
                        v = float(el[k]) + shift_y
                        el[k] = int(v) if v.is_integer() else round(v, 2)
            pts = el.get('points')
            if isinstance(pts, list):
                new_pts = []
                for pt in pts:
                    if isinstance(pt, (list, tuple)) and len(pt) == 2 and _is_num(pt[0]) and _is_num(pt[1]):
                        nx = float(pt[0]) + shift_x
                        ny = float(pt[1]) + shift_y
                        new_pts.append([int(nx) if nx.is_integer() else round(nx, 2),
                                        int(ny) if ny.is_integer() else round(ny, 2)])
                    else:
                        new_pts.append(pt)
                el['points'] = new_pts


def _fix_negative_coords(
    working: dict[str, Any],
    cur_eval: _EvalReport,
    round_num: int,
    *,
    ctx: _vc.RenderContext | None,
    base_dir: pathlib.Path | None,
) -> tuple[dict[str, Any], _EvalReport, list[FixAction]]:
    if cur_eval.neg_bounds is None:
        return working, cur_eval, []
    min_x, min_y = cur_eval.neg_bounds
    pad = 16
    shift_x = _snap_up(-min_x + pad, 4) if min_x < 0.0 else 0
    shift_y = _snap_up(-min_y + pad, 4) if min_y < 0.0 else 0
    if shift_x == 0 and shift_y == 0:
        return working, cur_eval, []

    cand = copy.deepcopy(working)
    _shift_spec_canvas(cand, shift_x, shift_y)
    c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir)
    if _is_strictly_better(cur_eval, c_eval):
        act = FixAction(
            target_id='canvas',
            field='shift',
            old_value={'min_x': round(min_x, 1), 'min_y': round(min_y, 1)},
            new_value={'dx': shift_x, 'dy': shift_y},
            reason=f'shift canvas by (+{shift_x}, +{shift_y}) to eliminate negative coordinates',
            round_num=round_num,
        )
        return cand, c_eval, [act]
    return working, cur_eval, []


# ───────────────────────── Fixer Phase D: Arrow Labels, Routes & Free Text ─────────────────────────
def _map_arrow_labels(cur_eval: _EvalReport) -> dict[str, tuple[int, tuple]]:
    """Map compiled text element ids (`_lab*` and `<arrow_id>~txt`) to `(entry_idx, lint_arrow_tuple)`."""
    by_el_id: dict[str, tuple[int, tuple]] = {}
    by_idx_num: dict[int, tuple[int, tuple]] = {}
    for la in cur_eval.lint_arrows:
        sp = la[4]
        eidx = sp.get('_af_idx')
        if eidx is None:
            continue
        el_id = str(sp.get('_el_id', ''))
        by_el_id[el_id] = (eidx, la)
        if sp.get('_halo'):
            by_el_id[sp['_halo'][0]] = (eidx, la)
        if el_id.startswith('_arrow') and el_id[6:].isdigit():
            by_idx_num[int(el_id[6:])] = (eidx, la)

    lab_map: dict[str, tuple[int, tuple]] = {}
    for e in cur_eval.conv:
        if e.get('type') != 'text':
            continue
        tid = str(e.get('id', ''))
        cid = e.get('containerId')
        if cid and str(cid) in by_el_id:
            lab_map[tid] = by_el_id[str(cid)]
        elif tid.startswith('_lab') and tid[4:].isdigit():
            num = int(tid[4:])
            if num in by_idx_num:
                lab_map[tid] = by_idx_num[num]
            else:
                # Arrow had an explicit user `id`; match by text + closest label anchor
                txt = str(e.get('text', ''))
                cx = float(e['x']) + float(e.get('width', 0)) / 2.0
                cy = float(e['y']) + float(e.get('height', 0)) / 2.0
                best = None
                best_dist = 1e18
                for la in cur_eval.lint_arrows:
                    sp = la[4]
                    eidx = sp.get('_af_idx')
                    if eidx is None or str(sp.get('text', '')) != txt:
                        continue
                    pts = la[2]
                    at = float(sp.get('labelAt', 0.5))
                    lx, ly, _ = VCONN.point_along(pts, at)
                    dx = float(sp.get('labelDx', 0))
                    dy = float(sp.get('labelDy', 0))
                    dist = math.hypot((lx + dx) - cx, (ly + dy) - cy)
                    if dist < best_dist:
                        best_dist = dist
                        best = (eidx, la)
                if best is not None:
                    lab_map[tid] = best
    return lab_map


def _polyline_len(pts: list[tuple[float, float]]) -> float:
    return sum(
        math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
        for k in range(len(pts) - 1)
    )


def _find_offending_arrows(cur_eval: _EvalReport) -> list[tuple[int, tuple, dict[str, Any]]]:
    """Identify every arrow whose label triggers a collision/overlap/crowded diagnostic, plus hints.

    Dispatches primarily on structured `Diagnostic` objects (`code`, `element_id`, `target_id`,
    `patch`), falling back to regex parsing of legacy message strings only when structured
    metadata is missing.
    """
    lab_map = _map_arrow_labels(cur_eval)
    conv_texts = [e for e in cur_eval.conv if e.get('type') == 'text']
    conv_by_id = {str(e.get('id', '')): e for e in conv_texts}
    out: dict[int, tuple[tuple, dict[str, Any]]] = {}

    def _register(eidx: int, la: tuple, hint: dict[str, Any]) -> None:
        if eidx not in out:
            out[eidx] = (la, dict(hint))
        else:
            prev_hint = out[eidx][1]
            prev_hint['min_dy'] = max(prev_hint.get('min_dy', 0.0), hint.get('min_dy', 0.0))
            prev_hint['min_dx'] = max(prev_hint.get('min_dx', 0.0), hint.get('min_dx', 0.0))
            prev_hint['span_doc'] = max(prev_hint.get('span_doc', 0.0), hint.get('span_doc', 0.0))
            if hint.get('arrow_len') and not prev_hint.get('arrow_len'):
                prev_hint['arrow_len'] = hint['arrow_len']
            for flag in ('er_end', 'obstacle', 'crowded', 'too_short'):
                if hint.get(flag):
                    prev_hint[flag] = True
            if hint.get('reason') and not prev_hint.get('reason'):
                prev_hint['reason'] = hint['reason']

    fallback_messages: list[str] = []

    for d in cur_eval.diagnostics:
        p = d.patch if isinstance(d.patch, dict) else None
        if p is not None and (p.get('text_id') or p.get('other_id')):
            is_arrow_shaft = (d.code == 'ARROW_CROSS_TEXT' and bool(p.get('arrow_shaft')))
            is_crowded_short = (d.code == 'ARROW_TOO_SHORT' and bool(p.get('crowded')))
            is_arrowhead = (d.code == 'LABEL_COLLISION' and bool(p.get('arrowhead_overlap')))
            is_er_end = (d.code == 'LABEL_COLLISION' and bool(p.get('er_end')))
            is_text_hit = (d.code == 'LABEL_COLLISION' and bool(p.get('obstacle')))
            if not (is_arrow_shaft or is_crowded_short or is_arrowhead or is_er_end or is_text_hit):
                continue

            reason = (
                'give crowded arrow label room or float clear of short arrow' if is_crowded_short else
                'move arrow label clear of arrow shaft' if is_arrow_shaft else
                'float arrow label clear of arrowhead' if is_arrowhead else
                'move arrow label clear of ER endpoint marker' if is_er_end else
                'move arrow label clear of overlapping text/shape'
            )
            tid_candidates = [str(x) for x in (p.get('text_id'), p.get('other_id')) if x is not None]
            for tid in tid_candidates:
                if tid not in lab_map:
                    continue
                eidx, la = lab_map[tid]
                _register(eidx, la, {
                    'min_dy': float(p.get('min_dy', 0.0)),
                    'min_dx': float(p.get('min_dx', 0.0)),
                    'span_doc': float(p.get('span_doc', 0.0)),
                    'arrow_len': float(p.get('arrow_len', 0.0)),
                    'crowded': bool(is_crowded_short or is_arrowhead),
                    'too_short': is_crowded_short,
                    'er_end': is_er_end,
                    'obstacle': is_text_hit,
                    'reason': reason,
                    'label_el': conv_by_id.get(tid),
                })
        elif d.severity == 'warning' and p is None:
            fallback_messages.append(d.message)

    if not cur_eval.diagnostics:
        fallback_messages = list(cur_eval.soft_warnings)

    # Regex fallback ONLY for unstructured / legacy warning messages
    for w in fallback_messages:
        w_low = w.lower()
        is_arrow_shaft = w.startswith('arrow label “') and "rests on an arrow's line" in w
        is_crowded_short = (
            (w.startswith('label “') and ('no room left for the line' in w or ('spans ' in w and ' along an arrow only ' in w)))
            or 'nhãn quá dài so với mũi tên' in w_low
        )
        is_arrowhead = w.startswith('label “') and 'overlaps its own arrowhead' in w
        is_er_end = w.startswith('label “') and ('zero-one/zero-many' in w or 'bar or crow of an ER end' in w)
        is_text_hit = (
            (w.startswith('text “') and ('overlaps text “' in w or 'border of shape' in w))
            or (w.startswith('bound label “') and 'overlaps bound label “' in w)
        )
        if not (is_arrow_shaft or is_crowded_short or is_arrowhead or is_er_end or is_text_hit):
            continue

        quoted = re.findall(r'“([^”]+)”', w) or re.findall(r'"([^"]+)"', w)
        if not quoted:
            continue

        hint_dy = 0.0
        hint_dx = 0.0
        span_doc = 0.0
        arrow_len = 0.0
        mdy = _RE_LAB_AT_LEAST_DY.search(w)
        if mdy:
            hint_dy = float(mdy.group(1) or mdy.group(2))
        mdx = _RE_LAB_AT_LEAST_DX.search(w)
        if mdx:
            hint_dx = float(mdx.group(1))
        msp = _RE_LABEL_SPANS.search(w) or _RE_LABEL_OVERLAPS_HEAD.search(w)
        if msp:
            span_doc = float(msp.group(1))
            arrow_len = float(msp.group(2))

        for snip in quoted:
            snip_norm = snip.replace('\n', ' ')
            matched_te: list[tuple[int, tuple, dict]] = []
            for te in conv_texts:
                tid = str(te.get('id', ''))
                if tid not in lab_map:
                    continue
                t_txt = str(te.get('text', ''))
                t_norm = t_txt.replace('\n', ' ')
                if t_norm.startswith(snip_norm) or snip_norm in t_norm:
                    eidx, la = lab_map[tid]
                    matched_te.append((eidx, la, te))
            if arrow_len > 0.0 and len(matched_te) > 1:
                close = [m for m in matched_te if abs(_polyline_len(m[1][2]) - arrow_len) <= 18.0]
                if close:
                    matched_te = close
            for eidx, la, te in matched_te:
                reason = (
                    'give crowded arrow label room or float clear of short arrow' if is_crowded_short else
                    'move arrow label clear of arrow shaft' if is_arrow_shaft else
                    'float arrow label clear of arrowhead' if is_arrowhead else
                    'move arrow label clear of ER endpoint marker' if is_er_end else
                    'move arrow label clear of overlapping text/shape'
                )
                _register(eidx, la, {
                    'min_dy': hint_dy,
                    'min_dx': hint_dx,
                    'span_doc': span_doc,
                    'arrow_len': arrow_len,
                    'crowded': bool(is_crowded_short or is_arrowhead),
                    'too_short': is_crowded_short,
                    'er_end': is_er_end,
                    'obstacle': is_text_hit,
                    'reason': reason,
                    'label_el': te,
                })

    return [(eidx, la, hint) for eidx, (la, hint) in out.items()]


def _segment_at_label(pts: list[tuple[float, float]], at: float) -> tuple[float, float, float, bool]:
    """Return `(dx_seg, dy_seg, slope_abs, is_near_vertical)` of the segment carrying `labelAt`."""
    if len(pts) < 2:
        return 1.0, 0.0, 0.0, False
    segs = [
        (pts[k], pts[k + 1], math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]))
        for k in range(len(pts) - 1)
    ]
    tot = sum(s[2] for s in segs) or 1.0
    rem = at * tot if at <= 1.0 else min(at, tot)
    p0, p1 = segs[-1][0], segs[-1][1]
    for a, b, L in segs:
        if rem <= L or (a, b, L) == segs[-1]:
            p0, p1 = a, b
            break
        rem -= L
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    slope_abs = abs(dy) / max(abs(dx), 1e-6)
    return dx, dy, slope_abs, slope_abs > 3.0


def _try_widen_dag_gap_for_arrow(
    working: dict[str, Any],
    cur_eval: _EvalReport,
    pts: list[tuple[float, float]],
    needed_gap: int,
    reason: str,
    round_num: int,
    *,
    ctx: _vc.RenderContext | None,
    base_dir: pathlib.Path | None,
) -> tuple[dict[str, Any], _EvalReport, list[FixAction]] | None:
    """Increase DAG `layoutRankGap`/`layoutGap` (capped at 220px) to give a short arrow room."""
    lay_mode = _get_dag_layout_mode(working)
    if lay_mode is None or needed_gap > 220:
        return None
    if lay_mode == 'dag-auto':
        eff_col = working.get('col')
        eff_target = working.get('target')
        if eff_col is None and eff_target is None and ctx is not None:
            eff_col = ctx.cot
            eff_target = ctx.target
        resolved = VAL.choose_dag_orientation(working, col=eff_col, target=eff_target)
        is_lr = (resolved == 'dag-lr')
    else:
        is_lr = (lay_mode != 'dag-tb')
    overall_horiz = len(pts) >= 2 and abs(pts[-1][0] - pts[0][0]) >= abs(pts[-1][1] - pts[0][1])
    is_cross_rank = overall_horiz if is_lr else (not overall_horiz)

    lay = working.get('layout')
    is_dict_lay = isinstance(lay, dict)
    if is_cross_rank:
        dict_k, top_k = 'rankGap', 'layoutRankGap'
        default_g = VAL._AUTO_TB_DEFAULT_RANK_GAP if (lay_mode == 'dag-auto' and not is_lr) else VAL._DEFAULT_RANK_GAP
    else:
        dict_k, top_k, default_g = 'nodeGap', 'layoutGap', VAL._DEFAULT_NODE_GAP

    if is_dict_lay and _is_num(lay.get(dict_k)):
        cur_gap = float(lay[dict_k])
    elif _is_num(working.get(top_k)):
        cur_gap = float(working[top_k])
    else:
        cur_gap = default_g

    if needed_gap <= cur_gap:
        return None

    trials = [min(220, needed_gap)]
    if trials[0] + 16 <= 220:
        trials.append(min(220, trials[0] + 16))

    for target_g in trials:
        cand = copy.deepcopy(working)
        if is_dict_lay:
            old_v = cand['layout'].get(dict_k)
            cand['layout'][dict_k] = target_g
            fld = f'layout.{dict_k}'
        else:
            old_v = cand.get(top_k)
            cand[top_k] = target_g
            fld = top_k
        c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir)
        if _is_strictly_better(cur_eval, c_eval):
            act = FixAction('layout', fld, old_v, target_g, reason, round_num)
            return cand, c_eval, [act]
    return None


def _try_widen_relative_gap_for_arrow(
    working: dict[str, Any],
    cur_eval: _EvalReport,
    from_id: str | None,
    to_id: str | None,
    needed_gap: int,
    reason: str,
    round_num: int,
    *,
    ctx: _vc.RenderContext | None,
    base_dir: pathlib.Path | None,
) -> tuple[dict[str, Any], _EvalReport, list[FixAction]] | None:
    """Increase relative `gap`/`gapX`/`gapY`/`relGap` (capped at 220px) on a node placed relative to its peer."""
    if not from_id or not to_id or needed_gap > 220:
        return None
    by_id = {e.resolved_id: e for e in cur_eval.entries if e.resolved_id}
    pair_checks = [
        (by_id.get(to_id), from_id),
        (by_id.get(from_id), to_id),
    ]
    target_ent: _SpecEntry | None = None
    rel_key: str | None = None
    for ent, peer_id in pair_checks:
        if ent is None:
            continue
        for rk in ('rightOf', 'leftOf', 'below', 'above'):
            if ent.elem.get(rk) == peer_id:
                target_ent = ent
                rel_key = rk
                break
        if target_ent is not None:
            break
    if target_ent is None or rel_key is None:
        return None

    el = target_ent.elem
    is_horiz = rel_key in ('rightOf', 'leftOf')
    use_own_gap = target_ent.effective_type in VLAY._MACRO_GAP_TYPES
    if is_horiz and 'gapX' in el:
        gap_field = 'gapX'
    elif (not is_horiz) and 'gapY' in el:
        gap_field = 'gapY'
    elif 'relGap' in el or use_own_gap:
        gap_field = 'relGap'
    else:
        gap_field = 'gap'

    default_g = 64.0 if is_horiz else 48.0
    old_v = el.get(gap_field)
    cur_gap = float(old_v) if _is_num(old_v) else default_g
    if needed_gap <= cur_gap:
        return None

    trials = [min(220, needed_gap)]
    if trials[0] + 16 <= 220:
        trials.append(min(220, trials[0] + 16))

    for target_g in trials:
        cand = copy.deepcopy(working)
        c_ent = _collect_spec_entries(cand)[target_ent.entry_idx]
        c_ent.elem[gap_field] = target_g
        c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir)
        if (
            len(c_eval.overlaps) <= len(cur_eval.overlaps)
            and _is_strictly_better(cur_eval, c_eval)
        ):
            act = FixAction(target_ent.target_label, gap_field, old_v, target_g, reason, round_num)
            return cand, c_eval, [act]
    return None


def _fix_arrow_labels_and_routes(
    working: dict[str, Any],
    cur_eval: _EvalReport,
    round_num: int,
    *,
    aggressive: bool,
    ctx: _vc.RenderContext | None,
    base_dir: pathlib.Path | None,
) -> tuple[dict[str, Any], _EvalReport, list[FixAction]]:
    actions: list[FixAction] = []
    max_off = 180 if aggressive else 120

    # 1. Fix colliding / crowded / ER-ring-touching arrow labels
    offending = _find_offending_arrows(cur_eval)
    for eidx, la, hint in offending:
        if eidx >= len(cur_eval.entries):
            continue
        ent0 = cur_eval.entries[eidx]
        el0 = ent0.elem
        from_id, to_id, pts, dau, _sp = la
        at = float(el0.get('labelAt', 0.5))
        seg_dx, seg_dy, slope_abs, near_vert = _segment_at_label(pts, at)
        sz = float(el0.get('size', 16))
        txt = str(el0.get('text', ''))
        tw = _est_text_w(txt, sz, mono=False)
        th = _est_text_h(txt, sz, line_height=1.35)
        cur_dy = el0.get('labelDy')
        cur_dx = el0.get('labelDx')

        # Strategy A1/A2: On crowded short arrows in DAG or relative-positioned specs, widen gap cleanly first
        if hint.get('crowded'):
            doc = max(float(hint.get('span_doc', 0.0)), th if near_vert else tw)
            needed_gap = _snap_up(doc + (58.0 if dau >= 1 else 30.0), 4)
            gap_reason = f"widen spacing for crowded arrow label “{txt[:22]}”"

            dag_res = _try_widen_dag_gap_for_arrow(
                working, cur_eval, pts, needed_gap, gap_reason, round_num,
                ctx=ctx, base_dir=base_dir,
            )
            if dag_res is not None:
                working, cur_eval, gap_acts = dag_res
                actions.extend(gap_acts)
                continue

            if _get_dag_layout_mode(working) is None:
                rel_res = _try_widen_relative_gap_for_arrow(
                    working, cur_eval, from_id, to_id, needed_gap, gap_reason, round_num,
                    ctx=ctx, base_dir=base_dir,
                )
                if rel_res is not None:
                    working, cur_eval, gap_acts = rel_res
                    actions.extend(gap_acts)
                    continue

        # Strategy A3: Float/lift/shift arrow label (`labelDy` / `labelDx` / `labelAt`)
        candidates: list[dict[str, Any]] = []
        A = cur_eval.hinh.get(from_id) if from_id else None
        B = cur_eval.hinh.get(to_id) if to_id else None
        lx, ly, _ = VCONN.point_along(pts, at) if len(pts) >= 2 else (0.0, 0.0, 0.0)

        if near_vert or hint.get('min_dx', 0.0) > 0.0:
            base_dx = _snap_up(max(tw / 2.0 + 8.0, hint.get('min_dx', 0.0) + 2.0), 2)
            sign = -1 if (_is_num(cur_dx) and float(cur_dx) < 0) else 1
            dx_vals: list[int] = []
            if hint.get('er_end') and _is_num(cur_dx):
                cur_mag = int(abs(float(cur_dx)))
                sgn_x = 1 if float(cur_dx) >= 0 else -1
                dx_vals.extend([sgn_x * (cur_mag + step) for step in (2, 4, 6, 8, 12)])
            if hint.get('obstacle') and _is_num(cur_dx) and abs(float(cur_dx)) >= base_dx:
                mag = int(abs(float(cur_dx)))
                dx_vals.extend([sign * (mag + 16), -sign * base_dx, -sign * (base_dx + 14), sign * (mag + 32)])
            else:
                dx_vals.extend([sign * base_dx, sign * (base_dx + 12), -sign * base_dx, -sign * (base_dx + 12)])
            if hint.get('crowded') and A and B:
                right_lim = max(float(A['x']) + float(A['w']), float(B['x']) + float(B['w']))
                left_lim = min(float(A['x']), float(B['x']))
                dx_vals.extend([
                    _snap_up(max(base_dx, right_lim - lx + tw / 2.0 + 8.0), 2),
                    -_snap_up(max(base_dx, lx - left_lim + tw / 2.0 + 8.0), 2),
                ])
            seen_dx: set[int] = set()
            for dv in dx_vals:
                if dv in seen_dx or not (-max_off <= dv <= max_off):
                    continue
                seen_dx.add(dv)
                candidates.append({'labelDx': dv})
        else:
            slope_signed = seg_dy / seg_dx if abs(seg_dx) > 1e-6 else 0.0
            dx_eff = float(cur_dx) if _is_num(cur_dx) else 0.0
            # Exact clearance above & below the sloped line accounting for existing labelDx
            need_pos = _snap_up(max(
                slope_signed * dx_eff + slope_abs * (tw / 2.0) + th / 2.0 + 6.0,
                hint.get('min_dy', 0.0) + 2.0,
                th / 2.0 + 6.0,
            ), 2)
            need_neg = _snap_up(max(
                -slope_signed * dx_eff + slope_abs * (tw / 2.0) + th / 2.0 + 6.0,
                hint.get('min_dy', 0.0) + 2.0,
                th / 2.0 + 6.0,
            ), 2)
            prefer_pos = _is_num(cur_dy) and float(cur_dy) > 0
            dy_vals: list[int] = []
            if hint.get('er_end') and _is_num(cur_dy):
                cur_mag = int(abs(float(cur_dy)))
                sgn_y = 1 if float(cur_dy) >= 0 else -1
                dy_vals.extend([sgn_y * (cur_mag + step) for step in (2, 4, 6, 8, 12)])
            if prefer_pos:
                dy_vals.extend([need_pos, need_pos + 6, need_pos + 10, -need_neg, -(need_neg + 10), need_pos + 24, -(need_neg + 24)])
            else:
                dy_vals.extend([-need_neg, -(need_neg + 6), -(need_neg + 10), need_pos, need_pos + 10, -(need_neg + 24), need_pos + 24])
            if hint.get('crowded') or hint.get('er_end'):
                dy_vals.extend([-22, -24, -26, -30, 22, 24, 26, 30])
            if hint.get('crowded') and A and B:
                top_lim = min(float(A['y']), float(B['y']))
                bot_lim = max(float(A['y']) + float(A['h']), float(B['y']) + float(B['h']))
                dy_clear_above = -_snap_up(max(need_neg, ly - top_lim + th / 2.0 + 8.0), 2)
                dy_clear_below = _snap_up(max(need_pos, bot_lim - ly + th / 2.0 + 8.0), 2)
                dy_vals.extend([dy_clear_above, dy_clear_below, dy_clear_above - 6, dy_clear_below + 6])
            if hint.get('obstacle') and _is_num(cur_dy):
                cur_mag = int(abs(float(cur_dy)))
                sgn = 1 if float(cur_dy) >= 0 else -1
                dy_vals = [sgn * (cur_mag + 14), -sgn * (need_neg if sgn > 0 else need_pos),
                           sgn * (cur_mag + 28), -sgn * ((need_neg if sgn > 0 else need_pos) + 14)] + dy_vals
            seen_dy: set[int] = set()
            for dv in dy_vals:
                if dv in seen_dy or not (-max_off <= dv <= max_off):
                    continue
                seen_dy.add(dv)
                candidates.append({'labelDy': dv})

        # Primary candidates: direct labelDy / labelDx offsets; try expensive labelAt grid only if needed
        fallback_candidates: list[dict[str, Any]] = []
        if hint.get('er_end') or hint.get('obstacle') or aggressive:
            for alt_at in (0.5, 0.35, 0.65, 0.25, 0.75):
                if abs(alt_at - at) > 0.03:
                    fallback_candidates.append({'labelAt': alt_at})
                    if not near_vert:
                        base_dy = _snap_up(th / 2.0 + 6.0, 2)
                        for ld in (-base_dy, -22, -24, base_dy, 22):
                            fallback_candidates.append({'labelAt': alt_at, 'labelDy': ld})

        best_cand = None
        best_eval = cur_eval
        best_patch: dict[str, Any] | None = None
        best_cost = 1e18
        arr_len = max(_polyline_len(pts), 100.0)

        def _try_label_patches(patch_list: list[dict[str, Any]]) -> None:
            nonlocal best_cand, best_eval, best_patch, best_cost
            for patch in patch_list:
                cand = copy.deepcopy(working)
                c_ent = _collect_spec_entries(cand)[eidx]
                changed_any = False
                for pk, pv in patch.items():
                    if c_ent.elem.get(pk) != pv:
                        c_ent.elem[pk] = pv
                        changed_any = True
                if not changed_any:
                    continue
                c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir, compute_detours=False)
                if not _is_strictly_better(cur_eval, c_eval):
                    continue
                # Prefer fewer warnings, then smallest visual displacement (normalize fractional labelAt to px)
                cost = 0.0
                for pk, pv in patch.items():
                    if not _is_num(pv):
                        continue
                    old_pv = float(el0.get(pk, 0.5 if pk == 'labelAt' else 0.0))
                    diff = abs(float(pv) - old_pv)
                    cost += (diff * arr_len) if pk == 'labelAt' else diff
                if best_cand is None or _score_report(c_eval) < _score_report(best_eval) or (
                    _score_report(c_eval) == _score_report(best_eval) and cost < best_cost
                ):
                    best_cand = cand
                    best_eval = c_eval
                    best_patch = patch
                    best_cost = cost

        _try_label_patches(candidates)
        if fallback_candidates:
            need_fallback = (
                best_cand is None
                or any(o_idx == eidx for o_idx, _, _ in _find_offending_arrows(best_eval))
            )
            if need_fallback:
                _try_label_patches(fallback_candidates)

        if best_cand is not None and best_patch is not None:
            for pk, pv in best_patch.items():
                actions.append(FixAction(
                    target_id=ent0.target_label,
                    field=pk,
                    old_value=el0.get(pk),
                    new_value=pv,
                    reason=hint.get('reason') or 'adjust arrow label offset to clear collision',
                    round_num=round_num,
                ))
            working = best_cand
            cur_eval = best_eval

    # 2. Fix very short arrows hiding arrowheads (primary: structured `ARROW_TOO_SHORT`, fallback: regex)
    short_items: list[tuple[str, str, float, int]] = []
    for d in list(cur_eval.diagnostics):
        p = d.patch if isinstance(d.patch, dict) else None
        if (
            d.code == 'ARROW_TOO_SHORT'
            and p is not None
            and p.get('op') == 'grow_gap'
            and not p.get('crowded')
            and p.get('from') is not None
            and p.get('to') is not None
        ):
            short_items.append((
                str(p['from']),
                str(p['to']),
                float(p.get('length', 0.0)),
                int(p.get('heads', 1)),
            ))
        elif p is None and d.severity == 'warning' and d.code in ('ARROW_TOO_SHORT', 'GENERIC_WARNING'):
            m_sh = _RE_ARROW_TOO_SHORT.match(d.message)
            if m_sh:
                short_items.append((m_sh.group(1), m_sh.group(2), float(m_sh.group(3)), int(m_sh.group(4))))
    if not cur_eval.diagnostics:
        for w in list(cur_eval.soft_warnings):
            m_sh = _RE_ARROW_TOO_SHORT.match(w)
            if m_sh:
                short_items.append((m_sh.group(1), m_sh.group(2), float(m_sh.group(3)), int(m_sh.group(4))))

    for fa, fb, dai_val, dau_n in short_items:
        needed_gap = 84 if dau_n >= 2 else 44
        la_match = next((x for x in cur_eval.lint_arrows if str(x[0]) == fa and str(x[1]) == fb), None)
        pts_m = la_match[2] if la_match is not None else []
        reason_sh = f"lengthen short arrow {fa}->{fb} ({dai_val:.0f}px) for arrowheads"

        dag_res = _try_widen_dag_gap_for_arrow(
            working, cur_eval, pts_m, needed_gap, reason_sh, round_num,
            ctx=ctx, base_dir=base_dir,
        )
        if dag_res is not None:
            working, cur_eval, gap_acts = dag_res
            actions.extend(gap_acts)
            continue

        if _get_dag_layout_mode(working) is None:
            rel_res = _try_widen_relative_gap_for_arrow(
                working, cur_eval, fa, fb, needed_gap, reason_sh, round_num,
                ctx=ctx, base_dir=base_dir,
            )
            if rel_res is not None:
                working, cur_eval, gap_acts = rel_res
                actions.extend(gap_acts)
                continue

            # Explicit-coordinate fallback: nudge target shape slightly along arrow axis
            by_id = {e.resolved_id: e for e in cur_eval.entries if e.resolved_id}
            ea, eb = by_id.get(fa), by_id.get(fb)
            if (
                ea is not None and eb is not None
                and not any(k in eb.elem for k in _REL_POS_KEYS)
                and _is_num(eb.elem.get('x')) and _is_num(eb.elem.get('y'))
                and fa in cur_eval.hinh and fb in cur_eval.hinh
            ):
                ha, hb = cur_eval.hinh[fa], cur_eval.hinh[fb]
                acx, acy = float(ha['x']) + float(ha['w']) / 2.0, float(ha['y']) + float(ha['h']) / 2.0
                bcx, bcy = float(hb['x']) + float(hb['w']) / 2.0, float(hb['y']) + float(hb['h']) / 2.0
                deficit = _snap_up(max(12.0, (needed_gap - 12.0) - dai_val + 8.0), 4)
                axis = 'x' if abs(bcx - acx) >= abs(bcy - acy) else 'y'
                sign = 1 if (bcx >= acx if axis == 'x' else bcy >= acy) else -1
                old_v = eb.elem[axis]
                new_v = _snap_nearest(float(old_v) + sign * deficit, 4)
                if new_v >= 0 and new_v != old_v:
                    cand = copy.deepcopy(working)
                    c_ent = _collect_spec_entries(cand)[eb.entry_idx]
                    c_ent.elem[axis] = new_v
                    c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir)
                    if len(c_eval.overlaps) <= len(cur_eval.overlaps) and _is_strictly_better(cur_eval, c_eval):
                        actions.append(FixAction(eb.target_label, axis, old_v, new_v, reason_sh, round_num))
                        working, cur_eval = cand, c_eval

    # 3. Fix route-slide (`ROUTE_SLIDE`) and crossing detours (`ARROW_CROSS_SHAPE`), with regex fallback
    if not cur_eval.has_detours and any(d.code == 'ARROW_CROSS_SHAPE' for d in cur_eval.diagnostics):
        cur_eval = _evaluate_spec(working, ctx=ctx, base_dir=base_dir, compute_detours=True)
    route_ops: list[tuple[str, str, str, str, dict[str, Any]]] = []
    for d in list(cur_eval.diagnostics):
        p = d.patch if isinstance(d.patch, dict) else None
        if d.code == 'ROUTE_SLIDE' and p is not None and p.get('op') == 'reroute' and p.get('route'):
            fa, fb = p.get('from') or d.element_id, p.get('to') or d.target_id
            if fa and fb:
                route_ops.append(('slide', str(fa), str(fb), '', {'route': str(p['route'])}))
        elif (
            d.code == 'ARROW_CROSS_SHAPE'
            and p is not None
            and p.get('op') == 'reroute'
            and isinstance(p.get('route_patch'), dict)
            and p['route_patch']
        ):
            fa, fb = p.get('from') or d.element_id, p.get('to') or d.target_id
            obs_id = str(p.get('obstacle') or '')
            clean_patch = {
                k: v for k, v in p['route_patch'].items()
                if k in ('route', 'bend', 'shift', 'clearance')
            }
            if fa and fb and clean_patch:
                route_ops.append(('cross', str(fa), str(fb), obs_id, clean_patch))
        elif p is None and d.severity == 'warning' and d.code in ('ROUTE_SLIDE', 'ARROW_CROSS_SHAPE', 'GENERIC_WARNING'):
            m_slide = _RE_ROUTE_SLIDE.match(d.message)
            if m_slide:
                route_ops.append(('slide', m_slide.group(1), m_slide.group(2), '', {'route': m_slide.group(4)}))
                continue
            m_cross = _RE_ARROW_CROSS_SHAPE.match(d.message)
            if m_cross:
                fa, fb, obs_id, kv_str = m_cross.groups()
                parsed_p: dict[str, Any] = {}
                for km in _RE_QUOTED_KV.finditer(kv_str):
                    k_name, raw_val = km.group(1), km.group(2)
                    if k_name in ('route', 'bend', 'shift', 'clearance'):
                        try:
                            parsed_p[k_name] = json.loads(raw_val)
                        except json.JSONDecodeError:
                            pass
                if parsed_p:
                    route_ops.append(('cross', fa, fb, obs_id, parsed_p))

    if not cur_eval.diagnostics:
        for w in list(cur_eval.soft_warnings):
            m_slide = _RE_ROUTE_SLIDE.match(w)
            if m_slide:
                route_ops.append(('slide', m_slide.group(1), m_slide.group(2), '', {'route': m_slide.group(4)}))
                continue
            m_cross = _RE_ARROW_CROSS_SHAPE.match(w)
            if m_cross:
                fa, fb, obs_id, kv_str = m_cross.groups()
                parsed_p = {}
                for km in _RE_QUOTED_KV.finditer(kv_str):
                    k_name, raw_val = km.group(1), km.group(2)
                    if k_name in ('route', 'bend', 'shift', 'clearance'):
                        try:
                            parsed_p[k_name] = json.loads(raw_val)
                        except json.JSONDecodeError:
                            pass
                if parsed_p:
                    route_ops.append(('cross', fa, fb, obs_id, parsed_p))

    for kind, fa, fb, obs_id, patch in route_ops:
        eidx = _find_arrow_entry_by_endpoints(cur_eval, fa, fb)
        if eidx is None:
            continue
        if kind == 'slide':
            new_r = patch['route']
            cand = copy.deepcopy(working)
            c_ent = _collect_spec_entries(cand)[eidx]
            old_v = c_ent.elem.get('route')
            if old_v != new_r:
                c_ent.elem['route'] = new_r
                c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir, compute_detours=False)
                if _is_strictly_better(cur_eval, c_eval):
                    actions.append(FixAction(
                        c_ent.target_label, 'route', old_v, new_r,
                        f"replace border-sliding route '{old_v}' with '{new_r}'", round_num,
                    ))
                    working, cur_eval = cand, c_eval
            continue

        cand = copy.deepcopy(working)
        c_ent = _collect_spec_entries(cand)[eidx]
        old_vals = {k: c_ent.elem.get(k) for k in patch}
        cleared_keys: dict[str, Any] = {}
        for rk in ('route', 'bend', 'shift', 'clearance'):
            if rk not in patch and rk in c_ent.elem:
                cleared_keys[rk] = c_ent.elem.pop(rk, None)
        for k, v in patch.items():
            c_ent.elem[k] = v
        c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir, compute_detours=False)
        if _is_strictly_better(cur_eval, c_eval):
            for rk, rv in cleared_keys.items():
                actions.append(FixAction(
                    c_ent.target_label, rk, rv, None,
                    f"clear conflicting '{rk}' when rerouting arrow clear of shape '{obs_id}'", round_num,
                ))
            for k, v in patch.items():
                if old_vals[k] != v:
                    actions.append(FixAction(
                        c_ent.target_label, k, old_vals[k], v,
                        f"reroute arrow clear of shape '{obs_id}'", round_num,
                    ))
            working, cur_eval = cand, c_eval

    # 4. Separate parallel-overlapping arrows (`ARROW_PARALLEL_OVERLAP`) via shift, A*, or widening gap
    par_ops: list[tuple[str | None, str | None, str | None, str | None, str]] = []
    for d in list(cur_eval.diagnostics):
        p = d.patch if isinstance(d.patch, dict) else None
        if d.code == 'ARROW_PARALLEL_OVERLAP' and p is not None and p.get('op') == 'separate_parallel':
            par_ops.append((
                str(p['from']) if p.get('from') else None,
                str(p['to']) if p.get('to') else None,
                str(p['other_from']) if p.get('other_from') else None,
                str(p['other_to']) if p.get('other_to') else None,
                str(p.get('axis') or 'V'),
            ))

    for fa, fb, ofa, ofb, _ax in par_ops:
        still_par = any(
            d.code == 'ARROW_PARALLEL_OVERLAP'
            and isinstance(d.patch, dict)
            and d.patch.get('from') == fa and d.patch.get('to') == fb
            and d.patch.get('other_from') == ofa and d.patch.get('other_to') == ofb
            for d in cur_eval.diagnostics
        )
        if not still_par:
            continue
        fixed_par = False
        # Try shifting or A*-routing one of the two overlapping arrows first
        for cand_from, cand_to in ((ofa, ofb), (fa, fb)):
            if not cand_from or not cand_to:
                continue
            eidx = _find_arrow_entry_by_endpoints(cur_eval, cand_from, cand_to)
            if eidx is None:
                continue
            ent_a = cur_eval.entries[eidx]
            cur_r = ent_a.elem.get('route')
            trials_p: list[dict[str, Any]] = []
            if cur_r in ('hvh', 'vhv'):
                cur_sh = float(ent_a.elem.get('shift', 0.0)) if _is_num(ent_a.elem.get('shift')) else 0.0
                for dsh in (16, -16, 32, -32, 48, -48):
                    trials_p.append({'shift': int(round(cur_sh + dsh))})
            trials_p.append({'route': 'astar'})
            for tp in trials_p:
                cand = copy.deepcopy(working)
                c_ent = _collect_spec_entries(cand)[eidx]
                old_map = {k: c_ent.elem.get(k) for k in tp}
                if tp.get('route') == 'astar':
                    c_ent.elem.pop('shift', None)
                    c_ent.elem.pop('bend', None)
                for k, v in tp.items():
                    c_ent.elem[k] = v
                c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir, compute_detours=False)
                if _is_strictly_better(cur_eval, c_eval):
                    for k, v in tp.items():
                        if old_map[k] != v:
                            actions.append(FixAction(
                                c_ent.target_label, k, old_map[k], v,
                                f"separate parallel overlapping arrows {fa}->{fb} and {ofa}->{ofb}",
                                round_num,
                            ))
                    working, cur_eval = cand, c_eval
                    fixed_par = True
                    break
            if fixed_par:
                break

        if fixed_par:
            continue

        # Fallback: widen DAG or relative gap if corridor is too narrow for parallel lanes
        la_match = next(
            (x for x in cur_eval.lint_arrows if str(x[0]) == str(fa) and str(x[1]) == str(fb)),
            None,
        )
        pts_m = la_match[2] if la_match is not None else []
        reason_par = f"widen corridor to separate parallel arrows {fa}->{fb} and {ofa}->{ofb}"
        lay_mode = _get_dag_layout_mode(working)
        if lay_mode is not None:
            lay = working.get('layout')
            is_dict_l = isinstance(lay, dict)
            cur_rg = float(lay['rankGap']) if (is_dict_l and _is_num(lay.get('rankGap'))) else (
                float(working['layoutRankGap']) if _is_num(working.get('layoutRankGap')) else VAL._DEFAULT_RANK_GAP
            )
            needed_g = min(220, int(round(cur_rg + 32)))
            dag_res = _try_widen_dag_gap_for_arrow(
                working, cur_eval, pts_m, needed_g, reason_par, round_num,
                ctx=ctx, base_dir=base_dir,
            )
            if dag_res is not None:
                working, cur_eval, gap_acts = dag_res
                actions.extend(gap_acts)
        elif fa and fb:
            rel_res = _try_widen_relative_gap_for_arrow(
                working, cur_eval, fa, fb, 112, reason_par, round_num,
                ctx=ctx, base_dir=base_dir,
            )
            if rel_res is not None:
                working, cur_eval, gap_acts = rel_res
                actions.extend(gap_acts)

    # 5. Resolve arrow-arrow crossings (`ARROW_CROSS_ARROW`) via detour route / bend / shift, else `jump: True`
    cross_ops: list[tuple[str | None, str | None, str | None, str | None]] = []
    for d in list(cur_eval.diagnostics):
        p = d.patch if isinstance(d.patch, dict) else None
        if d.code == 'ARROW_CROSS_ARROW' and p is not None and p.get('op') == 'reroute' and p.get('other_from'):
            cross_ops.append((
                str(p['from']) if p.get('from') else None,
                str(p['to']) if p.get('to') else None,
                str(p['other_from']) if p.get('other_from') else None,
                str(p['other_to']) if p.get('other_to') else None,
            ))

    for fa, fb, ofa, ofb in cross_ops:
        still_cross = any(
            d.code == 'ARROW_CROSS_ARROW'
            and isinstance(d.patch, dict)
            and d.patch.get('from') == fa and d.patch.get('to') == fb
            and d.patch.get('other_from') == ofa and d.patch.get('other_to') == ofb
            for d in cur_eval.diagnostics
        )
        if not still_cross:
            continue
        fixed_cr = False
        for cand_from, cand_to in ((ofa, ofb), (fa, fb)):
            if not cand_from or not cand_to:
                continue
            eidx = _find_arrow_entry_by_endpoints(cur_eval, cand_from, cand_to)
            if eidx is None:
                continue
            trials_c: list[dict[str, Any]] = [
                {'route': 'astar'},
                {'route': 'u-top'},
                {'route': 'u-bottom'},
                {'bend': 48},
                {'bend': -48},
                {'jump': True},
            ]
            for tc in trials_c:
                cand = copy.deepcopy(working)
                c_ent = _collect_spec_entries(cand)[eidx]
                old_map = {k: c_ent.elem.get(k) for k in tc}
                if 'route' in tc:
                    c_ent.elem.pop('bend', None)
                    c_ent.elem.pop('shift', None)
                elif 'bend' in tc:
                    c_ent.elem.pop('route', None)
                for k, v in tc.items():
                    c_ent.elem[k] = v
                c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir, compute_detours=False)
                if _is_strictly_better(cur_eval, c_eval):
                    for k, v in tc.items():
                        if old_map[k] != v:
                            actions.append(FixAction(
                                c_ent.target_label, k, old_map[k], v,
                                f"resolve crossing between {fa}->{fb} and {ofa}->{ofb}",
                                round_num,
                            ))
                    working, cur_eval = cand, c_eval
                    fixed_cr = True
                    break
            if fixed_cr:
                break

    return working, cur_eval, actions


# ───────────────────────── Fixer Phase D-Width (Strategy B): Oversized Horizontal Width ─────────────────────────
def _clean_coord(v: float) -> int | float:
    rv = round(v, 2)
    return int(rv) if float(rv).is_integer() else rv


def _is_width_issue(cur_eval: _EvalReport) -> bool:
    if any(d.code in ('OVERSIZED_WIDTH', 'SMALL_FONT') for d in cur_eval.diagnostics):
        return True
    sm = cur_eval.scale_metrics
    if sm is not None and (sm.smallest_px < _vc.CHU_MIN or sm.diagram_w > sm.max_w):
        return True
    return any(_RE_WIDTH_TOO_WIDE.search(w) for w in cur_eval.all_warnings)


def _occupied_x_intervals(cur_eval: _EvalReport) -> list[tuple[float, float]]:
    """Collect occupied horizontal X-intervals for all non-background, non-arrow top-level elements."""
    raw_spans: list[tuple[float, float]] = []
    # Index conv extents by veId and groupId for full visual width (including below-labels, icons, tags)
    ve_x: dict[str, list[float]] = {}
    grp_x: dict[str, list[float]] = {}
    for c in cur_eval.conv:
        if c.get('isDeleted') or c.get('type') in ('arrow', 'line'):
            continue
        cx0 = float(c.get('x', 0.0))
        cx1 = cx0 + float(c.get('width', 0.0))
        cd = c.get('customData')
        if isinstance(cd, dict) and isinstance(cd.get('veId'), str) and cd['veId']:
            ve_x.setdefault(cd['veId'], []).extend((cx0, cx1))
        for gid in c.get('groupIds') or ():
            if isinstance(gid, str) and gid.startswith('grp_'):
                grp_x.setdefault(gid[4:], []).extend((cx0, cx1))

    for ent in cur_eval.entries:
        if ent.parent_type is not None:
            continue
        el = ent.elem
        et = ent.effective_type
        if et in ('arrow', 'line', 'fanout', 'fanin', 'pair', 'callout', 'boundary', 'anchor', 'raw'):
            continue
        # Skip background zone frames so internal dead whitespace can be compacted
        if (
            et in _CONTAINER_BG_TYPES
            or el.get('under')
            or el.get('contains')
            or (et in ('k8s', 'state', 'c4') and str(el.get('kind', '')).lower() in ('namespace', 'ns', 'composite', 'boundary'))
        ):
            continue
        xs: list[float] = []
        rid = ent.resolved_id
        if rid:
            if rid in cur_eval.hinh:
                h = cur_eval.hinh[rid]
                xs.extend((float(h['x']), float(h['x']) + float(h['w'])))
            if rid in ve_x:
                xs.extend(ve_x[rid])
            if rid in grp_x:
                xs.extend(grp_x[rid])
        if et in _ATOMIC_HORIZONTAL_TYPES and isinstance(el.get('elements'), list):
            for ch in cur_eval.entries:
                if ch.container is el['elements']:
                    crid = ch.resolved_id
                    if crid and crid in cur_eval.hinh:
                        h = cur_eval.hinh[crid]
                        xs.extend((float(h['x']), float(h['x']) + float(h['w'])))
                    elif _is_num(ch.elem.get('x')) and _is_num(ch.elem.get('w')):
                        ox = float(el.get('dx', 0.0)) if et == 'group' else 0.0
                        xs.extend((ox + float(ch.elem['x']), ox + float(ch.elem['x']) + float(ch.elem['w'])))
        if not xs:
            if _is_num(el.get('x')) and _is_num(el.get('w')):
                xs.extend((float(el['x']), float(el['x']) + float(el['w'])))
            elif et == 'text' and _is_num(el.get('x')):
                tw = _est_text_w(str(el.get('text', '')), float(el.get('size', 16.0)), mono=bool(el.get('mono')))
                al = el.get('align', 'left')
                tx = float(el['x']) - (tw / 2.0 if al == 'center' else (tw if al == 'right' else 0.0))
                xs.extend((tx, tx + tw))
        if xs:
            raw_spans.append((min(xs), max(xs)))

    if not raw_spans:
        return []
    raw_spans.sort()
    merged: list[list[float]] = [[raw_spans[0][0], raw_spans[0][1]]]
    for a, b in raw_spans[1:]:
        if a <= merged[-1][1] + 2.0:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(m[0], m[1]) for m in merged]


def _piecewise_compress_x(vx: float, cuts: list[tuple[float, float, float]]) -> float:
    """Strictly monotonic piecewise-linear X-compression across gap intervals `(g0, g1, cut_amt)`."""
    shift = 0.0
    for g0, g1, cut_amt in cuts:
        if vx >= g1:
            shift += cut_amt
        elif vx > g0:
            span = max(g1 - g0, 1e-6)
            shift += cut_amt * ((vx - g0) / span)
    return vx - shift


def _fix_oversized_width(
    working: dict[str, Any],
    cur_eval: _EvalReport,
    round_num: int,
    *,
    aggressive: bool,
    ctx: _vc.RenderContext | None,
    base_dir: pathlib.Path | None,
) -> tuple[dict[str, Any], _EvalReport, list[FixAction]]:
    """Strategy B: Repair oversized horizontal width / `smallest text < 8.0px`.

    1. For `layout: "dag-lr"` specs: switch to `"dag-tb"` under the monotonic guard when it
       brings `smallest_px >= 8.0` (or eliminates width warnings without adding lint errors).
    2. For `layout: "dag-tb"` specs with oversized `layoutGap`/`nodeGap`: compact horizontal gap.
    3. For explicit / relative layouts: compact oversized `frame` horizontal margins, oversized
       relative horizontal gaps (> 140px), or excessive empty inter-column whitespace (> 140px).
    """
    if not _is_width_issue(cur_eval) or cur_eval.scale_metrics is None:
        return working, cur_eval, []

    sm0 = cur_eval.scale_metrics
    lay_mode = _get_dag_layout_mode(working)

    # B1 · DAG layout orientation switch (`dag-lr` -> `dag-tb`) or oversized `dag-tb` horizontal nodeGap
    if lay_mode == 'dag-lr':
        cand = copy.deepcopy(working)
        if isinstance(cand.get('layout'), dict):
            old_v = cand['layout'].get('mode', 'dag-lr')
            cand['layout']['mode'] = 'dag-tb'
            fld = 'layout.mode'
        else:
            old_v = cand.get('layout')
            cand['layout'] = 'dag-tb'
            fld = 'layout'
        c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir)
        if (
            c_eval.compile_error is None
            and c_eval.scale_metrics is not None
            and len(c_eval.hard_errors) <= len(cur_eval.hard_errors)
            and _is_strictly_better(cur_eval, c_eval)
            and c_eval.scale_metrics.diagram_w < sm0.diagram_w
            and (
                (sm0.smallest_px < _vc.CHU_MIN and c_eval.scale_metrics.smallest_px >= _vc.CHU_MIN)
                or (sm0.smallest_px >= _vc.CHU_MIN and c_eval.scale_metrics.smallest_px >= sm0.smallest_px)
            )
        ):
            sm1 = c_eval.scale_metrics
            act = FixAction(
                'layout', fld, old_v, 'dag-tb',
                f"switch overly wide dag-lr ({sm0.diagram_w:.0f}px, smallest text {sm0.smallest_px:.1f}px) "
                f"to dag-tb ({sm1.diagram_w:.0f}px, {sm1.smallest_px:.1f}px)",
                round_num,
            )
            return cand, c_eval, [act]
        return working, cur_eval, []

    if lay_mode == 'dag-tb':
        lay = working.get('layout')
        is_dict = isinstance(lay, dict)
        cur_ng = float(lay['nodeGap']) if (is_dict and _is_num(lay.get('nodeGap'))) else (
            float(working['layoutGap']) if _is_num(working.get('layoutGap')) else VAL._DEFAULT_NODE_GAP
        )
        if cur_ng > 76.0:
            cand = copy.deepcopy(working)
            if is_dict:
                old_v = cand['layout'].get('nodeGap')
                cand['layout']['nodeGap'] = 56
                fld = 'layout.nodeGap'
            else:
                old_v = cand.get('layoutGap')
                cand['layoutGap'] = 56
                fld = 'layoutGap'
            c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir)
            if (
                c_eval.compile_error is None
                and c_eval.scale_metrics is not None
                and c_eval.scale_metrics.diagram_w < sm0.diagram_w - 8.0
                and _is_strictly_better(cur_eval, c_eval)
            ):
                act = FixAction('layout', fld, old_v, 56, 'compact oversized dag-tb horizontal nodeGap', round_num)
                return cand, c_eval, [act]
        return working, cur_eval, []

    if lay_mode == 'dag-auto':
        lay = working.get('layout')
        is_dict = isinstance(lay, dict)
        cur_ng = float(lay['nodeGap']) if (is_dict and _is_num(lay.get('nodeGap'))) else (
            float(working['layoutGap']) if _is_num(working.get('layoutGap')) else VAL._DEFAULT_NODE_GAP
        )
        cur_rg = float(lay['rankGap']) if (is_dict and _is_num(lay.get('rankGap'))) else (
            float(working['layoutRankGap']) if _is_num(working.get('layoutRankGap')) else VAL._AUTO_TB_DEFAULT_RANK_GAP
        )

        def _make_dag_auto_cand(switch_tb: bool, tighten_gaps: bool) -> tuple[dict[str, Any], list[FixAction]] | None:
            cand = copy.deepcopy(working)
            acts: list[FixAction] = []
            if switch_tb:
                if is_dict:
                    old_m = cand['layout'].get('mode', 'dag-auto')
                    cand['layout']['mode'] = 'dag-tb'
                    acts.append(FixAction('layout', 'layout.mode', old_m, 'dag-tb', '', round_num))
                else:
                    old_m = cand.get('layout')
                    cand['layout'] = 'dag-tb'
                    acts.append(FixAction('layout', 'layout', old_m, 'dag-tb', '', round_num))
            if tighten_gaps:
                if cur_ng > 76.0:
                    if is_dict:
                        old_ng = cand['layout'].get('nodeGap')
                        cand['layout']['nodeGap'] = 56
                        acts.append(FixAction('layout', 'layout.nodeGap', old_ng, 56, 'compact oversized dag-auto horizontal nodeGap', round_num))
                    else:
                        old_ng = cand.get('layoutGap')
                        cand['layoutGap'] = 56
                        acts.append(FixAction('layout', 'layoutGap', old_ng, 56, 'compact oversized dag-auto layoutGap', round_num))
                if cur_rg > 100.0:
                    if is_dict:
                        old_rg = cand['layout'].get('rankGap')
                        cand['layout']['rankGap'] = 84
                        acts.append(FixAction('layout', 'layout.rankGap', old_rg, 84, 'compact oversized dag-auto rankGap', round_num))
                    else:
                        old_rg = cand.get('layoutRankGap')
                        cand['layoutRankGap'] = 84
                        acts.append(FixAction('layout', 'layoutRankGap', old_rg, 84, 'compact oversized dag-auto layoutRankGap', round_num))
            return (cand, acts) if acts else None

        best_dag: tuple[tuple[int, int, int, int, float], dict[str, Any], _EvalReport, list[FixAction]] | None = None
        cur_par_cnt = sum(1 for d in cur_eval.diagnostics if d.code == 'ARROW_PARALLEL_OVERLAP')
        for pref_rank, (sw_tb, tig) in enumerate(((False, True), (True, False), (True, True))):
            built = _make_dag_auto_cand(sw_tb, tig)
            if built is None:
                continue
            cand, cand_acts = built
            c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir)
            if (
                c_eval.compile_error is None
                and sum(1 for d in c_eval.diagnostics if d.code == 'ARROW_PARALLEL_OVERLAP') > cur_par_cnt
            ):
                continue
            if (
                c_eval.compile_error is not None
                or c_eval.scale_metrics is None
                or len(c_eval.hard_errors) > len(cur_eval.hard_errors)
                or c_eval.scale_metrics.diagram_w >= sm0.diagram_w - 8.0
            ):
                continue
            sm1 = c_eval.scale_metrics
            improved_strict = _is_strictly_better(cur_eval, c_eval)
            improved_width = (
                len(c_eval.all_warnings) <= len(cur_eval.all_warnings)
                and len(_non_scale_hard_errors(c_eval)) <= len(_non_scale_hard_errors(cur_eval))
                and sm1.diagram_w < sm0.diagram_w - 16.0
                and sm1.smallest_px >= sm0.smallest_px
            )
            if not (improved_strict or improved_width):
                continue
            for a in cand_acts:
                if not a.reason:
                    a.reason = (
                        f"switch overly wide dag-auto ({sm0.diagram_w:.0f}px, smallest text {sm0.smallest_px:.1f}px) "
                        f"to dag-tb ({sm1.diagram_w:.0f}px, {sm1.smallest_px:.1f}px)"
                    )
            rank_key = (
                0 if sm1.smallest_px >= _vc.CHU_MIN else 1,
                len(c_eval.hard_errors),
                len(c_eval.all_warnings),
                pref_rank,
                sm1.diagram_w,
            )
            if best_dag is None or rank_key < best_dag[0]:
                best_dag = (rank_key, cand, c_eval, cand_acts)

        if best_dag is not None:
            return best_dag[1], best_dag[2], best_dag[3]
        return working, cur_eval, []

    if working.get('extends'):
        return working, cur_eval, []

    actions: list[FixAction] = []

    # B2.1 · Compact oversized horizontal padding on auto-fit `frame`/`cloudzone` containers
    cand_pad = copy.deepcopy(working)
    pad_acts: list[FixAction] = []
    for ent in _collect_spec_entries(cand_pad):
        el = ent.elem
        if ent.effective_type not in VLAY._CONTAINS_MACRO_TYPES or not el.get('contains'):
            continue
        for pk in ('padX', 'padLeft', 'padRight', 'padding'):
            pv = el.get(pk)
            if _is_num(pv) and float(pv) > 48.0:
                el[pk] = 26
                pad_acts.append(FixAction(ent.target_label, pk, pv, 26, 'compact oversized horizontal frame margin', round_num))
            elif pk == 'padding' and isinstance(pv, list) and len(pv) == 2 and _is_num(pv[0]) and float(pv[0]) > 48.0:
                old_p = list(pv)
                el['padding'] = [26, pv[1]]
                pad_acts.append(FixAction(ent.target_label, 'padding', old_p, [26, pv[1]], 'compact oversized horizontal frame margin', round_num))
    if pad_acts:
        c_eval = _evaluate_spec(cand_pad, ctx=ctx, base_dir=base_dir)
        if (
            c_eval.compile_error is None
            and c_eval.scale_metrics is not None
            and c_eval.scale_metrics.diagram_w < cur_eval.scale_metrics.diagram_w - 8.0
            and _is_strictly_better(cur_eval, c_eval)
        ):
            working, cur_eval = cand_pad, c_eval
            actions.extend(pad_acts)
            if not _is_width_issue(cur_eval):
                return working, cur_eval, actions

    # B2.2 · Compact oversized relative horizontal gaps (> 140px) on `rightOf`/`leftOf` or `row`
    cand_rel = copy.deepcopy(working)
    rel_acts: list[FixAction] = []
    for ent in _collect_spec_entries(cand_rel):
        if ent.parent_type is not None:
            continue
        el = ent.elem
        et = ent.effective_type
        if et == 'row' and _is_num(el.get('gap')) and float(el['gap']) > 140.0:
            old_g = el['gap']
            el['gap'] = 84
            rel_acts.append(FixAction(ent.target_label, 'gap', old_g, 84, 'compact oversized horizontal row gap', round_num))
        elif 'rightOf' in el or 'leftOf' in el:
            for gk in ('gapX', 'relGap', 'gap'):
                if gk == 'gap' and et in VLAY._MACRO_GAP_TYPES:
                    continue
                if _is_num(el.get(gk)) and float(el[gk]) > 140.0:
                    old_g = el[gk]
                    el[gk] = 88
                    rel_acts.append(FixAction(ent.target_label, gk, old_g, 88, 'compact oversized relative horizontal gap', round_num))
    if rel_acts:
        c_eval = _evaluate_spec(cand_rel, ctx=ctx, base_dir=base_dir)
        if (
            c_eval.compile_error is None
            and c_eval.scale_metrics is not None
            and c_eval.scale_metrics.diagram_w < cur_eval.scale_metrics.diagram_w - 8.0
            and _is_strictly_better(cur_eval, c_eval)
        ):
            working, cur_eval = cand_rel, c_eval
            actions.extend(rel_acts)
            if not _is_width_issue(cur_eval):
                return working, cur_eval, actions

    # B2.3 · Compact excessive explicit inter-column horizontal whitespace (> 140px)
    cols = _occupied_x_intervals(cur_eval)
    if len(cols) >= 2:
        best_comp_cand: dict[str, Any] | None = None
        best_comp_eval: _EvalReport = cur_eval
        best_comp_acts: list[FixAction] = []
        # Evaluate both gentle (88px) and tighter (64px) targets; pick fewest remaining warnings (tie-break gentler)
        for target_gap in (88.0, 64.0):
            cuts: list[tuple[float, float, float]] = []  # (g0, g1, cut_amt)
            for idx_c in range(len(cols) - 1):
                g0, g1 = cols[idx_c][1], cols[idx_c + 1][0]
                gap_w = g1 - g0
                if gap_w <= 140.0:
                    continue
                min_safe = target_gap
                for _fa, _fb, pts, dau, sp in cur_eval.lint_arrows:
                    if len(pts) < 2:
                        continue
                    ax0 = min(p[0] for p in pts)
                    ax1 = max(p[0] for p in pts)
                    if ax0 <= g0 + 14.0 and ax1 >= g1 - 14.0:
                        min_safe = max(min_safe, 84.0 if dau >= 2 else 48.0)
                        atxt = str(sp.get('text') or '').strip()
                        if atxt and not any(k in sp for k in ('labelDy', 'labelDx')):
                            tw = _est_text_w(atxt, float(sp.get('size', 16.0)), mono=False)
                            min_safe = max(min_safe, float(_snap_up(tw + 58.0, 4)))
                min_safe = min(140.0, min_safe)
                excess = gap_w - min_safe
                if excess >= 16.0:
                    cut_amt = float(int(excess // 4) * 4)
                    if cut_amt >= 16.0:
                        cuts.append((g0, g1, cut_amt))
            if not cuts:
                continue

            cand = copy.deepcopy(working)
            cand_acts: list[FixAction] = []
            cand_entries = _collect_spec_entries(cand)
            for ent in cand_entries:
                if ent.parent_type is not None:
                    continue
                el = ent.elem
                et = ent.effective_type
                if any(k in el for k in ('rightOf', 'leftOf', 'alignX', 'alignLeft', 'alignRight', 'centerX')):
                    continue
                if et == 'group':
                    # Find group's leftmost child X to compute uniform dx compression
                    xs_g = []
                    for ch in cand_entries:
                        if ch.container is el.get('elements'):
                            crid = ch.resolved_id
                            if crid and crid in cur_eval.hinh:
                                xs_g.append(float(cur_eval.hinh[crid]['x']))
                            elif _is_num(ch.elem.get('x')):
                                xs_g.append(float(el.get('dx', 0.0)) + float(ch.elem['x']))
                    if xs_g:
                        gx0 = min(xs_g)
                        delta_g = _piecewise_compress_x(gx0, cuts) - gx0
                        if abs(delta_g) >= 2.0:
                            old_dx = el.get('dx', 0)
                            new_dx = _clean_coord(float(old_dx) + delta_g)
                            el['dx'] = new_dx
                            cand_acts.append(FixAction(ent.target_label, 'dx', old_dx, new_dx, 'compact excessive horizontal column gap', round_num))
                    continue

                is_bg_box = (
                    (et in _CONTAINER_BG_TYPES or el.get('under'))
                    and not el.get('contains')
                    and _is_num(el.get('x')) and _is_num(el.get('w'))
                )
                if is_bg_box:
                    old_x, old_w = el['x'], el['w']
                    nx0 = _clean_coord(_piecewise_compress_x(float(old_x), cuts))
                    nx1 = _clean_coord(_piecewise_compress_x(float(old_x) + float(old_w), cuts))
                    nw = _clean_coord(max(40.0, float(nx1) - float(nx0)))
                    if nx0 != old_x:
                        el['x'] = nx0
                        cand_acts.append(FixAction(ent.target_label, 'x', old_x, nx0, 'compact excessive horizontal column gap', round_num))
                    if nw != old_w:
                        el['w'] = nw
                        cand_acts.append(FixAction(ent.target_label, 'w', old_w, nw, 'shrink container width after horizontal gap compaction', round_num))
                    continue

                for xk in ('x', 'x1', 'x2', 'cx'):
                    if _is_num(el.get(xk)):
                        old_v = el[xk]
                        new_v = _clean_coord(_piecewise_compress_x(float(old_v), cuts))
                        if new_v != old_v:
                            el[xk] = new_v
                            cand_acts.append(FixAction(ent.target_label, xk, old_v, new_v, 'compact excessive horizontal column gap', round_num))

                pts_el = el.get('points')
                if isinstance(pts_el, list):
                    new_pts = []
                    pts_changed = False
                    for pt in pts_el:
                        if isinstance(pt, (list, tuple)) and len(pt) == 2 and _is_num(pt[0]) and _is_num(pt[1]):
                            nx = _clean_coord(_piecewise_compress_x(float(pt[0]), cuts))
                            if nx != pt[0]:
                                pts_changed = True
                            new_pts.append([nx, pt[1]])
                        else:
                            new_pts.append(pt)
                    if pts_changed:
                        old_pts = copy.deepcopy(pts_el)
                        el['points'] = new_pts
                        cand_acts.append(FixAction(ent.target_label, 'points', old_pts, new_pts, 'compact excessive horizontal column gap', round_num))

            if not cand_acts:
                continue
            c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir)
            if (
                c_eval.compile_error is None
                and c_eval.scale_metrics is not None
                and c_eval.scale_metrics.diagram_w < cur_eval.scale_metrics.diagram_w - 8.0
                and len(c_eval.overlaps) <= len(cur_eval.overlaps)
                and _is_strictly_better(cur_eval, c_eval)
            ):
                if best_comp_cand is None or _score_report(c_eval) < _score_report(best_comp_eval):
                    best_comp_cand = cand
                    best_comp_eval = c_eval
                    best_comp_acts = cand_acts
                if not _is_width_issue(c_eval):
                    break

        if best_comp_cand is not None:
            working, cur_eval = best_comp_cand, best_comp_eval
            actions.extend(best_comp_acts)

    return working, cur_eval, actions


def _find_arrow_entry_by_endpoints(cur_eval: _EvalReport, from_id: str, to_id: str) -> int | None:
    for a, b, _pts, _dau, sp in cur_eval.lint_arrows:
        if str(a) == from_id and str(b) == to_id and sp.get('_af_idx') is not None:
            return int(sp['_af_idx'])
    return None


def _fix_free_text_collisions(
    working: dict[str, Any],
    cur_eval: _EvalReport,
    round_num: int,
    *,
    ctx: _vc.RenderContext | None,
    base_dir: pathlib.Path | None,
) -> tuple[dict[str, Any], _EvalReport, list[FixAction]]:
    """Nudge plain `t: 'text'` elements when `LABEL_COLLISION` diagnostics report overlap or border clipping."""
    actions: list[FixAction] = []
    text_entries = [
        e for e in cur_eval.entries
        if e.effective_type == 'text' and _is_num(e.elem.get('x')) and _is_num(e.elem.get('y'))
        and not any(k in e.elem for k in _REL_POS_KEYS)
    ]
    if not text_entries:
        return working, cur_eval, actions

    nudge_targets: list[tuple[str | None, str | None, list[tuple[str, float]]]] = []
    for d in list(cur_eval.diagnostics):
        p = d.patch if isinstance(d.patch, dict) else None
        if d.code == 'LABEL_COLLISION' and p is not None and p.get('suggested_coords'):
            coords = [
                (str(ax), float(val))
                for ax, val in p['suggested_coords']
                if ax in ('x', 'y') and _is_num(val)
            ]
            if coords:
                nudge_targets.append((
                    str(p['text_id']) if p.get('text_id') else None,
                    str(p.get('text', '')) or None,
                    coords,
                ))
        elif p is None and d.severity == 'warning' and d.code in ('LABEL_COLLISION', 'GENERIC_WARNING'):
            m_ov = _RE_TEXT_OVERLAP.match(d.message)
            if m_ov:
                nudge_targets.append((None, m_ov.group(1), [('y', float(m_ov.group(3))), ('y', float(m_ov.group(4)))]))
            else:
                m_bd = _RE_TEXT_BORDER.match(d.message)
                if m_bd:
                    coords = [(cm.group(1), float(cm.group(2))) for cm in _RE_COORD_SUGGEST.finditer(m_bd.group(3))]
                    if coords:
                        nudge_targets.append((None, m_bd.group(1), coords))

    if not cur_eval.diagnostics:
        for w in list(cur_eval.soft_warnings):
            m_ov = _RE_TEXT_OVERLAP.match(w)
            if m_ov:
                nudge_targets.append((None, m_ov.group(1), [('y', float(m_ov.group(3))), ('y', float(m_ov.group(4)))]))
            else:
                m_bd = _RE_TEXT_BORDER.match(w)
                if m_bd:
                    coords = [(cm.group(1), float(cm.group(2))) for cm in _RE_COORD_SUGGEST.finditer(m_bd.group(3))]
                    if coords:
                        nudge_targets.append((None, m_bd.group(1), coords))

    for text_id, snip, suggested_coords in nudge_targets:
        matched: list[_SpecEntry] = []
        if text_id:
            matched = [e for e in text_entries if e.resolved_id == text_id]
        if not matched and snip:
            matched = [
                e for e in text_entries
                if str(e.elem.get('text', '')).startswith(snip) or snip in str(e.elem.get('text', ''))
            ]
        if not matched:
            continue
        ent0 = matched[0]
        best_cand = None
        best_eval = cur_eval
        best_action: FixAction | None = None
        best_dist = 1e18

        for axis, target_val in suggested_coords:
            new_v = _snap_nearest(target_val, 2)
            if new_v < 0:
                continue
            old_v = ent0.elem[axis]
            if new_v == old_v:
                continue
            cand = copy.deepcopy(working)
            c_ent = _collect_spec_entries(cand)[ent0.entry_idx]
            c_ent.elem[axis] = new_v
            c_eval = _evaluate_spec(cand, ctx=ctx, base_dir=base_dir, compute_detours=False)
            if not _is_strictly_better(cur_eval, c_eval):
                continue
            dist = abs(float(new_v) - float(old_v))
            if best_cand is None or _score_report(c_eval) < _score_report(best_eval) or (
                _score_report(c_eval) == _score_report(best_eval) and dist < best_dist
            ):
                best_cand = cand
                best_eval = c_eval
                best_dist = dist
                best_action = FixAction(
                    ent0.target_label, axis, old_v, new_v,
                    'nudge free text clear of overlapping text or shape border', round_num,
                )

        if best_cand is not None and best_action is not None:
            working, cur_eval = best_cand, best_eval
            actions.append(best_action)

    return working, cur_eval, actions


# ───────────────────────── Public API ─────────────────────────
def autofix_spec(
    spec: dict[str, Any],
    *,
    max_rounds: int = 4,
    aggressive: bool = False,
    ctx: _vc.RenderContext | None = None,
    base_dir: str | pathlib.Path | None = None,
) -> AutoFixResult:
    """Iteratively repair geometric lint issues in `spec` without mutating the caller's dict.

    Runs up to `max_rounds` rounds, applying box-size expansion, sibling-overlap separation,
    negative-coordinate canvas shift, arrow `labelDy`/`labelDx`/detour adjustments, and
    free-text nudges. Every change is guarded by a strict monotonic `dung()` + `soat()` check.
    """
    working = copy.deepcopy(spec)
    eff_base = pathlib.Path(base_dir).resolve() if base_dir is not None else None
    eval0 = _evaluate_spec(working, ctx=ctx, base_dir=eff_base)
    warnings_before = list(eval0.all_warnings)
    diags_before = [d.to_dict() for d in eval0.diagnostics]
    metrics_before = eval0.metrics.to_dict() if eval0.metrics is not None else None

    if eval0.compile_error is not None or not warnings_before or max_rounds <= 0:
        return AutoFixResult(
            spec=working,
            actions=[],
            warnings_before=warnings_before,
            warnings_after=list(warnings_before),
            rounds=0,
            changed=False,
            compile_error=eval0.compile_error,
            diagnostics_before=diags_before,
            diagnostics_after=list(diags_before),
            metrics_before=metrics_before,
            metrics_after=dict(metrics_before) if metrics_before is not None else None,
        )

    cur_eval = eval0
    all_actions: list[FixAction] = []
    rounds_run = 0

    for round_num in range(1, max_rounds + 1):
        if not cur_eval.all_warnings:
            break
        rounds_run = round_num
        round_start_spec = copy.deepcopy(working)
        round_start_eval = cur_eval
        round_actions: list[FixAction] = []

        # Phase A: Expand tight/overflowing boxes first (box growth affects overlaps & arrows)
        working, cur_eval, acts_a = _fix_tight_boxes(
            working, cur_eval, round_num, aggressive=aggressive, ctx=ctx, base_dir=eff_base,
        )
        round_actions.extend(acts_a)

        # Phase B: Separate overlapping explicit-coordinate sibling nodes
        working, cur_eval, acts_b = _fix_sibling_overlaps(
            working, cur_eval, round_num, aggressive=aggressive, ctx=ctx, base_dir=eff_base,
        )
        round_actions.extend(acts_b)

        # Phase C: Shift negative explicit coordinates safely when applicable
        working, cur_eval, acts_c = _fix_negative_coords(
            working, cur_eval, round_num, ctx=ctx, base_dir=eff_base,
        )
        round_actions.extend(acts_c)

        # Phase D: Repair oversized horizontal width / `smallest text < 8.0px` (dag-lr -> dag-tb or compact gaps)
        working, cur_eval, acts_w = _fix_oversized_width(
            working, cur_eval, round_num, aggressive=aggressive, ctx=ctx, base_dir=eff_base,
        )
        round_actions.extend(acts_w)

        # Phase E: Adjust crowded/colliding arrow labels (`layoutRankGap`/`gap`/`labelDy`/`labelDx`/`labelAt`) & detours
        working, cur_eval, acts_d = _fix_arrow_labels_and_routes(
            working, cur_eval, round_num, aggressive=aggressive, ctx=ctx, base_dir=eff_base,
        )
        round_actions.extend(acts_d)

        # Phase F: Nudge plain free text that overlaps text or clips a shape border
        working, cur_eval, acts_e = _fix_free_text_collisions(
            working, cur_eval, round_num, ctx=ctx, base_dir=eff_base,
        )
        round_actions.extend(acts_e)

        # Round-level monotonic safety guard: rollback and stop early if no net progress
        if not round_actions or not _is_strictly_better(round_start_eval, cur_eval):
            working = round_start_spec
            cur_eval = round_start_eval
            if not all_actions:
                rounds_run = 0
            else:
                rounds_run = round_num - 1
            break

        all_actions.extend(round_actions)

    if not cur_eval.has_detours and any(d.code == 'ARROW_CROSS_SHAPE' for d in cur_eval.diagnostics):
        cur_eval = _evaluate_spec(working, ctx=ctx, base_dir=eff_base, compute_detours=True)

    warnings_after = list(cur_eval.all_warnings)
    changed = bool(all_actions) and working != spec
    return AutoFixResult(
        spec=working,
        actions=all_actions,
        warnings_before=warnings_before,
        warnings_after=warnings_after,
        rounds=rounds_run,
        changed=changed,
        diagnostics_before=diags_before,
        diagnostics_after=[d.to_dict() for d in cur_eval.diagnostics],
        metrics_before=metrics_before,
        metrics_after=cur_eval.metrics.to_dict() if cur_eval.metrics is not None else None,
    )


def autofix_file(
    path: str | pathlib.Path,
    *,
    output: str | pathlib.Path | None = None,
    in_place: bool = False,
    dry_run: bool = False,
    max_rounds: int = 4,
    aggressive: bool = False,
    ctx: _vc.RenderContext | None = None,
) -> AutoFixResult:
    """Load a spec JSON file, run `autofix_spec()`, and optionally write the fixed spec.

    - `dry_run=True`: never writes to disk (even if `output` or `in_place` is set).
    - `output=...`: writes the resulting JSON (`indent=2, ensure_ascii=False`) to `output`.
    - `in_place=True`: overwrites `path` only when `result.changed` is True.
    """
    src = pathlib.Path(path)
    try:
        raw_text = src.read_text(encoding='utf-8')
    except OSError as exc:
        err = f'failed to read {src}: {exc}'
        return AutoFixResult(spec={}, actions=[], warnings_before=[err], warnings_after=[err], rounds=0, changed=False, compile_error=err)
    try:
        spec = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        err = f'{src.name} is not valid JSON: {exc}'
        return AutoFixResult(spec={}, actions=[], warnings_before=[err], warnings_after=[err], rounds=0, changed=False, compile_error=err)

    res = autofix_spec(
        spec,
        max_rounds=max_rounds,
        aggressive=aggressive,
        ctx=ctx,
        base_dir=src.resolve().parent,
    )

    if not dry_run and res.compile_error is None:
        formatted = json.dumps(res.spec, indent=2, ensure_ascii=False) + '\n'
        if output is not None:
            dst = pathlib.Path(output)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(formatted, encoding='utf-8')
        elif in_place and res.changed:
            src.write_text(formatted, encoding='utf-8')

    return res


def format_fix_report(result: AutoFixResult, *, as_json: bool = False) -> str:
    """Format an `AutoFixResult` as human-readable text or structured JSON."""
    if as_json:
        return json.dumps(result.to_dict(), indent=2, ensure_ascii=False)

    wb = len(result.warnings_before)
    wa = len(result.warnings_after)
    lines: list[str] = []
    if result.compile_error:
        lines.append(f"✗ Auto-fix failed: {result.compile_error}")
        return '\n'.join(lines)
    if result.changed:
        icon = '✓' if wa == 0 else '•'
        lines.append(
            f"{icon} Auto-fix: {len(result.actions)} fix(es) applied in {result.rounds} round(s) "
            f"(warnings: {wb} -> {wa})"
        )
        for act in result.actions:
            lines.append(
                f"  [R{act.round_num}] {act.target_id}.{act.field}: "
                f"{act.old_value!r} -> {act.new_value!r} ({act.reason})"
            )
    else:
        icon = '✓' if wa == 0 else '•'
        lines.append(f"{icon} Auto-fix: no changes applied (warnings: {wa})")

    if result.warnings_after:
        lines.append(f"Remaining warnings ({wa}):")
        for w in result.warnings_after:
            lines.append(f"  • {w}")

    return '\n'.join(lines)
