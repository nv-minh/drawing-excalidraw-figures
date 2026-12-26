"""Phase P20 regression & parity tests for verified hot-path performance optimizations.

Guards exact behavioral parity and security invariants for:
  1. Builtin logo fast-path + bounded LRU cache (`ve_core`, `ve_svg_sanitize`, `ve_components`)
  2. AABB fast-reject geometry (`ve_core._cat_doan_hcn`, `_xuyen`) & `ve_lint.soat`
  3. `_tag_v7_fx` early-exit across all styles and explicit overrides
  4. `ve_autofix` speculative `compute_detours=False` probing + monkeypatch compatibility
  5. `ve_scanner._extract_python_imports` statement-only AST walk parity (incl. Python 3.11+ syntax)
  6. `ve_visual_qa` big-int XOR skips (`_detect_periodic_canvas_pattern`, `_sample_wcag_contrast`)
     and single-decode identical-bytes path in `visual_diff_png`
"""
from __future__ import annotations

import ast
import base64
import json
import pathlib
import random
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _sub in ('scripts', 'engine'):
    _p = str(ROOT / _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ve_autofix as VAF  # noqa: E402
import ve_components as VCOMP  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_scanner as VSC  # noqa: E402
import ve_svg_sanitize as VSAN  # noqa: E402
import ve_visual_qa as VQA  # noqa: E402


def _ref_cat_doan_hcn(p, q, r, co=6):
    """Textbook unoptimized slab intersection reference for parity fuzzing."""
    x0, y0, x1, y1 = r['x'] + co, r['y'] + co, r['x'] + r['w'] - co, r['y'] + r['h'] - co
    if x1 <= x0 or y1 <= y0:
        return False
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for d, a, b in ((dx, x0 - p[0], x1 - p[0]), (dy, y0 - p[1], y1 - p[1])):
        if abs(d) < 1e-9:
            if a > 0 or b < 0:
                return False
        else:
            ta, tb = a / d, b / d
            if ta > tb:
                ta, tb = tb, ta
            t0, t1 = max(t0, ta), min(t1, tb)
            if t0 > t1:
                return False
    return t1 - t0 > 0.02


def _ref_xuyen(pts, A, B, than, co=6):
    for h in than:
        if h is A or h is B:
            continue
        if (
            (h['x'] - 4 <= A['x'] and h['y'] - 4 <= A['y']
             and h['x'] + h['w'] + 4 >= A['x'] + A['w'] and h['y'] + h['h'] + 4 >= A['y'] + A['h'])
            or (h['x'] - 4 <= B['x'] and h['y'] - 4 <= B['y']
                and h['x'] + h['w'] + 4 >= B['x'] + B['w'] and h['y'] + h['h'] + 4 >= B['y'] + B['h'])
        ):
            continue
        if any(_ref_cat_doan_hcn(pts[k], pts[k + 1], h, co) for k in range(len(pts) - 1)):
            return h
    return None


def test_image_data_url_builtin_fast_path_and_bounded_cache():
    # Builtin brand logos pass immediately and match cached _svg_data_url
    logos = VCOMP._nap_logos().get('icons', {})
    assert logos, 'Expected bundled offline tech-logos.json'
    sample_key = next(iter(logos))
    ic = logos[sample_key]
    url1 = VCOMP._svg_data_url(ic['w'], ic['h'], ic['body'])
    url2 = VCOMP._svg_data_url(ic['w'], ic['h'], ic['body'])
    assert url1 == url2
    assert VCORE._is_allowed_image_data_url(url1) is True

    # Oversized SVG body bypasses cache safely without raising
    big_body = '<rect width="1" height="1"/>' * 2000
    assert len(big_body) > 32_768
    big_url = VCOMP._svg_data_url(10, 10, big_body)
    assert big_url.startswith('data:image/svg+xml;base64,')

    # Malicious payloads remain rejected across repeated calls (bounded cache never bypasses security)
    evil_svg = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>').decode()
    evil_fo = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>').decode()
    bad_urls = [
        f'data:image/svg+xml;base64,{evil_svg}',
        f'data:image/svg+xml;base64,{evil_fo}',
        'javascript:alert(1)',
        'https://evil.example/a.png',
        'data:image/png;base64,not!!valid',
        'data:image/png;base64,\x00AAAA',
        '',
        None,
    ]
    for u in bad_urls:
        assert VSAN.is_safe_data_image_url(u) is False
        assert VSAN.is_safe_data_image_url(u) is False  # repeated cached check
        assert VCORE._is_allowed_image_data_url(u) is False

    # Valid safe custom SVG passes both uncached and cached
    good_svg = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>').decode()
    good_url = f'data:image/svg+xml;base64,{good_svg}'
    assert VSAN.is_safe_data_image_url(good_url) is True
    assert VSAN.is_safe_data_image_url(good_url) is True


def test_aabb_geometry_parity_cat_doan_hcn_and_xuyen():
    rng = random.Random(20260420)
    boxes = [
        {'id': f'b{i}', 'x': rng.uniform(-50, 400), 'y': rng.uniform(-50, 400),
         'w': rng.uniform(8, 120), 'h': rng.uniform(8, 100)}
        for i in range(30)
    ]
    for co in (-10, -1, 0, 2, 6):
        for _ in range(300):
            p = (rng.uniform(-80, 460), rng.uniform(-80, 460))
            q = (rng.uniform(-80, 460), rng.uniform(-80, 460))
            r = boxes[rng.randrange(len(boxes))]
            assert VCORE._cat_doan_hcn(p, q, r, co=co) == _ref_cat_doan_hcn(p, q, r, co=co)

        for _ in range(60):
            n_pts = rng.randint(2, 6)
            pts = [(rng.uniform(-60, 450), rng.uniform(-60, 450)) for _ in range(n_pts)]
            A = boxes[rng.randrange(len(boxes))]
            B = boxes[rng.randrange(len(boxes))]
            assert VCORE._xuyen(pts, A, B, boxes, co=co) is _ref_xuyen(pts, A, B, boxes, co=co)


def test_v7_fx_early_exit_preserves_all_styles_and_overrides():
    # 1. Default sketch style (early-exit path) compiles cleanly with no FX tags
    spec_plain = {'elements': [{'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 140, 'h': 60, 'text': 'Plain', 'fill': 'l4'}]}
    sk_p, *_ = VCORE.dung(spec_plain['elements'], ctx=VCORE.RenderContext.from_spec(spec_plain))
    assert sk_p and '_ve_elev' not in (sk_p[0].get('customData') or {})

    # 2. Polished style (elevation=1, surface='gradient', fontPreset='technical') still attaches all FX
    spec_pol = {
        'style': 'polished',
        'elements': [
            {'t': 'box', 'id': 'b', 'x': 20, 'y': 20, 'w': 160, 'h': 60, 'text': 'Polished', 'fill': 'l4', 'glow': True},
            {'t': 'box', 'id': 'b_hdr', 'x': 20, 'y': 100, 'w': 180, 'h': 60, 'text': 'Title', 'size': 22, 'fill': 'l4'},
        ],
    }
    sk_pol, *_ = VCORE.dung(spec_pol['elements'], ctx=VCORE.RenderContext.from_spec(spec_pol))
    cd = next(e for e in sk_pol if e.get('id') == 'b').get('customData') or {}
    cd_hdr = next(e for e in sk_pol if e.get('id') == 'b_hdr').get('customData') or {}
    assert cd.get('veElev') == 1
    assert cd.get('veSurf') == 'gradient:l4'
    assert cd.get('veGlow') == 'l4'
    assert cd.get('veFw') == '600'
    assert cd_hdr.get('veFw') == '700'

    # 3. Hatch style & explicit fillStyle/fontWeight overrides still execute body & font passes
    spec_ov = {
        'style': 'sketch',
        'elements': [
            {'t': 'box', 'id': 'c', 'x': 20, 'y': 20, 'w': 140, 'h': 60, 'text': 'Bold', 'fill': 'l4',
             'fillStyle': 'cross-hatch', 'fontWeight': 'bold'},
        ],
    }
    sk_ov, *_ = VCORE.dung(spec_ov['elements'], ctx=VCORE.RenderContext.from_spec(spec_ov))
    box_c = next(e for e in sk_ov if e.get('id') == 'c')
    assert box_c.get('fillStyle') == 'cross-hatch'
    assert (box_c.get('customData') or {}).get('veFw') == '700'


def test_autofix_compute_detours_parity_and_monkeypatch_safety(monkeypatch):
    # Arrow crossing an intermediate shape produces identical diagnostic codes/counts with compute_detours=False
    spec = {
        'elements': [
            {'t': 'box', 'id': 'a', 'x': 20, 'y': 40, 'w': 100, 'h': 56, 'text': 'Start'},
            {'t': 'box', 'id': 'mid', 'x': 180, 'y': 40, 'w': 100, 'h': 56, 'text': 'Blocker'},
            {'t': 'box', 'id': 'b', 'x': 340, 'y': 40, 'w': 100, 'h': 56, 'text': 'End'},
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'req'},
        ],
    }
    ctx = VCORE.RenderContext.from_spec(spec)
    sk, raw, hinh, la, goc = VCORE.dung(spec['elements'], ctx=ctx)
    conv = VL._synth_conv(sk, raw)
    c1, n1, d1 = VL.soat_diagnostics(conv, hinh, la, goc, sk, None, spec_raw=spec['elements'], ctx=ctx, compute_detours=True)
    c2, n2, d2 = VL.soat_diagnostics(conv, hinh, la, goc, sk, None, spec_raw=spec['elements'], ctx=ctx, compute_detours=False)
    assert len(c1) == len(c2)
    assert len(n1) == len(n2)
    assert [d.code for d in d1] == [d.code for d in d2]
    assert any(d.code == 'ARROW_CROSS_SHAPE' and isinstance(d.patch, dict) and d.patch.get('route_patch') for d in d1)
    assert any(d.code == 'ARROW_CROSS_SHAPE' and isinstance(d.patch, dict) and d.patch.get('route_patch') is None for d in d2)

    # autofix_spec still repairs the crossing cleanly via Stage 3 detour refresh
    res = VAF.autofix_spec(spec, max_rounds=2)
    assert res.changed is True
    assert not any('crosses shape' in w for w in res.warnings_after)

    # Monkeypatched legacy `ve_lint.soat` without `compute_detours` kwarg still works cleanly
    orig_soat = VL.soat

    def legacy_soat(conv, hinh, lint_arrows, goc, sk=(), strat=None, spec_raw=None, *, ctx=None, diagnostics_out=None):
        return orig_soat(conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=ctx, diagnostics_out=diagnostics_out)

    monkeypatch.setattr(VL, 'soat', legacy_soat)
    c3, n3, d3 = VL.soat_diagnostics(conv, hinh, la, goc, sk, None, spec_raw=spec['elements'], ctx=ctx, compute_detours=False)
    assert len(n3) == len(n1) and len(d3) == len(d1)


def test_scanner_statement_only_ast_parity_across_repo_and_python311_syntax():
    def _ref_extract(src: str):
        tree = ast.parse(src)
        out = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name:
                        out.append((0, a.name, []))
            elif isinstance(node, ast.ImportFrom):
                out.append((int(node.level or 0), node.module, [a.name for a in node.names if a.name and a.name != '*']))
        return out

    # 1. 100% parity on every script in this repository
    py_files = sorted((ROOT / 'scripts').glob('*.py'))
    assert len(py_files) >= 30
    for p in py_files:
        src = p.read_text(encoding='utf-8')
        got = VSC._extract_python_imports(src)
        ref = _ref_extract(src)
        assert sorted(got, key=str) == sorted(ref, key=str), f'Import mismatch in {p.name}'

    # 2. Synthetic Python 3.11+ control-flow blocks (if/elif/else, try/except*/else/finally, match/case, async)
    synth_py = """
import top_a
if cond:
    import in_if
elif other:
    from pkg.sub import in_elif as alias
else:
    import in_else

async def worker():
    async with ctx():
        import in_async_with
    async for x in items:
        import in_async_for
    else:
        import in_for_else
    while flag:
        import in_while
        break
    else:
        import in_while_else
    try:
        from .rel import in_try
    except* ValueError:
        import in_trystar
    else:
        import in_try_else
    finally:
        import in_finally
    match x:
        case 1:
            import in_match_1
        case _:
            from ..up import in_match_default

class C:
    def method(self):
        import in_method
"""
    got_s = VSC._extract_python_imports(synth_py)
    ref_s = _ref_extract(synth_py)
    assert sorted(got_s, key=str) == sorted(ref_s, key=str)
    imported_mods = {m for _, m, _ in got_s}
    assert {'top_a', 'in_if', 'pkg.sub', 'in_else', 'in_async_with', 'in_async_for',
            'in_for_else', 'in_while', 'in_while_else', 'rel', 'in_trystar', 'in_try_else',
            'in_finally', 'in_match_1', 'up', 'in_method'} <= imported_mods


def test_visual_qa_bigint_xor_and_single_decode_bit_exact():
    # Build synthetic 140x120 PNG with subtle 20px dot-grid pattern + crisp dark stroke
    w, h = 140, 120
    bg = bytes((244, 246, 250, 255))
    rgba = bytearray(bg * (w * h))
    # 20px periodic dot grid (subtle contrast <= 2.15:1)
    for y in range(10, h - 10, 20):
        for x in range(10, w - 10, 20):
            i = (y * w + x) * 4
            rgba[i:i + 4] = bytes((214, 220, 230, 255))
    # Crisp 2px dark stroke block for WCAG ridge detector
    for y in range(45, 75):
        for x in range(50, 52):
            i = (y * w + x) * 4
            rgba[i:i + 4] = bytes((20, 28, 42, 255))
    for x in range(50, 90):
        for y in range(55, 57):
            i = (y * w + x) * 4
            rgba[i:i + 4] = bytes((20, 28, 42, 255))

    png_bytes = VQA.encode_png(w, h, rgba)
    res = VQA.audit_png(png_bytes)
    assert res.ok is True
    assert res.median_contrast >= 10.0
    assert res.contrast_samples >= 20

    # Identical PNG bytes single-decode path reports exact 0% diff
    d_same = VQA.visual_diff_png(png_bytes, png_bytes)
    assert d_same.passed is True
    assert d_same.diff_pixels == 0
    assert d_same.diff_pct == 0.0

    # 1-pixel mutation still detected accurately
    rgba2 = bytearray(rgba)
    rgba2[(60 * w + 70) * 4:(60 * w + 70) * 4 + 4] = bytes((255, 0, 0, 255))
    png_bytes2 = VQA.encode_png(w, h, rgba2)
    d_one = VQA.visual_diff_png(png_bytes, png_bytes2)
    assert d_one.diff_pixels == 1
    assert d_one.diff_bbox == (70, 60, 70, 60)

    # Identical corrupt bytes MUST still raise ValueError (single-decode never skips PNG validation)
    corrupt = b'\x89PNG\r\n\x1a\nCORRUPT'
    with pytest.raises(ValueError):
        VQA.visual_diff_png(corrupt, corrupt)
