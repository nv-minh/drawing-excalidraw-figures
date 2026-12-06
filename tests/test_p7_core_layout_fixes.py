"""Part 1 Track C1 regression tests covering ve_core, ve_autolayout, ve_connectors,
ve_components, ve_extended, ve_layout, ve_lint, and engine/excalidraw.
"""
from __future__ import annotations

import inspect
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _p in (str(SCRIPTS), str(ENGINE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import excalidraw as EXCA  # noqa: E402
import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_autolayout as VAUTO  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_extended as VEXT  # noqa: E402
import ve_layout as VLAY  # noqa: E402
import ve_lint as VLINT  # noqa: E402


def _boxes_overlap(a: dict, b: dict, tol: float = 0.5) -> bool:
    return (
        float(a['x']) + tol < float(b['x']) + float(b['w'])
        and float(b['x']) + tol < float(a['x']) + float(a['w'])
        and float(a['y']) + tol < float(b['y']) + float(b['h'])
        and float(b['y']) + tol < float(a['y']) + float(a['h'])
    )


def _seg_intersects_box(p0, p1, box, shrink: float = 1.0) -> bool:
    x0 = float(box['x']) + shrink
    y0 = float(box['y']) + shrink
    x1 = float(box['x']) + float(box['w']) - shrink
    y1 = float(box['y']) + float(box['h']) - shrink
    if x1 <= x0 or y1 <= y0:
        return False
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, p0[0] - x0), (dx, x1 - p0[0]), (-dy, p0[1] - y0), (dy, y1 - p0[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                t0 = max(t0, r)
            else:
                if r < t0:
                    return False
                t1 = min(t1, r)
    return t0 <= t1


def _polyline_crosses_box(pts, box) -> bool:
    return any(_seg_intersects_box(pts[i], pts[i + 1], box) for i in range(len(pts) - 1))


# ───────────────────────── 1. ve_core: extends + DAG & 3-level remove ─────────────────────────
class TestExtendsDagAndRemove:
    @pytest.mark.parametrize('layout_mode', ['dag-lr', 'dag-tb', 'dag-auto'])
    def test_c1_extends_with_dag_layout_lays_out_base_and_child(self, tmp_path, layout_mode):
        (tmp_path / 'base.json').write_text(json.dumps({
            'layout': layout_mode,
            'elements': [{'t': 'box', 'id': 'a', 'text': 'Node A', 'color': 'l4', 'fill': 'l4'}],
        }), encoding='utf-8')
        child_spec = {
            'extends': 'base.json',
            'layout': layout_mode,
            'elements': [
                {'t': 'box', 'id': 'b', 'text': 'Node B', 'color': 'l3', 'fill': 'l3'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        (tmp_path / 'child.json').write_text(json.dumps(child_spec), encoding='utf-8')
        els = VCORE.nap(tmp_path / 'child.json')
        ctx = VCORE.RenderContext.from_spec(child_spec, base_dir=tmp_path)
        sk, _raw, hinh, _la, _goc = VCORE.dung(els, ctx=ctx)

        assert 'a' in hinh and 'b' in hinh
        assert not _boxes_overlap(hinh['a'], hinh['b'])
        box_a = next(e for e in sk if e.get('id') == 'a')
        box_b = next(e for e in sk if e.get('id') == 'b')
        # Base node is dimmed (muted), child keeps l3 accent
        assert box_a['strokeColor'].lower() == VCORE.MAU['muted'].lower()
        assert box_b['strokeColor'].lower() == VCORE.MAU['l3'].lower()

    def test_c1_extends_inherits_base_layout_when_child_omits_it(self, tmp_path):
        (tmp_path / 'base.json').write_text(json.dumps({
            'layout': 'dag-lr',
            'layoutGap': 50,
            'elements': [{'t': 'box', 'id': 'a', 'text': 'Base'}],
        }), encoding='utf-8')
        child_path = tmp_path / 'child.json'
        child_path.write_text(json.dumps({
            'extends': 'base.json',
            'elements': [
                {'t': 'box', 'id': 'b', 'text': 'Child'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }), encoding='utf-8')
        res = VCORE.build_spec(child_path)
        assert res['ctx'].layout == 'dag-lr'
        assert res['ctx'].layout_gap == 50
        hinh = res['hinh']
        assert 'a' in hinh and 'b' in hinh
        assert not _boxes_overlap(hinh['a'], hinh['b'])
        assert hinh['b']['x'] > hinh['a']['x']

    def test_h7_3level_extends_remove_and_unprefixed_group_filter(self, tmp_path):
        (tmp_path / 's1.json').write_text(json.dumps({
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 0, 'w': 100, 'h': 50, 'text': 'B'},
                {'t': 'group', 'dx': 0, 'dy': 100, 'elements': [
                    {'t': 'box', 'id': 'g1', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'G1'},
                ]},
            ],
        }), encoding='utf-8')
        (tmp_path / 's2.json').write_text(json.dumps({
            'extends': 's1.json',
            'elements': [{'t': 'box', 'id': 'c', 'x': 400, 'y': 0, 'w': 100, 'h': 50, 'text': 'C'}],
        }), encoding='utf-8')
        (tmp_path / 's3.json').write_text(json.dumps({
            'extends': 's2.json',
            'remove': ['a', 'g1'],
            'elements': [],
        }), encoding='utf-8')

        els = VCORE.nap(tmp_path / 's3.json')
        # Empty unprefixed group was dropped cleanly
        assert not any(e.get('t') == 'group' and not e.get('elements') for e in els)
        _sk, _raw, hinh, _la, _goc = VCORE.dung(els)
        assert 'a' not in hinh
        assert 'g1' not in hinh
        assert 'b' in hinh and 'c' in hinh


# ───────────────────────── 2. ve_core: Security H1, H3, H5 ─────────────────────────
class TestCoreSecurityGuards:
    @pytest.mark.parametrize('bad_url', [
        'http://169.254.169.254/latest/meta-data/',
        'https://evil.example/logo.png',
        'file:///etc/passwd',
        'javascript:alert(1)',
        'data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==',
        'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciPjxzY3JpcHQ+YWxlcnQoMSk8L3NjcmlwdD48L3N2Zz4=',
    ])
    def test_sec02_rejects_unsafe_image_dataurl_in_dung_and_tach_files(self, bad_url):
        img_el = {'t': 'image', 'id': 'im', 'x': 0, 'y': 0, 'w': 50, 'h': 50, 'fileId': 'f1', 'dataURL': bad_url}
        with pytest.raises(VCORE.Loi):
            VCORE.dung([img_el])
        with pytest.raises(VCORE.Loi):
            VCORE._tach_files([{'type': 'image', 'id': 'im', 'fileId': 'f1', '_dataURL': bad_url}])

    def test_sec02_allows_safe_raster_svg_and_builtin_gemini_logo(self):
        good_png = 'data:image/png;base64,iVBORw0KGgo='
        sk, *_ = VCORE.dung([
            {'t': 'image', 'id': 'im', 'x': 0, 'y': 0, 'w': 50, 'h': 50, 'fileId': 'f1', 'dataURL': good_png},
            {'t': 'node', 'preset': 'gemini', 'id': 'g', 'x': 100, 'y': 0},
        ])
        files = VCORE._tach_files(sk)
        assert files['f1']['mimeType'] == 'image/png'
        assert any(fid.startswith('lg-') for fid in files)

    @pytest.mark.parametrize('bad_link', [
        'javascript:alert(1)',
        'JAVASCRIPT:alert(1)',
        'data:text/html,<script>alert(1)</script>',
        'vbscript:msgbox(1)',
        'file:///etc/passwd',
        'http://insecure.example/',
        '//protocol-relative.example/',
    ])
    def test_sec08_rejects_unsafe_raw_link(self, bad_link):
        raw_el = {
            't': 'raw', 'x': 0, 'y': 0,
            'elements': [{'type': 'rectangle', 'x': 0, 'y': 0, 'width': 40, 'height': 40, 'link': bad_link}],
        }
        with pytest.raises(VCORE.Loi):
            VCORE.dung([raw_el])

    @pytest.mark.parametrize('good_link', [None, '', 'https://example.com/docs', '#section-2', 'docs/guide.html'])
    def test_sec08_allows_safe_raw_link(self, good_link):
        raw_el = {
            't': 'raw', 'x': 0, 'y': 0,
            'elements': [{'type': 'rectangle', 'x': 0, 'y': 0, 'width': 40, 'height': 40, 'link': good_link}],
        }
        _sk, raw, *_ = VCORE.dung([raw_el])
        assert len(raw) == 1

    def test_sec10_from_spec_palette_and_nap_root_dir_confinement(self, tmp_path):
        sandbox = tmp_path / 'sandbox'
        outside = tmp_path / 'outside'
        sandbox.mkdir()
        outside.mkdir()
        (outside / 'pal.json').write_text(json.dumps({'name': 'out', 'tokens': {'l4': ['#112233', '#445566']}}))
        (sandbox / 'ok_pal.json').write_text(json.dumps({'name': 'ok', 'tokens': {'l4': ['#112233', '#445566']}}))
        (outside / 'base.json').write_text(json.dumps({'elements': [{'t': 'box', 'id': 'x', 'x': 0, 'y': 0, 'w': 80, 'h': 40}]}))
        link_dir = sandbox / 'link'
        link_dir.symlink_to(outside)

        # Escape via ..
        with pytest.raises(VCORE.Loi):
            VCORE.RenderContext.from_spec({'palette': '../outside/pal.json'}, base_dir=sandbox, root_dir=sandbox)
        # Escape via symlink bypass `<missing>/../link/pal.json`
        with pytest.raises(VCORE.Loi):
            VCORE.RenderContext.from_spec({'palette': 'missing/../link/pal.json'}, base_dir=sandbox, root_dir=sandbox)
        # Escape via absolute path outside root_dir
        with pytest.raises(VCORE.Loi):
            VCORE.RenderContext.from_spec({'palette': str(outside / 'pal.json')}, base_dir=sandbox, root_dir=sandbox)
        # Valid built-in and valid in-sandbox palette succeed
        ctx_builtin = VCORE.RenderContext.from_spec({'palette': 'slate'}, base_dir=sandbox, root_dir=sandbox)
        assert ctx_builtin.palette['name'] == 'slate'
        ctx_local = VCORE.RenderContext.from_spec({'palette': 'ok_pal.json'}, base_dir=sandbox, root_dir=sandbox)
        assert ctx_local.palette['name'] == 'ok_pal'
        assert list(ctx_local.palette['tokens']['l4']) == ['#112233', '#445566']

        # nap() symlink bypass `<missing>/../link/base.json` blocked
        child = sandbox / 'child.json'
        child.write_text(json.dumps({'extends': 'missing/../link/base.json', 'elements': []}))
        with pytest.raises(VCORE.Loi):
            VCORE.nap(child, root_dir=sandbox)


# ───────────────────────── 3. H3 padB & ve_core M1/M2/M3/M8/M13/L4/L6 ─────────────────────────
class TestCoreGeometryMacrosAndJumps:
    def test_h3_padb_mep_cat_and_dag_tb_below_label(self):
        box_b = {'t': 'anchor', 'x': 0, 'y': 0, 'w': 100, 'h': 80, 'padB': 30}
        assert VCORE.mep(box_b, 'bottom') == (50, 110)
        cx, cy = VCORE.cat(box_b, 50, 500)
        assert cy == pytest.approx(110.0)
        # Ellipse anchor also honors padB
        ell_b = {'t': 'anchor', 'shape': 'ellipse', 'x': 0, 'y': 0, 'w': 80, 'h': 80, 'padB': 28}
        assert VCORE.mep(ell_b, 'bottom')[1] == pytest.approx(108.0)

        # Full bug_04 scenario: dag-tb postgres -> s3 has zero "runs through text" warnings
        sp = {
            'layout': 'dag-tb',
            'elements': [
                {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'text': 'Postgres DB'},
                {'t': 'node', 'preset': 's3', 'id': 's3', 'text': 'S3 Bucket'},
                {'t': 'arrow', 'from': 'pg', 'to': 's3'},
            ],
        }
        ctx = VCORE.RenderContext.from_spec(sp)
        sk, raw, hinh, la, goc = VCORE.dung(sp['elements'], ctx=ctx)
        assert hinh['pg'].get('padB', 0) > 20
        assert hinh['s3'].get('padB', 0) > 20
        conv = VLINT._synth_conv(sk, raw)
        cung, nhac = VLINT.soat(conv, hinh, la, goc, sk, None, spec_raw=sp['elements'], ctx=ctx)
        assert not [w for w in (cung + nhac) if 'runs through text' in w.lower()]

    @pytest.mark.parametrize('elem', [
        {'t': 'db', 'id': 'n', 'kind': 'sql', 'x': 0, 'y': 0, 'w': 90, 'h': 80, 'text': 'DB'},
        {'t': 'db', 'id': 'n', 'tiers': 3, 'x': 0, 'y': 0, 'w': 90, 'h': 80, 'text': 'DB'},
        {'t': 'bucket', 'id': 'n', 'x': 0, 'y': 0, 'w': 90, 'h': 72, 'text': 'S3'},
        {'t': 'gateway', 'id': 'n', 'kind': 'lb', 'x': 0, 'y': 0, 'w': 90, 'h': 72, 'text': 'LB'},
        {'t': 'gateway', 'id': 'n', 'kind': 'dns', 'x': 0, 'y': 0, 'w': 78, 'h': 78, 'text': 'DNS'},
        {'t': 'person', 'id': 'n', 'x': 0, 'y': 0, 'h': 70, 'text': 'User'},
        {'t': 'rack', 'id': 'n', 'x': 0, 'y': 0, 'w': 90, 'h': 70, 'text': 'Rack'},
        {'t': 'net', 'id': 'n', 'kind': 'router', 'x': 0, 'y': 0, 'w': 80, 'h': 80, 'text': 'Router'},
        {'t': 'eip', 'id': 'n', 'x': 0, 'y': 0, 'w': 90, 'h': 70, 'text': 'EIP'},
        {'t': 'repo', 'id': 'n', 'x': 0, 'y': 0, 'w': 90, 'h': 70, 'text': 'Repo'},
        {'t': 'lake', 'id': 'n', 'x': 0, 'y': 0, 'w': 90, 'h': 70, 'text': 'Lake'},
        {'t': 'ledger', 'id': 'n', 'x': 0, 'y': 0, 'w': 110, 'h': 56, 'text': 'WAL'},
        {'t': 'cluster', 'id': 'n', 'x': 0, 'y': 0, 'w': 90, 'h': 70, 'text': 'Pod'},
        {'t': 'bus', 'id': 'n', 'kind': 'socket', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'WS'},
        {'t': 'bus', 'id': 'n', 'kind': 'ipc', 'x': 0, 'y': 0, 'w': 76, 'h': 76, 'text': 'IPC'},
    ])
    def test_h3_padb_populated_on_all_below_label_families(self, elem):
        _sk, _raw, hinh, _la, _goc = VCORE.dung([elem])
        assert hinh['n'].get('padB', 0) >= 24

    def test_m1_m_span_left_no_double_shift(self):
        out = VCORE.m_span({'t': 'span', 'dir': 'y', 'x': 200, 'y1': 0, 'y2': 100, 'side': 'left', 'text': 'Latency 120ms'})
        txt = next(e for e in out if e.get('t') == 'text')
        assert txt['x'] == pytest.approx(188.0)
        assert txt['align'] == 'right'

    def test_m2_m_plot_shared_xmax_and_zero_x(self):
        out = VCORE.m_plot({
            't': 'plot', 'x': 0, 'y': 200, 'w': 200, 'h': 100,
            'lines': [{'points': [[0, 1], [5, 5]]}, {'points': [[0, 1], [10, 5]]}],
        })
        lines = [e for e in out if e.get('t') == 'line']
        assert lines[0]['points'][-1][0] == pytest.approx(100.0)
        assert lines[1]['points'][-1][0] == pytest.approx(200.0)
        # Zero X does not raise ZeroDivisionError
        out_z = VCORE.m_plot({'t': 'plot', 'x': 0, 'y': 200, 'w': 200, 'h': 100, 'lines': [{'points': [[0, 1], [0, 5]]}]})
        assert any(e.get('t') == 'line' for e in out_z)

    def test_m3_curved_arrow_free_label_follows_bezier_midpoint(self):
        sk, *_ = VCORE.dung([
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 100, 'w': 80, 'h': 50, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'x': 280, 'y': 100, 'w': 80, 'h': 50, 'text': 'B'},
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'bend': 80, 'labelAt': 0.5, 'text': 'mid'},
        ])
        ar = next(e for e in sk if e.get('type') == 'arrow')
        lab = next(e for e in sk if e.get('type') == 'text' and e.get('text') == 'mid')
        p0_y = ar['y'] + ar['points'][0][1]
        ctrl_y = ar['y'] + ar['points'][1][1]
        p2_y = ar['y'] + ar['points'][2][1]
        bez_mid_y = 0.25 * p0_y + 0.5 * ctrl_y + 0.25 * p2_y
        th = 16 * 1.35
        expected_y = bez_mid_y - (th / 2 + 4) - th / 2
        assert abs(lab['y'] - expected_y) < 1.0

    def test_m8_row_col_negative_overhang_offset(self):
        # _co_phan_tu preserves default 2-tuple while with_overhang=True returns 4-tuple
        w2, h2 = VCORE._co_phan_tu({'t': 'pipe', 'w': 140, 'h': 48, 'segments': 3, 'text': 'Kafka'})
        w4, h4, lo, to = VCORE._co_phan_tu({'t': 'pipe', 'w': 140, 'h': 48, 'segments': 3, 'text': 'Kafka'}, with_overhang=True)
        assert (w2, h2) == (w4, h4)
        assert to > 15  # above-label extends above y=0

        # Col with box then above-labeled pipe: pipe's above-label must sit below box + gap
        els = VCORE.bung([{
            't': 'col', 'x': 0, 'y': 0, 'gap': 20, 'elements': [
                {'t': 'box', 'id': 'b1', 'w': 140, 'h': 50, 'text': 'Top'},
                {'t': 'pipe', 'id': 'p1', 'w': 140, 'h': 48, 'segments': 3, 'text': 'Kafka Topic'},
            ],
        }])
        b1 = next(e for e in els if e.get('id') == 'b1')
        p_txt = next(e for e in els if e.get('t') == 'text' and e.get('text') == 'Kafka Topic')
        assert p_txt['y'] >= b1['y'] + b1['h'] + 15

    @pytest.mark.parametrize('macro_spec', [
        {'t': 'swimlane', 'id': 'comp', 'x': 0, 'y': 0, 'lanes': [{'id': 'l1', 'label': 'L1'}], 'nodes': [{'id': 'n1', 'lane': 'l1', 'text': 'S1'}]},
        {'t': 'sequence', 'id': 'comp', 'x': 0, 'y': 0, 'actors': [{'id': 'a1', 'label': 'A'}, {'id': 'a2', 'label': 'B'}], 'messages': [{'from': 'a1', 'to': 'a2', 'text': 'hi'}]},
        {'t': 'lanes', 'id': 'comp', 'x': 0, 'y': 0, 'w': 300, 'lanes': [{'id': 'l1', 'label': 'L1'}]},
        {'t': 'tree', 'id': 'comp', 'x': 0, 'y': 0, 'root': {'text': 'Root', 'children': [{'text': 'Leaf'}]}},
        {'t': 'flow', 'id': 'comp', 'x': 0, 'y': 0, 'steps': [{'title': 'S1'}, {'title': 'S2'}]},
        {'t': 'plot', 'id': 'comp', 'x': 0, 'y': 150, 'w': 200, 'h': 100, 'bars': [{'value': 5, 'label': 'A'}]},
        {'t': 'steps', 'id': 'comp', 'x': 0, 'y': 0, 'items': ['First', 'Second']},
        {'t': 'row', 'id': 'comp', 'x': 0, 'y': 0, 'elements': [{'t': 'box', 'id': 'r1', 'w': 80, 'h': 40, 'text': 'R1'}]},
        {'t': 'col', 'id': 'comp', 'x': 0, 'y': 0, 'elements': [{'t': 'box', 'id': 'c1', 'w': 80, 'h': 40, 'text': 'C1'}]},
    ])
    def test_m13_composite_macro_registers_outer_anchor(self, macro_spec):
        els = [
            macro_spec,
            {'t': 'box', 'id': 'ext', 'x': 500, 'y': 0, 'w': 100, 'h': 50, 'text': 'Ext'},
            {'t': 'arrow', 'from': 'comp', 'to': 'ext'},
            {'t': 'callout', 'from': 'ext', 'to': 'comp'},
        ]
        _sk, _raw, hinh, _la, _goc = VCORE.dung(els)
        assert 'comp' in hinh
        assert hinh['comp']['w'] > 0 and hinh['comp']['h'] > 0

    def test_l4_double_arrow_participates_in_line_jumps(self):
        els = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 80, 'w': 60, 'h': 40, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'x': 260, 'y': 80, 'w': 60, 'h': 40, 'text': 'B'},
            {'t': 'box', 'id': 'c', 'x': 130, 'y': 0, 'w': 60, 'h': 40, 'text': 'C'},
            {'t': 'box', 'id': 'd', 'x': 130, 'y': 160, 'w': 60, 'h': 40, 'text': 'D'},
            {'t': 'arrow', 'from': 'a', 'to': 'b'},
            {'t': 'arrow', 'from': 'c', 'to': 'd', 'double': True, 'jump': True},
        ]
        ctx = VCORE.RenderContext(line_jumps=True)
        sk, raw, hinh, la, goc = VCORE.dung(els, ctx=ctx)
        rails = [e for e in sk if '~gly~d' in str(e.get('id', ''))]
        assert len(rails) == 2
        # Both parallel rails carry the jump-arc vertices (> 2 points)
        assert all(len(r['points']) > 2 for r in rails)
        # Crossing lint suppressed via _jumped_with
        conv = VLINT._synth_conv(sk, raw)
        _cung, nhac = VLINT.soat(conv, hinh, la, goc, sk, None, ctx=ctx)
        assert not [w for w in nhac if 'crosses arrow' in w.lower()]

    def test_l6_ve_core_group_y1_y2_auto_id_prefixes_and_i18n(self, tmp_path):
        # 1. m_group shifts y1 and y2 by dy
        g_els = VCORE.bung([{
            't': 'group', 'dx': 10, 'dy': 50,
            'elements': [{'t': 'span', 'dir': 'y', 'x': 20, 'y1': 0, 'y2': 100, 'text': 'H'}],
        }])
        v_line = next(e for e in g_els if e.get('t') == 'line' and e['points'][0][0] == e['points'][1][0])
        assert v_line['points'] == [[30, 50], [30, 150]]

        # 2. Multiple un-ID'd extended macros do not leak auto-IDs into _ve_id
        sk, _raw, _hinh, _la, _goc = VCORE.dung([
            {'t': 'sticky', 'x': 0, 'y': 0, 'text': 'S1'},
            {'t': 'sticky', 'x': 0, 'y': 0, 'text': 'S2'},
            {'t': 'c4', 'x': 200, 'y': 0, 'text': 'API'},
        ])
        assert not any((e.get('customData') or {}).get('veId', '').startswith(('sticky@', 'c4@')) for e in sk)

        # 3. _chu preserves subKind & queue.items color tokens; rut_nhan extracts title & steps[i].title
        seen = []
        VCORE._chu({
            't': 'queue', 'subKind': 'fifo',
            'items': ['l4', 'err', {'color': 'l3', 'text': 'Order'}],
            'text': 'Queue',
        }, lambda s: seen.append(s) or s)
        assert 'fifo' not in seen
        assert 'l4' not in seen and 'err' not in seen
        assert 'Order' in seen and 'Queue' in seen

        spec_p = tmp_path / 'story.json'
        spec_p.write_text(json.dumps({
            'title': 'System Overview',
            'caption': 'Main caption',
            'steps': [{'title': 'Step One'}, {'title': 'Step Two'}],
            'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'Node'}],
        }), encoding='utf-8')
        VCORE.rut_nhan(spec_p, 'en')
        labels = json.loads(VCORE.file_nhan(spec_p, 'en').read_text(encoding='utf-8'))
        assert 'System Overview' in labels
        assert 'Step One' in labels and 'Step Two' in labels


# ───────────────────────── 4. ve_autolayout: H2, H4, M4, M10, M12 ─────────────────────────
class TestAutolayoutFixes:
    def test_h2_skip_edge_uturn_detour_in_dag_lr_and_same_rank(self):
        sp = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'A', 'text': 'Alpha'},
                {'t': 'box', 'id': 'B', 'text': 'Beta'},
                {'t': 'box', 'id': 'C', 'text': 'Gamma'},
                {'t': 'arrow', 'from': 'A', 'to': 'B'},
                {'t': 'arrow', 'from': 'B', 'to': 'C'},
                {'t': 'arrow', 'from': 'A', 'to': 'C'},
            ],
        }
        ctx = VCORE.RenderContext.from_spec(sp)
        sk, raw, hinh, la, goc = VCORE.dung(sp['elements'], ctx=ctx)
        skip_sk = [e for e in sk if e.get('type') == 'arrow'][2]
        pts = [(skip_sk['x'] + px, skip_sk['y'] + py) for px, py in skip_sk['points']]
        assert len(pts) >= 4
        assert skip_sk.get('roundness') is None
        assert all(abs(pts[i + 1][0] - pts[i][0]) < 1.0 or abs(pts[i + 1][1] - pts[i][1]) < 1.0 for i in range(len(pts) - 1))
        assert not _polyline_crosses_box(pts, hinh['B'])

        # Same-rank skip-edge (A->B, A->C, A->D puts B, C, D in rank 1; B->D skips C)
        sp_sr = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'A', 'text': 'A'},
                {'t': 'box', 'id': 'B', 'text': 'B'},
                {'t': 'box', 'id': 'C', 'text': 'C'},
                {'t': 'box', 'id': 'D', 'text': 'D'},
                {'t': 'arrow', 'from': 'A', 'to': 'B'},
                {'t': 'arrow', 'from': 'A', 'to': 'C'},
                {'t': 'arrow', 'from': 'A', 'to': 'D'},
                {'t': 'arrow', 'from': 'B', 'to': 'D'},
            ],
        }
        ctx_sr = VCORE.RenderContext.from_spec(sp_sr)
        sk_sr, _r, h_sr, _la, _g = VCORE.dung(sp_sr['elements'], ctx=ctx_sr)
        sr_ar = [e for e in sk_sr if e.get('type') == 'arrow'][3]
        sr_pts = [(sr_ar['x'] + px, sr_ar['y'] + py) for px, py in sr_ar['points']]
        assert not _polyline_crosses_box(sr_pts, h_sr['C'])

    def test_h4_multicomp_backedge_isolated_from_other_components(self):
        sp = {
            'layout': {'mode': 'dag-lr', 'align': 'end'},
            'elements': [
                {'t': 'box', 'id': 'A', 'text': 'A'},
                {'t': 'box', 'id': 'B', 'text': 'B', 'h': 220},
                {'t': 'box', 'id': 'C', 'text': 'C'},
                {'t': 'arrow', 'from': 'A', 'to': 'B'},
                {'t': 'arrow', 'from': 'B', 'to': 'C'},
                {'t': 'arrow', 'from': 'C', 'to': 'A'},
                {'t': 'box', 'id': 'D', 'text': 'D'},
                {'t': 'box', 'id': 'E', 'text': 'E'},
                {'t': 'box', 'id': 'F', 'text': 'F'},
                {'t': 'arrow', 'from': 'D', 'to': 'E'},
                {'t': 'arrow', 'from': 'E', 'to': 'F'},
            ],
        }
        ctx = VCORE.RenderContext.from_spec(sp)
        sk, raw, hinh, la, goc = VCORE.dung(sp['elements'], ctx=ctx)
        back_pts = next(a[2] for a in la if a[0] == 'C' and a[1] == 'A')
        for nid in ('D', 'E', 'F'):
            assert not _polyline_crosses_box(back_pts, hinh[nid])
        conv = VLINT._synth_conv(sk, raw)
        cung, nhac = VLINT.soat(conv, hinh, la, goc, sk, None, spec_raw=sp['elements'], ctx=ctx)
        assert not [w for w in (cung + nhac) if 'crosses shape' in w.lower()]

    def test_m4_group_uses_dx_dy_in_apply_dag_layout(self):
        sp = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'group', 'id': 'g_pin', 'dx': 10, 'dy': 20, 'elements': [
                    {'t': 'box', 'id': 'g1', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'Pinned'},
                ]},
                {'t': 'group', 'id': 'g_free', 'elements': [
                    {'t': 'box', 'id': 'g2', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'Free'},
                ]},
                {'t': 'arrow', 'from': 'g_pin', 'to': 'g_free'},
            ],
        }
        laid = VAUTO.apply_autolayout(sp)['elements']
        g_pin = next(e for e in laid if e.get('id') == 'g_pin')
        g_free = next(e for e in laid if e.get('id') == 'g_free')
        assert g_pin['dx'] == 10 and g_pin['dy'] == 20 and 'x' not in g_pin
        assert 'dx' in g_free and 'dy' in g_free and 'x' not in g_free and 'y' not in g_free
        assert g_free['dx'] > g_pin['dx']

    def test_m10_cloudzone_provider_resolves_header_width(self):
        assert VLAY.resolve_cloud_zone({'t': 'cloudzone', 'provider': 'aws'}) == 'aws-vpc'
        assert VLAY.resolve_cloud_zone({'t': 'cloudzone', 'provider': 'gcp'}) == 'gcp-vpc'
        assert VLAY.resolve_cloud_zone({'t': 'cloudzone', 'provider': 'azure'}) == 'azure-vnet'
        els = [
            {'t': 'box', 'id': 'a', 'x': 100, 'y': 100, 'w': 60, 'h': 40, 'text': 'A'},
            {'t': 'cloudzone', 'id': 'z', 'provider': 'aws', 'title': 'Production VPC', 'contains': ['a']},
        ]
        resolved = VLAY.resolve_layout(els, VCORE.bung, VCORE.SHAPES, VCORE.chet)
        z = next(e for e in resolved if e.get('id') == 'z')
        # Must widen past 60 + 2*26 = 112 to accommodate AWS icon + "AWS VPC" pill + "Production VPC"
        assert z['w'] > 220

    def test_m12_gateway_preset_inside_label_dims_with_size_and_sub(self):
        node = {'t': 'node', 'preset': 'apigateway', 'id': 'gw', 'text': 'Enterprise API Gateway', 'sub': 'TLS 1.3 + OAuth2', 'size': 18}
        VAUTO._ensure_default_dims(node)
        assert node['w'] > 180
        assert node['h'] >= 114


# ───────────────────────── 5. ve_connectors: M5, M6, M13 ─────────────────────────
class TestConnectorFixes:
    def test_m5_pair_route_inverts_hv_and_vh(self):
        h = {'a': {'x': 0, 'y': 0, 'w': 100, 'h': 50}, 'b': {'x': 200, 'y': 150, 'w': 100, 'h': 50}}
        p_hv = VCONN._expand_pair({'t': 'pair', 'from': 'a', 'to': 'b', 'route': 'hv'}, h, VCORE.chet)
        assert p_hv[0]['route'] == 'hv' and p_hv[1]['route'] == 'vh'
        p_vh = VCONN._expand_pair({'t': 'pair', 'from': 'a', 'to': 'b', 'route': 'vh'}, h, VCORE.chet)
        assert p_vh[0]['route'] == 'vh' and p_vh[1]['route'] == 'hv'

    def test_m6_u_route_preserves_spread_ports_on_matching_side(self):
        a = {'t': 'box', 'x': 0, 'y': 100, 'w': 100, 'h': 50}
        b = {'t': 'box', 'x': 200, 'y': 100, 'w': 100, 'h': 50}
        pts_same, _ = VCONN._u_route_pts(
            {'route': 'u-top', 'fromSide': 'top', 'toSide': 'top', 'fromAt': 0.3, 'toAt': 0.7,
             '_spread_from': True, '_spread_to': True},
            a, b, VCORE.mep, VCORE.lui,
        )
        assert pts_same[0][0] == pytest.approx(30.0)
        assert pts_same[-1][0] == pytest.approx(270.0)
        # Mismatched side still resets to 0.5
        pts_diff, _ = VCONN._u_route_pts(
            {'route': 'u-top', 'fromSide': 'right', 'toSide': 'left', 'fromAt': 0.3, 'toAt': 0.7,
             '_spread_from': True, '_spread_to': True},
            a, b, VCORE.mep, VCORE.lui,
        )
        assert pts_diff[0][0] == pytest.approx(50.0)
        assert pts_diff[-1][0] == pytest.approx(250.0)

    def test_m13_vertical_fanout_and_fanin_pills(self):
        els = [
            {'t': 'box', 'id': 'hub', 'x': 150, 'y': 0, 'w': 100, 'h': 50, 'text': 'Hub'},
            {'t': 'box', 'id': 'c1', 'x': 40, 'y': 160, 'w': 100, 'h': 50, 'text': 'C1'},
            {'t': 'box', 'id': 'c2', 'x': 260, 'y': 160, 'w': 100, 'h': 50, 'text': 'C2'},
            {'t': 'box', 'id': 'sink', 'x': 150, 'y': 320, 'w': 100, 'h': 50, 'text': 'Sink'},
            {'t': 'fanout', 'from': 'hub', 'to': ['c1', 'c2'], 'dir': 'down', 'protocol': 'gRPC'},
            {'t': 'fanin', 'from': [{'id': 'c1', 'pill': 'ACK'}, {'id': 'c2', 'protocol': 'HTTP'}], 'to': 'sink', 'dir': 'down'},
        ]
        sk, *_ = VCORE.dung(els)
        ids = {e.get('id') for e in sk}
        assert 'fo_hub~gly~pl' in ids
        assert 'fi_c1~gly~pl' in ids
        assert 'fi_c2~gly~pl' in ids


# ───────────────────────── 6. ve_components, ve_extended, ve_layout, ve_lint, excalidraw ─────────────────────────
class TestComponentsExtendedLayoutLintExcalidraw:
    def test_m11_browser_window_dark_contrast(self):
        out = VCORE.m_window({
            't': 'window', 'id': 'w1', 'kind': 'browser',
            'x': 0, 'y': 0, 'w': 200, 'h': 120,
            'color': 'l4', 'fill': 'l4', 'text': 'Dashboard',
        })
        txt = next(e for e in out if e.get('text') == 'Dashboard')
        assert txt['color'] == 'ink'

    def test_l6_gantt_clamping_and_donut_tall_legend_anchor(self):
        g_out = VCORE.m_gantt({
            't': 'gantt', 'id': 'g', 'x': 0, 'y': 0, 'w': 600, 'start': 0, 'end': 10,
            'tasks': [
                {'id': 't1', 'label': 'Early', 'start': -5, 'end': 3},
                {'id': 't2', 'label': 'Late', 'start': 8, 'end': 20},
            ],
        })
        frame = next(e for e in g_out if e.get('id') == 'g~gly~frame')
        sep = next(e for e in g_out if e.get('id') == 'g~gly~lsep')
        chart_x = sep['points'][0][0]
        chart_right = frame['x'] + frame['w']
        bars = [e for e in g_out if '~gly~bar' in str(e.get('id', ''))]
        assert len(bars) == 2
        for b in bars:
            assert b['x'] >= chart_x - 1e-6
            assert b['x'] + b['w'] <= chart_right + 1e-6

        # Donut with 10 slices -> right-side legend (260px) taller than 2*r (120px)
        d_out = VCORE.m_donut({
            't': 'donut', 'id': 'd', 'cx': 100, 'cy': 150, 'r': 60, 'legend': 'right',
            'slices': [{'label': f'S{i}', 'value': 10} for i in range(10)],
        })
        anc = next(e for e in d_out if e.get('t') == 'anchor' and e.get('id') == 'd')
        lg_boxes = [e for e in d_out if '~gly~lg' in str(e.get('id', ''))]
        min_lg_y = min(e['y'] for e in lg_boxes)
        max_lg_y = max(e['y'] + e['h'] for e in lg_boxes)
        assert anc['y'] <= min_lg_y
        assert anc['y'] + anc['h'] >= max_lg_y

    def test_m9_m10_l1_l2_ve_layout_fixes(self):
        # M9: ring/donut with cx/cy work with rightOf/below/contains
        els_m9 = [
            {'t': 'ring', 'id': 'r1', 'cx': 120, 'cy': 120, 'r': 60, 'nodes': [{'id': 'rn1', 'angle': 0, 'label': 'N1'}]},
            {'t': 'donut', 'id': 'd1', 'cx': 120, 'cy': 300, 'r': 50, 'slices': [{'label': 'A', 'value': 1}]},
            {'t': 'box', 'id': 'beside', 'rightOf': 'r1', 'w': 100, 'h': 50, 'text': 'Beside'},
            {'t': 'c4', 'id': 'c4_zone', 'title': 'Boundary', 'contains': ['r1', 'd1', 'beside']},
        ]
        res_m9 = VLAY.resolve_layout(els_m9, VCORE.bung, VCORE.SHAPES, VCORE.chet)
        beside = next(e for e in res_m9 if e.get('id') == 'beside')
        c4_z = next(e for e in res_m9 if e.get('id') == 'c4_zone')
        assert beside['x'] > 180
        # M10: c4 auto-fit defaults kind to 'boundary'
        assert c4_z['kind'] == 'boundary'
        assert c4_z['w'] > 200

        # L1: _record_elem does not double-count internal anchor offset for cloud/person in row
        els_l1 = [
            {'t': 'row', 'x': 100, 'y': 100, 'gap': 40, 'elements': [
                {'t': 'cloud', 'id': 'cl', 'w': 200, 'h': 100, 'text': 'Cloud'},
                {'t': 'person', 'id': 'u', 'h': 70, 'text': 'User'},
            ]},
            {'t': 'box', 'id': 'under_cl', 'below': 'cl', 'w': 100, 'h': 40, 'text': 'Below'},
        ]
        res_l1 = VLAY.resolve_layout(els_l1, VCORE.bung, VCORE.SHAPES, VCORE.chet)
        under_cl = next(e for e in res_l1 if e.get('id') == 'under_cl')
        # cloud anchor center x is 100 + 200*0.05 + (200*0.9)/2 = 200 (not shifted twice to 210!)
        assert under_cl['x'] + under_cl['w'] / 2 == pytest.approx(200.0, abs=1.0)

        # L2: bubble with long text infers 'bottom' tail using measured width (not hardcoded 160)
        els_l2 = [
            {'t': 'box', 'id': 'tgt', 'x': 200, 'y': 200, 'w': 100, 'h': 50, 'text': 'Target'},
            {'t': 'bubble', 'id': 'bub', 'to': 'tgt', 'text': 'Very long explanatory callout bubble text'},
        ]
        res_l2 = VLAY.resolve_layout(els_l2, VCORE.bung, VCORE.SHAPES, VCORE.chet)
        bub = next(e for e in res_l2 if e.get('id') == 'bub')
        assert bub['tail'] == 'bottom'

    def test_m16_curved_arrow_collision_and_l6_reverse_only_check2c(self):
        # M16: curved arrow whose control vertex lies inside box 'obs' while Bezier curve stays clear
        # p0=(86,125), p2=(314,125), bend=-120 -> ctrl=(200, 5), bezier apex=(200, 65)
        # Box obs at y=0..40 contains control vertex (200, 5) & control polygon, but Bezier curve stays at y>=65!
        els_clear = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 100, 'w': 80, 'h': 50, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'x': 320, 'y': 100, 'w': 80, 'h': 50, 'text': 'B'},
            {'t': 'box', 'id': 'obs', 'x': 160, 'y': 0, 'w': 80, 'h': 40, 'text': 'Obs'},
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'bend': -120},
        ]
        sk, raw, hinh, la, goc = VCORE.dung(els_clear)
        conv = VLINT._synth_conv(sk, raw)
        _cung, nhac = VLINT.soat(conv, hinh, la, goc, sk, None)
        assert not [w for w in nhac if "crosses shape 'obs'" in w]

        # Now place obs right on the Bezier apex (y=50..85): curve DOES cross obs -> caught!
        els_hit = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 100, 'w': 80, 'h': 50, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'x': 320, 'y': 100, 'w': 80, 'h': 50, 'text': 'B'},
            {'t': 'box', 'id': 'obs', 'x': 160, 'y': 50, 'w': 80, 'h': 35, 'text': 'Obs'},
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'bend': -120},
        ]
        sk2, raw2, hinh2, la2, goc2 = VCORE.dung(els_hit)
        conv2 = VLINT._synth_conv(sk2, raw2)
        _cung2, nhac2 = VLINT.soat(conv2, hinh2, la2, goc2, sk2, None)
        assert any("crosses shape 'obs'" in w for w in nhac2)

        # L6 Check 2c: reverse-only arrow (`head: "none", tail: "arrow"`) checks pts[0], not pts[-1]
        els_rev = [
            {'t': 'box', 'id': 'wall', 'x': 100, 'y': 0, 'w': 100, 'h': 100, 'text': 'Wall'},
            {'t': 'arrow', 'points': [[90, 50], [220, 50]], 'head': 'none', 'tail': 'arrow'},
        ]
        sk3, raw3, hinh3, la3, goc3 = VCORE.dung(els_rev)
        conv3 = VLINT._synth_conv(sk3, raw3)
        _cung3, nhac3 = VLINT.soat(conv3, hinh3, la3, goc3, sk3, None)
        # pts[0]=(90,50) has the tail arrowhead pointing left, extending rightward into wall (100..200) -> caught!
        assert any('arrowhead at (90,50)' in w for w in nhac3)
        # pts[-1]=(220,50) has NO head -> must NOT be flagged!
        assert not any('arrowhead at (220,50)' in w for w in nhac3)

    def test_l5_excalidraw_mask_luminance_3rd_cutout_and_no_root_write(self):
        # 3rd+ black / var(--ink) cutout remapped to var(--pre-bg) and passes T.audit(svg) == []
        svg_in = (
            '<svg xmlns="http://www.w3.org/2000/svg">'
            '<mask id="m1">'
            '<rect fill="#ffffff" width="100" height="100"/>'
            '<rect fill="#000000" x="10" y="10" width="20" height="10"/>'
            '<rect fill="#000000" x="50" y="10" width="20" height="10"/>'
            '<rect fill="#000000" x="50" y="50" width="20" height="10"/>'
            '</mask>'
            '</svg>'
        )
        svg_out = EXCA._fix_mask_luminance(T.tokenize(svg_in))
        assert svg_out.count('fill="var(--pre-fg)"') == 1
        assert svg_out.count('fill="var(--pre-bg)"') == 3
        assert T.audit(svg_out) == []

        # Legacy render() does not write _exca-<pid>.html into ROOT
        src = inspect.getsource(EXCA.render)
        assert '_exca-' not in src
        assert 'pg.route(' in src

    def test_core_return_tuple_invariants(self, tmp_path):
        res_dung = ve.dung([{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'A'}])
        assert len(res_dung) == 5
        res_dich = ve.dich(tmp_path / 'f.json', 'en', [{'t': 'box', 'id': 'a', 'text': 'Xin chào'}], 'Chú thích', bang={'Xin chào': 'Hello', 'Chú thích': 'Cap'})
        assert len(res_dich) == 4
