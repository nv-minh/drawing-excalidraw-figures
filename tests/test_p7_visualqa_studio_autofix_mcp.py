"""Phase P7 regression tests for Track T2:
  1. Visual QA (`ve_visual_qa.py`): HiDPI @1x/@2x/@3x card frame, corner_pad, contrast scaling,
     real Chromium E2E HiDPI audit, and `ve_fs_guard` symlink/TOCTOU hardening (`bug_13`, `sec_06`).
  2. PPTX exporter (`ve_pptx.py`): `ve_fs_guard` `<missing>/../link` output validation and
     `open_readonly_nofollow` PNG loading (`sec_05`).
  3. Auto-Fix (`ve_autofix.py`): conflicting route key pop on `bend` reroute, `dag-auto` width repair,
     confined `extends` error reporting, `'person'` removed from `_WH_SIZABLE_TYPES`, and
     whitespace-ID lint regexes (`bug_25`).
  4. Reverse Layout Sync (`ve_sync_layout.py`): expanded `_NO_WH_TYPES` composite macros,
     width-only auto-height macros (`entity`, `uml`, `code`, auto-height `card`), and atomic
     symlink-safe reads/writes (`bug_17`).
  5. Studio v3 (`ve_studio.py`): composite resize parity, Quick Inspector diff-only w/h & double-POST
     race guard, failed-render rollback, dynamic template count, strict SVG-namespace allowlist
     sanitizer, request timeout, SSE subscriber cap, HTTP concurrency semaphore, security headers,
     atomic save, and symlink-safe `extends` chain.
  6. MCP Server (`mcp_server.py`): `autofix_spec` `compile_error` propagation (`bug_15`),
     `ve_fs_guard` symlink validation (`sec_07`), and `ve_cli.__version__` sync.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import pathlib
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT / 'scripts'), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mcp_server  # noqa: E402
import ve_autofix as VAF  # noqa: E402
import ve_cli  # noqa: E402
import ve_pptx as VPPTX  # noqa: E402
import ve_studio as VSTUDIO  # noqa: E402
import ve_sync_layout as VSYNC  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402


# ───────────────────────── Helpers ─────────────────────────
def _make_minimal_png(width: int = 24, height: int = 16, rgb: tuple[int, int, int] = (30, 90, 232)) -> bytes:
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    raw = (b'\x00' + bytes(rgb) * width) * height
    idat = zlib.compress(raw, level=1)

    def _chunk(ct: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ct + payload) & 0xFFFFFFFF
        return struct.pack('>I', len(payload)) + ct + payload + struct.pack('>I', crc)

    return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', ihdr) + _chunk(b'IDAT', idat) + _chunk(b'IEND', b'')


def _make_hidpi_framed_card(
    scale: int,
    *,
    paper: tuple[int, int, int] = (237, 240, 244),
    border: tuple[int, int, int] = (201, 212, 227),
    outer_bg: tuple[int, int, int] = (232, 237, 244),
    ink: tuple[int, int, int] = (17, 26, 43),
    clip_right: bool = False,
) -> bytes:
    """Build a synthetic rounded card PNG mimicking Chromium Playwright `#fig` at `scale` (1x/2x/3x)."""
    w = 360 * scale
    h = 220 * scale
    rgba = bytearray(bytes((*paper, 255)) * (w * h))

    def _fill(x0: int, y0: int, x1: int, y1: int, col: tuple[int, int, int]) -> None:
        c = bytes((*col, 255))
        for y in range(max(0, y0), min(h, y1 + 1)):
            row = y * w * 4
            for x in range(max(0, x0), min(w, x1 + 1)):
                rgba[row + x * 4:row + x * 4 + 4] = c

    # Border of thickness `scale` on all 4 edges
    _fill(0, 0, w - 1, scale - 1, border)
    _fill(0, h - scale, w - 1, h - 1, border)
    _fill(0, 0, scale - 1, h - 1, border)
    _fill(w - scale, 0, w - 1, h - 1, border)

    # Anti-aliased rounded corners of radius ~11 * scale
    rad = 11 * scale
    aa_col = tuple((outer_bg[c] + border[c]) // 2 for c in range(3))
    for dy in range(rad):
        span = rad - dy
        for dx in range(span):
            col = aa_col if dx == span - 1 else outer_bg
            for px, py in (
                (dx, dy),
                (w - 1 - dx, dy),
                (dx, h - 1 - dy),
                (w - 1 - dx, h - 1 - dy),
            ):
                i = (py * w + px) * 4
                rgba[i:i + 4] = bytes((*col, 255))

    # Diagram frame + crisp scaled glyph strokes in the middle of the card
    st = 2 * scale
    _fill(40 * scale, 36 * scale, 320 * scale, 36 * scale + st - 1, ink)
    _fill(40 * scale, 184 * scale - st + 1, 320 * scale, 184 * scale, ink)
    _fill(40 * scale, 36 * scale, 40 * scale + st - 1, 184 * scale, ink)
    _fill(320 * scale - st + 1, 36 * scale, 320 * scale, 184 * scale, ink)
    for k in range(10):
        ox = (70 + k * 20) * scale
        oy = 96 * scale
        _fill(ox, oy, ox + st - 1, oy + 14 * scale, ink)
        _fill(ox + 9 * scale, oy, ox + 9 * scale + st - 1, oy + 14 * scale, ink)
        _fill(ox, oy + 6 * scale, ox + 9 * scale + st - 1, oy + 6 * scale + st - 1, ink)

    if clip_right:
        _fill(w - scale - 2, 70 * scale, w - scale - 1, 140 * scale, (214, 41, 75))

    return VVQA.encode_png(w, h, rgba)


def _http_req(
    url: str,
    *,
    method: str = 'GET',
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode('utf-8')
        hdrs.setdefault('Content-Type', 'application/json')
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()


# ═══════════════════ 1. VISUAL QA HiDPI & SYMLINK GUARD ═══════════════════

class TestVisualQaHidpiAndGuards:
    @pytest.mark.parametrize('scale', [1, 2, 3])
    def test_synthetic_hidpi_framed_card_border_corner_and_clipping(self, scale):
        clean_png = _make_hidpi_framed_card(scale)
        res = VVQA.audit_png(clean_png)
        assert res.framed is True
        assert res.clipped_edges == []
        assert res.ok is True
        assert res.score >= 95
        assert res.median_contrast >= 10.0

        # Real inner-edge clipping at @1x/@2x/@3x is still caught accurately
        clipped_png = _make_hidpi_framed_card(scale, clip_right=True)
        res_clip = VVQA.audit_png(clipped_png)
        assert res_clip.framed is True
        assert res_clip.clipped_edges == ['right']
        assert res_clip.ok is False

    @pytest.mark.slow
    def test_real_chromium_e2e_hidpi_scale1_scale2_scale3(self, tmp_path):
        """Real Chromium renders of `examples/01-request-flow.json` at 1x, 2x, 3x all pass >= 95/100."""
        spec = ROOT / 'examples' / '01-request-flow.json'
        for sc in (1, 2, 3):
            out_d = tmp_path / f'scale_{sc}'
            out_d.mkdir()
            proc = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'scripts' / 've.py'), str(spec), '-o', str(out_d), '--scale', str(sc)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0 and (
                'Playwright is not installed' in proc.stderr
                or 'No browser' in proc.stderr
                or 'could not start' in proc.stderr
            ):
                pytest.skip(f'Chromium unavailable: {proc.stderr.strip()[:160]}')
            assert proc.returncode == 0, f'scale {sc} render failed:\n{proc.stderr}'

            lp = out_d / '01-request-flow-light.png'
            dp = out_d / '01-request-flow-dark.png'
            qa = VVQA.audit_diagram_pair(lp, dp)
            assert qa['ok'] is True, f'scale {sc} failed visual QA: {qa["issues"]}'
            assert qa['score'] >= 95, f'scale {sc} score={qa["score"]} < 95 (warnings={qa["warnings"]})'
            assert qa['light']['framed'] is True
            assert qa['dark']['framed'] is True
            assert qa['light']['clipped_edges'] == []
            assert qa['dark']['clipped_edges'] == []

    def test_sec06_missing_dotdot_symlink_bypass_and_nofollow_reads(self, tmp_path):
        outside = tmp_path / 'outside'
        outside.mkdir()
        link = tmp_path / 'link'
        link.symlink_to(outside)

        bypass_out = tmp_path / 'missing' / '..' / 'link' / 'diff.png'
        with pytest.raises(ValueError, match='symlink'):
            VVQA._validate_out_png_path_no_symlinks(bypass_out)

        png_bytes = _make_minimal_png()
        p_a = tmp_path / 'a.png'
        p_a.write_bytes(png_bytes)
        with pytest.raises(ValueError, match='symlink'):
            VVQA.visual_diff_png(p_a, p_a, out_diff_path=bypass_out)
        assert not (outside / 'diff.png').exists()

        # Input PNG via `<missing>/../link/real.png` is also rejected
        (outside / 'real.png').write_bytes(png_bytes)
        bypass_in = tmp_path / 'missing' / '..' / 'link' / 'real.png'
        with pytest.raises(ValueError, match='symlink'):
            VVQA.decode_png(bypass_in)


# ═══════════════════ 2. PPTX SYMLINK & NOFOLLOW HARDENING ═══════════════════

class TestPptxHardeningP7:
    def test_sec05_missing_dotdot_symlink_bypass_and_nofollow_png_read(self, tmp_path):
        outside = tmp_path / 'outside'
        outside.mkdir()
        link = tmp_path / 'link'
        link.symlink_to(outside)

        png_bytes = _make_minimal_png()
        valid_img = tmp_path / 'slide1.png'
        valid_img.write_bytes(png_bytes)

        bypass_pptx = tmp_path / 'missing' / '..' / 'link' / 'deck.pptx'
        with pytest.raises(ValueError, match='symlink'):
            VPPTX._validate_out_path_no_symlinks(bypass_pptx)
        with pytest.raises(ValueError, match='symlink'):
            VPPTX.export_steps_pptx([VPPTX.SlideInput(title='S1', image_path=valid_img)], bypass_pptx)
        assert not (outside / 'deck.pptx').exists()

        # Input PNG traversing symlink via `<missing>/../link/in.png` is rejected via ve_fs_guard
        (outside / 'in.png').write_bytes(png_bytes)
        bypass_img = tmp_path / 'missing' / '..' / 'link' / 'in.png'
        with pytest.raises(ValueError, match='symlink'):
            VPPTX.build_pptx_bytes([VPPTX.SlideInput(title='S1', image_path=bypass_img)])

        # Normal regular path succeeds cleanly via atomic write
        ok_out = tmp_path / 'ok' / 'deck.pptx'
        written = VPPTX.export_steps_pptx([VPPTX.SlideInput(title='S1', image_path=valid_img)], ok_out)
        assert written.is_file() and written.stat().st_size > 100


# ═══════════════════ 3. AUTO-FIX BUGS (BUG_25, EXTENDS, PERSON, WHITESPACE IDS) ═══════════════════

class TestAutofixP7:
    def test_bug25_bend_reroute_pops_conflicting_route_key(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 60, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 180, 'y': 0, 'w': 100, 'h': 60, 'text': 'B'},
                {'t': 'box', 'id': 'c', 'x': 360, 'y': 0, 'w': 100, 'h': 60, 'text': 'C'},
                {'t': 'arrow', 'from': 'a', 'to': 'c', 'route': 'hvh'},
            ],
        }
        res = VAF.autofix_spec(spec)
        ar = next(e for e in res.spec['elements'] if e.get('t') == 'arrow')
        assert 'bend' in ar
        assert 'route' not in ar
        assert not any('crosses shape' in w.lower() for w in res.warnings_after)

    def test_bug25_dag_auto_oversized_width_handled_without_manual_coords(self):
        els = []
        for r in range(6):
            for c in range(4):
                els.append({'t': 'box', 'id': f'n_{r}_{c}', 'w': 160, 'h': 50, 'size': 12, 'text': f'Svc {r}-{c}'})
        for r in range(5):
            for c in range(4):
                els.append({'t': 'arrow', 'from': f'n_{r}_{c}', 'to': f'n_{r + 1}_{c}'})
        for c in range(3):
            els.append({'t': 'arrow', 'from': f'n_0_{c}', 'to': f'n_1_{c + 1}'})
        sp = {'layout': 'dag-auto', 'layoutGap': 160, 'layoutRankGap': 100, 'elements': els}
        ev0 = VAF._evaluate_spec(sp)
        fixed_sp, ev1, acts = VAF._fix_oversized_width(sp, ev0, 1, aggressive=False, ctx=None, base_dir=None)
        assert acts
        assert ev1.scale_metrics is not None and ev0.scale_metrics is not None
        assert ev1.scale_metrics.diagram_w < ev0.scale_metrics.diagram_w
        # Must NEVER fall through into writing manual x/y coordinates onto DAG nodes
        assert all('x' not in e and 'y' not in e for e in fixed_sp['elements'] if e.get('t') == 'box')

    def test_missing_and_escaped_extends_return_compile_error(self, tmp_path):
        sandbox = tmp_path / 'sandbox'
        sandbox.mkdir()
        outside = tmp_path / 'outside'
        outside.mkdir()
        (outside / 'secret.json').write_text(
            json.dumps({'elements': [{'t': 'box', 'id': 's', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'S'}]}),
            encoding='utf-8',
        )
        sym = sandbox / 'sym.json'
        sym.symlink_to(outside / 'secret.json')

        # 1. Missing extends
        r_miss = VAF.autofix_spec({'extends': 'nope.json', 'elements': []}, base_dir=sandbox)
        assert r_miss.compile_error is not None and 'not found' in r_miss.compile_error.lower()

        # 2. Escaping extends (`../outside/secret.json`)
        r_esc = VAF.autofix_spec({'extends': '../outside/secret.json', 'elements': []}, base_dir=sandbox)
        assert r_esc.compile_error is not None

        # 3. Symlink extends
        r_sym = VAF.autofix_spec({'extends': 'sym.json', 'elements': []}, base_dir=sandbox)
        assert r_sym.compile_error is not None and 'symlink' in r_sym.compile_error.lower()

        # 4. Extends with base_dir=None
        r_nobase = VAF.autofix_spec({'extends': 'base.json', 'elements': []}, base_dir=None)
        assert r_nobase.compile_error is not None

    def test_person_removed_from_wh_sizable_and_whitespace_ids_matched(self):
        assert 'person' not in VAF._WH_SIZABLE_TYPES

        m_short = VAF._RE_ARROW_TOO_SHORT.match('arrow api gateway → user db is only 22 long for 1 head(s)')
        assert m_short is not None and m_short.groups()[:2] == ('api gateway', 'user db')

        m_slide = VAF._RE_ROUTE_SLIDE.match("arrow api gateway → user db uses route='hv' (slides): use 'hvh'")
        assert m_slide is not None and m_slide.groups() == ('api gateway', 'user db', 'hv', 'hvh')

        m_cross = VAF._RE_ARROW_CROSS_SHAPE.match(
            "arrow api gateway → user db crosses shape 'middle cache': \"bend\": -70 clears it"
        )
        assert m_cross is not None and m_cross.groups() == ('api gateway', 'user db', 'middle cache', '"bend": -70')

        # End-to-end autofix with space-containing IDs clears shape crossing
        sp_ws = {
            'elements': [
                {'t': 'box', 'id': 'api gateway', 'x': 0, 'y': 0, 'w': 120, 'h': 60, 'text': 'API'},
                {'t': 'box', 'id': 'middle cache', 'x': 190, 'y': 0, 'w': 120, 'h': 60, 'text': 'Cache'},
                {'t': 'box', 'id': 'user db', 'x': 380, 'y': 0, 'w': 120, 'h': 60, 'text': 'DB'},
                {'t': 'arrow', 'from': 'api gateway', 'to': 'user db', 'route': 'hvh'},
            ],
        }
        r_ws = VAF.autofix_spec(sp_ws)
        ar_ws = next(e for e in r_ws.spec['elements'] if e.get('t') == 'arrow')
        assert 'bend' in ar_ws and 'route' not in ar_ws
        assert not any('crosses shape' in w.lower() for w in r_ws.warnings_after)


# ═══════════════════ 4. REVERSE LAYOUT SYNC (BUG_17 & ATOMIC/SYMLINK IO) ═══════════════════

class TestSyncLayoutP7:
    @pytest.mark.parametrize('macro_type', [
        'table', 'cells', 'grid', 'sequence', 'swimlane', 'legend',
        'tree', 'mindmap', 'steps', 'flow', 'lanes', 'timeline',
        'gantt', 'bar', 'plot',
    ])
    def test_bug17_composite_non_wh_macros_disable_size_updates(self, macro_type):
        assert VSYNC._supports_size_update({'t': macro_type}) == (False, False)

    @pytest.mark.parametrize('macro_type', ['entity', 'uml', 'code'])
    def test_bug17_auto_height_macros_are_width_only(self, macro_type):
        assert VSYNC._supports_size_update({'t': macro_type}) == (True, False)

    def test_card_auto_height_vs_explicit_height(self):
        assert VSYNC._supports_size_update({'t': 'card', 'text': 'Note'}) == (True, False)
        assert VSYNC._supports_size_update({'t': 'card', 'text': 'Note', 'h': 140}) == (True, True)

    def test_sync_layout_files_rejects_symlinks_and_writes_atomically(self, tmp_path):
        outside = tmp_path / 'outside'
        outside.mkdir()
        link = tmp_path / 'link'
        link.symlink_to(outside)

        spec = {'elements': [{'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'A'}]}
        exca = {'elements': [{'id': 'a', 'type': 'rectangle', 'x': 80, 'y': 60, 'width': 120, 'height': 50, 'customData': {'veId': 'a', 'veRole': 'primary'}}]}
        sp_p = tmp_path / 'spec.json'
        ex_p = tmp_path / 'spec.excalidraw'
        sp_p.write_text(json.dumps(spec), encoding='utf-8')
        ex_p.write_text(json.dumps(exca), encoding='utf-8')

        # Reject symlink output via `<missing>/../link/out.json`
        with pytest.raises(ValueError, match='symlink'):
            VSYNC.sync_layout_files(sp_p, ex_p, output=tmp_path / 'missing' / '..' / 'link' / 'out.json')

        # Reject symlink input spec
        sym_sp = tmp_path / 'sym_spec.json'
        sym_sp.symlink_to(sp_p)
        with pytest.raises(ValueError, match='symlink'):
            VSYNC.sync_layout_files(sym_sp, ex_p, dry_run=True)

        # Valid write succeeds atomically
        out_p = tmp_path / 'out.json'
        res = VSYNC.sync_layout_files(sp_p, ex_p, output=out_p)
        assert res.changed is True
        saved = json.loads(out_p.read_text(encoding='utf-8'))
        assert saved['elements'][0]['x'] == 80


# ═══════════════════ 5. STUDIO V3 (PARITY, INSPECTOR, SANITIZER, HTTP/SSE SECURITY) ═══════════════════

class TestStudioV3P7:
    def test_composite_resize_parity_in_node_map_and_patch(self):
        spec = {
            'elements': [
                {'t': 'table', 'id': 'tbl', 'x': 0, 'y': 0, 'cols': [90, 90], 'head': ['A', 'B'], 'rows': [['1', '2']]},
                {'t': 'sequence', 'id': 'seq', 'x': 220, 'y': 0, 'actors': [{'id': 'u', 'label': 'User'}, {'id': 's', 'label': 'Svc'}], 'messages': [{'from': 'u', 'to': 's', 'text': 'hi'}]},
                {'t': 'entity', 'id': 'ent', 'x': 560, 'y': 0, 'w': 160, 'name': 'User', 'fields': ['id: int']},
                {'t': 'uml', 'id': 'cls', 'x': 760, 'y': 0, 'w': 160, 'name': 'Order', 'attrs': ['id: int'], 'methods': ['save()']},
                {'t': 'code', 'id': 'cd', 'x': 960, 'y': 0, 'w': 180, 'title': 'app.py', 'text': 'x = 1'},
                {'t': 'card', 'id': 'crd', 'x': 1180, 'y': 0, 'title': 'Note', 'text': 'Body'},
            ],
        }
        nmap = VSTUDIO.build_node_map(spec)
        for cid in ('tbl', 'seq'):
            assert nmap[cid]['resizable'] is False
            assert nmap[cid]['resizableW'] is False
            assert nmap[cid]['resizableH'] is False
        for cid in ('ent', 'cls', 'cd', 'crd'):
            assert nmap[cid]['resizable'] is True
            assert nmap[cid]['resizableW'] is True
            assert nmap[cid]['resizableH'] is False

        # Patching w/h on table/sequence is rejected; patching w+h on entity updates only w (not h)
        with pytest.raises(ValueError, match='does not support explicit w/h'):
            VSTUDIO.apply_item_patch(spec, 'tbl', {'w': 300})
        with pytest.raises(ValueError, match='does not support explicit w/h'):
            VSTUDIO.apply_item_patch(spec, 'seq', {'h': 200})
        updated, fields = VSTUDIO.apply_item_patch(spec, 'ent', {'w': 220, 'h': 300})
        ent_el = next(e for e in updated['elements'] if e.get('id') == 'ent')
        assert ent_el['w'] == 220
        assert 'h' not in ent_el
        assert fields == ['w']

    def test_dynamic_template_count_and_js_invariants(self, monkeypatch, tmp_path):
        fake_map = {f'demo-{i}': tmp_path / f'demo-{i}.json' for i in range(42)}
        monkeypatch.setattr(VSTUDIO, '_examples_template_map', lambda: fake_map)
        html = VSTUDIO.render_studio_html('DynCount')
        assert 'Templates (42)' in html
        assert '42 templates' in html
        assert 'Templates (35)' not in html
        assert '__TOTAL_TEMPLATES__' not in html

        scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', html, re.S)
        assert len(scripts) == 1
        js = scripts[0]

        # Strict SVG allowlist + CSS sanitizer + inspector diff-only w/h + race guard + rollback
        assert 'ALLOWED_SVG_TAGS' in js
        assert 'UNSAFE_SVG_TAGS' not in js
        assert 'sanitizeCssText' in js
        assert 'wVal !== origW' in js and 'hVal !== origH' in js
        assert 'updateInFlight' in js and 'applyPointerPending' in js
        assert js.count('specObj = prevObj;') >= 3  # btn-apply-spec, insertPreset, loadTemplateIntoCanvas

        # JS syntax valid under node --check
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
            f.write(js)
            p = pathlib.Path(f.name)
        try:
            r = subprocess.run(['node', '--check', str(p)], capture_output=True, text=True)
            assert r.returncode == 0, f'Studio JS syntax error: {r.stderr}'
        finally:
            p.unlink(missing_ok=True)

    def test_studio_client_svg_sanitizer_runtime_in_chromium(self):
        """Execute Studio's `parseSafeSvg` inside real Chromium (when available) against XSS & XHTML breakout payloads."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            pytest.skip('Playwright not installed')

        html = VSTUDIO.render_studio_html('SanitizerTest')
        scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', html, re.S)
        js = scripts[0]
        # Extract from SVG_NS through parseSafeSvg
        m_start = js.index("const SVG_NS = 'http://www.w3.org/2000/svg';")
        m_end = js.index('function prefixSvgIds(')
        san_js = js[m_start:m_end]

        evil_embedded_svg = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>').decode()
        good_png = base64.b64encode(_make_minimal_png(2, 2)).decode()
        dirty_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xhtml="http://www.w3.org/1999/xhtml">'
            '<style>@import url(https://evil.test/x.css); rect { fill: var(--ink); }</style>'
            '<xhtml:meta http-equiv="refresh" content="0;url=https://evil.test"/>'
            '<xhtml:button onclick="alert(1)">Click</xhtml:button>'
            '<script>window.__xss=1</script>'
            '<foreignObject><div>hi</div></foreignObject>'
            '<a href="data:image/svg+xml;base64,' + evil_embedded_svg + '"><rect width="10" height="10"/></a>'
            '<image href="data:image/svg+xml;base64,' + evil_embedded_svg + '" width="10" height="10"/>'
            '<image id="okimg" href="data:image/png;base64,' + good_png + '" width="10" height="10"/>'
            '<rect id="r1" style="background:url(https://evil.test/p.png); fill:url(#m1)" width="20" height="20"/>'
            '</svg>'
        )

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as exc:
                pytest.skip(f'Chromium launch failed: {exc}')
            try:
                page = browser.new_page()
                out = page.evaluate(
                    """([code, dirty]) => {
                        const fn = new Function(code + '; return parseSafeSvg;');
                        const parseSafeSvg = fn();
                        const el = parseSafeSvg(dirty);
                        if (!el) return null;
                        return new XMLSerializer().serializeToString(el);
                    }""",
                    [san_js, dirty_svg],
                )
            finally:
                browser.close()

        assert out is not None
        low = out.lower()
        assert '<script' not in low
        assert '<foreignobject' not in low
        assert 'meta' not in low
        assert 'button' not in low
        assert '@import' not in low
        assert 'evil.test' not in low
        assert 'data:image/svg+xml' not in low
        assert 'data:image/png;base64,' in low
        assert 'url(#m1)' in out
        assert 'var(--ink)' in out

    def test_studio_security_headers_timeout_sse_cap_concurrency_atomic_save_and_symlink_extends(self, tmp_path):
        spec_p = tmp_path / 'live.json'
        spec_p.write_text(
            json.dumps({'elements': [{'t': 'box', 'id': 'a', 'x': 10, 'y': 10, 'w': 100, 'h': 50, 'text': 'A'}]}),
            encoding='utf-8',
        )
        # Symlink inside base_dir for extends test
        real_base = tmp_path / 'base.json'
        real_base.write_text(json.dumps({'elements': []}), encoding='utf-8')
        sym_base = tmp_path / 'sym_base.json'
        sym_base.symlink_to(real_base)

        with pytest.raises(ValueError, match='symlink'):
            VSTUDIO._validate_http_extends_chain({'extends': 'sym_base.json'}, tmp_path)

        with VSTUDIO.StudioServer(
            spec_p,
            host='127.0.0.1',
            port=0,
            dry_run=True,
            watch=False,
            max_sse_subscribers=2,
            max_concurrent_requests=4,
        ) as srv:
            base = srv.url.rstrip('/')

            # 1. Security headers on HTML and JSON endpoints
            st_html, hdr_html, _ = _http_req(f'{base}/')
            assert st_html == 200
            assert hdr_html.get('x-content-type-options') == 'nosniff'
            assert hdr_html.get('x-frame-options') == 'DENY'
            assert hdr_html.get('referrer-policy') == 'no-referrer'
            csp = hdr_html.get('content-security-policy', '')
            assert "frame-ancestors 'none'" in csp and "connect-src 'self'" in csp

            # 2. Request timeout configured on handler
            assert VSTUDIO._StudioHandler.request_timeout == 30.0

            # 3. SSE subscriber cap returns 503 when exceeded
            sse_conns: list[http.client.HTTPConnection] = []
            try:
                for _ in range(2):
                    conn = http.client.HTTPConnection(srv.host, srv.port, timeout=3)
                    conn.request('GET', '/events', headers={'Host': f'{srv.host}:{srv.port}'})
                    resp = conn.getresponse()
                    assert resp.status == 200
                    # Read initial SSE event chunk so subscription is registered
                    resp.fp.readline()
                    sse_conns.append(conn)

                st_sse3, _, body_sse3 = _http_req(f'{base}/events')
                assert st_sse3 == 503
                assert 'SSE' in body_sse3.decode('utf-8')
            finally:
                for c in sse_conns:
                    c.close()

            # Wait briefly for SSE sockets to release semaphore slots
            deadline = time.monotonic() + 2.0
            while len(srv.controller._subscribers) > 0 and time.monotonic() < deadline:
                time.sleep(0.05)

            # 4. Bounded HTTP concurrency semaphore returns 503 when exhausted
            acquired = 0
            while srv.httpd._req_sem.acquire(blocking=False):
                acquired += 1
            try:
                st_busy, hdr_busy, _ = _http_req(f'{base}/api/state')
                assert st_busy == 503
                assert hdr_busy.get('x-content-type-options') == 'nosniff'
            finally:
                for _ in range(acquired):
                    srv.httpd._req_sem.release()

            # 5. HTTP /api/render rejects symlink extends with 400
            st_ext, _, body_ext = _http_req(
                f'{base}/api/render',
                method='POST',
                body={'spec': {'extends': 'sym_base.json', 'elements': []}},
            )
            assert st_ext == 400
            assert 'symlink' in body_ext.decode('utf-8').lower()

            # 6. save_spec refuses to overwrite if spec_path was swapped to a symlink
            victim = tmp_path / 'victim.json'
            victim.write_text('KEEP_ME', encoding='utf-8')
            spec_p.unlink()
            spec_p.symlink_to(victim)
            st_sv, _, _ = _http_req(
                f'{base}/api/save',
                method='POST',
                body={'spec': {'elements': [{'t': 'box', 'id': 'z', 'x': 0, 'y': 0, 'w': 80, 'h': 40, 'text': 'Z'}]}},
            )
            assert st_sv == 400
            assert victim.read_text(encoding='utf-8') == 'KEEP_ME'


# ═══════════════════ 6. MCP SERVER (BUG_15, SEC_07, VERSION SYNC) ═══════════════════

class TestMcpServerP7:
    def test_bug15_autofix_spec_propagates_compile_error(self):
        bad_spec = {'elements': [{'t': 'arrow', 'from': 'missing_a', 'to': 'missing_b'}]}
        res, is_err = mcp_server._tool_autofix_spec({'spec': bad_spec})
        assert is_err is True
        assert res['ok'] is False
        assert res['errors'] and any('missing_a' in e for e in res['errors'])
        assert res['actions'] == []
        assert res['changed'] is False

        # Also verify over full MCPServer JSON-RPC dispatch
        srv = mcp_server.MCPServer()
        rpc = srv.handle_message({
            'jsonrpc': '2.0',
            'id': 42,
            'method': 'tools/call',
            'params': {'name': 'autofix_spec', 'arguments': {'spec': bad_spec}},
        })
        assert rpc['result']['isError'] is True
        assert rpc['result']['structuredContent']['ok'] is False

    def test_sec07_mcp_validators_block_missing_dotdot_symlink_bypass(self, tmp_path, monkeypatch):
        outside = tmp_path / 'outside'
        outside.mkdir()
        (outside / 'x.png').write_bytes(_make_minimal_png())
        link = tmp_path / 'link'
        link.symlink_to(outside)

        monkeypatch.setenv('VE_MCP_ALLOWED_OUT_ROOTS', str(tmp_path.resolve()))
        monkeypatch.setenv('VE_MCP_ALLOWED_SCAN_ROOTS', str(tmp_path.resolve()))

        with pytest.raises(ValueError, match='symlink'):
            mcp_server._validate_mcp_out_dir(str(tmp_path / 'missing' / '..' / 'link' / 'sub'))
        with pytest.raises(ValueError, match='symlink'):
            mcp_server._validate_mcp_scan_dir(str(tmp_path / 'missing' / '..' / 'link'))
        with pytest.raises(ValueError, match='symlink'):
            mcp_server._validate_mcp_png_path(str(tmp_path / 'missing' / '..' / 'link' / 'x.png'))

    def test_server_version_synced_with_ve_cli(self):
        assert mcp_server.SERVER_VERSION == ve_cli.__version__
        srv = mcp_server.MCPServer()
        r_init = srv.handle_message({
            'jsonrpc': '2.0',
            'id': 1,
            'method': 'initialize',
            'params': {'protocolVersion': '2024-11-05', 'clientInfo': {'name': 'pytest', 'version': '1.0'}},
        })
        assert r_init['result']['serverInfo']['version'] == ve_cli.__version__
