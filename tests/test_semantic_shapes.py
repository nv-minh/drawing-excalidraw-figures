"""Unit tests for semantic technical shapes, 168 presets, offline brand SVG logos,
typed sequence actors, and semantic shape-mismatch lints (no browser required).
"""
import json
import pathlib
import pytest

import build_logos as BL
import ve
import ve_components as VC

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ── Offline brand SVG logo catalog & builder ──────────────────────
class TestTechLogosCatalog:
    def test_catalog_exists_and_is_valid(self):
        data = VC._nap_logos()
        icons = data['icons']
        aliases = data['aliases']
        assert len(icons) >= 190
        for key, entry in icons.items():
            assert entry['w'] > 0 and entry['h'] > 0, f'bad dimensions for {key}'
            assert '<' in entry['body'], f'empty SVG body for {key}'
            assert entry['src'] in ('iconify-logos', 'simple-icons', 'cloud-badge-aws', 'cloud-badge-gcp', 'cloud-badge-azure')
        for alias, target in aliases.items():
            assert target in icons, f'broken alias {alias} -> {target}'

    def test_all_presets_resolve_valid_icons(self):
        assert len(VC.PRESETS) >= 250
        for name, entry in VC.PRESETS.items():
            t, w, h, label, extra, domain = entry
            assert t and w > 0 and h > 0 and domain, f'bad preset {name}: {entry}'
            ic = extra.get('icon')
            if ic:
                res = VC._giai_icon(ic, 'brand', ve._nap_icon, ve._engine_icons())
                assert res is not None, f'preset {name} icon {ic!r} did not resolve'
        for alias, target in VC.PRESET_ALIASES.items():
            assert target in VC.PRESETS, f'broken preset alias {alias} -> {target}'

    def test_build_logos_from_mock_sources(self, tmp_path):
        nm = tmp_path / 'node_modules'
        logos_file = nm / '@iconify-json' / 'logos' / 'icons.json'
        logos_file.parent.mkdir(parents=True)
        mock_logos = {
            'width': 256,
            'height': 256,
            'icons': {src: {'body': '<path fill="#336791" d="M0 0h10v10z"/>'}
                      for _, src in BL.LOGOS},
        }
        logos_file.write_text(json.dumps(mock_logos), encoding='utf-8')
        si_dir = nm / 'simple-icons' / 'icons'
        si_dir.mkdir(parents=True)
        for _, slug, _ in BL.SIMPLE:
            (si_dir / f'{slug}.svg').write_text(
                '<svg viewBox="0 0 24 24"><path d="M1 1h22v22H1z"/></svg>', encoding='utf-8')

        dst = tmp_path / 'tech-logos.json'
        payload = BL.build(nm, dst)
        assert len(payload['icons']) == len(BL.LOGOS) + len(BL.SIMPLE)
        assert payload['icons']['postgres']['src'] == 'iconify-logos'
        simple_key = BL.SIMPLE[0][0]
        assert payload['icons'][simple_key]['src'] == 'simple-icons'
        assert json.loads(dst.read_text(encoding='utf-8'))['aliases'] == BL.ALIASES


# ── Semantic shape families & node presets ────────────────────────
class TestSemanticShapes:
    @pytest.mark.parametrize('kind', ['sql', 'doc', 'kv', 'col', 'ts', 'blob', 'search', 'vector', 'graph', 'disk'])
    def test_db_all_kinds(self, kind):
        spec = [{'t': 'db', 'id': 'd', 'x': 0, 'y': 0, 'w': 96, 'h': 92, 'kind': kind, 'text': f'DB {kind}'}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert 'd' in hinh
        if kind == 'sql':
            # 3-disc SQL cylinder draws 2 curved tier dividers (t1, t2)
            ids = {e.get('id', '') for e in els}
            assert 'd~gly~t1' in ids and 'd~gly~t2' in ids

    def test_cache_bucket_queue_pipe(self):
        spec = [
            {'t': 'cache', 'id': 'c1', 'x': 0, 'y': 0, 'w': 130, 'h': 60, 'icon': 'redis', 'text': 'Redis'},
            {'t': 'bucket', 'id': 'b1', 'x': 160, 'y': 0, 'w': 90, 'h': 82, 'icon': 's3', 'text': 'S3'},
            {'t': 'queue', 'id': 'q1', 'x': 280, 'y': 0, 'w': 160, 'h': 46, 'kind': 'fifo', 'icon': 'rabbitmq', 'text': 'Jobs'},
            {'t': 'queue', 'id': 'q2', 'x': 280, 'y': 80, 'w': 160, 'h': 46, 'kind': 'pubsub', 'text': 'Fanout'},
            {'t': 'queue', 'id': 'q3', 'x': 280, 'y': 160, 'w': 160, 'h': 46, 'kind': 'dlq', 'text': 'DLQ'},
            {'t': 'pipe', 'id': 'p1', 'x': 0, 'y': 140, 'w': 220, 'h': 48, 'segments': 4, 'icon': 'kafka', 'text': 'orders'},
        ]
        sk, raw, hinh, la, els = ve.dung(spec)
        for sid in ('c1', 'b1', 'q1', 'q2', 'q3', 'p1'):
            assert sid in hinh
        files = ve._tach_files(sk)
        assert len(files) >= 4
        assert all(f['mimeType'] == 'image/svg+xml' for f in files.values())
        assert all(f['dataURL'].startswith('data:image/svg+xml;base64,') for f in files.values())
        # _dataURL stripped from scene elements after _tach_files
        assert all('_dataURL' not in el for el in sk)

    @pytest.mark.parametrize('kind', ['lb', 'gateway', 'waf', 'auth', 'dns', 'mesh', 'ratelimit', 'breaker'])
    def test_gateway_all_kinds(self, kind):
        spec = [{'t': 'gateway', 'kind': kind, 'id': 'g', 'x': 0, 'y': 0, 'w': 100, 'h': 74, 'text': kind}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert 'g' in hinh

    @pytest.mark.parametrize('kind', ['api', 'fn', 'worker', 'cron', 'container', 'cdc', 'lock', 'vault', 'etl', 'tool'])
    def test_service_all_kinds_and_sub(self, kind):
        spec = [{'t': 'service', 'kind': kind, 'id': 's', 'x': 0, 'y': 0, 'w': 140, 'h': 64,
                 'text': f'Svc {kind}', 'sub': 'p99 12ms'}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert 's' in hinh

    def test_service_replicas_delegates_to_stack(self):
        spec = [{'t': 'service', 'id': 's', 'x': 0, 'y': 0, 'w': 130, 'h': 56, 'replicas': 3,
                 'icon': 'docker', 'text': 'API ×3'}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert 's' in hinh
        # stack creates offset back boxes + front box
        rects = [o for o in sk if o.get('type') == 'rectangle']
        assert len(rects) >= 3

    @pytest.mark.parametrize('kind', ['browser', 'mobile', 'terminal', 'iot'])
    def test_window_variants(self, kind):
        spec = [{'t': 'window', 'kind': kind, 'id': 'w', 'x': 0, 'y': 0, 'w': 100, 'h': 90, 'text': kind}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert 'w' in hinh

    @pytest.mark.parametrize('kind', ['metrics', 'logs', 'trace', 'alert'])
    def test_monitor_variants(self, kind):
        spec = [{'t': 'monitor', 'kind': kind, 'id': 'm', 'x': 0, 'y': 0, 'w': 140, 'h': 64,
                 'icon': 'prometheus', 'text': kind}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert 'm' in hinh

    @pytest.mark.parametrize('kind', ['llm', 'agent', 'embed', 'guardrail'])
    def test_ai_variants(self, kind):
        spec = [{'t': 'ai', 'kind': kind, 'id': 'a', 'x': 0, 'y': 0, 'w': 150, 'h': 68,
                 'icon': 'openai', 'text': kind}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert 'a' in hinh

    @pytest.mark.parametrize('t,kind', [
        ('rack', 'server'), ('rack', 'gpu'), ('rack', 'vm'), ('rack', 'bastion'),
        ('net', 'router'), ('net', 'switch'), ('net', 'firewall'), ('net', 'vpn'), ('net', 'nat'),
        ('eip', 'router'), ('eip', 'splitter'), ('eip', 'aggregator'), ('eip', 'filter'), ('eip', 'wiretap'), ('eip', 'webhook'),
        ('repo', 'git'), ('repo', 'pipeline'), ('repo', 'registry'), ('repo', 'flag'),
        ('lake', 'warehouse'), ('lake', 'lakehouse'), ('lake', 'bi'), ('lake', 'featurestore'),
        ('ledger', 'blockchain'), ('ledger', 'wal'), ('ledger', 'merkle'),
        ('cluster', 'pod'), ('cluster', 'controlplane'), ('cluster', 'nodegroup'),
        ('bus', 'eventbus'), ('bus', 'socket'), ('bus', 'ipc'),
    ])
    def test_extended_8_families_all_27_kinds(self, t, kind):
        spec = [{'t': t, 'kind': kind, 'id': 'x', 'x': 0, 'y': 0, 'w': 120, 'h': 76,
                 'icon': 'nvidia', 'text': f'{t}:{kind}'}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert 'x' in hinh
        if (t, kind) in (('net', 'router'), ('bus', 'ipc')):
            assert hinh['x'].get('shape') == 'ellipse'
        files = ve._tach_files(sk)
        assert len(files) == 1

    def test_extended_8_families_dim_and_muted_safe(self):
        spec = [
            {'t': 'group', 'dx': 0, 'dy': 0, 'prefix': 'm', 'dim': True, 'elements': [
                {'t': 'node', 'preset': 'nvidia', 'id': 'a', 'x': 0, 'y': 0},
                {'t': 'node', 'preset': 'wireguard', 'id': 'b', 'x': 150, 'y': 0},
                {'t': 'node', 'preset': 'filter', 'id': 'c', 'x': 310, 'y': 0},
                {'t': 'node', 'preset': 'launchdarkly', 'id': 'd', 'x': 440, 'y': 0, 'color': 'node', 'fill': 'node'},
                {'t': 'node', 'preset': 'databricks', 'id': 'e', 'x': 580, 'y': 0},
                {'t': 'node', 'preset': 'wal', 'id': 'f', 'x': 0, 'y': 140},
                {'t': 'node', 'preset': 'pod', 'id': 'g', 'x': 200, 'y': 140},
                {'t': 'node', 'preset': 'ringbuffer', 'id': 'h', 'x': 340, 'y': 140},
            ]},
        ]
        sk, raw, hinh, la, els = ve.dung(spec)
        imgs = [o for o in sk if o.get('type') == 'image']
        assert len(imgs) >= 4 and all(o.get('opacity') == 45 for o in imgs)

    def test_node_presets_aliases_and_overrides(self):
        spec = [
            {'t': 'node', 'preset': 'postgresql', 'id': 'pg', 'x': 0, 'y': 0, 'text': 'Orders DB'},
            {'t': 'node', 'preset': 'rmq', 'id': 'q', 'x': 160, 'y': 20},
            {'t': 'node', 'preset': 'k8s', 'id': 'k', 'x': 380, 'y': 10, 'replicas': 3},
            {'t': 'node', 'preset': 'redis', 'id': 'rd', 'x': 560, 'y': 10, 'color': 'l4', 'fill': 'l4'},
        ]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert {'pg', 'q', 'k', 'rd'} <= set(hinh)
        files = ve._tach_files(sk)
        assert len(files) == 4

    def test_unknown_preset_raises_clear_error(self):
        with pytest.raises(ve.Loi, match='is not known'):
            ve.dung([{'t': 'node', 'preset': 'not-a-real-tech-xyz', 'id': 'x', 'x': 0, 'y': 0}])

    def test_icon_style_brand_vector_none(self):
        base = [{'t': 'node', 'preset': 'postgres', 'id': 'pg', 'x': 0, 'y': 0}]
        # brand -> emits image element
        sk_b, *_ = ve.dung([dict(base[0], iconStyle='brand')])
        assert any(o.get('type') == 'image' for o in sk_b)
        # vector -> uses hand-drawn vector strokes from assets/icons.json (db-postgres), no image
        sk_v, *_ = ve.dung([dict(base[0], iconStyle='vector')])
        assert not any(o.get('type') == 'image' for o in sk_v)
        # none -> no image and no ~ico~ pill
        sk_n, *_ = ve.dung([dict(base[0], iconStyle='none')])
        assert not any(o.get('type') == 'image' for o in sk_n)
        assert not any('~ico~' in (o.get('id') or '') for o in sk_n)

    def test_muted_and_dimmed_shapes_never_fail_fill_validation(self):
        """Regression test: muted/dimmed CDN, cache, ratelimit, metrics, AI, vector DB must not pass fill='muted'."""
        spec = [
            {'t': 'cloud', 'kind': 'cdn', 'id': 'cdn', 'x': 0, 'y': 0, 'w': 160, 'h': 84, 'color': 'muted', 'text': 'CDN'},
            {'t': 'group', 'dx': 0, 'dy': 120, 'prefix': 'd', 'dim': True, 'elements': [
                {'t': 'node', 'preset': 'redis', 'id': 'rd', 'x': 0, 'y': 0},
                {'t': 'node', 'preset': 's3', 'id': 's3', 'x': 160, 'y': 0},
                {'t': 'gateway', 'kind': 'ratelimit', 'id': 'rl', 'x': 280, 'y': 0, 'w': 90, 'h': 64, 'text': 'RL'},
                {'t': 'monitor', 'kind': 'metrics', 'id': 'mt', 'x': 400, 'y': 0, 'w': 130, 'h': 60, 'text': 'Prom'},
                {'t': 'ai', 'kind': 'llm', 'id': 'ai', 'x': 560, 'y': 0, 'w': 130, 'h': 60, 'text': 'LLM'},
                {'t': 'db', 'kind': 'vector', 'id': 'vc', 'x': 720, 'y': 0, 'w': 90, 'h': 88, 'text': 'Vec'},
            ]},
        ]
        sk, raw, hinh, la, els = ve.dung(spec)
        # Dimmed images drop opacity to 45
        imgs = [o for o in sk if o.get('type') == 'image']
        assert imgs and all(o.get('opacity') == 45 for o in imgs)

    def test_box_and_frame_with_icon(self):
        spec = [
            {'t': 'frame', 'id': 'f', 'x': 0, 'y': 0, 'w': 260, 'h': 140, 'title': 'K8s Cluster', 'icon': 'kubernetes'},
            {'t': 'box', 'id': 'b', 'x': 40, 'y': 50, 'w': 140, 'h': 56, 'text': 'Go API', 'icon': 'go'},
        ]
        sk, raw, hinh, la, els = ve.dung(spec)
        files = ve._tach_files(sk)
        assert len(files) == 2

    def test_label_extractor_skips_structural_keys_but_keeps_sub(self):
        spec = {'elements': [
            {'t': 'node', 'preset': 'redis', 'id': 'rd', 'x': 0, 'y': 0, 'icon': 'redis',
             'iconStyle': 'brand', 'iconPos': 'top-right', 'text': 'Bộ nhớ đệm', 'sub': 'hết hạn 60s'},
        ]}
        labels = []
        ve._chu(spec, lambda s: (labels.append(s), s)[1])
        assert 'Bộ nhớ đệm' in labels
        assert 'hết hạn 60s' in labels
        for structural in ('redis', 'brand', 'top-right'):
            assert structural not in labels


# ── Typed sequence actors ─────────────────────────────────────────
class TestTypedSequenceActors:
    def test_typed_actors_emit_silhouettes_and_logos(self):
        spec = [{'t': 'sequence', 'x': 0, 'y': 0, 'gap': 200,
                 'actors': [
                     {'id': 'c', 'label': 'Client', 'kind': 'window'},
                     {'id': 'lb', 'label': 'ALB', 'preset': 'alb', 'color': 'l4'},
                     {'id': 'db', 'label': 'Orders DB', 'preset': 'postgres'},
                 ],
                 'messages': [
                     {'from': 'c', 'to': 'lb', 'text': 'GET /orders', 'n': 1},
                     {'from': 'lb', 'to': 'db', 'text': 'SELECT', 'n': 2},
                 ]}]
        sk, raw, hinh, la, els = ve.dung(spec)
        files = ve._tach_files(sk)
        assert len(files) == 2  # alb + postgres brand logos
        # Lifelines all start at the same y (bottom-aligned heads)
        lifelines = [e for e in els if e.get('t') == 'line' and e.get('dashed') and e.get('color') == 'line']
        assert len(lifelines) == 3
        ys = {ll['points'][0][1] for ll in lifelines}
        assert len(ys) == 1

    def test_plain_actors_remain_unchanged(self):
        spec = [{'t': 'sequence', 'x': 0, 'y': 0, 'gap': 200,
                 'actors': [{'id': 'a', 'label': 'Alice'}, {'id': 'b', 'label': 'Bob'}],
                 'messages': [{'from': 'a', 'to': 'b', 'text': 'hi'}]}]
        sk, raw, hinh, la, els = ve.dung(spec)
        assert not any(o.get('type') == 'image' for o in sk)

    def test_extended_families_as_sequence_actors(self):
        spec = [{'t': 'sequence', 'x': 0, 'y': 0, 'gap': 200,
                 'actors': [
                     {'id': 'r', 'label': 'Router', 'preset': 'cisco'},
                     {'id': 'b', 'label': 'Bus', 'preset': 'eventbus'},
                     {'id': 'l', 'label': 'Lakehouse', 'preset': 'databricks'},
                 ],
                 'messages': [{'from': 'r', 'to': 'b', 'text': 'evt'}, {'from': 'b', 'to': 'l', 'text': 'sink'}]}]
        sk, raw, hinh, la, els = ve.dung(spec)
        files = ve._tach_files(sk)
        assert len(files) == 2
        lifelines = [e for e in els if e.get('t') == 'line' and e.get('dashed') and e.get('color') == 'line']
        assert len({ll['points'][0][1] for ll in lifelines}) == 1


# ── Semantic shape-mismatch lints ─────────────────────────────────
class TestSemanticLints:
    def test_flags_plain_boxes_for_known_tech_components(self):
        spec = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'PostgreSQL'},
            {'t': 'box', 'id': 'b', 'x': 180, 'y': 0, 'w': 120, 'h': 56, 'text': 'Redis Cache'},
            {'t': 'box', 'id': 'c', 'x': 360, 'y': 0, 'w': 120, 'h': 56, 'text': 'Kafka'},
            {'t': 'box', 'id': 'd', 'x': 540, 'y': 0, 'w': 120, 'h': 56, 'text': 'AWS S3'},
            {'t': 'box', 'id': 'e', 'x': 720, 'y': 0, 'w': 120, 'h': 56, 'text': 'Nginx LB'},
        ]
        nhac = VC.lint_semantic_shapes(spec, spec, 'architecture')
        joined = '\n'.join(nhac)
        assert 'PostgreSQL' in joined and 'postgres' in joined
        assert 'Redis' in joined and 'redis' in joined
        assert 'Kafka' in joined and 'kafka' in joined
        assert 'S3' in joined and 's3' in joined
        assert 'Nginx' in joined and 'nginx' in joined

    def test_flags_plain_boxes_for_extended_8_domains(self):
        spec = [
            {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'Databricks'},
            {'t': 'box', 'id': 'b', 'x': 150, 'y': 0, 'w': 120, 'h': 56, 'text': 'WireGuard VPN'},
            {'t': 'box', 'id': 'c', 'x': 300, 'y': 0, 'w': 120, 'h': 56, 'text': 'ArgoCD'},
            {'t': 'box', 'id': 'd', 'x': 450, 'y': 0, 'w': 120, 'h': 56, 'text': 'LaunchDarkly'},
            {'t': 'box', 'id': 'e', 'x': 600, 'y': 0, 'w': 120, 'h': 56, 'text': 'NVIDIA H100'},
            {'t': 'box', 'id': 'f', 'x': 750, 'y': 0, 'w': 120, 'h': 56, 'text': 'Ethereum'},
            {'t': 'box', 'id': 'g', 'x': 900, 'y': 0, 'w': 120, 'h': 56, 'text': 'WebSocket'},
        ]
        nhac = VC.lint_semantic_shapes(spec, spec, 'architecture')
        assert len(nhac) == 7

    def test_flags_untyped_db_and_untyped_tech_sequence_actors(self):
        spec = [
            {'t': 'db', 'id': 'd1', 'x': 0, 'y': 0, 'w': 90, 'h': 88, 'text': 'Main DB'},
            {'t': 'sequence', 'x': 0, 'y': 140, 'gap': 200,
             'actors': [{'id': 'c', 'label': 'Client'}, {'id': 'p', 'label': 'PostgreSQL'}, {'id': 'r', 'label': 'Redis'}],
             'messages': [{'from': 'c', 'to': 'p', 'text': 'q'}]},
        ]
        nhac = VC.lint_semantic_shapes(spec, spec, 'interaction')
        joined = '\n'.join(nhac)
        assert 'Main DB' in joined
        assert 'PostgreSQL' in joined or 'Redis' in joined

    def test_no_false_positives_on_non_technical_strategies_or_lanes(self):
        spec = [{'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'Redis'}]
        for strat in ('concept', 'note', 'life-problem', 'idea', 'knowledge-summary'):
            assert VC.lint_semantic_shapes(spec, spec, strat) == []

        lanes_spec = json.loads((ROOT / 'examples' / '16-layer-lanes.json').read_text(encoding='utf-8'))['elements']
        assert VC.lint_semantic_shapes(lanes_spec, lanes_spec, None) == []

    def test_zero_semantic_nudges_on_upgraded_templates(self):
        for name in ('01-request-flow', '06-before-after', '11-sequence',
                     '17a-progressive-1', '17b-progressive-2', '20-icon',
                     '21-sequence-frames', '25-system-two-flows'):
            data = json.loads((ROOT / 'examples' / f'{name}.json').read_text(encoding='utf-8'))
            els = data['elements']
            nhac = VC.lint_semantic_shapes(els, els, data.get('strategy'))
            assert nhac == [], f'{name} produced semantic nudges: {nhac}'
