"""Zero-dependency smart importers converting Mermaid (flowchart, sequence, ER,
state, class, gantt, mindmap, pie, timeline), Docker Compose, SQL DDL,
Kubernetes YAML, GitHub Actions workflows, Prisma schemas, OpenAPI/Swagger specs,
Terraform (HCL or `show -json`), OpenTelemetry/Jaeger traces, Excalidraw scenes,
Draw.io XML, Graphviz DOT, and DBML into idiomatic, schema-valid Excalidraw specs.

100% Python 3 stdlib -- no PyYAML, sqlparse, hcl2, or third-party parsers.
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import pathlib
import re
from collections import OrderedDict

import ve_components as VC
import ve_core as _vc
import ve_yaml as _vy
from ve_yaml import MAX_INPUT_BYTES, MAX_YAML_DEPTH
from ve_importers_diagrams import (
    import_dbml,
    import_dot,
    import_drawio,
    import_excalidraw,
    import_otel,
)
from ve_importers_infra import (
    import_cloudformation,
    import_gha,
    import_k8s,
    import_openapi,
    import_prisma,
    import_terraform,
)


def _check_input_size(text: str, label: str = 'Input') -> None:
    """Enforce `MAX_INPUT_BYTES` cap before parsing untrusted diagram/schema input."""
    if not isinstance(text, str):
        return
    if len(text) > MAX_INPUT_BYTES or len(text.encode('utf-8')) > MAX_INPUT_BYTES:
        raise ValueError(f'{label} exceeds maximum allowed size of {MAX_INPUT_BYTES} bytes')

VALID_IMPORT_FORMATS = (
    'mermaid', 'compose', 'sql',
    'k8s', 'gha', 'prisma', 'openapi', 'terraform', 'cloudformation',
    'otel', 'excalidraw', 'drawio', 'dot', 'dbml',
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
    'cloudformation': 'cloudformation',
    'cfn': 'cloudformation',
    'sam': 'cloudformation',
    'aws-sam': 'cloudformation',
    'otel': 'otel',
    'opentelemetry': 'otel',
    'otlp': 'otel',
    'jaeger': 'otel',
    'trace': 'otel',
    'excalidraw': 'excalidraw',
    'exca': 'excalidraw',
    'drawio': 'drawio',
    'draw.io': 'drawio',
    'diagrams.net': 'drawio',
    'mxfile': 'drawio',
    'mxgraph': 'drawio',
    'dot': 'dot',
    'graphviz': 'dot',
    'gv': 'dot',
    'dbml': 'dbml',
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
    ('step functions', 'aws-stepfunctions'),
    ('cloudfront', 'aws-cloudfront'),
    ('origin access control', 'aws-origin-access-control'),
    ('route 53', 'aws-route53'),
    ('global accelerator', 'aws-global-accelerator'),
    ('aws waf', 'aws-waf'),
    ('network firewall', 'aws-network-firewall'),
    ('cognito', 'aws-cognito'),
    ('kinesis firehose', 'aws-firehose'),
    ('data firehose', 'aws-firehose'),
    ('kinesis', 'aws-kinesis'),
    ('bedrock guardrail', 'aws-bedrock-guardrail'),
    ('bedrock', 'aws-bedrock'),
    ('sagemaker', 'aws-sagemaker'),
    ('internet gateway', 'aws-internet-gateway'),
    ('vpc endpoint', 'aws-vpc-endpoint'),
    ('vpc lattice', 'aws-vpc-lattice'),
    ('privatelink', 'aws-privatelink'),
    ('transit gateway', 'aws-transitgateway'),
    ('direct connect', 'aws-directconnect'),
    ('cloudwatch logs', 'aws-cloudwatch-logs'),
    ('cloudwatch alarm', 'aws-cloudwatch-alarm'),
    ('cloudwatch', 'aws-cloudwatch'),
    ('managed grafana', 'aws-managed-grafana'),
    ('cloudtrail', 'aws-cloudtrail'),
    ('aws x-ray', 'aws-xray'),
    ('aws xray', 'aws-xray'),
    ('identity center', 'aws-identity-center'),
    ('aws organizations', 'aws-organizations'),
    ('aws iam', 'aws-iam'),
    ('aws kms', 'aws-kms'),
    ('certificate manager', 'aws-acm'),
    ('aws acm', 'aws-acm'),
    ('secrets manager', 'aws-secretsmanager'),
    ('ssm parameter', 'aws-ssm-parameter'),
    ('parameter store', 'aws-ssm-parameter'),
    ('systems manager', 'aws-ssm'),
    ('security hub', 'aws-security-hub'),
    ('guardduty', 'aws-guardduty'),
    ('aws inspector', 'aws-inspector'),
    ('amazon macie', 'aws-macie'),
    ('aws config', 'aws-config'),
    ('athena', 'aws-athena'),
    ('aws glue', 'aws-glue'),
    ('lake formation', 'aws-lake-formation'),
    ('quicksight', 'aws-quicksight'),
    ('amazon emr', 'aws-emr'),
    ('redshift', 'aws-redshift'),
    ('aurora', 'aws-aurora'),
    ('dynamodb', 'aws-dynamodb'),
    ('elasticache', 'aws-elasticache'),
    ('memorydb', 'aws-memorydb'),
    ('opensearch', 'aws-opensearch'),
    ('documentdb', 'aws-documentdb'),
    ('neptune', 'aws-neptune'),
    ('timestream', 'aws-timestream'),
    ('database migration', 'aws-dms'),
    ('aws dms', 'aws-dms'),
    ('amazon efs', 'aws-efs'),
    ('amazon ebs', 'aws-ebs'),
    ('amazon fsx', 'aws-fsx'),
    ('aws backup', 'aws-backup'),
    ('transfer family', 'aws-transfer-family'),
    ('iot core', 'aws-iot-core'),
    ('amazon ses', 'aws-ses'),
    ('aws ses', 'aws-ses'),
    ('fargate', 'aws-fargate'),
    ('app runner', 'aws-app-runner'),
    ('appsync', 'aws-appsync'),
    ('auto scaling', 'aws-auto-scaling-group'),
    ('codepipeline', 'aws-codepipeline'),
    ('codebuild', 'aws-codebuild'),
    ('codedeploy', 'aws-codedeploy'),
    ('codecommit', 'aws-codecommit'),
    ('cloudformation', 'aws-cloudformation'),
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

# Compound cloud sub-service phrases that refine a broader single-token brand (e.g. "Bedrock Guardrail"
# vs "Bedrock", "CloudWatch Logs" vs "CloudWatch", "Kinesis Firehose" vs "Kinesis").
_COMPOUND_BRAND_PHRASES: tuple[tuple[str, str], ...] = (
    ('bedrock guardrail', 'aws-bedrock-guardrail'),
    ('cloudwatch logs', 'aws-cloudwatch-logs'),
    ('cloudwatch alarm', 'aws-cloudwatch-alarm'),
    ('kinesis firehose', 'aws-firehose'),
    ('data firehose', 'aws-firehose'),
    ('managed grafana', 'aws-managed-grafana'),
    ('aws api gateway', 'aws-apigateway'),
    ('amazon api gateway', 'aws-apigateway'),
    ('aws eventbridge', 'aws-eventbridge'),
    ('amazon eventbridge', 'aws-eventbridge'),
    ('origin access control', 'aws-origin-access-control'),
    ('vpc endpoint', 'aws-vpc-endpoint'),
    ('vpc lattice', 'aws-vpc-lattice'),
    ('ssm parameter', 'aws-ssm-parameter'),
    ('parameter store', 'aws-ssm-parameter'),
    ('systems manager', 'aws-ssm'),
    ('secrets manager', 'aws-secretsmanager'),
    ('certificate manager', 'aws-acm'),
    ('identity center', 'aws-identity-center'),
    ('security hub', 'aws-security-hub'),
    ('lake formation', 'aws-lake-formation'),
    ('transfer family', 'aws-transfer-family'),
    ('network firewall', 'aws-network-firewall'),
    ('global accelerator', 'aws-global-accelerator'),
    ('internet gateway', 'aws-internet-gateway'),
    ('transit gateway', 'aws-transitgateway'),
    ('direct connect', 'aws-directconnect'),
    ('step functions', 'aws-stepfunctions'),
    ('iot core', 'aws-iot-core'),
    ('app runner', 'aws-app-runner'),
    ('auto scaling', 'aws-auto-scaling-group'),
)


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

    # 1b. Compound sub-service phrases before single-token matching so parent tokens don't shadow them
    for phrase, target in _COMPOUND_BRAND_PHRASES:
        if phrase in raw_lower or phrase in norm_space:
            hit = _ok(target)
            if hit:
                return hit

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


_MM_CLASS_SUFFIX_RE = re.compile(r':::[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*')
_MM_DELIM_MATCH: dict[str, str] = {'[': ']', '(': ')', '{': '}'}
_MM_DELIM_CLOSE: frozenset[str] = frozenset(')]}')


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
                mc = _MM_CLASS_SUFFIX_RE.match(s, end_pos)
                if mc:
                    end_pos = mc.end()
                return (nid, _clean_mermaid_label(raw_label, multiline=True), shape), end_pos
    mc = _MM_CLASS_SUFFIX_RE.match(s, cur)
    if mc:
        cur = mc.end()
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
    for rx, kind in _MM_EDGE_PATTERNS:
        m = rx.match(s, pos)
        if m:
            lbl = _clean_mermaid_label(m.group(1), multiline=False) if m.lastindex and m.group(1) else ''
            return (kind, lbl), m.end()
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
        # Split on `;` outside quotes & matched delimiter pairs (`[...]`, `(...)`, `{...}`)
        cur: list[str] = []
        in_q = False
        delim_stack: list[str] = []
        for ch in line:
            if ch == '"':
                in_q = not in_q
            elif not in_q:
                if ch in _MM_DELIM_MATCH:
                    delim_stack.append(_MM_DELIM_MATCH[ch])
                elif ch in _MM_DELIM_CLOSE:
                    if delim_stack and delim_stack[-1] == ch:
                        delim_stack.pop()
                elif ch == ';' and not delim_stack:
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
    sg_id_map: dict[str, str] = {}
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
            if len(sg_stack) >= MAX_YAML_DEPTH:
                raise ValueError(f'Mermaid subgraph nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
            sg_id = _sanitize_id(f'sg_{sg_raw_id}' if sg_raw_id else 'sg', used_ids, prefix='sg')
            if sg_raw_id and sg_raw_id not in sg_id_map:
                sg_id_map[sg_raw_id] = sg_id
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
                if lab is None and shp is None and rid not in id_map and rid in sg_id_map:
                    group_ids.append(sg_id_map[rid])
                else:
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

    # Resolve any forward edge reference to a subgraph ID declared later in the flowchart
    for sg_raw_id, sg_id in sg_id_map.items():
        if sg_raw_id in id_map:
            cid = id_map[sg_raw_id]
            nd = nodes.get(cid)
            if nd and not nd['explicit_label'] and not nd['explicit_shape'] and not nd['in_subgraph']:
                nodes.pop(cid, None)
                for ed in edges:
                    if ed['from'] == cid:
                        ed['from'] = sg_id
                    if ed['to'] == cid:
                        ed['to'] = sg_id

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

    # Emit edges (guarding against skipped empty subgraphs)
    valid_endpoints = set(nodes.keys()) | non_empty_sg
    for ed in edges:
        if ed['from'] not in valid_endpoints or ed['to'] not in valid_endpoints:
            continue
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
        'layoutRankGap': 112,
        'layoutGap': 58,
        'elements': elements,
    }
    if title:
        spec['title'] = title
    return spec


# ───────────────────────── Mermaid Sequence Diagram ─────────────────────────
_SEQ_MSG_RE = re.compile(
    r'^([A-Za-z0-9_][A-Za-z0-9_.-]*?)\s*'
    r'(<<-->>|<<->>|-->>|->>|-->|->|--x|-x|--\)|-\))'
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
        # Only strip `%%` comments at line start or before `:` so message text like `A->>B: 100%% ready` stays intact
        s_raw = raw_line.strip()
        if not s_raw or s_raw.startswith('%%'):
            continue
        colon_idx = s_raw.find(':')
        pct_idx = s_raw.find('%%')
        if pct_idx != -1 and (colon_idx == -1 or pct_idx < colon_idx):
            s_raw = s_raw[:pct_idx].strip()
        line = s_raw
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
            if len(frag_stack) >= MAX_YAML_DEPTH:
                raise ValueError(f'Mermaid sequence fragment nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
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
            elif arrow_op == '<<->>':
                msg['both'] = True
            elif arrow_op == '<<-->>':
                msg['both'] = True
                msg['dashed'] = True
            elif arrow_op in ('-->>', '-->'):
                msg['dashed'] = True
            elif arrow_op == '-x':
                msg['lost'] = True
            elif arrow_op == '--x':
                msg['dashed'] = True
                msg['lost'] = True
            elif arrow_op == '-)':
                msg['async'] = True
                msg['dashed'] = False
            elif arrow_op == '--)':
                msg['async'] = True
                msg['dashed'] = True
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


# ───────────────────────── Mermaid ER Diagram ─────────────────────────
_MM_ER_CARD_MAP: dict[str, str] = {
    '||': 'exactly-one',
    '1': 'exactly-one',
    '|o': 'zero-one',
    'o|': 'zero-one',
    '}|': 'one-many',
    '|{': 'one-many',
    '1+': 'one-many',
    '}o': 'zero-many',
    'o{': 'zero-many',
    '0+': 'zero-many',
}

_MM_ER_REL_RE = re.compile(
    r'^("[^"]+"|[A-Za-z0-9_][A-Za-z0-9_-]*)(?:\s+|(?=[|{}]))'
    r'(\|\||\|o|o\||\}\||\|\{|\}o|o\{|1\+|0\+|1)'
    r'(--|\.\.)'
    r'(\|\||\|o|o\||\}\||\|\{|\}o|o\{|1\+|0\+|1)'
    r'(?:\s+|(?<=[|{}]))("[^"]+"|[A-Za-z0-9_][A-Za-z0-9_-]*)'
    r'(?:\s*:\s*(.*))?$'
)


def _strip_mm_comment(raw_line: str) -> str:
    s = raw_line.strip()
    if not s or s.startswith('%%'):
        return ''
    in_q = False
    for i in range(len(s) - 1):
        if s[i] == '"' and (i == 0 or s[i - 1] != '\\'):
            in_q = not in_q
        elif not in_q and s[i : i + 2] == '%%':
            return s[:i].strip()
    return s


def _unquote_mm_ident(raw: str) -> str:
    s = str(raw or '').strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1].strip()
    return s


def _import_mermaid_er(lines: list[str], *, title: str | None = None) -> dict:
    """Parse Mermaid `erDiagram` into `t: "entity"` tables + crow's-foot cardinality arrows."""
    layout_mode = 'dag-lr'
    entities: OrderedDict[str, dict] = OrderedDict()  # canon_key -> {'name': str, 'fields': list[str]}
    rels: list[dict] = []
    cur_ent_key: str | None = None

    def _ensure_entity(raw_name: str) -> str:
        clean = _unquote_mm_ident(raw_name)
        key = clean.lower()
        if key not in entities:
            entities[key] = {'name': clean, 'fields': []}
        return key

    for raw_line in lines:
        line = _strip_mm_comment(raw_line)
        if not line:
            continue

        if cur_ent_key is not None:
            if line == '}':
                cur_ent_key = None
                continue
            # Attribute row: `type name [PK|FK|UK[, ...]] ["comment"]`
            m_attr = re.match(
                r'^([A-Za-z0-9_().\[\]-]+)\s+([A-Za-z0-9_.-]+)'
                r'(?:\s+((?:PK|FK|UK|UQ)(?:\s*,\s*(?:PK|FK|UK|UQ))*))?'
                r'(?:\s+"([^"]*)")?\s*$',
                line,
                re.I,
            )
            if m_attr:
                atype, aname, flags_raw = m_attr.group(1), m_attr.group(2), m_attr.group(3)
                flag_list: list[str] = []
                if flags_raw:
                    for fl in re.split(r'\s*,\s*', flags_raw.strip()):
                        fu = fl.upper()
                        if fu == 'UK':
                            fu = 'UQ'
                        if fu and fu not in flag_list:
                            flag_list.append(fu)
                flag_s = f"  {', '.join(flag_list)}" if flag_list else ''
                entities[cur_ent_key]['fields'].append(f'{aname}: {atype}{flag_s}')
            continue

        m_dir = re.match(r'^direction\s+(LR|RL|TB|TD|BT)\b', line, re.I)
        if m_dir:
            layout_mode = 'dag-tb' if m_dir.group(1).upper() in ('TB', 'TD', 'BT') else 'dag-lr'
            continue
        if re.match(r'^(?:accTitle|accDescr|style|classDef|class)\b', line, re.I):
            continue

        # Single-line empty entity block `USER {}`
        m_empty = re.match(r'^("[^"]+"|[A-Za-z0-9_][A-Za-z0-9_-]*)\s*\{\s*\}\s*$', line)
        if m_empty:
            _ensure_entity(m_empty.group(1))
            continue

        # Multi-line entity block open `USER {`
        m_open = re.match(r'^("[^"]+"|[A-Za-z0-9_][A-Za-z0-9_-]*)\s*\{\s*$', line)
        if m_open:
            cur_ent_key = _ensure_entity(m_open.group(1))
            continue

        # Relationship line
        m_rel = _MM_ER_REL_RE.match(line)
        if m_rel:
            l_ent, l_card, l_line, r_card, r_ent, lbl_raw = m_rel.groups()
            lk = _ensure_entity(l_ent)
            rk = _ensure_entity(r_ent)
            rels.append({
                'left': lk,
                'right': rk,
                'tail': _MM_ER_CARD_MAP.get(l_card, 'one'),
                'head': _MM_ER_CARD_MAP.get(r_card, 'many'),
                'dashed': (l_line == '..'),
                'label': _clean_mermaid_label(lbl_raw or '', multiline=False),
            })
            continue

    if not entities:
        _vc.chet('Mermaid erDiagram contains no parseable entities')

    used_ids: set[str] = set()
    eid_map: dict[str, str] = {}
    for key, info in entities.items():
        eid_map[key] = _sanitize_id(info['name'], used_ids, prefix='ent')

    # Highlight parent ("one") entities subtly with `l4`
    parent_keys = {
        r['left'] for r in rels if r['tail'] in ('exactly-one', 'one', 'zero-one')
    } | {
        r['right'] for r in rels if r['head'] in ('exactly-one', 'one', 'zero-one')
        and r['tail'] in ('one-many', 'zero-many', 'many')
    }

    elements: list[dict] = []
    for key, info in entities.items():
        flds = info['fields'] if info['fields'] else ['(entity)']
        ent_el: dict = {
            't': 'entity',
            'id': eid_map[key],
            'name': info['name'],
            'fields': flds,
        }
        if key in parent_keys:
            ent_el['color'] = 'l4'
        elements.append(ent_el)

    for r in rels:
        if r['left'] == r['right']:
            continue
        arr: dict = {
            't': 'arrow',
            'from': eid_map[r['left']],
            'to': eid_map[r['right']],
            'tail': r['tail'],
            'head': r['head'],
            'size': 15,
        }
        if r['dashed']:
            arr['dashed'] = True
        if r['label']:
            arr['text'] = r['label']
        elements.append(arr)

    max_lbl_len = max((len(r['label']) for r in rels if r['label']), default=0)
    rank_gap = max(140, min(220, int(max_lbl_len * 10 + 56)))
    spec: dict = {
        'strategy': 'data-model',
        'layout': layout_mode,
        'layoutRankGap': rank_gap,
        'layoutGap': 64,
        'elements': elements,
    }
    if title:
        spec['title'] = title
    return spec


# ───────────────────────── Mermaid State Diagram ─────────────────────────
_MM_STATE_TRANS_RE = re.compile(
    r'^(\[\*\]|[A-Za-z0-9_][A-Za-z0-9_.-]*)\s*(?:-->|->)\s*(\[\*\]|[A-Za-z0-9_][A-Za-z0-9_.-]*)(?:\s*:\s*(.*))?$'
)


def _import_mermaid_state(lines: list[str], *, title: str | None = None) -> dict:
    """Parse Mermaid `stateDiagram` / `stateDiagram-v2` into `start`/`end`/`state` + transitions."""
    layout_mode = 'dag-lr'
    used_ids: set[str] = set()
    id_map: dict[str, str] = {}
    states: OrderedDict[str, dict] = OrderedDict()
    composites: list[dict] = []
    comp_stack: list[dict] = []
    comp_prior_leaf: dict[str, str] = {}  # comp_id -> prior leaf state id if forward-referenced
    transitions: list[dict] = []
    notes: list[dict] = []

    # Track per-scope start/end markers (`None` = top-level scope, or composite id)
    scope_start: dict[str | None, str] = {}
    scope_end: dict[str | None, str] = {}

    def _cur_scope() -> str | None:
        return comp_stack[-1]['id'] if comp_stack else None

    def _ensure_marker(is_start: bool) -> str:
        sc = _cur_scope()
        tbl = scope_start if is_start else scope_end
        if sc not in tbl:
            base = f'{sc}_start' if (sc and is_start) else (
                f'{sc}_end' if sc else ('state_start' if is_start else 'state_end')
            )
            mid = _sanitize_id(base, used_ids, prefix='st')
            tbl[sc] = mid
            states[mid] = {
                'id': mid,
                'kind': 'start' if is_start else 'end',
                'title': '',
                'actions': [],
                'in_comp': sc is not None,
            }
            if comp_stack:
                comp_stack[-1]['members'].append(mid)
        return tbl[sc]

    def _ensure_state(raw_id: str, label: str | None = None, kind: str = 'state') -> str:
        is_new = raw_id not in id_map
        if is_new:
            sid = _sanitize_id(raw_id, used_ids, prefix='st')
            id_map[raw_id] = sid
            states[sid] = {
                'id': sid,
                'kind': kind,
                'title': label if label is not None else raw_id,
                'actions': [],
                'in_comp': False,
            }
        else:
            sid = id_map[raw_id]
            st = states[sid]
            if label is not None:
                st['title'] = label
            if kind != 'state':
                st['kind'] = kind
        if comp_stack and (is_new or not states[sid]['in_comp']):
            comp = comp_stack[-1]
            if sid not in comp['members']:
                comp['members'].append(sid)
            states[sid]['in_comp'] = True
        return sid

    in_multiline_note = False
    note_target = ''
    note_lines: list[str] = []

    for raw_line in lines:
        line = _strip_mm_comment(raw_line)
        if not line:
            continue

        if in_multiline_note:
            if re.match(r'^end\s+note\s*$', line, re.I):
                in_multiline_note = False
                if note_target and note_lines:
                    notes.append({'target': note_target, 'text': '\n'.join(note_lines)})
                note_target = ''
                note_lines = []
            else:
                note_lines.append(line)
            continue

        m_dir = re.match(r'^direction\s+(LR|RL|TB|TD|BT)\b', line, re.I)
        if m_dir:
            layout_mode = 'dag-tb' if m_dir.group(1).upper() in ('TB', 'TD', 'BT') else 'dag-lr'
            continue
        if re.match(r'^(?:classDef|class|style|accTitle|accDescr)\b', line, re.I) or line == '--':
            continue

        # Notes (`note right of X : text` or multiline `note right of X ... end note`)
        m_note_inline = re.match(r'^note\s+(?:left|right)\s+of\s+([A-Za-z0-9_.-]+)\s*:\s*(.+)$', line, re.I)
        if m_note_inline:
            tid = _ensure_state(m_note_inline.group(1))
            ntxt = _clean_mermaid_label(m_note_inline.group(2), multiline=True)
            if ntxt:
                notes.append({'target': tid, 'text': ntxt})
            continue
        m_note_open = re.match(r'^note\s+(?:left|right)\s+of\s+([A-Za-z0-9_.-]+)\s*$', line, re.I)
        if m_note_open:
            note_target = _ensure_state(m_note_open.group(1))
            note_lines = []
            in_multiline_note = True
            continue

        # Composite state close `}`
        if line == '}':
            if comp_stack:
                comp_stack.pop()
            continue

        # Composite state open: `state "Display" as CompId {` or `state CompId {`
        m_comp_as = re.match(r'^state\s+"([^"]+)"\s+as\s+([A-Za-z0-9_.-]+)\s*\{\s*$', line, re.I)
        m_comp_plain = re.match(r'^state\s+([A-Za-z0-9_.-]+)\s*\{\s*$', line, re.I)
        if m_comp_as or m_comp_plain:
            if len(comp_stack) >= MAX_YAML_DEPTH:
                raise ValueError(f'Mermaid state composite nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
            if m_comp_as:
                c_title = _clean_mermaid_label(m_comp_as.group(1), multiline=False)
                c_raw = m_comp_as.group(2)
            else:
                c_raw = m_comp_plain.group(1)
                c_title = c_raw
            cid = _sanitize_id(f'comp_{c_raw}', used_ids, prefix='comp')
            if c_raw in id_map and id_map[c_raw] in states:
                comp_prior_leaf[cid] = id_map[c_raw]
            id_map[c_raw] = cid
            comp_obj = {'id': cid, 'raw_id': c_raw, 'title': c_title, 'members': [], 'children': []}
            if comp_stack:
                comp_stack[-1]['children'].append(cid)
            comp_stack.append(comp_obj)
            composites.append(comp_obj)
            continue

        # Stereotyped state: `state check <<choice>>` / `<<fork>>` / `<<join>>`
        m_stereo = re.match(r'^state\s+([A-Za-z0-9_.-]+)\s+<<(choice|fork|join)>>\s*$', line, re.I)
        if m_stereo:
            rid, stype = m_stereo.group(1), m_stereo.group(2).lower()
            _ensure_state(rid, label='' if stype == 'choice' else rid, kind='choice' if stype == 'choice' else 'state')
            continue

        # Alias state declaration: `state "Label" as StateId`
        m_alias = re.match(r'^state\s+"([^"]+)"\s+as\s+([A-Za-z0-9_.-]+)\s*$', line, re.I)
        if m_alias:
            _ensure_state(m_alias.group(2), label=_clean_mermaid_label(m_alias.group(1), multiline=True))
            continue

        # Transition: `A --> B : event`
        m_tr = _MM_STATE_TRANS_RE.match(line)
        if m_tr:
            src_raw, dst_raw, lbl_raw = m_tr.groups()
            src_id = _ensure_marker(True) if src_raw == '[*]' else (
                id_map[src_raw] if src_raw in id_map and any(c['id'] == id_map[src_raw] for c in composites)
                else _ensure_state(src_raw)
            )
            dst_id = _ensure_marker(False) if dst_raw == '[*]' else (
                id_map[dst_raw] if dst_raw in id_map and any(c['id'] == id_map[dst_raw] for c in composites)
                else _ensure_state(dst_raw)
            )
            transitions.append({
                'from': src_id,
                'to': dst_id,
                'label': _clean_mermaid_label(lbl_raw or '', multiline=False),
            })
            continue

        # State description / action: `StateId : entry / action`
        m_desc = re.match(r'^([A-Za-z0-9_][A-Za-z0-9_.-]*)\s*:\s*(.+)$', line)
        if m_desc:
            sid = _ensure_state(m_desc.group(1))
            act = _clean_mermaid_label(m_desc.group(2), multiline=False)
            if act and sid in states:
                states[sid]['actions'].append(act)
            continue

    if not states and not composites:
        _vc.chet('Mermaid stateDiagram contains no parseable states')

    # Resolve forward transition references to composite states declared later in the file
    for comp in composites:
        old_sid = comp_prior_leaf.get(comp['id'])
        if old_sid and old_sid in states and (comp['members'] or comp['children']):
            old_st = states.pop(old_sid)
            if old_st['title'] and comp['title'] == comp['raw_id']:
                comp['title'] = old_st['title']
            for tr in transitions:
                if tr['from'] == old_sid:
                    tr['from'] = comp['id']
                if tr['to'] == old_sid:
                    tr['to'] = comp['id']
            for other_c in composites:
                if old_sid in other_c['members']:
                    other_c['members'] = [m for m in other_c['members'] if m != old_sid]
                    if comp['id'] not in other_c['children']:
                        other_c['children'].append(comp['id'])

    # Bottom-up non-empty composite state check
    non_empty_comp: set[str] = set()
    for comp in reversed(composites):
        valid_kids = [c for c in comp['children'] if c in non_empty_comp]
        if comp['members'] or valid_kids:
            non_empty_comp.add(comp['id'])

    elements: list[dict] = []
    zone_cols = ('l4', 'l3', 'l6')
    for idx, comp in enumerate(composites):
        if comp['id'] not in non_empty_comp:
            continue
        contains = list(comp['members']) + [c for c in comp['children'] if c in non_empty_comp]
        elements.append({
            't': 'state',
            'kind': 'composite',
            'id': comp['id'],
            'title': comp['title'],
            'contains': contains,
            'color': zone_cols[idx % len(zone_cols)],
            'fill': 'soft',
        })

    for sid, st in states.items():
        if st['kind'] == 'start':
            elements.append({'t': 'start', 'id': sid})
        elif st['kind'] == 'end':
            elements.append({'t': 'end', 'id': sid})
        elif st['kind'] == 'choice':
            el: dict = {'t': 'state', 'kind': 'choice', 'id': sid, 'color': 'l4', 'fill': 'soft'}
            if st['title']:
                el['title'] = st['title']
            elements.append(el)
        else:
            el = {'t': 'state', 'id': sid, 'title': st['title'], 'fill': 'soft'}
            if st['actions']:
                el['actions'] = st['actions']
            elements.append(el)

    valid_ids = set(states.keys()) | non_empty_comp
    for tr in transitions:
        if tr['from'] not in valid_ids or tr['to'] not in valid_ids:
            continue
        arr: dict = {'t': 'arrow', 'from': tr['from'], 'to': tr['to']}
        if tr['label']:
            arr['text'] = tr['label']
            arr['size'] = 15
        elements.append(arr)

    for n_idx, nt in enumerate(notes):
        if nt['target'] in valid_ids:
            nid = _sanitize_id(f'note_{n_idx}', used_ids, prefix='note')
            elements.append({
                't': 'note',
                'id': nid,
                'below': nt['target'],
                'gap': 18,
                'to': nt['target'],
                'text': nt['text'],
                'color': 'muted',
            })

    spec: dict = {
        'strategy': 'mechanism',
        'layout': layout_mode,
        'layoutRankGap': 112,
        'layoutGap': 52,
        'elements': elements,
    }
    if title:
        spec['title'] = title
    return spec


# ───────────────────────── Mermaid Class Diagram ─────────────────────────
_MM_CLASS_REL_RE = re.compile(
    r'^([A-Za-z0-9_~.-]+)\s*'
    r'(?:"([^"]*)"\s*)?'
    r'(<\|--|--\|>|<\|\.\.|\.\.\|>|\*--|--\*|o--|--o|<-->|-->|<--|<!--|<\.\.>|<\.\.|\.\.>|(?<![-<.])(?:--|\.\.)(?![->.]))'
    r'\s*(?:"([^"]*)"\s*)?'
    r'([A-Za-z0-9_~.-]+)'
    r'(?:\s*:\s*(.*))?$'
)


def _clean_mm_generic(name: str) -> str:
    """Convert Mermaid generic notation `List~Item~` into `List<Item>`."""
    return re.sub(r'~([^~]+)~', r'<\1>', name.strip())


def _import_mermaid_class(lines: list[str], *, title: str | None = None) -> dict:
    """Parse Mermaid `classDiagram` into `t: "entity"` boxes + UML inheritance/composition/association arrows."""
    layout_mode = 'dag-tb'
    used_ids: set[str] = set()
    id_map: dict[str, str] = {}
    classes: OrderedDict[str, dict] = OrderedDict()
    namespaces: list[dict] = []
    ns_stack: list[dict] = []
    rels: list[dict] = []

    def _ensure_class(raw_name: str, display: str | None = None) -> str:
        clean_key = raw_name.strip().split('~', 1)[0]
        is_new = clean_key not in id_map
        if is_new:
            cid = _sanitize_id(clean_key, used_ids, prefix='cls')
            id_map[clean_key] = cid
            classes[cid] = {
                'id': cid,
                'name': _clean_mm_generic(display or raw_name),
                'stereotype': '',
                'attrs': [],
                'methods': [],
                'in_ns': False,
            }
        else:
            cid = id_map[clean_key]
            if display:
                classes[cid]['name'] = _clean_mm_generic(display)
        if ns_stack and (is_new or not classes[cid]['in_ns']):
            ns = ns_stack[-1]
            if cid not in ns['members']:
                ns['members'].append(cid)
            classes[cid]['in_ns'] = True
        return cid

    def _add_member(cid: str, raw_member: str) -> None:
        m = _clean_mm_generic(raw_member.strip())
        if not m:
            return
        m_st = re.match(r'^<<([^>]+)>>$', m)
        if m_st:
            classes[cid]['stereotype'] = m_st.group(1).strip()
            return
        if '(' in m and ')' in m:
            classes[cid]['methods'].append(m)
        else:
            classes[cid]['attrs'].append(m)

    cur_cls_id: str | None = None

    for raw_line in lines:
        line = _strip_mm_comment(raw_line)
        if not line:
            continue

        if cur_cls_id is not None:
            if line == '}':
                cur_cls_id = None
                continue
            _add_member(cur_cls_id, line)
            continue

        m_dir = re.match(r'^direction\s+(LR|RL|TB|TD|BT)\b', line, re.I)
        if m_dir:
            layout_mode = 'dag-lr' if m_dir.group(1).upper() in ('LR', 'RL') else 'dag-tb'
            continue
        if re.match(r'^(?:note\b|link\b|click\b|callback\b|cssClass\b|style\b|classDef\b|accTitle|accDescr)', line, re.I):
            continue

        # Namespace block open/close
        m_ns = re.match(r'^namespace\s+([A-Za-z0-9_.-]+)\s*\{\s*$', line, re.I)
        if m_ns:
            if len(ns_stack) >= MAX_YAML_DEPTH:
                raise ValueError(f'Mermaid class namespace nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
            ns_title = m_ns.group(1)
            ns_id = _sanitize_id(f'ns_{ns_title}', used_ids, prefix='ns')
            ns_obj = {'id': ns_id, 'title': ns_title, 'members': [], 'children': []}
            if ns_stack:
                ns_stack[-1]['children'].append(ns_id)
            ns_stack.append(ns_obj)
            namespaces.append(ns_obj)
            continue

        if line == '}':
            if ns_stack:
                ns_stack.pop()
            continue

        # Standalone annotation: `<<interface>> Shape`
        m_ann = re.match(r'^<<([^>]+)>>\s+([A-Za-z0-9_~.-]+)\s*$', line)
        if m_ann:
            cid = _ensure_class(m_ann.group(2))
            classes[cid]['stereotype'] = m_ann.group(1).strip()
            continue

        # Class declaration: `class Foo["Display"] {` or `class Foo {` or `class Foo`
        m_cls = re.match(
            r'^class\s+([A-Za-z0-9_~.-]+)(?:\s*\["([^"]+)"\])?(?:\s*:::[^\s{]+)?\s*(\{)?\s*(\})?$',
            line,
        )
        if m_cls:
            cname, disp, open_b, close_b = m_cls.groups()
            cid = _ensure_class(cname, display=disp)
            if open_b and not close_b:
                cur_cls_id = cid
            continue

        # Relationship line
        m_rel = _MM_CLASS_REL_RE.match(line)
        if m_rel:
            l_cls, l_card, op, r_card, r_cls, lbl_raw = m_rel.groups()
            lid = _ensure_class(l_cls)
            rid = _ensure_class(r_cls)
            rels.append({
                'left': lid,
                'right': rid,
                'op': op,
                'l_card': (l_card or '').strip(),
                'r_card': (r_card or '').strip(),
                'label': _clean_mermaid_label(lbl_raw or '', multiline=False),
            })
            continue

        # Standalone member line: `ClassName : +String name`
        m_mem = re.match(r'^([A-Za-z0-9_~.-]+)\s*:\s*(.+)$', line)
        if m_mem:
            cid = _ensure_class(m_mem.group(1))
            _add_member(cid, m_mem.group(2))
            continue

    if not classes:
        _vc.chet('Mermaid classDiagram contains no parseable classes')

    # Identify base classes (inheritance/realization targets) for subtle accent highlighting
    base_cls_ids: set[str] = set()
    for r in rels:
        if r['op'] in ('<|--', '<|..'):
            base_cls_ids.add(r['left'])
        elif r['op'] in ('--|>', '..|>'):
            base_cls_ids.add(r['right'])

    elements: list[dict] = []

    # Emit non-empty namespace frames
    non_empty_ns: set[str] = set()
    for ns in reversed(namespaces):
        valid_kids = [c for c in ns['children'] if c in non_empty_ns]
        if ns['members'] or valid_kids:
            non_empty_ns.add(ns['id'])
    ns_cols = ('l4', 'l3', 'l6')
    for idx, ns in enumerate(namespaces):
        if ns['id'] not in non_empty_ns:
            continue
        contains = list(ns['members']) + [c for c in ns['children'] if c in non_empty_ns]
        elements.append({
            't': 'frame',
            'id': ns['id'],
            'title': ns['title'],
            'contains': contains,
            'color': ns_cols[idx % len(ns_cols)],
            'dashed': True,
            'fill': 'soft',
        })

    # Emit classes as `t: "entity"` (schema-valid + metric-compatible UML class boxes)
    for cid, cinfo in classes.items():
        st = cinfo['stereotype']
        hdr_name = f'«{st}» {cinfo["name"]}' if st else cinfo['name']
        fields = list(cinfo['attrs']) + list(cinfo['methods'])
        if not fields:
            fields = ['(class)']
        ent_el: dict = {
            't': 'entity',
            'id': cid,
            'name': hdr_name,
            'fields': fields,
        }
        st_low = st.lower()
        if st_low in ('interface', 'abstract') or cid in base_cls_ids:
            ent_el['color'] = 'l4'
        elif st_low in ('enumeration', 'enum', 'service'):
            ent_el['color'] = 'l6'
        elements.append(ent_el)

    # Emit UML relationship arrows
    for r in rels:
        if r['left'] == r['right']:
            continue
        op = r['op']
        arr: dict = {'t': 'arrow', 'from': r['left'], 'to': r['right'], 'size': 15}
        if op == '<|--':
            arr['tail'] = 'inherit'
            arr['head'] = 'none'
        elif op == '--|>':
            arr['head'] = 'inherit'
        elif op == '<|..':
            arr['tail'] = 'inherit'
            arr['head'] = 'none'
            arr['dashed'] = True
        elif op == '..|>':
            arr['head'] = 'inherit'
            arr['dashed'] = True
        elif op == '*--':
            arr['tail'] = 'compose'
            arr['head'] = 'none'
        elif op == '--*':
            arr['head'] = 'compose'
        elif op == 'o--':
            arr['tail'] = 'aggregate'
            arr['head'] = 'none'
        elif op == '--o':
            arr['head'] = 'aggregate'
        elif op == '<-->':
            arr['both'] = True
        elif op in ('<--', '<!--'):
            arr['tail'] = 'arrow'
            arr['head'] = 'none'
        elif op == '<..>':
            arr['both'] = True
            arr['dashed'] = True
        elif op == '<..':
            arr['tail'] = 'arrow'
            arr['head'] = 'none'
            arr['dashed'] = True
        elif op == '..>':
            arr['dashed'] = True
        elif op == '--':
            arr['head'] = 'none'
        elif op == '..':
            arr['head'] = 'none'
            arr['dashed'] = True

        # Compose optional label + cardinality cleanly
        lbl_parts: list[str] = []
        if r['label']:
            lbl_parts.append(r['label'])
        if r['l_card'] or r['r_card']:
            card_txt = f"{r['l_card'] or '*'} -> {r['r_card'] or '*'}"
            lbl_parts.append(f'({card_txt})' if r['label'] else card_txt)
        if lbl_parts:
            arr['text'] = ' '.join(lbl_parts)
        elements.append(arr)

    spec: dict = {
        'strategy': 'data-model',
        'layout': layout_mode,
        'layoutRankGap': 112,
        'layoutGap': 58,
        'elements': elements,
    }
    if title:
        spec['title'] = title
    return spec


# ───────────────────────── Mermaid Gantt Chart ─────────────────────────
def _parse_gantt_date(tok: str) -> _dt.date | None:
    s = tok.strip()
    # Handle `YYYY-MM-DD HH:MM` -> date part
    m_iso = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b', s)
    if m_iso:
        try:
            return _dt.date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    m_dmy = re.match(r'^(\d{1,2})-(\d{1,2})-(\d{4})$', s)
    if m_dmy:
        try:
            return _dt.date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
        except ValueError:
            return None
    return None


def _parse_gantt_duration(tok: str) -> float | None:
    s = tok.strip()
    m = re.fullmatch(r'(\d+(?:\.\d+)?)\s*([dwhmMs])', s)
    if m:
        val = float(m.group(1))
        unit = m.group(2)
        if unit == 'd':
            return val
        if unit == 'w':
            return val * 7.0
        if unit == 'h':
            return round(val / 24.0, 3)
        if unit == 'm':
            return round(val / 1440.0, 4)
        if unit == 'M':
            return val * 30.0
        if unit == 's':
            return round(val / 86400.0, 5)
    return None


def _import_mermaid_gantt(lines: list[str], *, title: str | None = None) -> dict:
    """Parse Mermaid `gantt` chart into native `t: "gantt"` with sections, bars, milestones & deps."""
    gantt_title: str | None = title
    cur_section: str | None = None
    used_ids: set[str] = set()
    parsed_tasks: list[dict] = []
    by_raw_id: dict[str, dict] = {}
    origin_date: _dt.date | None = None
    prev_end: float = 0.0

    _STATUS_TAGS = frozenset({'done', 'active', 'crit', 'milestone', 'vert'})

    for raw_line in lines:
        line = _strip_mm_comment(raw_line)
        if not line:
            continue
        m_title = re.match(r'^title\s+(.+)$', line, re.I)
        if m_title:
            if not gantt_title:
                gantt_title = _clean_mermaid_label(m_title.group(1), multiline=False)
            continue
        m_sec = re.match(r'^section\s+(.+)$', line, re.I)
        if m_sec:
            cur_section = _clean_mermaid_label(m_sec.group(1), multiline=False)
            continue
        if re.match(r'^(?:dateFormat|axisFormat|excludes|includes|todayMarker|tickInterval|weekday|weekend|click)\b', line, re.I):
            continue
        if ':' not in line:
            continue

        lbl_raw, meta_raw = line.split(':', 1)
        label = _clean_mermaid_label(lbl_raw, multiline=False)
        if not label:
            continue
        tokens = [t.strip() for t in meta_raw.split(',') if t.strip()]

        tags: set[str] = set()
        task_raw_id: str | None = None
        deps: list[str] = []
        start_val: float | None = None
        end_val: float | None = None
        dur_val: float | None = None

        # Strip leading status tags
        ti = 0
        while ti < len(tokens) and tokens[ti].lower() in _STATUS_TAGS:
            tags.add(tokens[ti].lower())
            ti += 1
        rem = tokens[ti:]

        # Remaining fields: optional [id], optional [start|after ...], optional [end|duration]
        for idx_r, tok in enumerate(rem):
            m_after = re.match(r'^after\s+(.+)$', tok, re.I)
            if m_after:
                dep_names = [d.strip() for d in m_after.group(1).split() if d.strip()]
                deps.extend(dep_names)
                dep_ends = [by_raw_id[d]['end'] for d in dep_names if d in by_raw_id]
                if dep_ends:
                    start_val = max(dep_ends)
                continue
            dt = _parse_gantt_date(tok)
            if dt is not None:
                if origin_date is None:
                    origin_date = dt
                day_off = float((dt - origin_date).days)
                if start_val is None:
                    start_val = day_off
                else:
                    end_val = day_off
                continue
            dur = _parse_gantt_duration(tok)
            if dur is not None:
                dur_val = dur
                continue
            # Numeric offset / duration
            if re.fullmatch(r'\d+(?:\.\d+)?', tok):
                fv = float(tok)
                if start_val is None and idx_r < len(rem) - 1:
                    start_val = fv
                else:
                    dur_val = fv
                continue
            # Otherwise treat as task ID if not yet assigned
            if task_raw_id is None and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', tok):
                task_raw_id = tok

        is_milestone = 'milestone' in tags or 'vert' in tags
        if start_val is None:
            start_val = prev_end
        if is_milestone:
            end_val = start_val
        elif end_val is None:
            eff_dur = dur_val if (dur_val is not None and dur_val > 0) else 3.0
            end_val = start_val + eff_dur
        elif end_val < start_val:
            end_val = start_val + 1.0

        prev_end = end_val
        tid = _sanitize_id(task_raw_id or label[:16], used_ids, prefix='t')
        rec = {
            'id': tid,
            'raw_id': task_raw_id,
            'label': label,
            'group': cur_section,
            'start': round(start_val, 2),
            'end': round(end_val, 2),
            'tags': tags,
            'deps': deps,
            'milestone': is_milestone,
        }
        parsed_tasks.append(rec)
        if task_raw_id:
            by_raw_id[task_raw_id] = rec

    if not parsed_tasks:
        _vc.chet('Mermaid gantt contains no parseable tasks')

    # Shift all tasks so earliest start >= 0
    min_st = min(t['start'] for t in parsed_tasks)
    if min_st < 0:
        shift = -min_st
        for t in parsed_tasks:
            t['start'] = round(t['start'] + shift, 2)
            t['end'] = round(t['end'] + shift, 2)
        if origin_date is not None:
            origin_date = origin_date - _dt.timedelta(days=int(round(shift)))
        min_st = 0.0

    max_en = max(t['end'] for t in parsed_tasks)
    if max_en <= min_st:
        max_en = min_st + 1.0

    spec_tasks: list[dict] = []
    for t in parsed_tasks:
        tk: dict = {
            'id': t['id'],
            'label': t['label'],
            'start': t['start'],
            'end': t['end'],
        }
        if t['group']:
            tk['group'] = t['group']
        if t['milestone']:
            tk['milestone'] = True
            tk['color'] = 'warn'
        elif 'crit' in t['tags']:
            tk['color'] = 'err'
        dep_ids = [by_raw_id[d]['id'] for d in t['deps'] if d in by_raw_id and by_raw_id[d]['id'] != t['id']]
        if dep_ids:
            tk['dependsOn'] = dep_ids
        spec_tasks.append(tk)

    gantt_el: dict = {
        't': 'gantt',
        'id': 'gantt',
        'x': 20,
        'y': 20,
        'start': round(min_st, 2),
        'end': round(max_en, 2),
        'tasks': spec_tasks,
    }
    if gantt_title:
        gantt_el['title'] = gantt_title
    if origin_date is not None:
        span = max_en - min_st
        n_ticks = max(2, min(7, int(math.ceil(span)) + 1))
        step_d = span / max(n_ticks - 1, 1)
        gantt_el['ticks'] = [
            (origin_date + _dt.timedelta(days=int(round(min_st + i * step_d)))).strftime('%b %d')
            for i in range(n_ticks)
        ]
    else:
        gantt_el['unit'] = 'd'

    spec: dict = {
        'strategy': 'mechanism',
        'target': 'docs',
        'elements': [gantt_el],
    }
    if gantt_title:
        spec['title'] = gantt_title
    return spec


# ───────────────────────── Mermaid Mindmap ─────────────────────────
_MM_MINDMAP_WRAPPERS: tuple[tuple[str, str], ...] = (
    ('((', '))'),
    ('))', '(('),
    ('{{', '}}'),
    ('(', ')'),
    ('[', ']'),
    (')', '('),
)


def _clean_mindmap_label(raw: str) -> str:
    s = _MM_CLASS_SUFFIX_RE.sub('', raw.strip()).strip()
    for op_d, cl_d in _MM_MINDMAP_WRAPPERS:
        idx_op = s.find(op_d)
        if idx_op != -1 and s.endswith(cl_d) and len(s) > idx_op + len(op_d) + len(cl_d):
            prefix = s[:idx_op].strip()
            if not prefix or re.fullmatch(r'[A-Za-z0-9_.-]+', prefix):
                inner = s[idx_op + len(op_d) : -len(cl_d)]
                return _clean_mermaid_label(inner, multiline=False)
    return _clean_mermaid_label(s, multiline=False)


def _import_mermaid_mindmap(lines: list[str], *, title: str | None = None) -> dict:
    """Parse Mermaid `mindmap` indented tree into native `t: "mindmap"`."""
    roots: list[dict] = []
    stack: list[tuple[int, dict]] = []
    used_ids: set[str] = set()

    for raw_line in lines:
        expanded = raw_line.expandtabs(4)
        stripped = _strip_mm_comment(expanded)
        if not stripped:
            continue
        if stripped.startswith('::icon(') or stripped.startswith(':::'):
            continue
        indent = len(expanded) - len(expanded.lstrip(' '))
        text = _clean_mindmap_label(stripped)
        if not text:
            continue
        nid = _sanitize_id(text[:18], used_ids, prefix='mm')
        node: dict = {'id': nid, 'text': text, 'children': []}

        while stack and indent <= stack[-1][0]:
            stack.pop()
        if len(stack) >= MAX_YAML_DEPTH:
            raise ValueError(f'Mermaid mindmap nesting depth exceeds maximum of {MAX_YAML_DEPTH}')
        if stack:
            stack[-1][1]['children'].append(node)
        else:
            roots.append(node)
        stack.append((indent, node))

    if not roots:
        _vc.chet('Mermaid mindmap contains no parseable nodes')

    # Clean empty children arrays for compact specs
    def _prune(nd: dict) -> dict:
        kids = [_prune(c) for c in nd.get('children') or []]
        out = {'id': nd['id'], 'text': nd['text']}
        if kids:
            out['children'] = kids
        return out

    if len(roots) == 1:
        root_node = _prune(roots[0])
    else:
        root_node = {
            'id': _sanitize_id('mm_root', used_ids, prefix='mm'),
            'text': title or 'Mindmap',
            'children': [_prune(r) for r in roots],
        }

    n_top = len(root_node.get('children') or [])
    mm_el: dict = {
        't': 'mindmap',
        'id': 'mindmap',
        'x': 20,
        'y': 20,
        'layout': 'radial' if n_top >= 3 else 'right',
        'root': root_node,
    }
    spec: dict = {
        'strategy': 'mechanism',
        'target': 'docs',
        'elements': [mm_el],
    }
    if title:
        spec['title'] = title
    elif root_node.get('text'):
        spec['title'] = root_node['text']
    return spec


# ───────────────────────── Mermaid Pie Chart ─────────────────────────
def _import_mermaid_pie(lines: list[str], header: str, *, title: str | None = None) -> dict:
    """Parse Mermaid `pie` chart into native `t: "donut"`."""
    pie_title: str | None = title
    m_ht = re.search(r'\btitle\s+(.+)$', header, re.I)
    if m_ht and not pie_title:
        pie_title = _clean_mermaid_label(m_ht.group(1), multiline=False)

    slices: list[dict] = []
    for raw_line in lines:
        line = _strip_mm_comment(raw_line)
        if not line:
            continue
        m_t = re.match(r'^title\s+(.+)$', line, re.I)
        if m_t:
            if not pie_title:
                pie_title = _clean_mermaid_label(m_t.group(1), multiline=False)
            continue
        m_sl = re.match(r'^"([^"]+)"\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*$', line)
        if not m_sl:
            m_sl = re.match(r"^'([^']+)'\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*$", line)
        if m_sl:
            val = float(m_sl.group(2))
            if math.isfinite(val) and val >= 0:
                slices.append({'label': _clean_mermaid_label(m_sl.group(1), multiline=False), 'value': val})

    if not slices:
        _vc.chet('Mermaid pie chart contains no parseable slices')

    donut_el: dict = {
        't': 'donut',
        'id': 'pie',
        'x': 20,
        'y': 20,
        'r': 92,
        'innerRatio': 0.52,
        'showPct': True,
        'legend': 'right',
        'slices': slices,
    }
    if pie_title:
        donut_el['title'] = pie_title

    spec: dict = {
        'strategy': 'mechanism',
        'elements': [donut_el],
    }
    if pie_title:
        spec['title'] = pie_title
    return spec


# ───────────────────────── Mermaid Timeline ─────────────────────────
def _import_mermaid_timeline(lines: list[str], *, title: str | None = None) -> dict:
    """Parse Mermaid `timeline` into native `t: "axis"` + `t: "steps"`."""
    tl_title: str | None = title
    cur_section: str | None = None
    entries: list[dict] = []

    for raw_line in lines:
        line = _strip_mm_comment(raw_line)
        if not line:
            continue
        m_t = re.match(r'^title\s+(.+)$', line, re.I)
        if m_t:
            if not tl_title:
                tl_title = _clean_mermaid_label(m_t.group(1), multiline=False)
            continue
        m_sec = re.match(r'^section\s+(.+)$', line, re.I)
        if m_sec:
            cur_section = _clean_mermaid_label(m_sec.group(1), multiline=False)
            continue
        # Continuation event `: More details`
        if line.startswith(':'):
            ev = _clean_mermaid_label(line[1:], multiline=False)
            if ev and entries:
                entries[-1]['events'].append(ev)
            continue
        parts = [_clean_mermaid_label(p, multiline=False) for p in line.split(':')]
        parts = [p for p in parts if p]
        if not parts:
            continue
        period = parts[0]
        evs = parts[1:] if len(parts) > 1 else []
        entries.append({'period': period, 'events': evs, 'section': cur_section})

    if not entries:
        _vc.chet('Mermaid timeline contains no parseable entries')

    # Horizontal axis showing evenly sampled milestone ticks + detailed steps list below
    sec_colors = ('l4', 'l3', 'l6')
    sec_map: dict[str, str] = {}
    step_items: list[dict] = []
    for ent in entries:
        sec = ent['section']
        if sec and sec not in sec_map:
            sec_map[sec] = sec_colors[len(sec_map) % len(sec_colors)]
        ev_txt = '; '.join(ent['events']) if ent['events'] else ''
        prefix = f'[{sec}] ' if sec else ''
        full_txt = f"{prefix}{ent['period']}: {ev_txt}" if ev_txt else f"{prefix}{ent['period']}"
        it: dict = {'text': full_txt}
        if sec:
            it['color'] = sec_map[sec]
        step_items.append(it)

    # Cap tick labels on axis to <= 6 short labels with generous width so ticks never collide
    raw_ticks = [e['period'][:14] for e in entries]
    if len(raw_ticks) > 6:
        idxs = [round(i * (len(raw_ticks) - 1) / 5) for i in range(6)]
        axis_ticks = [raw_ticks[k] for k in idxs]
    else:
        axis_ticks = raw_ticks
    axis_len = max(520, len(axis_ticks) * 115)

    elements: list[dict] = [
        {
            't': 'axis',
            'x': 40,
            'y': 50,
            'length': axis_len,
            'ticks': axis_ticks,
            'color': 'l4',
        },
        {
            't': 'steps',
            'x': 40,
            'y': 110,
            'title': tl_title or 'Timeline',
            'items': step_items,
        },
    ]

    spec: dict = {
        'strategy': 'mechanism',
        'elements': elements,
    }
    if tl_title:
        spec['title'] = tl_title
    return spec


def _strip_mermaid_frontmatter(all_lines: list[str]) -> tuple[int, str | None]:
    """Skip leading blank lines, `%%` comments, and optional YAML frontmatter (`--- ... ---`).

    Returns `(first_body_line_idx, frontmatter_title_or_None)`.
    """
    idx = 0
    n = len(all_lines)
    while idx < n:
        ln = all_lines[idx].strip()
        if not ln or ln.startswith('%%'):
            idx += 1
            continue
        break
    fm_title: str | None = None
    if idx < n and all_lines[idx].strip() == '---':
        fm_end: int | None = None
        for j in range(idx + 1, n):
            if all_lines[j].strip() in ('---', '...'):
                fm_end = j
                break
        if fm_end is not None:
            fm_text = '\n'.join(all_lines[idx + 1:fm_end])
            if fm_text.strip():
                try:
                    fm_doc = _vy.parse_yaml(fm_text)
                    if isinstance(fm_doc, dict) and isinstance(fm_doc.get('title'), str) and fm_doc['title'].strip():
                        fm_title = fm_doc['title'].strip()
                except Exception:
                    pass
            idx = fm_end + 1
            while idx < n:
                ln = all_lines[idx].strip()
                if not ln or ln.startswith('%%'):
                    idx += 1
                    continue
                break
    return idx, fm_title


def import_mermaid(text: str, *, title: str | None = None) -> dict:
    """Convert Mermaid diagrams (`flowchart`/`graph`, `sequenceDiagram`, `erDiagram`,
    `stateDiagram`/`stateDiagram-v2`, `classDiagram`, `gantt`, `mindmap`, `pie`, `timeline`)
    into a schema-valid spec dict.
    """
    _check_input_size(text, 'Mermaid input')
    raw = _strip_code_fence(text)
    all_lines = raw.splitlines()
    idx, fm_title = _strip_mermaid_frontmatter(all_lines)
    if title is None and fm_title:
        title = fm_title
    if idx >= len(all_lines):
        _vc.chet('Mermaid input is empty')

    header = all_lines[idx].strip()
    if re.match(r'^sequenceDiagram\b', header, re.I):
        return _import_mermaid_sequence(all_lines[idx + 1:], title=title)
    if re.match(r'^erDiagram\b', header, re.I):
        return _import_mermaid_er(all_lines[idx + 1:], title=title)
    if re.match(r'^stateDiagram(?:-v2)?\b', header, re.I):
        return _import_mermaid_state(all_lines[idx + 1:], title=title)
    if re.match(r'^classDiagram(?:-v2)?\b', header, re.I):
        return _import_mermaid_class(all_lines[idx + 1:], title=title)
    if re.match(r'^gantt\b', header, re.I):
        return _import_mermaid_gantt(all_lines[idx + 1:], title=title)
    if re.match(r'^mindmap\b', header, re.I):
        return _import_mermaid_mindmap(all_lines[idx + 1:], title=title)
    if re.match(r'^pie\b', header, re.I):
        return _import_mermaid_pie(all_lines[idx + 1:], header, title=title)
    if re.match(r'^timeline\b', header, re.I):
        return _import_mermaid_timeline(all_lines[idx + 1:], title=title)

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


def _parse_compose_yaml(text: str) -> dict:
    """Parse Docker Compose YAML via the unified hardened `ve_yaml` parser."""
    _check_input_size(text, 'Docker Compose input')
    parsed = _vy.parse_yaml(text)
    return parsed if isinstance(parsed, dict) else {}


# Compatibility alias delegating to `ve_yaml.parse_yaml`
_parse_yaml_subset = _parse_compose_yaml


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
    _check_input_size(text, 'Docker Compose input')
    raw = _strip_code_fence(text)
    data = _parse_compose_yaml(raw)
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
        elif (
            ch == '#'
            and (i == 0 or sql[i - 1] in ' \t\r\n')
            and not (i + 1 < n and sql[i + 1] in ('>', '-', '#'))
        ):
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


_SQL_WORD_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')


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
        m_w = _SQL_WORD_RE.match(rest, i)
        if not m_w:
            break
        w = m_w.group(0)
        wl = w.lower()
        # Multi-word SQL types: "double precision", "character varying", "timestamp with/without time zone"
        if wl in ('with', 'without') and type_parts and type_parts[0].lower().startswith('timestamp'):
            type_parts.append(w)
            i = m_w.end()
            continue
        if wl in _SQL_COL_STOP_KW and type_parts:
            break
        type_parts.append(w)
        i = m_w.end()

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
    _check_input_size(text, 'SQL input')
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
        'layoutRankGap': 112,
        'layoutGap': 58,
        'elements': elements,
    }
    if title:
        spec['title'] = title
    return spec


# ═══════════════════════════ 4. UNIFIED DISPATCHER ═══════════════════════════

def detect_format(text: str, filename: str | None = None) -> str:
    """Auto-detect source format from filename and content.

    Distinguishes `'mermaid'`, `'compose'`, `'sql'`, `'k8s'`, `'gha'`, `'prisma'`,
    `'openapi'`, `'terraform'`, `'otel'`, `'excalidraw'`, `'drawio'`, `'dot'`,
    and `'dbml'` cleanly (including multi-format YAML, JSON, and XML inputs).
    """
    _check_input_size(text, 'Input')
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
        if ext == '.excalidraw':
            return 'excalidraw'
        if ext in ('.drawio', '.dio'):
            return 'drawio'
        if ext in ('.dot', '.gv'):
            return 'dot'
        if ext == '.dbml':
            return 'dbml'

    stripped = _strip_code_fence(text or '').strip()

    # 1. Draw.io / diagrams.net XML (`<mxfile>` or `<mxGraphModel>`)
    if re.search(r'<mx(?:file|GraphModel)\b', stripped, re.I):
        return 'drawio'

    # 2. JSON content inspection (`openapi`, `terraform`, `k8s`, `excalidraw`, `otel`)
    if stripped.startswith('{') or stripped.startswith('['):
        try:
            obj = json.loads(stripped)
        except (json.JSONDecodeError, RecursionError):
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
            if 'AWSTemplateFormatVersion' in obj or (
                isinstance(obj.get('Resources'), dict)
                and obj['Resources']
                and any(
                    isinstance(rv, dict) and str(rv.get('Type') or '').startswith(('AWS::', 'Custom::'))
                    for rv in obj['Resources'].values()
                )
            ):
                return 'cloudformation'
            if 'apiVersion' in obj and 'kind' in obj:
                return 'k8s'
            if obj.get('type') == 'excalidraw':
                return 'excalidraw'
            if isinstance(obj.get('resourceSpans'), list):
                return 'otel'
            if (
                isinstance(obj.get('data'), list)
                and obj['data']
                and isinstance(obj['data'][0], dict)
                and ('spans' in obj['data'][0] or 'traceID' in obj['data'][0])
            ):
                return 'otel'
            if (
                isinstance(obj.get('spans'), list)
                and obj['spans']
                and isinstance(obj['spans'][0], dict)
                and any(
                    k in obj['spans'][0]
                    for k in ('spanId', 'spanID', 'span_id', 'startTimeUnixNano', 'startTime', 'duration', 'durationMs', 'operationName', 'op')
                )
            ):
                return 'otel'
            if (
                isinstance(obj.get('elements'), list)
                and obj['elements']
                and isinstance(obj['elements'][0], dict)
                and obj['elements'][0].get('type') in ('rectangle', 'diamond', 'ellipse', 'arrow', 'line', 'text', 'frame')
                and any(k in obj['elements'][0] for k in ('strokeColor', 'roughness', 'versionNonce', 'startBinding', 'backgroundColor'))
            ):
                return 'excalidraw'
            if isinstance(obj.get('paths'), dict) and any(k in obj for k in ('info', 'components', 'definitions')):
                return 'openapi'
        elif isinstance(obj, list) and obj and isinstance(obj[0], dict):
            first = obj[0]
            if any(k in first for k in ('spanId', 'spanID', 'span_id', 'startTimeUnixNano', 'operationName')) or (
                ('service' in first or 'serviceName' in first)
                and any(k in first for k in ('duration', 'durationMs', 'start', 'startMs'))
            ):
                return 'otel'
            if first.get('type') in ('rectangle', 'diamond', 'ellipse', 'arrow', 'line', 'text', 'frame') and (
                'strokeColor' in first or ('x' in first and 'y' in first and 'width' in first)
            ):
                return 'excalidraw'

    # 3. Graphviz DOT (`[strict] (digraph|graph) [name] {`) -- checked BEFORE Mermaid `graph LR`!
    dot_probe = re.sub(r'/\*.*?\*/', ' ', stripped, flags=re.S)
    dot_probe = re.sub(r'(?m)^\s*(?://|#).*$', '', dot_probe).lstrip()
    if re.match(r'^(?:strict\s+)?(?:di)?graph\s*(?:[A-Za-z_][A-Za-z0-9_]*|"[^"]*")?\s*\{', dot_probe, re.I):
        return 'dot'

    # 4. Mermaid header (all 9 diagram types, skipping leading %% comments & YAML frontmatter)
    s_lines = stripped.splitlines()
    fm_idx, _ = _strip_mermaid_frontmatter(s_lines)
    head = s_lines[fm_idx].strip() if fm_idx < len(s_lines) else ''
    if re.match(
        r'^(?:flowchart\b|graph(?:\s+(?:LR|RL|TB|TD|BT)\b|\s*$)|sequenceDiagram\b'
        r'|erDiagram\b|stateDiagram(?:-v2)?\b|classDiagram(?:-v2)?\b'
        r'|gantt\b|mindmap\b|pie\b|timeline\b)',
        head,
        re.I,
    ):
        return 'mermaid'

    # 5. Prisma schema (`model`/`enum` blocks + Prisma datasource/generator/attributes/scalar types)
    if re.search(r'(?m)^\s*(?:model|enum)\s+[A-Za-z_][A-Za-z0-9_]*\s*\{', stripped) and (
        re.search(r'(?m)^\s*(?:datasource|generator)\s+[A-Za-z_][A-Za-z0-9_]*\s*\{', stripped)
        or re.search(r'@@?(?:id|unique|relation|default|map|index)\b', stripped)
        or re.search(r'\b(?:String|Int|BigInt|Float|Decimal|Boolean|DateTime|Json|Bytes)(?:\?|\[\])?\b', stripped)
    ):
        return 'prisma'

    # 6. DBML (`Table name { ... }`, `TableGroup ... {`, `Ref: a.id < b.a_id`)
    if (
        re.search(
            r'(?m)^\s*Table\s+(?:"[^"]+"|`[^`]+`|[A-Za-z_][A-Za-z0-9_.-]*)\s*(?:as\s+[A-Za-z_][A-Za-z0-9_]*\s*)?(?:\[[^\]]*\]\s*)?\{',
            stripped,
        )
        or re.search(r'(?m)^\s*TableGroup\s+\S+\s*\{', stripped)
        or re.search(r'(?m)^\s*Ref\b[^:\n]*:\s*\S+\.\S+\s*(?:<>|[><-])\s*\S+\.\S+', stripped)
    ):
        return 'dbml'

    # 7. Terraform HCL (`resource "type" "name" {`, `data "type" "name" {`, `module "name" {`)
    if re.search(r'(?m)^\s*(?:resource|data)\s+"[A-Za-z0-9_-]+"\s+"[A-Za-z0-9_-]+"\s*\{', stripped) or (
        re.search(r'(?m)^\s*module\s+"[A-Za-z0-9_-]+"\s*\{', stripped)
        and re.search(r'(?m)^\s*(?:source\s*=|terraform\s*\{|provider\s+")', stripped)
    ):
        return 'terraform'

    # 7b. AWS CloudFormation / SAM YAML (`AWSTemplateFormatVersion:` or `Resources:` + `Type: AWS::...`)
    if re.search(r'(?m)^\s*AWSTemplateFormatVersion\s*:', stripped) or (
        re.search(r'(?m)^Resources\s*:', stripped)
        and re.search(r'(?m)^\s+Type\s*:\s*[\'"]?(?:AWS|Custom)::[A-Za-z0-9]+::[A-Za-z0-9]+', stripped)
    ):
        return 'cloudformation'

    # 8. Kubernetes YAML (`apiVersion:` + `kind:`) -- checked BEFORE Compose/GHA/OpenAPI
    if re.search(r'(?m)^\s*apiVersion\s*:', stripped) and re.search(r'(?m)^\s*kind\s*:', stripped):
        return 'k8s'

    # 9. OpenAPI 3.x / Swagger 2.0 YAML -- checked BEFORE GHA/Compose
    if re.search(r'(?m)^\s*(?:openapi|swagger)\s*:\s*[\'"]?\d+\.\d+', stripped) or (
        re.search(r'(?m)^\s*paths\s*:', stripped)
        and re.search(r'(?m)^\s*(?:info|components|definitions|servers)\s*:', stripped)
    ):
        return 'openapi'

    # 10. GitHub Actions YAML (`jobs:` + `on:` or `runs-on:`) -- checked BEFORE Compose
    if re.search(r'(?m)^\s*jobs\s*:', stripped) and (
        re.search(r'(?m)^\s*(?:on|[\'"]on[\'"])\s*:', stripped)
        or re.search(r'(?m)^\s+runs-on\s*:', stripped)
    ):
        return 'gha'

    # 11. SQL DDL
    if re.search(r'\bCREATE\s+(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\b', stripped, re.I):
        return 'sql'

    # 12. Docker Compose YAML
    if re.search(r'(?m)^services\s*:', stripped) or (
        re.search(r'(?m)^\s*services\s*:', stripped)
        and re.search(r'(?m)^\s+(?:image|build|ports|depends_on)\s*:', stripped)
    ) or (
        re.search(r'(?m)^\s+image\s*:', stripped)
        and re.search(r'(?m)^\s+(?:ports|depends_on|networks|volumes)\s*:', stripped)
    ):
        return 'compose'

    # 13. Mermaid arrow fallback
    if re.search(r'-->|-\.->|==>|->>|-->>', stripped):
        return 'mermaid'

    # 14. Filename fallback hints for ambiguous `.yml`/`.yaml`/`.json`/`.xml` files
    if filename:
        if '.github/workflows/' in norm_path or norm_path.startswith('workflows/'):
            return 'gha'
        if 'openapi' in name_low or 'swagger' in name_low:
            return 'openapi'
        if any(tok in name_low for tok in ('otel', 'jaeger', 'trace')):
            return 'otel'
        if 'drawio' in name_low:
            return 'drawio'
        if any(tok in name_low for tok in ('k8s', 'kube', 'deployment', 'ingress', 'statefulset')):
            return 'k8s'
        if 'compose' in name_low or ext in ('.yml', '.yaml'):
            return 'compose'

    _vc.chet(
        'could not auto-detect input format; specify --from '
        'mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|cloudformation|otel|excalidraw|drawio|dot|dbml explicitly'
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
    """Import external diagram/schema/infra/telemetry source text into a validated Excalidraw spec dict.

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
    if eff_kind == 'cloudformation':
        return import_cloudformation(text, name=name, title=title)
    if eff_kind == 'otel':
        return import_otel(text, title=title or name)
    if eff_kind == 'excalidraw':
        return import_excalidraw(text, title=title or name)
    if eff_kind == 'drawio':
        return import_drawio(text, title=title or name)
    if eff_kind == 'dot':
        return import_dot(text, title=title or name)
    if eff_kind == 'dbml':
        return import_dbml(text, title=title or name)
    _vc.chet(f"unsupported import format '{eff_kind}'. Use: {' '.join(VALID_IMPORT_FORMATS)}")
