"""Comprehensive unit & integration tests for AWS architecture diagramming upgrades (Phase P19).

Covers:
  1. 94 AWS service presets (`ve_cloud.CLOUD_SERVICES` <-> `ve_aws_rules.AWS_SERVICE_RULES`),
     `aws-subnet-isolated` zone, aliases, offline logos, and JSON Schema parity.
  2. Three-layer AWS semantic validator (`ve_aws_rules.lint_aws_spec`, `ve_lint.soat`, `--aws-check`, `awsLint: false`):
     - Layer A: Container hierarchy & service scope placement
     - Layer B: Diagram hygiene (public DB, NAT/VPCE egress, CW Logs->Alarm filter, IAM wiring, mixed external, orchestrator reads)
     - Layer C: Opt-in Well-Architected static advisories
  3. Infrastructure & diagram importers:
     - `import_cloudformation` (YAML short tags `!Ref`/`!GetAtt`/`!Sub`, JSON, SAM, CDK `aws:cdk:path`, multi-AZ, metric filter)
     - `import_terraform` (`provider "aws"` region, multi-AZ `aws-az`, `aws-subnet-public`/`private`/`isolated`, IAM/Logs promotion)
     - `import_drawio` (`mxgraph.aws4.*`, flat `mxgraph.aws4.group_*`, `prompt2aws` `p2a_kind`/`p2a_entry_id`)
     - `import_mermaid` (expanded AWS service phrase recognition)
  4. Compound layout compact shelf packing (~1.2:1) & boundary flow bias (`ve_autolayout.py`).
  5. Flagship AWS templates (`45`, `58`, `59`, `60`) zero-warning compliance under `--dry-run --strict --aws-check`.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

import ve
import ve_autolayout as VAL
import ve_aws_rules as VAR
import ve_cloud as VCLD
import ve_components as VC
import ve_importers as VI
import ve_importers_diagrams as VID
import ve_importers_infra as VII
import ve_layout as VLAY
import ve_lint as VL
import ve_schema as VS

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _codes_for(spec: dict, *, include_wa: bool = False) -> set[str]:
    return {f.code for f in VAR.lint_aws_spec(spec, include_wa=include_wa)}


# ═══════════════════ 1. CATALOG, RULES & SCHEMA PARITY ═══════════════════
class TestAwsCatalogAndRulesParity:
    def test_every_aws_cloud_service_has_curated_scope_rule_and_logo(self):
        aws_cloud_keys = {k for k, v in VCLD.CLOUD_SERVICES.items() if v[0] == 'aws'}
        assert len(aws_cloud_keys) == 94
        assert aws_cloud_keys == set(VAR.AWS_SERVICE_RULES.keys())

        logos = VC._nap_logos()
        for key in sorted(aws_cloud_keys):
            rule = VAR.AWS_SERVICE_RULES[key]
            assert rule['scope'] in ('global', 'regional', 'vpc', 'subnet')
            assert len(rule['allowed_parents']) >= 1
            assert key in VC.PRESETS
            icon_key = VCLD.CLOUD_SERVICES[key][4]
            assert icon_key in logos['icons'] or logos['aliases'].get(icon_key) in logos['icons']

    def test_isolated_subnet_zone_and_diagnostic_codes_registered(self):
        assert 'aws-subnet-isolated' in VLAY.ZONE_STYLES
        assert 'aws-subnet-isolated' in VLAY.CLOUD_ZONE_META
        assert set(VAR.AWS_DIAGNOSTIC_CODES).issubset(set(VL.DIAGNOSTIC_CODES))
        schema = json.loads((ROOT / 'assets' / 'spec.schema.json').read_text(encoding='utf-8'))
        assert 'aws-subnet-isolated' in schema['$defs']['zone']['enum']
        assert 'aws-bedrock-guardrail' in schema['$defs']['preset']['enum']
        assert 'awsLint' in schema['properties']


# ═══════════════════ 2. LAYER A, B & C AWS VALIDATOR ═══════════════════
class TestAwsSemanticValidator:
    def test_layer_a_container_hierarchy_and_scope_violations(self):
        # 1. Invalid container hierarchy: aws-vpc nested inside aws-subnet-private
        bad_hier = {
            'elements': [
                {'t': 'node', 'id': 'ec2', 'preset': 'aws-ec2', 'x': 40, 'y': 40},
                {'t': 'cloudzone', 'id': 'v1', 'zone': 'aws-vpc', 'title': 'VPC', 'contains': ['ec2']},
                {'t': 'cloudzone', 'id': 's1', 'zone': 'aws-subnet-private', 'title': 'Sub', 'contains': ['v1']},
            ],
        }
        assert 'AWS_INVALID_CONTAINER_HIERARCHY' in _codes_for(bad_hier)

        # 2. Invalid service scope: S3 and CloudFront placed inside a subnet
        bad_scope = {
            'elements': [
                {'t': 'node', 'id': 's3', 'preset': 'aws-s3', 'x': 40, 'y': 40},
                {'t': 'node', 'id': 'cf', 'preset': 'aws-cloudfront', 'x': 180, 'y': 40},
                {'t': 'cloudzone', 'id': 'sub', 'zone': 'aws-subnet-private', 'title': 'Private', 'contains': ['s3', 'cf']},
                {'t': 'cloudzone', 'id': 'vpc', 'zone': 'aws-vpc', 'title': 'VPC', 'contains': ['sub']},
            ],
        }
        assert 'AWS_INVALID_SCOPE' in _codes_for(bad_scope)

        # 3. Global service inside aws-region & external actor inside aws-vpc & orphan node outside aws-cloud
        mixed_scope = {
            'elements': [
                {'t': 'actor', 'id': 'usr', 'x': 20, 'y': 40, 'text': 'Client'},
                {'t': 'node', 'id': 'r53', 'preset': 'aws-route53', 'x': 160, 'y': 40},
                {'t': 'node', 'id': 'ec2_out', 'preset': 'aws-ec2', 'x': 320, 'y': 40},
                {'t': 'node', 'id': 'orphan_sqs', 'preset': 'aws-sqs', 'x': 500, 'y': 40},
                {'t': 'cloudzone', 'id': 'vpc', 'zone': 'aws-vpc', 'title': 'VPC', 'contains': ['usr']},
                {'t': 'cloudzone', 'id': 'reg', 'zone': 'aws-region', 'title': 'us-east-1', 'contains': ['r53', 'ec2_out', 'vpc']},
                {'t': 'cloudzone', 'id': 'cld', 'zone': 'aws-cloud', 'title': 'AWS', 'contains': ['reg']},
                {'t': 'arrow', 'from': 'ec2_out', 'to': 'orphan_sqs'},
            ],
        }
        codes = _codes_for(mixed_scope)
        assert {'AWS_GLOBAL_INSIDE_REGION', 'AWS_EXTERNAL_INSIDE_BOUNDARY', 'AWS_MISSING_VPC_BOUNDARY', 'AWS_ORPHAN_NODE'}.issubset(codes)

    def test_regional_waf_attached_to_alb_in_region_is_allowed(self):
        spec = {
            'elements': [
                {'t': 'node', 'id': 'waf', 'preset': 'aws-waf', 'x': 40, 'y': 40},
                {'t': 'node', 'id': 'alb', 'preset': 'aws-alb', 'x': 200, 'y': 40},
                {'t': 'cloudzone', 'id': 'vpc', 'zone': 'aws-vpc', 'title': 'VPC', 'contains': ['alb']},
                {'t': 'cloudzone', 'id': 'reg', 'zone': 'aws-region', 'title': 'us-east-1', 'contains': ['waf', 'vpc']},
                {'t': 'cloudzone', 'id': 'cld', 'zone': 'aws-cloud', 'title': 'AWS', 'contains': ['reg']},
                {'t': 'arrow', 'from': 'waf', 'to': 'alb'},
            ],
        }
        assert 'AWS_GLOBAL_INSIDE_REGION' not in _codes_for(spec)

    def test_layer_b_hygiene_rules(self):
        # Public database & missing NAT/VPCE egress
        pub_db_and_egress = {
            'elements': [
                {'t': 'node', 'id': 'rds', 'preset': 'aws-rds', 'x': 40, 'y': 40},
                {'t': 'node', 'id': 'ecs', 'preset': 'aws-ecs', 'x': 220, 'y': 40},
                {'t': 'node', 'id': 's3', 'preset': 'aws-s3', 'x': 420, 'y': 40},
                {'t': 'cloudzone', 'id': 'pub', 'zone': 'aws-subnet-public', 'title': 'Pub', 'contains': ['rds']},
                {'t': 'cloudzone', 'id': 'priv', 'zone': 'aws-subnet-private', 'title': 'Priv', 'contains': ['ecs']},
                {'t': 'cloudzone', 'id': 'vpc', 'zone': 'aws-vpc', 'title': 'VPC', 'contains': ['pub', 'priv']},
                {'t': 'cloudzone', 'id': 'reg', 'zone': 'aws-region', 'title': 'us-east-1', 'contains': ['vpc', 's3']},
                {'t': 'arrow', 'from': 'ecs', 'to': 's3'},
            ],
        }
        codes = _codes_for(pub_db_and_egress)
        assert 'AWS_PUBLIC_DATABASE' in codes
        assert 'AWS_MISSING_NAT_OR_ENDPOINT' in codes

        # CW Logs -> CW Alarm without vs with metric filter
        cw_no_filter = {
            'elements': [
                {'t': 'node', 'id': 'lg', 'preset': 'aws-cloudwatch-logs', 'x': 40, 'y': 40},
                {'t': 'node', 'id': 'al', 'preset': 'aws-cloudwatch-alarm', 'x': 220, 'y': 40},
                {'t': 'arrow', 'from': 'lg', 'to': 'al', 'text': 'alert'},
            ],
        }
        assert 'AWS_CW_LOGS_ALARM_NO_FILTER' in _codes_for(cw_no_filter)
        cw_no_filter['elements'][2]['text'] = 'metric filter'
        assert 'AWS_CW_LOGS_ALARM_NO_FILTER' not in _codes_for(cw_no_filter)

        # IAM hygiene: direct to S3, plural single target, singular multi compute
        iam_spec = {
            'elements': [
                {'t': 'node', 'id': 'iam_pl', 'preset': 'aws-iam', 'x': 40, 'y': 40, 'text': 'Lambda IAM Roles'},
                {'t': 'node', 'id': 'iam_sg', 'preset': 'aws-iam', 'x': 40, 'y': 180, 'text': 'Execution IAM Role'},
                {'t': 'node', 'id': 'fn1', 'preset': 'aws-lambda', 'x': 240, 'y': 40},
                {'t': 'node', 'id': 'fn2', 'preset': 'aws-lambda', 'x': 240, 'y': 180},
                {'t': 'node', 'id': 's3', 'preset': 'aws-s3', 'x': 440, 'y': 40},
                {'t': 'arrow', 'from': 'iam_pl', 'to': 'fn1'},
                {'t': 'arrow', 'from': 'iam_pl', 'to': 's3'},
                {'t': 'arrow', 'from': 'iam_sg', 'to': 'fn1'},
                {'t': 'arrow', 'from': 'iam_sg', 'to': 'fn2'},
            ],
        }
        iam_codes = _codes_for(iam_spec)
        assert {'AWS_IAM_DIRECT_TO_TARGET', 'AWS_PLURAL_IAM_SINGLE_TARGET', 'AWS_SINGULAR_IAM_MULTI_COMPUTE'}.issubset(iam_codes)

        # Mixed external container & write-only orchestrator
        ext_and_orch = {
            'elements': [
                {'t': 'actor', 'id': 'caller', 'x': 20, 'y': 40, 'text': 'Caller'},
                {'t': 'node', 'id': 'gh', 'preset': 'github', 'x': 20, 'y': 160, 'text': 'GitHub Repo'},
                {'t': 'frame', 'id': 'ext_grp', 'title': 'External', 'contains': ['caller', 'gh']},
                {'t': 'node', 'id': 'orch', 'preset': 'aws-lambda', 'x': 260, 'y': 100, 'text': 'Incident Orchestrator'},
                {'t': 'node', 'id': 'cwl', 'preset': 'aws-cloudwatch-logs', 'x': 480, 'y': 100, 'text': 'Audit Logs'},
                {'t': 'arrow', 'from': 'caller', 'to': 'orch', 'text': 'invoke'},
                {'t': 'arrow', 'from': 'orch', 'to': 'gh', 'text': 'commit PR'},
                {'t': 'arrow', 'from': 'orch', 'to': 'cwl', 'text': 'emit audit'},
            ],
        }
        eo_codes = _codes_for(ext_and_orch)
        assert 'AWS_MIXED_EXTERNAL_CONTAINER' in eo_codes
        assert 'AWS_ORCHESTRATOR_MISSING_EVIDENCE_READ' in eo_codes

    def test_layer_c_well_architected_gated_by_aws_check_and_awslint_false(self):
        spec = {
            'title': 'Production HA Checkout',
            'elements': [
                {'t': 'actor', 'id': 'u', 'x': 0, 'y': 40, 'text': 'Shopper'},
                {'t': 'node', 'id': 'cf', 'preset': 'aws-cloudfront', 'x': 150, 'y': 40},
                {'t': 'node', 'id': 'apigw', 'preset': 'aws-apigateway', 'x': 310, 'y': 40},
                {'t': 'node', 'id': 'sns', 'preset': 'aws-sns', 'x': 470, 'y': 40},
                {'t': 'node', 'id': 'fn', 'preset': 'aws-lambda', 'x': 630, 'y': 40},
                {'t': 'node', 'id': 'rds', 'preset': 'aws-rds', 'x': 790, 'y': 40},
                {'t': 'node', 'id': 's3', 'preset': 'aws-s3', 'x': 950, 'y': 40},
                {'t': 'cloudzone', 'id': 'priv', 'zone': 'aws-subnet-private', 'title': 'Priv', 'contains': ['fn', 'rds']},
                {'t': 'cloudzone', 'id': 'az1', 'zone': 'aws-az', 'title': 'us-east-1a', 'contains': ['priv']},
                {'t': 'cloudzone', 'id': 'vpc', 'zone': 'aws-vpc', 'title': 'VPC', 'contains': ['az1']},
                {'t': 'cloudzone', 'id': 'reg', 'zone': 'aws-region', 'title': 'us-east-1', 'contains': ['apigw', 'sns', 's3', 'vpc']},
                {'t': 'cloudzone', 'id': 'cld', 'zone': 'aws-cloud', 'title': 'AWS', 'contains': ['cf', 'reg']},
                {'t': 'arrow', 'from': 'u', 'to': 'apigw'},
                {'t': 'arrow', 'from': 'u', 'to': 'rds'},
                {'t': 'arrow', 'from': 'cf', 'to': 's3'},
                {'t': 'arrow', 'from': 'sns', 'to': 'fn'},
                {'t': 'arrow', 'from': 'fn', 'to': 's3'},
            ],
        }
        default_codes = _codes_for(spec, include_wa=False)
        assert not any(c.startswith('AWS_WA_') for c in default_codes)

        wa_codes = _codes_for(spec, include_wa=True)
        assert {
            'AWS_WA_CLOUDFRONT_NO_WAF',
            'AWS_WA_CLOUDFRONT_NO_OAC',
            'AWS_WA_EDGE_NO_WAF',
            'AWS_WA_PUBLIC_INGRESS_TO_DB',
            'AWS_WA_SINGLE_AZ_HINT',
            'AWS_WA_LAMBDA_NO_DLQ',
            'AWS_WA_NO_OBSERVABILITY',
            'AWS_WA_NO_VPC_ENDPOINT_S3_DDB',
        }.issubset(wa_codes)

        # Opt-out via top-level `"awsLint": false`
        suppressed = dict(spec, awsLint=False)
        assert VAR.lint_aws_spec(suppressed, include_wa=True) == []
        errs, warns = VS.validate_spec(suppressed, ve, strict_keys=True)
        assert errs == [] and warns == []

    def test_non_aws_diagram_has_zero_aws_findings(self):
        non_aws = {
            'elements': [
                {'t': 'node', 'id': 'a', 'preset': 'fastapi', 'x': 40, 'y': 40},
                {'t': 'node', 'id': 'b', 'preset': 'postgres', 'x': 240, 'y': 40},
                {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'SQL'},
            ],
        }
        assert VAR.lint_aws_spec(non_aws, include_wa=False) == []


# ═══════════════════ 3. CLOUDFORMATION, TERRAFORM, DRAW.IO & MERMAID IMPORTERS ═══════════════════
class TestAwsImportersUpgrades:
    def test_cloudformation_yaml_with_short_tags_multiaz_and_metric_filter(self):
        cfn_yaml = """
AWSTemplateFormatVersion: '2010-09-09'
Description: Serverless & Multi-AZ Orders Stack
Resources:
  MainVpc:
    Type: AWS::EC2::VPC
    Properties:
      CidrBlock: 10.20.0.0/16
  PubSubA:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref MainVpc
      CidrBlock: 10.20.1.0/24
      AvailabilityZone: us-east-1a
      MapPublicIpOnLaunch: true
  PrivSubB:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref MainVpc
      CidrBlock: 10.20.2.0/24
      AvailabilityZone: us-east-1b
  AppAlb:
    Type: AWS::ElasticLoadBalancingV2::LoadBalancer
    Properties:
      Subnets:
        - !Ref PubSubA
  OrdersFnRole:
    Type: AWS::IAM::Role
    Properties:
      RoleName: orders-exec-role
  OrdersFn:
    Type: AWS::Lambda::Function
    Metadata:
      aws:cdk:path: ShopStack/OrdersHandler/Resource
    Properties:
      Runtime: python3.12
      Role: !GetAtt OrdersFnRole.Arn
      VpcConfig:
        SubnetIds:
          - !Ref PrivSubB
      Environment:
        Variables:
          TABLE_ARN: !Sub "${OrdersTable.Arn}"
  OrdersQueue:
    Type: AWS::SQS::Queue
  QueueMapping:
    Type: AWS::Lambda::EventSourceMapping
    Properties:
      EventSourceArn: !GetAtt OrdersQueue.Arn
      FunctionName: !Ref OrdersFn
  OrdersTable:
    Type: AWS::DynamoDB::Table
  AppLogs:
    Type: AWS::Logs::LogGroup
  ErrFilter:
    Type: AWS::Logs::MetricFilter
    Properties:
      LogGroupName: !Ref AppLogs
  ErrAlarm:
    Type: AWS::CloudWatch::Alarm
"""
        assert VI.detect_format(cfn_yaml, filename='template.yaml') == 'cloudformation'
        spec = VI.import_source('cfn', cfn_yaml)
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []

        cz_kinds = {e['zone'] for e in spec['elements'] if e.get('t') in ('cloudzone', 'frame') and e.get('zone')}
        assert {'aws-vpc', 'aws-az', 'aws-subnet-public', 'aws-subnet-private'}.issubset(cz_kinds)

        nodes = [e for e in spec['elements'] if e.get('t') == 'node']
        presets = {n['preset'] for n in nodes}
        assert {
            'aws-alb', 'aws-lambda', 'aws-iam', 'aws-sqs', 'aws-dynamodb',
            'aws-cloudwatch-logs', 'aws-cloudwatch-alarm',
        }.issubset(presets)
        assert any('Orders Handler' in n['text'] for n in nodes)

        edge_texts = {e.get('text', '') for e in spec['elements'] if e.get('t') == 'arrow'}
        assert 'trigger' in edge_texts
        assert 'metric filter' in edge_texts

    def test_cloudformation_json_and_invalid_inputs(self):
        cfn_json = json.dumps({
            'AWSTemplateFormatVersion': '2010-09-09',
            'Resources': {
                'DocsBucket': {'Type': 'AWS::S3::Bucket'},
                'Guard': {'Type': 'AWS::Bedrock::Guardrail'},
                'Agent': {'Type': 'AWS::Bedrock::Agent', 'Properties': {'Bucket': {'Ref': 'DocsBucket'}, 'G': {'Ref': 'Guard'}}},
            },
        })
        assert VI.detect_format(cfn_json, filename='stack.json') == 'cloudformation'
        spec = VII.import_cloudformation(cfn_json)
        errs, _ = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == []
        presets = {e['preset'] for e in spec['elements'] if e.get('t') == 'node'}
        assert {'aws-s3', 'aws-bedrock-guardrail', 'aws-bedrock'}.issubset(presets)

        for bad in ('', '   ', '{"Resources": {}}', 'AWSTemplateFormatVersion: "2010-09-09"\nParameters: {}\n'):
            with pytest.raises(ValueError):
                VII.import_cloudformation(bad)

    def test_terraform_provider_region_multiaz_and_log_metric_filter(self):
        hcl = """
        provider "aws" {
          region = "ap-southeast-1"
        }
        resource "aws_vpc" "core" {
          cidr_block = "10.0.0.0/16"
        }
        resource "aws_subnet" "pub_1a" {
          vpc_id                  = aws_vpc.core.id
          cidr_block              = "10.0.1.0/24"
          availability_zone       = "ap-southeast-1a"
          map_public_ip_on_launch = true
        }
        resource "aws_subnet" "isolated_1b" {
          vpc_id            = aws_vpc.core.id
          cidr_block        = "10.0.21.0/24"
          availability_zone = "ap-southeast-1b"
        }
        resource "aws_cloudfront_distribution" "cdn" {
          depends_on = [aws_vpc.core]
        }
        resource "aws_nat_gateway" "nat" {
          subnet_id = aws_subnet.pub_1a.id
        }
        resource "aws_db_instance" "pg" {
          engine    = "postgres"
          subnet_id = aws_subnet.isolated_1b.id
        }
        resource "aws_vpc_endpoint" "s3_ep" {
          vpc_id = aws_vpc.core.id
        }
        resource "aws_cloudwatch_log_group" "app_logs" {
          name = "/aws/app"
        }
        resource "aws_cloudwatch_log_metric_filter" "err_mf" {
          log_group_name = aws_cloudwatch_log_group.app_logs.name
        }
        resource "aws_cloudwatch_metric_alarm" "err_alarm" {
          alarm_name = "high-errors"
          depends_on = [aws_cloudwatch_log_metric_filter.err_mf]
        }
        """
        spec = VII.import_terraform(hcl)
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []

        zones = {e['zone']: e for e in spec['elements'] if e.get('t') in ('cloudzone', 'frame') and e.get('zone')}
        assert {'aws-region', 'aws-vpc', 'aws-az', 'aws-subnet-public', 'aws-subnet-isolated'}.issubset(zones)
        # Global CloudFront must stay outside aws-region and aws-vpc even with depends_on = [aws_vpc.core]
        cdn_id = next(e['id'] for e in spec['elements'] if e.get('preset') == 'cloudfront')
        assert cdn_id not in zones['aws-region']['contains']
        assert cdn_id not in zones['aws-vpc']['contains']
        assert any(e.get('text') == 'metric filter' for e in spec['elements'] if e.get('t') == 'arrow')

    def test_drawio_aws4_shapes_flat_groups_and_prompt2aws_markers(self):
        xml = """
        <mxfile><diagram name="AWS"><mxGraphModel><root>
          <mxCell id="0"/><mxCell id="1" parent="0"/>
          <mxCell id="g_vpc" value="Prod VPC" style="points=[[0,0]];outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize=12;fontStyle=0;shape=mxgraph.aws4.group;grIcon=mxgraph.aws4.group_vpc;" vertex="1" parent="1">
            <mxGeometry x="40" y="40" width="520" height="260" as="geometry"/>
          </mxCell>
          <mxCell id="g_sub" value="Private Subnet" style="shape=mxgraph.aws4.group;grIcon=mxgraph.aws4.group_security_group;p2a_kind=private_subnet;" vertex="1" parent="1">
            <mxGeometry x="70" y="80" width="460" height="190" as="geometry"/>
          </mxCell>
          <mxCell id="n_fn" value="Checkout Fn" style="outlineConnect=0;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.lambda;" vertex="1" parent="1">
            <mxGeometry x="110" y="130" width="78" height="78" as="geometry"/>
          </mxCell>
          <mxCell id="n_s3" value="Archive Bucket" style="p2a_entry_id=service:storage:amazon-simple-storage-service;" vertex="1" parent="1">
            <mxGeometry x="640" y="130" width="78" height="78" as="geometry"/>
          </mxCell>
          <mxCell id="e1" value="PutObject" style="edgeStyle=orthogonalEdgeStyle;" edge="1" parent="1" source="n_fn" target="n_s3">
            <mxGeometry relative="1" as="geometry"/>
          </mxCell>
        </root></mxGraphModel></diagram></mxfile>
        """
        spec = VID.import_drawio(xml)
        assert spec.get('colorMode') == 'cloud'
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        czones = {e['zone'] for e in spec['elements'] if e.get('t') == 'cloudzone'}
        assert {'aws-vpc', 'aws-subnet-private'}.issubset(czones)
        presets = {e['preset'] for e in spec['elements'] if e.get('t') == 'node'}
        assert {'aws-lambda', 'aws-s3'}.issubset(presets)

    def test_mermaid_recognizes_expanded_aws_service_phrases(self):
        mmd = """
        flowchart LR
          A[AWS API Gateway] --> B[Amazon EventBridge]
          B --> C[Step Functions]
          C --> D[Bedrock Guardrail]
          D --> E[CloudWatch Logs]
          C --> F[VPC Endpoint]
          B --> G[Kinesis Firehose]
        """
        spec = VI.import_mermaid(mmd)
        presets = {e['preset'] for e in spec['elements'] if e.get('t') == 'node'}
        assert {
            'aws-apigateway', 'aws-eventbridge', 'aws-stepfunctions',
            'aws-bedrock-guardrail', 'aws-cloudwatch-logs', 'aws-vpc-endpoint',
            'aws-firehose',
        }.issubset(presets)


# ═══════════════════ 4. COMPOUND SHELF PACKING & BOUNDARY FLOW ═══════════════════
class TestAwsCompoundLayoutImprovements:
    def test_edgeless_aws_zone_packs_into_compact_shelf_instead_of_tall_ribbon(self):
        spec = {
            'layout': 'dag-lr',
            'elements': [
                {'t': 'cloudzone', 'id': 'ops', 'zone': 'aws-region', 'title': 'Shared Ops Services',
                 'contains': ['s1', 's2', 's3', 's4', 's5', 's6']},
                {'t': 'node', 'id': 's1', 'preset': 'aws-iam', 'text': 'IAM'},
                {'t': 'node', 'id': 's2', 'preset': 'aws-kms', 'text': 'KMS'},
                {'t': 'node', 'id': 's3', 'preset': 'aws-secretsmanager', 'text': 'Secrets'},
                {'t': 'node', 'id': 's4', 'preset': 'aws-cloudwatch-logs', 'text': 'CW Logs'},
                {'t': 'node', 'id': 's5', 'preset': 'aws-cloudwatch-alarm', 'text': 'CW Alarm'},
                {'t': 'node', 'id': 's6', 'preset': 'aws-cloudtrail', 'text': 'CloudTrail'},
            ],
        }
        built = ve.build_spec(spec, validate=True)
        hinh = built['hinh']
        ops_box = hinh['ops']
        # 6 tiles packed into 2-3 columns (~1.2:1) rather than a 1x6 vertical pole (>3:1)
        xs = {round(hinh[f's{i}']['x']) for i in range(1, 7)}
        ys = {round(hinh[f's{i}']['y']) for i in range(1, 7)}
        assert len(xs) >= 2 and len(ys) >= 2
        assert 0.55 <= (ops_box['w'] / max(1.0, ops_box['h'])) <= 2.2

    def test_boundary_flow_orders_entry_receiver_before_exit_sender(self):
        spec = {
            'layout': 'dag-tb',
            'elements': [
                {'t': 'actor', 'id': 'ext_caller', 'text': 'Caller'},
                {'t': 'cloudzone', 'id': 'vpc', 'zone': 'aws-vpc', 'title': 'VPC', 'contains': ['egress_node', 'ingress_node']},
                {'t': 'node', 'id': 'egress_node', 'preset': 'aws-nat-gateway', 'text': 'Egress NAT'},
                {'t': 'node', 'id': 'ingress_node', 'preset': 'aws-alb', 'text': 'Ingress ALB'},
                {'t': 'node', 'id': 'ext_sink', 'preset': 'aws-s3', 'text': 'External Bucket'},
                {'t': 'arrow', 'from': 'ext_caller', 'to': 'ingress_node'},
                {'t': 'arrow', 'from': 'egress_node', 'to': 'ext_sink'},
            ],
        }
        built = ve.build_spec(spec, validate=True)
        hinh = built['hinh']
        # Even though `egress_node` was listed first in `elements`, `ingress_node` (receiving external traffic)
        # is ordered first in the container shelf/rank.
        assert hinh['ingress_node']['x'] < hinh['egress_node']['x']


# ═══════════════════ 5. FLAGSHIP AWS TEMPLATES & CLI `--aws-check` ═══════════════════
class TestAwsTemplatesAndCliFlag:
    @pytest.mark.parametrize('tpl_name', [
        '45-aws-serverless-ecommerce.json',
        '58-aws-ha-three-tier-multiaz.json',
        '59-aws-multi-region-dr.json',
        '60-aws-bedrock-rag-genai.json',
    ])
    def test_flagship_aws_templates_pass_strict_aws_check(self, tpl_name: str):
        tpl_path = ROOT / 'examples' / tpl_name
        r = subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / 've.py'), str(tpl_path), '--dry-run', '--strict', '--aws-check'],
            capture_output=True, text=True, check=False,
        )
        assert r.returncode == 0, f'{tpl_name} failed --dry-run --strict --aws-check:\n{r.stdout}\n{r.stderr}'

    def test_cli_aws_check_strict_fails_on_well_architected_nudge(self, tmp_path: pathlib.Path):
        bad_spec = tmp_path / 'bad_aws.json'
        bad_spec.write_text(json.dumps({
            'elements': [
                {'t': 'node', 'id': 'cf', 'preset': 'aws-cloudfront', 'x': 40, 'y': 40},
                {'t': 'node', 'id': 's3', 'preset': 'aws-s3', 'x': 240, 'y': 40},
                {'t': 'arrow', 'from': 'cf', 'to': 's3', 'text': 'origin'},
            ],
        }), encoding='utf-8')
        r_default = subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / 've.py'), str(bad_spec), '--dry-run', '--strict'],
            capture_output=True, text=True, check=False,
        )
        assert r_default.returncode == 0

        r_wa = subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / 've.py'), str(bad_spec), '--dry-run', '--strict', '--aws-check'],
            capture_output=True, text=True, check=False,
        )
        assert r_wa.returncode == 1
        assert 'Origin Access Control (OAC)' in (r_wa.stdout + r_wa.stderr)


# ═══════════════════ 6. POST-AWS BUGFIX & OPTIMIZATION REGRESSIONS ═══════════════════
class TestAwsBugfixAndOptimizeRegressions:
    def test_reversed_unidirectional_arrow_is_not_treated_as_bidirectional(self):
        rev_cw = {
            'elements': [
                {'t': 'node', 'id': 'lg', 'preset': 'aws-cloudwatch-logs', 'text': 'CW Logs'},
                {'t': 'node', 'id': 'al', 'preset': 'aws-cloudwatch-alarm', 'text': 'CW Alarm'},
                {'t': 'arrow', 'from': 'al', 'to': 'lg', 'head': 'none', 'tail': 'arrow', 'text': 'triggers'},
            ],
        }
        hits = [f for f in VAR.lint_aws_spec(rev_cw) if f.code == 'AWS_CW_LOGS_ALARM_NO_FILTER']
        assert len(hits) == 1
        # Effective direction flows `lg -> al`, NOT `al -> lg`
        assert hits[0].element_id == 'lg' and hits[0].target_id == 'al'

        rev_orch = {
            'elements': [
                {'t': 'node', 'id': 'agent', 'preset': 'aws-lambda', 'text': 'Incident Agent'},
                {'t': 'node', 'id': 'ddb', 'preset': 'aws-dynamodb', 'text': 'State'},
                {'t': 'arrow', 'from': 'ddb', 'to': 'agent', 'head': 'none', 'tail': 'arrow', 'text': 'write incident'},
            ],
        }
        assert any(f.code == 'AWS_ORCHESTRATOR_MISSING_EVIDENCE_READ' for f in VAR.lint_aws_spec(rev_orch))

    def test_cfn_flow_sequence_tags_no_bare_string_edges_and_exact_metric_filter(self):
        cfn_yaml = """
AWSTemplateFormatVersion: '2010-09-09'
Resources:
  Prod:
    Type: AWS::S3::Bucket
  MainVpc:
    Type: AWS::EC2::VPC
    Properties:
      CidrBlock: 10.0.0.0/16
  PubA:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref MainVpc
      CidrBlock: 10.0.1.0/24
      MapPublicIpOnLaunch: true
  PrivB:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref MainVpc
      CidrBlock: 10.0.2.0/24
  ExecRole:
    Type: AWS::IAM::Role
    Properties:
      Policies:
        - PolicyName: ReadProd
          PolicyDocument:
            Statement:
              - Resource: !GetAtt [Prod, Arn]
  AppFn:
    Type: AWS::Lambda::Function
    Properties:
      Runtime: python3.12
      Role: !GetAtt [ExecRole, Arn]
      Environment:
        Variables:
          STAGE: Prod
      VpcConfig:
        SubnetIds: [!Ref PubA, !Ref PrivB]
  Lg:
    Type: AWS::Logs::LogGroup
  Mf:
    Type: AWS::Logs::MetricFilter
    Properties:
      LogGroupName: !Ref Lg
      MetricTransformations:
        - MetricName: MyErrors
          MetricNamespace: App
  AlarmMatch:
    Type: AWS::CloudWatch::Alarm
    Properties:
      MetricName: MyErrors
      Namespace: App
  AlarmUnrelated:
    Type: AWS::CloudWatch::Alarm
    Properties:
      MetricName: CPUUtilization
      Namespace: AWS/RDS
"""
        spec = VII.import_cloudformation(cfn_yaml)
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []

        zones = {e['zone'] for e in spec['elements'] if e.get('t') in ('cloudzone', 'frame') and e.get('zone')}
        assert 'aws-vpc' in zones
        arrows = {(e['from'], e['to'], e.get('text', '')) for e in spec['elements'] if e.get('t') == 'arrow'}
        # Bare string `STAGE: Prod` must NOT generate a fake edge to bucket `Prod`
        assert not any(u == 'AppFn' and v == 'Prod' for u, v, _ in arrows)
        # MetricFilter must match only `AlarmMatch`, never `AlarmUnrelated`
        assert ('Lg', 'AlarmMatch', 'metric filter') in arrows
        assert not any(v == 'AlarmUnrelated' for _, v, _ in arrows)
        # Direct `ExecRole -> Prod` edge must be suppressed (no self-triggered AWS_IAM_DIRECT_TO_TARGET)
        assert not any(u == 'ExecRole' and v == 'Prod' for u, v, _ in arrows)
        assert not any(f.code == 'AWS_IAM_DIRECT_TO_TARGET' for f in VAR.lint_aws_spec(spec))

    def test_terraform_metric_filter_matching_asg_and_iam_edge_suppression(self):
        hcl = """
provider "aws" { region = "us-east-1" }
resource "aws_autoscaling_group" "web_asg" { name = "web" }
resource "aws_iam_role" "fn_role" { name = "fn-role" }
resource "aws_s3_bucket" "data" { bucket = "my-data" }
resource "aws_lambda_function" "fn" {
  role = aws_iam_role.fn_role.arn
  environment { variables = { B = aws_s3_bucket.data.bucket } }
}
resource "aws_iam_role_policy" "pol" {
  role   = aws_iam_role.fn_role.id
  policy = aws_s3_bucket.data.arn
}
resource "aws_cloudwatch_log_group" "app_lg" { name = "/aws/app" }
resource "aws_cloudwatch_log_metric_filter" "mf" {
  log_group_name = aws_cloudwatch_log_group.app_lg.name
  metric_transformation {
    name      = "AppErrors"
    namespace = "Custom/App"
  }
}
resource "aws_cloudwatch_metric_alarm" "match_alarm" {
  metric_name = "AppErrors"
  namespace   = "Custom/App"
}
resource "aws_cloudwatch_metric_alarm" "other_alarm" {
  metric_name = "CPUUtilization"
  namespace   = "AWS/EC2"
}
"""
        spec = VII.import_terraform(hcl)
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []

        by_id = {e['id']: e for e in spec['elements'] if e.get('t') == 'node'}
        assert by_id['aws_autoscaling_group.web_asg']['preset'] == 'aws-auto-scaling-group'

        arrows = {(e['from'], e['to'], e.get('text', '')) for e in spec['elements'] if e.get('t') == 'arrow'}
        assert ('aws_cloudwatch_log_group.app_lg', 'aws_cloudwatch_metric_alarm.match_alarm', 'metric filter') in arrows
        assert not any(v == 'aws_cloudwatch_metric_alarm.other_alarm' for _, v, _ in arrows)
        assert not any(f.code == 'AWS_IAM_DIRECT_TO_TARGET' for f in VAR.lint_aws_spec(spec))

    def test_drawio_child_before_parent_order_and_empty_group_pill(self):
        xml = """
        <mxfile><diagram name="AWS"><mxGraphModel><root>
          <mxCell id="0"/><mxCell id="1" parent="0"/>
          <mxCell id="sub1" value="" style="shape=mxgraph.aws4.group;p2a_kind=private_subnet;" vertex="1" parent="vpc1">
            <mxGeometry x="20" y="40" width="220" height="140" as="geometry"/>
          </mxCell>
          <mxCell id="n1" value="Worker" style="shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.lambda;" vertex="1" parent="sub1">
            <mxGeometry x="60" y="40" width="78" height="78" as="geometry"/>
          </mxCell>
          <mxCell id="vpc1" value="Core VPC" style="shape=mxgraph.aws4.group;grIcon=mxgraph.aws4.group_vpc;" vertex="1" parent="1">
            <mxGeometry x="40" y="40" width="320" height="220" as="geometry"/>
          </mxCell>
        </root></mxGraphModel></diagram></mxfile>
        """
        spec = VID.import_drawio(xml)
        czones = [e for e in spec['elements'] if e.get('t') == 'cloudzone']
        # Outer VPC must be emitted before inner Subnet regardless of XML ordering
        assert [z['zone'] for z in czones] == ['aws-vpc', 'aws-subnet-private']
        # Empty AWS group label must use friendly pill instead of raw zone key
        assert czones[1]['title'] == 'Private Subnet'

    def test_ve_cloud_standalone_import_has_no_circular_error(self):
        r = subprocess.run(
            [sys.executable, '-c', 'import sys; sys.path.insert(0, "scripts"); import ve_cloud; print(len(ve_cloud.CLOUD_SERVICES))'],
            cwd=str(ROOT), capture_output=True, text=True, check=False,
        )
        assert r.returncode == 0, r.stderr
        assert int(r.stdout.strip()) == 170

    def test_mcp_and_daemon_expose_aws_check_and_updated_counts(self):
        import mcp_server as MCP
        import ve_daemon as VD

        srv = MCP.MCPServer()
        tools = {t['name']: t for t in srv.handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})['result']['tools']}
        assert '452' in tools['search_presets']['description']
        assert 'CloudFormation' in tools['import_source']['description']
        assert 'aws_check' in tools['validate_spec']['inputSchema']['properties']
        assert 'aws_check' in tools['render_diagram']['inputSchema']['properties']

        cf_s3 = {
            'elements': [
                {'t': 'node', 'id': 'cf', 'preset': 'aws-cloudfront', 'x': 40, 'y': 40},
                {'t': 'node', 'id': 's3', 'preset': 'aws-s3', 'x': 240, 'y': 40},
                {'t': 'arrow', 'from': 'cf', 'to': 's3', 'text': 'origin'},
            ],
        }
        r_off = srv.handle_message({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'validate_spec', 'arguments': {'spec': cf_s3}}})
        d_off = json.loads(r_off['result']['content'][0]['text'])
        assert not any('OAC' in w for w in d_off['warnings'])

        r_on = srv.handle_message({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'validate_spec', 'arguments': {'spec': cf_s3, 'aws_check': True}}})
        d_on = json.loads(r_on['result']['content'][0]['text'])
        assert any('OAC' in w for w in d_on['warnings'])

        parsed = VD._validate_render_request({'cmd': 'render', 'spec': cf_s3, 'aws_check': True, 'dry_run': True})
        assert parsed['aws_check'] is True
