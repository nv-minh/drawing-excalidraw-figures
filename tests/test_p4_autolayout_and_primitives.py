"""Phase P4a tests — Auto-DAG Layout & New Semantic/Diagram Primitives.

Covers:
1. Auto-DAG layout (`scripts/ve_autolayout.py`):
   - `dag-lr`, `dag-tb`, and dict config (`mode`, `rankGap`, `nodeGap`, `pad`, `align`)
   - Edge extraction from `arrow`, `pair`, `fanout`, `fanin`
   - DFS cycle breaking purely for ranking (never reverses actual arrow direction)
   - Barycenter crossing minimization
   - Disconnected component handling
   - Default `fromSide`/`toSide` and back-edge U-route hints
   - Auto-fit zone integration (`frame`, `cloudzone`, `k8s` namespace, `state` composite)
   - Zero overlapping boxes & deterministic coordinates
   - Schema acceptance of `layout` and omitted `x`/`y` when `layout` is set
2. All 13 new/extended primitives (`scripts/ve_extended.py` & `scripts/ve_core.py`):
   - `c4`, `k8s`, Cloud Provider Zones (`frame.zone` & `cloudzone`), `uml`, `state`,
     horizontal `swimlane`, enhanced `legend`, `brace`, `sticky`, `bubble`, `gantt`,
     `mindmap`, enhanced `bar` (horizontal/vertical/stacked), and `donut`
   - Schema validation, `build_spec` / `dung`, canonical `T.LIGHT` / `T.FILL_LIGHT`
     token hygiene (so `T.audit(svg) == []`), anchor creation, and static lint cleanliness.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'engine'))

import theme as T
import ve
import ve_autolayout as VAUTO
import ve_layout as VL
import ve_lint as VLT
import ve_schema as VS


ALLOWED_HEX = (
    {v.upper() for v in T.LIGHT.values()}
    | {v.upper() for v in T.FILL_LIGHT.values()}
    | {v.upper() for v in ve.LIT.values()}
    | {'TRANSPARENT', 'NONE'}
)


def _assert_canonical_colors(sk: list[dict], raw: list[dict]) -> None:
    """Assert every color emitted into skeleton/raw uses canonical theme tokens."""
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


def _bbox(hinh: dict, nid: str) -> tuple[float, float, float, float]:
    d = hinh[nid]
    return float(d['x']), float(d['y']), float(d['w']), float(d['h'])


def _assert_no_box_overlap(hinh: dict, ids: list[str], margin: float = 0.0) -> None:
    """Assert none of the named anchors overlap each other."""
    for i in range(len(ids)):
        ax, ay, aw, ah = _bbox(hinh, ids[i])
        for j in range(i + 1, len(ids)):
            bx, by, bw, bh = _bbox(hinh, ids[j])
            ov_x = min(ax + aw, bx + bw) - max(ax, bx)
            ov_y = min(ay + ah, by + bh) - max(ay, by)
            assert not (ov_x > -margin and ov_y > -margin), (
                f'Boxes {ids[i]}={_bbox(hinh, ids[i])} and {ids[j]}={_bbox(hinh, ids[j])} overlap '
                f'(ov_x={ov_x:.1f}, ov_y={ov_y:.1f})'
            )


def _compile_and_check(spec: dict, *, allow_lint_errors: bool = False) -> dict:
    errs, _warns = VS.validate_spec(spec, ve)
    assert errs == [], f'Schema validation failed: {errs}'
    res = ve.build_spec(spec, validate=True)
    _assert_canonical_colors(res['skeleton'], res['raw'])
    if not allow_lint_errors:
        conv = VLT._synth_conv(res['skeleton'], res['raw'])
        hard, _soft = VLT.soat(
            conv, res['hinh'], res['lint_arrows'], res['goc'], res['skeleton'],
            res['strategy'], spec_raw=res['elements'], ctx=res['ctx'],
        )
        assert hard == [], f'Unexpected hard lint errors: {hard}'
    return res


# ═══════════════════════════════ PART 1: AUTO-DAG LAYOUT ═══════════════════════════════

class TestAutoDagLayout:
    def test_dag_lr_ranks_flow_left_to_right_without_overlap(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'client', 'text': 'Client'},
                {'t': 'box', 'id': 'api', 'text': 'API Gateway'},
                {'t': 'box', 'id': 'auth', 'text': 'Auth Svc'},
                {'t': 'box', 'id': 'orders', 'text': 'Orders Svc'},
                {'t': 'box', 'id': 'db', 'text': 'Primary DB'},
                {'t': 'arrow', 'from': 'client', 'to': 'api'},
                {'t': 'fanout', 'from': 'api', 'to': ['auth', 'orders']},
                {'t': 'fanin', 'from': ['auth', 'orders'], 'to': 'db'},
            ],
        }
        res = _compile_and_check(spec)
        hinh = res['hinh']
        ids = ['client', 'api', 'auth', 'orders', 'db']
        for nid in ids:
            assert nid in hinh
        _assert_no_box_overlap(hinh, ids, margin=10)
        # Strict left-to-right rank progression
        assert _bbox(hinh, 'client')[0] < _bbox(hinh, 'api')[0]
        assert _bbox(hinh, 'api')[0] < _bbox(hinh, 'auth')[0]
        assert _bbox(hinh, 'api')[0] < _bbox(hinh, 'orders')[0]
        assert _bbox(hinh, 'auth')[0] < _bbox(hinh, 'db')[0]
        assert _bbox(hinh, 'orders')[0] < _bbox(hinh, 'db')[0]
        # Default sides assigned cleanly for dag-lr
        arr = next(e for e in res['goc'] if e.get('t') == 'arrow' and e.get('from') == 'client' and e.get('to') == 'api')
        assert arr.get('fromSide') == 'right'
        assert arr.get('toSide') == 'left'

    def test_dag_tb_ranks_flow_top_to_bottom_and_supports_pair(self):
        spec = {
            'layout': 'dag-tb',
            'elements': [
                {'t': 'box', 'id': 'web', 'text': 'Web UI'},
                {'t': 'box', 'id': 'bff', 'text': 'BFF'},
                {'t': 'box', 'id': 'store', 'text': 'Store'},
                {'t': 'pair', 'from': 'web', 'to': 'bff', 'req': 'POST', 'res': '200'},
                {'t': 'arrow', 'from': 'bff', 'to': 'store'},
            ],
        }
        res = _compile_and_check(spec)
        hinh = res['hinh']
        _assert_no_box_overlap(hinh, ['web', 'bff', 'store'], margin=10)
        assert _bbox(hinh, 'web')[1] < _bbox(hinh, 'bff')[1] < _bbox(hinh, 'store')[1]
        arr = next(e for e in res['goc'] if e.get('t') == 'arrow' and e.get('from') == 'bff' and e.get('to') == 'store')
        assert arr.get('fromSide') == 'bottom'
        assert arr.get('toSide') == 'top'

    def test_layout_dict_config_rankgap_nodegap_pad_align(self):
        spec = {
            'layout': {'mode': 'dag-lr', 'rankGap': 140, 'nodeGap': 64, 'pad': 90, 'align': 'start'},
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'Entry', 'w': 140, 'h': 50},
                {'t': 'box', 'id': 'b1', 'text': 'Branch 1', 'w': 140, 'h': 50},
                {'t': 'box', 'id': 'b2', 'text': 'Branch 2', 'w': 140, 'h': 50},
                {'t': 'arrow', 'from': 'a', 'to': 'b1'},
                {'t': 'arrow', 'from': 'a', 'to': 'b2'},
            ],
        }
        res = _compile_and_check(spec)
        hinh = res['hinh']
        _assert_no_box_overlap(hinh, ['a', 'b1', 'b2'], margin=20)
        # Pad & rankGap honored
        assert _bbox(hinh, 'a')[0] == pytest.approx(90, abs=1)
        assert _bbox(hinh, 'b1')[0] - (_bbox(hinh, 'a')[0] + _bbox(hinh, 'a')[2]) >= 135
        # Node gap between b1 and b2
        ys = sorted([_bbox(hinh, 'b1')[1], _bbox(hinh, 'b2')[1]])
        assert ys[1] - (ys[0] + 50) >= 60
        # align == 'start' aligns top of rank 0 with top of rank 1
        assert _bbox(hinh, 'a')[1] == pytest.approx(ys[0], abs=1)

    def test_cycle_breaking_preserves_arrow_direction_and_routes_back_edge(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'n1', 'text': 'Fetch'},
                {'t': 'box', 'id': 'n2', 'text': 'Validate'},
                {'t': 'box', 'id': 'n3', 'text': 'Retry'},
                {'t': 'box', 'id': 'n4', 'text': 'Done'},
                {'t': 'arrow', 'from': 'n1', 'to': 'n2'},
                {'t': 'arrow', 'from': 'n2', 'to': 'n3'},
                {'t': 'arrow', 'from': 'n3', 'to': 'n1', 'label': 'retry'},
                {'t': 'arrow', 'from': 'n2', 'to': 'n4'},
            ],
        }
        res = _compile_and_check(spec)
        hinh = res['hinh']
        _assert_no_box_overlap(hinh, ['n1', 'n2', 'n3', 'n4'], margin=10)
        assert _bbox(hinh, 'n1')[0] < _bbox(hinh, 'n2')[0] < _bbox(hinh, 'n3')[0]
        # Verify the back-edge retains its exact original direction and gets a U-route hint
        back = next(e for e in res['goc'] if e.get('t') == 'arrow' and e.get('label') == 'retry')
        assert back['from'] == 'n3'
        assert back['to'] == 'n1'
        assert back.get('route') in ('u-top', 'u-bottom')

    def test_barycenter_crossing_minimization_uncrosses_bipartite_edges(self):
        # Input order has B1 before B2, yet A1 -> B2 and A2 -> B1.
        # Barycenter ordering should reorder rank 1 so B2 sits above B1 (matching A1 above A2).
        els = [
            {'t': 'box', 'id': 'a1', 'text': 'A1'},
            {'t': 'box', 'id': 'a2', 'text': 'A2'},
            {'t': 'box', 'id': 'b1', 'text': 'B1'},
            {'t': 'box', 'id': 'b2', 'text': 'B2'},
            {'t': 'arrow', 'from': 'a1', 'to': 'b2'},
            {'t': 'arrow', 'from': 'a2', 'to': 'b1'},
        ]
        res = _compile_and_check({'layout': 'dag-lr', 'elements': els})
        hinh = res['hinh']
        # A1 above A2 => B2 must be above B1 (same relative vertical ordering => zero crossings)
        assert (_bbox(hinh, 'a1')[1] < _bbox(hinh, 'a2')[1]) == (_bbox(hinh, 'b2')[1] < _bbox(hinh, 'b1')[1])

    def test_disconnected_components_do_not_overlap(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'box', 'id': 'c1a', 'text': 'Comp 1A'},
                {'t': 'box', 'id': 'c1b', 'text': 'Comp 1B'},
                {'t': 'box', 'id': 'c2a', 'text': 'Comp 2A'},
                {'t': 'box', 'id': 'c2b', 'text': 'Comp 2B'},
                {'t': 'arrow', 'from': 'c1a', 'to': 'c1b'},
                {'t': 'arrow', 'from': 'c2a', 'to': 'c2b'},
            ],
        }
        res = _compile_and_check(spec)
        _assert_no_box_overlap(res['hinh'], ['c1a', 'c1b', 'c2a', 'c2b'], margin=10)

    def test_zones_autofit_auto_laid_out_children(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'frame', 'id': 'vpc', 'zone': 'aws-vpc', 'title': 'Prod VPC', 'contains': ['az1', 'db']},
                {'t': 'cloudzone', 'id': 'az1', 'zone': 'aws-az', 'title': 'AZ-a', 'contains': ['web', 'app']},
                {'t': 'box', 'id': 'web', 'text': 'Web'},
                {'t': 'box', 'id': 'app', 'text': 'App'},
                {'t': 'box', 'id': 'db', 'text': 'DB'},
                {'t': 'arrow', 'from': 'web', 'to': 'app'},
                {'t': 'arrow', 'from': 'app', 'to': 'db'},
            ],
        }
        res = _compile_and_check(spec)
        hinh = res['hinh']
        _assert_no_box_overlap(hinh, ['web', 'app', 'db'], margin=10)
        # az1 wraps web & app
        ax, ay, aw, ah = _bbox(hinh, 'az1')
        for cid in ('web', 'app'):
            cx, cy, cw, ch = _bbox(hinh, cid)
            assert ax <= cx and ay <= cy
            assert ax + aw >= cx + cw and ay + ah >= cy + ch
        # vpc wraps az1 & db
        vx, vy, vw, vh = _bbox(hinh, 'vpc')
        for cid in ('az1', 'db'):
            cx, cy, cw, ch = _bbox(hinh, cid)
            assert vx <= cx and vy <= cy
            assert vx + vw >= cx + cw and vy + vh >= cy + ch

    def test_deterministic_layout_and_schema_omitted_coords(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'c4', 'id': 'u', 'kind': 'person', 'title': 'User'},
                {'t': 'c4', 'id': 's', 'kind': 'container', 'title': 'API', 'tech': 'Go'},
                {'t': 'arrow', 'from': 'u', 'to': 's'},
            ],
        }
        r1 = ve.build_spec(spec, validate=True)
        r2 = ve.build_spec(spec, validate=True)
        assert r1['hinh'] == r2['hinh']
        assert r1['skeleton'] == r2['skeleton']

        # Without layout, omitted x/y fails schema validation
        no_layout = {'elements': [{'t': 'box', 'id': 'a', 'text': 'No coords'}]}
        errs, _ = VS.validate_spec(no_layout, ve)
        assert any("missing required 'x'" in e or "missing required 'y'" in e for e in errs)

        # Invalid layout value fails schema validation
        bad_layout = {'layout': 'force-directed', 'elements': [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'text': 'A'}]}
        errs2, _ = VS.validate_spec(bad_layout, ve)
        assert errs2, 'Expected schema error for invalid layout mode'


# ═══════════════════════════════ PART 2: NEW PRIMITIVES & EXTENSIONS ═══════════════════════════════

class TestC4AndK8sAndCloudZones:
    def test_c4_all_kinds_and_badges(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'c4', 'id': 'p', 'kind': 'person', 'title': 'Customer', 'desc': 'Places orders'},
                {'t': 'c4', 'id': 'sys', 'kind': 'system', 'title': 'Storefront', 'desc': 'Core e-commerce'},
                {'t': 'c4', 'id': 'ctr', 'kind': 'container', 'title': 'Checkout API', 'tech': 'Go / gRPC', 'badge': 'v2'},
                {'t': 'c4', 'id': 'cmp', 'kind': 'component', 'title': 'Tax Calc', 'tech': 'Rust', 'tags': ['stateless']},
                {'t': 'c4', 'id': 'ext', 'kind': 'external', 'title': 'Stripe API', 'tech': 'HTTPS'},
                {'t': 'arrow', 'from': 'p', 'to': 'sys'},
                {'t': 'arrow', 'from': 'sys', 'to': 'ctr'},
                {'t': 'arrow', 'from': 'ctr', 'to': 'cmp'},
                {'t': 'arrow', 'from': 'cmp', 'to': 'ext'},
            ],
        }
        res = _compile_and_check(spec)
        for nid in ('p', 'sys', 'ctr', 'cmp', 'ext'):
            assert nid in res['hinh']
        # External C4 node uses dashed stroke on its body shape
        ext_body = next(e for e in res['skeleton'] if e.get('id', '').startswith('ext') and e.get('type') == 'rectangle')
        assert ext_body.get('strokeStyle') == 'dashed'

    def test_k8s_all_kinds_and_namespace_contains(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'k8s', 'id': 'ns', 'kind': 'namespace', 'title': 'prod-checkout',
                 'contains': ['ing', 'svc', 'dep', 'pod', 'sts', 'pvc', 'sec', 'cm', 'cj']},
                {'t': 'k8s', 'id': 'ing', 'kind': 'ingress', 'title': 'api.shop.io'},
                {'t': 'k8s', 'id': 'svc', 'kind': 'svc', 'title': 'checkout-svc'},
                {'t': 'k8s', 'id': 'dep', 'kind': 'deployment', 'title': 'checkout-api', 'replicas': 3},
                {'t': 'k8s', 'id': 'pod', 'kind': 'pod', 'title': 'worker-0'},
                {'t': 'k8s', 'id': 'sts', 'kind': 'statefulset', 'title': 'pg-primary'},
                {'t': 'k8s', 'id': 'pvc', 'kind': 'pvc', 'title': 'pg-data'},
                {'t': 'k8s', 'id': 'sec', 'kind': 'secret', 'title': 'stripe-key'},
                {'t': 'k8s', 'id': 'cm', 'kind': 'configmap', 'title': 'app-cfg'},
                {'t': 'k8s', 'id': 'cj', 'kind': 'cronjob', 'title': 'nightly-sync'},
                {'t': 'arrow', 'from': 'ing', 'to': 'svc'},
                {'t': 'arrow', 'from': 'svc', 'to': 'dep'},
                {'t': 'arrow', 'from': 'dep', 'to': 'pod'},
                {'t': 'arrow', 'from': 'pod', 'to': 'sts'},
                {'t': 'arrow', 'from': 'sts', 'to': 'pvc'},
                {'t': 'arrow', 'from': 'dep', 'to': 'sec'},
                {'t': 'arrow', 'from': 'dep', 'to': 'cm'},
                {'t': 'arrow', 'from': 'cj', 'to': 'sts'},
            ],
        }
        res = _compile_and_check(spec)
        assert 'ns' in res['hinh']
        nx, ny, nw, nh = _bbox(res['hinh'], 'ns')
        for cid in ('ing', 'svc', 'dep', 'pod', 'sts', 'pvc', 'sec', 'cm', 'cj'):
            cx, cy, cw, ch = _bbox(res['hinh'], cid)
            assert nx <= cx and ny <= cy and nx + nw >= cx + cw and ny + nh >= cy + ch

    @pytest.mark.parametrize('zone_name', [
        'aws-account', 'aws-vpc', 'aws-az', 'gcp-project', 'gcp-vpc', 'azure-vnet', 'k8s-namespace',
    ])
    def test_cloud_provider_zones_frame_and_cloudzone_alias(self, zone_name):
        spec = {
            'elements': [
                {'t': 'frame', 'id': 'f1', 'zone': zone_name, 'title': f'Frame {zone_name}', 'contains': ['n1']},
                {'t': 'box', 'id': 'n1', 'x': 80, 'y': 90, 'w': 140, 'h': 54, 'text': 'Workload'},
                {'t': 'cloudzone', 'id': 'z2', 'zone': zone_name, 'title': f'Zone {zone_name}', 'contains': ['n2']},
                {'t': 'box', 'id': 'n2', 'x': 360, 'y': 90, 'w': 140, 'h': 54, 'text': 'Replica'},
            ],
        }
        res = _compile_and_check(spec)
        assert 'f1' in res['hinh'] and 'z2' in res['hinh']
        assert zone_name in VL.CLOUD_ZONE_META


class TestUmlAndState:
    def test_uml_class_interface_abstract_component(self):
        spec = {
            'elements': [
                {
                    't': 'uml', 'id': 'cls', 'kind': 'class', 'x': 40, 'y': 40,
                    'title': 'Order',
                    'attributes': ['+ id: UUID', '- total: Decimal', '# items: LineItem[]'],
                    'methods': ['+ addItem(item): void', '+ submit(): Receipt'],
                },
                {
                    't': 'uml', 'id': 'iface', 'kind': 'interface', 'x': 320, 'y': 40,
                    'title': 'PaymentGateway',
                    'methods': ['+ charge(amount): TxId', '+ refund(txId): bool'],
                },
                {
                    't': 'uml', 'id': 'abs', 'kind': 'abstract', 'x': 600, 'y': 40,
                    'title': 'BaseRepository',
                    'attributes': ['# pool: ConnPool'],
                    'methods': ['+ findById(id): Entity'],
                },
                {
                    't': 'uml', 'id': 'comp', 'kind': 'component', 'x': 320, 'y': 260,
                    'title': 'BillingEngine',
                    'attributes': ['version: 3.1'],
                    'methods': ['InvoicePort', 'WebhookPort'],
                },
                {'t': 'arrow', 'from': 'cls', 'to': 'iface', 'dashed': True},
            ],
        }
        res = _compile_and_check(spec)
        for nid in ('cls', 'iface', 'abs', 'comp'):
            assert nid in res['hinh']
            assert _bbox(res['hinh'], nid)[3] >= 70

    def test_state_all_kinds_and_composite_contains(self):
        spec = {
            'elements': [
                {'t': 'state', 'id': 'init', 'kind': 'initial', 'x': 40, 'y': 110},
                {'t': 'state', 'id': 'comp', 'kind': 'composite', 'title': 'Active Order',
                 'contains': ['pending', 'chk', 'paid']},
                {'t': 'state', 'id': 'pending', 'kind': 'state', 'x': 150, 'y': 95,
                 'title': 'Pending', 'entry': 'reserveStock()', 'do': 'awaitPayment()'},
                {'t': 'state', 'id': 'chk', 'kind': 'choice', 'x': 390, 'y': 102},
                {'t': 'state', 'id': 'paid', 'kind': 'state', 'x': 490, 'y': 95,
                 'title': 'Paid', 'actions': ['exit / emitPaid()']},
                {'t': 'state', 'id': 'fin', 'kind': 'final', 'x': 730, 'y': 110},
                {'t': 'arrow', 'from': 'init', 'to': 'pending'},
                {'t': 'arrow', 'from': 'pending', 'to': 'chk'},
                {'t': 'arrow', 'from': 'chk', 'to': 'paid', 'label': 'ok'},
                {'t': 'arrow', 'from': 'paid', 'to': 'fin'},
            ],
        }
        res = _compile_and_check(spec)
        for nid in ('init', 'comp', 'pending', 'chk', 'paid', 'fin'):
            assert nid in res['hinh']
        cx, cy, cw, ch = _bbox(res['hinh'], 'comp')
        for sub in ('pending', 'chk', 'paid'):
            sx, sy, sw, sh = _bbox(res['hinh'], sub)
            assert cx <= sx and cy <= sy and cx + cw >= sx + sw and cy + ch >= sy + sh


class TestSwimlaneAndLegendExtensions:
    def test_horizontal_swimlane_and_vertical_backward_compat(self):
        horiz = {
            'elements': [
                {
                    't': 'swimlane', 'id': 'sw_h', 'dir': 'horizontal', 'x': 40, 'y': 40,
                    'lanes': [
                        {'id': 'client', 'label': 'Client', 'color': 'l4'},
                        {'id': 'api', 'label': 'API', 'color': 'l3'},
                    ],
                    'nodes': [
                        {'id': 's1', 'lane': 'client', 'col': 0, 'text': 'Submit'},
                        {'id': 's2', 'lane': 'api', 'col': 1, 'text': 'Validate'},
                        {'id': 's3', 'lane': 'api', 'col': 2, 'text': 'Persist'},
                    ],
                    'edges': [
                        {'from': 's1', 'to': 's2'},
                        {'from': 's2', 'to': 's3'},
                    ],
                },
            ],
        }
        res_h = _compile_and_check(horiz)
        # In horizontal mode: lanes stacked vertically, nodes flow left -> right
        assert _bbox(res_h['hinh'], 's1')[0] < _bbox(res_h['hinh'], 's2')[0] < _bbox(res_h['hinh'], 's3')[0]
        assert _bbox(res_h['hinh'], 's1')[1] < _bbox(res_h['hinh'], 's2')[1]

        # Legacy vertical swimlane still works identically
        vert = {
            'elements': [
                {
                    't': 'swimlane', 'id': 'sw_v', 'x': 40, 'y': 40,
                    'lanes': [
                        {'id': 'a', 'label': 'Lane A', 'color': 'l4'},
                        {'id': 'b', 'label': 'Lane B', 'color': 'node'},
                    ],
                    'nodes': [
                        {'id': 'v1', 'lane': 'a', 'row': 0, 'text': 'Start'},
                        {'id': 'v2', 'lane': 'b', 'row': 1, 'text': 'Finish'},
                    ],
                    'edges': [{'from': 'v1', 'to': 'v2'}],
                },
            ],
        }
        res_v = _compile_and_check(vert)
        assert _bbox(res_v['hinh'], 'v1')[1] < _bbox(res_v['hinh'], 'v2')[1]
        assert _bbox(res_v['hinh'], 'v1')[0] < _bbox(res_v['hinh'], 'v2')[0]

    def test_enhanced_legend_and_legacy_compat(self):
        spec = {
            'elements': [
                {
                    't': 'legend', 'id': 'leg1', 'x': 40, 'y': 40,
                    'title': 'Map Key', 'box': True, 'cols': 2,
                    'items': [
                        {'kind': 'box', 'color': 'l4', 'label': 'Service'},
                        {'kind': 'line', 'color': 'l3', 'label': 'Sync call'},
                        {'kind': 'dashed', 'color': 'warn', 'label': 'Async event'},
                        {'kind': 'double', 'color': 'l6', 'label': 'Stream'},
                        {'kind': 'dot', 'color': 'err', 'label': 'Alert'},
                        {'kind': 'icon', 'icon': 'kubernetes', 'color': 'node', 'label': 'K8s'},
                    ],
                },
                # Legacy unframed horizontal legend
                {
                    't': 'legend', 'x': 40, 'y': 220,
                    'items': [
                        {'color': 'l4', 'label': 'Legacy A'},
                        {'color': 'node', 'label': 'Legacy B'},
                    ],
                },
            ],
        }
        res = _compile_and_check(spec)
        assert 'leg1' in res['hinh']


class TestAnnotationsBraceStickyBubble:
    def test_brace_all_sides_and_targets_autospan(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'b1', 'x': 120, 'y': 100, 'w': 140, 'h': 50, 'text': 'Node 1'},
                {'t': 'box', 'id': 'b2', 'x': 120, 'y': 180, 'w': 140, 'h': 50, 'text': 'Node 2'},
                {'t': 'brace', 'id': 'br_r', 'side': 'right', 'targets': ['b1', 'b2'], 'text': 'Cluster', 'sub': '2x'},
                {'t': 'brace', 'id': 'br_l', 'side': 'left', 'targets': ['b1', 'b2'], 'text': 'Tier'},
                {'t': 'brace', 'id': 'br_t', 'side': 'top', 'x': 420, 'y': 80, 'w': 180, 'h': 22, 'text': 'Top span'},
                {'t': 'brace', 'id': 'br_b', 'side': 'bottom', 'x': 420, 'y': 180, 'w': 180, 'h': 22, 'text': 'Bottom span'},
            ],
        }
        res = _compile_and_check(spec)
        for bid in ('br_r', 'br_l', 'br_t', 'br_b'):
            assert bid in res['hinh']
        # Right brace sits to the right of b1/b2 and spans their full vertical range
        bx, by, _bw, bh = _bbox(res['hinh'], 'br_r')
        assert bx >= 120 + 140
        assert by <= 105 and by + bh >= 225

    def test_sticky_and_bubble_with_tails_and_to_target(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'svc', 'x': 40, 'y': 120, 'w': 150, 'h': 56, 'text': 'Auth API'},
                {'t': 'sticky', 'id': 'st1', 'x': 40, 'y': 240, 'w': 190, 'title': 'TODO',
                 'text': 'Rotate signing keys quarterly.', 'author': 'SecOps'},
                {'t': 'bubble', 'id': 'bb1', 'x': 240, 'y': 40, 'w': 190, 'to': 'svc',
                 'text': 'Checks JWT exp + kid!'},
                {'t': 'bubble', 'id': 'bb2', 'x': 470, 'y': 40, 'w': 180, 'tail': 'bl',
                 'text': 'Explicit tail corner'},
                {'t': 'bubble', 'id': 'bb3', 'x': 470, 'y': 180, 'w': 180, 'tail': 'thought',
                 'text': 'Thinking about cache TTL'},
            ],
        }
        res = _compile_and_check(spec)
        for nid in ('st1', 'bb1', 'bb2', 'bb3'):
            assert nid in res['hinh']


class TestDiagramsAndChartsGanttMindmapBarDonut:
    def test_gantt_timeline_groups_milestones_today_and_deps(self):
        spec = {
            'elements': [
                {
                    't': 'gantt', 'id': 'roadmap', 'x': 40, 'y': 40, 'w': 740,
                    'title': 'Q3 Release Plan', 'unit': 'W', 'today': 4.5,
                    'tasks': [
                        {'id': 't1', 'label': 'Spec & RFC', 'start': 0, 'end': 2, 'group': 'Design', 'color': 'l4'},
                        {'id': 't2', 'label': 'API Build', 'start': 2, 'end': 5, 'group': 'Build', 'color': 'l3', 'dependsOn': ['t1']},
                        {'id': 't3', 'label': 'QA Gate', 'start': 5, 'end': 7, 'group': 'Build', 'color': 'l6', 'dependsOn': 't2'},
                        {'id': 't4', 'label': 'GA Launch', 'start': 7, 'end': 7, 'group': 'Ship', 'milestone': True, 'color': 'warn', 'dependsOn': 't3'},
                    ],
                },
            ],
        }
        res = _compile_and_check(spec)
        assert 'roadmap' in res['hinh']
        for tid in ('t1', 't2', 't3', 't4'):
            assert tid in res['hinh']
        assert _bbox(res['hinh'], 't1')[0] < _bbox(res['hinh'], 't2')[0] < _bbox(res['hinh'], 't3')[0] < _bbox(res['hinh'], 't4')[0]

    @pytest.mark.parametrize('layout_mode', ['radial', 'right', 'left'])
    def test_mindmap_layouts_zero_node_overlap(self, layout_mode):
        spec = {
            'elements': [
                {
                    't': 'mindmap', 'id': 'mm', 'x': 40, 'y': 40, 'layout': layout_mode,
                    'root': {'id': 'root', 'label': 'Observability'},
                    'children': [
                        {'id': 'm_log', 'label': 'Logs', 'children': [
                            {'id': 'm_json', 'label': 'Structured JSON'},
                            {'id': 'm_ret', 'label': 'Retention'},
                        ]},
                        {'id': 'm_met', 'label': 'Metrics', 'children': [
                            {'id': 'm_prom', 'label': 'Prometheus'},
                            {'id': 'm_slo', 'label': 'SLO Alerts'},
                        ]},
                        {'id': 'm_trc', 'label': 'Traces', 'children': [
                            {'id': 'm_otel', 'label': 'OpenTelemetry'},
                        ]},
                        {'id': 'm_prf', 'label': 'Profiles'},
                    ],
                },
            ],
        }
        res = _compile_and_check(spec)
        node_ids = ['root', 'm_log', 'm_json', 'm_ret', 'm_met', 'm_prom', 'm_slo', 'm_trc', 'm_otel', 'm_prf']
        for nid in node_ids:
            assert nid in res['hinh']
        _assert_no_box_overlap(res['hinh'], node_ids, margin=2)

    def test_bar_vertical_horizontal_and_stacked(self):
        spec = {
            'elements': [
                {
                    't': 'bar', 'id': 'b_vert', 'x': 40, 'y': 40, 'w': 320, 'h': 220,
                    'dir': 'vertical', 'title': 'Latency (ms)', 'unit': 'ms',
                    'bars': [
                        {'label': 'P50', 'value': 18, 'color': 'l4'},
                        {'label': 'P95', 'value': 62, 'color': 'l3'},
                        {'label': 'P99', 'value': 124, 'color': 'warn'},
                    ],
                },
                {
                    't': 'bar', 'id': 'b_horiz', 'x': 400, 'y': 40, 'w': 340, 'h': 220,
                    'dir': 'horizontal', 'title': 'Memory (MB)',
                    'bars': [
                        {'label': 'Cache', 'value': 340, 'color': 'l4'},
                        {'label': 'Index', 'value': 210, 'color': 'l6'},
                        {'label': 'Buffer', 'value': 95, 'color': 'node'},
                    ],
                },
                {
                    't': 'bar', 'id': 'b_stack', 'x': 40, 'y': 310, 'w': 420, 'h': 250,
                    'dir': 'vertical', 'stacked': True, 'title': 'Quarterly Spend',
                    'series': [
                        {'label': 'Compute', 'color': 'l4'},
                        {'label': 'Storage', 'color': 'l3'},
                        {'label': 'Egress', 'color': 'warn'},
                    ],
                    'bars': [
                        {'label': 'Q1', 'values': [40, 22, 10]},
                        {'label': 'Q2', 'values': [48, 26, 12]},
                        {'label': 'Q3', 'values': [55, 30, 14]},
                    ],
                },
            ],
        }
        res = _compile_and_check(spec)
        for bid in ('b_vert', 'b_horiz', 'b_stack'):
            assert bid in res['hinh']

    def test_donut_and_pie_variants(self):
        spec = {
            'elements': [
                {
                    't': 'donut', 'id': 'd1', 'x': 40, 'y': 40, 'r': 95,
                    'title': 'Traffic Split', 'centerLabel': '100%', 'centerSub': '4.2M req',
                    'slices': [
                        {'label': 'API', 'value': 52, 'color': 'l4'},
                        {'label': 'Web', 'value': 28, 'color': 'l3'},
                        {'label': 'Mobile', 'value': 14, 'color': 'l6'},
                        {'label': 'Batch', 'value': 6, 'color': 'warn'},
                    ],
                },
                {
                    't': 'donut', 'id': 'pie1', 'x': 480, 'y': 40, 'r': 80,
                    'innerRatio': 0, 'legend': 'bottom', 'title': 'Full Pie',
                    'slices': [
                        {'label': 'Cache Hit', 'value': 84, 'color': 'node'},
                        {'label': 'Origin', 'value': 16, 'color': 'err'},
                    ],
                },
            ],
        }
        res = _compile_and_check(spec)
        assert 'd1' in res['hinh'] and 'pie1' in res['hinh']
