#!/usr/bin/env python3
"""Rebuild assets/tech-logos.json from CC0 brand SVG packs (@iconify-json/logos + simple-icons).

    python3 scripts/build_logos.py <path-to-node_modules>

Sources (both CC0-1.0; trademarks belong to their respective owners and are used only
to identify the named technology in architecture diagrams):
  - @iconify-json/logos  (https://github.com/gilbarbara/logos)
  - simple-icons         (https://github.com/simple-icons/simple-icons)

Each entry stores compact normalized SVG metadata {w, h, body, src} plus a global
`aliases` table so `ve.py` renders crisp offline base64 brand logo badges with zero
runtime npm dependencies.
"""
import json, pathlib, re, sys

# (output_key, key_in_@iconify-json/logos)
LOGOS = [
    # 1 · Clients
    ('react', 'react'),
    ('nextjs', 'nextjs-icon'),
    ('vue', 'vue'),
    ('angular', 'angular-icon'),
    ('android', 'android-icon'),
    ('ios', 'apple'),
    ('flutter', 'flutter-icon'),
    ('chrome', 'chrome'),
    ('bash', 'bash-icon'),
    # 2 · Edge, Networking & Routing
    ('nginx', 'nginx'),
    ('envoy', 'envoy-icon'),
    ('traefik', 'traefik-proxy-icon'),
    ('kong', 'kong-icon'),
    ('cloudflare', 'cloudflare-icon'),
    ('cloudfront', 'aws-cloudfront'),
    ('alb', 'aws-elb'),
    ('apigateway', 'aws-api-gateway'),
    ('route53', 'aws-route53'),
    ('waf', 'aws-waf'),
    ('graphql', 'graphql'),
    ('grpc', 'grpc'),
    ('vpc', 'aws-vpc'),
    # 3 · Compute, Containers, Serverless & Data Processing
    ('docker', 'docker-icon'),
    ('kubernetes', 'kubernetes'),
    ('helm', 'helm'),
    ('terraform', 'terraform-icon'),
    ('lambda', 'aws-lambda'),
    ('ec2', 'aws-ec2'),
    ('ecs', 'aws-ecs'),
    ('eks', 'aws-eks'),
    ('cloudrun', 'google-cloud-run'),
    ('cloudfunctions', 'google-cloud-functions'),
    ('vercel', 'vercel-icon'),
    ('github', 'github-icon'),
    ('githubactions', 'github-actions'),
    ('gitlab', 'gitlab-icon'),
    ('nodejs', 'nodejs-icon'),
    ('nestjs', 'nestjs'),
    ('python', 'python'),
    ('fastapi', 'fastapi-icon'),
    ('go', 'go'),
    ('java', 'java'),
    ('spring', 'spring-icon'),
    ('rust', 'rust'),
    ('dotnet', 'dotnet'),
    ('typescript', 'typescript-icon'),
    ('dbt', 'dbt-icon'),
    ('airflow', 'airflow-icon'),
    ('temporal', 'temporal-icon'),
    # 4 · Databases & Persistent Storage
    ('postgres', 'postgresql'),
    ('mysql', 'mysql-icon'),
    ('mariadb', 'mariadb-icon'),
    ('supabase', 'supabase-icon'),
    ('mongodb', 'mongodb-icon'),
    ('dynamodb', 'aws-dynamodb'),
    ('firestore', 'firebase-icon'),
    ('clickhouse', 'clickhouse-icon'),
    ('snowflake', 'snowflake-icon'),
    ('redshift', 'aws-redshift'),
    ('elasticsearch', 'elasticsearch'),
    ('opensearch', 'opensearch-icon'),
    ('meilisearch', 'meilisearch'),
    ('influxdb', 'influxdb-icon'),
    ('qdrant', 'qdrant-icon'),
    ('pinecone', 'pinecone-icon'),
    ('milvus', 'milvus-icon'),
    ('etcd', 'etcd'),
    ('rds', 'aws-rds'),
    ('aurora', 'aws-aurora'),
    ('s3', 'aws-s3'),
    # 5 · Caching & In-Memory
    ('redis', 'redis'),
    ('memcached', 'memcached'),
    ('valkey', 'valkey-icon'),
    ('elasticache', 'aws-elasticache'),
    # 6 · Messaging, Streaming & Event-Driven
    ('kafka', 'kafka-icon'),
    ('rabbitmq', 'rabbitmq-icon'),
    ('nats', 'nats-icon'),
    ('sqs', 'aws-sqs'),
    ('sns', 'aws-sns'),
    ('eventbridge', 'aws-eventbridge'),
    ('kinesis', 'aws-kinesis'),
    # 7 & 8 · Coordination, Security & Identity
    ('consul', 'consul'),
    ('vault', 'vault-icon'),
    ('auth0', 'auth0-icon'),
    ('okta', 'okta-icon'),
    ('cognito', 'aws-cognito'),
    ('oauth', 'oauth'),
    ('jwt', 'jwt-icon'),
    ('iam', 'aws-iam'),
    ('kms', 'aws-kms'),
    ('secretsmanager', 'aws-secrets-manager'),
    # 9 · Observability & Telemetry
    ('prometheus', 'prometheus'),
    ('grafana', 'grafana'),
    ('opentelemetry', 'opentelemetry-icon'),
    ('datadog', 'datadog-icon'),
    ('sentry', 'sentry-icon'),
    ('cloudwatch', 'aws-cloudwatch'),
    ('pagerduty', 'pagerduty-icon'),
    # 10 · AI, ML, RAG & External SaaS / Cloud
    ('openai', 'openai-icon'),
    ('anthropic', 'anthropic-icon'),
    ('claude', 'claude-icon'),
    ('gemini', 'google-gemini-icon'),
    ('ollama', 'ollama'),
    ('pytorch', 'pytorch-icon'),
    ('langchain', 'langchain-icon'),
    ('google', 'google-icon'),
    ('twilio', 'twilio-icon'),
    ('slack', 'slack-icon'),
    ('aws', 'aws'),
    ('gcp', 'google-cloud'),
    ('azure', 'azure-icon'),
    # 11 · Hardware, OS, Compute & Orchestration
    ('amd', 'amd'),
    ('intel', 'intel'),
    ('linux', 'linux-tux'),
    ('ubuntu', 'ubuntu'),
    ('rancher', 'rancher-icon'),
    ('openshift', 'openshift'),
    ('nomad', 'nomad-icon'),
    ('fly', 'fly-icon'),
    ('railway', 'railway'),
    # 12 · Networking, VPN & Realtime Protocols
    ('tailscale', 'tailscale'),
    ('websocket', 'websocket'),
    ('socketio', 'socket-io'),
    ('webrtc', 'webrtc'),
    # 13 · DevOps, Git, CI/CD, Registries & Feature Flags
    ('git', 'git-icon'),
    ('bitbucket', 'bitbucket'),
    ('circleci', 'circleci'),
    ('ansible', 'ansible'),
    ('pulumi', 'pulumi-icon'),
    ('npm', 'npm-icon'),
    ('pypi', 'pypi'),
    ('launchdarkly', 'launchdarkly-icon'),
    ('posthog', 'posthog-icon'),
    # 14 · Data Lakehouse, Query Engines, BI & APIs
    ('databricks', 'databricks-icon'),
    ('superset', 'apache-superset-icon'),
    ('metabase', 'metabase'),
    ('tableau', 'tableau-icon'),
    ('looker', 'looker-icon'),
    ('powerbi', 'microsoft-power-bi'),
    ('airbyte', 'airbyte-icon'),
    ('presto', 'presto-icon'),
    ('hasura', 'hasura-icon'),
    # 15 · Ledger & Web3
    ('ethereum', 'ethereum-color'),
    ('solidity', 'solidity'),
]

# (output_key, simple-icons slug, crisp readable brand hex on lit-light pill)
SIMPLE = [
    ('cockroachdb', 'cockroachlabs', '#6933FF'),
    ('scylladb', 'scylladb', '#0284C7'),
    ('sqlite', 'sqlite', '#003B57'),
    ('duckdb', 'duckdb', '#D99B00'),
    ('neo4j', 'neo4j', '#018BFF'),
    ('timescaledb', 'timescale', '#D97706'),
    ('cassandra', 'apachecassandra', '#1287B1'),
    ('bigquery', 'googlebigquery', '#4285F4'),
    ('gcs', 'googlecloudstorage', '#4285F4'),
    ('minio', 'minio', '#C72E49'),
    ('pubsub', 'googlepubsub', '#4285F4'),
    ('pulsar', 'apachepulsar', '#188FFF'),
    ('celery', 'celery', '#37814A'),
    ('haproxy', 'haproxy', '#169BD6'),
    ('istio', 'istio', '#466BB0'),
    ('linkerd', 'linkerd', '#00A896'),
    ('fastly', 'fastly', '#FF282D'),
    ('spark', 'apachespark', '#E25A1C'),
    ('flink', 'apacheflink', '#E6526F'),
    ('argo', 'argo', '#EF7B4D'),
    ('jenkins', 'jenkins', '#D24939'),
    ('prisma', 'prisma', '#2D3748'),
    ('ray', 'ray', '#028CF0'),
    ('keycloak', 'keycloak', '#4D4D4D'),
    ('jaeger', 'jaeger', '#0284C7'),
    ('kibana', 'kibana', '#005571'),
    ('logstash', 'logstash', '#005571'),
    ('fluentd', 'fluentd', '#0E83C8'),
    ('splunk', 'splunk', '#111827'),
    ('huggingface', 'huggingface', '#D97706'),
    ('vllm', 'vllm', '#0284C7'),
    ('mcp', 'modelcontextprotocol', '#111827'),
    ('stripe', 'stripe', '#635BFF'),
    # Additional Networking, DevOps, Data, MLOps & Ledger logos
    ('nvidia', 'nvidia', '#76B900'),
    ('wireguard', 'wireguard', '#88171A'),
    ('openvpn', 'openvpn', '#EA7E20'),
    ('cisco', 'cisco', '#049FD9'),
    ('pfsense', 'pfsense', '#212121'),
    ('harbor', 'harbor', '#60B932'),
    ('mqtt', 'mqtt', '#660066'),
    ('chainlink', 'chainlink', '#375BD2'),
    ('prefect', 'prefect', '#070E10'),
    ('mlflow', 'mlflow', '#0194E2'),
    ('wandb', 'weightsandbiases', '#D97706'),
    ('render', 'render', '#111827'),
    ('trino', 'trino', '#DD00A1'),
    ('apachesuperset', 'apachesuperset', '#20A7C9'),
    ('apacheairflow', 'apacheairflow', '#017CEE'),
    ('debian', 'debian', '#A81D33'),
    ('flyway', 'flyway', '#CC0200'),
]

ALIASES = {
    'postgresql': 'postgres',
    'pg': 'postgres',
    'mongo': 'mongodb',
    'es': 'elasticsearch',
    'elastic': 'elasticsearch',
    'k8s': 'kubernetes',
    'rmq': 'rabbitmq',
    'node': 'nodejs',
    'ts': 'typescript',
    'py': 'python',
    'golang': 'go',
    'apigw': 'apigateway',
    'api-gateway': 'apigateway',
    'elb': 'alb',
    'nlb': 'alb',
    'apple': 'ios',
    'firebase': 'firestore',
    'otel': 'opentelemetry',
    'prom': 'prometheus',
    'hf': 'huggingface',
    'google-cloud': 'gcp',
    'amazon-s3': 's3',
    'aws-s3': 's3',
    'aws-sqs': 'sqs',
    'aws-sns': 'sns',
    'aws-lambda': 'lambda',
    'aws-dynamodb': 'dynamodb',
    'aws-rds': 'rds',
    'aws-cloudfront': 'cloudfront',
    'aws-waf': 'waf',
    'aws-alb': 'alb',
    'aws-elb': 'alb',
    'aws-api-gateway': 'apigateway',
    'aws-kinesis': 'kinesis',
    'aws-eventbridge': 'eventbridge',
    'aws-elasticache': 'elasticache',
    'aws-cloudwatch': 'cloudwatch',
    'aws-cognito': 'cognito',
    'aws-iam': 'iam',
    'aws-kms': 'kms',
    'aws-vpc': 'vpc',
    'aws-ec2': 'ec2',
    'aws-ecs': 'ecs',
    'aws-eks': 'eks',
    'aws-aurora': 'aurora',
    'aws-redshift': 'redshift',
    'aws-route-53': 'route53',
    'aws-secrets-manager': 'secretsmanager',
    'gcp-bigquery': 'bigquery',
    'gcp-cloud-storage': 'gcs',
    'gcp-pub-sub': 'pubsub',
    'gcp-cloud-run': 'cloudrun',
    'gcp-cloud-functions': 'cloudfunctions',
    'db-postgres': 'postgres',
    'db-mysql': 'mysql',
    'db-kafka': 'kafka',
    'db-cassandra': 'cassandra',
    'db-elasticsearch': 'elasticsearch',
    'db-snowflake': 'snowflake',
    'tech-redis': 'redis',
    'tech-kubernetes': 'kubernetes',
    'tech-neo4j': 'neo4j',
    'tech-terraform': 'terraform',
    'arch-docker': 'docker',
    'arch-github': 'github',
    'arch-slack': 'slack',
    'argocd': 'argo',
    'github-actions': 'githubactions',
    'ws': 'websocket',
    'socket.io': 'socketio',
    'wg': 'wireguard',
    'eth': 'ethereum',
    'power-bi': 'powerbi',
    'fly.io': 'fly',
    'ld': 'launchdarkly',
    'w&b': 'wandb',
    'weights-and-biases': 'wandb',
}

_PATH_RE = re.compile(r'<path\b[^>]*\bd="([^"]+)"', re.S)


def _trim_body(body):
    return re.sub(r'\s+', ' ', body).strip()


def build(node_modules, dst):
    """Extract curated icons from @iconify-json/logos and simple-icons into `dst`."""
    nm = pathlib.Path(node_modules)
    logos_file = nm / '@iconify-json' / 'logos' / 'icons.json'
    si_dir = nm / 'simple-icons' / 'icons'
    if not logos_file.exists():
        sys.exit(f'missing {logos_file}')
    if not si_dir.exists():
        sys.exit(f'missing {si_dir}')

    logos_data = json.loads(logos_file.read_text(encoding='utf-8'))
    l_icons = logos_data.get('icons', {})
    def_w = logos_data.get('width', 256)
    def_h = logos_data.get('height', 256)

    out_icons = {}
    missing = []

    for out_key, src_key in LOGOS:
        ic = l_icons.get(src_key)
        if not ic or not ic.get('body'):
            missing.append(f'logos:{src_key}')
            continue
        w = round(float(ic.get('width', def_w)), 2)
        h = round(float(ic.get('height', def_h)), 2)
        out_icons[out_key] = {
            'w': int(w) if w.is_integer() else w,
            'h': int(h) if h.is_integer() else h,
            'body': _trim_body(ic['body']),
            'src': 'iconify-logos',
        }

    for out_key, slug, hx in SIMPLE:
        svg_f = si_dir / f'{slug}.svg'
        if not svg_f.exists():
            missing.append(f'simple-icons:{slug}')
            continue
        m = _PATH_RE.search(svg_f.read_text(encoding='utf-8'))
        if not m:
            missing.append(f'simple-icons:{slug}(no path)')
            continue
        out_icons[out_key] = {
            'w': 24,
            'h': 24,
            'body': f'<path fill="{hx}" d="{m.group(1)}"/>',
            'src': 'simple-icons',
        }

    if missing:
        sys.exit(f'icons not found: {missing}')

    bad_alias = [f'{k}->{v}' for k, v in ALIASES.items() if v not in out_icons]
    if bad_alias:
        sys.exit(f'broken aliases: {bad_alias}')

    payload = {'icons': out_icons, 'aliases': ALIASES}
    dst = pathlib.Path(dst)
    dst.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(len(out_icons), 'tech logos ->', dst, f'{dst.stat().st_size // 1024}KB')
    return payload


_AWS_CAT_BG = {
    'compute':       ('#ED7100', '#C8511B'),
    'storage':       ('#3F8624', '#276B14'),
    'database':      ('#3B48CC', '#25319E'),
    'cache':         ('#3B48CC', '#25319E'),
    'messaging':     ('#E7157B', '#B0084D'),
    'networking':    ('#8C4FFF', '#5B2BBE'),
    'security':      ('#DD344C', '#A6172D'),
    'analytics':     ('#8C4FFF', '#5B2BBE'),
    'ai':            ('#01A88D', '#017562'),
    'observability': ('#E7157B', '#B0084D'),
    'devops':        ('#527FFF', '#2B51C4'),
}

_GCP_BG = ('#4285F4', '#1967D2')
_AZURE_CAT_BG = {
    'compute':       ('#0078D4', '#005A9E'),
    'database':      ('#0078D4', '#198AB3'),
    'cache':         ('#D83B01', '#A4262C'),
    'storage':       ('#008272', '#005B50'),
    'messaging':     ('#773ADC', '#5222A8'),
    'networking':    ('#0078D4', '#004E8C'),
    'security':      ('#E3008C', '#9E0062'),
    'ai':            ('#00B7C3', '#0078D4'),
    'analytics':     ('#5C2D91', '#3B1A66'),
    'observability': ('#0078D4', '#005A9E'),
    'devops':        ('#0078D4', '#004578'),
}

# Crisp 64x64 centered white SVG service marks for offline cloud badges
_CLOUD_GLYPH_SVG = {
    'cpu':          '<rect x="21" y="21" width="22" height="22" rx="3" fill="none" stroke="#fff" stroke-width="3"/><rect x="27" y="27" width="10" height="10" fill="#fff"/><path stroke="#fff" stroke-width="2.6" stroke-linecap="round" d="M26 14v5M32 14v5M38 14v5M26 45v5M32 45v5M38 45v5M14 26h5M14 32h5M14 38h5M45 26h5M45 32h5M45 38h5"/>',
    'lambda':       '<path fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" d="M22 18h8l12 28h5M31 32L20 46"/>',
    'containers':   '<rect x="24" y="16" width="16" height="13" rx="2" fill="none" stroke="#fff" stroke-width="2.8"/><rect x="14" y="33" width="16" height="13" rx="2" fill="none" stroke="#fff" stroke-width="2.8"/><rect x="34" y="33" width="16" height="13" rx="2" fill="#fff"/>',
    'k8s-wheel':    '<circle cx="32" cy="32" r="13" fill="none" stroke="#fff" stroke-width="3"/><circle cx="32" cy="32" r="5" fill="#fff"/><path stroke="#fff" stroke-width="2.6" stroke-linecap="round" d="M32 14v5M47 22l-4 3M49 38l-5-1M40 49l-3-4M24 49l3-4M15 38l5-1M17 22l4 3"/>',
    'fargate':      '<rect x="20" y="17" width="24" height="18" rx="3" fill="none" stroke="#fff" stroke-width="3"/><path stroke="#fff" stroke-width="2.4" d="M28 17v18M36 17v18"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-dasharray="5 4" d="M16 44h32"/>',
    'batch-bars':   '<rect x="16" y="18" width="32" height="7" rx="2" fill="#fff"/><rect x="16" y="29" width="26" height="7" rx="2" fill="#fff" opacity=".85"/><rect x="16" y="40" width="32" height="7" rx="2" fill="#fff"/>',
    'sail':         '<path fill="#fff" d="M31 15l15 29H24z"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M18 47h28"/>',
    'sprout':       '<path stroke="#fff" stroke-width="3.2" stroke-linecap="round" d="M32 48V24"/><path fill="#fff" d="M32 30c-10 0-14-7-14-12 7 0 14 4 14 12zM32 34c9 0 14-6 14-11-7 0-14 4-14 11z"/>',
    'chevron-run':  '<path fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" d="M19 20l11 12-11 12M34 20l11 12-11 12"/>',
    'braces-fn':    '<path fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" d="M23 18c-4 0-5 2-5 6v4c0 2-2 4-4 4 2 0 4 2 4 4v4c0 4 1 6 5 6M41 18c4 0 5 2 5 6v4c0 2 2 4 4 4-2 0-4 2-4 4v4c0 4-1 6-5 6M29 26l7 6-7 6"/>',
    'bolt-brack':   '<path fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" d="M21 22l-8 10 8 10M43 22l8 10-8 10"/><path fill="#fff" d="M35 16l-10 17h7l-3 15 11-18h-7z"/>',
    'orbit-cosmos': '<circle cx="32" cy="32" r="7" fill="#fff"/><ellipse cx="32" cy="32" rx="18" ry="7" fill="none" stroke="#fff" stroke-width="2.6" transform="rotate(-32 32 32)"/><ellipse cx="32" cy="32" rx="18" ry="7" fill="none" stroke="#fff" stroke-width="2.6" transform="rotate(32 32 32)"/>',
    'lens-bars':    '<circle cx="29" cy="29" r="13" fill="none" stroke="#fff" stroke-width="3.2"/><path stroke="#fff" stroke-width="4" stroke-linecap="round" d="M39 39l9 9"/><rect x="22" y="29" width="3.5" height="7" fill="#fff"/><rect x="27.5" y="24" width="3.5" height="12" fill="#fff"/><rect x="33" y="27" width="3.5" height="9" fill="#fff"/>',
    'hourglass':    '<path fill="none" stroke="#fff" stroke-width="3.2" stroke-linejoin="round" d="M20 17h24L35 32l9 15H20l9-15z"/><circle cx="32" cy="32" r="3" fill="#fff"/>',
    'pubsub-star':  '<circle cx="32" cy="32" r="6" fill="#fff"/><circle cx="32" cy="17" r="4" fill="#fff"/><circle cx="45" cy="40" r="4" fill="#fff"/><circle cx="19" cy="40" r="4" fill="#fff"/><path stroke="#fff" stroke-width="2.8" d="M32 21v6M42 38l-6-3M22 38l6-3"/>',
    'spanner-ring': '<circle cx="32" cy="32" r="14" fill="none" stroke="#fff" stroke-width="3"/><circle cx="32" cy="32" r="5" fill="#fff"/><path stroke="#fff" stroke-width="2.4" d="M32 18v28M18 32h28"/>',
    'trays':        '<rect x="16" y="19" width="32" height="10" rx="2.5" fill="none" stroke="#fff" stroke-width="2.8"/><circle cx="41" cy="24" r="2.5" fill="#fff"/><rect x="16" y="35" width="32" height="10" rx="2.5" fill="none" stroke="#fff" stroke-width="2.8"/><circle cx="41" cy="40" r="2.5" fill="#fff"/>',
    'portal-door':  '<rect x="20" y="16" width="24" height="32" rx="2" fill="none" stroke="#fff" stroke-width="3"/><path fill="#fff" d="M20 16l15 5v22l-15 5z"/>',
    'prism-dia':    '<path fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round" d="M32 14l16 19-16 17-16-17z"/><path stroke="#fff" stroke-width="2.4" d="M32 14v36M16 33l16-3 16 3"/>',
    'key-ring':     '<circle cx="32" cy="32" r="15" fill="none" stroke="#fff" stroke-width="2.8"/><circle cx="26" cy="32" r="5" fill="none" stroke="#fff" stroke-width="2.8"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M31 32h11M38 32v5M42 32v4"/>',
    'grid-blob':    '<rect x="17" y="18" width="30" height="28" rx="3" fill="none" stroke="#fff" stroke-width="2.8"/><rect x="19" y="20" width="26" height="8" fill="#fff"/><path stroke="#fff" stroke-width="2.2" d="M17 37h30"/>',
    'bus-rail':     '<path stroke="#fff" stroke-width="3.5" stroke-linecap="round" d="M14 21h36M14 43h36"/><rect x="19" y="26" width="7" height="12" rx="1.5" fill="#fff"/><rect x="29" y="26" width="7" height="12" rx="1.5" fill="#fff"/><rect x="39" y="26" width="7" height="12" rx="1.5" fill="#fff"/>',
    'signal-waves': '<circle cx="32" cy="32" r="5" fill="#fff"/><path fill="none" stroke="#fff" stroke-width="2.8" stroke-linecap="round" d="M23 23a13 13 0 0 0 0 18M41 23a13 13 0 0 1 0 18M17 18a20 20 0 0 0 0 28M47 18a20 20 0 0 1 0 28"/>',
    'megaphone':    '<path fill="#fff" d="M17 28l18-10v28L17 36z"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M41 24l7-4M42 32h7M41 40l7 4"/>',
    'bridge':       '<path fill="#fff" d="M32 21l10 11-10 11-10-11z"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M14 32h9M41 32l8-9M41 32h9M41 32l8 9"/>',
    'workflow':     '<rect x="26" y="15" width="12" height="9" rx="2" fill="#fff"/><rect x="15" y="38" width="12" height="9" rx="2" fill="none" stroke="#fff" stroke-width="2.8"/><rect x="37" y="38" width="12" height="9" rx="2" fill="none" stroke="#fff" stroke-width="2.8"/><path stroke="#fff" stroke-width="2.6" d="M32 24v6M21 38v-8h22v8"/>',
    'gate':         '<rect x="16" y="16" width="7" height="32" rx="1.5" fill="#fff"/><rect x="41" y="16" width="7" height="32" rx="1.5" fill="#fff"/><path fill="none" stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" d="M29 27l-4 5 4 5M35 27l4 5-4 5"/>',
    'lb-fan':       '<circle cx="19" cy="32" r="5" fill="#fff"/><circle cx="45" cy="19" r="4" fill="#fff"/><circle cx="45" cy="32" r="4" fill="#fff"/><circle cx="45" cy="45" r="4" fill="#fff"/><path stroke="#fff" stroke-width="2.6" d="M24 32l17-13M24 32h17M24 32l17 13"/>',
    'globe-cdn':    '<circle cx="32" cy="32" r="13" fill="none" stroke="#fff" stroke-width="2.8"/><ellipse cx="32" cy="32" rx="6" ry="13" fill="none" stroke="#fff" stroke-width="2.2"/><path stroke="#fff" stroke-width="2.2" d="M19 32h26"/><circle cx="17" cy="18" r="3.5" fill="#fff"/><circle cx="47" cy="18" r="3.5" fill="#fff"/><circle cx="47" cy="46" r="3.5" fill="#fff"/>',
    'route53':      '<circle cx="32" cy="32" r="14" fill="none" stroke="#fff" stroke-width="2.8"/><path stroke="#fff" stroke-width="2.2" d="M32 18v28M18 32h28M21 24h22M21 40h22"/>',
    'hub-4':        '<circle cx="32" cy="32" r="6" fill="#fff"/><path stroke="#fff" stroke-width="3.2" stroke-linecap="round" d="M32 15v11M32 38v11M15 32h11M38 32h11"/>',
    'chain-link':   '<rect x="15" y="25" width="20" height="14" rx="7" fill="none" stroke="#fff" stroke-width="3.2"/><rect x="29" y="25" width="20" height="14" rx="7" fill="none" stroke="#fff" stroke-width="3.2"/>',
    'tunnel-link':  '<rect x="15" y="22" width="34" height="20" rx="5" fill="none" stroke="#fff" stroke-width="3"/><rect x="27" y="30" width="10" height="8" rx="1.5" fill="#fff"/><path fill="none" stroke="#fff" stroke-width="2.4" d="M29 30v-3a3 3 0 0 1 6 0v3"/>',
    'shield-waf':   '<path fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round" d="M32 14l15 6v12c0 9-6 14-15 18-9-4-15-9-15-18V20z"/><path stroke="#fff" stroke-width="2.2" d="M20 29h24M21 37h22M32 21v8M26 29v8M38 29v8"/>',
    'shield-eye':   '<path fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round" d="M32 14l15 6v12c0 9-6 14-15 18-9-4-15-9-15-18V20z"/><path fill="none" stroke="#fff" stroke-width="2.4" d="M22 32c3-5 17-5 20 0-3 5-17 5-20 0z"/><circle cx="32" cy="32" r="3" fill="#fff"/>',
    'shield-check': '<path fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round" d="M32 14l15 6v12c0 9-6 14-15 18-9-4-15-9-15-18V20z"/><path fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" d="M24 32l5 5 11-11"/>',
    'id-badge':     '<circle cx="32" cy="24" r="6" fill="#fff"/><path fill="#fff" d="M20 45c0-7 5-11 12-11s12 4 12 11z"/>',
    'key-lock':     '<rect x="21" y="29" width="22" height="17" rx="3" fill="#fff"/><path fill="none" stroke="#fff" stroke-width="3.2" d="M25 29v-5a7 7 0 0 1 14 0v5"/>',
    'vault-lock':   '<rect x="20" y="28" width="24" height="18" rx="3" fill="none" stroke="#fff" stroke-width="3"/><path fill="none" stroke="#fff" stroke-width="3" d="M25 28v-4a7 7 0 0 1 14 0v4"/><circle cx="32" cy="37" r="3" fill="#fff"/>',
    'ram-bolt':     '<rect x="16" y="20" width="32" height="24" rx="3" fill="none" stroke="#fff" stroke-width="2.8"/><path fill="#fff" d="M34 22l-8 11h6l-2 9 9-12h-6z"/>',
    'waves-stream': '<path fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" d="M16 23c6-5 10 5 16 0s10 5 16 0M16 32c6-5 10 5 16 0s10 5 16 0M16 41c6-5 10 5 16 0s10 5 16 0"/>',
    'lens-sql':     '<circle cx="28" cy="28" r="11" fill="none" stroke="#fff" stroke-width="3"/><path stroke="#fff" stroke-width="3.8" stroke-linecap="round" d="M37 37l10 10"/><path stroke="#fff" stroke-width="2.4" stroke-linecap="round" d="M23 26h10M23 31h7"/>',
    'funnel-etl':   '<path fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round" d="M16 18h32L36 33v14h-8V33z"/>',
    'stream-nodes': '<circle cx="20" cy="32" r="5" fill="#fff"/><circle cx="32" cy="21" r="5" fill="#fff"/><circle cx="44" cy="32" r="5" fill="#fff"/><circle cx="32" cy="43" r="5" fill="#fff"/><path stroke="#fff" stroke-width="2.6" d="M20 32l12-11 12 11-12 11z"/>',
    'sparkle-ai':   '<path fill="#fff" d="M32 14l4.5 13.5L50 32l-13.5 4.5L32 50l-4.5-13.5L14 32l13.5-4.5z"/>',
    'neural-mesh':  '<circle cx="22" cy="22" r="4.5" fill="#fff"/><circle cx="42" cy="22" r="4.5" fill="#fff"/><circle cx="32" cy="43" r="4.5" fill="#fff"/><path stroke="#fff" stroke-width="2.6" d="M22 22h20L32 43z"/>',
    'neural-dia':   '<path fill="none" stroke="#fff" stroke-width="2.8" d="M32 14l17 18-17 18-17-18z"/><circle cx="25" cy="29" r="3.5" fill="#fff"/><circle cx="39" cy="29" r="3.5" fill="#fff"/><circle cx="32" cy="39" r="3.5" fill="#fff"/>',
    'lens-wave':    '<rect x="16" y="19" width="32" height="26" rx="3" fill="none" stroke="#fff" stroke-width="2.8"/><path fill="none" stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" d="M20 35l6-9 5 7 5-8 8 6"/>',
    'trace-bars':   '<rect x="16" y="19" width="24" height="6" rx="2" fill="#fff"/><rect x="23" y="29" width="18" height="6" rx="2" fill="#fff" opacity=".88"/><rect x="30" y="39" width="18" height="6" rx="2" fill="#fff"/>',
    'audit-scroll': '<rect x="19" y="16" width="26" height="32" rx="3" fill="none" stroke="#fff" stroke-width="2.8"/><path stroke="#fff" stroke-width="2.6" stroke-linecap="round" d="M25 25h14M25 32h14M25 39h10"/>',
    'cube-reg':     '<path fill="none" stroke="#fff" stroke-width="2.8" stroke-linejoin="round" d="M32 15l15 8.5v17L32 49l-15-8.5v-17zM17 23.5L32 32l15-8.5M32 32v17"/>',
    'pipeline':     '<path fill="#fff" d="M15 22h9l6 10-6 10h-9l6-10zM29 22h9l6 10-6 10h-9l6-10zM43 22h6l5 10-5 10h-6l5-10z"/>',
    'vol-disc':     '<circle cx="32" cy="32" r="15" fill="none" stroke="#fff" stroke-width="3"/><circle cx="32" cy="32" r="5" fill="#fff"/>',
    'folder-tree':  '<path fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round" d="M16 21h11l4 4h17v21H16z"/>',
    'snowflake':    '<path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M32 16v32M18 24l28 16M46 24L18 40"/><circle cx="32" cy="32" r="4" fill="#fff"/>',
    'db-stack':     '<ellipse cx="32" cy="21" rx="14" ry="5.5" fill="#fff"/><path fill="none" stroke="#fff" stroke-width="2.8" d="M18 21v22c0 3 6.3 5.5 14 5.5s14-2.5 14-5.5V21M18 32c0 3 6.3 5.5 14 5.5s14-2.5 14-5.5"/>',
    'db-arrows':    '<ellipse cx="32" cy="21" rx="13" ry="5" fill="none" stroke="#fff" stroke-width="2.8"/><path fill="none" stroke="#fff" stroke-width="2.8" d="M19 21v21c0 2.8 5.8 5 13 5s13-2.2 13-5V21"/><path stroke="#fff" stroke-width="2.5" stroke-linecap="round" d="M25 32h14M32 26v12"/>',
    'db-bolt':      '<ellipse cx="32" cy="20" rx="13" ry="5" fill="none" stroke="#fff" stroke-width="2.6"/><path fill="none" stroke="#fff" stroke-width="2.6" d="M19 20v23c0 2.8 5.8 5 13 5s13-2.2 13-5V20"/><path fill="#fff" d="M34 26l-7 9h5l-2 8 8-10h-5z"/>',
    'db-doc':       '<path fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" d="M25 20l-6 12 6 12M39 20l6 12-6 12"/>',
    'db-graph':     '<circle cx="22" cy="24" r="4.5" fill="#fff"/><circle cx="42" cy="24" r="4.5" fill="#fff"/><circle cx="32" cy="42" r="4.5" fill="#fff"/><path stroke="#fff" stroke-width="2.6" d="M22 24h20L32 42z"/>',
    'db-ts':        '<path fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" d="M16 38l8-12 7 9 7-13 10 9"/>',
    'doc-stack':    '<rect x="21" y="16" width="24" height="30" rx="2.5" fill="none" stroke="#fff" stroke-width="2.6"/><path stroke="#fff" stroke-width="2.4" stroke-linecap="round" d="M17 22v26h22M26 25h14M26 32h14M26 39h10"/>',
    'lens-rings':   '<circle cx="32" cy="32" r="15" fill="none" stroke="#fff" stroke-width="2.6"/><circle cx="32" cy="32" r="9" fill="none" stroke="#fff" stroke-width="2.4"/><circle cx="32" cy="32" r="3.5" fill="#fff"/>',
    'col-grid':     '<rect x="17" y="18" width="30" height="28" rx="3" fill="none" stroke="#fff" stroke-width="2.8"/><path stroke="#fff" stroke-width="2.2" d="M27 18v28M37 18v28M17 28h30M17 37h30"/>',
    'clock':        '<circle cx="32" cy="32" r="14" fill="none" stroke="#fff" stroke-width="3"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M32 22v10l7 4"/>',
    'checklist':    '<rect x="17" y="19" width="6" height="6" rx="1" fill="#fff"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M28 22h18"/><rect x="17" y="29" width="6" height="6" rx="1" fill="#fff"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M28 32h18"/><rect x="17" y="39" width="6" height="6" rx="1" fill="#fff"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M28 42h14"/>',
    'gauge-dial':   '<circle cx="32" cy="32" r="14" fill="none" stroke="#fff" stroke-width="3"/><path stroke="#fff" stroke-width="3.2" stroke-linecap="round" d="M32 32l9-8"/><circle cx="32" cy="32" r="3.5" fill="#fff"/>',
    'vm-cube':      '<rect x="16" y="18" width="32" height="22" rx="3" fill="none" stroke="#fff" stroke-width="2.8"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M25 46h14"/><rect x="27" y="24" width="10" height="10" rx="1.5" fill="#fff"/>',
    'app-globe':    '<circle cx="32" cy="32" r="14" fill="none" stroke="#fff" stroke-width="2.8"/><ellipse cx="32" cy="32" rx="6.5" ry="14" fill="none" stroke="#fff" stroke-width="2.2"/><path stroke="#fff" stroke-width="2.2" d="M18 32h28"/>',
    'gear-wing':    '<circle cx="32" cy="32" r="9" fill="none" stroke="#fff" stroke-width="3.2"/><path stroke="#fff" stroke-width="3.2" stroke-linecap="round" d="M32 16v4M32 44v4M16 32h4M44 32h4M21 21l3 3M40 40l3 3M43 21l-3 3M24 40l-3 3"/>',
    'nat-split':    '<path fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" d="M16 32h14l14-11M30 32l14 11"/>',
    'arc-wave':     '<path fill="none" stroke="#fff" stroke-width="3.4" stroke-linecap="round" d="M17 40c5-18 25-18 30 0"/><circle cx="32" cy="26" r="4" fill="#fff"/>',
    'spark-bars':   '<path fill="#fff" d="M32 15l3 9 9 3-9 3-3 9-3-9-9-3 9-3z"/><path stroke="#fff" stroke-width="3" stroke-linecap="round" d="M18 45h28"/>',
    'graphql-hex':  '<path fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round" d="M32 16l15 26H17z"/><circle cx="32" cy="16" r="3" fill="#fff"/><circle cx="47" cy="42" r="3" fill="#fff"/><circle cx="17" cy="42" r="3" fill="#fff"/>',
    'amplify-a':    '<path fill="none" stroke="#fff" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" d="M18 45l14-27 14 27M24 36h16"/>',
    'queue-rail':   '<path stroke="#fff" stroke-width="3.2" stroke-linecap="round" d="M15 20h34M15 44h34"/><rect x="19" y="25" width="7" height="14" rx="1.5" fill="#fff"/><rect x="29" y="25" width="7" height="14" rx="1.5" fill="#fff"/><rect x="39" y="25" width="7" height="14" rx="1.5" fill="#fff"/>',
}

CLOUD_LOGO_ALIASES = {
    'aws-ec2': 'ec2', 'aws-lambda': 'lambda', 'aws-s3': 's3', 'aws-rds': 'rds',
    'aws-aurora': 'aurora', 'aws-dynamodb': 'dynamodb', 'aws-redshift': 'redshift',
    'aws-elasticache': 'elasticache', 'aws-sqs': 'sqs', 'aws-sns': 'sns',
    'aws-eventbridge': 'eventbridge', 'aws-kinesis': 'kinesis', 'aws-ecs': 'ecs',
    'aws-eks': 'eks', 'aws-alb': 'alb', 'aws-apigateway': 'apigateway',
    'aws-cloudfront': 'cloudfront', 'aws-route53': 'route53', 'aws-waf': 'waf',
    'aws-iam': 'iam', 'aws-kms': 'kms', 'aws-cognito': 'cognito',
    'aws-secretsmanager': 'secretsmanager', 'aws-cloudwatch': 'cloudwatch',
    'aws-opensearch': 'opensearch',
    'gcp-cloudrun': 'cloudrun', 'gcp-cloudfunctions': 'cloudfunctions',
    'gcp-gcs': 'gcs', 'gcp-firestore': 'firestore', 'gcp-bigquery': 'bigquery',
    'gcp-pubsub': 'pubsub', 'gcp-looker': 'looker',
    # Short service aliases
    'fargate': 'aws-fargate', 'stepfunctions': 'aws-stepfunctions', 'bedrock': 'aws-bedrock',
    'sagemaker': 'aws-sagemaker', 'athena': 'aws-athena', 'glue': 'aws-glue',
    'xray': 'aws-xray', 'cloudtrail': 'aws-cloudtrail', 'guardduty': 'aws-guardduty',
    'transitgateway': 'aws-transitgateway', 'ecr': 'aws-ecr',
    'igw': 'aws-internet-gateway', 'vpc-endpoint': 'aws-vpc-endpoint', 'ssm': 'aws-ssm',
    'acm': 'aws-acm', 'organizations': 'aws-organizations', 'identity-center': 'aws-identity-center',
    'ses': 'aws-ses', 'firehose': 'aws-firehose', 'dms': 'aws-dms', 'emr': 'aws-emr',
    'codebuild': 'aws-codebuild', 'codedeploy': 'aws-codedeploy', 'codecommit': 'aws-codecommit',
    'cloudformation': 'aws-cloudformation', 'quicksight': 'aws-quicksight', 'memorydb': 'aws-memorydb',
    'cw-logs': 'aws-cloudwatch-logs', 'cw-alarm': 'aws-cloudwatch-alarm',
    'gce': 'gcp-gce', 'gke': 'gcp-gke', 'spanner': 'gcp-spanner', 'bigtable': 'gcp-bigtable',
    'alloydb': 'gcp-alloydb', 'memorystore': 'gcp-memorystore', 'dataflow': 'gcp-dataflow',
    'dataproc': 'gcp-dataproc', 'composer': 'gcp-composer', 'vertexai': 'gcp-vertexai',
    'cloudarmor': 'gcp-cloudarmor', 'apigee': 'gcp-apigee', 'eventarc': 'gcp-eventarc',
    'aks': 'azure-aks', 'cosmosdb': 'azure-cosmosdb', 'servicebus': 'azure-servicebus',
    'eventhubs': 'azure-eventhubs', 'eventgrid': 'azure-eventgrid', 'frontdoor': 'azure-frontdoor',
    'keyvault': 'azure-keyvault', 'entraid': 'azure-entraid', 'synapse': 'azure-synapse',
    'appservice': 'azure-appservice', 'appinsights': 'azure-appinsights', 'aifoundry': 'azure-aifoundry',
    'acr': 'azure-acr', 'azure-blob-storage': 'azure-blob',
}


def _make_cloud_svg_badge(provider, category, glyph):
    inner = _CLOUD_GLYPH_SVG.get(glyph, _CLOUD_GLYPH_SVG['cpu'])
    if provider == 'aws':
        c1, c2 = _AWS_CAT_BG.get(category, ('#ED7100', '#C8511B'))
        bg = (f'<rect x="2" y="2" width="60" height="60" rx="10" fill="{c1}"/>'
              f'<path d="M2 44h60v8a10 10 0 0 1-10 10H12A10 10 0 0 1 2 52z" fill="{c2}" opacity=".35"/>')
    elif provider == 'gcp':
        c1, c2 = _GCP_BG
        bg = (f'<polygon points="18,4 46,4 61,32 46,60 18,60 3,32" fill="{c1}"/>'
              f'<polygon points="32,4 46,4 61,32 46,60 32,60" fill="{c2}" opacity=".32"/>')
    else:  # azure
        c1, c2 = _AZURE_CAT_BG.get(category, ('#0078D4', '#005A9E'))
        bg = (f'<polygon points="11,3 48,3 61,16 61,53 53,61 16,61 3,48 3,11" fill="{c1}"/>'
              f'<polygon points="48,3 61,16 48,16" fill="#50E6FF" opacity=".7"/>'
              f'<polygon points="3,48 16,61 16,48" fill="{c2}" opacity=".5"/>')
    return bg + inner


def sync_cloud_logos(dst):
    """Merge curated offline AWS/GCP/Azure 64x64 SVG badges into `assets/tech-logos.json` (zero npm deps)."""
    import ve_components  # noqa: F401 — ensure canonical import order before ve_cloud
    import ve_cloud as VCL

    dst = pathlib.Path(dst)
    payload = json.loads(dst.read_text(encoding='utf-8'))
    icons = payload.setdefault('icons', {})
    aliases = payload.setdefault('aliases', {})
    added = 0
    for key, (prov, cat, glyph, _label, icon_key, _sil) in VCL.CLOUD_SERVICES.items():
        if icon_key not in icons and aliases.get(icon_key) not in icons:
            icons[icon_key] = {
                'w': 64,
                'h': 64,
                'body': _make_cloud_svg_badge(prov, cat, glyph),
                'src': f'cloud-badge-{prov}',
            }
            added += 1
    for ak, target in CLOUD_LOGO_ALIASES.items():
        if target in icons and ak not in icons:
            aliases[ak] = target
    dst.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f'+{added} cloud badges -> total {len(icons)} logos, {len(aliases)} aliases ({dst.stat().st_size // 1024}KB)')
    return payload


if __name__ == '__main__':
    dst_default = pathlib.Path(__file__).resolve().parents[1] / 'assets' / 'tech-logos.json'
    if len(sys.argv) >= 2 and sys.argv[1] == '--sync-cloud':
        sync_cloud_logos(dst_default)
    else:
        build(pathlib.Path(sys.argv[1]), dst_default)
        sync_cloud_logos(dst_default)
