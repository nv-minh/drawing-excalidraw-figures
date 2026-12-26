"""Comprehensive test suite for Wave 2 Track B:
  - Expanded 9-type Mermaid importer (`flowchart`/`graph`, `sequenceDiagram`,
    `erDiagram`, `stateDiagram`/`stateDiagram-v2`, `classDiagram`, `gantt`,
    `mindmap`, `pie`, `timeline`)
  - 5 new diagram/telemetry importers in `scripts/ve_importers_diagrams.py`:
    `import_otel`, `import_excalidraw`, `import_drawio`, `import_dot`, `import_dbml`
  - Unified `SUPPORTED_FORMATS`, `detect_format('auto')`, and `import_source()`
  - Security & quality invariants: 4 MiB input cap, nesting depth caps,
    XXE rejection (`<!DOCTYPE`/`<!ENTITY`), Draw.io zip-bomb protection,
    strict schema validation (`ve_schema.validate_spec`), full compilation
    (`ve_core.dung` + `ve_lint.soat`), zero raw hex colors, zero U+00B7 middle dots,
    and pure-stdlib AST compliance.
"""
from __future__ import annotations

import ast
import base64
import json
import pathlib
import re
import sys
import time
import urllib.parse
import zlib
from typing import Any

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / 'scripts'
ENGINE_DIR = REPO_ROOT / 'engine'
for _p in (SCRIPTS_DIR, ENGINE_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_core as VC  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_importers_diagrams as VID  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_schema as VS  # noqa: E402

_RAW_HEX_RE = re.compile(r'#[0-9a-fA-F]{3,8}\b')
_COLOR_KEYS = frozenset({
    'color', 'fill', 'textColor', 'labelColor', 'titleColor', 'subColor',
    'stepColor', 'pillColor', 'badgeColor', 'edgeColor', 'numColor',
    'reqColor', 'resColor', 'strokeColor', 'backgroundColor',
})


def _assert_zero_raw_hex_and_middle_dot(spec: dict[str, Any]) -> None:
    """Assert emitted spec contains ZERO raw hex color values and ZERO U+00B7 characters."""
    dumped = json.dumps(spec, ensure_ascii=False)
    assert '\u00b7' not in dumped, 'Forbidden middle-dot U+00B7 found in emitted spec'

    def _walk(obj: Any, path: str = 'spec') -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in _COLOR_KEYS and isinstance(v, str):
                    assert not _RAW_HEX_RE.search(v), f'Raw hex color {v!r} emitted at {path}.{k}'
                else:
                    _walk(v, f'{path}.{k}')
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                _walk(item, f'{path}[{i}]')

    _walk(spec)


def _assert_spec_valid_and_compiles(spec: dict[str, Any]) -> tuple[list[dict], list[str]]:
    """Verify strict schema validation, pure-Python `ve.dung()`, zero lint hard errors, and token hygiene."""
    _assert_zero_raw_hex_and_middle_dot(spec)
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [], f'schema errors: {errs}'
    assert warns == [], f'schema warnings: {warns}'

    ctx = ve.RenderContext.from_spec(spec)
    sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
    assert len(sk) > 0, 'compiled skeleton is empty'

    # Every compiled skeleton color must map cleanly via engine/theme._BY_HEX or ve_core.LIT -> T.audit == []
    allowed_sk_hex = set(T._BY_HEX.keys()) | {v.upper() for v in VC.LIT.values()} | {'TRANSPARENT', 'NONE'}
    for el in sk:
        for fld in ('strokeColor', 'backgroundColor'):
            val = el.get(fld)
            if isinstance(val, str) and val:
                assert val.upper() in allowed_sk_hex, f'Unmapped hex {val!r} in skeleton {el.get("id")}.{fld}'
        lbl = el.get('label')
        if isinstance(lbl, dict) and isinstance(lbl.get('strokeColor'), str):
            assert lbl['strokeColor'].upper() in allowed_sk_hex

    conv = VL._synth_conv(sk, raw)
    hard, nudges = VL.soat(
        conv, hinh, lint_arrows, goc, sk, spec.get('strategy'), spec_raw=spec['elements'], ctx=ctx
    )
    assert hard == [], f'lint hard errors: {hard}'
    return sk, nudges


def _make_compressed_drawio(inner_xml: str, name: str = 'Compressed') -> str:
    """Create a standard diagrams.net base64 + raw-deflate + URL-encoded `<mxfile>`."""
    encoded = urllib.parse.quote(inner_xml, safe='')
    comp = zlib.compressobj(level=6, wbits=-15)
    raw = comp.compress(encoded.encode('utf-8')) + comp.flush()
    b64 = base64.b64encode(raw).decode('ascii')
    return f'<mxfile><diagram id="d1" name="{name}">{b64}</diagram></mxfile>'


# ═══════════════════════════ 1. EXPANDED MERMAID SUITE ═══════════════════════════

class TestMermaidExpandedSuite:
    def test_er_diagram_entities_keys_and_crows_foot(self):
        mmd = """
        %% E-commerce ERD
        erDiagram
            CUSTOMER ||--o{ ORDER : places
            ORDER ||--|{ LINE-ITEM : contains
            PRODUCT |o..o{ LINE-ITEM : "appears in"
            CUSTOMER {
                int id PK
                string email UK "primary email"
                string full_name
            }
            ORDER {
                int id PK
                int customer_id FK
                timestamp created_at
            }
            LINE-ITEM {
                int order_id PK, FK
                int product_id PK, FK
                int qty
            }
        """
        spec = VI.import_mermaid(mmd, title='Shop ERD')
        assert spec['strategy'] == 'data-model'
        assert spec['title'] == 'Shop ERD'
        _assert_spec_valid_and_compiles(spec)

        entities = {e['name']: e for e in spec['elements'] if e['t'] == 'entity'}
        assert set(entities) == {'CUSTOMER', 'ORDER', 'LINE-ITEM', 'PRODUCT'}
        assert any('PK' in f for f in entities['CUSTOMER']['fields'])
        assert any('UQ' in f for f in entities['CUSTOMER']['fields'])
        assert any('PK, FK' in f for f in entities['LINE-ITEM']['fields'])
        # Entity referenced only in relationship still gets clean placeholder field
        assert entities['PRODUCT']['fields'] == ['(entity)']

        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        assert len(arrows) == 3
        by_lbl = {a.get('text'): a for a in arrows}
        assert by_lbl['places']['tail'] == 'exactly-one'
        assert by_lbl['places']['head'] == 'zero-many'
        assert by_lbl['contains']['tail'] == 'exactly-one'
        assert by_lbl['contains']['head'] == 'one-many'
        assert by_lbl['appears in']['dashed'] is True
        assert by_lbl['appears in']['tail'] == 'zero-one'
        assert by_lbl['appears in']['head'] == 'zero-many'

    def test_er_diagram_spaceless_and_direction_tb(self):
        mmd = """
        erDiagram
            direction TB
            USER||--o{SESSION : owns
        """
        spec = VI.import_mermaid(mmd)
        assert spec['layout'] == 'dag-tb'
        _assert_spec_valid_and_compiles(spec)
        assert len([e for e in spec['elements'] if e['t'] == 'entity']) == 2
        assert len([e for e in spec['elements'] if e['t'] == 'arrow']) == 1

    def test_state_diagram_v2_composite_choice_actions_and_notes(self):
        mmd = """
        stateDiagram-v2
            direction LR
            [*] --> Idle
            state "Waiting Payment" as Idle
            Idle : entry / reset_timer
            Idle --> Processing : submit
            state Processing {
                [*] --> Validating
                Validating --> Charging : valid
                Charging --> [*]
            }
            state Decision <<choice>>
            Processing --> Decision
            Decision --> Settled : ok
            Decision --> Declined : fail
            note right of Declined : Alert risk engine
            Settled --> [*]
            Declined --> [*]
        """
        spec = VI.import_mermaid(mmd, title='Order Lifecycle')
        assert spec['title'] == 'Order Lifecycle'
        _assert_spec_valid_and_compiles(spec)

        types = {e['t'] for e in spec['elements']}
        assert {'start', 'end', 'state', 'arrow', 'note'}.issubset(types)

        composites = [e for e in spec['elements'] if e['t'] == 'state' and e.get('kind') == 'composite']
        assert len(composites) == 1
        assert composites[0]['title'] == 'Processing'
        assert len(composites[0]['contains']) >= 4  # inner start, Validating, Charging, inner end

        choices = [e for e in spec['elements'] if e['t'] == 'state' and e.get('kind') == 'choice']
        assert len(choices) == 1

        idle_el = next(e for e in spec['elements'] if e.get('id') == 'Idle')
        assert idle_el['title'] == 'Waiting Payment'
        assert 'entry / reset_timer' in idle_el['actions']

    def test_state_diagram_v1_and_depth_cap(self):
        mmd_v1 = "stateDiagram\n [*] --> Ready\n Ready --> Done : finish\n Done --> [*]"
        spec = VI.import_mermaid(mmd_v1)
        _assert_spec_valid_and_compiles(spec)

        deep = 'stateDiagram-v2\n' + ''.join(f'state S{i} {{\n' for i in range(70)) + 'A --> B\n' + '}\n' * 70
        with pytest.raises(ValueError, match='depth'):
            VI.import_mermaid(deep)

    def test_class_diagram_entities_stereotypes_namespaces_and_uml_arrows(self):
        mmd = """
        classDiagram
            namespace Billing {
                class PaymentGateway {
                    <<interface>>
                    +charge(amount) bool
                }
                class StripeGateway {
                    -String apiKey
                    +charge(amount) bool
                }
                class Invoice {
                    +int id
                    +List~LineItem~ items
                    +total() float
                }
                class LineItem {
                    +String sku
                    +int qty
                }
            }
            class AuditLogger
            AuditLogger : +log(event) void
            PaymentGateway <|.. StripeGateway : implements
            Invoice "1" *-- "1..*" LineItem : contains
            Invoice o-- AuditLogger : notifies
            Invoice --> PaymentGateway : uses
        """
        spec = VI.import_mermaid(mmd, title='Billing Domain')
        _assert_spec_valid_and_compiles(spec)

        # Must emit `t: "entity"` for clean schema & measure_metrics.py compatibility
        entities = [e for e in spec['elements'] if e['t'] == 'entity']
        assert len(entities) == 5
        by_id = {e['id']: e for e in entities}
        assert '«interface» PaymentGateway' == by_id['PaymentGateway']['name']
        assert any('List<LineItem>' in f for f in by_id['Invoice']['fields'])
        assert any('+log(event) void' in f for f in by_id['AuditLogger']['fields'])

        frames = [e for e in spec['elements'] if e['t'] == 'frame']
        assert len(frames) == 1 and frames[0]['title'] == 'Billing'

        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        by_pair = {(a['from'], a['to']): a for a in arrows}
        assert by_pair[('PaymentGateway', 'StripeGateway')]['tail'] == 'inherit'
        assert by_pair[('PaymentGateway', 'StripeGateway')]['dashed'] is True
        assert by_pair[('Invoice', 'LineItem')]['tail'] == 'compose'
        assert by_pair[('Invoice', 'AuditLogger')]['tail'] == 'aggregate'
        assert by_pair[('Invoice', 'PaymentGateway')].get('head', 'arrow') == 'arrow'

    def test_gantt_sections_dependencies_milestones_and_relative_units(self):
        mmd_dates = """
        gantt
            title Q1 Delivery Plan
            dateFormat YYYY-MM-DD
            section Planning
            RFC & Design : done, rfc, 2025-02-01, 5d
            Security Review : active, sec, after rfc, 3d
            section Engineering
            Core Implementation : crit, core, after sec, 2w
            GA Release : milestone, ga, after core, 0d
        """
        spec = VI.import_mermaid(mmd_dates)
        _assert_spec_valid_and_compiles(spec)
        assert spec['title'] == 'Q1 Delivery Plan'
        g = spec['elements'][0]
        assert g['t'] == 'gantt'
        assert len(g['tasks']) == 4
        assert g['tasks'][0]['group'] == 'Planning'
        assert g['tasks'][2]['color'] == 'err'
        assert g['tasks'][2]['dependsOn'] == ['sec']
        assert g['tasks'][3]['milestone'] is True
        assert g['tasks'][3]['dependsOn'] == ['core']
        assert len(g['ticks']) >= 2

        # Relative durations without explicit dates -> `unit: 'd'`
        mmd_rel = """
        gantt
            section Sprint
            Setup : a1, 0, 2d
            Build : a2, after a1, 5d
        """
        spec_rel = VI.import_mermaid(mmd_rel)
        _assert_spec_valid_and_compiles(spec_rel)
        assert spec_rel['elements'][0]['unit'] == 'd'

    def test_mindmap_shapes_indentation_radial_and_depth_cap(self):
        mmd = """
        mindmap
          root((Architecture))
            Compute
              [Kubernetes]
              (Serverless)
            Data
              {{PostgreSQL}}
              Redis
            Security
              ::icon(fa fa-lock)
              Zero Trust
              mTLS
        """
        spec = VI.import_mermaid(mmd)
        _assert_spec_valid_and_compiles(spec)
        mm = spec['elements'][0]
        assert mm['t'] == 'mindmap'
        assert mm['layout'] == 'radial'
        assert mm['root']['text'] == 'Architecture'
        top_labels = [c['text'] for c in mm['root']['children']]
        assert top_labels == ['Compute', 'Data', 'Security']
        compute_kids = [c['text'] for c in mm['root']['children'][0]['children']]
        assert compute_kids == ['Kubernetes', 'Serverless']
        data_kids = [c['text'] for c in mm['root']['children'][1]['children']]
        assert data_kids == ['PostgreSQL', 'Redis']

        deep = 'mindmap\n' + '\n'.join('  ' * i + f'Node{i}' for i in range(70))
        with pytest.raises(ValueError, match='depth'):
            VI.import_mermaid(deep)

    def test_pie_and_timeline_bonus_types_and_frontmatter(self):
        mmd_pie = """
        ---
        title: Frontmatter Budget
        ---
        pie showData
            "Compute" : 55
            "Storage" : 25
            "Network" : 20
        """
        spec_pie = VI.import_mermaid(mmd_pie)
        _assert_spec_valid_and_compiles(spec_pie)
        assert spec_pie['title'] == 'Frontmatter Budget'
        assert spec_pie['elements'][0]['t'] == 'donut'
        assert len(spec_pie['elements'][0]['slices']) == 3

        mmd_tl = """
        timeline
            title Platform History
            section Foundation
                2022 : Launch MVP : Single Postgres
                2023 : Added Redis cache
                     : Zero-downtime deploys
            section Scale
                2024 : Multi-region Kafka
        """
        spec_tl = VI.import_mermaid(mmd_tl)
        _assert_spec_valid_and_compiles(spec_tl)
        types = [e['t'] for e in spec_tl['elements']]
        assert 'axis' in types and 'steps' in types
        steps_el = next(e for e in spec_tl['elements'] if e['t'] == 'steps')
        assert len(steps_el['items']) == 3
        assert 'Zero-downtime deploys' in steps_el['items'][1]['text']


# ═══════════════════════════ 2. OPENTELEMETRY / JAEGER IMPORTER ═══════════════════════════

class TestOtelImporter:
    def test_otlp_json_waterfall_depth_error_and_callout(self):
        otlp = json.dumps({
            'resourceSpans': [
                {
                    'resource': {'attributes': [{'key': 'service.name', 'value': {'stringValue': 'api-gateway'}}]},
                    'scopeSpans': [{
                        'spans': [{
                            'traceId': '9f4c2a1188223344',
                            'spanId': 'root01',
                            'name': 'POST /checkout',
                            'startTimeUnixNano': '1700000000000000000',
                            'endTimeUnixNano': '1700000000240000000',
                        }],
                    }],
                },
                {
                    'resource': {'attributes': [{'key': 'service.name', 'value': {'stringValue': 'inventory-db'}}]},
                    'scopeSpans': [{
                        'spans': [{
                            'traceId': '9f4c2a1188223344',
                            'spanId': 'child01',
                            'parentSpanId': 'root01',
                            'name': 'SELECT FOR UPDATE',
                            'startTimeUnixNano': '1700000000020000000',
                            'endTimeUnixNano': '1700000000080000000',
                        }],
                    }],
                },
                {
                    'resource': {'attributes': [{'key': 'service.name', 'value': {'stringValue': 'payment-svc'}}]},
                    'scopeSpans': [{
                        'spans': [{
                            'traceId': '9f4c2a1188223344',
                            'spanId': 'grand01',
                            'parentSpanId': 'child01',
                            'name': 'POST /stripe/charge',
                            'startTimeUnixNano': '1700000000085000000',
                            'endTimeUnixNano': '1700000000195000000',
                            'status': {'code': 2, 'message': 'gateway timeout'},
                        }],
                    }],
                },
            ],
        })
        spec = VID.import_otel(otlp)
        _assert_spec_valid_and_compiles(spec)

        tr = next(e for e in spec['elements'] if e['t'] == 'trace')
        spans = tr['spans']
        assert len(spans) == 3
        assert [s['depth'] for s in spans] == [0, 1, 2]
        assert spans[0]['start'] == 0.0 and spans[0]['duration'] == 240.0
        assert spans[1]['start'] == 20.0 and spans[1]['duration'] == 60.0
        assert spans[2]['start'] == 85.0 and spans[2]['duration'] == 110.0
        assert spans[2]['status'] == 'error' and spans[2]['color'] == 'err'

        note = next(e for e in spec['elements'] if e['t'] == 'note')
        assert note['color'] == 'err'
        assert note['to'] == f"tr.{spans[2]['id']}"
        assert 'gateway timeout' in note['text']

    def test_jaeger_json_microseconds_processes_and_references(self):
        jaeger = json.dumps({
            'data': [{
                'traceID': 'deadbeef1234',
                'processes': {
                    'p1': {'serviceName': 'frontend'},
                    'p2': {'serviceName': 'search-svc'},
                },
                'spans': [
                    {
                        'spanID': 's1',
                        'operationName': 'GET /search',
                        'startTime': 1_700_000_000_000_000,
                        'duration': 150_000,  # 150ms
                        'processID': 'p1',
                    },
                    {
                        'spanID': 's2',
                        'operationName': 'ES query',
                        'startTime': 1_700_000_000_025_000,
                        'duration': 95_000,   # 95ms
                        'processID': 'p2',
                        'references': [{'refType': 'CHILD_OF', 'spanID': 's1'}],
                    },
                ],
            }],
        })
        spec = VID.import_otel(jaeger, title='Search Latency')
        _assert_spec_valid_and_compiles(spec)
        tr = next(e for e in spec['elements'] if e['t'] == 'trace')
        assert tr['spans'][0]['service'] == 'frontend' and tr['spans'][0]['duration'] == 150.0
        assert tr['spans'][1]['service'] == 'search-svc' and tr['spans'][1]['start'] == 25.0
        assert tr['spans'][1]['depth'] == 1
        # No errors -> callout note highlights slowest non-root span
        note = next(e for e in spec['elements'] if e['t'] == 'note')
        assert 'Slowest span' in note['text']
        assert note['to'] == f"tr.{tr['spans'][1]['id']}"

    def test_flat_spans_max_spans_cap_and_cycle_safety(self):
        # 50 spans with a cycle in parentSpanId
        spans = [
            {'spanId': f's{i}', 'parentSpanId': 's1' if i == 0 else f's{i - 1}',
             'service': f'svc{i % 4}', 'op': f'op_{i}', 'start': i * 2, 'duration': 10}
            for i in range(50)
        ]
        spec = VID.import_otel(json.dumps(spans), max_spans=12)
        _assert_spec_valid_and_compiles(spec)
        tr = next(e for e in spec['elements'] if e['t'] == 'trace')
        assert len(tr['spans']) == 12

    def test_otlp_exact_sub_millisecond_nanosecond_precision(self):
        # 1.79e18 Unix ns timestamps where naive float64 subtraction loses sub-ms precision
        otlp = json.dumps({
            'resourceSpans': [{
                'resource': {'attributes': [{'key': 'service.name', 'value': {'stringValue': 'cache'}}]},
                'scopeSpans': [{'spans': [
                    {
                        'spanId': 'a',
                        'name': 'root',
                        'startTimeUnixNano': '1790000000000000000',
                        'endTimeUnixNano': '1790000000002500000',
                    },
                    {
                        'spanId': 'b',
                        'parentSpanId': 'a',
                        'name': 'get',
                        'startTimeUnixNano': '1790000000000050000',
                        'endTimeUnixNano': '1790000000000175000',
                    },
                ]}],
            }],
        })
        spec = VID.import_otel(otlp)
        _assert_spec_valid_and_compiles(spec)
        spans = spec['elements'][0]['spans']
        assert spans[0]['start'] == 0.0 and spans[0]['duration'] == 2.5
        assert spans[1]['start'] == 0.05 and spans[1]['duration'] == 0.125

    def test_otel_rejects_bad_inputs_and_size_cap(self):
        for bad in ('', '   ', '{broken', '{}', '[]', '{"resourceSpans": []}',
                    '[{"spanId":"a","start":NaN,"duration":10}]',
                    '[{"spanId":"a","start":0,"duration":Infinity}]'):
            with pytest.raises(ValueError):
                VID.import_otel(bad)
        with pytest.raises(ValueError):
            VID.import_otel('[{"spanId":"a","start":0,"duration":1}]', max_spans=0)
        with pytest.raises(ValueError):
            VID.import_otel('[{"spanId":"a","start":0,"duration":1}]', max_spans=True)
        with pytest.raises(ValueError, match='maximum allowed size'):
            VID.import_otel('[' + ' ' * (VID.MAX_INPUT_BYTES + 10) + ']')


# ═══════════════════════════ 3. EXCALIDRAW REVERSE IMPORTER ═══════════════════════════

class TestExcalidrawImporter:
    def test_snap_hex_to_token_light_dark_and_excalidraw_palette(self):
        # Exact round-trip on Light and Dark engine/theme.py tokens
        assert VID._snap_hex_to_token(T.LIGHT['l4'], is_fill=False) == 'l4'
        assert VID._snap_hex_to_token(T.DARK['l4'], is_fill=False) == 'l4'
        assert VID._snap_hex_to_token(T.LIGHT['err'], is_fill=False) == 'err'
        assert VID._snap_hex_to_token(T.DARK['l3'], is_fill=False) == 'l3'
        assert VID._snap_hex_to_token(T.FILL_LIGHT['fill-node'], is_fill=True) == 'node'
        assert VID._snap_hex_to_token(T.FILL_TOKENS['fill-warn'][1], is_fill=True) == 'warn'
        # Arbitrary Excalidraw palette hexes snap cleanly to semantic tokens
        assert VID._snap_hex_to_token('#1971c2', is_fill=False) == 'l4'
        assert VID._snap_hex_to_token('#e03131', is_fill=False) == 'err'
        assert VID._snap_hex_to_token('#2f9e44', is_fill=False) == 'node'
        assert VID._snap_hex_to_token('#1e1e1e', is_fill=False) == 'ink'
        assert VID._snap_hex_to_token('#ffffff', is_fill=True) is None
        assert VID._snap_hex_to_token('transparent', is_fill=True) is None
        assert VID._snap_hex_to_token('rgb(214, 41, 75)', is_fill=False) == 'err'

    def test_excalidraw_scene_full_reconstruction_and_preset_upgrade(self):
        scene = json.dumps({
            'type': 'excalidraw',
            'version': 2,
            'elements': [
                {'id': 'del1', 'type': 'rectangle', 'x': 0, 'y': 0, 'width': 100, 'height': 50, 'isDeleted': True},
                {'id': 'fr1', 'type': 'frame', 'x': 100, 'y': 100, 'width': 600, 'height': 300, 'name': 'Core Zone',
                 'strokeColor': '#1971c2', 'backgroundColor': 'transparent'},
                {'id': 'r_api', 'type': 'rectangle', 'x': 140, 'y': 150, 'width': 160, 'height': 70, 'frameId': 'fr1',
                 'strokeColor': '#1971c2', 'backgroundColor': '#a5d8ff', 'fillStyle': 'solid', 'roundness': {'type': 3}},
                {'id': 't_api', 'type': 'text', 'x': 160, 'y': 170, 'width': 120, 'height': 25,
                 'text': 'FastAPI Service', 'fontSize': 18, 'strokeColor': '#1e1e1e', 'containerId': 'r_api'},
                {'id': 'r_pg', 'type': 'rectangle', 'x': 440, 'y': 150, 'width': 160, 'height': 70, 'frameId': 'fr1',
                 'strokeColor': '#2f9e44', 'backgroundColor': '#b2f2bb', 'fillStyle': 'solid', 'roundness': {'type': 3}},
                {'id': 't_pg', 'type': 'text', 'x': 460, 'y': 170, 'width': 120, 'height': 25,
                 'text': 'PostgreSQL', 'fontSize': 18, 'strokeColor': '#1e1e1e', 'containerId': 'r_pg'},
                {'id': 'd1', 'type': 'diamond', 'x': 150, 'y': 340, 'width': 140, 'height': 80,
                 'strokeColor': '#f08c00', 'backgroundColor': '#ffec99', 'fillStyle': 'solid'},
                {'id': 'td1', 'type': 'text', 'x': 180, 'y': 370, 'width': 80, 'height': 22,
                 'text': 'Valid?', 'fontSize': 16, 'strokeColor': '#1e1e1e', 'containerId': 'd1'},
                {'id': 'el1', 'type': 'ellipse', 'x': 440, 'y': 350, 'width': 140, 'height': 64,
                 'strokeColor': '#9c36b5', 'backgroundColor': '#d0bfff', 'fillStyle': 'solid'},
                {'id': 'tel1', 'type': 'text', 'x': 470, 'y': 370, 'width': 80, 'height': 22,
                 'text': 'Complete', 'fontSize': 16, 'strokeColor': '#1e1e1e', 'containerId': 'el1'},
                {'id': 'r_plain', 'type': 'rectangle', 'x': 740, 'y': 150, 'width': 140, 'height': 64,
                 'strokeColor': '#e03131', 'backgroundColor': '#ffc9c9', 'strokeStyle': 'dashed', 'roundness': None},
                {'id': 't_plain', 'type': 'text', 'x': 755, 'y': 170, 'width': 110, 'height': 22,
                 'text': 'Custom Step X', 'fontSize': 16, 'strokeColor': '#1e1e1e', 'containerId': 'r_plain'},
                {'id': 'txt_free', 'type': 'text', 'x': 140, 'y': 50, 'width': 200, 'height': 24,
                 'text': 'Architecture Overview', 'fontSize': 20, 'strokeColor': '#1e1e1e', 'containerId': None},
                {'id': 'a1', 'type': 'arrow', 'x': 300, 'y': 185, 'width': 140, 'height': 0,
                 'points': [[0, 0], [140, 0]], 'strokeColor': '#1e1e1e', 'strokeStyle': 'solid',
                 'startBinding': {'elementId': 'r_api'}, 'endBinding': {'elementId': 'r_pg'}, 'endArrowhead': 'arrow'},
                {'id': 'ta1', 'type': 'text', 'x': 350, 'y': 165, 'width': 40, 'height': 20,
                 'text': 'SQL', 'fontSize': 14, 'strokeColor': '#1e1e1e', 'containerId': 'a1'},
            ],
        })
        spec = VID.import_excalidraw(scene, title='Imported Scene')
        _assert_spec_valid_and_compiles(spec)

        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert 'del1' not in by_id
        assert by_id['r_api']['t'] == 'node' and by_id['r_api']['preset'] == 'fastapi'
        assert by_id['r_pg']['t'] == 'node' and by_id['r_pg']['preset'] == 'postgres'
        assert by_id['d1']['t'] == 'diamond' and by_id['d1']['text'] == 'Valid?'
        assert by_id['el1']['t'] == 'ellipse' and by_id['el1']['text'] == 'Complete'
        assert by_id['r_plain']['t'] == 'box' and by_id['r_plain']['sharp'] is True and by_id['r_plain']['dashed'] is True
        assert by_id['r_plain']['color'] == 'err'

        frames = [e for e in spec['elements'] if e['t'] == 'frame']
        assert len(frames) == 1 and set(frames[0]['contains']) == {'r_api', 'r_pg'}

        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        assert len(arrows) == 1
        assert arrows[0]['from'] == 'r_api' and arrows[0]['to'] == 'r_pg' and arrows[0]['text'] == 'SQL'

        free_texts = [e for e in spec['elements'] if e['t'] == 'text']
        assert any(t['text'] == 'Architecture Overview' for t in free_texts)

    def test_excalidraw_rejects_empty_and_deleted_only(self):
        for bad in ('', '{}', '{"type":"excalidraw","elements":[]}',
                    '{"elements":[{"id":"1","type":"rectangle","isDeleted":true}]}',
                    '{"elements":[{"id":"1","type":"rectangle","x":NaN,"y":0,"width":100,"height":50}]}'):
            with pytest.raises(ValueError):
                VID.import_excalidraw(bad)


# ═══════════════════════════ 4. DRAW.IO IMPORTER & SECURITY ═══════════════════════════

DRAWIO_INNER_MODEL = """<mxGraphModel><root>
  <mxCell id="0"/>
  <mxCell id="1" parent="0"/>
  <mxCell id="sw1" value="Production VPC" style="swimlane;strokeColor=#1E5AE8;fillColor=#F2F6FB;" vertex="1" parent="1">
    <mxGeometry x="20" y="20" width="520" height="220" as="geometry"/>
  </mxCell>
  <UserObject label="&lt;b&gt;API Gateway&lt;/b&gt;&lt;br/&gt;v2" id="n_gw">
    <mxCell style="rounded=1;strokeColor=#1E5AE8;fillColor=#C0D1F9;" vertex="1" parent="sw1">
      <mxGeometry x="30" y="60" width="150" height="65" as="geometry"/>
    </mxCell>
  </UserObject>
  <mxCell id="n_db" value="PostgreSQL" style="shape=cylinder3;strokeColor=#008F79;fillColor=#A0F2E3;" vertex="1" parent="sw1">
    <mxGeometry x="310" y="55" width="130" height="75" as="geometry"/>
  </mxCell>
  <mxCell id="n_dec" value="Retry?" style="rhombus;strokeColor=#E8930C;fillColor=#F9E1BB;" vertex="1" parent="1">
    <mxGeometry x="200" y="310" width="120" height="80" as="geometry"/>
  </mxCell>
  <mxCell id="e1" value="" style="dashed=1;strokeColor=#5C6B82;" edge="1" parent="1" source="n_gw" target="n_db">
    <mxGeometry relative="1" as="geometry"/>
  </mxCell>
  <mxCell id="e1_lbl" value="SQL query" style="edgeLabel;" vertex="1" connectable="0" parent="e1">
    <mxGeometry relative="1" as="geometry"/>
  </mxCell>
  <mxCell id="e2" value="check" style="strokeColor=#111A2B;" edge="1" parent="1" source="n_gw" target="n_dec">
    <mxGeometry relative="1" as="geometry"/>
  </mxCell>
</root></mxGraphModel>"""


class TestDrawioImporter:
    def test_drawio_plain_xml_containers_userobject_html_and_edge_labels(self):
        xml = f'<mxfile><diagram id="d1" name="Cloud Topology">{DRAWIO_INNER_MODEL}</diagram></mxfile>'
        spec = VID.import_drawio(xml)
        _assert_spec_valid_and_compiles(spec)
        assert spec['title'] == 'Cloud Topology'

        frames = [e for e in spec['elements'] if e['t'] == 'frame']
        assert len(frames) == 1 and frames[0]['title'] == 'Production VPC'
        assert len(frames[0]['contains']) == 2

        nodes = [e for e in spec['elements'] if e['t'] == 'node']
        presets = {n['preset'] for n in nodes}
        assert {'apigateway', 'postgres'}.issubset(presets)
        gw_node = next(n for n in nodes if n['preset'] == 'apigateway')
        assert '<b>' not in gw_node['text'] and 'API Gateway' in gw_node['text']

        diamonds = [e for e in spec['elements'] if e['t'] == 'diamond']
        assert len(diamonds) == 1 and diamonds[0]['text'] == 'Retry?'

        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        assert len(arrows) == 2
        sql_arrow = next(a for a in arrows if a.get('text') == 'SQL query')
        assert sql_arrow['dashed'] is True

    def test_drawio_compressed_deflate_base64_and_direct_graph_model(self):
        comp_xml = _make_compressed_drawio(DRAWIO_INNER_MODEL, name='Compressed Cloud')
        # Add UTF-8 BOM + wrapped whitespace inside base64 to verify real-world diagrams.net resilience
        wrapped_xml = '\ufeff' + comp_xml.replace('</diagram>', '\n</diagram>')
        spec = VID.import_drawio(wrapped_xml)
        _assert_spec_valid_and_compiles(spec)
        assert spec['title'] == 'Compressed Cloud'
        assert len([e for e in spec['elements'] if e['t'] == 'arrow']) == 2

        # Direct <mxGraphModel> without geometries -> auto dag-auto layout
        no_geom = """<mxGraphModel><root>
          <mxCell id="0"/><mxCell id="1" parent="0"/>
          <mxCell id="a" value="Nginx" vertex="1" parent="1"/>
          <mxCell id="b" value="Redis" vertex="1" parent="1"/>
          <mxCell id="e" value="cache" edge="1" parent="1" source="a" target="b"/>
        </root></mxGraphModel>"""
        spec2 = VID.import_drawio(no_geom)
        _assert_spec_valid_and_compiles(spec2)
        assert spec2['layout'] == 'dag-auto'

    def test_drawio_xxe_zip_bomb_depth_and_size_guards(self):
        # 1. Direct XXE <!DOCTYPE> and <!ENTITY> rejected before ElementTree
        xxe_doctype = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><mxfile><diagram>&xxe;</diagram></mxfile>'
        with pytest.raises(ValueError, match='XXE|DOCTYPE|ENTITY'):
            VID.import_drawio(xxe_doctype)

        xxe_entity = '<mxfile><!ENTITY bomb "aaaa"><diagram></diagram></mxfile>'
        with pytest.raises(ValueError, match='XXE|DOCTYPE|ENTITY'):
            VID.import_drawio(xxe_entity)

        # 2. XXE smuggled INSIDE a deflate-compressed <diagram> body
        smuggled_xxe = _make_compressed_drawio(
            '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><mxGraphModel><root/></mxGraphModel>'
        )
        with pytest.raises(ValueError, match='XXE|DOCTYPE|ENTITY'):
            VID.import_drawio(smuggled_xxe)

        # 3. Zip bomb: 6 MiB of repeating bytes compressed to a few KiB of base64 -> blocked at 4 MiB cap
        huge_payload = b'A' * (VID.MAX_DECOMPRESSED_BYTES + 2 * 1024 * 1024)
        cobj = zlib.compressobj(level=9, wbits=-15)
        bomb_raw = cobj.compress(huge_payload) + cobj.flush()
        assert len(bomb_raw) < 50_000  # small compressed payload, huge expansion!
        bomb_xml = f'<mxfile><diagram name="Bomb">{base64.b64encode(bomb_raw).decode("ascii")}</diagram></mxfile>'
        with pytest.raises(ValueError, match='exceeds maximum allowed decompressed size'):
            VID.import_drawio(bomb_xml)

        # 4. Deep XML nesting (>64 levels) rejected
        deep_xml = '<mxfile>' + '<a>' * 70 + '</a>' * 70 + '</mxfile>'
        with pytest.raises(ValueError, match='depth'):
            VID.import_drawio(deep_xml)

        # 5. Corrupted compressed payload raises clean ValueError
        bad_comp = '<mxfile><diagram name="Bad">not!!valid!!base64###</diagram></mxfile>'
        with pytest.raises(ValueError):
            VID.import_drawio(bad_comp)

        # 6. Flat 1,500-cell parent chain (under MAX_XML_ELEMENTS) must NOT raise RecursionError
        flat_cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
        for i in range(1500):
            par = '1' if i == 0 else f'c{i - 1}'
            flat_cells.append(
                f'<mxCell id="c{i}" value="N{i}" vertex="1" parent="{par}">'
                f'<mxGeometry x="10" y="10" width="80" height="40" as="geometry"/></mxCell>'
            )
        chain_xml = f'<mxGraphModel><root>{"".join(flat_cells)}</root></mxGraphModel>'
        with pytest.raises(ValueError, match='depth'):
            VID.import_drawio(chain_xml)

        # 7. Circular parent cell reference raises clean ValueError (no RecursionError / hang)
        cyc_xml = (
            '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            '<mxCell id="a" value="A" vertex="1" parent="b"><mxGeometry x="0" y="0" width="80" height="40" as="geometry"/></mxCell>'
            '<mxCell id="b" value="B" vertex="1" parent="a"><mxGeometry x="0" y="0" width="80" height="40" as="geometry"/></mxCell>'
            '</root></mxGraphModel>'
        )
        with pytest.raises(ValueError, match='circular'):
            VID.import_drawio(cyc_xml)


# ═══════════════════════════ 5. GRAPHVIZ DOT IMPORTER ═══════════════════════════

class TestDotImporter:
    def test_dot_digraph_clusters_shapes_presets_chains_and_dag_auto(self):
        dot = """
        // Microservices pipeline
        strict digraph Platform {
            rankdir=LR;
            label="Order Platform";
            subgraph cluster_edge {
                label="Edge Layer";
                color="#1E5AE8";
                gw [label="Nginx Gateway"];
                auth [label="Auth Service", shape=diamond];
            }
            subgraph cluster_data {
                label="Storage";
                pg [label="PostgreSQL", shape=cylinder];
                rd [label="Redis", shape=cylinder];
            }
            gw -> auth -> {pg rd} [label="RPC"];
            auth -> rd [label="session", style=dashed, color=teal];
        }
        """
        spec = VID.import_dot(dot)
        assert spec['layout'] == 'dag-auto'
        assert spec['title'] == 'Order Platform'
        _assert_spec_valid_and_compiles(spec)

        frames = {f['title']: f for f in spec['elements'] if f['t'] == 'frame'}
        assert set(frames) == {'Edge Layer', 'Storage'}
        assert set(frames['Edge Layer']['contains']) == {'gw', 'auth'}
        assert set(frames['Storage']['contains']) == {'pg', 'rd'}

        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert by_id['gw']['t'] == 'node' and by_id['gw']['preset'] == 'nginx'
        assert by_id['auth']['t'] == 'diamond'
        assert by_id['pg']['t'] == 'node' and by_id['pg']['preset'] == 'postgres'
        assert by_id['rd']['t'] == 'node' and by_id['rd']['preset'] == 'redis'

        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        assert len(arrows) == 4
        dashed = [a for a in arrows if a.get('dashed')]
        assert len(dashed) == 1 and dashed[0]['color'] == 'l3'

    def test_dot_undirected_graph_and_depth_cap(self):
        undirected = 'graph Mesh { a [label="Node A"]; b [label="Node B"]; a -- b [label="peer"]; }'
        spec = VID.import_dot(undirected)
        _assert_spec_valid_and_compiles(spec)
        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        assert len(arrows) == 1 and arrows[0]['head'] == 'none'

        deep = 'digraph D { ' + 'subgraph cluster_x { ' * 70 + 'a -> b; ' + '} ' * 70 + '}'
        with pytest.raises(ValueError, match='depth'):
            VID.import_dot(deep)

    def test_dot_strip_comments_linear_on_angle_brackets_and_html_labels(self):
        # 40 KB DOT input with 8,000 `<` characters must strip in linear O(N) time (< 250ms)
        heavy = 'digraph G { a [label="x"]; ' + ('// ' + '<' * 8 + '\n') * 1000 + 'a -> b; ' + ('<' * 8 + ' ') * 1000 + '}'
        t0 = time.perf_counter()
        stripped = VID._strip_dot_comments(heavy)
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.25, f'_strip_dot_comments took {elapsed:.3f}s (expected O(N) < 0.25s)'
        assert 'digraph G' in stripped

        # HTML-like labels after `=` (even with whitespace/comments) still strip/parse cleanly
        html_dot = 'digraph H { gw [label = /* comment */ <<b>API</b><br/>Gateway>]; db [label="Postgres"]; gw -> db; }'
        spec = VID.import_dot(html_dot)
        _assert_spec_valid_and_compiles(spec)
        gw = next(e for e in spec['elements'] if e.get('id') == 'gw')
        assert 'API' in gw['text'] and '<b>' not in gw['text']


# ═══════════════════════════ 6. DBML IMPORTER ═══════════════════════════

class TestDbmlImporter:
    def test_dbml_tables_inline_and_standalone_refs_enums_and_tablegroups(self):
        dbml = """
        // Core schema
        Project ShopDB {
            database_type: 'PostgreSQL'
        }
        Enum order_status {
            pending
            paid
            shipped
        }
        TableGroup core_commerce {
            users
            orders
        }
        Table public.users as u {
            id integer [pk, increment]
            email varchar(255) [unique, not null]
            Note: '''User accounts table'''
            indexes {
                (email) [unique]
            }
        }
        Table orders {
            id integer [pk]
            user_id integer [not null, ref: > u.id]
            status order_status [not null]
            total decimal(10, 2)
        }
        Table shipments {
            id integer [pk]
            order_id integer [unique, not null]
        }
        Table order_items {
            id integer [pk]
            order_id integer [not null]
            sku varchar(64)
        }
        Ref fk_items: orders.id < order_items.order_id [delete: cascade]
        Ref {
            shipments.order_id - orders.id
        }
        """
        spec = VID.import_dbml(dbml)
        assert spec['strategy'] == 'data-model'
        assert spec['title'] == 'ShopDB'
        _assert_spec_valid_and_compiles(spec)

        frames = [e for e in spec['elements'] if e['t'] == 'frame']
        assert len(frames) == 1 and frames[0]['title'] == 'core_commerce'
        assert set(frames[0]['contains']) == {'users', 'orders'}

        entities = {e['name']: e for e in spec['elements'] if e['t'] == 'entity'}
        assert {'users', 'orders', 'shipments', 'order_items', '«enum» order_status'} == set(entities)
        assert any('PK' in f for f in entities['users']['fields'])
        assert any('UQ' in f for f in entities['users']['fields'])
        assert any('FK' in f for f in entities['orders']['fields'])
        assert any('FK' in f for f in entities['order_items']['fields'])
        assert any('FK' in f for f in entities['shipments']['fields'])

        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        by_pair = {(a['from'], a['to']): a for a in arrows}
        assert by_pair[('users', 'orders')]['tail'] == 'one'
        assert by_pair[('users', 'orders')]['head'] == 'one-many'
        assert by_pair[('orders', 'order_items')]['head'] == 'one-many'
        assert by_pair[('orders', 'shipments')]['head'] == 'one'
        assert by_pair[('orders', 'enum_order_status')]['dashed'] is True

    def test_dbml_rejects_empty_and_unclosed(self):
        for bad in ('', '   ', '// just comments', 'Table broken { id int'):
            with pytest.raises(ValueError):
                VID.import_dbml(bad)


# ═══════════════════════════ 7. AUTO-DETECTION & INVARIANTS ═══════════════════════════

class TestDetectionAndInvariants:
    def test_supported_formats_and_detect_format_matrix(self):
        expected = {
            'mermaid', 'compose', 'sql', 'k8s', 'gha', 'prisma', 'openapi', 'terraform',
            'cloudformation', 'otel', 'excalidraw', 'drawio', 'dot', 'dbml', 'auto',
        }
        assert set(VI.SUPPORTED_FORMATS) == expected
        assert VI.SUPPORTED_FORMATS == VI.VALID_IMPORT_FORMATS

        # New Mermaid types detected cleanly
        assert VI.detect_format('erDiagram\n A ||--o{ B : has') == 'mermaid'
        assert VI.detect_format('stateDiagram-v2\n [*] --> Idle') == 'mermaid'
        assert VI.detect_format('classDiagram\n A <|-- B') == 'mermaid'
        assert VI.detect_format('gantt\n Task A : 5d') == 'mermaid'
        assert VI.detect_format('mindmap\n root((Hi))\n   Child') == 'mermaid'
        assert VI.detect_format('pie\n "A" : 10') == 'mermaid'
        assert VI.detect_format('timeline\n 2024 : Launch') == 'mermaid'

        # DOT `graph G {` vs Mermaid `graph LR` disambiguation!
        assert VI.detect_format('graph G { a -- b; }') == 'dot'
        assert VI.detect_format('digraph G { a -> b; }') == 'dot'
        assert VI.detect_format('graph LR\n A --> B') == 'mermaid'
        assert VI.detect_format('graph TD\n A --> B') == 'mermaid'

        # New formats by content (even with generic .json / .xml filenames)
        assert VI.detect_format('{"resourceSpans":[]}', filename='data.json') == 'otel'
        assert VI.detect_format('{"data":[{"traceID":"1","spans":[]}]}', filename='data.json') == 'otel'
        assert VI.detect_format('[{"spanId":"1","service":"api","duration":12}]', filename='data.json') == 'otel'
        assert VI.detect_format('{"type":"excalidraw","elements":[]}', filename='data.json') == 'excalidraw'
        assert VI.detect_format('<mxfile><diagram/></mxfile>', filename='diagram.xml') == 'drawio'
        assert VI.detect_format('Table users {\n id int [pk]\n}') == 'dbml'

        # Extensions
        assert VI.detect_format('{}', filename='scene.excalidraw') == 'excalidraw'
        assert VI.detect_format('<mxfile/>', filename='arch.drawio') == 'drawio'
        assert VI.detect_format('digraph { a -> b }', filename='net.dot') == 'dot'
        assert VI.detect_format('Table a { id int }', filename='app.dbml') == 'dbml'

    def test_import_source_auto_and_aliases(self):
        otel_s = VI.import_source('[{"spanId":"a","service":"api","op":"GET /","start":0,"duration":25}]', fmt='auto')
        assert otel_s['elements'][0]['t'] == 'trace'

        dot_s = VI.import_source('graphviz', 'digraph { a[label="Nginx"] -> b[label="Redis"]; }')
        assert dot_s['layout'] == 'dag-auto'

        dbml_s = VI.import_source('dbml', 'Table users { id int [pk] }')
        assert dbml_s['elements'][0]['t'] == 'entity'

        drawio_s = VI.import_source('diagrams.net', f'<mxfile><diagram>{DRAWIO_INNER_MODEL}</diagram></mxfile>')
        assert any(e['t'] == 'frame' for e in drawio_s['elements'])

        exca_s = VI.import_source(
            'exca',
            json.dumps({'type': 'excalidraw', 'elements': [
                {'id': 'x1', 'type': 'rectangle', 'x': 0, 'y': 0, 'width': 120, 'height': 60,
                 'strokeColor': '#1e1e1e', 'backgroundColor': '#a5d8ff'},
            ]}),
        )
        assert exca_s['elements'][0]['t'] == 'box' and exca_s['elements'][0]['fill'] == 'l4'

    def test_pure_stdlib_ast_and_zero_middle_dot_in_source_files(self):
        allowed_local = {'theme', 've_aws_rules', 've_components', 've_core', 've_importers',
                         've_importers_diagrams', 've_importers_infra', 've_yaml'}
        stdlib = set(sys.stdlib_module_names)

        # Deeply nested JSON (2,000 levels) must fail cleanly without RecursionError
        deep_json = '[' * 2000 + ']' * 2000
        with pytest.raises(ValueError):
            VID.import_otel(deep_json)
        with pytest.raises(ValueError):
            VID.import_excalidraw(deep_json)
        with pytest.raises(VC.Loi):
            VI.detect_format(deep_json)

        for fname in ('ve_importers_diagrams.py', 've_importers.py'):
            src = (SCRIPTS_DIR / fname).read_text(encoding='utf-8')
            assert '\u00b7' not in src, f'Forbidden U+00B7 middle-dot character found in {fname}'
            tree = ast.parse(src, filename=fname)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split('.')[0]
                        assert top in stdlib or top in allowed_local, f'Non-stdlib import {top!r} in {fname}'
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split('.')[0]
                    assert top in stdlib or top in allowed_local, f'Non-stdlib import {top!r} in {fname}'
