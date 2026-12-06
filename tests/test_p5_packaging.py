"""Tests for Phase P5 Item #4: PEP 621 packaging (`pyproject.toml`), `ve_cli`, and MCP configs.

Covers:
  - `pyproject.toml` schema, metadata, entry points, package-data, and data-files
  - Ready-to-use MCP config templates in `configs/mcp/*.json` and `configs/mcp/README.md`
  - `ve_cli` path bootstrapping, `VE_ROOT` override, `ve_cli.cli.main()`, and `ve_cli.mcp.main()`
  - Subprocess invocations (`python3 -m ve_cli`, `python3 -m ve_cli.cli`, `python3 -m ve_cli.mcp`)
    including stdio JSON-RPC 2.0 handshakes in both NDJSON and Content-Length framing
  - Detached wheel-layout isolation and real `setuptools.build_meta` wheel/editable/sdist builds
    in `tmp_path` (zero mutation to repo root or global pip environment)
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ve_cli  # noqa: E402
import ve_cli.cli as ve_cli_main  # noqa: E402
import ve_cli.mcp as ve_cli_mcp  # noqa: E402


def _clean_env(pythonpath: pathlib.Path | None = None, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Return a clean subprocess env detached from external PYTHONPATH / VE_ROOT overrides."""
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'VE_ROOT')}
    if pythonpath is not None:
        env['PYTHONPATH'] = str(pythonpath)
    if extra:
        env.update(extra)
    return env


def _pack_lsp(obj: dict) -> bytes:
    raw = json.dumps(obj).encode('utf-8')
    return f'Content-Length: {len(raw)}\r\n\r\n'.encode('ascii') + raw


def _parse_lsp_frames(raw: bytes) -> list[dict]:
    pos = 0
    out: list[dict] = []
    while pos < len(raw):
        sep = raw.index(b'\r\n\r\n', pos)
        header = raw[pos:sep].decode('ascii')
        assert header.lower().startswith('content-length:')
        cl = int(header.split(':', 1)[1].strip())
        body_start = sep + 4
        body = raw[body_start:body_start + cl]
        assert len(body) == cl
        out.append(json.loads(body.decode('utf-8')))
        pos = body_start + cl
    return out


# ═══════════════════════════ 1. PYPROJECT.TOML TESTS ═══════════════════════════
class TestPyprojectMetadata:
    @pytest.fixture(scope='class')
    def pyproject(self) -> dict:
        path = ROOT / 'pyproject.toml'
        assert path.is_file(), 'pyproject.toml missing at repo root'
        return tomllib.loads(path.read_text(encoding='utf-8'))

    def test_build_system(self, pyproject: dict):
        bs = pyproject['build-system']
        assert bs['build-backend'] == 'setuptools.build_meta'
        assert any(req.startswith('setuptools') for req in bs['requires'])

    def test_project_core_metadata(self, pyproject: dict):
        proj = pyproject['project']
        assert proj['name'] == 'drawing-excalidraw-figures'
        assert proj['version'] == ve_cli.__version__ == '3.0.0'
        assert proj['requires-python'] == '>=3.11'
        assert proj['readme'] == 'README.md'
        assert (ROOT / proj['readme']).is_file()
        assert proj['license'] == 'MIT' or proj['license'] == {'text': 'MIT'}
        assert (ROOT / 'LICENSE').is_file()
        assert any(dep.startswith('playwright>=1.40') for dep in proj['dependencies'])
        assert any(dep.startswith('pytest>=7.0') for dep in proj['optional-dependencies']['dev'])
        assert 'Repository' in proj['urls'] and 'Homepage' in proj['urls']

    def test_console_scripts(self, pyproject: dict):
        scripts = pyproject['project']['scripts']
        assert scripts['ve'] == 've_cli.cli:main'
        assert scripts['ve-mcp'] == 've_cli.mcp:main'

    def test_setuptools_packages_and_data(self, pyproject: dict):
        st = pyproject['tool']['setuptools']
        find = st['packages']['find']
        assert find['namespaces'] is True
        for prefix in ('ve_cli*', 'scripts*', 'engine*', 'assets*', 'dist*'):
            assert prefix in find['include']

        pkg_data = st['package-data']
        assert 'excalidraw-bundle.mjs' in pkg_data['scripts']
        assert '*.json' in pkg_data['assets']
        assert '*.css' in pkg_data['assets.fonts'] and '*.woff2' in pkg_data['assets.fonts']
        assert '*.css' in pkg_data['dist.assets']

        # Verify every declared package-data glob actually matches files in the repo
        assert (ROOT / 'scripts' / 'excalidraw-bundle.mjs').is_file()
        assert list((ROOT / 'assets').glob('*.json'))
        assert list((ROOT / 'assets' / 'fonts').glob('*.woff2'))
        assert (ROOT / 'dist' / 'assets' / 'tokens.css').is_file()

        data_files = st['data-files']
        root_share = data_files['share/drawing-excalidraw-figures']
        assert 'package.json' in root_share and 'package-lock.json' in root_share
        for rel in root_share:
            assert (ROOT / rel).is_file(), f'missing data-file: {rel}'

        mcp_share = data_files['share/drawing-excalidraw-figures/mcp']
        assert 'configs/mcp/*.json' in mcp_share
        assert 'configs/mcp/README.md' in mcp_share


# ═══════════════════════════ 2. MCP CONFIG TEMPLATES ═══════════════════════════
class TestMcpConfigs:
    MCP_DIR = ROOT / 'configs' / 'mcp'
    EXPECTED_JSONS = ('claude_desktop.json', 'cursor.json', 'antigravity.json', 'vscode.json')

    def test_all_expected_files_exist(self):
        for name in (*self.EXPECTED_JSONS, 'README.md'):
            assert (self.MCP_DIR / name).is_file(), f'missing configs/mcp/{name}'

    @pytest.mark.parametrize('filename', ('claude_desktop.json', 'cursor.json', 'antigravity.json'))
    def test_mcp_servers_schema(self, filename: str):
        data = json.loads((self.MCP_DIR / filename).read_text(encoding='utf-8'))
        assert 'mcpServers' in data and isinstance(data['mcpServers'], dict)
        entry = data['mcpServers']['drawing-excalidraw']
        assert entry['command'] == 've-mcp'
        assert isinstance(entry['args'], list)

    def test_vscode_servers_schema(self):
        data = json.loads((self.MCP_DIR / 'vscode.json').read_text(encoding='utf-8'))
        assert 'servers' in data and isinstance(data['servers'], dict)
        entry = data['servers']['drawing-excalidraw']
        assert entry['type'] == 'stdio'
        assert entry['command'] == 've-mcp'
        assert isinstance(entry['args'], list)

    def test_every_json_file_in_mcp_dir_is_valid(self):
        json_files = sorted(self.MCP_DIR.glob('*.json'))
        assert len(json_files) >= 4
        for path in json_files:
            parsed = json.loads(path.read_text(encoding='utf-8'))
            assert isinstance(parsed, dict) and parsed

    def test_mcp_readme_documents_install_clients_and_fallback(self):
        txt = (self.MCP_DIR / 'README.md').read_text(encoding='utf-8')
        assert 'pipx install' in txt
        assert 'uv tool install' in txt
        for name in self.EXPECTED_JSONS:
            assert name in txt
        assert 'scripts/mcp_server.py' in txt
        assert 'python3' in txt


# ═══════════════════════════ 3. VE_CLI ENTRY POINTS ═══════════════════════════
class TestVeCliEntrypoints:
    def test_runtime_root_and_bootstrap(self):
        root = ve_cli.resolve_runtime_root()
        assert root == ROOT.resolve()
        assert ve_cli.resolve_share_dir(root) == root

        r, scripts_dir, engine_dir = ve_cli.bootstrap_paths()
        assert r == ROOT.resolve()
        assert scripts_dir == ROOT.resolve() / 'scripts'
        assert engine_dir == ROOT.resolve() / 'engine'
        assert str(scripts_dir) in sys.path
        assert str(engine_dir) in sys.path

        # Calling bootstrap_paths repeatedly must not duplicate sys.path entries
        before_count = sys.path.count(str(scripts_dir))
        ve_cli.bootstrap_paths()
        assert sys.path.count(str(scripts_dir)) == before_count

    def test_ve_root_env_override_and_fallback(self, monkeypatch, tmp_path):
        fake_root = tmp_path / 'custom_root'
        (fake_root / 'scripts').mkdir(parents=True)
        (fake_root / 'engine').mkdir(parents=True)
        (fake_root / 'scripts' / 've.py').write_text('# stub\n', encoding='utf-8')
        (fake_root / 'engine' / 'excalidraw.py').write_text('# stub\n', encoding='utf-8')

        monkeypatch.setenv('VE_ROOT', str(fake_root))
        assert ve_cli.resolve_runtime_root() == fake_root.resolve()

        # Invalid VE_ROOT falls back cleanly to package root
        monkeypatch.setenv('VE_ROOT', str(tmp_path / 'does_not_exist'))
        assert ve_cli.resolve_runtime_root() == ROOT.resolve()

    def test_cli_main_in_process_help_version_presets_icons(self, capsys):
        orig_argv = list(sys.argv)

        rc_ver = ve_cli_main.main(['--version'])
        assert rc_ver == 0
        assert 'drawing-excalidraw-figures 3.0.0' in capsys.readouterr().out
        assert sys.argv == orig_argv

        rc_help = ve_cli_main.main(['--help'])
        assert rc_help == 0
        assert 'Draw REAL Excalidraw figures' in capsys.readouterr().out
        assert sys.argv == orig_argv

        rc_pre = ve_cli_main.main(['--presets'])
        assert rc_pre == 0
        assert '258 technical presets' in capsys.readouterr().out

        rc_ic = ve_cli_main.main(['--icons'])
        assert rc_ic == 0
        out_ic = capsys.readouterr().out
        assert '194 brand SVG logos' in out_ic
        assert '188 hand-drawn vector icons' in out_ic

    def test_mcp_main_flags(self, capsys):
        assert ve_cli_mcp.main(['--version']) == 0
        assert 'drawing-excalidraw-figures mcp 3.0.0' in capsys.readouterr().out

        assert ve_cli_mcp.main(['--help']) == 0
        out = capsys.readouterr().out
        assert 'validate_spec' in out and 'render_diagram' in out

        assert ve_cli_mcp.main(['--unknown-flag']) == 2
        err = capsys.readouterr().err
        assert 'unknown option' in err

    def test_subprocess_python_m_ve_cli_and_cli_dry_run(self, tmp_path):
        env = _clean_env(pythonpath=ROOT)

        for mod in ('ve_cli', 've_cli.cli'):
            p_ver = subprocess.run(
                [sys.executable, '-m', mod, '--version'],
                cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15, check=False,
            )
            assert p_ver.returncode == 0, p_ver.stderr
            assert 'drawing-excalidraw-figures 3.0.0' in p_ver.stdout

            p_help = subprocess.run(
                [sys.executable, '-m', mod, '--help'],
                cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15, check=False,
            )
            assert p_help.returncode == 0, p_help.stderr
            assert 'Draw REAL Excalidraw figures' in p_help.stdout

        spec_path = tmp_path / 'sample.json'
        spec_path.write_text(json.dumps({
            'layout': 'dag-lr',
            'elements': [
                {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'Nginx'},
                {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Postgres'},
                {'t': 'arrow', 'from': 'gw', 'to': 'db', 'text': 'SQL'},
            ],
        }), encoding='utf-8')
        p_dry = subprocess.run(
            [sys.executable, '-m', 've_cli', str(spec_path), '--dry-run', '--strict'],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15, check=False,
        )
        assert p_dry.returncode == 0, p_dry.stdout + p_dry.stderr

    def test_subprocess_ve_cli_mcp_ndjson_and_lsp_handshakes(self, tmp_path):
        env = _clean_env(pythonpath=ROOT)

        # 1. NDJSON stdio handshake
        ndjson_msgs = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'ping'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'},
            {
                'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                'params': {'name': 'search_presets', 'arguments': {'query': 'redis', 'limit': 5}},
            },
        ]
        stdin_nd = ''.join(json.dumps(m) + '\n' for m in ndjson_msgs).encode('utf-8')
        p_nd = subprocess.run(
            [sys.executable, '-m', 've_cli.mcp'],
            input=stdin_nd, cwd=tmp_path, env=env, capture_output=True, timeout=15, check=False,
        )
        assert p_nd.returncode == 0, p_nd.stderr.decode('utf-8', errors='replace')
        lines = [ln for ln in p_nd.stdout.decode('utf-8').splitlines() if ln.strip()]
        assert len(lines) == 4
        resps = [json.loads(ln) for ln in lines]
        assert [r['id'] for r in resps] == [1, 2, 3, 4]
        assert resps[0]['result']['serverInfo']['name'] == 'drawing-excalidraw-figures'
        assert len(resps[2]['result']['tools']) == 10
        search_res = json.loads(resps[3]['result']['content'][0]['text'])
        assert any(p['preset'] == 'redis' for p in search_res['presets'])

        # 2. Content-Length (LSP) stdio handshake
        lsp_in = b''.join([
            _pack_lsp({'jsonrpc': '2.0', 'id': 10, 'method': 'initialize', 'params': {}}),
            _pack_lsp({'jsonrpc': '2.0', 'method': 'notifications/initialized'}),
            _pack_lsp({'jsonrpc': '2.0', 'id': 11, 'method': 'ping'}),
        ])
        p_lsp = subprocess.run(
            [sys.executable, '-m', 've_cli.mcp'],
            input=lsp_in, cwd=tmp_path, env=env, capture_output=True, timeout=15, check=False,
        )
        assert p_lsp.returncode == 0, p_lsp.stderr.decode('utf-8', errors='replace')
        lsp_resps = _parse_lsp_frames(p_lsp.stdout)
        assert [r['id'] for r in lsp_resps] == [10, 11]
        assert lsp_resps[0]['result']['capabilities'] == {'tools': {}, 'resources': {}, 'prompts': {}}
        assert lsp_resps[1]['result'] == {}


# ═══════════════════════════ 4. WHEEL & SDIST PACKAGING ═══════════════════════════
class TestWheelAndSdistPackaging:
    def test_detached_wheel_site_packages_layout(self, tmp_path):
        """Simulate a non-editable wheel install inside an isolated site-packages dir (zero setuptools needed)."""
        site_pkgs = tmp_path / 'site-packages'
        site_pkgs.mkdir()
        ignore = shutil.ignore_patterns('__pycache__', '*.pyc')
        for d in ('ve_cli', 'scripts', 'engine', 'assets'):
            shutil.copytree(ROOT / d, site_pkgs / d, ignore=ignore)
        (site_pkgs / 'dist' / 'assets').mkdir(parents=True)
        shutil.copy2(ROOT / 'dist' / 'assets' / 'tokens.css', site_pkgs / 'dist' / 'assets' / 'tokens.css')

        env = _clean_env(pythonpath=site_pkgs)

        # Verify resolved root points to site_pkgs, NOT repo checkout
        p_root = subprocess.run(
            [sys.executable, '-c', 'import ve_cli; print(ve_cli.resolve_runtime_root())'],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15, check=False,
        )
        assert p_root.returncode == 0, p_root.stderr
        assert pathlib.Path(p_root.stdout.strip()).resolve() == site_pkgs.resolve()

        # Verify CLI & presets/icons/dry-run run purely from site-packages
        p_pre = subprocess.run(
            [sys.executable, '-m', 've_cli', '--presets'],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15, check=False,
        )
        assert p_pre.returncode == 0, p_pre.stderr
        assert '258 technical presets' in p_pre.stdout

        p_ic = subprocess.run(
            [sys.executable, '-m', 've_cli', '--icons'],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15, check=False,
        )
        assert p_ic.returncode == 0, p_ic.stderr
        assert '194 brand SVG logos' in p_ic.stdout and '188 hand-drawn vector icons' in p_ic.stdout

        # Verify MCP handshake works purely from site-packages
        payload = (
            json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}}) + '\n'
            + json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
                'name': 'validate_spec',
                'arguments': {'spec': {'elements': [{'t': 'node', 'preset': 'kafka', 'id': 'k', 'x': 0, 'y': 0}]}},
            }}) + '\n'
        ).encode('utf-8')
        p_mcp = subprocess.run(
            [sys.executable, '-m', 've_cli.mcp'],
            input=payload, cwd=tmp_path, env=env, capture_output=True, timeout=15, check=False,
        )
        assert p_mcp.returncode == 0, p_mcp.stderr.decode('utf-8', errors='replace')
        resps = [json.loads(ln) for ln in p_mcp.stdout.decode('utf-8').splitlines() if ln.strip()]
        assert [r['id'] for r in resps] == [1, 2]
        val_data = json.loads(resps[1]['result']['content'][0]['text'])
        assert val_data['ok'] is True and val_data['errors'] == []

    def test_setuptools_build_wheel_editable_and_sdist(self, tmp_path):
        """Build real wheel, editable wheel, and sdist in tmp_path without touching repo root or global pip."""
        pytest.importorskip('setuptools')

        stage = tmp_path / 'src'
        stage.mkdir()
        for fname in ('pyproject.toml', 'README.md', 'LICENSE', 'package.json', 'package-lock.json', 'requirements.txt'):
            shutil.copy2(ROOT / fname, stage / fname)
        ignore = shutil.ignore_patterns('__pycache__', '*.pyc')
        for d in ('ve_cli', 'scripts', 'engine', 'assets', 'dist', 'configs'):
            shutil.copytree(ROOT / d, stage / d, ignore=ignore)

        out = tmp_path / 'out'
        out.mkdir()
        build_script = (
            'import os, setuptools.build_meta as bm\n'
            f'os.chdir({str(stage)!r})\n'
            f'print("WHEEL=" + bm.build_wheel({str(out)!r}))\n'
            f'print("EDITABLE=" + bm.build_editable({str(out)!r}))\n'
            f'print("SDIST=" + bm.build_sdist({str(out)!r}))\n'
        )
        proc = subprocess.run(
            [sys.executable, '-c', build_script],
            cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr

        kv = {}
        for line in proc.stdout.splitlines():
            for prefix in ('WHEEL=', 'EDITABLE=', 'SDIST='):
                if line.startswith(prefix):
                    kv[prefix[:-1]] = out / line[len(prefix):].strip()
        assert set(kv) == {'WHEEL', 'EDITABLE', 'SDIST'}

        # 1. Inspect wheel contents & entry points
        with zipfile.ZipFile(kv['WHEEL']) as zf:
            names = set(zf.namelist())
            for req in (
                've_cli/__init__.py',
                've_cli/__main__.py',
                've_cli/cli.py',
                've_cli/mcp.py',
                'scripts/ve.py',
                'scripts/ve_core.py',
                'scripts/ve_render.py',
                'scripts/mcp_server.py',
                'scripts/excalidraw-bundle.mjs',
                'engine/excalidraw.py',
                'engine/theme.py',
                'engine/icons.py',
                'assets/icons.json',
                'assets/tech-logos.json',
                'assets/spec.schema.json',
                'assets/ICONS-LICENSE.txt',
                'assets/fonts/fonts.css',
                'dist/assets/tokens.css',
            ):
                assert req in names, f'missing from wheel: {req}'

            assert any(n.endswith('.woff2') and n.startswith('assets/fonts/') for n in names)
            assert any(n.endswith('/share/drawing-excalidraw-figures/package.json') for n in names)
            assert any(n.endswith('/share/drawing-excalidraw-figures/package-lock.json') for n in names)
            assert any(n.endswith('/share/drawing-excalidraw-figures/mcp/claude_desktop.json') for n in names)
            assert any(n.endswith('/share/drawing-excalidraw-figures/mcp/vscode.json') for n in names)

            ep_name = next(n for n in names if n.endswith('.dist-info/entry_points.txt'))
            ep_txt = zf.read(ep_name).decode('utf-8')
            assert 've = ve_cli.cli:main' in ep_txt
            assert 've-mcp = ve_cli.mcp:main' in ep_txt

            meta_name = next(n for n in names if n.endswith('.dist-info/METADATA'))
            meta_txt = zf.read(meta_name).decode('utf-8')
            assert 'Name: drawing-excalidraw-figures' in meta_txt
            assert 'Version: 3.0.0' in meta_txt
            assert 'Requires-Dist: playwright>=1.40' in meta_txt

            # Unpack built wheel and verify ve_cli + MCP work directly from the unpacked wheel!
            unpacked = tmp_path / 'unpacked_wheel'
            zf.extractall(unpacked)

        env_unpacked = _clean_env(pythonpath=unpacked)
        p_u = subprocess.run(
            [sys.executable, '-m', 've_cli', '--presets'],
            cwd=tmp_path, env=env_unpacked, capture_output=True, text=True, timeout=15, check=False,
        )
        assert p_u.returncode == 0, p_u.stderr
        assert '258 technical presets' in p_u.stdout

        p_u_mcp = subprocess.run(
            [sys.executable, '-m', 've_cli.mcp'],
            input=(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}) + '\n').encode('utf-8'),
            cwd=tmp_path, env=env_unpacked, capture_output=True, timeout=15, check=False,
        )
        assert p_u_mcp.returncode == 0, p_u_mcp.stderr.decode('utf-8', errors='replace')
        assert json.loads(p_u_mcp.stdout.decode('utf-8').strip()) == {'jsonrpc': '2.0', 'id': 1, 'result': {}}

        # 2. Inspect editable wheel has .pth / finder & entry_points
        with zipfile.ZipFile(kv['EDITABLE']) as ef:
            enames = set(ef.namelist())
            assert any(n.endswith('.pth') for n in enames)
            assert any(n.endswith('.dist-info/entry_points.txt') for n in enames)

        # 3. Inspect sdist contents
        with tarfile.open(kv['SDIST'], 'r:gz') as tf:
            snames = set(tf.getnames())
            prefix = f'drawing_excalidraw_figures-{ve_cli.__version__}'
            for rel in (
                'pyproject.toml',
                'README.md',
                'LICENSE',
                'package.json',
                'package-lock.json',
                've_cli/__init__.py',
                'scripts/ve.py',
                'scripts/excalidraw-bundle.mjs',
                'engine/excalidraw.py',
                'assets/icons.json',
                'assets/tech-logos.json',
                'dist/assets/tokens.css',
                'configs/mcp/claude_desktop.json',
                'configs/mcp/vscode.json',
            ):
                assert f'{prefix}/{rel}' in snames, f'missing from sdist: {rel}'
