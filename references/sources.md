# Sources, Licenses & Bundled Assets

Design rules were distilled from ~600 real Excalidraw scenes, 20 icon libraries, and the owner's system/business diagram pack. Corpus measurements and source-conflict rationales are archived in `docs/design-notes.md`.

## Research Sources

| Source | Scope | License | Usage |
|---|---|---|---|
| Hello Interview "System Design in a Hurry" | 438 figures, 56 pages | Paid | Drawing style & figure taxonomy only |
| `karanpratapsingh/system-design` | 43 scenes | CC BY-NC-ND 4.0 | Style study only; nothing copied |
| `Prakash-sa/system-design-ultimatum` | 65 scenes | MIT / CC BY 4.0 | Style study + 43 reference scenes in `references/samples/prakash-sa/` |
| `Everoot/System-Design`, `enkr1/...`, `sanket7474/...` | 50 scenes | Unspecified | Style study only |
| `DeKinci/sysdeslib` | 84 shapes | Unspecified | "One silhouette per family, internal mark per subtype" principle |
| `Dinesh-Sunny/excalidraw-system-design-kit` | 4,458 items | MIT | Optional via `--lib` (not bundled, 9.8 MB) |
| `excalidraw/excalidraw-libraries` | 20 libraries | MIT | 188 vector icons bundled (`assets/icons.json`) |
| `coleam00/excalidraw-diagram-skill`, `awesome-copilot` | 2 skills | Unspecified / MIT | Review tests & diagram-selection concepts |
| `nv-minh/dev-ba-kit`, owner's 19 PlantUML samples | 19 samples + guides | MIT / Owner | Templates 21–25, fact-list/coverage workflow, size limits |
| EIP (Hohpe & Woolf), C4 Model, AWS/GCP/CNCF conventions | Public standards | Public | Informed the 22-domain / 20-shape-family silhouette taxonomy |

## Bundled Vector Icons (`assets/icons.json` — 188 icons)

Extracted from `excalidraw/excalidraw-libraries` under MIT (`assets/ICONS-LICENSE.txt`). Rebuild via `python3 scripts/build_icons.py <path-to-libraries>` (strips text, hitboxes, and hardcoded colors so icons recolor cleanly by theme token).

| Prefix | Source library | Count |
|---|---|---:|
| *(none)* | `it-icons` (48), `stick-people` (7) | 55 |
| `net-` | `network-topology-icons` | 10 |
| `flow-` | `flow-chart-symbols` | 15 |
| `arch-` | `architecture-diagram-components` | 11 |
| `aws-` | `aws-architecture-icons` | 39 |
| `azure-` | `azure-cloud-services` (12) + `microsoft-azure-cloud-icons` (7) | 19 |
| `gcp-` | `google-icons` | 29 |
| `db-` / `tech-` | `microsoft-fabric`, `data-platform`, `technology-logos` | 10 |

## Bundled Brand SVG Logos (`assets/tech-logos.json` — 330 logos, 143 aliases for logos)

Curated across all **22 technical domains** (~364 KB offline JSON, zero runtime npm dependencies). Rebuild via `python3 scripts/build_logos.py <path-to-node_modules>`.

| Source | License | Usage |
|---|---|---|
| `@iconify-json/logos` | CC0-1.0 | Primary colored brand SVGs (PostgreSQL, Redis, RabbitMQ, Nginx, Docker, Kubernetes, AWS/GCP/Azure, Prometheus, Grafana, etc.) |
| `simple-icons` | CC0-1.0 | Additional brand SVGs (ClickHouse, OpenAI, Anthropic, LangChain, Pinecone, Qdrant, MinIO, Envoy, Kong, Traefik, etc.) |

All product logos and cloud icons remain trademarks of their respective owners and are used solely for nominative identification in architecture diagrams — always keep the product name on the label. Full license text: `assets/ICONS-LICENSE.txt`.

## Reference Samples (`references/samples/`)

Inspect selectively (not loaded wholesale into context; 5–200 KB per scene; index in `references/samples/README.md`):
- `owner/` — 19 PlantUML sources + Vietnamese `excalidraw-master-guide.md`.
- `prakash-sa/` — 43 scenes from `Prakash-sa/system-design-ultimatum` (CC BY 4.0; credit "Prakash Saini, system-design-ultimatum" when reusing).
