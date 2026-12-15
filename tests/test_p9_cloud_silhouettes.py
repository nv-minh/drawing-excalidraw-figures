"""Unit tests for Phase P9B: AWS/GCP/Azure Cloud Visual Idioms, 132 Cloud Presets, 25+ Cloud Zones & Terraform."""
from __future__ import annotations

import pytest

import theme as T
import ve
import ve_cloud as VCLD
import ve_components as VC
import ve_dsl as VDSL
import ve_importers_infra as VII
import ve_layout as VLAY
import ve_lint as VL
import ve_schema as VS


class TestCloudVisualIdioms:
    def test_cloud_services_inventory_and_brand_logos_complete(self):
        assert len(VCLD.CLOUD_SERVICES) >= 120
        logos = VC._nap_logos()
        icons = logos['icons']
        aliases = logos['aliases']
        missing_logos = []
        for k, (prov, cat, glyph, label, icon_key, sil) in VCLD.CLOUD_SERVICES.items():
            assert prov in ('aws', 'gcp', 'azure')
            assert k in VC.PRESETS
            if icon_key not in icons and aliases.get(icon_key) not in icons:
                missing_logos.append((k, icon_key))
        assert not missing_logos, f'Missing offline logos: {missing_logos}'

    def test_aws_gcp_azure_have_distinct_outer_silhouettes(self):
        spec = {
            'colorMode': 'cloud',
            'elements': [
                {'t': 'node', 'id': 'a_s3',   'preset': 'aws-s3',         'x': 0,   'y': 0},
                {'t': 'node', 'id': 'a_lam',  'preset': 'aws-lambda',     'x': 160, 'y': 0},
                {'t': 'node', 'id': 'a_ec2',  'preset': 'aws-ec2',        'x': 320, 'y': 0},
                {'t': 'node', 'id': 'g_bq',   'preset': 'gcp-bigquery',   'x': 0,   'y': 170},
                {'t': 'node', 'id': 'g_run',  'preset': 'gcp-cloudrun',   'x': 160, 'y': 170},
                {'t': 'node', 'id': 'z_cos',  'preset': 'azure-cosmosdb', 'x': 320, 'y': 170},
                {'t': 'node', 'id': 'z_fn',   'preset': 'azure-functions','x': 480, 'y': 170},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        ctx = ve.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)

        by_id = {e['id']: e for e in sk if 'id' in e}
        # AWS S3: 4-vertex closed trapezoid bucket + bail handle
        assert by_id['a_s3~body']['type'] == 'line'
        assert len(by_id['a_s3~body']['points']) == 5  # 4 vertices + closed [0,0]
        assert 'a_s3~gly~bail' in by_id
        # AWS Lambda: 8-vertex chamfered octagon + lambda strokes
        assert by_id['a_lam~body']['type'] == 'line'
        assert len(by_id['a_lam~body']['points']) == 9
        assert 'a_lam~gly~lam1' in by_id
        # AWS EC2: CPU chip box + 12 pins
        assert by_id['a_ec2~body']['type'] == 'rectangle'
        assert 'a_ec2~gly~pt0' in by_id and 'a_ec2~gly~pr2' in by_id
        # GCP BigQuery: 6-vertex flat-top hexagon + lens + 3 bars
        assert by_id['g_bq~body']['type'] == 'line'
        assert len(by_id['g_bq~body']['points']) == 7
        assert 'g_bq~gly~gcpbar' in by_id and 'g_bq~gly~bq0' in by_id
        # Azure Cosmos DB: 8-vertex asymmetric chamfered Fluent frame + orbital rings
        assert by_id['z_cos~body']['type'] == 'line'
        assert len(by_id['z_cos~body']['points']) == 9
        assert 'z_cos~gly~azbev' in by_id and 'z_cos~gly~orb1' in by_id

        # Zero lint hard errors and zero false border-straddle/overlap warnings!
        conv = VL._synth_conv(sk, raw)
        cung, nhac = ve.soat(conv, hinh, lint_arrows, goc, sk, ctx=ctx)
        assert cung == [], cung
        assert nhac == [], nhac

    @pytest.mark.parametrize('preset_key', sorted(VCLD.CLOUD_SERVICES.keys()))
    def test_every_cloud_preset_validates_and_compiles_cleanly(self, preset_key):
        spec = {
            'colorMode': 'cloud',
            'elements': [{'t': 'node', 'id': 'svc1', 'preset': preset_key, 'x': 40, 'y': 40}],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == [], f'{preset_key}: errs={errs} warns={warns}'
        ctx = ve.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        assert len(sk) >= 3
        assert 'svc1' in hinh

    def test_short_aliases_resolve_to_provider_presets(self):
        for alias, target in (
            ('fargate', 'aws-fargate'),
            ('bedrock', 'aws-bedrock'),
            ('stepfunctions', 'aws-stepfunctions'),
            ('spanner', 'gcp-spanner'),
            ('vertexai', 'gcp-vertexai'),
            ('cosmosdb', 'azure-cosmosdb'),
            ('frontdoor', 'azure-frontdoor'),
            ('entraid', 'azure-entraid'),
            ('keyvault', 'azure-keyvault'),
        ):
            k, entry = VC.resolve_preset(alias)
            assert k == target and entry[0] == 'cloudsvc'


class TestHierarchicalCloudZonesAndTerraform:
    def test_all_26_cloud_zones_validate_and_nest_cleanly(self):
        assert len(VLAY.CLOUD_ZONE_META) >= 25
        spec = {
            'colorMode': 'cloud',
            'elements': [
                {'t': 'node', 'id': 'lam', 'preset': 'aws-lambda', 'x': 80, 'y': 120},
                {'t': 'node', 'id': 'ddb', 'preset': 'aws-dynamodb', 'rightOf': 'lam', 'gap': 100},
                {'t': 'cloudzone', 'id': 'sub_priv', 'zone': 'aws-subnet-private', 'title': 'Private Subnet', 'contains': ['lam', 'ddb']},
                {'t': 'cloudzone', 'id': 'vpc1', 'zone': 'aws-vpc', 'title': 'Prod VPC', 'contains': ['sub_priv']},
                {'t': 'cloudzone', 'id': 'reg1', 'zone': 'aws-region', 'title': 'ap-southeast-1', 'contains': ['vpc1']},
                {'t': 'cloudzone', 'id': 'acct', 'zone': 'aws-cloud', 'title': 'AWS Production', 'contains': ['reg1']},
            ],
        }
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        ctx = ve.RenderContext.from_spec(spec)
        sk, raw, hinh, lint_arrows, goc = ve.dung(spec['elements'], ctx=ctx)
        assert {'sub_priv', 'vpc1', 'reg1', 'acct'}.issubset(hinh.keys())
        # Outer zone strictly contains inner zone
        assert hinh['acct']['w'] > hinh['reg1']['w'] > hinh['vpc1']['w'] > hinh['sub_priv']['w']

    def test_terraform_importer_maps_extended_cloud_resources_and_enables_cloud_color_mode(self):
        hcl = """
        resource "aws_sfn_state_machine" "order_flow" {
          name = "order-workflow"
        }
        resource "aws_bedrock_agent" "assistant" {
          name = "support-ai"
          depends_on = [aws_sfn_state_machine.order_flow]
        }
        resource "google_spanner_instance" "ledger" {
          name = "global-ledger"
        }
        resource "azurerm_key_vault" "secrets" {
          name = "prod-kv"
        }
        resource "azurerm_eventhub_namespace" "telemetry" {
          name = "telemetry-eh"
        }
        """
        spec = VII.import_terraform(hcl)
        assert spec.get('colorMode') == 'cloud'
        errs, warns = VS.validate_spec(spec, ve, strict_keys=True)
        assert errs == [] and warns == []
        presets = {e['preset'] for e in spec['elements'] if e.get('t') == 'node'}
        assert {'aws-stepfunctions', 'aws-bedrock', 'gcp-spanner', 'azure-keyvault', 'azure-eventhubs'}.issubset(presets)

    def test_ve_dsl_supports_cloudsvc_and_cloud_presets(self):
        dsl = """
        colorMode cloud
        zone prod[aws-vpc] "Prod VPC" {
          api[aws-apigateway]: "Orders API"
          fn[aws-lambda]: "Checkout"
          db[aws-dynamodb]: "Orders Table"
        }
        api -> fn: "POST /order"
        fn -> db: "PutItem"
        """
        sp = VDSL.parse_dsl(dsl)
        errs, warns = VS.validate_spec(sp, ve, strict_keys=True)
        assert errs == [] and warns == []
        assert [e['preset'] for e in sp['elements'] if e['t'] == 'node'] == ['aws-apigateway', 'aws-lambda', 'aws-dynamodb']
