"""Unit tests for Phase P9A: Expanded WCAG tokens, intuitive color aliases, colorMode, and 12 curated palettes."""
from __future__ import annotations

import math
import pytest

import theme as T
import ve
import ve_config as VCFG
import ve_core as VCORE
import ve_dsl as VDSL
import ve_lint as VLINT
import ve_schema as VS

NEW_TOKENS = ('orange', 'cyan', 'emerald', 'indigo', 'magenta', 'gold')
NEW_PALETTES = ('cloud-vivid', 'nord', 'catppuccin', 'tokyo-night', 'solarized', 'forest', 'okabe-ito', 'excalidraw')
ALL_PALETTES = ('default', 'warm', 'slate', 'ocean', 'pastel', *NEW_PALETTES)


def _rgb(hex_c: str) -> tuple[int, int, int]:
    h = hex_c.lstrip('#')
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rel_lum(hex_c: str) -> float:
    r, g, b = [c / 255.0 for c in _rgb(hex_c)]

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast(a: str, b: str) -> float:
    la, lb = _rel_lum(a), _rel_lum(b)
    if la < lb:
        la, lb = lb, la
    return (la + 0.05) / (lb + 0.05)


class TestExpandedTokensAndContrast:
    def test_six_new_tokens_and_fills_registered_in_theme(self):
        for tok in NEW_TOKENS:
            assert tok in T.TOKENS
            assert f'fill-{tok}' in T.FILL_TOKENS
            assert tok in VCORE.ACCENT
            assert tok in VCORE.MAU
            assert f'fill-{tok}' in VCORE.NEN
            light_s, dark_s = T.TOKENS[tok]
            assert light_s != dark_s
            light_f, dark_f = T.FILL_TOKENS[f'fill-{tok}']
            assert light_f != dark_f

    def test_new_tokens_have_safe_rgb_distance_and_wcag_aa_contrast(self):
        for tok in NEW_TOKENS:
            light_s, dark_s = T.TOKENS[tok]
            light_f, dark_f = T.FILL_TOKENS[f'fill-{tok}']
            # Stroke on paper >= 4.5:1 in both light and dark
            assert _contrast(light_s, T.TOKENS['paper'][0]) >= 4.5, f'{tok} light stroke contrast'
            assert _contrast(dark_s, T.TOKENS['paper'][1]) >= 4.5, f'{tok} dark stroke contrast'
            # Ink text on fill >= 4.5:1 in both light and dark
            assert _contrast(T.TOKENS['ink'][0], light_f) >= 4.5, f'fill-{tok} light fill contrast'
            assert _contrast(T.TOKENS['ink'][1], dark_f) >= 4.5, f'fill-{tok} dark fill contrast'
            # Pairwise distance > 30 against all other accent/stroke light hexes and #FF00FF
            ra, ga, ba = _rgb(light_s)
            for other, ohex in T.LIGHT.items():
                if other == tok:
                    continue
                rb, gb, bb = _rgb(ohex)
                d = math.sqrt((ra - rb) ** 2 + (ga - gb) ** 2 + (ba - bb) ** 2)
                assert d > 30, f'{tok} ({light_s}) too close to {other} ({ohex}): {d:.1f}'
            rf, gf, bf = _rgb('#FF00FF')
            assert math.sqrt((ra - rf) ** 2 + (ga - gf) ** 2 + (ba - bf) ** 2) > 30

    def test_color_aliases_resolve_and_validate_cleanly(self):
        assert VCORE.resolve_color_token('blue') == 'l4'
        assert VCORE.resolve_color_token('teal') == 'l3'
        assert VCORE.resolve_color_token('purple') == 'l6'
        assert VCORE.resolve_color_token('red') == 'err'
        assert VCORE.resolve_color_token('green') == 'node'
        assert VCORE.resolve_color_token('aws') == 'orange'
        assert VCORE.resolve_color_token('gcp') == 'l4'
        assert VCORE.resolve_color_token('azure') == 'cyan'
        assert VCORE.resolve_color_token('k8s') == 'indigo'
        assert VCORE.resolve_color_token('orange') == 'orange'

        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 140, 'h': 56, 'text': 'AWS', 'color': 'aws', 'fill': 'aws'},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 0, 'w': 140, 'h': 56, 'text': 'Azure', 'color': 'azure', 'fill': 'sky'},
                {'t': 'box', 'id': 'c', 'x': 400, 'y': 0, 'w': 140, 'h': 56, 'text': 'GCP', 'color': 'gcp', 'fill': 'blue'},
                {'t': 'badge', 'x': 0, 'y': 90, 'n': 1, 'color': 'purple'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve)
        assert errs == [] and warns == []
        sk, raw, _, _, _ = ve.dung(spec['elements'])
        by_id = {e['id']: e for e in sk}
        assert by_id['a']['strokeColor'] == T.LIGHT['orange']
        assert by_id['a']['backgroundColor'] == T.FILL_LIGHT['fill-orange']
        assert by_id['b']['strokeColor'] == T.LIGHT['cyan']
        assert by_id['b']['backgroundColor'] == T.FILL_LIGHT['fill-cyan']
        assert by_id['c']['strokeColor'] == T.LIGHT['l4']

    def test_host_repo_graceful_fallback_when_new_tokens_missing(self, monkeypatch):
        # Simulate an older host repo whose MAU/NEN lack the 6 new tokens
        old_mau = {k: v for k, v in VCORE.MAU.items() if k not in NEW_TOKENS}
        old_nen = {k: v for k, v in VCORE.NEN.items() if k not in {f'fill-{t}' for t in NEW_TOKENS}}
        monkeypatch.setattr(VCORE, 'MAU', old_mau)
        monkeypatch.setattr(VCORE, 'NEN', old_nen)

        assert VCORE.resolve_color_token('orange') == 'heap'
        assert VCORE.resolve_color_token('aws') == 'heap'
        assert VCORE.resolve_color_token('cyan') == 'l3'
        assert VCORE.resolve_color_token('azure') == 'l3'
        assert VCORE.resolve_color_token('emerald') == 'node'
        assert VCORE.resolve_color_token('indigo') == 'l7'
        assert VCORE.resolve_color_token('magenta') == 'hot'
        assert VCORE.resolve_color_token('gold') == 'warn'
        assert VCORE.mau('orange') == old_mau['heap']
        assert VCORE.nen('cyan') == old_nen['fill-l3']


class TestTwelvePalettesAndWCAG:
    def test_all_palettes_registered(self):
        assert tuple(VS.PALETTES.keys()) == ALL_PALETTES

    @pytest.mark.parametrize('pname', NEW_PALETTES)
    def test_new_palettes_pass_wcag_aa_light_and_dark(self, pname):
        pal = VS.load_palette(pname, ve.chet)
        toks = {k: pal['tokens'].get(k, v) for k, v in T.TOKENS.items()}
        fills = {k: pal['fills'].get(k, v) for k, v in T.FILL_TOKENS.items()}
        for idx, mode in ((0, 'light'), (1, 'dark')):
            paper = toks['paper'][idx]
            ink = toks['ink'][idx]
            for k in ('ink', 'l4', 'l3', 'l6', 'l7', 'err', 'node', 'heap', 'hot', *NEW_TOKENS):
                ratio = _contrast(toks[k][idx], paper)
                assert ratio >= 4.5, f'{pname} [{mode}] {k} ({toks[k][idx]}) on {paper} = {ratio:.2f} < 4.5'
            for fk in T.FILL_TOKENS:
                ratio = _contrast(ink, fills[fk][idx])
                assert ratio >= 4.5, f'{pname} [{mode}] ink ({ink}) on {fk} ({fills[fk][idx]}) = {ratio:.2f} < 4.5'

    @pytest.mark.parametrize('pname', ('warm', 'slate', 'ocean', 'pastel'))
    def test_legacy_palettes_have_wcag_compliant_new_tokens(self, pname):
        pal = VS.load_palette(pname, ve.chet)
        toks = {k: pal['tokens'].get(k, v) for k, v in T.TOKENS.items()}
        fills = {k: pal['fills'].get(k, v) for k, v in T.FILL_TOKENS.items()}
        for idx, mode in ((0, 'light'), (1, 'dark')):
            paper = toks['paper'][idx]
            ink = toks['ink'][idx]
            for k in NEW_TOKENS:
                assert _contrast(toks[k][idx], paper) >= 4.5, f'{pname} [{mode}] {k}'
                assert _contrast(ink, fills[f'fill-{k}'][idx]) >= 4.5, f'{pname} [{mode}] fill-{k}'

    def test_standalone_svg_embeds_new_tokens_and_palette_overrides(self):
        pal = VS.load_palette('cloud-vivid', ve.chet)
        svg = '<svg xmlns="http://www.w3.org/2000/svg"><rect stroke="var(--orange)" fill="var(--fill-cyan)"/></svg>'
        out = ve.embed_standalone_tokens(svg, pal=pal)
        assert '--orange:#C2410C' in out
        assert '--fill-cyan:#E0F2FE' in out
        assert '--orange:#FB923C' in out


class TestColorModeAndLintCap:
    def test_color_mode_minimal_default_keeps_elements_uncolored(self):
        spec = {
            'elements': [
                {'t': 'service', 'id': 'api', 'x': 0, 'y': 0, 'w': 140, 'h': 64, 'text': 'API'},
                {'t': 'db', 'id': 'pg', 'x': 220, 'y': 0, 'w': 120, 'h': 80, 'text': 'Postgres'},
            ],
        }
        ctx = VCORE.RenderContext.from_spec(spec)
        assert ctx.color_mode == 'minimal'
        sk, raw, _, _, goc = ve.dung(spec['elements'], ctx=ctx)
        by_id = {e['id']: e for e in sk}
        assert by_id['api']['strokeColor'] == T.LIGHT['ink']

    def test_color_mode_cloud_auto_colors_by_category_and_respects_explicit(self):
        spec = {
            'colorMode': 'cloud',
            'elements': [
                {'t': 'service', 'id': 'api', 'x': 0, 'y': 0, 'w': 140, 'h': 64, 'text': 'API'},
                {'t': 'db', 'id': 'pg', 'x': 220, 'y': 0, 'w': 120, 'h': 80, 'text': 'Postgres'},
                {'t': 'bucket', 'id': 's3', 'x': 440, 'y': 0, 'w': 120, 'h': 76, 'text': 'Bucket'},
                {'t': 'cache', 'id': 'rd', 'x': 660, 'y': 0, 'w': 130, 'h': 68, 'text': 'Redis'},
                {'t': 'queue', 'id': 'sq', 'x': 0, 'y': 140, 'w': 150, 'h': 64, 'text': 'Queue'},
                {'t': 'ai', 'id': 'llm', 'x': 220, 'y': 140, 'w': 140, 'h': 68, 'text': 'LLM'},
                # Explicit color overrides auto-coloring
                {'t': 'service', 'id': 'custom', 'x': 440, 'y': 140, 'w': 140, 'h': 64, 'text': 'Custom', 'color': 'gold'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve)
        assert errs == [] and warns == []
        ctx = VCORE.RenderContext.from_spec(spec)
        assert ctx.color_mode == 'cloud'
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        by_id = {e['id']: e for e in sk}
        assert by_id['api']['strokeColor'] == T.LIGHT['orange']
        assert by_id['custom']['strokeColor'] == T.LIGHT['gold']
        # Lint rule #4 allows up to 8 accents in cloud mode (here 6 accents used -> zero accent warning)
        conv = VLINT._synth_conv(sk, raw)
        cung, nhac = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert not any('accent colors used' in w for w in nhac), nhac

    def test_color_mode_minimal_still_warns_above_3_accents(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'color': 'orange'},
                {'t': 'box', 'id': 'b', 'x': 150, 'y': 0, 'w': 100, 'h': 50, 'color': 'cyan'},
                {'t': 'box', 'id': 'c', 'x': 300, 'y': 0, 'w': 100, 'h': 50, 'color': 'emerald'},
                {'t': 'box', 'id': 'd', 'x': 450, 'y': 0, 'w': 100, 'h': 50, 'color': 'magenta'},
            ],
        }
        ctx = VCORE.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        conv = VLINT._synth_conv(sk, raw)
        _, nhac = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert any('4 accent colors used' in w and 'above 3' in w for w in nhac)

    def test_color_mode_provider_distinguishes_aws_gcp_azure(self):
        spec = {
            'colorMode': 'provider',
            'elements': [
                {'t': 'node', 'id': 'n1', 'preset': 'lambda', 'x': 0, 'y': 0},
                {'t': 'node', 'id': 'n2', 'preset': 'bigquery', 'x': 220, 'y': 0},
                {'t': 'service', 'id': 'n3', 'provider': 'azure', 'x': 440, 'y': 0, 'w': 140, 'h': 64, 'text': 'Azure App'},
            ],
        }
        ctx = VCORE.RenderContext.from_spec(spec)
        sk, _, _, _, goc = ve.dung(spec['elements'], ctx=ctx)
        n1_colors = {e.get('strokeColor') for e in sk if str(e.get('id', '')).startswith('n1') and e.get('strokeColor')}
        n2_colors = {e.get('strokeColor') for e in sk if str(e.get('id', '')).startswith('n2') and e.get('strokeColor')}
        n3_colors = {e.get('strokeColor') for e in sk if str(e.get('id', '')).startswith('n3') and e.get('strokeColor')}
        assert T.LIGHT['orange'] in n1_colors
        assert T.LIGHT['l4'] in n2_colors
        assert T.LIGHT['cyan'] in n3_colors

    def test_config_and_dsl_support_color_mode_and_aliases(self):
        assert VCFG.validate_project_config({'palette': 'cloud-vivid', 'colorMode': 'cloud', 'brand': {'accent': 'aws'}}) == []
        errs = VCFG.validate_project_config({'colorMode': 'rainbow'})
        assert errs and 'colorMode' in errs[0]

        dsl = 'palette "nord"\ncolorMode "cloud"\napi[service, color=aws]: "Orders"\n'
        sp = VDSL.parse_dsl(dsl)
        assert sp['palette'] == 'nord'
        assert sp['colorMode'] == 'cloud'
        assert sp['elements'][0]['color'] == 'aws'
        emitted = VDSL.emit_dsl(sp)
        assert 'colorMode cloud' in emitted
        sp2 = VDSL.parse_dsl(emitted)
        assert sp2['colorMode'] == 'cloud'
