"""Architecture Diff Diagram generator (`ve.py --diff old new` & git refs).

Compares two architecture specs — native Excalidraw JSON specs OR any source
supported by `ve_importers` (Mermaid, Docker Compose, SQL DDL, Kubernetes YAML,
GitHub Actions, Prisma, OpenAPI/Swagger, Terraform HCL / `show -json`) — and
emits a schema-valid, color-coded Excalidraw diff diagram plus a structured
`DiffSummary` (with GitHub-PR-ready Markdown formatting).

Visual encoding (strictly canonical `engine/theme.py` tokens, <= 3 accents):
  - Added    : `color: "node"`, `fill: "node"`, `+ ADD` badge, `+ ` arrow prefix
  - Removed  : `color: "err"`, `fill: "err"`, `dashed: true`, `- DEL` badge
  - Modified : `color: "warn"`, `fill: "warn"`, `~ MOD` badge + concise delta note
  - Unchanged: `color: "muted"`, `fill: "soft"` (or omitted via `hide_unchanged=True`
               while retaining immediate neighbor context for changed edges)

100% Python 3 stdlib — zero external dependencies.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import json
import pathlib
import posixpath
import re
import subprocess
import sys
from typing import Any

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_autolayout as VAUTO  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_layout as VLAY  # noqa: E402
import ve_schema as VS  # noqa: E402


# ═══════════════════════════ DATA MODELS ═══════════════════════════

VALID_STATUSES = ('added', 'removed', 'modified', 'unchanged')


@dataclass
class NodeChange:
    """Diff record for a single architectural node across old and new specs."""
    id: str
    status: str  # 'added' | 'removed' | 'modified' | 'unchanged'
    label: str
    old_item: dict[str, Any] | None = None
    new_item: dict[str, Any] | None = None
    changes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'status': self.status,
            'label': self.label,
            'changes': list(self.changes),
            'oldType': self.old_item.get('t') if isinstance(self.old_item, dict) else None,
            'newType': self.new_item.get('t') if isinstance(self.new_item, dict) else None,
        }


@dataclass
class EdgeChange:
    """Diff record for a single directed connector/edge across old and new specs."""
    key: str
    src: str
    dst: str
    status: str  # 'added' | 'removed' | 'modified' | 'unchanged'
    old_arrow: dict[str, Any] | None = None
    new_arrow: dict[str, Any] | None = None
    changes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            'key': self.key,
            'src': self.src,
            'dst': self.dst,
            'status': self.status,
            'changes': list(self.changes),
        }


def _md_escape(text: str) -> str:
    return re.sub(r'\s+', ' ', str(text or '')).strip().replace('|', '\\|')


@dataclass
class DiffSummary:
    """Structured summary of node and edge changes between two architectures."""
    added_nodes: int
    removed_nodes: int
    modified_nodes: int
    unchanged_nodes: int
    added_edges: int
    removed_edges: int
    modified_edges: int
    unchanged_edges: int
    node_changes: list[NodeChange] = field(default_factory=list)
    edge_changes: list[EdgeChange] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(
            self.added_nodes or self.removed_nodes or self.modified_nodes
            or self.added_edges or self.removed_edges or self.modified_edges
        )

    def headline(self) -> str:
        """Concise one-line summary suitable for diagram subtitles & captions."""
        if not self.has_changes:
            return f'No architectural changes ({self.unchanged_nodes} unchanged)'
        parts: list[str] = []
        if self.added_nodes:
            parts.append(f'+{self.added_nodes} added')
        if self.removed_nodes:
            parts.append(f'-{self.removed_nodes} removed')
        if self.modified_nodes:
            parts.append(f'~{self.modified_nodes} modified')
        if not parts:
            parts.append('nodes unchanged')
        edge_delta = self.added_edges + self.removed_edges + self.modified_edges
        if edge_delta:
            ep: list[str] = []
            if self.added_edges:
                ep.append(f'+{self.added_edges}')
            if self.removed_edges:
                ep.append(f'-{self.removed_edges}')
            if self.modified_edges:
                ep.append(f'~{self.modified_edges}')
            parts.append(f"edges {'/'.join(ep)}")
        return ', '.join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            'hasChanges': self.has_changes,
            'headline': self.headline(),
            'nodes': {
                'added': self.added_nodes,
                'removed': self.removed_nodes,
                'modified': self.modified_nodes,
                'unchanged': self.unchanged_nodes,
            },
            'edges': {
                'added': self.added_edges,
                'removed': self.removed_edges,
                'modified': self.modified_edges,
                'unchanged': self.unchanged_edges,
            },
            'nodeChanges': [nc.to_dict() for nc in self.node_changes],
            'edgeChanges': [ec.to_dict() for ec in self.edge_changes],
        }

    def format_markdown(self, title: str | None = None) -> str:
        """Format a clean GitHub-PR-ready Markdown diff summary."""
        hdr = title.strip() if isinstance(title, str) and title.strip() else 'Architecture Diff'
        lines: list[str] = [f'### {_md_escape(hdr)}', '']
        lines.append(
            f'**Nodes:** `+{self.added_nodes}` added, `-{self.removed_nodes}` removed, '
            f'`~{self.modified_nodes}` modified ({self.unchanged_nodes} unchanged)  '
        )
        lines.append(
            f'**Edges:** `+{self.added_edges}` added, `-{self.removed_edges}` removed, '
            f'`~{self.modified_edges}` modified ({self.unchanged_edges} unchanged)'
        )
        if not self.has_changes:
            lines.extend(['', '_No architectural changes detected._'])
            return '\n'.join(lines) + '\n'

        status_badge = {
            'added': '`+ Added`',
            'removed': '`- Removed`',
            'modified': '`~ Modified`',
            'unchanged': 'Unchanged',
        }
        changed_nodes = [nc for nc in self.node_changes if nc.status != 'unchanged']
        if changed_nodes:
            lines.extend([
                '',
                '#### Node Changes',
                '| Status | ID | Label | Details |',
                '| --- | --- | --- | --- |',
            ])
            for nc in changed_nodes:
                details = '; '.join(nc.changes) if nc.changes else '—'
                lines.append(
                    f"| {status_badge.get(nc.status, nc.status)} "
                    f"| `{_md_escape(nc.id)}` "
                    f"| {_md_escape(nc.label)} "
                    f"| {_md_escape(details)} |"
                )

        changed_edges = [ec for ec in self.edge_changes if ec.status != 'unchanged']
        if changed_edges:
            lines.extend([
                '',
                '#### Edge Changes',
                '| Status | Edge | Details |',
                '| --- | --- | --- |',
            ])
            for ec in changed_edges:
                details = '; '.join(ec.changes) if ec.changes else '—'
                lines.append(
                    f"| {status_badge.get(ec.status, ec.status)} "
                    f"| `{_md_escape(ec.src)}` → `{_md_escape(ec.dst)}` "
                    f"| {_md_escape(details)} |"
                )

        return '\n'.join(lines) + '\n'


@dataclass
class DiffResult:
    """Combined output of a diff operation: schema-valid Excalidraw spec + summary."""
    spec: dict[str, Any]
    summary: DiffSummary

    def to_dict(self) -> dict[str, Any]:
        return {
            'spec': self.spec,
            'summary': self.summary.to_dict(),
        }


# ═══════════════════════════ ELEMENT CLASSIFICATION & EXTRACTION ═══════════════════════════

_CONTAINER_TYPES = frozenset({'frame', 'cloudzone'})
_CONTAINS_CAPABLE_TYPES = frozenset({'frame', 'cloudzone', 'k8s', 'state', 'c4'})
_EDGE_TYPES = frozenset({'arrow', 'pair', 'fanout', 'fanin'})
_CHROME_TYPES = frozenset({
    'legend', 'text', 'line', 'axis', 'span', 'boundary', 'brace', 'callout', 'anchor',
})
_BELOW_LABEL_FAMILIES = frozenset({
    'db', 'bucket', 'person', 'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster',
})
_DIFF_BADGE_TEXTS = frozenset({'+ ADD', '- DEL', '~ MOD'})

_STRIP_LAYOUT_NODE_KEYS = frozenset(
    {'x', 'y', 'dx', 'dy', 'relGap', 'gapX', 'gapY'} | set(VS.RELATIVE_KEYS)
)
_STRIP_LAYOUT_EDGE_KEYS = frozenset({
    'points', 'fromSide', 'toSide', 'fromAt', 'toAt', 'route', 'shift', 'bend', 'clearance',
})
_STRIP_LAYOUT_CONTAINER_KEYS = frozenset({'x', 'y', 'w', 'h', 'dx', 'dy'} | set(VS.RELATIVE_KEYS))


def _is_container(e: dict[str, Any]) -> bool:
    t = e.get('t')
    if t in _CONTAINER_TYPES:
        return True
    if t in _CONTAINS_CAPABLE_TYPES and e.get('contains'):
        return True
    if t == 'k8s' and str(e.get('kind', '')).lower() in ('namespace', 'ns'):
        return True
    if t == 'state' and str(e.get('kind', '')).lower() == 'composite':
        return True
    if t == 'c4' and str(e.get('kind', '')).lower() == 'boundary':
        return True
    return False


def _is_edge(e: dict[str, Any]) -> bool:
    t = e.get('t')
    if t == 'arrow':
        return isinstance(e.get('from'), str) and isinstance(e.get('to'), str)
    if t == 'pair':
        return isinstance(e.get('from'), str) and isinstance(e.get('to'), str)
    if t == 'fanout':
        return isinstance(e.get('from'), str) and isinstance(e.get('to'), list)
    if t == 'fanin':
        return isinstance(e.get('to'), str) and isinstance(e.get('from'), list)
    return False


def _is_arch_node(e: dict[str, Any]) -> bool:
    if not isinstance(e, dict):
        return False
    t = e.get('t')
    if not isinstance(t, str) or not t:
        return False
    if t in _CHROME_TYPES or t in _EDGE_TYPES or _is_container(e):
        return False
    if t in ('note', 'bubble') and e.get('to'):
        return False
    if t in ('group', 'row', 'col'):
        return False
    return True


def _flatten_spec_elements(elements: list[Any], *, prefix: str = '', dx: float = 0.0, dy: float = 0.0) -> list[dict[str, Any]]:
    """Unwrap `group`/`row`/`col` wrapper elements while preserving prefixes and coordinate shifts."""
    out: list[dict[str, Any]] = []
    for raw in elements or []:
        if not isinstance(raw, dict):
            continue
        t = raw.get('t')
        if t in ('group', 'row', 'col') and isinstance(raw.get('elements'), list):
            sub_pref = (prefix + str(raw.get('prefix', ''))) if t == 'group' else prefix
            sub_dx = dx + (float(raw.get('dx', 0)) if t == 'group' else 0.0)
            sub_dy = dy + (float(raw.get('dy', 0)) if t == 'group' else 0.0)
            out.extend(_flatten_spec_elements(raw['elements'], prefix=sub_pref, dx=sub_dx, dy=sub_dy))
            continue
        e = copy.deepcopy(raw)
        if prefix:
            if isinstance(e.get('id'), str) and e['id']:
                e['id'] = prefix + e['id']
            for rk in ('from', 'to'):
                if isinstance(e.get(rk), str) and e[rk]:
                    e[rk] = prefix + e[rk]
                elif isinstance(e.get(rk), list):
                    remapped = []
                    for item in e[rk]:
                        if isinstance(item, str):
                            remapped.append(prefix + item)
                        elif isinstance(item, dict) and isinstance(item.get('id'), str):
                            remapped.append(dict(item, id=prefix + item['id']))
                        else:
                            remapped.append(item)
                    e[rk] = remapped
            if isinstance(e.get('contains'), list):
                e['contains'] = [
                    (prefix + cid) if isinstance(cid, str) else cid
                    for cid in e['contains']
                ]
        if dx:
            if isinstance(e.get('x'), (int, float)):
                e['x'] = round(float(e['x']) + dx, 2)
        if dy:
            if isinstance(e.get('y'), (int, float)):
                e['y'] = round(float(e['y']) + dy, 2)
        out.append(e)
    return out


def _expand_edges(raw_edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Expand `fanout`/`fanin` into individual canonical arrow dicts while preserving `arrow` and `pair`."""
    expanded: list[dict[str, Any]] = []
    for e in raw_edges:
        t = e.get('t')
        if t in ('arrow', 'pair'):
            expanded.append(copy.deepcopy(e))
        elif t == 'fanout':
            src = e.get('from')
            for item in e.get('to') or []:
                if isinstance(item, dict):
                    dst = item.get('id')
                    lbl = item.get('text') or item.get('label') or e.get('text')
                    dashed = item.get('dashed', e.get('dashed'))
                else:
                    dst = item
                    lbl = e.get('text')
                    dashed = e.get('dashed')
                if isinstance(src, str) and isinstance(dst, str):
                    arr: dict[str, Any] = {'t': 'arrow', 'from': src, 'to': dst}
                    if lbl:
                        arr['text'] = str(lbl)
                    if dashed:
                        arr['dashed'] = True
                    if e.get('head'):
                        arr['head'] = e['head']
                    if e.get('pill') or e.get('protocol'):
                        arr['pill'] = e.get('pill') or e.get('protocol')
                    expanded.append(arr)
        elif t == 'fanin':
            dst = e.get('to')
            for item in e.get('from') or []:
                if isinstance(item, dict):
                    src = item.get('id')
                    lbl = item.get('text') or item.get('label') or e.get('text')
                    dashed = item.get('dashed', e.get('dashed'))
                else:
                    src = item
                    lbl = e.get('text')
                    dashed = e.get('dashed')
                if isinstance(src, str) and isinstance(dst, str):
                    arr = {'t': 'arrow', 'from': src, 'to': dst}
                    if lbl:
                        arr['text'] = str(lbl)
                    if dashed:
                        arr['dashed'] = True
                    if e.get('head'):
                        arr['head'] = e['head']
                    if e.get('pill') or e.get('protocol'):
                        arr['pill'] = e.get('pill') or e.get('protocol')
                    expanded.append(arr)
    return expanded


def _norm_str(s: Any) -> str:
    return re.sub(r'\s+', ' ', str(s or '').strip()).lower()


def _node_label(e: dict[str, Any]) -> str:
    t = e.get('t')
    if t == 'entity':
        raw = e.get('name') or e.get('title') or e.get('text')
    elif t in ('card', 'c4', 'k8s', 'uml', 'state', 'sticky', 'frame', 'cloudzone'):
        raw = e.get('title') or e.get('name') or e.get('text')
    else:
        raw = e.get('text') or e.get('title') or e.get('name')
    if raw:
        return re.sub(r'\s+', ' ', str(raw).strip())
    if e.get('preset'):
        return str(e['preset'])
    if e.get('id'):
        return str(e['id'])
    return str(t or 'node')


def _node_type_sig(e: dict[str, Any]) -> tuple[str, str]:
    t = str(e.get('t') or '').lower()
    if t == 'node':
        pre = str(e.get('preset') or '').strip().lower()
        canon, _entry = VC.resolve_preset(pre) if pre else (None, None)
        return ('node', canon or pre)
    kind = str(e.get('kind') or '').strip().lower()
    return (t, kind)


def _node_display_type(e: dict[str, Any]) -> str:
    t = str(e.get('t') or '').lower()
    if t == 'node':
        pre = str(e.get('preset') or '').strip().lower()
        canon, _entry = VC.resolve_preset(pre) if pre else (None, None)
        return canon or pre or 'node'
    kind = str(e.get('kind') or '').strip().lower()
    if kind:
        return f'{t}:{kind}'
    return t


def _extract_tags_normalized(e: dict[str, Any]) -> list[str]:
    out: list[str] = []
    raw_list: list[Any] = []
    if e.get('tag') is not None:
        raw_list.append(e['tag'])
    if isinstance(e.get('tags'), list):
        raw_list.extend(e['tags'])
    for item in raw_list:
        txt = item.get('text', '') if isinstance(item, dict) else str(item)
        txt = str(txt).strip()
        if txt and txt not in _DIFF_BADGE_TEXTS:
            out.append(txt)
    return out


def _extract_items_normalized(e: dict[str, Any]) -> list[str]:
    items = e.get('items')
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for it in items:
        if isinstance(it, dict):
            out.append(str(it.get('text') or it.get('label') or json.dumps(it, sort_keys=True)).strip())
        else:
            out.append(str(it).strip())
    return out


def _short(s: str, limit: int = 20) -> str:
    s = re.sub(r'\s+', ' ', str(s or '')).strip()
    return s if len(s) <= limit else (s[: max(1, limit - 1)].rstrip() + '…')


def _parse_field_key(line: str) -> str:
    """Extract canonical column/attribute name from an entity or UML field line."""
    s = str(line or '').strip()
    # Strip leading UML visibility (+, -, #, ~) or diff markers
    s = re.sub(r'^[+\-#~]\s*', '', s)
    if ':' in s:
        return s.split(':', 1)[0].strip().lower()
    parts = s.split()
    return parts[0].strip().lower() if parts else s.lower()


def _diff_field_lists(
    old_fields: list[str],
    new_fields: list[str],
    *,
    unit_singular: str = 'col',
    unit_plural: str = 'cols',
) -> tuple[list[str], list[str] | None]:
    """Compare ordered field/column lists.

    Returns `(delta_notes, annotated_fields_or_None)` where `annotated_fields`
    overlays `+ `, `- `, and `~ ` markers onto the unified column list.
    """
    old_map: dict[str, str] = {}
    old_order: list[str] = []
    for f in old_fields:
        k = _parse_field_key(f)
        if k not in old_map:
            old_order.append(k)
        old_map[k] = str(f).strip()

    new_map: dict[str, str] = {}
    new_order: list[str] = []
    for f in new_fields:
        k = _parse_field_key(f)
        if k not in new_map:
            new_order.append(k)
        new_map[k] = str(f).strip()

    added_keys = [k for k in new_order if k not in old_map]
    removed_keys = [k for k in old_order if k not in new_map]
    modified_keys = [
        k for k in new_order
        if k in old_map and _norm_str(old_map[k]) != _norm_str(new_map[k])
    ]

    if not added_keys and not removed_keys and not modified_keys:
        return [], None

    notes: list[str] = []
    if added_keys:
        u = unit_singular if len(added_keys) == 1 else unit_plural
        notes.append(f'+{len(added_keys)} {u}')
    if removed_keys:
        u = unit_singular if len(removed_keys) == 1 else unit_plural
        notes.append(f'-{len(removed_keys)} {u}')
    if modified_keys:
        u = unit_singular if len(modified_keys) == 1 else unit_plural
        notes.append(f'~{len(modified_keys)} {u}')

    annotated: list[str] = []
    for k in new_order:
        val = new_map[k]
        if k in added_keys:
            annotated.append(f'+ {val}')
        elif k in modified_keys:
            annotated.append(f'~ {val}')
        else:
            annotated.append(val)
    for k in removed_keys:
        annotated.append(f'- {old_map[k]}')

    return notes, annotated


def _detect_node_changes(old_e: dict[str, Any], new_e: dict[str, Any]) -> tuple[list[str], list[str] | None]:
    """Compare semantic properties of two matched nodes.

    Returns `(changes_list, annotated_entity_fields_or_None)`.
    Ignores purely cosmetic/layout properties (`x`, `y`, `w`, `h`, `color`, `fill`, `size`, etc.).
    """
    changes: list[str] = []
    annotated_fields: list[str] | None = None

    # 1. Type / preset / kind
    old_sig = _node_type_sig(old_e)
    new_sig = _node_type_sig(new_e)
    if old_sig != new_sig:
        if old_e.get('t') == 'node' and new_e.get('t') == 'node':
            changes.append(f"preset: {old_sig[1]}→{new_sig[1]}")
        else:
            changes.append(f"preset: {_node_display_type(old_e)}→{_node_display_type(new_e)}")

    # 2. Primary label (`text` / `title` / `name`)
    old_lbl = _node_label(old_e)
    new_lbl = _node_label(new_e)
    if _norm_str(old_lbl) != _norm_str(new_lbl):
        if len(old_lbl) + len(new_lbl) <= 24:
            changes.append(f"label: {old_lbl}→{new_lbl}")
        else:
            changes.append('label changed')

    # 3. Body text / desc (for `card`, `c4`, `sticky` when distinct from title)
    if old_e.get('t') in ('card', 'c4', 'sticky') or new_e.get('t') in ('card', 'c4', 'sticky'):
        old_desc = str(old_e.get('desc') or (old_e.get('text') if old_e.get('title') else '') or '').strip()
        new_desc = str(new_e.get('desc') or (new_e.get('text') if new_e.get('title') else '') or '').strip()
        if _norm_str(old_desc) != _norm_str(new_desc):
            changes.append('desc changed')
    elif _norm_str(old_e.get('desc')) != _norm_str(new_e.get('desc')):
        changes.append('desc changed')

    # 4. Subtitle (`sub`)
    old_sub = str(old_e.get('sub') or '').strip()
    new_sub = str(new_e.get('sub') or '').strip()
    if _norm_str(old_sub) != _norm_str(new_sub):
        if old_sub and new_sub and len(old_sub) + len(new_sub) <= 24:
            changes.append(f"sub: {old_sub}→{new_sub}")
        else:
            changes.append('sub changed')

    # 5. Replicas / tech / stereotype
    if old_e.get('replicas') != new_e.get('replicas'):
        old_r = old_e.get('replicas')
        new_r = new_e.get('replicas')
        if old_r is not None and new_r is not None:
            changes.append(f"replicas: {old_r}→{new_r}")
        elif new_r is not None:
            changes.append(f"replicas: ×{new_r}")
        else:
            changes.append('replicas removed')

    old_tech = str(old_e.get('tech') or '').strip()
    new_tech = str(new_e.get('tech') or '').strip()
    if _norm_str(old_tech) != _norm_str(new_tech):
        if old_tech and new_tech and len(old_tech) + len(new_tech) <= 22:
            changes.append(f"tech: {old_tech}→{new_tech}")
        else:
            changes.append('tech changed')

    if _norm_str(old_e.get('stereotype')) != _norm_str(new_e.get('stereotype')):
        changes.append('stereotype changed')

    # 6. Fields / columns (`entity`, `uml`, `table`, `cells`, `grid`)
    old_flds = old_e.get('fields') if isinstance(old_e.get('fields'), list) else None
    new_flds = new_e.get('fields') if isinstance(new_e.get('fields'), list) else None
    if old_flds is not None or new_flds is not None:
        fld_notes, ann = _diff_field_lists(
            [str(x) for x in (old_flds or [])],
            [str(x) for x in (new_flds or [])],
            unit_singular='col',
            unit_plural='cols',
        )
        changes.extend(fld_notes)
        if new_e.get('t') == 'entity' and ann is not None:
            annotated_fields = ann

    # UML attributes & methods
    old_attrs = old_e.get('attributes') or old_e.get('attrs')
    new_attrs = new_e.get('attributes') or new_e.get('attrs')
    if isinstance(old_attrs, list) or isinstance(new_attrs, list):
        a_notes, _ = _diff_field_lists(
            [str(x) for x in (old_attrs or [])],
            [str(x) for x in (new_attrs or [])],
            unit_singular='attr',
            unit_plural='attrs',
        )
        changes.extend(a_notes)

    old_meths = old_e.get('methods')
    new_meths = new_e.get('methods')
    if isinstance(old_meths, list) or isinstance(new_meths, list):
        m_notes, _ = _diff_field_lists(
            [str(x) for x in (old_meths or [])],
            [str(x) for x in (new_meths or [])],
            unit_singular='method',
            unit_plural='methods',
        )
        changes.extend(m_notes)

    # Table cols / head / rows
    if old_e.get('t') == 'table' or new_e.get('t') == 'table':
        old_head = [str(x) for x in (old_e.get('head') or [])]
        new_head = [str(x) for x in (new_e.get('head') or [])]
        old_rows = old_e.get('rows') or []
        new_rows = new_e.get('rows') or []
        if old_head != new_head:
            h_diff = len(new_head) - len(old_head)
            changes.append(f'{h_diff:+d} cols' if h_diff else 'cols changed')
        if old_rows != new_rows:
            r_diff = len(new_rows) - len(old_rows)
            changes.append(f'{r_diff:+d} rows' if r_diff else 'rows changed')

    # 7. Tags (`tag`, `tags`)
    old_tags = _extract_tags_normalized(old_e)
    new_tags = _extract_tags_normalized(new_e)
    if [_norm_str(x) for x in old_tags] != [_norm_str(x) for x in new_tags]:
        old_set = {_norm_str(x): x for x in old_tags}
        new_set = {_norm_str(x): x for x in new_tags}
        add_t = [v for k, v in new_set.items() if k not in old_set]
        rem_t = [v for k, v in old_set.items() if k not in new_set]
        if len(add_t) == 1 and not rem_t:
            changes.append(f'+tag {_short(add_t[0], 12)}')
        elif len(rem_t) == 1 and not add_t:
            changes.append(f'-tag {_short(rem_t[0], 12)}')
        else:
            changes.append('tags changed')

    # 8. Items (`steps`, `queue`, etc.)
    old_items = _extract_items_normalized(old_e)
    new_items = _extract_items_normalized(new_e)
    if [_norm_str(x) for x in old_items] != [_norm_str(x) for x in new_items]:
        diff_n = len(new_items) - len(old_items)
        if diff_n > 0:
            changes.append(f'+{diff_n} items')
        elif diff_n < 0:
            changes.append(f'{diff_n} items')
        else:
            changes.append('items changed')

    # 9. State actions (`actions`, `entry`, `do`, `exit`)
    old_act = (old_e.get('actions'), old_e.get('entry'), old_e.get('do'), old_e.get('exit'))
    new_act = (new_e.get('actions'), new_e.get('entry'), new_e.get('do'), new_e.get('exit'))
    if old_act != new_act:
        changes.append('actions changed')

    # 10. Icon change (only when preset/type did not already change)
    if old_sig == new_sig:
        old_ic = _norm_str(old_e.get('icon') or old_e.get('logo'))
        new_ic = _norm_str(new_e.get('icon') or new_e.get('logo'))
        if old_ic != new_ic:
            changes.append(f"icon: {old_ic or 'none'}→{new_ic or 'none'}")

    return changes, annotated_fields


def _edge_label(e: dict[str, Any]) -> str:
    if e.get('t') == 'pair':
        req = str(e.get('req') or '').strip()
        res = str(e.get('res') or '').strip()
        if req and res:
            return f'{req} / {res}'
        return req or res
    return str(e.get('text') or e.get('pill') or e.get('protocol') or '').strip()


def _detect_edge_changes(old_a: dict[str, Any], new_a: dict[str, Any]) -> list[str]:
    changes: list[str] = []
    old_lbl = _edge_label(old_a)
    new_lbl = _edge_label(new_a)
    if _norm_str(old_lbl) != _norm_str(new_lbl):
        if old_lbl and new_lbl and len(old_lbl) + len(new_lbl) <= 24:
            changes.append(f'label: {old_lbl}→{new_lbl}')
        elif new_lbl and not old_lbl:
            changes.append(f'+label {_short(new_lbl, 16)}')
        elif old_lbl and not new_lbl:
            changes.append('-label')
        else:
            changes.append('label changed')

    if bool(old_a.get('dashed')) != bool(new_a.get('dashed')):
        changes.append('style: solid→dashed' if new_a.get('dashed') else 'style: dashed→solid')
    if bool(old_a.get('dotted')) != bool(new_a.get('dotted')):
        changes.append('dotted changed')
    if bool(old_a.get('double')) != bool(new_a.get('double')):
        changes.append('double changed')

    old_head = str(old_a.get('head', 'arrow'))
    new_head = str(new_a.get('head', 'arrow'))
    if old_head != new_head:
        changes.append(f'head: {old_head}→{new_head}')

    old_tail = str(old_a.get('tail', 'arrow' if old_a.get('both') else 'none'))
    new_tail = str(new_a.get('tail', 'arrow' if new_a.get('both') else 'none'))
    if old_tail != new_tail:
        changes.append(f'tail: {old_tail}→{new_tail}')

    return changes


# ═══════════════════════════ NODE / EDGE / CONTAINER MATCHING ═══════════════════════════

def _alloc_unique_id(base: str, used: set[str], prefix: str = 'n') -> str:
    s = re.sub(r'[^a-zA-Z0-9_.-]+', '_', str(base or '').strip()).strip('_.-')
    if not s:
        s = prefix
    if s[0].isdigit():
        s = f'{prefix}_{s}'
    cand = s
    k = 2
    while cand in used:
        cand = f'{s}_{k}'
        k += 1
    used.add(cand)
    return cand


def _match_nodes(
    old_nodes: list[dict[str, Any]],
    new_nodes: list[dict[str, Any]],
) -> tuple[list[NodeChange], dict[str, str], dict[str, str], dict[str, list[str] | None]]:
    """Match nodes by explicit `id`, falling back to `(type/preset, normalized_label)` when `id` is absent.

    Returns `(node_changes, old_id_map, new_id_map, annotated_fields_by_id)`.
    """
    used_ids: set[str] = set()
    for e in new_nodes + old_nodes:
        eid = e.get('id')
        if isinstance(eid, str) and eid.strip():
            used_ids.add(eid.strip())

    old_by_id: dict[str, int] = {}
    for idx, e in enumerate(old_nodes):
        eid = e.get('id')
        if isinstance(eid, str) and eid.strip() and eid.strip() not in old_by_id:
            old_by_id[eid.strip()] = idx

    new_by_id: dict[str, int] = {}
    for idx, e in enumerate(new_nodes):
        eid = e.get('id')
        if isinstance(eid, str) and eid.strip() and eid.strip() not in new_by_id:
            new_by_id[eid.strip()] = idx

    matched_old: set[int] = set()
    matched_new: set[int] = set()
    pairs: list[tuple[int | None, int | None, str]] = []  # (old_idx, new_idx, unified_id)
    old_id_map: dict[str, str] = {}
    new_id_map: dict[str, str] = {}

    # Pass 1: exact explicit ID matches (preserving new_nodes order)
    for n_idx, ne in enumerate(new_nodes):
        nid = ne.get('id')
        if isinstance(nid, str) and nid.strip() and nid.strip() in old_by_id:
            o_idx = old_by_id[nid.strip()]
            if o_idx not in matched_old:
                uid = nid.strip()
                matched_old.add(o_idx)
                matched_new.add(n_idx)
                pairs.append((o_idx, n_idx, uid))
                old_id_map[uid] = uid
                new_id_map[uid] = uid

    # Pass 2: semantic fallback on `(type/preset, normalized_label)` when at least one side lacks explicit `id`
    old_buckets: dict[tuple[tuple[str, str], str], list[int]] = {}
    for o_idx, oe in enumerate(old_nodes):
        if o_idx in matched_old:
            continue
        sig = (_node_type_sig(oe), _norm_str(_node_label(oe)))
        old_buckets.setdefault(sig, []).append(o_idx)

    for n_idx, ne in enumerate(new_nodes):
        if n_idx in matched_new:
            continue
        n_has_id = bool(isinstance(ne.get('id'), str) and ne['id'].strip())
        sig = (_node_type_sig(ne), _norm_str(_node_label(ne)))
        cand_list = old_buckets.get(sig) or []
        chosen_o: int | None = None
        for o_idx in cand_list:
            if o_idx in matched_old:
                continue
            oe = old_nodes[o_idx]
            o_has_id = bool(isinstance(oe.get('id'), str) and oe['id'].strip())
            # Use fallback when either element lacks an explicit id
            if not n_has_id or not o_has_id:
                chosen_o = o_idx
                break
        if chosen_o is not None:
            oe = old_nodes[chosen_o]
            raw_uid = (ne.get('id') or oe.get('id') or '').strip()
            uid = raw_uid if raw_uid else _alloc_unique_id(_node_label(ne), used_ids, prefix='node')
            matched_old.add(chosen_o)
            matched_new.add(n_idx)
            pairs.append((chosen_o, n_idx, uid))
            if isinstance(oe.get('id'), str) and oe['id'].strip():
                old_id_map[oe['id'].strip()] = uid
            if isinstance(ne.get('id'), str) and ne['id'].strip():
                new_id_map[ne['id'].strip()] = uid

    # Pass 3: remaining unmatched new nodes -> added
    for n_idx, ne in enumerate(new_nodes):
        if n_idx in matched_new:
            continue
        raw_uid = str(ne.get('id') or '').strip()
        uid = raw_uid if raw_uid else _alloc_unique_id(_node_label(ne), used_ids, prefix='node')
        pairs.append((None, n_idx, uid))
        if raw_uid:
            new_id_map[raw_uid] = uid

    # Pass 4: remaining unmatched old nodes -> removed
    for o_idx, oe in enumerate(old_nodes):
        if o_idx in matched_old:
            continue
        raw_uid = str(oe.get('id') or '').strip()
        uid = raw_uid if raw_uid else _alloc_unique_id(_node_label(oe), used_ids, prefix='node')
        pairs.append((o_idx, None, uid))
        if raw_uid:
            old_id_map[raw_uid] = uid

    # Sort pairs deterministically: new_nodes order first, then removed old_nodes in original order
    pairs.sort(key=lambda item: (0, item[1]) if item[1] is not None else (1, item[0] or 0))

    node_changes: list[NodeChange] = []
    annotated_fields_by_id: dict[str, list[str] | None] = {}
    for o_idx, n_idx, uid in pairs:
        oe = old_nodes[o_idx] if o_idx is not None else None
        ne = new_nodes[n_idx] if n_idx is not None else None
        if oe is None and ne is not None:
            node_changes.append(NodeChange(
                id=uid,
                status='added',
                label=_node_label(ne),
                old_item=None,
                new_item=copy.deepcopy(ne),
                changes=[],
            ))
        elif ne is None and oe is not None:
            node_changes.append(NodeChange(
                id=uid,
                status='removed',
                label=_node_label(oe),
                old_item=copy.deepcopy(oe),
                new_item=None,
                changes=[],
            ))
        elif oe is not None and ne is not None:
            delta, ann_fields = _detect_node_changes(oe, ne)
            status = 'modified' if delta else 'unchanged'
            if ann_fields is not None:
                annotated_fields_by_id[uid] = ann_fields
            node_changes.append(NodeChange(
                id=uid,
                status=status,
                label=_node_label(ne),
                old_item=copy.deepcopy(oe),
                new_item=copy.deepcopy(ne),
                changes=delta,
            ))

    return node_changes, old_id_map, new_id_map, annotated_fields_by_id


def _match_edges(
    old_edges: list[dict[str, Any]],
    new_edges: list[dict[str, Any]],
    old_id_map: dict[str, str],
    new_id_map: dict[str, str],
    valid_node_ids: set[str],
) -> list[EdgeChange]:
    """Match edges across old and new specs, handling parallel edges between the same endpoints."""
    def _remap(edges: list[dict[str, Any]], id_map: dict[str, str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for e in edges:
            src = id_map.get(str(e.get('from', '')), str(e.get('from', '')))
            dst = id_map.get(str(e.get('to', '')), str(e.get('to', '')))
            if src in valid_node_ids and dst in valid_node_ids:
                cp = copy.deepcopy(e)
                cp['from'] = src
                cp['to'] = dst
                out.append(cp)
        return out

    old_remapped = _remap(old_edges, old_id_map)
    new_remapped = _remap(new_edges, new_id_map)

    old_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    new_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    pair_order: list[tuple[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for e in new_remapped:
        k = (e['from'], e['to'])
        new_groups.setdefault(k, []).append(e)
        if k not in seen_pairs:
            seen_pairs.add(k)
            pair_order.append(k)
    for e in old_remapped:
        k = (e['from'], e['to'])
        old_groups.setdefault(k, []).append(e)
        if k not in seen_pairs:
            seen_pairs.add(k)
            pair_order.append(k)

    edge_changes: list[EdgeChange] = []
    for src, dst in pair_order:
        o_list = old_groups.get((src, dst), [])
        n_list = new_groups.get((src, dst), [])
        base_key = f'{src}->{dst}'

        if len(o_list) == 1 and len(n_list) == 1:
            oa, na = o_list[0], n_list[0]
            delta = _detect_edge_changes(oa, na)
            edge_changes.append(EdgeChange(
                key=base_key,
                src=src,
                dst=dst,
                status='modified' if delta else 'unchanged',
                old_arrow=oa,
                new_arrow=na,
                changes=delta,
            ))
            continue

        # Multi-edge or one-sided: match exact normalized labels first
        used_o: set[int] = set()
        used_n: set[int] = set()
        lbl_counter = 0

        for ni, na in enumerate(n_list):
            nl = _norm_str(_edge_label(na))
            for oi, oa in enumerate(o_list):
                if oi in used_o:
                    continue
                if _norm_str(_edge_label(oa)) == nl:
                    used_o.add(oi)
                    used_n.add(ni)
                    delta = _detect_edge_changes(oa, na)
                    ekey = f'{base_key}:{nl}' if nl else (base_key if len(o_list) + len(n_list) <= 2 else f'{base_key}#{lbl_counter}')
                    lbl_counter += 1
                    edge_changes.append(EdgeChange(
                        key=ekey,
                        src=src,
                        dst=dst,
                        status='modified' if delta else 'unchanged',
                        old_arrow=oa,
                        new_arrow=na,
                        changes=delta,
                    ))
                    break

        rem_o = [o_list[i] for i in range(len(o_list)) if i not in used_o]
        rem_n = [n_list[i] for i in range(len(n_list)) if i not in used_n]

        # If exactly 1 unmatched old and 1 unmatched new remain for the same (src, dst), treat as modified
        if len(rem_o) == 1 and len(rem_n) == 1:
            oa, na = rem_o[0], rem_n[0]
            delta = _detect_edge_changes(oa, na)
            nl = _norm_str(_edge_label(na))
            ekey = f'{base_key}:{nl}' if nl else f'{base_key}#{lbl_counter}'
            edge_changes.append(EdgeChange(
                key=ekey,
                src=src,
                dst=dst,
                status='modified' if delta else 'unchanged',
                old_arrow=oa,
                new_arrow=na,
                changes=delta,
            ))
        else:
            for na in rem_n:
                nl = _norm_str(_edge_label(na))
                ekey = f'{base_key}:{nl}' if (nl and (len(n_list) > 1 or len(o_list) > 0)) else (
                    base_key if len(n_list) == 1 and not o_list else f'{base_key}#{lbl_counter}'
                )
                lbl_counter += 1
                edge_changes.append(EdgeChange(
                    key=ekey,
                    src=src,
                    dst=dst,
                    status='added',
                    old_arrow=None,
                    new_arrow=na,
                    changes=[],
                ))
            for oa in rem_o:
                ol = _norm_str(_edge_label(oa))
                ekey = f'{base_key}:{ol}' if (ol and (len(o_list) > 1 or len(n_list) > 0)) else (
                    base_key if len(o_list) == 1 and not n_list else f'{base_key}#{lbl_counter}'
                )
                lbl_counter += 1
                edge_changes.append(EdgeChange(
                    key=ekey,
                    src=src,
                    dst=dst,
                    status='removed',
                    old_arrow=oa,
                    new_arrow=None,
                    changes=[],
                ))

    return edge_changes


def _infer_geometric_contains(container: dict[str, Any], nodes: list[dict[str, Any]], id_map: dict[str, str]) -> list[str]:
    """For manual-coord frames lacking explicit `contains`, infer members whose centers fall inside."""
    if not all(isinstance(container.get(k), (int, float)) for k in ('x', 'y', 'w', 'h')):
        return []
    fx0 = float(container['x'])
    fy0 = float(container['y'])
    fx1 = fx0 + float(container['w'])
    fy1 = fy0 + float(container['h'])
    members: list[str] = []
    for n in nodes:
        if not all(isinstance(n.get(k), (int, float)) for k in ('x', 'y')):
            continue
        nx = float(n['x']) + float(n.get('w', 120)) / 2.0
        ny = float(n['y']) + float(n.get('h', 56)) / 2.0
        if fx0 <= nx <= fx1 and fy0 <= ny <= fy1:
            nid = id_map.get(str(n.get('id', '')), str(n.get('id', '')))
            if nid and nid not in members:
                members.append(nid)
    return members


def _match_containers(
    old_containers: list[dict[str, Any]],
    new_containers: list[dict[str, Any]],
    used_ids: set[str],
) -> tuple[list[tuple[dict[str, Any] | None, dict[str, Any] | None, str]], dict[str, str], dict[str, str]]:
    """Match frames/cloudzones/k8s-namespaces/c4-boundaries/composite-states across old and new specs.

    Returns `(merged_pairs, old_c_map, new_c_map)` where each entry in `merged_pairs`
    is `(old_container_or_None, new_container_or_None, unified_id)`.
    """
    if not old_containers and not new_containers:
        return [], {}, {}

    old_by_id: dict[str, int] = {}
    for idx, c in enumerate(old_containers):
        cid = str(c.get('id') or '').strip()
        if cid:
            old_by_id[cid] = idx

    matched_old: set[int] = set()
    matched_new: set[int] = set()
    merged: list[tuple[dict[str, Any] | None, dict[str, Any] | None, str]] = []
    old_c_map: dict[str, str] = {}
    new_c_map: dict[str, str] = {}

    # Pass 1: exact ID match
    for ni, nc in enumerate(new_containers):
        cid = str(nc.get('id') or '').strip()
        if cid and cid in old_by_id and old_by_id[cid] not in matched_old:
            oi = old_by_id[cid]
            matched_old.add(oi)
            matched_new.add(ni)
            merged.append((old_containers[oi], nc, cid))
            old_c_map[cid] = cid
            new_c_map[cid] = cid

    # Pass 2: fallback on (t, zone/provider, normalized_title)
    for ni, nc in enumerate(new_containers):
        if ni in matched_new:
            continue
        nsig = (nc.get('t'), nc.get('zone') or nc.get('provider'), _norm_str(_node_label(nc)))
        for oi, oc in enumerate(old_containers):
            if oi in matched_old:
                continue
            osig = (oc.get('t'), oc.get('zone') or oc.get('provider'), _norm_str(_node_label(oc)))
            if nsig == osig:
                uid = str(nc.get('id') or oc.get('id') or '').strip() or _alloc_unique_id(_node_label(nc), used_ids, prefix='zone')
                matched_old.add(oi)
                matched_new.add(ni)
                merged.append((oc, nc, uid))
                if oc.get('id'):
                    old_c_map[str(oc['id'])] = uid
                if nc.get('id'):
                    new_c_map[str(nc['id'])] = uid
                break

    for ni, nc in enumerate(new_containers):
        if ni in matched_new:
            continue
        uid = str(nc.get('id') or '').strip() or _alloc_unique_id(_node_label(nc), used_ids, prefix='zone')
        merged.append((None, nc, uid))
        if nc.get('id'):
            new_c_map[str(nc['id'])] = uid

    for oi, oc in enumerate(old_containers):
        if oi in matched_old:
            continue
        uid = str(oc.get('id') or '').strip() or _alloc_unique_id(_node_label(oc), used_ids, prefix='zone')
        merged.append((oc, None, uid))
        if oc.get('id'):
            old_c_map[str(oc['id'])] = uid

    return merged, old_c_map, new_c_map


def _merge_containers(
    old_containers: list[dict[str, Any]],
    new_containers: list[dict[str, Any]],
    old_nodes: list[dict[str, Any]],
    new_nodes: list[dict[str, Any]],
    old_id_map: dict[str, str],
    new_id_map: dict[str, str],
    kept_node_ids: set[str],
    used_ids: set[str],
    use_auto_layout: bool,
    *,
    pre_matched: tuple[
        list[tuple[dict[str, Any] | None, dict[str, Any] | None, str]],
        dict[str, str],
        dict[str, str],
    ] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Match & merge frames/cloudzones, preserving nesting and unioning `contains` members.

    Returns `(emitted_containers, max_nesting_depth)`.
    """
    if not old_containers and not new_containers:
        return [], 0

    if pre_matched is not None:
        merged, old_c_map, new_c_map = pre_matched
    else:
        merged, old_c_map, new_c_map = _match_containers(old_containers, new_containers, used_ids)

    full_old_map = dict(old_id_map, **old_c_map)
    full_new_map = dict(new_id_map, **new_c_map)
    all_c_ids = {uid for _, _, uid in merged}

    # Build provisional containers with unioned contains
    provisional: list[tuple[str, dict[str, Any], list[str], str]] = []
    for oc, nc, uid in merged:
        base = copy.deepcopy(nc if nc is not None else oc)
        assert base is not None
        base['id'] = uid

        if oc is None:
            status = 'added'
        elif nc is None:
            status = 'removed'
        else:
            old_t = _norm_str(_node_label(oc))
            new_t = _norm_str(_node_label(nc))
            old_z = _norm_str(oc.get('zone') or oc.get('provider'))
            new_z = _norm_str(nc.get('zone') or nc.get('provider'))
            status = 'modified' if (old_t != new_t or old_z != new_z) else 'unchanged'

        old_kids: list[str] = []
        if oc is not None:
            if isinstance(oc.get('contains'), list):
                old_kids = [full_old_map.get(str(k), str(k)) for k in oc['contains'] if isinstance(k, str)]
            elif use_auto_layout:
                old_kids = _infer_geometric_contains(oc, old_nodes, old_id_map)

        new_kids: list[str] = []
        if nc is not None:
            if isinstance(nc.get('contains'), list):
                new_kids = [full_new_map.get(str(k), str(k)) for k in nc['contains'] if isinstance(k, str)]
            elif use_auto_layout:
                new_kids = _infer_geometric_contains(nc, new_nodes, new_id_map)

        union_kids: list[str] = []
        for k in new_kids + old_kids:
            if k != uid and k not in union_kids and (k in kept_node_ids or k in all_c_ids):
                union_kids.append(k)

        provisional.append((uid, base, union_kids, status))

    # Prune empty containers bottom-up and guard against cycles in `contains`
    valid_c_ids: set[str] = set()
    kids_by_cid: dict[str, list[str]] = {uid: list(kids) for uid, _, kids, _ in provisional}

    # Break any cycles in container->container edges via simple DFS
    visited_c: dict[str, int] = {}

    def _break_c_cycles(cid: str) -> None:
        visited_c[cid] = 1
        clean_kids: list[str] = []
        for k in kids_by_cid.get(cid, []):
            if k in kids_by_cid:
                if visited_c.get(k) == 1:
                    continue  # drop cycle edge
                if visited_c.get(k, 0) == 0:
                    _break_c_cycles(k)
            clean_kids.append(k)
        kids_by_cid[cid] = clean_kids
        visited_c[cid] = 2

    for uid, _, _, _ in provisional:
        if visited_c.get(uid, 0) == 0:
            _break_c_cycles(uid)

    # Iteratively keep containers that have at least one kept node or kept child container
    changed = True
    while changed:
        changed = False
        for uid, base, _, _ in provisional:
            if uid in valid_c_ids:
                continue
            filtered = [k for k in kids_by_cid[uid] if k in kept_node_ids or k in valid_c_ids]
            if filtered or (not use_auto_layout and not base.get('contains') and all(k in base for k in ('x', 'y', 'w', 'h'))):
                valid_c_ids.add(uid)
                changed = True

    # Compute depth for header clearance calculation
    depth_cache: dict[str, int] = {}

    def _depth(cid: str) -> int:
        if cid in depth_cache:
            return depth_cache[cid]
        child_c = [k for k in kids_by_cid.get(cid, []) if k in valid_c_ids]
        d = 1 + max((_depth(k) for k in child_c), default=0)
        depth_cache[cid] = d
        return d

    # Detect overlapping sibling frames (sharing direct node members) so we keep transparent fill
    direct_counts: dict[str, int] = {}
    for uid, _, _, _ in provisional:
        if uid not in valid_c_ids:
            continue
        for k in kids_by_cid[uid]:
            if k in kept_node_ids:
                direct_counts[k] = direct_counts.get(k, 0) + 1
    has_overlap = any(cnt > 1 for cnt in direct_counts.values())

    emitted: list[dict[str, Any]] = []
    max_depth = 0
    for uid, base, _, status in provisional:
        if uid not in valid_c_ids:
            continue
        filtered = [k for k in kids_by_cid[uid] if k in kept_node_ids or k in valid_c_ids]
        if use_auto_layout:
            for rk in _STRIP_LAYOUT_CONTAINER_KEYS:
                base.pop(rk, None)
            if not filtered:
                continue
            base['contains'] = filtered
        elif filtered:
            base['contains'] = filtered
            for rk in ('x', 'y', 'w', 'h'):
                base.pop(rk, None)

        max_depth = max(max_depth, _depth(uid))

        # Apply clean diff status styling (keeps <= 3 total accent colors!)
        base.pop('tag', None)
        base.pop('tags', None)
        base.pop('subColor', None)
        base.pop('titleColor', None)
        if status == 'added':
            base['color'] = 'node'
            base['dashed'] = True
            base['sub'] = '+ ADD' if not base.get('sub') else f"+ ADD · {base['sub']}"
            base['subColor'] = 'node'
        elif status == 'removed':
            base['color'] = 'err'
            base['dashed'] = True
            base['sub'] = '- DEL' if not base.get('sub') else f"- DEL · {base['sub']}"
            base['subColor'] = 'err'
        elif status == 'modified':
            base['color'] = 'warn'
            base['dashed'] = True
            base['sub'] = '~ MOD' if not base.get('sub') else f"~ MOD · {base['sub']}"
            base['subColor'] = 'ink'
        else:
            base['color'] = 'muted'
            base['dashed'] = True

        if has_overlap:
            base.pop('fill', None)
        else:
            base['fill'] = 'soft'

        emitted.append(base)

    return emitted, max_depth


# ═══════════════════════════ VISUAL DIFF STYLING ═══════════════════════════

def _est_text_w(txt: str, sz: int = 16) -> float:
    if not txt:
        return 0.0
    return max(
        (sum(0.66 if ch.isupper() else 0.54 for ch in line) for line in str(txt).split('\n')),
        default=0.0,
    ) * sz


def _is_below_label_elem(e: dict[str, Any]) -> bool:
    t = e.get('t')
    if t == 'node' and e.get('preset'):
        _, entry = VC.resolve_preset(e['preset'])
        if entry:
            fam, _dw, _dh, _dl, props, _grp = entry
            if fam in _BELOW_LABEL_FAMILIES:
                return True
            if fam == 'gateway' and props.get('kind') != 'gateway':
                return True
        return False
    return t in _BELOW_LABEL_FAMILIES or (t == 'gateway' and e.get('kind') != 'gateway')


def _resolve_shape_family(e: dict[str, Any]) -> str:
    t = str(e.get('t') or '').lower()
    if t == 'node' and e.get('preset'):
        _, entry = VC.resolve_preset(e['preset'])
        if entry:
            return str(entry[0]).lower()
    return t


def _pick_diff_tag_pos(e: dict[str, Any]) -> str:
    """Choose a non-colliding tag corner/edge for the diff status badge."""
    t = e.get('t')
    fam = _resolve_shape_family(e)
    if t == 'k8s':
        # `m_k8s` places kind pill at top-left, icon/glyph top-right, replicas bottom-right
        return 'bl'
    if fam in ('queue', 'pipe') or e.get('labelPos') == 'above':
        # `queue` and `pipe` render their label above the top-left rail; icon sits bottom-right
        return 'bl'
    if t == 'c4' and e.get('badge'):
        return 'bl'
    if t == 'entity':
        return 'tl'
    return 'tl'


def _concise_delta_note(changes: list[str], max_len: int = 24) -> str:
    if not changes:
        return ''
    joined = ', '.join(changes[:2])
    if len(joined) <= max_len:
        return joined
    first = changes[0]
    if len(first) <= max_len:
        return first
    return _short(first, max_len)


def _normalize_existing_tags(e: dict[str, Any], *, muted: bool = False) -> list[dict[str, Any]]:
    raw_tags: list[Any] = []
    if e.get('tag') is not None:
        raw_tags.append(e.pop('tag'))
    if isinstance(e.get('tags'), list):
        raw_tags.extend(e.pop('tags'))
    out: list[dict[str, Any]] = []
    for item in raw_tags:
        if isinstance(item, str):
            txt = item.strip()
            if not txt or txt in _DIFF_BADGE_TEXTS:
                continue
            tdict: dict[str, Any] = {'text': txt}
        elif isinstance(item, dict):
            txt = str(item.get('text', '')).strip()
            if not txt or txt in _DIFF_BADGE_TEXTS:
                continue
            tdict = copy.deepcopy(item)
        else:
            continue
        if muted:
            tdict['color'] = 'muted'
            tdict['fill'] = 'soft'
        else:
            # Avoid introducing a 4th accent color from original tags
            if tdict.get('color') not in (None, 'node', 'err', 'warn', 'muted', 'ink'):
                tdict['color'] = 'muted'
            if tdict.get('fill') not in (None, 'node', 'err', 'warn', 'soft'):
                tdict['fill'] = 'soft'
        out.append(tdict)
    return out


def _style_node_for_diff(
    nc: NodeChange,
    *,
    annotated_fields: list[str] | None,
    use_auto_layout: bool,
) -> dict[str, Any]:
    """Produce the styled Excalidraw spec element for one `NodeChange`."""
    base = copy.deepcopy(nc.new_item if nc.new_item is not None else nc.old_item)
    assert base is not None
    base['id'] = nc.id

    if use_auto_layout:
        for rk in _STRIP_LAYOUT_NODE_KEYS:
            base.pop(rk, None)

    t = base.get('t')
    existing_tags = _normalize_existing_tags(base, muted=(nc.status == 'unchanged'))
    tag_pos = _pick_diff_tag_pos(base)

    # Clear custom textColor/titleColor/subColor that could clash with diff tints or add extra accents
    base.pop('textColor', None)
    base.pop('titleColor', None)
    base.pop('subColor', None)

    # Apply annotated fields on modified SQL/Prisma entities and ensure width fits cleanly
    if annotated_fields is not None and t == 'entity':
        base['fields'] = list(annotated_fields)
        fs = base.get('size', 16)
        mw = max([_est_text_w(base.get('name', ''), 18)] + [_est_text_w(f, fs) for f in annotated_fields])
        min_w = max(180, round(mw + 44))
        cur_w = base.get('w')
        if use_auto_layout or not isinstance(cur_w, (int, float)) or float(cur_w) < min_w:
            base['w'] = min_w

    # On `entity` in auto-layout, always guarantee `w` has safe margin for Excalidraw metrics
    if t == 'entity':
        flds = base.get('fields') or []
        fs = base.get('size', 16)
        mw = max([_est_text_w(base.get('name', ''), 18)] + [_est_text_w(f, fs) for f in flds])
        min_w = max(172, round(mw + 44))
        if not isinstance(base.get('w'), (int, float)) or float(base['w']) < min_w:
            base['w'] = min_w

    if nc.status == 'added':
        base['color'] = 'node'
        base['fill'] = 'node'
        base.pop('dashed', None)
        base.pop('dotted', None)
        tags = [{'text': '+ ADD', 'color': 'node', 'fill': 'node', 'pos': tag_pos}] + existing_tags
        base['tags'] = tags
    elif nc.status == 'removed':
        base['color'] = 'err'
        base['fill'] = 'err'
        base['dashed'] = True
        tags = [{'text': '- DEL', 'color': 'err', 'fill': 'err', 'pos': tag_pos}] + existing_tags
        base['tags'] = tags
    elif nc.status == 'modified':
        base['color'] = 'warn'
        base['fill'] = 'warn'
        delta_note = _concise_delta_note(nc.changes)
        diff_tags: list[dict[str, Any]] = [
            {'text': '~ MOD', 'color': 'warn', 'fill': 'warn', 'pos': tag_pos},
        ]
        if delta_note:
            if t == 'k8s':
                # `m_k8s` uses high-contrast `_secondary_on_fill` and requires numeric `w`/`h` when `icon` is set
                cur_sub = str(base.get('sub') or '').strip()
                if cur_sub and delta_note.lower() not in cur_sub.lower() and not delta_note.startswith('sub:'):
                    base['sub'] = f'{cur_sub} · {delta_note}' if len(cur_sub) + len(delta_note) <= 28 else delta_note
                elif not cur_sub:
                    base['sub'] = delta_note
                fs_k = base.get('size', 16)
                k_title = str(base.get('title') or base.get('text') or '')
                k_sub = str(base.get('sub') or '')
                need_w = max(168.0, _est_text_w(k_title, fs_k) + 42.0, _est_text_w(k_sub, max(13, fs_k - 3)) + 38.0)
                cur_kw = base.get('w')
                if not isinstance(cur_kw, (int, float)) or float(cur_kw) < need_w:
                    base['w'] = round(need_w, 1)
                if not isinstance(base.get('h'), (int, float)) or float(base['h']) < 80.0:
                    base['h'] = 80.0
            elif _is_below_label_elem(base) and t not in ('entity', 'box', 'ellipse', 'diamond'):
                # Below-label shapes render `sub` on `--paper` cleanly with zero fill-contrast issues
                cur_sub = str(base.get('sub') or '').strip()
                base['sub'] = f'{cur_sub} · {delta_note}' if (cur_sub and len(cur_sub) + len(delta_note) <= 26) else delta_note
            else:
                # Universal WCAG-safe compact delta pill (ink text on fill-soft, amber border)
                diff_tags.append({
                    'text': delta_note,
                    'color': 'warn',
                    'fill': 'soft',
                    'size': 13,
                    'pos': tag_pos,
                })
        base['tags'] = diff_tags + existing_tags
    else:  # unchanged
        base['color'] = 'muted'
        base['fill'] = 'soft'
        if existing_tags:
            base['tags'] = existing_tags

    # Ensure `c4` badge does not carry a 4th accent color
    if t == 'c4' and isinstance(base.get('badge'), dict):
        bdg = dict(base['badge'])
        if bdg.get('color') not in (None, 'node', 'err', 'warn', 'muted', 'ink'):
            bdg['color'] = base['color']
        if bdg.get('fill') not in (None, 'node', 'err', 'warn', 'soft'):
            bdg['fill'] = 'soft'
        base['badge'] = bdg

    return base


def _style_edge_for_diff(ec: EdgeChange, *, use_auto_layout: bool) -> dict[str, Any]:
    """Produce the styled Excalidraw spec arrow/pair for one `EdgeChange`."""
    base = copy.deepcopy(ec.new_arrow if ec.new_arrow is not None else ec.old_arrow)
    assert base is not None
    base['from'] = ec.src
    base['to'] = ec.dst

    if use_auto_layout:
        for rk in _STRIP_LAYOUT_EDGE_KEYS:
            base.pop(rk, None)

    # Clear stray accent colors from edge decorations so total accent count stays <= 3
    for ck in ('labelColor', 'stepColor', 'pillColor', 'reqColor', 'resColor'):
        base.pop(ck, None)
    if base.get('pillFill') not in (None, 'node', 'err', 'warn', 'soft'):
        base['pillFill'] = 'soft'

    is_pair = base.get('t') == 'pair'

    if ec.status == 'added':
        base['color'] = 'node'
        base['weight'] = max(float(base.get('weight', 2)), 2.5)
        if is_pair:
            base['reqColor'] = 'node'
            base['resColor'] = 'node'
            req = str(base.get('req') or '').strip()
            base['req'] = f'+ {req}' if (req and not req.startswith('+ ')) else (req or '+ ')
        else:
            lbl = str(base.get('text') or '').strip()
            if lbl:
                base['text'] = lbl if lbl.startswith('+ ') else f'+ {lbl}'
            else:
                base['text'] = '+ '
            base.setdefault('size', 15)
    elif ec.status == 'removed':
        base['color'] = 'err'
        base['dashed'] = True
        if is_pair:
            base['reqColor'] = 'err'
            base['resColor'] = 'err'
            base['reqDashed'] = True
            base['resDashed'] = True
            req = str(base.get('req') or '').strip()
            if req and not req.startswith('- '):
                base['req'] = f'- {req}'
        else:
            lbl = str(base.get('text') or '').strip()
            if lbl and not lbl.startswith('- '):
                base['text'] = f'- {lbl}'
    elif ec.status == 'modified':
        base['color'] = 'warn'
        if is_pair:
            base['reqColor'] = 'warn'
            base['resColor'] = 'warn'
        else:
            lbl = str(base.get('text') or '').strip()
            if lbl and not lbl.startswith('~ '):
                base['text'] = f'~ {lbl}'
    else:  # unchanged
        base['color'] = 'muted'
        if is_pair:
            base['reqColor'] = 'muted'
            base['resColor'] = 'muted'

    return base


# ═══════════════════════════ LAYOUT & COLLISION DETECTION ═══════════════════════════

def _spec_layout_mode(spec: dict[str, Any]) -> str | None:
    lay = spec.get('layout')
    if isinstance(lay, str):
        m = lay.strip().lower()
        return m if m in ('dag-lr', 'dag-tb', 'dag-auto', 'manual') else None
    if isinstance(lay, dict):
        m = str(lay.get('mode', 'dag-lr')).strip().lower()
        return m if m in ('dag-lr', 'dag-tb', 'dag-auto', 'manual') else None
    return None


def _estimate_manual_box(e: dict[str, Any]) -> tuple[float, float, float, float] | None:
    if not (isinstance(e.get('x'), (int, float)) and isinstance(e.get('y'), (int, float))):
        return None
    x = float(e['x'])
    y = float(e['y'])
    w = e.get('w')
    h = e.get('h')
    if not isinstance(w, (int, float)) or not isinstance(h, (int, float)):
        t = e.get('t')
        if t == 'node' and e.get('preset'):
            _, entry = VC.resolve_preset(e['preset'])
            if entry:
                w = w if isinstance(w, (int, float)) else entry[1]
                h = h if isinstance(h, (int, float)) else entry[2]
        elif t == 'entity':
            flds = e.get('fields') or []
            w = w if isinstance(w, (int, float)) else 180.0
            h = h if isinstance(h, (int, float)) else (36.0 + max(1, len(flds)) * 24.0 + 14.0)
        w = float(w) if isinstance(w, (int, float)) else 140.0
        h = float(h) if isinstance(h, (int, float)) else 64.0
    # Add small pad for diff status tags & below-labels
    return (x - 4.0, y - 16.0, x + float(w) + 4.0, y + float(h) + 12.0)


def _has_manual_collisions(nodes: list[dict[str, Any]]) -> bool:
    boxes: list[tuple[float, float, float, float]] = []
    for n in nodes:
        if any(k in n for k in VS.RELATIVE_KEYS):
            return True
        b = _estimate_manual_box(n)
        if b is None:
            return True
        boxes.append(b)
    for i in range(len(boxes)):
        ax0, ay0, ax1, ay1 = boxes[i]
        for j in range(i + 1, len(boxes)):
            bx0, by0, bx1, by1 = boxes[j]
            if min(ax1, bx1) > max(ax0, bx0) and min(ay1, by1) > max(ay0, by0):
                return True
    return False


def _has_directed_cycle(node_ids: list[str], edges: list[tuple[str, str]]) -> bool:
    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    for u, v in edges:
        if u in adj and v in adj and u != v:
            adj[u].append(v)
    color: dict[str, int] = {nid: 0 for nid in node_ids}

    def dfs(u: str) -> bool:
        color[u] = 1
        for v in adj[u]:
            if color[v] == 1:
                return True
            if color[v] == 0 and dfs(v):
                return True
        color[u] = 2
        return False

    return any(color[n] == 0 and dfs(n) for n in node_ids)


# ═══════════════════════════ CORE DIFF ENGINE ═══════════════════════════

def diff_specs(
    old_spec: dict[str, Any],
    new_spec: dict[str, Any],
    *,
    title: str | None = None,
    hide_unchanged: bool = False,
    layout: str | None = None,
) -> DiffResult:
    """Compare two Excalidraw diagram specs and build a color-coded diff spec + summary."""
    if not isinstance(old_spec, dict) or not isinstance(new_spec, dict):
        raise ValueError('old_spec and new_spec must both be spec dicts')

    old_flat = _flatten_spec_elements(old_spec.get('elements') or [])
    new_flat = _flatten_spec_elements(new_spec.get('elements') or [])

    old_nodes = [e for e in old_flat if _is_arch_node(e)]
    new_nodes = [e for e in new_flat if _is_arch_node(e)]
    old_edges = _expand_edges([e for e in old_flat if _is_edge(e)])
    new_edges = _expand_edges([e for e in new_flat if _is_edge(e)])
    old_containers = [e for e in old_flat if _is_container(e)]
    new_containers = [e for e in new_flat if _is_container(e)]

    node_changes, old_id_map, new_id_map, annotated_fields_by_id = _match_nodes(old_nodes, new_nodes)
    valid_node_ids = {nc.id for nc in node_changes}

    used_ids: set[str] = set(valid_node_ids)
    for c in old_containers + new_containers:
        if isinstance(c.get('id'), str) and c['id'].strip():
            used_ids.add(c['id'].strip())

    # Match containers BEFORE edges so arrows targeting frames/cloudzones/k8s/c4/composite-states are preserved
    merged_containers, old_c_map, new_c_map = _match_containers(old_containers, new_containers, used_ids)
    valid_container_ids = {uid for _, _, uid in merged_containers}
    endpoint_old_map = dict(old_id_map, **old_c_map)
    endpoint_new_map = dict(new_id_map, **new_c_map)
    valid_endpoint_ids = valid_node_ids | valid_container_ids

    edge_changes = _match_edges(old_edges, new_edges, endpoint_old_map, endpoint_new_map, valid_endpoint_ids)

    summary = DiffSummary(
        added_nodes=sum(1 for nc in node_changes if nc.status == 'added'),
        removed_nodes=sum(1 for nc in node_changes if nc.status == 'removed'),
        modified_nodes=sum(1 for nc in node_changes if nc.status == 'modified'),
        unchanged_nodes=sum(1 for nc in node_changes if nc.status == 'unchanged'),
        added_edges=sum(1 for ec in edge_changes if ec.status == 'added'),
        removed_edges=sum(1 for ec in edge_changes if ec.status == 'removed'),
        modified_edges=sum(1 for ec in edge_changes if ec.status == 'modified'),
        unchanged_edges=sum(1 for ec in edge_changes if ec.status == 'unchanged'),
        node_changes=node_changes,
        edge_changes=edge_changes,
    )

    # Determine which nodes & edges are emitted when `hide_unchanged=True`
    if hide_unchanged:
        keep_ids: set[str] = {nc.id for nc in node_changes if nc.status != 'unchanged'}
        keep_container_ids: set[str] = set()
        # Keep immediate neighbor context for every changed edge
        for ec in edge_changes:
            if ec.status != 'unchanged':
                for ep in (ec.src, ec.dst):
                    if ep in valid_node_ids:
                        keep_ids.add(ep)
                    elif ep in valid_container_ids:
                        keep_container_ids.add(ep)
        # Retain member nodes of any container connected to a changed edge so the container stays non-empty
        if keep_container_ids:
            c_members: dict[str, list[str]] = {}
            for oc, nc, uid in merged_containers:
                kids: list[str] = []
                if nc is not None and isinstance(nc.get('contains'), list):
                    kids.extend(endpoint_new_map.get(str(k), str(k)) for k in nc['contains'] if isinstance(k, str))
                if oc is not None and isinstance(oc.get('contains'), list):
                    kids.extend(endpoint_old_map.get(str(k), str(k)) for k in oc['contains'] if isinstance(k, str))
                c_members[uid] = kids
            stack = list(keep_container_ids)
            seen_c = set(keep_container_ids)
            while stack:
                cid = stack.pop()
                for k in c_members.get(cid, []):
                    if k in valid_node_ids:
                        keep_ids.add(k)
                    elif k in valid_container_ids and k not in seen_c:
                        seen_c.add(k)
                        stack.append(k)
        emitted_ncs = [nc for nc in node_changes if nc.id in keep_ids]
    else:
        keep_ids = set(valid_node_ids)
        emitted_ncs = list(node_changes)

    # Decide layout mode: auto-DAG vs preserved explicit coordinates
    old_lm = _spec_layout_mode(old_spec)
    new_lm = _spec_layout_mode(new_spec)
    raw_probe_nodes = [
        (nc.new_item if nc.new_item is not None else nc.old_item)
        for nc in emitted_ncs
        if (nc.new_item is not None or nc.old_item is not None)
    ]

    if layout is not None:
        lay_str = str(layout).strip().lower()
        if lay_str not in ('dag-lr', 'dag-tb', 'dag-auto', 'manual'):
            raise ValueError(f"Unsupported layout '{layout}'. Use: dag-lr, dag-tb, dag-auto, or manual")
        use_auto_layout = lay_str in ('dag-lr', 'dag-tb', 'dag-auto')
        target_layout = lay_str
    elif old_lm in ('dag-lr', 'dag-tb', 'dag-auto') or new_lm in ('dag-lr', 'dag-tb', 'dag-auto'):
        use_auto_layout = True
        if new_lm in ('dag-lr', 'dag-tb', 'dag-auto'):
            target_layout = new_lm
        else:
            target_layout = old_lm
    elif hide_unchanged or not raw_probe_nodes or _has_manual_collisions(raw_probe_nodes):
        use_auto_layout = True
        target_layout = 'dag-lr'
    else:
        use_auto_layout = False
        target_layout = 'manual'

    # Merge containers/frames/zones
    emitted_containers, max_c_depth = _merge_containers(
        old_containers,
        new_containers,
        old_nodes,
        new_nodes,
        old_id_map,
        new_id_map,
        keep_ids,
        used_ids,
        use_auto_layout=use_auto_layout,
        pre_matched=(merged_containers, old_c_map, new_c_map),
    )

    emitted_endpoint_ids = {nc.id for nc in emitted_ncs} | {
        str(c['id']) for c in emitted_containers if isinstance(c.get('id'), str) and c['id']
    }
    emitted_ecs = [
        ec for ec in edge_changes
        if ec.src in emitted_endpoint_ids and ec.dst in emitted_endpoint_ids
    ]

    # Build styled nodes & edges
    styled_nodes = [
        _style_node_for_diff(
            nc,
            annotated_fields=annotated_fields_by_id.get(nc.id),
            use_auto_layout=use_auto_layout,
        )
        for nc in emitted_ncs
    ]
    styled_edges = [
        _style_edge_for_diff(ec, use_auto_layout=use_auto_layout)
        for ec in emitted_ecs
    ]

    # Fallback placeholder when `hide_unchanged=True` and there are 0 changes
    if not styled_nodes:
        placeholder_id = _alloc_unique_id('no_changes', used_ids, prefix='diff')
        placeholder: dict[str, Any] = {
            't': 'box',
            'id': placeholder_id,
            'text': 'No architectural changes',
            'w': 260,
            'h': 60,
            'color': 'muted',
            'fill': 'soft',
        }
        if not use_auto_layout:
            placeholder['x'] = 40
            placeholder['y'] = 100
        styled_nodes.append(placeholder)

    # Header title + summary subtitle
    base_title = (
        title.strip()
        if isinstance(title, str) and title.strip()
        else (
            str(new_spec.get('title') or old_spec.get('title') or '').strip()
            or 'Architecture Diff'
        )
    )
    if not title and base_title != 'Architecture Diff' and 'diff' not in base_title.lower():
        header_title = f'Architecture Diff: {base_title}'
    else:
        header_title = base_title
    summary_subtitle = f'{header_title}: {summary.headline()}' if header_title == 'Architecture Diff' else summary.headline()
    caption_line = f'{header_title} — {summary.headline()}'

    title_id = _alloc_unique_id('_diff_title', used_ids, prefix='diff')
    sub_id = _alloc_unique_id('_diff_sub', used_ids, prefix='diff')
    legend_id = _alloc_unique_id('_diff_legend', used_ids, prefix='diff')

    legend_items: list[dict[str, Any]] = [
        {'kind': 'box', 'color': 'node', 'fill': 'node', 'label': '+ Added'},
        {'kind': 'box', 'color': 'err', 'fill': 'err', 'dashed': True, 'label': '- Removed'},
        {'kind': 'box', 'color': 'warn', 'fill': 'warn', 'label': '~ Modified'},
        {'kind': 'box', 'color': 'muted', 'fill': 'soft', 'label': 'Unchanged'},
    ]
    legend_el: dict[str, Any] = {
        't': 'legend',
        'id': legend_id,
        'dir': 'x',
        'box': True,
        'size': 14,
        'gap': 22,
        'items': legend_items,
    }

    if use_auto_layout:
        pad = 24.0
        has_cycle = _has_directed_cycle(
            [n['id'] for n in styled_nodes if n.get('id')],
            [(e['from'], e['to']) for e in styled_edges],
        )
        # Guarantee clear vertical space above all nested frames, tags, and potential u-top back-edges
        top_clearance = 72.0 * max_c_depth + (64.0 if has_cycle else 24.0)
        title_y = round(pad - top_clearance - 74.0, 1)
        hdr_x = round(pad - 26.0 * max_c_depth, 1)
    else:
        boxes = [_estimate_manual_box(n) for n in styled_nodes]
        valid_boxes = [b for b in boxes if b is not None]
        # Also include container bounds if explicit
        for c in emitted_containers:
            if all(isinstance(c.get(k), (int, float)) for k in ('x', 'y', 'w', 'h')):
                valid_boxes.append((float(c['x']), float(c['y']), float(c['x']) + float(c['w']), float(c['y']) + float(c['h'])))
        min_x = min((b[0] for b in valid_boxes), default=24.0)
        min_y = min((b[1] for b in valid_boxes), default=80.0)
        max_y = max((b[3] for b in valid_boxes), default=240.0)
        hdr_x = round(min_x, 1)
        title_y = round(min_y - 96.0 - 64.0 * max_c_depth, 1)
        legend_el['x'] = round(min_x, 1)
        legend_el['y'] = round(max_y + 48.0 + 36.0 * max_c_depth, 1)

    header_els: list[dict[str, Any]] = [
        {'t': 'text', 'id': title_id, 'x': hdr_x, 'y': title_y, 'text': header_title, 'size': 22, 'color': 'ink'},
        {'t': 'text', 'id': sub_id, 'x': hdr_x, 'y': round(title_y + 36.0, 1), 'text': summary_subtitle, 'size': 15, 'color': 'muted'},
    ]

    # Assemble schema-valid spec
    out_elements: list[dict[str, Any]] = []
    out_elements.extend(header_els)
    out_elements.extend(emitted_containers)
    out_elements.extend(styled_nodes)
    out_elements.extend(styled_edges)
    out_elements.append(legend_el)

    out_spec: dict[str, Any] = {
        'title': header_title,
        'caption': caption_line,
        'elements': out_elements,
    }

    # Inherit safe top-level metadata (`strategy`, `style`, `palette`, `elbow`)
    strat = new_spec.get('strategy') or old_spec.get('strategy')
    if strat in _vc.STRATEGIES:
        out_spec['strategy'] = strat
    else:
        out_spec['strategy'] = 'architecture'

    for opt_k in ('style', 'iconStyle'):
        val = new_spec.get(opt_k) or old_spec.get(opt_k)
        if val is not None:
            out_spec[opt_k] = val

    # Sanitize `palette`: allow only built-in palette names or inline dicts (never arbitrary host paths)
    def _safe_palette(raw_pal: Any) -> str | dict[str, Any] | None:
        if isinstance(raw_pal, dict):
            return copy.deepcopy(raw_pal)
        if isinstance(raw_pal, str):
            s = raw_pal.strip()
            if s in VS.PALETTES:
                return s
        return None

    safe_pal = _safe_palette(new_spec.get('palette'))
    if safe_pal is None:
        safe_pal = _safe_palette(old_spec.get('palette'))
    if safe_pal is not None:
        out_spec['palette'] = safe_pal

    if len(styled_nodes) >= 5 or any(n.get('t') == 'entity' for n in styled_nodes):
        out_spec['target'] = 'wide'
    elif new_spec.get('target') in _vc.TARGETS:
        out_spec['target'] = new_spec['target']

    if use_auto_layout:
        out_spec['layout'] = target_layout
        base_rg = max(
            float(new_spec.get('layoutRankGap') or 0),
            float(old_spec.get('layoutRankGap') or 0),
            116.0,
        )
        base_ng = max(
            float(new_spec.get('layoutGap') or 0),
            float(old_spec.get('layoutGap') or 0),
            64.0,
        )
        out_spec['layoutRankGap'] = round(base_rg, 1)
        out_spec['layoutGap'] = round(base_ng, 1)

    return DiffResult(spec=out_spec, summary=summary)


# ═══════════════════════════ SPEC / IMPORTER LOADING ═══════════════════════════

def _is_external_json_format(obj: dict[str, Any]) -> str | None:
    """Detect whether a parsed JSON dict is OpenAPI, Terraform, or K8s (NOT a ve spec)."""
    if 'openapi' in obj or 'swagger' in obj:
        return 'openapi'
    if (
        ('terraform_version' in obj or 'format_version' in obj)
        and any(k in obj for k in ('values', 'planned_values', 'prior_state', 'configuration', 'resource_changes'))
    ):
        return 'terraform'
    if (
        (isinstance(obj.get('values'), dict) and 'root_module' in obj['values'])
        or (isinstance(obj.get('planned_values'), dict) and 'root_module' in obj['planned_values'])
    ):
        return 'terraform'
    if 'apiVersion' in obj and 'kind' in obj:
        return 'k8s'
    if isinstance(obj.get('paths'), dict) and any(k in obj for k in ('info', 'components', 'definitions')):
        return 'openapi'
    return None


def _normalize_ve_spec_dict(obj: dict[str, Any], *, src_path: pathlib.Path | None = None) -> dict[str, Any] | None:
    """Recognize a native ve spec dict (or simplified components/arrows dict) and normalize it."""
    if 'elements' in obj and isinstance(obj['elements'], list):
        if obj.get('extends') and src_path is not None and src_path.is_file():
            resolved = copy.deepcopy(obj)
            resolved['elements'] = _vc.nap(src_path, preloaded=obj)
            resolved.pop('extends', None)
            resolved.pop('remove', None)
            resolved.pop('dimBase', None)
            return resolved
        return copy.deepcopy(obj)
    if 'extends' in obj and isinstance(obj['extends'], str):
        if src_path is not None and src_path.is_file():
            resolved = copy.deepcopy(obj)
            resolved['elements'] = _vc.nap(src_path, preloaded=obj)
            resolved.pop('extends', None)
            resolved.pop('remove', None)
            resolved.pop('dimBase', None)
            return resolved
        return copy.deepcopy(obj)
    # Simplified architecture JSON with `components` / `nodes` + `arrows` / `edges`
    if isinstance(obj.get('components'), list) or isinstance(obj.get('arrows'), list):
        els: list[dict[str, Any]] = []
        for comp in obj.get('components') or []:
            if isinstance(comp, dict):
                c = copy.deepcopy(comp)
                c.setdefault('t', 'box')
                els.append(c)
        for arr in obj.get('arrows') or []:
            if isinstance(arr, dict):
                a = copy.deepcopy(arr)
                a.setdefault('t', 'arrow')
                els.append(a)
        out: dict[str, Any] = {'elements': els}
        for k in ('title', 'caption', 'strategy', 'layout', 'style', 'target', 'palette'):
            if k in obj:
                out[k] = obj[k]
        return out
    return None


def parse_spec_or_import(
    text: str,
    *,
    filename: str | None = None,
    fmt: str | None = None,
    src_path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Parse raw text as either a native ve JSON spec or any `ve_importers` source format."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f'Input source is empty{f" ({filename})" if filename else ""}')

    norm_fmt = str(fmt).strip().lower() if fmt is not None else None
    stripped = text.lstrip()

    # Explicit native spec JSON mode
    if norm_fmt in ('json', 'spec', 've'):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as ex:
            raise ValueError(f'Invalid JSON spec{f" ({filename})" if filename else ""}: {ex}') from ex
        if not isinstance(obj, dict):
            raise ValueError('JSON spec root must be an object')
        norm = _normalize_ve_spec_dict(obj, src_path=src_path)
        if norm is None:
            raise ValueError('JSON object is not a valid ve spec (missing "elements")')
        return norm

    # Auto-detect native JSON spec vs external JSON formats (OpenAPI, Terraform, K8s)
    if norm_fmt in (None, '', 'auto') and stripped.startswith('{'):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            ext_fmt = _is_external_json_format(obj)
            if ext_fmt is not None:
                try:
                    return VI.import_source(text, fmt=ext_fmt, filename=filename)
                except _vc.Loi as ex:
                    raise ValueError(str(ex)) from ex
            norm = _normalize_ve_spec_dict(obj, src_path=src_path)
            if norm is not None:
                return norm

    # Delegate to `ve_importers.import_source`
    eff_fmt = norm_fmt if norm_fmt else 'auto'
    try:
        return VI.import_source(text, fmt=eff_fmt, filename=filename)
    except _vc.Loi as ex:
        raise ValueError(str(ex)) from ex


def load_spec_or_import(path: str | pathlib.Path, *, fmt: str | None = None) -> dict[str, Any]:
    """Load a `.json` ve spec directly OR auto-import via `ve_importers.import_source`.

    Inspects JSON structure so OpenAPI and Terraform `show -json` `.json` files
    are routed to their dedicated importers rather than misread as ve specs.
    """
    p = pathlib.Path(path)
    if not p.is_file():
        raise FileNotFoundError(f'File not found: {p}')
    text = p.read_text(encoding='utf-8')
    return parse_spec_or_import(text, filename=str(p), fmt=fmt, src_path=p.resolve())


def diff_files(
    old_path: str | pathlib.Path,
    new_path: str | pathlib.Path,
    *,
    fmt: str | None = None,
    title: str | None = None,
    hide_unchanged: bool = False,
    layout: str | None = None,
) -> DiffResult:
    """Load two files (native specs or any supported importer format) and diff them."""
    op = pathlib.Path(old_path)
    np = pathlib.Path(new_path)
    old_spec = load_spec_or_import(op, fmt=fmt)
    new_spec = load_spec_or_import(np, fmt=fmt)
    eff_title = title or f'Architecture Diff: {op.name} → {np.name}'
    return diff_specs(
        old_spec,
        new_spec,
        title=eff_title,
        hide_unchanged=hide_unchanged,
        layout=layout,
    )


# ═══════════════════════════ GIT DIFF INTEGRATION (HARDENED) ═══════════════════════════

_GIT_REF_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9._/^~-]*$')
_WIN_DRIVE_RE = re.compile(r'^[A-Za-z]:')


def _has_control_chars(s: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in s)


def _validate_git_ref(ref: str, *, role: str = 'ref') -> str:
    """Strictly validate a git revision to prevent option/command/revspec injection."""
    if not isinstance(ref, str) or not ref:
        raise ValueError(f'Invalid git {role}: must be a non-empty string')
    if _has_control_chars(ref):
        raise ValueError(f'Invalid git {role}: contains control or NUL characters')
    if ref != ref.strip() or any(ch.isspace() for ch in ref):
        raise ValueError(f'Invalid git {role} {ref!r}: whitespace is not allowed')
    if ref.startswith('-'):
        raise ValueError(f'Invalid git {role} {ref!r}: refs starting with "-" are forbidden')
    if ':' in ref or '..' in ref or '//' in ref or '@{' in ref:
        raise ValueError(f'Invalid git {role} {ref!r}: forbidden revspec syntax')
    if ref.endswith('.') or ref.endswith('/') or ref.endswith('.lock'):
        raise ValueError(f'Invalid git {role} {ref!r}: invalid trailing ref sequence')
    if not _GIT_REF_RE.fullmatch(ref):
        raise ValueError(f'Invalid git {role} {ref!r}: contains disallowed characters')
    return ref


def _validate_git_path(rel_path: str) -> str:
    """Strictly validate a repository-relative POSIX path for `git show <rev>:<rel_path>`."""
    if not isinstance(rel_path, str) or not rel_path:
        raise ValueError('Invalid git path: must be a non-empty string')
    if _has_control_chars(rel_path):
        raise ValueError('Invalid git path: contains control or NUL characters')
    if rel_path.startswith('-'):
        raise ValueError(f'Invalid git path {rel_path!r}: paths starting with "-" are forbidden')
    if '\\' in rel_path:
        raise ValueError(f'Invalid git path {rel_path!r}: backslashes are not allowed; use POSIX "/"')
    if rel_path.startswith('/') or _WIN_DRIVE_RE.match(rel_path):
        raise ValueError(f'Invalid git path {rel_path!r}: absolute paths are forbidden')
    parts = [seg for seg in rel_path.split('/') if seg != '']
    if not parts:
        raise ValueError(f'Invalid git path {rel_path!r}: path resolves to empty')
    if any(seg == '..' for seg in parts):
        raise ValueError(f'Invalid git path {rel_path!r}: parent traversal ".." is forbidden')
    # Normalize benign leading "./" segments if any, preserving clean relative POSIX path
    cleaned = [seg for seg in parts if seg != '.']
    if not cleaned:
        raise ValueError(f'Invalid git path {rel_path!r}: path resolves to empty')
    return '/'.join(cleaned)


def parse_git_diff_arg(arg: str) -> tuple[str, str, str]:
    """Parse shorthand `<rev_a>..<rev_b>:<rel_path>` (e.g. `main..HEAD:docker-compose.yml`).

    Validates all three components strictly and raises `ValueError` on malformed or unsafe inputs.
    """
    if not isinstance(arg, str) or not arg.strip():
        raise ValueError('Git diff argument must be a non-empty string like "main..HEAD:docker-compose.yml"')
    if _has_control_chars(arg):
        raise ValueError('Git diff argument contains control or NUL characters')
    if ':' not in arg:
        raise ValueError(
            f'Invalid git diff argument {arg!r}: expected "<rev_a>..<rev_b>:<rel_path>"'
        )
    rev_range, rel_path = arg.split(':', 1)
    if '...' in rev_range:
        rev_a, rev_b = rev_range.split('...', 1)
    elif '..' in rev_range:
        rev_a, rev_b = rev_range.split('..', 1)
    else:
        raise ValueError(
            f'Invalid git diff range {rev_range!r}: expected "<rev_a>..<rev_b>:<rel_path>"'
        )
    return (
        _validate_git_ref(rev_a, role='rev_a'),
        _validate_git_ref(rev_b, role='rev_b'),
        _validate_git_path(rel_path),
    )


_GIT_SHOW_TIMEOUT_S = 30
_MAX_GIT_BLOB_BYTES = 16 * 1024 * 1024  # 16 MiB
_MAX_GIT_EXTENDS_DEPTH = 8


def _filter_removed_elements(els: list[Any], remove_ids: set[str]) -> list[Any]:
    """Recursively remove elements matching `remove_ids` across nested `group`/`row`/`col` wrappers."""
    kept: list[Any] = []
    for item in els:
        if not isinstance(item, dict):
            continue
        if item.get('id') in remove_ids:
            continue
        if item.get('t') in ('group', 'row', 'col') and isinstance(item.get('elements'), list):
            cp = copy.deepcopy(item)
            cp['elements'] = _filter_removed_elements(cp['elements'], remove_ids)
            kept.append(cp)
        else:
            kept.append(item)
    return kept


def _resolve_git_spec_extends(
    spec: dict[str, Any],
    *,
    rev: str,
    rel_path: str,
    cwd: pathlib.Path | None = None,
    _seen: tuple[str, ...] = (),
    _depth: int = 0,
) -> dict[str, Any]:
    """Recursively resolve repo-relative `extends` in a git-loaded JSON spec via `_git_show`.

    Validates every normalized parent path with `_validate_git_path` (preventing escapes
    outside the repository root), enforces a recursion depth cap (`_MAX_GIT_EXTENDS_DEPTH`),
    and rejects circular `extends` chains.
    """
    if not isinstance(spec, dict) or not spec.get('extends'):
        return spec
    if _depth >= _MAX_GIT_EXTENDS_DEPTH:
        raise ValueError(
            f'extends chain in {rev}:{rel_path} exceeds maximum depth of {_MAX_GIT_EXTENDS_DEPTH}'
        )

    raw_ext = spec['extends']
    if not isinstance(raw_ext, str) or not raw_ext.strip():
        raise ValueError(f'Invalid extends path in {rev}:{rel_path}')
    if _has_control_chars(raw_ext) or '\\' in raw_ext or raw_ext.startswith('/') or _WIN_DRIVE_RE.match(raw_ext):
        raise ValueError(f'Unsafe extends path {raw_ext!r} in {rev}:{rel_path}')

    base_dir = posixpath.dirname(rel_path)
    joined = posixpath.join(base_dir, raw_ext.strip()) if base_dir else raw_ext.strip()
    norm_ext = posixpath.normpath(joined)
    safe_ext = _validate_git_path(norm_ext)

    cur_seen = _seen + (rel_path,)
    if safe_ext in cur_seen:
        raise ValueError(f'Circular extends detected in {rev}:{rel_path} -> {safe_ext}')

    base_text = _git_show(rev, safe_ext, cwd=cwd)
    try:
        base_raw = json.loads(base_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f'Invalid JSON in extends target {rev}:{safe_ext}: {exc}') from exc
    if not isinstance(base_raw, dict):
        raise ValueError(f'extends target {rev}:{safe_ext} must be a JSON object')

    base_resolved = _resolve_git_spec_extends(
        base_raw,
        rev=rev,
        rel_path=safe_ext,
        cwd=cwd,
        _seen=cur_seen,
        _depth=_depth + 1,
    )

    base_els = copy.deepcopy(base_resolved.get('elements') or [])
    child_els = copy.deepcopy(spec.get('elements') or [])
    remove_ids = {str(x) for x in (spec.get('remove') or []) if isinstance(x, str)}
    if remove_ids:
        base_els = _filter_removed_elements(base_els, remove_ids)
    if spec.get('dimBase', True):
        base_els = [{'t': 'group', 'dim': True, 'elements': base_els}]

    merged = copy.deepcopy(spec)
    merged['elements'] = base_els + child_els
    merged.pop('extends', None)
    merged.pop('remove', None)
    merged.pop('dimBase', None)
    for meta_k in ('layout', 'layoutGap', 'layoutRankGap', 'strategy', 'style', 'palette', 'target', 'iconStyle'):
        if meta_k not in merged and meta_k in base_resolved:
            merged[meta_k] = copy.deepcopy(base_resolved[meta_k])
    return merged


def _git_show(rev: str, rel_path: str, *, cwd: pathlib.Path | None = None) -> str:
    """Safely read `<rev>:<rel_path>` via `git show` with `shell=False`, timeout, and size cap."""
    safe_rev = _validate_git_ref(rev, role='rev')
    safe_path = _validate_git_path(rel_path)
    try:
        proc = subprocess.run(
            ['git', 'show', f'{safe_rev}:{safe_path}'],
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            check=False,
            shell=False,
            timeout=_GIT_SHOW_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f'git show {safe_rev}:{safe_path} timed out after {_GIT_SHOW_TIMEOUT_S}s') from exc
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or '').strip()
        raise ValueError(f'git show {safe_rev}:{safe_path} failed (exit {proc.returncode}): {err_msg}')
    out = proc.stdout or ''
    if len(out.encode('utf-8', errors='replace')) > _MAX_GIT_BLOB_BYTES:
        raise ValueError(
            f'git show {safe_rev}:{safe_path} exceeds maximum blob size ({_MAX_GIT_BLOB_BYTES} bytes)'
        )
    return out


def diff_git(
    rev_a: str,
    rev_b: str,
    rel_path: str,
    *,
    repo_dir: str | pathlib.Path | None = None,
    fmt: str | None = None,
    title: str | None = None,
    hide_unchanged: bool = False,
    layout: str | None = None,
) -> DiffResult:
    """Diff a file across two git revisions (`rev_a` vs `rev_b`) and return a `DiffResult`.

    Strictly validates `rev_a`, `rev_b`, and `rel_path` before invoking `git show`
    with `shell=False`.
    """
    safe_a = _validate_git_ref(rev_a, role='rev_a')
    safe_b = _validate_git_ref(rev_b, role='rev_b')
    safe_path = _validate_git_path(rel_path)

    cwd: pathlib.Path | None = None
    if repo_dir is not None:
        cwd = pathlib.Path(repo_dir).resolve()
        if not cwd.is_dir():
            raise ValueError(f'repo_dir does not exist or is not a directory: {repo_dir}')

    old_text = _git_show(safe_a, safe_path, cwd=cwd)
    new_text = _git_show(safe_b, safe_path, cwd=cwd)

    old_spec = parse_spec_or_import(old_text, filename=safe_path, fmt=fmt)
    new_spec = parse_spec_or_import(new_text, filename=safe_path, fmt=fmt)
    old_spec = _resolve_git_spec_extends(old_spec, rev=safe_a, rel_path=safe_path, cwd=cwd)
    new_spec = _resolve_git_spec_extends(new_spec, rev=safe_b, rel_path=safe_path, cwd=cwd)

    eff_title = title or f'Architecture Diff: {safe_path} ({safe_a}..{safe_b})'
    return diff_specs(
        old_spec,
        new_spec,
        title=eff_title,
        hide_unchanged=hide_unchanged,
        layout=layout,
    )


__all__ = [
    'NodeChange',
    'EdgeChange',
    'DiffSummary',
    'DiffResult',
    'diff_specs',
    'parse_spec_or_import',
    'load_spec_or_import',
    'diff_files',
    'parse_git_diff_arg',
    'diff_git',
]
