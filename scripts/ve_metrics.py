"""Canonical pure-stdlib text measurement and diagram layout telemetry (`ve_metrics.py`).

Provides a single source of truth for:
  - Per-character and multiline bounding-box estimation (`est_char_width`, `est_text_width`,
    `est_text_height`, `est_text_box`) matching Excalidraw's Nunito/Virgil proportional metrics
    and IBM Plex Mono monospace metrics, plus optional conservative upper bounds aligned with
    `ve_core.rong_chu()`.
  - Quantitative diagram quality telemetry (`DiagramMetrics`, `compute_diagram_metrics`)
    aggregating element counts, canvas geometry/aspect ratio, crossings, overlaps, warning/error
    counts, and a bounded `0..100` composite `quality_score`.

100% Python 3 standard library — zero external dependencies.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence
import unicodedata

__all__ = [
    'DiagramMetrics',
    'compute_diagram_metrics',
    'est_char_width',
    'est_text_box',
    'est_text_height',
    'est_text_width',
]

# Narrow & wide character classes calibrated against Excalidraw's Nunito/Virgil glyph advances
_NARROW_CHARS = frozenset("ilI1|!.,:;'\"`()[]{}tfjríìỉĩị")
_WIDE_CHARS = frozenset('mwMW@%#')

# Diagnostic codes categorized for telemetry counts & scoring
_CROSSING_CODES = frozenset({
    'ARROW_CROSS_SHAPE',
    'ARROW_CROSS_ARROW',
    'ARROW_CROSS_TEXT',
})
_OVERLAP_CODES = frozenset({
    'BOX_OVERLAP',
    'LABEL_COLLISION',
})
_CLIP_CODES = frozenset({
    'TEXT_OVERFLOW',
    'SMALL_FONT',
})
_SIZE_CODES = frozenset({
    'OVERSIZED_WIDTH',
    'OVERFLOW_CANVAS',
})
_SHAPE_TYPES = frozenset({'rectangle', 'ellipse', 'diamond', 'image'})


# ───────────────────────── Text Measurement ─────────────────────────
def est_char_width(ch: str, size: float = 16.0, mono: bool = False) -> float:
    """Estimate rendered advance width (in Excalidraw units) of a single character `ch`."""
    if not ch or size <= 0:
        return 0.0
    if len(ch) > 1:
        return sum(est_char_width(c, size=size, mono=mono) for c in ch)

    fsize = float(size)
    if unicodedata.combining(ch):
        return 0.0

    eaw = unicodedata.east_asian_width(ch)
    if mono:
        if ch == '\t':
            return fsize * 0.60 * 4.0
        if eaw in ('W', 'F'):
            return fsize * 1.0
        return fsize * 0.60

    if ch == ' ':
        return fsize * 0.27
    if ch == '\t':
        return fsize * 0.27 * 4.0
    if eaw in ('W', 'F'):
        return fsize * 0.95
    if ch in _NARROW_CHARS:
        return fsize * 0.32
    if ch in _WIDE_CHARS:
        return fsize * 0.72
    if ch.isupper():
        return fsize * 0.62
    return fsize * 0.50


def est_text_width(
    text: Any,
    size: float = 16.0,
    mono: bool = False,
    *,
    conservative: bool = False,
) -> float:
    """Estimate maximum rendered line width of `text` (handles multiline `\\n`).

    When `conservative=True`, returns the upper bound between proportional glyph widths
    and `ve_core.rong_chu()`'s uniform `0.52em` (`0.60em` mono) rule.
    """
    if text is None or size <= 0:
        return 0.0
    s = str(text)
    if not s:
        return 0.0
    fsize = float(size)
    lines = s.split('\n')
    prop = max(
        (sum(est_char_width(ch, size=fsize, mono=mono) for ch in line) for line in lines),
        default=0.0,
    )
    if conservative:
        uniform = max((len(line) for line in lines), default=0) * fsize * (0.60 if mono else 0.52)
        return max(prop, uniform)
    return prop


def est_text_height(text: Any, size: float = 16.0, line_h: float = 1.35) -> float:
    """Estimate rendered height of `text` across its `\\n`-separated lines."""
    if size <= 0:
        return 0.0
    s = '' if text is None else str(text)
    return (s.count('\n') + 1) * float(size) * float(line_h)


def est_text_box(
    text: Any,
    size: float = 16.0,
    mono: bool = False,
    line_h: float = 1.35,
    *,
    conservative: bool = False,
) -> tuple[float, float]:
    """Estimate `(width, height)` bounding box of `text`."""
    return (
        est_text_width(text, size=size, mono=mono, conservative=conservative),
        est_text_height(text, size=size, line_h=line_h),
    )


# ───────────────────────── Diagram Quality Telemetry ─────────────────────────
@dataclass(frozen=True)
class DiagramMetrics:
    """Quantitative layout and lint-quality metrics for a compiled diagram."""
    element_count: int
    shape_count: int
    arrow_count: int
    text_count: int
    diagram_w: float
    diagram_h: float
    aspect_ratio: float
    crossing_count: int
    overlap_count: int
    warning_count: int
    error_count: int
    quality_score: int

    def to_dict(self) -> dict[str, Any]:
        return {
            'element_count': self.element_count,
            'shape_count': self.shape_count,
            'arrow_count': self.arrow_count,
            'text_count': self.text_count,
            'diagram_w': self.diagram_w,
            'diagram_h': self.diagram_h,
            'aspect_ratio': self.aspect_ratio,
            'crossing_count': self.crossing_count,
            'overlap_count': self.overlap_count,
            'warning_count': self.warning_count,
            'error_count': self.error_count,
            'quality_score': self.quality_score,
        }


def _diag_field(diag: Any, name: str, default: Any = None) -> Any:
    if isinstance(diag, Mapping):
        return diag.get(name, default)
    return getattr(diag, name, default)


def _element_extents(el: Mapping[str, Any]) -> tuple[float, float, float, float] | None:
    """Return `(x0, y0, x1, y1)` for a compiled or converted Excalidraw element, or None."""
    if el.get('isDeleted'):
        return None
    x = el.get('x')
    y = el.get('y')
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None
    fx, fy = float(x), float(y)
    pts = el.get('points')
    if isinstance(pts, (list, tuple)) and pts:
        xs: list[float] = []
        ys: list[float] = []
        for q in pts:
            if isinstance(q, (list, tuple)) and len(q) >= 2:
                xs.append(fx + float(q[0]))
                ys.append(fy + float(q[1]))
        if xs and ys:
            return (min(xs), min(ys), max(xs), max(ys))
        return None

    w = el.get('width')
    h = el.get('height')
    if el.get('type') == 'text' and (w is None or h is None):
        fs = float(el.get('fontSize', 16.0))
        mono = bool(el.get('_mono') or el.get('fontFamily') == 3)
        tw, th = est_text_box(el.get('text', ''), size=fs, mono=mono, line_h=(1.25 if mono else 1.35))
        ew = float(w) if isinstance(w, (int, float)) else tw
        eh = float(h) if isinstance(h, (int, float)) else th
        al = el.get('textAlign', 'left')
        if w is None:
            if al == 'center':
                fx -= ew / 2.0
            elif al == 'right':
                fx -= ew
        return (fx, fy, fx + ew, fy + eh)

    ew = float(w) if isinstance(w, (int, float)) else 0.0
    eh = float(h) if isinstance(h, (int, float)) else 0.0
    return (fx, fy, fx + ew, fy + eh)


def compute_diagram_metrics(
    sk: Sequence[Mapping[str, Any]] | None,
    raw: Sequence[Mapping[str, Any]] | None,
    hinh: Mapping[str, Mapping[str, Any]] | None,
    la: Sequence[Any] | None,
    goc: Sequence[Mapping[str, Any]] | None,
    diagnostics: Iterable[Any] | None = None,
    *,
    conv: Sequence[Mapping[str, Any]] | None = None,
) -> DiagramMetrics:
    """Compute quantitative telemetry (`DiagramMetrics`) from compiled diagram data and diagnostics."""
    sk_list = [e for e in (sk or ()) if isinstance(e, Mapping) and not e.get('isDeleted')]
    raw_list = [e for e in (raw or ()) if isinstance(e, Mapping) and not e.get('isDeleted')]
    all_els = sk_list + raw_list

    element_count = len(all_els)
    shape_count = sum(1 for e in all_els if e.get('type') in _SHAPE_TYPES)
    raw_arrow_count = sum(1 for e in all_els if e.get('type') == 'arrow')
    arrow_count = raw_arrow_count if raw_arrow_count > 0 else len(la or ())
    free_text_count = sum(1 for e in all_els if e.get('type') == 'text')
    bound_label_count = sum(
        1 for e in all_els
        if e.get('type') != 'text'
        and isinstance(e.get('label'), Mapping)
        and bool(e['label'].get('text'))
    )
    text_count = free_text_count + bound_label_count

    # Bounding box across converted elements (preferred) or skeleton + raw, falling back to `hinh`
    geom_source = [e for e in conv if isinstance(e, Mapping) and not e.get('isDeleted')] if conv else all_els
    min_x = float('inf')
    min_y = float('inf')
    max_x = float('-inf')
    max_y = float('-inf')
    for el in geom_source:
        ext = _element_extents(el)
        if ext is None:
            continue
        x0, y0, x1, y1 = ext
        if x0 < min_x:
            min_x = x0
        if y0 < min_y:
            min_y = y0
        if x1 > max_x:
            max_x = x1
        if y1 > max_y:
            max_y = y1

    if min_x == float('inf') and hinh:
        for h in hinh.values():
            if not isinstance(h, Mapping):
                continue
            hx, hy, hw, hh = h.get('x'), h.get('y'), h.get('w', 0.0), h.get('h', 0.0)
            if isinstance(hx, (int, float)) and isinstance(hy, (int, float)):
                x0, y0 = float(hx), float(hy)
                x1, y1 = x0 + float(hw or 0.0), y0 + float(hh or 0.0)
                min_x = min(min_x, x0)
                min_y = min(min_y, y0)
                max_x = max(max_x, x1)
                max_y = max(max_y, y1)

    if min_x < float('inf') and max_x >= min_x and max_y >= min_y:
        diagram_w = round(max(0.0, max_x - min_x), 2)
        diagram_h = round(max(0.0, max_y - min_y), 2)
    else:
        diagram_w = 0.0
        diagram_h = 0.0
    aspect_ratio = round(diagram_w / diagram_h, 3) if diagram_h > 0.0 else 0.0

    # Aggregate diagnostic counts and composite quality score (0..100)
    crossing_count = 0
    overlap_count = 0
    warning_count = 0
    error_count = 0
    score = 100.0

    for diag in (diagnostics or ()):
        code = str(_diag_field(diag, 'code', '') or '').upper()
        severity = str(_diag_field(diag, 'severity', 'warning') or 'warning').lower()

        if code in _CROSSING_CODES:
            crossing_count += 1
        if code in _OVERLAP_CODES:
            overlap_count += 1

        if severity == 'error':
            error_count += 1
            score -= 18.0 if code in _CLIP_CODES else 15.0
        else:
            warning_count += 1
            if code in _CROSSING_CODES or code in _OVERLAP_CODES or code in _CLIP_CODES:
                score -= 8.0
            elif code in _SIZE_CODES:
                score -= 6.0
            else:
                score -= 4.0

    # Penalize extreme aspect ratios on large multi-element diagrams
    if diagram_w > 0.0 and diagram_h > 0.0 and element_count >= 2 and max(diagram_w, diagram_h) >= 700.0:
        ratio = max(aspect_ratio, 1.0 / aspect_ratio) if aspect_ratio > 0.0 else 1.0
        if ratio > 7.0:
            score -= 12.0
        elif ratio > 5.0:
            score -= 6.0

    quality_score = max(0, min(100, int(round(score))))
    return DiagramMetrics(
        element_count=element_count,
        shape_count=shape_count,
        arrow_count=arrow_count,
        text_count=text_count,
        diagram_w=diagram_w,
        diagram_h=diagram_h,
        aspect_ratio=aspect_ratio,
        crossing_count=crossing_count,
        overlap_count=overlap_count,
        warning_count=warning_count,
        error_count=error_count,
        quality_score=quality_score,
    )
