"""Regression tests for Track A audit fixes (Core, Schema, Auto-Layout, Connectors, Primitives, CI & Docs)."""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'engine'))

import ve
import ve_autolayout as VAUTO
import ve_components as VC
import ve_connectors as VCONN
import ve_core
import ve_lint as VLT
import ve_schema as VS


def _write_custom_lib(tmp_path: pathlib.Path, icon_name: str = 'acme-widget') -> pathlib.Path:
    lib_path = tmp_path / 'custom.excalidrawlib'
    payload = {
        'type': 'excalidrawlib',
        'version': 2,
        'libraryItems': [
            {
                'id': 'item-1',
                'name': icon_name,
                'elements': [
                    {
                        'id': 'r1', 'type': 'rectangle', 'x': 0, 'y': 0, 'width': 40, 'height': 40,
                        'strokeColor': '#171B24', 'backgroundColor': 'transparent',
                        'strokeWidth': 2, 'roughness': 0, 'isDeleted': False,
                    }
                ],
            }
        ],
    }
    lib_path.write_text(json.dumps(payload), encoding='utf-8')
    return lib_path


def _bbox(hinh: dict, nid: str) -> tuple[float, float, float, float]:
    d = hinh[nid]
    return float(d['x']), float(d['y']), float(d['w']), float(d['h'])


def _assert_no_overlap(hinh: dict, ids: list[str], margin: float = 0.0) -> None:
    for i in range(len(ids)):
        ax, ay, aw, ah = _bbox(hinh, ids[i])
        for j in range(i + 1, len(ids)):
            bx, by, bw, bh = _bbox(hinh, ids[j])
            ov_x = min(ax + aw, bx + bw) - max(ax, bx)
            ov_y = min(ay + ah, by + bh) - max(ay, by)
            assert not (ov_x > -margin and ov_y > -margin), (
                f'Boxes {ids[i]}={_bbox(hinh, ids[i])} and {ids[j]}={_bbox(hinh, ids[j])} overlap'
            )


def _lint_hard(res: dict) -> list[str]:
    conv = VLT._synth_conv(res['skeleton'], res['raw'])
    hard, _soft = VLT.soat(
        conv, res['hinh'], res['lint_arrows'], res['goc'], res['skeleton'],
        res['strategy'], spec_raw=res['elements'], ctx=res['ctx'],
    )
    return hard


# ───────────────────────── Critical #3: Custom Palette XSS & Validation ─────────────────────────
class TestCustomPaletteSecurity:
    @pytest.mark.parametrize('payload', [
        {'tokens': {'l4': ['#000}</style><script>alert(1)</script>', '#fff']}},
        {'tokens': {'l4': ['#112233', '#000;background:url(javascript:alert(1))']}},
        {'fills': {'l4': ['#abc\n', '#def']}},
        {'light': {'l4': '#000}</style><img src=x onerror=alert(1)>'}},
        {'dark': {'ink': 'rgb(0,0,0)'}},
        {'fillLight': {'l4': '#12'}},
        {'fillDark': {'l4': '#12345'}},
        {'tokens': {'l4': [123456, '#ffffff']}},
    ])
    def test_xss_and_invalid_hex_rejected(self, payload):
        with pytest.raises(ve.Loi):
            VS.load_palette(payload, ve.chet)
        with pytest.raises(ve.Loi):
            ve_core.RenderContext(palette=payload)
        errs, _ = VS.validate_spec({'palette': payload, 'elements': []}, ve)
        assert errs, f'validate_spec should reject invalid palette: {payload}'

    @pytest.mark.parametrize('bad_section', [
        {'tokens': ['#112233', '#445566']},
        {'fills': 'not-a-dict'},
        {'tokens': 123},
        {'light': ['not', 'a', 'dict']},
        {'dark': 99},
        {'fillLight': 'bad'},
        {'fillDark': []},
    ])
    def test_non_dict_palette_sections_raise_via_chet_not_attribute_error(self, bad_section):
        with pytest.raises(ve.Loi):
            VS.load_palette(bad_section, ve.chet)

    @pytest.mark.parametrize('bad_key', [
        'L4', '1abc', '-leading-dash', 'a;color:red', 'a}</style>', 'a\n', '', 'foo_bar',
    ])
    def test_invalid_palette_key_names_rejected(self, bad_key):
        with pytest.raises(ve.Loi):
            VS.load_palette({'tokens': {bad_key: ['#112233', '#445566']}}, ve.chet)
        with pytest.raises(ve.Loi):
            VS.load_palette({'light': {bad_key: '#112233'}}, ve.chet)

    def test_valid_3_4_6_8_digit_hex_accepted(self):
        pal = VS.load_palette({
            'tokens': {
                'l4': ['#abc', '#DEF0'],
                'ink': ['#112233', '#44556677'],
            },
            'fills': {
                'l4': ['#fff', '#000000ff'],
            },
        }, ve.chet)
        assert pal['tokens']['l4'] == ('#abc', '#DEF0')
        assert pal['tokens']['ink'] == ('#112233', '#44556677')
        assert pal['fills']['fill-l4'] == ('#fff', '#000000ff')
        # Format 2 with 3/4/6/8-digit hex
        pal2 = VS.load_palette({
            'light': {'l3': '#0f8'},
            'dark': {'l3': '#0f8c'},
            'fillLight': {'l3': '#123456'},
            'fillDark': {'l3': '#12345678'},
        }, ve.chet)
        assert pal2['tokens']['l3'] == ('#0f8', '#0f8c')
        assert pal2['fills']['fill-l3'] == ('#123456', '#12345678')


# ───────────────────────── Critical #6 & #7: Preset Aliases & Schema ─────────────────────────
class TestPresetAliasesAndSchema:
    @pytest.mark.parametrize('alias', ['pg', 'k8s', 'mongo', 'rmq', 'otel', 'apigw'])
    def test_preset_aliases_accepted_on_node_sequence_and_swimlane(self, alias):
        spec = {
            'elements': [
                {'t': 'node', 'id': 'n1', 'x': 0, 'y': 0, 'preset': alias},
                {
                    't': 'sequence', 'x': 0, 'y': 140,
                    'actors': [
                        {'id': 'a1', 'label': 'Actor 1', 'preset': alias},
                        {'id': 'a2', 'label': 'Actor 2'},
                    ],
                    'messages': [{'from': 'a1', 'to': 'a2', 'text': 'ping'}],
                },
                {
                    't': 'swimlane', 'x': 0, 'y': 380,
                    'lanes': [{'id': 'l1', 'label': 'Lane 1'}],
                    'nodes': [{'id': 'sn1', 'lane': 'l1', 'row': 0, 'preset': alias, 'text': 'Node'}],
                    'edges': [],
                },
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []

    def test_all_85_preset_aliases_validate_cleanly(self):
        assert len(VC.PRESET_ALIASES) == 225
        els = [{'t': 'node', 'id': f'n{i}', 'x': i * 10, 'y': 0, 'preset': al}
               for i, al in enumerate(sorted(VC.PRESET_ALIASES))]
        errs, warns = VS.validate_spec({'elements': els}, ve, strict_keys=True)
        assert errs == [] and warns == []

    def test_schema_palette_uses_anyof_no_drift_and_gantt_has_no_milestones(self):
        schema_path = ROOT / 'assets' / 'spec.schema.json'
        on_disk = json.loads(schema_path.read_text(encoding='utf-8'))
        generated = VS.generate_json_schema(ve)
        assert on_disk == generated

        pal_schema = on_disk['properties']['palette']
        assert 'anyOf' in pal_schema and 'oneOf' not in pal_schema
        # Built-in palette name "ocean" matches at least one anyOf branch (both string branches)
        matching_branches = [
            b for b in pal_schema['anyOf']
            if b.get('type') == 'string' and ('enum' not in b or 'ocean' in b['enum'])
        ]
        assert len(matching_branches) >= 1
        # Alias presets are also listed in schema enum
        assert {'pg', 'k8s', 'mongo', 'rmq', 'otel', 'apigw'}.issubset(set(on_disk['$defs']['preset']['enum']))
        # Unused `milestones` key removed from gantt
        assert 'milestones' not in VS.TYPE_KEYS['gantt']


# ───────────────────────── High #1: fanout/fanin dir & schema keys ─────────────────────────
class TestFanoutFaninDirAndSchema:
    def test_dag_tb_fanout_and_fanin_set_dir_and_compile_cleanly(self):
        spec = {
            'layout': 'dag-tb',
            'elements': [
                {'t': 'box', 'id': 'api', 'text': 'API'},
                {'t': 'box', 'id': 'w1', 'text': 'Worker 1'},
                {'t': 'box', 'id': 'w2', 'text': 'Worker 2'},
                {'t': 'box', 'id': 'db', 'text': 'DB'},
                {'t': 'fanout', 'from': 'api', 'to': ['w1', 'w2']},
                {'t': 'fanin', 'from': ['w1', 'w2'], 'to': 'db'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        laid = VAUTO.apply_dag_layout(spec['elements'], VAUTO.parse_layout_config('dag-tb'), ve.bung, ve.SHAPES, ve.chet)
        fo = next(e for e in laid if e.get('t') == 'fanout')
        fi = next(e for e in laid if e.get('t') == 'fanin')
        assert 'side' not in fo and fo.get('dir') == 'down'
        assert 'side' not in fi and fi.get('dir') == 'down'
        res = ve.build_spec(spec, validate=True)
        assert _lint_hard(res) == []

    def test_fanout_fanin_schema_accepts_dir_fromat_toat_and_rejects_bad_dir(self):
        good = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 0, 'y': 140, 'w': 100, 'h': 50, 'text': 'B'},
                {'t': 'box', 'id': 'c', 'x': 160, 'y': 140, 'w': 100, 'h': 50, 'text': 'C'},
                {'t': 'fanout', 'from': 'a', 'to': ['b', 'c'], 'dir': 'down', 'fromAt': 0.5, 'toAt': 0.5},
                {'t': 'fanin', 'from': ['b', 'c'], 'to': 'a', 'dir': 'up', 'fromAt': 0.5, 'toAt': 0.5},
            ],
        }
        errs, warns = VS.validate_spec(good, ve, strict_keys=True)
        assert errs == [] and warns == []

        bad = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 0, 'w': 100, 'h': 50, 'text': 'B'},
                {'t': 'fanout', 'from': 'a', 'to': ['b'], 'dir': 'diagonal'},
            ],
        }
        errs_bad, _ = VS.validate_spec(bad, ve)
        assert any("dir='diagonal'" in m for m in errs_bad)


# ───────────────────────── High #7 & Medium #1: Custom --lib Icons ─────────────────────────
class TestCustomLibIcons:
    def test_validate_spec_accepts_custom_lib_icons_via_libs_and_ctx(self, tmp_path):
        lib_path = _write_custom_lib(tmp_path, 'acme-widget')
        spec = {
            'elements': [
                {'t': 'box', 'id': 'b1', 'x': 0, 'y': 0, 'w': 140, 'h': 60, 'text': 'Svc', 'icon': 'acme-widget'},
                {'t': 'icon', 'id': 'i1', 'x': 200, 'y': 0, 'h': 48, 'name': 'acme-widget'},
            ],
        }
        errs_without, _ = VS.validate_spec(spec, ve)
        assert len(errs_without) == 2

        errs_with, warns_with = VS.validate_spec(spec, ve, libs=[str(lib_path)])
        assert errs_with == [] and warns_with == []

        ctx = ve_core.RenderContext(libs=[str(lib_path)])
        built = ve.build_spec(spec, ctx=ctx, validate=True)
        assert built['errors'] == []

    def test_ve_nap_icon_respects_reassigned_ve_libs(self, tmp_path, monkeypatch):
        lib_path = _write_custom_lib(tmp_path, 'reassigned-lib-icon')
        monkeypatch.setattr(ve, 'LIBS', [str(lib_path)])
        icons = ve._nap_icon()
        assert 'reassigned-lib-icon' in icons


# ───────────────────────── High #11: Mindmap Top-Level Children IDs ─────────────────────────
class TestMindmapDeclaredIds:
    def test_mindmap_dict_root_with_top_level_children_exposes_child_ids(self):
        spec = {
            'elements': [
                {
                    't': 'mindmap', 'id': 'mm', 'x': 40, 'y': 40, 'layout': 'right',
                    'root': {'id': 'r0', 'label': 'System'},
                    'children': [
                        {'id': 'branch_a', 'label': 'Storage', 'children': [{'id': 'leaf_1', 'label': 'NVMe'}]},
                        {'id': 'branch_b', 'label': 'Compute'},
                    ],
                },
                {'t': 'box', 'id': 'note_box', 'x': 520, 'y': 40, 'w': 130, 'h': 48, 'text': 'External'},
                {'t': 'arrow', 'from': 'leaf_1', 'to': 'note_box'},
                {'t': 'brace', 'id': 'br', 'side': 'right', 'targets': ['branch_a', 'branch_b'], 'text': 'Core'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        # Compile spec with arrow referencing top-level mindmap child ID
        arrow_spec = {
            'elements': [e for e in spec['elements'] if e.get('t') != 'brace'],
        }
        res = ve.build_spec(arrow_spec, validate=True)
        assert 'leaf_1' in res['hinh'] and 'branch_a' in res['hinh']


# ───────────────────────── High #8: Auto-DAG Edge Cases & Back-Edge Pair ─────────────────────────
class TestAutoDagEdgeCasesAndBackEdgePair:
    @pytest.mark.parametrize('mode', ['dag-lr', 'dag-tb'])
    def test_edgeless_dag_with_unpositioned_legend_compiles_cleanly(self, mode):
        spec = {
            'layout': mode,
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'Node A'},
                {'t': 'box', 'id': 'b', 'text': 'Node B'},
                {
                    't': 'legend', 'id': 'leg', 'box': True,
                    'items': [
                        {'kind': 'box', 'color': 'l4', 'label': 'Primary'},
                        {'kind': 'dashed', 'color': 'muted', 'label': 'Async'},
                    ],
                },
            ],
        }
        res = ve.build_spec(spec, validate=True)
        assert 'leg' in res['hinh']
        leg_y = _bbox(res['hinh'], 'leg')[1]
        max_node_bot = max(_bbox(res['hinh'], nid)[1] + _bbox(res['hinh'], nid)[3] for nid in ('a', 'b'))
        assert leg_y > max_node_bot
        assert _lint_hard(res) == []

    def test_pinned_tall_node_does_not_overlap_subsequent_component(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                # Component 1 has a tall pinned node extending down to y=420
                {'t': 'box', 'id': 'c1a', 'x': 40, 'y': 120, 'w': 130, 'h': 300, 'text': 'Tall Pinned'},
                {'t': 'box', 'id': 'c1b', 'text': 'Comp 1B'},
                {'t': 'arrow', 'from': 'c1a', 'to': 'c1b'},
                # Component 2 must pack below y=420 + gap
                {'t': 'box', 'id': 'c2a', 'text': 'Comp 2A'},
                {'t': 'box', 'id': 'c2b', 'text': 'Comp 2B'},
                {'t': 'arrow', 'from': 'c2a', 'to': 'c2b'},
            ],
        }
        res = ve.build_spec(spec, validate=True)
        _assert_no_overlap(res['hinh'], ['c1a', 'c1b', 'c2a', 'c2b'], margin=10)
        assert _bbox(res['hinh'], 'c2a')[1] > 420

    def test_back_edge_pair_preserves_clearance_and_same_side_routing(self):
        hinh = {
            'n1': {'x': 0, 'y': 100, 'w': 120, 'h': 50},
            'n3': {'x': 420, 'y': 100, 'w': 120, 'h': 50},
        }
        expanded = VCONN._expand_pair(
            {
                't': 'pair', 'from': 'n3', 'to': 'n1', 'req': 'retry', 'res': 'ack',
                'fromSide': 'top', 'toSide': 'top', 'route': 'u-top', 'clearance': 64.0, 'elbow': True,
            },
            hinh, ve.chet,
        )
        assert len(expanded) == 2
        req, res_a = expanded
        assert req['fromSide'] == 'top' and req['toSide'] == 'top'
        assert res_a['fromSide'] == 'top' and res_a['toSide'] == 'top'
        assert req['clearance'] >= 64.0 and res_a['clearance'] >= 64.0
        assert min(req['clearance'], res_a['clearance']) == 64.0

        # End-to-end cycle with back-edge pair under dag-lr compiles with zero hard lint errors
        cycle_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'n1', 'text': 'Fetch'},
                {'t': 'box', 'id': 'n2', 'text': 'Process'},
                {'t': 'box', 'id': 'n3', 'text': 'Verify'},
                {'t': 'arrow', 'from': 'n1', 'to': 'n2'},
                {'t': 'arrow', 'from': 'n2', 'to': 'n3'},
                {'t': 'pair', 'from': 'n3', 'to': 'n1', 'req': 'retry', 'res': 'ack'},
            ],
        }
        built = ve.build_spec(cycle_spec, validate=True)
        assert _lint_hard(built) == []


# ───────────────────────── High #3, #4, #10 & Medium #2, #3 ─────────────────────────
class TestPrimitivesAndCoreFixes:
    def test_c4_boundary_with_sub_and_desc_renders_under_children(self):
        spec = {
            'elements': [
                {
                    't': 'c4', 'id': 'bnd', 'kind': 'boundary', 'title': 'Payment System',
                    'sub': 'PCI-DSS', 'contains': ['api', 'db'],
                },
                {'t': 'c4', 'id': 'api', 'kind': 'container', 'x': 80, 'y': 100, 'title': 'Pay API', 'tech': 'Go'},
                {'t': 'c4', 'id': 'db', 'kind': 'container', 'x': 340, 'y': 100, 'title': 'Ledger DB', 'tech': 'PG'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
            ],
        }
        res = ve.build_spec(spec, validate=True)
        body_idx = next(i for i, o in enumerate(res['skeleton']) if o.get('id') == 'bnd~body')
        api_idx = next(i for i, o in enumerate(res['skeleton']) if o.get('id') == 'api~body')
        # Background boundary MUST precede its children and use dashed stroke
        assert body_idx < api_idx
        assert res['skeleton'][body_idx]['strokeStyle'] == 'dashed'
        assert any(o.get('type') == 'text' and 'PCI-DSS' in o.get('text', '') for o in res['skeleton'])
        assert _lint_hard(res) == []

    def test_donut_legend_none_and_rut_nhan_excludes_legend(self, tmp_path):
        spec = {
            'elements': [
                {
                    't': 'donut', 'id': 'd_none', 'x': 40, 'y': 40, 'r': 80, 'legend': 'none',
                    'slices': [{'label': 'Alpha', 'value': 60}, {'label': 'Beta', 'value': 40}],
                },
                {
                    't': 'donut', 'id': 'd_right', 'x': 260, 'y': 40, 'r': 80, 'legend': 'right',
                    'slices': [{'label': 'Gamma', 'value': 70}, {'label': 'Delta', 'value': 30}],
                },
                {
                    't': 'donut', 'id': 'd_bot', 'x': 560, 'y': 40, 'r': 80, 'legend': 'bottom',
                    'slices': [{'label': 'Epsilon', 'value': 100}],
                },
            ],
        }
        res = ve.build_spec(spec, validate=True)
        assert not any(str(o.get('id', '')).startswith('d_none~gly~lg') for o in res['skeleton'])
        assert any(str(o.get('id', '')).startswith('d_right~gly~lg') for o in res['skeleton'])
        assert _bbox(res['hinh'], 'd_none')[2] == pytest.approx(160.0, abs=1.0)

        assert 'legend' in ve.CAU_TRUC
        spec_path = tmp_path / 'donut.json'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        ve.rut_nhan(spec_path, 'en')
        labels = json.loads(ve.file_nhan(spec_path, 'en').read_text(encoding='utf-8'))
        assert 'Alpha' in labels and 'Gamma' in labels
        for kw in ('none', 'right', 'bottom'):
            assert kw not in labels

    def test_sequence_empty_note_does_not_crash(self):
        spec = {
            'elements': [
                {
                    't': 'sequence', 'x': 40, 'y': 40,
                    'actors': [{'id': 'a', 'label': 'Client'}, {'id': 'b', 'label': 'Server'}],
                    'messages': [
                        {'note': '', 'over': ['a']},
                        {'note': '   ', 'over': ['a', 'b']},
                        {'note': None, 'over': ['b']},
                        {'from': 'a', 'to': 'b', 'text': 'GET /ok'},
                    ],
                },
            ],
        }
        res = ve.build_spec(spec, validate=True)
        assert 'a' in res['hinh'] and 'b' in res['hinh']
        assert _lint_hard(res) == []

    def test_bar_negative_values_clamped_consistently(self):
        spec = {
            'elements': [
                {
                    't': 'bar', 'id': 'bh', 'x': 40, 'y': 40, 'w': 360, 'dir': 'horizontal', 'stacked': True,
                    'series': [{'label': 'Pos'}, {'label': 'Neg'}],
                    'bars': [{'label': 'Row 1', 'values': [50, -30]}],
                },
                {
                    't': 'bar', 'id': 'bv', 'x': 40, 'y': 200, 'w': 320, 'h': 200, 'dir': 'vertical', 'stacked': True,
                    'series': [{'label': 'Pos'}, {'label': 'Neg'}],
                    'bars': [{'label': 'Col 1', 'values': [50, -30]}],
                },
                {
                    't': 'bar', 'id': 'ballneg', 'x': 420, 'y': 200, 'w': 260, 'h': 180, 'dir': 'vertical',
                    'bars': [{'label': 'Neg', 'value': -15}],
                },
            ],
        }
        res = ve.build_spec(spec, validate=True)
        # Positive segment in bh must stay within bh's total width (no 2.5x overflow)
        bh_x, _, bh_w, _ = _bbox(res['hinh'], 'bh')
        seg_h = next(o for o in res['skeleton'] if o.get('id') == 'bh.0.0')
        assert seg_h['x'] + seg_h['width'] <= bh_x + bh_w
        # Positive segment in bv must stay within bv's vertical bounds (y >= bv_y)
        _, bv_y, _, bv_h = _bbox(res['hinh'], 'bv')
        seg_v = next(o for o in res['skeleton'] if o.get('id') == 'bv.0.0')
        assert seg_v['y'] >= bv_y and seg_v['y'] + seg_v['height'] <= bv_y + bv_h

    @pytest.mark.parametrize('with_title', [True, False])
    def test_gantt_today_pill_stays_inside_bounds_and_clears_title(self, with_title):
        g = {
            't': 'gantt', 'id': 'g1', 'x': 40, 'y': 60, 'w': 680, 'unit': 'W', 'today': 0.2,
            'tasks': [
                {'id': 't1', 'label': 'Design', 'start': 0, 'end': 3},
                {'id': 't2', 'label': 'Build', 'start': 3, 'end': 6},
            ],
        }
        if with_title:
            g['title'] = 'Q4 Release Roadmap With Long Title'
        res = ve.build_spec({'elements': [g]}, validate=True)
        gx, gy, gw, gh = _bbox(res['hinh'], 'g1')
        pill = next(o for o in res['skeleton'] if o.get('id') == 'g1~gly~tdp')
        assert pill['y'] >= gy
        assert pill['y'] + pill['height'] <= gy + gh
        assert pill['x'] >= gx
        assert pill['x'] + pill['width'] <= gx + gw
        if with_title:
            title_el = next(o for o in res['skeleton'] if o.get('type') == 'text' and 'Q4 Release Roadmap' in o.get('text', ''))
            # Today pill sits cleanly below the title text (zero overlap)
            assert pill['y'] >= title_el['y'] + title_el.get('fontSize', 17)
        assert _lint_hard(res) == []


# ───────────────────────── High #12 & Medium #7: CI & Docs ─────────────────────────
class TestCiAndDocsConsistency:
    def test_ci_playwright_cache_keys_on_resolved_version(self):
        yml = (ROOT / '.github' / 'workflows' / 'tests.yml').read_text(encoding='utf-8')
        assert "importlib.metadata" in yml
        assert "m.version('playwright')" in yml
        assert "key: playwright-${{ runner.os }}-${{ hashFiles('requirements.txt') }}" not in yml
        assert "key: playwright-${{ runner.os }}-${{ steps." in yml

    def test_docs_and_comments_consistency(self):
        ve_src = (ROOT / 'scripts' / 've.py').read_text(encoding='utf-8')
        assert '22-domain technical presets' in ve_src
        assert '17-domain technical presets' not in ve_src

        vc_src = (ROOT / 'scripts' / 've_components.py').read_text(encoding='utf-8')
        assert '22-Domain PRESETS Registry' in vc_src
        assert '17-Domain PRESETS Registry' not in vc_src

        spec_md = (ROOT / 'references' / 'spec.md').read_text(encoding='utf-8')
        assert '`composite` | `history`' not in spec_md
        assert 'property on `composite`, not a `kind`' in spec_md

        readme_en = (ROOT / 'README.md').read_text(encoding='utf-8')
        assert 'domains 1–9' in readme_en and 'domains 10–17' in readme_en
        assert 'domains 1–10' not in readme_en and 'domains 11–17' not in readme_en

        readme_vi = (ROOT / 'README.vi.md').read_text(encoding='utf-8')
        assert 'miền 1–9' in readme_vi and 'miền 10–17' in readme_vi
        assert 'miền 1–10' not in readme_vi and 'miền 11–17' not in readme_vi
