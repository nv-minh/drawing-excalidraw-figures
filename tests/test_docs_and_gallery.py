"""Fast regression tests for docs, references, examples (45 templates), gallery, and CI."""
import json
import math
import pathlib
import re
import subprocess
import sys

import theme as T
import ve
import ve_autofix as VAF
import ve_components as VC
import ve_schema as VS

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCS_HTML = ROOT / 'docs' / 'index.html'
DOCS_IMAGES = ROOT / 'docs' / 'images'
EXAMPLES = sorted((ROOT / 'examples').glob('*.json'))
NEW_EXAMPLES = [
    '31-cloud-vpc-zones.json',
    '32-event-mesh-pipeline.json',
    '33-sequence-activations.json',
    '34-clean-slide-blueprint.json',
]


def _collect_referenced_docs_images():
    """Return every docs/images/* path referenced statically or dynamically by docs/index.html & READMEs."""
    html = DOCS_HTML.read_text(encoding='utf-8')
    used = set()

    # 1. Static image/svg references in docs/index.html (ignore JS template literals containing ${)
    for m in re.findall(r'images/[a-zA-Z0-9_./-]+', html):
        if '$' in m:
            continue
        p = ROOT / 'docs' / m
        if p.suffix:
            used.add(p.relative_to(ROOT).as_posix())

    # 2. Dynamic data-base attributes (light/dark, plus -en-light/-en-dark for examples/ & chien-luoc/)
    for base in re.findall(r'data-base="(images/[^"]+)"', html):
        if '$' in base:
            continue
        for suf in ('-light.png', '-dark.png'):
            used.add(f'docs/{base}{suf}')
        if base.startswith(('images/examples/', 'images/chien-luoc/')):
            for suf in ('-en-light.png', '-en-dark.png'):
                used.add(f'docs/{base}{suf}')

    # 3. Dynamic model-switch buttons in .ytuong (data-b)
    for base in re.findall(r'data-b="(images/[^"]+)"', html):
        for suf in ('-light.png', '-dark.png'):
            used.add(f'docs/{base}{suf}')

    # 4. Fixed light/dark preview pair in workflow step (.haicap), swapped to -en in EN mode
    for block in re.findall(r'class="haicap".*?</div>', html, re.S):
        for stem, mode in re.findall(r'src="(images/[^"]+)-(light|dark)\.png"', block):
            used.add(f'docs/{stem}-{mode}.png')
            used.add(f'docs/{stem}-en-{mode}.png')

    # 5. Hero EN SVG swap
    if 'mvcc-snapshot-en.svg' in html:
        used.add('docs/images/hero/mvcc-snapshot-en.svg')

    # 6. Dynamic 4-model comparison gallery (MODELS x CASES)
    models = re.findall(r"\['([a-z]+)',\s*'[^']+'\]", html)
    cases = re.findall(r"\{\s*id:'([^']+)'", html)
    for case_id in cases:
        for mod in models:
            used.add(f'docs/images/cmp/{case_id}/{mod}-light.png')
            used.add(f'docs/images/cmp/{case_id}/{mod}-dark.png')

    # 7. Static references from README.md and README.vi.md
    for readme_name in ('README.md', 'README.vi.md'):
        txt = (ROOT / readme_name).read_text(encoding='utf-8')
        for m in re.findall(r'docs/images/[a-zA-Z0-9_./-]+', txt):
            used.add(m)

    return used


class TestThemeTokenParity:
    def test_docs_index_html_tokens_match_engine_theme_light_and_dark(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        m_light = re.search(r':root\{([^}]+)\}', html)
        m_dark = re.search(r':root\[data-theme=dark\]\{([^}]+)\}', html)
        assert m_light and m_dark, 'docs/index.html must define both :root and :root[data-theme=dark]'

        light_vars = dict(re.findall(r'--([a-z0-9-]+)\s*:\s*([^;]+);', m_light.group(1)))
        dark_vars = dict(re.findall(r'--([a-z0-9-]+)\s*:\s*([^;]+);', m_dark.group(1)))

        mismatches = []
        for group in (T.TOKENS, T.FILL_TOKENS, T.UI_TOKENS, T.CODE_TOKENS):
            for key, (light_val, dark_val) in group.items():
                if light_vars.get(key) != light_val:
                    mismatches.append(f'light --{key}: html={light_vars.get(key)!r} != theme={light_val!r}')
                if dark_vars.get(key) != dark_val:
                    mismatches.append(f'dark --{key}: html={dark_vars.get(key)!r} != theme={dark_val!r}')
        assert not mismatches, '\n'.join(mismatches)


class TestExamplesSuite:
    def test_all_45_examples_validate_and_have_non_empty_strategy(self):
        assert len(EXAMPLES) == 61, f'Expected 61 example templates, found {len(EXAMPLES)}'
        problems = []
        for path in EXAMPLES:
            spec = json.loads(path.read_text(encoding='utf-8'))
            strat = spec.get('strategy')
            if not isinstance(strat, str) or not strat.strip():
                problems.append(f'{path.name}: missing or empty strategy')
            elif strat not in ve.STRATEGIES:
                problems.append(f'{path.name}: unknown strategy {strat!r}')
            errs, warns = VS.validate_spec(spec, ve, base_dir=path.parent)
            if errs or warns:
                problems.append(f'{path.name}: errs={errs} warns={warns}')
        assert not problems, '\n'.join(problems)

    def test_four_new_examples_pass_strict_dry_run_with_zero_warnings(self):
        paths = [str(ROOT / 'examples' / name) for name in NEW_EXAMPLES]
        for p in paths:
            assert pathlib.Path(p).is_file(), f'Missing new template: {p}'
        r = subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / 've.py'), *paths, '--dry-run', '--strict'],
            capture_output=True, text=True, timeout=30,
        )
        assert r.returncode == 0, f'--dry-run --strict failed:\n{r.stdout}\n{r.stderr}'
        assert '•' not in r.stdout and '✗' not in r.stdout, f'Unexpected warnings/errors:\n{r.stdout}'

    def test_no_text_lies_on_a_border_when_a_template_is_drawn_in_hatch(self):
        """A card holds its name, a tile has it below: a frame sized for cards can end in the middle of that name."""
        on_border = []
        for path in EXAMPLES:
            spec = {**json.loads(path.read_text(encoding='utf-8')), 'style': 'hatch'}
            found = VAF._evaluate_spec(spec, ctx=None, base_dir=path.parent).diagnostics
            on_border += [f'{path.stem}: {d.message}' for d in found if 'border of shape' in d.message]
        assert not on_border, '\n'.join(on_border)

    def test_no_label_hides_the_edge_of_a_shape_when_a_template_is_drawn_in_polished(self):
        """`polished` puts a soft background behind every arrow label: in a narrow gap it covers the edges of the shapes on both sides."""
        hidden = []
        for path in EXAMPLES:
            built = ve.build_spec({**json.loads(path.read_text(encoding='utf-8')), 'style': 'polished'}, base_dir=path.parent)
            joined = {k for start, end, *_ in built['lint_arrows'] for k in (start, end)}
            shapes = {k: built['hinh'][k] for k in joined - {None, *(arrow['_el_id'] for *_, arrow in built['lint_arrows'])}}
            for o in built['skeleton']:
                if not str(o.get('id')).endswith('~gly~pl') or o['strokeColor'] != 'transparent':
                    continue
                for name, q in shapes.items():
                    left, top = o['x'] - q['x'], o['y'] - q['y']                # how far the background starts inside the shape
                    right, bottom = q['w'] - left - o['width'], q['h'] - top - o['height']
                    reach = min(left + o['width'], right + o['width'], top + o['height'], bottom + o['height'])
                    if reach > 1 and min(left, top, right, bottom) < 0:         # 1: half the width of the line around a shape
                        hidden.append(f"{path.stem}: {o['label']['text']!r} covers the edge of {name!r} by {reach:.1f}")
        assert not hidden, '\n'.join(hidden)

    def test_no_arrow_of_a_template_has_a_tiny_kink(self):
        """Between two shapes that are only nearly in line the arrow turns twice just before its end, which crushes the arrowhead."""
        kinks = []
        for path in EXAMPLES:
            spec = json.loads(path.read_text(encoding='utf-8'))
            for style in (spec.get('style', 'sketch'), 'hatch'):                # tiles have their own size, so other shapes are in line
                for start, end, pts, *_ in ve.build_spec({**spec, 'style': style}, base_dir=path.parent)['lint_arrows']:
                    if 2 < len(pts) < 8 and min(map(math.dist, pts, pts[1:])) < 8:
                        kinks.append(f'{path.stem} in {style}: {start} -> {end}')
        assert not kinks, '\n'.join(kinks)


class TestGalleryAndImages:
    def test_every_referenced_docs_asset_exists_and_no_orphans_in_docs_images(self):
        used = _collect_referenced_docs_images()
        missing = sorted(rel for rel in used if not (ROOT / rel).is_file())
        assert not missing, f'Referenced assets missing on disk:\n' + '\n'.join(missing)

        on_disk = {
            p.relative_to(ROOT).as_posix()
            for p in DOCS_IMAGES.rglob('*')
            if p.is_file() and p.name != '.DS_Store'
        }
        orphans = sorted(on_disk - used)
        assert not orphans, f'Unreferenced orphan files in docs/images/ ({len(orphans)}):\n' + '\n'.join(orphans)

    def test_docs_index_html_audited_copy_fixes(self):
        html = DOCS_HTML.read_text(encoding='utf-8')
        assert 'Bốn bước, không hơn' not in html
        assert 'Sáu bước, rõ ràng từ đầu' in html
        assert 'sequence với khung alt/else' not in html
        assert 'no butterfly changes color' not in html
        assert 'no peppered moth changes color' in html
        # Install section clones before running npm ci
        install_sec = html[html.index('id="cai-dat"'):]
        assert install_sec.index('git clone') < install_sec.index('npm ci')


class TestDocsAndReferences:
    def test_component_catalog_matches_ve_presets_exactly_and_excludes_invalid_doc_preset(self):
        cat = (ROOT / 'references' / 'component-catalog.md').read_text(encoding='utf-8')
        preset_cells = []
        for line in cat.splitlines():
            if line.startswith('|') and not line.startswith('|---') and not line.startswith('| Component'):
                cols = [c.strip() for c in line.strip('|').split('|')]
                if len(cols) == 4:
                    preset_cells.extend(re.findall(r'`([a-z0-9][a-z0-9_-]*)`', cols[3]))
        documented = set(preset_cells)
        real = set(VC.PRESETS.keys())

        assert 'doc' not in documented, 'Invalid preset `doc` must not be listed in Presets column'
        assert documented == real, (
            f'Preset catalog drift: missing={sorted(real - documented)}, invalid={sorted(documented - real)}'
        )

    def test_no_broken_internal_markdown_anchors_in_skill_and_references(self):
        md_files = [ROOT / 'SKILL.md'] + sorted((ROOT / 'references').glob('*.md'))
        broken = []
        for f in md_files:
            txt = f.read_text(encoding='utf-8')
            headings = set()
            for line in txt.splitlines():
                m = re.match(r'^#{1,6}\s+(.+)$', line)
                if m:
                    slug = m.group(1).strip().lower()
                    slug = re.sub(r'[^\w\s-]', '', slug)
                    slug = re.sub(r'\s+', '-', slug)
                    headings.add(slug)
            for anc in re.findall(r'\]\(#([^)]+)\)', txt):
                if anc not in headings:
                    broken.append(f'{f.name}: #{anc}')
        assert not broken, 'Broken internal anchors:\n' + '\n'.join(broken)

    def test_evals_order_pipeline_uses_visual_file_graders_and_gitignore_has_pytest_cache(self):
        prompt = (ROOT / 'evals' / 'kien-truc-order-pipeline' / 'prompt.md').read_text(encoding='utf-8')
        assert 'order-pipeline.json' in prompt
        graders_dir = ROOT / 'evals' / 'kien-truc-order-pipeline' / 'graders'
        grader_texts = {p.name: p.read_text(encoding='utf-8') for p in sorted(graders_dir.glob('*.md'))}
        assert any('order-pipeline-light.png' in t and 'source: file' in t for t in grader_texts.values())
        assert any('order-pipeline-dark.png' in t and 'source: file' in t for t in grader_texts.values())

        gitignore = (ROOT / '.gitignore').read_text(encoding='utf-8')
        assert '.pytest_cache/' in gitignore
