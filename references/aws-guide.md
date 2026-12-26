# AWS Architecture Diagramming Guide

Quick reference for drawing architecturally accurate AWS figures in `drawing-excalidraw-figures` (distilled from AWS Architecture Center rules and `prompt2aws` semantic validation).

## 1. Canonical AWS Container Hierarchy

Nest `cloudzone` / `frame` containers strictly from outer scope to inner scope:

| Zone (`zone: "..."`) | Valid Parent Zones | What Lives Directly Inside |
|---|---|---|
| `aws-cloud` | `root` | Global edge/governance services (`aws-cloudfront`, `aws-route53`, `aws-waf`, `aws-iam`, `aws-organizations`, `aws-identity-center`, `aws-global-accelerator`) + `aws-account` / `aws-region` |
| `aws-account` | `root`, `aws-cloud` | Account-scoped IAM/governance + `aws-region` |
| `aws-region` | `root`, `aws-cloud`, `aws-account` | Regional managed services (`aws-apigateway`, `aws-s3`, `aws-dynamodb`, `aws-sqs`, `aws-sns`, `aws-eventbridge`, `aws-stepfunctions`, `aws-bedrock`, `aws-kinesis`, `aws-cloudwatch*`, `aws-kms`, `aws-secretsmanager`, non-VPC `aws-lambda`) + `aws-vpc` |
| `aws-vpc` | `root`, `aws-cloud`, `aws-account`, `aws-region` | `aws-internet-gateway`, `aws-vpc-endpoint`, Multi-AZ load balancers, `aws-az` / `aws-subnet-*` |
| `aws-az` | `aws-region`, `aws-vpc` | Availability-Zone slices containing `aws-subnet-public`, `aws-subnet-private`, `aws-subnet-isolated` |
| `aws-subnet-public` | `aws-vpc`, `aws-az` | Public ingress/egress (`aws-alb`, `aws-nlb`, `aws-nat-gateway`, bastion `aws-ec2`) — **never** databases or regional serverless services |
| `aws-subnet-private` | `aws-vpc`, `aws-az` | App compute (`aws-ecs`, `aws-eks`, `aws-fargate`, `aws-ec2`, VPC-attached `aws-lambda`), `aws-vpc-endpoint` |
| `aws-subnet-isolated` | `aws-vpc`, `aws-az` | Stateful data stores with zero internet/NAT route (`aws-rds`, `aws-aurora`, `aws-elasticache`, `aws-memorydb`, `aws-documentdb`, `aws-neptune`, `aws-redshift`) |
| `aws-sg` / `aws-asg` | `aws-vpc`, `aws-az`, `aws-subnet-*` | Fine-grained Security Group or Auto Scaling Group perimeter |

External actors (`actor`, `browser`, `mobile`, `users`), `onprem`, and third-party SaaS (`GitHub`, `Stripe`, `Slack`) always sit **outside** `aws-cloud`.

## 2. Four-Step AWS Generation Checklist

1. **Separate Entry Triggers from Downstream Sinks:** Place inbound callers (`Users`, `Mobile App`, `Webhook`) on the left outside `aws-cloud`, and downstream external sinks (`GitHub`, `PagerDuty`, `On-Prem`) on the right — never merge inbound callers and outbound sinks inside one shared external frame (`AWS_MIXED_EXTERNAL_CONTAINER`).
2. **Respect Regional vs Subnet Scope:** Never put `S3`, `DynamoDB`, `SQS`, `SNS`, `EventBridge`, `Step Functions`, `API Gateway`, or `Bedrock` inside a subnet (`AWS_INVALID_SCOPE`). When private-subnet compute talks to `S3` or `DynamoDB`, route through an `aws-vpc-endpoint` (`AWS_MISSING_NAT_OR_ENDPOINT`, `AWS_WA_NO_VPC_ENDPOINT_S3_DDB`).
3. **Parallel Observability & IAM Hygiene:**
   - Wire `Compute -> aws-cloudwatch-logs` and `Compute -> aws-cloudwatch-alarm` in parallel for native metrics; only draw `CW Logs -> CW Alarm` when labeling a `metric filter` / `subscription filter` (`AWS_CW_LOGS_ALARM_NO_FILTER`).
   - Attach `aws-iam` roles to compute principals (never `IAM -> S3/DynamoDB`), and match singular/plural role labels (`IAM Role` vs `IAM Roles`) to the number of attached workloads.
4. **Evidence Reads & Resilience:** Orchestrator/agent nodes that emit commits/alerts should also show their read/query edges (or a `both: true` arrow). Async Lambda triggers should show a DLQ (`aws-sqs` / `edgeKind: "error"`).

## 3. CLI Validation & Infrastructure Importers

```bash
# Run hierarchy, scope, hygiene + Well-Architected static review
python3 scripts/ve.py arch.json --dry-run --aws-check
python3 scripts/ve.py arch.json --dry-run --strict --aws-check

# Import Terraform (.tf HCL or terraform show -json), CloudFormation/SAM/CDK, Draw.io aws4, or Mermaid
python3 scripts/ve.py main.tf --from terraform --emit-spec arch.json
python3 scripts/ve.py template.yaml --from cloudformation --emit-spec arch.json
python3 scripts/ve.py diagram.drawio --from drawio --emit-spec arch.json
```

Set `"awsLint": false` at the top level of a spec only when intentionally sketching a simplified non-canonical AWS boundary.
