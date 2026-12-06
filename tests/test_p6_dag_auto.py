"""Phase P6 Item #1 tests — Auto-Aspect & Smart Orientation (`layout: "dag-auto"` + label-aware `gap`).

Covers:
  1. Wide 4–5 hop chains under default blog `col=666` automatically choose compact vertical layout
     (`dag-tb`) so smallest rendered text stays >= 8.0px (verified via `ve_core.dung()` + `ve_lint.soat()`).
  2. Same 4-hop chain under wide `target: "slide"` / `col=1200` stays horizontal `dag-lr`.
  3. Short 2–3 hop diagrams & wide fan-outs stay clean horizontal `dag-lr` under default blog `col=666`.
  4. Ultra-long 7–8 hop pure chains fold into clean serpentine rows when both LR and TB overflow.
  5. Label-aware inter-layer gap widening: long edge labels like `"shop.example.com/api"` widen only
     their boundary (capped sensibly <= 240px) so `ve_lint.soat()` emits ZERO crowded-arrow warnings;
     `dag-tb` labeled boundaries maintain vertical clearance >= 68px.
  6. Exported helpers `choose_dag_orientation(spec, col=..., target=...)` and `apply_autolayout(spec, ...)`.
  7. Schema validation for `"dag-auto"` & `labelAwareGap`, and zero drift in `assets/spec.schema.json`.
  8. Backward compatibility for `"dag-lr"` and `"dag-tb"` (including explicit pinned `rankGap`).
  9. Real 4-hop Kubernetes fixture (`Ingress -> Service -> Deployment -> PVC`) end-to-end:
     0 schema errors, 0 hard lint errors, 0 crowded-arrow warnings, smallest text >= 11px.
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

import ve  # noqa: E402
import ve_autolayout as VAUTO  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_importers_infra as VII  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_schema as VS  # noqa: E402


# ───────────────────────── Helpers ─────────────────────────

def _measure_compiled(spec: dict, *, ctx: VCORE.RenderContext | None = None) -> dict:
    """Validate, compile via `ve_core.dung()`, synthesize Excalidraw geometry, and run `ve_lint`."""
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [], f'Schema errors: {errs}'
    eff_ctx = ctx if ctx is not None else VCORE.RenderContext.from_spec(spec)
    sk, raw, hinh, lint_arrows, goc = VCORE.dung(spec['elements'], ctx=eff_ctx)
    conv = VL._synth_conv(sk, raw)

    xs, ys = [], []
    for e in conv:
        if e.get('points'):
            xs += [e['x'] + p[0] for p in e['points']]
            ys += [e['y'] + p[1] for p in e['points']]
        else:
            xs += [e['x'], e['x'] + e.get('width', 0)]
            ys += [e['y'], e['y'] + e.get('height', 0)]
    vb_w = (max(xs) - min(xs) + 32.0) if xs else 32.0
    vb_h = (max(ys) - min(ys) + 32.0) if ys else 32.0
    scale = min(1.0, eff_ctx.cot / max(vb_w, 1.0))
    text_sizes = [float(e.get('fontSize', 16)) for e in conv if e.get('type') == 'text' and not e.get('isDeleted')]
    min_fs = min(text_sizes) if text_sizes else 16.0
    eff_min_fs = min_fs * scale

    hard, nudges = VL.soat(
        conv, hinh, lint_arrows, goc, sk, spec.get('strategy'), spec_raw=spec['elements'], ctx=eff_ctx,
    )
    size_nudges = VL.kich_thuoc(conv, vb_w, vb_h, eff_ctx.cot, ctx=eff_ctx)
    return {
        'errs': errs,
        'warns': warns,
        'sk': sk,
        'raw': raw,
        'hinh': hinh,
        'goc': goc,
        'conv': conv,
        'w': vb_w,
        'h': vb_h,
        'scale': scale,
        'min_fs': min_fs,
        'eff_min_fs': eff_min_fs,
        'hard': hard,
        'nudges': nudges,
        'size_nudges': size_nudges,
        'ctx': eff_ctx,
    }


def _assert_no_overlap(hinh: dict, ids: list[str], margin: float = 4.0) -> None:
    for i in range(len(ids)):
        a = hinh[ids[i]]
        ax, ay, aw, ah = float(a['x']), float(a['y']), float(a['w']), float(a['h'])
        for j in range(i + 1, len(ids)):
            b = hinh[ids[j]]
            bx, by, bw, bh = float(b['x']), float(b['y']), float(b['w']), float(b['h'])
            ov_x = min(ax + aw, bx + bw) - max(ax, bx)
            ov_y = min(ay + ah, by + bh) - max(ay, by)
            assert not (ov_x > -margin and ov_y > -margin), (
                f'Boxes {ids[i]} and {ids[j]} overlap (ov_x={ov_x:.1f}, ov_y={ov_y:.1f})'
            )


def _chain_spec(n: int, *, layout='dag-auto', target=None, labels=None, size=14) -> dict:
    els = [{'t': 'box', 'id': f'n{i}', 'text': f'Service {i + 1}', 'w': 156, 'h': 64} for i in range(n)]
    for i in range(n - 1):
        arr = {'t': 'arrow', 'from': f'n{i}', 'to': f'n{i + 1}'}
        if labels and i < len(labels) and labels[i]:
            arr['text'] = labels[i]
            arr['size'] = size
        els.append(arr)
    spec: dict = {'layout': layout, 'elements': els}
    if target is not None:
        spec['target'] = target
    return spec


K8S_4HOP_YAML = """
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: shop-ing
  namespace: shop
spec:
  rules:
    - host: shop.example.com
      http:
        paths:
          - path: /api
            pathType: Prefix
            backend:
              service:
                name: api-svc
                port:
                  number: 80
---
apiVersion: v1
kind: Service
metadata:
  name: api-svc
  namespace: shop
spec:
  type: ClusterIP
  ports:
    - port: 80
      targetPort: 8080
  selector:
    app: shop-api
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: shop-api
  namespace: shop
spec:
  replicas: 3
  template:
    metadata:
      labels:
        app: shop-api
    spec:
      containers:
        - name: api
          image: nginx:1.27
      volumes:
        - name: uploads
          persistentVolumeClaim:
            claimName: shop-pvc
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: shop-pvc
  namespace: shop
spec:
  storageClassName: gp3
  resources:
    requests:
      storage: 20Gi
"""


# ═══════════════════════════ 1. ORIENTATION SELECTION ═══════════════════════════

class TestDagAutoOrientation:
    @pytest.mark.parametrize('hops', [4, 5])
    def test_wide_4_to_5_hop_chain_blog_picks_vertical_readable_layout(self, hops):
        spec = _chain_spec(hops, layout='dag-auto', labels=['shop.example.com/api', ':8080', 'gRPC', 'mount'])
        assert VAUTO.choose_dag_orientation(spec, col=666) == 'dag-tb'
        assert VAUTO.choose_dag_orientation(spec, target='blog') == 'dag-tb'

        res = _measure_compiled(spec)
        assert res['hard'] == []
        assert not any('no room left' in n for n in res['nudges'])
        assert res['eff_min_fs'] >= 8.5, f"Expected readable smallest text >= 8.5px, got {res['eff_min_fs']:.2f}px"
        assert res['w'] <= 666, f"Expected compact vertical width <= 666, got {res['w']:.1f}"

        ids = [f'n{i}' for i in range(hops)]
        _assert_no_overlap(res['hinh'], ids)
        ys = [res['hinh'][nid]['y'] for nid in ids]
        assert ys == sorted(ys) and ys[-1] > ys[0], f'Expected top-to-bottom progression, got ys={ys}'

    def test_same_4_hop_chain_under_slide_or_col_1200_stays_horizontal(self):
        spec_slide = _chain_spec(4, layout='dag-auto', target='slide', labels=['shop.example.com/api', ':8080', 'mount'])
        assert VAUTO.choose_dag_orientation(spec_slide) == 'dag-lr'
        assert VAUTO.choose_dag_orientation(_chain_spec(4, layout='dag-auto'), col=1200) == 'dag-lr'

        res = _measure_compiled(spec_slide)
        assert res['hard'] == []
        assert res['nudges'] == []
        assert res['eff_min_fs'] >= 11.0
        ids = ['n0', 'n1', 'n2', 'n3']
        _assert_no_overlap(res['hinh'], ids)
        xs = [res['hinh'][nid]['x'] for nid in ids]
        assert xs == sorted(xs) and xs[-1] > xs[0], f'Expected left-to-right progression on slide, got xs={xs}'

    @pytest.mark.parametrize('hops', [2, 3])
    def test_short_2_to_3_hop_diagram_stays_horizontal_dag_lr(self, hops):
        spec = _chain_spec(hops, layout='dag-auto')
        assert VAUTO.choose_dag_orientation(spec, col=666) == 'dag-lr'

        res = _measure_compiled(spec)
        assert res['hard'] == []
        assert res['eff_min_fs'] >= 11.0
        ids = [f'n{i}' for i in range(hops)]
        _assert_no_overlap(res['hinh'], ids)
        xs = [res['hinh'][nid]['x'] for nid in ids]
        assert xs == sorted(xs) and xs[-1] > xs[0], f'Expected horizontal progression for {hops}-hop, got xs={xs}'

    def test_wide_fanout_prefers_dag_lr_over_wide_dag_tb(self):
        spec = {
            'layout': 'dag-auto',
            'elements': (
                [{'t': 'box', 'id': 'hub', 'text': 'Event Bus', 'w': 150, 'h': 56}]
                + [{'t': 'box', 'id': f'w{i}', 'text': f'Consumer {i + 1}', 'w': 150, 'h': 56} for i in range(5)]
                + [{'t': 'fanout', 'from': 'hub', 'to': [f'w{i}' for i in range(5)]}]
            ),
        }
        assert VAUTO.choose_dag_orientation(spec, col=666) == 'dag-lr'
        res = _measure_compiled(spec)
        assert res['hard'] == []
        assert res['eff_min_fs'] >= 12.0
        assert res['hinh']['hub']['x'] < res['hinh']['w0']['x']

    def test_ultra_long_8_hop_chain_folds_serpentine_cleanly(self):
        spec = _chain_spec(8, layout='dag-auto', labels=[f'step {i + 1}' for i in range(7)], size=15)
        res = _measure_compiled(spec)
        assert res['hard'] == []
        assert res['nudges'] == []
        assert res['size_nudges'] == []
        assert res['eff_min_fs'] >= 12.0
        assert res['w'] <= 888 and res['h'] * res['scale'] <= 900

        ids = [f'n{i}' for i in range(8)]
        _assert_no_overlap(res['hinh'], ids)
        # Multiple distinct rows AND multiple distinct columns prove serpentine folding activated
        distinct_rows = len({round(res['hinh'][nid]['y']) for nid in ids})
        distinct_cols = len({round(res['hinh'][nid]['x']) for nid in ids})
        assert distinct_rows >= 2 and distinct_cols >= 2

    def test_paper_narrow_target_and_col_override_via_ctx(self):
        spec = _chain_spec(4, layout='dag-auto')
        assert VAUTO.choose_dag_orientation(spec, target='paper') == 'dag-tb'
        # Explicit RenderContext col=1200 overrides default article col=666
        ctx_wide = VCORE.RenderContext.from_spec(spec).copy(cot=1200)
        res = _measure_compiled(spec, ctx=ctx_wide)
        assert res['hinh']['n0']['x'] < res['hinh']['n1']['x'] < res['hinh']['n2']['x'] < res['hinh']['n3']['x']


# ═══════════════════════════ 2. LABEL-AWARE INTER-LAYER GAP ═══════════════════════════

class TestLabelAwareGap:
    @pytest.mark.parametrize('layout_val', [
        'dag-auto',
        {'mode': 'dag-auto', 'rankGap': 72},
        'dag-lr',
    ])
    @pytest.mark.parametrize('font_size', [14, 16])
    def test_long_edge_label_widens_only_labeled_boundary_zero_soat_warnings(self, layout_val, font_size):
        spec = {
            'layout': layout_val,
            'target': 'slide',  # keep 3-hop horizontal so we directly verify horizontal label widening
            'elements': [
                {'t': 'box', 'id': 'ing', 'text': 'Ingress', 'w': 140, 'h': 56},
                {'t': 'box', 'id': 'svc', 'text': 'Service', 'w': 140, 'h': 56},
                {'t': 'box', 'id': 'dep', 'text': 'Deploy', 'w': 140, 'h': 56},
                {'t': 'arrow', 'from': 'ing', 'to': 'svc', 'text': 'shop.example.com/api', 'size': font_size},
                {'t': 'arrow', 'from': 'svc', 'to': 'dep'},
            ],
        }
        res = _measure_compiled(spec)
        assert res['hard'] == []
        assert not any('no room left' in n for n in res['nudges']), f'Unexpected crowded label nudge: {res["nudges"]}'
        assert not any('overlaps its own arrowhead' in n for n in res['nudges']), f'Arrowhead overlap: {res["nudges"]}'

        gap_labeled = res['hinh']['svc']['x'] - (res['hinh']['ing']['x'] + res['hinh']['ing']['w'])
        gap_unlabeled = res['hinh']['dep']['x'] - (res['hinh']['svc']['x'] + res['hinh']['svc']['w'])
        assert gap_labeled >= 195, f'Expected widened gap for long label, got {gap_labeled:.1f}'
        assert gap_labeled <= 240.5, f'Expected sensibly capped gap <= 240, got {gap_labeled:.1f}'
        assert gap_unlabeled < gap_labeled - 50, (
            f'Unlabeled boundary should stay compact ({gap_unlabeled:.1f} vs {gap_labeled:.1f})'
        )

    def test_absurdly_long_label_caps_gap_cleanly(self):
        spec = {
            'layout': 'dag-auto',
            'target': 'slide',
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'Source', 'w': 140, 'h': 56},
                {'t': 'box', 'id': 'b', 'text': 'Target', 'w': 140, 'h': 56},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'https://very-long-hostname.internal.example.com/v2/orders/checkout/confirm'},
            ],
        }
        res = _measure_compiled(spec)
        gap = res['hinh']['b']['x'] - (res['hinh']['a']['x'] + res['hinh']['a']['w'])
        assert gap <= 240.5, f'Expected gap capped <= 240px, got {gap:.1f}'

    def test_dag_tb_labeled_vertical_gap_respects_68px_floor(self):
        spec = {
            'layout': {'mode': 'dag-tb', 'rankGap': 48, 'labelAwareGap': True},
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'Ingress', 'w': 150, 'h': 56},
                {'t': 'box', 'id': 'b', 'text': 'Service', 'w': 150, 'h': 56},
                {'t': 'box', 'id': 'c', 'text': 'Pod', 'w': 150, 'h': 56},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'shop.example.com/api', 'size': 14},
                {'t': 'arrow', 'from': 'b', 'to': 'c'},
            ],
        }
        res = _measure_compiled(spec)
        assert res['hard'] == []
        assert res['nudges'] == []
        gap_labeled = res['hinh']['b']['y'] - (res['hinh']['a']['y'] + res['hinh']['a']['h'])
        gap_unlabeled = res['hinh']['c']['y'] - (res['hinh']['b']['y'] + res['hinh']['b']['h'])
        assert gap_labeled >= 68.0, f'Expected vertical labeled gap >= 68px, got {gap_labeled:.1f}'
        assert gap_unlabeled == pytest.approx(48.0, abs=1.0)

    def test_label_aware_gap_can_be_disabled_and_pinned_dag_lr_preserved(self):
        spec_pinned = {
            'layout': {'mode': 'dag-lr', 'rankGap': 108, 'nodeGap': 44, 'pad': 32},
            'elements': [
                {'t': 'box', 'id': 'a', 'text': 'A', 'w': 140, 'h': 56},
                {'t': 'box', 'id': 'b', 'text': 'B', 'w': 140, 'h': 56},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'shop.example.com/api'},
            ],
        }
        res_pinned = _measure_compiled(spec_pinned)
        gap_pinned = res_pinned['hinh']['b']['x'] - (res_pinned['hinh']['a']['x'] + res_pinned['hinh']['a']['w'])
        assert gap_pinned == pytest.approx(108.0, abs=1.0)

        spec_disabled = {
            'layout': {'mode': 'dag-auto', 'rankGap': 80, 'labelAwareGap': False},
            'target': 'slide',
            'elements': copy.deepcopy(spec_pinned['elements']),
        }
        res_dis = _measure_compiled(spec_disabled)
        gap_dis = res_dis['hinh']['b']['x'] - (res_dis['hinh']['a']['x'] + res_dis['hinh']['a']['w'])
        assert gap_dis == pytest.approx(80.0, abs=1.0)


# ═══════════════════════════ 3. PUBLIC HELPERS & SCHEMA ═══════════════════════════

class TestPublicHelpersAndSchema:
    def test_apply_autolayout_and_choose_dag_orientation_non_mutating(self):
        spec = _chain_spec(4, layout='dag-auto', labels=['shop.example.com/api', ':8080', 'mount'])
        snap = copy.deepcopy(spec)

        assert VAUTO.choose_dag_orientation(spec, col=666) == 'dag-tb'
        assert VAUTO.choose_dag_orientation(spec['elements'], col=1200) == 'dag-lr'
        assert spec == snap, 'choose_dag_orientation must not mutate caller spec'

        laid_blog = VAUTO.apply_autolayout(spec, col=666)
        laid_slide = VAUTO.apply_autolayout(spec, target='slide')
        assert spec == snap, 'apply_autolayout must not mutate caller spec'

        by_blog = {e['id']: e for e in laid_blog['elements'] if 'id' in e}
        by_slide = {e['id']: e for e in laid_slide['elements'] if 'id' in e}
        # Blog run placed vertically; slide run placed horizontally
        assert by_blog['n0']['y'] < by_blog['n1']['y'] < by_blog['n2']['y'] < by_blog['n3']['y']
        assert by_slide['n0']['x'] < by_slide['n1']['x'] < by_slide['n2']['x'] < by_slide['n3']['x']

    def test_schema_accepts_dag_auto_and_zero_drift_with_disk_schema(self):
        spec_str = _chain_spec(3, layout='dag-auto')
        errs, warns = VS.validate_spec(spec_str, ve, strict_keys=True)
        assert errs == [] and warns == []

        spec_obj = _chain_spec(3, layout={'mode': 'dag-auto', 'rankGap': 84, 'labelAwareGap': True})
        errs2, warns2 = VS.validate_spec(spec_obj, ve, strict_keys=True)
        assert errs2 == [] and warns2 == []

        spec_bad = _chain_spec(3, layout={'mode': 'dag-auto', 'labelAwareGap': 'yes'})
        errs3, _ = VS.validate_spec(spec_bad, ve, strict_keys=True)
        assert any('labelAwareGap' in e for e in errs3)

        schema_path = ROOT / 'assets' / 'spec.schema.json'
        on_disk = json.loads(schema_path.read_text(encoding='utf-8'))
        generated = VS.generate_json_schema(ve)
        assert on_disk == generated
        lay_oneof = on_disk['properties']['layout']['oneOf']
        assert 'dag-auto' in lay_oneof[0]['enum']
        assert 'dag-auto' in lay_oneof[1]['properties']['mode']['enum']
        assert 'labelAwareGap' in lay_oneof[1]['properties']

    def test_backward_compat_explicit_dag_lr_and_dag_tb(self):
        for mode in ('dag-lr', 'dag-tb'):
            spec = {
                'layout': mode,
                'elements': [
                    {'t': 'box', 'id': 'a', 'text': 'Start'},
                    {'t': 'box', 'id': 'b', 'text': 'Middle'},
                    {'t': 'box', 'id': 'c', 'text': 'End'},
                    {'t': 'arrow', 'from': 'a', 'to': 'b'},
                    {'t': 'arrow', 'from': 'b', 'to': 'c'},
                ],
            }
            res = _measure_compiled(spec)
            assert res['hard'] == []
            if mode == 'dag-lr':
                assert res['hinh']['a']['x'] < res['hinh']['b']['x'] < res['hinh']['c']['x']
            else:
                assert res['hinh']['a']['y'] < res['hinh']['b']['y'] < res['hinh']['c']['y']


# ═══════════════════════════ 4. REAL K8S 4-HOP END-TO-END ═══════════════════════════

class TestK8sFourHopEndToEnd:
    def test_k8s_4hop_chain_blog_and_slide_zero_errors_zero_crowded_warnings(self):
        spec = VII.import_k8s(K8S_4HOP_YAML)
        assert spec['layout'] == 'dag-auto'

        # 1. Default blog column (666px) -> auto-switches to vertical dag-tb, readable >= 11px, 0 warnings!
        res_blog = _measure_compiled(spec)
        assert res_blog['errs'] == [] and res_blog['warns'] == []
        assert res_blog['hard'] == []
        assert res_blog['nudges'] == [], f'Expected zero soat warnings on K8s 4-hop blog: {res_blog["nudges"]}'
        assert res_blog['size_nudges'] == [], f'Expected zero size warnings on K8s 4-hop blog: {res_blog["size_nudges"]}'
        assert res_blog['eff_min_fs'] >= 11.0, f"Smallest text must be >= 11px, got {res_blog['eff_min_fs']:.2f}px"

        k8s_ids = [e['id'] for e in spec['elements'] if e.get('t') == 'k8s']
        assert len(k8s_ids) == 4
        _assert_no_overlap(res_blog['hinh'], k8s_ids)
        # Vertical progression Ingress -> Service -> Deployment -> PVC
        ys = [res_blog['hinh'][nid]['y'] for nid in k8s_ids]
        assert ys == sorted(ys) and ys[-1] > ys[0]

        # 2. Same spec under target='slide' -> stays horizontal dag-lr with label-aware gap, 0 warnings!
        spec_slide = {**spec, 'target': 'slide'}
        res_slide = _measure_compiled(spec_slide)
        assert res_slide['errs'] == [] and res_slide['warns'] == []
        assert res_slide['hard'] == []
        assert res_slide['nudges'] == [], f'Expected zero soat warnings on K8s 4-hop slide: {res_slide["nudges"]}'
        assert res_slide['eff_min_fs'] >= 11.0
        _assert_no_overlap(res_slide['hinh'], k8s_ids)
        xs = [res_slide['hinh'][nid]['x'] for nid in k8s_ids]
        assert xs == sorted(xs) and xs[-1] > xs[0]
