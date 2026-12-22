"""Fast unit tests for `engine/excalidraw.py`, `engine/icons.py`, and bundled icon/logo assets.

Covers:
  - `engine/excalidraw.py`: `VE_BUNDLE`/`BUNDLE`, `VE_PAGE`/`PAGE`, `_bundle_stale()`,
    `_ensure_bundle(prefer_slim=...)`, `_fix_mask_luminance()` (including 3rd+ fills),
    `_diagram_kind()`, `_icon_label()`, `FILL_PAL`, `serve()`, and `render([])` error/edge paths.
  - `engine/icons.py`: `parse()`, `malformed()`, `_pack()`, `data_url()`, `closest()`,
    `suggest()`, and `mermaid_node_ids()`.
  - Bundled offline icon & brand logo pipeline (`assets/icons.json` = 188 icons,
    `assets/tech-logos.json` = 294 brand logos + 125 aliases), normalization, 3-tier
    `_giai_icon()` resolution, SVG/vector geometry helpers, and unknown-icon fallback.
"""
from __future__ import annotations

import base64
import json
import os
import pathlib
import subprocess
import urllib.request

import pytest

import excalidraw as E
import icons as I
import theme as T
import ve
import ve_components as VC
import ve_core


# ═══════════════════════════ engine/excalidraw.py ═══════════════════════════
class TestEngineExcalidraw:
    def test_bundle_paths_and_html_pages(self):
        assert E.BUNDLE.name == 'exca.bundle.js'
        assert E.VE_BUNDLE.name == 've.bundle.js'
        assert E.BUNDLE.parent.name == '.cache'
        assert E.VE_BUNDLE.parent.name == '.cache'

        # Both pages define EXCALIDRAW_ASSET_PATH synchronously before loading the ESM bundle
        for page_html, bundle_name in ((E.PAGE, 'exca.bundle.js'), (E.VE_PAGE, 've.bundle.js')):
            assert f'src="/.cache/{bundle_name}"' in page_html
            assert 'window.EXCALIDRAW_ASSET_PATH' in page_html
            assert page_html.index('EXCALIDRAW_ASSET_PATH') < page_html.index(bundle_name)
            assert '/assets/fonts/fonts.css' in page_html

    def test_bundle_stale_checks_existence_and_mtimes(self, tmp_path, monkeypatch):
        monkeypatch.setattr(E, 'ROOT', tmp_path)
        (tmp_path / 'scripts').mkdir()
        mjs = tmp_path / 'scripts' / 'excalidraw-bundle.mjs'
        pkg = tmp_path / 'package.json'
        mjs.write_text('// bundler', encoding='utf-8')
        pkg.write_text('{}', encoding='utf-8')
        os.utime(mjs, (1_700_000_100, 1_700_000_100))
        os.utime(pkg, (1_700_000_100, 1_700_000_100))

        target = tmp_path / '.cache' / 've.bundle.js'
        # Missing bundle -> stale
        assert E._bundle_stale(target) is True

        target.parent.mkdir()
        target.write_text('// built', encoding='utf-8')
        # Older than mjs/package.json -> stale
        os.utime(target, (1_700_000_050, 1_700_000_050))
        assert E._bundle_stale(target) is True

        # Newer than both -> fresh
        os.utime(target, (1_700_000_200, 1_700_000_200))
        assert E._bundle_stale(target) is False

        # Touching package.json invalidates freshness
        os.utime(pkg, (1_700_000_300, 1_700_000_300))
        assert E._bundle_stale(target) is True

    def test_ensure_bundle_prefer_slim_fresh_prebuilt_and_rebuild(self, tmp_path, monkeypatch):
        monkeypatch.setattr(E, 'ROOT', tmp_path)
        (tmp_path / 'scripts').mkdir()
        (tmp_path / '.cache').mkdir()
        mjs = tmp_path / 'scripts' / 'excalidraw-bundle.mjs'
        pkg = tmp_path / 'package.json'
        mjs.write_text('// bundler', encoding='utf-8')
        pkg.write_text('{}', encoding='utf-8')
        os.utime(mjs, (1_700_000_100, 1_700_000_100))
        os.utime(pkg, (1_700_000_100, 1_700_000_100))

        full_b = tmp_path / '.cache' / 'exca.bundle.js'
        slim_b = tmp_path / '.cache' / 've.bundle.js'
        monkeypatch.setattr(E, 'BUNDLE', full_b)
        monkeypatch.setattr(E, 'VE_BUNDLE', slim_b)

        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            slim_b.write_text('// slim', encoding='utf-8')
            full_b.write_text('// full', encoding='utf-8')
            os.utime(slim_b, (1_700_000_500, 1_700_000_500))
            os.utime(full_b, (1_700_000_500, 1_700_000_500))
            return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')

        monkeypatch.setattr(E.subprocess, 'run', fake_run)

        # 1. Prebuilt full bundle without node_modules: prefer_slim=True falls back without invoking node
        full_b.write_text('// prebuilt full', encoding='utf-8')
        os.utime(full_b, (1_700_000_050, 1_700_000_050))
        E._ensure_bundle(prefer_slim=True)
        assert calls == []

        # 2. Prebuilt full bundle without node_modules: prefer_slim=False keeps existing bundle
        E._ensure_bundle(prefer_slim=False)
        assert calls == []

        # 3. With node_modules present and stale/missing slim bundle: triggers node rebuild
        (tmp_path / 'node_modules').mkdir()
        E._ensure_bundle(prefer_slim=True)
        assert len(calls) == 1
        assert calls[0][0] == 'node'
        assert calls[0][1].endswith('excalidraw-bundle.mjs')
        assert slim_b.exists()

        # 4. Now fresh -> second call skips subprocess
        E._ensure_bundle(prefer_slim=True)
        E._ensure_bundle(prefer_slim=False)
        assert len(calls) == 1

    def test_ensure_bundle_error_handling(self, tmp_path, monkeypatch):
        monkeypatch.setattr(E, 'ROOT', tmp_path)
        (tmp_path / 'scripts').mkdir()
        (tmp_path / '.cache').mkdir()
        (tmp_path / 'node_modules').mkdir()
        full_b = tmp_path / '.cache' / 'exca.bundle.js'
        slim_b = tmp_path / '.cache' / 've.bundle.js'
        monkeypatch.setattr(E, 'BUNDLE', full_b)
        monkeypatch.setattr(E, 'VE_BUNDLE', slim_b)

        # Non-zero exit code raises SystemExit with stderr message
        monkeypatch.setattr(
            E.subprocess,
            'run',
            lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout='', stderr='esbuild syntax boom'),
        )
        with pytest.raises(SystemExit, match='esbuild syntax boom'):
            E._ensure_bundle(prefer_slim=True)

        # Zero exit code but missing output target still raises SystemExit
        monkeypatch.setattr(
            E.subprocess,
            'run',
            lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout='', stderr=''),
        )
        with pytest.raises(SystemExit, match='không dựng được bundle Excalidraw'):
            E._ensure_bundle(prefer_slim=False)

    def test_fix_mask_luminance_preserves_third_and_extra_fills(self):
        svg = (
            '<svg>'
            '<rect fill="var(--card)"/>'
            '<mask id="m1">'
            '<rect x="0" y="0" width="100" height="50" fill="var(--card)"/>'
            '<rect x="10" y="10" width="30" height="20" fill="var(--ink)"/>'
            '<rect x="40" y="10" width="20" height="20" fill="#123456"/>'
            '<path d="M0 0" fill="url(#keep-grad)"/>'
            '</mask>'
            '<mask id="m2">'
            '<rect fill="white"/>'
            '<rect fill="black"/>'
            '<circle fill="none"/>'
            '</mask>'
            '</svg>'
        )
        out = E._fix_mask_luminance(svg)

        # Outside <mask> untouched
        assert out.startswith('<svg><rect fill="var(--card)"/>')
        # Never corrupts XML with nested fill="fill=..."
        assert 'fill="fill=' not in out
        # Mask 1: 1st -> --pre-fg, 2nd -> --pre-bg, 3rd & 4th preserved verbatim
        assert '<mask id="m1">' in out
        m1 = out.split('<mask id="m1">')[1].split('</mask>')[0]
        assert 'fill="var(--pre-fg)"' in m1
        assert 'fill="var(--pre-bg)"' in m1
        assert 'fill="#123456"' in m1
        assert 'fill="url(#keep-grad)"' in m1
        # Mask 2: index resets per mask block; 3rd fill preserved
        m2 = out.split('<mask id="m2">')[1].split('</mask>')[0]
        assert m2 == '<rect fill="var(--pre-fg)"/><rect fill="var(--pre-bg)"/><circle fill="none"/>'

    def test_diagram_kind_icon_label_fill_pal_render_empty_and_serve(self, tmp_path):
        assert E._diagram_kind('%% comment\n\n  flowchart LR\n  A-->B') == 'flowchart'
        assert E._diagram_kind('sequenceDiagram\n  A->>B: hi') == 'sequenceDiagram'
        assert E._diagram_kind('  %% only comment\n   ') == ''
        assert E._diagram_kind(None) == ''

        assert E._icon_label('logos:redis') == 'Redis'
        assert E._icon_label('logos:nodejs-icon') == 'Nodejs Icon'
        assert E._icon_label('postgres_db') == 'Postgres Db'
        assert E._icon_label('') == ''

        assert E.FILL_PAL['perf'] == E.FILL_PAL['warn']
        assert E.FILL_PAL['default'] == T.LIGHT['fill-soft']
        for k, v in T.FILL_LIGHT.items():
            assert E.FILL_PAL[k.removeprefix('fill-')] == v

        # Empty render list returns 4-tuple immediately without browser or bundle
        assert E.render([]) == ({}, [], {}, [])

        # serve() serves local files over ephemeral loopback port
        (tmp_path / 'hello.txt').write_text('excalidraw-ok', encoding='utf-8')
        with E.serve(tmp_path) as base_url:
            with urllib.request.urlopen(f'{base_url}/hello.txt', timeout=3) as resp:
                assert resp.read().decode('utf-8') == 'excalidraw-ok'


# ═══════════════════════════ engine/icons.py ═══════════════════════════
class TestEngineIcons:
    def test_parse_and_malformed(self):
        spec = 'A:logos:redis, B:logos:postgresql,  C : logos:kafka '
        assert I.parse(spec) == {
            'A': 'logos:redis',
            'B': 'logos:postgresql',
            'C': 'logos:kafka',
        }
        assert I.malformed(spec) == []
        assert I.parse('') == {}
        assert I.parse(None) == {}

        messy = 'A:logos:redis, nocolon, :missing_node, empty_icon:,  , B:logos:nginx'
        assert I.parse(messy) == {'A': 'logos:redis', 'B': 'logos:nginx'}
        assert I.malformed(messy) == ['nocolon', ':missing_node', 'empty_icon:']

    def test_pack_data_url_closest_and_suggest(self, tmp_path, monkeypatch):
        pack_file = tmp_path / 'icons.json'
        pack_file.write_text(
            json.dumps({
                'width': 32,
                'height': 32,
                'icons': {
                    'redis': {'body': '<path d="M0 0h10v10z"/>'},
                    'docker-icon': {'width': 48, 'height': 36, 'body': '<rect width="48" height="36"/>'},
                    'postgresql': {'body': '<circle cx="16" cy="16" r="12"/>'},
                },
            }),
            encoding='utf-8',
        )
        monkeypatch.setattr(I, 'PACKS', {'logos': pack_file, 'missing': tmp_path / 'nope.json'})
        I._pack.cache_clear()
        try:
            # Default pack width/height
            url = I.data_url('logos:redis')
            assert url and url.startswith('data:image/svg+xml;base64,')
            decoded = base64.b64decode(url.split(',', 1)[1]).decode('utf-8')
            assert 'viewBox="0 0 32 32"' in decoded
            assert '<path d="M0 0h10v10z"/>' in decoded

            # Per-icon width/height override
            url_d = I.data_url('logos:docker-icon')
            decoded_d = base64.b64decode(url_d.split(',', 1)[1]).decode('utf-8')
            assert 'viewBox="0 0 48 36"' in decoded_d

            # Unknown icon / unknown pack / missing pack / empty -> None
            assert I.data_url('logos:does-not-exist') is None
            assert I.data_url('other:redis') is None
            assert I.data_url('missing:redis') is None
            assert I.data_url('') is None
            assert I.data_url(None) is None

            # Closest & suggest fuzzy lookup
            assert I.closest('postgrs', ['redis', 'postgresql', 'docker-icon']) == ['postgresql']
            assert I.closest('', ['redis']) == []
            assert 'docker-icon' in I.suggest('logos:docker')
            assert I.suggest('unknown:docker') == []
            assert I.suggest('logos:') == []
        finally:
            I._pack.cache_clear()

    def test_mermaid_node_ids_extracts_nodes_and_ignores_quoted_strings(self):
        flow = '''
        flowchart LR
            Client[Web App] -->|POST /orders| GW("API /user/:id --> FAKE")
            GW -.->|async| Queue[(Kafka)]
            Queue ==> Worker{Consumer}
        '''
        ids = I.mermaid_node_ids(flow)
        assert {'Client', 'GW', 'Queue', 'Worker'} <= ids
        assert 'FAKE' not in ids

        seq = '''
        sequenceDiagram
            actor User as Customer
            participant API as Order API
            User->>API: "GET /x --> Ghost"
        '''
        seq_ids = I.mermaid_node_ids(seq)
        assert {'User', 'API'} <= seq_ids
        assert 'Ghost' not in seq_ids
        assert I.mermaid_node_ids('') == set()


# ═══════════════════════ Bundled 188 Icons & 194 Brand Logos ═══════════════════════
class TestBundledIconsAndLogos:
    def test_exact_bundled_icon_and_brand_logo_counts_and_alias_integrity(self):
        base_icons = ve_core._load_base_icons()
        assert len(base_icons) == 188, f'Expected 188 bundled vector icons, got {len(base_icons)}'
        for key, entry in base_icons.items():
            assert isinstance(entry.get('elements'), list) and entry['elements'], f'Empty icon: {key}'

        logos_db = VC._nap_logos()
        brand_icons = logos_db.get('icons', {})
        aliases = logos_db.get('aliases', {})
        assert len(brand_icons) == 294, f'Expected 294 bundled brand SVG logos, got {len(brand_icons)}'
        assert len(aliases) >= 70, f'Expected brand logo aliases, got {len(aliases)}'
        for alias, target in aliases.items():
            assert target in brand_icons, f'Alias {alias!r} points to missing logo {target!r}'
        for key, item in brand_icons.items():
            assert item['w'] > 0 and item['h'] > 0 and item['body'], f'Malformed brand logo: {key}'

    def test_logo_normalization_and_3tier_resolution(self):
        assert VC._canon_logo_key('  PostgreSQL  ') == 'postgres'
        assert VC._canon_logo_key('K8S') == 'kubernetes'
        assert VC._canon_logo_key('') == ''

        nap_vec = ve_core._nap_icon
        # Tier 1: brand SVG logo
        res_brand = VC._giai_icon('PostgreSQL', style='brand', nap_vector=nap_vec)
        assert res_brand is not None and res_brand['mode'] == 'brand'
        assert res_brand['key'] == 'postgres'
        assert res_brand['dataURL'].startswith('data:image/svg+xml;base64,')

        # Tier 3: forced vector mode falls back to bundled vector icon via VECTOR_FALLBACK
        res_vec = VC._giai_icon('postgres', style='vector', nap_vector=nap_vec)
        assert res_vec is not None and res_vec['mode'] == 'vector'
        assert res_vec['key'] == 'db-postgres'
        assert len(res_vec['elements']) > 0

        # Style 'none' disables icon resolution
        assert VC._giai_icon('postgres', style='none', nap_vector=nap_vec) is None

        # Unknown icon returns None in _giai_icon and raises helpful Loi in _badge_icon
        assert VC._giai_icon('nonexistent_xyz_icon_999', style='brand', nap_vector=nap_vec) is None
        with pytest.raises(ve.Loi, match='postgres'):
            VC._badge_icon(
                'db1', 'postgrs', 50, 50, 28, 'l4', 'brand',
                ve.mau, ve.nen, nap_vec, None, ve.chet,
            )

    def test_svg_data_url_and_vector_geometry_helpers(self):
        url = VC._svg_data_url(24, 18, '<circle cx="12" cy="9" r="8"/>')
        assert url.startswith('data:image/svg+xml;base64,')
        svg_xml = base64.b64decode(url.split(',', 1)[1]).decode('utf-8')
        assert 'viewBox="0 0 24 18"' in svg_xml
        assert 'preserveAspectRatio="xMidYMid meet"' in svg_xml
        assert '<circle cx="12" cy="9" r="8"/>' in svg_xml

        # Vector scaling: drops transparent hitbox, preserves aspect ratio, maps light cutouts & solid marks
        sample_els = [
            # Invisible hitbox -> dropped
            {'type': 'rectangle', 'x': 0, 'y': 0, 'width': 100, 'height': 100,
             'strokeColor': 'transparent', 'backgroundColor': 'transparent'},
            # Main solid dark mark
            {'type': 'rectangle', 'x': 10, 'y': 20, 'width': 40, 'height': 20,
             'strokeColor': '#111111', 'backgroundColor': '#111111', 'strokeWidth': 2},
            # White interior cutout
            {'type': 'ellipse', 'x': 20, 'y': 24, 'width': 12, 'height': 12,
             'strokeColor': '#ffffff', 'backgroundColor': '#ffffff', 'strokeWidth': 1},
            # Polyline with points
            {'type': 'line', 'x': 10, 'y': 20, 'width': 40, 'height': 20,
             'points': [[0, 0], [40, 20]], 'strokeColor': '#222222', 'backgroundColor': 'transparent'},
        ]
        raw, w, h = VC._scale_vector_icon(sample_els, 100, 50, 40, 40, 'l4', 'l4', ve.mau, ve.nen)
        assert len(raw) == 3  # hitbox dropped
        assert w == pytest.approx(40.0) and h == pytest.approx(20.0)
        # Centered vertically inside 40x40 target box -> y starts at 50 + (40-20)/2 = 60
        assert raw[0]['x'] == pytest.approx(100.0) and raw[0]['y'] == pytest.approx(60.0)
        assert raw[0]['strokeColor'] == ve.mau('l4')
        assert raw[0]['backgroundColor'] == ve.nen('l4')
        # White cutout maps to paper
        assert raw[1]['backgroundColor'] == ve.mau('paper')
        assert raw[1]['strokeColor'] == ve.mau('paper')
        # Dimmed mode lowers opacity to 50 and switches to muted/soft
        raw_dim, _, _ = VC._scale_vector_icon(sample_els, 0, 0, 20, 20, 'l4', 'l4', ve.mau, ve.nen, dimmed=True)
        assert all(o['opacity'] == 50 for o in raw_dim)
        assert raw_dim[0]['strokeColor'] == ve.mau('muted')
        # Empty / invisible-only elements -> ([], 0, 0)
        assert VC._scale_vector_icon([sample_els[0]], 0, 0, 20, 20, 'ink', 'soft', ve.mau, ve.nen) == ([], 0, 0)
