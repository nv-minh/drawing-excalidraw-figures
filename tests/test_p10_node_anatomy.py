"""Phase P10B tests — Production node anatomy: metrics strip, statusDot, tech pills, named ports, field-level ER anchors, clean cutout badges & universal replicas."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))

import ve  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_schema as VS  # noqa: E402


def test_rich_production_card_metrics_tech_status_replicas():
    spec = {
        'style': 'polished',
        'colorMode': 'cloud',
        'elements': [
            {
                't': 'node', 'id': 'orders', 'preset': 'aws-eks', 'variant': 'card',
                'x': 60, 'y': 60,
                'text': 'Order Service', 'sub': '3 AZs · Active',
                'statusDot': 'healthy', 'ribbon': 'v2.4', 'replicas': 3,
                'metrics': [['p99', '14ms'], ['RPS', '18k'], ['SLO', '99.95%']],
                'tech': ['Go', 'gRPC', 'PgBouncer'],
                'ports': {'left': ['HTTP', 'gRPC'], 'right': ['SQL', 'Kafka']},
            },
            {
                't': 'node', 'id': 'gw', 'preset': 'aws-apigateway', 'variant': 'card',
                'x': 440, 'y': 60,
                'text': 'Edge API', 'sub': 'Public Ingress',
                'ports': {'left': ['gRPC'], 'right': ['Out']},
            },
            {'t': 'arrow', 'from': 'orders:SQL', 'to': 'gw:gRPC', 'route': 'hvh', 'edgeKind': 'mtls'},
        ],
    }
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []

    ctx = VCORE.RenderContext.from_spec(spec)
    out, raw, hinh, lint_arrows, els = VCORE.dung(spec['elements'], ctx=ctx)

    # Rich card auto-sized to accommodate header + metrics + tech row
    assert hinh['orders']['h'] >= 135
    # Metrics texts & tabular-nums metadata emitted
    met_texts = [e for e in out if '~met~v' in str(e.get('id', ''))]
    assert len(met_texts) == 3
    assert all(e.get('customData', {}).get('veTab') is True for e in met_texts)
    # Tech pills emitted
    tech_els = [e for e in out if '~gly~tech' in str(e.get('id', ''))]
    assert len(tech_els) == 3
    # Status dot + ribbon + replicas stack emitted
    assert any('~gly~statD' in str(e.get('id', '')) for e in out)
    assert any('~gly~rib' in str(e.get('id', '')) for e in out)
    assert any('~gly~rep' in str(e.get('id', '')) for e in out)
    assert any('~gly~repst' in str(e.get('id', '')) for e in out)
    # Named ports sub-anchors registered with portSide & resolved by arrow
    assert 'orders:SQL' in hinh and hinh['orders:SQL']['portSide'] == 'right'
    assert 'gw:gRPC' in hinh and hinh['gw:gRPC']['portSide'] == 'left'
    assert len(lint_arrows) == 1
    pts = lint_arrows[0][2]
    assert abs(pts[0][1] - (hinh['orders:SQL']['y'] + 4)) < 2.0
    assert abs(pts[-1][1] - (hinh['gw:gRPC']['y'] + 4)) < 2.0


def test_entity_field_level_anchors_and_badge_pos():
    spec = {
        'style': 'clean',
        'elements': [
            {'t': 'entity', 'id': 'orders', 'x': 40, 'y': 40, 'w': 200, 'name': 'orders',
             'fields': ['PK id uuid', 'FK user_id uuid', 'total_cents int']},
            {'t': 'entity', 'id': 'users', 'x': 340, 'y': 40, 'w': 200, 'name': 'users',
             'fields': ['PK id uuid', 'email text']},
            {'t': 'arrow', 'from': 'orders.user_id', 'to': 'users.id', 'fromSide': 'right', 'toSide': 'left',
             'head': 'one', 'tail': 'many', 'route': 'hvh'},
            {'t': 'node', 'id': 'db_clean', 'preset': 'aws-dynamodb', 'x': 600, 'y': 40, 'badgePos': 'none'},
            {'t': 'node', 'id': 'db_tr', 'preset': 'aws-s3', 'x': 740, 'y': 40, 'badgePos': 'top-right'},
        ],
    }
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [] and warns == []

    ctx = VCORE.RenderContext.from_spec(spec)
    out, raw, hinh, lint_arrows, els = VCORE.dung(spec['elements'], ctx=ctx)

    # Field anchors registered both by canonical name and by row index
    assert 'orders.user_id' in hinh and 'orders.1' in hinh
    assert 'users.id' in hinh and 'users.0' in hinh
    assert hinh['orders.user_id']['y'] > hinh['orders.id']['y']
    # badgePos='none' emits zero ~ico~ elements for db_clean, whereas db_tr emits one near top
    assert not any(str(e.get('id', '')).startswith('db_clean~ico~') for e in out)
    tr_bg = [e for e in out if str(e.get('id', '')) == 'db_tr~ico~bg']
    assert len(tr_bg) == 1 and tr_bg[0]['y'] < 55
