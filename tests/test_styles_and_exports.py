"""Unit tests for Phase C: visual styles (sketch/clean/blueprint), canvas targets, transparent/frameless PNG, standalone SVG."""
import pytest

import theme as T
import ve


class TestVisualStyles:
    SPEC = [
        {'t': 'box', 'id': 'a', 'x': 0, 'y': 0, 'w': 120, 'h': 56, 'text': 'Order API', 'color': 'l4', 'fill': 'l4'},
        {'t': 'box', 'id': 'b', 'x': 220, 'y': 0, 'w': 120, 'h': 56, 'text': 'Billing API'},
        {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'gRPC'},
    ]

    def test_sketch_style_defaults(self, monkeypatch):
        monkeypatch.setattr(ve, 'STYLE', 'sketch')
        sk, *_ = ve.dung(self.SPEC)
        box_a = next(o for o in sk if o.get('id') == 'a')
        assert box_a['roughness'] == 1
        assert box_a['roundness'] == {'type': 3}

    def test_clean_style_uses_zero_roughness_and_rounded_boxes(self, monkeypatch):
        monkeypatch.setattr(ve, 'STYLE', 'clean')
        sk, *_ = ve.dung(self.SPEC)
        box_a = next(o for o in sk if o.get('id') == 'a')
        assert box_a['roughness'] == 0
        assert box_a['roundness'] == {'type': 3}

    def test_blueprint_style_uses_zero_roughness_and_sharp_boxes(self, monkeypatch):
        monkeypatch.setattr(ve, 'STYLE', 'blueprint')
        sk, *_ = ve.dung(self.SPEC)
        box_a = next(o for o in sk if o.get('id') == 'a')
        assert box_a['roughness'] == 0
        assert box_a['roundness'] is None


class TestTargetsAndCli:
    def test_cli_flags_parsed(self):
        co, specs = ve.doc_co([
            'a.json', '--style', 'clean', '--target', 'slide',
            '--transparent', '--frameless', '--standalone-svg',
        ])
        assert specs == ['a.json']
        assert co['--style'] == 'clean'
        assert co['--target'] == 'slide'
        assert co['--transparent'] is True
        assert co['--frameless'] is True
        assert co['--standalone-svg'] is True

    def test_invalid_style_and_target_raise_clear_error(self):
        with pytest.raises(ve.Loi, match="--style 'comic' is not valid"):
            ve.chay({'--lib': [], '--style': 'comic'}, [])
        with pytest.raises(ve.Loi, match="--target 'poster' is not valid"):
            ve.chay({'--lib': [], '--target': 'poster'}, [])

    def test_kich_thuoc_respects_slide_target_bounds(self):
        conv = [{'type': 'rectangle', 'id': 'a', 'x': 0, 'y': 0, 'width': 1100, 'height': 740}]
        # 1100 wide fits slide max_w=1280, but 740 tall exceeds slide max_h=680
        nudges = ve.kich_thuoc(conv, 1100, 740, 1180, max_w=1280, max_h=680)
        assert any('680px' in n for n in nudges)
        assert not any('units wide' in n for n in nudges)

    def test_standalone_svg_embeds_light_and_dark_css_tokens(self):
        sample = '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg"><path stroke="var(--ink)"/></svg>'
        out = ve.embed_standalone_tokens(sample)
        assert 'data-ve-fig="1"' in out
        assert '<style>svg[data-ve-fig]{' in out
        assert ':root{' not in out
        assert '@media (prefers-color-scheme:dark){svg[data-ve-fig]{' in out
        assert '[data-theme="dark"] svg[data-ve-fig]' in out
        assert f'--ink:{T.TOKENS["ink"][0]}' in out
        assert f'--ink:{T.TOKENS["ink"][1]}' in out
        assert f'--fill-l4:{T.FILL_TOKENS["fill-l4"][1]}' in out
        assert f'--lit-light:{T.UI_TOKENS["lit-light"][0]}' in out
