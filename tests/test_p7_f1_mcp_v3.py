"""Comprehensive test suite for Part 2 Wave 1 — Feature F1:
Warm Multimodal MCP v3 + Self-Healing `polish_and_render`.

Covers:
  1. MCP v3 protocol capabilities (`tools`, `resources`, `prompts`), 10 tools,
     dual stdio framing (NDJSON + LSP Content-Length), `ve-mcp --help`, and
     code-health invariants (no new `_validate_mcp_*` helpers, no raw hex colors).
  2. Daemon-backed warm `render_diagram` (`use_daemon`, `VE_MCP_NO_DAEMON=1`,
     monkeypatch guard on `ve_render.render_spec`, transparent fallback to `direct`,
     `dry_run` bypass, `steps` fallback, `lang` & `standalone_svg` support).
  3. Native multimodal `include_images` (`type: "image"`, base64 PNG blocks,
     `image_themes`, `max_image_bytes` cap, `ve_fs_guard.open_readonly_nofollow`
     symlink protection, `_mcp_images` stripped from JSON text & `structuredContent`).
  4. Dynamic `get_template` tool (listing, exact stem/filename, numeric prefix,
     fuzzy keyword, dynamic discovery of new templates, path traversal rejection).
  5. Single-shot self-healing `polish_and_render` tool (autofix + render + visual QA +
     multimodal PNG blocks, `spec_path` confinement, `min_visual_score`, compile errors).
  6. MCP Resources (`resources/list`, `resources/templates/list`, `resources/read` for
     `ve://templates`, `ve://templates/{stem}`, `ve://strategies`, `ve://schema`,
     `ve://cheatsheet`, plus symlink & path traversal security).
  7. MCP Prompts (`prompts/list`, `prompts/get` for `draw-figure`, `fresh-eyes-review`,
     `architecture-diff`, plus parameter validation).
  8. Live E2E warm-daemon render latency & `polish_and_render` closed-loop test
     using an isolated temporary daemon socket with guaranteed teardown.
"""
from __future__ import annotations

import base64
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import time
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT / 'scripts'), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mcp_server  # noqa: E402
import ve_cli  # noqa: E402
import ve_cli.mcp as ve_cli_mcp  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_daemon as VDAEMON  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402


# ───────────────────────── Helpers ─────────────────────────
def _make_png_bytes(
    width: int = 120,
    height: int = 80,
    bg: tuple[int, int, int] = (237, 240, 244),
    fg: tuple[int, int, int] = (17, 26, 43),
    clip_top: bool = False,
) -> bytes:
    """Create a valid pure-Python PNG with clean margins and high-contrast content."""
    rgba = bytearray(bytes((*bg, 255)) * (width * height))

    def _fill(x0: int, y0: int, x1: int, y1: int, col: tuple[int, int, int]) -> None:
        c = bytes((*col, 255))
        for y in range(max(0, y0), min(height, y1 + 1)):
            row = y * width * 4
            for x in range(max(0, x0), min(width, x1 + 1)):
                rgba[row + x * 4:row + x * 4 + 4] = c

    # Centered frame + high-contrast strokes
    _fill(20, 16, width - 21, 18, fg)
    _fill(20, height - 19, width - 21, height - 17, fg)
    _fill(20, 16, 22, height - 17, fg)
    _fill(width - 23, 16, width - 21, height - 17, fg)
    for x in range(32, width - 34, 10):
        _fill(x, 30, x + 2, 48, fg)
        _fill(x + 4, 30, x + 6, 48, fg)
        _fill(x, 38, x + 6, 40, fg)
    if clip_top:
        _fill(30, 0, 90, 6, (214, 41, 75))

    return VVQA.encode_png(width, height, rgba)


def _write_clean_pair(out_dir: pathlib.Path, name: str, *, clip_light: bool = False) -> tuple[pathlib.Path, pathlib.Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    lp = out_dir / f'{name}-light.png'
    dp = out_dir / f'{name}-dark.png'
    lp.write_bytes(_make_png_bytes(bg=(237, 240, 244), fg=(17, 26, 43), clip_top=clip_light))
    dp.write_bytes(_make_png_bytes(bg=(13, 18, 25), fg=(232, 238, 247), clip_top=False))
    return lp, dp


def _rpc(srv: mcp_server.MCPServer, method: str, params: dict | None = None, req_id: int | None = 1) -> dict | None:
    msg: dict = {'jsonrpc': '2.0', 'method': method}
    if req_id is not None:
        msg['id'] = req_id
    if params is not None:
        msg['params'] = params
    return srv.handle_message(msg)


def _call_tool(srv: mcp_server.MCPServer, name: str, arguments: dict | None = None, req_id: int = 1) -> dict:
    resp = _rpc(srv, 'tools/call', {'name': name, 'arguments': arguments or {}}, req_id=req_id)
    assert resp is not None
    return resp


def _simple_spec() -> dict:
    return {
        'layout': 'dag-lr',
        'elements': [
            {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'Gateway'},
            {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Postgres'},
            {'t': 'arrow', 'from': 'gw', 'to': 'db', 'text': 'SQL'},
        ],
    }


def _overlapping_spec() -> dict:
    return {
        'elements': [
            {'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 140, 'h': 60, 'text': 'Order API'},
            {'t': 'box', 'id': 'b', 'x': 90, 'y': 50, 'w': 140, 'h': 60, 'text': 'Payment Svc'},
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'charge'},
        ],
    }


# ═══════════════════ 1. PROTOCOL, CAPABILITIES & INVARIANTS ═══════════════════
class TestMcpV3ProtocolAndMetadata:
    def test_initialize_capabilities_and_all_ten_tools(self):
        srv = mcp_server.MCPServer()
        init = _rpc(srv, 'initialize', {'protocolVersion': '2024-11-05', 'clientInfo': {'name': 'test', 'version': '1'}})
        assert init['result']['capabilities'] == {'tools': {}, 'resources': {}, 'prompts': {}}
        assert init['result']['serverInfo']['name'] == 'drawing-excalidraw-figures'
        assert init['result']['serverInfo']['version'] == ve_cli.__version__

        r_tools = _rpc(srv, 'tools/list', req_id=2)
        tools = r_tools['result']['tools']
        names = [t['name'] for t in tools]
        assert names == [
            'validate_spec',
            'search_presets',
            'import_source',
            'render_diagram',
            'autofix_spec',
            'diff_diagrams',
            'scan_repository',
            'audit_visual',
            'get_template',
            'polish_and_render',
        ]
        by_name = {t['name']: t for t in tools}
        rd_props = by_name['render_diagram']['inputSchema']['properties']
        for key in ('use_daemon', 'include_images', 'image_themes', 'max_image_bytes', 'lang', 'labels', 'standalone_svg'):
            assert key in rd_props, f'render_diagram missing schema property {key}'

        pr_props = by_name['polish_and_render']['inputSchema']['properties']
        for key in (
            'spec', 'spec_path', 'name', 'out_dir', 'max_iters', 'aggressive',
            'style', 'palette', 'scale', 'lang', 'labels', 'use_daemon',
            'audit_visual', 'min_visual_score', 'include_images',
        ):
            assert key in pr_props, f'polish_and_render missing schema property {key}'

        gt_props = by_name['get_template']['inputSchema']['properties']
        assert 'name' in gt_props and 'list_only' in gt_props

    def test_notifications_return_none_for_new_methods(self):
        srv = mcp_server.MCPServer()
        for method, params in (
            ('resources/list', None),
            ('resources/templates/list', None),
            ('resources/read', {'uri': 've://templates'}),
            ('prompts/list', None),
            ('prompts/get', {'name': 'draw-figure', 'arguments': {'topic': 'test'}}),
        ):
            assert _rpc(srv, method, params, req_id=None) is None

    def test_code_health_invariants_and_cli_help(self, capsys):
        src = (ROOT / 'scripts' / 'mcp_server.py').read_text(encoding='utf-8')
        # Zero new _validate_mcp_* definitions beyond the 4 pre-existing validators
        validators = re.findall(r'^def (_validate_mcp_\w+)\s*\(', src, re.M)
        assert validators == [
            '_validate_mcp_palette',
            '_validate_mcp_out_dir',
            '_validate_mcp_scan_dir',
            '_validate_mcp_png_path',
        ]
        # Zero raw hex colors in mcp_server.py or ve_cli/mcp.py
        for rel in ('scripts/mcp_server.py', 've_cli/mcp.py'):
            txt = (ROOT / rel).read_text(encoding='utf-8')
            assert re.findall(r'#[0-9a-fA-F]{3,8}\b', txt) == []

        # CLI help documents new MCP v3 capabilities
        assert ve_cli_mcp.main(['--help']) == 0
        help_out = capsys.readouterr().out
        assert 'get_template' in help_out
        assert 'polish_and_render' in help_out
        assert 've://templates' in help_out
        assert 'draw-figure' in help_out

    def test_subprocess_stdio_ndjson_and_lsp_v3_methods(self):
        msgs = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'resources/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'resources/read', 'params': {'uri': 've://strategies'}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'prompts/list'},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'prompts/get', 'params': {'name': 'draw-figure', 'arguments': {'topic': 'Kafka CDC'}}},
            {'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call', 'params': {'name': 'get_template', 'arguments': {'name': 'vpc'}}},
        ]
        stdin_nd = ''.join(json.dumps(m) + '\n' for m in msgs).encode('utf-8')
        proc = subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / 'mcp_server.py')],
            input=stdin_nd,
            capture_output=True,
            timeout=20,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode('utf-8', errors='replace')
        resps = {json.loads(ln)['id']: json.loads(ln) for ln in proc.stdout.decode('utf-8').splitlines() if ln.strip()}
        assert resps[1]['result']['capabilities'] == {'tools': {}, 'resources': {}, 'prompts': {}}
        assert len(resps[2]['result']['resources']) == 4
        assert 'process-flow' in resps[3]['result']['contents'][0]['text']
        assert [p['name'] for p in resps[4]['result']['prompts']] == ['draw-figure', 'fresh-eyes-review', 'architecture-diff']
        assert 'Kafka CDC' in resps[5]['result']['messages'][0]['content']['text']
        tpl = json.loads(resps[6]['result']['content'][0]['text'])
        assert tpl['ok'] is True and tpl['stem'] == '31-cloud-vpc-zones'

        # LSP Content-Length framing for resources/templates/list
        def _pack(obj: dict) -> bytes:
            b = json.dumps(obj).encode('utf-8')
            return f'Content-Length: {len(b)}\r\n\r\n'.encode('ascii') + b

        lsp_in = b''.join([
            _pack({'jsonrpc': '2.0', 'id': 20, 'method': 'initialize', 'params': {}}),
            _pack({'jsonrpc': '2.0', 'id': 21, 'method': 'resources/templates/list'}),
        ])
        proc_lsp = subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / 'mcp_server.py')],
            input=lsp_in,
            capture_output=True,
            timeout=20,
            check=False,
        )
        assert proc_lsp.returncode == 0
        raw = proc_lsp.stdout
        pos, frames = 0, []
        while pos < len(raw):
            sep = raw.index(b'\r\n\r\n', pos)
            cl = int(raw[pos:sep].decode('ascii').split(':', 1)[1].strip())
            frames.append(json.loads(raw[sep + 4:sep + 4 + cl].decode('utf-8')))
            pos = sep + 4 + cl
        assert frames[0]['result']['capabilities'] == {'tools': {}, 'resources': {}, 'prompts': {}}
        assert frames[1]['result']['resourceTemplates'][0]['uriTemplate'] == 've://templates/{stem}'


# ═══════════════════ 2. WARM DAEMON RENDER & FALLBACK ═══════════════════
class TestWarmDaemonRenderDiagram:
    def test_routes_via_daemon_by_default_and_passes_options(self, tmp_path, monkeypatch):
        monkeypatch.delenv('VE_MCP_NO_DAEMON', raising=False)
        captured: list[dict] = []

        def _fake_daemon_render(spec_or_path, **kw):
            captured.append({'spec': spec_or_path, **kw})
            out_p = pathlib.Path(kw['out_dir'])
            lp, dp = _write_clean_pair(out_p, kw['name'])
            return {
                'ok': True,
                'name': kw['name'],
                'dryRun': False,
                'elements': 4,
                'style': kw.get('style') or 'sketch',
                'palette': kw.get('palette') if isinstance(kw.get('palette'), str) else 'custom',
                'errors': [],
                'warnings': [],
                'svg': '<svg viewBox="0 0 200 100"/>',
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp)},
                'width': 200.0,
                'height': 100.0,
                'scale': kw.get('scale', 1.0),
                'warm': True,
            }

        monkeypatch.setattr(VDAEMON, 'render_via_daemon', _fake_daemon_render)
        res, is_err = mcp_server._tool_render_diagram({
            'spec': _simple_spec(),
            'out_dir': str(tmp_path),
            'name': 'warm_fig',
            'style': 'clean',
            'palette': 'ocean',
            'scale': 2,
            'standalone_svg': True,
            'animate': 'flow',
        })
        assert is_err is False
        assert res['ok'] is True
        assert res['render_backend'] == 'daemon'
        assert len(captured) == 1
        assert captured[0]['auto_start'] is True
        assert captured[0]['style'] == 'clean'
        assert captured[0]['palette'] == 'ocean'
        assert captured[0]['scale'] == 2.0
        assert captured[0]['standalone'] is True
        assert captured[0]['animate'] == 'flow'

    def test_daemon_fallback_to_direct_on_error_and_env_disable(self, tmp_path, monkeypatch):
        monkeypatch.delenv('VE_MCP_NO_DAEMON', raising=False)

        # Verify transparent fallback when daemon raises an exception, without breaking monkeypatch guard:
        # Call _render_with_backend directly with real-module check already evaluated (use_daemon=True).
        daemon_calls = 0

        def _broken_daemon(*_a, **_kw):
            nonlocal daemon_calls
            daemon_calls += 1
            raise VDAEMON.DaemonError('sandbox blocked AF_UNIX')

        direct_calls = 0

        def _fake_direct(spec, out_dir, *, name='figure', **_kw):
            nonlocal direct_calls
            direct_calls += 1
            return {
                'ok': True,
                'name': name,
                'dryRun': False,
                'elements': 3,
                'style': 'sketch',
                'palette': 'default',
                'errors': [],
                'warnings': [],
                'svg': '<svg/>',
                'outputs': {},
            }

        monkeypatch.setattr(VDAEMON, 'render_via_daemon', _broken_daemon)
        monkeypatch.setattr(_vr, 'render_spec', _fake_direct)

        # 1. Direct _render_with_backend(use_daemon=True) catches DaemonError and falls back cleanly
        ctx = _vc.RenderContext.from_spec(_simple_spec())
        rec, backend = mcp_server._render_with_backend(
            _simple_spec(), tmp_path, name='fb', ctx=ctx, use_daemon=True,
        )
        assert daemon_calls == 1
        assert direct_calls == 1
        assert backend == 'direct'
        assert rec['ok'] is True

        # 2. Security/parameter rejection INVALID_PARAMS from daemon MUST NOT silently fall back to direct render
        monkeypatch.setattr(
            VDAEMON,
            'render_via_daemon',
            lambda *_a, **_kw: {'ok': False, 'code': 'INVALID_PARAMS', 'error': 'rejected by daemon'},
        )
        direct_before = direct_calls
        rec2, backend2 = mcp_server._render_with_backend(
            _simple_spec(), tmp_path, name='fb2', ctx=ctx, use_daemon=True,
        )
        assert backend2 == 'daemon'
        assert rec2['ok'] is False
        assert rec2['code'] == 'INVALID_PARAMS'
        assert direct_calls == direct_before

        # 2b. Transient/infra errors (BUSY, PAYLOAD_TOO_LARGE, INVALID_JSON, WORKER_CRASH) DO fall back to direct render
        for fallback_code in ('BUSY', 'PAYLOAD_TOO_LARGE', 'INVALID_JSON', 'WORKER_CRASH'):
            monkeypatch.setattr(
                VDAEMON,
                'render_via_daemon',
                lambda *_a, _c=fallback_code, **_kw: {'ok': False, 'code': _c, 'error': f'daemon {_c}'},
            )
            before_c = direct_calls
            rec_fb, backend_fb = mcp_server._render_with_backend(
                _simple_spec(), tmp_path, name=f'fb_{fallback_code.lower()}', ctx=ctx, use_daemon=True,
            )
            assert backend_fb == 'direct', f'Expected direct fallback for {fallback_code}'
            assert rec_fb['ok'] is True
            assert direct_calls == before_c + 1

        # 3. Monkeypatch guard: _tool_render_diagram detects monkeypatched ve_render.render_spec and skips daemon
        daemon_calls = 0
        monkeypatch.setattr(VDAEMON, 'render_via_daemon', _broken_daemon)
        res_mp, is_err_mp = mcp_server._tool_render_diagram({'spec': _simple_spec(), 'out_dir': str(tmp_path)})
        assert is_err_mp is False and res_mp['ok'] is True
        assert res_mp['render_backend'] == 'direct'
        assert daemon_calls == 0

    def test_use_daemon_flag_env_and_dry_run_gating(self, monkeypatch):
        # Use real ve_render.render_spec module check (not monkeypatched here)
        assert getattr(_vr.render_spec, '__module__', '') == 've_render'
        monkeypatch.delenv('VE_MCP_NO_DAEMON', raising=False)
        assert mcp_server._use_daemon_enabled({}, dry_run=False) is True
        assert mcp_server._use_daemon_enabled({}, dry_run=True) is False
        assert mcp_server._use_daemon_enabled({}, dry_run=False, has_unsupported=True) is False
        assert mcp_server._use_daemon_enabled({'use_daemon': False}, dry_run=False) is False

        monkeypatch.setenv('VE_MCP_NO_DAEMON', '1')
        assert mcp_server._use_daemon_enabled({}, dry_run=False) is False
        assert mcp_server._use_daemon_enabled({'use_daemon': True}, dry_run=False) is False
        for truthy in ('true', 'YES', 'on'):
            monkeypatch.setenv('VE_MCP_NO_DAEMON', truthy)
            assert mcp_server._use_daemon_enabled({'use_daemon': True}, dry_run=False) is False

        with pytest.raises(ValueError, match='boolean'):
            mcp_server._use_daemon_enabled({'use_daemon': 'yes'}, dry_run=False)

    def test_out_dir_blocks_home_and_sensitive_home_even_when_cwd_is_home(self, tmp_path, monkeypatch):
        fake_home = tmp_path / 'fake_home'
        (fake_home / '.ssh').mkdir(parents=True)
        (fake_home / '.aws').mkdir(parents=True)
        work_dir = fake_home / 'diagrams'
        work_dir.mkdir()

        monkeypatch.setenv('HOME', str(fake_home))
        monkeypatch.chdir(fake_home)
        monkeypatch.delenv('VE_MCP_ALLOWED_OUT_ROOTS', raising=False)

        for bad in ('~', str(fake_home), '.', '~/.ssh', str(fake_home / '.ssh'), str(fake_home / '.aws')):
            with pytest.raises(ValueError, match='restricted or sensitive'):
                mcp_server._validate_mcp_out_dir(bad)

        # Normal subdirectory under $HOME is still permitted
        assert mcp_server._validate_mcp_out_dir(str(work_dir)) == work_dir.resolve()

        # Even if VE_MCP_ALLOWED_OUT_ROOTS explicitly contains $HOME, $HOME and ~/.ssh stay blocked
        monkeypatch.setenv('VE_MCP_ALLOWED_OUT_ROOTS', str(fake_home))
        for bad in ('~', str(fake_home), '~/.ssh', str(fake_home / '.ssh')):
            with pytest.raises(ValueError, match='restricted or sensitive'):
                mcp_server._validate_mcp_out_dir(bad)

    def test_daemon_scalar_error_preserved_in_render_and_polish(self, tmp_path, monkeypatch):
        monkeypatch.delenv('VE_MCP_NO_DAEMON', raising=False)
        assert getattr(_vr.render_spec, '__module__', '') == 've_render'
        monkeypatch.setattr(
            VDAEMON,
            'render_via_daemon',
            lambda *_a, **_kw: {'ok': False, 'code': 'INVALID_PARAMS', 'error': 'daemon rejected parameter'},
        )

        r_ren, err_ren = mcp_server._tool_render_diagram({
            'spec': _simple_spec(),
            'out_dir': str(tmp_path),
            'name': 'err_preserve',
        })
        assert err_ren is True
        assert r_ren['ok'] is False
        assert r_ren['render_backend'] == 'daemon'
        assert r_ren['errors'] == ['daemon rejected parameter']

        r_pol, err_pol = mcp_server._tool_polish_and_render({
            'spec': _simple_spec(),
            'out_dir': str(tmp_path),
            'name': 'err_preserve_pol',
            'include_images': False,
            'audit_visual': False,
        })
        assert err_pol is True
        assert r_pol['ok'] is False
        assert r_pol['render_backend'] == 'daemon'
        assert r_pol['errors'] == ['daemon rejected parameter']

    def test_render_diagram_lang_and_labels_inline_handling(self, tmp_path, monkeypatch):
        # Inline spec with lang but without labels returns upfront validation error
        for dry_flag in (True, False):
            res_missing, err_missing = mcp_server._tool_render_diagram({
                'spec': _simple_spec(),
                'lang': 'vi',
                'dry_run': dry_flag,
            })
            assert err_missing is True and res_missing['ok'] is False
            assert any('labels' in e for e in res_missing['errors'])

        # Non-dict or non-string labels rejected upfront
        for bad_labels in ('not-a-dict', ['Gateway'], {'Gateway': 123}, {'Gateway': 'ok\x00bad'}):
            res_bad, err_bad = mcp_server._tool_render_diagram({
                'spec': _simple_spec(),
                'lang': 'vi',
                'labels': bad_labels,
                'dry_run': True,
            })
            assert err_bad is True and res_bad['ok'] is False

        # Valid inline lang + labels with real dry_run succeeds end-to-end
        vi_labels = {'Gateway': 'Cong', 'Postgres': 'CSDL', 'SQL': 'Truy van'}
        res_dry, err_dry = mcp_server._tool_render_diagram({
            'spec': _simple_spec(),
            'lang': 'vi',
            'labels': vi_labels,
            'dry_run': True,
        })
        assert err_dry is False and res_dry['ok'] is True
        assert res_dry['render_backend'] == 'direct'

        # Non-dry-run with lang + labels bypasses daemon and forwards labels to ve_render.render_spec
        daemon_called = False

        def _fail_daemon(*_a, **_kw):
            nonlocal daemon_called
            daemon_called = True
            raise AssertionError('daemon should be bypassed when labels is provided')

        seen_direct: list[dict] = []

        def _fake_direct(sp, out_dir, **kw):
            seen_direct.append({'spec': sp, 'out_dir': out_dir, **kw})
            return {
                'ok': True, 'name': kw.get('name', 'figure'), 'dryRun': False,
                'elements': 3, 'style': 'sketch', 'palette': 'default',
                'errors': [], 'warnings': [], 'svg': '<svg/>', 'outputs': {},
            }

        monkeypatch.setattr(VDAEMON, 'render_via_daemon', _fail_daemon)
        monkeypatch.setattr(_vr, 'render_spec', _fake_direct)
        res_loc, err_loc = mcp_server._tool_render_diagram({
            'spec': _simple_spec(),
            'out_dir': str(tmp_path),
            'name': 'loc_fig',
            'lang': 'vi',
            'labels': vi_labels,
        })
        assert err_loc is False and res_loc['ok'] is True
        assert res_loc['render_backend'] == 'direct'
        assert daemon_called is False
        assert len(seen_direct) == 1
        assert seen_direct[0]['lang'] == 'vi'
        assert seen_direct[0]['labels'] == vi_labels

    def test_render_diagram_rejects_invalid_lang_scale_and_use_daemon(self):
        for bad_args in (
            {'spec': _simple_spec(), 'lang': '../etc/passwd', 'dry_run': True},
            {'spec': _simple_spec(), 'lang': 'en\x00vi', 'dry_run': True},
            {'spec': _simple_spec(), 'scale': True, 'dry_run': True},
            {'spec': _simple_spec(), 'scale': 99, 'dry_run': True},
            {'spec': _simple_spec(), 'use_daemon': 'nope'},
        ):
            res, is_err = mcp_server._tool_render_diagram(bad_args)
            assert is_err is True and res['ok'] is False


# ═══════════════════ 3. MULTIMODAL IMAGE BLOCKS ═══════════════════
class TestMultimodalImageBlocks:
    def _install_fake_render(self, monkeypatch, *, clip_light: bool = False):
        def _fake(sp, out_dir, *, name='figure', **_kw):
            out_p = pathlib.Path(out_dir)
            lp, dp = _write_clean_pair(out_p, name, clip_light=clip_light)
            return {
                'ok': True,
                'name': name,
                'dryRun': False,
                'elements': 3,
                'style': 'sketch',
                'palette': 'default',
                'errors': [],
                'warnings': [],
                'svg': '<svg viewBox="0 0 120 80"/>',
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp)},
                'width': 120.0,
                'height': 80.0,
                'scale': 1.0,
            }

        monkeypatch.setattr(_vr, 'render_spec', _fake)

    def test_render_diagram_default_text_only_and_opt_in_multimodal_images(self, tmp_path, monkeypatch):
        self._install_fake_render(monkeypatch)
        srv = mcp_server.MCPServer()

        # Default include_images=False -> single text content block
        r_text = _call_tool(srv, 'render_diagram', {'spec': _simple_spec(), 'out_dir': str(tmp_path), 'name': 'lean'})
        assert r_text['result']['isError'] is False
        assert len(r_text['result']['content']) == 1
        assert r_text['result']['content'][0]['type'] == 'text'
        assert '_mcp_images' not in r_text['result']['structuredContent']

        # Opt-in include_images=True -> text + Light PNG + Dark PNG blocks
        r_img = _call_tool(srv, 'render_diagram', {
            'spec': _simple_spec(),
            'out_dir': str(tmp_path),
            'name': 'multi',
            'include_images': True,
        })
        assert r_img['result']['isError'] is False
        content = r_img['result']['content']
        assert len(content) == 3
        assert content[0]['type'] == 'text'
        assert '_mcp_images' not in content[0]['text']
        assert '_mcp_images' not in r_img['result']['structuredContent']

        light_bytes = (tmp_path / 'multi-light.png').read_bytes()
        dark_bytes = (tmp_path / 'multi-dark.png').read_bytes()
        assert content[1]['type'] == 'image' and content[1]['mimeType'] == 'image/png'
        assert base64.b64decode(content[1]['data']) == light_bytes
        assert content[2]['type'] == 'image' and content[2]['mimeType'] == 'image/png'
        assert base64.b64decode(content[2]['data']) == dark_bytes

    def test_render_diagram_returns_the_svg_text_only_on_request(self, tmp_path, monkeypatch):
        """The SVG of a large figure is about 39,000 tokens; its path is enough to work with."""
        self._install_fake_render(monkeypatch)
        srv = mcp_server.MCPServer()
        args = {'spec': _simple_spec(), 'out_dir': str(tmp_path)}
        assert 'svg' not in _call_tool(srv, 'render_diagram', args)['result']['structuredContent']
        assert '<svg' in _call_tool(srv, 'render_diagram', {**args, 'include_svg': True})['result']['structuredContent']['svg']

    @pytest.mark.parametrize('tool', ['render_diagram', 'polish_and_render'])
    def test_files_rendered_without_an_out_dir_stay_where_the_answer_says(self, tool, tmp_path, monkeypatch):
        """Otherwise a second render is needed just to get the files."""
        self._install_fake_render(monkeypatch)
        monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
        srv = mcp_server.MCPServer()

        def outputs():
            res = _call_tool(srv, tool, {'spec': _simple_spec()})['result']
            return res['structuredContent'].get('outputs') or {}, ' '.join(res['structuredContent']['warnings'])

        kept, _ = outputs()
        assert set(kept) == {'lightPng', 'darkPng'} and all(pathlib.Path(f).is_file() for f in kept.values())

        # the owner of the server allows other places only: nothing stays, and the answer says so
        before = set(tmp_path.iterdir())
        allowed = tmp_path / 'allowed'
        allowed.mkdir()
        monkeypatch.setenv('VE_MCP_ALLOWED_OUT_ROOTS', str(allowed))
        kept, warnings = outputs()
        assert kept == {} and 'out_dir' in warnings
        assert set(tmp_path.iterdir()) == before | {allowed}

    def test_a_dry_run_leaves_no_folder_behind(self, tmp_path, monkeypatch):
        monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
        res = _call_tool(mcp_server.MCPServer(), 'render_diagram', {'spec': _simple_spec(), 'dry_run': True})
        assert res['result']['structuredContent']['ok'] is True and list(tmp_path.iterdir()) == []

    def test_an_unchanged_spec_is_not_sent_back(self, tmp_path, monkeypatch):
        """The caller has just sent it; only a spec that autofix changed is news."""
        self._install_fake_render(monkeypatch)
        srv = mcp_server.MCPServer()
        for tool, extra in (('autofix_spec', {}), ('polish_and_render', {'out_dir': str(tmp_path)})):
            same = _call_tool(srv, tool, {'spec': _simple_spec(), **extra})['result']['structuredContent']
            fixed = _call_tool(srv, tool, {'spec': _overlapping_spec(), **extra})['result']['structuredContent']
            assert same['ok'] and 'spec' not in same, tool
            assert fixed['ok'] and fixed['spec']['elements'], tool

    def test_the_text_of_an_answer_carries_no_layout_spaces(self):
        res = _call_tool(mcp_server.MCPServer(), 'get_template', {'name': '01-request-flow'})['result']
        assert res['content'][0]['text'] == json.dumps(res['structuredContent'], ensure_ascii=False, separators=(',', ':'))

    def test_image_themes_subset_max_bytes_cap_and_symlink_rejection(self, tmp_path, monkeypatch):
        self._install_fake_render(monkeypatch)
        srv = mcp_server.MCPServer()

        # Subset theme: dark only
        r_dark = _call_tool(srv, 'render_diagram', {
            'spec': _simple_spec(),
            'out_dir': str(tmp_path),
            'name': 'darkonly',
            'include_images': True,
            'image_themes': ['dark'],
        })
        content = r_dark['result']['content']
        assert len(content) == 2
        assert base64.b64decode(content[1]['data']) == (tmp_path / 'darkonly-dark.png').read_bytes()

        # Invalid image_themes rejected
        for bad_themes in ([], ['sepia'], 'light'):
            r_bad = _call_tool(srv, 'render_diagram', {
                'spec': _simple_spec(),
                'include_images': True,
                'image_themes': bad_themes,
            })
            assert r_bad['result']['isError'] is True

        # max_image_bytes too small skips image with warning instead of failing
        r_cap = _call_tool(srv, 'render_diagram', {
            'spec': _simple_spec(),
            'out_dir': str(tmp_path),
            'name': 'capped',
            'include_images': True,
            'max_image_bytes': 10,
        })
        assert r_cap['result']['isError'] is False
        assert len(r_cap['result']['content']) == 1
        warns = r_cap['result']['structuredContent']['warnings']
        assert any('exceeds maximum allowed size' in w for w in warns)

        # Symlink PNG rejected safely via ve_fs_guard
        secret_png = tmp_path / 'secret.png'
        secret_png.write_bytes(_make_png_bytes())
        sym_png = tmp_path / 'sym-light.png'
        sym_png.symlink_to(secret_png)
        warns_sym: list[str] = []
        blocks = mcp_server._load_png_image_blocks({'lightPng': str(sym_png)}, ['light'], 5 * 1024 * 1024, warns_sym)
        assert blocks == []
        assert any('symlink' in w.lower() for w in warns_sym)

    def test_load_png_image_blocks_rejects_escape_outside_out_dir_and_png_path_blocks_sensitive_home(
        self, tmp_path, monkeypatch
    ):
        out_dir = tmp_path / 'render_out'
        out_dir.mkdir()
        outside_dir = tmp_path / 'outside'
        outside_dir.mkdir()
        outside_png = outside_dir / 'escaped-light.png'
        outside_png.write_bytes(_make_png_bytes())

        # Direct call with out_dir rejects PNG located outside out_dir
        warns: list[str] = []
        blocks = mcp_server._load_png_image_blocks(
            {'lightPng': str(outside_png)},
            ['light'],
            5 * 1024 * 1024,
            warns,
            out_dir=out_dir,
        )
        assert blocks == []
        assert any('escapes allowed root' in w for w in warns)

        # End-to-end _tool_render_diagram passes out_dir so out-of-dir PNG paths cannot be exfiltrated
        monkeypatch.setattr(
            _vr,
            'render_spec',
            lambda sp, od, *, name='figure', **_kw: {
                'ok': True, 'name': name, 'dryRun': False, 'elements': 3,
                'style': 'sketch', 'palette': 'default', 'errors': [], 'warnings': [],
                'outputs': {'lightPng': str(outside_png)},
            },
        )
        srv = mcp_server.MCPServer()
        r_esc = _call_tool(srv, 'render_diagram', {
            'spec': _simple_spec(),
            'out_dir': str(out_dir),
            'include_images': True,
            'image_themes': ['light'],
        })
        assert len(r_esc['result']['content']) == 1
        assert any('escapes allowed root' in w for w in r_esc['result']['structuredContent']['warnings'])

        # _validate_mcp_png_path enforces FSG.is_sensitive_home_path even when VE_MCP_ALLOWED_OUT_ROOTS includes $HOME
        fake_home = tmp_path / 'fake_home'
        (fake_home / '.ssh').mkdir(parents=True)
        ssh_png = fake_home / '.ssh' / 'badge.png'
        ssh_png.write_bytes(_make_png_bytes())
        monkeypatch.setenv('HOME', str(fake_home))
        monkeypatch.setenv('VE_MCP_ALLOWED_OUT_ROOTS', str(fake_home))
        with pytest.raises(ValueError, match='restricted'):
            mcp_server._validate_mcp_png_path(str(ssh_png), label='light_png')


# ═══════════════════ 4. GET_TEMPLATE TOOL ═══════════════════
class TestGetTemplateTool:
    def test_list_and_exact_and_fuzzy_matches(self):
        srv = mcp_server.MCPServer()

        # List all templates dynamically
        r_all = _call_tool(srv, 'get_template', {'list_only': True})
        assert r_all['result']['isError'] is False
        d_all = r_all['result']['structuredContent']
        assert d_all['ok'] is True
        assert d_all['count'] >= 35
        assert len(d_all['templates']) == d_all['count']
        sample = d_all['templates'][0]
        for key in ('stem', 'filename', 'title', 'layout', 'element_count', 'types'):
            assert key in sample

        # Omitting name also lists
        r_empty = _call_tool(srv, 'get_template', {})
        assert r_empty['result']['structuredContent']['count'] == d_all['count']

        # Exact stem, exact filename, numeric prefix, fuzzy keyword
        for query, expected_stem in (
            ('31-cloud-vpc-zones', '31-cloud-vpc-zones'),
            ('31-cloud-vpc-zones.json', '31-cloud-vpc-zones'),
            ('31', '31-cloud-vpc-zones'),
            ('vpc', '31-cloud-vpc-zones'),
            ('sequence', '11-sequence'),
            ('swimlane', '22-swimlane'),
        ):
            r_hit = _call_tool(srv, 'get_template', {'name': query})
            assert r_hit['result']['isError'] is False, f'query={query!r} failed'
            hit = r_hit['result']['structuredContent']
            assert hit['ok'] is True
            assert hit['stem'] == expected_stem
            assert hit['filename'] == f'{expected_stem}.json'
            assert isinstance(hit['spec'], dict) and 'elements' in hit['spec']

    def test_dynamic_discovery_of_new_dag_template(self, tmp_path, monkeypatch):
        ex_dir = tmp_path / 'examples'
        ex_dir.mkdir()
        dag_spec = {
            'title': 'Auto DAG Service Mesh',
            'layout': 'dag-auto',
            'strategy': 'architecture',
            'elements': [
                {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'text': 'GW'},
                {'t': 'node', 'preset': 'redis', 'id': 'rd', 'text': 'Redis'},
                {'t': 'arrow', 'from': 'gw', 'to': 'rd', 'text': 'GET'},
            ],
        }
        (ex_dir / '35-auto-dag-mesh.json').write_text(json.dumps(dag_spec), encoding='utf-8')
        monkeypatch.setattr(_vc, 'ROOT', tmp_path)

        res_list, err_list = mcp_server._tool_get_template({'list_only': True})
        assert err_list is False and res_list['count'] == 1
        assert res_list['templates'][0]['layout'] == 'dag-auto'
        assert res_list['templates'][0]['stem'] == '35-auto-dag-mesh'

        res_dag, err_dag = mcp_server._tool_get_template({'name': 'dag'})
        assert err_dag is False and res_dag['ok'] is True
        assert res_dag['stem'] == '35-auto-dag-mesh'
        assert res_dag['layout'] == 'dag-auto'
        assert res_dag['spec']['title'] == 'Auto DAG Service Mesh'

    def test_no_match_suggestions_and_path_traversal_rejection(self):
        srv = mcp_server.MCPServer()

        r_miss = _call_tool(srv, 'get_template', {'name': 'zzz_completely_unknown_999'})
        assert r_miss['result']['isError'] is True
        d_miss = r_miss['result']['structuredContent']
        assert d_miss['ok'] is False
        assert isinstance(d_miss['suggestions'], list) and len(d_miss['suggestions']) >= 1

        for bad_name in ('../SKILL.md', '../../etc/passwd', '/etc/passwd', 'a/b', 'a\\b', '.hidden', '01\x00x'):
            r_bad = _call_tool(srv, 'get_template', {'name': bad_name})
            assert r_bad['result']['isError'] is True, f'Expected rejection for {bad_name!r}'


# ═══════════════════ 5. POLISH_AND_RENDER SELF-HEALING TOOL ═══════════════════
class TestPolishAndRenderTool:
    @pytest.fixture(autouse=True)
    def _temp_files_stay_in_tmp_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))

    def test_closed_loop_autofix_render_visual_qa_and_images(self, tmp_path, monkeypatch):
        rendered_specs: list[dict] = []

        def _fake_render(sp, out_dir, *, name='diagram', **_kw):
            rendered_specs.append(sp)
            out_p = pathlib.Path(out_dir)
            lp, dp = _write_clean_pair(out_p, name)
            return {
                'ok': True,
                'name': name,
                'dryRun': False,
                'elements': 4,
                'style': 'clean',
                'palette': 'ocean',
                'errors': [],
                'warnings': [],
                'svg': '<svg viewBox="0 0 120 80"/>',
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp)},
                'width': 120.0,
                'height': 80.0,
                'scale': 1.0,
            }

        monkeypatch.setattr(_vr, 'render_spec', _fake_render)
        srv = mcp_server.MCPServer()
        resp = _call_tool(srv, 'polish_and_render', {
            'spec': _overlapping_spec(),
            'out_dir': str(tmp_path),
            'name': 'polished_orders',
            'style': 'clean',
            'palette': 'ocean',
            'max_iters': 10,  # clamped cleanly to 5
        })
        assert resp['result']['isError'] is False
        content = resp['result']['content']
        # Default include_images=True -> text + Light PNG + Dark PNG
        assert len(content) == 3
        assert content[1]['type'] == 'image' and content[1]['mimeType'] == 'image/png'
        assert content[2]['type'] == 'image' and content[2]['mimeType'] == 'image/png'

        data = resp['result']['structuredContent']
        assert data['ok'] is True
        assert data['render_backend'] == 'direct'
        assert data['files']['lightPng'].endswith('polished_orders-light.png')
        assert data['autofix']['changed'] is True
        assert data['autofix']['iterations'] >= 1
        assert len(data['autofix']['warnings_after']) < len(data['autofix']['warnings_before'])
        assert len(data['autofix']['actions']) >= 1
        assert data['visual_qa']['ok'] is True
        assert data['visual_qa']['score'] >= 85
        assert data['visual_qa']['light_score'] >= 85
        assert data['visual_qa']['dark_score'] >= 85
        assert data['visual_qa']['issues'] == []
        assert isinstance(data['spec'], dict)
        # Ensure rendered spec IS the autofixed spec
        assert rendered_specs and rendered_specs[0] == data['spec']

    def test_polish_and_render_spec_path_confinement_and_security(self, tmp_path, monkeypatch):
        spec_file = tmp_path / 'my_arch.json'
        spec_file.write_text(json.dumps(_simple_spec()), encoding='utf-8')
        sym_spec = tmp_path / 'sym_arch.json'
        sym_spec.symlink_to(spec_file)
        bad_ext = tmp_path / 'notes.txt'
        bad_ext.write_text('{}', encoding='utf-8')
        ext_smuggle = tmp_path / 'smuggle.json'
        ext_smuggle.write_text(json.dumps({'extends': '/etc/passwd', 'elements': []}), encoding='utf-8')

        def _fake_render(sp, out_dir, *, name='diagram', **_kw):
            out_p = pathlib.Path(out_dir)
            lp, dp = _write_clean_pair(out_p, name)
            return {
                'ok': True, 'name': name, 'dryRun': False, 'elements': 3,
                'style': 'sketch', 'palette': 'default', 'errors': [], 'warnings': [],
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp)},
            }

        monkeypatch.setattr(_vr, 'render_spec', _fake_render)
        srv = mcp_server.MCPServer()

        # Valid spec_path uses file stem as default name and succeeds cleanly
        r_ok = _call_tool(srv, 'polish_and_render', {
            'spec_path': str(spec_file),
            'include_images': False,
        })
        assert r_ok['result']['isError'] is False
        assert r_ok['result']['structuredContent']['ok'] is True
        assert r_ok['result']['structuredContent']['name'] == 'my_arch'
        assert pathlib.Path(r_ok['result']['structuredContent']['files']['lightPng']).name == 'my_arch-light.png'
        assert len(r_ok['result']['content']) == 1

        # Reject symlinks, non-JSON, restricted paths, smuggled extends, and both/neither spec & spec_path
        for bad_args in (
            {},
            {'spec': _simple_spec(), 'spec_path': str(spec_file)},
            {'spec_path': str(sym_spec)},
            {'spec_path': str(bad_ext)},
            {'spec_path': '/etc/passwd'},
            {'spec_path': str(ext_smuggle)},
            {'spec_path': str(tmp_path / 'missing' / '..' / 'sym_arch.json')},
        ):
            r_bad = _call_tool(srv, 'polish_and_render', bad_args)
            assert r_bad['result']['isError'] is True, f'Expected error for {bad_args!r}'

        # Enforce VE_MCP_ALLOWED_OUT_ROOTS confinement on spec_path
        other_root = tmp_path / 'confined'
        other_root.mkdir()
        monkeypatch.setenv('VE_MCP_ALLOWED_OUT_ROOTS', str(other_root))
        r_esc = _call_tool(srv, 'polish_and_render', {'spec_path': str(spec_file)})
        assert r_esc['result']['isError'] is True

    def test_polish_and_render_compile_error_and_min_visual_score_gate(self, tmp_path, monkeypatch):
        render_called = False

        def _fake_render_clipped(sp, out_dir, *, name='diagram', **_kw):
            nonlocal render_called
            render_called = True
            out_p = pathlib.Path(out_dir)
            lp, dp = _write_clean_pair(out_p, name, clip_light=True)
            return {
                'ok': True, 'name': name, 'dryRun': False, 'elements': 3,
                'style': 'sketch', 'palette': 'default', 'errors': [], 'warnings': [],
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp)},
            }

        monkeypatch.setattr(_vr, 'render_spec', _fake_render_clipped)
        srv = mcp_server.MCPServer()

        # Uncompilable spec fails cleanly BEFORE rendering
        r_bad = _call_tool(srv, 'polish_and_render', {
            'spec': {'elements': [{'t': 'arrow', 'from': 'ghost_a', 'to': 'ghost_b'}]},
        })
        assert r_bad['result']['isError'] is True
        assert r_bad['result']['structuredContent']['ok'] is False
        assert render_called is False

        # Clipped PNG fails visual_qa & min_visual_score, still returns PNG images for inspection
        r_clip = _call_tool(srv, 'polish_and_render', {
            'spec': _simple_spec(),
            'min_visual_score': 95,
        })
        assert r_clip['result']['isError'] is False
        assert len(r_clip['result']['content']) == 3
        d_clip = r_clip['result']['structuredContent']
        assert d_clip['ok'] is False
        assert d_clip['visual_qa']['ok'] is False
        assert len(d_clip['visual_qa']['issues']) >= 1

    def test_polish_and_render_lang_labels_inline_and_sibling_file(self, tmp_path, monkeypatch):
        render_calls: list[dict] = []

        def _fake_render(sp, out_dir, *, name='diagram', **kw):
            render_calls.append({'spec': sp, 'name': name, **kw})
            out_p = pathlib.Path(out_dir)
            lp, dp = _write_clean_pair(out_p, name)
            return {
                'ok': True, 'name': name, 'dryRun': False, 'elements': 3,
                'style': 'sketch', 'palette': 'default', 'errors': [], 'warnings': [],
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp)},
            }

        monkeypatch.setattr(_vr, 'render_spec', _fake_render)
        srv = mcp_server.MCPServer()

        # 1. Inline spec + lang without labels -> upfront error before render
        r_no_lbl = _call_tool(srv, 'polish_and_render', {
            'spec': _simple_spec(),
            'lang': 'vi',
            'include_images': False,
        })
        assert r_no_lbl['result']['isError'] is True
        assert r_no_lbl['result']['structuredContent']['ok'] is False
        assert any('labels' in e for e in r_no_lbl['result']['structuredContent']['errors'])
        assert render_calls == []

        # 2. Inline spec + lang + labels dict -> forwards labels directly and succeeds
        inline_labels = {'Gateway': 'Cong', 'Postgres': 'CSDL', 'SQL': 'Truy van'}
        r_inline = _call_tool(srv, 'polish_and_render', {
            'spec': _simple_spec(),
            'lang': 'vi',
            'labels': inline_labels,
            'include_images': False,
        })
        assert r_inline['result']['isError'] is False
        assert r_inline['result']['structuredContent']['ok'] is True
        assert r_inline['result']['structuredContent']['render_backend'] == 'direct'
        assert len(render_calls) == 1
        assert render_calls[-1]['lang'] == 'vi'
        assert render_calls[-1]['labels'] == inline_labels

        # 3. spec_path + lang without sibling .labels.json -> upfront error naming missing file
        spec_file = tmp_path / 'svc_flow.json'
        spec_file.write_text(json.dumps(_simple_spec()), encoding='utf-8')
        r_missing_sib = _call_tool(srv, 'polish_and_render', {
            'spec_path': str(spec_file),
            'lang': 'vi',
            'include_images': False,
        })
        assert r_missing_sib['result']['isError'] is True
        assert r_missing_sib['result']['structuredContent']['ok'] is False
        assert any('svc_flow.vi.labels.json' in e for e in r_missing_sib['result']['structuredContent']['errors'])
        assert len(render_calls) == 1

        # 4. spec_path + lang with sibling <stem>.<lang>.labels.json -> loads safely and renders directly
        sib_labels = {'Gateway': 'Cong API', 'Postgres': 'Kho du lieu', 'SQL': 'SQL'}
        sib_file = tmp_path / 'svc_flow.vi.labels.json'
        sib_file.write_text(json.dumps(sib_labels), encoding='utf-8')
        r_sib = _call_tool(srv, 'polish_and_render', {
            'spec_path': str(spec_file),
            'lang': 'vi',
            'include_images': False,
        })
        assert r_sib['result']['isError'] is False
        assert r_sib['result']['structuredContent']['ok'] is True
        assert r_sib['result']['structuredContent']['render_backend'] == 'direct'
        assert len(render_calls) == 2
        assert render_calls[-1]['lang'] == 'vi'
        assert render_calls[-1]['labels'] == sib_labels

        # 5. Symlink sibling <stem>.<lang>.labels.json is rejected upfront
        outside_lbl = tmp_path / 'external_labels.json'
        outside_lbl.write_text(json.dumps(sib_labels), encoding='utf-8')
        sym_lbl = tmp_path / 'svc_flow.fr.labels.json'
        sym_lbl.symlink_to(outside_lbl)
        r_sym_lbl = _call_tool(srv, 'polish_and_render', {
            'spec_path': str(spec_file),
            'lang': 'fr',
            'include_images': False,
        })
        assert r_sym_lbl['result']['isError'] is True
        assert any('symlink' in e.lower() for e in r_sym_lbl['result']['structuredContent']['errors'])
        assert len(render_calls) == 2


# ═══════════════════ 6. MCP RESOURCES ═══════════════════
class TestMcpResources:
    def test_resources_list_templates_and_read_all_uris(self):
        srv = mcp_server.MCPServer()

        r_list = _rpc(srv, 'resources/list', req_id=1)
        uris = [r['uri'] for r in r_list['result']['resources']]
        assert uris == ['ve://templates', 've://strategies', 've://schema', 've://cheatsheet']

        r_rtpl = _rpc(srv, 'resources/templates/list', req_id=2)
        assert r_rtpl['result']['resourceTemplates'][0]['uriTemplate'] == 've://templates/{stem}'

        # ve://templates
        r_t = _rpc(srv, 'resources/read', {'uri': 've://templates'}, req_id=3)
        c_t = r_t['result']['contents'][0]
        assert c_t['uri'] == 've://templates' and c_t['mimeType'] == 'application/json'
        idx = json.loads(c_t['text'])
        assert idx['count'] >= 35 and len(idx['templates']) == idx['count']

        # ve://templates/{stem} (both without and with .json suffix)
        for uri in ('ve://templates/31-cloud-vpc-zones', 've://templates/31-cloud-vpc-zones.json'):
            r_one = _rpc(srv, 'resources/read', {'uri': uri}, req_id=4)
            c_one = r_one['result']['contents'][0]
            assert c_one['uri'] == uri and c_one['mimeType'] == 'application/json'
            parsed = json.loads(c_one['text'])
            assert isinstance(parsed, dict) and 'elements' in parsed

        # ve://strategies
        r_s = _rpc(srv, 'resources/read', {'uri': 've://strategies'}, req_id=5)
        c_s = r_s['result']['contents'][0]
        assert c_s['mimeType'] == 'text/markdown'
        assert 'process-flow' in c_s['text'] and 'architecture' in c_s['text']

        # ve://schema
        r_sc = _rpc(srv, 'resources/read', {'uri': 've://schema'}, req_id=6)
        c_sc = r_sc['result']['contents'][0]
        assert c_sc['mimeType'] == 'application/schema+json'
        schema_obj = json.loads(c_sc['text'])
        assert '$schema' in schema_obj and 'properties' in schema_obj

        # ve://cheatsheet
        r_ch = _rpc(srv, 'resources/read', {'uri': 've://cheatsheet'}, req_id=7)
        c_ch = r_ch['result']['contents'][0]
        assert c_ch['mimeType'] == 'text/markdown'
        assert 'Excalidraw' in c_ch['text']

    def test_resources_read_security_and_error_codes(self, tmp_path, monkeypatch):
        srv = mcp_server.MCPServer()

        # Invalid/traversal URIs -> -32602
        for bad_uri in (
            '',
            None,
            've://templates/../../etc/passwd',
            've://templates/..',
            've://templates/.hidden',
            've://templates/sub/file',
            've://templates/bad%2fslash',
            've://templates/a\x00b',
        ):
            resp = _rpc(srv, 'resources/read', {'uri': bad_uri}, req_id=10)
            assert 'error' in resp and resp['error']['code'] == -32602, f'uri={bad_uri!r}: {resp}'

        # Unknown / missing resources -> -32002
        for missing_uri in ('ve://unknown', 'file:///etc/passwd', 've://templates/99-does-not-exist'):
            resp = _rpc(srv, 'resources/read', {'uri': missing_uri}, req_id=11)
            assert 'error' in resp and resp['error']['code'] == -32002, f'uri={missing_uri!r}: {resp}'

        # Symlink inside examples/ is rejected by ve_fs_guard
        fake_root = tmp_path / 'repo'
        (fake_root / 'examples').mkdir(parents=True)
        outside = tmp_path / 'secret.json'
        outside.write_text('{"elements": []}', encoding='utf-8')
        (fake_root / 'examples' / 'evil.json').symlink_to(outside)
        monkeypatch.setattr(_vc, 'ROOT', fake_root)

        r_sym = _rpc(srv, 'resources/read', {'uri': 've://templates/evil'}, req_id=12)
        assert 'error' in r_sym and r_sym['error']['code'] == -32602


# ═══════════════════ 7. MCP PROMPTS ═══════════════════
class TestMcpPrompts:
    def test_prompts_list_and_get_all_three_curated_prompts(self):
        srv = mcp_server.MCPServer()

        r_list = _rpc(srv, 'prompts/list', req_id=1)
        prompts = r_list['result']['prompts']
        assert [p['name'] for p in prompts] == ['draw-figure', 'fresh-eyes-review', 'architecture-diff']

        # 1. draw-figure
        r_df = _rpc(srv, 'prompts/get', {
            'name': 'draw-figure',
            'arguments': {'topic': 'OAuth 2.0 PKCE Flow', 'style': 'clean', 'layout': 'dag-lr'},
        }, req_id=2)
        assert 'description' in r_df['result']
        msgs = r_df['result']['messages']
        assert len(msgs) == 1 and msgs[0]['role'] == 'user'
        txt = msgs[0]['content']['text']
        assert 'OAuth 2.0 PKCE Flow' in txt and 'clean' in txt and 'dag-lr' in txt and 'polish_and_render' in txt

        # 2. fresh-eyes-review
        r_fe = _rpc(srv, 'prompts/get', {
            'name': 'fresh-eyes-review',
            'arguments': {'topic': 'Checkout Saga', 'spec_path': 'docs/checkout.json'},
        }, req_id=3)
        fe_txt = r_fe['result']['messages'][0]['content']['text']
        assert 'Checkout Saga' in fe_txt and 'docs/checkout.json' in fe_txt and 'audit_visual' in fe_txt

        # 3. architecture-diff
        r_ad = _rpc(srv, 'prompts/get', {
            'name': 'architecture-diff',
            'arguments': {'base_ref': 'v1.0', 'head_ref': 'HEAD', 'source_path': 'docker-compose.yml'},
        }, req_id=4)
        ad_txt = r_ad['result']['messages'][0]['content']['text']
        assert 'v1.0' in ad_txt and 'HEAD' in ad_txt and 'docker-compose.yml' in ad_txt and 'diff_diagrams' in ad_txt

        # Optional arguments can be omitted
        r_fe_min = _rpc(srv, 'prompts/get', {'name': 'fresh-eyes-review'}, req_id=5)
        assert r_fe_min['result']['messages'][0]['role'] == 'user'
        r_ad_min = _rpc(srv, 'prompts/get', {'name': 'architecture-diff'}, req_id=6)
        assert r_ad_min['result']['messages'][0]['role'] == 'user'

    def test_prompts_get_validation_errors(self):
        srv = mcp_server.MCPServer()
        for params in (
            {'name': 'no-such-prompt'},
            {'name': 'draw-figure', 'arguments': {}},
            {'name': 'draw-figure', 'arguments': {'topic': '   '}},
            {'name': 'draw-figure', 'arguments': {'topic': 'X', 'style': 'bogus'}},
            {'name': 'draw-figure', 'arguments': 'not-a-dict'},
        ):
            resp = _rpc(srv, 'prompts/get', params, req_id=9)
            assert 'error' in resp and resp['error']['code'] == -32602, f'params={params!r}: {resp}'


# ═══════════════════ 8. LIVE E2E WARM DAEMON + POLISH_AND_RENDER ═══════════════════
@pytest.mark.slow
class TestLiveWarmDaemonAndPolishE2E:
    def test_live_warm_daemon_repeat_render_and_polish_e2e(self, tmp_path, monkeypatch):
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError:
            pytest.skip('Playwright not installed')

        sock_base = '/tmp' if pathlib.Path('/tmp').is_dir() else None
        with tempfile.TemporaryDirectory(prefix='vef1-', dir=sock_base) as sock_dir:
            os.chmod(sock_dir, 0o700)
            sock = pathlib.Path(sock_dir) / 'd.sock'
            monkeypatch.delenv('VE_MCP_NO_DAEMON', raising=False)
            monkeypatch.setenv('VE_MCP_DAEMON_SOCKET', str(sock))

            try:
                t0 = time.monotonic()
                r1, err1 = mcp_server._tool_render_diagram({
                    'spec': _simple_spec(),
                    'out_dir': str(tmp_path / 'r1'),
                    'name': 'warm1',
                    'include_images': True,
                })
                first_ms = (time.monotonic() - t0) * 1000.0
                if err1 or not r1.get('ok'):
                    errs = ' '.join(r1.get('errors') or [])
                    if any(k in errs for k in ('Playwright', 'No browser', 'could not start')):
                        pytest.skip(f'Chromium unavailable: {errs[:160]}')
                assert err1 is False and r1['ok'] is True, r1
                assert r1['render_backend'] == 'daemon'
                assert len(r1.get('_mcp_images') or []) == 2

                # Second consecutive render hits already-warm daemon
                t1 = time.monotonic()
                r2, err2 = mcp_server._tool_render_diagram({
                    'spec': _simple_spec(),
                    'out_dir': str(tmp_path / 'r2'),
                    'name': 'warm2',
                    'include_images': True,
                })
                second_ms = (time.monotonic() - t1) * 1000.0
                assert err2 is False and r2['ok'] is True, r2
                assert r2['render_backend'] == 'daemon'
                assert second_ms < first_ms
                assert second_ms < 1500.0, f'Expected fast warm render, got {second_ms:.1f}ms (first={first_ms:.1f}ms)'

                # Full self-healing polish_and_render over JSON-RPC hitting the warm daemon
                srv = mcp_server.MCPServer()
                r_pol = _call_tool(srv, 'polish_and_render', {
                    'spec': _overlapping_spec(),
                    'out_dir': str(tmp_path / 'polished'),
                    'name': 'e2e_polished',
                    'audit_visual': True,
                    'min_visual_score': 80,
                    'include_images': True,
                })
                assert r_pol['result']['isError'] is False
                content = r_pol['result']['content']
                assert len(content) == 3
                assert content[1]['type'] == 'image' and base64.b64decode(content[1]['data']).startswith(b'\x89PNG\r\n\x1a\n')
                assert content[2]['type'] == 'image' and base64.b64decode(content[2]['data']).startswith(b'\x89PNG\r\n\x1a\n')
                pdata = r_pol['result']['structuredContent']
                assert pdata['ok'] is True, pdata
                assert pdata['render_backend'] == 'daemon'
                assert pdata['autofix']['changed'] is True
                assert pdata['visual_qa']['ok'] is True and pdata['visual_qa']['score'] >= 80
            finally:
                VDAEMON.stop_daemon(socket_path=sock, timeout=5.0)
                VDAEMON.lock_path_for(sock).unlink(missing_ok=True)
