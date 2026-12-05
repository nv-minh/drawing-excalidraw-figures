"""Unit tests for Phase P3b: RenderContext isolation, modular split (ve_core/ve_lint/ve_render/ve),
programmatic APIs (`build_spec`, `render_spec`), and 100% backward compatibility of `ve` facade."""
import ast
import json
import pathlib

import pytest

import ve
import ve_core
import ve_lint
import ve_render
import ve_schema as VS

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'

SAMPLE_SPEC_ELS = [
    {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'Gateway', 'color': 'l4', 'fill': 'l4'},
    {'t': 'box', 'id': 'b', 'x': 240, 'y': 100, 'w': 120, 'h': 56, 'text': 'Orders'},
    {'t': 'arrow', 'id': 'e1', 'from': 'a', 'to': 'b', 'route': 'hv', 'text': 'gRPC'},
]


class TestRenderContext:
    def test_defaults_and_style_target_helpers(self):
        ctx = ve_core.RenderContext()
        assert ctx.style == 'sketch'
        assert ctx.target == 'article'
        assert ctx.cot == 666
        assert ctx.max_w == 888
        assert ctx.max_h == 900
        assert ctx.elbow_radius == 0
        assert ctx.default_rough == 1
        assert ctx.default_sharp is False
        assert ctx.is_sketch is True
        assert ctx.scale == 1.0
        assert ctx.svg_only is False
        assert ctx.palette['name'] == 'default'

        ctx.apply_style('clean')
        assert ctx.style == 'clean'
        assert ctx.elbow_radius == 10
        assert ctx.default_rough == 0
        assert ctx.default_sharp is False
        assert ctx.is_sketch is False

        ctx.apply_style('blueprint')
        assert ctx.style == 'blueprint'
        assert ctx.elbow_radius == 4
        assert ctx.default_rough == 0
        assert ctx.default_sharp is True

        ctx.apply_target('slide')
        assert ctx.target == 'slide'
        assert ctx.cot == 1180
        assert ctx.max_w == 1280
        assert ctx.max_h == 680

        with pytest.raises(ve_core.Loi, match="style 'comic'"):
            ctx.apply_style('comic')
        with pytest.raises(ve_core.Loi, match="target 'billboard'"):
            ctx.apply_target('billboard')

    def test_copy_and_from_dict_aliases(self):
        c1 = ve_core.RenderContext.from_dict({
            'style': 'clean',
            'target': 'docs',
            'palette': 'ocean',
            'jumps': True,
            'autoRoute': True,
            'autoSpread': False,
            'standaloneSvg': True,
            'transparent': True,
            'svgOnly': True,
            'scale': 2,
            'iconStyle': 'vector',
        })
        assert c1.style == 'clean'
        assert c1.elbow_radius == 10
        assert c1.cot == 1040
        assert c1.palette['name'] == 'ocean'
        assert c1.line_jumps is True
        assert c1.auto_route is True
        assert c1.auto_spread is False
        assert c1.standalone_svg is True
        assert c1.transparent_png is True
        assert c1.svg_only is True
        assert c1.scale == 2.0
        assert c1.icon_style == 'vector'

        c2 = c1.copy(style='blueprint', target='slide')
        assert c2.style == 'blueprint'
        assert c2.elbow_radius == 4
        assert c2.cot == 1180 and c2.max_h == 680
        # Original c1 untouched; palette deep-copied
        assert c1.style == 'clean'
        assert c1.elbow_radius == 10
        c2.palette['tokens']['ink'] = ('#000000', '#ffffff')
        assert c1.palette['tokens'].get('ink') != ('#000000', '#ffffff')


class TestRenderContextIsolation:
    def test_alternating_styles_isolated_without_mutating_globals(self):
        ctx_clean = ve_core.RenderContext(style='clean')
        ctx_bp = ve_core.RenderContext(style='blueprint')
        ctx_sketch = ve_core.RenderContext(style='sketch')

        snap = ve_core.ctx_from_module(ve).to_dict()

        for _ in range(2):
            sk_c, _, _, _, _ = ve.dung(SAMPLE_SPEC_ELS, ctx=ctx_clean)
            sk_b, _, _, _, _ = ve.dung(SAMPLE_SPEC_ELS, ctx=ctx_bp)
            sk_s, _, _, _, _ = ve.dung(SAMPLE_SPEC_ELS, ctx=ctx_sketch)

            box_c = next(o for o in sk_c if o['id'] == 'a')
            box_b = next(o for o in sk_b if o['id'] == 'a')
            box_s = next(o for o in sk_s if o['id'] == 'a')

            assert box_c['roughness'] == 0 and box_c['roundness'] == {'type': 3}
            assert box_b['roughness'] == 0 and box_b['roundness'] is None
            assert box_s['roughness'] == 1 and box_s['roundness'] == {'type': 3}

            # Clean (elbow_radius=10) and blueprint (elbow_radius=4) fillet the 3-point hv elbow; sketch (0) keeps 3 points
            arr_c = next(o for o in sk_c if o['id'] == 'e1')
            arr_b = next(o for o in sk_b if o['id'] == 'e1')
            arr_s = next(o for o in sk_s if o['id'] == 'e1')
            assert len(arr_c['points']) > 3
            assert len(arr_b['points']) > 3
            assert len(arr_s['points']) == 3

        assert ve_core.ctx_from_module(ve).to_dict() == snap

    def test_explicit_ctx_ignores_mutated_module_globals(self, monkeypatch):
        monkeypatch.setattr(ve, 'STYLE', 'blueprint')
        monkeypatch.setattr(ve, 'ELBOW_RADIUS', 14)
        monkeypatch.setattr(ve, 'LINE_JUMPS', True)
        monkeypatch.setattr(ve, 'ICON_STYLE', 'none')

        ctx_sketch = ve_core.RenderContext(style='sketch', elbow_radius=0, line_jumps=False, icon_style='brand')
        spec = SAMPLE_SPEC_ELS + [
            {'t': 'node', 'id': 'pg', 'preset': 'postgres', 'x': 0, 'y': 140},
        ]
        sk, *_ = ve.dung(spec, ctx=ctx_sketch)
        box_a = next(o for o in sk if o['id'] == 'a')
        arr = next(o for o in sk if o['id'] == 'e1')
        assert box_a['roughness'] == 1
        assert box_a['roundness'] == {'type': 3}
        assert len(arr['points']) == 3
        # Brand icon rendered despite ve.ICON_STYLE == 'none'
        assert any(o.get('type') == 'image' for o in sk)

    def test_lint_and_render_helpers_respect_ctx_without_touching_globals(self, tmp_path):
        txt = {'type': 'text', 'id': 't1', 'x': 100, 'y': 0, 'width': 100, 'height': 20, 'text': 'Hello', 'textAlign': 'left'}
        ctx_sketch = ve_core.RenderContext(style='sketch')
        ctx_clean = ve_core.RenderContext(style='clean')
        assert ve_lint.ngang_ve(txt, ctx=ctx_sketch) == (100, 188.0)
        assert ve_lint.ngang_ve(txt, ctx=ctx_clean) == (100, 200)

        conv = [{'type': 'rectangle', 'id': 'a', 'x': 0, 'y': 0, 'width': 1100, 'height': 740}]
        ctx_slide = ve_core.RenderContext(target='slide')
        ctx_article = ve_core.RenderContext(target='article')
        nudges_slide = ve_lint.kich_thuoc(conv, 1100, 740, ctx_slide.cot, ctx=ctx_slide)
        nudges_art = ve_lint.kich_thuoc(conv, 1100, 740, ctx_article.cot, ctx=ctx_article)
        assert any('680px' in n for n in nudges_slide)
        assert any('units wide' in n for n in nudges_art)

        sample_svg = '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg"><path stroke="var(--l4)"/></svg>'
        ctx_ocean = ve_core.RenderContext(palette='ocean', target='slide')
        standalone = ve_render.embed_standalone_tokens(sample_svg, ctx=ctx_ocean)
        assert VS.PALETTES['ocean']['tokens']['l4'][0] in standalone
        html_page = ve_render.trang([('f1', sample_svg, 100, 'Cap')], tmp_path / 'p.html', 'T', None, 'en', ctx=ctx_ocean)
        assert 'max-width:1246px' in html_page  # 1180 + 66
        assert VS.PALETTES['ocean']['tokens']['l4'][0] in html_page
        # Global ve.PALETTE and ve.COT untouched
        assert ve.PALETTE['name'] == 'default'
        assert ve.COT == 666


class TestProgrammaticAPIs:
    def test_build_spec_dict_list_path_and_i18n(self):
        snap = ve_core.ctx_from_module(ve).to_dict()

        # 1. Dict spec with embedded style + palette
        res_dict = ve_core.build_spec({
            'style': 'blueprint',
            'palette': 'warm',
            'caption': 'Order flow',
            'elements': SAMPLE_SPEC_ELS,
        })
        assert res_dict['ctx'].style == 'blueprint'
        assert res_dict['ctx'].palette['name'] == 'warm'
        assert res_dict['caption'] == 'Order flow'
        assert len(res_dict['precomputed']) == 5
        box_a = next(o for o in res_dict['skeleton'] if o['id'] == 'a')
        assert box_a['roughness'] == 0 and box_a['roundness'] is None

        # 2. Raw element list + explicit ctx
        res_list = ve_core.build_spec(SAMPLE_SPEC_ELS, ctx=ve_core.RenderContext(style='clean'))
        box_a2 = next(o for o in res_list['skeleton'] if o['id'] == 'a')
        assert box_a2['roughness'] == 0 and box_a2['roundness'] == {'type': 3}

        # 3. File path with `extends`
        prog2 = ROOT / 'examples' / '17b-progressive-2.json'
        res_file = ve_core.build_spec(prog2)
        assert len(res_file['skeleton']) >= 10
        assert res_file['errors'] == []

        # 4. In-memory translation via labels dict
        res_tr = ve_core.build_spec(
            {'caption': 'Luồng', 'elements': [{'t': 'box', 'id': 'x', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'text': 'Cổng'}]},
            lang='en', labels={'Luồng': 'Flow', 'Cổng': 'Gateway'},
        )
        assert res_tr['caption'] == 'Flow'
        assert res_tr['elements'][0]['text'] == 'Gateway'

        assert ve_core.ctx_from_module(ve).to_dict() == snap

    def test_render_spec_dry_run_and_error_handling_without_chromium(self, tmp_path, monkeypatch):
        def _boom():
            raise AssertionError('Chromium must not start in dry_run or on schema error!')
        monkeypatch.setattr(ve_render, '_engine', _boom)
        snap = ve_core.ctx_from_module(ve).to_dict()

        # Valid dict dry-run
        ctx = ve_core.RenderContext(style='clean', palette='slate')
        res = ve_render.render_spec({'elements': SAMPLE_SPEC_ELS}, tmp_path, name='demo', ctx=ctx, dry_run=True)
        assert res['ok'] is True
        assert res['dryRun'] is True
        assert res['style'] == 'clean'
        assert res['palette'] == 'slate'
        assert res['elements'] > 0
        assert res['errors'] == []

        # Invalid spec fails fast without Chromium
        bad = ve_render.render_spec(
            {'elements': [{'t': 'boxx', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50}]},
            tmp_path, name='bad', dry_run=False,
        )
        assert bad['ok'] is False
        assert any("boxx" in e for e in bad['errors'])

        # Caller ctx and globals untouched
        assert ctx.standalone_svg is False
        assert ve_core.ctx_from_module(ve).to_dict() == snap

    def test_chay_with_explicit_ctx_does_not_mutate_ve_globals(self, monkeypatch):
        monkeypatch.setattr(ve, '_engine', lambda: (_ for _ in ()).throw(AssertionError('no browser')))
        ve.SVG_ONLY = False
        ve.STYLE = 'sketch'
        sample = str(ROOT / 'examples' / '34-clean-slide-blueprint.json')
        ctx = ve_core.RenderContext(style='clean', svg_only=True)
        rc = ve.chay({'--lib': [], '--dry-run': True}, [sample], ctx=ctx)
        assert rc == 0
        assert ve.SVG_ONLY is False
        assert ve.STYLE == 'sketch'


class TestBackwardCompatAndStructure:
    def test_legacy_global_mutation_still_reflected_in_ve_dung_and_soat(self, monkeypatch):
        monkeypatch.setattr(ve, 'STYLE', 'blueprint')
        sk, raw, hinh, lint_arrows, els = ve.dung(SAMPLE_SPEC_ELS)
        assert len((sk, raw, hinh, lint_arrows, els)) == 5
        box_a = next(o for o in sk if o['id'] == 'a')
        assert box_a['roughness'] == 0 and box_a['roundness'] is None
        assert ve.ngang_ve({'x': 0, 'width': 100, 'textAlign': 'left'}) == (0, 100)

        monkeypatch.setattr(ve, 'STYLE', 'sketch')
        sk2, *_ = ve.dung(SAMPLE_SPEC_ELS)
        box_a2 = next(o for o in sk2 if o['id'] == 'a')
        assert box_a2['roughness'] == 1 and box_a2['roundness'] == {'type': 3}
        assert ve.ngang_ve({'x': 0, 'width': 100, 'textAlign': 'left'}) == (0, 88.0)

    def test_dich_4_tuple_and_schema_parity(self, tmp_path):
        els, cap, thieu, dai = ve.dich(
            tmp_path / 'a.json', 'en',
            [{'t': 'box', 'id': 'x', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'Xin chào'}],
            'Chú thích',
            bang={'Xin chào': 'Hello', 'Chú thích': 'Caption'},
        )
        assert els[0]['text'] == 'Hello' and cap == 'Caption' and thieu == [] and isinstance(dai, list)

        on_disk = json.loads((ROOT / 'assets' / 'spec.schema.json').read_text(encoding='utf-8'))
        assert VS.generate_json_schema(ve) == on_disk
        assert VS.generate_json_schema(ve_core) == on_disk

    def test_modular_split_structure_and_unidirectional_imports(self):
        for fname in ('ve_core.py', 've_lint.py', 've_render.py', 've.py'):
            assert (SCRIPTS / fname).is_file(), f'missing scripts/{fname}'

        ve_lines = len((SCRIPTS / 've.py').read_text(encoding='utf-8').splitlines())
        assert ve_lines < 400, f'scripts/ve.py should be a slim facade (<400 lines), got {ve_lines}'

        # None of ve_core, ve_lint, ve_render may import `ve` (strict DAG, zero circularity)
        for mod_name in ('ve_core.py', 've_lint.py', 've_render.py'):
            tree = ast.parse((SCRIPTS / mod_name).read_text(encoding='utf-8'))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module)
            assert 've' not in imported, f'{mod_name} must not import ve'
