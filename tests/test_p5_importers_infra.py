"""Comprehensive tests for Phase P5 Item #5: Real-World Infrastructure & Code Importers.

Covers:
  - Pure-Python hardened YAML parser (`parse_yaml_docs` / `parse_yaml`)
  - Kubernetes / Helm YAML importer (`import_k8s`, `--from k8s`)
  - GitHub Actions workflow importer (`import_gha`, `--from gha`)
  - Prisma schema importer (`import_prisma`, `--from prisma`)
  - OpenAPI 3.x / Swagger 2.0 importer (`import_openapi`, `--from openapi`, JSON & YAML)
  - Terraform importer (`import_terraform`, `--from terraform`, `show -json` & `.tf` HCL)
  - Unified `detect_format()`, `SUPPORTED_FORMATS`, `import_source(..., fmt="auto")`
  - Edge cases: malformed/empty inputs -> `ValueError`, huge OpenAPI capping, HCL comments
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ve  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_importers_infra as VII  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_schema as VS  # noqa: E402


def _assert_spec_valid_and_compiles(spec: dict) -> tuple[list, list]:
    """Assert strict schema validity (0 errors), full pure-Python `dung()`, and 0 `soat()` hard errors."""
    errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
    assert errs == [], f'schema errors: {errs}'
    ctx = ve.RenderContext.from_spec(spec)
    sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
    assert len(sk) > 0
    conv = VL._synth_conv(sk, raw)
    hard, nudges = VL.soat(
        conv, hinh, lint_arrows, goc, sk, spec.get('strategy'), spec_raw=spec['elements'], ctx=ctx
    )
    assert hard == [], f'lint hard errors: {hard}'
    return sk, nudges


# ═══════════════════════════ REALISTIC FIXTURES ═══════════════════════════

K8S_FIXTURE = """
---
apiVersion: v1
kind: Namespace
metadata:
  name: prod
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: shop-ingress
  namespace: prod
spec:
  rules:
    - host: api.shop.io
      http:
        paths:
          - path: /v1
            pathType: Prefix
            backend:
              service:
                name: api-svc
                port:
                  number: 80
---
apiVersion: v1
kind: Service
metadata:
  name: api-svc
  namespace: prod
spec:
  type: ClusterIP
  ports:
    - port: 80
      targetPort: 8080
  selector:
    app: shop-api
    tier: backend
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: shop-api
  namespace: prod
spec:
  replicas: 3
  template:
    metadata:
      labels:
        app: shop-api
        tier: backend
    spec:
      containers:
        - name: api
          image: ghcr.io/acme/fastapi-shop:1.4.2
          envFrom:
            - configMapRef:
                name: api-config
            - secretRef:
                name: db-creds
          env:
            - name: REDIS_URL
              valueFrom:
                configMapKeyRef:
                  name: api-config
                  key: redis_url
      volumes:
        - name: uploads
          persistentVolumeClaim:
            claimName: uploads-pvc
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: api-config
  namespace: prod
data:
  redis_url: "redis://cache:6379"
  log_level: "info"
---
apiVersion: v1
kind: Secret
metadata:
  name: db-creds
  namespace: prod
type: Opaque
data:
  DATABASE_URL: cG9zdGdyZXM6Ly8uLi4=
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: uploads-pvc
  namespace: prod
spec:
  storageClassName: gp3
  resources:
    requests:
      storage: 20Gi
---
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: shop-api-hpa
  namespace: prod
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: shop-api
  minReplicas: 2
  maxReplicas: 10
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: postgres
  namespace: data
spec:
  replicas: 2
  template:
    metadata:
      labels:
        app: postgres
    spec:
      containers:
        - name: pg
          image: postgres:16-alpine
      volumes:
        - name: pgdata
          persistentVolumeClaim:
            claimName: pg-pvc
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: pg-pvc
  namespace: data
spec:
  resources:
    requests:
      storage: 100Gi
---
apiVersion: batch/v1
kind: CronJob
metadata:
  name: nightly-backup
  namespace: data
spec:
  schedule: "0 2 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          containers:
            - name: backup
              image: postgres:16-alpine
---
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: log-collector
  namespace: data
spec:
  template:
    metadata:
      labels:
        app: fluentd
    spec:
      containers:
        - name: fluentd
          image: fluent/fluentd:v1.16
"""

GHA_FIXTURE = """
name: CI / CD Pipeline
on:
  push:
    branches: [main, release/*]
  pull_request:
    branches: [main]
  schedule:
    - cron: '0 3 * * 1'
  workflow_dispatch:

jobs:
  lint:
    name: Lint & Typecheck
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
      - name: Run ruff
        run: |
          # comment inside block scalar
          echo "--- not a doc separator"
          ruff check .

  test:
    name: Test Matrix
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        os: [ubuntu-latest, macos-14]
        python-version: ['3.11', '3.12']
    services:
      postgres:
        image: postgres:16
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
      - run: pytest -v

  build:
    name: Build Package
    needs: [lint, test]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/build-push-action@v5
      - uses: actions/upload-artifact@v4
        with:
          name: dist-bundle
          path: dist/

  deploy:
    name: Deploy Production
    needs: build
    runs-on: ubuntu-latest
    environment:
      name: production
      url: https://app.example.com
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: dist-bundle
      - uses: aws-actions/configure-aws-credentials@v4
      - run: ./scripts/deploy.sh
"""

PRISMA_FIXTURE = """
// E-commerce Prisma schema
datasource db {
  provider = "postgresql"
  url      = env("DATABASE_URL")
}

generator client {
  provider = "prisma-client-js"
}

enum Role {
  ADMIN
  MEMBER
  GUEST
}

/* Core account and profile (1:1) */
model User {
  id        Int       @id @default(autoincrement())
  email     String    @unique
  name      String?
  role      Role      @default(MEMBER)
  profile   Profile?
  posts     Post[]
  createdAt DateTime  @default(now())
}

model Profile {
  id     Int     @id @default(autoincrement())
  bio    String?
  userId Int     @unique
  user   User    @relation(fields: [userId], references: [id])
}

model Post {
  id        Int      @id @default(autoincrement())
  title     String
  published Boolean  @default(false)
  authorId  Int
  author    User     @relation(fields: [authorId], references: [id])
  tags      Tag[]
  comments  Comment[]
}

model Tag {
  id    Int    @id @default(autoincrement())
  slug  String @unique
  posts Post[]
}

model Comment {
  postId    Int
  seq       Int
  body      String
  post      Post   @relation(fields: [postId], references: [id])
  @@id([postId, seq])
}
"""

OPENAPI_YAML_FIXTURE = """
openapi: 3.0.3
info:
  title: Shop Platform API
  version: 2.1.0
servers:
  - url: https://api.shop.io/v2
components:
  securitySchemes:
    bearerAuth:
      type: http
      scheme: bearer
      bearerFormat: JWT
    apiKeyAuth:
      type: apiKey
      in: header
      name: X-API-Key
  schemas:
    User:
      type: object
      required: [id, email]
      properties:
        id:
          type: string
          format: uuid
        email:
          type: string
          format: email
        role:
          type: string
    Order:
      type: object
      required: [id, userId, total]
      properties:
        id:
          type: string
          format: uuid
        userId:
          type: string
        items:
          type: array
          items:
            $ref: '#/components/schemas/OrderItem'
        total:
          type: number
          format: float
    OrderItem:
      type: object
      properties:
        sku:
          type: string
        qty:
          type: integer
    Product:
      type: object
      properties:
        sku:
          type: string
        name:
          type: string
        price:
          type: number
paths:
  /users:
    get:
      tags: [Users]
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                type: array
                items:
                  $ref: '#/components/schemas/User'
    post:
      tags: [Users]
      requestBody:
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/User'
      responses:
        '201':
          description: created
  /users/{id}:
    get:
      tags: [Users]
      responses:
        '200':
          description: one user
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/User'
  /orders:
    get:
      tags: [Orders]
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Order'
    post:
      tags: [Orders]
      requestBody:
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/Order'
      responses:
        '201':
          description: created
  /products/{sku}:
    get:
      responses:
        '200':
          description: product detail
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Product'
"""

OPENAPI_JSON_FIXTURE = json.dumps({
    'openapi': '3.1.0',
    'info': {'title': 'Billing Service API', 'version': '1.0'},
    'servers': [{'url': 'https://billing.internal/v1'}],
    'components': {
        'securitySchemes': {
            'oauth': {'type': 'oauth2'},
        },
        'schemas': {
            'Invoice': {
                'type': 'object',
                'required': ['id', 'amount'],
                'properties': {
                    'id': {'type': 'string', 'format': 'uuid'},
                    'amount': {'type': 'number'},
                    'paid': {'type': 'boolean'},
                },
            },
            'Payment': {
                'type': 'object',
                'properties': {
                    'id': {'type': 'string'},
                    'invoiceId': {'type': 'string'},
                },
            },
        },
    },
    'paths': {
        '/invoices': {
            'get': {
                'tags': ['Invoices'],
                'responses': {
                    '200': {
                        'description': 'list',
                        'content': {'application/json': {'schema': {'$ref': '#/components/schemas/Invoice'}}},
                    }
                },
            },
            'post': {
                'tags': ['Invoices'],
                'requestBody': {'content': {'application/json': {'schema': {'$ref': '#/components/schemas/Invoice'}}}},
                'responses': {'201': {'description': 'created'}},
            },
        },
        '/payments': {
            'post': {
                'tags': ['Payments'],
                'requestBody': {'content': {'application/json': {'schema': {'$ref': '#/components/schemas/Payment'}}}},
                'responses': {'201': {'description': 'charged'}},
            },
        },
    },
})

TERRAFORM_HCL_FIXTURE = """
# Production AWS architecture with comments
// Single-line C-style comment
/* Multi-line
   block comment mentioning resource "fake_res" "ignored" {}
*/

resource "aws_vpc" "main" {
  cidr_block = "10.0.0.0/16" # inline hash comment
}

resource "aws_subnet" "public_a" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.0.1.0/24"
  map_public_ip_on_launch = true
}

resource "aws_subnet" "private_a" {
  vpc_id     = aws_vpc.main.id
  cidr_block = "10.0.2.0/24"
}

resource "aws_lb" "edge" {
  name               = "edge-alb"
  load_balancer_type = "application"
  subnets            = [aws_subnet.public_a.id]
}

resource "aws_lb_target_group" "api_tg" {
  name   = "api-tg"
  vpc_id = aws_vpc.main.id
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.edge.arn
  default_action {
    target_group_arn = aws_lb_target_group.api_tg.arn
  }
}

resource "aws_lambda_function" "api" {
  function_name = "orders-api"
  runtime       = "python3.12"
  vpc_config {
    subnet_ids = [aws_subnet.private_a.id]
  }
  environment {
    variables = {
      DB_HOST   = aws_db_instance.main.endpoint
      QUEUE_URL = aws_sqs_queue.jobs.url
      NOTE      = "http://example.com # not a comment"
    }
  }
  depends_on = [aws_db_instance.main]
}

resource "aws_lb_target_group_attachment" "api_attach" {
  target_group_arn = aws_lb_target_group.api_tg.arn
  target_id        = aws_lambda_function.api.arn
}

resource "aws_db_instance" "main" {
  engine         = "postgres"
  instance_class = "db.t4g.medium"
  vpc_id         = aws_vpc.main.id
  subnet_id      = aws_subnet.private_a.id
}

resource "aws_sqs_queue" "jobs" {
  name = "order-jobs"
}

resource "aws_s3_bucket" "assets" {
  bucket = "shop-static-assets"
}

resource "aws_cloudfront_distribution" "cdn" {
  origin {
    domain_name = aws_s3_bucket.assets.bucket_regional_domain_name
  }
}
"""

TERRAFORM_SHOW_JSON_FIXTURE = json.dumps({
    'format_version': '1.0',
    'terraform_version': '1.8.2',
    'values': {
        'root_module': {
            'resources': [
                {
                    'address': 'aws_vpc.core',
                    'mode': 'managed',
                    'type': 'aws_vpc',
                    'name': 'core',
                    'values': {'id': 'vpc-012345', 'cidr_block': '10.10.0.0/16'},
                },
                {
                    'address': 'aws_subnet.app',
                    'mode': 'managed',
                    'type': 'aws_subnet',
                    'name': 'app',
                    'values': {'id': 'subnet-aaa111', 'vpc_id': 'vpc-012345', 'cidr_block': '10.10.1.0/24'},
                },
                {
                    'address': 'aws_apigatewayv2_api.http',
                    'mode': 'managed',
                    'type': 'aws_apigatewayv2_api',
                    'name': 'http',
                    'values': {'id': 'api-999', 'name': 'orders-http'},
                },
                {
                    'address': 'aws_lambda_function.worker',
                    'mode': 'managed',
                    'type': 'aws_lambda_function',
                    'name': 'worker',
                    'values': {'id': 'fn-worker', 'runtime': 'nodejs20.x'},
                },
                {
                    'address': 'aws_dynamodb_table.events',
                    'mode': 'managed',
                    'type': 'aws_dynamodb_table',
                    'name': 'events',
                    'values': {'id': 'events-tbl', 'name': 'events'},
                },
            ],
            'child_modules': [
                {
                    'address': 'module.queue',
                    'resources': [
                        {
                            'address': 'module.queue.aws_sqs_queue.ingest',
                            'mode': 'managed',
                            'type': 'aws_sqs_queue',
                            'name': 'ingest',
                            'values': {'id': 'sqs-ingest', 'url': 'https://sqs/ingest'},
                        },
                    ],
                },
            ],
        },
    },
    'configuration': {
        'root_module': {
            'resources': [
                {
                    'address': 'aws_subnet.app',
                    'type': 'aws_subnet',
                    'name': 'app',
                    'expressions': {
                        'vpc_id': {'references': ['aws_vpc.core.id', 'aws_vpc.core']},
                    },
                },
                {
                    'address': 'aws_apigatewayv2_api.http',
                    'type': 'aws_apigatewayv2_api',
                    'name': 'http',
                    'expressions': {
                        'target': {'references': ['aws_lambda_function.worker.arn']},
                    },
                },
                {
                    'address': 'aws_lambda_function.worker',
                    'type': 'aws_lambda_function',
                    'name': 'worker',
                    'depends_on': ['aws_dynamodb_table.events'],
                    'expressions': {
                        'vpc_config': {'references': ['aws_subnet.app.id']},
                        'environment': {
                            'references': [
                                'aws_dynamodb_table.events.name',
                                'module.queue.aws_sqs_queue.ingest.url',
                            ],
                        },
                    },
                },
            ],
        },
    },
})


# ═══════════════════════════ 1. YAML PARSER TESTS ═══════════════════════════
class TestPurePythonYamlParser:
    def test_multidoc_block_scalars_flow_collections_same_indent_and_comments(self):
        yml = """
        # leading comment
        ---
        name: "quoted # not a comment"
        ref: '#/components/schemas/User'
        flow_list: [a, b, {k: 1, flag: true}]
        multiline_flow: [
          alpha,
          beta
        ]
        items:
        - name: first
          script: |
            echo "hello"
            # comment preserved inside block scalar
            ---
            echo "still same doc"
        - name: second
          desc: >
            folded line one
            folded line two
        next_key: after_same_indent_list
        ...
        ---
        apiVersion: v1
        kind: ConfigMap
        """
        docs = VII.parse_yaml_docs(yml)
        assert len(docs) == 2
        d0, d1 = docs[0], docs[1]
        assert d0['name'] == 'quoted # not a comment'
        assert d0['ref'] == '#/components/schemas/User'
        assert d0['flow_list'] == ['a', 'b', {'k': 1, 'flag': True}]
        assert d0['multiline_flow'] == ['alpha', 'beta']
        assert d0['items'][0]['name'] == 'first'
        assert '---' in d0['items'][0]['script']
        assert '# comment preserved' in d0['items'][0]['script']
        assert d0['items'][1]['desc'] == 'folded line one folded line two'
        assert d0['next_key'] == 'after_same_indent_list'
        assert d1['kind'] == 'ConfigMap'


# ═══════════════════════════ 2. KUBERNETES IMPORTER TESTS ═══════════════════════════
class TestK8sImporter:
    def test_multidoc_k8s_namespaces_resources_and_inferred_edges(self):
        assert VI.detect_format(K8S_FIXTURE) == 'k8s'
        assert VI.detect_format(K8S_FIXTURE, filename='manifest.yaml') == 'k8s'

        spec = VI.import_source(K8S_FIXTURE, fmt='auto', filename='manifest.yaml')
        assert spec['layout'] == 'dag-lr'
        _assert_spec_valid_and_compiles(spec)

        # Namespace cloudzones created for both `prod` and `data`
        zones = [e for e in spec['elements'] if e['t'] == 'cloudzone']
        zone_titles = {z['title'] for z in zones}
        assert {'prod', 'data'}.issubset(zone_titles)
        assert all(z.get('provider') == 'k8s' for z in zones)

        # K8s primitives & HPA present
        k8s_els = [e for e in spec['elements'] if e['t'] == 'k8s']
        kinds = {e['kind'] for e in k8s_els}
        assert {'ingress', 'svc', 'deployment', 'statefulset', 'pvc', 'configmap', 'secret', 'cronjob'}.issubset(kinds)
        hpa_els = [e for e in spec['elements'] if e['t'] == 'node' and e.get('preset') == 'nodegroup']
        assert len(hpa_els) == 1

        # Verify inferred edges: Ingress -> Service -> Deployment -> PVC/ConfigMap/Secret & HPA -> Deployment
        by_title = {(e.get('kind'), e.get('title')): e['id'] for e in k8s_els}
        ing_id = by_title[('ingress', 'shop-ingress')]
        svc_id = by_title[('svc', 'api-svc')]
        dep_id = by_title[('deployment', 'shop-api')]
        cm_id = by_title[('configmap', 'api-config')]
        sec_id = by_title[('secret', 'db-creds')]
        pvc_id = by_title[('pvc', 'uploads-pvc')]
        sts_id = by_title[('statefulset', 'postgres')]
        pg_pvc_id = by_title[('pvc', 'pg-pvc')]
        hpa_id = hpa_els[0]['id']

        arrows = {(e['from'], e['to']): e for e in spec['elements'] if e['t'] == 'arrow'}
        assert (ing_id, svc_id) in arrows
        assert 'api.shop.io/v1' in arrows[(ing_id, svc_id)].get('text', '')
        assert (svc_id, dep_id) in arrows
        assert (dep_id, cm_id) in arrows and arrows[(dep_id, cm_id)].get('dashed') is True
        assert (dep_id, sec_id) in arrows and arrows[(dep_id, sec_id)].get('dashed') is True
        assert (dep_id, pvc_id) in arrows and arrows[(dep_id, pvc_id)].get('dashed') is True
        assert (hpa_id, dep_id) in arrows
        assert (sts_id, pg_pvc_id) in arrows

    def test_k8s_legacy_ingress_and_kind_list_and_job_pod(self):
        yml = """
        apiVersion: v1
        kind: List
        items:
          - apiVersion: extensions/v1beta1
            kind: Ingress
            metadata:
              name: legacy-ing
            spec:
              rules:
                - http:
                    paths:
                      - path: /app
                        backend:
                          serviceName: web-svc
                          servicePort: 80
          - apiVersion: v1
            kind: Service
            metadata:
              name: web-svc
            spec:
              selector:
                app: web
              ports:
                - port: 80
          - apiVersion: v1
            kind: Pod
            metadata:
              name: web-pod
              labels:
                app: web
            spec:
              containers:
                - name: web
                  image: nginx:1.27
          - apiVersion: batch/v1
            kind: Job
            metadata:
              name: migrate-db
            spec:
              template:
                spec:
                  containers:
                    - name: migrate
                      image: python:3.12
        """
        spec = VII.import_k8s(yml, title='Legacy K8s')
        assert spec['title'] == 'Legacy K8s'
        _assert_spec_valid_and_compiles(spec)
        k8s_by_t = {e['title']: e['id'] for e in spec['elements'] if e['t'] == 'k8s'}
        arrows = {(e['from'], e['to']) for e in spec['elements'] if e['t'] == 'arrow'}
        assert (k8s_by_t['legacy-ing'], k8s_by_t['web-svc']) in arrows
        assert (k8s_by_t['web-svc'], k8s_by_t['web-pod']) in arrows
        assert 'migrate-db' in k8s_by_t


# ═══════════════════════════ 3. GITHUB ACTIONS IMPORTER TESTS ═══════════════════════════
class TestGhaImporter:
    def test_gha_triggers_needs_matrix_environment_and_artifact_flow(self):
        assert VI.detect_format(GHA_FIXTURE) == 'gha'
        assert VI.detect_format(GHA_FIXTURE, filename='.github/workflows/ci.yml') == 'gha'

        spec = VI.import_source(GHA_FIXTURE, fmt='auto', filename='.github/workflows/ci.yml')
        assert spec['layout'] == 'dag-lr'
        assert spec['title'] == 'CI / CD Pipeline'
        _assert_spec_valid_and_compiles(spec)

        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert {'job_lint', 'job_test', 'job_build', 'job_deploy'}.issubset(by_id)

        # Tags for runner OS, matrix, and environment
        test_tags = [t['text'] for t in by_id['job_test'].get('tags', [])]
        assert any('matrix' in t for t in test_tags)
        deploy_tags = [t['text'] for t in by_id['job_deploy'].get('tags', [])]
        assert any('ubuntu' in t for t in deploy_tags)
        assert any('production' in t for t in deploy_tags)

        # DAG needs + dashed artifact flow arrow
        arrows = {(e['from'], e['to']): e for e in spec['elements'] if e['t'] == 'arrow'}
        assert ('job_lint', 'job_build') in arrows
        assert ('job_test', 'job_build') in arrows
        assert ('job_build', 'job_deploy') in arrows
        assert arrows[('job_build', 'job_deploy')].get('dashed') is True
        assert 'dist-bundle' in arrows[('job_build', 'job_deploy')].get('text', '')

    def test_gha_single_trigger_and_reusable_workflow(self):
        yml = """
        name: Nightly Release
        on:
          schedule:
            - cron: '0 0 * * *'
        jobs:
          prep:
            runs-on: macos-14
            steps:
              - uses: actions/checkout@v4
          release:
            needs: prep
            uses: ./.github/workflows/reusable-release.yml
        """
        spec = VII.import_gha(yml)
        _assert_spec_valid_and_compiles(spec)
        presets = [e.get('preset') for e in spec['elements'] if e['t'] == 'node']
        assert 'cron' in presets
        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert 'reusable-release' in by_id['job_release'].get('sub', '')


# ═══════════════════════════ 4. PRISMA IMPORTER TESTS ═══════════════════════════
class TestPrismaImporter:
    def test_prisma_models_enums_pk_fk_uq_and_cardinalities(self):
        assert VI.detect_format(PRISMA_FIXTURE) == 'prisma'
        assert VI.detect_format(PRISMA_FIXTURE, filename='schema.prisma') == 'prisma'

        spec = VI.import_source(PRISMA_FIXTURE, fmt='auto', filename='schema.prisma')
        assert spec['layout'] == 'dag-lr'
        assert spec['strategy'] == 'data-model'
        assert 'postgresql' in spec['title'].lower()
        _assert_spec_valid_and_compiles(spec)

        entities = {e['id']: e for e in spec['elements'] if e['t'] == 'entity'}
        assert {'User', 'Profile', 'Post', 'Tag', 'Comment', 'enum_Role'}.issubset(entities)

        # PK, FK, UQ indicators & modifiers
        assert any('id: Int' in f and 'PK' in f for f in entities['User']['fields'])
        assert any('email: String' in f and 'UQ' in f for f in entities['User']['fields'])
        assert any('name: String?' in f for f in entities['User']['fields'])
        assert any('userId: Int' in f and 'FK' in f and 'UQ' in f for f in entities['Profile']['fields'])
        assert any('authorId: Int' in f and 'FK' in f for f in entities['Post']['fields'])
        # Composite @@id on Comment
        assert any('postId: Int' in f and 'PK' in f and 'FK' in f for f in entities['Comment']['fields'])
        assert any('seq: Int' in f and 'PK' in f for f in entities['Comment']['fields'])
        # Enum values
        assert set(entities['enum_Role']['fields']) == {'ADMIN', 'MEMBER', 'GUEST'}

        arrows = {(e['from'], e['to']): e for e in spec['elements'] if e['t'] == 'arrow'}
        # 1:1 User -> Profile
        assert ('User', 'Profile') in arrows
        assert arrows[('User', 'Profile')]['tail'] == 'one'
        assert arrows[('User', 'Profile')]['head'] in ('one', 'zero-one')
        # 1:N User -> Post
        assert ('User', 'Post') in arrows
        assert arrows[('User', 'Post')]['tail'] == 'one'
        assert arrows[('User', 'Post')]['head'] in ('one-many', 'many')
        # Implicit M:N Post <-> Tag
        mn_edge = arrows.get(('Post', 'Tag')) or arrows.get(('Tag', 'Post'))
        assert mn_edge is not None
        assert mn_edge['tail'] == 'many' and mn_edge['head'] == 'many'
        # Enum dashed arrow User -> enum_Role
        assert ('User', 'enum_Role') in arrows and arrows[('User', 'enum_Role')].get('dashed') is True

    def test_prisma_self_relation_list_field_and_block_unique(self):
        schema = """
        model Category {
          id       Int        @id @default(autoincrement())
          slug     String
          labels   String[]
          parentId Int?
          parent   Category?  @relation("Tree", fields: [parentId], references: [id])
          children Category[] @relation("Tree")
          @@unique([slug])
        }
        """
        spec = VII.import_prisma(schema, title='Categories')
        assert spec['title'] == 'Categories'
        _assert_spec_valid_and_compiles(spec)
        ent = [e for e in spec['elements'] if e['t'] == 'entity'][0]
        assert any('slug: String' in f and 'UQ' in f for f in ent['fields'])
        assert any('labels: String[]' in f for f in ent['fields'])
        assert any('parentId: Int?' in f and 'FK' in f for f in ent['fields'])
        self_arrows = [e for e in spec['elements'] if e['t'] == 'arrow' and e['from'] == e['to']]
        assert len(self_arrows) == 1


# ═══════════════════════════ 5. OPENAPI IMPORTER TESTS ═══════════════════════════
class TestOpenApiImporter:
    def test_openapi_yaml_client_gateway_auth_tags_and_schemas(self):
        assert VI.detect_format(OPENAPI_YAML_FIXTURE) == 'openapi'
        assert VI.detect_format(OPENAPI_YAML_FIXTURE, filename='openapi.yaml') == 'openapi'

        spec = VI.import_source(OPENAPI_YAML_FIXTURE, fmt='auto', filename='openapi.yaml')
        assert spec['layout'] == 'dag-lr'
        assert 'Shop Platform API' in spec['title']
        _assert_spec_valid_and_compiles(spec)

        by_id = {e['id']: e for e in spec['elements'] if 'id' in e}
        assert 'client' in by_id and by_id['client']['preset'] == 'browser'
        assert 'api_gateway' in by_id and by_id['api_gateway']['preset'] == 'apigateway'
        assert 'api_auth' in by_id and by_id['api_auth']['preset'] == 'auth'

        cards = {e['title']: e for e in spec['elements'] if e['t'] == 'card'}
        assert {'Users', 'Orders', 'Products'}.issubset(cards)
        assert 'GET' in cards['Users']['text'] and '/users' in cards['Users']['text']
        assert 'POST' in cards['Orders']['text']

        entities = {e['name']: e for e in spec['elements'] if e['t'] == 'entity'}
        assert {'User', 'Order', 'Product'}.issubset(entities)

        arrows = {(e['from'], e['to']) for e in spec['elements'] if e['t'] == 'arrow'}
        assert ('client', 'api_gateway') in arrows
        assert ('api_auth', 'api_gateway') in arrows
        assert ('api_gateway', cards['Users']['id']) in arrows
        assert (cards['Users']['id'], entities['User']['id']) in arrows
        assert (cards['Orders']['id'], entities['Order']['id']) in arrows

    def test_openapi_json_import(self):
        assert VI.detect_format(OPENAPI_JSON_FIXTURE) == 'openapi'
        assert VI.detect_format(OPENAPI_JSON_FIXTURE, filename='billing.json') == 'openapi'

        spec = VI.import_source(OPENAPI_JSON_FIXTURE, fmt='auto', filename='billing.json')
        assert 'Billing Service API' in spec['title']
        _assert_spec_valid_and_compiles(spec)

        cards = {e['title'] for e in spec['elements'] if e['t'] == 'card'}
        assert {'Invoices', 'Payments'} == cards
        entities = {e['name'] for e in spec['elements'] if e['t'] == 'entity'}
        assert {'Invoice', 'Payment'} == entities

    def test_swagger_2_0_json_with_security_definitions_and_definitions(self):
        sw2 = json.dumps({
            'swagger': '2.0',
            'info': {'title': 'Legacy Store', 'version': '2.0'},
            'host': 'legacy.shop.io',
            'basePath': '/api',
            'securityDefinitions': {
                'api_key': {'type': 'apiKey', 'name': 'api_key', 'in': 'header'},
            },
            'definitions': {
                'Pet': {
                    'type': 'object',
                    'properties': {'id': {'type': 'integer'}, 'name': {'type': 'string'}},
                },
            },
            'paths': {
                '/pets': {
                    'get': {
                        'responses': {'200': {'schema': {'$ref': '#/definitions/Pet'}}},
                    },
                },
            },
        })
        assert VI.detect_format(sw2) == 'openapi'
        spec = VI.import_source(sw2, fmt='auto')
        _assert_spec_valid_and_compiles(spec)
        assert any(e['id'] == 'api_auth' for e in spec['elements'] if 'id' in e)
        assert any(e['t'] == 'entity' and e['name'] == 'Pet' for e in spec['elements'])

    def test_huge_openapi_spec_caps_gracefully(self):
        paths = {}
        schemas = {}
        for i in range(25):
            tag = f'Service{i:02d}'
            sname = f'Model{i:02d}'
            schemas[sname] = {
                'type': 'object',
                'properties': {f'field_{k}': {'type': 'string'} for k in range(15)},
            }
            for j in range(10):
                paths[f'/svc{i}/items{j}'] = {
                    'get': {
                        'tags': [tag],
                        'responses': {
                            '200': {
                                'description': 'ok',
                                'content': {'application/json': {'schema': {'$ref': f'#/components/schemas/{sname}'}}},
                            }
                        },
                    }
                }
        huge = json.dumps({
            'openapi': '3.0.0',
            'info': {'title': 'Mega Enterprise API', 'version': '5.0'},
            'paths': paths,
            'components': {'schemas': schemas},
        })
        spec = VII.import_openapi(huge)
        _assert_spec_valid_and_compiles(spec)

        cards = [e for e in spec['elements'] if e['t'] == 'card']
        entities = [e for e in spec['elements'] if e['t'] == 'entity']
        assert len(cards) <= 8
        assert any('Other' in c['title'] for c in cards)
        assert len(entities) <= 8
        assert all(len(ent['fields']) <= 9 for ent in entities)


# ═══════════════════════════ 6. TERRAFORM IMPORTER TESTS ═══════════════════════════
class TestTerraformImporter:
    def test_terraform_hcl_with_comments_vpc_subnets_and_edges(self):
        assert VI.detect_format(TERRAFORM_HCL_FIXTURE) == 'terraform'
        assert VI.detect_format(TERRAFORM_HCL_FIXTURE, filename='main.tf') == 'terraform'

        spec = VI.import_source(TERRAFORM_HCL_FIXTURE, fmt='auto', filename='main.tf')
        assert spec['layout'] == 'dag-lr'
        _assert_spec_valid_and_compiles(spec)

        # Ensure commented-out fake resource was ignored!
        all_ids = {e['id'] for e in spec['elements'] if 'id' in e}
        assert not any('fake_res' in i for i in all_ids)

        # Cloudzone VPC + nested public/private subnet frames
        czones = [e for e in spec['elements'] if e['t'] == 'cloudzone']
        assert len(czones) == 1 and czones[0]['zone'] == 'aws-vpc'
        frames = [e for e in spec['elements'] if e['t'] == 'frame']
        frame_zones = {f['zone'] for f in frames}
        assert {'aws-subnet-public', 'aws-subnet-private'}.issubset(frame_zones)
        # Outer VPC wraps subnet frames
        for f in frames:
            assert f['id'] in czones[0]['contains']

        # Presets mapped cleanly
        nodes = {e['id']: e for e in spec['elements'] if e['t'] == 'node'}
        presets = {n['preset'] for n in nodes.values()}
        assert {'alb', 'lambda', 'rds', 'sqs', 's3', 'cloudfront'}.issubset(presets)

        # Inferred dependency & folded listener edges
        arrows = {(e['from'], e['to']) for e in spec['elements'] if e['t'] == 'arrow'}
        assert ('aws_lambda_function.api', 'aws_db_instance.main') in arrows
        assert ('aws_lambda_function.api', 'aws_sqs_queue.jobs') in arrows
        assert ('aws_cloudfront_distribution.cdn', 'aws_s3_bucket.assets') in arrows
        assert ('aws_lb.edge', 'aws_lambda_function.api') in arrows

    def test_terraform_show_json_root_and_child_modules(self):
        assert VI.detect_format(TERRAFORM_SHOW_JSON_FIXTURE) == 'terraform'
        assert VI.detect_format(TERRAFORM_SHOW_JSON_FIXTURE, filename='show.json') == 'terraform'

        spec = VI.import_source(TERRAFORM_SHOW_JSON_FIXTURE, fmt='auto', filename='show.json')
        assert spec['layout'] == 'dag-lr'
        _assert_spec_valid_and_compiles(spec)

        nodes = {e['id']: e for e in spec['elements'] if e['t'] == 'node'}
        presets = {n['preset'] for n in nodes.values()}
        assert {'apigateway', 'lambda', 'dynamodb', 'sqs'}.issubset(presets)

        # VPC cloudzone + subnet frame wrapping worker
        czones = [e for e in spec['elements'] if e['t'] == 'cloudzone']
        assert len(czones) == 1 and czones[0]['zone'] == 'aws-vpc'

        arrows = {(e['from'], e['to']) for e in spec['elements'] if e['t'] == 'arrow'}
        assert ('aws_apigatewayv2_api.http', 'aws_lambda_function.worker') in arrows
        assert ('aws_lambda_function.worker', 'aws_dynamodb_table.events') in arrows
        assert ('aws_lambda_function.worker', 'module.queue.aws_sqs_queue.ingest') in arrows

    def test_terraform_gcp_and_azure_resources(self):
        gcp_hcl = """
        resource "google_compute_network" "vpc" {
          name = "prod-vpc"
        }
        resource "google_compute_subnetwork" "app" {
          network       = google_compute_network.vpc.id
          ip_cidr_range = "10.2.0.0/24"
        }
        resource "google_cloud_run_v2_service" "api" {
          name       = "api-srv"
          subnetwork = google_compute_subnetwork.app.id
          env {
            value = google_sql_database_instance.db.connection_name
            topic = google_pubsub_topic.events.id
          }
        }
        resource "google_sql_database_instance" "db" {
          database_version = "POSTGRES_15"
          network          = google_compute_network.vpc.id
        }
        resource "google_pubsub_topic" "events" {
          name = "orders"
        }
        resource "google_storage_bucket" "data" {
          name = "data-lake"
        }
        """
        spec_gcp = VII.import_terraform(gcp_hcl)
        _assert_spec_valid_and_compiles(spec_gcp)
        presets_gcp = {e['preset'] for e in spec_gcp['elements'] if e['t'] == 'node'}
        assert {'cloudrun', 'postgres', 'pubsub', 'gcs'}.issubset(presets_gcp)
        assert any(e['t'] == 'cloudzone' and e['zone'] == 'gcp-vpc' for e in spec_gcp['elements'])

        azure_hcl = """
        resource "azurerm_virtual_network" "vnet" {
          name = "prod-vnet"
        }
        resource "azurerm_subnet" "app" {
          virtual_network_name = azurerm_virtual_network.vnet.name
        }
        resource "azurerm_linux_function_app" "fn" {
          subnet_id = azurerm_subnet.app.id
          storage   = azurerm_storage_account.blob.name
        }
        resource "azurerm_storage_account" "blob" {
          name = "prodblob"
        }
        """
        spec_az = VII.import_terraform(azure_hcl)
        _assert_spec_valid_and_compiles(spec_az)
        presets_az = {e['preset'] for e in spec_az['elements'] if e['t'] == 'node'}
        assert {'fn', 'bucket'}.issubset(presets_az)
        assert any(e['t'] == 'cloudzone' and e['zone'] == 'azure-vnet' for e in spec_az['elements'])

    def test_terraform_data_module_heredoc_and_planned_values_json(self):
        hcl = """
        data "aws_s3_bucket" "existing" {
          bucket = "shared-lake"
        }
        module "analytics" {
          source = "./modules/analytics"
          bucket = data.aws_s3_bucket.existing.arn
        }
        resource "aws_lambda_function" "etl" {
          function_name = "etl"
          runtime       = "python3.12"
          description   = <<-EOF
            # not a comment inside heredoc
            // also literal text
            /* kept verbatim */
          EOF
          depends_on = [module.analytics]
        }
        """
        spec_hcl = VII.import_terraform(hcl)
        _assert_spec_valid_and_compiles(spec_hcl)
        by_id = {e['id']: e for e in spec_hcl['elements'] if 'id' in e}
        assert by_id['data.aws_s3_bucket.existing'].get('dashed') is True
        assert 'module.analytics' in by_id
        arrows = {(e['from'], e['to']) for e in spec_hcl['elements'] if e['t'] == 'arrow'}
        assert ('module.analytics', 'data.aws_s3_bucket.existing') in arrows
        assert ('aws_lambda_function.etl', 'module.analytics') in arrows

        plan_json = json.dumps({
            'format_version': '1.2',
            'planned_values': {
                'root_module': {
                    'resources': [
                        {'address': 'aws_sqs_queue.in', 'type': 'aws_sqs_queue', 'name': 'in', 'values': {'id': 'q-1'}},
                        {'address': 'aws_sns_topic.out', 'type': 'aws_sns_topic', 'name': 'out', 'values': {'id': 't-1'}},
                    ],
                },
            },
        })
        assert VI.detect_format(plan_json) == 'terraform'
        spec_plan = VI.import_source(plan_json, fmt='auto')
        _assert_spec_valid_and_compiles(spec_plan)
        assert {'sqs', 'sns'}.issubset({e['preset'] for e in spec_plan['elements'] if e['t'] == 'node'})


# ═══════════════════════════ 7. FORMAT DISCRIMINATION & EDGE CASES ═══════════════════════════
class TestFormatDetectionAndEdgeCases:
    def test_supported_formats_list_complete(self):
        expected = {
            'mermaid', 'compose', 'sql', 'k8s', 'gha', 'prisma', 'openapi', 'terraform',
            'cloudformation', 'otel', 'excalidraw', 'drawio', 'dot', 'dbml', 'auto',
        }
        assert expected == set(VI.SUPPORTED_FORMATS)
        assert VI.SUPPORTED_FORMATS == VI.VALID_IMPORT_FORMATS

    def test_yaml_and_json_format_discrimination_matrix(self):
        compose_yml = 'services:\n  web:\n    image: nginx:alpine\n    ports: ["80:80"]\n'
        # Same generic `.yaml` filename must resolve accurately by content!
        assert VI.detect_format(K8S_FIXTURE, filename='config.yaml') == 'k8s'
        assert VI.detect_format(GHA_FIXTURE, filename='config.yaml') == 'gha'
        assert VI.detect_format(OPENAPI_YAML_FIXTURE, filename='config.yaml') == 'openapi'
        assert VI.detect_format(compose_yml, filename='config.yaml') == 'compose'
        # Same generic `.json` filename must resolve accurately by content!
        assert VI.detect_format(OPENAPI_JSON_FIXTURE, filename='data.json') == 'openapi'
        assert VI.detect_format(TERRAFORM_SHOW_JSON_FIXTURE, filename='data.json') == 'terraform'

    @pytest.mark.parametrize('fn', [
        VII.import_k8s,
        VII.import_gha,
        VII.import_prisma,
        VII.import_openapi,
        VII.import_terraform,
    ])
    @pytest.mark.parametrize('bad_input', [
        '',
        '   \n\t  ',
        'just some random prose without any structure',
        '{}',
        '[]',
        '{malformed json: [1, 2',
        '---\n# only comments\n---',
    ])
    def test_empty_and_malformed_inputs_raise_clean_value_error(self, fn, bad_input):
        with pytest.raises(ValueError):
            fn(bad_input)

    def test_import_source_calling_conventions_both_work(self):
        # Legacy positional `(kind, text)` calling convention
        s1 = VI.import_source('k8s', K8S_FIXTURE, title='K8s Pos')
        assert s1['title'] == 'K8s Pos'
        # Keyword `fmt=` calling convention
        s2 = VI.import_source(PRISMA_FIXTURE, fmt='auto', filename='schema.prisma')
        assert s2['strategy'] == 'data-model'
        # Format aliases
        s3 = VI.import_source('tf', TERRAFORM_HCL_FIXTURE, name='Infra')
        assert s3['title'] == 'Infra'
        s4 = VI.import_source('swagger', OPENAPI_JSON_FIXTURE)
        assert 'Billing Service API' in s4['title']
        s5 = VI.import_source('github-actions', GHA_FIXTURE)
        assert s5['title'] == 'CI / CD Pipeline'
