"""Comprehensive tests for Phase P6 Item #4: Reusable GitHub Action (`action.yml`)
+ PR Architecture Diff Bot & Docs Drift Gate (`scripts/ve_pr_bot.py`).

Covers:
  1. Real temporary `git init` repo E2E: base branch + feature branch modifying
     `schema.sql` & `docker-compose.yml`, adding `k8s/app.yaml`, deleting `old.sql`,
     and modifying unrelated `README.txt` -> discovers ONLY the 4 arch files,
     builds schema-valid diff specs (`ve_schema.validate_spec(..., strict_keys=True)`
     + `ve.dung()` + `ve_lint.soat()`), emits sticky `<!-- ve-pr-diff-bot -->` PR comment.
  2. Additional discovery coverage: Renamed (`R`) files, `.github/workflows/*.yml`,
     `prisma/schema.prisma`, `openapi.yaml`, `*.tf`, `*.ve.json` / `diagrams/*.json`,
     content-detected K8s YAML outside `k8s/`, custom `--patterns`, `max_files` cap,
     zero-changes branch, and single-batch rendering via injectable `renderer`.
  3. Security & injection hardening: strict git-ref validation rejecting `--option`,
     NUL bytes, control chars, whitespace, revspec `..`; HTML/Markdown escaping of
     malicious filenames, titles, node labels, and refs in `format_pr_comment`;
     rejection of unsafe `image_url_prefix` schemes (`javascript:`, `data:`, etc.).
  4. Docs sync drift gate (`run_docs_check`): detects stale/unsynced Markdown blocks
     (exit 1 + GitHub `::error` annotations) and passes cleanly synced docs (exit 0).
  5. `action.yml` structural & supply-chain audit: parses cleanly via pure-Python
     `ve_importers_infra.parse_yaml`, validates `name`/`inputs`/`outputs`/`runs.using`,
     and asserts ZERO `${{ ... }}` interpolation inside any `run:` or `script:` block.
  6. Direct CLI invocation (`python3 scripts/ve_pr_bot.py`) for `pr-diff`, `docs-check`,
     and `both` modes with `--json`, `--comment-out`, and `--github-output`.
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _d in (str(SCRIPTS), str(ENGINE)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import ve  # noqa: E402
import ve_diff as VD  # noqa: E402
import ve_importers_infra as VII  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_pr_bot as VPB  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_sync_md as VSM  # noqa: E402


# Minimal valid 1x1 PNG for fast mocked renderer tests
_TINY_PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
    b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
)


# ───────────────────────── shared fixtures & helpers ─────────────────────────

def _git(repo: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(
        ['git', *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=False,
        shell=False,
    )
    assert proc.returncode == 0, f'git {args} failed: {proc.stderr or proc.stdout}'
    return proc.stdout.strip()


def _init_git_repo(tmp_path: pathlib.Path, name: str = 'repo') -> pathlib.Path:
    repo = tmp_path / name
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, 'init', '-b', 'main')
    _git(repo, 'config', 'user.email', 'ci@example.com')
    _git(repo, 'config', 'user.name', 'CI Bot')
    return repo


def _commit_all(repo: pathlib.Path, message: str) -> str:
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-m', message)
    return _git(repo, 'rev-parse', 'HEAD')


def _assert_spec_valid(spec: dict) -> None:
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


def _make_fake_renderer(calls: list[dict] | None = None):
    recorded = calls if calls is not None else []

    def _render(spec: dict, out_dir: pathlib.Path, name: str, ctx):
        recorded.append({
            'name': name,
            'style': ctx.style,
            'palette': ctx.palette.get('name', 'default'),
            'standalone_svg': ctx.standalone_svg,
            'out_dir': out_dir,
        })
        (out_dir / f'{name}.svg').write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" data-name="{name}"></svg>',
            encoding='utf-8',
        )
        (out_dir / f'{name}-light.png').write_bytes(_TINY_PNG)
        (out_dir / f'{name}-dark.png').write_bytes(_TINY_PNG)
        return {'ok': True, 'errors': [], 'warnings': []}

    return _render, recorded


_SQL_V1 = """\
CREATE TABLE users (
  id SERIAL PRIMARY KEY,
  email VARCHAR(255) NOT NULL UNIQUE
);

CREATE TABLE orders (
  id SERIAL PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(id),
  total_cents INT NOT NULL
);
"""

_SQL_V2 = """\
CREATE TABLE users (
  id SERIAL PRIMARY KEY,
  email VARCHAR(255) NOT NULL UNIQUE
);

CREATE TABLE orders (
  id SERIAL PRIMARY KEY,
  user_id INT NOT NULL REFERENCES users(id),
  total_cents INT NOT NULL,
  currency VARCHAR(3) NOT NULL
);

CREATE TABLE payments (
  id SERIAL PRIMARY KEY,
  order_id INT NOT NULL REFERENCES orders(id),
  status VARCHAR(32) NOT NULL
);
"""

_OLD_SQL = """\
CREATE TABLE legacy_audit_logs (
  id SERIAL PRIMARY KEY,
  payload TEXT NOT NULL
);
"""

_COMPOSE_V1 = """\
services:
  api:
    image: python:3.12-slim
    ports:
      - "8000:8000"
    depends_on:
      - db
  db:
    image: postgres:16-alpine
    ports:
      - "5432:5432"
"""

_COMPOSE_V2 = """\
services:
  api:
    image: python:3.12-slim
    ports:
      - "8000:8000"
    depends_on:
      - db
      - redis
  db:
    image: postgres:16-alpine
    ports:
      - "5432:5432"
  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
"""

_K8S_APP_YAML = """\
apiVersion: v1
kind: Namespace
metadata:
  name: prod
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout-api
  namespace: prod
spec:
  replicas: 3
  selector:
    matchLabels:
      app: checkout-api
  template:
    metadata:
      labels:
        app: checkout-api
    spec:
      containers:
        - name: api
          image: python:3.12-slim
---
apiVersion: v1
kind: Service
metadata:
  name: checkout-svc
  namespace: prod
spec:
  selector:
    app: checkout-api
  ports:
    - port: 80
      targetPort: 8000
"""


def _build_standard_pr_repo(tmp_path: pathlib.Path) -> pathlib.Path:
    """Create a real git repo with `main` and `feat/arch-update` containing A/M/D arch files + README.txt."""
    repo = _init_git_repo(tmp_path)
    (repo / 'schema.sql').write_text(_SQL_V1, encoding='utf-8')
    (repo / 'docker-compose.yml').write_text(_COMPOSE_V1, encoding='utf-8')
    (repo / 'old.sql').write_text(_OLD_SQL, encoding='utf-8')
    (repo / 'README.txt').write_text('Initial project notes v1\n', encoding='utf-8')
    _commit_all(repo, 'base architecture')

    _git(repo, 'checkout', '-b', 'feat/arch-update')
    (repo / 'schema.sql').write_text(_SQL_V2, encoding='utf-8')
    (repo / 'docker-compose.yml').write_text(_COMPOSE_V2, encoding='utf-8')
    (repo / 'k8s').mkdir(parents=True, exist_ok=True)
    (repo / 'k8s' / 'app.yaml').write_text(_K8S_APP_YAML, encoding='utf-8')
    (repo / 'old.sql').unlink()
    (repo / 'README.txt').write_text('Updated project notes v2\n', encoding='utf-8')
    _commit_all(repo, 'update schema, compose, add k8s app, drop old.sql')
    return repo


# ═══════════════════════════ 1. REAL GIT REPO PR DIFF E2E ═══════════════════════════

class TestArchFileDiscoveryAndPrDiff:
    def test_real_git_repo_discovers_only_4_arch_files_and_validates_all_diff_specs(self, tmp_path):
        repo = _build_standard_pr_repo(tmp_path)

        found = VPB.find_changed_arch_files('main', 'HEAD', repo_dir=repo)
        found_map = {item.path: item for item in found}

        assert set(found_map) == {'schema.sql', 'docker-compose.yml', 'k8s/app.yaml', 'old.sql'}
        assert 'README.txt' not in found_map
        assert found_map['schema.sql'].status == 'M'
        assert found_map['schema.sql'].fmt == 'sql'
        assert found_map['docker-compose.yml'].status == 'M'
        assert found_map['docker-compose.yml'].fmt == 'compose'
        assert found_map['k8s/app.yaml'].status == 'A'
        assert found_map['k8s/app.yaml'].fmt == 'k8s'
        assert found_map['old.sql'].status == 'D'
        assert found_map['old.sql'].fmt == 'sql'

        out_dir = tmp_path / 'pr-out'
        report = VPB.run_pr_diff(
            'main',
            'HEAD',
            repo_dir=repo,
            out_dir=out_dir,
            render=False,
            image_url_prefix='https://cdn.example.com/pr-42',
        )

        assert report.ok is True
        assert report.has_changes is True
        assert report.changed_count == 4
        assert len(report.files) == 4
        assert report.errors == []

        by_path = {f.path: f for f in report.files}

        # Every single diff spec passes strict schema + compile + lint validation
        for path_key, fdiff in by_path.items():
            assert fdiff.error is None, f'{path_key} errored: {fdiff.error}'
            assert fdiff.spec is not None
            assert fdiff.summary is not None
            assert fdiff.spec_path is not None and fdiff.spec_path.is_file()
            _assert_spec_valid(fdiff.spec)

        # Added file: all nodes newly added
        k8s_sum = by_path['k8s/app.yaml'].summary
        assert k8s_sum.added_nodes >= 2
        assert k8s_sum.removed_nodes == 0
        assert k8s_sum.modified_nodes == 0

        # Deleted file: all nodes removed
        old_sum = by_path['old.sql'].summary
        assert old_sum.removed_nodes == 1
        assert old_sum.added_nodes == 0
        assert old_sum.modified_nodes == 0

        # Modified SQL: added payments table + modified orders table
        sql_sum = by_path['schema.sql'].summary
        assert sql_sum.added_nodes == 1
        assert sql_sum.modified_nodes == 1
        assert sql_sum.added_edges >= 1

        # Modified Compose: added redis service + depends_on edge
        cmp_sum = by_path['docker-compose.yml'].summary
        assert cmp_sum.added_nodes == 1
        assert cmp_sum.added_edges >= 1

        # Verify sticky PR comment structure
        md = report.comment_markdown
        assert md.startswith(VPB.STICKY_MARKER + '\n')
        assert '| File | Format | + Added | - Removed | ~ Modified | Edges |' in md
        assert md.count('<details open>') == 4
        assert md.count('<picture>') == 4
        assert 'https://cdn.example.com/pr-42/schema-sql-diff-light.png' in md
        assert 'https://cdn.example.com/pr-42/schema-sql-diff-dark.png' in md
        assert 'README.txt' not in md

    def test_zero_arch_changes_returns_has_changes_false(self, tmp_path):
        repo = _init_git_repo(tmp_path)
        (repo / 'README.txt').write_text('hello\n', encoding='utf-8')
        (repo / 'app.py').write_text('print(1)\n', encoding='utf-8')
        _commit_all(repo, 'init')

        _git(repo, 'checkout', '-b', 'docs-only')
        (repo / 'README.txt').write_text('hello world\n', encoding='utf-8')
        (repo / 'app.py').write_text('print(2)\n', encoding='utf-8')
        _commit_all(repo, 'touch unrelated files')

        assert VPB.find_changed_arch_files('main', 'HEAD', repo_dir=repo) == []
        report = VPB.run_pr_diff('main', 'HEAD', repo_dir=repo, out_dir=tmp_path / 'out')
        assert report.has_changes is False
        assert report.changed_count == 0
        assert report.files == []
        assert report.ok is True
        assert report.comment_markdown.startswith(VPB.STICKY_MARKER)
        assert 'No architecture, schema, or infrastructure files changed' in report.comment_markdown

    def test_renamed_arch_file_is_diffed_cleanly(self, tmp_path):
        repo = _init_git_repo(tmp_path)
        (repo / 'schema.sql').write_text(_SQL_V1, encoding='utf-8')
        _commit_all(repo, 'base sql')

        _git(repo, 'checkout', '-b', 'rename-sql')
        (repo / 'db').mkdir()
        _git(repo, 'mv', 'schema.sql', 'db/schema.sql')
        # Small edit so git rename detection (`-M`) stays above 50% similarity
        renamed_sql = _SQL_V1.replace(
            '  total_cents INT NOT NULL\n);',
            '  total_cents INT NOT NULL,\n  currency VARCHAR(3) NOT NULL\n);',
        )
        (repo / 'db' / 'schema.sql').write_text(renamed_sql, encoding='utf-8')
        _commit_all(repo, 'move and update schema')

        found = VPB.find_changed_arch_files('main', 'HEAD', repo_dir=repo)
        assert len(found) == 1
        assert found[0].status == 'R'
        assert found[0].old_path == 'schema.sql'
        assert found[0].path == 'db/schema.sql'

        report = VPB.run_pr_diff('main', 'HEAD', repo_dir=repo, out_dir=tmp_path / 'out')
        assert report.ok is True
        assert report.has_changes is True
        assert report.files[0].status == 'R'
        assert report.files[0].old_path == 'schema.sql'
        assert report.files[0].summary.modified_nodes == 1
        _assert_spec_valid(report.files[0].spec)
        assert '<code>schema.sql</code> → <code>db/schema.sql</code>' in report.comment_markdown

    def test_discovery_matrix_gha_prisma_openapi_tf_spec_k8s_content_and_patterns(self, tmp_path):
        repo = _init_git_repo(tmp_path)
        (repo / 'init.txt').write_text('seed\n', encoding='utf-8')
        _commit_all(repo, 'seed')

        _git(repo, 'checkout', '-b', 'all-formats')
        # 1. GitHub Actions workflow
        (repo / '.github' / 'workflows').mkdir(parents=True)
        (repo / '.github' / 'workflows' / 'ci.yml').write_text(
            'name: CI\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n',
            encoding='utf-8',
        )
        # 2. Prisma schema
        (repo / 'prisma').mkdir()
        (repo / 'prisma' / 'schema.prisma').write_text(
            'datasource db { provider = "postgresql" }\nmodel User {\n  id Int @id\n  email String @unique\n}\n',
            encoding='utf-8',
        )
        # 3. OpenAPI YAML
        (repo / 'openapi.yaml').write_text(
            'openapi: "3.0.3"\ninfo:\n  title: Demo\n  version: "1.0"\npaths:\n  /health:\n    get:\n      summary: Health\n',
            encoding='utf-8',
        )
        # 4. Terraform HCL
        (repo / 'infra').mkdir()
        (repo / 'infra' / 'main.tf').write_text(
            'resource "aws_s3_bucket" "assets" {\n  bucket = "demo-assets"\n}\n',
            encoding='utf-8',
        )
        # 5. Native ve spec (`diagrams/*.json` and `*.ve.json`), plus ignored `*.labels.json`
        (repo / 'diagrams').mkdir()
        simple_spec = json.dumps({
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'text': 'API'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        })
        (repo / 'diagrams' / 'arch.json').write_text(simple_spec, encoding='utf-8')
        (repo / 'diagrams' / 'arch.labels.json').write_text('{"Client": "Khách"}', encoding='utf-8')
        (repo / 'service.ve.json').write_text(simple_spec, encoding='utf-8')
        # 6. K8s YAML outside k8s/deploy/manifests detected via `apiVersion:` + `kind:`
        (repo / 'custom').mkdir()
        (repo / 'custom' / 'workload.yaml').write_text(_K8S_APP_YAML, encoding='utf-8')
        # 7. Non-K8s YAML that must NOT be matched
        (repo / 'config.yaml').write_text('feature_flag: true\nretries: 3\n', encoding='utf-8')
        # 8. Custom pattern file (Mermaid)
        (repo / 'arch').mkdir()
        (repo / 'arch' / 'flow.mmd').write_text('flowchart LR\n  A[Client] --> B[Server]\n', encoding='utf-8')
        _commit_all(repo, 'add multi-format arch files')

        default_found = {f.path: f.fmt for f in VPB.find_changed_arch_files('main', 'HEAD', repo_dir=repo)}
        assert default_found == {
            '.github/workflows/ci.yml': 'gha',
            'prisma/schema.prisma': 'prisma',
            'openapi.yaml': 'openapi',
            'infra/main.tf': 'terraform',
            'diagrams/arch.json': 'spec',
            'service.ve.json': 'spec',
            'custom/workload.yaml': 'k8s',
        }
        assert 'diagrams/arch.labels.json' not in default_found
        assert 'config.yaml' not in default_found
        assert 'arch/flow.mmd' not in default_found

        with_custom = {
            f.path: f.fmt
            for f in VPB.find_changed_arch_files('main', 'HEAD', repo_dir=repo, patterns=['arch/*.mmd'])
        }
        assert with_custom['arch/flow.mmd'] == 'mermaid'

    def test_max_files_cap_and_injectable_renderer(self, tmp_path):
        repo = _build_standard_pr_repo(tmp_path)
        calls: list[dict] = []
        fake_renderer, _ = _make_fake_renderer(calls)

        out_dir = tmp_path / 'rendered-diffs'
        report = VPB.run_pr_diff(
            'main',
            'HEAD',
            repo_dir=repo,
            out_dir=out_dir,
            render=True,
            style='clean',
            palette='slate',
            max_files=2,
            image_url_prefix='https://assets.example.org/diffs',
            renderer=fake_renderer,
        )

        assert report.ok is True
        assert len(report.files) == 2
        assert report.truncated_count == 2
        assert len(report.skipped_files) == 2
        assert len(calls) == 2
        assert all(c['style'] == 'clean' and c['palette'] == 'slate' for c in calls)
        assert all(c['standalone_svg'] is True for c in calls)

        for item in report.files:
            assert item.light_png is not None and item.light_png.is_file()
            assert item.dark_png is not None and item.dark_png.is_file()
            assert item.svg_path is not None and item.svg_path.is_file()
            assert item.light_png.name == f'{item.slug}-diff-light.png'
            assert item.dark_png.name == f'{item.slug}-diff-dark.png'
            assert item.svg_path.name == f'{item.slug}-diff.svg'

        assert 'Showing 2 of 4 changed architecture files (2 omitted' in report.comment_markdown
        assert '<picture>' in report.comment_markdown


# ═══════════════════════════ 2. SECURITY & ESCAPING ═══════════════════════════

class TestSecurityAndEscaping:
    @pytest.mark.parametrize('bad_ref', [
        '--upload-pack=evil',
        '-flag',
        '-p',
        'main\x00evil',
        'main ; id',
        'main\tHEAD',
        'main\nHEAD',
        'main..HEAD',
        'main...HEAD',
        '@{0}',
        'refs/heads/foo.lock',
        '',
    ])
    def test_rejects_malicious_git_refs(self, tmp_path, bad_ref):
        repo = _init_git_repo(tmp_path)
        (repo / 'schema.sql').write_text(_SQL_V1, encoding='utf-8')
        _commit_all(repo, 'init')

        with pytest.raises(ValueError):
            VPB.find_changed_arch_files(bad_ref, 'HEAD', repo_dir=repo)
        with pytest.raises(ValueError):
            VPB.find_changed_arch_files('main', bad_ref, repo_dir=repo)
        with pytest.raises(ValueError):
            VPB.run_pr_diff(bad_ref, 'HEAD', repo_dir=repo)

    def test_format_pr_comment_escapes_malicious_filenames_titles_and_labels(self):
        evil_file = 'k8s/</summary><script>alert(1)</script>`img`.yaml'
        evil_title = 'Title <img src=x onerror=alert(1)> --> | break'
        summary = VD.DiffSummary(
            added_nodes=1,
            removed_nodes=0,
            modified_nodes=1,
            unchanged_nodes=0,
            added_edges=1,
            removed_edges=0,
            modified_edges=0,
            unchanged_edges=0,
            node_changes=[
                VD.NodeChange(
                    id='svc`<script>x</script>`',
                    status='added',
                    label='<img src=x onerror=alert(2)> | Pipe',
                ),
                VD.NodeChange(
                    id='db',
                    status='modified',
                    label='Users DB',
                    changes=['col: <svg onload=alert(3)> --> bad'],
                ),
            ],
            edge_changes=[
                VD.EdgeChange(
                    key='e1',
                    src='svc`<script>x</script>`',
                    dst='db',
                    status='added',
                    changes=['label: <b>evil</b>'],
                ),
            ],
        )
        report = VPB.PrBotReport(
            base_ref='main',
            head_ref='feat/test',
            files=[
                VPB.PrFileDiff(
                    path=evil_file,
                    status='M',
                    fmt='k8s',
                    slug='k8s-safe-slug',
                    summary=summary,
                ),
            ],
        )

        comment = VPB.format_pr_comment(
            report,
            image_url_prefix='https://cdn.example.com/pr/1',
            title=evil_title,
        )

        assert comment.startswith(VPB.STICKY_MARKER + '\n')
        # Zero raw script/event-handler/breakout HTML tags anywhere in the comment
        assert '<script' not in comment.lower()
        assert '<img src=x' not in comment.lower()
        assert '<svg' not in comment.lower()
        assert '</summary><' not in comment.lower()
        assert re.search(r'<[^>]*\bon\w+\s*=', comment, re.I) is None
        # Only one `-->` closing the sticky marker on line 1
        assert comment.count('-->') == 1
        # Escaped versions are present
        assert '&lt;script&gt;alert(1)&lt;/script&gt;' in comment
        assert '&lt;img src=x onerror=alert(1)&gt;' in comment
        # Safe slug used for image URLs, never raw malicious filename
        assert 'https://cdn.example.com/pr/1/k8s-safe-slug-diff-light.png' in comment
        assert 'alt="Architecture diff for k8s/&lt;/summary&gt;&lt;script&gt;alert(1)&lt;/script&gt;`img`.yaml"' in comment

    @pytest.mark.parametrize('bad_prefix', [
        'javascript:alert(1)',
        'JAVASCRIPT:alert(1)',
        'data:text/html,<script>alert(1)</script>',
        'vbscript:msgbox(1)',
        '//evil.example.com/assets',
        '../outside/assets',
        'https://example.com/" onclick="alert(1)',
    ])
    def test_rejects_unsafe_image_url_prefix(self, bad_prefix):
        report = VPB.PrBotReport(base_ref='main', head_ref='HEAD')
        with pytest.raises(ValueError):
            VPB.format_pr_comment(report, image_url_prefix=bad_prefix)


# ═══════════════════════════ 3. DOCS DRIFT GATE ═══════════════════════════

class TestDocsDriftGate:
    _SPEC_BLOCK = (
        '```excalidraw name="arch"\n'
        '{\n'
        '  "layout": "dag-lr",\n'
        '  "elements": [\n'
        '    {"t": "box", "id": "a", "text": "Browser"},\n'
        '    {"t": "box", "id": "b", "text": "API"},\n'
        '    {"t": "arrow", "from": "a", "to": "b", "text": "HTTPS"}\n'
        '  ]\n'
        '}\n'
        '```\n'
    )

    def test_run_docs_check_detects_stale_block_and_passes_clean_synced_block(self, tmp_path):
        md_file = tmp_path / 'guide.md'
        md_file.write_text('# Architecture\n\n' + self._SPEC_BLOCK, encoding='utf-8')

        # 1. Before syncing -> drift detected!
        stale_res = VPB.run_docs_check([md_file])
        assert stale_res['ok'] is False
        assert stale_res['exit_code'] == 1
        assert len(stale_res['out_of_sync']) == 1
        assert len(stale_res['annotations']) == 1
        assert stale_res['annotations'][0].startswith('::error file=')
        assert 'Docs Diagram Drift' in stale_res['annotations'][0]

        # 2. Sync with fast mocked renderer -> check now passes cleanly!
        fake_renderer, _ = _make_fake_renderer()
        sync_sum = VSM.sync_markdown_files([md_file], renderer=fake_renderer)
        assert sync_sum.ok is True
        assert sync_sum.rendered == 1

        clean_res = VPB.run_docs_check([md_file])
        assert clean_res['ok'] is True
        assert clean_res['exit_code'] == 0
        assert clean_res['out_of_sync'] == []
        assert clean_res['annotations'] == []
        assert clean_res['total_blocks'] == 1
        assert clean_res['up_to_date'] == 1

    def test_run_docs_check_include_mermaid_and_multi_path_string(self, tmp_path):
        md_file = tmp_path / 'flow.md'
        md_file.write_text(
            '# Flow\n\n```mermaid name="m1"\nflowchart LR\n  A[Client] --> B[Worker]\n```\n',
            encoding='utf-8',
        )

        # Without include_mermaid, plain ```mermaid is ignored
        res_ignored = VPB.run_docs_check(str(md_file), include_mermaid=False)
        assert res_ignored['ok'] is True
        assert res_ignored['total_blocks'] == 0

        # With include_mermaid=True, unsynced mermaid triggers drift
        res_flagged = VPB.run_docs_check(f'{tmp_path}/*.md', include_mermaid=True)
        assert res_flagged['ok'] is False
        assert res_flagged['exit_code'] == 1
        assert len(res_flagged['out_of_sync']) == 1


# ═══════════════════════════ 4. action.yml VALIDATION & SECURITY ═══════════════════════════

class TestActionYmlValidation:
    def test_action_yml_parses_with_pure_python_yaml_and_has_zero_shell_interpolation(self):
        action_path = ROOT / 'action.yml'
        assert action_path.is_file(), 'action.yml missing at repo root'

        raw_text = action_path.read_text(encoding='utf-8')
        doc = VII.parse_yaml(raw_text)
        assert isinstance(doc, dict)

        # Top-level metadata
        assert isinstance(doc.get('name'), str) and doc['name'].strip()
        assert isinstance(doc.get('description'), str) and doc['description'].strip()
        branding = doc.get('branding')
        assert isinstance(branding, dict)
        assert branding.get('icon') and branding.get('color')

        # Required inputs
        inputs = doc.get('inputs')
        assert isinstance(inputs, dict)
        required_inputs = {
            'mode', 'base-ref', 'head-ref', 'out-dir', 'render', 'style', 'palette',
            'hide-unchanged', 'md-paths', 'include-mermaid', 'post-comment', 'github-token',
        }
        assert required_inputs.issubset(set(inputs.keys())), f'missing inputs: {required_inputs - set(inputs.keys())}'
        assert inputs['mode']['default'] == 'pr-diff'
        assert inputs['out-dir']['default'] == '.ve-pr-diffs'

        # Required outputs
        outputs = doc.get('outputs')
        assert isinstance(outputs, dict)
        assert {'has-changes', 'comment-path', 'out-dir', 'changed-count'}.issubset(set(outputs.keys()))

        # Composite runs configuration
        runs = doc.get('runs')
        assert isinstance(runs, dict)
        assert runs.get('using') == 'composite'
        steps = runs.get('steps')
        assert isinstance(steps, list) and len(steps) >= 4

        # Supply-chain injection audit: ZERO `${{ ... }}` inside ANY `run:` or `script:` block!
        expr_re = re.compile(r'\$\{\{')
        found_run_bot = False
        found_post_comment = False
        found_pw_cache = False

        for step in steps:
            assert isinstance(step, dict)
            run_body = step.get('run')
            if isinstance(run_body, str):
                assert not expr_re.search(run_body), (
                    f"Unsafe `${{{{ ... }}}}` interpolation inside shell `run:` of step {step.get('name')!r}"
                )
            with_cfg = step.get('with')
            if isinstance(with_cfg, dict) and isinstance(with_cfg.get('script'), str):
                assert not expr_re.search(with_cfg['script']), (
                    f"Unsafe `${{{{ ... }}}}` interpolation inside JS `script:` of step {step.get('name')!r}"
                )
            if step.get('id') == 'run-bot':
                found_run_bot = True
                assert 've_pr_bot.py' in (run_body or '')
                step_env = step.get('env') or {}
                assert 'VE_MODE' in step_env
                assert 'VE_BASE_REF' in step_env
                assert 'VE_HEAD_REF' in step_env
            if step.get('id') == 'post-comment':
                found_post_comment = True
                script_body = (with_cfg or {}).get('script', '')
                assert VPB.STICKY_MARKER in script_body
                assert 'process.env.VE_COMMENT_PATH' in script_body
                assert 'readFileSync' in script_body
            if str(step.get('uses', '')).startswith('actions/cache@'):
                found_pw_cache = True
                assert 'playwright' in str((with_cfg or {}).get('key', '')).lower()
                assert "inputs.render == 'true'" in str(step.get('if', ''))

        assert found_run_bot is True
        assert found_post_comment is True
        assert found_pw_cache is True


# ═══════════════════════════ 5. CLI INTEGRATION ═══════════════════════════

class TestPrBotCli:
    def test_cli_pr_diff_json_comment_and_github_output(self, tmp_path):
        repo = _build_standard_pr_repo(tmp_path)
        out_dir = tmp_path / 'cli-out'
        comment_file = out_dir / 'pr-comment.md'
        gh_output = tmp_path / 'github_output.txt'

        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / 've_pr_bot.py'),
                '--mode', 'pr-diff',
                '--base', 'main',
                '--head', 'HEAD',
                '--repo-dir', str(repo),
                '--out', str(out_dir),
                '--comment-out', str(comment_file),
                '--github-output', str(gh_output),
                '--json',
            ],
            capture_output=True,
            text=True,
            check=False,
            shell=False,
        )
        assert proc.returncode == 0, f'stderr={proc.stderr}\nstdout={proc.stdout}'

        data = json.loads(proc.stdout)
        assert data['ok'] is True
        assert data['mode'] == 'pr-diff'
        assert data['hasChanges'] is True
        assert data['changedCount'] == 4
        assert len(data['prDiff']['files']) == 4

        assert comment_file.is_file()
        comment_text = comment_file.read_text(encoding='utf-8')
        assert comment_text.startswith(VPB.STICKY_MARKER)
        assert 'schema.sql' in comment_text

        gh_kv = dict(
            line.split('=', 1)
            for line in gh_output.read_text(encoding='utf-8').splitlines()
            if '=' in line
        )
        assert gh_kv['has-changes'] == 'true'
        assert gh_kv['changed-count'] == '4'
        assert gh_kv['comment-path'] == str(comment_file.resolve())
        assert gh_kv['out-dir'] == str(out_dir.resolve())

    def test_cli_docs_check_and_both_modes(self, tmp_path):
        repo = _build_standard_pr_repo(tmp_path)
        md_file = repo / 'GUIDE.md'
        md_file.write_text(
            '# Guide\n\n```excalidraw name="demo"\n'
            '{"layout":"dag-lr","elements":[{"t":"box","id":"a","text":"A"},{"t":"box","id":"b","text":"B"},{"t":"arrow","from":"a","to":"b"}]}\n'
            '```\n',
            encoding='utf-8',
        )

        # Stale docs -> docs-check exits 1
        p_stale = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / 've_pr_bot.py'),
                '--mode', 'docs-check',
                '--md-paths', str(md_file),
                '--json',
            ],
            capture_output=True,
            text=True,
            check=False,
            shell=False,
        )
        assert p_stale.returncode == 1
        stale_data = json.loads(p_stale.stdout)
        assert stale_data['ok'] is False
        assert stale_data['docsCheck']['ok'] is False

        # Sync docs -> docs-check AND both mode exit 0
        fake_renderer, _ = _make_fake_renderer()
        assert VSM.sync_markdown_files([md_file], renderer=fake_renderer).ok is True

        p_clean = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / 've_pr_bot.py'),
                '--mode', 'docs-check',
                '--md-paths', str(md_file),
                '--json',
            ],
            capture_output=True,
            text=True,
            check=False,
            shell=False,
        )
        assert p_clean.returncode == 0, f'stderr={p_clean.stderr}\nstdout={p_clean.stdout}'
        assert json.loads(p_clean.stdout)['ok'] is True

        comment_both = tmp_path / 'both-comment.md'
        p_both = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / 've_pr_bot.py'),
                '--mode', 'both',
                '--base', 'main',
                '--head', 'HEAD',
                '--repo-dir', str(repo),
                '--out', str(tmp_path / 'both-out'),
                '--comment-out', str(comment_both),
                '--md-paths', str(md_file),
                '--json',
            ],
            capture_output=True,
            text=True,
            check=False,
            shell=False,
        )
        assert p_both.returncode == 0, f'stderr={p_both.stderr}\nstdout={p_both.stdout}'
        both_data = json.loads(p_both.stdout)
        assert both_data['ok'] is True
        assert both_data['hasChanges'] is True
        assert both_data['docsCheck']['ok'] is True
        assert '### Docs Diagram Drift Gate' in comment_both.read_text(encoding='utf-8')
