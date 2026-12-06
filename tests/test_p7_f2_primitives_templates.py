"""Phase P7 Feature F2 regression & E2E tests:

  1. Smart `code` block line anchors (`<id>.line.<N>`), `lineNumbers`, `startLine`, `highlight`, and `diff`
  2. Five next-gen primitives: `matrix`, `funnel`, `trace`, `sankey`, `wireframe`
  3. Schema validator, sub-anchor ID collection, i18n structural keys, and 1:1 `assets/spec.schema.json` sync
  4. Ten P4/DAG golden templates (`examples/35-*.json` .. `examples/44-*.json`)
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _p in (str(SCRIPTS), str(ENGINE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_lint as VLINT  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_story as VST  # noqa: E402
import ve_visual_qa as VQA  # noqa: E402

NEW_TEMPLATES = [
    '35-dag-microservices-k8s.json',
    '36-dag-rag-agent-pipeline.json',
    '37-dag-c4-container-aws.json',
    '38-dag-event-driven-saga.json',
    '39-dag-cicd-gitops-deploy.json',
    '40-dag-code-line-anchors.json',
    '41-distributed-trace-waterfall.json',
    '42-sankey-conversion-funnel.json',
    '43-priority-matrix-wireframe.json',
    '44-dag-progressive-cloud-story.json',
]


def _all_canonical_hexes() -> set[str]:
    valid = {v.lower() for v in T.LIGHT.values()}
    valid |= {v.lower() for v in T.FILL_LIGHT.values()}
    valid |= {v.lower() for v in VCORE.LIT.values()}
    valid |= {VCORE.CANH_NEN.lower(), VCORE.CANH_CHU.lower(), 'transparent', ''}
    return valid


def _assert_only_canonical_colors(sk: list[dict], raw: list[dict]):
    valid = _all_canonical_hexes()
    for el in list(sk) + list(raw):
        for fld in ('strokeColor', 'backgroundColor'):
            v = el.get(fld)
            if v is not None:
                assert str(v).lower() in valid, f"Non-canonical color {fld}={v!r} on element {el.get('id')}"
        lab = el.get('label')
        if isinstance(lab, dict) and lab.get('strokeColor') is not None:
            assert str(lab['strokeColor']).lower() in valid


def _assert_no_middle_dot(sk: list[dict], raw: list[dict]):
    for el in list(sk) + list(raw):
        for txt in (el.get('text'), (el.get('label') or {}).get('text') if isinstance(el.get('label'), dict) else None):
            if isinstance(txt, str):
                assert '\u00b7' not in txt, f"Middle dot character found in text: {txt!r}"


# ───────────────────────── 1. Smart `code` Line Anchors & Diff/Highlight ─────────────────────────
class TestCodeLineAnchorsAndDiff:
    def test_backward_compat_plain_code_registers_line_anchors(self):
        spec = {
            'elements': [
                {'t': 'code', 'id': 'req', 'x': 20, 'y': 30, 'title': 'HTTP', 'text': 'GET / HTTP/1.1\nHost: api.dev\nAccept: */*'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns
        sk, raw, hinh, _la, _goc = VCORE.dung(spec['elements'])
        _assert_only_canonical_colors(sk, raw)

        assert 'req' in hinh
        for ln in (1, 2, 3):
            aid = f'req.line.{ln}'
            assert aid in hinh, f'Missing line anchor {aid}'
            assert hinh[aid]['x'] == 20
            assert hinh[aid]['w'] == hinh['req']['w']
            assert hinh[aid]['h'] == pytest.approx(15 * 1.25)
        assert hinh['req.line.2']['y'] > hinh['req.line.1']['y']
        assert hinh['req.line.3']['y'] > hinh['req.line.2']['y']
        assert 'req.line.4' not in hinh

    def test_line_numbers_start_line_highlight_and_diff_strips(self):
        spec = {
            'elements': [
                {
                    't': 'code', 'id': 'patch', 'x': 0, 'y': 0,
                    'title': 'verify.py', 'color': 'l4',
                    'lineNumbers': True, 'startLine': 10, 'diff': True, 'highlight': [13],
                    'text': '@@ -10,4 +10,5 @@\n-old_call()\n+new_call()\n audit()\n return ok',
                },
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns

        sk, raw, hinh, _la, goc = VCORE.dung(spec['elements'])
        _assert_only_canonical_colors(sk, raw)

        # Canonical line anchors start at startLine=10..14
        for ln in range(10, 15):
            assert f'patch.line.{ln}' in hinh
        assert 'patch.line.1' not in hinh

        # Gutter text element contains 10..14 right-aligned + hairline separator
        gutter_els = [e for e in sk if e.get('id') == 'patch~idx~ln']
        assert len(gutter_els) == 1
        assert gutter_els[0]['text'] == '10\n11\n12\n13\n14'
        assert gutter_els[0]['textAlign'] == 'right'
        assert any(e.get('id') == 'patch~gly~gsep' for e in sk)

        # Diff strips & bars: idx 0 (@@ -> l2), idx 1 (- -> err), idx 2 (+ -> node), idx 3 (highlight 13 -> l4)
        by_id = {e['id']: e for e in sk}
        assert by_id['patch~gly~hl0']['backgroundColor'].lower() == VCORE.nen('l2').lower()
        assert by_id['patch~gly~hl1']['backgroundColor'].lower() == VCORE.nen('err').lower()
        assert by_id['patch~gly~hlb1']['strokeColor'].lower() == VCORE.mau('err').lower()
        assert by_id['patch~gly~hl2']['backgroundColor'].lower() == VCORE.nen('node').lower()
        assert by_id['patch~gly~hlb2']['strokeColor'].lower() == VCORE.mau('node').lower()
        assert by_id['patch~gly~hl3']['backgroundColor'].lower() == VCORE.nen('l4').lower()
        assert 'patch~gly~hl4' not in by_id

    def test_arrow_note_and_callout_attach_to_code_line_anchors_with_zero_schema_errors(self):
        spec = {
            'elements': [
                {
                    't': 'code', 'id': 'c1', 'x': 20, 'y': 20,
                    'lineNumbers': True, 'startLine': 5, 'highlight': [7],
                    'text': 'line five\nline six\nline seven\nline eight\nline nine',
                },
                {'t': 'note', 'id': 'n1', 'x': 320, 'y': 25, 'text': 'Line 5 note', 'to': 'c1.line.5', 'toSide': 'right', 'color': 'l4'},
                {'t': 'box', 'id': 'b1', 'x': 320, 'y': 85, 'w': 140, 'h': 44, 'text': 'Line 7 box', 'color': 'node'},
                {'t': 'arrow', 'from': 'b1', 'to': 'c1.line.7', 'fromSide': 'left', 'toSide': 'right', 'color': 'node'},
                {'t': 'frame', 'id': 'f1', 'x': 320, 'y': 155, 'w': 160, 'h': 50, 'title': 'Zoom line 9'},
                {'t': 'callout', 'from': 'c1.line.9', 'to': 'f1', 'color': 'muted'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns

        sk, raw, hinh, lint_arrows, _goc = VCORE.dung(spec['elements'])
        # Arrow pointing to c1.line.7 lands at the exact vertical midpoint of line 7
        ar_l7 = next(a for a in lint_arrows if a[1] == 'c1.line.7')
        anc7 = hinh['c1.line.7']
        expected_y = anc7['y'] + anc7['h'] / 2.0
        assert ar_l7[2][-1][1] == pytest.approx(expected_y, abs=1.5)
        # Callout expanded two projection cone lines
        assert any('~gly~z0' in str(e.get('id', '')) for e in sk)
        assert any('~gly~z1' in str(e.get('id', '')) for e in sk)

    def test_code_schema_rejects_invalid_props(self):
        bad_spec = {
            'elements': [
                {
                    't': 'code', 'id': 'bad', 'x': 0, 'y': 0, 'text': 'x = 1',
                    'lineNumbers': 'yes', 'startLine': 0, 'diff': 1, 'highlight': [0, 'two'],
                },
            ],
        }
        errs, _ = VS.validate_spec(bad_spec, ve)
        assert len(errs) >= 4


# ───────────────────────── 2. Five Next-Gen Primitives ─────────────────────────
class TestNextGenPrimitives:
    def test_matrix_quadrants_axes_item_positioning_and_subanchors(self):
        spec = {
            'elements': [
                {
                    't': 'matrix', 'id': 'm1', 'x': 20, 'y': 20, 'w': 520, 'h': 380,
                    'title': 'Priority Matrix',
                    'xAxis': {'label': 'Effort', 'low': 'Low', 'high': 'High'},
                    'yAxis': {'label': 'Impact', 'low': 'Low', 'high': 'High'},
                    'quadrants': [
                        {'title': 'Quick Wins', 'color': 'l4', 'fill': 'soft'},
                        {'title': 'Big Bets', 'color': 'node'},
                        {'title': 'Fill-Ins', 'color': 'l2'},
                        {'title': 'Avoid', 'color': 'muted', 'fill': 'soft'},
                    ],
                    'items': [
                        {'id': 'top_item', 'label': 'High Impact', 'x': 0.25, 'y': 0.85, 'color': 'l4'},
                        {'id': 'bot_item', 'label': 'Low Impact', 'x': 0.75, 'y': 0.15, 'color': 'muted'},
                        {'id': 'q_auto', 'label': 'Auto Placed', 'quadrant': 'tr', 'color': 'node'},
                    ],
                },
                {'t': 'note', 'x': 580, 'y': 80, 'text': 'Ship first', 'to': 'm1.top_item', 'toSide': 'right', 'color': 'l4'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns
        sk, raw, hinh, _la, goc = VCORE.dung(spec['elements'])
        _assert_only_canonical_colors(sk, raw)
        _assert_no_middle_dot(sk, raw)

        assert 'm1' in hinh
        assert 'm1.top_item' in hinh and 'top_item' in hinh
        assert 'm1.bot_item' in hinh and 'm1.q_auto' in hinh
        # y is bottom-to-top: y=0.85 must sit visually above (smaller SVG y) y=0.15
        assert hinh['m1.top_item']['y'] < hinh['m1.bot_item']['y']
        assert hinh['m1.top_item']['x'] < hinh['m1.bot_item']['x']

        conv = VLINT._synth_conv(sk, raw)
        cung, nhac = VLINT.soat(conv, hinh, _la, goc, sk)
        assert not cung and not nhac, f'Unexpected lint issues: {cung} {nhac}'

    def test_matrix_dict_quadrants_and_collision_avoidance(self):
        spec = {
            'elements': [
                {
                    't': 'matrix', 'id': 'm2', 'x': 0, 'y': 0,
                    'quadrants': {'tl': {'title': 'TL'}, 'br': {'title': 'BR'}},
                    'items': [
                        {'id': 'a', 'label': 'Alpha', 'x': 0.25, 'y': 0.75},
                        {'id': 'b', 'label': 'Beta', 'x': 0.25, 'y': 0.75},
                    ],
                },
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns
        _sk, _raw, hinh, _la, _goc = VCORE.dung(spec['elements'])
        a, b = hinh['m2.a'], hinh['m2.b']
        # De-collision guarantees pills do not overlap identically
        assert abs(a['y'] - b['y']) >= min(a['h'], b['h']) or abs(a['x'] - b['x']) >= min(a['w'], b['w'])

    def test_funnel_tapered_stages_auto_rates_and_subanchors(self):
        spec = {
            'elements': [
                {
                    't': 'funnel', 'id': 'f1', 'x': 10, 'y': 10, 'w': 460,
                    'title': 'Signup Funnel', 'showRates': True,
                    'stages': [
                        {'id': 'vis', 'label': 'Visitors', 'value': 10000},
                        {'id': 'tri', 'label': 'Trial', 'value': 2000, 'note': 'onboarding'},
                        {'id': 'pay', 'label': 'Paid', 'value': 200},
                    ],
                },
                {'t': 'note', 'x': 520, 'y': 180, 'text': 'Biggest drop', 'to': 'f1.2', 'toSide': 'right', 'color': 'err'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns
        sk, raw, hinh, _la, goc = VCORE.dung(spec['elements'])
        _assert_only_canonical_colors(sk, raw)
        _assert_no_middle_dot(sk, raw)

        assert all(k in hinh for k in ('f1', 'f1.0', 'f1.1', 'f1.2', 'vis', 'tri', 'pay', 'f1.vis'))
        # Widths taper monotonically top-to-bottom
        assert hinh['f1.0']['w'] >= hinh['f1.1']['w'] >= hinh['f1.2']['w']
        # Auto-computed pass-through rates: 20% and 10%
        all_texts = [e.get('text') for e in sk if e.get('type') == 'text']
        all_texts += [e['label']['text'] for e in sk if isinstance(e.get('label'), dict)]
        assert '20%' in all_texts and '10%' in all_texts
        # Steepest drop (10%, index 1) highlighted with err
        rp1 = next(e for e in sk if e.get('id') == 'f1~gly~rp1')
        assert rp1['strokeColor'].lower() == VCORE.mau('err').lower()

        conv = VLINT._synth_conv(sk, raw)
        cung, nhac = VLINT.soat(conv, hinh, _la, goc, sk)
        assert not cung and not nhac, f'Unexpected lint issues: {cung} {nhac}'

    def test_trace_waterfall_bars_error_status_and_no_middle_dot(self):
        spec = {
            'elements': [
                {
                    't': 'trace', 'id': 't1', 'x': 10, 'y': 10, 'w': 680,
                    'title': 'API Request Trace', 'unit': 'ms',
                    'spans': [
                        {'id': 'root', 'service': 'gateway', 'op': 'GET /items', 'start': 0, 'duration': 120, 'depth': 0},
                        {'id': 'cache', 'service': 'redis', 'op': 'GET key', 'start': 10, 'duration': 15, 'depth': 1},
                        {'id': 'db_err', 'service': 'postgres', 'op': 'SELECT', 'start': 30, 'duration': 70, 'depth': 2, 'status': 'error'},
                    ],
                },
                {'t': 'note', 'x': 120, 'y': 220, 'text': 'Lock timeout', 'to': 't1.db_err', 'toSide': 'bottom', 'color': 'err'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns
        sk, raw, hinh, _la, goc = VCORE.dung(spec['elements'])
        _assert_only_canonical_colors(sk, raw)
        _assert_no_middle_dot(sk, raw)

        assert all(k in hinh for k in ('t1', 't1.0', 't1.1', 't1.2', 'root', 'db_err', 't1.db_err'))
        # Span x & widths reflect start/duration ordering
        assert hinh['t1.0']['w'] > hinh['t1.2']['w'] > hinh['t1.1']['w']
        assert hinh['t1.2']['x'] > hinh['t1.1']['x'] > hinh['t1.0']['x']
        # Error span styled with err token
        err_bar = next(e for e in sk if e.get('id') == 't1~gly~sp2')
        assert err_bar['strokeColor'].lower() == VCORE.mau('err').lower()
        assert err_bar['backgroundColor'].lower() == VCORE.nen('err').lower()

        conv = VLINT._synth_conv(sk, raw)
        cung, nhac = VLINT.soat(conv, hinh, _la, goc, sk)
        assert not cung and not nhac, f'Unexpected lint issues: {cung} {nhac}'

    def test_sankey_columns_proportional_heights_ribbons_and_node_anchors(self):
        spec = {
            'elements': [
                {
                    't': 'sankey', 'id': 's1', 'x': 20, 'y': 20, 'w': 660, 'h': 340,
                    'title': 'Traffic Split', 'unit': 'req/s',
                    'nodes': [
                        {'id': 'web', 'label': 'Web', 'col': 0, 'color': 'l4'},
                        {'id': 'mob', 'label': 'Mobile', 'col': 0, 'color': 'l2'},
                        {'id': 'api', 'label': 'API', 'col': 1, 'color': 'l4'},
                        {'id': 'ok', 'label': '200 OK', 'col': 2, 'color': 'node'},
                        {'id': 'err5', 'label': '5xx', 'col': 2, 'color': 'err'},
                    ],
                    'flows': [
                        {'from': 'web', 'to': 'api', 'value': 700},
                        {'from': 'mob', 'to': 'api', 'value': 300},
                        {'from': 'api', 'to': 'ok', 'value': 920, 'label': '92%'},
                        {'from': 'api', 'to': 'err5', 'value': 80},
                    ],
                },
                {'t': 'note', 'x': 530, 'y': 400, 'text': 'Error budget', 'to': 'err5', 'toSide': 'bottom', 'color': 'err'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns
        sk, raw, hinh, _la, goc = VCORE.dung(spec['elements'])
        _assert_only_canonical_colors(sk, raw)
        _assert_no_middle_dot(sk, raw)

        for nid in ('s1', 'web', 'mob', 'api', 'ok', 'err5', 's1.web', 's1.err5'):
            assert nid in hinh
        # Column X ordering and proportional heights
        assert hinh['web']['x'] < hinh['api']['x'] < hinh['ok']['x']
        assert hinh['web']['h'] > hinh['mob']['h']
        assert hinh['ok']['h'] > hinh['err5']['h']
        # 4 smooth closed Bezier ribbon polygons emitted
        ribbons = [e for e in sk if '~gly~fl' in str(e.get('id', '')) and e.get('type') == 'line']
        assert len(ribbons) == 4
        assert all(len(r['points']) >= 20 for r in ribbons)

        conv = VLINT._synth_conv(sk, raw)
        cung, nhac = VLINT.soat(conv, hinh, _la, goc, sk)
        assert not cung and not nhac, f'Unexpected lint issues: {cung} {nhac}'

    @pytest.mark.parametrize('device', ['browser', 'mobile', 'tablet', 'modal'])
    def test_wireframe_all_devices_and_all_section_kinds(self, device):
        spec = {
            'elements': [
                {
                    't': 'wireframe', 'id': 'wf', 'x': 20, 'y': 20,
                    'device': device, 'title': f'{device.title()} View',
                    'url': 'https://demo.example.com/app',
                    'sections': [
                        {'id': 'nav', 'kind': 'nav', 'label': 'Demo', 'items': ['Home', 'Docs']},
                        {'id': 'side', 'kind': 'sidebar', 'label': 'Menu', 'items': ['A', 'B']},
                        {'id': 'hero', 'kind': 'hero', 'label': 'Welcome'},
                        {'id': 'cards', 'kind': 'cards', 'label': 'KPIs', 'items': ['One', 'Two']},
                        {'id': 'form', 'kind': 'form', 'label': 'Sign In', 'items': ['Email', 'Token']},
                        {'id': 'tbl', 'kind': 'table', 'label': 'Events', 'items': ['Deploy', 'Audit']},
                        {'id': 'ch', 'kind': 'chart', 'label': 'Requests'},
                        {'id': 'lst', 'kind': 'list', 'label': 'Tasks', 'items': ['Lint', 'Test']},
                        {'id': 'sp', 'kind': 'split', 'items': ['Left', 'Right']},
                        {'id': 'cta', 'kind': 'cta', 'label': 'Launch'},
                        {'id': 'ft', 'kind': 'footer', 'label': 'v1.0'},
                    ],
                },
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert not errs and not warns
        sk, raw, hinh, _la, goc = VCORE.dung(spec['elements'])
        _assert_only_canonical_colors(sk, raw)
        _assert_no_middle_dot(sk, raw)

        assert 'wf' in hinh
        for sid in ('nav', 'hero', 'cards', 'form', 'tbl', 'ch', 'lst', 'sp', 'cta', 'ft'):
            assert f'wf.{sid}' in hinh
        # Auto-height expanded cleanly to contain all 11 stacked sections
        assert hinh['wf']['h'] > 400

        conv = VLINT._synth_conv(sk, raw)
        cung, nhac = VLINT.soat(conv, hinh, _la, goc, sk)
        assert not cung and not nhac, f'Unexpected lint issues for {device}: {cung} {nhac}'


# ───────────────────────── 3. Registration, Schema & i18n Sync ─────────────────────────
class TestRegistrationAndSchemaSync:
    def test_five_primitives_registered_in_core_macros(self):
        for name in ('matrix', 'funnel', 'trace', 'sankey', 'wireframe'):
            assert name in VCORE.MACRO
            assert name in VCORE.MACROS
            assert name in VCORE.GROUPED_MACROS
            assert name in VCORE.MULTI_ID_MACROS
            assert f'{name}@' in VCORE._AUTO_ID_PREFIXES
            assert name in VS.TYPE_KEYS

    def test_spec_schema_json_matches_generator_1_to_1(self):
        schema_path = ROOT / 'assets' / 'spec.schema.json'
        on_disk = json.loads(schema_path.read_text(encoding='utf-8'))
        generated = VS.generate_json_schema(ve)
        assert on_disk == generated
        type_enum = set(generated['$defs']['element']['properties']['t']['enum'])
        for name in ('code', 'matrix', 'funnel', 'trace', 'sankey', 'wireframe'):
            assert name in type_enum

    def test_schema_validation_catches_invalid_new_primitive_fields(self):
        bad_cases = [
            {'elements': [{'t': 'matrix', 'x': 0, 'y': 0, 'items': [{'label': 'X', 'x': 1.5, 'y': 0.5}]}]},
            {'elements': [{'t': 'matrix', 'x': 0, 'y': 0, 'quadrants': {'xx': {'title': 'Bad'}}}]},
            {'elements': [{'t': 'funnel', 'x': 0, 'y': 0, 'stages': []}]},
            {'elements': [{'t': 'funnel', 'x': 0, 'y': 0, 'showRates': 'no', 'stages': [{'label': 'A', 'value': -5}]}]},
            {'elements': [{'t': 'trace', 'x': 0, 'y': 0, 'spans': [{'service': 'a', 'start': -1, 'duration': 5, 'status': 'boom'}]}]},
            {'elements': [{'t': 'sankey', 'x': 0, 'y': 0, 'nodes': [{'id': 'a', 'col': 0}], 'flows': [{'from': 'a', 'to': 'missing', 'value': 0}]}]},
            {'elements': [{'t': 'wireframe', 'x': 0, 'y': 0, 'device': 'watch', 'sections': [{'kind': 'unknown'}]}]},
        ]
        for spec in bad_cases:
            errs, _ = VS.validate_spec(spec, ve)
            assert errs, f'Expected schema errors for invalid spec: {spec}'

    def test_i18n_extract_labels_skips_structural_keys(self, tmp_path):
        spec = {
            'title': 'Demo',
            'elements': [
                {'t': 'code', 'id': 'c', 'x': 0, 'y': 0, 'lineNumbers': True, 'startLine': 5, 'diff': True, 'text': '+ok'},
                {'t': 'wireframe', 'id': 'w', 'x': 0, 'y': 100, 'device': 'browser', 'url': 'https://app.test',
                 'sections': [{'id': 'n', 'kind': 'nav', 'label': 'Header Bar'}]},
                {'t': 'trace', 'id': 'tr', 'x': 0, 'y': 460,
                 'spans': [{'id': 's', 'service': 'auth', 'op': 'verify', 'start': 0, 'duration': 10, 'status': 'error'}]},
            ],
        }
        sp = tmp_path / 'i18n.json'
        sp.write_text(json.dumps(spec), encoding='utf-8')
        VCORE.rut_nhan(sp, 'vi')
        labels = json.loads(VCORE.file_nhan(sp, 'vi').read_text(encoding='utf-8'))
        assert 'Header Bar' in labels
        assert 'Demo' in labels
        for structural in ('browser', 'error', 'nav', 'https://app.test'):
            assert structural not in labels


# ───────────────────────── 4. Ten P4/DAG Golden Templates (35–44) ─────────────────────────
class TestGoldenTemplates35To44:
    def test_all_ten_templates_exist_validate_strict_and_have_no_middle_dot(self):
        dag_count = 0
        for name in NEW_TEMPLATES:
            p = ROOT / 'examples' / name
            assert p.is_file(), f'Missing golden template: {name}'
            raw_txt = p.read_text(encoding='utf-8')
            assert '\u00b7' not in raw_txt, f'{name} contains forbidden middle dot character'
            spec = json.loads(raw_txt)
            assert spec.get('strategy') in ve.STRATEGIES, f'{name}: invalid strategy'
            assert spec.get('caption'), f'{name}: missing caption'
            errs, warns = VS.validate_spec(spec, ve, strict_keys=True, base_dir=p.parent)
            assert not errs and not warns, f'{name}: errs={errs} warns={warns}'
            lay = spec.get('layout')
            mode = lay.get('mode') if isinstance(lay, dict) else lay
            if isinstance(mode, str) and mode.startswith('dag'):
                dag_count += 1
        assert dag_count >= 6, f'Expected >= 6 DAG golden templates, found {dag_count}'

    def test_all_ten_templates_pass_cli_dry_run_strict_zero_warnings(self):
        paths = [str(ROOT / 'examples' / name) for name in NEW_TEMPLATES]
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / 've.py'), *paths, '--dry-run', '--strict'],
            capture_output=True, text=True, timeout=30,
        )
        assert r.returncode == 0, f'--dry-run --strict failed:\n{r.stdout}\n{r.stderr}'
        assert '•' not in r.stdout and '✗' not in r.stdout, f'Unexpected warnings/errors:\n{r.stdout}'
        for name in NEW_TEMPLATES:
            stem = pathlib.Path(name).stem
            assert f'✓ {stem}:' in r.stdout

    def test_example_44_extracts_four_progressive_story_steps_with_notes(self):
        p = ROOT / 'examples' / '44-dag-progressive-cloud-story.json'
        spec = json.loads(p.read_text(encoding='utf-8'))
        plans = VST.extract_steps(spec)
        assert len(plans) == 4
        assert all(pl.title and pl.notes for pl in plans)
        built = VST.build_step_specs(spec)
        assert len(built) == 4

    @pytest.mark.slow
    def test_new_primitives_and_dag_templates_render_clean_and_pass_visual_qa(self, tmp_path):
        targets = [
            '40-dag-code-line-anchors.json',
            '41-distributed-trace-waterfall.json',
            '42-sankey-conversion-funnel.json',
            '43-priority-matrix-wireframe.json',
            '44-dag-progressive-cloud-story.json',
        ]
        paths = [str(ROOT / 'examples' / name) for name in targets]
        out_dir = tmp_path / 'f2_render'
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / 've.py'), *paths, '--out', str(out_dir)],
            capture_output=True, text=True, timeout=240,
        )
        assert r.returncode == 0, f'Render failed:\n{r.stdout}\n{r.stderr}'
        for name in targets:
            stem = pathlib.Path(name).stem
            svg = (out_dir / f'{stem}.svg').read_text(encoding='utf-8')
            assert T.audit(svg) == [], f'{stem}: raw hex leaked in SVG'
            vqa = VQA.audit_diagram_pair(out_dir / f'{stem}-light.png', out_dir / f'{stem}-dark.png')
            assert vqa['ok'] is True, f'{stem}: visual QA failed: {vqa}'
            assert vqa['score'] >= 90, f'{stem}: visual QA score {vqa["score"]} < 90'


# ───────────────────────── 5. Edge-Case Boundary & Geometry Guards ─────────────────────────
class TestNewPrimitivesEdgeCases:
    def test_empty_lists_and_missing_ids_compile_cleanly_on_direct_calls(self):
        elements = [
            {'t': 'matrix', 'x': 0, 'y': 0, 'items': []},
            {'t': 'funnel', 'x': 0, 'y': 420, 'stages': []},
            {'t': 'trace', 'x': 0, 'y': 580, 'spans': []},
            {'t': 'sankey', 'x': 0, 'y': 720, 'nodes': [], 'flows': []},
            {'t': 'sankey', 'x': 400, 'y': 720, 'nodes': [{'id': 'solo', 'col': 0}], 'flows': []},
            {'t': 'wireframe', 'x': 0, 'y': 960, 'sections': []},
        ]
        sk, raw, hinh, _la, _goc = VCORE.dung(elements)
        _assert_only_canonical_colors(sk, raw)
        _assert_no_middle_dot(sk, raw)
        assert 'solo' in hinh
        for el in sk:
            if el.get('type') in ('rectangle', 'ellipse', 'diamond'):
                assert el['width'] > 0 and el['height'] > 0

    def test_all_zero_funnel_and_trace_values_and_negative_nan_direct_calls(self):
        # All-zero funnel & trace (valid finite 0s, zero division guarded)
        zero_elements = [
            {
                't': 'funnel', 'id': 'fz', 'x': 0, 'y': 0,
                'stages': [
                    {'label': 'Stage 1', 'value': 0},
                    {'label': 'Stage 2', 'value': 0},
                ],
            },
            {
                't': 'trace', 'id': 'tz', 'x': 0, 'y': 220,
                'spans': [
                    {'service': 'api', 'op': 'noop', 'start': 0, 'duration': 0},
                    {'service': 'db', 'op': 'ping', 'start': 0, 'duration': 0},
                ],
            },
        ]
        sk_z, raw_z, hinh_z, _la, _goc = VCORE.dung(zero_elements)
        _assert_only_canonical_colors(sk_z, raw_z)
        assert 'fz.0' in hinh_z and 'tz.0' in hinh_z
        assert hinh_z['tz.0']['w'] > 0

        # Direct Python calls with negative / NaN / inf / bool values never crash or emit NaN geometry
        dirty_elements = [
            {
                't': 'funnel', 'id': 'fd', 'x': 0, 'y': 0, 'unit': ' req',
                'stages': [
                    {'label': 'Stage Neg', 'value': -10},
                    {'label': 'Stage Two', 'value': float('nan')},
                    {'label': 'Stage Three', 'value': float('inf')},
                ],
            },
            {
                't': 'trace', 'id': 'td', 'x': 0, 'y': 260, 'w': 400, 'labelW': 9999, 'rowH': 2,
                'totalMs': float('nan'),
                'spans': [
                    {'service': 's1', 'op': 'op_a', 'start': -20, 'duration': -5, 'depth': -3},
                    {'service': 's2', 'op': 'op_b', 'start': float('nan'), 'duration': float('inf'), 'depth': True},
                ],
            },
            {
                't': 'sankey', 'id': 'sd', 'x': 0, 'y': 420,
                'nodes': [{'id': 'n1', 'col': 0}, {'id': 'n2', 'col': 1}],
                'flows': [
                    {'from': 'n1', 'to': 'n2', 'value': float('nan')},
                    {'from': 'n1', 'to': 'n2', 'value': float('inf')},
                    {'from': 'n1', 'to': 'n2', 'value': -5},
                    {'from': 'n1', 'to': 'n2', 'value': True},
                ],
            },
        ]
        sk_d, raw_d, hinh_d, _la2, _goc2 = VCORE.dung(dirty_elements)
        _assert_only_canonical_colors(sk_d, raw_d)
        for el in sk_d:
            for k in ('x', 'y', 'width', 'height'):
                if k in el and isinstance(el[k], (int, float)):
                    assert el[k] == el[k] and abs(el[k]) < 1e9
            for txt in (el.get('text'), (el.get('label') or {}).get('text') if isinstance(el.get('label'), dict) else None):
                if isinstance(txt, str):
                    assert 'nan' not in txt.lower() and 'inf' not in txt.lower()
        # trace clamped rowH >= 18 and labelW within [80, w - 120]
        csep = next(e for e in sk_d if e.get('id') == 'td~gly~csep')
        assert 80.0 <= csep['x'] <= 400.0 - 120.0
        assert hinh_d['td.1']['y'] - hinh_d['td.0']['y'] >= 18.0
        # sankey filtered out all non-finite / negative / bool flows -> 0 ribbons
        assert not [e for e in sk_d if 'sd~gly~fl' in str(e.get('id', ''))]

    def test_trace_schema_validates_labelw_and_rowh(self):
        for bad in (
            {'t': 'trace', 'x': 0, 'y': 0, 'labelW': 0, 'spans': [{'service': 'a', 'start': 0, 'duration': 5}]},
            {'t': 'trace', 'x': 0, 'y': 0, 'labelW': -40, 'spans': [{'service': 'a', 'start': 0, 'duration': 5}]},
            {'t': 'trace', 'x': 0, 'y': 0, 'labelW': True, 'spans': [{'service': 'a', 'start': 0, 'duration': 5}]},
            {'t': 'trace', 'x': 0, 'y': 0, 'rowH': 0, 'spans': [{'service': 'a', 'start': 0, 'duration': 5}]},
            {'t': 'trace', 'x': 0, 'y': 0, 'rowH': -10, 'spans': [{'service': 'a', 'start': 0, 'duration': 5}]},
            {'t': 'trace', 'x': 0, 'y': 0, 'rowH': float('nan'), 'spans': [{'service': 'a', 'start': 0, 'duration': 5}]},
        ):
            errs, _ = VS.validate_spec({'elements': [bad]}, ve)
            assert errs, f'Expected schema error for {bad}'

    def test_wireframe_huge_cols_clamped_positive_and_schema_bounded_1_to_12(self):
        # Schema rejects cols < 1, cols > 12, and bool
        for bad_cols in (0, -2, 13, 99, True, False):
            spec = {
                'elements': [
                    {'t': 'wireframe', 'x': 0, 'y': 0, 'sections': [{'kind': 'cards', 'cols': bad_cols, 'items': ['A', 'B']}]},
                ],
            }
            errs, _ = VS.validate_spec(spec, ve)
            assert errs, f'Expected schema error for wireframe cols={bad_cols!r}'

        # Valid boundary cols=12 passes schema
        errs_ok, _ = VS.validate_spec(
            {'elements': [{'t': 'wireframe', 'x': 0, 'y': 0, 'sections': [{'kind': 'cards', 'cols': 12, 'items': ['A', 'B']}]}]},
            ve,
        )
        assert not errs_ok

        # Direct Python call with huge cols=50 on narrow mobile wireframe clamps to strictly positive box widths
        wf_el = {
            't': 'wireframe', 'id': 'wf_narrow', 'x': 0, 'y': 0, 'device': 'mobile', 'w': 200,
            'sections': [
                {'id': 'cards', 'kind': 'cards', 'cols': 50, 'items': [f'C{i}' for i in range(6)]},
                {'id': 'split', 'kind': 'split', 'cols': 50, 'items': [f'P{i}' for i in range(6)]},
            ],
        }
        sk, raw, _hinh, _la, _goc = VCORE.dung([wf_el])
        _assert_only_canonical_colors(sk, raw)
        card_boxes = [e for e in sk if 'wf_narrow~gly~s0c' in str(e.get('id', '')) and e.get('type') == 'rectangle']
        split_boxes = [e for e in sk if 'wf_narrow~gly~s1p' in str(e.get('id', '')) and e.get('type') == 'rectangle']
        assert card_boxes and split_boxes
        assert all(b['width'] > 0 and b['height'] > 0 for b in card_boxes + split_boxes)

    def test_sankey_duplicate_node_ids_and_multicolumn_vertical_alignment(self):
        # Schema rejects duplicate sankey node IDs
        dup_spec = {
            'elements': [
                {
                    't': 'sankey', 'id': 'sk_dup', 'x': 0, 'y': 0,
                    'nodes': [
                        {'id': 'a', 'col': 0},
                        {'id': 'a', 'col': 0},
                        {'id': 'b', 'col': 1},
                    ],
                    'flows': [{'from': 'a', 'to': 'b', 'value': 10}],
                },
            ],
        }
        errs, _ = VS.validate_spec(dup_spec, ve)
        assert any('duplicate' in err.lower() for err in errs)

        # Direct Python call deduplicates safely without raising duplicate-id crash
        sk_d, _raw_d, hinh_d, _la_d, _goc_d = VCORE.dung(dup_spec['elements'])
        assert 'a' in hinh_d and 'b' in hinh_d
        assert len([e for e in sk_d if '~gly~nd' in str(e.get('id', ''))]) == 2

        # Multi-column height alignment: col 1 overflows initial plot_h due to many min-height nodes;
        # col 0 and col 2 (identical single node) MUST share the exact same vertical midpoint!
        tall_mid_nodes = [{'id': 'src', 'col': 0}] + [
            {'id': f'm{i}', 'col': 1} for i in range(10)
        ] + [{'id': 'dst', 'col': 2}]
        tall_mid_flows = [
            {'from': 'src', 'to': f'm{i}', 'value': 10} for i in range(10)
        ] + [
            {'from': f'm{i}', 'to': 'dst', 'value': 10} for i in range(10)
        ]
        _sk_a, _raw_a, hinh_a, _la_a, _goc_a = VCORE.dung([
            {'t': 'sankey', 'id': 'sk_align', 'x': 0, 'y': 0, 'w': 660, 'h': 220, 'nodes': tall_mid_nodes, 'flows': tall_mid_flows},
        ])
        mid_col0 = hinh_a['src']['y'] + hinh_a['src']['h'] / 2.0
        mid_col2 = hinh_a['dst']['y'] + hinh_a['dst']['h'] / 2.0
        mid_col1_top = min(hinh_a[f'm{i}']['y'] for i in range(10))
        mid_col1_bot = max(hinh_a[f'm{i}']['y'] + hinh_a[f'm{i}']['h'] for i in range(10))
        mid_col1 = (mid_col1_top + mid_col1_bot) / 2.0
        assert mid_col0 == pytest.approx(mid_col2, abs=0.5)
        assert mid_col0 == pytest.approx(mid_col1, abs=0.5)

    def test_matrix_quadrant_bool_rejected_by_schema_and_ignored_as_int_in_macro(self):
        bad_spec = {
            'elements': [
                {'t': 'matrix', 'id': 'mb', 'x': 0, 'y': 0, 'items': [{'id': 'it', 'label': 'BoolQ', 'quadrant': True}]},
            ],
        }
        errs, _ = VS.validate_spec(bad_spec, ve)
        assert errs

        # Direct Python call: quadrant=True must NOT be treated as int index 1 (tr); falls back to 0 (tl)
        _sk, _raw, hinh, _la, _goc = VCORE.dung(bad_spec['elements'])
        # tl is left half of matrix (x < center)
        cx_matrix = hinh['mb']['x'] + hinh['mb']['w'] / 2.0
        assert hinh['mb.it']['x'] < cx_matrix

    def test_code_none_and_empty_text_anchor_parity_and_no_literal_none(self):
        for txt_val in (None, ''):
            spec = {
                'elements': [
                    {'t': 'code', 'id': 'c_empty', 'x': 10, 'y': 10, 'text': txt_val},
                ],
            }
            declared: set[str] = set()
            VS._collect_declared_ids(spec['elements'], declared)
            assert 'c_empty' in declared
            assert not any(cid.startswith('c_empty.line.') for cid in declared)

            sk, raw, hinh, _la, _goc = VCORE.dung(spec['elements'])
            assert 'c_empty' in hinh
            assert not any(k.startswith('c_empty.line.') for k in hinh)
            for el in sk + raw:
                if isinstance(el.get('text'), str):
                    assert el['text'] != 'None'

        # Also check missing 'text' key completely
        spec_missing = {'elements': [{'t': 'code', 'id': 'c_omit', 'x': 10, 'y': 10}]}
        declared_m: set[str] = set()
        VS._collect_declared_ids(spec_missing['elements'], declared_m)
        assert not any(cid.startswith('c_omit.line.') for cid in declared_m)
        sk_m, _raw_m, hinh_m, _la_m, _goc_m = VCORE.dung(spec_missing['elements'])
        assert not any(k.startswith('c_omit.line.') for k in hinh_m)
        assert all(el.get('text') != 'None' for el in sk_m)

    def test_ve_facade_reexports_new_primitives(self):
        for fn_name in ('m_matrix', 'm_funnel', 'm_trace', 'm_sankey', 'm_wireframe'):
            assert hasattr(ve, fn_name) and callable(getattr(ve, fn_name))
            assert getattr(ve, fn_name) is getattr(VCORE, fn_name)
