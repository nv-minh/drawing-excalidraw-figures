"""Comprehensive fast tests for Phase P6 Item #6:
  Live Preview Studio v3 — Full Bidirectional Canvas Editor (`scripts/ve_studio.py`)

Covers:
  1. Corner resize (`POST /api/move` with `w`, `h`, `dx`, `dy`) & updated `node_map`
  2. Enhanced `build_node_map()` exposing `sub`, `c`, `dashed`, `resizable`
  3. Floating Quick Inspector API (`POST /api/update_item`) + strict allowlist & security checks
  4. 1-Click Auto-Fix API (`POST /api/autofix`) + warning reduction & CSRF/extends guards
  5. Built-in Templates API (`GET /api/templates` & `?name=<slug>`) + path-traversal blocking
  6. Live Code Import API (`POST /api/import`) for Mermaid, SQL, K8s + caps & CSRF guards
  7. Studio v3 HTML UI tokens, SVG XSS sanitization invariants, and `node --check` JS syntax
"""
from __future__ import annotations

import http.client
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ve  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_studio  # noqa: E402


def _raw_req(port: int, method: str, path: str, headers: dict | None = None, body: bytes = b''):
    hdrs = dict(headers or {})
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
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


def _http_get_json(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode('utf-8'))


def _http_post_json(url: str, body: dict) -> tuple[int, dict]:
    data = json.dumps(body).encode('utf-8')
    req = urllib.request.Request(
        url, data=data, method='POST', headers={'Content-Type': 'application/json'}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode('utf-8'))


def _assert_csrf_hardened(port: int, endpoint: str, body_bytes: bytes) -> None:
    """Assert Host, Origin, Referer, Content-Type (415), and chunked (411) protections on a POST endpoint."""
    # Bad Host -> 403
    st, _, _ = _raw_req(
        port, 'POST', endpoint,
        {'Host': 'evil.com:4321', 'Content-Type': 'application/json', 'Content-Length': str(len(body_bytes))},
        body_bytes,
    )
    assert st == 403, f'{endpoint} did not reject bad Host'

    # Bad Origin -> 403
    for bad_orig in ('https://evil.example', 'null', 'http://localhost.evil.com:4321'):
        st, _, _ = _raw_req(
            port, 'POST', endpoint,
            {'Origin': bad_orig, 'Content-Type': 'application/json', 'Content-Length': str(len(body_bytes))},
            body_bytes,
        )
        assert st == 403, f'{endpoint} did not reject Origin={bad_orig}'

    # Bad Referer -> 403
    st, _, _ = _raw_req(
        port, 'POST', endpoint,
        {'Referer': 'https://evil.example/csrf', 'Content-Type': 'application/json', 'Content-Length': str(len(body_bytes))},
        body_bytes,
    )
    assert st == 403, f'{endpoint} did not reject bad Referer'

    # Non-JSON Content-Type -> 415
    st, hdrs, _ = _raw_req(
        port, 'POST', endpoint,
        {'Content-Type': 'text/plain', 'Content-Length': str(len(body_bytes))},
        body_bytes,
    )
    assert st == 415 and hdrs.get('Connection', '').lower() == 'close'

    # Chunked without Content-Length -> 411
    st, hdrs, _ = _raw_req(
        port, 'POST', endpoint,
        {'Content-Type': 'application/json', 'Transfer-Encoding': 'chunked'},
        b'0\r\n\r\n',
    )
    assert st == 411 and hdrs.get('Connection', '').lower() == 'close'


# ═══════════════════════════ 1. RESIZE & NODE MAP ═══════════════════════════
class TestStudioV3ResizeAndNodeMap:
    def test_build_node_map_exposes_inspector_properties(self):
        spec = {
            'elements': [
                {
                    't': 'box', 'id': 'api', 'x': 20, 'y': 40, 'w': 140, 'h': 64,
                    'text': 'API Gateway', 'sub': 'v3.2', 'color': 'l4', 'dashed': True,
                },
                {
                    't': 'node', 'preset': 'postgres', 'id': 'db', 'x': 240, 'y': 30,
                    'text': 'Orders DB', 'color': 'node',
                },
                {'t': 'frame', 'id': 'zone', 'title': 'VPC', 'contains': ['api', 'db']},
                {
                    't': 'group', 'dx': 420, 'prefix': 'g_',
                    'elements': [
                        {'t': 'box', 'id': 'w1', 'x': 0, 'y': 40, 'w': 110, 'h': 50, 'text': 'Worker', 'sub': 'async', 'color': 'warn'},
                    ],
                },
            ],
        }
        nmap = ve_studio.build_node_map(spec)
        assert nmap['api']['label'] == 'API Gateway'
        assert nmap['api']['sub'] == 'v3.2'
        assert nmap['api']['c'] == 'l4'
        assert nmap['api']['dashed'] is True
        assert nmap['api']['movable'] is True
        assert nmap['api']['resizable'] is True

        assert nmap['db']['c'] == 'node'
        assert nmap['db']['sub'] == ''
        assert nmap['db']['dashed'] is False
        assert nmap['db']['resizable'] is True

        assert nmap['zone']['movable'] is False
        assert nmap['zone']['resizable'] is False

        assert nmap['g_w1']['sub'] == 'async'
        assert nmap['g_w1']['c'] == 'warn'
        assert nmap['g_w1']['resizable'] is True

    def test_api_move_resize_updates_dimensions_and_node_map(self, tmp_path):
        spec_p = tmp_path / 'resize.json'
        init_spec = {
            'elements': [
                {'t': 'box', 'id': 'api', 'x': 60, 'y': 80, 'w': 140, 'h': 60, 'text': 'API'},
                {'t': 'box', 'id': 'db', 'x': 300, 'y': 80, 'w': 120, 'h': 60, 'text': 'DB'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
            ],
        }
        spec_p.write_text(json.dumps(init_spec, indent=2), encoding='utf-8')

        with ve_studio.StudioServer(spec_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')

            # SE corner resize: dx=0, dy=0, w=220, h=96
            st, r1 = _http_post_json(f'{base}/api/move', {'id': 'api', 'dx': 0, 'dy': 0, 'w': 220, 'h': 96})
            assert st == 200 and r1['ok'] is True
            assert r1['moved'] == {'id': 'api', 'dx': 0.0, 'dy': 0.0, 'w': 220.0, 'h': 96.0}
            parsed = json.loads(r1['specText'])
            assert (parsed['elements'][0]['x'], parsed['elements'][0]['y']) == (60, 80)
            assert (parsed['elements'][0]['w'], parsed['elements'][0]['h']) == (220, 96)
            assert r1['node_map']['api']['w'] == 220.0
            assert r1['node_map']['api']['h'] == 96.0

            # NW corner resize: shifts x/y by (-20, -16) while growing w/h by (+20, +16)
            st, r2 = _http_post_json(f'{base}/api/move', {'id': 'api', 'dx': -20, 'dy': -16, 'w': 240, 'h': 112})
            assert st == 200 and r2['ok'] is True
            parsed2 = json.loads(r2['specText'])
            assert (parsed2['elements'][0]['x'], parsed2['elements'][0]['y']) == (40, 64)
            assert (parsed2['elements'][0]['w'], parsed2['elements'][0]['h']) == (240, 112)
            assert r2['node_map']['api']['x'] == 40.0
            assert r2['node_map']['api']['w'] == 240.0

            # Reject non-finite / invalid w/h
            bad_nan = b'{"id": "api", "dx": 0, "dy": 0, "w": NaN}'
            st_nan, _, _ = _raw_req(
                srv.port, 'POST', '/api/move',
                {'Content-Type': 'application/json', 'Content-Length': str(len(bad_nan))},
                bad_nan,
            )
            assert st_nan == 400
            st_bool, _ = _http_post_json(f'{base}/api/move', {'id': 'api', 'dx': 0, 'dy': 0, 'w': True})
            assert st_bool == 400
            st_huge, _ = _http_post_json(f'{base}/api/move', {'id': 'api', 'dx': 0, 'dy': 0, 'w': 99999})
            assert st_huge == 400


# ═══════════════════════════ 2. FLOATING QUICK INSPECTOR (/api/update_item) ═══════════════════════════
class TestStudioV3UpdateItem:
    def test_update_item_live_properties_and_group_children(self, tmp_path):
        spec_p = tmp_path / 'inspect.json'
        init_spec = {
            'elements': [
                {'t': 'box', 'id': 'svc', 'x': 40, 'y': 60, 'w': 140, 'h': 60, 'text': 'Service'},
                {'t': 'entity', 'id': 'users', 'x': 260, 'y': 40, 'w': 160, 'name': 'users', 'fields': ['id: int PK']},
                {'t': 'frame', 'id': 'vpc', 'title': 'VPC', 'contains': ['svc']},
                {
                    't': 'group', 'dx': 500, 'prefix': 'v2_',
                    'elements': [
                        {'t': 'box', 'id': 'gw', 'x': 0, 'y': 40, 'w': 120, 'h': 56, 'text': 'GW'},
                    ],
                },
            ],
        }
        spec_p.write_text(json.dumps(init_spec, indent=2), encoding='utf-8')

        with ve_studio.StudioServer(spec_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')

            # 1. Update label, sub, color (semantic alias 'accent' -> 'l4'), dashed, icon, w, h
            st, u1 = _http_post_json(f'{base}/api/update_item', {
                'id': 'svc',
                'patch': {
                    'label': 'Order API',
                    'sub': 'gRPC · v2',
                    'c': 'accent',
                    'fill': 'soft',
                    'dashed': True,
                    'icon': 'go',
                    'w': 196,
                    'h': 76,
                },
            })
            assert st == 200 and u1['ok'] is True
            svc_spec = json.loads(u1['specText'])['elements'][0]
            assert svc_spec['text'] == 'Order API'
            assert svc_spec['sub'] == 'gRPC · v2'
            assert svc_spec['color'] == 'l4'
            assert svc_spec['fill'] == 'soft'
            assert svc_spec['dashed'] is True
            assert svc_spec['icon'] == 'go'
            assert svc_spec['w'] == 196 and svc_spec['h'] == 76

            nm_svc = u1['node_map']['svc']
            assert nm_svc['label'] == 'Order API'
            assert nm_svc['sub'] == 'gRPC · v2'
            assert nm_svc['c'] == 'l4'
            assert nm_svc['dashed'] is True
            assert nm_svc['w'] == 196.0 and nm_svc['h'] == 76.0

            errs, _ = VS.validate_spec(u1['spec'], ve, strict_keys=True)
            assert errs == []

            # 2. Clear dashed & sub, test 'sec' -> 'l3', and dimension clamping [20, 2400]
            st, u2 = _http_post_json(f'{base}/api/update_item', {
                'id': 'svc',
                'patch': {'c': 'sec', 'sub': '', 'dashed': False, 'w': 5, 'h': 9000, 't': 'ellipse'},
            })
            assert st == 200 and u2['ok'] is True
            svc2 = u2['spec']['elements'][0]
            assert svc2['color'] == 'l3'
            assert 'sub' not in svc2
            assert 'dashed' not in svc2
            assert svc2['w'] == 20 and svc2['h'] == 2400
            assert svc2['t'] == 'ellipse'
            errs2, _ = VS.validate_spec(u2['spec'], ve, strict_keys=True)
            assert errs2 == []

            # 3. Update prefixed group child (`v2_gw`) cleanly
            st, u_grp = _http_post_json(f'{base}/api/update_item', {
                'id': 'v2_gw',
                'patch': {'label': 'Edge GW', 'c': 'warn', 'dashed': True},
            })
            assert st == 200 and u_grp['ok'] is True
            assert u_grp['node_map']['v2_gw']['label'] == 'Edge GW'
            assert u_grp['node_map']['v2_gw']['c'] == 'warn'
            assert u_grp['node_map']['v2_gw']['dashed'] is True

            # 4. Update entity (`name`) & frame (`title`) labels via `label`
            st, u_ent = _http_post_json(f'{base}/api/update_item', {'id': 'users', 'patch': {'label': 'accounts'}})
            assert st == 200 and u_ent['spec']['elements'][1]['name'] == 'accounts'
            st, u_fr = _http_post_json(f'{base}/api/update_item', {'id': 'vpc', 'patch': {'label': 'Prod VPC'}})
            assert st == 200 and u_fr['spec']['elements'][2]['title'] == 'Prod VPC'

    def test_update_item_rejects_dangerous_keys_bad_values_unknown_id_and_csrf(self, tmp_path):
        spec_p = tmp_path / 'sec.json'
        spec_p.write_text(json.dumps({
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 60, 'text': 'A'},
                {'t': 'frame', 'id': 'f1', 'title': 'F', 'contains': ['a']},
            ],
        }), encoding='utf-8')

        with ve_studio.StudioServer(spec_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')

            # Disallowed / dangerous keys
            for bad_patch in (
                {'extends': '../secret.json'},
                {'source': '/etc/passwd'},
                {'palette': '/etc/passwd'},
                {'elements': []},
                {'dataURL': 'data:text/html,<script>alert(1)</script>'},
                {'id': 'hijacked'},
                {'unknown_key': 'x'},
            ):
                st, err = _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': bad_patch})
                assert st == 400 and err['ok'] is False, f'expected 400 for patch={bad_patch}'

            # Icon path traversal & unknown icons
            for bad_icon in ('../../etc/passwd', '/etc/passwd', '../secret', 'a/b', 'nonexistent_icon_xyz'):
                st, _ = _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': {'icon': bad_icon}})
                assert st == 400, f'expected 400 for icon={bad_icon}'

            # Invalid colors & fills
            for bad_c in ('#ff00ff', 'rainbow', 'javascript:alert(1)', 123):
                st, _ = _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': {'c': bad_c}})
                assert st == 400, f'expected 400 for color={bad_c}'
            st_bf, _ = _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': {'fill': '#123456'}})
            assert st_bf == 400

            # Non-finite, negative, zero, boolean, and string dims
            for raw_bad in (
                b'{"id": "a", "patch": {"w": NaN}}',
                b'{"id": "a", "patch": {"h": Infinity}}',
                b'{"id": "a", "patch": {"w": -Infinity}}',
                b'{"id": "a", "patch": {"w": -10}}',
                b'{"id": "a", "patch": {"h": 0}}',
                b'{"id": "a", "patch": {"w": true}}',
                b'{"id": "a", "patch": {"w": "120"}}',
            ):
                st, _, _ = _raw_req(
                    srv.port, 'POST', '/api/update_item',
                    {'Content-Type': 'application/json', 'Content-Length': str(len(raw_bad))},
                    raw_bad,
                )
                assert st == 400, f'expected 400 for {raw_bad!r}'

            # Invalid dashed / oversized strings / control chars / unsafe types
            assert _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': {'dashed': 'yes'}})[0] == 400
            assert _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': {'label': 'x' * 501}})[0] == 400
            assert _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': {'sub': 'y' * 241}})[0] == 400
            assert _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': {'label': 'bad\x00nul'}})[0] == 400
            assert _http_post_json(f'{base}/api/update_item', {'id': 'a', 'patch': {'t': 'image'}})[0] == 400
            assert _http_post_json(f'{base}/api/update_item', {'id': 'f1', 'patch': {'t': 'box'}})[0] == 400

            # Unknown ID -> 404
            st_404, err_404 = _http_post_json(f'{base}/api/update_item', {'id': 'no_such_id', 'patch': {'label': 'X'}})
            assert st_404 == 404 and err_404['ok'] is False

            # CSRF & transport protections
            valid_body = json.dumps({'id': 'a', 'patch': {'label': 'Safe'}}).encode('utf-8')
            _assert_csrf_hardened(srv.port, '/api/update_item', valid_body)


# ═══════════════════════════ 3. 1-CLICK AUTO-FIX (/api/autofix) ═══════════════════════════
class TestStudioV3Autofix:
    def test_autofix_repairs_tight_box_and_overlaps_and_enforces_csrf(self, tmp_path):
        spec_p = tmp_path / 'tight.json'
        linty_spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 60, 'h': 32, 'text': 'Very Long Gateway Service Name'},
                {'t': 'box', 'id': 'b', 'x': 50, 'y': 50, 'w': 120, 'h': 60, 'text': 'Worker'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'dispatch'},
            ],
        }
        spec_p.write_text(json.dumps(linty_spec, indent=2), encoding='utf-8')

        with ve_studio.StudioServer(spec_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')

            # CSRF protections first (before mutating spec)
            _assert_csrf_hardened(srv.port, '/api/autofix', b'{}')

            # Run autofix
            st, res = _http_post_json(f'{base}/api/autofix', {'aggressive': False})
            assert st == 200 and res['ok'] is True
            assert res['changed'] is True
            assert len(res['actions']) >= 2
            assert len(res['warningsBefore']) > len(res['warningsAfter'])
            assert isinstance(res['specText'], str) and '"elements"' in res['specText']
            assert isinstance(res['state'], dict) and res['state']['ok'] is True

            # Verify fixed box 'a' was widened and spec validates
            fixed_a = json.loads(res['specText'])['elements'][0]
            assert fixed_a['w'] > 60
            assert res['state']['node_map']['a']['w'] > 60

            # Running autofix a second time on already-clean spec is a clean no-op
            st2, res2 = _http_post_json(f'{base}/api/autofix', {})
            assert st2 == 200 and res2['ok'] is True
            assert res2['changed'] is False
            assert res2['actions'] == []

            # Bad argument types rejected
            st_bad, _ = _http_post_json(f'{base}/api/autofix', {'aggressive': 'true'})
            assert st_bad == 400

    def test_autofix_blocks_escaping_extends_and_handles_broken_spec(self, tmp_path):
        outside = tmp_path / 'outside'
        work = tmp_path / 'work'
        outside.mkdir()
        work.mkdir()
        (outside / 'secret.json').write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'sec', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'SECRET'}],
        }), encoding='utf-8')

        bad_ext = work / 'escape.json'
        bad_ext.write_text(json.dumps({
            'extends': '../outside/secret.json',
            'elements': [{'t': 'box', 'id': 'c', 'x': 10, 'y': 10, 'w': 40, 'h': 30, 'text': 'Too Long Text Here'}],
        }), encoding='utf-8')

        with ve_studio.StudioServer(bad_ext, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            st, err = _http_post_json(f'{srv.url.rstrip("/")}/api/autofix', {})
            assert st == 400 and err['ok'] is False

        broken = work / 'broken.json'
        broken.write_text(json.dumps({
            'elements': [{'t': 'arrow', 'from': 'missing1', 'to': 'missing2'}],
        }), encoding='utf-8')
        with ve_studio.StudioServer(broken, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv_b:
            st_b, err_b = _http_post_json(f'{srv_b.url.rstrip("/")}/api/autofix', {})
            assert st_b == 400 and err_b['ok'] is False


# ═══════════════════════════ 4. BUILT-IN TEMPLATES (/api/templates) ═══════════════════════════
class TestStudioV3Templates:
    def test_templates_list_fetch_standalone_and_traversal_blocking(self, tmp_path):
        spec_p = tmp_path / 'init.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'x', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'X'}],
        }), encoding='utf-8')

        with ve_studio.StudioServer(spec_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')

            # 1. List all 45 built-in templates
            st, data = _http_get_json(f'{base}/api/templates')
            assert st == 200 and data['ok'] is True
            assert data['count'] == 45
            assert len(data['templates']) == 45
            slugs = {t['slug'] for t in data['templates']}
            assert '01-request-flow' in slugs
            assert '34-clean-slide-blueprint' in slugs
            assert '44-dag-progressive-cloud-story' in slugs
            sample = next(t for t in data['templates'] if t['slug'] == '01-request-flow')
            assert sample['title'] and sample['strategy'] == 'architecture' and sample['elementCount'] > 0

            # 2. Fetch one allowlisted template by slug
            st, tpl = _http_get_json(f'{base}/api/templates?name=01-request-flow')
            assert st == 200 and tpl['ok'] is True
            assert tpl['slug'] == '01-request-flow'
            parsed = json.loads(tpl['specText'])
            assert parsed == tpl['spec']
            assert isinstance(parsed['elements'], list) and len(parsed['elements']) > 0

            # 3. Standalone loading resolves 17b-progressive-2's `extends` cleanly inside examples/
            st, tpl17 = _http_get_json(f'{base}/api/templates?name=17b-progressive-2&standalone=1')
            assert st == 200 and tpl17['ok'] is True
            assert 'extends' not in tpl17['spec']
            st_r, snap_r = _http_post_json(f'{base}/api/render', {'spec': tpl17['spec']})
            assert st_r == 200 and snap_r['ok'] is True

            # 4. Path traversal & arbitrary file reads rejected with 400
            for bad_name in (
                '../../etc/passwd',
                '../README',
                '/etc/passwd',
                '..%2F..%2Fetc%2Fpasswd',
                '01-request-flow/../../secret',
                '',
            ):
                st_bad, err_bad = _http_get_json(f'{base}/api/templates?name={bad_name}')
                assert st_bad in (400, 404) and err_bad['ok'] is False, f'expected 400/404 for {bad_name}'
                if '..' in bad_name or '/' in bad_name or '%2F' in bad_name:
                    assert st_bad == 400

            # 5. Unknown slug -> 404
            st_nf, _ = _http_get_json(f'{base}/api/templates?name=99-does-not-exist')
            assert st_nf == 404

            # 6. Bad Host blocked -> 403
            st_h, _, _ = _raw_req(srv.port, 'GET', '/api/templates', {'Host': 'evil.com:4321'})
            assert st_h == 403


# ═══════════════════════════ 5. LIVE CODE IMPORT (/api/import) ═══════════════════════════
class TestStudioV3Import:
    def test_import_mermaid_sql_k8s_and_rejects_bad_oversized_and_csrf(self, tmp_path):
        spec_p = tmp_path / 'base.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}],
        }), encoding='utf-8')

        with ve_studio.StudioServer(spec_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')

            # 1. Mermaid flowchart (auto-detect + explicit)
            mmd = 'flowchart LR\n  Web[Browser] --> GW[API Gateway]\n  GW --> DB[(Postgres)]\n'
            st, r_mmd = _http_post_json(f'{base}/api/import', {'format': 'auto', 'source': mmd, 'title': 'Web Flow'})
            assert st == 200 and r_mmd['ok'] is True
            assert r_mmd['detectedFormat'] == 'mermaid'
            assert r_mmd['state']['ok'] is True
            assert len(r_mmd['state']['node_map']) >= 3
            mmd_spec = json.loads(r_mmd['specText'])
            assert mmd_spec.get('title') == 'Web Flow'

            # 2. SQL DDL
            sql = (
                'CREATE TABLE users (id INT PRIMARY KEY, email VARCHAR(120) UNIQUE);\n'
                'CREATE TABLE orders (id INT PRIMARY KEY, user_id INT REFERENCES users(id));\n'
            )
            st, r_sql = _http_post_json(f'{base}/api/import', {'format': 'sql', 'source': sql})
            assert st == 200 and r_sql['ok'] is True
            assert r_sql['detectedFormat'] == 'sql'
            assert r_sql['state']['ok'] is True
            sql_spec = json.loads(r_sql['specText'])
            assert any(e.get('t') == 'entity' and e.get('name') == 'users' for e in sql_spec['elements'])

            # 3. Kubernetes YAML
            k8s = (
                'apiVersion: apps/v1\n'
                'kind: Deployment\n'
                'metadata:\n'
                '  name: checkout-api\n'
                '  namespace: prod\n'
                'spec:\n'
                '  replicas: 3\n'
                '---\n'
                'apiVersion: v1\n'
                'kind: Service\n'
                'metadata:\n'
                '  name: checkout-svc\n'
                '  namespace: prod\n'
                'spec:\n'
                '  selector:\n'
                '    app: checkout-api\n'
            )
            st, r_k8s = _http_post_json(f'{base}/api/import', {'format': 'k8s', 'source': k8s})
            assert st == 200 and r_k8s['ok'] is True
            assert r_k8s['detectedFormat'] == 'k8s'
            assert r_k8s['state']['ok'] is True
            assert len(r_k8s['state']['node_map']) >= 2

            # 4. Empty / unknown format / malformed input -> 400
            assert _http_post_json(f'{base}/api/import', {'format': 'mermaid', 'source': '   '})[0] == 400
            assert _http_post_json(f'{base}/api/import', {'format': 'unknown_fmt', 'source': mmd})[0] == 400
            assert _http_post_json(f'{base}/api/import', {'format': 'sql', 'source': 'SELECT 1;'})[0] == 400
            assert _http_post_json(f'{base}/api/import', {'format': 'k8s', 'source': 'hello: world'})[0] == 400
            assert _http_post_json(f'{base}/api/import', {'format': 'auto', 'source': 'just plain prose'})[0] == 400

            # 5. Oversized source (> 2 MiB) -> 413
            big_src = 'A' * (2 * 1024 * 1024 + 64)
            st_big, err_big = _http_post_json(f'{base}/api/import', {'format': 'mermaid', 'source': big_src})
            assert st_big == 413 and err_big['ok'] is False

            # 6. CSRF & transport protections
            imp_body = json.dumps({'format': 'mermaid', 'source': mmd}).encode('utf-8')
            _assert_csrf_hardened(srv.port, '/api/import', imp_body)


# ═══════════════════════════ 6. STUDIO V3 HTML & JS SYNTAX ═══════════════════════════
class TestStudioV3HtmlAndJs:
    def test_studio_v3_html_contains_all_ui_features_and_passes_node_check(self):
        html = ve_studio.render_studio_html('StudioV3Check')

        # 1. Corner Resize Handles JS & CSS
        for token in (
            've-resize-handle', 'renderResizeHandles', 've-resize-ghost',
            "key: 'nw'", "key: 'ne'", "key: 'sw'", "key: 'se'", 'data-handle',
        ):
            assert token in html, f'missing resize handle token: {token}'

        # 2. Floating Quick Inspector UI & swatches
        for token in (
            'quick-inspector', 'insp-id', 'insp-kind', 'insp-label', 'insp-sub',
            'insp-w', 'insp-h', 'insp-dashed', 'insp-colors', '/api/update_item',
            'data-color="node"', 'data-color="accent"', 'data-color="warn"',
            'data-color="err"', 'data-color="sec"', 'data-color="muted"', 'data-color="ink"',
        ):
            assert token in html, f'missing inspector token: {token}'

        # 3. 1-Click Auto-Fix button, warning badge & toast
        for token in ('btn-autofix', 'autofix-badge', '/api/autofix', 'studio-toast', 'toast-undo', 'runAutofix'):
            assert token in html, f'missing autofix UI token: {token}'

        # 4. New from Template / Code Import modal
        for token in (
            'btn-new-import', 'new-import-modal', 'tab-templates', 'tab-import',
            'tpl-search', 'tpl-grid', 'imp-format', 'imp-source', 'btn-run-import',
            '/api/templates', '/api/import', 'terraform', 'openapi', 'prisma',
        ):
            assert token in html, f'missing template/import modal token: {token}'

        # 5. Security invariants preserved (DOMParser SVG sanitization, no raw SVG innerHTML)
        scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', html, re.S)
        assert len(scripts) == 1
        js = scripts[0]
        assert 'parseSafeSvg(' in js
        assert 'prefixSvgIds(' in js
        assert 'DOMParser().parseFromString' in js
        assert 'host.innerHTML =' not in js
        assert 'hostDark.innerHTML =' not in js

        # 6. Embedded JS parses cleanly under `node --check`
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
            f.write(js)
            p = pathlib.Path(f.name)
        try:
            r = subprocess.run(['node', '--check', str(p)], capture_output=True, text=True)
            assert r.returncode == 0, f'Studio v3 JS syntax error: {r.stderr}'
        finally:
            p.unlink(missing_ok=True)
