---
type: llm
focus: { source: file, path: hinh-ve/order-pipeline-light.png }
weight: 1
---

Inspect the rendered image for concrete facts and path distinction.
PASS if the figure carries concrete values from the brief (at least three of: `POST /orders`, `202 Accepted`, `85%` / `15%`, `TTL 60s`, `6 partition`, `1.200 req/s`, `lag > 1.000`, `1 ms` / `18 ms`) AND visually distinguishes synchronous paths (solid arrows) from asynchronous paths (dashed arrows).
FAIL if values are generic placeholders or sync and async flows look identical.
