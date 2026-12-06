"""Comprehensive test suite for Wave 2 Track A:
  - `scripts/ve_config.py` (Project Config discovery, confinement, validation, CLI merge)
  - `scripts/ve_dsl.py` (Compact `.ve` DSL compiler, reverse-emitter, native YAML/JSON/VE loader)
  - `scripts/ve_upgrade.py` (Batch Repo Diagram Upgrade, 4-group classifier, cost estimator, reports)
"""
from __future__ import annotations

import ast
import json
import math
import os
import pathlib
import sys
from unittest import mock

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCR = ROOT / 'scripts'
ENG = ROOT / 'engine'
for p in (str(SCR), str(ENG)):
    if p not in sys.path:
        sys.path.insert(0, p)

import theme as T  # noqa: E402
import ve_config as VCFG  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_dsl as VDSL  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_svg_sanitize as SVGSAN  # noqa: E402
import ve_upgrade as VUPG  # noqa: E402
import ve_visual_qa as VVQA  # noqa: E402


# ═══════════════════════════ HELPERS ═══════════════════════════

def _make_solid_png(width: int, height: int, rgb: tuple[int, int, int], stripe_rgb: tuple[int, int, int] | None = None) -> bytes:
    """Create a valid pure-stdlib RGBA PNG using `ve_visual_qa.encode_png`."""
    rgba = bytearray(width * height * 4)
    r, g, b = rgb
    for y in range(height):
        for x in range(width):
            i = (y * width + x) * 4
            if stripe_rgb is not None and 20 <= x < width - 20 and 20 <= y < 44:
                rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3] = stripe_rgb[0], stripe_rgb[1], stripe_rgb[2], 255
            else:
                rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3] = r, g, b, 255
    return VVQA.encode_png(width, height, rgba)


def _compile_and_validate(spec: dict, *, base_dir: pathlib.Path | None = None) -> tuple[list, list]:
    errs, warns = VS.validate_spec(spec, VCORE, base_dir=base_dir)
    assert errs == [], f'Schema validation errors: {errs}'
    ctx = VCORE.RenderContext.from_spec(spec, base_dir=base_dir)
    sk, raw, hinh, la, goc = VCORE.dung(spec['elements'], ctx=ctx)
    assert len(sk) + len(raw) > 0
    return sk, raw


# ═══════════════════════════ 1. INVARIANTS & PURE-STDLIB AST ═══════════════════════════

class TestModuleInvariants:
    """Verify zero third-party deps and zero forbidden middle dots across all Track A files."""

    @pytest.mark.parametrize('rel_path', [
        'scripts/ve_config.py',
        'scripts/ve_dsl.py',
        'scripts/ve_upgrade.py',
    ])
    def test_pure_stdlib_imports_only(self, rel_path: str) -> None:
        src = (ROOT / rel_path).read_text(encoding='utf-8')
        tree = ast.parse(src, filename=rel_path)
        stdlib = set(sys.stdlib_module_names)
        allowed_local = {
            'theme',
            've_autofix',
            've_autolayout',
            've_components',
            've_connectors',
            've_core',
            've_daemon',
            've_dsl',
            've_fs_guard',
            've_layout',
            've_lint',
            've_metrics',
            've_render',
            've_schema',
            've_svg_sanitize',
            've_upgrade',
            've_visual_qa',
            've_yaml',
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split('.')[0]
                    assert top in stdlib or top in allowed_local, f'{rel_path} imports non-stdlib module: {top}'
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split('.')[0]
                assert top in stdlib or top in allowed_local, f'{rel_path} imports non-stdlib module: {top}'

    @pytest.mark.parametrize('rel_path', [
        'scripts/ve_config.py',
        'scripts/ve_dsl.py',
        'scripts/ve_upgrade.py',
        'tests/test_p8_config_dsl_upgrade.py',
    ])
    def test_zero_middle_dot_characters(self, rel_path: str) -> None:
        txt = (ROOT / rel_path).read_text(encoding='utf-8')
        forbidden = '\u00b7'
        assert forbidden not in txt, f'Forbidden U+00B7 middle dot found in {rel_path}'


# ═══════════════════════════ 2. PROJECT CONFIG (`ve_config.py`) ═══════════════════════════

class TestProjectConfig:
    def test_find_and_load_ve_config_precedence_and_walk_up(self, tmp_path: pathlib.Path) -> None:
        repo = tmp_path / 'repo'
        nested = repo / 'docs' / 'arch' / 'deep'
        nested.mkdir(parents=True)
        (repo / '.git').mkdir()

        # Both ve.config.json and .verc.json present -> ve.config.json wins
        (repo / '.verc.json').write_text(json.dumps({'style': 'blueprint'}), encoding='utf-8')
        cfg_data = {
            '$schema': './ve.config.schema.json',
            '_': 'Project defaults',
            'palette': 'ocean',
            'style': 'clean',
            'target': 'docs',
            'scale': 2,
            'standaloneSvg': True,
            'transparent': False,
            'frameless': True,
            'mdDialect': 'docusaurus',
            'auditVisual': True,
            'strict': True,
            'outDir': 'build/diagrams',
            'lang': 'en',
            'brand': {
                'name': 'Acme Platform',
                'watermark': 'Confidential',
                'accent': 'l4',
            },
        }
        (repo / 've.config.json').write_text(json.dumps(cfg_data), encoding='utf-8')

        found = VCFG.find_config_path(nested, root_dir=repo)
        assert found == (repo / 've.config.json').resolve()

        loaded = VCFG.load_project_config(start_dir=nested, root_dir=repo)
        assert loaded['palette'] == 'ocean'
        assert loaded['style'] == 'clean'
        assert loaded['target'] == 'docs'
        assert loaded['scale'] == 2
        assert loaded['standaloneSvg'] is True
        assert loaded['mdDialect'] == 'docusaurus'
        assert loaded['brand']['accent'] == 'l4'
        assert '$schema' not in loaded
        assert '_' not in loaded
        assert VCFG.validate_project_config(loaded) == []

    def test_find_config_stops_at_git_root_and_falls_back_to_verc(self, tmp_path: pathlib.Path) -> None:
        outer = tmp_path / 'outer'
        inner = outer / 'inner_repo'
        sub = inner / 'src'
        sub.mkdir(parents=True)

        # Outer config above .git must NOT be loaded when inner has .git
        (outer / 've.config.json').write_text(json.dumps({'palette': 'warm'}), encoding='utf-8')
        (inner / '.git').mkdir()

        assert VCFG.find_config_path(sub) is None
        assert VCFG.load_project_config(start_dir=sub) == {}

        # Placing .verc.json at git root IS discovered
        (inner / '.verc.json').write_text(json.dumps({'palette': 'slate', 'target': 'og'}), encoding='utf-8')
        found = VCFG.find_config_path(sub)
        assert found == (inner / '.verc.json').resolve()
        loaded = VCFG.load_project_config(start_dir=sub)
        assert loaded == {'palette': 'slate', 'target': 'og'}

    def test_find_config_from_file_path_start_dir(self, tmp_path: pathlib.Path) -> None:
        proj = tmp_path / 'proj'
        sub = proj / 'diagrams'
        sub.mkdir(parents=True)
        spec_file = sub / 'arch.ve'
        spec_file.write_text('api[nestjs]\n', encoding='utf-8')
        (proj / 've.config.json').write_text(json.dumps({'style': 'blueprint'}), encoding='utf-8')

        found = VCFG.find_config_path(spec_file, root_dir=proj)
        assert found == (proj / 've.config.json').resolve()

    def test_symlink_confinement_rejects_symlink_config_and_escape(self, tmp_path: pathlib.Path) -> None:
        outside = tmp_path / 'outside'
        outside.mkdir()
        secret_cfg = outside / 'secret.json'
        secret_cfg.write_text(json.dumps({'palette': 'warm'}), encoding='utf-8')

        repo = tmp_path / 'repo'
        repo.mkdir()
        link_cfg = repo / 've.config.json'
        link_cfg.symlink_to(secret_cfg)

        with pytest.raises(VCFG.ConfigError, match='symlink'):
            VCFG.find_config_path(repo, root_dir=repo)

        with pytest.raises(VCFG.ConfigError, match='symlink'):
            VCFG.load_project_config(config_path=link_cfg, root_dir=repo)

        # Explicit config_path escaping root_dir is rejected
        with pytest.raises(VCFG.ConfigError, match='escapes'):
            VCFG.load_project_config(config_path=secret_cfg, root_dir=repo)

        # Missing explicit config_path raises FileNotFoundError
        with pytest.raises(FileNotFoundError):
            VCFG.load_project_config(config_path=repo / 'missing.json', root_dir=repo)

    def test_oversized_config_rejected(self, tmp_path: pathlib.Path) -> None:
        big = tmp_path / 've.config.json'
        big.write_text('{"_":"' + ('x' * (VCFG.MAX_CONFIG_BYTES + 64)) + '"}', encoding='utf-8')
        with pytest.raises(VCFG.ConfigError, match='maximum allowed size'):
            VCFG.load_project_config(config_path=big, root_dir=tmp_path)

    def test_validate_project_config_catches_invalid_values_and_raw_hex(self, tmp_path: pathlib.Path) -> None:
        bad = {
            'palete': 'ocean',               # typo -> suggestion
            'palette': 'nonexistent_pal',
            'style': 'neon',
            'target': 'billboard',
            'scale': True,                   # bool must not pass as int
            'standaloneSvg': 'yes',
            'mdDialect': 'confluence',
            'lang': '123 bad lang',
            'outDir': '../escape',
            'brand': {
                'name': '   ',
                'watermark': 123,
                'accent': '#1e5ae8',         # raw hex forbidden!
                'extraKey': 'nope',
            },
        }
        errs = VCFG.validate_project_config(bad, base_dir=tmp_path, root_dir=tmp_path)
        joined = '\n'.join(errs)
        assert 'Did you mean: palette' in joined
        assert 'style' in joined
        assert 'target' in joined
        assert 'scale' in joined
        assert 'standaloneSvg' in joined
        assert 'mdDialect' in joined
        assert 'lang' in joined
        assert 'outDir rejected' in joined
        assert 'not a raw hex color' in joined
        assert 'brand.extraKey' in joined

        # NaN and out-of-range scale rejected
        assert VCFG.validate_project_config({'scale': float('nan')})
        assert VCFG.validate_project_config({'scale': 0.25})
        assert VCFG.validate_project_config({'scale': 5.0})

    def test_merge_cli_defaults_precedence_and_immutability(self) -> None:
        base_cfg = {
            'palette': 'ocean',
            'style': 'clean',
            'scale': 2.0,
            'strict': True,
            'standaloneSvg': True,
            'mdDialect': 'obsidian',
            'outDir': 'docs/figs',
            'brand': {'name': 'Acme', 'accent': 'l4', 'watermark': 'Internal'},
        }
        cli = {
            '--palette': None,            # None should NOT override base_cfg
            '--style': 'blueprint',       # CLI flag wins
            'strict': False,              # Explicit False overrides True
            '--out': 'custom/out',        # CLI flag maps to outDir
            'md_dialect': 'slidev',       # snake_case maps to mdDialect
            'audit_visual': True,
            'brand': {'accent': 'node'},  # deep-merges into brand
        }
        snap_cfg = json.dumps(base_cfg, sort_keys=True)
        snap_cli = json.dumps(cli, sort_keys=True)

        merged = VCFG.merge_cli_defaults(base_cfg, cli)
        assert merged['palette'] == 'ocean'
        assert merged['style'] == 'blueprint'
        assert merged['scale'] == 2.0
        assert merged['strict'] is False
        assert merged['standaloneSvg'] is True
        assert merged['outDir'] == 'custom/out'
        assert merged['mdDialect'] == 'slidev'
        assert merged['auditVisual'] is True
        assert merged['brand'] == {'name': 'Acme', 'accent': 'node', 'watermark': 'Internal'}

        # Inputs untouched
        assert json.dumps(base_cfg, sort_keys=True) == snap_cfg
        assert json.dumps(cli, sort_keys=True) == snap_cli

    def test_custom_palette_file_confinement_and_validation(self, tmp_path: pathlib.Path) -> None:
        repo = tmp_path / 'repo'
        repo.mkdir()
        pal_ok = repo / 'brand-palette.json'
        pal_ok.write_text(json.dumps({'tokens': {'l4': ['#1E5AE8', '#5B8DFF']}}), encoding='utf-8')
        (repo / 've.config.json').write_text(json.dumps({'palette': 'brand-palette.json'}), encoding='utf-8')
        loaded = VCFG.load_project_config(start_dir=repo, root_dir=repo)
        assert loaded == {'palette': 'brand-palette.json'}

        # Palette file escaping root_dir rejected
        outside_pal = tmp_path / 'outside-pal.json'
        outside_pal.write_text(json.dumps({'tokens': {'l4': ['#1E5AE8', '#5B8DFF']}}), encoding='utf-8')
        (repo / 've.config.json').write_text(json.dumps({'palette': '../outside-pal.json'}), encoding='utf-8')
        with pytest.raises(VCFG.ConfigError, match='palette path rejected'):
            VCFG.load_project_config(start_dir=repo, root_dir=repo)

        # Malformed palette file rejected
        bad_pal = repo / 'bad-pal.json'
        bad_pal.write_text('{"tokens": {"l4": ["not-a-hex", "#5B8DFF"]}}', encoding='utf-8')
        (repo / 've.config.json').write_text(json.dumps({'palette': 'bad-pal.json'}), encoding='utf-8')
        with pytest.raises(VCFG.ConfigError, match='hex'):
            VCFG.load_project_config(start_dir=repo, root_dir=repo)

    def test_default_root_dir_none_confinement_and_standalone_palette_checks(self, tmp_path: pathlib.Path) -> None:
        outside_pal = tmp_path / 'outside_pal.json'
        outside_pal.write_text(json.dumps({'tokens': {'l4': ['#1E5AE8', '#5B8DFF']}}), encoding='utf-8')
        repo = tmp_path / 'proj_repo'
        (repo / '.git').mkdir(parents=True)

        # Even with root_dir=None (default CLI auto-discovery), palette escaping config dir is blocked
        (repo / 've.config.json').write_text(json.dumps({'palette': '../outside_pal.json'}), encoding='utf-8')
        with pytest.raises(VCFG.ConfigError, match='palette path rejected'):
            VCFG.load_project_config(start_dir=repo)

        # Even with root_dir=None, outDir escaping config dir is blocked
        (repo / 've.config.json').write_text(json.dumps({'outDir': '../escape_out'}), encoding='utf-8')
        with pytest.raises(VCFG.ConfigError, match='outDir rejected'):
            VCFG.load_project_config(start_dir=repo)

        # Standalone validate_project_config rejects system/sensitive palette paths & invalid JSON files
        hosts_p = pathlib.Path('/etc/hosts')
        if hosts_p.exists():
            assert VCFG.validate_project_config({'palette': str(hosts_p)})
            assert VCFG.validate_project_config({'palette': str(hosts_p.resolve())})
        not_pal = repo / 'plain.txt'
        not_pal.write_text('not valid json', encoding='utf-8')
        assert VCFG.validate_project_config({'palette': str(not_pal)})

        # Symlinked root_dir passed to load_project_config raises ConfigError consistently
        root_link = tmp_path / 'root_link'
        root_link.symlink_to(repo)
        with pytest.raises(VCFG.ConfigError, match='symlink'):
            VCFG.load_project_config(start_dir=repo, root_dir=root_link)

        # Non-standard JSON NaN constant rejected in config
        (repo / 've.config.json').write_text('{"scale": NaN}', encoding='utf-8')
        with pytest.raises(VCFG.ConfigError, match='Non-standard JSON constant'):
            VCFG.load_project_config(start_dir=repo, root_dir=repo)


# ═══════════════════════════ 3. `.ve` DSL & YAML LOADER (`ve_dsl.py`) ═══════════════════════════

class TestVeDSLAndLoader:
    def test_parse_dsl_full_syntax_validates_and_compiles(self) -> None:
        dsl = """
        # Architecture diagram in compact .ve DSL
        // Supports both # and // comments
        title "Order Processing Platform"
        caption "End-to-end checkout flow across API, cache, and database."
        strategy architecture
        layout dag-auto
        style clean
        palette slate
        target wide
        elbow true
        autoRoute true

        client[browser]: "Web Client #1"
        box_plain: "Webhook Receiver"

        zone vpc[aws-vpc, sub="10.0.0.0/16"] "Prod VPC" {
          api[nestjs, text="API Gateway", sub="REST + gRPC", replicas=3, color=l4, fill=soft]
          cache[redis]: "Session Cache"
          pg[postgres]
        }

        frame core "Core Services" { api, cache }

        client -> api: "HTTPS" {color: l4, step: 1}
        api <-> cache: "Sync" {color: l3}
        api --> pg: "async write" {color: node, step: 2}
        api <-> box_plain {req: "POST /hook", res: "202 Accepted", reqColor: l4, resColor: node}
        """
        spec = VDSL.parse_dsl(dsl)
        assert spec['title'] == 'Order Processing Platform'
        assert spec['strategy'] == 'architecture'
        assert spec['layout'] == 'dag-auto'
        assert spec['style'] == 'clean'
        assert spec['palette'] == 'slate'
        assert spec['target'] == 'wide'
        assert spec['elbow'] is True
        assert spec['autoRoute'] is True

        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert by_id['client'] == {'t': 'node', 'id': 'client', 'preset': 'browser', 'text': 'Web Client #1'}
        assert by_id['box_plain'] == {'t': 'box', 'id': 'box_plain', 'text': 'Webhook Receiver'}
        assert by_id['api']['preset'] == 'nestjs'
        assert by_id['api']['replicas'] == 3
        assert by_id['api']['color'] == 'l4'
        assert by_id['api']['fill'] == 'soft'
        assert by_id['pg'] == {'t': 'node', 'id': 'pg', 'preset': 'postgres'}
        assert by_id['vpc']['t'] == 'cloudzone'
        assert by_id['vpc']['zone'] == 'aws-vpc'
        assert by_id['vpc']['contains'] == ['api', 'cache', 'pg']
        assert by_id['core']['t'] == 'frame'
        assert by_id['core']['contains'] == ['api', 'cache']

        edges = [e for e in spec['elements'] if e['t'] in ('arrow', 'pair')]
        assert len(edges) == 4
        assert edges[0]['step'] == 1 and edges[0]['text'] == 'HTTPS'
        assert edges[1]['both'] is True and edges[1]['text'] == 'Sync'
        assert edges[2]['dashed'] is True and edges[2]['text'] == 'async write'
        assert edges[3]['t'] == 'pair' and edges[3]['req'] == 'POST /hook' and edges[3]['res'] == '202 Accepted'

        # Must validate with ZERO errors and compile cleanly via ve_core.dung()
        _compile_and_validate(spec)

    def test_parse_dsl_chained_edges_and_directive_name_node_disambiguation(self) -> None:
        dsl = """
        target wide
        title "Disambiguation Test"

        style[box]: "Style Service"
        target[nestjs]: "Target API"
        pg[postgres]

        style -> target -> pg: "SQL"
        """
        spec = VDSL.parse_dsl(dsl)
        assert spec['target'] == 'wide'
        assert spec['layout'] == 'dag-auto'  # auto-applied since nodes have no explicit coords
        arrows = [e for e in spec['elements'] if e['t'] == 'arrow']
        assert len(arrows) == 2
        assert (arrows[0]['from'], arrows[0]['to']) == ('style', 'target')
        assert (arrows[1]['from'], arrows[1]['to'], arrows[1]['text']) == ('target', 'pg', 'SQL')
        _compile_and_validate(spec)

    def test_emit_dsl_deterministic_roundtrip_on_selected_examples(self) -> None:
        example_names = [
            '01-request-flow.json',
            '15-code-evidence.json',
            '27-matrix-2x2.json',
            '28-funnel.json',
            '31-cloud-vpc-zones.json',
            '35-dag-microservices-k8s.json',
            '40-dag-code-line-anchors.json',
            '41-distributed-trace-waterfall.json',
            '42-sankey-conversion-funnel.json',
            '44-dag-progressive-cloud-story.json',
        ]
        for fname in example_names:
            ex_path = ROOT / 'examples' / fname
            orig = VDSL.load_spec_file(ex_path)
            dsl1 = VDSL.emit_dsl(orig)
            rt = VDSL.parse_dsl(dsl1)
            dsl2 = VDSL.emit_dsl(rt)
            assert dsl1 == dsl2, f'emit_dsl is not idempotent for {fname}'
            errs, _ = VS.validate_spec(rt, VCORE, base_dir=ex_path.parent)
            assert errs == [], f'Round-trip validation errors for {fname}: {errs}'
            ctx = VCORE.RenderContext.from_spec(rt, base_dir=ex_path.parent)
            els = VCORE.nap(ex_path, preloaded=rt)
            sk, raw, _, _, _ = VCORE.dung(els, ctx=ctx)
            assert len(sk) + len(raw) > 0

    def test_parse_dsl_dos_caps_and_strict_line_errors(self) -> None:
        # 4 MiB input size cap
        huge = 'a[box]: "' + ('x' * (VDSL.MAX_DSL_BYTES + 16)) + '"\n'
        with pytest.raises(VDSL.DSLParseError, match='maximum allowed size'):
            VDSL.parse_dsl(huge)

        # Depth cap on nested zones
        deep_zones = ''.join(f'zone z{i} "Z{i}" {{\n' for i in range(VDSL.MAX_DSL_DEPTH + 4))
        deep_zones += '  leaf[box]: "Leaf"\n' + ('}\n' * (VDSL.MAX_DSL_DEPTH + 4))
        with pytest.raises(VDSL.DSLParseError, match='nesting depth'):
            VDSL.parse_dsl(deep_zones)

        # Raw hex color rejected (both unquoted and quoted) with line number
        with pytest.raises(VDSL.DSLParseError) as exc_info:
            VDSL.parse_dsl('title "Hex"\napi[nestjs, color=#ff0000]\n')
        assert exc_info.value.line == 2
        assert 'raw hex' in str(exc_info.value).lower()

        with pytest.raises(VDSL.DSLParseError) as exc_info2:
            VDSL.parse_dsl('title "Hex"\n\napi[nestjs, color="#123456"]\n')
        assert exc_info2.value.line == 3
        assert 'raw hex' in str(exc_info2.value).lower()

        # Unterminated string reports line number
        with pytest.raises(VDSL.DSLParseError) as exc_u:
            VDSL.parse_dsl('title "Ok"\napi[nestjs]: "unterminated\n')
        assert exc_u.value.line == 2

        # Duplicate element ID reports line number
        with pytest.raises(VDSL.DSLParseError) as exc_dup:
            VDSL.parse_dsl('api[nestjs]\napi[postgres]\n')
        assert exc_dup.value.line == 2
        assert 'duplicate' in str(exc_dup.value).lower()

        # Unknown preset includes typo suggestion & line number
        with pytest.raises(VDSL.DSLParseError) as exc_pre:
            VDSL.parse_dsl('pg[postgrs]\n')
        assert exc_pre.value.line == 1
        assert 'postgres' in str(exc_pre.value)

        # Non-finite float rejected in emit_dsl
        with pytest.raises(VDSL.DSLParseError, match='non-finite'):
            VDSL.emit_dsl({'elements': [{'t': 'box', 'id': 'a', 'x': float('nan'), 'y': 0}]})

        # Nested raw hex color inside tags list rejected
        with pytest.raises(VDSL.DSLParseError) as exc_nested_hex:
            VDSL.parse_dsl('api[nestjs, tags=[{text: "TLS", color: "#ff0000"}]]\n')
        assert exc_nested_hex.value.line == 1
        assert 'raw hex' in str(exc_nested_hex.value).lower()

        # Deeply nested list exceeds depth cap
        deep_list = 'element box a {tags: ' + ('[' * (VDSL.MAX_DSL_DEPTH + 4)) + '1' + (']' * (VDSL.MAX_DSL_DEPTH + 4)) + '}\n'
        with pytest.raises(VDSL.DSLParseError, match='nesting depth'):
            VDSL.parse_dsl(deep_list)

        # Empty / comment-only `.ve` compiles to empty elements list cleanly
        empty_spec = VDSL.parse_dsl('# header comment\n// another comment\n')
        assert empty_spec == {'elements': []}
        assert VS.validate_spec(empty_spec, VCORE) == ([], [])

        # Non-bare `contains` IDs (with spaces) round-trip cleanly and idempotently
        spaced_spec = {
            'layout': 'dag-auto',
            'elements': [
                {'t': 'box', 'id': 'node 1', 'text': 'First'},
                {'t': 'box', 'id': 'node 2', 'text': 'Second'},
                {'t': 'frame', 'id': 'grp', 'title': 'Group', 'contains': ['node 1', 'node 2']},
            ],
        }
        dsl_sp1 = VDSL.emit_dsl(spaced_spec)
        rt_sp = VDSL.parse_dsl(dsl_sp1)
        dsl_sp2 = VDSL.emit_dsl(rt_sp)
        assert dsl_sp1 == dsl_sp2
        grp_el = next(e for e in rt_sp['elements'] if e.get('id') == 'grp')
        assert grp_el['contains'] == ['node 1', 'node 2']

        # Scientific notation floats round-trip cleanly; overflow float rejected
        sci_spec = {
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 1e-05, 'y': 2.5e-06, 'w': 1.2e+02, 'h': 60, 'text': 'Sci'},
            ],
        }
        dsl_sci = VDSL.emit_dsl(sci_spec)
        rt_sci = VDSL.parse_dsl(dsl_sci)
        assert math.isclose(rt_sci['elements'][0]['x'], 1e-05)
        assert math.isclose(rt_sci['elements'][0]['y'], 2.5e-06)
        assert math.isclose(rt_sci['elements'][0]['w'], 120.0)
        with pytest.raises(VDSL.DSLParseError, match='non-finite'):
            VDSL.parse_dsl('a[x=1e500, y=0]: "Huge"\n')

    def test_load_spec_file_json_yaml_yml_ve_and_confinement(self, tmp_path: pathlib.Path) -> None:
        repo = tmp_path / 'repo'
        repo.mkdir()

        # 1. Native YAML with anchor + merge key via ve_yaml.py
        yaml_spec = repo / 'arch.yaml'
        yaml_spec.write_text(
            """
            title: YAML Native Spec
            layout: dag-auto
            elbow: true
            elements:
              - &base_node
                t: node
                color: l4
                fill: soft
              - <<: *base_node
                id: api
                preset: nestjs
                text: API Gateway
              - t: node
                id: pg
                preset: postgres
                text: Orders DB
              - t: arrow
                from: api
                to: pg
                text: SQL
            """,
            encoding='utf-8',
        )
        loaded_yaml = VDSL.load_spec_file(yaml_spec, root_dir=repo)
        assert type(loaded_yaml) is dict
        assert loaded_yaml['title'] == 'YAML Native Spec'
        assert loaded_yaml['elements'][0]['t'] == 'node'
        # Verify merge worked cleanly and validates
        spec_for_val = {
            'title': loaded_yaml['title'],
            'layout': loaded_yaml['layout'],
            'elbow': loaded_yaml['elbow'],
            'elements': loaded_yaml['elements'][1:],
        }
        _compile_and_validate(spec_for_val)

        # 2. `.yml` extension
        yml_spec = repo / 'clean.yml'
        yml_spec.write_text(
            'title: Simple YML\nlayout: dag-lr\nelements:\n  - t: box\n    id: a\n    text: Alpha\n',
            encoding='utf-8',
        )
        loaded_yml = VDSL.load_spec_file(yml_spec, root_dir=repo)
        _compile_and_validate(loaded_yml)

        # 3. `.ve` extension
        ve_spec = repo / 'flow.ve'
        ve_spec.write_text('title "VE Flow"\napi[nestjs]: "API"\npg[postgres]\napi -> pg: "SQL"\n', encoding='utf-8')
        loaded_ve = VDSL.load_spec_file(ve_spec, root_dir=repo)
        _compile_and_validate(loaded_ve)

        # 4. `.json` extension
        json_spec = repo / 'ok.json'
        json_spec.write_text(json.dumps(loaded_ve), encoding='utf-8')
        assert VDSL.load_spec_file(json_spec, root_dir=repo)['title'] == 'VE Flow'

        # 5. Unsupported extension rejected
        bad_ext = repo / 'notes.txt'
        bad_ext.write_text('hello', encoding='utf-8')
        with pytest.raises(ValueError, match='Unsupported spec file extension'):
            VDSL.load_spec_file(bad_ext, root_dir=repo)

        # 6. Symlink & root_dir escape blocked
        outside = tmp_path / 'outside.json'
        outside.write_text(json.dumps(loaded_ve), encoding='utf-8')
        link_f = repo / 'link.json'
        link_f.symlink_to(outside)
        with pytest.raises(ValueError, match='symlink'):
            VDSL.load_spec_file(link_f, root_dir=repo)
        with pytest.raises(ValueError, match='escapes'):
            VDSL.load_spec_file(outside, root_dir=repo)

        # 7. YAML alias bomb blocked via ve_yaml.MAX_ALIAS_NODES
        bomb = repo / 'bomb.yaml'
        bomb.write_text(
            'a: &a [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]\n'
            'b: &b [*a, *a, *a, *a, *a, *a, *a, *a, *a, *a]\n'
            'c: &c [*b, *b, *b, *b, *b, *b, *b, *b, *b, *b]\n'
            'd: &d [*c, *c, *c, *c, *c, *c, *c, *c, *c, *c]\n'
            'e: [*d, *d, *d, *d, *d, *d, *d, *d, *d, *d]\n',
            encoding='utf-8',
        )
        with pytest.raises(VDSL.DSLParseError, match='alias'):
            VDSL.load_spec_file(bomb, root_dir=repo)

        # 8. Strict JSON rejects NaN / Infinity constants
        nan_json = repo / 'nan_spec.json'
        nan_json.write_text('{"elements": [{"t": "box", "id": "a", "x": NaN, "y": 0}]}', encoding='utf-8')
        with pytest.raises(VDSL.DSLParseError, match='Non-standard JSON constant'):
            VDSL.load_spec_file(nan_json, root_dir=repo)


# ═══════════════════════════ 4. BATCH UPGRADE ENGINE (`ve_upgrade.py`) ═══════════════════════════

class TestUpgradeEngine:
    def _build_mixed_repo(self, base: pathlib.Path) -> pathlib.Path:
        repo = base / 'mixed_repo'
        (repo / 'diagrams').mkdir(parents=True)
        (repo / 'legacy').mkdir(parents=True)

        # Non-spec files that MUST be ignored cleanly
        (repo / 'package.json').write_text(json.dumps({'name': 'demo', 'version': '1.0.0'}), encoding='utf-8')
        (repo / 've.config.json').write_text(json.dumps({'palette': 'slate'}), encoding='utf-8')
        (repo / 'docker-compose.yml').write_text('services:\n  db:\n    image: postgres:16\n', encoding='utf-8')
        (repo / 'scene.json').write_text(json.dumps({'type': 'excalidraw', 'elements': []}), encoding='utf-8')

        # Group A: clean `.json`, `.yaml`, and `.ve` specs (0 warnings, 0 AI tokens)
        clean_json = {
            'title': 'Clean Microservice',
            'layout': 'dag-auto',
            'elements': [
                {'t': 'node', 'id': 'api', 'preset': 'nestjs', 'text': 'API', 'color': 'l4'},
                {'t': 'node', 'id': 'pg', 'preset': 'postgres', 'text': 'DB', 'color': 'node'},
                {'t': 'arrow', 'from': 'api', 'to': 'pg', 'text': 'SQL', 'color': 'l4'},
            ],
        }
        (repo / 'diagrams' / 'clean_api.json').write_text(json.dumps(clean_json, indent=2), encoding='utf-8')
        (repo / 'diagrams' / 'clean_yaml.yaml').write_text(
            'title: Clean YAML\nlayout: dag-lr\nelements:\n'
            '  - t: node\n    id: web\n    preset: browser\n    text: Browser\n'
            '  - t: node\n    id: cache\n    preset: redis\n    text: Redis\n'
            '  - t: arrow\n    from: web\n    to: cache\n    text: GET\n',
            encoding='utf-8',
        )
        (repo / 'diagrams' / 'clean_dsl.ve').write_text(
            'title "Clean DSL"\nlayout dag-auto\ncli[browser]: "Client"\npg[postgres]: "Orders"\ncli -> pg: "Query"\n',
            encoding='utf-8',
        )

        # Matched rendered assets for clean_api (MUST NOT be flagged as orphans)
        png_bytes = _make_solid_png(120, 80, (237, 240, 244), (17, 26, 43))
        (repo / 'diagrams' / 'clean_api-light.png').write_bytes(png_bytes)
        (repo / 'diagrams' / 'clean_api-dark.png').write_bytes(_make_solid_png(120, 80, (13, 18, 25), (232, 238, 247)))
        (repo / 'diagrams' / 'clean_api.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding='utf-8')

        # Orphan rendered PNGs & SVG lacking any source spec
        (repo / 'legacy' / 'orphan_arch-light.png').write_bytes(png_bytes)
        (repo / 'legacy' / 'orphan_arch-dark.png').write_bytes(png_bytes)
        (repo / 'legacy' / 'orphan_flow.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding='utf-8')

        # Group B: autofixable lint warning (tight box text overflow + overlapping boxes)
        autofix_spec = {
            'title': 'Needs Autofix',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 60, 'h': 36, 'text': 'Very Long Service Gateway Name', 'color': 'l4'},
                {'t': 'box', 'id': 'b', 'x': 40, 'y': 30, 'w': 120, 'h': 50, 'text': 'Overlap Box', 'color': 'node'},
            ],
        }
        (repo / 'diagrams' / 'needs_fix.json').write_text(json.dumps(autofix_spec, indent=2), encoding='utf-8')

        # Group C: manual-to-v5 candidates (matrix + funnel + trace + code + manual_dag)
        raw_matrix = {
            'strategy': 'decision',
            'elements': [
                {'t': 'box', 'id': 'q1', 'x': 90, 'y': 40, 'w': 260, 'h': 120, 'color': 'l4'},
                {'t': 'box', 'id': 'q2', 'x': 370, 'y': 40, 'w': 260, 'h': 120},
                {'t': 'box', 'id': 'q3', 'x': 90, 'y': 180, 'w': 260, 'h': 120},
                {'t': 'box', 'id': 'q4', 'x': 370, 'y': 180, 'w': 260, 'h': 120, 'color': 'muted', 'dashed': True},
                {'t': 'arrow', 'points': [[70, 310], [70, 20]], 'axis': True},
                {'t': 'arrow', 'points': [[70, 310], [650, 310]], 'axis': True},
            ],
        }
        (repo / 'legacy' / 'manual_matrix.json').write_text(json.dumps(raw_matrix, indent=2), encoding='utf-8')

        raw_funnel = {
            'strategy': 'idea',
            'elements': [
                {'t': 'line', 'points': [[10, 0], [510, 0], [460, 70], [60, 70]], 'closed': True, 'fill': 'soft'},
                {'t': 'line', 'points': [[60, 80], [460, 80], [400, 150], [120, 150]], 'closed': True, 'fill': 'soft'},
                {'t': 'line', 'points': [[120, 160], [400, 160], [340, 230], [180, 230]], 'closed': True, 'fill': 'l4'},
            ],
        }
        (repo / 'legacy' / 'manual_funnel.json').write_text(json.dumps(raw_funnel, indent=2), encoding='utf-8')

        # Group D: schema error + broken syntax `.ve` + palette escape attempt
        bad_schema = {'elements': [{'t': 'not_a_real_type', 'x': 0, 'y': 0}]}
        (repo / 'diagrams' / 'broken_schema.json').write_text(json.dumps(bad_schema), encoding='utf-8')
        (repo / 'diagrams' / 'broken_syntax.ve').write_text('api[nestjs]: "unclosed\n', encoding='utf-8')
        escape_spec = {
            'palette': '../../etc/passwd',
            'layout': 'dag-auto',
            'elements': [{'t': 'box', 'id': 'a', 'text': 'Escape'}],
        }
        (repo / 'diagrams' / 'escape_palette.json').write_text(json.dumps(escape_spec), encoding='utf-8')

        return repo

    def test_detect_all_five_v5_upgrade_patterns_and_no_false_positives(self) -> None:
        # 1. raw_code (legacy code box with whole-box note)
        c_code = VUPG.detect_v5_upgrade_candidates({
            'elements': [
                {'t': 'code', 'id': 'c1', 'x': 0, 'y': 0, 'text': 'POST /pay HTTP/1.1\nIdempotency-Key: abc\n{"amt": 10}'},
                {'t': 'note', 'x': 360, 'y': 10, 'text': 'check header', 'to': 'c1'},
            ],
        })
        assert any(c['pattern'] == 'raw_code' for c in c_code)

        # 2. raw_trace (staggered horizontal timing bars with ms text)
        c_trace = VUPG.detect_v5_upgrade_candidates({
            'title': 'Request Waterfall Latency',
            'elements': [
                {'t': 'box', 'id': 's1', 'x': 40, 'y': 20, 'w': 320, 'h': 28, 'text': 'api-gw 240ms'},
                {'t': 'box', 'id': 's2', 'x': 80, 'y': 60, 'w': 90, 'h': 28, 'text': 'auth 18ms'},
                {'t': 'box', 'id': 's3', 'x': 180, 'y': 100, 'w': 140, 'h': 28, 'text': 'postgres span 46ms'},
            ],
        })
        assert any(c['pattern'] == 'raw_trace' for c in c_trace)

        # 3. raw_funnel (narrowing trapezoids)
        c_funnel = VUPG.detect_v5_upgrade_candidates({
            'elements': [
                {'t': 'line', 'points': [[0, 0], [400, 0], [360, 60], [40, 60]], 'closed': True},
                {'t': 'line', 'points': [[40, 70], [360, 70], [310, 130], [90, 130]], 'closed': True},
                {'t': 'line', 'points': [[90, 140], [310, 140], [260, 200], [140, 200]], 'closed': True},
            ],
        })
        assert any(c['pattern'] == 'raw_funnel' for c in c_funnel)

        # 4. raw_matrix (2x2 boxes + axes)
        c_matrix = VUPG.detect_v5_upgrade_candidates({
            'elements': [
                {'t': 'box', 'x': 80, 'y': 40, 'w': 240, 'h': 120},
                {'t': 'box', 'x': 340, 'y': 40, 'w': 240, 'h': 120},
                {'t': 'box', 'x': 80, 'y': 180, 'w': 240, 'h': 120},
                {'t': 'box', 'x': 340, 'y': 180, 'w': 240, 'h': 120},
                {'t': 'arrow', 'points': [[60, 310], [60, 20]], 'axis': True},
                {'t': 'arrow', 'points': [[60, 310], [600, 310]], 'axis': True},
            ],
        })
        assert any(c['pattern'] == 'raw_matrix' for c in c_matrix)

        # 5. manual_dag (4+ manual boxes + 3+ bound arrows)
        c_dag = VUPG.detect_v5_upgrade_candidates({
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 140, 'h': 60, 'text': 'Client'},
                {'t': 'box', 'id': 'b', 'x': 220, 'y': 0, 'w': 140, 'h': 60, 'text': 'Nginx API'},
                {'t': 'box', 'id': 'c', 'x': 440, 'y': 0, 'w': 140, 'h': 60, 'text': 'Redis Cache'},
                {'t': 'box', 'id': 'd', 'x': 440, 'y': 120, 'w': 140, 'h': 60, 'text': 'Postgres DB'},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'HTTP'},
                {'t': 'arrow', 'from': 'b', 'to': 'c', 'text': 'GET'},
                {'t': 'arrow', 'from': 'b', 'to': 'd', 'text': 'SQL'},
            ],
        })
        assert any(c['pattern'] == 'manual_dag' for c in c_dag)
        assert 'preset' in c_dag[0]['reason']

        # Modern v5 DAG spec must NOT produce Group C candidates
        modern_v5 = {
            'layout': 'dag-auto',
            'elements': [
                {'t': 'node', 'id': 'a', 'preset': 'browser'},
                {'t': 'node', 'id': 'b', 'preset': 'nestjs'},
                {'t': 'node', 'id': 'c', 'preset': 'postgres'},
                {'t': 'node', 'id': 'd', 'preset': 'redis'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
                {'t': 'arrow', 'from': 'b', 'to': 'c'},
                {'t': 'arrow', 'from': 'b', 'to': 'd'},
            ],
        }
        assert VUPG.detect_v5_upgrade_candidates(modern_v5) == []

    def test_assess_upgrade_dir_classification_reports_and_csp_html(self, tmp_path: pathlib.Path) -> None:
        repo = self._build_mixed_repo(tmp_path)
        report_dir = tmp_path / 'out_report'

        report = VUPG.assess_upgrade_dir(
            repo,
            out_report_dir=report_dir,
            preview_render=False,
            apply_autofix=False,
            use_daemon=True,
        )

        s = report['summary']
        assert s['total_specs'] == 9
        assert s['group_a_count'] == 3
        assert s['group_b_count'] == 1
        assert s['group_c_count'] == 2
        assert s['group_d_count'] == 3
        assert s['orphan_assets_count'] == 3
        assert s['orphan_stems_count'] == 2
        assert s['autofix_applied_count'] == 0

        # Verify Group A has 0 tokens; Group C/D/orphans have positive estimates
        toks = report['estimates']['tokens']
        assert toks['group_a']['total'] == 0
        assert toks['group_c']['total'] > 0
        assert toks['group_d']['total'] > 0
        assert toks['orphans']['total'] > 0
        assert report['estimates']['estimated_render_seconds'] > 0

        # Verify cold-browser estimate is slower than warm daemon estimate
        cold_est = VUPG.estimate_upgrade_costs(report['items'], s['orphan_stems_count'], use_daemon=False)
        assert cold_est['estimated_render_seconds'] > report['estimates']['estimated_render_seconds']

        # Verify atomic report files written
        json_p = report_dir / 'upgrade-report.json'
        md_p = report_dir / 'upgrade-report.md'
        html_p = report_dir / 'upgrade-report.html'
        assert json_p.is_file()
        assert md_p.is_file()
        assert html_p.is_file()

        # Verify JSON parses cleanly
        loaded_json = json.loads(json_p.read_text(encoding='utf-8'))
        assert loaded_json['summary']['total_specs'] == 9

        # Verify Markdown report quality & zero middle dots
        md_text = md_p.read_text(encoding='utf-8')
        assert '# Diagram Upgrade Assessment Report' in md_text
        assert 'Group A - Clean Re-Render' in md_text
        assert 'Group B - Autofixable Warnings' in md_text
        assert 'Group C - v5 Upgrade Candidates' in md_text
        assert 'Group D - Schema / Compile Errors' in md_text
        assert 'orphan_arch-light.png' in md_text
        assert '\u00b7' not in md_text

        # Verify CSP-hardened no-script HTML report & XSS escaping
        html_text = html_p.read_text(encoding='utf-8')
        assert SVGSAN.HTML_CSP_META_NOSCRIPT in html_text
        assert '<script' not in html_text.lower()
        assert '\u00b7' not in html_text
        assert 'var(--paper)' in html_text or 'var(--bg)' in html_text

        # Test XSS escaping in HTML report directly
        xss_report = dict(report)
        xss_report['repo_dir'] = '/tmp/<script>alert(1)</script>'
        xss_html = VUPG.build_upgrade_report_html(xss_report)
        assert '<script>alert(1)</script>' not in xss_html
        assert '&lt;script&gt;alert(1)&lt;/script&gt;' in xss_html

    def test_apply_autofix_repairs_group_b_spec_atomically(self, tmp_path: pathlib.Path) -> None:
        repo = tmp_path / 'fix_repo'
        repo.mkdir()
        broken_geom = {
            'title': 'Tight Overlap',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 60, 'h': 36, 'text': 'Very Long Service Gateway Name', 'color': 'l4'},
                {'t': 'box', 'id': 'b', 'x': 40, 'y': 30, 'w': 120, 'h': 50, 'text': 'Overlap Box', 'color': 'node'},
            ],
        }
        spec_p = repo / 'tight.json'
        orig_text = json.dumps(broken_geom, indent=2)
        spec_p.write_text(orig_text, encoding='utf-8')

        rep1 = VUPG.assess_upgrade_dir(repo, apply_autofix=True)
        assert rep1['summary']['group_b_count'] == 1
        assert rep1['summary']['autofix_applied_count'] == 1
        updated_text = spec_p.read_text(encoding='utf-8')
        assert updated_text != orig_text
        updated_spec = json.loads(updated_text)
        assert VS.validate_spec(updated_spec, VCORE)[0] == []

        # Second pass should now have fewer warnings (or move to Group A if all cleared)
        rep2 = VUPG.assess_upgrade_dir(repo, apply_autofix=False)
        assert rep2['items'][0]['autofix']['warnings_before'] < rep1['items'][0]['autofix']['warnings_before']

    def test_apply_autofix_supports_ve_and_yaml_formats(self, tmp_path: pathlib.Path) -> None:
        repo = tmp_path / 'multi_fix'
        repo.mkdir()
        (repo / 'tight.ve').write_text(
            'title "VE Fix"\n'
            'a[x=20, y=20, w=60, h=36, color=l4]: "Very Long Service Gateway Name"\n'
            'b[x=40, y=30, w=120, h=50, color=node]: "Overlap Box"\n',
            encoding='utf-8',
        )
        (repo / 'tight.yaml').write_text(
            'title: YAML Fix\n'
            'elements:\n'
            '  - t: box\n    id: a\n    x: 20\n    y: 20\n    w: 60\n    h: 36\n'
            '    text: Very Long Service Gateway Name\n    color: l4\n'
            '  - t: box\n    id: b\n    x: 40\n    y: 30\n    w: 120\n    h: 50\n'
            '    text: Overlap Box\n    color: node\n',
            encoding='utf-8',
        )
        rep = VUPG.assess_upgrade_dir(repo, apply_autofix=True)
        assert rep['summary']['group_b_count'] == 2
        assert rep['summary']['autofix_applied_count'] == 2
        # Both rewritten files reload cleanly via load_spec_file and pass schema validation
        for fname in ('tight.ve', 'tight.yaml'):
            reloaded = VDSL.load_spec_file(repo / fname, root_dir=repo)
            assert VS.validate_spec(reloaded, VCORE)[0] == []

    def test_upgrade_yaml_empty_containers_non_dict_fixtures_and_partial_autofix_tokens(self, tmp_path: pathlib.Path) -> None:
        # 1. `_dump_yaml` preserves empty dicts & lists inside arrays without quoting them
        import ve_yaml as VY
        sample = {'title': 'Empty Check', 'items': [{}, [], {'k': 'v'}]}
        dumped = VUPG._dump_yaml(sample)
        assert '- {}' in dumped
        assert '- []' in dumped
        reparsed = VDSL._to_plain_python(VY.parse_yaml(dumped))
        assert reparsed == sample

        # 2. Valid non-dict JSON/YAML fixtures (arrays, scalars) are ignored, NOT group_d
        repo = tmp_path / 'fixture_repo'
        repo.mkdir()
        (repo / 'array_fixture.json').write_text('[1, 2, 3]\n', encoding='utf-8')
        (repo / 'list_fixture.yaml').write_text('- alpha\n- beta\n', encoding='utf-8')
        (repo / 'clean.ve').write_text('a[nestjs]: "API"\n', encoding='utf-8')
        rep = VUPG.assess_upgrade_dir(repo)
        assert rep['summary']['total_specs'] == 1
        assert rep['summary']['group_a_count'] == 1
        assert rep['summary']['group_d_count'] == 0

        # 3. Partially-fixed Group B spec (warnings_after > 0) must estimate > 0 remaining tokens
        part_repo = tmp_path / 'partial_fix_repo'
        part_repo.mkdir()
        # Spec with an autofixable overlap AND an un-autofixable strategy warning (missing arrow label)
        partial_spec = {
            'strategy': 'idea',
            'elements': [
                {'t': 'box', 'id': 'a', 'x': 20, 'y': 20, 'w': 60, 'h': 36, 'text': 'Very Long Service Gateway Name', 'color': 'l4'},
                {'t': 'box', 'id': 'b', 'x': 40, 'y': 30, 'w': 120, 'h': 50, 'text': 'Overlap Box', 'color': 'node'},
                {'t': 'arrow', 'from': 'a', 'to': 'b'},
            ],
        }
        (part_repo / 'partial.json').write_text(json.dumps(partial_spec, indent=2), encoding='utf-8')
        rep_part = VUPG.assess_upgrade_dir(part_repo)
        assert rep_part['summary']['group_b_count'] == 1
        item = rep_part['groups']['group_b'][0]
        assert item['autofix']['changed'] is True
        assert item['autofix']['warnings_after'] > 0
        assert item['autofix']['resolved_all'] is False
        assert item['estimated_tokens']['total'] > 0
        assert rep_part['estimates']['tokens']['group_b']['total'] > 0

    def test_symlink_blocking_in_upgrade_dir(self, tmp_path: pathlib.Path) -> None:
        outside = tmp_path / 'outside'
        outside.mkdir()
        outside_spec = outside / 'secret.json'
        outside_spec.write_text(json.dumps({'layout': 'dag-auto', 'elements': [{'t': 'box', 'id': 's', 'text': 'Secret'}]}), encoding='utf-8')

        repo = tmp_path / 'repo'
        repo.mkdir()
        (repo / 'good.ve').write_text('a[nestjs]: "API"\n', encoding='utf-8')
        (repo / 'link_file.json').symlink_to(outside_spec)
        (repo / 'link_dir').symlink_to(outside)

        rep = VUPG.assess_upgrade_dir(repo)
        assert rep['summary']['total_specs'] == 1
        assert rep['summary']['symlinks_skipped'] == 2
        assert 'link_file.json' in rep['skipped_symlinks']
        assert 'link_dir' in rep['skipped_symlinks']

        # Symlinked repo_dir itself must fail closed
        repo_link = tmp_path / 'repo_link'
        repo_link.symlink_to(repo)
        with pytest.raises(VUPG.UpgradeError, match='symlink'):
            VUPG.assess_upgrade_dir(repo_link)

        # Symlinked out_report_dir must fail closed
        out_link = tmp_path / 'out_link'
        out_link.symlink_to(outside)
        with pytest.raises(VUPG.UpgradeError, match='symlink'):
            VUPG.assess_upgrade_dir(repo, out_report_dir=out_link)

        # Symlinked report file inside out_report_dir must fail closed
        out_real = tmp_path / 'out_real'
        out_real.mkdir()
        (out_real / 'upgrade-report.html').symlink_to(outside / 'hijack.html')
        with pytest.raises(ValueError, match='symlink'):
            VUPG.assess_upgrade_dir(repo, out_report_dir=out_real)

        # Blocked system dir (resolved form so OS root alias doesn't trigger symlink first) & $HOME must fail closed
        for blocked_dir in (pathlib.Path('/etc').resolve(), pathlib.Path.home()):
            if blocked_dir.is_dir():
                with pytest.raises(VUPG.UpgradeError, match='blocked'):
                    VUPG.assess_upgrade_dir(blocked_dir)

    def test_preview_render_runs_real_visual_qa_and_visual_diff_dirs(self, tmp_path: pathlib.Path) -> None:
        repo = tmp_path / 'vis_repo'
        repo.mkdir()
        (repo / 'arch.ve').write_text('api[nestjs]: "API"\npg[postgres]\napi -> pg: "SQL"\n', encoding='utf-8')
        # Baseline PNGs in repo to trigger `ve_visual_qa.visual_diff_dirs`
        base_light = _make_solid_png(160, 100, (237, 240, 244), (17, 26, 43))
        base_dark = _make_solid_png(160, 100, (13, 18, 25), (232, 238, 247))
        (repo / 'arch-light.png').write_bytes(base_light)
        (repo / 'arch-dark.png').write_bytes(base_dark)

        report_dir = tmp_path / 'vis_report'

        def _fake_render_spec(spec_dict, out_dir, *, name='figure', **_kw):
            out_p = pathlib.Path(out_dir)
            out_p.mkdir(parents=True, exist_ok=True)
            lp = out_p / f'{name}-light.png'
            dp = out_p / f'{name}-dark.png'
            sp = out_p / f'{name}.svg'
            lp.write_bytes(base_light)
            dp.write_bytes(base_dark)
            sp.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding='utf-8')
            return {
                'ok': True,
                'name': name,
                'outputs': {'lightPng': str(lp), 'darkPng': str(dp), 'svg': str(sp)},
                'errors': [],
                'warnings': [],
            }

        import ve_render as _vr
        with mock.patch.object(_vr, 'render_spec', side_effect=_fake_render_spec):
            rep = VUPG.assess_upgrade_dir(
                repo,
                out_report_dir=report_dir,
                preview_render=True,
                use_daemon=False,
                max_preview=5,
            )

        assert rep['preview']['enabled'] is True
        assert rep['preview']['rendered_count'] == 1
        assert len(rep['preview']['visual_qa']) == 1
        assert rep['preview']['visual_qa'][0]['ok'] is True
        assert isinstance(rep['preview']['visual_diff'], dict)
        assert rep['preview']['visual_diff']['ok'] is True
        assert rep['preview']['visual_diff']['total_compared'] == 2
        assert rep['preview']['visual_diff']['changed_count'] == 0

        # Report HTML & MD include preview QA section cleanly
        html_out = (report_dir / 'upgrade-report.html').read_text(encoding='utf-8')
        assert 'Preview Visual QA' in html_out
        assert SVGSAN.HTML_CSP_META_NOSCRIPT in html_out
        md_out = (report_dir / 'upgrade-report.md').read_text(encoding='utf-8')
        assert '## Preview Render & Visual QA' in md_out
