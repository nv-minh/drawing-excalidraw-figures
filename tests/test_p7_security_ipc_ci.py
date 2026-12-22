"""Comprehensive tests for Part 1 Track S: Security, Daemon IPC, Docs SVG Allowlist & CI/Packaging.

Covers:
  1. `scripts/ve_daemon.py` (Security Medium #8 + Tooling H2):
     - `page` output suffix allowlist `{.html, .htm, .pdf}`
     - Strict `lang` regex `^[A-Za-z0-9_-]{1,24}$`
     - `ve_fs_guard.validate_no_symlink_path` & `is_blocked_default_out_dir` enforcement
       (blocks `$HOME`, `.ssh`, `.aws`, `.kube`, `.gnupg`, shell profiles, system dirs, symlinks)
     - `default_socket_path()` `.cache` owner & non-group/world-writable verification
     - `_cleanup_files()` preserves `.lock` inode on shutdown
     - `stop_daemon()` PID-reuse guard via `ps` (`shell=False`, 2s timeout)
     - `serve_forever()` non-blocking `_conn_sem.acquire(blocking=False)` + bounded `BUSY` send
     - Optional `title` & `caption` RPC validation and forwarding to `render_spec`
  2. `docs/index.html` (Security High #4):
     - Strict SVG-namespace (`http://www.w3.org/2000/svg`) element allowlist
     - Tag-aware `pgIsSafeSvgHref`: `data:image/` restricted to `<image>` (raster base64 or
       recursively validated SVG); `data:`/`javascript:` blocked on `<a>`, `<use>`, `<feImage>`
     - Attribute stripping (`on*`, `formaction`, `action`, `srcdoc`) and CSS sanitization
       (`@import`, obfuscated escapes, `expression()`, `behavior:`, non-`#id` `url(...)`)
     - Node.js execution tests against attack vectors and all real `docs/images/` SVGs
  3. `.github/workflows/tests.yml`, `.github/workflows/release.yml`, `action.yml` (Security Medium #9):
     - `sec_12_ci_tests_permissions`: top-level `permissions: {contents: read}` + `persist-credentials: false`
     - `release.yml`: `persist-credentials: false` on `actions/checkout`
     - `action.yml`: `mktemp -d` fallback when `RUNNER_TEMP` is unset; tightened sticky-comment filter
  4. `pyproject.toml` & `scripts/build_wheel_bundle.py` (Security Low #12):
     - `pyproject.toml` `[tool.setuptools.packages.find]` `exclude` & `dist.assets`
     - `_safe_extract_zip()` 256 MiB uncompressed size cap, symlink & zip-slip rejection
     - `_find_forbidden_archive_members()` catches `.DS_Store`, `*.p12`, `*.pfx`, `id_rsa*`, `*.pyc`, `.ve-pr-diffs`
"""
from __future__ import annotations

import base64
import errno
import io
import json
import os
import pathlib
import re
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _d in (str(ROOT), str(ROOT / 'scripts'), str(ROOT / 'engine')):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import build_wheel_bundle as BWB  # noqa: E402
import ve_daemon as VD  # noqa: E402
import ve_importers_infra as VII  # noqa: E402
import ve_render as VR  # noqa: E402

DOCS_HTML = ROOT / 'docs' / 'index.html'
_BASE_SPEC = {
    'elements': [
        {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'Hello'},
    ],
}


@pytest.fixture
def sock_path():
    """Short `/tmp/.../d.sock` path well under macOS 104-byte AF_UNIX limit."""
    with tempfile.TemporaryDirectory(prefix='ved-p7-', dir='/tmp') as d:
        p = pathlib.Path(d) / 'd.sock'
        try:
            yield p
        finally:
            try:
                VD.stop_daemon(socket_path=p, timeout=2.0)
            except Exception:
                pass


# ═══════════════════════════ 1. DAEMON IPC & PATH HARDENING ═══════════════════════════
class TestDaemonIpcHardening:
    @pytest.mark.parametrize('good_page', ['out.html', 'out.htm', 'out.pdf', 'REPORT.HTML', 'DOC.PDF'])
    def test_page_suffix_allows_html_htm_pdf(self, tmp_path, good_page):
        validated = VD._validate_render_request({
            'spec': _BASE_SPEC,
            'out_dir': str(tmp_path),
            'page': str(tmp_path / good_page),
        })
        assert validated['page'] == (tmp_path / good_page).resolve()
        assert validated['pdf'] is good_page.lower().endswith('.pdf')

    @pytest.mark.parametrize('bad_page', [
        'evil.sh',
        'evil.py',
        'evil.js',
        'config.json',
        '.bashrc',
        'no_extension',
        'out.html.sh',
    ])
    def test_page_suffix_rejects_disallowed_extensions(self, sock_path, tmp_path, bad_page):
        with pytest.raises(ValueError, match='page path must end with'):
            VD._validate_render_request({
                'spec': _BASE_SPEC,
                'out_dir': str(tmp_path),
                'page': str(tmp_path / bad_page),
            })

        with VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True}):
            resp = VD.send_request(sock_path, {
                'cmd': 'render',
                'spec': _BASE_SPEC,
                'out_dir': str(tmp_path),
                'page': str(tmp_path / bad_page),
            })
            assert resp['ok'] is False
            assert resp['code'] == 'INVALID_PARAMS'

    @pytest.mark.parametrize('good_lang', ['en', 'vi', 'zh-CN', 'pt_BR', 'a' * 24])
    def test_lang_accepts_valid_identifiers(self, tmp_path, good_lang):
        validated = VD._validate_render_request({
            'spec': _BASE_SPEC,
            'out_dir': str(tmp_path),
            'lang': good_lang,
        })
        assert validated['lang'] == good_lang

    @pytest.mark.parametrize('bad_lang', [
        'en" onclick="alert(1)',
        '<script>alert(1)</script>',
        'en>vi',
        "en'vi",
        'en/us',
        'en\\us',
        '../en',
        'en us',
        'en;id',
        'en\nvi',
        'en\x00vi',
        'a' * 25,
        123,
    ])
    def test_lang_rejects_injection_and_malformed_values(self, tmp_path, bad_lang):
        with pytest.raises(ValueError, match='invalid lang'):
            VD._validate_render_request({
                'spec': _BASE_SPEC,
                'out_dir': str(tmp_path),
                'lang': bad_lang,
            })

    def test_out_dir_blocks_sensitive_home_dirs_and_symlinks_when_allowed_roots_unset(
        self, sock_path, tmp_path, monkeypatch
    ):
        monkeypatch.delenv('VE_DAEMON_ALLOWED_ROOTS', raising=False)
        fake_home = tmp_path / 'fake_home'
        for sub in ('.ssh', '.aws', '.kube', '.gnupg', '.config', 'projects/diagrams'):
            (fake_home / sub).mkdir(parents=True)
        (fake_home / '.bashrc').write_text('# bashrc\n', encoding='utf-8')
        monkeypatch.setenv('HOME', str(fake_home))

        # Sensitive $HOME locations, $HOME root, shell profiles, and system dirs blocked
        for bad_dir in (
            str(fake_home),
            str(fake_home / '.ssh'),
            str(fake_home / '.aws'),
            str(fake_home / '.kube'),
            str(fake_home / '.gnupg'),
            str(fake_home / '.config'),
            str(fake_home / '.bashrc'),
            '/etc',
            '/var/log',
            '/',
        ):
            with pytest.raises(ValueError):
                VD._validate_out_dir(bad_dir)

        # Normal project directory under $HOME is allowed
        safe_proj = fake_home / 'projects' / 'diagrams'
        assert VD._validate_out_dir(str(safe_proj)) == safe_proj.resolve()

        # Direct symlink out_dir and `<nonexistent>/../<symlink>/sub` bypass blocked
        real_dir = safe_proj / 'real'
        real_dir.mkdir()
        sym_dir = safe_proj / 'sym'
        sym_dir.symlink_to(real_dir)
        with pytest.raises(ValueError, match='symlink'):
            VD._validate_out_dir(str(sym_dir))
        with pytest.raises(ValueError, match='symlink'):
            VD._validate_out_dir(str(safe_proj / 'ghost' / '..' / 'sym' / 'nested'))

        # Leaf symlink in `page` output file blocked
        victim = safe_proj / 'victim.html'
        victim.write_text('KEEP', encoding='utf-8')
        sym_page = safe_proj / 'link.html'
        sym_page.symlink_to(victim)
        with pytest.raises(ValueError, match='symlink'):
            VD._validate_render_request({
                'spec': _BASE_SPEC,
                'out_dir': str(safe_proj),
                'page': str(sym_page),
            })

        # Also verified end-to-end through DaemonServer with VE_DAEMON_ALLOWED_ROOTS unset
        with VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True}):
            r_ssh = VD.send_request(sock_path, {
                'cmd': 'render',
                'spec': _BASE_SPEC,
                'out_dir': str(fake_home / '.ssh'),
                'name': 'authorized_keys',
            })
            assert r_ssh['ok'] is False and r_ssh['code'] == 'INVALID_PARAMS'

            r_sym = VD.send_request(sock_path, {
                'cmd': 'render',
                'spec': _BASE_SPEC,
                'out_dir': str(sym_dir),
                'name': 'fig',
            })
            assert r_sym['ok'] is False and r_sym['code'] == 'INVALID_PARAMS'

    @pytest.mark.skipif(os.name == 'nt', reason='POSIX uid/mode checks')
    def test_default_socket_path_checks_cache_ownership_and_group_world_writable(self, monkeypatch):
        monkeypatch.delenv('VE_DAEMON_SOCKET', raising=False)
        monkeypatch.delenv('XDG_RUNTIME_DIR', raising=False)

        with tempfile.TemporaryDirectory(prefix='vc-', dir='/tmp') as td:
            repo = pathlib.Path(td) / 'r'
            cache = repo / '.cache'
            cache.mkdir(parents=True)
            os.chmod(repo, 0o755)

            # 1. Owner-owned 0755 `.cache` -> preferred
            os.chmod(cache, 0o755)
            p_ok = VD.default_socket_path(repo_root=repo)
            assert p_ok == cache.resolve() / 've-daemon.sock'

            # 2. Group-writable (0775) `.cache` -> falls back to private runtime dir
            os.chmod(cache, 0o775)
            p_gw = VD.default_socket_path(repo_root=repo)
            assert p_gw.parent == pathlib.Path('/tmp') / f've-daemon-{os.getuid()}'
            assert stat.S_IMODE(p_gw.parent.lstat().st_mode) == 0o700

            # 3. World-writable (0777) `.cache` -> falls back to private runtime dir
            os.chmod(cache, 0o777)
            p_ww = VD.default_socket_path(repo_root=repo)
            assert p_ww.parent == pathlib.Path('/tmp') / f've-daemon-{os.getuid()}'

            # 4. Wrong owner UID on `.cache` -> falls back to private runtime dir
            os.chmod(cache, 0o700)
            real_st = os.lstat(cache)
            fake_st = os.stat_result((
                real_st.st_mode, real_st.st_ino, real_st.st_dev, real_st.st_nlink,
                os.getuid() + 1, real_st.st_gid, real_st.st_size,
                real_st.st_atime, real_st.st_mtime, real_st.st_ctime,
            ))
            orig_lstat = os.lstat
            cache_res = cache.resolve()
            cache_str_forms = {str(cache), str(cache_res)}
            monkeypatch.setattr(
                os,
                'lstat',
                lambda p, *a, **kw: (
                    fake_st
                    if (not a and not kw and os.fspath(p) in cache_str_forms)
                    else orig_lstat(p, *a, **kw)
                ),
            )
            p_uid = VD.default_socket_path(repo_root=repo)
            assert p_uid.parent == pathlib.Path('/tmp') / f've-daemon-{os.getuid()}'

    def test_cleanup_files_preserves_lock_file_inode_on_shutdown(self, sock_path):
        lock_p = VD.lock_path_for(sock_path)
        srv = VD.DaemonServer(socket_path=sock_path, renderer=lambda req: {'ok': True})
        with srv:
            assert sock_path.exists()
            assert srv.meta_path.exists()
            assert lock_p.exists()
            lock_ino = lock_p.lstat().st_ino

        assert not sock_path.exists()
        assert not srv.meta_path.exists()
        assert lock_p.exists(), '.lock file must NOT be unlinked on daemon shutdown'
        assert lock_p.lstat().st_ino == lock_ino

    @pytest.mark.skipif(os.name == 'nt', reason='POSIX ps / signal test')
    def test_stop_daemon_skips_kill_when_pid_reused_by_unrelated_process(self, sock_path):
        # Spawn a harmless unrelated Python sleep process to simulate OS PID reuse
        unrelated = subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(30)'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            assert VD._pid_alive(unrelated.pid) is True
            assert VD._is_ve_daemon_pid(unrelated.pid) is False

            # Plant a dead socket + stale .meta.json referencing the unrelated PID
            dead_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            dead_sock.bind(str(sock_path))
            dead_sock.close()
            meta_p = VD.meta_path_for(sock_path)
            meta_p.write_text(json.dumps({'pid': unrelated.pid, 'socket': str(sock_path)}), encoding='utf-8')

            stopped = VD.stop_daemon(socket_path=sock_path, timeout=1.5)
            assert stopped is False
            # Unrelated process MUST still be alive (never signalled!)
            assert unrelated.poll() is None
            assert VD._pid_alive(unrelated.pid) is True
            # Stale dead socket & meta are cleaned cleanly
            assert not sock_path.exists()
            assert not meta_p.exists()
        finally:
            unrelated.terminate()
            try:
                unrelated.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                unrelated.kill()
                unrelated.wait(timeout=3.0)

    def test_is_ve_daemon_pid_cmdline_checks(self, monkeypatch):
        seen_calls: list[dict] = []

        def _make_fake_run(rc: int, stdout: str):
            def _run(cmd, **kw):
                seen_calls.append({'cmd': cmd, 'kw': kw})
                return subprocess.CompletedProcess(cmd, rc, stdout=stdout, stderr='')
            return _run

        monkeypatch.setattr(VD.subprocess, 'run', _make_fake_run(0, '/usr/bin/python3 scripts/ve_daemon.py serve\n'))
        assert VD._is_ve_daemon_pid(12345) is True
        assert seen_calls[-1]['kw']['shell'] is False
        assert seen_calls[-1]['kw']['timeout'] == 2.0

        monkeypatch.setattr(VD.subprocess, 'run', _make_fake_run(0, '/usr/bin/python3 scripts/ve.py --daemon\n'))
        assert VD._is_ve_daemon_pid(12345) is True

        monkeypatch.setattr(VD.subprocess, 'run', _make_fake_run(0, '/bin/sleep 60\n'))
        assert VD._is_ve_daemon_pid(12345) is False

        monkeypatch.setattr(
            VD.subprocess,
            'run',
            lambda cmd, **_kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, 2.0)),
        )
        assert VD._is_ve_daemon_pid(12345) is False

    def test_serve_forever_nonblocking_busy_response_does_not_block_accept_loop(self, sock_path):
        srv = VD.DaemonServer(socket_path=sock_path, idle_timeout=30.0, renderer=lambda req: {'ok': True})
        with srv:
            # Exhaust all semaphore slots to simulate saturated concurrency
            acquired = 0
            while srv._conn_sem.acquire(blocking=False):
                acquired += 1
            assert acquired == VD.MAX_CONCURRENT_CONNS
            try:
                t0 = time.monotonic()
                resp = VD.send_request(sock_path, {'cmd': 'ping'}, timeout=2.0)
                dt = time.monotonic() - t0
                assert resp['ok'] is False
                assert resp['code'] == 'BUSY'
                # Non-blocking acquire returns immediately (well below old 1.0s acquire timeout)
                assert dt < 0.6, f'Expected fast non-blocking BUSY response, took {dt:.3f}s'
            finally:
                for _ in range(acquired):
                    srv._conn_sem.release()

            # Once slots are released, normal requests succeed immediately
            pong = VD.ping_daemon(socket_path=sock_path)
            assert pong is not None and pong['ok'] is True

    def test_client_reads_busy_reply_when_server_hangs_up_before_reading_a_large_request(self, sock_path):
        srv = VD.DaemonServer(socket_path=sock_path, idle_timeout=30.0, renderer=lambda req: {'ok': True})
        with srv:
            acquired = 0
            while srv._conn_sem.acquire(blocking=False):
                acquired += 1
            try:
                # Larger than any socket buffer, so the send is still in progress when the server closes
                resp = VD.send_request(sock_path, {'cmd': 'ping', 'pad': 'x' * 4_000_000}, timeout=5.0)
            finally:
                for _ in range(acquired):
                    srv._conn_sem.release()
        assert resp == {'ok': False, 'error': 'Server busy', 'code': 'BUSY'}

    @pytest.mark.parametrize('code', [errno.EPIPE, errno.ECONNRESET, errno.ENOTCONN])
    def test_client_reads_busy_reply_when_server_hung_up_before_the_request(self, sock_path, monkeypatch, code):
        """Which of the three errors the late client gets depends on the system and on timing."""
        real_sendall = socket.socket.sendall

        def send_late(conn, data):
            if threading.current_thread() is not threading.main_thread():
                return real_sendall(conn, data)
            time.sleep(0.15)                                  # the server has answered and closed by now
            raise OSError(code, os.strerror(code))

        srv = VD.DaemonServer(socket_path=sock_path, idle_timeout=30.0, renderer=lambda req: {'ok': True})
        with srv:
            acquired = 0
            while srv._conn_sem.acquire(blocking=False):
                acquired += 1
            try:
                with monkeypatch.context() as patch:
                    patch.setattr(socket.socket, 'sendall', send_late, raising=False)
                    resp = VD.send_request(sock_path, {'cmd': 'ping'}, timeout=5.0)
            finally:
                for _ in range(acquired):
                    srv._conn_sem.release()
        assert resp == {'ok': False, 'error': 'Server busy', 'code': 'BUSY'}

    def test_title_and_caption_rpc_validation_and_forwarding(self, sock_path, tmp_path, monkeypatch):
        seen_reqs: list[dict] = []
        with VD.DaemonServer(
            socket_path=sock_path,
            renderer=lambda req: (seen_reqs.append(req), {'ok': True, 'name': req['name']})[1],
        ):
            r_ok = VD.render_via_daemon(
                _BASE_SPEC,
                out_dir=tmp_path,
                name='arch',
                page=tmp_path / 'arch.html',
                title='Order Pipeline',
                caption='Event-driven checkout flow',
                auto_start=False,
                socket_path=sock_path,
            )
            assert r_ok['ok'] is True
            assert len(seen_reqs) == 1
            assert seen_reqs[0]['title'] == 'Order Pipeline'
            assert seen_reqs[0]['caption'] == 'Event-driven checkout flow'
            assert seen_reqs[0]['page'] == (tmp_path / 'arch.html').resolve()

            # Reject oversized (> 2000 chars), NUL byte, and non-string title/caption
            for bad_field, bad_val in (
                ('title', 'x' * (VD.MAX_TITLE_CAPTION_CHARS + 1)),
                ('caption', 'y' * (VD.MAX_TITLE_CAPTION_CHARS + 1)),
                ('title', 'bad\x00title'),
                ('caption', 'bad\x00caption'),
                ('title', 42),
                ('caption', ['list']),
            ):
                resp_bad = VD.send_request(sock_path, {
                    'cmd': 'render',
                    'spec': _BASE_SPEC,
                    'out_dir': str(tmp_path),
                    bad_field: bad_val,
                })
                assert resp_bad['ok'] is False and resp_bad['code'] == 'INVALID_PARAMS'

        # Verify _PlaywrightWorker forwards title/caption when render_spec accepts them
        captured: dict = {}

        def _render_spec_with_tc(spec, out_dir, *, title=None, caption=None, **kw):
            captured['title'] = title
            captured['caption'] = caption
            captured['page'] = kw.get('page')
            return {'ok': True, 'name': kw.get('name', 'figure'), 'elements': 1, 'errors': [], 'warnings': [], 'outputs': {}}

        monkeypatch.setattr(VR, 'render_spec', _render_spec_with_tc)
        worker = VD._PlaywrightWorker(repo_root=ROOT)
        try:
            validated = VD._validate_render_request({
                'spec': _BASE_SPEC,
                'out_dir': str(tmp_path),
                'page': str(tmp_path / 'out.html'),
                'title': 'Service Mesh',
                'caption': 'Zero-trust mTLS topology',
                'dry_run': True,
            })
            res = worker.render(validated)
            assert res['ok'] is True
            assert captured['title'] == 'Service Mesh'
            assert captured['caption'] == 'Zero-trust mTLS topology'
            assert captured['page'] == (tmp_path / 'out.html').resolve()

            # Also verify graceful fallback when render_spec signature does NOT declare title/caption
            called_legacy = {'ok': False}

            def _render_spec_legacy(
                spec, out_dir, *, name='figure', ctx=None, page=False, standalone=False,
                dry_run=False, strict=False, base_dir=None, lang=None, source=None,
                quiet=True, engine_fn=None, _pages=None, animate=None,
            ):
                called_legacy['ok'] = True
                return {'ok': True, 'name': name, 'elements': 1, 'errors': [], 'warnings': [], 'outputs': {}}

            monkeypatch.setattr(VR, 'render_spec', _render_spec_legacy)
            res2 = worker.render(validated)
            assert res2['ok'] is True
            assert called_legacy['ok'] is True
        finally:
            worker.close()


# ═══════════════════════════ 2. DOCS/INDEX.HTML SVG ALLOWLIST ═══════════════════════════
class TestDocsSvgAllowlistHardening:
    def _extract_pg_svg_sanitizer_js(self) -> str:
        html = DOCS_HTML.read_text(encoding='utf-8')
        m = re.search(
            r'(const PG_SVG_NS\s*=.*?function pgParseSafeSvg\(svgText,\s*ariaLabel\)\s*\{.*?\n\})',
            html,
            re.S,
        )
        assert m is not None, 'Could not locate PG_SVG_NS .. pgParseSafeSvg() block in docs/index.html'
        return m.group(1)

    def test_docs_html_contains_strict_svg_namespace_allowlist_and_valid_js(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        assert 'const PG_SVG_NS = "http://www.w3.org/2000/svg"' in html
        assert 'PG_ALLOWED_SVG_TAGS' in html

        expected_tags = {
            'svg', 'g', 'defs', 'mask', 'clippath', 'path', 'rect', 'circle', 'ellipse',
            'line', 'polyline', 'polygon', 'text', 'tspan', 'image', 'title', 'desc',
            'style', 'a', 'lineargradient', 'radialgradient', 'stop', 'pattern', 'symbol',
            'use', 'filter', 'fegaussianblur', 'feoffset', 'femerge', 'femergenode',
            'fedropshadow', 'marker',
        }
        m_set = re.search(r'const PG_ALLOWED_SVG_TAGS\s*=\s*new Set\(\[(.*?)\]\);', html, re.S)
        assert m_set is not None
        actual_tags = set(re.findall(r'"([^"]+)"', m_set.group(1)))
        assert actual_tags == expected_tags

        # Verify every <script> block in docs/index.html passes node --check
        scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', html, re.S)
        assert scripts
        for js in scripts:
            with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as fh:
                fh.write(js)
                p = pathlib.Path(fh.name)
            try:
                chk = subprocess.run(['node', '--check', str(p)], capture_output=True, text=True)
                assert chk.returncode == 0, f'docs/index.html JS syntax error: {chk.stderr}'
            finally:
                p.unlink(missing_ok=True)

    def test_docs_svg_sanitizer_runtime_checks_in_node(self):
        sanitizer_js = self._extract_pg_svg_sanitizer_js()
        good_icon_b64 = base64.b64encode(
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M0 0h16v16z"/></svg>'
        ).decode()
        evil_script_b64 = base64.b64encode(
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        ).decode()
        evil_xhtml_b64 = base64.b64encode(
            b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:h="http://www.w3.org/1999/xhtml"><h:iframe src="https://evil"/></svg>'
        ).decode()
        evil_css_b64 = base64.b64encode(
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>@import url("https://evil/x.css");</style></svg>'
        ).decode()

        # Minimal namespace-aware XML DOMParser harness in Node to execute pgIsSafeSvgHref / pgParseSafeSvg / pgSanitizeCssText
        probe = f"""
{sanitizer_js}

// Minimal XML DOM shim for Node unit testing of pgParseSafeSvg & pgIsSafeSvgHref
class FakeAttr {{
  constructor(name, value, ns = null) {{
    this.name = name;
    this.value = value;
    this.namespaceURI = ns;
    this.localName = name.includes(':') ? name.split(':')[1] : name;
  }}
}}
class FakeElem {{
  constructor(tag, ns, attrs = [], text = '') {{
    this.nodeName = tag;
    this.localName = tag.includes(':') ? tag.split(':')[1] : tag;
    this.namespaceURI = ns;
    this.attributes = attrs;
    this.children = [];
    this.parentNode = null;
    this.textContent = text;
  }}
  get firstElementChild() {{ return this.children[0] || null; }}
  appendChild(c) {{ c.parentNode = this; this.children.push(c); return c; }}
  remove() {{
    if (this.parentNode) {{
      this.parentNode.children = this.parentNode.children.filter(x => x !== this);
      this.parentNode = null;
    }}
  }}
  contains(node) {{
    if (node === this) return true;
    return this.children.some(c => c.contains(node));
  }}
  querySelectorAll(sel) {{
    const all = [];
    const walk = (el) => {{
      for (const c of el.children) {{ all.push(c); walk(c); }}
    }};
    walk(this);
    if (sel === '*') return all;
    const wanted = new Set(sel.split(',').map(s => s.trim().toLowerCase()));
    return all.filter(el => wanted.has(el.localName.toLowerCase()));
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  setAttribute(name, val) {{
    const existing = this.attributes.find(a => a.name === name);
    if (existing) existing.value = val;
    else this.attributes.push(new FakeAttr(name, val));
  }}
  getAttribute(name) {{
    const a = this.attributes.find(x => x.name === name);
    return a ? a.value : null;
  }}
  removeAttribute(name) {{
    this.attributes = this.attributes.filter(a => a.name !== name);
  }}
  removeAttributeNS(ns, local) {{
    this.attributes = this.attributes.filter(a => !(a.namespaceURI === ns && a.localName === local));
  }}
}}

function parseSimpleXml(xml) {{
  const rootNsStack = [{{ '': null, xlink: 'http://www.w3.org/1999/xlink', xml: 'http://www.w3.org/XML/1998/namespace' }}];
  const tagRe = /<(\\/?)([A-Za-z_][\\w:.-]*)([^>]*?)(\\/?)>|([^<]+)/g;
  const stack = [];
  let root = null;
  let m;
  while ((m = tagRe.exec(xml)) !== null) {{
    if (m[5] !== undefined) {{
      if (stack.length) stack[stack.length - 1].textContent += m[5];
      continue;
    }}
    const [, isClose, tagName, attrStr, selfClose] = m;
    if (isClose) {{
      stack.pop();
      rootNsStack.pop();
      continue;
    }}
    const nsMap = Object.assign({{}}, rootNsStack[rootNsStack.length - 1]);
    const rawAttrs = [];
    const aRe = /([A-Za-z_][\\w:.-]*)\\s*=\\s*(?:"([^"]*)"|'([^']*)')/g;
    let am;
    while ((am = aRe.exec(attrStr)) !== null) {{
      const k = am[1], v = am[2] !== undefined ? am[2] : am[3];
      if (k === 'xmlns') nsMap[''] = v;
      else if (k.startsWith('xmlns:')) nsMap[k.slice(6)] = v;
      rawAttrs.push([k, v]);
    }}
    const attrs = rawAttrs.map(([k, v]) => {{
      if (k === 'xmlns' || k.startsWith('xmlns:')) return new FakeAttr(k, v, 'http://www.w3.org/2000/xmlns/');
      if (k.includes(':')) {{
        const pfx = k.split(':')[0];
        return new FakeAttr(k, v, nsMap[pfx] || null);
      }}
      return new FakeAttr(k, v, null);
    }});
    const elNs = tagName.includes(':') ? (nsMap[tagName.split(':')[0]] || null) : nsMap[''];
    const el = new FakeElem(tagName, elNs, attrs);
    if (stack.length) stack[stack.length - 1].appendChild(el);
    else root = el;
    if (!selfClose) {{
      stack.push(el);
      rootNsStack.push(nsMap);
    }}
  }}
  return {{
    documentElement: root,
    querySelector: (s) => (root ? root.querySelector(s) : null),
  }};
}}

global.DOMParser = class {{
  parseFromString(str) {{ return parseSimpleXml(str); }}
}};
global.document = {{ importNode: (node) => node }};
global.PG_DEMOS = {{ demo: {{ en: 'Demo', vi: 'Demo' }} }};
global.pgState = {{ demo: 'demo', style: 'sketch' }};
global.nn = 'en';

// 1. CSS sanitization tests
const cssClean = pgSanitizeCssText(`
  /* comment */
  @import url("https://evil.example/a.css");
  @\\\\69mport "https://evil.example/b.css";
  .ok {{ fill: var(--ink); mask: url(#mask-1); background: url("https://evil.example/bg.png"); }}
  .bad {{ width: expression(alert(1)); behavior: url(evil.htc); -moz-binding: url(x.xml); }}
`);
if (/@import/i.test(cssClean)) throw new Error('Failed to strip @import: ' + cssClean);
if (/evil\\.example/i.test(cssClean)) throw new Error('Failed to strip external url: ' + cssClean);
if (/expression/i.test(cssClean) || /behavior/i.test(cssClean) || /-moz-binding/i.test(cssClean)) {{
  throw new Error('Failed to strip unsafe CSS: ' + cssClean);
}}
if (!cssClean.includes('var(--ink)') || !cssClean.includes('url(#mask-1)')) {{
  throw new Error('Stripped safe CSS var()/url(#id): ' + cssClean);
}}

// 2. Tag-aware pgIsSafeSvgHref checks
const hrefCases = [
  ['image', 'data:image/png;base64,iVBORw0KGgo=', true],
  ['image', 'data:image/webp;base64,UklGRg==', true],
  ['image', 'data:image/svg+xml;base64,{good_icon_b64}', true],
  ['image', 'data:image/svg+xml;base64,{evil_script_b64}', false],
  ['image', 'data:image/svg+xml;base64,{evil_xhtml_b64}', false],
  ['image', 'data:image/svg+xml;base64,{evil_css_b64}', false],
  ['image', 'https://evil.example/pic.png', false],
  ['a', 'data:image/png;base64,iVBORw0KGgo=', false],
  ['a', 'data:image/svg+xml;base64,{good_icon_b64}', false],
  ['a', 'javascript:alert(1)', false],
  ['a', 'vbscript:msgbox(1)', false],
  ['a', 'data:text/html,<script>alert(1)</script>', false],
  ['a', 'https://example.com/docs', true],
  ['a', '#section-2', true],
  ['use', '#sym-icon', true],
  ['use', 'data:image/svg+xml;base64,{good_icon_b64}', false],
  ['use', 'data:image/png;base64,iVBORw0KGgo=', false],
  ['use', 'https://evil.example/defs.svg#x', false],
  ['feImage', 'data:image/png;base64,iVBORw0KGgo=', false],
  ['feImage', 'javascript:alert(1)', false],
  ['', 'data:image/png;base64,iVBORw0KGgo=', false],
];
for (const [tag, val, expected] of hrefCases) {{
  const got = pgIsSafeSvgHref(val, tag);
  if (got !== expected) {{
    throw new Error(`pgIsSafeSvgHref(${{tag}}, ${{val}}) = ${{got}}, expected ${{expected}}`);
  }}
}}

// 3. Full pgParseSafeSvg allowlist checks (XHTML breakout, feImage, attrs, style)
const dirtySvg = `<svg xmlns="http://www.w3.org/2000/svg" xmlns:h="http://www.w3.org/1999/xhtml" xmlns:xlink="http://www.w3.org/1999/xlink" onload="alert(1)">
  <style>@import url("https://evil/s.css"); .a {{ fill: url(https://evil/x); stroke: var(--ink); }}</style>
  <h:iframe src="https://evil"/>
  <h:script>alert(2)</h:script>
  <feImage href="data:image/png;base64,iVBORw0KGgo="/>
  <mpath href="#p"/>
  <g formaction="https://evil" action="https://evil" srcdoc="<script>" onclick="alert(3)" style="background:url(https://evil/t);stroke:var(--ink)">
    <a href="data:image/svg+xml;base64,{good_icon_b64}" xlink:href="javascript:alert(4)">
      <path d="M0 0h10v10z" fill="url(https://evil/f)" mask="url(#m1)"/>
    </a>
    <use href="#sym-1"/>
    <use href="data:image/svg+xml;base64,{good_icon_b64}"/>
    <image href="data:image/svg+xml;base64,{good_icon_b64}"/>
    <image href="data:image/svg+xml;base64,{evil_script_b64}"/>
  </g>
</svg>`;
const clean = pgParseSafeSvg(dirtySvg, 'test');
const tags = clean.querySelectorAll('*').map(e => e.localName.toLowerCase());
for (const forbidden of ['iframe', 'script', 'feimage', 'mpath']) {{
  if (tags.includes(forbidden)) throw new Error('Forbidden element survived: ' + forbidden);
}}
if (clean.getAttribute('onload') !== null) throw new Error('root onload survived');
const styleEl = clean.querySelector('style');
if (!styleEl || /@import|evil/i.test(styleEl.textContent) || !styleEl.textContent.includes('var(--ink)')) {{
  throw new Error('style block not sanitized properly: ' + (styleEl && styleEl.textContent));
}}
const gEl = clean.querySelector('g');
for (const badAttr of ['formaction', 'action', 'srcdoc', 'onclick']) {{
  if (gEl.getAttribute(badAttr) !== null) throw new Error('Forbidden attr survived: ' + badAttr);
}}
if (/evil/i.test(gEl.getAttribute('style') || '')) throw new Error('style attr not sanitized');
const aEl = clean.querySelector('a');
if (aEl.getAttribute('href') !== null || aEl.getAttribute('xlink:href') !== null) {{
  throw new Error('Unsafe <a> href survived');
}}
const pathEl = clean.querySelector('path');
if (/evil/i.test(pathEl.getAttribute('fill') || '') || pathEl.getAttribute('mask') !== 'url(#m1)') {{
  throw new Error('path url() attrs mis-sanitized');
}}
const uses = clean.querySelectorAll('use');
if (uses[0].getAttribute('href') !== '#sym-1' || uses[1].getAttribute('href') !== null) {{
  throw new Error('<use> href validation failed');
}}
const imgs = clean.querySelectorAll('image');
if (!imgs[0].getAttribute('href') || imgs[1].getAttribute('href') !== null) {{
  throw new Error('<image> recursive SVG validation failed');
}}

// 4. Reject DOCTYPE / ENTITY payloads
let threw = false;
try {{ pgParseSafeSvg('<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"/>', 'x'); }}
catch (_e) {{ threw = true; }}
if (!threw) throw new Error('DOCTYPE SVG should have been rejected');

// 5. All real docs/images hero & interactive SVGs parse cleanly and keep <path> and embedded <image href>
const fs = require('fs');
const path = require('path');
for (const relDir of ['docs/images/hero', 'docs/images/interactive']) {{
  const fullDir = path.join({json.dumps(str(ROOT))}, relDir);
  for (const fname of fs.readdirSync(fullDir)) {{
    if (!fname.endsWith('.svg')) continue;
    const rawSvg = fs.readFileSync(path.join(fullDir, fname), 'utf8');
    const parsed = pgParseSafeSvg(rawSvg, fname);
    const paths = parsed.querySelectorAll('path');
    if (paths.length === 0) throw new Error('Real docs SVG lost paths: ' + fname);
    for (const img of parsed.querySelectorAll('image')) {{
      if (!img.getAttribute('href') && !img.getAttribute('xlink:href')) {{
        throw new Error('Real docs SVG lost embedded brand icon <image href>: ' + fname);
      }}
    }}
  }}
}}

console.log('DOCS_SVG_ALLOWLIST_OK');
"""
        proc = subprocess.run(['node', '-e', probe], capture_output=True, text=True)
        assert proc.returncode == 0 and 'DOCS_SVG_ALLOWLIST_OK' in proc.stdout, (
            f'Node SVG allowlist probe failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}'
        )


# ═══════════════════════════ 3. CI WORKFLOWS & ACTION.YML ═══════════════════════════
class TestCiWorkflowsAndActionHardening:
    def test_sec_12_ci_tests_permissions_and_persist_credentials(self):
        tests_yml = ROOT / '.github' / 'workflows' / 'tests.yml'
        raw = tests_yml.read_text(encoding='utf-8')
        doc = VII.parse_yaml(raw)
        assert isinstance(doc, dict)

        # Top-level least-privilege read-only permissions
        assert doc.get('permissions') == {'contents': 'read'}

        jobs = doc['jobs']
        checkout_count = 0
        for jname, jdef in jobs.items():
            for step in jdef.get('steps') or []:
                uses = str(step.get('uses', ''))
                if uses.startswith('actions/checkout@'):
                    checkout_count += 1
                    with_cfg = step.get('with') or {}
                    assert with_cfg.get('persist-credentials') is False, (
                        f'tests.yml job {jname!r} checkout missing persist-credentials: false'
                    )
        assert checkout_count >= 2

    def test_release_workflow_checkout_disables_persist_credentials(self):
        release_yml = ROOT / '.github' / 'workflows' / 'release.yml'
        doc = VII.parse_yaml(release_yml.read_text(encoding='utf-8'))
        build_steps = doc['jobs']['build-wheel']['steps']
        checkouts = [s for s in build_steps if str(s.get('uses', '')).startswith('actions/checkout@')]
        assert len(checkouts) == 1
        assert (checkouts[0].get('with') or {}).get('persist-credentials') is False

    def test_action_yml_mktemp_fallback_and_tight_sticky_comment_filter(self):
        action_yml = ROOT / 'action.yml'
        doc = VII.parse_yaml(action_yml.read_text(encoding='utf-8'))
        steps = {s.get('id'): s for s in doc['runs']['steps'] if isinstance(s, dict) and s.get('id')}

        # 1. No predictable `/tmp/ve-pr-comment.md` fallback; uses `mktemp -d` when RUNNER_TEMP unset
        run_bot = steps['run-bot']['run']
        assert '${RUNNER_TEMP:-/tmp}' not in run_bot
        assert 'RUNNER_TEMP' in run_bot
        assert 'mktemp -d' in run_bot

        # 2. Tight sticky-comment filter blocks unrelated bots (e.g. dependabot[bot])
        js = steps['post-comment']['with']['script']
        assert 'botLogin' in js
        assert "c.user.type === 'Bot'" in js
        assert "c.user.login === 'github-actions[bot]'" in js
        assert "|| c.user.type === 'Bot'" not in js

        # Execute the exact sticky-comment matching predicate in Node.js
        m_find = re.search(r'const existing = comments\.find\((.*?)\);', js, re.S)
        assert m_find is not None
        probe = f"""
const marker = '<!-- ve-pr-diff-bot -->';
function pick(comments, botLogin) {{
  const existing = comments.find({m_find.group(1)});
  return existing ? existing.id : null;
}}
const base = [
  {{ id: 1, user: {{ login: 'dependabot[bot]', type: 'Bot' }}, body: marker + ' spoof' }},
  {{ id: 2, user: {{ login: 'alice', type: 'User' }}, body: marker + ' human' }},
];
if (pick(base, '') !== null) throw new Error('Unrelated bot or human matched!');
if (pick([...base, {{ id: 3, user: {{ login: 'github-actions[bot]', type: 'Bot' }}, body: marker }}], '') !== 3) {{
  throw new Error('github-actions[bot] did not match');
}}
if (pick([...base, {{ id: 4, user: {{ login: 'custom-ci[bot]', type: 'Bot' }}, body: marker }}], 'custom-ci[bot]') !== 4) {{
  throw new Error('authenticated botLogin did not match');
}}
if (pick([...base, {{ id: 5, user: {{ login: 'alice', type: 'User' }}, body: marker }}], 'alice') !== null) {{
  throw new Error('non-Bot user should not match');
}}
console.log('ACTION_FILTER_OK');
"""
        proc = subprocess.run(['node', '-e', probe], capture_output=True, text=True)
        assert proc.returncode == 0 and 'ACTION_FILTER_OK' in proc.stdout, proc.stderr


# ═══════════════════════════ 4. PACKAGING & WHEEL BUNDLER ═══════════════════════════
class TestPackagingAndWheelBundleHardening:
    def test_pyproject_packages_find_declares_excludes_and_dist_assets(self):
        data = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
        find_cfg = data['tool']['setuptools']['packages']['find']
        assert 'dist.assets' in find_cfg['include']
        excludes = set(find_cfg.get('exclude') or [])
        assert {'tests*', 'evals*', 'scripts.test_*'}.issubset(excludes)

    @pytest.mark.parametrize('forbidden_member', [
        '.DS_Store',
        'assets/.DS_Store',
        'certs/keystore.p12',
        'certs/server.pfx',
        'id_rsa',
        '.ssh/id_rsa.pub',
        'scripts/id_rsa_deploy',
        'scripts/ve.pyc',
        'scripts/__pycache__/ve.cpython-312.pyc',
        '.ve-pr-diffs/schema-diff.json',
        'pkg/.ve-pr-diffs/report.md',
    ])
    def test_find_forbidden_archive_members_flags_extended_patterns(self, forbidden_member):
        bad = BWB._find_forbidden_archive_members(
            ['ve_cli/__init__.py', 'dist/assets/tokens.css', forbidden_member],
            allow_bundles=True,
        )
        assert bad == [forbidden_member]

    def test_safe_extract_zip_enforces_size_cap_rejects_symlinks_and_zip_slip(self, tmp_path):
        assert BWB.MAX_WHEEL_UNCOMPRESSED_BYTES == 256 * 1024 * 1024

        # 1. Clean zip extracts normally
        good_zip = tmp_path / 'good.zip'
        with zipfile.ZipFile(good_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('ve_cli/__init__.py', '__version__ = "3.0.0"\n')
        dest_ok = tmp_path / 'dest_ok'
        dest_ok.mkdir()
        with zipfile.ZipFile(good_zip, 'r') as zf:
            BWB._safe_extract_zip(zf, dest_ok, max_total_bytes=1024)
        assert (dest_ok / 've_cli' / '__init__.py').read_text(encoding='utf-8') == '__version__ = "3.0.0"\n'

        # 2. Zip bomb exceeding max_total_bytes rejected cleanly
        bomb_zip = tmp_path / 'bomb.zip'
        with zipfile.ZipFile(bomb_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('big1.bin', b'A' * 600)
            zf.writestr('big2.bin', b'B' * 600)
        dest_bomb = tmp_path / 'dest_bomb'
        dest_bomb.mkdir()
        with zipfile.ZipFile(bomb_zip, 'r') as zf:
            with pytest.raises(ValueError, match='safety cap'):
                BWB._safe_extract_zip(zf, dest_bomb, max_total_bytes=1000)

        # 3. Declared oversized member (> 256 MiB) rejected before writing anything
        fake_info = zipfile.ZipInfo('huge.bin')
        fake_info.file_size = BWB.MAX_WHEEL_UNCOMPRESSED_BYTES + 1
        fake_zf = type('_FakeZF', (), {'infolist': lambda self: [fake_info]})()
        with pytest.raises(ValueError, match='safety cap'):
            BWB._safe_extract_zip(fake_zf, tmp_path / 'dest_huge')  # type: ignore[arg-type]

        # 4. Zip-slip traversal rejected
        slip_zip = tmp_path / 'slip.zip'
        with zipfile.ZipFile(slip_zip, 'w') as zf:
            zf.writestr('../escape.txt', 'owned')
        with zipfile.ZipFile(slip_zip, 'r') as zf:
            with pytest.raises(ValueError, match='escapes target directory'):
                BWB._safe_extract_zip(zf, tmp_path / 'dest_slip')

        # 5. Unix symlink member inside zip rejected
        sym_zip = tmp_path / 'sym.zip'
        with zipfile.ZipFile(sym_zip, 'w') as zf:
            zi = zipfile.ZipInfo('evil_link')
            zi.create_system = 3  # Unix
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, '/etc/passwd')
        with zipfile.ZipFile(sym_zip, 'r') as zf:
            with pytest.raises(ValueError, match='symlink'):
                BWB._safe_extract_zip(zf, tmp_path / 'dest_sym')
