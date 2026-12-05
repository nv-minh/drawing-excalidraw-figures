"""Targeted regression tests for Phase P5 Audit Remediation Track B.

Covers:
  1. High #6 & Low #13 (`scripts/ve_sync_layout.py`):
     - Chained relative drags (`A` fixed, `B` rightOf `A`, `C` rightOf `B` both moved +50px -> no double-counting)
     - Out-of-order relative chains resolved via topological sort
     - Parent dragged +50px while relative child stayed fixed -> compensating `dx=-50`
     - `extends` spec layout sync (resolving base via `base_dir` / `sync_layout_files`, updating child only)
     - Non-finite (`NaN`, `Infinity`, `-Infinity`) Excalidraw coords/dims/points safely ignored
  2. Medium #7 & Medium #9 (SVG sanitization, attribute-only ID prefixing, reduced-motion):
     - `ve_story._prefix_svg_ids` preserves `<text>id="foo" url(#bar)</text>` while prefixing SVG attributes
     - `ve_story.build_steps_html` strips `<script>`, `<svg onload=...>`, `<foreignObject>`, `javascript:`/`data:text/html` hrefs
     - `ve_story.animate_svg` `prefers-reduced-motion: reduce` keeps dimmed opacity on `.ve-anim-flow`/`.ve-anim-pulse`
     - `docs/index.html` `pgParseSafeSvg` inspects `rootEl` + descendants, strips unsafe tags/schemes; `veSvg` checks `r.ok` + `reqSeq` + `pgParseSafeSvg`
     - `ve_studio.py` JS syntax valid via `node --check`, DOM-sanitized SVG insertion & attribute-only `prefixSvgIds`
  3. Medium #10 (`scripts/ve_studio.py`, `scripts/ve_core.py`):
     - `POST /api/save` with a new spec payload immediately re-renders and updates live Studio state
     - Recursive `extends` escaping `root_dir`/`base_dir` blocked by `ve_core.nap(..., root_dir=...)` and Studio HTTP + compile paths
  4. Medium #8, Low #15, Low #16, Critical #2 (`scripts/ve_render.py`, `scripts/ve.py`, `scripts/ve_autofix.py`, `scripts/ve_core.py`):
     - `--fix` on broken/non-compiling spec sets `compile_error`, exits 1, and does NOT write `.fixed.json`
     - `--diff` / `--diff-git` combined with `--watch` rejected cleanly with non-zero exit code
     - `--emit-spec -` with render or `--steps` keeps `stdout` pure parseable JSON
     - `--steps --lang` preserves translated element text and step titles
     - `--daemon` with `elapsed_ms`, `--diff`, `animate` forwarding, and multi-spec `--page *.pdf` fallback
     - `ve.main(["--help"])` and `ve_render.main(["--help"])` accept explicit `argv` without mutating `sys.argv`
     - `ve_core.INSTALL` safe fallback when `requirements.txt` is absent
"""
from __future__ import annotations

import copy
import json
import math
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
for _p in (str(SCRIPTS), str(ROOT / 'engine')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ve  # noqa: E402
import ve_autofix as VAF  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_daemon as VDAEMON  # noqa: E402
import ve_lint as VLINT  # noqa: E402
import ve_render as VRENDER  # noqa: E402
import ve_story as VSTORY  # noqa: E402
import ve_studio as VSTUDIO  # noqa: E402
import ve_sync_layout as VSYNC  # noqa: E402

DOCS_HTML = ROOT / 'docs' / 'index.html'


def _compile_excalidraw_doc(spec: dict, *, base_dir: pathlib.Path | None = None) -> dict:
    """Compile a spec (including optional `extends`) into an Excalidraw v2 document without Chromium."""
    if spec.get('extends') and base_dir is not None:
        els = VCORE.nap(base_dir / '_inline_.json', preloaded=spec)
    else:
        els = copy.deepcopy(spec['elements'])
    ctx = VCORE.RenderContext.from_spec(spec, base_dir=base_dir)
    sk, raw, hinh, lint_arrows, _goc = VCORE.dung(els, ctx=ctx)
    conv = VLINT._synth_conv(sk, raw)
    arrow_id_map = {idx: item[4].get('_el_id') for idx, item in enumerate(lint_arrows)}
    exca_els = VCONN.attach_excalidraw_editability(conv, hinh, lint_arrows, arrow_id_map)
    return {'type': 'excalidraw', 'version': 2, 'elements': exca_els, 'appState': {}, 'files': {}}


def _run_ve(args: list[str], *, cwd: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / 've.py'), *args],
        cwd=str(cwd) if cwd is not None else str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _http_get_json(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode('utf-8'))


def _http_post_json(url: str, body: dict) -> tuple[int, dict]:
    data = json.dumps(body).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST', headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode('utf-8'))


# ═══════════════════════════ 1. VE_SYNC_LAYOUT FIXES (HIGH #6 & LOW #13) ═══════════════════════════
class TestSyncLayoutAuditFixes:
    def test_chained_relative_drag_avoids_double_counting(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 120, 'h': 60, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 60, 'w': 120, 'h': 60, 'text': 'B'},
                {'t': 'box', 'id': 'c', 'rightOf': 'b', 'gap': 60, 'w': 120, 'h': 60, 'text': 'C'},
            ],
        }
        exca = _compile_excalidraw_doc(spec)
        # Keep A fixed; drag BOTH B and C by +50px in X
        for el in exca['elements']:
            if el.get('id') in ('b', 'c'):
                el['x'] += 50

        res = VSYNC.sync_layout_from_excalidraw(spec, exca)
        assert res.changed is True
        by_id = {e['id']: e for e in res.spec['elements']}
        assert by_id['a']['x'] == 20
        assert by_id['b'].get('dx') == 50
        assert 'dx' not in by_id['c'], f'C must NOT double-count B shift: {by_id["c"]}'

        # Re-compile and confirm exact target canvas coordinates (A=20, B=250, C=430)
        _, _, hinh, _, _ = VCORE.dung(res.spec['elements'], ctx=VCORE.RenderContext.from_spec(res.spec))
        assert hinh['a']['x'] == pytest.approx(20.0, abs=0.5)
        assert hinh['b']['x'] == pytest.approx(250.0, abs=0.5)
        assert hinh['c']['x'] == pytest.approx(430.0, abs=0.5)

    def test_out_of_order_relative_chain_topo_sorted(self):
        # C is declared BEFORE B in spec['elements'], yet depends on B via rightOf
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'c', 'rightOf': 'b', 'gap': 40, 'w': 100, 'h': 50, 'text': 'C'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 40, 'w': 100, 'h': 50, 'text': 'B'},
            ],
        }
        exca = _compile_excalidraw_doc(spec)
        for el in exca['elements']:
            if el.get('id') in ('b', 'c'):
                el['x'] += 60

        res = VSYNC.sync_layout_from_excalidraw(spec, exca)
        by_id = {e['id']: e for e in res.spec['elements']}
        assert by_id['b'].get('dx') == 60
        assert 'dx' not in by_id['c']

    def test_parent_dragged_while_relative_child_stayed_fixed_compensates_child(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 120, 'h': 60, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 60, 'w': 120, 'h': 60, 'text': 'B'},
                {'t': 'box', 'id': 'c', 'rightOf': 'b', 'gap': 60, 'w': 120, 'h': 60, 'text': 'C'},
            ],
        }
        exca = _compile_excalidraw_doc(spec)
        # Drag ONLY A by +50px; B and C remain at their original Excalidraw positions (200 and 380)
        for el in exca['elements']:
            if el.get('id') == 'a':
                el['x'] += 50

        res = VSYNC.sync_layout_from_excalidraw(spec, exca)
        assert res.changed is True
        by_id = {e['id']: e for e in res.spec['elements']}
        assert by_id['a']['x'] == 70
        assert by_id['b'].get('dx') == -50
        # Because B is compensated back to 200, C (rightOf: B) stays at 380 without extra dx!
        assert 'dx' not in by_id['c']

        _, _, hinh, _, _ = VCORE.dung(res.spec['elements'], ctx=VCORE.RenderContext.from_spec(res.spec))
        assert hinh['a']['x'] == pytest.approx(70.0, abs=0.5)
        assert hinh['b']['x'] == pytest.approx(200.0, abs=0.5)
        assert hinh['c']['x'] == pytest.approx(380.0, abs=0.5)

    def test_extends_spec_layout_sync_updates_only_child(self, tmp_path):
        base_spec = {
            'elements': [
                {'t': 'box', 'id': 'base_a', 'x': 20, 'y': 40, 'w': 120, 'h': 60, 'text': 'Base'},
            ],
        }
        child_spec = {
            'extends': 'base.json',
            'elements': [
                {'t': 'box', 'id': 'child_b', 'rightOf': 'base_a', 'gap': 60, 'w': 120, 'h': 60, 'text': 'Child'},
                {'t': 'box', 'id': 'child_c', 'rightOf': 'child_b', 'gap': 60, 'w': 120, 'h': 60, 'text': 'Grandchild'},
            ],
        }
        base_p = tmp_path / 'base.json'
        child_p = tmp_path / 'child.json'
        exca_p = tmp_path / 'child.excalidraw'
        base_p.write_text(json.dumps(base_spec, indent=2), encoding='utf-8')
        child_p.write_text(json.dumps(child_spec, indent=2), encoding='utf-8')

        exca = _compile_excalidraw_doc(child_spec, base_dir=tmp_path)
        for el in exca['elements']:
            if el.get('id') in ('child_b', 'child_c'):
                el['x'] += 40
                el['y'] += 25
        exca_p.write_text(json.dumps(exca), encoding='utf-8')

        out_p = tmp_path / 'child.synced.json'
        res = VSYNC.sync_layout_files(child_p, exca_p, output=out_p)
        assert res.changed is True
        assert res.spec['extends'] == 'base.json'
        # Base file is untouched and child spec only contains its own 2 elements
        assert len(res.spec['elements']) == 2
        assert json.loads(base_p.read_text(encoding='utf-8')) == base_spec

        by_id = {e['id']: e for e in res.spec['elements']}
        assert by_id['child_b'].get('dx') == 40
        assert by_id['child_b'].get('dy') == 25
        # Chained child_c moved along with child_b -> zero double-counting!
        assert 'dx' not in by_id['child_c']
        assert 'dy' not in by_id['child_c']

    def test_el_bbox_rejects_nan_and_infinity_without_crashing(self):
        assert VSYNC._el_bbox({'x': float('nan'), 'y': 0, 'width': 10, 'height': 10}) is None
        assert VSYNC._el_bbox({'x': 0, 'y': float('inf'), 'width': 10, 'height': 10}) is None
        assert VSYNC._el_bbox({'x': 0, 'y': 0, 'width': float('-inf'), 'height': 10}) is None
        assert VSYNC._el_bbox({'x': 0, 'y': 0, 'width': 10, 'height': 'NaN'}) is None
        assert VSYNC._el_bbox({'x': 10, 'y': 20, 'points': [[0, 0], [float('nan'), 5]]}) is None
        assert VSYNC._el_bbox({'x': 10, 'y': 20, 'points': [[0, 0], [5, float('inf')]]}) is None
        assert VSYNC._el_bbox({'x': 10, 'y': 20, 'width': 30, 'height': 40}) == (10.0, 20.0, 30.0, 40.0)

        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 120, 'h': 60, 'text': 'A'},
            ],
        }
        bad_exca = {
            'type': 'excalidraw',
            'version': 2,
            'elements': [
                {'id': 'a', 'type': 'rectangle', 'x': float('nan'), 'y': 40, 'width': 120, 'height': 60, 'isDeleted': False},
            ],
        }
        res = VSYNC.sync_layout_from_excalidraw(spec, bad_exca)
        assert res.changed is False
        assert res.unmatched_spec_ids == ['a']


# ═══════════════════════════ 2. SVG SANITIZATION, ID PREFIXING & REDUCED MOTION ═══════════════════════════
class TestSvgSanitizationAndStoryFixes:
    def test_prefix_svg_ids_modifies_attributes_only_and_preserves_text_content(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<defs><mask id="m1"><rect width="10" height="10"/></mask><symbol id="sym1"/></defs>'
            '<g mask="url(#m1)" clip-path="url(#cp1)" style="fill: url(#grad1); filter: url(\'#flt1\')">'
            '<use href="#sym1" xlink:href="#sym1"/>'
            '<text>id="foo" url(#bar) href="#baz"</text>'
            '</g></svg>'
        )
        out = VSTORY._prefix_svg_ids(svg, 's1-')
        root = ET.fromstring(out)
        ns = '{http://www.w3.org/2000/svg}'
        xns = '{http://www.w3.org/1999/xlink}'

        mask = root.find(f'.//{ns}mask')
        assert mask is not None and mask.attrib['id'] == 's1-m1'
        sym = root.find(f'.//{ns}symbol')
        assert sym is not None and sym.attrib['id'] == 's1-sym1'
        g = root.find(f'.//{ns}g')
        assert g is not None
        assert g.attrib['mask'] == 'url(#s1-m1)'
        assert g.attrib['clip-path'] == 'url(#s1-cp1)'
        assert 'url(#s1-grad1)' in g.attrib['style']
        assert "url('#s1-flt1')" in g.attrib['style']
        use = root.find(f'.//{ns}use')
        assert use is not None
        assert use.attrib['href'] == '#s1-sym1'
        assert use.attrib[f'{xns}href'] == '#s1-sym1'

        # Literal text character data MUST remain completely untouched!
        txt = root.find(f'.//{ns}text')
        assert txt is not None and txt.text == 'id="foo" url(#bar) href="#baz"'

    def test_build_steps_html_sanitizes_malicious_svg_payloads(self):
        dirty_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" onload="alert(1)">'
            '<script>alert("xss")</script>'
            '<foreignObject><div>evil</div></foreignObject>'
            '<iframe src="https://evil.example"/>'
            '<animate attributeName="x" from="0" to="10"/>'
            '<a href="javascript:alert(2)" onclick="alert(3)"><rect width="10" height="10"/></a>'
            '<use xlink:href="JavaScript:alert(4)"/>'
            '<image href="data:text/html,&lt;script&gt;alert(5)&lt;/script&gt;"/>'
            '<image href="data:image/png;base64,AAAA"/>'
            '<text>safe label</text>'
            '</svg>'
        )
        html_doc = VSTORY.build_steps_html(
            [{'step': 1, 'title': 'Slide 1', 'subtitle': 'Step 1 / 1', 'svg': dirty_svg}],
            title='Safe Deck',
            inline_fonts=False,
        )
        # Extract the <section class="ve-slide ...">...</section> block
        m = re.search(r'<section class="ve-slide[^>]*>(.*?)</section>', html_doc, re.S)
        assert m is not None
        slide_body = m.group(1)
        low = slide_body.lower()
        assert '<script' not in low
        assert 'foreignobject' not in low
        assert '<iframe' not in low
        assert '<animate' not in low
        assert 'onload=' not in low
        assert 'onclick=' not in low
        assert 'javascript:' not in low
        assert 'data:text/html' not in low
        # Safe data:image/ and text preserved
        assert 'data:image/png;base64,AAAA' in slide_body
        assert 'safe label' in slide_body

        # Non-SVG root XML like raw <script> must be dropped completely
        html_non_svg = VSTORY.build_steps_html(
            [{'step': 1, 'title': 'S1', 'subtitle': 'S1', 'svg': '<script>evil()</script>'}],
            inline_fonts=False,
        )
        m2 = re.search(r'<section class="ve-slide[^>]*>(.*?)</section>', html_non_svg, re.S)
        assert m2 is not None and '<script' not in m2.group(1).lower()

    def test_animate_svg_reduced_motion_preserves_dimmed_opacity_on_flow_and_pulse(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
            '<g opacity="0.35"><path d="M10 50 L190 50" stroke="var(--ink)" fill="none"/></g>'
            '</svg>'
        )
        for mode in ('flow', 'pulse', 'steps'):
            out = VSTORY.animate_svg(svg, mode=mode)
            m_red = re.search(r'@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{(.*?)\n\}', out, re.S)
            assert m_red is not None, f'missing reduce block for mode={mode}'
            block = m_red.group(1)
            # Flow and pulse MUST NOT force opacity: 1 !important
            m_fp = re.search(r'\.ve-anim-flow\s*,\s*\.ve-anim-pulse\s*\{([^}]*)\}', block)
            assert m_fp is not None
            assert 'animation: none !important' in m_fp.group(1)
            assert 'opacity' not in m_fp.group(1)
            # Step reveal MUST still force opacity: 1 !important
            m_st = re.search(r'\.ve-anim-step\s*\{([^}]*)\}', block)
            assert m_st is not None
            assert 'animation: none !important' in m_st.group(1)
            assert 'opacity: 1 !important' in m_st.group(1)

    def test_docs_index_html_safe_svg_sanitization_and_hero_guard(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        # pgParseSafeSvg inspects BOTH rootEl and descendants, strips active tags and bad URI schemes
        assert '[rootEl, ...rootEl.querySelectorAll("*")]' in html
        for tag in ('script', 'foreignObject', 'iframe', 'object', 'embed', 'animate', 'set',
                    'animateTransform', 'animateMotion', 'handler'):
            assert tag in html
        assert 'javascript:' in html and 'vbscript:' in html and 'data:text/html' in html
        assert 'data:image/' in html

        # veSvg checks r.ok, guards stale async fetches with reqSeq, and uses pgParseSafeSvg (no raw box.innerHTML)
        m_ve = re.search(r'async function veSvg\b.*?\n\}', html, re.S)
        assert m_ve is not None
        ve_fn = m_ve.group(0)
        assert 'if (!r.ok) return;' in ve_fn
        assert 'pgParseSafeSvg(' in ve_fn
        assert 'reqSeq' in ve_fn
        assert 'innerHTML' not in ve_fn

        # All embedded JS blocks in docs/index.html are valid syntax
        scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', html, re.S)
        assert scripts
        for js in scripts:
            with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
                f.write(js)
                p = pathlib.Path(f.name)
            try:
                r = subprocess.run(['node', '--check', str(p)], capture_output=True, text=True)
                assert r.returncode == 0, f'docs/index.html JS syntax error: {r.stderr}'
            finally:
                p.unlink(missing_ok=True)


# ═══════════════════════════ 3. STUDIO SAVE SYNC, JS SAFETY & EXTENDS CONFINEMENT ═══════════════════════════
class TestStudioAndCoreSecurityFixes:
    def test_studio_js_valid_and_sanitizes_svg_without_raw_innerhtml_or_text_regex(self):
        html = VSTUDIO.render_studio_html('AuditCheck')
        scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', html, re.S)
        assert len(scripts) == 1
        js = scripts[0]

        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
            f.write(js)
            p = pathlib.Path(f.name)
        try:
            r = subprocess.run(['node', '--check', str(p)], capture_output=True, text=True)
            assert r.returncode == 0, f'Studio JS syntax error: {r.stderr}'
        finally:
            p.unlink(missing_ok=True)

        assert 'DOMParser().parseFromString' in js
        assert "'image/svg+xml'" in js
        assert 'host.innerHTML =' not in js
        assert 'hostDark.innerHTML =' not in js
        assert 'parseSafeSvg(' in js
        assert 'prefixSvgIds(' in js
        assert 'javascript:' in js and 'vbscript:' in js and 'data:text/html' in js

    def test_studio_post_save_syncs_live_preview_state_immediately(self, tmp_path):
        spec_p = tmp_path / 'live.json'
        init_spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 120, 'h': 60, 'text': 'Original'},
            ],
        }
        spec_p.write_text(json.dumps(init_spec, indent=2), encoding='utf-8')

        with VSTUDIO.StudioServer(spec_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')
            st0, state0 = _http_get_json(f'{base}/api/state')
            assert st0 == 200
            v0 = state0['version']
            assert set(state0['node_map'].keys()) == {'a'}

            updated_spec = {
                'elements': [
                    {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 120, 'h': 60, 'text': 'Updated'},
                    {'t': 'box', 'id': 'b', 'x': 240, 'y': 40, 'w': 120, 'h': 60, 'text': 'Added'},
                ],
            }
            st_sv, sv = _http_post_json(f'{base}/api/save', {'spec': updated_spec})
            assert st_sv == 200 and sv['ok'] is True
            assert sv['version'] > v0
            assert set(sv['state']['node_map'].keys()) == {'a', 'b'}

            # Subsequent GET /api/state reflects the saved spec immediately
            st1, state1 = _http_get_json(f'{base}/api/state')
            assert st1 == 200
            assert state1['version'] == sv['version']
            assert set(state1['node_map'].keys()) == {'a', 'b'}
            assert state1['node_map']['a']['label'] == 'Updated'

            # Disk also has the saved spec
            on_disk = json.loads(spec_p.read_text(encoding='utf-8'))
            assert len(on_disk['elements']) == 2

    def test_recursive_extends_escape_blocked_by_nap_and_studio(self, tmp_path):
        secret_dir = tmp_path / 'outside'
        work_dir = tmp_path / 'workspace'
        sub_dir = work_dir / 'sub'
        secret_dir.mkdir()
        sub_dir.mkdir(parents=True)

        secret_p = secret_dir / 'secret.json'
        secret_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'sec', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'TOP_SECRET'}],
        }), encoding='utf-8')

        # mid.json lives inside workspace/sub, but chains extends ../../outside/secret.json!
        mid_p = sub_dir / 'mid.json'
        mid_p.write_text(json.dumps({
            'extends': '../../outside/secret.json',
            'elements': [{'t': 'box', 'id': 'mid', 'x': 150, 'y': 0, 'w': 100, 'h': 50, 'text': 'Mid'}],
        }), encoding='utf-8')

        child_spec = {
            'extends': 'sub/mid.json',
            'elements': [{'t': 'box', 'id': 'top', 'x': 300, 'y': 0, 'w': 100, 'h': 50, 'text': 'Top'}],
        }
        child_p = work_dir / 'child.json'
        child_p.write_text(json.dumps(child_spec), encoding='utf-8')

        # 1. ve_core.nap without root_dir preserves legacy behavior
        els_unconfined = VCORE.nap(child_p)
        assert els_unconfined

        # 2. ve_core.nap WITH root_dir=work_dir blocks the nested escape!
        with pytest.raises(VCORE.Loi, match='escapes allowed root directory'):
            VCORE.nap(child_p, root_dir=work_dir)

        # 3. Studio HTTP /api/render and /api/save reject chained extends escape with 400
        safe_spec = {
            'elements': [{'t': 'box', 'id': 'ok', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'OK'}],
        }
        safe_p = work_dir / 'safe.json'
        safe_p.write_text(json.dumps(safe_spec), encoding='utf-8')
        with VSTUDIO.StudioServer(safe_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv:
            base = srv.url.rstrip('/')
            st_r, err_r = _http_post_json(f'{base}/api/render', {'spec': child_spec})
            assert st_r == 400 and err_r['ok'] is False
            st_s, err_s = _http_post_json(f'{base}/api/save', {'spec': child_spec})
            assert st_s == 400 and err_s['ok'] is False

        # 4. Even starting Studio directly on child.json fails compile safely with root_dir confinement
        with VSTUDIO.StudioServer(child_p, host='127.0.0.1', port=0, dry_run=True, watch=False) as srv_child:
            st_c, state_c = _http_get_json(f'{srv_child.url.rstrip("/")}/api/state')
            assert st_c == 200
            assert state_c['ok'] is False
            assert any('escapes allowed root directory' in e for e in state_c['errors'])
            assert 'sec' not in state_c['node_map']


# ═══════════════════════════ 4. CLI, AUTOFIX, DAEMON & CORE FIXES (MEDIUM #8, LOW #15/#16) ═══════════════════════════
class TestCliCoreAuditFixes:
    def test_fix_compile_error_exits_1_and_does_not_write_fixed_json(self, tmp_path):
        # Valid JSON, but fails ve_core.dung() with Loi (arrow references missing nodes)
        broken_spec = {
            'elements': [
                {'t': 'arrow', 'from': 'missing_a', 'to': 'missing_b', 'text': 'broken'},
            ],
        }
        src_p = tmp_path / 'broken.json'
        src_p.write_text(json.dumps(broken_spec, indent=2), encoding='utf-8')
        fixed_p = tmp_path / 'broken.fixed.json'

        # Programmatic check
        af_res = VAF.autofix_file(src_p, output=fixed_p)
        assert af_res.compile_error is not None
        assert not fixed_p.exists()

        # CLI check
        r = _run_ve([str(src_p), '--fix', '--json'])
        assert r.returncode == 1
        payload = json.loads(r.stdout)
        assert payload['ok'] is False
        assert payload['output'] is None
        assert payload['compile_error']
        assert not fixed_p.exists()

    def test_diff_and_diff_git_reject_watch(self, tmp_path):
        a = tmp_path / 'a.json'
        b = tmp_path / 'b.json'
        spec = {'elements': [{'t': 'box', 'id': 'x', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'X'}]}
        a.write_text(json.dumps(spec), encoding='utf-8')
        b.write_text(json.dumps(spec), encoding='utf-8')

        r1 = _run_ve(['--diff', str(a), str(b), '--watch'])
        assert r1.returncode != 0
        assert '--watch' in r1.stderr

        r2 = _run_ve(['--diff-git', 'HEAD~1..HEAD:examples/01-request-flow.json', '--watch'])
        assert r2.returncode != 0
        assert '--watch' in r2.stderr

    def test_emit_spec_stdout_purity_on_render_and_steps(self, tmp_path, monkeypatch, capsys):
        mmd = tmp_path / 'flow.mmd'
        mmd.write_text('flowchart LR\n  A[Client] --> B[API]\n  B --> C[DB]\n', encoding='utf-8')

        # 1. --from mermaid --emit-spec - --steps --dry-run keeps stdout 100% parseable JSON
        r_steps = _run_ve([str(mmd), '--from', 'mermaid', '--emit-spec', '-', '--steps', '--dry-run'])
        assert r_steps.returncode == 0, r_steps.stderr
        parsed_steps = json.loads(r_steps.stdout)
        assert isinstance(parsed_steps, dict) and 'elements' in parsed_steps
        assert 'steps validated' in r_steps.stderr

        # 2. --from mermaid --emit-spec - --out <dir> --daemon routes status to stderr, stdout is pure JSON
        out_dir = tmp_path / 'out'
        svg_file = out_dir / 'flow.svg'

        def _fake_daemon(*_a, **kw):
            out_dir.mkdir(parents=True, exist_ok=True)
            svg_file.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"/>', encoding='utf-8')
            return {
                'ok': True, 'elements': 3, 'width': 100.0, 'height': 50.0,
                'scale': 1.0, 'smallestText': 16, 'elapsed_ms': 19.5,
                'errors': [], 'warnings': [], 'outputs': {'svg': str(svg_file)},
            }

        monkeypatch.setattr(VDAEMON, 'render_via_daemon', _fake_daemon)
        co, specs = VRENDER.doc_co([str(mmd), '--from', 'mermaid', '--emit-spec', '-', '--out', str(out_dir), '--daemon', '--svg-only'])
        rc = VRENDER.chay(co, specs)
        cap = capsys.readouterr()
        assert rc == 0
        parsed_render = json.loads(cap.out)
        assert isinstance(parsed_render, dict) and 'elements' in parsed_render
        assert '(19.5ms daemon)' in cap.err

    def test_steps_with_lang_preserves_translated_text(self, tmp_path):
        spec = {
            'title': 'Luồng xử lý',
            'elements': [
                {'t': 'box', 'id': 'c', 'x': 20, 'y': 40, 'w': 120, 'h': 56, 'text': 'Khách hàng'},
                {'t': 'box', 'id': 's', 'x': 240, 'y': 40, 'w': 120, 'h': 56, 'text': 'Máy chủ'},
                {'t': 'box', 'id': 'd', 'x': 460, 'y': 40, 'w': 120, 'h': 56, 'text': 'Cơ sở dữ liệu'},
                {'t': 'arrow', 'from': 'c', 'to': 's', 'text': '① Gửi yêu cầu'},
                {'t': 'arrow', 'from': 's', 'to': 'd', 'text': '② Truy vấn SQL'},
            ],
        }
        labels = {
            'Khách hàng': 'Customer',
            'Máy chủ': 'Backend API',
            'Cơ sở dữ liệu': 'Database',
            '① Gửi yêu cầu': '① Send request',
            '② Truy vấn SQL': '② Run SQL query',
        }
        sp = tmp_path / 'flow.json'
        sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding='utf-8')
        (tmp_path / 'flow.en.labels.json').write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding='utf-8')

        r = _run_ve([str(sp), '--steps', '--lang', 'en', '--dry-run', '--json'])
        assert r.returncode == 0, r.stderr
        data = json.loads(r.stdout)
        assert data['ok'] is True
        assert data['stepCount'] == 2
        titles = [s['title'] for s in data['steps']]
        assert titles == ['Send request', 'Run SQL query']

    def test_daemon_diff_summary_elapsed_ms_animate_and_multi_pdf_fallback(self, tmp_path, monkeypatch, capsys):
        a = tmp_path / 'v1.json'
        b = tmp_path / 'v2.json'
        a.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'api', 'x': 20, 'y': 40, 'w': 120, 'h': 56, 'text': 'API'}],
        }), encoding='utf-8')
        b.write_text(json.dumps({
            'elements': [
                {'t': 'box', 'id': 'api', 'x': 20, 'y': 40, 'w': 120, 'h': 56, 'text': 'API'},
                {'t': 'box', 'id': 'db', 'x': 220, 'y': 40, 'w': 120, 'h': 56, 'text': 'DB'},
                {'t': 'arrow', 'from': 'api', 'to': 'db'},
            ],
        }), encoding='utf-8')

        seen_kwargs = []
        svg_p = tmp_path / 'v1-vs-v2-diff.svg'

        def _fake_daemon(_spec_arg, **kw):
            seen_kwargs.append(kw)
            svg_p.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
                '<g><path d="M10 25 L90 25" stroke="var(--ink)" fill="none"/></g></svg>',
                encoding='utf-8',
            )
            return {
                'ok': True, 'elements': 3, 'width': 200.0, 'height': 80.0,
                'scale': 1.0, 'smallestText': 16, 'elapsed_ms': 14.2,
                'errors': [], 'warnings': [], 'outputs': {'svg': str(svg_p)},
            }

        monkeypatch.setattr(VDAEMON, 'render_via_daemon', _fake_daemon)

        # 1. --daemon + --diff + --animate + --json forwards animate & attaches diffSummary + markdown
        co, specs = VRENDER.doc_co(['--diff', str(a), str(b), '--daemon', '--animate', 'pulse', '--svg-only', '--json'])
        rc = VRENDER.chay(co, specs)
        out = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert seen_kwargs[-1].get('animate') == 'pulse'
        assert 'diffSummary' in out[0] and 'markdown' in out[0]
        assert out[0]['diffSummary']['hasChanges'] is True
        assert out[0]['diffSummary']['nodes']['added'] == 1

        # 2. --daemon + --diff text mode prints elapsed_ms AND diff headline
        co_txt, specs_txt = VRENDER.doc_co(['--diff', str(a), str(b), '--daemon', '--svg-only'])
        rc_txt = VRENDER.chay(co_txt, specs_txt)
        txt_out = capsys.readouterr().out
        assert rc_txt == 0
        assert '(14.2ms daemon)' in txt_out
        assert '• diff:' in txt_out

        # 3. --daemon + multi-spec --page *.pdf returns handled=False with stderr fallback notice (never silently skips PDF!)
        job_a = VRENDER._prepare_spec(a, {}, None, None, None, False)
        job_b = VRENDER._prepare_spec(b, {}, None, None, None, False)
        handled, rc_pdf = VRENDER._render_via_daemon_batch(
            [(a, tmp_path, 'v1', job_a), (b, tmp_path, 'v2', job_b)],
            {'--page': str(tmp_path / 'bundle.pdf')},
            None, None, None, 1.0, True, False, False, [], {}, 300.0, None, None,
        )
        cap_pdf = capsys.readouterr()
        assert handled is False and rc_pdf == 0
        assert 'falling back to direct render' in cap_pdf.err

    def test_ve_main_and_ve_render_main_accept_argv_without_mutating_sys_argv(self, capsys):
        orig_argv = list(sys.argv)
        rc1 = ve.main(['--help'])
        out1 = capsys.readouterr().out
        assert rc1 == 0 and 'Excalidraw' in out1
        assert sys.argv == orig_argv

        rc2 = VRENDER.main(['--help'])
        out2 = capsys.readouterr().out
        assert rc2 == 0 and out2.strip()
        assert sys.argv == orig_argv

    def test_render_spec_rejects_invalid_animate_cleanly_and_install_hint_safe(self, tmp_path):
        spec = {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'}]}
        rec = VRENDER.render_spec(spec, tmp_path, dry_run=True, animate='invalid-mode')
        assert rec['ok'] is False
        assert any('--animate' in e for e in rec['errors'])
        assert 'playwright install chromium' in VCORE.INSTALL
