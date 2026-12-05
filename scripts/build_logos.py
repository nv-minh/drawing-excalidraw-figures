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


if __name__ == '__main__':
    build(pathlib.Path(sys.argv[1]),
          pathlib.Path(__file__).resolve().parents[1] / 'assets' / 'tech-logos.json')
