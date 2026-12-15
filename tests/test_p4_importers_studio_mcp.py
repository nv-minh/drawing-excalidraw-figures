"""Comprehensive fast tests for Phase P4b:
  - Smart Importers (`scripts/ve_importers.py`: Mermaid flowchart & sequence, Docker Compose, SQL DDL)
  - CLI `--from`, `--emit-spec`, `--port`
  - Live Preview Studio (`scripts/ve_studio.py`: HTTP endpoints, POST /api/render, SSE /events, watcher, shutdown)
  - Stdio JSON-RPC 2.0 MCP Server (`scripts/mcp_server.py`: in-process + subprocess NDJSON & Content-Length framing)
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import mcp_server  # noqa: E402
import ve  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_studio  # noqa: E402


def _assert_spec_compiles(spec: dict) -> tuple[list, list]:
    """Assert generated spec passes strict schema validation and full pure-Python compilation."""
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [], f'schema errors: {errs}'
    ctx = ve.RenderContext.from_spec(spec)
    sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
    assert len(sk) > 0
    return sk, warns


# ═══════════════════════════ 1. MERMAID IMPORTER TESTS ═══════════════════════════
class TestMermaidImporter:
    def test_flowchart_shapes_presets_subgraphs_chains_and_edges(self):
        mmd = """
        %% Comment line
        flowchart LR
            U([Web Browser]) --> GW[API Gateway]
            subgraph cloud [Cloud Platform]
                subgraph app [App Tier]
                    GW -->|REST| API[FastAPI Service]
                    API -- lookup --> R[(Redis Cache)]
                    API -. async .-> Q[[RabbitMQ Queue]]
                end
                API ==> PG[(Postgres DB)]
            end
            API --> D{Valid?}
            D -->|yes| OK((Done))
            D -->|no| ERR[/Error Log/]
            H{{Config}} --- API
            API <--> EXT[Stripe]
            Q --> W1[Worker] --> W2[Audit]
        """
        spec = VI.import_mermaid(mmd, title='Microservices')
        assert spec['layout'] == 'dag-lr'
        assert spec['title'] == 'Microservices'
        _assert_spec_compiles(spec)

        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert by_id['U']['t'] == 'node' and by_id['U']['preset'] == 'browser'
        assert by_id['GW']['t'] == 'node' and by_id['GW']['preset'] == 'apigateway'
        assert by_id['API']['t'] == 'node' and by_id['API']['preset'] == 'fastapi'
        assert by_id['R']['t'] == 'node' and by_id['R']['preset'] == 'redis'
        assert by_id['PG']['t'] == 'node' and by_id['PG']['preset'] == 'postgres'
        assert by_id['Q']['t'] == 'node' and by_id['Q']['preset'] == 'rabbitmq'
        assert by_id['EXT']['t'] == 'node' and by_id['EXT']['preset'] == 'stripe'
        # Diamond stays diamond; circle stays ellipse; parallelogram stays box
        assert by_id['D']['t'] == 'diamond'
        assert by_id['OK']['t'] == 'ellipse'
        assert by_id['ERR']['t'] == 'box'

        # Nested subgraphs -> frames with contains
        frames = [e for e in spec['elements'] if e['t'] == 'frame']
        assert len(frames) == 2
        titles = {f['title']: f for f in frames}
        assert 'Cloud Platform' in titles and 'App Tier' in titles
        # GW was declared outside subgraph, so it must NOT be pulled into App Tier
        assert 'GW' not in titles['App Tier']['contains']
        assert 'API' in titles['App Tier']['contains']
        # Outer subgraph wraps inner subgraph
        assert titles['App Tier']['id'] in titles['Cloud Platform']['contains']

        # Edge styles and chained edges
        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        by_pair = {(a['from'], a['to']): a for a in arrows}
        assert by_pair[('GW', 'API')]['text'] == 'REST'
        assert by_pair[('API', 'R')]['text'] == 'lookup'
        assert by_pair[('API', 'Q')].get('dashed') is True and by_pair[('API', 'Q')]['text'] == 'async'
        assert by_pair[('API', 'PG')].get('weight') == 3
        assert by_pair[('H', 'API')].get('head') == 'none'
        assert by_pair[('API', 'EXT')].get('both') is True
        assert ('Q', 'W1') in by_pair and ('W1', 'W2') in by_pair

    def test_flowchart_directions_and_fallback_db_and_cycles(self):
        mmd = """
        graph TD
            A["Step 1<br/>Init"] --> B{Retry?}
            B -->|Yes| A
            B -->|No| S[(Custom Store)]
        """
        spec = VI.import_mermaid(mmd)
        assert spec['layout'] == 'dag-tb'
        _assert_spec_compiles(spec)
        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert by_id['A']['t'] == 'box' and '\n' in by_id['A']['text']
        assert by_id['B']['t'] == 'diamond'
        assert by_id['S']['t'] == 'db' and by_id['S']['kind'] == 'sql'

    def test_flowchart_quoted_labels_and_ampersand_fanout(self):
        mmd = """
        flowchart BT
            A["Alpha (v1)"] & B["Beta"] == sync ==> C["Gamma"]
        """
        spec = VI.import_mermaid(mmd)
        assert spec['layout'] == 'dag-tb'
        _assert_spec_compiles(spec)
        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        assert len(arrows) == 2
        assert all(a.get('weight') == 3 and a.get('text') == 'sync' for a in arrows)

    def test_sequence_diagram_full_syntax(self):
        mmd = """
        sequenceDiagram
            actor U as End User
            participant api-gw as API Gateway
            participant order-svc as Order Service
            participant DB as PostgreSQL
            U->>+api-gw: POST /orders
            api-gw->>+order-svc: CreateOrder
            activate DB
            order-svc->>DB: INSERT INTO orders
            loop Retry up to 3x
                order-svc->order-svc: Validate
            end
            alt Success
                DB-->>order-svc: OK
                deactivate DB
                order-svc-->>-api-gw: 201 Created
                api-gw-->>-U: Order confirmed
            else Timeout
                Note over order-svc,DB: Compensate failure
                Note right of U: Show toast
                order-svc-xU: Dropped
            end
            opt Notify
                par Email & SMS
                    order-svc--)U: Send email
                and
                    order-svc--)U: Send SMS
                end
            end
        """
        spec = VI.import_mermaid(mmd, title='Checkout Flow')
        assert spec['strategy'] == 'interaction'
        assert spec['title'] == 'Checkout Flow'
        _assert_spec_compiles(spec)

        seq = spec['elements'][0]
        assert seq['t'] == 'sequence'
        actor_ids = [a['id'] for a in seq['actors']]
        assert actor_ids == ['U', 'api-gw', 'order-svc', 'DB']
        # Verify no phantom actors from `-->>` parsing!
        assert not any(aid.endswith('-') for aid in actor_ids)
        by_aid = {a['id']: a for a in seq['actors']}
        assert by_aid['U']['preset'] == 'user'
        assert by_aid['api-gw']['preset'] == 'apigateway'
        assert by_aid['DB']['preset'] == 'postgres'

        msgs = seq['messages']
        assert any(m.get('from') == 'U' and m.get('to') == 'api-gw' and m.get('activate') is True for m in msgs)
        assert any(m.get('from') == 'order-svc' and m.get('to') == 'api-gw'
                   and m.get('dashed') is True and m.get('deactivate') is True for m in msgs)
        assert any(m == {'activate': 'DB'} for m in msgs)
        assert any(m == {'deactivate': 'DB'} for m in msgs)
        assert any('alt' in m for m in msgs) and any('else' in m for m in msgs)
        assert any('loop' in m for m in msgs) and any('opt' in m for m in msgs) and any('par' in m for m in msgs)
        assert any(m.get('lost') is True for m in msgs)
        assert any(m.get('note') == 'Compensate failure' and m.get('over') == ['order-svc', 'DB'] for m in msgs)


# ═══════════════════════════ 2. DOCKER COMPOSE IMPORTER TESTS ═══════════════════════════
class TestComposeImporter:
    def test_compose_services_presets_ports_depends_and_networks(self):
        yml = """
        # Production stack
        version: "3.9"
        name: shop-stack
        services:
          gateway:
            image: nginx:1.27-alpine # edge proxy
            ports:
              - "8080:80"
              - "8443:443/tcp"
            depends_on: [backend]
            networks: [edge]
          backend:
            image: python:3.12-slim
            ports: ["8000:8000"]
            depends_on:
              db:
                condition: service_healthy
              cache:
                condition: service_started
              broker:
                condition: service_started
            networks:
              edge:
              internal:
          db:
            image: bitnami/postgresql:16
            ports:
              - "127.0.0.1:5432:5432"
            networks: [internal]
          cache:
            image: redis:7-alpine
            ports:
              - published: 6379
                target: 6379
            networks: [internal]
          broker:
            image: rabbitmq:3-management
            networks: [internal]
          search:
            image: docker.elastic.co/elasticsearch/elasticsearch:8.11.0
            networks: [internal]
          metrics:
            image: prom/prometheus:latest
          dash:
            image: grafana/grafana:10
            depends_on: [metrics]
          storage:
            image: minio/minio:latest
          docdb:
            image: mongo:7
          stream:
            image: confluentinc/cp-kafka:7.6.0
        networks:
          edge:
          internal:
        """
        spec = VI.import_compose(yml)
        assert spec['layout'] == 'dag-lr'
        assert spec['title'] == 'shop-stack'
        _assert_spec_compiles(spec)

        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert by_id['gateway']['preset'] == 'nginx'
        assert by_id['backend']['preset'] == 'python'
        assert by_id['db']['preset'] == 'postgres'
        assert by_id['cache']['preset'] == 'redis'
        assert by_id['broker']['preset'] == 'rabbitmq'
        assert by_id['search']['preset'] == 'elasticsearch'
        assert by_id['metrics']['preset'] == 'prometheus'
        assert by_id['dash']['preset'] == 'grafana'
        assert by_id['storage']['preset'] == 'minio'
        assert by_id['docdb']['preset'] == 'mongodb'
        assert by_id['stream']['preset'] == 'kafka'

        # Port tags extracted cleanly
        assert [t['text'] for t in by_id['gateway']['tags']] == [':8080', ':8443']
        assert [t['text'] for t in by_id['backend']['tags']] == [':8000']
        assert by_id['backend']['tags'][0]['pos'] == 'br'
        assert [t['text'] for t in by_id['db']['tags']] == [':5432']
        assert [t['text'] for t in by_id['cache']['tags']] == [':6379']

        # depends_on arrows wired
        pairs = {(e['from'], e['to']) for e in spec['elements'] if e['t'] == 'arrow'}
        assert ('gateway', 'backend') in pairs
        assert ('backend', 'db') in pairs
        assert ('backend', 'cache') in pairs
        assert ('backend', 'broker') in pairs
        assert ('dash', 'metrics') in pairs

        # Multi-service networks grouped into frames
        frames = [e for e in spec['elements'] if e['t'] == 'frame']
        assert len(frames) == 2
        net_contains = {f['id']: set(f['contains']) for f in frames}
        assert net_contains['net_edge'] == {'gateway', 'backend'}
        assert net_contains['net_internal'] == {'backend', 'db', 'cache', 'broker', 'search'}


# ═══════════════════════════ 3. SQL DDL IMPORTER TESTS ═══════════════════════════
class TestSqlImporter:
    def test_postgres_mysql_sqlite_ddl_with_comments_pk_fk_alter(self):
        sql = """
        -- User accounts table
        CREATE TABLE IF NOT EXISTS public."users" (
            id BIGSERIAL PRIMARY KEY,
            email CHARACTER VARYING(255) NOT NULL UNIQUE,
            /* multi-line
               block comment */
            bio TEXT DEFAULT '-- not a comment',
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        );

        CREATE TABLE `orders` (
            `id` BIGINT AUTO_INCREMENT PRIMARY KEY,
            `user_id` BIGINT NOT NULL,
            `total` DECIMAL(10, 2) NOT NULL,
            `status` ENUM('new', 'paid', 'shipped') NOT NULL,
            CONSTRAINT fk_orders_user FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
        ) ENGINE=InnoDB;

        CREATE TABLE [order_items] (
            order_id INTEGER NOT NULL REFERENCES orders(id),
            product_id INTEGER NOT NULL,
            qty INTEGER NOT NULL,
            PRIMARY KEY (order_id, product_id)
        );

        CREATE TABLE profiles (
            id INTEGER PRIMARY KEY,
            user_id BIGINT UNIQUE
        );

        ALTER TABLE profiles ADD CONSTRAINT fk_prof_user FOREIGN KEY (user_id) REFERENCES users (id);
        """
        spec = VI.import_sql(sql, title='Commerce ERD')
        assert spec['layout'] == 'dag-lr'
        assert spec['strategy'] == 'data-model'
        assert spec['title'] == 'Commerce ERD'
        _assert_spec_compiles(spec)

        entities = {e['id']: e for e in spec['elements'] if e['t'] == 'entity'}
        assert set(entities.keys()) == {'users', 'orders', 'order_items', 'profiles'}
        assert any('id: bigserial' in f and 'PK' in f for f in entities['users']['fields'])
        assert any('email: varchar(255)' in f and 'UQ' in f for f in entities['users']['fields'])
        assert any('created_at: timestamptz' in f for f in entities['users']['fields'])
        assert any('user_id: bigint' in f and 'FK' in f for f in entities['orders']['fields'])
        assert any('order_id: int' in f and 'PK' in f and 'FK' in f for f in entities['order_items']['fields'])
        assert any('user_id: bigint' in f and 'FK' in f and 'UQ' in f for f in entities['profiles']['fields'])

        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        by_pair = {(a['from'], a['to']): a for a in arrows}
        assert ('users', 'orders') in by_pair
        assert by_pair[('users', 'orders')]['tail'] == 'one'
        assert by_pair[('users', 'orders')]['head'] == 'many'
        assert ('orders', 'order_items') in by_pair
        assert ('users', 'profiles') in by_pair
        assert by_pair[('users', 'profiles')]['head'] == 'one'

    def test_auto_detection_from_extension_and_content(self):
        assert VI.detect_format('flowchart LR\n A --> B') == 'mermaid'
        assert VI.detect_format('sequenceDiagram\n A->>B: hi') == 'mermaid'
        assert VI.detect_format('services:\n  api:\n    image: python:3.12') == 'compose'
        assert VI.detect_format('CREATE TABLE t (id INT PRIMARY KEY);') == 'sql'
        assert VI.detect_format('A --> B', filename='arch.mmd') == 'mermaid'
        assert VI.detect_format('CREATE TABLE t (id INT);', filename='schema.sql') == 'sql'
        assert VI.detect_format('services:\n  a:\n    image: nginx', filename='docker-compose.yml') == 'compose'


# ═══════════════════════════ 4. CLI --from & --emit-spec TESTS ═══════════════════════════
class TestCliImportAndFlags:
    def test_cli_from_dry_run_and_emit_spec_file_and_stdout(self, tmp_path):
        mmd_file = tmp_path / 'flow.mmd'
        mmd_file.write_text('flowchart LR\n  U([Browser]) --> API[FastAPI] --> DB[(Postgres)]\n', encoding='utf-8')
        comp_file = tmp_path / 'docker-compose.yml'
        comp_file.write_text(
            'services:\n  web:\n    image: nginx:alpine\n    ports: ["80:80"]\n    depends_on: [db]\n'
            '  db:\n    image: postgres:16\n',
            encoding='utf-8',
        )
        sql_file = tmp_path / 'schema.sql'
        sql_file.write_text(
            'CREATE TABLE a (id INT PRIMARY KEY);\nCREATE TABLE b (id INT PRIMARY KEY, a_id INT REFERENCES a(id));\n',
            encoding='utf-8',
        )

        # --from mermaid --emit-spec <path> --dry-run
        emitted_path = tmp_path / 'flow.spec.json'
        rc = ve.chay(*ve.doc_co([str(mmd_file), '--from', 'mermaid', '--emit-spec', str(emitted_path), '--dry-run']))
        assert rc == 0
        assert emitted_path.is_file()
        emitted = json.loads(emitted_path.read_text(encoding='utf-8'))
        assert emitted['layout'] == 'dag-lr'

        # --from compose --dry-run
        assert ve.chay(*ve.doc_co([str(comp_file), '--from', 'compose', '--dry-run'])) == 0

        # --from sql --dry-run
        assert ve.chay(*ve.doc_co([str(sql_file), '--from', 'sql', '--dry-run'])) == 0

        # Subprocess --from auto --emit-spec - --dry-run emits clean parseable JSON on stdout
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / 've.py'), str(sql_file), '--from', 'auto', '--emit-spec', '-', '--dry-run'],
            capture_output=True, text=True, check=False,
        )
        assert proc.returncode == 0, proc.stderr
        parsed_stdout = json.loads(proc.stdout)
        assert parsed_stdout['strategy'] == 'data-model'
        assert len([e for e in parsed_stdout['elements'] if e['t'] == 'entity']) == 2

    def test_cli_flag_validation_errors(self, tmp_path):
        spec_file = tmp_path / 's.json'
        spec_file.write_text('{"elements": [{"t": "box", "id": "a", "x": 0, "y": 0, "w": 100, "h": 50, "text": "A"}]}', encoding='utf-8')
        with pytest.raises(ve.Loi):
            ve.chay(*ve.doc_co([str(spec_file), '--emit-spec', '-', '--dry-run']))
        with pytest.raises(ve.Loi):
            ve.chay(*ve.doc_co([str(spec_file), '--port', 'notanumber', '--dry-run']))


# ═══════════════════════════ 5. LIVE PREVIEW STUDIO TESTS ═══════════════════════════
class TestLivePreviewStudio:
    def _http_get(self, url: str) -> tuple[int, str, str]:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, resp.headers.get('Content-Type', ''), resp.read().decode('utf-8')

    def _http_post_json(self, url: str, body: dict) -> tuple[int, dict]:
        data = json.dumps(body).encode('utf-8')
        req = urllib.request.Request(url, data=data, method='POST', headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode('utf-8'))

    def test_studio_endpoints_render_switching_and_sse(self, tmp_path):
        spec_path = tmp_path / 'demo.json'
        base_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'Nginx'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Postgres'},
                {'t': 'arrow', 'from': 'gw', 'to': 'db'},
            ],
        }
        spec_path.write_text(json.dumps(base_spec), encoding='utf-8')

        with ve_studio.StudioServer(spec_path, host='127.0.0.1', port=0, dry_run=True, poll_interval=0.08) as srv:
            assert srv.port > 0
            base_url = srv.url.rstrip('/')

            # 1. GET / serves self-contained HTML UI with theme tokens and controls
            st, ctype, html = self._http_get(f'{base_url}/')
            assert st == 200
            assert 'text/html' in ctype
            assert '--paper:' in html and '--fill-l4:' in html
            assert 'sel-style' in html and 'sel-palette' in html and 'btn-theme' in html
            assert 'dl-svg' in html and 'dl-exca' in html and 'dl-json' in html

            # 2. GET /api/state returns structured snapshot
            st, _, raw = self._http_get(f'{base_url}/api/state')
            assert st == 200
            state = json.loads(raw)
            for key in ('version', 'ok', 'name', 'style', 'palette', 'width', 'height',
                        'smallestText', 'errors', 'warnings', 'svg', 'excalidraw', 'updatedAt'):
                assert key in state
            assert state['ok'] is True
            assert state['name'] == 'demo'
            assert state['version'] == 1
            assert '<svg' in state['svg']

            # 3. GET /api/spec returns current spec JSON
            st, _, raw_spec = self._http_get(f'{base_url}/api/spec')
            assert st == 200
            assert json.loads(raw_spec)['layout'] == 'dag-lr'

            # 4. POST /api/render switches style & palette cleanly
            st, s2 = self._http_post_json(f'{base_url}/api/render', {'style': 'clean', 'palette': 'warm'})
            assert st == 200
            assert s2['ok'] is True
            assert s2['style'] == 'clean'
            assert s2['palette'] == 'warm'
            assert '--l4:' in s2['paletteCss']
            assert s2['version'] == 2

            # 5. POST /api/render accepts ad-hoc spec update & rejects invalid style
            mod_spec = dict(base_spec, elements=base_spec['elements'] + [
                {'t': 'node', 'preset': 'redis', 'id': 'rc', 'text': 'Redis'},
                {'t': 'arrow', 'from': 'gw', 'to': 'rc'},
            ])
            st, s3 = self._http_post_json(f'{base_url}/api/render', {'style': 'blueprint', 'spec': mod_spec})
            assert st == 200
            assert s3['ok'] is True and s3['style'] == 'blueprint' and s3['version'] == 3

            st_bad, err_bad = self._http_post_json(f'{base_url}/api/render', {'style': 'bogus-style'})
            assert st_bad == 400 and err_bad['ok'] is False

            # 6. GET /events streams initial SSE event + live update on POST /api/render
            received: list[dict] = []

            def _read_sse():
                with urllib.request.urlopen(f'{base_url}/events', timeout=5) as resp:
                    for raw_line in resp:
                        line = raw_line.decode('utf-8').strip()
                        if line.startswith('data:'):
                            received.append(json.loads(line[5:].strip()))
                            if len(received) >= 2:
                                break

            sse_t = threading.Thread(target=_read_sse, daemon=True)
            sse_t.start()
            # Wait briefly for initial SSE event, then trigger a render
            deadline = time.time() + 2.0
            while not received and time.time() < deadline:
                time.sleep(0.02)
            assert len(received) >= 1
            self._http_post_json(f'{base_url}/api/render', {'palette': 'ocean'})
            sse_t.join(timeout=3.0)
            assert len(received) >= 2
            assert received[-1]['version'] > received[0]['version']

            # 7. Disk watcher triggers automatic re-render on file edit
            v_before = srv.controller.get_state()['version']
            time.sleep(0.05)
            spec_path.write_text(json.dumps(mod_spec), encoding='utf-8')
            deadline = time.time() + 2.0
            while srv.controller.get_state()['version'] == v_before and time.time() < deadline:
                time.sleep(0.03)
            assert srv.controller.get_state()['version'] > v_before

    def test_studio_custom_renderer_hook(self):
        spec = {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Hello'}]}
        calls = []

        def fake_renderer(spec_dict, ctx, name):
            calls.append((ctx.style, ctx.palette.get('name')))
            return {
                'ok': True,
                'width': 320.0,
                'height': 180.0,
                'smallestText': 16.0,
                'errors': [],
                'warnings': [],
                'svg': f'<svg viewBox="0 0 320 180"><text>{ctx.style}</text></svg>',
                'excalidraw': {'type': 'excalidraw', 'version': 2, 'elements': []},
            }

        with ve_studio.StudioServer(spec, host='127.0.0.1', port=0, renderer=fake_renderer, watch=False) as srv:
            st = srv.controller.get_state()
            assert st['width'] == 320.0 and st['excalidraw']['version'] == 2
            assert '<text>sketch</text>' in st['svg']
            srv.controller.render_now(style='clean', palette='slate')
            assert calls == [('sketch', 'default'), ('clean', 'slate')]


# ═══════════════════════════ 6. MCP SERVER TESTS ═══════════════════════════
class TestMcpServerInProcess:
    def test_protocol_lifecycle_and_all_four_tools(self):
        srv = mcp_server.MCPServer()

        # initialize
        r_init = srv.handle_message({
            'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
            'params': {'protocolVersion': '2024-11-05', 'clientInfo': {'name': 'pytest', 'version': '1.0'}},
        })
        assert r_init['result']['capabilities'] == {'tools': {}, 'resources': {}, 'prompts': {}}
        assert r_init['result']['serverInfo']['name'] == 'drawing-excalidraw-figures'
        assert r_init['result']['serverInfo']['version'] == mcp_server.SERVER_VERSION

        # notifications/initialized returns None (no response)
        assert srv.handle_message({'jsonrpc': '2.0', 'method': 'notifications/initialized'}) is None

        # ping
        assert srv.handle_message({'jsonrpc': '2.0', 'id': 2, 'method': 'ping'}) == {'jsonrpc': '2.0', 'id': 2, 'result': {}}

        # tools/list
        r_list = srv.handle_message({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'})
        tools = r_list['result']['tools']
        tool_names = [t['name'] for t in tools]
        assert tool_names == [
            'validate_spec', 'search_presets', 'import_source', 'render_diagram',
            'autofix_spec', 'diff_diagrams', 'scan_repository', 'audit_visual',
            'get_template', 'polish_and_render',
        ]
        for t in tools:
            assert 'inputSchema' in t and t['inputSchema']['type'] == 'object'

        # Tool 1: validate_spec (valid + invalid + JSON string)
        good_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'text': 'Postgres'},
                {'t': 'node', 'preset': 'redis', 'id': 'rd', 'text': 'Redis'},
                {'t': 'arrow', 'from': 'rd', 'to': 'pg'},
            ],
        }
        r_val = srv.handle_message({
            'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
            'params': {'name': 'validate_spec', 'arguments': {'spec': json.dumps(good_spec)}},
        })
        val_data = json.loads(r_val['result']['content'][0]['text'])
        assert val_data['ok'] is True and val_data['errors'] == [] and val_data['elements'] > 0

        r_val_bad = srv.handle_message({
            'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
            'params': {'name': 'validate_spec', 'arguments': {'spec': {'elements': [{'t': 'unknown_macro'}]}}},
        })
        bad_data = json.loads(r_val_bad['result']['content'][0]['text'])
        assert bad_data['ok'] is False and len(bad_data['errors']) >= 1

        # Tool 2: search_presets (exact, alias, domain, kind, counts)
        r_search = srv.handle_message({
            'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call',
            'params': {'name': 'search_presets', 'arguments': {'query': 'pg', 'kind': 'all', 'limit': 10}},
        })
        s_data = json.loads(r_search['result']['content'][0]['text'])
        assert s_data['counts']['totalPresets'] == len(VC.PRESETS) == 414
        assert s_data['counts']['totalAliases'] == len(VC.PRESET_ALIASES) == 177
        assert s_data['counts']['totalLogos'] == 294
        assert s_data['counts']['totalIcons'] == 188
        assert s_data['counts']['totalFamilies'] == 21
        assert any(p['preset'] == 'postgres' for p in s_data['presets'])

        r_dom = srv.handle_message({
            'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
            'params': {'name': 'search_presets', 'arguments': {'query': '', 'domain': 'Observability', 'kind': 'presets'}},
        })
        dom_data = json.loads(r_dom['result']['content'][0]['text'])
        assert dom_data['presets'] and all('Observability' in p['domain'] for p in dom_data['presets'])
        assert dom_data['logos'] == [] and dom_data['icons'] == []

        # Tool 3: import_source
        r_imp = srv.handle_message({
            'jsonrpc': '2.0', 'id': 8, 'method': 'tools/call',
            'params': {
                'name': 'import_source',
                'arguments': {'source': 'CREATE TABLE t1 (id INT PRIMARY KEY);', 'format': 'auto', 'title': 'T1'},
            },
        })
        imp_data = json.loads(r_imp['result']['content'][0]['text'])
        assert imp_data['ok'] is True and imp_data['format'] == 'sql'
        assert imp_data['spec']['title'] == 'T1'

        # Tool 4: render_diagram with dry_run=True and isolation check (no global mutation)
        orig_style = ve.STYLE
        orig_pal = ve.PALETTE.get('name')
        r_ren = srv.handle_message({
            'jsonrpc': '2.0', 'id': 9, 'method': 'tools/call',
            'params': {
                'name': 'render_diagram',
                'arguments': {'spec': good_spec, 'name': 'mcp_test', 'style': 'blueprint', 'palette': 'ocean', 'dry_run': True},
            },
        })
        ren_data = json.loads(r_ren['result']['content'][0]['text'])
        assert ren_data['ok'] is True and ren_data['dryRun'] is True
        assert ren_data['style'] == 'blueprint' and ren_data['palette'] == 'ocean'
        assert ve.STYLE == orig_style and ve.PALETTE.get('name') == orig_pal

        # Error handling
        r_unk_m = srv.handle_message({'jsonrpc': '2.0', 'id': 10, 'method': 'nope/method'})
        assert r_unk_m['error']['code'] == -32601
        r_unk_t = srv.handle_message({'jsonrpc': '2.0', 'id': 11, 'method': 'tools/call', 'params': {'name': 'no_such_tool'}})
        assert r_unk_t['error']['code'] == -32602


class TestMcpServerSubprocessStdio:
    def test_stdio_newline_delimited_framing(self):
        msgs = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'ping'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'},
            {
                'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                'params': {'name': 'import_source', 'arguments': {'source': 'flowchart LR\n A[Nginx] --> B[(Redis)]', 'format': 'mermaid'}},
            },
        ]
        stdin_bytes = ''.join(json.dumps(m) + '\n' for m in msgs).encode('utf-8')
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / 'mcp_server.py')],
            input=stdin_bytes, capture_output=True, timeout=15, check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode('utf-8', errors='replace')
        lines = [ln for ln in proc.stdout.decode('utf-8').splitlines() if ln.strip()]
        # 4 responses (notification produces none)
        assert len(lines) == 4
        resps = [json.loads(ln) for ln in lines]
        assert [r['id'] for r in resps] == [1, 2, 3, 4]
        assert resps[0]['result']['serverInfo']['name'] == 'drawing-excalidraw-figures'
        assert resps[1]['result'] == {}
        assert len(resps[2]['result']['tools']) == 10
        imp_payload = json.loads(resps[3]['result']['content'][0]['text'])
        assert imp_payload['ok'] is True and imp_payload['spec']['layout'] == 'dag-lr'

    def test_stdio_content_length_lsp_framing(self):
        def _pack(obj: dict) -> bytes:
            b = json.dumps(obj).encode('utf-8')
            return f'Content-Length: {len(b)}\r\n\r\n'.encode('ascii') + b

        payload = b''.join([
            _pack({'jsonrpc': '2.0', 'id': 10, 'method': 'initialize', 'params': {}}),
            _pack({'jsonrpc': '2.0', 'method': 'notifications/initialized'}),
            _pack({'jsonrpc': '2.0', 'id': 11, 'method': 'ping'}),
            _pack({
                'jsonrpc': '2.0', 'id': 12, 'method': 'tools/call',
                'params': {'name': 'search_presets', 'arguments': {'query': 'kafka', 'kind': 'presets', 'limit': 5}},
            }),
        ])
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / 'mcp_server.py')],
            input=payload, capture_output=True, timeout=15, check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode('utf-8', errors='replace')

        # Parse Content-Length framed responses strictly from stdout
        raw = proc.stdout
        pos = 0
        resps = []
        while pos < len(raw):
            sep = raw.index(b'\r\n\r\n', pos)
            header = raw[pos:sep].decode('ascii')
            assert header.lower().startswith('content-length:')
            cl = int(header.split(':', 1)[1].strip())
            body_start = sep + 4
            body = raw[body_start:body_start + cl]
            assert len(body) == cl
            resps.append(json.loads(body.decode('utf-8')))
            pos = body_start + cl

        assert [r['id'] for r in resps] == [10, 11, 12]
        assert resps[0]['result']['capabilities'] == {'tools': {}, 'resources': {}, 'prompts': {}}
        assert resps[1]['result'] == {}
        search_res = json.loads(resps[2]['result']['content'][0]['text'])
        assert any(p['preset'] == 'kafka' for p in search_res['presets'])
