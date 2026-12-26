#!/usr/bin/env python3
"""Draw REAL Excalidraw figures from a short JSON, YAML, or compact .ve DSL spec file.

    python3 scripts/ve.py <spec.json|spec.yaml|spec.ve> [...] [--out DIR] [--col N] [--config PATH] [--lib file.excalidrawlib] [--open]
    python3 scripts/ve.py <spec> [--style sketch|clean|blueprint|modern-saas|whiteboard|polished|hatch|colorful] [--target article|docs|slide|wide|og]
    python3 scripts/ve.py <spec> --looks     one picture of the figure in four styles, to choose a style by eye
    python3 scripts/ve.py <spec> [--palette NAME|PATH] [--scale N]
    python3 scripts/ve.py <spec> [--transparent] [--frameless] [--standalone-svg] [--interactive] [--svg-only|--no-png]
    python3 scripts/ve.py <spec> [--validate|--dry-run] [--strict] [--aws-check] [--json] [--watch] [--emit-dsl [PATH|-]]
    python3 scripts/ve.py <spec> --fix [--fix-in-place|-o PATH] [--fix-aggressive] [--dry-run] [--json]
    python3 scripts/ve.py <spec> --daemon [--daemon-idle-timeout 300] | --daemon-start|--daemon-stop|--daemon-status
    python3 scripts/ve.py --sync-md <doc.md> [...] [--assets-dir DIR] [--include-mermaid] [--md-format png|svg] [--md-dialect github|obsidian|slidev|marp|docusaurus] [--check] [--dry-run] [--force] [--collapse-source]
    python3 scripts/ve.py <input> --from mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|cloudformation|otel|excalidraw|drawio|dot|dbml|auto [--emit-spec PATH|-] [--emit-dsl [PATH|-]] [--out DIR] [--dry-run]
    python3 scripts/ve.py --diff <old> <new> [--from FMT] [--diff-hide-unchanged] [--diff-title T] [--emit-spec PATH|-] [--dry-run]
    python3 scripts/ve.py --diff-git <revA..revB:path> [--diff-hide-unchanged] [--emit-spec PATH|-] [--dry-run]
    python3 scripts/ve.py <spec> --sync-layout <file.excalidraw> [--in-place|-o PATH] [--no-sync-size] [--detach-relative] [--dry-run]
    python3 scripts/ve.py <spec> --steps [--steps-dim] [--steps-html|--no-steps-html] [--steps-pptx [--pptx-theme light|dark] [--pptx-aspect 16:9|4:3]] [--steps-apng] [--steps-gif] [--anim-delay MS] [--animate [flow|pulse|steps]] [--out DIR]
    python3 scripts/ve.py --scan <repo_dir> [--scan-render] [--scan-html] [--scan-max-modules 14] [--scan-diagrams overview,erd] [-o DIR] [--dry-run] [--json]
    python3 scripts/ve.py --upgrade-dir <repo_dir> [--out DIR] [--upgrade-preview] [--upgrade-fix] [--max-preview 20] [--dry-run] [--json]
    python3 scripts/ve.py --audit-visual <light.png> [dark.png] [--json]   |   <spec> --audit-visual [--strict] [--json]
    python3 scripts/ve.py --visual-diff <baseline.png> <current.png> [-o diff.png] [--visual-tol 8] [--visual-max-diff 0.5] [--json]
    python3 scripts/ve.py --visual-diff-dir <baseline_dir> <candidate_dir> [--out-diff-dir DIR] [--visual-diff-threshold 0.5] [--visual-tol 8] [--json]
    python3 scripts/ve.py <spec> --studio [--port 4321] [--style S] [--palette P] [--open]
    python3 scripts/ve.py --check            check Python, Node, bundle freshness, Playwright, Chromium
    python3 scripts/ve.py --explain [NAME ...]  the part of references/spec.md about an element type, key or section
    python3 scripts/ve.py --icons [WORD ...]    the brand logos and vector icons, all or those that match
    python3 scripts/ve.py --presets [WORD ...]  the 22-domain technical presets for `t: "node"`, all or those that match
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
    ACCENT, CAN, CANH_CHU, CANH_NEN, CAU_TRUC, CHU_MIN, CHU_NEN, COLOR_ALIASES, FRAGS, GOC, GOC_WEB,
    GROUPED_MACROS, HACH_HEP, HEAD, INSTALL, LIT, MACRO, MACROS, MAU, NEN, PRESETS, ROOT,
    SEMANTIC_SWIM_KINDS, SHAPES, SKILL, STRATEGIES, STYLE_PRESETS, STYLES, T, TARGETS,
    TINT_TEXT_FAILS, TINT_TEXT_MIN, VALID_CANVAS_BGS, VALID_COLOR_MODES, VALID_VARIANTS, VAUTO, VC, VCLD, VCONN, VEXT, VLAY, VS, Loi, RenderContext, _DAU_VIET,
    _body_box_of, _box_co_icon, _cat_doan_hcn, _chu, _chua_dich, _co_phan_tu, _dai_ra,
    _dau, _duong, _engine_icons, _hachure_ro, _khung, _kiem_goc, _load_labels, _mau_nhan,
    _obstacles, _seq_actor_spec, _tach_files, _tag_group, _ten, _tuong_phan, _xuyen,
    apply_ctx_to_module, build_spec, cao_chu, cat, chet, ctx_from_module, default_palette,
    dich, els0_nhan, extract_element_meta, file_nhan, lui, m_actor, m_ai, m_axis, m_badge, m_banner, m_bar, m_boundary, m_brace, m_bubble,
    m_bucket, m_bus, m_c4, m_cache, m_card, m_cells, m_check, m_chevron, m_cloud, m_cloudsvc, m_cloudzone, m_cluster,
    m_code, m_comparison, m_cross, m_cylinder, m_db, m_doc, m_donut, m_eip, m_end, m_entity, m_flow, m_frame, m_funnel,
    m_gantt, m_gateway, m_grid, m_group, m_hexagon, m_icon, m_isostack, m_k8s, m_lake, m_lanes, m_ledger, m_legend,
    m_matrix, m_mindmap, m_monitor, m_net, m_node, m_note, m_octagon, m_parallelogram, m_person, m_pipe, m_plot, m_queue,
    m_rack, m_repo, m_ring, m_row, m_sankey, m_sequence, m_service, m_span, m_stack, m_stadium, m_start,
    m_state, m_steps, m_sticky, m_swimlane, m_table, m_trace, m_trapezoid, m_tree, m_uml, m_window,
    m_wireframe, mau, mep, nap, nen, resolve_color_token,
    rong_chu, rut_nhan, tam, validate_link, validate_tooltip,
)
from ve_lint import (  # noqa: E402, F401
    DIAGNOSTIC_CODES, DO, PAYLOAD, Diagnostic, _FILL_BY_HEX, _QUY_MO, _QUY_MO_RE, _SO_RE,
    _TOK_BY_HEX, _bo_qua_thuoc, _cat, _goi_y_duong, _mono_that, _quy_mo, _ra_vao, _so,
    _synth_conv, _trong_da_giac, _vung, duong_doc, so_voi_nguon,
)
from ve_render import (  # noqa: E402, F401
    CO, DIGIT_FONT, JS, JS_INIT_RENDERER, TRANG, XEM, XEM_FRAMELESS, XEM_SHELL, _dry_run_job,
    _font_css, _init_browser_pages, _khong_chay, _launch, _mtimes, _phuc_vu,
    _prepare_spec, _resolve_spec_palette, _swap_exca_sentinels, _swap_svg_attr_hex,
    _watch_deps, code_bg_rects, digits_to_tspans, doc_co, mask_rects_to_paths, mo, render_spec,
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
COLOR_MODE = 'minimal'
CANVAS_BG = 'plain'
VARIANT = 'silhouette'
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


def soat(conv, hinh, lint_arrows, goc, sk=(), strat=None, spec_raw=None, *, ctx=None, diagnostics_out=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vl.soat(
        conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=active,
        diagnostics_out=diagnostics_out,
    )


def soat_diagnostics(conv, hinh, lint_arrows, goc, sk=(), strat=None, spec_raw=None, *, ctx=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vl.soat_diagnostics(conv, hinh, lint_arrows, goc, sk, strat, spec_raw=spec_raw, ctx=active)


def kich_thuoc(conv, w, h, cot, max_w=None, max_h=None, *, ctx=None, diagnostics_out=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vl.kich_thuoc(
        conv, w, h, cot, max_w=max_w, max_h=max_h, ctx=active,
        diagnostics_out=diagnostics_out,
    )


def kich_thuoc_diagnostics(conv, w, h, cot, max_w=None, max_h=None, *, ctx=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vl.kich_thuoc_diagnostics(conv, w, h, cot, max_w=max_w, max_h=max_h, ctx=active)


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
       preview_pg=None, strict=False, precomputed=None, json_records=None, ctx=None, animate=None, stream=None):
    active = ctx if ctx is not None else ctx_from_module(sys.modules[__name__])
    return _vr.ve(pg, base, ten, els, ra, strat, nguon, them_nhac,
                  preview_pg=preview_pg, strict=strict, precomputed=precomputed,
                  json_records=json_records, ctx=active, engine_fn=_engine, animate=animate, stream=stream)


def _apply_cfg(cfg):
    """Legacy helper: mirror a prepared config dict or RenderContext onto module globals."""
    active = cfg if isinstance(cfg, RenderContext) else RenderContext.from_dict(cfg)
    apply_ctx_to_module(active, sys.modules[__name__])


def chay(co, specs, *, ctx=None):
    return _vr.chay(co, specs, ctx=ctx, engine_fn=_engine, legacy_mod=sys.modules[__name__])


# ───────────────────────── CLI entrypoint ─────────────────────────
def main(argv: list[str] | None = None) -> int:
    return _vr.main(argv=argv, help_text=__doc__, engine_fn=_engine, legacy_mod=sys.modules[__name__])


if __name__ == '__main__':
    sys.exit(main())
