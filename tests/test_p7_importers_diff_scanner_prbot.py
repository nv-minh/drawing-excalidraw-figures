"""Regression tests for Track T1 (Phase P7): Importers, Diff, Scanner, PR Bot & Markdown Sync.

Covers:
  - `ve_importers_infra.py`: unified `ve_yaml` delegation, O(N) HCL heredoc stripping
    (`hcl_50kb_heredoc_stress_ms`), Terraform HCL unbalanced heredocs (`bug_19`),
    Terraform JSON `count`/`for_each` multi-segment module normalization (`bug_20`).
  - `ve_importers.py`: unified `ve_yaml` Compose anchor merges (`bug_23`), input size &
    nesting DoS caps, precompiled SQL column scanner, Mermaid frontmatter / subgraph
    edge mapping / delimiter stack / async & bidirectional sequence arrows / `%%`
    preservation (`bug_22`), PostgreSQL `#-`/`#>`/`##` SQL comment exemption.
  - `ve_diff.py`: container-connected edges (`bug_24`), git `extends` recursive
    resolution + repo-root confinement & cycle/depth guards.
  - `ve_scanner.py`: `ve_fs_guard` symlink bypass (`sec_04`), unified `ve_yaml` Compose
    overview extraction, overview multi-gateway / secondary-backend / multi-queue wiring,
    K8s `CronJob` pod template extraction, self-contained custom palette embedding.
  - `ve_pr_bot.py`: `ve_fs_guard` symlink bypass (`sec_03`), smart K8s manifest filtering
    (`bug_16`) & resolved `fmt` forwarding, O(N*M) DP glob matcher backtracking immunity,
    `run_docs_check` `root_dir` confinement.
  - `ve_sync_md.py`: comma-separated directive attrs (`bug_18`), `root_dir` confinement
    across directive/spec palettes, `extends`, `source`, `assets_dir`, symlinked Markdown
    rejection, and atomic nofollow writeback (`sec_11`).
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import time
from typing import Any

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / 'scripts'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ve_core as VC  # noqa: E402
import ve_diff as VD  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_importers_infra as VII  # noqa: E402
import ve_pr_bot as VPB  # noqa: E402
import ve_scanner as VSC  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_sync_md as VSM  # noqa: E402
import ve_yaml as VY  # noqa: E402


def _git(repo: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(
        ['git', *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(path: pathlib.Path) -> pathlib.Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, 'init', '-q')
    _git(path, 'config', 'user.email', 'test@example.com')
    _git(path, 'config', 'user.name', 'Test User')
    return path


def _commit_all(repo: pathlib.Path, msg: str) -> str:
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', msg)
    return _git(repo, 'rev-parse', 'HEAD')


# ═══════════════════════════ 1. ve_importers_infra.py ═══════════════════════════

class TestImportersInfraP7:
    def test_unified_yaml_delegation_and_reexports(self):
        assert VII.MAX_INPUT_BYTES == VY.MAX_INPUT_BYTES
        assert VII.MAX_YAML_DEPTH == VY.MAX_YAML_DEPTH
        assert VII.MAX_ALIAS_NODES == VY.MAX_ALIAS_NODES
        assert VII.YAMLParseError is VY.YAMLParseError

        yml = (
            'base: &base\n'
            '  image: postgres:16\n'
            '  replicas: 2\n'
            'item:\n'
            '  <<: *base\n'
            '  name: db\n'
        )
        doc = VII.parse_yaml(yml)
        assert doc['item']['image'] == 'postgres:16'
        assert doc['item']['replicas'] == 2
        assert doc['item']['name'] == 'db'
        assert VII.parse_yaml_documents('a: 1\n---\nb: 2\n') == [{'a': 1}, {'b': 2}]

    def test_hcl_50kb_heredoc_stress_is_linear(self):
        payload = '<<' * 25_000
        t0 = time.perf_counter()
        out = VII._strip_hcl_comments(payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert out == payload
        assert elapsed_ms < 250.0, f'HCL comment stripper took too long ({elapsed_ms:.1f}ms)'

    def test_bug_19_tf_hcl_unbalanced_heredoc_and_interpolations(self):
        hcl = (
            'resource "aws_instance" "web" {\n'
            '  ami           = "ami-123456"\n'
            '  instance_type = "t3.micro"\n'
            '  user_data = <<-EOF\n'
            '    echo "{"\n'
            "    echo '{'\n"
            '    echo "}"\n'
            '    engine = "mysql"\n'
            '    DB_HOST=${aws_db_instance.db.endpoint}\n'
            '    ESCAPED=$${aws_s3_bucket.fake.id}\n'
            '  EOF\n'
            '}\n'
            'resource "aws_db_instance" "db" {\n'
            '  engine = "postgres"\n'
            '}\n'
        )
        spec = VII.import_terraform(hcl)
        errs, _ = VS.validate_spec(spec, VC, strict_keys=True)
        assert errs == []
        ids = {e.get('id') for e in spec['elements'] if e.get('t') != 'arrow'}
        assert any('web' in str(i) for i in ids)
        assert any('db' in str(i) for i in ids)
        # Interpolation inside heredoc still yields web -> db edge
        arrows = [(e['from'], e['to']) for e in spec['elements'] if e.get('t') == 'arrow']
        assert any('web' in src and 'db' in dst for src, dst in arrows)
        # Heredoc-only line `engine = "mysql"` must not spoof aws_instance attrs
        resources, _edges = VII._parse_terraform_hcl(hcl)
        assert 'engine' not in resources['aws_instance.web']['attrs']

    def test_bug_20_tf_json_count_and_for_each_module_normalization(self):
        assert VII._tf_normalize_addr('module.net[0].aws_subnet.priv') == 'module.net.aws_subnet.priv'
        assert VII._tf_normalize_addr('module.net["prod.us"].aws_subnet.priv["a.b"]') == 'module.net.aws_subnet.priv'
        assert VII._tf_normalize_addr('module.a[0].module.b["k"].aws_instance.web[2]') == 'module.a.module.b.aws_instance.web'

        tf_json = json.dumps({
            'values': {
                'root_module': {
                    'child_modules': [
                        {
                            'address': 'module.net[0]',
                            'resources': [
                                {
                                    'address': 'module.net[0].aws_vpc.main',
                                    'type': 'aws_vpc',
                                    'name': 'main',
                                    'values': {'id': 'vpc-1111', 'cidr_block': '10.0.0.0/16'},
                                },
                                {
                                    'address': 'module.net[0].aws_subnet.priv[0]',
                                    'type': 'aws_subnet',
                                    'name': 'priv',
                                    'values': {'id': 'subnet-0001', 'vpc_id': 'vpc-1111', 'cidr_block': '10.0.1.0/24'},
                                },
                                {
                                    'address': 'module.net[0].aws_subnet.priv[1]',
                                    'type': 'aws_subnet',
                                    'name': 'priv',
                                    'values': {'id': 'subnet-0002', 'vpc_id': 'vpc-1111', 'cidr_block': '10.0.2.0/24'},
                                },
                                {
                                    'address': 'module.net[0].aws_instance.app[0]',
                                    'type': 'aws_instance',
                                    'name': 'app',
                                    'values': {'id': 'i-0001', 'subnet_id': 'subnet-0002'},
                                },
                            ],
                        },
                    ],
                },
            },
            'configuration': {
                'root_module': {
                    'module_calls': {
                        'net': {
                            'module': {
                                'resources': [
                                    {
                                        'address': 'aws_vpc.main',
                                        'type': 'aws_vpc',
                                        'name': 'main',
                                        'expressions': {},
                                    },
                                    {
                                        'address': 'aws_subnet.priv',
                                        'type': 'aws_subnet',
                                        'name': 'priv',
                                        'expressions': {'vpc_id': {'references': ['aws_vpc.main.id']}},
                                    },
                                    {
                                        'address': 'aws_instance.app',
                                        'type': 'aws_instance',
                                        'name': 'app',
                                        'expressions': {'subnet_id': {'references': ['aws_subnet.priv.id']}},
                                    },
                                ],
                            },
                        },
                    },
                },
            },
        })
        spec = VII.import_terraform(tf_json)
        errs, _ = VS.validate_spec(spec, VC, strict_keys=True)
        assert errs == []
        # Single app node inside a single subnet frame inside a single VPC cloudzone (zero duplicates)
        app_nodes = [
            e for e in spec['elements']
            if e.get('t') not in ('arrow', 'frame', 'cloudzone') and 'app' in str(e.get('id', '')).lower()
        ]
        assert len(app_nodes) == 1
        subnet_frames = [e for e in spec['elements'] if e.get('t') == 'frame']
        vpc_zones = [e for e in spec['elements'] if e.get('t') == 'cloudzone']
        assert len(subnet_frames) == 1
        assert len(vpc_zones) == 1
        assert app_nodes[0]['id'] in subnet_frames[0].get('contains', [])
        assert subnet_frames[0]['id'] in vpc_zones[0].get('contains', [])


# ═══════════════════════════ 2. ve_importers.py ═══════════════════════════

class TestImportersCoreP7:
    def test_bug_23_compose_yaml_anchor_merge_and_multiline_flow(self):
        comp_yaml = (
            'x-common: &common\n'
            '  image: postgres:16\n'
            '  networks:\n'
            '    - backend\n'
            'services:\n'
            '  worker:\n'
            '    <<: *common\n'
            '    ports: [\n'
            '      "5432:5432"\n'
            '    ]\n'
        )
        spec = VI.import_compose(comp_yaml)
        errs, _ = VS.validate_spec(spec, VC, strict_keys=True)
        assert errs == []
        worker = next(e for e in spec['elements'] if e.get('id') == 'worker')
        assert worker.get('preset') == 'postgres'
        assert any(t.get('text') == ':5432' for t in worker.get('tags', []))

    def test_importers_enforce_dos_size_and_depth_caps(self, monkeypatch):
        monkeypatch.setattr(VI, 'MAX_INPUT_BYTES', 256)
        big = 'a' * 300
        with pytest.raises(ValueError, match='maximum allowed size'):
            VI.import_mermaid(big)
        with pytest.raises(ValueError, match='maximum allowed size'):
            VI.import_compose(big)
        with pytest.raises(ValueError, match='maximum allowed size'):
            VI.import_sql(big)
        monkeypatch.setattr(VI, 'MAX_INPUT_BYTES', VY.MAX_INPUT_BYTES)

        # Deeply nested Mermaid subgraphs (> 64) rejected
        deep_mmd = 'flowchart LR\n' + '\n'.join(f'subgraph s{i}' for i in range(70)) + '\nA[Hi]\n' + 'end\n' * 70
        with pytest.raises(ValueError, match='depth'):
            VI.import_mermaid(deep_mmd)

        # Deeply nested Mermaid sequence fragments (> 64) rejected
        deep_seq = 'sequenceDiagram\n' + '\n'.join(f'opt o{i}' for i in range(70)) + '\nA->>B: hi\n' + 'end\n' * 70
        with pytest.raises(ValueError, match='depth'):
            VI.import_mermaid(deep_seq)

        # Billion laughs via import_compose rejected quickly by ve_yaml
        lines = ['a: &a ["x", "x", "x", "x", "x", "x", "x", "x", "x"]']
        prev = 'a'
        for ch in 'bcdefghijklmno':
            lines.append(f'{ch}: &{ch} [' + ', '.join(f'*{prev}' for _ in range(9)) + ']')
            prev = ch
        with pytest.raises(ValueError, match='budget'):
            VI.import_compose('\n'.join(lines) + '\n')

    def test_bug_22_mermaid_frontmatter_delimiter_stack_subgraph_and_sequence(self):
        mmd_flow = (
            '---\n'
            'title: Checkout\n'
            '---\n'
            'flowchart LR\n'
            '  A[1) Init; Step] --> B[Pay]\n'
            '  client[Client] --> backend\n'
            '  subgraph backend[Backend]\n'
            '    S1[API]\n'
            '  end\n'
            '  backend --> db[(Postgres)]\n'
        )
        assert VI.detect_format(mmd_flow) == 'mermaid'
        spec = VI.import_mermaid(mmd_flow)
        errs, _ = VS.validate_spec(spec, VC, strict_keys=True)
        assert errs == []
        VC.dung(spec['elements'], ctx=VC.RenderContext.from_spec(spec))

        assert spec['title'] == 'Checkout'
        ids = {e.get('id') for e in spec['elements'] if e.get('id')}
        assert 'title' not in ids
        assert 'flowchart' not in ids
        node_a = next(e for e in spec['elements'] if e.get('id') == 'A')
        assert 'Init; Step' in node_a['text']
        assert 'Step' not in ids

        sg_frame = next(e for e in spec['elements'] if e.get('t') == 'frame' and 'backend' in e['id'])
        sg_id = sg_frame['id']
        arrows = [(e['from'], e['to']) for e in spec['elements'] if e.get('t') == 'arrow']
        assert ('client', sg_id) in arrows
        assert (sg_id, 'db') in arrows
        assert not any(e.get('t') != 'frame' and e.get('id') == 'backend' for e in spec['elements'])

        # Explicit title overrides frontmatter title
        spec_override = VI.import_mermaid(mmd_flow, title='Override')
        assert spec_override['title'] == 'Override'

        # Sequence diagram: solid async, dashed async, bidirectional arrows, and `%%` preservation in text
        mmd_seq = (
            'sequenceDiagram\n'
            '  %% leading comment\n'
            '  participant A as Client %% inline comment before colon\n'
            '  A -) B: 100%% ready\n'
            '  A --) B: async dashed\n'
            '  A <<->> B: sync bidir\n'
            '  A <<-->> B: dashed bidir\n'
        )
        seq_spec = VI.import_mermaid(mmd_seq)
        errs_s, _ = VS.validate_spec(seq_spec, VC, strict_keys=True)
        assert errs_s == []
        VC.dung(seq_spec['elements'], ctx=VC.RenderContext.from_spec(seq_spec))

        msgs = seq_spec['elements'][0]['messages']
        assert len(msgs) == 4
        assert msgs[0]['text'] == '100%% ready'
        assert msgs[0]['async'] is True and msgs[0]['dashed'] is False
        assert msgs[1]['async'] is True and msgs[1]['dashed'] is True
        assert msgs[2].get('both') is True and not msgs[2].get('dashed')
        assert msgs[3].get('both') is True and msgs[3].get('dashed') is True

    def test_sql_postgres_jsonb_hash_minus_and_precompiled_column_scan(self):
        ddl = (
            '# MySQL full-line comment\n'
            'CREATE TABLE events (\n'
            '  id BIGINT PRIMARY KEY, # trailing MySQL comment\n'
            "  payload JSONB NOT NULL CHECK ((payload #- '{secret}') IS NOT NULL AND (payload #> '{meta}') IS NOT NULL),\n"
            '  user_id BIGINT REFERENCES users(id)\n'
            ');\n'
            'CREATE TABLE users (\n'
            '  id BIGINT PRIMARY KEY,\n'
            '  email CHARACTER VARYING(255) NOT NULL UNIQUE\n'
            ');\n'
        )
        spec = VI.import_sql(ddl)
        errs, _ = VS.validate_spec(spec, VC, strict_keys=True)
        assert errs == []
        entities = {e['name']: e for e in spec['elements'] if e.get('t') == 'entity'}
        assert 'events' in entities and 'users' in entities
        # `user_id` after `payload #- '{secret}'` must NOT be swallowed as a MySQL comment!
        ev_fields = ' '.join(entities['events']['fields'])
        assert 'payload' in ev_fields
        assert 'user_id' in ev_fields
        arrows = [(e['from'], e['to']) for e in spec['elements'] if e.get('t') == 'arrow']
        assert len(arrows) == 1


# ═══════════════════════════ 3. ve_diff.py ═══════════════════════════

class TestDiffP7:
    def test_bug_24_diff_preserves_container_connected_edges(self):
        old_spec = {
            'elements': [
                {'t': 'box', 'id': 'client', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'Client'},
                {'t': 'box', 'id': 's1', 'x': 240, 'y': 20, 'w': 100, 'h': 50, 'text': 'Svc 1'},
                {'t': 'frame', 'id': 'vpc', 'contains': ['s1'], 'text': 'VPC'},
                {'t': 'arrow', 'from': 'client', 'to': 'vpc', 'text': 'ingress'},
            ],
        }
        new_spec = {
            'elements': [
                {'t': 'box', 'id': 'client', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'Client'},
                {'t': 'box', 'id': 's1', 'x': 240, 'y': 20, 'w': 100, 'h': 50, 'text': 'Svc 1'},
                {'t': 'box', 'id': 's2', 'x': 240, 'y': 100, 'w': 100, 'h': 50, 'text': 'Svc 2'},
                {'t': 'frame', 'id': 'vpc', 'contains': ['s1', 's2'], 'text': 'VPC'},
                {'t': 'arrow', 'from': 'client', 'to': 'vpc', 'text': 'ingress'},
            ],
        }
        res = VD.diff_specs(old_spec, new_spec)
        errs, _ = VS.validate_spec(res.spec, VC, strict_keys=True)
        assert errs == []
        VC.dung(res.spec['elements'], ctx=VC.RenderContext.from_spec(res.spec))
        arrows = [(e['from'], e['to']) for e in res.spec['elements'] if e.get('t') == 'arrow']
        assert ('client', 'vpc') in arrows

        # Also test hide_unchanged=True when an edge to a cloudzone is added
        old_cz = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'gw', 'text': 'GW'},
                {'t': 'box', 'id': 'svc', 'text': 'Svc'},
                {'t': 'cloudzone', 'id': 'cz', 'zone': 'aws-vpc', 'title': 'Prod VPC', 'contains': ['svc']},
            ],
        }
        new_cz = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'gw', 'text': 'GW'},
                {'t': 'box', 'id': 'svc', 'text': 'Svc'},
                {'t': 'cloudzone', 'id': 'cz', 'zone': 'aws-vpc', 'title': 'Prod VPC', 'contains': ['svc']},
                {'t': 'arrow', 'from': 'gw', 'to': 'cz', 'text': 'HTTPS'},
            ],
        }
        res_hide = VD.diff_specs(old_cz, new_cz, hide_unchanged=True)
        errs_h, _ = VS.validate_spec(res_hide.spec, VC, strict_keys=True)
        assert errs_h == []
        VC.dung(res_hide.spec['elements'], ctx=VC.RenderContext.from_spec(res_hide.spec))
        assert res_hide.summary.added_edges == 1
        assert any(e.get('t') == 'arrow' and e['from'] == 'gw' and e['to'] == 'cz' for e in res_hide.spec['elements'])

    def test_diff_git_resolves_extends_and_blocks_escapes_and_cycles(self, tmp_path):
        repo = _init_repo(tmp_path / 'repo')
        (repo / 'shared').mkdir()
        (repo / 'diagrams').mkdir()
        (repo / 'shared' / 'base.json').write_text(json.dumps({
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'api', 'text': 'API'},
                {'t': 'box', 'id': 'legacy', 'text': 'Legacy'},
            ],
        }), encoding='utf-8')
        (repo / 'diagrams' / 'app.json').write_text(json.dumps({
            'extends': '../shared/base.json',
            'elements': [
                {'t': 'box', 'id': 'db', 'text': 'Postgres'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
            ],
        }), encoding='utf-8')
        rev1 = _commit_all(repo, 'v1')

        # v2 removes `legacy` and adds `cache`
        (repo / 'diagrams' / 'app.json').write_text(json.dumps({
            'extends': '../shared/base.json',
            'remove': ['legacy'],
            'elements': [
                {'t': 'box', 'id': 'db', 'text': 'Postgres'},
                {'t': 'box', 'id': 'cache', 'text': 'Redis'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
                {'t': 'arrow', 'from': 'api', 'to': 'cache'},
            ],
        }), encoding='utf-8')
        rev2 = _commit_all(repo, 'v2')

        res = VD.diff_git(rev1, rev2, 'diagrams/app.json', repo_dir=repo)
        assert res.summary.added_nodes == 1
        assert res.summary.removed_nodes == 1
        assert res.summary.unchanged_nodes == 2  # api + db inherited & preserved!
        node_status = {nc.id: nc.status for nc in res.summary.node_changes}
        assert node_status == {'api': 'unchanged', 'db': 'unchanged', 'cache': 'added', 'legacy': 'removed'}

        # Escape above repo root must be rejected
        (repo / 'diagrams' / 'escape.json').write_text(json.dumps({
            'extends': '../../etc/passwd',
            'elements': [],
        }), encoding='utf-8')
        # Circular extends must be rejected
        (repo / 'diagrams' / 'cyc_a.json').write_text(json.dumps({'extends': 'cyc_b.json', 'elements': []}), encoding='utf-8')
        (repo / 'diagrams' / 'cyc_b.json').write_text(json.dumps({'extends': 'cyc_a.json', 'elements': []}), encoding='utf-8')
        rev3 = _commit_all(repo, 'v3')

        with pytest.raises(ValueError, match='parent traversal|forbidden|Unsafe'):
            VD.diff_git(rev3, rev3, 'diagrams/escape.json', repo_dir=repo)
        with pytest.raises(ValueError, match='Circular extends'):
            VD.diff_git(rev3, rev3, 'diagrams/cyc_a.json', repo_dir=repo)


# ═══════════════════════════ 4. ve_scanner.py ═══════════════════════════

class TestScannerP7:
    def test_sec_04_scanner_rejects_missing_dotdot_symlink_bypass(self, tmp_path):
        outside = tmp_path / 'outside'
        outside.mkdir()
        link = tmp_path / 'link'
        link.symlink_to(outside)
        bypass = tmp_path / 'missing' / '..' / 'link' / 'child'
        with pytest.raises(ValueError, match='symlink'):
            VSC._validate_out_dir_no_symlinks(bypass)

    def test_scanner_compose_anchor_and_k8s_cronjob_extraction(self):
        comp = (
            'x-db: &db\n'
            '  image: postgres:16\n'
            'services:\n'
            '  primary:\n'
            '    <<: *db\n'
        )
        svcs = VSC._extract_compose_overview_services(comp, 'docker-compose.yml')
        assert len(svcs) == 1
        assert svcs[0]['name'] == 'primary'
        assert svcs[0]['preset'] == 'postgres'

        cron_yml = (
            'apiVersion: batch/v1\n'
            'kind: CronJob\n'
            'metadata:\n'
            '  name: nightly-backup\n'
            'spec:\n'
            '  schedule: "0 2 * * *"\n'
            '  jobTemplate:\n'
            '    spec:\n'
            '      template:\n'
            '        spec:\n'
            '          containers:\n'
            '            - name: pg-dump\n'
            '              image: postgres:16-alpine\n'
        )
        k8s_svcs = VSC._extract_k8s_overview_services(cron_yml, 'k8s/backup.yaml')
        assert len(k8s_svcs) == 1
        assert k8s_svcs[0]['name'] == 'nightly-backup'
        assert k8s_svcs[0]['preset'] == 'postgres'

    def test_scanner_overview_wires_all_gateways_secondary_backends_and_all_queues(self):
        # Case A: multiple gateways + multiple queues + worker
        inv_a = VSC.RepoInventory(
            repo_root=pathlib.Path('/tmp/multi-gw'),
            repo_name='multi-gw',
            services=[
                {'name': 'Web UI', 'preset': 'browser', 'role': 'client', 'source': 'pkg'},
                {'name': 'Nginx GW', 'preset': 'nginx', 'role': 'gateway', 'source': 'k8s'},
                {'name': 'Kong GW', 'preset': 'kong', 'role': 'gateway', 'source': 'k8s'},
                {'name': 'API', 'preset': 'fastapi', 'role': 'backend', 'source': 'app'},
                {'name': 'Kafka', 'preset': 'kafka', 'role': 'queue', 'source': 'compose'},
                {'name': 'RabbitMQ', 'preset': 'rabbitmq', 'role': 'queue', 'source': 'compose'},
                {'name': 'Worker', 'preset': 'celery', 'role': 'worker', 'source': 'app'},
                {'name': 'Postgres', 'preset': 'postgres', 'role': 'database', 'source': 'compose'},
            ],
        )
        ov_a = VSC._build_overview_spec(inv_a)
        errs_a, _ = VS.validate_spec(ov_a, VC, strict_keys=True)
        assert errs_a == []
        edges_a = {(e['from'], e['to']) for e in ov_a['elements'] if e.get('t') == 'arrow'}
        ids_by_text_a = {e.get('text'): e['id'] for e in ov_a['elements'] if e.get('id') and e.get('text')}
        web_id = ids_by_text_a['Web UI']
        gw1_id = ids_by_text_a['Nginx GW']
        gw2_id = ids_by_text_a['Kong GW']
        q1_id = ids_by_text_a['Kafka']
        q2_id = ids_by_text_a['RabbitMQ']
        wrk_id = ids_by_text_a['Worker']
        # Client wired to ALL gateways
        assert (web_id, gw1_id) in edges_a
        assert (web_id, gw2_id) in edges_a
        # Worker wired from ALL queues
        assert (q1_id, wrk_id) in edges_a
        assert (q2_id, wrk_id) in edges_a

        # Case B: client + 2 backends + runtime target (no gateways) -> client wired to backend_ids[1] too!
        inv_b = VSC.RepoInventory(
            repo_root=pathlib.Path('/tmp/multi-be'),
            repo_name='multi-be',
            detected_tech=[
                {'name': 'CLI', 'preset': 'terminal', 'role': 'client', 'source': 'bin'},
                {'name': 'Core API', 'preset': 'fastapi', 'role': 'backend', 'source': 'app'},
                {'name': 'Billing API', 'preset': 'express', 'role': 'backend', 'source': 'app'},
                {'name': 'Playwright', 'preset': 'browser', 'role': 'runtime', 'source': 'pkg'},
            ],
        )
        ov_b = VSC._build_overview_spec(inv_b)
        edges_b = {(e['from'], e['to']) for e in ov_b['elements'] if e.get('t') == 'arrow'}
        ids_by_text_b = {e.get('text'): e['id'] for e in ov_b['elements'] if e.get('id') and e.get('text')}
        assert (ids_by_text_b['CLI'], ids_by_text_b['Core API']) in edges_b
        assert (ids_by_text_b['CLI'], ids_by_text_b['Billing API']) in edges_b

    def test_write_scan_pack_embeds_custom_palette_file_dict(self, tmp_path):
        pal_file = tmp_path / 'brand-pal.json'
        pal_file.write_text(json.dumps({
            'tokens': {'l4': ['#112233', '#99bbff']},
        }), encoding='utf-8')
        scan_res = VSC.ScanResult(
            inventory=VSC.RepoInventory(repo_root=tmp_path, repo_name='demo'),
            diagrams={
                'overview': {
                    'title': 'Demo',
                    'layout': 'dag-lr',
                    'elements': [{'t': 'box', 'id': 'a', 'text': 'A'}],
                },
            },
        )
        out_dir = tmp_path / 'pack'
        written = VSC.write_scan_pack(scan_res, out_dir, render=False, palette=pal_file)
        saved_spec = json.loads(pathlib.Path(written['specs']['overview']).read_text(encoding='utf-8'))
        # Custom palette file is embedded as a self-contained dict, NOT a broken relative path
        assert isinstance(saved_spec['palette'], dict)
        assert saved_spec['palette']['tokens']['l4'] == ['#112233', '#99bbff']
        # Even after deleting the original palette file, the saved spec validates & builds cleanly
        pal_file.unlink()
        errs, _ = VS.validate_spec(saved_spec, VC, strict_keys=True)
        assert errs == []
        VC.RenderContext.from_spec(saved_spec, base_dir=out_dir)

        # Built-in palette name stays a clean string
        out_dir2 = tmp_path / 'pack2'
        written2 = VSC.write_scan_pack(scan_res, out_dir2, render=False, palette='ocean')
        saved2 = json.loads(pathlib.Path(written2['specs']['overview']).read_text(encoding='utf-8'))
        assert saved2['palette'] == 'ocean'


# ═══════════════════════════ 5. ve_pr_bot.py ═══════════════════════════

class TestPrBotP7:
    def test_sec_03_pr_bot_rejects_missing_dotdot_symlink_bypass(self, tmp_path):
        outside = tmp_path / 'outside'
        outside.mkdir()
        link = tmp_path / 'link'
        link.symlink_to(outside)
        bypass = tmp_path / 'missing' / '..' / 'link' / 'child'
        with pytest.raises(ValueError, match='symlink'):
            VPB._validate_no_symlink_path(bypass)

        # `_expand_md_paths` also rejects `<missing>/../link/doc.md`
        (outside / 'doc.md').write_text('# Hi\n', encoding='utf-8')
        warns: list[str] = []
        expanded = VPB._expand_md_paths('missing/../link/doc.md', repo_dir=tmp_path, warnings=warns)
        assert expanded == []
        assert any('symlink' in w.lower() for w in warns)

    def test_bug_16_pr_bot_filters_helm_kustomize_and_unsupported_k8s_kinds(self, tmp_path):
        repo = _init_repo(tmp_path / 'k8s-repo')
        (repo / 'README.md').write_text('init\n', encoding='utf-8')
        base_ref = _commit_all(repo, 'init')

        (repo / 'k8s').mkdir()
        (repo / 'k8s' / 'values.yaml').write_text('replicaCount: 2\n', encoding='utf-8')
        (repo / 'k8s' / 'values-prod.yaml').write_text('replicaCount: 5\n', encoding='utf-8')
        (repo / 'k8s' / 'Chart.yaml').write_text('apiVersion: v2\nname: demo\nversion: 0.1.0\n', encoding='utf-8')
        (repo / 'k8s' / 'kustomization.yaml').write_text(
            'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - deploy.yaml\n',
            encoding='utf-8',
        )
        (repo / 'k8s' / 'rbac.yaml').write_text(
            'apiVersion: rbac.authorization.k8s.io/v1\nkind: ClusterRole\nmetadata:\n  name: reader\n',
            encoding='utf-8',
        )
        head1 = _commit_all(repo, 'helm/kustomize/rbac only')
        assert VPB.find_changed_arch_files(base_ref, head1, repo_dir=repo) == []

        # Real Deployment manifest IS discovered cleanly
        (repo / 'k8s' / 'deploy.yaml').write_text(
            'apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\nspec:\n'
            '  template:\n    spec:\n      containers:\n        - name: api\n          image: nginx:1.27\n',
            encoding='utf-8',
        )
        head2 = _commit_all(repo, 'add real deployment')
        found = VPB.find_changed_arch_files(base_ref, head2, repo_dir=repo)
        assert [(f.path, f.fmt) for f in found] == [('k8s/deploy.yaml', 'k8s')]

    def test_pr_bot_linear_dp_glob_no_backtracking(self):
        # Classic catastrophic backtracking pattern for naive regex globs
        evil_pat = '*a' * 35 + '*b'
        evil_str = 'a' * 120 + 'c'
        t0 = time.perf_counter()
        assert VPB._glob_match(evil_str, evil_pat) is False
        assert VPB._glob_match('a' * 120 + 'b', evil_pat) is True
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms < 50.0, f'DP glob matcher too slow: {elapsed_ms:.2f}ms'

        # Verify glob semantics
        assert VPB._glob_match('k8s/app.yaml', 'k8s/**/*.yaml') is True
        assert VPB._glob_match('k8s/prod/eu/app.yaml', 'k8s/**/*.yaml') is True
        assert VPB._glob_match('k8s/prod/app.yml', 'k8s/**/*.yaml') is False
        assert VPB._glob_match('docs/a.md', 'docs/?.md') is True
        assert VPB._glob_match('docs/ab.md', 'docs/?.md') is False
        assert VPB._glob_match('schema.sql', '*.sql') is True
        assert VPB._glob_match('db/schema.sql', '*.sql') is False
        assert VPB._glob_match('a/x/y/b', 'a/**/b') is True
        assert VPB._glob_match('a/b', 'a/**/b') is True
        assert VPB._glob_match('a/xb', 'a/**/b') is False

    def test_pr_bot_docs_check_enforces_root_dir_confinement(self, tmp_path):
        outside = tmp_path / 'outside'
        outside.mkdir()
        (outside / 'pal.json').write_text(
            json.dumps({'name': 'evil', 'tokens': {'l4': ['#112233', '#aabbcc']}}),
            encoding='utf-8',
        )
        repo = tmp_path / 'repo'
        (repo / 'docs').mkdir(parents=True)
        (repo / 'docs' / 'guide.md').write_text(
            '# Guide\n\n'
            '```ve {name=fig1, palette=../../outside/pal.json}\n'
            '{"elements": [{"t": "box", "id": "a", "x": 0, "y": 0, "w": 100, "h": 50, "text": "A"}]}\n'
            '```\n',
            encoding='utf-8',
        )
        res = VPB.run_docs_check('docs/**/*.md', repo_dir=repo)
        assert res['ok'] is False
        assert res['errors'], 'Expected docs-check to reject palette escaping repo_dir'


# ═══════════════════════════ 6. ve_sync_md.py ═══════════════════════════

class TestSyncMdP7:
    def test_bug_18_parse_directive_attrs_handles_commas(self):
        assert VSM.parse_directive_attrs('{format=svg, style=clean}') == {
            'format': 'svg',
            'style': 'clean',
        }
        assert VSM.parse_directive_attrs('{format=svg,collapse,alt="a, b"}') == {
            'format': 'svg',
            'collapse': 'true',
            'alt': 'a, b',
        }
        assert VSM.parse_directive_attrs('{???, format=png, name=fig_1}') == {
            'format': 'png',
            'name': 'fig_1',
        }

    def test_sec_11_sync_md_root_dir_confinement_and_symlink_safety(self, tmp_path):
        sandbox = tmp_path / 'sandbox'
        sandbox.mkdir()
        outside = tmp_path / 'outside'
        outside.mkdir()
        (outside / 'pal.json').write_text(
            json.dumps({'name': 'evil', 'tokens': {'l4': ['#112233', '#aabbcc']}}),
            encoding='utf-8',
        )
        (outside / 'base.json').write_text(
            json.dumps({'elements': [{'t': 'box', 'id': 'b', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'B'}]}),
            encoding='utf-8',
        )
        (outside / 'secret.txt').write_text('top secret\n', encoding='utf-8')

        # 1. Directive palette escaping root_dir -> rejected
        md1 = sandbox / 'doc1.md'
        md1.write_text(
            '```ve {name=fig1, palette=../outside/pal.json}\n'
            '{"elements": [{"t": "box", "id": "a", "x": 0, "y": 0, "w": 100, "h": 50, "text": "A"}]}\n'
            '```\n',
            encoding='utf-8',
        )
        s1 = VSM.sync_markdown_files([md1], dry_run=True, root_dir=sandbox)
        assert s1.ok is False and len(s1.errors) >= 1

        # 2. Embedded JSON spec palette / extends / source escaping root_dir -> rejected
        for idx, body in enumerate((
            {'palette': '../outside/pal.json', 'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}]},
            {'extends': '../outside/base.json', 'elements': []},
            {'source': '../outside/secret.txt', 'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}]},
        ), start=2):
            md_i = sandbox / f'doc{idx}.md'
            md_i.write_text(f'```ve name=fig{idx}\n{json.dumps(body)}\n```\n', encoding='utf-8')
            si = VSM.sync_markdown_files([md_i], dry_run=True, root_dir=sandbox)
            assert si.ok is False and si.errors, f'Expected case {idx} to be rejected under root_dir'

        # 3. assets_dir escaping root_dir -> rejected
        md_ok = sandbox / 'ok.md'
        md_ok.write_text(
            '```ve name=ok_fig\n'
            '{"elements": [{"t": "box", "id": "a", "x": 0, "y": 0, "w": 100, "h": 50, "text": "A"}]}\n'
            '```\n',
            encoding='utf-8',
        )
        s_assets = VSM.sync_markdown_files([md_ok], assets_dir='../outside/assets', dry_run=True, root_dir=sandbox)
        assert s_assets.ok is False and s_assets.errors

        # 4. Symlinked md_path (including `<missing>/../link/doc.md`) -> rejected
        link = sandbox / 'link'
        link.symlink_to(outside)
        (outside / 'victim.md').write_text('# Victim\n', encoding='utf-8')
        s_sym = VSM.sync_markdown_files(
            [sandbox / 'missing' / '..' / 'link' / 'victim.md'],
            dry_run=True,
            root_dir=sandbox,
        )
        assert s_sym.ok is False and any('symlink' in e.lower() for e in s_sym.errors)

        # 5. Valid in-sandbox palette + writeback works cleanly and atomically
        (sandbox / 'good_pal.json').write_text(
            json.dumps({'name': 'good', 'tokens': {'l4': ['#112233', '#aabbcc']}}),
            encoding='utf-8',
        )
        md_good = sandbox / 'good.md'
        md_good.write_text(
            '```ve {name=good_fig, format=svg, palette=good_pal.json}\n'
            '{"elements": [{"t": "box", "id": "a", "x": 0, "y": 0, "w": 100, "h": 50, "text": "A"}]}\n'
            '```\n',
            encoding='utf-8',
        )

        def _fake_renderer(_spec: dict, out_dir: pathlib.Path, name: str, _ctx: Any) -> dict:
            (out_dir / f'{name}.svg').write_text('<svg/>', encoding='utf-8')
            return {'ok': True, 'errors': [], 'warnings': []}

        s_good = VSM.sync_markdown_files([md_good], renderer=_fake_renderer, root_dir=sandbox)
        assert s_good.ok is True
        assert s_good.rendered == 1
        assert s_good.files_changed == 1
        assert '<!-- ve:begin name="good_fig"' in md_good.read_text(encoding='utf-8')
