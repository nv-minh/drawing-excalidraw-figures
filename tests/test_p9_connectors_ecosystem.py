"""Phase P9D tests: Semantic connectors (`edgeKind`, `traffic`), `autoLegend`, `header`/`footer`,
Ecosystem Parity (Studio, Explorer, MCP, DSL, Playground), and 6 New v6 Golden Templates (`examples/45..50`).
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import mcp_server as MCP
import ve
import ve_connectors as VCONN
import ve_dsl as VDSL
import ve_explorer as VEXP
import ve_lint as VL
import ve_schema as VS
import ve_studio as VSTU
from engine import theme as T


NEW_V6_EXAMPLES = [
    '45-aws-serverless-ecommerce.json',
    '46-gcp-data-ai-lakehouse.json',
    '47-azure-enterprise-landing-zone.json',
    '48-multicloud-dr-active-active.json',
    '49-isometric-cloud-platform.json',
    '50-cloud-visual-showcase.json',
]


class TestSemanticConnectors:
    @pytest.mark.parametrize('kind', VCONN.VALID_EDGE_KINDS)
    def test_all_9_edge_kinds_compile_and_validate(self, kind):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'Src'},
                {'t': 'box', 'id': 'b', 'x': 280, 'y': 0, 'w': 120, 'h': 56, 'text': 'Dst'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'edgeKind': kind, 'text': kind},
            ]
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == [], f'{kind}: errs={errs} warns={warns}'
        built = ve.build_spec(spec, validate=True)
        sk = built['skeleton']
        assert len(sk) >= 3
        if kind in ('mtls', 'encrypted'):
            lk_ids = [o['id'] for o in sk if '~gly~lk' in str(o.get('id', ''))]
            assert len(lk_ids) == 3, f'Expected 3 padlock glyph parts for {kind}, got {lk_ids}'
        if kind in ('stream', 'replication'):
            rail_ids = [o['id'] for o in sk if '~gly~d0' in str(o.get('id', '')) or '~gly~d1' in str(o.get('id', ''))]
            assert len(rail_ids) == 2, f'Expected double-rail lines for {kind}'
        if kind == 'realtime':
            arrs = [o for o in sk if o.get('type') == 'arrow']
            assert any(a.get('startArrowhead') and a.get('endArrowhead') for a in arrs)
        if kind == 'fallback':
            arrs = [o for o in sk if o.get('type') == 'arrow']
            assert any(a.get('strokeStyle') == 'dotted' for a in arrs)
        if kind in ('async', 'error'):
            arrs = [o for o in sk if o.get('type') == 'arrow']
            assert any(a.get('strokeStyle') == 'dashed' for a in arrs)

    def test_traffic_scales_stroke_weight_and_explicit_weight_wins(self):
        weights = {}
        for tr in ('low', 'medium', 'high'):
            spec = {
                'elements': [
                    {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'},
                    {'t': 'box', 'id': 'b', 'x': 240, 'y': 0, 'w': 100, 'h': 50, 'text': 'B'},
                    {'t': 'arrow', 'from': 'a', 'to': 'b', 'traffic': tr},
                ]
            }
            built = ve.build_spec(spec, validate=True)
            arr = next(o for o in built['skeleton'] if o.get('type') == 'arrow')
            weights[tr] = arr['strokeWidth']
        assert weights['low'] < weights['medium'] < weights['high']
        assert weights['high'] == pytest.approx(3.5)

        # Explicit user weight overrides traffic preset
        spec_ovr = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 240, 'y': 0, 'w': 100, 'h': 50, 'text': 'B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'traffic': 'high', 'weight': 1.5, 'edgeKind': 'async', 'color': 'l4'},
            ]
        }
        built_ovr = ve.build_spec(spec_ovr, validate=True)
        arr_ovr = next(o for o in built_ovr['skeleton'] if o.get('type') == 'arrow')
        assert arr_ovr['strokeWidth'] == pytest.approx(1.5)
        assert arr_ovr['strokeColor'].lower() == ve.MAU['l4'].lower()

    def test_edge_kind_on_fanout_and_pair(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'gw', 'x': 0, 'y': 60, 'w': 110, 'h': 56, 'text': 'GW'},
                {'t': 'box', 'id': 's1', 'x': 260, 'y': 0, 'w': 110, 'h': 56, 'text': 'S1'},
                {'t': 'box', 'id': 's2', 'x': 260, 'y': 120, 'w': 110, 'h': 56, 'text': 'S2'},
                {'t': 'fanout', 'from': 'gw', 'to': ['s1', 's2'], 'edgeKind': 'async', 'traffic': 'high'},
                {'t': 'pair', 'from': 's1', 'to': 's2', 'edgeKind': 'mtls', 'req': 'ping', 'res': 'pong'},
            ]
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        built = ve.build_spec(spec, validate=True)
        # Padlock should appear on pair's request arrow
        assert any('~gly~lk' in str(o.get('id', '')) for o in built['skeleton'])

    def test_invalid_edge_kind_and_traffic_rejected_by_schema(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 0, 'w': 100, 'h': 50, 'text': 'B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'edgeKind': 'telepathy', 'traffic': 'ludicrous'},
            ]
        }
        errs, _ = VS.validate_spec(spec, ve, strict_keys=True)
        assert any('edgeKind' in e for e in errs)
        assert any('traffic' in e for e in errs)


class TestAutoLegendAndPublicationHeaderFooter:
    @pytest.mark.parametrize('aleg_pos', [True, 'bottom', 'right'])
    def test_auto_legend_header_and_footer_zero_lint_warnings(self, aleg_pos):
        spec = {
            'strategy': 'architecture',
            'target': 'docs',
            'colorMode': 'cloud',
            'autoLegend': aleg_pos,
            'header': {
                'title': 'Cloud Event Pipeline',
                'subtitle': 'Zero-trust edge to serverless compute',
                'badge': 'AWS Prod',
                'color': 'orange',
            },
            'footer': {
                'text': 'Confidential Architecture Review',
                'right': 'v6.0',
            },
            'elements': [
                {'t': 'node', 'id': 'gw', 'preset': 'aws-apigateway', 'x': 0, 'y': 60, 'text': 'API GW'},
                {'t': 'node', 'id': 'fn', 'preset': 'aws-lambda', 'x': 220, 'y': 60, 'text': 'Worker'},
                {'t': 'node', 'id': 'db', 'preset': 'aws-dynamodb', 'x': 440, 'y': 60, 'text': 'DynamoDB'},
                {'t': 'arrow', 'from': 'gw', 'to': 'fn', 'fromSide': 'right', 'toSide': 'left', 'edgeKind': 'mtls', 'text': 'HTTPS', 'labelDy': -16},
                {'t': 'arrow', 'from': 'fn', 'to': 'db', 'fromSide': 'right', 'toSide': 'left', 'edgeKind': 'async', 'text': 'Write', 'labelDy': -16},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        built = ve.build_spec(spec, validate=True)
        ids = {o.get('id') for o in built['skeleton']}
        assert '_hdr~title' in ids
        assert '_hdr~sub' in ids
        assert '_hdr~gly~badge' in ids
        assert '_hdr~gly~div' in ids
        assert '_ftr~gly~div' in ids
        assert '_ftr~left' in ids
        assert '_auto_legend~gly~box' in ids

        conv = VL._synth_conv(built['skeleton'], built['raw'])
        hard, nudges = VL.soat(
            conv, built['hinh'], built['lint_arrows'], built['goc'], built['skeleton'],
            built['strategy'], spec_raw=built['elements'], ctx=built['ctx'],
        )
        assert hard == [], f'Hard lint errors: {hard}'
        assert nudges == [], f'Lint nudges: {nudges}'

    def test_dsl_roundtrip_auto_legend_header_footer_edge_kind(self):
        spec = {
            'layout': 'dag-lr',
            'style': 'modern-saas',
            'palette': 'nord',
            'colorMode': 'cloud',
            'autoLegend': 'bottom',
            'header': {'title': 'Demo', 'badge': 'v6'},
            'footer': 'Generated by ve',
            'elements': [
                {'t': 'node', 'id': 'a', 'preset': 'aws-lambda', 'text': 'Lambda'},
                {'t': 'node', 'id': 'b', 'preset': 'aws-s3', 'text': 'Bucket'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'edgeKind': 'mtls', 'traffic': 'high', 'text': 'PUT'},
            ],
        }
        dsl_text = VDSL.emit_dsl(spec)
        assert 'autoLegend bottom' in dsl_text
        assert 'header' in dsl_text
        assert 'footer' in dsl_text
        assert 'edgeKind=mtls' in dsl_text or 'edgeKind: mtls' in dsl_text
        parsed = VDSL.parse_dsl(dsl_text)
        assert parsed['autoLegend'] == 'bottom'
        assert parsed['header'] == {'title': 'Demo', 'badge': 'v6'}
        assert parsed['footer'] == 'Generated by ve'
        arr = next(e for e in parsed['elements'] if e.get('t') == 'arrow')
        assert arr['edgeKind'] == 'mtls'
        assert arr['traffic'] == 'high'


class TestEcosystemParityV6:
    def test_studio_html_lists_all_12_palettes_and_5_styles_and_provider_filter(self):
        html = VSTU.render_studio_html()
        for pal in VS.PALETTES:
            assert f'value="{pal}"' in html, f'Studio missing palette {pal}'
        for st in ve.STYLES:
            assert f'value="{st}"' in html, f'Studio missing style {st}'
        for prov in ('aws', 'gcp', 'azure'):
            res = VSTU.search_presets_catalog('', provider=prov, limit=100)
            assert res['ok'] is True
            assert res['count'] >= 35, f'Expected >=35 presets for {prov}, got {res["count"]}'
            assert all(p['provider'] == prov for p in res['presets'])

    def test_explorer_includes_all_12_palettes(self):
        minimal_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect x="10" y="10" width="80" height="80" stroke="var(--ink)" fill="var(--fill-soft)"/></svg>'
        html = VEXP.build_interactive_html(minimal_svg, title='v6 Explorer', palette='tokyo-night')
        assert 'data-palette="tokyo-night"' in html
        for pal in VS.PALETTES:
            assert f'value="{pal}"' in html, f'Explorer missing palette option {pal}'

    def test_mcp_search_presets_provider_and_category_filters(self):
        for prov in ('aws', 'gcp', 'azure'):
            payload, is_err = MCP._tool_search_presets({'provider': prov, 'kind': 'presets', 'limit': 100})
            assert not is_err and payload['ok'] is True
            assert len(payload['presets']) >= 35
            assert all(p['provider'] == prov for p in payload['presets'])
            assert all(p.get('category') and p.get('defaultColor') for p in payload['presets'])

        ai_res, is_err = MCP._tool_search_presets({'provider': 'aws', 'category': 'ai', 'kind': 'presets'})
        assert not is_err
        names = {p['preset'] for p in ai_res['presets']}
        assert 'aws-bedrock' in names

    def test_mcp_render_diagram_dry_run_accepts_v6_flags(self):
        spec = {
            'elements': [
                {'t': 'node', 'id': 'fn', 'preset': 'aws-lambda', 'x': 0, 'y': 0, 'text': 'Lambda'},
                {'t': 'node', 'id': 'db', 'preset': 'aws-dynamodb', 'x': 220, 'y': 0, 'text': 'DynamoDB'},
                {'t': 'arrow', 'from': 'fn', 'to': 'db', 'edgeKind': 'mtls', 'text': 'PutItem', 'labelDy': -16},
            ]
        }
        payload, is_err = MCP._tool_render_diagram({
            'spec': spec,
            'dry_run': True,
            'style': 'modern-saas',
            'palette': 'cloud-vivid',
            'color_mode': 'cloud',
            'canvas_bg': 'dot-grid',
            'variant': 'tile',
        })
        assert not is_err, payload
        assert payload['ok'] is True
        assert payload['errors'] == []

    def test_docs_playground_has_all_12_palette_buttons(self):
        html = (ROOT / 'docs' / 'index.html').read_text(encoding='utf-8')
        for pal in VS.PALETTES:
            assert f'data-pg-palette="{pal}"' in html, f'Playground missing button for palette {pal}'


class TestSixNewV6GoldenTemplates:
    @pytest.mark.parametrize('fname', NEW_V6_EXAMPLES)
    def test_v6_golden_template_strict_zero_errors_zero_warnings(self, fname):
        path = ROOT / 'examples' / fname
        assert path.is_file(), f'Missing template {path}'
        spec = json.loads(path.read_text(encoding='utf-8'))
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True, base_dir=path.parent)
        assert errs == [], f'{fname} schema errors: {errs}'
        assert warns == [], f'{fname} schema warnings: {warns}'
        built = ve.build_spec(spec, base_dir=path.parent, strict=True, validate=True)
        conv = VL._synth_conv(built['skeleton'], built['raw'])
        hard, nudges = VL.soat(
            conv, built['hinh'], built['lint_arrows'], built['goc'], built['skeleton'],
            built['strategy'], spec_raw=built['elements'], ctx=built['ctx'],
        )
        assert hard == [], f'{fname} hard lint errors: {hard}'
        assert nudges == [], f'{fname} lint nudges: {nudges}'
