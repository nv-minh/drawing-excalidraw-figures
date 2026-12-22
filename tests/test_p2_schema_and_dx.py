"""Unit tests for Phase P2: JSON Schema validation, curated WCAG palettes, and CLI DX."""
import io
import json
import pathlib
import subprocess
import sys

import pytest

import theme as T
import ve
import ve_schema as VS

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / 'examples').glob('*.json'))


# ───────────────────────── Schema Validation & Drift ─────────────────────────
class TestSchemaValidation:
    def test_all_31_examples_validate_with_zero_errors(self):
        assert len(EXAMPLES) >= 31
        problems = []
        for p in EXAMPLES:
            spec = json.loads(p.read_text(encoding='utf-8'))
            errs, warns = VS.validate_spec(spec, ve, base_dir=p.parent)
            if errs or warns:
                problems.append(f'{p.name}: errs={errs} warns={warns}')
        assert not problems, '\n'.join(problems)

    def test_schema_file_matches_generator_no_drift(self):
        schema_path = ROOT / 'assets' / 'spec.schema.json'
        assert schema_path.is_file(), 'assets/spec.schema.json must exist'
        on_disk = json.loads(schema_path.read_text(encoding='utf-8'))
        generated = VS.generate_json_schema(ve)
        assert on_disk == generated

    def test_unknown_keys_warn_with_difflib_suggestions_and_fail_under_strict(self):
        spec = {
            'styles': 'clean',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'colr': 'l4', 'fillStyl': 'solid'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=False)
        assert errs == []
        assert len(warns) == 3
        assert any("top-level key 'styles'" in w and 'style' in w for w in warns)
        assert any("unknown key 'colr'" in w and 'color' in w for w in warns)
        assert any("unknown key 'fillStyl'" in w and 'fillStyle' in w for w in warns)

        errs_s, warns_s = VS.validate_spec(spec, ve, strict_keys=True)
        assert len(errs_s) == 3
        assert warns_s == []

    def test_unknown_element_type_with_suggestion(self):
        spec = {'elements': [{'t': 'boxx', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50}]}
        errs, _ = VS.validate_spec(spec, ve)
        assert len(errs) == 1
        assert "unknown element type t='boxx'" in errs[0]
        assert 'box' in errs[0]

    def test_invalid_enums_top_level_and_element(self):
        spec = {
            'style': 'comic',
            'target': 'billboard',
            'iconStyle': '3d',
            'strategy': 'unknown-strat',
            'palette': 'neonn',
            'elements': [
                {
                    't': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50,
                    'color': 'chartreuse', 'fill': 'neonpink', 'fillStyle': 'dots',
                    'align': 'justify', 'valign': 'baseline', 'iconPos': 'middle',
                },
                {
                    't': 'arrow', 'from': 'a', 'to': 'a',
                    'fromSide': 'north', 'toSide': 'south', 'route': 'zigzag',
                    'head': 'star', 'labelStyle': 'badge',
                },
                {
                    't': 'frame', 'id': 'f', 'x': 0, 'y': 0, 'w': 200, 'h': 100, 'zone': 'unknown-zone',
                },
            ],
        }
        errs, _ = VS.validate_spec(spec, ve)
        joined = '\n'.join(errs)
        for needle in (
            "style 'comic'", "target 'billboard'", "iconStyle '3d'", "strategy 'unknown-strat'",
            "palette 'neonn'", "color='chartreuse'", "fill='neonpink'", "fillStyle='dots'",
            "align='justify'", "valign='baseline'", "iconPos='middle'",
            "fromSide='north'", "toSide='south'", "route='zigzag'", "head='star'",
            "labelStyle='badge'", "zone='unknown-zone'",
        ):
            assert needle in joined, f'Missing expected error for {needle}'

    def test_missing_relative_and_connector_ids(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'order_api', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'Order'},
                {'t': 'box', 'id': 'b', 'rightOf': 'order_ap', 'w': 120, 'h': 56},
                {'t': 'frame', 'id': 'f', 'contains': ['order_api', 'missing_box']},
                {'t': 'boundary', 'between': ['order_api', 'ghost_node']},
                {'t': 'arrow', 'from': 'order_api', 'to': 'order_ap'},
                {'t': 'pair', 'from': 'order_api', 'to': 'missing_dst'},
                {'t': 'note', 'x': 0, 'y': 100, 'text': 'hi', 'to': 'missing_note_tgt'},
                {'t': 'fanout', 'from': 'missing_src', 'to': ['order_api', 'missing_fan_dst']},
                {'t': 'fanin', 'from': ['missing_fan_src'], 'to': 'missing_hub'},
            ],
        }
        errs, _ = VS.validate_spec(spec, ve)
        joined = '\n'.join(errs)
        assert "rightOf='order_ap'" in joined and 'order_api' in joined
        assert "contains[1]: unknown id 'missing_box'" in joined
        assert "between[1]: unknown id 'ghost_node'" in joined
        assert "to='order_ap'" in joined and 'order_api' in joined
        assert "to='missing_dst'" in joined
        assert "to='missing_note_tgt'" in joined
        assert "from='missing_src'" in joined
        assert "to[1]: unknown id 'missing_fan_dst'" in joined
        assert "from[0]: unknown id 'missing_fan_src'" in joined
        assert "to='missing_hub'" in joined

    def test_prefixed_group_internal_ids_do_not_false_positive(self):
        spec = {
            'elements': [
                {
                    't': 'group', 'prefix': 'g1_',
                    'elements': [
                        {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A'},
                        {'t': 'box', 'id': 'b', 'x': 200, 'y': 0, 'w': 100, 'h': 50, 'text': 'B'},
                        {'t': 'arrow', 'from': 'a', 'to': 'b'},
                    ],
                },
            ],
        }
        errs, warns = VS.validate_spec(spec, ve)
        assert errs == [] and warns == []

    def test_missing_sequence_and_swimlane_ids(self):
        spec = {
            'elements': [
                {
                    't': 'sequence', 'x': 0, 'y': 0,
                    'actors': [
                        {'id': 'client', 'label': 'Client'},
                        {'id': 'server', 'label': 'Server', 'preset': 'bogus_preset'},
                    ],
                    'messages': [
                        {'from': 'client', 'to': 'servr', 'text': 'req'},
                        {'activate': 'ghost_actor'},
                    ],
                },
                {
                    't': 'swimlane', 'x': 0, 'y': 300,
                    'lanes': [{'id': 'user', 'label': 'User'}],
                    'nodes': [
                        {'id': 'n1', 'lane': 'usr', 'row': 0, 'text': 'Step 1', 'preset': 'no_such_pre'},
                    ],
                    'edges': [
                        {'from': 'n1', 'to': 'n2'},
                    ],
                },
            ],
        }
        errs, _ = VS.validate_spec(spec, ve)
        joined = '\n'.join(errs)
        assert "actors[1]: unknown preset 'bogus_preset'" in joined
        assert "messages[0]: to='servr'" in joined and 'server' in joined
        assert "messages[1]: activate='ghost_actor'" in joined
        assert "nodes[0]: lane='usr'" in joined and 'user' in joined
        assert "nodes[0]: unknown preset 'no_such_pre'" in joined
        assert "edges[0]: to='n2'" in joined

    def test_invalid_presets_and_icons(self):
        spec = {
            'elements': [
                {'t': 'node', 'id': 'n0', 'x': 0, 'y': 0},
                {'t': 'node', 'id': 'n1', 'x': 100, 'y': 0, 'preset': 'postgrs'},
                {'t': 'box', 'id': 'b1', 'x': 200, 'y': 0, 'w': 120, 'h': 56, 'icon': 'totally_fake_icon_xyz'},
                {'t': 'icon', 'id': 'i1', 'x': 350, 'y': 0, 'name': 'nonexistent_logo_999'},
            ],
        }
        errs, _ = VS.validate_spec(spec, ve)
        joined = '\n'.join(errs)
        assert "missing required 'preset'" in joined
        assert "preset='postgrs'" in joined and 'postgres' in joined
        assert "icon='totally_fake_icon_xyz'" in joined
        assert "name='nonexistent_logo_999'" in joined

    def test_non_positive_and_invalid_dimensions(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 0, 'h': -20, 'opacity': 150, 'weight': -2},
                {'t': 'box', 'id': 'b', 'x': float('nan'), 'y': 0, 'w': 100, 'h': 50},
                {'t': 'table', 'id': 'tbl', 'x': 0, 'y': 100, 'cols': [80, -10], 'rows': [['a', 'b', 'extra']]},
                {'t': 'plot', 'id': 'plt', 'x': 0, 'y': 200, 'w': 200, 'h': 100, 'bars': [{'label': 'A'}]},
            ],
        }
        errs, _ = VS.validate_spec(spec, ve)
        joined = '\n'.join(errs)
        assert 'w must be a positive finite number' in joined
        assert 'h must be a positive finite number' in joined
        assert 'opacity must be 0..100' in joined
        assert 'weight must be >= 0' in joined
        assert 'x must be a finite number' in joined
        assert 'cols[1]: column width must be positive' in joined
        assert 'rows[0]: row has 3 cells, exceeds 2 columns' in joined
        assert "bars[0]: bar missing finite numeric 'value'" in joined


# ───────────────────────── Palettes & WCAG Contrast ─────────────────────────
class TestPalettesAndContrast:
    @pytest.mark.parametrize('name', ['default', 'warm', 'slate', 'ocean', 'pastel'])
    def test_builtin_palettes_load_cleanly(self, name):
        pal = VS.load_palette(name, ve.chet)
        assert pal['name'] == name
        if name == 'default':
            assert pal['tokens'] == {} and pal['fills'] == {}
        else:
            assert 'ink' in pal['tokens'] and 'paper' in pal['tokens']
            assert 'fill-l4' in pal['fills']

    def test_custom_palette_json_files_and_error(self, tmp_path):
        # Format 1: {tokens: {k: [light, dark]}, fills: {k: [light, dark]}}
        p1 = tmp_path / 'brand.json'
        p1.write_text(json.dumps({
            'tokens': {'l4': ['#1133AA', '#88AAFF'], 'ink': ['#101010', '#F5F5F5']},
            'fills': {'l4': ['#DCE6FF', '#1E2A55']},
        }), encoding='utf-8')
        pal1 = VS.load_palette(str(p1), ve.chet)
        assert pal1['name'] == 'brand'
        assert pal1['tokens']['l4'] == ('#1133AA', '#88AAFF')
        assert pal1['fills']['fill-l4'] == ('#DCE6FF', '#1E2A55')

        # Format 2: {light: {...}, dark: {...}, fillLight: {...}, fillDark: {...}}
        p2 = tmp_path / 'brand2.json'
        p2.write_text(json.dumps({
            'light': {'l4': '#005577'},
            'dark': {'l4': '#66CCEE'},
            'fillLight': {'l4': '#D0F0FA'},
            'fillDark': {'l4': '#103545'},
        }), encoding='utf-8')
        pal2 = VS.load_palette(str(p2), ve.chet)
        assert pal2['tokens']['l4'] == ('#005577', '#66CCEE')
        assert pal2['fills']['fill-l4'] == ('#D0F0FA', '#103545')

        # Unknown palette name raises Loi with difflib hint
        with pytest.raises(ve.Loi, match='ocean'):
            VS.load_palette('oceann', ve.chet)

    def test_palette_css_and_standalone_svg_and_trang_injection(self, tmp_path):
        assert VS.palette_css(VS.load_palette('default', ve.chet)) == ''

        ocean = VS.load_palette('ocean', ve.chet)
        css_page = VS.palette_css(ocean, scoped_svg=False)
        assert ':root,:root[data-theme="light"]{' in css_page
        assert ':root[data-theme="dark"]{' in css_page
        assert '@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){' in css_page
        assert '--l4:#006D9C' in css_page and '--l4:#56BFE8' in css_page

        sample_svg = '<svg viewBox="0 0 100 50" xmlns="http://www.w3.org/2000/svg"><path stroke="var(--l4)"/></svg>'
        standalone = ve.embed_standalone_tokens(sample_svg, pal=ocean)
        assert 'data-ve-fig="1"' in standalone
        assert ':root{' not in standalone
        assert '--l4:#006D9C' in standalone and '--l4:#56BFE8' in standalone
        assert '--fill-l4:#CBEAF7' in standalone and '--fill-l4:#133C52' in standalone

        page_html = ve.trang([('fig1', sample_svg, 100, 'Cap')], tmp_path / 'out.html', 'Title', None, 'en', pal=ocean)
        assert ':root[data-theme="dark"]{' in page_html
        assert '--l4:#006D9C' in page_html and '--l4:#56BFE8' in page_html

    def test_remap_exca_palette_remaps_canonical_light_hexes(self):
        ocean = VS.load_palette('ocean', ve.chet)
        els = [
            {
                'id': 'b1', 'type': 'rectangle',
                'strokeColor': T.LIGHT['l4'],
                'backgroundColor': T.FILL_LIGHT['fill-l4'],
                'text': f'Literal {T.LIGHT["l4"]} stays untouched',
            },
            {
                'id': 't1', 'type': 'text',
                'strokeColor': T.LIGHT['ink'],
                'backgroundColor': 'transparent',
            },
        ]
        remapped = VS.remap_exca_palette(els, ocean)
        assert remapped[0]['strokeColor'] == ocean['tokens']['l4'][0]
        assert remapped[0]['backgroundColor'] == ocean['fills']['fill-l4'][0]
        assert remapped[0]['text'] == els[0]['text']
        assert remapped[1]['strokeColor'] == ocean['tokens']['ink'][0]
        assert remapped[1]['backgroundColor'] == 'transparent'
        # Default palette is a no-op
        default_pal = VS.load_palette('default', ve.chet)
        assert VS.remap_exca_palette(els, default_pal) == els

    @pytest.mark.parametrize('name', ['default', 'warm', 'slate', 'ocean', 'pastel'])
    def test_wcag_aa_contrast_all_builtin_palettes_light_and_dark(self, name):
        pal = VS.load_palette(name, ve.chet)
        toks = {**T.UI_TOKENS, **T.TOKENS}
        toks.update(pal['tokens'])
        fills = dict(T.FILL_TOKENS)
        fills.update(pal['fills'])
        for mode, idx in (('light', 0), ('dark', 1)):
            ink = toks['ink'][idx]
            for bg_key in ('paper', 'card', 'bg'):
                ratio = ve._tuong_phan(ink, toks[bg_key][idx])
                assert ratio >= 4.5, f'{name} ({mode}): ink on {bg_key} is {ratio:.2f}:1 (< 4.5:1)'
            for fill_key, fpair in fills.items():
                ratio = ve._tuong_phan(ink, fpair[idx])
                assert ratio >= 4.5, f'{name} ({mode}): ink on {fill_key} is {ratio:.2f}:1 (< 4.5:1)'


# ───────────────────────── CLI DX, Pre-flight & Single-pass ─────────────────────────
class TestCliDxAndPreflight:
    def test_doc_co_parses_all_p2_flags_and_equals_syntax(self):
        co, specs = ve.doc_co([
            'a.json', '--validate', '--dry-run', '--strict', '--watch',
            '--scale=2', '--svg-only', '--no-png', '--json', '--palette=ocean',
            '-o', '/tmp/out', '--', '--literal-name.json',
        ])
        assert specs == ['a.json', '--literal-name.json']
        assert co['--validate'] is True
        assert co['--dry-run'] is True
        assert co['--strict'] is True
        assert co['--watch'] is True
        assert co['--scale'] == '2'
        assert co['--svg-only'] is True
        assert co['--no-png'] is True
        assert co['--json'] is True
        assert co['--palette'] == 'ocean'
        assert co['--out'] == '/tmp/out'

    @pytest.mark.parametrize('bad_scale', ['0', '-1', '0.49', '4.1', 'abc', 'nan', 'inf'])
    def test_invalid_scale_raises_loi(self, bad_scale):
        with pytest.raises(ve.Loi, match='--scale'):
            ve.chay({'--lib': [], '--scale': bad_scale}, [])

    def test_dry_run_and_validate_run_without_chromium(self, monkeypatch, capsys):
        def _boom():
            raise AssertionError('Chromium / engine must not be loaded in dry-run!')
        monkeypatch.setattr(ve, '_engine', _boom)

        sample = str(ROOT / 'examples' / '11-sequence.json')
        rc1 = ve.chay({'--lib': [], '--dry-run': True}, [sample])
        out1 = capsys.readouterr().out
        assert rc1 == 0
        assert '✓ 11-sequence:' in out1 and 'dry-run' in out1

        rc2 = ve.chay({'--lib': [], '--validate': True}, [sample])
        out2 = capsys.readouterr().out
        assert rc2 == 0
        assert '✓ 11-sequence:' in out2

    def test_preflight_blocks_schema_errors_before_chromium(self, tmp_path, monkeypatch, capsys):
        def _boom():
            raise AssertionError('Chromium must not launch when pre-flight fails!')
        monkeypatch.setattr(ve, '_engine', _boom)

        bad = tmp_path / 'bad.json'
        bad.write_text(json.dumps({
            'elements': [{'t': 'boxx', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50}],
        }), encoding='utf-8')
        rc = ve.chay({'--lib': []}, [str(bad)])
        captured = capsys.readouterr()
        assert rc == 1
        assert "unknown element type t='boxx'" in captured.out

    def test_strict_promotes_warnings_to_failure(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(ve, '_engine', lambda: (_ for _ in ()).throw(AssertionError('no browser')))
        spec_file = tmp_path / 'warn.json'
        spec_file.write_text(json.dumps({
            'styles': 'sketch',  # unknown top-level key -> warning normally, error under --strict
            'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'OK'}],
        }), encoding='utf-8')

        rc_normal = ve.chay({'--lib': [], '--dry-run': True}, [str(spec_file)])
        capsys.readouterr()
        assert rc_normal == 0

        rc_strict = ve.chay({'--lib': [], '--dry-run': True, '--strict': True}, [str(spec_file)])
        capsys.readouterr()
        assert rc_strict == 1

    def test_json_output_emits_pure_json_on_stdout(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(ve, '_engine', lambda: (_ for _ in ()).throw(AssertionError('no browser')))
        good = str(ROOT / 'examples' / '27-matrix-2x2.json')
        bad = tmp_path / 'bad.json'
        bad.write_text(json.dumps({'elements': [{'t': 'node', 'id': 'n', 'x': 0, 'y': 0, 'preset': 'bad_pre'}]}), encoding='utf-8')

        rc = ve.chay({'--lib': [], '--dry-run': True, '--json': True, '--palette': 'warm'}, [good, str(bad)])
        captured = capsys.readouterr()
        assert rc == 1
        data = json.loads(captured.out)
        assert isinstance(data, list) and len(data) == 2
        assert data[0]['ok'] is True and data[0]['dryRun'] is True and data[0]['palette'] == 'warm'
        assert data[1]['ok'] is False and len(data[1]['errors']) >= 1

    def test_cli_errors_go_to_stderr(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, 'argv', ['ve.py', '--unknown-flag-xyz'])
        rc = ve.main()
        captured = capsys.readouterr()
        assert rc == 1
        assert captured.out == ''
        assert 'unknown option --unknown-flag-xyz' in captured.err

        monkeypatch.setattr(sys, 'argv', ['ve.py', '--scale', '99'])
        rc2 = ve.main()
        captured2 = capsys.readouterr()
        assert rc2 == 1
        assert captured2.out == ''
        assert '--scale' in captured2.err

    def test_svg_only_and_no_png_flags_set_global(self, monkeypatch):
        monkeypatch.setattr(ve, '_engine', lambda: (_ for _ in ()).throw(AssertionError('no browser')))
        sample = str(ROOT / 'examples' / '11-sequence.json')
        ve.chay({'--lib': [], '--dry-run': True, '--svg-only': True}, [sample])
        assert ve.SVG_ONLY is True
        ve.chay({'--lib': [], '--dry-run': True}, [sample])
        assert ve.SVG_ONLY is False
        ve.chay({'--lib': [], '--dry-run': True, '--no-png': True}, [sample])
        assert ve.SVG_ONLY is True
        ve.SVG_ONLY = False

    def test_single_pass_nap_preloaded_and_dich_bang(self, tmp_path):
        spec_path = tmp_path / 'dummy.json'
        spec_path.write_text('NOT READ WHEN PRELOADED', encoding='utf-8')
        pre = {'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'Xin chào'}]}
        els = ve.nap(spec_path, preloaded=pre)
        assert len(els) == 1 and els[0]['text'] == 'Xin chào'
        # Deep copy protects caller's dict from mutation
        els[0]['text'] = 'Mutated'
        assert pre['elements'][0]['text'] == 'Xin chào'

        # dich() with preloaded `bang` does not require labels file on disk and preserves 4-tuple return
        els2, cap2, thieu, dai = ve.dich(spec_path, 'en', pre['elements'], 'Chú thích',
                                         bang={'Xin chào': 'Hello', 'Chú thích': 'Caption'})
        assert els2[0]['text'] == 'Hello'
        assert cap2 == 'Caption'
        assert thieu == []
        assert isinstance(dai, list)

    def test_watch_deps_includes_extends_chain_and_labels(self):
        p2 = ROOT / 'examples' / '17b-progressive-2.json'
        p1 = ROOT / 'examples' / '17a-progressive-1.json'
        deps = ve._watch_deps(p2, lang='en')
        assert p2.resolve() in deps
        assert p1.resolve() in deps
        assert ve.file_nhan(p2, 'en').resolve() in deps

    def test_kiem_tra_checks_node_version_and_bundle_freshness(self, tmp_path, monkeypatch, capsys):
        slim, full = tmp_path / 've.bundle.js', tmp_path / 'exca.bundle.js'     # a fresh clone has no built ones
        slim.touch()
        full.touch()

        class _FakeBrowser:
            def close(self):
                pass

        class _FakeChromium:
            def launch(self, **kw):
                return _FakeBrowser()

        class _FakePW:
            chromium = _FakeChromium()
            def __enter__(self):
                return self
            def __exit__(self, *a):
                pass

        class _FakeEng:
            VE_BUNDLE = slim
            BUNDLE = full
            def __init__(self, stale):
                self._stale = stale
            def _bundle_stale(self, target=None):
                return self._stale

        import playwright.sync_api as pw_api
        monkeypatch.setattr(pw_api, 'sync_playwright', lambda: _FakePW())

        # Case 1: Node v22 + fresh bundle -> exit 0
        monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a[0], 0, 'v22.14.0\n', ''))
        monkeypatch.setattr(ve, '_engine', lambda: _FakeEng(stale=False))
        rc_ok = ve.kiem_tra()
        out_ok = capsys.readouterr().out
        assert rc_ok == 0
        assert 'Node.js v22.14.0 (>= 20.11)' in out_ok
        assert 'Excalidraw slim bundle (fresh)' in out_ok

        # Case 2: Old Node v18 -> exit 1
        monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a[0], 0, 'v18.19.0\n', ''))
        rc_old = ve.kiem_tra()
        out_old = capsys.readouterr().out
        assert rc_old == 1
        assert '✗ Node.js v18.19.0' in out_old

        # Case 3: Stale ve.bundle.js -> exit 1
        monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a[0], 0, 'v22.14.0\n', ''))
        monkeypatch.setattr(ve, '_engine', lambda: _FakeEng(stale=True))
        rc_stale = ve.kiem_tra()
        out_stale = capsys.readouterr().out
        assert rc_stale == 1
        assert 'stale' in out_stale
