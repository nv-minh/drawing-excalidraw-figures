"""Phase P11 tests — 2.5D collision-free isometric placement, lint blind-spot closure,
m_k8s replicas clearance, autofix crossing repair, LLM/MCP/SVG token budgets, and Visual QA speedups.
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))

import excalidraw as ENG  # noqa: E402
import mcp_server  # noqa: E402
import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_autofix as VAF  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_isometric as VISO  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_render as VR  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_visual_qa as VQA  # noqa: E402


def test_isoscene_zero_overlaps_on_54_and_dense_3x3_grid():
    # 1. Example 54 must pass strict lint with zero label/prism/icon/arrow overlaps
    p54 = ROOT / 'examples' / '54-isometric-cloudcraft-vpc.json'
    spec54 = json.loads(p54.read_text(encoding='utf-8'))
    ctx = VCORE.RenderContext.from_spec(spec54)
    sk, raw, hinh, lint_arrows, goc = VCORE.dung(spec54['elements'], ctx=ctx)
    conv = VL._synth_conv(sk, raw)
    cung, nhac = VL.soat(conv, hinh, lint_arrows, goc, sk, spec54['strategy'], spec_raw=spec54['elements'], ctx=ctx)
    assert cung == [] and nhac == [], f'54 lint issues: errs={cung} warns={nhac}'

    # 2. Dense 3x3 single-plane stress test (9 adjacent cubes!) must place all 9 labels with 0 prism/icon overlaps
    dense_nodes = [
        {'id': f'n{r}_{c}', 'plane': 'p0', 'col': c, 'row': r, 'label': f'Svc {r}-{c}', 'preset': 'aws-lambda'}
        for r in range(3) for c in range(3)
    ]
    dense_spec = {
        'strategy': 'architecture',
        'style': 'polished',
        'elements': [{
            't': 'isoscene', 'id': 'iso', 'x': 20, 'y': 20,
            'planes': [{'id': 'p0', 'label': 'Dense Mesh', 'cols': 3, 'rows': 3, 'color': 'l4'}],
            'nodes': dense_nodes,
            'edges': [{'from': 'n0_0', 'to': 'n0_1'}, {'from': 'n0_1', 'to': 'n1_1'}, {'from': 'n1_1', 'to': 'n2_2'}],
        }],
    }
    ctx_d = VCORE.RenderContext.from_spec(dense_spec)
    sk_d, raw_d, hinh_d, la_d, goc_d = VCORE.dung(dense_spec['elements'], ctx=ctx_d)
    conv_d = VL._synth_conv(sk_d, raw_d)
    cung_d, nhac_d = VL.soat(conv_d, hinh_d, la_d, goc_d, sk_d, 'architecture', spec_raw=dense_spec['elements'], ctx=ctx_d)
    vis_warns = [w for w in nhac_d if 'overlaps icon' in w or 'overlaps 2.5D prism' in w]
    assert cung_d == [], f'Dense 3x3 hard errors: {cung_d}'
    assert vis_warns == [], f'Dense 3x3 visual overlap warnings: {vis_warns}'


def test_lint_closes_visual_overlap_label_pill_arrow_and_diagonal_parallel_blind_spots():
    # 1. Synthetic arrow running straight through a ~gly~nlab_ pill + diagonal colinear overlap
    conv = [
        {'id': 'iso~gly~nlab_a', 'type': 'rectangle', 'x': 100.0, 'y': 100.0, 'width': 80.0, 'height': 26.0,
         'strokeColor': '#1f2328', 'backgroundColor': '#f6f8fa', 'fillStyle': 'solid'},
        {'id': 'txt_a', 'type': 'text', 'containerId': 'iso~gly~nlab_a', 'x': 110.0, 'y': 104.0,
         'width': 60.0, 'height': 18.0, 'text': 'AWS WAF', 'fontSize': 12, 'strokeColor': '#1f2328'},
        {'id': 'iso~n~b~ico~img', 'type': 'image', 'x': 115.0, 'y': 102.0, 'width': 28.0, 'height': 28.0},
        {'id': 'ar_hit', 'type': 'arrow', 'x': 50.0, 'y': 113.0, 'width': 200.0, 'height': 0.0,
         'points': [[0.0, 0.0], [200.0, 0.0]], 'strokeColor': '#1f2328', 'endArrowhead': 'arrow'},
    ]
    lint_arrows = [
        (None, None, [(0.0, 0.0), (100.0, 50.0)], 1, {'t': 'arrow', '_el_id': 'd1'}),
        (None, None, [(20.0, 12.0), (120.0, 62.0)], 1, {'t': 'arrow', '_el_id': 'd2'}),
    ]
    diags: list[VL.Diagnostic] = []
    _cung, nhac = VL.soat(conv, {}, lint_arrows, [], [], None, diagnostics_out=diags)
    codes = {d.code for d in diags}
    assert 'LABEL_COLLISION' in codes, f'Expected icon overlap warning, got {nhac}'
    assert 'ARROW_CROSS_TEXT' in codes, f'Expected arrow-through-nlab pill warning, got {nhac}'
    assert 'ARROW_PARALLEL_OVERLAP' in codes, f'Expected diagonal parallel overlap warning, got {nhac}'


def test_k8s_replicas_sub_clearance_and_autofix_resolves_arrow_crossing():
    # 1. m_k8s with replicas + sub has zero overlap between sub text box and x3 pill
    spec_k8s = {
        'strategy': 'architecture',
        'elements': [
            {'t': 'k8s', 'id': 'ord', 'kind': 'deployment', 'x': 40, 'y': 40, 'w': 156, 'h': 74,
             'text': 'Order Svc', 'sub': 'gRPC :8080', 'replicas': 3, 'color': 'l4'},
        ],
    }
    ctx = VCORE.RenderContext.from_spec(spec_k8s)
    sk, raw, hinh, la, goc = VCORE.dung(spec_k8s['elements'], ctx=ctx)
    sub_box = next(e for e in sk if (e.get('label') or {}).get('text') == 'gRPC :8080')
    rep_box = next(e for e in sk if e.get('id') == 'ord~gly~rep')
    assert sub_box['y'] + sub_box['height'] <= rep_box['y'] + 1.0

    # 2. ve_autofix repairs an X-crossing between two arrows cleanly
    cross_spec = {
        'strategy': 'architecture',
        'elements': [
            {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'x': 20, 'y': 160, 'w': 120, 'h': 50, 'text': 'B'},
            {'t': 'box', 'id': 'c', 'x': 260, 'y': 20, 'w': 120, 'h': 50, 'text': 'C'},
            {'t': 'box', 'id': 'd', 'x': 260, 'y': 160, 'w': 120, 'h': 50, 'text': 'D'},
            {'t': 'arrow', 'from': 'a', 'to': 'd', 'text': 'AD'},
            {'t': 'arrow', 'from': 'b', 'to': 'c', 'text': 'BC'},
        ],
    }
    res = VAF.autofix_spec(cross_spec, max_rounds=3)
    assert not any('crosses arrow' in w for w in res.warnings_after), res.warnings_after


def test_token_budgets_compact_mcp_and_safe_svg_minification():
    # 1. SKILL.md compacted well under 12 KB (~3,000 tok)
    skill_bytes = (ROOT / 'SKILL.md').stat().st_size
    assert skill_bytes < 12_000, f'SKILL.md grew to {skill_bytes} B'

    # 2. MCP TOOLS schema wire JSON compacted well under 11.5 KB (~2,800 tok, down from 16.4 KB)
    tools_bytes = len(json.dumps(mcp_server.TOOLS, separators=(',', ':')))
    assert tools_bytes < 11_500, f'MCP TOOLS schema grew to {tools_bytes} B'

    # 3. MCP ve://cheatsheet ultra-compact (< 5 KB) & ve://schema compact JSON
    ch_res, err = mcp_server._read_resource('ve://cheatsheet')
    assert err is None and len(ch_res['contents'][0]['text']) < 5_000
    assert 'Excalidraw' in ch_res['contents'][0]['text'] and 'isoscene' in ch_res['contents'][0]['text']

    sc_res, err = mcp_server._read_resource('ve://schema')
    assert err is None and '\n  ' not in sc_res['contents'][0]['text']

    # 4. compact=True on validate_spec omits empty arrays
    val_res, is_err = mcp_server._tool_validate_spec({
        'spec': {'strategy': 'architecture', 'elements': [{'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'API'}]},
        'compact': True,
    })
    assert not is_err and val_res['ok'] is True and 'errors' not in val_res and 'warnings' not in val_res

    # 5. Schema generator caching preserves exact 1:1 parity
    s1 = VS.generate_json_schema(ve)
    s2 = VS.generate_json_schema(ve)
    assert s1 == s2

    # 6. Safe SVG minifier shrinks paths/whitespace with zero hex leaks
    sample_svg = (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">\n'
        '  <g stroke-opacity="1" fill-opacity="1">\n'
        '    <path d="M 10.0000 20.123456 , L 90.00 80.50000" stroke="var(--ink)" fill="none"/>\n'
        '  </g>\n'
        '</svg>'
    )
    mini = VR._minify_svg_safe(sample_svg)
    assert len(mini) < len(sample_svg)
    assert 'stroke-opacity="1"' not in mini and 'fill-opacity="1"' not in mini
    assert '20.12' in mini and '20.123456' not in mini
    assert T.audit(mini) == []


def test_visual_qa_paeth_and_up_fast_unfilter_bit_exact():
    # Verify optimized _unfilter_scanlines produces bit-exact RGBA reconstruction across filters 0, 1, 2, 3, 4
    w, h, bpp = 8, 5, 4
    stride = w * bpp
    orig_rows = [
        bytes(((x * 17 + y * 31 + c * 7) & 0xFF) for x in range(w) for c in range(bpp))
        for y in range(h)
    ]
    # Make row 2 identical to row 1 to exercise Up zero-row fast path
    orig_rows[2] = orig_rows[1]
    # Make row 4 have repeating horizontal pixels to exercise Paeth b==c & a==c fast branches
    orig_rows[4] = orig_rows[3][:bpp] * w

    def _paeth(a, b, c):
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        return a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)

    filtered = bytearray()
    prev = bytes(stride)
    for y, row in enumerate(orig_rows):
        ft = y  # test filter types 0, 1, 2, 3, 4 in order
        filtered.append(ft)
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ft == 0:
                pred = 0
            elif ft == 1:
                pred = a
            elif ft == 2:
                pred = b
            elif ft == 3:
                pred = (a + b) >> 1
            else:
                pred = _paeth(a, b, c)
            filtered.append((row[i] - pred) & 0xFF)
        prev = row

    recon = VQA._unfilter_scanlines(bytes(filtered), w, h, bpp)
    assert bytes(recon) == b''.join(orig_rows)


def test_the_slim_bundle_leaves_out_what_only_the_editor_loads_on_demand():
    """Mermaid, 50 interface languages and the font subsetter made 7 of its 8.4 MB; every cold start had to read them."""
    slim = ROOT / '.cache' / 've.bundle.js'
    if ENG._bundle_stale(slim):
        pytest.skip('no up-to-date bundle here: npm install && npm run bundle')
    assert slim.stat().st_size < 2_000_000
    assert b'mermaid.initialize' not in slim.read_bytes()


@pytest.mark.slow
def test_e2e_the_export_embeds_no_fonts_and_asks_for_none():
    from playwright.sync_api import sync_playwright

    sk, raw, *_ = VCORE.dung([{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 160, 'h': 60, 'text': 'Đơn hàng'}])
    with sync_playwright() as p:
        browser = VR._launch(p)
        ctx = browser.new_context()
        asked = []
        ctx.on('request', lambda r: asked.append(r.url.rsplit('/', 1)[1]))
        exca, _preview = VR._init_browser_pages(ctx, VCORE.GOC_WEB, ENG, [])
        asked.clear()
        svg = exca.evaluate('([sk, raw]) => window.__ve_render(sk, raw, {})', [sk, raw])['svg']
        browser.close()
    assert 'Đơn hàng' in svg and '@font-face' not in svg
    assert asked == []
