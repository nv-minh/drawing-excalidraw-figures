"""Fewer tokens and fewer renders per figure: `--explain <type>`, `--presets <word>`, and messages that say what to write."""
from __future__ import annotations

import json
import math
import pathlib
import re

import mcp_server
import pytest
import ve
import ve_core as VCORE
import ve_explain as VEX
import ve_lint
import ve_schema as VS

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC_MD = (ROOT / 'references' / 'spec.md').read_text(encoding='utf-8')


def run(capsys, *argv) -> tuple[int, str, str]:
    code = ve.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


@pytest.mark.parametrize('name', sorted(VS.TYPE_KEYS))
def test_every_element_type_is_explained_in_a_few_lines(name):
    text = VEX.explain([name])
    prose = text.split('Own keys:')[0]
    assert re.search(rf'`{name}`|"t":"{name}"', prose), text
    assert len(text) < len(SPEC_MD) / 8


def test_a_type_brings_its_row_its_keys_and_a_real_example(capsys):
    code, out, _ = run(capsys, '--explain', 'queue')
    assert code == 0
    assert 'Open-ended horizontal EIP channel' in out and 'Tapered trapezoid' not in out
    assert 'Own keys: items kind mw n' in out
    stem, element = re.search(r'^Example \(examples/([\w-]+)\.json\): (\{.*\})$', out, re.M).groups()
    assert json.loads(element)['t'] == 'queue'
    assert '"queue"' in (ROOT / 'examples' / f'{stem}.json').read_text(encoding='utf-8')


def test_a_section_of_its_own_is_printed_whole():
    text = VEX.explain(['sequence'])
    assert '**Activation bars:**' in text and '**Fragments & helpers' in text and 'swimlane' not in text


def test_a_name_in_a_shared_section_brings_its_own_lines_only():
    text = VEX.explain(['fanin'])
    assert '{"t":"fanin"' in text and 'merges `from` list' in text
    assert '{"t":"pair"' not in text and 'shared trunk + spine' not in text


@pytest.mark.parametrize('name, wanted', [('fillStyle', 'cross-hatch'), ('layout', 'rankGap'), ('colorMode', 'one hue per'),
                                          ('fromAt', '0..1'), ('common', 'tooltip'),
                                          ('automated', 'Hard Errors'), ('dag-auto', 'cluster-aware')])
def test_keys_values_and_sections_are_explained_too(name, wanted):
    assert wanted in VEX.explain([name])


def test_several_names_in_one_call(capsys):
    code, out, _ = run(capsys, '--explain', 'arrow,frame', 'node')
    assert code == 0 and all(f'== {n} ==' in out for n in ('arrow', 'frame', 'node'))


def test_without_a_name_it_lists_what_can_be_explained(capsys):
    code, out, _ = run(capsys, '--explain')
    assert code == 0 and set(VS.TYPE_KEYS) <= set(out.split())


def test_an_unknown_name_fails_with_a_suggestion(capsys):
    code, out, err = run(capsys, '--explain', 'arrow', 'sequense')
    assert code == 1 and 'sequense' in err and 'sequence' in err


def test_an_install_without_the_reference_still_lists_the_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(VEX, 'ROOT', tmp_path)
    text = VEX.explain(['queue'])
    assert 'Own keys: items kind mw n' in text and 'references/spec.md' in text


def test_the_skill_sends_the_agent_to_explain_and_search_first():
    skill = (ROOT / 'SKILL.md').read_text(encoding='utf-8')
    assert '--explain' in skill and '--presets <word>' in skill


# ── a name that does not exist ──
def complaint(element: dict) -> str:
    errors, _ = VS.validate_spec({'elements': [{'id': 'a', 'x': 0, 'y': 0, **element}]}, VCORE)
    return ' '.join(errors)


@pytest.mark.parametrize('name, hint', [
    ('postgress', 'Did you mean: postgres'), ('cdn-edge', 'Did you mean: cdn'), ('mongo-atlas', 'mongo'), ('user-db', 'user'),
    ('email', '"icon":"email"'), ('mail', '"icon":"email"'),
    ('payment', '{"t":"service"'), ('notification', '{"t":"service"'), ('sms', '{"t":"service"'),
])
def test_an_unknown_preset_brings_a_hint_that_works(name, hint):
    text = complaint({'t': 'node', 'preset': name})
    assert hint in text and 'sns' not in text and 'agent' not in text
    if sample := re.search(r'\{"t".*?\}', text):
        assert complaint({'w': 160, 'h': 80, **json.loads(sample[0])}) == ''


@pytest.mark.parametrize('name, hint', [('mail', 'Did you mean: email'), ('worker', '"preset":"worker"'), ('webhook', '"preset":"webhook"'),
                                        ('notification', 'leave it out')])
def test_an_unknown_icon_brings_a_hint_that_works(name, hint):
    assert hint in complaint({'t': 'box', 'w': 160, 'h': 80, 'text': 'A', 'icon': name})


# ── searching the catalog ──
def test_presets_and_icons_can_be_searched(capsys):
    code, out, _ = run(capsys, '--presets', 'redis')
    assert code == 0 and re.search(r'^ +redis ', out, re.M) and 'kafka' not in out and len(out) < 1500
    code, out, _ = run(capsys, '--presets', 'pg')           # an alias finds its preset
    assert code == 0 and re.search(r'^ +postgres ', out, re.M)
    code, out, _ = run(capsys, '--icons', 'mail', 'kafka')
    assert code == 0 and re.search(r'^ +email ', out, re.M) and re.search(r'^ +kafka ', out, re.M) and 'redis' not in out


def test_a_search_without_a_match_fails_with_the_same_hint(capsys):
    code, _, err = run(capsys, '--presets', 'mail')
    assert code == 1 and '"icon":"email"' in err
    code, _, err = run(capsys, '--icons', 'worker')
    assert code == 1 and '"preset":"worker"' in err


def test_without_a_word_the_whole_catalog_is_listed_as_before(capsys):
    assert run(capsys, '--presets')[1].count(' -> ') == 452
    assert sum(line.startswith('  ') for line in run(capsys, '--icons')[1].splitlines()) == 330 + 188


# ── a nudge that says how much ──
def drawn(capsys, tmp_path, elements: list[dict], *flags) -> str:
    spec = tmp_path / 'fig.json'
    spec.write_text(json.dumps({'elements': elements}), encoding='utf-8')
    return run(capsys, spec, '--dry-run', *flags)[1]


@pytest.mark.parametrize('gap, label, axis', [(30, '1. INSERT', 'x'), (70, 'submit', 'x'), (100, '1. INSERT', 'x'), (90, '3. order.created', 'x'),
                                              (50, 'charge', 'y'), (30, 'charge the card\nof the buyer', 'y')])
def test_a_crowded_label_says_how_far_to_move_the_shapes(capsys, tmp_path, gap, label, axis):
    def figure(gap: float) -> list[dict]:
        a = {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 60, 'text': 'A'}
        b = {**a, 'id': 'b', 'text': 'B', axis: gap + (120 if axis == 'x' else 60)}
        return [a, b, {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': label}]

    said = re.search(r'label .*?(\d+) further apart', drawn(capsys, tmp_path, figure(gap)))
    assert said, 'the nudge gives no distance'
    after = drawn(capsys, tmp_path, figure(gap + int(said[1])))
    assert 'label' not in after and 'heads hide' not in after


# ── keys that were dropped without a word ──
@pytest.mark.parametrize('layout', ['manual', 'dag-lr'])
def test_the_text_of_a_frame_is_its_title(layout):
    name = 'Billing and invoices of every country'          # wider than what it holds, so it sets the width of its zone

    def drawn_as(key: str) -> list:
        inside = [{'t': 'box', 'id': i, 'w': 120, 'h': 60, 'text': i, **({'x': 60 + 400 * n, 'y': 60} if layout == 'manual' else {})}
                  for n, i in enumerate('ab')]
        frames = [{'t': 'frame', 'id': f'zone-{b["id"]}', key: name, 'contains': [b['id']]} for b in inside]
        out = ve.build_spec({'layout': layout, 'elements': [*inside, {'t': 'arrow', 'from': 'a', 'to': 'b'}, *frames]})['skeleton']
        return [(e.get('type'), e.get('text'), e.get('x'), e.get('y'), e.get('width'), e.get('height')) for e in out]

    assert name in str(drawn_as('title'))
    assert drawn_as('text') == drawn_as('title')


# ── what only the finished picture used to show ──
def two_boxes(gap: float, axis: str = 'x', **arrow) -> list[dict]:
    a = {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 60, 'text': 'A'}
    return [a, {**a, 'id': 'b', 'text': 'B', axis: gap + (120 if axis == 'x' else 60)}, {'t': 'arrow', 'from': 'a', 'to': 'b', **arrow}]


def badge_and_label(elements: list[dict]) -> tuple[dict, dict]:
    built = ve.build_spec({'elements': elements})
    drawn = ve_lint._synth_conv(built['skeleton'], built['raw'])
    text = next(e['text'] for e in elements if e['t'] == 'arrow')
    return (next(e for e in drawn if str(e['id']).endswith('~gly~sb')), next(e for e in drawn if e['type'] == 'text' and e['text'] == text))


def room_between(badge: dict, box: dict) -> float:
    """From the rim of the round badge to the nearest edge of the box."""
    r = badge['width'] / 2
    x, y = badge['x'] + r, badge['y'] + r
    return math.hypot(max(box['x'] - x, 0, x - box['x'] - box['width']), max(box['y'] - y, 0, y - box['y'] - box['height'])) - r


@pytest.mark.parametrize('elements', [
    two_boxes(120, text='trả tiền'), two_boxes(96, 'y', text='so giao dịch\ncủa mình với cổng'),
    two_boxes(120, text='charge the card', labelDy=-14), two_boxes(200, text='pay', labelAt=0.2), two_boxes(60, text='too long for it'),
    two_boxes(50, 'y', text='too tall\nfor it\nby far'), two_boxes(90, 'y', text='created', labelDx=10),
], ids=['short', 'two-lines-down', 'floating', 'near-the-start', 'no-room', 'no-room-down', 'beside-a-vertical'])
def test_a_step_badge_keeps_off_the_words_of_its_arrow(elements):
    elements[2]['step'] = 1
    badge, label = badge_and_label(elements)
    assert room_between(badge, label) >= 2
    for shape in elements[:2]:
        assert room_between(badge, {**shape, 'width': shape['w'], 'height': shape['h']}) >= 0


def test_a_step_badge_stays_where_the_spec_puts_it():
    plain, _ = badge_and_label(two_boxes(300, text='pay', step=1))
    by_hand, _ = badge_and_label(two_boxes(300, text='pay', step=1, stepAt=0.5))
    assert plain['x'] == pytest.approx(120 + 6 + 0.18 * 288 - 12)      # an arrow with room keeps the usual place
    assert by_hand['x'] == pytest.approx(120 + 150 - 12)


def wide(gap: float, **top) -> dict:
    return {**top, 'elements': two_boxes(gap, text='a label with room', size=15)}


def test_a_dry_run_tells_what_the_text_shrinks_to(capsys, tmp_path):
    def dry(spec: dict) -> tuple[int, str]:
        file = tmp_path / 'fig.json'
        file.write_text(json.dumps(spec), encoding='utf-8')
        return run(capsys, file, '--dry-run')[:2]

    assert 'smallest text' not in dry(wide(380))[1]                                      # 640 wide: nothing shrinks
    code, said = dry(wide(620))
    assert code == 0 and re.search(r'smallest text 11\.4px .*Figure is 880 wide', said)   # 15 x 666 / 880
    assert 'smallest text' not in dry(wide(620, target='docs'))[1]                       # a wider column
    code, said = dry(wide(1500))
    assert code == 1 and 'is below the 8.0px limit' in said                              # as the render does


def test_the_mcp_check_tells_it_too():
    answer, _ = mcp_server._tool_validate_spec({'spec': wide(620)})
    assert answer['ok'] and 'smallest text 11.4px' in ' '.join(answer['warnings'])


@pytest.mark.parametrize('route, dx, dy, start, end', [
    ('vh', 230, 170, (55, 62), (224, 198)), ('hv', 230, 170, (116, 28), (285, 164)),
    ('vh', -230, -170, (55, -6), (-114, -142)), ('hv', -230, -170, (-6, 28), (-175, -108)),
])
def test_a_corner_route_without_sides_enters_a_shape_through_the_middle_of_an_edge(route, dx, dy, start, end):
    a = {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 110, 'h': 56, 'text': 'A'}
    built = ve.build_spec({'elements': [a, {**a, 'id': 'b', 'x': dx, 'y': dy}, {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': route}]})
    points = built['lint_arrows'][0][2]
    assert len(points) == 3 and points[0] == pytest.approx(start) and points[-1] == pytest.approx(end)


def test_a_corner_route_between_shapes_that_face_each_other_is_left_alone():
    a = {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 110, 'h': 56, 'text': 'A'}
    built = ve.build_spec({'elements': [a, {**a, 'id': 'b', 'x': 230, 'y': 10}, {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'vh'}]})
    start, *_, end = built['lint_arrows'][0][2]
    assert 110 <= start[0] <= 116 and 224 <= end[0] <= 230             # across the gap, not around through the top


def test_a_corner_route_keeps_its_side_when_another_arrow_ends_on_the_same_shape():
    box = {'t': 'box', 'w': 110, 'h': 56, 'text': 'x'}
    built = ve.build_spec({'elements': [
        {**box, 'id': 'd', 'x': 0, 'y': 160}, {**box, 'id': 'e', 'x': 230, 'y': 160}, {**box, 'id': 'g', 'x': 230, 'y': 330},
        {'t': 'arrow', 'from': 'd', 'to': 'g', 'route': 'vh'}, {'t': 'arrow', 'from': 'e', 'to': 'g'},
    ]})
    corner, straight = (points for _, _, points, *_ in built['lint_arrows'])
    assert corner[-1] == pytest.approx((224, 358))
    assert straight[0][0] == pytest.approx(straight[-1][0]) == pytest.approx(285)      # alone on the top edge again


@pytest.mark.parametrize('style', ['hatch', 'colorful'])
@pytest.mark.parametrize('columns, categories', [
    (4, ['Phía khách', 'Dịch vụ của mình', 'Bên ngoài', 'Hàng đợi', 'Con người']),
    (3, ['Networking and edge delivery', 'Order and payment services', 'Data platform and reports', 'Third-party providers', 'On-call engineers']),
    (4, ['Front', 'Middle', 'Back']),
])
def test_an_automatic_legend_is_not_wider_than_the_figure(style, columns, categories):
    boxes = [{'t': 'box', 'id': f'b{i}', 'x': 170 * (i % columns), 'y': 110 * (i // columns), 'w': 130, 'h': 60, 'text': 'x', 'category': c}
             for i, c in enumerate(categories)]
    drawn = ve.build_spec({'style': style, 'autoLegend': True, 'elements': boxes})['skeleton']
    legend = next(e for e in drawn if '_auto_legend' in str(e.get('id')) and e['type'] == 'rectangle' and '~sw' not in e['id'])
    assert legend['x'] == 0 and legend['width'] <= max(b['x'] + b['w'] for b in boxes)
    assert [e['text'] for e in drawn if e['type'] == 'text' and e['text'] in categories] == categories
