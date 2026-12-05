"""Track B audit regression tests:
  - Smart Importers (`scripts/ve_importers.py`): Mermaid spaceless edges & empty sequence Note,
    Docker Compose same-indent YAML lists & `${PORT:-8080}:80`, SQL DDL quoting/escaping/JSONB.
  - Live Preview Studio (`scripts/ve_studio.py`): `Loi(SystemExit)` worker/watcher resilience,
    CSRF/Host/Origin/path-probing hardening, lifecycle & keep-alive cleanup, relative palette, chunked 411.
  - Stdio MCP Server (`scripts/mcp_server.py`): `name` path traversal, `Loi` temp cleanup,
    `Content-Length: 0` / cap / truncation / `BrokenPipeError`, notification `initialize`.
  - Renderer (`scripts/ve_render.py`): `bctx` cleanup, `ve.LIBS` non-mutation, `--emit-spec - --json`,
    `--watch --dry-run`, `_prepare_spec` `OSError`, `--watch` CLI palette tracking, 2-tuple `_pages` PDF.
"""
from __future__ import annotations

import contextlib
import http.client
import io
import json
import pathlib
import socket
import sys
import tempfile
import threading
import time
import types

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import mcp_server  # noqa: E402
import ve  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_studio  # noqa: E402


def _assert_spec_valid(spec: dict) -> None:
    errs, _warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [], f'schema errors: {errs}'
    ctx = ve.RenderContext.from_spec(spec)
    sk, _raw, _hinh, _arrows, _goc = ve.dung(spec['elements'], ctx=ctx)
    assert len(sk) > 0


# ═══════════════════════════ 1. MERMAID IMPORTER FIXES ═══════════════════════════
class TestMermaidAuditFixes:
    def test_spaceless_edges_preserve_hyphenated_and_dotted_ids(self):
        mmd = """
        flowchart LR
            A-->B
            A---C
            api-gw-.->db
            A[Web]-->B[(DB)]
            svc.v1==>svc.v2
            api-order<-->my-xml
            A-->|ok|D
            D-.-E
            E--oF
            F--xG
            H:::my-cls-->I
        """
        spec = VI.import_mermaid(mmd)
        _assert_spec_valid(spec)

        node_ids = {e['id'] for e in spec['elements'] if e['t'] != 'arrow'}
        for expected in ('A', 'B', 'C', 'api-gw', 'db', 'svc.v1', 'svc.v2',
                         'api-order', 'my-xml', 'D', 'E', 'F', 'G', 'H', 'I'):
            assert expected in node_ids, f'missing node {expected} in {sorted(node_ids)}'
        assert not any(nid.endswith('-') for nid in node_ids)

        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        by_pair = {(a['from'], a['to']): a for a in arrows}
        assert ('A', 'B') in by_pair
        assert by_pair[('A', 'C')].get('head') == 'none'
        assert by_pair[('api-gw', 'db')].get('dashed') is True
        assert by_pair[('svc.v1', 'svc.v2')].get('weight') == 3
        assert by_pair[('api-order', 'my-xml')].get('both') is True
        assert by_pair[('A', 'D')].get('text') == 'ok'
        assert by_pair[('D', 'E')].get('dashed') is True and by_pair[('D', 'E')].get('head') == 'none'
        assert by_pair[('E', 'F')].get('head') == 'dot'
        assert by_pair[('F', 'G')].get('head') == 'bar'
        assert ('H', 'I') in by_pair

    def test_empty_sequence_note_is_skipped(self):
        mmd = """
        sequenceDiagram
            participant A as Client
            participant B as Server
            A->>B: ping
            Note over A:
            Note right of B:
            Note over A,B: Real note
            B-->>A: pong
        """
        spec = VI.import_mermaid(mmd)
        _assert_spec_valid(spec)
        seq = spec['elements'][0]
        notes = [m for m in seq['messages'] if 'note' in m]
        assert notes == [{'note': 'Real note', 'over': ['A', 'B']}]


# ═══════════════════════════ 2. DOCKER COMPOSE IMPORTER FIXES ═══════════════════════════
class TestComposeAuditFixes:
    def test_same_indent_yaml_lists_keep_subsequent_keys_and_services(self):
        yml = """
        services:
          web:
            image: nginx:alpine
            ports:
            - "80:80"
            depends_on:
            - api
            - db
            networks:
            - frontend
          api:
            image: python:3.12-slim
            ports:
            - published: 8000
              target: 8000
            depends_on:
            - db
            networks:
            - frontend
          db:
            image: postgres:16
            ports:
            - "5432:5432"
        """
        spec = VI.import_compose(yml)
        _assert_spec_valid(spec)

        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert {'web', 'api', 'db'}.issubset(by_id)
        assert [t['text'] for t in by_id['web']['tags']] == [':80']
        assert [t['text'] for t in by_id['api']['tags']] == [':8000']
        assert [t['text'] for t in by_id['db']['tags']] == [':5432']

        arrows = {(e['from'], e['to']) for e in spec['elements'] if e['t'] == 'arrow'}
        assert ('web', 'api') in arrows
        assert ('web', 'db') in arrows
        assert ('api', 'db') in arrows

        frames = [e for e in spec['elements'] if e['t'] == 'frame']
        assert any(set(f['contains']) == {'web', 'api'} for f in frames)

    def test_compose_env_substitutions_in_ports(self):
        ports = VI._extract_compose_ports([
            '${PORT:-8080}:80',
            '${ALT_PORT-9090}:90',
            '${HOST:-127.0.0.1}:${DB_PORT:-5432}:5432/tcp',
            '${UNSET_PORT}:3000',
            {'published': '${REDIS_PORT:-6379}', 'target': 6379},
        ])
        assert ports == [':8080', ':9090', ':5432', ':3000', ':6379']
        assert not any('}' in p or ':-' in p for p in ports)


# ═══════════════════════════ 3. SQL DDL IMPORTER FIXES ═══════════════════════════
class TestSqlAuditFixes:
    def test_unquote_sql_ident_preserves_dots_inside_quotes(self):
        assert VI._unquote_sql_ident('public."my.table"') == 'my.table'
        assert VI._unquote_sql_ident('`mydb`.`my.table`') == 'my.table'
        assert VI._unquote_sql_ident('[dbo].[my.table]') == 'my.table'
        assert VI._unquote_sql_ident('"my.schema"."my.table"') == 'my.table'
        assert VI._unquote_sql_ident('public.users') == 'users'

        sql = 'CREATE TABLE public."my.table" (id INT PRIMARY KEY, name TEXT);'
        spec = VI.import_sql(sql)
        _assert_spec_valid(spec)
        entities = [e for e in spec['elements'] if e['t'] == 'entity']
        assert len(entities) == 1
        assert entities[0]['name'] == 'my.table'

    def test_strip_sql_comments_backslash_escapes_and_jsonb_operators(self):
        sql = r"""
        CREATE TABLE events (
            id INT PRIMARY KEY,
            note TEXT DEFAULT 'it\'s -- not a comment' # mysql trailing comment
            ,
            escaped TEXT DEFAULT 'trailing \\' -- real sql comment
            ,
            payload JSONB CHECK (payload #> '{meta}' IS NOT NULL AND payload #>> '{meta,kind}' = 'click'),
            created_at TIMESTAMP NOT NULL
        );
        """
        cleaned = VI._strip_sql_comments(sql)
        assert "it\\'s -- not a comment" in cleaned
        assert 'mysql trailing comment' not in cleaned
        assert 'real sql comment' not in cleaned
        assert "#> '{meta}'" in cleaned
        assert "#>> '{meta,kind}'" in cleaned

        spec = VI.import_sql(sql)
        _assert_spec_valid(spec)
        ent = [e for e in spec['elements'] if e['t'] == 'entity'][0]
        fields_joined = '\n'.join(ent['fields'])
        for col in ('id:', 'note:', 'escaped:', 'payload:', 'created_at:'):
            assert col in fields_joined

    def test_quoted_columns_with_spaces_in_pk_fk_unique_and_alter(self):
        sql = """
        CREATE TABLE "customers" (
            "customer id" INT NOT NULL,
            "customer email" VARCHAR(120) NOT NULL,
            PRIMARY KEY ("customer id"),
            UNIQUE ("customer email")
        );

        CREATE TABLE "order lines" (
            "order id" INT NOT NULL,
            "line num" INT NOT NULL,
            "customer id" INT NOT NULL,
            PRIMARY KEY ("order id", "line num"),
            FOREIGN KEY ("customer id") REFERENCES "customers"("customer id")
        );

        CREATE TABLE "invoices" (
            "invoice id" INT PRIMARY KEY,
            "order id" INT NOT NULL
        );

        ALTER TABLE "invoices" ADD FOREIGN KEY ("order id") REFERENCES "order lines" ("order id");
        """
        spec = VI.import_sql(sql)
        _assert_spec_valid(spec)
        by_name = {e['name']: e for e in spec['elements'] if e['t'] == 'entity'}
        assert any('customer id: int' in f and 'PK' in f for f in by_name['customers']['fields'])
        assert any('customer email: varchar(120)' in f and 'UQ' in f for f in by_name['customers']['fields'])
        assert any('order id: int' in f and 'PK' in f for f in by_name['order lines']['fields'])
        assert any('line num: int' in f and 'PK' in f for f in by_name['order lines']['fields'])
        assert any('customer id: int' in f and 'FK' in f for f in by_name['order lines']['fields'])
        assert any('order id: int' in f and 'FK' in f for f in by_name['invoices']['fields'])

        arrows = {(a['from'], a['to']) for a in spec['elements'] if a['t'] == 'arrow'}
        assert (by_name['customers']['id'], by_name['order lines']['id']) in arrows
        assert (by_name['order lines']['id'], by_name['invoices']['id']) in arrows


# ═══════════════════════════ 4. LIVE STUDIO AUDIT FIXES ═══════════════════════════
class TestStudioAuditFixes:
    def _base_spec(self) -> dict:
        return {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'Nginx'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Postgres'},
                {'t': 'arrow', 'from': 'gw', 'to': 'db'},
            ],
        }

    def test_playwright_worker_survives_loi_and_recovers_from_crash(self, monkeypatch):
        events: list[str] = []

        class _FakeBctx:
            def close(self):
                events.append('bctx.close')

        class _FakeBrowser:
            def new_context(self, **_kw):
                events.append('new_context')
                return _FakeBctx()

            def close(self):
                events.append('browser.close')

        class _FakePwCm:
            def start(self):
                events.append('pw.start')
                return object()

            def stop(self):
                events.append('pw.stop')

        fake_sync_mod = types.ModuleType('playwright.sync_api')
        fake_sync_mod.sync_playwright = lambda: _FakePwCm()
        fake_pw_pkg = types.ModuleType('playwright')
        fake_pw_pkg.sync_api = fake_sync_mod
        monkeypatch.setitem(sys.modules, 'playwright', fake_pw_pkg)
        monkeypatch.setitem(sys.modules, 'playwright.sync_api', fake_sync_mod)

        fake_eng = types.SimpleNamespace(_ensure_bundle=lambda **_kw: None)
        monkeypatch.setattr(_vr, '_launch', lambda _p: _FakeBrowser())

        init_calls = [0]

        def _fake_init_pages(bctx, base, eng, loi, cot=666):
            init_calls[0] += 1
            if init_calls[0] == 1:
                raise RuntimeError('transient init boom')
            return ('exca_pg', 'preview_pg')

        monkeypatch.setattr(_vr, '_init_browser_pages', _fake_init_pages)

        render_calls = [0]

        def _fake_render_spec(spec_dict, out_dir, **kw):
            render_calls[0] += 1
            if render_calls[0] == 1:
                raise _vc.Loi('✗ simulated spec loi')
            if render_calls[0] == 2:
                raise RuntimeError('Target closed')
            return {
                'ok': True, 'width': 200.0, 'height': 100.0, 'smallestText': 16.0,
                'errors': [], 'warnings': [], 'svg': '<svg/>', 'outputs': {},
            }

        monkeypatch.setattr(_vr, 'render_spec', _fake_render_spec)

        ctrl = ve_studio.StudioController(
            self._base_spec(), dry_run=False, watch=False, engine_fn=lambda: fake_eng
        )
        try:
            # Initial render hit _fake_init_pages failure -> partial browser/bctx/pw cleaned up!
            s1 = ctrl.get_state()
            assert s1['ok'] is False and 'transient init boom' in s1['errors'][0]
            assert 'bctx.close' in events and 'browser.close' in events and 'pw.stop' in events
            assert ctrl._pw_thread is not None and ctrl._pw_thread.is_alive()

            # Render 2 hits Loi(SystemExit) -> caught cleanly, worker stays alive without deadlock!
            s2 = ctrl.render_now()
            assert s2['ok'] is False and 'simulated spec loi' in s2['errors'][0]
            assert ctrl._pw_thread.is_alive()

            # Render 3 hits Playwright crash -> tears down dead browser & recovers on next render!
            teardown_before = events.count('browser.close')
            s3 = ctrl.render_now()
            assert s3['ok'] is False and 'Target closed' in s3['errors'][0]
            assert events.count('browser.close') > teardown_before

            # Render 4 launches a fresh browser and succeeds!
            s4 = ctrl.render_now()
            assert s4['ok'] is True and s4['svg'] == '<svg/>'
        finally:
            ctrl.close()

    def test_broken_initial_file_and_watcher_loi_recovery(self, tmp_path):
        # 1. Broken initial JSON file starts cleanly with error banner and cleans temp dir
        bad_json = tmp_path / 'broken.json'
        bad_json.write_text('{not valid json', encoding='utf-8')
        json_ctrl = ve_studio.StudioController(bad_json, dry_run=True, watch=False)
        json_tmp = json_ctrl._out_dir
        try:
            jst = json_ctrl.get_state()
            assert jst['ok'] is False
            assert jst['errors'] and 'failed to load' in jst['errors'][0]
        finally:
            json_ctrl.close()
        assert not json_tmp.exists()

        # 2. Broken imported file raising Loi(SystemExit) on init & watcher reload
        mmd_path = tmp_path / 'broken.mmd'
        mmd_path.write_text('flowchart LR\n', encoding='utf-8')

        ctrl = ve_studio.StudioController(
            mmd_path, import_format='mermaid', dry_run=True, watch=True, poll_interval=0.05
        )
        tmp_dir_path = ctrl._out_dir
        try:
            st0 = ctrl.get_state()
            assert st0['ok'] is False
            assert st0['errors'] and 'failed to load' in st0['errors'][0]
            assert ctrl._watch_thread is not None and ctrl._watch_thread.is_alive()

            # Writing valid mermaid recovers via watcher
            time.sleep(0.05)
            mmd_path.write_text('flowchart LR\n  A[Nginx] --> B[(Postgres)]\n', encoding='utf-8')
            deadline = time.time() + 2.5
            while not ctrl.get_state()['ok'] and time.time() < deadline:
                time.sleep(0.03)
            assert ctrl.get_state()['ok'] is True

            # Breaking it again triggers Loi(SystemExit) inside watcher reload, watcher stays alive!
            v_ok = ctrl.get_state()['version']
            time.sleep(0.05)
            mmd_path.write_text('flowchart LR\n', encoding='utf-8')
            deadline = time.time() + 2.5
            while ctrl.get_state()['version'] == v_ok and time.time() < deadline:
                time.sleep(0.03)
            assert ctrl.get_state()['ok'] is False
            assert ctrl._watch_thread.is_alive()
        finally:
            ctrl.close()
        assert not tmp_dir_path.exists()

    def test_port_bind_failure_closes_controller(self, tmp_path):
        spec_path = tmp_path / 'demo.json'
        spec_path.write_text(json.dumps(self._base_spec()), encoding='utf-8')

        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(('127.0.0.1', 0))
        blocker.listen(1)
        busy_port = blocker.getsockname()[1]

        created: list[ve_studio.StudioController] = []
        orig_init = ve_studio.StudioController.__init__

        def _spy_init(self, *a, **kw):
            orig_init(self, *a, **kw)
            created.append(self)

        try:
            ve_studio.StudioController.__init__ = _spy_init  # type: ignore[method-assign]
            with pytest.raises(OSError):
                ve_studio.StudioServer(spec_path, host='127.0.0.1', port=busy_port, dry_run=True)
            assert len(created) == 1
            assert created[0].stopped.is_set()
            assert not created[0]._out_dir.exists()
        finally:
            ve_studio.StudioController.__init__ = orig_init  # type: ignore[method-assign]
            blocker.close()

    def test_http_security_host_origin_csrf_path_sandboxing_and_chunked(self, tmp_path):
        spec_dir = tmp_path / 'proj'
        spec_dir.mkdir()
        outside_pal = tmp_path / 'outside.json'
        outside_pal.write_text(json.dumps({'tokens': {'l4': ['#111111', '#EEEEEE']}}), encoding='utf-8')
        inside_pal = spec_dir / 'local-pal.json'
        inside_pal.write_text(json.dumps({'tokens': {'l4': ['#123456', '#ABCDEF']}}), encoding='utf-8')

        spec_path = spec_dir / 'app.json'
        spec_path.write_text(json.dumps(self._base_spec()), encoding='utf-8')

        def _raw_req(host: str, port: int, method: str, path: str, headers: dict, body: bytes = b''):
            conn = http.client.HTTPConnection(host, port, timeout=5)
            try:
                conn.putrequest(method, path, skip_host='Host' in headers)
                for k, v in headers.items():
                    conn.putheader(k, v)
                conn.endheaders(body)
                resp = conn.getresponse()
                data = resp.read()
                return resp.status, dict(resp.getheaders()), data
            finally:
                conn.close()

        with ve_studio.StudioServer(spec_path, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            p = srv.port
            ok_body = json.dumps({'style': 'clean'}).encode('utf-8')

            # 1. DNS rebinding / invalid Host blocked on GET and POST -> 403
            st, _, _ = _raw_req('127.0.0.1', p, 'GET', '/api/state', {'Host': 'evil.com:4321'})
            assert st == 403
            st, _, _ = _raw_req(
                '127.0.0.1', p, 'POST', '/api/render',
                {'Host': 'evil.com:4321', 'Content-Type': 'application/json', 'Content-Length': str(len(ok_body))},
                ok_body,
            )
            assert st == 403

            # 2. Cross-origin simple CSRF (text/plain) blocked -> 415
            st, hdrs, _ = _raw_req(
                '127.0.0.1', p, 'POST', '/api/render',
                {'Content-Type': 'text/plain', 'Content-Length': str(len(ok_body))},
                ok_body,
            )
            assert st == 415
            assert hdrs.get('Connection', '').lower() == 'close'

            # 3. Bad Origin (external or null) blocked -> 403
            for bad_origin in ('https://evil.example', 'null', 'http://localhost.evil.com:4321'):
                st, _, _ = _raw_req(
                    '127.0.0.1', p, 'POST', '/api/render',
                    {
                        'Origin': bad_origin,
                        'Content-Type': 'application/json',
                        'Content-Length': str(len(ok_body)),
                    },
                    ok_body,
                )
                assert st == 403, f'expected 403 for Origin={bad_origin}'

            # 4. Valid localhost Origin + JSON succeeds -> 200
            st, _, data = _raw_req(
                '127.0.0.1', p, 'POST', '/api/render',
                {
                    'Origin': f'http://localhost:{p}',
                    'Content-Type': 'application/json; charset=utf-8',
                    'Content-Length': str(len(ok_body)),
                },
                ok_body,
            )
            assert st == 200 and json.loads(data)['style'] == 'clean'

            # 5. Transfer-Encoding: chunked without Content-Length -> 411 + Connection: close
            st, hdrs, _ = _raw_req(
                '127.0.0.1', p, 'POST', '/api/render',
                {'Content-Type': 'application/json', 'Transfer-Encoding': 'chunked'},
                b'0\r\n\r\n',
            )
            assert st == 411
            assert hdrs.get('Connection', '').lower() == 'close'

            # 6. Path probing / escaping _base_dir rejected -> 400
            bad_payloads = [
                {'palette': str(outside_pal)},
                {'palette': '../outside.json'},
                {'spec': {**self._base_spec(), 'palette': str(outside_pal)}},
                {'spec': {**self._base_spec(), 'palette': '../outside.json'}},
                {'spec': {**self._base_spec(), 'source': '/etc/passwd'}},
                {'spec': {**self._base_spec(), 'source': '../outside.json'}},
                {'spec': {**self._base_spec(), 'extends': '/etc/passwd'}},
                {'spec': {**self._base_spec(), 'extends': '../outside.json'}},
            ]
            for bp in bad_payloads:
                raw_bp = json.dumps(bp).encode('utf-8')
                st, _, _ = _raw_req(
                    '127.0.0.1', p, 'POST', '/api/render',
                    {'Content-Type': 'application/json', 'Content-Length': str(len(raw_bp))},
                    raw_bp,
                )
                assert st == 400, f'expected 400 for payload {bp}'

            # 7. Relative palette strictly inside _base_dir is allowed -> 200
            good_pal_body = json.dumps({'palette': 'local-pal.json'}).encode('utf-8')
            st, _, data = _raw_req(
                '127.0.0.1', p, 'POST', '/api/render',
                {'Content-Type': 'application/json', 'Content-Length': str(len(good_pal_body))},
                good_pal_body,
            )
            assert st == 200
            snap = json.loads(data)
            assert snap['palette'] == 'local-pal'
            assert '#123456' in snap['paletteCss']

    def test_relative_spec_palette_resolved_from_base_dir(self, tmp_path):
        pal_path = tmp_path / 'brand-pal.json'
        pal_path.write_text(json.dumps({'tokens': {'l4': ['#224466', '#88AACC']}}), encoding='utf-8')
        spec = {**self._base_spec(), 'palette': 'brand-pal.json'}
        spec_path = tmp_path / 'diagram.json'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')

        ctrl = ve_studio.StudioController(spec_path, dry_run=True, watch=False)
        try:
            st = ctrl.get_state()
            assert st['ok'] is True
            assert st['palette'] == 'brand-pal'
            assert '#224466' in st['paletteCss']
        finally:
            ctrl.close()


# ═══════════════════════════ 5. MCP SERVER AUDIT FIXES ═══════════════════════════
class TestMcpServerAuditFixes:
    def _simple_spec(self) -> dict:
        return {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Hello'},
            ],
        }

    def test_render_diagram_rejects_path_traversal_names(self, tmp_path):
        srv = mcp_server.MCPServer()
        for bad_name in ('../../evil', '/tmp/pwn', 'sub/name', 'sub\\name', '..', '.hidden', 'a\x00b'):
            resp = srv.handle_message({
                'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                'params': {
                    'name': 'render_diagram',
                    'arguments': {'spec': self._simple_spec(), 'name': bad_name, 'out_dir': str(tmp_path), 'dry_run': True},
                },
            })
            assert resp['result']['isError'] is True, f'name={bad_name!r} should be rejected'
            data = resp['result']['structuredContent']
            assert data['ok'] is False and data['errors']

    def test_render_diagram_catches_loi_and_cleans_temp_dir(self, monkeypatch):
        created_dirs: list[pathlib.Path] = []
        orig_td = tempfile.TemporaryDirectory

        class _TrackedTD(orig_td):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                created_dirs.append(pathlib.Path(self.name))

        monkeypatch.setattr(tempfile, 'TemporaryDirectory', _TrackedTD)
        monkeypatch.setattr(_vr, 'render_spec', lambda *_a, **_kw: (_ for _ in ()).throw(_vc.Loi('✗ playwright missing')))

        srv = mcp_server.MCPServer()
        resp = srv.handle_message({
            'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
            'params': {
                'name': 'render_diagram',
                'arguments': {'spec': self._simple_spec(), 'name': 'ok_name'},
            },
        })
        assert resp['result']['isError'] is True
        payload = resp['result']['structuredContent']
        assert payload['ok'] is False
        assert 'playwright missing' in payload['errors'][0]
        assert len(created_dirs) == 1 and not created_dirs[0].exists()

    def test_stdio_content_length_zero_returns_parse_error_and_continues(self):
        ping = json.dumps({'jsonrpc': '2.0', 'id': 7, 'method': 'ping'}).encode('utf-8')
        raw_in = (
            b'Content-Length: 0\r\n\r\n'
            + f'Content-Length: {len(ping)}\r\n\r\n'.encode('ascii')
            + ping
        )
        out = io.BytesIO()
        rc = mcp_server.serve_stdio(io.BytesIO(raw_in), out)
        assert rc == 0

        # Decode both LSP frames
        buf = out.getvalue()
        pos, frames = 0, []
        while pos < len(buf):
            sep = buf.index(b'\r\n\r\n', pos)
            cl = int(buf[pos:sep].decode('ascii').split(':', 1)[1].strip())
            body = buf[sep + 4:sep + 4 + cl]
            frames.append(json.loads(body.decode('utf-8')))
            pos = sep + 4 + cl

        assert len(frames) == 2
        assert frames[0]['error']['code'] == -32700
        assert frames[1] == {'jsonrpc': '2.0', 'id': 7, 'result': {}}

    def test_stdio_oversized_content_length_rejected_without_allocation(self):
        huge = b'Content-Length: 99999999999\r\n\r\n'
        with pytest.raises(mcp_server.FrameTooLargeError):
            mcp_server.read_frame(io.BytesIO(huge))

        out = io.BytesIO()
        rc = mcp_server.serve_stdio(io.BytesIO(huge), out)
        assert rc == 0
        raw = out.getvalue()
        sep = raw.index(b'\r\n\r\n')
        resp = json.loads(raw[sep + 4:].decode('utf-8'))
        assert resp['error']['code'] == -32600

    def test_stdio_truncated_body_and_broken_pipe(self):
        trunc = b'Content-Length: 50\r\n\r\n{"jsonrpc":"2.0"'
        assert mcp_server.read_frame(io.BytesIO(trunc)) == (None, None)
        out = io.BytesIO()
        assert mcp_server.serve_stdio(io.BytesIO(trunc), out) == 0
        assert out.getvalue() == b''

        class _BrokenOut:
            def write(self, _b):
                raise BrokenPipeError('pipe closed')

            def flush(self):
                pass

        ping_line = b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
        assert mcp_server.serve_stdio(io.BytesIO(ping_line), _BrokenOut()) == 0

    def test_initialize_notification_returns_none(self):
        srv = mcp_server.MCPServer()
        resp = srv.handle_message({'jsonrpc': '2.0', 'method': 'initialize', 'params': {}})
        assert resp is None
        assert srv.initialized is True


# ═══════════════════════════ 6. VE_RENDER AUDIT FIXES ═══════════════════════════
class TestVeRenderAuditFixes:
    def _write_spec(self, path: pathlib.Path) -> pathlib.Path:
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Alpha'},
            ],
        }
        path.write_text(json.dumps(spec), encoding='utf-8')
        return path

    def test_chay_does_not_mutate_ve_libs(self, tmp_path):
        spec_file = self._write_spec(tmp_path / 's.json')
        lib_file = tmp_path / 'icons.excalidrawlib'
        lib_file.write_text(json.dumps({'type': 'excalidrawlib', 'version': 2, 'libraryItems': []}), encoding='utf-8')

        orig_libs = list(ve.LIBS)
        rc = ve.chay(*ve.doc_co([str(spec_file), '--lib', str(lib_file), '--dry-run']))
        assert rc == 0
        assert ve.LIBS == orig_libs

    def test_emit_spec_stdout_with_json_raises_clear_loi(self, tmp_path, capsys):
        mmd_file = tmp_path / 'flow.mmd'
        mmd_file.write_text('flowchart LR\n  A --> B\n', encoding='utf-8')

        with pytest.raises(ve.Loi) as exc_info:
            ve.chay(*ve.doc_co([str(mmd_file), '--from', 'mermaid', '--emit-spec', '-', '--json', '--dry-run']))
        assert '--emit-spec -' in str(exc_info.value)
        assert capsys.readouterr().out == ''

        with pytest.raises(ve.Loi):
            ve.chay(*ve.doc_co([str(mmd_file), '--from', 'mermaid', '--emit-spec', '-', '--json']))
        assert capsys.readouterr().out == ''

    def test_watch_dry_run_rejected_cleanly(self, tmp_path):
        spec_file = self._write_spec(tmp_path / 'w.json')
        with pytest.raises(ve.Loi) as exc_info:
            ve.chay(*ve.doc_co([str(spec_file), '--watch', '--dry-run']))
        assert '--watch' in str(exc_info.value)

    def test_prepare_spec_handles_transient_oserror(self, tmp_path):
        missing = tmp_path / 'transient-missing.json'
        job = _vr._prepare_spec(missing, {}, None, None, None, False)
        assert job['ok'] is False
        assert job['errors'] and 'failed to read' in job['errors'][0]

    def test_watch_deps_tracks_cli_palette_file(self, tmp_path):
        spec_file = self._write_spec(tmp_path / 's.json')
        pal_file = tmp_path / 'cli-pal.json'
        pal_file.write_text(json.dumps({'tokens': {'l4': ['#112233', '#DDEEFF']}}), encoding='utf-8')

        deps = _vr._watch_deps(spec_file, cli_palette=pal_file)
        assert pal_file.resolve() in deps
        assert spec_file.resolve() in deps

    def test_render_spec_pdf_with_two_tuple_pages_uses_exca_context(self, tmp_path, monkeypatch):
        pdf_calls: list[dict] = []

        class _FakePdfPage:
            def __init__(self):
                self.closed = False

            def set_content(self, html_str):
                assert 'data-theme="light"' in html_str

            def evaluate(self, _expr):
                return True

            def pdf(self, **kw):
                pdf_calls.append(kw)
                pathlib.Path(kw['path']).write_bytes(b'%PDF-1.4\n%fake\n')

            def close(self):
                self.closed = True

        fake_pdf_page = _FakePdfPage()
        fake_bctx = types.SimpleNamespace(new_page=lambda: fake_pdf_page)
        fake_exca_pg = types.SimpleNamespace(context=fake_bctx)
        fake_preview_pg = types.SimpleNamespace(context=fake_bctx)

        def _fake_ve(pg, base, ten, els, ra, strat, nguon, them_nhac, **kw):
            recs = kw.get('json_records')
            if recs is not None:
                recs.append({
                    'name': ten, 'ok': True, 'dryRun': False, 'elements': 1,
                    'width': 120.0, 'height': 50.0, 'scale': 1.0, 'smallestText': 16.0,
                    'errors': [], 'warnings': [], 'outputs': {},
                })
            return True, '<svg viewBox="0 0 120 50"></svg>', 120.0

        monkeypatch.setattr(_vr, 've', _fake_ve)
        pdf_out = tmp_path / 'diagram.pdf'
        rec = _vr.render_spec(
            {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Hi'}]},
            tmp_path,
            name='diagram',
            page=pdf_out,
            _pages=(fake_exca_pg, fake_preview_pg),
        )
        assert rec['ok'] is True
        assert len(pdf_calls) == 1
        assert pdf_calls[0]['path'] == str(pdf_out.resolve())
        assert fake_pdf_page.closed is True
        assert pdf_out.read_bytes().startswith(b'%PDF-')

    def test_browser_closed_when_new_context_raises(self, tmp_path, monkeypatch):
        closed: list[str] = []

        class _BoomBrowser:
            def new_context(self, **_kw):
                raise RuntimeError('context creation failed')

            def close(self):
                closed.append('browser.close')

        @contextlib.contextmanager
        def _fake_sync_pw():
            yield object()

        fake_sync_mod = types.ModuleType('playwright.sync_api')
        fake_sync_mod.sync_playwright = _fake_sync_pw
        fake_pw_pkg = types.ModuleType('playwright')
        fake_pw_pkg.sync_api = fake_sync_mod
        monkeypatch.setitem(sys.modules, 'playwright', fake_pw_pkg)
        monkeypatch.setitem(sys.modules, 'playwright.sync_api', fake_sync_mod)
        monkeypatch.setattr(_vr, '_launch', lambda _p: _BoomBrowser())

        fake_eng = types.SimpleNamespace(_ensure_bundle=lambda **_kw: None)
        spec_dict = {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Hi'}]}

        with pytest.raises(RuntimeError, match='context creation failed'):
            _vr.render_spec(spec_dict, tmp_path, name='x', engine_fn=lambda: fake_eng)
        assert closed == ['browser.close']

        spec_file = self._write_spec(tmp_path / 'c.json')
        with pytest.raises(RuntimeError, match='context creation failed'):
            _vr.chay({'--lib': []}, [str(spec_file)], engine_fn=lambda: fake_eng)
        assert closed == ['browser.close', 'browser.close']
