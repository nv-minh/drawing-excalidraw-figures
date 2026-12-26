"""AWS Architectural Scope, Container Hierarchy, Hygiene & Well-Architected Rules SSOT.

Pure Python 3.11+ stdlib only (zero circular imports with `ve_cloud`, `ve_components`,
`ve_lint`, or `ve_core`). Serves as the Single Source of Truth for:
  1. AWS container nesting rules (`AWS_CONTAINER_ALLOWED_PARENTS`)
  2. Per-service AWS placement scope, tags, Terraform/CloudFormation/Draw.io mappings (`AWS_SERVICE_RULES`)
  3. Three-layer static AWS diagram validator (`lint_aws_spec`):
     - Layer A: Container hierarchy & service scope placement
     - Layer B: Diagram hygiene (public DB, missing NAT/Endpoint, IAM role wiring, CW Logs->Alarm filter,
                mixed external triggers/sinks, orchestrator evidence reads)
     - Layer C: Opt-in Well-Architected design-time advisories (`--aws-check`)
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

# ───────────────────────── Diagnostic Codes ─────────────────────────
AWS_DIAGNOSTIC_CODES: tuple[str, ...] = (
    # Layer A: Hierarchy & Scope
    'AWS_INVALID_CONTAINER_HIERARCHY',
    'AWS_INVALID_SCOPE',
    'AWS_CONTEXTUAL_VPC_PLACEMENT',
    'AWS_GLOBAL_INSIDE_REGION',
    'AWS_MISSING_VPC_BOUNDARY',
    'AWS_EXTERNAL_INSIDE_BOUNDARY',
    'AWS_ORPHAN_NODE',
    # Layer B: Diagram Hygiene
    'AWS_PUBLIC_DATABASE',
    'AWS_MISSING_NAT_OR_ENDPOINT',
    'AWS_CW_LOGS_ALARM_NO_FILTER',
    'AWS_IAM_DIRECT_TO_TARGET',
    'AWS_PLURAL_IAM_SINGLE_TARGET',
    'AWS_SINGULAR_IAM_MULTI_COMPUTE',
    'AWS_MIXED_EXTERNAL_CONTAINER',
    'AWS_ORCHESTRATOR_MISSING_EVIDENCE_READ',
    # Layer C: Well-Architected Advisory (--aws-check)
    'AWS_WA_CLOUDFRONT_NO_WAF',
    'AWS_WA_CLOUDFRONT_NO_OAC',
    'AWS_WA_EDGE_NO_WAF',
    'AWS_WA_PUBLIC_INGRESS_TO_DB',
    'AWS_WA_SINGLE_AZ_HINT',
    'AWS_WA_LAMBDA_NO_DLQ',
    'AWS_WA_NO_OBSERVABILITY',
    'AWS_WA_NO_VPC_ENDPOINT_S3_DDB',
)


@dataclass(frozen=True)
class AwsFinding:
    """Pure-data AWS lint finding convertible into `ve_lint.Diagnostic`."""
    code: str
    severity: str = 'warning'
    element_id: str | None = None
    target_id: str | None = None
    message: str = ''
    patch: dict[str, Any] | None = None


# ───────────────────────── Container Hierarchy ─────────────────────────
AWS_CONTAINER_ALLOWED_PARENTS: dict[str, tuple[str, ...]] = {
    'aws-cloud':           ('root',),
    'aws-account':         ('root', 'aws-cloud'),
    'aws-region':          ('root', 'aws-cloud', 'aws-account'),
    'aws-vpc':             ('root', 'aws-cloud', 'aws-account', 'aws-region'),
    'aws-az':              ('aws-region', 'aws-vpc'),
    'aws-subnet-public':   ('aws-vpc', 'aws-az'),
    'aws-subnet-private':  ('aws-vpc', 'aws-az'),
    'aws-subnet-isolated': ('aws-vpc', 'aws-az'),
    'aws-sg':              ('aws-vpc', 'aws-az', 'aws-subnet-public', 'aws-subnet-private', 'aws-subnet-isolated'),
    'aws-asg':             ('aws-vpc', 'aws-az', 'aws-subnet-public', 'aws-subnet-private', 'aws-subnet-isolated'),
    'onprem':              ('root',),
    'edge-pop':            ('root',),
    'external':            ('root',),
}

AWS_ZONE_PILLS: dict[str, str] = {
    'aws-cloud': 'AWS Cloud',
    'aws-account': 'AWS Account',
    'aws-region': 'AWS Region',
    'aws-vpc': 'AWS VPC',
    'aws-az': 'Availability Zone',
    'aws-subnet-public': 'Public Subnet',
    'aws-subnet-private': 'Private Subnet',
    'aws-subnet-isolated': 'Isolated Subnet',
    'aws-sg': 'Security Group',
    'aws-asg': 'Auto Scaling Group',
    'onprem': 'On-Premises',
    'edge-pop': 'Edge PoP',
    'external': 'External',
}

_AWS_STRICT_ZONES = frozenset({
    'aws-cloud', 'aws-account', 'aws-region', 'aws-vpc', 'aws-az',
    'aws-subnet-public', 'aws-subnet-private', 'aws-subnet-isolated',
    'aws-sg', 'aws-asg',
})

_GENERIC_ZONE_TO_AWS: dict[str, str] = {
    'vpc': 'aws-vpc',
    'region': 'aws-region',
    'az': 'aws-az',
    'subnet-public': 'aws-subnet-public',
    'subnet-private': 'aws-subnet-private',
    'dmz': 'aws-subnet-public',
    'external': 'external',
}

_SUBNET_ZONES = frozenset({'aws-subnet-public', 'aws-subnet-private', 'aws-subnet-isolated'})
_VPC_INNER_ZONES = frozenset({
    'aws-vpc', 'aws-az',
    'aws-subnet-public', 'aws-subnet-private', 'aws-subnet-isolated',
    'aws-sg', 'aws-asg',
})
_OUTSIDE_VPC_ZONES = frozenset({'root', 'aws-cloud', 'aws-account', 'aws-region'})

# Non-prefixed preset synonyms that unambiguously refer to AWS services
_UNAMBIGUOUS_AWS_PRESET_MAP: dict[str, str] = {
    'ec2': 'aws-ec2',
    'lambda': 'aws-lambda',
    'ecs': 'aws-ecs',
    'eks': 'aws-eks',
    'fargate': 'aws-fargate',
    'lightsail': 'aws-lightsail',
    'beanstalk': 'aws-beanstalk',
    'apprunner': 'aws-app-runner',
    'app-runner': 'aws-app-runner',
    'asg': 'aws-auto-scaling-group',
    'autoscaling': 'aws-auto-scaling-group',
    's3': 'aws-s3',
    'ebs': 'aws-ebs',
    'efs': 'aws-efs',
    'glacier': 'aws-glacier',
    'fsx': 'aws-fsx',
    'rds': 'aws-rds',
    'aurora': 'aws-aurora',
    'dynamodb': 'aws-dynamodb',
    'redshift': 'aws-redshift',
    'elasticache': 'aws-elasticache',
    'memorydb': 'aws-memorydb',
    'documentdb': 'aws-documentdb',
    'neptune': 'aws-neptune',
    'timestream': 'aws-timestream',
    'opensearch': 'aws-opensearch',
    'dms': 'aws-dms',
    'sqs': 'aws-sqs',
    'sns': 'aws-sns',
    'eventbridge': 'aws-eventbridge',
    'stepfunctions': 'aws-stepfunctions',
    'step-functions': 'aws-stepfunctions',
    'appsync': 'aws-appsync',
    'ses': 'aws-ses',
    'iot-core': 'aws-iot-core',
    'apigateway': 'aws-apigateway',
    'api-gateway': 'aws-apigateway',
    'apigw': 'aws-apigateway',
    'alb': 'aws-alb',
    'nlb': 'aws-nlb',
    'elb': 'aws-elb',
    'cloudfront': 'aws-cloudfront',
    'route53': 'aws-route53',
    'route-53': 'aws-route53',
    'transitgateway': 'aws-transitgateway',
    'transit-gateway': 'aws-transitgateway',
    'tgw': 'aws-transitgateway',
    'privatelink': 'aws-privatelink',
    'directconnect': 'aws-directconnect',
    'direct-connect': 'aws-directconnect',
    'igw': 'aws-internet-gateway',
    'internet-gateway': 'aws-internet-gateway',
    'vpc-endpoint': 'aws-vpc-endpoint',
    'vpce': 'aws-vpc-endpoint',
    'vpc-lattice': 'aws-vpc-lattice',
    'global-accelerator': 'aws-global-accelerator',
    'network-firewall': 'aws-network-firewall',
    'oac': 'aws-origin-access-control',
    'waf': 'aws-waf',
    'iam': 'aws-iam',
    'kms': 'aws-kms',
    'cognito': 'aws-cognito',
    'secretsmanager': 'aws-secretsmanager',
    'secrets-manager': 'aws-secretsmanager',
    'guardduty': 'aws-guardduty',
    'shield': 'aws-shield',
    'organizations': 'aws-organizations',
    'aws-sso': 'aws-identity-center',
    'identity-center': 'aws-identity-center',
    'acm': 'aws-acm',
    'security-hub': 'aws-security-hub',
    'inspector': 'aws-inspector',
    'macie': 'aws-macie',
    'ssm': 'aws-ssm',
    'systems-manager': 'aws-ssm',
    'ssm-parameter': 'aws-ssm-parameter',
    'parameter-store': 'aws-ssm-parameter',
    'kinesis': 'aws-kinesis',
    'firehose': 'aws-firehose',
    'kinesis-firehose': 'aws-firehose',
    'athena': 'aws-athena',
    'glue': 'aws-glue',
    'msk': 'aws-msk',
    'emr': 'aws-emr',
    'lake-formation': 'aws-lake-formation',
    'lakeformation': 'aws-lake-formation',
    'quicksight': 'aws-quicksight',
    'bedrock': 'aws-bedrock',
    'bedrock-guardrail': 'aws-bedrock-guardrail',
    'sagemaker': 'aws-sagemaker',
    'cloudwatch': 'aws-cloudwatch',
    'cw-logs': 'aws-cloudwatch-logs',
    'cloudwatch-logs': 'aws-cloudwatch-logs',
    'cw-alarm': 'aws-cloudwatch-alarm',
    'cloudwatch-alarm': 'aws-cloudwatch-alarm',
    'managed-grafana': 'aws-managed-grafana',
    'xray': 'aws-xray',
    'x-ray': 'aws-xray',
    'cloudtrail': 'aws-cloudtrail',
    'aws-config': 'aws-config',
    'ecr': 'aws-ecr',
    'codepipeline': 'aws-codepipeline',
    'codebuild': 'aws-codebuild',
    'codedeploy': 'aws-codedeploy',
    'codecommit': 'aws-codecommit',
    'cloudformation': 'aws-cloudformation',
    'appconfig': 'aws-appconfig',
    'amplify': 'aws-amplify',
    'transfer-family': 'aws-transfer-family',
    'aws-sftp': 'aws-transfer-family',
}

# Context-sensitive generic presets (only treated as AWS when inside an AWS zone)
_CONTEXTUAL_AWS_PRESET_MAP: dict[str, str] = {
    'nat': 'aws-nat-gateway',
    'nat-gateway': 'aws-nat-gateway',
}


def _rule(
    scope: str,
    *,
    allowed: tuple[str, ...],
    forbidden: tuple[str, ...] = (),
    contextual: tuple[str, ...] = (),
    tags: tuple[str, ...] = (),
    tf: tuple[str, ...] = (),
    cfn: tuple[str, ...] = (),
    drawio: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        'scope': scope,
        'allowed_parents': allowed,
        'forbidden_parents': forbidden,
        'contextual_parents': contextual,
        'tags': frozenset(tags),
        'tf_types': tf,
        'cfn_types': cfn,
        'drawio_shapes': drawio,
    }


_GLOBAL_ALLOW = ('root', 'aws-cloud', 'aws-account', 'aws-region')
_GLOBAL_FORBID = (
    'aws-vpc', 'aws-az',
    'aws-subnet-public', 'aws-subnet-private', 'aws-subnet-isolated',
    'aws-sg', 'aws-asg',
)

_REGIONAL_ALLOW = ('root', 'aws-cloud', 'aws-account', 'aws-region')
_REGIONAL_FORBID = (
    'aws-subnet-public', 'aws-subnet-private', 'aws-subnet-isolated',
    'aws-sg', 'aws-asg',
)
_REGIONAL_CTX_VPC = ('aws-vpc', 'aws-az')

_LAMBDA_ALLOW = (
    'root', 'aws-cloud', 'aws-account', 'aws-region',
    'aws-vpc', 'aws-az', 'aws-subnet-private', 'aws-subnet-isolated', 'aws-sg',
)
_LAMBDA_FORBID = ('aws-subnet-public', 'aws-asg')

_VPC_COMPUTE_ALLOW = (
    'aws-vpc', 'aws-az',
    'aws-subnet-public', 'aws-subnet-private', 'aws-subnet-isolated',
    'aws-sg', 'aws-asg',
)
_VPC_PRIVATE_DATA_ALLOW = (
    'aws-vpc', 'aws-az',
    'aws-subnet-private', 'aws-subnet-isolated', 'aws-sg',
)

# ───────────────────────── 94 Canonical AWS Service Rules ─────────────────────────
AWS_SERVICE_RULES: dict[str, dict[str, Any]] = {
    # ── Global Edge, DNS, Identity & Governance (9) ──
    'aws-cloudfront': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('edge', 'cdn', 'ingress'),
        tf=('aws_cloudfront_distribution',),
        cfn=('AWS::CloudFront::Distribution',),
        drawio=('cloudfront',),
    ),
    'aws-origin-access-control': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('edge', 'security', 'oac'),
        tf=('aws_cloudfront_origin_access_control', 'aws_cloudfront_origin_access_identity'),
        cfn=('AWS::CloudFront::OriginAccessControl', 'AWS::CloudFront::CloudFrontOriginAccessIdentity'),
        drawio=('cloudfront_edge_location', 'origin_access_control'),
    ),
    'aws-route53': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('edge', 'dns', 'ingress'),
        tf=('aws_route53_zone', 'aws_route53_record', 'aws_route53_health_check'),
        cfn=('AWS::Route53::HostedZone', 'AWS::Route53::RecordSet', 'AWS::Route53::RecordSetGroup', 'AWS::Route53::HealthCheck'),
        drawio=('route_53', 'route53'),
    ),
    'aws-global-accelerator': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('edge', 'ingress', 'networking'),
        tf=('aws_globalaccelerator_accelerator',),
        cfn=('AWS::GlobalAccelerator::Accelerator',),
        drawio=('global_accelerator',),
    ),
    'aws-waf': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('edge', 'security', 'waf'),
        tf=('aws_wafv2_web_acl', 'aws_waf_web_acl', 'aws_wafregional_web_acl'),
        cfn=('AWS::WAFv2::WebACL', 'AWS::WAF::WebACL', 'AWS::WAFRegional::WebACL'),
        drawio=('waf',),
    ),
    'aws-shield': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('edge', 'security', 'waf'),
        tf=('aws_shield_protection', 'aws_shield_protection_group'),
        cfn=('AWS::Shield::Protection', 'AWS::Shield::ProtectionGroup'),
        drawio=('shield',),
    ),
    'aws-iam': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('security', 'iam', 'auth'),
        tf=('aws_iam_role', 'aws_iam_user', 'aws_iam_openid_connect_provider'),
        cfn=('AWS::IAM::Role', 'AWS::IAM::User', 'AWS::IAM::OIDCProvider'),
        drawio=('identity_and_access_management', 'iam', 'role'),
    ),
    'aws-organizations': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('security', 'governance', 'multi_account'),
        tf=('aws_organizations_organization', 'aws_organizations_account', 'aws_organizations_organizational_unit'),
        cfn=('AWS::Organizations::Organization', 'AWS::Organizations::Account', 'AWS::Organizations::OrganizationalUnit'),
        drawio=('organizations',),
    ),
    'aws-identity-center': _rule(
        'global', allowed=_GLOBAL_ALLOW, forbidden=_GLOBAL_FORBID,
        tags=('security', 'auth', 'sso'),
        tf=('aws_ssoadmin_permission_set', 'aws_ssoadmin_managed_policy_attachment', 'aws_identitystore_user'),
        cfn=('AWS::SSO::PermissionSet', 'AWS::SSO::InstanceAccessControlAttributeConfiguration', 'AWS::SSO::Assignment'),
        drawio=('single_sign_on', 'iam_identity_center'),
    ),

    # ── Compute & Containers (10) ──
    'aws-ec2': _rule(
        'subnet', allowed=_VPC_COMPUTE_ALLOW,
        tags=('compute', 'compute_caller'),
        tf=('aws_instance', 'aws_launch_template', 'aws_spot_instance_request'),
        cfn=('AWS::EC2::Instance', 'AWS::EC2::LaunchTemplate'),
        drawio=('ec2', 'instance', 'instances'),
    ),
    'aws-auto-scaling-group': _rule(
        'vpc', allowed=_VPC_COMPUTE_ALLOW,
        tags=('compute', 'compute_caller', 'autoscaling'),
        tf=('aws_autoscaling_group', 'aws_appautoscaling_target'),
        cfn=('AWS::AutoScaling::AutoScalingGroup', 'AWS::ApplicationAutoScaling::ScalableTarget'),
        drawio=('auto_scaling', 'auto_scaling2', 'ec2_auto_scaling'),
    ),
    'aws-lambda': _rule(
        'regional', allowed=_LAMBDA_ALLOW, forbidden=_LAMBDA_FORBID,
        tags=('compute', 'compute_caller', 'serverless', 'lambda'),
        tf=('aws_lambda_function',),
        cfn=('AWS::Lambda::Function', 'AWS::Serverless::Function'),
        drawio=('lambda', 'lambda_function'),
    ),
    'aws-ecs': _rule(
        'vpc', allowed=_VPC_COMPUTE_ALLOW,
        tags=('compute', 'compute_caller', 'containers'),
        tf=('aws_ecs_cluster', 'aws_ecs_service'),
        cfn=('AWS::ECS::Cluster', 'AWS::ECS::Service'),
        drawio=('ecs', 'elastic_container_service'),
    ),
    'aws-eks': _rule(
        'vpc', allowed=_VPC_COMPUTE_ALLOW,
        tags=('compute', 'compute_caller', 'containers'),
        tf=('aws_eks_cluster', 'aws_eks_node_group', 'aws_eks_fargate_profile'),
        cfn=('AWS::EKS::Cluster', 'AWS::EKS::Nodegroup', 'AWS::EKS::FargateProfile'),
        drawio=('eks', 'elastic_kubernetes_service', 'eks_cloud'),
    ),
    'aws-fargate': _rule(
        'vpc', allowed=_VPC_COMPUTE_ALLOW,
        tags=('compute', 'compute_caller', 'containers', 'serverless'),
        tf=('aws_ecs_capacity_provider',),
        cfn=('AWS::ECS::CapacityProvider',),
        drawio=('fargate',),
    ),
    'aws-batch': _rule(
        'regional', allowed=_LAMBDA_ALLOW, forbidden=_LAMBDA_FORBID,
        tags=('compute', 'compute_caller'),
        tf=('aws_batch_compute_environment', 'aws_batch_job_queue', 'aws_batch_job_definition'),
        cfn=('AWS::Batch::ComputeEnvironment', 'AWS::Batch::JobQueue', 'AWS::Batch::JobDefinition'),
        drawio=('batch',),
    ),
    'aws-lightsail': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('compute', 'compute_caller'),
        tf=('aws_lightsail_instance', 'aws_lightsail_container_service'),
        cfn=('AWS::Lightsail::Instance', 'AWS::Lightsail::Container'),
        drawio=('lightsail',),
    ),
    'aws-beanstalk': _rule(
        'regional', allowed=_LAMBDA_ALLOW, forbidden=('aws-asg',),
        tags=('compute', 'compute_caller'),
        tf=('aws_elastic_beanstalk_environment', 'aws_elastic_beanstalk_application'),
        cfn=('AWS::ElasticBeanstalk::Environment', 'AWS::ElasticBeanstalk::Application'),
        drawio=('elastic_beanstalk',),
    ),
    'aws-app-runner': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('compute', 'compute_caller', 'serverless'),
        tf=('aws_apprunner_service',),
        cfn=('AWS::AppRunner::Service',),
        drawio=('app_runner',),
    ),

    # ── Storage & Backup (7) ──
    'aws-s3': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('storage', 'object_storage', 's3', 'downstream_iam_target'),
        tf=('aws_s3_bucket',),
        cfn=('AWS::S3::Bucket',),
        drawio=('s3', 'simple_storage_service', 'bucket'),
    ),
    'aws-glacier': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('storage', 'object_storage', 'downstream_iam_target'),
        tf=('aws_glacier_vault',),
        cfn=('AWS::Glacier::Vault',),
        drawio=('s3_glacier', 'glacier'),
    ),
    'aws-ebs': _rule(
        'subnet', allowed=_VPC_COMPUTE_ALLOW,
        tags=('storage', 'block_storage'),
        tf=('aws_ebs_volume',),
        cfn=('AWS::EC2::Volume',),
        drawio=('elastic_block_store', 'ebs', 'volume'),
    ),
    'aws-efs': _rule(
        'vpc', allowed=_VPC_COMPUTE_ALLOW,
        tags=('storage', 'file_storage', 'downstream_iam_target'),
        tf=('aws_efs_file_system',),
        cfn=('AWS::EFS::FileSystem',),
        drawio=('elastic_file_system', 'efs'),
    ),
    'aws-fsx': _rule(
        'vpc', allowed=_VPC_COMPUTE_ALLOW,
        tags=('storage', 'file_storage', 'downstream_iam_target'),
        tf=('aws_fsx_lustre_file_system', 'aws_fsx_windows_file_system', 'aws_fsx_ontap_file_system', 'aws_fsx_openzfs_file_system'),
        cfn=('AWS::FSx::FileSystem',),
        drawio=('fsx',),
    ),
    'aws-backup': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('storage', 'backup'),
        tf=('aws_backup_plan', 'aws_backup_vault'),
        cfn=('AWS::Backup::BackupPlan', 'AWS::Backup::BackupVault'),
        drawio=('backup',),
    ),
    'aws-transfer-family': _rule(
        'regional', allowed=_LAMBDA_ALLOW,
        tags=('storage', 'ingress'),
        tf=('aws_transfer_server',),
        cfn=('AWS::Transfer::Server',),
        drawio=('transfer_for_sftp', 'transfer_family'),
    ),

    # ── Databases & Cache (11) ──
    'aws-rds': _rule(
        'subnet', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('database', 'sql', 'downstream_iam_target'),
        tf=('aws_db_instance',),
        cfn=('AWS::RDS::DBInstance',),
        drawio=('rds', 'rds_instance'),
    ),
    'aws-aurora': _rule(
        'subnet', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('database', 'sql', 'downstream_iam_target'),
        tf=('aws_rds_cluster', 'aws_rds_cluster_instance'),
        cfn=('AWS::RDS::DBCluster', 'AWS::RDS::GlobalCluster'),
        drawio=('aurora', 'aurora_instance'),
    ),
    'aws-dynamodb': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('database', 'nosql', 'dynamodb', 'serverless', 'downstream_iam_target'),
        tf=('aws_dynamodb_table', 'aws_dynamodb_global_table'),
        cfn=('AWS::DynamoDB::Table', 'AWS::DynamoDB::GlobalTable', 'AWS::Serverless::SimpleTable'),
        drawio=('dynamodb', 'table'),
    ),
    'aws-redshift': _rule(
        'vpc', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('database', 'analytics', 'downstream_iam_target'),
        tf=('aws_redshift_cluster', 'aws_redshiftserverless_workgroup', 'aws_redshiftserverless_namespace'),
        cfn=('AWS::Redshift::Cluster', 'AWS::RedshiftServerless::Workgroup'),
        drawio=('redshift',),
    ),
    'aws-elasticache': _rule(
        'subnet', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('database', 'cache', 'downstream_iam_target'),
        tf=('aws_elasticache_cluster', 'aws_elasticache_replication_group', 'aws_elasticache_serverless_cache'),
        cfn=('AWS::ElastiCache::CacheCluster', 'AWS::ElastiCache::ReplicationGroup', 'AWS::ElastiCache::ServerlessCache'),
        drawio=('elasticache', 'elasticache_for_redis', 'elasticache_for_memcached'),
    ),
    'aws-memorydb': _rule(
        'subnet', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('database', 'cache', 'downstream_iam_target'),
        tf=('aws_memorydb_cluster',),
        cfn=('AWS::MemoryDB::Cluster',),
        drawio=('memorydb_for_redis', 'memorydb'),
    ),
    'aws-documentdb': _rule(
        'subnet', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('database', 'nosql', 'downstream_iam_target'),
        tf=('aws_docdb_cluster', 'aws_docdb_cluster_instance'),
        cfn=('AWS::DocDB::DBCluster', 'AWS::DocDB::DBInstance'),
        drawio=('documentdb_with_mongodb_compatibility', 'documentdb'),
    ),
    'aws-neptune': _rule(
        'subnet', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('database', 'graph', 'downstream_iam_target'),
        tf=('aws_neptune_cluster', 'aws_neptune_cluster_instance'),
        cfn=('AWS::Neptune::DBCluster', 'AWS::Neptune::DBInstance'),
        drawio=('neptune',),
    ),
    'aws-timestream': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('database', 'timeseries', 'downstream_iam_target'),
        tf=('aws_timestreamwrite_database', 'aws_timestreamwrite_table'),
        cfn=('AWS::Timestream::Database', 'AWS::Timestream::Table'),
        drawio=('timestream',),
    ),
    'aws-opensearch': _rule(
        'vpc', allowed=('root', 'aws-cloud', 'aws-account', 'aws-region', *_VPC_PRIVATE_DATA_ALLOW),
        tags=('database', 'search', 'downstream_iam_target'),
        tf=('aws_opensearch_domain', 'aws_opensearchserverless_collection', 'aws_elasticsearch_domain'),
        cfn=('AWS::OpenSearchService::Domain', 'AWS::OpenSearchServerless::Collection', 'AWS::Elasticsearch::Domain'),
        drawio=('opensearch_service', 'elasticsearch_service', 'opensearch'),
    ),
    'aws-dms': _rule(
        'vpc', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('database', 'migration'),
        tf=('aws_dms_replication_instance', 'aws_dms_replication_task'),
        cfn=('AWS::DMS::ReplicationInstance', 'AWS::DMS::ReplicationTask'),
        drawio=('database_migration_service', 'dms'),
    ),

    # ── Integration & Messaging (8) ──
    'aws-sqs': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('messaging', 'queue', 'dlq', 'async', 'downstream_iam_target'),
        tf=('aws_sqs_queue',),
        cfn=('AWS::SQS::Queue',),
        drawio=('sqs', 'simple_queue_service', 'queue'),
    ),
    'aws-sns': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('messaging', 'pubsub', 'async', 'downstream_iam_target'),
        tf=('aws_sns_topic',),
        cfn=('AWS::SNS::Topic',),
        drawio=('sns', 'simple_notification_service', 'topic'),
    ),
    'aws-eventbridge': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('messaging', 'eventbus', 'async'),
        tf=('aws_cloudwatch_event_bus', 'aws_cloudwatch_event_rule', 'aws_scheduler_schedule'),
        cfn=('AWS::Events::EventBus', 'AWS::Events::Rule', 'AWS::Scheduler::Schedule'),
        drawio=('eventbridge', 'cloudwatch_events'),
    ),
    'aws-stepfunctions': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('messaging', 'workflow', 'orchestrator', 'compute_caller'),
        tf=('aws_sfn_state_machine',),
        cfn=('AWS::StepFunctions::StateMachine', 'AWS::Serverless::StateMachine'),
        drawio=('step_functions',),
    ),
    'aws-appsync': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('messaging', 'api', 'ingress', 'public_edge'),
        tf=('aws_appsync_graphql_api',),
        cfn=('AWS::AppSync::GraphQLApi',),
        drawio=('appsync',),
    ),
    'aws-mq': _rule(
        'vpc', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('messaging', 'queue', 'downstream_iam_target'),
        tf=('aws_mq_broker',),
        cfn=('AWS::AmazonMQ::Broker',),
        drawio=('mq',),
    ),
    'aws-ses': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('messaging', 'email', 'downstream_iam_target'),
        tf=('aws_ses_domain_identity', 'aws_sesv2_email_identity', 'aws_ses_configuration_set'),
        cfn=('AWS::SES::EmailIdentity', 'AWS::SES::ConfigurationSet'),
        drawio=('simple_email_service', 'ses'),
    ),
    'aws-iot-core': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('messaging', 'iot', 'ingress'),
        tf=('aws_iot_topic_rule', 'aws_iot_thing'),
        cfn=('AWS::IoT::TopicRule', 'AWS::IoT::Thing'),
        drawio=('iot_core',),
    ),

    # ── Networking & VPC Connectivity (14) ──
    'aws-apigateway': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=('aws-vpc',),
        tags=('networking', 'api', 'ingress', 'public_edge'),
        tf=('aws_api_gateway_rest_api', 'aws_apigatewayv2_api'),
        cfn=('AWS::ApiGateway::RestApi', 'AWS::ApiGatewayV2::Api', 'AWS::Serverless::Api', 'AWS::Serverless::HttpApi'),
        drawio=('api_gateway', 'endpoint'),
    ),
    'aws-alb': _rule(
        'vpc', allowed=('aws-vpc', 'aws-az', 'aws-subnet-public', 'aws-subnet-private', 'aws-sg'),
        tags=('networking', 'lb', 'ingress', 'public_edge'),
        tf=('aws_lb', 'aws_alb'),
        cfn=('AWS::ElasticLoadBalancingV2::LoadBalancer',),
        drawio=('application_load_balancer',),
    ),
    'aws-nlb': _rule(
        'vpc', allowed=('aws-vpc', 'aws-az', 'aws-subnet-public', 'aws-subnet-private', 'aws-sg'),
        tags=('networking', 'lb', 'ingress'),
        tf=('aws_nlb',),
        cfn=(),
        drawio=('network_load_balancer',),
    ),
    'aws-elb': _rule(
        'vpc', allowed=('aws-vpc', 'aws-az', 'aws-subnet-public', 'aws-subnet-private', 'aws-sg'),
        tags=('networking', 'lb', 'ingress', 'public_edge'),
        tf=('aws_elb',),
        cfn=('AWS::ElasticLoadBalancing::LoadBalancer',),
        drawio=('elastic_load_balancing', 'classic_load_balancer'),
    ),
    'aws-vpc': _rule(
        'vpc', allowed=('root', 'aws-cloud', 'aws-account', 'aws-region', 'aws-vpc'),
        tags=('networking', 'vpc'),
        tf=(),
        cfn=(),
        drawio=('vpc', 'virtual_private_cloud'),
    ),
    'aws-internet-gateway': _rule(
        'vpc', allowed=('aws-cloud', 'aws-account', 'aws-region', 'aws-vpc', 'aws-subnet-public'),
        forbidden=('aws-subnet-private', 'aws-subnet-isolated', 'aws-sg', 'aws-asg'),
        tags=('networking', 'igw', 'ingress'),
        tf=('aws_internet_gateway',),
        cfn=('AWS::EC2::InternetGateway',),
        drawio=('internet_gateway',),
    ),
    'aws-nat-gateway': _rule(
        'subnet', allowed=('aws-vpc', 'aws-az', 'aws-subnet-public'),
        contextual=('aws-subnet-private',),
        forbidden=('aws-subnet-isolated',),
        tags=('networking', 'nat', 'private_egress'),
        tf=('aws_nat_gateway',),
        cfn=('AWS::EC2::NatGateway',),
        drawio=('nat_gateway',),
    ),
    'aws-vpc-endpoint': _rule(
        'vpc', allowed=('aws-vpc', 'aws-az', 'aws-subnet-private', 'aws-subnet-isolated', 'aws-subnet-public', 'aws-sg'),
        tags=('networking', 'vpce', 'private_egress'),
        tf=('aws_vpc_endpoint',),
        cfn=('AWS::EC2::VPCEndpoint',),
        drawio=('endpoints', 'vpc_endpoints', 'interface_endpoint', 'gateway_endpoint'),
    ),
    'aws-privatelink': _rule(
        'vpc', allowed=('aws-region', 'aws-vpc', 'aws-az', 'aws-subnet-private', 'aws-subnet-isolated'),
        tags=('networking', 'vpce', 'private_egress'),
        tf=('aws_vpc_endpoint_service',),
        cfn=('AWS::EC2::VPCEndpointService',),
        drawio=('privatelink', 'vpc_privatelink'),
    ),
    'aws-vpc-lattice': _rule(
        'regional', allowed=('root', 'aws-cloud', 'aws-account', 'aws-region', 'aws-vpc'),
        tags=('networking', 'service_mesh'),
        tf=('aws_vpclattice_service_network', 'aws_vpclattice_service'),
        cfn=('AWS::VPCLattice::ServiceNetwork', 'AWS::VPCLattice::Service'),
        drawio=('vpc_lattice',),
    ),
    'aws-transitgateway': _rule(
        'regional', allowed=('root', 'aws-cloud', 'aws-account', 'aws-region'), contextual=('aws-vpc',),
        forbidden=_SUBNET_ZONES,
        tags=('networking', 'transit', 'private_egress'),
        tf=('aws_ec2_transit_gateway',),
        cfn=('AWS::EC2::TransitGateway',),
        drawio=('transit_gateway',),
    ),
    'aws-directconnect': _rule(
        'regional', allowed=('root', 'aws-cloud', 'aws-account', 'aws-region', 'onprem'),
        forbidden=_VPC_INNER_ZONES,
        tags=('networking', 'hybrid'),
        tf=('aws_dx_connection', 'aws_dx_gateway'),
        cfn=('AWS::DirectConnect::Connection',),
        drawio=('direct_connect',),
    ),
    'aws-network-firewall': _rule(
        'vpc', allowed=('aws-vpc', 'aws-az', 'aws-subnet-public', 'aws-subnet-private'),
        tags=('networking', 'security', 'firewall'),
        tf=('aws_networkfirewall_firewall',),
        cfn=('AWS::NetworkFirewall::Firewall',),
        drawio=('network_firewall',),
    ),

    # ── Regional Security, Secrets & Governance (10) ──
    'aws-kms': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('security', 'encryption', 'downstream_iam_target'),
        tf=('aws_kms_key',),
        cfn=('AWS::KMS::Key',),
        drawio=('key_management_service', 'kms'),
    ),
    'aws-cognito': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('security', 'auth'),
        tf=('aws_cognito_user_pool', 'aws_cognito_identity_pool'),
        cfn=('AWS::Cognito::UserPool', 'AWS::Cognito::IdentityPool'),
        drawio=('cognito',),
    ),
    'aws-secretsmanager': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('security', 'secrets', 'downstream_iam_target'),
        tf=('aws_secretsmanager_secret',),
        cfn=('AWS::SecretsManager::Secret',),
        drawio=('secrets_manager',),
    ),
    'aws-ssm-parameter': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('security', 'secrets', 'downstream_iam_target'),
        tf=('aws_ssm_parameter',),
        cfn=('AWS::SSM::Parameter',),
        drawio=('parameter_store',),
    ),
    'aws-acm': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('security', 'tls'),
        tf=('aws_acm_certificate',),
        cfn=('AWS::CertificateManager::Certificate',),
        drawio=('certificate_manager', 'certificate_manager_3'),
    ),
    'aws-guardduty': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('security', 'observability'),
        tf=('aws_guardduty_detector',),
        cfn=('AWS::GuardDuty::Detector',),
        drawio=('guardduty',),
    ),
    'aws-security-hub': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('security', 'observability', 'governance'),
        tf=('aws_securityhub_account',),
        cfn=('AWS::SecurityHub::Hub',),
        drawio=('security_hub',),
    ),
    'aws-inspector': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('security', 'observability'),
        tf=('aws_inspector2_enabler',),
        cfn=('AWS::InspectorV2::Filter',),
        drawio=('inspector',),
    ),
    'aws-macie': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('security', 'observability'),
        tf=('aws_macie2_account',),
        cfn=('AWS::Macie::Session',),
        drawio=('macie',),
    ),

    # ── Analytics & AI/ML (11) ──
    'aws-kinesis': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('analytics', 'stream', 'async', 'downstream_iam_target'),
        tf=('aws_kinesis_stream', 'aws_kinesisanalyticsv2_application'),
        cfn=('AWS::Kinesis::Stream', 'AWS::KinesisAnalyticsV2::Application'),
        drawio=('kinesis', 'kinesis_data_streams'),
    ),
    'aws-firehose': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('analytics', 'stream', 'async', 'downstream_iam_target'),
        tf=('aws_kinesis_firehose_delivery_stream',),
        cfn=('AWS::KinesisFirehose::DeliveryStream',),
        drawio=('kinesis_data_firehose',),
    ),
    'aws-athena': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('analytics', 'sql'),
        tf=('aws_athena_workgroup', 'aws_athena_database'),
        cfn=('AWS::Athena::WorkGroup',),
        drawio=('athena',),
    ),
    'aws-glue': _rule(
        'regional', allowed=_LAMBDA_ALLOW, forbidden=_LAMBDA_FORBID,
        tags=('analytics', 'etl', 'compute_caller'),
        tf=('aws_glue_job', 'aws_glue_crawler', 'aws_glue_catalog_database'),
        cfn=('AWS::Glue::Job', 'AWS::Glue::Crawler', 'AWS::Glue::Database'),
        drawio=('glue',),
    ),
    'aws-msk': _rule(
        'vpc', allowed=_VPC_PRIVATE_DATA_ALLOW,
        tags=('analytics', 'stream', 'async', 'downstream_iam_target'),
        tf=('aws_msk_cluster', 'aws_msk_serverless_cluster'),
        cfn=('AWS::MSK::Cluster', 'AWS::MSK::ServerlessCluster'),
        drawio=('managed_streaming_for_kafka', 'msk'),
    ),
    'aws-emr': _rule(
        'vpc', allowed=('aws-region', *_VPC_PRIVATE_DATA_ALLOW),
        tags=('analytics', 'compute_caller'),
        tf=('aws_emr_cluster', 'aws_emrserverless_application'),
        cfn=('AWS::EMR::Cluster', 'AWS::EMRServerless::Application'),
        drawio=('emr',),
    ),
    'aws-lake-formation': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('analytics', 'governance'),
        tf=('aws_lakeformation_data_lake_settings', 'aws_lakeformation_resource'),
        cfn=('AWS::LakeFormation::DataLakeSettings', 'AWS::LakeFormation::Resource'),
        drawio=('lake_formation',),
    ),
    'aws-quicksight': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('analytics', 'bi'),
        tf=('aws_quicksight_dashboard', 'aws_quicksight_data_source'),
        cfn=('AWS::QuickSight::Dashboard', 'AWS::QuickSight::DataSource'),
        drawio=('quicksight',),
    ),
    'aws-bedrock': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('ai', 'llm', 'downstream_iam_target'),
        tf=('aws_bedrock_custom_model', 'aws_bedrockagent_agent', 'aws_bedrockagent_knowledge_base'),
        cfn=('AWS::Bedrock::Agent', 'AWS::Bedrock::KnowledgeBase'),
        drawio=('bedrock',),
    ),
    'aws-bedrock-guardrail': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('ai', 'security', 'guardrail'),
        tf=('aws_bedrock_guardrail',),
        cfn=('AWS::Bedrock::Guardrail',),
        drawio=('bedrock_guardrail',),
    ),
    'aws-sagemaker': _rule(
        'regional', allowed=_LAMBDA_ALLOW, forbidden=_LAMBDA_FORBID,
        tags=('ai', 'compute_caller', 'downstream_iam_target'),
        tf=('aws_sagemaker_endpoint', 'aws_sagemaker_domain', 'aws_sagemaker_model'),
        cfn=('AWS::SageMaker::Endpoint', 'AWS::SageMaker::Domain', 'AWS::SageMaker::Model'),
        drawio=('sagemaker',),
    ),

    # ── Observability, Systems & DevOps (15) ──
    'aws-cloudwatch': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('observability', 'metrics'),
        tf=('aws_cloudwatch_dashboard',),
        cfn=('AWS::CloudWatch::Dashboard',),
        drawio=('cloudwatch',),
    ),
    'aws-cloudwatch-logs': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('observability', 'log_group', 'audit', 'downstream_iam_target'),
        tf=('aws_cloudwatch_log_group',),
        cfn=('AWS::Logs::LogGroup',),
        drawio=('cloudwatch_logs',),
    ),
    'aws-cloudwatch-alarm': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('observability', 'cw_alarm'),
        tf=('aws_cloudwatch_metric_alarm', 'aws_cloudwatch_composite_alarm'),
        cfn=('AWS::CloudWatch::Alarm', 'AWS::CloudWatch::CompositeAlarm'),
        drawio=('cloudwatch_alarm', 'alarm'),
    ),
    'aws-managed-grafana': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('observability', 'bi'),
        tf=('aws_grafana_workspace',),
        cfn=('AWS::Grafana::Workspace',),
        drawio=('managed_service_for_grafana', 'managed_grafana'),
    ),
    'aws-xray': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('observability', 'tracing'),
        tf=('aws_xray_sampling_rule', 'aws_xray_group'),
        cfn=('AWS::XRay::SamplingRule', 'AWS::XRay::Group'),
        drawio=('x_ray', 'xray'),
    ),
    'aws-cloudtrail': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('observability', 'audit', 'security'),
        tf=('aws_cloudtrail',),
        cfn=('AWS::CloudTrail::Trail',),
        drawio=('cloudtrail',),
    ),
    'aws-config': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('observability', 'governance', 'security'),
        tf=('aws_config_configuration_recorder', 'aws_config_config_rule'),
        cfn=('AWS::Config::ConfigurationRecorder', 'AWS::Config::ConfigRule'),
        drawio=('config',),
    ),
    'aws-ssm': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('observability', 'operations'),
        tf=('aws_ssm_document', 'aws_ssm_association', 'aws_ssm_maintenance_window'),
        cfn=('AWS::SSM::Document', 'AWS::SSM::Association', 'AWS::SSM::MaintenanceWindow'),
        drawio=('systems_manager',),
    ),
    'aws-ecr': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID, contextual=_REGIONAL_CTX_VPC,
        tags=('devops', 'registry', 'downstream_iam_target'),
        tf=('aws_ecr_repository', 'aws_ecrpublic_repository'),
        cfn=('AWS::ECR::Repository', 'AWS::ECR::PublicRepository'),
        drawio=('ecr', 'elastic_container_registry'),
    ),
    'aws-codepipeline': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('devops', 'cicd', 'orchestrator'),
        tf=('aws_codepipeline',),
        cfn=('AWS::CodePipeline::Pipeline',),
        drawio=('codepipeline',),
    ),
    'aws-codebuild': _rule(
        'regional', allowed=_LAMBDA_ALLOW, forbidden=_LAMBDA_FORBID,
        tags=('devops', 'cicd', 'compute_caller'),
        tf=('aws_codebuild_project',),
        cfn=('AWS::CodeBuild::Project',),
        drawio=('codebuild',),
    ),
    'aws-codedeploy': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('devops', 'cicd'),
        tf=('aws_codedeploy_app', 'aws_codedeploy_deployment_group'),
        cfn=('AWS::CodeDeploy::Application', 'AWS::CodeDeploy::DeploymentGroup'),
        drawio=('codedeploy',),
    ),
    'aws-codecommit': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('devops', 'git', 'downstream_iam_target'),
        tf=('aws_codecommit_repository',),
        cfn=('AWS::CodeCommit::Repository',),
        drawio=('codecommit',),
    ),
    'aws-cloudformation': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('devops', 'iac'),
        tf=('aws_cloudformation_stack', 'aws_cloudformation_stack_set'),
        cfn=('AWS::CloudFormation::Stack', 'AWS::CloudFormation::StackSet'),
        drawio=('cloudformation',),
    ),
    'aws-appconfig': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('devops', 'config'),
        tf=('aws_appconfig_application', 'aws_appconfig_environment'),
        cfn=('AWS::AppConfig::Application', 'AWS::AppConfig::Environment'),
        drawio=('appconfig',),
    ),
    'aws-amplify': _rule(
        'regional', allowed=_REGIONAL_ALLOW, forbidden=_REGIONAL_FORBID,
        tags=('devops', 'frontend', 'ingress'),
        tf=('aws_amplify_app',),
        cfn=('AWS::Amplify::App',),
        drawio=('amplify', 'amplify_aws_amplify'),
    ),
}


# ───────────────────────── Importer Lookup Indexes ─────────────────────────
_TF_EXACT_TO_PRESET: dict[str, str] = {}
_CFN_EXACT_TO_PRESET: dict[str, str] = {}
_DRAWIO_SHAPE_TO_PRESET: dict[str, str] = {}

for _pkey, _prule in AWS_SERVICE_RULES.items():
    for _tf_t in _prule['tf_types']:
        _TF_EXACT_TO_PRESET[_tf_t.lower()] = _pkey
    for _cfn_t in _prule['cfn_types']:
        _CFN_EXACT_TO_PRESET[_cfn_t.lower()] = _pkey
    for _dio_s in _prule['drawio_shapes']:
        _DRAWIO_SHAPE_TO_PRESET[_dio_s.lower()] = _pkey

# Draw.io container group markers (`mxgraph.aws4.group_*` and `prompt2aws` `p2a_kind`)
_DRAWIO_GROUP_TO_ZONE: tuple[tuple[str, str], ...] = (
    ('private_subnet', 'aws-subnet-private'),
    ('isolated_subnet', 'aws-subnet-isolated'),
    ('public_subnet', 'aws-subnet-public'),
    ('security_group', 'aws-sg'),
    ('auto_scaling_group', 'aws-asg'),
    ('ec2_auto_scaling', 'aws-asg'),
    ('availability_zone', 'aws-az'),
    ('aws_account', 'aws-account'),
    ('account', 'aws-account'),
    ('aws_cloud_alt', 'aws-cloud'),
    ('aws_cloud', 'aws-cloud'),
    ('region', 'aws-region'),
    ('vpc', 'aws-vpc'),
    ('on_premise', 'onprem'),
    ('on_premises', 'onprem'),
    ('corporate_data_center', 'onprem'),
    ('external_zone', 'external'),
)


def normalize_aws_preset(preset: str | None, *, in_aws_context: bool = False) -> str | None:
    """Resolve an element's `preset` (or `service` / `icon`) to a canonical `aws-*` preset key."""
    if not preset:
        return None
    raw = str(preset).strip().lower()
    if raw in AWS_SERVICE_RULES:
        return raw
    if raw in _UNAMBIGUOUS_AWS_PRESET_MAP:
        return _UNAMBIGUOUS_AWS_PRESET_MAP[raw]
    if in_aws_context and raw in _CONTEXTUAL_AWS_PRESET_MAP:
        return _CONTEXTUAL_AWS_PRESET_MAP[raw]
    return None


def normalize_aws_zone(zone: str | None, *, in_aws_context: bool = False) -> str | None:
    """Normalize a `frame`/`cloudzone` zone token into a canonical AWS zone kind."""
    if not zone:
        return None
    z = str(zone).strip().lower()
    if z in AWS_CONTAINER_ALLOWED_PARENTS:
        return z
    if in_aws_context and z in _GENERIC_ZONE_TO_AWS:
        return _GENERIC_ZONE_TO_AWS[z]
    return None


def lookup_tf_preset(rtype: str, attrs: dict | None = None) -> str | None:
    """Map an AWS Terraform resource type + attributes to a canonical preset key."""
    rt = str(rtype or '').strip().lower()
    if not rt.startswith('aws_'):
        return None
    attrs = attrs or {}
    if rt in ('aws_lb', 'aws_alb', 'aws_elb'):
        lbt = str(attrs.get('load_balancer_type') or '').strip().lower()
        if lbt == 'network':
            return 'aws-nlb'
        if rt == 'aws_elb':
            return 'aws-elb'
        return 'aws-alb'
    if rt in ('aws_db_instance',) or rt.startswith('aws_rds_'):
        eng = str(attrs.get('engine') or '').strip().lower()
        if 'aurora' in eng or rt.startswith('aws_rds_cluster'):
            return 'aws-aurora'
        return 'aws-rds'
    if rt in _TF_EXACT_TO_PRESET:
        return _TF_EXACT_TO_PRESET[rt]

    # Prefix fallbacks aligned across all 94 AWS services
    prefix_map: tuple[tuple[str, str], ...] = (
        ('aws_lambda_', 'aws-lambda'),
        ('aws_api_gateway_', 'aws-apigateway'),
        ('aws_apigatewayv2_', 'aws-apigateway'),
        ('aws_ecs_', 'aws-ecs'),
        ('aws_eks_', 'aws-eks'),
        ('aws_dynamodb_', 'aws-dynamodb'),
        ('aws_sqs_', 'aws-sqs'),
        ('aws_sns_', 'aws-sns'),
        ('aws_s3_', 'aws-s3'),
        ('aws_cloudfront_origin_access_', 'aws-origin-access-control'),
        ('aws_cloudfront_', 'aws-cloudfront'),
        ('aws_elasticache_', 'aws-elasticache'),
        ('aws_memorydb_', 'aws-memorydb'),
        ('aws_route53_', 'aws-route53'),
        ('aws_waf', 'aws-waf'),
        ('aws_kinesis_firehose_', 'aws-firehose'),
        ('aws_kinesis_', 'aws-kinesis'),
        ('aws_cloudwatch_log_', 'aws-cloudwatch-logs'),
        ('aws_cloudwatch_metric_alarm', 'aws-cloudwatch-alarm'),
        ('aws_cloudwatch_composite_alarm', 'aws-cloudwatch-alarm'),
        ('aws_cloudwatch_event_', 'aws-eventbridge'),
        ('aws_events_', 'aws-eventbridge'),
        ('aws_scheduler_', 'aws-eventbridge'),
        ('aws_cloudwatch_', 'aws-cloudwatch'),
        ('aws_secretsmanager_', 'aws-secretsmanager'),
        ('aws_kms_', 'aws-kms'),
        ('aws_cognito_', 'aws-cognito'),
        ('aws_iam_', 'aws-iam'),
        ('aws_ssoadmin_', 'aws-identity-center'),
        ('aws_identitystore_', 'aws-identity-center'),
        ('aws_organizations_', 'aws-organizations'),
        ('aws_acm_', 'aws-acm'),
        ('aws_opensearch', 'aws-opensearch'),
        ('aws_elasticsearch_', 'aws-opensearch'),
        ('aws_redshift', 'aws-redshift'),
        ('aws_ecr', 'aws-ecr'),
        ('aws_sfn_', 'aws-stepfunctions'),
        ('aws_bedrock_guardrail', 'aws-bedrock-guardrail'),
        ('aws_bedrock', 'aws-bedrock'),
        ('aws_sagemaker_', 'aws-sagemaker'),
        ('aws_athena_', 'aws-athena'),
        ('aws_glue_', 'aws-glue'),
        ('aws_msk_', 'aws-msk'),
        ('aws_emr', 'aws-emr'),
        ('aws_lakeformation_', 'aws-lake-formation'),
        ('aws_quicksight_', 'aws-quicksight'),
        ('aws_grafana_', 'aws-managed-grafana'),
        ('aws_ebs_', 'aws-ebs'),
        ('aws_efs_', 'aws-efs'),
        ('aws_fsx_', 'aws-fsx'),
        ('aws_glacier_', 'aws-glacier'),
        ('aws_backup_', 'aws-backup'),
        ('aws_transfer_', 'aws-transfer-family'),
        ('aws_docdb_', 'aws-documentdb'),
        ('aws_neptune_', 'aws-neptune'),
        ('aws_timestream', 'aws-timestream'),
        ('aws_dms_', 'aws-dms'),
        ('aws_appsync_', 'aws-appsync'),
        ('aws_mq_', 'aws-mq'),
        ('aws_ses', 'aws-ses'),
        ('aws_iot_', 'aws-iot-core'),
        ('aws_ec2_transit_gateway', 'aws-transitgateway'),
        ('aws_dx_', 'aws-directconnect'),
        ('aws_vpclattice_', 'aws-vpc-lattice'),
        ('aws_vpc_endpoint_service', 'aws-privatelink'),
        ('aws_vpc_endpoint', 'aws-vpc-endpoint'),
        ('aws_globalaccelerator_', 'aws-global-accelerator'),
        ('aws_networkfirewall_', 'aws-network-firewall'),
        ('aws_guardduty_', 'aws-guardduty'),
        ('aws_securityhub_', 'aws-security-hub'),
        ('aws_inspector', 'aws-inspector'),
        ('aws_macie', 'aws-macie'),
        ('aws_shield_', 'aws-shield'),
        ('aws_cloudtrail', 'aws-cloudtrail'),
        ('aws_config_', 'aws-config'),
        ('aws_ssm_parameter', 'aws-ssm-parameter'),
        ('aws_ssm_', 'aws-ssm'),
        ('aws_xray_', 'aws-xray'),
        ('aws_codepipeline', 'aws-codepipeline'),
        ('aws_codebuild_', 'aws-codebuild'),
        ('aws_codedeploy_', 'aws-codedeploy'),
        ('aws_codecommit_', 'aws-codecommit'),
        ('aws_cloudformation_', 'aws-cloudformation'),
        ('aws_appconfig_', 'aws-appconfig'),
        ('aws_amplify_', 'aws-amplify'),
        ('aws_batch_', 'aws-batch'),
        ('aws_apprunner_', 'aws-app-runner'),
        ('aws_lightsail_', 'aws-lightsail'),
        ('aws_elastic_beanstalk_', 'aws-beanstalk'),
        ('aws_autoscaling_', 'aws-auto-scaling-group'),
    )
    for pref, target in prefix_map:
        if rt.startswith(pref):
            return target
    return None


def lookup_cfn_zone(cfn_type: str, props: dict | None = None) -> str | None:
    """Return canonical AWS `cloudzone` kind if `cfn_type` represents a container boundary."""
    ct = str(cfn_type or '').strip().lower()
    props = props or {}
    if ct == 'aws::ec2::vpc':
        return 'aws-vpc'
    if ct == 'aws::ec2::subnet':
        pub = props.get('MapPublicIpOnLaunch')
        if pub is True or str(pub).strip().lower() == 'true':
            return 'aws-subnet-public'
        return 'aws-subnet-private'
    return None


def lookup_cfn_preset(cfn_type: str, props: dict | None = None) -> str | None:
    """Map an AWS CloudFormation / SAM resource type + properties to a canonical preset key."""
    ct = str(cfn_type or '').strip().lower()
    if not ct.startswith('aws::'):
        return None
    props = props or {}
    if ct == 'aws::elasticloadbalancingv2::loadbalancer':
        if str(props.get('Type') or '').strip().lower() == 'network':
            return 'aws-nlb'
        return 'aws-alb'
    if ct == 'aws::rds::dbinstance':
        eng = str(props.get('Engine') or '').strip().lower()
        if 'aurora' in eng:
            return 'aws-aurora'
        return 'aws-rds'
    if ct in _CFN_EXACT_TO_PRESET:
        return _CFN_EXACT_TO_PRESET[ct]

    ns_map: tuple[tuple[str, str], ...] = (
        ('aws::lambda::', 'aws-lambda'),
        ('aws::serverless::function', 'aws-lambda'),
        ('aws::serverless::api', 'aws-apigateway'),
        ('aws::serverless::httpapi', 'aws-apigateway'),
        ('aws::serverless::simpletable', 'aws-dynamodb'),
        ('aws::serverless::statemachine', 'aws-stepfunctions'),
        ('aws::apigateway::', 'aws-apigateway'),
        ('aws::apigatewayv2::', 'aws-apigateway'),
        ('aws::ecs::', 'aws-ecs'),
        ('aws::eks::', 'aws-eks'),
        ('aws::dynamodb::', 'aws-dynamodb'),
        ('aws::sqs::', 'aws-sqs'),
        ('aws::sns::', 'aws-sns'),
        ('aws::s3::', 'aws-s3'),
        ('aws::cloudfront::originaccess', 'aws-origin-access-control'),
        ('aws::cloudfront::', 'aws-cloudfront'),
        ('aws::elasticache::', 'aws-elasticache'),
        ('aws::memorydb::', 'aws-memorydb'),
        ('aws::route53::', 'aws-route53'),
        ('aws::waf', 'aws-waf'),
        ('aws::kinesisfirehose::', 'aws-firehose'),
        ('aws::kinesis::', 'aws-kinesis'),
        ('aws::logs::', 'aws-cloudwatch-logs'),
        ('aws::cloudwatch::alarm', 'aws-cloudwatch-alarm'),
        ('aws::cloudwatch::compositealarm', 'aws-cloudwatch-alarm'),
        ('aws::cloudwatch::', 'aws-cloudwatch'),
        ('aws::events::', 'aws-eventbridge'),
        ('aws::scheduler::', 'aws-eventbridge'),
        ('aws::stepfunctions::', 'aws-stepfunctions'),
        ('aws::secretsmanager::', 'aws-secretsmanager'),
        ('aws::kms::', 'aws-kms'),
        ('aws::cognito::', 'aws-cognito'),
        ('aws::iam::', 'aws-iam'),
        ('aws::sso::', 'aws-identity-center'),
        ('aws::organizations::', 'aws-organizations'),
        ('aws::certificatemanager::', 'aws-acm'),
        ('aws::opensearch', 'aws-opensearch'),
        ('aws::elasticsearch::', 'aws-opensearch'),
        ('aws::redshift', 'aws-redshift'),
        ('aws::ecr::', 'aws-ecr'),
        ('aws::bedrock::guardrail', 'aws-bedrock-guardrail'),
        ('aws::bedrock::', 'aws-bedrock'),
        ('aws::sagemaker::', 'aws-sagemaker'),
        ('aws::athena::', 'aws-athena'),
        ('aws::glue::', 'aws-glue'),
        ('aws::msk::', 'aws-msk'),
        ('aws::emr', 'aws-emr'),
        ('aws::lakeformation::', 'aws-lake-formation'),
        ('aws::quicksight::', 'aws-quicksight'),
        ('aws::grafana::', 'aws-managed-grafana'),
        ('aws::efs::', 'aws-efs'),
        ('aws::fsx::', 'aws-fsx'),
        ('aws::glacier::', 'aws-glacier'),
        ('aws::backup::', 'aws-backup'),
        ('aws::transfer::', 'aws-transfer-family'),
        ('aws::docdb::', 'aws-documentdb'),
        ('aws::neptune::', 'aws-neptune'),
        ('aws::timestream::', 'aws-timestream'),
        ('aws::dms::', 'aws-dms'),
        ('aws::appsync::', 'aws-appsync'),
        ('aws::amazonmq::', 'aws-mq'),
        ('aws::ses::', 'aws-ses'),
        ('aws::iot::', 'aws-iot-core'),
        ('aws::directconnect::', 'aws-directconnect'),
        ('aws::vpclattice::', 'aws-vpc-lattice'),
        ('aws::globalaccelerator::', 'aws-global-accelerator'),
        ('aws::networkfirewall::', 'aws-network-firewall'),
        ('aws::guardduty::', 'aws-guardduty'),
        ('aws::securityhub::', 'aws-security-hub'),
        ('aws::inspector', 'aws-inspector'),
        ('aws::macie::', 'aws-macie'),
        ('aws::shield::', 'aws-shield'),
        ('aws::cloudtrail::', 'aws-cloudtrail'),
        ('aws::config::', 'aws-config'),
        ('aws::ssm::parameter', 'aws-ssm-parameter'),
        ('aws::ssm::', 'aws-ssm'),
        ('aws::xray::', 'aws-xray'),
        ('aws::codepipeline::', 'aws-codepipeline'),
        ('aws::codebuild::', 'aws-codebuild'),
        ('aws::codedeploy::', 'aws-codedeploy'),
        ('aws::codecommit::', 'aws-codecommit'),
        ('aws::cloudformation::', 'aws-cloudformation'),
        ('aws::appconfig::', 'aws-appconfig'),
        ('aws::amplify::', 'aws-amplify'),
        ('aws::batch::', 'aws-batch'),
        ('aws::apprunner::', 'aws-app-runner'),
        ('aws::lightsail::', 'aws-lightsail'),
        ('aws::elasticbeanstalk::', 'aws-beanstalk'),
        ('aws::autoscaling::', 'aws-auto-scaling-group'),
    )
    for pref, target in ns_map:
        if ct.startswith(pref):
            return target
    return None


def _slug_to_preset_from_entry_id(entry_id: str) -> str | None:
    """Resolve `prompt2aws` `p2a_entry_id` (e.g. `service:storage:amazon-simple-storage-service`) to `aws-*`."""
    raw = str(entry_id or '').strip().lower()
    if ':' not in raw:
        return None
    slug = raw.rsplit(':', 1)[-1]
    slug_overrides = {
        'amazon-simple-storage-service': 'aws-s3',
        'amazon-simple-queue-service': 'aws-sqs',
        'amazon-simple-notification-service': 'aws-sns',
        'amazon-simple-email-service': 'aws-ses',
        'amazon-elastic-container-service': 'aws-ecs',
        'amazon-elastic-kubernetes-service': 'aws-eks',
        'amazon-elastic-container-registry': 'aws-ecr',
        'amazon-elastic-container-registry-image': 'aws-ecr',
        'amazon-elastic-block-store': 'aws-ebs',
        'amazon-opensearch-service': 'aws-opensearch',
        'amazon-kinesis-data-firehose': 'aws-firehose',
        'amazon-ec2-auto-scaling': 'aws-auto-scaling-group',
        'amazon-virtual-private-cloud': 'aws-vpc',
        'amazon-vpc-endpoints': 'aws-vpc-endpoint',
        'amazon-vpc-internet-gateway': 'aws-internet-gateway',
        'amazon-vpc-nat-gateway': 'aws-nat-gateway',
        'amazon-vpc-lattice': 'aws-vpc-lattice',
        'aws-identity-and-access-management': 'aws-iam',
        'aws-iam-identity-center': 'aws-identity-center',
        'aws-key-management-service': 'aws-kms',
        'aws-certificate-manager': 'aws-acm',
        'aws-database-migration-service': 'aws-dms',
        'aws-systems-manager': 'aws-ssm',
        'elastic-load-balancing': 'aws-alb',
        'elastic-load-balancing-application-load-balancer': 'aws-alb',
        'elastic-load-balancing-network-load-balancer': 'aws-nlb',
        'origin-access-control': 'aws-origin-access-control',
        'bedrock-guardrail': 'aws-bedrock-guardrail',
        'cloudwatch-logs': 'aws-cloudwatch-logs',
        'cloudwatch-alarm': 'aws-cloudwatch-alarm',
        'ssm-parameter': 'aws-ssm-parameter',
    }
    if slug in slug_overrides:
        return slug_overrides[slug]
    stripped = re.sub(r'^(?:amazon|aws)-', '', slug)
    return normalize_aws_preset(f'aws-{stripped}') or normalize_aws_preset(stripped)


def lookup_drawio_aws(style: dict[str, str] | str, value: str = '') -> tuple[str, str] | None:
    """Inspect a Draw.io cell's style & label; return `('zone', zone_key)` or `('node', preset_key)`."""
    if isinstance(style, str):
        smap: dict[str, str] = {}
        for part in style.split(';'):
            if '=' in part:
                k, v = part.split('=', 1)
                smap[k.strip().lower()] = v.strip()
            elif part.strip():
                smap[part.strip().lower()] = '1'
    else:
        smap = {str(k).strip().lower(): str(v).strip() for k, v in (style or {}).items()}

    # 1. Explicit `prompt2aws` round-trip markers (`p2a_kind`, `p2a_entry_id`)
    p2a_kind = smap.get('p2a_kind', '').lower()
    if p2a_kind:
        for marker, zkey in _DRAWIO_GROUP_TO_ZONE:
            if p2a_kind == marker:
                return ('zone', zkey)
    p2a_entry = smap.get('p2a_entry_id', '')
    if p2a_entry:
        hit = _slug_to_preset_from_entry_id(p2a_entry)
        if hit:
            return ('node', hit)

    shape = smap.get('shape', '').lower()
    res_icon = smap.get('resicon', '').lower()
    gr_icon = smap.get('gricon', '').lower()
    val_low = str(value or '').lower()

    # 2. `mxgraph.aws4.group*` / `grIcon=mxgraph.aws4.group_*` containers
    if 'mxgraph.aws4.group' in shape or 'mxgraph.aws4.group_' in gr_icon:
        hay = f'{gr_icon} {shape} {val_low}'
        if 'subnet' in hay:
            if 'public' in hay:
                return ('zone', 'aws-subnet-public')
            if 'isolated' in hay:
                return ('zone', 'aws-subnet-isolated')
            return ('zone', 'aws-subnet-private')
        for marker, zkey in _DRAWIO_GROUP_TO_ZONE:
            if marker in hay:
                return ('zone', zkey)
        return ('zone', 'aws-vpc')

    # 3. `mxgraph.aws4.*` / `mxgraph.aws3.*` service & resource icons
    candidates: list[str] = []
    for raw_tok in (res_icon, shape):
        for prefix in ('mxgraph.aws4.', 'mxgraph.aws3.'):
            if prefix in raw_tok:
                suf = raw_tok.split(prefix, 1)[1].split(';')[0].strip()
                if suf and suf not in ('resourceicon', 'producticon'):
                    candidates.append(suf)

    for cand in candidates:
        if cand in _DRAWIO_SHAPE_TO_PRESET:
            return ('node', _DRAWIO_SHAPE_TO_PRESET[cand])
        norm_cand = cand.replace('_', '-')
        hit = normalize_aws_preset(f'aws-{norm_cand}') or normalize_aws_preset(norm_cand)
        if hit:
            return ('node', hit)
        # Strip trailing version digits (`certificate_manager_3` -> `certificate_manager`)
        base_cand = re.sub(r'_?\d+$', '', cand)
        if base_cand in _DRAWIO_SHAPE_TO_PRESET:
            return ('node', _DRAWIO_SHAPE_TO_PRESET[base_cand])
    return None


# ───────────────────────── Three-Layer AWS Diagram Validator ─────────────────────────
def _flatten_elements(spec_or_elements: dict | list | None) -> list[dict]:
    if isinstance(spec_or_elements, dict):
        raw_els = spec_or_elements.get('elements') or []
    elif isinstance(spec_or_elements, list):
        raw_els = spec_or_elements
    else:
        return []
    out: list[dict] = []

    def _walk(items):
        for el in items or []:
            if not isinstance(el, dict):
                continue
            if el.get('t') in ('group', 'row', 'col') and isinstance(el.get('elements'), list):
                _walk(el['elements'])
            else:
                out.append(el)

    _walk(raw_els)
    return out


def _resolve_raw_zone(el: dict) -> str | None:
    t = el.get('t')
    if t not in ('frame', 'cloudzone'):
        return None
    z = el.get('zone')
    if z:
        return str(z).strip().lower()
    if t == 'cloudzone':
        prov = str(el.get('provider') or 'aws').strip().lower()
        if prov == 'aws':
            return 'aws-vpc'
    return None


def is_aws_active_spec(spec_or_elements: dict | list | None) -> bool:
    """Return True when a spec uses at least 1 `aws-*` zone or >= 2 unambiguous AWS service presets."""
    items = _flatten_elements(spec_or_elements)
    aws_nodes = 0
    for el in items:
        rz = _resolve_raw_zone(el)
        if rz and rz in _AWS_STRICT_ZONES:
            return True
        p = normalize_aws_preset(el.get('preset') or el.get('service'))
        if p:
            aws_nodes += 1
            if aws_nodes >= 2:
                return True
    return False


_EXTERNAL_NODE_TYPES = frozenset({'actor', 'person', 'window'})
_FILTER_RE = re.compile(r'\b(metric\s*filter|subscription\s*filter|log\s*filter)\b', re.I)
_IAM_ACTION_RE = re.compile(r'\b([a-z][a-z0-9-]{1,23}):([A-Z][A-Za-z0-9]{2,})\b')
_IAM_NON_ACTIONS = frozenset({'http', 'https', 'arn', 'sha256', 'tls', 'ssl', 'tcp', 'udp', 'grpc'})
_ORCHESTRATOR_RE = re.compile(r'\b(orchestrator|collector|remediator|investigator|triage\s+agent|incident\s+agent)\b', re.I)
_READ_HINT_RE = re.compile(r'\b(read|get|fetch|query|pull|describe|list|filterlogevents|select|scan|inspect|evidence)\b', re.I)
_WRITE_HINT_RE = re.compile(r'\b(write|put|post|push|publish|emit|audit|commit|pr|branch|update|create|send)\b', re.I)
_HA_TITLE_RE = re.compile(r'\b(ha|high[-\s]*availability|multi[-\s]*az|production|prod)\b', re.I)


def _is_external_element(el: dict, aws_preset: str | None) -> bool:
    if aws_preset:
        return False
    t = str(el.get('t') or '')
    if t in _EXTERNAL_NODE_TYPES:
        return True
    pre = str(el.get('preset') or '').strip().lower()
    if pre in ('user', 'users', 'browser', 'mobile', 'cli', 'terminal', 'laptop', 'desktop', 'tablet',
               'external', 'github', 'gitlab', 'slack', 'stripe', 'twilio', 'datadog', 'openai'):
        return True
    if t == 'cloud' and str(el.get('kind') or '').lower() in ('external', 'saas', ''):
        return True
    return False


def _norm_edge_ref(val: Any) -> str:
    return str(val).split(':', 1)[0].split('.', 1)[0]


def _extract_spec_edges(items: list[dict]) -> list[dict[str, Any]]:
    """Normalize `arrow`, `fanout`, `fanin`, `pair`, and `trunk` elements into edge records."""
    edges: list[dict[str, Any]] = []
    for el in items:
        t = el.get('t')
        if t == 'arrow' and el.get('from') and el.get('to'):
            head = str(el.get('head') or 'arrow').lower()
            tail = str(el.get('tail') or 'none').lower()
            u, v = _norm_edge_ref(el['from']), _norm_edge_ref(el['to'])
            if head == 'none' and tail == 'arrow':
                # Reversed unidirectional arrow (`tail: "arrow", head: "none"`) flows `to -> from`
                u, v, bidir = v, u, False
            else:
                bidir = bool(el.get('both') or head == 'both' or (tail == 'arrow' and head != 'none'))
            edges.append({
                'id': el.get('id'),
                'from': u,
                'to': v,
                'text': str(el.get('text') or ''),
                'sub': str(el.get('sub') or ''),
                'edgeKind': str(el.get('edgeKind') or ''),
                'bidir': bidir,
            })
        elif t == 'pair' and el.get('from') and el.get('to'):
            u, v = _norm_edge_ref(el['from']), _norm_edge_ref(el['to'])
            txt = ' '.join(str(el.get(k) or '') for k in ('text', 'forward', 'back', 'reverse')).strip()
            edges.append({'id': el.get('id'), 'from': u, 'to': v, 'text': txt, 'sub': '', 'edgeKind': '', 'bidir': True})
        elif t == 'fanout' and el.get('from') and isinstance(el.get('to'), list):
            u = _norm_edge_ref(el['from'])
            for tgt in el['to']:
                v = _norm_edge_ref(tgt.get('id') if isinstance(tgt, dict) else tgt)
                lbl = str(tgt.get('text') or el.get('text') or '') if isinstance(tgt, dict) else str(el.get('text') or '')
                edges.append({'id': el.get('id'), 'from': u, 'to': v, 'text': lbl, 'sub': '', 'edgeKind': str(el.get('edgeKind') or ''), 'bidir': False})
        elif t == 'fanin' and el.get('to') and isinstance(el.get('from'), list):
            v = _norm_edge_ref(el['to'])
            for src in el['from']:
                u = _norm_edge_ref(src.get('id') if isinstance(src, dict) else src)
                lbl = str(src.get('text') or el.get('text') or '') if isinstance(src, dict) else str(el.get('text') or '')
                edges.append({'id': el.get('id'), 'from': u, 'to': v, 'text': lbl, 'sub': '', 'edgeKind': str(el.get('edgeKind') or ''), 'bidir': False})
        elif t == 'trunk' and isinstance(el.get('from'), list) and isinstance(el.get('to'), list):
            lbl = str(el.get('text') or '')
            ek = str(el.get('edgeKind') or '')
            srcs = [_norm_edge_ref(s.get('id') if isinstance(s, dict) else s) for s in el['from']]
            tgts = [_norm_edge_ref(g.get('id') if isinstance(g, dict) else g) for g in el['to']]
            for u in srcs:
                for v in tgts:
                    if u and v and u != v:
                        edges.append({'id': el.get('id'), 'from': u, 'to': v, 'text': lbl, 'sub': '', 'edgeKind': ek, 'bidir': False})
    return edges


def lint_aws_spec(
    spec_or_elements: dict | list | None,
    *,
    include_wa: bool = False,
    title: str | None = None,
) -> list[AwsFinding]:
    """Run Layer A + B (and optional Layer C Well-Architected) semantic AWS checks."""
    if isinstance(spec_or_elements, dict):
        if spec_or_elements.get('awsLint') is False:
            return []
        if title is None:
            hdr = spec_or_elements.get('header')
            title = str(
                spec_or_elements.get('title')
                or (hdr.get('title') if isinstance(hdr, dict) else hdr)
                or ''
            )
    items = _flatten_elements(spec_or_elements)
    if not items:
        return []

    raw_zones_present = any((_resolve_raw_zone(e) in _AWS_STRICT_ZONES) for e in items)
    if not include_wa and not is_aws_active_spec(items):
        return []

    # 1. Index elements, containers, and parent-child containment (`contains`)
    by_id: dict[str, dict] = {}
    containers: dict[str, dict] = {}
    raw_parent_of: dict[str, str] = {}

    for el in items:
        eid = el.get('id')
        if isinstance(eid, str) and eid:
            by_id[eid] = el
            if el.get('t') in ('frame', 'cloudzone') and isinstance(el.get('contains'), list):
                containers[eid] = el

    # Build direct parent map (innermost container wins when nested containers list transitive children,
    # or explicit child-container -> parent-container chains)
    container_members: dict[str, set[str]] = {
        cid: {str(x) for x in (c.get('contains') or []) if isinstance(x, str)}
        for cid, c in containers.items()
    }
    for cid, mems in container_members.items():
        for mid in mems:
            if mid == cid:
                continue
            prev = raw_parent_of.get(mid)
            if prev is None:
                raw_parent_of[mid] = cid
            elif prev in container_members.get(cid, set()):
                # `cid` wraps `prev`, so `prev` is more specific (innermost) -> keep `prev`
                pass
            elif cid in container_members.get(prev, set()):
                # `prev` wraps `cid`, so `cid` is more specific -> prefer `cid`
                raw_parent_of[mid] = cid

    in_aws_ctx = raw_zones_present or include_wa
    container_zone: dict[str, str | None] = {
        cid: normalize_aws_zone(_resolve_raw_zone(c), in_aws_context=in_aws_ctx)
        for cid, c in containers.items()
    }

    ancestors_cache: dict[str, list[tuple[str, str]]] = {}

    def _ancestors_of(eid: str) -> list[tuple[str, str]]:
        """Return cached `[(container_id, zone_kind), ...]` from innermost semantic ancestor to root."""
        cached = ancestors_cache.get(eid)
        if cached is not None:
            return cached
        out_anc: list[tuple[str, str]] = []
        seen: set[str] = {eid}
        cur = raw_parent_of.get(eid)
        while cur and cur not in seen:
            seen.add(cur)
            zk = container_zone.get(cur)
            if zk is not None:
                out_anc.append((cur, zk))
            cur = raw_parent_of.get(cur)
        ancestors_cache[eid] = out_anc
        return out_anc

    def _effective_parent_zone(eid: str) -> tuple[str, str | None]:
        """Return nearest semantic AWS container `(zone_kind, container_id)`."""
        anc = _ancestors_of(eid)
        return (anc[0][1], anc[0][0]) if anc else ('root', None)

    def _enclosing_of_kinds(eid: str, kinds: set[str] | frozenset[str]) -> tuple[str, str] | None:
        for cid, zk in _ancestors_of(eid):
            if zk in kinds:
                return cid, zk
        return None

    # Resolve AWS presets on nodes
    node_aws_preset: dict[str, str] = {}
    for eid, el in by_id.items():
        if eid in containers:
            continue
        anc_zones = {zk for _, zk in _ancestors_of(eid)}
        node_in_aws = bool(anc_zones & _AWS_STRICT_ZONES) or in_aws_ctx
        ap = normalize_aws_preset(el.get('preset') or el.get('service'), in_aws_context=node_in_aws)
        if ap:
            node_aws_preset[eid] = ap

    if not node_aws_preset and not any(v in _AWS_STRICT_ZONES for v in container_zone.values()):
        return []

    findings: list[AwsFinding] = []
    has_any_vpc_or_subnet = any(
        zk in _VPC_INNER_ZONES for zk in container_zone.values() if zk is not None
    )
    outer_cloud_or_acct = [
        (cid, zk) for cid, zk in container_zone.items()
        if zk in ('aws-cloud', 'aws-account')
        and _enclosing_of_kinds(cid, {'aws-region'}) is None
    ]
    top_aws_boundaries = [
        (cid, zk) for cid, zk in container_zone.items()
        if zk in ('aws-cloud', 'aws-account', 'aws-region')
    ]
    edges = _extract_spec_edges(items)

    # Precompute incident & directed edge indexes once (`O(V + E)`) for all Layer A/B/C checks
    neighbors_of: dict[str, set[str]] = {}
    incident_count: dict[str, int] = {}
    out_edges_by_src: dict[str, list[dict[str, Any]]] = {}
    in_edges_by_dst: dict[str, list[dict[str, Any]]] = {}
    for ed in edges:
        u, v = ed['from'], ed['to']
        neighbors_of.setdefault(u, set()).add(v)
        neighbors_of.setdefault(v, set()).add(u)
        incident_count[u] = incident_count.get(u, 0) + 1
        incident_count[v] = incident_count.get(v, 0) + 1
        out_edges_by_src.setdefault(u, []).append(ed)
        in_edges_by_dst.setdefault(v, []).append(ed)

    # ══════════════════ LAYER A: Container Hierarchy & Node Scope ══════════════════
    for cid, zk in container_zone.items():
        if zk is None:
            continue
        allowed_p = AWS_CONTAINER_ALLOWED_PARENTS.get(zk)
        if not allowed_p:
            continue
        eff_p, p_cid = _effective_parent_zone(cid)
        if eff_p not in allowed_p:
            findings.append(AwsFinding(
                code='AWS_INVALID_CONTAINER_HIERARCHY',
                element_id=cid,
                target_id=p_cid,
                message=(
                    f"AWS zone '{cid}' (zone='{zk}') cannot be nested inside '{eff_p}'; "
                    f"allowed parents: {', '.join(allowed_p)}"
                ),
            ))

    # External / actor nodes placed inside AWS VPC / Subnet / Region boundaries
    for eid, el in by_id.items():
        if eid in containers:
            continue
        if _is_external_element(el, node_aws_preset.get(eid)):
            hit = _enclosing_of_kinds(eid, _AWS_STRICT_ZONES)
            if hit is not None:
                b_cid, b_zk = hit
                findings.append(AwsFinding(
                    code='AWS_EXTERNAL_INSIDE_BOUNDARY',
                    element_id=eid,
                    target_id=b_cid,
                    message=(
                        f"external/client node '{eid}' sits inside AWS boundary '{b_cid}' ({b_zk}); "
                        f"place external callers and third-party SaaS outside AWS boundaries"
                    ),
                ))

    # AWS service placement & public-DB check
    public_db_reported: set[str] = set()
    for eid, ap in node_aws_preset.items():
        rule = AWS_SERVICE_RULES.get(ap)
        if not rule:
            continue
        eff_p, p_cid = _effective_parent_zone(eid)
        tags = rule['tags']
        scope = rule['scope']

        # Public database check (Layer B priority over generic scope message)
        pub_sub_hit = _enclosing_of_kinds(eid, {'aws-subnet-public'}) if 'database' in tags else None
        if pub_sub_hit is not None:
            sub_cid, _ = pub_sub_hit
            public_db_reported.add(eid)
            findings.append(AwsFinding(
                code='AWS_PUBLIC_DATABASE',
                element_id=eid,
                target_id=sub_cid,
                message=(
                    f"database/cache '{eid}' ({ap}) is placed inside public subnet '{sub_cid}'; "
                    f"move stateful stores to 'aws-subnet-private' or 'aws-subnet-isolated' (or 'aws-region' for DynamoDB)"
                ),
            ))
            if ap not in ('aws-dynamodb', 'aws-timestream'):
                continue

        # 1. Hard-forbidden parent zone (e.g. S3/DynamoDB/SQS/APIGW/CloudFront inside a subnet)
        if eff_p in rule['forbidden_parents']:
            hint = (
                "move it to 'aws-region' (or model an 'aws-vpc-endpoint' inside the subnet)"
                if scope == 'regional'
                else "move it to 'aws-cloud'/'aws-account' (outside VPC/subnets)"
            )
            findings.append(AwsFinding(
                code='AWS_INVALID_SCOPE',
                element_id=eid,
                target_id=p_cid,
                message=f"'{eid}' ({ap}, scope={scope}) cannot sit inside '{eff_p}': {hint}",
            ))
            continue

        # 2. Global service nested inside `aws-region`
        reg_hit = _enclosing_of_kinds(eid, {'aws-region'}) if scope == 'global' else None
        if reg_hit is not None:
            # Regional WAF attached to ALB / API Gateway / AppSync is valid inside a region
            nbr_presets = {node_aws_preset.get(n) for n in neighbors_of.get(eid, set())}
            is_regional_waf = (
                ap == 'aws-waf'
                and bool(nbr_presets & {'aws-alb', 'aws-apigateway', 'aws-appsync', 'aws-cognito'})
                and 'aws-cloudfront' not in nbr_presets
            )
            if not is_regional_waf:
                reg_cid, _ = reg_hit
                lift_to = outer_cloud_or_acct[0][0] if outer_cloud_or_acct else 'aws-cloud'
                findings.append(AwsFinding(
                    code='AWS_GLOBAL_INSIDE_REGION',
                    element_id=eid,
                    target_id=reg_cid,
                    message=(
                        f"global AWS service '{eid}' ({ap}) is nested inside region '{reg_cid}'; "
                        f"lift global edge/IAM services outside 'aws-region' (into '{lift_to}')"
                    ),
                ))
                continue

        # 3. Contextual VPC placement (e.g. regional S3/DDB/APIGW placed directly inside VPC when multi-tier boundaries exist)
        has_multi_tier_zones = bool(top_aws_boundaries) or any(
            zk in _SUBNET_ZONES for zk in container_zone.values() if zk is not None
        )
        if eff_p in rule['contextual_parents'] and (include_wa or has_multi_tier_zones):
            findings.append(AwsFinding(
                code='AWS_CONTEXTUAL_VPC_PLACEMENT',
                element_id=eid,
                target_id=p_cid,
                message=(
                    f"regional service '{eid}' ({ap}) is placed inside '{eff_p}'; "
                    f"move it to 'aws-region' unless explicitly illustrating a Private endpoint / VPC attachment"
                ),
            ))
            continue

        # 4. VPC/Subnet-scoped service left outside VPC when VPC boundaries are modeled
        if (
            scope in ('vpc', 'subnet')
            and eff_p in _OUTSIDE_VPC_ZONES
            and eff_p not in rule['allowed_parents']
            and ap != 'aws-vpc'
        ):
            if has_any_vpc_or_subnet or (include_wa and top_aws_boundaries):
                findings.append(AwsFinding(
                    code='AWS_MISSING_VPC_BOUNDARY',
                    element_id=eid,
                    target_id=p_cid,
                    message=(
                        f"{scope}-scoped service '{eid}' ({ap}) sits in '{eff_p}' outside any 'aws-vpc'; "
                        f"place it inside 'aws-vpc' / 'aws-subnet-private'"
                    ),
                ))
                continue

        # 5. Orphan regional/VPC AWS service at root while an AWS Cloud/Account/Region frame exists
        if eff_p == 'root' and top_aws_boundaries and scope != 'global' and incident_count.get(eid, 0) > 0:
            b_cid, b_zk = top_aws_boundaries[0]
            findings.append(AwsFinding(
                code='AWS_ORPHAN_NODE',
                element_id=eid,
                target_id=b_cid,
                message=(
                    f"AWS service '{eid}' ({ap}, scope={scope}) sits outside '{b_cid}' ({b_zk}); "
                    f"include it inside the appropriate AWS boundary"
                ),
            ))

    # ══════════════════ LAYER B: AWS Diagram Hygiene ══════════════════
    # B1. Private subnet outbound egress without NAT Gateway or VPC Endpoint
    vpcs_with_egress: set[str] = set()
    for eid, ap in node_aws_preset.items():
        if 'private_egress' in AWS_SERVICE_RULES.get(ap, {}).get('tags', ()):
            vpc_hit = _enclosing_of_kinds(eid, {'aws-vpc'})
            if vpc_hit:
                vpcs_with_egress.add(vpc_hit[0])

    warned_egress_vpcs: set[str] = set()
    for ed in edges:
        src_id, dst_id = ed['from'], ed['to']
        if src_id not in by_id or dst_id not in by_id:
            continue
        if _enclosing_of_kinds(src_id, {'aws-subnet-private', 'aws-subnet-isolated'}) is None:
            continue
        src_vpc = _enclosing_of_kinds(src_id, {'aws-vpc'})
        if src_vpc is None:
            continue
        vpc_id = src_vpc[0]
        if vpc_id in vpcs_with_egress or vpc_id in warned_egress_vpcs:
            continue
        dst_vpc = _enclosing_of_kinds(dst_id, {'aws-vpc'})
        if (dst_vpc is None or dst_vpc[0] != vpc_id) and dst_id != vpc_id:
            # Ignore IAM role reference or passive observability sink unless external/regional API call
            dst_ap = node_aws_preset.get(dst_id)
            if dst_ap == 'aws-iam':
                continue
            warned_egress_vpcs.add(vpc_id)
            findings.append(AwsFinding(
                code='AWS_MISSING_NAT_OR_ENDPOINT',
                element_id=src_id,
                target_id=dst_id,
                message=(
                    f"private subnet node '{src_id}' in VPC '{vpc_id}' sends outbound traffic to '{dst_id}' "
                    f"without an 'aws-nat-gateway' or 'aws-vpc-endpoint' in the VPC"
                ),
            ))

    # B2. CloudWatch Logs -> CloudWatch Alarm without metric/subscription/log filter
    for ed in edges:
        u, v = ed['from'], ed['to']
        u_ap, v_ap = node_aws_preset.get(u), node_aws_preset.get(v)
        u_tags = AWS_SERVICE_RULES.get(u_ap or '', {}).get('tags', frozenset())
        v_tags = AWS_SERVICE_RULES.get(v_ap or '', {}).get('tags', frozenset())
        is_logs_to_alarm = ('log_group' in u_tags and 'cw_alarm' in v_tags) or (
            ed['bidir'] and 'log_group' in v_tags and 'cw_alarm' in u_tags
        )
        if is_logs_to_alarm:
            hay = f"{ed['text']} {ed['sub']} {by_id.get(u, {}).get('sub', '')} {by_id.get(v, {}).get('sub', '')}"
            if not _FILTER_RE.search(hay):
                findings.append(AwsFinding(
                    code='AWS_CW_LOGS_ALARM_NO_FILTER',
                    element_id=u,
                    target_id=v,
                    message=(
                        f"edge '{u} -> {v}' connects CloudWatch Logs to CloudWatch Alarm without mentioning a "
                        f"'metric filter' / 'subscription filter'; draw parallel Compute -> Logs and Compute -> Alarm "
                        f"for native metrics, or label the filter explicitly"
                    ),
                ))

    # B3. IAM diagram hygiene (plural vs singular role labels, IAM wired straight to target service)
    compute_ids = {
        eid for eid, ap in node_aws_preset.items()
        if 'compute_caller' in AWS_SERVICE_RULES.get(ap, {}).get('tags', frozenset())
    }
    iam_ids = [
        eid for eid, ap in node_aws_preset.items()
        if 'iam' in AWS_SERVICE_RULES.get(ap, {}).get('tags', frozenset())
    ]
    for iam_id in iam_ids:
        iam_el = by_id[iam_id]
        lbl = f"{iam_el.get('text') or ''} {iam_el.get('sub') or ''}".lower()
        touched_compute = neighbors_of.get(iam_id, set()) & compute_ids
        is_plural = bool(re.search(r'\b(roles|policies)\b', lbl))
        is_singular = not is_plural and bool(re.search(r'\b(role|policy)\b', lbl))
        if len(compute_ids) >= 2 and is_plural and len(touched_compute) == 1:
            only_c = next(iter(touched_compute))
            findings.append(AwsFinding(
                code='AWS_PLURAL_IAM_SINGLE_TARGET',
                element_id=iam_id,
                target_id=only_c,
                message=(
                    f"IAM node '{iam_id}' uses a plural label ('Roles') yet connects to only 1 compute node "
                    f"('{only_c}') out of {len(compute_ids)}; wire all workloads sharing these roles or split into "
                    f"least-privilege per-service roles"
                ),
            ))
        elif len(compute_ids) >= 2 and is_singular and len(touched_compute) >= 2:
            findings.append(AwsFinding(
                code='AWS_SINGULAR_IAM_MULTI_COMPUTE',
                element_id=iam_id,
                message=(
                    f"IAM node '{iam_id}' uses a singular role label while attached to {len(touched_compute)} "
                    f"distinct compute workloads; use per-workload least-privilege roles or rename to plural 'IAM Roles'"
                ),
            ))

    for ed in edges:
        u, v = ed['from'], ed['to']
        for iam_side, other_side in ((u, v), (v, u)):
            if iam_side not in iam_ids:
                continue
            other_ap = node_aws_preset.get(other_side)
            other_tags = AWS_SERVICE_RULES.get(other_ap or '', {}).get('tags', frozenset())
            if 'downstream_iam_target' in other_tags and 'compute_caller' not in other_tags:
                findings.append(AwsFinding(
                    code='AWS_IAM_DIRECT_TO_TARGET',
                    element_id=iam_side,
                    target_id=other_side,
                    message=(
                        f"IAM node '{iam_side}' connects directly to target resource '{other_side}' ({other_ap}); "
                        f"attach IAM Role to the compute principal and put SDK/API calls (or IAM actions) on Compute -> Target"
                    ),
                ))
                break

    # B4. Mixed external container (inbound-only entry trigger grouped together with outbound-only sink)
    direct_kids_by_container: dict[str, list[str]] = {}
    for eid, pid in raw_parent_of.items():
        if eid not in containers:
            direct_kids_by_container.setdefault(pid, []).append(eid)

    for cid in containers:
        zk = container_zone.get(cid)
        if zk in _AWS_STRICT_ZONES:
            continue
        direct_kids = direct_kids_by_container.get(cid, [])
        if len(direct_kids) < 2:
            continue
        if any(kid in node_aws_preset for kid in direct_kids):
            continue
        inbound_triggers: list[str] = []
        outbound_sinks: list[str] = []
        for kid in direct_kids:
            k_out = out_edges_by_src.get(kid, ())
            k_in = in_edges_by_dst.get(kid, ())
            has_out_to_aws = any((not ed['bidir'] and ed['to'] in node_aws_preset) for ed in k_out)
            has_in_from_aws = any((not ed['bidir'] and ed['from'] in node_aws_preset) for ed in k_in)
            has_bidir = any(
                (ed['bidir'] and ed['to'] in node_aws_preset) for ed in k_out
            ) or any(
                (ed['bidir'] and ed['from'] in node_aws_preset) for ed in k_in
            )
            if has_out_to_aws and not has_in_from_aws and not has_bidir:
                inbound_triggers.append(kid)
            elif has_in_from_aws and not has_out_to_aws and not has_bidir:
                outbound_sinks.append(kid)
        if inbound_triggers and outbound_sinks:
            findings.append(AwsFinding(
                code='AWS_MIXED_EXTERNAL_CONTAINER',
                element_id=cid,
                message=(
                    f"external group '{cid}' mixes entry triggers ({', '.join(inbound_triggers)}) with "
                    f"downstream sinks ({', '.join(outbound_sinks)}); keep left-hand callers separate from right-hand sinks"
                ),
            ))

    # B5. Orchestrator / Incident Agent write-only without evidence-read edge
    for eid, el in by_id.items():
        if eid in containers:
            continue
        lbl_full = f"{el.get('text') or ''} {el.get('sub') or ''}"
        if not _ORCHESTRATOR_RE.search(lbl_full):
            continue
        e_out = out_edges_by_src.get(eid, ())
        e_in = in_edges_by_dst.get(eid, ())
        out_edges = list(e_out) + [ed for ed in e_in if ed['bidir']]
        in_edges = list(e_in) + [ed for ed in e_out if ed['bidir']]
        if not out_edges:
            continue
        has_bidir = any(ed['bidir'] for ed in out_edges)
        all_labels = ' '.join(f"{ed['text']} {ed['sub']}" for ed in (out_edges + in_edges))
        if not has_bidir and _WRITE_HINT_RE.search(all_labels) and not _READ_HINT_RE.search(all_labels):
            findings.append(AwsFinding(
                code='AWS_ORCHESTRATOR_MISSING_EVIDENCE_READ',
                element_id=eid,
                message=(
                    f"orchestrator/agent '{eid}' only shows write/output edges without an evidence-read edge; "
                    f"include read/query flows (or a bidirectional arrow) for logs/repo/context inputs"
                ),
            ))

    if not include_wa:
        return findings

    # ══════════════════ LAYER C: Well-Architected Advisory (--aws-check) ══════════════════
    all_presets = set(node_aws_preset.values())
    all_tags = frozenset(
        tag for ap in all_presets for tag in AWS_SERVICE_RULES.get(ap, {}).get('tags', ())
    )

    # C1. CloudFront without WAF & CloudFront -> S3 without OAC
    for eid, ap in node_aws_preset.items():
        if ap != 'aws-cloudfront':
            continue
        nbrs = neighbors_of.get(eid, set())
        nbr_aps = {node_aws_preset.get(n) for n in nbrs}
        el_txt = f"{by_id[eid].get('text') or ''} {by_id[eid].get('sub') or ''}".lower()
        if not (nbr_aps & {'aws-waf', 'aws-shield'}) and 'waf' not in el_txt:
            findings.append(AwsFinding(
                code='AWS_WA_CLOUDFRONT_NO_WAF',
                element_id=eid,
                message=f"[Well-Architected · Security] CloudFront '{eid}' has no attached 'aws-waf' WebACL",
            ))
        cf_out = out_edges_by_src.get(eid, ())
        s3_edges_by_tgt: dict[str, list[str]] = {}
        for ed in cf_out:
            if node_aws_preset.get(ed['to']) == 'aws-s3':
                s3_edges_by_tgt.setdefault(ed['to'], []).append(f"{ed['text']} {ed['sub']}")
        for s3_id, edge_txts in s3_edges_by_tgt.items():
            edge_hay = ' '.join(edge_txts).lower()
            s3_txt = f"{by_id[s3_id].get('text') or ''} {by_id[s3_id].get('sub') or ''}".lower()
            if 'aws-origin-access-control' not in all_presets and 'oac' not in edge_hay and 'oac' not in s3_txt and 'oai' not in edge_hay:
                findings.append(AwsFinding(
                    code='AWS_WA_CLOUDFRONT_NO_OAC',
                    element_id=eid,
                    target_id=s3_id,
                    message=(
                        f"[Well-Architected · Security] CloudFront '{eid}' -> S3 '{s3_id}' does not mention "
                        f"Origin Access Control (OAC) to keep the S3 bucket private"
                    ),
                ))

    # C2. External caller directly hitting public API Gateway / ALB / AppSync without WAF or CloudFront
    for ed in edges:
        u, v = ed['from'], ed['to']
        if u not in by_id or v not in by_id:
            continue
        if not _is_external_element(by_id[u], node_aws_preset.get(u)):
            continue
        v_ap = node_aws_preset.get(v)
        if v_ap in ('aws-apigateway', 'aws-alb', 'aws-elb', 'aws-appsync'):
            v_nbrs = {node_aws_preset.get(n) for n in neighbors_of.get(v, set())}
            v_txt = f"{by_id[v].get('text') or ''} {by_id[v].get('sub') or ''}".lower()
            if not (v_nbrs & {'aws-waf', 'aws-shield', 'aws-cloudfront'}) and 'waf' not in v_txt:
                findings.append(AwsFinding(
                    code='AWS_WA_EDGE_NO_WAF',
                    element_id=v,
                    message=(
                        f"[Well-Architected · Security] internet-facing '{v}' ({v_ap}) receives direct external "
                        f"traffic from '{u}' without 'aws-waf' or 'aws-cloudfront' protection"
                    ),
                ))

    # C3. Direct external/actor/CDN edge straight into a Database
    for ed in edges:
        u, v = ed['from'], ed['to']
        if u not in by_id or v not in by_id:
            continue
        v_ap = node_aws_preset.get(v)
        v_tags = AWS_SERVICE_RULES.get(v_ap or '', {}).get('tags', frozenset())
        u_ap = node_aws_preset.get(u)
        if 'database' in v_tags and (_is_external_element(by_id[u], u_ap) or u_ap in ('aws-cloudfront', 'aws-route53')):
            findings.append(AwsFinding(
                code='AWS_WA_PUBLIC_INGRESS_TO_DB',
                element_id=u,
                target_id=v,
                message=(
                    f"[Well-Architected · Security] '{u}' connects directly to database '{v}' ({v_ap}) "
                    f"without an API/compute tier"
                ),
            ))

    # C4. Single-AZ hint when VPC models AZs or HA title is claimed
    az_zones = [cid for cid, zk in container_zone.items() if zk == 'aws-az']
    if len(az_zones) == 1 or (
        has_any_vpc_or_subnet
        and len(az_zones) == 0
        and _HA_TITLE_RE.search(title or '')
        and any(ap in ('aws-rds', 'aws-aurora', 'aws-ecs', 'aws-eks', 'aws-ec2', 'aws-nat-gateway') for ap in all_presets)
    ):
        # Skip if Multi-AZ is explicitly noted in subtitle/text
        all_node_text = ' '.join(
            f"{el.get('text') or ''} {el.get('sub') or ''}" for el in by_id.values()
        ).lower()
        if len(az_zones) == 1 or 'multi-az' not in all_node_text:
            findings.append(AwsFinding(
                code='AWS_WA_SINGLE_AZ_HINT',
                element_id=az_zones[0] if az_zones else None,
                message=(
                    "[Well-Architected · Reliability] architecture shows a single Availability Zone without "
                    "explicit Multi-AZ redundancy; consider 2+ 'aws-az' zones for high availability"
                ),
            ))

    # C5. Async event/queue/stream trigger -> Lambda without DLQ / failure destination
    has_dlq_cue = any(
        'dlq' in f"{el.get('text') or ''} {el.get('sub') or ''}".lower()
        or 'dead-letter' in f"{el.get('text') or ''} {el.get('sub') or ''}".lower()
        or str(el.get('preset') or '').lower() == 'dlq'
        for el in by_id.values()
    ) or any(ed.get('edgeKind') == 'error' or 'dlq' in ed['text'].lower() for ed in edges)
    if not has_dlq_cue:
        for ed in edges:
            u, v = ed['from'], ed['to']
            u_ap, v_ap = node_aws_preset.get(u), node_aws_preset.get(v)
            if v_ap == 'aws-lambda' and (
                u_ap in ('aws-sns', 'aws-eventbridge', 'aws-sqs', 'aws-kinesis', 'aws-s3')
                or ed.get('edgeKind') == 'async'
            ):
                findings.append(AwsFinding(
                    code='AWS_WA_LAMBDA_NO_DLQ',
                    element_id=v,
                    message=(
                        f"[Well-Architected · Reliability] async-invoked Lambda '{v}' (from '{u}') has no "
                        f"Dead-Letter Queue (DLQ) or failure destination shown"
                    ),
                ))
                break

    # C6. Non-trivial AWS workload (>= 5 AWS nodes) without observability
    if len(node_aws_preset) >= 5 and 'observability' not in all_tags:
        findings.append(AwsFinding(
            code='AWS_WA_NO_OBSERVABILITY',
            message=(
                f"[Well-Architected · Operational Excellence] diagram has {len(node_aws_preset)} AWS services "
                f"but no observability node ('aws-cloudwatch', 'aws-cloudwatch-logs', 'aws-xray', 'aws-cloudtrail')"
            ),
        ))

    # C7. Private-subnet compute calling S3 or DynamoDB without a Gateway VPC Endpoint
    if 'aws-vpc-endpoint' not in all_presets and 'aws-privatelink' not in all_presets:
        for ed in edges:
            u, v = ed['from'], ed['to']
            if _enclosing_of_kinds(u, {'aws-subnet-private', 'aws-subnet-isolated'}) is not None:
                v_ap = node_aws_preset.get(v)
                if v_ap in ('aws-s3', 'aws-dynamodb'):
                    findings.append(AwsFinding(
                        code='AWS_WA_NO_VPC_ENDPOINT_S3_DDB',
                        element_id=u,
                        target_id=v,
                        message=(
                            f"[Well-Architected · Cost/Performance] private-subnet '{u}' accesses '{v}' ({v_ap}) "
                            f"without an 'aws-vpc-endpoint' (free Gateway Endpoint avoids NAT Gateway data charges)"
                        ),
                    ))
                    break

    return findings
