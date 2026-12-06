"""Phase P6 Audit Remediation Track A — Runtime Security & Correctness Regression Tests.

Verifies every Track A remediation:
  1. `ve_pr_bot.py`, `action.yml`, `docs/github-action.md`:
     - Pre-resolve symlink rejection on `out_dir` and `--comment-out` (plus atomic write)
     - `git merge-base` accuracy ignoring unrelated commits on `main`
     - GFM table `|` escaping (`&#124;`) inside `_escape_md_code_html`
     - Collapsed `**/` glob anti-ReDoS (< 0.1s)
     - `_validate_and_join_image_url` rejecting whitespace, commas, and leading `/`
     - Non-UTF-8 surrogate sanitization
     - GitHub 60,000-char PR comment truncation with balanced HTML tags
     - `docs-check` skipping symlinked `.md` and enforcing repo containment
     - `--style` choices parity (`sketch`, `clean`, `blueprint`)
     - `action.yml` bot-author sticky filter, `success() || failure()`, `$RUNNER_TEMP`,
       `has-docs-drift`, symlink check, and fork-PR HTTP 403 `core.warning` catch
  2. `mcp_server.py`:
     - `scan_repository` rejects `Path.home()`, `~`, `/`, and any ancestor of `.ssh`/`.kube`
     - macOS `/tmp` symlink alias accepted cleanly for `render_diagram` and `scan_repository`
       while user-created symlinks remain rejected
  3. `ve_scanner.py`:
     - Credential directories (`.ssh`, `.gnupg`, `.aws`, `.kube`, `.docker`, `.azure`, `.config`, `.secrets`) ignored
     - O(N) JS block comment & Go block import parsing (zero ReDoS on 50k inputs)
     - `RecursionError` caught in `_extract_python_imports`
     - `_walk_repo_files` caps visited entries (`max_files * 5`) and warnings (`<= 50`)
     - Pre-resolve symlink check on `write_scan_pack` `out_dir`
     - Markdown special chars escaped in `format_markdown_index` (`ARCHITECTURE.md`)
  4. `ve_visual_qa.py`:
     - `25_000_000 x 1` vs `1 x 25_000_000` union-canvas DoS bomb raises `ValueError` immediately
     - `decode_png` rejects `width > 32768`
     - Symlink `out_diff_path` and symlink input PNG rejected
     - Oversized PNG file cap enforced before full read
  5. `ve_pptx.py`:
     - Truncated 24-byte PNG, bad IHDR CRC32, and missing IDAT/IEND rejected
     - UTF-16 surrogates stripped cleanly from XML
     - Symlink `out_path`, symlink `image_path`, oversized PNG cap, and `../` `step_name` rejected
  6. `build_wheel_bundle.py` & `.github/workflows/release.yml`:
     - `.env`, `.env.*`, `.git/`, `.cache/`, `*.pem`, `*.key` leaks caught in wheel and sdist
     - Unexpected/traversal manifest bundle keys rejected
     - `release.yml` pins `pip`/`build`/`setuptools` bounds and asserts `chk.returncode == 0`
"""
from __future__ import annotations

import io
import json
import os
import pathlib
import struct
import subprocess
import sys
import tarfile
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _d in (str(ROOT), str(SCRIPTS), str(ENGINE)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import build_wheel_bundle as BWB  # noqa: E402
import mcp_server  # noqa: E402
import ve_diff as VD  # noqa: E402
import ve_importers_infra as VII  # noqa: E402
import ve_pptx as VPPTX  # noqa: E402
import ve_pr_bot as VPB  # noqa: E402
import ve_scanner as VSCAN  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402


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


def _make_valid_png(width: int = 16, height: int = 16) -> bytes:
    rgba = bytes([237, 240, 244, 255]) * (width * height)
    return VVQA.encode_png(width, height, rgba)


def _mcp_call(srv: mcp_server.MCPServer, name: str, arguments: dict) -> dict:
    return srv.handle_message({
        'jsonrpc': '2.0',
        'id': 1,
        'method': 'tools/call',
        'params': {'name': name, 'arguments': arguments},
    })


# ═══════════════════ 1. VE_PR_BOT, ACTION.YML & DOCS ═══════════════════

class TestPrBotAndActionHardening:
    def test_rejects_symlinked_out_dir_and_comment_out_before_write(self, tmp_path):
        repo = _init_git_repo(tmp_path)
        (repo / 'schema.sql').write_text('CREATE TABLE users (id INT PRIMARY KEY);\n', encoding='utf-8')
        _commit_all(repo, 'base')

        _git(repo, 'checkout', '-b', 'feat')
        (repo / 'schema.sql').write_text(
            'CREATE TABLE users (id INT PRIMARY KEY);\nCREATE TABLE orders (id INT PRIMARY KEY);\n',
            encoding='utf-8',
        )
        _commit_all(repo, 'add orders')

        # 1. Symlinked `.ve-pr-diffs` pointing to `.git/hooks` rejected before mkdir/write
        hooks_dir = repo / '.git' / 'hooks'
        hooks_dir.mkdir(parents=True, exist_ok=True)
        before_hooks = set(hooks_dir.iterdir())
        sym_out = repo / '.ve-pr-diffs'
        sym_out.symlink_to(hooks_dir)

        with pytest.raises(ValueError, match='symlink'):
            VPB.run_pr_diff('main', 'HEAD', repo_dir=repo, out_dir=sym_out)
        assert set(hooks_dir.iterdir()) == before_hooks

        # Also rejected via relative default `.ve-pr-diffs`
        with pytest.raises(ValueError, match='symlink'):
            VPB.run_pr_diff('main', 'HEAD', repo_dir=repo, out_dir='.ve-pr-diffs')
        assert set(hooks_dir.iterdir()) == before_hooks

        # 2. Symlinked `--comment-out` pointing to victim file rejected cleanly without overwriting victim
        sym_out.unlink()
        victim = tmp_path / 'victim.txt'
        victim.write_text('DO NOT OVERWRITE', encoding='utf-8')
        real_out = repo / 'out_dir'
        real_out.mkdir()
        sym_comment = real_out / 'pr-comment.md'
        sym_comment.symlink_to(victim)

        rc = VPB.main([
            '--mode', 'pr-diff',
            '--base', 'main',
            '--head', 'HEAD',
            '--repo-dir', str(repo),
            '--out', str(real_out),
            '--comment-out', str(sym_comment),
        ])
        assert rc == 1
        assert victim.read_text(encoding='utf-8') == 'DO NOT OVERWRITE'

    def test_merge_base_diff_ignores_unrelated_commits_on_main(self, tmp_path):
        repo = _init_git_repo(tmp_path)
        (repo / 'schema.sql').write_text(
            'CREATE TABLE users (id INT PRIMARY KEY);\n',
            encoding='utf-8',
        )
        _commit_all(repo, 'base users')

        # Feature branch adds `orders`
        _git(repo, 'checkout', '-b', 'feat-orders')
        (repo / 'schema.sql').write_text(
            'CREATE TABLE users (id INT PRIMARY KEY);\n'
            'CREATE TABLE orders (id INT PRIMARY KEY, user_id INT REFERENCES users(id));\n',
            encoding='utf-8',
        )
        _commit_all(repo, 'feat add orders')

        # Main advances independently with `billing` table
        _git(repo, 'checkout', 'main')
        (repo / 'schema.sql').write_text(
            'CREATE TABLE users (id INT PRIMARY KEY);\n'
            'CREATE TABLE billing (id INT PRIMARY KEY);\n',
            encoding='utf-8',
        )
        _commit_all(repo, 'main add billing')

        _git(repo, 'checkout', 'feat-orders')
        report = VPB.run_pr_diff('main', 'HEAD', repo_dir=repo, out_dir=tmp_path / 'diff-out')
        assert report.ok is True
        assert len(report.files) == 1
        s = report.files[0].summary
        assert s is not None
        # Only `orders` added relative to merge-base; `billing` from main must NOT appear as removed!
        assert s.added_nodes == 1
        assert s.removed_nodes == 0
        removed_ids = [nc.id for nc in s.node_changes if nc.status == 'removed']
        assert removed_ids == []

    def test_pipe_escaped_in_code_html_and_table_cells(self):
        escaped = VPB._escape_md_code_html('a|b|c.sql')
        assert escaped == '<code>a&#124;b&#124;c.sql</code>'
        assert '|' not in escaped

        report = VPB.PrBotReport(
            base_ref='main',
            head_ref='feat|pipe',
            files=[
                VPB.PrFileDiff(
                    path='db/a|b.sql',
                    status='M',
                    fmt='sql',
                    slug='db-a-b-sql',
                    summary=VD.DiffSummary(
                        added_nodes=1, removed_nodes=0, modified_nodes=0, unchanged_nodes=0,
                        added_edges=0, removed_edges=0, modified_edges=0, unchanged_edges=0,
                    ),
                ),
            ],
        )
        md = VPB.format_pr_comment(report)
        table_lines = [ln for ln in md.splitlines() if ln.startswith('| <code>db/')]
        assert len(table_lines) == 1
        # Exactly 6 columns => 7 pipe delimiters on the row
        assert table_lines[0].count('|') == 7
        assert '&#124;' in table_lines[0]

    def test_repeated_globstar_does_not_redos(self):
        evil_pat = '**/' * 40 + 'schema.sql'
        non_matching = 'a/' * 40 + 'other.txt'
        t0 = time.perf_counter()
        assert VPB._glob_match(non_matching, evil_pat) is False
        assert VPB._glob_match('a/b/c/schema.sql', evil_pat) is True
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.1, f'Glob matching took too long ({elapsed:.3f}s)'

    @pytest.mark.parametrize('bad_prefix', [
        'https://cdn.example.com/a b',
        'https://cdn.example.com/a\tb',
        'https://cdn.example.com/a,b',
        'assets/with space',
        'assets/with,comma',
        '/absolute/local/path',
        '//protocol-relative.example.com/img',
    ])
    def test_image_url_prefix_rejects_whitespace_commas_and_leading_slash(self, bad_prefix):
        with pytest.raises(ValueError):
            VPB._validate_and_join_image_url(bad_prefix, 'arch-diff-light.png')

    def test_surrogates_sanitized_and_comment_truncated_cleanly_under_60k(self, tmp_path):
        # Build a giant report exceeding 60,000 chars plus a lone surrogate in label
        huge_changes = [
            VD.NodeChange(
                id=f'node_{i:04d}',
                status='added',
                label=f'Service {i} ' + ('x' * 120) + ('\ud800' if i == 0 else ''),
                changes=['added port 8080', 'added healthcheck'],
            )
            for i in range(450)
        ]
        summary = VD.DiffSummary(
            added_nodes=len(huge_changes), removed_nodes=0, modified_nodes=0, unchanged_nodes=0,
            added_edges=0, removed_edges=0, modified_edges=0, unchanged_edges=0,
            node_changes=huge_changes,
        )
        report = VPB.PrBotReport(
            base_ref='main',
            head_ref='feat/huge',
            files=[
                VPB.PrFileDiff(path='k8s/a.yaml', status='M', fmt='k8s', slug='k8s-a', summary=summary),
                VPB.PrFileDiff(path='k8s/b.yaml', status='M', fmt='k8s', slug='k8s-b', summary=summary),
            ],
        )
        comment = VPB.format_pr_comment(report, image_url_prefix='https://cdn.example.com/pr')
        assert len(comment) <= VPB.MAX_PR_COMMENT_CHARS
        assert 'truncated' in comment.lower()
        assert comment.count('<details open>') == comment.count('</details>')
        assert comment.count('<picture>') == comment.count('</picture>')
        # Must encode cleanly as UTF-8 and write atomically without UnicodeEncodeError
        comment.encode('utf-8')
        out_f = tmp_path / 'pr-comment.md'
        VPB._atomic_write_text(out_f, comment)
        assert out_f.read_text(encoding='utf-8') == comment

    def test_docs_check_skips_symlinked_md_and_enforces_repo_containment(self, tmp_path):
        secret = tmp_path / 'secret.md'
        secret.write_text(
            '# Secret\n\n```excalidraw name="leak"\n{"elements":[{"t":"box","id":"a","text":"LEAK"}]}\n```\n',
            encoding='utf-8',
        )
        repo = tmp_path / 'repo'
        (repo / 'docs').mkdir(parents=True)
        (repo / 'docs' / 'good.md').write_text('# Clean Doc\n\nNo diagrams here.\n', encoding='utf-8')
        (repo / 'docs' / 'evil.md').symlink_to(secret)

        # Glob expansion inside repo skips symlinked docs/evil.md and never reads secret.md
        expanded = VPB._expand_md_paths('docs/**/*.md', repo_dir=repo)
        assert expanded == [(repo / 'docs' / 'good.md').resolve()]

        # Direct symlink path also skipped
        assert VPB._expand_md_paths('docs/evil.md', repo_dir=repo) == []

        # Escaping path outside repo_dir is skipped
        assert VPB._expand_md_paths('../secret.md', repo_dir=repo) == []
        assert VPB._expand_md_paths(str(secret), repo_dir=repo) == []

        # run_docs_check skips symlinked .md cleanly and records a warning
        res = VPB.run_docs_check('docs/**/*.md', repo_dir=repo)
        assert res['ok'] is True
        assert res['total_files'] == 1
        assert any('symlink' in w.lower() for w in res['warnings'])

    def test_cli_style_choices_and_has_docs_drift_github_output(self, tmp_path):
        parser = VPB.build_arg_parser()
        assert parser.parse_args(['--style', 'blueprint']).style == 'blueprint'
        with pytest.raises(SystemExit):
            parser.parse_args(['--style', 'mono'])
        with pytest.raises(SystemExit):
            parser.parse_args(['--style', 'presentation'])

        # Mode `both` with 0 arch changes + stale doc writes `has-docs-drift=true` & comment file
        repo = _init_git_repo(tmp_path, 'drift-repo')
        (repo / 'README.md').write_text(
            '# Doc\n\n```excalidraw name="d1"\n{"elements":[{"t":"box","id":"a","text":"A"}]}\n```\n',
            encoding='utf-8',
        )
        _commit_all(repo, 'init')
        _git(repo, 'checkout', '-b', 'doc-edit')
        (repo / 'notes.txt').write_text('hi\n', encoding='utf-8')
        _commit_all(repo, 'unrelated note')

        gh_out = tmp_path / 'gh_output.txt'
        comment_file = tmp_path / 've-pr-comment.md'
        rc = VPB.main([
            '--mode', 'both',
            '--base', 'main',
            '--head', 'HEAD',
            '--repo-dir', str(repo),
            '--out', str(tmp_path / 'out'),
            '--md-paths', 'README.md',
            '--comment-out', str(comment_file),
            '--github-output', str(gh_out),
        ])
        assert rc == 1
        assert comment_file.is_file()
        assert '### Docs Diagram Drift Gate' in comment_file.read_text(encoding='utf-8')
        kv = dict(ln.split('=', 1) for ln in gh_out.read_text(encoding='utf-8').splitlines() if '=' in ln)
        assert kv['has-changes'] == 'false'
        assert kv['has-docs-drift'] == 'true'
        assert kv['comment-path'] == str(comment_file.resolve())

    def test_action_yml_and_docs_hardening_invariants(self):
        raw = (ROOT / 'action.yml').read_text(encoding='utf-8')
        doc = VII.parse_yaml(raw)
        assert isinstance(doc, dict)

        # Style choices parity in action.yml & docs/github-action.md
        style_desc = doc['inputs']['style']['description']
        assert 'blueprint' in style_desc
        assert 'mono' not in style_desc and 'presentation' not in style_desc

        docs_text = (ROOT / 'docs' / 'github-action.md').read_text(encoding='utf-8')
        assert 'blueprint' in docs_text
        assert '`mono`' not in docs_text and '`presentation`' not in docs_text
        assert '403' in docs_text and 'fork' in docs_text.lower()

        # has-docs-drift output declared
        assert 'has-docs-drift' in doc['outputs']

        steps = {s.get('id'): s for s in doc['runs']['steps'] if isinstance(s, dict) and s.get('id')}
        run_bot_script = steps['run-bot']['run']
        assert 'mkdir -p "$VE_OUT_DIR"' not in run_bot_script
        assert '[ -L "$VE_OUT_DIR" ]' in run_bot_script
        assert 'RUNNER_TEMP' in run_bot_script

        post = steps['post-comment']
        assert 'success() || failure()' in str(post.get('if', ''))
        assert 'VE_HAS_DOCS_DRIFT' in (post.get('env') or {})
        js = post['with']['script']
        assert "c.user.login === 'github-actions[bot]'" in js
        assert "c.user.type === 'Bot'" in js
        assert 'hasChanges || hasDocsDrift' in js
        assert '403' in js and 'core.warning' in js


# ═══════════════════ 2. MCP SERVER SANDBOXING & MACOS /TMP ═══════════════════

class TestMcpServerHardening:
    def test_scan_repository_blocks_home_root_and_secret_ancestors(self, tmp_path, monkeypatch):
        fake_home = tmp_path / 'fake_home'
        (fake_home / '.ssh').mkdir(parents=True)
        (fake_home / '.kube').mkdir(parents=True)
        monkeypatch.setenv('HOME', str(fake_home))
        # Even if VE_MCP_ALLOWED_SCAN_ROOTS is overly permissive, home & ancestors are STILL blocked!
        monkeypatch.setenv('VE_MCP_ALLOWED_SCAN_ROOTS', f'{tmp_path}{os.pathsep}/')

        srv = mcp_server.MCPServer()
        for bad in (
            '~',
            str(fake_home),
            str(tmp_path),            # ancestor of fake_home / .ssh / .kube
            str(fake_home / '.ssh'),
            str(fake_home / '.kube'),
            '/',
        ):
            resp = _mcp_call(srv, 'scan_repository', {'repo_dir': bad})
            assert resp['result']['isError'] is True, f'Expected rejection for repo_dir={bad!r}'
            assert resp['result']['structuredContent']['ok'] is False

    @pytest.mark.skipif(os.name == 'nt' or not pathlib.Path('/tmp').exists(), reason='POSIX /tmp test')
    def test_tmp_symlink_alias_allowed_on_macos_while_user_symlinks_rejected(self, tmp_path, monkeypatch):
        monkeypatch.delenv('VE_MCP_ALLOWED_OUT_ROOTS', raising=False)
        monkeypatch.delenv('VE_MCP_ALLOWED_SCAN_ROOTS', raising=False)
        srv = mcp_server.MCPServer()

        # 1. render_diagram with out_dir="/tmp" succeeds cleanly (dry_run) even when /tmp -> /private/tmp
        r_out = _mcp_call(srv, 'render_diagram', {
            'spec': {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Hi'}]},
            'out_dir': '/tmp',
            'dry_run': True,
        })
        assert r_out['result']['isError'] is False, r_out
        assert r_out['result']['structuredContent']['ok'] is True

        # 2. _validate_mcp_scan_dir('/tmp') and scan_repository(repo_dir='/tmp') succeed cleanly
        resolved_tmp = mcp_server._validate_mcp_scan_dir('/tmp')
        assert resolved_tmp == pathlib.Path('/tmp').resolve()

        # Stub VSCAN.scan_repository so calling tools/call scan_repository('/tmp') doesn't walk host /tmp
        stub_inv = VSCAN.RepoInventory(repo_root=resolved_tmp, repo_name='tmp')
        stub_res = VSCAN.ScanResult(inventory=stub_inv, diagrams={}, sources={}, warnings=[])
        monkeypatch.setattr(VSCAN, 'scan_repository', lambda *_a, **_kw: stub_res)
        r_scan = _mcp_call(srv, 'scan_repository', {'repo_dir': '/tmp'})
        assert r_scan['result']['isError'] is False, r_scan
        assert r_scan['result']['structuredContent']['ok'] is True

        # 3. User-created symlink inside tmp_path is STILL rejected
        real_dir = tmp_path / 'real'
        real_dir.mkdir()
        user_link = tmp_path / 'user_link'
        user_link.symlink_to(real_dir)
        with pytest.raises(ValueError, match='symlink'):
            mcp_server._validate_mcp_out_dir(str(user_link))
        with pytest.raises(ValueError, match='symlink'):
            mcp_server._validate_mcp_scan_dir(str(user_link))


# ═══════════════════ 3. VE_SCANNER HARDENING ═══════════════════

class TestScannerHardening:
    def test_ignores_credential_and_secret_directories(self, tmp_path):
        repo = tmp_path / 'repo'
        repo.mkdir()
        (repo / 'app.py').write_text('x = 1\n', encoding='utf-8')
        for secret_dir in ('.ssh', '.gnupg', '.aws', '.kube', '.docker', '.azure', '.config', '.secrets'):
            assert secret_dir in VSCAN.IGNORED_DIRS
            d = repo / secret_dir
            d.mkdir(parents=True)
            (d / 'config.sql').write_text('CREATE TABLE leaked (id INT PRIMARY KEY);\n', encoding='utf-8')
            (d / 'docker-compose.yml').write_text('services:\n  leak:\n    image: postgres:16\n', encoding='utf-8')

        inv = VSCAN.discover_repo_artifacts(repo)
        assert inv.files_scanned == 1
        assert inv.artifacts['sql'] == []
        assert inv.artifacts['compose'] == []

    def test_js_and_go_import_extractors_immune_to_redos(self):
        evil_js = '/*' * 50_000
        t0 = time.perf_counter()
        assert VSCAN._extract_js_ts_imports(evil_js) == []
        js_dt = time.perf_counter() - t0
        assert js_dt < 0.2, f'JS extractor too slow ({js_dt:.3f}s)'

        evil_go_1 = 'import(' * 50_000
        evil_go_2 = 'import(' * 50_000 + ' "github.com/acme/app/pkg")'
        t1 = time.perf_counter()
        assert VSCAN._extract_go_imports(evil_go_1) == []
        res_go_2 = VSCAN._extract_go_imports(evil_go_2)
        go_dt = time.perf_counter() - t1
        assert go_dt < 0.2, f'Go extractor too slow ({go_dt:.3f}s)'
        assert 'github.com/acme/app/pkg' in res_go_2

    def test_python_import_extractor_catches_recursion_error(self, monkeypatch):
        # 1. Real deeply nested Python expression never crashes scanner
        deep_src = '(' * 1500 + '1' + ')' * 1500
        assert VSCAN._extract_python_imports(deep_src) == []

        # 2. Explicit RecursionError from ast.parse returns [] cleanly
        def _boom(*_a, **_kw):
            raise RecursionError('maximum recursion depth exceeded')

        monkeypatch.setattr(VSCAN.ast, 'parse', _boom)
        assert VSCAN._extract_python_imports('import os\n') == []

    def test_walk_caps_visited_entries_and_warnings(self, tmp_path):
        outside = tmp_path / 'outside.txt'
        outside.write_text('x', encoding='utf-8')
        repo = tmp_path / 'huge-empty-and-symlinks'
        repo.mkdir()
        # 80 empty directories + 80 escaping symlinks
        for i in range(80):
            (repo / f'empty_{i:03d}').mkdir()
            (repo / f'link_{i:03d}.py').symlink_to(outside)

        inv = VSCAN.discover_repo_artifacts(repo, max_files=20)
        assert inv.truncated is True
        assert len(inv.warnings) <= VSCAN.MAX_WALK_WARNINGS

    def test_write_scan_pack_rejects_symlink_out_dir_and_escapes_markdown(self, tmp_path):
        repo = tmp_path / 'repo'
        repo.mkdir()
        (repo / 'app.py').write_text('x = 1\n', encoding='utf-8')
        res = VSCAN.scan_repository(repo)

        # 1. Symlinked out_dir rejected BEFORE mkdir/write
        victim_dir = tmp_path / 'victim_dir'
        victim_dir.mkdir()
        sym_out = tmp_path / 'sym_out'
        sym_out.symlink_to(victim_dir)
        with pytest.raises(ValueError, match='symlink'):
            VSCAN.write_scan_pack(res, sym_out, render=False)
        assert list(victim_dir.iterdir()) == []

        # Symlinked parent component rejected too
        with pytest.raises(ValueError, match='symlink'):
            VSCAN.write_scan_pack(res, sym_out / 'nested', render=False)
        assert list(victim_dir.iterdir()) == []

        # 2. Markdown special chars escaped in ARCHITECTURE.md
        res.inventory.repo_name = 'evil\n# Injected | [click](https://evil) `code`'
        res.diagrams['overview']['title'] = 'Title | [x]\n## Fake `tick`'
        res.warnings.append('Warn\n# Heading | [link](x) `cmd`')
        md = res.format_markdown_index()
        assert '\n# Injected' not in md
        assert '\n## Fake' not in md
        assert '\n# Heading' not in md
        # Verify overview table row has exact 3 columns (4 pipes)
        table_rows = [ln for ln in md.splitlines() if ln.startswith('| [Title')]
        assert len(table_rows) == 1
        assert table_rows[0].count('|') == 4 + table_rows[0].count('\\|')


# ═══════════════════ 4. VE_VISUAL_QA HARDENING ═══════════════════

class TestVisualQaHardening:
    def test_union_canvas_bomb_raises_value_error_immediately_without_oom(self):
        img_wide = VVQA.PngImage(width=25_000_000, height=1, rgba=bytearray())
        img_tall = VVQA.PngImage(width=1, height=25_000_000, rgba=bytearray())
        t0 = time.perf_counter()
        with pytest.raises(ValueError, match='safety cap'):
            VVQA.visual_diff_png(img_wide, img_tall, emit_diff_bytes=True)
        assert (time.perf_counter() - t0) < 0.1

        # Also catches images individually under MAX_DIMENSION/MAX_PIXELS whose union exceeds MAX_PIXELS
        w1 = VVQA.PngImage(width=10_000, height=1, rgba=bytearray(10_000 * 4))
        h1 = VVQA.PngImage(width=1, height=10_000, rgba=bytearray(10_000 * 4))
        with pytest.raises(ValueError, match='safety cap'):
            VVQA.visual_diff_png(w1, h1)

    def test_decode_png_dimension_cap_symlink_and_oversized_file_caps(self, tmp_path, monkeypatch):
        # 1. Width > 32768 rejected in decode_png
        ihdr = struct.pack('>IIBBBBB', 40_000, 1, 8, 6, 0, 0, 0)
        wide_png = (
            b'\x89PNG\r\n\x1a\n'
            + VVQA._pack_png_chunk(b'IHDR', ihdr)
            + VVQA._pack_png_chunk(b'IDAT', zlib.compress(b'\x00'))
            + VVQA._pack_png_chunk(b'IEND', b'')
        )
        with pytest.raises(ValueError, match='safety cap'):
            VVQA.decode_png(wide_png)

        # 2. Symlink out_diff_path rejected without touching target
        valid_png = _make_valid_png(16, 16)
        p_a = tmp_path / 'a.png'
        p_b = tmp_path / 'b.png'
        p_a.write_bytes(valid_png)
        p_b.write_bytes(valid_png)

        victim = tmp_path / 'victim.png'
        victim.write_bytes(b'ORIGINAL')
        sym_out = tmp_path / 'diff_link.png'
        sym_out.symlink_to(victim)
        with pytest.raises(ValueError, match='symlink'):
            VVQA.visual_diff_png(p_a, p_b, out_diff_path=sym_out)
        assert victim.read_bytes() == b'ORIGINAL'

        # 3. Symlink input PNG rejected
        sym_in = tmp_path / 'in_link.png'
        sym_in.symlink_to(p_a)
        with pytest.raises(ValueError, match='symlink'):
            VVQA.decode_png(sym_in)

        # 4. Oversized PNG file cap enforced before full read
        monkeypatch.setattr(VVQA, 'MAX_PNG_FILE_BYTES', 32)
        with pytest.raises(ValueError, match='safety cap'):
            VVQA.decode_png(p_a)


# ═══════════════════ 5. VE_PPTX HARDENING ═══════════════════

class TestPptxHardening:
    def test_read_png_dimensions_rejects_truncated_24b_bad_crc_and_missing_chunks(self):
        # 1. Truncated 24-byte PNG (valid signature + IHDR type/len + dims, missing CRC/IDAT/IEND)
        trunc_24 = b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + struct.pack('>II', 100, 80)
        assert len(trunc_24) == 24
        with pytest.raises(ValueError, match='33 bytes|truncated'):
            VPPTX.read_png_dimensions(trunc_24)

        # 2. Bad IHDR CRC32 rejected
        valid = _make_valid_png(20, 10)
        bad_crc = bytearray(valid)
        bad_crc[32] ^= 0xFF  # flip last byte of IHDR CRC32
        with pytest.raises(ValueError, match='CRC32'):
            VPPTX.read_png_dimensions(bytes(bad_crc))

        # 3. Missing IDAT rejected
        ihdr = struct.pack('>IIBBBBB', 10, 10, 8, 6, 0, 0, 0)
        no_idat = b'\x89PNG\r\n\x1a\n' + VVQA._pack_png_chunk(b'IHDR', ihdr) + VVQA._pack_png_chunk(b'IEND', b'')
        with pytest.raises(ValueError, match='IDAT'):
            VPPTX.read_png_dimensions(no_idat)

        # 4. Missing IEND rejected
        no_iend = (
            b'\x89PNG\r\n\x1a\n'
            + VVQA._pack_png_chunk(b'IHDR', ihdr)
            + VVQA._pack_png_chunk(b'IDAT', zlib.compress(b'\x00' * 410))
        )
        with pytest.raises(ValueError, match='IEND'):
            VPPTX.read_png_dimensions(no_iend)

    def test_surrogates_stripped_symlinks_and_step_name_traversal_rejected(self, tmp_path, monkeypatch):
        valid = _make_valid_png(120, 80)

        # 1. UTF-16 surrogates stripped cleanly from title, subtitle, and notes
        pptx_bytes = VPPTX.build_pptx_bytes(
            [VPPTX.SlideInput(title='Bad\ud800Title\udfff', subtitle='Sub\udc00', image_bytes=valid, notes='Note\ud83d')],
            title='Deck\ud800Name',
        )
        with zipfile.ZipFile(io.BytesIO(pptx_bytes), 'r') as zf:
            for nm in zf.namelist():
                if nm.endswith('.xml') or nm.endswith('.rels'):
                    ET.fromstring(zf.read(nm))
            core_xml = zf.read('docProps/core.xml').decode('utf-8')
            assert 'DeckName' in core_xml

        # 2. Symlink out_path rejected without modifying target
        victim = tmp_path / 'victim.pptx'
        victim.write_bytes(b'SAFE')
        sym_out = tmp_path / 'deck_link.pptx'
        sym_out.symlink_to(victim)
        with pytest.raises(ValueError, match='symlink'):
            VPPTX.export_steps_pptx([VPPTX.SlideInput(title='A', image_bytes=valid)], sym_out)
        assert victim.read_bytes() == b'SAFE'

        # 3. Symlink image_path rejected
        img_real = tmp_path / 'real.png'
        img_real.write_bytes(valid)
        img_sym = tmp_path / 'sym.png'
        img_sym.symlink_to(img_real)
        with pytest.raises(ValueError, match='symlink'):
            VPPTX.build_pptx_bytes([VPPTX.SlideInput(title='A', image_path=img_sym)])

        # 4. Path traversal in step_name rejected by _resolve_step_png
        for bad_step in ('../escape', 'sub/step', 'sub\\step', '..'):
            with pytest.raises(ValueError, match='Unsafe step_name'):
                VPPTX._resolve_step_png({'name': bad_step}, None, tmp_path, 'light')

        # 5. Oversized slide PNG cap enforced
        monkeypatch.setattr(VPPTX, 'MAX_SLIDE_PNG_BYTES', 32)
        with pytest.raises(ValueError, match='exceeds maximum'):
            VPPTX.build_pptx_bytes([VPPTX.SlideInput(title='Big', image_path=img_real)])


# ═══════════════════ 6. WHEEL BUNDLER & RELEASE WORKFLOW ═══════════════════

class TestWheelBundlerAndReleaseWorkflowHardening:
    def _build_minimal_valid_wheel(self, tmp_path: pathlib.Path) -> pathlib.Path:
        """Construct a lightweight synthetic wheel matching BWB verification layout."""
        whl = tmp_path / 'demo-1.0.0-py3-none-any.whl'
        slim = b'// slim bundle\n'
        full = b'// full bundle\n'
        manifest = {
            'schema_version': 1,
            'package': 'drawing-excalidraw-figures',
            'version': '1.0.0',
            'slim_only': False,
            'built_at': '2026-01-01T00:00:00Z',
            'files': {
                BWB.SLIM_BUNDLE_NAME: {'sha256': BWB.hashlib.sha256(slim).hexdigest(), 'size': len(slim)},
                BWB.FULL_BUNDLE_NAME: {'sha256': BWB.hashlib.sha256(full).hexdigest(), 'size': len(full)},
            },
        }
        with zipfile.ZipFile(whl, 'w') as zf:
            zf.writestr('ve_cli/__init__.py', '__version__ = "1.0.0"\n')
            zf.writestr(f've_cli/_bundles/{BWB.SLIM_BUNDLE_NAME}', slim)
            zf.writestr(f've_cli/_bundles/{BWB.FULL_BUNDLE_NAME}', full)
            zf.writestr(f've_cli/_bundles/{BWB.MANIFEST_NAME}', json.dumps(manifest))
        return whl

    @pytest.mark.parametrize('leaked_member', [
        '.env',
        '.env.production',
        '.git/config',
        '.cache/ve.bundle.js',
        'certs/server.pem',
        'secrets/private.key',
    ])
    def test_wheel_and_sdist_reject_secret_and_dev_leaks(self, tmp_path, leaked_member):
        # 1. Wheel leak detection
        base_whl = self._build_minimal_valid_wheel(tmp_path)
        bad_whl = tmp_path / 'leaked.whl'
        with zipfile.ZipFile(base_whl, 'r') as zin, zipfile.ZipFile(bad_whl, 'w') as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr(leaked_member, 'LEAKED=1\n')
        with pytest.raises(ValueError, match='forbidden'):
            BWB.verify_wheel_zero_node(bad_whl)

        # 2. sdist leak detection
        bad_sdist = tmp_path / 'leaked.tar.gz'
        with tarfile.open(bad_sdist, 'w:gz') as tf:
            info = tarfile.TarInfo(name=f'drawing-excalidraw-figures-1.0.0/{leaked_member}')
            payload = b'LEAKED=1\n'
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
        with pytest.raises(ValueError, match='forbidden'):
            BWB._verify_sdist_clean(bad_sdist)

    @pytest.mark.parametrize('bad_key', ['../evil.js', 'unexpected.js', 'sub/ve.bundle.js'])
    def test_verify_wheel_rejects_unexpected_or_traversal_manifest_keys(self, tmp_path, bad_key):
        slim = b'// slim\n'
        full = b'// full\n'
        manifest = {
            'schema_version': 1,
            'package': 'drawing-excalidraw-figures',
            'version': '1.0.0',
            'slim_only': False,
            'built_at': '2026-01-01T00:00:00Z',
            'files': {
                BWB.SLIM_BUNDLE_NAME: {'sha256': BWB.hashlib.sha256(slim).hexdigest(), 'size': len(slim)},
                BWB.FULL_BUNDLE_NAME: {'sha256': BWB.hashlib.sha256(full).hexdigest(), 'size': len(full)},
                bad_key: {'sha256': BWB.hashlib.sha256(b'x').hexdigest(), 'size': 1},
            },
        }
        whl = tmp_path / 'bad_manifest.whl'
        with zipfile.ZipFile(whl, 'w') as zf:
            zf.writestr(f've_cli/_bundles/{BWB.SLIM_BUNDLE_NAME}', slim)
            zf.writestr(f've_cli/_bundles/{BWB.FULL_BUNDLE_NAME}', full)
            zf.writestr(f've_cli/_bundles/{BWB.MANIFEST_NAME}', json.dumps(manifest))
        with pytest.raises(ValueError, match='unexpected or unsafe bundle key'):
            BWB.verify_wheel_zero_node(whl)

    def test_release_yml_pins_build_deps_and_asserts_ve_check_rc_zero(self):
        raw = (ROOT / '.github' / 'workflows' / 'release.yml').read_text(encoding='utf-8')
        doc = VII.parse_yaml(raw)
        assert isinstance(doc, dict)

        build_runs = '\n'.join(str(s.get('run', '')) for s in doc['jobs']['build-wheel']['steps'])
        assert "'pip>=24,<26'" in build_runs
        assert "'build>=1.2,<2'" in build_runs
        assert "'setuptools>=77,<85'" in build_runs

        verify_runs = '\n'.join(str(s.get('run', '')) for s in doc['jobs']['verify-zero-node']['steps'])
        assert 'assert chk.returncode == 0' in verify_runs
