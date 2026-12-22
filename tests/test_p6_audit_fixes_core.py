"""Phase P6 Audit Remediation Track B — Focused Regression Tests.

Covers:
  1. High #2: Live `VE_BUNDLE_DIR` & user-cache serving in `ve_render._phuc_vu()`,
     `ve_render._init_browser_pages()`, and `ve_render._resolve_check_bundles()` / `kiem_tra()`.
  2. Medium #4: Complete `dag-auto` support across `ve_diff.py`, `ve_autofix.py`, and `ve_studio.py`.
  3. Medium #5: Preset `node` window/header-strip top-tag clearance in `ve_layout._has_top_header_strip()`.
  4. Medium #6 & Low #3: Studio SVG `isSafeSvgHref(tagName, attrVal)`, `build_node_map()`
     per-axis `resizableW`/`resizableH`, Inspector disable/readOnly wiring, `_is_allowed_local_origin()`
     port enforcement, and `node --check` JS verification.
  5. Medium #8 & Low #2: `--emit-spec - --steps-pptx`, `--visual-diff -o <dir>`,
     `--steps --no-steps-html --steps-pptx --open`, `--watch --audit-visual`, and
     `ve_story.render_steps(..., pptx=True)` failing-step guard.
  6. Low #4 & Low #5: `ve_diff._git_show` timeout & blob-size cap,
     `ve_autolayout.parse_layout_config` finite/non-negative validation, and
     `'labelAwareGap' in ve_core.CAU_TRUC`.
"""
from __future__ import annotations

import base64
import http.client
import json
import math
import pathlib
import re
import subprocess
import sys
import tempfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _d in (str(ROOT), str(SCRIPTS), str(ENGINE)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import excalidraw as eng_exca  # noqa: E402
import ve  # noqa: E402
import ve_autofix as VAF  # noqa: E402
import ve_autolayout as VAL  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_diff as VDIFF  # noqa: E402
import ve_layout as VLAY  # noqa: E402
import ve_lint as VLINT  # noqa: E402
import ve_render as VR  # noqa: E402
import ve_story as VSTORY  # noqa: E402
import ve_studio as VSTUDIO  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402


def _make_png(path: pathlib.Path, *, w: int = 120, h: int = 80, bg=(237, 240, 244), fg=(17, 26, 43), mark=False) -> pathlib.Path:
    buf = bytearray(w * h * 4)
    for i in range(0, len(buf), 4):
        buf[i:i + 4] = bytes((*bg, 255))

    def _rect(x0, y0, x1, y1, rgb):
        for y in range(max(0, y0), min(h, y1)):
            row = y * w * 4
            for x in range(max(0, x0), min(w, x1)):
                buf[row + x * 4:row + x * 4 + 4] = bytes((*rgb, 255))

    _rect(20, 18, w - 20, 21, fg)
    _rect(20, h - 21, w - 20, h - 18, fg)
    _rect(20, 18, 23, h - 18, fg)
    _rect(w - 23, 18, w - 20, h - 18, fg)
    _rect(34, 36, w - 34, 42, fg)
    if mark:
        _rect(34, 48, w - 34, 58, (220, 38, 38))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(VVQA.encode_png(w, h, buf))
    return path


def _raw_http_req(port: int, method: str, path: str, headers: dict[str, str], body: bytes = b'') -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        conn.putrequest(method, path, skip_host=('Host' in headers))
        for k, v in headers.items():
            conn.putheader(k, v)
        conn.endheaders()
        if body:
            conn.send(body)
        resp = conn.getresponse()
        data = resp.read()
        return resp.status, dict(resp.getheaders()), data
    finally:
        conn.close()


# ═══════════════════════ 1. High #2: Live VE_BUNDLE_DIR Serving & --check ═══════════════════════
class TestLiveBundleDirServingAndCheck:
    def test_phuc_vu_serves_bundle_from_external_ve_bundle_dir_before_root(self, tmp_path, monkeypatch):
        ext_dir = tmp_path / 'external_bundles'
        ext_dir.mkdir()
        ext_slim_bytes = b'// external ve.bundle.js sentinel\nwindow.__ready = true;\n'
        ext_full_bytes = b'// external exca.bundle.js sentinel\nwindow.__ready = true;\n'
        (ext_dir / 've.bundle.js').write_bytes(ext_slim_bytes)
        (ext_dir / 'exca.bundle.js').write_bytes(ext_full_bytes)
        monkeypatch.setenv('VE_BUNDLE_DIR', str(ext_dir))

        handlers: list[tuple[str, object]] = []

        class _FakePg:
            def route(self, pattern, handler):
                handlers.append((pattern, handler))

        class _FakeRoute:
            def __init__(self, url: str):
                self.request = type('_Req', (), {'url': url})()
                self.fulfilled: dict = {}

            def fulfill(self, **kw):
                self.fulfilled = kw

        VR._phuc_vu(_FakePg())
        assert len(handlers) == 1
        tra = handlers[0][1]

        # 1. Both /.cache/* and /ve_cli/_bundles/* resolve to external VE_BUNDLE_DIR before ROOT
        for url, expected in (
            (f'{VCORE.GOC_WEB}/.cache/ve.bundle.js', ext_slim_bytes),
            (f'{VCORE.GOC_WEB}/.cache/exca.bundle.js', ext_full_bytes),
            (f'{VCORE.GOC_WEB}/ve_cli/_bundles/ve.bundle.js', ext_slim_bytes),
            (f'{VCORE.GOC_WEB}/ve_cli/_bundles/exca.bundle.js', ext_full_bytes),
        ):
            rt = _FakeRoute(url)
            tra(rt)
            assert rt.fulfilled.get('body') == expected
            assert rt.fulfilled.get('content_type') == 'text/javascript'

        # 2. Normal repo asset still falls back to ROOT cleanly
        rt_css = _FakeRoute(f'{VCORE.GOC_WEB}/assets/fonts/fonts.css')
        tra(rt_css)
        assert rt_css.fulfilled.get('status') is None
        assert b'@font-face' in rt_css.fulfilled.get('body', b'')

        # 3. Unknown path returns 404
        rt_404 = _FakeRoute(f'{VCORE.GOC_WEB}/no-such-file.js')
        tra(rt_404)
        assert rt_404.fulfilled.get('status') == 404

    def test_init_browser_pages_uses_live_active_bundle_paths_and_dynamic_html(self, tmp_path, monkeypatch):
        ext_dir = tmp_path / 'live_ext_dir'
        ext_dir.mkdir()
        (ext_dir / 've.bundle.js').write_text('// live slim bundle\n', encoding='utf-8')
        monkeypatch.setenv('VE_BUNDLE_DIR', str(ext_dir))

        seen_routes: dict[str, object] = {}

        class _FakePage:
            def __init__(self):
                self.routes: dict[str, object] = {}

            def on(self, _evt, _cb):
                pass

            def route(self, pat, fn):
                self.routes[pat] = fn

            def set_viewport_size(self, _vp):
                pass

            def goto(self, _url, **_kw):
                pass

            def wait_for_function(self, _fn, timeout=None):
                pass

            def evaluate(self, _js):
                return True

        class _FakeBctx:
            def __init__(self):
                self.pages: list[_FakePage] = []

            def route(self, pat, fn):
                seen_routes[pat] = fn

            def new_page(self):
                pg = _FakePage()
                self.pages.append(pg)
                return pg

        # Poison import-time VE_PAGE/PAGE to prove _init_browser_pages builds HTML dynamically!
        monkeypatch.setattr(eng_exca, 'VE_PAGE', 'STALE_IMPORT_TIME_VE_PAGE')
        monkeypatch.setattr(eng_exca, 'PAGE', 'STALE_IMPORT_TIME_PAGE')

        bctx = _FakeBctx()
        exca_pg, _prev_pg = VR._init_browser_pages(bctx, VCORE.GOC_WEB, eng_exca, [])

        # Dynamic HTML was served for /__ve.html (NOT stale import-time constant)
        ve_route = exca_pg.routes['**/__ve.html']
        captured = {}
        ve_route(type('_R', (), {'fulfill': lambda self, **kw: captured.update(kw)})())
        assert 'STALE_IMPORT_TIME' not in captured['body']
        assert 'src="/.cache/ve.bundle.js"' in captured['body']

        # Context route serves /.cache/ve.bundle.js from external VE_BUNDLE_DIR
        bctx_handler = seen_routes[VCORE.GOC_WEB + '/**']
        rt = type('_R', (), {'request': type('_Q', (), {'url': f'{VCORE.GOC_WEB}/.cache/ve.bundle.js'})(), 'out': {}})()
        rt.fulfill = lambda **kw: rt.out.update(kw)
        bctx_handler(rt)
        assert rt.out['body'] == b'// live slim bundle\n'

    def test_resolve_check_bundles_and_kiem_tra_pass_without_node_for_ve_bundle_dir(self, tmp_path, monkeypatch, capsys):
        ext_dir = tmp_path / 'prebuilt_ext'
        ext_dir.mkdir()
        slim_b = ext_dir / 've.bundle.js'
        slim_b.write_text('// prebuilt slim only\n', encoding='utf-8')
        monkeypatch.setenv('VE_BUNDLE_DIR', str(ext_dir))

        using_prebuilt_with_eng, got_slim, got_full = VR._resolve_check_bundles(eng_exca)
        assert using_prebuilt_with_eng is True
        assert got_slim == slim_b.resolve()
        assert got_full == (ext_dir / 'exca.bundle.js').resolve()

        using_prebuilt_no_eng, got_slim2, _ = VR._resolve_check_bundles(None)
        assert using_prebuilt_no_eng is True
        assert got_slim2 == slim_b.resolve()
        assert eng_exca._bundle_stale(slim_b) is False

        # Full kiem_tra() succeeds without Node.js when VE_BUNDLE_DIR provides ve.bundle.js
        class _FakeBrowser:
            def close(self):
                pass

        class _FakePW:
            chromium = type('_C', (), {'launch': lambda self, **_k: _FakeBrowser()})()

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                pass

        import playwright.sync_api as pw_api
        monkeypatch.setattr(pw_api, 'sync_playwright', lambda: _FakePW())
        monkeypatch.setattr(VR.subprocess, 'run', lambda *_a, **_k: (_ for _ in ()).throw(FileNotFoundError('node')))
        rc = VR.kiem_tra(engine_fn=lambda: eng_exca)
        out = capsys.readouterr().out
        assert rc == 0, out
        assert 'Node.js not found (optional:' in out
        assert 'ready:' in out


# ═══════════════════════ 2. Medium #4: Complete `dag-auto` Support ═══════════════════════
class TestDagAutoEndToEndSupport:
    def test_ve_diff_accepts_and_preserves_dag_auto(self):
        old_sp = {
            'layout': 'dag-auto',
            'elements': [
                {'t': 'box', 'id': 'gw', 'text': 'Gateway'},
                {'t': 'box', 'id': 'api', 'text': 'API'},
                {'t': 'arrow', 'from': 'gw', 'to': 'api'},
            ],
        }
        new_sp = {
            'layout': 'dag-auto',
            'elements': [
                {'t': 'box', 'id': 'gw', 'text': 'Gateway'},
                {'t': 'box', 'id': 'api', 'text': 'API'},
                {'t': 'box', 'id': 'db', 'text': 'DB'},
                {'t': 'arrow', 'from': 'gw', 'to': 'api'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
            ],
        }
        assert VDIFF._spec_layout_mode(old_sp) == 'dag-auto'
        assert VDIFF._spec_layout_mode({'layout': {'mode': 'dag-auto'}}) == 'dag-auto'

        # Preserves dag-auto automatically when diffing dag-auto specs
        res_auto = VDIFF.diff_specs(old_sp, new_sp)
        assert res_auto.spec['layout'] == 'dag-auto'
        assert res_auto.summary.added_nodes == 1

        # Explicit layout='dag-auto' accepted without ValueError
        res_explicit = VDIFF.diff_specs(
            {'elements': [{'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'A'}]},
            {'elements': [{'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'A2'}]},
            layout='dag-auto',
        )
        assert res_explicit.spec['layout'] == 'dag-auto'

        # Real 4-hop K8s manifest diff preserves dag-auto emitted by K8s importer
        k8s_base = (
            'apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: web-ing\n  namespace: prod\n'
            'spec:\n  rules:\n    - host: shop.example.com\n      http:\n        paths:\n          - path: /api\n'
            '            backend:\n              service:\n                name: api-svc\n---\n'
            'apiVersion: v1\nkind: Service\nmetadata:\n  name: api-svc\n  namespace: prod\n'
            'spec:\n  selector:\n    app: api\n  ports:\n    - port: 8080\n---\n'
            'apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\n  namespace: prod\n'
            'spec:\n  replicas: {replicas}\n  template:\n    metadata:\n      labels:\n        app: api\n'
            '    spec:\n      volumes:\n        - name: data\n          persistentVolumeClaim:\n            claimName: data-pvc\n---\n'
            'apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata:\n  name: data-pvc\n  namespace: prod\n'
            'spec:\n  resources:\n    requests:\n      storage: 20Gi\n'
        )
        sp1 = VDIFF.parse_spec_or_import(k8s_base.format(replicas=2), filename='v1.yaml', fmt='k8s')
        sp2 = VDIFF.parse_spec_or_import(k8s_base.format(replicas=4), filename='v2.yaml', fmt='k8s')
        assert sp1.get('layout') == 'dag-auto' and sp2.get('layout') == 'dag-auto'
        res_k8s = VDIFF.diff_specs(sp1, sp2)
        assert res_k8s.spec['layout'] == 'dag-auto'
        assert res_k8s.summary.modified_nodes >= 1

    def test_ve_autofix_resolves_dag_auto_orientation_when_widening_gap(self, monkeypatch):
        # 5-node chain under narrow article col resolves dag-auto -> dag-tb (vertical cross-rank arrows)
        spec = {
            'layout': {'mode': 'dag-auto', 'rankGap': 28, 'labelAwareGap': False},
            'elements': [
                {'t': 'box', 'id': f'n{i}', 'w': 150, 'h': 52, 'text': f'Service {i}'}
                for i in range(1, 6)
            ] + [
                {'t': 'arrow', 'from': f'n{i}', 'to': f'n{i + 1}', 'text': 'step'}
                for i in range(1, 5)
            ],
        }
        assert VAL.choose_dag_orientation(spec) == 'dag-tb'

        choose_calls: list[str] = []
        orig_choose = VAL.choose_dag_orientation

        def spy_choose(*a, **kw):
            out = orig_choose(*a, **kw)
            choose_calls.append(out)
            return out

        monkeypatch.setattr(VAF.VAL, 'choose_dag_orientation', spy_choose)
        ev0 = VAF._evaluate_spec(spec)
        # Vertical cross-rank arrow pts -> when dag-auto resolves to dag-tb, must widen layout.rankGap (NOT nodeGap!)
        vert_pts = [(100.0, 50.0), (100.0, 78.0)]
        res = VAF._try_widen_dag_gap_for_arrow(
            spec, ev0, vert_pts, 84, 'lengthen short vertical arrow', 1, ctx=None, base_dir=None,
        )
        assert choose_calls == ['dag-tb']
        assert res is not None
        cand, _ceval, acts = res
        assert any(a.field == 'layout.rankGap' for a in acts)
        assert cand['layout']['rankGap'] >= 84

    def test_studio_insert_preset_recognizes_dag_auto_without_pinning_xy(self):
        html = VSTUDIO.render_studio_html('DagAutoCheck')
        m_fn = re.search(r'async function insertPreset\(p\)\s*\{.*?\n  \}', html, re.S)
        assert m_fn is not None
        body = m_fn.group(0)
        assert "layoutMode === 'dag-auto'" in body


# ═══════════════════════ 3. Medium #5: Preset Node Top Header-Strip Clearance ═══════════════════════
class TestPresetNodeHeaderStripTagClearance:
    @pytest.mark.parametrize('preset', ['browser', 'web', 'webapp', 'mobile', 'terminal', 'cli', 'react', 'nextjs'])
    def test_window_presets_detected_as_header_strip_and_clear_chrome(self, preset):
        elem = {'t': 'node', 'preset': preset, 'id': 'ui', 'x': 80, 'y': 120, 'tags': [{'text': 'v2', 'pos': 'tl'}]}
        assert VLAY._has_top_header_strip(elem) is True

        tags = VLAY.build_component_tags(elem, (80, 120, 170, 96), VCORE.ACCENT)
        assert len(tags) == 1
        tb = tags[0]
        # Top tag perches cleanly on/above top rim (y + 3 or lifted above y) — never intruding into window header bar
        assert tb['y'] + tb['h'] <= 125.0

        # End-to-end compile through ve_core.dung() produces zero lint issues and clears window top bar
        sk, raw, hinh, lint_arrows, goc = VCORE.dung([elem])
        conv = VAF._build_lint_conv(sk, raw)
        cung, nhac = VLINT.soat(conv, hinh, lint_arrows, goc, sk)
        assert cung == [] and nhac == []
        tag_box = next(s for s in sk if s.get('id') == 'ui~gly~tag0')
        assert tag_box['y'] + tag_box['height'] <= 125.0

    def test_unknown_and_non_header_presets_handled_safely(self):
        assert VLAY._has_top_header_strip({'t': 'node', 'preset': 'does-not-exist-xyz'}) is False
        assert VLAY._has_top_header_strip({'t': 'node', 'preset': 'postgres'}) is False
        assert VLAY._has_top_header_strip({'t': 'node'}) is False


# ═══════════════════════ 4. Medium #6 & Low #3: Studio SVG, Inspector & Origin ═══════════════════════
class TestStudioSecurityInspectorAndOrigin:
    def test_studio_js_is_safe_svg_href_rules_and_node_syntax_check(self):
        html = VSTUDIO.render_studio_html('SecurityCheck')
        scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', html, re.S)
        assert len(scripts) == 1
        js = scripts[0]

        # 1. Full embedded JS passes `node --check`
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
            f.write(js)
            js_path = pathlib.Path(f.name)
        try:
            chk = subprocess.run(['node', '--check', str(js_path)], capture_output=True, text=True)
            assert chk.returncode == 0, chk.stderr
        finally:
            js_path.unlink(missing_ok=True)

        # 2. Extract and execute `isSafeSvgHref(tagName, attrVal, allowSvgData)` + `isCleanEmbeddedSvg` in Node.js
        m_ns = re.search(r"(const SVG_NS\s*=\s*'http://www\.w3\.org/2000/svg';)", js)
        assert m_ns is not None, 'could not locate SVG_NS in Studio JS'
        m_fn = re.search(
            r'(const XLINK_NS\s*=.*?function isCleanEmbeddedSvg\(svgStr\)\s*\{.*?\n  \})',
            js,
            re.S,
        )
        assert m_fn is not None, 'could not locate SVG allowlist / isSafeSvgHref / isCleanEmbeddedSvg in Studio JS'
        assert 'isSafeSvgHref(localTag, attr.value, allowSvgData)' in js

        good_svg_b64 = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h10v10z"/></svg>').decode()
        evil_svg_b64 = base64.b64encode(b'<svg><script>alert(1)</script></svg>').decode()
        evil_ns_script_b64 = base64.b64encode(
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        ).decode()
        evil_onload_b64 = base64.b64encode(
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><rect width="5" height="5"/></svg>'
        ).decode()
        evil_fo_b64 = base64.b64encode(
            b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><div>x</div></foreignObject></svg>'
        ).decode()
        probe = f"""
// Minimal XML-namespace-aware DOMParser shim for Node.js unit test execution of isCleanEmbeddedSvg()
class DOMParser {{
  parseFromString(str) {{
    const XMLNS_NS = 'http://www.w3.org/2000/xmlns/';
    const src = String(str || '').replace(/^\\s*<\\?xml\\b[^?]*\\?>\\s*/i, '').trim();
    const stack = [];
    let root = null;
    let err = false;
    const tagRe = /<(\\/?)([A-Za-z_][\\w:.-]*)([^>]*?)(\\/?)>|([^<]+)/g;
    let m;
    while ((m = tagRe.exec(src)) !== null) {{
      const [, closing, qname, attrStr, selfClose, text] = m;
      if (text !== undefined) {{
        if (stack.length) stack[stack.length - 1].textContent += text;
        continue;
      }}
      if (closing) {{
        const top = stack.pop();
        if (!top || top.tagName !== qname) {{ err = true; break; }}
        continue;
      }}
      const parentNsMap = stack.length ? Object.assign({{}}, stack[stack.length - 1]._nsMap) : {{ '': '' }};
      const rawAttrs = [];
      const aRe = /([A-Za-z_][\\w:.-]*)\\s*=\\s*(?:"([^"]*)"|'([^']*)')/g;
      let am;
      while ((am = aRe.exec(attrStr)) !== null) {{
        const name = am[1];
        const value = am[2] !== undefined ? am[2] : am[3];
        if (name === 'xmlns') parentNsMap[''] = value;
        else if (name.startsWith('xmlns:')) parentNsMap[name.slice(6)] = value;
        rawAttrs.push({{ name, value }});
      }}
      const colonIdx = qname.indexOf(':');
      const prefix = colonIdx >= 0 ? qname.slice(0, colonIdx) : '';
      const localName = colonIdx >= 0 ? qname.slice(colonIdx + 1) : qname;
      const namespaceURI = parentNsMap[prefix] || '';
      const attributes = rawAttrs.map(({{ name, value }}) => {{
        const ci = name.indexOf(':');
        const ap = ci >= 0 ? name.slice(0, ci) : '';
        const al = ci >= 0 ? name.slice(ci + 1) : name;
        let ans = '';
        if (name === 'xmlns' || ap === 'xmlns') ans = XMLNS_NS;
        else if (ap === 'xml') ans = 'http://www.w3.org/XML/1998/namespace';
        else if (ap) ans = parentNsMap[ap] || '';
        return {{ name, localName: al, namespaceURI: ans, value }};
      }});
      const node = {{ tagName: qname, localName, namespaceURI, attributes, children: [], textContent: '', _nsMap: parentNsMap }};
      if (stack.length) stack[stack.length - 1].children.push(node);
      else root = node;
      if (!selfClose) stack.push(node);
    }}
    if (stack.length) err = true;
    return {{ documentElement: err ? null : root, querySelector: (sel) => (err && sel === 'parsererror' ? {{}} : null) }};
  }}
}}
{m_ns.group(1)}
{m_fn.group(1)}
const cases = [
  ['a', 'data:image/svg+xml;base64,{good_svg_b64}', false],
  ['a', 'data:image/svg+xml,<svg onload=alert(1)>', false],
  ['use', 'data:image/svg+xml;base64,{good_svg_b64}', false],
  ['use', 'data:image/svg+xml,<svg/>', false],
  ['a', 'data:image/png;base64,iVBORw0KGgo=', false],
  ['use', 'data:image/png;base64,iVBORw0KGgo=', false],
  ['image', 'data:image/png;base64,iVBORw0KGgo=', true],
  ['image', 'data:image/jpeg;base64,/9j/4AAQ', true],
  ['image', 'data:image/webp;base64,UklGRg==', true],
  ['image', 'data:image/gif;base64,R0lGODlh', true],
  ['image', 'data:image/svg+xml,<svg onload=alert(1)>', false],
  ['image', 'data:image/svg+xml;base64,{evil_svg_b64}', false],
  ['image', 'data:image/svg+xml;base64,{evil_ns_script_b64}', false],
  ['image', 'data:image/svg+xml;base64,{evil_onload_b64}', false],
  ['image', 'data:image/svg+xml;base64,{evil_fo_b64}', false],
  ['image', 'data:image/svg+xml;base64,{good_svg_b64}', true],
  ['a', '#section-1', true],
  ['use', '#sym-1', true],
  ['image', '#img-1', true],
  ['a', 'javascript:alert(1)', false],
  ['image', 'https://evil.example/a.png', false],
];
for (const [tag, val, expected] of cases) {{
  const got = isSafeSvgHref(tag, val);
  if (got !== expected) {{
    console.error(`MISMATCH for tag=${{tag}} val=${{val}}: got=${{got}} expected=${{expected}}`);
    process.exit(1);
  }}
}}
console.log('ALL_OK');
"""
        run = subprocess.run(['node', '-e', probe], capture_output=True, text=True)
        assert run.returncode == 0 and 'ALL_OK' in run.stdout, run.stderr

    def test_build_node_map_exposes_per_axis_resizable_flags_and_inspector_disables_readonly(self):
        spec = {
            'elements': [
                {'t': 'person', 'id': 'alice', 'x': 40, 'y': 60, 'h': 72, 'text': 'Alice'},
                {'t': 'node', 'preset': 'user', 'id': 'bob', 'x': 180, 'y': 60, 'text': 'Bob'},
                {'t': 'box', 'id': 'api', 'x': 320, 'y': 60, 'w': 140, 'h': 64, 'text': 'API'},
                {'t': 'text', 'id': 'lbl', 'x': 40, 'y': 10, 'text': 'Title'},
                {'t': 'frame', 'id': 'zone', 'title': 'VPC', 'contains': ['api']},
            ],
        }
        nmap = VSTUDIO.build_node_map(spec)
        # Height-only person shapes: resizableW=False, resizableH=True
        assert nmap['alice']['resizableW'] is False
        assert nmap['alice']['resizableH'] is True
        assert nmap['alice']['resizable'] is True

        assert nmap['bob']['resizableW'] is False
        assert nmap['bob']['resizableH'] is True
        assert nmap['bob']['resizable'] is True

        # Standard box: both axes resizable
        assert nmap['api']['resizableW'] is True
        assert nmap['api']['resizableH'] is True

        # Text and auto-fit frame: neither axis resizable
        assert nmap['lbl']['resizableW'] is False and nmap['lbl']['resizableH'] is False
        assert nmap['zone']['resizableW'] is False and nmap['zone']['resizableH'] is False

        # Floating Inspector JS reads resizableW/resizableH and sets disabled + readOnly independently
        html = VSTUDIO.render_studio_html('InspectorAxisCheck')
        assert 'info.resizableW' in html and 'info.resizableH' in html
        assert 'inspW.disabled = !canResizeW' in html
        assert 'inspW.readOnly = !canResizeW' in html
        assert 'inspH.disabled = !canResizeH' in html
        assert 'inspH.readOnly = !canResizeH' in html

    def test_is_allowed_local_origin_port_matching_and_studio_server_enforcement(self, tmp_path):
        # Unit check on _is_allowed_local_origin(origin, server_port=...)
        assert VSTUDIO._is_allowed_local_origin(None, server_port=4321) is True
        assert VSTUDIO._is_allowed_local_origin('http://127.0.0.1:4321', server_port=4321) is True
        assert VSTUDIO._is_allowed_local_origin('http://localhost:4321', server_port=4321) is True
        assert VSTUDIO._is_allowed_local_origin('http://[::1]:4321', server_port=4321) is True
        assert VSTUDIO._is_allowed_local_origin('http://localhost:9999', server_port=4321) is False
        assert VSTUDIO._is_allowed_local_origin('http://127.0.0.1', server_port=4321) is False
        assert VSTUDIO._is_allowed_local_origin('https://evil.example:4321', server_port=4321) is False
        # Without server_port, any valid loopback port remains accepted
        assert VSTUDIO._is_allowed_local_origin('http://localhost:9999') is True

        # Live StudioServer rejects wrong-port localhost Origin & Referer with 403, accepts matching port with 200
        spec_p = tmp_path / 'origin.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 56, 'text': 'API'}]
        }), encoding='utf-8')
        with VSTUDIO.StudioServer(spec_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            p = srv.port
            other_port = p + 1 if p < 65535 else p - 1
            body = json.dumps({'style': 'clean'}).encode('utf-8')

            st_bad_o, _, _ = _raw_http_req(
                p, 'POST', '/api/render',
                {'Origin': f'http://localhost:{other_port}', 'Content-Type': 'application/json', 'Content-Length': str(len(body))},
                body,
            )
            assert st_bad_o == 403

            st_bad_r, _, _ = _raw_http_req(
                p, 'POST', '/api/render',
                {'Referer': f'http://127.0.0.1:{other_port}/', 'Content-Type': 'application/json', 'Content-Length': str(len(body))},
                body,
            )
            assert st_bad_r == 403

            st_ok, _, data = _raw_http_req(
                p, 'POST', '/api/render',
                {'Origin': f'http://127.0.0.1:{p}', 'Content-Type': 'application/json', 'Content-Length': str(len(body))},
                body,
            )
            assert st_ok == 200 and json.loads(data)['style'] == 'clean'


# ═══════════════════════ 5. Medium #8 & Low #2: CLI & Steps-PPTX Edge Cases ═══════════════════════
class TestCliAndStepsPptxEdgeCases:
    def test_visual_diff_out_existing_dir_auto_names_file(self, tmp_path, capsys):
        base_png = _make_png(tmp_path / 'base.png')
        curr_png = _make_png(tmp_path / 'curr.png', mark=True)
        out_dir = tmp_path / 'diffs'
        out_dir.mkdir()

        rc = ve.main(['--visual-diff', str(base_png), str(curr_png), '-o', str(out_dir), '--json'])
        assert rc == 1  # pixel diff exceeds default threshold
        payload = json.loads(capsys.readouterr().out)
        expected = (out_dir / 'base-vs-curr-diff.png').resolve()
        assert payload['diff_image_path'] == str(expected)
        assert expected.is_file()

        # Trailing slash on non-existent dir also auto-creates and names file cleanly
        out_dir2 = tmp_path / 'diffs_trailing'
        rc2 = ve.main(['--visual-diff', str(base_png), str(curr_png), '-o', str(out_dir2) + '/', '--json'])
        assert rc2 == 1
        payload2 = json.loads(capsys.readouterr().out)
        expected2 = (out_dir2 / 'base-vs-curr-diff.png').resolve()
        assert payload2['diff_image_path'] == str(expected2)
        assert expected2.is_file()

    def test_render_steps_pptx_skips_export_cleanly_when_step_fails(self, tmp_path, monkeypatch):
        spec = {
            'title': 'Broken Step Deck',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'A', 'step': 1},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 20, 'w': 100, 'h': 50, 'text': 'B', 'step': 2},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'step': 2},
            ],
        }
        call_n = {'i': 0}

        def _fake_render_spec(_sp, _out, *, name='fig', **_kw):
            call_n['i'] += 1
            if call_n['i'] == 2:
                return {
                    'ok': False, 'name': name, 'elements': 0,
                    'errors': ['simulated render failure'], 'warnings': [], 'svg': '', 'outputs': {},
                }
            return {
                'ok': True, 'name': name, 'elements': 1, 'width': 120.0, 'height': 80.0,
                'errors': [], 'warnings': [],
                'svg': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 80"/>',
                'outputs': {},
            }

        import ve_pptx as vpptx
        export_called = {'called': False}
        monkeypatch.setattr(VR, 'render_spec', _fake_render_spec)
        monkeypatch.setattr(
            vpptx, 'export_from_steps_result',
            lambda *_a, **_k: export_called.__setitem__('called', True),
        )

        res = VSTORY.render_steps(
            spec, tmp_path / 'out', name='faildeck',
            html_deck=False, pptx=True,
            _pages=('exca', 'prev', 'ctx'),
        )
        assert res['ok'] is False
        assert res['pptx'] is None
        assert export_called['called'] is False
        assert res.get('pptx_error')
        assert res.get('errors')

    def test_emit_spec_stdout_with_steps_pptx_does_not_force_dry_run(self, tmp_path, monkeypatch, capsys):
        mmd = tmp_path / 'flow.mmd'
        mmd.write_text('flowchart LR\n  A[Client] --> B[API]\n  B --> C[(DB)]\n', encoding='utf-8')
        seen_render_steps: list[dict] = []

        def _fake_render_steps(spec_dict, out_dir, *, name='diagram', pptx=False, **_kw):
            seen_render_steps.append({'name': name, 'pptx': pptx, 'out_dir': str(out_dir)})
            pptx_p = pathlib.Path(out_dir) / f'{name}-steps.pptx'
            return {
                'ok': True, 'name': name, 'out_dir': str(out_dir), 'step_count': 2,
                'steps': [], 'html_deck': None, 'pptx': str(pptx_p),
                'outputs': {'steps': [], 'html': None, 'pptx': str(pptx_p)},
            }

        monkeypatch.setattr(VSTORY, 'render_steps', _fake_render_steps)
        rc = ve.main([str(mmd), '--from', 'mermaid', '--emit-spec', '-', '--steps-pptx'])
        captured = capsys.readouterr()
        assert rc == 0
        # Spec JSON was emitted cleanly on stdout
        emitted = json.loads(captured.out)
        assert 'elements' in emitted
        # render_steps WAS called (NOT silently dry-run!)
        assert len(seen_render_steps) == 1
        assert seen_render_steps[0]['pptx'] is True

    def test_steps_no_html_pptx_open_opens_pptx_file(self, tmp_path, monkeypatch):
        spec_p = tmp_path / 'deck.json'
        spec_p.write_text(json.dumps({
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'A', 'step': 1},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 20, 'w': 100, 'h': 50, 'text': 'B', 'step': 2},
            ],
        }), encoding='utf-8')
        fake_pptx = tmp_path / 'out' / 'deck-steps.pptx'
        opened: list[list[pathlib.Path]] = []

        monkeypatch.setattr(
            VSTORY, 'render_steps',
            lambda *_a, **_kw: {
                'ok': True, 'name': 'deck', 'out_dir': str(tmp_path / 'out'), 'step_count': 2,
                'steps': [], 'html_deck': None, 'pptx': str(fake_pptx),
                'outputs': {'steps': [], 'html': None, 'pptx': str(fake_pptx)},
            },
        )
        monkeypatch.setattr(VR, 'mo', lambda paths: opened.append(list(paths)))

        rc = ve.main([str(spec_p), '--steps', '--no-steps-html', '--steps-pptx', '--open', '-o', str(tmp_path / 'out')])
        assert rc == 0
        assert opened == [[fake_pptx]]

    def test_watch_mode_runs_post_render_visual_audit(self, tmp_path, monkeypatch):
        spec_p = tmp_path / 'watch.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 56, 'text': 'API'}]
        }), encoding='utf-8')
        out_dir = tmp_path / 'out'
        audit_calls: list[tuple[pathlib.Path, pathlib.Path]] = []

        class _FakeBctx:
            def close(self):
                pass

        class _FakeBrowser:
            def new_context(self, **_kw):
                return _FakeBctx()

            def close(self):
                pass

        class _FakePW:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                pass

        class _FakeEng:
            def _ensure_bundle(self, **_kw):
                pass

        def _fake_ve(_pg, _base, ten, _els, ra, *_a, **_kw):
            _make_png(ra / f'{ten}-light.png')
            _make_png(ra / f'{ten}-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
            return True, '<svg viewBox="0 0 120 80"/>', 120.0

        def _spy_vqa(lp, dp, **_kw):
            audit_calls.append((pathlib.Path(lp), pathlib.Path(dp)))
            return True

        import playwright.sync_api as pw_api
        monkeypatch.setattr(pw_api, 'sync_playwright', lambda: _FakePW())
        monkeypatch.setattr(VR, '_launch', lambda _p: _FakeBrowser())
        monkeypatch.setattr(VR, '_init_browser_pages', lambda *_a, **_k: ('exca', 'prev'))
        monkeypatch.setattr(VR, 've', _fake_ve)
        monkeypatch.setattr(VR, '_run_post_render_visual_audit', _spy_vqa)
        monkeypatch.setattr(ve, '_engine', lambda: _FakeEng())
        # Stop watch loop cleanly on first sleep iteration
        monkeypatch.setattr(VR.time, 'sleep', lambda _s: (_ for _ in ()).throw(KeyboardInterrupt()))

        rc = ve.main([str(spec_p), '-o', str(out_dir), '--watch', '--audit-visual'])
        assert rc == 0
        assert len(audit_calls) == 1
        assert audit_calls[0][0].name == 'watch-light.png'
        assert audit_calls[0][1].name == 'watch-dark.png'


# ═══════════════════════ 6. Low #4 & Low #5: Validation, Timeouts & CAU_TRUC ═══════════════════════
class TestValidationTimeoutsAndCauTruc:
    @pytest.mark.parametrize('field', ['rankGap', 'nodeGap', 'pad'])
    @pytest.mark.parametrize('bad_val', [float('nan'), float('inf'), float('-inf'), -5, -0.1, True, 'not-a-num'])
    def test_parse_layout_config_rejects_invalid_numeric_fields(self, field, bad_val):
        with pytest.raises(ValueError, match=field):
            VAL.parse_layout_config({'mode': 'dag-lr', field: bad_val})

    def test_parse_layout_config_accepts_zero_and_positive_finite(self):
        cfg = VAL.parse_layout_config({'mode': 'dag-auto', 'rankGap': 0, 'nodeGap': 32.5, 'pad': 0})
        assert cfg == {
            'mode': 'dag-auto',
            'rankGap': 0.0,
            'nodeGap': 32.5,
            'pad': 0.0,
            'align': 'center',
            'rankGapExplicit': True,
            'labelAwareGap': None,
        }

    def test_label_aware_gap_in_cau_truc(self):
        assert 'labelAwareGap' in VCORE.CAU_TRUC

    def test_git_show_passes_timeout_and_guards_max_blob_size(self, monkeypatch):
        seen: list[dict] = []

        def _fake_ok(cmd, **kw):
            seen.append({'cmd': cmd, 'kw': kw})
            return subprocess.CompletedProcess(cmd, 0, stdout='{"elements":[]}', stderr='')

        monkeypatch.setattr(VDIFF.subprocess, 'run', _fake_ok)
        out = VDIFF._git_show('HEAD', 'arch.json')
        assert out == '{"elements":[]}'
        assert len(seen) == 1
        assert seen[0]['kw'].get('timeout') == 30
        assert seen[0]['kw'].get('shell') is False

        # TimeoutExpired -> clean ValueError
        def _fake_timeout(cmd, **_kw):
            raise subprocess.TimeoutExpired(cmd, 30)

        monkeypatch.setattr(VDIFF.subprocess, 'run', _fake_timeout)
        with pytest.raises(ValueError, match='timed out'):
            VDIFF._git_show('HEAD', 'arch.json')

        # Oversized blob (> max limit) -> clean ValueError
        monkeypatch.setattr(VDIFF, '_MAX_GIT_BLOB_BYTES', 64)
        monkeypatch.setattr(
            VDIFF.subprocess, 'run',
            lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout='X' * 128, stderr=''),
        )
        with pytest.raises(ValueError, match='maximum blob size'):
            VDIFF._git_show('HEAD', 'arch.json')
