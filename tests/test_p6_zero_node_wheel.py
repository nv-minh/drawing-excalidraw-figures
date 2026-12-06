"""Tests for Phase P6 Item #8: Zero-Node Prebuilt Wheel Distribution & CI Release Workflow.

Covers:
  1. `pyproject.toml` package-data & `.gitignore` hygiene (`ve_cli/_bundles/`).
  2. `ve_cli.resolve_packaged_bundle_dir()` & `engine.excalidraw` bundle resolution priority,
     packaged staleness bypass, zero-Node `_ensure_bundle()`, `VE_PAGE` URL prefix, and `serve()`.
  3. End-to-end `stage_bundles` -> real `setuptools.build_meta.build_wheel` -> `verify_wheel_zero_node`
     -> `clean_staged_bundles` inside `tmp_path` (including slim-only, tamper/leak detection,
     and clean sdist builds), leaving the real repo `ve_cli/_bundles/` untouched.
  4. Isolated read-only (`0o555`) unpacked wheel subprocess with `PATH` stripped of `node` and
     no `node_modules/`, asserting `resolve_bundle_dir()` and `_ensure_bundle(prefer_slim=True)`
     use `ve_cli/_bundles/ve.bundle.js` without ever calling `subprocess.run`.
  5. `.github/workflows/release.yml` parsed via `ve_importers_infra.parse_yaml`: jobs,
     triggers, least-privilege `permissions`, OIDC PyPI publishing, and zero unsafe
     `${{ inputs.* }}` shell interpolation.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _d in (str(ROOT), str(ROOT / 'scripts'), str(ROOT / 'engine')):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import build_wheel_bundle as BWB  # noqa: E402
import excalidraw as exca  # noqa: E402
import ve_cli  # noqa: E402
import ve_importers_infra as VII  # noqa: E402


def _stage_repo_copy(tmp_path: pathlib.Path, *, fake_bundles: bool = True) -> pathlib.Path:
    """Copy minimal buildable repo layout into `tmp_path / 'repo'` without mutating real repo."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    for fname in ('pyproject.toml', 'README.md', 'LICENSE', 'package.json', 'package-lock.json', 'requirements.txt'):
        shutil.copy2(ROOT / fname, repo / fname)
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '_bundles')
    for d in ('ve_cli', 'scripts', 'engine', 'assets', 'dist', 'configs'):
        shutil.copytree(ROOT / d, repo / d, ignore=ignore)
    if fake_bundles:
        cache = repo / '.cache'
        cache.mkdir()
        (cache / 've.bundle.js').write_text(
            '// prebuilt slim bundle\nwindow.__ready = true;\n',
            encoding='utf-8',
        )
        (cache / 'exca.bundle.js').write_text(
            '// prebuilt full bundle\nwindow.__ready = true;\n',
            encoding='utf-8',
        )
    return repo


# ═══════════════════ 1. PYPROJECT, GITIGNORE & REPO HYGIENE ═══════════════════
class TestPackagingConfigAndGitignore:
    def test_pyproject_declares_ve_cli_bundles_package_data(self):
        data = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
        pkg_data = data['tool']['setuptools']['package-data']
        assert 've_cli' in pkg_data
        assert '_bundles/*.js' in pkg_data['ve_cli']
        assert '_bundles/*.json' in pkg_data['ve_cli']

    def test_gitignore_ignores_ve_cli_bundles_and_repo_is_clean(self):
        gi_lines = [
            ln.strip()
            for ln in (ROOT / '.gitignore').read_text(encoding='utf-8').splitlines()
            if ln.strip() and not ln.strip().startswith('#')
        ]
        assert 've_cli/_bundles/' in gi_lines

        # Verify git actually ignores files inside ve_cli/_bundles/ when git is present
        if shutil.which('git') and (ROOT / '.git').exists():
            proc = subprocess.run(
                ['git', 'check-ignore', 've_cli/_bundles/ve.bundle.js'],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr
            assert 've_cli/_bundles/ve.bundle.js' in proc.stdout

        # Real repo checkout must not carry leftover staged bundles
        assert not (ROOT / 've_cli' / '_bundles').exists()
        assert ve_cli.resolve_packaged_bundle_dir() is None


# ═══════════════════ 2. ENGINE BUNDLE RESOLUTION & SERVE ═══════════════════
class TestEngineZeroNodeBundleResolution:
    def test_resolve_bundle_dir_priority_and_packaged_staleness(self, tmp_path, monkeypatch):
        monkeypatch.delenv('VE_BUNDLE_DIR', raising=False)
        monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'xdg'))

        # Create a wheel-like root with scripts/excalidraw-bundle.mjs newer than packaged bundle
        wheel_root = tmp_path / 'wheel_site'
        (wheel_root / 'scripts').mkdir(parents=True)
        (wheel_root / 've_cli' / '_bundles').mkdir(parents=True)
        pkg_ve = wheel_root / 've_cli' / '_bundles' / 've.bundle.js'
        pkg_ve.write_text('// wheel slim bundle\n', encoding='utf-8')
        os.utime(pkg_ve, (1_700_000_050, 1_700_000_050))
        mjs = wheel_root / 'scripts' / 'excalidraw-bundle.mjs'
        mjs.write_text('// bundler\n', encoding='utf-8')
        os.utime(mjs, (1_700_000_500, 1_700_000_500))  # Newer than extracted bundle!

        monkeypatch.setattr(exca, 'ROOT', wheel_root)
        # Even when wheel_root is WRITABLE (like pipx/venv site-packages), packaged ve_cli/_bundles wins!
        assert exca.resolve_bundle_dir() == (wheel_root / 've_cli' / '_bundles').resolve()

        # Packaged bundle must NEVER report stale due to zip extraction mtime skew
        assert exca._bundle_stale(pkg_ve) is False

        # _ensure_bundle returns packaged bundle WITHOUT calling subprocess.run
        def _forbid_run(*_a, **_kw):
            raise AssertionError('subprocess.run must never be invoked for packaged bundle')

        monkeypatch.setattr(exca.subprocess, 'run', _forbid_run)
        assert exca._ensure_bundle(prefer_slim=True) == pkg_ve.resolve()

        # If .cache/ve.bundle.js ALSO exists (dev checkout), .cache/ takes precedence over _bundles/
        (wheel_root / '.cache').mkdir()
        dev_ve = wheel_root / '.cache' / 've.bundle.js'
        dev_ve.write_text('// dev slim bundle\n', encoding='utf-8')
        assert exca.resolve_bundle_dir() == (wheel_root / '.cache').resolve()

        # Explicit VE_BUNDLE_DIR always has highest priority
        override_dir = tmp_path / 'override_bundles'
        override_dir.mkdir()
        monkeypatch.setenv('VE_BUNDLE_DIR', str(override_dir))
        assert exca.resolve_bundle_dir() == override_dir.resolve()

    def test_serve_serves_packaged_bundles_from_resolve_bundle_dir(self, tmp_path, monkeypatch):
        monkeypatch.delenv('VE_BUNDLE_DIR', raising=False)
        wheel_root = tmp_path / 'served_wheel'
        bdir = wheel_root / 've_cli' / '_bundles'
        bdir.mkdir(parents=True)
        (bdir / 've.bundle.js').write_text('// slim-from-wheel', encoding='utf-8')
        (bdir / 'exca.bundle.js').write_text('// full-from-wheel', encoding='utf-8')

        with exca.serve(wheel_root) as base_url:
            for url_path, expected in (
                ('/.cache/ve.bundle.js', '// slim-from-wheel'),
                ('/ve_cli/_bundles/ve.bundle.js', '// slim-from-wheel'),
                ('/.cache/exca.bundle.js', '// full-from-wheel'),
                ('/ve_cli/_bundles/exca.bundle.js', '// full-from-wheel'),
            ):
                with urllib.request.urlopen(f'{base_url}{url_path}', timeout=3) as resp:
                    assert resp.read().decode('utf-8') == expected


# ═══════════════════ 3. STAGE, BUILD, VERIFY & CLEAN E2E ═══════════════════
class TestBuildWheelBundleEndToEnd:
    def test_stage_build_wheel_verify_and_clean_end_to_end(self, tmp_path):
        pytest.importorskip('setuptools')
        repo = _stage_repo_copy(tmp_path)
        out_dir = tmp_path / 'out'
        out_dir.mkdir()

        # 1. Stage bundles into repo copy
        manifest = BWB.stage_bundles(repo, slim_only=False, rebuild=False)
        assert manifest['version'] == ve_cli.__version__
        assert manifest['slim_only'] is False
        assert 'built_at' in manifest and manifest['built_at'].endswith('Z')
        assert set(manifest['files']) == {'ve.bundle.js', 'exca.bundle.js'}
        assert manifest['sha256']['ve.bundle.js'] == BWB.sha256_file(repo / 've_cli' / '_bundles' / 've.bundle.js')
        assert manifest['sizes']['ve.bundle.js'] == (repo / 've_cli' / '_bundles' / 've.bundle.js').stat().st_size
        assert (repo / 've_cli' / '_bundles' / 'bundle-manifest.json').is_file()

        # 2. Build real wheel via setuptools.build_meta
        build_script = (
            'import os, setuptools.build_meta as bm\n'
            f'os.chdir({str(repo)!r})\n'
            f'print("WHEEL=" + bm.build_wheel({str(out_dir)!r}))\n'
        )
        proc = subprocess.run(
            [sys.executable, '-c', build_script],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        wheel_name = next(
            ln[len('WHEEL='):].strip() for ln in proc.stdout.splitlines() if ln.startswith('WHEEL=')
        )
        wheel_path = out_dir / wheel_name
        assert wheel_path.is_file()

        # 3. Verify built wheel is checksum-valid, zero node_modules, and Zero-Node
        report = BWB.verify_wheel_zero_node(wheel_path)
        assert report['ok'] is True
        assert report['version'] == ve_cli.__version__
        assert report['slim_only'] is False
        assert set(report['bundles']) == {'ve.bundle.js', 'exca.bundle.js'}
        assert report['zero_node_probe']['node_on_path'] is None
        assert report['zero_node_probe']['packaged_bundle_dir'].endswith('ve_cli/_bundles')

        # 4. Clean staged bundles and verify spotless state (both copy and real repo)
        BWB.clean_staged_bundles(repo)
        assert not (repo / 've_cli' / '_bundles').exists()
        assert not (ROOT / 've_cli' / '_bundles').exists()

        # 5. Unpack built wheel into isolated READ-ONLY (0o555) dir with NO node on PATH & NO node_modules
        unpacked = tmp_path / 'isolated_ro_wheel'
        unpacked.mkdir()
        with zipfile.ZipFile(wheel_path, 'r') as zf:
            zf.extractall(unpacked)
        assert not (unpacked / 'node_modules').exists()
        assert not (unpacked / '.cache').exists()

        os.chmod(unpacked, 0o555)
        try:
            env = BWB._node_free_env(unpacked)
            assert shutil.which('node', path=env['PATH']) is None

            probe = (
                'import json, pathlib, shutil, subprocess, sys\n'
                'assert shutil.which("node") is None\n'
                'import ve_cli\n'
                'rt = ve_cli.resolve_runtime_root()\n'
                'pkg_dir = ve_cli.resolve_packaged_bundle_dir()\n'
                'assert pkg_dir is not None\n'
                've_cli.bootstrap_paths(rt)\n'
                'import excalidraw as exca\n'
                'calls = []\n'
                'exca.subprocess.run = lambda *a, **kw: (calls.append(a), (_ for _ in ()).throw(AssertionError("node invoked")))\n'
                'bdir = exca.resolve_bundle_dir()\n'
                'slim = exca._ensure_bundle(prefer_slim=True)\n'
                'full = exca._ensure_bundle(prefer_slim=False)\n'
                'assert calls == []\n'
                'assert "/ve_cli/_bundles/ve.bundle.js" in exca.VE_PAGE\n'
                'assert "/ve_cli/_bundles/exca.bundle.js" in exca.PAGE\n'
                'print(json.dumps({\n'
                '    "pkg_dir": str(pkg_dir),\n'
                '    "bdir": str(bdir),\n'
                '    "slim": str(slim),\n'
                '    "full": str(full),\n'
                '}))\n'
            )
            p_iso = subprocess.run(
                [sys.executable, '-c', probe],
                cwd=tmp_path,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            assert p_iso.returncode == 0, p_iso.stdout + p_iso.stderr
            res = json.loads(p_iso.stdout.strip().splitlines()[-1])
            expected_bdir = str((unpacked / 've_cli' / '_bundles').resolve())
            assert res['pkg_dir'] == expected_bdir
            assert res['bdir'] == expected_bdir
            assert res['slim'] == str((unpacked / 've_cli' / '_bundles' / 've.bundle.js').resolve())
            assert res['full'] == str((unpacked / 've_cli' / '_bundles' / 'exca.bundle.js').resolve())
        finally:
            os.chmod(unpacked, 0o755)

    def test_build_cli_with_sdist_slim_only_and_finally_cleanup(self, tmp_path, monkeypatch):
        pytest.importorskip('setuptools')
        repo = _stage_repo_copy(tmp_path)
        dist_out = tmp_path / 'dist_out'

        # 1. CLI `build --slim-only --sdist --json` succeeds, cleans _bundles, and produces clean sdist
        rc = BWB.main([
            'build',
            '--repo-root', str(repo),
            '--out-dir', str(dist_out),
            '--slim-only',
            '--sdist',
            '--json',
        ])
        assert rc == 0
        assert not (repo / 've_cli' / '_bundles').exists()

        wheels = list(dist_out.glob('*.whl'))
        sdists = list(dist_out.glob('*.tar.gz'))
        assert len(wheels) == 1 and len(sdists) == 1

        with zipfile.ZipFile(wheels[0]) as zf:
            wnames = set(zf.namelist())
            assert 've_cli/_bundles/ve.bundle.js' in wnames
            assert 've_cli/_bundles/bundle-manifest.json' in wnames
            assert 've_cli/_bundles/exca.bundle.js' not in wnames

        with tarfile.open(sdists[0], 'r:gz') as tf:
            snames = tf.getnames()
            assert not any('ve_cli/_bundles' in n for n in snames)
            assert not any('node_modules' in pathlib.PurePosixPath(n).parts for n in snames)

        # 2. Failure during wheel build STILL cleans ve_cli/_bundles/ via finally:
        monkeypatch.setattr(
            BWB,
            '_invoke_backend_build',
            lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError('simulated build failure')),
        )
        with pytest.raises(RuntimeError, match='simulated build failure'):
            BWB.build_distributions(repo, out_dir=tmp_path / 'fail_dist')
        assert not (repo / 've_cli' / '_bundles').exists()

    def test_verify_wheel_rejects_tampered_checksum_and_leaked_node_modules(self, tmp_path):
        pytest.importorskip('setuptools')
        repo = _stage_repo_copy(tmp_path)
        out_dir = tmp_path / 'out'
        res = BWB.build_distributions(repo, out_dir=out_dir, verify=True)
        good_whl = pathlib.Path(res['wheel'])

        # 1. Tamper ve.bundle.js contents -> SHA-256 mismatch detected
        tampered_whl = tmp_path / 'tampered.whl'
        with zipfile.ZipFile(good_whl, 'r') as zin, zipfile.ZipFile(tampered_whl, 'w') as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == 've_cli/_bundles/ve.bundle.js':
                    data = b'// tampered bundle payload\n'
                zout.writestr(item, data)
        with pytest.raises(ValueError, match='SHA-256 mismatch'):
            BWB.verify_wheel_zero_node(tampered_whl)

        # 2. Inject a leaked node_modules entry -> rejected
        leaked_whl = tmp_path / 'leaked.whl'
        with zipfile.ZipFile(good_whl, 'r') as zin, zipfile.ZipFile(leaked_whl, 'w') as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr('node_modules/esbuild/package.json', '{}')
        with pytest.raises(ValueError, match='node_modules'):
            BWB.verify_wheel_zero_node(leaked_whl)

        # 3. Missing ve.bundle.js -> rejected
        missing_whl = tmp_path / 'missing.whl'
        with zipfile.ZipFile(good_whl, 'r') as zin, zipfile.ZipFile(missing_whl, 'w') as zout:
            for item in zin.infolist():
                if item.filename == 've_cli/_bundles/ve.bundle.js':
                    continue
                zout.writestr(item, zin.read(item.filename))
        with pytest.raises(ValueError, match='missing embedded slim bundle'):
            BWB.verify_wheel_zero_node(missing_whl)


# ═══════════════════ 4. GITHUB ACTIONS RELEASE WORKFLOW ═══════════════════
class TestReleaseWorkflowSecurityAndStructure:
    WORKFLOW_PATH = ROOT / '.github' / 'workflows' / 'release.yml'

    def test_release_workflow_parses_with_infra_yaml_parser_and_has_required_jobs(self):
        assert self.WORKFLOW_PATH.is_file(), 'missing .github/workflows/release.yml'
        raw = self.WORKFLOW_PATH.read_text(encoding='utf-8')
        doc = VII.parse_yaml(raw)
        assert isinstance(doc, dict)

        # Triggers: tag push v* and workflow_dispatch with boolean publish_pypi (default false)
        triggers = doc.get('on') or doc.get(True)
        assert isinstance(triggers, dict)
        assert 'v*' in triggers['push']['tags']
        dispatch_in = triggers['workflow_dispatch']['inputs']['publish_pypi']
        assert dispatch_in['type'] == 'boolean'
        assert dispatch_in['default'] is False

        # Workflow-level default-deny permissions
        assert doc.get('permissions') == {}

        jobs = doc['jobs']
        expected_jobs = ('build-wheel', 'verify-zero-node', 'publish-github-release', 'publish-pypi')
        for jname in expected_jobs:
            assert jname in jobs, f'missing required job: {jname}'

        # Least-privilege permissions per job
        assert dict(jobs['build-wheel']['permissions']) == {'contents': 'read'}
        assert dict(jobs['verify-zero-node']['permissions']) == {'contents': 'read'}
        assert dict(jobs['publish-github-release']['permissions']) == {'contents': 'write'}
        assert dict(jobs['publish-pypi']['permissions']) == {'id-token': 'write'}

        # Job dependency chain
        assert jobs['verify-zero-node']['needs'] == 'build-wheel'
        assert jobs['publish-github-release']['needs'] == 'verify-zero-node'
        assert jobs['publish-pypi']['needs'] == 'verify-zero-node'

        # Job 1: builds bundles with Node 22, stages, builds wheel + sdist, verifies, uploads
        build_steps = jobs['build-wheel']['steps']
        assert any('actions/setup-node' in str(s.get('uses', '')) for s in build_steps)
        build_runs = '\n'.join(str(s.get('run', '')) for s in build_steps)
        assert 'npm ci' in build_runs
        assert 'scripts/excalidraw-bundle.mjs' in build_runs
        assert 'scripts/build_wheel_bundle.py stage' in build_runs
        assert 'scripts/build_wheel_bundle.py' in build_runs and 'verify' in build_runs
        assert 'SHA256SUMS.txt' in build_runs

        # Job 2: clean ubuntu-latest runner WITHOUT setup-node, runs ve --check & real render
        verify_steps = jobs['verify-zero-node']['steps']
        assert not any('setup-node' in str(s.get('uses', '')) for s in verify_steps)
        verify_runs = '\n'.join(str(s.get('run', '')) for s in verify_steps)
        assert '--check' in verify_runs
        assert 've_cli/_bundles/ve.bundle.js' in verify_runs
        assert 'playwright install chromium' in verify_runs

        # Job 3: tag-only GitHub Release with wheel, sdist, and SHA256SUMS.txt
        assert "startsWith(github.ref, 'refs/tags/v')" in str(jobs['publish-github-release'].get('if', ''))
        gh_steps = jobs['publish-github-release']['steps']
        rel_step = next(s for s in gh_steps if 'softprops/action-gh-release@v2' in str(s.get('uses', '')))
        rel_files = str((rel_step.get('with') or {}).get('files', ''))
        assert '*.whl' in rel_files and '*.tar.gz' in rel_files and 'SHA256SUMS.txt' in rel_files

        # Job 4: OIDC PyPI Trusted Publishing (no API token secrets!)
        pypi_if = str(jobs['publish-pypi'].get('if', ''))
        assert "startsWith(github.ref, 'refs/tags/v')" in pypi_if
        assert 'inputs.publish_pypi == true' in pypi_if
        pypi_steps = jobs['publish-pypi']['steps']
        assert any('pypa/gh-action-pypi-publish@release/v1' in str(s.get('uses', '')) for s in pypi_steps)
        assert 'PYPI_API_TOKEN' not in raw

        # Security: zero unsafe ${{ inputs.* }} or ${{ github.event.* }} shell interpolation in any run: step
        unsafe_interp = re.compile(r'\$\{\{\s*(inputs|github\.event)\.')
        for jname, jdef in jobs.items():
            for step in jdef.get('steps') or []:
                run_body = str(step.get('run', ''))
                assert not unsafe_interp.search(run_body), (
                    f'Unsafe shell interpolation in job {jname!r} step {step.get("name")!r}: {run_body}'
                )

        # Also ensure ve_importers_infra.import_gha can import release.yml cleanly
        gha_spec = VII.import_gha(raw)
        assert isinstance(gha_spec, dict) and gha_spec.get('elements')
