"""Comprehensive fast tests for Phase P5 Item #7:
  - Bi-Directional `.excalidraw` Reverse Layout Sync (`scripts/ve_sync_layout.py`)
  - Upgraded Live Preview Studio v2 (`scripts/ve_studio.py`)
"""
from __future__ import annotations

import copy
import http.client
import json
import pathlib
import sys
import urllib.error
import urllib.request

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ve  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_lint as _vl  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_studio  # noqa: E402
import ve_sync_layout as VSYNC  # noqa: E402


def _assert_spec_valid(spec: dict) -> tuple[list, dict]:
    errs, _warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [], f'schema errors: {errs}'
    ctx = ve.RenderContext.from_spec(spec)
    sk, _raw, hinh, _arrows, _goc = ve.dung(spec['elements'], ctx=ctx)
    assert len(sk) > 0
    return sk, hinh


def _compile_excalidraw_doc(spec: dict) -> dict:
    """Compile a spec into a realistic Excalidraw v2 document (no customData) without Chromium."""
    ctx = ve.RenderContext.from_spec(spec)
    sk, raw, hinh, lint_arrows, _goc = ve.dung(spec['elements'], ctx=ctx)
    conv = _vl._synth_conv(sk, raw)
    arrow_id_map = {idx: item[4].get('_el_id') for idx, item in enumerate(lint_arrows)}
    exca_els = VCONN.attach_excalidraw_editability(conv, hinh, lint_arrows, arrow_id_map)
    return {'type': 'excalidraw', 'version': 2, 'elements': exca_els, 'appState': {}, 'files': {}}


# ═══════════════════════════ 1. REVERSE LAYOUT SYNC TESTS ═══════════════════════════
class TestSyncLayoutMatchingAndWriteback:
    def test_primary_match_via_custom_data_ve_id_move_and_resize(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'api', 'x': 20, 'y': 40, 'w': 120, 'h': 60, 'text': 'API'},
                {'t': 'box', 'id': 'db', 'x': 220, 'y': 40, 'w': 120, 'h': 60, 'text': 'DB'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
            ],
        }
        orig_snapshot = copy.deepcopy(spec)
        exca_doc = {
            'type': 'excalidraw',
            'version': 2,
            'elements': [
                # Primary veRole shape with synthetic random ID (moved + resized)
                {
                    'id': 'rand-primary-1', 'type': 'rectangle',
                    'x': 80, 'y': 110, 'width': 170, 'height': 84,
                    'isDeleted': False,
                    'customData': {'veId': 'api', 'veRole': 'primary'},
                },
                # Decorative badge sharing veId must not distort primary rect
                {
                    'id': 'rand-badge-1', 'type': 'ellipse',
                    'x': 240, 'y': 100, 'width': 24, 'height': 24,
                    'isDeleted': False,
                    'customData': {'veId': 'api', 'veRole': 'badge'},
                },
                # Second shape with veId only (no veRole) + bound text
                {
                    'id': 'rand-db-rect', 'type': 'rectangle',
                    'x': 310, 'y': 95, 'width': 120, 'height': 60,
                    'isDeleted': False,
                    'customData': {'veId': 'db'},
                },
                {
                    'id': 'rand-db-txt', 'type': 'text', 'containerId': 'rand-db-rect',
                    'x': 350, 'y': 115, 'width': 30, 'height': 20, 'text': 'DB',
                    'isDeleted': False,
                    'customData': {'veId': 'db'},
                },
            ],
        }

        res = VSYNC.sync_layout_from_excalidraw(spec, exca_doc)
        # Input spec must never be mutated
        assert spec == orig_snapshot
        assert isinstance(res, VSYNC.SyncLayoutResult)
        assert res.changed is True
        assert res.matched == 2
        assert res.unmatched_spec_ids == []
        assert res.skipped_deleted == 0
        assert len(res.changes) == 2

        by_id = {e['id']: e for e in res.spec['elements'] if 'id' in e}
        assert (by_id['api']['x'], by_id['api']['y'], by_id['api']['w'], by_id['api']['h']) == (80, 110, 170, 84)
        assert (by_id['db']['x'], by_id['db']['y'], by_id['db']['w'], by_id['db']['h']) == (310, 95, 120, 60)

        ch_api = next(c for c in res.changes if c.item_id == 'api')
        assert ch_api.mode == 'abs'
        assert ch_api.old_rect == (20.0, 40.0, 120.0, 60.0)
        assert ch_api.new_rect == (80.0, 110.0, 170.0, 84.0)
        assert set(ch_api.fields_updated) == {'x', 'y', 'w', 'h'}
        _assert_spec_valid(res.spec)

    def test_secondary_deterministic_build_match_without_custom_data(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'gw', 'x': 40, 'y': 60, 'w': 130, 'h': 56, 'text': 'Gateway'},
                {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'x': 280, 'y': 50, 'text': 'Orders DB'},
                {'t': 'node', 'preset': 'redis', 'id': 'rc', 'x': 280, 'y': 210, 'text': 'Session Cache'},
                {'t': 'node', 'preset': 'cloudflare', 'id': 'cdn', 'x': 40, 'y': 210, 'text': 'Edge CDN'},
                {'t': 'arrow', 'from': 'gw', 'to': 'pg'},
                {'t': 'arrow', 'from': 'gw', 'to': 'rc'},
            ],
        }
        # 1. Zero-edit roundtrip produces zero spurious drift (even on composite macros with badges/labels!)
        exca_clean = _compile_excalidraw_doc(spec)
        res_clean = VSYNC.sync_layout_from_excalidraw(spec, exca_clean)
        assert res_clean.changed is False
        assert res_clean.changes == []
        assert res_clean.matched == 4
        assert res_clean.unmatched_spec_ids == []

        # 2. Mutate emitted elements directly (no customData!) — both plain box & composite preset group
        exca_edited = copy.deepcopy(exca_clean)
        for el in exca_edited['elements']:
            if el.get('id') == 'gw':
                el['x'] += 35
                el['y'] -= 20
                el['width'] = 160
            elif 'grp_pg' in (el.get('groupIds') or []) or str(el.get('id', '')).startswith('pg'):
                el['x'] += 80
                el['y'] += 45

        res = VSYNC.sync_layout_from_excalidraw(spec, exca_edited)
        assert res.changed is True
        assert res.matched == 4
        assert [c.item_id for c in res.changes] == ['gw', 'pg']

        by_id = {e['id']: e for e in res.spec['elements'] if 'id' in e}
        assert by_id['gw']['x'] == 75 and by_id['gw']['y'] == 40 and by_id['gw']['w'] == 160
        assert by_id['pg']['x'] == 360 and by_id['pg']['y'] == 95
        # Unmoved nodes stayed untouched
        assert by_id['rc']['x'] == 280 and by_id['rc']['y'] == 210
        assert by_id['cdn']['x'] == 40 and by_id['cdn']['y'] == 210
        _assert_spec_valid(res.spec)

        # 3. Also works directly on raw `ve.dung()` skeleton elements (no _synth_conv / no attach_excalidraw_editability)
        ctx = ve.RenderContext.from_spec(spec)
        sk, _raw, _hinh, _arrows, _goc = ve.dung(spec['elements'], ctx=ctx)
        for el in sk:
            if el.get('id') == 'gw':
                el['x'] += 50
                el['y'] += 25
        res_sk = VSYNC.sync_layout_from_excalidraw(spec, {'type': 'excalidraw', 'version': 2, 'elements': sk})
        assert res_sk.changed is True
        by_id_sk = {e['id']: e for e in res_sk.spec['elements'] if 'id' in e}
        assert by_id_sk['gw']['x'] == 90 and by_id_sk['gw']['y'] == 85

    def test_tertiary_label_fallback_unique_only(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'auth', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'Auth Service'},
                {'t': 'diamond', 'id': 'ok', 'x': 200, 'y': 0, 'w': 120, 'h': 80, 'text': 'Valid?'},
                # Ambiguous duplicate labels must NOT be guessed
                {'t': 'box', 'id': 'w1', 'x': 0, 'y': 140, 'w': 100, 'h': 50, 'text': 'Worker'},
                {'t': 'box', 'id': 'w2', 'x': 160, 'y': 140, 'w': 100, 'h': 50, 'text': 'Worker'},
            ],
        }
        # Recreated shapes: brand new IDs, no groupIds, no customData
        exca_doc = {
            'type': 'excalidraw',
            'version': 2,
            'elements': [
                {'id': 'new_1', 'type': 'rectangle', 'x': 65, 'y': 30, 'width': 140, 'height': 60, 'isDeleted': False},
                {'id': 'new_1_t', 'type': 'text', 'containerId': 'new_1', 'x': 75, 'y': 50, 'width': 90, 'height': 20, 'text': '  auth   service ', 'isDeleted': False},
                {'id': 'new_2', 'type': 'diamond', 'x': 260, 'y': 40, 'width': 120, 'height': 80, 'isDeleted': False},
                {'id': 'new_2_t', 'type': 'text', 'containerId': 'new_2', 'x': 290, 'y': 70, 'width': 50, 'height': 20, 'text': 'Valid?', 'isDeleted': False},
                {'id': 'dup_a', 'type': 'rectangle', 'x': 500, 'y': 500, 'width': 100, 'height': 50, 'isDeleted': False},
                {'id': 'dup_a_t', 'type': 'text', 'containerId': 'dup_a', 'x': 510, 'y': 515, 'width': 50, 'height': 20, 'text': 'Worker', 'isDeleted': False},
                {'id': 'dup_b', 'type': 'rectangle', 'x': 700, 'y': 500, 'width': 100, 'height': 50, 'isDeleted': False},
                {'id': 'dup_b_t', 'type': 'text', 'containerId': 'dup_b', 'x': 710, 'y': 515, 'width': 50, 'height': 20, 'text': 'Worker', 'isDeleted': False},
            ],
        }

        res = VSYNC.sync_layout_from_excalidraw(spec, exca_doc)
        assert res.matched == 2
        assert set(res.unmatched_spec_ids) == {'w1', 'w2'}
        by_id = {e['id']: e for e in res.spec['elements'] if 'id' in e}
        assert (by_id['auth']['x'], by_id['auth']['y'], by_id['auth']['w'], by_id['auth']['h']) == (65, 30, 140, 60)
        assert (by_id['ok']['x'], by_id['ok']['y']) == (260, 40)
        # Ambiguous workers unchanged
        assert (by_id['w1']['x'], by_id['w1']['y']) == (0, 140)
        assert (by_id['w2']['x'], by_id['w2']['y']) == (160, 140)

    def test_ignores_deleted_elements_jitter_and_sync_size_false(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 100, 'y': 100, 'w': 120, 'h': 60, 'text': 'Alpha'},
                {'t': 'box', 'id': 'b', 'x': 300, 'y': 100, 'w': 120, 'h': 60, 'text': 'Beta'},
            ],
        }
        exca_doc = {
            'type': 'excalidraw',
            'version': 2,
            'elements': [
                # Sub-tolerance jitter (< 1.5px) on 'a'
                {'id': 'a', 'type': 'rectangle', 'x': 101.0, 'y': 99.2, 'width': 120.8, 'height': 59.5, 'isDeleted': False},
                # Deleted element for 'b' must be ignored
                {'id': 'b', 'type': 'rectangle', 'x': 999, 'y': 999, 'width': 200, 'height': 200, 'isDeleted': True, 'customData': {'veId': 'b'}},
                {'id': 'junk', 'type': 'rectangle', 'x': 0, 'y': 0, 'width': 10, 'height': 10, 'isDeleted': True},
            ],
        }
        res = VSYNC.sync_layout_from_excalidraw(spec, exca_doc, tolerance=1.5)
        assert res.skipped_deleted == 2
        assert res.matched == 1
        assert res.unmatched_spec_ids == ['b']
        assert res.changed is False
        assert res.changes == []

        # sync_size=False updates x/y while leaving w/h untouched
        exca_resize = {
            'type': 'excalidraw',
            'version': 2,
            'elements': [
                {'id': 'a', 'type': 'rectangle', 'x': 140, 'y': 125, 'width': 210, 'height': 95, 'isDeleted': False},
            ],
        }
        res_nosize = VSYNC.sync_layout_from_excalidraw(spec, exca_resize, sync_size=False)
        assert res_nosize.changed is True
        a_out = res_nosize.spec['elements'][0]
        assert (a_out['x'], a_out['y'], a_out['w'], a_out['h']) == (140, 125, 120, 60)

    def test_relative_positioned_item_accumulates_dx_dy_and_detach_option(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 120, 'h': 60, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 60, 'w': 120, 'h': 60, 'text': 'Server'},
            ],
        }
        exca = _compile_excalidraw_doc(spec)
        # Move only 'b' by (+30, -15)
        for el in exca['elements']:
            if el.get('id') == 'b':
                el['x'] += 30
                el['y'] -= 15

        res = VSYNC.sync_layout_from_excalidraw(spec, exca)
        assert res.changed is True
        assert len(res.changes) == 1
        ch = res.changes[0]
        assert ch.item_id == 'b' and ch.mode == 'offset'
        assert set(ch.fields_updated) == {'dx', 'dy'}

        b_spec = res.spec['elements'][1]
        assert b_spec['rightOf'] == 'a'
        assert b_spec['gap'] == 60
        assert 'x' not in b_spec and 'y' not in b_spec
        assert b_spec['dx'] == 30 and b_spec['dy'] == -15
        _assert_spec_valid(res.spec)

        # Verify re-compiled geometry matches edited position
        _, hinh_after = _assert_spec_valid(res.spec)
        assert abs(hinh_after['b']['x'] - ch.new_rect[0]) < 1.0
        assert abs(hinh_after['b']['y'] - ch.new_rect[1]) < 1.0

        # Group drag BOTH 'a' and 'b' by (+50, 0) must NOT double-shift 'b'
        exca_both = _compile_excalidraw_doc(spec)
        for el in exca_both['elements']:
            if el.get('id') in ('a', 'b'):
                el['x'] += 50
        res_both = VSYNC.sync_layout_from_excalidraw(spec, exca_both)
        assert res_both.spec['elements'][0]['x'] == 70
        assert 'dx' not in res_both.spec['elements'][1]

        # detach_relative=True converts to explicit x/y and strips rightOf
        res_detach = VSYNC.sync_layout_from_excalidraw(spec, exca, detach_relative=True)
        b_det = res_detach.spec['elements'][1]
        assert 'rightOf' not in b_det and 'gap' not in b_det
        assert b_det['x'] == 230 and b_det['y'] == 25
        assert res_detach.changes[0].mode == 'abs'
        _assert_spec_valid(res_detach.spec)

    def test_auto_dag_spec_node_move_pins_cleanly(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'Nginx'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Postgres'},
                {'t': 'arrow', 'from': 'gw', 'to': 'db'},
            ],
        }
        exca = _compile_excalidraw_doc(spec)
        # Move 'db' by (+60, +35)
        for el in exca['elements']:
            if 'grp_db' in (el.get('groupIds') or []) or str(el.get('id', '')).startswith('db'):
                el['x'] += 60
                el['y'] += 35

        # Default pin_dag=True pins explicit x/y which ve_autolayout preserves natively
        res = VSYNC.sync_layout_from_excalidraw(spec, exca)
        assert res.changed is True
        db_pinned = next(e for e in res.spec['elements'] if e.get('id') == 'db')
        assert 'x' in db_pinned and 'y' in db_pinned
        assert res.changes[0].item_id == 'db' and res.changes[0].mode == 'abs'
        _, hinh_after = _assert_spec_valid(res.spec)
        assert abs(hinh_after['db']['x'] - res.changes[0].new_rect[0]) < 1.0
        assert abs(hinh_after['db']['y'] - res.changes[0].new_rect[1]) < 1.0

        # pin_dag=False uses dx/dy nudge offsets on the DAG node
        res_off = VSYNC.sync_layout_from_excalidraw(spec, exca, pin_dag=False)
        db_off = next(e for e in res_off.spec['elements'] if e.get('id') == 'db')
        assert db_off.get('dx') == 60 and db_off.get('dy') == 35
        assert 'x' not in db_off and 'y' not in db_off
        _assert_spec_valid(res_off.spec)

    def test_nested_group_with_prefix_and_origin_offset(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'c', 'x': 0, 'y': 50, 'w': 90, 'h': 50, 'text': 'Before'},
                {
                    't': 'group', 'dx': 400, 'dy': 20, 'prefix': 'after_',
                    'elements': [
                        {'t': 'box', 'id': 'c', 'x': 10, 'y': 30, 'w': 90, 'h': 50, 'text': 'After'},
                    ],
                },
            ],
        }
        exca = _compile_excalidraw_doc(spec)
        # 'after_c' starts at canvas (410, 50); move it to (450, 90) -> local should become (50, 70)
        for el in exca['elements']:
            if el.get('id') == 'after_c':
                el['x'] += 40
                el['y'] += 40

        res = VSYNC.sync_layout_from_excalidraw(spec, exca)
        assert res.changed is True
        assert [c.item_id for c in res.changes] == ['after_c']
        child = res.spec['elements'][1]['elements'][0]
        assert child['x'] == 50 and child['y'] == 70
        _, hinh_after = _assert_spec_valid(res.spec)
        assert (hinh_after['after_c']['x'], hinh_after['after_c']['y']) == (450, 90)

    def test_sync_layout_files_dry_run_output_and_in_place(self, tmp_path):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 10, 'y': 20, 'w': 100, 'h': 50, 'text': 'A'},
            ],
        }
        exca = _compile_excalidraw_doc(spec)
        for el in exca['elements']:
            if el.get('id') == 'a':
                el['x'] = 110
                el['y'] = 70

        sp_path = tmp_path / 'fig.json'
        ex_path = tmp_path / 'fig.excalidraw'
        orig_text = json.dumps(spec, indent=2)
        sp_path.write_text(orig_text, encoding='utf-8')
        ex_path.write_text(json.dumps(exca), encoding='utf-8')

        # 1. dry_run=True never touches disk
        out_path = tmp_path / 'fig.synced.json'
        res_dry = VSYNC.sync_layout_files(sp_path, ex_path, output=out_path, dry_run=True)
        assert res_dry.changed is True
        assert not out_path.exists()
        assert sp_path.read_text(encoding='utf-8') == orig_text

        # 2. output=... writes new file, leaves original intact
        res_out = VSYNC.sync_layout_files(sp_path, ex_path, output=out_path)
        assert res_out.changed is True
        assert out_path.is_file()
        assert json.loads(out_path.read_text(encoding='utf-8'))['elements'][0]['x'] == 110
        assert sp_path.read_text(encoding='utf-8') == orig_text

        # 3. in_place=True overwrites spec_path
        res_ip = VSYNC.sync_layout_files(sp_path, ex_path, in_place=True)
        assert res_ip.changed is True
        updated_disk = json.loads(sp_path.read_text(encoding='utf-8'))
        assert updated_disk['elements'][0]['x'] == 110 and updated_disk['elements'][0]['y'] == 70

        # 4. Both output and in_place=True rejected
        with pytest.raises(ValueError):
            VSYNC.sync_layout_files(sp_path, ex_path, output=out_path, in_place=True)

    def test_apply_node_move_explicit_relative_dag_and_unknown(self):
        # Explicit + relative
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 30, 'w': 120, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 50, 'w': 120, 'h': 50, 'text': 'B'},
            ],
        }
        orig = copy.deepcopy(spec)
        s1, changed1 = VSYNC.apply_node_move(spec, 'a', 45, -10, new_w=160)
        assert spec == orig
        assert changed1 is True
        assert (s1['elements'][0]['x'], s1['elements'][0]['y'], s1['elements'][0]['w']) == (65, 20, 160)

        s2, changed2 = VSYNC.apply_node_move(s1, 'b', 20, 15)
        assert changed2 is True
        assert s2['elements'][1]['rightOf'] == 'a'
        assert s2['elements'][1]['dx'] == 20 and s2['elements'][1]['dy'] == 15

        # Accumulate again on relative item
        s3, changed3 = VSYNC.apply_node_move(s2, 'b', -5, 10)
        assert changed3 is True
        assert s3['elements'][1]['dx'] == 15 and s3['elements'][1]['dy'] == 25

        # Unknown id returns (copy, False)
        s_unk, changed_unk = VSYNC.apply_node_move(spec, 'missing', 10, 10)
        assert changed_unk is False and s_unk == spec

        # Auto-DAG node pins explicit x/y
        dag = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'GW'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'DB'},
                {'t': 'arrow', 'from': 'gw', 'to': 'db'},
            ],
        }
        _, hinh_before = _assert_spec_valid(dag)
        dag2, ch_dag = VSYNC.apply_node_move(dag, 'db', 40, -20)
        assert ch_dag is True
        _, hinh_after = _assert_spec_valid(dag2)
        assert abs(hinh_after['db']['x'] - (hinh_before['db']['x'] + 40)) < 1.0
        assert abs(hinh_after['db']['y'] - (hinh_before['db']['y'] - 20)) < 1.0


# ═══════════════════════════ 2. LIVE PREVIEW STUDIO V2 TESTS ═══════════════════════════
class TestLiveStudioV2:
    def _raw_req(self, port: int, method: str, path: str, headers: dict | None = None, body: bytes = b''):
        hdrs = dict(headers or {})
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        try:
            conn.putrequest(method, path, skip_host='Host' in hdrs)
            for k, v in hdrs.items():
                conn.putheader(k, v)
            conn.endheaders(body)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, dict(resp.getheaders()), data
        finally:
            conn.close()

    def _http_get_json(self, url: str) -> tuple[int, dict]:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode('utf-8'))

    def _http_post_json(self, url: str, body: dict) -> tuple[int, dict]:
        data = json.dumps(body).encode('utf-8')
        req = urllib.request.Request(url, data=data, method='POST', headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode('utf-8'))

    def test_studio_html_has_split_mode_presets_click_jump_and_drag_handlers(self):
        html = ve_studio.render_studio_html('StudioV2Test')
        # 1. Split Light | Dark view mode
        for token in ('btn-theme', 'btn-mode-light', 'btn-mode-dark', 'btn-mode-split',
                      'stage-container', 'pane-dark', 'data-theme="light"', 'data-theme="dark"',
                      'svg-host-dark', 'prefixSvgIds'):
            assert token in html, f'missing split-mode UI token: {token}'
        # 2. Click-to-Jump & Hit Layer
        for token in ('ve-hit-layer', 'data-ve-id', 'jumpToItemInEditor', 'node_map'):
            assert token in html, f'missing click-jump token: {token}'
        # 3. Direct Drag-to-Move + Undo + Save
        for token in ('ve-drag-ghost', 'drag-badge', '/api/move', '/api/save', 'btn-save-spec', 'btn-undo'):
            assert token in html, f'missing drag/save token: {token}'
        # 4. Preset Search & Insert Bar
        for token in ('btn-presets', 'preset-drawer', 'preset-search', '/api/presets',
                      str(len(VC.PRESETS)), str(len(VC.PRESET_ALIASES))):
            assert token in html, f'missing preset picker token: {token}'

    def test_node_map_accurate_line_numbers_including_nested_groups(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'gw', 'x': 0, 'y': 40, 'w': 120, 'h': 56, 'text': 'Gateway'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'x': 240, 'y': 30, 'text': 'Orders DB'},
                {
                    't': 'group', 'dx': 420, 'prefix': 'v2_',
                    'elements': [
                        {'t': 'box', 'id': 'gw', 'x': 0, 'y': 40, 'w': 120, 'h': 56, 'text': 'Gateway v2'},
                    ],
                },
                {'t': 'arrow', 'id': 'edge1', 'from': 'gw', 'to': 'db'},
            ],
        }
        formatted = json.dumps(spec, ensure_ascii=False, indent=2)
        lines = formatted.splitlines()
        nmap = ve_studio.build_node_map(spec, spec_text=formatted)

        assert set(nmap.keys()) == {'gw', 'db', 'v2_gw'}
        assert 'edge1' not in nmap  # connectors excluded from node_map

        # Verify each mapped line number actually contains the corresponding `"id": "..."`
        assert '"id": "gw"' in lines[nmap['gw']['line'] - 1]
        assert '"id": "db"' in lines[nmap['db']['line'] - 1]
        assert '"id": "gw"' in lines[nmap['v2_gw']['line'] - 1]
        assert nmap['v2_gw']['line'] > nmap['db']['line'] > nmap['gw']['line']

        # Verify bounds & metadata
        assert (nmap['gw']['x'], nmap['gw']['y'], nmap['gw']['w'], nmap['gw']['h']) == (0.0, 40.0, 120.0, 56.0)
        assert (nmap['v2_gw']['x'], nmap['v2_gw']['y']) == (420.0, 40.0)
        assert nmap['db']['kind'] == 'node:postgres'
        assert nmap['db']['label'] == 'Orders DB'
        assert nmap['db']['movable'] is True
        assert 'svgX' in nmap['db'] and 'svgY' in nmap['db']

    def test_api_presets_search_aliases_and_domain_filter(self, tmp_path):
        spec_path = tmp_path / 's.json'
        spec_path.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'A'}],
        }), encoding='utf-8')

        with ve_studio.StudioServer(spec_path, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')

            # 1. Default listing
            st, data = self._http_get_json(f'{base}/api/presets')
            assert st == 200 and data['ok'] is True
            assert data['totalPresets'] == len(VC.PRESETS) == 452
            assert data['totalAliases'] == len(VC.PRESET_ALIASES) == 225
            assert len(data['presets']) == 40

            # 2. Direct name search: postgres
            st, pg_data = self._http_get_json(f'{base}/api/presets?q=postgres')
            assert st == 200 and pg_data['presets']
            top = pg_data['presets'][0]
            assert top['name'] == 'postgres'
            assert top['shape'] == 'db' and top['kind'] == 'sql' and top['icon'] == 'postgres'
            assert 'pg' in top['aliases'] and 'postgresql' in top['aliases']
            assert top['snippet']['t'] == 'node' and top['snippet']['preset'] == 'postgres'

            # 3. Alias search: pg -> postgres!
            st, alias_data = self._http_get_json(f'{base}/api/presets?q=pg')
            assert st == 200 and alias_data['presets']
            assert alias_data['presets'][0]['name'] == 'postgres'

            # 4. Domain filter
            st, obs_data = self._http_get_json(f'{base}/api/presets?domain=Observability&limit=100')
            assert st == 200 and obs_data['presets']
            assert all('Observability' in p['category'] for p in obs_data['presets'])

            # 5. Invalid limit -> 400
            st_bad, _ = self._http_get_json(f'{base}/api/presets?limit=notanint')
            assert st_bad == 400

    def test_api_move_save_and_security_hardening(self, tmp_path):
        spec_path = tmp_path / 'arch.json'
        init_spec = {
            'elements': [
                {'t': 'box', 'id': 'api', 'x': 40, 'y': 60, 'w': 140, 'h': 60, 'text': 'API'},
                {'t': 'node', 'preset': 'redis', 'id': 'rc', 'rightOf': 'api', 'gap': 60, 'text': 'Redis'},
                {'t': 'frame', 'id': 'grp', 'title': 'Zone', 'contains': ['api', 'rc']},
                {'t': 'arrow', 'id': 'e1', 'from': 'api', 'to': 'rc'},
            ],
        }
        spec_path.write_text(json.dumps(init_spec, indent=2), encoding='utf-8')

        with ve_studio.StudioServer(spec_path, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')
            p = srv.port

            # 1. GET /api/state includes node_map & canSave=True
            st, st0 = self._http_get_json(f'{base}/api/state')
            assert st == 200
            assert st0['canSave'] is True
            assert 'api' in st0['node_map'] and 'rc' in st0['node_map']
            assert st0['node_map']['api']['movable'] is True
            assert st0['node_map']['grp']['movable'] is False

            # 2. POST /api/move updates explicit item & returns formatted specText + updated node_map
            st, m1 = self._http_post_json(f'{base}/api/move', {'id': 'api', 'dx': 50, 'dy': -20})
            assert st == 200 and m1['ok'] is True
            assert m1['moved'] == {'id': 'api', 'dx': 50.0, 'dy': -20.0}
            parsed_text = json.loads(m1['specText'])
            assert parsed_text['elements'][0]['x'] == 90 and parsed_text['elements'][0]['y'] == 40
            assert m1['node_map']['api']['x'] == 90.0 and m1['node_map']['api']['y'] == 40.0

            # 3. POST /api/move on relative item accumulates dx/dy cleanly
            st, m2 = self._http_post_json(f'{base}/api/move', {'id': 'rc', 'dx': 25, 'dy': 10})
            assert st == 200 and m2['ok'] is True
            rc_elem = m2['spec']['elements'][1]
            assert rc_elem['rightOf'] == 'api' and rc_elem['dx'] == 25 and rc_elem['dy'] == 10

            # 4. Unknown id -> 404; non-movable auto-fit frame / arrow -> 400; invalid dx -> 400
            st_nf, err_nf = self._http_post_json(f'{base}/api/move', {'id': 'does_not_exist', 'dx': 10, 'dy': 10})
            assert st_nf == 404 and err_nf['ok'] is False
            st_nm, err_nm = self._http_post_json(f'{base}/api/move', {'id': 'grp', 'dx': 10, 'dy': 10})
            assert st_nm == 400 and err_nm['ok'] is False
            st_ar, _ = self._http_post_json(f'{base}/api/move', {'id': 'e1', 'dx': 10, 'dy': 10})
            assert st_ar == 400
            st_nan, _ = self._http_post_json(f'{base}/api/move', {'id': 'api', 'dx': True, 'dy': 0})
            assert st_nan == 400

            # 5. CSRF / Host / Origin / Referer / Content-Type / Chunked 411 on POST /api/move and /api/save
            move_body = json.dumps({'id': 'api', 'dx': 5, 'dy': 0}).encode('utf-8')
            for endpoint, body_bytes in (('/api/move', move_body), ('/api/save', b'{}')):
                # Bad Host -> 403
                st, _, _ = self._raw_req(
                    p, 'POST', endpoint,
                    {'Host': 'evil.com:4321', 'Content-Type': 'application/json', 'Content-Length': str(len(body_bytes))},
                    body_bytes,
                )
                assert st == 403
                # Bad Origin -> 403
                for bad_orig in ('https://evil.example', 'null', 'http://localhost.evil.com:4321'):
                    st, _, _ = self._raw_req(
                        p, 'POST', endpoint,
                        {'Origin': bad_orig, 'Content-Type': 'application/json', 'Content-Length': str(len(body_bytes))},
                        body_bytes,
                    )
                    assert st == 403
                # Bad Referer -> 403
                st, _, _ = self._raw_req(
                    p, 'POST', endpoint,
                    {'Referer': 'https://evil.example/attack', 'Content-Type': 'application/json', 'Content-Length': str(len(body_bytes))},
                    body_bytes,
                )
                assert st == 403
                # Non-JSON Content-Type -> 415
                st, hdrs, _ = self._raw_req(
                    p, 'POST', endpoint,
                    {'Content-Type': 'text/plain', 'Content-Length': str(len(body_bytes))},
                    body_bytes,
                )
                assert st == 415 and hdrs.get('Connection', '').lower() == 'close'
                # Chunked without Content-Length -> 411
                st, hdrs, _ = self._raw_req(
                    p, 'POST', endpoint,
                    {'Content-Type': 'application/json', 'Transfer-Encoding': 'chunked'},
                    b'0\r\n\r\n',
                )
                assert st == 411 and hdrs.get('Connection', '').lower() == 'close'

            # 6. POST /api/save rejects path-probing specs and writes valid moved coords back to spec_path
            bad_save = json.dumps({'spec': {**init_spec, 'palette': '/etc/passwd'}}).encode('utf-8')
            st_bs, _, _ = self._raw_req(
                p, 'POST', '/api/save',
                {'Content-Type': 'application/json', 'Content-Length': str(len(bad_save))},
                bad_save,
            )
            assert st_bs == 400

            st, sv = self._http_post_json(f'{base}/api/save', {})
            assert st == 200 and sv['ok'] is True and sv['file'] == 'arch.json'
            saved = json.loads(spec_path.read_text(encoding='utf-8'))
            assert saved['elements'][0]['x'] == 90 and saved['elements'][0]['y'] == 40
            assert saved['elements'][1]['dx'] == 25 and saved['elements'][1]['dy'] == 10

            # 7. Palette CSS includes scoped [data-theme="dark"] rule for Split view
            st, s_pal = self._http_post_json(f'{base}/api/render', {'palette': 'ocean'})
            assert st == 200
            assert '[data-theme="light"]' in s_pal['paletteCss']
            assert '[data-theme="dark"]' in s_pal['paletteCss']

        # 8. In-memory dict Studio refuses /api/save cleanly (canSave=False)
        with ve_studio.StudioServer(init_spec, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv_mem:
            base_m = srv_mem.url.rstrip('/')
            st, st_m = self._http_get_json(f'{base_m}/api/state')
            assert st == 200 and st_m['canSave'] is False
            st_sv, err_sv = self._http_post_json(f'{base_m}/api/save', {})
            assert st_sv == 400 and err_sv['ok'] is False
