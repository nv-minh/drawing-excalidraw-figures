# Technical Component Catalog: 15 Domains, 20 Shape Families, 258 Presets

A technical or system-design figure fails the "drop the text" test when PostgreSQL, Redis, Kafka, Nginx, S3, a Cisco Router, a CI/CD pipeline, a Data Lakehouse, and a Kubernetes Pod are all drawn as identical rounded rectangles.
Every infrastructure component in this skill maps to **one of 20 unmistakable hand-drawn silhouette families** (~65 distinct visual silhouettes, keeping the classic *"one silhouette per family, told apart by a mark inside"* discipline) paired with an **offline brand SVG logo badge** (or `"iconStyle": "vector"` for monochrome hand-drawn strokes).

Run `python3 scripts/ve.py --presets` for the full live list of 258 presets, and `python3 scripts/ve.py --icons` for all 194 bundled brand SVG logos + 188 hand-drawn vector icons.

## Quick rule

- **Use `t: "node"` + `preset` first** for named technologies (`postgres`, `redis`, `kafka`, `rabbitmq`, `nginx`, `alb`, `s3`, `nvidia`, `cisco`, `wireguard`, `argocd`, `databricks`, `ethereum`, `pod`, `websocket`, `openai`...). Every property (`w`, `h`, `text`, `color`, `fill`, `kind`, `icon`, `iconStyle`, `replicas`, `segments`, `items`, `sub`) overrides the preset default.
- **Or use the dedicated family macro directly** (`db`, `cache`, `bucket`, `queue`, `pipe`, `gateway`, `service`, `stack`, `window`, `cloud`, `monitor`, `ai`, `rack`, `net`, `eip`, `repo`, `lake`, `ledger`, `cluster`, `bus`, plus `person`, `doc`, `frame`) and attach `"icon": "<name>"`.
- **Keep to ~6 shape families per figure.** Having 20 families across 15 domains guarantees the right silhouette for *any* technical topic; any single diagram still stays clean and focused.
- **In `sequence` diagrams**, type the actors too (`"preset"`, `"kind"`, or `"icon"` on each actor) so a client, load balancer, service, cache, database, router, or queue do not look like identical boxes.

---

## The 15 Technical & System Design Domains

### 1. Clients & Entry Points
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Human / Actor | `person` | Stick figure | `user` |
| Web Browser / SPA | `window` (`kind: "browser"`) | Window with 3 dots + title bar | `browser`, `webapp`, `react`, `nextjs`, `vue`, `angular` |
| Mobile App | `window` (`kind: "mobile"`) | Tall phone bezel + speaker notch + home bar | `mobile`, `ios`, `android`, `flutter` |
| CLI / Terminal | `window` (`kind: "terminal"`) | Frame + `>_` prompt header | `cli`, `terminal` |
| IoT / Edge Sensor | `window` (`kind: "iot"`) | Square microchip with 12 pins on 4 sides | `iot` |

### 2. Edge, Networking & Traffic Routing
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| DNS | `gateway` (`kind: "dns"`) | Globe with meridian & equator | `dns`, `route53` |
| CDN / Edge PoP | `cloud` (`kind: "cdn"`) | Cloud + 3 edge PoP dots | `cdn`, `cloudflare`, `cloudfront`, `fastly` |
| Load Balancer (L4/L7) | `gateway` (`kind: "lb"`) | Hexagon + 1→3 fan-out arrows | `lb`, `alb`, `nlb`, `nginx`, `haproxy`, `envoy`, `traefik` |
| API Gateway / Reverse Proxy | `gateway` (`kind: "gateway"`) | Tall vertical gate with portal bars | `gateway`, `apigateway`, `kong` |
| WAF / Firewall | `gateway` (`kind: "waf"`) | Security shield crest | `waf`, `firewall` |
| Service Mesh / Sidecar | `gateway` (`kind: "mesh"`) | Compact sidecar hexagon | `istio`, `linkerd` |
| VPC / Subnet / Cluster | `frame` (`icon: "vpc"`) | Solid/dashed boundary + corner icon | `frame` with `icon: "vpc"` / `"kubernetes"` |

### 3. Compute, Containers, Serverless & Data Processing
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Microservice / API | `service` (`kind: "api"`) | Rounded service box + logo badge + optional `sub` | `service`, `api`, `nodejs`, `nestjs`, `python`, `fastapi`, `go`, `java`, `spring`, `rust`, `dotnet`, `graphql`, `grpc`, `ec2` |
| Scaled Cluster (`×N`) | `stack` (or `service` `replicas: N`) | Offset stack of boxes + bottom-right badge | Any service preset + `"replicas": 3` |
| Container / Pod | `service` (`kind: "container"`) | Box with container rib lines | `docker`, `kubernetes`, `ecs`, `eks` |
| Serverless Function (FaaS) | `service` (`kind: "fn"`) | Chamfered octagon + lightning bolt | `fn`, `lambda`, `cloudrun`, `cloudfunctions` |
| Background Worker | `service` (`kind: "worker"`) | Box + gear/cog glyph | `worker`, `temporal` |
| Cron / Job Scheduler | `service` (`kind: "cron"`) | Box + clock face glyph | `cron`, `airflow` |
| ETL / Stream Processor | `service` (`kind: "etl"`) | Chevron pipeline transform block | `etl`, `spark`, `flink`, `dbt` |

### 4. Databases & Persistent Storage
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Relational / SQL (OLTP) | `db` (`kind: "sql"`) | **3 stacked circular discs** + DB logo | `sql`, `postgres`, `mysql`, `mariadb`, `sqlite`, `cockroachdb`, `rds`, `aurora`, `supabase` |
| Document DB (NoSQL) | `db` (`kind: "doc"`) | Cylinder + `{ }` braces | `mongodb`, `firestore` |
| Persistent Key-Value | `db` (`kind: "kv"`) | Cylinder + `k → v` | `dynamodb`, `etcd` |
| Columnar / Warehouse (OLAP) | `db` (`kind: "col"`) | Cylinder + vertical column bars | `cassandra`, `scylladb`, `clickhouse`, `duckdb`, `snowflake`, `bigquery`, `redshift` |
| Search / Full-Text Engine | `db` (`kind: "search"`) | Cylinder + hand-drawn magnifying glass | `elasticsearch`, `opensearch`, `meilisearch` |
| Graph Database | `db` (`kind: "graph"`) | Cylinder + 3 connected nodes | `neo4j` |
| Time-Series DB (TSDB) | `db` (`kind: "ts"`) | Cylinder + waveform sparkline | `influxdb`, `timescaledb` |
| Vector Database (AI/RAG) | `db` (`kind: "vector"`) | Cylinder + vector axes & dots | `qdrant`, `pinecone`, `milvus`, `vectordb` |
| Object Storage / Data Lake | `bucket` | **Trapezoid bucket** (wider rim, tapered sides) | `bucket`, `s3`, `gcs`, `minio` |
| Block / File Disk | `db` (`kind: "disk"`) | Shallow drive platter + LED dot | `disk` |
| File / Config / Document | `doc` | Folded-corner sheet | `doc` |

### 5. Caching & In-Memory Stores
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| In-Memory Cache / Fast KV | `cache` | **Layered RAM slab + lightning bolt** (distinct from disk `db`) | `cache`, `redis`, `memcached`, `valkey`, `elasticache` |

### 6. Messaging, Streaming & Enterprise Integration Patterns (EIP)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Message Queue (Point-to-Point) | `queue` (`kind: "fifo"`) | **Open-ended horizontal rail channel** + hachure messages | `queue`, `rabbitmq`, `sqs`, `bullmq`, `celery` |
| Pub/Sub Topic / Event Bus | `queue` (`kind: "pubsub"`) | Open channel + 1→3 broadcast fan-out | `pubsub`, `sns`, `eventbridge`, `nats` |
| Dead Letter Queue (DLQ) | `queue` (`kind: "dlq"`) | Dashed `err` open channel + `×` mark | `dlq` |
| Event Stream / Partitioned Log | `pipe` (`segments: N`) | **Horizontal lying cylinder** split into partitions | `stream`, `kafka`, `kinesis`, `pulsar` |
| CDC / Outbox Connector | `service` (`kind: "cdc"`) | Box + log-to-stream arrow glyph | `cdc` |

### 7. Resilience & Distributed Coordination
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Rate Limiter / Throttler | `gateway` (`kind: "ratelimit"`) | Gate + 3 throttle bars + red cap line | `ratelimit` |
| Circuit Breaker | `gateway` (`kind: "breaker"`) | Electrical switch (2 contacts + hinged arm) | `breaker` |
| Distributed Lock / Registry | `service` (`kind: "lock"`) | Box + padlock glyph | `lock`, `consul` |

### 8. Security & Identity
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Identity Provider / Auth / IAM | `gateway` (`kind: "auth"`) | Shield crest + padlock glyph | `auth`, `auth0`, `keycloak`, `okta`, `cognito`, `oauth`, `iam` |
| Secrets Manager / KMS / Vault | `service` (`kind: "vault"`) | Box + padlock glyph | `vault`, `kms`, `secretsmanager` |

### 9. Observability & Telemetry
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Metrics / Dashboard | `monitor` (`kind: "metrics"`) | Screen + 3 ascending chart bars | `metrics`, `prometheus`, `grafana`, `datadog`, `cloudwatch` |
| Log Aggregator / Errors | `monitor` (`kind: "logs"`) | Screen + stacked log lines | `logs`, `sentry`, `kibana`, `splunk`, `fluentd` |
| Distributed Tracing | `monitor` (`kind: "trace"`) | Screen + 3 staggered waterfall spans | `trace`, `opentelemetry`, `jaeger` |
| Alerting / On-Call | `monitor` (`kind: "alert"`) | Screen + warning triangle | `alert`, `pagerduty` |

### 10. AI, ML, RAG, Agents & External SaaS
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| LLM / Model Serving | `ai` (`kind: "llm"`) | Card + 4-point sparkle `✦` | `llm`, `openai`, `anthropic`, `claude`, `gemini`, `ollama`, `vllm`, `huggingface`, `pytorch` |
| AI Agent / Orchestrator | `ai` (`kind: "agent"`) | Card + sparkle `✦` + feedback loop ring | `agent`, `langchain` |
| Embeddings / Reranker | `ai` (`kind: "embed"`) | Card + vector cells strip | `embed` |
| Guardrail / Safety Filter | `ai` (`kind: "guardrail"`) | Card + shield crest | `guardrail` |
| MCP Server / Tool | `service` (`kind: "tool"`) | Box + plug connector | `mcp` |
| External 3rd-Party SaaS | `cloud` (`dashed: true`) | Dashed cloud + brand logo | `stripe`, `google`, `twilio`, `slack`, `github`, `external` |

### 11. Hardware, Infrastructure & HPC (`rack`)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Bare-Metal / Server Rack | `rack` (`kind: "server"`) | Vertical 3-bay 1U rack tower + drive vents & LEDs | `server`, `baremetal`, `linux`, `ubuntu`, `debian` |
| GPU / AI Accelerator | `rack` (`kind: "gpu"`) | Chip with 3×2 tensor-core matrix + top/bottom pins | `gpu`, `nvidia`, `tpu`, `amd`, `intel` |
| VM / Hypervisor Host | `rack` (`kind: "vm"`) | Host frame split by hypervisor bar + 2 isolated VM slices | `vm`, `hypervisor` |
| Bastion / Jump Host | `rack` (`kind: "bastion"`) | Hardened server rack + security shield & padlock | `bastion` |

### 12. Network Topology L2/L3 & Perimeter (`net`)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| L3 Network Router | `net` (`kind: "router"`) | Round Cisco-style disc with 4 diagonal arrows | `router`, `cisco` |
| L2 Ethernet Switch | `net` (`kind: "switch"`) | Wide chassis with opposing `⇄` arrows + 5 port squares | `switch` |
| Perimeter Firewall | `net` (`kind: "firewall"`) | Staggered brick-wall perimeter block | `netfirewall`, `pfsense` |
| VPN / Encrypted Tunnel | `net` (`kind: "vpn"`) | Horizontal cylindrical tunnel + centered padlock | `vpn`, `wireguard`, `tailscale`, `openvpn` |
| NAT Gateway | `net` (`kind: "nat"`) | Split box with dashed center divider + opposing `⇄` arrows | `nat` |

### 13. Enterprise Integration Patterns (`eip`) & Realtime Channels (`bus`)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Content-Based Router | `eip` (`kind: "router"`) | 1 input → decision diamond → 3 selective branches | `eip-router` |
| Message Splitter | `eip` (`kind: "splitter"`) | 1 tall composite block splitting into 3 small cards | `splitter` |
| Message Aggregator | `eip` (`kind: "aggregator"`) | 3 small incoming cards merging into 1 tall block | `aggregator` |
| Message Filter | `eip` (`kind: "filter"`) | Horizontal trapezoid funnel narrowing left-to-right | `filter` |
| Wire Tap | `eip` (`kind: "wiretap"`) | Main horizontal channel + perpendicular downward tap | `wiretap` |
| Webhook / Trigger | `eip` (`kind: "webhook"`) | 3-node connected callback hook loop | `webhook` |
| Event Bus / System Backbone | `bus` (`kind: "eventbus"`) | Thick double-railed horizontal bar with top/bottom tap stubs | `eventbus` |
| WebSocket / Bi-Di Channel | `bus` (`kind: "socket"`) | Stadium pill conduit with full-duplex `→ / ←` arrows | `websocket`, `socketio`, `webrtc`, `mqtt` |
| Ring Buffer / Shared Memory | `bus` (`kind: "ipc"`) | Concentric 6-slot circular ring buffer with active entries | `ringbuffer`, `shm` |

### 14. DevOps, CI/CD, Registries & Cloud-Native Orchestration (`repo` & `cluster`)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Git Repository | `repo` (`kind: "git"`) | Tabbed folder with Git commit/branch graph inside | `git`, `gitlab`, `bitbucket` |
| CI/CD & IaC Pipeline | `repo` (`kind: "pipeline"`) | 3 interlocked horizontal chevron stages (`▶ ▶ ▶`) | `pipeline`, `githubactions`, `jenkins`, `argocd`, `circleci`, `ansible`, `terraform`, `pulumi`, `flyway` |
| Artifact / Container Registry | `repo` (`kind: "registry"`) | 3D isometric package cube | `registry`, `harbor`, `npm`, `pypi`, `helm` |
| Feature Flag / Toggle | `repo` (`kind: "flag"`) | Stadium pill `ON/OFF` toggle switch | `flag`, `launchdarkly`, `posthog` |
| Kubernetes Pod | `cluster` (`kind: "pod"`) | CNCF hexagon capsule enclosing 2 container squares | `pod` |
| Control Plane / Orchestrator | `cluster` (`kind: "controlplane"`) | Hexagon hub with central core + 6 radiating spokes | `controlplane`, `rancher`, `openshift`, `nomad` |
| Auto-Scaling Fleet / Node Pool | `cluster` (`kind: "nodegroup"`) | Dashed elastic frame + nodes + horizontal `↔` scale bar | `nodegroup`, `fly`, `railway`, `render` |

### 15. Data Platform, Lakehouse, BI & Immutable Ledger (`lake` & `ledger`)
| Component | Macro / `kind` | Silhouette | Presets |
|---|---|---|---|
| Data Warehouse (OLAP) | `lake` (`kind: "warehouse"`) | Pitched-roof warehouse building + 3 storage column bays | `warehouse`, `trino`, `presto` |
| Data Lakehouse | `lake` (`kind: "lakehouse"`) | Pitched roof + smooth horizontal water waves across basin | `lakehouse`, `databricks` |
| BI / Analytics Dashboard | `lake` (`kind: "bi"`) | Dashboard screen with pie chart, 3 bars & KPI sparkline | `bi`, `superset`, `metabase`, `tableau`, `looker`, `powerbi` |
| ML Feature Store / Tracking | `lake` (`kind: "featurestore"`) | Lightning bolt + structured 3×3 feature matrix grid | `featurestore`, `mlflow`, `wandb` |
| Immutable Ledger / Blockchain | `ledger` (`kind: "blockchain"`) | 3 linked blocks joined by chain links (`[■]═[■]═[■]`) | `blockchain`, `ledger`, `ethereum`, `chainlink` |
| Write-Ahead / Raft Log | `ledger` (`kind: "wal"`) | Open-right horizontal tape with hatched tail + append arrow | `wal` |
| Merkle / Verifiable Tree | `ledger` (`kind: "merkle"`) | Framed binary hash tree (1 → 2 → 4 nodes) | `merkle` |

---

## Short Spec Examples

### Backend Order Pipeline (6 families)
```json
[
  {"t": "node", "id": "mob", "preset": "mobile",     "x": 0,   "y": 90,  "text": "Mobile"},
  {"t": "node", "id": "lb",  "preset": "nginx",      "x": 140, "y": 100, "text": "Nginx LB"},
  {"t": "node", "id": "api", "preset": "nestjs",     "x": 290, "y": 104, "text": "Order API", "replicas": 3, "color": "l4"},
  {"t": "node", "id": "pg",  "preset": "postgres",   "x": 520, "y": 0,   "text": "Orders DB"},
  {"t": "node", "id": "rd",  "preset": "redis",      "x": 520, "y": 140, "text": "Cart Cache"},
  {"t": "node", "id": "kf",  "preset": "kafka",      "x": 520, "y": 260, "text": "order.events", "segments": 3}
]
```

### Switching Icon Style
Set `"iconStyle"` at the top level of the spec (or on any individual element):
- `"brand"` (default): offline brand SVG logos on dark-mode-safe `lit-light` circular pills (`assets/tech-logos.json`), with automatic fallback to `assets/icons.json`.
- `"vector"`: pure monochrome hand-drawn Excalidraw strokes recolored by theme tokens (`assets/icons.json`).
- `"none"`: hide icon badges while keeping all 20 distinct hand-drawn component silhouettes.
