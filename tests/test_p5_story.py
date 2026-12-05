"""Comprehensive tests for Phase P5 Item #8: Step-by-Step Storytelling & Pure-CSS Animated SVG (`scripts/ve_story.py`).

Covers:
  1. `extract_steps` across all 4 priority tiers:
     - Explicit top-level `steps` array (`title`, `show`, `highlight`, `dim`, `hide`, `replace`)
     - Per-element `step` (int & list[int]), plus ignoring `sequence.step` pixel row spacing
     - Circled numbers (`① ② ③`) and `[1]` / `(1)` / `1.` label prefixes (plus enclosing frames)
     - Topological wave fallback on unnumbered flows, cyclic graphs, and `max_waves` capping
  2. `build_step_specs`:
     - Identical locked canvas bounds across all steps (manual, `dag-lr`, `dag-tb`, relative + `contains` frames)
     - `dim_future=True` (muted + dashed silhouette) vs `dim_future=False` (hidden future, zero dangling arrows)
     - Every emitted step spec passes `ve_schema.validate_spec(..., strict_keys=True)` and `ve.dung()`
  3. `animate_svg` across all 3 modes (`flow`, `pulse`, `steps`):
     - Valid XML (`ET.fromstring`)
     - Contains `@keyframes`, `@media (prefers-reduced-motion: no-preference)`, and `prefers-reduced-motion: reduce`
     - Zero `<script>` tags or JS event handlers
     - Passes `engine.theme.audit()` with 0 violations
     - Preserves arrowheads intact in `flow` mode, idempotent on repeat calls, preserves standalone token `<style>`
  4. `build_steps_html`:
     - Safe XSS escaping for `<script>` in titles & subtitles
     - Keyboard navigation (`ArrowLeft`/`ArrowRight`/Space), Light/Dark toggle, progress bar, zero external CDNs
  5. Real Chromium E2E (`@pytest.mark.slow`) rendering a 3-step deck + animated SVGs from
     `examples/01-request-flow.json`, confirming identical PNG pixel dimensions across steps and
     0 `theme.audit()` violations across all 3 animation modes.
"""
from __future__ import annotations

import copy
import pathlib
import re
import struct
import sys
import xml.etree.ElementTree as ET

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT / 'scripts'), str(ROOT / 'engine')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_core as vc  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_story as vst  # noqa: E402

EXAMPLES = ROOT / 'examples'

# Realistic Excalidraw-shaped SVG (matches `ve_render.py` output structure) for fast unit tests
_SAMPLE_EXCA_SVG = (
    '<svg viewBox="0 0 600 240" xmlns="http://www.w3.org/2000/svg" class="dg">'
    '<metadata></metadata>'
    '<defs></defs>'
    '<g stroke-linecap="round" transform="translate(20 60) rotate(0 60 30)">'
    '<path d="M0 0 L120 0 L120 60 L0 60 Z" stroke="none" fill="var(--fill-soft)"></path>'
    '<path d="M0 0 L120 0 L120 60 L0 60 Z" stroke="var(--ink)" stroke-width="2" fill="none"></path>'
    '</g>'
    '<g><text x="80" y="94" fill="var(--ink)" font-size="18">Client</text></g>'
    '<g stroke-linecap="round" transform="translate(240 60) rotate(0 60 30)">'
    '<path d="M0 0 L120 0 L120 60 L0 60 Z" stroke="none" fill="var(--fill-l4)"></path>'
    '<path d="M0 0 L120 0 L120 60 L0 60 Z" stroke="var(--l4)" stroke-width="2" fill="none"></path>'
    '</g>'
    '<g><text x="300" y="94" fill="var(--l4)" font-size="18">API</text></g>'
    '<g stroke-linecap="round" transform="translate(460 60) rotate(0 60 30)">'
    '<path d="M0 0 L120 0 L120 60 L0 60 Z" stroke="none" fill="var(--fill-node)"></path>'
    '<path d="M0 0 L120 0 L120 60 L0 60 Z" stroke="var(--node)" stroke-width="2" fill="none"></path>'
    '</g>'
    '<g><text x="520" y="94" fill="var(--node)" font-size="18">DB</text></g>'
    # Solid Excalidraw arrow (shaft + 2 arrowhead wings)
    '<g stroke-linecap="round">'
    '<g transform="translate(146 90) rotate(0 44 0)">'
    '<path d="M0 0 L88 0" stroke="var(--hot)" stroke-width="2" fill="none"></path>'
    '</g>'
    '<g transform="translate(146 90) rotate(0 44 0)">'
    '<path d="M74 7 L88 0" stroke="var(--hot)" stroke-width="2" fill="none"></path>'
    '</g>'
    '<g transform="translate(146 90) rotate(0 44 0)">'
    '<path d="M74 -7 L88 0" stroke="var(--hot)" stroke-width="2" fill="none"></path>'
    '</g>'
    '</g>'
    '<g><text x="190" y="76" fill="var(--hot)" font-size="16">'
    '<tspan font-family="Nunito" font-weight="600">1</tspan><tspan>. Request</tspan></text></g>'
    # Dashed Excalidraw arrow (shaft + 2 arrowhead wings)
    '<g stroke-linecap="round">'
    '<g transform="translate(366 90) rotate(0 44 0)">'
    '<path d="M0 0 L88 0" stroke="var(--hot)" stroke-width="2" fill="none" stroke-dasharray="8 10"></path>'
    '</g>'
    '<g transform="translate(366 90) rotate(0 44 0)">'
    '<path d="M74 7 L88 0" stroke="var(--hot)" stroke-width="2" fill="none"></path>'
    '</g>'
    '<g transform="translate(366 90) rotate(0 44 0)">'
    '<path d="M74 -7 L88 0" stroke="var(--hot)" stroke-width="2" fill="none"></path>'
    '</g>'
    '</g>'
    '<g><text x="410" y="76" fill="var(--hot)" font-size="16">'
    '<tspan font-family="Nunito" font-weight="600">2</tspan><tspan>. Query</tspan></text></g>'
    '</svg>'
)


def _png_wh(path: pathlib.Path) -> tuple[int, int]:
    raw = path.read_bytes()
    assert raw[:8] == b'\x89PNG\r\n\x1a\n', f'{path.name} is not a valid PNG'
    return struct.unpack('>II', raw[16:24])


def _assert_no_js(svg_text: str) -> None:
    low = svg_text.lower()
    assert '<script' not in low
    assert 'javascript:' not in low
    assert not re.search(r'\bon[a-z]+\s*=', low)


# ═══════════════════════════ 1. STEP DETECTION ═══════════════════════════
class TestExtractSteps:
    def test_priority1_explicit_top_level_steps_array(self):
        spec = {
            'title': 'Auth Flow',
            'steps': [
                {'title': 'User hits gateway', 'show': ['u', 'gw'], 'highlight': ['u', 'gw']},
                {'title': 'Gateway calls Auth', 'show': ['auth'], 'highlight': ['auth'], 'dim': ['u']},
                {'title': 'Token minted from DB', 'show': ['db'], 'highlight': ['db'], 'dim': ['u', 'gw']},
            ],
            'elements': [
                {'t': 'frame', 'id': 'vpc', 'title': 'VPC', 'contains': ['gw', 'auth', 'db']},
                {'t': 'box', 'id': 'u', 'x': 0, 'y': 60, 'w': 100, 'h': 56, 'text': 'User'},
                {'t': 'box', 'id': 'gw', 'x': 180, 'y': 60, 'w': 100, 'h': 56, 'text': 'Gateway'},
                {'t': 'box', 'id': 'auth', 'x': 360, 'y': 60, 'w': 100, 'h': 56, 'text': 'Auth'},
                {'t': 'box', 'id': 'db', 'x': 540, 'y': 60, 'w': 100, 'h': 56, 'text': 'DB'},
                {'t': 'arrow', 'from': 'u', 'to': 'gw', 'text': 'POST /login'},
                {'t': 'arrow', 'from': 'gw', 'to': 'auth', 'text': 'verify'},
                {'t': 'arrow', 'from': 'auth', 'to': 'db', 'text': 'lookup'},
            ],
        }
        plans = vst.extract_steps(spec)
        assert len(plans) == 3
        assert all(p.source == 'explicit-steps' for p in plans)
        assert [p.title for p in plans] == ['User hits gateway', 'Gateway calls Auth', 'Token minted from DB']
        # Step 1 auto-includes VPC frame (wraps gw) and arrow u -> gw
        assert {'u', 'gw', 'vpc'} <= set(plans[0].show)
        assert 'auth' not in plans[0].show
        assert 'db' not in plans[0].show
        # Step 2 is cumulative, dims `u`, highlights `auth`
        assert {'u', 'gw', 'auth', 'vpc'} <= set(plans[1].show)
        assert plans[1].dim == ['u']
        assert plans[1].highlight == ['auth']
        # Step 3 shows all nodes & dims `u`, `gw`
        assert {'u', 'gw', 'auth', 'db', 'vpc'} <= set(plans[2].show)
        assert plans[2].dim == ['u', 'gw']

    def test_priority2_per_element_step_scalar_and_list(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'client', 'x': 0, 'y': 40, 'w': 110, 'h': 56, 'text': 'Client', 'step': [1, 3]},
                {'t': 'box', 'id': 'api', 'x': 200, 'y': 40, 'w': 110, 'h': 56, 'text': 'API', 'step': 1},
                {'t': 'box', 'id': 'worker', 'x': 400, 'y': 40, 'w': 110, 'h': 56, 'text': 'Worker', 'step': 2},
                {'t': 'arrow', 'id': 'a1', 'from': 'client', 'to': 'api', 'text': 'enqueue', 'step': 1},
                {'t': 'arrow', 'id': 'a2', 'from': 'api', 'to': 'worker', 'text': 'process', 'step': 2},
                {'t': 'arrow', 'id': 'a3', 'from': 'worker', 'to': 'client', 'text': 'webhook', 'step': 3},
            ],
        }
        plans = vst.extract_steps(spec)
        assert len(plans) == 3
        assert all(p.source == 'element-step' for p in plans)
        assert {'client', 'api', 'a1'} == set(plans[0].show)
        assert 'client' in plans[0].highlight
        assert {'client', 'api', 'worker', 'a1', 'a2'} == set(plans[1].show)
        assert 'client' not in plans[1].highlight
        # `step: [1, 3]` re-highlights `client` in step 3
        assert 'client' in plans[2].highlight
        assert 'a3' in plans[2].highlight

    def test_priority2_ignores_sequence_row_spacing_step(self):
        spec = {
            'elements': [
                {
                    't': 'sequence', 'x': 0, 'y': 0, 'gap': 180, 'step': 48,
                    'actors': [{'id': 'a', 'label': 'A'}, {'id': 'b', 'label': 'B'}],
                    'messages': [{'from': 'a', 'to': 'b', 'text': 'ping'}],
                },
            ],
        }
        plans = vst.extract_steps(spec)
        assert len(plans) == 1
        assert plans[0].source == 'topological'  # NOT 'element-step' with step 48!

    def test_priority2_real_example_event_mesh_with_fanout_step(self):
        plans = vst.extract_steps(EXAMPLES / '32-event-mesh-pipeline.json')
        assert len(plans) == 3
        assert plans[0].source == 'element-step'
        assert 'fraud' in plans[1].title  # picked up from fanout branch labels

    def test_priority3_circled_unicode_numbers_and_enclosing_frames(self):
        spec = {
            'elements': [
                {'t': 'frame', 'id': 'zone_be', 'title': 'Backend', 'x': 170, 'y': 0, 'w': 420, 'h': 150},
                {'t': 'box', 'id': 'web', 'x': 0, 'y': 40, 'w': 110, 'h': 56, 'text': 'Browser'},
                {'t': 'box', 'id': 'svc', 'x': 200, 'y': 40, 'w': 120, 'h': 56, 'text': 'Service'},
                {'t': 'box', 'id': 'db', 'x': 420, 'y': 40, 'w': 120, 'h': 56, 'text': 'Database'},
                {'t': 'arrow', 'id': 'e1', 'from': 'web', 'to': 'svc', 'text': '① Send order'},
                {'t': 'arrow', 'id': 'e2', 'from': 'svc', 'to': 'db', 'text': '② Persist row'},
                {'t': 'arrow', 'id': 'e3', 'from': 'svc', 'to': 'web', 'text': '③ Return 201', 'bend': 40},
            ],
        }
        plans = vst.extract_steps(spec)
        assert len(plans) == 3
        assert all(p.source == 'numbered' for p in plans)
        assert plans[0].title == 'Send order'
        assert plans[1].title == 'Persist row'
        assert plans[2].title == 'Return 201'
        # Enclosing frame `zone_be` geometrically contains `svc` so it enters in step 1
        assert {'web', 'svc', 'e1', 'zone_be'} == set(plans[0].show)
        assert 'db' not in plans[0].show
        assert 'db' in plans[1].show and 'e2' in plans[1].show
        assert 'e3' in plans[2].show

    def test_priority3_bracket_and_paren_prefixes(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': '[1] Ingest'},
                {'t': 'box', 'id': 'b', 'x': 180, 'y': 0, 'w': 100, 'h': 50, 'text': '(2) Transform'},
                {'t': 'box', 'id': 'c', 'x': 360, 'y': 0, 'w': 100, 'h': 50, 'text': '[3] Load'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
                {'t': 'arrow', 'from': 'b', 'to': 'c'},
            ],
        }
        plans = vst.extract_steps(spec)
        assert len(plans) == 3
        assert plans[0].source == 'numbered'
        assert [p.title for p in plans] == ['Ingest', 'Transform', 'Load']

    def test_priority3_real_example_01_request_flow(self):
        plans = vst.extract_steps(EXAMPLES / '01-request-flow.json')
        assert len(plans) == 3
        assert plans[0].source == 'numbered'
        assert [p.title for p in plans] == ['POST /orders', 'INSERT', 'publish']
        assert {'c', 'gw'} <= set(plans[0].show)
        assert 'pg' not in plans[0].show and 'q' not in plans[0].show
        assert {'c', 'gw', 'svc', 'pg'} <= set(plans[1].show)
        assert 'q' not in plans[1].show
        assert {'c', 'gw', 'svc', 'pg', 'q'} <= set(plans[2].show)

    def test_priority4_topological_fallback_unnumbered_dag(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'src', 'x': 0, 'y': 80, 'w': 100, 'h': 50, 'text': 'Client'},
                {'t': 'box', 'id': 'api', 'x': 180, 'y': 80, 'w': 100, 'h': 50, 'text': 'API v2.4.0'},
                {'t': 'box', 'id': 'cache', 'x': 360, 'y': 20, 'w': 100, 'h': 50, 'text': 'Redis'},
                {'t': 'box', 'id': 'db', 'x': 360, 'y': 140, 'w': 100, 'h': 50, 'text': 'Postgres'},
                {'t': 'box', 'id': 'bi', 'x': 540, 'y': 140, 'w': 100, 'h': 50, 'text': 'Warehouse'},
                {'t': 'arrow', 'from': 'src', 'to': 'api', 'text': 'HTTP'},
                {'t': 'arrow', 'from': 'api', 'to': 'cache', 'text': 'GET'},
                {'t': 'arrow', 'from': 'api', 'to': 'db', 'text': 'SQL'},
                {'t': 'arrow', 'from': 'db', 'to': 'bi', 'text': 'CDC'},
            ],
        }
        plans = vst.extract_steps(spec)
        assert len(plans) == 4
        assert all(p.source == 'topological' for p in plans)
        assert 'src' in plans[0].show and 'api' not in plans[0].show
        assert 'api' in plans[1].show and 'db' not in plans[1].show
        assert {'cache', 'db'} <= set(plans[2].show) and 'bi' not in plans[2].show
        assert 'bi' in plans[3].show

    def test_priority4_handles_cycles_and_caps_max_waves(self):
        # 12-node chain with a cycle back-edge from n11 -> n0
        els = [
            {'t': 'box', 'id': f'n{i}', 'x': i * 140, 'y': 0, 'w': 90, 'h': 48, 'text': f'Node {i}'}
            for i in range(12)
        ]
        for i in range(11):
            els.append({'t': 'arrow', 'from': f'n{i}', 'to': f'n{i + 1}'})
        els.append({'t': 'arrow', 'from': 'n11', 'to': 'n0', 'bend': 80})

        plans = vst.extract_steps({'elements': els}, max_waves=8)
        assert len(plans) == 8
        assert plans[0].source == 'topological'
        assert set(plans[-1].show) >= {f'n{i}' for i in range(12)}


# ═══════════════════════════ 2. CUMULATIVE STEP SPEC GENERATION ═══════════════════════════
class TestBuildStepSpecs:
    def _validate_all_steps(self, step_specs: list[vst.StepSpec]) -> None:
        assert len(step_specs) >= 2
        bounds_set = {s.bounds for s in step_specs}
        assert len(bounds_set) == 1, f'Canvas bounds jumped across steps: {bounds_set}'

        # Every step has the identical invisible canvas anchor box at index 0
        first_anchors = [
            (s.spec['elements'][0]['x'], s.spec['elements'][0]['y'],
             s.spec['elements'][0]['w'], s.spec['elements'][0]['h'])
            for s in step_specs
        ]
        assert len(set(first_anchors)) == 1

        for s in step_specs:
            errs, warns = VS.validate_spec(s.spec, vc, strict_keys=True)
            assert errs == [], f'Step {s.step} schema errors: {errs}'
            assert warns == [], f'Step {s.step} schema warnings: {warns}'
            # Must compile cleanly through ve.dung()
            sk, raw, hinh, arrows, goc = ve.dung(
                s.spec['elements'],
                ctx=vc.RenderContext.from_spec(s.spec),
            )
            assert len(sk) > 0
            assert f'Step {s.step} / {s.total}' in s.subtitle

    def test_dim_future_false_vs_true_and_schema_stripping(self):
        spec = {
            'title': 'Pipeline',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 60, 'w': 110, 'h': 56, 'text': 'Ingest', 'color': 'l4', 'fill': 'l4', 'step': 1},
                {'t': 'box', 'id': 'b', 'x': 200, 'y': 60, 'w': 110, 'h': 56, 'text': 'Process', 'color': 'hot', 'fill': 'hot', 'step': [2, 3]},
                {'t': 'box', 'id': 'c', 'x': 400, 'y': 60, 'w': 110, 'h': 56, 'text': 'Store', 'color': 'node', 'fill': 'node', 'step': 3},
                {'t': 'arrow', 'id': 'ab', 'from': 'a', 'to': 'b', 'text': 'stream', 'color': 'l4', 'step': [2, 3]},
                {'t': 'arrow', 'id': 'bc', 'from': 'b', 'to': 'c', 'text': 'write', 'color': 'node', 'step': 3},
            ],
        }
        orig = copy.deepcopy(spec)

        hidden_steps = vst.build_step_specs(spec, dim_future=False)
        dimmed_steps = vst.build_step_specs(spec, dim_future=True)
        assert spec == orig  # never mutates caller's spec dict

        self._validate_all_steps(hidden_steps)
        self._validate_all_steps(dimmed_steps)
        assert hidden_steps[0].bounds == dimmed_steps[0].bounds

        # dim_future=False: step 1 hides b, c, ab, bc
        s1_ids = {e.get('id') for e in hidden_steps[0].spec['elements']}
        assert 'a' in s1_ids
        assert 'b' not in s1_ids and 'c' not in s1_ids and 'ab' not in s1_ids

        # dim_future=True: step 1 keeps b, c, ab, bc as muted/low-opacity/dashed silhouettes
        s1_by_id = {e.get('id'): e for e in dimmed_steps[0].spec['elements'] if e.get('id')}
        assert s1_by_id['a']['color'] == 'l4'
        assert s1_by_id['b']['color'] == 'muted'
        assert s1_by_id['b']['fill'] == 'soft'
        assert s1_by_id['b']['opacity'] <= 40
        assert s1_by_id['ab']['color'] == 'muted'
        assert s1_by_id['ab']['dashed'] is True

        # Step 3 restores original colors on `c` and `bc`
        s3_by_id = {e.get('id'): e for e in dimmed_steps[2].spec['elements'] if e.get('id')}
        assert s3_by_id['c']['color'] == 'node'
        assert s3_by_id['bc']['color'] == 'node'

    def test_dag_autolayout_frozen_once_no_node_jump(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'n1', 'text': 'Client'},
                {'t': 'box', 'id': 'n2', 'text': 'Gateway'},
                {'t': 'box', 'id': 'n3', 'text': 'Service'},
                {'t': 'box', 'id': 'n4', 'text': 'Postgres'},
                {'t': 'arrow', 'from': 'n1', 'to': 'n2', 'text': '① req'},
                {'t': 'arrow', 'from': 'n2', 'to': 'n3', 'text': '② route'},
                {'t': 'arrow', 'from': 'n3', 'to': 'n4', 'text': '③ query'},
            ],
        }
        steps = vst.build_step_specs(spec, dim_future=False)
        self._validate_all_steps(steps)

        # `layout` was resolved & removed so subsequent renders cannot shift positions
        assert all('layout' not in s.spec for s in steps)

        # Check exact (x, y) of `n1` and `n2` stay 100% identical from step 1 through step 3
        def _coords(step_spec, nid):
            for e in step_spec.spec['elements']:
                if e.get('id') == nid:
                    return (e['x'], e['y'])
            return None

        assert _coords(steps[0], 'n1') == _coords(steps[1], 'n1') == _coords(steps[2], 'n1')
        assert _coords(steps[0], 'n2') == _coords(steps[1], 'n2') == _coords(steps[2], 'n2')
        assert _coords(steps[1], 'n3') == _coords(steps[2], 'n3')

    def test_relative_layout_and_autofit_frame_frozen_across_steps(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 60, 'w': 110, 'h': 56, 'text': 'Step A', 'step': 1},
                {'t': 'box', 'id': 'b', 'rightOf': 'a', 'gap': 80, 'w': 110, 'h': 56, 'text': 'Step B', 'step': 2},
                {'t': 'frame', 'id': 'grp', 'title': 'Cluster', 'contains': ['a', 'b'], 'color': 'l4'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'step': 2},
            ],
        }
        steps = vst.build_step_specs(spec, dim_future=False)
        self._validate_all_steps(steps)

        # Frame `grp` appears in step 1 with the EXACT same frozen w/h as in step 2 (doesn't resize!)
        f1 = next(e for e in steps[0].spec['elements'] if e.get('id') == 'grp')
        f2 = next(e for e in steps[1].spec['elements'] if e.get('id') == 'grp')
        assert (f1['x'], f1['y'], f1['w'], f1['h']) == (f2['x'], f2['y'], f2['w'], f2['h'])
        assert 'contains' not in f1 and 'contains' not in f2


# ═══════════════════════════ 3. PURE-CSS ANIMATED SVG ═══════════════════════════
class TestAnimateSvg:
    @pytest.mark.parametrize('mode', ['flow', 'pulse', 'steps'])
    def test_all_modes_valid_xml_accessible_zero_js_audit_clean_idempotent(self, mode):
        animated = vst.animate_svg(_SAMPLE_EXCA_SVG, mode=mode, duration_s=2.0)

        # 1. Valid XML
        root = ET.fromstring(animated)
        assert root.tag.endswith('svg')

        # 2. Pure CSS <style id="ve-animate-css"> + @keyframes + reduced-motion media queries
        assert f'id="{vst.ANIMATE_STYLE_ID}"' in animated
        assert '@keyframes' in animated
        assert '@media (prefers-reduced-motion: no-preference)' in animated
        assert '@media (prefers-reduced-motion: reduce)' in animated
        assert 'animation: none !important' in animated
        assert 'opacity: 1 !important' in animated

        # Ensure EVERY `animation:` declaration (other than `animation: none`) sits inside no-preference
        style_el = next(el for el in root.iter() if el.attrib.get('id') == vst.ANIMATE_STYLE_ID)
        css_text = style_el.text or ''
        no_pref_idx = css_text.index('@media (prefers-reduced-motion: no-preference)')
        reduce_idx = css_text.index('@media (prefers-reduced-motion: reduce)')
        before_no_pref = css_text[:no_pref_idx]
        assert 'animation:' not in before_no_pref
        assert 'animation:' in css_text[no_pref_idx:reduce_idx]

        # 3. Zero JavaScript
        _assert_no_js(animated)

        # 4. Zero theme.audit violations
        assert T.audit(animated) == []

        # 5. Idempotent when called twice (no duplicate style blocks, exact same XML)
        animated_twice = vst.animate_svg(animated, mode=mode, duration_s=2.0)
        assert animated_twice == animated
        assert animated_twice.count(f'id="{vst.ANIMATE_STYLE_ID}"') == 1

    def test_flow_mode_animates_arrow_shafts_only_preserving_arrowheads(self):
        animated = vst.animate_svg(_SAMPLE_EXCA_SVG, mode='flow')
        root = ET.fromstring(animated)
        ns = '{http://www.w3.org/2000/svg}'
        arrow_groups = [
            ch for ch in root
            if ch.tag == f'{ns}g' and 'transform' not in ch.attrib and len(ch) == 3
        ]
        assert len(arrow_groups) == 2
        for ag in arrow_groups:
            shaft_paths = list(ag[0])
            head_paths = list(ag[1]) + list(ag[2])
            assert any('ve-anim-flow' in (p.attrib.get('class') or '') for p in shaft_paths)
            # Arrowheads MUST NOT get stroke-dasharray marching class
            assert all('ve-anim-flow' not in (p.attrib.get('class') or '') for p in head_paths)
        # Dashed arrow shaft also receives `.ve-anim-flow-dashed`
        assert 've-anim-flow-dashed' in (arrow_groups[1][0][0].attrib.get('class') or '')

    def test_steps_mode_staggers_delays_and_detects_step_count(self):
        # Auto-detects 2 steps from `1. Request` & `2. Query` inside tspans
        auto_svg = vst.animate_svg(_SAMPLE_EXCA_SVG, mode='steps')
        assert 've-anim-step-1' in auto_svg
        assert 've-anim-step-2' in auto_svg
        assert 'animation-delay:' in auto_svg

        # Explicit step_count=4 generates 4 staggered classes
        four_svg = vst.animate_svg(_SAMPLE_EXCA_SVG, mode='steps', step_count=4)
        for k in range(1, 5):
            assert f'.ve-anim-step-{k}' in four_svg

    def test_mode_switch_and_comment_cleanup_and_standalone_style_preserved(self):
        with_standalone = _SAMPLE_EXCA_SVG.replace(
            '<metadata></metadata>',
            '<style>svg[data-ve-fig]{--ink:#111A2B}</style><!-- ve-animate-style --><metadata></metadata>',
        )
        flow_svg = vst.animate_svg(with_standalone, mode='flow')
        pulse_svg = vst.animate_svg(flow_svg, mode='pulse')
        # Standalone style preserved, ve-animate comment cleaned, no stale ve-anim-flow class on elements
        assert 'svg[data-ve-fig]' in pulse_svg
        assert '<!-- ve-animate-style -->' not in pulse_svg
        assert pulse_svg.count(f'id="{vst.ANIMATE_STYLE_ID}"') == 1
        root = ET.fromstring(pulse_svg)
        for el in root.iter():
            assert 've-anim-flow' not in (el.attrib.get('class') or '').split()

    def test_fallback_for_simple_non_excalidraw_svg(self):
        simple = '<svg viewBox="0 0 100 40"><path d="M5 20 L95 20" stroke="var(--l4)" fill="none"/></svg>'
        out = vst.animate_svg(simple, mode='flow')
        ET.fromstring(out)
        assert 've-anim-flow' in out
        assert T.audit(out) == []

    def test_invalid_arguments_raise_value_error(self):
        with pytest.raises(ValueError, match='animate mode'):
            vst.animate_svg(_SAMPLE_EXCA_SVG, mode='bounce')
        with pytest.raises(ValueError, match='duration_s'):
            vst.animate_svg(_SAMPLE_EXCA_SVG, duration_s=-1)
        with pytest.raises(ValueError, match='Invalid SVG XML'):
            vst.animate_svg('<svg><unclosed></svg>')


# ═══════════════════════════ 4. SELF-CONTAINED HTML SLIDE DECK ═══════════════════════════
class TestStepsHtmlDeck:
    def test_html_deck_escapes_xss_and_embeds_navigation_and_controls(self):
        malicious_title = 'Arch <script>alert("xss")</script> & "Quotes"'
        malicious_sub = 'Step 1 / 2 — <img src=x onerror=alert(1)>'
        slides = [
            {'step': 1, 'title': '<script>evil()</script>', 'subtitle': malicious_sub, 'svg': _SAMPLE_EXCA_SVG},
            {'step': 2, 'title': 'Safe Step', 'subtitle': 'Step 2 / 2 — Safe Step', 'svg': _SAMPLE_EXCA_SVG},
        ]
        html_doc = vst.build_steps_html(slides, title=malicious_title, inline_fonts=False)

        # Strict XSS safety: raw payloads MUST be HTML-escaped
        assert '<script>alert("xss")</script>' not in html_doc
        assert '<script>evil()</script>' not in html_doc
        assert '<img src=x onerror=alert(1)>' not in html_doc
        assert '&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;' in html_doc
        assert '&lt;img src=x onerror=alert(1)&gt;' in html_doc

        # Navigation, Light/Dark toggle, progress bar, zero external CDN dependencies
        assert 'ArrowRight' in html_doc and 'ArrowLeft' in html_doc and "' '" in html_doc
        assert 'data-theme' in html_doc and 'toggleTheme' in html_doc
        assert 've-progress-fill' in html_doc and 'role="progressbar"' in html_doc
        assert '<link ' not in html_doc and '<script src=' not in html_doc and '@import' not in html_doc
        assert 'https://' not in html_doc
        non_ns_http = html_doc.replace('xmlns="http://www.w3.org/2000/svg"', '')
        assert 'http://' not in non_ns_http

        # Per-slide SVG ID prefixing keeps duplicate slide IDs distinct
        assert 'class="ve-slide is-active"' in html_doc
        assert html_doc.count('class="ve-slide') == 2


# ═══════════════════════════ 5. FAST BATCH WIRING & REAL CHROMIUM E2E ═══════════════════════════
class TestRenderSteps:
    def test_render_steps_reuses_single_pages_handle_without_launching_browser(self, tmp_path, monkeypatch):
        spec = {
            'title': 'Mock Flow',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'text': 'A', 'step': 1},
                {'t': 'box', 'id': 'b', 'x': 180, 'y': 0, 'w': 100, 'h': 50, 'text': 'B', 'step': 2},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'step': 2},
            ],
        }
        seen_pages = []
        sentinel_pages = (object(), object(), object())

        def _fake_render_spec(step_spec, out_dir, *, name='figure', _pages=None, **kw):
            seen_pages.append((name, _pages))
            out_p = pathlib.Path(out_dir)
            out_p.mkdir(parents=True, exist_ok=True)
            svg_file = out_p / f'{name}.svg'
            svg_file.write_text(_SAMPLE_EXCA_SVG, encoding='utf-8')
            return {
                'ok': True, 'name': name, 'width': 600.0, 'height': 240.0,
                'elements': len(step_spec['elements']),
                'errors': [], 'warnings': [],
                'svg': _SAMPLE_EXCA_SVG,
                'outputs': {'svg': str(svg_file)},
            }

        monkeypatch.setattr(vst._vr, 'render_spec', _fake_render_spec)
        res = vst.render_steps(
            spec, tmp_path, name='demo', html_deck=True, animate='flow', _pages=sentinel_pages
        )

        assert res['ok'] is True
        assert res['step_count'] == 2
        assert [n for n, _ in seen_pages] == ['demo-step-1', 'demo-step-2']
        assert all(pg is sentinel_pages for _, pg in seen_pages)
        assert (tmp_path / 'demo-steps.html').is_file()
        # Written step SVGs received pure-CSS flow animation
        svg1 = (tmp_path / 'demo-step-1.svg').read_text(encoding='utf-8')
        assert vst.ANIMATE_STYLE_ID in svg1
        assert T.audit(svg1) == []

    @pytest.mark.slow
    def test_e2e_chromium_01_request_flow_deck_and_animated_svgs(self, tmp_path):
        """Real Chromium E2E: 3-step deck + animated SVGs from `examples/01-request-flow.json`."""
        deck_dir = tmp_path / 'deck'
        res = vst.render_steps(
            EXAMPLES / '01-request-flow.json',
            deck_dir,
            name='reqflow',
            dim_future=False,
            html_deck=True,
            animate='flow',
        )
        assert res['ok'] is True, f"render_steps errors: {[s['errors'] for s in res['steps']]}"
        assert res['step_count'] == 3

        # HTML deck exists and has all 3 slides
        deck_html_path = pathlib.Path(res['html_deck'])
        assert deck_html_path.is_file()
        deck_html = deck_html_path.read_text(encoding='utf-8')
        assert deck_html.count('class="ve-slide') == 3
        assert 'ArrowRight' in deck_html

        # Verify all step outputs exist, have IDENTICAL PNG dimensions across all 3 steps,
        # and pass T.audit() with 0 violations!
        light_dims: list[tuple[int, int]] = []
        dark_dims: list[tuple[int, int]] = []
        svg_dims: list[tuple[float, float]] = []

        for step_num in (1, 2, 3):
            svg_p = deck_dir / f'reqflow-step-{step_num}.svg'
            light_p = deck_dir / f'reqflow-step-{step_num}-light.png'
            dark_p = deck_dir / f'reqflow-step-{step_num}-dark.png'
            assert svg_p.is_file() and light_p.is_file() and dark_p.is_file()

            svg_text = svg_p.read_text(encoding='utf-8')
            ET.fromstring(svg_text)
            assert T.audit(svg_text) == [], f'step-{step_num} failed T.audit()'
            assert vst.ANIMATE_STYLE_ID in svg_text
            _assert_no_js(svg_text)

            step_rec = res['steps'][step_num - 1]
            svg_dims.append((step_rec['width'], step_rec['height']))
            light_dims.append(_png_wh(light_p))
            dark_dims.append(_png_wh(dark_p))

        assert len(set(svg_dims)) == 1, f'SVG viewBox jumped across steps: {svg_dims}'
        assert len(set(light_dims)) == 1, f'Light PNG dimensions jumped across steps: {light_dims}'
        assert len(set(dark_dims)) == 1, f'Dark PNG dimensions jumped across steps: {dark_dims}'
        assert light_dims[0] == dark_dims[0]

        # Also verify ALL 3 animate_svg modes (`flow`, `pulse`, `steps`) on the real compiled Chromium SVG
        real_svg = (deck_dir / 'reqflow-step-3.svg').read_text(encoding='utf-8')
        for mode in ('flow', 'pulse', 'steps'):
            anim = vst.animate_svg(real_svg, mode=mode)
            ET.fromstring(anim)
            assert T.audit(anim) == [], f'Real SVG animate mode={mode} failed T.audit()'
            assert '@keyframes' in anim
            assert '@media (prefers-reduced-motion: no-preference)' in anim
            assert '@media (prefers-reduced-motion: reduce)' in anim
            _assert_no_js(anim)
            assert vst.animate_svg(anim, mode=mode) == anim
