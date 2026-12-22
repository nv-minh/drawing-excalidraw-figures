"""Phase P6 Wave 3 integration tests: CLI (--scan, --steps-pptx, --audit-visual, --visual-diff, zero-node --check) & 8-tool MCP server."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
for _d in (str(ROOT), str(SCRIPTS), str(ROOT / 'engine')):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import mcp_server  # noqa: E402
import ve  # noqa: E402
import ve_daemon  # noqa: E402
import ve_render  # noqa: E402
import ve_story  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402


def _run_ve(args: list[str], *, cwd: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / 've.py'), *args],
        cwd=str(cwd) if cwd is not None else str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _make_sample_png(
    path: pathlib.Path,
    *,
    width: int = 240,
    height: int = 160,
    bg: tuple[int, int, int] = (237, 240, 244),
    fg: tuple[int, int, int] = (17, 26, 43),
    clip_top: bool = False,
    extra_bar: bool = False,
) -> pathlib.Path:
    """Create a synthetic pure-Python PNG with crisp high-contrast content (or optional edge clipping)."""
    buf = bytearray(width * height * 4)
    br, bg_c, bb = bg
    fr, fg_c, fb = fg
    for i in range(0, len(buf), 4):
        buf[i] = br
        buf[i + 1] = bg_c
        buf[i + 2] = bb
        buf[i + 3] = 255

    def _fill_rect(x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int]) -> None:
        r, g, b = rgb
        for y in range(max(0, y0), min(height, y1)):
            row = y * width * 4
            for x in range(max(0, x0), min(width, x1)):
                idx = row + x * 4
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b
                buf[idx + 3] = 255

    # Centered rectangular card border + crisp inner horizontal stroke bars (high WCAG contrast)
    _fill_rect(40, 32, 200, 35, (fr, fg_c, fb))
    _fill_rect(40, 125, 200, 128, (fr, fg_c, fb))
    _fill_rect(40, 32, 43, 128, (fr, fg_c, fb))
    _fill_rect(197, 32, 200, 128, (fr, fg_c, fb))
    for yy in (56, 76, 96):
        _fill_rect(64, yy, 176, yy + 4, (fr, fg_c, fb))

    if clip_top:
        # Foreground content touching top edge (y=0..3) triggers edge clipping detection
        _fill_rect(30, 0, 210, 8, (fr, fg_c, fb))

    if extra_bar:
        # Visible modification patch for visual regression diff tests
        _fill_rect(70, 108, 170, 120, (220, 38, 38))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(VVQA.encode_png(width, height, buf))
    return path


def _make_sample_repo(tmp_path: pathlib.Path) -> pathlib.Path:
    """Create a realistic miniature repository with Python modules, SQL DDL, Compose, and GHA."""
    repo = tmp_path / 'sample_service'
    (repo / 'app').mkdir(parents=True)
    (repo / '.github' / 'workflows').mkdir(parents=True)

    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "sample-service"\nversion = "1.0.0"\n'
        'dependencies = ["fastapi", "psycopg", "redis"]\n',
        encoding='utf-8',
    )
    (repo / 'app' / '__init__.py').write_text('', encoding='utf-8')
    (repo / 'app' / 'db.py').write_text('def fetch_order():\n    return {}\n', encoding='utf-8')
    (repo / 'app' / 'cache.py').write_text('def get_cached():\n    return None\n', encoding='utf-8')
    (repo / 'app' / 'main.py').write_text(
        'from app import db, cache\n\ndef handle():\n    return cache.get_cached() or db.fetch_order()\n',
        encoding='utf-8',
    )
    (repo / 'schema.sql').write_text(
        'CREATE TABLE users (id INT PRIMARY KEY, email TEXT NOT NULL);\n'
        'CREATE TABLE orders (id INT PRIMARY KEY, user_id INT REFERENCES users(id));\n',
        encoding='utf-8',
    )
    (repo / 'docker-compose.yml').write_text(
        'services:\n'
        '  api:\n    image: python:3.12\n    depends_on: [postgres, redis]\n'
        '  postgres:\n    image: postgres:16\n'
        '  redis:\n    image: redis:7\n',
        encoding='utf-8',
    )
    (repo / '.github' / 'workflows' / 'ci.yml').write_text(
        'name: CI\non: [push]\njobs:\n'
        '  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n'
        '  deploy:\n    needs: test\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo deploy\n',
        encoding='utf-8',
    )
    return repo


# ═══════════════════════════ 1. CLI --scan INTEGRATION ═══════════════════════════
class TestCliScanIntegration:
    def test_cli_scan_dry_run_and_write_pack(self, tmp_path):
        repo = _make_sample_repo(tmp_path)
        out_dir = tmp_path / 'arch_pack'

        # 1. --scan <repo> --dry-run --json prints inventory + specs without writing files
        r_dry = _run_ve(['--scan', str(repo), '--dry-run', '--json'])
        assert r_dry.returncode == 0, r_dry.stderr
        dry_data = json.loads(r_dry.stdout)
        assert dry_data['ok'] is True
        assert dry_data['dryRun'] is True
        assert dry_data['inventory']['repoName'] == 'sample-service'
        assert {'overview', 'module-deps', 'erd', 'ci-cd', 'infra'} <= set(dry_data['diagramSlugs'])
        assert 'overview' in dry_data['diagrams']
        assert not out_dir.exists()

        # 2. --scan <repo> --scan-diagrams overview,erd --scan-max-modules 8 -o <out_dir> --json
        r_write = _run_ve([
            '--scan', str(repo),
            '--scan-diagrams', 'overview,erd',
            '--scan-max-modules', '8',
            '-o', str(out_dir),
            '--json',
        ])
        assert r_write.returncode == 0, r_write.stderr
        write_data = json.loads(r_write.stdout)
        assert write_data['ok'] is True
        assert write_data['dryRun'] is False
        assert set(write_data['diagramSlugs']) == {'overview', 'erd'}
        assert (out_dir / 'overview.json').is_file()
        assert (out_dir / 'erd.json').is_file()
        assert not (out_dir / 'ci-cd.json').exists()
        index_md = out_dir / 'ARCHITECTURE.md'
        assert index_md.is_file()
        md_text = index_md.read_text(encoding='utf-8')
        assert '<picture>' in md_text and 'overview-light.png' in md_text and 'erd-dark.png' in md_text
        assert write_data['pack']['index'] == str(index_md.resolve())

        # 3. Text output mode
        out_dir2 = tmp_path / 'arch_text'
        r_txt = _run_ve(['--scan', str(repo), '-o', str(out_dir2)])
        assert r_txt.returncode == 0, r_txt.stderr
        assert '✓ scan sample-service' in r_txt.stdout
        assert str(out_dir2.resolve()) in r_txt.stdout

    def test_cli_scan_invalid_options_fail_cleanly(self, tmp_path):
        repo = _make_sample_repo(tmp_path)

        r_bad_slug = _run_ve(['--scan', str(repo), '--scan-diagrams', 'bogus'])
        assert r_bad_slug.returncode == 1
        assert 'Unknown diagram slug' in r_bad_slug.stderr

        r_bad_max = _run_ve(['--scan', str(repo), '--scan-max-modules', '1'])
        assert r_bad_max.returncode == 1
        assert '--scan-max-modules' in r_bad_max.stderr

        r_no_out = _run_ve(['--scan', str(repo), '--scan-render'])
        assert r_no_out.returncode == 1
        assert '--scan-render requires --out' in r_no_out.stderr

        r_missing = _run_ve(['--scan', str(tmp_path / 'no_such_repo')])
        assert r_missing.returncode == 1
        assert 'does not exist' in r_missing.stderr


# ═══════════════════════════ 2. --steps-pptx INTEGRATION ═══════════════════════════
class TestStepsPptxIntegration:
    def _step_spec(self) -> dict:
        return {
            'title': 'Checkout Architecture',
            'elements': [
                {'t': 'box', 'id': 'client', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'Client', 'step': 1},
                {'t': 'box', 'id': 'api', 'x': 240, 'y': 40, 'w': 120, 'h': 56, 'text': 'API', 'step': 2},
                {'t': 'arrow', 'from': 'client', 'to': 'api', 'text': 'POST', 'step': 2},
            ],
        }

    def test_render_steps_pptx_integration_and_svg_only_guard(self, tmp_path, monkeypatch):
        spec = self._step_spec()

        def _fake_render_spec(sp, out_dir, *, name='figure', ctx=None, **_kw):
            out_p = pathlib.Path(out_dir)
            out_p.mkdir(parents=True, exist_ok=True)
            svg_p = out_p / f'{name}.svg'
            svg_p.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 160"/>', encoding='utf-8')
            outputs = {'svg': str(svg_p)}
            if not (ctx and ctx.svg_only):
                lp = _make_sample_png(out_p / f'{name}-light.png', bg=(237, 240, 244), fg=(17, 26, 43))
                dp = _make_sample_png(out_p / f'{name}-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
                outputs['lightPng'] = str(lp)
                outputs['darkPng'] = str(dp)
            return {
                'ok': True,
                'name': name,
                'width': 240.0,
                'height': 160.0,
                'elements': 2,
                'errors': [],
                'warnings': [],
                'svg': svg_p.read_text(encoding='utf-8'),
                'outputs': outputs,
            }

        monkeypatch.setattr(ve_render, 'render_spec', _fake_render_spec)

        # 1. render_steps(..., pptx=True) produces valid OOXML .pptx archive
        out_dir = tmp_path / 'deck_out'
        res = ve_story.render_steps(
            spec,
            out_dir,
            name='checkout',
            html_deck=True,
            pptx=True,
            pptx_theme='dark',
            pptx_aspect='4:3',
            _pages=('fake_exca', 'fake_prev', 'fake_ctx'),
        )
        assert res['ok'] is True
        pptx_path = pathlib.Path(res['pptx'])
        assert pptx_path == (out_dir / 'checkout-steps.pptx').resolve()
        assert pptx_path.is_file()
        assert res['outputs']['pptx'] == str(pptx_path)

        with zipfile.ZipFile(pptx_path, 'r') as zf:
            names = set(zf.namelist())
            for req in (
                '[Content_Types].xml',
                'ppt/presentation.xml',
                'ppt/slides/slide1.xml',
                'ppt/slides/slide2.xml',
                'ppt/media/image1.png',
                'ppt/media/image2.png',
                'ppt/notesSlides/notesSlide1.xml',
                'ppt/notesSlides/notesSlide2.xml',
            ):
                assert req in names, f'missing PPTX part: {req}'
            pres_xml = zf.read('ppt/presentation.xml').decode('utf-8')
            assert 'screen4x3' in pres_xml
            slide1_xml = zf.read('ppt/slides/slide1.xml').decode('utf-8')
            assert '0D1117' in slide1_xml  # dark theme slide background

        # 2. svg_only=True with pptx=True raises clean ValueError before rendering
        with pytest.raises(ValueError, match='svg_only'):
            ve_story.render_steps(
                spec, tmp_path / 'bad_svg_only', name='checkout',
                pptx=True, svg_only=True, _pages=('fake_exca', 'fake_prev', 'fake_ctx'),
            )

    def test_cli_steps_pptx_json_text_and_validation(self, tmp_path, monkeypatch, capsys):
        spec_p = tmp_path / 'checkout.json'
        spec_p.write_text(json.dumps(self._step_spec(), indent=2), encoding='utf-8')

        # 1. --steps --steps-pptx --dry-run --json validates options cleanly
        r_dry = _run_ve([
            str(spec_p), '--steps', '--steps-pptx',
            '--pptx-theme', 'dark', '--pptx-aspect', '4:3',
            '--dry-run', '--json',
        ])
        assert r_dry.returncode == 0, r_dry.stderr
        d_dry = json.loads(r_dry.stdout)
        assert d_dry['ok'] is True and d_dry['pptxTheme'] == 'dark' and d_dry['pptxAspect'] == '4:3'

        # 2. --steps --steps-pptx --svg-only fails cleanly with stderr message
        r_svg = _run_ve([str(spec_p), '--steps', '--steps-pptx', '--svg-only'])
        assert r_svg.returncode == 1
        assert '--steps-pptx' in r_svg.stderr

        # 3. Full CLI wiring (mocked ve_story.render_steps writes real PPTX via ve_pptx)
        out_dir = tmp_path / 'cli_deck'
        lp = _make_sample_png(tmp_path / 's1-light.png')
        dp = _make_sample_png(tmp_path / 's1-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
        seen_kwargs: list[dict] = []

        def _fake_render_steps(spec_dict, out, *, name='diagram', pptx=False, pptx_theme='light', pptx_aspect='16:9', **_kw):
            seen_kwargs.append({'pptx': pptx, 'pptx_theme': pptx_theme, 'pptx_aspect': pptx_aspect})
            out_p = pathlib.Path(out)
            out_p.mkdir(parents=True, exist_ok=True)
            result = {
                'ok': True,
                'name': name,
                'out_dir': str(out_p),
                'step_count': 2,
                'steps': [
                    {'step': 1, 'total': 2, 'title': 'Client', 'subtitle': 'Step 1', 'name': f'{name}-step-1', 'ok': True,
                     'errors': [], 'warnings': [], 'outputs': {'lightPng': str(lp), 'darkPng': str(dp)}},
                    {'step': 2, 'total': 2, 'title': 'API', 'subtitle': 'Step 2', 'name': f'{name}-step-2', 'ok': True,
                     'errors': [], 'warnings': [], 'outputs': {'lightPng': str(lp), 'darkPng': str(dp)}},
                ],
                'html_deck': str(out_p / f'{name}-steps.html'),
                'pptx': None,
                'outputs': {'steps': [{'lightPng': str(lp), 'darkPng': str(dp)}] * 2, 'html': str(out_p / f'{name}-steps.html')},
            }
            if pptx:
                import ve_pptx
                pp = ve_pptx.export_from_steps_result(
                    result, out_p / f'{name}-steps.pptx', theme=pptx_theme, aspect=pptx_aspect,
                    title=spec_dict.get('title', name),
                )
                result['pptx'] = str(pp)
                result['outputs']['pptx'] = str(pp)
            return result

        monkeypatch.setattr(ve_story, 'render_steps', _fake_render_steps)

        # Text output prints `→ PPTX: <path>`
        rc_txt = ve.main([
            str(spec_p), '--steps', '--steps-pptx',
            '--pptx-theme', 'dark', '--pptx-aspect', '4:3',
            '-o', str(out_dir),
        ])
        out_txt = capsys.readouterr().out
        assert rc_txt == 0
        expected_pptx = str((out_dir / 'checkout-steps.pptx').resolve())
        assert f'→ PPTX: {expected_pptx}' in out_txt
        assert pathlib.Path(expected_pptx).is_file()
        assert zipfile.is_zipfile(expected_pptx)
        assert seen_kwargs[-1] == {'pptx': True, 'pptx_theme': 'dark', 'pptx_aspect': '4:3'}

        # JSON output records `pptx`
        rc_json = ve.main([str(spec_p), '--steps', '--steps-pptx', '-o', str(out_dir), '--json'])
        out_json = json.loads(capsys.readouterr().out)
        assert rc_json == 0
        assert out_json['pptx'] == expected_pptx
        assert out_json['outputs']['pptx'] == expected_pptx


# ═══════════════════════════ 3. --audit-visual & --visual-diff CLI ═══════════════════════════
class TestVisualQaAndDiffCliIntegration:
    def test_cli_standalone_audit_visual_single_and_pair(self, tmp_path):
        clean_light = _make_sample_png(tmp_path / 'ok-light.png', bg=(237, 240, 244), fg=(17, 26, 43))
        clean_dark = _make_sample_png(tmp_path / 'ok-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
        clipped_light = _make_sample_png(tmp_path / 'clip-light.png', bg=(237, 240, 244), fg=(17, 26, 43), clip_top=True)

        # 1. Clean single PNG -> exit 0
        r_ok1 = _run_ve(['--audit-visual', str(clean_light), '--json'])
        assert r_ok1.returncode == 0, r_ok1.stderr
        d_ok1 = json.loads(r_ok1.stdout)
        assert d_ok1['ok'] is True and d_ok1['theme'] == 'light' and d_ok1['clipped_edges'] == []

        # 2. Clipped single PNG -> exit 1
        r_bad1 = _run_ve(['--audit-visual', str(clipped_light), '--json'])
        assert r_bad1.returncode == 1
        d_bad1 = json.loads(r_bad1.stdout)
        assert d_bad1['ok'] is False and 'top' in d_bad1['clipped_edges']

        # 3. Clean Light + Dark pair -> exit 0
        r_ok2 = _run_ve(['--audit-visual', str(clean_light), str(clean_dark), '--json'])
        assert r_ok2.returncode == 0, r_ok2.stderr
        d_ok2 = json.loads(r_ok2.stdout)
        assert d_ok2['ok'] is True and d_ok2['light']['theme'] == 'light' and d_ok2['dark']['theme'] == 'dark'

        # 4. Clipped pair -> exit 1 & text summary
        r_bad2 = _run_ve(['--audit-visual', str(clipped_light), str(clean_dark)])
        assert r_bad2.returncode == 1
        assert '✗ Visual QA Pair:' in r_bad2.stdout

    def test_cli_post_render_audit_visual_daemon_and_strict(self, tmp_path, monkeypatch, capsys):
        spec_p = tmp_path / 'demo.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'API'}]
        }), encoding='utf-8')
        good_l = _make_sample_png(tmp_path / 'good-light.png', bg=(237, 240, 244), fg=(17, 26, 43))
        good_d = _make_sample_png(tmp_path / 'good-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
        clip_l = _make_sample_png(tmp_path / 'clip-light.png', bg=(237, 240, 244), fg=(17, 26, 43), clip_top=True)

        active_pair = {'light': good_l, 'dark': good_d}

        def _fake_daemon(*_a, **_kw):
            return {
                'ok': True,
                'elements': 2,
                'width': 240.0,
                'height': 160.0,
                'scale': 1.0,
                'smallestText': 16,
                'render_ms': 12,
                'errors': [],
                'warnings': [],
                'outputs': {
                    'svg': str(tmp_path / 'demo.svg'),
                    'lightPng': str(active_pair['light']),
                    'darkPng': str(active_pair['dark']),
                },
            }

        monkeypatch.setattr(ve_daemon, 'render_via_daemon', _fake_daemon)

        # Clean pair in --daemon --audit-visual --json -> exit 0 + visualAudit attached
        rc_ok = ve.main([str(spec_p), '--daemon', '--audit-visual', '--strict', '--json'])
        data_ok = json.loads(capsys.readouterr().out)
        assert rc_ok == 0
        assert data_ok[0]['ok'] is True
        assert data_ok[0]['visualAudit']['ok'] is True

        # Clipped light PNG -> non-strict exits 0 with visualAudit.ok=False; --strict exits 1!
        active_pair['light'] = clip_l
        rc_warn = ve.main([str(spec_p), '--daemon', '--audit-visual', '--json'])
        data_warn = json.loads(capsys.readouterr().out)
        assert rc_warn == 0
        assert data_warn[0]['visualAudit']['ok'] is False

        rc_strict = ve.main([str(spec_p), '--daemon', '--audit-visual', '--strict', '--json'])
        data_strict = json.loads(capsys.readouterr().out)
        assert rc_strict == 1
        assert data_strict[0]['ok'] is False
        assert data_strict[0]['visualAudit']['ok'] is False

    def test_cli_post_render_audit_visual_direct_path(self, tmp_path, monkeypatch, capsys):
        spec_p = tmp_path / 'direct.json'
        spec_p.write_text(json.dumps({
            'elements': [{'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'API'}]
        }), encoding='utf-8')
        out_dir = tmp_path / 'out'
        clip_mode = {'clipped': False}

        class _FakeBctx:
            def close(self):
                pass

        class _FakeBrowser:
            def new_context(self, **_kw):
                return _FakeBctx()
            def close(self):
                pass

        class _FakePW:
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                pass

        class _FakeEng:
            def _ensure_bundle(self, **_kw):
                pass

        def _fake_ve(_pg, _base, ten, _els, ra, *_a, json_records=None, **_kw):
            _make_sample_png(ra / f'{ten}-light.png', bg=(237, 240, 244), fg=(17, 26, 43), clip_top=clip_mode['clipped'])
            _make_sample_png(ra / f'{ten}-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
            if json_records is not None:
                json_records.append({
                    'name': ten, 'ok': True, 'dryRun': False, 'elements': 2,
                    'width': 240.0, 'height': 160.0, 'scale': 1.0, 'smallestText': 16,
                    'palette': 'default', 'style': 'sketch', 'errors': [], 'warnings': [],
                    'outputs': {'lightPng': str(ra / f'{ten}-light.png'), 'darkPng': str(ra / f'{ten}-dark.png')},
                })
            return True, '<svg viewBox="0 0 240 160"/>', 240.0

        import playwright.sync_api as pw_api
        monkeypatch.setattr(pw_api, 'sync_playwright', lambda: _FakePW())
        monkeypatch.setattr(ve_render, '_launch', lambda _p: _FakeBrowser())
        monkeypatch.setattr(ve_render, '_init_browser_pages', lambda *_a, **_kw: ('exca_pg', 'preview_pg'))
        monkeypatch.setattr(ve_render, 've', _fake_ve)
        monkeypatch.setattr(ve, '_engine', lambda: _FakeEng())

        # Clean direct render + --audit-visual --strict --json -> exit 0 + visualAudit attached
        rc_ok = ve.main([str(spec_p), '-o', str(out_dir), '--audit-visual', '--strict', '--json'])
        d_ok = json.loads(capsys.readouterr().out)
        assert rc_ok == 0 and d_ok[0]['ok'] is True and d_ok[0]['visualAudit']['ok'] is True

        # Clipped direct render + --audit-visual --strict --json -> exit 1
        clip_mode['clipped'] = True
        rc_bad = ve.main([str(spec_p), '-o', str(out_dir), '--audit-visual', '--strict', '--json'])
        d_bad = json.loads(capsys.readouterr().out)
        assert rc_bad == 1 and d_bad[0]['ok'] is False and d_bad[0]['visualAudit']['ok'] is False

    def test_cli_visual_diff_pass_fail_and_diff_png(self, tmp_path):
        base_png = _make_sample_png(tmp_path / 'base.png')
        same_png = _make_sample_png(tmp_path / 'same.png')
        mod_png = _make_sample_png(tmp_path / 'mod.png', extra_bar=True)
        diff_out = tmp_path / 'out' / 'diff.png'

        # 1. Identical images -> exit 0
        r_same = _run_ve(['--visual-diff', str(base_png), str(same_png), '--json'])
        assert r_same.returncode == 0, r_same.stderr
        d_same = json.loads(r_same.stdout)
        assert d_same['passed'] is True
        assert d_same['diff_pixels'] == 0
        assert d_same['diff_pct'] == 0.0

        # 2. Modified image -> exit 1 + valid highlighted diff PNG written
        r_mod = _run_ve([
            '--visual-diff', str(base_png), str(mod_png),
            '-o', str(diff_out),
            '--visual-tol', '4',
            '--visual-max-diff', '0.1',
            '--json',
        ])
        assert r_mod.returncode == 1
        d_mod = json.loads(r_mod.stdout)
        assert d_mod['passed'] is False
        assert d_mod['diff_pixels'] > 0
        assert d_mod['diff_image_path'] == str(diff_out.resolve())
        assert diff_out.is_file()
        decoded = VVQA.decode_png(diff_out)
        assert (decoded.width, decoded.height) == (240, 160)


# ═══════════════════════════ 4. ZERO-NODE --check INTEGRATION ═══════════════════════════
class TestZeroNodeCheckIntegration:
    def test_kiem_tra_passes_without_node_when_packaged_wheel_bundles_exist(self, tmp_path, monkeypatch, capsys):
        pkg_dir = tmp_path / 've_cli' / '_bundles'
        pkg_dir.mkdir(parents=True)
        slim_b = pkg_dir / 've.bundle.js'
        full_b = pkg_dir / 'exca.bundle.js'
        slim_b.write_text('// packaged slim\n', encoding='utf-8')
        full_b.write_text('// packaged full\n', encoding='utf-8')

        class _FakeBrowser:
            def close(self):
                pass

        class _FakeChromium:
            def launch(self, **_kw):
                return _FakeBrowser()

        class _FakePW:
            chromium = _FakeChromium()
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                pass

        class _PackagedEng:
            def _active_bundle_paths(self):
                return pkg_dir, full_b, slim_b
            def _is_packaged_bundle(self, p):
                return pathlib.Path(p).parent == pkg_dir
            def _bundle_stale(self, _p=None):
                return False

        import playwright.sync_api as pw_api
        monkeypatch.setattr(pw_api, 'sync_playwright', lambda: _FakePW())
        monkeypatch.setattr(ve_render.subprocess, 'run', lambda *_a, **_k: (_ for _ in ()).throw(FileNotFoundError('node')))
        rc = ve_render.kiem_tra(engine_fn=lambda: _PackagedEng())
        out = capsys.readouterr().out
        assert rc == 0, out
        assert 'Node.js not found (optional:' in out
        assert 've_cli/_bundles/ve.bundle.js' in out
        assert 'Excalidraw slim bundle (fresh):' in out
        assert 'ready:' in out


# ═══════════════════════════ 5. MCP SERVER P6 TOOLS & SECURITY ═══════════════════════════
class TestMcpServerP6ToolsAndSecurity:
    def test_mcp_tools_list_has_eight_tools(self):
        srv = mcp_server.MCPServer()
        resp = srv.handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
        names = [t['name'] for t in resp['result']['tools']]
        assert names == [
            'validate_spec', 'search_presets', 'import_source', 'render_diagram',
            'autofix_spec', 'diff_diagrams', 'scan_repository', 'audit_visual',
            'get_template', 'polish_and_render',
        ]
        by_name = {t['name']: t for t in resp['result']['tools']}
        assert 'audit_visual' in by_name['render_diagram']['inputSchema']['properties']

    def test_mcp_scan_repository_valid_and_security_rejections(self, tmp_path, monkeypatch):
        repo = _make_sample_repo(tmp_path)
        srv = mcp_server.MCPServer()

        # 1. Valid tmp repo scan (with max_modules clamped and include_specs=True)
        r_ok = srv.handle_message({
            'jsonrpc': '2.0', 'id': 10, 'method': 'tools/call',
            'params': {
                'name': 'scan_repository',
                'arguments': {'repo_dir': str(repo), 'max_modules': 99, 'include_diagrams': ['overview', 'erd']},
            },
        })
        assert r_ok['result']['isError'] is False
        data = r_ok['result']['structuredContent']
        assert data['ok'] is True
        assert data['inventory']['repoName'] == 'sample-service'
        assert set(data['diagrams'].keys()) == {'overview', 'erd'}
        assert '<picture>' in data['markdownIndex']
        assert isinstance(data['warnings'], list)

        # 2. include_specs=False omits spec bodies while returning inventory + markdownIndex
        r_compact = srv.handle_message({
            'jsonrpc': '2.0', 'id': 11, 'method': 'tools/call',
            'params': {'name': 'scan_repository', 'arguments': {'repo_dir': str(repo), 'include_specs': False}},
        })
        assert r_compact['result']['isError'] is False
        assert r_compact['result']['structuredContent']['diagrams'] == {}
        assert 'overview' in r_compact['result']['structuredContent']['diagramSlugs']

        # 3. Security: reject /etc, /usr, NUL byte, symlink dir, parent symlink traversal, and outside VE_MCP_ALLOWED_SCAN_ROOTS
        sym_repo = tmp_path / 'sym_repo'
        sym_repo.symlink_to(repo)
        sym_parent = tmp_path / 'sym_parent'
        sym_parent.symlink_to(tmp_path)

        bad_dirs = ['/etc', '/usr', str(repo) + '\x00evil', str(sym_repo), str(sym_parent / 'sample_service')]
        for bad in bad_dirs:
            r_bad = srv.handle_message({
                'jsonrpc': '2.0', 'id': 12, 'method': 'tools/call',
                'params': {'name': 'scan_repository', 'arguments': {'repo_dir': bad}},
            })
            assert r_bad['result']['isError'] is True, f'Expected rejection for repo_dir={bad!r}'

        # Reject sensitive home subdir (~/.ssh)
        fake_home = tmp_path / 'home_user'
        ssh_dir = fake_home / '.ssh'
        ssh_dir.mkdir(parents=True)
        monkeypatch.setenv('HOME', str(fake_home))
        r_ssh = srv.handle_message({
            'jsonrpc': '2.0', 'id': 13, 'method': 'tools/call',
            'params': {'name': 'scan_repository', 'arguments': {'repo_dir': str(ssh_dir)}},
        })
        assert r_ssh['result']['isError'] is True

        # Reject repo outside explicit VE_MCP_ALLOWED_SCAN_ROOTS
        allowed_only = tmp_path / 'allowed_only'
        allowed_only.mkdir()
        monkeypatch.setenv('VE_MCP_ALLOWED_SCAN_ROOTS', str(allowed_only))
        r_esc = srv.handle_message({
            'jsonrpc': '2.0', 'id': 14, 'method': 'tools/call',
            'params': {'name': 'scan_repository', 'arguments': {'repo_dir': str(repo)}},
        })
        assert r_esc['result']['isError'] is True

    def test_mcp_audit_visual_valid_and_security_rejections(self, tmp_path, monkeypatch):
        light_p = _make_sample_png(tmp_path / 'ok-light.png', bg=(237, 240, 244), fg=(17, 26, 43))
        dark_p = _make_sample_png(tmp_path / 'ok-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
        txt_p = tmp_path / 'notes.txt'
        txt_p.write_text('not a png', encoding='utf-8')
        sym_png = tmp_path / 'sym-light.png'
        sym_png.symlink_to(light_p)

        srv = mcp_server.MCPServer()

        # 1. Single PNG audit
        r_one = srv.handle_message({
            'jsonrpc': '2.0', 'id': 20, 'method': 'tools/call',
            'params': {'name': 'audit_visual', 'arguments': {'light_png': str(light_p)}},
        })
        assert r_one['result']['isError'] is False
        d_one = r_one['result']['structuredContent']
        assert d_one['ok'] is True and d_one['theme'] == 'light'

        # 2. Light + Dark pair audit
        r_pair = srv.handle_message({
            'jsonrpc': '2.0', 'id': 21, 'method': 'tools/call',
            'params': {'name': 'audit_visual', 'arguments': {'light_png': str(light_p), 'dark_png': str(dark_p)}},
        })
        assert r_pair['result']['isError'] is False
        d_pair = r_pair['result']['structuredContent']
        assert d_pair['ok'] is True and 'light' in d_pair and 'dark' in d_pair

        # 3. Security rejections: non-PNG, symlink PNG, /etc/passwd, NUL byte, outside VE_MCP_ALLOWED_OUT_ROOTS
        for bad_args in (
            {'light_png': str(txt_p)},
            {'light_png': str(sym_png)},
            {'light_png': str(light_p), 'dark_png': str(sym_png)},
            {'light_png': '/etc/passwd'},
            {'light_png': str(light_p) + '\x00.png'},
        ):
            r_bad = srv.handle_message({
                'jsonrpc': '2.0', 'id': 22, 'method': 'tools/call',
                'params': {'name': 'audit_visual', 'arguments': bad_args},
            })
            assert r_bad['result']['isError'] is True, f'Expected rejection for {bad_args!r}'

        allowed_only = tmp_path / 'only_out'
        allowed_only.mkdir()
        monkeypatch.setenv('VE_MCP_ALLOWED_OUT_ROOTS', str(allowed_only))
        r_out = srv.handle_message({
            'jsonrpc': '2.0', 'id': 23, 'method': 'tools/call',
            'params': {'name': 'audit_visual', 'arguments': {'light_png': str(light_p)}},
        })
        assert r_out['result']['isError'] is True

    def test_mcp_render_diagram_with_audit_visual_option(self, tmp_path, monkeypatch):
        spec = {'elements': [{'t': 'box', 'id': 'a', 'x': 40, 'y': 40, 'w': 120, 'h': 56, 'text': 'API'}]}

        def _fake_render(sp, out_dir, *, name='figure', **_kw):
            out_p = pathlib.Path(out_dir)
            lp = _make_sample_png(out_p / f'{name}-light.png', bg=(237, 240, 244), fg=(17, 26, 43))
            dp = _make_sample_png(out_p / f'{name}-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
            return {
                'ok': True,
                'name': name,
                'dryRun': False,
                'elements': 2,
                'width': 240.0,
                'height': 160.0,
                'scale': 1.0,
                'smallestText': 16,
                'style': 'sketch',
                'palette': 'default',
                'errors': [],
                'warnings': [],
                'svg': '<svg viewBox="0 0 240 160"/>',
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp)},
            }

        monkeypatch.setattr(ve_render, 'render_spec', _fake_render)
        srv = mcp_server.MCPServer()
        resp = srv.handle_message({
            'jsonrpc': '2.0', 'id': 30, 'method': 'tools/call',
            'params': {
                'name': 'render_diagram',
                'arguments': {'spec': spec, 'out_dir': str(tmp_path), 'name': 'audited', 'audit_visual': True},
            },
        })
        assert resp['result']['isError'] is False
        payload = resp['result']['structuredContent']
        assert payload['ok'] is True
        assert 'visualAudit' in payload
        assert payload['visualAudit']['ok'] is True
        assert payload['visualAudit']['score'] >= 80

        # Clipped PNG under strict=True marks payload.ok=False
        def _fake_render_clipped(sp, out_dir, *, name='figure', **_kw):
            out_p = pathlib.Path(out_dir)
            lp = _make_sample_png(out_p / f'{name}-light.png', bg=(237, 240, 244), fg=(17, 26, 43), clip_top=True)
            dp = _make_sample_png(out_p / f'{name}-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))
            return {
                'ok': True, 'name': name, 'dryRun': False, 'elements': 2,
                'width': 240.0, 'height': 160.0, 'scale': 1.0, 'smallestText': 16,
                'style': 'sketch', 'palette': 'default', 'errors': [], 'warnings': [],
                'svg': '<svg viewBox="0 0 240 160"/>',
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp)},
            }

        monkeypatch.setattr(ve_render, 'render_spec', _fake_render_clipped)
        resp_s = srv.handle_message({
            'jsonrpc': '2.0', 'id': 31, 'method': 'tools/call',
            'params': {
                'name': 'render_diagram',
                'arguments': {'spec': spec, 'out_dir': str(tmp_path), 'name': 'clipped', 'audit_visual': True, 'strict': True},
            },
        })
        assert resp_s['result']['isError'] is False
        payload_s = resp_s['result']['structuredContent']
        assert payload_s['ok'] is False
        assert payload_s['visualAudit']['ok'] is False
        assert any('visual QA:' in e for e in payload_s['errors'])

    def test_mcp_stdio_subprocess_p6_tools(self, tmp_path):
        repo = _make_sample_repo(tmp_path)
        light_p = _make_sample_png(tmp_path / 'sub-light.png', bg=(237, 240, 244), fg=(17, 26, 43))
        dark_p = _make_sample_png(tmp_path / 'sub-dark.png', bg=(13, 18, 25), fg=(232, 238, 247))

        msgs = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {
                'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                'params': {'name': 'scan_repository', 'arguments': {'repo_dir': str(repo)}},
            },
            {
                'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                'params': {'name': 'audit_visual', 'arguments': {'light_png': str(light_p), 'dark_png': str(dark_p)}},
            },
        ]
        stdin_bytes = ''.join(json.dumps(m) + '\n' for m in msgs).encode('utf-8')
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / 'mcp_server.py')],
            input=stdin_bytes,
            capture_output=True,
            timeout=20,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode('utf-8', errors='replace')
        lines = [ln for ln in proc.stdout.decode('utf-8').splitlines() if ln.strip()]
        assert len(lines) == 4
        resps = {json.loads(ln)['id']: json.loads(ln) for ln in lines}

        assert len(resps[2]['result']['tools']) == 10
        scan_out = json.loads(resps[3]['result']['content'][0]['text'])
        assert resps[3]['result']['isError'] is False and scan_out['ok'] is True
        vqa_out = json.loads(resps[4]['result']['content'][0]['text'])
        assert resps[4]['result']['isError'] is False and vqa_out['ok'] is True
