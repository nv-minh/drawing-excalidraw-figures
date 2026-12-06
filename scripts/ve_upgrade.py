"""Batch Repository Diagram Upgrade & Cost-Assessment Engine (`ve.py --upgrade-dir`).

Pure Python 3.11+ stdlib + sibling `ve_*` modules (zero external dependencies).

Provides:
  - `assess_upgrade_dir(repo_dir, *, out_report_dir=None, preview_render=False,
    apply_autofix=False, use_daemon=True, max_preview=20) -> dict`
  - `detect_v5_upgrade_candidates(spec) -> list[dict]`
  - `format_upgrade_report_md(report) -> str`
  - `build_upgrade_report_html(report) -> str`

Classification groups:
  - `group_a`: Clean re-render (0 schema/compile/lint errors, 0 warnings, 0 AI tokens)
  - `group_b`: Autofixable lint warnings via `ve_autofix.autofix_spec` (deterministic repair)
  - `group_c`: Manual-to-v5 upgrade candidates (raw code, trace waterfall, trapezoid funnel,
    manual 2x2 matrix, or manual-coordinate DAG architecture)
  - `group_d`: Schema, syntax, or compilation errors requiring repair

Security invariants:
  - Never follows symlinks (`os.walk(..., followlinks=False)` + `ve_fs_guard.validate_no_symlink_path`)
  - Refuses symlinked `repo_dir` / `out_report_dir` and blocked system / `$HOME` roots
  - Reads files strictly via `ve_fs_guard.open_readonly_nofollow` with 4 MiB cap
  - Writes reports & autofixed specs atomically via `ve_fs_guard.atomic_write_text_nofollow`
  - Generates CSP-hardened no-script HTML reports (`ve_svg_sanitize.HTML_CSP_META_NOSCRIPT`)
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import html as _html
import json
import math
import os
import pathlib
import re
import stat
import sys
import tempfile
from typing import Any

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)
_ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
_ENG_DIR = str(_ROOT_DIR / 'engine')
if _ENG_DIR not in sys.path:
    sys.path.insert(0, _ENG_DIR)

import theme as T  # noqa: E402
import ve_autofix as _vaf  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_dsl as _vdsl  # noqa: E402
import ve_fs_guard as _fsg  # noqa: E402
import ve_lint as _vl  # noqa: E402
import ve_schema as _vs  # noqa: E402
import ve_svg_sanitize as _svgsan  # noqa: E402
import ve_yaml as _vy  # noqa: E402


# ───────────────────────── Constants & Safety Caps ─────────────────────────

MAX_SCAN_FILES: int = 5_000
MAX_SKIPPED_SYMLINKS_RECORDED: int = 200
MAX_SPEC_BYTES: int = _vdsl.MAX_SPEC_BYTES

IGNORED_DIRS: frozenset[str] = frozenset({
    '.git',
    'node_modules',
    '.venv',
    'venv',
    '__pycache__',
    '.pytest_cache',
    'dist',
    'build',
    '.next',
    '.nuxt',
    '.cache',
    'target',
    'vendor',
    '.terraform',
    'coverage',
    '.tox',
    '.mypy_cache',
    '.ruff_cache',
    '.eggs',
    '.hg',
    '.svn',
    '.ssh',
    '.gnupg',
    '.aws',
    '.kube',
    '.docker',
    '.azure',
    '.config',
    '.secrets',
})

NON_SPEC_FILENAMES: frozenset[str] = frozenset({
    'package.json',
    'package-lock.json',
    'tsconfig.json',
    'jsconfig.json',
    'composer.json',
    'manifest.json',
    've.config.json',
    '.verc.json',
    'upgrade-report.json',
    'visual-diff-report.json',
    'tech-logos.json',
    'icons.json',
    'spec.schema.json',
    'pyproject.toml',
})

NON_SPEC_SUFFIXES: tuple[str, ...] = (
    '.labels.json',
    '.schema.json',
    '.excalidraw',
    '.excalidrawlib',
)

_COMPOSE_RE = re.compile(r'^(?:docker-)?compose(?:\.[a-z0-9_-]+)?\.ya?ml$', re.I)
_RENDERED_STEM_SUFFIX_RE = re.compile(r'(?:-step\d+)?(?:-(?:light|dark))$', re.I)
_TRACE_HINT_RE = re.compile(
    r'\b(?:\d+(?:\.\d+)?\s*(?:ms|us|ns)|span|trace|waterfall|latency|p99|p95|duration|timeout)\b',
    re.I,
)
_FUNNEL_HINT_RE = re.compile(
    r'(?:%|funnel|conversion|drop|signup|trial|visit|paid|checkout|retain|stage)',
    re.I,
)
_CODE_HINT_RE = re.compile(
    r'(?:\bdef\s+\w+\s*\(|\bfunction\s+\w+\s*\(|\bSELECT\s+.+\s+FROM\b|HTTP/1\.[01]|^(?:GET|POST|PUT|DELETE|PATCH)\s+/\S)',
    re.M,
)
_MATRIX_HINT_RE = re.compile(
    r'(?:quadrant|matrix|2x2|priority|impact|effort|urgent|important|trade-?off|decision)',
    re.I,
)
_TECH_PRESET_HINT_RE = re.compile(
    r'\b(?:postgres|postgresql|mysql|redis|kafka|nginx|docker|kubernetes|k8s|s3|aws|gcp|azure|rabbitmq|mongodb|graphql|grpc|elasticsearch|prometheus|grafana)\b',
    re.I,
)

# Reference token cost pricing (USD per 1M tokens)
INPUT_RATE_PER_1M_USD: float = 3.00
OUTPUT_RATE_PER_1M_USD: float = 15.00

_MANUAL_DAG_NODE_TYPES: frozenset[str] = frozenset({
    'box', 'ellipse', 'diamond', 'card', 'node', 'service', 'db', 'cache',
    'bucket', 'queue', 'pipe', 'gateway', 'lb', 'stack', 'window', 'cloud',
    'doc', 'person', 'monitor', 'ai', 'rack', 'net', 'eip', 'repo', 'lake',
    'ledger', 'cluster', 'bus', 'c4', 'k8s', 'uml', 'state',
})
_EDGE_TYPES: frozenset[str] = frozenset({'arrow', 'pair', 'fanout', 'fanin'})
_REL_POS_KEYS: frozenset[str] = frozenset(_vs.RELATIVE_KEYS)


class UpgradeError(ValueError):
    """Raised when `ve_upgrade` encounters invalid directories, symlink escapes, or I/O violations."""


# ───────────────────────── YAML Dump Helper (for apply_autofix on .yaml) ─────────────────────────

def _yaml_scalar_str(val: Any) -> str:
    if val is None:
        return 'null'
    if isinstance(val, bool):
        return 'true' if val else 'false'
    if isinstance(val, (int, float)):
        return repr(val)
    return json.dumps(str(val), ensure_ascii=False)


def _dump_yaml_lines(obj: Any, indent: int = 0) -> list[str]:
    pad = '  ' * indent
    if isinstance(obj, dict):
        if not obj:
            return [f'{pad}{{}}']
        lines: list[str] = []
        for k, v in obj.items():
            k_str = str(k)
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', k_str):
                k_str = json.dumps(k_str, ensure_ascii=False)
            if isinstance(v, dict) and v:
                lines.append(f'{pad}{k_str}:')
                lines.extend(_dump_yaml_lines(v, indent + 1))
            elif isinstance(v, list) and v:
                if all(not isinstance(it, (dict, list)) for it in v):
                    flow = ', '.join(_yaml_scalar_str(it) for it in v)
                    lines.append(f'{pad}{k_str}: [{flow}]')
                else:
                    lines.append(f'{pad}{k_str}:')
                    lines.extend(_dump_yaml_lines(v, indent + 1))
            elif isinstance(v, dict):
                lines.append(f'{pad}{k_str}: {{}}')
            elif isinstance(v, list):
                lines.append(f'{pad}{k_str}: []')
            else:
                lines.append(f'{pad}{k_str}: {_yaml_scalar_str(v)}')
        return lines
    if isinstance(obj, list):
        if not obj:
            return [f'{pad}[]']
        lines = []
        for item in obj:
            if isinstance(item, dict):
                if item:
                    sub = _dump_yaml_lines(item, indent + 1)
                    first = sub[0].lstrip(' ')
                    lines.append(f'{pad}- {first}')
                    lines.extend(sub[1:])
                else:
                    lines.append(f'{pad}- {{}}')
            elif isinstance(item, list):
                if item:
                    lines.append(f'{pad}-')
                    lines.extend(_dump_yaml_lines(item, indent + 1))
                else:
                    lines.append(f'{pad}- []')
            else:
                lines.append(f'{pad}- {_yaml_scalar_str(item)}')
        return lines
    return [f'{pad}{_yaml_scalar_str(obj)}']


def _dump_yaml(data: dict[str, Any]) -> str:
    return '\n'.join(_dump_yaml_lines(data, 0)) + '\n'


# ───────────────────────── Spec Identification & Safe Scanning ─────────────────────────

def _is_non_spec_filename(fp: pathlib.Path, rel_posix: str) -> bool:
    name_low = fp.name.lower()
    if name_low in NON_SPEC_FILENAMES:
        return True
    if any(name_low.endswith(sfx) for sfx in NON_SPEC_SUFFIXES):
        return True
    if _COMPOSE_RE.fullmatch(name_low):
        return True
    parts_low = [p.lower() for p in pathlib.PurePosixPath(rel_posix).parts]
    if '.github' in parts_low and fp.suffix.lower() in ('.yaml', '.yml'):
        return True
    return False


def _looks_like_ve_spec_dict(data: dict[str, Any]) -> bool:
    """Return True if a parsed JSON/YAML dict looks like a `ve` diagram spec (valid or broken)."""
    # Exclude raw Excalidraw scenes, OpenAPI specs, Kubernetes manifests, and JSON Schemas
    if data.get('type') == 'excalidraw':
        return False
    if 'openapi' in data or 'swagger' in data:
        return False
    if 'apiVersion' in data and 'kind' in data:
        return False
    schema_val = str(data.get('$schema') or '')
    if 'json-schema.org' in schema_val:
        return False
    if 'spec.schema.json' in schema_val:
        return True
    if 'elements' in data or 'extends' in data:
        return True
    if isinstance(data.get('strategy'), str) and data['strategy'] in _vc.STRATEGIES:
        return True
    lay = data.get('layout')
    if isinstance(lay, str) and lay in _vs.VALID_LAYOUT_MODES:
        return True
    if isinstance(lay, dict) and lay.get('mode') in _vs.VALID_LAYOUT_MODES:
        return True
    return False


def _normalize_rendered_stem(stem: str) -> str:
    """Map `<name>-light`, `<name>-dark`, `<name>-step2-light` back to base spec stem `<name>`."""
    s = _RENDERED_STEM_SUFFIX_RE.sub('', stem)
    # Strip trailing `-stepN` if present (e.g. `arch-step1.svg`)
    s = re.sub(r'-step\d+$', '', s, flags=re.I)
    return s


def _walk_repo_for_upgrade(
    safe_repo: pathlib.Path,
    *,
    exclude_dir: pathlib.Path | None = None,
) -> tuple[list[tuple[pathlib.Path, str]], list[tuple[pathlib.Path, str]], list[str], int, int]:
    """Walk `safe_repo` safely with `followlinks=False` and `validate_no_symlink_path`.

    Returns `(spec_candidates, rendered_assets, skipped_symlinks, symlinks_skipped_total, files_scanned)`.
    """
    spec_candidates: list[tuple[pathlib.Path, str]] = []
    rendered_assets: list[tuple[pathlib.Path, str]] = []
    skipped_symlinks: list[str] = []
    symlinks_skipped_total = 0
    files_scanned = 0

    for cur_root, dirnames, filenames in os.walk(str(safe_repo), topdown=True, followlinks=False):
        cur_p = pathlib.Path(cur_root)

        safe_dirs: list[str] = []
        for dname in sorted(dirnames):
            if dname in IGNORED_DIRS:
                continue
            dp = cur_p / dname
            try:
                st = os.lstat(dp)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                symlinks_skipped_total += 1
                if len(skipped_symlinks) < MAX_SKIPPED_SYMLINKS_RECORDED:
                    try:
                        rel_s = dp.relative_to(safe_repo).as_posix()
                    except ValueError:
                        rel_s = dname
                    skipped_symlinks.append(rel_s)
                continue
            if not stat.S_ISDIR(st.st_mode):
                continue
            resolved_d = dp.resolve()
            if exclude_dir is not None and (resolved_d == exclude_dir or resolved_d.is_relative_to(exclude_dir)):
                continue
            safe_dirs.append(dname)
        dirnames[:] = safe_dirs

        for fname in sorted(filenames):
            if files_scanned >= MAX_SCAN_FILES:
                break
            files_scanned += 1
            fp = cur_p / fname
            try:
                st = os.lstat(fp)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                symlinks_skipped_total += 1
                if len(skipped_symlinks) < MAX_SKIPPED_SYMLINKS_RECORDED:
                    try:
                        rel_s = fp.relative_to(safe_repo).as_posix()
                    except ValueError:
                        rel_s = fname
                    skipped_symlinks.append(rel_s)
                continue
            if not stat.S_ISREG(st.st_mode):
                continue

            ext = fp.suffix.lower()
            if ext not in _vdsl.SUPPORTED_SPEC_EXTENSIONS and ext not in ('.png', '.svg'):
                continue

            try:
                safe_fp = _fsg.validate_no_symlink_path(fp, root_dir=safe_repo, label='repo file')
            except ValueError:
                symlinks_skipped_total += 1
                if len(skipped_symlinks) < MAX_SKIPPED_SYMLINKS_RECORDED:
                    try:
                        rel_s = fp.relative_to(safe_repo).as_posix()
                    except ValueError:
                        rel_s = fname
                    skipped_symlinks.append(rel_s)
                continue

            rel_posix = safe_fp.relative_to(safe_repo).as_posix()
            if ext in _vdsl.SUPPORTED_SPEC_EXTENSIONS:
                if not _is_non_spec_filename(safe_fp, rel_posix):
                    spec_candidates.append((safe_fp, rel_posix))
            elif ext in ('.png', '.svg'):
                if not fname.lower().endswith('-diff.png'):
                    rendered_assets.append((safe_fp, rel_posix))

        if files_scanned >= MAX_SCAN_FILES:
            break

    return spec_candidates, rendered_assets, skipped_symlinks, symlinks_skipped_total, files_scanned


# ───────────────────────── Group C Pattern Detectors ─────────────────────────

def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _flatten_spec_elements(els: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for e in els or []:
        if not isinstance(e, dict):
            continue
        out.append(e)
        if e.get('t') in ('group', 'row', 'col') and isinstance(e.get('elements'), list):
            out.extend(_flatten_spec_elements(e['elements']))
    return out


def _collect_all_text(els: list[dict[str, Any]], spec: dict[str, Any]) -> str:
    parts: list[str] = []
    for k in ('title', 'caption', '_'):
        if isinstance(spec.get(k), str):
            parts.append(spec[k])
    for e in els:
        for k in ('text', 'title', 'sub', 'label', 'name'):
            if isinstance(e.get(k), str):
                parts.append(e[k])
    return '\n'.join(parts)


def detect_v5_upgrade_candidates(spec: dict[str, Any]) -> list[dict[str, str]]:
    """Detect manual-to-v5 diagram upgrade opportunities (code, trace, funnel, matrix, manual DAG).

    Returns a deterministic list of `{pattern, target_primitive, reason}` findings.
    """
    if not isinstance(spec, dict):
        return []
    raw_els = spec.get('elements')
    if not isinstance(raw_els, list) or not raw_els:
        return []

    els = _flatten_spec_elements(raw_els)
    types_present = {str(e.get('t', '')) for e in els}
    all_text = _collect_all_text(els, spec)
    candidates: list[dict[str, str]] = []

    # 1. Raw code block / legacy `code` without v5 smart line anchors / diff / lineNumbers
    code_els = [e for e in els if e.get('t') == 'code']
    if code_els:
        note_targets = {str(e.get('to', '')) for e in els if e.get('t') in ('note', 'arrow', 'callout') and e.get('to')}
        for ce in code_els:
            cid = str(ce.get('id') or '')
            ctext = str(ce.get('text') or '')
            n_lines = ctext.count('\n') + 1 if ctext else 0
            has_v5_code = bool(ce.get('lineNumbers') or ce.get('highlight') or ce.get('diff'))
            has_whole_box_note = bool(cid and cid in note_targets)
            has_diff_markers = any(ln.startswith(('+ ', '- ', '@@ ')) for ln in ctext.splitlines())
            if not has_v5_code and n_lines >= 2 and (has_whole_box_note or has_diff_markers or n_lines >= 4):
                candidates.append({
                    'pattern': 'raw_code',
                    'target_primitive': 't: "code" (lineNumbers + diff/highlight + <id>.line.<N>)',
                    'reason': (
                        'Legacy code block lacks v5 lineNumbers/highlight/diff or uses box-level notes '
                        'instead of exact <id>.line.<N> anchors'
                    ),
                })
                break
    else:
        has_raw_code_box = any(
            (e.get('t') in ('box', 'card') and e.get('fill') == 'code')
            or (
                e.get('t') == 'text'
                and e.get('mono') is True
                and (str(e.get('text', '')).count('\n') >= 2 or bool(_CODE_HINT_RE.search(str(e.get('text', '')))))
            )
            for e in els
        )
        if has_raw_code_box:
            candidates.append({
                'pattern': 'raw_code',
                'target_primitive': 't: "code"',
                'reason': 'Manual monospace text / fill="code" box can be upgraded to native v5 `t: "code"` with line anchors',
            })

    # 2. Raw trace waterfall -> native `t: "trace"`
    if 'trace' not in types_present:
        bar_boxes = [
            e for e in els
            if e.get('t') == 'box'
            and _is_num(e.get('x'))
            and _is_num(e.get('y'))
            and _is_num(e.get('w'))
            and _is_num(e.get('h'))
            and float(e['w']) >= 28.0
            and float(e['h']) <= 48.0
            and float(e['w']) > float(e['h'])
        ]
        if len(bar_boxes) >= 3:
            ys = {round(float(b['y']) / 12.0) for b in bar_boxes}
            xs = {round(float(b['x']) / 12.0) for b in bar_boxes}
            if len(ys) >= 3 and len(xs) >= 2 and _TRACE_HINT_RE.search(all_text):
                candidates.append({
                    'pattern': 'raw_trace',
                    'target_primitive': 't: "trace"',
                    'reason': f'{len(bar_boxes)} staggered horizontal timing bars can upgrade to native `t: "trace"` waterfall',
                })
        elif ('lanes' in types_present or 'axis' in types_present) and len(bar_boxes) >= 2 and _TRACE_HINT_RE.search(all_text):
            candidates.append({
                'pattern': 'raw_trace',
                'target_primitive': 't: "trace"',
                'reason': 'Manual lane/axis timing spans can upgrade to native `t: "trace"` waterfall',
            })

    # 3. Raw funnel -> native `t: "funnel"`
    if 'funnel' not in types_present:
        trapezoids: list[tuple[float, float]] = []
        for e in els:
            if e.get('t') == 'line' and e.get('closed') and isinstance(e.get('points'), list) and len(e['points']) == 4:
                pts = e['points']
                if all(isinstance(pt, (list, tuple)) and len(pt) == 2 and _is_num(pt[0]) and _is_num(pt[1]) for pt in pts):
                    xs_p = [float(pt[0]) for pt in pts]
                    ys_p = [float(pt[1]) for pt in pts]
                    span_w = max(xs_p) - min(xs_p)
                    min_y = min(ys_p)
                    if span_w > 20.0:
                        trapezoids.append((min_y, span_w))
        trapezoids.sort(key=lambda item: item[0])
        is_trapezoid_funnel = (
            len(trapezoids) >= 3
            and all(trapezoids[i][1] > trapezoids[i + 1][1] for i in range(len(trapezoids) - 1))
        )

        is_box_funnel = False
        if not is_trapezoid_funnel:
            stage_boxes = [
                (float(e['y']), float(e['x']) + float(e['w']) / 2.0, float(e['w']))
                for e in els
                if e.get('t') == 'box'
                and _is_num(e.get('x'))
                and _is_num(e.get('y'))
                and _is_num(e.get('w'))
                and _is_num(e.get('h'))
                and float(e['w']) >= 60.0
            ]
            stage_boxes.sort(key=lambda item: item[0])
            if len(stage_boxes) >= 3:
                cx0 = stage_boxes[0][1]
                centered = all(abs(sb[1] - cx0) <= 32.0 for sb in stage_boxes)
                narrowing = all(stage_boxes[i][2] > stage_boxes[i + 1][2] + 10.0 for i in range(len(stage_boxes) - 1))
                distinct_y = all(stage_boxes[i + 1][0] > stage_boxes[i][0] + 15.0 for i in range(len(stage_boxes) - 1))
                if centered and narrowing and distinct_y and _FUNNEL_HINT_RE.search(all_text):
                    is_box_funnel = True

        if is_trapezoid_funnel or is_box_funnel:
            candidates.append({
                'pattern': 'raw_funnel',
                'target_primitive': 't: "funnel"',
                'reason': 'Manual stacked narrowing funnel stages can upgrade to native `t: "funnel"` with auto pass-through rates',
            })

    # 4. Raw 2x2 matrix -> native `t: "matrix"`
    if 'matrix' not in types_present:
        quad_boxes = [
            e for e in els
            if e.get('t') == 'box'
            and _is_num(e.get('x'))
            and _is_num(e.get('y'))
            and _is_num(e.get('w'))
            and _is_num(e.get('h'))
            and float(e['w']) >= 80.0
            and float(e['h']) >= 60.0
        ]
        if len(quad_boxes) >= 4:
            # Group boxes by similar (w, h) dimensions to find 4 equal-sized quadrants
            found_2x2 = False
            for i in range(len(quad_boxes)):
                w0, h0 = float(quad_boxes[i]['w']), float(quad_boxes[i]['h'])
                peers = [
                    b for b in quad_boxes
                    if abs(float(b['w']) - w0) <= max(24.0, w0 * 0.2)
                    and abs(float(b['h']) - h0) <= max(24.0, h0 * 0.2)
                ]
                if len(peers) == 4:
                    x_vals = sorted(float(b['x']) for b in peers)
                    y_vals = sorted(float(b['y']) for b in peers)
                    two_cols = abs(x_vals[0] - x_vals[1]) <= 24.0 and abs(x_vals[2] - x_vals[3]) <= 24.0 and (x_vals[2] - x_vals[1]) >= w0 * 0.5
                    two_rows = abs(y_vals[0] - y_vals[1]) <= 24.0 and abs(y_vals[2] - y_vals[3]) <= 24.0 and (y_vals[2] - y_vals[1]) >= h0 * 0.5
                    if two_cols and two_rows:
                        found_2x2 = True
                        break
            has_axis_arrows = sum(1 for e in els if e.get('t') == 'arrow' and e.get('axis')) >= 2
            if found_2x2 and (has_axis_arrows or _MATRIX_HINT_RE.search(all_text)):
                candidates.append({
                    'pattern': 'raw_matrix',
                    'target_primitive': 't: "matrix"',
                    'reason': 'Manual 2x2 quadrant boxes + axes can upgrade to native `t: "matrix"` primitive',
                })

    # 5. Manual-coordinate DAG architecture -> `layout: "dag-auto"` (+ semantic presets)
    lay_val = spec.get('layout')
    lay_mode = lay_val.get('mode', 'manual') if isinstance(lay_val, dict) else (lay_val if isinstance(lay_val, str) else 'manual')
    if lay_mode == 'manual' and not spec.get('extends'):
        manual_nodes = [
            e for e in els
            if e.get('t') in _MANUAL_DAG_NODE_TYPES
            and _is_num(e.get('x'))
            and _is_num(e.get('y'))
            and not any(rk in e for rk in _REL_POS_KEYS)
        ]
        bound_edges = [
            e for e in els
            if e.get('t') in _EDGE_TYPES
            and isinstance(e.get('from'), str)
            and isinstance(e.get('to'), str)
        ]
        if len(manual_nodes) >= 4 and len(bound_edges) >= 3:
            plain_tech_boxes = sum(
                1 for n in manual_nodes
                if n.get('t') == 'box' and _TECH_PRESET_HINT_RE.search(str(n.get('text', '')) + ' ' + str(n.get('sub', '')))
            )
            extra_hint = (
                f' and {plain_tech_boxes} plain tech box(es) can upgrade to semantic `t: "node"` presets'
                if plain_tech_boxes > 0
                else ''
            )
            candidates.append({
                'pattern': 'manual_dag',
                'target_primitive': 'layout: "dag-auto"',
                'reason': (
                    f'{len(manual_nodes)} manually placed nodes with {len(bound_edges)} edges can migrate to '
                    f'`layout: "dag-auto"`{extra_hint}'
                ),
            })

    return candidates


# ───────────────────────── Cost Estimation ─────────────────────────

def _estimate_item_tokens(group: str, size_bytes: int, errors: list[str], autofix_resolved: bool) -> dict[str, int]:
    if group == 'group_a':
        return {'input': 0, 'output': 0, 'total': 0}
    if group == 'group_b':
        if autofix_resolved:
            return {'input': 0, 'output': 0, 'total': 0}
        inp = 600 + max(100, size_bytes // 3)
        out = max(400, size_bytes // 2)
        return {'input': inp, 'output': out, 'total': inp + out}
    if group == 'group_c':
        inp = 1200 + max(200, size_bytes // 3)
        out = max(800, size_bytes // 2)
        return {'input': inp, 'output': out, 'total': inp + out}
    # group_d (schema/compile error repair)
    err_chars = sum(len(str(e)) for e in errors)
    inp = 900 + max(150, size_bytes // 3) + (err_chars // 4)
    out = max(600, size_bytes // 2)
    return {'input': inp, 'output': out, 'total': inp + out}


def estimate_upgrade_costs(
    items: list[dict[str, Any]],
    orphan_stems_count: int,
    *,
    use_daemon: bool = True,
) -> dict[str, Any]:
    """Compute render duration and LLM token / USD estimates across all upgrade groups."""
    buckets: dict[str, dict[str, int]] = {
        'group_a': {'input': 0, 'output': 0, 'total': 0},
        'group_b': {'input': 0, 'output': 0, 'total': 0},
        'group_c': {'input': 0, 'output': 0, 'total': 0},
        'group_d': {'input': 0, 'output': 0, 'total': 0},
        'orphans': {'input': 0, 'output': 0, 'total': 0},
    }
    renderable_count = 0
    for it in items:
        grp = it['group']
        if grp in ('group_a', 'group_b', 'group_c'):
            renderable_count += 1
        tk = it.get('estimated_tokens') or {'input': 0, 'output': 0, 'total': 0}
        buckets[grp]['input'] += int(tk.get('input', 0))
        buckets[grp]['output'] += int(tk.get('output', 0))
        buckets[grp]['total'] += int(tk.get('total', 0))

    if orphan_stems_count > 0:
        o_in = orphan_stems_count * 1800
        o_out = orphan_stems_count * 1200
        buckets['orphans'] = {'input': o_in, 'output': o_out, 'total': o_in + o_out}

    total_input = sum(b['input'] for b in buckets.values())
    total_output = sum(b['output'] for b in buckets.values())
    total_tokens = total_input + total_output

    if renderable_count == 0:
        render_sec = 0.0
    elif use_daemon:
        render_sec = round(1.5 + 0.25 * renderable_count, 2)
    else:
        render_sec = round(2.2 * renderable_count, 2)

    est_usd = round(
        (total_input / 1_000_000.0) * INPUT_RATE_PER_1M_USD
        + (total_output / 1_000_000.0) * OUTPUT_RATE_PER_1M_USD,
        4,
    )

    return {
        'use_daemon': bool(use_daemon),
        'estimated_render_seconds': render_sec,
        'tokens': {
            **buckets,
            'total_input': total_input,
            'total_output': total_output,
            'total_tokens': total_tokens,
        },
        'estimated_cost_usd': est_usd,
        'rate_note': (
            f'Reference estimate: ${INPUT_RATE_PER_1M_USD:.2f}/1M input tokens, '
            f'${OUTPUT_RATE_PER_1M_USD:.2f}/1M output tokens'
        ),
    }


# ───────────────────────── Single-Spec Assessment ─────────────────────────

def _serialize_spec_for_path(spec: dict[str, Any], ext: str) -> str:
    if ext == '.ve':
        return _vdsl.emit_dsl(spec)
    if ext in ('.yaml', '.yml'):
        return _dump_yaml(spec)
    return json.dumps(spec, ensure_ascii=False, indent=2) + '\n'


def _assess_single_spec(
    safe_fp: pathlib.Path,
    rel_posix: str,
    safe_repo: pathlib.Path,
    *,
    apply_autofix: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Load, validate, compile, lint, classify, and optionally autofix one candidate file.

    Returns `(item_dict_or_None_if_not_diagram_spec, effective_spec_dict_or_None)`.
    """
    ext = safe_fp.suffix.lower()
    try:
        size_bytes = safe_fp.stat().st_size
    except OSError:
        size_bytes = 0

    # 1. Load file safely; ignore valid non-dict `.json`/`.yaml`/`.yml` roots (e.g. JSON arrays)
    try:
        if ext == '.ve':
            spec = _vdsl.load_spec_file(safe_fp, root_dir=safe_repo)
        else:
            raw_bytes = _fsg.open_readonly_nofollow(safe_fp, max_bytes=MAX_SPEC_BYTES)
            text = raw_bytes.decode('utf-8')
            if ext == '.json':
                def _reject_const(token: str) -> Any:
                    raise _vdsl.DSLParseError(
                        f'Non-standard JSON constant {token!r} is not allowed in {safe_fp.name}'
                    )

                parsed_any = json.loads(text, parse_constant=_reject_const)
                _vy._check_nesting_depth(parsed_any, _vy.MAX_YAML_DEPTH, 'JSON')
            else:
                parsed_any = _vdsl._to_plain_python(_vy.parse_yaml(text))
            if not isinstance(parsed_any, dict):
                return None, None
            spec = parsed_any
    except Exception as exc:
        # `.ve` is always a diagram spec, and syntax-broken JSON/YAML outside NON_SPEC_FILENAMES
        # is classified as group_d so broken specs are surfaced.
        err_msg = str(exc)
        item = {
            'path': rel_posix,
            'format': ext.lstrip('.'),
            'stem': safe_fp.stem,
            'size_bytes': size_bytes,
            'group': 'group_d',
            'element_count': 0,
            'errors': [err_msg],
            'warnings': [],
            'diagnostic_codes': [],
            'autofix': {
                'attempted': False,
                'changed': False,
                'applied': False,
                'actions_count': 0,
                'warnings_before': 0,
                'warnings_after': 0,
                'resolved_all': False,
            },
            'upgrade_candidates': [],
            'estimated_tokens': _estimate_item_tokens('group_d', size_bytes, [err_msg], False),
            'preview': None,
        }
        return item, None

    # For `.json`/`.yaml`/`.yml`, ignore non-diagram JSON/YAML data files (e.g. configs, fixtures)
    if ext != '.ve' and not _looks_like_ve_spec_dict(spec):
        return None, None

    # Enforce strict repo confinement on file-based `palette` / `source` / `extends` BEFORE schema probing
    for ref_key in ('palette', 'source', 'extends'):
        ref_val = spec.get(ref_key)
        if not isinstance(ref_val, str) or not ref_val.strip():
            continue
        if ref_key == 'palette' and ref_val.strip() in _vs.PALETTES:
            continue
        try:
            _fsg.resolve_confined_path(ref_val.strip(), base_dir=safe_fp.parent, root_dir=safe_repo, label=ref_key)
        except ValueError as exc:
            err_msg = str(exc)
            item = {
                'path': rel_posix,
                'format': ext.lstrip('.'),
                'stem': safe_fp.stem,
                'size_bytes': size_bytes,
                'group': 'group_d',
                'element_count': len(spec.get('elements') or []) if isinstance(spec.get('elements'), list) else 0,
                'errors': [err_msg],
                'warnings': [],
                'diagnostic_codes': [],
                'autofix': {
                    'attempted': False,
                    'changed': False,
                    'applied': False,
                    'actions_count': 0,
                    'warnings_before': 0,
                    'warnings_after': 0,
                    'resolved_all': False,
                },
                'upgrade_candidates': [],
                'estimated_tokens': _estimate_item_tokens('group_d', size_bytes, [err_msg], False),
                'preview': None,
            }
            return item, None

    # 2. Schema validation
    schema_errs, schema_warns = _vs.validate_spec(spec, _vc, strict_keys=False, base_dir=safe_fp.parent)
    if schema_errs:
        item = {
            'path': rel_posix,
            'format': ext.lstrip('.'),
            'stem': safe_fp.stem,
            'size_bytes': size_bytes,
            'group': 'group_d',
            'element_count': len(spec.get('elements') or []) if isinstance(spec.get('elements'), list) else 0,
            'errors': list(schema_errs),
            'warnings': list(schema_warns),
            'diagnostic_codes': [],
            'autofix': {
                'attempted': False,
                'changed': False,
                'applied': False,
                'actions_count': 0,
                'warnings_before': len(schema_warns),
                'warnings_after': len(schema_warns),
                'resolved_all': False,
            },
            'upgrade_candidates': [],
            'estimated_tokens': _estimate_item_tokens('group_d', size_bytes, list(schema_errs), False),
            'preview': None,
        }
        return item, None

    # 3. Compile via `ve_core.nap` + `ve_core.dung` and lint via `ve_lint.soat_diagnostics`
    try:
        ctx = _vc.RenderContext.from_spec(spec, base_dir=safe_fp.parent, root_dir=safe_repo)
        els = _vc.nap(safe_fp, preloaded=spec, root_dir=safe_repo)
        sk, raw, hinh, lint_arrows, goc = _vc.dung(els, ctx=ctx)
        conv = _vl._synth_conv(sk, raw)
        hard_errs, lint_warns, diags = _vl.soat_diagnostics(
            conv, hinh, lint_arrows, goc, sk, spec.get('strategy'), spec_raw=els, ctx=ctx,
        )
    except (_vc.Loi, ValueError, OSError) as exc:
        msg = str(exc)[2:] if isinstance(exc, _vc.Loi) and str(exc).startswith('✗ ') else str(exc)
        item = {
            'path': rel_posix,
            'format': ext.lstrip('.'),
            'stem': safe_fp.stem,
            'size_bytes': size_bytes,
            'group': 'group_d',
            'element_count': len(spec.get('elements') or []) if isinstance(spec.get('elements'), list) else 0,
            'errors': [msg],
            'warnings': list(schema_warns),
            'diagnostic_codes': [],
            'autofix': {
                'attempted': False,
                'changed': False,
                'applied': False,
                'actions_count': 0,
                'warnings_before': len(schema_warns),
                'warnings_after': len(schema_warns),
                'resolved_all': False,
            },
            'upgrade_candidates': [],
            'estimated_tokens': _estimate_item_tokens('group_d', size_bytes, [msg], False),
            'preview': None,
        }
        return item, None

    elem_count = len(sk) + len(raw)
    all_warns = list(schema_warns) + list(lint_warns)
    diag_codes = sorted({d.code for d in diags})

    if hard_errs:
        item = {
            'path': rel_posix,
            'format': ext.lstrip('.'),
            'stem': safe_fp.stem,
            'size_bytes': size_bytes,
            'group': 'group_d',
            'element_count': elem_count,
            'errors': list(hard_errs),
            'warnings': all_warns,
            'diagnostic_codes': diag_codes,
            'autofix': {
                'attempted': False,
                'changed': False,
                'applied': False,
                'actions_count': 0,
                'warnings_before': len(all_warns),
                'warnings_after': len(all_warns),
                'resolved_all': False,
            },
            'upgrade_candidates': [],
            'estimated_tokens': _estimate_item_tokens('group_d', size_bytes, list(hard_errs), False),
            'preview': None,
        }
        return item, None

    # 4. Detect Group C v5 upgrade candidates
    candidates = detect_v5_upgrade_candidates(spec)

    # 5. Classify into group_b / group_c / group_a
    autofix_info: dict[str, Any] = {
        'attempted': False,
        'changed': False,
        'applied': False,
        'actions_count': 0,
        'warnings_before': len(all_warns),
        'warnings_after': len(all_warns),
        'resolved_all': len(all_warns) == 0,
    }
    effective_spec = copy.deepcopy(spec)

    if lint_warns:
        af_res = _vaf.autofix_spec(spec, max_rounds=4, ctx=ctx, base_dir=safe_fp.parent)
        w_before = len(af_res.warnings_before)
        w_after = len(af_res.warnings_after)
        improved = af_res.compile_error is None and af_res.changed and w_after < w_before
        resolved_all = af_res.compile_error is None and w_after == 0 and not schema_warns
        autofix_info = {
            'attempted': True,
            'changed': bool(af_res.changed),
            'applied': False,
            'actions_count': len(af_res.actions),
            'warnings_before': w_before,
            'warnings_after': w_after,
            'resolved_all': bool(resolved_all),
        }
        if improved:
            effective_spec = copy.deepcopy(af_res.spec)
            if apply_autofix:
                re_errs, _ = _vs.validate_spec(af_res.spec, _vc, strict_keys=False, base_dir=safe_fp.parent)
                if not re_errs:
                    serialized = _serialize_spec_for_path(af_res.spec, ext)
                    _fsg.atomic_write_text_nofollow(safe_fp, serialized)
                    autofix_info['applied'] = True
            group = 'group_b'
        elif candidates:
            group = 'group_c'
        else:
            group = 'group_b'
    elif schema_warns:
        group = 'group_c' if candidates else 'group_b'
    elif candidates:
        group = 'group_c'
    else:
        group = 'group_a'

    est_tokens = _estimate_item_tokens(
        group,
        size_bytes,
        [],
        autofix_resolved=bool(autofix_info['resolved_all']),
    )

    item = {
        'path': rel_posix,
        'format': ext.lstrip('.'),
        'stem': safe_fp.stem,
        'size_bytes': size_bytes,
        'group': group,
        'element_count': elem_count,
        'errors': [],
        'warnings': all_warns,
        'diagnostic_codes': diag_codes,
        'autofix': autofix_info,
        'upgrade_candidates': candidates,
        'estimated_tokens': est_tokens,
        'preview': None,
    }
    return item, effective_spec


# ───────────────────────── Optional Preview Rendering & Visual QA/Diff ─────────────────────────

def _render_previews_and_visual_qa(
    items_with_specs: list[tuple[dict[str, Any], dict[str, Any], pathlib.Path]],
    rendered_assets: list[tuple[pathlib.Path, str]],
    safe_repo: pathlib.Path,
    safe_out: pathlib.Path | None,
    *,
    use_daemon: bool,
    max_preview: int,
) -> dict[str, Any]:
    """Render preview PNGs/SVGs for up to `max_preview` specs, run Visual QA, and diff against existing PNGs."""
    import ve_render as _vr
    import ve_visual_qa as _vvqa

    cap = max(0, int(max_preview))
    selected = items_with_specs[:cap]
    if not selected:
        return {
            'enabled': True,
            'max_preview': cap,
            'rendered_count': 0,
            'preview_dir': None,
            'visual_qa': [],
            'visual_diff': None,
        }

    tmp_ctx: tempfile.TemporaryDirectory[str] | None = None
    if safe_out is not None:
        preview_dir = _fsg.validate_no_symlink_path(safe_out / 'previews', root_dir=safe_out, label='preview_dir')
        preview_dir.mkdir(parents=True, exist_ok=True)
    else:
        tmp_ctx = tempfile.TemporaryDirectory(prefix='ve-upgrade-preview-')
        preview_dir = pathlib.Path(tmp_ctx.name).resolve()

    # Map existing PNGs in repo by filename stem so we can diff against newly rendered previews
    existing_png_by_name: dict[str, pathlib.Path] = {}
    for asset_p, _rel in rendered_assets:
        if asset_p.suffix.lower() == '.png' and asset_p.name not in existing_png_by_name:
            existing_png_by_name[asset_p.name] = asset_p

    vqa_records: list[dict[str, Any]] = []
    rendered_count = 0
    matched_baseline_pairs: list[tuple[str, pathlib.Path, pathlib.Path]] = []

    try:
        for idx, (item, spec_dict, src_fp) in enumerate(selected):
            safe_slug = re.sub(r'[^A-Za-z0-9_.-]+', '-', item['stem']).strip('-') or f'diagram-{idx}'
            render_name = f'{idx:02d}-{safe_slug}'
            rec: dict[str, Any] | None = None
            err_msg: str | None = None

            pal_val = spec_dict.get('palette')
            has_ext_refs = (
                bool(spec_dict.get('extends'))
                or bool(spec_dict.get('source'))
                or (isinstance(pal_val, str) and pal_val.strip() not in _vs.PALETTES)
            )
            if use_daemon and not has_ext_refs:
                try:
                    import ve_daemon as _vd
                    rec = _vd.render_via_daemon(
                        spec_dict,
                        out_dir=preview_dir,
                        name=render_name,
                        auto_start=True,
                    )
                except Exception:
                    rec = None

            if rec is None:
                try:
                    rec = _vr.render_spec(
                        spec_dict,
                        preview_dir,
                        name=render_name,
                        base_dir=src_fp.parent,
                        root_dir=safe_repo,
                        quiet=True,
                    )
                except Exception as exc:
                    err_msg = str(exc)

            if rec is None:
                item['preview'] = {'ok': False, 'outputs': {}, 'visual_audit': None, 'error': err_msg or 'render failed'}
                continue

            rendered_count += 1
            outputs = dict(rec.get('outputs') or {})
            light_png = outputs.get('lightPng')
            dark_png = outputs.get('darkPng')
            vqa_summary: dict[str, Any] | None = None

            if light_png and dark_png and pathlib.Path(light_png).is_file() and pathlib.Path(dark_png).is_file():
                try:
                    vqa = _vvqa.audit_diagram_pair(light_png, dark_png)
                    vqa_summary = {
                        'ok': bool(vqa.get('ok')),
                        'score': vqa.get('score'),
                        'issues': list(vqa.get('issues') or []),
                        'warnings': list(vqa.get('warnings') or []),
                        'summary': str(vqa.get('summary') or ''),
                    }
                    vqa_records.append({'path': item['path'], **vqa_summary})
                except (ValueError, OSError) as exc:
                    vqa_summary = {'ok': False, 'score': 0, 'issues': [str(exc)], 'warnings': [], 'summary': str(exc)}
                    vqa_records.append({'path': item['path'], **vqa_summary})

                # Track baseline matches for `visual_diff_dirs`
                for suffix, cand_s in (('-light.png', light_png), ('-dark.png', dark_png)):
                    base_fname = f"{item['stem']}{suffix}"
                    if base_fname in existing_png_by_name:
                        matched_baseline_pairs.append((base_fname, existing_png_by_name[base_fname], pathlib.Path(cand_s)))

            item['preview'] = {
                'ok': bool(rec.get('ok')),
                'outputs': outputs,
                'visual_audit': vqa_summary,
                'error': (rec.get('errors') or [None])[0] if not rec.get('ok') else None,
            }

        visual_diff_report: dict[str, Any] | None = None
        if matched_baseline_pairs:
            with tempfile.TemporaryDirectory(prefix='ve-upgrade-vdiff-') as stage_root_s:
                stage_root = pathlib.Path(stage_root_s).resolve()
                base_stage = stage_root / 'baseline'
                cand_stage = stage_root / 'candidate'
                base_stage.mkdir(parents=True, exist_ok=True)
                cand_stage.mkdir(parents=True, exist_ok=True)
                seen_names: set[str] = set()
                for fname, base_p, cand_p in matched_baseline_pairs:
                    if fname in seen_names:
                        continue
                    seen_names.add(fname)
                    b_bytes = _fsg.open_readonly_nofollow(base_p, max_bytes=_vvqa.MAX_PNG_FILE_BYTES)
                    c_bytes = _fsg.open_readonly_nofollow(cand_p, max_bytes=_vvqa.MAX_PNG_FILE_BYTES)
                    _fsg.atomic_write_bytes_nofollow(base_stage / fname, b_bytes)
                    _fsg.atomic_write_bytes_nofollow(cand_stage / fname, c_bytes)

                out_diff_dir = (safe_out / 'visual-diff') if safe_out is not None else None
                if out_diff_dir is not None:
                    out_diff_dir = _fsg.validate_no_symlink_path(out_diff_dir, root_dir=safe_out, label='visual_diff_dir')
                visual_diff_report = _vvqa.visual_diff_dirs(
                    base_stage,
                    cand_stage,
                    out_diff_dir=out_diff_dir,
                )

        return {
            'enabled': True,
            'max_preview': cap,
            'rendered_count': rendered_count,
            'preview_dir': str(preview_dir) if safe_out is not None else None,
            'visual_qa': vqa_records,
            'visual_diff': visual_diff_report,
        }
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


# ───────────────────────── Public Batch Engine Entrypoint ─────────────────────────

def assess_upgrade_dir(
    repo_dir: str | os.PathLike[str],
    *,
    out_report_dir: str | os.PathLike[str] | None = None,
    preview_render: bool = False,
    apply_autofix: bool = False,
    use_daemon: bool = True,
    max_preview: int = 20,
) -> dict[str, Any]:
    """Scan `repo_dir`, classify all diagram specs into Groups A/B/C/D, estimate cost, and emit reports.

    When `out_report_dir` is provided, atomically writes:
      - `upgrade-report.json`
      - `upgrade-report.md`
      - `upgrade-report.html` (CSP-hardened with `HTML_CSP_META_NOSCRIPT`)
    """
    try:
        safe_repo = _fsg.validate_no_symlink_path(repo_dir, label='repo_dir')
    except ValueError as exc:
        raise UpgradeError(str(exc)) from exc
    if not safe_repo.exists():
        raise FileNotFoundError(f'repo_dir does not exist: {repo_dir}')
    if not safe_repo.is_dir():
        raise UpgradeError(f'repo_dir is not a directory: {repo_dir}')
    if _fsg.is_blocked_default_out_dir(safe_repo):
        raise UpgradeError(f'Refusing to scan blocked system or home directory: {repo_dir}')

    safe_out: pathlib.Path | None = None
    if out_report_dir is not None:
        try:
            safe_out = _fsg.validate_no_symlink_path(out_report_dir, label='out_report_dir')
        except ValueError as exc:
            raise UpgradeError(str(exc)) from exc
        if _fsg.is_blocked_default_out_dir(safe_out):
            raise UpgradeError(f'Refusing to write reports to blocked system or home directory: {out_report_dir}')
        if safe_out.exists() and not safe_out.is_dir():
            raise UpgradeError(f'out_report_dir exists and is not a directory: {out_report_dir}')

    spec_candidates, rendered_assets, skipped_symlinks, symlinks_skipped_total, files_scanned = (
        _walk_repo_for_upgrade(safe_repo, exclude_dir=safe_out)
    )

    items: list[dict[str, Any]] = []
    preview_queue: list[tuple[dict[str, Any], dict[str, Any], pathlib.Path]] = []
    spec_stems_all: set[str] = set()
    spec_stems_by_dir: dict[pathlib.Path, set[str]] = {}

    for safe_fp, rel_posix in spec_candidates:
        item, eff_spec = _assess_single_spec(
            safe_fp,
            rel_posix,
            safe_repo,
            apply_autofix=apply_autofix,
        )
        if item is None:
            continue
        items.append(item)
        spec_stems_all.add(safe_fp.stem.lower())
        spec_stems_by_dir.setdefault(safe_fp.parent, set()).add(safe_fp.stem.lower())
        if eff_spec is not None and item['group'] in ('group_a', 'group_b', 'group_c'):
            preview_queue.append((item, eff_spec, safe_fp))

    # Identify orphan rendered PNG/SVG assets lacking any matching source spec
    orphan_assets: list[dict[str, Any]] = []
    orphan_stems: set[str] = set()
    for asset_p, rel_posix in rendered_assets:
        base_stem = _normalize_rendered_stem(asset_p.stem).lower()
        dir_stems = spec_stems_by_dir.get(asset_p.parent, set())
        if base_stem in dir_stems or base_stem in spec_stems_all:
            continue
        try:
            sz = asset_p.stat().st_size
        except OSError:
            sz = 0
        orphan_stems.add(base_stem)
        orphan_assets.append({
            'path': rel_posix,
            'stem': base_stem,
            'kind': asset_p.suffix.lower().lstrip('.'),
            'size_bytes': sz,
        })

    # Optional preview render + Visual QA + Visual Diff
    if preview_render:
        preview_info = _render_previews_and_visual_qa(
            preview_queue,
            rendered_assets,
            safe_repo,
            safe_out,
            use_daemon=use_daemon,
            max_preview=max_preview,
        )
    else:
        preview_info = {
            'enabled': False,
            'max_preview': max(0, int(max_preview)),
            'rendered_count': 0,
            'preview_dir': None,
            'visual_qa': [],
            'visual_diff': None,
        }

    groups: dict[str, list[dict[str, Any]]] = {
        'group_a': [it for it in items if it['group'] == 'group_a'],
        'group_b': [it for it in items if it['group'] == 'group_b'],
        'group_c': [it for it in items if it['group'] == 'group_c'],
        'group_d': [it for it in items if it['group'] == 'group_d'],
    }

    estimates = estimate_upgrade_costs(items, len(orphan_stems), use_daemon=use_daemon)
    vqa_list = preview_info.get('visual_qa') or []
    vqa_passed = sum(1 for v in vqa_list if v.get('ok'))
    vqa_failed = sum(1 for v in vqa_list if not v.get('ok'))

    report: dict[str, Any] = {
        'version': '1',
        'repo_dir': str(safe_repo),
        'out_report_dir': str(safe_out) if safe_out is not None else None,
        'scanned_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'summary': {
            'total_specs': len(items),
            'group_a_count': len(groups['group_a']),
            'group_b_count': len(groups['group_b']),
            'group_c_count': len(groups['group_c']),
            'group_d_count': len(groups['group_d']),
            'orphan_assets_count': len(orphan_assets),
            'orphan_stems_count': len(orphan_stems),
            'symlinks_skipped': symlinks_skipped_total,
            'files_scanned': files_scanned,
            'autofix_applied_count': sum(1 for it in items if it['autofix']['applied']),
            'previews_rendered': int(preview_info.get('rendered_count', 0)),
            'preview_visual_qa_passed': vqa_passed,
            'preview_visual_qa_failed': vqa_failed,
        },
        'groups': groups,
        'items': items,
        'orphan_assets': orphan_assets,
        'skipped_symlinks': skipped_symlinks,
        'estimates': estimates,
        'preview': preview_info,
        'report_files': {},
    }

    if safe_out is not None:
        safe_out.mkdir(parents=True, exist_ok=True)
        json_path = _fsg.validate_no_symlink_path(safe_out / 'upgrade-report.json', root_dir=safe_out, label='report json')
        md_path = _fsg.validate_no_symlink_path(safe_out / 'upgrade-report.md', root_dir=safe_out, label='report md')
        html_path = _fsg.validate_no_symlink_path(safe_out / 'upgrade-report.html', root_dir=safe_out, label='report html')

        report['report_files'] = {
            'json': str(json_path),
            'md': str(md_path),
            'html': str(html_path),
        }

        md_text = format_upgrade_report_md(report)
        html_text = build_upgrade_report_html(report)
        json_text = json.dumps(report, ensure_ascii=False, indent=2) + '\n'

        _fsg.atomic_write_text_nofollow(json_path, json_text)
        _fsg.atomic_write_text_nofollow(md_path, md_text)
        _fsg.atomic_write_text_nofollow(html_path, html_text)

    return report


# ───────────────────────── Markdown & CSP-Hardened HTML Reporters ─────────────────────────

_GROUP_META: tuple[tuple[str, str, str], ...] = (
    ('group_a', 'Group A - Clean Re-Render', '0 AI tokens; ready for deterministic re-render'),
    ('group_b', 'Group B - Autofixable Warnings', 'Deterministic geometric repair via ve_autofix'),
    ('group_c', 'Group C - v5 Upgrade Candidates', 'Manual patterns ready to modernize to v5 primitives'),
    ('group_d', 'Group D - Schema / Compile Errors', 'Requires syntax, schema, or compile repair'),
)


def format_upgrade_report_md(report: dict[str, Any]) -> str:
    """Format a `ve_upgrade` assessment dict as clean GitHub-Flavored Markdown."""
    summary = report.get('summary') or {}
    estimates = report.get('estimates') or {}
    tokens = estimates.get('tokens') or {}
    groups = report.get('groups') or {}
    orphans = report.get('orphan_assets') or []
    skipped_links = report.get('skipped_symlinks') or []
    preview = report.get('preview') or {}

    lines: list[str] = [
        '# Diagram Upgrade Assessment Report',
        '',
        f"- **Repository:** `{report.get('repo_dir', '')}`",
        f"- **Scanned at:** `{report.get('scanned_at', '')}`",
        f"- **Total specs:** {summary.get('total_specs', 0)} | "
        f"**Orphan assets:** {summary.get('orphan_assets_count', 0)} | "
        f"**Skipped symlinks:** {summary.get('symlinks_skipped', 0)}",
        f"- **Estimated render time:** {estimates.get('estimated_render_seconds', 0.0):.2f}s "
        f"({'warm daemon' if estimates.get('use_daemon', True) else 'cold browser'})",
        f"- **Estimated LLM tokens:** {tokens.get('total_tokens', 0):,} "
        f"(input {tokens.get('total_input', 0):,}, output {tokens.get('total_output', 0):,}) | "
        f"**Estimated cost:** `${estimates.get('estimated_cost_usd', 0.0):.4f}`",
        '',
        '## Summary by Classification Group',
        '',
        '| Group | Description | Count | Est. Tokens |',
        '| --- | --- | ---: | ---: |',
    ]

    for gkey, glabel, gdesc in _GROUP_META:
        cnt = summary.get(f'{gkey}_count', len(groups.get(gkey) or []))
        gtok = (tokens.get(gkey) or {}).get('total', 0)
        lines.append(f'| **{glabel}** | {gdesc} | {cnt} | {gtok:,} |')

    orphan_tok = (tokens.get('orphans') or {}).get('total', 0)
    lines.append(
        f"| **Orphan Assets** | Rendered PNGs/SVGs without matching source spec | "
        f"{summary.get('orphan_assets_count', len(orphans))} | {orphan_tok:,} |"
    )
    lines.append('')

    for gkey, glabel, _gdesc in _GROUP_META:
        gitems = groups.get(gkey) or []
        if not gitems:
            continue
        lines.extend([
            f'## {glabel} ({len(gitems)})',
            '',
            '| Spec Path | Format | Elements | Details |',
            '| --- | --- | ---: | --- |',
        ])
        for it in gitems:
            detail_parts: list[str] = []
            if it.get('errors'):
                detail_parts.append('Errors: ' + '; '.join(str(e) for e in it['errors'][:2]))
            if it.get('warnings'):
                af = it.get('autofix') or {}
                if af.get('attempted'):
                    tag = 'applied' if af.get('applied') else ('autofixable' if af.get('changed') else 'manual review')
                    detail_parts.append(f"{af.get('warnings_before', 0)} -> {af.get('warnings_after', 0)} warnings ({tag})")
                else:
                    detail_parts.append(f"{len(it['warnings'])} warning(s)")
            if it.get('upgrade_candidates'):
                pats = ', '.join(f"{c['pattern']} -> {c['target_primitive']}" for c in it['upgrade_candidates'])
                detail_parts.append(pats)
            if not detail_parts:
                detail_parts.append('Clean (0 warnings, 0 tokens)')
            safe_detail = ' | '.join(detail_parts).replace('|', '\\|').replace('\n', ' ')
            lines.append(
                f"| `{it.get('path', '')}` | `{it.get('format', '')}` | "
                f"{it.get('element_count', 0)} | {safe_detail} |"
            )
        lines.append('')

    if orphans:
        lines.extend([
            f'## Orphan Rendered Assets ({len(orphans)})',
            '',
            '| Asset Path | Type | Base Stem | Size (bytes) |',
            '| --- | --- | --- | ---: |',
        ])
        for orp in orphans:
            lines.append(
                f"| `{orp.get('path', '')}` | `{orp.get('kind', '')}` | "
                f"`{orp.get('stem', '')}` | {orp.get('size_bytes', 0):,} |"
            )
        lines.append('')

    if skipped_links:
        lines.append(f'## Skipped Symlinks ({len(skipped_links)})')
        lines.append('')
        for sl in skipped_links[:30]:
            lines.append(f'- `{sl}`')
        lines.append('')

    if preview.get('enabled'):
        lines.extend([
            '## Preview Render & Visual QA',
            '',
            f"- **Rendered:** {preview.get('rendered_count', 0)} (limit {preview.get('max_preview', 0)})",
            f"- **Visual QA passed:** {summary.get('preview_visual_qa_passed', 0)} | "
            f"**failed:** {summary.get('preview_visual_qa_failed', 0)}",
        ])
        vdiff = preview.get('visual_diff')
        if isinstance(vdiff, dict):
            lines.append(
                f"- **Visual Diff:** compared={vdiff.get('total_compared', 0)}, "
                f"changed={vdiff.get('changed_count', 0)}, failed={vdiff.get('failed_count', 0)}"
            )
        lines.append('')

    return '\n'.join(lines)


def build_upgrade_report_html(report: dict[str, Any]) -> str:
    """Build a standalone, CSP-hardened (zero-script), theme-tokenized HTML upgrade report."""
    esc = lambda v: _html.escape(str(v), quote=True)
    summary = report.get('summary') or {}
    estimates = report.get('estimates') or {}
    tokens = estimates.get('tokens') or {}
    groups = report.get('groups') or {}
    orphans = report.get('orphan_assets') or []
    skipped_links = report.get('skipped_symlinks') or []
    preview = report.get('preview') or {}

    cards_html = ''.join([
        f'<div class="kpi kpi-ok"><div class="kpi-num">{int(summary.get("group_a_count", 0))}</div><div class="kpi-lbl">Group A (Clean)</div></div>',
        f'<div class="kpi kpi-info"><div class="kpi-num">{int(summary.get("group_b_count", 0))}</div><div class="kpi-lbl">Group B (Autofix)</div></div>',
        f'<div class="kpi kpi-warn"><div class="kpi-num">{int(summary.get("group_c_count", 0))}</div><div class="kpi-lbl">Group C (v5 Upgrade)</div></div>',
        f'<div class="kpi kpi-err"><div class="kpi-num">{int(summary.get("group_d_count", 0))}</div><div class="kpi-lbl">Group D (Errors)</div></div>',
        f'<div class="kpi"><div class="kpi-num">{int(summary.get("orphan_assets_count", 0))}</div><div class="kpi-lbl">Orphan Assets</div></div>',
        f'<div class="kpi"><div class="kpi-num">${float(estimates.get("estimated_cost_usd", 0.0)):.4f}</div><div class="kpi-lbl">Est. Token Cost</div></div>',
    ])

    section_parts: list[str] = []
    badge_cls = {
        'group_a': 'badge-ok',
        'group_b': 'badge-info',
        'group_c': 'badge-warn',
        'group_d': 'badge-err',
    }

    for gkey, glabel, gdesc in _GROUP_META:
        gitems = groups.get(gkey) or []
        if not gitems:
            continue
        rows_html: list[str] = []
        for it in gitems:
            details: list[str] = []
            if it.get('errors'):
                details.append('Errors: ' + '; '.join(str(e) for e in it['errors'][:3]))
            if it.get('warnings'):
                af = it.get('autofix') or {}
                if af.get('attempted'):
                    tag = 'applied' if af.get('applied') else ('autofixable' if af.get('changed') else 'manual review')
                    details.append(f"{af.get('warnings_before', 0)} -> {af.get('warnings_after', 0)} warnings ({tag})")
                else:
                    details.append(f"{len(it['warnings'])} warning(s)")
            for cand in it.get('upgrade_candidates') or []:
                details.append(f"{cand.get('pattern', '')}: {cand.get('reason', '')}")
            if not details:
                details.append('Clean re-render (0 warnings, 0 AI tokens)')
            tk_total = int((it.get('estimated_tokens') or {}).get('total', 0))
            rows_html.append(
                '<tr>'
                f'<td><code>{esc(it.get("path", ""))}</code></td>'
                f'<td><span class="badge {badge_cls[gkey]}">{esc(it.get("format", ""))}</span></td>'
                f'<td class="num">{int(it.get("element_count", 0))}</td>'
                f'<td class="num">{tk_total:,}</td>'
                f'<td>{esc(" | ".join(details))}</td>'
                '</tr>'
            )
        section_parts.append(
            '<section class="card">'
            f'<h2>{esc(glabel)} ({len(gitems)})</h2>'
            f'<p class="muted">{esc(gdesc)}</p>'
            '<table><thead><tr><th>Spec Path</th><th>Format</th><th class="num">Elements</th><th class="num">Est. Tokens</th><th>Details</th></tr></thead>'
            f'<tbody>{"".join(rows_html)}</tbody></table>'
            '</section>'
        )

    if orphans:
        orp_rows = ''.join(
            '<tr>'
            f'<td><code>{esc(o.get("path", ""))}</code></td>'
            f'<td><code>{esc(o.get("kind", ""))}</code></td>'
            f'<td><code>{esc(o.get("stem", ""))}</code></td>'
            f'<td class="num">{int(o.get("size_bytes", 0)):,}</td>'
            '</tr>'
            for o in orphans
        )
        section_parts.append(
            '<section class="card">'
            f'<h2>Orphan Rendered Assets ({len(orphans)})</h2>'
            '<p class="muted">Rendered PNG/SVG files with no matching source spec in the repository.</p>'
            '<table><thead><tr><th>Asset Path</th><th>Type</th><th>Base Stem</th><th class="num">Size (bytes)</th></tr></thead>'
            f'<tbody>{orp_rows}</tbody></table>'
            '</section>'
        )

    if skipped_links:
        sl_items = ''.join(f'<li><code>{esc(s)}</code></li>' for s in skipped_links[:50])
        section_parts.append(
            '<section class="card">'
            f'<h2>Skipped Symlinks ({len(skipped_links)})</h2>'
            '<p class="muted">Refused to traverse symlinked paths during confinement scan.</p>'
            f'<ul>{sl_items}</ul>'
            '</section>'
        )

    if preview.get('enabled'):
        vqa_rows = ''.join(
            '<tr>'
            f'<td><code>{esc(v.get("path", ""))}</code></td>'
            f'<td><span class="badge {"badge-ok" if v.get("ok") else "badge-err"}">{"PASS" if v.get("ok") else "FAIL"}</span></td>'
            f'<td class="num">{esc(v.get("score", ""))}</td>'
            f'<td>{esc(v.get("summary", ""))}</td>'
            '</tr>'
            for v in (preview.get('visual_qa') or [])
        )
        vqa_table = (
            '<table><thead><tr><th>Spec</th><th>Status</th><th class="num">Score</th><th>Summary</th></tr></thead>'
            f'<tbody>{vqa_rows}</tbody></table>'
            if vqa_rows
            else '<p class="muted">No PNG pairs audited.</p>'
        )
        section_parts.append(
            '<section class="card">'
            f'<h2>Preview Visual QA ({int(preview.get("rendered_count", 0))} rendered)</h2>'
            f'{vqa_table}'
            '</section>'
        )

    if not section_parts:
        section_parts.append(
            '<section class="card"><p class="muted">No diagram specs or orphan rendered assets found.</p></section>'
        )

    css_tokens = T.stylesheet()
    page_css = (
        '*,*::before,*::after{box-sizing:border-box}'
        'body{margin:0;padding:24px;background:var(--bg);color:var(--ink);font-family:var(--sans);line-height:1.5}'
        '.wrap{max-width:1120px;margin:0 auto}'
        'header{margin-bottom:20px}'
        'h1{margin:0 0 6px;font-size:1.65rem}'
        'h2{margin:0 0 6px;font-size:1.15rem}'
        '.meta{font-size:0.9rem;color:var(--muted)}'
        '.muted{color:var(--muted);margin:0 0 12px;font-size:0.92rem}'
        '.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:16px 0 20px}'
        '.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}'
        '.kpi-num{font-size:1.5rem;font-weight:700;font-family:var(--mono)}'
        '.kpi-lbl{font-size:0.82rem;color:var(--muted);margin-top:2px}'
        '.kpi-ok .kpi-num{color:var(--node)}'
        '.kpi-info .kpi-num{color:var(--l4)}'
        '.kpi-warn .kpi-num{color:var(--warn)}'
        '.kpi-err .kpi-num{color:var(--err)}'
        '.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin-bottom:16px}'
        'table{width:100%;border-collapse:collapse;font-size:0.9rem}'
        'th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}'
        'th{font-weight:600;color:var(--muted);font-size:0.82rem;text-transform:uppercase;letter-spacing:0.03em}'
        'td.num,th.num{text-align:right;font-family:var(--mono);white-space:nowrap}'
        'code{font-family:var(--mono);font-size:0.85em;background:var(--fill-soft);padding:1px 5px;border-radius:4px}'
        '.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:0.78rem;font-weight:600;font-family:var(--mono)}'
        '.badge-ok{background:var(--fill-node);color:var(--ink)}'
        '.badge-info{background:var(--fill-l4);color:var(--ink)}'
        '.badge-warn{background:var(--fill-warn);color:var(--ink)}'
        '.badge-err{background:var(--fill-err);color:var(--ink)}'
    )

    render_s = float(estimates.get('estimated_render_seconds', 0.0))
    total_tok = int(tokens.get('total_tokens', 0))
    meta_line = (
        f"Repo: {report.get('repo_dir', '')} | "
        f"Specs: {int(summary.get('total_specs', 0))} | "
        f"Est. Render: {render_s:.2f}s | "
        f"Est. Tokens: {total_tok:,} | "
        f"Scanned: {report.get('scanned_at', '')}"
    )

    return (
        '<!doctype html>\n'
        '<html lang="en">\n'
        '<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f'{_svgsan.HTML_CSP_META_NOSCRIPT}\n'
        '<title>Diagram Upgrade Assessment Report</title>\n'
        f'<style>{css_tokens}\n{page_css}</style>\n'
        '</head>\n'
        '<body>\n'
        '<div class="wrap">\n'
        '<header>\n'
        '<h1>Diagram Upgrade Assessment Report</h1>\n'
        f'<div class="meta">{esc(meta_line)}</div>\n'
        '</header>\n'
        f'<div class="kpis">{cards_html}</div>\n'
        f'{"".join(section_parts)}\n'
        '</div>\n'
        '</body>\n'
        '</html>\n'
    )


__all__ = [
    'IGNORED_DIRS',
    'INPUT_RATE_PER_1M_USD',
    'MAX_SCAN_FILES',
    'MAX_SPEC_BYTES',
    'OUTPUT_RATE_PER_1M_USD',
    'UpgradeError',
    'assess_upgrade_dir',
    'build_upgrade_report_html',
    'detect_v5_upgrade_candidates',
    'estimate_upgrade_costs',
    'format_upgrade_report_md',
]
