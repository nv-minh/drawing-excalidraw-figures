#!/usr/bin/env python3
"""Build lightweight interactive gallery SVGs (3 showcase demos × 8 rendering styles).

Our exported SVGs color every stroke, fill, and text node with CSS custom properties
(`var(--paper)`, `var(--l4)`, `var(--fill-l4)`, ...). Because of that, every palette in
light and dark works in pure CSS on the same inline SVG. Only the rendering style changes
geometry, roughness, and fonts.

This script renders 3 diverse showcase examples across all 8 styles in a single warm
Playwright Chromium session and writes compact, theme-audited SVGs into:

    docs/images/interactive/<slug>-<style>.svg

It also draws the figures of the two colorful looks that open the page:

    docs/images/hero/<name>.svg

Usage:
    python3 scripts/build_gallery_demos.py
    python3 scripts/build_gallery_demos.py --out docs/images/interactive
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'scripts'
ENGINE_DIR = ROOT / 'engine'
for _p in (str(SCRIPTS_DIR), str(ENGINE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_reference_sheets as REF  # noqa: E402
import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_render  # noqa: E402

OUT_DIR = ROOT / 'docs' / 'images' / 'interactive'
HERO_DIR = ROOT / 'docs' / 'images' / 'hero'
STYLES: tuple[str, ...] = tuple(ve.STYLE_PRESETS)

DEMOS: tuple[dict[str, str], ...] = (
    {
        'slug': 'cloud-vpc',
        'spec': 'examples/31-cloud-vpc-zones.json',
        'title_vi': 'Cloud VPC & Subnets',
        'title_en': 'Cloud VPC & Subnets',
    },
    {
        'slug': 'sequence',
        'spec': 'examples/33-sequence-activations.json',
        'title_vi': 'Checkout Sequence',
        'title_en': 'Checkout Sequence',
    },
    {
        'slug': 'canary-slide',
        'spec': 'examples/34-clean-slide-blueprint.json',
        'title_vi': 'Canary Rollout 16:9',
        'title_en': 'Canary Rollout 16:9',
    },
)


def namespace_svg_ids(svg: str, prefix: str) -> str:
    """Prefix every SVG element `id` and its `url(#...)` / `href="#..."` references.

    Prevents DOM ID collisions (especially `<mask id="mask-_arrow...">` and
    `<symbol id="image-lg-...">`) when multiple Excalidraw SVGs are inlined on
    the same HTML page (e.g., Hero + Interactive Playground).
    """
    ids = list(dict.fromkeys(re.findall(r'\bid="([^"]+)"', svg)))
    if not ids:
        return svg
    # Replace longest IDs first so no prefix-substring collisions can happen.
    ids.sort(key=len, reverse=True)
    id_map = {old: f'{prefix}{old}' for old in ids}

    def _sub_id(m: re.Match[str]) -> str:
        old = m.group(1)
        return f'id="{id_map.get(old, old)}"'

    def _sub_href(m: re.Match[str]) -> str:
        attr, quote, old = m.group(1), m.group(2), m.group(3)
        return f'{attr}={quote}#{id_map.get(old, old)}{quote}'

    def _sub_url(m: re.Match[str]) -> str:
        quote_l, old, quote_r = m.group(1), m.group(2), m.group(3)
        return f'url({quote_l}#{id_map.get(old, old)}{quote_r})'

    out = re.sub(r'\bid="([^"]+)"', _sub_id, svg)
    out = re.sub(r'\b((?:xlink:)?href)=(["\'])#([^"\']+)\2', _sub_href, out)
    out = re.sub(r'url\((["\']?)#([^"\')]+)(["\']?)\)', _sub_url, out)
    return out


def compact_svg(svg: str) -> str:
    """Strip what the page does not use: empty tags, the ids that tie parts to a spec, and surrounding whitespace."""
    return re.sub(r'<(metadata|mask)(?: />|></\1>)| data-ve-id="[^"]*"', '', svg).strip()


def expected_filenames(demos=DEMOS, styles=STYLES) -> list[str]:
    """Return the ordered list of expected SVG basenames."""
    return [f"{d['slug']}-{st}.svg" for d in demos for st in styles]


def build_all(
    out_dir: pathlib.Path = OUT_DIR,
    demos=DEMOS,
    styles=STYLES,
    *,
    strict: bool = False,
) -> list[dict]:
    """Render all `(demo, style)` combinations in one warm Chromium session."""
    out_path = pathlib.Path(out_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    eng = ve._engine()
    eng._ensure_bundle(prefer_slim=True)

    from playwright.sync_api import sync_playwright

    results: list[dict] = []
    with tempfile.TemporaryDirectory(prefix='ve-gallery-') as tmp:
        tmp_dir = pathlib.Path(tmp)
        with sync_playwright() as p:
            browser = ve_render._launch(p)
            bctx = None
            loi: list[str] = []
            try:
                bctx = browser.new_context(device_scale_factor=1.0)
                exca_pg, preview_pg = ve_render._init_browser_pages(
                    bctx, ve.GOC_WEB, eng, loi, cot=ve.COT,
                )
                pages = (exca_pg, preview_pg, bctx)

                for demo in demos:
                    slug = demo['slug']
                    spec_path = (ROOT / demo['spec']).resolve()
                    spec_dict = json.loads(spec_path.read_text(encoding='utf-8'))

                    for style in styles:
                        name = f'{slug}-{style}'
                        ctx = ve.RenderContext.from_spec(
                            spec_dict,
                            cli_flags={'--style': style},
                            cli_pal=ve.default_palette(),
                            svg_only=True,
                            base_dir=spec_path.parent,
                        )
                        # Always use each style's native corner radius, so the styles look distinct.
                        ctx = ctx.copy(
                            elbow_radius=ve.STYLE_PRESETS[style]['elbow_radius'],
                            standalone_svg=False,
                        )
                        rec = ve_render.render_spec(
                            spec_path,
                            tmp_dir,
                            name=name,
                            ctx=ctx,
                            strict=strict,
                            quiet=True,
                            engine_fn=ve._engine,
                            _pages=pages,
                        )
                        if not rec.get('ok') or not rec.get('svg'):
                            raise RuntimeError(
                                f'Failed rendering {name}: errors={rec.get("errors")} warnings={rec.get("warnings")}'
                            )
                        svg = compact_svg(namespace_svg_ids(rec['svg'], f'pg-{name}-'))

                        # Theme audit: zero non-token hex violations allowed.
                        bad = T.audit(svg)
                        if bad:
                            raise RuntimeError(f'{name}.svg failed engine.theme.audit(): {bad}')

                        # XML well-formedness check.
                        ET.fromstring(svg)

                        dest = out_path / f'{name}.svg'
                        dest.write_text(svg, encoding='utf-8')
                        size_bytes = dest.stat().st_size
                        results.append({
                            'slug': slug,
                            'style': style,
                            'spec': demo['spec'],
                            'path': dest,
                            'bytes': size_bytes,
                            'width': rec.get('width', 0),
                            'height': rec.get('height', 0),
                            'elements': rec.get('elements', 0),
                            'warnings': rec.get('warnings', []),
                        })
            finally:
                if bctx is not None:
                    try:
                        bctx.close()
                    except Exception:
                        pass
                try:
                    browser.close()
                except Exception:
                    pass

    return results


def build_hero(out_dir: pathlib.Path = HERO_DIR) -> None:
    """The figure from a note, in both languages, and a template in `colorful`."""
    states = json.loads((ROOT / 'examples' / '23-composite-state.json').read_text(encoding='utf-8'))
    specs = {'note-vi': REF.from_note('vi'), 'note-en': REF.from_note('en'), 'payment-states': {**states, 'style': 'colorful'}}
    with tempfile.TemporaryDirectory(prefix='ve-hero-') as tmp:
        files = [pathlib.Path(tmp) / f'{name}.json' for name in specs]
        for file, spec in zip(files, specs.values(), strict=True):
            file.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
        if ve.main([*map(str, files), '--svg-only', '--out', tmp]):
            raise SystemExit('a figure for the top of the page does not compile')
        for file in files:
            (out_dir / f'{file.stem}.svg').write_text(compact_svg(file.with_suffix('.svg').read_text(encoding='utf-8')), encoding='utf-8')


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Generate interactive gallery showcase SVGs.')
    ap.add_argument('--out', type=pathlib.Path, default=OUT_DIR, help='Output directory for SVGs')
    ap.add_argument('--strict', action='store_true', help='Fail on lint warnings as well as hard errors')
    args = ap.parse_args(argv)

    results = build_all(out_dir=args.out, strict=args.strict)
    if args.out == OUT_DIR:
        build_hero()
    total = sum(r['bytes'] for r in results)
    for r in results:
        kb = r['bytes'] / 1024
        rel = r['path'].relative_to(ROOT) if ROOT in r['path'].parents else r['path']
        warn_s = f" ({len(r['warnings'])} warn)" if r['warnings'] else ''
        print(f"✓ {rel}  {kb:6.1f} KB  ({r['width']:.0f}×{r['height']:.0f}, {r['elements']} els){warn_s}")
    print(f'Total: {len(results)} SVGs, {total / 1024:.1f} KB ({total:,} bytes)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
