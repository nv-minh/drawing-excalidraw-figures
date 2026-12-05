"""Comprehensive tests for Phase P5 Item #6: Architecture Diff Diagram (`scripts/ve_diff.py`).

Covers:
  1. Diffing native JSON specs (added, removed, modified, unchanged nodes & edges;
     fallback matching on `(type/preset, normalized_label)` when `id` is omitted;
     frame/cloudzone container unioning; layout auto-switching on collision vs
     explicit-coordinate preservation; fanout/pair/parallel edges; identical specs).
  2. Diffing SQL DDL schemas (added table, dropped table, added/removed/modified columns
     -> entity field delta annotations & crow's-foot edge diffs).
  3. Diffing `docker-compose.yml`, Kubernetes manifests, OpenAPI JSON, and Terraform
     `show -json` via `load_spec_or_import` & `diff_files` (verifying `.json` structure
     discrimination between ve specs, OpenAPI JSON, and Terraform JSON).
  4. `hide_unchanged=True` (omits untouched components while retaining immediate neighbor
     context connected to a changed edge, keeping full counts in `DiffSummary`).
  5. `diff_git` against a real temporary git repository in `tmp_path` (`git init`,
     commit v1, commit v2, `diff_git("HEAD~1", "HEAD", "schema.sql")`).
  6. Security tests: strict rejection of flag injection (`--upload-pack=...`, `-flag`),
     path traversal (`../etc/passwd`, `/etc/passwd`, `a/../../b`, backslashes), NUL/control
     bytes, revspec injection, and verifying `shell=False` on `subprocess.run`.
  7. `parse_git_diff_arg`, `DiffSummary.to_dict()`, and `DiffSummary.format_markdown()`.
  8. Real Chromium E2E test (`@pytest.mark.slow`) rendering a diff diagram to SVG +
     light/dark PNG and asserting `T.audit(svg) == []` and valid PNG outputs.
"""
from __future__ import annotations

import json
import pathlib
import struct
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _d in (str(SCRIPTS), str(ENGINE)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_diff as VD  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_schema as VS  # noqa: E402


# ───────────────────────── shared validation helpers ─────────────────────────

def _assert_diff_spec_valid(spec: dict) -> tuple[list, dict]:
    """Assert 0 schema errors (strict_keys=True), clean `ve.dung()`, and 0 `soat()` hard errors."""
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [], f'schema errors: {errs}'
    assert warns == [], f'schema warnings: {warns}'
    ctx = ve.RenderContext.from_spec(spec)
    sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
    assert len(sk) > 0
    conv = VL._synth_conv(sk, raw)
    hard, _nudges = VL.soat(
        conv, hinh, lint_arrows, goc, sk, spec.get('strategy'),
        spec_raw=spec['elements'], ctx=ctx,
    )
    assert hard == [], f'lint hard errors: {hard}'
    return sk, hinh


def _png_dimensions(path: pathlib.Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b'\x89PNG\r\n\x1a\n', f'{path.name}: invalid PNG signature'
    w, h = struct.unpack('>II', data[16:24])
    return w, h


def _tag_texts(elem: dict) -> list[str]:
    out = []
    if isinstance(elem.get('tag'), str):
        out.append(elem['tag'])
    elif isinstance(elem.get('tag'), dict):
        out.append(str(elem['tag'].get('text', '')))
    for t in elem.get('tags') or []:
        out.append(t['text'] if isinstance(t, dict) else str(t))
    return out


# ═══════════════════════════ 1. JSON SPEC DIFFING ═══════════════════════════

class TestDiffJsonSpecs:
    def test_diff_json_specs_all_four_statuses_and_visual_encoding(self):
        old_spec = {
            'title': 'Payments Platform',
            'strategy': 'architecture',
            'layout': 'dag-lr',
            'elements': [
                {'t': 'frame', 'id': 'core', 'title': 'Core Services', 'contains': ['api', 'db', 'mq'], 'color': 'l4'},
                {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'API Gateway'},
                {'t': 'node', 'preset': 'python', 'id': 'api', 'text': 'Order API', 'sub': 'v1.0'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Primary DB'},
                {'t': 'node', 'preset': 'rabbitmq', 'id': 'mq', 'text': 'Legacy MQ'},
                {'t': 'arrow', 'from': 'gw', 'to': 'api', 'text': 'HTTP'},
                {'t': 'arrow', 'from': 'api', 'to': 'db', 'text': 'SQL'},
                {'t': 'arrow', 'from': 'api', 'to': 'mq', 'text': 'publish'},
            ],
        }
        new_spec = {
            'title': 'Payments Platform',
            'strategy': 'architecture',
            'layout': 'dag-lr',
            'elements': [
                {'t': 'frame', 'id': 'core', 'title': 'Core Services', 'contains': ['api', 'db', 'cache'], 'color': 'l4'},
                {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'API Gateway'},
                {'t': 'node', 'preset': 'python', 'id': 'api', 'text': 'Order API', 'sub': 'v2.0'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Primary DB'},
                {'t': 'node', 'preset': 'redis', 'id': 'cache', 'text': 'Redis Cache'},
                {'t': 'arrow', 'from': 'gw', 'to': 'api', 'text': 'gRPC'},
                {'t': 'arrow', 'from': 'api', 'to': 'db', 'text': 'SQL'},
                {'t': 'arrow', 'from': 'api', 'to': 'cache', 'text': 'GET/SET'},
            ],
        }

        res = VD.diff_specs(old_spec, new_spec)
        assert isinstance(res, VD.DiffResult)
        s = res.summary
        assert s.added_nodes == 1
        assert s.removed_nodes == 1
        assert s.modified_nodes == 1
        assert s.unchanged_nodes == 2
        assert s.added_edges == 1
        assert s.removed_edges == 1
        assert s.modified_edges == 1
        assert s.unchanged_edges == 1
        assert s.has_changes is True

        by_nc = {nc.id: nc for nc in s.node_changes}
        assert by_nc['cache'].status == 'added'
        assert by_nc['mq'].status == 'removed'
        assert by_nc['api'].status == 'modified'
        assert any('sub' in c for c in by_nc['api'].changes)
        assert by_nc['gw'].status == 'unchanged'
        assert by_nc['db'].status == 'unchanged'

        # Verify visual encoding in emitted spec
        els = res.spec['elements']
        by_id = {e['id']: e for e in els if 'id' in e}
        assert by_id['cache']['color'] == 'node'
        assert '+ ADD' in _tag_texts(by_id['cache'])
        assert by_id['mq']['color'] == 'err'
        assert by_id['mq'].get('dashed') is True
        assert '- DEL' in _tag_texts(by_id['mq'])
        assert by_id['api']['color'] == 'warn'
        assert '~ MOD' in _tag_texts(by_id['api'])
        assert by_id['gw']['color'] == 'muted'
        assert by_id['db']['color'] == 'muted'

        # Frame `core` contains union of old + new members
        assert set(by_id['core']['contains']) == {'api', 'db', 'cache', 'mq'}

        # Arrow visual encoding
        arrows = {(e['from'], e['to']): e for e in els if e.get('t') == 'arrow'}
        assert arrows[('api', 'cache')]['color'] == 'node'
        assert arrows[('api', 'cache')]['text'].startswith('+ ')
        assert arrows[('api', 'mq')]['color'] == 'err'
        assert arrows[('api', 'mq')].get('dashed') is True
        assert arrows[('gw', 'api')]['color'] == 'warn'
        assert arrows[('api', 'db')]['color'] == 'muted'

        # Header + legend emitted
        legends = [e for e in els if e.get('t') == 'legend']
        assert len(legends) == 1
        legend_labels = [it['label'] for it in legends[0]['items']]
        assert legend_labels == ['+ Added', '- Removed', '~ Modified', 'Unchanged']
        texts = [e['text'] for e in els if e.get('t') == 'text']
        assert any('Payments Platform' in t for t in texts)
        assert any('+1 added' in t and '-1 removed' in t and '~1 modified' in t for t in texts)

        _assert_diff_spec_valid(res.spec)

    def test_preset_change_and_idless_semantic_fallback_matching(self):
        old_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'postgres', 'id': 'store', 'text': 'Session Store'},
                {'t': 'box', 'text': 'Auth Gate'},  # no explicit id
                {'t': 'box', 'text': 'Deprecated Svc'},  # no explicit id
            ],
        }
        new_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'redis', 'id': 'store', 'text': 'Session Store'},
                {'t': 'box', 'text': 'Auth Gate'},  # matches id-less box via (type, normalized label)
                {'t': 'box', 'text': 'New Worker'},  # no explicit id -> added
            ],
        }
        res = VD.diff_specs(old_spec, new_spec)
        s = res.summary
        assert s.modified_nodes == 1
        assert s.unchanged_nodes == 1
        assert s.added_nodes == 1
        assert s.removed_nodes == 1

        store_nc = next(nc for nc in s.node_changes if nc.id == 'store')
        assert store_nc.status == 'modified'
        assert any('preset: postgres→redis' in c for c in store_nc.changes)

        _assert_diff_spec_valid(res.spec)

    def test_manual_coords_preserved_when_clean_and_auto_dag_on_collision(self):
        old_manual = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 140, 'w': 130, 'h': 56, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'x': 270, 'y': 140, 'w': 130, 'h': 56, 'text': 'Backend'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'call'},
            ],
        }
        # Added node placed cleanly to the right -> no collision -> preserves manual coordinates
        new_no_collision = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 140, 'w': 130, 'h': 56, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'x': 270, 'y': 140, 'w': 130, 'h': 56, 'text': 'Backend'},
                {'t': 'box', 'id': 'c', 'x': 500, 'y': 140, 'w': 130, 'h': 56, 'text': 'Store'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'call'},
                {'t': 'arrow', 'from': 'b', 'to': 'c'},
            ],
        }
        res_manual = VD.diff_specs(old_manual, new_no_collision)
        assert 'layout' not in res_manual.spec
        by_id_m = {e['id']: e for e in res_manual.spec['elements'] if 'id' in e}
        assert by_id_m['a']['x'] == 40 and by_id_m['c']['x'] == 500
        # Unlabeled added arrow gets '+ ' prefix
        arr_bc = next(e for e in res_manual.spec['elements'] if e.get('t') == 'arrow' and e['to'] == 'c')
        assert arr_bc['text'].startswith('+')
        _assert_diff_spec_valid(res_manual.spec)

        # Added node `c` placed right on top of removed node `b`'s slot (270, 140) -> collision -> dag-lr!
        new_colliding = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 140, 'w': 130, 'h': 56, 'text': 'Client'},
                {'t': 'box', 'id': 'c', 'x': 270, 'y': 140, 'w': 130, 'h': 56, 'text': 'Backend V2'},
                {'t': 'arrow', 'from': 'a', 'to': 'c', 'text': 'call'},
            ],
        }
        res_auto = VD.diff_specs(old_manual, new_colliding)
        assert res_auto.spec.get('layout') == 'dag-lr'
        by_id_a = {e['id']: e for e in res_auto.spec['elements'] if 'id' in e}
        # Stale absolute x/y stripped from nodes so Sugiyama places them cleanly
        assert 'x' not in by_id_a['b'] and 'x' not in by_id_a['c']
        _assert_diff_spec_valid(res_auto.spec)

    def test_explicit_layout_override_and_identical_specs_edge_case(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 100, 'w': 120, 'h': 54, 'text': 'Step A'},
                {'t': 'box', 'id': 'b', 'x': 240, 'y': 100, 'w': 120, 'h': 54, 'text': 'Step B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        res = VD.diff_specs(spec, spec, layout='dag-tb')
        assert res.spec['layout'] == 'dag-tb'
        assert res.summary.has_changes is False
        assert res.summary.unchanged_nodes == 2
        assert res.summary.unchanged_edges == 1
        _assert_diff_spec_valid(res.spec)

        # Identical specs with hide_unchanged=True still emits a valid placeholder diagram
        res_hidden = VD.diff_specs(spec, spec, hide_unchanged=True)
        assert res_hidden.summary.has_changes is False
        assert res_hidden.summary.unchanged_nodes == 2
        _assert_diff_spec_valid(res_hidden.spec)


# ═══════════════════════════ 2. SQL SCHEMA DIFFING ═══════════════════════════

class TestDiffSqlSchemas:
    def test_sql_added_dropped_and_modified_tables_detect_column_deltas(self, tmp_path):
        sql_v1 = """
        CREATE TABLE users (
            id INT PRIMARY KEY,
            email VARCHAR(120) NOT NULL,
            legacy_token TEXT
        );
        CREATE TABLE audit_old (
            id INT PRIMARY KEY,
            payload TEXT
        );
        CREATE TABLE orders (
            id INT PRIMARY KEY,
            user_id INT NOT NULL REFERENCES users(id)
        );
        """
        sql_v2 = """
        CREATE TABLE users (
            id INT PRIMARY KEY,
            email VARCHAR(255) UNIQUE NOT NULL,
            phone VARCHAR(32),
            status VARCHAR(20) NOT NULL
        );
        CREATE TABLE orders (
            id INT PRIMARY KEY,
            user_id INT NOT NULL REFERENCES users(id),
            total DECIMAL(10, 2) NOT NULL
        );
        CREATE TABLE payments (
            id INT PRIMARY KEY,
            order_id INT NOT NULL REFERENCES orders(id),
            paid_at TIMESTAMP
        );
        """
        p1 = tmp_path / 'v1.sql'
        p2 = tmp_path / 'v2.sql'
        p1.write_text(sql_v1, encoding='utf-8')
        p2.write_text(sql_v2, encoding='utf-8')

        res = VD.diff_files(p1, p2)
        s = res.summary
        assert s.added_nodes == 1      # payments
        assert s.removed_nodes == 1    # audit_old
        assert s.modified_nodes == 2   # users, orders
        assert s.added_edges == 1      # orders -> payments
        assert s.unchanged_edges == 1  # users -> orders

        by_nc = {nc.id: nc for nc in s.node_changes}
        assert by_nc['payments'].status == 'added'
        assert by_nc['audit_old'].status == 'removed'
        assert by_nc['users'].status == 'modified'
        assert '+2 cols' in by_nc['users'].changes
        assert '-1 col' in by_nc['users'].changes
        assert '~1 col' in by_nc['users'].changes
        assert by_nc['orders'].status == 'modified'
        assert '+1 col' in by_nc['orders'].changes

        # Verify modified `users` entity carries visual + / - / ~ column annotations
        by_id = {e['id']: e for e in res.spec['elements'] if 'id' in e}
        users_fields = by_id['users']['fields']
        assert any(f.startswith('+ phone:') for f in users_fields)
        assert any(f.startswith('+ status:') for f in users_fields)
        assert any(f.startswith('- legacy_token:') for f in users_fields)
        assert any(f.startswith('~ email:') for f in users_fields)
        assert by_id['audit_old']['color'] == 'err'
        assert by_id['audit_old'].get('dashed') is True
        assert by_id['payments']['color'] == 'node'

        _assert_diff_spec_valid(res.spec)


# ═══════════════════════════ 3. DOCKER COMPOSE, K8S & JSON IMPORTERS ═══════════════════════════

class TestDiffInfraFiles:
    def test_diff_docker_compose_files(self, tmp_path):
        compose_v1 = """
        services:
          gateway:
            image: nginx:1.25-alpine
            ports: ["80:80"]
            depends_on: [api]
            networks: [edge, app]
          api:
            image: python:3.11-slim
            ports: ["8000:8000"]
            depends_on: [db, legacy]
            networks: [app]
          db:
            image: postgres:15-alpine
            networks: [app]
          legacy:
            image: rabbitmq:3-management
            networks: [app]
        """
        compose_v2 = """
        services:
          gateway:
            image: nginx:1.25-alpine
            ports: ["80:80", "443:443"]
            depends_on: [api]
            networks: [edge, app]
          api:
            image: python:3.12-slim
            ports: ["8000:8000"]
            depends_on: [db, cache]
            networks: [app]
          db:
            image: postgres:16-alpine
            networks: [app]
          cache:
            image: redis:7-alpine
            ports: ["6379:6379"]
            networks: [app]
        """
        f1 = tmp_path / 'docker-compose.v1.yml'
        f2 = tmp_path / 'docker-compose.v2.yml'
        f1.write_text(compose_v1, encoding='utf-8')
        f2.write_text(compose_v2, encoding='utf-8')

        res = VD.diff_files(f1, f2)
        s = res.summary
        assert s.added_nodes == 1     # cache
        assert s.removed_nodes == 1   # legacy
        assert s.modified_nodes == 1  # gateway (:443 tag added)
        assert s.added_edges == 1     # api -> cache
        assert s.removed_edges == 1   # api -> legacy

        by_nc = {nc.id: nc for nc in s.node_changes}
        assert by_nc['cache'].status == 'added'
        assert by_nc['legacy'].status == 'removed'
        assert by_nc['gateway'].status == 'modified'
        assert any(':443' in c or 'tag' in c for c in by_nc['gateway'].changes)

        _assert_diff_spec_valid(res.spec)

    def test_diff_kubernetes_manifests(self, tmp_path):
        k8s_v1 = """
        apiVersion: v1
        kind: Service
        metadata:
          name: web-svc
          namespace: prod
        spec:
          selector:
            app: web
        ---
        apiVersion: apps/v1
        kind: Deployment
        metadata:
          name: web
          namespace: prod
        spec:
          replicas: 2
          template:
            metadata:
              labels:
                app: web
            spec:
              containers:
                - name: web
                  image: ghcr.io/acme/web:1.0
        ---
        apiVersion: v1
        kind: ConfigMap
        metadata:
          name: legacy-cm
          namespace: prod
        data:
          flag: "off"
        """
        k8s_v2 = """
        apiVersion: v1
        kind: Service
        metadata:
          name: web-svc
          namespace: prod
        spec:
          selector:
            app: web
        ---
        apiVersion: apps/v1
        kind: Deployment
        metadata:
          name: web
          namespace: prod
        spec:
          replicas: 5
          template:
            metadata:
              labels:
                app: web
            spec:
              containers:
                - name: web
                  image: ghcr.io/acme/web:2.0
        ---
        apiVersion: apps/v1
        kind: StatefulSet
        metadata:
          name: cache
          namespace: prod
        spec:
          replicas: 1
          template:
            metadata:
              labels:
                app: cache
            spec:
              containers:
                - name: redis
                  image: redis:7-alpine
        """
        f1 = tmp_path / 'k8s-v1.yaml'
        f2 = tmp_path / 'k8s-v2.yaml'
        f1.write_text(k8s_v1, encoding='utf-8')
        f2.write_text(k8s_v2, encoding='utf-8')

        res = VD.diff_files(f1, f2)
        s = res.summary
        assert s.added_nodes == 1     # sts_cache
        assert s.removed_nodes == 1   # cm_legacy-cm
        assert s.modified_nodes == 1  # deploy_web
        assert s.unchanged_nodes == 1  # svc_web-svc

        web_nc = next(nc for nc in s.node_changes if 'web' in nc.id and 'deploy' in nc.id)
        assert web_nc.status == 'modified'
        assert any('replicas: 2→5' in c for c in web_nc.changes)

        # Namespace cloudzone wraps union of all prod resources
        by_id = {e['id']: e for e in res.spec['elements'] if 'id' in e}
        assert 'ns_prod' in by_id
        assert len(by_id['ns_prod']['contains']) == 4

        _assert_diff_spec_valid(res.spec)

    def test_load_spec_or_import_distinguishes_ve_json_vs_openapi_and_terraform_json(self, tmp_path):
        # 1. Native ve JSON spec
        ve_path = tmp_path / 'arch.json'
        ve_path.write_text(json.dumps({
            'layout': 'dag-lr',
            'elements': [{'t': 'box', 'id': 'svc', 'text': 'Service'}],
        }), encoding='utf-8')
        ve_loaded = VD.load_spec_or_import(ve_path)
        assert ve_loaded['elements'][0]['id'] == 'svc'

        # 2. OpenAPI JSON (.json extension, has `components` key!) -> must use OpenAPI importer
        oa_path = tmp_path / 'api.json'
        oa_path.write_text(json.dumps({
            'openapi': '3.0.3',
            'info': {'title': 'Orders API', 'version': '1.0'},
            'paths': {'/orders': {'get': {'tags': ['Orders'], 'summary': 'List'}}},
            'components': {'schemas': {'Order': {'type': 'object', 'properties': {'id': {'type': 'string'}}}}},
        }), encoding='utf-8')
        oa_loaded = VD.load_spec_or_import(oa_path)
        assert any(e.get('t') == 'entity' and e.get('name') == 'Order' for e in oa_loaded['elements'])

        # 3. Terraform `show -json` (.json extension) -> must use Terraform importer
        tf_path = tmp_path / 'plan.json'
        tf_path.write_text(json.dumps({
            'format_version': '1.2',
            'terraform_version': '1.8.0',
            'values': {'root_module': {'resources': [
                {'address': 'aws_s3_bucket.logs', 'type': 'aws_s3_bucket', 'name': 'logs', 'values': {'bucket': 'logs'}},
            ]}},
        }), encoding='utf-8')
        tf_loaded = VD.load_spec_or_import(tf_path)
        assert any(e.get('t') == 'node' and e.get('preset') == 's3' for e in tf_loaded['elements'])


# ═══════════════════════════ 4. HIDE UNCHANGED & NEIGHBOR CONTEXT ═══════════════════════════

class TestHideUnchanged:
    def test_hide_unchanged_drops_untouched_subgraph_and_keeps_neighbor_context(self):
        old_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'browser', 'id': 'web', 'text': 'Web UI'},
                {'t': 'node', 'preset': 'python', 'id': 'api', 'text': 'API'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'DB'},
                {'t': 'node', 'preset': 'prometheus', 'id': 'metrics', 'text': 'Metrics'},
                {'t': 'node', 'preset': 'grafana', 'id': 'dash', 'text': 'Grafana'},
                {'t': 'arrow', 'from': 'web', 'to': 'api'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
                {'t': 'arrow', 'from': 'metrics', 'to': 'dash'},
            ],
        }
        new_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'browser', 'id': 'web', 'text': 'Web UI'},
                {'t': 'node', 'preset': 'python', 'id': 'api', 'text': 'API'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'DB'},
                {'t': 'node', 'preset': 'redis', 'id': 'cache', 'text': 'Redis'},
                {'t': 'node', 'preset': 'prometheus', 'id': 'metrics', 'text': 'Metrics'},
                {'t': 'node', 'preset': 'grafana', 'id': 'dash', 'text': 'Grafana'},
                {'t': 'arrow', 'from': 'web', 'to': 'api'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
                {'t': 'arrow', 'from': 'api', 'to': 'cache', 'text': 'cache'},
                {'t': 'arrow', 'from': 'metrics', 'to': 'dash'},
            ],
        }

        res = VD.diff_specs(old_spec, new_spec, hide_unchanged=True)
        # Summary ALWAYS reports full graph statistics
        assert res.summary.added_nodes == 1
        assert res.summary.unchanged_nodes == 5
        assert res.summary.added_edges == 1
        assert res.summary.unchanged_edges == 3

        emitted_node_ids = {
            e['id'] for e in res.spec['elements']
            if e.get('t') == 'node' and 'id' in e
        }
        # `cache` is added; `api` is kept as immediate neighbor of the added `api -> cache` edge!
        assert 'cache' in emitted_node_ids
        assert 'api' in emitted_node_ids
        # Untouched nodes (`web`, `db`, `metrics`, `dash`) are omitted!
        assert 'web' not in emitted_node_ids
        assert 'db' not in emitted_node_ids
        assert 'metrics' not in emitted_node_ids
        assert 'dash' not in emitted_node_ids

        # Only the `api -> cache` edge remains
        emitted_edges = [(e['from'], e['to']) for e in res.spec['elements'] if e.get('t') == 'arrow']
        assert emitted_edges == [('api', 'cache')]

        _assert_diff_spec_valid(res.spec)


# ═══════════════════════════ 5. REAL GIT REPOSITORY DIFF ═══════════════════════════

class TestDiffGit:
    def test_diff_git_real_temp_repo_sql_commits(self, tmp_path):
        repo = tmp_path / 'sample_repo'
        repo.mkdir()

        def _git(*args: str) -> None:
            p = subprocess.run(
                ['git', *args],
                cwd=str(repo),
                capture_output=True,
                text=True,
                check=False,
                shell=False,
            )
            assert p.returncode == 0, f'git {args} failed: {p.stderr}'

        _git('init')
        _git('config', 'user.email', 'test@example.com')
        _git('config', 'user.name', 'Test Bot')

        schema_file = repo / 'schema.sql'
        schema_file.write_text(
            'CREATE TABLE users (id INT PRIMARY KEY, email VARCHAR(120) NOT NULL);\n'
            'CREATE TABLE sessions (id INT PRIMARY KEY, user_id INT REFERENCES users(id));\n',
            encoding='utf-8',
        )
        _git('add', 'schema.sql')
        _git('commit', '-m', 'v1 schema')

        schema_file.write_text(
            'CREATE TABLE users (id INT PRIMARY KEY, email VARCHAR(255) UNIQUE NOT NULL, role VARCHAR(32));\n'
            'CREATE TABLE api_keys (id INT PRIMARY KEY, user_id INT NOT NULL REFERENCES users(id));\n',
            encoding='utf-8',
        )
        _git('add', 'schema.sql')
        _git('commit', '-m', 'v2 schema')

        rev_a, rev_b, rel_path = VD.parse_git_diff_arg('HEAD~1..HEAD:schema.sql')
        assert (rev_a, rev_b, rel_path) == ('HEAD~1', 'HEAD', 'schema.sql')

        res = VD.diff_git(rev_a, rev_b, rel_path, repo_dir=repo)
        s = res.summary
        assert s.added_nodes == 1     # api_keys
        assert s.removed_nodes == 1   # sessions
        assert s.modified_nodes == 1  # users
        assert s.added_edges == 1     # users -> api_keys
        assert s.removed_edges == 1   # users -> sessions
        assert 'HEAD~1..HEAD' in res.spec['title']

        _assert_diff_spec_valid(res.spec)


# ═══════════════════════════ 6. SECURITY HARDENING TESTS ═══════════════════════════

class TestDiffGitSecurity:
    @pytest.mark.parametrize('bad_ref', [
        '--upload-pack=touch /tmp/pwn',
        '-flag',
        '-n',
        '--exec=id',
        'main\x00HEAD',
        'main\nHEAD',
        'main\rHEAD',
        'main:schema.sql',
        'main..HEAD',
        '$(whoami)',
        '`id`',
        'main; rm -rf /',
        'main HEAD',
        '',
        'ref.lock',
        'HEAD@{1}',
    ])
    def test_diff_git_rejects_malicious_refs(self, bad_ref, tmp_path):
        with pytest.raises(ValueError):
            VD.diff_git(bad_ref, 'HEAD', 'schema.sql', repo_dir=tmp_path)
        with pytest.raises(ValueError):
            VD.diff_git('HEAD~1', bad_ref, 'schema.sql', repo_dir=tmp_path)

    @pytest.mark.parametrize('bad_path', [
        '../etc/passwd',
        'dir/../../etc/passwd',
        '/etc/passwd',
        '-flag.sql',
        '--option',
        'schema.sql\x00.txt',
        'schema\n.sql',
        'sub\\..\\secret.yml',
        'C:secret.yml',
        '',
        '.',
        '..',
    ])
    def test_diff_git_rejects_malicious_paths(self, bad_path, tmp_path):
        with pytest.raises(ValueError):
            VD.diff_git('HEAD~1', 'HEAD', bad_path, repo_dir=tmp_path)

    def test_diff_git_never_uses_shell_true(self, monkeypatch, tmp_path):
        calls: list[dict] = []

        def fake_run(cmd, **kwargs):
            calls.append({'cmd': cmd, 'kwargs': kwargs})
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout='CREATE TABLE t (id INT PRIMARY KEY);\n',
                stderr='',
            )

        monkeypatch.setattr(subprocess, 'run', fake_run)
        VD.diff_git('HEAD~1', 'HEAD', 'db/schema.sql', repo_dir=tmp_path)
        assert len(calls) == 2
        for c in calls:
            assert c['kwargs'].get('shell') is False
            assert c['cmd'][0] == 'git' and c['cmd'][1] == 'show'
        assert calls[0]['cmd'][2] == 'HEAD~1:db/schema.sql'
        assert calls[1]['cmd'][2] == 'HEAD:db/schema.sql'


# ═══════════════════════════ 7. SHORTHAND PARSER & MARKDOWN SUMMARY ═══════════════════════════

class TestParseGitArgAndMarkdown:
    def test_parse_git_diff_arg_valid_and_invalid(self):
        assert VD.parse_git_diff_arg('main..HEAD:docker-compose.yml') == ('main', 'HEAD', 'docker-compose.yml')
        assert VD.parse_git_diff_arg('v1.0.0..v2.0.0:infra/k8s/deploy.yaml') == ('v1.0.0', 'v2.0.0', 'infra/k8s/deploy.yaml')
        assert VD.parse_git_diff_arg('origin/main...feature/api-v2:db/schema.sql') == (
            'origin/main', 'feature/api-v2', 'db/schema.sql',
        )

        for bad in (
            '',
            'no-colon-here',
            'main:docker-compose.yml',
            '..HEAD:docker-compose.yml',
            'main..:docker-compose.yml',
            '-bad..HEAD:docker-compose.yml',
            'main..HEAD:../etc/passwd',
            'main..HEAD:a.yml\x00',
        ):
            with pytest.raises(ValueError):
                VD.parse_git_diff_arg(bad)

    def test_summary_format_markdown_and_to_dict(self):
        old_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'python', 'id': 'api', 'text': 'API | Core', 'sub': 'v1'},
                {'t': 'node', 'preset': 'rabbitmq', 'id': 'mq', 'text': 'Queue'},
                {'t': 'arrow', 'from': 'api', 'to': 'mq', 'text': 'send'},
            ],
        }
        new_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'python', 'id': 'api', 'text': 'API | Core', 'sub': 'v2'},
                {'t': 'node', 'preset': 'kafka', 'id': 'stream', 'text': 'Kafka'},
                {'t': 'arrow', 'from': 'api', 'to': 'stream', 'text': 'publish'},
            ],
        }
        res = VD.diff_specs(old_spec, new_spec)
        md = res.summary.format_markdown()
        assert '### Architecture Diff' in md
        assert '**Nodes:** `+1` added, `-1` removed, `~1` modified' in md
        assert '**Edges:** `+1` added, `-1` removed, `~0` modified' in md
        assert '| Status | ID | Label | Details |' in md
        assert '`stream`' in md
        assert '`mq`' in md
        assert '`api`' in md
        # Pipe character in label escaped so markdown table remains valid
        assert 'API \\| Core' in md
        assert '`api` → `stream`' in md

        d = res.summary.to_dict()
        assert d['hasChanges'] is True
        assert d['nodes'] == {'added': 1, 'removed': 1, 'modified': 1, 'unchanged': 0}
        assert d['edges'] == {'added': 1, 'removed': 1, 'modified': 0, 'unchanged': 0}
        assert len(d['nodeChanges']) == 3
        assert len(d['edgeChanges']) == 2

        # Identical specs markdown
        same = VD.diff_specs(new_spec, new_spec)
        md_same = same.summary.format_markdown('No-Op Diff')
        assert '### No-Op Diff' in md_same
        assert 'No architectural changes detected.' in md_same


# ═══════════════════════════ 8. REAL CHROMIUM E2E RENDER TEST ═══════════════════════════

@pytest.mark.slow
def test_diff_diagram_renders_clean_in_chromium_with_zero_audit_violations(tmp_path):
    """End-to-end Chromium render of an Architecture Diff diagram -> SVG + light/dark PNG + T.audit == []."""
    old_spec = {
        'title': 'Shop Platform',
        'strategy': 'architecture',
        'layout': 'dag-lr',
        'elements': [
            {'t': 'frame', 'id': 'vpc', 'title': 'App VPC', 'contains': ['api', 'db', 'mq'], 'color': 'l4'},
            {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'API Gateway'},
            {'t': 'node', 'preset': 'python', 'id': 'api', 'text': 'Shop API', 'sub': 'v1.0'},
            {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Postgres DB'},
            {'t': 'node', 'preset': 'rabbitmq', 'id': 'mq', 'text': 'Legacy MQ'},
            {'t': 'arrow', 'from': 'gw', 'to': 'api', 'text': 'HTTP'},
            {'t': 'arrow', 'from': 'api', 'to': 'db', 'text': 'SQL'},
            {'t': 'arrow', 'from': 'api', 'to': 'mq', 'text': 'publish'},
        ],
    }
    new_spec = {
        'title': 'Shop Platform',
        'strategy': 'architecture',
        'layout': 'dag-lr',
        'elements': [
            {'t': 'frame', 'id': 'vpc', 'title': 'App VPC', 'contains': ['api', 'db', 'cache'], 'color': 'l4'},
            {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'API Gateway'},
            {'t': 'node', 'preset': 'python', 'id': 'api', 'text': 'Shop API', 'sub': 'v2.0'},
            {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Postgres DB'},
            {'t': 'node', 'preset': 'redis', 'id': 'cache', 'text': 'Redis Cache'},
            {'t': 'arrow', 'from': 'gw', 'to': 'api', 'text': 'gRPC'},
            {'t': 'arrow', 'from': 'api', 'to': 'db', 'text': 'SQL'},
            {'t': 'arrow', 'from': 'api', 'to': 'cache', 'text': 'GET/SET'},
        ],
    }

    diff_res = VD.diff_specs(old_spec, new_spec)
    out_dir = tmp_path / 'diff_render_out'
    render_res = ve.render_spec(diff_res.spec, out_dir, name='arch-diff', quiet=True)
    assert render_res['ok'] is True, f"render failed: errors={render_res.get('errors')} warnings={render_res.get('warnings')}"

    svg_path = out_dir / 'arch-diff.svg'
    exca_path = out_dir / 'arch-diff.excalidraw'
    light_png = out_dir / 'arch-diff-light.png'
    dark_png = out_dir / 'arch-diff-dark.png'

    assert svg_path.is_file()
    assert exca_path.is_file()
    assert light_png.is_file()
    assert dark_png.is_file()

    svg_text = svg_path.read_text(encoding='utf-8')
    assert T.audit(svg_text) == [], f'T.audit(svg) violations: {T.audit(svg_text)}'

    lw, lh = _png_dimensions(light_png)
    dw, dh = _png_dimensions(dark_png)
    assert lw > 100 and lh > 100
    assert dw > 100 and dh > 100
