#!/usr/bin/env python3
"""Draw the pictures of the README's "Visual reference" with the current code: every style, shape, arrow, role color, icon and preset, and what the tools draw.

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
import ve_diff as VDIFF  # noqa: E402
import ve_looks as VLOOK  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_story as VSTORY  # noqa: E402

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


def next_version() -> dict:
    """The small system against its next version, as `--diff` draws it."""
    old = {'style': 'hatch', **one_system()}
    els = [dict(e) for e in old['elements'] if 'report' not in (e.get('id'), e.get('to'))]
    next(e for e in els if e.get('id') == 'pay')['sub'] = 'Rust'
    els += [{'t': 'node', 'id': 'cache', 'preset': 'redis', 'text': 'Cart cache', 'sub': 'Redis', 'x': 190, 'y': 360}, {'t': 'arrow', 'from': 'gw', 'to': 'cache'}]
    return VDIFF.diff_specs(old, {**old, 'elements': els}).spec


def slides() -> list[dict]:
    """The small system told in three slides, as `--steps --steps-dim` draws them."""
    spec = {'style': 'hatch', 'target': 'wide', **one_system()}
    when = {'web': 1, 'gw': 1, 'orders': 2, 'pay': 2, 'app': 2}
    for e in spec['elements']:
        e['step'] = max(when.get(e[k], 3) for k in ('id', 'from', 'to') if k in e)
    return [slide.spec for slide in VSTORY.build_step_specs(spec, dim_future=True)]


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


def arrows() -> dict:
    """Every way to draw a relation, under the key that asks for it."""
    els: list[dict] = []
    y = 0

    def rows(title: str, hue: str, cells: list[tuple[str, dict, list[tuple[int, int]]]], high: int = 62) -> None:
        """One arrow per cell, from the first to the second of its boxes; a third box stands in the way."""
        nonlocal y
        els.append({'t': 'text', 'x': 0, 'y': y, 'text': title, 'size': 17, 'color': 'ink'})
        y += 40
        for i, (caption, arrow, at) in enumerate(cells):
            x0, y0, n = i % 5 * 240, y + i // 5 * (high + 38), len(els)
            els.extend({'t': 'box', 'id': f'b{n}-{k}', 'x': x0 + dx, 'y': y0 + dy, 'w': 44, 'h': 36, 'text': 'ab '[k], 'size': 14, 'color': hue}
                       for k, (dx, dy) in enumerate(at))
            ends = {} if 'points' in arrow else {'from': f'b{n}-0', 'to': f'b{n}-{min(1, len(at) - 1)}'}
            els.append({'t': 'arrow', **ends, **({} if 'edgeKind' in arrow else {'color': hue}), **arrow})
            if 'points' in arrow:
                els[-1]['points'] = [[x0 + dx, y0 + dy] for dx, dy in arrow['points']]
            els.append({'t': 'text', 'x': x0, 'y': y0 + high, 'text': caption, 'size': 13, 'mono': True, 'color': 'muted'})
        y += -(-len(cells) // 5) * (high + 38) + 14

    flat = [(0, 18), (156, 18)]
    rows('Lines and labels', 'l4', [
        ('(nothing set)', {}, flat), ('"dashed": true', {'dashed': True}, flat), ('"dotted": true', {'dotted': True}, flat),
        ('"double": true', {'double': True}, flat), ('"both": true', {'both': True}, flat),
        ('"traffic": "high"', {'traffic': 'high'}, flat), ('"text": "read"', {'text': 'read'}, flat), ('"step": 1', {'step': 1}, flat),
        ('"pill": "TLS"', {'pill': 'TLS'}, flat), ('"protocol": "gRPC"', {'protocol': 'gRPC'}, flat),
    ])
    rows('"edgeKind": what the line carries, with its own color', 'line', [
        (f'"{kind}"', {'edgeKind': kind}, flat) for kind in VS.VALID_EDGE_KINDS])
    down, blocked = [(0, 0), (150, 68)], [(0, 40), (156, 40), (78, 40)]
    rows('"route": the way around; then a curve, free points and a loop', 'node', [
        ('"hv"', {'route': 'hv'}, down), ('"vh"', {'route': 'vh'}, down), ('"hvh"', {'route': 'hvh'}, down), ('"vhv"', {'route': 'vhv'}, [(0, 0), (110, 78)]),
        ('"spline"', {'route': 'spline'}, down), ('"cubic"', {'route': 'cubic'}, down),
        ('"u-top"', {'route': 'u-top'}, [(0, 68), (156, 68)]), ('"u-bottom"', {'route': 'u-bottom'}, [(0, 14), (156, 14)]),
        ('"u-left"', {'route': 'u-left'}, [(70, 0), (70, 68)]), ('"u-right"', {'route': 'u-right'}, [(70, 0), (70, 68)]),
        ('"auto"', {'route': 'auto'}, blocked), ('"astar"', {'route': 'astar'}, blocked),
        ('"bend": 24', {'bend': 24}, [(0, 40), (156, 40)]),
        ('"points", "smooth": true', {'points': [(50, 18), (96, 6), (92, 76), (144, 86)], 'smooth': True}, down), ('"from" = "to"', {}, [(60, 50)]),
    ], high=112)
    rows('"head": flows, ER diagrams, UML', 'l6', [
        (f'"{head}"', {'head': head}, flat) for head in (
            'arrow', 'triangle', 'dot', 'bar', 'none', 'circle', 'inherit', 'compose',
            'aggregate', 'one', 'many', 'one-many', 'zero-one', 'zero-many', 'exactly-one')])
    els.append({'t': 'text', 'x': 0, 'y': y, 'text': '"t": one element for several arrows', 'size': 17, 'color': 'ink'})
    y += 40
    for i, (kind, sources, targets, more) in enumerate((
            ('fanout', 1, 3, {}), ('fanin', 3, 1, {}), ('trunk', 1, 3, {'dir': 'right'}), ('pair', 1, 1, {'req': 'GET', 'res': '200 OK'}))):
        ends = [[f'{kind}-{side}{k}' for k in range(many)] for side, many in (('a', sources), ('b', targets))]
        for side, ids in enumerate(ends):
            els += [{'t': 'box', 'id': one, 'x': i * 300 + side * 190, 'y': y + (k if len(ids) > 1 else 1) * 52, 'w': 44, 'h': 36,
                     'text': 'ab'[side], 'size': 14, 'color': 'l3'} for k, one in enumerate(ids)]
        source, target = (ids if len(ids) > 1 else ids[0] for ids in ends)
        els += [{'t': kind, 'from': source, 'to': target, 'color': 'l3', **more},
                {'t': 'text', 'x': i * 300, 'y': y + 156, 'text': f'"{kind}"', 'size': 13, 'mono': True, 'color': 'muted'}]
    return {'style': 'hatch', 'target': 'wide', 'elements': els}


def from_note(lang: str) -> dict:
    """The figure an agent drew with this skill from a note of four sentences, while nobody was there to answer questions."""
    def say(vi: str, en: str) -> str:
        return {'vi': vi, 'en': en}[lang]

    def node(i, preset, x, y, text, **more):
        return {'t': 'node', 'id': i, 'preset': preset, 'x': x, 'y': y, 'text': text, **more}
    return {'strategy': 'architecture', 'style': 'hatch', 'elements': [
        {'t': 'frame', 'x': 0, 'y': 0, 'w': 696, 'h': 224, 'title': say('① Gọi thanh toán', '① Take the payment'), 'color': 'node'},
        {'t': 'frame', 'x': 0, 'y': 282, 'w': 430, 'h': 390, 'title': say('② Sau khi thanh toán xong', '② After the payment'), 'color': 'l4'},
        {'t': 'frame', 'x': 458, 'y': 282, 'w': 238, 'h': 390, 'title': say('③ Đối soát\ncuối ngày', '③ End-of-day\nreconciliation'), 'color': 'l2'},
        node('app', 'mobile', 16, 62, 'App'), node('api', 'api', 216, 62, say('API thanh toán', 'Payment API')),
        node('gw', 'external', 540, 62, say('Cổng thanh toán', 'Payment gateway'), sub=say('bên ngoài', 'external')),
        node('queue', 'queue', 216, 364, say('Hàng đợi', 'Queue')), node('invoice', 'service', 66, 524, say('Gửi hoá đơn', 'Invoicing')),
        node('acc', 'service', 280, 524, say('Kế toán', 'Accounting')),
        node('job', 'cron', 540, 364, say('Job đối soát', 'Reconcile job'), sub=say('so giao dịch hai bên', 'compares both sides')),
        node('oncall', 'user', 540, 558, say('Người trực', 'On-call person')),
        {'t': 'arrow', 'from': 'app', 'to': 'api', 'text': say('thanh toán', 'pay')},
        {'t': 'arrow', 'from': 'api', 'to': 'gw', 'text': say('gọi cổng', 'charge'), 'fromSide': 'right', 'fromAt': .25, 'toSide': 'left', 'toAt': .25},
        {'t': 'arrow', 'from': 'gw', 'to': 'api', 'text': say('timeout → thử lại vài lần', 'timeout → a few retries'), 'color': 'err', 'dashed': True,
         'fromSide': 'left', 'fromAt': .8, 'toSide': 'right', 'toAt': .8},
        {'t': 'arrow', 'from': 'api', 'to': 'queue', 'text': say('sự kiện', 'event'), 'dashed': True},
        {'t': 'arrow', 'from': 'queue', 'to': 'invoice', 'dashed': True}, {'t': 'arrow', 'from': 'queue', 'to': 'acc', 'dashed': True},
        {'t': 'arrow', 'from': 'job', 'to': 'gw', 'text': say('đối soát', 'reconcile')},
        {'t': 'arrow', 'from': 'job', 'to': 'oncall', 'text': say('lệch → báo', 'mismatch → alert'), 'color': 'err'}]}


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

SPECS = {'shapes': shapes, 'arrows': arrows, 'roles': roles, 'icons': icons, 'diff': next_version,
         'note-en': lambda: from_note('en'), 'note-vi': lambda: from_note('vi'),
         **{f'presets-{i + 1}': (lambda i=i: presets(i)) for i in range(len(PRESET_SHEETS))}}
FIGURES = {'hatch': '56-ride-hailing-hatched', 'colorful': '57-eks-ai-platform-colorful'}
# templates with English text only, each drawn in the two colorful styles
TEMPLATES = ('35-dag-microservices-k8s', '45-aws-serverless-ecommerce', '48-multicloud-dr-active-active', '38-dag-event-driven-saga',
             '37-dag-c4-container-aws', '51-polished-production-microservices', '44-dag-progressive-cloud-story', '39-dag-cicd-gitops-deploy',
             '46-gcp-data-ai-lakehouse', '47-azure-enterprise-landing-zone', '52-ai-agentic-rag-platform', '36-dag-rag-agent-pipeline')
WALLS = ('templates-hatch', 'templates-colorful', 'steps')
WALL_CSS = """body{margin:0;width:1560px;font:15px 'IBM Plex Mono',monospace}
main{columns:3;column-gap:18px;padding:18px 18px 0}figure{margin:0 0 18px;break-inside:avoid}img{display:block;width:100%}figcaption{padding-top:6px}"""


def _store(png: pathlib.Path, name: str, out: pathlib.Path) -> None:
    from PIL import Image
    out.mkdir(parents=True, exist_ok=True)
    # keeps rare hues: the default median cut turns a few orange tiles pink, an octree pale green ones grey
    small = Image.open(png).convert('RGB').quantize(256, method=Image.Quantize.MAXCOVERAGE, kmeans=3, dither=Image.Dither.NONE)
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


def _wall(name: str, tmp: pathlib.Path) -> None:
    """Several figures on one sheet, three to a row: the ready templates in one style, or the slides of a story."""
    from playwright.sync_api import sync_playwright
    if name == 'steps':
        flags, pictures = [], {f'slide-{n}': '' for n in range(1, 4)}
        specs = [tmp / f'{stem}.json' for stem in pictures]
        for path, spec in zip(specs, slides(), strict=True):
            path.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
    else:
        flags, pictures = ['--style', name.removeprefix('templates-')], {t: t for t in TEMPLATES}
        specs = [EXAMPLES / f'{t}.json' for t in TEMPLATES]
    if ve.main([*map(str, specs), *flags, '--out', str(tmp / name)]):
        raise SystemExit('a figure of the sheet does not compile')
    with sync_playwright() as p:
        browser = ve._vr._launch(p)
        page = browser.new_page(viewport={'width': 1560, 'height': 400}, device_scale_factor=1.5)
        for theme, colors in (('light', 'background:#DDE1E8;color:#111A2B'), ('dark', 'background:#2B303B;color:#E6EAF2')):
            figures = ''.join(f'<figure><img src="{name}/{stem}-{theme}.png">{text and f"<figcaption>{text}</figcaption>"}</figure>'
                              for stem, text in pictures.items())
            sheet = tmp / f'{name}.html'
            sheet.write_text(f'<!doctype html><link rel="stylesheet" href="{(ROOT / "assets/fonts/fonts.css").as_uri()}"><style>{WALL_CSS}'
                             f'</style><body style="{colors}"><main>{figures}</main>', encoding='utf-8')
            page.goto(sheet.as_uri(), wait_until='networkidle')
            page.locator('body').screenshot(path=str(tmp / f'{name}-{theme}.png'))
        browser.close()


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
        for name in names:
            if name in WALLS:
                _wall(name, tmp)
        if 'studio' in names:
            _studio(tmp)
        for name in names:
            for theme in ('light', 'dark') if name not in ('looks', 'styles') else ():
                _store(tmp / f'{name}-{theme}.png', f'{name}-{theme}', out)


NAMES = ('looks', 'styles', *FIGURES, *WALLS, *SPECS, 'studio')

if __name__ == '__main__':
    build(sys.argv[1:] or list(NAMES))
