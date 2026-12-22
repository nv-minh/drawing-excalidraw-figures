"""Phase P5 Wave 3 integration tests: veId tagging, schema sync, unified CLI, and 6-tool MCP server."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))

import mcp_server  # noqa: E402
import ve  # noqa: E402
import ve_core  # noqa: E402
import ve_daemon  # noqa: E402
import ve_importers  # noqa: E402
import ve_render  # noqa: E402
import ve_schema  # noqa: E402


def _run_ve(args: list[str], *, cwd: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / 've.py'), *args],
        cwd=str(cwd) if cwd is not None else str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


# ═══════════════════════════ 1. customData.veId TAGGING ═══════════════════════════
class TestCustomDataVeIdTagging:
    def test_dung_emits_ve_id_and_primary_role_preserving_determinism(self):
        elements = [
            {'t': 'box', 'id': 'api', 'x': 40, 'y': 40, 'w': 140, 'h': 60, 'text': 'API'},
            {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'x': 260, 'y': 40, 'text': 'orders'},
            {
                't': 'group',
                'prefix': 'sub.',
                'dx': 0,
                'dy': 160,
                'elements': [
                    {'t': 'box', 'id': 'worker', 'x': 40, 'y': 40, 'w': 140, 'h': 60, 'text': 'Worker'},
                ],
            },
            {'t': 'arrow', 'id': 'e_api_pg', 'from': 'api', 'to': 'pg', 'text': 'SQL'},
            {'t': 'text', 'x': 40, 'y': 10, 'text': 'Unkeyed heading'},
        ]

        res1 = ve_core.dung(elements)
        res2 = ve_core.dung(elements)
        assert len(res1) == 5, 've_core.dung() must preserve 5-tuple return'

        out1, raw1, _hinh1, _arrows1, _els1 = res1
        out2, raw2, _hinh2, _arrows2, _els2 = res2

        # Deterministic IDs and seeds preserved identically across runs
        assert [e.get('id') for e in out1] == [e.get('id') for e in out2]
        assert [e.get('seed') for e in out1] == [e.get('seed') for e in out2]
        assert [e.get('id') for e in raw1] == [e.get('id') for e in raw2]

        all_els = out1 + raw1
        by_ve_id: dict[str, list[dict]] = {}
        for el in all_els:
            cd = el.get('customData') or {}
            if 'veId' in cd:
                by_ve_id.setdefault(cd['veId'], []).append(el)

        for expected_id in ('api', 'pg', 'sub.worker', 'e_api_pg'):
            assert expected_id in by_ve_id, f'Missing customData.veId={expected_id!r}'
            roles = [(e.get('customData') or {}).get('veRole') for e in by_ve_id[expected_id]]
            assert all(r in ('primary', 'part') for r in roles), f'Unexpected roles for {expected_id}: {roles}'
            assert roles.count('primary') == 1, f'Expected exactly 1 primary element for {expected_id}, got {roles}'

        # Unkeyed heading must not get a spurious veId
        headings = [e for e in all_els if e.get('text') == 'Unkeyed heading']
        assert headings and all('veId' not in (h.get('customData') or {}) for h in headings)

    def test_dich_preserves_four_tuple_return(self, tmp_path):
        spec_p = tmp_path / 'sample.json'
        spec_p.write_text(json.dumps({'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'Xin chào'}]}), encoding='utf-8')
        res = ve_core.dich(spec_p, 'en', [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'Xin chào'}], 'Chú thích', bang={'Xin chào': 'Hello'})
        assert len(res) == 4


# ═══════════════════════════ 2. SCHEMA SYNC & STORYTELLING FIELDS ═══════════════════════════
class TestSchemaStorytellingSync:
    def test_spec_schema_json_is_in_exact_sync(self):
        schema_path = ROOT / 'assets' / 'spec.schema.json'
        on_disk = json.loads(schema_path.read_text(encoding='utf-8'))
        generated = ve_schema.generate_json_schema(ve)
        assert on_disk == generated, 'assets/spec.schema.json is out of sync with ve_schema.generate_json_schema(ve)'

    def test_schema_validates_steps_animate_and_step_fields(self):
        good = {
            'title': 'Progressive Demo',
            'animate': 'flow',
            'steps': [
                {'title': 'Step 1', 'show': ['a'], 'highlight': ['a'], 'cumulative': True},
                {'title': 'Step 2', 'show': ['b'], 'dim': ['a'], 'hide': [], 'replace': False},
            ],
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'Client', 'step': 1},
                {'t': 'box', 'id': 'b', 'x': 240, 'y': 40, 'w': 120, 'h': 56, 'text': 'API', 'step': [1, 2]},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'POST', 'step': 2},
            ],
        }
        errs, warns = ve_schema.validate_spec(good, ve, strict_keys=True)
        assert errs == [] and warns == []

        # Boolean animate also valid
        good_bool = dict(good, animate=True)
        errs_b, warns_b = ve_schema.validate_spec(good_bool, ve, strict_keys=True)
        assert errs_b == [] and warns_b == []

        # Sequence numeric row spacing `step` stays valid alongside storytelling `step`
        seq_spec = {
            'elements': [
                {
                    't': 'sequence',
                    'x': 20,
                    'y': 20,
                    'step': 52.5,
                    'actors': [{'id': 'u', 'label': 'User'}, {'id': 's', 'label': 'Server'}],
                    'messages': [{'from': 'u', 'to': 's', 'text': 'GET /'}],
                }
            ]
        }
        errs_s, warns_s = ve_schema.validate_spec(seq_spec, ve, strict_keys=True)
        assert errs_s == [] and warns_s == []

        # Invalid animate, step, steps rejected
        bad_anim = dict(good, animate='spin')
        assert ve_schema.validate_spec(bad_anim, ve)[0]

        bad_step = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A', 'step': 0},
            ]
        }
        assert ve_schema.validate_spec(bad_step, ve)[0]

        bad_steps_obj = {
            'steps': [{'title': 'Bad', 'unknownField': 1}],
            'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}],
        }
        assert ve_schema.validate_spec(bad_steps_obj, ve)[1]  # soft warning in normal mode
        assert ve_schema.validate_spec(bad_steps_obj, ve, strict_keys=True)[0]  # hard error in strict mode


# ═══════════════════════════ 3. CLI END-TO-END INTEGRATION ═══════════════════════════
class TestCliP5Integration:
    def test_cli_fix_dry_run_and_output_file(self, tmp_path):
        # Overlapping sibling boxes trigger auto-fix reliably
        bad_spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 140, 'h': 60, 'text': 'Service A'},
                {'t': 'box', 'id': 'b', 'x': 100, 'y': 50, 'w': 140, 'h': 60, 'text': 'Service B'},
            ]
        }
        spec_p = tmp_path / 'overlap.json'
        orig_text = json.dumps(bad_spec, indent=2)
        spec_p.write_text(orig_text, encoding='utf-8')

        # 1. --fix --dry-run --json leaves file untouched
        r_dry = _run_ve([str(spec_p), '--fix', '--dry-run', '--json'])
        assert r_dry.returncode == 0, r_dry.stderr
        data = json.loads(r_dry.stdout)
        assert data['dryRun'] is True
        assert data['output'] is None
        assert data['changed'] is True
        assert data['actions_count'] >= 1
        assert spec_p.read_text(encoding='utf-8') == orig_text

        # 2. --fix -o <out.json> writes repaired spec and keeps source intact
        out_p = tmp_path / 'repaired.json'
        r_out = _run_ve([str(spec_p), '--fix', '-o', str(out_p)])
        assert r_out.returncode == 0, r_out.stderr
        assert out_p.is_file()
        assert spec_p.read_text(encoding='utf-8') == orig_text
        repaired = json.loads(out_p.read_text(encoding='utf-8'))
        assert repaired != bad_spec
        assert len(repaired['elements']) == 2

    def test_cli_daemon_status_json_and_fallback(self, tmp_path, monkeypatch, capsys):
        sock = tmp_path / 'isolated-ve.sock'
        r_st = _run_ve(['--daemon-status', '--daemon-socket', str(sock), '--json'])
        assert r_st.returncode == 0, r_st.stderr
        st = json.loads(r_st.stdout)
        assert st['running'] is False
        assert st['socket'] == str(sock)

        # Verify daemon fallback behavior under --strict vs non-strict
        spec_p = tmp_path / 'simple.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'API'}]
        }), encoding='utf-8')

        def _boom(*_a, **_kw):
            raise ve_daemon.DaemonError('simulated socket offline')

        monkeypatch.setattr(ve_daemon, 'render_via_daemon', _boom)

        # Strict mode returns error cleanly without falling back
        co_strict, specs_strict = ve_render.doc_co([str(spec_p), '--daemon', '--strict', '--json'])
        rc_strict = ve_render.chay(co_strict, specs_strict)
        out_strict = json.loads(capsys.readouterr().out)
        assert rc_strict == 1
        assert out_strict[0]['ok'] is False
        assert 'warm daemon failed' in out_strict[0]['errors'][0]

        # Successful mocked daemon route + --animate SVG post-processing
        svg_file = tmp_path / 'simple.svg'
        svg_file.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            '<g><path d="M10 10 L90 10" stroke="var(--ink)" fill="none"/></g></svg>',
            encoding='utf-8',
        )

        def _fake_daemon_ok(*_a, **_kw):
            return {
                'ok': True,
                'elements': 2,
                'width': 120.0,
                'height': 56.0,
                'scale': 1.0,
                'smallestText': 16,
                'render_ms': 42,
                'errors': [],
                'warnings': [],
                'outputs': {'svg': str(svg_file)},
            }

        monkeypatch.setattr(ve_daemon, 'render_via_daemon', _fake_daemon_ok)
        co_ok, specs_ok = ve_render.doc_co([str(spec_p), '--daemon', '--animate', 'flow', '--svg-only', '--json'])
        rc_ok = ve_render.chay(co_ok, specs_ok)
        out_ok = json.loads(capsys.readouterr().out)
        assert rc_ok == 0
        assert out_ok[0]['ok'] is True and out_ok[0]['daemon'] is True
        assert '@keyframes' in svg_file.read_text(encoding='utf-8')

    @pytest.mark.slow
    def test_cli_falls_back_to_direct_render_when_daemon_is_busy(self, tmp_path, monkeypatch, capsys):
        spec_p = tmp_path / 'simple.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'API'}]
        }), encoding='utf-8')
        monkeypatch.setattr(ve_daemon, 'render_via_daemon',
                            lambda *_a, **_kw: {'ok': False, 'error': 'Server busy', 'code': 'BUSY'})
        co, specs = ve_render.doc_co([str(spec_p), '--daemon', '--svg-only', '--out', str(tmp_path / 'out')])
        rc = ve_render.chay(co, specs)
        err = capsys.readouterr().err
        assert rc == 0, err
        assert 'falling back to direct render' in err
        assert (tmp_path / 'out' / 'simple.svg').is_file()

    def test_cli_sync_md_check_dry_run_and_standalone_check_preserved(self, tmp_path):
        md_p = tmp_path / 'doc.md'
        md_p.write_text(
            '# Architecture\n\n'
            '```ve name=arch\n'
            '{"layout":"dag-lr","elements":['
            '{"t":"node","preset":"nginx","id":"lb"},'
            '{"t":"node","preset":"postgres","id":"pg"},'
            '{"t":"arrow","from":"lb","to":"pg"}'
            ']}\n'
            '```\n',
            encoding='utf-8',
        )

        # --sync-md --check exits 1 on unsynced drift
        r_chk = _run_ve(['--sync-md', '--check', str(md_p)])
        assert r_chk.returncode == 1

        # --sync-md --dry-run --json reports structured summary without writing files
        r_dry = _run_ve(['--sync-md', '--dry-run', '--json', str(md_p)])
        assert r_dry.returncode == 0, r_dry.stderr
        js = json.loads(r_dry.stdout)
        assert js['totalBlocks'] == 1
        assert not (tmp_path / 'diagrams').exists()

        # Standalone --check (without --sync-md) still runs environment readiness check
        r_env = _run_ve(['--check'])
        assert 'Python ' in r_env.stdout
        assert 'Node.js ' in r_env.stdout

    @pytest.mark.parametrize(
        'fmt,filename,content',
        [
            (
                'k8s',
                'deploy.yaml',
                'apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\nspec:\n  replicas: 2\n'
                '  template:\n    spec:\n      containers:\n      - name: api\n        image: node:20\n',
            ),
            (
                'gha',
                'ci.yml',
                'name: CI\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n'
                '  deploy:\n    needs: test\n    runs-on: ubuntu-latest\n    steps:\n      - run: deploy\n',
            ),
            (
                'prisma',
                'schema.prisma',
                'model User {\n  id Int @id\n  posts Post[]\n}\n'
                'model Post {\n  id Int @id\n  userId Int\n  user User @relation(fields: [userId], references: [id])\n}\n',
            ),
            (
                'openapi',
                'api.json',
                json.dumps({
                    'openapi': '3.0.3',
                    'info': {'title': 'Orders API', 'version': '1.0'},
                    'paths': {'/orders': {'get': {'tags': ['Orders'], 'summary': 'List orders'}}},
                }),
            ),
            (
                'terraform',
                'main.tf',
                'resource "aws_s3_bucket" "assets" {\n  bucket = "my-assets"\n}\n'
                'resource "aws_lambda_function" "proc" {\n  function_name = "proc"\n  environment {\n'
                '    variables = { BUCKET = aws_s3_bucket.assets.bucket }\n  }\n}\n',
            ),
        ],
    )
    def test_cli_from_new_infra_formats_emit_spec_stdout(self, tmp_path, fmt, filename, content):
        src_p = tmp_path / filename
        src_p.write_text(content, encoding='utf-8')

        r = _run_ve([str(src_p), '--from', fmt, '--emit-spec', '-'])
        assert r.returncode == 0, f'fmt={fmt} failed:\nstdout={r.stdout}\nstderr={r.stderr}'
        spec = json.loads(r.stdout)
        assert isinstance(spec, dict) and spec.get('elements')
        errs, _warns = ve_schema.validate_spec(spec, ve, strict_keys=True)
        assert errs == [], f'fmt={fmt} emitted invalid spec: {errs}'

    def test_cli_diff_and_diff_git_end_to_end(self, tmp_path):
        old_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'nginx', 'id': 'lb', 'text': 'Nginx'},
                {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'text': 'Postgres'},
                {'t': 'arrow', 'from': 'lb', 'to': 'pg', 'text': 'SQL'},
            ],
        }
        new_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'nginx', 'id': 'lb', 'text': 'Nginx'},
                {'t': 'node', 'preset': 'redis', 'id': 'rd', 'text': 'Redis'},
                {'t': 'node', 'preset': 'postgres', 'id': 'pg', 'text': 'Postgres'},
                {'t': 'arrow', 'from': 'lb', 'to': 'rd', 'text': 'GET'},
                {'t': 'arrow', 'from': 'rd', 'to': 'pg', 'text': 'Miss'},
            ],
        }
        old_p = tmp_path / 'v1.json'
        new_p = tmp_path / 'v2.json'
        old_p.write_text(json.dumps(old_spec, indent=2), encoding='utf-8')
        new_p.write_text(json.dumps(new_spec, indent=2), encoding='utf-8')

        # 1. --diff OLD NEW --dry-run --json
        r_diff = _run_ve(['--diff', str(old_p), str(new_p), '--dry-run', '--json'])
        assert r_diff.returncode == 0, r_diff.stderr
        recs = json.loads(r_diff.stdout)
        assert isinstance(recs, list) and recs[0]['ok'] is True
        assert recs[0]['diffSummary']['nodes']['added'] == 1
        assert 'Redis' in recs[0]['markdown']

        # 2. --diff OLD NEW --diff-hide-unchanged --diff-title ... --emit-spec -
        r_emit = _run_ve([
            '--diff', str(old_p), str(new_p),
            '--diff-hide-unchanged', '--diff-title', 'Cache Rollout', '--emit-spec', '-',
        ])
        assert r_emit.returncode == 0, r_emit.stderr
        diff_spec = json.loads(r_emit.stdout)
        assert diff_spec['title'] == 'Cache Rollout'
        assert diff_spec.get('elements')

        # 3. --diff-git (both shorthand revA..revB:path and 3-arg revA revB path)
        repo = tmp_path / 'repo'
        repo.mkdir()
        git_env = {'cwd': str(repo), 'capture_output': True, 'text': True, 'check': True}
        subprocess.run(['git', 'init'], **git_env)
        subprocess.run(['git', 'config', 'user.email', 'test@example.com'], **git_env)
        subprocess.run(['git', 'config', 'user.name', 'Test User'], **git_env)

        arch = repo / 'arch.json'
        arch.write_text(json.dumps(old_spec, indent=2), encoding='utf-8')
        subprocess.run(['git', 'add', 'arch.json'], **git_env)
        subprocess.run(['git', 'commit', '-m', 'v1'], **git_env)

        arch.write_text(json.dumps(new_spec, indent=2), encoding='utf-8')
        subprocess.run(['git', 'add', 'arch.json'], **git_env)
        subprocess.run(['git', 'commit', '-m', 'v2'], **git_env)

        r_git1 = _run_ve(['--diff-git', 'HEAD~1..HEAD:arch.json', '--dry-run', '--json'], cwd=repo)
        assert r_git1.returncode == 0, r_git1.stderr
        g1 = json.loads(r_git1.stdout)
        assert g1[0]['ok'] is True and g1[0]['diffSummary']['nodes']['added'] == 1

        r_git3 = _run_ve(['--diff-git', 'HEAD~1', 'HEAD', 'arch.json', '--emit-spec', '-'], cwd=repo)
        assert r_git3.returncode == 0, r_git3.stderr
        g3_spec = json.loads(r_git3.stdout)
        assert isinstance(g3_spec, dict) and g3_spec.get('elements')

    def test_cli_sync_layout_dry_run_and_writeback(self, tmp_path):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'api', 'x': 40, 'y': 40, 'w': 140, 'h': 60, 'text': 'API'},
                {'t': 'box', 'id': 'db', 'x': 260, 'y': 40, 'w': 140, 'h': 60, 'text': 'DB'},
            ]
        }
        spec_p = tmp_path / 'layout.json'
        spec_p.write_text(json.dumps(spec, indent=2), encoding='utf-8')

        # Build synthetic .excalidraw doc with customData.veId and move `api` by (+60, +40)
        out_els, raw_els, _, _, _ = ve_core.dung(spec['elements'])
        exca_els = []
        for el in out_els + raw_els:
            e = dict(el)
            cd = e.get('customData') or {}
            if cd.get('veId') == 'api':
                e['x'] = float(e.get('x', 0)) + 60.0
                e['y'] = float(e.get('y', 0)) + 40.0
            exca_els.append(e)
        exca_p = tmp_path / 'layout.excalidraw'
        exca_p.write_text(json.dumps({'type': 'excalidraw', 'version': 2, 'elements': exca_els}), encoding='utf-8')

        r_dry = _run_ve([str(spec_p), '--sync-layout', str(exca_p), '--dry-run', '--json'])
        assert r_dry.returncode == 0, r_dry.stderr
        dry_data = json.loads(r_dry.stdout)
        assert dry_data['ok'] is True and dry_data['changed'] is True and dry_data['dryRun'] is True
        assert any(c['id'] == 'api' for c in dry_data['changes'])

        synced_p = tmp_path / 'synced.json'
        r_out = _run_ve([str(spec_p), '--sync-layout', str(exca_p), '-o', str(synced_p)])
        assert r_out.returncode == 0, r_out.stderr
        updated = json.loads(synced_p.read_text(encoding='utf-8'))
        api_el = next(e for e in updated['elements'] if e.get('id') == 'api')
        assert api_el['x'] == 100 and api_el['y'] == 80

    def test_cli_steps_dry_run_json(self, tmp_path):
        spec = {
            'title': 'Order Pipeline',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'Client', 'step': 1},
                {'t': 'box', 'id': 'b', 'x': 240, 'y': 40, 'w': 120, 'h': 56, 'text': 'API', 'step': 2},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'POST', 'step': 2},
                {'t': 'box', 'id': 'c', 'x': 440, 'y': 40, 'w': 120, 'h': 56, 'text': 'DB', 'step': 3},
                {'t': 'arrow', 'from': 'b', 'to': 'c', 'text': 'INSERT', 'step': 3},
            ],
        }
        spec_p = tmp_path / 'story.json'
        spec_p.write_text(json.dumps(spec, indent=2), encoding='utf-8')

        r = _run_ve([str(spec_p), '--steps', '--steps-dim', '--animate', 'flow', '--dry-run', '--json'])
        assert r.returncode == 0, r.stderr
        data = json.loads(r.stdout)
        assert data['ok'] is True
        assert data['dryRun'] is True
        assert data['stepCount'] == 3
        assert data['dimFuture'] is True
        assert data['animate'] == 'flow'
        assert len(data['steps']) == 3

    def test_cli_animate_parsing_all_forms(self, tmp_path):
        # Unit-level parser checks covering all forms without mis-consuming positional specs
        co1, sp1 = ve.doc_co(['--animate', 'spec.json'])
        assert co1['--animate'] == 'flow' and sp1 == ['spec.json']

        co2, sp2 = ve.doc_co(['spec.json', '--animate'])
        assert co2['--animate'] == 'flow' and sp2 == ['spec.json']

        co3, sp3 = ve.doc_co(['--animate=pulse', 'spec.json'])
        assert co3['--animate'] == 'pulse' and sp3 == ['spec.json']

        co4, sp4 = ve.doc_co(['--animate', 'pulse', 'spec.json'])
        assert co4['--animate'] == 'pulse' and sp4 == ['spec.json']

        co5, sp5 = ve.doc_co(['--animate', 'steps', 'spec.json'])
        assert co5['--animate'] == 'steps' and sp5 == ['spec.json']

        co6, sp6 = ve.doc_co(['--animate', '--dry-run', 'spec.json'])
        assert co6['--animate'] == 'flow' and co6['--dry-run'] is True and sp6 == ['spec.json']

        with pytest.raises(ve.Loi):
            ve.doc_co(['--animate=bogus', 'spec.json'])

        # End-to-end subprocess dry-run across all valid forms
        spec_p = tmp_path / 'anim.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'Node'}]
        }), encoding='utf-8')

        for cli_args in (
            ['--animate', str(spec_p), '--dry-run'],
            [str(spec_p), '--animate', '--dry-run'],
            ['--animate=pulse', str(spec_p), '--dry-run'],
            ['--animate', 'pulse', str(spec_p), '--dry-run'],
        ):
            r = _run_ve(cli_args)
            assert r.returncode == 0, f'args={cli_args} failed: {r.stdout}\n{r.stderr}'


# ═══════════════════════════ 4. MCP SERVER P5 TOOLS & SECURITY ═══════════════════════════
class TestMcpServerP5Tools:
    def test_mcp_tools_schema_and_security_guards_in_process(self):
        srv = mcp_server.MCPServer()
        r_list = srv.handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
        tools = {t['name']: t for t in r_list['result']['tools']}
        assert set(tools) == {
            'validate_spec', 'search_presets', 'import_source',
            'render_diagram', 'autofix_spec', 'diff_diagrams',
            'scan_repository', 'audit_visual',
            'get_template', 'polish_and_render',
        }

        # import_source exposes all 9 formats
        imp_enum = set(tools['import_source']['inputSchema']['properties']['format']['enum'])
        assert imp_enum == set(ve_importers.SUPPORTED_FORMATS)
        assert {'auto', 'mermaid', 'compose', 'sql', 'k8s', 'gha', 'prisma', 'openapi', 'terraform'} <= imp_enum

        # render_diagram exposes animate and rejects invalid animate cleanly
        assert 'animate' in tools['render_diagram']['inputSchema']['properties']
        r_bad_anim = srv.handle_message({
            'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
            'params': {
                'name': 'render_diagram',
                'arguments': {
                    'spec': {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}]},
                    'animate': 'bogus',
                    'dry_run': True,
                },
            },
        })
        assert r_bad_anim['result']['isError'] is True

        # Security: autofix_spec refuses host filesystem references (extends / external palette)
        for bad_spec in (
            {'extends': '/etc/passwd', 'elements': []},
            {'palette': '/etc/passwd', 'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}]},
        ):
            r_sec = srv.handle_message({
                'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                'params': {'name': 'autofix_spec', 'arguments': {'spec': bad_spec}},
            })
            assert r_sec['result']['isError'] is True

    def test_mcp_stdio_subprocess_autofix_diff_and_k8s_import(self):
        overlap_spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 140, 'h': 60, 'text': 'Service A'},
                {'t': 'box', 'id': 'b', 'x': 100, 'y': 50, 'w': 140, 'h': 60, 'text': 'Service B'},
            ]
        }
        k8s_yaml = (
            'apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: checkout\n'
            'spec:\n  replicas: 2\n  template:\n    spec:\n      containers:\n'
            '      - name: checkout\n        image: golang:1.22\n'
        )
        old_mmd = 'flowchart LR\n  A[API] --> B[(Postgres)]'
        new_mmd = 'flowchart LR\n  A[API] --> C[(Redis)]\n  C --> B[(Postgres)]'

        msgs = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {
                'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                'params': {'name': 'autofix_spec', 'arguments': {'spec': overlap_spec, 'max_rounds': 3}},
            },
            {
                'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                'params': {
                    'name': 'diff_diagrams',
                    'arguments': {
                        'old_source': old_mmd,
                        'new_source': new_mmd,
                        'format': 'mermaid',
                        'title': 'Add Redis',
                    },
                },
            },
            {
                'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                'params': {
                    'name': 'import_source',
                    'arguments': {'source': k8s_yaml, 'format': 'k8s', 'title': 'Checkout K8s'},
                },
            },
        ]
        stdin_bytes = ''.join(json.dumps(m) + '\n' for m in msgs).encode('utf-8')
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / 'mcp_server.py')],
            input=stdin_bytes,
            capture_output=True,
            timeout=20,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode('utf-8', errors='replace')
        lines = [ln for ln in proc.stdout.decode('utf-8').splitlines() if ln.strip()]
        assert len(lines) == 5
        resps = {json.loads(ln)['id']: json.loads(ln) for ln in lines}

        # tools/list includes all 10 v3 MCP tools
        names = [t['name'] for t in resps[2]['result']['tools']]
        assert 'autofix_spec' in names and 'diff_diagrams' in names and len(names) == 10

        # autofix_spec fixed overlap
        af_data = json.loads(resps[3]['result']['content'][0]['text'])
        assert resps[3]['result']['isError'] is False
        assert af_data['ok'] is True and af_data['changed'] is True
        assert len(af_data['actions']) >= 1
        assert len(af_data['warnings_after']) < len(af_data['warnings_before'])

        # diff_diagrams returned spec + summary + markdown
        df_data = json.loads(resps[4]['result']['content'][0]['text'])
        assert resps[4]['result']['isError'] is False
        assert df_data['ok'] is True
        assert df_data['spec']['title'] == 'Add Redis'
        assert df_data['summary']['nodes']['added'] == 1
        assert 'Redis' in df_data['markdown']

        # import_source(k8s) succeeded cleanly
        k8s_data = json.loads(resps[5]['result']['content'][0]['text'])
        assert resps[5]['result']['isError'] is False
        assert k8s_data['ok'] is True and k8s_data['format'] == 'k8s'
        assert k8s_data['spec']['title'] == 'Checkout K8s'
