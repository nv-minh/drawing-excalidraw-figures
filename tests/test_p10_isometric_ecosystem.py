"""Phase P10E tests — 2.5D Isometric Scene (`isoscene`), Bento Grid layout (`layout: 'bento'`), ecosystem parity & 56 Golden Templates."""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))

import ve  # noqa: E402
import ve_config as VCFG  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_dsl as VDSL  # noqa: E402
import ve_schema as VS  # noqa: E402


def test_isoscene_projection_painter_order_and_edges():
    spec = json.loads((ROOT / 'examples' / '54-isometric-cloudcraft-vpc.json').read_text(encoding='utf-8'))
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []

    ctx = VCORE.RenderContext.from_spec(spec)
    out, raw, hinh, lint_arrows, els = VCORE.dung(spec['elements'], ctx=ctx)
    # All 9 nodes registered both globally and under scene prefix
    for nid in ('cf', 'waf', 'apig', 'eks', 'lmb', 'sqs', 'rds', 'ddb', 's3'):
        assert nid in hinh
        assert f'vpc.{nid}' in hinh
    # All 8 isometric floor + cross-plane edges compiled
    assert len(lint_arrows) == 8
    # 3-face shading overlays emitted for planes + prisms
    assert sum(1 for e in out if '~gly~shadeR' in str(e.get('id', ''))) >= 12


def test_bento_layout_packs_non_overlapping_cells():
    spec = json.loads((ROOT / 'examples' / '55-platform-bento-and-tech-radar.json').read_text(encoding='utf-8'))
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []

    ctx = VCORE.RenderContext.from_spec(spec)
    out, raw, hinh, lint_arrows, els = VCORE.dung(spec['elements'], ctx=ctx)
    # Top row cards sit side-by-side cleanly without overlapping
    assert hinh['b_edge']['y'] == hinh['b_compute']['y']
    assert hinh['b_edge']['x'] + hinh['b_edge']['w'] < hinh['b_compute']['x']
    # Radar sits on the right column next to stacked left Bento cards
    assert hinh['radar']['x'] > hinh['b_ai']['x'] + hinh['b_ai']['w']
    assert hinh['b_data']['y'] > hinh['b_ai']['y'] + hinh['b_ai']['h']
    assert hinh['b_obs']['y'] > hinh['b_data']['y'] + hinh['b_data']['h']


def test_all_5_v7_golden_templates_validate_strict_and_compile():
    v7_files = sorted((ROOT / 'examples').glob('5[1-5]-*.json'))
    assert len(v7_files) == 5
    for p in v7_files:
        spec = json.loads(p.read_text(encoding='utf-8'))
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [], f"{p.name} errors: {errs}"
        assert warns == [], f"{p.name} warnings: {warns}"
        ctx = VCORE.RenderContext.from_spec(spec)
        out, raw, hinh, lint_arrows, els = VCORE.dung(spec['elements'], ctx=ctx)
        assert len(out) >= 15, f"{p.name} produced too few elements"


def test_v7_dsl_config_and_schema_parity():
    # Config validation for new v7 defaults
    cfg_errs = VCFG.validate_project_config({'style': 'polished', 'surface': 'gradient', 'elevation': 2, 'fontPreset': 'technical'})
    assert cfg_errs == []
    assert VCFG.validate_project_config({'surface': 'bad-surface'}) != []

    # DSL directives round-trip
    dsl_src = (
        'style polished\n'
        'surface glass\n'
        'elevation 2\n'
        'fontPreset technical\n'
        'a[box, text="Core", x=0, y=0, w=140, h=60]\n'
    )
    parsed = VDSL.parse_dsl(dsl_src)
    assert parsed['style'] == 'polished'
    assert parsed['surface'] == 'glass'
    assert parsed['elevation'] == 2
    assert parsed['fontPreset'] == 'technical'
    emitted = VDSL.emit_dsl(parsed)
    reparsed = VDSL.parse_dsl(emitted)
    assert reparsed['style'] == 'polished'
    assert reparsed['surface'] == 'glass'
    assert reparsed['elevation'] == 2
    assert reparsed['fontPreset'] == 'technical'

    # JSON schema on disk matches generator 1:1
    disk_schema = json.loads((ROOT / 'assets' / 'spec.schema.json').read_text(encoding='utf-8'))
    assert disk_schema == VS.generate_json_schema(ve)
