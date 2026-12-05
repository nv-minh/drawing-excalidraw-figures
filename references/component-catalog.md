# Technical Component Catalog: 17 Domains, 20 Shape Families, 258 Presets

Never draw PostgreSQL, Redis, Kafka, Nginx, S3, a router, a CI/CD pipeline, a lakehouse, and a K8s Pod as identical rectangles. Every component maps to **1 of 20 hand-drawn silhouette families** paired with **194 offline brand SVG logos** (`assets/tech-logos.json`, 77 aliases) or **188 hand-drawn vector icons** (`assets/icons.json`).

Live CLI catalogs: `python3 scripts/ve.py --presets` (258 presets + 85 aliases) · `python3 scripts/ve.py --icons`.

## Usage Rules

- **Prefer `{"t": "node", "preset": "<name>"}`** for named technologies; any property (`w`, `h`, `text`, `sub`, `color`, `fill`, `kind`, `icon`, `iconStyle`, `iconPos`, `replicas`, `segments`, `items`, `tag`, `tags`) overrides the preset default.
- **Or call a family macro directly:** `db`, `cache`, `bucket`, `queue`, `pipe`, `gateway`, `service`, `stack`, `window`, `cloud`, `monitor`, `ai`, `rack`, `net`, `eip`, `repo`, `lake`, `ledger`, `cluster`, `bus` (plus standalone macros `person`, `doc`, `frame`).
- **Keep ≤ ~6 shape families per figure** so the diagram scans cleanly.
- **Type `sequence` actors and `swimlane` nodes** using `preset`, `kind`, or `icon`.

## The 17 Domains (258 Presets)

### 1. Clients & Entry Points (14)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Human / Actor | `person` | Stick figure | `user` |
| Web Browser / SPA | `window` (`browser`) | 3-dot window + title bar | `browser`, `webapp`, `react`, `nextjs`, `vue`, `angular` |
| Mobile App | `window` (`mobile`) | Phone bezel + notch + home bar | `mobile`, `ios`, `android`, `flutter` |
| CLI / Terminal | `window` (`terminal`) | Dark frame + `>_` prompt | `cli`, `terminal` |
| IoT / Sensor | `window` (`iot`) | Square microchip + 12 pins | `iot` |

### 2. Edge & Networking (20)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| DNS | `gateway` (`dns`) | Globe with meridian & equator | `dns`, `route53` |
| CDN / Edge PoP | `cloud` (`cdn`) | Cloud + 3 edge PoP dots | `cdn`, `cloudflare`, `cloudfront`, `fastly` |
| Load Balancer | `gateway` (`lb`) | Hexagon + 1→3 fan-out | `lb`, `alb`, `nlb`, `nginx`, `haproxy`, `envoy`, `traefik` |
| API Gateway | `gateway` (`gateway`) | Tall vertical portal gate | `gateway`, `apigateway`, `kong` |
| WAF / Firewall | `gateway` (`waf`) | Security shield crest | `waf`, `firewall` |
| Service Mesh | `gateway` (`mesh`) | Sidecar hexagon | `istio`, `linkerd` |

### 3. Compute & Services (30)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Microservice / API | `service` (`api`) | Rounded compute box (+ `replicas` → `stack`) | `service`, `api`, `nodejs`, `nestjs`, `python`, `fastapi`, `go`, `java`, `spring`, `rust`, `dotnet`, `graphql`, `grpc`, `ec2` |
| Container / K8s | `service` (`container`) | Container rib lines | `docker`, `kubernetes`, `ecs`, `eks` |
| Serverless (FaaS) | `service` (`fn`) | Chamfered octagon + bolt | `fn`, `lambda`, `cloudrun`, `cloudfunctions` |
| Background Worker | `service` (`worker`) | Box + gear glyph | `worker`, `temporal` |
| Cron / Scheduler | `service` (`cron`) | Box + clock glyph | `cron`, `airflow` |
| ETL / Stream Proc | `service` (`etl`) | Chevron transform block | `etl`, `spark`, `flink`, `dbt` |

### 4. Databases & Storage (35)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Relational / SQL | `db` (`sql`) | 3 stacked circular discs | `sql`, `postgres`, `mysql`, `mariadb`, `sqlite`, `cockroachdb`, `rds`, `aurora`, `supabase` |
| Document DB | `db` (`doc`) | Cylinder + `{ }` braces | `mongodb`, `firestore` |
| Key-Value Store | `db` (`kv`) | Cylinder + `k → v` | `dynamodb`, `etcd` |
| Columnar / OLAP | `db` (`col`) | Cylinder + vertical bars | `cassandra`, `scylladb`, `clickhouse`, `duckdb`, `snowflake`, `bigquery`, `redshift` |
| Search Engine | `db` (`search`) | Cylinder + magnifying glass | `elasticsearch`, `opensearch`, `meilisearch` |
| Graph DB | `db` (`graph`) | Cylinder + 3 linked nodes | `neo4j` |
| Time-Series DB | `db` (`ts`) | Cylinder + waveform sparkline | `influxdb`, `timescaledb` |
| Vector DB | `db` (`vector`) | Cylinder + vector axes & dots | `qdrant`, `pinecone`, `milvus`, `vectordb` |
| Block / File Disk | `db` (`disk`) | Drive platter + LED | `disk` |
| Object Storage | `bucket` | Tapered trapezoid bucket | `bucket`, `s3`, `gcs`, `minio` |

*(For files/configs/documents, use the standalone macro `{"t": "doc", ...}` directly — `doc` is a macro type, not a `node` preset.)*

### 5. Caching & In-Memory (5)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| In-Memory Cache | `cache` | Layered RAM slab + bolt | `cache`, `redis`, `memcached`, `valkey`, `elasticache` |

### 6. Messaging & Streaming (15)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Message Queue | `queue` (`fifo`) | Open-ended rail channel + slots | `queue`, `rabbitmq`, `sqs`, `celery`, `bullmq` |
| Dead Letter Queue | `queue` (`dlq`) | Dashed `err` channel + `×` | `dlq` |
| Pub/Sub / Topic | `queue` (`pubsub`) | Open channel + 1→3 fan-out | `pubsub`, `sns`, `eventbridge`, `nats` |
| Partitioned Stream | `pipe` (`segments`) | Lying partitioned cylinder | `stream`, `kafka`, `kinesis`, `pulsar` |
| CDC / Outbox | `service` (`cdc`) | Box + log-to-stream glyph | `cdc` |

### 7. Resilience & Security (14)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Rate Limiter | `gateway` (`ratelimit`) | Gate + throttle bars + red cap | `ratelimit` |
| Circuit Breaker | `gateway` (`breaker`) | 2 contacts + hinged switch arm | `breaker` |
| Distributed Lock | `service` (`lock`) | Box + padlock glyph | `lock`, `consul` |
| Secrets / KMS | `service` (`vault`) | Box + padlock glyph | `vault`, `kms`, `secretsmanager` |
| Identity / Auth | `gateway` (`auth`) | Shield crest + padlock | `auth`, `auth0`, `keycloak`, `okta`, `cognito`, `oauth`, `iam` |

### 8. Observability (15)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Metrics / Dashboard | `monitor` (`metrics`) | Screen + ascending bars | `metrics`, `prometheus`, `grafana`, `datadog`, `cloudwatch` |
| Logs / Errors | `monitor` (`logs`) | Screen + stacked log lines | `logs`, `sentry`, `kibana`, `splunk`, `fluentd` |
| Distributed Trace | `monitor` (`trace`) | Screen + waterfall spans | `trace`, `opentelemetry`, `jaeger` |
| Alerting / On-Call | `monitor` (`alert`) | Screen + warning triangle | `alert`, `pagerduty` |

### 9. AI, ML & External (20)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| LLM / Model | `ai` (`llm`) | Card + 4-point sparkle `✦` | `llm`, `openai`, `anthropic`, `claude`, `gemini`, `ollama`, `vllm`, `huggingface`, `pytorch` |
| AI Agent | `ai` (`agent`) | Card + sparkle + loop ring | `agent`, `langchain` |
| Embeddings | `ai` (`embed`) | Card + vector cells strip | `embed` |
| Guardrail | `ai` (`guardrail`) | Card + shield crest | `guardrail` |
| MCP / Tool | `service` (`tool`) | Box + plug connector | `mcp` |
| External SaaS | `cloud` (`dashed`) | Dashed cloud + logo | `stripe`, `google`, `twilio`, `slack`, `github`, `external` |

### 10. Hardware & Infra (13)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Server / Rack | `rack` (`server`) | 3-bay 1U rack tower + LEDs | `server`, `baremetal`, `linux`, `ubuntu`, `debian` |
| GPU / Accelerator | `rack` (`gpu`) | 3×2 tensor chip + heatsink pins | `gpu`, `nvidia`, `tpu`, `amd`, `intel` |
| VM / Hypervisor | `rack` (`vm`) | Host + hypervisor bar + 2 VMs | `vm`, `hypervisor` |
| Bastion Host | `rack` (`bastion`) | Hardened rack + shield & lock | `bastion` |

### 11. Network Topology (10)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| L3 Router | `net` (`router`) | Round disc + 4 diagonal arrows | `router`, `cisco` |
| L2 Switch | `net` (`switch`) | Opposing `⇄` arrows + 5 ports | `switch` |
| Perimeter Firewall | `net` (`firewall`) | Staggered brick wall | `netfirewall`, `pfsense` |
| VPN Tunnel | `net` (`vpn`) | Cylindrical tunnel + padlock | `vpn`, `wireguard`, `tailscale`, `openvpn` |
| NAT Gateway | `net` (`nat`) | Split IP translation box | `nat` |

### 12. EIP Messaging (6)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Content Router | `eip` (`router`) | 1 → diamond → 3 branches | `eip-router` |
| Splitter | `eip` (`splitter`) | 1 tall card → 3 small cards | `splitter` |
| Aggregator | `eip` (`aggregator`) | 3 small cards → 1 tall card | `aggregator` |
| Filter | `eip` (`filter`) | Horizontal trapezoid funnel | `filter` |
| Wire Tap | `eip` (`wiretap`) | Main channel + downward tap | `wiretap` |
| Webhook | `eip` (`webhook`) | 3-node callback hook | `webhook` |

### 13. DevOps & CI/CD (20)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Git Repository | `repo` (`git`) | Tabbed folder + branch graph | `git`, `gitlab`, `bitbucket` |
| CI/CD & IaC | `repo` (`pipeline`) | 3 interlocked chevrons `▶▶▶` | `pipeline`, `githubactions`, `jenkins`, `argocd`, `circleci`, `ansible`, `terraform`, `pulumi`, `flyway` |
| Artifact Registry | `repo` (`registry`) | 3D isometric cube | `registry`, `harbor`, `npm`, `pypi`, `helm` |
| Feature Flag | `repo` (`flag`) | Stadium `ON/OFF` pill switch | `flag`, `launchdarkly`, `posthog` |

### 14. Data Platform & BI (19)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Data Warehouse | `lake` (`warehouse`) | Pitched roof + 3 column bays | `warehouse`, `trino`, `presto` |
| Data Lakehouse | `lake` (`lakehouse`) | Pitched roof + water waves | `lakehouse`, `databricks` |
| BI Dashboard | `lake` (`bi`) | Screen + pie, bars, sparkline | `bi`, `superset`, `metabase`, `tableau`, `looker`, `powerbi` |
| Feature Store | `lake` (`featurestore`) | Bolt + 3×3 feature grid | `featurestore`, `mlflow`, `wandb` |
| Data Ingestion (ELT) | `service` (`etl`) | Chevron transform block | `airbyte` |
| Workflow Scheduler | `service` (`cron`) | Box + clock glyph | `prefect` |
| Distributed Compute | `service` (`worker`) | Box + gear glyph | `ray` |
| GraphQL / ORM API | `service` (`api`) | Rounded compute box + logo | `hasura`, `prisma` |

### 15. Ledger & Consensus (6)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Blockchain / Ledger | `ledger` (`blockchain`) | 3 chained blocks `[■]═[■]═[■]` | `blockchain`, `ledger`, `ethereum`, `chainlink` |
| Write-Ahead / Raft Log | `ledger` (`wal`) | Open-right append tape + arrow | `wal` |
| Merkle Tree | `ledger` (`merkle`) | Framed 1→2→4 binary hash tree | `merkle` |

### 16. Orchestration & Fleet (9)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Kubernetes Pod | `cluster` (`pod`) | CNCF hexagon + 2 containers | `pod` |
| Control Plane | `cluster` (`controlplane`) | Hexagon hub + 6 spokes | `controlplane`, `rancher`, `openshift`, `nomad` |
| Node Group / Fleet | `cluster` (`nodegroup`) | Dashed elastic frame + `↔` bar | `nodegroup`, `fly`, `railway`, `render` |

### 17. Channels & IPC (7)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Event Bus | `bus` (`eventbus`) | Double-railed bar + tap stubs | `eventbus` |
| WebSocket / Bi-Di | `bus` (`socket`) | Stadium conduit + `⇄` arrows | `websocket`, `socketio`, `webrtc`, `mqtt` |
| Ring Buffer / SHM | `bus` (`ipc`) | 6-slot concentric ring buffer | `ringbuffer`, `shm` |

## Quick Example & Icon Styles

```json
[
  {"t": "node", "id": "mob", "preset": "mobile",   "x": 0,   "y": 90,  "text": "Mobile"},
  {"t": "node", "id": "lb",  "preset": "nginx",    "rightOf": "mob",   "gap": 70, "text": "Nginx LB"},
  {"t": "node", "id": "api", "preset": "nestjs",   "rightOf": "lb",    "gap": 70, "text": "Order API", "replicas": 3, "color": "l4", "tag": "×3"},
  {"t": "node", "id": "pg",  "preset": "postgres", "rightOf": "api",   "gap": 90, "y": 10,  "text": "Orders DB"},
  {"t": "node", "id": "rd",  "preset": "redis",    "below": "pg",      "gap": 42, "text": "Cart Cache", "sub": "TTL 60s"},
  {"t": "node", "id": "kf",  "preset": "kafka",    "below": "rd",      "gap": 42, "text": "order.events", "segments": 3}
]
```

Set `"iconStyle"` at spec or element level: `"brand"` (default, offline colored SVG on `lit-light` pill), `"vector"` (monochrome Excalidraw strokes recolored by token), or `"none"` (silhouette only).
