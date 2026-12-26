"""Zero-dependency Repo-to-Architecture Scanner (`ve.py --scan <repo_dir>`).

Scans any local code repository using 100% Python 3 stdlib and existing repo importers
to produce a living Architecture Pack of schema-valid Excalidraw specs:

  1. `overview`     — Synthesized System & Stack Architecture (clients, entrypoints,
                      gateways, services, workers, data stores, messaging, AI/obs)
  2. `module-deps`  — Clean internal module/package dependency DAG via static AST/import
                      analysis (Python `ast.parse`, TS/JS relative imports, Go `go.mod`),
                      automatically grouped by package/directory when file count exceeds
                      `max_modules` (default 14)
  3. `erd`          — Imported from `schema.prisma` or SQL DDL (`CREATE TABLE`)
  4. `ci-cd`        — Imported from primary `.github/workflows/*.yml`
  5. `infra`        — Imported from `docker-compose.yml`, Kubernetes YAML, or Terraform
  6. `api`          — Imported from OpenAPI 3.x / Swagger 2.0 specs

Security & performance guarantees:
  - Skips heavy/ignored directories (`.git`, `node_modules`, `.venv`, `dist`, `build`, etc.)
  - Never follows directory symlinks (`followlinks=False`) and rejects symlinks escaping
    `repo_root` via `resolve().is_relative_to(repo_root)`
  - Strictly caps total files scanned (`max_files=5000`) and file read size
    (`max_file_bytes=512*1024`)
  - Validates every emitted spec via `ve_schema.validate_spec(..., strict_keys=True)`
"""
from __future__ import annotations

import ast
from collections import Counter, OrderedDict, defaultdict
import copy
from dataclasses import dataclass, field
import functools
import html as _html
import json
import os
import pathlib
import re
import stat
import sys
import tempfile
import time
from typing import Any, Callable, Sequence
import xml.etree.ElementTree as ET

try:
    import tomllib  # Python 3.11+ stdlib
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_components as VC  # noqa: E402
import ve_core as _vc  # noqa: E402
from ve_core import COT, GOC_WEB, Loi, RenderContext, chet  # noqa: E402
import ve_fs_guard as _vfg  # noqa: E402
import ve_importers as _vi  # noqa: E402
import ve_importers_infra as _vii  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_yaml as _vy  # noqa: E402


# ───────────────────────── Constants & Hardening Defaults ─────────────────────────

IGNORED_DIRS: frozenset[str] = frozenset({
    '.git',
    'node_modules',
    '.venv',
    'venv',
    '__pycache__',
    '.pytest_cache',
    'dist',
    'build',
    '.next',
    '.nuxt',
    '.cache',
    'target',
    'vendor',
    '.terraform',
    'coverage',
    '.tox',
    '.mypy_cache',
    '.ruff_cache',
    '.eggs',
    '.hg',
    '.svn',
    '.ssh',
    '.gnupg',
    '.aws',
    '.kube',
    '.docker',
    '.azure',
    '.config',
    '.secrets',
})

TEST_DIR_NAMES: frozenset[str] = frozenset({
    'tests',
    'test',
    '__tests__',
    'spec',
    'specs',
    'evals',
    'testdata',
    'fixtures',
    '__mocks__',
})

DEFAULT_MAX_FILES: int = 5000
DEFAULT_MAX_FILE_BYTES: int = 512 * 1024
DEFAULT_MAX_MODULES: int = 14
MAX_WALK_WARNINGS: int = 50

VALID_DIAGRAM_SLUGS: tuple[str, ...] = (
    'overview',
    'module-deps',
    'erd',
    'ci-cd',
    'infra',
    'api',
)

DIAGRAM_TITLES: dict[str, str] = {
    'overview': 'System & Stack Overview',
    'module-deps': 'Module Dependencies',
    'erd': 'Data Model (ERD)',
    'ci-cd': 'CI/CD Pipeline',
    'infra': 'Infrastructure Topology',
    'api': 'API Surface',
}

_LANGUAGE_BY_EXT: dict[str, str] = {
    '.py': 'Python',
    '.ts': 'TypeScript',
    '.tsx': 'TypeScript',
    '.mts': 'TypeScript',
    '.cts': 'TypeScript',
    '.js': 'JavaScript',
    '.jsx': 'JavaScript',
    '.mjs': 'JavaScript',
    '.cjs': 'JavaScript',
    '.go': 'Go',
    '.rs': 'Rust',
    '.java': 'Java',
    '.kt': 'Kotlin',
    '.kts': 'Kotlin',
    '.rb': 'Ruby',
    '.cs': 'C#',
    '.php': 'PHP',
    '.swift': 'Swift',
    '.cpp': 'C++',
    '.cc': 'C++',
    '.cxx': 'C++',
    '.c': 'C',
    '.h': 'C/C++',
    '.hpp': 'C++',
    '.sql': 'SQL',
    '.ddl': 'SQL',
    '.prisma': 'Prisma',
    '.tf': 'Terraform',
    '.sh': 'Shell',
    '.bash': 'Shell',
}

_JS_TS_EXTS: tuple[str, ...] = ('.ts', '.tsx', '.mts', '.cts', '.js', '.jsx', '.mjs', '.cjs')
_PY_STDLIB: frozenset[str] = frozenset(getattr(sys, 'stdlib_module_names', ()))

_BELOW_LABEL_FAMILIES: frozenset[str] = frozenset({
    'db', 'bucket', 'person', 'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster',
})
_NO_SUB_FAMILIES: frozenset[str] = frozenset({'queue', 'pipe'})

_COMPOSE_NAME_RE = re.compile(r'^(?:docker-)?compose(?:[._-].+)?\.ya?ml$', re.I)
_OPENAPI_NAME_RE = re.compile(r'^(?:.*(?:openapi|swagger).*)\.(?:json|ya?ml)$', re.I)
_TF_JSON_NAME_RE = re.compile(r'(?:terraform|tfstate|tfplan|plan).*\.json$', re.I)
_SQL_CREATE_TABLE_RE = re.compile(
    r'\bCREATE\s+(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\b',
    re.I,
)
_K8S_PATH_HINTS: frozenset[str] = frozenset({
    'k8s', 'kube', 'kubernetes', 'deploy', 'deployments', 'manifests', 'helm', 'charts', 'infra',
})
_GHA_PRIORITY_TOKENS: tuple[str, ...] = (
    'ci', 'test', 'tests', 'build', 'main', 'pipeline', 'deploy', 'release',
)

# Canonical dependency -> (display_name, role, canonical_preset)
# Every preset here MUST exist in ve_components.PRESETS.
_NPM_TECH_MAP: dict[str, tuple[str, str, str]] = {
    'next': ('Next.js', 'client', 'nextjs'),
    'react': ('React', 'client', 'react'),
    'vue': ('Vue', 'client', 'vue'),
    'nuxt': ('Nuxt', 'client', 'vue'),
    '@angular/core': ('Angular', 'client', 'angular'),
    'svelte': ('Svelte', 'client', 'webapp'),
    '@sveltejs/kit': ('SvelteKit', 'client', 'webapp'),
    'react-native': ('React Native', 'client', 'mobile'),
    'express': ('Express', 'backend', 'nodejs'),
    'fastify': ('Fastify', 'backend', 'nodejs'),
    '@nestjs/core': ('NestJS', 'backend', 'nestjs'),
    'koa': ('Koa', 'backend', 'nodejs'),
    'hono': ('Hono', 'backend', 'nodejs'),
    'graphql': ('GraphQL', 'gateway', 'graphql'),
    '@apollo/server': ('Apollo GraphQL', 'gateway', 'graphql'),
    'apollo-server': ('Apollo GraphQL', 'gateway', 'graphql'),
    'prisma': ('Prisma', 'orm', 'prisma'),
    '@prisma/client': ('Prisma', 'orm', 'prisma'),
    'pg': ('PostgreSQL', 'database', 'postgres'),
    'postgres': ('PostgreSQL', 'database', 'postgres'),
    'mysql': ('MySQL', 'database', 'mysql'),
    'mysql2': ('MySQL', 'database', 'mysql'),
    'mariadb': ('MariaDB', 'database', 'mariadb'),
    'sqlite3': ('SQLite', 'database', 'sqlite'),
    'better-sqlite3': ('SQLite', 'database', 'sqlite'),
    'mongodb': ('MongoDB', 'database', 'mongodb'),
    'mongoose': ('MongoDB', 'database', 'mongodb'),
    'typeorm': ('TypeORM', 'orm', 'sql'),
    'sequelize': ('Sequelize', 'orm', 'sql'),
    'drizzle-orm': ('Drizzle ORM', 'orm', 'sql'),
    'knex': ('Knex SQL', 'orm', 'sql'),
    'redis': ('Redis', 'cache', 'redis'),
    'ioredis': ('Redis', 'cache', 'redis'),
    'bullmq': ('BullMQ', 'queue', 'bullmq'),
    'bull': ('BullMQ', 'queue', 'bullmq'),
    'kafkajs': ('Kafka', 'queue', 'kafka'),
    'node-rdkafka': ('Kafka', 'queue', 'kafka'),
    'amqplib': ('RabbitMQ', 'queue', 'rabbitmq'),
    'nats': ('NATS', 'queue', 'nats'),
    '@aws-sdk/client-s3': ('AWS S3', 'storage', 's3'),
    '@aws-sdk/client-sqs': ('AWS SQS', 'queue', 'sqs'),
    '@aws-sdk/client-dynamodb': ('DynamoDB', 'database', 'dynamodb'),
    '@elastic/elasticsearch': ('Elasticsearch', 'database', 'elasticsearch'),
    '@opensearch-project/opensearch': ('OpenSearch', 'database', 'opensearch'),
    '@clickhouse/client': ('ClickHouse', 'database', 'clickhouse'),
    'socket.io': ('Socket.IO', 'realtime', 'socketio'),
    'ws': ('WebSocket', 'realtime', 'websocket'),
    'openai': ('OpenAI', 'ai', 'openai'),
    '@anthropic-ai/sdk': ('Anthropic', 'ai', 'anthropic'),
    'langchain': ('LangChain', 'ai', 'langchain'),
    '@langchain/core': ('LangChain', 'ai', 'langchain'),
    '@modelcontextprotocol/sdk': ('MCP Server', 'entrypoint', 'mcp'),
    'playwright': ('Playwright', 'runtime', 'browser'),
    '@playwright/test': ('Playwright', 'runtime', 'browser'),
    '@excalidraw/excalidraw': ('Excalidraw', 'tool', 'webapp'),
    'esbuild': ('esbuild', 'tool', 'nodejs'),
    'vite': ('Vite', 'tool', 'nodejs'),
    'webpack': ('Webpack', 'tool', 'nodejs'),
    '@sentry/node': ('Sentry', 'observability', 'sentry'),
    '@sentry/nextjs': ('Sentry', 'observability', 'sentry'),
    '@opentelemetry/api': ('OpenTelemetry', 'observability', 'opentelemetry'),
    'prom-client': ('Prometheus', 'observability', 'prometheus'),
    'stripe': ('Stripe', 'external', 'stripe'),
}

_PY_TECH_MAP: dict[str, tuple[str, str, str]] = {
    'fastapi': ('FastAPI', 'backend', 'fastapi'),
    'django': ('Django', 'backend', 'python'),
    'flask': ('Flask', 'backend', 'python'),
    'starlette': ('Starlette', 'backend', 'python'),
    'litestar': ('Litestar', 'backend', 'python'),
    'aiohttp': ('aiohttp', 'backend', 'python'),
    'tornado': ('Tornado', 'backend', 'python'),
    'uvicorn': ('Uvicorn', 'tool', 'python'),
    'gunicorn': ('Gunicorn', 'tool', 'python'),
    'celery': ('Celery', 'worker', 'celery'),
    'dramatiq': ('Dramatiq', 'worker', 'worker'),
    'rq': ('RQ Worker', 'worker', 'worker'),
    'temporalio': ('Temporal', 'worker', 'temporal'),
    'apache-airflow': ('Airflow', 'worker', 'airflow'),
    'airflow': ('Airflow', 'worker', 'airflow'),
    'sqlalchemy': ('SQLAlchemy', 'orm', 'sql'),
    'sqlmodel': ('SQLModel', 'orm', 'sql'),
    'alembic': ('Alembic', 'tool', 'sql'),
    'psycopg': ('PostgreSQL', 'database', 'postgres'),
    'psycopg2': ('PostgreSQL', 'database', 'postgres'),
    'psycopg2-binary': ('PostgreSQL', 'database', 'postgres'),
    'asyncpg': ('PostgreSQL', 'database', 'postgres'),
    'pymysql': ('MySQL', 'database', 'mysql'),
    'mysqlclient': ('MySQL', 'database', 'mysql'),
    'pymongo': ('MongoDB', 'database', 'mongodb'),
    'motor': ('MongoDB', 'database', 'mongodb'),
    'redis': ('Redis', 'cache', 'redis'),
    'aioredis': ('Redis', 'cache', 'redis'),
    'kafka-python': ('Kafka', 'queue', 'kafka'),
    'confluent-kafka': ('Kafka', 'queue', 'kafka'),
    'aiokafka': ('Kafka', 'queue', 'kafka'),
    'pika': ('RabbitMQ', 'queue', 'rabbitmq'),
    'aio-pika': ('RabbitMQ', 'queue', 'rabbitmq'),
    'nats-py': ('NATS', 'queue', 'nats'),
    'elasticsearch': ('Elasticsearch', 'database', 'elasticsearch'),
    'opensearch-py': ('OpenSearch', 'database', 'opensearch'),
    'clickhouse-connect': ('ClickHouse', 'database', 'clickhouse'),
    'qdrant-client': ('Qdrant', 'database', 'qdrant'),
    'pinecone': ('Pinecone', 'database', 'pinecone'),
    'pinecone-client': ('Pinecone', 'database', 'pinecone'),
    'pymilvus': ('Milvus', 'database', 'milvus'),
    'chromadb': ('ChromaDB', 'database', 'vectordb'),
    'neo4j': ('Neo4j', 'database', 'neo4j'),
    'boto3': ('AWS S3', 'storage', 's3'),
    'playwright': ('Playwright', 'runtime', 'browser'),
    'openai': ('OpenAI', 'ai', 'openai'),
    'anthropic': ('Anthropic', 'ai', 'anthropic'),
    'langchain': ('LangChain', 'ai', 'langchain'),
    'torch': ('PyTorch', 'ai', 'pytorch'),
    'mcp': ('MCP Server', 'entrypoint', 'mcp'),
    'fastmcp': ('MCP Server', 'entrypoint', 'mcp'),
    'grpcio': ('gRPC', 'backend', 'grpc'),
    'strawberry-graphql': ('GraphQL', 'gateway', 'graphql'),
    'graphene': ('GraphQL', 'gateway', 'graphql'),
    'prometheus-client': ('Prometheus', 'observability', 'prometheus'),
    'opentelemetry-api': ('OpenTelemetry', 'observability', 'opentelemetry'),
    'opentelemetry-sdk': ('OpenTelemetry', 'observability', 'opentelemetry'),
    'sentry-sdk': ('Sentry', 'observability', 'sentry'),
    'stripe': ('Stripe', 'external', 'stripe'),
    'pytest': ('Pytest', 'tool', 'python'),
}

_GO_TECH_PATTERNS: list[tuple[str, tuple[str, str, str]]] = [
    ('github.com/gin-gonic/gin', ('Gin', 'backend', 'go')),
    ('github.com/labstack/echo', ('Echo', 'backend', 'go')),
    ('github.com/gofiber/fiber', ('Fiber', 'backend', 'go')),
    ('github.com/go-chi/chi', ('Chi', 'backend', 'go')),
    ('github.com/gorilla/mux', ('Gorilla Mux', 'backend', 'go')),
    ('google.golang.org/grpc', ('gRPC', 'backend', 'grpc')),
    ('github.com/jackc/pgx', ('PostgreSQL', 'database', 'postgres')),
    ('github.com/lib/pq', ('PostgreSQL', 'database', 'postgres')),
    ('gorm.io/driver/postgres', ('PostgreSQL', 'database', 'postgres')),
    ('gorm.io/driver/mysql', ('MySQL', 'database', 'mysql')),
    ('gorm.io/gorm', ('GORM', 'orm', 'sql')),
    ('github.com/redis/go-redis', ('Redis', 'cache', 'redis')),
    ('github.com/go-redis/redis', ('Redis', 'cache', 'redis')),
    ('github.com/segmentio/kafka-go', ('Kafka', 'queue', 'kafka')),
    ('github.com/ibm/sarama', ('Kafka', 'queue', 'kafka')),
    ('github.com/nats-io/nats.go', ('NATS', 'queue', 'nats')),
    ('github.com/rabbitmq/amqp091-go', ('RabbitMQ', 'queue', 'rabbitmq')),
    ('go.mongodb.org/mongo-driver', ('MongoDB', 'database', 'mongodb')),
    ('go.opentelemetry.io/otel', ('OpenTelemetry', 'observability', 'opentelemetry')),
    ('github.com/prometheus/client_golang', ('Prometheus', 'observability', 'prometheus')),
]

_RUST_TECH_MAP: dict[str, tuple[str, str, str]] = {
    'actix-web': ('Actix Web', 'backend', 'rust'),
    'axum': ('Axum', 'backend', 'rust'),
    'rocket': ('Rocket', 'backend', 'rust'),
    'warp': ('Warp', 'backend', 'rust'),
    'tonic': ('Tonic gRPC', 'backend', 'grpc'),
    'sqlx': ('SQLx', 'orm', 'sql'),
    'diesel': ('Diesel', 'orm', 'sql'),
    'sea-orm': ('SeaORM', 'orm', 'sql'),
    'tokio-postgres': ('PostgreSQL', 'database', 'postgres'),
    'redis': ('Redis', 'cache', 'redis'),
    'rdkafka': ('Kafka', 'queue', 'kafka'),
    'mongodb': ('MongoDB', 'database', 'mongodb'),
    'tokio': ('Tokio', 'tool', 'rust'),
}

_JAVA_TECH_PATTERNS: list[tuple[str, tuple[str, str, str]]] = [
    ('spring-boot', ('Spring Boot', 'backend', 'spring')),
    ('springframework', ('Spring', 'backend', 'spring')),
    ('quarkus', ('Quarkus', 'backend', 'java')),
    ('micronaut', ('Micronaut', 'backend', 'java')),
    ('postgresql', ('PostgreSQL', 'database', 'postgres')),
    ('mysql-connector', ('MySQL', 'database', 'mysql')),
    ('mongodb', ('MongoDB', 'database', 'mongodb')),
    ('lettuce', ('Redis', 'cache', 'redis')),
    ('jedis', ('Redis', 'cache', 'redis')),
    ('spring-data-redis', ('Redis', 'cache', 'redis')),
    ('kafka', ('Kafka', 'queue', 'kafka')),
    ('amqp', ('RabbitMQ', 'queue', 'rabbitmq')),
]

# Non-runtime / build tools kept in `frameworks` metadata but not emitted as standalone service boxes
_NON_NODE_ROLES: frozenset[str] = frozenset({'tool', 'orm'})


# ───────────────────────── Public Data Structures ─────────────────────────

@dataclass
class RepoInventory:
    """Structured discovery inventory of a scanned repository."""

    repo_root: pathlib.Path
    repo_name: str
    languages: dict[str, int] = field(default_factory=dict)
    frameworks: list[str] = field(default_factory=list)
    detected_tech: list[dict[str, str]] = field(default_factory=list)
    manifests: dict[str, list[str]] = field(default_factory=dict)
    artifacts: dict[str, list[str]] = field(default_factory=lambda: {
        'compose': [],
        'k8s': [],
        'gha': [],
        'prisma': [],
        'sql': [],
        'openapi': [],
        'terraform': [],
    })
    entrypoints: list[dict[str, str]] = field(default_factory=list)
    services: list[dict[str, str]] = field(default_factory=list)
    modules: list[dict[str, Any]] = field(default_factory=list)
    module_edges: list[dict[str, Any]] = field(default_factory=list)
    module_count: int = 0
    grouped_modules: bool = False
    files_scanned: int = 0
    files_skipped: int = 0
    symlinks_skipped: int = 0
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            'repoRoot': str(self.repo_root),
            'repoName': self.repo_name,
            'languages': dict(self.languages),
            'frameworks': list(self.frameworks),
            'detectedTech': [dict(t) for t in self.detected_tech],
            'manifests': {k: list(v) for k, v in self.manifests.items()},
            'artifacts': {k: list(v) for k, v in self.artifacts.items()},
            'entrypoints': [dict(ep) for ep in self.entrypoints],
            'services': [dict(s) for s in self.services],
            'modules': [dict(m) for m in self.modules],
            'moduleEdges': [dict(e) for e in self.module_edges],
            'moduleCount': self.module_count,
            'groupedModules': self.grouped_modules,
            'filesScanned': self.files_scanned,
            'filesSkipped': self.files_skipped,
            'symlinksSkipped': self.symlinks_skipped,
            'truncated': self.truncated,
            'warnings': list(self.warnings),
        }


@dataclass
class ScanResult:
    """Complete Living Architecture Pack produced by `scan_repository`."""

    inventory: RepoInventory
    diagrams: dict[str, dict[str, Any]] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    elapsed_ms: float = 0.0

    def to_dict(self, *, include_specs: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {
            'inventory': self.inventory.to_dict(),
            'diagramSlugs': list(self.diagrams.keys()),
            'sources': dict(self.sources),
            'warnings': list(self.warnings),
            'elapsedMs': round(self.elapsed_ms, 2),
        }
        if include_specs:
            out['diagrams'] = {k: copy.deepcopy(v) for k, v in self.diagrams.items()}
        return out

    def format_markdown_index(
        self,
        out_dir: str | pathlib.Path | None = None,
        *,
        md_dir: str | pathlib.Path | None = None,
        svg_only: bool = False,
        title: str | None = None,
    ) -> str:
        """Render a clean `ARCHITECTURE.md` index with GitHub light/dark `<picture>` tags."""
        inv = self.inventory
        raw_heading = title or f'{inv.repo_name} — Architecture'
        esc_heading = _escape_md_text(raw_heading)
        prefix = _compute_asset_prefix(out_dir, md_dir)

        lines: list[str] = [
            f'# {esc_heading}',
            '',
            '> Auto-generated Living Architecture Pack by `ve.py --scan`.',
            '',
        ]

        # Repository snapshot summary
        lang_str = ', '.join(f'{_escape_md_text(k)} ({v})' for k, v in list(inv.languages.items())[:6]) or 'None detected'
        fw_str = ', '.join(_escape_md_text(fw) for fw in inv.frameworks[:10]) or 'None detected'
        lines.append('## Repository Snapshot')
        lines.append('')
        lines.append(f'- **Repository**: {_escape_md_code(inv.repo_name)}')
        lines.append(f'- **Languages**: {lang_str}')
        lines.append(f'- **Stack & Frameworks**: {fw_str}')
        lines.append(
            f'- **Scanned**: {inv.files_scanned} file(s) · '
            f'{inv.module_count} source module(s) · '
            f'{len(self.diagrams)} diagram(s) generated'
        )
        lines.append('')

        if not self.diagrams:
            lines.append('_No diagrams were generated for this repository._')
            lines.append('')
            return '\n'.join(lines)

        # Quick index table
        lines.append('## Diagrams')
        lines.append('')
        lines.append('| Diagram | Source | Spec |')
        lines.append('| --- | --- | --- |')
        for slug, spec in self.diagrams.items():
            d_title = str(spec.get('title') or DIAGRAM_TITLES.get(slug, slug))
            esc_title = _escape_md_text(d_title)
            anchor = _slugify_anchor(d_title)
            src_note = self.sources.get(slug, 'synthesized')
            spec_link = f'{prefix}{slug}.json'
            lines.append(f'| [{esc_title}](#{anchor}) | {_escape_md_code(src_note)} | [`{slug}.json`]({spec_link}) |')
        lines.append('')

        # Per-diagram sections with light/dark <picture> embeds
        for slug, spec in self.diagrams.items():
            d_title = str(spec.get('title') or DIAGRAM_TITLES.get(slug, slug))
            esc_title = _escape_md_text(d_title)
            src_note = self.sources.get(slug, 'synthesized')
            clean_alt = re.sub(r'[\r\n]+', ' ', d_title).strip()
            esc_alt = _html.escape(clean_alt, quote=True)
            spec_href = f'{prefix}{slug}.json'
            exca_href = f'{prefix}{slug}.excalidraw'

            lines.append(f'## {esc_title}')
            lines.append('')
            lines.append(f'_Source: {_escape_md_code(src_note)} · Spec: [`{slug}.json`]({spec_href}) · Editable: [`{slug}.excalidraw`]({exca_href})_')
            lines.append('')
            if svg_only:
                svg_src = _html.escape(f'{prefix}{slug}.svg', quote=True)
                lines.append('<picture>')
                lines.append(f'  <source media="(prefers-color-scheme: dark)" srcset="{svg_src}">')
                lines.append(f'  <source media="(prefers-color-scheme: light)" srcset="{svg_src}">')
                lines.append(f'  <img alt="{esc_alt}" src="{svg_src}">')
                lines.append('</picture>')
            else:
                dark_src = _html.escape(f'{prefix}{slug}-dark.png', quote=True)
                light_src = _html.escape(f'{prefix}{slug}-light.png', quote=True)
                lines.append('<picture>')
                lines.append(f'  <source media="(prefers-color-scheme: dark)" srcset="{dark_src}">')
                lines.append(f'  <source media="(prefers-color-scheme: light)" srcset="{light_src}">')
                lines.append(f'  <img alt="{esc_alt}" src="{light_src}">')
                lines.append('</picture>')
            lines.append('')

        if self.warnings:
            lines.append('## Scan Notes')
            lines.append('')
            for w in self.warnings[:20]:
                lines.append(f'- {_escape_md_text(w)}')
            lines.append('')

        return '\n'.join(lines)


# ───────────────────────── Small General Helpers ─────────────────────────

def _escape_md_text(val: Any) -> str:
    """Escape Markdown special characters (`#`, `` ` ``, `|`, `[`, `]`, `<`, `>`, newlines) in untrusted text."""
    raw = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+', '', str(val if val is not None else ''))
    raw = re.sub(r'[\r\n]+', ' ', raw).strip()
    return (
        raw.replace('\\', '\\\\')
        .replace('#', '\\#')
        .replace('`', '\\`')
        .replace('|', '\\|')
        .replace('[', '\\[')
        .replace(']', '\\]')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
    )


def _escape_md_code(val: Any) -> str:
    """Render untrusted text safely inside `<code>...</code>` without backtick/table/heading breakout."""
    raw = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+', '', str(val if val is not None else ''))
    raw = re.sub(r'[\r\n]+', ' ', raw).strip()
    esc = _html.escape(raw, quote=True)
    esc = (
        esc.replace('|', '&#124;')
        .replace('#', '&#35;')
        .replace('`', '&#96;')
        .replace('[', '&#91;')
        .replace(']', '&#93;')
    )
    return f'<code>{esc}</code>'


_validate_out_dir_no_symlinks = functools.partial(
    _vfg.validate_no_symlink_path,
    label='out_dir',
)

def _slugify_anchor(text: str) -> str:
    s = re.sub(r'[^\w\s-]', '', text.lower()).strip()
    return re.sub(r'[\s]+', '-', s)


def _compute_asset_prefix(
    out_dir: str | pathlib.Path | None,
    md_dir: str | pathlib.Path | None,
) -> str:
    if out_dir is None:
        return ''
    if md_dir is not None:
        rel = os.path.relpath(str(pathlib.Path(out_dir).resolve()), str(pathlib.Path(md_dir).resolve()))
        rel_posix = pathlib.PurePath(rel).as_posix()
        return '' if rel_posix in ('', '.') else rel_posix.rstrip('/') + '/'
    p = pathlib.Path(out_dir)
    if p.is_absolute():
        return ''
    norm = pathlib.PurePosixPath(str(out_dir).replace('\\', '/')).as_posix().strip('/')
    return '' if norm in ('', '.') else norm + '/'


def _sanitize_id(raw: str, used: set[str] | None = None, prefix: str = 'n') -> str:
    s = re.sub(r'[^a-zA-Z0-9_-]+', '_', str(raw or '').strip()).strip('_-')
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


def _sanitize_slug(raw: str) -> str:
    s = re.sub(r'[^a-zA-Z0-9_-]+', '-', str(raw or '').strip()).strip('-_')
    if not s:
        raise ValueError(f'invalid diagram slug: {raw!r}')
    return s


def _trunc(s: str, max_len: int) -> str:
    cleaned = re.sub(r'\s+', ' ', str(s or '')).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max(1, max_len - 1)].rstrip() + '…'


def _est_text_w(txt: str, sz: int = 16) -> float:
    if not txt:
        return 0.0
    return max(
        (sum(0.66 if ch.isupper() else 0.54 for ch in line) for line in str(txt).split('\n')),
        default=0.0,
    ) * sz


def _canon_preset(key: str | None) -> str | None:
    if not key:
        return None
    canon, entry = VC.resolve_preset(key)
    if canon and entry and canon in VC.PRESETS:
        return canon
    return None


def _is_test_path(rel_posix: str) -> bool:
    parts = [p.lower() for p in rel_posix.split('/') if p]
    if any(seg in TEST_DIR_NAMES for seg in parts[:-1]):
        return True
    if not parts:
        return False
    fname = parts[-1]
    if fname == 'conftest.py':
        return True
    if fname.startswith('test_') and fname.endswith('.py'):
        return True
    if fname.endswith(('_test.py', '_test.go', '.test.ts', '.spec.ts', '.test.tsx', '.spec.tsx',
                       '.test.js', '.spec.js', '.test.jsx', '.spec.jsx')):
        return True
    return False


def _ensure_within_dir(file_path: pathlib.Path, parent_dir: pathlib.Path) -> pathlib.Path:
    """Verify `file_path` stays strictly inside `parent_dir` and traverses zero symlinks."""
    resolved_parent = parent_dir.resolve()
    try:
        st_target = os.lstat(file_path)
    except FileNotFoundError:
        st_target = None
    except OSError as exc:
        chet(f'refusing to write unsafe path ({file_path}): {exc}')
    if st_target is not None and stat.S_ISLNK(st_target.st_mode):
        chet(f'refusing to write through symlink: {file_path}')

    raw_parent = pathlib.Path(os.path.abspath(str(parent_dir)))
    raw_file = pathlib.Path(os.path.abspath(str(file_path)))
    for base_cand in (resolved_parent, raw_parent):
        if raw_file.is_relative_to(base_cand):
            cur = base_cand
            for part in raw_file.relative_to(base_cand).parts:
                cur = cur / part
                try:
                    st_cur = os.lstat(cur)
                except FileNotFoundError:
                    break
                except OSError as exc:
                    chet(f'refusing to write unsafe path ({cur}): {exc}')
                if stat.S_ISLNK(st_cur.st_mode):
                    chet(f'refusing to write through symlink: {cur}')
            break

    resolved_file = file_path.resolve()
    if not resolved_file.is_relative_to(resolved_parent) or resolved_file == resolved_parent:
        chet(f'refusing to write outside output directory: {file_path}')
    return resolved_file


def _read_bounded_text(
    file_path: pathlib.Path,
    size_hint: int,
    max_file_bytes: int,
) -> str | None:
    """Safely read up to `max_file_bytes` UTF-8 text; return None for oversized/binary/unreadable files."""
    if size_hint > max_file_bytes:
        return None
    try:
        with file_path.open('rb') as fh:
            data = fh.read(max_file_bytes + 1)
    except OSError:
        return None
    if len(data) > max_file_bytes:
        return None
    if b'\x00' in data:
        return None
    return data.decode('utf-8', errors='replace')


def _safe_read_repo_file(
    repo_root: pathlib.Path,
    rel_posix: str,
    max_file_bytes: int,
) -> str | None:
    """Re-verify symlink confinement before reading an artifact file inside `repo_root`."""
    fp = repo_root / rel_posix
    try:
        st = os.lstat(fp)
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return None
    try:
        resolved = fp.resolve(strict=True)
    except OSError:
        return None
    if not resolved.is_relative_to(repo_root):
        return None
    return _read_bounded_text(resolved, int(st.st_size), max_file_bytes)


# ───────────────────────── Safe Bounded Directory Walker ─────────────────────────

def _walk_repo_files(
    repo_root: pathlib.Path,
    *,
    max_files: int,
    warnings: list[str],
) -> tuple[list[tuple[pathlib.Path, str, int]], int, int, int, bool]:
    """Walk `repo_root` safely without following symlinks and skipping heavy/ignored dirs.

    Returns `(files, files_scanned, files_skipped, symlinks_skipped, truncated)`.
    Each item in `files` is `(abs_path, rel_posix, size_bytes)`.
    """
    files: list[tuple[pathlib.Path, str, int]] = []
    files_scanned = 0
    files_skipped = 0
    symlinks_skipped = 0
    truncated = False
    entries_visited = 0
    max_entries = max(1, max_files * 5)
    warnings_capped = False

    def _add_warn(msg: str) -> None:
        nonlocal warnings_capped
        if len(warnings) < MAX_WALK_WARNINGS - 1:
            warnings.append(msg)
        elif not warnings_capped:
            warnings_capped = True
            warnings.append(f'Additional scan warnings omitted (cap {MAX_WALK_WARNINGS}).')

    for root_s, dirnames, filenames in os.walk(repo_root, topdown=True, followlinks=False):
        cur_dir = pathlib.Path(root_s)
        # Deterministic traversal order
        dirnames.sort(key=lambda s: (s.lower(), s))
        filenames.sort(key=lambda s: (s.lower(), s))

        kept_dirs: list[str] = []
        for d in dirnames:
            if entries_visited >= max_entries:
                truncated = True
                _add_warn(f'Reached max visited entries cap ({max_entries}); remaining entries skipped.')
                dirnames.clear()
                return files, files_scanned, files_skipped, symlinks_skipped, truncated
            entries_visited += 1
            if d in IGNORED_DIRS or d.endswith('.egg-info'):
                continue
            d_path = cur_dir / d
            try:
                st = os.lstat(d_path)
            except OSError:
                files_skipped += 1
                continue
            if stat.S_ISLNK(st.st_mode):
                symlinks_skipped += 1
                rel_d = d_path.relative_to(repo_root).as_posix()
                try:
                    resolved = d_path.resolve(strict=True)
                    escapes = not resolved.is_relative_to(repo_root)
                except OSError:
                    escapes = True
                if escapes:
                    _add_warn(f'Skipped symlink directory escaping repo root: {rel_d}')
                continue
            if not stat.S_ISDIR(st.st_mode):
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in filenames:
            if files_scanned >= max_files:
                truncated = True
                _add_warn(f'Reached max_files cap ({max_files}); remaining files skipped.')
                dirnames.clear()
                return files, files_scanned, files_skipped, symlinks_skipped, truncated
            if entries_visited >= max_entries:
                truncated = True
                _add_warn(f'Reached max visited entries cap ({max_entries}); remaining entries skipped.')
                dirnames.clear()
                return files, files_scanned, files_skipped, symlinks_skipped, truncated
            entries_visited += 1

            f_path = cur_dir / fname
            try:
                st = os.lstat(f_path)
            except OSError:
                files_skipped += 1
                continue

            if stat.S_ISLNK(st.st_mode):
                symlinks_skipped += 1
                files_skipped += 1
                rel_f = f_path.relative_to(repo_root).as_posix()
                try:
                    resolved = f_path.resolve(strict=True)
                    escapes = not resolved.is_relative_to(repo_root)
                except OSError:
                    escapes = True
                if escapes:
                    _add_warn(f'Skipped symlink file escaping repo root: {rel_f}')
                continue

            if not stat.S_ISREG(st.st_mode):
                continue

            files_scanned += 1
            rel_posix = f_path.relative_to(repo_root).as_posix()
            files.append((f_path, rel_posix, int(st.st_size)))

    return files, files_scanned, files_skipped, symlinks_skipped, truncated


# ───────────────────────── Manifest & Tech Stack Parsers ─────────────────────────

def _add_tech(
    tech_by_key: OrderedDict[str, dict[str, str]],
    frameworks: list[str],
    *,
    name: str,
    role: str,
    preset: str,
    source: str,
) -> None:
    canon = _canon_preset(preset) or 'service'
    if name not in frameworks:
        frameworks.append(name)
    key = f'{role}:{canon}:{name.lower()}'
    if key not in tech_by_key:
        tech_by_key[key] = {
            'key': key,
            'name': name,
            'role': role,
            'preset': canon,
            'source': source,
        }


def _parse_package_json(
    text: str,
    rel_posix: str,
    tech_by_key: OrderedDict[str, dict[str, str]],
    frameworks: list[str],
    entrypoints: list[dict[str, str]],
    repo_name_candidates: list[tuple[int, str]],
) -> None:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return
    if not isinstance(data, dict):
        return
    depth = rel_posix.count('/')
    raw_name = data.get('name')
    if isinstance(raw_name, str) and raw_name.strip():
        clean_name = raw_name.strip().split('/')[-1]
        repo_name_candidates.append((depth, clean_name))

    deps: dict[str, Any] = {}
    for sec in ('dependencies', 'devDependencies', 'peerDependencies'):
        sec_obj = data.get(sec)
        if isinstance(sec_obj, dict):
            deps.update(sec_obj)

    for dep_name in sorted(deps.keys()):
        low = dep_name.strip().lower()
        hit = _NPM_TECH_MAP.get(low)
        if hit:
            _add_tech(tech_by_key, frameworks, name=hit[0], role=hit[1], preset=hit[2], source=rel_posix)

    # CLI binaries declared in package.json `bin`
    bin_val = data.get('bin')
    if isinstance(bin_val, str) and isinstance(raw_name, str) and raw_name.strip():
        bname = raw_name.strip().split('/')[-1]
        entrypoints.append({
            'id': f'cli_{bname}',
            'name': f'{bname} CLI',
            'kind': 'cli',
            'preset': 'cli',
            'source': rel_posix,
        })
    elif isinstance(bin_val, dict):
        for bname in sorted(bin_val.keys()):
            low_b = str(bname).lower()
            is_mcp = 'mcp' in low_b
            entrypoints.append({
                'id': f'ep_{bname}',
                'name': 'MCP Server' if is_mcp else f'{bname} CLI',
                'kind': 'mcp' if is_mcp else 'cli',
                'preset': 'mcp' if is_mcp else 'cli',
                'source': rel_posix,
            })


def _parse_pyproject_toml(
    text: str,
    rel_posix: str,
    tech_by_key: OrderedDict[str, dict[str, str]],
    frameworks: list[str],
    entrypoints: list[dict[str, str]],
    repo_name_candidates: list[tuple[int, str]],
) -> None:
    data: dict[str, Any] = {}
    if tomllib is not None:
        try:
            parsed = tomllib.loads(text)
            if isinstance(parsed, dict):
                data = parsed
        except Exception:
            data = {}
    depth = rel_posix.count('/')
    proj = data.get('project') if isinstance(data.get('project'), dict) else {}
    poetry = (
        data.get('tool', {}).get('poetry', {})
        if isinstance(data.get('tool'), dict) and isinstance(data['tool'].get('poetry'), dict)
        else {}
    )

    pname = proj.get('name') or poetry.get('name')
    if isinstance(pname, str) and pname.strip():
        repo_name_candidates.append((depth, pname.strip()))

    dep_names: list[str] = []
    raw_deps = proj.get('dependencies')
    if isinstance(raw_deps, list):
        for item in raw_deps:
            if isinstance(item, str):
                m = re.match(r'^([A-Za-z0-9_.-]+)', item.strip())
                if m:
                    dep_names.append(m.group(1).lower().replace('_', '-'))
    opt_deps = proj.get('optional-dependencies')
    if isinstance(opt_deps, dict):
        for arr in opt_deps.values():
            if isinstance(arr, list):
                for item in arr:
                    if isinstance(item, str):
                        m = re.match(r'^([A-Za-z0-9_.-]+)', item.strip())
                        if m:
                            dep_names.append(m.group(1).lower().replace('_', '-'))
    p_deps = poetry.get('dependencies')
    if isinstance(p_deps, dict):
        for k in p_deps:
            if str(k).lower() != 'python':
                dep_names.append(str(k).lower().replace('_', '-'))

    for dn in sorted(set(dep_names)):
        hit = _PY_TECH_MAP.get(dn)
        if hit:
            _add_tech(tech_by_key, frameworks, name=hit[0], role=hit[1], preset=hit[2], source=rel_posix)

    scripts = proj.get('scripts') if isinstance(proj.get('scripts'), dict) else {}
    if not scripts and isinstance(poetry.get('scripts'), dict):
        scripts = poetry['scripts']
    for sname, target in sorted(scripts.items()):
        low_s = f'{sname} {target}'.lower()
        is_mcp = 'mcp' in low_s
        entrypoints.append({
            'id': f'ep_{sname}',
            'name': 'MCP Server' if is_mcp else f'{sname} CLI',
            'kind': 'mcp' if is_mcp else 'cli',
            'preset': 'mcp' if is_mcp else 'cli',
            'source': rel_posix,
        })


def _parse_requirements_txt(
    text: str,
    rel_posix: str,
    tech_by_key: OrderedDict[str, dict[str, str]],
    frameworks: list[str],
) -> None:
    for raw_ln in text.splitlines():
        ln = raw_ln.split('#', 1)[0].strip()
        if not ln or ln.startswith(('-', '--')):
            continue
        m = re.match(r'^([A-Za-z0-9_.-]+)', ln)
        if not m:
            continue
        pkg = m.group(1).lower().replace('_', '-')
        hit = _PY_TECH_MAP.get(pkg)
        if hit:
            _add_tech(tech_by_key, frameworks, name=hit[0], role=hit[1], preset=hit[2], source=rel_posix)


def _parse_go_mod(
    text: str,
    rel_posix: str,
    tech_by_key: OrderedDict[str, dict[str, str]],
    frameworks: list[str],
    repo_name_candidates: list[tuple[int, str]],
) -> str | None:
    mod_path: str | None = None
    m_mod = re.search(r'(?m)^\s*module\s+([^\s]+)', text)
    if m_mod:
        mod_path = m_mod.group(1).strip().strip('"')
        depth = rel_posix.count('/')
        repo_name_candidates.append((depth, mod_path.split('/')[-1]))
    low_txt = text.lower()
    for pattern, hit in _GO_TECH_PATTERNS:
        if pattern in low_txt:
            _add_tech(tech_by_key, frameworks, name=hit[0], role=hit[1], preset=hit[2], source=rel_posix)
    return mod_path


def _parse_cargo_toml(
    text: str,
    rel_posix: str,
    tech_by_key: OrderedDict[str, dict[str, str]],
    frameworks: list[str],
    repo_name_candidates: list[tuple[int, str]],
) -> None:
    data: dict[str, Any] = {}
    if tomllib is not None:
        try:
            parsed = tomllib.loads(text)
            if isinstance(parsed, dict):
                data = parsed
        except Exception:
            data = {}
    pkg = data.get('package') if isinstance(data.get('package'), dict) else {}
    if isinstance(pkg.get('name'), str) and pkg['name'].strip():
        repo_name_candidates.append((rel_posix.count('/'), pkg['name'].strip()))
    deps = data.get('dependencies') if isinstance(data.get('dependencies'), dict) else {}
    for dep in sorted(deps.keys()):
        hit = _RUST_TECH_MAP.get(str(dep).lower())
        if hit:
            _add_tech(tech_by_key, frameworks, name=hit[0], role=hit[1], preset=hit[2], source=rel_posix)


def _parse_java_manifest(
    text: str,
    rel_posix: str,
    tech_by_key: OrderedDict[str, dict[str, str]],
    frameworks: list[str],
    repo_name_candidates: list[tuple[int, str]],
) -> None:
    low = text.lower()
    if rel_posix.lower().endswith('.xml') and '<!entity' not in low and '<!doctype' not in low:
        try:
            root = ET.fromstring(text)
            for child in root:
                tag = child.tag.split('}')[-1]
                if tag == 'artifactId' and child.text and child.text.strip():
                    repo_name_candidates.append((rel_posix.count('/'), child.text.strip()))
                    break
        except ET.ParseError:
            pass
    for pattern, hit in _JAVA_TECH_PATTERNS:
        if pattern in low:
            _add_tech(tech_by_key, frameworks, name=hit[0], role=hit[1], preset=hit[2], source=rel_posix)


def _extract_compose_overview_services(text: str, rel_posix: str) -> list[dict[str, str]]:
    """Lightweight extraction of service names & inferred presets from Docker Compose."""
    out: list[dict[str, str]] = []
    try:
        parsed = _vy.parse_yaml(text)
    except Exception:
        return out
    data = parsed if isinstance(parsed, dict) else {}
    services = data.get('services')
    if not isinstance(services, dict):
        return out
    for svc_name, cfg in services.items():
        s_name = str(svc_name).strip()
        if not s_name:
            continue
        image = str(cfg.get('image') or '') if isinstance(cfg, dict) else ''
        preset = _vi.infer_preset(image=image, text=s_name, node_id=s_name, allow_generic=True) or 'docker'
        role = _role_from_preset(preset, s_name)
        out.append({
            'name': s_name,
            'preset': preset,
            'role': role,
            'source': rel_posix,
            'image': image,
        })
    return out


def _extract_k8s_overview_services(text: str, rel_posix: str) -> list[dict[str, str]]:
    """Lightweight extraction of workloads/ingresses from K8s YAML."""
    out: list[dict[str, str]] = []
    try:
        docs = _vii.parse_yaml_docs(text)
    except Exception:
        return out
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        kind = str(doc.get('kind') or '').strip().lower()
        meta = doc.get('metadata') if isinstance(doc.get('metadata'), dict) else {}
        name = str(meta.get('name') or '').strip()
        if not name:
            continue
        if kind == 'ingress':
            out.append({'name': name, 'preset': 'nginx', 'role': 'gateway', 'source': rel_posix})
        elif kind in ('deployment', 'statefulset', 'daemonset', 'cronjob'):
            image = ''
            spec = doc.get('spec') if isinstance(doc.get('spec'), dict) else {}
            if kind == 'cronjob':
                job_tpl = spec.get('jobTemplate') if isinstance(spec.get('jobTemplate'), dict) else {}
                job_spec = job_tpl.get('spec') if isinstance(job_tpl.get('spec'), dict) else {}
                tpl = job_spec.get('template') if isinstance(job_spec.get('template'), dict) else {}
                if not tpl and isinstance(spec.get('template'), dict):
                    tpl = spec['template']
            else:
                tpl = spec.get('template') if isinstance(spec.get('template'), dict) else {}
            pspec = tpl.get('spec') if isinstance(tpl.get('spec'), dict) else {}
            containers = pspec.get('containers')
            if isinstance(containers, list) and containers and isinstance(containers[0], dict):
                image = str(containers[0].get('image') or '')
            preset = _vi.infer_preset(image=image, text=name, node_id=name, allow_generic=True) or 'kubernetes'
            role = _role_from_preset(preset, name)
            out.append({'name': name, 'preset': preset, 'role': role, 'source': rel_posix})
    return out


def _role_from_preset(preset: str, label: str = '') -> str:
    entry = VC.PRESETS.get(preset)
    if not entry:
        return 'backend'
    fam, _w, _h, _dl, props, _grp = entry
    kind = str(props.get('kind') or '').lower()
    low_lab = label.lower()
    if preset == 'mcp':
        return 'entrypoint'
    if fam == 'window':
        return 'entrypoint' if kind == 'terminal' else 'client'
    if fam == 'person':
        return 'client'
    if fam == 'gateway':
        return 'gateway'
    if fam == 'db':
        return 'database'
    if fam == 'cache':
        return 'cache'
    if fam == 'bucket':
        return 'storage'
    if fam in ('queue', 'pipe'):
        return 'queue'
    if fam == 'monitor':
        return 'observability'
    if fam == 'ai':
        return 'ai'
    if fam == 'bus':
        return 'realtime'
    if fam == 'cloud':
        return 'gateway' if kind == 'cdn' else 'external'
    if fam == 'service':
        if kind in ('worker', 'cron', 'etl') or any(tok in low_lab for tok in ('worker', 'consumer', 'celery', 'job')):
            return 'worker'
        return 'backend'
    return 'backend'


# ───────────────────────── Lightweight Static Module Dependency Graph ─────────────────────────

_JS_LINE_COMMENT_RE = re.compile(r'(?m)(^|[^:\\])//[^\n]*')
_JS_IMPORT_FROM_RE = re.compile(
    r"""(?x)
    \b(?:import|export)\s+
    (?:type\s+)?
    (?:
        \{[^}'"]{0,1000}\}\s*from\s*
        | [A-Za-z0-9_$*,\s{}\n]{1,300}?\bfrom\s+
    )
    ['"]([^'"\n]+)['"]
    """
)
_JS_SIDE_EFFECT_IMPORT_RE = re.compile(r"""\bimport\s+['"]([^'"\n]+)['"]""")
_JS_DYN_REQUIRE_RE = re.compile(r"""\b(?:import|require)\s*\(\s*['"]([^'"\n]+)['"]\s*\)""")
_GO_SINGLE_IMPORT_RE = re.compile(r'(?m)^\s*import\s+(?:[A-Za-z0-9_.]+\s+)?"([^"]+)"')
_GO_BLOCK_IMPORT_RE = re.compile(r'import\s*\(([^)]{0,8192})\)')
_GO_BLOCK_START_RE = re.compile(r'\bimport\s*\(')
_GO_LINE_SPEC_RE = re.compile(r'(?:[A-Za-z0-9_.]+\s+)?"([^"]+)"')


def _strip_js_block_comments(source: str) -> str:
    """Strip `/* ... */` block comments in guaranteed O(N) time without regex backtracking."""
    if '/*' not in source:
        return source
    out: list[str] = []
    pos = 0
    n = len(source)
    while pos < n:
        start = source.find('/*', pos)
        if start == -1:
            out.append(source[pos:])
            break
        out.append(source[pos:start])
        end = source.find('*/', start + 2)
        if end == -1:
            out.append(' ')
            break
        out.append(' ')
        pos = end + 2
    return ''.join(out)


_PY_STMT_CONTAINERS: tuple[type[ast.AST], ...] = tuple(
    t for t in (
        ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
        ast.If, ast.For, ast.AsyncFor, ast.While,
        ast.With, ast.AsyncWith, ast.Try, getattr(ast, 'TryStar', None),
        ast.ExceptHandler, getattr(ast, 'Match', None), getattr(ast, 'match_case', None),
    )
    if t is not None
)


def _extract_python_imports(source: str) -> list[tuple[int, str | None, list[str]]]:
    """Parse Python AST and return `[(level, module_or_None, imported_names), ...]`.

    Walks only statement suites (`body`, `orelse`, `handlers`, `finalbody`, `cases`) instead of
    `ast.walk()` so expressions/literals are skipped while still capturing 100% of top-level,
    conditional, and lazy `import`/`from ... import` statements.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, TypeError, RecursionError):
        return []
    out: list[tuple[int, str | None, list[str]]] = []
    stack: list[list[ast.AST]] = [tree.body]
    containers = _PY_STMT_CONTAINERS
    while stack:
        stmts = stack.pop()
        for node in stmts:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name:
                        out.append((0, alias.name, []))
            elif isinstance(node, ast.ImportFrom):
                names = [a.name for a in node.names if a.name and a.name != '*']
                out.append((int(node.level or 0), node.module, names))
            elif isinstance(node, containers):
                # Push child suites in reverse so stack pops preserve top-to-bottom order
                cases = getattr(node, 'cases', None)
                if isinstance(cases, list) and cases:
                    stack.append(cases)
                finalbody = getattr(node, 'finalbody', None)
                if isinstance(finalbody, list) and finalbody:
                    stack.append(finalbody)
                orelse = getattr(node, 'orelse', None)
                if isinstance(orelse, list) and orelse:
                    stack.append(orelse)
                handlers = getattr(node, 'handlers', None)
                if isinstance(handlers, list) and handlers:
                    stack.append(handlers)
                body = getattr(node, 'body', None)
                if isinstance(body, list) and body:
                    stack.append(body)
    return out


def _extract_js_ts_imports(source: str) -> list[str]:
    cleaned = _strip_js_block_comments(source)
    cleaned = _JS_LINE_COMMENT_RE.sub(r'\1', cleaned)
    out: list[str] = []
    for rx in (_JS_IMPORT_FROM_RE, _JS_SIDE_EFFECT_IMPORT_RE, _JS_DYN_REQUIRE_RE):
        for m in rx.finditer(cleaned):
            spec = m.group(1)
            if spec:
                out.append(spec.strip())
    return out


def _extract_go_imports(source: str) -> list[str]:
    out: list[str] = []
    for m in _GO_SINGLE_IMPORT_RE.finditer(source):
        out.append(m.group(1).strip())
    if ')' not in source:
        return out
    pos = 0
    n = len(source)
    while pos < n:
        ms_blk = _GO_BLOCK_START_RE.search(source, pos)
        if ms_blk is None:
            break
        body_start = ms_blk.end()
        close_idx = source.find(')', body_start)
        if close_idx == -1:
            break
        if close_idx - body_start > 8192:
            # Skip oversized unclosed/malformed runs in O(N) without quadratic backtracking
            pos = max(body_start, close_idx - 8192)
            continue
        for raw_ln in source[body_start:close_idx].splitlines():
            ln = raw_ln.split('//', 1)[0].strip()
            if not ln:
                continue
            ms = _GO_LINE_SPEC_RE.search(ln)
            if ms:
                out.append(ms.group(1).strip())
        pos = close_idx + 1
    return out


def _resolve_js_ts_target(
    importer_rel: str,
    specifier: str,
    js_files_set: set[str],
    has_src_dir: bool,
) -> str | None:
    """Resolve a relative (`./`, `../`) or `@/` JS/TS import specifier to a local repo file."""
    importer_dir = pathlib.PurePosixPath(importer_rel).parent
    if specifier.startswith('./') or specifier.startswith('../'):
        raw_target = os.path.normpath((importer_dir / specifier).as_posix()).replace('\\', '/')
    elif (specifier.startswith('@/') or specifier.startswith('~/')) and has_src_dir:
        raw_target = os.path.normpath(f'src/{specifier[2:]}').replace('\\', '/')
    else:
        return None

    if raw_target.startswith('../') or raw_target == '..':
        return None
    raw_target = raw_target.lstrip('./')

    candidates: list[str] = [raw_target]
    # Handle TS ESM imports that end in `.js` / `.mjs` / `.cjs` pointing to `.ts` / `.tsx`
    if raw_target.endswith('.js'):
        base = raw_target[:-3]
        candidates.extend([base + '.ts', base + '.tsx', base + '.jsx'])
    elif raw_target.endswith('.mjs'):
        candidates.append(raw_target[:-4] + '.mts')
    elif raw_target.endswith('.cjs'):
        candidates.append(raw_target[:-4] + '.cts')

    for ext in _JS_TS_EXTS:
        candidates.append(raw_target + ext)
    for ext in ('.ts', '.tsx', '.js', '.jsx', '.mts', '.mjs'):
        candidates.append(f'{raw_target}/index{ext}')

    for cand in candidates:
        if cand in js_files_set:
            return cand
    return None


def _build_module_graph(
    source_files: list[tuple[pathlib.Path, str, str, int]],
    go_modules: dict[str, str],
    *,
    max_file_bytes: int,
    max_modules: int,
    warnings: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, bool]:
    """Extract static internal module dependencies across Python, TS/JS, and Go files.

    Returns `(nodes, edges, total_source_files, grouped)`.
    """
    # Filter to production code (exclude tests/fixtures/evals)
    prod_files = [it for it in source_files if not _is_test_path(it[1])]
    total_source_files = len(prod_files)
    if total_source_files < 2:
        return [], [], total_source_files, False

    lang_by_file: dict[str, str] = {rel: lang for _fp, rel, lang, _sz in prod_files}

    # Build Python lookup indices
    py_full_map: dict[str, str] = {}
    py_src_map: dict[str, str] = {}
    py_dir_map: dict[tuple[str, str], str] = {}
    py_bare_map: dict[str, list[str]] = defaultdict(list)

    js_files_set: set[str] = set()
    go_dir_rep: dict[str, str] = {}  # go package dir -> representative file path
    has_src_dir = any(rel.startswith('src/') for _fp, rel, _lang, _sz in prod_files)

    for _fp, rel, lang, _sz in prod_files:
        p = pathlib.PurePosixPath(rel)
        if lang == 'Python':
            parts = list(p.parts)
            stem = p.stem
            parent_str = p.parent.as_posix()
            if parent_str == '.':
                parent_str = ''
            if stem == '__init__':
                dotted = '.'.join(parts[:-1])
                if dotted:
                    py_full_map[dotted] = rel
                    if parts[0] == 'src' and len(parts) >= 3:
                        py_src_map['.'.join(parts[1:-1])] = rel
            else:
                dotted = '.'.join(parts[:-1] + [stem])
                py_full_map[dotted] = rel
                if parts[0] == 'src' and len(parts) >= 2:
                    py_src_map['.'.join(parts[1:-1] + [stem])] = rel
                py_dir_map[(parent_str, stem)] = rel
                if stem not in ('__main__', 'main', 'setup', 'manage') and stem not in _PY_STDLIB:
                    py_bare_map[stem].append(rel)
        elif lang in ('TypeScript', 'JavaScript'):
            js_files_set.add(rel)
        elif lang == 'Go':
            pkg_dir = p.parent.as_posix()
            pkg_dir = '' if pkg_dir == '.' else pkg_dir
            go_dir_rep.setdefault(pkg_dir, rel)

    def _resolve_py_target(importer_rel: str, level: int, mod: str | None, names: list[str]) -> list[str]:
        targets: list[str] = []
        p = pathlib.PurePosixPath(importer_rel)
        parent_parts = list(p.parent.parts)
        if parent_parts == ['.']:
            parent_parts = []

        if level > 0:
            up = level - 1
            if up > len(parent_parts):
                return []
            base_parts = parent_parts[: len(parent_parts) - up]
            if mod:
                cand_mod = '.'.join(base_parts + mod.split('.'))
                if cand_mod in py_full_map:
                    targets.append(py_full_map[cand_mod])
                for nm in names:
                    sub = f'{cand_mod}.{nm}'
                    if sub in py_full_map:
                        targets.append(py_full_map[sub])
            else:
                for nm in names:
                    cand_mod = '.'.join(base_parts + [nm])
                    if cand_mod in py_full_map:
                        targets.append(py_full_map[cand_mod])
            return targets

        if not mod:
            return []

        # 1. Exact full or src-stripped match (plus `from pkg import submod`)
        for nm in names:
            sub = f'{mod}.{nm}'
            if sub in py_full_map:
                targets.append(py_full_map[sub])
            elif sub in py_src_map:
                targets.append(py_src_map[sub])
        if targets:
            return targets

        if mod in py_full_map:
            return [py_full_map[mod]]
        if mod in py_src_map:
            return [py_src_map[mod]]

        # 2. Longest dotted prefix match in full/src maps
        seg = mod.split('.')
        for cut in range(len(seg) - 1, 0, -1):
            pref = '.'.join(seg[:cut])
            if pref in py_full_map:
                return [py_full_map[pref]]
            if pref in py_src_map:
                return [py_src_map[pref]]

        # 3. Same-directory sibling match (common in script/tool repos)
        top = seg[0]
        parent_str = '/'.join(parent_parts)
        if (parent_str, top) in py_dir_map:
            return [py_dir_map[(parent_str, top)]]

        # 4. Unique bare-stem cross-directory match (e.g. `scripts/` importing `engine/theme.py`)
        if top not in _PY_STDLIB:
            cands = py_bare_map.get(top)
            if cands and len(cands) == 1:
                return [cands[0]]
        return []

    # Extract raw file-to-file directed edges
    raw_edges: Counter[tuple[str, str]] = Counter()
    edge_samples: dict[tuple[str, str], list[str]] = defaultdict(list)

    for fp, rel, lang, size in prod_files:
        src = _read_bounded_text(fp, size, max_file_bytes)
        if src is None:
            continue
        if lang == 'Python':
            for level, mod, names in _extract_python_imports(src):
                for tgt in _resolve_py_target(rel, level, mod, names):
                    if tgt != rel:
                        raw_edges[(rel, tgt)] += 1
                        sample = pathlib.PurePosixPath(tgt).stem
                        if sample not in edge_samples[(rel, tgt)] and len(edge_samples[(rel, tgt)]) < 4:
                            edge_samples[(rel, tgt)].append(sample)
        elif lang in ('TypeScript', 'JavaScript'):
            for spec in _extract_js_ts_imports(src):
                tgt = _resolve_js_ts_target(rel, spec, js_files_set, has_src_dir)
                if tgt and tgt != rel:
                    raw_edges[(rel, tgt)] += 1
                    sample = pathlib.PurePosixPath(tgt).stem
                    if sample not in edge_samples[(rel, tgt)] and len(edge_samples[(rel, tgt)]) < 4:
                        edge_samples[(rel, tgt)].append(sample)
        elif lang == 'Go' and go_modules:
            src_dir = pathlib.PurePosixPath(rel).parent.as_posix()
            src_dir = '' if src_dir == '.' else src_dir
            # Find matching go.mod enclosing this file (longest prefix dir)
            matched_mod_dir = ''
            matched_mod_path = ''
            for gdir, gpath in sorted(go_modules.items(), key=lambda kv: len(kv[0]), reverse=True):
                if not gdir or rel.startswith(gdir + '/'):
                    matched_mod_dir = gdir
                    matched_mod_path = gpath
                    break
            if matched_mod_path:
                prefix_slash = matched_mod_path.rstrip('/') + '/'
                for imp in _extract_go_imports(src):
                    if not imp.startswith(prefix_slash):
                        continue
                    sub_pkg = imp[len(prefix_slash):].strip('/')
                    tgt_dir = f'{matched_mod_dir}/{sub_pkg}'.strip('/') if matched_mod_dir else sub_pkg
                    if tgt_dir == src_dir:
                        continue
                    tgt_file = go_dir_rep.get(tgt_dir)
                    if tgt_file and tgt_file != rel:
                        raw_edges[(rel, tgt_file)] += 1
                        sample = tgt_dir.split('/')[-1] or tgt_dir
                        if sample not in edge_samples[(rel, tgt_file)] and len(edge_samples[(rel, tgt_file)]) < 4:
                            edge_samples[(rel, tgt_file)].append(sample)

    if not raw_edges:
        return [], [], total_source_files, False

    def _file_level_graph(
        edges_counter: Counter[tuple[str, str]],
        cap: int,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        connected = sorted({u for u, _ in edges_counter} | {v for _, v in edges_counter})
        if len(connected) > cap:
            deg: Counter[str] = Counter()
            for (u, v), w in edges_counter.items():
                deg[u] += w
                deg[v] += w
            keep = set(sorted(connected, key=lambda n: (-deg[n], n))[:cap])
            warnings.append(f'Capped module-deps diagram from {len(connected)} to {cap} most-connected modules.')
            connected = sorted(keep)
            edges_counter = Counter({(u, v): w for (u, v), w in edges_counter.items() if u in keep and v in keep})

        used_ids: set[str] = set()
        id_map: dict[str, str] = {}
        nodes: list[dict[str, Any]] = []
        for frel in connected:
            nid = _sanitize_id(frel, used_ids, prefix='mod')
            id_map[frel] = nid
            nodes.append({
                'id': nid,
                'label': frel,
                'path': frel,
                'language': lang_by_file.get(frel, 'Code'),
                'files': 1,
                'is_group': False,
            })
        edges: list[dict[str, Any]] = []
        for (u, v), w in sorted(edges_counter.items()):
            edges.append({
                'from': id_map[u],
                'to': id_map[v],
                'fromPath': u,
                'toPath': v,
                'weight': int(w),
                'sampleImports': list(edge_samples.get((u, v), ())),
            })
        return nodes, edges

    # Decide file-level vs grouped-by-package/directory
    if total_source_files <= max_modules:
        nodes, edges = _file_level_graph(raw_edges, max_modules)
        return nodes, edges, total_source_files, False

    # Group by top-level package/directory (or 2-level when single umbrella dir like `src/`)
    top_dirs = {rel.split('/', 1)[0] for _fp, rel, _lang, _sz in prod_files if '/' in rel}
    use_two_level = False
    if len(top_dirs) == 1:
        sole = next(iter(top_dirs))
        sub_dirs = {
            '/'.join(rel.split('/', 2)[:2])
            for _fp, rel, _lang, _sz in prod_files
            if rel.startswith(sole + '/') and rel.count('/') >= 2
        }
        if len(sub_dirs) >= 2:
            use_two_level = True

    def _group_key(rel: str) -> str:
        parts = rel.split('/')
        if len(parts) == 1:
            return '<root>'
        if use_two_level and len(parts) >= 3:
            return f'{parts[0]}/{parts[1]}/'
        return f'{parts[0]}/'

    group_files: dict[str, int] = Counter()
    group_langs: dict[str, Counter[str]] = defaultdict(Counter)
    for _fp, rel, lang, _sz in prod_files:
        gk = _group_key(rel)
        group_files[gk] += 1
        group_langs[gk][lang] += 1

    grp_edges: Counter[tuple[str, str]] = Counter()
    grp_samples: dict[tuple[str, str], list[str]] = defaultdict(list)
    for (u, v), w in raw_edges.items():
        gu, gv = _group_key(u), _group_key(v)
        if gu == gv:
            continue
        grp_edges[(gu, gv)] += w
        for smp in edge_samples.get((u, v), ()):
            if smp not in grp_samples[(gu, gv)] and len(grp_samples[(gu, gv)]) < 4:
                grp_samples[(gu, gv)].append(smp)

    if not grp_edges:
        # Flat single-directory repo with > max_modules files: cap to top connected files
        nodes, edges = _file_level_graph(raw_edges, max_modules)
        return nodes, edges, total_source_files, False

    connected_grps = sorted({u for u, _ in grp_edges} | {v for _, v in grp_edges})
    if len(connected_grps) > max_modules:
        deg_g: Counter[str] = Counter()
        for (gu, gv), w in grp_edges.items():
            deg_g[gu] += w
            deg_g[gv] += w
        keep_g = set(sorted(connected_grps, key=lambda g: (-deg_g[g], -group_files[g], g))[:max_modules])
        warnings.append(f'Capped module-deps diagram from {len(connected_grps)} to {max_modules} package groups.')
        connected_grps = sorted(keep_g)
        grp_edges = Counter({(gu, gv): w for (gu, gv), w in grp_edges.items() if gu in keep_g and gv in keep_g})

    used_ids: set[str] = set()
    id_map: dict[str, str] = {}
    nodes: list[dict[str, Any]] = []
    for gk in connected_grps:
        nid = _sanitize_id(gk.rstrip('/').replace('<root>', 'root'), used_ids, prefix='pkg')
        id_map[gk] = nid
        top_lang = group_langs[gk].most_common(1)[0][0] if group_langs[gk] else 'Code'
        nodes.append({
            'id': nid,
            'label': gk,
            'path': gk,
            'language': top_lang,
            'files': int(group_files[gk]),
            'is_group': True,
        })

    edges: list[dict[str, Any]] = []
    for (gu, gv), w in sorted(grp_edges.items()):
        edges.append({
            'from': id_map[gu],
            'to': id_map[gv],
            'fromPath': gu,
            'toPath': gv,
            'weight': int(w),
            'sampleImports': list(grp_samples.get((gu, gv), ())),
        })
    return nodes, edges, total_source_files, True


# ───────────────────────── Public Discovery Engine ─────────────────────────

def discover_repo_artifacts(
    repo_dir: str | pathlib.Path,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_modules: int = DEFAULT_MAX_MODULES,
) -> RepoInventory:
    """Discover project metadata, tech stack, infra/schema files, and static module graph."""
    if max_files < 1:
        raise ValueError(f'max_files must be >= 1, got {max_files}')
    if max_file_bytes < 1024:
        raise ValueError(f'max_file_bytes must be >= 1024, got {max_file_bytes}')
    if max_modules < 2:
        raise ValueError(f'max_modules must be >= 2, got {max_modules}')

    root = pathlib.Path(repo_dir).resolve()
    if not root.exists():
        raise FileNotFoundError(f'Repository directory does not exist: {repo_dir}')
    if not root.is_dir():
        raise NotADirectoryError(f'Repository path is not a directory: {repo_dir}')

    warnings: list[str] = []
    files, files_scanned, files_skipped, symlinks_skipped, truncated = _walk_repo_files(
        root, max_files=max_files, warnings=warnings
    )

    languages: Counter[str] = Counter()
    tech_by_key: OrderedDict[str, dict[str, str]] = OrderedDict()
    frameworks: list[str] = []
    manifests: dict[str, list[str]] = defaultdict(list)
    artifacts: dict[str, list[str]] = {
        'compose': [],
        'k8s': [],
        'gha': [],
        'prisma': [],
        'sql': [],
        'openapi': [],
        'terraform': [],
    }
    entrypoints: list[dict[str, str]] = []
    services: list[dict[str, str]] = []
    repo_name_candidates: list[tuple[int, str]] = []
    go_modules: dict[str, str] = {}
    source_files: list[tuple[pathlib.Path, str, str, int]] = []

    for f_path, rel_posix, size in files:
        fname = f_path.name
        fname_low = fname.lower()
        ext = f_path.suffix.lower()
        is_test = _is_test_path(rel_posix)

        # Language counting
        lang = _LANGUAGE_BY_EXT.get(ext)
        if lang:
            languages[lang] += 1
            if lang in ('Python', 'TypeScript', 'JavaScript', 'Go'):
                source_files.append((f_path, rel_posix, lang, size))

        # Entrypoint heuristic for MCP servers / CLI scripts
        if not is_test and fname_low in ('mcp_server.py', 'mcp_server.ts', 'mcp_server.js'):
            entrypoints.append({
                'id': 'ep_mcp_server',
                'name': 'MCP Server',
                'kind': 'mcp',
                'preset': 'mcp',
                'source': rel_posix,
            })

        # 1. Project manifests
        if not is_test:
            if fname_low == 'package.json':
                manifests['package_json'].append(rel_posix)
                txt = _read_bounded_text(f_path, size, max_file_bytes)
                if txt is not None:
                    _parse_package_json(txt, rel_posix, tech_by_key, frameworks, entrypoints, repo_name_candidates)
                else:
                    files_skipped += 1
                continue
            if fname_low == 'pyproject.toml':
                manifests['pyproject_toml'].append(rel_posix)
                txt = _read_bounded_text(f_path, size, max_file_bytes)
                if txt is not None:
                    _parse_pyproject_toml(txt, rel_posix, tech_by_key, frameworks, entrypoints, repo_name_candidates)
                else:
                    files_skipped += 1
                continue
            if fname_low == 'requirements.txt' or re.fullmatch(r'requirements[-_][a-z0-9_.-]+\.txt', fname_low):
                manifests['requirements_txt'].append(rel_posix)
                txt = _read_bounded_text(f_path, size, max_file_bytes)
                if txt is not None:
                    _parse_requirements_txt(txt, rel_posix, tech_by_key, frameworks)
                else:
                    files_skipped += 1
                continue
            if fname_low == 'go.mod':
                manifests['go_mod'].append(rel_posix)
                txt = _read_bounded_text(f_path, size, max_file_bytes)
                if txt is not None:
                    mod_path = _parse_go_mod(txt, rel_posix, tech_by_key, frameworks, repo_name_candidates)
                    if mod_path:
                        gdir = pathlib.PurePosixPath(rel_posix).parent.as_posix()
                        go_modules['' if gdir == '.' else gdir] = mod_path
                else:
                    files_skipped += 1
                continue
            if fname_low == 'cargo.toml':
                manifests['cargo_toml'].append(rel_posix)
                txt = _read_bounded_text(f_path, size, max_file_bytes)
                if txt is not None:
                    _parse_cargo_toml(txt, rel_posix, tech_by_key, frameworks, repo_name_candidates)
                else:
                    files_skipped += 1
                continue
            if fname_low in ('pom.xml', 'build.gradle', 'build.gradle.kts'):
                m_key = 'pom_xml' if fname_low == 'pom.xml' else 'build_gradle'
                manifests[m_key].append(rel_posix)
                txt = _read_bounded_text(f_path, size, max_file_bytes)
                if txt is not None:
                    _parse_java_manifest(txt, rel_posix, tech_by_key, frameworks, repo_name_candidates)
                else:
                    files_skipped += 1
                continue
            if fname_low == 'dockerfile' or fname_low.startswith('dockerfile.'):
                manifests['dockerfile'].append(rel_posix)
                continue

        # 2. Importable infrastructure & schema artifacts (skip test/fixture dirs)
        if is_test:
            continue

        # GitHub Actions workflows
        if rel_posix.lower().startswith('.github/workflows/') and ext in ('.yml', '.yaml'):
            txt = _read_bounded_text(f_path, size, max_file_bytes)
            if txt is not None and re.search(r'(?m)^\s*jobs\s*:', txt):
                artifacts['gha'].append(rel_posix)
            continue

        # Prisma schemas
        if fname_low == 'schema.prisma' or ext == '.prisma':
            txt = _read_bounded_text(f_path, size, max_file_bytes)
            if txt is not None and re.search(r'(?m)^\s*(?:model|enum|datasource)\s+\w+\s*\{', txt):
                artifacts['prisma'].append(rel_posix)
                _add_tech(tech_by_key, frameworks, name='Prisma', role='orm', preset='prisma', source=rel_posix)
            continue

        # SQL DDL migrations / schemas
        if ext in ('.sql', '.ddl'):
            txt = _read_bounded_text(f_path, size, max_file_bytes)
            if txt is not None and _SQL_CREATE_TABLE_RE.search(txt):
                artifacts['sql'].append(rel_posix)
            continue

        # Terraform HCL
        if ext == '.tf':
            txt = _read_bounded_text(f_path, size, max_file_bytes)
            if txt is not None and re.search(r'(?m)^\s*(?:resource|data|module)\s+"[^"]+"', txt):
                artifacts['terraform'].append(rel_posix)
            continue

        # Docker Compose
        if _COMPOSE_NAME_RE.match(fname):
            txt = _read_bounded_text(f_path, size, max_file_bytes)
            if txt is not None and re.search(r'(?m)^\s*(?:services|image)\s*:', txt):
                artifacts['compose'].append(rel_posix)
                services.extend(_extract_compose_overview_services(txt, rel_posix))
            continue

        # OpenAPI / Swagger specs (JSON or YAML)
        if _OPENAPI_NAME_RE.match(fname):
            txt = _read_bounded_text(f_path, size, max_file_bytes)
            if txt is not None and (
                re.search(r'["\']?(?:openapi|swagger)["\']?\s*:', txt)
                or re.search(r'["\']?paths["\']?\s*:', txt)
            ):
                artifacts['openapi'].append(rel_posix)
            continue

        # Terraform show -json files
        if ext == '.json' and _TF_JSON_NAME_RE.search(fname_low):
            txt = _read_bounded_text(f_path, size, max_file_bytes)
            if txt is not None and (
                'terraform_version' in txt or 'root_module' in txt or 'planned_values' in txt
            ):
                artifacts['terraform'].append(rel_posix)
            continue

        # Kubernetes YAML manifests (in k8s/deploy/helm dirs OR any YAML with apiVersion + kind)
        if ext in ('.yml', '.yaml'):
            txt = _read_bounded_text(f_path, size, max_file_bytes)
            if txt is None:
                continue
            if re.search(r'(?m)^\s*(?:openapi|swagger)\s*:\s*[\'"]?\d+\.\d+', txt):
                artifacts['openapi'].append(rel_posix)
                continue
            if re.search(r'(?m)^\s*apiVersion\s*:', txt) and re.search(r'(?m)^\s*kind\s*:', txt):
                artifacts['k8s'].append(rel_posix)
                services.extend(_extract_k8s_overview_services(txt, rel_posix))
                continue

    # Fallback manifest-implied languages when manifest exists with no scanned source files of that lang
    if manifests.get('package_json') and 'JavaScript' not in languages and 'TypeScript' not in languages:
        languages['JavaScript'] += 1
    if (manifests.get('pyproject_toml') or manifests.get('requirements_txt')) and 'Python' not in languages:
        languages['Python'] += 1
    if manifests.get('go_mod') and 'Go' not in languages:
        languages['Go'] += 1
    if manifests.get('cargo_toml') and 'Rust' not in languages:
        languages['Rust'] += 1
    if (manifests.get('pom_xml') or manifests.get('build_gradle')) and 'Java' not in languages and 'Kotlin' not in languages:
        languages['Java'] += 1

    # Deduplicate entrypoints by (kind, name)
    dedup_eps: list[dict[str, str]] = []
    seen_ep: set[tuple[str, str]] = set()
    for ep in entrypoints:
        k = (ep['kind'], ep['name'].lower())
        if k not in seen_ep:
            seen_ep.add(k)
            dedup_eps.append(ep)

    # Sort language counts descending
    sorted_langs = dict(sorted(languages.items(), key=lambda kv: (-kv[1], kv[0])))

    # Pick cleanest repo name (shallowest manifest name -> folder name)
    repo_name = root.name or 'repository'
    if repo_name_candidates:
        repo_name_candidates.sort(key=lambda it: (it[0], len(it[1]), it[1]))
        repo_name = repo_name_candidates[0][1]

    # Build static module dependency graph
    modules, module_edges, module_count, grouped_modules = _build_module_graph(
        source_files,
        go_modules,
        max_file_bytes=max_file_bytes,
        max_modules=max_modules,
        warnings=warnings,
    )

    return RepoInventory(
        repo_root=root,
        repo_name=repo_name,
        languages=sorted_langs,
        frameworks=frameworks,
        detected_tech=list(tech_by_key.values()),
        manifests={k: sorted(v) for k, v in sorted(manifests.items())},
        artifacts={k: sorted(v) for k, v in artifacts.items()},
        entrypoints=dedup_eps,
        services=services,
        modules=modules,
        module_edges=module_edges,
        module_count=module_count,
        grouped_modules=grouped_modules,
        files_scanned=files_scanned,
        files_skipped=files_skipped,
        symlinks_skipped=symlinks_skipped,
        truncated=truncated,
        warnings=warnings,
    )


# ───────────────────────── Spec Builders (Overview & Module Deps) ─────────────────────────

def _make_preset_node(
    nid: str,
    preset: str,
    text: str,
    *,
    sub: str | None = None,
    color: str | None = None,
) -> dict[str, Any]:
    """Construct a schema-valid, cleanly sized `t: 'node'` element for any canonical preset."""
    canon = _canon_preset(preset) or 'service'
    fam, dw, dh, _def_lab, props, _grp = VC.PRESETS[canon]
    is_below = (fam in _BELOW_LABEL_FAMILIES) or (
        fam == 'gateway' and props.get('kind') != 'gateway'
    )
    clean_text = _trunc(text, 24)
    clean_sub = _trunc(sub, 26) if (sub and fam not in _NO_SUB_FAMILIES) else None

    el: dict[str, Any] = {
        't': 'node',
        'preset': canon,
        'id': nid,
        'text': clean_text,
    }
    if clean_sub:
        el['sub'] = clean_sub
    if color:
        el['color'] = color

    # Compute generous explicit dimensions for inside-label shapes so text never wraps/overflows
    if not is_below and fam != 'person':
        tw = _est_text_w(clean_text, 16)
        sw = _est_text_w(clean_sub, 13) if clean_sub else 0.0
        pad_x = 64 if fam == 'cloud' else 54
        el['w'] = max(dw, round(max(tw, sw) + pad_x))
        if clean_sub and fam in ('service', 'cache', 'window', 'monitor', 'ai'):
            el['h'] = max(dh, 74)
    return el


def _build_overview_spec(inv: RepoInventory) -> dict[str, Any]:
    """Synthesize a clean System & Stack Architecture spec from `RepoInventory`."""
    used_ids: set[str] = set()

    # Tiers:
    #   clients   : web/mobile clients + CLI + MCP entrypoints
    #   gateways  : reverse proxies, API gateways, GraphQL edge
    #   backends  : app services / frameworks / language runtimes
    #   workers   : async workers / schedulers
    #   data      : databases, caches, queues, object storage, AI, observability, runtime engines
    clients: list[dict[str, str]] = []
    gateways: list[dict[str, str]] = []
    backends: list[dict[str, str]] = []
    workers: list[dict[str, str]] = []
    queues: list[dict[str, str]] = []
    datastores: list[dict[str, str]] = []
    runtime_targets: list[dict[str, str]] = []

    seen_role_preset: set[tuple[str, str]] = set()

    def _add_item(bucket: list[dict[str, str]], role_tag: str, preset: str, name: str, sub: str = '') -> None:
        canon = _canon_preset(preset) or 'service'
        sig = (role_tag, canon)
        if sig in seen_role_preset:
            return
        seen_role_preset.add(sig)
        bucket.append({'preset': canon, 'name': name, 'sub': sub, 'role': role_tag})

    # 1. Entrypoints (CLI & MCP)
    cli_names = [ep['name'].replace(' CLI', '') for ep in inv.entrypoints if ep['kind'] == 'cli']
    if cli_names:
        sub_cli = ', '.join(cli_names[:3])
        _add_item(clients, 'cli', 'cli', f'{cli_names[0]} CLI' if len(cli_names) == 1 else 'CLI', sub_cli)
    if any(ep['kind'] == 'mcp' for ep in inv.entrypoints):
        _add_item(clients, 'mcp', 'mcp', 'MCP Server', 'JSON-RPC stdio')

    # 2. Detected tech stack from manifests
    for item in inv.detected_tech:
        role = item['role']
        if role in _NON_NODE_ROLES:
            continue
        preset = item['preset']
        name = item['name']
        if role == 'client':
            _add_item(clients, 'client', preset, name)
        elif role == 'entrypoint':
            _add_item(clients, 'mcp' if preset == 'mcp' else 'cli', preset, name)
        elif role == 'gateway':
            _add_item(gateways, 'gateway', preset, name)
        elif role == 'backend':
            _add_item(backends, 'backend', preset, name)
        elif role == 'worker':
            _add_item(workers, 'worker', preset, name)
        elif role in ('queue', 'realtime'):
            _add_item(queues, 'queue', preset, name)
        elif role in ('database', 'cache', 'storage', 'ai', 'observability', 'external'):
            _add_item(datastores, role, preset, name)
        elif role == 'runtime':
            _add_item(runtime_targets, 'runtime', preset, name, 'Headless Browser' if name == 'Playwright' else '')

    # 3. Services extracted from Compose / K8s manifests (enriches overview when not in manifests)
    for svc in inv.services:
        role = svc['role']
        preset = svc['preset']
        name = svc['name']
        if role == 'client':
            _add_item(clients, 'client', preset, name)
        elif role == 'gateway':
            _add_item(gateways, 'gateway', preset, name)
        elif role == 'worker':
            _add_item(workers, 'worker', preset, name)
        elif role == 'queue':
            _add_item(queues, 'queue', preset, name)
        elif role in ('database', 'cache', 'storage', 'observability', 'ai', 'external'):
            _add_item(datastores, role, preset, name)
        elif role == 'backend' and not backends:
            _add_item(backends, 'backend', preset, name)

    # 4. Schema-implied datastore if Prisma/SQL DDL exists but no concrete DB driver was found
    if (inv.artifacts['prisma'] or inv.artifacts['sql']) and not any(d['role'] == 'database' for d in datastores):
        db_sub = 'Prisma' if inv.artifacts['prisma'] else 'SQL Schema'
        _add_item(datastores, 'database', 'sql', 'SQL Database', db_sub)

    # 5. OpenAPI-implied API service if OpenAPI found with no backend
    if inv.artifacts['openapi'] and not backends:
        _add_item(backends, 'backend', 'api', 'HTTP API', 'OpenAPI')

    # 6. Core runtime nodes for library/CLI/polyglot repos with no web framework backend
    if not backends:
        lang_presets = {
            'Python': ('python', 'Python Core'),
            'TypeScript': ('nodejs', 'TypeScript'),
            'JavaScript': ('nodejs', 'Node.js'),
            'Go': ('go', 'Go Core'),
            'Rust': ('rust', 'Rust Core'),
            'Java': ('java', 'Java Core'),
        }
        top_pkg_dirs = [m['label'] for m in inv.modules if m.get('is_group')][:3]
        for lang_name, _cnt in list(inv.languages.items())[:2]:
            lp = lang_presets.get(lang_name)
            if not lp:
                continue
            sub_txt = ''
            if lang_name == 'Python' and top_pkg_dirs:
                py_dirs = [m['label'] for m in inv.modules if m.get('is_group') and m.get('language') == 'Python']
                sub_txt = ' · '.join(py_dirs[:2])
            elif lang_name in ('JavaScript', 'TypeScript') and 'esbuild' in inv.frameworks:
                sub_txt = 'esbuild bundle'
            _add_item(backends, 'backend', lp[0], lp[1], sub_txt)

    # 7. If an HTTP backend/gateway exists without any explicit client/entrypoint, add a clean Client entry
    if (backends or gateways) and not clients and (inv.artifacts['openapi'] or gateways or any(
        b['preset'] in ('fastapi', 'nestjs', 'spring', 'graphql', 'api') for b in backends
    )):
        _add_item(clients, 'client', 'browser', 'Client')

    # 8. Pure infra/CI repos with no code/services yet
    if not (clients or gateways or backends or workers or queues or datastores or runtime_targets):
        if inv.artifacts['gha']:
            _add_item(backends, 'infra', 'githubactions', 'GH Actions', inv.artifacts['gha'][0].split('/')[-1])
        if inv.artifacts['terraform']:
            _add_item(datastores, 'infra', 'terraform', 'Terraform', f"{len(inv.artifacts['terraform'])} file(s)")
        if inv.artifacts['k8s']:
            _add_item(datastores, 'infra', 'kubernetes', 'Kubernetes', f"{len(inv.artifacts['k8s'])} manifest(s)")

    # 9. Completely empty repository -> clean single placeholder node
    if not (clients or gateways or backends or workers or queues or datastores or runtime_targets):
        return {
            'title': f'{inv.repo_name} — System Overview',
            'strategy': 'architecture',
            'layout': 'dag-lr',
            'elements': [
                _make_preset_node('repo', 'git', inv.repo_name, sub='Empty repository', color='l4'),
            ],
        }

    # Cap per-tier counts so overview stays crisp (<= 12 nodes total)
    clients = clients[:3]
    gateways = gateways[:2]
    backends = backends[:3]
    workers = workers[:2]
    queues = queues[:2]
    datastores = datastores[:4]
    runtime_targets = runtime_targets[:2]

    # Allocate IDs and construct elements
    elements: list[dict[str, Any]] = []

    def _emit_tier(items: list[dict[str, str]], prefix: str, accent: str | None = None) -> list[str]:
        ids: list[str] = []
        for it in items:
            nid = _sanitize_id(f'{prefix}_{it["name"]}', used_ids, prefix=prefix)
            ids.append(nid)
            elements.append(_make_preset_node(nid, it['preset'], it['name'], sub=it.get('sub') or None, color=accent))
        return ids

    # Optional clean zone frames (emitted BEFORE member nodes; max 2 accents `l4` & `l3`)
    client_ids = _emit_tier(clients, 'client', accent='l4')
    gw_ids = _emit_tier(gateways, 'gw')
    backend_ids = _emit_tier(backends, 'svc')
    queue_ids = _emit_tier(queues, 'mq')
    worker_ids = _emit_tier(workers, 'wrk')
    data_ids = _emit_tier(datastores, 'data')
    rt_ids = _emit_tier(runtime_targets, 'rt')

    # Prepend subtle dashed frame around Data/Infra tier when >= 2 stores exist
    data_group_ids = data_ids + rt_ids
    if len(data_group_ids) >= 2:
        frame_el: dict[str, Any] = {
            't': 'frame',
            'id': _sanitize_id('zone_data', used_ids, prefix='zone'),
            'title': 'Data & Runtime' if rt_ids else 'Data & Storage',
            'contains': list(data_group_ids),
            'color': 'l3',
            'dashed': True,
            'fill': 'soft',
        }
        elements.insert(0, frame_el)

    # Build clean acyclic left-to-right arrows
    seen_edges: set[tuple[str, str]] = set()

    def _add_edge(u: str, v: str) -> None:
        if u != v and (u, v) not in seen_edges:
            seen_edges.add((u, v))
            elements.append({'t': 'arrow', 'from': u, 'to': v})

    # Clients -> Gateways -> Backends (or Clients -> Backends directly)
    if client_ids and gw_ids:
        for cid in client_ids:
            for gid in gw_ids:
                _add_edge(cid, gid)
        for gid in gw_ids:
            for bid in backend_ids:
                _add_edge(gid, bid)
    elif client_ids and backend_ids:
        for cid in client_ids:
            _add_edge(cid, backend_ids[0])
        for extra_bid in backend_ids[1:]:
            _add_edge(client_ids[0], extra_bid)
    elif client_ids and (data_ids or rt_ids):
        for cid in client_ids:
            for did in (data_ids or rt_ids)[:2]:
                _add_edge(cid, did)
    elif gw_ids and backend_ids:
        for gid in gw_ids:
            for bid in backend_ids:
                _add_edge(gid, bid)

    # Backends -> Queues -> Workers -> Data, and Backends -> Data & Runtime Targets
    primary_backend = backend_ids[0] if backend_ids else (gw_ids[0] if gw_ids else None)
    if primary_backend:
        for qid in queue_ids:
            _add_edge(primary_backend, qid)
        if queue_ids and worker_ids:
            for qid in queue_ids:
                for wid in worker_ids:
                    _add_edge(qid, wid)
        elif worker_ids:
            for wid in worker_ids:
                _add_edge(primary_backend, wid)

        for did in data_ids:
            _add_edge(primary_backend, did)
        if data_ids:
            for extra_bid in backend_ids[1:]:
                _add_edge(extra_bid, data_ids[0])
        for bid in backend_ids:
            for rid in rt_ids:
                _add_edge(bid, rid)

    # Workers -> first DB / storage (keeps DAG acyclic: Backend -> Queue -> Worker -> DB)
    if worker_ids and data_ids:
        for wid in worker_ids:
            _add_edge(wid, data_ids[0])

    return {
        'title': f'{inv.repo_name} — System Overview',
        'strategy': 'architecture',
        'layout': 'dag-lr',
        'layoutRankGap': 112,
        'layoutGap': 54,
        'elements': elements,
    }


def _module_preset(mod: dict[str, Any]) -> str:
    low = str(mod.get('label') or '').lower()
    if 'mcp' in low:
        return 'mcp'
    if 'cli' in low:
        return 'cli'
    if any(tok in low for tok in ('web', 'frontend', 'client', 'ui')):
        return 'webapp'
    lang = mod.get('language')
    if lang == 'Python':
        return 'python'
    if lang in ('TypeScript', 'JavaScript'):
        return 'nodejs'
    if lang == 'Go':
        return 'go'
    return 'service'


def _build_module_deps_spec(inv: RepoInventory) -> dict[str, Any] | None:
    """Build a clean internal module/package dependency DAG if >= 2 connected modules exist."""
    if len(inv.modules) < 2 or not inv.module_edges:
        return None

    in_deg: Counter[str] = Counter()
    out_deg: Counter[str] = Counter()
    edge_map: dict[tuple[str, str], dict[str, Any]] = {}
    for edge in inv.module_edges:
        u, v = edge['from'], edge['to']
        if u == v:
            continue
        in_deg[v] += 1
        out_deg[u] += 1
        edge_map[(u, v)] = edge

    if not edge_map:
        return None

    elements: list[dict[str, Any]] = []
    for mod in inv.modules:
        nid = mod['id']
        preset = _module_preset(mod)
        if mod.get('is_group'):
            n_files = int(mod.get('files', 1))
            sub = f'{n_files} file{"s" if n_files != 1 else ""}'
        else:
            sub = str(mod.get('language') or '')
        # Subtle highlight on root entry modules (in-degree == 0) using 1 accent token
        color = 'l4' if in_deg[nid] == 0 and out_deg[nid] > 0 else None
        elements.append(_make_preset_node(nid, preset, str(mod['label']), sub=sub, color=color))

    # Emit directed edges (collapsing mutual 2-cycles into clean `pair` connectors)
    handled_pairs: set[tuple[str, str]] = set()
    for (u, v), edge in sorted(edge_map.items()):
        if (u, v) in handled_pairs:
            continue
        rev = edge_map.get((v, u))
        if rev is not None:
            handled_pairs.add((u, v))
            handled_pairs.add((v, u))
            w1 = int(edge.get('weight', 1))
            w2 = int(rev.get('weight', 1))
            elements.append({
                't': 'pair',
                'from': u,
                'to': v,
                'req': f'{w1}x' if w1 > 1 else 'imports',
                'res': f'{w2}x' if w2 > 1 else 'imports',
            })
        else:
            w = int(edge.get('weight', 1))
            arr: dict[str, Any] = {'t': 'arrow', 'from': u, 'to': v}
            if w > 1:
                arr['text'] = f'{w} imports'
                arr['size'] = 14
                arr['labelDy'] = -16
            elements.append(arr)

    # Choose `dag-tb` when the graph is a wide shallow fan-out, else `dag-lr`
    roots = [m['id'] for m in inv.modules if in_deg[m['id']] == 0]
    leaves = [m['id'] for m in inv.modules if out_deg[m['id']] == 0]
    layout_mode = 'dag-tb' if (len(roots) == 1 and len(leaves) >= 6 and len(inv.modules) <= len(leaves) + 2) else 'dag-lr'

    subtitle = 'Package Dependencies' if inv.grouped_modules else 'Module Dependencies'
    return {
        'title': f'{inv.repo_name} — {subtitle}',
        'strategy': 'architecture',
        'layout': layout_mode,
        'layoutRankGap': 124,
        'layoutGap': 52,
        'elements': elements,
    }


# ───────────────────────── Artifact Importer Wrappers ─────────────────────────

def _rank_gha_path(rel_posix: str) -> tuple[int, int, str]:
    stem = pathlib.PurePosixPath(rel_posix).stem.lower()
    for idx, tok in enumerate(_GHA_PRIORITY_TOKENS):
        if stem == tok or tok in re.split(r'[^a-z0-9]+', stem):
            return (idx, len(rel_posix), rel_posix)
    return (len(_GHA_PRIORITY_TOKENS), len(rel_posix), rel_posix)


def _rank_compose_path(rel_posix: str) -> tuple[int, int, str]:
    fname = pathlib.PurePosixPath(rel_posix).name.lower()
    depth = rel_posix.count('/')
    is_override = any(tok in fname for tok in ('override', 'test', 'dev', 'local', 'ci'))
    is_canonical = fname in ('docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml')
    return (0 if is_canonical else (2 if is_override else 1), depth, rel_posix)


def _rank_shallow_path(rel_posix: str) -> tuple[int, int, str]:
    return (rel_posix.count('/'), len(rel_posix), rel_posix)


def _try_import_artifact(
    fmt: str,
    text: str,
    filename: str,
    *,
    title: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Run `ve_importers.import_source` and verify strict schema validity."""
    try:
        spec = _vi.import_source(fmt, text, filename=filename, title=title)
    except (Loi, ValueError, OSError, KeyError, TypeError) as exc:
        msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
        return None, msg
    errs, _warns = VS.validate_spec(spec, _vc, strict_keys=True)
    if errs:
        return None, '; '.join(errs[:3])
    return spec, None


def _import_erd(
    inv: RepoInventory,
    max_file_bytes: int,
    warnings: list[str],
) -> tuple[dict[str, Any] | None, str | None]:
    # 1. Prisma schemas first
    for rel in sorted(inv.artifacts['prisma'], key=_rank_shallow_path):
        txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
        if not txt:
            continue
        spec, err = _try_import_artifact('prisma', txt, rel, title=f'{inv.repo_name} — Data Model')
        if spec is not None:
            return spec, rel
        warnings.append(f'Skipped Prisma schema {rel}: {err}')

    # 2. SQL DDL files (try dedicated schema.sql first, else combined migration DDL)
    sql_files = sorted(inv.artifacts['sql'], key=_rank_shallow_path)
    if not sql_files:
        return None, None

    schema_named = [p for p in sql_files if 'schema' in pathlib.PurePosixPath(p).stem.lower()]
    ordered_single = schema_named + [p for p in sql_files if p not in schema_named]
    if len(sql_files) > 1 and not schema_named:
        # Concatenate multiple SQL migration files (bounded by max_file_bytes)
        chunks: list[str] = []
        used_bytes = 0
        used_paths: list[str] = []
        for rel in sorted(sql_files)[:20]:
            txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
            if txt and used_bytes + len(txt) <= max_file_bytes:
                chunks.append(txt)
                used_bytes += len(txt)
                used_paths.append(rel)
        if chunks:
            combined = '\n\n'.join(chunks)
            spec, err = _try_import_artifact('sql', combined, used_paths[0], title=f'{inv.repo_name} — Data Model')
            if spec is not None:
                src_label = f'{used_paths[0]} (+{len(used_paths) - 1} more)' if len(used_paths) > 1 else used_paths[0]
                return spec, src_label
            warnings.append(f'Combined SQL DDL import failed ({err}); falling back to individual files.')

    for rel in ordered_single:
        txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
        if not txt:
            continue
        spec, err = _try_import_artifact('sql', txt, rel, title=f'{inv.repo_name} — Data Model')
        if spec is not None:
            return spec, rel
        warnings.append(f'Skipped SQL DDL {rel}: {err}')
    return None, None


def _import_cicd(
    inv: RepoInventory,
    max_file_bytes: int,
    warnings: list[str],
) -> tuple[dict[str, Any] | None, str | None]:
    for rel in sorted(inv.artifacts['gha'], key=_rank_gha_path):
        txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
        if not txt:
            continue
        spec, err = _try_import_artifact('gha', txt, rel)
        if spec is not None:
            return spec, rel
        warnings.append(f'Skipped GitHub Actions workflow {rel}: {err}')
    return None, None


def _import_infra(
    inv: RepoInventory,
    max_file_bytes: int,
    warnings: list[str],
) -> tuple[dict[str, Any] | None, str | None]:
    # 1. Docker Compose
    for rel in sorted(inv.artifacts['compose'], key=_rank_compose_path):
        txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
        if not txt:
            continue
        spec, err = _try_import_artifact('compose', txt, rel, title=f'{inv.repo_name} — Infrastructure')
        if spec is not None:
            return spec, rel
        warnings.append(f'Skipped Compose file {rel}: {err}')

    # 2. Kubernetes manifests (group same-directory YAMLs so Ingress -> Service -> Deployment connect)
    k8s_files = sorted(inv.artifacts['k8s'], key=lambda p: (
        0 if any(seg in _K8S_PATH_HINTS for seg in p.lower().split('/')[:-1]) else 1,
        p.count('/'),
        p,
    ))
    if k8s_files:
        by_dir: OrderedDict[str, list[str]] = OrderedDict()
        for rel in k8s_files:
            d = pathlib.PurePosixPath(rel).parent.as_posix()
            by_dir.setdefault(d, []).append(rel)
        for d, rels in by_dir.items():
            chunks: list[str] = []
            used_bytes = 0
            used_rels: list[str] = []
            for rel in rels[:20]:
                txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
                if txt and used_bytes + len(txt) <= max_file_bytes:
                    chunks.append(txt)
                    used_bytes += len(txt)
                    used_rels.append(rel)
            if chunks:
                spec, err = _try_import_artifact(
                    'k8s', '\n---\n'.join(chunks), used_rels[0], title=f'{inv.repo_name} — Kubernetes'
                )
                if spec is not None:
                    src_label = f'{d}/ ({len(used_rels)} manifests)' if len(used_rels) > 1 else used_rels[0]
                    return spec, src_label
                warnings.append(f'Skipped Kubernetes manifests in {d}: {err}')

    # 3. Terraform (group `.tf` files by directory so cross-file HCL references resolve)
    tf_files = sorted(inv.artifacts['terraform'], key=_rank_shallow_path)
    if tf_files:
        tf_json = [p for p in tf_files if p.lower().endswith('.json')]
        tf_hcl = [p for p in tf_files if p.lower().endswith('.tf')]
        for rel in tf_json:
            txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
            if not txt:
                continue
            spec, err = _try_import_artifact('terraform', txt, rel, title=f'{inv.repo_name} — Terraform')
            if spec is not None:
                return spec, rel
            warnings.append(f'Skipped Terraform JSON {rel}: {err}')

        by_tf_dir: OrderedDict[str, list[str]] = OrderedDict()
        for rel in tf_hcl:
            d = pathlib.PurePosixPath(rel).parent.as_posix()
            by_tf_dir.setdefault(d, []).append(rel)
        for d, rels in by_tf_dir.items():
            chunks = []
            used_bytes = 0
            used_rels = []
            for rel in rels[:25]:
                txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
                if txt and used_bytes + len(txt) <= max_file_bytes:
                    chunks.append(txt)
                    used_bytes += len(txt)
                    used_rels.append(rel)
            if chunks:
                spec, err = _try_import_artifact(
                    'terraform', '\n\n'.join(chunks), used_rels[0], title=f'{inv.repo_name} — Terraform'
                )
                if spec is not None:
                    src_label = f'{d}/ ({len(used_rels)} .tf files)' if len(used_rels) > 1 else used_rels[0]
                    return spec, src_label
                warnings.append(f'Skipped Terraform HCL in {d}: {err}')
    return None, None


def _import_api(
    inv: RepoInventory,
    max_file_bytes: int,
    warnings: list[str],
) -> tuple[dict[str, Any] | None, str | None]:
    for rel in sorted(inv.artifacts['openapi'], key=_rank_shallow_path):
        txt = _safe_read_repo_file(inv.repo_root, rel, max_file_bytes)
        if not txt:
            continue
        spec, err = _try_import_artifact('openapi', txt, rel)
        if spec is not None:
            return spec, rel
        warnings.append(f'Skipped OpenAPI spec {rel}: {err}')
    return None, None


# ───────────────────────── Living Architecture Pack Generator ─────────────────────────

def _normalize_include_diagrams(include_diagrams: Sequence[str] | set[str] | str | None) -> set[str]:
    if include_diagrams is None:
        return set(VALID_DIAGRAM_SLUGS)
    if isinstance(include_diagrams, str):
        raw_items = [tok.strip().lower() for tok in include_diagrams.split(',') if tok.strip()]
    else:
        raw_items = [str(tok).strip().lower() for tok in include_diagrams if str(tok).strip()]
    if not raw_items:
        return set(VALID_DIAGRAM_SLUGS)
    valid_set = set(VALID_DIAGRAM_SLUGS)
    unknown = [x for x in raw_items if x not in valid_set]
    if unknown:
        raise ValueError(
            f"Unknown diagram slug(s): {', '.join(unknown)}. Valid: {', '.join(VALID_DIAGRAM_SLUGS)}"
        )
    return set(raw_items)


def scan_repository(
    repo_dir: str | pathlib.Path,
    *,
    max_modules: int = DEFAULT_MAX_MODULES,
    include_diagrams: Sequence[str] | set[str] | str | None = None,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> ScanResult:
    """Scan `repo_dir` and generate a validated Living Architecture Pack (`ScanResult`)."""
    t0 = time.perf_counter()
    wanted = _normalize_include_diagrams(include_diagrams)

    inv = discover_repo_artifacts(
        repo_dir,
        max_files=max_files,
        max_file_bytes=max_file_bytes,
        max_modules=max_modules,
    )
    warnings: list[str] = list(inv.warnings)
    diagrams: OrderedDict[str, dict[str, Any]] = OrderedDict()
    sources: dict[str, str] = {}

    if inv.files_scanned == 0:
        warnings.append('Repository contains no scannable files; generated minimal overview.')

    def _register(slug: str, spec: dict[str, Any] | None, src_label: str) -> None:
        if spec is None:
            return
        errs, _w = VS.validate_spec(spec, _vc, strict_keys=True)
        if errs:
            warnings.append(f'Generated "{slug}" spec failed strict schema validation: {"; ".join(errs[:3])}')
            return
        diagrams[slug] = spec
        sources[slug] = src_label

    # 1. System & Stack Overview
    if 'overview' in wanted:
        _register('overview', _build_overview_spec(inv), 'synthesized')

    # 2. Internal Module Dependencies
    if 'module-deps' in wanted:
        mod_spec = _build_module_deps_spec(inv)
        if mod_spec is not None:
            mode_tag = 'static-imports (grouped)' if inv.grouped_modules else 'static-imports'
            _register('module-deps', mod_spec, mode_tag)

    # 3. Data Model (ERD: Prisma or SQL DDL)
    if 'erd' in wanted:
        erd_spec, erd_src = _import_erd(inv, max_file_bytes, warnings)
        if erd_spec is not None and erd_src is not None:
            _register('erd', erd_spec, erd_src)

    # 4. CI/CD Pipeline (GitHub Actions)
    if 'ci-cd' in wanted:
        ci_spec, ci_src = _import_cicd(inv, max_file_bytes, warnings)
        if ci_spec is not None and ci_src is not None:
            _register('ci-cd', ci_spec, ci_src)

    # 5. Infrastructure Topology (Docker Compose -> Kubernetes -> Terraform)
    if 'infra' in wanted:
        infra_spec, infra_src = _import_infra(inv, max_file_bytes, warnings)
        if infra_spec is not None and infra_src is not None:
            _register('infra', infra_spec, infra_src)

    # 6. API Surface (OpenAPI / Swagger)
    if 'api' in wanted:
        api_spec, api_src = _import_api(inv, max_file_bytes, warnings)
        if api_spec is not None and api_src is not None:
            _register('api', api_spec, api_src)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return ScanResult(
        inventory=inv,
        diagrams=dict(diagrams),
        sources=sources,
        warnings=warnings,
        elapsed_ms=elapsed_ms,
    )


# ───────────────────────── Batch Output & Single-Session Render Helper ─────────────────────────

def write_scan_pack(
    scan_result: ScanResult,
    out_dir: str | pathlib.Path,
    *,
    render: bool = False,
    interactive_html: bool = False,
    style: str | None = None,
    palette: str | dict[str, Any] | None = None,
    svg_only: bool = False,
    renderer: Callable[..., dict[str, Any] | None] | None = None,
    write_index: bool = True,
    strict: bool = False,
    scale: float = 1.0,
    target: str | None = None,
    lang: str = 'en',
    engine_fn: Callable | None = None,
) -> dict[str, Any]:
    """Write `<slug>.json` specs, optional `ARCHITECTURE.md` index, optionally render all
    diagrams inside a SINGLE warm Playwright browser session (or injectable `renderer`),
    and optionally write a multi-view offline HTML Architecture Explorer (`interactive_html=True`)."""
    out_path = _validate_out_dir_no_symlinks(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    eff_render = bool(render or interactive_html)

    cli_flags: dict[str, Any] = {}
    if style is not None:
        if style not in _vc.STYLES:
            raise ValueError(f"Unsupported style '{style}' (use: {' '.join(_vc.STYLES)})")
        cli_flags['--style'] = style
    if target is not None:
        if target not in _vc.TARGETS:
            raise ValueError(f"Unsupported target '{target}' (use: {' '.join(_vc.TARGETS)})")
        cli_flags['--target'] = target
    if svg_only:
        cli_flags['--standalone-svg'] = True
    pal_arg = str(palette) if isinstance(palette, pathlib.Path) else palette
    cli_pal = VS.load_palette(pal_arg, chet) if pal_arg is not None else None

    written_specs: dict[str, str] = {}
    prepared: list[tuple[str, dict[str, Any], RenderContext]] = []
    errors: list[str] = []
    warnings: list[str] = list(scan_result.warnings)

    for raw_slug, raw_spec in scan_result.diagrams.items():
        slug = _sanitize_slug(raw_slug)
        spec_copy = copy.deepcopy(raw_spec)
        if style is not None:
            spec_copy['style'] = style
        if pal_arg is not None:
            if isinstance(pal_arg, str) and pal_arg.strip() in VS.PALETTES:
                spec_copy['palette'] = pal_arg.strip()
            elif cli_pal is not None:
                # Embed resolved custom palette dict so saved JSON specs stay self-contained & re-renderable
                spec_copy['palette'] = copy.deepcopy(cli_pal)
            elif isinstance(pal_arg, dict):
                spec_copy['palette'] = copy.deepcopy(pal_arg)
        if target is not None:
            spec_copy['target'] = target

        spec_path = _ensure_within_dir(out_path / f'{slug}.json', out_path)
        spec_path.write_text(json.dumps(spec_copy, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        written_specs[slug] = str(spec_path)

        if eff_render:
            job_ctx = RenderContext.from_spec(
                spec_copy,
                cli_flags=cli_flags,
                cli_pal=cli_pal,
                scale=scale,
                svg_only=svg_only,
                base_dir=out_path,
            )
            prepared.append((slug, spec_copy, job_ctx))

    index_path: pathlib.Path | None = None
    if write_index:
        index_path = _ensure_within_dir(out_path / 'ARCHITECTURE.md', out_path)
        md = scan_result.format_markdown_index(out_dir=out_path, md_dir=out_path, svg_only=svg_only)
        index_path.write_text(md, encoding='utf-8')

    rendered_results: dict[str, dict[str, Any]] = {}
    rendered_svgs: OrderedDict[str, str] = OrderedDict()
    all_ok = True

    if eff_render and prepared:
        if renderer is not None:
            for slug, spec_copy, job_ctx in prepared:
                try:
                    for suf in ('.excalidraw', '.svg', '-light.png', '-dark.png'):
                        _ensure_within_dir(out_path / f'{slug}{suf}', out_path)
                    rec = renderer(spec_copy, out_path, slug, job_ctx)
                except (Loi, Exception) as exc:
                    msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                    rec = {'ok': False, 'name': slug, 'errors': [msg], 'warnings': [], 'outputs': {}}
                if rec is None:
                    rec = {'ok': True, 'name': slug, 'errors': [], 'warnings': [], 'outputs': {}}
                if isinstance(rec.get('svg'), str) and rec['svg'].strip():
                    rendered_svgs[slug] = rec['svg']
                rendered_results[slug] = rec
                if not rec.get('ok', True):
                    all_ok = False
                    for e in rec.get('errors') or ['render failed']:
                        errors.append(f'{slug}: {e}')
                for w in rec.get('warnings') or ():
                    warnings.append(f'{slug}: {w}')
        else:
            import ve_render as _vr
            from playwright.sync_api import sync_playwright

            eng = (engine_fn or _vr._engine)()
            eng._ensure_bundle(prefer_slim=True)

            with sync_playwright() as pw:
                browser = _vr._launch(pw)
                bctx = None
                page_errors: list[str] = []
                try:
                    first_cot = prepared[0][2].cot or COT
                    bctx = browser.new_context(device_scale_factor=scale)
                    exca_pg, preview_pg = _vr._init_browser_pages(
                        bctx, GOC_WEB, eng, page_errors, cot=first_cot,
                    )
                    pages = (exca_pg, preview_pg, bctx)
                    for slug, spec_copy, job_ctx in prepared:
                        try:
                            for suf in ('.excalidraw', '.svg', '-light.png', '-dark.png'):
                                _ensure_within_dir(out_path / f'{slug}{suf}', out_path)
                            rec = _vr.render_spec(
                                spec_copy,
                                out_path,
                                name=slug,
                                ctx=job_ctx,
                                standalone=svg_only,
                                strict=strict,
                                base_dir=out_path,
                                quiet=True,
                                engine_fn=engine_fn,
                                _pages=pages,
                            )
                        except (Loi, Exception) as exc:
                            msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                            if page_errors:
                                msg = f'{msg} | {page_errors[-1][:200]}'
                            rec = {'ok': False, 'name': slug, 'errors': [msg], 'warnings': [], 'outputs': {}}
                        if isinstance(rec.get('svg'), str) and rec['svg'].strip():
                            rendered_svgs[slug] = rec['svg']
                        # Strip raw SVG / ctx object for clean JSON-serializable summary
                        clean_rec = {k: v for k, v in rec.items() if k not in ('svg', 'ctx')}
                        rendered_results[slug] = clean_rec
                        if not clean_rec.get('ok', False):
                            all_ok = False
                            for e in clean_rec.get('errors') or ['render failed']:
                                errors.append(f'{slug}: {e}')
                        for w in clean_rec.get('warnings') or ():
                            warnings.append(f'{slug}: {w}')
                finally:
                    if bctx is not None:
                        try:
                            bctx.close()
                        except Exception:
                            pass
                    try:
                        browser.close()
                    except Exception:
                        pass

    explorer_path: pathlib.Path | None = None
    if interactive_html:
        views: OrderedDict[str, str] = OrderedDict()
        for raw_slug in scan_result.diagrams:
            slug = _sanitize_slug(raw_slug)
            svg_body = rendered_svgs.get(slug)
            if not svg_body:
                cand_svg = out_path / f'{slug}.svg'
                if cand_svg.is_file():
                    try:
                        safe_svg = _ensure_within_dir(cand_svg, out_path)
                        svg_body = _vfg.open_readonly_nofollow(safe_svg).decode('utf-8')
                    except (ValueError, OSError, UnicodeDecodeError):
                        svg_body = None
            if svg_body and svg_body.strip():
                views[slug] = svg_body
        if views:
            import ve_explorer as _vexp
            try:
                explorer_path = _vexp.write_interactive_html(
                    out_path / 'architecture-explorer.html',
                    title=f'{scan_result.inventory.repo_name} — Architecture Explorer',
                    caption=f'{len(views)} interactive architecture view(s) generated by ve --scan --scan-html',
                    palette=cli_pal if cli_pal is not None else pal_arg,
                    views=views,
                    lang=lang or 'en',
                    root_dir=out_path,
                )
            except (ValueError, OSError) as exc:
                all_ok = False
                errors.append(f'interactive HTML explorer failed: {exc}')

    return {
        'ok': all_ok and not errors,
        'outDir': str(out_path),
        'specs': written_specs,
        'index': str(index_path) if index_path is not None else None,
        'interactiveHtml': str(explorer_path) if explorer_path is not None else None,
        'rendered': rendered_results,
        'errors': errors,
        'warnings': warnings,
        'diagramCount': len(written_specs),
    }


def format_scan_summary(scan_result: ScanResult, pack_result: dict[str, Any] | None = None) -> str:
    """Format a concise human-readable CLI summary for `ve.py --scan`."""
    inv = scan_result.inventory
    langs = ', '.join(f'{k}:{v}' for k, v in list(inv.languages.items())[:5]) or 'none'
    lines = [
        f'✓ scan {inv.repo_name}: {inv.files_scanned} files · {inv.module_count} source modules · '
        f'{len(scan_result.diagrams)} diagram(s) ({scan_result.elapsed_ms:.0f}ms)',
        f'  • languages: {langs}',
    ]
    if inv.frameworks:
        lines.append(f'  • stack: {", ".join(inv.frameworks[:10])}')
    for slug in scan_result.diagrams:
        src = scan_result.sources.get(slug, 'synthesized')
        lines.append(f'  • diagram [{slug}]: {src}')
    if pack_result:
        lines.append(f'  → output: {pack_result["outDir"]}')
        if pack_result.get('index'):
            lines.append(f'  → index:  {pack_result["index"]}')
        if pack_result.get('interactiveHtml'):
            lines.append(f'  → explorer: {pack_result["interactiveHtml"]}')
    for w in scan_result.warnings[:10]:
        lines.append(f'  • warn: {w}')
    return '\n'.join(lines)
