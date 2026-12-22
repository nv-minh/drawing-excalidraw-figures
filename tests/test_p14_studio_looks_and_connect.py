"""Studio: the new looks on their own palette, fill styles, all accents and import formats, connect, redo, PNG."""
from __future__ import annotations

import copy
import json
import re
import urllib.error
import urllib.request

import pytest
import ve
import ve_core as VCORE
import ve_importers as VIMP
import ve_studio as VSTU

SPEC = {'elements': [
    {'t': 'box', 'id': 'api', 'x': 0, 'y': 0, 'w': 160, 'h': 70, 'text': 'API'},
    {'t': 'node', 'id': 'db', 'preset': 'postgres', 'x': 320, 'y': 0, 'text': 'Orders'},
]}


@pytest.fixture
def studio():
    opened = []

    def start(spec=SPEC, **kw):
        ctrl = VSTU.StudioController(copy.deepcopy(spec), dry_run=True, **kw)
        opened.append(ctrl)
        return ctrl
    yield start
    for ctrl in opened:
        ctrl.close()


def item(state: dict, eid: str) -> dict:
    return next(e for e in state['spec']['elements'] if e.get('id') == eid)


# ───────────────────────── style and palette ─────────────────────────
@pytest.mark.parametrize('style', ['hatch', 'colorful'])
def test_a_figure_opens_on_the_palette_of_its_own_style(studio, style):
    st = studio({'style': style, **SPEC}).get_state()
    assert (st['style'], st['palette']) == (style, 'excalidraw') and st['paletteCss']


def test_choosing_a_style_brings_its_palette_and_leaving_it_takes_it_away(studio):
    ctrl = studio()
    assert [ctrl.render_now(style=s)['palette'] for s in ('hatch', 'sketch')] == ['excalidraw', 'default']


def test_a_palette_someone_chose_survives_a_change_of_style(studio):
    ctrl = studio()
    ctrl.render_now(palette='nord')
    assert ctrl.render_now(style='hatch')['palette'] == 'nord'


def test_a_style_written_into_the_spec_replaces_the_one_picked_before(studio):
    ctrl = studio()
    ctrl.render_now(style='clean')
    st = ctrl.render_now(spec={'style': 'hatch', **SPEC})
    assert (st['style'], st['palette']) == ('hatch', 'excalidraw')


def test_a_picked_style_stays_while_other_parts_of_the_spec_change(studio):
    ctrl = studio()
    ctrl.render_now(style='clean')
    assert ctrl.update_item('api', {'label': 'Gateway'})['style'] == 'clean'


def test_the_page_can_take_back_a_style_and_palette_given_on_the_command_line(studio):
    spec = {'style': 'sketch', **SPEC}
    ctrl = studio(spec, style='hatch', palette='nord')
    assert (ctrl.get_state()['style'], ctrl.get_state()['palette']) == ('hatch', 'nord')
    st = ctrl.render_now(spec=spec, palette='')
    assert (st['style'], st['palette']) == ('hatch', 'excalidraw')          # "from style"
    st = ctrl.render_now(spec=spec, style='sketch')
    assert (st['style'], st['palette']) == ('sketch', 'default')


# ───────────────────────── fills ─────────────────────────
def test_the_node_map_says_how_each_shape_is_filled(studio):
    ctrl = studio()
    fills = [{k: v['fillStyle'] for k, v in ctrl.render_now(style=s)['node_map'].items()} for s in ('sketch', 'hatch')]
    assert fills[0]['api'] == '' and fills[1] == {'api': 'hachure', 'db': 'cross-hatch'}


@pytest.mark.parametrize('look', ve.VS.VALID_FILL_STYLES)
def test_a_shape_without_fill_gets_one_with_its_fill_style(studio, look):
    st = studio().update_item('api', {'c': 'hot', 'fillStyle': look})
    assert (item(st, 'api')['fill'], item(st, 'api')['fillStyle']) == ('hot', look)
    assert st['node_map']['api']['fillStyle'] == look


def test_a_fill_style_keeps_the_fill_the_shape_has(studio):
    ctrl = studio()
    ctrl.update_item('api', {'fill': 'warn'})
    assert item(ctrl.update_item('api', {'fillStyle': 'cross-hatch'}), 'api')['fill'] == 'warn'


def test_a_fill_the_style_gives_is_not_written_into_the_spec(studio):
    st = studio({'style': 'hatch', **SPEC}).update_item('api', {'fillStyle': 'solid'})
    assert item(st, 'api').get('fill') is None and st['node_map']['api']['fillStyle'] == 'solid'


def test_auto_hands_the_fill_back_to_the_style(studio):
    ctrl = studio({'style': 'hatch', **SPEC})
    ctrl.update_item('api', {'fillStyle': 'solid', 'fill': 'warn'})
    st = ctrl.update_item('api', {'fillStyle': None})
    assert not {'fill', 'fillStyle'} & set(item(st, 'api')) and st['node_map']['api']['fillStyle'] == 'hachure'


def test_a_new_color_recolors_a_colored_fill_too(studio):
    ctrl = studio()
    ctrl.update_item('api', {'c': 'l4', 'fill': 'l4'})
    assert item(ctrl.update_item('api', {'c': 'hot'}), 'api')['fill'] == 'hot'


def test_an_unknown_fill_style_is_refused(studio):
    with pytest.raises(ValueError, match='fillStyle'):
        studio().update_item('api', {'fillStyle': 'zigzag'})


# ───────────────────────── connecting ─────────────────────────
def test_connecting_two_shapes_adds_one_bound_arrow(studio):
    st = studio().connect('api', 'db')
    arrow = st['spec']['elements'][-1]
    assert (arrow['t'], arrow['from'], arrow['to']) == ('arrow', 'api', 'db') and st['connected'] == arrow['id'] and st['ok']


def test_a_connection_can_be_labelled(studio):
    ctrl = studio()
    aid = ctrl.connect('api', 'db')['connected']
    assert item(ctrl.update_item(aid, {'text': 'SELECT order'}), aid)['text'] == 'SELECT order'


def test_a_second_connection_gets_its_own_id(studio):
    ctrl = studio()
    assert ctrl.connect('api', 'db')['connected'] != ctrl.connect('api', 'db')['connected']


@pytest.mark.parametrize('ends, error', [(('api', 'nope'), LookupError), (('nope', 'db'), LookupError), (('api', 'api'), ValueError)])
def test_connections_that_lead_nowhere_are_refused(studio, ends, error):
    ctrl = studio()
    with pytest.raises(error):
        ctrl.connect(*ends)
    assert len(ctrl.get_spec()['elements']) == 2


# ───────────────────────── the page ─────────────────────────
def test_the_inspector_offers_every_accent_and_every_fill_style():
    html = VSTU.render_studio_html()
    colors = {VCORE.resolve_color_token(VSTU._COLOR_TOKEN_ALIASES.get(c, c)) for c in re.findall(r'data-color="([\w-]+)"', html)}
    assert VCORE.ACCENT | {'ink', 'muted'} <= colors
    assert set(re.findall(r'data-fill="([\w-]*)"', html)) == {'', *ve.VS.VALID_FILL_STYLES}


def test_the_import_dialog_lists_every_format_the_importer_knows():
    html = VSTU.render_studio_html()
    block = html[html.index('id="imp-format"'):]
    assert set(re.findall(r'<option value="([\w-]+)"', block[:block.index('</select>')])) == set(VIMP.SUPPORTED_FORMATS)


def post(url: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(url, json.dumps(body).encode(), {'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_connect_and_png_over_http():
    with VSTU.StudioServer(copy.deepcopy(SPEC), port=0, dry_run=True) as srv:
        assert post(srv.url + 'api/connect', {'from': 'api', 'to': 'db'})[0] == 200
        assert post(srv.url + 'api/connect', {'from': 'api', 'to': 'nope'})[0] == 404
        assert post(srv.url + 'api/connect', {'from': 'api'})[0] == 400
        code, body = post(srv.url + 'api/png', {'theme': 'light'})
        assert code == 400 and 'Chromium' in body['errors'][0]
        assert post(srv.url + 'api/png', {'theme': 'blue'})[0] == 400


# ───────────────────────── a person at the page ─────────────────────────
@pytest.mark.slow
def test_e2e_fill_undo_redo_connect_label_and_png():
    from playwright.sync_api import sync_playwright

    def spec() -> dict:
        with urllib.request.urlopen(srv.url + 'api/spec', timeout=20) as r:
            return json.loads(r.read())

    with VSTU.StudioServer(copy.deepcopy(SPEC), port=0) as srv, sync_playwright() as p:
        browser = ve._vr._launch(p)
        page = browser.new_page(viewport={'width': 1400, 'height': 900})
        page.set_default_timeout(8000)
        broken = []
        page.on('pageerror', lambda e: broken.append(str(e)))
        page.goto(srv.url)
        hit = '#svg-host .ve-hit[data-ve-id="{}"]'.format
        off = page.evaluate('''() => {
          const box = s => document.querySelector(s).getBoundingClientRect();
          const drawn = box('#svg-host svg g[data-ve-id="api"]'), over = box('#svg-host .ve-hit[data-ve-id="api"]');
          return [over.left + over.right - drawn.left - drawn.right, over.top + over.bottom - drawn.top - drawn.bottom].map(d => d / 2);
        }''')
        assert max(map(abs, off)) < 2.5, f'the selection box lies {off} px beside the drawn shape'
        page.click(hit('api'))

        page.click('[data-fill="hachure"]')
        page.wait_for_selector('[data-fill="hachure"].active')
        assert spec()['elements'][0]['fillStyle'] == 'hachure'
        page.click('#btn-undo')
        page.wait_for_selector('#btn-redo:not([disabled])')
        page.wait_for_function('() => !document.querySelector(\'[data-fill="hachure"]\').classList.contains("active")')
        assert 'fillStyle' not in spec()['elements'][0]
        page.click('#btn-redo')
        page.wait_for_selector('[data-fill="hachure"].active')
        assert spec()['elements'][0]['fillStyle'] == 'hachure'

        page.select_option('#sel-style', 'hatch')
        page.wait_for_function('() => document.getElementById("sel-palette").value === "excalidraw"')
        assert spec()['style'] == 'hatch'

        page.hover('#svg-host .ve-connect[data-side="right"]')
        page.mouse.down()
        page.hover(hit('db'), force=True)
        page.mouse.up()
        page.wait_for_selector('#toast-label', state='visible')
        page.fill('#toast-label', 'SELECT order')
        page.press('#toast-label', 'Enter')
        page.wait_for_function('() => [...document.querySelectorAll("#svg-host text")].some(t => t.textContent.includes("SELECT"))')
        arrow = spec()['elements'][-1]
        assert (arrow['from'], arrow['to'], arrow['text']) == ('api', 'db', 'SELECT order')

        with page.expect_download() as dl:
            page.click('#dl-png')
        assert dl.value.suggested_filename == 'figure-light.png'
        with open(dl.value.path(), 'rb') as f:
            assert f.read(8) == b'\x89PNG\r\n\x1a\n'
        assert not broken
        browser.close()


@pytest.mark.slow
def test_e2e_the_json_panel_opens_on_the_selected_shape():
    from playwright.sync_api import sync_playwright
    boxes = [{'t': 'box', 'id': f'b{i}', 'x': 170 * (i % 6), 'y': 90 * (i // 6), 'w': 130, 'h': 60, 'text': 'x'} for i in range(24)]
    with VSTU.StudioServer({'elements': boxes}, port=0) as srv, sync_playwright() as p:
        browser = ve._vr._launch(p)
        page = browser.new_page(viewport={'width': 1400, 'height': 900})
        page.goto(srv.url)
        page.click('#svg-host .ve-hit[data-ve-id="b12"]')
        page.wait_for_function('() => document.getElementById("editor-pane").getBoundingClientRect().width === 440')
        page.wait_for_timeout(150)
        line, height = page.evaluate('''() => {
          const e = document.querySelector('#editor-pane textarea');
          const above = e.value.slice(0, e.selectionStart).split('\\n').length - 1;
          return [above * parseFloat(getComputedStyle(e).lineHeight) - e.scrollTop, e.clientHeight];
        }''')
        browser.close()
    assert .3 < line / height < .5, f'the JSON of the shape is {line:.0f} px down a panel of {height} px'
