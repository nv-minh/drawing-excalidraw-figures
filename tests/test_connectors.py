"""Unit tests for Phase A: connectors, routing, edge decorations, Excalidraw editability, and bug fixes."""
import copy

import pytest

import theme as T
import ve
import ve_connectors as VCONN


# ── Bug fixes ────────────────────────────────────────────────────────
class TestPhaseABugFixes:
    def test_doc_supports_icon_badge(self):
        els = ve.bung([{'t': 'doc', 'id': 'cfg', 'x': 0, 'y': 0, 'w': 90, 'h': 70, 'text': 'nginx.conf', 'icon': 'nginx'}])
        assert any(e.get('t') == 'image' or '~ico~' in str(e.get('id', '')) for e in els)

    @pytest.mark.parametrize('preset', ['nvidia', 'cisco', 'webhook', 'argocd', 'snowflake', 'ethereum', 'pod', 'websocket'])
    def test_row_measures_extended_family_presets_without_wh(self, preset):
        w, h = ve._co_phan_tu({'t': 'node', 'preset': preset})
        assert w > 0 and h > 0
        els = ve.bung([{'t': 'row', 'x': 0, 'y': 0, 'gap': 30, 'elements': [
            {'t': 'node', 'preset': preset, 'id': 'a'},
            {'t': 'node', 'preset': preset, 'id': 'b'},
        ]}])
        ancs = [e for e in els if e.get('t') == 'anchor' and e.get('id') in ('a', 'b')]
        assert len(ancs) == 2
        assert ancs[1]['x'] > ancs[0]['x'] + ancs[0]['w']


# ── Fillet corners & line jumps ──────────────────────────────────────
class TestGeometry:
    def test_fillet_corners_rounds_90_deg_turn(self):
        pts = [(0, 0), (100, 0), (100, 100)]
        fil = VCONN.fillet_corners(pts, radius=10)
        assert len(fil) == 7  # start + 5 arc points + end
        assert fil[0] == (0, 0) and fil[-1] == (100, 100)
        # Straight entry ends at x=90, straight exit starts at y=10
        assert fil[1] == (90.0, 0.0)
        assert fil[5] == (100.0, 10.0)
        # Midpoint of quadratic bezier at t=0.5 is (97.5, 2.5)
        assert abs(fil[3][0] - 97.5) < 1e-6 and abs(fil[3][1] - 2.5) < 1e-6

    def test_fillet_corners_clamps_on_short_segment(self):
        pts = [(0, 0), (12, 0), (12, 12)]
        fil = VCONN.fillet_corners(pts, radius=20)
        # Clamped to 0.42 * 12 = 5.04 -> entry at x = 6.96
        assert fil[1][0] > 6.5 and fil[1][0] < 7.5

    def test_apply_line_jumps_inserts_bridge_arc(self):
        horiz = [(0, 50), (200, 50)]
        vert = [((100, 0), (100, 100))]
        jumped = VCONN.apply_line_jumps(horiz, vert, radius=6)
        assert len(jumped) == 7  # start + 5 arc pts + end
        # Peak of jump on horizontal line arches upward (y < 50)
        ys = [p[1] for p in jumped]
        assert min(ys) == pytest.approx(44.0, abs=0.1)


# ── U-turn & auto-routing ────────────────────────────────────────────
class TestRouting:
    ROW3 = [
        {'t': 'box', 'id': 'a', 'x': 0, 'y': 100, 'w': 100, 'h': 60, 'text': 'A'},
        {'t': 'node', 'preset': 'redis', 'id': 'mid', 'x': 180, 'y': 100},
        {'t': 'box', 'id': 'b', 'x': 380, 'y': 100, 'w': 100, 'h': 60, 'text': 'B'},
    ]

    @pytest.mark.parametrize('route,expected_check', [
        ('u-top', lambda pts: min(p[1] for p in pts) < 80),
        ('u-bottom', lambda pts: max(p[1] for p in pts) > 180),
        ('u-left', lambda pts: min(p[0] for p in pts) < -20),
        ('u-right', lambda pts: max(p[0] for p in pts) > 500),
    ])
    def test_u_routes(self, route, expected_check):
        sk, _, hinh, lint, _ = ve.dung(self.ROW3 + [{'t': 'arrow', 'from': 'a', 'to': 'b', 'route': route}])
        pts = lint[0][2]
        assert len(pts) == 4
        assert expected_check(pts)

    def test_auto_route_avoids_semantic_component_obstacle(self):
        sk, _, hinh, lint, _ = ve.dung(self.ROW3 + [{'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'auto'}])
        pts = lint[0][2]
        than = ve._obstacles(hinh)
        assert ve._xuyen(pts, hinh['a'], hinh['b'], than, co=-6) is None

    def test_elbow_corner_fillet_on_routed_arrow(self):
        sk, _, _, lint, _ = ve.dung(self.ROW3 + [{'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'u-top', 'elbow': True}])
        ar = next(o for o in sk if o['type'] == 'arrow')
        # Logical lint pts keep 4 waypoints, drawn arrow has filleted corners (2 turns -> 12 pts)
        assert len(lint[0][2]) == 4
        assert len(ar['points']) > 4
        assert ar['roundness'] is None


# ── Auto port spread ─────────────────────────────────────────────────
class TestAutoSpread:
    def test_spreads_three_arrows_entering_same_edge(self):
        spec = [
            {'t': 'box', 'id': 's1', 'x': 0, 'y': 0, 'w': 90, 'h': 44, 'text': 'S1'},
            {'t': 'box', 'id': 's2', 'x': 0, 'y': 80, 'w': 90, 'h': 44, 'text': 'S2'},
            {'t': 'box', 'id': 's3', 'x': 0, 'y': 160, 'w': 90, 'h': 44, 'text': 'S3'},
            {'t': 'box', 'id': 'pg', 'x': 220, 'y': 50, 'w': 100, 'h': 100, 'text': 'PG'},
            {'t': 'arrow', 'from': 's1', 'to': 'pg', 'toSide': 'left'},
            {'t': 'arrow', 'from': 's2', 'to': 'pg', 'toSide': 'left'},
            {'t': 'arrow', 'from': 's3', 'to': 'pg', 'toSide': 'left'},
        ]
        _, _, _, lint, _ = ve.dung(spec)
        end_ys = [item[2][-1][1] for item in lint]
        # Distinct and ordered top-to-bottom so arrows never cross or collide
        assert end_ys[0] < end_ys[1] < end_ys[2]
        assert end_ys[1] - end_ys[0] >= 15

    def test_opposing_pair_stays_parallel(self):
        spec = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 60, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'x': 220, 'y': 0, 'w': 100, 'h': 60, 'text': 'B'},
            {'t': 'arrow', 'from': 'a', 'to': 'b'},
            {'t': 'arrow', 'from': 'b', 'to': 'a'},
        ]
        _, _, _, lint, _ = ve.dung(spec)
        p1, p2 = lint[0][2], lint[1][2]
        # Each arrow is horizontal and at a distinct y
        assert abs(p1[0][1] - p1[-1][1]) < 1.0
        assert abs(p2[0][1] - p2[-1][1]) < 1.0
        assert abs(p1[0][1] - p2[0][1]) >= 15


# ── High-level connector macros ──────────────────────────────────────
class TestConnectorMacros:
    HUB = [
        {'t': 'box', 'id': 'lb', 'x': 0, 'y': 80, 'w': 100, 'h': 60, 'text': 'LB'},
        {'t': 'box', 'id': 's1', 'x': 240, 'y': 0, 'w': 100, 'h': 50, 'text': 'S1'},
        {'t': 'box', 'id': 's2', 'x': 240, 'y': 85, 'w': 100, 'h': 50, 'text': 'S2'},
        {'t': 'box', 'id': 's3', 'x': 240, 'y': 170, 'w': 100, 'h': 50, 'text': 'S3'},
        {'t': 'box', 'id': 'pg', 'x': 480, 'y': 80, 'w': 100, 'h': 60, 'text': 'PG'},
    ]

    def test_fanout_and_fanin(self):
        spec = self.HUB + [
            {'t': 'fanout', 'from': 'lb', 'to': ['s1', {'id': 's2', 'text': 'hot'}, 's3'], 'color': 'l4', 'text': 'HTTP'},
            {'t': 'fanin', 'from': ['s1', 's2', 's3'], 'to': 'pg', 'color': 'node', 'text': 'SQL'},
        ]
        sk, _, _, lint, _ = ve.dung(spec)
        # 3 fanout branch arrows + 1 fanin trunk arrow = 4 arrows
        arrows = [o for o in sk if o['type'] == 'arrow']
        assert len(arrows) == 4
        assert any(o.get('type') == 'text' and o.get('text') == 'HTTP' for o in sk)

    def test_pair_macro_parallel_and_curved(self):
        spec = self.HUB[:2] + [
            {'t': 'pair', 'from': 'lb', 'to': 's1', 'req': 'GET /x', 'res': '200 OK', 'color': 'l4', 'resColor': 'node'},
        ]
        sk, _, _, lint, _ = ve.dung(spec)
        arrows = [o for o in sk if o['type'] == 'arrow']
        assert len(arrows) == 2
        assert arrows[0]['strokeStyle'] == 'solid'
        assert arrows[1]['strokeStyle'] == 'dashed'
        texts = [o['text'] for o in sk if o['type'] == 'text']
        assert 'GET /x' in texts and '200 OK' in texts

        # Curved mode
        spec_c = self.HUB[:2] + [{'t': 'pair', 'from': 'lb', 'to': 's1', 'req': 'ping', 'res': 'pong', 'curved': True}]
        sk_c, *_ = ve.dung(spec_c)
        ar_c = [o for o in sk_c if o['type'] == 'arrow']
        assert all(a['roundness'] == {'type': 2} for a in ar_c)


# ── Edge decorations: double, step, pill ─────────────────────────────
class TestEdgeDecorations:
    BASE = [
        {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'},
        {'t': 'box', 'id': 'b', 'x': 280, 'y': 0, 'w': 100, 'h': 50, 'text': 'B'},
    ]

    def test_double_line_emits_two_rails_and_head(self):
        sk, *_ = ve.dung(self.BASE + [{'t': 'arrow', 'from': 'a', 'to': 'b', 'double': True, 'text': 'WAL sync'}])
        rails = [o for o in sk if '~gly~d' in str(o.get('id', '')) and o['type'] == 'line']
        assert len(rails) == 2
        assert any(o['type'] == 'arrow' and o.get('endArrowhead') == 'arrow' for o in sk)

    def test_step_badge_and_protocol_pill(self):
        sk, *_ = ve.dung(self.BASE + [
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'step': 1, 'protocol': 'GRPC', 'color': 'l4'},
        ])
        assert any(o.get('id', '').endswith('~gly~sb') and o['type'] == 'ellipse' for o in sk)
        pill = next(o for o in sk if o.get('id', '').endswith('~gly~pl'))
        assert pill['label']['text'] == 'GRPC'
        assert pill['width'] >= 56

    def test_label_style_pill_replaces_default_arrow_label(self):
        sk, *_ = ve.dung(self.BASE + [
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'mTLS', 'labelStyle': 'pill', 'color': 'l4', 'pillFill': 'l4'},
        ])
        ar = next(o for o in sk if o['type'] == 'arrow')
        assert 'label' not in ar
        pill = next(o for o in sk if o.get('id', '').endswith('~gly~pl'))
        # l4 on fill-l4 drops text to ink for dark-mode contrast
        assert pill['label']['strokeColor'] == T.LIGHT['ink']

    def test_line_jump_exempts_crossing_lint(self):
        spec = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 80, 'w': 60, 'h': 40, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'x': 240, 'y': 80, 'w': 60, 'h': 40, 'text': 'B'},
            {'t': 'box', 'id': 'c', 'x': 120, 'y': 0, 'w': 60, 'h': 40, 'text': 'C'},
            {'t': 'box', 'id': 'd', 'x': 120, 'y': 160, 'w': 60, 'h': 40, 'text': 'D'},
            {'t': 'arrow', 'from': 'a', 'to': 'b'},
            {'t': 'arrow', 'from': 'c', 'to': 'd', 'jump': True},
        ]
        sk, raw, hinh, lint, goc = ve.dung(spec)
        ar_cd = [o for o in sk if o['type'] == 'arrow'][1]
        assert len(ar_cd['points']) == 7  # jumped bridge inserted
        # Mock conv from sk for lint 2e check
        conv = [dict(o, width=o.get('width', 40), height=o.get('height', 40)) for o in sk]
        _hard, nudges = ve.soat(conv, hinh, lint, goc, sk)
        assert not any('crosses arrow' in n for n in nudges)


# ── Excalidraw groupIds & arrow bindings ─────────────────────────────
class TestExcalidrawEditability:
    def test_composite_components_get_group_ids(self):
        spec = [
            {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'x': 0, 'y': 0},
            {'t': 'node', 'preset': 'redis', 'id': 'rd', 'x': 200, 'y': 0},
            {'t': 'arrow', 'from': 'rd', 'to': 'pg'},
        ]
        sk, raw, hinh, lint, _ = ve.dung(spec)
        pg_els = [o for o in sk if 'grp_pg' in (o.get('groupIds') or [])]
        rd_els = [o for o in sk if 'grp_rd' in (o.get('groupIds') or [])]
        assert len(pg_els) >= 4
        assert len(rd_els) >= 3

    def test_attach_bindings_for_box_and_line_only_db(self):
        spec = [
            {'t': 'box', 'id': 'api', 'x': 0, 'y': 0, 'w': 120, 'h': 60, 'text': 'API'},
            {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'x': 260, 'y': 0},
            {'t': 'arrow', 'from': 'api', 'to': 'pg', 'text': 'SQL'},
        ]
        sk, raw, hinh, lint, _ = ve.dung(spec)
        # Simulate converted elements with default empty bindings
        fake_conv = []
        for o in sk:
            c = copy.deepcopy(o)
            c.setdefault('groupIds', [])
            c.setdefault('boundElements', None)
            if c['type'] == 'arrow':
                c['startBinding'] = None
                c['endBinding'] = None
            fake_conv.append(c)
        arrow_id_map = {idx: item[4].get('_el_id') for idx, item in enumerate(lint)}
        out = VCONN.attach_excalidraw_editability(fake_conv, hinh, lint, arrow_id_map)
        ar = next(e for e in out if e['type'] == 'arrow')
        assert ar['startBinding']['elementId'] == 'api'
        assert ar['endBinding'] is not None
        assert 0.0 <= ar['startBinding']['fixedPoint'][0] <= 1.0
        api_el = next(e for e in out if e['id'] == 'api')
        assert {'id': ar['id'], 'type': 'arrow'} in api_el['boundElements']
        pg_target = next(e for e in out if e['id'] == ar['endBinding']['elementId'])
        assert {'id': ar['id'], 'type': 'arrow'} in pg_target['boundElements']
        assert 'grp_pg' in pg_target['groupIds']

    def test_i18n_extracts_pair_labels_and_skips_connector_flags(self):
        spec = {'elements': [
            {'t': 'pair', 'from': 'a', 'to': 'b', 'req': 'Đọc dữ liệu', 'res': 'Trả về JSON',
             'reqColor': 'l4', 'resColor': 'node', 'labelStyle': 'pill'},
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'u-top', 'elbow': True, 'protocol': 'gRPC'},
        ]}
        extracted = []
        ve._chu(spec, lambda s: extracted.append(s) or s)
        assert 'Đọc dữ liệu' in extracted and 'Trả về JSON' in extracted and 'gRPC' in extracted
        for skip in ('u-top', 'pill', 'l4', 'node'):
            assert skip not in extracted
