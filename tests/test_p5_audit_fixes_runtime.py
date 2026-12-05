"""Phase P5 Audit Remediation Track A — Security & Runtime Services regression tests.

Covers every Track A finding:
  1. Critical #1: MCP `validate_spec` & `render_diagram` sandboxing (`spec.palette`,
     `spec.extends`, `spec.source`, `spec.libs`, `args.palette`, `args.out_dir`,
     symlinks, system dirs, and `VE_MCP_ALLOWED_OUT_ROOTS`).
  2. Critical #2 & Low #15: `pyproject.toml` `requires-python = ">=3.11"`,
     `engine/excalidraw.py` `VE_BUNDLE_DIR` & writable cache fallback + actionable
     non-editable wheel error, and `ve_cli.cli.main` forwarding `argv` without
     mutating global `sys.argv`.
  3. High #3: YAML Billion Laughs DoS (`MAX_ALIAS_NODES`), `MAX_YAML_DEPTH` across
     YAML/OpenAPI/Terraform walkers (raises `ValueError`, never `RecursionError`),
     and `MAX_INPUT_BYTES` cap across all 5 importers.
  4. High #4 + Low #11 + Low #16: `ve_daemon.py` private `0700` per-user directory
     verification, `umask(0o177)` socket bind, symlink-safe `O_NOFOLLOW` log/lock and
     `mkstemp` meta writes, `flock` startup serialization, `VE_DAEMON_ALLOWED_ROOTS`,
     inline spec RPC sandboxing, NDJSON framing parity on errors, and `animate` RPC forwarding.
  5. High #5 & Low #14: `ve_sync_md.py` symlink confinement across all 4 rendered
     output paths (`excalidraw`, `svg`, `-light.png`, `-dark.png`) and strict hex
     `digest` validation in `render_marker_html`.
  6. Low #12: `ve_diff.py` stripping arbitrary file path `palette` strings while
     preserving built-in palette names and inline palette dicts.
"""
from __future__ import annotations

import errno
import json
import os
import pathlib
import socket
import stat
import sys
import tempfile
import threading
import time
import tomllib
import types

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _d in (str(ROOT), str(SCRIPTS), str(ENGINE)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import mcp_server  # noqa: E402
import ve  # noqa: E402
import ve_cli.cli as ve_cli_main  # noqa: E402
import ve_daemon as VD  # noqa: E402
import ve_diff as VDIFF  # noqa: E402
import ve_importers_infra as VII  # noqa: E402
import ve_render as VR  # noqa: E402
import ve_sync_md as VSM  # noqa: E402


_BASE_SPEC = {
    'elements': [
        {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Hello'},
    ],
}


def _mcp_call(srv: mcp_server.MCPServer, name: str, arguments: dict) -> dict:
    return srv.handle_message({
        'jsonrpc': '2.0',
        'id': 1,
        'method': 'tools/call',
        'params': {'name': name, 'arguments': arguments},
    })


# ═══════════════════ 1. CRITICAL #1 — MCP SANDBOXING ═══════════════════
class TestMcpSandboxing:
    @pytest.mark.parametrize('tool_name', ('validate_spec', 'render_diagram'))
    @pytest.mark.parametrize('bad_field,bad_val', [
        ('palette', '/etc/passwd'),
        ('palette', '../secret-palette.json'),
        ('extends', '/etc/passwd'),
        ('extends', './base.json'),
        ('source', '/etc/passwd'),
        ('libs', ['/tmp/custom.excalidrawlib']),
    ])
    def test_validate_and_render_block_host_fs_refs_in_spec(
        self, tool_name: str, bad_field: str, bad_val
    ):
        srv = mcp_server.MCPServer()
        bad_spec = {**_BASE_SPEC, bad_field: bad_val}
        args = {'spec': bad_spec}
        if tool_name == 'render_diagram':
            args['dry_run'] = True
        resp = _mcp_call(srv, tool_name, args)
        assert resp['result']['isError'] is True
        payload = resp['result']['structuredContent']
        assert payload['ok'] is False and payload['errors']

    def test_render_diagram_palette_arg_blocks_paths_allows_builtin_and_dict(self, tmp_path):
        srv = mcp_server.MCPServer()
        pal_file = tmp_path / 'local-pal.json'
        pal_file.write_text(json.dumps({'tokens': {'l4': ['#112233', '#DDEEFF']}}), encoding='utf-8')

        for bad_pal in (str(pal_file), '/etc/passwd', '../pal.json', 'unknown_pal', 'ocean\x00', 123, ['ocean']):
            resp = _mcp_call(srv, 'render_diagram', {
                'spec': _BASE_SPEC,
                'palette': bad_pal,
                'dry_run': True,
            })
            assert resp['result']['isError'] is True, f'palette={bad_pal!r} should be rejected'
            assert resp['result']['structuredContent']['ok'] is False

        # Built-in palette name succeeds
        r_builtin = _mcp_call(srv, 'render_diagram', {
            'spec': _BASE_SPEC,
            'palette': 'ocean',
            'dry_run': True,
        })
        assert r_builtin['result']['isError'] is False
        assert r_builtin['result']['structuredContent']['ok'] is True
        assert r_builtin['result']['structuredContent']['palette'] == 'ocean'

        # Inline dict palette succeeds
        r_dict = _mcp_call(srv, 'render_diagram', {
            'spec': _BASE_SPEC,
            'palette': {'tokens': {'l4': ['#112233', '#DDEEFF']}},
            'dry_run': True,
        })
        assert r_dict['result']['isError'] is False
        assert r_dict['result']['structuredContent']['ok'] is True

    def test_render_diagram_out_dir_blocks_system_outside_and_symlinks(self, tmp_path, monkeypatch):
        monkeypatch.delenv('VE_MCP_ALLOWED_OUT_ROOTS', raising=False)
        srv = mcp_server.MCPServer()

        # Forbidden system dirs, NUL bytes, non-strings, outside home dir
        bad_dirs = [
            '/',
            '/etc',
            '/private/etc',
            '/usr/local',
            '/bin',
            '/sbin',
            '/System/Library',
            '/Library',
            '/var/log',
            '/private/var/log',
            '/proc/self',
            '/sys',
            '/dev',
            '/boot',
            '/root',
            'C:\\Windows\\System32',
            str(pathlib.Path.home() / '.ssh'),
            str(tmp_path) + '\x00evil',
            12345,
            '',
        ]
        for bad in bad_dirs:
            resp = _mcp_call(srv, 'render_diagram', {
                'spec': _BASE_SPEC,
                'out_dir': bad,
                'dry_run': True,
            })
            assert resp['result']['isError'] is True, f'out_dir={bad!r} should be rejected'

        # Direct symlink target rejected even if pointing inside tmp_path
        real_dir = tmp_path / 'real_out'
        real_dir.mkdir()
        direct_link = tmp_path / 'direct_link'
        direct_link.symlink_to(real_dir)
        r_sym = _mcp_call(srv, 'render_diagram', {
            'spec': _BASE_SPEC,
            'out_dir': str(direct_link),
            'dry_run': True,
        })
        assert r_sym['result']['isError'] is True

        # Existing parent symlink escape (even to inside tmp_path or /etc) rejected
        parent_link = tmp_path / 'parent_link'
        parent_link.symlink_to(real_dir)
        r_psym = _mcp_call(srv, 'render_diagram', {
            'spec': _BASE_SPEC,
            'out_dir': str(parent_link / 'nested'),
            'dry_run': True,
        })
        assert r_psym['result']['isError'] is True

        # Valid directory under tmp_path succeeds by default
        ok_dir = tmp_path / 'valid_out'
        r_ok = _mcp_call(srv, 'render_diagram', {
            'spec': _BASE_SPEC,
            'out_dir': str(ok_dir),
            'dry_run': True,
        })
        assert r_ok['result']['isError'] is False
        assert r_ok['result']['structuredContent']['ok'] is True

    def test_render_diagram_honors_ve_mcp_allowed_out_roots(self, tmp_path, monkeypatch):
        allowed = tmp_path / 'allowed_zone'
        allowed.mkdir()
        disallowed = tmp_path / 'other_zone'
        disallowed.mkdir()

        monkeypatch.setenv('VE_MCP_ALLOWED_OUT_ROOTS', str(allowed))
        srv = mcp_server.MCPServer()

        r_in = _mcp_call(srv, 'render_diagram', {
            'spec': _BASE_SPEC,
            'out_dir': str(allowed / 'sub'),
            'dry_run': True,
        })
        assert r_in['result']['isError'] is False
        assert r_in['result']['structuredContent']['ok'] is True

        r_out = _mcp_call(srv, 'render_diagram', {
            'spec': _BASE_SPEC,
            'out_dir': str(disallowed),
            'dry_run': True,
        })
        assert r_out['result']['isError'] is True
        assert 'outside allowed' in r_out['result']['structuredContent']['errors'][0]


# ═══════════════════ 2. CRITICAL #2 & LOW #15 — PACKAGING, CLI & BUNDLES ═══════════════════
class TestPackagingCliAndBundles:
    def test_pyproject_requires_python_311_without_310_classifier(self):
        data = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
        proj = data['project']
        assert proj['requires-python'] == '>=3.11'
        assert 'Programming Language :: Python :: 3.10' not in proj['classifiers']
        assert 'Programming Language :: Python :: 3.11' in proj['classifiers']

    def test_engine_excalidraw_bundle_dir_env_fallback_and_wheel_error(self, tmp_path, monkeypatch):
        import excalidraw as exca

        # 1. Explicit VE_BUNDLE_DIR override
        custom_bdir = tmp_path / 'custom_bundles'
        custom_bdir.mkdir()
        (custom_bdir / 've.bundle.js').write_text('// prebuilt slim', encoding='utf-8')
        monkeypatch.setenv('VE_BUNDLE_DIR', str(custom_bdir))
        assert exca.resolve_bundle_dir() == custom_bdir.resolve()
        # _ensure_bundle succeeds cleanly using prebuilt bundle even without node_modules
        fake_root = tmp_path / 'wheel_root'
        fake_root.mkdir()
        monkeypatch.setattr(exca, 'ROOT', fake_root)
        assert exca._ensure_bundle(prefer_slim=True) == (custom_bdir / 've.bundle.js').resolve()

        # 2. Read-only ROOT/.cache falls back to $XDG_CACHE_HOME/drawing-excalidraw-figures
        monkeypatch.delenv('VE_BUNDLE_DIR', raising=False)
        xdg_dir = tmp_path / 'xdg_cache'
        monkeypatch.setenv('XDG_CACHE_HOME', str(xdg_dir))
        ro_root = tmp_path / 'readonly_wheel'
        ro_root.mkdir()
        os.chmod(ro_root, 0o555)
        try:
            monkeypatch.setattr(exca, 'ROOT', ro_root)
            resolved_dir = exca.resolve_bundle_dir()
            assert resolved_dir == xdg_dir / 'drawing-excalidraw-figures'

            # 3. Missing prebuilt bundles in non-editable wheel raises actionable error
            with pytest.raises(SystemExit) as exc_info:
                exca._ensure_bundle(prefer_slim=True)
            msg = str(exc_info.value)
            assert 'VE_BUNDLE_DIR' in msg and 'VE_ROOT' in msg
            assert 'Run from editable checkout' in msg
        finally:
            os.chmod(ro_root, 0o755)

    def test_ve_cli_main_forwards_argv_without_mutating_sys_argv(self, monkeypatch):
        observed_sys_argv: list[list[str]] = []
        observed_passed: list[list[str] | None] = []
        orig_argv = list(sys.argv)

        def _spy_ve_main(argv=None):
            observed_sys_argv.append(list(sys.argv))
            observed_passed.append(list(argv) if argv is not None else None)
            return 0

        monkeypatch.setattr(ve, 'main', _spy_ve_main)
        rc = ve_cli_main.main(['--presets'])
        assert rc == 0
        assert observed_passed == [['--presets']]
        assert observed_sys_argv == [orig_argv]
        assert sys.argv == orig_argv


# ═══════════════════ 3. HIGH #3 — YAML BILLION LAUGHS & RECURSION CAPS ═══════════════════
class TestInfraImportersDosAndDepth:
    def test_yaml_billion_laughs_raises_value_error_fast(self):
        lines = ['a: &a ["lol", "lol", "lol", "lol", "lol", "lol", "lol", "lol", "lol"]']
        prev = 'a'
        for ch in 'bcdefghijklmno':
            refs = ', '.join(f'*{prev}' for _ in range(9))
            lines.append(f'{ch}: &{ch} [{refs}]')
            prev = ch
        payload = '\n'.join(lines) + '\n'

        t0 = time.monotonic()
        with pytest.raises(ValueError, match='budget'):
            VII.parse_yaml(payload)
        elapsed = time.monotonic() - t0
        assert elapsed < 0.2, f'Billion Laughs guard too slow: {elapsed:.3f}s'

    def test_yaml_merge_key_billion_laughs_raises_value_error_fast(self):
        lines = [
            'a: &a',
            '  k1: v1',
            '  k2: v2',
        ]
        prev = 'a'
        for i in range(1, 16):
            cur = f'm{i}'
            lines.append(f'{cur}: &{cur}')
            lines.append(f'  <<: *{prev}')
            for j in range(4):
                lines.append(f'  r{j}: *{prev}')
            prev = cur
        payload = '\n'.join(lines) + '\n'

        t0 = time.monotonic()
        with pytest.raises(ValueError, match='budget'):
            VII.parse_yaml(payload)
        assert (time.monotonic() - t0) < 0.2

    def test_deeply_nested_yaml_and_openapi_and_terraform_raise_value_error(self):
        # 1. 200-deep YAML block mapping
        deep_block = '\n'.join('  ' * i + f'k{i}:' for i in range(200)) + '\n' + '  ' * 200 + 'leaf: 1\n'
        with pytest.raises(ValueError, match='depth'):
            VII.parse_yaml(deep_block)

        # 2. 200-deep YAML flow list (non-JSON single-quoted scalar so it hits flow parser)
        deep_flow = 'root: ' + '[' * 200 + "'x'" + ']' * 200 + '\n'
        with pytest.raises(ValueError, match='depth'):
            VII.parse_yaml(deep_flow)

        # 3. 200-deep OpenAPI JSON (both via import_openapi and direct walkers)
        nested: dict = {'$ref': '#/components/schemas/Leaf'}
        for _ in range(200):
            nested = {'nested': nested}
        openapi_doc = {
            'openapi': '3.0.3',
            'info': {'title': 'Deep', 'version': '1.0'},
            'paths': {'/x': {'get': {'responses': {'200': nested}}}},
        }
        with pytest.raises(ValueError, match='depth'):
            VII.import_openapi(json.dumps(openapi_doc))
        with pytest.raises(ValueError, match='depth'):
            VII._collect_openapi_refs(nested, [])

        deep_prop: dict = {'type': 'string'}
        for _ in range(200):
            deep_prop = {'type': 'array', 'items': deep_prop}
        with pytest.raises(ValueError, match='depth'):
            VII._openapi_prop_type(deep_prop)

        # 4. 200-deep Terraform JSON & direct walkers
        deep_expr: dict = {'references': ['aws_s3_bucket.a.id']}
        for _ in range(200):
            deep_expr = {'inner': deep_expr}
        with pytest.raises(ValueError, match='depth'):
            VII._tf_collect_expr_refs(deep_expr, set())

        deep_mod: dict = {'address': 'module.leaf', 'resources': []}
        for i in range(200):
            deep_mod = {'address': f'module.m{i}', 'resources': [], 'child_modules': [deep_mod]}
        tf_doc = {'format_version': '1.0', 'values': {'root_module': deep_mod}}
        with pytest.raises(ValueError, match='depth'):
            VII._parse_terraform_json(tf_doc)
        with pytest.raises(ValueError, match='depth'):
            VII.import_terraform(json.dumps(tf_doc))

    def test_input_size_cap_enforced_across_all_importers(self, monkeypatch):
        monkeypatch.setattr(VII, 'MAX_INPUT_BYTES', 256)
        big = 'a' * 300
        with pytest.raises(ValueError, match='maximum allowed size'):
            VII.parse_yaml_docs(big)
        for fn in (VII.import_k8s, VII.import_gha, VII.import_prisma, VII.import_openapi, VII.import_terraform):
            with pytest.raises(ValueError, match='maximum allowed size'):
                fn(big)


# ═══════════════════ 4. HIGH #4 + LOW #11 + LOW #16 — HARDENED DAEMON ═══════════════════
class TestDaemonSecurityAndFraming:
    @pytest.fixture
    def sock_path(self):
        with tempfile.TemporaryDirectory(prefix='ved-sec-', dir='/tmp') as d:
            p = pathlib.Path(d) / 'd.sock'
            try:
                yield p
            finally:
                try:
                    VD.stop_daemon(socket_path=p, timeout=2.0)
                except Exception:
                    pass

    def test_private_dir_verification_xdg_readonly_and_squatting(self, tmp_path, monkeypatch):
        monkeypatch.delenv('VE_DAEMON_SOCKET', raising=False)

        # 1. Valid 0700 XDG_RUNTIME_DIR is used for read-only repo root
        xdg_ok = tmp_path / 'xdg_ok'
        xdg_ok.mkdir(mode=0o700)
        os.chmod(xdg_ok, 0o700)
        ro_repo = tmp_path / 'ro_repo'
        ro_repo.mkdir()
        os.chmod(ro_repo, 0o555)
        try:
            # Ensure XDG path is short enough (< 95 bytes); use /tmp dir for short path
            with tempfile.TemporaryDirectory(prefix='vx-', dir='/tmp') as short_xdg:
                os.chmod(short_xdg, 0o700)
                monkeypatch.setenv('XDG_RUNTIME_DIR', short_xdg)
                sock_p = VD.default_socket_path(repo_root=ro_repo)
                assert sock_p.parent == pathlib.Path(short_xdg) / 've-daemon'
                assert stat.S_IMODE(sock_p.parent.lstat().st_mode) == 0o700

                # Squatted symlink inside valid XDG_RUNTIME_DIR raises PermissionError
                bad_sub = pathlib.Path(short_xdg) / 've-daemon'
                bad_sub.rmdir()
                target = tmp_path / 'real_t'
                target.mkdir(mode=0o700)
                bad_sub.symlink_to(target)
                with pytest.raises(PermissionError, match='symlink'):
                    VD.default_socket_path(repo_root=ro_repo)
        finally:
            os.chmod(ro_repo, 0o755)

        # 2. Direct _ensure_private_dir checks: symlink, regular file, insecure perms, wrong uid
        sym_dir = tmp_path / 'sym_dir'
        sym_dir.symlink_to(xdg_ok)
        with pytest.raises(PermissionError, match='symlink'):
            VD._ensure_private_dir(sym_dir)

        reg_file = tmp_path / 'not_a_dir'
        reg_file.write_text('squat', encoding='utf-8')
        with pytest.raises(PermissionError, match='not a directory'):
            VD._ensure_private_dir(reg_file)

        wide_dir = tmp_path / 'wide_dir'
        wide_dir.mkdir()
        os.chmod(wide_dir, 0o755)
        with pytest.raises(PermissionError, match='insecure permissions'):
            VD._ensure_private_dir(wide_dir)

        # Wrong uid simulated via monkeypatched os.lstat
        good_dir = tmp_path / 'good_dir'
        good_dir.mkdir(mode=0o700)
        os.chmod(good_dir, 0o700)
        real_st = os.lstat(good_dir)
        fake_st = os.stat_result((
            real_st.st_mode, real_st.st_ino, real_st.st_dev, real_st.st_nlink,
            os.getuid() + 1, real_st.st_gid, real_st.st_size,
            real_st.st_atime, real_st.st_mtime, real_st.st_ctime,
        ))
        orig_lstat = os.lstat
        monkeypatch.setattr(os, 'lstat', lambda p: fake_st if pathlib.Path(p) == good_dir else orig_lstat(p))
        with pytest.raises(PermissionError, match='owned by uid'):
            VD._ensure_private_dir(good_dir)

    def test_symlink_rejected_for_log_meta_and_lock(self, sock_path, tmp_path):
        victim = tmp_path / 'victim.txt'
        victim.write_text('original-secret', encoding='utf-8')

        # 1. Symlink at .log rejected by _open_private_log (O_NOFOLLOW -> ELOOP)
        log_p = VD.log_path_for(sock_path)
        log_p.symlink_to(victim)
        with pytest.raises(OSError) as exc_log:
            VD._open_private_log(log_p)
        assert exc_log.value.errno in (errno.ELOOP, errno.EMLINK, errno.EPERM) or isinstance(
            exc_log.value, PermissionError
        )
        assert victim.read_text(encoding='utf-8') == 'original-secret'
        log_p.unlink()

        # 2. Symlink at .meta.json rejected by _write_private_json and DaemonServer.start()
        meta_p = VD.meta_path_for(sock_path)
        meta_p.symlink_to(victim)
        with pytest.raises(PermissionError):
            VD._write_private_json(meta_p, {'pid': 1})
        assert victim.read_text(encoding='utf-8') == 'original-secret'

        srv = VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True})
        with pytest.raises(PermissionError):
            srv.start()
        assert victim.read_text(encoding='utf-8') == 'original-secret'
        meta_p.unlink()

        # 3. Symlink at .lock rejected by _startup_lock (O_NOFOLLOW) and DaemonServer.start()
        lock_p = VD.lock_path_for(sock_path)
        lock_p.unlink(missing_ok=True)
        lock_p.symlink_to(victim)
        with pytest.raises(OSError):
            with VD._startup_lock(lock_p):
                pass
        srv2 = VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True})
        with pytest.raises(OSError):
            srv2.start()
        assert victim.read_text(encoding='utf-8') == 'original-secret'

    def test_ndjson_error_responses_preserve_ndjson_framing(self, sock_path):
        with VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True}):
            # Malformed NDJSON syntax -> NDJSON reply (starts with '{', ends with '\n')
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(3.0)
                s.connect(str(sock_path))
                s.sendall(b'{not valid json\n')
                raw = s.recv(4096)
            assert raw.startswith(b'{'), f'expected NDJSON error, got binary header: {raw[:8]!r}'
            assert raw.endswith(b'\n')
            obj = json.loads(raw.decode('utf-8'))
            assert obj['ok'] is False and obj['code'] == 'INVALID_JSON'

            # Invalid UTF-8 inside NDJSON frame -> still NDJSON reply
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(3.0)
                s.connect(str(sock_path))
                s.sendall(b'{\xff\xfe\n')
                raw2 = s.recv(4096)
            assert raw2.startswith(b'{') and raw2.endswith(b'\n')
            obj2 = json.loads(raw2.decode('utf-8'))
            assert obj2['ok'] is False and obj2['code'] == 'INVALID_JSON'

    def test_inline_spec_rpc_sandboxing_and_allowed_roots_env(self, sock_path, tmp_path, monkeypatch):
        allowed = tmp_path / 'daemon_allowed'
        allowed.mkdir()
        outside = tmp_path / 'daemon_outside'
        outside.mkdir()
        monkeypatch.setenv('VE_DAEMON_ALLOWED_ROOTS', str(allowed))

        with VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True}):
            # Out-of-root rejected via VE_DAEMON_ALLOWED_ROOTS
            r_out = VD.send_request(sock_path, {
                'cmd': 'render',
                'spec': _BASE_SPEC,
                'out_dir': str(outside),
                'name': 'ok',
            })
            assert r_out['ok'] is False and r_out['code'] == 'INVALID_PARAMS'

            # External filesystem refs inside inline spec or top-level RPC rejected
            bad_reqs = [
                {'cmd': 'render', 'spec': {**_BASE_SPEC, 'extends': '/etc/passwd'}, 'out_dir': str(allowed)},
                {'cmd': 'render', 'spec': {**_BASE_SPEC, 'source': '/etc/passwd'}, 'out_dir': str(allowed)},
                {'cmd': 'render', 'spec': {**_BASE_SPEC, 'palette': '/etc/passwd'}, 'out_dir': str(allowed)},
                {'cmd': 'render', 'spec': {**_BASE_SPEC, 'libs': ['/tmp/a.excalidrawlib']}, 'out_dir': str(allowed)},
                {'cmd': 'render', 'spec': _BASE_SPEC, 'palette': '/etc/passwd', 'out_dir': str(allowed)},
                {'cmd': 'render', 'spec': _BASE_SPEC, 'source': '/etc/passwd', 'out_dir': str(allowed)},
                {'cmd': 'render', 'spec': _BASE_SPEC, 'libs': ['/tmp/a.excalidrawlib'], 'out_dir': str(allowed)},
            ]
            for breq in bad_reqs:
                resp = VD.send_request(sock_path, breq)
                assert resp['ok'] is False and resp['code'] == 'INVALID_PARAMS', f'should reject {breq}'

            # Built-in palette & inline dict palette inside allowed root succeed
            r_ok1 = VD.send_request(sock_path, {
                'cmd': 'render',
                'spec': _BASE_SPEC,
                'palette': 'ocean',
                'out_dir': str(allowed),
            })
            assert r_ok1['ok'] is True

            r_ok2 = VD.send_request(sock_path, {
                'cmd': 'render',
                'spec': _BASE_SPEC,
                'palette': {'tokens': {'l4': ['#112233', '#DDEEFF']}},
                'out_dir': str(allowed),
            })
            assert r_ok2['ok'] is True

    def test_animate_rpc_forwarding_and_validation(self, sock_path, tmp_path, monkeypatch):
        seen_animate: list[str | None] = []

        # 1. End-to-end client -> DaemonServer -> validated req
        with VD.DaemonServer(
            socket_path=sock_path,
            renderer=lambda req: (seen_animate.append(req.get('animate')), {'ok': True})[1],
        ):
            r_ok = VD.render_via_daemon(
                _BASE_SPEC,
                out_dir=tmp_path,
                animate='pulse',
                auto_start=False,
                socket_path=sock_path,
            )
            assert r_ok['ok'] is True
            assert seen_animate == ['pulse']

            r_bad = VD.render_via_daemon(
                _BASE_SPEC,
                out_dir=tmp_path,
                animate='bogus_mode',
                auto_start=False,
                socket_path=sock_path,
            )
            assert r_bad['ok'] is False and r_bad['code'] == 'INVALID_PARAMS'

        # 2. _PlaywrightWorker._execute_render forwards animate to ve_render.render_spec
        captured_kw: dict = {}

        def _fake_render_spec(spec, out_dir, **kw):
            captured_kw.update(kw)
            return {'ok': True, 'name': kw.get('name', 'figure'), 'elements': 1, 'errors': [], 'warnings': [], 'outputs': {}}

        monkeypatch.setattr(VR, 'render_spec', _fake_render_spec)
        worker = VD._PlaywrightWorker(repo_root=ROOT)
        try:
            validated = VD._validate_render_request({
                'spec': _BASE_SPEC,
                'out_dir': str(tmp_path),
                'dry_run': True,
                'animate': 'steps',
            })
            res = worker.render(validated)
            assert res['ok'] is True
            assert captured_kw.get('animate') == 'steps'
        finally:
            worker.close()

    def test_startup_flock_serializes_concurrent_spawns(self, sock_path):
        results: list[str] = []
        lock = threading.Lock()
        servers: list[VD.DaemonServer] = []

        def _start_one():
            srv = VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True})
            try:
                srv.start_background()
                with lock:
                    servers.append(srv)
                    results.append('started')
            except VD.DaemonAlreadyRunningError:
                with lock:
                    results.append('already_running')

        t1 = threading.Thread(target=_start_one)
        t2 = threading.Thread(target=_start_one)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)
        try:
            assert sorted(results) == ['already_running', 'started']
            assert len(servers) == 1
        finally:
            for s in servers:
                s.stop()


# ═══════════════════ 5. HIGH #5 & LOW #14 — SYNC-MD SYMLINKS & DIGEST ═══════════════════
class TestSyncMdSymlinksAndDigest:
    @pytest.mark.parametrize('preplant_name', ('arch.excalidraw', 'arch.svg', 'arch-light.png', 'arch-dark.png'))
    @pytest.mark.parametrize('inside_target', (False, True))
    def test_sync_md_rejects_preplanted_symlinks_across_all_outputs(
        self, tmp_path, preplant_name: str, inside_target: bool
    ):
        md_file = tmp_path / 'doc.md'
        md_file.write_text(
            f'```excalidraw name=arch\n{json.dumps(_BASE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        diagrams = tmp_path / 'diagrams'
        diagrams.mkdir()
        target = (diagrams / 'innocent.txt') if inside_target else (tmp_path / 'outside_victim.txt')
        target.write_text('untouched-data', encoding='utf-8')
        (diagrams / preplant_name).symlink_to(target)

        render_called = []
        summary = VSM.sync_markdown_files(
            [md_file],
            format='png',
            renderer=lambda *_a, **_kw: (render_called.append(True), {'ok': True})[1],
        )
        assert summary.ok is False
        assert any('symlink' in err.lower() for err in summary.errors)
        assert render_called == [], 'renderer must NOT be called when any output path is a symlink'
        assert target.read_text(encoding='utf-8') == 'untouched-data'

    def test_ensure_within_dir_rejects_parent_symlink_inside_assets(self, tmp_path):
        assets = tmp_path / 'diagrams'
        assets.mkdir()
        real_sub = assets / 'real_sub'
        real_sub.mkdir()
        link_sub = assets / 'link_sub'
        link_sub.symlink_to(real_sub)

        with pytest.raises(VSM.Loi, match='symlink'):
            VSM._ensure_within_dir(link_sub / 'fig.svg', assets)

    def test_render_marker_html_validates_hex_digest(self):
        # Valid 8-64 hex digests succeed
        ok_html = VSM.render_marker_html(name='arch', digest='deadbeef0123', alt='Arch', fmt='png')
        assert 'hash="deadbeef0123"' in ok_html

        # Comment breakout / non-hex / wrong-length digests raise ValueError
        for bad_digest in (
            'deadbeef --> <script>alert(1)</script> <!--',
            'abc123',            # too short (< 8)
            'a' * 65,            # too long (> 64)
            'zzzzzzzzzzzz',      # non-hex
            'deadbeef" onclick="x',
            '',
            None,
        ):
            with pytest.raises(ValueError, match='invalid digest'):
                VSM.render_marker_html(name='arch', digest=bad_digest, alt='Arch', fmt='png')  # type: ignore[arg-type]


# ═══════════════════ 6. LOW #12 — VE_DIFF PALETTE SANITIZATION ═══════════════════
class TestDiffPaletteSanitization:
    def test_diff_specs_strips_file_path_palette_preserves_builtin_and_dict(self):
        old_base = {
            'layout': 'dag-lr',
            'elements': [{'t': 'box', 'id': 'a', 'text': 'A'}],
        }
        new_base = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'A'},
                {'t': 'box', 'id': 'b', 'text': 'B'},
            ],
        }

        # 1. Untrusted file path in new_spec and old_spec -> stripped completely
        res_strip = VDIFF.diff_specs(
            {**old_base, 'palette': '/etc/passwd'},
            {**new_base, 'palette': '../../secrets/pal.json'},
        )
        assert 'palette' not in res_strip.spec

        # 2. Untrusted path in new_spec falls back to safe built-in in old_spec
        res_fb = VDIFF.diff_specs(
            {**old_base, 'palette': 'ocean'},
            {**new_base, 'palette': '/etc/passwd'},
        )
        assert res_fb.spec.get('palette') == 'ocean'

        # 3. Built-in palette in new_spec is preserved
        res_builtin = VDIFF.diff_specs(old_base, {**new_base, 'palette': 'ocean'})
        assert res_builtin.spec.get('palette') == 'ocean'

        # 4. Inline dict palette is preserved (and deep-copied)
        inline_pal = {'tokens': {'l4': ['#112233', '#DDEEFF']}}
        res_dict = VDIFF.diff_specs(old_base, {**new_base, 'palette': inline_pal})
        assert res_dict.spec.get('palette') == inline_pal
        assert res_dict.spec['palette'] is not inline_pal
