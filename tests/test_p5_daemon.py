"""Comprehensive tests for Phase P5 Item #2: Warm Renderer Daemon (`scripts/ve_daemon.py`).

Fast tests (no Chromium required, run with `pytest -m "not slow"`):
  - `default_socket_path` short-path preservation & >95-byte `/tmp/ve-daemon-<uid>-<hash8>.sock` fallback
  - Socket & sibling `.meta.json` `0600` permissions and metadata fields
  - Full `ping`, `status`, `render`, `shutdown` RPC lifecycle (length-prefixed & NDJSON)
  - Idle auto-shutdown firing cleanly after short timeout and resetting on requests
  - Bad spec / `Loi(SystemExit)` / `SystemExit` / `RuntimeError` resilience without killing daemon
  - `_PlaywrightWorker` mocked browser crash (`TargetClosedError`) recovery & bundle freshness reload
  - Oversized payload (>16 MiB) rejection, command allowlist, path traversal & system dir blocking
  - Stale socket cleanup on startup and refusal to clobber a live daemon or regular file
  - Detached CLI `start` / `status` / `stop` subprocess round-trip (`--no-warmup`)

Slow E2E test (`@pytest.mark.slow`):
  - Real Chromium warm daemon boot → 2 warm renders of `examples/01-request-flow.json` →
    verifies outputs, significant speedup vs cold boot, bad-spec resilience, and clean
    `stop_daemon()` removing socket, `.meta.json`, and Chromium/daemon processes.
"""
from __future__ import annotations

import json
import os
import pathlib
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time
import types

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ve_core as _vc  # noqa: E402
import ve_daemon as VD  # noqa: E402
import ve_render as _vr  # noqa: E402

EXAMPLE_01 = ROOT / 'examples' / '01-request-flow.json'
DAEMON_PY = ROOT / 'scripts' / 've_daemon.py'


@pytest.fixture
def sock_path():
    """Provide a short `/tmp/.../d.sock` path guaranteed < 95 bytes on macOS."""
    with tempfile.TemporaryDirectory(prefix='ved-', dir='/tmp') as d:
        p = pathlib.Path(d) / 'd.sock'
        try:
            yield p
        finally:
            try:
                VD.stop_daemon(socket_path=p, timeout=2.0)
            except Exception:
                pass


# ═══════════════════════════ 1. PATHS & PERMISSIONS ═══════════════════════════
class TestSocketPathsAndPermissions:
    def test_default_socket_path_short_and_long_fallback(self, monkeypatch):
        monkeypatch.delenv('VE_DAEMON_SOCKET', raising=False)
        monkeypatch.delenv('XDG_RUNTIME_DIR', raising=False)

        short_root = pathlib.Path('/tmp/ve-short')
        p_short = VD.default_socket_path(repo_root=short_root)
        assert p_short == short_root.resolve() / '.cache' / 've-daemon.sock'
        assert len(str(p_short).encode('utf-8')) <= VD.MAX_UNIX_SOCK_BYTES

        # Construct a >95-byte repo path to trigger macOS AF_UNIX private-dir fallback
        long_root = pathlib.Path('/tmp') / ('a' * 35) / ('b' * 35) / ('c' * 35)
        p_long = VD.default_socket_path(repo_root=long_root)
        assert p_long.parent == pathlib.Path('/tmp') / f've-daemon-{os.getuid()}'
        assert stat.S_IMODE(p_long.parent.lstat().st_mode) == 0o700
        assert p_long.name.startswith('ve-daemon-')
        assert p_long.name.endswith('.sock')
        assert len(str(p_long).encode('utf-8')) <= VD.MAX_UNIX_SOCK_BYTES
        # Deterministic for the same root, distinct for a different long root
        assert p_long == VD.default_socket_path(repo_root=long_root)
        p_long2 = VD.default_socket_path(repo_root=long_root / 'other')
        assert p_long2 != p_long

    def test_default_socket_path_env_override(self, monkeypatch):
        monkeypatch.setenv('VE_DAEMON_SOCKET', '/tmp/custom-ve-test.sock')
        assert VD.default_socket_path() == pathlib.Path('/tmp/custom-ve-test.sock')
        # Explicit repo_root bypasses env override
        assert VD.default_socket_path(repo_root='/tmp/r') == pathlib.Path('/tmp/r').resolve() / '.cache' / 've-daemon.sock'

    def test_socket_and_meta_permissions_0600(self, sock_path):
        srv = VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True})
        with srv:
            assert sock_path.exists()
            assert srv.meta_path.exists()

            sock_mode = stat.S_IMODE(sock_path.lstat().st_mode)
            meta_mode = stat.S_IMODE(srv.meta_path.lstat().st_mode)
            assert sock_mode == 0o600, f'expected 0600 socket perms, got {oct(sock_mode)}'
            assert meta_mode == 0o600, f'expected 0600 meta perms, got {oct(meta_mode)}'

            meta = json.loads(srv.meta_path.read_text(encoding='utf-8'))
            assert meta['pid'] == os.getpid()
            assert meta['socket'] == str(sock_path)
            assert isinstance(meta['started_at'], float)
            assert meta['idle_timeout'] == VD.DEFAULT_IDLE_TIMEOUT
            assert meta['protocol_version'] == VD.PROTOCOL_VERSION
            assert isinstance(meta['bundle_mtime'], (int, float))

        assert not sock_path.exists()
        assert not srv.meta_path.exists()


# ═══════════════════════════ 2. LIFECYCLE & RPC ═══════════════════════════
class TestLifecycleAndRPC:
    def test_ping_status_render_shutdown_lifecycle(self, sock_path, tmp_path):
        seen_reqs: list[dict] = []

        def fake_render(req: dict) -> dict:
            seen_reqs.append(req)
            out_dir = req['out_dir']
            svg_p = out_dir / f"{req['name']}.svg"
            svg_p.write_text('<svg/>', encoding='utf-8')
            return {
                'ok': True,
                'name': req['name'],
                'elements': 7,
                'width': 420.0,
                'height': 180.0,
                'scale': 1.0,
                'smallestText': 14.0,
                'style': req['style'] or 'sketch',
                'palette': req['palette'] or 'default',
                'outputs': {'svg': str(svg_p)},
            }

        srv = VD.DaemonServer(socket_path=sock_path, idle_timeout=60.0, renderer=fake_render)
        srv.start_background()
        try:
            # 1. ping
            pong = VD.ping_daemon(socket_path=sock_path)
            assert pong is not None
            assert pong['ok'] is True and pong['pong'] is True
            assert pong['pid'] == os.getpid()
            assert pong['protocol_version'] == VD.PROTOCOL_VERSION

            # 2. status before render
            st0 = VD.daemon_status(socket_path=sock_path)
            assert st0['running'] is True
            assert st0['pid'] == os.getpid()
            assert st0['renders'] == 0
            assert st0['uptime_s'] >= 0.0
            assert st0['idle_s'] >= 0.0
            assert st0['socket'] == str(sock_path)

            # 3. render via client API with full options
            spec = {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'Hi'}]}
            res = VD.render_via_daemon(
                spec,
                out_dir=tmp_path,
                name='demo',
                style='clean',
                palette='ocean',
                scale=2.0,
                svg_only=True,
                strict=True,
                pdf=True,
                auto_start=False,
                socket_path=sock_path,
            )
            assert res['ok'] is True
            assert res['name'] == 'demo'
            assert res['elements'] == 7
            assert (tmp_path / 'demo.svg').is_file()

            assert len(seen_reqs) == 1
            r0 = seen_reqs[0]
            assert r0['style'] == 'clean'
            assert r0['palette'] == 'ocean'
            assert r0['scale'] == 2.0
            assert r0['svg_only'] is True
            assert r0['strict'] is True
            assert r0['pdf'] is True
            assert r0['page'] == (tmp_path / 'demo.pdf').resolve()

            # 4. NDJSON framing also works over raw AF_UNIX socket
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as raw_s:
                raw_s.settimeout(3.0)
                raw_s.connect(str(sock_path))
                raw_s.sendall(b'{"cmd":"ping"}\n')
                line = raw_s.recv(4096)
            assert line.endswith(b'\n')
            nd_resp = json.loads(line.decode('utf-8'))
            assert nd_resp['ok'] is True and nd_resp['pong'] is True

            # 5. status after render
            st1 = VD.daemon_status(socket_path=sock_path)
            assert st1['running'] is True
            assert st1['renders'] == 1

            # 6. shutdown via stop_daemon()
            stopped = VD.stop_daemon(socket_path=sock_path, timeout=3.0)
            assert stopped is True
            assert not sock_path.exists()
            assert not srv.meta_path.exists()

            # 7. status after stop
            st2 = VD.daemon_status(socket_path=sock_path)
            assert st2['running'] is False
            assert st2['pid'] is None
            assert VD.stop_daemon(socket_path=sock_path, timeout=1.0) is False
        finally:
            srv.stop()

    def test_render_via_daemon_auto_start_false_raises_when_stopped(self, sock_path):
        with pytest.raises(VD.DaemonNotRunningError):
            VD.render_via_daemon(
                {'elements': []},
                auto_start=False,
                socket_path=sock_path,
            )


# ═══════════════════════════ 3. IDLE AUTO-SHUTDOWN ═══════════════════════════
class TestIdleAutoShutdown:
    def test_idle_timeout_resets_on_activity_then_exits_cleanly(self, sock_path):
        srv = VD.DaemonServer(
            socket_path=sock_path,
            idle_timeout=0.35,
            renderer=lambda req: {'ok': True},
        )
        srv.start_background()
        try:
            assert VD.ping_daemon(socket_path=sock_path) is not None
            # Keep alive past initial 0.35s window by sending a ping at 0.18s
            time.sleep(0.18)
            assert VD.ping_daemon(socket_path=sock_path) is not None
            time.sleep(0.18)
            assert VD.ping_daemon(socket_path=sock_path) is not None

            # Now stop sending traffic — daemon must auto-shutdown cleanly
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if not sock_path.exists() and not srv.meta_path.exists():
                    break
                time.sleep(0.04)

            assert not sock_path.exists(), 'socket should be removed on idle exit'
            assert not srv.meta_path.exists(), 'meta file should be removed on idle exit'
            assert VD.daemon_status(socket_path=sock_path)['running'] is False
        finally:
            srv.stop()


# ═══════════════════════════ 4. RESILIENCE & RECOVERY ═══════════════════════════
class TestResilienceAndRecovery:
    def test_bad_spec_loi_systemexit_and_runtime_error_keep_daemon_alive(self, sock_path, tmp_path):
        calls = {'n': 0}

        def flaky_renderer(req: dict) -> dict:
            calls['n'] += 1
            if calls['n'] == 1:
                raise _vc.Loi('✗ invalid element type "bogus"')
            if calls['n'] == 2:
                raise SystemExit('unexpected sys.exit in renderer')
            if calls['n'] == 3:
                raise RuntimeError('transient rendering failure')
            return {'ok': True, 'name': req['name'], 'elements': 3}

        spec = {'elements': [{'t': 'box', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'OK'}]}
        with VD.DaemonServer(socket_path=sock_path, idle_timeout=30.0, renderer=flaky_renderer):
            r1 = VD.render_via_daemon(spec, out_dir=tmp_path, auto_start=False, socket_path=sock_path)
            assert r1['ok'] is False
            assert 'invalid element type "bogus"' in r1['error']
            assert r1['errors'] == ['invalid element type "bogus"']

            r2 = VD.render_via_daemon(spec, out_dir=tmp_path, auto_start=False, socket_path=sock_path)
            assert r2['ok'] is False
            assert 'SystemExit' in r2['error']

            r3 = VD.render_via_daemon(spec, out_dir=tmp_path, auto_start=False, socket_path=sock_path)
            assert r3['ok'] is False
            assert 'RuntimeError' in r3['error']

            # Subsequent render MUST succeed on the exact same live daemon
            r4 = VD.render_via_daemon(spec, out_dir=tmp_path, auto_start=False, socket_path=sock_path)
            assert r4['ok'] is True
            assert r4['elements'] == 3

            st = VD.daemon_status(socket_path=sock_path)
            assert st['running'] is True
            assert st['renders'] == 4

    def test_playwright_worker_bundle_reload_and_crash_recovery(self, tmp_path, monkeypatch):
        """Verify `_PlaywrightWorker` reloads pages when bundle mtime changes and restarts after crash."""
        fake_repo = tmp_path / 'repo'
        (fake_repo / '.cache').mkdir(parents=True)
        (fake_repo / 'dist' / 'assets').mkdir(parents=True)
        (fake_repo / 'engine').mkdir(parents=True)
        ve_bundle = fake_repo / '.cache' / 've.bundle.js'
        ve_bundle.write_text('// v1', encoding='utf-8')
        (fake_repo / 'dist' / 'assets' / 'tokens.css').write_text(':root{}', encoding='utf-8')
        (fake_repo / 'engine' / 'theme.py').write_text('# theme', encoding='utf-8')

        counters = {'launches': 0, 'inits': 0, 'renders': 0, 'fail_once': False}

        class FakePage:
            def __init__(self):
                self.closed = False

            def is_closed(self):
                return self.closed

            def on(self, *_a, **_kw):
                pass

            def route(self, *_a, **_kw):
                pass

            def set_viewport_size(self, *_a, **_kw):
                pass

            def goto(self, *_a, **_kw):
                pass

            def evaluate(self, *_a, **_kw):
                return True

        class FakeContext:
            def __init__(self, scale):
                self.scale = scale
                self.closed = False

            def new_page(self):
                return FakePage()

            def close(self):
                self.closed = True

        class FakeBrowser:
            def __init__(self):
                self.connected = True

            def is_connected(self):
                return self.connected

            def new_context(self, device_scale_factor=1.0):
                return FakeContext(device_scale_factor)

            def close(self):
                self.connected = False

        class FakePWCM:
            def start(self):
                return object()

            def stop(self):
                pass

        fake_pw_mod = types.ModuleType('playwright.sync_api')
        fake_pw_mod.sync_playwright = lambda: FakePWCM()
        monkeypatch.setitem(sys.modules, 'playwright', types.ModuleType('playwright'))
        monkeypatch.setitem(sys.modules, 'playwright.sync_api', fake_pw_mod)

        fake_eng = types.SimpleNamespace(
            VE_BUNDLE=ve_bundle,
            BUNDLE=fake_repo / '.cache' / 'exca.bundle.js',
            VE_PAGE='<html/>',
            PAGE='<html/>',
            _ensure_bundle=lambda prefer_slim=True: None,
        )

        def fake_launch(_pw):
            counters['launches'] += 1
            return FakeBrowser()

        def fake_init_pages(_bctx, _base, _eng, _loi, *, cot=666):
            counters['inits'] += 1
            return FakePage(), FakePage()

        def fake_render_spec(spec, out_dir, *, name='figure', ctx=None, _pages=None, **_kw):
            counters['renders'] += 1
            if counters['fail_once']:
                counters['fail_once'] = False
                raise RuntimeError('TargetClosedError: Target page, context or browser has been closed')
            return {
                'ok': True,
                'name': name,
                'dryRun': False,
                'elements': 2,
                'width': 200.0,
                'height': 100.0,
                'scale': 1.0,
                'smallestText': 14.0,
                'style': ctx.style,
                'palette': 'default',
                'errors': [],
                'warnings': [],
                'outputs': {'svg': str(pathlib.Path(out_dir) / f'{name}.svg')},
                'svg': '<svg/>',
            }

        monkeypatch.setattr(_vr, '_launch', fake_launch)
        monkeypatch.setattr(_vr, '_init_browser_pages', fake_init_pages)
        monkeypatch.setattr(_vr, 'render_spec', fake_render_spec)

        reload_events: list[float] = []
        worker = VD._PlaywrightWorker(
            repo_root=fake_repo,
            engine_fn=lambda: fake_eng,
            on_bundle_reload=lambda m: reload_events.append(m),
        )
        req = VD._validate_render_request({
            'spec': {'elements': [{'t': 'box', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'A'}]},
            'out_dir': str(tmp_path / 'out'),
            'name': 'fig',
        })
        try:
            # 1. Cold boot on first render
            r1 = worker.render(req)
            assert r1['ok'] is True and r1['warm'] is False and r1['reloaded'] is False
            assert counters['launches'] == 1 and counters['inits'] == 1

            # 2. Warm reuse on second render
            r2 = worker.render(req)
            assert r2['ok'] is True and r2['warm'] is True and r2['reloaded'] is False
            assert counters['launches'] == 1 and counters['inits'] == 1

            # 3. Rebuild bundle (bump mtime) -> auto-reloads pages on warm browser
            old_st = ve_bundle.stat()
            os.utime(ve_bundle, ns=(old_st.st_atime_ns, old_st.st_mtime_ns + 5_000_000_000))
            r3 = worker.render(req)
            assert r3['ok'] is True and r3['warm'] is True and r3['reloaded'] is True
            assert counters['launches'] == 1 and counters['inits'] == 2
            assert worker.reloads == 1 and len(reload_events) == 1

            # 4. Simulated Playwright crash -> returns error JSON and tears down browser cleanly
            counters['fail_once'] = True
            r4 = worker.render(req)
            assert r4['ok'] is False and 'TargetClosedError' in r4['error']
            assert worker.browser_ready is False

            # 5. Next render cleanly restarts Playwright and succeeds
            r5 = worker.render(req)
            assert r5['ok'] is True and r5['warm'] is False
            assert counters['launches'] == 2 and worker.browser_ready is True
        finally:
            worker.close()


# ═══════════════════════════ 5. SECURITY & PAYLOAD CAP ═══════════════════════════
class TestSecurityAndPayloadCap:
    def test_oversized_payload_rejected_safely(self, sock_path):
        with VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True}):
            # Send only the 4-byte header declaring > 16 MiB (server must reject BEFORE reading body)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(3.0)
                s.connect(str(sock_path))
                s.sendall(struct.pack('>I', VD.MAX_PAYLOAD_BYTES + 1024))
                resp, framing = VD.recv_frame(s)
            assert framing == 'len'
            assert resp['ok'] is False
            assert resp['code'] == 'PAYLOAD_TOO_LARGE'

            # Client-side helper also guards against > 16 MiB payloads
            huge = {'cmd': 'render', 'spec': {'blob': 'x' * (VD.MAX_PAYLOAD_BYTES + 16)}}
            with pytest.raises(VD.PayloadTooLargeError):
                VD.send_request(sock_path, huge, timeout=2.0)

            # Daemon remains completely healthy after rejecting oversized payloads
            assert VD.ping_daemon(socket_path=sock_path) is not None

    def test_command_allowlist_and_path_validation(self, sock_path, tmp_path):
        allowed_root = tmp_path / 'safe_out'
        allowed_root.mkdir()
        with VD.DaemonServer(
            socket_path=sock_path,
            renderer=lambda req: {'ok': True},
            allowed_out_roots=[allowed_root],
        ):
            # Disallowed command
            bad_cmd = VD.send_request(sock_path, {'cmd': 'eval', 'code': '__import__("os").system("id")'})
            assert bad_cmd['ok'] is False
            assert bad_cmd['code'] == 'UNKNOWN_COMMAND'

            # Path traversal in name
            spec = {'elements': [{'t': 'box', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'X'}]}
            for evil_name in ('../escape', 'sub/dir', 'a\\b', '.hidden', '..'):
                resp = VD.send_request(sock_path, {
                    'cmd': 'render',
                    'spec': spec,
                    'out_dir': str(allowed_root),
                    'name': evil_name,
                })
                assert resp['ok'] is False, f'should reject name={evil_name!r}'
                assert resp['code'] == 'INVALID_PARAMS'

            # Forbidden system output directory
            for bad_dir in ('/', '/etc', '/usr/bin'):
                resp = VD.send_request(sock_path, {
                    'cmd': 'render',
                    'spec': spec,
                    'out_dir': bad_dir,
                    'name': 'okname',
                })
                assert resp['ok'] is False, f'should reject out_dir={bad_dir!r}'
                assert resp['code'] == 'INVALID_PARAMS'

            # Outside configured allowed_out_roots
            outside = tmp_path / 'outside'
            outside.mkdir()
            resp_out = VD.send_request(sock_path, {
                'cmd': 'render',
                'spec': spec,
                'out_dir': str(outside),
                'name': 'okname',
            })
            assert resp_out['ok'] is False
            assert resp_out['code'] == 'INVALID_PARAMS'

            # Valid render inside allowed_root succeeds
            resp_ok = VD.send_request(sock_path, {
                'cmd': 'render',
                'spec': spec,
                'out_dir': str(allowed_root),
                'name': 'clean-name_01',
            })
            assert resp_ok['ok'] is True


# ═══════════════════════════ 6. STALE SOCKET & CLI ═══════════════════════════
class TestStaleSocketAndCLI:
    def test_stale_socket_cleanup_and_live_daemon_protection(self, sock_path):
        # Create a real dead Unix socket file (bound then closed, no listener)
        dead_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        dead_sock.bind(str(sock_path))
        dead_sock.close()
        meta_path = VD.meta_path_for(sock_path)
        meta_path.write_text(json.dumps({'pid': 99999999, 'socket': str(sock_path)}), encoding='utf-8')
        assert sock_path.exists()

        # Starting a new DaemonServer must unlink the stale socket and bind cleanly
        with VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True}) as srv:
            assert VD.ping_daemon(socket_path=sock_path) is not None
            # Starting a SECOND server on the live socket must raise DaemonAlreadyRunningError
            srv2 = VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True})
            with pytest.raises(VD.DaemonAlreadyRunningError):
                srv2.start()
            # First server is still completely intact
            assert VD.ping_daemon(socket_path=sock_path) is not None
            assert srv.is_running

    def test_refuses_to_overwrite_regular_file_at_socket_path(self, sock_path):
        sock_path.write_text('not a socket', encoding='utf-8')
        srv = VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True})
        with pytest.raises(VD.DaemonError, match='non-socket'):
            srv.start()
        assert sock_path.read_text(encoding='utf-8') == 'not a socket'

    def test_detached_cli_start_status_dry_run_stop(self, sock_path, tmp_path):
        """Test detached `ve_daemon.py start|status|stop` CLI without launching Chromium (`--no-warmup`)."""
        try:
            r_start = subprocess.run(
                [sys.executable, str(DAEMON_PY), 'start',
                 '--socket', str(sock_path), '--idle-timeout', '30', '--no-warmup', '--json'],
                capture_output=True, text=True, timeout=15,
            )
            assert r_start.returncode == 0, f'stderr={r_start.stderr} stdout={r_start.stdout}'
            st_start = json.loads(r_start.stdout)
            assert st_start['running'] is True
            daemon_pid = st_start['pid']
            assert isinstance(daemon_pid, int) and daemon_pid != os.getpid()

            # CLI status
            r_status = subprocess.run(
                [sys.executable, str(DAEMON_PY), 'status', '--socket', str(sock_path), '--json'],
                capture_output=True, text=True, timeout=10,
            )
            assert r_status.returncode == 0
            st = json.loads(r_status.stdout)
            assert st['running'] is True and st['pid'] == daemon_pid

            # Dry-run render over detached daemon (exercises real Unix socket + ve_render without Chromium)
            res = VD.render_via_daemon(
                EXAMPLE_01,
                out_dir=tmp_path,
                dry_run=True,
                auto_start=False,
                socket_path=sock_path,
            )
            assert res['ok'] is True
            assert res['dryRun'] is True
            assert res['elements'] > 0

            # CLI stop
            r_stop = subprocess.run(
                [sys.executable, str(DAEMON_PY), 'stop', '--socket', str(sock_path), '--json'],
                capture_output=True, text=True, timeout=10,
            )
            assert r_stop.returncode == 0
            assert json.loads(r_stop.stdout)['stopped'] is True
            assert not sock_path.exists()
            assert not VD.meta_path_for(sock_path).exists()
            assert VD._pid_alive(daemon_pid) is False

            # CLI status after stop returns exit 1 and running=False
            r_status2 = subprocess.run(
                [sys.executable, str(DAEMON_PY), 'status', '--socket', str(sock_path), '--json'],
                capture_output=True, text=True, timeout=10,
            )
            assert r_status2.returncode == 1
            assert json.loads(r_status2.stdout)['running'] is False
        finally:
            VD.stop_daemon(socket_path=sock_path, timeout=3.0)


# ═══════════════════════════ 7. REAL CHROMIUM E2E (SLOW) ═══════════════════════════
@pytest.mark.slow
def test_e2e_warm_chromium_daemon_renders_and_clean_shutdown(sock_path, tmp_path):
    """Real Chromium E2E: daemon start -> 2 warm renders of examples/01 -> speedup -> clean stop."""
    meta_path = VD.meta_path_for(sock_path)
    out1 = tmp_path / 'run1'
    out2 = tmp_path / 'run2'
    daemon_pid = None

    try:
        # 1. Start detached warm Chromium daemon & time cold boot
        t0 = time.monotonic()
        st = VD.start_daemon_background(
            socket_path=sock_path,
            idle_timeout=60.0,
            wait_ready_s=30.0,
        )
        cold_boot_s = time.monotonic() - t0
        daemon_pid = st['pid']

        assert st['running'] is True
        assert st['browser_ready'] is True
        assert isinstance(daemon_pid, int) and daemon_pid != os.getpid()
        assert stat.S_IMODE(sock_path.lstat().st_mode) == 0o600
        assert stat.S_IMODE(meta_path.lstat().st_mode) == 0o600

        # 2. Warm render #1 of examples/01-request-flow.json
        t1_start = time.monotonic()
        r1 = VD.render_via_daemon(
            EXAMPLE_01,
            out_dir=out1,
            auto_start=False,
            socket_path=sock_path,
        )
        t1_s = time.monotonic() - t1_start
        assert r1['ok'] is True, f'render 1 failed: {r1}'
        assert r1['warm'] is True
        assert r1['elements'] > 0
        for ext in ('.svg', '.excalidraw', '-light.png', '-dark.png'):
            f = out1 / f'01-request-flow{ext}'
            assert f.is_file() and f.stat().st_size > 100, f'missing output {f}'

        # 3. Warm render #2 of examples/01-request-flow.json
        t2_start = time.monotonic()
        r2 = VD.render_via_daemon(
            EXAMPLE_01,
            out_dir=out2,
            auto_start=False,
            socket_path=sock_path,
        )
        t2_s = time.monotonic() - t2_start
        assert r2['ok'] is True, f'render 2 failed: {r2}'
        assert r2['warm'] is True
        assert r2['elements'] == r1['elements']
        assert (out2 / '01-request-flow.svg').read_text(encoding='utf-8') == (
            out1 / '01-request-flow.svg'
        ).read_text(encoding='utf-8')

        # Second warm render must be significantly faster than cold Chromium boot
        assert t2_s < cold_boot_s * 0.65, (
            f'expected warm render ({t2_s:.3f}s) to be significantly faster than cold boot ({cold_boot_s:.3f}s)'
        )

        # 4. Bad spec returns structured error without killing warm Chromium daemon
        bad = VD.render_via_daemon(
            {'elements': [{'t': 'nonexistent_type_xyz', 'x': 0, 'y': 0}]},
            out_dir=tmp_path / 'bad',
            name='bad',
            auto_start=False,
            socket_path=sock_path,
        )
        assert bad['ok'] is False
        assert bad['errors']

        st_after = VD.daemon_status(socket_path=sock_path)
        assert st_after['running'] is True
        assert st_after['browser_ready'] is True
        assert st_after['renders'] == 3

        # Print timing telemetry (visible under pytest -s)
        print(
            f'\n[daemon E2E] cold_boot={cold_boot_s:.3f}s | '
            f'warm_render_1={t1_s:.3f}s | warm_render_2={t2_s:.3f}s | '
            f'speedup={cold_boot_s / max(t2_s, 1e-4):.1f}x'
        )

        # 5. Clean shutdown removes socket, .meta.json, and exits daemon process
        assert VD.stop_daemon(socket_path=sock_path, timeout=5.0) is True
        assert not sock_path.exists()
        assert not meta_path.exists()
        assert not VD.log_path_for(sock_path).exists()
        assert VD._pid_alive(daemon_pid) is False
        assert VD.daemon_status(socket_path=sock_path)['running'] is False
    finally:
        VD.stop_daemon(socket_path=sock_path, timeout=5.0)
