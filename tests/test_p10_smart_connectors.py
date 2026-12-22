"""Phase P10D tests — Smart corner-avoiding snapping, auto-halo labels, cubic S-spline, metro trunk-bus, UML/ER heads & CSS packets motion."""
from __future__ import annotations

import json
import math
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_autofix as VAF  # noqa: E402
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


# ───────────────────────── the soft background behind a label (`auto-halo`, the default of `polished`) ─────────────────────────
def polished(gap: float, down: bool = False, **arrow) -> dict:
    """Two boxes with `gap` between them and one arrow, `go`, from the first to the second."""
    second = {'x': 0, 'y': 60 + gap} if down else {'x': 120 + gap, 'y': 0}
    return {'style': 'polished', 'elements': [
        {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 60, 'text': 'A'},
        {'t': 'box', 'id': 'b', 'w': 120, 'h': 60, 'text': 'B', **second},
        {'t': 'arrow', 'id': 'go', 'from': 'a', 'to': 'b', **arrow}]}


def crowded(spec: dict) -> list[str]:
    """What the lint says about labels that leave too little of their arrow."""
    said = VAF._evaluate_spec(spec, ctx=None, base_dir=None).all_warnings
    return [w for w in said if 'no room left for the line' in w or 'overlaps its own arrowhead' in w]


class TestLabelBackground:
    @staticmethod
    def order(spec: dict) -> tuple[int, list[int]]:
        """Drawing order: where the background comes, and where the parts of the arrow come."""
        ids = [str(o.get('id')) for o in ve.build_spec(spec)['skeleton']]
        return next(i for i, k in enumerate(ids) if k.endswith('~gly~pl')), [i for i, k in enumerate(ids) if k.split('~')[0] == 'go']

    @pytest.mark.parametrize('kw', [
        {'labelDy': -14}, {'labelDy': 9}, {'labelDy': -16, 'double': True}, {'down': True, 'labelDx': 34},
        {'gap': 200, 'bend': 60}, {'gap': 200, 'bend': 20}])                    # a bent arrow runs through its middle point, the label stands in the bend
    def test_an_arrow_is_drawn_over_the_background_of_a_label_beside_it(self, kw):
        background, arrow = self.order(polished(**{'gap': 60, 'text': 'map', **kw}))
        assert background < min(arrow)

    @pytest.mark.parametrize('kw', [
        {}, {'labelAt': 0.4}, {'labelDy': -5}, {'down': True}, {'gap': 300, 'bend': 60, 'labelAt': 0.3, 'labelDy': 24}])
    def test_the_background_keeps_the_line_out_of_the_words_of_a_label_on_it(self, kw):
        background, arrow = self.order(polished(**{'gap': 160, 'text': 'map', **kw}))
        assert background > max(arrow)

    @pytest.mark.parametrize(('text', 'width'), [
        ('recommend', 79.3), ('map', 29.5), ('window', 54.2), ('10→100%', 73.9), ('gồm', 30.0), ('tool call', 53.9), ('1. POST /orders', 105.3)])
    def test_the_background_has_the_size_excalidraw_needs(self, text, width):
        """Excalidraw keeps 5 units around a text in a box: it breaks a wider word and grows a lower box. Widths as it measures them."""
        box = next(o for o in ve.build_spec(polished(200, text=text))['skeleton'] if str(o['id']).endswith('~gly~pl'))
        assert width + 10 <= box['width'] <= width + 30 and box['height'] >= math.ceil(15 * 1.35) + 10

    @pytest.mark.slow
    def test_e2e_excalidraw_draws_the_background_as_declared(self, tmp_path):
        words = ['recommend', 'map', 'DOWNLOAD', '10→100%', 'gồm', 'gửi thông báo', 'commit\nmessage']
        spec = {'style': 'polished', 'elements': [
            {**e, **({'y': 100 * i} if 'y' in e else {}), **{k: f'{e[k]}{i}' for k in ('id', 'from', 'to') if k in e}}
            for i, word in enumerate(words) for e in polished(200, text=word)['elements']]}
        (tmp_path / 'words.json').write_text(json.dumps(spec), encoding='utf-8')
        assert ve.main([str(tmp_path / 'words.json'), '--out', str(tmp_path)]) == 0
        drawn = {e['id']: e for e in json.loads((tmp_path / 'words.excalidraw').read_text(encoding='utf-8'))['elements']}
        declared = [o for o in ve.build_spec(spec)['skeleton'] if str(o['id']).endswith('~gly~pl')]
        assert sorted(e['text'] for e in drawn.values() if str(e.get('containerId')).endswith('~gly~pl')) == sorted(words)
        for box in declared:
            assert abs(drawn[box['id']]['width'] - box['width']) < 1 and abs(drawn[box['id']]['height'] - box['height']) < 1

    @pytest.mark.parametrize('kw', [{'gap': 50}, {'gap': 80}, {'gap': 50, 'double': True}, {'gap': 40, 'down': True}, {'gap': 120, 'labelAt': 0.8}])
    def test_a_label_that_hides_its_arrow_is_reported(self, kw):
        assert crowded(polished(text='Verified', **kw))

    @pytest.mark.parametrize('kw', [{'gap': 160}, {'gap': 60, 'labelDy': -16}, {'gap': 50, 'down': True, 'labelDx': 46}])
    def test_a_label_that_leaves_its_arrow_visible_is_not(self, kw):
        assert crowded(polished(text='Verified', **kw)) == []

    def test_fix_moves_such_a_label_beside_its_arrow(self):
        fixed = VAF.autofix_spec(polished(60, text='Verified'))
        background, arrow = self.order(fixed.spec)
        assert crowded(fixed.spec) == [] and background < min(arrow)
