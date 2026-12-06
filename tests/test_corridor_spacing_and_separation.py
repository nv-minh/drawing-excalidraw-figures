"""Tests for increased block spacing, channel-density rank gaps, parallel lane separation,
ARROW_PARALLEL_OVERLAP lint detection, and auto-fix remediation.
"""
from __future__ import annotations

import glob
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ve  # noqa: E402
import ve_autofix as VAF  # noqa: E402
import ve_autolayout as VAL  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_routing as VROUTE  # noqa: E402


def _eval(spec: dict) -> VAF._EvalReport:
    return VAF._evaluate_spec(spec, ctx=None, base_dir=None)


def _parallel_overlaps(lint_arrows, *, dist_tol=8.0, min_ov=12.0):
    """Return list of `(a1, b1, a2, b2, axis, dist, ov)` for parallel-overlapping orthogonal arrows."""
    hits = []
    segs_by_arrow = []
    for a, b, pts, _d, sp in lint_arrows:
        if sp.get('t') != 'arrow' or sp.get('axis') or sp.get('legend') or sp.get('bar'):
            continue
        segs = []
        for k in range(len(pts) - 1):
            x0, y0 = float(pts[k][0]), float(pts[k][1])
            x1, y1 = float(pts[k + 1][0]), float(pts[k + 1][1])
            if abs(y1 - y0) < 1.5 and abs(x1 - x0) >= min_ov:
                segs.append(('H', (y0 + y1) * 0.5, min(x0, x1), max(x0, x1)))
            elif abs(x1 - x0) < 1.5 and abs(y1 - y0) >= min_ov:
                segs.append(('V', (x0 + x1) * 0.5, min(y0, y1), max(y0, y1)))
        segs_by_arrow.append((a, b, segs))

    for i in range(len(segs_by_arrow)):
        a1, b1, s1 = segs_by_arrow[i]
        for j in range(i + 1, len(segs_by_arrow)):
            a2, b2, s2 = segs_by_arrow[j]
            for ax1, c1, lo1, hi1 in s1:
                for ax2, c2, lo2, hi2 in s2:
                    if ax1 != ax2:
                        continue
                    dist = abs(c1 - c2)
                    ov = min(hi1, hi2) - max(lo1, lo2)
                    if dist < dist_tol and ov > min_ov:
                        hits.append((a1, b1, a2, b2, ax1, dist, ov))
    return hits


class TestIncreasedDefaultSpacing:
    """Verify generous default spacing across layout engines while preserving explicit overrides."""

    def test_autolayout_default_constants(self):
        cfg_dag = VAL.parse_layout_config('dag-lr')
        assert cfg_dag['rankGap'] == 112.0
        assert cfg_dag['nodeGap'] == 60.0
        cfg_grid = VAL.parse_layout_config('grid')
        assert cfg_grid['gapX'] == 80.0
        assert cfg_grid['gapY'] == 68.0

    def test_autolayout_honors_explicit_overrides(self):
        cfg_dag = VAL.parse_layout_config({'mode': 'dag-lr', 'rankGap': 70, 'nodeGap': 32})
        assert cfg_dag['rankGap'] == 70.0
        assert cfg_dag['nodeGap'] == 32.0
        cfg_grid = VAL.parse_layout_config({'mode': 'grid', 'gapX': 50, 'gapY': 40})
        assert cfg_grid['gapX'] == 50.0
        assert cfg_grid['gapY'] == 40.0

    def test_relative_layout_default_gaps(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'w': 100, 'h': 50, 'text': 'B'},
                {'t': 'box', 'id': 'c', 'below': 'a', 'w': 100, 'h': 50, 'text': 'C'},
            ],
        }
        rep = _eval(spec)
        assert rep.compile_error is None
        ha, hb, hc = rep.hinh['a'], rep.hinh['b'], rep.hinh['c']
        assert hb['x'] - (ha['x'] + ha['w']) == pytest.approx(80.0)
        assert hc['y'] - (ha['y'] + ha['h']) == pytest.approx(64.0)

    def test_relative_layout_honors_explicit_gap(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 100, 'h': 50, 'text': 'A'},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 36, 'w': 100, 'h': 50, 'text': 'B'},
            ],
        }
        rep = _eval(spec)
        ha, hb = rep.hinh['a'], rep.hinh['b']
        assert hb['x'] - (ha['x'] + ha['w']) == pytest.approx(36.0)

    def test_channel_density_widens_busy_rank_boundary(self):
        # Single-edge boundary vs 6-edge dense bipartite boundary (unpinned default dag-lr)
        sparse = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'a1', 'w': 100, 'h': 48, 'text': 'A1'},
                {'t': 'box', 'id': 'b1', 'w': 100, 'h': 48, 'text': 'B1'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b1'},
            ],
        }
        dense = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'a1', 'w': 100, 'h': 48, 'text': 'A1'},
                {'t': 'box', 'id': 'a2', 'w': 100, 'h': 48, 'text': 'A2'},
                {'t': 'box', 'id': 'b1', 'w': 100, 'h': 48, 'text': 'B1'},
                {'t': 'box', 'id': 'b2', 'w': 100, 'h': 48, 'text': 'B2'},
                {'t': 'box', 'id': 'b3', 'w': 100, 'h': 48, 'text': 'B3'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b1', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b2', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b3', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b1', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b2', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b3', 'route': 'hvh'},
            ],
        }
        rep_s = _eval(sparse)
        rep_d = _eval(dense)
        gap_s = rep_s.hinh['b1']['x'] - (rep_s.hinh['a1']['x'] + rep_s.hinh['a1']['w'])
        gap_d = rep_d.hinh['b1']['x'] - (rep_d.hinh['a1']['x'] + rep_d.hinh['a1']['w'])
        assert gap_s == pytest.approx(112.0)
        # 6 edges => 2*28 + 5*16 = 136px channel width
        assert gap_d >= 136.0
        assert gap_d > gap_s


class TestParallelLaneSeparation:
    """Verify concurrent connectors automatically separate into non-overlapping parallel lanes."""

    def test_dag_lr_bipartite_hvh_zero_parallel_overlaps(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'a1', 'w': 110, 'h': 50, 'text': 'Auth'},
                {'t': 'box', 'id': 'a2', 'w': 110, 'h': 50, 'text': 'Billing'},
                {'t': 'box', 'id': 'b1', 'w': 110, 'h': 50, 'text': 'Users DB'},
                {'t': 'box', 'id': 'b2', 'w': 110, 'h': 50, 'text': 'Audit Log'},
                {'t': 'box', 'id': 'b3', 'w': 110, 'h': 50, 'text': 'Cache'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b1', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b2', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b3', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b1', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b2', 'route': 'hvh'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b3', 'route': 'hvh'},
            ],
        }
        rep = _eval(spec)
        assert rep.compile_error is None
        assert _parallel_overlaps(rep.lint_arrows) == []
        assert [d for d in rep.diagnostics if d.code == 'ARROW_PARALLEL_OVERLAP'] == []

    def test_dag_tb_bipartite_vhv_zero_parallel_overlaps(self):
        spec = {
            'layout': 'dag-tb',
            'elements': [
                {'t': 'box', 'id': 'a1', 'w': 110, 'h': 50, 'text': 'Gateway'},
                {'t': 'box', 'id': 'a2', 'w': 110, 'h': 50, 'text': 'Worker'},
                {'t': 'box', 'id': 'b1', 'w': 110, 'h': 50, 'text': 'PG'},
                {'t': 'box', 'id': 'b2', 'w': 110, 'h': 50, 'text': 'Redis'},
                {'t': 'box', 'id': 'b3', 'w': 110, 'h': 50, 'text': 'S3'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b1', 'route': 'vhv'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b2', 'route': 'vhv'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b3', 'route': 'vhv'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b1', 'route': 'vhv'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b2', 'route': 'vhv'},
                {'t': 'arrow', 'from': 'a2', 'to': 'b3', 'route': 'vhv'},
            ],
        }
        rep = _eval(spec)
        assert rep.compile_error is None
        assert _parallel_overlaps(rep.lint_arrows) == []
        assert [d for d in rep.diagnostics if d.code == 'ARROW_PARALLEL_OVERLAP'] == []

    def test_auto_route_multihop_skip_edges_separated(self):
        spec = {
            'layout': 'dag-lr',
            'autoRoute': True,
            'elements': [
                {'t': 'box', 'id': 'n1', 'w': 110, 'h': 50, 'text': 'Ingest'},
                {'t': 'box', 'id': 'n2', 'w': 110, 'h': 50, 'text': 'Validate'},
                {'t': 'box', 'id': 'n3', 'w': 110, 'h': 50, 'text': 'Enrich'},
                {'t': 'box', 'id': 'n4', 'w': 110, 'h': 50, 'text': 'Store'},
                {'t': 'arrow', 'from': 'n1', 'to': 'n2'},
                {'t': 'arrow', 'from': 'n2', 'to': 'n3'},
                {'t': 'arrow', 'from': 'n3', 'to': 'n4'},
                {'t': 'arrow', 'from': 'n1', 'to': 'n3'},
                {'t': 'arrow', 'from': 'n2', 'to': 'n4'},
                {'t': 'arrow', 'from': 'n1', 'to': 'n4'},
            ],
        }
        rep = _eval(spec)
        assert rep.compile_error is None
        assert _parallel_overlaps(rep.lint_arrows) == []
        assert [d for d in rep.diagnostics if d.code == 'ARROW_PARALLEL_OVERLAP'] == []

    @pytest.mark.parametrize('direction', ['horizontal', 'vertical'])
    def test_swimlane_cross_lane_zero_parallel_overlaps(self, direction):
        if direction == 'horizontal':
            nodes = [
                {'id': 's1', 'lane': 'l1', 'col': 0, 'text': 'Submit'},
                {'id': 's2', 'lane': 'l2', 'col': 0, 'text': 'Auth'},
                {'id': 's3', 'lane': 'l2', 'col': 1, 'text': 'Validate'},
                {'id': 's4', 'lane': 'l3', 'col': 1, 'text': 'Persist'},
                {'id': 's5', 'lane': 'l1', 'col': 1, 'text': 'Notify'},
            ]
        else:
            nodes = [
                {'id': 's1', 'lane': 'l1', 'row': 0, 'text': 'Submit'},
                {'id': 's2', 'lane': 'l2', 'row': 0, 'text': 'Auth'},
                {'id': 's3', 'lane': 'l2', 'row': 1, 'text': 'Validate'},
                {'id': 's4', 'lane': 'l3', 'row': 1, 'text': 'Persist'},
                {'id': 's5', 'lane': 'l1', 'row': 1, 'text': 'Notify'},
            ]
        spec = {
            'elements': [{
                't': 'swimlane',
                'x': 20,
                'y': 20,
                'dir': direction,
                'lanes': [
                    {'id': 'l1', 'label': 'Client'},
                    {'id': 'l2', 'label': 'API'},
                    {'id': 'l3', 'label': 'DB'},
                ],
                'nodes': nodes,
                'edges': [
                    {'from': 's1', 'to': 's3'},
                    {'from': 's1', 'to': 's4'},
                    {'from': 's2', 'to': 's4'},
                    {'from': 's2', 'to': 's5'},
                ],
            }],
        }
        rep = _eval(spec)
        assert rep.compile_error is None
        assert _parallel_overlaps(rep.lint_arrows) == []
        assert [d for d in rep.diagnostics if d.code == 'ARROW_PARALLEL_OVERLAP'] == []

    def test_astar_narrow_corridor_separates_two_lanes(self):
        # Two obstacles (x, y, w, h) forming a 24px narrow horizontal corridor between y=100 and y=124
        obstacles = [
            {'x0': 100.0, 'y0': 20.0, 'x1': 260.0, 'y1': 100.0},
            {'x0': 100.0, 'y0': 124.0, 'x1': 260.0, 'y1': 204.0},
        ]
        p1 = VROUTE.route_orthogonal_astar(
            (60.0, 108.0),
            (300.0, 108.0),
            obstacles=obstacles,
            start_side='right',
            end_side='left',
            clearance=14.0,
        )
        assert p1 is not None
        segs1 = VCONN.polyline_segments(p1)
        p2 = VROUTE.route_orthogonal_astar(
            (60.0, 116.0),
            (300.0, 116.0),
            obstacles=obstacles,
            start_side='right',
            end_side='left',
            clearance=14.0,
            existing_segments=segs1,
        )
        assert p2 is not None
        cnt, _ov = VCONN.parallel_overlap_metrics(p2, segs1, tol=7.0, min_overlap=12.0)
        assert cnt == 0


class TestParallelOverlapLintAndAutofix:
    """Verify ARROW_PARALLEL_OVERLAP lint detection, zero false positives, and autofix repair."""

    def test_lint_detects_manually_stacked_parallel_arrows(self):
        # Explicit shift=0 forces both hvh arrows onto the exact same x midpoint
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a1', 'x': 20, 'y': 20, 'w': 110, 'h': 50, 'text': 'A1'},
                {'t': 'box', 'id': 'a2', 'x': 20, 'y': 140, 'w': 110, 'h': 50, 'text': 'A2'},
                {'t': 'box', 'id': 'b1', 'x': 260, 'y': 20, 'w': 110, 'h': 50, 'text': 'B1'},
                {'t': 'box', 'id': 'b2', 'x': 260, 'y': 140, 'w': 110, 'h': 50, 'text': 'B2'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b2', 'route': 'hvh', 'shift': 0},
                {'t': 'arrow', 'from': 'a2', 'to': 'b1', 'route': 'hvh', 'shift': 0},
            ],
        }
        rep = _eval(spec)
        assert rep.compile_error is None
        par_diags = [d for d in rep.diagnostics if d.code == 'ARROW_PARALLEL_OVERLAP']
        assert len(par_diags) >= 1
        assert par_diags[0].patch is not None
        assert par_diags[0].patch['op'] == 'separate_parallel'
        assert par_diags[0].patch['axis'] == 'V'

    def test_autofix_resolves_parallel_overlap(self):
        # Two non-crossing parallel hvh arrows pinned to shift=0 share a vertical middle segment
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a1', 'x': 20, 'y': 20, 'w': 110, 'h': 50, 'text': 'A1'},
                {'t': 'box', 'id': 'a2', 'x': 20, 'y': 90, 'w': 110, 'h': 50, 'text': 'A2'},
                {'t': 'box', 'id': 'b1', 'x': 260, 'y': 140, 'w': 110, 'h': 50, 'text': 'B1'},
                {'t': 'box', 'id': 'b2', 'x': 260, 'y': 220, 'w': 110, 'h': 50, 'text': 'B2'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b1', 'fromSide': 'right', 'toSide': 'left', 'route': 'hvh', 'shift': 0},
                {'t': 'arrow', 'from': 'a2', 'to': 'b2', 'fromSide': 'right', 'toSide': 'left', 'route': 'hvh', 'shift': 0},
            ],
        }
        res = VAF.autofix_spec(spec)
        assert res.compile_error is None
        assert res.changed is True
        par_before = [d for d in res.diagnostics_before if d['code'] == 'ARROW_PARALLEL_OVERLAP']
        par_after = [d for d in res.diagnostics_after if d['code'] == 'ARROW_PARALLEL_OVERLAP']
        assert len(par_before) >= 1
        assert len(par_after) == 0

    def test_diagnostic_code_registered_and_synced(self):
        assert 'ARROW_PARALLEL_OVERLAP' in VL.DIAGNOSTIC_CODES
        assert ve.DIAGNOSTIC_CODES == VL.DIAGNOSTIC_CODES

    def test_all_curated_examples_zero_parallel_overlap_false_positives(self):
        for p_str in sorted(glob.glob(str(ROOT / 'examples' / '*.json'))):
            path = pathlib.Path(p_str)
            sp = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(sp, dict) or 'elements' not in sp:
                continue
            rep = VAF._evaluate_spec(sp, ctx=None, base_dir=path.parent)
            assert rep.compile_error is None, f'{path.name} failed compile: {rep.compile_error}'
            par = [d for d in rep.diagnostics if d.code == 'ARROW_PARALLEL_OVERLAP']
            assert par == [], f'{path.name} unexpected ARROW_PARALLEL_OVERLAP: {par[0].message}'
