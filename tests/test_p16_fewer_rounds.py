"""Fewer tokens and fewer renders per figure: `--explain <type>`, `--presets <word>`, and messages that say what to write."""
from __future__ import annotations

import json
import pathlib
import re

import pytest
import ve
import ve_core as VCORE
import ve_explain as VEX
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
    assert run(capsys, '--presets')[1].count(' -> ') == 414
    assert sum(line.startswith('  ') for line in run(capsys, '--icons')[1].splitlines()) == 294 + 188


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
