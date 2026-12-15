"""Unit tests for Phase P9C: Node display variants, geometric & 2.5D shapes, shadows, canvasBg, and styles."""
from __future__ import annotations

import pytest

import theme as T
import ve
import ve_config as VCFG
import ve_dsl as VDSL
import ve_lint as VL
import ve_render as VR
import ve_schema as VS


class TestNodeDisplayVariants:
    @pytest.mark.parametrize('variant', ('silhouette', 'tile', 'card', 'badge', 'iso'))
    def test_all_five_variants_compile_on_cloud_and_oss_presets(self, variant):
        spec = {
            'colorMode': 'cloud',
            'variant': variant,
            'elements': [
                {'t': 'node', 'id': 'a1', 'preset': 'aws-lambda', 'x': 0,   'y': 0, 'sub': 'Python 3.12'},
                {'t': 'node', 'id': 'g1', 'preset': 'gcp-bigquery', 'x': 260, 'y': 0, 'sub': 'OLAP'},
                {'t': 'node', 'id': 'z1', 'preset': 'azure-cosmosdb', 'x': 520, 'y': 0},
                {'t': 'node', 'id': 'p1', 'preset': 'postgres', 'x': 0, 'y': 170, 'sub': 'PG 16'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        ctx = ve.RenderContext.from_spec(spec)
        assert ctx.variant == variant
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        assert {'a1', 'g1', 'z1', 'p1'}.issubset(hinh.keys())
        by_id = {e['id']: e for e in sk if 'id' in e}
        if variant == 'card':
            assert 'a1~gly~stripe' in by_id
        elif variant == 'iso':
            assert 'a1~gly~isol' in by_id and 'a1~gly~isor' in by_id
        conv = VL._synth_conv(sk, raw)
        cung, nhac = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert cung == [], cung


class TestGeometricAnd25DPrimitives:
    def test_all_8_geometric_shapes_validate_and_compile_zero_errors(self):
        spec = {
            'colorMode': 'cloud',
            'elements': [
                {'t': 'hexagon',       'id': 's1', 'x': 0,   'y': 0,   'w': 120, 'h': 72, 'text': 'Hex', 'color': 'l4', 'fill': 'l4'},
                {'t': 'octagon',       'id': 's2', 'x': 160, 'y': 0,   'w': 120, 'h': 72, 'text': 'Stop', 'color': 'err', 'fill': 'err'},
                {'t': 'parallelogram', 'id': 's3', 'x': 320, 'y': 0,   'w': 140, 'h': 64, 'text': 'Input', 'color': 'cyan', 'fill': 'cyan'},
                {'t': 'trapezoid',     'id': 's4', 'x': 500, 'y': 0,   'w': 130, 'h': 64, 'text': 'Filter', 'inverted': True, 'color': 'orange', 'fill': 'orange'},
                {'t': 'chevron',       'id': 's5', 'x': 0,   'y': 120, 'w': 140, 'h': 56, 'text': 'Build', 'color': 'emerald', 'fill': 'emerald'},
                {'t': 'stadium',       'id': 's6', 'x': 180, 'y': 120, 'w': 130, 'h': 52, 'text': 'Start', 'color': 'l6', 'fill': 'l6'},
                {'t': 'pill',          'id': 's7', 'x': 350, 'y': 120, 'w': 120, 'h': 44, 'text': 'v2.0', 'color': 'gold', 'fill': 'gold'},
                {'t': 'cylinder',      'id': 's8', 'x': 510, 'y': 110, 'w': 110, 'h': 80, 'text': 'Store', 'color': 'indigo', 'fill': 'indigo'},
                {'t': 'banner',        'id': 's9', 'x': 0,   'y': 220, 'w': 180, 'h': 52, 'text': 'Phase 1', 'both': True, 'color': 'magenta', 'fill': 'magenta'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        ctx = ve.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        assert {f's{i}' for i in range(1, 10)}.issubset(hinh.keys())
        conv = VL._synth_conv(sk, raw)
        cung, nhac = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert cung == [], cung

    def test_isostack_renders_25d_layers_with_sub_anchors(self):
        spec = {
            'colorMode': 'cloud',
            'elements': [
                {
                    't': 'isostack', 'id': 'stack1', 'x': 40, 'y': 40,
                    'title': 'Cloud Architecture Stack',
                    'layers': [
                        {'id': 'edge', 'label': 'Edge & CDN', 'sub': 'CloudFront / WAF', 'color': 'l6'},
                        {'id': 'app',  'label': 'Compute',    'sub': 'ECS / Lambda',     'color': 'orange'},
                        {'id': 'data', 'label': 'Data Tier',  'sub': 'Aurora / S3',      'color': 'indigo'},
                    ],
                },
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        ctx = ve.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        assert {'stack1', 'edge', 'app', 'data'}.issubset(hinh.keys())
        conv = VL._synth_conv(sk, raw)
        cung, _ = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert cung == []

    def test_actor_all_6_roles_compile_cleanly(self):
        roles = ('user', 'developer', 'admin', 'bot', 'team', 'attacker')
        spec = {
            'colorMode': 'cloud',
            'elements': [
                {'t': 'actor', 'id': f'act_{r}', 'role': r, 'x': idx * 120, 'y': 20, 'text': r.title()}
                for idx, r in enumerate(roles)
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        ctx = ve.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        assert {f'act_{r}' for r in roles}.issubset(hinh.keys())
        conv = VL._synth_conv(sk, raw)
        cung, _ = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert cung == []

    def test_comparison_matrix_renders_headers_checks_and_score_bars(self):
        spec = {
            'colorMode': 'cloud',
            'elements': [
                {
                    't': 'comparison', 'id': 'cmp1', 'x': 20, 'y': 20,
                    'title': 'Cloud Database Comparison',
                    'columns': [
                        {'title': 'Aurora',    'color': 'orange',  'highlight': True},
                        {'title': 'Spanner',   'color': 'l4'},
                        {'title': 'Cosmos DB', 'color': 'cyan'},
                    ],
                    'rows': [
                        {'label': 'Global Active-Active', 'values': [False, True, True]},
                        {'label': 'SQL Compat',           'values': [95, 85, 60]},
                        {'label': 'Latency',              'values': ['<5ms', '<10ms', '<10ms']},
                    ],
                },
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        ctx = ve.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        assert 'cmp1' in hinh
        by_id = {e['id']: e for e in sk if 'id' in e}
        assert 'cmp1~gly~bfl1_0' in by_id  # score bar rendered
        conv = VL._synth_conv(sk, raw)
        cung, _ = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert cung == []


class TestDepthShadowCanvasBgAndStyles:
    def test_new_styles_modern_saas_and_whiteboard(self):
        assert 'modern-saas' in ve.STYLES and 'whiteboard' in ve.STYLES
        ctx_saas = ve.RenderContext(style='modern-saas')
        assert ctx_saas.default_rough == 0
        assert ctx_saas.elbow_radius == 12
        assert ctx_saas.is_sketch is False
        assert ctx_saas.canvas_bg == 'dot-grid'

        ctx_wb = ve.RenderContext(style='whiteboard')
        assert ctx_wb.default_rough == 2
        assert ctx_wb.is_sketch is True
        assert ctx_wb.canvas_bg == 'plain'

    def test_shadow_emits_tokenized_under_layer_with_zero_lint_errors(self):
        spec = {
            'style': 'modern-saas',
            'elements': [
                {'t': 'box', 'id': 'b1', 'x': 0, 'y': 0, 'w': 140, 'h': 60, 'text': 'Auto Soft', 'fill': 'l4', 'color': 'l4'},
                {'t': 'box', 'id': 'b2', 'x': 200, 'y': 0, 'w': 140, 'h': 60, 'text': 'Hard', 'shadow': 'hard', 'fill': 'orange', 'color': 'orange'},
                {'t': 'box', 'id': 'b3', 'x': 400, 'y': 0, 'w': 140, 'h': 60, 'text': 'No Shadow', 'shadow': False},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        ctx = ve.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        by_id = {e['id']: e for e in sk if 'id' in e}
        assert 'b1~shd~0' in by_id and by_id['b1~shd~0']['opacity'] == 28
        assert 'b2~shd~0' in by_id and by_id['b2~shd~0']['opacity'] == 44
        assert 'b3~shd~0' not in by_id
        # Shadows appear BEFORE primary boxes in z-order
        ids_order = [e.get('id') for e in sk]
        assert ids_order.index('b1~shd~0') < ids_order.index('b1')
        conv = VL._synth_conv(sk, raw)
        cung, nhac = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert cung == [] and nhac == []

    def test_canvas_bg_patterns_pass_theme_audit_with_zero_hex_leaks(self):
        base_svg = '<svg viewBox="0 0 200 100" xmlns="http://www.w3.org/2000/svg"><rect x="10" y="10" width="40" height="20" stroke="var(--ink)"/></svg>'
        for bg in ('plain', 'dot-grid', 'grid', 'blueprint'):
            ctx = ve.RenderContext(canvas_bg=bg)
            out = VR.embed_standalone_tokens(base_svg, ctx=ctx)
            if bg == 'plain':
                assert 've-cbg' not in out
            else:
                assert 'id="ve-cbg"' in out
                assert 'var(--grid)' in out
            # Strip <style>...</style> before T.audit (same as standalone test contract)
            import re
            body_only = re.sub(r'<style>.*?</style>', '', out, flags=re.S)
            assert T.audit(body_only) == []

    def test_config_and_dsl_support_canvas_bg_variant_and_new_styles(self):
        assert VCFG.validate_project_config({'style': 'modern-saas', 'canvasBg': 'blueprint', 'variant': 'tile'}) == []
        assert VCFG.validate_project_config({'canvasBg': 'checkerboard'})
        assert VCFG.validate_project_config({'variant': 'hologram'})

        dsl = 'style modern-saas\ncanvasBg grid\nvariant card\na[aws-lambda]: "Order Fn"\nh[hexagon, color=cyan]: "Router"\n'
        sp = VDSL.parse_dsl(dsl)
        assert sp['style'] == 'modern-saas'
        assert sp['canvasBg'] == 'grid'
        assert sp['variant'] == 'card'
        assert sp['elements'][1]['t'] == 'hexagon'
        emitted = VDSL.emit_dsl(sp)
        assert 'canvasBg grid' in emitted and 'variant card' in emitted
