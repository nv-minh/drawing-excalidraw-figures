"""Golden render & Chromium E2E suite (`pytest.mark.slow`).

Runs the real `scripts/ve.py` (real Playwright Chromium + Excalidraw bundle) across:
  1. All 45 `examples/*.json` in a single warm dual-page batch — verifying exit 0,
     `✓ <stem>:` lines, `T.audit(svg) == []`, no raw lit hexes, `.excalidraw` v2
     schema + reciprocal `groupIds`/`boundElements`/`containerId`/`startBinding`/`endBinding`
     integrity, deterministic seeds across repeated builds, and valid light/dark PNGs.
  2. Phase P2 export & DX flags: `--scale 2` (exact 2x dimensions), `--standalone-svg`
     (scoped `svg[data-ve-fig]` without `:root{`), `--transparent` (RGBA PNG with
     alpha == 0 corner pixel), `--palette ocean` (remapped `.excalidraw` + scoped
     palette CSS + clean `T.audit`), `--svg-only`, and `--json`.
  3. Phase P4b Smart Importers (`--from mermaid`, `--from compose`, `--from sql`)
     end-to-end in Chromium.
  4. Phase P4a Auto-DAG + Extended Primitives showcase (`layout: "dag-lr"`, `c4`,
     `k8s`, `cloudzone`, `uml`, `state`, `gantt`, `mindmap`, `donut`, `brace`,
     `sticky`, `bubble`) end-to-end in Chromium.

Run:  python3 -m pytest tests/test_render_golden.py -v
Skip: python3 -m pytest -m "not slow"
"""
from __future__ import annotations

import json
import pathlib
import re
import struct
import subprocess
import sys
import zlib

import pytest

import theme as T
import ve
import ve_lint

ROOT = pathlib.Path(__file__).resolve().parents[1]
VE_PY = ROOT / 'scripts' / 've.py'
EXAMPLES = sorted((ROOT / 'examples').glob('*.json'))

pytestmark = [pytest.mark.slow]


# ───────────────────────── PNG & Excalidraw v2 helpers ─────────────────────────
def _png_info(path: pathlib.Path) -> tuple[int, int, int, int, tuple[int, int, int, int] | None]:
    """Parse PNG header and corner pixel `(0, 0)` using Python stdlib only.

    Returns `(width, height, bit_depth, color_type, corner_rgba_or_None)`.
    """
    data = path.read_bytes()
    assert data[:8] == b'\x89PNG\r\n\x1a\n', f'{path.name}: invalid PNG signature'
    pos = 8
    width = height = bit_depth = color_type = 0
    idat_chunks: list[bytes] = []
    while pos + 8 <= len(data):
        length, ctype = struct.unpack('>I4s', data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b'IHDR':
            width, height, bit_depth, color_type = struct.unpack('>IIBB', chunk[:10])
        elif ctype == b'IDAT':
            idat_chunks.append(chunk)
        elif ctype == b'IEND':
            break
    corner_rgba = None
    if color_type == 6 and bit_depth == 8 and idat_chunks:
        raw = zlib.decompress(b''.join(idat_chunks))
        # Pixel (0, 0) sits right after row 0's filter byte; all 5 PNG filters yield Raw(0) at (0, 0).
        corner_rgba = (raw[1], raw[2], raw[3], raw[4])
    return width, height, bit_depth, color_type, corner_rgba


def _verify_excalidraw_v2(canh: dict, label: str) -> list[str]:
    """Validate `.excalidraw` v2 schema, `groupIds`, and reciprocal bindings."""
    issues: list[str] = []
    if canh.get('type') != 'excalidraw':
        issues.append(f'{label}: type={canh.get("type")!r} != "excalidraw"')
    if canh.get('version') != 2:
        issues.append(f'{label}: version={canh.get("version")!r} != 2')
    els = canh.get('elements')
    if not isinstance(els, list) or not els:
        issues.append(f'{label}: empty or non-list elements')
        return issues

    by_id: dict[str, dict] = {}
    for e in els:
        eid = e.get('id')
        if not eid:
            issues.append(f'{label}: element missing id')
            continue
        if eid in by_id:
            issues.append(f'{label}: duplicate element id {eid!r}')
        by_id[eid] = e

    for e in els:
        eid = e.get('id', '?')
        gids = e.get('groupIds')
        if not isinstance(gids, list) or any(not isinstance(g, str) or not g for g in gids):
            issues.append(f'{label}: invalid groupIds on {eid!r}: {gids!r}')
        elif len(set(gids)) != len(gids):
            issues.append(f'{label}: duplicate groupIds on {eid!r}: {gids!r}')

        cid = e.get('containerId')
        if cid is not None:
            host = by_id.get(cid)
            if host is None:
                issues.append(f'{label}: {eid!r} has dangling containerId {cid!r}')
            else:
                be_ids = {b.get('id') for b in (host.get('boundElements') or []) if isinstance(b, dict)}
                if eid not in be_ids:
                    issues.append(f'{label}: {eid!r} containerId={cid!r} not reciprocal in host.boundElements')

        for b in (e.get('boundElements') or []):
            bid = b.get('id')
            btype = b.get('type')
            target = by_id.get(bid)
            if target is None:
                issues.append(f'{label}: {eid!r} boundElements references missing id {bid!r}')
                continue
            if btype == 'text':
                if target.get('containerId') != eid:
                    issues.append(f'{label}: {eid!r} bound text {bid!r} has containerId={target.get("containerId")!r}')
            elif btype == 'arrow':
                sb = (target.get('startBinding') or {}).get('elementId')
                eb = (target.get('endBinding') or {}).get('elementId')
                if sb != eid and eb != eid:
                    issues.append(f'{label}: {eid!r} bound arrow {bid!r} does not bind back (sb={sb!r}, eb={eb!r})')

        for bkey in ('startBinding', 'endBinding'):
            binding = e.get(bkey)
            if isinstance(binding, dict) and binding.get('elementId'):
                tid = binding['elementId']
                target = by_id.get(tid)
                if target is None:
                    issues.append(f'{label}: arrow {eid!r} {bkey} references missing id {tid!r}')
                else:
                    be_ids = {b.get('id') for b in (target.get('boundElements') or []) if isinstance(b, dict)}
                    if eid not in be_ids:
                        issues.append(f'{label}: arrow {eid!r} {bkey}->{tid!r} missing from target.boundElements')
    return issues


def _run_ve(args: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(VE_PY), *args],
        capture_output=True, text=True, timeout=timeout,
    )


def _strip_svg_style(svg: str) -> str:
    return re.sub(r'<style\b[^>]*>.*?</style>', '', svg, flags=re.S)


# ═══════════════════════ 1. All 58 Golden Examples Batch ═══════════════════════
def test_examples_render_clean(tmp_path):
    assert len(EXAMPLES) == 58, f'Expected 58 example templates, found {len(EXAMPLES)}'
    out_dir = tmp_path / 'batch'
    r = _run_ve([*[str(f) for f in EXAMPLES], '--out', str(out_dir)], timeout=900)
    assert r.returncode == 0, f've.py exited {r.returncode}:\n{r.stdout}\n{r.stderr}'

    logo_examples = {
        '01-request-flow', '06-before-after', '11-sequence', '17a-progressive-1',
        '17b-progressive-2', '20-icon', '21-sequence-frames', '25-system-two-flows',
        '31-cloud-vpc-zones', '32-event-mesh-pipeline', '33-sequence-activations',
        '34-clean-slide-blueprint',
    }

    issues: list[str] = []
    for f in EXAMPLES:
        stem = f.stem
        assert f'✓ {stem}:' in r.stdout, f'{stem}: missing ✓ line in stdout:\n{r.stdout}'

        # 1. Tokenized SVG checks
        svg_path = out_dir / f'{stem}.svg'
        assert svg_path.is_file(), f'{stem}: missing .svg'
        svg = svg_path.read_text(encoding='utf-8')
        leaked = T.audit(svg)
        if leaked:
            issues.append(f'{stem}: non-token colors {leaked}')
        if 'var(--' not in svg:
            issues.append(f'{stem}: SVG contains no var(--) tokens')
        for hx in ('#24272D', '#F4EFE4'):
            if hx.lower() in svg.lower():
                issues.append(f'{stem}: raw lit hex {hx} leaked in SVG')

        # 2. Excalidraw v2 JSON & reciprocal binding integrity
        exca_path = out_dir / f'{stem}.excalidraw'
        assert exca_path.is_file(), f'{stem}: missing .excalidraw'
        scene = json.loads(exca_path.read_text(encoding='utf-8'))
        issues.extend(_verify_excalidraw_v2(scene, stem))

        # 3. Embedded brand SVG logos in technical templates
        if stem in logo_examples:
            files = scene.get('files') or {}
            if not files:
                issues.append(f'{stem}: missing SVG logo files in .excalidraw')
            elif not all(
                v.get('mimeType') == 'image/svg+xml'
                and str(v.get('dataURL', '')).startswith('data:image/svg+xml;base64,')
                for v in files.values()
            ):
                issues.append(f'{stem}: invalid base64 image/svg+xml logo entry in files')
            if '<image' not in svg:
                issues.append(f'{stem}: SVG missing <image tag for brand logo')

        # 4. Valid light & dark PNG dimensions
        for theme_suf in ('light', 'dark'):
            png_path = out_dir / f'{stem}-{theme_suf}.png'
            assert png_path.is_file(), f'{stem}: missing -{theme_suf}.png'
            pw, ph, _bd, _ct, _rgba = _png_info(png_path)
            if pw <= 0 or ph <= 0:
                issues.append(f'{stem}-{theme_suf}.png: invalid dimensions {pw}x{ph}')

        # 5. The size a dry run estimates is the size the browser measures
        real_w, real_h = map(int, re.search(rf'✓ {re.escape(stem)}: .*? (\d+)×(\d+) ', r.stdout).groups())
        built = ve.build_spec(f)
        est_w, est_h, *_ = ve_lint.uoc_kich_thuoc(ve_lint._synth_conv(built['skeleton'], built['raw']))
        if abs(est_w - real_w) > 0.04 * real_w or abs(est_h - real_h) > 3:
            issues.append(f'{stem}: a dry run estimates {est_w:.0f}×{est_h:.0f}, the figure is {real_w}×{real_h}')

    assert not issues, '\n'.join(issues)

    # 5. Deterministic seeds & geometry across repeated builds (Excalidraw assigns fresh nanoids
    #    only to auto-synthesized container label texts, while every seed & explicit/hitbox id is deterministic)
    out_repeat = tmp_path / 'repeat'
    sample = ROOT / 'examples' / '31-cloud-vpc-zones.json'
    r2 = _run_ve([str(sample), '--out', str(out_repeat), '--svg-only'])
    assert r2.returncode == 0, f'repeat build failed:\n{r2.stdout}\n{r2.stderr}'
    s1 = json.loads((out_dir / '31-cloud-vpc-zones.excalidraw').read_text(encoding='utf-8'))
    s2 = json.loads((out_repeat / '31-cloud-vpc-zones.excalidraw').read_text(encoding='utf-8'))
    sig1 = [(e.get('type'), e.get('seed'), e.get('containerId') or e['id']) for e in s1['elements']]
    sig2 = [(e.get('type'), e.get('seed'), e.get('containerId') or e['id']) for e in s2['elements']]
    assert sig1 == sig2, 'Element seeds or deterministic IDs differed across repeated builds!'


# ═══════════════════════ 2. P2 Exports & CLI DX E2E ═══════════════════════
def test_p2_exports_scale_standalone_transparent_palette_svgonly_json(tmp_path):
    spec = {
        'elements': [
            {'t': 'node', 'preset': 'nginx', 'id': 'gw', 'x': 40, 'y': 60, 'color': 'l4', 'fill': 'l4'},
            {'t': 'node', 'preset': 'postgres', 'id': 'db', 'x': 260, 'y': 50, 'text': 'orders'},
            {'t': 'arrow', 'from': 'gw', 'to': 'db', 'text': 'SQL', 'color': 'l4'},
        ],
    }
    spec_path = tmp_path / 'sample.json'
    spec_path.write_text(json.dumps(spec), encoding='utf-8')

    # --scale 1 vs --scale 2
    d1, d2 = tmp_path / 's1', tmp_path / 's2'
    r1 = _run_ve([str(spec_path), '--out', str(d1), '--scale', '1'])
    r2 = _run_ve([str(spec_path), '--out', str(d2), '--scale', '2'])
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert r2.returncode == 0, r2.stdout + r2.stderr
    for suf in ('light', 'dark'):
        w1, h1, *_ = _png_info(d1 / f'sample-{suf}.png')
        w2, h2, *_ = _png_info(d2 / f'sample-{suf}.png')
        assert w2 == w1 * 2 and h2 == h1 * 2, f'{suf}: expected 2x ({w1*2}x{h1*2}), got {w2}x{h2}'

    # --standalone-svg + --transparent + --palette ocean
    d_combo = tmp_path / 'combo'
    rc = _run_ve([
        str(spec_path), '--out', str(d_combo),
        '--standalone-svg', '--transparent', '--palette', 'ocean',
    ])
    assert rc.returncode == 0, rc.stdout + rc.stderr

    # Standalone SVG scopes tokens to svg[data-ve-fig], embeds ocean palette CSS, never leaks :root{
    svg_sa = (d_combo / 'sample.svg').read_text(encoding='utf-8')
    assert 'data-ve-fig="1"' in svg_sa
    assert '<style>svg[data-ve-fig]{' in svg_sa
    assert ':root{' not in svg_sa
    assert '--l4:#006D9C' in svg_sa
    assert '--paper:#F2F8FA' in svg_sa
    assert T.audit(_strip_svg_style(svg_sa)) == []

    # Transparent PNG is RGBA (color_type == 6) with alpha == 0 corner pixel
    for suf in ('light', 'dark'):
        pw, ph, bd, ct, corner = _png_info(d_combo / f'sample-{suf}.png')
        assert pw > 0 and ph > 0 and bd == 8 and ct == 6, f'{suf}: expected 8-bit RGBA PNG, got ct={ct}'
        assert corner is not None and corner[3] == 0, f'{suf}: corner pixel not transparent: {corner}'

    # Ocean palette remaps .excalidraw hexes & viewBackgroundColor
    scene = json.loads((d_combo / 'sample.excalidraw').read_text(encoding='utf-8'))
    assert _verify_excalidraw_v2(scene, 'combo') == []
    assert scene['appState']['viewBackgroundColor'].upper() == '#F2F8FA'
    exca_colors = {
        str(e.get(k, '')).upper()
        for e in scene['elements']
        for k in ('strokeColor', 'backgroundColor')
    }
    assert '#006D9C' in exca_colors, f'Expected ocean l4 stroke #006D9C in {exca_colors}'
    assert '#CBEAF7' in exca_colors, f'Expected ocean fill-l4 #CBEAF7 in {exca_colors}'

    # Standard --palette ocean (non-standalone) + --svg-only + --json
    d_json = tmp_path / 'svgonly_json'
    rj = _run_ve([
        str(spec_path), '--out', str(d_json),
        '--palette', 'ocean', '--svg-only', '--json',
    ])
    assert rj.returncode == 0, rj.stdout + rj.stderr
    records = json.loads(rj.stdout)
    assert isinstance(records, list) and len(records) == 1
    rec = records[0]
    assert rec['ok'] is True and rec['errors'] == [] and rec['palette'] == 'ocean'
    assert rec['elements'] > 0 and rec['width'] > 0 and rec['height'] > 0
    assert (d_json / 'sample.svg').is_file() and (d_json / 'sample.excalidraw').is_file()
    assert not (d_json / 'sample-light.png').exists()
    assert not (d_json / 'sample-dark.png').exists()
    assert 'lightPng' not in rec['outputs'] and 'darkPng' not in rec['outputs']
    assert T.audit((d_json / 'sample.svg').read_text(encoding='utf-8')) == []


# ═══════════════════════ 3. P4b Importers E2E in Chromium ═══════════════════════
def test_p4_importers_render_clean_in_chromium(tmp_path):
    mmd_file = tmp_path / 'arch.mmd'
    mmd_file.write_text(
        'flowchart LR\n'
        '  U([Browser]) --> GW[Nginx Gateway]\n'
        '  subgraph core [Backend]\n'
        '    GW -->|REST| API[FastAPI]\n'
        '    API --> RD[(Redis Cache)]\n'
        '    API --> PG[(Postgres DB)]\n'
        '  end\n',
        encoding='utf-8',
    )

    compose_file = tmp_path / 'docker-compose.yml'
    compose_file.write_text(
        'services:\n'
        '  edge:\n'
        '    image: nginx:1.27\n'
        '    ports:\n'
        '      - "80:80"\n'
        '    depends_on:\n'
        '      - api\n'
        '    networks:\n'
        '      - public\n'
        '  api:\n'
        '    image: node:22-alpine\n'
        '    ports:\n'
        '      - "3000:3000"\n'
        '    depends_on:\n'
        '      - cache\n'
        '      - db\n'
        '    networks:\n'
        '      - public\n'
        '      - internal\n'
        '  cache:\n'
        '    image: redis:7-alpine\n'
        '    networks:\n'
        '      - internal\n'
        '  db:\n'
        '    image: postgres:16\n'
        '    networks:\n'
        '      - internal\n'
        'networks:\n'
        '  public:\n'
        '  internal:\n',
        encoding='utf-8',
    )

    sql_file = tmp_path / 'schema.sql'
    sql_file.write_text(
        'CREATE TABLE customers (\n'
        '  id UUID PRIMARY KEY,\n'
        '  email VARCHAR(255) UNIQUE NOT NULL\n'
        ');\n'
        'CREATE TABLE orders (\n'
        '  id UUID PRIMARY KEY,\n'
        '  customer_id UUID NOT NULL REFERENCES customers(id),\n'
        '  total_cents INT NOT NULL\n'
        ');\n'
        'CREATE TABLE order_items (\n'
        '  id UUID PRIMARY KEY,\n'
        '  order_id UUID NOT NULL REFERENCES orders(id),\n'
        '  sku VARCHAR(64) NOT NULL\n'
        ');\n',
        encoding='utf-8',
    )

    for fmt, src_file in (('mermaid', mmd_file), ('compose', compose_file), ('sql', sql_file)):
        out_dir = tmp_path / f'out_{fmt}'
        res = _run_ve([str(src_file), '--from', fmt, '--out', str(out_dir)])
        assert res.returncode == 0, f'--from {fmt} failed:\n{res.stdout}\n{res.stderr}'
        stem = src_file.stem
        svg = (out_dir / f'{stem}.svg').read_text(encoding='utf-8')
        assert T.audit(svg) == [], f'--from {fmt} leaked colors: {T.audit(svg)}'
        scene = json.loads((out_dir / f'{stem}.excalidraw').read_text(encoding='utf-8'))
        assert _verify_excalidraw_v2(scene, f'from-{fmt}') == []
        for suf in ('light', 'dark'):
            pw, ph, *_ = _png_info(out_dir / f'{stem}-{suf}.png')
            assert pw > 0 and ph > 0


# ═══════════════════════ 4. P4a Primitives & Auto-DAG E2E ═══════════════════════
def test_p4a_showcase_renders_clean_in_chromium(tmp_path):
    """Render all P4a features (Auto-DAG + c4, k8s, cloudzone, uml, state, gantt, mindmap, donut, brace, sticky, bubble)."""
    spec = {
        'layout': {'mode': 'dag-lr', 'rankGap': 108, 'nodeGap': 44, 'pad': 32},
        'target': 'wide',
        'elbow': True,
        'elements': [
            # Band 1 (Auto-DAG dag-lr, zero x/y on nodes): C4 + CloudZone + K8s + Brace + Bubble + Sticky
            {'t': 'cloudzone', 'id': 'aws', 'zone': 'aws-vpc', 'title': 'AWS Production VPC',
             'contains': ['ing', 'dep', 'pvc']},
            {'t': 'c4', 'id': 'usr', 'kind': 'person', 'title': 'Customer', 'desc': 'Web & Mobile'},
            {'t': 'c4', 'id': 'api', 'kind': 'container', 'title': 'Order API', 'tech': 'Go / gRPC', 'badge': 'v2'},
            {'t': 'k8s', 'id': 'ing', 'kind': 'ingress', 'title': 'api.shop.io'},
            {'t': 'k8s', 'id': 'dep', 'kind': 'deployment', 'title': 'checkout', 'replicas': 3},
            {'t': 'k8s', 'id': 'pvc', 'kind': 'pvc', 'title': 'orders-vol'},
            {'t': 'arrow', 'from': 'usr', 'to': 'api', 'text': 'HTTPS'},
            {'t': 'arrow', 'from': 'api', 'to': 'ing', 'text': 'gRPC'},
            {'t': 'arrow', 'from': 'ing', 'to': 'dep'},
            {'t': 'arrow', 'from': 'dep', 'to': 'pvc'},
            {'t': 'brace', 'id': 'br1', 'side': 'bottom', 'targets': ['ing', 'dep', 'pvc'], 'text': 'K8s Workload'},
            {'t': 'bubble', 'id': 'bub1', 'x': 40, 'y': 230, 'w': 185, 'to': 'usr', 'text': 'Auto-laid-out DAG!'},
            {'t': 'sticky', 'id': 'stk1', 'x': 270, 'y': 230, 'w': 200, 'title': 'SLO Note',
             'text': 'p99 < 80ms across 3 AZs', 'author': 'SRE'},

            # Band 2 (pinned): UML Class + Composite State
            {'t': 'uml', 'id': 'u_ord', 'kind': 'class', 'x': 32, 'y': 390, 'title': 'Order',
             'attributes': ['+ id: UUID', '- total: Decimal'],
             'methods': ['+ submit(): Receipt', '+ cancel(): void']},
            {'t': 'state', 'id': 'st_init', 'kind': 'initial', 'x': 350, 'y': 470},
            {'t': 'state', 'id': 'st_box', 'kind': 'composite', 'title': 'Order Lifecycle',
             'contains': ['st_pend', 'st_paid']},
            {'t': 'state', 'id': 'st_pend', 'kind': 'state', 'x': 420, 'y': 445,
             'title': 'Pending', 'entry': 'reserve()'},
            {'t': 'state', 'id': 'st_paid', 'kind': 'state', 'x': 685, 'y': 445,
             'title': 'Paid', 'actions': ['exit / emit()']},
            {'t': 'state', 'id': 'st_end', 'kind': 'final', 'x': 910, 'y': 470},
            {'t': 'arrow', 'from': 'st_init', 'to': 'st_pend'},
            {'t': 'arrow', 'from': 'st_pend', 'to': 'st_paid', 'text': 'charge'},
            {'t': 'arrow', 'from': 'st_paid', 'to': 'st_end'},

            # Band 3 (pinned): Gantt + Donut
            {'t': 'gantt', 'id': 'g1', 'x': 32, 'y': 630, 'w': 620,
             'title': 'Release Roadmap', 'unit': 'W', 'today': 3.5,
             'tasks': [
                 {'id': 'gt1', 'label': 'RFC & Schema', 'start': 0, 'end': 2, 'group': 'Plan', 'color': 'l4'},
                 {'id': 'gt2', 'label': 'Core Engine', 'start': 2, 'end': 5, 'group': 'Build', 'color': 'l3', 'dependsOn': 'gt1'},
                 {'id': 'gt3', 'label': 'GA Launch', 'start': 5, 'end': 5, 'group': 'Ship', 'milestone': True, 'color': 'warn', 'dependsOn': 'gt2'},
             ]},
            {'t': 'donut', 'id': 'dn1', 'x': 710, 'y': 640, 'r': 78,
             'title': 'Traffic Split', 'centerLabel': '100%', 'centerSub': '4.2M req',
             'slices': [
                 {'label': 'API', 'value': 55, 'color': 'l4'},
                 {'label': 'Web', 'value': 30, 'color': 'l3'},
                 {'label': 'Mobile', 'value': 15, 'color': 'l6'},
             ]},

            # Band 4 (pinned): Mindmap
            {'t': 'mindmap', 'id': 'mm1', 'x': 32, 'y': 900, 'layout': 'right',
             'root': {'id': 'mm_root', 'label': 'Observability'},
             'children': [
                 {'id': 'mm_log', 'label': 'Logs', 'children': [{'id': 'mm_j', 'label': 'JSON'}]},
                 {'id': 'mm_met', 'label': 'Metrics', 'children': [{'id': 'mm_p', 'label': 'Prometheus'}]},
                 {'id': 'mm_trc', 'label': 'Traces', 'children': [{'id': 'mm_o', 'label': 'OTel'}]},
             ]},
        ],
    }
    spec_path = tmp_path / 'p4a_showcase.json'
    spec_path.write_text(json.dumps(spec), encoding='utf-8')
    out_dir = tmp_path / 'out_p4a'
    res = _run_ve([str(spec_path), '--out', str(out_dir)])
    assert res.returncode == 0, f'P4a showcase failed:\n{res.stdout}\n{res.stderr}'

    svg = (out_dir / 'p4a_showcase.svg').read_text(encoding='utf-8')
    assert T.audit(svg) == [], f'P4a showcase leaked colors: {T.audit(svg)}'
    scene = json.loads((out_dir / 'p4a_showcase.excalidraw').read_text(encoding='utf-8'))
    assert _verify_excalidraw_v2(scene, 'p4a_showcase') == []
    for suf in ('light', 'dark'):
        pw, ph, *_ = _png_info(out_dir / f'p4a_showcase-{suf}.png')
        assert pw > 0 and ph > 0
