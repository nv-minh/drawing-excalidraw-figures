"""Cloud Provider Visual Idioms & 170 Specialized AWS / GCP / Azure Silhouettes (Phase P9B+).

Pure Python 3.11+ stdlib only (zero external dependencies).
Every emitted stroke/shape uses canonical theme tokens (via `ve_core.mau`/`nen`),
so `T.audit(svg)` always returns `[]` across all 13 palettes and Light/Dark modes.

Three unmistakable provider visual idioms (distinguishable even without text or logos):
  - **AWS** (`provider="aws"`): Iconic service silhouettes (bucket + bail handle for S3,
    12-pin CPU chip for EC2, chamfered octagon + lambda for Lambda, typed cylinders for
    RDS/Aurora/DynamoDB, shield for WAF/GuardDuty) and AWS rounded-square icon tiles
    with subtle corner accents.
  - **GCP** (`provider="gcp"`): Signature flat-top **Google Cloud Hexagon** emblem with
    inner facet accent and bespoke hand-drawn service glyphs (BigQuery lens+bars,
    Cloud Run double launch chevron, Pub/Sub 3-node star, Dataflow hourglass DAG,
    Spanner distributed clock, Vertex AI neural diamond, GKE 7-spoke wheel).
  - **Azure** (`provider="azure"`): Signature **Fluent Chamfered Frame** (asymmetric
    top-right / bottom-left diagonal bevels) with bespoke hand-drawn service glyphs
    (Cosmos DB orbital planet rings, Functions `< bolt >`, Front Door portal over globe,
    Entra ID 3-face diamond, Key Vault key-in-ring, Service Bus rails, AKS 3-cube stack).
"""
from __future__ import annotations

import math
import re

_VC_MOD = None


def _vc():
    """Lazily resolve `ve_components` so importing `ve_cloud` standalone never triggers a circular import."""
    global _VC_MOD
    if _VC_MOD is None:
        import ve_components as _vc_mod
        _VC_MOD = _vc_mod
    return _VC_MOD

PROVIDERS: tuple[str, ...] = ('aws', 'gcp', 'azure')
VALID_VARIANTS: tuple[str, ...] = ('silhouette', 'tile', 'card', 'badge', 'iso')

# Category -> default semantic WCAG token (used when colorMode='cloud' or preset lookup)
CATEGORY_DEFAULT_COLOR: dict[str, str] = {
    'compute': 'orange',
    'networking': 'l6',
    'database': 'indigo',
    'storage': 'emerald',
    'cache': 'err',
    'messaging': 'magenta',
    'security': 'err',
    'analytics': 'l3',
    'ai': 'cyan',
    'observability': 'l3',
    'devops': 'gold',
}

# Provider -> signature token (used when colorMode='provider')
PROVIDER_DEFAULT_COLOR: dict[str, str] = {
    'aws': 'orange',
    'gcp': 'l4',
    'azure': 'cyan',
}

# ───────────────────────── 170 Cloud Service Definitions ─────────────────────────
# Each entry: key -> (provider, category, glyph, label, icon_key, silhouette_kind)
# silhouette_kind: 'auto' (provider frame) | 'bucket' | 'chip' | 'octagon' | 'cylinder'
#                  | 'shield' | 'queue' | 'pipe' | 'cloud'
CLOUD_SERVICES: dict[str, tuple[str, str, str, str, str, str]] = {
    # ── AWS (94 services) ───────────────────────────────────────────────────────
    # Compute & Containers (10)
    'aws-ec2':             ('aws', 'compute',       'cpu',          'Amazon EC2',       'ec2',                'chip'),
    'aws-lambda':          ('aws', 'compute',       'lambda',       'AWS Lambda',       'lambda',             'octagon'),
    'aws-ecs':             ('aws', 'compute',       'containers',   'Amazon ECS',       'ecs',                'auto'),
    'aws-eks':             ('aws', 'compute',       'k8s-wheel',    'Amazon EKS',       'eks',                'auto'),
    'aws-fargate':         ('aws', 'compute',       'fargate',      'AWS Fargate',      'aws-fargate',        'auto'),
    'aws-auto-scaling-group': ('aws', 'compute',    'containers',   'Auto Scaling',     'aws-auto-scaling-group', 'auto'),
    'aws-batch':           ('aws', 'compute',       'batch-bars',   'AWS Batch',        'aws-batch',          'auto'),
    'aws-lightsail':       ('aws', 'compute',       'sail',         'Lightsail',        'aws-lightsail',      'auto'),
    'aws-beanstalk':       ('aws', 'compute',       'sprout',       'Beanstalk',        'aws-beanstalk',      'auto'),
    'aws-app-runner':      ('aws', 'compute',       'chevron-run',  'App Runner',       'aws-app-runner',     'auto'),
    # Storage & Backup (7)
    'aws-s3':              ('aws', 'storage',       's3-bucket',    'Amazon S3',        's3',                 'bucket'),
    'aws-ebs':             ('aws', 'storage',       'vol-disc',     'Amazon EBS',       'aws-ebs',            'auto'),
    'aws-efs':             ('aws', 'storage',       'folder-tree',  'Amazon EFS',       'aws-efs',            'auto'),
    'aws-glacier':         ('aws', 'storage',       'snowflake',    'S3 Glacier',       'aws-glacier',        'auto'),
    'aws-fsx':             ('aws', 'storage',       'trays',        'Amazon FSx',       'aws-fsx',            'auto'),
    'aws-backup':          ('aws', 'storage',       'vault-lock',   'AWS Backup',       'aws-backup',         'auto'),
    'aws-transfer-family': ('aws', 'storage',       'tunnel-link',  'Transfer Family',  'aws-transfer-family','auto'),
    # Databases & Cache (11)
    'aws-rds':             ('aws', 'database',      'db-arrows',    'Amazon RDS',       'rds',                'cylinder'),
    'aws-aurora':          ('aws', 'database',      'db-halo',      'Amazon Aurora',    'aurora',             'cylinder'),
    'aws-dynamodb':        ('aws', 'database',      'db-bolt',      'DynamoDB',         'dynamodb',           'cylinder'),
    'aws-redshift':        ('aws', 'database',      'db-col',       'Redshift',         'redshift',           'cylinder'),
    'aws-elasticache':     ('aws', 'cache',         'ram-bolt',     'ElastiCache',      'elasticache',        'auto'),
    'aws-memorydb':        ('aws', 'cache',         'ram-bolt',     'MemoryDB',         'aws-memorydb',       'auto'),
    'aws-documentdb':      ('aws', 'database',      'db-doc',       'DocumentDB',       'aws-documentdb',     'cylinder'),
    'aws-neptune':         ('aws', 'database',      'db-graph',     'Amazon Neptune',   'aws-neptune',        'cylinder'),
    'aws-timestream':      ('aws', 'database',      'db-ts',        'Timestream',       'aws-timestream',     'cylinder'),
    'aws-opensearch':      ('aws', 'database',      'db-search',    'OpenSearch',       'opensearch',         'cylinder'),
    'aws-dms':             ('aws', 'database',      'db-arrows',    'AWS DMS',          'aws-dms',            'cylinder'),
    # Integration & Messaging (8)
    'aws-sqs':             ('aws', 'messaging',     'queue-rail',   'Amazon SQS',       'sqs',                'queue'),
    'aws-sns':             ('aws', 'messaging',     'megaphone',    'Amazon SNS',       'sns',                'auto'),
    'aws-eventbridge':     ('aws', 'messaging',     'bridge',       'EventBridge',      'eventbridge',        'auto'),
    'aws-stepfunctions':   ('aws', 'messaging',     'workflow',     'Step Functions',   'aws-stepfunctions',  'auto'),
    'aws-appsync':         ('aws', 'messaging',     'graphql-hex',  'AWS AppSync',      'aws-appsync',        'auto'),
    'aws-mq':              ('aws', 'messaging',     'queue-rail',   'Amazon MQ',        'aws-mq',             'queue'),
    'aws-ses':             ('aws', 'messaging',     'megaphone',    'Amazon SES',       'aws-ses',            'auto'),
    'aws-iot-core':        ('aws', 'messaging',     'pubsub-star',  'AWS IoT Core',     'aws-iot-core',       'auto'),
    # Networking & Edge (15)
    'aws-apigateway':      ('aws', 'networking',    'gate',         'API Gateway',      'apigateway',         'auto'),
    'aws-alb':             ('aws', 'networking',    'lb-fan',       'AWS ALB',          'alb',                'auto'),
    'aws-nlb':             ('aws', 'networking',    'lb-fan',       'AWS NLB',          'aws-nlb',            'auto'),
    'aws-elb':             ('aws', 'networking',    'lb-fan',       'Elastic LB',       'aws-elb',            'auto'),
    'aws-cloudfront':      ('aws', 'networking',    'globe-cdn',    'CloudFront',       'cloudfront',         'auto'),
    'aws-route53':         ('aws', 'networking',    'route53',      'Route 53',         'route53',            'auto'),
    'aws-global-accelerator': ('aws', 'networking', 'globe-cdn',    'Global Accel.',    'aws-global-accelerator', 'auto'),
    'aws-vpc':             ('aws', 'networking',    'hub-4',        'Amazon VPC',       'aws-vpc',            'auto'),
    'aws-internet-gateway':('aws', 'networking',    'portal-door',  'Internet GW',      'aws-internet-gateway', 'auto'),
    'aws-nat-gateway':     ('aws', 'networking',    'nat-split',    'NAT Gateway',      'aws-nat-gateway',    'auto'),
    'aws-vpc-endpoint':    ('aws', 'networking',    'chain-link',   'VPC Endpoint',     'aws-vpc-endpoint',   'auto'),
    'aws-vpc-lattice':     ('aws', 'networking',    'col-grid',     'VPC Lattice',      'aws-vpc-lattice',    'auto'),
    'aws-transitgateway':  ('aws', 'networking',    'hub-4',        'Transit GW',       'aws-transitgateway', 'auto'),
    'aws-privatelink':     ('aws', 'networking',    'chain-link',   'PrivateLink',      'aws-privatelink',    'auto'),
    'aws-directconnect':   ('aws', 'networking',    'tunnel-link',  'Direct Connect',   'aws-directconnect',  'auto'),
    # Security, Identity & Governance (17)
    'aws-waf':             ('aws', 'security',      'shield-waf',   'AWS WAF',          'waf',                'shield'),
    'aws-network-firewall':('aws', 'security',      'shield-waf',   'Network FW',       'aws-network-firewall', 'shield'),
    'aws-origin-access-control': ('aws', 'security','key-lock',     'CloudFront OAC',   'aws-origin-access-control', 'auto'),
    'aws-iam':             ('aws', 'security',      'id-badge',     'AWS IAM',          'iam',                'auto'),
    'aws-organizations':   ('aws', 'security',      'prism-dia',    'Organizations',    'aws-organizations',  'auto'),
    'aws-identity-center': ('aws', 'security',      'id-badge',     'Identity Center',  'aws-identity-center','auto'),
    'aws-kms':             ('aws', 'security',      'key-lock',     'AWS KMS',          'kms',                'auto'),
    'aws-acm':             ('aws', 'security',      'shield-check', 'AWS ACM',          'aws-acm',            'shield'),
    'aws-cognito':         ('aws', 'security',      'user-sync',    'Cognito',          'cognito',            'auto'),
    'aws-secretsmanager':  ('aws', 'security',      'vault-lock',   'Secrets Mgr',      'secretsmanager',     'auto'),
    'aws-ssm-parameter':   ('aws', 'security',      'key-ring',     'SSM Parameter',    'aws-ssm-parameter',  'auto'),
    'aws-guardduty':       ('aws', 'security',      'shield-eye',   'GuardDuty',        'aws-guardduty',      'shield'),
    'aws-security-hub':    ('aws', 'security',      'shield-check', 'Security Hub',     'aws-security-hub',   'shield'),
    'aws-inspector':       ('aws', 'security',      'shield-eye',   'AWS Inspector',    'aws-inspector',      'shield'),
    'aws-macie':           ('aws', 'security',      'shield-eye',   'Amazon Macie',     'aws-macie',          'shield'),
    'aws-shield':          ('aws', 'security',      'shield-check', 'AWS Shield',       'aws-shield',         'shield'),
    # Analytics & AI/ML (11)
    'aws-kinesis':         ('aws', 'analytics',     'waves-stream', 'Kinesis',          'kinesis',            'pipe'),
    'aws-firehose':        ('aws', 'analytics',     'waves-stream', 'Data Firehose',    'aws-firehose',       'pipe'),
    'aws-athena':          ('aws', 'analytics',     'lens-sql',     'Amazon Athena',    'aws-athena',         'auto'),
    'aws-glue':            ('aws', 'analytics',     'funnel-etl',   'AWS Glue',         'aws-glue',           'auto'),
    'aws-msk':             ('aws', 'analytics',     'stream-nodes', 'Amazon MSK',       'aws-msk',            'pipe'),
    'aws-emr':             ('aws', 'analytics',     'spark-bars',   'Amazon EMR',       'aws-emr',            'auto'),
    'aws-lake-formation':  ('aws', 'analytics',     'lens-bars',    'Lake Formation',   'aws-lake-formation', 'auto'),
    'aws-quicksight':      ('aws', 'analytics',     'lens-rings',   'QuickSight',       'aws-quicksight',     'auto'),
    'aws-bedrock':         ('aws', 'ai',            'sparkle-ai',   'Amazon Bedrock',   'aws-bedrock',        'auto'),
    'aws-bedrock-guardrail': ('aws', 'ai',          'shield-check', 'Bedrock Guardrail','aws-bedrock-guardrail', 'shield'),
    'aws-sagemaker':       ('aws', 'ai',            'neural-mesh',  'SageMaker',        'aws-sagemaker',      'auto'),
    # Observability, Operations & DevOps (15)
    'aws-cloudwatch':      ('aws', 'observability', 'lens-wave',    'CloudWatch',       'cloudwatch',         'auto'),
    'aws-cloudwatch-logs': ('aws', 'observability', 'audit-scroll', 'CW Logs',          'aws-cloudwatch-logs','auto'),
    'aws-cloudwatch-alarm':('aws', 'observability', 'gauge-dial',   'CW Alarm',         'aws-cloudwatch-alarm','auto'),
    'aws-managed-grafana': ('aws', 'observability', 'gauge-dial',   'Managed Grafana',  'aws-managed-grafana','auto'),
    'aws-xray':            ('aws', 'observability', 'trace-bars',   'AWS X-Ray',        'aws-xray',           'auto'),
    'aws-cloudtrail':      ('aws', 'observability', 'audit-scroll', 'CloudTrail',       'aws-cloudtrail',     'auto'),
    'aws-config':          ('aws', 'observability', 'checklist',    'AWS Config',       'aws-config',         'auto'),
    'aws-ssm':             ('aws', 'observability', 'gear-wing',    'Systems Mgr',      'aws-ssm',            'auto'),
    'aws-ecr':             ('aws', 'devops',        'cube-reg',     'Amazon ECR',       'aws-ecr',            'auto'),
    'aws-codepipeline':    ('aws', 'devops',        'pipeline',     'CodePipeline',     'aws-codepipeline',   'auto'),
    'aws-codebuild':       ('aws', 'devops',        'braces-fn',    'AWS CodeBuild',    'aws-codebuild',      'auto'),
    'aws-codedeploy':      ('aws', 'devops',        'chevron-run',  'AWS CodeDeploy',   'aws-codedeploy',     'auto'),
    'aws-codecommit':      ('aws', 'devops',        'cube-reg',     'AWS CodeCommit',   'aws-codecommit',     'auto'),
    'aws-cloudformation':  ('aws', 'devops',        'doc-stack',    'CloudFormation',   'aws-cloudformation', 'auto'),
    'aws-appconfig':       ('aws', 'devops',        'checklist',    'AWS AppConfig',    'aws-appconfig',      'auto'),
    'aws-amplify':         ('aws', 'devops',        'amplify-a',    'AWS Amplify',      'aws-amplify',        'auto'),

    # ── GCP (39 services) — All wear signature Flat-Top Google Cloud Hexagon ────
    # Compute (6)
    'gcp-gce':             ('gcp', 'compute',       'cpu',          'Compute Engine',   'gcp-gce',            'auto'),
    'gcp-gke':             ('gcp', 'compute',       'k8s-wheel',    'GKE Cluster',      'gcp-gke',            'auto'),
    'gcp-cloudrun':        ('gcp', 'compute',       'chevron-run',  'Cloud Run',        'cloudrun',           'auto'),
    'gcp-cloudfunctions':  ('gcp', 'compute',       'braces-fn',    'Cloud Functions',  'cloudfunctions',     'auto'),
    'gcp-appengine':       ('gcp', 'compute',       'gear-wing',    'App Engine',       'gcp-appengine',      'auto'),
    'gcp-batch':           ('gcp', 'compute',       'batch-bars',   'Cloud Batch',      'gcp-batch',          'auto'),
    # Storage & Databases (8)
    'gcp-gcs':             ('gcp', 'storage',       'trays',        'Cloud Storage',    'gcs',                'auto'),
    'gcp-cloudsql':        ('gcp', 'database',      'db-stack',     'Cloud SQL',        'gcp-cloudsql',       'auto'),
    'gcp-spanner':         ('gcp', 'database',      'spanner-ring', 'Cloud Spanner',    'gcp-spanner',        'auto'),
    'gcp-firestore':       ('gcp', 'database',      'doc-stack',    'Firestore',        'firestore',          'auto'),
    'gcp-bigtable':        ('gcp', 'database',      'col-grid',     'Bigtable',         'gcp-bigtable',       'auto'),
    'gcp-alloydb':         ('gcp', 'database',      'db-bolt',      'AlloyDB',          'gcp-alloydb',        'auto'),
    'gcp-memorystore':     ('gcp', 'cache',         'ram-bolt',     'Memorystore',      'gcp-memorystore',    'auto'),
    'gcp-filestore':       ('gcp', 'storage',       'folder-tree',  'Filestore',        'gcp-filestore',      'auto'),
    # Data Analytics & AI (6)
    'gcp-bigquery':        ('gcp', 'analytics',     'lens-bars',    'BigQuery',         'bigquery',           'auto'),
    'gcp-dataflow':        ('gcp', 'analytics',     'hourglass',    'Dataflow',         'gcp-dataflow',       'auto'),
    'gcp-dataproc':        ('gcp', 'analytics',     'spark-bars',   'Dataproc',         'gcp-dataproc',       'auto'),
    'gcp-composer':        ('gcp', 'analytics',     'workflow',     'Cloud Composer',   'gcp-composer',       'auto'),
    'gcp-looker':          ('gcp', 'analytics',     'lens-rings',   'Looker',           'looker',             'auto'),
    'gcp-vertexai':        ('gcp', 'ai',            'neural-dia',   'Vertex AI',        'gcp-vertexai',       'auto'),
    # Messaging & Workflows (5)
    'gcp-pubsub':          ('gcp', 'messaging',     'pubsub-star',  'Pub/Sub',          'pubsub',             'auto'),
    'gcp-cloudtasks':      ('gcp', 'messaging',     'checklist',    'Cloud Tasks',      'gcp-cloudtasks',     'auto'),
    'gcp-cloudscheduler':  ('gcp', 'messaging',     'clock',        'Cloud Scheduler',  'gcp-cloudscheduler', 'auto'),
    'gcp-eventarc':        ('gcp', 'messaging',     'arc-wave',     'Eventarc',         'gcp-eventarc',       'auto'),
    'gcp-workflows':       ('gcp', 'messaging',     'workflow',     'Workflows',        'gcp-workflows',      'auto'),
    # Networking (7)
    'gcp-cloudlb':         ('gcp', 'networking',    'lb-fan',       'Cloud LB',         'gcp-cloudlb',        'auto'),
    'gcp-cloudcdn':        ('gcp', 'networking',    'globe-cdn',    'Cloud CDN',        'gcp-cloudcdn',       'auto'),
    'gcp-cloudarmor':      ('gcp', 'security',      'shield-waf',   'Cloud Armor',      'gcp-cloudarmor',     'auto'),
    'gcp-apigee':          ('gcp', 'networking',    'gate',         'Apigee',           'gcp-apigee',         'auto'),
    'gcp-cloudnat':        ('gcp', 'networking',    'nat-split',    'Cloud NAT',        'gcp-cloudnat',       'auto'),
    'gcp-cloudvpn':        ('gcp', 'networking',    'tunnel-link',  'Cloud VPN',        'gcp-cloudvpn',       'auto'),
    'gcp-clouddns':        ('gcp', 'networking',    'route53',      'Cloud DNS',        'gcp-clouddns',       'auto'),
    # Security, DevOps & Observability (7)
    'gcp-iam':             ('gcp', 'security',      'id-badge',     'Cloud IAM',        'gcp-iam',            'auto'),
    'gcp-secretmanager':   ('gcp', 'security',      'vault-lock',   'Secret Manager',   'gcp-secretmanager',  'auto'),
    'gcp-kms':             ('gcp', 'security',      'key-lock',     'Cloud KMS',        'gcp-kms',            'auto'),
    'gcp-artifactregistry':('gcp', 'devops',        'cube-reg',     'Artifact Reg.',    'gcp-artifactregistry','auto'),
    'gcp-cloudbuild':      ('gcp', 'devops',        'pipeline',     'Cloud Build',      'gcp-cloudbuild',     'auto'),
    'gcp-monitoring':      ('gcp', 'observability', 'lens-wave',    'Monitoring',       'gcp-monitoring',     'auto'),
    'gcp-logging':         ('gcp', 'observability', 'audit-scroll', 'Cloud Logging',    'gcp-logging',        'auto'),

    # ── Azure (37 services) — All wear signature Fluent Chamfered Frame ────────
    # Compute & Containers (6)
    'azure-vm':            ('azure', 'compute',       'vm-cube',      'Azure VM',         'azure-vm',            'auto'),
    'azure-aks':           ('azure', 'compute',       'containers',   'Azure AKS',        'azure-aks',           'auto'),
    'azure-functions':     ('azure', 'compute',       'bolt-brack',   'Azure Functions',  'azure-functions',     'auto'),
    'azure-appservice':    ('azure', 'compute',       'app-globe',    'App Service',      'azure-appservice',    'auto'),
    'azure-containerapps': ('azure', 'compute',       'fargate',      'Container Apps',   'azure-containerapps', 'auto'),
    'azure-batch':         ('azure', 'compute',       'batch-bars',   'Azure Batch',      'azure-batch',         'auto'),
    # Databases & Storage (8)
    'azure-cosmosdb':      ('azure', 'database',      'orbit-cosmos', 'Cosmos DB',        'azure-cosmosdb',      'auto'),
    'azure-sql':           ('azure', 'database',      'db-stack',     'Azure SQL',        'azure-sql',           'auto'),
    'azure-postgres':      ('azure', 'database',      'db-arrows',    'Azure Postgres',   'azure-postgres',      'auto'),
    'azure-redis':         ('azure', 'cache',         'ram-bolt',     'Azure Redis',      'azure-redis',         'auto'),
    'azure-blob':          ('azure', 'storage',       'grid-blob',    'Blob Storage',     'azure-blob',          'auto'),
    'azure-files':         ('azure', 'storage',       'folder-tree',  'Azure Files',      'azure-files',         'auto'),
    'azure-datalake':      ('azure', 'storage',       'waves-stream', 'Data Lake Gen2',   'azure-datalake',      'auto'),
    'azure-disks':         ('azure', 'storage',       'vol-disc',     'Managed Disks',    'azure-disks',         'auto'),
    # Integration & Messaging (5)
    'azure-servicebus':    ('azure', 'messaging',     'bus-rail',     'Service Bus',      'azure-servicebus',    'auto'),
    'azure-eventhubs':     ('azure', 'messaging',     'funnel-etl',   'Event Hubs',       'azure-eventhubs',     'auto'),
    'azure-eventgrid':     ('azure', 'messaging',     'col-grid',     'Event Grid',       'azure-eventgrid',     'auto'),
    'azure-logicapps':     ('azure', 'messaging',     'workflow',     'Logic Apps',       'azure-logicapps',     'auto'),
    'azure-signalr':       ('azure', 'messaging',     'signal-waves', 'SignalR',          'azure-signalr',       'auto'),
    # Networking & Security (9)
    'azure-frontdoor':     ('azure', 'networking',    'portal-door',  'Front Door',       'azure-frontdoor',     'auto'),
    'azure-appgw':         ('azure', 'networking',    'lb-fan',       'App Gateway',      'azure-appgw',         'auto'),
    'azure-apim':          ('azure', 'networking',    'gate',         'API Management',   'azure-apim',          'auto'),
    'azure-lb':            ('azure', 'networking',    'hub-4',        'Load Balancer',    'azure-lb',            'auto'),
    'azure-dns':           ('azure', 'networking',    'route53',      'Azure DNS',        'azure-dns',           'auto'),
    'azure-cdn':           ('azure', 'networking',    'globe-cdn',    'Azure CDN',        'azure-cdn',           'auto'),
    'azure-firewall':      ('azure', 'security',      'shield-waf',   'Azure Firewall',   'azure-firewall',      'auto'),
    'azure-keyvault':      ('azure', 'security',      'key-ring',     'Key Vault',        'azure-keyvault',      'auto'),
    'azure-entraid':       ('azure', 'security',      'prism-dia',    'Entra ID',         'azure-entraid',       'auto'),
    # AI, Analytics, Observability & DevOps (9)
    'azure-openai':        ('azure', 'ai',            'sparkle-ai',   'Azure OpenAI',     'azure-openai',        'auto'),
    'azure-aifoundry':     ('azure', 'ai',            'neural-dia',   'AI Foundry',       'azure-aifoundry',     'auto'),
    'azure-synapse':       ('azure', 'analytics',     'prism-dia',    'Synapse',          'azure-synapse',       'auto'),
    'azure-datafactory':   ('azure', 'analytics',     'pipeline',     'Data Factory',     'azure-datafactory',   'auto'),
    'azure-monitor':       ('azure', 'observability', 'gauge-dial',   'Azure Monitor',    'azure-monitor',       'auto'),
    'azure-appinsights':   ('azure', 'observability', 'trace-bars',   'App Insights',     'azure-appinsights',   'auto'),
    'azure-devops':        ('azure', 'devops',        'chain-link',   'Azure DevOps',     'azure-devops',        'auto'),
    'azure-acr':           ('azure', 'devops',        'cube-reg',     'Container Reg.',   'azure-acr',           'auto'),
    'azure-bastion':       ('azure', 'security',      'vault-lock',   'Azure Bastion',    'azure-bastion',       'auto'),
}


# ───────────────────────── Provider Frame Geometry ─────────────────────────
def _hex_points(x: float, y: float, w: float, h: float) -> list[list[float]]:
    """Flat-top regular Google Cloud Hexagon vertices inside `(x, y, w, h)`."""
    dx = w * 0.24
    return [
        [round(x + dx, 2), round(y, 2)],
        [round(x + w - dx, 2), round(y, 2)],
        [round(x + w, 2), round(y + h * 0.5, 2)],
        [round(x + w - dx, 2), round(y + h, 2)],
        [round(x + dx, 2), round(y + h, 2)],
        [round(x, 2), round(y + h * 0.5, 2)],
    ]


def _azure_chamfer_points(x: float, y: float, w: float, h: float) -> list[list[float]]:
    """Signature Azure Fluent asymmetric chamfered frame (beveled TR + BL corners)."""
    k1 = min(w, h) * 0.24
    k2 = min(w, h) * 0.14
    return [
        [round(x + k2, 2), round(y, 2)],
        [round(x + w - k1, 2), round(y, 2)],
        [round(x + w, 2), round(y + k1, 2)],
        [round(x + w, 2), round(y + h - k2, 2)],
        [round(x + w - k2, 2), round(y + h, 2)],
        [round(x + k1, 2), round(y + h, 2)],
        [round(x, 2), round(y + h - k1, 2)],
        [round(x, 2), round(y + k2, 2)],
    ]


def _octagon_points(x: float, y: float, w: float, h: float, frac: float = 0.22) -> list[list[float]]:
    k = min(w, h) * frac
    return [
        [round(x + k, 2), round(y, 2)],
        [round(x + w - k, 2), round(y, 2)],
        [round(x + w, 2), round(y + k, 2)],
        [round(x + w, 2), round(y + h - k, 2)],
        [round(x + w - k, 2), round(y + h, 2)],
        [round(x + k, 2), round(y + h, 2)],
        [round(x, 2), round(y + h - k, 2)],
        [round(x, 2), round(y + k, 2)],
    ]


def _shield_points(x: float, y: float, w: float, h: float) -> list[list[float]]:
    cx = x + w * 0.5
    return [
        [round(cx, 2), round(y, 2)],
        [round(x + w * 0.94, 2), round(y + h * 0.15, 2)],
        [round(x + w * 0.88, 2), round(y + h * 0.60, 2)],
        [round(cx, 2), round(y + h, 2)],
        [round(x + w * 0.12, 2), round(y + h * 0.60, 2)],
        [round(x + w * 0.06, 2), round(y + h * 0.15, 2)],
    ]


# ───────────────────────── Bespoke Hand-Drawn Service Glyphs ─────────────────────────
def _draw_service_glyph(pid: str, glyph: str, x: float, y: float, w: float, h: float, c: str) -> list[dict]:
    """Draw a distinctive hand-drawn Excalidraw glyph centered inside `(x, y, w, h)`."""
    cx, cy = x + w * 0.5, y + h * 0.5
    s = min(w, h)
    r = s * 0.5
    out: list[dict] = []
    sf = _vc()._safe_fill(c, 'l4')

    def _ln(k: str, pts, *, closed=False, smooth=False, wt=1.8, fill=None, dashed=False):
        d = {'t': 'line', 'id': f'{pid}~gly~{k}',
             'points': [[round(px, 2), round(py, 2)] for px, py in pts],
             'smooth': smooth, 'color': c, 'weight': wt, '_no_accent': True}
        if closed:
            d['closed'] = True
        if fill is not None:
            d['fill'] = fill
        if dashed:
            d['dashed'] = True
        out.append(d)

    def _bx(k: str, bx, by, bw, bh, *, fill=None, wt=1.6, sharp=False, dashed=False):
        d = {'t': 'box', 'id': f'{pid}~gly~{k}', 'x': round(bx, 2), 'y': round(by, 2),
             'w': round(bw, 2), 'h': round(bh, 2), 'color': c, 'weight': wt, '_no_accent': True}
        if fill is not None:
            d['fill'] = fill
        if sharp:
            d['sharp'] = True
        if dashed:
            d['dashed'] = True
        out.append(d)

    def _el(k: str, ex, ey, ew, eh, *, fill=None, wt=1.6):
        d = {'t': 'ellipse', 'id': f'{pid}~gly~{k}', 'x': round(ex, 2), 'y': round(ey, 2),
             'w': round(ew, 2), 'h': round(eh, 2), 'color': c, 'weight': wt, '_no_accent': True}
        if fill is not None:
            d['fill'] = fill
        out.append(d)

    if glyph == 'cpu':
        # Inner silicon core + pins inside tile (or die core when chip frame already has outer pins)
        cw, ch = s * 0.54, s * 0.54
        _bx('die', cx - cw / 2, cy - ch / 2, cw, ch, fill='soft', wt=1.8)
        _bx('core', cx - cw * 0.25, cy - ch * 0.25, cw * 0.5, ch * 0.5, fill=sf, wt=1.2, sharp=True)
        for i, frac in enumerate((0.25, 0.5, 0.75)):
            px = cx - cw / 2 + cw * frac
            py = cy - ch / 2 + ch * frac
            pin = s * 0.14
            _ln(f'pt{i}', [[px, cy - ch / 2 - pin], [px, cy - ch / 2]], wt=1.5)
            _ln(f'pb{i}', [[px, cy + ch / 2], [px, cy + ch / 2 + pin]], wt=1.5)
            _ln(f'pl{i}', [[cx - cw / 2 - pin, py], [cx - cw / 2, py]], wt=1.5)
            _ln(f'pr{i}', [[cx + cw / 2, py], [cx + cw / 2 + pin, py]], wt=1.5)

    elif glyph == 'lambda':
        # Bold hand-drawn λ (AWS Lambda signature)
        _ln('lam1', [
            [cx - s * 0.24, cy - s * 0.34],
            [cx - s * 0.04, cy - s * 0.34],
            [cx + s * 0.22, cy + s * 0.34],
            [cx + s * 0.32, cy + s * 0.34],
        ], wt=2.6)
        _ln('lam2', [
            [cx + s * 0.03, cy - s * 0.04],
            [cx - s * 0.26, cy + s * 0.34],
        ], wt=2.6)

    elif glyph == 'containers':
        # Stacked 3-cube container cluster (ECS / AKS)
        bw, bh = s * 0.34, s * 0.28
        _bx('c0', cx - bw * 0.5, cy - bh * 1.15, bw, bh, fill='soft', wt=1.6, sharp=True)
        _bx('c1', cx - bw * 1.05, cy + bh * 0.05, bw, bh, fill='soft', wt=1.6, sharp=True)
        _bx('c2', cx + bw * 0.05, cy + bh * 0.05, bw, bh, fill=sf, wt=1.6, sharp=True)

    elif glyph == 'k8s-wheel':
        # 7-spoke K8s / EKS / GKE helm wheel
        r_out, r_in = s * 0.34, s * 0.14
        _el('wh1', cx - r_out, cy - r_out, r_out * 2, r_out * 2, fill='soft', wt=1.8)
        _el('wh2', cx - r_in, cy - r_in, r_in * 2, r_in * 2, fill=sf, wt=1.5)
        for k in range(7):
            ang = math.radians(-90 + k * (360 / 7))
            _ln(f'sp{k}', [
                [cx + r_in * math.cos(ang), cy + r_in * math.sin(ang)],
                [cx + (r_out + s * 0.09) * math.cos(ang), cy + (r_out + s * 0.09) * math.sin(ang)],
            ], wt=1.6)

    elif glyph == 'fargate':
        # Serverless floating container cube over dashed cloud base
        bw, bh = s * 0.46, s * 0.36
        _bx('fg0', cx - bw / 2, cy - bh * 0.72, bw, bh, fill='soft', wt=1.8, sharp=True)
        _ln('fg1', [[cx - bw * 0.22, cy - bh * 0.72], [cx - bw * 0.22, cy - bh * 0.36]], wt=1.2)
        _ln('fg2', [[cx + bw * 0.22, cy - bh * 0.72], [cx + bw * 0.22, cy - bh * 0.36]], wt=1.2)
        _ln('fg3', [[cx - s * 0.34, cy + s * 0.24], [cx + s * 0.34, cy + s * 0.24]], wt=1.8, dashed=True)

    elif glyph == 'chevron-run':
        # Double launch chevrons >> (Cloud Run / App Runner)
        for i, ox in enumerate((-s * 0.20, s * 0.06)):
            _ln(f'ch{i}', [
                [cx + ox - s * 0.08, cy - s * 0.30],
                [cx + ox + s * 0.18, cy],
                [cx + ox - s * 0.08, cy + s * 0.30],
            ], wt=2.4)

    elif glyph == 'braces-fn':
        # { > } serverless function braces (Cloud Functions)
        _ln('lb', [[cx - s * 0.22, cy - s * 0.30], [cx - s * 0.32, cy - s * 0.18],
                   [cx - s * 0.32, cy - s * 0.04], [cx - s * 0.38, cy],
                   [cx - s * 0.32, cy + s * 0.04], [cx - s * 0.32, cy + s * 0.18],
                   [cx - s * 0.22, cy + s * 0.30]], wt=2.0)
        _ln('rb', [[cx + s * 0.22, cy - s * 0.30], [cx + s * 0.32, cy - s * 0.18],
                   [cx + s * 0.32, cy - s * 0.04], [cx + s * 0.38, cy],
                   [cx + s * 0.32, cy + s * 0.04], [cx + s * 0.32, cy + s * 0.18],
                   [cx + s * 0.22, cy + s * 0.30]], wt=2.0)
        _ln('gt', [[cx - s * 0.08, cy - s * 0.14], [cx + s * 0.10, cy], [cx - s * 0.08, cy + s * 0.14]], wt=2.2)

    elif glyph == 'bolt-brack':
        # < ⚡ > Azure Functions signature
        _ln('bl', [[cx - s * 0.24, cy - s * 0.24], [cx - s * 0.40, cy], [cx - s * 0.24, cy + s * 0.24]], wt=2.1)
        _ln('br', [[cx + s * 0.24, cy - s * 0.24], [cx + s * 0.40, cy], [cx + s * 0.24, cy + s * 0.24]], wt=2.1)
        out.extend(_vc()._gly_bolt(pid, cx - s * 0.16, cy - s * 0.30, s * 0.32, s * 0.60, c))

    elif glyph == 'orbit-cosmos':
        # Azure Cosmos DB iconic tilted orbital rings around central sphere
        _el('orb0', cx - s * 0.14, cy - s * 0.14, s * 0.28, s * 0.28, fill=sf, wt=1.8)
        for idx, ang_deg in enumerate((-32, 32)):
            ang = math.radians(ang_deg)
            rx, ry = s * 0.42, s * 0.16
            pts = []
            for k in range(13):
                t = k * 2 * math.pi / 12
                lx, ly = rx * math.cos(t), ry * math.sin(t)
                px = cx + lx * math.cos(ang) - ly * math.sin(ang)
                py = cy + lx * math.sin(ang) + ly * math.cos(ang)
                pts.append([px, py])
            _ln(f'orb{idx+1}', pts, smooth=True, wt=1.5)

    elif glyph == 'lens-bars':
        # GCP BigQuery magnifying glass over 3 rising analytics bars
        lr = s * 0.30
        lcx, lcy = cx - s * 0.06, cy - s * 0.06
        _el('bq0', lcx - lr, lcy - lr, lr * 2, lr * 2, fill='soft', wt=2.0)
        _ln('bqh', [[lcx + lr * 0.72, lcy + lr * 0.72], [cx + s * 0.36, cy + s * 0.36]], wt=2.6)
        for i, bh in enumerate((0.18, 0.30, 0.22)):
            bx = lcx - lr * 0.52 + i * lr * 0.38
            _bx(f'bqb{i}', bx, lcy + lr * 0.44 - s * bh, lr * 0.24, s * bh, fill=sf, wt=1.2, sharp=True)

    elif glyph == 'hourglass':
        # GCP Dataflow hourglass / streaming DAG
        _ln('hg', [
            [cx - s * 0.26, cy - s * 0.32], [cx + s * 0.26, cy - s * 0.32],
            [cx + s * 0.06, cy], [cx + s * 0.26, cy + s * 0.32],
            [cx - s * 0.26, cy + s * 0.32], [cx - s * 0.06, cy],
        ], closed=True, fill='soft', wt=1.8)
        _el('hgd', cx - 3, cy - 3, 6, 6, fill=sf, wt=1.3)

    elif glyph == 'pubsub-star':
        # GCP Pub/Sub 3-node radiating star hub
        _el('ps0', cx - s * 0.12, cy - s * 0.12, s * 0.24, s * 0.24, fill=sf, wt=1.8)
        for k, ang_deg in enumerate((-90, 30, 150)):
            ang = math.radians(ang_deg)
            nx, ny = cx + s * 0.33 * math.cos(ang), cy + s * 0.33 * math.sin(ang)
            _ln(f'psl{k}', [[cx + s * 0.12 * math.cos(ang), cy + s * 0.12 * math.sin(ang)], [nx, ny]], wt=1.7)
            _el(f'psn{k}', nx - s * 0.09, ny - s * 0.09, s * 0.18, s * 0.18, fill='soft', wt=1.6)

    elif glyph == 'spanner-ring':
        # GCP Cloud Spanner global distributed ring + hub
        r_ring = s * 0.32
        _el('sp0', cx - r_ring, cy - r_ring, r_ring * 2, r_ring * 2, fill='soft', wt=1.8)
        _ln('spv', [[cx, cy - r_ring], [cx, cy + r_ring]], wt=1.3)
        _ln('sph', [[cx - r_ring, cy], [cx + r_ring, cy]], wt=1.3)
        _el('spc', cx - s * 0.10, cy - s * 0.10, s * 0.20, s * 0.20, fill=sf, wt=1.6)

    elif glyph == 'trays':
        # Stacked object storage trays (GCS / FSx)
        tw, th = s * 0.64, s * 0.22
        for i, dy in enumerate((-th * 1.15, th * 0.15)):
            _bx(f'tr{i}', cx - tw / 2, cy + dy, tw, th, fill='soft', wt=1.7, sharp=True)
            _el(f'td{i}', cx + tw * 0.22, cy + dy + th * 0.28, th * 0.44, th * 0.44, fill=sf, wt=1.2)

    elif glyph == 'portal-door':
        # Azure Front Door: open portal door framed over globe arc
        dw, dh = s * 0.42, s * 0.60
        _bx('dr0', cx - dw * 0.5, cy - dh * 0.5, dw, dh, fill='soft', wt=1.8, sharp=True)
        _ln('dr1', [
            [cx - dw * 0.5, cy - dh * 0.5], [cx + dw * 0.12, cy - dh * 0.34],
            [cx + dw * 0.12, cy + dh * 0.34], [cx - dw * 0.5, cy + dh * 0.5],
        ], closed=True, fill=sf, wt=1.6)
        _el('drk', cx - dw * 0.06, cy - 2.5, 5, 5, fill='soft', wt=1.2)

    elif glyph == 'prism-dia':
        # Azure Entra ID / Synapse 3-faceted identity diamond
        pts = [[cx, cy - s * 0.38], [cx + s * 0.34, cy + s * 0.08], [cx, cy + s * 0.38], [cx - s * 0.34, cy + s * 0.08]]
        _ln('pr0', pts, closed=True, fill='soft', wt=1.8)
        _ln('pr1', [[cx, cy - s * 0.38], [cx, cy + s * 0.38]], wt=1.4)
        _ln('pr2', [[cx - s * 0.34, cy + s * 0.08], [cx, cy + s * 0.02], [cx + s * 0.34, cy + s * 0.08]], wt=1.4)

    elif glyph == 'key-ring':
        # Azure Key Vault: key centered in protective circle
        _el('kr0', cx - s * 0.34, cy - s * 0.34, s * 0.68, s * 0.68, fill='soft', wt=1.7)
        _el('kr1', cx - s * 0.18, cy - s * 0.10, s * 0.20, s * 0.20, fill=sf, wt=1.6)
        _ln('kr2', [[cx + s * 0.02, cy], [cx + s * 0.26, cy], [cx + s * 0.26, cy + s * 0.10]], wt=1.8)
        _ln('kr3', [[cx + s * 0.16, cy], [cx + s * 0.16, cy + s * 0.08]], wt=1.6)

    elif glyph == 'grid-blob':
        # Azure Blob tiered storage 3-row grid
        gw, gh = s * 0.62, s * 0.54
        _bx('gb0', cx - gw / 2, cy - gh / 2, gw, gh, fill='soft', wt=1.7, sharp=True)
        for i in range(1, 3):
            yy = cy - gh / 2 + gh * i / 3
            _ln(f'gbr{i}', [[cx - gw / 2, yy], [cx + gw / 2, yy]], wt=1.3)
        _bx('gbh', cx - gw / 2 + 2, cy - gh / 2 + 2, gw - 4, gh / 3 - 3, fill=sf, wt=1.0, sharp=True)

    elif glyph == 'bus-rail':
        # Azure Service Bus double-railed enterprise channel
        _ln('brt', [[cx - s * 0.38, cy - s * 0.24], [cx + s * 0.38, cy - s * 0.24]], wt=2.2)
        _ln('brb', [[cx - s * 0.38, cy + s * 0.24], [cx + s * 0.38, cy + s * 0.24]], wt=2.2)
        for i, dx in enumerate((-0.22, 0.0, 0.22)):
            _bx(f'brm{i}', cx + s * dx - s * 0.08, cy - s * 0.14, s * 0.16, s * 0.28, fill=sf, wt=1.4, sharp=True)

    elif glyph == 'signal-waves':
        # Azure SignalR radiating realtime broadcast arcs
        _el('sw0', cx - s * 0.10, cy - s * 0.10, s * 0.20, s * 0.20, fill=sf, wt=1.8)
        for k, rad in enumerate((0.24, 0.37)):
            _ln(f'swl{k}', [[cx - s * rad * 0.85, cy - s * rad * 0.7], [cx - s * rad, cy], [cx - s * rad * 0.85, cy + s * rad * 0.7]], smooth=True, wt=1.7)
            _ln(f'swr{k}', [[cx + s * rad * 0.85, cy - s * rad * 0.7], [cx + s * rad, cy], [cx + s * rad * 0.85, cy + s * rad * 0.7]], smooth=True, wt=1.7)

    elif glyph == 'megaphone':
        # AWS SNS broadcast megaphone + 3 fan rays
        _ln('mg0', [
            [cx - s * 0.30, cy - s * 0.12], [cx + s * 0.10, cy - s * 0.30],
            [cx + s * 0.10, cy + s * 0.30], [cx - s * 0.30, cy + s * 0.12],
        ], closed=True, fill='soft', wt=1.8)
        for k, dy in enumerate((-0.20, 0.0, 0.20)):
            _ln(f'mgr{k}', [[cx + s * 0.18, cy + s * dy * 0.6], [cx + s * 0.36, cy + s * dy]], wt=1.8)

    elif glyph == 'bridge':
        # AWS EventBridge central diamond hub + input/output rail
        d = s * 0.22
        _ln('ebd', [[cx, cy - d], [cx + d, cy], [cx, cy + d], [cx - d, cy]], closed=True, fill=sf, wt=1.8)
        _ln('ebl', [[cx - s * 0.38, cy], [cx - d, cy]], wt=1.8)
        for k, dy in enumerate((-0.22, 0.0, 0.22)):
            _ln(f'ebr{k}', [[cx + d, cy], [cx + s * 0.38, cy + s * dy]], wt=1.6)

    elif glyph == 'workflow':
        # Step Functions / Composer / Workflows / Logic Apps mini 3-node state tree
        bw, bh = s * 0.24, s * 0.18
        _bx('wf0', cx - bw / 2, cy - s * 0.34, bw, bh, fill=sf, wt=1.5, sharp=True)
        _bx('wf1', cx - s * 0.34, cy + s * 0.12, bw, bh, fill='soft', wt=1.5, sharp=True)
        _bx('wf2', cx + s * 0.10, cy + s * 0.12, bw, bh, fill='soft', wt=1.5, sharp=True)
        _ln('wfl1', [[cx, cy - s * 0.16], [cx - s * 0.22, cy + s * 0.12]], wt=1.5)
        _ln('wfl2', [[cx, cy - s * 0.16], [cx + s * 0.22, cy + s * 0.12]], wt=1.5)

    elif glyph == 'gate':
        # API Gateway / Apigee / APIM vertical portal gate + </>
        _bx('gtl', cx - s * 0.34, cy - s * 0.34, s * 0.14, s * 0.68, fill=sf, wt=1.6, sharp=True)
        _bx('gtr', cx + s * 0.20, cy - s * 0.34, s * 0.14, s * 0.68, fill=sf, wt=1.6, sharp=True)
        _ln('gtc', [[cx - s * 0.10, cy - s * 0.10], [cx - s * 0.16, cy], [cx - s * 0.10, cy + s * 0.10]], wt=1.7)
        _ln('gtd', [[cx + s * 0.10, cy - s * 0.10], [cx + s * 0.16, cy], [cx + s * 0.10, cy + s * 0.10]], wt=1.7)

    elif glyph == 'lb-fan':
        # Load balancer 1->3 diverging tree
        _el('lbn', cx - s * 0.34, cy - s * 0.10, s * 0.20, s * 0.20, fill=sf, wt=1.7)
        for k, dy in enumerate((-0.26, 0.0, 0.26)):
            _ln(f'lbl{k}', [[cx - s * 0.14, cy], [cx + s * 0.22, cy + s * dy]], wt=1.7)
            _el(f'lbo{k}', cx + s * 0.22, cy + s * dy - s * 0.07, s * 0.14, s * 0.14, fill='soft', wt=1.5)

    elif glyph == 'globe-cdn':
        # CDN globe + 3 edge PoP dots
        gr = s * 0.30
        _el('gl0', cx - gr, cy - gr, gr * 2, gr * 2, fill='soft', wt=1.8)
        _el('gl1', cx - gr * 0.45, cy - gr, gr * 0.90, gr * 2, wt=1.2)
        _ln('gl2', [[cx - gr, cy], [cx + gr, cy]], wt=1.2)
        for k, (px, py) in enumerate(((-0.34, -0.26), (0.34, -0.26), (0.34, 0.26))):
            _el(f'glp{k}', cx + s * px - 3.5, cy + s * py - 3.5, 7, 7, fill=sf, wt=1.2)

    elif glyph == 'route53':
        # DNS compass / meridian globe
        gr = s * 0.32
        _el('dn0', cx - gr, cy - gr, gr * 2, gr * 2, fill='soft', wt=1.8)
        _ln('dn1', [[cx, cy - gr], [cx, cy + gr]], wt=1.4)
        _ln('dn2', [[cx - gr, cy], [cx + gr, cy]], wt=1.4)
        _ln('dn3', [[cx - gr * 0.7, cy - gr * 0.5], [cx + gr * 0.7, cy - gr * 0.5]], wt=1.1)
        _ln('dn4', [[cx - gr * 0.7, cy + gr * 0.5], [cx + gr * 0.7, cy + gr * 0.5]], wt=1.1)

    elif glyph == 'hub-4':
        # Transit Gateway / Azure LB 4-way spoke hub
        _el('hb0', cx - s * 0.14, cy - s * 0.14, s * 0.28, s * 0.28, fill=sf, wt=1.8)
        for k, (dx, dy) in enumerate(((0, -1), (1, 0), (0, 1), (-1, 0))):
            _ln(f'hbl{k}', [[cx + dx * s * 0.14, cy + dy * s * 0.14], [cx + dx * s * 0.36, cy + dy * s * 0.36]], wt=1.9)

    elif glyph == 'chain-link':
        # PrivateLink / Azure DevOps interlocked rings
        _el('cl0', cx - s * 0.32, cy - s * 0.16, s * 0.38, s * 0.32, fill='soft', wt=1.9)
        _el('cl1', cx - s * 0.06, cy - s * 0.16, s * 0.38, s * 0.32, fill=sf, wt=1.9)

    elif glyph == 'tunnel-link':
        # VPN / Direct Connect cylinder + lock
        _bx('tn0', cx - s * 0.34, cy - s * 0.18, s * 0.68, s * 0.36, fill='soft', wt=1.7)
        out.extend(_vc()._gly_lock(pid, cx - s * 0.14, cy - s * 0.15, s * 0.28, c))

    elif glyph in ('shield-waf', 'shield-eye', 'shield-check'):
        if glyph == 'shield-waf':
            # Brick firewall pattern inside shield
            _ln('wf1', [[cx - s * 0.26, cy - s * 0.08], [cx + s * 0.26, cy - s * 0.08]], wt=1.6)
            _ln('wf2', [[cx - s * 0.22, cy + s * 0.12], [cx + s * 0.22, cy + s * 0.12]], wt=1.6)
            _ln('wf3', [[cx, cy - s * 0.26], [cx, cy - s * 0.08]], wt=1.5)
            _ln('wf4', [[cx - s * 0.11, cy - s * 0.08], [cx - s * 0.11, cy + s * 0.12]], wt=1.5)
            _ln('wf5', [[cx + s * 0.11, cy - s * 0.08], [cx + s * 0.11, cy + s * 0.12]], wt=1.5)
        elif glyph == 'shield-eye':
            _ln('ey1', [[cx - s * 0.26, cy], [cx, cy - s * 0.18], [cx + s * 0.26, cy], [cx, cy + s * 0.18]],
                closed=True, smooth=True, fill='soft', wt=1.7)
            _el('ey2', cx - s * 0.08, cy - s * 0.08, s * 0.16, s * 0.16, fill=sf, wt=1.5)
        else:
            _ln('sc1', [[cx - s * 0.18, cy + s * 0.02], [cx - s * 0.04, cy + s * 0.18], [cx + s * 0.22, cy - s * 0.16]], wt=2.4)

    elif glyph in ('id-badge', 'user-sync'):
        # Person bust + badge frame
        _el('idh', cx - s * 0.12, cy - s * 0.28, s * 0.24, s * 0.24, fill='soft', wt=1.8)
        _ln('idb', [[cx - s * 0.26, cy + s * 0.26], [cx - s * 0.20, cy + s * 0.02],
                    [cx + s * 0.20, cy + s * 0.02], [cx + s * 0.26, cy + s * 0.26]], smooth=True, wt=1.8)
        if glyph == 'user-sync':
            _ln('ids', [[cx - s * 0.34, cy - s * 0.10], [cx - s * 0.26, cy - s * 0.28]], wt=1.4)
            _ln('ids2', [[cx + s * 0.34, cy - s * 0.10], [cx + s * 0.26, cy - s * 0.28]], wt=1.4)

    elif glyph in ('key-lock', 'vault-lock'):
        out.extend(_vc()._gly_lock(pid, cx - s * 0.24, cy - s * 0.28, s * 0.48, c))

    elif glyph == 'ram-bolt':
        _bx('rm0', cx - s * 0.34, cy - s * 0.24, s * 0.68, s * 0.48, fill='soft', wt=1.7)
        out.extend(_vc()._gly_bolt(pid, cx - s * 0.14, cy - s * 0.22, s * 0.28, s * 0.44, c))

    elif glyph == 'waves-stream':
        for k, dy in enumerate((-0.20, 0.0, 0.20)):
            _ln(f'wv{k}', [
                [cx - s * 0.34, cy + s * dy],
                [cx - s * 0.11, cy + s * (dy - 0.10)],
                [cx + s * 0.11, cy + s * (dy + 0.10)],
                [cx + s * 0.34, cy + s * dy],
            ], smooth=True, wt=1.9)

    elif glyph == 'lens-sql':
        lr = s * 0.26
        _el('lq0', cx - s * 0.08 - lr, cy - s * 0.08 - lr, lr * 2, lr * 2, fill='soft', wt=1.9)
        _ln('lqh', [[cx + s * 0.10, cy + s * 0.10], [cx + s * 0.34, cy + s * 0.34]], wt=2.5)
        _ln('lq1', [[cx - s * 0.22, cy - s * 0.12], [cx + s * 0.06, cy - s * 0.12]], wt=1.4)
        _ln('lq2', [[cx - s * 0.22, cy - s * 0.02], [cx + s * 0.02, cy - s * 0.02]], wt=1.4)

    elif glyph == 'funnel-etl':
        _ln('fn0', [
            [cx - s * 0.34, cy - s * 0.30], [cx + s * 0.34, cy - s * 0.30],
            [cx + s * 0.10, cy + s * 0.04], [cx + s * 0.10, cy + s * 0.32],
            [cx - s * 0.10, cy + s * 0.32], [cx - s * 0.10, cy + s * 0.04],
        ], closed=True, fill='soft', wt=1.8)

    elif glyph == 'sparkle-ai':
        out.extend(_vc()._gly_sparkle(pid, cx - s * 0.34, cy - s * 0.34, s * 0.68, c))

    elif glyph in ('neural-mesh', 'neural-dia'):
        # 3-node neural mesh / Vertex AI diamond
        if glyph == 'neural-dia':
            _ln('nd0', [[cx, cy - s * 0.36], [cx + s * 0.34, cy], [cx, cy + s * 0.36], [cx - s * 0.34, cy]],
                closed=True, fill='soft', wt=1.8)
        nodes = ((cx - s * 0.18, cy - s * 0.12), (cx + s * 0.18, cy - s * 0.12), (cx, cy + s * 0.18))
        for i in range(3):
            for j in range(i + 1, 3):
                _ln(f'ne{i}{j}', [list(nodes[i]), list(nodes[j])], wt=1.4)
        for i, (nx, ny) in enumerate(nodes):
            _el(f'nn{i}', nx - 4.5, ny - 4.5, 9, 9, fill=sf, wt=1.4)

    elif glyph == 'lens-wave':
        # CloudWatch / Monitoring waveform + scope
        _bx('mw0', cx - s * 0.36, cy - s * 0.26, s * 0.72, s * 0.52, fill='soft', wt=1.7)
        _ln('mw1', [
            [cx - s * 0.28, cy + s * 0.06], [cx - s * 0.12, cy - s * 0.14],
            [cx + s * 0.02, cy + s * 0.10], [cx + s * 0.14, cy - s * 0.10],
            [cx + s * 0.28, cy + s * 0.02],
        ], wt=2.0)

    elif glyph == 'trace-bars':
        for i, (ox, bw, dy) in enumerate(((-0.30, 0.56, -0.20), (-0.18, 0.36, 0.0), (-0.04, 0.32, 0.20))):
            _bx(f'tb{i}', cx + s * ox, cy + s * dy - s * 0.06, s * bw, s * 0.12, fill=sf if i == 0 else 'soft', wt=1.4, sharp=True)

    elif glyph == 'audit-scroll':
        _bx('as0', cx - s * 0.28, cy - s * 0.32, s * 0.56, s * 0.64, fill='soft', wt=1.7)
        for i, dy in enumerate((-0.14, 0.0, 0.14)):
            _ln(f'asl{i}', [[cx - s * 0.18, cy + s * dy], [cx + s * 0.18, cy + s * dy]], wt=1.5)

    elif glyph == 'cube-reg':
        # Isometric 3D container registry cube
        _ln('cb0', [
            [cx, cy - s * 0.34], [cx + s * 0.30, cy - s * 0.16], [cx + s * 0.30, cy + s * 0.18],
            [cx, cy + s * 0.34], [cx - s * 0.30, cy + s * 0.18], [cx - s * 0.30, cy - s * 0.16],
        ], closed=True, fill='soft', wt=1.8)
        _ln('cb1', [[cx - s * 0.30, cy - s * 0.16], [cx, cy], [cx + s * 0.30, cy - s * 0.16]], wt=1.5)
        _ln('cb2', [[cx, cy], [cx, cy + s * 0.34]], wt=1.5)

    elif glyph == 'pipeline':
        for i, ox in enumerate((-0.26, -0.02, 0.22)):
            _ln(f'pp{i}', [
                [cx + s * (ox - 0.10), cy - s * 0.20], [cx + s * (ox + 0.04), cy - s * 0.20],
                [cx + s * (ox + 0.14), cy], [cx + s * (ox + 0.04), cy + s * 0.20],
                [cx + s * (ox - 0.10), cy + s * 0.20], [cx + s * ox, cy],
            ], closed=True, fill=sf if i == 1 else 'soft', wt=1.4)

    elif glyph == 'vol-disc':
        _el('vd0', cx - s * 0.32, cy - s * 0.32, s * 0.64, s * 0.64, fill='soft', wt=1.8)
        _el('vd1', cx - s * 0.12, cy - s * 0.12, s * 0.24, s * 0.24, fill=sf, wt=1.5)

    elif glyph == 'folder-tree':
        _bx('ft0', cx - s * 0.32, cy - s * 0.22, s * 0.64, s * 0.48, fill='soft', wt=1.7)
        _ln('ft1', [[cx - s * 0.32, cy - s * 0.22], [cx - s * 0.14, cy - s * 0.34], [cx + s * 0.04, cy - s * 0.22]], wt=1.7)

    elif glyph == 'snowflake':
        for k in range(3):
            ang = math.radians(k * 60)
            _ln(f'sn{k}', [
                [cx - s * 0.34 * math.cos(ang), cy - s * 0.34 * math.sin(ang)],
                [cx + s * 0.34 * math.cos(ang), cy + s * 0.34 * math.sin(ang)],
            ], wt=1.8)
        _el('snc', cx - 4, cy - 4, 8, 8, fill=sf, wt=1.3)

    elif glyph == 'db-stack':
        # Mini 3-disc SQL cylinder inside a provider tile (GCP Cloud SQL / Azure SQL)
        dw, dh = s * 0.56, s * 0.60
        ey = dh * 0.24
        _bx('dsb', cx - dw / 2, cy - dh / 2 + ey / 2, dw, dh - ey, fill='soft', wt=1.6, sharp=True)
        _el('dst', cx - dw / 2, cy - dh / 2, dw, ey, fill=sf, wt=1.6)
        _ln('dsm', [[cx - dw / 2, cy], [cx, cy + ey * 0.45], [cx + dw / 2, cy]], smooth=True, wt=1.4)

    elif glyph == 'db-arrows':
        # RDS 4-arrow indicator inside cylinder or frame
        for k, (dx, dy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
            _ln(f'da{k}', [[cx + dx * s * 0.08, cy + dy * s * 0.08], [cx + dx * s * 0.26, cy + dy * s * 0.22]], wt=1.7)

    elif glyph == 'db-halo':
        _el('dh0', cx - s * 0.32, cy - s * 0.14, s * 0.64, s * 0.28, wt=1.6)
        _el('dh1', cx - s * 0.10, cy - s * 0.10, s * 0.20, s * 0.20, fill=sf, wt=1.5)

    elif glyph == 'db-bolt':
        out.extend(_vc()._gly_bolt(pid, cx - s * 0.16, cy - s * 0.24, s * 0.32, s * 0.48, c))

    elif glyph == 'db-col':
        for i, bh in enumerate((0.28, 0.42, 0.34)):
            _bx(f'dc{i}', cx - s * 0.28 + i * s * 0.20, cy + s * 0.22 - s * bh, s * 0.14, s * bh, fill=sf, wt=1.3, sharp=True)

    elif glyph == 'db-doc':
        _ln('dd1', [[cx - s * 0.12, cy - s * 0.20], [cx - s * 0.22, cy], [cx - s * 0.12, cy + s * 0.20]], wt=2.0)
        _ln('dd2', [[cx + s * 0.12, cy - s * 0.20], [cx + s * 0.22, cy], [cx + s * 0.12, cy + s * 0.20]], wt=2.0)

    elif glyph == 'db-graph':
        pts = ((cx - s * 0.20, cy - s * 0.12), (cx + s * 0.20, cy - s * 0.12), (cx, cy + s * 0.18))
        _ln('dg1', [list(pts[0]), list(pts[1]), list(pts[2]), list(pts[0])], wt=1.5)
        for i, (px, py) in enumerate(pts):
            _el(f'dgn{i}', px - 4, py - 4, 8, 8, fill=sf, wt=1.3)

    elif glyph == 'db-ts':
        _ln('dts', [[cx - s * 0.28, cy + s * 0.10], [cx - s * 0.10, cy - s * 0.12],
                    [cx + s * 0.06, cy + s * 0.08], [cx + s * 0.26, cy - s * 0.16]], wt=2.0)

    elif glyph == 'db-search':
        _el('dsr0', cx - s * 0.20, cy - s * 0.20, s * 0.32, s * 0.32, fill='soft', wt=1.8)
        _ln('dsr1', [[cx + s * 0.08, cy + s * 0.08], [cx + s * 0.26, cy + s * 0.26]], wt=2.2)

    elif glyph == 'doc-stack':
        _bx('dk0', cx - s * 0.22, cy - s * 0.30, s * 0.44, s * 0.56, fill='soft', wt=1.6)
        _bx('dk1', cx - s * 0.12, cy - s * 0.20, s * 0.44, s * 0.56, fill=sf, wt=1.6)

    elif glyph == 'col-grid':
        gw, gh = s * 0.62, s * 0.54
        _bx('cg0', cx - gw / 2, cy - gh / 2, gw, gh, fill='soft', wt=1.6, sharp=True)
        for i in range(1, 3):
            _ln(f'cgv{i}', [[cx - gw / 2 + gw * i / 3, cy - gh / 2], [cx - gw / 2 + gw * i / 3, cy + gh / 2]], wt=1.3)
            _ln(f'cgh{i}', [[cx - gw / 2, cy - gh / 2 + gh * i / 3], [cx + gw / 2, cy - gh / 2 + gh * i / 3]], wt=1.3)

    elif glyph == 'clock':
        out.extend(_vc()._gly_clock(pid, cx - s * 0.28, cy - s * 0.28, s * 0.56, c))

    elif glyph == 'checklist':
        for i, dy in enumerate((-0.20, 0.0, 0.20)):
            _bx(f'ck{i}', cx - s * 0.30, cy + s * dy - s * 0.06, s * 0.12, s * 0.12, fill=sf, wt=1.3, sharp=True)
            _ln(f'cl{i}', [[cx - s * 0.10, cy + s * dy], [cx + s * 0.30, cy + s * dy]], wt=1.7)

    elif glyph == 'gauge-dial':
        _el('gd0', cx - s * 0.32, cy - s * 0.32, s * 0.64, s * 0.64, fill='soft', wt=1.8)
        _ln('gd1', [[cx, cy], [cx + s * 0.20, cy - s * 0.18]], wt=2.2)
        _el('gd2', cx - 3.5, cy - 3.5, 7, 7, fill=sf, wt=1.3)

    elif glyph == 'vm-cube':
        _bx('vm0', cx - s * 0.34, cy - s * 0.28, s * 0.68, s * 0.46, fill='soft', wt=1.7)
        _ln('vm1', [[cx - s * 0.16, cy + s * 0.28], [cx + s * 0.16, cy + s * 0.28]], wt=2.0)
        _bx('vm2', cx - s * 0.12, cy - s * 0.16, s * 0.24, s * 0.22, fill=sf, wt=1.4, sharp=True)

    elif glyph == 'app-globe':
        _el('ag0', cx - s * 0.30, cy - s * 0.30, s * 0.60, s * 0.60, fill='soft', wt=1.8)
        _el('ag1', cx - s * 0.14, cy - s * 0.30, s * 0.28, s * 0.60, wt=1.3)
        _ln('ag2', [[cx - s * 0.30, cy], [cx + s * 0.30, cy]], wt=1.3)

    elif glyph == 'batch-bars':
        for i, dy in enumerate((-0.22, 0.0, 0.22)):
            _bx(f'bb{i}', cx - s * 0.32, cy + s * dy - s * 0.07, s * 0.64, s * 0.14, fill=sf if i == 1 else 'soft', wt=1.4, sharp=True)

    elif glyph in ('gear-wing', 'nat-split', 'arc-wave', 'lens-rings', 'spark-bars', 'graphql-hex', 'sail', 'sprout', 'amplify-a'):
        if glyph == 'gear-wing':
            out.extend(_vc()._gly_gear(pid, cx - s * 0.24, cy - s * 0.24, s * 0.48, c))
        elif glyph == 'nat-split':
            _ln('ns1', [[cx - s * 0.32, cy], [cx, cy], [cx + s * 0.30, cy - s * 0.20]], wt=1.9)
            _ln('ns2', [[cx, cy], [cx + s * 0.30, cy + s * 0.20]], wt=1.9)
        elif glyph == 'arc-wave':
            _ln('aw1', [[cx - s * 0.32, cy + s * 0.16], [cx, cy - s * 0.24], [cx + s * 0.32, cy + s * 0.16]], smooth=True, wt=2.1)
            _el('aw2', cx - 4, cy - s * 0.14, 8, 8, fill=sf, wt=1.3)
        elif glyph == 'lens-rings':
            _el('lr0', cx - s * 0.28, cy - s * 0.16, s * 0.34, s * 0.34, fill='soft', wt=1.7)
            _el('lr1', cx - s * 0.04, cy - s * 0.24, s * 0.34, s * 0.34, fill=sf, wt=1.7)
        elif glyph == 'spark-bars':
            out.extend(_vc()._gly_sparkle(pid, cx - s * 0.22, cy - s * 0.34, s * 0.44, c))
            _ln('sb1', [[cx - s * 0.30, cy + s * 0.24], [cx + s * 0.30, cy + s * 0.24]], wt=2.0)
        elif glyph == 'graphql-hex':
            _ln('gq0', [[cx, cy - s * 0.30], [cx + s * 0.28, cy + s * 0.22], [cx - s * 0.28, cy + s * 0.22]],
                closed=True, fill='soft', wt=1.8)
        elif glyph == 'sail':
            _ln('sl0', [[cx - s * 0.18, cy + s * 0.26], [cx, cy - s * 0.32], [cx + s * 0.26, cy + s * 0.26]],
                closed=True, fill='soft', wt=1.8)
        elif glyph == 'amplify-a':
            _ln('am0', [[cx - s * 0.30, cy + s * 0.26], [cx - s * 0.02, cy - s * 0.28], [cx + s * 0.30, cy + s * 0.26]], wt=2.2)
            _ln('am1', [[cx - s * 0.16, cy + s * 0.08], [cx + s * 0.16, cy + s * 0.08]], wt=1.8)
        else:  # sprout
            _ln('sp0', [[cx, cy + s * 0.30], [cx, cy - s * 0.16]], wt=2.0)
            _el('sp1', cx - s * 0.24, cy - s * 0.28, s * 0.24, s * 0.18, fill=sf, wt=1.5)
            _el('sp2', cx, cy - s * 0.22, s * 0.24, s * 0.18, fill='soft', wt=1.5)

    else:
        # Generic crisp inner node emblem
        _bx('gen', cx - s * 0.24, cy - s * 0.24, s * 0.48, s * 0.48, fill='soft', wt=1.7)

    return out


# ───────────────────────── Main Macro: `m_cloudsvc` ─────────────────────────
def m_cloudsvc(e: dict, ctx: dict) -> list[dict]:
    """Render a cloud-provider-native service silhouette (`t: "cloudsvc"`).

    Properties:
      - `provider`: `'aws'` | `'gcp'` | `'azure'` (inferred from `service` if omitted)
      - `service` / `kind`: key in `CLOUD_SERVICES` or short suffix (e.g. `'lambda'`, `'bigquery'`, `'cosmosdb'`)
      - `x`, `y`, `w` (default 96), `h` (default 86)
      - `text`, `sub`, `color`, `fill`, `icon`, `logo`, `iconStyle`, `dashed`, `weight`, `variant`
    """
    raw_svc = str(e.get('service') or e.get('kind') or '').strip().lower()
    prov = str(e.get('provider') or '').strip().lower()

    svc_entry = CLOUD_SERVICES.get(raw_svc)
    if svc_entry is None and prov and f'{prov}-{raw_svc}' in CLOUD_SERVICES:
        svc_entry = CLOUD_SERVICES[f'{prov}-{raw_svc}']
    if svc_entry is None and raw_svc:
        for p in PROVIDERS:
            if f'{p}-{raw_svc}' in CLOUD_SERVICES:
                svc_entry = CLOUD_SERVICES[f'{p}-{raw_svc}']
                break

    if svc_entry is not None:
        s_prov, s_cat, glyph, def_label, def_icon, sil_kind = svc_entry
        prov = prov or s_prov
    else:
        prov = prov if prov in PROVIDERS else 'aws'
        s_cat = str(e.get('category') or 'compute').strip().lower()
        glyph = raw_svc or 'cpu'
        def_label = raw_svc.upper() if raw_svc else prov.upper()
        def_icon = prov
        sil_kind = 'auto'

    pid = e.get('id') or f"cloudsvc@{e['x']},{e['y']}"
    eff_variant = str(e.get('variant') or ctx.get('variant') or 'silhouette').strip().lower()
    if eff_variant in ('tile', 'card', 'badge', 'iso'):
        return render_node_variant(
            e, eff_variant, ctx,
            default_label=def_label,
            default_icon=def_icon,
            provider=prov,
            glyph=glyph,
            pid=pid,
        )
    x, y = float(e['x']), float(e['y'])
    w = float(e.get('w', 98 if prov == 'gcp' else 92))
    h = float(e.get('h', 86))
    c = e.get('color', 'ink')
    fill = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    out: list[dict] = []

    # 1. Outer provider-native silhouette frame
    if prov == 'gcp':
        # Flat-top Google Cloud Hexagon + subtle upper-left facet highlight
        pts = _hex_points(x, y, w, h)
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
        # Inner signature GCP facet line along top edge
        out.append({'t': 'line', 'id': f'{pid}~gly~gcpbar',
                    'points': [[round(x + w * 0.27, 2), round(y + 5.5, 2)],
                               [round(x + w * 0.73, 2), round(y + 5.5, 2)]],
                    'color': c, 'weight': 1.4, 'opacity': 65, '_no_accent': True})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h, 'shape': 'ellipse'})
        gx, gy, gw, gh = x + w * 0.22, y + h * 0.18, w * 0.56, h * 0.64
        out.extend(_draw_service_glyph(pid, glyph, gx, gy, gw, gh, c))

    elif prov == 'azure':
        # Signature Fluent asymmetric chamfered frame + top-right bevel accent
        pts = _azure_chamfer_points(x, y, w, h)
        out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
        k1 = min(w, h) * 0.24
        out.append({'t': 'line', 'id': f'{pid}~gly~azbev',
                    'points': [[round(x + w - k1 - 4, 2), round(y + 5, 2)],
                               [round(x + w - 5, 2), round(y + k1 + 4, 2)]],
                    'color': c, 'weight': 1.4, 'opacity': 65, '_no_accent': True})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
        gx, gy, gw, gh = x + w * 0.17, y + h * 0.16, w * 0.66, h * 0.68
        out.extend(_draw_service_glyph(pid, glyph, gx, gy, gw, gh, c))

    else:
        # AWS visual idioms: iconic service silhouettes for flagship services, rounded-square icon tile for others
        if sil_kind == 'bucket':
            # Iconic AWS S3 bucket + curved bail handle arching above the rim
            ey = min(18.0, h * 0.24)
            handle_top = y + 2
            rim_y = y + h * 0.18
            bh_body = h - (rim_y - y)
            out.append({'t': 'line', 'id': f'{pid}~gly~bail',
                        'points': [[round(x + w * 0.18, 2), round(rim_y + ey * 0.4, 2)],
                                   [round(x + w * 0.50, 2), round(handle_top, 2)],
                                   [round(x + w * 0.82, 2), round(rim_y + ey * 0.4, 2)]],
                        'smooth': True, 'color': c, 'weight': wt, '_no_accent': True})
            bpts = [
                [round(x + w * 0.08, 2), round(rim_y + ey * 0.5, 2)],
                [round(x + w * 0.92, 2), round(rim_y + ey * 0.5, 2)],
                [round(x + w * 0.80, 2), round(y + h, 2)],
                [round(x + w * 0.20, 2), round(y + h, 2)],
            ]
            out.append({'t': 'line', 'id': f'{pid}~body', 'points': bpts, 'closed': True, 'smooth': False,
                        'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~rim', 'x': round(x + w * 0.08, 2), 'y': round(rim_y, 2),
                        'w': round(w * 0.84, 2), 'h': round(ey, 2), 'color': c, 'fill': 'soft', 'weight': wt, '_no_accent': True})
            out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})

        elif sil_kind == 'chip':
            # Iconic AWS EC2 CPU chip with 12 external pins
            pin = min(w, h) * 0.12
            bx, by, bw, bh = x + pin, y + pin, w - 2 * pin, h - 2 * pin
            out.append({'t': 'box', 'id': f'{pid}~body', 'x': round(bx, 2), 'y': round(by, 2),
                        'w': round(bw, 2), 'h': round(bh, 2), 'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
            for i, frac in enumerate((0.25, 0.50, 0.75)):
                px = bx + bw * frac
                py = by + bh * frac
                out.append({'t': 'line', 'id': f'{pid}~gly~pt{i}', 'points': [[round(px, 2), round(y, 2)], [round(px, 2), round(by, 2)]], 'color': c, 'weight': 1.6, '_no_accent': True})
                out.append({'t': 'line', 'id': f'{pid}~gly~pb{i}', 'points': [[round(px, 2), round(by + bh, 2)], [round(px, 2), round(y + h, 2)]], 'color': c, 'weight': 1.6, '_no_accent': True})
                out.append({'t': 'line', 'id': f'{pid}~gly~pl{i}', 'points': [[round(x, 2), round(py, 2)], [round(bx, 2), round(py, 2)]], 'color': c, 'weight': 1.6, '_no_accent': True})
                out.append({'t': 'line', 'id': f'{pid}~gly~pr{i}', 'points': [[round(bx + bw, 2), round(py, 2)], [round(x + w, 2), round(py, 2)]], 'color': c, 'weight': 1.6, '_no_accent': True})
            sf = _vc()._safe_fill(c, 'orange')
            out.append({'t': 'box', 'id': f'{pid}~gly~die', 'x': round(bx + bw * 0.24, 2), 'y': round(by + bh * 0.24, 2),
                        'w': round(bw * 0.52, 2), 'h': round(bh * 0.52, 2), 'color': c, 'fill': 'soft', 'weight': 1.5, 'sharp': True, '_no_accent': True})
            out.append({'t': 'box', 'id': f'{pid}~gly~core', 'x': round(bx + bw * 0.38, 2), 'y': round(by + bh * 0.38, 2),
                        'w': round(bw * 0.24, 2), 'h': round(bh * 0.24, 2), 'color': c, 'fill': sf, 'weight': 1.2, 'sharp': True, '_no_accent': True})
            out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})

        elif sil_kind == 'octagon':
            # Iconic AWS Lambda chamfered octagon + bold λ
            pts = _octagon_points(x, y, w, h, 0.22)
            out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                        'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
            out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
            out.extend(_draw_service_glyph(pid, glyph, x + w * 0.16, y + h * 0.16, w * 0.68, h * 0.68, c))

        elif sil_kind == 'cylinder':
            # Iconic AWS Database cylinder + service-specific inner mark (RDS arrows / Aurora halo / DynamoDB bolt / etc.)
            ey = min(20.0, h * 0.25)
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~bot', 'x': x, 'y': round(y + h - ey, 2),
                        'w': w, 'h': round(ey, 2), 'color': c, 'fill': fill, 'weight': wt, '_no_accent': True})
            out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': round(y + ey * 0.5, 2),
                        'w': w, 'h': round(h - ey, 2), 'ghost': True, 'fill': fill, '_no_accent': True})
            out.append({'t': 'line', 'id': f'{pid}~gly~l', 'points': [[x, round(y + ey * 0.5, 2)], [x, round(y + h - ey * 0.5, 2)]], 'color': c, 'weight': wt, '_no_accent': True})
            out.append({'t': 'line', 'id': f'{pid}~gly~r', 'points': [[x + w, round(y + ey * 0.5, 2)], [x + w, round(y + h - ey * 0.5, 2)]], 'color': c, 'weight': wt, '_no_accent': True})
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~top', 'x': x, 'y': y,
                        'w': w, 'h': round(ey, 2), 'color': c, 'fill': fill, 'weight': wt, '_no_accent': True})
            out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
            out.extend(_draw_service_glyph(pid, glyph, x + w * 0.15, y + ey * 1.02, w * 0.70, h - ey * 1.38, c))

        elif sil_kind == 'shield':
            # Iconic AWS WAF / Shield / GuardDuty heraldic shield
            pts = _shield_points(x, y, w, h)
            out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                        'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
            out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
            out.extend(_draw_service_glyph(pid, glyph, x + w * 0.18, y + h * 0.18, w * 0.64, h * 0.58, c))

        elif sil_kind == 'queue':
            # Iconic AWS SQS / MQ open-ended horizontal FIFO rail channel + 3 message slots
            qh = min(h * 0.68, 56.0)
            qy = y + (h - qh) * 0.5
            out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': round(qy, 2), 'w': w, 'h': round(qh, 2),
                        'ghost': True, 'fill': fill, '_no_accent': True})
            out.append({'t': 'line', 'id': f'{pid}~gly~qt', 'points': [[x, round(qy, 2)], [x + w, round(qy, 2)]], 'color': c, 'weight': wt, 'dashed': dashed, '_no_accent': True})
            out.append({'t': 'line', 'id': f'{pid}~gly~qb', 'points': [[x, round(qy + qh, 2)], [x + w, round(qy + qh, 2)]], 'color': c, 'weight': wt, 'dashed': dashed, '_no_accent': True})
            sf = _vc()._safe_fill(c, 'magenta')
            sw = (w - 20) / 3.4
            for i in range(3):
                sx = x + 10 + i * (sw + 5)
                out.append({'t': 'box', 'id': f'{pid}~gly~qm{i}', 'x': round(sx, 2), 'y': round(qy + 8, 2),
                            'w': round(sw, 2), 'h': round(qh - 16, 2), 'color': c, 'fill': sf if i == 2 else 'soft',
                            'weight': 1.4, 'sharp': True, '_no_accent': True})
            out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': round(qy, 2), 'w': w, 'h': round(qh, 2)})

        elif sil_kind == 'pipe':
            # Iconic AWS Kinesis / MSK horizontal event stream tube + 3 flow waves
            ph = min(h * 0.68, 56.0)
            py = y + (h - ph) * 0.5
            ex = min(14.0, w * 0.16)
            out.append({'t': 'box', 'id': f'{pid}~body', 'x': round(x + ex * 0.5, 2), 'y': round(py, 2),
                        'w': round(w - ex, 2), 'h': round(ph, 2), 'ghost': True, 'fill': fill, '_no_accent': True})
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~pl', 'x': x, 'y': round(py, 2), 'w': round(ex, 2), 'h': round(ph, 2),
                        'color': c, 'fill': fill, 'weight': wt, '_no_accent': True})
            out.append({'t': 'line', 'id': f'{pid}~gly~pt', 'points': [[round(x + ex * 0.5, 2), round(py, 2)], [round(x + w - ex * 0.5, 2), round(py, 2)]], 'color': c, 'weight': wt, '_no_accent': True})
            out.append({'t': 'line', 'id': f'{pid}~gly~pb', 'points': [[round(x + ex * 0.5, 2), round(py + ph, 2)], [round(x + w - ex * 0.5, 2), round(py + ph, 2)]], 'color': c, 'weight': wt, '_no_accent': True})
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~pr', 'x': round(x + w - ex, 2), 'y': round(py, 2), 'w': round(ex, 2), 'h': round(ph, 2),
                        'color': c, 'fill': 'soft', 'weight': wt, '_no_accent': True})
            out.extend(_draw_service_glyph(pid, 'waves-stream', x + ex, py + 4, w - ex * 2, ph - 8, c))
            out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': round(py, 2), 'w': w, 'h': round(ph, 2)})

        else:
            # AWS rounded-square icon tile + subtle AWS corner tick
            out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                        'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
            # Small subtle top-left corner accent bar distinguishing AWS square tiles
            out.append({'t': 'line', 'id': f'{pid}~gly~awstk',
                        'points': [[round(x + 9, 2), round(y + 6, 2)], [round(x + 24, 2), round(y + 6, 2)]],
                        'color': c, 'weight': 2.0, 'opacity': 65, '_no_accent': True})
            out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
            out.extend(_draw_service_glyph(pid, glyph, x + w * 0.16, y + h * 0.16, w * 0.68, h * 0.68, c))

    # 2. Optional corner brand SVG badge (when iconStyle != 'none' and badgePos != 'none')
    eff_icon = e.get('icon') if 'icon' in e else (e.get('logo') if 'logo' in e else def_icon)
    bpos = str(e.get('badgePos') or 'corner').strip().lower()
    if eff_icon and bpos != 'none' and e.get('iconStyle', ctx.get('icon_style', 'brand')) != 'none':
        d = min(26, max(20, round(min(w, h) * 0.28)))
        if bpos in ('top-right', 'tr'):
            bx = x + w - 2 if prov != 'gcp' else x + w * 0.85
            by = y + 2 if sil_kind not in ('queue', 'pipe') else y + h * 0.20
        else:
            bx = x + w - 1 if prov != 'gcp' else x + w * 0.86
            by = y + h - 1 if sil_kind not in ('queue', 'pipe') else y + h * 0.80
        e_ic = dict(e, icon=eff_icon)
        out.extend(_vc()._place_badge(e_ic, pid, bx, by, d, c, ctx))

    # 3. Clean below-label (+ optional subtitle), adjusting anchor `padB` so layout never clips
    label = e.get('text', def_label)
    sub = e.get('sub')
    if label or sub:
        sz = e.get('size', 15)
        body_bottom = y + h
        for item in out:
            if item.get('t') == 'anchor' and item.get('id') == pid:
                body_bottom = item['y'] + item['h']
                anc_ref = item
                break
        else:
            anc_ref = None
        ly = body_bottom + 7
        total_pad = 7
        if label:
            lh = round((str(label).count('\n') + 1) * sz * 1.35)
            out.append({'t': 'text', 'id': f'{pid}~lab', 'x': round(x + w * 0.5, 2), 'y': round(ly, 2),
                        'align': 'center', 'text': str(label), 'size': sz,
                        'color': e.get('textColor', 'ink')})
            ly += lh + 2
            total_pad += lh + 2
        if sub:
            ssz = max(12, sz - 2)
            sh = round((str(sub).count('\n') + 1) * ssz * 1.35)
            out.append({'t': 'text', 'id': f'{pid}~sub', 'x': round(x + w * 0.5, 2), 'y': round(ly, 2),
                        'align': 'center', 'text': str(sub), 'size': ssz,
                        'color': e.get('subColor', 'muted')})
            total_pad += sh + 2
        if anc_ref is not None:
            anc_ref['padB'] = total_pad

    return out


def cloud_presets_table() -> dict[str, tuple]:
    """Build the `PRESETS`-compatible dict for all 170 AWS/GCP/Azure `cloudsvc` presets."""
    group_names = {
        'aws': 'AWS Cloud Services',
        'gcp': 'GCP Cloud Services',
        'azure': 'Azure Cloud Services',
    }
    table: dict[str, tuple] = {}
    for key, (prov, cat, _glyph, label, icon_key, sil_kind) in CLOUD_SERVICES.items():
        dw = 98 if prov == 'gcp' else (118 if sil_kind in ('queue', 'pipe') else 92)
        dh = 86
        defaults = {
            'provider': prov,
            'service': key,
            'category': cat,
            'icon': icon_key,
        }
        table[key] = ('cloudsvc', dw, dh, label, defaults, group_names[prov])
    return table


def cloud_preset_meta(key: str) -> tuple[str, str, str] | None:
    """Return `(provider, category, default_color)` for a cloud preset key, or None."""
    entry = CLOUD_SERVICES.get(str(key or '').strip().lower())
    if entry is None:
        return None
    prov, cat = entry[0], entry[1]
    return prov, cat, CATEGORY_DEFAULT_COLOR.get(cat, 'l4')


# ───────────────────────── Node Display Variants (Phase P9C) ─────────────────────────
def _place_hero_icon(
    pid: str,
    icon_name: str | None,
    cx: float,
    cy: float,
    d: float,
    color: str,
    e: dict,
    ctx: dict,
    *,
    glyph: str | None = None,
    framed_circle: bool = False,
) -> list[dict]:
    """Place a crisp hero brand SVG logo (or vector/service glyph fallback) centered at `(cx, cy)`."""
    style = e.get('iconStyle', ctx.get('icon_style', 'brand'))
    if icon_name and style != 'none':
        res = _vc()._giai_icon(icon_name, style, ctx.get('nap_icon'), ctx.get('engine_icons'))
        if res is not None:
            if res['mode'] == 'brand':
                pad_d = d * (0.68 if framed_circle else 0.88)
                w0, h0 = max(res['w'], 1), max(res['h'], 1)
                sc = min(pad_d / w0, pad_d / h0)
                iw, ih = round(w0 * sc, 2), round(h0 * sc, 2)
                fid = 'lg-' + re.sub(r'[^a-z0-9_-]+', '-', res['key'].lower()).strip('-')
                out = []
                if framed_circle:
                    out.append({'t': 'ellipse', 'id': f'{pid}~ico~bg',
                                'x': round(cx - d / 2, 2), 'y': round(cy - d / 2, 2), 'w': round(d, 2), 'h': round(d, 2),
                                'color': 'line', 'fill': 'lit-light', 'weight': 1, 'rough': 0, '_no_accent': True})
                out.append({'t': 'image', 'id': f'{pid}~ico~img',
                            'x': round(cx - iw / 2, 2), 'y': round(cy - ih / 2, 2),
                            'w': iw, 'h': ih, 'fileId': fid, 'dataURL': res['dataURL']})
                return out
            raw, _, _ = _vc()._scale_vector_icon(
                res['elements'], cx - d * 0.42, cy - d * 0.42, d * 0.84, d * 0.84,
                color, 'soft', ctx['mau'], ctx['nen'],
            )
            return [{'t': 'raw', 'elements': raw}]
    if glyph:
        return _draw_service_glyph(pid, glyph, cx - d * 0.5, cy - d * 0.5, d, d, color)
    return []


# Drawing for a component whose product has no line icon and no colored logo: by preset type and kind, then by type.
# `glyph:` names are drawn by `_draw_service_glyph`, the rest are icons of `assets/icons.json`.
_FAMILY_ICONS: dict[tuple[str, str | None], str] = {
    ('ai', None): 'glyph:sparkle-ai', ('ai', 'llm'): 'model', ('ai', 'embed'): 'glyph:col-grid', ('ai', 'guardrail'): 'firewall',
    ('ai', 'chunker'): 'glyph:doc-stack', ('ai', 'eval'): 'glyph:checklist', ('ai', 'mcp'): 'glyph:chain-link',
    ('ai', 'tensor'): 'glyph:cube-reg',
    ('bucket', None): 'aws-s3', ('cache', None): 'glyph:ram-bolt', ('person', None): 'user', ('pipe', None): 'glyph:waves-stream',
    ('bus', None): 'glyph:bus-rail', ('bus', 'ipc'): 'glyph:spanner-ring', ('bus', 'socket'): 'glyph:signal-waves',
    ('cloud', None): 'cloud', ('cloud', 'cdn'): 'glyph:globe-cdn',
    ('cluster', None): 'glyph:containers', ('cluster', 'controlplane'): 'glyph:k8s-wheel',
    ('db', None): 'database', ('db', 'search'): 'glyph:lens-bars', ('db', 'ts'): 'glyph:lens-wave', ('db', 'disk'): 'glyph:vol-disc',
    ('db', 'vector'): 'glyph:neural-dia',
    ('eip', None): 'glyph:funnel-etl', ('eip', 'aggregator'): 'glyph:lens-rings', ('eip', 'router'): 'glyph:lb-fan',
    ('eip', 'splitter'): 'glyph:nat-split', ('eip', 'webhook'): 'glyph:chain-link', ('eip', 'wiretap'): 'glyph:shield-eye',
    ('gateway', None): 'aws-api-gateway', ('gateway', 'auth'): 'key', ('gateway', 'breaker'): 'error', ('gateway', 'dns'): 'internet',
    ('gateway', 'lb'): 'glyph:lb-fan', ('gateway', 'mesh'): 'glyph:pubsub-star', ('gateway', 'ratelimit'): 'glyph:gauge-dial',
    ('gateway', 'waf'): 'net-firewall',
    ('lake', None): 'glyph:grid-blob', ('lake', 'bi'): 'bar-chart', ('lake', 'featurestore'): 'glyph:col-grid', ('lake', 'lakehouse'): 'home',
    ('ledger', None): 'glyph:chain-link', ('ledger', 'merkle'): 'glyph:workflow', ('ledger', 'wal'): 'glyph:audit-scroll',
    ('monitor', None): 'bar-chart', ('monitor', 'alert'): 'glyph:megaphone', ('monitor', 'logs'): 'glyph:audit-scroll',
    ('monitor', 'trace'): 'glyph:trace-bars',
    ('net', None): 'net-router', ('net', 'firewall'): 'net-firewall', ('net', 'nat'): 'glyph:nat-split', ('net', 'switch'): 'net-switch',
    ('net', 'satellite'): 'glyph:signal-waves', ('net', 'vpn'): 'glyph:tunnel-link',
    ('queue', None): 'glyph:bus-rail', ('queue', 'dlq'): 'cancel',
    ('rack', None): 'server', ('rack', 'gpu'): 'glyph:cpu', ('rack', 'vm'): 'glyph:vm-cube', ('rack', 'bastion'): 'glyph:key-lock',
    ('repo', None): 'glyph:db-graph', ('repo', 'pipeline'): 'glyph:pipeline', ('repo', 'registry'): 'glyph:cube-reg',
    ('repo', 'flag'): 'glyph:checklist',
    ('service', None): 'glyph:braces-fn', ('service', 'cron'): 'timer', ('service', 'etl'): 'glyph:funnel-etl', ('service', 'fn'): 'glyph:lambda',
    ('service', 'lock'): 'glyph:key-lock', ('service', 'tool'): 'settings', ('service', 'worker'): 'settings',
    ('service', 'cdc'): 'glyph:waves-stream',
    ('window', None): 'internet', ('window', 'desktop'): 'net-client', ('window', 'laptop'): 'host', ('window', 'mobile'): 'device',
    ('window', 'tablet'): 'device', ('window', 'iot'): 'glyph:signal-waves', ('window', 'terminal'): 'glyph:chevron-run',
}


def _tile_icon(pid: str, icon: str | None, cx: float, cy: float, d: float, c: str, style: str, ctx: dict, *,
               glyph: str | None, family: tuple[str, str | None], own_icon: bool) -> list[dict]:
    """The icon of a hatched tile, always in color.

    `vector` draws it in the tile's hue: the product's drawing, else the one of its kind. `brand` shows the real logo,
    unless the dark theme would swallow it. An icon the catalog does not know keeps its logo in both.
    """
    nap = ctx.get('nap_icon')
    vc = _vc()
    known = vc.resolve_preset(icon)[1] if own_icon else None
    line = vc._giai_icon(icon, 'vector', nap)
    if line and line['key'] == 'gateway':       # a bare diamond says less than the drawing of the kind
        line = None
    logo = vc._giai_icon(icon, 'brand', None, ctx.get('engine_icons'))
    if logo and (style == 'brand' or (own_icon and not known and not line)) and not vc.logo_vanishes(logo):
        sc = d * .74 / max(logo['w'], logo['h'], 1)
        iw, ih = round(logo['w'] * sc, 2), round(logo['h'] * sc, 2)
        fid = 'lg-' + re.sub(r'[^a-z0-9_-]+', '-', logo['key'].lower()).strip('-')
        return [{'t': 'image', 'id': f'{pid}~ico~img', 'x': round(cx - iw / 2, 2), 'y': round(cy - ih / 2, 2),
                 'w': iw, 'h': ih, 'fileId': fid, 'dataURL': logo['dataURL']}]
    if known:
        glyph, family = None, (known[0], known[4].get('kind'))
    if not line and not glyph:
        name = _FAMILY_ICONS.get(family) or _FAMILY_ICONS.get((family[0], None), 'glyph:cpu')
        if name.startswith('glyph:'):
            glyph = name.removeprefix('glyph:')
        else:
            line = vc._giai_icon(name, 'vector', nap)
    if line:
        raw, _, _ = vc._scale_vector_icon(vc.unframed_icon(line), cx - d * .36, cy - d * .36, d * .72, d * .72,
                                          c, vc._safe_fill(c, 'soft'), ctx['mau'], ctx['nen'])
        return [{'t': 'raw', 'elements': raw}]
    return [{**g, 'fillStyle': 'solid'} if g.get('fill') else g
            for g in _draw_service_glyph(pid, glyph or 'cpu', cx - d * .5, cy - d * .5, d, d, c)]


def _hatch_tile(e: dict, ctx: dict, *, pid: str, label: str, icon: str | None, glyph: str | None,
                family: tuple[str, str | None], own_icon: bool) -> list[dict]:
    """Square tile of surface `hatch`: cross-hatched in its own hue, outline and icon in the same hue, name below."""
    x, y = float(e['x']), float(e['y'])
    w, h = float(e.get('w', 64)), float(e.get('h', 64))
    c = e.get('color', 'l4')
    tint = _vc()._safe_fill(c, 'soft')
    style = e.get('iconStyle', ctx.get('icon_style', 'vector'))
    solid = e.get('fillStyle') == 'solid'
    box = {'t': 'box', 'x': x, 'y': y, 'w': w, 'h': h, 'sharp': True, 'color': c}
    out: list[dict] = []
    if not solid:
        out.append({**box, 'id': f'{pid}~gly~hatch', 'fill': tint, 'fillStyle': e.get('fillStyle', 'cross-hatch'),
                    'weight': 1.25, 'opacity': 42, '_hatch': 'tile', '_no_accent': True})
    out.append({**box, 'id': f'{pid}~body', 'weight': e.get('weight', 2), 'dashed': e.get('dashed'),
                **({'fill': e.get('fill', tint), 'fillStyle': 'solid'} if solid else {})})
    anc = {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}
    out.append(anc)
    if style != 'none':
        out += _tile_icon(pid, icon, x + w / 2, y + h / 2, min(w, h), c, style, ctx,
                          glyph=glyph, family=family, own_icon=own_icon)
    size, pad, names = e.get('size', 16), 7, []
    for part, txt, sz, col in (('lab', label, size, e.get('textColor', 'ink')),
                               ('sub', e.get('sub'), max(12, size - 3), e.get('subColor', 'muted'))):
        if txt:
            names.append({'t': 'text', 'id': f'{pid}~{part}', 'x': round(x + w / 2, 2), 'y': round(y + h + pad, 2),
                          'align': 'center', 'text': str(txt), 'size': sz, 'color': col})
            pad += round((str(txt).count('\n') + 1) * sz * 1.35) + 2
    above = e.get('labelPos') == 'above'
    for name in names if above else ():
        name['y'] = round(name['y'] - h - pad - 5, 2)       # the same block, moved over the tile
    anc['_hatch_name'] = 'padT' if above else 'padB'
    anc[anc['_hatch_name']] = pad if names else 0
    return out + names


def clear_tile_tags(kids: list[dict], tags: list[dict]) -> None:
    """Keep the name of a hatched tile, and the arrows that reach it, clear of its tags."""
    anc = next((c for c in kids if '_hatch_name' in c), None)
    if anc is None or not tags:
        return
    over = {'padT': anc['y'] - min(t['y'] for t in tags), 'padB': max(t['y'] + t['h'] for t in tags) - anc['y'] - anc['h']}
    for side, sign in (('padT', -1), ('padB', 1)):
        gap = max(0, over[side])
        anc[side] = anc.get(side, 0) + gap
        for c in kids if side == anc['_hatch_name'] else ():
            if str(c.get('id')).endswith(('~lab', '~sub')):
                c['y'] = round(c['y'] + sign * gap, 2)


def render_node_variant(
    e: dict,
    variant: str,
    ctx: dict,
    *,
    default_label: str = '',
    default_icon: str | None = None,
    provider: str | None = None,
    glyph: str | None = None,
    pid: str | None = None,
    family: tuple[str, str | None] = ('service', None),
) -> list[dict]:
    """Render any `node` or `cloudsvc` in a modern display variant (`tile`, `card`, `badge`, `iso`)."""
    pid = pid or e.get('id') or f"node@{e.get('x', 0)},{e.get('y', 0)}"
    x, y = float(e['x']), float(e['y'])
    c = e.get('color', 'ink')
    fill = e.get('fill', 'soft')
    wt = e.get('weight', 2)
    dashed = e.get('dashed')
    label = e.get('text', default_label)
    sub = e.get('sub')
    eff_icon = e.get('icon') if 'icon' in e else (e.get('logo') if 'logo' in e else default_icon)
    sf = _vc()._safe_fill(c, 'l4')
    out: list[dict] = []

    if variant == 'tile' and str(e.get('surface') or ctx.get('surface')) == 'hatch':
        return _hatch_tile(e, ctx, pid=pid, label=label, icon=eff_icon, glyph=glyph, family=family,
                           own_icon=bool(eff_icon) and eff_icon != default_icon)

    if variant == 'tile':
        # Cloud Architecture Hero Tile (provider-framed square/hex/chamfer + centered 44px icon + below label)
        w = float(e.get('w', 96))
        h = float(e.get('h', 90 if provider == 'gcp' else 92))
        if provider == 'gcp':
            pts = _hex_points(x, y, w, h)
            out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                        'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
        elif provider == 'azure':
            pts = _azure_chamfer_points(x, y, w, h)
            out.append({'t': 'line', 'id': f'{pid}~body', 'points': pts, 'closed': True, 'smooth': False,
                        'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
        else:
            out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                        'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
        anc = {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}
        if provider == 'gcp':
            anc['shape'] = 'ellipse'
        out.append(anc)
        icon_d = min(w, h) * 0.56
        in_line = e.get('iconStyle', ctx.get('icon_style')) == 'vector'
        out.extend(_place_hero_icon(pid, eff_icon, x + w * 0.5, y + h * 0.5, icon_d, c, e, ctx,
                                    glyph=glyph or (None if in_line else 'cpu'), framed_circle=True)
                   or (_tile_icon(pid, None, x + w * 0.5, y + h * 0.5, icon_d, c, 'vector', ctx,
                                  glyph=None, family=family, own_icon=False) if in_line else []))
        if label or sub:
            sz = e.get('size', 15)
            ly = y + h + 7
            total_pad = 7
            if label:
                lh = round((str(label).count('\n') + 1) * sz * 1.35)
                out.append({'t': 'text', 'id': f'{pid}~lab', 'x': round(x + w * 0.5, 2), 'y': round(ly, 2),
                            'align': 'center', 'text': str(label), 'size': sz,
                            'color': e.get('textColor', 'ink')})
                ly += lh + 2
                total_pad += lh + 2
            if sub:
                ssz = max(12, sz - 2)
                sh = round((str(sub).count('\n') + 1) * ssz * 1.35)
                out.append({'t': 'text', 'id': f'{pid}~sub', 'x': round(x + w * 0.5, 2), 'y': round(ly, 2),
                            'align': 'center', 'text': str(sub), 'size': ssz,
                            'color': e.get('subColor', 'muted')})
                total_pad += sh + 2
            anc['padB'] = total_pad
        return out

    if variant == 'card':
        # Horizontal Architecture Spec Card: 5px left stripe + icon + title + sub + optional metrics strip & tech pills
        sz = e.get('size', 16)
        raw_metrics = e.get('metrics')
        metrics_list: list[tuple[str, str, str | None]] = []
        if isinstance(raw_metrics, dict):
            for mk, mv in raw_metrics.items():
                metrics_list.append((str(mk), str(mv), None))
        elif isinstance(raw_metrics, list):
            for item in raw_metrics:
                if isinstance(item, dict):
                    ml = str(item.get('label') or item.get('k') or item.get('name') or '')
                    mv = str(item.get('value') or item.get('v') or '')
                    mc = item.get('color')
                    if ml or mv:
                        metrics_list.append((ml, mv, mc))
                elif isinstance(item, (list, tuple)) and len(item) >= 2:
                    metrics_list.append((str(item[0]), str(item[1]), str(item[2]) if len(item) >= 3 else None))
        raw_tech = e.get('tech')
        tech_list = [str(t).strip() for t in (raw_tech if isinstance(raw_tech, list) else ([raw_tech] if isinstance(raw_tech, str) and raw_tech.strip() else [])) if str(t).strip()]

        est_txt = ctx['rong_chu'](str(label or ''), sz)
        est_sub = ctx['rong_chu'](str(sub or ''), max(12, sz - 3)) if sub else 0
        metrics_min_w = (len(metrics_list) * 66.0 + 24.0) if metrics_list else 0.0
        tech_min_w = (sum(ctx['rong_chu'](t, 12) * 1.30 + 26.0 for t in tech_list[:4]) + 32.0) if tech_list else 0.0
        min_w = max(196.0, max(est_txt, est_sub) + 86.0, metrics_min_w, min(tech_min_w, 320.0))
        w = float(e.get('w', round(min_w)))
        head_h = 68.0 if sub else 56.0
        metrics_h = 44.0 if metrics_list else 0.0
        tech_rows: list[list[tuple[str, float]]] = []
        if tech_list:
            row_cur: list[tuple[str, float]] = []
            rx_avail = max(84.0, w - 32.0)
            rx_used = 0.0
            for t_lbl in tech_list:
                pw_t = round(max(48.0, ctx['rong_chu'](t_lbl, 12) * 1.30 + 26.0), 1)
                if row_cur and rx_used + pw_t + 6.0 > rx_avail:
                    tech_rows.append(row_cur)
                    row_cur = [(t_lbl, pw_t)]
                    rx_used = pw_t
                else:
                    row_cur.append((t_lbl, pw_t))
                    rx_used += (6.0 if len(row_cur) > 1 else 0.0) + pw_t
            if row_cur:
                tech_rows.append(row_cur)
        tech_h = (len(tech_rows) * 34.0 + 10.0) if tech_rows else 0.0
        auto_h = head_h + metrics_h + tech_h
        h = max(float(e.get('h', auto_h)), auto_h)

        out.append({'t': 'box', 'id': f'{pid}~body', 'x': x, 'y': y, 'w': w, 'h': h,
                    'color': c, 'fill': fill, 'weight': max(1.5, wt * 0.85), 'dashed': dashed})
        # 5px colored left accent bar nestled cleanly inside rounded corners
        out.append({'t': 'box', 'id': f'{pid}~gly~stripe', 'x': round(x + 5, 2), 'y': round(y + 10, 2),
                    'w': 5, 'h': round(max(12.0, h - 20), 2), 'sharp': False, 'rough': 0,
                    'color': c, 'fill': sf, 'weight': 1, '_no_accent': True})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
        has_ic = bool(eff_icon or glyph) and e.get('iconStyle', ctx.get('icon_style', 'brand')) != 'none'
        tx = x + 16
        if has_ic:
            ic_d = min(32.0, head_h * 0.56)
            out.extend(_place_hero_icon(pid, eff_icon, x + 14 + ic_d * 0.5, y + head_h * 0.5, ic_d, c, e, ctx,
                                        glyph=glyph, framed_circle=True))
            tx = x + 18 + ic_d + 8
        tw = max(40.0, x + w - tx - 14)
        tc = e.get('textColor') or ctx['mau_nhan']({'color': 'ink', 'fill': fill})
        if label and sub:
            out.append(ctx['khung']({'x': round(tx, 2), 'y': round(y + 6, 2), 'w': round(tw, 2),
                                     'h': round(head_h * 0.50, 2), 'text': str(label), 'size': sz,
                                     'color': tc, 'align': 'left', 'valign': 'middle', '_ve_fw': '600'}))
            out.append(ctx['khung']({'x': round(tx, 2), 'y': round(y + head_h * 0.52, 2), 'w': round(tw, 2),
                                     'h': round(head_h * 0.40, 2), 'text': str(sub), 'size': max(12, sz - 3),
                                     'color': e.get('subColor', 'muted'), 'align': 'left', 'valign': 'middle'}))
        elif label:
            out.append(ctx['khung']({'x': round(tx, 2), 'y': round(y + 4, 2), 'w': round(tw, 2),
                                     'h': round(head_h - 8, 2), 'text': str(label), 'size': sz,
                                     'color': tc, 'align': 'left', 'valign': 'middle', '_ve_fw': '600'}))

        cur_y = y + head_h
        if metrics_list:
            out.append({'t': 'line', 'id': f'{pid}~gly~mdiv',
                        'points': [[round(x + 14, 2), round(cur_y, 2)], [round(x + w - 12, 2), round(cur_y, 2)]],
                        'color': 'line', 'weight': 1, 'rough': 0, '_no_accent': True})
            col_w = (w - 26.0) / max(1, len(metrics_list))
            for mi, (ml, mv, mc) in enumerate(metrics_list):
                mx = x + 14.0 + mi * col_w
                if mi > 0:
                    out.append({'t': 'line', 'id': f'{pid}~gly~ms{mi}',
                                'points': [[round(mx, 2), round(cur_y + 6, 2)], [round(mx, 2), round(cur_y + metrics_h - 6, 2)]],
                                'color': 'line', 'weight': 1, 'rough': 0, 'opacity': 65, '_no_accent': True})
                out.append({'t': 'text', 'id': f'{pid}~met~l{mi}', 'x': round(mx + col_w * 0.5, 2),
                            'y': round(cur_y + 5, 2), 'text': ml, 'size': 12, 'color': 'muted',
                            'align': 'center', '_no_accent': True})
                out.append({'t': 'text', 'id': f'{pid}~met~v{mi}', 'x': round(mx + col_w * 0.5, 2),
                            'y': round(cur_y + 22, 2), 'text': mv, 'size': 13, 'color': mc or tc,
                            'align': 'center', 'mono': True, '_ve_fw': '600', '_ve_tab': True, '_no_accent': True})
            cur_y += metrics_h

        if tech_rows:
            ty_p = cur_y + 4.0
            for ri, trow in enumerate(tech_rows):
                px_p = x + 16.0
                for ti, (t_lbl, pw_t) in enumerate(trow):
                    out.append({'t': 'box', 'id': f'{pid}~gly~tech{ri}_{ti}',
                                'x': round(px_p, 2), 'y': round(ty_p, 2), 'w': pw_t, 'h': 28.0,
                                'color': 'line', 'fill': 'soft', 'weight': 1.0, 'rough': 0,
                                'text': t_lbl, 'size': 12, 'textColor': 'muted', '_no_accent': True})
                    px_p += pw_t + 6.0
                ty_p += 34.0
        return out

    if variant == 'badge':
        # Compact horizontal pill (icon + single-line label)
        sz = e.get('size', 14)
        txt = str(label or '').replace('\n', ' ')
        has_ic = bool(eff_icon or glyph) and e.get('iconStyle', ctx.get('icon_style', 'brand')) != 'none'
        ic_pad = 44.0 if has_ic else 16.0
        auto_w = max(124.0, ctx['rong_chu'](txt, sz) + ic_pad + 24.0)
        w = float(e.get('w', round(auto_w)))
        h = float(e.get('h', 36))
        # Stadium pill polygon (smoothly rounded capsule)
        rr = h * 0.5
        n_arc = 6
        pts = []
        for k in range(n_arc + 1):
            a = -math.pi / 2 + math.pi * k / n_arc
            pts.append([round(x + w - rr + rr * math.cos(a), 2), round(y + rr + rr * math.sin(a), 2)])
        for k in range(n_arc + 1):
            a = math.pi / 2 + math.pi * k / n_arc
            pts.append([round(x + rr + rr * math.cos(a), 2), round(y + rr + rr * math.sin(a), 2)])
        out.append({'t': 'line', 'id': f'{pid}~gly~body', 'points': pts, 'closed': True, 'smooth': False,
                    'color': c, 'fill': fill, 'weight': max(1.5, wt * 0.85), 'dashed': dashed})
        out.append({'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h})
        if has_ic:
            out.extend(_place_hero_icon(pid, eff_icon, x + rr + 2, y + h * 0.5, min(22.0, h * 0.66), c, e, ctx,
                                        glyph=glyph, framed_circle=True))
        tc = e.get('textColor') or ctx['mau_nhan']({'color': 'ink', 'fill': fill})
        tx = x + (rr + 14 if has_ic else 10)
        out.append(ctx['khung']({'x': round(tx, 2), 'y': round(y + 2, 2), 'w': round(max(40.0, x + w - tx - 10), 2),
                                 'h': round(h - 4, 2), 'text': txt, 'size': sz,
                                 'color': tc, 'align': 'left' if has_ic else 'center'}))
        return out

    # variant == 'iso': 2.5D Hand-Drawn Isometric Extruded Block (3 closed polygons, 100% Excalidraw-editable)
    w = float(e.get('w', 116))
    h = float(e.get('h', 84))
    cx = x + w * 0.5
    top_h = h * 0.52
    side_h = h - top_h
    cy_mid = y + top_h * 0.5
    # 3 faces with smooth 3-tone directional lighting (Top brightest, Left subtle glaze, Right deep shade)
    top_pts = [[cx, y], [x + w, cy_mid], [cx, y + top_h], [x, cy_mid]]
    left_pts = [[x, cy_mid], [cx, y + top_h], [cx, y + h], [x, cy_mid + side_h]]
    right_pts = [[cx, y + top_h], [x + w, cy_mid], [x + w, cy_mid + side_h], [cx, y + h]]
    l_rnd = [[round(px, 2), round(py, 2)] for px, py in left_pts]
    r_rnd = [[round(px, 2), round(py, 2)] for px, py in right_pts]
    t_rnd = [[round(px, 2), round(py, 2)] for px, py in top_pts]
    out.append({'t': 'line', 'id': f'{pid}~gly~isol', 'points': l_rnd,
                'closed': True, 'smooth': False, 'color': c, 'fill': fill, 'weight': wt, '_no_accent': True})
    out.append({'t': 'line', 'id': f'{pid}~gly~shadeL', 'points': l_rnd,
                'closed': True, 'smooth': False, 'ghost': True, 'fill': 'lit-dark', 'opacity': 10, 'rough': 0, '_no_accent': True})
    out.append({'t': 'line', 'id': f'{pid}~gly~isor', 'points': r_rnd,
                'closed': True, 'smooth': False, 'color': c, 'fill': fill, 'weight': wt, '_no_accent': True})
    out.append({'t': 'line', 'id': f'{pid}~gly~shadeR', 'points': r_rnd,
                'closed': True, 'smooth': False, 'ghost': True, 'fill': 'lit-dark', 'opacity': 24, 'rough': 0, '_no_accent': True})
    out.append({'t': 'line', 'id': f'{pid}~body', 'points': t_rnd,
                'closed': True, 'smooth': False, 'color': c, 'fill': fill, 'weight': wt, 'dashed': dashed})
    anc = {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}
    out.append(anc)
    if eff_icon or glyph:
        ic_d = min(w * 0.34, top_h * 0.72)
        out.extend(_place_hero_icon(pid, eff_icon, cx, cy_mid, ic_d, c, e, ctx, glyph=glyph, framed_circle=True))
    if label or sub:
        sz = e.get('size', 15)
        ly = y + h + 7
        total_pad = 7
        if label:
            lh = round((str(label).count('\n') + 1) * sz * 1.35)
            out.append({'t': 'text', 'id': f'{pid}~lab', 'x': round(cx, 2), 'y': round(ly, 2),
                        'align': 'center', 'text': str(label), 'size': sz,
                        'color': e.get('textColor', 'ink')})
            ly += lh + 2
            total_pad += lh + 2
        if sub:
            ssz = max(12, sz - 2)
            sh = round((str(sub).count('\n') + 1) * ssz * 1.35)
            out.append({'t': 'text', 'id': f'{pid}~sub', 'x': round(cx, 2), 'y': round(ly, 2),
                        'align': 'center', 'text': str(sub), 'size': ssz,
                        'color': e.get('subColor', 'muted')})
            total_pad += sh + 2
        anc['padB'] = total_pad
    return out
