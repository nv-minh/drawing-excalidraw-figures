"""Phase P10D tests — Smart corner-avoiding snapping, auto-halo labels, cubic S-spline, metro trunk-bus, UML/ER heads & CSS packets motion."""
from __future__ import annotations

import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_story as VSTORY  # noqa: E402
import ve_svg_sanitize as VSAN  # noqa: E402


def test_smart_segment_snapping_avoids_90_degree_corners():
    # L-shaped polyline where exact midpoint lands directly on the 90-degree corner (100, 0)
    pts = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0)]
    sx, sy, _ = VCONN.pick_clean_segment_point(pts, at=0.5, corner_margin=18.0)
    # Must NOT sit on corner (100, 0)
    assert math.hypot(sx - 100.0, sy - 0.0) >= 18.0


def test_smart_segment_snapping_preserves_midpoint_on_smooth_cubic_spline():
    # Smooth 16-sample cubic S-curve has gentle interior angles (<45 deg) and must keep exact midpoint t=0.5
    spts = VCONN.cubic_spline_points((0.0, 0.0), (200.0, 60.0), 'right', 'left', tension=0.45, samples=16)
    sx, sy, _ = VCONN.pick_clean_segment_point(spts, at=0.5, corner_margin=18.0)
    assert abs(sx - 100.0) < 4.0
    assert abs(sy - 30.0) < 4.0


def test_cubic_spline_metro_trunk_auto_halo_and_uml_heads():
    spec = {
        'style': 'polished',
        'elements': [
            {'t': 'box', 'id': 'a', 'x': 40, 'y': 60, 'w': 120, 'h': 56, 'text': 'Source', 'fill': 'l4'},
            {'t': 'box', 'id': 'b', 'x': 300, 'y': 20, 'w': 120, 'h': 56, 'text': 'Target 1', 'fill': 'emerald'},
            {'t': 'box', 'id': 'c', 'x': 300, 'y': 110, 'w': 120, 'h': 56, 'text': 'Target 2', 'fill': 'orange'},
            {'t': 'box', 'id': 'd', 'x': 300, 'y': 200, 'w': 120, 'h': 56, 'text': 'Target 3', 'fill': 'cyan'},
            # Smooth Cubic S-spline with auto-halo label
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'spline', 'tension': 0.5, 'text': 'smooth', 'head': 'hollow-triangle'},
            # Blocked cross head + ER alias tail
            {'t': 'arrow', 'from': 'a', 'to': 'c', 'route': 'cubic', 'head': 'cross', 'tail': 'crow-one', 'labelStyle': 'auto-halo', 'text': 'blocked'},
            # Metro trunk-bus
            {'t': 'trunk', 'from': 'a', 'to': ['b', 'c', 'd'], 'color': 'l6', 'text': 'bus'},
        ],
    }
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []

    ctx = VCORE.RenderContext.from_spec(spec)
    out, raw, hinh, lint_arrows, _ = VCORE.dung(spec['elements'], ctx=ctx)

    # Cubic spline sampled densely (> 10 points)
    spline_arrs = [el for el in out if el.get('type') == 'arrow' and len(el.get('points', [])) >= 12]
    assert len(spline_arrs) >= 2
    # Auto-halo borderless label box emitted (strokeColor='transparent')
    halo_boxes = [el for el in out if '~gly~pl' in str(el.get('id', '')) and el.get('strokeColor') == 'transparent']
    assert len(halo_boxes) >= 2
    # Metro trunk junction dots emitted
    assert any('~gly~jd' in str(el.get('id', '')) for el in out)
    # Cross arrowhead lines emitted
    assert any(str(el.get('id', '')).startswith('_crs') for el in out)


def test_css_packets_animation_is_idempotent_zero_hex_and_sanitizer_clean():
    svg = (
        '<svg viewBox="0 0 300 100" xmlns="http://www.w3.org/2000/svg" class="dg">'
        '<g stroke-linecap="round">'
        '<g transform="translate(10 40) rotate(0 80 0)">'
        '<path d="M0 0 L160 0" stroke="var(--cyan)" stroke-width="2" fill="none"/>'
        '</g>'
        '<g transform="translate(10 40) rotate(0 80 0)">'
        '<path d="M150 -6 L160 0 L150 6" stroke="var(--cyan)" stroke-width="2" fill="none"/>'
        '</g>'
        '</g>'
        '</svg>'
    )
    anim1 = VSTORY.animate_svg(svg, mode='packets', duration_s=1.8)
    assert 've-packet-move' in anim1
    assert 'offset-path: path("M0 0 L160 0")' in anim1
    assert 've-anim-pkt-grp' in anim1
    assert 'prefers-reduced-motion: reduce' in anim1
    assert T.audit(anim1) == []
    sanitized = VSAN.sanitize_svg_for_html(anim1)
    assert 've-packet-move' in sanitized
    # Idempotency check
    anim2 = VSTORY.animate_svg(anim1, mode='packets', duration_s=1.8)
    assert anim2.count('ve-anim-pkt-grp') == 1
