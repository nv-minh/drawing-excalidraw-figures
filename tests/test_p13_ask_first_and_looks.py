"""Asking before drawing, and `--looks`: one picture of the same figure in four styles, to choose by eye."""
from __future__ import annotations

import json
import pathlib
import re
import struct

import mcp_server
import pytest
import ve
import ve_core as VCORE
import ve_looks as VLOOK

ROOT = pathlib.Path(__file__).resolve().parents[1]
FLOW = ROOT / 'examples' / '01-request-flow.json'
SVG = ('<svg viewBox="0 0 {w} 50" xmlns="http://www.w3.org/2000/svg" class="dg"><mask id="m1"><path d="M0 0"/></mask>'
       '<g mask="url(#m1)"><text fill="var(--ink)">{w}</text></g></svg>')


def panel(style: str, w: int = 100) -> tuple[VCORE.RenderContext, str, float]:
    return VCORE.RenderContext(style=style), SVG.format(w=w), float(w)


def run(capsys, *argv) -> tuple[int, str, str]:
    code = ve.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


# ───────────────────────── the sheet ─────────────────────────
def test_four_looks_and_both_colourful_ones_among_them():
    names = list(VLOOK.LOOKS)
    assert len(names) == len(set(names)) == 4
    assert {'hatch', 'colorful'} <= set(names) <= set(VCORE.STYLES)


def test_every_look_is_drawn_on_its_own_palette():
    html = VLOOK.sheet_html([panel('hatch'), panel('sketch')])
    papers = re.findall(r'--paper:(#[0-9A-Fa-f]{6})', html)
    hatch_paper = VCORE.RenderContext(style='hatch').palette['tokens']['paper'][0]
    assert len(papers) == 2 and papers[0] == hatch_paper and papers[1] != hatch_paper


def test_panels_are_numbered_and_named_after_the_style_to_write_in_the_spec():
    html = VLOOK.sheet_html([panel(s) for s in VLOOK.LOOKS])
    heads = [re.sub(r'<[^>]+>', ' ', h).split()[:2] for h in re.findall(r'<h2>.*?</h2>', html)]
    assert heads == [[str(n), s] for n, s in enumerate(VLOOK.LOOKS, 1)]


def test_masks_of_one_look_do_not_reach_another():
    html = VLOOK.sheet_html([panel('hatch'), panel('sketch')])
    ids, used = re.findall(r'\bid="([^"]*m1)"', html), re.findall(r'url\(#([^)]*m1)\)', html)
    assert len(set(ids)) == 2 and ids == used


# ───────────────────────── the command ─────────────────────────
def test_dry_run_compiles_the_figure_in_all_four_looks(capsys, tmp_path):
    code, out, _ = run(capsys, FLOW, '--looks', '--dry-run', '--json', '--out', tmp_path)
    rec = json.loads(out)
    assert code == 0 and [lk['style'] for lk in rec['looks']] == list(VLOOK.LOOKS)
    assert rec['ok'] is True and rec['outputs'] == {} and not list(tmp_path.iterdir())


def test_a_broken_spec_is_reported_once_not_four_times(capsys, tmp_path):
    bad = tmp_path / 'bad.json'
    bad.write_text(json.dumps({'elements': [{'t': 'box', 'x': 0, 'y': 0, 'w': 100}]}), encoding='utf-8')
    code, out, err = run(capsys, bad, '--looks', '--dry-run')
    assert code == 1 and (out + err).count('✗') == 1


@pytest.mark.parametrize('flag', [('--style', 'clean'), ('--watch',), ('--steps',), ('--svg-only',), ('--page', 'x.html')])
def test_flags_that_make_no_sense_with_looks_are_refused(capsys, flag):
    code, _, err = run(capsys, FLOW, '--looks', *flag)
    assert code == 1 and '--looks' in err and flag[0] in err


@pytest.mark.slow
def test_e2e_one_picture_with_the_four_looks(capsys, tmp_path):
    code, out, err = run(capsys, FLOW, '--looks', '--out', tmp_path)
    png = tmp_path / '01-request-flow-looks.png'
    assert code == 0, out + err
    assert [p.name for p in tmp_path.iterdir()] == [png.name] and str(png) in out
    w, h = struct.unpack('>II', png.read_bytes()[16:24])
    assert w > 1300 and h > 500


# ───────────────────────── asking before drawing ─────────────────────────
def draw_prompt(**args) -> str:
    res, err = mcp_server._get_prompt('draw-figure', {'topic': 'Order pipeline', **args})
    assert err is None
    return res['messages'][0]['content']['text']


def test_the_draw_prompt_asks_before_it_reads_or_draws_anything():
    steps = [ln for ln in draw_prompt().splitlines() if re.match(r'\d+\. ', ln)]
    assert re.search(r'\bask\b', steps[0], re.I) and 'recommended' in steps[0]


def test_the_draw_prompt_does_not_ask_for_a_look_the_caller_already_chose():
    assert re.search(r'\blook\b', draw_prompt()) and not re.search(r'\blook \(', draw_prompt(style='hatch'))
