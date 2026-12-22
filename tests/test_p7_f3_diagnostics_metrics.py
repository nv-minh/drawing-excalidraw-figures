"""Comprehensive tests for Part 2 Wave 1 — Feature F3:
  1. Unified pure-stdlib text measurement & layout telemetry (`scripts/ve_metrics.py`)
  2. Structured `Diagnostic` objects & `soat_diagnostics()` (`scripts/ve_lint.py`)
  3. Structured `Diagnostic` consumption & telemetry in `scripts/ve_autofix.py`
  4. Batch `visual_diff_dirs()` + standalone CLI in `scripts/ve_visual_qa.py`
  5. CI Visual QA gate & security invariants in `.github/workflows/tests.yml`
"""
from __future__ import annotations

import ast
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT / 'scripts'), str(ROOT / 'engine')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ve_autofix as VAF  # noqa: E402
import ve_core as VC  # noqa: E402
import ve_importers_infra as VII  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_metrics as VM  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402

EXAMPLES = ROOT / 'examples'


# ───────────────────────── Helpers ─────────────────────────
def _make_png(
    w: int = 80,
    h: int = 60,
    bg: tuple[int, int, int, int] = (237, 240, 244, 255),
    rect: tuple[int, int, int, int, tuple[int, int, int, int]] | None = None,
) -> bytes:
    rgba = bytearray(bytes(bg) * (w * h))
    if rect is not None:
        x0, y0, x1, y1, col = rect
        c = bytes(col)
        for y in range(max(0, y0), min(h, y1 + 1)):
            row = y * w * 4
            for x in range(max(0, x0), min(w, x1 + 1)):
                rgba[row + x * 4:row + x * 4 + 4] = c
    return VVQA.encode_png(w, h, rgba)


def _compile_and_diag(spec: dict, *, use_autofix_conv: bool = False):
    els = VC.nap(None, preloaded=spec) if False else list(spec.get('elements', []))
    ctx = VC.RenderContext.from_spec(spec)
    sk, raw, hinh, la, goc = VC.dung(els, ctx=ctx)
    conv = VAF._build_lint_conv(sk, raw) if use_autofix_conv else VL._synth_conv(sk, raw)
    cung, nhac, diags = VL.soat_diagnostics(conv, hinh, la, goc, sk, spec.get('strategy'), spec_raw=els, ctx=ctx)
    return sk, raw, hinh, la, goc, conv, cung, nhac, diags


# ═══════════════════════════ 1. ve_metrics.py ═══════════════════════════
class TestVeMetrics:
    def test_pure_stdlib_only_ast_check(self):
        src = (ROOT / 'scripts' / 've_metrics.py').read_text(encoding='utf-8')
        tree = ast.parse(src, filename='ve_metrics.py')
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split('.')[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split('.')[0])
        non_stdlib = imported - sys.stdlib_module_names
        assert not non_stdlib, f've_metrics.py must be pure stdlib, found: {sorted(non_stdlib)}'

    def test_char_and_text_width_accuracy(self):
        # Narrow < normal < uppercase < wide < CJK
        w_narrow = VM.est_char_width('i', size=20)
        w_norm = VM.est_char_width('a', size=20)
        w_upper = VM.est_char_width('A', size=20)
        w_wide = VM.est_char_width('W', size=20)
        w_cjk = VM.est_char_width('漢', size=20)
        assert 0 < w_narrow < w_norm < w_upper < w_wide < w_cjk

        # Combining diacritic contributes zero extra advance
        assert VM.est_char_width('\u0301', size=20) == 0.0
        # Empty or zero size
        assert VM.est_char_width('', size=20) == 0.0
        assert VM.est_text_width('', size=20) == 0.0
        assert VM.est_text_width('hello', size=0) == 0.0

        # Monospace uses 0.60em for ASCII
        assert VM.est_text_width('abcdef', size=16, mono=True) == pytest.approx(6 * 16 * 0.60)
        # Multiline returns max line width & height scales with line count
        w_ml, h_ml = VM.est_text_box('hi\nlonger line\nx', size=16, line_h=1.35)
        assert w_ml == pytest.approx(VM.est_text_width('longer line', size=16))
        assert h_ml == pytest.approx(3 * 16 * 1.35)

        # Conservative mode is >= ve_core.rong_chu()
        sample = '3. publish'
        assert VM.est_text_width(sample, size=16, conservative=True) >= VC.rong_chu(sample, 16)
        assert VM.est_text_width(sample, size=16, conservative=False) < VC.rong_chu(sample, 16)

    def test_lint_synth_conv_and_autofix_agree_on_01_request_flow_with_zero_false_positives(self):
        p = EXAMPLES / '01-request-flow.json'
        spec = json.loads(p.read_text(encoding='utf-8'))
        els = VC.nap(p, preloaded=spec)
        ctx = VC.RenderContext.from_spec(spec, base_dir=p.parent)
        sk, raw, hinh, la, goc = VC.dung(els, ctx=ctx)

        conv_lint = VL._synth_conv(sk, raw)
        c_lint, n_lint, d_lint = VL.soat_diagnostics(
            conv_lint, hinh, la, goc, sk, spec.get('strategy'), spec_raw=els, ctx=ctx,
        )
        ev = VAF._evaluate_spec(spec, base_dir=p.parent)

        assert c_lint == [] and n_lint == [] and d_lint == []
        assert ev.hard_errors == [] and ev.soft_warnings == [] and ev.diagnostics == []

        # Free-text bounding boxes agree identically between ve_lint._synth_conv and ve_autofix._build_lint_conv
        lab_lint = next(e for e in conv_lint if e.get('text') == '3. publish')
        lab_af = next(e for e in ev.conv if e.get('text') == '3. publish')
        assert lab_lint['width'] == pytest.approx(lab_af['width'], abs=1e-6)
        assert lab_lint['x'] == pytest.approx(lab_af['x'], abs=1e-6)

    def test_compute_diagram_metrics_counts_and_quality_score_monotonicity(self):
        clean_spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 56, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'x': 260, 'y': 20, 'w': 120, 'h': 56, 'text': 'Server'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'HTTP', 'labelDy': -16},
            ],
        }
        sk, raw, hinh, la, goc, conv, _c, _n, diags = _compile_and_diag(clean_spec)
        m_clean = VM.compute_diagram_metrics(sk, raw, hinh, la, goc, diagnostics=diags, conv=conv)
        assert isinstance(m_clean, VM.DiagramMetrics)
        assert m_clean.element_count >= 3
        assert m_clean.shape_count >= 2
        assert m_clean.arrow_count == 1
        assert m_clean.text_count >= 3
        assert m_clean.diagram_w > 300
        assert m_clean.diagram_h > 50
        assert m_clean.aspect_ratio > 0
        assert m_clean.crossing_count == 0
        assert m_clean.overlap_count == 0
        assert m_clean.warning_count == 0
        assert m_clean.error_count == 0
        assert m_clean.quality_score == 100

        # JSON serialization roundtrip
        d_dict = m_clean.to_dict()
        assert json.loads(json.dumps(d_dict)) == d_dict

        # Adding synthetic diagnostics lowers quality_score monotonically and tracks crossing/overlap counts
        d_warn = [VL.Diagnostic(code='ROUTE_SLIDE', severity='warning', message='slide')]
        d_cross = [
            VL.Diagnostic(code='ARROW_CROSS_SHAPE', severity='warning', message='cross shape'),
            VL.Diagnostic(code='ARROW_CROSS_ARROW', severity='warning', message='cross arrow'),
        ]
        d_overlap = [
            VL.Diagnostic(code='BOX_OVERLAP', severity='warning', message='overlap'),
            VL.Diagnostic(code='LABEL_COLLISION', severity='warning', message='label hit'),
        ]
        d_err = [VL.Diagnostic(code='TEXT_OVERFLOW', severity='error', message='overflow')]

        m_warn = VM.compute_diagram_metrics(sk, raw, hinh, la, goc, diagnostics=d_warn, conv=conv)
        m_cross = VM.compute_diagram_metrics(sk, raw, hinh, la, goc, diagnostics=d_cross, conv=conv)
        m_ov = VM.compute_diagram_metrics(sk, raw, hinh, la, goc, diagnostics=d_overlap, conv=conv)
        m_err = VM.compute_diagram_metrics(sk, raw, hinh, la, goc, diagnostics=d_err + d_cross + d_overlap, conv=conv)

        assert m_cross.crossing_count == 2 and m_cross.warning_count == 2
        assert m_ov.overlap_count == 2 and m_ov.warning_count == 2
        assert m_err.error_count == 1 and m_err.crossing_count == 2 and m_err.overlap_count == 2
        assert 0 <= m_err.quality_score < m_cross.quality_score < m_warn.quality_score < m_clean.quality_score == 100

        # Extreme aspect ratio on a large diagram penalizes quality_score
        wide_sk = [
            {'id': 'w1', 'type': 'rectangle', 'x': 0, 'y': 0, 'width': 120, 'height': 60},
            {'id': 'w2', 'type': 'rectangle', 'x': 1500, 'y': 0, 'width': 120, 'height': 60},
        ]
        m_wide = VM.compute_diagram_metrics(wide_sk, [], {}, [], [], diagnostics=[])
        assert m_wide.aspect_ratio > 7.0
        assert m_wide.quality_score < 100


# ═══════════════════════════ 2. Structured Diagnostics in ve_lint.py ═══════════════════════════
class TestStructuredDiagnosticsLint:
    def test_diagnostic_dataclass_and_parity_with_soat(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 100, 'h': 52, 'text': 'A'},
                {'t': 'box', 'id': 'mid', 'x': 180, 'y': 80, 'w': 100, 'h': 52, 'text': 'Mid'},
                {'t': 'box', 'id': 'b', 'x': 340, 'y': 80, 'w': 100, 'h': 52, 'text': 'B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        sk, raw, hinh, la, goc, conv, cung, nhac, diags = _compile_and_diag(spec)
        # Legacy soat() returns exact 2-tuple matching soat_diagnostics()
        c_old, n_old = VL.soat(conv, hinh, la, goc, sk)
        assert (c_old, n_old) == (cung, nhac)
        assert [d.message for d in diags if d.severity == 'error'] == cung
        assert [d.message for d in diags if d.severity == 'warning'] == nhac

        cross = [d for d in diags if d.code == 'ARROW_CROSS_SHAPE']
        assert len(cross) == 1
        d0 = cross[0]
        assert d0.severity == 'warning'
        assert d0.element_id == 'a'
        assert d0.target_id == 'b'
        assert d0.patch is not None
        assert d0.patch['op'] == 'reroute'
        assert d0.patch['obstacle'] == 'mid'
        assert isinstance(d0.patch['route_patch'], dict) and d0.patch['route_patch']
        assert d0.to_dict()['code'] == 'ARROW_CROSS_SHAPE'

    def test_emits_structured_codes_for_core_lint_rules(self):
        # 1. TEXT_OVERFLOW
        sp_ov = {'elements': [{'t': 'box', 'id': 'tight', 'x': 20, 'y': 20, 'w': 50, 'h': 20, 'text': 'Very Long Service Title'}]}
        *_, diags_ov = _compile_and_diag(sp_ov, use_autofix_conv=True)
        d_ov = [d for d in diags_ov if d.code == 'TEXT_OVERFLOW']
        assert d_ov and d_ov[0].severity == 'error' and d_ov[0].element_id == 'tight'
        assert d_ov[0].patch and d_ov[0].patch['op'] == 'widen'

        # 2. ROUTE_SLIDE
        sp_sl = {
            'elements': [
                {'t': 'box', 'id': 'top', 'x': 20, 'y': 20, 'w': 110, 'h': 52, 'text': 'Top'},
                {'t': 'box', 'id': 'bot', 'x': 180, 'y': 160, 'w': 110, 'h': 52, 'text': 'Bottom'},
                {'t': 'arrow', 'from': 'top', 'to': 'bot', 'fromSide': 'bottom', 'toSide': 'top', 'route': 'hv'},
            ],
        }
        *_, diags_sl = _compile_and_diag(sp_sl)
        d_sl = [d for d in diags_sl if d.code == 'ROUTE_SLIDE']
        assert d_sl and d_sl[0].patch and d_sl[0].patch['route'] == 'vhv'

        # 3. ARROW_TOO_SHORT (very short arrow + crowded label)
        sp_sh = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 100, 'h': 52, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'x': 142, 'y': 80, 'w': 100, 'h': 52, 'text': 'B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        *_, diags_sh = _compile_and_diag(sp_sh)
        d_sh = [d for d in diags_sh if d.code == 'ARROW_TOO_SHORT']
        assert d_sh and d_sh[0].patch and d_sh[0].patch['op'] == 'grow_gap'

        # 4. ARROW_CROSS_TEXT (label rests on horizontal arrow shaft)
        sp_at = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 100, 'w': 110, 'h': 52, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'x': 300, 'y': 100, 'w': 110, 'h': 52, 'text': 'Server'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'POST /orders', 'labelDy': 0},
            ],
        }
        *_, diags_at = _compile_and_diag(sp_at)
        d_at = [d for d in diags_at if d.code == 'ARROW_CROSS_TEXT']
        assert d_at and d_at[0].patch and d_at[0].patch['op'] == 'shift_label'
        assert d_at[0].patch.get('min_dy', 0) > 0

        # 5. ARROW_CROSS_ARROW
        sp_aa = {
            'elements': [
                {'t': 'box', 'id': 'tl', 'x': 20, 'y': 20, 'w': 90, 'h': 48, 'text': 'TL'},
                {'t': 'box', 'id': 'tr', 'x': 260, 'y': 20, 'w': 90, 'h': 48, 'text': 'TR'},
                {'t': 'box', 'id': 'bl', 'x': 20, 'y': 200, 'w': 90, 'h': 48, 'text': 'BL'},
                {'t': 'box', 'id': 'br', 'x': 260, 'y': 200, 'w': 90, 'h': 48, 'text': 'BR'},
                {'t': 'arrow', 'from': 'tl', 'to': 'br'},
                {'t': 'arrow', 'from': 'tr', 'to': 'bl'},
            ],
        }
        *_, diags_aa = _compile_and_diag(sp_aa)
        assert any(d.code == 'ARROW_CROSS_ARROW' for d in diags_aa)

        # 6. LABEL_COLLISION (free text straddling border)
        sp_lc = {
            'elements': [
                {'t': 'box', 'id': 'box1', 'x': 40, 'y': 60, 'w': 160, 'h': 60, 'text': 'Service'},
                {'t': 'text', 'id': 'cap', 'x': 60, 'y': 52, 'text': 'Annotation text', 'size': 16},
            ],
        }
        *_, diags_lc = _compile_and_diag(sp_lc)
        d_lc = [d for d in diags_lc if d.code == 'LABEL_COLLISION']
        assert d_lc and d_lc[0].patch and d_lc[0].patch.get('border') is True
        assert d_lc[0].patch.get('suggested_coords')

        # 7. OVERSIZED_WIDTH & OVERFLOW_CANVAS via kich_thuoc_diagnostics
        conv_big = [{'type': 'rectangle', 'id': 'r', 'x': 0, 'y': 0, 'width': 1400, 'height': 2200}]
        kt_warns, kt_diags = VL.kich_thuoc_diagnostics(conv_big, 1400, 2200, 666, max_w=888, max_h=900)
        assert len(kt_warns) == 2
        codes = {d.code for d in kt_diags}
        assert {'OVERSIZED_WIDTH', 'OVERFLOW_CANVAS'} == codes


# ═══════════════════════════ 3. ve_autofix.py Structured Dispatch & Telemetry ═══════════════════════════
class TestAutofixStructuredDispatch:
    def test_autofix_result_exposes_diagnostics_and_metrics_improvement(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': -30, 'y': 80, 'w': 56, 'h': 24, 'text': 'Long Auth Service'},
                {'t': 'box', 'id': 'mid', 'x': 240, 'y': 80, 'w': 100, 'h': 52, 'text': 'Middle'},
                {'t': 'box', 'id': 'b', 'x': 420, 'y': 80, 'w': 110, 'h': 52, 'text': 'Target'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        res = VAF.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        assert len(res.diagnostics_before) >= 2
        assert res.diagnostics_after == []
        codes_before = {d['code'] for d in res.diagnostics_before}
        assert 'TEXT_OVERFLOW' in codes_before
        assert 'BAD_COORD' in codes_before

        assert res.metrics_before is not None and res.metrics_after is not None
        assert res.metrics_before['quality_score'] < res.metrics_after['quality_score']
        assert res.metrics_after['quality_score'] == 100
        assert res.metrics_after['error_count'] == 0
        assert res.metrics_after['warning_count'] == 0

        # JSON serialization of AutoFixResult includes diagnostics & metrics
        payload = json.loads(VAF.format_fix_report(res, as_json=True))
        assert payload['diagnostics_before'] == res.diagnostics_before
        assert payload['diagnostics_after'] == []
        assert payload['metrics_after']['quality_score'] == 100

    def test_autofix_uses_structured_diagnostic_patch_without_regex_dependency(self, monkeypatch):
        """Prove structured Diagnostic dispatch handles crossing & route-slide fixes even if regexes are disabled."""
        class _NeverMatch:
            def match(self, *_a, **_kw):
                raise AssertionError('Regex fallback must not run when structured Diagnostic.patch is present')
            def search(self, *_a, **_kw):
                raise AssertionError('Regex fallback must not run when structured Diagnostic.patch is present')

        monkeypatch.setattr(VAF, '_RE_ARROW_CROSS_SHAPE', _NeverMatch())
        monkeypatch.setattr(VAF, '_RE_ROUTE_SLIDE', _NeverMatch())
        monkeypatch.setattr(VAF, '_RE_LAB_AT_LEAST_DY', _NeverMatch())

        spec = {
            'elements': [
                {'t': 'service', 'id': 'a', 'x': 20, 'y': 80, 'w': 110, 'h': 56, 'text': 'Gateway'},
                {'t': 'service', 'id': 'mid', 'x': 190, 'y': 80, 'w': 110, 'h': 56, 'text': 'Middle'},
                {'t': 'db', 'id': 'b', 'kind': 'sql', 'x': 360, 'y': 72, 'w': 100, 'h': 68, 'text': 'Store'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
                {'t': 'service', 'id': 'top', 'x': 20, 'y': 220, 'w': 110, 'h': 56, 'text': 'Top'},
                {'t': 'service', 'id': 'bot', 'x': 220, 'y': 360, 'w': 110, 'h': 56, 'text': 'Bottom'},
                {'t': 'arrow', 'from': 'top', 'to': 'bot', 'fromSide': 'bottom', 'toSide': 'top', 'route': 'hv'},
                {'t': 'service', 'id': 'l1', 'x': 20, 'y': 480, 'w': 110, 'h': 56, 'text': 'Producer'},
                {'t': 'service', 'id': 'l2', 'x': 300, 'y': 480, 'w': 110, 'h': 56, 'text': 'Consumer'},
                {'t': 'arrow', 'from': 'l1', 'to': 'l2', 'text': 'publish', 'labelDy': 0},
            ],
        }
        res = VAF.autofix_spec(spec)
        assert res.changed is True
        assert res.warnings_after == []
        assert res.spec['elements'][6]['route'] == 'vhv'
        assert abs(res.spec['elements'][9]['labelDy']) >= 14

    def test_evaluate_spec_emits_box_overlap_and_small_font_diagnostics(self):
        ov_spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 60, 'text': 'Alpha'},
                {'t': 'box', 'id': 'b', 'x': 90, 'y': 20, 'w': 120, 'h': 60, 'text': 'Beta'},
            ],
        }
        ev_ov = VAF._evaluate_spec(ov_spec)
        assert any(d.code == 'BOX_OVERLAP' for d in ev_ov.diagnostics)
        assert ev_ov.metrics is not None and ev_ov.metrics.overlap_count >= 1

        wide_spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'service', 'id': f's{i}', 'w': 170, 'h': 56, 'size': 14, 'text': f'Worker {i}'}
                for i in range(1, 8)
            ] + [
                {'t': 'arrow', 'from': f's{i}', 'to': f's{i + 1}'} for i in range(1, 7)
            ],
        }
        ev_w = VAF._evaluate_spec(wide_spec)
        codes_w = {d.code for d in ev_w.diagnostics}
        assert 'SMALL_FONT' in codes_w
        assert 'OVERSIZED_WIDTH' in codes_w


# ═══════════════════════════ 4. Batch visual_diff_dirs & CLI ═══════════════════════════
class TestBatchVisualDiffDirsAndCli:
    def test_visual_diff_dirs_clean_identical_directories(self, tmp_path):
        base = tmp_path / 'base'
        cand = tmp_path / 'cand'
        out = tmp_path / 'diffs'
        (base / 'nested').mkdir(parents=True)
        (cand / 'nested').mkdir(parents=True)

        img1 = _make_png(80, 60, rect=(10, 10, 40, 40, (30, 90, 232, 255)))
        img2 = _make_png(64, 48, rect=(8, 8, 28, 28, (17, 26, 43, 255)))
        (base / 'a.png').write_bytes(img1)
        (cand / 'a.png').write_bytes(img1)
        (base / 'nested' / 'b.png').write_bytes(img2)
        (cand / 'nested' / 'b.png').write_bytes(img2)

        rep = VVQA.visual_diff_dirs(base, cand, out_diff_dir=out, fail_threshold_pct=0.5)
        assert rep['ok'] is True
        assert rep['total_compared'] == 2
        assert rep['changed_count'] == 0
        assert rep['failed_count'] == 0
        assert rep['max_diff_pct'] == 0.0
        assert rep['mean_diff_pct'] == 0.0
        assert rep['missing_in_candidate'] == []
        assert rep['added_in_candidate'] == []
        assert (out / 'a-diff.png').is_file()
        assert (out / 'nested' / 'b-diff.png').is_file()
        assert (out / 'visual-diff-report.json').is_file()
        assert (out / 'visual-diff-summary.md').is_file()

        saved_json = json.loads((out / 'visual-diff-report.json').read_text(encoding='utf-8'))
        assert saved_json['ok'] is True and saved_json['total_compared'] == 2
        md_text = (out / 'visual-diff-summary.md').read_text(encoding='utf-8')
        assert '(PASS)' in md_text and '`a.png`' in md_text and '`nested/b.png`' in md_text

    def test_visual_diff_dirs_regressions_missing_added_and_size_mismatch(self, tmp_path):
        base = tmp_path / 'base'
        cand = tmp_path / 'cand'
        out = tmp_path / 'diffs'
        base.mkdir()
        cand.mkdir()

        # 1. Identical file (pass)
        same = _make_png(100, 100)
        (base / 'same.png').write_bytes(same)
        (cand / 'same.png').write_bytes(same)

        # 2. 10x10 changed block -> 100/10000 = 1.0% > 0.5% threshold (fail)
        changed = _make_png(100, 100, rect=(20, 20, 29, 29, (214, 41, 75, 255)))
        (base / 'regressed.png').write_bytes(same)
        (cand / 'regressed.png').write_bytes(changed)

        # 3. Size mismatch (fail)
        (base / 'resized.png').write_bytes(_make_png(60, 40))
        (cand / 'resized.png').write_bytes(_make_png(70, 40))

        # 4. Missing in candidate & added in candidate
        (base / 'deleted.png').write_bytes(same)
        (cand / 'brand_new.png').write_bytes(same)

        rep = VVQA.visual_diff_dirs(base, cand, out_diff_dir=out, fail_threshold_pct=0.5)
        assert rep['ok'] is False
        assert rep['total_compared'] == 3
        assert rep['changed_count'] == 2
        assert rep['failed_count'] == 2
        assert rep['missing_in_candidate'] == ['deleted.png']
        assert rep['added_in_candidate'] == ['brand_new.png']
        assert rep['max_diff_pct'] > 10.0
        assert rep['mean_diff_pct'] > 0.0

        # Highlight PNG for regressed image has vivid magenta (#FF2E63) in the changed 10x10 block
        diff_img = VVQA.decode_png(out / 'regressed-diff.png')
        assert diff_img.pixel_at(25, 25) == (0xFF, 0x2E, 0x63, 0xFF)

        md_text = (out / 'visual-diff-summary.md').read_text(encoding='utf-8')
        assert '(FAIL)' in md_text
        assert 'Missing in Candidate' in md_text and '`deleted.png`' in md_text
        assert 'Added in Candidate' in md_text and '`brand_new.png`' in md_text

    def test_visual_diff_dirs_rejects_symlinks_and_dotdot_bypass(self, tmp_path):
        outside = tmp_path / 'outside'
        outside.mkdir()
        (outside / 'x.png').write_bytes(_make_png(20, 20))

        base = tmp_path / 'base'
        cand = tmp_path / 'cand'
        base.mkdir()
        cand.mkdir()
        (base / 'x.png').write_bytes(_make_png(20, 20))
        (cand / 'x.png').write_bytes(_make_png(20, 20))

        sym_dir = tmp_path / 'sym_dir'
        sym_dir.symlink_to(outside)

        # Reject symlink baseline_dir, candidate_dir, and `<missing>/../sym_dir` out_diff_dir
        with pytest.raises(ValueError, match='symlink'):
            VVQA.visual_diff_dirs(sym_dir, cand)
        with pytest.raises(ValueError, match='symlink'):
            VVQA.visual_diff_dirs(base, sym_dir)
        with pytest.raises(ValueError, match='symlink'):
            VVQA.visual_diff_dirs(base, cand, out_diff_dir=tmp_path / 'missing' / '..' / 'sym_dir' / 'out')

        # Reject symlink PNG inside candidate_dir
        (cand / 'sneaky.png').symlink_to(outside / 'x.png')
        with pytest.raises(ValueError, match='symlink'):
            VVQA.visual_diff_dirs(base, cand)

    def test_standalone_cli_visual_diff_dir_and_audit_pair(self, tmp_path, capsys):
        base = tmp_path / 'base'
        cand = tmp_path / 'cand'
        out = tmp_path / 'out'
        base.mkdir()
        cand.mkdir()
        img = _make_png(60, 40, rect=(10, 10, 30, 30, (17, 26, 43, 255)))
        (base / 'fig.png').write_bytes(img)
        (cand / 'fig.png').write_bytes(img)

        rc_ok = VVQA.main([
            '--visual-diff-dir', str(base), str(cand),
            '--out-diff-dir', str(out),
            '--threshold', '0.5',
            '--json',
        ])
        assert rc_ok == 0
        parsed_ok = json.loads(capsys.readouterr().out)
        assert parsed_ok['ok'] is True and parsed_ok['total_compared'] == 1

        # Introduce regression -> exit code 1
        (cand / 'fig.png').write_bytes(_make_png(60, 40, rect=(10, 10, 50, 35, (214, 41, 75, 255))))
        rc_fail = VVQA.main(['--visual-diff-dir', str(base), str(cand), '--threshold', '0.5', '--json'])
        assert rc_fail == 1
        parsed_fail = json.loads(capsys.readouterr().out)
        assert parsed_fail['ok'] is False and parsed_fail['failed_count'] == 1

        # Subprocess execution of standalone script on real example pair
        light_p = ROOT / 'docs' / 'images' / 'examples' / '31-cloud-vpc-zones-light.png'
        dark_p = ROOT / 'docs' / 'images' / 'examples' / '31-cloud-vpc-zones-dark.png'
        proc = subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / 've_visual_qa.py'), '--audit-pair', str(light_p), str(dark_p), '--json'],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        pair_data = json.loads(proc.stdout)
        assert pair_data['ok'] is True and pair_data['score'] >= 95

    def test_ve_cli_visual_diff_dir_pass_fail_and_json(self, tmp_path, capsys):
        import ve_cli.cli as ve_cli_main

        base = tmp_path / 'base'
        cand = tmp_path / 'cand'
        out = tmp_path / 'diff_out'
        base.mkdir()
        cand.mkdir()
        img = _make_png(60, 40, rect=(10, 10, 30, 30, (17, 26, 43, 255)))
        (base / 'fig.png').write_bytes(img)
        (cand / 'fig.png').write_bytes(img)

        # Subprocess `ve.py --visual-diff-dir ... --json` passes with exit 0
        proc_ok = subprocess.run(
            [
                sys.executable, str(ROOT / 'scripts' / 've.py'),
                '--visual-diff-dir', str(base), str(cand),
                '--out-diff-dir', str(out),
                '--visual-diff-threshold', '0.5',
                '--json',
            ],
            capture_output=True, text=True, check=False,
        )
        assert proc_ok.returncode == 0, proc_ok.stderr
        data_ok = json.loads(proc_ok.stdout)
        assert data_ok['ok'] is True and data_ok['total_compared'] == 1
        assert (out / 'visual-diff-report.json').is_file()
        assert (out / 'visual-diff-summary.md').is_file()

        # In-process `ve_cli.cli.main` forwarding with readable text output
        rc_txt = ve_cli_main.main([
            '--visual-diff-dir', str(base), str(cand),
            '--visual-diff-threshold', '0.5',
        ])
        assert rc_txt == 0
        assert 'PASS' in capsys.readouterr().out

        # Regression fails with exit 1
        (cand / 'fig.png').write_bytes(_make_png(60, 40, rect=(10, 10, 50, 35, (214, 41, 75, 255))))
        proc_fail = subprocess.run(
            [
                sys.executable, str(ROOT / 'scripts' / 've.py'),
                '--visual-diff-dir', str(base), str(cand),
                '--visual-diff-threshold', '0.5',
                '--json',
            ],
            capture_output=True, text=True, check=False,
        )
        assert proc_fail.returncode == 1
        data_fail = json.loads(proc_fail.stdout)
        assert data_fail['ok'] is False and data_fail['failed_count'] == 1


# ═══════════════════════════ 5. CI Visual QA Gate in tests.yml ═══════════════════════════
class TestCiVisualQaGate:
    def test_tests_yml_has_visual_qa_gate_and_preserves_security_hardening(self):
        tests_yml = ROOT / '.github' / 'workflows' / 'tests.yml'
        raw = tests_yml.read_text(encoding='utf-8')
        doc = VII.parse_yaml(raw)
        assert isinstance(doc, dict)

        # Preserve strict read-only permissions & persist-credentials: false on all checkouts
        assert doc.get('permissions') == {'contents': 'read'}
        checkout_count = 0
        all_steps: list[dict] = []
        for jdef in doc['jobs'].values():
            for step in jdef.get('steps') or []:
                all_steps.append(step)
                if str(step.get('uses', '')).startswith('actions/checkout@'):
                    checkout_count += 1
                    assert (step.get('with') or {}).get('persist-credentials') is False
        assert checkout_count >= 2

        # Verify Visual QA gate step renders @1x representative golden examples + @2x HiDPI with --audit-visual --strict
        qa_steps = [s for s in all_steps if 'visual qa' in str(s.get('name', '')).lower() and s.get('run')]
        assert qa_steps, 'Missing Visual QA gate run step in .github/workflows/tests.yml'
        qa_run = '\n'.join(str(s['run']) for s in qa_steps)
        assert '--audit-visual' in qa_run and '--strict' in qa_run
        assert '01-request-flow.json' in qa_run
        assert '11-sequence.json' in qa_run
        assert '31-cloud-vpc-zones.json' in qa_run
        assert '56-ride-hailing-hatched.json' in qa_run     # hatching once failed the check as faint text
        assert '--scale 2' in qa_run

        # Failure artifact upload step present
        upload_steps = [s for s in all_steps if str(s.get('uses', '')).startswith('actions/upload-artifact@')]
        assert upload_steps and any(s.get('if') == 'failure()' for s in upload_steps)

        # Dry-run step label stays in sync with all 58 example specs
        dry_run_steps = [s for s in all_steps if '--dry-run' in str(s.get('run', ''))]
        assert dry_run_steps and '58 example specs' in str(dry_run_steps[0].get('name', ''))


# ═══════════════════════════ 6. Visual Diff Validation, Nested Paths & Facade Parity ═══════════════════════════
class TestVisualDiffGuardsAndFacadeParity:
    @pytest.mark.parametrize('bad_thresh', [float('nan'), float('inf'), float('-inf'), -0.1, True, False])
    def test_visual_diff_rejects_invalid_thresholds(self, tmp_path, bad_thresh):
        img = _make_png(24, 24)
        with pytest.raises(ValueError):
            VVQA.visual_diff_png(img, img, max_diff_pct=bad_thresh)

        base = tmp_path / 'base'
        cand = tmp_path / 'cand'
        base.mkdir()
        cand.mkdir()
        (base / 'a.png').write_bytes(img)
        (cand / 'a.png').write_bytes(img)
        with pytest.raises(ValueError):
            VVQA.visual_diff_dirs(base, cand, fail_threshold_pct=bad_thresh)

    @pytest.mark.parametrize('bad_tol', [-1, True, False, 1.5])
    def test_visual_diff_rejects_invalid_channel_tol(self, tmp_path, bad_tol):
        img = _make_png(24, 24)
        with pytest.raises(ValueError):
            VVQA.visual_diff_png(img, img, channel_tol=bad_tol)

        base = tmp_path / 'base'
        cand = tmp_path / 'cand'
        base.mkdir()
        cand.mkdir()
        (base / 'a.png').write_bytes(img)
        (cand / 'a.png').write_bytes(img)
        with pytest.raises(ValueError):
            VVQA.visual_diff_dirs(base, cand, channel_tol=bad_tol)

    def test_visual_diff_summary_markdown_uses_relative_artifact_paths_for_nested_subdirs(self, tmp_path):
        base = tmp_path / 'base'
        cand = tmp_path / 'cand'
        out = tmp_path / 'diffs'
        for sub in ('a', 'b'):
            (base / sub).mkdir(parents=True)
            (cand / sub).mkdir(parents=True)
            img = _make_png(40, 30, rect=(5, 5, 20, 20, (30, 90, 232, 255)))
            (base / sub / 'fig.png').write_bytes(img)
            (cand / sub / 'fig.png').write_bytes(img)

        rep = VVQA.visual_diff_dirs(base, cand, out_diff_dir=out, fail_threshold_pct=0.5)
        assert rep['ok'] is True
        md_text = (out / 'visual-diff-summary.md').read_text(encoding='utf-8')
        assert '`a/fig-diff.png`' in md_text
        assert '`b/fig-diff.png`' in md_text

    def test_ve_facade_reexports_diagnostics_and_forwards_diagnostics_out(self):
        import ve

        assert ve.Diagnostic is VL.Diagnostic
        assert ve.DIAGNOSTIC_CODES == VL.DIAGNOSTIC_CODES
        assert callable(ve.soat_diagnostics)
        assert callable(ve.kich_thuoc_diagnostics)

        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 80, 'w': 100, 'h': 52, 'text': 'A'},
                {'t': 'box', 'id': 'mid', 'x': 180, 'y': 80, 'w': 100, 'h': 52, 'text': 'Mid'},
                {'t': 'box', 'id': 'b', 'x': 340, 'y': 80, 'w': 100, 'h': 52, 'text': 'B'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        sk, raw, hinh, la, goc = ve.dung(spec['elements'])
        conv = VL._synth_conv(sk, raw)

        diags_out: list[VL.Diagnostic] = []
        cung, nhac = ve.soat(conv, hinh, la, goc, sk, diagnostics_out=diags_out)
        cung2, nhac2, diags2 = ve.soat_diagnostics(conv, hinh, la, goc, sk)
        assert (cung, nhac) == (cung2, nhac2)
        assert diags_out == diags2
        assert any(d.code == 'ARROW_CROSS_SHAPE' for d in diags_out)

        conv_big = [{'type': 'rectangle', 'id': 'r', 'x': 0, 'y': 0, 'width': 1400, 'height': 2200}]
        kt_diags_out: list[VL.Diagnostic] = []
        kt_nhac = ve.kich_thuoc(conv_big, 1400, 2200, 666, max_w=888, max_h=900, diagnostics_out=kt_diags_out)
        kt_nhac2, kt_diags2 = ve.kich_thuoc_diagnostics(conv_big, 1400, 2200, 666, max_w=888, max_h=900)
        assert kt_nhac == kt_nhac2
        assert kt_diags_out == kt_diags2
        assert {d.code for d in kt_diags_out} == {'OVERSIZED_WIDTH', 'OVERFLOW_CANVAS'}
