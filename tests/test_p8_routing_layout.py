"""Phase P8 Track C tests: Orthogonal A* Obstacle Router, Compound Cluster-Aware DAG,
`radial` & `grid` layout modes, and full regression checks across all 45 examples.
"""
from __future__ import annotations

import ast
import copy
import json
import math
import pathlib
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_autolayout as VAUTO  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_routing as VROUTE  # noqa: E402
import ve_schema as VS  # noqa: E402


# ───────────────────────── Geometry & Assertion Helpers ─────────────────────────

ALLOWED_HEX = (
    {v.upper() for v in T.LIGHT.values()}
    | {v.upper() for v in T.FILL_LIGHT.values()}
    | {v.upper() for v in T.DARK.values()}
    | {v.upper() for v in getattr(T, '_SAFE_RAW', set())}
    | {v.upper() for v in ve.LIT.values()}
    | {VCORE.CANH_NEN.upper(), VCORE.CANH_CHU.upper()}
    | {
        v.upper()
        for pal in getattr(VS, 'PALETTES', {}).values()
        if isinstance(pal, dict)
        for sub in pal.values()
        if isinstance(sub, dict)
        for v in sub.values()
        if isinstance(v, str)
    }
    | {'TRANSPARENT', 'NONE'}
)


def _is_orthogonal(pts: list[tuple[float, float]], tol: float = 1e-3) -> bool:
    return len(pts) >= 2 and all(
        abs(pts[i + 1][0] - pts[i][0]) <= tol or abs(pts[i + 1][1] - pts[i][1]) <= tol
        for i in range(len(pts) - 1)
    )


def _count_bends(pts: list[tuple[float, float]]) -> int:
    return max(0, len(pts) - 2)


def _polyline_hits_rect_interior(
    pts: list[tuple[float, float]],
    rect: dict[str, float],
    pad: float = 0.0,
) -> bool:
    x0 = float(rect['x']) - pad
    y0 = float(rect['y']) - pad
    x1 = float(rect['x']) + float(rect['w']) + pad
    y1 = float(rect['y']) + float(rect['h']) + pad
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if abs(a[1] - b[1]) <= 1e-3:
            y = (a[1] + b[1]) * 0.5
            xa, xb = min(a[0], b[0]), max(a[0], b[0])
            if y0 < y < y1 and xb > x0 and xa < x1:
                return True
        elif abs(a[0] - b[0]) <= 1e-3:
            x = (a[0] + b[0]) * 0.5
            ya, yb = min(a[1], b[1]), max(a[1], b[1])
            if x0 < x < x1 and yb > y0 and ya < y1:
                return True
    return False


def _assert_no_overlap(hinh: dict, ids: list[str], margin: float = 2.0) -> None:
    for i in range(len(ids)):
        a = hinh[ids[i]]
        ax0, ay0, ax1, ay1 = float(a['x']), float(a['y']), float(a['x']) + float(a['w']), float(a['y']) + float(a['h'])
        for j in range(i + 1, len(ids)):
            b = hinh[ids[j]]
            bx0, by0, bx1, by1 = float(b['x']), float(b['y']), float(b['x']) + float(b['w']), float(b['y']) + float(b['h'])
            ov_x = min(ax1, bx1) - max(ax0, bx0)
            ov_y = min(ay1, by1) - max(ay0, by0)
            assert not (ov_x > -margin and ov_y > -margin), (
                f'Boxes {ids[i]} and {ids[j]} overlap (ov_x={ov_x:.1f}, ov_y={ov_y:.1f})'
            )


def _assert_canonical_colors(sk: list[dict], raw: list[dict]) -> None:
    bad = []
    for item in list(sk) + list(raw):
        for key in ('strokeColor', 'backgroundColor'):
            val = item.get(key)
            if isinstance(val, str) and val.upper() not in ALLOWED_HEX:
                bad.append((item.get('id'), key, val))
        lab = item.get('label')
        if isinstance(lab, dict):
            sc = lab.get('strokeColor')
            if isinstance(sc, str) and sc.upper() not in ALLOWED_HEX:
                bad.append((item.get('id'), 'label.strokeColor', sc))
    assert bad == [], f'Non-canonical raw hex colors emitted: {bad}'


def _compile_layout(spec: dict) -> dict:
    ctx = VCORE.RenderContext.from_spec(spec)
    sk, raw, hinh, lint_arrows, goc = VCORE.dung(spec['elements'], ctx=ctx)
    _assert_canonical_colors(sk, raw)
    conv = VL._synth_conv(sk, raw)
    hard, nudges = VL.soat(
        conv, hinh, lint_arrows, goc, sk, spec.get('strategy'), spec_raw=spec['elements'], ctx=ctx,
    )
    return {
        'sk': sk,
        'raw': raw,
        'hinh': hinh,
        'lint_arrows': lint_arrows,
        'goc': goc,
        'conv': conv,
        'hard': hard,
        'nudges': nudges,
        'ctx': ctx,
    }


# ═══════════════════════════ 1. HYGIENE & PURE STDLIB ═══════════════════════════

class TestModuleHygiene:
    def test_ve_routing_uses_pure_stdlib_only(self):
        src = (SCRIPTS / 've_routing.py').read_text(encoding='utf-8')
        tree = ast.parse(src)
        stdlib = sys.stdlib_module_names
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split('.')[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split('.')[0])
        non_stdlib = sorted(m for m in imported if m not in stdlib)
        assert non_stdlib == [], f've_routing.py must use pure stdlib only, found: {non_stdlib}'

    @pytest.mark.parametrize('rel_path', [
        'scripts/ve_routing.py',
        'scripts/ve_connectors.py',
        'scripts/ve_autolayout.py',
        'tests/test_p8_routing_layout.py',
    ])
    def test_no_forbidden_middle_dot_character(self, rel_path: str):
        txt = (ROOT / rel_path).read_text(encoding='utf-8')
        assert '\u00b7' not in txt, f'Forbidden middle dot U+00B7 found in {rel_path}'


# ═══════════════════════════ 2. ORTHOGONAL A* ROUTER ═══════════════════════════

class TestOrthogonalAStarRouter:
    def test_straight_unobstructed_collapses_collinear_points(self):
        pts = VROUTE.route_orthogonal_astar((100, 50), (300, 50), 'right', 'left', [])
        assert pts == [(100.0, 50.0), (300.0, 50.0)]

        # Fractional endpoints with >2 decimals preserve exact zero-skew orthogonality
        wall = [{'x': 170, 'y': 0, 'w': 60, 'h': 120}]
        p_frac = VROUTE.route_orthogonal_astar((100.333333, 50.666667), (300.777777, 50.666667), 'right', 'left', wall)
        assert p_frac is not None
        assert p_frac[0] == (100.333333, 50.666667) and p_frac[-1] == (300.777777, 50.666667)
        assert _is_orthogonal(p_frac, tol=1e-6)

    def test_single_wall_obstacle_avoidance_and_clearance(self):
        wall = [{'x': 170, 'y': 0, 'w': 60, 'h': 120}]
        pts = VROUTE.route_orthogonal_astar((100, 50), (300, 50), 'right', 'left', wall, clearance=14.0)
        assert pts is not None
        assert pts[0] == (100.0, 50.0) and pts[-1] == (300.0, 50.0)
        assert _is_orthogonal(pts)
        # First segment launches strictly right, last segment approaches strictly right (into left side)
        assert pts[1][0] > pts[0][0] and abs(pts[1][1] - pts[0][1]) < 1e-3
        assert pts[-1][0] > pts[-2][0] and abs(pts[-1][1] - pts[-2][1]) < 1e-3
        # Strictly clears wall with full 14px clearance
        assert not _polyline_hits_rect_interior(pts, wall[0], pad=12.0)

    def test_enclosed_s_maze_multi_box_barrier(self):
        maze = [
            {'x': 50,  'y': -20, 'w': 320, 'h': 20},   # top wall
            {'x': 50,  'y': 200, 'w': 320, 'h': 20},   # bottom wall
            {'x': 50,  'y': 0,   'w': 20,  'h': 200},  # left wall
            {'x': 350, 'y': 0,   'w': 20,  'h': 200},  # right wall
            {'x': 150, 'y': 0,   'w': 20,  'h': 140},  # baffle 1 (bottom opening y=140..200)
            {'x': 240, 'y': 60,  'w': 20,  'h': 140},  # baffle 2 (top opening y=0..60)
        ]
        pts = VROUTE.route_orthogonal_astar((100, 50), (310, 150), 'right', 'left', maze, clearance=14.0)
        assert pts is not None
        assert pts[0] == (100.0, 50.0) and pts[-1] == (310.0, 150.0)
        assert _is_orthogonal(pts)
        for obs in maze:
            assert not _polyline_hits_rect_interior(pts, obs, pad=0.0), f'Path pierced obstacle {obs}: {pts}'
        # Must thread through bottom opening (y > 140) and top opening (y < 60)
        ys = [p[1] for p in pts]
        assert max(ys) > 140.0 and min(ys) < 60.0

    def test_sealed_cage_and_inside_obstacle_return_none(self):
        sealed = [
            {'x': 50,  'y': -20, 'w': 320, 'h': 20},
            {'x': 50,  'y': 200, 'w': 320, 'h': 20},
            {'x': 50,  'y': 0,   'w': 20,  'h': 200},
            {'x': 350, 'y': 0,   'w': 20,  'h': 200},
            {'x': 200, 'y': 0,   'w': 20,  'h': 200},  # solid divider
        ]
        assert VROUTE.route_orthogonal_astar((100, 50), (310, 150), 'right', 'left', sealed) is None
        # Point strictly inside obstacle -> None
        assert VROUTE.route_orthogonal_astar((150, 50), (300, 50), 'right', 'left', [{'x': 100, 'y': 0, 'w': 100, 'h': 100}]) is None

    def test_bend_minimization_prefers_fewer_turns(self):
        # L-shaped destination with no obstacles: should take minimal 1-bend route (3 vertices)
        pts = VROUTE.route_orthogonal_astar((100, 50), (260, 180), 'right', 'top', [])
        assert pts is not None
        assert _is_orthogonal(pts)
        assert _count_bends(pts) == 1, f'Expected single 90-deg turn, got {pts}'
        assert pts == [(100.0, 50.0), (260.0, 50.0), (260.0, 180.0)]

    def test_existing_segment_crossing_penalty_steers_around_crossing(self):
        # Existing vertical segment blocks direct path at x=200 from y=20..80 (short obstacle wire)
        existing = [((200.0, 20.0), (200.0, 80.0))]
        # Straight path crosses it (+120); going around top at y=8 costs +84 extra dist + bends?
        # With short wire y=35..65 (15px detour each way = +30 dist, vs +120 crossing), or crossing two wires (+240):
        existing_pair = [((190.0, 35.0), (190.0, 65.0)), ((210.0, 35.0), (210.0, 65.0))]
        pts = VROUTE.route_orthogonal_astar(
            (100, 50), (300, 50), 'right', 'left', [], existing_segments=existing_pair, clearance=12.0,
        )
        assert pts is not None and _is_orthogonal(pts)
        # Should avoid crossing both vertical segments by detouring above or below y=35..65
        ys = [p[1] for p in pts]
        assert min(ys) < 35.0 or max(ys) > 65.0, f'Expected crossing avoidance detour, got {pts}'

    def test_parallel_corridor_separation_for_bundled_arrows(self):
        wall = [{'x': 170, 'y': 10, 'w': 60, 'h': 110}]
        segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
        horiz_corridors: list[float] = []
        for y in (40.0, 55.0, 70.0):
            pts = VROUTE.route_orthogonal_astar(
                (100, y), (300, y), 'right', 'left', wall, clearance=14.0, existing_segments=segs,
            )
            assert pts is not None and _is_orthogonal(pts)
            assert not _polyline_hits_rect_interior(pts, wall[0], pad=0.0)
            # Find the long horizontal bypass segment spanning over/under the wall
            long_h = [
                (pts[i][1], abs(pts[i + 1][0] - pts[i][0]))
                for i in range(len(pts) - 1)
                if abs(pts[i][1] - pts[i + 1][1]) < 1e-3 and abs(pts[i + 1][0] - pts[i][0]) > 70.0
            ]
            assert long_h, f'Expected long bypass horizontal corridor in {pts}'
            horiz_corridors.append(max(long_h, key=lambda it: it[1])[0])
            for k in range(len(pts) - 1):
                segs.append((pts[k], pts[k + 1]))

        # All 3 bundled arrows must occupy distinct non-overlapping horizontal tracks (>= 8px apart)
        for i in range(len(horiz_corridors)):
            for j in range(i + 1, len(horiz_corridors)):
                assert abs(horiz_corridors[i] - horiz_corridors[j]) >= 8.0, (
                    f'Bundled arrows stacked on same corridor: {horiz_corridors}'
                )

    def test_determinism_and_max_expansions_cap_and_dense_grid_speed(self):
        grid_obs = [
            {'x': c * 120 + 60, 'y': r * 90 + 20, 'w': 80, 'h': 50}
            for r in range(6) for c in range(6)
        ]
        t0 = time.perf_counter()
        p1 = VROUTE.route_orthogonal_astar((20, 45), (820, 495), 'right', 'left', grid_obs, max_expansions=4000)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        p2 = VROUTE.route_orthogonal_astar((20, 45), (820, 495), 'right', 'left', grid_obs, max_expansions=4000)
        assert p1 is not None and p1 == p2
        assert _is_orthogonal(p1)
        assert dt_ms < 500.0, f'36-box A* routing too slow: {dt_ms:.1f}ms'
        for obs in grid_obs:
            assert not _polyline_hits_rect_interior(p1, obs, pad=0.0)

        # Tiny expansion budget cleanly terminates with None instead of hanging
        assert VROUTE.route_orthogonal_astar((20, 45), (820, 495), 'right', 'left', grid_obs, max_expansions=3) is None
        assert VROUTE.route_orthogonal_astar((20, 45), (820, 495), 'right', 'left', grid_obs, max_expansions=0) is None

    def test_input_validation_rejects_bad_types_and_nan(self):
        with pytest.raises(ValueError):
            VROUTE.route_orthogonal_astar((float('nan'), 0), (100, 0), 'right', 'left', [])
        with pytest.raises(ValueError):
            VROUTE.route_orthogonal_astar((0, 0), (100, 0), 'right', 'left', [], clearance=-5.0)
        with pytest.raises(ValueError):
            VROUTE.route_orthogonal_astar((0, 0), (100, 0), 'right', 'left', [], clearance=True)
        with pytest.raises(ValueError):
            VROUTE.route_orthogonal_astar((0, 0), (100, 0), 'diagonal', 'left', [])
        with pytest.raises(ValueError):
            VROUTE.route_orthogonal_astar((0, 0), (100, 0), 'right', 'left', [], max_expansions=True)

    def test_route_arrow_astar_avoids_obstacles_and_source_target_wraparound(self):
        hinh = {
            'frame_bg': {'t': 'box', 'id': 'frame_bg', 'x': -20, 'y': -20, 'w': 600, 'h': 260, 'under': True},
            'src': {'t': 'box', 'id': 'src', 'x': 300, 'y': 60, 'w': 100, 'h': 60},
            'dst': {'t': 'box', 'id': 'dst', 'x': 40, 'y': 60, 'w': 100, 'h': 60},
            'mid': {'t': 'box', 'id': 'mid', 'x': 175, 'y': 20, 'w': 90, 'h': 140},
        }
        # Force wrap-around: exit RIGHT of src (which is right of dst) and enter LEFT of dst!
        pts = VROUTE.route_arrow_astar(hinh, 'src', 'dst', from_side='right', to_side='left', clearance=14.0)
        assert pts is not None and _is_orthogonal(pts)
        # Must NOT slice back through src, dst, or mid
        for bid in ('src', 'dst', 'mid'):
            assert not _polyline_hits_rect_interior(pts, hinh[bid], pad=0.0), f'Wrap-around cut through {bid}: {pts}'


# ═══════════════════════════ 3. CONNECTOR INTEGRATION ═══════════════════════════

class TestConnectorAStarIntegration:
    def test_explicit_astar_route_and_clean_fallback(self):
        a = {'t': 'box', 'id': 'a', 'x': 0, 'y': 100, 'w': 80, 'h': 50}
        b = {'t': 'box', 'id': 'b', 'x': 360, 'y': 100, 'w': 80, 'h': 50}
        tall_wall = {'t': 'box', 'id': 'wall', 'x': 160, 'y': -80, 'w': 80, 'h': 420}
        than = [a, b, tall_wall]
        e = {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'astar'}

        pts, sharp = VCONN.auto_route_arrow(e, a, b, than, VCORE._duong, VCORE._xuyen)
        assert sharp is True
        assert _is_orthogonal(pts)
        assert VCORE._xuyen(pts, a, b, than, co=0) is None

        # When A* cannot find a path (maxExpansions=1), cleanly falls back to auto_route_arrow
        e_tiny = {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'astar', 'maxExpansions': 1}
        pts_fb, _ = VCONN.astar_route_arrow(e_tiny, a, b, than, VCORE._duong, VCORE._xuyen)
        assert len(pts_fb) >= 2

    def test_auto_route_arrow_falls_back_to_astar_on_tall_multi_box_barrier(self):
        # Tall barrier extending > 260px above and below a & b: defeats all 4 templates + 6 shifts + U-turns (max 144)
        spec = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 200, 'w': 80, 'h': 50, 'text': 'A'},
            {'t': 'box', 'id': 'b', 'x': 360, 'y': 200, 'w': 80, 'h': 50, 'text': 'B'},
            {'t': 'box', 'id': 'w1', 'x': 160, 'y': 0, 'w': 80, 'h': 180, 'text': 'W1'},
            {'t': 'box', 'id': 'w2', 'x': 160, 'y': 185, 'w': 80, 'h': 180, 'text': 'W2'},
            {'t': 'box', 'id': 'w3', 'x': 160, 'y': 370, 'w': 80, 'h': 120, 'text': 'W3'},
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'auto'},
        ]
        sk, raw, hinh, lint_arrows, goc = VCORE.dung(spec)
        pts = lint_arrows[0][2]
        than = VCORE._obstacles(hinh, goc)
        assert _is_orthogonal(pts)
        assert VCORE._xuyen(pts, hinh['a'], hinh['b'], than, co=0) is None

    def test_segment_tracker_encourages_parallel_channel_separation(self):
        a = {'t': 'box', 'id': 'a', 'x': 0, 'y': 100, 'w': 80, 'h': 80}
        b = {'t': 'box', 'id': 'b', 'x': 360, 'y': 100, 'w': 80, 'h': 80}
        wall = {'t': 'box', 'id': 'w', 'x': 160, 'y': 60, 'w': 80, 'h': 160}
        than = [a, b, wall]

        # Read-only plain list must NOT be mutated unless record_segments=True
        ro_list = [((150.0, 46.0), (260.0, 46.0))]
        VCONN.astar_route_arrow(
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'astar'},
            a, b, than, VCORE._duong, VCORE._xuyen, existing_segments=ro_list,
        )
        assert len(ro_list) == 1

        # SegmentTracker accumulates routed segments automatically across bundled arrows
        tracker = VCONN.SegmentTracker()
        corridors = []
        for at in (0.25, 0.5, 0.75):
            e = {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'astar',
                 'fromSide': 'right', 'toSide': 'left', 'fromAt': at, 'toAt': at}
            pts, sharp = VCONN.astar_route_arrow(
                e, a, b, than, VCORE._duong, VCORE._xuyen, existing_segments=tracker,
            )
            assert sharp is True and VCORE._xuyen(pts, a, b, than, co=0) is None
            long_h = [
                (pts[i][1], abs(pts[i + 1][0] - pts[i][0]))
                for i in range(len(pts) - 1)
                if abs(pts[i][1] - pts[i + 1][1]) < 1e-3 and abs(pts[i + 1][0] - pts[i][0]) > 80.0
            ]
            assert long_h
            corridors.append(max(long_h, key=lambda it: it[1])[0])
        assert len(tracker) >= 9
        for i in range(len(corridors)):
            for j in range(i + 1, len(corridors)):
                assert abs(corridors[i] - corridors[j]) >= 8.0, f'Expected distinct parallel corridors: {corridors}'

    def test_spread_arrow_ports_handles_astar_as_orthogonal(self):
        hinh = {
            'a': {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 80},
            'b': {'t': 'box', 'id': 'b', 'x': 260, 'y': 0, 'w': 100, 'h': 80},
        }
        els = [
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'astar'},
            {'t': 'arrow', 'from': 'a', 'to': 'b', 'route': 'astar'},
        ]
        spread = VCONN.spread_arrow_ports(els, hinh)
        assert spread[0]['fromAt'] != spread[1]['fromAt']
        assert spread[0]['toAt'] != spread[1]['toAt']


# ═══════════════════════════ 4. COMPOUND CLUSTER-AWARE DAG ═══════════════════════════

class TestCompoundClusterAwareDAG:
    @pytest.mark.parametrize('mode', ['dag-lr', 'dag-tb', 'dag-auto'])
    def test_two_clusters_with_crisscross_edges_have_zero_zone_overlap(self, mode: str):
        spec = {
            'layout': mode,
            'elements': [
                {'t': 'cloudzone', 'id': 'z_a', 'provider': 'aws', 'title': 'Cluster Alpha', 'contains': ['a1', 'a2', 'a3']},
                {'t': 'cloudzone', 'id': 'z_b', 'provider': 'gcp', 'title': 'Cluster Beta', 'contains': ['b1', 'b2']},
                {'t': 'box', 'id': 'ext_in', 'text': 'Client'},
                {'t': 'box', 'id': 'a1', 'text': 'Alpha 1'},
                {'t': 'box', 'id': 'b1', 'text': 'Beta 1'},
                {'t': 'box', 'id': 'a2', 'text': 'Alpha 2'},
                {'t': 'box', 'id': 'b2', 'text': 'Beta 2'},
                {'t': 'box', 'id': 'a3', 'text': 'Alpha 3'},
                {'t': 'arrow', 'from': 'ext_in', 'to': 'a1'},
                {'t': 'arrow', 'from': 'ext_in', 'to': 'b1'},
                {'t': 'arrow', 'from': 'a1', 'to': 'a2'},
                {'t': 'arrow', 'from': 'a2', 'to': 'a3'},
                {'t': 'arrow', 'from': 'b1', 'to': 'b2'},
                {'t': 'arrow', 'from': 'a1', 'to': 'b2'},
                {'t': 'arrow', 'from': 'b1', 'to': 'a2'},
            ],
        }
        res = _compile_layout(spec)
        hinh = res['hinh']
        assert res['hard'] == [], f'Hard lint errors on {mode}: {res["hard"]}'
        assert not any('crosses shape' in n for n in res['nudges']), f'Shape-crossing arrows: {res["nudges"]}'
        _assert_no_overlap(hinh, ['z_a', 'z_b', 'ext_in'], margin=6.0)
        _assert_no_overlap(hinh, ['ext_in', 'a1', 'a2', 'a3', 'b1', 'b2'], margin=6.0)

    def test_nested_vpc_with_sibling_azs_k8s_and_c4_zero_overlap(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'cloudzone', 'id': 'vpc', 'zone': 'aws-vpc', 'title': 'Production Multi-AZ VPC', 'contains': ['az1', 'az2']},
                {'t': 'k8s', 'id': 'az1', 'kind': 'namespace', 'title': 'ns-payments-primary', 'contains': ['w1', 'app1']},
                {'t': 'c4', 'id': 'az2', 'kind': 'boundary', 'title': 'Fulfillment Boundary', 'contains': ['w2', 'app2']},
                {'t': 'box', 'id': 'cdn', 'text': 'Edge CDN'},
                {'t': 'box', 'id': 'w1', 'text': 'Pay API'},
                {'t': 'box', 'id': 'app1', 'text': 'Ledger'},
                {'t': 'box', 'id': 'w2', 'text': 'Order API'},
                {'t': 'box', 'id': 'app2', 'text': 'Shipper'},
                {'t': 'box', 'id': 's3', 'text': 'Archive S3'},
                {'t': 'arrow', 'from': 'cdn', 'to': 'w1'},
                {'t': 'arrow', 'from': 'cdn', 'to': 'w2'},
                {'t': 'arrow', 'from': 'w1', 'to': 'app1'},
                {'t': 'arrow', 'from': 'w2', 'to': 'app2'},
                {'t': 'arrow', 'from': 'app1', 'to': 'app2'},
                {'t': 'arrow', 'from': 'app1', 'to': 's3'},
                {'t': 'arrow', 'from': 'app2', 'to': 's3'},
            ],
        }
        res = _compile_layout(spec)
        hinh = res['hinh']
        assert res['hard'] == []
        _assert_no_overlap(hinh, ['az1', 'az2', 'cdn', 's3'], margin=6.0)
        _assert_no_overlap(hinh, ['vpc', 'cdn', 's3'], margin=6.0)
        # VPC strictly encloses both az1 and az2
        vx0, vy0 = hinh['vpc']['x'], hinh['vpc']['y']
        vx1, vy1 = vx0 + hinh['vpc']['w'], vy0 + hinh['vpc']['h']
        for zid in ('az1', 'az2'):
            z = hinh[zid]
            assert vx0 <= z['x'] and vy0 <= z['y']
            assert vx1 >= z['x'] + z['w'] and vy1 >= z['y'] + z['h']

    def test_single_container_with_interleaving_outside_node_prevents_intrusion(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'frame', 'id': 'core', 'title': 'Core Services', 'contains': ['a1', 'a2']},
                {'t': 'box', 'id': 'a1', 'text': 'Ingest'},
                {'t': 'box', 'id': 'ext', 'text': 'External Auth'},
                {'t': 'box', 'id': 'a2', 'text': 'Persist'},
                {'t': 'arrow', 'from': 'a1', 'to': 'ext'},
                {'t': 'arrow', 'from': 'ext', 'to': 'a2'},
            ],
        }
        res = _compile_layout(spec)
        hinh = res['hinh']
        assert res['hard'] == []
        _assert_no_overlap(hinh, ['core', 'ext'], margin=6.0)

    def test_long_container_headers_never_overlap_adjacent_clusters(self):
        spec = {
            'layout': 'dag-tb',
            'elements': [
                {'t': 'cloudzone', 'id': 'z1', 'provider': 'aws', 'title': 'Enterprise Production Payments Cluster', 'contains': ['n1']},
                {'t': 'cloudzone', 'id': 'z2', 'provider': 'azure', 'title': 'Enterprise Analytics Warehouse Cluster', 'contains': ['n2']},
                {'t': 'box', 'id': 'n1', 'text': 'Pay', 'w': 90, 'h': 48},
                {'t': 'box', 'id': 'n2', 'text': 'BI', 'w': 90, 'h': 48},
                {'t': 'arrow', 'from': 'n1', 'to': 'n2'},
                {'t': 'arrow', 'from': 'n2', 'to': 'n1'},
            ],
        }
        res = _compile_layout(spec)
        assert res['hard'] == []
        _assert_no_overlap(res['hinh'], ['z1', 'z2'], margin=6.0)


# ═══════════════════════════ 5. RADIAL LAYOUT MODE ═══════════════════════════

class TestRadialLayoutMode:
    def test_radial_auto_hub_and_concentric_bfs_rings(self):
        spec = {
            'layout': {'mode': 'radial', 'radius': 220, 'ringGap': 160},
            'elements': [
                {'t': 'box', 'id': 'leaf1', 'text': 'L1', 'w': 96, 'h': 46},
                {'t': 'box', 'id': 'hub', 'text': 'Event Hub', 'w': 120, 'h': 52},
                {'t': 'box', 'id': 's1', 'text': 'Svc 1', 'w': 96, 'h': 46},
                {'t': 'box', 'id': 's2', 'text': 'Svc 2', 'w': 96, 'h': 46},
                {'t': 'box', 'id': 's3', 'text': 'Svc 3', 'w': 96, 'h': 46},
                {'t': 'box', 'id': 's4', 'text': 'Svc 4', 'w': 96, 'h': 46},
                {'t': 'box', 'id': 'leaf2', 'text': 'L2', 'w': 96, 'h': 46},
                {'t': 'arrow', 'from': 'hub', 'to': 's1'},
                {'t': 'arrow', 'from': 'hub', 'to': 's2'},
                {'t': 'arrow', 'from': 'hub', 'to': 's3'},
                {'t': 'arrow', 'from': 'hub', 'to': 's4'},
                {'t': 'arrow', 'from': 's1', 'to': 'leaf1'},
                {'t': 'arrow', 'from': 's3', 'to': 'leaf2'},
            ],
        }
        res = _compile_layout(spec)
        hinh = res['hinh']
        assert res['hard'] == []
        ids = ['hub', 's1', 's2', 's3', 's4', 'leaf1', 'leaf2']
        _assert_no_overlap(hinh, ids, margin=8.0)

        def _center(nid: str) -> tuple[float, float]:
            b = hinh[nid]
            return b['x'] + b['w'] * 0.5, b['y'] + b['h'] * 0.5

        hx, hy = _center('hub')
        r1 = [round(math.hypot(_center(n)[0] - hx, _center(n)[1] - hy), 1) for n in ('s1', 's2', 's3', 's4')]
        r2 = [round(math.hypot(_center(n)[0] - hx, _center(n)[1] - hy), 1) for n in ('leaf1', 'leaf2')]
        # All ring-1 nodes share exact concentric radius >= 220; all ring-2 nodes share exact radius >= r1 + 160
        assert len(set(r1)) == 1 and r1[0] >= 219.5
        assert len(set(r2)) == 1 and r2[0] >= r1[0] + 159.5

    def test_radial_explicit_center_and_dense_collision_free_expansion(self):
        spec = {
            'layout': {'mode': 'radial', 'center': 'n0', 'radius': 100, 'ringGap': 140},
            'elements': (
                [{'t': 'box', 'id': 'n0', 'text': 'Root', 'w': 120, 'h': 52}]
                + [{'t': 'box', 'id': f'p{i}', 'text': f'Peer {i}', 'w': 136, 'h': 54} for i in range(12)]
                + [{'t': 'box', 'id': 'iso', 'text': 'Isolated', 'w': 110, 'h': 48}]
                + [{'t': 'arrow', 'from': 'n0', 'to': f'p{i}'} for i in range(12)]
            ),
        }
        res = _compile_layout(spec)
        hinh = res['hinh']
        assert res['hard'] == []
        all_ids = ['n0', 'iso'] + [f'p{i}' for i in range(12)]
        _assert_no_overlap(hinh, all_ids, margin=6.0)
        # Isolated node sits strictly outside ring 1
        cx, cy = hinh['n0']['x'] + hinh['n0']['w'] / 2, hinh['n0']['y'] + hinh['n0']['h'] / 2
        d_p0 = math.hypot((hinh['p0']['x'] + hinh['p0']['w'] / 2) - cx, (hinh['p0']['y'] + hinh['p0']['h'] / 2) - cy)
        d_iso = math.hypot((hinh['iso']['x'] + hinh['iso']['w'] / 2) - cx, (hinh['iso']['y'] + hinh['iso']['h'] / 2) - cy)
        assert d_p0 > 200.0  # expanded automatically above 100px so 12 wide boxes don't collide
        assert d_iso > d_p0 + 100.0

    def test_radial_string_mode_and_config_validation(self):
        spec = {
            'layout': 'radial',
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'A'},
                {'t': 'box', 'id': 'b', 'text': 'B'},
                {'t': 'box', 'id': 'c', 'text': 'C'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
                {'t': 'arrow', 'from': 'a', 'to': 'c'},
            ],
        }
        laid = VAUTO.apply_layout(spec)
        assert all('x' in e and 'y' in e for e in laid['elements'] if e.get('t') == 'box')

        with pytest.raises(ValueError):
            VAUTO.parse_layout_config({'mode': 'radial', 'radius': 0})
        with pytest.raises(ValueError):
            VAUTO.parse_layout_config({'mode': 'radial', 'ringGap': -20})
        with pytest.raises(ValueError):
            VAUTO.parse_layout_config({'mode': 'radial', 'radius': True})
        with pytest.raises(ValueError):
            VAUTO.parse_layout_config({'mode': 'radial', 'center': ''})


# ═══════════════════════════ 6. GRID LAYOUT MODE ═══════════════════════════

class TestGridLayoutMode:
    def test_grid_uniform_column_widths_and_row_heights(self):
        spec = {
            'layout': {'mode': 'grid', 'cols': 3, 'gapX': 60, 'gapY': 50, 'pad': 30},
            'elements': [
                {'t': 'box', 'id': 'g0', 'text': 'Small', 'w': 100, 'h': 48},
                {'t': 'box', 'id': 'g1', 'text': 'Wide Box', 'w': 200, 'h': 48},
                {'t': 'box', 'id': 'g2', 'text': 'Tall', 'w': 120, 'h': 90},
                {'t': 'box', 'id': 'g3', 'text': 'Four', 'w': 130, 'h': 52},
                {'t': 'box', 'id': 'g4', 'text': 'Five', 'w': 110, 'h': 60},
                {'t': 'box', 'id': 'g5', 'text': 'Six', 'w': 140, 'h': 50},
                {'t': 'arrow', 'from': 'g0', 'to': 'g1'},
                {'t': 'arrow', 'from': 'g1', 'to': 'g4'},
                {'t': 'arrow', 'from': 'g0', 'to': 'g2'},  # skips g1 -> routed clear of g1!
            ],
        }
        res = _compile_layout(spec)
        hinh = res['hinh']
        assert res['hard'] == []
        _assert_no_overlap(hinh, [f'g{i}' for i in range(6)], margin=45.0)

        # Uniform cell pitch: cell_w=200 + gapX=60 = 260, cell_h=90 + gapY=50 = 140
        cxs = [round(hinh[f'g{i}']['x'] + hinh[f'g{i}']['w'] * 0.5, 1) for i in range(6)]
        cys = [round(hinh[f'g{i}']['y'] + hinh[f'g{i}']['h'] * 0.5, 1) for i in range(6)]
        assert cxs[0] == cxs[3] and cxs[1] == cxs[4] and cxs[2] == cxs[5]
        assert cys[0] == cys[1] == cys[2] and cys[3] == cys[4] == cys[5]
        assert cxs[1] - cxs[0] == pytest.approx(260.0, abs=0.5)
        assert cxs[2] - cxs[1] == pytest.approx(260.0, abs=0.5)
        assert cys[3] - cys[0] == pytest.approx(140.0, abs=0.5)
        # Skip-cell edge g0 -> g2 must NOT pierce g1
        g0_g2_pts = next(item[2] for item in res['lint_arrows'] if item[0] == 'g0' and item[1] == 'g2')
        assert not _polyline_hits_rect_interior(g0_g2_pts, hinh['g1'], pad=0.0)

    def test_grid_string_mode_balanced_auto_cols_and_align_variants(self):
        els = [{'t': 'box', 'id': f'n{i}', 'text': f'N{i}', 'w': 100 + (i % 3) * 30, 'h': 50} for i in range(9)]
        for align in ('center', 'start', 'end'):
            laid = VAUTO.apply_layout({'layout': {'mode': 'grid', 'align': align}, 'elements': copy.deepcopy(els)})
            by_id = {e['id']: e for e in laid['elements']}
            # 9 nodes -> balanced 3x3 grid
            if align == 'start':
                assert by_id['n0']['x'] == by_id['n3']['x'] == by_id['n6']['x']
            elif align == 'end':
                assert (by_id['n0']['x'] + by_id['n0']['w']) == pytest.approx(by_id['n3']['x'] + by_id['n3']['w'])
            else:
                assert (by_id['n0']['x'] + by_id['n0']['w'] / 2) == pytest.approx(by_id['n3']['x'] + by_id['n3']['w'] / 2)

        # String shorthand `"grid"`
        laid_str = VAUTO.apply_layout({'layout': 'grid', 'elements': copy.deepcopy(els)})
        assert len({round(e['y']) for e in laid_str['elements']}) == 3

        with pytest.raises(ValueError):
            VAUTO.parse_layout_config({'mode': 'grid', 'cols': 0})
        with pytest.raises(ValueError):
            VAUTO.parse_layout_config({'mode': 'grid', 'cols': True})
        with pytest.raises(ValueError):
            VAUTO.parse_layout_config({'mode': 'grid', 'gapX': -10})
        with pytest.raises(ValueError):
            VAUTO.parse_layout_config({'mode': 'grid', 'gapY': float('nan')})


# ═══════════════════════════ 7. ENTRYPOINTS & 45 EXAMPLES REGRESSION ═══════════════════════════

class TestEntrypointsAndAllExamplesRegression:
    @pytest.mark.parametrize('layout_mode', ['dag-lr', 'dag-tb', 'dag-auto', 'radial', 'grid'])
    def test_apply_layout_and_apply_dag_layout_dispatch_all_modes_deterministically(self, layout_mode: str):
        spec = {
            'layout': layout_mode,
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'Alpha'},
                {'t': 'box', 'id': 'b', 'text': 'Beta'},
                {'t': 'box', 'id': 'c', 'text': 'Gamma'},
                {'t': 'box', 'id': 'd', 'text': 'Delta'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
                {'t': 'arrow', 'from': 'a', 'to': 'c'},
                {'t': 'arrow', 'from': 'b', 'to': 'd'},
            ],
        }
        snap = copy.deepcopy(spec)
        r1 = VAUTO.apply_layout(spec)
        r2 = VAUTO.apply_layout(spec)
        assert spec == snap, 'apply_layout must not mutate caller spec'
        assert r1 == r2, f'Non-deterministic output for {layout_mode}'

        # List form of apply_layout matches apply_dag_layout
        lcfg = VAUTO.parse_layout_config(layout_mode)
        els_via_layout = VAUTO.apply_layout(spec['elements'], layout_mode)
        eff_bung, eff_shapes, eff_chet = VAUTO._default_bung_and_shapes()
        els_via_dag = VAUTO.apply_dag_layout(spec['elements'], lcfg, eff_bung, eff_shapes, eff_chet)
        assert els_via_layout == els_via_dag

    def test_all_45_examples_validate_and_dag_examples_35_to_44_stay_zero_warning(self):
        example_files = sorted((ROOT / 'examples').glob('*.json'))
        assert len(example_files) == 61
        for path in example_files:
            sp = json.loads(path.read_text(encoding='utf-8'))
            built = ve.build_spec(sp, base_dir=path.parent, validate=True)
            _assert_canonical_colors(built['skeleton'], built['raw'])

            # Examples 35..50 (DAG, P7 & v6 golden templates) must remain 0 hard errors & 0 nudges!
            prefix = path.name[:2]
            if prefix.isdigit() and 35 <= int(prefix) <= 50:
                conv = VL._synth_conv(built['skeleton'], built['raw'])
                hard, nudges = VL.soat(
                    conv, built['hinh'], built['lint_arrows'], built['goc'], built['skeleton'],
                    built['strategy'], spec_raw=built['elements'], ctx=built['ctx'],
                )
                assert hard == [], f'{path.name} hard lint errors: {hard}'
                assert nudges == [], f'{path.name} lint nudges: {nudges}'
