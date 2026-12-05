#!/usr/bin/env python3
"""Draw REAL Excalidraw figures from a short JSON spec file.

    python3 scripts/ve.py <spec.json> [spec2.json ...] [--out DIR] [--col N] [--lib file.excalidrawlib] [--open]
    python3 scripts/ve.py <spec.json> [--style sketch|clean|blueprint] [--target article|docs|slide|wide]
    python3 scripts/ve.py <spec.json> [--palette default|warm|slate|ocean|pastel|PATH] [--scale N]
    python3 scripts/ve.py <spec.json> [--transparent] [--frameless] [--standalone-svg] [--svg-only|--no-png]
    python3 scripts/ve.py <spec.json> [--validate|--dry-run] [--strict] [--json] [--watch]
    python3 scripts/ve.py <input> --from mermaid|compose|sql|auto [--emit-spec PATH|-] [--out DIR] [--dry-run]
    python3 scripts/ve.py <spec.json> --studio [--port 4321] [--style S] [--palette P] [--open]
    python3 scripts/ve.py --check            check Python, Node, bundle freshness, Playwright, Chromium
    python3 scripts/ve.py --icons            list the available brand logos and vector icons
    python3 scripts/ve.py --presets          list the 17-domain technical presets for `t: "node"`
    python3 scripts/ve.py a.json b.json --page out.html|out.pdf [--title T] [--caption C]
                                             every figure on one page, each under its spec's "caption"
    python3 scripts/ve.py a.json --extract-labels en   write a.en.labels.json (label -> translation)
    python3 scripts/ve.py a.json --lang en             render a-en.* with those labels, spec unchanged

Each spec produces four files with the same name (or two with --svg-only / --no-png):
    <name>.excalidraw   source scene; drop it on excalidraw.com to keep editing
    <name>.svg          static SVG: colors are var(--token), text is Patrick Hand, digits Nunito
    <name>-light.png    preview in the 666px column (--col N for another width), light theme   <- you MUST open and look
    <name>-dark.png     same, dark theme                           <- you MUST open and look

Full spec syntax: references/spec.md. Uses the same @excalidraw/excalidraw library as the
site build (.cache/ve.bundle.js). Only READS engine/; changes nothing in the repo.
Exits 1 on a hard error (✗ lines, or • lines under --strict) or a missing dependency, 0 otherwise.
"""
from __future__ import annotations

import pathlib
import sys

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_core as _vc  # noqa: E402
import ve_lint as _vl  # noqa: E402
import ve_render as _vr  # noqa: E402
from ve_core import (  # noqa: E402, F401
    ACCENT, CAN, CANH_CHU, CANH_NEN, CAU_TRUC, CHU_MIN, CHU_NEN, FRAGS, GOC, GOC_WEB,
    GROUPED_MACROS, HACH_HEP, HEAD, INSTALL, LIT, MACRO, MACROS, MAU, NEN, PRESETS, ROOT,
    SEMANTIC_SWIM_KINDS, SHAPES, SKILL, STRATEGIES, STYLE_PRESETS, STYLES, T, TARGETS,
    TINT_TEXT_FAILS, TINT_TEXT_MIN, VAUTO, VC, VCONN, VEXT, VLAY, VS, Loi, RenderContext, _DAU_VIET,
    _body_box_of, _box_co_icon, _cat_doan_hcn, _chu, _chua_dich, _co_phan_tu, _dai_ra,
    _dau, _duong, _engine_icons, _hachure_ro, _khung, _kiem_goc, _load_labels, _mau_nhan,
    _obstacles, _seq_actor_spec, _tach_files, _tag_group, _ten, _tuong_phan, _xuyen,
    apply_ctx_to_module, build_spec, cao_chu, cat, chet, ctx_from_module, default_palette,
    dich, els0_nhan, file_nhan, lui, m_ai, m_axis, m_badge, m_bar, m_boundary, m_brace, m_bubble,
    m_bucket, m_bus, m_c4, m_cache, m_card, m_cells, m_check, m_cloud, m_cloudzone, m_cluster,
    m_code, m_cross, m_db, m_doc, m_donut, m_eip, m_end, m_entity, m_flow, m_frame, m_gantt,
    m_gateway, m_grid, m_group, m_icon, m_k8s, m_lake, m_lanes, m_ledger, m_legend, m_mindmap,
    m_monitor, m_net, m_node, m_note, m_person, m_pipe, m_plot, m_queue, m_rack, m_repo, m_ring,
    m_row, m_sequence, m_service, m_span, m_stack, m_start, m_state, m_steps, m_sticky,
    m_swimlane, m_table, m_tree, m_uml, m_window, mau, mep, nap, nen,
    rong_chu, rut_nhan, tam,
)
from ve_lint import (  # noqa: E402, F401
    DO, PAYLOAD, _FILL_BY_HEX, _QUY_MO, _QUY_MO_RE, _SO_RE, _TOK_BY_HEX, _bo_qua_thuoc,
    _cat, _goi_y_duong, _mono_that, _quy_mo, _ra_vao, _so, _synth_conv, _trong_da_giac,
    _vung, duong_doc, so_voi_nguon,
)
from ve_render import (  # noqa: E402, F401
    DIGIT_FONT, JS, JS_INIT_RENDERER, TRANG, XEM, XEM_FRAMELESS, XEM_SHELL, _dry_run_job,
    _font_css, _init_browser_pages, _khong_chay, _launch, _mtimes, _phuc_vu,
    _prepare_spec, _resolve_spec_palette, _swap_exca_sentinels, _swap_svg_attr_hex,
    _watch_deps, code_bg_rects, digits_to_tspans, mask_rects_to_paths, mo, render_spec,
)

# ───────────────────────── legacy mutable module globals ─────────────────────────
# Preserved for 100% backward compatibility with scripts/tests that mutate `ve.<GLOBAL>`.
# Isolated callers should pass `ctx=RenderContext(...)` instead; module globals are ignored
# and untouched whenever an explicit `ctx` is supplied.
X = None
_ENG_ICONS = None
_ICONS = None
LIBS = _vc.LIBS
ICON_STYLE = 'brand'
STYLE = 'sketch'
COT = _vc.COT
MAN_CAO = _vc.MAN_CAO
MAN_RONG = _vc.MAN_RONG
ELBOW_RADIUS = 0
AUTO_ROUTE = False
AUTO_SPREAD = True
LINE_JUMPS = False
TRANSPARENT_PNG = False
FRAMELESS_PNG = False
STANDALONE_SVG = False
PALETTE = default_palette()
SCALE = 1
SVG_ONLY = False


# ───────────────────────── context-synced backward-compatible facade ─────────────────────────
def _engine():
    """Load engine/excalidraw.py lazily into `ve.X` (preserves monkeypatching `ve.X = None`)."""
    global X
    if X is None:
        X = _vr._load_engine()
        _vr.X = X
    return X


def _nap_icon(libs=None, *, ctx=None):
    if ctx is not None or libs is not None:
        return _vc._nap_icon(libs=libs, ctx=ctx)
    active = _vc._ACTIVE_CTX.get()
    if active is not None:
        return _vc._nap_icon(ctx=active)
    return _vc._nap_icon(libs=LIBS)


def _vc_ctx(ctx=None):
    active = ctx if ctx is not None else (_vc._ACTIVE_CTX.get() or ctx_from_module(sys.modules[__name__]))
    return _vc._vc_ctx(active)


def bung(els, *, ctx=None):
    active = ctx if ctx is not None else (_vc._ACTIVE_CTX.get() or ctx_from_module(sys.modules[__name__]))
    return _vc.bung(els, ctx=active)


def dung(spec_els, *, ctx=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vc.dung(spec_els, ctx=active)


def ngang_ve(e, *, style=None, ctx=None):
    if style is None and ctx is None:
        return _vl.ngang_ve(e, style=STYLE)
    return _vl.ngang_ve(e, style=style, ctx=ctx)


def soat(conv, hinh, lint_arrows, goc, sk=(), strat=None, spec_raw=None, *, ctx=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vl.soat(conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=active)


def kich_thuoc(conv, w, h, cot, max_w=None, max_h=None, *, ctx=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vl.kich_thuoc(conv, w, h, cot, max_w=max_w, max_h=max_h, ctx=active)


def embed_standalone_tokens(svg, pal=None, *, ctx=None):
    if pal is None and ctx is None:
        pal = PALETTE
    return _vr.embed_standalone_tokens(svg, pal=pal, ctx=ctx)


def trang(hinh, out, title, caption, lang, pal=None, *, ctx=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vr.trang(hinh, out, title, caption, lang, pal=pal, ctx=active)


def kiem_tra():
    return _vr.kiem_tra(engine_fn=_engine)


def ve(pg, base, ten, els, ra, strat=None, nguon=None, them_nhac=(), *,
       preview_pg=None, strict=False, precomputed=None, json_records=None, ctx=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vr.ve(pg, base, ten, els, ra, strat, nguon, them_nhac,
                  preview_pg=preview_pg, strict=strict, precomputed=precomputed,
                  json_records=json_records, ctx=active, engine_fn=_engine)


def _apply_cfg(cfg):
    """Legacy helper: mirror a prepared config dict or RenderContext onto module globals."""
    active = cfg if isinstance(cfg, RenderContext) else RenderContext.from_dict(cfg)
    apply_ctx_to_module(active, sys.modules[__name__])


def chay(co, specs, *, ctx=None):
    return _vr.chay(co, specs, ctx=ctx, engine_fn=_engine, legacy_mod=sys.modules[__name__])


# ───────────────────────── CLI parsing & entrypoint ─────────────────────────
CO = {'--out': 1, '--col': 1, '--lib': 1, '--lang': 1, '--extract-labels': 1, '--page': 1, '--title': 1, '--caption': 1,
      '--source': 1, '--style': 1, '--target': 1, '--scale': 1, '--palette': 1,
      '--from': 1, '--emit-spec': 1, '--port': 1,
      '--icons': 0, '--presets': 0, '--check': 0, '--open': 0,
      '--transparent': 0, '--frameless': 0, '--standalone-svg': 0,
      '--validate': 0, '--dry-run': 0, '--strict': 0, '--watch': 0, '--studio': 0,
      '--svg-only': 0, '--no-png': 0, '--json': 0}


def doc_co(args):
    """Split argv into (flags, spec paths). Unknown flags and missing values are errors, not tracebacks."""
    co, specs, i = {'--lib': []}, [], 0
    end_flags = False
    while i < len(args):
        a = args[i]
        if end_flags:
            specs.append(a)
            i += 1
            continue
        if a == '--':
            end_flags = True
            i += 1
            continue
        if a == '-o':
            a = '--out'
        if not a.startswith('--'):
            specs.append(a)
            i += 1
            continue
        eq_val = None
        if '=' in a:
            flag, eq_val = a.split('=', 1)
            if flag in CO and CO[flag]:
                a = flag
        if a not in CO:
            chet(f"unknown option {a}. Options: {' '.join(CO)}{VS._suggest(a, CO)}")
        elif CO[a]:
            if eq_val is not None:
                val = eq_val
            else:
                if i + 1 >= len(args) or args[i + 1].startswith('--'):
                    chet(f'{a} needs a value' + (': the source text file. A spec with a "source" key is already checked'
                                                 ' against that file, no flag needed' if a == '--source' else ''))
                i += 1
                val = args[i]
            if a == '--lib':
                co[a].append(val)
            else:
                co[a] = val
        else:
            co[a] = True
        i += 1
    return co, specs


def main():
    args = sys.argv[1:]
    if not args or '-h' in args or '--help' in args:
        print(__doc__)
        return 0
    try:
        return chay(*doc_co(args))
    except Loi as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
