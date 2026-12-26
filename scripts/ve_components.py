"""Semantic technical shapes, 3-tier offline icon resolver, presets, and shape-mismatch lints.

Designed around 10 technical & System Design domains collapsed into 12 unmistakable
hand-drawn Excalidraw silhouette families (plus existing `person`, `doc`, `frame`):
  1. `db`      — 3-stacked-disc SQL cylinder + typed store glyphs (doc/kv/col/ts/search/graph/vector/blob/disk)
  2. `cache`   — Layered RAM block + lightning bolt (Redis, Memcached, Dragonfly, Valkey)
  3. `bucket`  — Trapezoid object storage bucket (S3, GCS, MinIO, R2)
  4. `queue`   — EIP open-ended FIFO channel + Pub/Sub fan-out + DLQ error channel
  5. `pipe`    — Horizontal partitioned event stream tube (Kafka, Kinesis, Pulsar)
  6. `gateway` — Edge/routing/security/resilience gates (lb, gateway, waf, dns, mesh, ratelimit, breaker, auth)
  7. `service` — Compute/serverless/worker/cron/container/cdc/lock/vault/etl/tool (+ `replicas` -> stack)
  8. `stack`   — Scaled cluster replicas with non-overlapping bottom-right icon badge
  9. `window`  — Client surfaces (browser, mobile, terminal, iot chip)
 10. `cloud`   — External SaaS / Internet / CDN with edge dots
 11. `monitor` — Observability screens (metrics, logs, trace waterfall, alert)
 12. `ai`      — AI/ML/RAG/Agent blocks (llm, agent, embed, guardrail)

Plus `t: "node", preset: "..."` resolving 100+ real-world technologies & patterns.
"""
import base64, copy, difflib, functools, json, math, pathlib, re

SKILL = pathlib.Path(__file__).resolve().parents[1]

# ───────────────────────── 3-tier offline icon resolver ─────────────────────────
_LOGOS = None

# Fallback mapping from brand/preset keys to bundled hand-drawn Excalidraw vector icons (assets/icons.json)
VECTOR_FALLBACK = {
    'postgres': 'db-postgres', 'mysql': 'db-mysql', 'mariadb': 'db-mysql',
    'kafka': 'db-kafka', 'cassandra': 'db-cassandra', 'scylladb': 'db-cassandra',
    'elasticsearch': 'db-elasticsearch', 'opensearch': 'aws-opensearch',
    'snowflake': 'db-snowflake', 'redis': 'tech-redis', 'valkey': 'tech-redis',
    'elasticache': 'aws-elasticache', 'kubernetes': 'tech-kubernetes',
    'neo4j': 'tech-neo4j', 'terraform': 'tech-terraform', 'docker': 'arch-docker',
    'github': 'arch-github', 'slack': 'arch-slack', 's3': 'aws-s3', 'minio': 'aws-s3',
    'gcs': 'gcp-cloud-storage', 'bigquery': 'gcp-bigquery', 'pubsub': 'gcp-pub-sub',
    'cloudrun': 'gcp-cloud-run', 'cloudfunctions': 'gcp-cloud-functions',
    'sqs': 'aws-sqs', 'sns': 'aws-sns', 'eventbridge': 'aws-eventbridge',
    'kinesis': 'aws-kinesis', 'dynamodb': 'aws-dynamodb', 'rds': 'aws-rds',
    'aurora': 'aws-aurora', 'redshift': 'aws-redshift', 'lambda': 'aws-lambda',
    'ec2': 'aws-ec2', 'ecs': 'aws-ecs', 'eks': 'aws-eks', 'alb': 'aws-alb',
    'apigateway': 'aws-api-gateway', 'cloudfront': 'aws-cloudfront',
    'route53': 'aws-route-53', 'waf': 'aws-waf', 'cognito': 'aws-cognito',
    'iam': 'aws-iam', 'kms': 'aws-kms', 'secretsmanager': 'aws-secrets-manager',
    'cloudwatch': 'aws-cloudwatch', 'vpc': 'aws-vpc', 'firestore': 'gcp-cloud-firestore',
    'vault': 'key', 'jwt': 'key', 'oauth': 'key', 'auth0': 'key', 'keycloak': 'key',
    'nginx': 'gateway', 'haproxy': 'gateway', 'envoy': 'gateway', 'traefik': 'gateway', 'kong': 'gateway',
    'rabbitmq': 'message', 'nats': 'message', 'pulsar': 'message', 'celery': 'timer',
    'cron': 'timer', 'airflow': 'timer', 'temporal': 'timer',
    'cloudflare': 'cloud', 'fastly': 'cloud', 'cdn': 'cloud',
    'firewall': 'firewall', 'server': 'arch-server', 'user': 'user', 'users': 'arch-users',
    'database': 'database', 'sql': 'database', 'mongodb': 'database', 'clickhouse': 'database',
    'prometheus': 'bar-chart', 'grafana': 'bar-chart', 'datadog': 'bar-chart',
    'jaeger': 'network', 'opentelemetry': 'network', 'istio': 'network',
    'databricks': 'azure-databricks', 'aws-stepfunctions': 'aws-step-functions',
    'aws-apigateway': 'aws-api-gateway', 'aws-route53': 'aws-route-53',
    'aws-secretsmanager': 'aws-secrets-manager',
    'azure-appinsights': 'azure-application-insights', 'azure-blob': 'azure-blob-storage',
    'azure-entraid': 'azure-active-directory', 'azure-eventhubs': 'azure-event-hubs',
    'azure-keyvault': 'azure-key-vault', 'azure-postgres': 'azure-database-for-postgres',
    'azure-redis': 'azure-cache-for-redis', 'azure-synapse': 'azure-synapse-analytics',
    'azure-vm': 'azure-virtual-machine', 'gcp-appengine': 'gcp-app-engine',
    'gcp-artifactregistry': 'gcp-artifact-registry', 'gcp-bigtable': 'gcp-cloud-bigtable',
    'gcp-cloudarmor': 'gcp-cloud-armor', 'gcp-cloudbuild': 'gcp-cloud-build',
    'gcp-cloudcdn': 'gcp-cloud-cdn', 'gcp-clouddns': 'gcp-cloud-dns',
    'gcp-cloudlb': 'gcp-cloud-load-balancing', 'gcp-cloudnat': 'gcp-cloud-nat',
    'gcp-cloudsql': 'gcp-cloud-sql', 'gcp-gce': 'gcp-compute-engine', 'gcp-iam': 'gcp-cloud-iam',
    'gcp-kms': 'gcp-cloud-kms', 'gcp-logging': 'gcp-cloud-logging',
    'gcp-memorystore': 'gcp-cloud-memorystore', 'gcp-monitoring': 'gcp-cloud-monitoring',
    'gcp-secretmanager': 'gcp-secret-manager', 'gcp-spanner': 'gcp-cloud-spanner',
    'gcp-vertexai': 'gcp-vertex-ai',
}

# Light background hexes in Excalidraw vector libraries that act as interior cutouts
_LIGHT_BGS = {'#fff', '#ffff', '#ffffff', '#f8f9fa', '#f1f3f5', '#e9ecef', '#ffffff00'}


def _nap_logos():
    global _LOGOS
    if _LOGOS is None:
        f = SKILL / 'assets' / 'tech-logos.json'
        if f.exists():
            _LOGOS = json.loads(f.read_text(encoding='utf-8'))
        else:
            _LOGOS = {'icons': {}, 'aliases': {}}
    return _LOGOS


def _canon_logo_key(name):
    raw = str(name or '').strip().lower()
    if not raw:
        return ''
    data = _nap_logos()
    aliases = data.get('aliases', {})
    if raw in aliases:
        return aliases[raw]
    slug = re.sub(r'[^a-z0-9:_-]+', '-', raw).strip('-')
    return aliases.get(slug, slug)


@functools.lru_cache(maxsize=512)
def _svg_data_url_cached(w, h, body):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
           f'preserveAspectRatio="xMidYMid meet">{body}</svg>')
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode('utf-8')).decode('ascii')


def _svg_data_url(w, h, body):
    if isinstance(body, str) and len(body) <= 32_768:
        return _svg_data_url_cached(w, h, body)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
           f'preserveAspectRatio="xMidYMid meet">{body}</svg>')
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode('utf-8')).decode('ascii')


def _giai_icon(name, style='brand', nap_vector=None, engine_icons=None):
    """Resolve an icon name through the 3-tier offline pipeline.

    Returns a dict:
      - {'mode': 'brand',  'key': ..., 'w': ..., 'h': ..., 'dataURL': ...}
      - {'mode': 'vector', 'key': ..., 'elements': [...]}
      - None (if style == 'none' or not found)
    """
    if not name or style == 'none':
        return None
    raw = str(name).strip().lower()
    key = _canon_logo_key(raw)
    logos_db = _nap_logos().get('icons', {})

    # Tier 1: curated offline brand SVGs (assets/tech-logos.json)
    if style != 'vector' and key in logos_db:
        ic = logos_db[key]
        return {'mode': 'brand', 'key': key, 'w': ic['w'], 'h': ic['h'],
                'dataURL': _svg_data_url(ic['w'], ic['h'], ic['body'])}

    # Tier 2: explicit Iconify `logos:<key>` or local @iconify-json/logos if installed
    if style != 'vector' and engine_icons is not None:
        cand = raw if ':' in raw else f'logos:{key}'
        url = engine_icons.data_url(cand)
        if url:
            return {'mode': 'brand', 'key': cand, 'w': 1, 'h': 1, 'dataURL': url}

    # Tier 3: bundled hand-drawn Excalidraw vector icons (assets/icons.json)
    if nap_vector is not None:
        vdb = nap_vector()
        for vk in (raw, key, VECTOR_FALLBACK.get(key), VECTOR_FALLBACK.get(raw)):
            if vk and vk in vdb:
                return {'mode': 'vector', 'key': vk, 'elements': vdb[vk]['elements']}
    return None


_FRAMED_ICONS = ('aws-', 'arch-github', 'arch-slack', 'arch-docker', 'arch-vpc', 'arch-private-subnet', 'arch-public-subnet')


def _icon_extent(els):
    """`(x0, y0, x1, y1)` around vector-icon strokes."""
    xs, ys = [], []
    for o in els:
        pts = o.get('points') or [(0, 0), (abs(o.get('width', 0)), abs(o.get('height', 0)))]
        xs += [o['x'] + p[0] for p in pts]
        ys += [o['y'] + p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def unframed_icon(res):
    """Strokes of a vector icon without the square some sets draw around it: a tile already has its own."""
    els = [o for o in res['elements'] if o.get('type') != 'text'
           and not (o.get('strokeColor') == 'transparent' and o.get('backgroundColor') == 'transparent')]
    if not res['key'].startswith(_FRAMED_ICONS) or len(els) < 2:
        return els
    x0, y0, x1, y1 = _icon_extent(els)
    frame = max((o for o in els if o['type'] == 'rectangle'), default=None,
                key=lambda o: abs(o['width'] * o['height']))
    if frame and abs(frame['width']) > .8 * (x1 - x0) and abs(frame['height']) > .8 * (y1 - y0):
        els.remove(frame)
    return els


def logo_vanishes(logo):
    """True for a brand logo drawn in near-black, except perhaps for a small accent: the dark theme swallows it."""
    import ve_core as _vc
    svg = base64.b64decode(logo['dataURL'].split(',', 1)[1]).decode('utf-8', 'replace')
    inks = ['#' + (h if len(h) == 6 else ''.join(c * 2 for c in h))
            for h in re.findall(r'#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b', svg)]
    return logo['key'] in ('grpc', 'intel') or all(_vc._tuong_phan(h, '#121212') < 1.6 for h in inks)


def _scale_vector_icon(ic_els, x, y, box_w, box_h, color, fill, mau_fn, nen_fn, keep_text=False, dimmed=False):
    """Scale Excalidraw vector icon elements into (x, y, box_w, box_h) cleanly.

    Fixes two legacy issues in m_icon:
      1. Drops invisible hitboxes (`strokeColor=='transparent'` and `backgroundColor=='transparent'`).
      2. Preserves multi-tone luminance contrast (white cutouts map to `paper`, solid filled marks
         stay visible instead of flattening everything to identical `fill-soft`).
    """
    els = []
    for src in ic_els:
        tp = src.get('type')
        if tp not in ('rectangle', 'ellipse', 'diamond', 'line', 'arrow') and not (keep_text and tp == 'text'):
            continue
        st = str(src.get('strokeColor', 'transparent')).lower()
        bg = str(src.get('backgroundColor', 'transparent')).lower()
        if st == 'transparent' and bg == 'transparent' and tp != 'text':
            continue
        els.append(copy.deepcopy(src))
    if not els:
        return [], 0, 0

    def _ext(o, i, wh):
        if o.get('points'):
            return [o['xy'[i]] + p[i] for p in o['points']]
        return [o['xy'[i]], o['xy'[i]] + abs(o.get(wh, 0))]

    x0 = min(min(_ext(o, 0, 'width')) for o in els)
    y0 = min(min(_ext(o, 1, 'height')) for o in els)
    x1 = max(max(_ext(o, 0, 'width')) for o in els)
    y1 = max(max(_ext(o, 1, 'height')) for o in els)
    w0, h0 = max(x1 - x0, 1), max(y1 - y0, 1)
    if box_w and box_h:
        s = min(box_w / w0, box_h / h0)
    elif box_w:
        s = box_w / w0
    else:
        s = (box_h or 56) / h0
    w, h = w0 * s, h0 * s
    ox = x + (box_w - w) / 2 if (box_w and box_h) else x
    oy = y + (box_h - h) / 2 if (box_w and box_h) else y

    c_tok = 'muted' if dimmed else color
    c_hex = mau_fn(c_tok)
    paper_hex = mau_fn('paper')
    soft_hex = nen_fn('soft' if dimmed else (fill or 'soft'))

    raw = []
    for k, o in enumerate(els):
        orig_st = str(o.get('strokeColor', 'transparent')).lower()
        orig_bg = str(o.get('backgroundColor', 'transparent')).lower()
        o['x'] = ox + (o['x'] - x0) * s
        o['y'] = oy + (o['y'] - y0) * s
        o['width'] = o.get('width', 0) * s
        o['height'] = o.get('height', 0) * s
        if 'points' in o:
            o['points'] = [[p[0] * s, p[1] * s] for p in o['points']]
        if 'fontSize' in o:
            o['fontSize'] = max(o['fontSize'] * s, 10)
        if orig_st != 'transparent':
            o['strokeColor'] = paper_hex if (orig_st in _LIGHT_BGS and orig_bg in _LIGHT_BGS) else c_hex
        if orig_bg != 'transparent':
            if orig_bg in _LIGHT_BGS:
                o['backgroundColor'] = paper_hex
            elif orig_st == orig_bg and orig_bg not in _LIGHT_BGS:
                # Solid monochrome silhouette mark (e.g. Redis layers / Kafka dark nodes): keep crisp tint
                o['backgroundColor'] = soft_hex
                o['strokeColor'] = c_hex
            else:
                o['backgroundColor'] = soft_hex
            o['fillStyle'] = o.get('fillStyle') if o.get('fillStyle') in ('solid', 'hachure', 'cross-hatch') else 'solid'
        o['strokeWidth'] = min(max(o.get('strokeWidth', 2) * (s ** 0.5), 1), 2)
        o['roughness'] = 1
        o['opacity'] = 50 if dimmed else 100
        o.update(groupIds=[], frameId=None, boundElements=None, link=None, locked=False,
                 startBinding=None, endBinding=None)
        o['_k'] = k
        raw.append(o)
    return raw, w, h


def _badge_icon(pid, name, cx, cy, d, color, style, mau_fn, nen_fn, nap_vector, engine_icons, chet_fn, dimmed=False):
    """Build a crisp corner/embedded icon badge (circular lit-light pill + brand SVG or vector strokes).

    Every emitted element uses `~ico~` in its id so arrow-crossing and border-straddle lints
    treat it as part of its parent component rather than an independent obstacle.
    """
    if not name or style == 'none':
        return []
    res = _giai_icon(name, style, nap_vector, engine_icons) or _giai_icon(name, 'brand', nap_vector, engine_icons)
    if res is None:
        chet_fn(f"icon/logo '{name}' on '{pid}' does not exist.{name_hint(str(name), 'icon', _icon_names(nap_vector))}")

    pad_d = d * 0.64
    if res['mode'] == 'brand':
        w0, h0 = max(res['w'], 1), max(res['h'], 1)
        sc = min(pad_d / w0, pad_d / h0)
        iw, ih = round(w0 * sc, 2), round(h0 * sc, 2)
        fid = 'lg-' + re.sub(r'[^a-z0-9_-]+', '-', res['key'].lower()).strip('-')
        return [
            {'t': 'ellipse', 'id': f'{pid}~ico~bg', 'x': cx - d / 2, 'y': cy - d / 2, 'w': d, 'h': d,
             'color': 'line', 'fill': 'lit-light', 'weight': 1.2, 'rough': 0,
             'opacity': 45 if dimmed else 100, '_no_accent': True},
            {'t': 'image', 'id': f'{pid}~ico~img', 'x': cx - iw / 2, 'y': cy - ih / 2, 'w': iw, 'h': ih,
             'fileId': fid, 'dataURL': res['dataURL'], 'opacity': 45 if dimmed else 100},
        ]
    # Vector mode
    raw, _, _ = _scale_vector_icon(res['elements'], cx - pad_d / 2, cy - pad_d / 2, pad_d, pad_d,
                                   color, 'soft', mau_fn, nen_fn, dimmed=dimmed)
    return [
        {'t': 'ellipse', 'id': f'{pid}~ico~bg', 'x': cx - d / 2, 'y': cy - d / 2, 'w': d, 'h': d,
         'color': color if not dimmed else 'muted', 'fill': 'soft', 'weight': 1.2, 'rough': 0,
         'opacity': 45 if dimmed else 100, '_no_accent': True},
        {'t': 'raw', 'elements': raw},
    ]


# ───────────────────────── internal geometric glyphs ─────────────────────────
_FILLABLE = {
    'l2', 'l3', 'l4', 'l6', 'l7', 'err', 'warn', 'node', 'heap', 'hot',
    'orange', 'cyan', 'emerald', 'indigo', 'magenta', 'gold',
}


def _safe_fill(c, default='l4'):
    try:
        import ve_core as _vc
        c = _vc.resolve_color_token(c)
    except Exception:
        pass
    if c in _FILLABLE:
        return c
    if c in ('muted', 'line'):
        return 'soft'
    return default


def _gly_bolt(pid, x, y, w, h, c):
    """Crisp hand-drawn lightning bolt (cache / in-memory speed)."""
    pts = [[x + w * 0.62, y], [x + w * 0.15, y + h * 0.54], [x + w * 0.54, y + h * 0.54],
           [x + w * 0.36, y + h], [x + w * 0.88, y + h * 0.42], [x + w * 0.48, y + h * 0.42]]
    return [{'t': 'line', 'id': f'{pid}~gly~bolt', 'points': pts, 'closed': True, 'smooth': False,
             'color': c, 'fill': _safe_fill(c, 'warn'), 'weight': 1, '_no_accent': True}]


def _gly_lock(pid, x, y, s, c):
    """Crisp padlock glyph (distributed lock / Vault / KMS / Auth)."""
    bw, bh = s * 0.78, s * 0.54
    bx, by = x + (s - bw) / 2, y + s - bh
    sh = [[bx + bw * 0.22, by], [bx + bw * 0.22, y + s * 0.16],
          [bx + bw * 0.5, y], [bx + bw * 0.78, y + s * 0.16], [bx + bw * 0.78, by]]
    return [
        {'t': 'line', 'id': f'{pid}~gly~lk1', 'points': sh, 'smooth': True, 'color': c, 'weight': 1.5},
        {'t': 'box', 'id': f'{pid}~gly~lk2', 'x': bx, 'y': by, 'w': bw, 'h': bh, 'color': c, 'fill': 'soft', 'weight': 1.5},
    ]


def _gly_clock(pid, x, y, d, c):
    """Crisp clock glyph (cron / scheduler)."""
    cx, cy = x + d / 2, y + d / 2
    return [
        {'t': 'ellipse', 'id': f'{pid}~gly~ck0', 'x': x, 'y': y, 'w': d, 'h': d, 'color': c, 'weight': 1.5},
        {'t': 'line', 'id': f'{pid}~gly~ck1', 'points': [[cx, cy - d * 0.3], [cx, cy], [cx + d * 0.26, cy + d * 0.12]],
         'smooth': False, 'color': c, 'weight': 1.5},
    ]


def _gly_gear(pid, x, y, d, c):
    """Crisp worker cog/cycle glyph."""
    cx, cy = x + d / 2, y + d / 2
    r1, r2 = d * 0.34, d * 0.52
    out = [{'t': 'ellipse', 'id': f'{pid}~gly~gr0', 'x': cx - r1, 'y': cy - r1, 'w': r1 * 2, 'h': r1 * 2, 'color': c, 'weight': 1.5}]
    for k in range(6):
        a = math.radians(k * 60)
        out.append({'t': 'line', 'id': f'{pid}~gly~gr{k+1}',
                    'points': [[cx + r1 * math.cos(a), cy + r1 * math.sin(a)],
                               [cx + r2 * math.cos(a), cy + r2 * math.sin(a)]],
                    'color': c, 'weight': 1.5})
    return out


def _gly_sparkle(pid, x, y, s, c):
    """4-point AI sparkle star ✦."""
    cx, cy = x + s / 2, y + s / 2
    r, m = s * 0.5, s * 0.16
    pts = [[cx, cy - r], [cx + m, cy - m], [cx + r, cy], [cx + m, cy + m],
           [cx, cy + r], [cx - m, cy + m], [cx - r, cy], [cx - m, cy - m]]
    return [{'t': 'line', 'id': f'{pid}~gly~ai', 'points': pts, 'closed': True, 'smooth': False,
             'color': c, 'fill': _safe_fill(c, 'l4'), 'weight': 1, '_no_accent': True}]


def _gly_db_inner(pid, kind, x, y0, w, bh, c):
    """Inner visual marks for `db` kinds (search lens, graph nodes, vector axes, col, ts, doc, kv, blob)."""
    out = []
    if kind == 'col':
        for k in range(1, 5):
            xx = x + w * k / 5
            out.append({'t': 'line', 'id': f'{pid}~gly~c{k}', 'color': c, 'weight': 1,
                        'points': [[xx, y0 + 4], [xx, y0 + bh - 2]]})
    elif kind == 'ts':
        P = [(.14, .72), (.32, .36), (.50, .62), (.68, .22), (.86, .52)]
        out.append({'t': 'line', 'id': f'{pid}~gly~ts', 'color': c, 'weight': 2, 'smooth': False,
                    'points': [[x + w * px, y0 + bh * py] for px, py in P]})
    elif kind == 'search':
        d = min(w * 0.34, bh * 0.56, 24)
        cx, cy = x + w * 0.45, y0 + bh * 0.44
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~s0', 'x': cx - d / 2, 'y': cy - d / 2, 'w': d, 'h': d,
                    'color': c, 'weight': 2})
        out.append({'t': 'line', 'id': f'{pid}~gly~s1', 'color': c, 'weight': 2,
                    'points': [[cx + d * 0.36, cy + d * 0.36], [cx + d * 0.85, cy + d * 0.82]]})
    elif kind == 'graph':
        r = min(w, bh) * 0.11
        nodes = [(x + w * 0.30, y0 + bh * 0.34), (x + w * 0.70, y0 + bh * 0.34), (x + w * 0.50, y0 + bh * 0.72)]
        for k, (a, b) in enumerate(((0, 1), (0, 2), (1, 2))):
            out.append({'t': 'line', 'id': f'{pid}~gly~ge{k}', 'color': c, 'weight': 1.5,
                        'points': [[nodes[a][0], nodes[a][1]], [nodes[b][0], nodes[b][1]]]})
        for k, (nx, ny) in enumerate(nodes):
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~gn{k}', 'x': nx - r, 'y': ny - r, 'w': r * 2, 'h': r * 2,
                        'color': c, 'fill': 'soft', 'weight': 1.5})
    elif kind == 'vector':
        ox, oy = x + w * 0.24, y0 + bh * 0.76
        out.append({'t': 'line', 'id': f'{pid}~gly~vx', 'color': c, 'weight': 1.5,
                    'points': [[ox, y0 + bh * 0.20], [ox, oy], [x + w * 0.80, oy]]})
        for k, (px, py) in enumerate(((0.46, 0.38), (0.66, 0.28), (0.72, 0.56))):
            out.append({'t': 'line', 'id': f'{pid}~gly~va{k}', 'color': c, 'weight': 1.5,
                        'points': [[ox, oy], [x + w * px, y0 + bh * py]]})
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~vd{k}', 'x': x + w * px - 3, 'y': y0 + bh * py - 3,
                        'w': 6, 'h': 6, 'color': c, 'fill': _safe_fill(c, 'l4'), 'weight': 1, '_no_accent': True})
    return out


# ───────────────────────── semantic shape macros ─────────────────────────
def _pick_icon(e):
    return e.get('icon') or e.get('logo')


def _icon_style(e, default_style='brand'):
    return e.get('iconStyle', default_style)


def _place_badge(e, pid, def_cx, def_cy, d, c, ctx):
    ic = _pick_icon(e)
    if not ic:
        return []
    raw_pos = str(e.get('iconPos', 'badge')).strip().lower()
    pos = {'tr': 'top-right', 'tl': 'top-left', 'br': 'bottom-right', 'bl': 'bottom-left'}.get(raw_pos, raw_pos)
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    if pos == 'top-right':
        cx, cy = x + w - 4, y + 4
    elif pos == 'bottom-right':
        cx, cy = x + w - 4, y + h - 4
    elif pos == 'top-left':
        cx, cy = x + 4, y + 4
    elif pos == 'bottom-left':
        cx, cy = x + 4, y + h - 4
    elif pos == 'top':
        cx, cy = x + w / 2, y + 4
    elif pos == 'left':
        cx, cy = x + d * 0.7 + 4, y + h / 2
    else:
        cx, cy = def_cx, def_cy
    sz = e.get('iconSize', d)
    return _badge_icon(pid, ic, cx, cy, sz, c, _icon_style(e, ctx['icon_style']),
                       ctx['mau'], ctx['nen'], ctx['nap_icon'], ctx['engine_icons'], ctx['chet'])


def _below_label_pad_b(e, default_size=16):
    """Vertical bottom padding (`padB`) covering a below-label (+ optional `sub`) so bottom arrows start clear of text."""
    if not e.get('text'):
        return 0
    s = e.get('size', default_size)
    th = round((str(e['text']).count('\n') + 1) * s * 1.35)
    pad = 6 + th
    sub = e.get('sub')
    if sub:
        sub_s = max(13, s - 3)
        sub_h = round((str(sub).count('\n') + 1) * sub_s * 1.35)
        pad += 2 + sub_h
    return pad


def m_db(e, ctx):
    """Cylinder data store: 3 stacked rounded discs for `sql`, visual glyphs for search/graph/vector/col/ts/disk,
    and optional integrated brand/vector icon badge."""
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind')
    ry = min(h * (0.22 if kind == 'disk' else 0.14), 14)
    c = e.get('color', 'ink')
    wt = e.get('weight', 2)
    f = e.get('fill', 'soft')
    arc = [[x + w / 2 + (w / 2) * math.cos(math.radians(a)), y + h - ry + ry * math.sin(math.radians(a))]
           for a in range(0, 181, 15)]
    than = [[x + w, y + ry]] + arc + [[x, y + ry]]
    anc = {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}
    out = [{'t': 'line', 'id': f'{pid}~gly~body', 'points': than, 'closed': True, 'fill': f, 'color': c,
            'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': e.get('dashed'), 'smooth': False},
           {'t': 'ellipse', 'id': f'{pid}~gly~lid', 'x': x, 'y': y, 'w': w, 'h': ry * 2, 'color': c, 'fill': f,
            'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': e.get('dashed')},
           anc]
    by0, bh = y + ry * 2, h - ry * 3
    ic_c = ctx['mau_nhan'](e)
    tiers = e.get('tiers') or (3 if kind == 'sql' else 1)
    if tiers >= 2:
        # Three stacked circular discs: clear curved tier dividers across the cylinder
        tw = max(1.5, wt - 0.3)
        for k in range(1, tiers):
            yy = y + ry + (h - 2 * ry) * k / tiers
            out.append({'t': 'line', 'id': f'{pid}~gly~t{k}', 'color': c, 'weight': tw, 'smooth': True,
                        'dashed': e.get('dashed'),
                        'points': [[x + w / 2 + (w / 2) * math.cos(math.radians(a)),
                                    yy + ry * 0.88 * math.sin(math.radians(a))]
                                   for a in range(0, 181, 20)]})
    elif kind in ('col', 'ts', 'search', 'graph', 'vector'):
        out.extend(_gly_db_inner(pid, kind, x, by0, w, bh, ic_c))
    elif kind == 'disk':
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~led', 'x': x + w * 0.72, 'y': y + h - ry - 8,
                    'w': 7, 'h': 7, 'color': c, 'fill': 'node', 'weight': 1, '_no_accent': True})
    elif kind in ('doc', 'kv', 'blob'):
        g = {'doc': '{ }', 'kv': 'k → v', 'blob': '▲ ◆ ●'}[kind]
        out.append(ctx['khung']({'x': x, 'y': by0, 'w': w, 'h': bh, 'text': g, 'size': 15,
                                 'color': e.get('textColor') or ctx['mau_nhan'](e)}))

    d = min(30, max(22, round(min(w, h) * 0.32)))
    out.extend(_place_badge(e, pid, x + w - 4, y + h - ry - 4, d, c, ctx))

    if e.get('text'):
        s = e.get('size', 17)
        sub = e.get('sub')
        lp = e.get('labelPos')
        below = (lp == 'below') if lp in ('below', 'inside') else bool(kind or tiers >= 2)
        if below:
            anc['padB'] = _below_label_pad_b(e, 17)
            tc = e.get('textColor') or c
            out.append({'t': 'text', 'x': x + w / 2, 'y': y + h + 6, 'align': 'center',
                        'text': e['text'], 'size': s, 'color': tc})
            if sub:
                th = round((str(e['text']).count('\n') + 1) * s * 1.35)
                out.append({'t': 'text', 'x': x + w / 2, 'y': y + h + 6 + th + 2, 'align': 'center',
                            'text': sub, 'size': max(13, s - 3), 'color': 'muted'})
        else:
            tc = e.get('textColor') or ctx['mau_nhan'](e)
            if sub:
                out.append(ctx['khung']({'x': x, 'y': by0, 'w': w, 'h': bh * 0.58, 'text': e['text'], 'size': s,
                                         'color': tc}))
                out.append(ctx['khung']({'x': x, 'y': by0 + bh * 0.56, 'w': w, 'h': bh * 0.42, 'text': sub,
                                         'size': max(13, s - 3), 'color': 'muted'}))
            else:
                out.append(ctx['khung']({'x': x, 'y': by0, 'w': w, 'h': bh, 'text': e['text'], 'size': s,
                                         'color': tc}))
    return out


def m_cache(e, ctx):
    """In-memory cache / fast KV store (Redis, Memcached, Dragonfly): layered RAM slab + lightning bolt."""
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    off = 5
    anc = {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}
    out = [
        # Subtle lower memory layer offset gives an unmistakable stacked-RAM silhouette distinct from a plain box
        {'t': 'box', 'id': f'{pid}~gly~ram', 'x': x + 4, 'y': y + off, 'w': w - 4, 'h': h - off,
         'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': max(1, wt - 0.5),
         'dashed': e.get('dashed')},
        {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w - 4, 'h': h - off,
         'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt,
         'dashed': e.get('dashed')},
        anc,
    ]
    raw_pos = str(e.get('iconPos', 'badge')).strip().lower()
    has_left_ic = raw_pos == 'left' and bool(_pick_icon(e))
    d = min(30, max(22, round(min(w, h) * 0.40)))
    show_bolt = e.get('bolt', not has_left_ic)
    if show_bolt:
        bx_bolt = (x + w - 21) if has_left_ic else (x + 8)
        out.extend(_gly_bolt(pid, bx_bolt, y + 7, 13, 18, ctx['mau_nhan'](e)))
    if e.get('text'):
        s = e.get('size', 16)
        sub = e.get('sub')
        if e.get('labelPos') == 'below':
            anc['padB'] = _below_label_pad_b(e, 16)
            out.append({'t': 'text', 'x': x + w / 2, 'y': y + h + 6, 'align': 'center',
                        'text': e['text'], 'size': s, 'color': e.get('textColor') or c})
            if sub:
                th = round((str(e['text']).count('\n') + 1) * s * 1.35)
                out.append({'t': 'text', 'x': x + w / 2, 'y': y + h + 6 + th + 2, 'align': 'center',
                            'text': sub, 'size': max(13, s - 3), 'color': 'muted'})
        else:
            pad_l = (d + 12) if has_left_ic else (20 if show_bolt else 4)
            pad_r = 22 if (has_left_ic and show_bolt) else 8
            lx = x + pad_l
            lw = max(w - pad_l - pad_r, w * 0.55)
            tc = e.get('textColor') or ctx['mau_nhan'](e)
            if sub:
                out.append(ctx['khung']({'x': lx, 'y': y + 2, 'w': lw, 'h': (h - off) * 0.56, 'text': e['text'],
                                         'size': s, 'color': tc}))
                out.append(ctx['khung']({'x': lx, 'y': y + (h - off) * 0.54, 'w': lw, 'h': (h - off) * 0.42,
                                         'text': sub, 'size': max(13, s - 3), 'color': 'muted'}))
            else:
                out.append(ctx['khung']({'x': lx, 'y': y + 2, 'w': lw, 'h': h - off - 4, 'text': e['text'],
                                         'size': s, 'color': tc}))
    out.extend(_place_badge(e, pid, x + w - 4, y + 4, d, c, ctx))
    return out


def m_bucket(e, ctx):
    """Object / Blob Storage bucket (S3, GCS, MinIO, R2): tapered trapezoid bucket distinct from DB cylinder."""
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    ry = min(h * 0.14, 12)
    taper = w * 0.15
    bw = w - 2 * taper
    arc = [[x + w / 2 + (bw / 2) * math.cos(math.radians(a)), y + h - ry + ry * 0.85 * math.sin(math.radians(a))]
           for a in range(0, 181, 15)]
    than = [[x + w, y + ry]] + arc + [[x, y + ry]]
    out = [
        {'t': 'line', 'id': f'{pid}~gly~body', 'points': than, 'closed': True, 'smooth': False,
         'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': e.get('dashed')},
        {'t': 'ellipse', 'id': f'{pid}~gly~lid', 'x': x, 'y': y, 'w': w, 'h': ry * 2,
         'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': e.get('dashed')},
        # Inner rim band emphasizes bucket shape
        {'t': 'line', 'id': f'{pid}~gly~rim', 'color': c, 'weight': 1, 'smooth': True,
         'points': [[x + w / 2 + (w * 0.47) * math.cos(math.radians(a)),
                     y + ry + 9 + ry * 0.72 * math.sin(math.radians(a))]
                    for a in range(10, 171, 20)]},
        {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h},
    ]
    anc = out[-1]
    d = min(30, max(22, round(min(w, h) * 0.34)))
    out.extend(_place_badge(e, pid, x + w - taper + 2, y + h - ry - 4, d, c, ctx))
    if e.get('text'):
        s = e.get('size', 16)
        sub = e.get('sub')
        if e.get('labelPos') == 'inside':
            tc = e.get('textColor') or ctx['mau_nhan'](e)
            bh = h - ry * 3 - 4
            if sub:
                out.append(ctx['khung']({'x': x + taper, 'y': y + ry * 2 + 2, 'w': bw, 'h': bh * 0.58,
                                         'text': e['text'], 'size': s, 'color': tc}))
                out.append(ctx['khung']({'x': x + taper, 'y': y + ry * 2 + 2 + bh * 0.56, 'w': bw, 'h': bh * 0.42,
                                         'text': sub, 'size': max(13, s - 3), 'color': 'muted'}))
            else:
                out.append(ctx['khung']({'x': x + taper, 'y': y + ry * 2 + 4, 'w': bw, 'h': bh,
                                         'text': e['text'], 'size': s, 'color': tc}))
        else:
            anc['padB'] = _below_label_pad_b(e, 16)
            out.append({'t': 'text', 'x': x + w / 2, 'y': y + h + 6, 'align': 'center',
                        'text': e['text'], 'size': s, 'color': e.get('textColor') or c})
            if sub:
                th = round((str(e['text']).count('\n') + 1) * s * 1.35)
                out.append({'t': 'text', 'x': x + w / 2, 'y': y + h + 6 + th + 2, 'align': 'center',
                            'text': sub, 'size': max(13, s - 3), 'color': 'muted'})
    return out


def m_queue(e, ctx):
    """EIP open-ended horizontal message channel: FIFO queue, Pub/Sub fan-out, or Dead Letter Queue (DLQ)."""
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'fifo')
    c = e.get('color', 'err' if kind == 'dlq' else 'ink')
    dashed = e.get('dashed', kind == 'dlq')
    wt = e.get('weight', 2)
    f = e.get('fill', 'err' if kind == 'dlq' else 'soft')
    out = [
        # Soft background channel band (ghost border) + open-ended top/bottom horizontal rails (EIP standard)
        {'t': 'box', 'id': f'{pid}~gly~bg', 'x': x, 'y': y, 'w': w, 'h': h, 'ghost': True, 'fill': f,
         'fillStyle': e.get('fillStyle', 'solid'), '_body': True},
        {'t': 'line', 'id': f'{pid}~gly~top', 'points': [[x, y], [x + w, y]], 'color': c, 'weight': wt, 'dashed': dashed},
        {'t': 'line', 'id': f'{pid}~gly~bot', 'points': [[x, y + h], [x + w, y + h]], 'color': c, 'weight': wt, 'dashed': dashed},
        # Subtle short end brackets so entry/exit stay visibly open without closing into a plain box
        {'t': 'line', 'id': f'{pid}~gly~l1', 'points': [[x, y], [x, y + 7]], 'color': c, 'weight': wt, 'dashed': dashed},
        {'t': 'line', 'id': f'{pid}~gly~l2', 'points': [[x, y + h - 7], [x, y + h]], 'color': c, 'weight': wt, 'dashed': dashed},
        {'t': 'line', 'id': f'{pid}~gly~r1', 'points': [[x + w, y], [x + w, y + 7]], 'color': c, 'weight': wt, 'dashed': dashed},
        {'t': 'line', 'id': f'{pid}~gly~r2', 'points': [[x + w, y + h - 7], [x + w, y + h]], 'color': c, 'weight': wt, 'dashed': dashed},
        {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h},
    ]
    items = e.get('items')
    if items is None:
        items = [{}] * e.get('n', 3 if kind == 'dlq' else 4)
    mw_req, pad = e.get('mw', 20), 10
    right_res = 18 if kind in ('pubsub', 'dlq') else 0
    n_items = len(items)
    if n_items > 0:
        max_mw = (w - 2 * pad - right_res - max(0, n_items - 1) * 6) / n_items
        mw = max(4, min(mw_req, max_mw))
    else:
        mw = mw_req
    tot = n_items * (mw + 6) - 6 if n_items else 0
    sx = x + w - pad - tot - right_res
    sz = e.get('size', 16)
    lab_above = bool(e.get('text')) and (e.get('labelPos') == 'above' or sx - x < ctx['rong_chu'](e['text'], sz) + 14)
    if lab_above or not e.get('text'):
        # Centre queued message slots across the channel when no label sits inside on the left
        avail = w - right_res
        sx = x + max(pad, (avail - tot) / 2)
    for i, it in enumerate(items):
        if it is None:
            continue
        ic = it.get('color', c) if isinstance(it, dict) else it
        out.append({'t': 'box', 'id': f'{pid}~gly~m{i}', 'x': sx + i * (mw + 6), 'y': y + 8, 'w': mw, 'h': h - 16,
                    'color': ic, 'fill': ic if ic in ctx['accent'] else 'soft', 'fillStyle': 'hachure',
                    'sharp': True, 'weight': 1, 'text': it.get('text') if isinstance(it, dict) else None, 'size': 15})
    if kind == 'pubsub':
        # 1->3 broadcast fan-out bars at right mouth
        mx, my = x + w - 16, y + h / 2
        for k, dy in enumerate((-10, 0, 10)):
            out.append({'t': 'line', 'id': f'{pid}~gly~ps{k}', 'points': [[mx, my], [mx + 12, my + dy]],
                        'color': c, 'weight': 1.5})
    elif kind == 'dlq':
        mx, my = x + w - 16, y + h / 2 - 6
        out.append({'t': 'line', 'id': f'{pid}~gly~x1', 'points': [[mx, my], [mx + 10, my + 10]], 'color': c, 'weight': 2})
        out.append({'t': 'line', 'id': f'{pid}~gly~x2', 'points': [[mx + 10, my], [mx, my + 10]], 'color': c, 'weight': 2})

    d = min(28, max(22, round(h * 0.56)))
    out.extend(_place_badge(e, pid, x + w - 2, y + h + 2, d, c, ctx))

    if e.get('text'):
        if lab_above:
            n_lines = str(e['text']).count('\n') + 1
            out.append({'t': 'text', 'x': x + 4, 'y': y - round(n_lines * sz * 1.35) - 6,
                        'text': e['text'], 'size': sz, 'color': e.get('textColor') or c})
        else:
            out.append(ctx['khung']({'x': x + 4, 'y': y, 'w': sx - x - 8, 'h': h, 'text': e['text'],
                                     'size': sz, 'color': e.get('textColor') or ctx['mau_nhan'](e)}))
    return out


def m_pipe(e, ctx):
    """Horizontal cylinder pipe: event stream, log, Kafka/Kinesis/Pulsar topic with optional brand icon."""
    x, y, w, h, c = e['x'], e['y'], e['w'], e['h'], e.get('color', 'ink')
    pid = e['id']
    rx = min(w * 0.08, 14)
    f = e.get('fill', 'soft')

    def cung(cx, a0, a1):
        return [[cx + rx * math.cos(math.radians(a)), y + h / 2 + (h / 2) * math.sin(math.radians(a))]
                for a in range(a0, a1 + 1, 15)]

    than = [[x + rx, y]] + [[x + w - rx, y]] + cung(x + w - rx, -90, 90) + [[x + rx, y + h]] + cung(x + rx, 90, 270)
    out = [{'t': 'line', 'id': f'{pid}~gly~body', 'points': than, 'closed': True, 'smooth': False, 'color': c, 'fill': f,
            'dashed': e.get('dashed'), 'weight': e.get('weight', 2)},
           {'t': 'ellipse', 'id': f'{pid}~gly~cap', 'x': x, 'y': y, 'w': rx * 2, 'h': h, 'color': c, 'fill': f,
            'dashed': e.get('dashed'), 'weight': e.get('weight', 2)},
           {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    n = e.get('segments', 0)
    for k in range(1, n):
        xx = x + rx + (w - 2 * rx) * k / n
        out.append({'t': 'line', 'id': f'{pid}~gly~s{k}', 'color': c, 'weight': 1.2, 'smooth': True,
                    'points': cung(xx, -90, 90)})

    d = min(28, max(22, round(h * 0.54)))
    # Bottom-right badge never collides with above-label or left/right stream arrows
    out.extend(_place_badge(e, pid, x + w - 4, y + h - 2, d, c, ctx))

    if e.get('text'):
        s = e.get('size', 16)
        if n or e.get('labelPos') == 'above':
            n_lines = str(e['text']).count('\n') + 1
            out.append({'t': 'text', 'x': x + 4, 'y': y - round(n_lines * s * 1.35) - 6,
                        'text': e['text'], 'size': s, 'color': e.get('textColor') or c})
        else:
            out.append(ctx['khung']({'x': x + rx * 2, 'y': y, 'w': w - rx * 3, 'h': h, 'text': e['text'], 'size': s,
                                     'color': e.get('textColor') or ctx['mau_nhan'](e)}))
    return out


def m_gateway(e, ctx):
    """Edge, routing, security & resilience gates:
      - `lb`:        Hexagon router with 1->3 diverging fan-out arrows
      - `gateway`:   Tall narrow double-bar portal gate
      - `waf`/`auth`:Shield crest (with keyhole/padlock cue for `auth`)
      - `dns`:       Globe with meridian & equator arcs
      - `mesh`:      Compact sidecar hexagon
      - `ratelimit`: Vertical gate with throttle bar gauge
      - `breaker`:   Electrical switch / circuit breaker symbol
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'lb' if e.get('t') == 'lb' else 'gateway')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    cx, cy = x + w / 2, y + h / 2
    gc = ctx['mau_nhan'](e)
    inside_label = False

    if kind in ('lb', 'mesh'):
        dx = min(w * 0.24, 20)
        pts = [[x + dx, y], [x + w - dx, y], [x + w, cy], [x + w - dx, y + h], [x + dx, y + h], [x, cy]]
        out.append({'t': 'line', 'id': f'{pid}~gly~hex', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        if kind == 'lb':
            # Crisp 1->3 traffic fan-out routing symbol inside the hexagon
            sx, ex = x + w * 0.24, x + w * 0.74
            mx = x + w * 0.46
            sp = min(h * 0.24, 16)
            out.append({'t': 'line', 'id': f'{pid}~gly~lb0', 'points': [[sx, cy], [mx, cy]], 'color': gc, 'weight': 2})
            for k, dy in enumerate((-sp, 0, sp)):
                out.append({'t': 'line', 'id': f'{pid}~gly~lb{k+1}',
                            'points': [[mx, cy], [ex, cy + dy]], 'color': gc, 'weight': 1.8})
                # Tiny directional arrowhead chevrons on right tips
                out.append({'t': 'line', 'id': f'{pid}~gly~lba{k}',
                            'points': [[ex - 5, cy + dy - 3], [ex, cy + dy], [ex - 5, cy + dy + 3]],
                            'color': gc, 'weight': 1.5})
        else:
            # Sidecar mesh dashed inner triangle/ring
            r = min(w, h) * 0.22
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~ms', 'x': cx - r, 'y': cy - r, 'w': r * 2, 'h': r * 2,
                        'color': gc, 'dashed': True, 'weight': 1.5})
            inside_label = e.get('labelPos') == 'inside'

    elif kind in ('waf', 'auth'):
        # Classic security shield polygon
        pts = [[x + w * 0.5, y], [x + w, y + h * 0.16], [x + w * 0.92, y + h * 0.58],
               [x + w * 0.5, y + h], [x + w * 0.08, y + h * 0.58], [x, y + h * 0.16]]
        out.append({'t': 'line', 'id': f'{pid}~gly~sh', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        if kind == 'auth':
            out.extend(_gly_lock(pid, cx - 10, cy - 12, 20, gc))
        else:
            # Brick/firewall cross bars inside shield
            out.append({'t': 'line', 'id': f'{pid}~gly~wf1', 'points': [[cx, y + h * 0.16], [cx, y + h * 0.78]],
                        'color': gc, 'weight': 1.2})
            out.append({'t': 'line', 'id': f'{pid}~gly~wf2', 'points': [[x + w * 0.22, cy - 2], [x + w * 0.78, cy - 2]],
                        'color': gc, 'weight': 1.2})

    elif kind == 'dns':
        # Globe circle with vertical meridian and horizontal equator arcs
        d_g = min(w, h)
        gx, gy = cx - d_g / 2, cy - d_g / 2
        out[0].update(x=gx, y=gy, w=d_g, h=d_g, shape='ellipse')
        out.append({'t': 'ellipse', 'id': f'{pid}~body', 'x': gx, 'y': gy, 'w': d_g, 'h': d_g,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~gl1', 'x': cx - d_g * 0.24, 'y': gy, 'w': d_g * 0.48, 'h': d_g,
                    'color': c, 'weight': 1.2})
        out.append({'t': 'line', 'id': f'{pid}~gly~gl2', 'points': [[gx + 3, cy], [gx + d_g - 3, cy]],
                    'color': c, 'weight': 1.2})

    elif kind == 'ratelimit':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        # 3 ascending throttle bars + cap line
        bw = max(6, min(10, w * 0.14))
        gap = 5
        sx = cx - (3 * bw + 2 * gap) / 2
        by = y + h * 0.76
        for k, frac in enumerate((0.28, 0.46, 0.62)):
            bh_k = h * frac
            out.append({'t': 'box', 'id': f'{pid}~gly~rl{k}', 'x': sx + k * (bw + gap), 'y': by - bh_k,
                        'w': bw, 'h': bh_k, 'color': c, 'fill': _safe_fill(c, 'soft') if k == 2 else 'soft',
                        'sharp': True, 'weight': 1.2})
        out.append({'t': 'line', 'id': f'{pid}~gly~rll', 'points': [[x + 10, y + h * 0.20], [x + w - 10, y + h * 0.20]],
                    'color': 'err', 'dashed': True, 'weight': 1.5, '_no_accent': True})

    elif kind == 'breaker':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        # Electrical switch symbol: two terminals + hinged contact arm
        lx, rx = x + w * 0.26, x + w * 0.74
        out.append({'t': 'line', 'id': f'{pid}~gly~b0', 'points': [[x + 8, cy], [lx, cy]], 'color': c, 'weight': 1.8})
        out.append({'t': 'line', 'id': f'{pid}~gly~b1', 'points': [[rx, cy], [x + w - 8, cy]], 'color': c, 'weight': 1.8})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~b2', 'x': lx - 4, 'y': cy - 4, 'w': 8, 'h': 8, 'color': c, 'fill': 'soft', 'weight': 1.5})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~b3', 'x': rx - 4, 'y': cy - 4, 'w': 8, 'h': 8, 'color': c, 'fill': 'soft', 'weight': 1.5})
        out.append({'t': 'line', 'id': f'{pid}~gly~b4', 'points': [[lx + 3, cy - 2], [rx - 2, cy - min(16, h * 0.28)]],
                    'color': c, 'weight': 2})

    else:
        # `gateway`: tall narrow gatekeeper portal with distinct double portal bars top & bottom
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'line', 'id': f'{pid}~gly~gt', 'points': [[x + 8, y + 10], [x + w - 8, y + 10]],
                    'color': c, 'weight': 1.5})
        out.append({'t': 'line', 'id': f'{pid}~gly~gb', 'points': [[x + 8, y + h - 10], [x + w - 8, y + h - 10]],
                    'color': c, 'weight': 1.5})
        inside_label = e.get('labelPos') != 'below'

    d = min(28, max(22, round(min(w, h) * 0.34)))
    if kind in ('waf', 'auth'):
        badge_cx, badge_cy = x + w * 0.84, y + h * 0.66
    elif kind in ('lb', 'mesh'):
        badge_cx, badge_cy = x + w - 8, y + h * 0.20
    elif kind == 'dns':
        badge_cx, badge_cy = x + w - 8, y + h - 8
    else:
        badge_cx, badge_cy = x + w - 4, y + 4
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))

    if e.get('text'):
        s = e.get('size', 16)
        sub = e.get('sub')
        if inside_label:
            tc = e.get('textColor') or ctx['mau_nhan'](e)
            if sub:
                ih = h - 24
                out.append(ctx['khung']({'x': x + 4, 'y': y + 12, 'w': w - 8, 'h': ih * 0.58,
                                         'text': e['text'], 'size': s, 'color': tc}))
                out.append(ctx['khung']({'x': x + 4, 'y': y + 12 + ih * 0.56, 'w': w - 8, 'h': ih * 0.42,
                                         'text': sub, 'size': max(13, s - 3), 'color': 'muted'}))
            else:
                out.append(ctx['khung']({'x': x + 4, 'y': y + 12, 'w': w - 8, 'h': h - 24,
                                         'text': e['text'], 'size': s, 'color': tc}))
        else:
            out[0]['padB'] = _below_label_pad_b(e, 16)
            out.append({'t': 'text', 'x': cx, 'y': y + h + 6, 'align': 'center',
                        'text': e['text'], 'size': s, 'color': e.get('textColor') or c})
            if sub:
                th = round((str(e['text']).count('\n') + 1) * s * 1.35)
                out.append({'t': 'text', 'x': cx, 'y': y + h + 6 + th + 2, 'align': 'center',
                            'text': sub, 'size': max(13, s - 3), 'color': 'muted'})
    return out


def m_service(e, ctx):
    """Compute / microservice / serverless / worker / cron / container / cdc / lock / vault / etl / tool.

    If `replicas > 1`, delegates to stacked instances while preserving icon badge.
    """
    reps = e.get('replicas')
    if reps and reps > 1:
        st = dict(e, t='stack', n=min(int(reps), 4))
        st.pop('replicas', None)
        return ctx['m_stack'](st)

    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'api')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    out = []

    if kind == 'fn':
        # Chamfered-corner octagon for Serverless Functions (Lambda / Cloud Run / Workers)
        k = min(14, w * 0.16, h * 0.25)
        pts = [[x + k, y], [x + w - k, y], [x + w, y + k], [x + w, y + h - k],
               [x + w - k, y + h], [x + k, y + h], [x, y + h - k], [x, y + k]]
        out.append({'t': 'line', 'id': f'{pid}~gly~fn', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
        out.extend(_gly_bolt(pid, x + 9, y + 8, 11, 16, c))
    elif kind == 'etl':
        # Slightly angled pipeline/transform block (chevron right tip)
        tip = min(14, w * 0.14)
        pts = [[x, y], [x + w - tip, y], [x + w, y + h / 2], [x + w - tip, y + h], [x, y + h]]
        out.append({'t': 'line', 'id': f'{pid}~gly~etl', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
    else:
        out.append({'t': 'box', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt,
                    'dashed': dashed, 'sharp': e.get('sharp')})
        if kind == 'worker':
            out.extend(_gly_gear(pid, x + 8, y + 8, 14, c))
        elif kind == 'cron':
            out.extend(_gly_clock(pid, x + 8, y + 8, 15, c))
        elif kind == 'container':
            for k in range(3):
                xx = x + 9 + k * 5
                out.append({'t': 'line', 'id': f'{pid}~gly~ct{k}', 'points': [[xx, y + 10], [xx, y + h - 10]],
                            'color': 'line', 'weight': 1.2})
        elif kind in ('lock', 'vault'):
            out.extend(_gly_lock(pid, x + 8, y + 7, 16, c))
        elif kind == 'cdc':
            out.append({'t': 'line', 'id': f'{pid}~gly~cdc',
                        'points': [[x + 8, y + 15], [x + 20, y + 15], [x + 16, y + 11], [x + 20, y + 15], [x + 16, y + 19]],
                        'color': c, 'weight': 1.5})
        elif kind == 'tool':
            out.append({'t': 'line', 'id': f'{pid}~gly~tl0', 'points': [[x + 10, y + 10], [x + 10, y + 16]], 'color': c, 'weight': 1.5})
            out.append({'t': 'line', 'id': f'{pid}~gly~tl1', 'points': [[x + 16, y + 10], [x + 16, y + 16]], 'color': c, 'weight': 1.5})
            out.append({'t': 'box', 'id': f'{pid}~gly~tl2', 'x': x + 8, 'y': y + 15, 'w': 10, 'h': 7, 'color': c, 'weight': 1.5})

    has_left_gly = kind in ('fn', 'worker', 'cron', 'container', 'lock', 'vault', 'cdc', 'tool')
    pos = str(e.get('iconPos', 'badge')).strip().lower()
    pos = {'tr': 'top-right', 'tl': 'top-left', 'br': 'bottom-right', 'bl': 'bottom-left'}.get(pos, pos)
    d = min(28, max(22, round(h * 0.44)))
    if _pick_icon(e):
        out.extend(_place_badge(e, pid, x + w - 4, y + 4, d, c, ctx))

    txt = e.get('text', '')
    sub = e.get('sub')
    s = e.get('size', 17)
    tc = e.get('textColor') or ctx['mau_nhan'](e)
    pad_l = (d + 12) if (pos == 'left' and _pick_icon(e)) else (22 if has_left_gly else 6)
    pad_r = 16 if kind == 'etl' else 6
    tx, tw = x + pad_l, max(w - pad_l - pad_r, w * 0.6)
    if txt and sub:
        out.append(ctx['khung']({'x': tx, 'y': y + 4, 'w': tw, 'h': h * 0.56, 'text': txt, 'size': s, 'color': tc}))
        out.append(ctx['khung']({'x': tx, 'y': y + h * 0.54, 'w': tw, 'h': h * 0.40, 'text': sub,
                                 'size': max(13, s - 3), 'color': 'muted'}))
    elif txt:
        out.append(ctx['khung']({'x': tx, 'y': y + 2, 'w': tw, 'h': h - 4, 'text': txt, 'size': s, 'color': tc}))
    return out


def m_window_plus(e, ctx):
    """Client UI surfaces: `browser` (3 dots + bar), `mobile` (phone notch + home bar),
    `terminal` (CLI `>_`), `iot` (microchip with pins on 4 sides)."""
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'browser')
    c = e.get('color', 'ink')
    f = e.get('fill')
    fs = e.get('fillStyle', 'solid')
    dashed = e.get('dashed')
    wt = e.get('weight', 2)
    out = []

    if kind == 'mobile':
        out.append({'t': 'box', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'color': c, 'fill': f,
                    'fillStyle': fs, 'dashed': dashed, 'weight': wt})
        # Top speaker notch + bottom home indicator bar
        nw = min(24, w * 0.34)
        out.append({'t': 'line', 'id': f'{pid}~gly~mb0', 'points': [[x + (w - nw) / 2, y + 10], [x + (w + nw) / 2, y + 10]],
                    'color': c, 'weight': 2})
        hw = min(28, w * 0.38)
        out.append({'t': 'line', 'id': f'{pid}~gly~mb1', 'points': [[x + (w - hw) / 2, y + h - 9], [x + (w + hw) / 2, y + h - 9]],
                    'color': c, 'weight': 2})
        if e.get('text'):
            out.append(ctx['khung']({'x': x + 4, 'y': y + 16, 'w': w - 8, 'h': h - 30, 'text': e['text'],
                                     'size': e.get('size', 15), 'color': e.get('textColor') or ctx['mau_nhan'](e, None)}))
    elif kind == 'terminal':
        tf = f if f is not None else 'code'
        is_dark_term = (tf == 'code')
        gc = 'code-fg' if is_dark_term else c
        out.append({'t': 'box', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'color': c, 'fill': tf,
                    'fillStyle': fs, 'dashed': dashed, 'weight': wt})
        out.append({'t': 'line', 'id': f'{pid}~gly~tm0', 'points': [[x, y + 22], [x + w, y + 22]], 'color': gc, 'weight': 1})
        out.append({'t': 'line', 'id': f'{pid}~gly~tm1', 'points': [[x + 10, y + 6], [x + 16, y + 11], [x + 10, y + 16]],
                    'color': gc, 'weight': 1.5})
        out.append({'t': 'line', 'id': f'{pid}~gly~tm2', 'points': [[x + 19, y + 16], [x + 27, y + 16]],
                    'color': gc, 'weight': 1.5})
        if e.get('title'):
            out.append({'t': 'text', 'id': f'{pid}.title', 'x': x + 34, 'y': y + 2, 'text': e['title'],
                        'size': 14, 'color': 'code-fg' if is_dark_term else 'muted'})
        if e.get('text'):
            tc = e.get('textColor') or ('code-fg' if is_dark_term else ctx['mau_nhan'](e))
            out.append(ctx['khung']({'x': x + 4, 'y': y + 24, 'w': w - 8, 'h': h - 26, 'text': e['text'],
                                     'size': e.get('size', 15), 'color': tc}))
    elif kind == 'laptop':
        # Crisp laptop screen bezel + slanted trapezoid keyboard deck
        scr_h = round(h * 0.72, 2)
        ins = max(8.0, w * 0.08)
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': round(x + ins, 2), 'y': y, 'w': round(w - 2 * ins, 2), 'h': scr_h,
                    'color': c, 'fill': f or 'soft', 'fillStyle': fs, 'dashed': dashed, 'weight': wt})
        base_pts = [[round(x + ins, 2), round(y + scr_h, 2)], [round(x + w - ins, 2), round(y + scr_h, 2)],
                    [round(x + w, 2), round(y + h, 2)], [round(x, 2), round(y + h, 2)]]
        out.append({'t': 'line', 'id': f'{pid}~gly~kbd', 'points': base_pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': 'soft', 'weight': wt, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~tp', 'points': [[round(x + w * 0.40, 2), round(y + h - 5, 2)],
                    [round(x + w * 0.60, 2), round(y + h - 5, 2)]], 'color': c, 'weight': 1.4, '_no_accent': True})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
        if e.get('text'):
            out.append(ctx['khung']({'x': round(x + ins + 4, 2), 'y': round(y + 4, 2), 'w': round(w - 2 * ins - 8, 2),
                                     'h': round(scr_h - 8, 2), 'text': e['text'],
                                     'size': e.get('size', 15), 'color': e.get('textColor') or ctx['mau_nhan'](e, None)}))
    elif kind == 'tablet':
        # Wide rounded tablet bezel + right side home dot
        out.append({'t': 'box', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'color': c, 'fill': f or 'soft',
                    'fillStyle': fs, 'dashed': dashed, 'weight': wt})
        out.append({'t': 'line', 'id': f'{pid}~gly~tb0', 'points': [[round(x + w - 14, 2), round(y + 4, 2)], [round(x + w - 14, 2), round(y + h - 4, 2)]],
                    'color': c, 'weight': 1.0, 'opacity': 55, '_no_accent': True})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~tb1', 'x': round(x + w - 10, 2), 'y': round(y + h * 0.5 - 3, 2),
                    'w': 6, 'h': 6, 'color': c, 'weight': 1.2, '_no_accent': True})
        if e.get('text'):
            out.append(ctx['khung']({'x': x + 6, 'y': y + 6, 'w': w - 22, 'h': h - 12, 'text': e['text'],
                                     'size': e.get('size', 15), 'color': e.get('textColor') or ctx['mau_nhan'](e, None)}))
    elif kind == 'desktop':
        # Desktop monitor + central neck + stand base
        scr_h = round(h * 0.76, 2)
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': scr_h,
                    'color': c, 'fill': f or 'soft', 'fillStyle': fs, 'dashed': dashed, 'weight': wt})
        cx_m = x + w * 0.5
        out.append({'t': 'line', 'id': f'{pid}~gly~dnk', 'points': [[round(cx_m, 2), round(y + scr_h, 2)], [round(cx_m, 2), round(y + h - 2, 2)]],
                    'color': c, 'weight': wt + 0.5, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~dbs', 'points': [[round(cx_m - w * 0.24, 2), round(y + h - 2, 2)], [round(cx_m + w * 0.24, 2), round(y + h - 2, 2)]],
                    'color': c, 'weight': wt + 0.5, '_no_accent': True})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
        if e.get('text'):
            out.append(ctx['khung']({'x': x + 6, 'y': y + 6, 'w': w - 12, 'h': scr_h - 12, 'text': e['text'],
                                     'size': e.get('size', 15), 'color': e.get('textColor') or ctx['mau_nhan'](e, None)}))
    elif kind == 'iot':
        pin = 7
        bx, by, bw, bh = x + pin, y + pin, w - 2 * pin, h - 2 * pin
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                    'color': c, 'fill': f or 'soft', 'fillStyle': fs, 'dashed': dashed, 'sharp': True, 'weight': wt})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
        for k in (0.25, 0.5, 0.75):
            out.append({'t': 'line', 'id': f'{pid}~gly~pt{k}', 'points': [[bx + bw * k, y], [bx + bw * k, by]], 'color': c, 'weight': 1.5})
            out.append({'t': 'line', 'id': f'{pid}~gly~pb{k}', 'points': [[bx + bw * k, by + bh], [bx + bw * k, y + h]], 'color': c, 'weight': 1.5})
            out.append({'t': 'line', 'id': f'{pid}~gly~pl{k}', 'points': [[x, by + bh * k], [bx, by + bh * k]], 'color': c, 'weight': 1.5})
            out.append({'t': 'line', 'id': f'{pid}~gly~pr{k}', 'points': [[bx + bw, by + bh * k], [x + w, by + bh * k]], 'color': c, 'weight': 1.5})
        if e.get('text'):
            out.append(ctx['khung']({'x': bx + 4, 'y': by + 4, 'w': bw - 8, 'h': bh - 8, 'text': e['text'],
                                     'size': e.get('size', 15), 'color': e.get('textColor') or ctx['mau_nhan'](e)}))
    else:
        # Classic browser window (preserves exact existing behavior)
        out.append({'t': 'box', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'color': c, 'fill': f,
                    'fillStyle': fs, 'dashed': dashed, 'weight': wt})
        out.append({'t': 'line', 'id': f'{pid}~gly~bar', 'points': [[x, y + 24], [x + w, y + 24]], 'color': c, 'weight': 1})
        for i in range(3):
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~d{i}', 'x': x + 10 + i * 14, 'y': y + 8, 'w': 8, 'h': 8,
                        'color': c, 'weight': 1})
        if e.get('title'):
            out.append({'t': 'text', 'id': f'{pid}.title', 'x': x + 60, 'y': y + 3, 'text': e['title'],
                        'size': 15, 'color': 'muted'})
        if e.get('text'):
            out.append(ctx['khung']({'x': x, 'y': y + 24, 'w': w, 'h': h - 24, 'text': e['text'],
                                     'size': e.get('size', 16), 'color': e.get('textColor') or ctx['mau_nhan'](e, None)}))

    if _pick_icon(e):
        d = min(26, max(20, round(min(w, h) * 0.30)))
        out.extend(_place_badge(e, pid, x + w - 4, y + h - 4, d, c, ctx))
    return out


def m_monitor(e, ctx):
    """Observability & telemetry screen: `metrics` (bars), `logs` (lines), `trace` (waterfall), `alert` (bell)."""
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'metrics')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    out = [
        {'t': 'box', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'color': c, 'fill': f,
         'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': e.get('dashed')},
    ]
    gx, gy = x + 10, y + 10
    if kind == 'metrics':
        # 3 ascending mini bar strokes
        for k, bh_k in enumerate((8, 14, 19)):
            out.append({'t': 'box', 'id': f'{pid}~gly~mt{k}', 'x': gx + k * 7, 'y': gy + 19 - bh_k,
                        'w': 5, 'h': bh_k, 'color': c, 'fill': _safe_fill(c, 'soft') if k == 2 else 'soft',
                        'sharp': True, 'weight': 1})
    elif kind == 'logs':
        for k, lw_k in enumerate((18, 22, 14)):
            out.append({'t': 'line', 'id': f'{pid}~gly~lg{k}',
                        'points': [[gx, gy + 4 + k * 6], [gx + lw_k, gy + 4 + k * 6]], 'color': c, 'weight': 1.5})
    elif kind == 'trace':
        # 3 staggered horizontal waterfall spans
        for k, (sx_k, lw_k) in enumerate(((0, 14), (6, 12), (12, 10))):
            out.append({'t': 'line', 'id': f'{pid}~gly~tr{k}',
                        'points': [[gx + sx_k, gy + 4 + k * 6], [gx + sx_k + lw_k, gy + 4 + k * 6]],
                        'color': c, 'weight': 2.5})
    elif kind == 'alert':
        # Compact warning triangle
        out.append({'t': 'line', 'id': f'{pid}~gly~al0',
                    'points': [[gx + 10, gy], [gx + 20, gy + 18], [gx, gy + 18]],
                    'closed': True, 'smooth': False, 'color': c, 'weight': 1.5})
        out.append({'t': 'line', 'id': f'{pid}~gly~al1',
                    'points': [[gx + 10, gy + 6], [gx + 10, gy + 13]], 'color': c, 'weight': 1.5})

    if _pick_icon(e):
        d = min(28, max(22, round(h * 0.44)))
        out.extend(_place_badge(e, pid, x + w - 4, y + 4, d, c, ctx))
    if e.get('text'):
        s = e.get('size', 16)
        sub = e.get('sub')
        tc = e.get('textColor') or ctx['mau_nhan'](e)
        tx, tw = x + 32, max(w - 40, w * 0.62)
        if sub:
            out.append(ctx['khung']({'x': tx, 'y': y + 2, 'w': tw, 'h': h * 0.56,
                                     'text': e['text'], 'size': s, 'color': tc}))
            out.append(ctx['khung']({'x': tx, 'y': y + h * 0.54, 'w': tw, 'h': h * 0.40,
                                     'text': sub, 'size': max(13, s - 3), 'color': 'muted'}))
        else:
            out.append(ctx['khung']({'x': tx, 'y': y + 2, 'w': tw, 'h': h - 4,
                                     'text': e['text'], 'size': s, 'color': tc}))
    return out


def m_ai(e, ctx):
    """AI / ML / RAG / Agentic block: `llm`, `agent`, `embed`, `guardrail`, plus v7 bespoke silhouettes
    `core` (Transformer stack), `loop` (ReAct orbit), `tensor` (3D tensor cube), `mcp` (protocol plug),
    `chunker` (RAG doc split), `eval` (eval scorecard)."""
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'llm')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    sf = _safe_fill(c, 'cyan')

    if kind == 'tensor':
        # 3D stacked matrix tensor cube [B, T, D]
        dx, dy = min(16.0, w * 0.16), min(14.0, h * 0.18)
        fw, fh = w - dx, h - dy
        out = [
            {'t': 'box', 'id': f'{pid}~gly~ts2', 'x': round(x + dx, 2), 'y': round(y, 2), 'w': round(fw, 2), 'h': round(fh, 2),
             'sharp': True, 'color': c, 'fill': 'soft', 'weight': 1.3, 'opacity': 75, '_no_accent': True},
            {'t': 'box', 'id': f'{pid}~gly~ts1', 'x': round(x + dx * 0.5, 2), 'y': round(y + dy * 0.5, 2), 'w': round(fw, 2), 'h': round(fh, 2),
             'sharp': True, 'color': c, 'fill': f, 'weight': 1.5, 'opacity': 88, '_no_accent': True},
            {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': round(y + dy, 2), 'w': round(fw, 2), 'h': round(fh, 2),
             'sharp': True, 'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': e.get('dashed')},
            {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h},
        ]
        # Subtle 3x2 tensor grid accents in top-left corner of front slice
        for r in range(2):
            for col_i in range(3):
                out.append({'t': 'box', 'id': f'{pid}~gly~tg{r}{col_i}',
                            'x': round(x + 7 + col_i * 7, 2), 'y': round(y + dy + 7 + r * 7, 2),
                            'w': 5, 'h': 5, 'sharp': True, 'rough': 0, 'color': c,
                            'fill': sf if (r + col_i) % 2 == 0 else 'soft', 'weight': 0.9, '_no_accent': True})
        if e.get('text'):
            tc = e.get('textColor') or ctx['mau_nhan'](e)
            out.append(ctx['khung']({'x': round(x + 28, 2), 'y': round(y + dy + 4, 2), 'w': round(fw - 34, 2), 'h': round(fh - 8, 2),
                                     'text': e['text'], 'size': e.get('size', 15), 'color': tc}))
        return out

    out = [
        {'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h, 'color': c, 'fill': f,
         'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': e.get('dashed')},
        {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h},
    ]
    if kind == 'embed':
        for k in range(3):
            out.append({'t': 'box', 'id': f'{pid}~gly~em{k}', 'x': x + 8 + k * 7, 'y': y + 10,
                        'w': 6, 'h': 12, 'color': c, 'fill': sf if k == 1 else 'soft', 'sharp': True,
                        'weight': 1, '_no_accent': True})
    elif kind == 'guardrail':
        gx, gy = x + 9, y + 8
        out.append({'t': 'line', 'id': f'{pid}~gly~gr',
                    'points': [[gx + 8, gy], [gx + 16, gy + 4], [gx + 14, gy + 13], [gx + 8, gy + 18],
                               [gx + 2, gy + 13], [gx, gy + 4]],
                    'closed': True, 'smooth': False, 'color': c, 'fill': sf, 'weight': 1.5, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~grc',
                    'points': [[gx + 5, gy + 9], [gx + 7.5, gy + 12], [gx + 12, gy + 6]],
                    'color': c, 'weight': 1.6, '_no_accent': True})
    elif kind == 'core':
        # 3-layer Transformer block emblem + neural core nodes
        for k in range(3):
            out.append({'t': 'box', 'id': f'{pid}~gly~tf{k}', 'x': round(x + 8, 2), 'y': round(y + 10 + k * 8, 2),
                        'w': 18, 'h': 5, 'sharp': True, 'rough': 0, 'color': c,
                        'fill': sf if k == 1 else 'soft', 'weight': 1.2, '_no_accent': True})
        out.extend(_gly_sparkle(pid, x + 8, y + h - 22, 14, c))
    elif kind == 'loop':
        # Agentic ReAct orbit ring with 3 Thought/Act/Observe satellite nodes
        ocx, ocy, rr = x + 19, y + h * 0.5, 10.5
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~orb', 'x': round(ocx - rr, 2), 'y': round(ocy - rr, 2),
                    'w': round(rr * 2, 2), 'h': round(rr * 2, 2), 'color': c, 'dashed': True, 'weight': 1.4, '_no_accent': True})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~oc', 'x': round(ocx - 3.5, 2), 'y': round(ocy - 3.5, 2),
                    'w': 7, 'h': 7, 'color': c, 'fill': sf, 'weight': 1.2, '_no_accent': True})
        for k, deg in enumerate((-90, 30, 150)):
            rad = math.radians(deg)
            nx, ny = ocx + rr * math.cos(rad), ocy + rr * math.sin(rad)
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~on{k}', 'x': round(nx - 2.5, 2), 'y': round(ny - 2.5, 2),
                        'w': 5, 'h': 5, 'color': c, 'fill': sf, 'weight': 1.1, '_no_accent': True})
    elif kind == 'mcp':
        # Protocol plug (two prongs + body + cable)
        px0, py0 = x + 10, y + h * 0.5 - 9
        out.append({'t': 'line', 'id': f'{pid}~gly~mp0', 'points': [[px0 + 4, py0], [px0 + 4, py0 + 6]], 'color': c, 'weight': 1.8, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~mp1', 'points': [[px0 + 12, py0], [px0 + 12, py0 + 6]], 'color': c, 'weight': 1.8, '_no_accent': True})
        out.append({'t': 'box', 'id': f'{pid}~gly~mp2', 'x': px0 + 1, 'y': py0 + 6, 'w': 14, 'h': 9,
                    'color': c, 'fill': sf, 'weight': 1.5, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~mp3', 'points': [[px0 + 8, py0 + 15], [px0 + 8, py0 + 21]], 'color': c, 'weight': 1.8, '_no_accent': True})
    elif kind == 'chunker':
        # Document splitting into 3 overlapping chunks
        cx0, cy0 = x + 9, y + h * 0.5 - 11
        for k in range(3):
            out.append({'t': 'box', 'id': f'{pid}~gly~ck{k}', 'x': round(cx0 + k * 2.5, 2), 'y': round(cy0 + k * 7.5, 2),
                        'w': 14, 'h': 5.5, 'sharp': True, 'rough': 0, 'color': c,
                        'fill': sf if k == 2 else 'soft', 'weight': 1.2, '_no_accent': True})
    elif kind == 'eval':
        # Scorecard check bars
        ex0, ey0 = x + 9, y + h * 0.5 - 10
        for k, bw_k in enumerate((16, 12, 18)):
            out.append({'t': 'line', 'id': f'{pid}~gly~ev{k}',
                        'points': [[ex0, ey0 + k * 7 + 3], [ex0 + bw_k, ey0 + k * 7 + 3]],
                        'color': c, 'weight': 2.2, '_no_accent': True})
    else:
        out.extend(_gly_sparkle(pid, x + 8, y + 8, 18, c))
        if kind == 'agent':
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~ag', 'x': x + 10, 'y': y + h - 22,
                        'w': 13, 'h': 13, 'color': c, 'dashed': True, 'weight': 1.2})

    if _pick_icon(e):
        d = min(28, max(22, round(h * 0.44)))
        out.extend(_place_badge(e, pid, x + w - 4, y + 4, d, c, ctx))
    if e.get('text'):
        s = e.get('size', 16)
        sub = e.get('sub')
        tc = e.get('textColor') or ctx['mau_nhan'](e)
        tx, tw = x + 32, max(w - 40, w * 0.62)
        if sub:
            out.append(ctx['khung']({'x': tx, 'y': y + 2, 'w': tw, 'h': h * 0.56,
                                     'text': e['text'], 'size': s, 'color': tc}))
            out.append(ctx['khung']({'x': tx, 'y': y + h * 0.54, 'w': tw, 'h': h * 0.40,
                                     'text': sub, 'size': max(13, s - 3), 'color': 'muted'}))
        else:
            out.append(ctx['khung']({'x': tx, 'y': y + 2, 'w': tw, 'h': h - 4,
                                     'text': e['text'], 'size': s, 'color': tc}))
    return out


# ───────────────────────── 8 Extended Semantic Shape Families (13..20) ─────────────────────────
def _chevron(x, y, w, h, tip, left_indent=True):
    """Right-pointing chevron polygon for CI/CD pipeline stages."""
    pts = [[x, y], [x + w - tip, y], [x + w, y + h / 2], [x + w - tip, y + h], [x, y + h]]
    if left_indent:
        pts.append([x + tip, y + h / 2])
    return pts


def _pill_pts(x, y, w, h):
    """Stadium / pill closed polygon with semicircular left & right caps."""
    r = min(h / 2, w / 2)
    left = [[x + r + r * math.cos(math.radians(a)), y + h / 2 + r * math.sin(math.radians(a))]
            for a in range(90, 271, 20)]
    right = [[x + w - r + r * math.cos(math.radians(a)), y + h / 2 + r * math.sin(math.radians(a))]
             for a in range(-90, 91, 20)]
    return left + right


def _arrow_chev(pid, x1, y1, x2, y2, c, wt=1.6, head=5.5):
    """Lightweight internal arrow (shaft + two chevron barbs), exempt via ~gly~ id."""
    ang = math.atan2(y2 - y1, x2 - x1)
    b1 = [x2 - head * math.cos(ang - 0.55), y2 - head * math.sin(ang - 0.55)]
    b2 = [x2 - head * math.cos(ang + 0.55), y2 - head * math.sin(ang + 0.55)]
    return [
        {'t': 'line', 'id': f'{pid}~s', 'points': [[x1, y1], [x2, y2]], 'color': c, 'weight': wt},
        {'t': 'line', 'id': f'{pid}~h', 'points': [b1, [x2, y2], b2], 'color': c, 'weight': wt},
    ]


def _below_label(e, x, y, w, h, c, default_size=16, anchor=None):
    if not e.get('text'):
        return []
    s = e.get('size', default_size)
    tc = e.get('textColor') or c
    sub = e.get('sub')
    n_lines = str(e['text']).count('\n') + 1
    th = round(n_lines * s * 1.35)
    if e.get('labelPos') == 'above':
        if sub:
            sub_s = max(13, s - 3)
            sub_h = round((str(sub).count('\n') + 1) * sub_s * 1.35)
            return [
                {'t': 'text', 'x': x + w / 2, 'y': y - th - sub_h - 8, 'align': 'center',
                 'text': e['text'], 'size': s, 'color': tc},
                {'t': 'text', 'x': x + w / 2, 'y': y - sub_h - 6, 'align': 'center',
                 'text': sub, 'size': sub_s, 'color': 'muted'},
            ]
        return [{'t': 'text', 'x': x + w / 2, 'y': y - th - 6, 'align': 'center',
                 'text': e['text'], 'size': s, 'color': tc}]
    if anchor is not None:
        anchor['padB'] = _below_label_pad_b(e, default_size)
    out = [{'t': 'text', 'x': x + w / 2, 'y': y + h + 6, 'align': 'center',
            'text': e['text'], 'size': s, 'color': tc}]
    if sub:
        out.append({'t': 'text', 'x': x + w / 2, 'y': y + h + 6 + th + 2, 'align': 'center',
                    'text': sub, 'size': max(13, s - 3), 'color': 'muted'})
    return out


def m_rack(e, ctx):
    """Physical hardware, bare-metal, VM & GPU compute:
      - `server`:  Vertical server rack with 3 horizontal 1U bays + status LEDs
      - `gpu`:     Accelerator chip with 3x2 tensor-core matrix + top/bottom heatsink pins
      - `vm`:      Hypervisor host containing 2 isolated VM slice partitions
      - `bastion`: Hardened server rack + security shield & padlock
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'server')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    gc = ctx['mau_nhan'](e)
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    badge_cx, badge_cy = x + w - 4, y + h - 4

    if kind == 'gpu':
        pin = 7
        bx, by, bw, bh = x + 4, y + pin, w - 8, h - 2 * pin
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'sharp': True, 'weight': wt, 'dashed': dashed})
        # Top & bottom heatsink/PCIe pins
        for k, frac in enumerate((0.20, 0.40, 0.60, 0.80)):
            px = bx + bw * frac
            out.append({'t': 'line', 'id': f'{pid}~gly~gt{k}', 'points': [[px, y], [px, by]], 'color': c, 'weight': 1.8})
            out.append({'t': 'line', 'id': f'{pid}~gly~gb{k}', 'points': [[px, by + bh], [px, y + h]], 'color': c, 'weight': 1.8})
        # 3x2 tensor-core matrix grid inside the chip
        pad_x, pad_y = max(9, bw * 0.14), max(8, bh * 0.16)
        gx0, gy0 = bx + pad_x, by + pad_y
        cw = (bw - 2 * pad_x - 10) / 3
        ch = (bh - 2 * pad_y - 6) / 2
        for r in range(2):
            for col in range(3):
                out.append({'t': 'box', 'id': f'{pid}~gly~tc{r}{col}',
                            'x': gx0 + col * (cw + 5), 'y': gy0 + r * (ch + 6),
                            'w': max(6, cw), 'h': max(6, ch), 'color': gc,
                            'fill': _safe_fill(c, 'l4') if (r + col) % 2 == 0 else 'soft',
                            'sharp': True, 'weight': 1.2})
    elif kind == 'vm':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        hv_y = y + h - 16
        out.append({'t': 'line', 'id': f'{pid}~gly~hv', 'points': [[x + 4, hv_y], [x + w - 4, hv_y]],
                    'color': gc, 'weight': 1.5})
        sw = (w - 22) / 2
        sh = max(16, hv_y - y - 14)
        for k in range(2):
            sx = x + 8 + k * (sw + 6)
            out.append({'t': 'box', 'id': f'{pid}~gly~vm{k}', 'x': sx, 'y': y + 8, 'w': sw, 'h': sh,
                        'color': gc, 'fill': _safe_fill(c, 'soft') if k == 0 else 'soft',
                        'sharp': True, 'weight': 1.3})
            out.append({'t': 'line', 'id': f'{pid}~gly~vmh{k}',
                        'points': [[sx + 4, y + 16], [sx + sw - 4, y + 16]], 'color': gc, 'weight': 1})
    elif kind == 'bastion':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        # Two upper 1U bays
        for k in range(2):
            by = y + 10 + k * 16
            out.append({'t': 'line', 'id': f'{pid}~gly~bs{k}', 'points': [[x + 10, by], [x + w * 0.62, by]],
                        'color': gc, 'weight': 1.5})
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~bl{k}', 'x': x + w - 18, 'y': by - 3, 'w': 6, 'h': 6,
                        'color': gc, 'fill': _safe_fill(c, 'node') if k == 0 else 'soft', 'weight': 1})
        # Lower shield + lock crest
        sw, sh = min(w * 0.46, 38), min(h * 0.42, 38)
        sx, sy = x + (w - sw) / 2, y + h * 0.46
        pts = [[sx + sw / 2, sy], [sx + sw, sy + sh * 0.2], [sx + sw * 0.9, sy + sh * 0.65],
               [sx + sw / 2, sy + sh], [sx + sw * 0.1, sy + sh * 0.65], [sx, sy + sh * 0.2]]
        out.append({'t': 'line', 'id': f'{pid}~gly~bsh', 'points': pts, 'closed': True, 'smooth': False,
                    'color': gc, 'fill': _safe_fill(c, 'l4'), 'weight': 1.5})
        out.extend(_gly_lock(f'{pid}~bs', sx + sw / 2 - 6, sy + sh * 0.24, 12, gc))
        badge_cx, badge_cy = x + w - 4, y + 4
    else:
        # Classic 3-bay 1U server rack tower
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'sharp': True, 'weight': wt, 'dashed': dashed})
        bays = 3
        for k in range(1, bays):
            yy = y + h * k / bays
            out.append({'t': 'line', 'id': f'{pid}~gly~div{k}', 'points': [[x + 3, yy], [x + w - 3, yy]],
                        'color': c, 'weight': 1.3})
        for k in range(bays):
            cy_b = y + h * (k + 0.5) / bays
            # Left ventilation/drive slot bar + right status LED dot
            out.append({'t': 'line', 'id': f'{pid}~gly~v{k}a',
                        'points': [[x + 11, cy_b - 3], [x + w * 0.56, cy_b - 3]], 'color': gc, 'weight': 1.4})
            out.append({'t': 'line', 'id': f'{pid}~gly~v{k}b',
                        'points': [[x + 11, cy_b + 3], [x + w * 0.44, cy_b + 3]], 'color': gc, 'weight': 1.2})
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~led{k}', 'x': x + w - 18, 'y': cy_b - 3.5,
                        'w': 7, 'h': 7, 'color': gc,
                        'fill': _safe_fill(c, 'node') if k == 0 else 'soft', 'weight': 1.2})

    d = min(28, max(22, round(min(w, h) * 0.32)))
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))
    out.extend(_below_label(e, x, y, w, h, c, anchor=out[0]))
    return out


def m_net(e, ctx):
    """Core network topology symbols (Cisco/RFC standard):
      - `router`:   Round Cisco-style disc with 4 diagonal routing arrows
      - `switch`:   Wide L2 chassis with opposing bidirectional arrows + port dots
      - `firewall`: Staggered brick-wall perimeter block
      - `vpn`:      Horizontal cylindrical encrypted tunnel with central padlock
      - `nat`:      Split address-translation gateway with opposing crossing arrows
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'router')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    gc = ctx['mau_nhan'](e)
    cx, cy = x + w / 2, y + h / 2
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h,
            'shape': 'ellipse' if kind == 'router' else 'box'}]
    badge_cx, badge_cy = x + w - 4, y + h - 4

    if kind == 'router':
        d_g = min(w, h)
        gx, gy = cx - d_g / 2, cy - d_g / 2
        out[0].update(x=gx, y=gy, w=d_g, h=d_g, shape='ellipse')
        out.append({'t': 'ellipse', 'id': f'{pid}~body', 'x': gx, 'y': gy, 'w': d_g, 'h': d_g,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        r1, r2 = d_g * 0.13, d_g * 0.37
        # Classic Cisco router: two outward + two inward diagonal arrows
        dirs = [(-45, True), (135, True), (45, False), (-135, False)]
        for k, (deg, outward) in enumerate(dirs):
            rad = math.radians(deg)
            p_in = (cx + r1 * math.cos(rad), cy + r1 * math.sin(rad))
            p_out = (cx + r2 * math.cos(rad), cy + r2 * math.sin(rad))
            a, b = (p_in, p_out) if outward else (p_out, p_in)
            out.extend(_arrow_chev(f'{pid}~gly~rt{k}', a[0], a[1], b[0], b[1], gc, wt=1.6, head=5.5))
        badge_cx, badge_cy = cx + d_g * 0.38, cy + d_g * 0.38
    elif kind == 'switch':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'sharp': True, 'weight': wt, 'dashed': dashed})
        # Opposing upper & lower horizontal arrows
        y1, y2 = y + h * 0.30, y + h * 0.56
        out.extend(_arrow_chev(f'{pid}~gly~sw0', x + w * 0.14, y1, x + w * 0.54, y1, gc, wt=1.6, head=5))
        out.extend(_arrow_chev(f'{pid}~gly~sw1', x + w * 0.86, y1, x + w * 0.58, y1, gc, wt=1.6, head=5))
        out.extend(_arrow_chev(f'{pid}~gly~sw2', x + w * 0.52, y2, x + w * 0.14, y2, gc, wt=1.6, head=5))
        out.extend(_arrow_chev(f'{pid}~gly~sw3', x + w * 0.46, y2, x + w * 0.86, y2, gc, wt=1.6, head=5))
        # Bottom RJ45 port indicators
        for k in range(5):
            px = x + w * (0.20 + k * 0.15) - 2.5
            out.append({'t': 'box', 'id': f'{pid}~gly~pt{k}', 'x': px, 'y': y + h - 10, 'w': 5, 'h': 5,
                        'color': gc, 'fill': _safe_fill(c, 'l4') if k < 3 else 'soft', 'sharp': True,
                        'weight': 1, '_no_accent': True})
        badge_cx, badge_cy = x + w - 4, y + 4
    elif kind == 'firewall':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'sharp': True, 'weight': wt, 'dashed': dashed})
        rows = 4
        for r in range(1, rows):
            yy = y + h * r / rows
            out.append({'t': 'line', 'id': f'{pid}~gly~fh{r}', 'points': [[x + 1, yy], [x + w - 1, yy]],
                        'color': gc, 'weight': 1.4})
        for r in range(rows):
            y0, y1 = y + h * r / rows, y + h * (r + 1) / rows
            splits = (0.33, 0.67) if r % 2 == 0 else (0.18, 0.50, 0.82)
            for k, frac in enumerate(splits):
                xx = x + w * frac
                out.append({'t': 'line', 'id': f'{pid}~gly~fv{r}{k}', 'points': [[xx, y0], [xx, y1]],
                            'color': gc, 'weight': 1.3})
    elif kind == 'satellite':
        # Satellite transceiver body + left/right solar panel wings + signal waves
        bw, bh = w * 0.34, h * 0.44
        bx, by = cx - bw * 0.5, cy - bh * 0.5 - h * 0.06
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': round(bx, 2), 'y': round(by, 2),
                    'w': round(bw, 2), 'h': round(bh, 2), 'sharp': True, 'color': c, 'fill': f, 'weight': wt})
        pw_s, ph_s = w * 0.28, h * 0.30
        out.append({'t': 'box', 'id': f'{pid}~gly~sl', 'x': round(x + 2, 2), 'y': round(by + bh * 0.16, 2),
                    'w': round(pw_s, 2), 'h': round(ph_s, 2), 'sharp': True, 'color': c, 'fill': _safe_fill(c, 'cyan'), 'weight': 1.5, '_no_accent': True})
        out.append({'t': 'box', 'id': f'{pid}~gly~sr', 'x': round(x + w - pw_s - 2, 2), 'y': round(by + bh * 0.16, 2),
                    'w': round(pw_s, 2), 'h': round(ph_s, 2), 'sharp': True, 'color': c, 'fill': _safe_fill(c, 'cyan'), 'weight': 1.5, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~arm', 'points': [[round(x + 2 + pw_s, 2), round(by + bh * 0.31, 2)], [round(bx, 2), round(by + bh * 0.31, 2)]], 'color': c, 'weight': 1.5, '_no_accent': True})
        out.append({'t': 'line', 'id': f'{pid}~gly~arm2', 'points': [[round(bx + bw, 2), round(by + bh * 0.31, 2)], [round(x + w - pw_s - 2, 2), round(by + bh * 0.31, 2)]], 'color': c, 'weight': 1.5, '_no_accent': True})
        for k, rad_w in enumerate((h * 0.14, h * 0.24)):
            wy = by + bh + 4 + k * 6
            out.append({'t': 'line', 'id': f'{pid}~gly~sw{k}', 'points': [[round(cx - rad_w, 2), round(wy, 2)], [round(cx, 2), round(wy + 5, 2)], [round(cx + rad_w, 2), round(wy, 2)]], 'smooth': True, 'color': c, 'weight': 1.4, '_no_accent': True})
    elif kind == 'vpn':
        rx = min(w * 0.09, 12)
        def cung(px, a0, a1):
            return [[px + rx * math.cos(math.radians(a)), cy + (h / 2) * math.sin(math.radians(a))]
                    for a in range(a0, a1 + 1, 20)]
        than = [[x + rx, y]] + [[x + w - rx, y]] + cung(x + w - rx, -90, 90) + [[x + rx, y + h]] + cung(x + rx, 90, 270)
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': than, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~vc', 'x': x, 'y': y, 'w': rx * 2, 'h': h,
                    'color': c, 'fill': f, 'dashed': dashed, 'weight': wt})
        ls = min(22, h * 0.44)
        out.extend(_gly_lock(f'{pid}~vp', cx - ls / 2 + rx * 0.3, cy - ls / 2, ls, gc))
    else:
        # `nat`: split IP address translation gateway
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'line', 'id': f'{pid}~gly~nd', 'points': [[cx, y + 6], [cx, y + h - 6]],
                    'color': gc, 'dashed': True, 'weight': 1.4})
        out.extend(_arrow_chev(f'{pid}~gly~na0', x + w * 0.16, y + h * 0.35, x + w * 0.84, y + h * 0.35, gc, wt=1.7, head=5.5))
        out.extend(_arrow_chev(f'{pid}~gly~na1', x + w * 0.84, y + h * 0.68, x + w * 0.16, y + h * 0.68, gc, wt=1.7, head=5.5))
        badge_cx, badge_cy = x + w - 4, y + 4

    d = min(28, max(22, round(min(w, h) * 0.34)))
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))
    out.extend(_below_label(e, x, y, w, h, c, anchor=out[0]))
    return out


def m_eip(e, ctx):
    """Enterprise Integration Patterns (Hohpe & Woolf):
      - `router`:     Content-Based Router (1 input -> decision diamond -> 3 branches)
      - `splitter`:   1 composite block -> 3 split message cards
      - `aggregator`: 3 incoming message cards -> 1 merged composite block
      - `filter`:     Horizontal trapezoid funnel narrowing left-to-right
      - `wiretap`:    Main horizontal channel with perpendicular T-branch tap down
      - `webhook`:    Event callback hook with 3 connected trigger nodes
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'router')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    gc = ctx['mau_nhan'](e)
    cx, cy = x + w / 2, y + h / 2
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    badge_cx, badge_cy = x + w - 4, y + 4

    if kind == 'filter':
        pts = [[x, y + 4], [x + w * 0.60, y + h * 0.34], [x + w, y + h * 0.34],
               [x + w, y + h * 0.66], [x + w * 0.60, y + h * 0.66], [x, y + h - 4]]
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        # Filter mesh bars inside wide mouth
        for k, frac in enumerate((0.20, 0.38)):
            xx = x + w * frac
            shrink = frac * h * 0.36
            out.append({'t': 'line', 'id': f'{pid}~gly~fl{k}',
                        'points': [[xx, y + 8 + shrink], [xx, y + h - 8 - shrink]],
                        'color': gc, 'dashed': k == 1, 'weight': 1.5})
        badge_cx, badge_cy = x + w - 6, y + h * 0.24
    else:
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        if kind == 'splitter':
            # 1 tall card left -> 3 small cards right
            out.append({'t': 'box', 'id': f'{pid}~gly~sp0', 'x': x + 12, 'y': cy - 16, 'w': 18, 'h': 32,
                        'color': gc, 'fill': _safe_fill(c, 'l4'), 'sharp': True, 'weight': 1.4})
            for k, dy in enumerate((-18, 0, 18)):
                ry = cy + dy - 5
                out.append({'t': 'line', 'id': f'{pid}~gly~spl{k}',
                            'points': [[x + 30, cy], [x + w - 34, ry + 5]], 'color': gc, 'weight': 1.4})
                out.append({'t': 'box', 'id': f'{pid}~gly~spr{k}', 'x': x + w - 32, 'y': ry, 'w': 20, 'h': 10,
                            'color': gc, 'fill': 'soft', 'sharp': True, 'weight': 1.3})
        elif kind == 'aggregator':
            # 3 small cards left -> 1 unified tall card right
            out.append({'t': 'box', 'id': f'{pid}~gly~ag0', 'x': x + w - 30, 'y': cy - 16, 'w': 18, 'h': 32,
                        'color': gc, 'fill': _safe_fill(c, 'l4'), 'sharp': True, 'weight': 1.4})
            for k, dy in enumerate((-18, 0, 18)):
                ry = cy + dy - 5
                out.append({'t': 'box', 'id': f'{pid}~gly~agl{k}', 'x': x + 12, 'y': ry, 'w': 20, 'h': 10,
                            'color': gc, 'fill': 'soft', 'sharp': True, 'weight': 1.3})
                out.append({'t': 'line', 'id': f'{pid}~gly~age{k}',
                            'points': [[x + 32, ry + 5], [x + w - 30, cy]], 'color': gc, 'weight': 1.4})
        elif kind == 'wiretap':
            ty = y + h * 0.34
            out.extend(_arrow_chev(f'{pid}~gly~wt0', x + 10, ty, x + w - 10, ty, gc, wt=2.0, head=6))
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~wtd', 'x': cx - 4, 'y': ty - 4, 'w': 8, 'h': 8,
                        'color': gc, 'fill': _safe_fill(c, 'l4'), 'weight': 1.4})
            out.extend(_arrow_chev(f'{pid}~gly~wt1', cx, ty + 4, cx, y + h - 10, gc, wt=1.8, head=5.5))
        elif kind == 'webhook':
            # Classic 3-node interconnected webhook emblem
            pts_n = [(cx, y + h * 0.27), (x + w * 0.31, y + h * 0.70), (x + w * 0.69, y + h * 0.70)]
            out.append({'t': 'line', 'id': f'{pid}~gly~wh0',
                        'points': [[pts_n[0][0], pts_n[0][1]], [pts_n[1][0], pts_n[1][1]], [pts_n[2][0], pts_n[2][1]]],
                        'smooth': False, 'color': gc, 'weight': 1.8})
            out.append({'t': 'line', 'id': f'{pid}~gly~wh1',
                        'points': [[pts_n[2][0] + 5, pts_n[2][1] - 4], [cx + 12, cy - 2], [pts_n[0][0] + 5, pts_n[0][1] - 2]],
                        'smooth': True, 'color': gc, 'dashed': True, 'weight': 1.4})
            for k, (nx, ny) in enumerate(pts_n):
                out.append({'t': 'ellipse', 'id': f'{pid}~gly~whn{k}', 'x': nx - 6, 'y': ny - 6, 'w': 12, 'h': 12,
                            'color': gc, 'fill': _safe_fill(c, 'l4') if k == 0 else 'soft', 'weight': 1.6})
        else:
            # Content-based router: input -> small decision diamond -> 3 branching arrows
            dx = x + w * 0.40
            out.append({'t': 'line', 'id': f'{pid}~gly~cr0', 'points': [[x + 10, cy], [dx - 9, cy]],
                        'color': gc, 'weight': 1.8})
            out.append({'t': 'line', 'id': f'{pid}~gly~crd',
                        'points': [[dx, cy - 9], [dx + 9, cy], [dx, cy + 9], [dx - 9, cy]],
                        'closed': True, 'smooth': False, 'color': gc, 'fill': _safe_fill(c, 'l4'), 'weight': 1.6})
            for k, dy in enumerate((-17, 0, 17)):
                out.extend(_arrow_chev(f'{pid}~gly~cr{k+1}', dx + 9, cy, x + w - 12, cy + dy, gc, wt=1.6, head=5))

    d = min(28, max(22, round(min(w, h) * 0.34)))
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))
    out.extend(_below_label(e, x, y, w, h, c, anchor=out[0]))
    return out


def m_repo(e, ctx):
    """DevOps, source control, CI/CD & release controls:
      - `git`:      Tabbed repository folder with Git commit/branch graph
      - `pipeline`: 3 interlocked horizontal chevron stages (Build -> Test -> Deploy)
      - `registry`: 3D isometric artifact/container package cube
      - `flag`:     Stadium pill toggle switch (ON/OFF feature flag)
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'git')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    gc = ctx['mau_nhan'](e)
    cx, cy = x + w / 2, y + h / 2
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    badge_cx, badge_cy = x + w - 4, y + h - 4

    if kind == 'pipeline':
        gap = 4
        tip = min(13, w * 0.09)
        sw = (w - 2 * gap) / 3
        for k in range(3):
            sx = x + k * (sw + gap)
            pts = _chevron(sx, y, sw, h, tip, left_indent=(k > 0))
            out.append({'t': 'line', 'id': f'{pid}~gly~pl{k}', 'points': pts, 'closed': True, 'smooth': False,
                        'color': c, 'fill': _safe_fill(c, 'l4') if k == 2 else f,
                        'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        badge_cx, badge_cy = x + w - 6, y + 4
    elif kind == 'registry':
        # 3D isometric package cube
        top_y = y + h * 0.25
        bot_y = y + h * 0.75
        mid_y = y + h * 0.50
        pts = [[cx, y], [x + w, top_y], [x + w, bot_y], [cx, y + h], [x, bot_y], [x, top_y]]
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'line', 'id': f'{pid}~gly~rg0', 'points': [[x, top_y], [cx, mid_y], [x + w, top_y]],
                    'color': gc, 'weight': 1.6})
        out.append({'t': 'line', 'id': f'{pid}~gly~rg1', 'points': [[cx, mid_y], [cx, y + h]],
                    'color': gc, 'weight': 1.6})
        # Subtle package tape stripe across top face
        out.append({'t': 'line', 'id': f'{pid}~gly~rg2',
                    'points': [[x + w * 0.25, y + h * 0.13], [x + w * 0.75, y + h * 0.37]],
                    'color': gc, 'dashed': True, 'weight': 1.2})
        badge_cx, badge_cy = x + w - 8, y + h * 0.78
    elif kind == 'flag':
        pts = _pill_pts(x, y, w, h)
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': True,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        # ON knob on the right + subtle vertical `I` bar on the left
        kd = min(h - 14, w * 0.42)
        kf = _safe_fill(c, 'node')
        if f == kf:
            kf = 'soft'
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~fk', 'x': x + w - kd - 8, 'y': cy - kd / 2,
                    'w': kd, 'h': kd, 'color': gc, 'fill': kf, 'weight': 1.8})
        out.append({'t': 'line', 'id': f'{pid}~gly~fi',
                    'points': [[x + w * 0.28, cy - kd * 0.28], [x + w * 0.28, cy + kd * 0.28]],
                    'color': gc, 'weight': 2.0})
        badge_cx, badge_cy = x + w - 4, y + 4
    else:
        # `git`: tabbed folder silhouette with commit-branch graph inside
        tab_h = min(13, h * 0.18)
        pts = [[x, y + tab_h], [x, y + 2], [x + w * 0.38, y + 2], [x + w * 0.48, y + tab_h],
               [x + w, y + tab_h], [x + w, y + h], [x, y + h]]
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        # Git main trunk + branch node
        mx, bx = x + w * 0.36, x + w * 0.64
        ty, my, by = y + tab_h + 12, y + tab_h + (h - tab_h) * 0.50, y + h - 13
        out.append({'t': 'line', 'id': f'{pid}~gly~gm', 'points': [[mx, ty], [mx, by]], 'color': gc, 'weight': 1.8})
        out.append({'t': 'line', 'id': f'{pid}~gly~gb', 'points': [[mx, by - 4], [bx, my], [bx, ty + 6]],
                    'smooth': True, 'color': gc, 'weight': 1.6})
        for k, (nx, ny, acc) in enumerate(((mx, ty, False), (mx, by, False), (bx, ty + 6, True))):
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~gn{k}', 'x': nx - 4.5, 'y': ny - 4.5, 'w': 9, 'h': 9,
                        'color': gc, 'fill': _safe_fill(c, 'l4') if acc else 'soft', 'weight': 1.5})

    d = min(28, max(22, round(min(w, h) * 0.34)))
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))
    out.extend(_below_label(e, x, y, w, h, c, anchor=out[0]))
    return out


def m_lake(e, ctx):
    """Data platform, analytics & ML storage silhouettes:
      - `warehouse`:    Pitched-roof warehouse building + 3 vertical column bays (OLAP)
      - `lakehouse`:    Pitched roof + wavy water lines across lower basin (Delta/Iceberg)
      - `bi`:           Dashboard frame with mini pie chart, bars & KPI sparkline
      - `featurestore`: Structured feature matrix grid + online lightning bolt
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'warehouse')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    gc = ctx['mau_nhan'](e)
    cx = x + w / 2
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    badge_cx, badge_cy = x + w - 4, y + h - 4

    if kind in ('warehouse', 'lakehouse'):
        eave = y + h * 0.30
        pts = [[cx, y], [x + w, eave], [x + w, y + h], [x, y + h], [x, eave]]
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'line', 'id': f'{pid}~gly~ev', 'points': [[x + 4, eave], [x + w - 4, eave]],
                    'color': c, 'weight': 1.4})
        if kind == 'warehouse':
            # 3 vertical storage column bays under the roof
            bw = (w - 28) / 3
            for k in range(3):
                out.append({'t': 'box', 'id': f'{pid}~gly~wh{k}',
                            'x': x + 10 + k * (bw + 4), 'y': eave + 9, 'w': max(8, bw), 'h': y + h - eave - 17,
                            'color': gc, 'fill': _safe_fill(c, 'l4') if k == 1 else 'soft',
                            'sharp': True, 'weight': 1.3, '_no_accent': True})
        else:
            # Two smooth water waves inside the lake basin
            for k, frac in enumerate((0.54, 0.76)):
                wy = y + h * frac
                wave = [[x + 12 + (w - 24) * t / 4, wy + (-5 if t % 2 else 5)] for t in range(5)]
                out.append({'t': 'line', 'id': f'{pid}~gly~wv{k}', 'points': wave, 'smooth': True,
                            'color': gc, 'weight': 1.8})
    elif kind == 'bi':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        hdr_h = min(14, max(8, h * 0.20))
        out.append({'t': 'line', 'id': f'{pid}~gly~bh', 'points': [[x + 2, y + hdr_h], [x + w - 2, y + hdr_h]],
                    'color': gc, 'weight': 1.1})
        avail = max(20, h - hdr_h - 8)
        top_h = avail * 0.56
        py = y + hdr_h + 4
        # Mini pie chart top-left
        pd = min(20, top_h, w * 0.24)
        px = x + 12
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~bp0', 'x': px, 'y': py, 'w': pd, 'h': pd,
                    'color': gc, 'fill': 'soft', 'weight': 1.3})
        out.append({'t': 'line', 'id': f'{pid}~gly~bp1',
                    'points': [[px + pd / 2, py], [px + pd / 2, py + pd / 2], [px + pd, py + pd / 2]],
                    'color': gc, 'weight': 1.3})
        # Mini 3-bar chart top-right
        bx0 = x + w * 0.52
        for k, frac in enumerate((0.42, 0.72, 1.0)):
            bh_k = max(4, top_h * frac)
            out.append({'t': 'box', 'id': f'{pid}~gly~bb{k}', 'x': bx0 + k * 9, 'y': py + top_h - bh_k,
                        'w': 6, 'h': bh_k, 'color': gc,
                        'fill': _safe_fill(c, 'l4') if k == 2 else 'soft', 'sharp': True,
                        'weight': 1.1, '_no_accent': True})
        # Bottom KPI sparkline (below top chart band, scaled to remaining height)
        sp_top = py + top_h + 4
        sp_bot = y + h - 5
        sp_amp = max(4, sp_bot - sp_top)
        sp = [[x + 12 + (w - 24) * t / 4, sp_bot - sp_amp * frac]
              for t, frac in enumerate((0.15, 0.65, 0.35, 1.0, 0.75))]
        out.append({'t': 'line', 'id': f'{pid}~gly~bs', 'points': sp, 'smooth': False, 'color': gc, 'weight': 1.6})
    else:
        # `featurestore`: matrix table + lightning bolt
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.extend(_gly_bolt(pid, x + 8, y + 10, 12, 18, gc))
        gx, gy = x + 28, y + 11
        gw, gh = w - 38, h - 22
        out.append({'t': 'box', 'id': f'{pid}~gly~fg', 'x': gx, 'y': gy, 'w': gw, 'h': gh,
                    'color': gc, 'sharp': True, 'weight': 1.3})
        for r in (1, 2):
            yy = gy + gh * r / 3
            out.append({'t': 'line', 'id': f'{pid}~gly~fr{r}', 'points': [[gx, yy], [gx + gw, yy]],
                        'color': gc, 'weight': 1.1})
        for col in (1, 2):
            xx = gx + gw * col / 3
            out.append({'t': 'line', 'id': f'{pid}~gly~fc{col}', 'points': [[xx, gy], [xx, gy + gh]],
                        'color': gc, 'weight': 1.1})
        badge_cx, badge_cy = x + w - 4, y + 4

    d = min(28, max(22, round(min(w, h) * 0.32)))
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))
    out.extend(_below_label(e, x, y, w, h, c, anchor=out[0]))
    return out


def m_ledger(e, ctx):
    """Immutable ledgers, consensus logs & verifiable trees:
      - `blockchain`: 3 linked blocks joined by chain links ([■]-[■]-[■])
      - `wal`:        Append-only segmented horizontal log tape with append arrow at right
      - `merkle`:     Compact binary hash tree pyramid inside frame
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'blockchain')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    gc = ctx['mau_nhan'](e)
    cy = y + h / 2
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    badge_cx, badge_cy = x + w - 4, y + 4

    if kind == 'wal':
        # Append-only horizontal tape: closed on left, open on right with incoming append arrow
        tape_w = w - 22
        out.append({'t': 'box', 'id': f'{pid}~gly~bg', 'x': x, 'y': y, 'w': tape_w, 'h': h,
                    'ghost': True, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid')})
        out.append({'t': 'line', 'id': f'{pid}~gly~wt', 'points': [[x, y], [x + tape_w, y]],
                    'color': c, 'weight': wt, 'dashed': dashed})
        out.append({'t': 'line', 'id': f'{pid}~gly~wb', 'points': [[x, y + h], [x + tape_w, y + h]],
                    'color': c, 'weight': wt, 'dashed': dashed})
        out.append({'t': 'line', 'id': f'{pid}~gly~wl', 'points': [[x, y], [x, y + h]],
                    'color': c, 'weight': wt, 'dashed': dashed})
        slots = 4
        sw = tape_w / slots
        # Shaded latest appended entry
        out.append({'t': 'box', 'id': f'{pid}~gly~wlast', 'x': x + (slots - 1) * sw + 2, 'y': y + 4,
                    'w': sw - 4, 'h': h - 8, 'color': gc, 'fill': _safe_fill(c, 'l4'),
                    'fillStyle': 'hachure', 'sharp': True, 'weight': 1})
        for k in range(1, slots):
            xx = x + k * sw
            out.append({'t': 'line', 'id': f'{pid}~gly~wd{k}', 'points': [[xx, y + 2], [xx, y + h - 2]],
                        'color': c, 'weight': 1.4})
        # Append arrow entering right open mouth
        out.extend(_arrow_chev(f'{pid}~gly~wa', x + w, cy, x + tape_w + 3, cy, gc, wt=2.0, head=6))
        badge_cx, badge_cy = x + tape_w - 2, y + h + 2
    elif kind == 'merkle':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        r_pos = (x + w * 0.50, y + h * 0.22)
        m_pos = [(x + w * 0.30, y + h * 0.52), (x + w * 0.70, y + h * 0.52)]
        l_pos = [(x + w * (0.18 + k * 0.213), y + h * 0.80) for k in range(4)]
        for k, mp in enumerate(m_pos):
            out.append({'t': 'line', 'id': f'{pid}~gly~me{k}', 'points': [list(r_pos), list(mp)], 'color': gc, 'weight': 1.4})
            for j in range(2):
                out.append({'t': 'line', 'id': f'{pid}~gly~ml{k}{j}',
                            'points': [list(mp), list(l_pos[k * 2 + j])], 'color': gc, 'weight': 1.3})
        out.append({'t': 'box', 'id': f'{pid}~gly~mr', 'x': r_pos[0] - 8, 'y': r_pos[1] - 6, 'w': 16, 'h': 12,
                    'color': gc, 'fill': _safe_fill(c, 'l4'), 'sharp': True, 'weight': 1.4})
        for k, mp in enumerate(m_pos):
            out.append({'t': 'box', 'id': f'{pid}~gly~mm{k}', 'x': mp[0] - 7, 'y': mp[1] - 5, 'w': 14, 'h': 10,
                        'color': gc, 'fill': 'soft', 'sharp': True, 'weight': 1.3})
        for k, lp in enumerate(l_pos):
            out.append({'t': 'box', 'id': f'{pid}~gly~mn{k}', 'x': lp[0] - 6, 'y': lp[1] - 5, 'w': 12, 'h': 10,
                        'color': gc, 'fill': 'soft', 'sharp': True, 'weight': 1.2})
    else:
        # `blockchain`: 3 chained blocks with links
        gap = 16
        bw = (w - 2 * gap) / 3
        bh = min(h, max(34, bw + 4))
        by = cy - bh / 2
        for k in range(3):
            bx = x + k * (bw + gap)
            out.append({'t': 'box', 'id': f'{pid}~gly~bk{k}', 'x': bx, 'y': by, 'w': bw, 'h': bh,
                        'color': c, 'fill': _safe_fill(c, 'l4') if k == 2 else f, '_body': True,
                        'fillStyle': e.get('fillStyle', 'solid'), 'sharp': True, 'weight': wt, 'dashed': dashed})
            # Hash indicator lines inside each block
            out.append({'t': 'line', 'id': f'{pid}~gly~bh{k}a',
                        'points': [[bx + 7, cy - 4], [bx + bw - 7, cy - 4]], 'color': gc, 'weight': 1.3})
            out.append({'t': 'line', 'id': f'{pid}~gly~bh{k}b',
                        'points': [[bx + 7, cy + 4], [bx + bw * 0.68, cy + 4]], 'color': gc, 'weight': 1.1})
            if k < 2:
                lx0, lx1 = bx + bw, bx + bw + gap
                out.append({'t': 'line', 'id': f'{pid}~gly~ln{k}a',
                            'points': [[lx0, cy - 3], [lx1, cy - 3]], 'color': c, 'weight': 1.8})
                out.append({'t': 'line', 'id': f'{pid}~gly~ln{k}b',
                            'points': [[lx0, cy + 3], [lx1, cy + 3]], 'color': c, 'weight': 1.8})

    d = min(26, max(20, round(min(w, h) * 0.44)))
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))
    out.extend(_below_label(e, x, y, w, h, c, anchor=out[0]))
    return out


def m_cluster(e, ctx):
    """Cloud-native & CNCF orchestration silhouettes:
      - `pod`:          CNCF hexagon capsule holding 2 container squares
      - `controlplane`: Hexagon hub with central core and 6 radiating orchestration spokes
      - `nodegroup`:    Dashed elastic auto-scaling group with stacked nodes + <-> scale bar
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'pod')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    gc = ctx['mau_nhan'](e)
    cx, cy = x + w / 2, y + h / 2
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    badge_cx, badge_cy = x + w - 8, y + h * 0.78

    if kind == 'nodegroup':
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'dashed': True if dashed is None else dashed, 'weight': wt})
        # Two stacked mini nodes inside upper region
        nw, nh = min(w * 0.32, 38), min(h * 0.36, 26)
        nx0, ny0 = cx - nw - 6, y + 12
        for k in range(2):
            out.append({'t': 'box', 'id': f'{pid}~gly~ng{k}', 'x': nx0 + k * (nw + 12), 'y': ny0,
                        'w': nw, 'h': nh, 'color': gc,
                        'fill': _safe_fill(c, 'l4') if k == 1 else 'soft', 'weight': 1.5})
        # Horizontal elastic <-> scaling indicator along bottom
        sy = y + h - 14
        out.extend(_arrow_chev(f'{pid}~gly~ns0', cx, sy, x + 14, sy, gc, wt=1.6, head=5.5))
        out.extend(_arrow_chev(f'{pid}~gly~ns1', cx, sy, x + w - 14, sy, gc, wt=1.6, head=5.5))
        badge_cx, badge_cy = x + w - 4, y + 4
    else:
        dx = min(w * 0.24, 22)
        pts = [[x + dx, y], [x + w - dx, y], [x + w, cy], [x + w - dx, y + h], [x + dx, y + h], [x, cy]]
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        if kind == 'controlplane':
            r = min(w, h) * 0.14
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~cp0', 'x': cx - r, 'y': cy - r, 'w': r * 2, 'h': r * 2,
                        'color': gc, 'fill': _safe_fill(c, 'l4'), 'weight': 1.8})
            for k, (vx, vy) in enumerate(pts):
                tx = cx + (vx - cx) * 0.68
                ty = cy + (vy - cy) * 0.68
                sx = cx + (vx - cx) * 0.26
                sy = cy + (vy - cy) * 0.26
                out.append({'t': 'line', 'id': f'{pid}~gly~cps{k}', 'points': [[sx, sy], [tx, ty]],
                            'color': gc, 'weight': 1.5})
            badge_cx, badge_cy = x + w - 8, y + h * 0.20
        else:
            # `pod`: 2 compact container squares side-by-side inside the hexagon
            cw = min(w * 0.24, 24)
            ch = min(h * 0.34, 26)
            for k, ox in enumerate((-cw - 3, 3)):
                out.append({'t': 'box', 'id': f'{pid}~gly~pd{k}', 'x': cx + ox, 'y': cy - ch / 2,
                            'w': cw, 'h': ch, 'color': gc,
                            'fill': _safe_fill(c, 'l4') if k == 0 else 'soft', 'sharp': True, 'weight': 1.5})

    d = min(28, max(22, round(min(w, h) * 0.32)))
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))
    out.extend(_below_label(e, x, y, w, h, c, anchor=out[0]))
    return out


def m_bus(e, ctx):
    """Realtime channels, shared event backbones & kernel IPC:
      - `eventbus`: Thick double-railed horizontal bus bar with top & bottom tap stubs
      - `socket`:   Pill conduit with dual opposing full-duplex streaming arrows (<->)
      - `ipc`:      Concentric circular ring buffer with radial slot dividers
    """
    x, y, w, h = e['x'], e['y'], e['w'], e['h']
    pid = e['id']
    kind = e.get('kind', 'eventbus')
    c = e.get('color', 'ink')
    f = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    gc = ctx['mau_nhan'](e)
    cx, cy = x + w / 2, y + h / 2
    out = [{'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h,
            'shape': 'ellipse' if kind == 'ipc' else 'box'}]
    inside_label = False
    badge_cx, badge_cy = x + w - 4, y + 4

    if kind == 'socket':
        pts = _pill_pts(x, y, w, h)
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': True,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        pad = max(18, h * 0.42)
        out.extend(_arrow_chev(f'{pid}~gly~sk0', x + pad, cy - 7, x + w - pad, cy - 7, gc, wt=1.8, head=5.5))
        out.extend(_arrow_chev(f'{pid}~gly~sk1', x + w - pad, cy + 7, x + pad, cy + 7, gc, wt=1.8, head=5.5))
    elif kind == 'ipc':
        d_g = min(w, h)
        r_out = d_g / 2
        r_in = r_out * 0.46
        gx, gy = cx - r_out, cy - r_out
        out[0].update(x=gx, y=gy, w=d_g, h=d_g, shape='ellipse')
        out.append({'t': 'ellipse', 'id': f'{pid}~body', 'x': gx, 'y': gy, 'w': d_g, 'h': d_g,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'), 'weight': wt, 'dashed': dashed})
        out.append({'t': 'ellipse', 'id': f'{pid}~gly~ri', 'x': cx - r_in, 'y': cy - r_in, 'w': r_in * 2, 'h': r_in * 2,
                    'color': c, 'weight': 1.6})
        # 6 radial ring-buffer slot dividers + 2 active entry dots
        for k in range(6):
            rad = math.radians(k * 60)
            out.append({'t': 'line', 'id': f'{pid}~gly~rs{k}',
                        'points': [[cx + r_in * math.cos(rad), cy + r_in * math.sin(rad)],
                                   [cx + r_out * math.cos(rad), cy + r_out * math.sin(rad)]],
                        'color': gc, 'weight': 1.3})
        r_mid = (r_in + r_out) / 2
        for k, deg in enumerate((-60, 0)):
            rad = math.radians(deg)
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~rd{k}',
                        'x': cx + r_mid * math.cos(rad) - 4, 'y': cy + r_mid * math.sin(rad) - 4,
                        'w': 8, 'h': 8, 'color': gc, 'fill': _safe_fill(c, 'l4'), 'weight': 1.2, '_no_accent': True})
        badge_cx, badge_cy = cx + r_out * 0.76, cy + r_out * 0.76
    else:
        # `eventbus`: double-railed horizontal backbone bar with top & bottom tap stubs
        stub = min(7, h * 0.16)
        by, bh = y + stub, h - 2 * stub
        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': by, 'w': w, 'h': bh,
                    'color': c, 'fill': f, 'fillStyle': e.get('fillStyle', 'solid'),
                    'sharp': True, 'weight': wt, 'dashed': dashed})
        out.append({'t': 'line', 'id': f'{pid}~gly~ebt', 'points': [[x + 4, by + 2.5], [x + w - 4, by + 2.5]],
                    'color': c, 'weight': 1.1})
        out.append({'t': 'line', 'id': f'{pid}~gly~ebb', 'points': [[x + 4, by + bh - 2.5], [x + w - 4, by + bh - 2.5]],
                    'color': c, 'weight': 1.1})
        for k, frac in enumerate((0.20, 0.50, 0.80)):
            sx = x + w * frac
            out.append({'t': 'line', 'id': f'{pid}~gly~et{k}', 'points': [[sx, y], [sx, by]], 'color': c, 'weight': 1.8})
            out.append({'t': 'line', 'id': f'{pid}~gly~eb{k}', 'points': [[sx, by + bh], [sx, y + h]], 'color': c, 'weight': 1.8})
        inside_label = e.get('labelPos') not in ('below', 'above')
        badge_cx, badge_cy = x + w - 4, cy

    d = min(28, max(22, round(min(w, h) * 0.44)))
    out.extend(_place_badge(e, pid, badge_cx, badge_cy, d, c, ctx))
    if e.get('text'):
        s = e.get('size', 16)
        if inside_label:
            stub_i = min(7, h * 0.16)
            out.append(ctx['khung']({'x': x + 8, 'y': y + stub_i + 2, 'w': w - 26,
                                     'h': max(20, h - 2 * stub_i - 4),
                                     'text': e['text'], 'size': s, 'color': e.get('textColor') or gc}))
        else:
            out.extend(_below_label(e, x, y, w, h, c, default_size=s, anchor=out[0]))
    return out


# ───────────────────────── 22-Domain PRESETS Registry ─────────────────────────
# preset_key -> (target_macro, default_w, default_h, default_label, extra_props, domain_group)
PRESETS = {
    # 1 · Clients & Entry Points
    'user':          ('person',  35,  70, 'User',          {},                                           'Clients & Entry Points'),
    'browser':       ('window', 110,  82, 'Browser',       {'kind': 'browser'},                          'Clients & Entry Points'),
    'webapp':        ('window', 114,  82, 'Web App',       {'kind': 'browser'},                          'Clients & Entry Points'),
    'react':         ('window', 114,  82, 'React App',     {'kind': 'browser', 'icon': 'react'},         'Clients & Entry Points'),
    'nextjs':        ('window', 114,  82, 'Next.js',       {'kind': 'browser', 'icon': 'nextjs'},        'Clients & Entry Points'),
    'vue':           ('window', 114,  82, 'Vue App',       {'kind': 'browser', 'icon': 'vue'},           'Clients & Entry Points'),
    'angular':       ('window', 114,  82, 'Angular',       {'kind': 'browser', 'icon': 'angular'},       'Clients & Entry Points'),
    'mobile':        ('window',  84, 102, 'Mobile App',    {'kind': 'mobile'},                           'Clients & Entry Points'),
    'ios':           ('window',  84, 102, 'iOS App',       {'kind': 'mobile', 'icon': 'ios'},            'Clients & Entry Points'),
    'android':       ('window',  84, 102, 'Android',       {'kind': 'mobile', 'icon': 'android'},        'Clients & Entry Points'),
    'flutter':       ('window',  84, 102, 'Flutter',       {'kind': 'mobile', 'icon': 'flutter'},        'Clients & Entry Points'),
    'cli':           ('window', 112,  76, 'CLI',           {'kind': 'terminal', 'icon': 'bash'},         'Clients & Entry Points'),
    'terminal':      ('window', 112,  76, 'Terminal',      {'kind': 'terminal'},                         'Clients & Entry Points'),
    'iot':           ('window',  96,  84, 'IoT Device',    {'kind': 'iot'},                              'Clients & Entry Points'),

    # 2 · Edge, Networking & Routing
    'dns':           ('gateway', 78,  78, 'DNS',           {'kind': 'dns'},                              'Edge & Networking'),
    'route53':       ('gateway', 78,  78, 'Route 53',      {'kind': 'dns', 'icon': 'route53'},           'Edge & Networking'),
    'cdn':           ('cloud',  140,  86, 'CDN',           {'kind': 'cdn'},                              'Edge & Networking'),
    'cloudflare':    ('cloud',  146,  86, 'Cloudflare',    {'kind': 'cdn', 'icon': 'cloudflare'},        'Edge & Networking'),
    'cloudfront':    ('cloud',  146,  86, 'CloudFront',    {'kind': 'cdn', 'icon': 'cloudfront'},        'Edge & Networking'),
    'fastly':        ('cloud',  140,  86, 'Fastly CDN',    {'kind': 'cdn', 'icon': 'fastly'},            'Edge & Networking'),
    'lb':            ('gateway', 94,  76, 'Load Balancer', {'kind': 'lb'},                               'Edge & Networking'),
    'alb':           ('gateway', 94,  76, 'ALB',           {'kind': 'lb', 'icon': 'alb'},                'Edge & Networking'),
    'nlb':           ('gateway', 94,  76, 'NLB',           {'kind': 'lb', 'icon': 'alb'},                'Edge & Networking'),
    'nginx':         ('gateway', 94,  76, 'Nginx',         {'kind': 'lb', 'icon': 'nginx'},              'Edge & Networking'),
    'haproxy':       ('gateway', 94,  76, 'HAProxy',       {'kind': 'lb', 'icon': 'haproxy'},            'Edge & Networking'),
    'envoy':         ('gateway', 94,  76, 'Envoy',         {'kind': 'lb', 'icon': 'envoy'},              'Edge & Networking'),
    'traefik':       ('gateway', 94,  76, 'Traefik',       {'kind': 'lb', 'icon': 'traefik'},            'Edge & Networking'),
    'gateway':       ('gateway', 84, 114, 'API\nGateway',  {'kind': 'gateway'},                          'Edge & Networking'),
    'apigateway':    ('gateway', 84, 114, 'API\nGateway',  {'kind': 'gateway', 'icon': 'apigateway'},    'Edge & Networking'),
    'kong':          ('gateway', 84, 114, 'Kong\nGW',      {'kind': 'gateway', 'icon': 'kong'},          'Edge & Networking'),
    'waf':           ('gateway', 86,  84, 'WAF',           {'kind': 'waf', 'icon': 'waf'},               'Edge & Networking'),
    'firewall':      ('gateway', 86,  84, 'Firewall',      {'kind': 'waf', 'icon': 'firewall'},          'Edge & Networking'),
    'istio':         ('gateway', 86,  72, 'Istio Mesh',    {'kind': 'mesh', 'icon': 'istio'},            'Edge & Networking'),
    'linkerd':       ('gateway', 86,  72, 'Linkerd',       {'kind': 'mesh', 'icon': 'linkerd'},          'Edge & Networking'),

    # 3 · Compute, Containers, Serverless & Data Processing
    'service':       ('service',144,  64, 'Service',       {'kind': 'api'},                              'Compute & Services'),
    'api':           ('service',144,  64, 'API Service',   {'kind': 'api'},                              'Compute & Services'),
    'nodejs':        ('service',144,  64, 'Node.js',       {'kind': 'api', 'icon': 'nodejs'},            'Compute & Services'),
    'nestjs':        ('service',144,  64, 'NestJS',        {'kind': 'api', 'icon': 'nestjs'},            'Compute & Services'),
    'python':        ('service',144,  64, 'Python',        {'kind': 'api', 'icon': 'python'},            'Compute & Services'),
    'fastapi':       ('service',144,  64, 'FastAPI',       {'kind': 'api', 'icon': 'fastapi'},           'Compute & Services'),
    'go':            ('service',144,  64, 'Go Service',    {'kind': 'api', 'icon': 'go'},                'Compute & Services'),
    'java':          ('service',144,  64, 'Java Service',  {'kind': 'api', 'icon': 'java'},              'Compute & Services'),
    'spring':        ('service',144,  64, 'Spring Boot',   {'kind': 'api', 'icon': 'spring'},            'Compute & Services'),
    'rust':          ('service',144,  64, 'Rust Service',  {'kind': 'api', 'icon': 'rust'},              'Compute & Services'),
    'dotnet':        ('service',144,  64, '.NET Service',  {'kind': 'api', 'icon': 'dotnet'},            'Compute & Services'),
    'graphql':       ('service',144,  64, 'GraphQL API',   {'kind': 'api', 'icon': 'graphql'},           'Compute & Services'),
    'grpc':          ('service',144,  64, 'gRPC Service',  {'kind': 'api', 'icon': 'grpc'},              'Compute & Services'),
    'docker':        ('service',144,  64, 'Container',     {'kind': 'container', 'icon': 'docker'},      'Compute & Services'),
    'kubernetes':    ('service',150,  64, 'K8s Pod',       {'kind': 'container', 'icon': 'kubernetes'},  'Compute & Services'),
    'ec2':           ('service',136,  64, 'EC2',           {'kind': 'api', 'icon': 'ec2'},               'Compute & Services'),
    'ecs':           ('service',136,  64, 'ECS',           {'kind': 'container', 'icon': 'ecs'},         'Compute & Services'),
    'eks':           ('service',136,  64, 'EKS',           {'kind': 'container', 'icon': 'eks'},         'Compute & Services'),
    'fn':            ('service',136,  62, 'Function',      {'kind': 'fn'},                               'Compute & Services'),
    'lambda':        ('service',136,  62, 'Lambda',        {'kind': 'fn', 'icon': 'lambda'},             'Compute & Services'),
    'cloudrun':      ('service',136,  62, 'Cloud Run',     {'kind': 'fn', 'icon': 'cloudrun'},           'Compute & Services'),
    'cloudfunctions':('service',148,  62, 'Cloud Fn',      {'kind': 'fn', 'icon': 'cloudfunctions'},     'Compute & Services'),
    'worker':        ('service',144,  64, 'Worker',        {'kind': 'worker'},                           'Compute & Services'),
    'cron':          ('service',136,  62, 'Cron Job',      {'kind': 'cron'},                             'Compute & Services'),
    'temporal':      ('service',148,  64, 'Temporal',      {'kind': 'worker', 'icon': 'temporal'},       'Compute & Services'),
    'airflow':       ('service',148,  64, 'Airflow',       {'kind': 'cron', 'icon': 'airflow'},          'Compute & Services'),
    'spark':         ('service',148,  64, 'Spark',         {'kind': 'etl', 'icon': 'spark'},             'Compute & Services'),
    'flink':         ('service',148,  64, 'Flink',         {'kind': 'etl', 'icon': 'flink'},             'Compute & Services'),
    'dbt':           ('service',136,  64, 'dbt',           {'kind': 'etl', 'icon': 'dbt'},               'Compute & Services'),
    'etl':           ('service',144,  64, 'ETL Job',       {'kind': 'etl'},                              'Compute & Services'),

    # 4 · Databases & Persistent Storage
    'sql':           ('db',      96,  94, 'SQL DB',        {'kind': 'sql'},                              'Databases & Storage'),
    'postgres':      ('db',      96,  94, 'PostgreSQL',    {'kind': 'sql', 'icon': 'postgres'},          'Databases & Storage'),
    'mysql':         ('db',      96,  94, 'MySQL',         {'kind': 'sql', 'icon': 'mysql'},             'Databases & Storage'),
    'mariadb':       ('db',      96,  94, 'MariaDB',       {'kind': 'sql', 'icon': 'mariadb'},           'Databases & Storage'),
    'sqlite':        ('db',      96,  94, 'SQLite',        {'kind': 'sql', 'icon': 'sqlite'},            'Databases & Storage'),
    'cockroachdb':   ('db',      96,  94, 'CockroachDB',   {'kind': 'sql', 'icon': 'cockroachdb'},       'Databases & Storage'),
    'rds':           ('db',      96,  94, 'AWS RDS',       {'kind': 'sql', 'icon': 'rds'},               'Databases & Storage'),
    'aurora':        ('db',      96,  94, 'Aurora',        {'kind': 'sql', 'icon': 'aurora'},            'Databases & Storage'),
    'supabase':      ('db',      96,  94, 'Supabase',      {'kind': 'sql', 'icon': 'supabase'},          'Databases & Storage'),
    'mongodb':       ('db',      96,  94, 'MongoDB',       {'kind': 'doc', 'icon': 'mongodb'},           'Databases & Storage'),
    'firestore':     ('db',      96,  94, 'Firestore',     {'kind': 'doc', 'icon': 'firestore'},         'Databases & Storage'),
    'dynamodb':      ('db',      96,  94, 'DynamoDB',      {'kind': 'kv',  'icon': 'dynamodb'},          'Databases & Storage'),
    'etcd':          ('db',      96,  94, 'etcd',          {'kind': 'kv',  'icon': 'etcd'},              'Databases & Storage'),
    'cassandra':     ('db',      96,  94, 'Cassandra',     {'kind': 'col', 'icon': 'cassandra'},         'Databases & Storage'),
    'scylladb':      ('db',      96,  94, 'ScyllaDB',      {'kind': 'col', 'icon': 'scylladb'},          'Databases & Storage'),
    'clickhouse':    ('db',      96,  94, 'ClickHouse',    {'kind': 'col', 'icon': 'clickhouse'},        'Databases & Storage'),
    'duckdb':        ('db',      96,  94, 'DuckDB',        {'kind': 'col', 'icon': 'duckdb'},            'Databases & Storage'),
    'snowflake':     ('db',      96,  94, 'Snowflake',     {'kind': 'col', 'icon': 'snowflake'},         'Databases & Storage'),
    'bigquery':      ('db',      96,  94, 'BigQuery',      {'kind': 'col', 'icon': 'bigquery'},          'Databases & Storage'),
    'redshift':      ('db',      96,  94, 'Redshift',      {'kind': 'col', 'icon': 'redshift'},          'Databases & Storage'),
    'elasticsearch': ('db',      96,  94, 'Elasticsearch', {'kind': 'search', 'icon': 'elasticsearch'},  'Databases & Storage'),
    'opensearch':    ('db',      96,  94, 'OpenSearch',    {'kind': 'search', 'icon': 'opensearch'},     'Databases & Storage'),
    'meilisearch':   ('db',      96,  94, 'Meilisearch',   {'kind': 'search', 'icon': 'meilisearch'},    'Databases & Storage'),
    'neo4j':         ('db',      96,  94, 'Neo4j',         {'kind': 'graph', 'icon': 'neo4j'},           'Databases & Storage'),
    'influxdb':      ('db',      96,  94, 'InfluxDB',      {'kind': 'ts', 'icon': 'influxdb'},           'Databases & Storage'),
    'timescaledb':   ('db',      96,  94, 'TimescaleDB',   {'kind': 'ts', 'icon': 'timescaledb'},        'Databases & Storage'),
    'qdrant':        ('db',      96,  94, 'Qdrant',        {'kind': 'vector', 'icon': 'qdrant'},         'Databases & Storage'),
    'pinecone':      ('db',      96,  94, 'Pinecone',      {'kind': 'vector', 'icon': 'pinecone'},       'Databases & Storage'),
    'milvus':        ('db',      96,  94, 'Milvus',        {'kind': 'vector', 'icon': 'milvus'},         'Databases & Storage'),
    'vectordb':      ('db',      96,  94, 'Vector DB',     {'kind': 'vector'},                           'Databases & Storage'),
    'disk':          ('db',     104,  58, 'Block Disk',    {'kind': 'disk'},                             'Databases & Storage'),
    's3':            ('bucket',  98,  86, 'S3 Bucket',     {'icon': 's3'},                               'Databases & Storage'),
    'gcs':           ('bucket',  98,  86, 'Cloud Storage', {'icon': 'gcs'},                              'Databases & Storage'),
    'minio':         ('bucket',  98,  86, 'MinIO',         {'icon': 'minio'},                            'Databases & Storage'),
    'bucket':        ('bucket',  98,  86, 'Object Store',  {},                                           'Databases & Storage'),

    # 5 · Caching & In-Memory
    'cache':         ('cache',  128,  72, 'Cache',         {},                                           'Caching & In-Memory'),
    'redis':         ('cache',  128,  72, 'Redis',         {'icon': 'redis'},                            'Caching & In-Memory'),
    'memcached':     ('cache',  134,  72, 'Memcached',     {'icon': 'memcached'},                        'Caching & In-Memory'),
    'valkey':        ('cache',  128,  72, 'Valkey',        {'icon': 'valkey'},                           'Caching & In-Memory'),
    'elasticache':   ('cache',  138,  72, 'ElastiCache',   {'icon': 'elasticache'},                      'Caching & In-Memory'),

    # 6 · Messaging, Streaming & EIP
    'queue':         ('queue',  166,  48, 'Queue',         {'kind': 'fifo'},                             'Messaging & Streaming'),
    'rabbitmq':      ('queue',  166,  48, 'RabbitMQ',      {'kind': 'fifo', 'icon': 'rabbitmq'},         'Messaging & Streaming'),
    'sqs':           ('queue',  166,  48, 'SQS',           {'kind': 'fifo', 'icon': 'sqs'},              'Messaging & Streaming'),
    'celery':        ('queue',  166,  48, 'Celery Queue',  {'kind': 'fifo', 'icon': 'celery'},           'Messaging & Streaming'),
    'bullmq':        ('queue',  166,  48, 'BullMQ',        {'kind': 'fifo', 'icon': 'redis'},            'Messaging & Streaming'),
    'dlq':           ('queue',  166,  48, 'DLQ',           {'kind': 'dlq'},                              'Messaging & Streaming'),
    'pubsub':        ('queue',  166,  48, 'Pub/Sub',       {'kind': 'pubsub', 'icon': 'pubsub'},         'Messaging & Streaming'),
    'sns':           ('queue',  166,  48, 'AWS SNS',       {'kind': 'pubsub', 'icon': 'sns'},            'Messaging & Streaming'),
    'eventbridge':   ('queue',  166,  48, 'EventBridge',   {'kind': 'pubsub', 'icon': 'eventbridge'},    'Messaging & Streaming'),
    'nats':          ('queue',  166,  48, 'NATS',          {'kind': 'pubsub', 'icon': 'nats'},           'Messaging & Streaming'),
    'stream':        ('pipe',   166,  50, 'Stream',        {'segments': 3},                              'Messaging & Streaming'),
    'kafka':         ('pipe',   166,  50, 'Kafka',         {'segments': 3, 'icon': 'kafka'},             'Messaging & Streaming'),
    'kinesis':       ('pipe',   166,  50, 'Kinesis',       {'segments': 3, 'icon': 'kinesis'},           'Messaging & Streaming'),
    'pulsar':        ('pipe',   166,  50, 'Pulsar',        {'segments': 3, 'icon': 'pulsar'},            'Messaging & Streaming'),
    'cdc':           ('service',136,  58, 'CDC',           {'kind': 'cdc'},                              'Messaging & Streaming'),

    # 7 & 8 · Resilience, Coordination & Security
    'ratelimit':     ('gateway', 90,  82, 'Rate Limiter',  {'kind': 'ratelimit'},                        'Resilience & Security'),
    'breaker':       ('gateway', 98,  66, 'Circuit\nBreaker', {'kind': 'breaker'},                       'Resilience & Security'),
    'lock':          ('service',134,  58, 'Dist. Lock',    {'kind': 'lock'},                             'Resilience & Security'),
    'consul':        ('service',134,  58, 'Consul',        {'kind': 'lock', 'icon': 'consul'},           'Resilience & Security'),
    'vault':         ('service',134,  58, 'Vault',         {'kind': 'vault', 'icon': 'vault'},           'Resilience & Security'),
    'kms':           ('service',134,  58, 'KMS',           {'kind': 'vault', 'icon': 'kms'},             'Resilience & Security'),
    'secretsmanager':('service',148,  58, 'Secrets Mgr',   {'kind': 'vault', 'icon': 'secretsmanager'},  'Resilience & Security'),
    'auth':          ('gateway', 88,  84, 'Auth / IdP',    {'kind': 'auth'},                             'Resilience & Security'),
    'auth0':         ('gateway', 88,  84, 'Auth0',         {'kind': 'auth', 'icon': 'auth0'},            'Resilience & Security'),
    'keycloak':      ('gateway', 88,  84, 'Keycloak',      {'kind': 'auth', 'icon': 'keycloak'},         'Resilience & Security'),
    'okta':          ('gateway', 88,  84, 'Okta',          {'kind': 'auth', 'icon': 'okta'},             'Resilience & Security'),
    'cognito':       ('gateway', 88,  84, 'Cognito',       {'kind': 'auth', 'icon': 'cognito'},          'Resilience & Security'),
    'oauth':         ('gateway', 88,  84, 'OAuth 2.0',     {'kind': 'auth', 'icon': 'oauth'},            'Resilience & Security'),
    'iam':           ('gateway', 88,  84, 'IAM',           {'kind': 'auth', 'icon': 'iam'},              'Resilience & Security'),

    # 9 · Observability & Telemetry
    'metrics':       ('monitor',144,  62, 'Metrics',       {'kind': 'metrics'},                          'Observability'),
    'prometheus':    ('monitor',148,  62, 'Prometheus',    {'kind': 'metrics', 'icon': 'prometheus'},    'Observability'),
    'grafana':       ('monitor',144,  62, 'Grafana',       {'kind': 'metrics', 'icon': 'grafana'},       'Observability'),
    'datadog':       ('monitor',144,  62, 'Datadog',       {'kind': 'metrics', 'icon': 'datadog'},       'Observability'),
    'cloudwatch':    ('monitor',150,  62, 'CloudWatch',    {'kind': 'metrics', 'icon': 'cloudwatch'},    'Observability'),
    'logs':          ('monitor',140,  62, 'Log Store',     {'kind': 'logs'},                             'Observability'),
    'sentry':        ('monitor',140,  62, 'Sentry',        {'kind': 'logs', 'icon': 'sentry'},           'Observability'),
    'kibana':        ('monitor',140,  62, 'Kibana',        {'kind': 'logs', 'icon': 'kibana'},           'Observability'),
    'splunk':        ('monitor',140,  62, 'Splunk',        {'kind': 'logs', 'icon': 'splunk'},           'Observability'),
    'fluentd':       ('monitor',140,  62, 'Fluentd',       {'kind': 'logs', 'icon': 'fluentd'},          'Observability'),
    'trace':         ('monitor',144,  62, 'Tracing',       {'kind': 'trace'},                            'Observability'),
    'opentelemetry': ('monitor',154,  62, 'OpenTelemetry', {'kind': 'trace', 'icon': 'opentelemetry'},   'Observability'),
    'jaeger':        ('monitor',140,  62, 'Jaeger',        {'kind': 'trace', 'icon': 'jaeger'},          'Observability'),
    'alert':         ('monitor',136,  62, 'Alerting',      {'kind': 'alert'},                            'Observability'),
    'pagerduty':     ('monitor',144,  62, 'PagerDuty',     {'kind': 'alert', 'icon': 'pagerduty'},       'Observability'),

    # 10 · AI, ML, RAG & External SaaS
    'llm':           ('ai',     144,  64, 'LLM',           {'kind': 'llm'},                              'AI, ML & External'),
    'openai':        ('ai',     144,  64, 'OpenAI',        {'kind': 'llm', 'icon': 'openai'},            'AI, ML & External'),
    'anthropic':     ('ai',     148,  64, 'Anthropic',     {'kind': 'llm', 'icon': 'anthropic'},         'AI, ML & External'),
    'claude':        ('ai',     144,  64, 'Claude',        {'kind': 'llm', 'icon': 'claude'},            'AI, ML & External'),
    'gemini':        ('ai',     144,  64, 'Gemini',        {'kind': 'llm', 'icon': 'gemini'},            'AI, ML & External'),
    'ollama':        ('ai',     144,  64, 'Ollama',        {'kind': 'llm', 'icon': 'ollama'},            'AI, ML & External'),
    'vllm':          ('ai',     144,  64, 'vLLM',          {'kind': 'llm', 'icon': 'vllm'},              'AI, ML & External'),
    'huggingface':   ('ai',     154,  64, 'Hugging Face',  {'kind': 'llm', 'icon': 'huggingface'},       'AI, ML & External'),
    'pytorch':       ('ai',     144,  64, 'PyTorch',       {'kind': 'llm', 'icon': 'pytorch'},           'AI, ML & External'),
    'agent':         ('ai',     148,  66, 'AI Agent',      {'kind': 'agent'},                            'AI, ML & External'),
    'langchain':     ('ai',     150,  66, 'LangChain',     {'kind': 'agent', 'icon': 'langchain'},       'AI, ML & External'),
    'embed':         ('ai',     148,  62, 'Embeddings',    {'kind': 'embed'},                            'AI, ML & External'),
    'guardrail':     ('ai',     148,  62, 'Guardrail',     {'kind': 'guardrail'},                        'AI, ML & External'),
    'mcp':           ('service',144,  62, 'MCP Server',    {'kind': 'tool', 'icon': 'mcp'},              'AI, ML & External'),
    'stripe':        ('cloud',  138,  82, 'Stripe',        {'icon': 'stripe', 'dashed': True},           'AI, ML & External'),
    'google':        ('cloud',  138,  82, 'Google',        {'icon': 'google', 'dashed': True},           'AI, ML & External'),
    'twilio':        ('cloud',  138,  82, 'Twilio',        {'icon': 'twilio', 'dashed': True},           'AI, ML & External'),
    'slack':         ('cloud',  138,  82, 'Slack',         {'icon': 'slack', 'dashed': True},            'AI, ML & External'),
    'github':        ('cloud',  138,  82, 'GitHub',        {'icon': 'github', 'dashed': True},           'AI, ML & External'),
    'external':      ('cloud',  138,  82, 'External API',  {'dashed': True},                             'AI, ML & External'),

    # 11 · Hardware, Infrastructure & HPC (`rack`)
    'server':        ('rack',    92, 104, 'Server',        {'kind': 'server'},                           'Hardware & Infra'),
    'baremetal':     ('rack',    92, 104, 'Bare Metal',    {'kind': 'server', 'icon': 'linux'},          'Hardware & Infra'),
    'linux':         ('rack',    92, 104, 'Linux Host',    {'kind': 'server', 'icon': 'linux'},          'Hardware & Infra'),
    'ubuntu':        ('rack',    92, 104, 'Ubuntu Server', {'kind': 'server', 'icon': 'ubuntu'},         'Hardware & Infra'),
    'debian':        ('rack',    92, 104, 'Debian Host',   {'kind': 'server', 'icon': 'debian'},         'Hardware & Infra'),
    'gpu':           ('rack',   108,  86, 'GPU Node',      {'kind': 'gpu', 'icon': 'nvidia'},            'Hardware & Infra'),
    'nvidia':        ('rack',   108,  86, 'NVIDIA GPU',    {'kind': 'gpu', 'icon': 'nvidia'},            'Hardware & Infra'),
    'tpu':           ('rack',   108,  86, 'TPU Node',      {'kind': 'gpu', 'icon': 'gcp'},               'Hardware & Infra'),
    'amd':           ('rack',   108,  86, 'AMD GPU',       {'kind': 'gpu', 'icon': 'amd'},               'Hardware & Infra'),
    'intel':         ('rack',   108,  86, 'Intel Host',    {'kind': 'gpu', 'icon': 'intel'},             'Hardware & Infra'),
    'vm':            ('rack',   118,  76, 'VM Host',       {'kind': 'vm'},                               'Hardware & Infra'),
    'hypervisor':    ('rack',   118,  76, 'Hypervisor',    {'kind': 'vm'},                               'Hardware & Infra'),
    'bastion':       ('rack',    94, 102, 'Bastion Host',  {'kind': 'bastion'},                          'Hardware & Infra'),

    # 12 · Network Topology L2/L3 & Perimeter (`net`)
    'router':        ('net',     84,  84, 'Router',        {'kind': 'router'},                           'Network Topology'),
    'cisco':         ('net',     84,  84, 'Cisco Router',  {'kind': 'router', 'icon': 'cisco'},          'Network Topology'),
    'switch':        ('net',    126,  62, 'L2 Switch',     {'kind': 'switch'},                           'Network Topology'),
    'netfirewall':   ('net',    106,  74, 'Firewall',      {'kind': 'firewall'},                         'Network Topology'),
    'pfsense':       ('net',    106,  74, 'pfSense FW',    {'kind': 'firewall', 'icon': 'pfsense'},      'Network Topology'),
    'vpn':           ('net',    134,  58, 'VPN Tunnel',    {'kind': 'vpn'},                              'Network Topology'),
    'wireguard':     ('net',    134,  58, 'WireGuard',     {'kind': 'vpn', 'icon': 'wireguard'},         'Network Topology'),
    'tailscale':     ('net',    134,  58, 'Tailscale',     {'kind': 'vpn', 'icon': 'tailscale'},         'Network Topology'),
    'openvpn':       ('net',    134,  58, 'OpenVPN',       {'kind': 'vpn', 'icon': 'openvpn'},           'Network Topology'),
    'nat':           ('net',    116,  64, 'NAT Gateway',   {'kind': 'nat'},                              'Network Topology'),

    # 13 · Enterprise Integration Patterns (`eip`)
    'eip-router':    ('eip',    108,  72, 'Msg Router',    {'kind': 'router'},                           'EIP Messaging'),
    'splitter':      ('eip',    114,  72, 'Splitter',      {'kind': 'splitter'},                         'EIP Messaging'),
    'aggregator':    ('eip',    114,  72, 'Aggregator',    {'kind': 'aggregator'},                       'EIP Messaging'),
    'filter':        ('eip',    104,  74, 'Msg Filter',    {'kind': 'filter'},                           'EIP Messaging'),
    'wiretap':       ('eip',    114,  72, 'Wire Tap',      {'kind': 'wiretap'},                          'EIP Messaging'),
    'webhook':       ('eip',     96,  74, 'Webhook',       {'kind': 'webhook'},                          'EIP Messaging'),

    # 14 · DevOps, Git, CI/CD, Registries & Feature Flags (`repo`)
    'git':           ('repo',   112,  76, 'Git Repo',      {'kind': 'git', 'icon': 'git'},               'DevOps & CI/CD'),
    'gitlab':        ('repo',   112,  76, 'GitLab',        {'kind': 'git', 'icon': 'gitlab'},            'DevOps & CI/CD'),
    'bitbucket':     ('repo',   112,  76, 'Bitbucket',     {'kind': 'git', 'icon': 'bitbucket'},         'DevOps & CI/CD'),
    'pipeline':      ('repo',   148,  56, 'CI/CD Pipeline',{'kind': 'pipeline'},                         'DevOps & CI/CD'),
    'githubactions': ('repo',   148,  56, 'GH Actions',    {'kind': 'pipeline', 'icon': 'githubactions'},'DevOps & CI/CD'),
    'jenkins':       ('repo',   148,  56, 'Jenkins',       {'kind': 'pipeline', 'icon': 'jenkins'},      'DevOps & CI/CD'),
    'argocd':        ('repo',   148,  56, 'Argo CD',       {'kind': 'pipeline', 'icon': 'argo'},         'DevOps & CI/CD'),
    'circleci':      ('repo',   148,  56, 'CircleCI',      {'kind': 'pipeline', 'icon': 'circleci'},     'DevOps & CI/CD'),
    'ansible':       ('repo',   148,  56, 'Ansible',       {'kind': 'pipeline', 'icon': 'ansible'},      'DevOps & CI/CD'),
    'terraform':     ('repo',   148,  56, 'Terraform',     {'kind': 'pipeline', 'icon': 'terraform'},    'DevOps & CI/CD'),
    'pulumi':        ('repo',   148,  56, 'Pulumi',        {'kind': 'pipeline', 'icon': 'pulumi'},       'DevOps & CI/CD'),
    'flyway':        ('repo',   148,  56, 'Flyway',        {'kind': 'pipeline', 'icon': 'flyway'},       'DevOps & CI/CD'),
    'registry':      ('repo',    96,  86, 'Registry',      {'kind': 'registry'},                         'DevOps & CI/CD'),
    'harbor':        ('repo',    96,  86, 'Harbor',        {'kind': 'registry', 'icon': 'harbor'},       'DevOps & CI/CD'),
    'npm':           ('repo',    96,  86, 'npm Registry',  {'kind': 'registry', 'icon': 'npm'},          'DevOps & CI/CD'),
    'pypi':          ('repo',    96,  86, 'PyPI',          {'kind': 'registry', 'icon': 'pypi'},         'DevOps & CI/CD'),
    'helm':          ('repo',    96,  86, 'Helm Chart',    {'kind': 'registry', 'icon': 'helm'},         'DevOps & CI/CD'),
    'flag':          ('repo',   116,  56, 'Feature Flag',  {'kind': 'flag'},                             'DevOps & CI/CD'),
    'launchdarkly':  ('repo',   116,  56, 'LaunchDarkly',  {'kind': 'flag', 'icon': 'launchdarkly'},     'DevOps & CI/CD'),
    'posthog':       ('repo',   116,  56, 'PostHog',       {'kind': 'flag', 'icon': 'posthog'},          'DevOps & CI/CD'),

    # 15 · Data Platform, Lakehouse, BI & MLOps (`lake`)
    'warehouse':     ('lake',   114,  86, 'Data Warehouse',{'kind': 'warehouse'},                        'Data Platform & BI'),
    'lakehouse':     ('lake',   118,  88, 'Lakehouse',     {'kind': 'lakehouse'},                        'Data Platform & BI'),
    'databricks':    ('lake',   118,  88, 'Databricks',    {'kind': 'lakehouse', 'icon': 'databricks'},  'Data Platform & BI'),
    'trino':         ('lake',   114,  86, 'Trino',         {'kind': 'warehouse', 'icon': 'trino'},       'Data Platform & BI'),
    'presto':        ('lake',   114,  86, 'Presto',        {'kind': 'warehouse', 'icon': 'presto'},      'Data Platform & BI'),
    'bi':            ('lake',   126,  78, 'BI Dashboard',  {'kind': 'bi'},                               'Data Platform & BI'),
    'superset':      ('lake',   126,  78, 'Superset',      {'kind': 'bi', 'icon': 'superset'},           'Data Platform & BI'),
    'metabase':      ('lake',   126,  78, 'Metabase',      {'kind': 'bi', 'icon': 'metabase'},           'Data Platform & BI'),
    'tableau':       ('lake',   126,  78, 'Tableau',       {'kind': 'bi', 'icon': 'tableau'},            'Data Platform & BI'),
    'looker':        ('lake',   126,  78, 'Looker',        {'kind': 'bi', 'icon': 'looker'},             'Data Platform & BI'),
    'powerbi':       ('lake',   126,  78, 'Power BI',      {'kind': 'bi', 'icon': 'powerbi'},            'Data Platform & BI'),
    'featurestore':  ('lake',   132,  72, 'Feature Store', {'kind': 'featurestore'},                     'Data Platform & BI'),
    'mlflow':        ('lake',   132,  72, 'MLflow',        {'kind': 'featurestore', 'icon': 'mlflow'},   'Data Platform & BI'),
    'wandb':         ('lake',   132,  72, 'W&B',           {'kind': 'featurestore', 'icon': 'wandb'},    'Data Platform & BI'),
    'airbyte':       ('service',148,  64, 'Airbyte',       {'kind': 'etl', 'icon': 'airbyte'},           'Data Platform & BI'),
    'prefect':       ('service',148,  64, 'Prefect',       {'kind': 'cron', 'icon': 'prefect'},          'Data Platform & BI'),
    'ray':           ('service',144,  64, 'Ray Cluster',   {'kind': 'worker', 'icon': 'ray'},            'Data Platform & BI'),
    'hasura':        ('service',144,  64, 'Hasura',        {'kind': 'api', 'icon': 'hasura'},            'Data Platform & BI'),
    'prisma':        ('service',144,  64, 'Prisma ORM',    {'kind': 'api', 'icon': 'prisma'},            'Data Platform & BI'),

    # 16 · Immutable Ledger, WAL & Consensus (`ledger`)
    'blockchain':    ('ledger', 156,  54, 'Blockchain',    {'kind': 'blockchain'},                       'Ledger & Consensus'),
    'ledger':        ('ledger', 156,  54, 'Audit Ledger',  {'kind': 'blockchain'},                       'Ledger & Consensus'),
    'ethereum':      ('ledger', 156,  54, 'Ethereum',      {'kind': 'blockchain', 'icon': 'ethereum'},   'Ledger & Consensus'),
    'chainlink':     ('ledger', 156,  54, 'Chainlink',     {'kind': 'blockchain', 'icon': 'chainlink'},  'Ledger & Consensus'),
    'wal':           ('ledger', 160,  50, 'WAL / Raft Log',{'kind': 'wal'},                              'Ledger & Consensus'),
    'merkle':        ('ledger', 112,  84, 'Merkle Tree',   {'kind': 'merkle'},                           'Ledger & Consensus'),

    # 17 · Cloud-Native / CNCF Orchestration (`cluster`)
    'pod':           ('cluster',108,  86, 'K8s Pod',       {'kind': 'pod', 'icon': 'kubernetes'},        'Orchestration & Fleet'),
    'controlplane':  ('cluster',114,  86, 'Control Plane', {'kind': 'controlplane', 'icon': 'kubernetes'},'Orchestration & Fleet'),
    'rancher':       ('cluster',114,  86, 'Rancher',       {'kind': 'controlplane', 'icon': 'rancher'},  'Orchestration & Fleet'),
    'openshift':     ('cluster',114,  86, 'OpenShift',     {'kind': 'controlplane', 'icon': 'openshift'},'Orchestration & Fleet'),
    'nomad':         ('cluster',114,  86, 'Nomad',         {'kind': 'controlplane', 'icon': 'nomad'},    'Orchestration & Fleet'),
    'nodegroup':     ('cluster',142,  78, 'Auto-Scaling',  {'kind': 'nodegroup'},                        'Orchestration & Fleet'),
    'fly':           ('cluster',142,  78, 'Fly.io Fleet',  {'kind': 'nodegroup', 'icon': 'fly'},         'Orchestration & Fleet'),
    'railway':       ('cluster',142,  78, 'Railway',       {'kind': 'nodegroup', 'icon': 'railway'},     'Orchestration & Fleet'),
    'render':        ('cluster',142,  78, 'Render',        {'kind': 'nodegroup', 'icon': 'render'},      'Orchestration & Fleet'),

    # 18 · Realtime Channels, Event Bus & IPC (`bus`)
    'eventbus':      ('bus',    220,  50, 'Event Bus',     {'kind': 'eventbus'},                         'Channels & IPC'),
    'websocket':     ('bus',    136,  54, 'WebSocket',     {'kind': 'socket', 'icon': 'websocket'},      'Channels & IPC'),
    'socketio':      ('bus',    136,  54, 'Socket.IO',     {'kind': 'socket', 'icon': 'socketio'},       'Channels & IPC'),
    'webrtc':        ('bus',    136,  54, 'WebRTC',        {'kind': 'socket', 'icon': 'webrtc'},         'Channels & IPC'),
    'mqtt':          ('bus',    136,  54, 'MQTT Broker',   {'kind': 'socket', 'icon': 'mqtt'},           'Channels & IPC'),
    'ringbuffer':    ('bus',     92,  92, 'Ring Buffer',   {'kind': 'ipc'},                              'Channels & IPC'),
    'shm':           ('bus',     92,  92, 'Shared Memory', {'kind': 'ipc'},                              'Channels & IPC'),

    # 22 · AI & Agentic Systems Pack (`ai`, `db`, `rack` — Phase P10C)
    'llm-core':        ('ai',   152,  64, 'LLM Core',        {'kind': 'core', 'color': 'cyan'},          'AI & Agentic Systems'),
    'ai-agent':        ('ai',   152,  64, 'AI Agent',        {'kind': 'loop', 'color': 'l6'},            'AI & Agentic Systems'),
    'vector-db':       ('db',   108,  86, 'Vector DB',       {'kind': 'vector', 'color': 'indigo'},      'AI & Agentic Systems'),
    'tensor':          ('ai',   138,  72, 'Tensor [B,T,D]',  {'kind': 'tensor', 'color': 'cyan'},        'AI & Agentic Systems'),
    'mcp-server':      ('ai',   152,  60, 'MCP Server',      {'kind': 'mcp', 'color': 'orange'},         'AI & Agentic Systems'),
    'tool-plug':       ('ai',   144,  58, 'Tool Plug',       {'kind': 'mcp', 'color': 'gold'},           'AI & Agentic Systems'),
    'rag-chunker':     ('ai',   152,  60, 'RAG Chunker',     {'kind': 'chunker', 'color': 'emerald'},    'AI & Agentic Systems'),
    'eval-judge':      ('ai',   148,  60, 'Eval Judge',      {'kind': 'eval', 'color': 'l3'},            'AI & Agentic Systems'),
    'gpu-cluster':     ('rack', 112,  88, 'GPU Cluster',     {'kind': 'gpu', 'color': 'emerald'},        'AI & Agentic Systems'),
    'prompt-template': ('ai',   156,  58, 'Prompt Template', {'kind': 'chunker', 'color': 'l4'},         'AI & Agentic Systems'),
    'memory-store':    ('ai',   150,  60, 'Agent Memory',    {'kind': 'eval', 'color': 'indigo'},        'AI & Agentic Systems'),
    'router-llm':      ('ai',   150,  62, 'Model Router',    {'kind': 'core', 'color': 'magenta'},       'AI & Agentic Systems'),
    'embedding-model': ('ai',   156,  62, 'Embeddings',      {'kind': 'embed', 'color': 'l3'},           'AI & Agentic Systems'),
    'fine-tune':       ('ai',   148,  62, 'Fine-Tuning',     {'kind': 'core', 'color': 'orange'},        'AI & Agentic Systems'),

    # 23 · Hardware, Devices & Network Edge (`window`, `rack`, `net` — Phase P10C)
    'laptop':          ('window', 132, 86, 'Laptop',         {'kind': 'laptop'},                         'Hardware & Edge'),
    'smartphone':      ('window',  82, 114,'Smartphone',     {'kind': 'mobile'},                         'Hardware & Edge'),
    'tablet':          ('window', 124, 86, 'Tablet',         {'kind': 'tablet'},                         'Hardware & Edge'),
    'desktop':         ('window', 136, 94, 'Desktop',        {'kind': 'desktop'},                        'Hardware & Edge'),
    'server-rack':     ('rack',    96, 96, 'Server Rack',    {'kind': 'server'},                         'Hardware & Edge'),
    'firewall-wall':   ('net',    114, 78, 'Firewall',       {'kind': 'firewall', 'color': 'err'},       'Hardware & Edge'),
    'net-router':      ('net',     88, 88, 'Core Router',    {'kind': 'router', 'color': 'l6'},          'Hardware & Edge'),
    'net-switch':      ('net',    124, 68, 'L2 Switch',      {'kind': 'switch', 'color': 'l4'},          'Hardware & Edge'),
    'iot-sensor':      ('window', 102, 88, 'IoT Sensor',     {'kind': 'iot', 'color': 'emerald'},        'Hardware & Edge'),
    'satellite':       ('net',    118, 84, 'Satellite Link', {'kind': 'satellite', 'color': 'cyan'},     'Hardware & Edge'),
}

# 19-21 · Cloud Provider-Native Services (AWS / GCP / Azure via `ve_cloud.m_cloudsvc`)
import ve_cloud as _VCLD  # noqa: E402
PRESETS.update(_VCLD.cloud_presets_table())

PRESET_ALIASES = {
    'postgresql': 'postgres', 'pg': 'postgres', 'mongo': 'mongodb', 'es': 'elasticsearch',
    'elastic': 'elasticsearch', 'k8s': 'kubernetes', 'rmq': 'rabbitmq', 'node': 'nodejs',
    'apigw': 'apigateway', 'api-gateway': 'apigateway', 'elb': 'alb', 'web': 'webapp',
    'phone': 'mobile', 'apple': 'ios', 'otel': 'opentelemetry', 'prom': 'prometheus',
    'hf': 'huggingface', 'circuitbreaker': 'breaker', 'circuit-breaker': 'breaker',
    'rate-limiter': 'ratelimit', 'ratelimiter': 'ratelimit', 'mq': 'queue',
    'load-balancer': 'lb', 'loadbalancer': 'lb', 'object-storage': 'bucket',
    'blob': 'bucket', 'storage': 'bucket', 'db': 'sql', 'database': 'sql',
    'function': 'fn', 'serverless': 'fn', 'scheduler': 'cron', 'ai': 'llm',
    'thirdparty': 'external', '3rdparty': 'external', 'pub-sub': 'pubsub',
    'dead-letter': 'dlq', 'deadletter': 'dlq',
    'bare-metal': 'baremetal', 'host': 'server', 'jumpbox': 'bastion', 'jump-host': 'bastion',
    'l2-switch': 'switch', 'l3-router': 'router', 'nat-gateway': 'nat', 'wg': 'wireguard',
    'content-router': 'eip-router', 'msg-filter': 'filter', 'wire-tap': 'wiretap',
    'git-repo': 'git', 'repo': 'git', 'cicd': 'pipeline', 'ci-cd': 'pipeline', 'ci': 'pipeline',
    'argo': 'argocd', 'github-actions': 'githubactions', 'ecr': 'registry', 'ghcr': 'registry',
    'container-registry': 'registry', 'artifact-registry': 'registry', 'feature-flag': 'flag',
    'data-warehouse': 'warehouse', 'dwh': 'warehouse', 'delta-lake': 'lakehouse', 'iceberg': 'lakehouse',
    'dashboard': 'bi', 'power-bi': 'powerbi', 'feature-store': 'featurestore', 'w&b': 'wandb',
    'eth': 'ethereum', 'audit-log': 'ledger', 'raft-log': 'wal', 'write-ahead-log': 'wal',
    'k8s-pod': 'pod', 'control-plane': 'controlplane', 'asg': 'nodegroup', 'autoscaling': 'nodegroup',
    'node-pool': 'nodegroup', 'event-bus': 'eventbus', 'ws': 'websocket', 'socket': 'websocket',
    'socket.io': 'socketio', 'ipc': 'ringbuffer', 'ring-buffer': 'ringbuffer', 'shared-memory': 'shm',
    # v6 Cloud Provider short aliases (AWS / GCP / Azure)
    'fargate': 'aws-fargate', 'stepfunctions': 'aws-stepfunctions', 'step-functions': 'aws-stepfunctions',
    'bedrock': 'aws-bedrock', 'sagemaker': 'aws-sagemaker', 'athena': 'aws-athena', 'glue': 'aws-glue',
    'msk': 'aws-msk', 'xray': 'aws-xray', 'x-ray': 'aws-xray', 'cloudtrail': 'aws-cloudtrail',
    'guardduty': 'aws-guardduty', 'transitgateway': 'aws-transitgateway', 'transit-gateway': 'aws-transitgateway',
    'privatelink': 'aws-privatelink', 'directconnect': 'aws-directconnect', 'ebs': 'aws-ebs', 'efs': 'aws-efs',
    'glacier': 'aws-glacier', 'fsx': 'aws-fsx', 'documentdb': 'aws-documentdb', 'neptune': 'aws-neptune',
    'timestream': 'aws-timestream', 'appsync': 'aws-appsync', 'codepipeline': 'aws-codepipeline',
    'amplify': 'aws-amplify', 'lightsail': 'aws-lightsail', 'beanstalk': 'aws-beanstalk',
    'igw': 'aws-internet-gateway', 'internet-gateway': 'aws-internet-gateway',
    'vpc-endpoint': 'aws-vpc-endpoint', 'vpce': 'aws-vpc-endpoint', 'vpc-lattice': 'aws-vpc-lattice',
    'global-accelerator': 'aws-global-accelerator', 'network-firewall': 'aws-network-firewall',
    'oac': 'aws-origin-access-control', 'origin-access-control': 'aws-origin-access-control',
    'organizations': 'aws-organizations', 'identity-center': 'aws-identity-center', 'aws-sso': 'aws-identity-center',
    'acm': 'aws-acm', 'security-hub': 'aws-security-hub', 'inspector': 'aws-inspector', 'macie': 'aws-macie',
    'ssm': 'aws-ssm', 'systems-manager': 'aws-ssm', 'ssm-parameter': 'aws-ssm-parameter',
    'parameter-store': 'aws-ssm-parameter', 'bedrock-guardrail': 'aws-bedrock-guardrail',
    'cw-logs': 'aws-cloudwatch-logs', 'cloudwatch-logs': 'aws-cloudwatch-logs',
    'cw-alarm': 'aws-cloudwatch-alarm', 'cloudwatch-alarm': 'aws-cloudwatch-alarm',
    'managed-grafana': 'aws-managed-grafana', 'aws-config': 'aws-config',
    'codebuild': 'aws-codebuild', 'codedeploy': 'aws-codedeploy', 'codecommit': 'aws-codecommit',
    'cloudformation': 'aws-cloudformation', 'appconfig': 'aws-appconfig', 'aws-backup': 'aws-backup',
    'ses': 'aws-ses', 'firehose': 'aws-firehose', 'kinesis-firehose': 'aws-firehose',
    'dms': 'aws-dms', 'emr': 'aws-emr', 'lake-formation': 'aws-lake-formation',
    'quicksight': 'aws-quicksight', 'transfer-family': 'aws-transfer-family', 'iot-core': 'aws-iot-core',
    'memorydb': 'aws-memorydb', 'aws-asg': 'aws-auto-scaling-group',
    'aws-api-gateway': 'aws-apigateway', 'aws-route-53': 'aws-route53',
    'aws-secrets-manager': 'aws-secretsmanager', 'aws-step-functions': 'aws-stepfunctions',
    'gce': 'gcp-gce', 'gke': 'gcp-gke', 'cloudsql': 'gcp-cloudsql', 'cloud-sql': 'gcp-cloudsql',
    'spanner': 'gcp-spanner', 'bigtable': 'gcp-bigtable', 'alloydb': 'gcp-alloydb',
    'memorystore': 'gcp-memorystore', 'filestore': 'gcp-filestore', 'dataflow': 'gcp-dataflow',
    'dataproc': 'gcp-dataproc', 'composer': 'gcp-composer', 'vertexai': 'gcp-vertexai', 'vertex-ai': 'gcp-vertexai',
    'cloudtasks': 'gcp-cloudtasks', 'cloudscheduler': 'gcp-cloudscheduler', 'eventarc': 'gcp-eventarc',
    'cloudarmor': 'gcp-cloudarmor', 'cloud-armor': 'gcp-cloudarmor', 'apigee': 'gcp-apigee',
    'cloudnat': 'gcp-cloudnat', 'cloudvpn': 'gcp-cloudvpn', 'clouddns': 'gcp-clouddns',
    'cloudbuild': 'gcp-cloudbuild', 'appengine': 'gcp-appengine', 'app-engine': 'gcp-appengine',
    'aks': 'azure-aks', 'cosmosdb': 'azure-cosmosdb', 'cosmos-db': 'azure-cosmosdb',
    'servicebus': 'azure-servicebus', 'service-bus': 'azure-servicebus', 'eventhubs': 'azure-eventhubs',
    'event-hubs': 'azure-eventhubs', 'eventgrid': 'azure-eventgrid', 'event-grid': 'azure-eventgrid',
    'logicapps': 'azure-logicapps', 'signalr': 'azure-signalr', 'frontdoor': 'azure-frontdoor',
    'front-door': 'azure-frontdoor', 'appgw': 'azure-appgw', 'apim': 'azure-apim',
    'keyvault': 'azure-keyvault', 'key-vault': 'azure-keyvault', 'entraid': 'azure-entraid',
    'entra-id': 'azure-entraid', 'synapse': 'azure-synapse', 'datafactory': 'azure-datafactory',
    'appservice': 'azure-appservice', 'app-service': 'azure-appservice', 'containerapps': 'azure-containerapps',
    'appinsights': 'azure-appinsights', 'aifoundry': 'azure-aifoundry', 'acr': 'azure-acr',
    'azure-blob-storage': 'azure-blob',
    # v7 AI/Agentic & Hardware aliases
    'mcp': 'mcp-server', 'chunker': 'rag-chunker', 'judge': 'eval-judge', 'evals': 'eval-judge',
    'h100': 'gpu-cluster', 'tpu': 'gpu-cluster', 'macbook': 'laptop', 'workstation': 'desktop',
    'ipad': 'tablet', 'satlink': 'satellite',
}


def preset_meta(name):
    """Return `(provider, category, default_color)` for a preset name/alias, or None."""
    key, entry = resolve_preset(name)
    if key is None or entry is None:
        return None
    cm = _VCLD.cloud_preset_meta(key)
    if cm is not None:
        return cm
    return None


def _near_names(word: str, names) -> list[str]:
    """Up to three names that are a misspelling of `word`, or share a whole part with it (`cdn-edge`: `cdn`)."""
    word = word.strip().lower()
    parts = set(word.split('-'))

    def score(name: str) -> float:
        related = parts & set(name.split('-')) or name.startswith(word) or word.startswith(name)
        return difflib.SequenceMatcher(None, word, name).ratio() + 0.3 * bool(related)

    ranked = sorted(((score(n), n) for n in set(names)), key=lambda it: (-it[0], it[1]))
    return [n for s, n in ranked[:3] if s >= 0.72]


def name_hint(word: str, kind: str, icons) -> str:
    """What to write instead of a preset or an icon (`kind`) called `word` that does not exist."""
    presets = [*PRESETS, *PRESET_ALIASES]
    if near := _near_names(word, presets if kind == 'preset' else icons):
        return f" Did you mean: {', '.join(near)}?"
    if kind == 'preset':
        if near := _near_names(word, icons):
            return f' There is an icon: {{"t":"service","icon":"{near[0]}"}}.'
        return ' No product is called that; a shape without a logo: {"t":"service"} (its kinds: ve.py --explain service).'
    if near := _near_names(word, presets):
        return f' There is a preset: {{"t":"node","preset":"{near[0]}"}}.'
    return ' No logo or icon is called that: leave it out.'


def _icon_names(nap_vector) -> list[str]:
    """Every name that `icon` takes: the logos, their aliases and the line icons."""
    logos = _nap_logos()
    return [*logos.get('icons', {}), *logos.get('aliases', {}), *(nap_vector() if nap_vector is not None else ())]


def resolve_preset(name, chet_fn=None):
    """Resolve preset name or alias -> (canonical_key, entry_tuple) or raise via chet_fn."""
    raw = str(name or '').strip().lower()
    key = PRESET_ALIASES.get(raw, raw)
    if key in PRESETS:
        return key, PRESETS[key]
    slug = re.sub(r'[^a-z0-9]+', '-', raw).strip('-')
    key2 = PRESET_ALIASES.get(slug, slug)
    if key2 in PRESETS:
        return key2, PRESETS[key2]
    if chet_fn:
        chet_fn(f"preset '{name}' is not known.{name_hint(raw, 'preset', _icon_names(None))}")
    return None, None


def m_node(e, ctx):
    """Smart technical component macro: `{"t": "node", "preset": "postgres", "id": "pg", "x": 0, "y": 0}`.

    Resolves preset defaults for shape family, size, kind, icon, and label while letting
    any user-supplied property override the preset cleanly.
    Supports `variant`: `'silhouette'` (default) | `'tile'` | `'card'` | `'badge'` | `'iso'`.
    """
    key, entry = resolve_preset(e['preset'], ctx['chet'])
    target_t, dw, dh, def_label, defaults, _group = entry
    eff_variant = str(e.get('variant') or ctx.get('variant') or 'silhouette').strip().lower()
    if eff_variant in ('tile', 'card', 'badge', 'iso'):
        out_e = dict(defaults)
        out_e.update({k: v for k, v in e.items() if k not in ('t', 'preset')})
        out_e.setdefault('text', def_label)
        cm = _VCLD.cloud_preset_meta(key)
        prov = out_e.get('provider') or (cm[0] if cm else None)
        svc_entry = _VCLD.CLOUD_SERVICES.get(key)
        glyph = svc_entry[2] if svc_entry else None
        return _VCLD.render_node_variant(
            out_e, eff_variant, ctx,
            default_label=def_label,
            default_icon=defaults.get('icon'),
            provider=prov,
            glyph=glyph,
            family=(target_t, defaults.get('kind')),
        )
    out = dict(defaults)
    out.update({k: v for k, v in e.items() if k not in ('t', 'preset')})
    out['t'] = target_t
    if target_t != 'person':
        out.setdefault('w', dw)
    out.setdefault('h', dh)
    out.setdefault('text', def_label)
    return [out]


def format_presets_cli(words=()):
    """The preset catalog, or only the presets whose name, label, kind or alias holds one of `words`."""
    words = [w.lower() for w in words]
    aliases: dict[str, list[str]] = {}
    for alias, key in PRESET_ALIASES.items():
        aliases.setdefault(key, []).append(alias)
    groups = {}
    for k, (t, w, h, lab, props, grp) in PRESETS.items():
        text = ' '.join((k, lab, props.get('kind', ''), *aliases.get(k, ()))).lower()
        if not words or any(x in text for x in words):
            groups.setdefault(grp, []).append((k, t, props.get('kind', ''), props.get('icon', '')))
    count = sum(map(len, groups.values()))
    if not count:
        return ''
    lines = [f'{count} technical presets (`{{"t":"node","preset":"<name>",...}}`):']
    for grp, rows in groups.items():
        lines.append(f'\n  [{grp}]')
        for k, t, kind, ic in rows:
            tag = f'{t}:{kind}' if kind else t
            ic_s = f'icon={ic}' if ic else ''
            lines.append(f'    {k:16} -> {tag:18} {ic_s}')
    return '\n'.join(lines)


# ───────────────────────── semantic shape-mismatch lints ─────────────────────────
# Specific named technologies: flagged on plain `box` in architecture/interaction/default diagrams
_BRAND_SHAPE_RULES = [
    (re.compile(r'\b(postgres(?:ql)?|mysql|mariadb|sqlite|cockroachdb|oracle\s*db|sql\s*server|aurora|rds)\b', re.I),
     'database', 't="node" preset="postgres" (or t="db" kind="sql" with icon)'),
    (re.compile(r'\b(mongodb|mongo|dynamodb|firestore|cosmos\s*db)\b', re.I),
     'NoSQL database', 't="node" preset="mongodb" (or t="db" kind="doc"/"kv" with icon)'),
    (re.compile(r'\b(cassandra|scylladb|clickhouse|duckdb)\b', re.I),
     'columnar/analytics DB', 't="node" preset="clickhouse" (or t="db" kind="col" with icon)'),
    (re.compile(r'\b(elasticsearch|opensearch|meilisearch)\b', re.I),
     'search engine', 't="node" preset="elasticsearch" (or t="db" kind="search" with icon)'),
    (re.compile(r'\b(neo4j|qdrant|pinecone|milvus|influxdb|timescaledb)\b', re.I),
     'specialized database', 't="node" preset="<tech>" (or t="db" kind="graph"/"vector"/"ts" with icon)'),
    (re.compile(r'\b(redis|memcached|dragonfly|valkey|elasticache)\b', re.I),
     'in-memory cache', 't="node" preset="redis" (or t="cache" with icon)'),
    (re.compile(r'\b(kafka|kinesis|pulsar|redpanda)\b', re.I),
     'event stream', 't="node" preset="kafka" (or t="pipe" with segments & icon)'),
    (re.compile(r'\b(rabbitmq|aws\s*sqs|\bsqs\b|\bsns\b|bullmq|nats|eventbridge|pub/?sub)\b', re.I),
     'message queue/broker', 't="node" preset="rabbitmq"/"sqs" (or t="queue" with icon)'),
    (re.compile(r'\b(nginx|haproxy|envoy|traefik|kong|\balb\b|\bnlb\b|\belb\b)\b', re.I),
     'load balancer / gateway', 't="node" preset="nginx"/"alb"/"kong" (or t="gateway" kind="lb"/"gateway")'),
    (re.compile(r'\b(aws\s*s3|\bs3\b|minio|gcs|cloud\s*storage)\b', re.I),
     'object storage', 't="node" preset="s3"/"minio" (or t="bucket" with icon)'),
    (re.compile(r'\b(cloudfront|cloudflare|fastly)\b', re.I),
     'CDN / edge', 't="node" preset="cloudflare"/"cloudfront" (or t="cloud" kind="cdn")'),
    (re.compile(r'\b(prometheus|grafana|jaeger|opentelemetry|datadog|sentry|pagerduty)\b', re.I),
     'observability tool', 't="node" preset="prometheus"/"grafana" (or t="monitor" with icon)'),
    (re.compile(r'\b(openai|anthropic|claude|gemini|ollama|vllm|langchain)\b', re.I),
     'AI/LLM component', 't="node" preset="openai"/"agent" (or t="ai" with icon)'),
    (re.compile(r'\b(databricks|snowflake|bigquery|redshift|trino|presto)\b', re.I),
     'data warehouse/lakehouse', 't="node" preset="databricks"/"warehouse" (or t="lake" with icon)'),
    (re.compile(r'\b(metabase|superset|tableau|looker|power\s*bi)\b', re.I),
     'BI dashboard', 't="node" preset="looker"/"metabase" (or t="lake" kind="bi")'),
    (re.compile(r'\b(wireguard|tailscale|openvpn|pfsense|cisco)\b', re.I),
     'network appliance / VPN', 't="node" preset="wireguard"/"cisco" (or t="net" with icon)'),
    (re.compile(r'\b(jenkins|argo\s*cd|circleci|github\s*actions|gitlab\s*ci|ansible|terraform|pulumi)\b', re.I),
     'CI/CD or IaC pipeline', 't="node" preset="argocd"/"jenkins" (or t="repo" kind="pipeline")'),
    (re.compile(r'\b(launchdarkly|posthog|unleash)\b', re.I),
     'feature flag service', 't="node" preset="launchdarkly" (or t="repo" kind="flag")'),
    (re.compile(r'\b(harbor|docker\s*hub|aws\s*ecr|\becr\b|\bghcr\b)\b', re.I),
     'artifact/container registry', 't="node" preset="harbor"/"registry" (or t="repo" kind="registry")'),
    (re.compile(r'\b(nvidia|h100|a100|gpu\s*cluster|gpu\s*node)\b', re.I),
     'GPU compute node', 't="node" preset="gpu" (or t="rack" kind="gpu")'),
    (re.compile(r'\b(ethereum|hyperledger|qldb|blockchain)\b', re.I),
     'immutable ledger', 't="node" preset="ethereum"/"blockchain" (or t="ledger")'),
    (re.compile(r'\b(websocket|socket\.?io|webrtc|mqtt)\b', re.I),
     'realtime bidirectional channel', 't="node" preset="websocket"/"webrtc" (or t="bus" kind="socket")'),
]

# Generic role words: checked when strategy is architecture/interaction/unspecified to avoid
# false positives on kernel internals (e.g. "page cache" in layer-lanes) or prose concepts.
_ROLE_SHAPE_RULES = [
    (re.compile(r'\b(database|orders?\s*db|users?\s*db|primary\s*db|replica\s*db|sql\s*db)\b', re.I),
     'database', 't="db" kind="sql" (3 stacked discs) + icon'),
    (re.compile(r'\b(load\s*balancer|api\s*gateway|api\s*gw|reverse\s*proxy|\bwaf\b|firewall)\b', re.I),
     'gateway/proxy', 't="gateway" (kind="lb"/"gateway"/"waf") instead of a plain box'),
    (re.compile(r'\b(message\s*queue|event\s*bus|dead\s*letter|\bdlq\b|task\s*queue)\b', re.I),
     'message queue', 't="queue" (or t="pipe") instead of a plain box'),
    (re.compile(r'\b(object\s*storage|blob\s*storage|data\s*lake)\b', re.I),
     'object storage', 't="bucket" instead of a plain box'),
    (re.compile(r'\b(vector\s*db|vector\s*store)\b', re.I),
     'vector database', 't="db" kind="vector" instead of a plain box'),
    (re.compile(r'\b(rate\s*limiter|circuit\s*breaker)\b', re.I),
     'resilience gate', 't="gateway" kind="ratelimit"/"breaker" instead of a plain box'),
    (re.compile(r'\b(cdn|mobile\s*app|web\s*browser)\b', re.I),
     'client/edge', 't="window" (kind="browser"/"mobile") or t="cloud" kind="cdn"'),
    (re.compile(r'\b(data\s*warehouse|lakehouse|feature\s*store|bi\s*dashboard)\b', re.I),
     'data platform component', 't="lake" (kind="warehouse"/"lakehouse"/"bi"/"featurestore")'),
    (re.compile(r'\b(ci/?cd|build\s*pipeline|git\s*repo|artifact\s*registry|container\s*registry|feature\s*flag)\b', re.I),
     'DevOps / delivery component', 't="repo" (kind="git"/"pipeline"/"registry"/"flag")'),
    (re.compile(r'\b(vpn\s*tunnel|nat\s*gateway|bastion\s*host|l2\s*switch|core\s*router)\b', re.I),
     'network / infra component', 't="net" (kind="router"/"switch"/"vpn"/"nat") or t="rack" kind="bastion"'),
    (re.compile(r'\b(webhook|wire\s*tap|message\s*splitter|message\s*aggregator|message\s*filter)\b', re.I),
     'EIP messaging component', 't="eip" (kind="webhook"/"splitter"/"aggregator"/"filter"/"wiretap")'),
    (re.compile(r'\b(k8s\s*pod|control\s*plane|auto[-\s]*scaling)\b', re.I),
     'cluster orchestration component', 't="cluster" (kind="pod"/"controlplane"/"nodegroup")'),
    (re.compile(r'\b(write[-\s]*ahead\s*log|raft\s*log|merkle\s*tree|audit\s*ledger)\b', re.I),
     'immutable ledger / WAL', 't="ledger" (kind="blockchain"/"wal"/"merkle")'),
    (re.compile(r'\b(ring\s*buffer|shared\s*memory)\b', re.I),
     'IPC / shared channel', 't="bus" (kind="ipc"/"eventbus"/"socket")'),
]

_TECH_ACTOR_RE = re.compile(
    r'\b(db|database|postgres(?:ql)?|mysql|mongo(?:db)?|redis|cache|kafka|rabbitmq|sqs|queue|'
    r'alb|elb|nlb|lb|load\s*balancer|gateway|nginx|s3|cdn|client|browser|web\s*app|mobile|'
    r'google|stripe|nestjs|node\.?js|fastapi|spring|auth0|keycloak|openai|llm)\b', re.I
)

_SKIP_SEMANTIC_STRATS = {'concept', 'knowledge-summary', 'note', 'life-problem', 'idea', 'decision', 'data-model'}


def lint_semantic_shapes(spec_raw, expanded_goc, strat=None, plain_boxes=False):
    """Detect technical components drawn as plain generic boxes or untyped DBs/sequence actors.

    Runs on raw top-level/nested spec elements BEFORE macro expansion so it sees the author's
    actual chosen `t` (`box`, `db`, `sequence`, etc.) without false positives on internal macro boxes.
    `plain_boxes` says that boxes are the chosen look (style `colorful`), so none is reported.
    """
    if strat in _SKIP_SEMANTIC_STRATS:
        return []
    nhac = []
    # Flatten `group`, `row`, `col` containers while skipping `flow`, `swimlane`, `tree`, `table`, `lanes`, `code`, `card`
    items = []
    has_lanes = False

    def walk(els):
        nonlocal has_lanes
        for e in els or []:
            if not isinstance(e, dict):
                continue
            t = e.get('t')
            if t == 'lanes':
                has_lanes = True
            if t in ('group', 'row', 'col'):
                walk(e.get('elements'))
            else:
                items.append(e)

    walk(spec_raw)

    # 1 · Plain `box` matching a known technical brand or role
    check_roles = strat in ('architecture', 'interaction') or (strat is None and not has_lanes)
    for e in items:
        t = e.get('t')
        if t == 'box' and not plain_boxes and not e.get('ghost') and not e.get('icon') and not e.get('logo'):
            txt = str(e.get('text') or '').strip()
            if not txt or len(txt) > 64:
                continue
            matched = False
            if strat != 'mechanism' and not has_lanes:
                for rx, role, sug in _BRAND_SHAPE_RULES:
                    if rx.search(txt):
                        nhac.append(f"box '{e.get('id') or txt[:18]}' (“{txt.replace(chr(10), ' ')[:26]}”) looks like a {role}: "
                                    f"use {sug} instead of a plain box")
                        matched = True
                        break
            if not matched and check_roles:
                for rx, role, sug in _ROLE_SHAPE_RULES:
                    if rx.search(txt):
                        nhac.append(f"box '{e.get('id') or txt[:18]}' (“{txt.replace(chr(10), ' ')[:26]}”) looks like a {role}: "
                                    f"use {sug}")
                        break
        elif t == 'db' and not e.get('kind') and not e.get('icon') and not e.get('logo') and not e.get('tiers'):
            txt = str(e.get('text') or e.get('id') or '').replace('\n', ' ')[:24]
            nhac.append(f"db '{e.get('id')}' (“{txt}”) has no `kind` or `icon`: add kind='sql' (3 stacked discs) "
                        f"and/or icon='postgres' (or use t='node' preset='...') so its store type reads without text")
        elif t == 'sequence':
            acts = e.get('actors') or []
            if len(acts) >= 3 and not any(a.get('kind') or a.get('preset') or a.get('icon') or a.get('logo') for a in acts):
                tech_hits = [a['label'].replace('\n', ' ') for a in acts if _TECH_ACTOR_RE.search(a.get('label', ''))]
                if tech_hits:
                    nhac.append(f"sequence has {len(acts)} identical box actors ({', '.join(tech_hits[:3])}): "
                                f"add `preset`, `kind` (e.g. 'window', 'db', 'cache', 'lb'), or `icon` to actors "
                                f"so technical roles are visually distinct")

    # 2 · Architecture figure with 4+ plain boxes and zero specialized system shapes/icons
    if strat == 'architecture' and not plain_boxes:
        boxes = [e for e in items if e.get('t') == 'box' and not e.get('ghost')]
        arrows = [e for e in items if e.get('t') in ('arrow', 'fanout', 'fanin', 'pair')]
        spec_shapes = [e for e in items if e.get('t') in (
            'db', 'cache', 'bucket', 'queue', 'pipe', 'gateway', 'lb', 'service', 'stack', 'cloudsvc',
            'window', 'cloud', 'person', 'monitor', 'ai', 'rack', 'net', 'eip', 'repo',
            'lake', 'ledger', 'cluster', 'bus', 'node', 'icon',
            'c4', 'k8s', 'cloudzone', 'uml', 'state') or e.get('icon') or e.get('logo')]
        if len(boxes) >= 4 and arrows and not spec_shapes:
            nhac.append("architecture figure uses only generic `box` shapes: map each component (DB, cache, queue, "
                        "LB/gateway, storage, client) using `t: 'node'` presets or dedicated shapes + icons "
                        "(see references/component-catalog.md)")
    return nhac
