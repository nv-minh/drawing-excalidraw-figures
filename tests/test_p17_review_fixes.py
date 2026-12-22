"""Cases the final review of the looks `hatch` and `colorful` found: grey shapes, subtitles, one hue per meaning, Studio."""
from __future__ import annotations

import copy
import json
import pathlib
import urllib.error
import urllib.request

import build_reference_sheets as REF
import pytest
import ve
import ve_autofix
import ve_core as VCORE
import ve_diff
import ve_lint
import ve_metrics
import ve_story
import ve_studio as VSTU

ROOT = pathlib.Path(__file__).resolve().parents[1]
HATCHED = ('hachure', 'cross-hatch')


def build(*els, style='hatch', **top) -> dict:
    return ve.build_spec({'style': style, **top, 'elements': [dict(e) for e in els]})


def shapes(built: dict) -> dict:
    return {o.get('id', n): o for n, o in enumerate(built['skeleton'] + built['raw'])}


# ───────────────────────── grey shapes ─────────────────────────
COLORABLE = [
    {'t': 'node', 'preset': 'postgres'}, {'t': 'node', 'preset': 'service'}, {'t': 'node', 'preset': 'service', 'fillStyle': 'solid'},
    {'t': 'node', 'preset': 'postgres', 'variant': 'card'}, {'t': 'node', 'preset': 'postgres', 'variant': 'silhouette'},
    {'t': 'frame', 'w': 200, 'h': 140, 'title': 'Zone'}, {'t': 'cloudzone', 'w': 200, 'h': 140, 'title': 'Zone', 'kind': 'aws-vpc'},
    {'t': 'box', 'w': 120, 'h': 60}, {'t': 'db', 'w': 90, 'h': 90}, {'t': 'queue', 'w': 160, 'h': 60}, {'t': 'rack', 'w': 90, 'h': 90},
    {'t': 'lake', 'w': 160, 'h': 100}, {'t': 'person'}, {'t': 'cloud', 'w': 160, 'h': 90},
]


@pytest.mark.parametrize('style', ['hatch', 'colorful'])
@pytest.mark.parametrize('color', ['ink', 'muted', 'line', 'gray', 'grey', 'paper', 'card'])
def test_a_neutral_color_makes_a_grey_shape(style, color):
    accents = {VCORE.nen(c) for c in VCORE.ACCENT}
    for shape in COLORABLE:
        built = build({'id': 'a', 'x': 0, 'y': 0, 'text': 'A', **shape, 'color': color}, style=style)
        tinted = [o['id'] for o in shapes(built).values()
                  if o.get('fillStyle') in HATCHED and o.get('backgroundColor') in accents]
        assert not built['errors'] and not tinted, f"{shape['t']}: {built['errors']} {tinted}"


@pytest.mark.parametrize('stem', ['56-ride-hailing-hatched', '57-eks-ai-platform-colorful'])
def test_a_diff_of_a_figure_in_the_new_looks_compiles(stem):
    """What did not change is grey in a diff."""
    old = json.loads((ROOT / 'examples' / f'{stem}.json').read_text(encoding='utf-8'))
    new = copy.deepcopy(old)
    next(e for e in VCORE._iter_spec_dicts(new['elements']) if e.get('t') in ('node', 'box') and e.get('text'))['text'] = 'Renamed'
    diff = ve_diff.diff_specs(old, new).spec
    assert not ve.build_spec(diff)['errors']
    assert not ve_lint._role_color_nudges(diff['elements'])         # its colors say what changed, and its legend says so


# ───────────────────────── a label and its `sub` ─────────────────────────
def lines_of(built: dict, pid: str = 'a') -> tuple[dict, dict]:
    by = shapes(built)
    return by[f'{pid}~lab'], by[f'{pid}~sub']


def text_band(o: dict) -> tuple[float, float]:
    """Top and bottom of the text centered in ghost box `o`."""
    mid, half = o['y'] + o['height'] / 2, (o['label']['text'].count('\n') + 1) * o['label']['fontSize'] * 1.35 / 2
    return mid - half, mid + half


@pytest.mark.parametrize('style', ['hatch', 'sketch'])
@pytest.mark.parametrize('icon', [{}, {'icon': 'redis'}, {'icon': 'redis', 'iconPos': 'left'}])
def test_a_label_that_wraps_pushes_its_sub_line_down(style, icon):
    built = build({'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 200, 'h': 110, 'text': 'Đặt hàng & thanh toán trực tuyến',
                   'sub': 'ghi đơn rồi trả lời', **icon}, style=style)
    label, sub = lines_of(built)
    assert '\n' in label['label']['text'] and text_band(label)[1] <= text_band(sub)[0] + .5
    assert text_band(label)[0] >= 0 and text_band(sub)[1] <= 110 and not built['errors']


@pytest.mark.parametrize('shape', [
    {'t': 'box', 'w': 200, 'h': 30}, {'t': 'box', 'w': 200, 'h': 60, 'text': 'Đặt hàng & thanh toán trực tuyến'},
    {'t': 'box', 'w': 60, 'h': 80, 'text': 'Reconciliation'}, {'t': 'ellipse', 'w': 110, 'h': 50}, {'t': 'diamond', 'w': 120, 'h': 70},
])
def test_a_shape_too_small_for_its_label_and_sub_is_an_error_that_auto_fix_repairs(shape, tmp_path, capsys):
    spec = {'elements': [{'id': 'a', 'x': 0, 'y': 0, 'text': 'Order API', 'sub': 'port 8080', **shape}]}
    f = tmp_path / 'small.json'
    f.write_text(json.dumps(spec), encoding='utf-8')
    assert ve.main([str(f), '--dry-run']) == 1
    assert "'a'" in (said := capsys.readouterr().out) and '`sub`' in said
    fixed = ve_autofix.autofix_spec(spec).spec
    f.write_text(json.dumps(fixed), encoding='utf-8')
    assert ve.main([str(f), '--dry-run']) == 0, capsys.readouterr().out


@pytest.mark.parametrize('shape', [{'t': 'box', 'w': 150, 'h': 56}, {'t': 'ellipse', 'w': 200, 'h': 90}, {'t': 'diamond', 'w': 220, 'h': 130}])
def test_a_label_and_sub_that_fit_are_left_alone(shape):
    built = build({'id': 'a', 'x': 0, 'y': 0, 'text': 'API', 'sub': 'kiểm tra số dư', **shape})
    assert not built['errors'] and not any('\n' in o['label']['text'] for o in lines_of(built))


def test_a_sub_line_that_fits_stays_on_one_line():
    built = build({'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 150, 'h': 100, 'size': 17, 'text': 'Trip Lifecycle\n& Matching',
                   'sub': 'State machine, pricing'})
    assert [o['label']['text'] for o in lines_of(built)] == ['Trip Lifecycle\n& Matching', 'State machine, pricing']


@pytest.mark.parametrize('align', ['left', 'center', 'right'])
def test_excalidraw_has_room_for_the_lines_we_broke(align):
    """It breaks a label again when it measures it wider than its box, and it measures this line 20% wider than we do."""
    line = 'đạt SLO → 100%'
    for w in range(80, 200):
        _, sub = lines_of(build({'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': w, 'h': 90, 'text': 'API', 'sub': line, 'align': align}))
        if sub['label']['text'] == line:            # the narrowest box that keeps it on one line
            break
    assert sub['width'] - 10 >= 1.2 * ve_metrics.est_text_width(line, 16)
    left, right = sub['x'], w - sub['x'] - sub['width']         # the text still starts, ends or centers where the box does
    assert {'left': left == 0, 'center': abs(left - right) < .1, 'right': right == 0}[align]


def test_align_and_valign_hold_for_a_label_with_a_sub_line():
    box = {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 260, 'h': 160, 'text': 'API', 'sub': 'port 8080'}
    tops = {v: text_band(lines_of(build({**box, 'valign': v}))[0])[0] for v in ('top', 'middle', 'bottom')}
    assert tops['top'] < 12 < 45 < tops['middle'] < 75 < 100 < tops['bottom']
    assert [o['label']['textAlign'] for o in lines_of(build({**box, 'align': 'left'}))] == ['left', 'left']


# ───────────────────────── one hue, one meaning ─────────────────────────
def test_the_legend_leaves_out_what_a_figure_only_builds_on(tmp_path):
    """`extends` brings its base in dimmed: the hue of a dimmed shape is not the hue of its category here."""
    base = {'elements': [{'t': 'box', 'id': 'old', 'x': 0, 'y': 0, 'w': 120, 'h': 60, 'text': 'Billing', 'category': 'billing'}]}
    (tmp_path / 'base.json').write_text(json.dumps(base), encoding='utf-8')
    child = {'style': 'colorful', 'extends': 'base.json', 'autoLegend': True, 'elements': [
        {'t': 'box', 'id': 'new', 'x': 200, 'y': 0, 'w': 120, 'h': 60, 'text': 'Stock', 'category': 'stock'},
        {'t': 'box', 'id': 'new2', 'x': 400, 'y': 0, 'w': 120, 'h': 60, 'text': 'Pick', 'category': 'picking'}]}
    built = ve.build_spec(child, base_dir=tmp_path)
    by = shapes(built)
    texts = {o['text'] if o['type'] == 'text' else (o.get('label') or {}).get('text') for o in by.values()}
    assert {'stock', 'picking'} <= texts and 'billing' not in texts


def test_the_legend_leaves_out_a_name_that_stands_for_several_colors():
    """Template 52 colors each AI block by hand: its legend said "AI / ML" five times and had no room for the arrows."""
    spec = json.loads((ROOT / 'examples' / '52-ai-agentic-rag-platform.json').read_text(encoding='utf-8'))
    built = ve.build_spec({**spec, 'style': 'colorful'}, base_dir=ROOT / 'examples')
    names = [o['text'] for o in built['skeleton'] if o['type'] == 'text' and o['text'] in {'AI / ML', 'Database', 'mTLS Secured', 'Sync RPC', 'Async Event'}]
    assert 'Database' in names and 'mTLS Secured' in names and 'AI / ML' not in names


def test_no_legend_when_no_name_has_a_color_of_its_own():
    blocks = [{'t': 'node', 'id': c, 'preset': 'llm', 'text': c, 'color': c, 'x': 200 * i, 'y': 0} for i, c in enumerate(('orange', 'cyan'))]
    built = build(*blocks, style='colorful', colorMode='cloud')
    assert not [o for o in shapes(built).values() if o['type'] == 'text' and o['text'] not in ('orange', 'cyan')]


STORY = {'style': 'colorful', 'elements': [
    {'t': 'box', 'id': k, 'x': 200 * i, 'y': 0, 'w': 120, 'h': 60, 'text': k, 'category': k, 'step': step}
    for i, (k, step) in enumerate((('billing', 3), ('stock', 1), ('picking', 2), ('returns', 1)))]}


@pytest.mark.parametrize('dim_future', [False, True])
def test_a_shape_keeps_its_hue_from_slide_to_slide(dim_future):
    whole = {k: shapes(ve.build_spec(STORY))[k]['strokeColor'] for k in ('billing', 'stock', 'picking', 'returns')}
    slides = ve_story.build_step_specs(STORY, dim_future=dim_future)
    for slide in slides:
        by = shapes(ve.build_spec(slide.spec))
        shown = set(slide.plan.show) & set(whole)
        assert shown and {k: by[k]['strokeColor'] for k in shown} == {k: whole[k] for k in shown}


def test_zones_look_the_same_on_every_slide():
    """An outer zone stays empty on the slide where its inner zone has not come yet."""
    spec = {'style': 'hatch', 'elements': [
        {'t': 'frame', 'id': 'out', 'x': 0, 'y': 0, 'w': 400, 'h': 300, 'title': 'Cloud', 'step': 1},
        {'t': 'frame', 'id': 'in', 'x': 40, 'y': 80, 'w': 300, 'h': 180, 'title': 'Cluster', 'step': 2}]}
    fills = [shapes(ve.build_spec(s.spec))['out']['backgroundColor'] for s in ve_story.build_step_specs(spec)]
    assert len(fills) == 2 and len(set(fills)) == 1


def test_the_legend_of_a_slide_shows_the_hue_and_not_the_grey_of_what_comes_later():
    spec = {**STORY, 'autoLegend': True, 'elements': STORY['elements'] + [
        {'t': 'box', 'id': 'billing2', 'x': 800, 'y': 0, 'w': 120, 'h': 60, 'text': 'x', 'category': 'billing', 'step': 1}]}
    first = ve_story.build_step_specs(spec, dim_future=True)[0].spec
    assert VCORE.role_hues(first['elements'])['billing'][1] != 'muted'


def test_text_color_is_the_color_of_the_text_only():
    """`textColor` must not repaint what is drawn inside a rack, a lake, a cache."""
    for shape in ({'t': 'rack', 'w': 90, 'h': 90}, {'t': 'lake', 'w': 160, 'h': 100}, {'t': 'repo', 'w': 120, 'h': 80},
                  {'t': 'cache', 'w': 120, 'h': 80}, {'t': 'ledger', 'w': 160, 'h': 80}, {'t': 'db', 'w': 90, 'h': 90}):
        e = {'id': 'a', 'x': 0, 'y': 0, 'text': 'A', 'color': 'l4', **shape}
        plain, inked = (build(e, style='sketch'), build({**e, 'textColor': 'err'}, style='sketch'))
        strokes = [[o['strokeColor'] for o in b['skeleton'] + b['raw'] if o['type'] != 'text' and not o.get('label')] for b in (plain, inked)]
        assert strokes[0] == strokes[1], shape['t']
        said = [o['strokeColor'] if o['type'] == 'text' else o['label']['strokeColor']
                for o in inked['skeleton'] if (o.get('text') or (o.get('label') or {}).get('text')) == 'A']
        assert said == [VCORE.mau('err')], shape['t']


def test_the_drawing_inside_a_hatched_shape_has_the_hue_of_the_shape():
    ink = VCORE.mau('ink')
    black = {t for t, more in REF.SHAPES.items() if 'color' not in more
             for o in shapes(build({'t': t, 'id': 'a', 'x': 0, 'y': 0, 'w': 130, 'h': 70, 'text': t, **more})).values()
             if o['type'] != 'text' and o.get('strokeColor') == ink}
    assert not black


def test_tiles_on_another_surface_keep_the_drawing_of_their_kind():
    """`--style hatch` on a figure that asks for `surface: glass`: without a line icon every tile showed the same chip."""
    def icon(preset):
        built = build({'t': 'node', 'id': 'a', 'preset': preset, 'x': 0, 'y': 0, 'text': 'A'}, surface='glass')
        return [(o['type'], round(o.get('width', 0)), round(o.get('height', 0))) for o in built['skeleton'] + built['raw'] if o.get('label') is None]
    assert len({str(icon(p)) for p in ('guardrail', 'ai-agent', 'rag-chunker', 'eval-judge')}) == 4


def test_what_overlaps_a_translucent_shape_stays_visible():
    """The common part of a Venn diagram: opaque paper under the upper circle would hide it."""
    circles = [{'t': 'ellipse', 'id': i, 'x': x, 'y': 0, 'w': 200, 'h': 200, 'color': c, 'fill': c, 'opacity': 55}
               for i, x, c in (('a', 0, 'l4'), ('b', 120, 'orange'))]
    assert not [i for i in shapes(build(*circles)) if i.endswith('~paper')]


# ───────────────────────── Studio ─────────────────────────
@pytest.fixture
def studio():
    opened = []

    def start(spec, **kw):
        ctrl = VSTU.StudioController(copy.deepcopy(spec), dry_run=True, **kw)
        opened.append(ctrl)
        return ctrl
    yield start
    for ctrl in opened:
        ctrl.close()


BOX = {'t': 'box', 'id': 'api', 'x': 0, 'y': 0, 'w': 160, 'h': 70, 'text': 'API'}


@pytest.mark.parametrize('style', ['hatch', 'sketch'])
@pytest.mark.parametrize('name', ['ink', 'muted'])
@pytest.mark.parametrize('patch', [{}, {'fillStyle': 'hachure'}])
def test_a_neutral_swatch_leaves_the_label_readable(studio, style, name, patch):
    ctrl = studio({'style': style, 'elements': [{**BOX, 'color': 'l4', 'fill': 'l4'}, {**BOX, 'id': 'bare', 'y': 100}]})
    for eid in ('api', 'bare'):
        snap = ctrl.update_item(eid, {'c': name})
        if patch:
            snap = ctrl.update_item(eid, patch)
        got = next(e for e in snap['spec']['elements'] if e['id'] == eid)
        assert got['color'] == name and got.get('fill', 'soft') == 'soft' and not snap['errors']


def test_undoing_a_style_goes_back_to_the_one_of_the_command_line(studio):
    spec = {'elements': [BOX]}
    ctrl = studio(spec, style='hatch', palette='nord')
    assert ctrl.render_now(spec={'style': 'clean', 'palette': 'forest', **spec})['style'] == 'clean'
    back = ctrl.render_now(spec=spec)
    assert (back['style'], back['palette']) == ('hatch', 'nord')


def test_a_picture_of_a_figure_with_a_wrong_palette_is_refused_with_a_reason():
    with VSTU.StudioServer({'palette': 'nope', 'elements': [BOX]}, port=0, dry_run=True) as srv:
        srv.controller._dry_run = False         # the palette is read before Chromium starts
        req = urllib.request.Request(srv.url + 'api/png', data=b'{"theme": "light"}', headers={'Content-Type': 'application/json'})
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=20)
        assert err.value.code == 400 and 'nope' in err.value.read().decode()


# ───────────────────────── advice and docs ─────────────────────────
def test_more_categories_than_hues_is_no_reason_to_drop_a_color_nobody_wrote():
    els = [{'t': 'box', 'id': f'b{i}', 'x': 200 * (i % 4), 'y': 100 * (i // 4), 'w': 120, 'h': 60, 'text': f'B{i}', 'category': f'kind {i}'}
           for i in range(14)]
    assert not ve_lint._role_color_nudges(els)
    assert not ve_lint._role_color_nudges([{**e, 'color': 'muted'} for e in els[:3]])       # off the path, whatever they are
    assert ve_lint._role_color_nudges([{**e, 'color': 'l4'} for e in els[:3]])


def test_an_editor_with_the_json_schema_offers_category():
    schema = json.loads((ROOT / 'assets' / 'spec.schema.json').read_text(encoding='utf-8'))
    assert 'category' in json.dumps(schema['$defs'] if '$defs' in schema else schema)


@pytest.mark.parametrize('els, argv, head', [
    ([{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 200, 'h': 60, 'text': 'API'}], [], '✓ f: 1 elements · validated (dry-run)'),
    ([{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 200, 'h': 20, 'text': 'API', 'sub': 'x'}], [], '✗ f: 3 elements · not valid (dry-run)'),
    ([{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 1100, 'h': 60, 'text': 'API', 'size': 16}], ['--strict'],
     '✗ f: 1 elements · only reminders, which --strict counts as errors (dry-run)'),
])
def test_the_headline_of_a_dry_run_says_why_it_failed(els, argv, head, tmp_path, capsys):
    f = tmp_path / 'f.json'
    f.write_text(json.dumps({'elements': els}), encoding='utf-8')
    assert ve.main([str(f), '--dry-run', *argv]) == (0 if head.startswith('✓') else 1)
    assert capsys.readouterr().out.splitlines()[0] == head
