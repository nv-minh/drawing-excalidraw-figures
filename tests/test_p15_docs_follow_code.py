"""Counts and lists written in the docs, help texts and gallery page follow the code."""
from __future__ import annotations

import json
import pathlib
import re

import build_reference_sheets as REF
import pytest
import ve
import ve_components as VC
import ve_connectors as VCONN
import ve_core as VCORE
import ve_importers as VIMP
import ve_lint as VLINT
import ve_schema as VS

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = sorted(p.name for p in (ROOT / 'examples').glob('[0-9]*.json'))
TYPES = set(VCORE.MACRO) | set(VCORE.GOC)
TEXTS = [ROOT / n for n in ('README.md', 'README.vi.md', 'SKILL.md', 'action.yml', 'docs/index.html', 'docs/github-action.md',
                            'configs/mcp/README.md', 'evals/README.md', 'pyproject.toml')]
TEXTS += [*(ROOT / 'references').glob('*.md'), *(ROOT / 'scripts').glob('*.py'), *(ROOT / 've_cli').glob('*.py')]

# what is counted -> (how many there are, the noun as the docs write it after the number)
COUNTS = {
    'presets': (len(VC.PRESETS), r'(?:(?:technical|semantic|one-line|`?node`?) )*presets?\b'),
    'preset domains': (len({p[5] for p in VC.PRESETS.values()}), r'(?:technical )?(?:domains?|miền|lĩnh vực)\b'),
    'logos': (len(VC._nap_logos()['icons']), r'(?:(?:offline|brand|SVG) )*logos?\b'),
    'vector icons': (len(json.loads((ROOT / 'assets' / 'icons.json').read_text(encoding='utf-8'))), r'(?:(?:hand-drawn|theme-aware|vector) )*icons?\b(?! librar)'),
    'shape families': (len({p[0] for p in VC.PRESETS.values()} - {'person'} | {'stack'}),      # `stack` is what replicas draw
                       r'(?:(?:semantic|technical|hand-drawn|unmistakable|silhouette|shape|cloud|&) )*(?:families|family macros|họ hình|nhóm hình)\b(?!(?: khối)?(?: kỹ thuật)? (?:lõi|cốt lõi|mở rộng|hạ tầng))'),
    'templates': (len(TEMPLATES), r'(?:(?:built-in|runnable) )?(?:templates?|figure types|mẫu)\b'),
    'element types': (len(TYPES), r'(?:element types|loại phần tử)\b'),
    'styles': (len(ve.STYLE_PRESETS), r'(?:(?:visual|rendering) )*(?:styles?|phong cách)\b'),
    'palettes': (len(VS.PALETTES), r'(?:(?:built-in|WCAG) )*(?:palettes?|bảng màu)\b'),
    'preset aliases': (len(VC.PRESET_ALIASES), r'(?:preset )?aliases\b(?! for logos)'),
    'logo aliases': (len(VC._nap_logos()['aliases']), r'aliases for logos\b'),
    'import formats': (len(VIMP.SUPPORTED_FORMATS) - 1, r'(?:formats?|định dạng)\b'),       # `auto` is not a format
}


@pytest.mark.parametrize('what', COUNTS)
def test_every_count_in_the_docs_is_the_real_one(what):
    real, noun = COUNTS[what]
    rx = re.compile(r'(?<![\w.,/~≤`–-])(\d[\d,]*)\+?\*{0,2}[ -]\*{0,2}' + noun, re.I)
    found, wrong = 0, []
    for path in TEXTS:
        for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            for m in rx.finditer(line):
                found += 1
                if m.group(1) != str(real):
                    wrong.append(f'{path.relative_to(ROOT)}:{n}: "{m.group(0)}"')
    assert found, f'no text counts {what} any more: drop this entry'
    assert not wrong, f'{real} {what} exist, but:\n' + '\n'.join(wrong)


@pytest.mark.parametrize('name', TEMPLATES)
def test_every_template_has_its_section_in_figure_types(name):
    text = (ROOT / 'references' / 'figure-types.md').read_text(encoding='utf-8')
    assert re.search(rf'^### .*`{re.escape(name)}`', text, re.M)


@pytest.mark.parametrize('readme, heading', [('README.md', 'element types at a glance'), ('README.vi.md', 'loại phần tử** (')])
def test_the_table_of_element_types_is_complete(readme, heading):
    text = (ROOT / readme).read_text(encoding='utf-8')
    table = text[text.index(heading):]
    rows = [r.split(' | ') for r in table[:table.index('\n### ')].splitlines() if re.match(r'\| \*\*', r)]
    listed = {t for r in rows for t in re.findall(r'`([\w-]+)`', r[2]) if t in TYPES}
    assert listed == TYPES
    assert sum(int(r[1]) for r in rows) == len(TYPES)


def test_the_spec_reference_names_every_element_type():
    text = (ROOT / 'references' / 'spec.md').read_text(encoding='utf-8')
    assert not TYPES - set(re.findall(r'`([\w-]+)`', text))


# ── the pictures of "Visual reference" ──
FAMILIES = {'window', 'gateway', 'service', 'stack', 'db', 'cache', 'bucket', 'queue', 'pipe', 'cloud', 'monitor', 'ai', 'rack',
            'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'bus'}


def test_the_reference_sheets_cover_every_style_shape_role_and_preset():
    assert set(REF.STYLES) == set(ve.STYLE_PRESETS)
    assert set(REF.SHAPES) >= FAMILIES | set(VCORE.SHAPES) | {'hexagon', 'octagon', 'parallelogram', 'trapezoid', 'chevron',
                                                              'stadium', 'pill', 'cylinder', 'banner'}
    hues = [e['sub'] for e in REF.roles()['elements'] if e['t'] == 'node']
    assert sorted(hues) == sorted(set(VCORE._ROLE_CATEGORY_COLORS.values()))
    drawn = [e['preset'] for part in range(len(REF.PRESET_SHEETS)) for e in REF.presets(part)['elements'] if e['t'] == 'node']
    assert sorted(drawn) == sorted(ve.PRESETS)


@pytest.mark.parametrize('name', REF.SPECS)
def test_a_reference_sheet_compiles_without_errors(name):
    spec = REF.SPECS[name]()
    ctx = VCORE.RenderContext.from_spec(spec)
    out, raw, hinh, arrows, els = VCORE.dung(spec['elements'], ctx=ctx)
    errors, _ = VLINT.soat(VLINT._synth_conv(out, raw), hinh, arrows, els, out, None, spec_raw=spec['elements'], ctx=ctx)
    assert not errors


def test_the_arrow_sheet_shows_every_kind_route_head_and_connector():
    drawn = REF.arrows()['elements']
    spec_md = (ROOT / 'references' / 'spec.md').read_text(encoding='utf-8')
    heads = re.search(r'\| `head` `tail` `both` \| (.*) \|', spec_md).group(1).replace('`both: true`', '')
    used = {key: {e[key] for e in drawn if key in e} for key in ('edgeKind', 'route', 'head')}
    assert used['edgeKind'] == set(VCONN.VALID_EDGE_KINDS) and used['route'] == set(VS.VALID_ROUTES)
    assert used['head'] == set(re.findall(r'`([a-z-]+)`', heads)) - {'barGap'}
    assert {'fanout', 'fanin', 'pair', 'trunk'} <= {e['t'] for e in drawn}


@pytest.mark.parametrize('readme, other', [('README.md', 'vi'), ('README.vi.md', 'en')])
def test_both_readmes_show_every_reference_picture(readme, other):
    """A picture with words in one language is shown in the README of that language only."""
    text = (ROOT / readme).read_text(encoding='utf-8')
    pictures = {p.name for p in REF.OUT_DIR.glob('*.png')}
    assert pictures == {'styles.png', *(f'{n}-{t}.png' for n in REF.NAMES if n not in ('looks', 'styles') for t in ('light', 'dark'))}
    shown = {p for p in pictures if f'-{other}-' not in p}
    assert set(re.findall(r'docs/images/reference/([\w-]+\.png)', text)) == shown


def test_the_figure_from_a_note_says_the_same_in_both_languages():
    en, vi = (REF.from_note(lang)['elements'] for lang in ('en', 'vi'))
    words = ('text', 'sub', 'title')
    assert [{k: v for k, v in e.items() if k not in words} for e in en] == [{k: v for k, v in e.items() if k not in words} for e in vi]
    assert [sorted(e) for e in en] == [sorted(e) for e in vi]


@pytest.mark.parametrize('readme', ['README.md', 'README.vi.md'])
def test_the_readme_opens_with_pictures(readme):
    """Whoever opens the repo sees figures first: eight of them within the first 350 words."""
    text = (ROOT / readme).read_text(encoding='utf-8')
    eighth = [m.start() for m in re.finditer(r'<img ', text)][7]
    read = re.sub(r'<[^>]+>|\]\([^)]*\)|[#>*`|\[]', ' ', text[:eighth])
    assert len(read.split()) <= 350
