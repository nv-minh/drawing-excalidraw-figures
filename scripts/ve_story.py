"""Step-by-step storytelling slide decks (`--steps`) and pure-CSS animated SVGs (`--animate`).

Pure Python 3 stdlib + existing `scripts/ve_*` / `engine/theme` modules:
  - Feature A (`--steps`):
      * `extract_steps(spec)` — 4-tier step detection:
          1. Explicit top-level `"steps"` array (`title`, `show`, `highlight`, `dim`, optional `hide`/`cumulative`)
          2. Explicit per-element `"step"` (int >= 1 or list[int]) on nodes/connectors
          3. Label number auto-detection: Unicode circled numbers `①`..`⑩` (`\u2460`..`\u2469`, plus `⑪`..`⑳` / `❶`..`❿`),
             `[1]` / `(1)` / `1.` / `1)` / `Step 1:` prefixes on arrows & nodes
          4. Topological BFS/longest-path wave fallback (capped at `max_waves=8`)
      * `build_step_specs(spec, *, dim_future=False, highlight_current=True)` —
          resolves DAG/relative/auto-fit layout ONCE upfront and injects a locked invisible
          canvas bounds box so every slide renders at IDENTICAL dimensions with zero jitter.
      * `build_steps_html(slides, ...)` — zero-CDN, XSS-safe self-contained HTML slide deck
          with keyboard navigation (`←`/`→`/`Space`/`Home`/`End`/`1-9`/`t`), Light/Dark toggle,
          and progress bar.
      * `render_steps(spec, out_dir, ...)` — renders all step SVGs/PNGs in a SINGLE warm
          Playwright browser session (`_pages` reused across all steps).
  - Feature B (`--animate`):
      * `animate_svg(svg_text, *, mode="flow", duration_s=2.4, step_count=0)` —
          zero-JS pure-CSS `<style id="ve-animate-css">` injection supporting `flow`, `pulse`,
          and `steps` modes; idempotent; valid XML; passes `engine.theme.audit()` with 0
          violations; honors `prefers-reduced-motion: no-preference` and `reduce`.
"""
from __future__ import annotations

from collections import defaultdict, deque
import copy
from dataclasses import dataclass, field
import html as _html
import json
import math
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_autolayout as VAUTO  # noqa: E402
import ve_core as _vc  # noqa: E402
from ve_core import ROOT, RenderContext  # noqa: E402
import ve_fs_guard as _fsg  # noqa: E402
import ve_layout as VLAY  # noqa: E402
import ve_lint as _vl  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_svg_sanitize as _svgsan  # noqa: E402

__all__ = [
    'ANIMATE_MODES',
    'ANIMATE_STYLE_ID',
    'StepPlan',
    'StepSpec',
    'animate_svg',
    'build_step_specs',
    'build_steps_html',
    'extract_steps',
    'render_steps',
]

ANIMATE_MODES = ('flow', 'pulse', 'steps', 'packets')
ANIMATE_STYLE_ID = 've-animate-css'
ANIMATE_COMMENT_MARKER = 've-animate-style'
SVG_NS = 'http://www.w3.org/2000/svg'
XLINK_NS = 'http://www.w3.org/1999/xlink'

# Register standard SVG namespaces once so ET.tostring never emits `ns0:` prefixes
ET.register_namespace('', SVG_NS)
ET.register_namespace('xlink', XLINK_NS)

# ───────────────────────── constants & regexes ─────────────────────────
_CONNECTOR_TYPES = frozenset({'arrow', 'pair', 'fanout', 'fanin', 'trunk', 'callout'})
_CONTAINER_TYPES = frozenset({'frame', 'cloudzone', 'k8s', 'state', 'c4'})
_NON_NODE_TYPES = frozenset({
    'arrow', 'line', 'fanout', 'fanin', 'trunk', 'pair', 'callout',
    'frame', 'cloudzone', 'boundary', 'brace', 'legend', 'axis', 'span',
})
_ARROW_STEP_SCHEMA_TYPES = frozenset({'arrow', 'fanout', 'fanin', 'trunk'})

# Unicode circled numbers: ①..⑳ (\u2460..\u2473) and dingbat negative circled ❶..❿ (\u2776..\u277f)
_CIRCLED_MAP: dict[str, int] = {}
for _i in range(20):
    _CIRCLED_MAP[chr(0x2460 + _i)] = _i + 1
for _i in range(10):
    _CIRCLED_MAP[chr(0x2776 + _i)] = _i + 1

_CIRCLED_RE = re.compile(r'([\u2460-\u2473\u2776-\u277f])')
_BRACKET_PREFIX_RE = re.compile(r'^\s*[\[\(](\d{1,2})[\]\)]\s*(.*)$', re.S)
_DOT_PREFIX_RE = re.compile(r'^\s*(\d{1,2})[\.\)]\s+(.+)$', re.S)
_WORD_STEP_RE = re.compile(r'^\s*step\s+(\d{1,2})(?:\s*[:\-–—]\s*|\s+)(.*)$', re.I | re.S)

_VE_ANIM_CLASS_PREFIX = 've-anim-'
_ANIMATE_COMMENT_RE = re.compile(r'\s*<!--\s*ve-animate-style\s*-->\s*')
_XML_DECL_RE = re.compile(r'^(\s*<\?xml\b[^?]*\?>\s*)')


# ───────────────────────── dataclasses ─────────────────────────
@dataclass
class StepPlan:
    """Logical plan for a single step in a progressive storytelling sequence."""

    step: int
    title: str
    show: list[str]
    highlight: list[str] = field(default_factory=list)
    dim: list[str] = field(default_factory=list)
    source: str = 'auto'
    # Internal element indices in the resolved spec's top-level `elements` array
    # (allows tracking unlabeled/un-id'd arrows, notes, frames, etc. unambiguously).
    show_indices: list[int] = field(default_factory=list)
    highlight_indices: list[int] = field(default_factory=list)
    dim_indices: list[int] = field(default_factory=list)
    notes: str = ''

    @property
    def show_ids(self) -> list[str]:
        return self.show

    @property
    def highlight_ids(self) -> list[str]:
        return self.highlight

    @property
    def dim_ids(self) -> list[str]:
        return self.dim


@dataclass
class StepSpec:
    """Materialized, schema-valid VE spec for a single slide with locked canvas bounds."""

    step: int
    total: int
    title: str
    subtitle: str
    spec: dict
    plan: StepPlan
    bounds: tuple[float, float, float, float]
    notes: str = ''


# ───────────────────────── spec loading & element helpers ─────────────────────────
def _load_spec_and_elements(spec, *, base_dir=None) -> tuple[dict, list[dict], pathlib.Path | None, pathlib.Path | None]:
    """Normalize a spec dict, element list, or JSON file path and resolve `extends` if present."""
    spec_dict, src_path, eff_base = _vc._normalize_spec_input(spec, base_dir=base_dir)
    if src_path is not None and spec_dict.get('extends'):
        els = _vc.nap(src_path, preloaded=spec_dict)
    elif spec_dict.get('extends') and eff_base is not None:
        els = _vc.nap(eff_base / '_inline_.json', preloaded=spec_dict)
    else:
        els = copy.deepcopy(spec_dict.get('elements', []))
    return spec_dict, [e for e in els if isinstance(e, dict)], src_path, eff_base


def _elem_key(e: dict, idx: int) -> str:
    """Stable identifier for an element: its `id` if present, else synthetic `#<idx>`."""
    eid = e.get('id')
    if isinstance(eid, str) and eid:
        return eid
    return f'#{idx}'


def _is_container(e: dict) -> bool:
    t = e.get('t')
    if t in ('frame', 'cloudzone'):
        return True
    if t in _CONTAINER_TYPES and e.get('contains'):
        return True
    if t in ('k8s', 'state', 'c4') and str(e.get('kind', '')).lower() in ('namespace', 'ns', 'composite', 'boundary'):
        return True
    return False


def _is_story_node(e: dict) -> bool:
    t = e.get('t')
    if not isinstance(e, dict) or not e.get('id'):
        return False
    if t in _NON_NODE_TYPES:
        return False
    if _is_container(e):
        return False
    if t in ('note', 'bubble') and e.get('to'):
        return False
    if t in ('text', 'badge'):
        return False
    return True


def _connector_endpoints(e: dict) -> tuple[list[str], list[str]]:
    """Return `(from_ids, to_ids)` referenced by a connector element."""
    t = e.get('t')
    if t in ('arrow', 'pair', 'callout'):
        u = [e['from']] if isinstance(e.get('from'), str) and e['from'] else []
        v = [e['to']] if isinstance(e.get('to'), str) and e['to'] else []
        return u, v
    if t == 'fanout':
        u = [e['from']] if isinstance(e.get('from'), str) and e['from'] else []
        vs = []
        for it in (e.get('to') or []):
            if isinstance(it, str) and it:
                vs.append(it)
            elif isinstance(it, dict) and isinstance(it.get('id'), str) and it['id']:
                vs.append(it['id'])
        return u, vs
    if t == 'fanin':
        us = []
        for it in (e.get('from') or []):
            if isinstance(it, str) and it:
                us.append(it)
            elif isinstance(it, dict) and isinstance(it.get('id'), str) and it['id']:
                us.append(it['id'])
        v = [e['to']] if isinstance(e.get('to'), str) and e['to'] else []
        return us, v
    return [], []


def _parse_step_value(val) -> list[int]:
    """Parse an explicit `step` attribute value (int, digit str, circled char, or list of them)."""
    if val is None or isinstance(val, bool):
        return []
    if isinstance(val, int):
        return [val] if val >= 1 else []
    if isinstance(val, str):
        s = val.strip()
        if s in _CIRCLED_MAP:
            return [_CIRCLED_MAP[s]]
        if s.isdigit() and int(s) >= 1:
            return [int(s)]
        return []
    if isinstance(val, (list, tuple)):
        out: list[int] = []
        for item in val:
            for n in _parse_step_value(item):
                if n not in out:
                    out.append(n)
        return out
    return []


def _detect_label_step(text: str) -> tuple[int | None, str]:
    """Detect a step number in a label string and return `(step_num, cleaned_title)`."""
    if not isinstance(text, str) or not text.strip():
        return None, ''
    raw = text.strip()
    m_c = _CIRCLED_RE.search(raw)
    if m_c:
        num = _CIRCLED_MAP[m_c.group(1)]
        cleaned = _CIRCLED_RE.sub('', raw).strip(' :-–—.\n\t')
        cleaned = re.sub(r'\s+', ' ', cleaned)
        return num, cleaned
    for line in raw.splitlines():
        ls = line.strip()
        if not ls:
            continue
        for rx in (_BRACKET_PREFIX_RE, _WORD_STEP_RE, _DOT_PREFIX_RE):
            m = rx.match(ls)
            if m:
                num = int(m.group(1))
                if 1 <= num <= 20:
                    rest = m.group(2).strip(' :-–—')
                    rest = re.sub(r'\s+', ' ', rest)
                    return num, rest
    return None, ''


def _clean_elem_title(e: dict) -> str:
    """Short human-readable label for an element, stripped of step prefixes/newlines."""
    for fld in ('title', 'label', 'text', 'req', 'pill', 'protocol', 'name', 'sub'):
        val = e.get(fld)
        if isinstance(val, str) and val.strip():
            _, cleaned = _detect_label_step(val)
            txt = cleaned if cleaned else val.strip()
            txt = re.sub(r'\s+', ' ', txt).strip()
            if txt:
                return txt
    t = e.get('t')
    if t in ('fanout', 'fanin'):
        items = e.get('to') if t == 'fanout' else e.get('from')
        if isinstance(items, list):
            branch_labels: list[str] = []
            for it in items:
                if isinstance(it, dict):
                    for fld in ('text', 'label', 'pill', 'protocol'):
                        v = it.get(fld)
                        if isinstance(v, str) and v.strip():
                            _, cleaned = _detect_label_step(v)
                            txt = re.sub(r'\s+', ' ', cleaned or v.strip()).strip()
                            if txt and txt not in branch_labels:
                                branch_labels.append(txt)
                            break
            if branch_labels:
                return ' · '.join(branch_labels[:2])
    eid = e.get('id')
    return str(eid) if eid else ''


def _collect_enclosing_containers(els: list[dict]) -> dict[int, set[int]]:
    """Map each container element index -> set of child element indices (explicit `contains` or geometric)."""
    id_to_idx: dict[str, int] = {}
    for i, e in enumerate(els):
        eid = e.get('id')
        if isinstance(eid, str) and eid and eid not in id_to_idx:
            id_to_idx[eid] = i

    cont_kids: dict[int, set[int]] = {}
    for i, e in enumerate(els):
        if not _is_container(e):
            continue
        kids: set[int] = set()
        if isinstance(e.get('contains'), list):
            for cid in e['contains']:
                if isinstance(cid, str) and cid in id_to_idx:
                    kids.add(id_to_idx[cid])
        # Geometric containment when container has concrete x, y, w, h
        if all(isinstance(e.get(k), (int, float)) for k in ('x', 'y', 'w', 'h')):
            fx0, fy0 = float(e['x']), float(e['y'])
            fx1, fy1 = fx0 + float(e['w']), fy0 + float(e['h'])
            for j, other in enumerate(els):
                if j == i or other.get('t') in _CONNECTOR_TYPES or other.get('t') in ('legend', 'boundary', 'brace'):
                    continue
                if isinstance(other.get('x'), (int, float)) and isinstance(other.get('y'), (int, float)):
                    ox = float(other['x']) + float(other.get('w', 0)) / 2.0
                    oy = float(other['y']) + float(other.get('h', 0)) / 2.0
                    if fx0 <= ox <= fx1 and fy0 <= oy <= fy1:
                        # Avoid mutual containment with a larger outer container
                        if _is_container(other) and all(isinstance(other.get(k), (int, float)) for k in ('w', 'h')):
                            if float(other['w']) * float(other['h']) >= float(e['w']) * float(e['h']):
                                continue
                        kids.add(j)
        cont_kids[i] = kids

    # Transitive closure for nested containers (e.g. VPC -> AZ -> service)
    changed = True
    while changed:
        changed = False
        for cid, kids in cont_kids.items():
            extra: set[int] = set()
            for k in list(kids):
                if k in cont_kids:
                    extra |= cont_kids[k]
            if extra - kids:
                kids |= extra
                changed = True
    return cont_kids


def _summarize_step_title(step_num: int, elem_indices: list[int], els: list[dict], hints: list[str] | None = None) -> str:
    """Build a crisp, non-empty human-readable title for a step."""
    parts: list[str] = []
    seen_low: set[str] = set()
    for h in (hints or []):
        hs = re.sub(r'\s+', ' ', str(h)).strip()
        if hs and hs.lower() not in seen_low:
            seen_low.add(hs.lower())
            parts.append(hs)
    if not parts:
        # Prefer connector labels first (actions), then node titles
        ordered = sorted(elem_indices, key=lambda idx: (0 if els[idx].get('t') in _CONNECTOR_TYPES else 1, idx))
        for idx in ordered:
            t = els[idx].get('t')
            if t in ('legend', 'boundary', 'brace') or _is_container(els[idx]):
                continue
            lbl = _clean_elem_title(els[idx])
            if lbl and lbl.lower() not in seen_low:
                seen_low.add(lbl.lower())
                parts.append(lbl)
                if len(parts) >= 2:
                    break
    if not parts:
        return f'Step {step_num}'
    joined = ' · '.join(parts[:2])
    if len(joined) > 52:
        joined = joined[:51].rstrip() + '…'
    return joined


def _assign_unstepped_elements(
    els: list[dict],
    step_of: dict[int, int],
    active_steps: dict[int, set[int]],
    cont_kids: dict[int, set[int]],
    max_step: int,
) -> None:
    """Propagate step numbers to incident nodes, connectors, enclosing frames, notes, and auxiliaries."""
    id_to_idx: dict[str, int] = {}
    for i, e in enumerate(els):
        eid = e.get('id')
        if isinstance(eid, str) and eid and eid not in id_to_idx:
            id_to_idx[eid] = i

    # 1. Endpoints of stepped connectors inherit the earliest step of their incident stepped connectors
    for i, e in enumerate(els):
        if i not in step_of or e.get('t') not in _CONNECTOR_TYPES:
            continue
        s = step_of[i]
        us, vs = _connector_endpoints(e)
        for nid in us + vs:
            ni = id_to_idx.get(nid)
            if ni is not None and ni not in step_of:
                step_of[ni] = s
                active_steps[ni].add(s)

    # 2. Propagate across unstepped connectors to reach unstepped neighbor nodes (iterative BFS-like relaxation)
    changed = True
    while changed:
        changed = False
        for i, e in enumerate(els):
            if e.get('t') not in _CONNECTOR_TYPES:
                continue
            us, vs = _connector_endpoints(e)
            u_steps = [step_of[id_to_idx[u]] for u in us if u in id_to_idx and id_to_idx[u] in step_of]
            v_steps = [step_of[id_to_idx[v]] for v in vs if v in id_to_idx and id_to_idx[v] in step_of]
            if u_steps:
                # Downstream unstepped target nodes appear alongside their upstream source (or capped at max_step)
                s_u = min(u_steps)
                for v in vs:
                    vi = id_to_idx.get(v)
                    if vi is not None and vi not in step_of:
                        step_of[vi] = s_u
                        active_steps[vi].add(s_u)
                        changed = True
            if v_steps:
                s_v = min(v_steps)
                for u in us:
                    ui = id_to_idx.get(u)
                    if ui is not None and ui not in step_of:
                        step_of[ui] = s_v
                        active_steps[ui].add(s_v)
                        changed = True

    # 3. Notes & bubbles pointing to a target element appear in the same step as their target
    for i, e in enumerate(els):
        if i in step_of:
            continue
        if e.get('t') in ('note', 'bubble') and isinstance(e.get('to'), str):
            ti = id_to_idx.get(e['to'])
            if ti is not None and ti in step_of:
                step_of[i] = step_of[ti]
                active_steps[i].add(step_of[ti])

    # 4. Unstepped connectors appear as soon as ALL their known endpoints are visible (max of endpoint steps)
    for i, e in enumerate(els):
        if i in step_of or e.get('t') not in _CONNECTOR_TYPES:
            continue
        us, vs = _connector_endpoints(e)
        ep_steps = [step_of[id_to_idx[nid]] for nid in (us + vs) if nid in id_to_idx and id_to_idx[nid] in step_of]
        s_conn = max(ep_steps) if ep_steps else 1
        step_of[i] = s_conn
        active_steps[i].add(s_conn)

    # 5. Boundaries (`between: [a, b]`) and braces (`targets`/`target`/`for`)
    for i, e in enumerate(els):
        if i in step_of:
            continue
        t = e.get('t')
        if t == 'boundary' and isinstance(e.get('between'), list):
            bs = [step_of[id_to_idx[b]] for b in e['between'] if isinstance(b, str) and b in id_to_idx and id_to_idx[b] in step_of]
            s_b = max(bs) if bs else 1
            step_of[i] = s_b
            active_steps[i].add(s_b)
        elif t == 'brace':
            tgts = e.get('targets') or e.get('target') or e.get('for')
            tlist = tgts if isinstance(tgts, list) else ([tgts] if isinstance(tgts, str) else [])
            ts = [step_of[id_to_idx[x]] for x in tlist if isinstance(x, str) and x in id_to_idx and id_to_idx[x] in step_of]
            s_br = max(ts) if ts else 1
            step_of[i] = s_br
            active_steps[i].add(s_br)

    # 6. Enclosing containers (frames, cloudzones, k8s namespaces, composite states) appear with their FIRST visible child
    for cid, kids in cont_kids.items():
        if cid in step_of:
            continue
        child_steps = [step_of[k] for k in kids if k in step_of]
        step_of[cid] = min(child_steps) if child_steps else 1

    # 7. Any remaining unstepped elements (e.g. legend, standalone text header, isolated node) appear at step 1
    for i in range(len(els)):
        if i not in step_of:
            step_of[i] = 1


def _plans_from_step_map(
    els: list[dict],
    step_of: dict[int, int],
    active_steps: dict[int, set[int]],
    step_title_hints: dict[int, list[str]],
    source: str,
) -> list[StepPlan]:
    """Convert raw element->step mappings into normalized 1..K cumulative `StepPlan` objects."""
    raw_steps = sorted(set(step_of.values()) | {s for ss in active_steps.values() for s in ss})
    if not raw_steps:
        raw_steps = [1]
    remap = {old_s: new_s for new_s, old_s in enumerate(raw_steps, 1)}

    norm_first = {i: remap[s] for i, s in step_of.items()}
    norm_active: dict[int, set[int]] = defaultdict(set)
    for i, ss in active_steps.items():
        for s in ss:
            if s in remap:
                norm_active[i].add(remap[s])
    for i, s in norm_first.items():
        norm_active[i].add(s)

    norm_hints: dict[int, list[str]] = defaultdict(list)
    for old_s, hlist in step_title_hints.items():
        if old_s in remap:
            norm_hints[remap[old_s]].extend(hlist)

    plans: list[StepPlan] = []
    n_steps = len(raw_steps)
    for s in range(1, n_steps + 1):
        show_idx = [i for i in range(len(els)) if norm_first.get(i, 1) <= s]
        hi_idx = [
            i for i in show_idx
            if s in norm_active.get(i, set()) and els[i].get('t') != 'legend' and not _is_container(els[i])
        ]
        if not hi_idx:
            hi_idx = [i for i in show_idx if norm_first.get(i, 1) == s]
        title = _summarize_step_title(s, hi_idx or show_idx, els, norm_hints.get(s))
        plans.append(StepPlan(
            step=s,
            title=title,
            show=[_elem_key(els[i], i) for i in show_idx],
            highlight=[_elem_key(els[i], i) for i in hi_idx],
            dim=[],
            source=source,
            show_indices=show_idx,
            highlight_indices=hi_idx,
            dim_indices=[],
        ))
    return plans


# ───────────────────────── Feature A.1: Step Detection ─────────────────────────
def _extract_explicit_steps_array(spec_dict: dict, els: list[dict], cont_kids: dict[int, set[int]]) -> list[StepPlan]:
    """Priority 1: Top-level `"steps": [{"title": ..., "show": [...], "highlight": [...], "dim": [...]}]`."""
    raw_steps = spec_dict.get('steps')
    if not isinstance(raw_steps, list) or not raw_steps:
        return []

    id_to_idx: dict[str, int] = {}
    for i, e in enumerate(els):
        eid = e.get('id')
        if isinstance(eid, str) and eid and eid not in id_to_idx:
            id_to_idx[eid] = i

    # Detect whether the author explicitly referenced any connector id across all step entries
    all_mentioned_ids: set[str] = set()
    for entry in raw_steps:
        if isinstance(entry, dict):
            for k in ('show', 'highlight', 'dim', 'hide'):
                vals = entry.get(k)
                if isinstance(vals, list):
                    all_mentioned_ids.update(str(v) for v in vals if isinstance(v, str))

    def _resolve_id_list(ids) -> list[int]:
        out: list[int] = []
        if not isinstance(ids, list):
            return out
        for rid in ids:
            if isinstance(rid, int) and 0 <= rid < len(els):
                if rid not in out:
                    out.append(rid)
            elif isinstance(rid, str):
                idx = id_to_idx.get(rid)
                if idx is None and rid.startswith('#') and rid[1:].isdigit():
                    cand = int(rid[1:])
                    if 0 <= cand < len(els):
                        idx = cand
                if idx is not None and idx not in out:
                    out.append(idx)
        return out

    cum_show: list[int] = []
    plans: list[StepPlan] = []
    for step_i, entry in enumerate(raw_steps, 1):
        if not isinstance(entry, dict):
            continue
        is_cum = entry.get('cumulative', True) and not entry.get('replace', False)
        step_show_raw = _resolve_id_list(entry.get('show', []))
        step_hi_raw = _resolve_id_list(entry.get('highlight', []))
        step_dim_raw = _resolve_id_list(entry.get('dim', []))
        step_hide_raw = set(_resolve_id_list(entry.get('hide', [])))

        prev_set = set(cum_show)
        if is_cum:
            cur_show = [i for i in cum_show if i not in step_hide_raw]
            for i in step_show_raw + step_hi_raw + step_dim_raw:
                if i not in cur_show and i not in step_hide_raw:
                    cur_show.append(i)
        else:
            cur_show = []
            for i in step_show_raw + step_hi_raw + step_dim_raw:
                if i not in cur_show and i not in step_hide_raw:
                    cur_show.append(i)
        cum_show = list(cur_show)
        cur_set = set(cur_show)

        # Auto-include unmentioned connectors whose endpoints are all currently visible
        auto_added: list[int] = []
        for idx, e in enumerate(els):
            if idx in cur_set or idx in step_hide_raw:
                continue
            eid = e.get('id')
            if isinstance(eid, str) and eid in all_mentioned_ids:
                continue
            t = e.get('t')
            if t in _CONNECTOR_TYPES:
                us, vs = _connector_endpoints(e)
                ep_idxs = [id_to_idx[x] for x in (us + vs) if x in id_to_idx]
                if ep_idxs and all(ep in cur_set for ep in ep_idxs):
                    cur_show.append(idx)
                    cur_set.add(idx)
                    if idx not in prev_set:
                        auto_added.append(idx)
            elif t in ('note', 'bubble') and isinstance(e.get('to'), str):
                ti = id_to_idx.get(e['to'])
                if ti is not None and ti in cur_set:
                    cur_show.append(idx)
                    cur_set.add(idx)
                    if idx not in prev_set:
                        auto_added.append(idx)

        # Auto-include unmentioned enclosing containers wrapping any visible child
        for cid, kids in cont_kids.items():
            if cid in cur_set or cid in step_hide_raw:
                continue
            ceid = els[cid].get('id')
            if isinstance(ceid, str) and ceid in all_mentioned_ids:
                continue
            if any(k in cur_set for k in kids):
                cur_show.append(cid)
                cur_set.add(cid)

        # Sort show_indices in original spec order for deterministic rendering
        cur_show = sorted(cur_set)
        if 'highlight' in entry and entry.get('highlight') is not None:
            hi_idx = step_hi_raw
        else:
            hi_idx = [i for i in cur_show if i not in prev_set and not _is_container(els[i])]
            if not hi_idx:
                hi_idx = list(step_show_raw) + auto_added

        title = str(entry.get('title') or '').strip()
        if not title:
            title = _summarize_step_title(step_i, hi_idx or cur_show, els)
        notes = str(entry.get('notes') or '').strip()

        plans.append(StepPlan(
            step=step_i,
            title=title,
            show=[_elem_key(els[i], i) for i in cur_show],
            highlight=[_elem_key(els[i], i) for i in hi_idx],
            dim=[_elem_key(els[i], i) for i in step_dim_raw],
            source='explicit-steps',
            show_indices=cur_show,
            highlight_indices=hi_idx,
            dim_indices=step_dim_raw,
            notes=notes,
        ))
    return plans


def _extract_per_element_steps(els: list[dict], cont_kids: dict[int, set[int]]) -> list[StepPlan]:
    """Priority 2: Per-item `"step": N` or `"step": [1, 2]` on any element or arrow (excluding `sequence.step`)."""
    step_of: dict[int, int] = {}
    active_steps: dict[int, set[int]] = defaultdict(set)
    hints: dict[int, list[str]] = defaultdict(list)

    for i, e in enumerate(els):
        t = e.get('t')
        if t == 'sequence':
            # `sequence.step` is vertical row spacing in px, not a storytelling step number
            continue
        parsed: list[int] = []
        if 'step' in e and e['step'] is not None:
            parsed.extend(_parse_step_value(e['step']))
        if t == 'pair':
            for pk in ('reqStep', 'resStep'):
                if e.get(pk) is not None:
                    parsed.extend(_parse_step_value(e[pk]))
        if parsed:
            step_of[i] = min(parsed)
            for s in parsed:
                active_steps[i].add(s)
                lbl = _clean_elem_title(e)
                if lbl:
                    hints[s].append(lbl)

    if not step_of:
        return []

    max_step = max(max(step_of.values()), max((max(ss) for ss in active_steps.values() if ss), default=1))
    _assign_unstepped_elements(els, step_of, active_steps, cont_kids, max_step)
    return _plans_from_step_map(els, step_of, active_steps, hints, source='element-step')


def _extract_numbered_label_steps(els: list[dict], cont_kids: dict[int, set[int]]) -> list[StepPlan]:
    """Priority 3: Circled numbers `① ② ③` or `[1]` / `(1)` / `1.` prefixes in labels."""
    step_of: dict[int, int] = {}
    active_steps: dict[int, set[int]] = defaultdict(set)
    hints: dict[int, list[str]] = defaultdict(list)

    label_fields = ('label', 'text', 'title', 'sub', 'req', 'res', 'pill', 'protocol', 'edgeBadge')
    for i, e in enumerate(els):
        t = e.get('t')
        if t in ('legend', 'badge'):
            continue
        found_steps: list[int] = []
        found_titles: list[str] = []
        for fld in label_fields:
            val = e.get(fld)
            if isinstance(val, str):
                num, cleaned = _detect_label_step(val)
                if num is not None:
                    found_steps.append(num)
                    if cleaned:
                        found_titles.append(cleaned)
            elif fld == 'edgeBadge' and isinstance(val, int) and val >= 1:
                found_steps.append(val)
        # Also inspect fanout/fanin branch labels
        if t in ('fanout', 'fanin'):
            items = e.get('to') if t == 'fanout' else e.get('from')
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict):
                        for fld in ('label', 'text', 'pill', 'protocol'):
                            val = it.get(fld)
                            if isinstance(val, str):
                                num, cleaned = _detect_label_step(val)
                                if num is not None:
                                    found_steps.append(num)
                                    if cleaned:
                                        found_titles.append(cleaned)
        if found_steps:
            step_of[i] = min(found_steps)
            for s in found_steps:
                active_steps[i].add(s)
            primary_hint = found_titles[0] if found_titles else _clean_elem_title(e)
            if primary_hint:
                hints[step_of[i]].append(primary_hint)

    distinct_steps = set(step_of.values()) | {s for ss in active_steps.values() for s in ss}
    if not distinct_steps:
        return []
    # Require >= 2 distinct detected step numbers when there are multiple diagram elements
    # so a single incidental `[1]` footnote doesn't collapse an entire multi-node architecture.
    if len(distinct_steps) < 2 and sum(1 for e in els if _is_story_node(e)) > 1:
        return []

    max_step = max(distinct_steps)
    _assign_unstepped_elements(els, step_of, active_steps, cont_kids, max_step)
    return _plans_from_step_map(els, step_of, active_steps, hints, source='numbered')


def _extract_topological_waves(els: list[dict], cont_kids: dict[int, set[int]], *, max_waves: int = 8) -> list[StepPlan]:
    """Priority 4: Fallback BFS / longest-path topological layers from source nodes."""
    node_indices = [i for i, e in enumerate(els) if _is_story_node(e)]
    id_to_idx = {els[i]['id']: i for i in node_indices}
    node_ids = [els[i]['id'] for i in node_indices]
    order_idx = {nid: k for k, nid in enumerate(node_ids)}

    if not node_ids:
        # Non-graph diagram (e.g. sequence, timeline, standalone shapes without ids):
        # group drawable elements into up to `max_waves` sequential waves, or 1 step if single item.
        if not els:
            return [StepPlan(step=1, title='Step 1', show=[], highlight=[], source='topological')]
        n_el = len(els)
        waves = min(max_waves, n_el)
        step_of = {i: (i * waves) // n_el + 1 for i in range(n_el)}
        active = {i: {step_of[i]} for i in range(n_el)}
        return _plans_from_step_map(els, step_of, active, {}, source='topological')

    edge_pairs: list[tuple[str, str]] = []
    for e in els:
        if e.get('t') not in _CONNECTOR_TYPES:
            continue
        us, vs = _connector_endpoints(e)
        for u in us:
            for v in vs:
                if u != v and u in id_to_idx and v in id_to_idx:
                    edge_pairs.append((u, v))

    step_of: dict[int, int] = {}
    active_steps: dict[int, set[int]] = defaultdict(set)

    if edge_pairs:
        dag_edges, _back = VAUTO._break_cycles_dfs(node_ids, edge_pairs)
        out_adj: dict[str, list[str]] = defaultdict(list)
        indeg: dict[str, int] = {n: 0 for n in node_ids}
        for u, v in dag_edges:
            out_adj[u].append(v)
            indeg[v] += 1

        # Kahn topological order -> longest-path wave index from source roots
        ready = sorted([n for n in node_ids if indeg[n] == 0], key=lambda x: order_idx[x])
        q = deque(ready)
        topo: list[str] = []
        while q:
            u = q.popleft()
            topo.append(u)
            nxt = []
            for v in out_adj[u]:
                indeg[v] -= 1
                if indeg[v] == 0:
                    nxt.append(v)
            if nxt:
                nxt.sort(key=lambda x: order_idx[x])
                q.extend(nxt)
        if len(topo) < len(node_ids):
            topo.extend(n for n in node_ids if n not in set(topo))

        wave: dict[str, int] = {n: 0 for n in node_ids}
        for u in topo:
            for v in out_adj[u]:
                if wave[v] < wave[u] + 1:
                    wave[v] = wave[u] + 1

        max_w = max(wave.values(), default=0)
        num_waves = max_w + 1
        for nid, w in wave.items():
            capped_w = (w * max_waves) // num_waves if num_waves > max_waves else w
            idx = id_to_idx[nid]
            step_of[idx] = capped_w + 1
            active_steps[idx].add(capped_w + 1)
    else:
        # Graph nodes exist but no edges: step through nodes in reading order (capped at max_waves)
        n_nodes = len(node_indices)
        waves = min(max_waves, n_nodes)
        for k, idx in enumerate(node_indices):
            s = (k * waves) // n_nodes + 1
            step_of[idx] = s
            active_steps[idx].add(s)

    max_step = max(step_of.values(), default=1)
    _assign_unstepped_elements(els, step_of, active_steps, cont_kids, max_step)
    return _plans_from_step_map(els, step_of, active_steps, {}, source='topological')


def extract_steps(spec, *, base_dir=None, max_waves: int = 8) -> list[StepPlan]:
    """Detect progressive storytelling steps from a VE spec.

    Priority order:
      1. Explicit top-level `"steps"` array
      2. Explicit per-element `"step"` (int >= 1 or list[int])
      3. Circled numbers (`① ② ③`) or `[1]`/`(1)`/`1.` label prefixes
      4. Fallback topological waves from source nodes (capped at `max_waves`, default 8)
    """
    spec_dict, els, _src, _base = _load_spec_and_elements(spec, base_dir=base_dir)
    cont_kids = _collect_enclosing_containers(els)

    if isinstance(spec_dict.get('steps'), list) and spec_dict['steps']:
        plans = _extract_explicit_steps_array(spec_dict, els, cont_kids)
        if plans:
            return plans

    plans = _extract_per_element_steps(els, cont_kids)
    if plans:
        return plans

    plans = _extract_numbered_label_steps(els, cont_kids)
    if plans:
        return plans

    return _extract_topological_waves(els, cont_kids, max_waves=max(1, int(max_waves)))


# ───────────────────────── Feature A.2: Cumulative Step Spec Generation ─────────────────────────
def _sanitize_element_for_schema(e: dict, *, keep_story_refs: bool = False) -> dict:
    """Strip non-schema storytelling keys (like `step` on non-arrow elements or list-valued `step`)."""
    out = copy.deepcopy(e)
    out.pop('_story_idx', None)
    if not keep_story_refs:
        out.pop('_story_to', None)
        out.pop('_story_targets', None)
    t = out.get('t')
    if 'step' in out and t != 'sequence':
        if t not in _ARROW_STEP_SCHEMA_TYPES or isinstance(out['step'], (list, tuple)):
            out.pop('step', None)
    # Recurse into container element lists (`group`, `row`, `col`)
    if t in ('group', 'row', 'col') and isinstance(out.get('elements'), list):
        out['elements'] = [
            _sanitize_element_for_schema(c, keep_story_refs=keep_story_refs) if isinstance(c, dict) else c
            for c in out['elements']
        ]
    return out


def _dim_element(e: dict, *, is_future: bool = False) -> dict:
    """Return a muted/low-emphasis copy of an element (schema-valid & dark/light contrast-safe)."""
    out = copy.deepcopy(e)
    t = out.get('t')
    op = 35 if is_future else 55
    out['opacity'] = min(int(out.get('opacity', 100)), op)
    out['color'] = 'muted'

    for ck in ('textColor', 'labelColor', 'titleColor', 'subColor',
               'stepColor', 'pillColor', 'edgeColor', 'numColor', 'reqColor', 'resColor'):
        if out.get(ck) is not None:
            out[ck] = 'muted'

    if out.get('fill') and out['fill'] != 'code':
        out['fill'] = 'soft'
    if out.get('pillFill'):
        out['pillFill'] = 'soft'

    if t in ('arrow', 'fanout', 'fanin', 'line', 'callout'):
        out['dashed'] = True
    elif t == 'pair':
        out['dashed'] = True
        out['reqDashed'] = True
        out['resDashed'] = True

    if t in ('fanout', 'fanin'):
        for lk in ('to', 'from'):
            if isinstance(out.get(lk), list):
                new_list = []
                for it in out[lk]:
                    if isinstance(it, dict):
                        ni = dict(it)
                        for ck in ('color', 'pillColor', 'stepColor', 'labelColor'):
                            if ni.get(ck) is not None:
                                ni[ck] = 'muted'
                        if ni.get('pillFill'):
                            ni['pillFill'] = 'soft'
                        new_list.append(ni)
                    else:
                        new_list.append(it)
                out[lk] = new_list

    if t == 'queue' and isinstance(out.get('items'), list):
        new_items = []
        for it in out['items']:
            if isinstance(it, dict):
                ni = dict(it)
                if ni.get('color') is not None:
                    ni['color'] = 'muted'
                if ni.get('fill') is not None:
                    ni['fill'] = 'soft'
                new_items.append(ni)
            else:
                new_items.append(it)
        out['items'] = new_items

    for tk in ('tag', 'tags'):
        tv = out.get(tk)
        if isinstance(tv, dict):
            nt = dict(tv)
            if nt.get('color') is not None:
                nt['color'] = 'muted'
            if nt.get('fill') is not None:
                nt['fill'] = 'soft'
            out[tk] = nt
        elif isinstance(tv, list):
            new_tags = []
            for it in tv:
                if isinstance(it, dict):
                    nt = dict(it)
                    nt['color'] = 'muted'
                    if nt.get('fill') is not None:
                        nt['fill'] = 'soft'
                    new_tags.append(nt)
                else:
                    new_tags.append({'text': str(it), 'color': 'muted', 'fill': 'soft'})
            out[tk] = new_tags

    if t in ('cells', 'grid', 'table') and isinstance(out.get('marks'), dict):
        new_marks = {}
        for mk, mv in out['marks'].items():
            if isinstance(mv, dict):
                nm = dict(mv)
                if nm.get('color') is not None:
                    nm['color'] = 'muted'
                if nm.get('textColor') is not None:
                    nm['textColor'] = 'muted'
                if nm.get('fill') is not None:
                    nm['fill'] = 'soft'
                new_marks[mk] = nm
            else:
                new_marks[mk] = mv
        out['marks'] = new_marks

    if t in ('group', 'row', 'col') and isinstance(out.get('elements'), list):
        out['elements'] = [
            _dim_element(c, is_future=is_future) if isinstance(c, dict) else c
            for c in out['elements']
        ]
    return out


def _highlight_element(e: dict) -> dict:
    """Subtly emphasize an active step element without breaking accent-count or schema rules."""
    out = copy.deepcopy(e)
    t = out.get('t')
    if t in ('arrow', 'pair', 'fanout', 'fanin'):
        cur_w = out.get('weight', 2)
        if isinstance(cur_w, (int, float)) and cur_w < 2.6:
            out['weight'] = round(max(float(cur_w) + 0.5, 2.5), 2)
    elif t in ('box', 'ellipse', 'diamond', 'service', 'node', 'window', 'db', 'cache', 'queue', 'gateway', 'lb'):
        cur_w = out.get('weight', 2)
        if isinstance(cur_w, (int, float)) and cur_w < 2.6:
            out['weight'] = round(max(float(cur_w) + 0.5, 2.5), 2)
    return out


def _freeze_layout_once(els: list[dict], active_ctx: RenderContext) -> list[dict]:
    """Resolve DAG auto-layout and relative/auto-fit layout ONCE upfront so all steps share frozen geometry."""
    tagged: list[dict] = []
    for idx, e in enumerate(els):
        clean = _sanitize_element_for_schema(e)
        clean['_story_idx'] = idx
        if e.get('t') == 'bubble' and isinstance(e.get('to'), str) and e['to']:
            clean['_story_to'] = e['to']
        elif e.get('t') == 'brace':
            raw_tgts = e.get('targets') or e.get('target') or e.get('for')
            if isinstance(raw_tgts, list):
                clean['_story_targets'] = [x for x in raw_tgts if isinstance(x, str) and x]
            elif isinstance(raw_tgts, str) and raw_tgts:
                clean['_story_targets'] = [raw_tgts]
        tagged.append(clean)

    tok = _vc._ACTIVE_CTX.set(active_ctx)
    bung_tok = _vc._IN_BUNG.set(True)
    try:
        lcfg = VAUTO.parse_layout_config(
            active_ctx.layout,
            layout_gap=active_ctx.layout_gap,
            layout_rank_gap=active_ctx.layout_rank_gap,
            layout_align=active_ctx.layout_align,
            chet=_vc.chet,
        )
        if lcfg is not None:
            tagged = VAUTO.apply_dag_layout(tagged, lcfg, _vc.bung, _vc.SHAPES, _vc.chet)
        tagged = VLAY.resolve_layout(tagged, _vc.bung, _vc.SHAPES, _vc.chet)
    finally:
        _vc._IN_BUNG.reset(bung_tok)
        _vc._ACTIVE_CTX.reset(tok)
    return tagged


def _measure_compiled_bounds(resolved_els: list[dict], active_ctx: RenderContext) -> tuple[float, float, float, float]:
    """Compute full visual bounding box `(x0, y0, x1, y1)` of the compiled diagram using pure Python."""
    clean_els = [_sanitize_element_for_schema(e) for e in resolved_els]
    freeze_ctx = active_ctx.copy(layout=None)
    sk, raw, _hinh, _arrows, _goc = _vc.dung(clean_els, ctx=freeze_ctx)
    conv = _vl._synth_conv(sk, raw)
    xs: list[float] = []
    ys: list[float] = []
    for e in conv:
        if e.get('isDeleted'):
            continue
        pts = e.get('points')
        if pts:
            ex, ey = float(e.get('x', 0)), float(e.get('y', 0))
            for p in pts:
                xs.append(ex + float(p[0]))
                ys.append(ey + float(p[1]))
        else:
            ex, ey = float(e.get('x', 0)), float(e.get('y', 0))
            ew, eh = float(e.get('width', 0)), float(e.get('height', 0))
            xs.extend((ex, ex + ew))
            ys.extend((ey, ey + eh))
    if not xs or not ys:
        return (0.0, 0.0, 200.0, 120.0)
    return (min(xs), min(ys), max(xs), max(ys))


def _filter_dangling_connectors(step_els: list[dict]) -> list[dict]:
    """Drop/trim any connectors or note pointers whose referenced IDs are absent from `step_els`."""
    present_ids: set[str] = set()
    VS._collect_declared_ids(step_els, present_ids)
    # Also include `arrow` ids themselves so notes pointing to arrows stay valid
    for e in step_els:
        eid = e.get('id')
        if isinstance(eid, str) and eid:
            present_ids.add(eid)

    out: list[dict] = []
    for e in step_els:
        t = e.get('t')
        if t in ('arrow', 'pair', 'callout'):
            if 'points' in e:
                out.append(e)
                continue
            u, v = e.get('from'), e.get('to')
            if isinstance(u, str) and isinstance(v, str) and u in present_ids and v in present_ids:
                out.append(e)
        elif t == 'fanout':
            u = e.get('from')
            if not (isinstance(u, str) and u in present_ids):
                continue
            kept_to = [
                it for it in (e.get('to') or [])
                if (isinstance(it, str) and it in present_ids)
                or (isinstance(it, dict) and isinstance(it.get('id'), str) and it['id'] in present_ids)
            ]
            if kept_to:
                ne = copy.deepcopy(e)
                ne['to'] = kept_to
                out.append(ne)
        elif t == 'fanin':
            v = e.get('to')
            if not (isinstance(v, str) and v in present_ids):
                continue
            kept_from = [
                it for it in (e.get('from') or [])
                if (isinstance(it, str) and it in present_ids)
                or (isinstance(it, dict) and isinstance(it.get('id'), str) and it['id'] in present_ids)
            ]
            if kept_from:
                ne = copy.deepcopy(e)
                ne['from'] = kept_from
                out.append(ne)
        elif t == 'note' and isinstance(e.get('to'), str):
            if e['to'] in present_ids:
                out.append(e)
            else:
                ne = copy.deepcopy(e)
                ne.pop('to', None)
                out.append(ne)
        elif t == 'bubble':
            to_ref = e.get('to') if isinstance(e.get('to'), str) else (
                e.get('_story_to') if isinstance(e.get('_story_to'), str) else None
            )
            if to_ref is None or to_ref in present_ids:
                ne = copy.deepcopy(e)
                ne.pop('_story_to', None)
                out.append(ne)
        elif t == 'brace':
            tgt_key = next((k for k in ('targets', 'target', 'for') if e.get(k)), None)
            if tgt_key is not None:
                raw_tgts = e[tgt_key]
                if isinstance(raw_tgts, list):
                    kept = [tid for tid in raw_tgts if isinstance(tid, str) and tid in present_ids]
                    if kept:
                        ne = copy.deepcopy(e)
                        ne[tgt_key] = kept
                        ne.pop('_story_targets', None)
                        out.append(ne)
                elif isinstance(raw_tgts, str):
                    if raw_tgts in present_ids:
                        ne = copy.deepcopy(e)
                        ne.pop('_story_targets', None)
                        out.append(ne)
            elif isinstance(e.get('_story_targets'), list) and e['_story_targets']:
                if any(tid in present_ids for tid in e['_story_targets']):
                    ne = copy.deepcopy(e)
                    ne.pop('_story_targets', None)
                    out.append(ne)
            else:
                ne = copy.deepcopy(e)
                ne.pop('_story_targets', None)
                out.append(ne)
        else:
            out.append(e)
    return out


def _unique_id(base_id: str, taken: set[str]) -> str:
    cand = base_id
    k = 2
    while cand in taken:
        cand = f'{base_id}_{k}'
        k += 1
    taken.add(cand)
    return cand


def build_step_specs(
    spec,
    *,
    dim_future: bool = False,
    highlight_current: bool = True,
    show_header: bool = True,
    ctx: RenderContext | None = None,
    base_dir=None,
    steps: list[StepPlan] | None = None,
    max_waves: int = 8,
) -> list[StepSpec]:
    """Generate cumulative, schema-valid step specs with identical locked canvas bounds.

    - Resolves `extends`, `layout` (`dag-lr` / `dag-tb`), relative positioning, and auto-fit
      `contains` frames ONCE upfront so positions NEVER jump across slides.
    - When `dim_future=True`, future elements render in muted low-emphasis style with dashed
      connectors so the full silhouette remains visible.
    - When `dim_future=False`, future elements are omitted while an invisible `ghost` canvas
      bounds box locks every slide to the exact outer envelope of the complete diagram.
    """
    spec_dict, els, _src, eff_base = _load_spec_and_elements(spec, base_dir=base_dir)
    active_ctx = ctx.copy() if ctx is not None else RenderContext.from_spec(spec_dict, base_dir=eff_base)

    plans = list(steps) if steps is not None else extract_steps(
        {'elements': els, **{k: v for k, v in spec_dict.items() if k not in ('elements', 'extends')}},
        base_dir=eff_base,
        max_waves=max_waves,
    )
    if not plans:
        plans = [StepPlan(step=1, title='Step 1', show=[_elem_key(e, i) for i, e in enumerate(els)],
                          highlight=[], source='auto', show_indices=list(range(len(els))))]

    # Resolve layout ONCE on the full diagram so all element coordinates are permanently frozen
    resolved_tagged = _freeze_layout_once(els, active_ctx)
    if active_ctx.color_mode == 'role':         # a hue follows from the whole figure, not from the part a slide shows
        resolved_tagged = _vc._apply_role_colors(resolved_tagged, hatch=active_ctx.surface == 'hatch')
    min_x, min_y, max_x, max_y = _measure_compiled_bounds(resolved_tagged, active_ctx)

    # Margin around full visual envelope so Excalidraw's real text/roughness bounds always stay inside
    margin = 10.0
    bx0 = round(min_x - margin, 2)
    by0 = round(min_y - margin, 2)
    bx1 = round(max_x + margin, 2)
    by1 = round(max_y + margin, 2)

    total = len(plans)
    subtitles: list[str] = []
    for p in plans:
        clean_t = re.sub(r'\s+', ' ', str(p.title or '')).strip()
        if not clean_t or clean_t.lower() == f'step {p.step}':
            sub = f'Step {p.step} / {total}'
        else:
            if len(clean_t) > 48:
                clean_t = clean_t[:47].rstrip() + '…'
            sub = f'Step {p.step} / {total} — {clean_t}'
        subtitles.append(sub)

    header_sz = 16
    if show_header:
        header_x = round(bx0 + 4.0, 2)
        header_y = round(by0 - 36.0, 2)
        max_hdr_w = max((_vc.rong_chu(s, header_sz) * 1.18 for s in subtitles), default=0.0)
        lock_x0 = bx0
        lock_y0 = round(header_y - 6.0, 2)
        lock_x1 = round(max(bx1, header_x + max_hdr_w + 16.0), 2)
        lock_y1 = by1
    else:
        header_x, header_y = bx0, by0
        lock_x0, lock_y0, lock_x1, lock_y1 = bx0, by0, bx1, by1

    locked_bounds = (lock_x0, lock_y0, lock_x1, lock_y1)
    lock_w = max(round(lock_x1 - lock_x0, 2), 16.0)
    lock_h = max(round(lock_y1 - lock_y0, 2), 16.0)

    # Base top-level metadata: keep only schema-valid keys and strip resolved layout/extends/story keys
    _DROP_TOP_KEYS = frozenset({
        'elements', 'extends', 'remove', 'dimBase',
        'layout', 'layoutGap', 'layoutRankGap', 'layoutAlign',
        'steps', 'animate',
    })
    base_meta = {
        k: copy.deepcopy(v)
        for k, v in spec_dict.items()
        if k in VS.SPEC_TOP_KEYS and k not in _DROP_TOP_KEYS
    }
    base_title = str(spec_dict.get('title') or '').strip()

    all_taken_ids: set[str] = set()
    VS._collect_declared_ids([_sanitize_element_for_schema(e) for e in resolved_tagged], all_taken_ids)
    bounds_id = _unique_id('_ve_story_bounds', set(all_taken_ids))
    header_id = _unique_id('_ve_story_header', set(all_taken_ids) | {bounds_id})

    bounds_el = {
        't': 'box',
        'id': bounds_id,
        'x': lock_x0,
        'y': lock_y0,
        'w': lock_w,
        'h': lock_h,
        'ghost': True,
        'under': True,
        'rough': 0,
        'sharp': True,
        'opacity': 0,
    }

    # Build fast lookup if a caller supplied custom StepPlans without `show_indices`
    key_to_orig_idx: dict[str, int] = {}
    for orig_i, e in enumerate(els):
        key_to_orig_idx[_elem_key(e, orig_i)] = orig_i
        if isinstance(e.get('id'), str) and e['id']:
            key_to_orig_idx[e['id']] = orig_i

    def _indices_for(idx_list: list[int], key_list: list[str]) -> set[int]:
        if idx_list:
            return set(idx_list)
        return {key_to_orig_idx[k] for k in key_list if k in key_to_orig_idx}

    out_specs: list[StepSpec] = []
    for p, subtitle in zip(plans, subtitles):
        show_set = _indices_for(p.show_indices, p.show)
        hi_set = _indices_for(p.highlight_indices, p.highlight)
        dim_set = _indices_for(p.dim_indices, p.dim)

        body_els: list[dict] = []
        keep_refs = not dim_future
        for elem in resolved_tagged:
            orig_i = elem.get('_story_idx', -1)
            clean = _sanitize_element_for_schema(elem, keep_story_refs=keep_refs)
            if orig_i in show_set:
                if orig_i in dim_set:
                    body_els.append(_dim_element(clean, is_future=False))
                elif highlight_current and orig_i in hi_set:
                    body_els.append(_highlight_element(clean))
                else:
                    body_els.append(clean)
            elif dim_future:
                body_els.append(_dim_element(clean, is_future=True))

        if not dim_future:
            body_els = _filter_dangling_connectors(body_els)
            for item in body_els:
                item.pop('_story_to', None)
                item.pop('_story_targets', None)

        step_els: list[dict] = [copy.deepcopy(bounds_el)]
        if show_header:
            step_els.append({
                't': 'text',
                'id': header_id,
                'x': header_x,
                'y': header_y,
                'text': subtitle,
                'size': header_sz,
                'color': 'muted',
                'align': 'left',
            })
        step_els.extend(body_els)

        step_spec_dict = copy.deepcopy(base_meta)
        step_spec_dict['title'] = f'{base_title} — {subtitle}' if base_title else subtitle
        step_spec_dict['elements'] = step_els

        out_specs.append(StepSpec(
            step=p.step,
            total=total,
            title=p.title,
            subtitle=subtitle,
            spec=step_spec_dict,
            plan=p,
            bounds=locked_bounds,
            notes=p.notes,
        ))
    return out_specs


# ───────────────────────── Feature B: Pure-CSS Animated SVG ─────────────────────────
def _local_tag(el: ET.Element) -> str:
    return el.tag.rsplit('}', 1)[-1]


def _split_classes(el: ET.Element) -> list[str]:
    return [c for c in (el.attrib.get('class') or '').split() if c]


def _add_classes(el: ET.Element, *new_cls: str) -> None:
    cls = _split_classes(el)
    for c in new_cls:
        if c and c not in cls:
            cls.append(c)
    if cls:
        el.set('class', ' '.join(cls))


def _strip_ve_anim_classes(root: ET.Element) -> None:
    for el in root.iter():
        if 'class' not in el.attrib:
            continue
        kept = [c for c in _split_classes(el) if not c.startswith(_VE_ANIM_CLASS_PREFIX)]
        if kept:
            el.set('class', ' '.join(kept))
        else:
            el.attrib.pop('class', None)


def _remove_existing_anim_styles(root: ET.Element) -> None:
    for parent in root.iter():
        for ch in list(parent):
            if _local_tag(ch) == 'style' and ch.attrib.get('id') == ANIMATE_STYLE_ID:
                parent.remove(ch)


def _is_stroke_only_path(el: ET.Element) -> bool:
    tag = _local_tag(el)
    if tag not in ('path', 'line', 'polyline'):
        return False
    stroke = (el.attrib.get('stroke') or '').strip().lower()
    if not stroke or stroke in ('none', 'transparent'):
        return False
    fill = (el.attrib.get('fill') or '').strip().lower()
    if fill and fill not in ('none', 'transparent'):
        return False
    return True


def _is_invisible_element(el: ET.Element) -> bool:
    if el.attrib.get('opacity') in ('0', '0.0'):
        return True
    if el.attrib.get('stroke-opacity') in ('0', '0.0') and el.attrib.get('fill-opacity') in ('0', '0.0'):
        return True
    return False


def _is_excalidraw_arrow_group(g: ET.Element) -> bool:
    """Detect Excalidraw arrow `<g>` wrapper: `>= 2` child `<g>` elements (shaft + arrowheads)."""
    if _local_tag(g) != 'g' or 'transform' in g.attrib:
        return False
    children = list(g)
    if len(children) < 2 or not all(_local_tag(c) == 'g' for c in children):
        return False
    # Child 0 is the arrow shaft; must hold at least one visible stroke-only path
    return any(_is_stroke_only_path(p) for p in children[0])


def _is_ghost_box_group(g: ET.Element) -> bool:
    """Detect transparent ghost/bounds rectangles so pulse/step animations don't waste slots on them."""
    if _local_tag(g) != 'g':
        return False
    if _is_invisible_element(g):
        return True
    leaves = [c for c in g.iter() if _local_tag(c) in ('path', 'rect', 'ellipse', 'circle', 'polygon', 'line', 'text', 'use', 'image')]
    if not leaves:
        return True
    for lf in leaves:
        lt = _local_tag(lf)
        if lt in ('text', 'use', 'image'):
            return False
        st = (lf.attrib.get('stroke') or '').strip().lower()
        fl = (lf.attrib.get('fill') or '').strip().lower()
        if (st and st not in ('none', 'transparent')) or (fl and fl not in ('none', 'transparent')):
            return False
    return True


def _detect_svg_step_count(root: ET.Element) -> int:
    """Infer step count from circled numbers or numbered prefixes in SVG `<text>` nodes."""
    found: set[int] = set()
    for el in root.iter():
        if _local_tag(el) != 'text':
            continue
        txt = ''.join(el.itertext()).strip()
        if not txt:
            continue
        num, _ = _detect_label_step(txt)
        if num is not None:
            found.add(num)
    if len(found) >= 2:
        return min(len(found), 10)
    return 0


def _collect_drawable_top_groups(root: ET.Element) -> list[ET.Element]:
    """Return visible top-level drawable elements in `root` (skipping defs/metadata/mask/style/ghosts)."""
    skip_tags = {'defs', 'metadata', 'mask', 'style', 'title', 'desc'}
    out: list[ET.Element] = []
    for ch in root:
        lt = _local_tag(ch)
        if lt in skip_tags or _is_invisible_element(ch):
            continue
        if lt == 'g' and _is_ghost_box_group(ch):
            continue
        out.append(ch)
    return out


def _group_into_visual_units(top_els: list[ET.Element]) -> list[list[ET.Element]]:
    """Bundle closely related consecutive SVG elements (e.g. a shape + its immediately following text/icon)."""
    units: list[list[ET.Element]] = []
    for el in top_els:
        lt = _local_tag(el)
        is_text_group = (
            lt == 'text'
            or (lt == 'g' and len(el) > 0 and all(_local_tag(c) == 'text' for c in el))
        )
        is_use_group = lt == 'g' and len(el) > 0 and all(_local_tag(c) == 'use' for c in el)
        if (is_text_group or is_use_group) and units:
            units[-1].append(el)
        else:
            units.append([el])
    return units


def _build_animation_css(mode: str, duration_s: float, step_count: int, packet_rules: list[str] | None = None) -> str:
    """Build XML-safe, token-safe, zero-hex pure CSS with mandatory `prefers-reduced-motion` guards."""
    dur = round(float(duration_s), 3)
    reduce_rule = (
        '@media (prefers-reduced-motion: reduce) {\n'
        '  .ve-anim-flow, .ve-anim-pulse { animation: none !important; }\n'
        '  .ve-anim-step { animation: none !important; opacity: 1 !important; }\n'
        '  .ve-anim-pkt { animation: none !important; display: none !important; }\n'
        '}'
    )

    if mode == 'packets':
        rules_s = '\n'.join(packet_rules or ())
        return (
            '\n@keyframes ve-packet-move {\n'
            '  0% { offset-distance: 0%; opacity: 0; }\n'
            '  10% { opacity: 0.95; }\n'
            '  90% { opacity: 0.95; }\n'
            '  100% { offset-distance: 100%; opacity: 0; }\n'
            '}\n'
            '@media (prefers-reduced-motion: no-preference) {\n'
            f'  .ve-anim-pkt {{ animation: ve-packet-move {dur:g}s linear infinite; }}\n'
            f'  .ve-anim-pkt-b {{ animation-delay: {round(dur * 0.5, 3):g}s; }}\n'
            f'{rules_s}\n'
            '}\n'
            f'{reduce_rule}\n'
        )

    if mode == 'flow':
        return (
            '\n@keyframes ve-flow {\n'
            '  from { stroke-dashoffset: 0; }\n'
            '  to { stroke-dashoffset: -36; }\n'
            '}\n'
            '@media (prefers-reduced-motion: no-preference) {\n'
            f'  .ve-anim-flow {{ stroke-dasharray: 12 6; animation: ve-flow {dur:g}s linear infinite; }}\n'
            f'  .ve-anim-flow-dashed {{ stroke-dasharray: 8 10; animation: ve-flow {dur:g}s linear infinite; }}\n'
            '}\n'
            f'{reduce_rule}\n'
        )

    if mode == 'pulse':
        return (
            '\n@keyframes ve-pulse {\n'
            '  0%, 100% { opacity: 1; }\n'
            '  50% { opacity: 0.72; }\n'
            '}\n'
            '@media (prefers-reduced-motion: no-preference) {\n'
            f'  .ve-anim-pulse {{ animation: ve-pulse {dur:g}s ease-in-out infinite; }}\n'
            f'  .ve-anim-pulse-alt {{ animation: ve-pulse {dur:g}s ease-in-out {round(dur * 0.35, 3):g}s infinite; }}\n'
            '}\n'
            f'{reduce_rule}\n'
        )

    # mode == 'steps'
    k = max(2, min(int(step_count), 12))
    step_dur = max(0.4, round(dur / 2.0, 3))
    total_cycle = round(step_dur * (k + 1.5), 3)
    rise_pct = round(min(18.0, (step_dur * 0.45 / total_cycle) * 100.0), 2)
    hold_pct = round(min(88.0, 100.0 - (step_dur * 0.6 / total_cycle) * 100.0), 2)
    delay_rules = []
    for i in range(k):
        delay = round(i * step_dur, 3)
        delay_rules.append(f'  .ve-anim-step-{i + 1} {{ animation-delay: {delay:g}s; }}')
    delays_css = '\n'.join(delay_rules)
    return (
        '\n@keyframes ve-step-reveal {\n'
        '  0% { opacity: 0.18; }\n'
        f'  {rise_pct:g}%, {hold_pct:g}% {{ opacity: 1; }}\n'
        '  100% { opacity: 0.18; }\n'
        '}\n'
        '@media (prefers-reduced-motion: no-preference) {\n'
        f'  .ve-anim-step {{ animation: ve-step-reveal {total_cycle:g}s ease-in-out infinite both; }}\n'
        f'{delays_css}\n'
        '}\n'
        f'{reduce_rule}\n'
    )


def animate_svg(
    svg_text: str,
    *,
    mode: str = 'flow',
    duration_s: float = 2.4,
    step_count: int = 0,
) -> str:
    """Inject pure-CSS animations (zero JS, reduced-motion compliant, `theme.audit`-clean) into an SVG.

    Modes:
      - `"flow"` (default): smooth marching-dash signal flow on arrow/connector shafts (arrowheads stay solid).
      - `"pulse"`: gentle opacity breathing highlight on diagram shapes & connectors.
      - `"steps"`: staggered opacity reveal cycling smoothly across detected step groups.

    Idempotent: re-calling replaces `<style id="ve-animate-css">` and re-tags classes cleanly.
    """
    if mode not in ANIMATE_MODES:
        raise ValueError(f"animate mode '{mode}' is not valid. Use: {', '.join(ANIMATE_MODES)}")
    try:
        dur = float(duration_s)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'duration_s must be a positive finite number, got {duration_s!r}') from exc
    if not math.isfinite(dur) or dur <= 0:
        raise ValueError(f'duration_s must be a positive finite number, got {duration_s!r}')

    xml_decl = ''
    m_decl = _XML_DECL_RE.match(svg_text)
    if m_decl:
        xml_decl = m_decl.group(1)

    cleaned_svg = _ANIMATE_COMMENT_RE.sub('', svg_text)
    try:
        root = ET.fromstring(cleaned_svg)
    except ET.ParseError as exc:
        raise ValueError(f'Invalid SVG XML: {exc}') from exc

    if _local_tag(root) != 'svg':
        raise ValueError(f'Expected root <svg> element, got <{_local_tag(root)}>')

    # Make operation 100% idempotent by removing prior animation style, packet groups & classes first
    _remove_existing_anim_styles(root)
    _strip_ve_anim_classes(root)
    for ch in list(root):
        if 've-anim-pkt-grp' in _split_classes(ch):
            root.remove(ch)

    effective_steps = max(0, int(step_count))
    packet_rules: list[str] = []

    if mode == 'flow':
        # Primary pass: Excalidraw arrow groups (animate shaft child[0] ONLY so arrowheads stay solid)
        tagged = 0
        for ch in root:
            if _is_excalidraw_arrow_group(ch):
                shaft_g = ch[0]
                for p in shaft_g:
                    if _is_stroke_only_path(p):
                        if p.attrib.get('stroke-dasharray'):
                            _add_classes(p, 've-anim-flow', 've-anim-flow-dashed')
                        else:
                            _add_classes(p, 've-anim-flow')
                        tagged += 1
        # Fallback pass for non-Excalidraw / simple SVGs: stroke-only paths/lines outside <defs>/<mask>
        if tagged == 0:
            def _walk_simple(node: ET.Element):
                nonlocal tagged
                for ch in node:
                    lt = _local_tag(ch)
                    if lt in ('defs', 'mask', 'metadata', 'style'):
                        continue
                    if _is_stroke_only_path(ch):
                        if ch.attrib.get('stroke-dasharray'):
                            _add_classes(ch, 've-anim-flow', 've-anim-flow-dashed')
                        else:
                            _add_classes(ch, 've-anim-flow')
                        tagged += 1
                    else:
                        _walk_simple(ch)
            _walk_simple(root)

    elif mode == 'pulse':
        drawable = _collect_drawable_top_groups(root)
        for idx, el in enumerate(drawable):
            if _is_excalidraw_arrow_group(el):
                _add_classes(el, 've-anim-pulse', 've-anim-pulse-alt')
            else:
                _add_classes(el, 've-anim-pulse')
                if idx % 2 == 1:
                    _add_classes(el, 've-anim-pulse-alt')

    elif mode == 'packets':
        g_tag = f'{{{SVG_NS}}}g' if root.tag.startswith(f'{{{SVG_NS}}}') else 'g'
        c_tag = f'{{{SVG_NS}}}circle' if root.tag.startswith(f'{{{SVG_NS}}}') else 'circle'
        pkt_idx = 0

        def _emit_packet_for(d_val: str, stroke_val: str, transform_val: str | None):
            nonlocal pkt_idx
            d_clean = re.sub(r'["\'<>\\;{}]', '', str(d_val or '')).strip()
            if not d_clean:
                return
            fill_tok = stroke_val if (isinstance(stroke_val, str) and stroke_val.startswith('var(--')) else 'var(--l4)'
            grp_attrs = {'class': 've-anim-pkt-grp'}
            if transform_val:
                grp_attrs['transform'] = transform_val
            pkt_g = ET.SubElement(root, g_tag, grp_attrs)
            cls_i = f've-anim-pkt-{pkt_idx}'
            ET.SubElement(pkt_g, c_tag, {'r': '3.5', 'fill': fill_tok, 'class': f've-anim-pkt {cls_i}'})
            ET.SubElement(pkt_g, c_tag, {'r': '2.8', 'fill': fill_tok, 'class': f've-anim-pkt ve-anim-pkt-b {cls_i}'})
            packet_rules.append(f'  .{cls_i} {{ offset-path: path("{d_clean}"); }}')
            pkt_idx += 1

        for ch in list(root):
            if _is_excalidraw_arrow_group(ch):
                shaft_g = ch[0]
                tf = shaft_g.attrib.get('transform') or ch.attrib.get('transform')
                for p in shaft_g:
                    if _is_stroke_only_path(p) and p.attrib.get('d'):
                        _emit_packet_for(p.attrib['d'], p.attrib.get('stroke', 'var(--l4)'), tf)
                        break
        if pkt_idx == 0:
            for el in list(root.iter()):
                if _local_tag(el) == 'path' and _is_stroke_only_path(el) and el.attrib.get('d'):
                    _emit_packet_for(el.attrib['d'], el.attrib.get('stroke', 'var(--l4)'), el.attrib.get('transform'))

    elif mode == 'steps':
        drawable = _collect_drawable_top_groups(root)
        units = _group_into_visual_units(drawable)
        if effective_steps <= 0:
            detected = _detect_svg_step_count(root)
            effective_steps = detected if detected >= 2 else min(max(len(units), 2), 6)
        effective_steps = max(2, min(effective_steps, 12))
        n_units = len(units)
        if n_units > 0:
            for u_idx, unit in enumerate(units):
                bucket = (u_idx * effective_steps) // n_units
                bucket = min(bucket, effective_steps - 1)
                for el in unit:
                    _add_classes(el, 've-anim-step', f've-anim-step-{bucket + 1}')

    css = _build_animation_css(mode, dur, effective_steps or 3, packet_rules=packet_rules)
    style_tag = f'{{{SVG_NS}}}style' if root.tag.startswith(f'{{{SVG_NS}}}') else 'style'
    style_el = ET.Element(style_tag, {'id': ANIMATE_STYLE_ID})
    style_el.text = css

    # Insert <style id="ve-animate-css"> after any existing <metadata>/<defs>/<style> so cascade stays clean
    insert_at = 0
    for idx, ch in enumerate(root):
        if _local_tag(ch) in ('metadata', 'defs', 'style', 'title', 'desc'):
            insert_at = idx + 1
        else:
            break
    root.insert(insert_at, style_el)

    rendered = ET.tostring(root, encoding='unicode')
    return (xml_decl + rendered) if xml_decl else rendered


# ───────────────────────── Feature A.3: Self-Contained HTML Slide Deck ─────────────────────────
# Delegate strict SVG-namespace allowlist sanitization & XML attribute-only ID prefixing
# to the shared `scripts/ve_svg_sanitize.py` module (single source of truth).
_sanitize_svg_for_html = _svgsan.sanitize_svg_for_html
_prefix_svg_ids = _svgsan.prefix_svg_ids

_SAFE_STEP_NAME_RE = re.compile(r'^[A-Za-z0-9._-]+$')
_SAFE_LANG_RE = re.compile(r'^[A-Za-z0-9_-]{1,24}$')
_STANDALONE_STYLE_RE = re.compile(r'<style(?:\s+[^>]*)?>[^<]*svg\[data-ve-fig\][^<]*</style>', re.S)


def _strip_standalone_tokens_for_deck(svg_text: str) -> str:
    """Remove standalone scoped token `<style>` from a deck-embedded SVG so the HTML theme toggle stays in control."""
    if not svg_text or 'svg[data-ve-fig]' not in svg_text:
        return svg_text
    cleaned = _STANDALONE_STYLE_RE.sub('', svg_text)
    cleaned = re.sub(r'\s+data-ve-fig="[^"]*"', '', cleaned, count=1)
    return cleaned


def _deck_tokens_and_fonts(palette: dict | None, inline_fonts: bool = True) -> tuple[str, str, str]:
    tokens_path = ROOT / 'dist' / 'assets' / 'tokens.css'
    tokens_css = tokens_path.read_text(encoding='utf-8') if tokens_path.exists() else ''
    pal_css = VS.palette_css(palette) if palette else ''
    fonts_css = ''
    if inline_fonts:
        try:
            fonts_css = _vr._font_css()
        except OSError:
            fonts_css = ''
    return tokens_css, pal_css, fonts_css


_DECK_HTML = """<!doctype html>
<html lang="%(lang)s" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
%(csp)s
<title>%(title)s</title>
<style>
%(tokens)s
%(palette)s
%(fonts)s
*,*::before,*::after{box-sizing:border-box}
body{margin:0;min-height:100vh;background:var(--bg,#E8EDF4);color:var(--ink,#111A2B);font-family:Nunito,system-ui,-apple-system,sans-serif;display:flex;flex-direction:column}
.ve-deck-bar{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 20px;background:var(--card,#FFFFFF);border-bottom:1px solid var(--line,#C9D4E3);flex-wrap:wrap}
.ve-deck-title{margin:0;font-size:18px;font-weight:700;line-height:1.3}
.ve-deck-sub{font-size:14px;color:var(--muted,#5C6B82);margin-top:2px}
.ve-deck-controls{display:flex;align-items:center;gap:8px}
.ve-btn{appearance:none;border:1px solid var(--line,#C9D4E3);background:var(--paper,#EDF0F4);color:var(--ink,#111A2B);border-radius:8px;padding:6px 12px;font:600 14px/1.2 Nunito,system-ui,sans-serif;cursor:pointer}
.ve-btn:hover:not(:disabled){background:var(--fill-soft,#F2F6FB);border-color:var(--l4,#1E5AE8)}
.ve-btn:disabled{opacity:.42;cursor:not-allowed}
.ve-counter{font-size:14px;font-weight:700;color:var(--muted,#5C6B82);min-width:56px;text-align:center}
.ve-progress-track{height:4px;background:var(--line,#C9D4E3);width:100%%;overflow:hidden}
.ve-progress-fill{height:100%%;width:0;background:var(--l4,#1E5AE8);transition:width .22s ease}
.ve-stage{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px 16px}
.ve-frame{width:100%%;max-width:%(max_w)dpx;background:var(--paper,#EDF0F4);border:1px solid var(--line,#C9D4E3);border-radius:14px;padding:20px;box-shadow:0 6px 24px var(--shadow,rgba(17,26,43,.07))}
.ve-slide{display:none}
.ve-slide.is-active{display:block}
.ve-slide svg{display:block;width:100%%;height:auto;margin:0 auto}
.ve-dots{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:16px}
.ve-dot{appearance:none;border:1px solid var(--line,#C9D4E3);background:var(--card,#FFFFFF);color:var(--muted,#5C6B82);border-radius:999px;padding:4px 10px;font:600 13px/1.2 Nunito,system-ui,sans-serif;cursor:pointer}
.ve-dot.is-active{background:var(--l4,#1E5AE8);border-color:var(--l4,#1E5AE8);color:var(--chip-fg,#FFFFFF)}
.ve-hint{margin-top:12px;font-size:12px;color:var(--muted,#5C6B82);text-align:center}
@media (prefers-reduced-motion: reduce){.ve-progress-fill{transition:none}}
</style>
</head>
<body>
<header class="ve-deck-bar">
  <div>
    <h1 class="ve-deck-title">%(title)s</h1>
    <div id="ve-step-caption" class="ve-deck-sub">%(initial_caption)s</div>
  </div>
  <div class="ve-deck-controls">
    <button type="button" id="ve-prev" class="ve-btn" aria-label="Previous step">&larr; Prev</button>
    <span id="ve-counter" class="ve-counter">1 / %(total)d</span>
    <button type="button" id="ve-next" class="ve-btn" aria-label="Next step">Next &rarr;</button>
    <button type="button" id="ve-theme" class="ve-btn" aria-label="Toggle light or dark theme">Dark</button>
  </div>
</header>
<div class="ve-progress-track" role="progressbar" aria-valuemin="1" aria-valuemax="%(total)d" aria-valuenow="1" id="ve-progress-wrap">
  <div id="ve-progress-fill" class="ve-progress-fill"></div>
</div>
<main class="ve-stage">
  <div class="ve-frame">
%(slides_html)s
  </div>
  <nav class="ve-dots" aria-label="Steps">
%(dots_html)s
  </nav>
  <div class="ve-hint">Keys: &larr; / &rarr; or Space to navigate &middot; 1&ndash;9 to jump &middot; T for Light/Dark</div>
</main>
<script>
(function(){
  var slides = Array.prototype.slice.call(document.querySelectorAll('.ve-slide'));
  var dots = Array.prototype.slice.call(document.querySelectorAll('.ve-dot'));
  var prevBtn = document.getElementById('ve-prev');
  var nextBtn = document.getElementById('ve-next');
  var themeBtn = document.getElementById('ve-theme');
  var counter = document.getElementById('ve-counter');
  var caption = document.getElementById('ve-step-caption');
  var fill = document.getElementById('ve-progress-fill');
  var wrap = document.getElementById('ve-progress-wrap');
  var total = slides.length;
  var cur = 0;

  function show(idx){
    if (!total) return;
    cur = Math.max(0, Math.min(total - 1, idx));
    slides.forEach(function(el, i){ el.classList.toggle('is-active', i === cur); });
    dots.forEach(function(el, i){
      var active = i === cur;
      el.classList.toggle('is-active', active);
      el.setAttribute('aria-current', active ? 'step' : 'false');
    });
    if (counter) counter.textContent = (cur + 1) + ' / ' + total;
    if (caption) caption.textContent = slides[cur].getAttribute('data-subtitle') || '';
    if (fill) fill.style.width = (((cur + 1) / total) * 100).toFixed(2) + '%%';
    if (wrap) wrap.setAttribute('aria-valuenow', String(cur + 1));
    if (prevBtn) prevBtn.disabled = cur === 0;
    if (nextBtn) nextBtn.disabled = cur === total - 1;
  }

  function toggleTheme(){
    var root = document.documentElement;
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    if (themeBtn) themeBtn.textContent = next === 'dark' ? 'Light' : 'Dark';
  }

  if (prevBtn) prevBtn.addEventListener('click', function(){ show(cur - 1); });
  if (nextBtn) nextBtn.addEventListener('click', function(){ show(cur + 1); });
  if (themeBtn) themeBtn.addEventListener('click', toggleTheme);
  dots.forEach(function(btn, i){ btn.addEventListener('click', function(){ show(i); }); });

  document.addEventListener('keydown', function(ev){
    if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
    var k = ev.key;
    if (k === 'ArrowRight' || k === ' ' || k === 'PageDown' || k === 'j'){
      ev.preventDefault(); show(cur + 1);
    } else if (k === 'ArrowLeft' || k === 'Backspace' || k === 'PageUp' || k === 'k'){
      ev.preventDefault(); show(cur - 1);
    } else if (k === 'Home'){
      ev.preventDefault(); show(0);
    } else if (k === 'End'){
      ev.preventDefault(); show(total - 1);
    } else if (k === 't' || k === 'T'){
      ev.preventDefault(); toggleTheme();
    } else if (k >= '1' && k <= '9'){
      var n = parseInt(k, 10) - 1;
      if (n < total){ ev.preventDefault(); show(n); }
    }
  });

  show(0);
})();
</script>
</body>
</html>
"""


def build_steps_html(
    slides: list[dict],
    *,
    title: str = 'Diagram Steps',
    palette: dict | None = None,
    lang: str = 'en',
    max_width: int = 1040,
    inline_fonts: bool = True,
) -> str:
    """Build a self-contained HTML slide deck with keyboard navigation, progress bar, and Light/Dark toggle.

    Every user-supplied string (`title`, slide `title`/`subtitle`) is HTML-escaped safely against XSS.
    Zero external CDN dependencies.
    """
    tokens_css, pal_css, fonts_css = _deck_tokens_and_fonts(palette, inline_fonts=inline_fonts)
    total = max(1, len(slides))
    slide_blocks: list[str] = []
    dot_blocks: list[str] = []
    initial_caption = ''

    for idx, sl in enumerate(slides, 1):
        step_num = int(sl.get('step', idx))
        sl_title = str(sl.get('title') or f'Step {step_num}')
        sl_sub = str(sl.get('subtitle') or f'Step {step_num} / {total} — {sl_title}')
        if idx == 1:
            initial_caption = sl_sub
        svg_raw = str(sl.get('svg') or '')
        svg_safe = _sanitize_svg_for_html(svg_raw)
        svg_prefixed = _prefix_svg_ids(svg_safe, f's{idx}-') if svg_safe else ''
        active_cls = ' is-active' if idx == 1 else ''
        esc_sub = _html.escape(sl_sub, quote=True)
        esc_lbl = _html.escape(f'{step_num}. {sl_title}', quote=True)
        slide_blocks.append(
            f'    <section class="ve-slide{active_cls}" data-step="{step_num}" data-subtitle="{esc_sub}">\n'
            f'      {svg_prefixed}\n'
            f'    </section>'
        )
        dot_blocks.append(
            f'    <button type="button" class="ve-dot{active_cls}" data-step="{step_num}" title="{esc_sub}">'
            f'{esc_lbl}</button>'
        )

    raw_lang = str(lang or 'en').strip()
    safe_lang = _html.escape(raw_lang if _SAFE_LANG_RE.fullmatch(raw_lang) else 'en', quote=True)
    return _DECK_HTML % {
        'lang': safe_lang,
        'csp': _svgsan.HTML_CSP_META,
        'title': _html.escape(str(title or 'Diagram Steps'), quote=True),
        'initial_caption': _html.escape(initial_caption, quote=True),
        'tokens': tokens_css,
        'palette': pal_css,
        'fonts': fonts_css,
        'max_w': max(320, int(max_width)),
        'total': total,
        'slides_html': '\n'.join(slide_blocks),
        'dots_html': '\n'.join(dot_blocks),
    }


# ───────────────────────── Feature A.4: Single-Session Batch Renderer ─────────────────────────
def render_steps(
    spec,
    out_dir,
    *,
    name: str = 'diagram',
    ctx: RenderContext | None = None,
    dim_future: bool = False,
    highlight_current: bool = True,
    show_header: bool = True,
    html_deck: bool = True,
    pptx: bool = False,
    pptx_theme: str = 'light',
    pptx_aspect: str = '16:9',
    pptx_show_header: bool = True,
    apng: bool = False,
    gif: bool = False,
    anim_delay_ms: int = 1200,
    anim_theme: str = 'light',
    animate: str | bool | None = None,
    animate_duration: float = 2.4,
    svg_only: bool | None = None,
    standalone: bool = False,
    strict: bool = False,
    base_dir=None,
    lang: str | None = None,
    labels: dict | None = None,
    quiet: bool = True,
    engine_fn=None,
    _pages=None,
) -> dict:
    """Render a progressive step-by-step slide deck in a SINGLE Playwright browser session.

    Writes `<out_dir>/<name>-step-1.svg` (+ `-light.png`, `-dark.png`, `.excalidraw` unless `svg_only`)
    through `<name>-step-N.*`, plus optional self-contained `<name>-steps.html` viewer, optional
    PowerPoint `<name>-steps.pptx` deck (`pptx=True`), and optional pure-Python `<name>-steps.apng`
    (`apng=True`) / `<name>-steps.gif` (`gif=True`) animations.
    """
    if (
        not isinstance(name, str)
        or not _SAFE_STEP_NAME_RE.fullmatch(name)
        or name in ('.', '..')
        or '..' in name
    ):
        raise ValueError(f"Invalid deck name {name!r}: must match ^[A-Za-z0-9._-]+$ without '..'")

    out_path = _fsg.validate_no_symlink_path(out_dir, label='out_dir')

    spec_dict, els, src_path, eff_base = _load_spec_and_elements(spec, base_dir=base_dir)
    effective_spec = spec_dict
    if lang:
        bang = labels
        if bang is None and src_path is not None:
            lbl_file = _vc.file_nhan(src_path, lang)
            if lbl_file.exists():
                bang = _vc._load_labels(src_path, lang)
        if bang:
            t_els, t_cap, _thieu, _dai = _vc.dich(
                src_path or pathlib.Path('diagram.json'),
                lang,
                els,
                spec_dict.get('caption'),
                bang=bang,
            )
            effective_spec = copy.deepcopy(spec_dict)
            effective_spec['elements'] = t_els
            for _k in ('extends', 'remove', 'dimBase'):
                effective_spec.pop(_k, None)
            if t_cap is not None:
                effective_spec['caption'] = t_cap
            if isinstance(effective_spec.get('title'), str) and effective_spec['title'] in bang:
                effective_spec['title'] = bang[effective_spec['title']]
            if isinstance(effective_spec.get('steps'), list):
                for st_item in effective_spec['steps']:
                    if isinstance(st_item, dict):
                        for fk in ('title', 'notes'):
                            if isinstance(st_item.get(fk), str) and st_item[fk] in bang:
                                st_item[fk] = bang[st_item[fk]]

    active_ctx = ctx.copy() if ctx is not None else RenderContext.from_spec(effective_spec, base_dir=eff_base)
    if svg_only is not None:
        active_ctx = active_ctx.copy(svg_only=bool(svg_only))
    if standalone:
        active_ctx = active_ctx.copy(standalone_svg=True)

    if pptx:
        import ve_pptx as _vpptx
        pptx_theme_key = str(pptx_theme).strip().lower()
        if pptx_theme_key not in _vpptx.THEME_PRESETS:
            raise ValueError(
                f"Unsupported pptx_theme {pptx_theme!r}; expected one of: {', '.join(sorted(_vpptx.THEME_PRESETS))}"
            )
        pptx_aspect_key = str(pptx_aspect).strip()
        if pptx_aspect_key not in _vpptx.ASPECT_SIZES:
            raise ValueError(
                f"Unsupported pptx_aspect {pptx_aspect!r}; expected one of: {', '.join(_vpptx.ASPECT_SIZES)}"
            )
        if active_ctx.svg_only:
            raise ValueError(
                'Cannot export PowerPoint (.pptx) when svg_only=True: PowerPoint slides require rendered PNGs'
            )
    else:
        pptx_theme_key = str(pptx_theme).strip().lower()
        pptx_aspect_key = str(pptx_aspect).strip()

    anim_theme_key = str(anim_theme or 'light').strip().lower()
    if apng or gif:
        if anim_theme_key not in ('light', 'dark'):
            raise ValueError(f"Unsupported anim_theme {anim_theme!r}; expected 'light' or 'dark'")
        if isinstance(anim_delay_ms, bool) or not isinstance(anim_delay_ms, int) or not (10 <= anim_delay_ms <= 60_000):
            raise ValueError(f'anim_delay_ms must be an integer between 10 and 60000, got {anim_delay_ms!r}')
        if active_ctx.svg_only:
            raise ValueError(
                'Cannot export APNG/GIF when svg_only=True: animation export requires rendered PNGs'
            )

    anim_mode: str | None = None
    if animate is True:
        anim_mode = 'flow'
    elif isinstance(animate, str) and animate.strip():
        anim_mode = animate.strip().lower()
        if anim_mode not in ANIMATE_MODES:
            raise ValueError(f"animate mode '{anim_mode}' is not valid. Use: {', '.join(ANIMATE_MODES)}")

    step_specs = build_step_specs(
        effective_spec,
        dim_future=dim_future,
        highlight_current=highlight_current,
        show_header=show_header,
        ctx=active_ctx,
        base_dir=eff_base,
    )

    out_path.mkdir(parents=True, exist_ok=True)
    # Step specs already have layout frozen; render each step without re-running DAG auto-layout
    step_ctx = active_ctx.copy(layout=None)

    def _render_all_with_pages(pages_tuple) -> list[dict]:
        results: list[dict] = []
        for ss in step_specs:
            step_name = f'{name}-step-{ss.step}'
            rec = _vr.render_spec(
                ss.spec,
                out_path,
                name=step_name,
                ctx=step_ctx,
                strict=strict,
                base_dir=eff_base,
                quiet=quiet,
                engine_fn=engine_fn,
                _pages=pages_tuple,
            )
            svg_text = rec.get('svg') or ''
            if anim_mode and svg_text:
                svg_text = animate_svg(
                    svg_text,
                    mode=anim_mode,
                    duration_s=animate_duration,
                    step_count=ss.total,
                )
                svg_file = out_path / f'{step_name}.svg'
                _fsg.atomic_write_text_nofollow(svg_file, svg_text)
                rec['svg'] = svg_text
            results.append({
                'step': ss.step,
                'total': ss.total,
                'title': ss.title,
                'subtitle': ss.subtitle,
                'notes': ss.notes,
                'name': step_name,
                'ok': bool(rec.get('ok')),
                'width': rec.get('width'),
                'height': rec.get('height'),
                'elements': rec.get('elements', 0),
                'errors': list(rec.get('errors') or []),
                'warnings': list(rec.get('warnings') or []),
                'svg': svg_text,
                'outputs': dict(rec.get('outputs') or {}),
            })
        return results

    if _pages is not None:
        step_results = _render_all_with_pages(_pages)
    else:
        eng = (engine_fn or _vr._engine)()
        from playwright.sync_api import sync_playwright
        eng._ensure_bundle(prefer_slim=True)
        with sync_playwright() as p:
            browser = _vr._launch(p)
            bctx = None
            loi: list[str] = []
            try:
                bctx = browser.new_context(device_scale_factor=step_ctx.scale)
                exca_pg, preview_pg = _vr._init_browser_pages(bctx, _vc.GOC_WEB, eng, loi, cot=step_ctx.cot)
                step_results = _render_all_with_pages((exca_pg, preview_pg, bctx))
            finally:
                if bctx is not None:
                    try:
                        bctx.close()
                    except Exception:
                        pass
                try:
                    browser.close()
                except Exception:
                    pass

    deck_path: pathlib.Path | None = None
    deck_title = str(effective_spec.get('title') or name)
    if html_deck:
        deck_slides = [
            {**sr, 'svg': _strip_standalone_tokens_for_deck(sr.get('svg') or '')}
            for sr in step_results
        ]
        deck_html = build_steps_html(
            deck_slides,
            title=deck_title,
            palette=step_ctx.palette,
            lang=lang or 'en',
            max_width=max(step_ctx.cot + 66, 920),
        )
        deck_path = out_path / f'{name}-steps.html'
        _fsg.atomic_write_text_nofollow(deck_path, deck_html)

    all_ok = all(r['ok'] for r in step_results)
    result = {
        'ok': all_ok,
        'name': name,
        'out_dir': str(out_path),
        'step_count': len(step_results),
        'steps': step_results,
        'html_deck': str(deck_path) if deck_path else None,
        'pptx': None,
        'apng': None,
        'gif': None,
        'outputs': {
            'steps': [r['outputs'] for r in step_results],
            'html': str(deck_path) if deck_path else None,
        },
    }
    if pptx:
        if all_ok:
            import ve_pptx as _vpptx
            try:
                pptx_path = _vpptx.export_from_steps_result(
                    result,
                    out_path / f'{name}-steps.pptx',
                    theme=pptx_theme_key,
                    aspect=pptx_aspect_key,
                    title=deck_title,
                    show_header=pptx_show_header,
                )
            except (ValueError, OSError) as exc:
                result['ok'] = False
                result['pptx_error'] = str(exc)
                result.setdefault('errors', []).append(f'pptx export failed: {exc}')
            else:
                result['pptx'] = str(pptx_path)
                result['outputs']['pptx'] = str(pptx_path)
        else:
            failed_steps = [r['step'] for r in step_results if not r['ok']]
            msg = f'skipped PPTX export because step(s) {failed_steps} failed'
            result['pptx_error'] = msg
            result.setdefault('errors', []).append(msg)
    if apng or gif:
        if all_ok:
            import ve_anim_export as _vanim
            png_key = 'darkPng' if anim_theme_key == 'dark' else 'lightPng'
            frame_paths = [
                sr['outputs'][png_key]
                for sr in step_results
                if isinstance(sr.get('outputs'), dict) and sr['outputs'].get(png_key)
            ]
            if not frame_paths:
                msg = f'no step {anim_theme_key} PNG frames available for animation export'
                result['ok'] = False
                if apng:
                    result['apng_error'] = msg
                if gif:
                    result['gif_error'] = msg
                result.setdefault('errors', []).append(msg)
            else:
                if apng:
                    try:
                        apng_meta = _vanim.encode_apng(
                            frame_paths,
                            out_path / f'{name}-steps.apng',
                            delay_ms=anim_delay_ms,
                            root_dir=out_path,
                        )
                    except (ValueError, OSError) as exc:
                        result['ok'] = False
                        result['apng_error'] = str(exc)
                        result.setdefault('errors', []).append(f'apng export failed: {exc}')
                    else:
                        result['apng'] = apng_meta['path']
                        result['outputs']['apng'] = apng_meta['path']
                if gif:
                    try:
                        gif_meta = _vanim.encode_gif(
                            frame_paths,
                            out_path / f'{name}-steps.gif',
                            delay_ms=anim_delay_ms,
                            root_dir=out_path,
                        )
                    except (ValueError, OSError) as exc:
                        result['ok'] = False
                        result['gif_error'] = str(exc)
                        result.setdefault('errors', []).append(f'gif export failed: {exc}')
                    else:
                        result['gif'] = gif_meta['path']
                        result['outputs']['gif'] = gif_meta['path']
        else:
            failed_steps = [r['step'] for r in step_results if not r['ok']]
            msg = f'skipped animation export because step(s) {failed_steps} failed'
            if apng:
                result['apng_error'] = msg
            if gif:
                result['gif_error'] = msg
            result.setdefault('errors', []).append(msg)
    return result
