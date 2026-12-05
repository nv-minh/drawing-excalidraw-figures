"""Tests for Phase P5 Item #1: Auto-Fix Geometric Linter (`scripts/ve_autofix.py`)."""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

import ve_autofix as af
import ve_core as vc
import ve_lint as vl

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / 'examples'


# ───────────────────────── 1. Tight / Overflowing Boxes ─────────────────────────
class TestTightBoxFixes:
    def test_fixes_overflowing_box_width_and_height(self):
        spec = {
            'strategy': 'mechanism',
            'elements': [
                {
                    't': 'box', 'id': 'auth', 'x': 40, 'y': 40, 'w': 60, 'h': 20,
                    'text': 'Authentication Service\nOAuth2 + JWT',
                },
            ],
        }
        orig = copy.deepcopy(spec)
        res = af.autofix_spec(spec)

        assert spec == orig  # input dict never mutated
        assert res.changed is True
        assert res.rounds >= 1
        assert len(res.warnings_before) >= 1
        assert len(res.warnings_after) < len(res.warnings_before)
        assert res.warnings_after == []

        fixed = res.spec['elements'][0]
        assert fixed['w'] > 60 and fixed['w'] % 4 == 0
        assert fixed['h'] > 20 and fixed['h'] % 4 == 0
        fields_changed = {a.field for a in res.actions if a.target_id == 'auth'}
        assert {'w', 'h'} <= fields_changed

    def test_fixes_width_only_without_touching_adequate_height(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'b1', 'x': 40, 'y': 40, 'w': 56, 'h': 64, 'text': 'Long Single Line Label'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        fixed = res.spec['elements'][0]
        assert fixed['w'] > 56
        assert fixed['h'] == 64

    def test_fixes_height_only_without_touching_adequate_width(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'b2', 'x': 40, 'y': 40, 'w': 220, 'h': 24, 'text': 'Line 1\nLine 2\nLine 3'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        fixed = res.spec['elements'][0]
        assert fixed['w'] == 220
        assert fixed['h'] > 24

    def test_fixes_tight_ellipse_and_diamond(self):
        spec = {
            'elements': [
                {'t': 'ellipse', 'id': 'el', 'x': 40, 'y': 40, 'w': 70, 'h': 30, 'text': 'Start Flow'},
                {'t': 'diamond', 'id': 'dm', 'x': 40, 'y': 220, 'w': 80, 'h': 40, 'text': 'Valid token?'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert len(res.warnings_after) < len(res.warnings_before)
        assert res.warnings_after == []
        el_fixed, dm_fixed = res.spec['elements']
        assert el_fixed['w'] > 70 and el_fixed['h'] > 30
        assert dm_fixed['w'] > 80 and dm_fixed['h'] > 40

    def test_fixes_composite_service_card_and_table(self):
        spec = {
            'elements': [
                {'t': 'service', 'id': 'ord', 'x': 20, 'y': 20, 'w': 68, 'h': 24, 'text': 'Order Fulfillment Service'},
                {'t': 'card', 'id': 'crd', 'x': 20, 'y': 140, 'w': 80, 'h': 40, 'title': 'Notes', 'text': 'Detailed metric explanation\nLine two'},
                {'t': 'arrow', 'from': 'crd', 'to': 'ord', 'dashed': True, 'color': 'muted'},
                {'t': 'table', 'id': 'tbl', 'x': 20, 'y': 320, 'cols': [44, 120], 'rh': 36, 'head': ['LongColumnHeader', 'Val'], 'rows': [['Row1', '42']]},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert len(res.warnings_after) < len(res.warnings_before)
        assert res.warnings_after == []
        assert res.spec['elements'][0]['w'] > 68
        assert res.spec['elements'][1]['w'] > 80 and res.spec['elements'][1]['h'] > 40
        assert res.spec['elements'][3]['cols'][0] > 44

    def test_fixes_tight_box_inside_prefixed_group(self):
        spec = {
            'elements': [
                {
                    't': 'group', 'prefix': 'v2_', 'dx': 20, 'dy': 20,
                    'elements': [
                        {'t': 'box', 'id': 'worker', 'x': 0, 'y': 0, 'w': 50, 'h': 24, 'text': 'Background Worker Pool'},
                    ],
                },
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        child = res.spec['elements'][0]['elements'][0]
        assert child['w'] > 50 and child['h'] > 24

    def test_supports_legacy_component_and_shape_containers(self):
        for key in ('components', 'thanhPhan', 'shapes'):
            spec = {
                'name': f'legacy-{key}',
                key: [
                    {'t': 'box', 'id': 'n1', 'x': 20, 'y': 20, 'w': 52, 'h': 24, 'text': 'Long Legacy Component'},
                ],
            }
            res = af.autofix_spec(spec)
            assert res.changed is True
            assert res.warnings_after == []
            assert key in res.spec
            assert res.spec[key][0]['w'] > 52


# ───────────────────────── 2. Arrow Label & Route Collisions ─────────────────────────
class TestArrowLabelFixes:
    def test_fixes_horizontal_arrow_label_on_shaft(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 100, 'w': 110, 'h': 52, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'x': 300, 'y': 100, 'w': 110, 'h': 52, 'text': 'Server'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'POST /orders', 'labelDy': 0},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert len(res.warnings_after) < len(res.warnings_before)
        assert res.warnings_after == []
        arrow = res.spec['elements'][2]
        assert abs(arrow['labelDy']) >= 14
        assert any(a.field == 'labelDy' for a in res.actions)

    def test_fixes_sloped_arrow_label_preserving_sign(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 110, 'h': 52, 'text': 'Producer'},
                {'t': 'box', 'id': 'b', 'x': 280, 'y': 180, 'w': 110, 'h': 52, 'text': 'Consumer'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'publish event', 'labelDy': 6},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        arrow = res.spec['elements'][2]
        assert arrow['labelDy'] > 20  # kept positive side and cleared slope

    def test_fixes_vertical_arrow_label_via_labelDx(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 100, 'y': 20, 'w': 110, 'h': 52, 'text': 'Top'},
                {'t': 'box', 'id': 'b', 'x': 100, 'y': 220, 'w': 110, 'h': 52, 'text': 'Bottom'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'forward', 'labelDx': 0},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        arrow = res.spec['elements'][2]
        assert abs(arrow['labelDx']) >= 24

    def test_flips_labelDy_when_obstacle_box_blocks_original_side(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 100, 'w': 100, 'h': 52, 'text': 'Alpha'},
                {'t': 'box', 'id': 'b', 'x': 280, 'y': 100, 'w': 100, 'h': 52, 'text': 'Beta'},
                {'t': 'box', 'id': 'top', 'x': 140, 'y': 48, 'w': 120, 'h': 56, 'text': 'Blocker'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'GET /items', 'labelDy': -18},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        arrow = res.spec['elements'][3]
        assert arrow['labelDy'] > 0  # flipped below shaft to clear Blocker

    def test_floats_bound_label_overlapping_arrowhead(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 100, 'h': 52, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 210, 'y': 80, 'w': 100, 'h': 52, 'text': 'B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'validate'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        arrow = res.spec['elements'][2]
        assert 'labelDy' in arrow and arrow['labelDy'] != 0

    def test_supports_legacy_arrows_and_muiTen_keys(self):
        for arrow_key in ('arrows', 'muiTen'):
            spec = {
                'shapes': [
                    {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 110, 'h': 52, 'text': 'Alpha'},
                    {'t': 'box', 'id': 'b', 'x': 300, 'y': 80, 'w': 110, 'h': 52, 'text': 'Beta'},
                ],
                arrow_key: [
                    {'from': 'a', 'to': 'b', 'text': 'sync', 'labelDy': 0},
                ],
            }
            res = af.autofix_spec(spec)
            assert res.changed is True
            assert res.warnings_after == []
            assert abs(res.spec[arrow_key][0]['labelDy']) >= 14

    def test_fixes_border_sliding_route_and_box_crossing_arrow(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 100, 'h': 52, 'text': 'A'},
                {'t': 'box', 'id': 'mid', 'x': 180, 'y': 80, 'w': 100, 'h': 52, 'text': 'Mid'},
                {'t': 'box', 'id': 'b', 'x': 340, 'y': 80, 'w': 100, 'h': 52, 'text': 'B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []

        slide_spec = {
            'elements': [
                {'t': 'box', 'id': 'top', 'x': 20, 'y': 20, 'w': 110, 'h': 52, 'text': 'Top'},
                {'t': 'box', 'id': 'bot', 'x': 180, 'y': 160, 'w': 110, 'h': 52, 'text': 'Bottom'},
                {'t': 'arrow', 'from': 'top', 'to': 'bot', 'fromSide': 'bottom', 'toSide': 'top', 'route': 'hv'},
            ],
        }
        res2 = af.autofix_spec(slide_spec)
        assert res2.changed is True
        assert res2.warnings_after == []
        assert res2.spec['elements'][2]['route'] == 'vhv'


# ───────────────────────── 3. Overlapping Sibling Explicit Nodes ─────────────────────────
class TestSiblingOverlapFixes:
    def test_separates_horizontally_overlapping_siblings(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 60, 'text': 'Node A'},
                {'t': 'box', 'id': 'b', 'x': 120, 'y': 44, 'w': 120, 'h': 60, 'text': 'Node B'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert len(res.warnings_before) == 1
        assert res.warnings_after == []
        a, b = res.spec['elements']
        assert b['x'] >= a['x'] + a['w'] + 16
        assert any(act.target_id == 'b' and act.field == 'x' for act in res.actions)

    def test_separates_vertically_overlapping_siblings(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 160, 'h': 60, 'text': 'Upper'},
                {'t': 'box', 'id': 'b', 'x': 44, 'y': 80, 'w': 160, 'h': 60, 'text': 'Lower'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        a, b = res.spec['elements']
        assert b['y'] >= a['y'] + a['h'] + 16
        assert any(act.target_id == 'b' and act.field == 'y' for act in res.actions)

    def test_separates_connected_overlapping_siblings_with_arrow_room(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 60, 'text': 'Node A'},
                {'t': 'box', 'id': 'b', 'x': 120, 'y': 40, 'w': 120, 'h': 60, 'text': 'Node B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        a, b = res.spec['elements'][0], res.spec['elements'][1]
        assert b['x'] - (a['x'] + a['w']) >= 34

    def test_cascading_box_expansion_and_overlap_separation(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 60, 'h': 52, 'text': 'Long Authentication Service'},
                {'t': 'box', 'id': 'b', 'x': 130, 'y': 40, 'w': 120, 'h': 52, 'text': 'Backend Node'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert len(res.warnings_before) >= 2
        assert res.warnings_after == []

    def test_does_not_separate_intentional_frame_or_backdrop_container(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'n1', 'x': 60, 'y': 80, 'w': 110, 'h': 52, 'text': 'Worker 1'},
                {'t': 'box', 'id': 'n2', 'x': 240, 'y': 80, 'w': 110, 'h': 52, 'text': 'Worker 2'},
                {'t': 'frame', 'id': 'cluster', 'title': 'Cluster', 'contains': ['n1', 'n2']},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is False
        assert res.actions == []
        assert res.warnings_after == []

    def test_aggressive_nudges_overlapping_relative_node_via_dx(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'Left'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': -40, 'w': 120, 'h': 56, 'text': 'Right'},
            ],
        }
        res_safe = af.autofix_spec(spec, aggressive=False)
        assert res_safe.changed is False

        res_agg = af.autofix_spec(spec, aggressive=True)
        assert res_agg.changed is True
        assert res_agg.warnings_after == []
        assert any(a.field == 'dx' for a in res_agg.actions)


# ───────────────────────── 4. Negative Coordinates & Free Text ─────────────────────────
class TestNegativeCoordsAndFreeText:
    def test_shifts_negative_explicit_coordinates_uniformly(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': -80, 'y': -40, 'w': 110, 'h': 52, 'text': 'Alpha'},
                {'t': 'box', 'id': 'b', 'x': 120, 'y': -40, 'w': 110, 'h': 52, 'text': 'Beta'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        a, b = res.spec['elements'][0], res.spec['elements'][1]
        assert a['x'] >= 0 and a['y'] >= 0
        # Relative spacing between a and b is strictly preserved
        assert (b['x'] - a['x']) == 200
        assert (b['y'] - a['y']) == 0
        assert any(act.target_id == 'canvas' and act.field == 'shift' for act in res.actions)

    def test_skips_negative_shift_on_extends_spec(self):
        # examples/17b-progressive-2.json uses `extends` with intentional y=-96 relative to 17a
        p = EXAMPLES / '17b-progressive-2.json'
        res = af.autofix_file(p, dry_run=True)
        assert res.changed is False
        assert res.actions == []

    def test_nudges_free_text_straddling_box_border(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'box1', 'x': 40, 'y': 60, 'w': 160, 'h': 60, 'text': 'Service'},
                {'t': 'text', 'id': 'cap', 'x': 60, 'y': 52, 'text': 'Annotation text', 'size': 16},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        assert any(a.target_id == 'cap' and a.field == 'y' for a in res.actions)


# ───────────────────────── 5. Monotonic Safety Guard & Structure Preservation ─────────────────────────
class TestSafetyGuardAndMetadata:
    def test_never_crashes_on_loi_and_never_mutates_input(self):
        bad_specs = [
            {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'color': 'nope', 'text': 'Bad'}]},
            {'elements': [{'t': 'arrow', 'from': 'missing1', 'to': 'missing2'}]},
            {'elements': [{'t': 'box', 'id': 'dup', 'x': 0, 'y': 0, 'w': 100, 'h': 50}, {'t': 'box', 'id': 'dup', 'x': 200, 'y': 0, 'w': 100, 'h': 50}]},
            {'style': 'invalid-style', 'elements': []},
            {},
        ]
        for bad in bad_specs:
            snap = copy.deepcopy(bad)
            res = af.autofix_spec(bad)
            assert bad == snap
            assert res.changed is False
            assert res.rounds == 0
            assert res.actions == []
            assert len(res.warnings_before) == 1
            assert res.warnings_after == res.warnings_before

    def test_monotonic_guard_rejects_candidate_that_worsens_warnings(self, monkeypatch):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 60, 'h': 24, 'text': 'Long Box Title'},
            ],
        }
        real_soat = vl.soat
        calls = {'n': 0}

        def hostile_soat(conv, hinh, lint_arrows, goc, sk=(), strat=None, spec_raw=None, *, ctx=None):
            calls['n'] += 1
            cung, nhac = real_soat(conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=ctx)
            # First call is baseline; any subsequent candidate call artificially gets MORE warnings
            if calls['n'] > 1:
                nhac = list(nhac) + ['synthetic extra warning 1', 'synthetic extra warning 2', 'synthetic extra warning 3']
            return cung, nhac

        monkeypatch.setattr(vl, 'soat', hostile_soat)
        res = af.autofix_spec(spec)
        assert res.changed is False
        assert res.actions == []
        assert res.spec == spec
        assert len(res.warnings_after) <= len(res.warnings_before)

    def test_monotonic_guard_catches_loi_during_candidate_eval(self, monkeypatch):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 60, 'h': 24, 'text': 'Long Box Title'},
            ],
        }
        real_dung = vc.dung
        calls = {'n': 0}

        def flaky_dung(els, *, ctx=None):
            calls['n'] += 1
            if calls['n'] > 1:
                raise vc.Loi('✗ simulated Loi failure during candidate evaluation')
            return real_dung(els, ctx=ctx)

        monkeypatch.setattr(vc, 'dung', flaky_dung)
        res = af.autofix_spec(spec)
        assert res.changed is False
        assert res.actions == []
        assert res.spec == spec

    def test_leaves_unfixable_semantic_warnings_untouched(self):
        # 4 accent colors (>3) is non-geometric; autofix must stop early without mutating
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'One', 'color': 'l3'},
                {'t': 'box', 'id': 'b', 'x': 160, 'y': 20, 'w': 100, 'h': 50, 'text': 'Two', 'color': 'l4'},
                {'t': 'box', 'id': 'c', 'x': 300, 'y': 20, 'w': 100, 'h': 50, 'text': 'Three', 'color': 'l6'},
                {'t': 'box', 'id': 'd', 'x': 440, 'y': 20, 'w': 100, 'h': 50, 'text': 'Four', 'color': 'err'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is False
        assert res.actions == []
        assert res.rounds == 0
        assert res.warnings_before == res.warnings_after
        assert any('accent colors' in w for w in res.warnings_after)

    def test_preserves_key_order_and_metadata(self):
        spec = {
            '$schema': '../assets/spec.schema.json',
            '_': 'Demo note with Tiếng Việt',
            'name': 'my-diagram',
            'strategy': 'mechanism',
            'style': 'clean',
            'palette': 'ocean',
            'theme': 'dark',
            'caption': 'Kiến trúc tổng thể',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 50, 'h': 24, 'text': 'Long Service Label', 'color': 'l4'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert list(res.spec.keys()) == list(spec.keys())
        for k in ('$schema', '_', 'name', 'strategy', 'style', 'palette', 'theme', 'caption'):
            assert res.spec[k] == spec[k]
        assert list(res.spec['elements'][0].keys()) == list(spec['elements'][0].keys())

    def test_max_rounds_zero_makes_no_changes(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 40, 'h': 20, 'text': 'Overflowing Box Text'},
            ],
        }
        res = af.autofix_spec(spec, max_rounds=0)
        assert res.changed is False
        assert res.rounds == 0
        assert res.actions == []
        assert len(res.warnings_before) >= 1


# ───────────────────────── 6. Idempotency ─────────────────────────
class TestIdempotency:
    @pytest.mark.parametrize('example_name', [
        '01-request-flow.json',
        '02-anatomy.json',
        '31-cloud-vpc-zones.json',
    ])
    def test_clean_examples_are_idempotent_no_ops(self, example_name):
        p = EXAMPLES / example_name
        spec = json.loads(p.read_text(encoding='utf-8'))
        res = af.autofix_spec(spec, base_dir=p.parent)
        assert res.changed is False
        assert res.actions == []
        assert res.rounds == 0
        assert res.warnings_before == []
        assert res.warnings_after == []

    def test_second_pass_after_autofix_is_no_op(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': -40, 'y': 20, 'w': 56, 'h': 24, 'text': 'Very Long Service'},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 20, 'w': 110, 'h': 52, 'text': 'Target'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'request', 'labelDy': 0},
            ],
        }
        first = af.autofix_spec(spec)
        assert first.changed is True
        assert first.warnings_after == []

        second = af.autofix_spec(first.spec)
        assert second.changed is False
        assert second.actions == []
        assert second.rounds == 0
        assert second.spec == first.spec


# ───────────────────────── 7. autofix_file & format_fix_report ─────────────────────────
class TestFileAndReporting:
    def _dirty_spec(self) -> dict:
        return {
            'caption': 'Luồng xử lý đơn hàng',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 56, 'h': 24, 'text': 'Dịch vụ Xác thực'},
                {'t': 'box', 'id': 'b', 'x': 300, 'y': 80, 'w': 110, 'h': 52, 'text': 'Máy chủ'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'gửi yêu cầu', 'labelDy': 0},
            ],
        }

    def test_autofix_file_dry_run_never_writes(self, tmp_path):
        src = tmp_path / 'dirty.json'
        out = tmp_path / 'should_not_exist.json'
        raw = json.dumps(self._dirty_spec(), indent=2, ensure_ascii=False)
        src.write_text(raw, encoding='utf-8')

        res = af.autofix_file(src, output=out, in_place=True, dry_run=True)
        assert res.changed is True
        assert res.warnings_after == []
        assert not out.exists()
        assert src.read_text(encoding='utf-8') == raw  # original untouched

    def test_autofix_file_output_writes_clean_utf8_json(self, tmp_path):
        src = tmp_path / 'dirty.json'
        out = tmp_path / 'nested' / 'fixed.json'
        raw = json.dumps(self._dirty_spec(), indent=2, ensure_ascii=False)
        src.write_text(raw, encoding='utf-8')

        res = af.autofix_file(src, output=out)
        assert res.changed is True
        assert res.warnings_after == []
        assert src.read_text(encoding='utf-8') == raw  # original untouched
        assert out.is_file()
        written_text = out.read_text(encoding='utf-8')
        assert 'Dịch vụ Xác thực' in written_text  # ensure_ascii=False preserved
        assert '\n  "caption":' in written_text  # indent=2 formatting
        loaded = json.loads(written_text)
        assert loaded == res.spec
        # Re-running on written file is clean
        verify = af.autofix_file(out, dry_run=True)
        assert verify.changed is False

    def test_autofix_file_in_place(self, tmp_path):
        src = tmp_path / 'dirty.json'
        src.write_text(json.dumps(self._dirty_spec(), ensure_ascii=False), encoding='utf-8')

        res = af.autofix_file(src, in_place=True)
        assert res.changed is True
        assert res.warnings_after == []
        reloaded = json.loads(src.read_text(encoding='utf-8'))
        assert reloaded == res.spec

        # Running in_place again on clean file leaves it unchanged
        content_before = src.read_text(encoding='utf-8')
        res2 = af.autofix_file(src, in_place=True)
        assert res2.changed is False
        assert src.read_text(encoding='utf-8') == content_before

    def test_autofix_file_handles_missing_and_invalid_json(self, tmp_path):
        res_missing = af.autofix_file(tmp_path / 'nope.json', dry_run=True)
        assert res_missing.changed is False
        assert len(res_missing.warnings_before) == 1

        bad = tmp_path / 'broken.json'
        bad.write_text('{not json', encoding='utf-8')
        res_bad = af.autofix_file(bad, dry_run=True)
        assert res_bad.changed is False
        assert len(res_bad.warnings_before) == 1

    def test_format_fix_report_text_and_json(self):
        dirty = self._dirty_spec()
        res = af.autofix_spec(dirty)

        txt = af.format_fix_report(res, as_json=False)
        assert 'Auto-fix:' in txt
        assert '[R1]' in txt
        assert '->' in txt
        assert 'labelDy' in txt

        js_str = af.format_fix_report(res, as_json=True)
        payload = json.loads(js_str)
        assert payload['changed'] is True
        assert payload['rounds'] == res.rounds
        assert payload['warnings_before_count'] == len(res.warnings_before)
        assert payload['warnings_after_count'] == len(res.warnings_after)
        assert payload['actions_count'] == len(res.actions)
        assert isinstance(payload['actions'], list) and len(payload['actions']) >= 2
        first_act = payload['actions'][0]
        assert {'target_id', 'field', 'old_value', 'new_value', 'reason', 'round_num'} <= set(first_act.keys())

        clean_res = af.autofix_spec(res.spec)
        clean_txt = af.format_fix_report(clean_res, as_json=False)
        assert 'no changes applied' in clean_txt
        clean_js = json.loads(af.format_fix_report(clean_res, as_json=True))
        assert clean_js['changed'] is False
        assert clean_js['actions'] == []
