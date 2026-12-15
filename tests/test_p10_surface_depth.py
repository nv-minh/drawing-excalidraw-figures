"""Phase P10A tests — Surface depth, silhouette SVG elevation filters, gradients, glass, 3-face iso shading & typography."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_render as VR  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_svg_sanitize as VSAN  # noqa: E402


def test_polished_style_and_context_defaults():
    assert 'polished' in VCORE.STYLES
    ctx_sk = VCORE.RenderContext()
    assert ctx_sk.surface == 'flat'
    assert ctx_sk.elevation == 0
    assert ctx_sk.font_preset == 'auto'

    ctx_pol = VCORE.RenderContext(style='polished')
    assert ctx_pol.surface == 'gradient'
    assert ctx_pol.elevation == 1
    assert ctx_pol.font_preset == 'technical'
    assert ctx_pol.canvas_bg == 'dot-grid'
    assert ctx_pol.is_sketch is False

    spec = {
        'style': 'polished',
        'surface': 'glass',
        'elevation': 2,
        'fontPreset': 'editorial',
        'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 140, 'h': 64, 'text': 'Core', 'fill': 'orange'}],
    }
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []
    ctx_sp = VCORE.RenderContext.from_spec(spec)
    assert ctx_sp.surface == 'glass'
    assert ctx_sp.elevation == 2
    assert ctx_sp.font_preset == 'editorial'


def test_v7_fx_metadata_and_ribbon_compiled_cleanly():
    spec = {
        'style': 'polished',
        'header': {'title': 'Polished Architecture', 'subtitle': 'Depth test'},
        'elements': [
            {'t': 'node', 'id': 'gw', 'preset': 'aws-waf', 'x': 40, 'y': 60, 'glow': 'err', 'ribbon': 'EDGE'},
            {'t': 'node', 'id': 'bq', 'preset': 'gcp-bigquery', 'variant': 'card', 'x': 240, 'y': 60, 'elevation': 2},
            {'t': 'node', 'id': 'az', 'preset': 'azure-cosmosdb', 'variant': 'iso', 'x': 500, 'y': 60},
            {'t': 'isostack', 'id': 'st', 'x': 40, 'y': 220, 'layers': [
                {'label': 'Edge', 'color': 'l6'},
                {'label': 'Compute', 'color': 'orange'},
            ]},
        ],
    }
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []

    ctx = VCORE.RenderContext.from_spec(spec)
    out, raw, hinh, lint_arrows, els = VCORE.dung(spec['elements'], ctx=ctx)

    # Ribbon pill emitted for gw
    assert any(str(e.get('id', '')).startswith('gw~gly~rib') for e in out)
    # No legacy box shadow (~shd~) when silhouette elevation >= 1
    assert not any('~shd~' in str(e.get('id', '')) for e in out)
    # Primary body elements carry v7 customData metadata
    cds = [e.get('customData', {}) for e in out if isinstance(e.get('customData'), dict)]
    assert any(cd.get('veGlow') == 'err' for cd in cds)
    assert any(cd.get('veElev') == 2 for cd in cds)
    assert any(str(cd.get('veSurf', '')).startswith('gradient:') for cd in cds)
    assert any(cd.get('veFw') == '700' for cd in cds)

    # 3-face isometric shading uses tokenized lit-dark overlays instead of rough hachure
    iso_shades = [e for e in out if '~gly~shadeL' in str(e.get('id', '')) or '~gly~shadeR' in str(e.get('id', ''))]
    assert len(iso_shades) >= 6  # 2 faces on az + 2*2 faces on isostack


def test_apply_v7_svg_fx_injects_tokenized_defs_with_zero_hex():
    sample_svg = (
        '<svg viewBox="0 0 400 200" xmlns="http://www.w3.org/2000/svg" class="dg">'
        '<g data-ve-id="a" data-ve-elev="1" data-ve-surf="gradient:orange">'
        '<path d="M10 10h120v60h-120Z" fill="var(--fill-orange)" stroke="var(--orange)"/>'
        '</g>'
        '<g data-ve-id="b" data-ve-glow="cyan" data-ve-surf="glass">'
        '<path d="M160 10h120v60h-120Z" fill="var(--fill-cyan)" stroke="var(--cyan)"/>'
        '</g>'
        '<g data-ve-id="t" data-ve-fw="700" data-ve-tab="1">'
        '<text x="20" y="40" font-family="Nunito, system-ui, sans-serif">p99 12ms</text>'
        '</g>'
        '</svg>'
    )
    ctx = VCORE.RenderContext(style='polished', font_preset='editorial')
    fx_svg = VR._apply_v7_svg_fx(sample_svg, ctx)
    assert 'id="ve-elev-1"' in fx_svg
    assert 'id="ve-glow-cyan"' in fx_svg
    assert 'id="ve-grad-orange"' in fx_svg
    assert 'filter="url(#ve-elev-1)"' in fx_svg
    assert 'filter="url(#ve-glow-cyan)"' in fx_svg
    assert 'fill="url(#ve-grad-orange)"' in fx_svg
    assert 'fill-opacity="0.82"' in fx_svg
    assert 'font-weight="700"' in fx_svg
    assert 'tabular-nums' in fx_svg
    assert 'letter-spacing="-0.015em"' in fx_svg
    # Strict invariants: zero hardcoded hex & passes SVG sanitizer cleanly!
    assert T.audit(fx_svg) == []
    sanitized = VSAN.sanitize_svg_for_html(fx_svg)
    assert 've-elev-1' in sanitized and 've-grad-orange' in sanitized
