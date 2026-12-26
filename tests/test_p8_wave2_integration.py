"""Wave 2 end-to-end integration tests across CLI, schema, core routing, MCP, and Chromium rendering.

Covers every shared integration seam wired after landing Wave 2 Tracks A–D:
  1. `ve_core.py` `_duong()` `route: "astar"` dispatch + per-`dung()` `SegmentTracker`
  2. `ve_schema.py` & `assets/spec.schema.json` 1:1 parity (`astar`, `radial`, `grid`, layout dict keys, `link`, `tooltip`, `og`)
  3. `ve_render.py` CLI wiring: `--config` + auto-discovery, `.yaml`/`.yml`/`.ve` inputs, `--emit-dsl`, `--upgrade-dir`,
     `--interactive`, `--scan-html`, `--steps-apng`, `--steps-gif`, `--anim-delay`, `--md-dialect`, 14-format `--from`
  4. `mcp_server.py` 14-format `import_source` schema & execution
  5. `ve.py` facade re-exports (`extract_element_meta`, `validate_link`, `validate_tooltip`)
"""
from __future__ import annotations

import json
import pathlib
import struct
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'scripts'
ENGINE_DIR = ROOT / 'engine'
for _d in (str(SCRIPTS_DIR), str(ENGINE_DIR)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import mcp_server as MCP  # noqa: E402
import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_dsl as VDSL  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_render as VR  # noqa: E402
import ve_schema as VS  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_ve_legacy_globals():
    """Ensure in-process `ve.main(...)` calls never leak legacy globals to later test modules."""
    snap = ve.ctx_from_module(ve)
    yield
    ve.apply_ctx_to_module(snap, ve)


# ───────────────────────── 1. Schema, Routing & Layout Seams ─────────────────────────

class TestSchemaRoutingLayoutIntegration:
    def test_schema_parity_and_wave2_enums(self):
        schema_path = ROOT / 'assets' / 'spec.schema.json'
        on_disk_bytes = schema_path.read_bytes()
        generated = VS.generate_json_schema(ve)
        expected_bytes = (json.dumps(generated, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        assert on_disk_bytes == expected_bytes, 'assets/spec.schema.json must match generate_json_schema(ve) byte-for-byte'

        assert 'og' in generated['properties']['target']['enum']
        assert 'astar' in generated['$defs']['route']['enum']
        assert {'manual', 'dag-lr', 'dag-tb', 'dag-auto', 'radial', 'grid', 'bento'} == set(
            generated['properties']['layout']['oneOf'][0]['enum']
        )
        layout_props = set(generated['properties']['layout']['oneOf'][1]['properties'])
        for k in ('center', 'radius', 'ringGap', 'startAngle', 'cols', 'gapX', 'gapY'):
            assert k in layout_props
        el_props = generated['$defs']['element']['properties']
        assert el_props['link'] == {'type': 'string', 'maxLength': 2048}
        assert el_props['tooltip'] == {'type': 'string', 'maxLength': 500}

    def test_ve_facade_reexports_interaction_helpers(self):
        assert hasattr(ve, 'extract_element_meta')
        assert hasattr(ve, 'validate_link')
        assert hasattr(ve, 'validate_tooltip')
        assert ve.validate_link('https://example.com/docs') == 'https://example.com/docs'
        assert ve.validate_tooltip('Hello tooltip') == 'Hello tooltip'

    def test_astar_dispatch_in_dung_avoids_obstacles_and_separates_parallel_tracks(self):
        spec = {
            'elements': [
                {'t': 'box', 'id': 'src', 'x': 20, 'y': 140, 'w': 110, 'h': 60, 'text': 'Client'},
                {'t': 'box', 'id': 'wall', 'x': 200, 'y': 100, 'w': 110, 'h': 140, 'text': 'Wall'},
                {'t': 'box', 'id': 'dst1', 'x': 390, 'y': 110, 'w': 110, 'h': 50, 'text': 'API A'},
                {'t': 'box', 'id': 'dst2', 'x': 390, 'y': 190, 'w': 110, 'h': 50, 'text': 'API B'},
                {'t': 'arrow', 'id': 'a1', 'from': 'src', 'to': 'dst1', 'route': 'astar', 'text': 'R1'},
                {'t': 'arrow', 'id': 'a2', 'from': 'src', 'to': 'dst2', 'route': 'astar', 'text': 'R2'},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []

        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'])
        assert len(lint_arrows) == 2
        wall_obs = [hinh['wall']]
        for frm, to, pts, _hd, meta in lint_arrows:
            assert len(pts) >= 3, f'Expected orthogonal A* detour, got {pts}'
            # Verify obstacle interior is completely avoided
            assert ve._xuyen(pts, hinh[frm], hinh[to], wall_obs, co=0) is None
            # Verify every segment is strictly orthogonal
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                assert abs(x0 - x1) < 1e-3 or abs(y0 - y1) < 1e-3

        # Verify SegmentTracker separated the two A* polylines (not identical corridors)
        assert lint_arrows[0][2] != lint_arrows[1][2]

    def test_radial_and_grid_layouts_validate_strictly_without_coords_and_compile(self):
        radial_spec = {
            'target': 'og',
            'layout': {'mode': 'radial', 'center': 'hub', 'radius': 200, 'ringGap': 150, 'startAngle': -90},
            'elements': [
                {'t': 'box', 'id': 'hub', 'text': 'Core Hub', 'fill': 'l4'},
                {'t': 'box', 'id': 's1', 'text': 'Auth'},
                {'t': 'box', 'id': 's2', 'text': 'Billing'},
                {'t': 'box', 'id': 's3', 'text': 'Search'},
                {'t': 'box', 'id': 's4', 'text': 'Notify'},
                {'t': 'arrow', 'from': 'hub', 'to': 's1'},
                {'t': 'arrow', 'from': 'hub', 'to': 's2'},
                {'t': 'arrow', 'from': 'hub', 'to': 's3'},
                {'t': 'arrow', 'from': 'hub', 'to': 's4'},
            ],
        }
        errs, warns = VS.validate_spec(radial_spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        built = ve.build_spec(radial_spec, strict=True, validate=True)
        assert len(built['skeleton']) > 0

        grid_spec = {
            'layout': {'mode': 'grid', 'cols': 3, 'gapX': 50, 'gapY': 40, 'align': 'center'},
            'elements': [
                {'t': 'box', 'id': f'n{i}', 'text': f'Service {i}'} for i in range(1, 7)
            ],
        }
        errs2, warns2 = VS.validate_spec(grid_spec, ve, strict_keys=True)
        assert errs2 == [] and warns2 == []
        built2 = ve.build_spec(grid_spec, strict=True, validate=True)
        assert len(built2['hinh']) == 6

        # Invalid layout dict properties must fail schema validation
        for bad_layout in (
            {'mode': 'radial', 'radius': 0},
            {'mode': 'radial', 'ringGap': -10},
            {'mode': 'radial', 'center': ''},
            {'mode': 'grid', 'cols': 0},
            {'mode': 'grid', 'cols': True},
            {'mode': 'grid', 'gapX': -5},
        ):
            bad_errs, _ = VS.validate_spec(
                {'layout': bad_layout, 'elements': [{'t': 'box', 'id': 'a', 'text': 'A'}]},
                ve,
                strict_keys=True,
            )
            assert bad_errs, f'Expected validation error for layout={bad_layout!r}'

    def test_link_and_tooltip_schema_validation(self):
        good = {
            'elements': [
                {
                    't': 'box',
                    'id': 'api',
                    'x': 20,
                    'y': 20,
                    'w': 140,
                    'h': 56,
                    'text': 'API Gateway',
                    'link': 'https://docs.example.com/api',
                    'tooltip': 'Handles ingress routing and auth',
                },
                {
                    't': 'box',
                    'id': 'db',
                    'x': 240,
                    'y': 20,
                    'w': 140,
                    'h': 56,
                    'text': 'Orders DB',
                    'link': '#orders-schema',
                    'tooltip': 'Primary PostgreSQL cluster',
                },
                {
                    't': 'arrow',
                    'id': 'e1',
                    'from': 'api',
                    'to': 'db',
                    'link': './runbook.html',
                    'tooltip': 'TLS 1.3 pooled SQL',
                },
            ],
        }
        errs, warns = VS.validate_spec(good, ve, strict_keys=True)
        assert errs == [] and warns == []

        for bad_link in (
            'javascript:alert(1)',
            'data:text/html,<script>alert(1)</script>',
            'http://insecure.example.com',
            'https://example.com/\x00bad',
            12345,
        ):
            e_list, _ = VS.validate_spec(
                {'elements': [{'t': 'box', 'id': 'x', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'link': bad_link}]},
                ve,
                strict_keys=True,
            )
            assert any('link' in m.lower() for m in e_list), f'Expected link error for {bad_link!r}, got {e_list}'

        for bad_tip in (123, True, 'X' * 501):
            e_list, _ = VS.validate_spec(
                {'elements': [{'t': 'box', 'id': 'x', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'tooltip': bad_tip}]},
                ve,
                strict_keys=True,
            )
            assert any('tooltip' in m.lower() for m in e_list), f'Expected tooltip error for {bad_tip!r}, got {e_list}'


# ───────────────────────── 2. Config, DSL, YAML & Upgrade CLI ─────────────────────────

class TestConfigDslYamlUpgradeCli:
    def test_config_flag_and_autodiscovery_precedence(self, tmp_path, capsys):
        proj = tmp_path / 'repo'
        sub = proj / 'docs'
        sub.mkdir(parents=True)

        (proj / 've.config.json').write_text(
            json.dumps({
                'style': 'clean',
                'palette': 'ocean',
                'target': 'docs',
                'scale': 2,
                'standaloneSvg': True,
            }),
            encoding='utf-8',
        )
        spec_p = sub / 'arch.json'
        spec_p.write_text(
            json.dumps({
                'elements': [
                    {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'API'},
                    {'t': 'box', 'id': 'b', 'x': 220, 'y': 20, 'w': 120, 'h': 50, 'text': 'DB'},
                    {'t': 'arrow', 'from': 'a', 'to': 'b'},
                ],
            }),
            encoding='utf-8',
        )

        # Auto-discovery from nested docs/ picks up parent ve.config.json
        rc = ve.main([str(spec_p), '--dry-run', '--json'])
        assert rc == 0
        rec = json.loads(capsys.readouterr().out)[0]
        assert rec['style'] == 'clean'
        assert rec['palette'] == 'ocean'

        # Explicit CLI flags override project config
        rc2 = ve.main([str(spec_p), '--style', 'blueprint', '--palette', 'warm', '--dry-run', '--json'])
        assert rc2 == 0
        rec2 = json.loads(capsys.readouterr().out)[0]
        assert rec2['style'] == 'blueprint'
        assert rec2['palette'] == 'warm'

        # --no-config suppresses auto-discovery
        rc3 = ve.main([str(spec_p), '--no-config', '--dry-run', '--json'])
        assert rc3 == 0
        rec3 = json.loads(capsys.readouterr().out)[0]
        assert rec3['style'] == 'sketch'
        assert rec3['palette'] == 'default'

        # Explicit --config path works from outside repo
        alt_cfg = tmp_path / 'custom.config.json'
        alt_cfg.write_text(json.dumps({'style': 'blueprint', 'palette': 'slate'}), encoding='utf-8')
        rc4 = ve.main([str(spec_p), '--config', str(alt_cfg), '--dry-run', '--json'])
        assert rc4 == 0
        rec4 = json.loads(capsys.readouterr().out)[0]
        assert rec4['style'] == 'blueprint'
        assert rec4['palette'] == 'slate'

    def test_yaml_and_ve_dsl_inputs_and_emit_dsl_cli(self, tmp_path, capsys):
        dsl_p = tmp_path / 'service.ve'
        dsl_p.write_text(
            'title "Checkout Architecture"\n'
            'layout dag-lr\n'
            'style clean\n'
            'palette ocean\n\n'
            'gw[gateway]: "API Gateway"\n'
            'svc[service, fill=l4]: "Order Service"\n'
            'pg[postgres]: "Orders DB"\n\n'
            'gw -> svc: "REST"\n'
            'svc -> pg: "SQL"\n',
            encoding='utf-8',
        )
        rc = ve.main([str(dsl_p), '--dry-run', '--json'])
        assert rc == 0
        rec = json.loads(capsys.readouterr().out)[0]
        assert rec['ok'] is True
        assert rec['style'] == 'clean'
        assert rec['palette'] == 'ocean'

        # Native YAML spec input
        yaml_p = tmp_path / 'pipeline.yaml'
        yaml_p.write_text(
            'title: Ingest Pipeline\n'
            'layout: dag-lr\n'
            'elements:\n'
            '  - t: box\n'
            '    id: ing\n'
            '    text: Ingest\n'
            '  - t: box\n'
            '    id: store\n'
            '    text: Warehouse\n'
            '  - t: arrow\n'
            '    from: ing\n'
            '    to: store\n',
            encoding='utf-8',
        )
        rc_y = ve.main([str(yaml_p), '--dry-run', '--json'])
        assert rc_y == 0
        rec_y = json.loads(capsys.readouterr().out)[0]
        assert rec_y['ok'] is True

        # --emit-dsl to stdout (default when omitted or '-')
        rc_e1 = ve.main([str(yaml_p), '--emit-dsl'])
        assert rc_e1 == 0
        dsl_out = capsys.readouterr().out
        assert 'Ingest' in dsl_out and 'Warehouse' in dsl_out
        parsed_back = VDSL.parse_dsl(dsl_out)
        assert len(parsed_back['elements']) == 3

        # --emit-dsl to file path
        out_ve = tmp_path / 'emitted.ve'
        rc_e2 = ve.main([str(yaml_p), '--emit-dsl', str(out_ve)])
        assert rc_e2 == 0
        capsys.readouterr()
        assert out_ve.is_file()
        assert len(VDSL.parse_dsl(out_ve.read_text(encoding='utf-8'))['elements']) == 3

        # --emit-dsl - with --json rejected cleanly
        rc_bad = ve.main([str(yaml_p), '--emit-dsl', '-', '--json'])
        assert rc_bad == 1
        assert '--emit-dsl -' in capsys.readouterr().err

    def test_upgrade_dir_cli(self, tmp_path, capsys):
        repo = tmp_path / 'sample_repo'
        repo.mkdir()
        (repo / 'clean.json').write_text(
            json.dumps({
                'elements': [
                    {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'API'},
                    {'t': 'box', 'id': 'b', 'x': 220, 'y': 20, 'w': 120, 'h': 50, 'text': 'DB'},
                    {'t': 'arrow', 'from': 'a', 'to': 'b'},
                ],
            }),
            encoding='utf-8',
        )
        (repo / 'broken.json').write_text(
            json.dumps({'elements': [{'t': 'not_a_real_type', 'x': 0, 'y': 0}]}),
            encoding='utf-8',
        )
        rep_dir = tmp_path / 'upgrade_reports'

        rc = ve.main(['--upgrade-dir', str(repo), '--out', str(rep_dir), '--max-preview', '5', '--json'])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload['summary']['total_specs'] == 2
        assert payload['summary']['group_a_count'] == 1
        assert payload['summary']['group_d_count'] == 1
        assert (rep_dir / 'upgrade-report.json').is_file()
        assert (rep_dir / 'upgrade-report.md').is_file()
        assert (rep_dir / 'upgrade-report.html').is_file()

        # Under --strict, presence of Group D errors exits 1
        rc_strict = ve.main(['--upgrade-dir', str(repo), '--dry-run', '--strict', '--json'])
        assert rc_strict == 1
        capsys.readouterr()

    def test_upgrade_dir_cli_text_output_prints_markdown_html_json_paths(self, tmp_path, capsys):
        repo = tmp_path / 'text_repo'
        repo.mkdir()
        (repo / 'ok.json').write_text(
            json.dumps({
                'elements': [
                    {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'API'},
                ],
            }),
            encoding='utf-8',
        )
        rep_dir = tmp_path / 'text_reports'
        rc = ve.main(['--upgrade-dir', str(repo), '--out', str(rep_dir)])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'upgrade-report.md' in out
        assert 'upgrade-report.html' in out
        assert 'upgrade-report.json' in out

    def test_daemon_batch_forwards_project_config_palette_when_cli_palette_omitted(self, tmp_path, monkeypatch, capsys):
        import ve_daemon as VD

        proj = tmp_path / 'cfg_daemon_proj'
        proj.mkdir()
        (proj / 've.config.json').write_text(
            json.dumps({'style': 'clean', 'palette': 'ocean', 'target': 'docs'}),
            encoding='utf-8',
        )
        spec_p = proj / 'arch.json'
        spec_p.write_text(
            json.dumps({
                'elements': [
                    {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'API'},
                    {'t': 'box', 'id': 'b', 'x': 220, 'y': 20, 'w': 120, 'h': 50, 'text': 'DB'},
                    {'t': 'arrow', 'from': 'a', 'to': 'b'},
                ],
            }),
            encoding='utf-8',
        )

        captured_calls = []

        def fake_render_via_daemon(spec_arg, **kwargs):
            captured_calls.append((spec_arg, kwargs))
            return {
                'ok': True, 'elements': 3, 'width': 360.0, 'height': 90.0,
                'scale': 1.0, 'smallestText': 16.0, 'palette': kwargs.get('palette') or 'default',
                'style': kwargs.get('style') or 'sketch', 'errors': [], 'warnings': [],
                'outputs': {'svg': str(proj / 'arch.svg'), 'excalidraw': str(proj / 'arch.excalidraw')},
            }

        monkeypatch.setattr(VD, 'render_via_daemon', fake_render_via_daemon)

        rc = ve.main([str(spec_p), '--daemon', '--svg-only'])
        assert rc == 0
        capsys.readouterr()
        assert len(captured_calls) == 1
        _arg, kw = captured_calls[0]
        assert kw['palette'] == 'ocean'
        assert kw['style'] == 'clean'
        assert kw['target'] == 'docs'

        # Custom inline palette from ve.config.json also forwards as JSON-serializable dict
        (proj / 've.config.json').write_text(
            json.dumps({
                'palette': {'tokens': {'l4': ['#1D4ED8', '#93C5FD']}},
            }),
            encoding='utf-8',
        )
        captured_calls.clear()
        rc2 = ve.main([str(spec_p), '--daemon', '--svg-only'])
        assert rc2 == 0
        capsys.readouterr()
        assert len(captured_calls) == 1
        pal_sent = captured_calls[0][1]['palette']
        assert isinstance(pal_sent, dict)
        assert pal_sent['tokens']['l4'] == ['#1D4ED8', '#93C5FD']
        json.dumps(pal_sent)  # must be strictly JSON-serializable for daemon RPC

    def test_mermaid_er_diagram_widens_rank_gap_and_clears_long_edge_labels(self):
        import ve_lint as VL

        mmd = (
            'erDiagram\n'
            '    CUSTOMER ||--o{ ORDER : places\n'
            '    ORDER ||--|{ LINE_ITEM : contains\n'
            '    PRODUCT ||--o{ LINE_ITEM : "referenced by"\n'
            '    CUSTOMER {\n'
            '        int id PK\n'
            '        string email UK\n'
            '    }\n'
            '    ORDER {\n'
            '        int id PK\n'
            '        int customer_id FK\n'
            '    }\n'
            '    LINE_ITEM {\n'
            '        int id PK\n'
            '        int order_id FK\n'
            '        int product_id FK\n'
            '        int qty\n'
            '    }\n'
            '    PRODUCT {\n'
            '        int id PK\n'
            '        string sku UK\n'
            '    }\n'
        )
        spec = VI.import_mermaid(mmd)
        assert spec['layout'] == 'dag-lr'
        assert spec['layoutRankGap'] >= 140
        assert spec['layoutGap'] >= 64

        errs_schema, warns_schema = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs_schema == [] and warns_schema == []

        built = ve.build_spec(spec)
        sk, raw, hinh, lint_arrows, goc = built['precomputed']
        conv = VL._synth_conv(sk, raw)
        cung, nhac = ve.soat(
            conv, hinh, lint_arrows, goc, sk, built['strategy'],
            spec_raw=built['elements'], ctx=built['ctx'],
        )
        assert cung == []
        assert not any('referenced by' in w for w in nhac), f'Unexpected label warnings: {nhac}'
        assert nhac == []


# ───────────────────────── 3. Importers v2 & MCP 14-Format Seams ─────────────────────────

class TestImportersAndMcp14Formats:
    EXPECTED_14_FORMATS = {
        'mermaid', 'compose', 'sql', 'k8s', 'gha', 'prisma', 'openapi', 'terraform',
        'cloudformation', 'otel', 'excalidraw', 'drawio', 'dot', 'dbml', 'auto',
    }

    def test_mcp_import_source_exposes_all_14_formats_and_imports_new_formats(self):
        srv = MCP.MCPServer()
        resp = srv.handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})
        tools = {t['name']: t for t in resp['result']['tools']}
        imp_schema = tools['import_source']['inputSchema']['properties']['format']
        assert set(imp_schema['enum']) == self.EXPECTED_14_FORMATS
        assert len(imp_schema['enum']) == 15
        assert set(VI.SUPPORTED_FORMATS) == self.EXPECTED_14_FORMATS

        samples = {
            'dot': 'digraph G { api -> db [label="SQL"]; }',
            'dbml': 'Table users {\n  id int [pk]\n  email varchar [unique]\n}\nTable orders {\n  id int [pk]\n  user_id int [ref: > users.id]\n}\n',
            'otel': json.dumps({
                'resourceSpans': [{
                    'resource': {'attributes': [{'key': 'service.name', 'value': {'stringValue': 'api'}}]},
                    'scopeSpans': [{
                        'spans': [{
                            'traceId': 't1', 'spanId': 's1', 'name': 'GET /orders',
                            'startTimeUnixNano': '1000000000', 'endTimeUnixNano': '1045000000',
                        }],
                    }],
                }],
            }),
            'excalidraw': json.dumps({
                'type': 'excalidraw',
                'version': 2,
                'elements': [
                    {'id': 'r1', 'type': 'rectangle', 'x': 20, 'y': 20, 'width': 140, 'height': 60, 'strokeColor': '#171b24', 'backgroundColor': '#dbeafe'},
                    {'id': 't1', 'type': 'text', 'x': 40, 'y': 40, 'width': 80, 'height': 20, 'text': 'Gateway', 'containerId': 'r1'},
                ],
            }),
            'drawio': (
                '<mxfile><diagram name="Arch"><mxGraphModel><root>'
                '<mxCell id="0"/><mxCell id="1" parent="0"/>'
                '<mxCell id="2" value="Web" style="rounded=1;" vertex="1" parent="1"><mxGeometry x="20" y="20" width="120" height="50" as="geometry"/></mxCell>'
                '<mxCell id="3" value="API" style="rounded=1;" vertex="1" parent="1"><mxGeometry x="220" y="20" width="120" height="50" as="geometry"/></mxCell>'
                '<mxCell id="4" value="HTTPS" edge="1" parent="1" source="2" target="3"><mxGeometry relative="1" as="geometry"/></mxCell>'
                '</root></mxGraphModel></diagram></mxfile>'
            ),
        }
        for fmt, src in samples.items():
            call_resp = srv.handle_message({
                'jsonrpc': '2.0',
                'id': 2,
                'method': 'tools/call',
                'params': {'name': 'import_source', 'arguments': {'format': fmt, 'source': src}},
            })
            assert not call_resp['result'].get('isError'), f'MCP import_source failed for {fmt}: {call_resp}'
            body = json.loads(call_resp['result']['content'][0]['text'])
            assert body['ok'] is True
            assert body['format'] == fmt
            errs, _ = VS.validate_spec(body['spec'], ve, strict_keys=True)
            assert errs == [], f'Imported {fmt} spec had schema errors: {errs}'

    def test_cli_from_new_formats_and_emit_dsl(self, tmp_path, capsys):
        dot_p = tmp_path / 'mesh.dot'
        dot_p.write_text('digraph Mesh {\n  gateway -> orders [label="gRPC"];\n  orders -> postgres;\n}\n', encoding='utf-8')
        rc = ve.main([str(dot_p), '--from', 'dot', '--emit-spec', '-', '--dry-run'])
        assert rc == 0
        out_spec = json.loads(capsys.readouterr().out)
        assert len(out_spec['elements']) >= 5

        out_ve = tmp_path / 'mesh.ve'
        rc2 = ve.main([str(dot_p), '--from', 'dot', '--emit-dsl', str(out_ve)])
        assert rc2 == 0
        capsys.readouterr()
        assert out_ve.is_file()
        assert 'gateway' in out_ve.read_text(encoding='utf-8')


# ───────────────────────── 4. Markdown Dialect & Steps Dry-Run Seams ─────────────────────────

class TestMdDialectAndStepsAnimCli:
    @pytest.mark.parametrize('dialect,expected_token', [
        ('github', '<picture>'),
        ('obsidian', '![['),
        ('slidev', 'dark:hidden'),
        ('marp', '![w:900 center'),
        ('docusaurus', '<ThemedImage'),
    ])
    def test_sync_md_dialect_cli_validation_and_forwarding(self, tmp_path, capsys, dialect, expected_token):
        md_p = tmp_path / 'doc.md'
        md_p.write_text(
            '# Architecture\n\n'
            '<!-- ve:sync name="svc" -->\n'
            '```ve\n'
            '{"elements": [{"t": "box", "id": "a", "x": 20, "y": 20, "w": 120, "h": 50, "text": "API"}]}\n'
            '```\n',
            encoding='utf-8',
        )
        rc = ve.main(['--sync-md', str(md_p), '--md-dialect', dialect, '--dry-run', '--json'])
        assert rc == 0
        res = json.loads(capsys.readouterr().out)
        assert res['ok'] is True
        assert res['totalBlocks'] == 1

        # Verify render_marker_html directly matches expected syntax token for this dialect
        import ve_sync_md as VSMD
        snippet = VSMD.render_marker_html(name='svc', digest='a1b2c3d4', alt='svc', fmt='png', dialect=dialect)
        assert expected_token in snippet

    def test_sync_md_invalid_dialect_rejected(self, tmp_path, capsys):
        md_p = tmp_path / 'doc.md'
        md_p.write_text('# Empty\n', encoding='utf-8')
        rc = ve.main(['--sync-md', str(md_p), '--md-dialect', 'not-a-dialect', '--dry-run'])
        assert rc == 1
        assert '--md-dialect' in capsys.readouterr().err

    def test_steps_apng_gif_cli_dry_run_and_guards(self, tmp_path, capsys):
        spec_p = tmp_path / 'story.json'
        spec_p.write_text(
            json.dumps({
                'title': 'Progressive Flow',
                'elements': [
                    {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 120, 'h': 50, 'text': 'Step 1', 'step': 1},
                    {'t': 'box', 'id': 'b', 'x': 220, 'y': 20, 'w': 120, 'h': 50, 'text': 'Step 2', 'step': 2},
                    {'t': 'arrow', 'from': 'a', 'to': 'b', 'step': 2},
                ],
            }),
            encoding='utf-8',
        )
        rc = ve.main([str(spec_p), '--steps-apng', '--steps-gif', '--anim-delay', '900', '--dry-run', '--json'])
        assert rc == 0
        rec = json.loads(capsys.readouterr().out)
        assert rec['ok'] is True
        assert rec['stepCount'] == 2
        assert rec['animDelayMs'] == 900

        # Reject --svg-only with --steps-apng / --steps-gif
        rc_bad = ve.main([str(spec_p), '--steps-apng', '--svg-only', '--dry-run'])
        assert rc_bad == 1
        assert '--steps-apng' in capsys.readouterr().err

        # Reject out-of-range --anim-delay
        rc_bad2 = ve.main([str(spec_p), '--steps-gif', '--anim-delay', '5', '--dry-run'])
        assert rc_bad2 == 1
        assert '--anim-delay' in capsys.readouterr().err


# ───────────────────────── 5. Real Chromium End-to-End Renders ─────────────────────────

@pytest.mark.slow
class TestWave2RealChromiumIntegration:
    def test_interactive_svg_and_explorer_html_end_to_end(self, tmp_path, capsys):
        spec_p = tmp_path / 'clickable.ve'
        spec_p.write_text(
            'title "Interactive Platform"\n'
            'layout dag-lr\n'
            'style clean\n'
            'palette ocean\n\n'
            'gw[gateway, link="https://docs.example.com/gw", tooltip="Edge API gateway"]: "API Gateway"\n'
            'svc[service, fill=l4, link="#svc-details", tooltip="Order processing service"]: "Orders"\n'
            'db[postgres, tooltip="Primary PostgreSQL database"]: "Orders DB"\n\n'
            'gw -> svc: "gRPC"\n'
            'svc -> db: "SQL"\n',
            encoding='utf-8',
        )
        out_dir = tmp_path / 'out'
        rc = ve.main([str(spec_p), '--interactive', '--svg-only', '--out', str(out_dir), '--json'])
        assert rc == 0
        rec = json.loads(capsys.readouterr().out)[0]
        assert rec['ok'] is True

        svg_path = pathlib.Path(rec['outputs']['svg'])
        html_path = pathlib.Path(rec['outputs']['interactiveHtml'])
        assert svg_path.is_file()
        assert html_path.is_file()

        svg_text = svg_path.read_text(encoding='utf-8')
        assert T.audit(svg_text) == []
        assert 'data-ve-id="gw"' in svg_text
        assert 'data-ve-id="svc"' in svg_text
        assert 'data-ve-id="db"' in svg_text
        assert 'href="https://docs.example.com/gw"' in svg_text
        assert 'rel="noopener noreferrer"' in svg_text
        assert 'target="_blank"' in svg_text
        assert 'Edge API gateway' in svg_text
        assert 'Primary PostgreSQL database' in svg_text

        html_text = html_path.read_text(encoding='utf-8')
        assert 'Content-Security-Policy' in html_text
        assert 'Interactive Platform' in html_text
        assert 'data-ve-id="gw"' in html_text

    def test_steps_apng_and_gif_end_to_end(self, tmp_path, capsys):
        spec_p = tmp_path / 'anim.json'
        spec_p.write_text(
            json.dumps({
                'title': '2-Step Flow',
                'style': 'clean',
                'elements': [
                    {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 130, 'h': 52, 'text': 'Client', 'fill': 'l4', 'step': 1},
                    {'t': 'box', 'id': 'b', 'x': 230, 'y': 20, 'w': 130, 'h': 52, 'text': 'Server', 'fill': 'l3', 'step': 2},
                    {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'HTTPS', 'step': 2},
                ],
            }),
            encoding='utf-8',
        )
        out_dir = tmp_path / 'steps_out'
        rc = ve.main([
            str(spec_p), '--steps-apng', '--steps-gif', '--anim-delay', '800',
            '--out', str(out_dir), '--json',
        ])
        assert rc == 0
        rec = json.loads(capsys.readouterr().out)
        assert rec['ok'] is True
        apng_p = pathlib.Path(rec['apng'])
        gif_p = pathlib.Path(rec['gif'])
        assert apng_p.is_file() and gif_p.is_file()

        apng_bytes = apng_p.read_bytes()
        assert apng_bytes[:8] == b'\x89PNG\r\n\x1a\n'
        assert b'acTL' in apng_bytes and b'fcTL' in apng_bytes and b'fdAT' in apng_bytes

        gif_bytes = gif_p.read_bytes()
        assert gif_bytes[:6] == b'GIF89a'
        assert b'NETSCAPE2.0' in gif_bytes
        w, h = struct.unpack('<HH', gif_bytes[6:10])
        assert w > 0 and h > 0

    def test_scan_html_end_to_end(self, tmp_path, capsys):
        repo = tmp_path / 'mini_repo'
        (repo / 'app').mkdir(parents=True)
        (repo / 'requirements.txt').write_text('fastapi>=0.110\npsycopg2-binary\nredis\n', encoding='utf-8')
        (repo / 'app' / 'main.py').write_text('from app import db\n\ndef handler():\n    return db.query()\n', encoding='utf-8')
        (repo / 'app' / 'db.py').write_text('def query():\n    return []\n', encoding='utf-8')

        out_dir = tmp_path / 'scan_out'
        rc = ve.main(['--scan', str(repo), '--scan-html', '--svg-only', '--out', str(out_dir), '--json'])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload['ok'] is True
        exp_p = pathlib.Path(payload['pack']['interactiveHtml'])
        assert exp_p.is_file()
        html_text = exp_p.read_text(encoding='utf-8')
        assert 'Architecture Explorer' in html_text
        assert 'Content-Security-Policy' in html_text
        assert 've-tab' in html_text or 'data-view="overview"' in html_text
