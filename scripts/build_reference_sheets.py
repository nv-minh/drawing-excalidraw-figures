#!/usr/bin/env python3
"""Draw the pictures of the README's "Visual reference" with the current code: every style, shape, role color, icon and preset.

Usage:
    python3 scripts/build_reference_sheets.py            # all of them, into docs/images/reference/
    python3 scripts/build_reference_sheets.py shapes     # one or more by name

Needs Pillow to store small pictures (`pip install pillow`); the skill itself does not.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'engine')]

import ve  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_looks as VLOOK  # noqa: E402

OUT_DIR = ROOT / 'docs' / 'images' / 'reference'
EXAMPLES = ROOT / 'examples'

# block type -> what its sample needs besides the label, which is the type's name
SHAPES: dict[str, dict] = {
    'box': {}, 'card': {'title': 'card', 'text': 'title and lines', 'size': 14}, 'ellipse': {}, 'diamond': {'size': 14, 'h': 80}, 'pill': {},
    'stadium': {}, 'hexagon': {}, 'octagon': {}, 'parallelogram': {'w': 150, 'size': 13}, 'trapezoid': {}, 'chevron': {}, 'cylinder': {},
    'banner': {'color': 'l4', 'fill': 'l4', 'textColor': 'ink'}, 'doc': {}, 'sticky': {}, 'person': {}, 'actor': {'w': 68},
    'window': {}, 'gateway': {}, 'lb': {}, 'service': {}, 'stack': {}, 'db': {'kind': 'sql'}, 'cache': {}, 'bucket': {'w': 100}, 'queue': {'w': 160},
    'pipe': {}, 'bus': {}, 'cloud': {}, 'monitor': {}, 'ai': {}, 'rack': {}, 'net': {'w': 70}, 'eip': {}, 'repo': {}, 'lake': {},
    'ledger': {}, 'cluster': {}, 'k8s': {}, 'c4': {},
}
# role -> the preset that shows it
ROLES = {'client': 'browser', 'networking': 'nginx', 'compute': 'service', 'database': 'postgres', 'cache': 'redis',
         'storage': 'minio', 'messaging': 'kafka', 'ai': 'llm', 'security': 'vault', 'observability': 'grafana',
         'devops': 'git', 'analytics': 'warehouse'}
PRODUCTS = ('postgres', 'redis', 'kafka', 'pod', 'nginx', 'nodejs', 'python', 'mongodb', 'elasticsearch', 'grafana',
            'aws-lambda', 'gcp-bigquery')
# presets per picture, by domain (see `preset_domains`)
PRESET_SHEETS = (range(5), range(5, 12), range(12, 19), range(19, 22))


def _grid(items: list[dict], cols: int, dx: float, dy: float, x: float = 0, y: float = 0) -> list[dict]:
    return [{'x': x + i % cols * dx, 'y': y + i // cols * dy, **e} for i, e in enumerate(items)]


def one_system() -> dict:
    """A small system whose layout holds in every style."""
    def node(i, preset, text, sub, x, y):
        return {'t': 'node', 'id': i, 'preset': preset, 'text': text, 'sub': sub, 'x': x, 'y': y}
    return {'elements': [
        node('web', 'react', 'Web App', 'React', 0, 125), node('gw', 'nginx', 'Gateway', 'TLS + routing', 190, 125),
        node('orders', 'nestjs', 'Orders', 'NestJS', 410, 30), node('pay', 'go', 'Payments', 'Go', 410, 220),
        node('pg', 'postgres', 'Orders DB', 'primary', 660, 30), node('bus', 'kafka', 'Events', 'Kafka', 660, 220),
        {'t': 'box', 'id': 'report', 'text': 'Sales report', 'sub': 'every night', 'category': 'analytics', 'x': 910, 'y': 212, 'w': 150, 'h': 76},
        {'t': 'frame', 'id': 'app', 'title': 'Application', 'contains': ['orders', 'pay'], 'padX': 40, 'padTop': 52, 'padBottom': 30, 'color': 'l4'},
        {'t': 'frame', 'id': 'data', 'title': 'Data', 'contains': ['pg', 'bus'], 'padX': 40, 'padTop': 52, 'padBottom': 30, 'color': 'node'},
        {'t': 'arrow', 'from': 'web', 'to': 'gw'}, {'t': 'arrow', 'from': 'gw', 'to': 'orders'}, {'t': 'arrow', 'from': 'gw', 'to': 'pay'},
        {'t': 'arrow', 'from': 'orders', 'to': 'pg'}, {'t': 'arrow', 'from': 'pay', 'to': 'bus', 'dashed': True},
        {'t': 'arrow', 'from': 'bus', 'to': 'report', 'dashed': True}]}


def shapes() -> dict:
    fills = [{'t': 'box', 'w': 130, 'h': 70, 'color': 'l4', 'fill': 'l4', 'text': text, 'fillStyle': fs}
             for fs, text in (('hachure', 'hachure'), ('cross-hatch', 'cross-hatch'), ('solid', 'solid'))]
    els = [{'t': t, 'id': t, 'w': 130, 'h': 70, 'text': t, **more} for t, more in SHAPES.items()]
    return {'style': 'hatch', 'target': 'wide', 'elements': [
        *_grid(els, 8, 190, 130),
        {'t': 'text', 'x': 0, 'y': 668, 'text': 'fillStyle, on any filled shape', 'color': 'muted', 'size': 16},
        *_grid(fills, 8, 190, 130, x=0, y=705)]}


def roles() -> dict:
    hue = VCORE.role_hues([{'t': 'node', 'preset': p, 'category': c} for c, p in ROLES.items()])
    named = [(c, p, *hue[VCORE.role_category({'t': 'node', 'category': c})[0].casefold()]) for c, p in ROLES.items()]
    return {'style': 'hatch', 'target': 'wide', 'elements': [
        *_grid([{'t': 'node', 'id': c, 'preset': p, 'category': c, 'text': label, 'sub': token} for c, p, label, token in named],
               6, 170, 130, x=50),
        *_grid([{'t': 'box', 'id': f'{c}-block', 'category': c, 'w': 150, 'h': 56, 'text': label, 'size': 14, 'fillStyle': 'solid'}
                for c, _p, label, _t in named], 6, 170, 76, x=5, y=280)]}


def icons() -> dict:
    def row(style: str, y: int) -> list[dict]:
        return [{'t': 'text', 'x': 0, 'y': y + 14, 'text': f'iconStyle\n{style}', 'color': 'muted', 'size': 15},
                *_grid([{'t': 'node', 'id': f'{p}-{style}', 'preset': p, 'text': p.removeprefix('aws-').removeprefix('gcp-'),
                         'iconStyle': style, 'size': 14} for p in PRODUCTS], len(PRODUCTS), 112, 0, x=100, y=y)]
    return {'style': 'hatch', 'target': 'wide', 'elements': [*row('vector', 0), *row('brand', 120)]}


def preset_domains() -> dict[str, list[str]]:
    """`{domain: [preset]}` in the order of the catalog."""
    out: dict[str, list[str]] = {}
    for name, preset in ve.PRESETS.items():
        out.setdefault(preset[5], []).append(name)
    return out


def _tile_label(name: str) -> str:
    """The preset's name, without the vendor its heading names, on two lines when it is long."""
    head, _, rest = name.partition('-')
    name = rest if head in ('aws', 'gcp', 'azure') else name
    if len(name) <= 16:
        return name
    cut = name.rfind('-', 0, 14)
    return f'{name[:cut + 1]}\n{name[cut + 1:]}' if cut > 0 else f'{name[:12]}\n{name[12:]}'


def presets(part: int) -> dict:
    els, y = [], 0
    domains = list(preset_domains().items())
    for i in PRESET_SHEETS[part]:
        title, names = domains[i]
        vendor = names[0].partition('-')[0]
        title += f'  ({vendor}-…)' if vendor in ('aws', 'gcp', 'azure') else ''
        els.append({'t': 'text', 'x': 0, 'y': y, 'text': title, 'size': 18, 'color': 'ink'})
        els += _grid([{'t': 'node', 'id': n, 'preset': n, 'text': _tile_label(n), 'size': 13} for n in names], 14, 100, 112, x=20, y=y + 40)
        y += 40 + -(-len(names) // 14) * 112 + 12
    return {'style': 'hatch', 'target': 'wide', 'elements': els}


# The four of `--looks`, then the others
STYLES = {**VLOOK.LOOKS, 'clean': 'thin lines, rounded corners', 'blueprint': 'right angles, technical',
          'modern-saas': 'soft shadows, white cards', 'whiteboard': 'marker strokes'}

SPECS = {'shapes': shapes, 'roles': roles, 'icons': icons, **{f'presets-{i + 1}': (lambda i=i: presets(i)) for i in range(len(PRESET_SHEETS))}}
FIGURES = {'hatch': '56-ride-hailing-hatched', 'colorful': '57-eks-ai-platform-colorful'}


def _store(png: pathlib.Path, name: str, out: pathlib.Path) -> None:
    from PIL import Image
    out.mkdir(parents=True, exist_ok=True)
    # an octree keeps rare hues; the default median cut turns a few orange tiles pink
    small = Image.open(png).convert('RGB').quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    small.save(out / f'{name}.png', optimize=True)
    print(f'✓ {name}.png  {(out / f"{name}.png").stat().st_size / 1024:.0f} KB')


def _side_by_side(spec: dict, styles: dict[str, str], name: str, tmp: pathlib.Path, out: pathlib.Path) -> None:
    """One figure in several styles, as `--looks` draws it."""
    (tmp / f'{name}.json').write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
    four, VLOOK.LOOKS = VLOOK.LOOKS, styles
    try:
        ve.main([str(tmp / f'{name}.json'), '--looks', '--out', str(tmp)])
    finally:
        VLOOK.LOOKS = four
    _store(tmp / f'{name}-looks.png', name, out)


def _studio(tmp: pathlib.Path) -> None:
    """The Studio with a shape selected, light and dark."""
    import ve_studio
    from playwright.sync_api import sync_playwright
    spec = json.loads((EXAMPLES / f"{FIGURES['hatch']}.json").read_text(encoding='utf-8'))
    with ve_studio.StudioServer(spec, port=0) as server, sync_playwright() as p:
        browser = ve._vr._launch(p)
        page = browser.new_page(viewport={'width': 1600, 'height': 900})
        page.goto(server.url)
        page.click('#svg-host .ve-hit[data-ve-id="location"]')
        page.wait_for_selector('.inspector.open')
        for theme in ('light', 'dark'):
            page.click(f'#btn-mode-{theme}')
            page.wait_for_timeout(300)
            page.screenshot(path=str(tmp / f'studio-{theme}.png'))
        browser.close()


def build(names: list[str], out: pathlib.Path = OUT_DIR) -> None:
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        files: dict[str, list[str]] = {'1': [], '1.5': []}          # the preset sheets are large as they are
        for name in names:
            if name in SPECS or name in FIGURES:
                spec = SPECS[name]() if name in SPECS else json.loads((EXAMPLES / f'{FIGURES[name]}.json').read_text(encoding='utf-8'))
                (tmp / f'{name}.json').write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
                files['1' if name.startswith('presets') else '1.5'].append(str(tmp / f'{name}.json'))
        for scale, specs in files.items():
            if specs and ve.main([*specs, '--out', str(tmp), '--scale', scale]):
                raise SystemExit('a sheet does not compile')
        if 'looks' in names:
            _side_by_side(one_system(), VLOOK.LOOKS, 'looks', tmp, out.parent)
        if 'styles' in names:
            _side_by_side(one_system(), STYLES, 'styles', tmp, out)
        if 'studio' in names:
            _studio(tmp)
        for name in names:
            for theme in ('light', 'dark') if name not in ('looks', 'styles') else ():
                _store(tmp / f'{name}-{theme}.png', f'{name}-{theme}', out)


NAMES = ('looks', 'styles', *FIGURES, *SPECS, 'studio')

if __name__ == '__main__':
    build(sys.argv[1:] or list(NAMES))
