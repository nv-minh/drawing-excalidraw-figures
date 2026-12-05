"""Zero-dependency smart importers converting Mermaid, Docker Compose, SQL DDL,
Kubernetes YAML, GitHub Actions workflows, Prisma schemas, OpenAPI/Swagger specs,
and Terraform (HCL or `show -json`) into idiomatic, schema-valid Excalidraw diagram specs.

Supported inputs:
  - Mermaid flowcharts (`flowchart LR|RL|TB|TD|BT` / `graph ...`) with shapes,
    chained edges, labels, nested subgraphs -> auto-fit frames, and semantic presets.
  - Mermaid sequence diagrams (`sequenceDiagram`) -> native `sequence` macro with
    typed actors, activations, notes, and alt/loop/opt/par fragments.
  - Docker Compose (`docker-compose.yml` / `compose.yaml`) -> semantic technology
    presets inferred from `image:` and service names, port tags, `depends_on` arrows,
    and custom network frames.
  - SQL DDL (`CREATE TABLE`, `ALTER TABLE ... FOREIGN KEY`) across Postgres/MySQL/SQLite
    -> `entity` macros with PK/FK/UQ flags and crow's-foot relationship arrows.
  - Kubernetes / Helm YAML (`k8s`) -> `k8s` macros, namespace `cloudzone`s, and inferred
    Ingress -> Service -> Workload -> PVC/ConfigMap/Secret + HPA edges.
  - GitHub Actions (`gha`) -> trigger(s) -> job DAG with runner/matrix/environment tags
    and dashed artifact flow arrows.
  - Prisma schema (`prisma`) -> `entity` ERD with PK/FK/UQ indicators, enums, and
    1:1 / 1:N / implicit M:N crow's-foot arrows.
  - OpenAPI 3.x / Swagger 2.0 (`openapi`, JSON or YAML) -> Client -> API GW (+ Auth) ->
    Tag endpoint cards -> Data Schema entities.
  - Terraform (`terraform`, `.tf` HCL or `terraform show -json`) -> cloud presets,
    VPC/Subnet `cloudzone` nesting, and inferred dependency edges.

100% Python 3 stdlib — no PyYAML, sqlparse, hcl2, or third-party parsers.
"""
from __future__ import annotations

import json
import pathlib
import re
from collections import OrderedDict

import ve_components as VC
import ve_core as _vc
from ve_importers_infra import (
    import_gha,
    import_k8s,
    import_openapi,
    import_prisma,
    import_terraform,
)

VALID_IMPORT_FORMATS = (
    'mermaid', 'compose', 'sql',
    'k8s', 'gha', 'prisma', 'openapi', 'terraform',
    'auto',
)
SUPPORTED_FORMATS = VALID_IMPORT_FORMATS

_FORMAT_ALIASES = {
    'mmd': 'mermaid',
    'mermaid': 'mermaid',
    'compose': 'compose',
    'docker-compose': 'compose',
    'docker': 'compose',
    'yaml': 'compose',
    'yml': 'compose',
    'sql': 'sql',
    'ddl': 'sql',
    'k8s': 'k8s',
    'kubernetes': 'k8s',
    'helm': 'k8s',
    'gha': 'gha',
    'github-actions': 'gha',
    'github_actions': 'gha',
    'actions': 'gha',
    'workflow': 'gha',
    'prisma': 'prisma',
    'openapi': 'openapi',
    'swagger': 'openapi',
    'oas': 'openapi',
    'terraform': 'terraform',
    'tf': 'terraform',
    'hcl': 'terraform',
    'auto': 'auto',
}

# ───────────────────────── Preset inference engine ─────────────────────────
# Generic presets have lower priority than concrete branded technologies (so e.g.
# "Redis Cache" resolves to "redis", not generic "cache", and "Postgres DB" -> "postgres").
_GENERIC_PRESETS = frozenset({
    'service', 'api', 'sql', 'cache', 'bucket', 'queue', 'stream', 'gateway', 'lb',
    'cdn', 'waf', 'firewall', 'auth', 'worker', 'cron', 'fn', 'etl', 'cdc', 'lock',
    'metrics', 'logs', 'trace', 'alert', 'llm', 'agent', 'embed', 'guardrail',
    'external', 'server', 'vm', 'router', 'switch', 'vpn', 'nat', 'git', 'pipeline',
    'registry', 'flag', 'warehouse', 'lakehouse', 'bi', 'featurestore', 'ledger',
    'blockchain', 'wal', 'merkle', 'pod', 'controlplane', 'nodegroup', 'eventbus',
    'ringbuffer', 'shm', 'user', 'browser', 'webapp', 'mobile', 'cli', 'terminal',
    'iot', 'dns', 'disk', 'vectordb', 'dlq', 'pubsub', 'ratelimit', 'breaker',
    'docker', 'bastion', 'baremetal', 'hypervisor', 'netfirewall',
})

# Short/ambiguous tokens that should NOT match accidentally inside unrelated words
# or generic prose (e.g. "Node A" shouldn't become Node.js; "Go to step" shouldn't become Go).
_AMBIGUOUS_TOKENS = frozenset({
    'node', 'go', 'ai', 'ci', 'db', 'es', 'pg', 'lb', 'mq', 'ws', 'wg', 'fn', 'vm',
    'bi', 'hf', 'web', 'net', 'bus', 'pod', 'ray', 'fly', 'render', 'flag', 'lock',
    'filter', 'repo', 'host', 'pipe', 'cache', 'queue', 'alert', 'logs', 'trace',
    'metrics', 'user', 'api', 'service', 'server', 'worker', 'stream', 'gateway',
})

# Docker image repo / keyword shortcuts -> canonical preset key
_IMAGE_HINTS: dict[str, str] = {
    'postgres': 'postgres',
    'postgresql': 'postgres',
    'postgis': 'postgres',
    'pgvector': 'postgres',
    'timescaledb': 'timescaledb',
    'mysql': 'mysql',
    'mariadb': 'mariadb',
    'sqlite': 'sqlite',
    'cockroach': 'cockroachdb',
    'cockroachdb': 'cockroachdb',
    'mongo': 'mongodb',
    'mongodb': 'mongodb',
    'redis': 'redis',
    'valkey': 'valkey',
    'dragonfly': 'redis',
    'memcached': 'memcached',
    'nginx': 'nginx',
    'openresty': 'nginx',
    'caddy': 'nginx',
    'haproxy': 'haproxy',
    'envoy': 'envoy',
    'traefik': 'traefik',
    'kong': 'kong',
    'rabbitmq': 'rabbitmq',
    'kafka': 'kafka',
    'cp-kafka': 'kafka',
    'redpanda': 'kafka',
    'pulsar': 'pulsar',
    'nats': 'nats',
    'elasticsearch': 'elasticsearch',
    'opensearch': 'opensearch',
    'meilisearch': 'meilisearch',
    'kibana': 'kibana',
    'logstash': 'fluentd',
    'fluentd': 'fluentd',
    'fluent-bit': 'fluentd',
    'prometheus': 'prometheus',
    'grafana': 'grafana',
    'loki': 'logs',
    'tempo': 'trace',
    'jaeger': 'jaeger',
    'all-in-one': 'jaeger',
    'opentelemetry-collector': 'opentelemetry',
    'otel-collector': 'opentelemetry',
    'otel': 'opentelemetry',
    'clickhouse': 'clickhouse',
    'clickhouse-server': 'clickhouse',
    'cassandra': 'cassandra',
    'scylla': 'scylladb',
    'scylladb': 'scylladb',
    'neo4j': 'neo4j',
    'influxdb': 'influxdb',
    'qdrant': 'qdrant',
    'milvus': 'milvus',
    'weaviate': 'vectordb',
    'chromadb': 'vectordb',
    'minio': 'minio',
    'localstack': 's3',
    'keycloak': 'keycloak',
    'vault': 'vault',
    'consul': 'consul',
    'etcd': 'etcd',
    'airflow': 'airflow',
    'temporal': 'temporal',
    'spark': 'spark',
    'flink': 'flink',
    'trino': 'trino',
    'presto': 'presto',
    'superset': 'superset',
    'metabase': 'metabase',
    'mlflow': 'mlflow',
    'ollama': 'ollama',
    'vllm': 'vllm',
    'celery': 'celery',
    'hasura': 'hasura',
    'graphql-engine': 'hasura',
    'prisma': 'prisma',
    'sentry': 'sentry',
    'posthog': 'posthog',
    'harbor': 'harbor',
    'jenkins': 'jenkins',
    'gitlab': 'gitlab',
    'argocd': 'argocd',
    'mosquitto': 'mqtt',
    'emqx': 'mqtt',
    'wireguard': 'wireguard',
    'tailscale': 'tailscale',
    'node': 'nodejs',
    'nodejs': 'nodejs',
    'python': 'python',
    'golang': 'go',
    'rust': 'rust',
    'openjdk': 'java',
    'eclipse-temurin': 'java',
    'dotnet': 'dotnet',
    'aspnet': 'dotnet',
}

# Multi-word phrase -> canonical preset key (checked after exact branded tech matches)
_PHRASE_HINTS: list[tuple[str, str]] = [
    ('web browser', 'browser'),
    ('api gateway', 'apigateway'),
    ('api gw', 'apigateway'),
    ('load balancer', 'lb'),
    ('reverse proxy', 'nginx'),
    ('rate limiter', 'ratelimit'),
    ('circuit breaker', 'breaker'),
    ('dead letter', 'dlq'),
    ('message queue', 'queue'),
    ('task queue', 'queue'),
    ('event bus', 'eventbus'),
    ('event stream', 'stream'),
    ('object storage', 'bucket'),
    ('object store', 'bucket'),
    ('blob storage', 'bucket'),
    ('vector db', 'vectordb'),
    ('vector database', 'vectordb'),
    ('data warehouse', 'warehouse'),
    ('feature store', 'featurestore'),
    ('feature flag', 'flag'),
    ('control plane', 'controlplane'),
    ('github actions', 'githubactions'),
    ('argo cd', 'argocd'),
    ('spring boot', 'spring'),
    ('cloud run', 'cloudrun'),
    ('cloud functions', 'cloudfunctions'),
    ('cloud storage', 'gcs'),
    ('aws s3', 's3'),
    ('aws sqs', 'sqs'),
    ('aws sns', 'sns'),
    ('aws rds', 'rds'),
    ('aws lambda', 'lambda'),
    ('pub/sub', 'pubsub'),
    ('pub sub', 'pubsub'),
    ('bare metal', 'baremetal'),
    ('bastion host', 'bastion'),
    ('nat gateway', 'nat'),
    ('web app', 'webapp'),
    ('mobile app', 'mobile'),
    ('ai agent', 'agent'),
    ('mcp server', 'mcp'),
    ('cron job', 'cron'),
    ('etl job', 'etl'),
    ('bi dashboard', 'bi'),
    ('power bi', 'powerbi'),
    ('ring buffer', 'ringbuffer'),
    ('shared memory', 'shm'),
    ('audit ledger', 'ledger'),
    ('merkle tree', 'merkle'),
    ('ci/cd', 'pipeline'),
    ('sql db', 'sql'),
    ('auth service', 'auth'),
    ('identity provider', 'auth'),
    ('log store', 'logs'),
]

_DB_STORAGE_FAMILIES = frozenset({'db', 'bucket', 'cache', 'lake'})


def _canon_preset(key: str | None) -> str | None:
    """Resolve `key` strictly into a canonical key inside `ve_components.PRESETS`."""
    if not key:
        return None
    canon, entry = VC.resolve_preset(key)
    if canon and entry and canon in VC.PRESETS:
        return canon
    return None


def _tokenize(s: str) -> list[str]:
    """Split text/ID/image into lowercase alphanumeric tokens (splitting camelCase too)."""
    if not s:
        return []
    # Split camelCase: e.g. "apiGateway" -> "api Gateway", "orderDB" -> "order DB"
    spaced = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', str(s))
    return [t for t in re.split(r'[^a-zA-Z0-9]+', spaced.lower()) if t]


def _extract_image_candidates(image: str) -> list[str]:
    """Parse a Docker image reference (`registry/org/repo:tag@digest`) into normalized candidates."""
    if not image:
        return []
    ref = image.strip().lower()
    # Drop @sha256:... digest
    ref = ref.split('@', 1)[0]
    # Drop :tag (only after last '/')
    last_slash = ref.rfind('/')
    colon = ref.rfind(':')
    if colon > last_slash:
        ref = ref[:colon]
    parts = [p for p in ref.split('/') if p]
    if not parts:
        return []
    repo = parts[-1]
    org = parts[-2] if len(parts) >= 2 and '.' not in parts[-2] else ''
    cands = [repo]
    # Strip common prefixes/suffixes (e.g. cp-kafka -> kafka, clickhouse-server -> clickhouse)
    for pref in ('cp-', 'bitnami-', 'official-', 'apache-'):
        if repo.startswith(pref):
            cands.append(repo[len(pref):])
    for suf in ('-server', '-alpine', '-debian', '-slim', '-collector', '-engine', '-service', '-broker', '-db'):
        if repo.endswith(suf) and len(repo) > len(suf) + 1:
            cands.append(repo[:-len(suf)])
    if org:
        cands.append(org)
    # Also sub-tokens of repo (e.g. "my-postgres-16" -> "postgres")
    cands.extend(t for t in re.split(r'[-_.]', repo) if len(t) >= 2 and not t.isdigit())
    return cands


def infer_preset(
    text: str = '',
    node_id: str = '',
    image: str = '',
    *,
    allow_generic: bool = True,
    db_only: bool = False,
) -> str | None:
    """Infer the best canonical `ve_components.PRESETS` key from image, label text, and ID.

    Prioritizes Docker image repo -> multi-word phrases -> specific brand/tech presets
    -> generic architectural roles. Always returns a canonical key present in `VC.PRESETS`.
    """
    def _ok(cand: str | None) -> str | None:
        c = _canon_preset(cand)
        if not c:
            return None
        if db_only and VC.PRESETS[c][0] not in _DB_STORAGE_FAMILIES:
            return None
        if not allow_generic and c in _GENERIC_PRESETS:
            return None
        return c

    # 1. Docker image matching (highest confidence)
    if image:
        for cand in _extract_image_candidates(image):
            if cand in _IMAGE_HINTS:
                hit = _ok(_IMAGE_HINTS[cand])
                if hit:
                    return hit
            hit = _ok(cand)
            if hit:
                return hit

    combined_raw = f'{text} {node_id}'.strip()
    if not combined_raw:
        return None
    raw_tokens = [t for t in re.split(r'[^a-zA-Z0-9]+', combined_raw.lower()) if t]
    tokens = _tokenize(combined_raw)
    norm_space = ' '.join(tokens)
    raw_lower = combined_raw.lower()
    # Also check hyphen-joined and concatenated adjacent pairs (e.g., "api-gateway", "postgresql")
    bigrams = [f'{tokens[i]}-{tokens[i + 1]}' for i in range(len(tokens) - 1)]
    concat_pairs = [f'{tokens[i]}{tokens[i + 1]}' for i in range(len(tokens) - 1)]

    # 2. Specific branded/technical presets (non-generic) first — preserving unsplit tokens like "PostgreSQL"
    for pool in (raw_tokens, bigrams, concat_pairs, tokens):
        for tok in pool:
            if tok in _AMBIGUOUS_TOKENS:
                continue
            cand = _IMAGE_HINTS.get(tok, tok)
            c = _ok(cand)
            if c and c not in _GENERIC_PRESETS:
                return c

    # 3. Multi-word phrase matching (specific branded phrases first, then role phrases)
    for phrase, target in _PHRASE_HINTS:
        if phrase in raw_lower or phrase.replace('/', ' ') in norm_space:
            hit = _ok(target)
            if hit:
                return hit

    # 4. Exact-match aliases for short well-known tech tokens when full label/id is concise
    short_tech = {
        'pg': 'postgres', 'es': 'elasticsearch', 'k8s': 'kubernetes', 'rmq': 'rabbitmq',
        'otel': 'opentelemetry', 'prom': 'prometheus', 's3': 's3', 'sqs': 'sqs',
        'sns': 'sns', 'rds': 'rds', 'eks': 'eks', 'ecs': 'ecs', 'ec2': 'ec2',
        'alb': 'alb', 'nlb': 'nlb', 'elb': 'alb', 'waf': 'waf', 'dns': 'dns',
        'cdn': 'cdn', 'dlq': 'dlq', 'gcs': 'gcs', 'kms': 'kms', 'iam': 'iam',
        'dbt': 'dbt', 'mcp': 'mcp', 'llm': 'llm', 'gpu': 'gpu', 'tpu': 'tpu',
        'vpn': 'vpn', 'nat': 'nat', 'wal': 'wal', 'cdc': 'cdc', 'etl': 'etl',
        'npm': 'npm', 'pypi': 'pypi', 'grpc': 'grpc', 'mqtt': 'mqtt',
    }
    for tok in tokens:
        if tok in short_tech:
            c = _ok(short_tech[tok])
            if c and c not in _GENERIC_PRESETS:
                return c
    if 'golang' in tokens or (len(tokens) <= 2 and 'go' in tokens and ('service' in tokens or 'api' in tokens or 'server' in tokens)):
        c = _ok('go')
        if c:
            return c
    if 'nodejs' in tokens or ('node' in tokens and ('js' in tokens or 'api' in tokens or 'service' in tokens or 'server' in tokens)):
        c = _ok('nodejs')
        if c:
            return c

    if not allow_generic:
        return None

    # 5. Generic architectural role matching
    generic_roles = {
        'database': 'sql', 'db': 'sql', 'sql': 'sql', 'rdbms': 'sql',
        'cache': 'cache', 'caching': 'cache',
        'queue': 'queue', 'mq': 'queue', 'broker': 'queue',
        'stream': 'stream', 'streaming': 'stream',
        'bucket': 'bucket', 'blob': 'bucket', 'storage': 'bucket',
        'gateway': 'gateway', 'apigw': 'apigateway', 'proxy': 'lb',
        'lb': 'lb', 'balancer': 'lb',
        'cdn': 'cdn', 'waf': 'waf', 'firewall': 'waf', 'dns': 'dns',
        'auth': 'auth', 'idp': 'auth', 'oauth': 'oauth', 'sso': 'auth',
        'worker': 'worker', 'consumer': 'worker', 'processor': 'worker',
        'cron': 'cron', 'scheduler': 'cron',
        'lambda': 'lambda', 'serverless': 'fn', 'function': 'fn',
        'browser': 'browser', 'frontend': 'webapp', 'webapp': 'webapp', 'web': 'webapp', 'client': 'browser',
        'mobile': 'mobile', 'ios': 'ios', 'android': 'android',
        'user': 'user', 'users': 'user', 'customer': 'user', 'actor': 'user',
        'cli': 'cli', 'terminal': 'terminal', 'iot': 'iot',
        'metrics': 'metrics', 'monitor': 'metrics', 'monitoring': 'metrics',
        'logs': 'logs', 'logging': 'logs', 'tracing': 'trace', 'trace': 'trace',
        'alert': 'alert', 'alerting': 'alert',
        'llm': 'llm', 'agent': 'agent', 'embeddings': 'embed', 'guardrail': 'guardrail',
        'warehouse': 'warehouse', 'lakehouse': 'lakehouse', 'dashboard': 'bi',
        'router': 'router', 'switch': 'switch', 'vpn': 'vpn', 'nat': 'nat',
        'server': 'server', 'host': 'server', 'vm': 'vm', 'bastion': 'bastion',
        'pipeline': 'pipeline', 'registry': 'registry',
        'eventbus': 'eventbus', 'websocket': 'websocket', 'webhook': 'webhook',
        'api': 'api', 'service': 'service', 'backend': 'service', 'microservice': 'service',
    }
    for tok in tokens:
        if tok in generic_roles:
            c = _ok(generic_roles[tok])
            if c:
                return c
    return None


def _sanitize_id(raw: str, used: set[str] | None = None, prefix: str = 'n') -> str:
    """Turn an arbitrary identifier into a clean Excalidraw spec ID (no `~`, spaces, or empty)."""
    s = re.sub(r'[^a-zA-Z0-9_.-]+', '_', str(raw or '').strip()).strip('_.-')
    if not s:
        s = prefix
    if s[0].isdigit():
        s = f'{prefix}_{s}'
    if used is None:
        return s
    cand = s
    k = 2
    while cand in used:
        cand = f'{s}_{k}'
        k += 1
    used.add(cand)
    return cand


def _clean_mermaid_label(raw: str, *, multiline: bool = True) -> str:
    """Unquote and normalize HTML `<br>` tags inside Mermaid node/edge/message labels."""
    s = str(raw or '').strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1]
    s = re.sub(r'<br\s*/?>', '\n' if multiline else ' ', s, flags=re.I)
    s = s.replace('\\n', '\n' if multiline else ' ')
    if not multiline:
        s = re.sub(r'\s+', ' ', s)
    return s.strip()


def _strip_code_fence(text: str) -> str:
    """Strip an outer markdown ```...``` fence if a caller pasted a fenced snippet."""
    t = text.strip()
    m = re.match(r'^```[a-zA-Z0-9_-]*\s*\n(.*?)\n```\s*$', t, flags=re.S)
    return m.group(1) if m else text


# ═══════════════════════════ 1. MERMAID IMPORTER ═══════════════════════════

# Balanced Mermaid node shape tokens, ordered longest delimiter first!
_MM_NODE_SHAPES: list[tuple[str, str, str]] = [
    ('(((', ')))', 'circle'),
    ('([', '])', 'stadium'),
    ('[(', ')]', 'db'),
    ('((', '))', 'circle'),
    ('[[', ']]', 'subroutine'),
    ('{{', '}}', 'hexagon'),
    ('[/', '/]', 'parallelogram'),
    ('[\\', '\\]', 'parallelogram'),
    ('[/', '\\]', 'trapezoid'),
    ('[\\', '/]', 'trapezoid'),
    ('(', ')', 'rounded'),
    ('[', ']', 'rect'),
    ('{', '}', 'diamond'),
]


def _read_quoted_or_delim(s: str, pos: int, close_tok: str) -> tuple[str, int] | None:
    """Scan from `pos` (right after open delimiter) until `close_tok`, respecting double quotes."""
    n = len(s)
    cl = len(close_tok)
    i = pos
    in_q = False
    while i < n:
        ch = s[i]
        if ch == '"' and (i == pos or s[i - 1] != '\\'):
            in_q = not in_q
            i += 1
            continue
        if not in_q and s.startswith(close_tok, i):
            return s[pos:i], i + cl
        i += 1
    return None


def _is_mermaid_id_alnum(ch: str) -> bool:
    return ('a' <= ch <= 'z') or ('A' <= ch <= 'Z') or ('0' <= ch <= '9') or ch == '_'


def _parse_mermaid_node_token(s: str, pos: int) -> tuple[tuple[str, str | None, str | None], int] | None:
    """Parse one Mermaid node occurrence (`id`, optional shape/label) starting at `pos`.

    Returns `((raw_id, label_or_None, shape_or_None), next_pos)` or None.
    """
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    if pos >= n or not _is_mermaid_id_alnum(s[pos]):
        return None
    cur = pos + 1
    while cur < n:
        ch = s[cur]
        if _is_mermaid_id_alnum(ch):
            cur += 1
        elif ch in ('-', '.'):
            # Stop before Mermaid edge operator delimiters (`--`, `-.`, `.-`, `..`)
            # or trailing `-`/`.` immediately preceding edge operator punctuation (`>`, `=`, `<`, `~`).
            if s.startswith(('--', '-.', '.-', '..'), cur):
                break
            if cur + 1 < n and s[cur + 1] in ('>', '=', '<', '~'):
                break
            cur += 1
        else:
            break
    nid = s[pos:cur]
    while len(nid) > 1 and nid[-1] in ('-', '.') and cur < n and s[cur] in '-.>ox=<~':
        nid = nid[:-1]
        cur -= 1
    # Optional :::className suffix right after ID or shape
    for open_tok, close_tok, shape in _MM_NODE_SHAPES:
        if s.startswith(open_tok, cur):
            res = _read_quoted_or_delim(s, cur + len(open_tok), close_tok)
            if res is not None:
                raw_label, end_pos = res
                # Skip optional :::class
                mc = re.match(r':::[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*', s[end_pos:])
                if mc:
                    end_pos += mc.end()
                return (nid, _clean_mermaid_label(raw_label, multiline=True), shape), end_pos
    mc = re.match(r':::[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*', s[cur:])
    if mc:
        cur += mc.end()
    return (nid, None, None), cur


# Edge operator regexes checked at current scan position (longest / labeled forms first!)
_MM_EDGE_STOP = r'(?:(?!-->|---|-\.->|-\.-|==>|===|<-->|<==>).)+?'
_MM_EDGE_PATTERNS: list[tuple[re.Pattern, str]] = [
    # Inline text between delimiters: -- text -->, -. text .->, == text ==>
    (re.compile(rf'<--\s+({_MM_EDGE_STOP})\s+-->'), 'both_solid'),
    (re.compile(rf'--\s+({_MM_EDGE_STOP})\s+-->'), 'solid'),
    (re.compile(rf'--\s+({_MM_EDGE_STOP})\s+---'), 'line'),
    (re.compile(rf'-\.\s+({_MM_EDGE_STOP})\s+\.->'), 'dashed'),
    (re.compile(rf'-\.\s+({_MM_EDGE_STOP})\s+\.-'), 'dashed_line'),
    (re.compile(rf'==\s+({_MM_EDGE_STOP})\s+==>'), 'thick'),
    (re.compile(rf'==\s+({_MM_EDGE_STOP})\s+==='), 'thick_line'),
    # Standard arrow / link operators with optional |label|
    (re.compile(r'<-\.+->(?:\|([^|]*)\|)?'), 'both_dashed'),
    (re.compile(r'<--+>(?:\|([^|]*)\|)?'), 'both_solid'),
    (re.compile(r'<==+>(?:\|([^|]*)\|)?'), 'both_thick'),
    (re.compile(r'-\.+->(?:\|([^|]*)\|)?'), 'dashed'),
    (re.compile(r'-\.+-?(?:\|([^|]*)\|)?'), 'dashed_line'),
    (re.compile(r'==+>(?:\|([^|]*)\|)?'), 'thick'),
    (re.compile(r'===+(?:\|([^|]*)\|)?'), 'thick_line'),
    (re.compile(r'--+>(?:\|([^|]*)\|)?'), 'solid'),
    (re.compile(r'--+o(?:\|([^|]*)\|)?'), 'dot'),
    (re.compile(r'--+x(?:\|([^|]*)\|)?'), 'bar'),
    (re.compile(r'---+(?:\|([^|]*)\|)?'), 'line'),
]


def _parse_mermaid_edge_op(s: str, pos: int) -> tuple[tuple[str, str], int] | None:
    """Parse one Mermaid edge operator at `pos`. Returns `((kind, label), next_pos)` or None."""
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    rest = s[pos:]
    for rx, kind in _MM_EDGE_PATTERNS:
        m = rx.match(rest)
        if m:
            lbl = _clean_mermaid_label(m.group(1), multiline=False) if m.lastindex and m.group(1) else ''
            return (kind, lbl), pos + m.end()
    return None


def _split_mermaid_statements(lines: list[str]) -> list[str]:
    """Split semicolon-separated statements on a line while respecting quoted strings."""
    out: list[str] = []
    for line in lines:
        # Remove %% comments
        if '%%' in line:
            # Find %% outside quotes
            in_q = False
            cut = None
            for i in range(len(line) - 1):
                if line[i] == '"' and (i == 0 or line[i - 1] != '\\'):
                    in_q = not in_q
                elif not in_q and line[i:i + 2] == '%%':
                    cut = i
                    break
            if cut is not None:
                line = line[:cut]
        line = line.strip()
        if not line:
            continue
        # Split on `;` outside quotes & brackets
        cur: list[str] = []
        in_q = False
        depth = 0
        for ch in line:
            if ch == '"':
                in_q = not in_q
            elif not in_q:
                if ch in '([{':
                    depth += 1
                elif ch in ')]}' and depth > 0:
                    depth -= 1
                elif ch == ';' and depth == 0:
                    seg = ''.join(cur).strip()
                    if seg:
                        out.append(seg)
                    cur = []
                    continue
            cur.append(ch)
        tail = ''.join(cur).strip()
        if tail:
            out.append(tail)
    return out


def _import_mermaid_flowchart(lines: list[str], direction: str, *, title: str | None = None) -> dict:
    """Parse Mermaid flowchart/graph statements into a `dag-lr` or `dag-tb` spec dict."""
    layout_mode = 'dag-tb' if direction in ('TD', 'TB', 'BT') else 'dag-lr'
    used_ids: set[str] = set()
    id_map: dict[str, str] = {}
    nodes: OrderedDict[str, dict] = OrderedDict()
    edges: list[dict] = []
    subgraphs: list[dict] = []
    sg_stack: list[dict] = []

    def _register_node(raw_id: str, label: str | None, shape: str | None) -> str:
        is_new = raw_id not in id_map
        if is_new:
            cid = _sanitize_id(raw_id, used_ids, prefix='n')
            id_map[raw_id] = cid
            nodes[cid] = {
                'id': cid,
                'raw_id': raw_id,
                'label': label if label is not None else raw_id,
                'shape': shape or 'rect',
                'explicit_label': label is not None,
                'explicit_shape': shape is not None,
                'in_subgraph': False,
            }
        else:
            cid = id_map[raw_id]
            nd = nodes[cid]
            if label is not None and (not nd['explicit_label'] or len(label) >= len(nd['label'])):
                nd['label'] = label
                nd['explicit_label'] = True
            if shape is not None and not nd['explicit_shape']:
                nd['shape'] = shape
                nd['explicit_shape'] = True
        if sg_stack:
            nd = nodes[cid]
            # Follow Mermaid semantics: nodes first seen (or first explicitly defined) inside a subgraph
            # belong to it; bare edge references to an already-external node do not pull it in.
            if is_new or (not nd['in_subgraph'] and (label is not None or shape is not None)):
                sg = sg_stack[-1]
                if cid not in sg['members']:
                    sg['members'].append(cid)
                nd['in_subgraph'] = True
        return cid

    _SKIP_RE = re.compile(r'^(?:classDef|class|style|linkStyle|click|direction|accTitle|accDescr)\b', re.I)

    stmts = _split_mermaid_statements(lines)
    for stmt in stmts:
        if _SKIP_RE.match(stmt):
            continue
        # Subgraph open
        m_sg = re.match(r'^subgraph\b(.*)$', stmt, flags=re.I)
        if m_sg:
            rest = m_sg.group(1).strip()
            sg_raw_id = ''
            sg_title = ''
            if rest:
                # Formats: `id [Title]`, `id["Title"]`, `"Title"`, `Title`
                m_id_br = re.match(r'^([A-Za-z0-9_.-]+)\s*\[(.+)\]\s*$', rest)
                if m_id_br:
                    sg_raw_id = m_id_br.group(1)
                    sg_title = _clean_mermaid_label(m_id_br.group(2), multiline=False)
                elif rest.startswith('"') and rest.endswith('"') and len(rest) >= 2:
                    sg_title = _clean_mermaid_label(rest, multiline=False)
                    sg_raw_id = sg_title
                else:
                    sg_raw_id = rest.split()[0]
                    sg_title = _clean_mermaid_label(rest, multiline=False)
            sg_id = _sanitize_id(f'sg_{sg_raw_id}' if sg_raw_id else 'sg', used_ids, prefix='sg')
            sg_obj = {'id': sg_id, 'title': sg_title or sg_raw_id or 'Group', 'members': [], 'children': []}
            if sg_stack:
                sg_stack[-1]['children'].append(sg_id)
            sg_stack.append(sg_obj)
            subgraphs.append(sg_obj)
            continue

        if re.match(r'^end\s*$', stmt, flags=re.I):
            if sg_stack:
                sg_stack.pop()
            continue

        # Parse node group (supporting `&`) and chained edge sequence:
        #   A[API] & B[Worker] -->|write| C[(Postgres)] --> D((Done))
        pos = 0
        n = len(stmt)

        def _parse_group(p: int) -> tuple[list[str], int]:
            group_ids: list[str] = []
            while p < n:
                tok = _parse_mermaid_node_token(stmt, p)
                if tok is None:
                    break
                (rid, lab, shp), p = tok
                group_ids.append(_register_node(rid, lab, shp))
                while p < n and stmt[p].isspace():
                    p += 1
                if p < n and stmt[p] == '&':
                    p += 1
                    continue
                break
            return group_ids, p

        left_ids, pos = _parse_group(pos)
        if not left_ids:
            continue
        while pos < n:
            op = _parse_mermaid_edge_op(stmt, pos)
            if op is None:
                break
            (ekind, elabel), pos = op
            right_ids, pos = _parse_group(pos)
            if not right_ids:
                break
            for u in left_ids:
                for v in right_ids:
                    edges.append({'from': u, 'to': v, 'kind': ekind, 'label': elabel})
            left_ids = right_ids

    if not nodes:
        _vc.chet('Mermaid flowchart contains no parseable nodes')

    # Emit spec elements: frames (outer-to-inner), nodes, arrows
    elements: list[dict] = []

    # Build valid subgraph contains (skip empty subgraphs cleanly)
    sg_by_id = {sg['id']: sg for sg in subgraphs}
    non_empty_sg: set[str] = set()
    # Bottom-up emptiness check
    for sg in reversed(subgraphs):
        valid_kids = [c for c in sg['children'] if c in non_empty_sg]
        if sg['members'] or valid_kids:
            non_empty_sg.add(sg['id'])

    zone_colors = ('l4', 'l3', 'l6')
    for idx, sg in enumerate(subgraphs):
        if sg['id'] not in non_empty_sg:
            continue
        contains = list(sg['members']) + [c for c in sg['children'] if c in non_empty_sg]
        # Avoid redundant IDs already covered by child frames? Keep direct members + child frame IDs
        # so auto-fit frames wrap both cleanly.
        frame_el: dict = {
            't': 'frame',
            'id': sg['id'],
            'title': sg['title'],
            'contains': contains,
            'color': zone_colors[idx % len(zone_colors)],
            'dashed': True,
            'fill': 'soft',
        }
        elements.append(frame_el)

    # Emit nodes with semantic preset auto-inference
    for cid, nd in nodes.items():
        shape = nd['shape']
        label = nd['label']
        raw_id = nd['raw_id']

        if shape == 'diamond':
            elements.append({
                't': 'diamond',
                'id': cid,
                'text': label,
                'color': 'l4',
                'fill': 'soft',
            })
        elif shape == 'db':
            preset = infer_preset(text=label, node_id=raw_id, db_only=True)
            if preset:
                elements.append({'t': 'node', 'preset': preset, 'id': cid, 'text': label})
            else:
                elements.append({'t': 'db', 'kind': 'sql', 'id': cid, 'text': label})
        else:
            preset = infer_preset(text=label, node_id=raw_id, allow_generic=True)
            if preset:
                elements.append({'t': 'node', 'preset': preset, 'id': cid, 'text': label})
            elif shape == 'circle':
                elements.append({'t': 'ellipse', 'id': cid, 'text': label, 'fill': 'soft'})
            else:
                el: dict = {'t': 'box', 'id': cid, 'text': label, 'fill': 'soft'}
                if shape in ('rect', 'subroutine'):
                    el['sharp'] = False
                elements.append(el)

    # Emit edges
    for ed in edges:
        a: dict = {'t': 'arrow', 'from': ed['from'], 'to': ed['to']}
        ek = ed['kind']
        if ek in ('dashed', 'dashed_line', 'both_dashed'):
            a['dashed'] = True
        if ek in ('thick', 'thick_line', 'both_thick'):
            a['weight'] = 3
        if ek in ('both_solid', 'both_dashed', 'both_thick'):
            a['both'] = True
        if ek in ('line', 'dashed_line', 'thick_line'):
            a['head'] = 'none'
        elif ek == 'dot':
            a['head'] = 'dot'
        elif ek == 'bar':
            a['head'] = 'bar'
        if ed['label']:
            a['text'] = ed['label']
            a['size'] = 15
        elements.append(a)

    spec: dict = {
        'strategy': 'architecture',
        'layout': layout_mode,
        'layoutRankGap': 84,
        'layoutGap': 48,
        'elements': elements,
    }
    if title:
        spec['title'] = title
    return spec


# ───────────────────────── Mermaid Sequence Diagram ─────────────────────────
_SEQ_MSG_RE = re.compile(
    r'^([A-Za-z0-9_][A-Za-z0-9_.-]*?)\s*'
    r'(-->>|->>|-->|->|--x|-x|--\)|-\))'
    r'(\+|-)?\s*'
    r'([A-Za-z0-9_][A-Za-z0-9_.-]*)\s*:\s*(.*)$'
)


def _import_mermaid_sequence(lines: list[str], *, title: str | None = None) -> dict:
    """Parse Mermaid `sequenceDiagram` into an idiomatic `t: "sequence"` spec dict."""
    used_ids: set[str] = set()
    id_map: dict[str, str] = {}
    actors: OrderedDict[str, dict] = OrderedDict()
    messages: list[dict] = []
    frag_stack: list[str] = []
    max_msg_len = 0

    def _ensure_actor(raw_id: str, label: str | None = None, is_person: bool = False) -> str:
        if raw_id not in id_map:
            aid = _sanitize_id(raw_id, used_ids, prefix='a')
            id_map[raw_id] = aid
            lbl = _clean_mermaid_label(label if label is not None else raw_id, multiline=True)
            a_obj: dict = {'id': aid, 'label': lbl}
            if is_person:
                a_obj['preset'] = 'user'
            else:
                pre = infer_preset(text=lbl, node_id=raw_id, allow_generic=True)
                if pre and pre != 'service':
                    a_obj['preset'] = pre
            actors[aid] = a_obj
        else:
            aid = id_map[raw_id]
            if label is not None:
                lbl = _clean_mermaid_label(label, multiline=True)
                actors[aid]['label'] = lbl
                if is_person:
                    actors[aid]['preset'] = 'user'
                elif 'preset' not in actors[aid]:
                    pre = infer_preset(text=lbl, node_id=raw_id, allow_generic=True)
                    if pre and pre != 'service':
                        actors[aid]['preset'] = pre
        return aid

    for raw_line in lines:
        # Strip %% comments
        line = re.sub(r'%%.*$', '', raw_line).strip()
        if not line:
            continue
        if re.match(r'^(?:autonumber|title\b|link\b|links\b|properties\b|details\b|box\b)', line, re.I):
            m_t = re.match(r'^title\s*:?\s*(.+)$', line, re.I)
            if m_t and not title:
                title = m_t.group(1).strip()
            continue

        # participant / actor declaration
        m_part = re.match(r'^(participant|actor)\s+([A-Za-z0-9_.-]+)(?:\s+as\s+(.+))?$', line, re.I)
        if m_part:
            kind_kw, rid, alias = m_part.group(1).lower(), m_part.group(2), m_part.group(3)
            _ensure_actor(rid, alias, is_person=(kind_kw == 'actor'))
            continue

        # Standalone activate / deactivate
        m_act = re.match(r'^(activate|deactivate)\s+([A-Za-z0-9_.-]+)\s*$', line, re.I)
        if m_act:
            kw, rid = m_act.group(1).lower(), m_act.group(2)
            aid = _ensure_actor(rid)
            messages.append({kw: aid})
            continue

        # Note left of / right of / over
        m_note = re.match(r'^Note\s+(left of|right of|over)\s+([^:]+)\s*:\s*(.*)$', line, re.I)
        if m_note:
            note_txt = _clean_mermaid_label(m_note.group(3), multiline=True).strip()
            if not note_txt:
                continue
            targets_raw = [t.strip() for t in m_note.group(2).split(',') if t.strip()]
            over_ids = [_ensure_actor(t) for t in targets_raw]
            if over_ids:
                messages.append({'note': note_txt, 'over': over_ids})
            continue

        # Fragments: loop / alt / opt / par / critical / break
        m_frag = re.match(r'^(loop|alt|opt|par|critical|break)\b(.*)$', line, re.I)
        if m_frag:
            fkind = m_frag.group(1).lower()
            flab = _clean_mermaid_label(m_frag.group(2), multiline=False)
            frag_stack.append(fkind)
            messages.append({fkind: flab})
            continue

        # Fragment branch separators: else / and / option
        m_sep = re.match(r'^(else|and|option)\b(.*)$', line, re.I)
        if m_sep and frag_stack:
            slab = _clean_mermaid_label(m_sep.group(2), multiline=False)
            messages.append({'else': slab})
            continue

        # Fragment close: end
        if re.match(r'^end\s*$', line, re.I):
            if frag_stack:
                frag_stack.pop()
                messages.append({'end': True})
            continue

        # Message: A->>+B: text
        m_msg = _SEQ_MSG_RE.match(line)
        if m_msg:
            src_raw, arrow_op, act_mod, dst_raw, msg_text = m_msg.groups()
            src_id = _ensure_actor(src_raw)
            dst_id = _ensure_actor(dst_raw)
            txt = _clean_mermaid_label(msg_text, multiline=False)
            max_msg_len = max(max_msg_len, len(txt))
            msg: dict = {'from': src_id, 'to': dst_id, 'text': txt}
            if arrow_op == '->>':
                msg['sync'] = True
            elif arrow_op in ('-->>', '-->'):
                msg['dashed'] = True
            elif arrow_op == '-x':
                msg['lost'] = True
            elif arrow_op == '--x':
                msg['dashed'] = True
                msg['lost'] = True
            elif arrow_op in ('-)', '--)'):
                msg['async'] = True
            if act_mod == '+':
                msg['activate'] = True
            elif act_mod == '-':
                msg['deactivate'] = True
            messages.append(msg)
            continue

    # Auto-close any unclosed fragments gracefully
    while frag_stack:
        frag_stack.pop()
        messages.append({'end': True})

    if not actors:
        _vc.chet('Mermaid sequenceDiagram contains no participants or messages')

    gap = min(260, max(195, int(max_msg_len * 7.8 + 48)))
    seq_el: dict = {
        't': 'sequence',
        'id': 'seq',
        'x': 40,
        'y': 40,
        'gap': gap,
        'actors': list(actors.values()),
        'messages': messages,
    }
    spec: dict = {
        'strategy': 'interaction',
        'elements': [seq_el],
    }
    if title:
        spec['title'] = title
    return spec


def import_mermaid(text: str, *, title: str | None = None) -> dict:
    """Convert Mermaid flowchart (`flowchart`/`graph`) or `sequenceDiagram` to a spec dict."""
    raw = _strip_code_fence(text)
    all_lines = raw.splitlines()
    # Skip leading blank lines, %% comments, and frontmatter
    idx = 0
    while idx < len(all_lines):
        ln = all_lines[idx].strip()
        if not ln or ln.startswith('%%'):
            idx += 1
            continue
        break
    if idx >= len(all_lines):
        _vc.chet('Mermaid input is empty')

    header = all_lines[idx].strip()
    if re.match(r'^sequenceDiagram\b', header, re.I):
        return _import_mermaid_sequence(all_lines[idx + 1:], title=title)

    m_flow = re.match(r'^(?:flowchart|graph)\s+(LR|RL|TB|TD|BT)\b(.*)$', header, re.I)
    if m_flow:
        direction = m_flow.group(1).upper()
        rest = m_flow.group(2).strip()
        body = ([rest] if rest else []) + all_lines[idx + 1:]
        return _import_mermaid_flowchart(body, direction, title=title)

    if re.match(r'^(?:flowchart|graph)\s*$', header, re.I):
        return _import_mermaid_flowchart(all_lines[idx + 1:], 'LR', title=title)

    # Fallback heuristic if header was omitted
    joined = '\n'.join(all_lines[idx:])
    if re.search(r'(?m)^\s*(?:participant|actor)\b|<<|->>|-->>', joined):
        return _import_mermaid_sequence(all_lines[idx:], title=title)
    return _import_mermaid_flowchart(all_lines[idx:], 'LR', title=title)


# ═══════════════════════════ 2. DOCKER COMPOSE IMPORTER ═══════════════════════════

def _strip_yaml_comment(line: str) -> str:
    """Strip trailing `# ...` YAML comment outside single or double quotes."""
    in_sq = False
    in_dq = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq and (i == 0 or line[i - 1] != '\\'):
            in_dq = not in_dq
        elif ch == '#' and not in_sq and not in_dq:
            if i == 0 or line[i - 1].isspace():
                return line[:i].rstrip()
    return line.rstrip()


def _parse_yaml_scalar(val: str):
    """Parse a YAML scalar, inline array `[...]`, or inline mapping `{...}`."""
    s = val.strip()
    if not s or s in ('null', 'Null', 'NULL', '~'):
        return None
    # Strip leading anchor/tag like `&default`
    if s.startswith('&') or s.startswith('*'):
        return s
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    if s.startswith('[') and s.endswith(']'):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_scalar(part) for part in _split_top_level(inner, ',')]
    if s.startswith('{') and s.endswith('}'):
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out: dict = {}
        for part in _split_top_level(inner, ','):
            k, sep, v = _split_yaml_kv(part)
            if sep:
                out[str(_parse_yaml_scalar(k))] = _parse_yaml_scalar(v)
        return out
    low = s.lower()
    if low == 'true':
        return True
    if low == 'false':
        return False
    if re.fullmatch(r'-?\d+', s):
        return int(s)
    return s


def _split_top_level(s: str, sep_ch: str, *, backslash_in_sq: bool = False) -> list[str]:
    """Split `s` on `sep_ch` outside quotes and nested `[]`, `{}`, `()`."""
    parts: list[str] = []
    cur: list[str] = []
    in_sq = False
    in_dq = False
    in_bt = False
    depth = 0
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if in_sq:
            if backslash_in_sq and ch == '\\' and i + 1 < n:
                cur.append(ch)
                cur.append(s[i + 1])
                i += 2
                continue
            if ch == "'":
                if i + 1 < n and s[i + 1] == "'":
                    cur.append("''")
                    i += 2
                    continue
                in_sq = False
            cur.append(ch)
            i += 1
            continue
        if in_dq:
            if ch == '\\' and i + 1 < n:
                cur.append(ch)
                cur.append(s[i + 1])
                i += 2
                continue
            if ch == '"':
                in_dq = False
            cur.append(ch)
            i += 1
            continue
        if in_bt:
            if ch == '`':
                in_bt = False
            cur.append(ch)
            i += 1
            continue

        if ch == "'":
            in_sq = True
        elif ch == '"':
            in_dq = True
        elif backslash_in_sq and ch == '`':
            in_bt = True
        elif ch in '([{':
            depth += 1
        elif ch in ')]}' and depth > 0:
            depth -= 1
        elif ch == sep_ch and depth == 0:
            parts.append(''.join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    tail = ''.join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _split_yaml_kv(text: str) -> tuple[str, bool, str]:
    """Split a YAML `key: value` line outside quotes (requiring colon at end or followed by space)."""
    in_sq = False
    in_dq = False
    for i, ch in enumerate(text):
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq and (i == 0 or text[i - 1] != '\\'):
            in_dq = not in_dq
        elif ch == ':' and not in_sq and not in_dq:
            if i + 1 == len(text) or text[i + 1].isspace():
                return text[:i].strip(), True, text[i + 1:].strip()
    return text.strip(), False, ''


def _parse_yaml_subset(text: str) -> dict:
    """Zero-dependency indentation-aware YAML subset parser for docker-compose files."""
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        cleaned = _strip_yaml_comment(raw.replace('\t', '  '))
        if not cleaned.strip():
            continue
        if cleaned.strip() in ('---', '...'):
            continue
        indent = len(cleaned) - len(cleaned.lstrip(' '))
        lines.append((indent, cleaned.lstrip(' ')))

    if not lines:
        return {}

    def _parse_block(idx: int, min_indent: int):
        if idx >= len(lines):
            return {}, idx
        first_ind, first_txt = lines[idx]
        if first_ind < min_indent:
            return {}, idx

        # List block
        if first_txt == '-' or first_txt.startswith('- '):
            arr: list = []
            list_ind = first_ind
            while idx < len(lines):
                ind, txt = lines[idx]
                if ind < list_ind:
                    break
                if ind > list_ind:
                    idx += 1
                    continue
                if not (txt == '-' or txt.startswith('- ')):
                    break
                item_body = txt[1:].strip()
                idx += 1
                if not item_body:
                    if idx < len(lines) and lines[idx][0] > list_ind:
                        val, idx = _parse_block(idx, lines[idx][0])
                        arr.append(val)
                    else:
                        arr.append(None)
                    continue
                k, has_kv, v = _split_yaml_kv(item_body)
                if has_kv and not (item_body.startswith('"') or item_body.startswith("'")):
                    item_dict: dict = {}
                    k_clean = str(_parse_yaml_scalar(k))
                    if v:
                        item_dict[k_clean] = _parse_yaml_scalar(v)
                    elif idx < len(lines) and lines[idx][0] > list_ind + 1:
                        sub_v, idx = _parse_block(idx, lines[idx][0])
                        item_dict[k_clean] = sub_v
                    else:
                        item_dict[k_clean] = None
                    # Consume sibling keys of this list-item mapping
                    if idx < len(lines) and lines[idx][0] > list_ind:
                        sub_ind = lines[idx][0]
                        if not (lines[idx][1] == '-' or lines[idx][1].startswith('- ')):
                            extra, idx = _parse_block(idx, sub_ind)
                            if isinstance(extra, dict):
                                item_dict.update(extra)
                    arr.append(item_dict)
                else:
                    arr.append(_parse_yaml_scalar(item_body))
            return arr, idx

        # Mapping block
        mapping: OrderedDict = OrderedDict()
        map_ind = first_ind
        while idx < len(lines):
            ind, txt = lines[idx]
            if ind < map_ind:
                break
            if ind > map_ind:
                idx += 1
                continue
            if txt == '-' or txt.startswith('- '):
                break
            k, has_kv, v = _split_yaml_kv(txt)
            idx += 1
            if not has_kv:
                continue
            k_clean = str(_parse_yaml_scalar(k))
            if k_clean == '<<':
                continue
            if v:
                # Skip YAML block scalar indicators (`|`, `>`) by consuming indented lines
                if v in ('|', '>', '|-', '>-', '|+', '>+'):
                    buf = []
                    while idx < len(lines) and lines[idx][0] > map_ind:
                        buf.append(lines[idx][1])
                        idx += 1
                    mapping[k_clean] = '\n'.join(buf)
                else:
                    mapping[k_clean] = _parse_yaml_scalar(v)
            else:
                if idx < len(lines) and (
                    lines[idx][0] > map_ind
                    or (lines[idx][0] == map_ind and (lines[idx][1] == '-' or lines[idx][1].startswith('- ')))
                ):
                    sub_v, idx = _parse_block(idx, lines[idx][0])
                    mapping[k_clean] = sub_v
                else:
                    mapping[k_clean] = {}
        return mapping, idx

    parsed, _ = _parse_block(0, lines[0][0])
    return parsed if isinstance(parsed, dict) else {}


def _resolve_compose_env(s: str) -> str:
    """Resolve Docker Compose `${VAR:-default}` / `${VAR-default}` / `${VAR}` substitutions."""
    def _sub(m: re.Match) -> str:
        op = m.group(2)
        val = m.group(3)
        if op in (':-', '-') and val is not None:
            return val.strip()
        return ''
    return re.sub(r'\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:-|-(?!>)|:\?|\?|:\+|\+)([^}]*))?\}', _sub, s)


def _extract_compose_ports(ports_val) -> list[str]:
    """Extract clean concise port badges like `:5432` from Compose `ports:` entries."""
    out: list[str] = []
    if not isinstance(ports_val, list):
        return out
    for item in ports_val:
        port_s = None
        if isinstance(item, dict):
            pub = item.get('published')
            tgt = item.get('target')
            if pub is not None:
                port_s = _resolve_compose_env(str(pub).strip()).strip()
            if not port_s and tgt is not None:
                port_s = _resolve_compose_env(str(tgt).strip()).strip()
        elif isinstance(item, (int, str)):
            raw = _resolve_compose_env(str(item).strip()).split('/', 1)[0].strip()  # drop /tcp, /udp
            # Forms: "8080:80", "127.0.0.1:5432:5432", "6379", "${PORT:-8080}:80"
            parts = raw.split(':')
            if len(parts) == 1:
                port_s = parts[0]
            elif len(parts) == 2:
                port_s = parts[0] or parts[1]
            else:
                # e.g. 127.0.0.1:5432:5432 -> take host port (parts[-2])
                port_s = parts[-2] or parts[-1]
        if port_s:
            port_s = port_s.strip()
            if port_s and f':{port_s}' not in out:
                out.append(f':{port_s}')
    return out


def _extract_compose_depends(dep_val) -> list[str]:
    """Normalize Compose `depends_on` (list of names or dict of service -> options)."""
    if isinstance(dep_val, list):
        return [str(x).strip() for x in dep_val if x]
    if isinstance(dep_val, dict):
        return [str(k).strip() for k in dep_val.keys() if k]
    return []


def _extract_compose_networks(net_val) -> list[str]:
    """Normalize Compose service `networks:` (list of names or dict of name -> config)."""
    if isinstance(net_val, list):
        return [str(x).strip() for x in net_val if x]
    if isinstance(net_val, dict):
        return [str(k).strip() for k in net_val.keys() if k]
    return []


def import_compose(text: str, *, title: str | None = None) -> dict:
    """Convert a `docker-compose.yml` file into an idiomatic `dag-lr` architecture spec."""
    raw = _strip_code_fence(text)
    data = _parse_yaml_subset(raw)
    services = data.get('services')
    if not isinstance(services, dict) or not services:
        # Compose v1 fallback: top-level keys that look like service dicts
        v1 = OrderedDict(
            (k, v) for k, v in data.items()
            if isinstance(v, dict) and any(sk in v for sk in ('image', 'build', 'ports', 'depends_on', 'command'))
        )
        services = v1
    if not services:
        _vc.chet('Docker Compose input contains no "services" definitions')

    used_ids: set[str] = set()
    svc_id_map: dict[str, str] = {}
    for svc_name in services:
        svc_id_map[str(svc_name)] = _sanitize_id(str(svc_name), used_ids, prefix='svc')

    elements: list[dict] = []
    network_members: OrderedDict[str, list[str]] = OrderedDict()

    # Collect network groupings first so frames sit cleanly in spec
    for svc_name, cfg in services.items():
        if not isinstance(cfg, dict):
            continue
        nid = svc_id_map[str(svc_name)]
        for net_name in _extract_compose_networks(cfg.get('networks')):
            network_members.setdefault(net_name, [])
            if nid not in network_members[net_name]:
                network_members[net_name].append(nid)

    # Emit custom network frames for multi-service networks
    multi_nets = [(n, m) for n, m in network_members.items() if len(m) >= 2]
    # Check whether any two network frames share a member (overlapping networks keep transparent fill)
    member_net_count: dict[str, int] = {}
    for _n, mems in multi_nets:
        for mid in mems:
            member_net_count[mid] = member_net_count.get(mid, 0) + 1
    has_overlap_nets = any(c > 1 for c in member_net_count.values())

    net_colors = ('l4', 'l3', 'l6')
    for net_idx, (net_name, members) in enumerate(multi_nets):
        fid = _sanitize_id(f'net_{net_name}', used_ids, prefix='net')
        frame_el: dict = {
            't': 'frame',
            'id': fid,
            'title': f'{net_name} (network)',
            'contains': list(members),
            'color': net_colors[net_idx % len(net_colors)],
            'dashed': True,
        }
        if not has_overlap_nets:
            frame_el['fill'] = 'soft'
        elements.append(frame_el)

    # Shape families whose label renders below the glyph (avoid `br` tag collision with below-label / br icon)
    _BELOW_LABEL_FAMILIES = frozenset({
        'db', 'bucket', 'person', 'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster',
    })

    # Emit service nodes
    for svc_name, cfg in services.items():
        cfg = cfg if isinstance(cfg, dict) else {}
        s_name = str(svc_name)
        nid = svc_id_map[s_name]
        image = str(cfg.get('image') or '')
        display = str(cfg.get('container_name') or s_name).strip()
        # Keep display concise if container_name is overly verbose
        if len(display) > 22:
            display = s_name

        preset = infer_preset(image=image, text=s_name, node_id=s_name, allow_generic=True)
        if not preset:
            preset = 'docker'

        node_el: dict = {
            't': 'node',
            'preset': preset,
            'id': nid,
            'text': display,
        }
        ports = _extract_compose_ports(cfg.get('ports'))
        if ports:
            fam, _dw, _dh, _dl, pprops, _dom = VC.PRESETS[preset]
            is_below = (fam in _BELOW_LABEL_FAMILIES) or (
                fam == 'gateway' and pprops.get('kind') != 'gateway'
            )
            tag_pos = 'tl' if is_below else 'br'
            node_el['tags'] = [{'text': p, 'pos': tag_pos} for p in ports[:2]]
        elements.append(node_el)

    # Emit `depends_on` arrows
    seen_edges: set[tuple[str, str]] = set()
    for svc_name, cfg in services.items():
        if not isinstance(cfg, dict):
            continue
        src_id = svc_id_map[str(svc_name)]
        for dep in _extract_compose_depends(cfg.get('depends_on')):
            dst_id = svc_id_map.get(dep)
            if dst_id and dst_id != src_id and (src_id, dst_id) not in seen_edges:
                seen_edges.add((src_id, dst_id))
                elements.append({'t': 'arrow', 'from': src_id, 'to': dst_id})

    spec: dict = {
        'strategy': 'architecture',
        'layout': 'dag-lr',
        'layoutRankGap': 108,
        'layoutGap': 56,
        'elements': elements,
    }
    if title:
        spec['title'] = title
    elif isinstance(data.get('name'), str) and data['name'].strip():
        spec['title'] = data['name'].strip()
    return spec


# ═══════════════════════════ 3. SQL DDL IMPORTER ═══════════════════════════

def _strip_sql_comments(sql: str) -> str:
    """Strip `-- ...`, `# ...`, and `/* ... */` SQL comments while preserving quoted literals."""
    out: list[str] = []
    i, n = 0, len(sql)
    in_sq = False
    in_dq = False
    in_bt = False
    while i < n:
        ch = sql[i]
        if in_sq:
            out.append(ch)
            if ch == '\\' and i + 1 < n:
                out.append(sql[i + 1])
                i += 2
                continue
            if ch == "'":
                if i + 1 < n and sql[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                in_sq = False
            i += 1
            continue
        if in_dq:
            out.append(ch)
            if ch == '"':
                in_dq = False
            i += 1
            continue
        if in_bt:
            out.append(ch)
            if ch == '`':
                in_bt = False
            i += 1
            continue

        if ch == "'":
            in_sq = True
            out.append(ch)
            i += 1
        elif ch == '"':
            in_dq = True
            out.append(ch)
            i += 1
        elif ch == '`':
            in_bt = True
            out.append(ch)
            i += 1
        elif ch == '-' and i + 1 < n and sql[i + 1] == '-':
            while i < n and sql[i] != '\n':
                i += 1
        elif ch == '#' and not (i + 1 < n and sql[i + 1] == '>'):
            while i < n and sql[i] != '\n':
                i += 1
        elif ch == '/' and i + 1 < n and sql[i + 1] == '*':
            i += 2
            while i + 1 < n and not (sql[i] == '*' and sql[i + 1] == '/'):
                i += 1
            i += 2
            out.append(' ')
        else:
            out.append(ch)
            i += 1
    return ''.join(out)


def _unquote_sql_ident(raw: str) -> str:
    """Strip schema prefix (`public.users` -> `users`) and identifier quotes (`"`, `` ` ``, `[]`)."""
    s = raw.strip()
    parts: list[str] = []
    cur: list[str] = []
    in_dq = False
    in_bt = False
    in_br = False
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if in_dq:
            cur.append(ch)
            if ch == '"':
                if i + 1 < n and s[i + 1] == '"':
                    cur.append('"')
                    i += 2
                    continue
                in_dq = False
        elif in_bt:
            cur.append(ch)
            if ch == '`':
                if i + 1 < n and s[i + 1] == '`':
                    cur.append('`')
                    i += 2
                    continue
                in_bt = False
        elif in_br:
            cur.append(ch)
            if ch == ']':
                if i + 1 < n and s[i + 1] == ']':
                    cur.append(']')
                    i += 2
                    continue
                in_br = False
        else:
            if ch == '"':
                in_dq = True
                cur.append(ch)
            elif ch == '`':
                in_bt = True
                cur.append(ch)
            elif ch == '[':
                in_br = True
                cur.append(ch)
            elif ch == '.':
                seg = ''.join(cur).strip()
                if seg:
                    parts.append(seg)
                cur = []
            else:
                cur.append(ch)
        i += 1
    tail = ''.join(cur).strip()
    if tail:
        parts.append(tail)
    name = parts[-1] if parts else s
    if len(name) >= 2:
        if name[0] == '"' and name[-1] == '"':
            name = name[1:-1].replace('""', '"')
        elif name[0] == '`' and name[-1] == '`':
            name = name[1:-1].replace('``', '`')
        elif name[0] == '[' and name[-1] == ']':
            name = name[1:-1].replace(']]', ']')
    return name.strip()


def _extract_balanced_parens(s: str, open_idx: int) -> tuple[str, int] | None:
    """Given index of `(`, return `(inner_text, close_idx)` respecting nested parens & quotes."""
    if open_idx >= len(s) or s[open_idx] != '(':
        return None
    depth = 0
    in_sq = False
    in_dq = False
    in_bt = False
    i = open_idx
    n = len(s)
    while i < n:
        ch = s[i]
        if in_sq:
            if ch == '\\' and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                if i + 1 < n and s[i + 1] == "'":
                    i += 2
                    continue
                in_sq = False
        elif in_dq:
            if ch == '"':
                in_dq = False
        elif in_bt:
            if ch == '`':
                in_bt = False
        else:
            if ch == "'":
                in_sq = True
            elif ch == '"':
                in_dq = True
            elif ch == '`':
                in_bt = True
            elif ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    return s[open_idx + 1:i], i
        i += 1
    return None


def _compact_sql_type(raw_type: str) -> str:
    """Normalize verbose SQL types into clean compact ER column types."""
    t = re.sub(r'\s+', ' ', raw_type.strip()).lower()
    t = re.sub(r'\s*\(\s*', '(', t)
    t = re.sub(r'\s*,\s*', ',', t)
    t = re.sub(r'\s*\)', ')', t)
    t = re.sub(r'\bcharacter\s+varying\b', 'varchar', t)
    t = re.sub(r'\btimestamp\s+with\s+time\s+zone\b', 'timestamptz', t)
    t = re.sub(r'\btimestamp\s+without\s+time\s+zone\b', 'timestamp', t)
    t = re.sub(r'\bdouble\s+precision\b', 'double', t)
    t = re.sub(r'\binteger\b', 'int', t)
    t = re.sub(r'\bboolean\b', 'bool', t)
    t = re.sub(r'\bunsigned\b', '', t).strip()
    # Keep enum compact: enum('a','b',...) -> enum
    if t.startswith('enum('):
        t = 'enum'
    return t or 'text'


_SQL_IDENT_PAT = r'(?:"(?:""|[^"])+"|`(?:``|[^`])+`|\[(?:\]\]|[^\]])+\]|[A-Za-z_][A-Za-z0-9_$]*)'
_SQL_LEADING_IDENT_RE = re.compile(rf'^\s*({_SQL_IDENT_PAT})')
_SQL_QUAL_IDENT_PAT = rf'(?:{_SQL_IDENT_PAT}\.)?{_SQL_IDENT_PAT}'


def _extract_sql_col_ident(raw: str) -> str:
    """Extract the leading SQL column identifier (supporting quoted names with spaces like `"order id"`)."""
    m = _SQL_LEADING_IDENT_RE.match(raw)
    if m:
        return _unquote_sql_ident(m.group(1))
    toks = raw.strip().split()
    return _unquote_sql_ident(toks[0]) if toks else ''
_SQL_CREATE_TABLE_RE = re.compile(
    rf'\bCREATE\s+(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\s+'
    rf'(?:IF\s+NOT\s+EXISTS\s+)?({_SQL_QUAL_IDENT_PAT})\s*\(',
    re.I,
)
_SQL_ALTER_FK_RE = re.compile(
    rf'\bALTER\s+TABLE\s+(?:ONLY\s+)?({_SQL_QUAL_IDENT_PAT})\s+ADD\s+'
    rf'(?:CONSTRAINT\s+{_SQL_IDENT_PAT}\s+)?FOREIGN\s+KEY\s*\(([^)]+)\)\s*'
    rf'REFERENCES\s+({_SQL_QUAL_IDENT_PAT})(?:\s*\(([^)]+)\))?',
    re.I,
)

# Keywords that terminate a column's type specification
_SQL_COL_STOP_KW = frozenset({
    'not', 'null', 'primary', 'unique', 'references', 'default', 'check',
    'constraint', 'auto_increment', 'autoincrement', 'generated', 'collate',
    'comment', 'on', 'key', 'identity', 'with', 'without',
})


def _parse_sql_column(clause: str) -> dict | None:
    """Parse one column definition clause inside `CREATE TABLE (...)`."""
    m_name = re.match(rf'^\s*({_SQL_IDENT_PAT})\s+(.+)$', clause, re.S)
    if not m_name:
        return None
    col_name = _unquote_sql_ident(m_name.group(1))
    rest = m_name.group(2).strip()

    # Extract type tokens up to first constraint keyword (preserving parenthesized args)
    type_parts: list[str] = []
    i, n = 0, len(rest)
    while i < n:
        while i < n and rest[i].isspace():
            i += 1
        if i >= n:
            break
        if rest[i] == '(':
            res = _extract_balanced_parens(rest, i)
            if res is None:
                break
            inner, close_i = res
            type_parts.append(f'({inner})')
            i = close_i + 1
            continue
        m_w = re.match(r'[A-Za-z_][A-Za-z0-9_]*', rest[i:])
        if not m_w:
            break
        w = m_w.group(0)
        wl = w.lower()
        # Multi-word SQL types: "double precision", "character varying", "timestamp with/without time zone"
        if wl in ('with', 'without') and type_parts and type_parts[0].lower().startswith('timestamp'):
            type_parts.append(w)
            i += m_w.end()
            continue
        if wl in _SQL_COL_STOP_KW and type_parts:
            break
        type_parts.append(w)
        i += m_w.end()

    col_type = _compact_sql_type(' '.join(type_parts))
    tail = rest[i:]

    is_pk = bool(re.search(r'\bPRIMARY\s+KEY\b', tail, re.I))
    is_not_null = bool(re.search(r'\bNOT\s+NULL\b', tail, re.I)) or is_pk
    is_unique = bool(re.search(r'\bUNIQUE\b', tail, re.I))

    ref = None
    m_ref = re.search(
        rf'\bREFERENCES\s+({_SQL_QUAL_IDENT_PAT})(?:\s*\(([^)]+)\))?',
        tail,
        re.I,
    )
    if m_ref:
        ref_tbl = _unquote_sql_ident(m_ref.group(1))
        if m_ref.group(2):
            ref_parts = _split_top_level(m_ref.group(2), ',', backslash_in_sq=True)
            ref_col = _extract_sql_col_ident(ref_parts[0]) if ref_parts else 'id'
        else:
            ref_col = 'id'
        ref = (ref_tbl, ref_col)

    return {
        'name': col_name,
        'type': col_type,
        'pk': is_pk,
        'fk': ref is not None,
        'unique': is_unique,
        'not_null': is_not_null,
        'ref': ref,
    }


def import_sql(text: str, *, title: str | None = None) -> dict:
    """Convert SQL DDL (`CREATE TABLE` / `ALTER TABLE ... FOREIGN KEY`) to an ER diagram spec."""
    cleaned = _strip_sql_comments(_strip_code_fence(text))
    tables: OrderedDict[str, dict] = OrderedDict()  # canonical_lower_name -> table info
    fks: list[dict] = []

    pos = 0
    while True:
        m = _SQL_CREATE_TABLE_RE.search(cleaned, pos)
        if not m:
            break
        tname = _unquote_sql_ident(m.group(1))
        tkey = tname.lower()
        open_paren = m.end() - 1
        bal = _extract_balanced_parens(cleaned, open_paren)
        if bal is None:
            pos = m.end()
            continue
        body, close_paren = bal
        pos = close_paren + 1

        cols: OrderedDict[str, dict] = OrderedDict()
        table_pks: list[str] = []
        table_uqs: list[str] = []

        for raw_clause in _split_top_level(body, ',', backslash_in_sq=True):
            clause = raw_clause.strip()
            if not clause:
                continue
            # Strip optional leading `CONSTRAINT name`
            c_body = re.sub(rf'^CONSTRAINT\s+{_SQL_IDENT_PAT}\s+', '', clause, flags=re.I).strip()

            # Table-level PRIMARY KEY (...)
            m_pk = re.match(r'^PRIMARY\s+KEY\s*\(([^)]+)\)', c_body, re.I)
            if m_pk:
                for ck in _split_top_level(m_pk.group(1), ',', backslash_in_sq=True):
                    cid = _extract_sql_col_ident(ck)
                    if cid:
                        table_pks.append(cid.lower())
                continue

            # Table-level FOREIGN KEY (...) REFERENCES tbl (...)
            m_fk = re.match(
                rf'^FOREIGN\s+KEY\s*\(([^)]+)\)\s*REFERENCES\s+({_SQL_QUAL_IDENT_PAT})(?:\s*\(([^)]+)\))?',
                c_body,
                re.I,
            )
            if m_fk:
                fk_cols = [c for c in (_extract_sql_col_ident(x) for x in _split_top_level(m_fk.group(1), ',', backslash_in_sq=True)) if c]
                ref_tbl = _unquote_sql_ident(m_fk.group(2))
                ref_cols = ([c for c in (_extract_sql_col_ident(x) for x in _split_top_level(m_fk.group(3), ',', backslash_in_sq=True)) if c]
                            if m_fk.group(3) else ['id'])
                fks.append({
                    'from_table': tkey,
                    'fk_col': fk_cols[0] if fk_cols else '',
                    'fk_cols': fk_cols,
                    'ref_table': ref_tbl.lower(),
                    'ref_col': ref_cols[0] if ref_cols else 'id',
                })
                continue

            # Table-level UNIQUE [KEY|INDEX] [name] (...)
            m_uq = re.match(rf'^UNIQUE(?:\s+(?:KEY|INDEX))?(?:\s+{_SQL_IDENT_PAT})?\s*\(([^)]+)\)', c_body, re.I)
            if m_uq:
                uq_cols = [c.lower() for c in (_extract_sql_col_ident(x) for x in _split_top_level(m_uq.group(1), ',', backslash_in_sq=True)) if c]
                if len(uq_cols) == 1:
                    table_uqs.append(uq_cols[0])
                continue

            # Skip non-column table clauses (CHECK, INDEX, KEY, FULLTEXT, SPATIAL, EXCLUDE)
            if re.match(r'^(?:CHECK|INDEX|KEY|FULLTEXT|SPATIAL|EXCLUDE|LIKE)\b', c_body, re.I):
                continue

            col = _parse_sql_column(clause)
            if col:
                cols[col['name'].lower()] = col
                if col['ref'] is not None:
                    ref_tbl, ref_col = col['ref']
                    fks.append({
                        'from_table': tkey,
                        'fk_col': col['name'],
                        'fk_cols': [col['name']],
                        'ref_table': ref_tbl.lower(),
                        'ref_col': ref_col,
                    })

        for pk_c in table_pks:
            if pk_c in cols:
                cols[pk_c]['pk'] = True
                cols[pk_c]['not_null'] = True
        for uq_c in table_uqs:
            if uq_c in cols:
                cols[uq_c]['unique'] = True

        tables[tkey] = {'name': tname, 'cols': cols}

    # Parse standalone ALTER TABLE ... ADD FOREIGN KEY statements
    for m_alt in _SQL_ALTER_FK_RE.finditer(cleaned):
        src_tbl = _unquote_sql_ident(m_alt.group(1)).lower()
        fk_cols = [c for c in (_extract_sql_col_ident(x) for x in _split_top_level(m_alt.group(2), ',', backslash_in_sq=True)) if c]
        ref_tbl = _unquote_sql_ident(m_alt.group(3)).lower()
        ref_cols = ([c for c in (_extract_sql_col_ident(x) for x in _split_top_level(m_alt.group(4), ',', backslash_in_sq=True)) if c]
                    if m_alt.group(4) else ['id'])
        fks.append({
            'from_table': src_tbl,
            'fk_col': fk_cols[0] if fk_cols else '',
            'fk_cols': fk_cols,
            'ref_table': ref_tbl,
            'ref_col': ref_cols[0] if ref_cols else 'id',
        })

    if not tables:
        _vc.chet('SQL input contains no CREATE TABLE statements')

    # Mark FK flags on all referencing columns
    for fk in fks:
        tbl = tables.get(fk['from_table'])
        if tbl:
            for fc in fk['fk_cols']:
                cobj = tbl['cols'].get(fc.lower())
                if cobj:
                    cobj['fk'] = True

    used_ids: set[str] = set()
    tid_map: dict[str, str] = {}
    for tkey, info in tables.items():
        tid_map[tkey] = _sanitize_id(info['name'], used_ids, prefix='tbl')

    elements: list[dict] = []
    # Highlight root / referenced parent tables subtly with `l4` (keeps accent count <= 1!)
    referenced_tables = {fk['ref_table'] for fk in fks if fk['ref_table'] in tables}

    for tkey, info in tables.items():
        fields: list[str] = []
        for col in info['cols'].values():
            flags: list[str] = []
            if col['pk']:
                flags.append('PK')
            if col['fk']:
                flags.append('FK')
            if col['unique'] and not col['pk']:
                flags.append('UQ')
            flag_s = f"  {', '.join(flags)}" if flags else ''
            fields.append(f"{col['name']}: {col['type']}{flag_s}")
        if not fields:
            fields.append('(no columns)')
        ent: dict = {
            't': 'entity',
            'id': tid_map[tkey],
            'name': info['name'],
            'fields': fields,
        }
        if tkey in referenced_tables:
            ent['color'] = 'l4'
        elements.append(ent)

    # Emit crow's-foot FK relationship arrows (parent 1 ──< N child for clean left->right DAG flow)
    seen_fk: set[tuple[str, str, str]] = set()
    for fk in fks:
        child_key = fk['from_table']
        parent_key = fk['ref_table']
        if child_key not in tid_map or parent_key not in tid_map:
            continue
        fk_col = fk['fk_col']
        dedup = (parent_key, child_key, fk_col.lower())
        if dedup in seen_fk:
            continue
        seen_fk.add(dedup)

        col_obj = tables[child_key]['cols'].get(fk_col.lower(), {})
        is_one_to_one = bool(col_obj.get('unique') or (col_obj.get('pk') and sum(
            1 for c in tables[child_key]['cols'].values() if c['pk']) == 1))
        is_not_null = bool(col_obj.get('not_null'))
        head_kind = 'one' if is_one_to_one else ('many' if is_not_null else 'zero-many')

        arr: dict = {
            't': 'arrow',
            'from': tid_map[parent_key],
            'to': tid_map[child_key],
            'tail': 'one',
            'head': head_kind,
            'size': 15,
            'labelDy': -22,
        }
        if fk_col:
            arr['text'] = fk_col
        elements.append(arr)

    spec: dict = {
        'strategy': 'data-model',
        'layout': 'dag-lr',
        'layoutRankGap': 92,
        'layoutGap': 54,
        'elements': elements,
    }
    if title:
        spec['title'] = title
    return spec


# ═══════════════════════════ 4. UNIFIED DISPATCHER ═══════════════════════════

def detect_format(text: str, filename: str | None = None) -> str:
    """Auto-detect source format from filename and content.

    Distinguishes `'mermaid'`, `'compose'`, `'sql'`, `'k8s'`, `'gha'`, `'prisma'`,
    `'openapi'`, and `'terraform'` cleanly (including multi-format YAML and JSON inputs).
    """
    ext = ''
    name_low = ''
    norm_path = ''
    if filename:
        p = pathlib.Path(filename)
        ext = p.suffix.lower()
        name_low = p.name.lower()
        norm_path = str(filename).replace('\\', '/').lower()
        # Unambiguous single-format file extensions
        if ext in ('.mmd', '.mermaid'):
            return 'mermaid'
        if ext in ('.sql', '.ddl'):
            return 'sql'
        if ext == '.prisma':
            return 'prisma'
        if ext in ('.tf', '.hcl', '.tfvars'):
            return 'terraform'

    stripped = _strip_code_fence(text or '').strip()

    # 1. JSON content inspection (`openapi` vs `terraform show -json` vs `k8s`)
    if stripped.startswith('{'):
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            if 'openapi' in obj or 'swagger' in obj:
                return 'openapi'
            if (
                ('terraform_version' in obj or 'format_version' in obj)
                and any(k in obj for k in ('values', 'planned_values', 'prior_state', 'configuration', 'resource_changes'))
            ):
                return 'terraform'
            if (
                isinstance(obj.get('values'), dict) and 'root_module' in obj['values']
            ) or (
                isinstance(obj.get('planned_values'), dict) and 'root_module' in obj['planned_values']
            ):
                return 'terraform'
            if 'apiVersion' in obj and 'kind' in obj:
                return 'k8s'
            if isinstance(obj.get('paths'), dict) and any(k in obj for k in ('info', 'components', 'definitions')):
                return 'openapi'

    # 2. Prisma schema (`model`/`enum` blocks + Prisma datasource/generator/attributes/scalar types)
    if re.search(r'(?m)^\s*(?:model|enum)\s+[A-Za-z_][A-Za-z0-9_]*\s*\{', stripped) and (
        re.search(r'(?m)^\s*(?:datasource|generator)\s+[A-Za-z_][A-Za-z0-9_]*\s*\{', stripped)
        or re.search(r'@@?(?:id|unique|relation|default|map|index)\b', stripped)
        or re.search(r'\b(?:String|Int|BigInt|Float|Decimal|Boolean|DateTime|Json|Bytes)(?:\?|\[\])?\b', stripped)
    ):
        return 'prisma'

    # 3. Terraform HCL (`resource "type" "name" {`, `data "type" "name" {`, `module "name" {`)
    if re.search(r'(?m)^\s*(?:resource|data)\s+"[A-Za-z0-9_-]+"\s+"[A-Za-z0-9_-]+"\s*\{', stripped) or (
        re.search(r'(?m)^\s*module\s+"[A-Za-z0-9_-]+"\s*\{', stripped)
        and re.search(r'(?m)^\s*(?:source\s*=|terraform\s*\{|provider\s+")', stripped)
    ):
        return 'terraform'

    # 4. Kubernetes YAML (`apiVersion:` + `kind:`) — checked BEFORE Compose/GHA/OpenAPI
    if re.search(r'(?m)^\s*apiVersion\s*:', stripped) and re.search(r'(?m)^\s*kind\s*:', stripped):
        return 'k8s'

    # 5. OpenAPI 3.x / Swagger 2.0 YAML — checked BEFORE GHA/Compose
    if re.search(r'(?m)^\s*(?:openapi|swagger)\s*:\s*[\'"]?\d+\.\d+', stripped) or (
        re.search(r'(?m)^\s*paths\s*:', stripped)
        and re.search(r'(?m)^\s*(?:info|components|definitions|servers)\s*:', stripped)
    ):
        return 'openapi'

    # 6. GitHub Actions YAML (`jobs:` + `on:` or `runs-on:`) — checked BEFORE Compose (GHA jobs can have `services:`)
    if re.search(r'(?m)^\s*jobs\s*:', stripped) and (
        re.search(r'(?m)^\s*(?:on|[\'"]on[\'"])\s*:', stripped)
        or re.search(r'(?m)^\s+runs-on\s*:', stripped)
    ):
        return 'gha'

    # 7. Mermaid header (skip leading %% comments)
    first_lines = [ln.strip() for ln in stripped.splitlines() if ln.strip() and not ln.strip().startswith('%%')]
    head = first_lines[0] if first_lines else ''
    if re.match(r'^(?:flowchart|graph|sequenceDiagram)\b', head, re.I):
        return 'mermaid'

    # 8. SQL DDL
    if re.search(r'\bCREATE\s+(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\b', stripped, re.I):
        return 'sql'

    # 9. Docker Compose YAML
    if re.search(r'(?m)^services\s*:', stripped) or (
        re.search(r'(?m)^\s*services\s*:', stripped)
        and re.search(r'(?m)^\s+(?:image|build|ports|depends_on)\s*:', stripped)
    ) or (
        re.search(r'(?m)^\s+image\s*:', stripped)
        and re.search(r'(?m)^\s+(?:ports|depends_on|networks|volumes)\s*:', stripped)
    ):
        return 'compose'

    # 10. Mermaid arrow fallback
    if re.search(r'-->|-\.->|==>|->>|-->>', stripped):
        return 'mermaid'

    # 11. Filename fallback hints for ambiguous `.yml`/`.yaml`/`.json` files
    if filename:
        if '.github/workflows/' in norm_path or norm_path.startswith('workflows/'):
            return 'gha'
        if 'openapi' in name_low or 'swagger' in name_low:
            return 'openapi'
        if any(tok in name_low for tok in ('k8s', 'kube', 'deployment', 'ingress', 'statefulset')):
            return 'k8s'
        if 'compose' in name_low or ext in ('.yml', '.yaml'):
            return 'compose'

    _vc.chet(
        'could not auto-detect input format; specify --from '
        'mermaid|compose|sql|k8s|gha|prisma|openapi|terraform explicitly'
    )


def import_source(
    kind: str,
    text: str | None = None,
    *,
    fmt: str | None = None,
    filename: str | None = None,
    name: str | None = None,
    title: str | None = None,
) -> dict:
    """Import external diagram/schema/infra source text into a validated Excalidraw spec dict.

    Supports both calling conventions:
      - `import_source(kind, text, *, filename=None, name=None, title=None)`
      - `import_source(text, fmt='auto', *, filename=None, name=None, title=None)`

    `kind` / `fmt` must be one of `SUPPORTED_FORMATS` (or a format alias).
    """
    if text is None:
        text = kind
        kind = fmt if fmt is not None else 'auto'
    elif fmt is not None:
        kind = fmt

    raw_kind = str(kind or 'auto').strip().lower()
    norm_kind = _FORMAT_ALIASES.get(raw_kind)
    if norm_kind is None:
        _vc.chet(f"unsupported import format '{kind}'. Use: {' '.join(VALID_IMPORT_FORMATS)}")
    eff_kind = detect_format(text, filename=filename) if norm_kind == 'auto' else norm_kind
    if eff_kind == 'mermaid':
        return import_mermaid(text, title=title or name)
    if eff_kind == 'compose':
        return import_compose(text, title=title or name)
    if eff_kind == 'sql':
        return import_sql(text, title=title or name)
    if eff_kind == 'k8s':
        return import_k8s(text, name=name, title=title)
    if eff_kind == 'gha':
        return import_gha(text, name=name, title=title)
    if eff_kind == 'prisma':
        return import_prisma(text, name=name, title=title)
    if eff_kind == 'openapi':
        return import_openapi(text, name=name, title=title)
    if eff_kind == 'terraform':
        return import_terraform(text, name=name, title=title)
    _vc.chet(f"unsupported import format '{eff_kind}'. Use: {' '.join(VALID_IMPORT_FORMATS)}")
