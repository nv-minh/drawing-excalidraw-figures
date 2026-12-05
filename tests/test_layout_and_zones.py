"""Unit tests for Phase B: relative positioning, auto-fit frames, zones, boundaries, callouts, tags, sequence activations, swimlane presets."""
import pytest

import ve
import ve_layout as VLAY


class TestRelativePositioning:
    def test_right_of_below_and_center_y(self):
        spec = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 100, 'w': 100, 'h': 60, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'w': 120, 'h': 50, 'text': 'B', 'rightOf': 'a', 'gap': 50},
            {'t': 'box', 'id': 'c', 'w': 120, 'h': 50, 'text': 'C', 'below': 'b', 'gap': 30},
            {'t': 'box', 'id': 'd', 'w': 100, 'h': 60, 'text': 'D', 'rightOf': 'b', 'gap': 60, 'centerY': ['b', 'c']},
        ]
        _, _, hinh, _, _ = ve.dung(spec)
        assert hinh['b']['x'] == pytest.approx(150.0, abs=1)
        assert hinh['b']['y'] == pytest.approx(105.0, abs=1)   # centered vertically with A (100..160 -> mid 130 -> 130-25=105)
        assert hinh['c']['x'] == pytest.approx(150.0, abs=1)
        assert hinh['c']['y'] == pytest.approx(185.0, abs=1)   # 105 + 50 + 30
        mid_bc = (hinh['b']['y'] + hinh['c']['y'] + hinh['c']['h']) / 2
        assert hinh['d']['y'] + hinh['d']['h'] / 2 == pytest.approx(mid_bc, abs=1)

    def test_below_clears_db_bottom_label(self):
        spec = [
            {'t': 'node', 'preset': 'postgres', 'id': 'pg1', 'x': 0, 'y': 0, 'text': 'Primary'},
            {'t': 'node', 'preset': 'postgres', 'id': 'pg2', 'below': 'pg1', 'gap': 24, 'text': 'Replica'},
        ]
        _, _, hinh, _, _ = ve.dung(spec)
        # pg2 must start well below pg1's cylinder + bottom label (~20px) + 24px gap
        assert hinh['pg2']['y'] >= hinh['pg1']['y'] + hinh['pg1']['h'] + 40

    def test_unknown_ref_raises_clear_error(self):
        with pytest.raises(ve.Loi, match="rightOf='nope' matches no earlier placed element id"):
            ve.dung([{'t': 'box', 'id': 'a', 'w': 80, 'h': 40, 'rightOf': 'nope'}])


class TestAutoFitFramesAndZones:
    def test_nested_contains_frames_resolve_topologically(self):
        spec = [
            {'t': 'frame', 'id': 'vpc', 'zone': 'vpc', 'title': 'Prod VPC', 'sub': '10.0.0.0/16',
             'contains': ['sub1'], 'padding': 24},
            {'t': 'frame', 'id': 'sub1', 'zone': 'subnet-private', 'title': 'Private Subnet', 'sub': '10.0.2.0/24',
             'contains': ['s1', 's2'], 'padding': 20},
            {'t': 'node', 'preset': 'nodejs', 'id': 's1', 'x': 100, 'y': 100},
            {'t': 'node', 'preset': 'postgres', 'id': 's2', 'rightOf': 's1', 'gap': 60},
        ]
        sk, _, hinh, _, _ = ve.dung(spec)
        f_sub = next(o for o in sk if o.get('id') == 'sub1')
        f_vpc = next(o for o in sk if o.get('id') == 'vpc')
        # Outer VPC wraps inner subnet cleanly on all 4 sides
        assert f_vpc['x'] < f_sub['x']
        assert f_vpc['y'] < f_sub['y']
        assert f_vpc['x'] + f_vpc['width'] > f_sub['x'] + f_sub['width']
        assert f_vpc['y'] + f_vpc['height'] > f_sub['y'] + f_sub['height']
        # Zone styling applied (`subnet-private` is dashed + soft fill, `vpc` is solid l4)
        assert f_sub['strokeStyle'] == 'dashed'
        assert f_vpc['strokeStyle'] == 'solid'
        # Top-right CIDR tag emitted
        assert any(o.get('type') == 'text' and o.get('text') == '10.0.2.0/24' for o in sk)

    def test_boundary_between_and_callout_cone(self):
        spec = [
            {'t': 'box', 'id': 'cl', 'x': 0, 'y': 50, 'w': 100, 'h': 60, 'text': 'Client'},
            {'t': 'box', 'id': 'api', 'w': 100, 'h': 60, 'text': 'API', 'rightOf': 'cl', 'gap': 100},
            {'t': 'boundary', 'id': 'dmz', 'between': ['cl', 'api'], 'text': 'Trust Boundary'},
            {'t': 'frame', 'id': 'zoom', 'x': 360, 'y': 0, 'w': 160, 'h': 160, 'title': 'Inside API'},
            {'t': 'callout', 'from': 'api', 'to': 'zoom', 'color': 'l4'},
        ]
        sk, *_ = ve.dung(spec)
        bnd_ln = next(o for o in sk if o.get('id') == 'dmz~gly~ln')
        # Positioned midway between cl right (100) and api left (200) -> x = 150
        assert bnd_ln['x'] == pytest.approx(150.0, abs=2)
        assert any(o.get('id') == 'dmz~gly~pill' for o in sk)
        zoom_lines = [o for o in sk if '~gly~z' in str(o.get('id', ''))]
        assert len(zoom_lines) == 2


class TestComponentTags:
    def test_tag_and_tags_on_node_and_box_group_together(self):
        spec = [
            {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'x': 0, 'y': 40, 'tag': 'PRIMARY'},
            {'t': 'box', 'id': 'svc', 'x': 200, 'y': 40, 'w': 120, 'h': 56, 'text': 'Worker',
             'tags': ['×3', {'text': 'p99 8ms', 'color': 'node'}]},
        ]
        sk, *_ = ve.dung(spec)
        pg_tag = next(o for o in sk if o.get('id') == 'pg~gly~tag0')
        assert pg_tag['label']['text'] == 'PRIMARY'
        assert 'grp_pg' in (pg_tag.get('groupIds') or [])
        svc_tags = [o for o in sk if str(o.get('id', '')).startswith('svc~gly~tag')]
        assert len(svc_tags) == 2
        assert all('grp_svc' in (t.get('groupIds') or []) for t in svc_tags)


class TestSequenceActivationsAndSwimlanePresets:
    def test_sequence_activation_bars_and_sync_async_heads(self):
        spec = [{'t': 'sequence', 'id': 'sq', 'x': 0, 'y': 0, 'gap': 180,
                 'actors': [
                     {'id': 'c', 'label': 'Client', 'preset': 'browser'},
                     {'id': 'api', 'label': 'API', 'preset': 'nestjs'},
                     {'id': 'q', 'label': 'Kafka', 'preset': 'kafka'},
                 ],
                 'messages': [
                     {'from': 'c', 'to': 'api', 'text': 'POST /orders', 'sync': True, 'activate': True},
                     {'from': 'api', 'to': 'q', 'text': 'emit order.created', 'async': True},
                     {'from': 'api', 'to': 'c', 'text': '202 Accepted', 'dashed': True, 'deactivate': True},
                 ]}]
        sk, *_ = ve.dung(spec)
        act_bars = [o for o in sk if '~gly~act' in str(o.get('id', ''))]
        assert len(act_bars) == 1
        assert act_bars[0]['width'] == 12
        arrows = [o for o in sk if o['type'] == 'arrow']
        assert arrows[0]['endArrowhead'] == 'triangle'    # sync
        assert arrows[1]['strokeStyle'] == 'dashed'       # async
        assert arrows[1]['endArrowhead'] == 'arrow'

    def test_swimlane_supports_preset_and_icon_nodes(self):
        spec = [{'t': 'swimlane', 'x': 0, 'y': 0, 'laneW': 190, 'rowH': 120,
                 'lanes': [
                     {'id': 'fe', 'label': 'Frontend'},
                     {'id': 'be', 'label': 'Backend'},
                     {'id': 'data', 'label': 'Data'},
                 ],
                 'nodes': [
                     {'id': 'u', 'lane': 'fe', 'row': 0, 'preset': 'browser', 'text': 'Checkout UI'},
                     {'id': 'svc', 'lane': 'be', 'row': 0, 'preset': 'nestjs', 'text': 'Order API', 'tag': 'p99 15ms'},
                     {'id': 'pg', 'lane': 'data', 'row': 1, 'preset': 'postgres', 'text': 'orders'},
                 ],
                 'edges': [
                     {'from': 'u', 'to': 'svc', 'text': 'POST'},
                     {'from': 'svc', 'to': 'pg', 'text': 'INSERT'},
                 ]}]
        sk, raw, hinh, lint, _ = ve.dung(spec)
        assert {'u', 'svc', 'pg'} <= set(hinh)
        assert any(o['type'] == 'image' for o in sk)      # brand logos embedded inside swimlane!
        assert any(o.get('id') == 'svc~gly~tag0' for o in sk)

    def test_i18n_extracts_tag_and_frame_sub_skips_layout_keys(self):
        spec = {'elements': [
            {'t': 'frame', 'id': 'f', 'contains': ['a'], 'zone': 'vpc', 'title': 'Mạng riêng', 'sub': '10.0.0.0/16'},
            {'t': 'box', 'id': 'a', 'w': 100, 'h': 50, 'text': 'Dịch vụ', 'rightOf': 'x', 'tag': 'CHÍNH'},
            {'t': 'boundary', 'between': ['a', 'b'], 'text': 'Ranh giới tin cậy'},
        ]}
        extracted = []
        ve._chu(spec, lambda s: extracted.append(s) or s)
        assert 'Mạng riêng' in extracted and 'Dịch vụ' in extracted and 'CHÍNH' in extracted and 'Ranh giới tin cậy' in extracted
        for skip in ('vpc', 'a', 'b', 'x'):
            assert skip not in extracted

    def test_multi_tags_clear_top_right_icon_and_do_not_stack_on_br(self):
        import ve_layout as VL
        # Narrow node (w=96) with top-right icon + two `tl` tags lifts the row clear above y
        tags_tl = VL.build_component_tags(
            {'t': 'node', 'id': 'edge', 'preset': 'nginx', 'tags': [{'text': ':80', 'pos': 'tl'}, {'text': ':443', 'pos': 'tl'}]},
            (100, 100, 96, 76), ve.ACCENT,
        )
        assert len(tags_tl) == 2
        assert tags_tl[0]['y'] + tags_tl[0]['h'] <= 96
        assert tags_tl[1]['y'] + tags_tl[1]['h'] <= 96
        assert tags_tl[0]['x'] + tags_tl[0]['w'] < tags_tl[1]['x']

        # Two `br` tags flow right-to-left without overlapping each other
        tags_br = VL.build_component_tags(
            {'t': 'box', 'id': 'api', 'tags': [{'text': ':8000', 'pos': 'br'}, {'text': ':9000', 'pos': 'br'}]},
            (100, 100, 160, 64), ve.ACCENT,
        )
        assert len(tags_br) == 2
        assert tags_br[1]['x'] + tags_br[1]['w'] < tags_br[0]['x']
