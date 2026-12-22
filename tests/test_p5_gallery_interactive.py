"""Regression tests for Phase P5 Item #9: Interactive Gallery Playground on docs/index.html."""
from __future__ import annotations

import pathlib
import re
import sys
import xml.etree.ElementTree as ET

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT / 'scripts'), str(ROOT / 'engine')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_gallery_demos as BGD  # noqa: E402
import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_schema as VS  # noqa: E402

DOCS_HTML = ROOT / 'docs' / 'index.html'
INTERACTIVE_DIR = ROOT / 'docs' / 'images' / 'interactive'
HERO_DIR = ROOT / 'docs' / 'images' / 'hero'

EXPECTED_DEMOS = tuple(d['slug'] for d in BGD.DEMOS)
EXPECTED_STYLES = tuple(ve.STYLE_PRESETS)
EXPECTED_PALETTES = tuple(VS.PALETTES)
EXPECTED_SVGS = [f'{slug}-{st}.svg' for slug in EXPECTED_DEMOS for st in EXPECTED_STYLES]


def _parse_css_vars(block: str) -> dict[str, str]:
    return dict(re.findall(r'--([a-z0-9-]+)\s*:\s*([^;]+);', block))


class TestInteractiveGallerySvgs:
    def test_every_demo_exists_in_every_style_and_nothing_else(self):
        assert INTERACTIVE_DIR.is_dir(), f'Missing directory: {INTERACTIVE_DIR}'
        on_disk = sorted(p.name for p in INTERACTIVE_DIR.iterdir() if p.is_file() and p.name != '.DS_Store')
        assert on_disk == sorted(EXPECTED_SVGS), f'Expected {sorted(EXPECTED_SVGS)}, found {on_disk}'

    def test_svgs_are_valid_xml_pass_theme_audit_and_stay_compact(self):
        total_bytes = 0
        for fname in EXPECTED_SVGS:
            path = INTERACTIVE_DIR / fname
            svg = path.read_text(encoding='utf-8')
            size = path.stat().st_size
            total_bytes += size
            assert size > 1000, f'{fname} unexpectedly tiny ({size} bytes)'
            assert size < 165_000, f'{fname} exceeds 165 KB compact budget ({size} bytes)'

            root = ET.fromstring(svg)
            assert root.tag.endswith('svg'), f'{fname}: root element is {root.tag!r}, expected svg'
            assert root.attrib.get('viewBox'), f'{fname}: missing viewBox attribute'
            assert 'var(--' in svg, f'{fname}: must reference CSS custom properties for instant palette/theme swap'

            violations = T.audit(svg)
            assert not violations, f'{fname} failed engine.theme.audit(): {violations}'

        assert total_bytes < 2_500_000, f'Total interactive SVG size {total_bytes:,} bytes exceeds 2.5 MB budget'

    def test_styles_produce_distinct_geometry_and_expected_fonts(self):
        for slug in EXPECTED_DEMOS:
            by_style = {
                st: (INTERACTIVE_DIR / f'{slug}-{st}.svg').read_text(encoding='utf-8')
                for st in EXPECTED_STYLES
            }
            assert len(set(by_style.values())) == len(EXPECTED_STYLES), f'{slug}: the SVGs of two styles are the same'
            assert 'Patrick Hand' in by_style['sketch'], f'{slug}-sketch should use Patrick Hand font'
            assert 'Patrick Hand' not in by_style['clean'], f'{slug}-clean should use Nunito, not Patrick Hand'
            assert 'Patrick Hand' not in by_style['blueprint'], f'{slug}-blueprint should use Nunito, not Patrick Hand'
            hatching = {st: svg.count('stroke="var(--fill-') for st, svg in by_style.items()}
            assert [st for st, n in hatching.items() if n] == ['hatch'], f'{slug}: only hatch draws fills as strokes, got {hatching}'

    def test_svg_element_ids_are_unique_and_do_not_collide_with_hero_svgs(self):
        hero_ids: set[str] = set()
        for hp in HERO_DIR.glob('*.svg'):
            hero_ids.update(re.findall(r'\bid="([^"]+)"', hp.read_text(encoding='utf-8')))

        seen: dict[str, str] = {}
        for fname in EXPECTED_SVGS:
            svg = (INTERACTIVE_DIR / fname).read_text(encoding='utf-8')
            ids = re.findall(r'\bid="([^"]+)"', svg)
            for eid in ids:
                assert eid not in hero_ids, f'{fname}: id={eid!r} collides with hero SVG'
                assert eid not in seen, f'{fname}: id={eid!r} collides with {seen[eid]}'
                seen[eid] = fname


class TestInteractivePlaygroundHtml:
    def test_docs_html_references_every_interactive_svg(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        for fname in EXPECTED_SVGS:
            ref = f'images/interactive/{fname}'
            assert ref in html, f'docs/index.html missing explicit reference to {ref}'

    def test_docs_html_has_controls_for_demos_styles_palettes_and_themes(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        assert 'id="playground"' in html
        assert 'id="pg-stage"' in html
        assert 'id="pg-cmd"' in html
        assert 'id="pg-copy"' in html

        for slug in EXPECTED_DEMOS:
            assert f'data-pg-demo="{slug}"' in html, f'Missing demo tab button for {slug}'
        for style in EXPECTED_STYLES:
            assert f'data-pg-style="{style}"' in html, f'Missing style switcher button for {style}'
        for pal in EXPECTED_PALETTES:
            assert f'data-pg-palette="{pal}"' in html, f'Missing palette switcher button for {pal}'
        assert 'data-pg-theme="light"' in html
        assert 'data-pg-theme="dark"' in html

    def test_the_page_allows_what_it_offers_and_gives_each_style_its_own_palette(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        for name, expected in (('PG_ALLOWED_STYLES', EXPECTED_STYLES), ('PG_ALLOWED_PALETTES', EXPECTED_PALETTES)):
            assert set(re.findall(r'"([\w-]+)"', re.search(rf'{name} = new Set\(\[(.*?)\]\)', html).group(1))) == set(expected)
        own = {s: VCORE.RenderContext.from_spec({'style': s, 'elements': []}).palette['name'] for s in EXPECTED_STYLES}
        listed = re.search(r'const PG_STYLE_PALETTE = \{(.*?)\};', html).group(1)
        assert dict(re.findall(r'"([\w-]+)": "([\w-]+)"', listed)) == {s: p for s, p in own.items() if p != 'default'}

    def test_playground_accessibility_sanitization_and_i18n_hooks(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        assert 'role="tablist"' in html
        assert 'role="tab"' in html
        assert 'aria-pressed="true"' in html
        assert 'aria-selected="true"' in html
        assert 'DOMParser().parseFromString' in html
        assert '"image/svg+xml"' in html
        assert 'script,foreignObject' in html
        assert 'pg-fallback-img' in html
        assert "closest?.('#pg-stage')" in html
        assert 'pgSyncLang' in html
        assert 'pgSyncGlobalTheme' in html


class TestPaletteCssParity:
    def test_stage_base_light_dark_tokens_match_engine_theme(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        m_light = re.search(r'\.pg-stage\[data-stage-theme="light"\]\{([^}]+)\}', html)
        m_dark = re.search(r'\.pg-stage\[data-stage-theme="dark"\]\{([^}]+)\}', html)
        assert m_light and m_dark, 'docs/index.html must define .pg-stage base light and dark rules'

        light_vars = _parse_css_vars(m_light.group(1))
        dark_vars = _parse_css_vars(m_dark.group(1))
        expected_base = {}
        for group in (T.TOKENS, T.FILL_TOKENS, T.UI_TOKENS):
            expected_base.update(group)

        mismatches = []
        for k, (lv, dv) in list(T.TOKENS.items()) + list(T.FILL_TOKENS.items()):
            if light_vars.get(k) != lv:
                mismatches.append(f'stage light --{k}: html={light_vars.get(k)!r} != theme={lv!r}')
            if dark_vars.get(k) != dv:
                mismatches.append(f'stage dark --{k}: html={dark_vars.get(k)!r} != theme={dv!r}')
        for k in light_vars:
            assert k in expected_base, f'Unknown token --{k} in .pg-stage light rule'
            assert light_vars[k] == expected_base[k][0]
        for k in dark_vars:
            assert k in expected_base, f'Unknown token --{k} in .pg-stage dark rule'
            assert dark_vars[k] == expected_base[k][1]
        assert not mismatches, '\n'.join(mismatches)

    def test_every_palette_in_docs_html_matches_ve_schema_exactly(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        mismatches = []

        for pal_name in (n for n, p in VS.PALETTES.items() if p['tokens']):
            pal = VS.PALETTES[pal_name]
            expected_items = {**pal['tokens'], **pal['fills']}

            m_light = re.search(
                rf'\.pg-stage\[data-palette="{pal_name}"\],\.pg-stage\[data-stage-theme="light"\]\[data-palette="{pal_name}"\]\{{([^}}]+)\}}',
                html,
            )
            m_dark = re.search(
                rf'\.pg-stage\[data-stage-theme="dark"\]\[data-palette="{pal_name}"\]\{{([^}}]+)\}}',
                html,
            )
            assert m_light, f'Missing light CSS block for palette {pal_name!r} in docs/index.html'
            assert m_dark, f'Missing dark CSS block for palette {pal_name!r} in docs/index.html'

            html_light = _parse_css_vars(m_light.group(1))
            html_dark = _parse_css_vars(m_dark.group(1))

            assert set(html_light) == set(expected_items), (
                f'Palette {pal_name} light token key drift: '
                f'missing={sorted(set(expected_items) - set(html_light))}, '
                f'extra={sorted(set(html_light) - set(expected_items))}'
            )
            assert set(html_dark) == set(expected_items), (
                f'Palette {pal_name} dark token key drift: '
                f'missing={sorted(set(expected_items) - set(html_dark))}, '
                f'extra={sorted(set(html_dark) - set(expected_items))}'
            )

            for k, (lv, dv) in expected_items.items():
                if html_light[k] != lv:
                    mismatches.append(f'{pal_name} light --{k}: html={html_light[k]!r} != ve_schema={lv!r}')
                if html_dark[k] != dv:
                    mismatches.append(f'{pal_name} dark --{k}: html={html_dark[k]!r} != ve_schema={dv!r}')

        assert not mismatches, '\n'.join(mismatches)


class TestBuildGalleryDemosUnit:
    def test_namespace_svg_ids_rewrites_ids_and_refs_without_prefix_collision(self):
        sample = (
            '<svg><defs><mask id="m1"/><mask id="m10"/><symbol id="sym-a"/></defs>'
            '<g mask="url(#m1)"><use href="#sym-a"/></g>'
            '<g mask="url(#m10)"><use xlink:href="#sym-a"/></g></svg>'
        )
        out = BGD.namespace_svg_ids(sample, 'pg-demo-')
        assert 'id="pg-demo-m1"' in out
        assert 'id="pg-demo-m10"' in out
        assert 'mask="url(#pg-demo-m1)"' in out
        assert 'mask="url(#pg-demo-m10)"' in out
        assert 'href="#pg-demo-sym-a"' in out
        assert 'xlink:href="#pg-demo-sym-a"' in out

    def test_compact_svg_strips_empty_metadata_and_mask(self):
        raw = '  <svg><metadata></metadata><mask></mask><g/></svg>  \n'
        assert BGD.compact_svg(raw) == '<svg><g/></svg>'
        assert BGD.compact_svg('<svg><metadata /><mask /><g data-ve-id="a" id="b"/></svg>') == '<svg><g id="b"/></svg>'


@pytest.mark.slow
def test_e2e_every_style_shows_on_its_own_palette_and_a_chosen_palette_stays():
    import functools
    import http.server
    import threading

    from playwright.sync_api import sync_playwright

    quiet = type('Quiet', (http.server.SimpleHTTPRequestHandler,), {'log_message': lambda *a: None})
    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(quiet, directory=str(ROOT / 'docs'))) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        with sync_playwright() as p:
            browser = ve._vr._launch(p)
            page = browser.new_page()
            page.set_default_timeout(8000)
            broken = []
            page.on('pageerror', lambda e: broken.append(str(e)))
            page.goto(f'http://127.0.0.1:{srv.server_port}/index.html')

            def shown() -> tuple[str, str]:
                return page.evaluate('() => [document.getElementById("pg-stage").dataset.palette, document.getElementById("pg-cmd").textContent]')

            for style in EXPECTED_STYLES:
                page.click(f'[data-pg-style="{style}"]')
                page.wait_for_function('s => !!document.querySelector(`#pg-canvas svg [id^="pg-cloud-vpc-${s}-"]`)', arg=style)
                own = VCORE.RenderContext.from_spec({'style': style, 'elements': []}).palette['name']
                palette, command = shown()
                assert palette == own and f'--style {style}' in command and '--palette' not in command
            page.click('[data-pg-palette="nord"]')
            page.click('[data-pg-style="sketch"]')
            assert shown()[0] == 'nord' and '--palette nord' in shown()[1]
            assert not broken
            browser.close()
        srv.shutdown()
