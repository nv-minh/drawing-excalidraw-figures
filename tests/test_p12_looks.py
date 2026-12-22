"""The `hatch` and `colorful` looks: hatched blocks, one hue per category, coloured icons, automatic legend."""
from __future__ import annotations

import math
import re

import pytest
import theme as T
import ve
import ve_core as VCORE
import ve_lint as VLINT
import ve_render as VR
import ve_schema as VS

TOKEN_OF = {h.lower(): k for k, h in T.LIGHT.items()}
FILL_TOKEN_OF = {h.lower(): k.removeprefix('fill-') for k, h in T.FILL_LIGHT.items()}


def compile_spec(spec: dict, **flags):
    """Compile a spec; returns `(ctx, shapes in drawing order, raw icon elements)`."""
    ctx = VCORE.RenderContext.from_spec(spec, cli_flags=flags)
    out, raw, *_ = VCORE.dung(spec['elements'], ctx=ctx)
    return ctx, out, raw


def by_id(els: list[dict], eid: str) -> dict:
    return next(e for e in els if e['id'] == eid)


def stroke(el: dict) -> str | None:
    return TOKEN_OF.get(str(el.get('strokeColor')).lower())


def fill(el: dict) -> str | None:
    return FILL_TOKEN_OF.get(str(el.get('backgroundColor')).lower())


def box(eid: str, x: float = 0, y: float = 0, **kw) -> dict:
    return {'t': 'box', 'id': eid, 'x': x, 'y': y, 'w': 140, 'h': 64, 'text': eid, **kw}


def messages(spec: dict) -> str:
    """Everything the static lint says about a spec."""
    ctx = VCORE.RenderContext.from_spec(spec)
    out, raw, shapes, arrows, els = VCORE.dung(spec['elements'], ctx=ctx)
    conv = VLINT._synth_conv(out, raw)
    errors, warnings = VLINT.soat(conv, shapes, arrows, els, out, None, spec_raw=spec['elements'], ctx=ctx)
    return '\n'.join(map(str, [*errors, *warnings]))


def _contrast(a: str, b: str) -> float:
    return VCORE._tuong_phan(a, b)


class TestExcalidrawPalette:
    def test_every_token_is_readable_on_white_paper_and_on_the_dark_canvas(self):
        pal = VS.load_palette('excalidraw', ve.chet)
        assert pal['tokens']['paper'][0].lower() == '#ffffff'
        for i, theme in enumerate(('light', 'dark')):
            paper, ink = pal['tokens']['paper'][i], pal['tokens']['ink'][i]
            for tok in ('ink', 'muted', 'l2', *sorted(VCORE.ACCENT)):
                assert _contrast(pal['tokens'][tok][i], paper) >= 4.5, f'{tok} on {theme} paper'
            for f in T.FILL_TOKENS:
                assert _contrast(ink, pal['fills'][f][i]) >= 4.5, f'ink on {f} in {theme}'

    def test_no_two_role_hues_look_alike(self):
        pal = VS.load_palette('excalidraw', ve.chet)
        rgb = {k: [int(pal['tokens'][k][0][i:i + 2], 16) for i in (1, 3, 5)] for k in VCORE.ROLE_HUES}
        for a in rgb:
            for b in rgb:
                if a < b:
                    assert math.dist(rgb[a], rgb[b]) > 40, f'{a} and {b}'


class TestStyleDefaults:
    def test_hatch_brings_its_own_palette_surface_colours_and_tiles(self):
        ctx = VCORE.RenderContext.from_spec({'style': 'hatch', 'elements': []})
        assert (ctx.palette['name'], ctx.surface, ctx.color_mode, ctx.variant, ctx.icon_style) == \
            ('excalidraw', 'hatch', 'role', 'tile', 'vector')

    def test_colorful_is_solid_and_draws_a_legend(self):
        ctx = VCORE.RenderContext.from_spec({'style': 'colorful', 'elements': []})
        assert (ctx.palette['name'], ctx.surface, ctx.color_mode, bool(ctx.auto_legend)) == \
            ('excalidraw', 'flat', 'role', True)

    def test_what_the_spec_says_wins_over_the_style(self):
        ctx = VCORE.RenderContext.from_spec({
            'style': 'hatch', 'palette': 'default', 'surface': 'flat', 'colorMode': 'minimal',
            'variant': 'silhouette', 'iconStyle': 'brand', 'elements': []})
        assert (ctx.palette['name'], ctx.surface, ctx.color_mode, ctx.variant, ctx.icon_style) == \
            ('default', 'flat', 'minimal', 'silhouette', 'brand')

    def test_a_project_config_palette_survives_a_style_change(self):
        base = VCORE.RenderContext(palette='ocean')
        assert VCORE.RenderContext.from_spec({'style': 'hatch', 'elements': []}, base_ctx=base).palette['name'] == 'ocean'
        assert base.copy(style='hatch').palette['name'] == 'ocean'
        assert VCORE.RenderContext().copy(style='hatch').palette['name'] == 'excalidraw'

    @pytest.mark.parametrize('style', ('sketch', 'clean', 'blueprint', 'modern-saas', 'whiteboard', 'polished'))
    def test_the_older_styles_keep_their_defaults(self, style):
        ctx = VCORE.RenderContext.from_spec({'style': style, 'elements': []})
        assert (ctx.palette['name'], ctx.color_mode, ctx.variant, ctx.icon_style, ctx.auto_legend) == \
            ('default', 'minimal', 'silhouette', 'brand', False)


class TestRoleColours:
    def test_same_category_same_hue_and_different_category_different_hue(self):
        spec = {'style': 'colorful', 'elements': [
            box('pay', category='Payment'), box('refund', 200, category='payment'), box('mail', 400, category='Notify')]}
        _, out, _ = compile_spec(spec)
        assert stroke(by_id(out, 'pay')) == stroke(by_id(out, 'refund')) != stroke(by_id(out, 'mail'))
        assert fill(by_id(out, 'pay')) == stroke(by_id(out, 'pay'))

    def test_a_new_category_never_takes_the_hue_of_a_known_one(self):
        spec = {'style': 'colorful', 'elements': [
            box('odd', category='Whatever'), box('db', 200, category='database'), box('client', 400, category='client')]}
        _, out, _ = compile_spec(spec)
        assert len({stroke(by_id(out, i)) for i in ('odd', 'db', 'client')}) == 3

    def test_categories_that_share_a_usual_hue_are_told_apart_and_synonyms_are_not(self):
        spec = {'style': 'colorful', 'elements': [
            box('gw', category='gateway'), box('net', 200, category='networking'), box('ai', 400, category='ai'), box('ml', 600, category='ml')]}
        _, out, _ = compile_spec(spec)
        assert stroke(by_id(out, 'gw')) != stroke(by_id(out, 'net'))
        assert stroke(by_id(out, 'ai')) == stroke(by_id(out, 'ml'))

    def test_one_red_member_does_not_turn_its_category_red(self):
        spec = {'style': 'colorful', 'elements': [
            box('down', category='database', color='err'), box('up', 200, category='database'), box('x', 400, category='client')]}
        _, out, _ = compile_spec(spec)
        assert (stroke(by_id(out, 'down')), stroke(by_id(out, 'up'))) == ('err', 'indigo')

    def test_the_color_an_author_gives_a_category_reaches_its_other_members(self):
        spec = {'style': 'colorful', 'elements': [box('a', category='Pay', color='gold'), box('b', 200, category='Pay')]}
        _, out, _ = compile_spec(spec)
        assert stroke(by_id(out, 'b')) == 'gold'

    def test_box_with_only_a_fill_gets_the_matching_border(self):
        _, out, _ = compile_spec({'style': 'colorful', 'elements': [box('a', fill='orange')]})
        assert (stroke(by_id(out, 'a')), fill(by_id(out, 'a'))) == ('orange', 'orange')

    def test_box_without_a_category_takes_the_hue_of_its_zone(self):
        spec = {'style': 'colorful', 'elements': [
            {'t': 'frame', 'id': 'z', 'x': 0, 'y': 0, 'w': 400, 'h': 200, 'title': 'Zone'}, box('in', 40, 60), box('out', 600)]}
        _, out, _ = compile_spec(spec)
        assert stroke(by_id(out, 'in')) == stroke(by_id(out, 'z'))
        assert stroke(by_id(out, 'out')) in VCORE.ACCENT

    def test_nested_zones_get_different_hues(self):
        spec = {'style': 'colorful', 'elements': [
            {'t': 'frame', 'id': 'cloud', 'x': 0, 'y': 0, 'w': 800, 'h': 600, 'title': 'Cloud'},
            {'t': 'frame', 'id': 'vpc', 'x': 40, 'y': 60, 'w': 700, 'h': 500, 'title': 'VPC'},
            {'t': 'frame', 'id': 'net', 'x': 80, 'y': 120, 'w': 600, 'h': 400, 'title': 'Subnet'}]}
        _, out, _ = compile_spec(spec)
        assert len({stroke(by_id(out, i)) for i in ('cloud', 'vpc', 'net')}) == 3

    def test_colorful_zones_are_dashed_outlines_and_a_filled_one_is_a_pale_panel(self):
        zone = {'t': 'frame', 'x': 0, 'y': 0, 'w': 400, 'h': 300}
        spec = {'style': 'colorful', 'elements': [
            {**zone, 'id': 'net', 'title': 'VPC', 'color': 'l4'}, {**zone, 'id': 'group', 'x': 500, 'title': 'Nodes', 'color': 'l6', 'fill': 'l6'},
            {**zone, 'id': 'own', 'x': 1000, 'title': 'Own', 'fill': 'l6', 'opacity': 80, 'dashed': True}]}
        _, out, _ = compile_spec(spec)
        net, group, own = (by_id(out, i) for i in ('net', 'group', 'own'))
        assert (net['strokeStyle'], net['roundness'], fill(net)) == ('dashed', None, None)
        assert group['strokeStyle'] == 'solid' and group['roundness'] and fill(group) == 'l6' and group['opacity'] < 50
        assert (own['strokeStyle'], own['opacity']) == ('dashed', 80)
        title = next(e for e in out if e['type'] == 'text' and e['text'] == 'Nodes')
        assert title['opacity'] == 100

    def test_author_colour_and_fill_are_kept(self):
        spec = {'style': 'colorful', 'elements': [
            box('red', color='err'), box('plain', 200, color='ink'), box('hollow', 400, color='l4', fill=None)]}
        _, out, _ = compile_spec(spec)
        assert (stroke(by_id(out, 'red')), fill(by_id(out, 'red'))) == ('err', 'err')
        assert (stroke(by_id(out, 'plain')), by_id(out, 'plain')['backgroundColor']) == ('ink', 'transparent')
        assert by_id(out, 'hollow')['backgroundColor'] == 'transparent'

    def test_labels_are_ink_on_every_box(self):
        spec = {'style': 'colorful', 'elements': [box('a', color='gold'), box('b', 200, color='l4'), box('c', 400, category='ai')]}
        _, out, _ = compile_spec(spec)
        assert {TOKEN_OF[by_id(out, i)['label']['strokeColor'].lower()] for i in 'abc'} == {'ink'}

    def test_elements_inside_a_row_are_coloured_too(self):
        spec = {'style': 'colorful', 'elements': [{'t': 'row', 'x': 0, 'y': 0, 'gap': 40, 'elements': [
            {'t': 'box', 'id': 'a', 'w': 120, 'h': 60, 'text': 'A', 'category': 'database'},
            {'t': 'box', 'id': 'b', 'w': 120, 'h': 60, 'text': 'B', 'category': 'client'}]}]}
        _, out, _ = compile_spec(spec)
        assert stroke(by_id(out, 'a')) != stroke(by_id(out, 'b'))
        assert fill(by_id(out, 'a')) == stroke(by_id(out, 'a'))


class TestHatchSurface:
    def test_box_is_hatched_over_opaque_paper(self):
        _, out, _ = compile_spec({'style': 'hatch', 'elements': [box('svc')]})
        b = by_id(out, 'svc')
        under = out[out.index(b) - 1]
        assert b['fillStyle'] == 'hachure' and fill(b)
        assert (under['x'], under['y'], under['width'], under['height']) == (b['x'], b['y'], b['width'], b['height'])
        assert (under['fillStyle'], TOKEN_OF[under['backgroundColor'].lower()], under['strokeColor']) == ('solid', 'paper', 'transparent')
        assert under['groupIds'] and under['groupIds'] == b['groupIds'], 'moving the box in Excalidraw must move its paper'

    @pytest.mark.parametrize('t', ('service', 'window', 'gateway', 'db', 'cache', 'bucket', 'queue', 'pipe', 'bus', 'cloud',
                                   'doc', 'monitor', 'ai', 'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'c4', 'k8s',
                                   'card', 'actor', 'box', 'ellipse', 'diamond', 'hexagon', 'octagon', 'parallelogram', 'trapezoid',
                                   'chevron', 'stadium', 'pill', 'cylinder', 'banner', 'sticky', 'stack', 'lb'))
    def test_every_shape_has_a_hatched_body(self, t):
        shape = {'t': t, 'id': 'a', 'x': 0, 'y': 0, 'w': 180, 'h': 90, 'text': 'A', 'color': 'l4', 'fill': 'l4'}

        def body_fills(**kw):
            _, out, _ = compile_spec({'style': 'hatch', 'elements': [{**shape, **kw}]})
            ids = [e['id'] for e in out]
            assert len(ids) == len(set(ids)), 'Excalidraw needs one id per element'
            size = {}
            for e in out:
                if fill(e) and e['type'] in ('rectangle', 'ellipse', 'diamond', 'line'):
                    xs, ys = zip(*(e.get('points') or [(0, 0), (e['width'], e['height'])]), strict=True)
                    size[e['id']] = (max(xs) - min(xs)) * (max(ys) - min(ys))
            return {e['fillStyle'] for e in out if size.get(e['id']) == max(size.values())}
        assert 'hachure' in body_fills()
        assert body_fills(fillStyle='solid') == {'solid'}

    @pytest.mark.parametrize('t', ('box', 'service', 'db', 'actor', 'card', 'cloud', 'cylinder', 'doc', 'pipe', 'node'))
    @pytest.mark.parametrize('style', ('sketch', 'colorful'))
    def test_a_fill_style_set_by_hand_counts_in_every_style(self, style, t):
        shape = {'t': t, 'id': 'a', 'x': 0, 'y': 0, 'w': 130, 'h': 80, 'text': 'A', 'color': 'l4', 'fill': 'l4',
                 **({'preset': 'kafka'} if t == 'node' else {})}
        for asked in ('hachure', 'cross-hatch', 'solid'):
            _, out, _ = compile_spec({'style': style, 'elements': [{**shape, 'fillStyle': asked}]})
            assert asked in {e['fillStyle'] for e in out if fill(e)}, asked

    @pytest.mark.parametrize(('t', 'w', 'h'), (('ledger', 180, 90), ('actor', 180, 90), ('actor', 60, 60)))
    def test_equal_parts_of_one_shape_look_equal(self, t, w, h):
        _, out, _ = compile_spec({'style': 'hatch', 'elements': [{'t': t, 'id': 'a', 'x': 0, 'y': 0, 'w': w, 'h': h}]})
        assert {e['fillStyle'] for e in out if fill(e)} == {'hachure'}

    def test_a_cylinder_is_hatched_down_to_its_foot(self):
        _, out, _ = compile_spec({'style': 'hatch', 'elements': [{'t': 'cylinder', 'id': 'a', 'x': 0, 'y': 0, 'w': 130, 'h': 90}]})
        assert {e['id']: e['fillStyle'] for e in out if fill(e)} == {'a~gly~bot': 'hachure', 'a~body': 'hachure', 'a~gly~top': 'solid'}

    def test_label_of_every_shape_is_ink(self):
        _, out, _ = compile_spec({'style': 'hatch', 'elements': [
            {'t': t, 'id': t, 'x': 200 * i, 'y': 0, 'w': 160, 'h': 80, 'text': t} for i, t in enumerate(('db', 'pipe', 'cloud', 'doc'))]})
        assert {TOKEN_OF[e['label']['strokeColor'].lower()] for e in out if e.get('label')} == {'ink'}

    def test_hatching_is_equally_dense_in_a_thin_bordered_card(self):
        _, out, _ = compile_spec({'style': 'hatch', 'elements': [{'t': 'card', 'id': 'a', 'x': 0, 'y': 0, 'text': 'A'},
                                                                 {'t': 'card', 'id': 'b', 'x': 200, 'y': 0, 'text': 'B', 'weight': 1}]})
        assert (by_id(out, 'a')['strokeWidth'], by_id(out, 'b')['strokeWidth']) == (2, 1), 'line spacing follows the border width'

    def test_only_the_innermost_zone_is_hatched(self):
        spec = {'style': 'hatch', 'elements': [
            {'t': 'frame', 'id': 'outer', 'x': 0, 'y': 0, 'w': 800, 'h': 500, 'title': 'Outer'},
            {'t': 'frame', 'id': 'inner', 'x': 60, 'y': 80, 'w': 500, 'h': 300, 'title': 'Inner'}]}
        _, out, _ = compile_spec(spec)
        assert by_id(out, 'inner')['fillStyle'] == 'hachure' and fill(by_id(out, 'inner'))
        assert by_id(out, 'outer')['backgroundColor'] == 'transparent'

    def test_a_zone_that_fits_itself_around_its_members_is_hatched_too(self):
        zone = {'t': 'frame', 'id': 'z', 'title': 'Zone', 'contains': ['a']}
        _, out, _ = compile_spec({'style': 'hatch', 'elements': [box('a'), zone]})
        assert by_id(out, 'z')['fillStyle'] == 'hachure'
        ids = [e['id'] for e in out]
        assert ids.index('z~hach~paper') < ids.index('z') < ids.index('a')
        _, out, _ = compile_spec({'style': 'colorful', 'elements': [box('a'), zone]})
        assert (by_id(out, 'z')['strokeStyle'], by_id(out, 'z')['roundness']) == ('dashed', None)

    def test_text_lying_on_hatch_is_marked_for_a_paper_outline(self):
        spec = {'style': 'hatch', 'elements': [
            {'t': 'frame', 'id': 'z', 'x': 0, 'y': 0, 'w': 600, 'h': 260, 'title': 'Ingestion'},
            {'t': 'text', 'id': 'note', 'x': 40, 'y': 200, 'text': 'inside'},
            {'t': 'text', 'id': 'free', 'x': 700, 'y': 120, 'text': 'outside'},
            box('a', 40, 60), box('b', 400, 60), box('c', 900, 60),
            {'t': 'arrow', 'id': 'ab', 'from': 'a', 'to': 'b', 'text': 'in zone'},
            {'t': 'arrow', 'id': 'bc', 'from': 'b', 'to': 'c', 'text': 'out of it'}]}
        _, out, _ = compile_spec(spec)
        marked = {e.get('text') or (e.get('label') or {}).get('text') for e in out if (e.get('customData') or {}).get('veHalo')}
        assert marked == {'Ingestion', 'inside', 'a', 'b', 'c', 'in zone'}

    def test_marked_text_is_outlined_with_paper_in_the_svg(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg"><g data-ve-halo="1"><text fill="var(--ink)">a</text></g>'
               '<g><text fill="var(--ink)">b</text></g></svg>')
        a, b = re.findall(r'<text[^>]*>', VR._apply_v7_svg_fx(svg))
        assert 'stroke="var(--paper)"' in a and 'paint-order="stroke"' in a, 'the outline must be painted under the letters'
        assert 'stroke' not in b

    def test_author_can_keep_one_shape_solid_or_flat(self):
        spec = {'style': 'hatch', 'elements': [box('a', color='l4', fillStyle='solid'), box('b', 200, color='l4', surface='flat')]}
        _, out, _ = compile_spec(spec)
        assert (by_id(out, 'a')['fillStyle'], by_id(out, 'b')['fillStyle']) == ('solid', 'solid')

    def test_hachure_written_by_hand_in_other_styles_is_drawn_as_before(self):
        spec = {'elements': [box('waste', color='err', fill='err', fillStyle='hachure')]}
        _, out, _ = compile_spec(spec)
        assert [e['id'] for e in out] == ['waste']

    def test_hatch_surface_works_on_any_style(self):
        _, out, _ = compile_spec({'surface': 'hatch', 'elements': [box('a', color='l4', fill='l4')]})
        assert by_id(out, 'a')['fillStyle'] == 'hachure'


class TestSubLine:
    @pytest.mark.parametrize('kw', ({}, {'icon': 'redis'}, {'icon': 'redis', 'iconPos': 'left'}, {'t': 'ellipse'}))
    def test_plain_shape_draws_its_sub_line_smaller_and_grey_under_the_label(self, kw):
        _, out, _ = compile_spec({'elements': [box('a', w=200, h=100, text='Trip', sub='State machine', **kw)]})
        at = {e['label']['text']: e for e in out if e.get('label')}
        mid = {k: e['y'] + e['height'] / 2 for k, e in at.items()}
        assert 0 < mid['Trip'] < 50 < mid['State machine'] < 100
        assert at['State machine']['label']['fontSize'] < at['Trip']['label']['fontSize']
        assert TOKEN_OF[at['State machine']['label']['strokeColor'].lower()] == 'muted'
        assert at['Trip']['x'] == at['State machine']['x']


class TestTileIcons:
    def tile(self, preset: str, **kw):
        spec = {'style': 'hatch', **{k: kw.pop(k) for k in ('iconStyle',) if k in kw},
                'elements': [{'t': 'node', 'id': 'n', 'preset': preset, 'x': 0, 'y': 0, **kw}]}
        return compile_spec(spec)

    @staticmethod
    def drawing(out: list[dict], raw: list[dict]) -> list[dict]:
        """Strokes of the icon itself: neither the tile's own layers nor a logo image."""
        return raw + [e for e in out if '~gly~' in str(e['id']) and not str(e['id']).startswith('n~gly~hatch')]

    def test_outline_hatch_and_icon_share_the_category_hue(self):
        _, out, raw = self.tile('lambda')
        body = by_id(out, 'n~body')
        hatch = next(e for e in out if e.get('fillStyle') == 'cross-hatch')
        hue = stroke(body)
        assert hue == 'orange' and body['roundness'] is None
        assert TOKEN_OF[hatch['backgroundColor'].lower()] == hue
        assert raw and {TOKEN_OF.get(e['strokeColor'].lower()) for e in raw} <= {hue, 'paper'}

    def test_icon_does_not_repeat_the_square_the_tile_already_draws(self):
        _, out, raw = self.tile('lambda')
        body = by_id(out, 'n~body')
        assert not [e for e in raw if e['type'] == 'rectangle' and e['width'] > body['width'] * .55]

    @pytest.mark.parametrize('preset', ('openai', 'websocket', 'sqlite', 'queue', 'service', 'browser', 'user', 'llm'))
    def test_black_or_missing_logo_becomes_a_drawing_in_the_hue(self, preset):
        _, out, raw = self.tile(preset)
        hue = stroke(by_id(out, 'n~body'))
        assert not [e for e in out if e['type'] == 'image']
        assert [e for e in self.drawing(out, raw) if stroke(e) == hue]

    @pytest.mark.parametrize('kw', ({'preset': 'nodejs'}, {'preset': 'service', 'icon': 'Node.js'}))
    def test_product_without_a_drawing_gets_the_one_of_its_kind(self, kw):
        _, out, raw = self.tile(**kw)
        assert not [e for e in out if e['type'] == 'image']
        assert {stroke(e) for e in self.drawing(out, raw)} == {'orange'}

    def test_icon_outside_the_catalog_shows_its_logo(self):
        _, out, _ = self.tile('service', icon='typescript')
        assert [e for e in out if e['type'] == 'image']

    def test_gateway_products_are_not_a_bare_diamond(self):
        _, out, raw = self.tile('nginx')
        assert len(self.drawing(out, raw)) > 3

    @pytest.mark.parametrize('preset', ('gcp-kms', 'azure-keyvault', 'aws-stepfunctions', 'databricks'))
    def test_cloud_services_use_their_bundled_drawing(self, preset):
        assert self.tile(preset)[2]

    @pytest.mark.parametrize('preset', ('lambda', 'datadog', 'keycloak', 'mysql', 'nextjs'))
    def test_icon_style_brand_puts_the_real_logo_on_the_tile(self, preset):
        _, out, raw = self.tile(preset, iconStyle='brand')
        assert [e for e in out if e['type'] == 'image'] and not raw

    @pytest.mark.parametrize('preset', ('kafka', 'intel', 'grpc', 'openai'))
    def test_icon_style_brand_still_draws_in_the_hue_when_the_dark_theme_swallows_the_logo(self, preset):
        _, out, raw = self.tile(preset, iconStyle='brand')
        assert self.drawing(out, raw) and not [e for e in out if e['type'] == 'image']

    def test_every_preset_draws_something_inside_its_tile(self):
        empty = []
        for name in ve.PRESETS:
            _, out, raw = self.tile(name)
            if not self.drawing(out, raw) and not [e for e in out if e['type'] == 'image']:
                empty.append(name)
        assert empty == []


class TestTileNamesAndTags:
    def parts(self, **kw) -> dict[str, dict]:
        """A tile between two others, compiled: every part by id, with its size."""
        spec = {'style': 'hatch', 'elements': [
            {'t': 'node', 'id': 'up', 'preset': 'redis', 'x': 0, 'y': 0, 'text': 'Up'},
            {'t': 'node', 'id': 'n', 'preset': 'pod', 'x': 0, 'y': 240, 'text': 'Order Pods', 'sub': 'Go worker', **kw},
            {'t': 'node', 'id': 'down', 'preset': 'redis', 'x': 0, 'y': 500, 'text': 'Down'},
            {'t': 'arrow', 'id': 'in', 'from': 'up', 'to': 'n'},
            {'t': 'arrow', 'id': 'out', 'from': 'n', 'to': 'down'}]}
        _, out, raw = compile_spec(spec)
        return {e['id']: e for e in VLINT._synth_conv(out, raw) if e.get('id')}

    @staticmethod
    def bottom(el: dict) -> float:
        return el['y'] + el['height']

    def test_the_name_goes_above_the_tile_when_asked(self):
        p = self.parts(labelPos='above')
        assert self.bottom(p['n~lab']) <= p['n~sub']['y'] and self.bottom(p['n~sub']) <= p['n~body']['y']

    @pytest.mark.parametrize('side', ['above', 'below'])
    @pytest.mark.parametrize('pos', ['tl', 'tr', 'top', 'bl', 'br', 'bottom'])
    def test_a_tag_covers_neither_the_name_nor_an_arrow(self, pos, side):
        p = self.parts(labelPos=side, tags=[{'text': 'v2.4.0', 'pos': pos}])
        tag, name, sub = p['n~gly~tag0'], p['n~lab'], p['n~sub']
        for text in (name, sub):
            assert self.bottom(text) <= tag['y'] or self.bottom(tag) <= text['y']
        into, away = p['in'], p['out']
        assert into['y'] + into['points'][-1][1] <= min(tag['y'], name['y'], p['n~body']['y'])
        assert away['y'] >= max(self.bottom(tag), self.bottom(sub), self.bottom(p['n~body']))

    def test_a_frame_that_ends_in_the_name_is_reported_wherever_it_ends(self):
        def spec(h: float) -> dict:
            return {'style': 'hatch', 'elements': [
                {'t': 'frame', 'id': 'zone', 'x': 0, 'y': 0, 'w': 260, 'h': h, 'title': 'Zone'},
                {'t': 'node', 'id': 'n', 'preset': 'redis', 'x': 90, 'y': 60, 'text': 'Redis\nTTL 1h'}]}

        _, out, raw = compile_spec(spec(400))
        name = next(e for e in VLINT._synth_conv(out, raw) if e.get('id') == 'n~lab')
        first, last = math.ceil(name['y']) + 4, math.floor(self.bottom(name)) + 3
        assert [h for h in range(first, last) if "the border of shape 'zone'" not in messages(spec(h))] == []
        assert "the border of shape 'zone'" not in messages(spec(last + 4))


class TestRoleLegend:
    def legend_text(self, spec: dict) -> list[str]:
        """Texts of the automatic legend (box labels are not text elements of their own at this stage)."""
        _, out, _ = compile_spec(spec)
        if not any(str(e['id']).startswith('_auto_legend') for e in out):
            return []
        return [e['text'] for e in out if e['type'] == 'text']

    def test_colorful_explains_each_category_once(self):
        spec = {'style': 'colorful', 'elements': [
            box('a', category='Thanh toán'), box('b', 200, category='Thanh toán'), box('c', 400, category='database')]}
        assert sorted(self.legend_text(spec)) == ['Database', 'Thanh toán']

    def test_categories_that_share_a_hue_share_a_swatch(self):
        same = [box('a', category='Billing', color='l4'), box('b', 200, category='Search', color='l4')]
        spec = {'style': 'colorful', 'elements': [*same, box('c', 400, category='database')]}
        assert sorted(self.legend_text(spec)) == ['Billing, Search', 'Database']
        assert self.legend_text({'style': 'colorful', 'elements': same}) == [], 'one swatch explains nothing'

    def test_no_legend_for_one_category_or_when_the_author_drew_one(self):
        one = {'style': 'colorful', 'elements': [box('a', category='X'), box('b', 200, category='X')]}
        own = {'style': 'colorful', 'elements': [
            box('a', category='X'), box('b', 200, category='Y'),
            {'t': 'legend', 'id': 'mine', 'x': 0, 'y': 200, 'items': [{'kind': 'box', 'color': 'l4', 'text': 'X'}]}]}
        assert self.legend_text(one) == [] and self.legend_text(own) == []


class TestOneHueOneMeaning:
    def spec(self, *els, style='colorful'):
        return {'style': style, 'elements': list(els)}

    def test_many_hues_are_fine_when_each_has_a_category(self):
        cats = ('compute', 'database', 'storage', 'security', 'messaging', 'client', 'ai', 'devops', 'networking')
        txt = messages(self.spec(*[box(c, i % 3 * 200, i // 3 * 120, category=c) for i, c in enumerate(cats)]))
        assert 'accent colors used' not in txt and 'stands for' not in txt

    def test_one_hue_for_two_categories_is_reported(self):
        txt = messages(self.spec(box('a', category='Billing', color='l4'), box('b', 200, category='Search', color='l4')))
        assert 'l4' in txt and 'Billing' in txt and 'Search' in txt

    def test_colors_set_by_hand_need_a_category_or_a_legend(self):
        els = [box(c, i * 200, color=c) for i, c in enumerate(('l4', 'err', 'node', 'orange'))]
        legend = {'t': 'legend', 'x': 0, 'y': 200, 'items': [{'kind': 'box', 'color': 'l4', 'text': 'X'}]}
        assert 'no stated meaning' in messages(self.spec(*els))
        assert 'no stated meaning' not in messages(self.spec(*els, legend))
        assert 'no stated meaning' not in messages(self.spec(*[{**e, 'category': e['id']} for e in els]))

    def test_a_title_in_the_hue_of_its_pale_panel_is_readable(self):
        panel = {'t': 'frame', 'id': 'p', 'x': 0, 'y': 0, 'w': 400, 'h': 300, 'title': 'EKS node groups', 'color': 'l6', 'fill': 'l6'}
        assert 'contrast' not in messages({'style': 'colorful', 'elements': [panel]})
        assert 'contrast' in messages({'style': 'colorful', 'elements': [{**panel, 'opacity': 100}]})

    def test_colorful_boxes_are_not_pushed_towards_other_components(self):
        assert 'looks like a' not in messages(self.spec(box('lb', text='NGINX')))
        assert 'looks like a' in messages({'elements': [box('lb', text='NGINX'), box('db', 200, text='PostgreSQL')]})

    def test_sketch_still_limits_accents(self):
        els = [box(c, i * 200, color=c, fill=c) for i, c in enumerate(('l4', 'err', 'node', 'orange'))]
        assert 'accent colors used' in messages({'elements': els})


class TestArrowLabelGap:
    def test_the_gap_in_the_mask_is_a_real_hole(self):
        """Painting the gap near-black let a tenth of the arrow through: a ghost line behind the label."""
        svg = ('<mask id="m"><rect x="0" y="0" width="300" height="40" fill="var(--pre-fg)"></rect>'
               '<rect x="100" y="10" width="80" height="20" fill="var(--pre-bg)" opacity="1"></rect></mask>')
        out = VR.mask_rects_to_paths(svg)
        assert 'var(--pre-bg)' not in out
        path = re.search(r'<path d="([^"]+)"([^>]*)>', out)
        assert path[1] == 'M0 0h300v40h-300Z M100 8h80v24h-80Z' and 'fill-rule="evenodd"' in path[2]
        assert out.count('<path') == 1


def test_hatch_strokes_are_written_to_a_tenth_of_a_unit_and_outlines_as_before():
    strokes = 'M0.13 12.04 C3.59 7.98,5.79 6.97,10.63 -0.03 ' * 9
    path = f'<path d="{strokes}" stroke="var(--l4)" stroke-width="1" fill="none" />'
    hatch, outline = re.findall(r'd="([^"]*)"', VR._minify_svg_safe(f'<svg><g>{path}{path}</g></svg>'))
    assert hatch.startswith('M0.1 12 C3.6 8,5.8 7,10.6 0 M0.1')
    assert outline == strokes.strip()


class TestCornerRouteLeavesTheShape:
    """A style with smaller tiles moves shapes, so a side pinned for another style can face away from the corner."""

    CARD = {'t': 'box', 'id': 'card', 'x': 300, 'y': 300, 'w': 300, 'h': 60}

    def points(self, other, **arrow):
        a, b = arrow.pop('ends', ('card', 'o'))
        _, _, _, arrows, _ = VCORE.dung([self.CARD, {'t': 'box', 'id': 'o', 'w': 100, 'h': 60, **other},
                                      {'t': 'arrow', 'from': a, 'to': b, **arrow}])
        return [(round(x), round(y)) for x, y in arrows[0][2]]

    def test_target_above_the_card_gets_a_straight_line_from_the_top(self):
        pts = self.points({'x': 350, 'y': 100}, fromSide='right', toSide='bottom', route='hv')
        assert pts == [(400, 294), (400, 166)]

    def test_target_behind_the_card_is_left_from_the_other_side(self):
        pts = self.points({'x': 100, 'y': 100}, fromSide='right', toSide='bottom', route='hv')
        assert pts == [(294, 330), (150, 330), (150, 166)]

    def test_the_target_end_turns_the_same_way(self):
        pts = self.points({'x': 700, 'y': 320, 'h': 20}, ends=('o', 'card'), fromSide='left', toSide='top', route='hv')
        assert pts == [(694, 330), (606, 330)]

    def test_vertical_first_leg(self):
        pts = self.points({'x': 700, 'y': 100}, fromSide='bottom', toSide='left', route='vh')
        assert pts == [(450, 294), (450, 130), (694, 130)]

    def test_a_side_that_faces_the_corner_stays_as_pinned(self):
        pts = self.points({'x': 700, 'y': 100}, fromSide='right', toSide='bottom', route='hv')
        assert pts == [(606, 330), (750, 330), (750, 166)]
