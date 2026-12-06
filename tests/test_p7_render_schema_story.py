"""Phase P7 Track C2 comprehensive tests: Render Pipeline, Browser Route Isolation, Schema Parity & Storytelling.

Covers:
  1. `ve_render._phuc_vu` Chromium SSRF & ROOT file isolation (`sec_01`), plus live Chromium fetch verification
  2. `ve_schema.validate_spec` `t:"image"` `dataURL` & `t:"raw"` `link` validation (`sec_02`, `sec_08`)
  3. `ve_render.trang` HTML XSS sanitization, CSP injection, safe `lang`, and XML attribute-only ID prefixing (`sec_08`)
  4. `ve_render.render_spec` `root_dir` confinement on `palette` and `source` (spec + kwarg + symlinks) (`sec_10`)
  5. Standalone SVG light override under Dark OS (`bug_06`) in both `embed_standalone_tokens` and `palette_css`,
     plus live Chromium `prefers-color-scheme: dark` E2E verification
  6. `--animate steps` full-opacity static PNG rendering (`bug_14`) via real Chromium E2E
  7. Daemon batch fallbacks, single-spec `--page --title/--caption` forwarding/fallback, skipped redundant local `dung()`,
     `kiem_tra` sandbox diagnostics, `--col >= 100`, `render_spec` schema-before-ctx, `--watch` empty strings,
     JS deduplication / `_ic_` IDs / `endArrowhead: null` / `under: True` / `keepText` Nunito, and `code_bg_rects` guards
  8. Schema parity: `padding: [px, py]`, `padTop/Bottom/Left/Right`, `pair.labelStyle`/`reqHead`/`resHead`,
     `steps[*].notes`, `note` required coords, `iconStyle: "vector"` & top-level `"none"`, list-valued `centerX`/`centerY`,
     unified `layoutGap`/`layoutRankGap >= 0`, `table` header column count, `m_bar` sub-IDs, and zero schema drift
  9. `ve_story`: `_freeze_layout_once` single DAG pass (`bug_07`), `bubble`/`brace` dangling pruning (`bug_21`),
     strict SVG-namespace allowlist + CSP (`sec_09`), `name`/`out_dir` symlink validation, non-standalone deck SVGs
     when `standalone=True`, programmatic `lang` translation, and step `notes` propagation into `ve_pptx`
"""
from __future__ import annotations

import base64
import copy
import json
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT / 'scripts'), str(ROOT / 'engine')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_autolayout as VAUTO  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_daemon as VDAEMON  # noqa: E402
import ve_pptx as VPPTX  # noqa: E402
import ve_render as VR  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_story as VSTORY  # noqa: E402
import ve_svg_sanitize as SVGSAN  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402

EXAMPLES = ROOT / 'examples'


# ═══════════════════════ 1. Chromium Route Isolation (sec_01) ═══════════════════════
class TestBrowserRouteIsolation:
    def test_phuc_vu_blocks_ssrf_and_non_allowlisted_root_files_and_symlinks(self, tmp_path):
        routes: list[tuple[str, object]] = []

        class _FakeRoute:
            def __init__(self, url: str):
                self.request = type('Req', (), {'url': url})()
                self.fulfilled: dict | None = None
                self.aborted_reason: str | None = None
                self.continued: bool = False

            def fulfill(self, **kw):
                self.fulfilled = kw

            def abort(self, reason='failed'):
                self.aborted_reason = reason

            def continue_(self):
                self.continued = True

        class _FakePage:
            def route(self, pat, fn):
                routes.append((pat, fn))

        ext_bdir = tmp_path / 'bundles'
        ext_bdir.mkdir()
        (ext_bdir / 've.bundle.js').write_bytes(b'// ok slim\n')
        outside_secret = tmp_path / 'secret.js'
        outside_secret.write_bytes(b'// secret\n')
        (ext_bdir / 'exca.bundle.js').symlink_to(outside_secret)

        VR._phuc_vu(_FakePage(), bundle_dir=ext_bdir)
        assert len(routes) == 1
        assert routes[0][0] == '**/*'
        tra = routes[0][1]

        # 1. External origins and file:// are aborted with blockedbyclient
        for bad_url in (
            'https://evil.example/exfil',
            'http://169.254.169.254/latest/meta-data/',
            'http://127.0.0.1:8080/internal',
            'http://ve.local.evil.com/assets/fonts/fonts.css',
            'file:///etc/passwd',
        ):
            rt = _FakeRoute(bad_url)
            tra(rt)
            assert rt.aborted_reason == 'blockedbyclient', bad_url
            assert rt.fulfilled is None and not rt.continued

        # 2. Inline data: URLs pass through via continue_()
        rt_data = _FakeRoute('data:image/png;base64,iVBORw0KGgo=')
        tra(rt_data)
        assert rt_data.continued is True and rt_data.aborted_reason is None

        # 3. Non-allowlisted repo paths under http://ve.local/ return 404
        for blocked_local in (
            f'{VCORE.GOC_WEB}/scripts/ve_core.py',
            f'{VCORE.GOC_WEB}/.git/HEAD',
            f'{VCORE.GOC_WEB}/README.md',
            f'{VCORE.GOC_WEB}/assets/../scripts/ve_core.py',
            f'{VCORE.GOC_WEB}/assets/%2e%2e/scripts/ve_core.py',
            f'{VCORE.GOC_WEB}/dist/assets/tokens.css%00.png',
        ):
            rt = _FakeRoute(blocked_local)
            tra(rt)
            assert rt.fulfilled is not None and rt.fulfilled.get('status') == 404, blocked_local

        # 4. Allowlisted static assets & regular bundle succeed (no explicit status=200 key)
        rt_tok = _FakeRoute(f'{VCORE.GOC_WEB}/dist/assets/tokens.css')
        tra(rt_tok)
        assert rt_tok.fulfilled is not None and rt_tok.fulfilled.get('status') is None
        assert b'--ink' in rt_tok.fulfilled['body']

        rt_bundle = _FakeRoute(f'{VCORE.GOC_WEB}/.cache/ve.bundle.js')
        tra(rt_bundle)
        assert rt_bundle.fulfilled is not None and rt_bundle.fulfilled['body'] == b'// ok slim\n'

        # 5. Symlinked bundle inside bundle_dir is NOT read (refused by open_readonly_nofollow / resolve_confined_path)
        rt_sym = _FakeRoute(f'{VCORE.GOC_WEB}/.cache/exca.bundle.js')
        tra(rt_sym)
        assert rt_sym.fulfilled is not None
        assert rt_sym.fulfilled.get('body') != b'// secret\n'

    @pytest.mark.slow
    def test_e2e_chromium_route_blocks_external_and_scripts_while_serving_assets(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = VR._launch(p)
            bctx = browser.new_context()
            try:
                VR._phuc_vu(bctx)
                pg = bctx.new_page()
                pg.route('**/__probe.html', lambda r: r.fulfill(body='<!doctype html><html><body>ok</body></html>', content_type='text/html'))
                pg.goto(f'{VCORE.GOC_WEB}/__probe.html')

                res = pg.evaluate("""async () => {
                  let extBlocked = false;
                  try {
                    await fetch('https://example.invalid/ssrf-check');
                  } catch (e) {
                    extBlocked = true;
                  }
                  const rScript = await fetch('http://ve.local/scripts/ve_core.py');
                  const rTokens = await fetch('http://ve.local/dist/assets/tokens.css');
                  return {
                    extBlocked,
                    scriptStatus: rScript.status,
                    tokensStatus: rTokens.status,
                    tokensHasInk: (await rTokens.text()).includes('--ink'),
                  };
                }""")
                assert res['extBlocked'] is True
                assert res['scriptStatus'] == 404
                assert res['tokensStatus'] == 200
                assert res['tokensHasInk'] is True
            finally:
                bctx.close()
                browser.close()


# ═══════════════════════ 2. dataURL & raw.link Security (sec_02, sec_08) ═══════════════════════
class TestImageDataUrlAndRawLinkValidation:
    @pytest.mark.parametrize('bad_url', [
        'http://169.254.169.254/latest/meta-data/',
        'https://evil.example/logo.png',
        'file:///etc/passwd',
        'javascript:alert(1)',
        'data:text/html,<script>alert(1)</script>',
        'data:image/svg+xml;base64,' + base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>').decode(),
    ])
    def test_image_rejects_unsafe_dataurl(self, bad_url):
        spec = {'elements': [{'t': 'image', 'id': 'img1', 'x': 0, 'y': 0, 'w': 64, 'h': 64, 'fileId': 'f1', 'dataURL': bad_url}]}
        errs, _ = VS.validate_spec(spec, VCORE)
        assert any('dataURL' in e for e in errs), f'Expected dataURL error for {bad_url!r}, got {errs}'

    def test_image_accepts_valid_raster_and_clean_svg_dataurl(self):
        clean_svg = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>').decode()
        for good_url in (
            'data:image/png;base64,iVBORw0KGgo=',
            f'data:image/svg+xml;base64,{clean_svg}',
        ):
            spec = {'elements': [{'t': 'image', 'id': 'img1', 'x': 0, 'y': 0, 'w': 64, 'h': 64, 'fileId': 'f1', 'dataURL': good_url}]}
            errs, warns = VS.validate_spec(spec, VCORE, strict_keys=True)
            assert errs == [] and warns == []

    @pytest.mark.parametrize('bad_link', [
        'javascript:alert(1)',
        'JaVaScRiPt:alert(1)',
        'vbscript:msgbox(1)',
        'data:text/html,<script>alert(1)</script>',
        'data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9ImFsZXJ0KDEpIi8+',
        'file:///etc/passwd',
        'http://insecure.example/x',
        '//protocol-relative.example/x',
    ])
    def test_raw_element_rejects_unsafe_link_schemes(self, bad_link):
        spec = {
            'elements': [{
                't': 'raw', 'x': 0, 'y': 0,
                'elements': [{'type': 'rectangle', 'x': 0, 'y': 0, 'width': 40, 'height': 40, 'link': bad_link}],
            }]
        }
        errs, _ = VS.validate_spec(spec, VCORE)
        assert any('unsafe link' in e for e in errs), f'Expected unsafe link error for {bad_link!r}, got {errs}'

    def test_raw_element_accepts_safe_links(self):
        for ok_link in ('https://example.com/docs', '/arch/overview', '#section-2', ''):
            spec = {
                'elements': [{
                    't': 'raw', 'x': 0, 'y': 0,
                    'elements': [{'type': 'rectangle', 'x': 0, 'y': 0, 'width': 40, 'height': 40, 'link': ok_link}],
                }]
            }
            errs, warns = VS.validate_spec(spec, VCORE, strict_keys=True)
            assert errs == [] and warns == []


# ═══════════════════════ 3. trang() XSS, CSP & ID Prefixing (sec_08) ═══════════════════════
class TestTrangSanitizationAndCsp:
    def test_trang_sanitizes_svg_escapes_lang_injects_csp_and_preserves_text(self, tmp_path):
        dirty_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)" viewBox="0 0 200 100">'
            '<defs><mask id="m1"><rect width="10" height="10"/></mask></defs>'
            '<script>alert("xss")</script>'
            '<foreignObject><div>evil</div></foreignObject>'
            '<meta http-equiv="refresh" content="0;url=https://evil.test"/>'
            '<style>@import url(https://evil.test/x.css); rect { fill: var(--l4); }</style>'
            '<a href="javascript:alert(1)"><rect mask="url(#m1)" width="20" height="20"/></a>'
            '<a href="data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9ImFsZXJ0KDEpIi8+"><rect width="10" height="10"/></a>'
            '<text>id="keep" url(#keep) href="#keep"</text>'
            '</svg>'
        )
        doc = VR.trang(
            [('fig"1', dirty_svg, 400, 'Cap <script>x</script>')],
            tmp_path / 'out.html',
            'Title <b>raw</b>',
            'Lead "quote"',
            '" onload="alert(1)',
        )
        low = doc.lower()
        assert SVGSAN.HTML_CSP_META_NOSCRIPT in doc
        assert '<html lang="vi">' in doc
        assert '" onload=' not in doc
        assert '<script' not in low
        assert 'foreignobject' not in low
        assert 'http-equiv="refresh"' not in low
        assert '@import' not in low
        assert 'evil.test' not in low
        assert 'javascript:alert(1)' not in low
        assert 'data:image/svg+xml' not in low
        # SVG IDs prefixed ONLY in attributes; literal text preserved verbatim
        assert 'id="h1-m1"' in doc
        assert 'mask="url(#h1-m1)"' in doc
        assert 'id="keep" url(#keep) href="#keep"' in doc
        assert 'id="fig&quot;1"' in doc
        assert '&lt;script&gt;x&lt;/script&gt;' in doc


# ═══════════════════════ 4. root_dir Confinement (sec_10) ═══════════════════════
class TestRootDirConfinement:
    def test_render_spec_confines_palette_and_source_and_blocks_symlinks(self, tmp_path):
        sandbox = (tmp_path / 'sandbox').resolve()
        outside = (tmp_path / 'outside').resolve()
        sandbox.mkdir()
        outside.mkdir()

        out_pal = outside / 'pal.json'
        out_pal.write_text(json.dumps({'tokens': {'l4': ['#112233', '#aabbcc']}}), encoding='utf-8')
        in_pal = sandbox / 'in_pal.json'
        in_pal.write_text(json.dumps({'tokens': {'l4': ['#112233', '#aabbcc']}}), encoding='utf-8')
        sym_pal = sandbox / 'sym_pal.json'
        sym_pal.symlink_to(out_pal)

        out_src = outside / 'secret.txt'
        out_src.write_text('secret 42\n', encoding='utf-8')
        in_src = sandbox / 'article.txt'
        in_src.write_text('latency 42ms\n', encoding='utf-8')
        sym_src = sandbox / 'sym_src.txt'
        sym_src.symlink_to(out_src)

        els = [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'Node 42'}]

        # Outside relative, absolute, and symlink palette -> rejected
        for bad_pal in ('../outside/pal.json', str(out_pal), 'sym_pal.json'):
            r = VR.render_spec({'palette': bad_pal, 'elements': els}, sandbox / 'out', dry_run=True, base_dir=sandbox, root_dir=sandbox)
            assert r['ok'] is False, f'Expected rejection for palette={bad_pal!r}'

        # Outside relative, absolute, and symlink spec['source'] -> rejected
        for bad_src in ('../outside/secret.txt', str(out_src), 'sym_src.txt'):
            r = VR.render_spec({'source': bad_src, 'elements': els}, sandbox / 'out', dry_run=True, base_dir=sandbox, root_dir=sandbox)
            assert r['ok'] is False, f'Expected rejection for spec.source={bad_src!r}'

        # Outside source kwarg -> rejected
        for bad_kw_src in (str(out_src), str(sym_src)):
            r = VR.render_spec({'elements': els}, sandbox / 'out', dry_run=True, base_dir=sandbox, root_dir=sandbox, source=bad_kw_src)
            assert r['ok'] is False, f'Expected rejection for kw source={bad_kw_src!r}'

        # Valid confined palette + source inside sandbox -> succeeds
        r_ok = VR.render_spec(
            {'palette': 'in_pal.json', 'source': 'article.txt', 'elements': els},
            sandbox / 'out', dry_run=True, base_dir=sandbox, root_dir=sandbox,
        )
        assert r_ok['ok'] is True, r_ok['errors']
        assert r_ok['palette'] == 'in_pal'

        # Misspelled built-in palette inside root_dir still produces difflib hint
        r_typo = VR.render_spec(
            {'palette': 'oceann', 'elements': els},
            sandbox / 'out', dry_run=True, base_dir=sandbox, root_dir=sandbox,
        )
        assert r_typo['ok'] is False
        assert any('ocean' in e for e in r_typo['errors'])


# ═══════════════════════ 5. Standalone SVG Light Override & --animate steps PNG (bug_06, bug_14) ═══════════════════════
class TestStandaloneLightAndAnimateStaticPng:
    def test_standalone_svg_and_palette_css_include_light_override_after_dark_media(self):
        emb = VR.embed_standalone_tokens('<svg xmlns="http://www.w3.org/2000/svg"></svg>', pal=VS.load_palette('ocean', VCORE.chet))
        media_idx = emb.index('@media (prefers-color-scheme:dark)')
        light_idx = emb.index('[data-theme="light"] svg[data-ve-fig],svg[data-ve-fig][data-theme="light"]')
        assert light_idx > media_idx

        pcss = VS.palette_css({'tokens': {'l4': ['#112233', '#445566']}}, scoped_svg=True)
        p_media = pcss.index('@media (prefers-color-scheme:dark)')
        p_light = pcss.index('[data-theme="light"] svg[data-ve-fig],svg[data-ve-fig][data-theme="light"]')
        assert p_light > p_media

    @pytest.mark.slow
    def test_e2e_chromium_standalone_svg_light_override_under_dark_os(self):
        from playwright.sync_api import sync_playwright

        emb = VR.embed_standalone_tokens('<svg id="fig" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect fill="var(--paper)"/></svg>')
        html = f'<!doctype html><html data-theme="light"><body>{emb}</body></html>'

        with sync_playwright() as p:
            browser = VR._launch(p)
            bctx = browser.new_context(color_scheme='dark')
            try:
                pg = bctx.new_page()
                pg.set_content(html)
                light_paper = pg.evaluate("getComputedStyle(document.getElementById('fig')).getPropertyValue('--paper').trim()")
                assert light_paper.lower() == T.LIGHT['paper'].lower()

                pg.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
                dark_paper = pg.evaluate("getComputedStyle(document.getElementById('fig')).getPropertyValue('--paper').trim()")
                assert dark_paper.lower() == T.DARK['paper'].lower()
            finally:
                bctx.close()
                browser.close()

    @pytest.mark.slow
    def test_e2e_chromium_animate_steps_keeps_static_pngs_full_opacity(self, tmp_path):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 120, 'h': 56, 'text': '① Client', 'color': 'l4', 'fill': 'l4'},
                {'t': 'box', 'id': 'b', 'x': 220, 'y': 40, 'w': 120, 'h': 56, 'text': '② API', 'color': 'node', 'fill': 'node'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'HTTP'},
            ],
        }
        d_base = tmp_path / 'base'
        d_anim = tmp_path / 'anim'
        r_base = VR.render_spec(spec, d_base, name='fig')
        r_anim = VR.render_spec(spec, d_anim, name='fig', animate='steps')
        assert r_base['ok'] is True and r_anim['ok'] is True

        # Animated SVG carries CSS step animation
        anim_svg = (d_anim / 'fig.svg').read_text(encoding='utf-8')
        assert VSTORY.ANIMATE_STYLE_ID in anim_svg
        assert '@keyframes ve-step-reveal' in anim_svg
        assert T.audit(anim_svg) == []

        # Static PNGs (both light and dark) match non-animated baseline at >= 99.5% similarity
        for suffix in ('light', 'dark'):
            diff = VVQA.visual_diff_png(d_base / f'fig-{suffix}.png', d_anim / f'fig-{suffix}.png', channel_tol=8)
            assert not diff.size_mismatch
            assert (100.0 - float(diff.diff_pct)) >= 99.5, f'{suffix} diff_pct={diff.diff_pct}'


# ═══════════════════════ 6. Render Pipeline, CLI, Daemon, JS & code_bg_rects ═══════════════════════
class TestRenderCliDaemonAndJsEdgeCases:
    def test_daemon_batch_fallbacks_and_title_caption_and_skips_local_dung(self, tmp_path, monkeypatch, capsys):
        spec_p = tmp_path / 'demo.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 56, 'text': 'API'}]
        }), encoding='utf-8')
        pal_p = tmp_path / 'custom.json'
        pal_p.write_text(json.dumps({'tokens': {'l4': ['#123456', '#abcdef']}}), encoding='utf-8')
        src_p = tmp_path / 'article.txt'
        src_p.write_text('hello\n', encoding='utf-8')

        job = VR._prepare_spec(spec_p, {}, None, None, None, False)
        inline_map = {spec_p: {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}]}}

        # 1. Inline dict spec with eff_libs / source / file palette / lang falls back locally
        for co_ov, eff_libs, lang in (
            ({}, ['/tmp/lib.excalidrawlib'], None),
            ({'--source': str(src_p)}, [], None),
            ({'--palette': str(pal_p)}, [], None),
            ({}, [], 'en'),
        ):
            handled, rc = VR._render_via_daemon_batch(
                [(spec_p, tmp_path, 'demo', job)], co_ov, None, None, lang, 1.0, True, False, False,
                eff_libs, inline_map, 300.0, None, None,
            )
            assert handled is False and rc == 0

        # 2. Single-spec --daemon --page --title falls back when daemon signature lacks title/caption
        def _daemon_no_title(spec_arg, *, out_dir=None, name=None, style=None, palette=None, scale=None,
                             svg_only=False, strict=False, target=None, col=None, lang=None, libs=None,
                             standalone=False, transparent=False, frameless=False, source=None, page=None,
                             include_svg=False, auto_start=True, socket_path=None, idle_timeout=300.0, animate=None):
            raise AssertionError('should have fallen back before calling RPC')

        monkeypatch.setattr(VDAEMON, 'render_via_daemon', _daemon_no_title)
        handled_no, _ = VR._render_via_daemon_batch(
            [(spec_p, tmp_path, 'demo', job)],
            {'--page': str(tmp_path / 'p.html'), '--title': 'My Title'},
            None, None, None, 1.0, True, False, False, [], {}, 300.0, None, None,
        )
        assert handled_no is False

        # 3. Single-spec --daemon --page --title forwards title & caption when daemon supports them
        seen_kw: list[dict] = []

        def _daemon_with_title(spec_arg, **kw):
            seen_kw.append(kw)
            return {'ok': True, 'elements': 1, 'width': 120, 'height': 56, 'errors': [], 'warnings': [], 'outputs': {}}

        monkeypatch.setattr(VDAEMON, 'render_via_daemon', _daemon_with_title)
        handled_yes, rc_yes = VR._render_via_daemon_batch(
            [(spec_p, tmp_path, 'demo', job)],
            {'--page': str(tmp_path / 'p.html'), '--title': 'My Title', '--caption': 'My Cap'},
            None, None, None, 1.0, True, False, False, [], {}, 300.0, None, None,
        )
        assert handled_yes is True and rc_yes == 0
        assert seen_kw[-1]['title'] == 'My Title' and seen_kw[-1]['caption'] == 'My Cap'

        # 4. File-based --daemon skips redundant local dung() in chay()
        dung_calls = [0]
        orig_dung = VR.dung

        def _spy_dung(*a, **kw):
            dung_calls[0] += 1
            return orig_dung(*a, **kw)

        monkeypatch.setattr(VR, 'dung', _spy_dung)
        co_d, sp_d = VR.doc_co([str(spec_p), '--daemon', '--svg-only'])
        rc_d = VR.chay(co_d, sp_d)
        capsys.readouterr()
        assert rc_d == 0
        assert dung_calls[0] == 0

    def test_kiem_tra_preserves_sandbox_failure_message(self, monkeypatch, capsys):
        import playwright.sync_api as pw_api

        class _FakePW:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                pass

        def _sandbox_fail(_p):
            VR._khong_chay(RuntimeError('MachPortRendezvousServer: Permission denied (1100)'))

        monkeypatch.setattr(pw_api, 'sync_playwright', lambda: _FakePW())
        monkeypatch.setattr(VR, '_launch', _sandbox_fail)
        rc = VR.kiem_tra()
        out = capsys.readouterr().out
        assert rc == 1
        assert 'Permission denied' in out
        assert 'sandbox' in out.lower()
        assert 'no browser:' not in out

    def test_col_minimum_100_enforced(self):
        for bad_col in ('0', '50', '99', '', '-10', 'abc'):
            with pytest.raises(VCORE.Loi, match='--col'):
                VR.chay({'--lib': [], '--col': bad_col}, [])

    def test_render_spec_validates_schema_before_context_no_duplicate_errors(self, tmp_path):
        spec = {
            'style': 'comic',
            'target': 'billboard',
            'palette': 'nonexistent_pal_xyz',
            'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}],
        }
        rec = VR.render_spec(spec, tmp_path, dry_run=True)
        assert rec['ok'] is False
        style_errs = [e for e in rec['errors'] if "style 'comic'" in e]
        assert len(style_errs) == 1, rec['errors']
        assert any("target 'billboard'" in e for e in rec['errors'])

    def test_watch_deps_ignores_empty_extends_and_source(self, tmp_path):
        sp = tmp_path / 'spec.json'
        sp.write_text(json.dumps({
            'extends': '',
            'source': '   ',
            'palette': '',
            'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50}],
        }), encoding='utf-8')
        deps = VR._watch_deps(sp)
        assert sp.resolve() in deps
        assert tmp_path.resolve() not in deps

    def test_code_bg_rects_guards_small_and_dimmed_boxes(self):
        # 1. Tiny code box (12x12 -> w<=16) produces NO negative rect
        tiny = (
            '<svg><g stroke-linecap="round" transform="translate(10 10) rotate(0 6 6)">'
            '<path d="M0 0h12v12z" fill="var(--pre-bg)"/></g></svg>'
        )
        out_tiny = VR.code_bg_rects(tiny)
        assert '<rect' not in out_tiny

        # 2. Dimmed code box (opacity="0.4" or fill-opacity="0.5") produces NO full-opacity rect
        dim_g = (
            '<svg><g stroke-opacity="0.5" fill-opacity="0.5" stroke-linecap="round" transform="translate(10 10) rotate(0 50 25)">'
            '<path d="M0 0h100v50z" fill="var(--pre-bg)"/></g></svg>'
        )
        assert '<rect' not in VR.code_bg_rects(dim_g)

        dim_p = (
            '<svg><g stroke-linecap="round" transform="translate(10 10) rotate(0 50 25)">'
            '<path d="M0 0h100v50z" fill-opacity="0.4" fill="var(--pre-bg)"/></g></svg>'
        )
        assert '<rect' not in VR.code_bg_rects(dim_p)

        # 3. Normal opaque >= 16 code box gets clean positive inset rect
        normal = (
            '<svg><g stroke-linecap="round" transform="translate(10 20) rotate(0 50 25)">'
            '<path d="M0 0h100v50z" fill="var(--pre-bg)"/></g></svg>'
        )
        out_norm = VR.code_bg_rects(normal)
        assert '<rect x="18" y="28" width="84" height="34" rx="8" fill="var(--pre-bg)"></rect>' in out_norm

    def test_js_render_snippet_dedup_raw_ids_arrowheads_font_and_under_order(self):
        assert VR._JS_RENDER_BODY in VR.JS_INIT_RENDERER
        assert VR._JS_RENDER_BODY in VR.JS
        assert "'_ic_' + i" in VR._JS_RENDER_BODY
        assert "o.endArrowhead === undefined ? 'arrow' : o.endArrowhead" in VR._JS_RENDER_BODY
        assert 'rawUnder.concat(convEls, rawOver)' in VR._JS_RENDER_BODY

        # Execute JS body against a lightweight mock in Node.js to verify behavior directly
        node_probe = f"""
const window = {{
  __FF: {{ Nunito: 5, Cascadia: 3 }},
  __conv: (sk) => sk.map((e) => Object.assign({{}}, e)),
  __toSvg: async ({{ elements }}) => ({{ outerHTML: '<svg/>' }}),
}};
const document = {{ fonts: {{ load: async () => {{}}, ready: Promise.resolve() }} }};
const init = {VR.JS_INIT_RENDERER};
(async () => {{
  await init();
  const sk = [{{ type: 'rectangle', id: 'box1', x: 0, y: 0, width: 100, height: 50 }}];
  const raw = [
    {{ type: 'arrow', x: 0, y: 0, points: [[0, 0], [40, 0]], endArrowhead: null }},
    {{ type: 'text', x: 10, y: 10, text: 'hi', fontFamily: 1 }},
    {{ type: 'rectangle', x: 0, y: 0, width: 20, height: 20, under: true }},
  ];
  const res = await window.__ve_render(sk, raw, {{}});
  const ids = res.els.map((e) => e.id);
  if (ids[0] !== '_ic_2' || ids[1] !== 'box1' || ids[2] !== '_ic_0' || ids[3] !== '_ic_1') {{
    console.error('BAD ORDER:', ids); process.exit(1);
  }}
  const arrow = res.els.find((e) => e.id === '_ic_0');
  if (arrow.endArrowhead !== null) {{ console.error('BAD ARROWHEAD:', arrow.endArrowhead); process.exit(1); }}
  const txt = res.els.find((e) => e.id === '_ic_1');
  if (txt.fontFamily !== 5) {{ console.error('BAD FONT:', txt.fontFamily); process.exit(1); }}
  const underEl = res.els.find((e) => e.id === '_ic_2');
  if ('under' in underEl) {{ console.error('LEAKED UNDER PROP'); process.exit(1); }}
  console.log('JS_BEHAVIOR_OK');
}})();
"""
        run = subprocess.run(['node', '-e', node_probe], capture_output=True, text=True)
        assert run.returncode == 0 and 'JS_BEHAVIOR_OK' in run.stdout, run.stderr


# ═══════════════════════ 7. Schema Parity & Drift ═══════════════════════
class TestSchemaParityAndDrift:
    def test_schema_file_zero_drift(self):
        on_disk = json.loads((ROOT / 'assets' / 'spec.schema.json').read_text(encoding='utf-8'))
        assert on_disk == VS.generate_json_schema(ve)
        assert on_disk == VS.generate_json_schema(VCORE)
        assert on_disk['properties']['layoutGap']['minimum'] == 0
        assert on_disk['properties']['layoutRankGap']['minimum'] == 0
        assert on_disk['properties']['steps']['items']['properties']['notes'] == {'type': 'string'}

    def test_padding_pair_pad_sides_and_pair_labelstyle_and_heads(self):
        good = {
            'layoutGap': 0,
            'layoutRankGap': 0,
            'steps': [{'title': 'Step 1', 'notes': 'Explain ingress path', 'show': ['a', 'b']}],
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 220, 'y': 20, 'w': 100, 'h': 50, 'text': 'B'},
                {'t': 'frame', 'id': 'f', 'contains': ['a', 'b'], 'padding': [18, 24], 'padTop': 40, 'padBottom': 16, 'padLeft': 12, 'padRight': 12},
                {'t': 'pair', 'from': 'a', 'to': 'b', 'req': 'GET', 'res': '200', 'labelStyle': 'pill', 'reqHead': 'arrow', 'resHead': 'triangle'},
                {'t': 'box', 'id': 'c', 'below': 'a', 'centerX': ['a', 'b'], 'w': 100, 'h': 50, 'text': 'C'},
            ],
        }
        errs, warns = VS.validate_spec(good, VCORE, strict_keys=True)
        assert errs == [] and warns == []

        # Invalid padding list length, negative layoutGap, bad reqHead/resHead, non-string arrow head/tail, bad notes type
        bad = {
            'layoutGap': -5,
            'layoutRankGap': -1,
            'steps': [{'title': 'S1', 'notes': 123}],
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 0, 'w': 100, 'h': 50},
                {'t': 'frame', 'id': 'f', 'contains': ['a'], 'padding': [1, 2, 3], 'padTop': 'big'},
                {'t': 'pair', 'from': 'a', 'to': 'b', 'reqHead': 'bogus', 'resHead': 99},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'head': 123, 'tail': ['arrow']},
                {'t': 'box', 'id': 'c', 'below': 'a', 'centerX': ['a', 'missing_center_id'], 'w': 80, 'h': 40},
            ],
        }
        errs_b, _ = VS.validate_spec(bad, VCORE)
        joined = '\n'.join(errs_b)
        for needle in (
            'layoutGap', 'layoutRankGap', 'steps[0].notes', 'padding must be',
            'padTop', "reqHead='bogus'", "resHead='99'", "head='123'", "tail='['arrow']'",
            "centerX[1]='missing_center_id'",
        ):
            assert needle in joined, f'Missing error for {needle!r} in:\n{joined}'

    def test_note_requires_coords_table_head_bound_bar_subids_and_vector_icon_style(self):
        # 1. note missing x/y (even with `to`) is caught; note with rightOf passes
        spec_note_bad = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50},
                {'t': 'note', 'to': 'a', 'text': 'no coords'},
            ]
        }
        errs_n, _ = VS.validate_spec(spec_note_bad, VCORE)
        assert any("t='note'" in e and "missing required 'x'" in e for e in errs_n)

        spec_note_rel = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50},
                {'t': 'note', 'rightOf': 'a', 'to': 'a', 'text': 'relative note'},
            ]
        }
        assert VS.validate_spec(spec_note_rel, VCORE)[0] == []

        # 2. table len(head) > len(cols) caught
        spec_tbl = {
            'elements': [
                {'t': 'table', 'id': 't1', 'x': 0, 'y': 0, 'cols': [80, 80], 'head': ['A', 'B', 'C'], 'rows': [['1', '2']]},
            ]
        }
        errs_t, _ = VS.validate_spec(spec_tbl, VCORE)
        assert any('header has 3 cells, exceeds 2 columns' in e for e in errs_t)

        # 3. m_bar sub-IDs `{pid}.{bi}` and `{pid}.{bi}.{si}` registered in declared IDs
        spec_bar = {
            'elements': [
                {'t': 'bar', 'id': 'perf', 'x': 20, 'y': 20, 'bars': [{'label': 'v1', 'value': 10}, {'label': 'v2', 'value': 20}]},
                {'t': 'note', 'x': 300, 'y': 40, 'to': 'perf.1', 'text': 'Fastest'},
            ]
        }
        assert VS.validate_spec(spec_bar, VCORE)[0] == []

        # 4. iconStyle="vector" rejects brand-only logo with no vector icon; top-level iconStyle="none" skips icon validation
        logos_db = set(VCORE.VC._nap_logos().get('icons', {}))
        vec_db = set(VCORE._nap_icon())
        brand_only = next(
            k for k in sorted(logos_db)
            if k not in vec_db and k not in VCORE.VC.VECTOR_FALLBACK
            and VCORE.VC._giai_icon(k, 'vector', VCORE._nap_icon, VCORE._engine_icons()) is None
        )
        spec_vec_bad = {
            'iconStyle': 'vector',
            'elements': [{'t': 'box', 'id': 'b1', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'icon': brand_only}],
        }
        errs_v, _ = VS.validate_spec(spec_vec_bad, VCORE)
        assert any("iconStyle='vector'" in e for e in errs_v)

        spec_none_ok = {
            'iconStyle': 'none',
            'elements': [{'t': 'box', 'id': 'b1', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'icon': 'completely_unknown_icon_xyz'}],
        }
        assert VS.validate_spec(spec_none_ok, VCORE)[0] == []


# ═══════════════════════ 8. Storytelling & Strict SVG Allowlist (bug_07, bug_21, sec_09) ═══════════════════════
class TestStorytellingHardeningAndNotes:
    def test_freeze_layout_once_runs_dag_layout_exactly_once(self, monkeypatch):
        orig = VAUTO.apply_dag_layout
        calls = [0]

        def _spy(*a, **kw):
            calls[0] += 1
            return orig(*a, **kw)

        monkeypatch.setattr(VAUTO, 'apply_dag_layout', _spy)
        ctx = VCORE.RenderContext(layout='dag-lr')
        VSTORY._freeze_layout_once([
            {'t': 'box', 'id': 'a', 'text': 'A'},
            {'t': 'box', 'id': 'b', 'text': 'B'},
            {'t': 'box', 'id': 'c', 'text': 'C'},
            {'t': 'arrow', 'from': 'a', 'to': 'b'},
            {'t': 'arrow', 'from': 'b', 'to': 'c'},
        ], ctx)
        assert calls[0] == 1

    def test_filter_dangling_bubbles_and_braces_direct_and_in_build_step_specs(self):
        # Direct filter: dangling bubble dropped, partial brace trimmed, fully-dangling brace & scalar brace dropped
        els = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'A'},
            {'t': 'bubble', 'id': 'bub_bad', 'to': 'missing', 'text': 'Drop'},
            {'t': 'bubble', 'id': 'bub_ok', 'to': 'a', 'text': 'Keep'},
            {'t': 'brace', 'id': 'br_part', 'targets': ['a', 'missing'], 'text': 'Partial'},
            {'t': 'brace', 'id': 'br_empty', 'targets': ['missing1', 'missing2'], 'text': 'Empty'},
            {'t': 'brace', 'id': 'br_scalar_bad', 'target': 'missing', 'text': 'ScalarBad'},
            {'t': 'brace', 'id': 'br_for_ok', 'for': 'a', 'text': 'ForOK'},
        ]
        filt = VSTORY._filter_dangling_connectors(els)
        ids = {e.get('id') for e in filt}
        assert ids == {'a', 'bub_ok', 'br_part', 'br_for_ok'}
        br_part = next(e for e in filt if e.get('id') == 'br_part')
        assert br_part['targets'] == ['a']
        VCORE.dung(filt)  # compiles cleanly

        # build_step_specs with dim_future=False prunes bubble pointing to step-2 node in step 1
        sp = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'A', 'step': 1},
                {'t': 'box', 'id': 'b', 'x': 240, 'y': 0, 'w': 120, 'h': 50, 'text': 'B', 'step': 2},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'step': 2},
                {'t': 'bubble', 'id': 'bub', 'to': 'b', 'text': 'Note on B', 'step': 1},
                {'t': 'brace', 'id': 'br_b', 'targets': ['b'], 'text': 'Only B', 'step': 1},
                {'t': 'brace', 'id': 'br_ab', 'targets': ['a', 'b'], 'text': 'Both', 'step': 1},
            ]
        }
        steps = VSTORY.build_step_specs(sp, dim_future=False)
        s1_ids = {e.get('id') for e in steps[0].spec['elements']}
        s2_ids = {e.get('id') for e in steps[1].spec['elements']}
        assert 'bub' not in s1_ids and 'br_b' not in s1_ids and 'br_ab' in s1_ids
        assert {'a', 'b', 'bub', 'br_b', 'br_ab'} <= s2_ids
        for st in steps:
            errs, warns = VS.validate_spec(st.spec, VCORE, strict_keys=True)
            assert errs == [] and warns == []
            VCORE.dung(st.spec['elements'])

    def test_story_svg_allowlist_blocks_xhtml_doctype_meta_import_and_data_svg_anchor(self):
        # 1. <!DOCTYPE / <!ENTITY rejected completely
        assert VSTORY._sanitize_svg_for_html('<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg"/>') == ''
        # 2. XHTML breakout, <meta>, <button formaction>, <style>@import, <a href="data:image/svg+xml..."> stripped
        dirty = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:h="http://www.w3.org/1999/xhtml">'
            '<h:script>alert(1)</h:script>'
            '<h:button formaction="https://evil.test">Go</h:button>'
            '<meta http-equiv="refresh" content="0;url=https://evil.test"/>'
            '<style>@import url(https://evil.test/x.css); rect { fill: var(--l4); }</style>'
            '<a href="data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9ImFsZXJ0KDEpIi8+"><rect width="10" height="10"/></a>'
            '<rect width="10" height="10" fill="var(--ink)"/>'
            '</svg>'
        )
        cleaned = VSTORY._sanitize_svg_for_html(dirty)
        low = cleaned.lower()
        for forbidden in ('<script', '<h:script', 'formaction', '<meta', '@import', 'evil.test', 'data:image/svg+xml'):
            assert forbidden not in low
        assert 'var(--l4)' in cleaned and 'var(--ink)' in cleaned

        # 3. HTML deck includes HTML_CSP_META
        deck = VSTORY.build_steps_html([{'step': 1, 'title': 'S1', 'subtitle': 'S1', 'svg': cleaned}], inline_fonts=False)
        assert SVGSAN.HTML_CSP_META in deck

    def test_render_steps_validates_name_symlink_out_dir_standalone_deck_lang_and_pptx_notes(self, tmp_path, monkeypatch):
        # 1. Invalid deck names rejected
        base_spec = {
            'title': 'Tiêu đề',
            'steps': [
                {'title': 'Bước 1', 'notes': 'Ghi chú bước 1', 'show': ['a']},
                {'title': 'Bước 2', 'notes': 'Ghi chú bước 2', 'show': ['b']},
            ],
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'Khách'},
                {'t': 'box', 'id': 'b', 'x': 220, 'y': 20, 'w': 120, 'h': 50, 'text': 'Máy chủ'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        for bad_name in ('../evil', 'dir/file', '..', 'a b', 'x;y'):
            with pytest.raises(ValueError, match='Invalid deck name'):
                VSTORY.render_steps(base_spec, tmp_path / 'out', name=bad_name, _pages=('e', 'p', 'c'))

        # 2. Symlink out_dir (including <missing>/../link/sub bypass) rejected
        outside = tmp_path / 'outside'
        outside.mkdir()
        link = tmp_path / 'link'
        link.symlink_to(outside)
        with pytest.raises(ValueError, match='symlink'):
            VSTORY.render_steps(base_spec, tmp_path / 'missing' / '..' / 'link' / 'sub', name='ok', _pages=('e', 'p', 'c'))

        # 3. Programmatic lang translation + standalone deck stripping + speaker notes -> PPTX
        spec_file = tmp_path / 'flow.json'
        spec_file.write_text(json.dumps(base_spec, ensure_ascii=False), encoding='utf-8')
        (tmp_path / 'flow.en.labels.json').write_text(json.dumps({
            'Tiêu đề': 'Title EN',
            'Bước 1': 'Step One EN',
            'Bước 2': 'Step Two EN',
            'Ghi chú bước 1': 'Speaker note 1 EN',
            'Ghi chú bước 2': 'Speaker note 2 EN',
            'Khách': 'Client',
            'Máy chủ': 'Server',
        }, ensure_ascii=False), encoding='utf-8')

        # Build valid 16x16 PNG for fake render_spec so ve_pptx export runs end-to-end
        png_bytes = VVQA.encode_png(16, 16, bytes([237, 240, 244, 255] * 256))
        seen_specs: list[dict] = []

        def _fake_render_spec(step_spec, out_dir, *, name='figure', ctx=None, **kw):
            seen_specs.append(copy.deepcopy(step_spec))
            out_p = pathlib.Path(out_dir)
            out_p.mkdir(parents=True, exist_ok=True)
            svg_raw = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"><rect fill="var(--paper)"/></svg>'
            svg_out = VR.embed_standalone_tokens(svg_raw) if (ctx and ctx.standalone_svg) else svg_raw
            svg_f = out_p / f'{name}.svg'
            lpng = out_p / f'{name}-light.png'
            dpng = out_p / f'{name}-dark.png'
            svg_f.write_text(svg_out, encoding='utf-8')
            lpng.write_bytes(png_bytes)
            dpng.write_bytes(png_bytes)
            return {
                'ok': True, 'name': name, 'width': 100.0, 'height': 50.0, 'elements': 2,
                'errors': [], 'warnings': [], 'svg': svg_out,
                'outputs': {'svg': str(svg_f), 'lightPng': str(lpng), 'darkPng': str(dpng)},
            }

        monkeypatch.setattr(VSTORY._vr, 'render_spec', _fake_render_spec)
        out_dir = tmp_path / 'deck_out'
        res = VSTORY.render_steps(
            spec_file, out_dir, name='story', lang='en', standalone=True, html_deck=True, pptx=True,
            _pages=('e', 'p', 'c'),
        )
        assert res['ok'] is True
        # Programmatic lang translated elements, titles, and notes
        assert [s['title'] for s in res['steps']] == ['Step One EN', 'Step Two EN']
        assert [s['notes'] for s in res['steps']] == ['Speaker note 1 EN', 'Speaker note 2 EN']
        s1_texts = [e.get('text') for e in seen_specs[0]['elements'] if e.get('t') == 'box']
        assert 'Client' in s1_texts

        # Saved step SVG retains standalone tokens, while HTML deck strips standalone tokens for theme toggle
        step1_svg = (out_dir / 'story-step-1.svg').read_text(encoding='utf-8')
        assert 'svg[data-ve-fig]' in step1_svg
        deck_html = pathlib.Path(res['html_deck']).read_text(encoding='utf-8')
        assert 'Title EN' in deck_html
        assert SVGSAN.HTML_CSP_META in deck_html
        assert 'svg[data-ve-fig]' not in deck_html

        # PPTX received speaker notes automatically via step_results[*]['notes']
        pptx_p = pathlib.Path(res['pptx'])
        assert pptx_p.is_file()
        with zipfile.ZipFile(pptx_p) as zf:
            n1 = zf.read('ppt/notesSlides/notesSlide1.xml').decode('utf-8')
            n2 = zf.read('ppt/notesSlides/notesSlide2.xml').decode('utf-8')
            assert 'Speaker note 1 EN' in n1
            assert 'Speaker note 2 EN' in n2
