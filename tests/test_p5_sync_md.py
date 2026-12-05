"""Comprehensive test suite for Phase P5 Item #3: Automatic Markdown Diagram Sync (`scripts/ve_sync_md.py`).

Covers:
  - CommonMark-aware fenced block discovery (`excalidraw`, `excalidraw-spec`, `ve`, `ve-spec`,
    `mermaid`, 4-backtick fences, tilde `~~~` fences, `<!-- ve:sync -->`, `<!-- ve:ignore -->`,
    directive & info-string attribute parsing, deterministic naming & deduplication).
  - Security: strict path-traversal sanitization (`../../etc/passwd`, absolute paths, Windows
    reserved names) and HTML attribute escaping (`"`, `'`, `&`, `<script>`).
  - Incremental SHA-256 caching, idempotency, marker-only replacement, CRLF/LF preservation,
    `<details>` collapse idempotency, and `force=True`.
  - `--check` (CI drift detection without writes) and `--dry-run` (validation & planning without writes).
  - Both `format="png"` (`<picture>` dark/light) and `format="svg"` (standalone `<img>`).
  - Real Chromium E2E (`@pytest.mark.slow`) syncing an `excalidraw` JSON block + `mermaid` block
    in one warm Playwright session and verifying real `-light.png` & `-dark.png` outputs.
"""
from __future__ import annotations

import json
import pathlib
import re
import struct
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ve_sync_md as VSM  # noqa: E402

# Minimal valid PNG header (1x1 transparent pixel) for fast mocked renderer tests
_TINY_PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
    b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
)

_SIMPLE_SPEC = {
    'layout': 'dag-lr',
    'elements': [
        {'t': 'box', 'id': 'a', 'text': 'Client', 'fill': 'soft'},
        {'t': 'box', 'id': 'b', 'text': 'Server', 'fill': 'soft'},
        {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'HTTP'},
    ],
}


def _make_fake_renderer(calls: list[dict] | None = None):
    """Return a fast in-memory renderer hook that writes stub PNG/SVG files without Chromium."""
    recorded = calls if calls is not None else []

    def _render(spec, out_dir: pathlib.Path, name: str, ctx):
        recorded.append({
            'name': name,
            'spec': spec,
            'out_dir': out_dir,
            'style': ctx.style,
            'palette': ctx.palette.get('name', 'default'),
            'svg_only': ctx.svg_only,
            'standalone_svg': ctx.standalone_svg,
            'scale': ctx.scale,
            'target': ctx.target,
        })
        (out_dir / f'{name}.svg').write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" data-name="{name}"></svg>',
            encoding='utf-8',
        )
        if not ctx.svg_only:
            (out_dir / f'{name}-light.png').write_bytes(_TINY_PNG)
            (out_dir / f'{name}-dark.png').write_bytes(_TINY_PNG)
        return {'ok': True, 'errors': [], 'warnings': []}

    return _render, recorded


# ═══════════════════════════ 1. BLOCK DISCOVERY & PARSING ═══════════════════════════

class TestBlockDiscoveryAndParsing:
    def test_discovers_all_spec_langs_and_tilde_fences(self):
        spec_json = json.dumps(_SIMPLE_SPEC)
        md = (
            '# Title\n\n'
            f'```excalidraw\n{spec_json}\n```\n\n'
            f'```excalidraw-spec name=second\n{spec_json}\n```\n\n'
            f'```ve name=third\n{spec_json}\n```\n\n'
            f'~~~ve-spec name=fourth\n{spec_json}\n~~~\n\n'
            '```python\nprint("ignored")\n```\n'
        )
        blocks = VSM.parse_markdown_blocks(md, md_stem='arch')
        assert [b.lang for b in blocks] == ['excalidraw', 'excalidraw-spec', 've', 've-spec']
        assert all(b.kind == 'excalidraw' for b in blocks)
        assert [b.name for b in blocks] == ['arch-diagram-1', 'second', 'third', 'fourth']
        assert blocks[3].fence_char == '~' and blocks[3].fence_len == 3

    def test_mermaid_opt_in_vs_include_mermaid_and_ignore(self):
        md = (
            '```mermaid\n'
            'flowchart LR\n'
            '  A --> B\n'
            '```\n\n'
            '<!-- ve:sync name=order-flow alt="Order pipeline" style=clean -->\n'
            '```mermaid\n'
            'flowchart LR\n'
            '  X --> Y\n'
            '```\n\n'
            '<!-- ve:ignore -->\n'
            '```mermaid\n'
            'flowchart LR\n'
            '  P --> Q\n'
            '```\n'
        )
        # Default include_mermaid=False -> ONLY the block with <!-- ve:sync --> is discovered
        blocks_default = VSM.parse_markdown_blocks(md, include_mermaid=False, md_stem='doc')
        assert len(blocks_default) == 1
        assert blocks_default[0].kind == 'mermaid'
        assert blocks_default[0].name == 'order-flow'
        assert blocks_default[0].has_sync_directive is True
        assert blocks_default[0].alt == 'Order pipeline'
        assert blocks_default[0].style == 'clean'

        # include_mermaid=True -> first two mermaid blocks discovered, third still skipped by <!-- ve:ignore -->
        blocks_all = VSM.parse_markdown_blocks(md, include_mermaid=True, md_stem='doc')
        assert len(blocks_all) == 2
        assert [b.name for b in blocks_all] == ['doc-diagram-1', 'order-flow']

    def test_ve_ignore_skips_excalidraw_and_resets_after_prose(self):
        spec_json = json.dumps(_SIMPLE_SPEC)
        md = (
            '<!-- ve:ignore -->\n'
            f'```excalidraw name=skip-me\n{spec_json}\n```\n\n'
            '<!-- ve:ignore -->\n'
            'This prose line cancels the stray ignore comment above.\n\n'
            f'```excalidraw name=keep-me\n{spec_json}\n```\n'
        )
        blocks = VSM.parse_markdown_blocks(md)
        assert [b.name for b in blocks] == ['keep-me']

    def test_four_backtick_fences_and_nested_inner_fences(self):
        spec_json = json.dumps(_SIMPLE_SPEC)
        code_spec = json.dumps({
            'elements': [{'t': 'code', 'x': 10, 'y': 10, 'text': '```python\nx = 1\n```'}],
        })
        md = (
            'Documentation showing an example block:\n\n'
            '````markdown\n'
            '```excalidraw name=not-a-real-diagram\n'
            f'{spec_json}\n'
            '```\n'
            '````\n\n'
            'Inline backticks should not open a fence: ```excalidraw```\n\n'
            'Real 4-backtick diagram containing triple backticks in its JSON:\n\n'
            '````excalidraw name=real-four-tick\n'
            f'{code_spec}\n'
            '````\n'
        )
        blocks = VSM.parse_markdown_blocks(md)
        assert len(blocks) == 1
        assert blocks[0].name == 'real-four-tick'
        assert blocks[0].fence_len == 4
        assert '```python' in blocks[0].body

    def test_directive_and_info_string_attribute_parsing_and_precedence(self):
        spec_with_json_name = json.dumps({
            'name': 'json-named',
            **_SIMPLE_SPEC,
        })
        md = (
            '<!-- ve:sync name=order-flow style=clean palette=ocean alt="Order pipeline" format=png -->\n'
            f'```excalidraw style=blueprint\n{spec_with_json_name}\n```\n\n'
            f'```excalidraw\n{spec_with_json_name}\n```\n\n'
            f'```excalidraw {{name=braced-one alt=\'Single quoted\' collapse}}\n{json.dumps(_SIMPLE_SPEC)}\n```\n'
        )
        blocks = VSM.parse_markdown_blocks(md, md_stem='guide')
        assert len(blocks) == 3

        # Explicit name= wins over JSON "name"; info-string style= overrides directive style=
        b0 = blocks[0]
        assert b0.name == 'order-flow'
        assert b0.style == 'blueprint'
        assert b0.palette == 'ocean'
        assert b0.alt == 'Order pipeline'
        assert b0.format == 'png'

        # JSON "name" wins over <md_stem>-diagram-<N>
        assert blocks[1].name == 'json-named'

        # Braced info-string attrs, single quotes, bare boolean flag
        b2 = blocks[2]
        assert b2.name == 'braced-one'
        assert b2.alt == 'Single quoted'
        assert b2.collapse is True

    def test_duplicate_names_are_deduplicated_deterministically(self):
        spec_json = json.dumps(_SIMPLE_SPEC)
        md = (
            f'```excalidraw name=arch\n{spec_json}\n```\n\n'
            f'```excalidraw name=arch\n{spec_json}\n```\n\n'
            f'```excalidraw name=arch\n{spec_json}\n```\n'
        )
        blocks = VSM.parse_markdown_blocks(md)
        assert [b.name for b in blocks] == ['arch', 'arch-2', 'arch-3']


# ═══════════════════════════ 2. SECURITY & ESCAPING ═══════════════════════════

class TestSecurityAndEscaping:
    @pytest.mark.parametrize('malicious', [
        '../../etc/passwd',
        '/etc/passwd',
        '..\\..\\Windows\\System32\\cmd',
        '../secret/file',
        '..',
        '.',
        '///',
        'foo..bar/baz',
        'CON',
        'my diagram! (v2) <script>',
    ])
    def test_sanitize_diagram_name_prevents_path_traversal(self, malicious):
        safe = VSM.sanitize_diagram_name(malicious, fallback='doc-diagram-1')
        assert re.fullmatch(r'[a-zA-Z0-9_-]+', safe), f'unsafe name produced: {safe!r}'
        assert '..' not in safe
        assert '/' not in safe
        assert '\\' not in safe
        assert not pathlib.Path(safe).is_absolute()

    def test_malicious_name_in_markdown_writes_strictly_inside_assets_dir(self, tmp_path):
        md_file = tmp_path / 'security.md'
        md_file.write_text(
            '<!-- ve:sync name=../../etc/passwd -->\n'
            f'```excalidraw\n{json.dumps(_SIMPLE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        renderer, calls = _make_fake_renderer()
        summary = VSM.sync_markdown_files([md_file], renderer=renderer)
        assert summary.ok is True
        assert len(calls) == 1
        used_name = calls[0]['name']
        assert re.fullmatch(r'[a-zA-Z0-9_-]+', used_name)
        assert '..' not in used_name and '/' not in used_name
        diagrams_dir = (tmp_path / 'diagrams').resolve()
        for asset in summary.files[0].assets:
            assert asset.resolve().parent == diagrams_dir
            assert asset.is_file()

    def test_html_attribute_escaping_on_alt_and_paths(self, tmp_path):
        md_file = tmp_path / 'xss.md'
        evil_alt = 'Order "A" & \'B\' <script>alert("xss")</script>'
        md_file.write_text(
            f'<!-- ve:sync name=safe-box alt="{evil_alt.replace(chr(34), chr(92) + chr(34))}" -->\n'
            f'```excalidraw\n{json.dumps(_SIMPLE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        renderer, _calls = _make_fake_renderer()
        summary = VSM.sync_markdown_files([md_file], renderer=renderer)
        assert summary.ok is True
        content = md_file.read_text(encoding='utf-8')
        m_generated = re.search(r'<!-- ve:begin .*?<!-- ve:end -->', content, flags=re.S)
        assert m_generated is not None
        generated = m_generated.group(0)
        assert '<script>' not in generated
        assert '&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;' in generated
        assert 'Order &quot;A&quot; &amp; &#x27;B&#x27;' in generated

    def test_assets_dir_with_spaces_is_url_escaped_in_srcset(self, tmp_path):
        md_file = tmp_path / 'spaces.md'
        md_file.write_text(
            f'```excalidraw name=flow\n{json.dumps(_SIMPLE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        renderer, _calls = _make_fake_renderer()
        summary = VSM.sync_markdown_files([md_file], assets_dir='my diagrams', renderer=renderer)
        assert summary.ok is True
        content = md_file.read_text(encoding='utf-8')
        assert 'srcset="my%20diagrams/flow-dark.png"' in content
        assert 'src="my%20diagrams/flow-light.png"' in content
        assert (tmp_path / 'my diagrams' / 'flow-light.png').is_file()


# ═══════════════════════════ 3. IDEMPOTENCY, CACHING & CRLF ═══════════════════════════

class TestIdempotencyAndCaching:
    def test_idempotency_and_incremental_update_marker_only(self, tmp_path):
        md_file = tmp_path / 'arch.md'
        header = '# Architecture\n\nIntro paragraph stays intact.\n\n'
        footer = '\n\n## Footer\n\nTrailing prose stays intact.\n'
        spec_v1 = json.dumps({
            'name': 'order-flow',
            'title': 'Order pipeline',
            **_SIMPLE_SPEC,
        }, indent=2)
        md_file.write_text(
            f'{header}```excalidraw\n{spec_v1}\n```{footer}',
            encoding='utf-8',
        )

        # 1st sync: renders & inserts <picture> block
        calls_1: list[dict] = []
        r1, _ = _make_fake_renderer(calls_1)
        s1 = VSM.sync_markdown_files([md_file], renderer=r1)
        assert s1.ok is True
        assert s1.total_blocks == 1
        assert s1.rendered == 1
        assert s1.updated == 1
        assert s1.skipped == 0
        assert s1.files_changed == 1
        assert len(calls_1) == 1
        # Confirm JSON "name" was stripped before passing to renderer/schema
        assert 'name' not in calls_1[0]['spec']

        after_first = md_file.read_bytes()
        text_first = after_first.decode('utf-8')
        assert '<!-- ve:begin name="order-flow" hash="' in text_first
        assert '<picture>' in text_first
        assert '<source media="(prefers-color-scheme: dark)" srcset="diagrams/order-flow-dark.png">' in text_first
        assert '<source media="(prefers-color-scheme: light)" srcset="diagrams/order-flow-light.png">' in text_first
        assert '<img alt="Order pipeline" src="diagrams/order-flow-light.png">' in text_first
        assert '<!-- ve:end -->' in text_first
        assert text_first.startswith(header)
        assert text_first.endswith(footer)

        m_hash1 = re.search(r'hash="([0-9a-f]{12})"', text_first)
        assert m_hash1 is not None
        hash1 = m_hash1.group(1)

        # 2nd sync: skips rendering completely, byte-identical Markdown
        calls_2: list[dict] = []
        r2, _ = _make_fake_renderer(calls_2)
        s2 = VSM.sync_markdown_files([md_file], renderer=r2)
        assert s2.ok is True
        assert s2.rendered == 0
        assert s2.updated == 0
        assert s2.skipped == 1
        assert s2.files_changed == 0
        assert calls_2 == []
        assert md_file.read_bytes() == after_first

        # Edit diagram body: hash changes, ONLY marker block is replaced
        edited_text = text_first.replace('"Client"', '"Browser"')
        md_file.write_text(edited_text, encoding='utf-8')
        calls_3: list[dict] = []
        r3, _ = _make_fake_renderer(calls_3)
        s3 = VSM.sync_markdown_files([md_file], renderer=r3)
        assert s3.ok is True
        assert s3.rendered == 1
        assert s3.updated == 1
        assert s3.skipped == 0
        assert len(calls_3) == 1

        text_third = md_file.read_text(encoding='utf-8')
        m_hash2 = re.search(r'hash="([0-9a-f]{12})"', text_third)
        assert m_hash2 is not None
        hash2 = m_hash2.group(1)
        assert hash2 != hash1
        # Surrounding header & footer preserved untouched, and no duplicate markers
        assert text_third.count('<!-- ve:begin') == 1
        assert text_third.count('<!-- ve:end -->') == 1
        assert text_third.startswith(header)
        assert text_third.endswith(footer)

    def test_missing_asset_triggers_rerender_and_force_rerenders(self, tmp_path):
        md_file = tmp_path / 'cache.md'
        md_file.write_text(
            f'```excalidraw name=box1\n{json.dumps(_SIMPLE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        r1, c1 = _make_fake_renderer()
        assert VSM.sync_markdown_files([md_file], renderer=r1).rendered == 1
        assert len(c1) == 1

        # Delete dark PNG -> triggers re-render even though hash matches!
        (tmp_path / 'diagrams' / 'box1-dark.png').unlink()
        r2, c2 = _make_fake_renderer()
        s2 = VSM.sync_markdown_files([md_file], renderer=r2)
        assert s2.ok is True
        assert s2.rendered == 1
        assert s2.skipped == 0
        assert (tmp_path / 'diagrams' / 'box1-dark.png').is_file()

        # force=True re-renders even when everything is up to date
        r3, c3 = _make_fake_renderer()
        s3 = VSM.sync_markdown_files([md_file], force=True, renderer=r3)
        assert s3.ok is True
        assert s3.rendered == 1
        assert s3.skipped == 0
        assert len(c3) == 1

    def test_preserves_crlf_line_endings(self, tmp_path):
        md_file = tmp_path / 'win.md'
        raw = (
            '# Windows Doc\r\n\r\n'
            f'```excalidraw name=win-flow\r\n{json.dumps(_SIMPLE_SPEC)}\r\n```\r\n\r\n'
            'After text.\r\n'
        )
        md_file.write_bytes(raw.encode('utf-8'))

        r1, _ = _make_fake_renderer()
        s1 = VSM.sync_markdown_files([md_file], renderer=r1)
        assert s1.ok is True
        out_bytes = md_file.read_bytes()
        assert b'\r\n' in out_bytes
        # Zero bare LF bytes anywhere in the file!
        assert out_bytes.replace(b'\r\n', b'').count(b'\n') == 0

        # Second sync is byte-identical
        r2, c2 = _make_fake_renderer()
        s2 = VSM.sync_markdown_files([md_file], renderer=r2)
        assert s2.skipped == 1 and s2.updated == 0 and c2 == []
        assert md_file.read_bytes() == out_bytes

    def test_collapse_details_option_and_idempotency(self, tmp_path):
        md_file = tmp_path / 'collapsed.md'
        md_file.write_text(
            '<!-- ve:sync name=coll style=clean collapse=true -->\n'
            f'```excalidraw\n{json.dumps(_SIMPLE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        r1, _ = _make_fake_renderer()
        s1 = VSM.sync_markdown_files([md_file], renderer=r1)
        assert s1.ok is True and s1.updated == 1
        first_bytes = md_file.read_bytes()
        first_text = first_bytes.decode('utf-8')
        assert first_text.count('<details>') == 1
        assert '<summary>Diagram spec</summary>' in first_text
        assert '</details>\n<!-- ve:begin name="coll"' in first_text

        # Second sync must NOT double-wrap <details> and must skip cleanly!
        r2, c2 = _make_fake_renderer()
        s2 = VSM.sync_markdown_files([md_file], renderer=r2)
        assert s2.ok is True and s2.skipped == 1 and s2.updated == 0 and c2 == []
        assert md_file.read_bytes() == first_bytes

        # Check mode confirms collapsed doc is in sync
        sc = VSM.sync_markdown_files([md_file], check=True)
        assert sc.ok is True and sc.out_of_sync == []

    def test_style_and_palette_defaults_invalidate_hash(self, tmp_path):
        md_file = tmp_path / 'styled.md'
        md_file.write_text(
            f'```excalidraw name=theme-test\n{json.dumps(_SIMPLE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        r1, c1 = _make_fake_renderer()
        VSM.sync_markdown_files([md_file], default_style='sketch', default_palette='default', renderer=r1)
        assert c1[0]['style'] == 'sketch' and c1[0]['palette'] == 'default'

        # Changing default_style / default_palette triggers re-render & updates hash
        r2, c2 = _make_fake_renderer()
        s2 = VSM.sync_markdown_files([md_file], default_style='clean', default_palette='ocean', renderer=r2)
        assert s2.ok is True and s2.rendered == 1 and s2.updated == 1
        assert c2[0]['style'] == 'clean' and c2[0]['palette'] == 'ocean'


# ═══════════════════════════ 4. CHECK, DRY-RUN & FORMATS ═══════════════════════════

class TestCheckDryRunAndFormats:
    def test_check_mode_detects_missing_stale_and_missing_asset_without_writing(self, tmp_path):
        md_file = tmp_path / 'ci.md'
        orig = f'# CI Doc\n\n```excalidraw name=pipe\n{json.dumps(_SIMPLE_SPEC)}\n```\n'
        md_file.write_text(orig, encoding='utf-8')

        # 1. Before syncing: check detects missing rendered block and makes NO writes
        s_before = VSM.sync_markdown_files([md_file], check=True)
        assert s_before.ok is False
        assert s_before.exit_code == 1
        assert len(s_before.out_of_sync) == 1
        assert 'pipe' in s_before.out_of_sync[0]
        assert md_file.read_text(encoding='utf-8') == orig
        assert not (tmp_path / 'diagrams').exists()

        # 2. Sync cleanly -> check passes with 0 drift
        r, _ = _make_fake_renderer()
        assert VSM.sync_markdown_files([md_file], renderer=r).ok is True
        s_clean = VSM.sync_markdown_files([md_file], check=True)
        assert s_clean.ok is True
        assert s_clean.exit_code == 0
        assert s_clean.out_of_sync == []
        assert s_clean.skipped == 1

        # 3. Edit block -> check detects hash drift without modifying file
        stale_text = md_file.read_text(encoding='utf-8').replace('HTTP', 'gRPC')
        md_file.write_text(stale_text, encoding='utf-8')
        s_drift = VSM.sync_markdown_files([md_file], check=True)
        assert s_drift.ok is False
        assert s_drift.exit_code == 1
        assert len(s_drift.out_of_sync) == 1
        assert 'hash mismatch' in s_drift.out_of_sync[0]
        assert md_file.read_text(encoding='utf-8') == stale_text

        # 4. Re-sync, then delete an asset -> check detects missing asset
        r2, _ = _make_fake_renderer()
        assert VSM.sync_markdown_files([md_file], renderer=r2).ok is True
        (tmp_path / 'diagrams' / 'pipe-light.png').unlink()
        s_miss = VSM.sync_markdown_files([md_file], check=True)
        assert s_miss.ok is False
        assert len(s_miss.out_of_sync) == 1
        assert 'missing asset' in s_miss.out_of_sync[0]

    def test_dry_run_reports_planned_changes_without_writing_files(self, tmp_path):
        md_file = tmp_path / 'plan.md'
        orig = f'```excalidraw name=planned-box\n{json.dumps(_SIMPLE_SPEC)}\n```\n'
        md_file.write_text(orig, encoding='utf-8')

        summary = VSM.sync_markdown_files([md_file], dry_run=True)
        assert summary.ok is True
        assert summary.dry_run is True
        assert summary.rendered == 0
        assert summary.updated == 1
        assert summary.files_changed == 1
        assert len(summary.planned) == 1
        assert 'planned-box' in summary.planned[0]
        # Neither Markdown nor assets directory touched on disk
        assert md_file.read_text(encoding='utf-8') == orig
        assert not (tmp_path / 'diagrams').exists()

    def test_format_svg_and_mixed_per_block_formats(self, tmp_path):
        md_file = tmp_path / 'formats.md'
        md_file.write_text(
            '<!-- ve:sync name=vec alt="Vector diagram" -->\n'
            f'```excalidraw\n{json.dumps(_SIMPLE_SPEC)}\n```\n\n'
            '<!-- ve:sync name=raster format=png alt="Raster diagram" -->\n'
            f'```excalidraw\n{json.dumps(_SIMPLE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        renderer, calls = _make_fake_renderer()
        summary = VSM.sync_markdown_files([md_file], format='svg', renderer=renderer)
        assert summary.ok is True
        assert summary.rendered == 2
        assert len(calls) == 2

        by_name = {c['name']: c for c in calls}
        assert by_name['vec']['svg_only'] is True
        assert by_name['vec']['standalone_svg'] is True
        assert by_name['raster']['svg_only'] is False

        out = md_file.read_text(encoding='utf-8')
        assert '<img alt="Vector diagram" src="diagrams/vec.svg">' in out
        assert '<source media="(prefers-color-scheme: dark)" srcset="diagrams/raster-dark.png">' in out
        assert '<img alt="Raster diagram" src="diagrams/raster-light.png">' in out
        assert (tmp_path / 'diagrams' / 'vec.svg').is_file()
        assert not (tmp_path / 'diagrams' / 'vec-light.png').exists()
        assert (tmp_path / 'diagrams' / 'raster-light.png').is_file()
        assert (tmp_path / 'diagrams' / 'raster-dark.png').is_file()

    def test_shared_absolute_assets_dir_computes_relative_posix_paths(self, tmp_path):
        shared_assets = tmp_path / 'shared_assets'
        sub = tmp_path / 'guides' / 'nested'
        sub.mkdir(parents=True)
        md_root = tmp_path / 'README.md'
        md_sub = sub / 'deep.md'
        md_root.write_text(f'```excalidraw name=top\n{json.dumps(_SIMPLE_SPEC)}\n```\n', encoding='utf-8')
        md_sub.write_text(f'```excalidraw name=deep\n{json.dumps(_SIMPLE_SPEC)}\n```\n', encoding='utf-8')

        renderer, _ = _make_fake_renderer()
        summary = VSM.sync_markdown_files([md_root, md_sub], assets_dir=shared_assets, renderer=renderer)
        assert summary.ok is True
        assert summary.rendered == 2
        assert 'src="shared_assets/top-light.png"' in md_root.read_text(encoding='utf-8')
        assert 'src="../../shared_assets/deep-light.png"' in md_sub.read_text(encoding='utf-8')

    def test_invalid_json_and_missing_file_report_errors_cleanly(self, tmp_path):
        bad_md = tmp_path / 'bad.md'
        orig = '```excalidraw name=broken\n{ not valid json\n```\n'
        bad_md.write_text(orig, encoding='utf-8')
        missing_md = tmp_path / 'does_not_exist.md'

        renderer, calls = _make_fake_renderer()
        summary = VSM.sync_markdown_files([bad_md, missing_md], renderer=renderer)
        assert summary.ok is False
        assert summary.exit_code == 1
        assert len(summary.errors) == 2
        assert calls == []
        # Broken Markdown file was NOT corrupted
        assert bad_md.read_text(encoding='utf-8') == orig
        # Report & JSON serialization work cleanly
        report = VSM.format_sync_summary(summary)
        assert 'bad.md' in report and 'does_not_exist.md' in report
        data = summary.to_dict()
        assert data['ok'] is False and len(data['files']) == 2

    def test_unclosed_marker_and_unclosed_fence_do_not_corrupt_markdown(self, tmp_path):
        unclosed_marker_md = tmp_path / 'unclosed_marker.md'
        orig_marker = (
            f'```excalidraw name=m1\n{json.dumps(_SIMPLE_SPEC)}\n```\n'
            '<!-- ve:begin name="m1" hash="aaaaaaaaaaaa" -->\n'
            '<p>dangling without ve:end</p>\n'
            'Important paragraph below must never be eaten.\n'
        )
        unclosed_marker_md.write_text(orig_marker, encoding='utf-8')
        renderer, calls = _make_fake_renderer()
        s_err = VSM.sync_markdown_files([unclosed_marker_md], renderer=renderer)
        assert s_err.ok is False
        assert any('unclosed' in e.lower() for e in s_err.errors)
        assert calls == []
        assert unclosed_marker_md.read_text(encoding='utf-8') == orig_marker

        # Unclosed fence at EOF is ignored cleanly
        unclosed_fence = '```excalidraw name=eof\n{"elements": []}\n'
        assert VSM.parse_markdown_blocks(unclosed_fence) == []

    def test_switching_format_png_to_svg_and_collapse_source_param(self, tmp_path):
        md_file = tmp_path / 'switch.md'
        md_file.write_text(
            f'```excalidraw name=swap\n{json.dumps(_SIMPLE_SPEC)}\n```\n',
            encoding='utf-8',
        )
        r1, _ = _make_fake_renderer()
        s1 = VSM.sync_markdown_files([md_file], format='png', collapse_source=True, renderer=r1)
        assert s1.ok is True
        txt1 = md_file.read_text(encoding='utf-8')
        assert '<details>' in txt1 and '<picture>' in txt1

        # Switching format from png -> svg replaces ONLY the marker block and keeps <details> once
        r2, c2 = _make_fake_renderer()
        s2 = VSM.sync_markdown_files([md_file], format='svg', collapse_source=True, renderer=r2)
        assert s2.ok is True and s2.rendered == 1 and s2.updated == 1 and len(c2) == 1
        txt2 = md_file.read_text(encoding='utf-8')
        assert txt2.count('<details>') == 1
        assert '<picture>' not in txt2
        assert '<img alt="swap" src="diagrams/swap.svg">' in txt2


# ═══════════════════════════ 5. REAL CHROMIUM E2E ═══════════════════════════

def _assert_valid_png(path: pathlib.Path) -> tuple[int, int]:
    assert path.is_file(), f'expected PNG not found: {path}'
    raw = path.read_bytes()
    assert len(raw) > 200, f'PNG unexpectedly small ({len(raw)} bytes): {path}'
    assert raw[:8] == b'\x89PNG\r\n\x1a\n', f'invalid PNG header: {path}'
    assert raw[12:16] == b'IHDR'
    w, h = struct.unpack('>II', raw[16:24])
    assert w > 0 and h > 0
    return w, h


@pytest.mark.slow
def test_e2e_chromium_sync_excalidraw_and_mermaid(tmp_path):
    """Real Playwright Chromium E2E: sync one excalidraw JSON block + one mermaid block in one batch."""
    md_file = tmp_path / 'architecture.md'
    excalidraw_spec = {
        'layout': 'dag-lr',
        'elements': [
            {'t': 'node', 'preset': 'browser', 'id': 'web', 'text': 'Web App'},
            {'t': 'node', 'preset': 'fastapi', 'id': 'api', 'text': 'Orders API'},
            {'t': 'node', 'preset': 'postgres', 'id': 'db', 'text': 'Orders DB'},
            {'t': 'arrow', 'from': 'web', 'to': 'api', 'text': 'POST'},
            {'t': 'arrow', 'from': 'api', 'to': 'db', 'text': 'INSERT'},
        ],
    }
    md_content = (
        '# System Architecture\n\n'
        '<!-- ve:sync name=order-flow style=clean palette=ocean alt="Order pipeline" -->\n'
        f'```excalidraw\n{json.dumps(excalidraw_spec, indent=2)}\n```\n\n'
        '## Async Worker Flow\n\n'
        '<!-- ve:sync name=worker-flow alt="Worker pipeline" -->\n'
        '```mermaid\n'
        'flowchart LR\n'
        '  API[Orders API] -->|publish| Q[(Redis Queue)]\n'
        '  Q --> W[Worker] --> PG[(Postgres DB)]\n'
        '```\n'
    )
    md_file.write_text(md_content, encoding='utf-8')

    # Real Chromium render (renderer=None opens a single Playwright session for both blocks)
    summary = VSM.sync_markdown_files([md_file])
    assert summary.ok is True, f'sync failed: {summary.errors}'
    assert summary.total_blocks == 2
    assert summary.rendered == 2
    assert summary.updated == 2
    assert summary.skipped == 0
    assert summary.files_changed == 1

    diagrams_dir = tmp_path / 'diagrams'
    for name in ('order-flow', 'worker-flow'):
        lw, lh = _assert_valid_png(diagrams_dir / f'{name}-light.png')
        dw, dh = _assert_valid_png(diagrams_dir / f'{name}-dark.png')
        assert (lw, lh) == (dw, dh)
        assert (diagrams_dir / f'{name}.svg').is_file()
        assert (diagrams_dir / f'{name}.excalidraw').is_file()

    synced_bytes = md_file.read_bytes()
    synced_text = synced_bytes.decode('utf-8')
    assert '<!-- ve:begin name="order-flow"' in synced_text
    assert 'srcset="diagrams/order-flow-dark.png"' in synced_text
    assert 'src="diagrams/order-flow-light.png"' in synced_text
    assert '<!-- ve:begin name="worker-flow"' in synced_text
    assert 'srcset="diagrams/worker-flow-dark.png"' in synced_text
    assert 'src="diagrams/worker-flow-light.png"' in synced_text

    # Second run skips Chromium completely & leaves Markdown byte-identical
    summary2 = VSM.sync_markdown_files([md_file])
    assert summary2.ok is True
    assert summary2.rendered == 0
    assert summary2.updated == 0
    assert summary2.skipped == 2
    assert summary2.files_changed == 0
    assert md_file.read_bytes() == synced_bytes

    # CI check mode confirms zero drift
    summary_check = VSM.sync_markdown_files([md_file], check=True)
    assert summary_check.ok is True
    assert summary_check.out_of_sync == []
