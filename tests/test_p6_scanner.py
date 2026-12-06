"""Comprehensive tests for Phase P6 Item #3: Repo-to-Architecture Scanner (`scripts/ve_scanner.py`).

Covers:
  - Full synthetic multi-stack repository (package.json, pyproject.toml, docker-compose.yml,
    .github/workflows/ci.yml, prisma/schema.prisma, openapi.json, Python + TS internal imports)
    -> all 6 diagrams (`overview`, `module-deps`, `erd`, `ci-cd`, `infra`, `api`) discovered,
    validated with `ve_schema.validate_spec(..., strict_keys=True)`, compiled via `ve_core.dung()`,
    and verified free of `ve_lint.soat()` hard errors.
  - Self-scan of this actual repository (`/Users/abc/Desktop/drawing-excalidraw-figures`) ->
    fast (< 2s), detects Python/Node, `.github/workflows/tests.yml`, `scripts/` -> `engine/`
    grouped dependencies, and produces 100% valid specs.
  - Go `go.mod`, Rust `Cargo.toml`, Java `pom.xml`, multi-file SQL DDL, Kubernetes YAML,
    Terraform HCL, and cyclic Python imports (`pair` connectors).
  - Security & performance hardening: ignores `.git`/`node_modules`/`.venv`/etc., refuses
    escaping directory & file symlinks, caps `max_files`, `max_file_bytes`, and `max_modules`,
    handles empty directories and malformed artifacts gracefully.
  - `write_scan_pack()` with injectable mock renderer -> writes `<slug>.json` + `ARCHITECTURE.md`
    with light/dark `<picture>` tags cleanly.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _p in (str(SCRIPTS), str(ENGINE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ve_core as VC  # noqa: E402
import ve_lint as VL  # noqa: E402
import ve_scanner as VSC  # noqa: E402
import ve_schema as VS  # noqa: E402


# ───────────────────────── Shared Validation Helper ─────────────────────────

def _assert_spec_valid_and_compiles(spec: dict, slug: str = '') -> tuple[list, list]:
    """Assert strict schema validity (0 errors), full pure-Python `ve_core.dung()`, and 0 `soat()` hard errors."""
    errs, _warns = VS.validate_spec(spec, VC, strict_keys=True)
    assert errs == [], f'[{slug}] strict schema errors: {errs}'
    ctx = VC.RenderContext.from_spec(spec)
    sk, raw, hinh, lint_arrows, goc = VC.dung(spec['elements'], ctx=ctx)
    assert len(sk) > 0, f'[{slug}] compiled skeleton is empty'
    conv = VL._synth_conv(sk, raw)
    hard, nudges = VL.soat(
        conv, hinh, lint_arrows, goc, sk, spec.get('strategy'), spec_raw=spec['elements'], ctx=ctx
    )
    assert hard == [], f'[{slug}] ve_lint hard errors: {hard}'
    return sk, nudges


def _write(path: pathlib.Path, content: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')
    return path


# ───────────────────────── Synthetic Multi-Stack Fixture ─────────────────────────

def _create_multistack_repo(base: pathlib.Path) -> pathlib.Path:
    repo = base / 'acme-shop'
    repo.mkdir(parents=True, exist_ok=True)

    _write(repo / 'package.json', json.dumps({
        'name': '@acme/shop-platform',
        'version': '1.2.0',
        'bin': {'shop-cli': './web/cli.js'},
        'dependencies': {
            'next': '^15.0.0',
            'react': '^19.0.0',
            'express': '^4.21.0',
            '@prisma/client': '^6.0.0',
            'ioredis': '^5.4.0',
            'bullmq': '^5.12.0',
            'kafkajs': '^2.2.4',
            'pg': '^8.13.0',
        },
        'devDependencies': {'prisma': '^6.0.0'},
    }, indent=2))

    _write(repo / 'pyproject.toml', """
[project]
name = "acme-shop"
version = "1.2.0"
dependencies = [
    "fastapi>=0.115",
    "celery>=5.4",
    "sqlalchemy>=2.0",
    "redis>=5.0",
]
""")

    _write(repo / 'docker-compose.yml', """
services:
  gateway:
    image: nginx:1.27-alpine
    ports:
      - "80:80"
    depends_on:
      - api
  api:
    build: ./api
    ports:
      - "8000:8000"
    depends_on:
      - postgres
      - redis
      - kafka
  worker:
    image: python:3.12-slim
    depends_on:
      - redis
      - postgres
  postgres:
    image: postgres:16-alpine
    ports:
      - "5432:5432"
  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
  kafka:
    image: confluentinc/cp-kafka:7.6.0
""")

    _write(repo / '.github' / 'workflows' / 'ci.yml', """
name: CI
on:
  push:
    branches: [main]
  pull_request:
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: npm run lint
  test:
    runs-on: ubuntu-latest
    needs: lint
    steps:
      - uses: actions/checkout@v4
      - run: pytest -v
  deploy:
    runs-on: ubuntu-latest
    needs: test
    environment: production
    steps:
      - run: echo deploy
""")

    _write(repo / 'prisma' / 'schema.prisma', """
datasource db {
  provider = "postgresql"
  url      = env("DATABASE_URL")
}

model User {
  id     Int     @id @default(autoincrement())
  email  String  @unique
  orders Order[]
}

model Order {
  id     Int    @id @default(autoincrement())
  status String
  userId Int
  user   User   @relation(fields: [userId], references: [id])
}
""")

    _write(repo / 'openapi.json', json.dumps({
        'openapi': '3.0.3',
        'info': {'title': 'Acme Shop API', 'version': '1.0.0'},
        'paths': {
            '/orders': {
                'get': {'tags': ['Orders'], 'summary': 'List orders', 'responses': {'200': {'description': 'OK'}}},
                'post': {'tags': ['Orders'], 'summary': 'Create order', 'responses': {'201': {'description': 'Created'}}},
            },
            '/users/{id}': {
                'get': {'tags': ['Users'], 'summary': 'Get user', 'responses': {'200': {'description': 'OK'}}},
            },
        },
        'components': {
            'schemas': {
                'Order': {'type': 'object', 'properties': {'id': {'type': 'string'}, 'total': {'type': 'number'}}},
                'User': {'type': 'object', 'properties': {'id': {'type': 'string'}, 'email': {'type': 'string'}}},
            },
        },
    }, indent=2))

    # Python internal modules (absolute & relative imports)
    _write(repo / 'api' / '__init__.py', '')
    _write(repo / 'api' / 'server.py', """
from services.orders import create_order
from .auth import verify_token
import json
""")
    _write(repo / 'api' / 'auth.py', """
from db.models import UserModel
""")
    _write(repo / 'services' / '__init__.py', '')
    _write(repo / 'services' / 'orders.py', """
from db.models import OrderModel
""")
    _write(repo / 'db' / '__init__.py', '')
    _write(repo / 'db' / 'models.py', """
class UserModel:
    pass

class OrderModel:
    pass
""")

    # TypeScript / JavaScript internal modules (ES import + CommonJS require)
    _write(repo / 'web' / 'app.tsx', """
import React from 'react';
import { fetchOrders } from './client';
import { formatMoney } from './utils';
export const App = () => fetchOrders() + formatMoney(10);
""")
    _write(repo / 'web' / 'client.ts', """
import { formatMoney } from './utils';
export function fetchOrders() { return formatMoney(42); }
""")
    _write(repo / 'web' / 'utils.ts', """
export function formatMoney(n: number) { return `$${n}`; }
""")
    _write(repo / 'web' / 'cli.js', """
const client = require('./client');
console.log(client);
""")

    return repo


# ───────────────────────── 1. Synthetic Multi-Stack Scan ─────────────────────────

class TestMultiStackScan:
    def test_discovers_all_six_diagrams_and_validates_all(self, tmp_path: pathlib.Path):
        repo = _create_multistack_repo(tmp_path)
        result = VSC.scan_repository(repo)

        # All 6 diagrams generated
        assert set(result.diagrams.keys()) == {'overview', 'module-deps', 'erd', 'ci-cd', 'infra', 'api'}

        # Inventory metadata checks
        inv = result.inventory
        assert inv.repo_name in ('acme-shop', 'shop-platform')
        assert 'Python' in inv.languages
        assert 'TypeScript' in inv.languages
        for fw in ('Next.js', 'React', 'Express', 'FastAPI', 'Celery', 'Redis', 'BullMQ', 'Kafka', 'PostgreSQL', 'Prisma'):
            assert fw in inv.frameworks, f'missing expected framework {fw} in {inv.frameworks}'

        assert inv.artifacts['compose'] == ['docker-compose.yml']
        assert inv.artifacts['gha'] == ['.github/workflows/ci.yml']
        assert inv.artifacts['prisma'] == ['prisma/schema.prisma']
        assert inv.artifacts['openapi'] == ['openapi.json']
        assert inv.module_count >= 7

        # Verify both Python AST and TS/JS relative edges exist
        edge_pairs = {(e['fromPath'], e['toPath']) for e in inv.module_edges}
        assert ('api/server.py', 'services/orders.py') in edge_pairs
        assert ('api/server.py', 'api/auth.py') in edge_pairs
        assert ('services/orders.py', 'db/models.py') in edge_pairs
        assert ('web/app.tsx', 'web/client.ts') in edge_pairs
        assert ('web/client.ts', 'web/utils.ts') in edge_pairs
        assert ('web/cli.js', 'web/client.ts') in edge_pairs

        # ALL 6 specs must pass strict schema validation + ve_core.dung() + 0 soat() hard errors
        for slug, spec in result.diagrams.items():
            _assert_spec_valid_and_compiles(spec, slug=slug)

        # JSON serialization roundtrip
        payload = result.to_dict()
        encoded = json.dumps(payload, ensure_ascii=False)
        decoded = json.loads(encoded)
        assert decoded['diagramSlugs'] == list(result.diagrams.keys())
        assert 'overview' in decoded['diagrams']

        # Markdown index contains <picture> light/dark blocks for every diagram
        md = result.format_markdown_index(out_dir='docs/arch')
        assert '<picture>' in md
        for slug in ('overview', 'module-deps', 'erd', 'ci-cd', 'infra', 'api'):
            assert f'docs/arch/{slug}-dark.png' in md
            assert f'docs/arch/{slug}-light.png' in md
            assert f'docs/arch/{slug}.json' in md

    def test_include_diagrams_subset_and_invalid_slug(self, tmp_path: pathlib.Path):
        repo = _create_multistack_repo(tmp_path)
        res = VSC.scan_repository(repo, include_diagrams=['overview', 'ci-cd'])
        assert set(res.diagrams.keys()) == {'overview', 'ci-cd'}

        res_str = VSC.scan_repository(repo, include_diagrams='erd,api')
        assert set(res_str.diagrams.keys()) == {'erd', 'api'}

        with pytest.raises(ValueError, match='Unknown diagram slug'):
            VSC.scan_repository(repo, include_diagrams=['overview', 'nonexistent'])


# ───────────────────────── 2. Scan THIS Actual Repository ─────────────────────────

class TestActualRepositoryScan:
    def test_scan_this_repository_fast_and_valid(self):
        t0 = time.perf_counter()
        result = VSC.scan_repository(ROOT)
        elapsed = time.perf_counter() - t0

        assert elapsed < 2.0, f'Scan of actual repo took {elapsed:.2f}s (expected < 2.0s)'
        inv = result.inventory

        # Detects Python and JavaScript/Node
        assert 'Python' in inv.languages
        assert 'JavaScript' in inv.languages
        assert inv.manifests.get('package_json') == ['package.json']
        assert inv.manifests.get('pyproject_toml') == ['pyproject.toml']

        # Detects GitHub Actions workflow
        assert '.github/workflows/tests.yml' in inv.artifacts['gha']

        # Detects scripts/ -> engine/ grouped package dependencies
        assert inv.grouped_modules is True
        edge_paths = {(e['fromPath'], e['toPath']) for e in inv.module_edges}
        assert ('scripts/', 'engine/') in edge_paths, f'Expected scripts/ -> engine/ in {edge_paths}'
        assert ('ve_cli/', 'scripts/') in edge_paths, f'Expected ve_cli/ -> scripts/ in {edge_paths}'

        # Produces overview, module-deps, and ci-cd — all 100% valid
        for expected_slug in ('overview', 'module-deps', 'ci-cd'):
            assert expected_slug in result.diagrams, f'Missing {expected_slug} in {list(result.diagrams)}'

        for slug, spec in result.diagrams.items():
            _assert_spec_valid_and_compiles(spec, slug=slug)

        # Human-readable CLI summary renders cleanly
        summary_txt = VSC.format_scan_summary(result)
        assert 'drawing-excalidraw-figures' in summary_txt
        assert 'module-deps' in summary_txt


# ───────────────────────── 3. Multi-Language & Infra Fallbacks ─────────────────────────

class TestLanguageAndInfraVariants:
    def test_go_modules_k8s_and_sql_migrations(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'go-billing'
        _write(repo / 'go.mod', """
module github.com/acme/billing

go 1.23

require (
    github.com/gin-gonic/gin v1.10.0
    github.com/jackc/pgx/v5 v5.6.0
    github.com/redis/go-redis/v9 v9.6.0
)
""")
        _write(repo / 'cmd' / 'api' / 'main.go', """
package main

import (
    "fmt"
    "github.com/acme/billing/internal/orders"
    "github.com/acme/billing/internal/store"
)

func main() { fmt.Println(orders.Run(), store.Open()) }
""")
        _write(repo / 'internal' / 'orders' / 'service.go', """
package orders

import "github.com/acme/billing/internal/store"

func Run() string { return store.Open() }
""")
        _write(repo / 'internal' / 'store' / 'db.go', """
package store

func Open() string { return "ok" }
""")

        # Multi-file SQL migrations -> `erd`
        _write(repo / 'migrations' / '001_accounts.sql', """
CREATE TABLE accounts (
    id BIGSERIAL PRIMARY KEY,
    email TEXT NOT NULL UNIQUE
);
""")
        _write(repo / 'migrations' / '002_invoices.sql', """
CREATE TABLE invoices (
    id BIGSERIAL PRIMARY KEY,
    account_id BIGINT NOT NULL REFERENCES accounts(id),
    amount_cents INT NOT NULL
);
""")

        # Multi-file Kubernetes manifests -> `infra`
        _write(repo / 'k8s' / 'ingress.yaml', """
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: billing-ing
  namespace: prod
spec:
  rules:
    - host: billing.acme.io
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: billing-svc
                port:
                  number: 80
""")
        _write(repo / 'k8s' / 'service.yaml', """
apiVersion: v1
kind: Service
metadata:
  name: billing-svc
  namespace: prod
spec:
  selector:
    app: billing-api
  ports:
    - port: 80
      targetPort: 8080
""")
        _write(repo / 'k8s' / 'deployment.yaml', """
apiVersion: apps/v1
kind: Deployment
metadata:
  name: billing-api
  namespace: prod
spec:
  replicas: 2
  template:
    metadata:
      labels:
        app: billing-api
    spec:
      containers:
        - name: api
          image: ghcr.io/acme/billing:1.0.0
""")

        res = VSC.scan_repository(repo)
        assert res.inventory.repo_name == 'billing'
        assert 'Go' in res.inventory.languages
        assert 'Gin' in res.inventory.frameworks
        assert 'PostgreSQL' in res.inventory.frameworks
        assert 'Redis' in res.inventory.frameworks
        assert set(res.diagrams.keys()) == {'overview', 'module-deps', 'erd', 'infra'}

        edges = {(e['fromPath'], e['toPath']) for e in res.inventory.module_edges}
        assert ('cmd/api/main.go', 'internal/orders/service.go') in edges
        assert ('internal/orders/service.go', 'internal/store/db.go') in edges

        for slug, spec in res.diagrams.items():
            _assert_spec_valid_and_compiles(spec, slug=slug)

    def test_terraform_hcl_and_rust_java_manifests(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'cloud-platform'
        _write(repo / 'Cargo.toml', """
[package]
name = "edge-router"
version = "0.1.0"

[dependencies]
axum = "0.7"
tokio = "1.40"
redis = "0.27"
""")
        _write(repo / 'java-svc' / 'pom.xml', """
<project>
  <artifactId>ledger-service</artifactId>
  <dependencies>
    <dependency>
      <groupId>org.springframework.boot</groupId>
      <artifactId>spring-boot-starter-web</artifactId>
    </dependency>
    <dependency>
      <groupId>org.postgresql</groupId>
      <artifactId>postgresql</artifactId>
    </dependency>
  </dependencies>
</project>
""")
        _write(repo / 'infra' / 'network.tf', """
resource "aws_vpc" "main" {
  cidr_block = "10.0.0.0/16"
}

resource "aws_subnet" "app" {
  vpc_id     = aws_vpc.main.id
  cidr_block = "10.0.1.0/24"
}
""")
        _write(repo / 'infra' / 'data.tf', """
resource "aws_db_instance" "primary" {
  engine         = "postgres"
  instance_class = "db.t4g.micro"
  db_subnet_group_name = aws_subnet.app.id
}

resource "aws_s3_bucket" "assets" {
  bucket = "acme-assets"
}
""")

        res = VSC.scan_repository(repo)
        assert 'Rust' in res.inventory.languages
        assert 'Java' in res.inventory.languages
        assert 'Axum' in res.inventory.frameworks
        assert 'Spring Boot' in res.inventory.frameworks
        assert 'infra' in res.diagrams
        for slug, spec in res.diagrams.items():
            _assert_spec_valid_and_compiles(spec, slug=slug)

    def test_mutual_cycle_emits_clean_pair_connector(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'cyclic-py'
        _write(repo / 'pkg' / '__init__.py', '')
        _write(repo / 'pkg' / 'alpha.py', 'from . import beta\n')
        _write(repo / 'pkg' / 'beta.py', 'from . import alpha\n')

        res = VSC.scan_repository(repo)
        assert 'module-deps' in res.diagrams
        pair_els = [e for e in res.diagrams['module-deps']['elements'] if e.get('t') == 'pair']
        assert len(pair_els) == 1
        for slug, spec in res.diagrams.items():
            _assert_spec_valid_and_compiles(spec, slug=slug)

    def test_pure_typescript_repo_not_mislabeled_javascript(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'ts-only'
        _write(repo / 'package.json', json.dumps({'name': 'ts-only', 'dependencies': {'fastify': '^5.0.0'}}))
        _write(repo / 'src' / 'index.ts', "import { handler } from './handler.js';\nexport const run = handler;\n")
        _write(repo / 'src' / 'handler.ts', "export const handler = () => 'ok';\n")

        res = VSC.scan_repository(repo)
        assert 'TypeScript' in res.inventory.languages
        assert 'JavaScript' not in res.inventory.languages
        assert 'module-deps' in res.diagrams
        edges = {(e['fromPath'], e['toPath']) for e in res.inventory.module_edges}
        assert ('src/index.ts', 'src/handler.ts') in edges
        for slug, spec in res.diagrams.items():
            _assert_spec_valid_and_compiles(spec, slug=slug)


# ───────────────────────── 4. Security, Performance & Edge Cases ─────────────────────────

class TestSecurityAndEdgeCases:
    def test_ignores_heavy_directories(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'clean-repo'
        _write(repo / 'app.py', 'print("hi")\n')

        # Plant traps inside every ignored directory
        for ignored in ('.git', 'node_modules', '.venv', 'venv', '__pycache__',
                        '.pytest_cache', 'dist', 'build', '.next', 'target', 'vendor', '.terraform', 'coverage'):
            _write(repo / ignored / 'docker-compose.yml', 'services:\n  trap:\n    image: postgres:16\n')
            _write(repo / ignored / 'schema.prisma', 'model Trap { id Int @id }\n')
            _write(repo / ignored / 'trap.py', 'import app\n')

        inv = VSC.discover_repo_artifacts(repo)
        assert inv.files_scanned == 1
        assert inv.artifacts['compose'] == []
        assert inv.artifacts['prisma'] == []
        assert inv.module_edges == []

    def test_refuses_symlink_directory_and_file_escaping_repo_root(self, tmp_path: pathlib.Path):
        outside = tmp_path / 'outside-secrets'
        _write(outside / 'docker-compose.yml', 'services:\n  secretdb:\n    image: postgres:16\n')
        _write(outside / 'secret.sql', 'CREATE TABLE secrets (id INT PRIMARY KEY);\n')

        repo = tmp_path / 'sandboxed-repo'
        _write(repo / 'main.py', 'x = 1\n')

        os.symlink(outside, repo / 'linked_outside_dir', target_is_directory=True)
        os.symlink(outside / 'secret.sql', repo / 'linked_secret.sql')

        inv = VSC.discover_repo_artifacts(repo)
        assert inv.symlinks_skipped >= 2
        assert inv.artifacts['compose'] == []
        assert inv.artifacts['sql'] == []
        assert any('escaping repo root' in w for w in inv.warnings)

    def test_empty_directory_handled_gracefully(self, tmp_path: pathlib.Path):
        empty = tmp_path / 'empty-repo'
        empty.mkdir()

        res = VSC.scan_repository(empty)
        assert res.inventory.files_scanned == 0
        assert 'overview' in res.diagrams
        assert 'module-deps' not in res.diagrams
        assert any('no scannable files' in w.lower() for w in res.warnings)
        _assert_spec_valid_and_compiles(res.diagrams['overview'], slug='overview')

    def test_nonexistent_and_file_path_errors(self, tmp_path: pathlib.Path):
        with pytest.raises(FileNotFoundError):
            VSC.scan_repository(tmp_path / 'does-not-exist')
        f = _write(tmp_path / 'plain.txt', 'hello')
        with pytest.raises(NotADirectoryError):
            VSC.scan_repository(f)

    def test_caps_huge_module_count_to_max_modules(self, tmp_path: pathlib.Path):
        # 1) Grouped monorepo with 24 packages > max_modules=8
        mono = tmp_path / 'huge-monorepo'
        for i in range(24):
            nxt = (i + 1) % 24
            _write(mono / f'pkg_{i:02d}' / '__init__.py', '')
            _write(mono / f'pkg_{i:02d}' / 'core.py', f'from pkg_{nxt:02d}.core import VAL\nVAL = {i}\n')
            _write(mono / f'pkg_{i:02d}' / 'helper.py', f'from .core import VAL\n')

        res = VSC.scan_repository(mono, max_modules=8)
        assert res.inventory.grouped_modules is True
        assert len(res.inventory.modules) <= 8
        assert 'module-deps' in res.diagrams
        node_els = [e for e in res.diagrams['module-deps']['elements'] if e.get('t') == 'node']
        assert len(node_els) <= 8
        assert any('Capped module-deps' in w for w in res.warnings)
        _assert_spec_valid_and_compiles(res.diagrams['module-deps'], slug='module-deps')

        # 2) Flat single directory with 25 files > max_modules=6
        flat = tmp_path / 'flat-repo'
        for i in range(25):
            if i > 0:
                _write(flat / 'app' / f'mod_{i:02d}.py', f'import mod_{i - 1:02d}\n')
            else:
                _write(flat / 'app' / f'mod_{i:02d}.py', 'X = 1\n')

        res_flat = VSC.scan_repository(flat, max_modules=6)
        assert len(res_flat.inventory.modules) <= 6
        assert 'module-deps' in res_flat.diagrams
        _assert_spec_valid_and_compiles(res_flat.diagrams['module-deps'], slug='module-deps')

    def test_max_files_and_max_file_bytes_caps(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'capped-repo'
        for i in range(15):
            _write(repo / f'f_{i:02d}.py', f'X = {i}\n')
        # Oversized SQL file (> 2048 bytes)
        _write(repo / 'big.sql', 'CREATE TABLE t (id INT PRIMARY KEY);\n' + ('-- pad\n' * 600))

        inv_files = VSC.discover_repo_artifacts(repo, max_files=5)
        assert inv_files.truncated is True
        assert inv_files.files_scanned == 5
        assert any('max_files' in w for w in inv_files.warnings)

        inv_bytes = VSC.discover_repo_artifacts(repo, max_file_bytes=2048)
        assert 'big.sql' not in inv_bytes.artifacts['sql']

    def test_malformed_artifact_warns_without_crashing(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'broken-artifacts'
        _write(repo / 'app.py', 'x = 1\n')
        _write(repo / 'openapi.json', '{"openapi": "3.0.0", "paths": {')  # truncated JSON
        _write(repo / '.github' / 'workflows' / 'broken.yml', 'name: Broken\njobs:\n')

        res = VSC.scan_repository(repo)
        assert 'overview' in res.diagrams
        assert 'api' not in res.diagrams
        assert len(res.warnings) >= 1
        _assert_spec_valid_and_compiles(res.diagrams['overview'], slug='overview')


# ───────────────────────── 5. Batch Output Helper (`write_scan_pack`) ─────────────────────────

class TestWriteScanPack:
    def test_write_scan_pack_with_mock_renderer(self, tmp_path: pathlib.Path):
        repo = _create_multistack_repo(tmp_path)
        scan_res = VSC.scan_repository(repo)
        out_dir = tmp_path / 'arch-out'

        calls: list[tuple[str, str, str, bool]] = []

        def mock_renderer(spec: dict, target_dir: pathlib.Path, name: str, ctx: VC.RenderContext) -> dict:
            calls.append((name, ctx.style, ctx.palette.get('name', 'default'), ctx.svg_only))
            (target_dir / f'{name}.svg').write_text('<svg/>', encoding='utf-8')
            (target_dir / f'{name}-light.png').write_bytes(b'\x89PNG')
            (target_dir / f'{name}-dark.png').write_bytes(b'\x89PNG')
            return {
                'ok': True,
                'name': name,
                'elements': len(spec.get('elements', [])),
                'errors': [],
                'warnings': [],
                'outputs': {
                    'svg': str(target_dir / f'{name}.svg'),
                    'lightPng': str(target_dir / f'{name}-light.png'),
                    'darkPng': str(target_dir / f'{name}-dark.png'),
                },
            }

        pack = VSC.write_scan_pack(
            scan_res,
            out_dir,
            render=True,
            style='clean',
            palette='ocean',
            svg_only=False,
            renderer=mock_renderer,
        )

        assert pack['ok'] is True
        assert pack['diagramCount'] == 6
        assert len(calls) == 6
        assert all(st == 'clean' and pal == 'ocean' and not so for _n, st, pal, so in calls)

        # Verify every spec JSON file was written and passes strict validation
        for slug in scan_res.diagrams:
            spec_file = out_dir / f'{slug}.json'
            assert spec_file.is_file()
            loaded = json.loads(spec_file.read_text(encoding='utf-8'))
            assert loaded['style'] == 'clean'
            assert loaded['palette'] == 'ocean'
            _assert_spec_valid_and_compiles(loaded, slug=slug)

        # Verify ARCHITECTURE.md index was written with portable sibling <picture> links
        arch_md = out_dir / 'ARCHITECTURE.md'
        assert arch_md.is_file()
        md_text = arch_md.read_text(encoding='utf-8')
        assert '<picture>' in md_text
        for slug in scan_res.diagrams:
            assert f'srcset="{slug}-dark.png"' in md_text
            assert f'srcset="{slug}-light.png"' in md_text
            assert f'({slug}.json)' in md_text

    def test_write_scan_pack_svg_only_and_renderer_error_reporting(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'mini-repo'
        _write(repo / 'a.py', 'import b\n')
        _write(repo / 'b.py', 'X = 1\n')
        scan_res = VSC.scan_repository(repo)
        out_dir = tmp_path / 'out-svg'

        def failing_renderer(spec, target_dir, name, ctx):
            assert ctx.svg_only is True
            if name == 'module-deps':
                return {'ok': False, 'name': name, 'errors': ['synthetic render error'], 'warnings': ['w1']}
            return {'ok': True, 'name': name, 'errors': [], 'warnings': []}

        pack = VSC.write_scan_pack(
            scan_res,
            out_dir,
            render=True,
            svg_only=True,
            renderer=failing_renderer,
        )
        assert pack['ok'] is False
        assert any('synthetic render error' in e for e in pack['errors'])
        assert any('w1' in w for w in pack['warnings'])
        md_text = (out_dir / 'ARCHITECTURE.md').read_text(encoding='utf-8')
        assert 'srcset="overview.svg"' in md_text

    def test_write_scan_pack_no_render_and_symlink_write_guard(self, tmp_path: pathlib.Path):
        repo = tmp_path / 'simple-py'
        _write(repo / 'requirements.txt', 'flask>=3.0\npsycopg2-binary>=2.9\nredis>=5.0\n')
        _write(repo / 'docs' / 'openapi.yaml', """
openapi: "3.0.3"
info:
  title: Simple Flask API
  version: "1.0.0"
paths:
  /health:
    get:
      tags: [Health]
      summary: Health check
      responses:
        "200":
          description: OK
""")
        for i in range(18):
            pkg = f'mod{i % 3}'
            target_pkg = f'mod{(i + 1) % 3}'
            _write(repo / 'src' / pkg / f'f{i}.py', f'from {target_pkg}.f{(i + 1) % 3} import X\nX = {i}\n' if i < 3 else 'X = 1\n')

        res = VSC.scan_repository(repo, max_modules=10)
        assert res.inventory.grouped_modules is True
        assert any(m['label'].startswith('src/') for m in res.inventory.modules)
        assert 'Flask' in res.inventory.frameworks
        assert 'api' in res.diagrams
        for slug, spec in res.diagrams.items():
            _assert_spec_valid_and_compiles(spec, slug=slug)

        # render=False writes specs + index without launching browser
        out_dir = tmp_path / 'specs-only'
        pack = VSC.write_scan_pack(res, out_dir, render=False, write_index=False)
        assert pack['ok'] is True
        assert pack['rendered'] == {}
        assert pack['index'] is None
        assert (out_dir / 'overview.json').is_file()
        assert not (out_dir / 'ARCHITECTURE.md').exists()

        # Symlink target inside out_dir must be refused
        outside_target = tmp_path / 'outside.json'
        outside_target.write_text('DO NOT OVERWRITE', encoding='utf-8')
        guarded_dir = tmp_path / 'guarded-out'
        guarded_dir.mkdir()
        os.symlink(outside_target, guarded_dir / 'overview.json')
        with pytest.raises(VC.Loi, match='symlink'):
            VSC.write_scan_pack(res, guarded_dir, render=False)
        assert outside_target.read_text(encoding='utf-8') == 'DO NOT OVERWRITE'

