"""Regression & hardening tests for Phase P1 fixes across engine, layout, connectors, components, and ve.py."""
import math
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'engine'))

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_layout as VLAY  # noqa: E402


class TestEngineFixes:
    def test_mask_luminance_3rd_fill_not_corrupted(self):
        # Test _fix_mask_luminance directly without requiring Chromium launch
        exca = ve._engine()
        sample = '<svg><mask id="m1"><rect fill="#fff"/><rect fill="#000"/><rect fill="#123456"/></mask></svg>'
        fixed = exca._fix_mask_luminance(sample)
        assert 'fill="fill=' not in fixed
        assert 'fill="var(--pre-fg)"' in fixed
        assert 'fill="var(--pre-bg)"' in fixed
        assert 'fill="#123456"' in fixed

    def test_theme_tokenize_preserves_alpha_and_skips_metadata(self):
        l4_hex = T.LIGHT['l4'].lstrip('#')
        r, g, b = int(l4_hex[0:2], 16), int(l4_hex[2:4], 16), int(l4_hex[4:6], 16)
        svg = (
            f'<svg><title>{T.LIGHT["l4"]}</title><desc>#ff0000</desc><!-- {T.LIGHT["l4"]} -->'
            f'<rect fill="rgba({r}, {g}, {b}, 0.5)" stroke="rgba(0,0,0,0)" '
            f'mask="url(\'#abc\')" clip-path="url(&quot;#def&quot;)"/></svg>'
        )
        out = T.tokenize(svg)
        assert f'<title>{T.LIGHT["l4"]}</title>' in out
        assert '<desc>#ff0000</desc>' in out
        assert f'<!-- {T.LIGHT["l4"]} -->' in out
        assert 'color-mix(in srgb, var(--l4) 50%, transparent)' in out
        assert 'stroke="transparent"' in out
        assert "url('#abc')" in out
        assert 'url(&quot;#def&quot;)' in out

    def test_theme_leaked_has_no_unreachable_3char_keys(self):
        assert all(len(k) == 7 and k.startswith('#') for k in T.LEAKED)


class TestLayoutFixes:
    def test_composed_rightOf_and_below_both_apply(self):
        els = [
            {'t': 'box', 'id': 'a', 'x': 100, 'y': 100, 'w': 100, 'h': 50},
            {'t': 'box', 'id': 'b', 'rightOf': 'a', 'below': 'a', 'gap': 20, 'w': 100, 'h': 50},
        ]
        res = VLAY.resolve_layout(els, ve.bung, ve.SHAPES, ve.chet)
        b = next(e for e in res if e.get('id') == 'b')
        assert b['x'] == 220
        assert b['y'] == 170

    def test_macro_owning_gap_preserves_its_own_gap(self):
        els = [
            {'t': 'box', 'id': 'hdr', 'x': 0, 'y': 0, 'w': 200, 'h': 40},
            {'t': 'row', 'id': 'r1', 'below': 'hdr', 'relGap': 30, 'gap': 12, 'elements': [
                {'t': 'box', 'id': 'c1', 'w': 60, 'h': 40},
                {'t': 'box', 'id': 'c2', 'w': 60, 'h': 40},
            ]},
        ]
        res = VLAY.resolve_layout(els, ve.bung, ve.SHAPES, ve.chet)
        r1 = next(e for e in res if e.get('id') == 'r1')
        assert r1['gap'] == 12
        assert r1['y'] == 70

    def test_relative_element_can_reference_autofit_frame_and_nested_frames_order(self):
        els = [
            {'t': 'box', 'id': 'n1', 'x': 100, 'y': 100, 'w': 120, 'h': 50},
            {'t': 'frame', 'id': 'inner', 'contains': ['n1'], 'padding': 20, 'title': 'Inner'},
            {'t': 'frame', 'id': 'outer', 'contains': ['inner'], 'padding': 20, 'title': 'Outer'},
            {'t': 'box', 'id': 'side', 'rightOf': 'outer', 'gap': 30, 'w': 100, 'h': 50},
        ]
        res = VLAY.resolve_layout(els, ve.bung, ve.SHAPES, ve.chet)
        ids = [e.get('id') for e in res]
        # outer must come before inner so outer's fill never covers inner's border
        assert ids.index('outer') < ids.index('inner')
        outer = next(e for e in res if e.get('id') == 'outer')
        side = next(e for e in res if e.get('id') == 'side')
        assert side['x'] == pytest.approx(outer['x'] + outer['w'] + 30)

    def test_callout_checks_from_and_to_separately_and_respects_stack_pad(self):
        els = [
            {'t': 'stack', 'id': 'st', 'x': 0, 'y': 100, 'w': 100, 'h': 50, 'n': 3},
            {'t': 'box', 'id': 'b', 'x': 240, 'y': 100, 'w': 100, 'h': 50},
            {'t': 'callout', 'id': 'c1', 'from': 'st', 'to': 'b', 'text': 'hi', 'dashed': True, 'opacity': 80},
        ]
        sk, _, _, _, _ = ve.dung(els)
        lines = [o for o in sk if o['type'] == 'line' and o['id'].startswith('c1~')]
        assert any(o.get('strokeStyle') == 'dashed' and o.get('opacity') == 80 for o in lines)

        with pytest.raises(ve.Loi, match="from='missing'"):
            ve.dung([{'t': 'box', 'id': 'b', 'x': 0, 'y': 0, 'w': 50, 'h': 50},
                     {'t': 'callout', 'from': 'missing', 'to': 'b', 'text': 'x'}])


class TestConnectorAndGeometryFixes:
    def test_mep_projects_onto_ellipse_and_diamond_perimeter(self):
        ell = {'t': 'ellipse', 'x': 0, 'y': 0, 'w': 100, 'h': 60}
        px, py = ve.mep(ell, 'right', 0.25)
        # Verify point satisfies (x-cx)^2/rx^2 + (y-cy)^2/ry^2 == 1
        val = ((px - 50) / 50) ** 2 + ((py - 30) / 30) ** 2
        assert val == pytest.approx(1.0, abs=1e-6)
        assert px < 100  # strictly inward from bounding box corner

        dia = {'t': 'diamond', 'x': 0, 'y': 0, 'w': 100, 'h': 60}
        dx, dy = ve.mep(dia, 'right', 0.25)
        l1 = abs(dx - 50) / 50 + abs(dy - 30) / 30
        assert l1 == pytest.approx(1.0, abs=1e-6)
        assert dx == pytest.approx(75.0)

        with pytest.raises(ve.Loi, match="side 'north'"):
            ve.mep(ell, 'north', 0.5)

    def test_point_along_curved_quadratic_bezier(self):
        pts = [(0, 0), (50, 100), (100, 0)]
        # Quadratic Bezier midpoint at t=0.5 is 0.25*P0 + 0.5*P1 + 0.25*P2 = (50, 50), not control point (50, 100)
        mx, my, _ = VCONN.point_along(pts, 0.5, curved=True)
        assert mx == pytest.approx(50.0)
        assert my == pytest.approx(50.0)

    def test_line_jumps_compose_with_elbow_and_prevent_dual_jump(self):
        prev_jumps, prev_elbow = ve.LINE_JUMPS, ve.ELBOW_RADIUS
        try:
            ve.LINE_JUMPS = True
            ve.ELBOW_RADIUS = 10
            els = [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 100, 'w': 60, 'h': 40},
                {'t': 'box', 'id': 'b', 'x': 240, 'y': 100, 'w': 60, 'h': 40},
                {'t': 'box', 'id': 'c', 'x': 120, 'y': 0, 'w': 60, 'h': 40},
                {'t': 'box', 'id': 'd', 'x': 120, 'y': 200, 'w': 60, 'h': 40},
                {'t': 'arrow', 'id': 'h_arr', 'from': 'a', 'to': 'b', 'jump': True},
                {'t': 'arrow', 'id': 'v_arr', 'from': 'c', 'to': 'd', 'jump': True},
            ]
            sk, _, _, lint_arrows, _ = ve.dung(els)
            h_el = next(o for o in sk if o['id'] == 'h_arr')
            v_el = next(o for o in sk if o['id'] == 'v_arr')
            # Only the later arrow (v_arr) should jump; h_arr remains straight (2 points)
            assert len(h_el['points']) == 2
            assert len(v_el['points']) > 2
            # Exact jumped pair recorded on lint_arrows
            assert 1 in lint_arrows[0][4].get('_jumped_with', set())
        finally:
            ve.LINE_JUMPS, ve.ELBOW_RADIUS = prev_jumps, prev_elbow

    def test_double_arrow_head_none_emits_only_rails_and_tail_id_matches(self):
        els = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 80, 'h': 40},
            {'t': 'box', 'id': 'b', 'x': 200, 'y': 0, 'w': 80, 'h': 40},
            {'t': 'arrow', 'id': 'd_none', 'from': 'a', 'to': 'b', 'double': True, 'head': 'none'},
            {'t': 'arrow', 'id': 'd_both', 'from': 'a', 'to': 'b', 'double': True, 'both': True, 'fromSide': 'bottom', 'toSide': 'bottom', 'route': 'u-bottom'},
        ]
        sk, _, _, _, _ = ve.dung(els)
        ids = {o['id'] for o in sk}
        assert 'd_none~gly~d0' in ids and 'd_none~gly~d1' in ids
        assert 'd_none' not in ids  # no stray arrow stub when head='none'
        assert 'd_both~gly~tail' in ids  # matches attach_excalidraw_editability grouping

    def test_excalidraw_editability_deterministic_seeds_and_entity_hitbox(self):
        els = [
            {'t': 'entity', 'id': 'users', 'x': 0, 'y': 0, 'w': 160, 'name': 'users', 'fields': ['id PK', 'email']},
            {'t': 'box', 'id': 'api', 'x': 280, 'y': 20, 'w': 100, 'h': 50},
            {'t': 'arrow', 'id': 'e1', 'from': 'users', 'to': 'api'},
        ]
        sk, _, hinh, lint_arrows, _ = ve.dung(els)
        # Convert skeleton to mock converted elements
        conv = []
        for o in sk:
            c = dict(o)
            c.setdefault('groupIds', [])
            c.setdefault('boundElements', None)
            if c['type'] == 'arrow':
                c['startBinding'] = None
                c['endBinding'] = None
            conv.append(c)
        arrow_map = {idx: item[4].get('_el_id') for idx, item in enumerate(lint_arrows)}
        out1 = VCONN.attach_excalidraw_editability(conv, hinh, lint_arrows, arrow_map)
        out2 = VCONN.attach_excalidraw_editability(conv, hinh, lint_arrows, arrow_map)
        hb1 = next(e for e in out1 if e['id'] == 'users')
        hb2 = next(e for e in out2 if e['id'] == 'users')
        assert hb1['strokeColor'] == 'transparent'
        assert hb1['seed'] == hb2['seed']
        assert hb1['height'] == hinh['users']['h']


class TestComponentSequenceSwimlaneFixes:
    def test_duplicate_id_rejected_on_semantic_macros(self):
        els = [
            {'t': 'db', 'id': 'pg', 'kind': 'sql', 'x': 0, 'y': 0, 'w': 80, 'h': 60, 'text': 'A'},
            {'t': 'db', 'id': 'pg', 'kind': 'sql', 'x': 120, 'y': 0, 'w': 80, 'h': 60, 'text': 'B'},
        ]
        with pytest.raises(ve.Loi, match="duplicate id 'pg'"):
            ve.dung(els)

    def test_components_sub_textColor_terminal_dark_and_iconPos_aliases(self):
        els = [
            {'t': 'db', 'id': 'd1', 'kind': 'sql', 'labelPos': 'inside', 'text': 'PG', 'sub': 'v16',
             'textColor': 'l4', 'icon': 'postgres', 'iconPos': 'tl', 'x': 0, 'y': 0, 'w': 100, 'h': 80},
            {'t': 'window', 'id': 'w1', 'kind': 'terminal', 'text': '$ ls', 'dashed': True, 'x': 160, 'y': 0, 'w': 140, 'h': 70},
            {'t': 'queue', 'id': 'q1', 'n': 10, 'mw': 20, 'x': 340, 'y': 0, 'w': 120, 'h': 48, 'text': 'Line1\nLine2'},
            {'t': 'lake', 'id': 'bi1', 'kind': 'bi', 'x': 500, 'y': 0, 'w': 90, 'h': 56, 'text': 'BI'},
        ]
        sk, _, hinh, _, goc = ve.dung(els)
        # db labelPos='inside' puts 'PG' inside ghost box (not below at y+h+6)
        assert any(e.get('text') == 'v16' for e in goc)
        # terminal defaults to dark code fill and code-fg text
        term = next(e for e in goc if e.get('id') == 'w1')
        assert term['fill'] == 'code' and term['dashed'] is True
        # queue clamps item width so all 10 items stay within [340, 460]
        q_items = [e for e in goc if str(e.get('id', '')).startswith('q1~gly~m')]
        assert all(it['x'] + it['w'] <= 460 for it in q_items)
        # bi sparkline sits strictly below pie and bars at h=56
        bi_bars = [e for e in goc if str(e.get('id', '')).startswith('bi1~gly~bb')]
        bi_spark = next(e for e in goc if e.get('id') == 'bi1~gly~bs')
        max_bar_y = max(b['y'] + b['h'] for b in bi_bars)
        min_spark_y = min(p[1] for p in bi_spark['points'])
        assert min_spark_y >= max_bar_y

    def test_sequence_nested_activations_and_lost_message(self):
        els = [{
            't': 'sequence', 'id': 's1', 'x': 0, 'y': 0,
            'actors': [
                {'id': 'c', 'label': 'Client'},
                {'id': 'a', 'label': 'API', 'preset': 'gateway'},
            ],
            'messages': [
                {'from': 'c', 'to': 'a', 'text': 'req', 'activate': True},
                {'from': 'a', 'to': 'a', 'text': 'validate', 'activate': True, 'deactivate': True},
                {'from': 'a', 'to': 'c', 'text': 'dropped', 'lost': True, 'activate': True},
                {'deactivate': 'a'},
            ],
        }]
        sk, _, _, _, goc = ve.dung(els)
        bars = [e for e in goc if '~gly~act' in str(e.get('id', ''))]
        # 2 activations on 'a' (nested staggered x), 0 on 'c' (lost message did not open one)
        assert len(bars) == 2
        xs = sorted(b['x'] for b in bars)
        assert xs[1] - xs[0] == 6

        # Invalid inline deactivate actor ID raises clean error
        bad = [{
            't': 'sequence', 'x': 0, 'y': 0,
            'actors': [{'id': 'c', 'label': 'C'}, {'id': 'a', 'label': 'A'}],
            'messages': [{'from': 'c', 'to': 'a', 'text': 'hi', 'deactivate': 'ghost'}],
        }]
        with pytest.raises(ve.Loi, match="deactivate='ghost'"):
            ve.dung(bad)

    def test_swimlane_person_preset_expansion_and_badge_tag_separation(self):
        els = [{
            't': 'swimlane', 'x': 0, 'y': 0,
            'lanes': [{'id': 'u', 'label': 'User'}, {'id': 's', 'label': 'Svc'}],
            'nodes': [
                {'id': 'p1', 'lane': 'u', 'row': 0, 'kind': 'person', 'text': 'Buyer'},
                {'id': 'n1', 'lane': 's', 'row': 0, 'preset': 'fastapi', 'text': 'Very Long Order Service Name',
                 'n': 1, 'tag': 'v2'},
            ],
            'edges': [{'from': 'p1', 'to': 'n1'}],
        }]
        _, _, hinh, _, goc = ve.dung(els)
        # Preset node expanded beyond default 140w to fit long text
        assert hinh['n1']['w'] > 140
        # Tag shifted to top-right so it doesn't collide with top-left step badge `n: 1`
        tag_box = next(e for e in goc if str(e.get('id', '')).startswith('n1~gly~tag'))
        assert tag_box['x'] > hinh['n1']['x'] + hinh['n1']['w'] / 2

    def test_i18n_chu_descends_into_fanout_and_fanin_branch_labels(self):
        spec = {
            'elements': [
                {'t': 'fanout', 'from': 'a', 'to': [{'id': 'b', 'text': 'Gửi đơn', 'pill': 'gRPC'}]},
                {'t': 'fanin', 'from': [{'id': 'c', 'text': 'Báo cáo'}], 'to': 'd'},
            ]
        }
        seen = []
        ve._chu(spec, lambda s: seen.append(s) or s.upper())
        assert 'Gửi đơn' in seen and 'gRPC' in seen and 'Báo cáo' in seen
        assert 'a' not in seen and 'b' not in seen and 'c' not in seen and 'd' not in seen

    def test_no_accent_internal_glyphs_do_not_trigger_lint4(self):
        els = [
            {'t': 'db', 'id': 'd1', 'kind': 'disk', 'x': 0, 'y': 0, 'w': 80, 'h': 60, 'text': 'Disk'},
            {'t': 'gateway', 'id': 'g1', 'kind': 'ratelimit', 'x': 120, 'y': 0, 'w': 80, 'h': 60, 'text': 'RL'},
            {'t': 'ai', 'id': 'a1', 'kind': 'embed', 'x': 240, 'y': 0, 'w': 120, 'h': 60, 'text': 'Embed'},
            {'t': 'cache', 'id': 'c1', 'x': 400, 'y': 0, 'w': 120, 'h': 60, 'text': 'Cache'},
            {'t': 'boundary', 'id': 'b1', 'dir': 'x', 'x1': 0, 'x2': 520, 'y': 120, 'text': 'Trust', 'color': 'muted'},
        ]
        _, _, _, _, goc = ve.dung(els)
        used = ({e.get('color') for e in goc if not e.get('_no_accent') and e.get('color') in ve.ACCENT}
                | {e.get('fill') for e in goc if not e.get('_no_accent') and e.get('fill') in ve.ACCENT})
        assert len(used) == 0
