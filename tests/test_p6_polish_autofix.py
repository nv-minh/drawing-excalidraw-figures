"""Tests for Phase P6 Item #2: Entity/Card Top-Tag Visual Polish & Auto-Fix v2."""
from __future__ import annotations

import copy
import json
import pathlib

import pytest

import ve_autofix as af
import ve_core as vc
import ve_layout as vlay
import ve_lint as vlint

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / 'examples'


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    """Return True if two (x0, y0, x1, y1) bounding boxes have positive area intersection."""
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


# ═══════════════════════ 1. Header-Strip Top-Tag Visual Polish ═══════════════════════
class TestHeaderStripTopTagPolish:
    @pytest.mark.parametrize('pos', ['tl', 'tc', 'tr', 'top'])
    def test_entity_top_tags_clear_header_title_band(self, pos):
        entity = {
            't': 'entity', 'id': 'users', 'x': 80, 'y': 100, 'w': 200,
            'name': 'users', 'fields': ['id  PK', 'email  UNIQUE', '+ avatar_url'],
            'tags': [{'text': '~ MOD', 'color': 'warn', 'pos': pos}],
        }
        sk, raw, hinh, lint_arrows, goc = vc.dung([entity])
        conv = af._build_lint_conv(sk, raw)
        cung, nhac = vlint.soat(conv, hinh, lint_arrows, goc, sk)
        assert cung == [] and nhac == []

        tag_box = next(s for s in sk if s.get('id') == 'users~gly~tag0')
        hdr_txt = next(t for t in conv if t.get('type') == 'text' and t.get('containerId') == 'users~hdr')
        tag_txt = next(t for t in conv if t.get('type') == 'text' and t.get('containerId') == 'users~gly~tag0')

        tag_bottom = tag_box['y'] + tag_box['height']
        assert tag_bottom <= entity['y'] + 5.0
        # Zero vertical/area overlap between tag box and header title text bbox
        tag_rect = (tag_box['x'], tag_box['y'], tag_box['x'] + tag_box['width'], tag_bottom)
        hdr_rect = (hdr_txt['x'], hdr_txt['y'], hdr_txt['x'] + hdr_txt['width'], hdr_txt['y'] + hdr_txt['height'])
        assert not _boxes_overlap(tag_rect, hdr_rect)
        assert tag_bottom < hdr_txt['y']
        assert tag_txt['y'] + tag_txt['height'] <= entity['y']

    def test_entity_multi_diff_tags_perched_cleanly_on_top_rim(self):
        entity = {
            't': 'entity', 'id': 'orders', 'x': 40, 'y': 120, 'w': 210,
            'name': 'orders', 'fields': ['id  PK', 'status', '+ shipped_at'],
            'tags': [
                {'text': '~ MOD', 'color': 'warn', 'pos': 'tl'},
                {'text': '+1 col', 'color': 'node', 'pos': 'tl'},
            ],
        }
        sk, raw, hinh, lint_arrows, goc = vc.dung([entity])
        conv = af._build_lint_conv(sk, raw)
        tags = sorted(
            (s for s in sk if str(s.get('id', '')).startswith('orders~gly~tag')),
            key=lambda s: s['x'],
        )
        assert len(tags) == 2
        # Side-by-side without overlapping each other, both sitting perched on top rim <= y + 5
        assert tags[0]['x'] + tags[0]['w' if 'w' in tags[0] else 'width'] < tags[1]['x']
        for tb in tags:
            assert tb['y'] + tb['height'] <= entity['y'] + 5.0
        hdr_txt = next(t for t in conv if t.get('type') == 'text' and t.get('containerId') == 'orders~hdr')
        for tb in tags:
            assert tb['y'] + tb['height'] < hdr_txt['y']

    @pytest.mark.parametrize('pos', ['tl', 'tc', 'tr'])
    def test_card_top_tags_clear_title_text_band(self, pos):
        card = {
            't': 'card', 'id': 'notes', 'x': 60, 'y': 140, 'w': 240,
            'title': 'Rollout Plan', 'text': 'Blue/green canary deploy',
            'tags': [{'text': 'SAFE', 'color': 'node', 'pos': pos}],
        }
        sk, raw, hinh, lint_arrows, goc = vc.dung([card])
        conv = af._build_lint_conv(sk, raw)
        cung, nhac = vlint.soat(conv, hinh, lint_arrows, goc, sk)
        assert cung == [] and nhac == []

        tag_box = next(s for s in sk if s.get('id') == 'notes~gly~tag0')
        title_txt = next(t for t in conv if t.get('type') == 'text' and t.get('text') == 'Rollout Plan')
        tag_bottom = tag_box['y'] + tag_box['height']
        assert tag_bottom <= card['y'] + 5.0
        assert tag_bottom < title_txt['y']

    @pytest.mark.parametrize('shape_type', ['table', 'uml', 'swimlane', 'frame', 'cloudzone', 'window', 'code'])
    def test_other_header_strip_shapes_lift_top_tags(self, shape_type):
        elem = {'t': shape_type, 'id': 'hdr_el', 'tags': [{'text': 'v2', 'pos': 'tl'}, {'text': 'prod', 'pos': 'tr'}]}
        tags = vlay.build_component_tags(elem, (100, 100, 220, 140), vc.ACCENT)
        assert len(tags) == 2
        for tb in tags:
            assert tb['y'] + tb['h'] <= 105.0
            assert tb['y'] + tb['h'] == pytest.approx(103.0, abs=0.5)

    def test_tc_alias_centers_tag_horizontally_above_shape(self):
        tags = vlay.build_component_tags(
            {'t': 'entity', 'id': 'u', 'tags': [{'text': 'v2', 'pos': 'tc'}]},
            (100, 100, 200, 120),
            vc.ACCENT,
        )
        assert len(tags) == 1
        tb = tags[0]
        assert tb['x'] + tb['w'] / 2.0 == pytest.approx(200.0, abs=1.0)
        assert tb['y'] + tb['h'] <= 100.0

    @pytest.mark.parametrize('elem', [
        {'t': 'box', 'id': 'b', 'tags': [{'text': 'v1', 'pos': 'tl'}]},
        {'t': 'service', 'id': 'svc', 'tags': [{'text': '×3', 'pos': 'tr'}]},
        {'t': 'db', 'id': 'pg', 'kind': 'sql', 'tags': [{'text': 'PRIMARY', 'pos': 'tl'}]},
        {'t': 'cache', 'id': 'rd', 'tags': [{'text': 'LRU', 'pos': 'tr'}]},
    ])
    def test_non_header_shapes_preserve_existing_border_centered_tag_placement(self, elem):
        tags = vlay.build_component_tags(elem, (100, 100, 160, 72), vc.ACCENT)
        assert len(tags) == 1
        tb = tags[0]
        # Existing placement: y - ph / 2 - 2 (protrudes ~11.5px below top border for ph=27)
        expected_y = round(100 - tb['h'] / 2.0 - 2.0, 1)
        assert tb['y'] == pytest.approx(expected_y, abs=0.2)
        assert tb['y'] + tb['h'] > 108.0


# ═══════════════════════ 2. Auto-Fix v2 Strategy A: Crowded Arrows & ER Rings ═══════════════════════
class TestAutoFixStrategyACrowdedArrowsAndER:
    def test_fixes_crowded_short_arrow_on_explicit_endpoints(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 100, 'h': 52, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'x': 180, 'y': 80, 'w': 100, 'h': 52, 'text': 'Server'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'validate request'},
            ],
        }
        orig = copy.deepcopy(spec)
        res = af.autofix_spec(spec)

        assert spec == orig
        assert res.changed is True
        assert any('no room left for the line' in w for w in res.warnings_before)
        assert res.warnings_after == []
        arrow = res.spec['elements'][2]
        assert 'labelDy' in arrow and arrow['labelDy'] != 0

        # Idempotent on 2nd pass
        res2 = af.autofix_spec(res.spec)
        assert res2.changed is False
        assert res2.warnings_after == []

    def test_fixes_crowded_short_arrow_on_relative_positioned_node(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 100, 'h': 52, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 44, 'w': 100, 'h': 52, 'text': 'Server'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'authenticate'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert any('no room left for the line' in w for w in res.warnings_before)
        assert res.warnings_after == []
        # Relative gap widened cleanly (<= 220px cap)
        b_fixed = res.spec['elements'][1]
        assert 44 < b_fixed['gap'] <= 220
        assert any(a.target_id == 'b' and a.field == 'gap' for a in res.actions)

    def test_relative_node_falls_back_to_labelDy_when_blocker_prevents_gap_expansion(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 100, 'h': 52, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 44, 'w': 100, 'h': 52, 'text': 'Server'},
                # Explicit box sitting right where widening `b.gap` would collide
                {'t': 'box', 'id': 'blocker', 'x': 290, 'y': 80, 'w': 100, 'h': 52, 'text': 'Blocker'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'authenticate'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        assert res.spec['elements'][1]['gap'] == 44  # preserved to avoid colliding with blocker
        assert 'labelDy' in res.spec['elements'][3]

    def test_fixes_crowded_short_arrow_on_dag_spec_by_widening_rank_gap(self):
        spec = {
            'layout': 'dag-lr',
            'layoutRankGap': 56,
            'elements': [
                {'t': 'box', 'id': 'a', 'w': 110, 'h': 52, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'w': 110, 'h': 52, 'text': 'Server'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'authenticate user'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert any('no room left for the line' in w for w in res.warnings_before)
        assert res.warnings_after == []
        assert 56 < res.spec['layoutRankGap'] <= 220

        res2 = af.autofix_spec(res.spec)
        assert res2.changed is False
        assert res2.warnings_after == []

    def test_dag_spec_respects_220px_cap_and_floats_very_long_label(self):
        spec = {
            'layout': 'dag-lr',
            'layoutRankGap': 60,
            'elements': [
                {'t': 'box', 'id': 'a', 'w': 110, 'h': 52, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'w': 110, 'h': 52, 'text': 'Server'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'authenticate user + verify JWT signature'},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        assert res.spec.get('layoutRankGap', 60) <= 220
        assert 'labelDy' in res.spec['elements'][2]

    def test_fixes_er_crowfoot_ring_collision_on_example_24(self):
        p = EXAMPLES / '24-er-crowfoot.json'
        spec = json.loads(p.read_text(encoding='utf-8'))
        orig = copy.deepcopy(spec)
        res = af.autofix_spec(spec, base_dir=p.parent)

        assert spec == orig
        assert res.changed is True
        assert any('zero-one/zero-many' in w for w in res.warnings_before)
        assert res.warnings_after == []

        # Also verify `ve_lint.soat()` on `_synth_conv` (matching `ve.py --dry-run`) is 100% clean
        els = vc.nap(p, preloaded=res.spec)
        sk, raw, hinh, la, goc = vc.dung(els)
        c_dry, n_dry = vlint.soat(vlint._synth_conv(sk, raw), hinh, la, goc, sk, res.spec.get('strategy'), spec_raw=els)
        assert c_dry == [] and n_dry == []

        # Idempotent on second pass
        res2 = af.autofix_spec(res.spec, base_dir=p.parent)
        assert res2.changed is False
        assert res2.actions == []
        assert res2.warnings_after == []

    def test_fixes_custom_zero_many_ring_collision(self):
        spec = {
            'strategy': 'data-model',
            'elements': [
                {'t': 'entity', 'id': 'u', 'x': 20, 'y': 40, 'w': 160, 'name': 'users', 'fields': ['id  PK']},
                {'t': 'entity', 'id': 'p', 'x': 280, 'y': 40, 'w': 160, 'name': 'posts', 'fields': ['id  PK', 'user_id  FK']},
                {'t': 'arrow', 'from': 'u', 'to': 'p', 'tail': 'one', 'head': 'zero-many',
                 'text': 'authors', 'size': 15, 'labelAt': 0.72, 'labelDy': -12},
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert any('zero-one/zero-many' in w for w in res.warnings_before)
        assert res.warnings_after == []


# ═══════════════════════ 3. Auto-Fix v2 Strategy B: Oversized Width / Smallest Text < 8.0px ═══════════════════════
class TestAutoFixStrategyBOversizedWidth:
    def _wide_dag_spec(self, *, dict_layout: bool = False) -> dict:
        nodes = [
            {'t': 'service', 'id': f's{i}', 'kind': 'worker', 'w': 170, 'h': 56, 'size': 14, 'text': f'Worker {i}'}
            for i in range(1, 7)
        ] + [
            {'t': 'db', 'id': 's7', 'kind': 'sql', 'w': 120, 'h': 68, 'size': 14, 'text': 'Store'},
        ]
        arrows = [
            {'t': 'arrow', 'from': f's{i}', 'to': f's{i+1}'}
            for i in range(1, 7)
        ]
        return {
            'layout': {'mode': 'dag-lr', 'rankGap': 90} if dict_layout else 'dag-lr',
            'elements': nodes + arrows,
        }

    def test_switches_overly_wide_dag_lr_string_to_dag_tb(self):
        spec = self._wide_dag_spec(dict_layout=False)
        orig = copy.deepcopy(spec)
        ev_before = af._evaluate_spec(spec)
        assert ev_before.scale_metrics is not None
        assert ev_before.scale_metrics.smallest_px < 8.0

        res = af.autofix_spec(spec)
        assert spec == orig
        assert res.changed is True
        assert res.spec['layout'] == 'dag-tb'
        assert any('below the 8.0px limit' in w for w in res.warnings_before)
        assert not any('below the 8.0px limit' in w for w in res.warnings_after)
        assert res.warnings_after == []

        ev_after = af._evaluate_spec(res.spec)
        assert ev_after.scale_metrics is not None
        assert ev_after.scale_metrics.smallest_px >= 8.0
        assert ev_after.scale_metrics.diagram_w < ev_before.scale_metrics.diagram_w

        # Idempotent on second pass
        res2 = af.autofix_spec(res.spec)
        assert res2.changed is False
        assert res2.actions == []
        assert res2.warnings_after == []

    def test_switches_overly_wide_dag_lr_dict_to_dag_tb(self):
        spec = self._wide_dag_spec(dict_layout=True)
        res = af.autofix_spec(spec)
        assert res.changed is True
        assert isinstance(res.spec['layout'], dict)
        assert res.spec['layout']['mode'] == 'dag-tb'
        assert res.spec['layout']['rankGap'] == 90
        ev_after = af._evaluate_spec(res.spec)
        assert ev_after.scale_metrics is not None and ev_after.scale_metrics.smallest_px >= 8.0

    def test_respects_wide_target_preset_without_unnecessary_flip(self):
        # 5 moderate stages fit comfortably in `target: "wide"` (col=1200, max_w=1440)
        spec = {
            'target': 'wide',
            'layout': 'dag-lr',
            'elements': [
                {'t': 'service', 'id': f's{i}', 'kind': 'worker', 'w': 150, 'h': 56, 'size': 15, 'text': f'Step {i}'}
                for i in range(1, 5)
            ] + [
                {'t': 'db', 'id': 's5', 'kind': 'sql', 'w': 110, 'h': 64, 'size': 15, 'text': 'DB'},
            ] + [
                {'t': 'arrow', 'from': f's{i}', 'to': f's{i+1}'}
                for i in range(1, 5)
            ],
        }
        res = af.autofix_spec(spec)
        assert res.changed is False
        assert res.spec['layout'] == 'dag-lr'
        assert res.warnings_after == []

    def test_compacts_excessive_explicit_horizontal_gaps(self):
        spec = {
            'elements': [
                {'t': 'service', 'id': 'a', 'kind': 'worker', 'x': 0, 'y': 60, 'w': 160, 'h': 56, 'size': 14, 'text': 'Ingest'},
                {'t': 'service', 'id': 'b', 'kind': 'worker', 'x': 420, 'y': 60, 'w': 160, 'h': 56, 'size': 14, 'text': 'Validate'},
                {'t': 'cache', 'id': 'c', 'x': 840, 'y': 60, 'w': 160, 'h': 56, 'size': 14, 'text': 'Cache'},
                {'t': 'db', 'id': 'd', 'kind': 'sql', 'x': 1260, 'y': 50, 'w': 120, 'h': 68, 'size': 14, 'text': 'Store'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
                {'t': 'arrow', 'from': 'b', 'to': 'c'},
                {'t': 'arrow', 'from': 'c', 'to': 'd'},
            ],
        }
        ev_before = af._evaluate_spec(spec)
        assert ev_before.scale_metrics is not None and ev_before.scale_metrics.smallest_px < 8.0

        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        ev_after = af._evaluate_spec(res.spec)
        assert ev_after.scale_metrics is not None
        assert ev_after.scale_metrics.smallest_px >= 8.0
        assert ev_after.scale_metrics.diagram_w <= ev_after.scale_metrics.max_w

        # Relative left-to-right ordering preserved and gaps remain clean
        xs = [e['x'] for e in res.spec['elements'][:4]]
        assert xs == sorted(xs)
        assert all(xs[i + 1] - (xs[i] + 160) >= 48 for i in range(3))

        # Idempotent on 2nd pass
        res2 = af.autofix_spec(res.spec)
        assert res2.changed is False
        assert res2.warnings_after == []

    def test_compacts_oversized_frame_horizontal_padding(self):
        spec = {
            'elements': [
                {'t': 'service', 'id': 'a', 'kind': 'worker', 'x': 200, 'y': 80, 'w': 160, 'h': 56, 'size': 14, 'text': 'API'},
                {'t': 'cache', 'id': 'b', 'x': 440, 'y': 80, 'w': 160, 'h': 56, 'size': 14, 'text': 'Redis'},
                {'t': 'frame', 'id': 'vpc', 'title': 'VPC', 'contains': ['a', 'b'], 'padX': 420},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        ev_before = af._evaluate_spec(spec)
        assert ev_before.scale_metrics is not None and ev_before.scale_metrics.smallest_px < 8.0

        res = af.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        assert res.spec['elements'][2]['padX'] == 26

    def test_unfixable_tightly_packed_wide_explicit_spec_stays_unchanged_with_warning(self):
        # 7 tightly packed wide boxes (30px gaps) have no >140px whitespace to compact
        spec = {
            'elements': [
                {'t': 'service', 'id': f's{i}', 'x': i * 210, 'y': 60, 'w': 180, 'h': 56, 'size': 14, 'text': f'Service {i}'}
                for i in range(7)
            ],
        }
        orig = copy.deepcopy(spec)
        res = af.autofix_spec(spec)
        assert res.changed is False
        assert res.spec == orig
        assert res.actions == []
        assert any('below the 8.0px limit' in w for w in res.warnings_after)


# ═══════════════════════ 4. Monotonic Guard & Loi Safety ═══════════════════════
class TestAutoFixV2SafetyAndMonotonicity:
    def test_monotonic_guard_rejects_dag_flip_when_candidate_worsens_warnings(self, monkeypatch):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'service', 'id': f's{i}', 'w': 170, 'h': 56, 'size': 14, 'text': f'Service {i}'}
                for i in range(1, 8)
            ] + [
                {'t': 'arrow', 'from': f's{i}', 'to': f's{i+1}'}
                for i in range(1, 7)
            ],
        }
        real_soat = vlint.soat
        calls = {'n': 0}

        def hostile_soat(conv, hinh, lint_arrows, goc, sk=(), strat=None, spec_raw=None, *, ctx=None):
            calls['n'] += 1
            cung, nhac = real_soat(conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=ctx)
            if calls['n'] > 1:
                cung = list(cung) + ['synthetic hard error']
            return cung, nhac

        monkeypatch.setattr(vlint, 'soat', hostile_soat)
        res = af.autofix_spec(spec)
        assert res.changed is False
        assert res.spec['layout'] == 'dag-lr'
        assert res.actions == []

    def test_loi_during_dag_candidate_eval_rolls_back_safely(self, monkeypatch):
        spec = {
            'layout': 'dag-lr',
            'layoutRankGap': 56,
            'elements': [
                {'t': 'box', 'id': 'a', 'w': 110, 'h': 52, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'w': 110, 'h': 52, 'text': 'Server'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'authenticate user'},
            ],
        }
        real_dung = vc.dung
        calls = {'n': 0}

        def flaky_dung(els, *, ctx=None):
            calls['n'] += 1
            if calls['n'] > 1:
                raise vc.Loi('✗ simulated Loi during v2 candidate eval')
            return real_dung(els, ctx=ctx)

        monkeypatch.setattr(vc, 'dung', flaky_dung)
        res = af.autofix_spec(spec)
        assert res.changed is False
        assert res.actions == []
        assert res.spec == spec
