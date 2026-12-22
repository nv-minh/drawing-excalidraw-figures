"""One picture of the same figure in four styles, so a reader can choose the look by eye (`ve.py <spec> --looks`)."""
from __future__ import annotations

import json
import pathlib
import tempfile

import ve_render as VR
import ve_svg_sanitize as VSAN
from ve_core import GOC_WEB, RenderContext, T, chet

# style -> what a reader sees; the first two are the colourful ones
LOOKS = {
    'hatch': 'hatched blocks, colored icons',
    'colorful': 'pastel blocks, one hue per role',
    'sketch': 'ink on paper, few colors',
    'polished': 'gradient cards, dot grid',
}
CLASHES = ('--style', '--watch', '--steps', '--steps-pptx', '--steps-apng', '--steps-gif', '--page', '--interactive', '--svg-only', '--no-png')
PANEL_W = 700
SHEET_CSS = f"""body{{margin:0;background:#DDE1E8}}
#fig{{width:max-content;margin:0;padding:16px;display:grid;grid-template-columns:repeat(2,{PANEL_W}px);gap:16px}}
.look{{box-sizing:border-box;padding:12px 20px 20px;background-color:var(--paper);border-radius:12px}}
.look h2{{margin:0 0 12px;font:700 20px Nunito,sans-serif;color:var(--ink)}}
.look small{{margin-left:10px;font-size:15px;font-weight:400;color:var(--muted)}}
.look svg{{display:block;width:100%;height:auto;margin:0 auto}}"""


def sheet_html(panels: list[tuple[RenderContext, str, float]]) -> str:
    """The panels of the sheet, one per `(context, svg, svg width)`, each on the light side of its own palette."""
    out = []
    for n, (ctx, svg, width) in enumerate(panels, 1):
        pal = ctx.palette
        tokens = {**T.TOKENS, **T.FILL_TOKENS, **pal['tokens'], **pal['fills']}
        css = ''.join(f'--{k}:{v[0]};' for k, v in tokens.items()) + VR._canvas_bg_css(ctx.canvas_bg)
        out.append(f'<section class="look" style="{css}"><h2>{n} {ctx.style}<small>{LOOKS[ctx.style]}</small></h2>'
                   f'<div style="max-width:{width:.0f}px;margin:0 auto">{VSAN.prefix_svg_ids(svg, f"look{n}-")}</div></section>')
    return ''.join(out)


def _failures(jobs: dict[str, dict]) -> list[str]:
    """Why the figure does not compile: one line per reason, naming the looks unless it is all of them."""
    looks_of: dict[str, list[str]] = {}
    for style, job in jobs.items():
        for msg in job['errors']:
            looks_of.setdefault(msg, []).append(style)
    return [msg if len(styles) == len(jobs) else f"{msg} ({', '.join(styles)})" for msg, styles in looks_of.items()]


def _draw_sheet(pages, name: str, jobs: dict[str, dict], png: pathlib.Path, engine_fn) -> dict[str, dict]:
    """Render the figure in every look and photograph the four side by side; returns the lint record of each look."""
    exca_pg, preview_pg = pages
    panels, records = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for style, job in jobs.items():
            rec: list[dict] = []
            _, svg, width = VR.ve(exca_pg, GOC_WEB, name, job['els'], pathlib.Path(tmp), job['strat'], job['nguon'],
                                  job['them_nhac'], preview_pg=preview_pg, precomputed=job['precomputed'],
                                  json_records=rec, ctx=job['ctx'], engine_fn=engine_fn)
            panels.append((job['ctx'], svg, width))
            records[style] = rec[0]
    preview_pg.evaluate("""([css, html]) => {
      document.documentElement.dataset.theme = 'light';
      document.getElementById('ve-pal').textContent = '';
      document.getElementById('ve-layout').textContent = css;
      document.getElementById('fig').innerHTML = html;
    }""", [SHEET_CSS, sheet_html(panels)])
    png.parent.mkdir(parents=True, exist_ok=True)
    preview_pg.locator('#fig').screenshot(path=str(png))
    return records


def run(targets, prepare, *, scale: float = 1.0, dry_run: bool = False, json_mode: bool = False,
        open_after: bool = False, engine_fn=None) -> int:
    """`--looks` over `targets` = `(spec path, out dir, name)`; `prepare(spec path, style)` compiles one look."""
    figures = [(src, out, name, {style: prepare(src, style) for style in LOOKS}) for src, out, name in targets]
    results, pictures = [], []

    def finish(src, name, jobs, lint, png=None):
        errors = _failures(jobs)
        looks = [{'style': s, 'errors': lint[s]['errors'], 'warnings': lint[s]['warnings']} for s in lint]
        results.append({'spec': str(src), 'name': name, 'ok': not errors, 'dryRun': dry_run, 'errors': errors,
                        'looks': looks, 'outputs': {'looksPng': str(png)} if png else {}})
        if json_mode:
            return
        for msg in errors:
            print(f'✗ {name}: {msg}')
        if errors:
            return
        print(f'✓ {name}: ' + ' · '.join(f'{n} {s}' for n, s in enumerate(LOOKS, 1)))
        for lk in looks:
            if lk['errors']:
                print(f"  • {lk['style']}: {len(lk['errors'])} errors to fix if this look is chosen: {lk['errors'][0]}")
        if png:
            print(f'  → LOOK: {png}')

    good = [f for f in figures if all(job['ok'] for job in f[3].values())]
    if dry_run or not good:
        for src, _out, name, jobs in figures:
            lint: dict[str, dict] = {}
            for style, job in jobs.items():
                rec: list[dict] = []
                VR._dry_run_job(job, name, False, rec)
                lint[style] = rec[0]
            finish(src, name, jobs, lint)
    else:
        eng = (engine_fn or VR._engine)()
        from playwright.sync_api import sync_playwright
        eng._ensure_bundle(prefer_slim=True)
        with sync_playwright() as p:
            browser = VR._launch(p)
            try:
                pages = VR._init_browser_pages(browser.new_context(device_scale_factor=scale), GOC_WEB, eng, [])
                for src, out, name, jobs in figures:
                    ok = all(job['ok'] for job in jobs.values())
                    png = out / f'{name}-looks.png' if ok else None
                    finish(src, name, jobs, _draw_sheet(pages, name, jobs, png, engine_fn) if ok else {}, png)
                    pictures += [png] if png else []
            finally:
                browser.close()
    if json_mode:
        print(json.dumps(results[0] if len(results) == 1 else results, ensure_ascii=False, indent=2))
    elif open_after and pictures:
        VR.mo(pictures)
    return 0 if all(r['ok'] for r in results) else 1


def refuse_clashes(co: dict) -> None:
    """`--looks` writes one picture of every style, so flags that pick a style or another output make no sense with it."""
    for flag in CLASHES:
        if co.get(flag):
            chet(f'--looks draws one picture of {len(LOOKS)} styles and cannot be combined with {flag}')
