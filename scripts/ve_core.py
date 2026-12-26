"""Core compilation engine, RenderContext, geometry primitives, macros, and i18n for `scripts/ve.py`.

All mutable configuration is encapsulated in the `RenderContext` dataclass so callers can
compile and lint specs in complete isolation via `dung(els, ctx=...)` and `build_spec(spec, ctx=...)`
without touching module-level global state.
"""
from __future__ import annotations

import contextvars
import copy
from dataclasses import dataclass, field
import json
import math
import pathlib
import re
import sys

SKILL = pathlib.Path(__file__).resolve().parents[1]
# Find the root directory containing engine/: either standalone repo (engine/ beside SKILL.md)
# or installed inside .claude/skills/ of a larger project (engine/ at the project root).
ROOT = next((p for p in (SKILL, *SKILL.parents) if (p / 'engine' / 'excalidraw.py').exists()),
            SKILL.parents[min(2, len(SKILL.parents) - 1)])

_ENG_DIR = str(ROOT / 'engine')
if _ENG_DIR not in sys.path:
    sys.path.insert(0, _ENG_DIR)
_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import theme as T  # noqa: E402
import ve_autolayout as VAUTO  # noqa: E402
import ve_cloud as VCLD  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_extended as VEXT  # noqa: E402
import ve_fs_guard as VFS  # noqa: E402
import ve_isometric as VISO  # noqa: E402
import ve_layout as VLAY  # noqa: E402
import ve_metrics as VM  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_svg_sanitize as VSAN  # noqa: E402


# ───────────────────────── constants & presets ─────────────────────────
_REQ_FILE = SKILL / 'requirements.txt'
INSTALL = (
    f'{sys.executable} -m pip install -r "{_REQ_FILE}" && {sys.executable} -m playwright install chromium'
    if _REQ_FILE.is_file()
    else f'{sys.executable} -m pip install playwright && {sys.executable} -m playwright install chromium'
)
GOC_WEB = 'http://ve.local'      # pages load from here; no request leaves the browser

COT = 666            # content column width at the viewport precheck.py measures
CHU_MIN = 8.0        # px on screen, same threshold as the precheck.py gate
CHU_NEN = 12.0       # below this: reminder, not an error
LE_XUAT = 10.0       # units Excalidraw leaves around an exported scene
MAN_CAO = 900        # px on screen: one laptop screen
MAN_RONG = 888       # units: COT / 0.75, past "about 800" by enough that text shrinks to 3/4

TARGETS = {
    'article': {'col': 666,  'max_w': 888,  'max_h': 900},
    'docs':    {'col': 1040, 'max_w': 1280, 'max_h': 960},
    'slide':   {'col': 1180, 'max_w': 1280, 'max_h': 680},
    'wide':    {'col': 1200, 'max_w': 1440, 'max_h': 960},
    'og':      {'col': 1200, 'max_w': 1200, 'max_h': 630},
}

STYLE_PRESETS = {
    'sketch':      {'rough': 1, 'sharp': False, 'elbow_radius': 0,  'hand_font': True,  'default_shadow': False,  'default_canvas_bg': 'plain',    'default_surface': 'flat',     'default_elevation': 0, 'default_font_preset': 'auto',      'default_label_style': 'plain'},
    'clean':       {'rough': 0, 'sharp': False, 'elbow_radius': 10, 'hand_font': False, 'default_shadow': False,  'default_canvas_bg': 'plain',    'default_surface': 'flat',     'default_elevation': 0, 'default_font_preset': 'auto',      'default_label_style': 'plain'},
    'blueprint':   {'rough': 0, 'sharp': True,  'elbow_radius': 4,  'hand_font': False, 'default_shadow': False,  'default_canvas_bg': 'plain',    'default_surface': 'flat',     'default_elevation': 0, 'default_font_preset': 'auto',      'default_label_style': 'plain'},
    'modern-saas': {'rough': 0, 'sharp': False, 'elbow_radius': 12, 'hand_font': False, 'default_shadow': 'soft', 'default_canvas_bg': 'dot-grid', 'default_surface': 'flat',     'default_elevation': 0, 'default_font_preset': 'auto',      'default_label_style': 'plain'},
    'whiteboard':  {'rough': 2, 'sharp': False, 'elbow_radius': 0,  'hand_font': True,  'default_shadow': False,  'default_canvas_bg': 'plain',    'default_surface': 'flat',     'default_elevation': 0, 'default_font_preset': 'auto',      'default_label_style': 'plain'},
    'polished':    {'rough': 0, 'sharp': False, 'elbow_radius': 12, 'hand_font': False, 'default_shadow': False,  'default_canvas_bg': 'dot-grid', 'default_surface': 'gradient', 'default_elevation': 1, 'default_font_preset': 'technical', 'default_label_style': 'auto-halo'},
    # Two looks after Excalidraw's own libraries: hatched blocks with coloured icon tiles, and solid pastel blocks.
    'hatch':       {'rough': 1, 'sharp': False, 'elbow_radius': 10, 'hand_font': True,  'default_shadow': False,  'default_canvas_bg': 'plain',    'default_surface': 'hatch',    'default_elevation': 0, 'default_font_preset': 'auto',      'default_label_style': 'plain',
                    'default_palette': 'excalidraw', 'default_color_mode': 'role', 'default_variant': 'tile', 'default_icon_style': 'vector'},
    'colorful':    {'rough': 1, 'sharp': False, 'elbow_radius': 10, 'hand_font': True,  'default_shadow': False,  'default_canvas_bg': 'plain',    'default_surface': 'flat',     'default_elevation': 0, 'default_font_preset': 'auto',      'default_label_style': 'plain',
                    'default_palette': 'excalidraw', 'default_color_mode': 'role', 'default_auto_legend': True},
}
STYLES = tuple(STYLE_PRESETS.keys())
# RenderContext fields a style may bring: (key in STYLE_PRESETS, value of every style that does not say)
_STYLE_BRINGS = {
    'palette': ('default_palette', 'default'),
    'color_mode': ('default_color_mode', 'minimal'),
    'variant': ('default_variant', 'silhouette'),
    'icon_style': ('default_icon_style', 'brand'),
    'auto_legend': ('default_auto_legend', False),
}
VALID_CANVAS_BGS: tuple[str, ...] = ('plain', 'dot-grid', 'grid', 'blueprint')
VALID_VARIANTS: tuple[str, ...] = VCLD.VALID_VARIANTS
VALID_SURFACES: tuple[str, ...] = ('flat', 'gradient', 'glass', 'hatch')
VALID_FONT_PRESETS: tuple[str, ...] = ('auto', 'sketch', 'technical', 'editorial', 'mono-tech')
_FONT_WEIGHT_MAP: dict[str, str] = {
    'normal': '400', 'regular': '400', '400': '400',
    'medium': '500', '500': '500',
    'semibold': '600', '600': '600',
    'bold': '700', '700': '700',
}
PRESETS = VC.PRESETS

MAU = dict(T.LIGHT)
NEN = dict(T.FILL_LIGHT, **{'fill-soft': T.LIGHT['fill-soft']})
# Code block: dark background in BOTH themes. The hex of --pre-bg equals --ink in the light
# theme, so it cannot go through tokenize(); use two sentinel hexes and swap them by hand first.
CANH_NEN, CANH_CHU = '#0B1021', '#DDE7F7'
# Literal object colors (a dark moth, a soot-black trunk, white paper): same value in BOTH themes,
# because the figure's meaning is that brightness. Every other token flips in the dark theme.
LIT = {'lit-dark': T.UI_TOKENS['lit-dark'][0], 'lit-light': T.UI_TOKENS['lit-light'][0]}
SHAPES = ('box', 'ellipse', 'diamond')
_EXTENDED_TOKEN_FALLBACK = {
    'orange': 'heap',
    'cyan': 'l3',
    'emerald': 'node',
    'indigo': 'l7',
    'magenta': 'hot',
    'gold': 'warn',
}
COLOR_ALIASES = {
    # Intuitive hue aliases
    'blue': 'l4',
    'teal': 'l3',
    'sky': 'cyan',
    'green': 'node',
    'purple': 'l6',
    'violet': 'l7',
    'red': 'err',
    'amber': 'warn',
    'pink': 'hot',
    'rose': 'magenta',
    'brown': 'heap',
    'slate': 'l2',
    'gray': 'muted',
    'grey': 'muted',
    'yellow': 'gold',
    # Semantic cloud & architecture role aliases
    'compute': 'orange',
    'storage': 'emerald',
    'database': 'indigo',
    'network': 'l7',
    'integration': 'magenta',
    'security': 'err',
    'analytics': 'l3',
    'ai': 'l6',
    'aws': 'orange',
    'gcp': 'l4',
    'azure': 'cyan',
    'k8s': 'indigo',
    'kubernetes': 'indigo',
}
ACCENT = {
    'l3', 'l4', 'l6', 'l7', 'err', 'warn', 'node', 'heap', 'hot',
    'orange', 'cyan', 'emerald', 'indigo', 'magenta', 'gold',
}
VALID_COLOR_MODES = ('minimal', 'cloud', 'provider', 'tier', 'role')


def resolve_color_token(v):
    """Resolve friendly/semantic color aliases and graceful fallback for older host engine/theme.py."""
    if not isinstance(v, str):
        return v
    tok = COLOR_ALIASES.get(v, v)
    if tok in _EXTENDED_TOKEN_FALLBACK and tok not in MAU:
        tok = _EXTENDED_TOKEN_FALLBACK[tok]
    return tok

STRATEGIES = {
    # technical
    'process-flow': {'order': True}, 'interaction': {}, 'incident': {'order': True},
    'vulnerability': {'order': True, 'payload': 'hard'}, 'architecture': {}, 'mechanism': {},
    'data-model': {}, 'decision': {},
    # knowledge, notes, ideas, everyday life
    'concept': {'order': True}, 'knowledge-summary': {'relation': True, 'parts': 9},
    'note': {'parts': 9}, 'life-problem': {'relation': True}, 'idea': {'relation': True},
}


def _tuong_phan(a, b):
    """WCAG contrast ratio of two hex colors."""
    def lum(h):
        c = [int(h.lstrip('#')[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    x, y = sorted((lum(a), lum(b)))
    return (y + 0.05) / (x + 0.05)


# (light tint hex, light text hex) of every token whose text is under 3.5:1 on its own tint in either theme.
TINT_TEXT_MIN = 3.5
TINT_TEXT_FAILS = {
    (T.FILL_TOKENS[f'fill-{k}'][0].lower(), T.TOKENS[k][0].lower()): k
    for k in T.TOKENS if f'fill-{k}' in T.FILL_TOKENS
    and min(_tuong_phan(T.TOKENS[k][i], T.FILL_TOKENS[f'fill-{k}'][i]) for i in (0, 1)) < TINT_TEXT_MIN}


class Loi(SystemExit):
    pass


def chet(msg):
    raise Loi(f'✗ {msg}')


# ───────────────────────── RenderContext ─────────────────────────
def default_palette() -> dict:
    """Return a fresh default (un-overridden) palette mapping."""
    return {'name': 'default', 'tokens': {}, 'fills': {}}


def _style_brings(style: str, name: str, base: RenderContext | None = None):
    """What `style` gives the context field `name`, unless `base` holds a value its own style did not bring."""
    key, plain = _STYLE_BRINGS[name]
    if base is not None:
        cur = getattr(base, name)
        if (cur.get('name') if isinstance(cur, dict) else cur) != STYLE_PRESETS[base.style].get(key, plain):
            return copy.deepcopy(cur)
    return STYLE_PRESETS.get(style, {}).get(key, plain)


@dataclass
class RenderContext:
    """Isolated configuration for compiling, linting, and rendering a diagram.

    Passing a `RenderContext` instance into `dung()`, `soat()`, `ve()`, `build_spec()`,
    or `render_spec()` runs completely free of global state reads or mutations.
    """
    style: str = 'sketch'
    target: str = 'article'
    cot: int | None = None
    max_w: int | None = None
    max_h: int | None = None
    icon_style: str | None = None
    elbow_radius: int | None = None
    auto_route: bool = False
    auto_spread: bool = True
    line_jumps: bool = False
    transparent_png: bool = False
    frameless_png: bool = False
    standalone_svg: bool = False
    palette: dict | str | None = None
    color_mode: str | None = None
    canvas_bg: str | None = None
    variant: str | None = None
    surface: str | None = None
    elevation: int | None = None
    font_preset: str | None = None
    auto_legend: bool | str | None = None
    header: dict | str | None = None
    footer: dict | str | None = None
    scale: float = 1.0
    svg_only: bool = False
    libs: list[str] = field(default_factory=list)
    layout: str | dict | None = None
    layout_gap: float | None = None
    layout_rank_gap: float | None = None
    layout_align: str | None = None
    aws_lint: bool = True
    aws_check: bool = False
    doc_title: str | None = None
    _icons_cache: dict | None = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if self.style not in STYLE_PRESETS:
            chet(f"style '{self.style}' is not valid. Use: {' '.join(STYLES)}")
        if self.target not in TARGETS:
            chet(f"target '{self.target}' is not valid. Use: {' '.join(TARGETS)}")
        for name in _STYLE_BRINGS:
            if getattr(self, name) is None:
                setattr(self, name, _style_brings(self.style, name))
        if self.icon_style not in ('brand', 'vector', 'none'):
            chet(f"iconStyle '{self.icon_style}' is not valid. Use: brand vector none")
        if self.color_mode not in VALID_COLOR_MODES:
            chet(f"colorMode '{self.color_mode}' is not valid. Use: {' '.join(VALID_COLOR_MODES)}")
        if self.canvas_bg is None:
            self.canvas_bg = STYLE_PRESETS[self.style].get('default_canvas_bg', 'plain')
        elif self.canvas_bg not in VALID_CANVAS_BGS:
            chet(f"canvasBg '{self.canvas_bg}' is not valid. Use: {' '.join(VALID_CANVAS_BGS)}")
        if self.variant not in VALID_VARIANTS:
            chet(f"variant '{self.variant}' is not valid. Use: {' '.join(VALID_VARIANTS)}")
        if self.surface is None:
            self.surface = STYLE_PRESETS[self.style].get('default_surface', 'flat')
        elif self.surface not in VALID_SURFACES:
            chet(f"surface '{self.surface}' is not valid. Use: {' '.join(VALID_SURFACES)}")
        if self.elevation is None:
            self.elevation = int(STYLE_PRESETS[self.style].get('default_elevation', 0))
        else:
            ev = 1 if self.elevation is True else (0 if self.elevation is False else self.elevation)
            if not isinstance(ev, int) or isinstance(ev, bool) or not (0 <= ev <= 3):
                chet(f"elevation '{self.elevation}' is not valid. Use: 0 1 2 3")
            self.elevation = ev
        if self.font_preset is None:
            self.font_preset = STYLE_PRESETS[self.style].get('default_font_preset', 'auto')
        elif self.font_preset not in VALID_FONT_PRESETS:
            chet(f"fontPreset '{self.font_preset}' is not valid. Use: {' '.join(VALID_FONT_PRESETS)}")
        if not isinstance(self.auto_legend, bool) and self.auto_legend not in ('bottom', 'right'):
            chet(f"autoLegend '{self.auto_legend}' is not valid. Use: true false bottom right")
        tcfg = TARGETS[self.target]
        if self.cot is None:
            self.cot = tcfg['col']
        if self.max_w is None:
            self.max_w = tcfg['max_w']
        if self.max_h is None:
            self.max_h = tcfg['max_h']
        if self.elbow_radius is None:
            self.elbow_radius = STYLE_PRESETS[self.style]['elbow_radius']
        if isinstance(self.palette, str):
            self.palette = VS.load_palette(self.palette, chet)
        elif isinstance(self.palette, dict):
            self.palette = VS._normalize_custom_palette(self.palette, str(self.palette.get('name', 'inline')), chet)
        else:
            chet(f"palette must be a string or dict, got {type(self.palette).__name__}")
        try:
            sc = float(self.scale)
        except (TypeError, ValueError):
            chet(f"--scale takes a number between 0.5 and 4, got '{self.scale}'")
        if not math.isfinite(sc) or not (0.5 <= sc <= 4.0):
            chet(f"--scale must be a finite number between 0.5 and 4, got '{self.scale}'")
        self.scale = sc
        self.libs = list(self.libs)

    @property
    def style_cfg(self) -> dict:
        return STYLE_PRESETS[self.style]

    @property
    def default_rough(self) -> int:
        return STYLE_PRESETS[self.style]['rough']

    @property
    def default_sharp(self) -> bool:
        return STYLE_PRESETS[self.style]['sharp']

    @property
    def is_sketch(self) -> bool:
        if self.font_preset == 'sketch':
            return True
        if self.font_preset in ('technical', 'editorial', 'mono-tech'):
            return False
        return bool(STYLE_PRESETS[self.style].get('hand_font', self.style == 'sketch'))

    def copy(self, **overrides) -> RenderContext:
        data = self.to_dict()
        if 'style' in overrides and 'elbow_radius' not in overrides:
            data['elbow_radius'] = None
        if 'style' in overrides and 'canvas_bg' not in overrides:
            data['canvas_bg'] = None
        if 'style' in overrides and 'surface' not in overrides:
            data['surface'] = None
        if 'style' in overrides and 'elevation' not in overrides:
            data['elevation'] = None
        if 'style' in overrides and 'font_preset' not in overrides:
            data['font_preset'] = None
        if 'style' in overrides:
            for name in _STYLE_BRINGS:
                data[name] = _style_brings(overrides['style'], name, self)
        if 'target' in overrides:
            for k in ('cot', 'max_w', 'max_h'):
                if k not in overrides:
                    data[k] = None
        data.update(overrides)
        return RenderContext(**data)

    def apply_style(self, name: str, *, update_elbow: bool = True) -> RenderContext:
        if name not in STYLE_PRESETS:
            chet(f"style '{name}' is not valid. Use: {' '.join(STYLES)}")
        for f in _STYLE_BRINGS:
            brought = _style_brings(name, f, self)
            setattr(self, f, VS.load_palette(brought, chet) if f == 'palette' and isinstance(brought, str) else brought)
        self.style = name
        if update_elbow:
            self.elbow_radius = STYLE_PRESETS[name]['elbow_radius']
        self.surface = STYLE_PRESETS[name].get('default_surface', 'flat')
        self.elevation = int(STYLE_PRESETS[name].get('default_elevation', 0))
        self.font_preset = STYLE_PRESETS[name].get('default_font_preset', 'auto')
        return self

    def apply_target(self, name: str, *, keep_cot: bool = False) -> RenderContext:
        if name not in TARGETS:
            chet(f"target '{name}' is not valid. Use: {' '.join(TARGETS)}")
        self.target = name
        tcfg = TARGETS[name]
        if not keep_cot:
            self.cot = tcfg['col']
        self.max_w = tcfg['max_w']
        self.max_h = tcfg['max_h']
        return self

    def to_dict(self) -> dict:
        return {
            'style': self.style,
            'target': self.target,
            'cot': self.cot,
            'max_w': self.max_w,
            'max_h': self.max_h,
            'icon_style': self.icon_style,
            'elbow_radius': self.elbow_radius,
            'auto_route': self.auto_route,
            'auto_spread': self.auto_spread,
            'line_jumps': self.line_jumps,
            'transparent_png': self.transparent_png,
            'frameless_png': self.frameless_png,
            'standalone_svg': self.standalone_svg,
            'palette': copy.deepcopy(self.palette),
            'color_mode': self.color_mode,
            'canvas_bg': self.canvas_bg,
            'variant': self.variant,
            'surface': self.surface,
            'elevation': self.elevation,
            'font_preset': self.font_preset,
            'auto_legend': self.auto_legend,
            'header': copy.deepcopy(self.header),
            'footer': copy.deepcopy(self.footer),
            'scale': self.scale,
            'svg_only': self.svg_only,
            'libs': list(self.libs),
            'layout': copy.deepcopy(self.layout),
            'layout_gap': self.layout_gap,
            'layout_rank_gap': self.layout_rank_gap,
            'layout_align': self.layout_align,
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> RenderContext:
        if not d:
            return cls()
        alias_map = {
            'col': 'cot',
            'iconStyle': 'icon_style',
            'elbowRadius': 'elbow_radius',
            'autoRoute': 'auto_route',
            'autoSpread': 'auto_spread',
            'jumps': 'line_jumps',
            'lineJumps': 'line_jumps',
            'transparent': 'transparent_png',
            'transparentPng': 'transparent_png',
            'frameless': 'frameless_png',
            'framelessPng': 'frameless_png',
            'standaloneSvg': 'standalone_svg',
            'colorMode': 'color_mode',
            'canvasBg': 'canvas_bg',
            'fontPreset': 'font_preset',
            'autoLegend': 'auto_legend',
            'svgOnly': 'svg_only',
            'layoutGap': 'layout_gap',
            'layoutRankGap': 'layout_rank_gap',
            'layoutAlign': 'layout_align',
        }
        valid_fields = {
            'style', 'target', 'cot', 'max_w', 'max_h', 'icon_style',
            'elbow_radius', 'auto_route', 'auto_spread', 'line_jumps',
            'transparent_png', 'frameless_png', 'standalone_svg',
            'palette', 'color_mode', 'canvas_bg', 'variant', 'surface', 'elevation', 'font_preset', 'auto_legend', 'header', 'footer',
            'scale', 'svg_only', 'libs',
            'layout', 'layout_gap', 'layout_rank_gap', 'layout_align',
        }
        kw = {}
        for k, v in d.items():
            tk = alias_map.get(k, k)
            if tk in valid_fields:
                kw[tk] = v
        if 'elbow_radius' not in kw:
            if d.get('corner') is not None:
                kw['elbow_radius'] = int(d['corner'])
            elif 'elbow' in d:
                kw['elbow_radius'] = 10 if d['elbow'] else 0
        return cls(**kw)

    @classmethod
    def from_spec(cls, spec: dict, *, cli_flags: dict | None = None,
                  cli_col: int | None = None, cli_pal: dict | None = None,
                  scale: float | None = None, svg_only: bool | None = None,
                  libs: list[str] | None = None, base_dir: pathlib.Path | None = None,
                  base_ctx: RenderContext | None = None,
                  root_dir: pathlib.Path | str | None = None) -> RenderContext:
        co = cli_flags or {}
        st = co.get('--style') or spec.get('style') or (base_ctx.style if base_ctx else 'sketch')
        if st not in STYLES:
            chet(f"style '{st}' is not valid. Use: {' '.join(STYLES)}")
        ic_style = spec['iconStyle'] if 'iconStyle' in spec else _style_brings(st, 'icon_style', base_ctx)
        if ic_style not in ('brand', 'vector', 'none'):
            chet(f"iconStyle '{ic_style}' is not valid. Use: brand vector none")
        tgt = co.get('--target') or spec.get('target') or (base_ctx.target if base_ctx else 'article')
        if tgt not in TARGETS:
            chet(f"target '{tgt}' is not valid. Use: {' '.join(TARGETS)}")
        tcfg = TARGETS[tgt]
        default_elbow = STYLE_PRESETS[st]['elbow_radius']
        if spec.get('corner') is not None:
            elbow_r = int(spec['corner'])
        elif 'elbow' in spec:
            elbow_r = 10 if spec['elbow'] else 0
        elif base_ctx is not None and not co.get('--style') and 'style' not in spec:
            elbow_r = base_ctx.elbow_radius
        else:
            elbow_r = default_elbow
        if cli_pal is not None:
            pal = cli_pal
        elif spec.get('palette'):
            pv = spec['palette']
            if isinstance(pv, str) and pv not in VS.PALETTES:
                if root_dir is not None:
                    eff_bdir = pathlib.Path(base_dir) if base_dir is not None else pathlib.Path(root_dir)
                    try:
                        resolved_pal = VFS.resolve_confined_path(
                            pv, base_dir=eff_bdir, root_dir=root_dir, label='palette'
                        )
                    except ValueError as exc:
                        chet(f"palette path escapes allowed root directory: {exc}")
                    pv = str(resolved_pal)
                elif not pathlib.Path(pv).is_file() and base_dir is not None:
                    rel = pathlib.Path(base_dir) / pv
                    if rel.is_file():
                        pv = str(rel)
            pal = VS.load_palette(pv, chet)
        else:
            pal = _style_brings(st, 'palette', base_ctx)
        cot_val = cli_col if cli_col is not None else (
            base_ctx.cot if (base_ctx is not None and 'target' not in spec and not co.get('--target')) else tcfg['col']
        )
        eff_scale = scale if scale is not None else (base_ctx.scale if base_ctx is not None else 1.0)
        eff_svg_only = bool(svg_only) if svg_only is not None else (base_ctx.svg_only if base_ctx is not None else False)
        inh_layout, inh_gap, inh_rgap, inh_align = _resolve_inherited_layout(spec, base_dir=base_dir, root_dir=root_dir)
        eff_layout = spec['layout'] if 'layout' in spec else (
            inh_layout if inh_layout is not None else (base_ctx.layout if base_ctx else None)
        )
        eff_lgap = spec['layoutGap'] if 'layoutGap' in spec else (
            inh_gap if inh_gap is not None else (base_ctx.layout_gap if base_ctx else None)
        )
        eff_lrgap = spec['layoutRankGap'] if 'layoutRankGap' in spec else (
            inh_rgap if inh_rgap is not None else (base_ctx.layout_rank_gap if base_ctx else None)
        )
        eff_lalign = spec['layoutAlign'] if 'layoutAlign' in spec else (
            inh_align if inh_align is not None else (base_ctx.layout_align if base_ctx else None)
        )
        eff_cm = co.get('--color-mode') or spec.get('colorMode') or _style_brings(st, 'color_mode', base_ctx)
        if eff_cm not in VALID_COLOR_MODES:
            chet(f"colorMode '{eff_cm}' is not valid. Use: {' '.join(VALID_COLOR_MODES)}")
        eff_cbg = co.get('--canvas-bg') or spec.get('canvasBg')
        if eff_cbg is None:
            if base_ctx is not None and not co.get('--style') and 'style' not in spec:
                eff_cbg = base_ctx.canvas_bg
            else:
                eff_cbg = STYLE_PRESETS[st].get('default_canvas_bg', 'plain')
        if eff_cbg not in VALID_CANVAS_BGS:
            chet(f"canvasBg '{eff_cbg}' is not valid. Use: {' '.join(VALID_CANVAS_BGS)}")
        eff_var = co.get('--variant') or spec.get('variant') or _style_brings(st, 'variant', base_ctx)
        if eff_var not in VALID_VARIANTS:
            chet(f"variant '{eff_var}' is not valid. Use: {' '.join(VALID_VARIANTS)}")
        eff_surf = co.get('--surface') or spec.get('surface')
        if eff_surf is None:
            if base_ctx is not None and not co.get('--style') and 'style' not in spec:
                eff_surf = base_ctx.surface
            else:
                eff_surf = STYLE_PRESETS[st].get('default_surface', 'flat')
        if eff_surf not in VALID_SURFACES:
            chet(f"surface '{eff_surf}' is not valid. Use: {' '.join(VALID_SURFACES)}")
        eff_elev = co.get('--elevation')
        if eff_elev is not None:
            try:
                eff_elev = int(eff_elev)
            except (TypeError, ValueError):
                chet(f"--elevation '{eff_elev}' is not valid. Use: 0 1 2 3")
        elif 'elevation' in spec:
            raw_ev = spec['elevation']
            eff_elev = 1 if raw_ev is True else (0 if raw_ev is False else raw_ev)
        elif base_ctx is not None and not co.get('--style') and 'style' not in spec:
            eff_elev = base_ctx.elevation
        else:
            eff_elev = int(STYLE_PRESETS[st].get('default_elevation', 0))
        if not isinstance(eff_elev, int) or isinstance(eff_elev, bool) or not (0 <= eff_elev <= 3):
            chet(f"elevation '{eff_elev}' is not valid. Use: 0 1 2 3")
        eff_fp = co.get('--font-preset') or spec.get('fontPreset')
        if eff_fp is None:
            if base_ctx is not None and not co.get('--style') and 'style' not in spec:
                eff_fp = base_ctx.font_preset
            else:
                eff_fp = STYLE_PRESETS[st].get('default_font_preset', 'auto')
        if eff_fp not in VALID_FONT_PRESETS:
            chet(f"fontPreset '{eff_fp}' is not valid. Use: {' '.join(VALID_FONT_PRESETS)}")
        eff_aleg = spec['autoLegend'] if 'autoLegend' in spec else _style_brings(st, 'auto_legend', base_ctx)
        eff_hdr = spec['header'] if 'header' in spec else (copy.deepcopy(base_ctx.header) if base_ctx else None)
        eff_ftr = spec['footer'] if 'footer' in spec else (copy.deepcopy(base_ctx.footer) if base_ctx else None)
        eff_aws_lint = bool(spec['awsLint']) if 'awsLint' in spec and spec['awsLint'] is not None else (
            base_ctx.aws_lint if base_ctx is not None else True
        )
        eff_aws_check = bool(co.get('--aws-check') or (base_ctx.aws_check if base_ctx is not None else False))
        raw_doc_title = spec.get('title') or (eff_hdr.get('title') if isinstance(eff_hdr, dict) else eff_hdr)
        eff_doc_title = str(raw_doc_title).strip() if isinstance(raw_doc_title, str) and raw_doc_title.strip() else (
            base_ctx.doc_title if base_ctx is not None else None
        )
        return cls(
            style=st,
            target=tgt,
            cot=cot_val,
            max_w=tcfg['max_w'],
            max_h=tcfg['max_h'],
            icon_style=ic_style,
            elbow_radius=elbow_r,
            auto_route=bool(spec.get('autoRoute', base_ctx.auto_route if base_ctx else False)),
            auto_spread=bool(spec.get('autoSpread', base_ctx.auto_spread if base_ctx else True)),
            line_jumps=bool(spec.get('jumps', base_ctx.line_jumps if base_ctx else False)),
            transparent_png=bool(co.get('--transparent') or spec.get('transparent', base_ctx.transparent_png if base_ctx else False)),
            frameless_png=bool(co.get('--frameless') or spec.get('frameless', base_ctx.frameless_png if base_ctx else False)),
            standalone_svg=bool(co.get('--standalone-svg') or spec.get('standaloneSvg', base_ctx.standalone_svg if base_ctx else False)),
            palette=pal,
            color_mode=eff_cm,
            canvas_bg=eff_cbg,
            variant=eff_var,
            surface=eff_surf,
            elevation=eff_elev,
            font_preset=eff_fp,
            auto_legend=eff_aleg,
            header=eff_hdr,
            footer=eff_ftr,
            scale=eff_scale,
            svg_only=eff_svg_only,
            libs=list(libs) if libs is not None else (list(base_ctx.libs) if base_ctx else []),
            layout=eff_layout,
            layout_gap=eff_lgap,
            layout_rank_gap=eff_lrgap,
            layout_align=eff_lalign,
            aws_lint=eff_aws_lint,
            aws_check=eff_aws_check,
            doc_title=eff_doc_title,
        )


def _resolve_inherited_layout(spec: dict, *, base_dir: pathlib.Path | None = None,
                              root_dir: pathlib.Path | str | None = None):
    """Walk `extends` ancestors to inherit `layout` (and gap/align hints) when omitted by child spec."""
    if not isinstance(spec, dict) or 'layout' in spec or not spec.get('extends') or base_dir is None:
        return None, None, None, None
    cur_spec = spec
    cur_dir = pathlib.Path(base_dir).resolve()
    root_res = pathlib.Path(root_dir).resolve() if root_dir is not None else None
    seen: set[pathlib.Path] = set()
    inh_layout = None
    inh_gap = None
    inh_rgap = None
    inh_align = None
    while isinstance(cur_spec, dict) and cur_spec.get('extends'):
        raw_ext = cur_spec['extends']
        if not isinstance(raw_ext, str) or not raw_ext.strip() or '\x00' in raw_ext:
            break
        if root_res is not None:
            if pathlib.Path(raw_ext).is_absolute():
                chet(f"extends path escapes allowed root directory: {raw_ext}")
            try:
                ext_path = VFS.resolve_confined_path(raw_ext, base_dir=cur_dir, root_dir=root_res, label='extends')
            except ValueError as exc:
                chet(f"extends path escapes allowed root directory: {exc}")
            if ext_path == root_res:
                chet(f"extends path escapes allowed root directory: {raw_ext}")
        else:
            ext_path = (cur_dir / raw_ext).resolve()
        if ext_path in seen or not ext_path.is_file():
            break
        seen.add(ext_path)
        try:
            parent_spec = json.loads(ext_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            break
        if not isinstance(parent_spec, dict):
            break
        if inh_gap is None and 'layoutGap' in parent_spec:
            inh_gap = parent_spec['layoutGap']
        if inh_rgap is None and 'layoutRankGap' in parent_spec:
            inh_rgap = parent_spec['layoutRankGap']
        if inh_align is None and 'layoutAlign' in parent_spec:
            inh_align = parent_spec['layoutAlign']
        if 'layout' in parent_spec:
            inh_layout = parent_spec['layout']
            break
        cur_spec = parent_spec
        cur_dir = ext_path.parent
    return inh_layout, inh_gap, inh_rgap, inh_align


_ACTIVE_CTX: contextvars.ContextVar[RenderContext | None] = contextvars.ContextVar('_ACTIVE_CTX', default=None)
_IN_BUNG: contextvars.ContextVar[bool] = contextvars.ContextVar('_IN_BUNG', default=False)


def get_active_ctx(ctx: RenderContext | None = None) -> RenderContext:
    """Return `ctx`, else the active dynamic RenderContext, else a fresh default RenderContext."""
    if ctx is not None:
        return ctx
    cur = _ACTIVE_CTX.get()
    if cur is not None:
        return cur
    return RenderContext()


def ctx_from_module(mod) -> RenderContext:
    """Snapshot all legacy mutable globals from module `mod` (e.g. `ve`) into a fresh RenderContext."""
    return RenderContext(
        style=getattr(mod, 'STYLE', 'sketch'),
        target='article',
        cot=getattr(mod, 'COT', COT),
        max_w=getattr(mod, 'MAN_RONG', MAN_RONG),
        max_h=getattr(mod, 'MAN_CAO', MAN_CAO),
        icon_style=getattr(mod, 'ICON_STYLE', 'brand'),
        elbow_radius=getattr(mod, 'ELBOW_RADIUS', 0),
        auto_route=getattr(mod, 'AUTO_ROUTE', False),
        auto_spread=getattr(mod, 'AUTO_SPREAD', True),
        line_jumps=getattr(mod, 'LINE_JUMPS', False),
        transparent_png=getattr(mod, 'TRANSPARENT_PNG', False),
        frameless_png=getattr(mod, 'FRAMELESS_PNG', False),
        standalone_svg=getattr(mod, 'STANDALONE_SVG', False),
        palette=getattr(mod, 'PALETTE', default_palette()),
        color_mode=getattr(mod, 'COLOR_MODE', 'minimal'),
        canvas_bg=getattr(mod, 'CANVAS_BG', None),
        variant=getattr(mod, 'VARIANT', 'silhouette'),
        scale=getattr(mod, 'SCALE', 1.0),
        svg_only=getattr(mod, 'SVG_ONLY', False),
        libs=list(getattr(mod, 'LIBS', [])),
    )


def apply_ctx_to_module(ctx: RenderContext, mod) -> None:
    """Mirror a RenderContext back onto legacy module globals (used only by legacy CLI facade)."""
    mod.ICON_STYLE = ctx.icon_style
    mod.STYLE = ctx.style
    mod.COT = ctx.cot
    mod.MAN_RONG = ctx.max_w
    mod.MAN_CAO = ctx.max_h
    mod.TRANSPARENT_PNG = ctx.transparent_png
    mod.FRAMELESS_PNG = ctx.frameless_png
    mod.STANDALONE_SVG = ctx.standalone_svg
    mod.ELBOW_RADIUS = ctx.elbow_radius
    mod.AUTO_ROUTE = ctx.auto_route
    mod.AUTO_SPREAD = ctx.auto_spread
    mod.LINE_JUMPS = ctx.line_jumps
    mod.PALETTE = copy.deepcopy(ctx.palette)
    mod.COLOR_MODE = ctx.color_mode
    mod.CANVAS_BG = ctx.canvas_bg
    mod.VARIANT = ctx.variant
    mod.SCALE = ctx.scale
    mod.SVG_ONLY = ctx.svg_only


# ───────────────────────── lazy icon loaders ─────────────────────────
_ENG_ICONS = None
_BASE_ICONS: dict | None = None
_ICONS: dict | None = None
_ICONS_LIBS_SNAP: tuple[str, ...] = ()
LIBS: list[str] = []


def _engine_icons():
    """Load engine/icons.py lazily for optional local @iconify-json/logos fallback (zero Playwright)."""
    global _ENG_ICONS
    if _ENG_ICONS is None:
        try:
            import icons as _ic
            _ENG_ICONS = _ic
        except Exception:
            _ENG_ICONS = False
    return _ENG_ICONS or None


def _load_base_icons() -> dict:
    global _BASE_ICONS
    if _BASE_ICONS is None:
        _BASE_ICONS = {}
        f = SKILL / 'assets' / 'icons.json'
        if f.exists():
            _BASE_ICONS.update(json.loads(f.read_text(encoding='utf-8')))
    return _BASE_ICONS


def _load_lib_icons(libs) -> dict:
    extra = {}
    for lib in libs:
        d = json.loads(pathlib.Path(lib).read_text(encoding='utf-8', errors='replace'))
        items = d.get('libraryItems') or [{'elements': x, 'name': ''} for x in d.get('library', [])]
        for i, it in enumerate(items):
            els = [x for x in it.get('elements', []) if not x.get('isDeleted')]
            if els:
                extra[(it.get('name') or f'#{i}').strip().lower()] = {'elements': els, 'src': str(lib)}
    return extra


def _nap_icon(libs=None, *, ctx: RenderContext | None = None):
    global _ICONS, _ICONS_LIBS_SNAP
    active = ctx if ctx is not None else _ACTIVE_CTX.get()
    if active is not None and libs is None:
        if active._icons_cache is None:
            base = _load_base_icons()
            if active.libs:
                merged = dict(base)
                merged.update(_load_lib_icons(active.libs))
                active._icons_cache = merged
            else:
                active._icons_cache = base
        return active._icons_cache
    if libs is not None:
        merged = dict(_load_base_icons())
        if libs:
            merged.update(_load_lib_icons(libs))
        return merged
    cur_libs = tuple(LIBS)
    if _ICONS is None or cur_libs != _ICONS_LIBS_SNAP:
        _ICONS = dict(_load_base_icons())
        if cur_libs:
            _ICONS.update(_load_lib_icons(cur_libs))
        _ICONS_LIBS_SNAP = cur_libs
    return _ICONS


# ───────────────────────── colors ─────────────────────────
def mau(v):
    if v == 'code-fg':
        return CANH_CHU
    if v in LIT:
        return LIT[v]
    rv = resolve_color_token(v)
    if rv not in MAU:
        pool = list(MAU) + list(LIT) + list(COLOR_ALIASES)
        chet(f"color '{v}' is not a token. Use: {' '.join(MAU)} {' '.join(LIT)}{VS._suggest(v, pool)}")
    return MAU[rv]


def nen(v):
    if not v:
        return 'transparent'
    if v == 'code':
        return CANH_NEN
    if v == 'ink':
        return MAU['ink']
    if v in LIT:
        return LIT[v]
    rv = resolve_color_token(v)
    k = 'fill-soft' if rv == 'soft' else f'fill-{rv}'
    if k not in NEN:
        pool = ['soft', 'code', 'ink'] + [x[5:] for x in T.FILL_LIGHT] + list(LIT) + list(COLOR_ALIASES)
        chet(f"fill '{v}' does not exist. Use: soft {' '.join(x[5:] for x in T.FILL_LIGHT)} {' '.join(LIT)}{VS._suggest(v, pool)}")
    return NEN[k]


# ───────────────────────── geometry ─────────────────────────
def tam(b):
    return b['x'] + b['w'] / 2, b['y'] + b['h'] / 2


def mep(b, side, at=0.5):
    if side not in ('top', 'bottom', 'left', 'right'):
        chet(f"side '{side}' is not valid. Use: top bottom left right")
    x, y, w, h = b['x'], b['y'], b['w'], b['h']
    pr, pt, pb = b.get('padR', 0), b.get('padT', 0), b.get('padB', 0)
    kind = b.get('shape', b.get('t'))
    if kind in ('ellipse', 'diamond'):
        cx, cy = x + w / 2, y + h / 2
        rx, ry = w / 2, h / 2
        u = max(0.0, min(1.0, float(at)))
        if kind == 'ellipse':
            t = 2 * u - 1
            fac = math.sqrt(max(0.0, 1.0 - t * t))
        else:
            fac = max(0.0, 1.0 - abs(2 * u - 1))
        if side == 'top':
            return (x + w * u, cy - ry * fac - pt)
        if side == 'bottom':
            return (x + w * u, cy + ry * fac + pb)
        if side == 'left':
            return (cx - rx * fac, y + h * u)
        return (cx + rx * fac + pr, y + h * u)
    return {'top': (x + w * at, y - pt), 'bottom': (x + w * at, y + h + pb),
            'left': (x, y + h * at), 'right': (x + w + pr, y + h * at)}[side]


def cat(b, tx, ty):
    """Intersection of the ray center(b) -> (tx,ty) with the edge of shape b."""
    cx, cy = tam(b)
    dx, dy = tx - cx, ty - cy
    if not dx and not dy:
        return cx, cy
    hw, hh = b['w'] / 2, b['h'] / 2
    pb = b.get('padB', 0)
    kind = b.get('shape', b.get('t'))
    if kind == 'ellipse':
        ry = (hh + pb) if (dy > 0 and pb) else hh
        k = 1 / math.hypot(dx / hw, dy / ry)
    elif kind == 'diamond':
        ry = (hh + pb) if (dy > 0 and pb) else hh
        k = 1 / (abs(dx) / hw + abs(dy) / ry)
    else:
        kx = ((hw + b.get('padR', 0)) if dx > 0 else hw) / abs(dx) if dx else 1e9
        ky = ((hh + b.get('padT', 0)) if dy < 0 else (hh + pb)) / abs(dy) if dy else 1e9
        k = min(kx, ky)
    return cx + dx * k, cy + dy * k


def lui(p, q, d=6):
    L = math.hypot(q[0] - p[0], q[1] - p[1]) or 1
    return p[0] + (q[0] - p[0]) * d / L, p[1] + (q[1] - p[1]) * d / L


def rong_chu(s, size):
    """Estimate Nunito text width. Good enough for placement; Excalidraw does the real measuring."""
    return max((len(l) for l in str(s).split('\n')), default=0) * size * 0.52


def cao_chu(s, size):
    return (str(s).count('\n') + 1) * size * 1.25


def _cat_doan_hcn(p, q, r, co=6):
    """Whether segment p-q passes through rectangle r (shrunk inward by `co` units)."""
    rx, ry = r['x'], r['y']
    x0, y0, x1, y1 = rx + co, ry + co, rx + r['w'] - co, ry + r['h'] - co
    if x1 <= x0 or y1 <= y0:
        return False
    px, py = p[0], p[1]
    qx, qy = q[0], q[1]
    if (px < x0 and qx < x0) or (px > x1 and qx > x1) or (py < y0 and qy < y0) or (py > y1 and qy > y1):
        return False
    t0, t1 = 0.0, 1.0
    dx = qx - px
    if -1e-9 < dx < 1e-9:
        if x0 > px or x1 < px:
            return False
    else:
        ta = (x0 - px) / dx
        tb = (x1 - px) / dx
        if ta > tb:
            ta, tb = tb, ta
        if ta > t0:
            t0 = ta
        if tb < t1:
            t1 = tb
        if t0 > t1:
            return False
    dy = qy - py
    if -1e-9 < dy < 1e-9:
        if y0 > py or y1 < py:
            return False
    else:
        ta = (y0 - py) / dy
        tb = (y1 - py) / dy
        if ta > tb:
            ta, tb = tb, ta
        if ta > t0:
            t0 = ta
        if tb < t1:
            t1 = tb
        if t0 > t1:
            return False
    return t1 - t0 > 0.02


def _xuyen(pts, A, B, than, co=6):
    """First shape the path pts runs through that is not one of its ends A, B nor a frame holding one of them."""
    n_seg = len(pts) - 1
    if n_seg <= 0 or not than:
        return None
    min_px = max_px = pts[0][0]
    min_py = max_py = pts[0][1]
    for k in range(1, n_seg + 1):
        px, py = pts[k]
        if px < min_px:
            min_px = px
        elif px > max_px:
            max_px = px
        if py < min_py:
            min_py = py
        elif py > max_py:
            max_py = py
    ax0, ay0 = A['x'], A['y']
    ax1, ay1 = ax0 + A['w'], ay0 + A['h']
    bx0, by0 = B['x'], B['y']
    bx1, by1 = bx0 + B['w'], by0 + B['h']
    for h in than:
        if h is A or h is B:
            continue
        hx0, hy0 = h['x'], h['y']
        hx1, hy1 = hx0 + h['w'], hy0 + h['h']
        if max_px < hx0 + co or min_px > hx1 - co or max_py < hy0 + co or min_py > hy1 - co:
            continue
        if ((hx0 - 4 <= ax0 and hy0 - 4 <= ay0 and hx1 + 4 >= ax1 and hy1 + 4 >= ay1)
                or (hx0 - 4 <= bx0 and hy0 - 4 <= by0 and hx1 + 4 >= bx1 and hy1 + 4 >= by1)):
            continue
        for k in range(n_seg):
            if _cat_doan_hcn(pts[k], pts[k + 1], h, co):
                return h
    return None


def _dau(e):
    """Number of drawn arrowheads (0-2) on an arrow spec."""
    return int(e.get('head', 'arrow') != 'none') + int(e.get('tail', 'arrow' if e.get('both') else 'none') not in ('none', 'dot'))


# ───────────────────────── macros ─────────────────────────
# Each function takes one spec element and returns a list of BASE elements:
#   box ellipse diamond arrow line text  +  anchor (invisible area arrows attach to)  +  raw
def _mau_nhan(e, mac_dinh='soft'):
    """Label color for a macro whose label sits in a ghost box over the macro's own fill (db, pipe,
    cloud, doc). The ghost box has no background, so the TINT_TEXT_FAILS pass never sees the tint:
    an l4 `db` filled l4 kept l4 text at 2.58:1 in dark ."""
    c = resolve_color_token(e.get('color', 'ink'))
    f = resolve_color_token(e.get('fill', mac_dinh))
    style = e.get('fillStyle') or ('hachure' if get_active_ctx().surface == 'hatch' else 'solid')
    if f and style == 'solid' and c in MAU and \
            (nen(f).lower(), MAU[c].lower()) in TINT_TEXT_FAILS:
        return 'ink'
    return c


def _khung(e, **kw):
    """Ghost box: transparent border, only there so text centers itself in an area."""
    return dict({'t': 'box', 'ghost': True, 'x': e['x'], 'y': e['y'], 'w': e['w'], 'h': e['h'],
                 'text': e.get('text'), 'size': e.get('size', 18), 'color': e.get('color', 'ink')}, **kw)


def m_frame(e):
    active = get_active_ctx()
    zone_key = e.get('zone')
    zone_def = VLAY.ZONE_STYLES.get(zone_key, {})
    cloud_meta = VLAY.CLOUD_ZONE_META.get(zone_key)
    user_colored = ('color' in e) or ('fill' in e)
    b = dict(e, t='box', text=None)
    for k, v in zone_def.items():
        b.setdefault(k, v)
    if cloud_meta and not user_colored:
        b['_no_accent'] = True
    for drop_k in ('icon', 'logo', 'sub', 'subColor', 'tag', 'tags', 'zone', 'provider'):
        b.pop(drop_k, None)
    out = [b]
    col = b.get('color', 'muted')
    fid = e.get('id') or f"frame@{e['x']},{e['y']}"
    eff_icon = e.get('icon') or e.get('logo')
    if eff_icon is None and cloud_meta and e.get('iconStyle', active.icon_style) != 'none':
        eff_icon = cloud_meta.get('icon')
    has_ic = bool(eff_icon)
    cursor_x = e['x'] + 12
    if has_ic:
        out.extend(VC._badge_icon(fid, eff_icon,
                                  e['x'] + 22, e['y'] + 18, 22, col,
                                  e.get('iconStyle', active.icon_style), mau, nen,
                                  lambda: _nap_icon(ctx=active), _engine_icons(), chet))
        cursor_x = e['x'] + 38
    if cloud_meta and cloud_meta.get('pill'):
        ptxt = cloud_meta['pill']
        pw = max(40, round(sum(0.66 if ch.isupper() else 0.54 for ch in ptxt) * 13 + 20))
        ph = 22
        pfill = cloud_meta.get('fill', 'soft')
        out.append({'t': 'box', 'id': f'{fid}~gly~zpill', 'x': cursor_x, 'y': e['y'] + 7,
                    'w': pw, 'h': ph, 'color': col, 'fill': pfill,
                    'weight': 1.4, 'rough': 0, '_no_accent': True})
        out.append(_khung({'x': cursor_x, 'y': e['y'] + 3, 'w': pw, 'h': ph + 8,
                           'text': ptxt, 'size': 13, 'color': 'ink'}))
        cursor_x += pw + 10
    title = e.get('title') or e.get('text')
    if title:
        s = e.get('size', 16)
        tcol = e.get('titleColor') or ('ink' if col == 'warn' else col)
        out.append({'t': 'text', 'x': cursor_x, 'y': e['y'] + 8, 'text': title, 'size': s,
                    'color': tcol})
    raw_tag = e.get('tag')
    tag_txt = raw_tag if isinstance(raw_tag, str) else (raw_tag.get('text') if isinstance(raw_tag, dict) else None)
    zone_sub = e.get('sub') or tag_txt
    sub_col = e.get('subColor') or (raw_tag.get('color') if isinstance(raw_tag, dict) else None) or 'muted'
    if zone_sub:
        out.append({'t': 'text', 'x': e['x'] + e['w'] - 12, 'y': e['y'] + 9, 'text': str(zone_sub), 'size': 14,
                    'color': sub_col, 'align': 'right'})
    return out


def m_cells(e):
    col, ws, out, chay = e.get('dir') == 'col', e.get('widths'), [], 0
    labs = e['labels']
    if ws and len(ws) != len(labs):
        chet(f"cells '{e['id']}': widths has {len(ws)} items, labels has {len(labs)}")
    for i, lab in enumerate(labs):
        m = e.get('marks', {}).get(str(i), {})
        buoc = ws[i] if ws else (e['ch'] if col else e['cw'])
        b = {'t': 'box', 'id': f"{e['id']}.{i}", 'sharp': True, 'chart': True,
             'x': e['x'] + (0 if col else chay), 'y': e['y'] + (chay if col else 0),
             'w': e['cw'] if col else buoc, 'h': buoc if col else e['ch'],
             'text': lab, 'size': e.get('size', 18)}
        for k in ('color', 'fill', 'fillStyle', 'weight', 'dashed', 'textColor'):
            v = m.get(k, e.get(k))
            if v is not None:
                b[k] = v
        out.append(b)
        if e.get('index'):
            ix = e['index'][i] if isinstance(e['index'], list) else str(i)
            if ix == '':
                pass  # sparse index: "" draws nothing (it used to emit an empty text element per cell)
            elif col:
                out.append({'t': 'text', 'id': f"{e['id']}~idx~{i}", 'x': b['x'] - 12 - rong_chu(ix, 15),
                            'y': b['y'] + b['h'] / 2 - 9, 'text': ix, 'size': 15, 'color': 'muted'})
            else:
                out.append({'t': 'text', 'id': f"{e['id']}~idx~{i}", 'x': b['x'] + b['w'] / 2 - rong_chu(ix, 15) / 2,
                            'y': b['y'] - 22, 'text': ix, 'size': 15, 'color': 'muted'})
        chay += buoc
    tot_w = e['cw'] if col else chay
    tot_h = chay if col else e['ch']
    out.append({'t': 'anchor', 'id': e['id'], 'x': e['x'], 'y': e['y'], 'w': tot_w, 'h': tot_h})
    if e.get('title'):
        out.append({'t': 'text', 'x': e['x'], 'y': e['y'] - (46 if e.get('index') and not col else 28),
                    'text': e['title'], 'size': 16, 'color': e.get('titleColor', 'muted')})
    return out


def m_grid(e):
    out = []
    for r, row in enumerate(e['rows']):
        for c, lab in enumerate(row):
            m = e.get('marks', {}).get(f'{r},{c}', {})
            b = {'t': 'box', 'id': f"{e['id']}.{r}.{c}", 'sharp': True, 'x': e['x'] + c * e['cw'],
                 'y': e['y'] + r * e['ch'], 'w': e['cw'], 'h': e['ch'], 'text': lab, 'size': e.get('size', 16)}
            for k in ('color', 'fill', 'fillStyle', 'weight', 'dashed', 'textColor'):
                v = m.get(k, e.get(k))
                if v is not None:
                    b[k] = v
            out.append(b)
    out.append({'t': 'anchor', 'id': e['id'], 'x': e['x'], 'y': e['y'],
                'w': e['cw'] * max(len(r) for r in e['rows']), 'h': e['ch'] * len(e['rows'])})
    return out


def m_table(e):
    cols, rh, out = e['cols'], e.get('rh', 38), []
    y = e['y']
    if e.get('title'):
        out.append({'t': 'text', 'x': e['x'], 'y': y - 28, 'text': e['title'], 'size': 16, 'color': 'muted'})
    rows = ([e['head']] if e.get('head') else []) + e['rows']
    for r, row in enumerate(rows):
        la_head = bool(e.get('head')) and r == 0
        ri = r - (1 if e.get('head') else 0)
        m = {} if la_head else e.get('marks', {}).get(str(ri), {})
        x = e['x']
        for c, lab in enumerate(row):
            mc = {} if la_head else e.get('marks', {}).get(f'{ri},{c}', {})
            b = {'t': 'box', 'id': f"{e['id']}.{'h' if la_head else ri}.{c}", 'sharp': True, 'x': x, 'y': y,
                 'w': cols[c], 'h': rh, 'text': str(lab), 'size': e.get('size', 16),
                 'color': mc.get('color', m.get('color', e.get('color', 'ink'))),
                 'fill': mc.get('fill', m.get('fill', 'soft' if la_head else e.get('fill')))}
            if mc.get('fillStyle') or m.get('fillStyle'):
                b['fillStyle'] = mc.get('fillStyle') or m.get('fillStyle')
            if mc.get('dashed', m.get('dashed')):
                b['dashed'] = True
            tc = mc.get('textColor', m.get('textColor', e.get('textColor')))
            if tc is not None:
                b['textColor'] = tc
            out.append(b)
            x += cols[c]
        if not la_head:
            out.append({'t': 'anchor', 'id': f"{e['id']}.{ri}", 'x': e['x'], 'y': y, 'w': sum(cols), 'h': rh})
        y += rh
    out.append({'t': 'anchor', 'id': e['id'], 'x': e['x'], 'y': e['y'], 'w': sum(cols), 'h': y - e['y']})
    return out


def _extract_entity_field_name(raw_field: str) -> str | None:
    """Extract canonical identifier from an ER entity field line (e.g. 'PK id uuid' -> 'id', '*user_id FK' -> 'user_id')."""
    txt = str(raw_field or '').strip()
    if not txt:
        return None
    skip = {'pk', 'fk', 'uk', 'ix', 'idx', 'not', 'null', 'unique', 'key', 'primary', 'foreign'}
    for tok in re.split(r'[\s,]+', txt):
        cleaned = re.sub(r'^[*+#🔑•-]+|[:;()]+$', '', tok).strip()
        if not cleaned or cleaned.lower() in skip:
            continue
        if re.match(r'^[A-Za-z_][A-Za-z0-9_.-]*$', cleaned):
            return cleaned
    return None


def m_entity(e):
    fs = e.get('size', 16)
    lh = max(24, round(fs * 1.45))
    fields = e['fields']
    hh, bh = 36, lh * len(fields) + 14
    c = e.get('color', 'ink')
    eid = e['id']
    out = [
        {'t': 'box', 'id': f'{eid}~hdr', 'x': e['x'], 'y': e['y'], 'w': e['w'], 'h': hh, 'sharp': True, 'text': e['name'],
         'size': 18, 'color': c, 'fill': e.get('fill', 'soft'), '_ve_fw': '600'},
        {'t': 'box', 'id': f'{eid}~fields', 'x': e['x'], 'y': e['y'] + hh, 'w': e['w'], 'h': bh, 'sharp': True, 'color': c,
         'text': '\n'.join(fields), 'size': fs, 'align': 'left', 'valign': 'top'},
        {'t': 'anchor', 'id': eid, 'x': e['x'], 'y': e['y'], 'w': e['w'], 'h': hh + bh},
    ]
    seen_f: set[str] = set()
    for fi, fstr in enumerate(fields):
        fy = round(e['y'] + hh + 7.0 + fi * lh, 2)
        out.append({'t': 'anchor', 'id': f'{eid}.{fi}', 'x': e['x'], 'y': fy, 'w': e['w'], 'h': lh, 'under': True})
        fname = _extract_entity_field_name(fstr)
        if fname and fname not in seen_f and fname != str(fi):
            seen_f.add(fname)
            out.append({'t': 'anchor', 'id': f'{eid}.{fname}', 'x': e['x'], 'y': fy, 'w': e['w'], 'h': lh, 'under': True})
    return out


def m_code(e):
    fs = e.get('size', 15)
    raw_val = e.get('text')
    raw_text = '' if raw_val is None else str(raw_val)
    lines = raw_text.split('\n')
    ts = min(15, fs)
    raw_id = e.get('id')
    cid = raw_id or f"code@{e['x']},{e['y']}"

    show_ln = bool(e.get('lineNumbers'))
    raw_sl = e.get('startLine', 1)
    start_line = int(raw_sl) if isinstance(raw_sl, int) and not isinstance(raw_sl, bool) and raw_sl >= 1 else 1
    is_diff = bool(e.get('diff'))
    raw_hl = e.get('highlight') or []
    hl_set = {int(n) for n in raw_hl if isinstance(n, (int, float)) and not isinstance(n, bool)}

    if show_ln:
        max_ln = start_line + max(len(lines) - 1, 0)
        ln_digits = max(2, len(str(max_ln)))
        gutter_w = round(ln_digits * fs * 0.64 + 18)
        code_x = e['x'] + gutter_w + 18
        extra_x = code_x - (e['x'] + 16)
    else:
        gutter_w = 0
        code_x = e['x'] + 16
        extra_x = 0

    can_min = max([rong_chu(l, fs) * 1.17 + extra_x for l in lines] + [rong_chu(e.get('title', ''), ts) * 1.17]) + 32
    can_auto = max([rong_chu(l, fs) * 1.24 + extra_x for l in lines] + [rong_chu(e.get('title', ''), ts) * 1.24]) + 36
    if e.get('w') and e['w'] < can_min - 8:
        chet(f"code '{cid}': w {e['w']} is narrower than its longest line or title needs (about {can_min:.0f}): "
             f"raise w or shorten that line")
    w = e.get('w') or can_auto
    th = 26 if e.get('title') else 0
    min_h = len(lines) * fs * 1.3 + 24 + th
    h = max(float(e['h']), min_h) if e.get('h') else min_h
    base_y = e['y'] + 12 + th
    row_h = fs * 1.25

    out = [{'t': 'box', 'id': raw_id or cid, 'x': e['x'], 'y': e['y'], 'w': w, 'h': h,
            'panel': e.get('title') or raw_id or cid,
            'color': e.get('color', 'line'), 'fill': 'code', 'weight': 2 if e.get('color') else 1}]

    # Determine semantic highlight / diff row strips (drawn over dark --pre-bg, under code text)
    _hl_c = resolve_color_token(e.get('color'))
    hl_base = _hl_c if _hl_c in VEXT._FILLABLE else 'l4'
    for idx, line_txt in enumerate(lines):
        line_no = start_line + idx
        row_y = round(base_y + idx * row_h, 2)
        strip_fill = None
        bar_col = None
        strip_op = 24
        if is_diff:
            if line_txt.startswith('@@'):
                strip_fill, bar_col, strip_op = 'l2', 'l4', 20
            elif line_txt.startswith('+') and not line_txt.startswith('+++'):
                strip_fill, bar_col, strip_op = 'node', 'node', 24
            elif line_txt.startswith('-') and not line_txt.startswith('---'):
                strip_fill, bar_col, strip_op = 'err', 'err', 24
            elif line_txt.startswith(('+++', '---')):
                strip_fill, bar_col, strip_op = 'l2', None, 16
        if strip_fill is None and line_no in hl_set:
            strip_fill, bar_col, strip_op = hl_base, hl_base, 24
        if strip_fill is not None:
            out.append({
                't': 'box', 'id': f'{cid}~gly~hl{idx}',
                'x': round(e['x'] + 4, 2), 'y': round(row_y - 1.0, 2),
                'w': round(max(8.0, w - 8.0), 2), 'h': round(row_h, 2),
                'sharp': True, 'rough': 0, 'ghost': True,
                'fill': strip_fill, 'opacity': strip_op, '_no_accent': True,
            })
            if bar_col is not None:
                out.append({
                    't': 'box', 'id': f'{cid}~gly~hlb{idx}',
                    'x': round(e['x'] + 3, 2), 'y': round(row_y - 1.0, 2),
                    'w': 4, 'h': round(row_h, 2),
                    'sharp': True, 'rough': 0,
                    'color': bar_col, 'fill': bar_col, 'weight': 1, '_no_accent': True,
                })

    if show_ln:
        ln_text = '\n'.join(str(start_line + idx) for idx in range(len(lines)))
        sep_x = round(e['x'] + gutter_w + 8, 2)
        out.append({
            't': 'line', 'id': f'{cid}~gly~gsep',
            'points': [[sep_x, round(base_y - 2, 2)], [sep_x, round(e['y'] + h - 10, 2)]],
            'color': 'line', 'weight': 1, 'opacity': 35,
        })
        out.append({
            't': 'text', 'id': f'{cid}~idx~ln',
            'x': round(e['x'] + gutter_w, 2), 'y': round(base_y, 2),
            'text': ln_text, 'size': fs, 'color': 'code-fg', 'mono': True,
            'align': 'right', 'opacity': 60,
        })

    out.append({'t': 'text', 'x': code_x, 'y': base_y, 'text': raw_text, 'size': fs,
                'color': 'code-fg', 'mono': True})
    if e.get('title'):
        out.append({'t': 'text', 'x': e['x'] + 16, 'y': e['y'] + 8, 'text': e['title'], 'size': ts,
                    'color': 'code-fg', 'mono': True, 'opacity': 80})

    # Per-line named anchors (<id>.line.<N>) for arrow / callout / note attachment
    if raw_id and raw_text:
        for idx in range(len(lines)):
            line_no = start_line + idx
            row_y = round(base_y + idx * row_h, 2)
            out.append({
                't': 'anchor', 'id': f'{raw_id}.line.{line_no}',
                'x': e['x'], 'y': row_y, 'w': w, 'h': round(row_h, 2), 'under': True,
            })
    return out


def m_axis(e):
    x, y, L, c = e['x'], e['y'], e['length'], e.get('color', 'ink')
    doc = e.get('dir') == 'y'
    aid = f"ax@{x},{y},{'y' if doc else 'x'}"
    out = [{'t': 'arrow', 'points': [[x, y], [x, y - L] if doc else [x + L, y]], 'color': c, 'axis': True}]
    ticks = e.get('ticks', [])
    for i, lab in enumerate(ticks):
        d = e['gap'] * i if e.get('gap') else (L - 40) * i / max(len(ticks) - 1, 1)
        s = e.get('size', 15)
        if doc:
            out.append({'t': 'line', 'points': [[x - 6, y - d], [x + 6, y - d]], 'color': c})
            if lab != '':
                out.append({'t': 'text', 'id': f"{aid}~tick~{i}", 'x': x - 14 - rong_chu(lab, s),
                            'y': y - d - s * 0.6, 'text': lab, 'size': s, 'color': 'muted'})
        else:
            out.append({'t': 'line', 'points': [[x + d, y - 6], [x + d, y + 6]], 'color': c})
            if lab != '':
                out.append({'t': 'text', 'id': f"{aid}~tick~{i}", 'x': x + d - rong_chu(lab, s) / 2,
                            'y': y + 12, 'text': lab, 'size': s, 'color': 'muted'})
    if e.get('label'):
        out.append({'t': 'text', 'x': x - rong_chu(e['label'], 17) / 2 if doc else x + L + 10,
                    'y': y - L - 30 if doc else y - 12, 'text': e['label'], 'size': 17, 'color': c})
    return out


def m_span(e):
    """Bracket measuring a span: |------|  with a label."""
    c, s = e.get('color', 'muted'), e.get('size', 16)
    if e.get('dir') == 'y':
        x, y1, y2 = e['x'], e['y1'], e['y2']
        dr = e.get('side', 'right') == 'right'
        out = [{'t': 'line', 'points': [[x, y1], [x, y2]], 'color': c, 'weight': e.get('weight', 2)},
               {'t': 'line', 'points': [[x - 8, y1], [x + 8, y1]], 'color': c},
               {'t': 'line', 'points': [[x - 8, y2], [x + 8, y2]], 'color': c}]
        tc = e.get('textColor', c)
        if e.get('text'):
            out.append({'t': 'text', 'x': x + 12 if dr else x - 12,
                        'y': (y1 + y2) / 2 - cao_chu(e['text'], s) / 2, 'text': e['text'], 'size': s, 'color': tc,
                        'align': 'left' if dr else 'right'})
        return out
    y = e['y']
    x1, x2 = e['x1'], e['x2']
    duoi = e.get('side', 'below') == 'below'
    tc = e.get('textColor', c)
    out = [{'t': 'line', 'points': [[x1, y], [x2, y]], 'color': c, 'weight': e.get('weight', 2)},
           {'t': 'line', 'points': [[x1, y - 8], [x1, y + 8]], 'color': c},
           {'t': 'line', 'points': [[x2, y - 8], [x2, y + 8]], 'color': c}]
    if e.get('text'):
        out.append({'t': 'text', 'x': (x1 + x2) / 2 - rong_chu(e['text'], s) / 2,
                    'y': y + 12 if duoi else y - 12 - cao_chu(e['text'], s), 'text': e['text'],
                    'size': s, 'color': tc})
    return out


def m_plot(e):
    x, y, w, h = e['x'], e['y'], e['w'], e['h']       # (x,y) = BOTTOM-LEFT corner of the plot area
    out = [{'t': 'arrow', 'points': [[x, y], [x + w + 20, y]], 'axis': True},
           {'t': 'arrow', 'points': [[x, y], [x, y - h - 20]], 'axis': True}]
    if e.get('xlabel'):
        out.append({'t': 'text', 'x': x + w + 28, 'y': y - 12, 'text': e['xlabel'], 'size': 16, 'color': 'muted'})
    if e.get('ylabel'):
        out.append({'t': 'text', 'x': x - 10, 'y': y - h - 50, 'text': e['ylabel'], 'size': 16, 'color': 'muted'})
    vmax = e.get('max') or max([b.get('value', 0) for b in e.get('bars', [])] +
                               [p[1] for s in e.get('lines', []) for p in s['points']] +
                               [t['value'] for t in e.get('thresholds', [])] + [1e-9])
    pid = e.get('id') or f"plot@{x},{y}"
    bars = e.get('bars', [])
    if bars:
        slot = w / len(bars)
        bw = min(slot * 0.62, 70)
        for i, b in enumerate(bars):
            if b.get('gap'):
                continue
            bh = max(h * b['value'] / vmax, 2)
            bx = x + slot * i + (slot - bw) / 2
            out.append({'t': 'box', 'id': f"{e.get('id', 'plot')}.{i}", 'sharp': True, 'chart': True, 'x': bx, 'y': y - bh,
                        'w': bw, 'h': bh, 'color': b.get('color', 'l4'), 'fill': b.get('fill', b.get('color', 'l4')),
                        'fillStyle': b.get('fillStyle', 'hachure')})
            if b.get('label'):
                out.append({'t': 'text', 'id': f"{pid}:b~tick~{i}", 'x': bx + bw / 2 - rong_chu(b['label'], 15) / 2, 'y': y + 10,
                            'text': b['label'], 'size': 15, 'color': 'muted'})
            if b.get('text'):
                out.append({'t': 'text', 'x': bx + bw / 2 - rong_chu(b['text'], 15) / 2, 'y': y - bh - 24,
                            'text': b['text'], 'size': 15, 'color': b.get('textColor', b.get('color', 'l4'))})
    lines_spec = e.get('lines', [])
    xm = e.get('xmax') or max([p[0] for s in lines_spec for p in s['points']] + [1e-9])
    for s in lines_spec:
        pts = [[x + w * p[0] / xm, y - h * p[1] / vmax] for p in s['points']]
        out.append({'t': 'line', 'points': pts, 'color': s.get('color', 'l4'), 'weight': 3, 'smooth': s.get('smooth', True)})
        if s.get('label'):
            out.append({'t': 'text', 'x': pts[-1][0] + 8, 'y': pts[-1][1] - 12, 'text': s['label'], 'size': 15,
                        'color': s.get('color', 'l4')})
    for t in e.get('thresholds', []):
        ty = y - h * t['value'] / vmax
        out.append({'t': 'line', 'points': [[x, ty], [x + w, ty]], 'color': t.get('color', 'err'), 'dashed': True})
        if t.get('label'):
            out.append({'t': 'text', 'x': x + w + 8, 'y': ty - 12, 'text': t['label'], 'size': 15,
                        'color': t.get('color', 'err')})
    for i, yv in enumerate(e.get('yticks', [])):
        ty = y - h * (yv['value'] / vmax if 'value' in yv else yv['at'])
        out.append({'t': 'line', 'points': [[x - 5, ty], [x + 5, ty]]})
        out.append({'t': 'text', 'id': f"{pid}:y~tick~{i}", 'x': x - 12 - rong_chu(yv['label'], 15), 'y': ty - 9,
                    'text': yv['label'], 'size': 15, 'color': 'muted'})
    for i, xv in enumerate(e.get('xticks', [])):
        tx = x + w * xv['at']
        out.append({'t': 'line', 'points': [[tx, y - 5], [tx, y + 5]]})
        out.append({'t': 'text', 'id': f"{pid}:x~tick~{i}", 'x': tx - rong_chu(xv['label'], 15) / 2, 'y': y + 10,
                    'text': xv['label'], 'size': 15, 'color': 'muted'})
    return out


FRAGS = ('alt', 'opt', 'loop', 'par', 'group', 'break', 'critical')


def _seq_actor_spec(a, aw, ah):
    """Resolve optional `preset`/`kind`/`icon`/`logo` on a sequence actor into compact header geometry."""
    if not any(a.get(k) for k in ('preset', 'kind', 'icon', 'logo')):
        return {'mode': 'plain', 'w': aw, 'h': ah, 'total_h': ah}
    kind = a.get('kind')
    sub_kind = None
    def_dashed = None
    ic = a.get('icon') or a.get('logo')
    if a.get('preset'):
        _, entry = VC.resolve_preset(a['preset'], chet)
        t_pre, _dw, _dh, _dl, defaults, _grp = entry
        kind = kind or t_pre
        sub_kind = defaults.get('kind')
        ic = ic or defaults.get('icon')
        def_dashed = defaults.get('dashed')
    kind = kind or 'service'
    if kind in ('lb', 'waf', 'dns', 'auth', 'mesh', 'ratelimit', 'breaker'):
        sub_kind, kind = kind, 'gateway'
    if kind in ('mobile', 'terminal', 'iot'):
        sub_kind, kind = kind, 'window'
    lines = str(a['label']).count('\n') + 1
    lab_h = round(lines * 15 * 1.35 + 8)
    rw15 = rong_chu(a['label'], 15)
    if kind == 'db':
        return {'mode': 'db', 'sub_kind': sub_kind or 'sql', 'icon': ic, 'w': 68, 'h': 54,
                'total_h': 54 + lab_h, 'below': True}
    if kind == 'bucket':
        return {'mode': 'bucket', 'icon': ic, 'w': 68, 'h': 52, 'total_h': 52 + lab_h, 'below': True}
    if kind == 'person':
        return {'mode': 'person', 'icon': ic, 'w': 32, 'h': 48, 'total_h': 48 + lab_h, 'below': True}
    if kind == 'gateway' and sub_kind in ('lb', 'waf', 'dns', 'auth', 'mesh', 'ratelimit', 'breaker'):
        return {'mode': 'gateway', 'sub_kind': sub_kind, 'icon': ic, 'w': 68, 'h': 52,
                'total_h': 52 + lab_h, 'below': True}
    if kind in ('queue', 'pipe'):
        return {'mode': kind, 'sub_kind': sub_kind, 'icon': ic, 'w': max(108, round(rw15 + 24)), 'h': 38,
                'total_h': 38 + lab_h, 'below': True}
    if kind in ('rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'bus'):
        if kind == 'bus' and (sub_kind or 'eventbus') == 'eventbus':
            w_eb = max(aw, round(rw15 + 36))
            return {'mode': 'bus', 'sub_kind': 'eventbus', 'icon': ic, 'w': w_eb, 'h': 44, 'total_h': 44}
        w_ex = 96 if kind in ('ledger', 'repo', 'bus') and sub_kind in ('blockchain', 'wal', 'pipeline', 'socket') else 76
        h_ex = 52 if kind in ('net', 'eip', 'repo', 'bus', 'ledger') else 56
        return {'mode': kind, 'sub_kind': sub_kind, 'icon': ic, 'w': w_ex, 'h': h_ex,
                'total_h': h_ex + lab_h, 'below': True}
    if kind == 'window':
        w_w = max(84 if sub_kind == 'mobile' else aw, round(rw15 + 26))
        h_w = max(ah + 18, 62 if sub_kind == 'mobile' else 58)
        return {'mode': 'window', 'sub_kind': sub_kind or 'browser', 'icon': ic, 'w': w_w, 'h': h_w, 'total_h': h_w}
    if kind == 'cloud':
        w_c = max(aw + 16, round(rw15 + 46))
        h_c = max(ah + 18, 64)
        return {'mode': 'cloud', 'sub_kind': sub_kind, 'icon': ic, 'dashed': def_dashed,
                'w': w_c, 'h': h_c, 'total_h': h_c}
    if kind in ('cache', 'monitor', 'ai'):
        extra_w = 34
    elif kind == 'service':
        extra_w = (36 if sub_kind == 'etl' else 24) + (16 if ic else 0)
    else:
        extra_w = 22 if ic else 0
    w_b = max(aw, round(rong_chu(a['label'], 16) + 34 + extra_w))
    h_b = max(ah + 16, 66) if kind == 'gateway' else max(ah, 48)
    return {'mode': kind, 'sub_kind': sub_kind, 'icon': ic, 'dashed': def_dashed,
            'w': w_b, 'h': h_b, 'total_h': h_b}


def m_sequence(e):
    acts, gap, step = e['actors'], e.get('gap', 190), e.get('step', 54)
    aw = max([e.get('aw', 130)] + [rong_chu(a['label'], 17) + 30 for a in acts])
    ah = max(44, round(max(a['label'].count('\n') + 1 for a in acts) * 17 * 1.35 + 11))
    ainfos = [_seq_actor_spec(a, aw, ah) for a in acts]
    max_aw = max([aw] + [ai['w'] for ai in ainfos])
    head_h = max([ah] + [ai['total_h'] for ai in ainfos])
    gap = max(gap, max_aw + 30)
    pos = {a['id']: e['x'] + i * gap + max_aw / 2 for i, a in enumerate(acts)}
    xa, xb = min(pos.values()), max(pos.values())
    sid = e.get('id') or f"seq@{e['x']},{e['y']}"
    out, y, y_bot = [], e['y'] + head_h + 34, e['y'] + head_h
    stack = []
    ngoai = []
    act_open: dict[str, list] = {}
    act_done: list = []
    last_msg_y = e['y'] + head_h + 10

    def _w_caps(s, sz):
        return max((sum(0.65 if ch.isupper() else 0.52 for ch in l) for l in str(s).split('\n')), default=0) * sz

    def _act(k, role):
        if k not in pos:
            chet(f"sequence: {role}='{k}' matches no actor. Actors: {' '.join(pos)}")
        return pos[k]

    def cham(x1, x2):
        for f in stack:
            f['x0'], f['x1'] = min(f['x0'], x1), max(f['x1'], x2)

    prev_kind = None
    for m in e['messages']:
        c = m.get('color', 'ink')
        if 'activate' in m and 'from' not in m and 'to' not in m:
            aid_a = m['activate']
            _act(aid_a, 'activate')
            st_a = act_open.setdefault(aid_a, [])
            st_a.append((max(y - 16, y_bot + 2), m.get('color', 'l4'), len(st_a), 'color' not in m))
            continue
        if 'deactivate' in m and 'from' not in m and 'to' not in m:
            aid_d = m['deactivate']
            _act(aid_d, 'deactivate')
            if act_open.get(aid_d):
                ys0, acol, adepth, ano_acc = act_open[aid_d].pop()
                act_done.append((aid_d, ys0, max(last_msg_y + 4, ys0 + 18), acol, adepth, ano_acc))
            continue
        kind = next((k for k in FRAGS if k in m), None)
        prev_kind, open_before = kind, prev_kind
        if kind and y - 34 < e['y'] + head_h + 14:
            y += 14
        if kind:
            for k in (m.get('over') or ()):
                _act(k, f"{kind}.over")
            top = max(y - 34, y_bot + 10)
            stack.append({'kind': kind, 'label': m[kind], 'top': top, 'x0': 1e9, 'x1': -1e9, 'seps': [],
                          'color': m.get('color', 'muted'), 'over': m.get('over')})
            y = max(y + 30, top + 64)
            y_bot = top + 30
            continue
        if 'else' in m:
            if not stack:
                chet("sequence: 'else' is outside an alt frame")
            sy = max(y - 30, y_bot + 10)
            stack[-1]['seps'].append((sy, m['else']))
            y = max(y + 28, sy + 58)
            y_bot = sy + 24
            continue
        if m.get('end'):
            if not stack:
                chet("sequence: 'end' has no open frame")
            f = stack.pop()
            if f['over']:
                f['x0'], f['x1'] = min(pos[k] for k in f['over']), max(pos[k] for k in f['over'])
            else:
                f['x0'], f['x1'] = xa - 6 + 12 * len(stack), max(xb + 6 - 12 * len(stack), f['x1'])
                for k, par in enumerate(reversed(stack)):
                    if par['over']:
                        f['x0'] = min(pos[i] for i in par['over']) + 12 * (k + 1)
                        f['x1'] = max(pos[i] for i in par['over']) - 12 * (k + 1)
                        break
            x0, x1, top, bot, fc = f['x0'] - 34, f['x1'] + 34, f['top'], max(y - 28, y_bot + 12), f['color']
            tw = rong_chu(f['kind'], 15) + 26
            if not stack and not f['over']:
                ngoai.append((len(out), len(out) + 2 + bool(f['label']), sum(1 + bool(lab) for _, lab in f['seps'])))
            out.append({'t': 'box', 'x': x0, 'y': top, 'w': x1 - x0, 'h': bot - top, 'sharp': True, 'color': fc,
                        'weight': 1, 'under': True})
            out.append({'t': 'box', 'x': x0, 'y': top, 'w': tw, 'h': 30, 'sharp': True, 'color': fc, 'fill': 'soft',
                        'weight': 1, 'text': f['kind'], 'size': 15})
            gx = x0 + tw + 8
            if f['label']:
                out.append({'t': 'text', 'id': f"{sid}~lab~g{len(out)}", 'x': gx, 'y': top + 5,
                            'text': f"[{f['label']}]", 'size': 15, 'color': fc})
            for sy, lab in f['seps']:
                out.append({'t': 'line', 'points': [[x0, sy], [x1, sy]], 'color': fc, 'dashed': True, 'weight': 1})
                if lab:
                    out.append({'t': 'text', 'id': f"{sid}~lab~g{len(out)}", 'x': gx, 'y': sy + 4,
                                'text': f'[{lab}]', 'size': 15, 'color': fc})
            cham(f['x0'] - 12, f['x1'] + 12)
            y = max(y + 14, bot + 42)
            y_bot = bot
            continue
        if ('divider' in m or 'delay' in m) and y - 34 < e['y'] + head_h + 14:
            y += 14
        if 'divider' in m:
            y = max(y, y_bot + 34)
            w = rong_chu(m['divider'], 15) + 28
            out.append({'t': 'line', 'points': [[xa - max_aw / 2, y - 12], [xb + max_aw / 2, y - 12]], 'color': 'muted', 'weight': 1})
            out.append({'t': 'box', 'x': (xa + xb) / 2 - w / 2, 'y': y - 28, 'w': w, 'h': 32, 'text': m['divider'],
                        'size': 15, 'color': 'muted', 'fill': 'soft', 'weight': 1, 'sharp': True})
            y_bot = y + 4
            last_msg_y = y_bot
            y += 44
            continue
        if 'delay' in m:
            y = max(y, y_bot + 26)
            out.append({'t': 'text', 'x': (xa + xb) / 2, 'y': y - 22, 'text': m['delay'], 'size': 15, 'color': 'muted',
                        'align': 'center'})
            y_bot = y
            last_msg_y = y_bot
            y += 40
            continue
        if 'note' in m:
            note_txt = str(m['note'] if m['note'] is not None else '')
            if not note_txt.strip():
                continue
            ids = m.get('over') or [acts[0]['id'], acts[-1]['id']]
            for k in ids:
                _act(k, 'note.over')
            pad = max(12, 26 - 12 * (len(stack) - 1)) if stack else 40
            x1, x2 = min(pos[k] for k in ids) - pad, max(pos[k] for k in ids) + pad
            min_nw = max(_w_caps(note_txt, 15) + 28, 76)
            if x2 - x1 < min_nw:
                mid_x = (x1 + x2) / 2
                x1, x2 = mid_x - min_nw / 2, mid_x + min_nw / 2
            nh = max(34, round((note_txt.count('\n') + 1) * 15 * 1.35 + 11))
            ny = max(y - 16, y_bot + 8)
            out.append({'t': 'box', 'x': x1, 'y': ny, 'w': x2 - x1, 'h': nh, 'text': note_txt, 'size': 15,
                        'color': m.get('color', 'muted'), 'fill': m.get('fill', 'soft'), 'dashed': True, 'weight': 1})
            cham(x1, x2)
            y_bot = ny + nh
            last_msg_y = y_bot
            y = max(ny + 16 + step * 1.5 + nh - 34, y_bot + 36)
            continue
        nhan = (f"{m['n']}. " if m.get('n') else '') + m.get('text', '')
        if '\n' in nhan:
            chet(f"sequence: message text “{nhan[:30]}” must be one line. Put the detail in a note entry")
        if m.get('self') or m['from'] == m.get('to'):
            y = max(y - (20 if open_before in FRAGS else 12), y_bot + 8)
            x = _act(m['from'], 'from')
            if m.get('activate'):
                st_s = act_open.setdefault(m['from'], [])
                explicit_col = 'activateColor' in m or c in ACCENT
                st_s.append((y - 4, m.get('activateColor', c if c in ACCENT else 'l4'), len(st_s), not explicit_col))
            x_off = (6 + (len(act_open[m['from']]) - 1) * 6) if act_open.get(m['from']) else 0
            out.append({'t': 'arrow', 'points': [[x + x_off, y], [x + 46 + x_off, y], [x + 46 + x_off, y + 26], [x + x_off + 4, y + 26]],
                        'color': c, 'dashed': m.get('dashed'), 'sharp': True})
            out.append({'t': 'text', 'id': f"{sid}~lab~{len(out)}", 'x': x + 56 + x_off, 'y': y, 'text': nhan, 'size': 15, 'color': c})
            if m.get('deactivate'):
                src_s = m['deactivate'] if isinstance(m['deactivate'], str) else m['from']
                _act(src_s, 'deactivate')
                if act_open.get(src_s):
                    ys0, acol, adepth, ano_acc = act_open[src_s].pop()
                    act_done.append((src_s, ys0, max(y + 28, ys0 + 18), acol, adepth, ano_acc))
            cham(x, x + 56 + x_off + _w_caps(nhan, 15))
            y_bot = y + 26
            last_msg_y = y_bot
            y = max(y + step + 12, y_bot + 34)
            continue
        x1, x2 = _act(m['from'], 'from'), _act(m['to'], 'to')
        if nhan:
            y = max(y, y_bot + 30)
        d = 1 if x2 > x1 else -1
        if m.get('activate') and not m.get('lost'):
            target_act = m['activate'] if isinstance(m['activate'], str) else m['to']
            _act(target_act, 'activate')
            st_t = act_open.setdefault(target_act, [])
            explicit_col = 'activateColor' in m or c in ACCENT
            st_t.append((y - 4, m.get('activateColor', c if c in ACCENT else 'l4'), len(st_t), not explicit_col))
        x1_pad = (7 + (len(act_open[m['from']]) - 1) * (6 if d > 0 else 0)) if act_open.get(m['from']) else 3
        x2_pad = (8 + (len(act_open[m['to']]) - 1) * (6 if d < 0 else 0)) if act_open.get(m['to']) else 4
        if m.get('lost'):
            x2 = x1 + (x2 - x1) * 0.72
            out.append({'t': 'cross', 'x': x2 + 2 * d - 8, 'y': y - 8, 'size': 16})
        is_async = bool(m.get('async'))
        is_sync = bool(m.get('sync'))
        m_head = m.get('head', 'triangle' if is_sync else 'arrow')
        m_dashed = m.get('dashed', True if is_async else None)
        out.append({'t': 'arrow', 'points': [[x1 + x1_pad * d, y], [x2 - x2_pad * d, y]], 'color': c, 'dashed': m_dashed,
                    'weight': m.get('weight', 2), 'head': m_head})
        if m.get('deactivate'):
            src_act = m['deactivate'] if isinstance(m['deactivate'], str) else m['from']
            _act(src_act, 'deactivate')
            if act_open.get(src_act):
                ys0, acol, adepth, ano_acc = act_open[src_act].pop()
                act_done.append((src_act, ys0, max(y + 4, ys0 + 18), acol, adepth, ano_acc))
        giua = sorted((p for p in pos.values() if min(x1, x2) < p < max(x1, x2)), key=lambda p: abs(p - x1))
        cx = (x1 + giua[0]) / 2 if giua else (x1 + x2) / 2
        if nhan:
            out.append({'t': 'text', 'id': f"{sid}~lab~{len(out)}", 'x': cx, 'y': y - 24, 'text': nhan,
                        'size': 15, 'color': c, 'align': 'center'})
        if m.get('fail'):
            out.append({'t': 'cross', 'x': cx + rong_chu(nhan, 15) * 0.42 + 8, 'y': y - 26, 'size': 16, 'seq': True})
        cham(min(x1, x2), max(x1, x2))
        y_bot = y + 10
        last_msg_y = y
        y += step
    if stack:
        chet(f"sequence: frame '{stack[-1]['kind']}' is not closed with {{\"end\":true}}")
    if len(ngoai) > 1:
        phai = max(out[i]['x'] + out[i]['w'] for i, _, _ in ngoai)
        for i, s0, n in ngoai:
            out[i]['w'] = phai - out[i]['x']
            for k in range(s0, s0 + n):
                if out[k]['t'] == 'line':
                    out[k]['points'][1][0] = phai
    life_bot = max(y - 10, y_bot + 16)
    for aid_rem, st_list in act_open.items():
        for ys0, acol, adepth, ano_acc in st_list:
            act_done.append((aid_rem, ys0, max(life_bot - 8, ys0 + 18), acol, adepth, ano_acc))
    if act_done:
        bar_els = []
        for k_bar, (aid_b, ys0, ye0, acol, adepth, ano_acc) in enumerate(act_done):
            bx = pos[aid_b]
            bfill = acol if acol in ACCENT else 'soft'
            bar_el = {'t': 'box', 'id': f"{sid}~gly~act{k_bar}", 'x': bx - 6 + adepth * 6, 'y': ys0,
                      'w': 12, 'h': max(16, ye0 - ys0), 'sharp': True, 'rough': 0,
                      'color': acol, 'fill': bfill, 'weight': 1.5}
            if ano_acc:
                bar_el['_no_accent'] = True
            bar_els.append(bar_el)
        out = bar_els + out
    for a, ai in zip(acts, ainfos):
        cx = pos[a['id']]
        ay = e['y'] + head_h - ai['total_h']
        ac = a.get('color', 'ink')
        af = a.get('fill', 'soft')
        mode = ai['mode']
        if mode == 'plain':
            out.append({'t': 'box', 'id': a['id'], 'x': cx - ai['w'] / 2, 'y': ay, 'w': ai['w'], 'h': ai['h'],
                        'text': a['label'], 'size': 17, 'color': ac, 'fill': af})
        elif mode == 'person':
            out.append({'t': 'person', 'id': a['id'], 'x': cx - ai['h'] * 0.25, 'y': ay, 'h': ai['h'],
                        'text': a['label'], 'size': 15, 'color': ac, 'fill': af})
        elif mode in ('queue', 'pipe'):
            el = {'t': mode, 'id': a['id'], 'x': cx - ai['w'] / 2, 'y': ay, 'w': ai['w'], 'h': ai['h'],
                  'color': ac, 'fill': af, 'iconSize': 22}
            if mode == 'pipe':
                el['segments'] = 3
            else:
                el['n'] = 3
                el['mw'] = 14
                if ai.get('sub_kind'):
                    el['kind'] = ai['sub_kind']
            if ai.get('icon'):
                el['icon'] = ai['icon']
            if a.get('iconStyle'):
                el['iconStyle'] = a['iconStyle']
            out.append(el)
            out.append({'t': 'text', 'x': cx, 'y': ay + ai['h'] + 4, 'align': 'center',
                        'text': a['label'], 'size': 15, 'color': ac})
        else:
            el = {'t': mode, 'id': a['id'], 'x': cx - ai['w'] / 2, 'y': ay, 'w': ai['w'], 'h': ai['h'],
                  'text': a['label'], 'size': 15 if ai.get('below') else 16, 'color': ac, 'fill': af,
                  'iconSize': 24}
            if ai.get('sub_kind'):
                el['kind'] = ai['sub_kind']
            if ai.get('icon'):
                el['icon'] = ai['icon']
            if a.get('iconStyle'):
                el['iconStyle'] = a['iconStyle']
            if mode == 'cloud':
                ds = a['dashed'] if a.get('dashed') is not None else ai.get('dashed')
                if ds is not None:
                    el['dashed'] = ds
            out.append(el)
        out.append({'t': 'line', 'id': f"{sid}~life~{a['id']}", 'points': [[cx, e['y'] + head_h + 2], [cx, life_bot]],
                    'color': 'line', 'dashed': True, 'weight': 1, 'under': True})
    return out


def m_tree(e):
    nw, nh = e.get('nw', 110), e.get('nh', 44)
    dx, dy = e.get('dx', 36), e.get('dy', 80)
    ngang = e.get('dir') == 'right'
    out, dem = [], [0]

    def la(n):
        ch = n.get('children') or []
        return sum(la(c) for c in ch) if ch else 1

    def w_of(n):
        return n.get('w', nw)

    def dat(n, lvl, start):
        ch = n.get('children') or []
        o_span = (nh if ngang else nw) + dx
        span = la(n) * o_span
        ctr = start + span / 2
        nid = n.get('id') or f"{e.get('id', 'tree')}.{dem[0]}"
        dem[0] += 1
        w, h = w_of(n), n.get('h', nh)
        if ngang:
            x, y = e['x'] + lvl * (nw + dy), e['y'] + ctr - h / 2
        else:
            x, y = e['x'] + ctr - w / 2, e['y'] + lvl * (nh + dy)
        b = {'t': n.get('shape', 'box'), 'id': nid, 'x': x, 'y': y, 'w': w, 'h': h, 'text': n.get('text', ''),
             'size': n.get('size', e.get('size', 17))}
        for k in ('color', 'fill', 'fillStyle', 'dashed', 'sharp', 'weight', 'link', 'tooltip'):
            v = n.get(k, e.get(k)) if k not in ('link', 'tooltip') else n.get(k)
            if v is not None:
                b[k] = v
        out.append(b)
        s = start
        for c in ch:
            cid = dat(c, lvl + 1, s)
            s += la(c) * o_span
            a = {'t': 'arrow', 'from': nid, 'to': cid, 'color': c.get('edgeColor', e.get('edgeColor', 'ink')),
                 'fromSide': 'right' if ngang else 'bottom', 'toSide': 'left' if ngang else 'top',
                 'head': 'none' if e.get('lines') else 'arrow', 'dashed': c.get('edgeDashed'), '_no_spread': True}
            if c.get('edge'):
                a['text'] = c['edge']
            out.append(a)
        return nid

    dat(e['root'], 0, 0)
    return out


def m_ring(e):
    cx, cy, r = e['cx'], e['cy'], e['r']
    out = [{'t': 'ellipse', 'id': e.get('id', 'ring'), 'x': cx - r, 'y': cy - r, 'w': 2 * r, 'h': 2 * r,
            'color': e.get('color', 'l2')}]

    def pt(a, rr):
        t = math.radians(a - 90)
        return cx + rr * math.cos(t), cy + rr * math.sin(t)

    for a in e.get('arcs', []):
        t1, t2 = a['from'], a['to'] + (360 if a['to'] < a['from'] else 0)
        n = max(int((t2 - t1) / 6), 2)
        out.append({'t': 'line', 'points': [list(pt(t1 + (t2 - t1) * i / n, r)) for i in range(n + 1)],
                    'color': a.get('color', 'warn'), 'weight': a.get('weight', 8), 'smooth': True, 'opacity': 70})
        if a.get('label'):
            lx, ly = pt((t1 + t2) / 2, r - 34)
            out.append({'t': 'text', 'x': lx - rong_chu(a['label'], 15) / 2, 'y': ly - 10, 'text': a['label'],
                        'size': 15, 'color': a.get('color', 'warn')})
    for k in e.get('ticks', []):
        p, q = pt(k['angle'], r - 6), pt(k['angle'], r + 6)
        out.append({'t': 'line', 'points': [list(p), list(q)], 'color': 'muted'})
        near = [n.get('d', 26) for n in e.get('nodes', [])
                if abs((n['angle'] - k['angle'] + 180) % 360 - 180) < 12]
        lx, ly = pt(k['angle'], r - 22 - (max(near) / 2 + 2 if near else 0))
        out.append({'t': 'text', 'x': lx - rong_chu(k['label'], 15) / 2, 'y': ly - 9, 'text': k['label'],
                    'size': 15, 'color': 'muted'})
    for n in e.get('nodes', []):
        d = n.get('d', 26)
        px, py = pt(n['angle'], r)
        c = n.get('color', 'l4')
        out.append({'t': 'ellipse', 'id': n['id'], 'x': px - d / 2, 'y': py - d / 2, 'w': d, 'h': d, 'color': c,
                    'fill': n.get('fill', c), 'dashed': n.get('dashed'), 'fillStyle': n.get('fillStyle', 'solid')})
        if n.get('label'):
            s = n.get('size', 16)
            lx, ly = pt(n['angle'], r + d / 2 + 14)
            ca, sa = math.cos(math.radians(n['angle'] - 90)), math.sin(math.radians(n['angle'] - 90))
            tw, th = rong_chu(n['label'], s), cao_chu(n['label'], s)
            out.append({'t': 'text', 'x': lx - tw / 2 + ca * tw / 2, 'y': ly - th / 2 + sa * th / 2,
                        'text': n['label'], 'size': s, 'color': c})
    return out


def m_lanes(e):
    out, y, lw = [], e['y'], e.get('labelW', 110)
    for ln in e['lanes']:
        h = ln.get('h', 90)
        out.append({'t': 'box', 'id': ln['id'], 'x': e['x'], 'y': y, 'w': e['w'], 'h': h, 'sharp': True,
                    'color': 'line', 'fill': ln.get('fill'), 'weight': 1, 'under': True})
        out.append(_khung({'x': e['x'], 'y': y, 'w': lw, 'h': h, 'text': ln['label'], 'size': 16,
                           'color': ln.get('color', 'muted')}))
        y += h
    out.append({'t': 'line', 'points': [[e['x'] + lw, e['y']], [e['x'] + lw, y]], 'color': 'line', 'weight': 1})
    return out


def m_start(e):
    d = e.get('d', 22)
    return [{'t': 'ellipse', 'id': e.get('id'), 'x': e['x'], 'y': e['y'], 'w': d, 'h': d,
             'color': e.get('color', 'ink'), 'fill': 'ink', 'rough': 0}]


def m_end(e):
    d = e.get('d', 26)
    return [{'t': 'ellipse', 'id': e.get('id'), 'x': e['x'], 'y': e['y'], 'w': d, 'h': d, 'color': e.get('color', 'ink')},
            {'t': 'ellipse', 'x': e['x'] + 6, 'y': e['y'] + 6, 'w': d - 12, 'h': d - 12, 'color': e.get('color', 'ink'),
             'fill': 'ink', 'rough': 0}]


SEMANTIC_SWIM_KINDS = frozenset({
    'db', 'cache', 'bucket', 'queue', 'pipe', 'gateway', 'lb', 'service', 'stack', 'window',
    'cloud', 'monitor', 'ai', 'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'bus', 'doc', 'person',
})


def m_swimlane(e):
    """Business flow: vertical (default, columns per role) OR horizontal (`dir: 'horizontal'`, rows per role).
    Supports semantic `preset`, `icon`, `tag`, and semantic component `kind` on any node."""
    lanes, nodes = e['lanes'], e['nodes']
    is_horiz = str(e.get('dir', 'vertical')).strip().lower() in ('horizontal', 'x', 'h')
    nw, nh, size = e.get('nw', 150), e.get('nh', 56), e.get('size', 16)
    _BELOW_TYPES = frozenset({'db', 'bucket', 'gateway', 'lb', 'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'person'})

    def _w_txt(s, sz):
        return max((sum(0.65 if ch.isupper() else 0.52 for ch in l) for l in str(s).split('\n')), default=0) * sz

    def co(n):
        if n.get('preset'):
            _, entry = VC.resolve_preset(n['preset'], chet)
            t_pre, dw, dh, _dl, _defs, _grp = entry
            sz = n.get('size', size)
            tx = n.get('text', '')
            if tx and (t_pre not in _BELOW_TYPES or n.get('labelPos') == 'inside'):
                w = n.get('w', max(dw, round(_w_txt(tx, sz) + 40)))
                lines = str(tx).count('\n') + 1
                h = n.get('h', max(dh, round(lines * sz * 1.35 + 24)))
                return w, h
            return n.get('w', dw), n.get('h', dh)
        k, sz, tx = n.get('kind', 'step'), n.get('size', size), n.get('text', '')
        if k in ('start', 'end', 'merge'):
            return 26, 26
        if k == 'bar':
            return (n.get('w', 8), n.get('h', 70)) if is_horiz else (n.get('w', 90), n.get('h', 8))
        if k == 'person':
            ph = n.get('h', 70)
            return n.get('w', ph * 0.5), ph
        if k == 'decision':
            w = n.get('w', max(nw * 1.1, _w_txt(tx, sz) * 2 + 44))
            dong = sum(max(1, math.ceil((_w_txt(l, sz) + 8) / max(w / 2 - 8, 1))) for l in str(tx).split('\n'))
            return w, n.get('h', max(nh * 1.5, dong * sz * 1.35 * 2 + 34))
        if k in SEMANTIC_SWIM_KINDS:
            w = n.get('w', max(nw, _w_txt(tx, sz) + 36))
            h = n.get('h', max(nh, 60))
            return w, h
        lines = str(tx).count('\n') + 1
        return n.get('w', max(nw, _w_txt(tx, sz) + 30)), n.get('h', max(nh, round(lines * sz * 1.35 + 22)))

    def _below_pad(n):
        t_eff = n.get('kind', 'step')
        if n.get('preset'):
            _, entry = VC.resolve_preset(n['preset'], chet)
            t_eff = entry[0]
        if n.get('labelPos') == 'inside':
            return 0
        return 22 if t_eff in _BELOW_TYPES else 0

    def _build_node_el(n, mx, my, w, h):
        kind = n.get('kind', 'step')
        if kind in ('start', 'end') and not n.get('preset'):
            d = 22 if kind == 'start' else 26
            return [{'t': kind, 'id': n['id'], 'x': mx - d / 2, 'y': my - d / 2, 'd': d,
                     'color': n.get('color', 'ink')}]
        if kind == 'bar' and not n.get('preset'):
            return [{'t': 'box', 'id': n['id'], 'x': mx - w / 2, 'y': my - h / 2, 'w': w, 'h': h, 'sharp': True,
                     'color': n.get('color', 'ink'), 'fill': n.get('color', 'ink'), 'fillStyle': 'solid'}]
        if n.get('preset'):
            b = {'t': 'node', 'preset': n['preset'], 'id': n['id'], 'x': mx - w / 2, 'y': my - h / 2, 'w': w, 'h': h}
            for k in ('text', 'sub', 'size', 'color', 'fill', 'fillStyle', 'dashed', 'weight', 'textColor',
                      'icon', 'logo', 'iconStyle', 'iconPos', 'iconSize', 'replicas', 'tag', 'tags', 'kind',
                      'labelPos', 'bolt', 'tiers', 'sharp', 'title', 'link', 'tooltip'):
                if k in n:
                    b[k] = n[k]
            if 'subKind' in n:
                b['kind'] = n['subKind']
        elif kind in SEMANTIC_SWIM_KINDS:
            b = {'t': kind, 'id': n['id'], 'x': mx - w / 2, 'y': my - h / 2, 'w': w, 'h': h,
                 'size': n.get('size', size), 'color': n.get('color', 'ink')}
            for k in ('text', 'sub', 'fill', 'fillStyle', 'dashed', 'weight', 'textColor',
                      'icon', 'logo', 'iconStyle', 'iconPos', 'iconSize', 'replicas', 'tag', 'tags',
                      'segments', 'items', 'labelPos', 'bolt', 'tiers', 'sharp', 'title', 'link', 'tooltip'):
                if k in n:
                    b[k] = n[k]
            if 'subKind' in n:
                b['kind'] = n['subKind']
            if 'count' in n:
                b['n'] = n['count']
        else:
            b = {'t': 'diamond' if kind in ('decision', 'merge') else 'box', 'id': n['id'], 'x': mx - w / 2, 'y': my - h / 2,
                 'w': w, 'h': h, 'text': n.get('text'), 'size': n.get('size', size),
                 'color': n.get('color', 'ink')}
            for k in ('fill', 'fillStyle', 'dashed', 'weight', 'textColor', 'sharp',
                      'icon', 'logo', 'iconStyle', 'iconPos', 'iconSize', 'tag', 'tags', 'link', 'tooltip'):
                if k in n:
                    b[k] = n[k]
        if n.get('n') is not None and b.get('tag') is not None:
            if isinstance(b['tag'], str):
                b['tag'] = {'text': b['tag'], 'pos': 'tr'}
            elif isinstance(b['tag'], dict) and b['tag'].get('pos', 'tl') in ('tl', 'top-left'):
                b['tag'] = dict(b['tag'], pos='tr')
        res = [b]
        if n.get('n') is not None:
            res.append({'t': 'badge', 'x': b['x'] - 13, 'y': b['y'] - 13, 'd': 26, 'n': n['n'],
                        'size': n.get('badgeSize', 15), 'color': n.get('badgeColor', 'l2')})
        return res

    if is_horiz:
        head_w = max(e.get('headW', e.get('labelW', 120)),
                     round(max(_w_txt(ln['label'], 17) for ln in lanes) + 28))
        base_col_w = e.get('colW', e.get('laneW', 215))
        max_node_w = max([co(n)[0] for n in nodes] + [0])
        col_w = max(base_col_w, max_node_w + 64)
        base_lane_h = e.get('laneH', e.get('rowH', 128))
        lane_min_h = {}
        for ln in lanes:
            lane_min_h[ln['id']] = ln.get('h', base_lane_h)
        for n in nodes:
            if n['lane'] in lane_min_h:
                nh_n = co(n)[1] + _below_pad(n) + 36
                lane_min_h[n['lane']] = max(lane_min_h[n['lane']], nh_n)

        max_right = e['x'] + head_w + 18
        for n in nodes:
            c_idx = n.get('col', n.get('row', 0))
            nw_n = co(n)[0]
            max_right = max(max_right, e['x'] + head_w + 14 + c_idx * col_w + col_w / 2 + n.get('dx', 0) + nw_n / 2)
        W = max_right - e['x'] + 28
        out, y_cur, cy_map, li = [], e['y'], {}, {}
        for k, ln in enumerate(lanes):
            lh = lane_min_h[ln['id']]
            cy_map[ln['id']], li[ln['id']] = y_cur + lh / 2, k
            out.append(_khung({'x': e['x'], 'y': y_cur, 'w': head_w, 'h': lh, 'text': ln['label'],
                               'size': 17, 'color': ln.get('color', 'ink')}))
            if ln.get('fill'):
                out.append({'t': 'box', 'x': e['x'], 'y': y_cur, 'w': W, 'h': lh, 'sharp': True,
                            'color': 'line', 'fill': ln['fill'], 'weight': 1, 'under': True})
            if k:
                out.append({'t': 'line', 'points': [[e['x'], y_cur], [e['x'] + W, y_cur]],
                            'color': 'line', 'weight': 1, 'under': True})
            y_cur += lh
        H = y_cur - e['y']
        out.append({'t': 'box', 'x': e['x'], 'y': e['y'], 'w': W, 'h': H, 'sharp': True,
                    'color': 'line', 'weight': 1, 'under': True})
        out.append({'t': 'line', 'points': [[e['x'] + head_w, e['y']], [e['x'] + head_w, e['y'] + H]],
                    'color': 'line', 'weight': 1, 'under': True})
        info = {}
        for n in nodes:
            if n['lane'] not in cy_map:
                chet(f"swimlane: node '{n.get('id')}' uses lane '{n['lane']}', which does not exist. Lanes: {' '.join(cy_map)}")
            kind = n.get('kind', 'step')
            c_idx = n.get('col', n.get('row', 0))
            mx = e['x'] + head_w + 14 + c_idx * col_w + col_w / 2 + n.get('dx', 0)
            my = cy_map[n['lane']] + n.get('dy', 0)
            w, h = co(n)
            info[n['id']] = (li[n['lane']], c_idx, kind, mx, my, w, h)
            out.extend(_build_node_el(n, mx, my, w, h))
        for g in e.get('edges', []):
            for k in ('from', 'to'):
                if g.get(k) not in info:
                    chet(f"swimlane: edge has {k}='{g.get(k)}', which matches no node. Nodes: {' '.join(info)}")
            (la, ca, ka, xa_, ya_, _wa, _ha), (lb, cb, kb, xb_, yb_, _wb, _hb) = info[g['from']], info[g['to']]
            a = dict(g, t='arrow')
            a.setdefault('size', 15)
            if ka == 'bar' or kb == 'bar':
                a['bar'] = True
            if 'fromSide' not in g and 'toSide' not in g and 'route' not in g and 'bend' not in g and g['from'] != g['to']:
                if la == lb:
                    if abs(cb - ca) > 1:
                        a['route'] = 'auto'
                    else:
                        a['fromSide'], a['toSide'] = ('right', 'left') if xb_ >= xa_ else ('left', 'right')
                elif ca == cb:
                    if abs(lb - la) > 1:
                        a['route'] = 'auto'
                    else:
                        a['fromSide'], a['toSide'] = ('bottom', 'top') if yb_ >= ya_ else ('top', 'bottom')
                elif cb < ca:
                    a['route'] = 'auto'
                elif ka in ('decision', 'merge'):
                    a['fromSide'] = 'bottom' if yb_ > ya_ else 'top'
                    a['toSide'] = 'left'
                    a['route'] = 'vh'
                else:
                    a['fromSide'], a['toSide'] = 'right', 'left'
                    a['route'] = 'hvh'
            if g.get('text') and ka == 'decision' and not any(k in g for k in ('labelAt', 'labelDx', 'labelDy')):
                a['labelAt'] = 30
            out.append(a)
        return out

    # Vertical swimlane (default — 100% backward-compatible)
    rh = e.get('rowH', 128)
    hh = max(e.get('headH', 40), round(max(ln['label'].count('\n') + 1 for ln in lanes) * 17 * 1.35 + 14))
    out, x, cx, li = [], e['x'], {}, {}
    day = e['y'] + hh
    for n in nodes:
        h = co(n)[1]
        day = max(day, e['y'] + hh + 8 + n.get('row', 0) * rh + rh / 2 + n.get('dy', 0) + h / 2 + _below_pad(n))
    H = day - e['y'] + 26
    for k, ln in enumerate(lanes):
        w = ln.get('w', e.get('laneW', 210))
        cx[ln['id']], li[ln['id']] = x + w / 2, k
        out.append(_khung({'x': x, 'y': e['y'], 'w': w, 'h': hh, 'text': ln['label'], 'size': 17,
                           'color': ln.get('color', 'ink')}))
        if ln.get('fill'):
            out.append({'t': 'box', 'x': x, 'y': e['y'], 'w': w, 'h': H, 'sharp': True, 'color': 'line',
                        'fill': ln['fill'], 'weight': 1, 'under': True})
        if k:
            out.append({'t': 'line', 'points': [[x, e['y']], [x, e['y'] + H]], 'color': 'line', 'weight': 1, 'under': True})
        x += w
    out.append({'t': 'box', 'x': e['x'], 'y': e['y'], 'w': x - e['x'], 'h': H, 'sharp': True, 'color': 'line',
                'weight': 1, 'under': True})
    out.append({'t': 'line', 'points': [[e['x'], e['y'] + hh], [x, e['y'] + hh]], 'color': 'line', 'weight': 1, 'under': True})
    info = {}
    for n in nodes:
        if n['lane'] not in cx:
            chet(f"swimlane: node '{n.get('id')}' uses lane '{n['lane']}', which does not exist. Lanes: {' '.join(cx)}")
        kind = n.get('kind', 'step')
        mx = cx[n['lane']] + n.get('dx', 0)
        my = e['y'] + hh + 8 + n.get('row', 0) * rh + rh / 2 + n.get('dy', 0)
        w, h = co(n)
        info[n['id']] = (li[n['lane']], n.get('row', 0), kind, mx, w, _below_pad(n) > 0)
        out.extend(_build_node_el(n, mx, my, w, h))
    for g in e.get('edges', []):
        for k in ('from', 'to'):
            if g.get(k) not in info:
                chet(f"swimlane: edge has {k}='{g.get(k)}', which matches no node. Nodes: {' '.join(info)}")
        (la, ra, ka, xa_, wa_, below_a), (lb, rb, kb, xb_, _w, _below_b) = info[g['from']], info[g['to']]
        a = dict(g, t='arrow')
        a.setdefault('size', 15)
        if ka == 'bar' or kb == 'bar':
            a['bar'] = True
        if 'fromSide' not in g and 'toSide' not in g and 'route' not in g and 'bend' not in g and g['from'] != g['to']:
            if abs(xa_ - xb_) < 1:
                if abs(rb - ra) > 1:
                    a['route'] = 'auto'
                else:
                    a['fromSide'], a['toSide'] = ('bottom', 'top') if rb >= ra else ('top', 'bottom')
            elif ra == rb:
                if abs(lb - la) > 1:
                    a['route'] = 'auto'
                else:
                    a['fromSide'], a['toSide'] = ('right', 'left') if xb_ > xa_ else ('left', 'right')
            elif (ka in ('decision', 'merge') or (below_a and rb > ra)) and abs(xb_ - xa_) >= wa_ / 2 + 12:
                a['fromSide'] = 'right' if xb_ > xa_ else 'left'
                a['toSide'] = 'top' if rb > ra else 'bottom'
                a['route'] = 'hv'
            else:
                a['fromSide'], a['toSide'] = ('bottom', 'top') if rb > ra else ('top', 'bottom')
                a['route'] = 'vhv'
        if g.get('text') and ka == 'decision' and not any(k in g for k in ('labelAt', 'labelDx', 'labelDy')):
            a['labelAt'] = 30
        out.append(a)
    return out


def _vc_ctx(ctx: RenderContext | None = None):
    active = get_active_ctx(ctx)
    return {
        'icon_style': active.icon_style,
        'variant': active.variant,
        'surface': active.surface,
        'mau': mau,
        'nen': nen,
        'nap_icon': lambda: _nap_icon(ctx=active),
        'engine_icons': _engine_icons(),
        'chet': chet,
        'khung': _khung,
        'mau_nhan': _mau_nhan,
        'rong_chu': rong_chu,
        'accent': ACCENT,
        'm_stack': m_stack,
    }


def m_stack(e):
    n, out = e.get('n', 3), []
    off = (n - 1) * 8
    has_sub = bool(e.get('text') and e.get('sub'))
    for k in range(n - 1, -1, -1):
        b = dict(e, t='box', x=e['x'] + k * 8, y=e['y'] - k * 8)
        for drop_k in ('icon', 'logo', 'sub'):
            b.pop(drop_k, None)
        b.setdefault('fill', 'soft')
        b['id'] = f"{e['id']}~{k}"
        if k or has_sub:
            b.pop('text', None)
        out.append(b)
    if has_sub:
        s = e.get('size', 17)
        tc = e.get('textColor') or _mau_nhan(e)
        out.append(_khung({'x': e['x'] + 4, 'y': e['y'] + 4, 'w': e['w'] - 8, 'h': e['h'] * 0.56,
                           'text': e['text'], 'size': s, 'color': tc}))
        out.append(_khung({'x': e['x'] + 4, 'y': e['y'] + e['h'] * 0.54, 'w': e['w'] - 8, 'h': e['h'] * 0.40,
                           'text': e['sub'], 'size': max(13, s - 3), 'color': 'muted'}))
    out.append({'t': 'anchor', 'id': e['id'], 'x': e['x'], 'y': e['y'],
                'w': e['w'], 'h': e['h'], 'padR': off, 'padT': off})
    if e.get('icon') or e.get('logo'):
        d = min(28, max(22, round(e['h'] * 0.44)))
        out.extend(VC._place_badge(e, e['id'], e['x'] + e['w'] - 4, e['y'] + e['h'] - 4, d,
                                   e.get('color', 'ink'), _vc_ctx()))
    return out


def m_cross(e):
    x, y, s = e['x'], e['y'], e.get('size', 22)
    tag = {} if e.get('seq') else {'id': f"~mark~{x},{y}"}
    return [dict({'t': 'line', 'points': p, 'color': e.get('color', 'err'), 'weight': 4},
                 **({'id': f"{tag['id']}~{k}"} if tag else {}))
            for k, p in enumerate(([[x, y], [x + s, y + s]], [[x + s, y], [x, y + s]]))]


def m_check(e):
    x, y, s = e['x'], e['y'], e.get('size', 22)
    return [{'t': 'line', 'id': f"~mark~{x},{y}~c", 'points': [[x, y + s * 0.55], [x + s * 0.38, y + s], [x + s, y]],
             'color': e.get('color', 'node'), 'weight': 4}]


def m_flow(e):
    """Explained step-by-step flow: numbered steps top to bottom, each with a short line on what happens and a small
    real example beside it."""
    steps, fid = e['steps'], e['id']
    ts, ds = e.get('size', 17), e.get('textSize', 15)
    x, y, gap, out = e['x'], e['y'], e.get('gap', 56), []
    if e.get('title'):
        out.append({'t': 'text', 'x': x, 'y': y, 'text': e['title'], 'size': 17, 'color': 'muted'})
        y += 36
    bw = e.get('w') or max([150] + [rong_chu(st['title'], ts) + 36 for st in steps])
    dw = max([rong_chu(st.get('text', ''), ds) for st in steps] + [0])
    xb = x + 44
    xd = xb + bw + 18
    xe = e.get('exampleX') or xd + dw + (26 if dw else 0)

    def vi_du(st):
        v = st.get('example')
        if v is None:
            return None
        v = {'text': v} if isinstance(v, str) else dict(v)
        v.setdefault('mono', e.get('exampleMono', True))
        v.setdefault('color', 'l2')
        v.setdefault('dashed', True)
        return v

    for i, st in enumerate(steps):
        c = st.get('color', e.get('color', 'ink'))
        c_res = resolve_color_token(c)
        bh = max(52, round((str(st['title']).count('\n') + 1) * ts * 1.35 + 22))
        dh = (str(st['text']).count('\n') + 1) * ds * 1.35 if st.get('text') else 0
        ex = vi_du(st)
        if ex:
            es = ex.get('size', 15)
            el = str(ex['text']).count('\n') + 1
            eh = ex.get('h') or ((34 + el * es * 1.35 + 14) if ex.get('title') else (el * es * (1.25 if ex.get('mono') else 1.35) + 20))
        else:
            eh = 0
        rh = max(bh, dh, eh)
        by = y + (rh - bh) / 2
        if i:
            a = {'t': 'arrow', 'from': f'{fid}.{i - 1}', 'to': f'{fid}.{i}', 'fromSide': 'bottom', 'toSide': 'top',
                 'color': st.get('edgeColor', 'ink'), 'dashed': st.get('edgeDashed')}
            if st.get('edge'):
                a.update(text=st['edge'], labelAt=0.5, size=15)
            out.append(a)
        out.append({'t': 'badge', 'x': x, 'y': by + bh / 2 - 15, 'n': i + e.get('start', 1),
                    'color': st.get('badgeColor', c_res if c_res in ACCENT else 'l2')})
        out.append({'t': 'box', 'id': f'{fid}.{i}', 'x': xb, 'y': by, 'w': bw, 'h': bh, 'text': st['title'], 'size': ts,
                    'color': c, 'fill': st.get('fill', c_res if c_res in ACCENT else 'soft'), 'dashed': st.get('dashed')})
        if st.get('text'):
            out.append({'t': 'text', 'x': xd, 'y': y + (rh - dh) / 2, 'text': st['text'], 'size': ds,
                        'color': st.get('textColor', 'ink')})
        if ex:
            out.append(dict(ex, t='card', x=xe, y=y + (rh - eh) / 2, _hang=True))
        y += rh + gap
    return out


def m_badge(e):
    d = e.get('d', 30)
    c = resolve_color_token(e.get('color', 'l4'))
    f = c if f'fill-{c}' in NEN else 'soft'
    tc = 'ink' if (f != 'soft' and c in MAU and (nen(f).lower(), MAU[c].lower()) in TINT_TEXT_FAILS) else c
    return [{'t': 'ellipse', 'id': e.get('id') or f"badge@{e['x']},{e['y']}", 'x': e['x'], 'y': e['y'], 'w': d, 'h': d, 'color': c, 'fill': f,
             'so': e['n']},
            _khung({'x': e['x'] - 6, 'y': e['y'], 'w': d + 12, 'h': d, 'text': str(e['n']), 'size': e.get('size', 16),
                    'color': tc})]


def m_note(e):
    s, c = e.get('size', 16), e.get('color', 'muted')
    al = e.get('align', 'left')
    w = rong_chu(e['text'], s) + 8
    h = (str(e['text']).count('\n') + 1) * s * 1.35
    ax = e['x'] - (w / 2 if al == 'center' else (w if al == 'right' else 0))
    nid = e.get('id') or f"note@{e['x']},{e['y']}"
    out = [{'t': 'text', 'x': e['x'], 'y': e['y'], 'text': e['text'], 'size': s, 'color': c, 'align': al},
           {'t': 'anchor', 'id': nid, 'x': ax - 4, 'y': e['y'] - 2, 'w': w, 'h': h + 4}]
    if e.get('to'):
        a = {'t': 'arrow', 'from': nid, 'to': e['to'], 'color': c, 'dashed': True, 'weight': e.get('weight', 1),
             'bend': e.get('bend', 0), 'toSide': e.get('toSide'), 'fromSide': e.get('fromSide'), 'note_ptr': True}
        for k in ('fromAt', 'toAt', 'route', 'shift', 'head'):
            if k in e:
                a[k] = e[k]
        out.append(a)
    return out


def m_legend(e):
    """Legend with optional title, framed border (`box: true` / `frame: true`), and rich swatch kinds
    (`box`, `line`, `dashed`, `double`, `dot`, `icon`), 100% backward-compatible with legacy specs."""
    active = get_active_ctx()
    title = e.get('title')
    explicit_box = e.get('box') if 'box' in e else e.get('frame')
    framed = bool(explicit_box) if explicit_box is not None else bool(title)
    pad = 14 if framed else 0
    is_x = e.get('dir') == 'x'
    gap = e.get('gap', 28)
    lid = e.get('id') or f"legend@{e['x']},{e['y']}"
    sz = e.get('size', 15)

    x0, y0 = float(e['x']), float(e['y'])
    x, y = x0 + pad, y0 + pad
    items_out = []
    if title:
        items_out.append({'t': 'text', 'x': x, 'y': y, 'text': str(title), 'size': sz + 1,
                          'color': e.get('titleColor', 'ink')})
        y += 28

    max_right = x + (rong_chu(title, sz + 1) if title else 0)
    max_bot = y
    cols_n = int(e.get('cols', 0) or 0)
    items = e['items']
    item_labels = [str(it['text'] if 'text' in it else it['label']) for it in items]
    item_tws = [max(rong_chu(s, sz), sum(0.65 if ch.isupper() else 0.54 for ch in s) * sz) for s in item_labels]
    col_w = (44 + max(item_tws, default=60) + gap) if cols_n > 1 else 0
    y_start = y
    for idx, it in enumerate(items):
        if cols_n > 1:
            col_i = idx % cols_n
            row_i = idx // cols_n
            ix = x0 + pad + col_i * col_w
            iy = y_start + row_i * 30
        else:
            ix, iy = x, y
        c = it.get('color', 'ink')
        raw_kind = str(it.get('kind', '')).strip().lower()
        if not raw_kind:
            if it.get('icon') or it.get('logo'):
                raw_kind = 'icon'
            elif it.get('line'):
                raw_kind = 'line'
            else:
                raw_kind = 'box'

        if raw_kind in ('line', 'dashed'):
            items_out.append({'t': 'arrow', 'points': [[ix, iy + 10], [ix + 34, iy + 10]], 'color': c, 'legend': True,
                              'dashed': True if raw_kind == 'dashed' else it.get('dashed'),
                              'dotted': it.get('dotted'), 'weight': it.get('weight', 2),
                              'head': it.get('head', 'arrow')})
        elif raw_kind == 'double':
            items_out.append({'t': 'arrow', 'points': [[ix, iy + 10], [ix + 34, iy + 10]], 'color': c, 'legend': True,
                              'double': True, 'weight': it.get('weight', 2), 'head': it.get('head', 'arrow')})
        elif raw_kind == 'dot':
            c_res = resolve_color_token(c)
            items_out.append({'t': 'ellipse', 'id': f'{lid}~gly~sw{idx}', 'chart': True,
                              'x': ix + 10, 'y': iy + 3, 'w': 14, 'h': 14, 'color': c,
                              'fill': it.get('fill', c_res if c_res in ACCENT else 'ink'), 'weight': 1.5, 'rough': 0})
        elif raw_kind == 'icon' and (it.get('icon') or it.get('logo')):
            items_out.extend(VC._badge_icon(f'{lid}_{idx}', it.get('icon') or it.get('logo'),
                                            ix + 17, iy + 10, 22, c,
                                            it.get('iconStyle', active.icon_style), mau, nen,
                                            lambda: _nap_icon(ctx=active), _engine_icons(), chet))
        else:
            items_out.append({'t': it.get('shape', 'box'), 'id': f'{lid}~gly~sw{idx}', 'chart': True,
                              'x': ix + 6, 'y': iy, 'w': 22, 'h': 20, 'color': c,
                              'fill': it.get('fill'), 'fillStyle': it.get('fillStyle', 'solid'),
                              'dashed': it.get('dashed'), 'dotted': it.get('dotted'), 'weight': it.get('weight', 2)})

        txt_s = item_labels[idx]
        tw = item_tws[idx]
        items_out.append({'t': 'text', 'x': ix + 44, 'y': iy - 1, 'text': txt_s, 'size': sz,
                          'color': it.get('textColor', 'ink' if framed else 'muted')})
        max_right = max(max_right, ix + 44 + tw)
        max_bot = max(max_bot, iy + 22)
        if cols_n <= 1:
            if is_x:
                x += 44 + tw + gap
            else:
                y += 30

    out = []
    tot_w = round((max_right - x0) + pad + 4, 1)
    tot_h = round((max_bot - y0) + pad, 1)
    if framed:
        out.append({'t': 'box', 'id': f'{lid}~gly~box', 'x': x0, 'y': y0, 'w': tot_w, 'h': tot_h,
                    'color': e.get('color', 'line'), 'fill': e.get('fill', 'soft'),
                    'dashed': e.get('dashed'), 'weight': e.get('weight', 1.2), 'under': True})
    out.extend(items_out)
    if e.get('id'):
        out.append({'t': 'anchor', 'id': e['id'], 'x': x0, 'y': y0, 'w': tot_w, 'h': tot_h})
    return out


def m_db(e):
    return VC.m_db(e, _vc_ctx())


def m_pipe(e):
    return VC.m_pipe(e, _vc_ctx())


def m_cache(e):
    return VC.m_cache(e, _vc_ctx())


def m_bucket(e):
    return VC.m_bucket(e, _vc_ctx())


def m_gateway(e):
    return VC.m_gateway(e, _vc_ctx())


def m_service(e):
    return VC.m_service(e, _vc_ctx())


def m_monitor(e):
    return VC.m_monitor(e, _vc_ctx())


def m_ai(e):
    return VC.m_ai(e, _vc_ctx())


def m_rack(e):
    return VC.m_rack(e, _vc_ctx())


def m_net(e):
    return VC.m_net(e, _vc_ctx())


def m_eip(e):
    return VC.m_eip(e, _vc_ctx())


def m_repo(e):
    return VC.m_repo(e, _vc_ctx())


def m_lake(e):
    return VC.m_lake(e, _vc_ctx())


def m_ledger(e):
    return VC.m_ledger(e, _vc_ctx())


def m_cluster(e):
    return VC.m_cluster(e, _vc_ctx())


def m_bus(e):
    return VC.m_bus(e, _vc_ctx())


def m_node(e):
    return VC.m_node(e, _vc_ctx())


def m_cloudsvc(e):
    return VCLD.m_cloudsvc(e, _vc_ctx())


def m_hexagon(e):
    return VEXT.m_hexagon(e, _vc_ctx())


def m_octagon(e):
    return VEXT.m_octagon(e, _vc_ctx())


def m_parallelogram(e):
    return VEXT.m_parallelogram(e, _vc_ctx())


def m_trapezoid(e):
    return VEXT.m_trapezoid(e, _vc_ctx())


def m_chevron(e):
    return VEXT.m_chevron(e, _vc_ctx())


def m_stadium(e):
    return VEXT.m_stadium(e, _vc_ctx())


def m_cylinder(e):
    return VEXT.m_cylinder(e, _vc_ctx())


def m_banner(e):
    return VEXT.m_banner(e, _vc_ctx())


def m_isostack(e):
    return VEXT.m_isostack(e, _vc_ctx())


def m_actor(e):
    return VEXT.m_actor(e, _vc_ctx())


def m_comparison(e):
    return VEXT.m_comparison(e, _vc_ctx())


def m_context_window(e):
    return VEXT.m_context_window(e, _vc_ctx())


def m_packet(e):
    return VEXT.m_packet(e, _vc_ctx())


def m_radar(e):
    return VEXT.m_radar(e, _vc_ctx())


def m_datastruct(e):
    return VEXT.m_datastruct(e, _vc_ctx())


def m_isoscene(e):
    return VISO.m_isoscene(e, _vc_ctx())


def m_steps(e):
    """Numbered step list, paired with the (1) (2) labels on the figure's arrows."""
    s, c, out, y = e.get('size', 16), e.get('color', 'ink'), [], e['y']
    if e.get('title'):
        out.append({'t': 'text', 'x': e['x'], 'y': y, 'text': e['title'], 'size': s, 'color': 'muted'})
        y += s * 1.7
    for i, it in enumerate(e['items']):
        txt = it if isinstance(it, str) else it['text']
        ic = c if isinstance(it, str) else it.get('color', c)
        out.append({'t': 'text', 'x': e['x'], 'y': y, 'text': f"{i + e.get('start', 1)}.", 'size': s, 'color': e.get('numColor', 'muted')})
        out.append({'t': 'text', 'x': e['x'] + s * 1.5, 'y': y, 'text': txt, 'size': s, 'color': ic})
        y += cao_chu(txt, s) + s * 0.45
    return out


def m_card(e):
    """Note card: underlined title + a few lines. For requirements, APIs, numbers placed beside the figure."""
    s, c = e.get('size', 15), e.get('color', 'l2')
    body = e.get('text', '')
    w = e.get('w') or (max(rong_chu(e.get('title', ''), 17), rong_chu(body, s) * (1.24 if e.get('mono') else 1))
                       + (34 if e.get('mono') else 28))
    lh = 1.25 if e.get('mono') else 1.35
    h = e.get('h') or ((34 + (str(body).count('\n') + 1) * s * 1.35 + 14) if e.get('title')
                       else ((str(body).count('\n') + 1) * s * lh + 20))
    out = [{'t': 'box', 'id': e.get('id'), 'x': e['x'], 'y': e['y'], 'w': w, 'h': h, 'color': c,
            'fill': e.get('fill'), 'weight': 1, 'dashed': e.get('dashed'), '_body': True}]
    if not e.get('_hang'):
        out[0]['panel'] = e.get('title') or str(body).split('\n')[0][:24]
    yy = e['y'] + (8 if e.get('title') else 10)
    if e.get('title'):
        out.append({'t': 'text', 'x': e['x'] + 14, 'y': yy, 'text': e['title'], 'size': 17, 'color': e.get('titleColor', c)})
        out.append({'t': 'line', 'points': [[e['x'] + 12, yy + 26], [e['x'] + w - 12, yy + 26]], 'color': c, 'weight': 1})
        yy += 34
    if body:
        out.append({'t': 'text', 'x': e['x'] + 14, 'y': yy, 'text': body, 'size': s, 'color': e.get('textColor', 'ink'),
                    'mono': e.get('mono')})
    return out


def m_queue(e):
    return VC.m_queue(e, _vc_ctx())


def m_person(e):
    x, y, h, c = e['x'], e['y'], e.get('h', 70), e.get('color', 'ink')
    w = h * 0.5
    r = h * 0.2
    cx = x + w / 2
    anc = {'t': 'anchor', 'id': e['id'], 'x': x - 6, 'y': y, 'w': w + 12, 'h': h}
    out = [{'t': 'ellipse', 'x': cx - r, 'y': y, 'w': 2 * r, 'h': 2 * r, 'color': c, 'fill': e.get('fill')},
           {'t': 'line', 'points': [[cx, y + 2 * r], [cx, y + h * 0.7]], 'color': c},
           {'t': 'line', 'points': [[x, y + h * 0.5], [x + w, y + h * 0.5]], 'color': c},
           {'t': 'line', 'points': [[x + 2, y + h], [cx, y + h * 0.7], [x + w - 2, y + h]], 'color': c},
           anc]
    if e.get('text'):
        s = e.get('size', 16)
        th = round((str(e['text']).count('\n') + 1) * s * 1.35)
        anc['padB'] = 6 + th
        out.append({'t': 'text', 'x': cx, 'y': y + h + 6, 'align': 'center', 'text': e['text'],
                    'size': s, 'color': e.get('textColor') or c})
    return out


def m_cloud(e):
    x, y, w, h, c = e['x'], e['y'], e['w'], e['h'], e.get('color', 'ink')
    pid = e['id']
    P = [(.18, .82), (.05, .62), (.12, .38), (.28, .32), (.36, .12), (.56, .08), (.68, .26), (.86, .28),
         (.96, .5), (.88, .76), (.7, .84), (.5, .92), (.3, .88)]
    out = [{'t': 'line', 'id': f'{pid}~gly~cl', 'points': [[x + px * w, y + py * h] for px, py in P],
            'closed': True, 'smooth': True, 'color': c, 'fill': e.get('fill', 'soft'),
            'dashed': e.get('dashed'), 'weight': e.get('weight', 2)},
           {'t': 'anchor', 'id': pid, 'x': x + w * .05, 'y': y + h * .1, 'w': w * .9, 'h': h * .8, 'shape': 'ellipse'}]
    if e.get('kind') == 'cdn':
        c_res = resolve_color_token(c)
        for k, (px, py) in enumerate(((0.22, 0.24), (0.50, 0.14), (0.78, 0.24))):
            out.append({'t': 'ellipse', 'id': f'{pid}~gly~cdn{k}', 'x': x + px * w - 3, 'y': y + py * h - 3,
                        'w': 6, 'h': 6, 'color': c, 'fill': c_res if c_res in ACCENT else ('soft' if c_res in ('muted', 'line') else 'l4'),
                        'weight': 1, '_no_accent': True})
    if e.get('icon') or e.get('logo'):
        d = min(28, max(22, round(min(w, h) * 0.34)))
        out.extend(VC._place_badge(e, pid, x + w * 0.84, y + h * 0.78, d, c, _vc_ctx()))
    if e.get('text'):
        out.append(_khung({'x': x + w * .15, 'y': y + h * .3, 'w': w * .7, 'h': h * .5, 'text': e['text'],
                           'size': e.get('size', 17), 'color': e.get('textColor') or _mau_nhan(e)}))
    return out


def m_doc(e):
    x, y, w, h, c = e['x'], e['y'], e['w'], e['h'], e.get('color', 'ink')
    k = min(w, h) * 0.26
    pid = e['id']
    out = [{'t': 'line', 'id': f'{pid}~gly~doc', 'points': [[x, y], [x + w - k, y], [x + w, y + k], [x + w, y + h], [x, y + h]],
            'closed': True, 'color': c, 'fill': e.get('fill', 'soft')},
           {'t': 'line', 'id': f'{pid}~gly~fold', 'points': [[x + w - k, y], [x + w - k, y + k], [x + w, y + k]], 'color': c},
           {'t': 'anchor', 'id': pid, 'x': x, 'y': y, 'w': w, 'h': h}]
    if e.get('icon') or e.get('logo'):
        d = min(28, max(20, round(min(w, h) * 0.34)))
        out.extend(VC._place_badge(e, pid, x + w - 4, y + h - 4, d, c, _vc_ctx()))
    if e.get('text'):
        out.append(_khung({'x': x, 'y': y + k * 0.6, 'w': w, 'h': h - k * 0.6, 'text': e['text'],
                           'size': e.get('size', 16), 'color': e.get('textColor') or _mau_nhan(e)}))
    return out


def m_window(e):
    return VC.m_window_plus(e, _vc_ctx())


def _dim_expanded_elem(c, *, copy_el: bool = True):
    """Apply `dim: true` muted styling to one already-expanded element (shared by `m_group` and `extends` `dimBase`)."""
    if copy_el:
        c = copy.deepcopy(c)
    if c.get('t') == 'raw':
        for r in c.get('elements', []):
            if r.get('strokeColor') not in (None, 'transparent'):
                r['strokeColor'] = MAU['muted']
                r['opacity'] = min(r.get('opacity', 100), 50)
            if r.get('backgroundColor') not in (None, 'transparent'):
                r['backgroundColor'] = NEN['fill-soft']
    if c.get('t') == 'image':
        c['opacity'] = min(c.get('opacity', 100), 45)
    elif '~ico~bg' in str(c.get('id', '')):
        c['opacity'] = min(c.get('opacity', 100), 45)
    elif c.get('color') == 'code-fg':
        c['opacity'] = min(c.get('opacity', 100), 65)
    else:
        c['color'] = 'muted'
        for ck in ('textColor', 'labelColor', 'reqColor', 'resColor', 'stepColor', 'pillColor'):
            if c.get(ck):
                c[ck] = 'muted'
        if c.get('pillFill'):
            c['pillFill'] = 'soft'
        if c.get('fill') and c['fill'] != 'code':
            c['fill'] = 'soft'
        for lk in ('to', 'from'):
            if isinstance(c.get(lk), list):
                for item in c[lk]:
                    if isinstance(item, dict):
                        for ck in ('color', 'pillColor', 'stepColor', 'labelColor'):
                            if item.get(ck):
                                item[ck] = 'muted'
                        if item.get('pillFill'):
                            item['pillFill'] = 'soft'
    return c


def m_group(e):
    """Shift a whole cluster by (dx,dy); dim=true turns it muted so it backs the new parts."""
    out = []
    for c in bung(e['elements']):
        c = copy.deepcopy(c)
        dx, dy = e.get('dx', 0), e.get('dy', 0)
        for k in ('x', 'x1', 'x2', 'cx'):
            if k in c:
                c[k] += dx
        for k in ('y', 'y1', 'y2', 'cy'):
            if k in c:
                c[k] += dy
        if 'points' in c:
            c['points'] = [[p[0] + dx, p[1] + dy] for p in c['points']]
        if c.get('t') == 'raw':
            for r in c['elements']:
                r['x'], r['y'] = r.get('x', 0) + dx, r.get('y', 0) + dy
                if e.get('prefix') and r.get('groupIds'):
                    pref = e['prefix']
                    r['groupIds'] = [f'grp_{pref}{g[4:]}' if g.startswith('grp_') else pref + g for g in r['groupIds']]
        if e.get('dim'):
            _dim_expanded_elem(c, copy_el=False)
        if e.get('prefix'):
            pref = e['prefix']
            for k in ('id', 'from', 'to'):
                if c.get(k):
                    if isinstance(c[k], list):
                        c[k] = [pref + x if isinstance(x, str) else dict(x, id=pref + x['id']) if isinstance(x, dict) and x.get('id') else x for x in c[k]]
                    else:
                        c[k] = pref + c[k]
            if c.get('_ve_id'):
                c['_ve_id'] = pref + c['_ve_id']
            if c.get('_groups'):
                c['_groups'] = [f'grp_{pref}{g[4:]}' if g.startswith('grp_') else pref + g for g in c['_groups']]
            if c.get('t') == 'raw':
                for r in c.get('elements', []):
                    cd = r.get('customData')
                    if isinstance(cd, dict) and isinstance(cd.get('veId'), str) and cd['veId']:
                        r['customData'] = {**cd, 'veId': pref + cd['veId']}
        out.append(c)
    return out


def _co_phan_tu(k, *, with_overhang=False):
    """Width and height of a child inside row/col: measure expanded macro geometry (including below-labels & stack offsets).

    Returns `(w, h)` by default, or `(w, h, left_over, top_over)` when `with_overhang=True`.
    """
    if k.get('t') in SHAPES and 'w' in k and 'h' in k and not k.get('tag') and not k.get('tags'):
        return (k['w'], k['h'], 0, 0) if with_overhang else (k['w'], k['h'])
    tmp = dict(k, x=0, y=0)
    if tmp.get('t') in ('db', 'pipe', 'queue', 'stack', 'person', 'cloud', 'doc', 'window',
                        'cache', 'bucket', 'gateway', 'lb', 'service', 'monitor', 'ai', 'node',
                        'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'bus',
                        'cells', 'grid', 'table', 'entity', 'code',
                        'c4', 'k8s', 'uml', 'state', 'sticky', 'bubble', 'gantt', 'mindmap', 'bar', 'donut',
                        'matrix', 'funnel', 'trace', 'sankey', 'wireframe'):
        tmp.setdefault('id', '_m')
    els = bung([tmp])
    xs, ys = [], []
    for c in els:
        ct = c.get('t')
        if ct in SHAPES + ('anchor', 'image'):
            xs += [c['x'], c['x'] + c['w'] + c.get('padR', 0)]
            ys += [c['y'] - c.get('padT', 0), c['y'] + c['h'] + c.get('padB', 0)]
        elif ct == 'text' and c.get('text'):
            sz = c.get('size', 16)
            tw = rong_chu(c['text'], sz)
            th = (str(c['text']).count('\n') + 1) * sz * 1.35
            al = c.get('align', 'left')
            tx = c['x'] - (tw / 2 if al == 'center' else (tw if al == 'right' else 0))
            xs += [tx, tx + tw]
            ys += [c['y'], c['y'] + th]
        elif c.get('points'):
            xs += [p[0] for p in c['points']]
            ys += [p[1] for p in c['points']]
    left_over = max(0, -min(xs)) if xs else 0
    top_over = max(0, -min(ys)) if ys else 0
    mw = (max(xs) - min(xs)) if xs else 0
    mh = (max(ys) - min(ys)) if ys else 0
    w_res, h_res = max(k.get('w', 0), mw), max(k.get('h', 0), mh)
    return (w_res, h_res, left_over, top_over) if with_overhang else (w_res, h_res)


def m_row(e):
    """Lay child elements out in an evenly spaced row (or column): no hand-computed x,y."""
    col, gap = e['t'] == 'col', e.get('gap', 76)
    chay, out = (e['y'] if col else e['x']), []
    kids = e['elements']
    sizes = [_co_phan_tu(k, with_overhang=True) for k in kids]
    lon = max((s[0] if col else s[1]) for s in sizes) if sizes else 0
    for k, (kw, kh, lo, to) in zip(kids, sizes):
        k = dict(k)
        if col:
            k['y'] = chay + to
            k['x'] = (e['x'] + (lon - kw) / 2 if e.get('align', 'center') == 'center' else e['x']) + lo
            chay += kh + gap
        else:
            k['x'] = chay + lo
            k['y'] = (e['y'] + (lon - kh) / 2 if e.get('align', 'center') == 'center' else e['y']) + to
            chay += kw + gap
        out.append(k)
    return bung(out)


def m_icon(e):
    active = get_active_ctx()
    nap_fn = lambda: _nap_icon(ctx=active)
    name = e['name'].strip().lower()
    vdb = nap_fn()
    c = e.get('color', 'ink')
    pid = e.get('id') or f"icon@{e['x']},{e['y']}"
    use_vec = name in vdb and e.get('iconStyle') != 'brand'
    if use_vec:
        raw, w, h = VC._scale_vector_icon(vdb[name]['elements'], e['x'], e['y'], e.get('w'), e.get('h', 56),
                                          c, e.get('fill', 'soft'), mau, nen, keep_text=bool(e.get('keepText')))
        out = [{'t': 'raw', 'elements': raw}, {'t': 'anchor', 'id': pid, 'x': e['x'], 'y': e['y'], 'w': w, 'h': h}]
    else:
        res = (VC._giai_icon(name, e.get('iconStyle', active.icon_style), nap_fn, _engine_icons())
               or VC._giai_icon(name, 'brand', nap_fn, _engine_icons()))
        if not res:
            chet(f"icon '{e['name']}' does not exist. Run `ve.py --icons` to list icons.")
        if res['mode'] == 'brand':
            d = e.get('w') or e.get('h', 52)
            w = h = d
            out = VC._badge_icon(pid, name, e['x'] + d / 2, e['y'] + d / 2, d, c, 'brand',
                                 mau, nen, nap_fn, _engine_icons(), chet)
            out.append({'t': 'anchor', 'id': pid, 'x': e['x'], 'y': e['y'], 'w': w, 'h': h})
        else:
            raw, w, h = VC._scale_vector_icon(res['elements'], e['x'], e['y'], e.get('w'), e.get('h', 56),
                                              c, e.get('fill', 'soft'), mau, nen, keep_text=bool(e.get('keepText')))
            out = [{'t': 'raw', 'elements': raw}, {'t': 'anchor', 'id': pid, 'x': e['x'], 'y': e['y'], 'w': w, 'h': h}]
    if e.get('text'):
        sz = e.get('size', 16)
        th = round((str(e['text']).count('\n') + 1) * sz * 1.35)
        for item in out:
            if item.get('t') == 'anchor' and item.get('id') == pid:
                item['padB'] = 6 + th
                break
        out.append({'t': 'text', 'x': e['x'] + w / 2, 'y': e['y'] + h + 6, 'align': 'center',
                    'text': e['text'], 'size': sz, 'color': c})
    return out


def m_boundary(e):
    return VLAY.m_boundary(e, _vc_ctx())


def m_c4(e):
    return VEXT.m_c4(e, _vc_ctx())


def m_k8s(e):
    return VEXT.m_k8s(e, _vc_ctx())


def m_cloudzone(e):
    return VEXT.m_cloudzone(e, _vc_ctx())


def m_uml(e):
    return VEXT.m_uml(e, _vc_ctx())


def m_state(e):
    return VEXT.m_state(e, _vc_ctx())


def m_brace(e):
    return VEXT.m_brace(e, _vc_ctx())


def m_sticky(e):
    return VEXT.m_sticky(e, _vc_ctx())


def m_bubble(e):
    return VEXT.m_bubble(e, _vc_ctx())


def m_gantt(e):
    return VEXT.m_gantt(e, _vc_ctx())


def m_mindmap(e):
    return VEXT.m_mindmap(e, _vc_ctx())


def m_bar(e):
    return VEXT.m_bar(e, _vc_ctx())


def m_donut(e):
    return VEXT.m_donut(e, _vc_ctx())


def m_matrix(e):
    return VEXT.m_matrix(e, _vc_ctx())


def m_funnel(e):
    return VEXT.m_funnel(e, _vc_ctx())


def m_trace(e):
    return VEXT.m_trace(e, _vc_ctx())


def m_sankey(e):
    return VEXT.m_sankey(e, _vc_ctx())


def m_wireframe(e):
    return VEXT.m_wireframe(e, _vc_ctx())


MACRO = {'frame': m_frame, 'cells': m_cells, 'grid': m_grid, 'table': m_table, 'entity': m_entity,
         'code': m_code, 'axis': m_axis, 'span': m_span, 'plot': m_plot, 'sequence': m_sequence,
         'tree': m_tree, 'ring': m_ring, 'lanes': m_lanes, 'swimlane': m_swimlane, 'start': m_start, 'end': m_end,
         'stack': m_stack, 'cross': m_cross, 'check': m_check, 'badge': m_badge, 'note': m_note, 'legend': m_legend,
         'db': m_db, 'cache': m_cache, 'bucket': m_bucket, 'queue': m_queue, 'pipe': m_pipe,
         'gateway': m_gateway, 'lb': m_gateway, 'service': m_service, 'monitor': m_monitor, 'ai': m_ai,
         'rack': m_rack, 'net': m_net, 'eip': m_eip, 'repo': m_repo, 'lake': m_lake,
         'ledger': m_ledger, 'cluster': m_cluster, 'bus': m_bus, 'node': m_node, 'boundary': m_boundary,
         'steps': m_steps, 'card': m_card, 'person': m_person, 'cloud': m_cloud, 'doc': m_doc, 'window': m_window,
         'group': m_group, 'row': m_row, 'col': m_row, 'icon': m_icon, 'flow': m_flow,
         # Phase P4 extended primitives
         'c4': m_c4, 'k8s': m_k8s, 'cloudzone': m_cloudzone, 'uml': m_uml, 'state': m_state,
         'brace': m_brace, 'sticky': m_sticky, 'bubble': m_bubble, 'gantt': m_gantt,
         'mindmap': m_mindmap, 'bar': m_bar, 'donut': m_donut,
         # Phase P7 next-gen primitives
         'matrix': m_matrix, 'funnel': m_funnel, 'trace': m_trace, 'sankey': m_sankey, 'wireframe': m_wireframe,
         # Phase P9B cloud provider visual idioms
         'cloudsvc': m_cloudsvc,
         # Phase P9C geometric shapes, 2.5D isostack, rich actors & comparison matrix
         'hexagon': m_hexagon, 'octagon': m_octagon, 'parallelogram': m_parallelogram,
         'trapezoid': m_trapezoid, 'chevron': m_chevron, 'stadium': m_stadium, 'pill': m_stadium,
         'cylinder': m_cylinder, 'banner': m_banner, 'isostack': m_isostack,
         'actor': m_actor, 'comparison': m_comparison,
         # Phase P10C AI/Systems diagrams & P10E 2.5D Isometric Scene
         'context_window': m_context_window, 'packet': m_packet, 'radar': m_radar, 'datastruct': m_datastruct,
         'isoscene': m_isoscene}
MACROS = MACRO
GOC = SHAPES + ('arrow', 'line', 'text', 'anchor', 'raw', 'image', 'fanout', 'fanin', 'trunk', 'pair', 'callout')
GROUPED_MACROS = frozenset({
    'db', 'cache', 'bucket', 'queue', 'pipe', 'gateway', 'lb', 'service', 'stack', 'window',
    'cloud', 'monitor', 'ai', 'rack', 'net', 'eip', 'repo', 'lake', 'ledger', 'cluster', 'bus',
    'node', 'cloudsvc', 'doc', 'person', 'actor', 'entity', 'code', 'card', 'badge', 'start', 'end', 'icon',
    'frame', 'boundary', 'note',
    'c4', 'k8s', 'cloudzone', 'uml', 'state', 'brace', 'sticky', 'bubble', 'bar', 'donut',
    'matrix', 'funnel', 'trace', 'sankey', 'wireframe',
    'hexagon', 'octagon', 'parallelogram', 'trapezoid', 'chevron', 'stadium', 'pill',
    'cylinder', 'banner', 'isostack', 'comparison',
    'context_window', 'packet', 'radar', 'datastruct', 'isoscene',
})


# ───────────────────────── expansion & skeleton ─────────────────────────
def _ten(e, i):
    """Name an element the way its author can find it in the spec: index, type, id, start of its text."""
    if not isinstance(e, dict):
        return f'element {i} ({json.dumps(e, ensure_ascii=False)[:40]})'
    bits = [f"t='{e.get('t')}'"] + [f"{k}='{e[k]}'" for k in ('id', 'from', 'to') if e.get(k)]
    txt = e.get('text') or e.get('title') or e.get('name')
    if isinstance(txt, str) and txt:
        bits.append(f'text “{txt[:24]}”')
    return f"element {i} ({', '.join(bits)})"


CAN = {'box': 'x y w h', 'ellipse': 'x y w h', 'diamond': 'x y w h', 'text': 'x y text', 'image': 'x y w h fileId',
       'fanout': 'from to', 'fanin': 'from to', 'trunk': 'from to', 'pair': 'from to', 'callout': 'from to'}


_BUILTIN_LOGO_URLS: frozenset[str] | None = None


def _builtin_logo_urls() -> frozenset[str]:
    global _BUILTIN_LOGO_URLS
    if _BUILTIN_LOGO_URLS is None:
        logos = VC._nap_logos().get('icons', {})
        _BUILTIN_LOGO_URLS = frozenset(
            VC._svg_data_url(ic['w'], ic['h'], ic['body'])
            for ic in logos.values()
            if isinstance(ic, dict) and 'w' in ic and 'h' in ic and 'body' in ic
        )
    return _BUILTIN_LOGO_URLS


def _is_allowed_image_data_url(url) -> bool:
    if not isinstance(url, str) or not url:
        return False
    if url in _builtin_logo_urls():
        return True
    return VSAN.is_safe_data_image_url(url)


MAX_LINK_LEN = 2048
MAX_TOOLTIP_LEN = 500
_TOOLTIP_CTRL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+')


def validate_link(val, label: str = 'element') -> str | None:
    """Validate optional interactive `link` via `ve_svg_sanitize.is_safe_svg_href(..., tag='a')`."""
    if val is None or val == '':
        return None
    if not isinstance(val, str):
        chet(f"{label}: link must be a string, got {type(val).__name__}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in val):
        chet(f"{label}: unsafe link containing control characters")
    cleaned = val.strip()
    if not cleaned or len(cleaned) > MAX_LINK_LEN or not VSAN.is_safe_svg_href(cleaned, tag='a'):
        chet(
            f"{label}: unsafe link '{cleaned[:60]}' "
            "(only https://, #fragment, or safe relative paths are allowed)"
        )
    return cleaned


def validate_tooltip(val, label: str = 'element') -> str | None:
    """Validate and cap optional plain-text `tooltip` (`MAX_TOOLTIP_LEN` chars)."""
    if val is None or val == '':
        return None
    if isinstance(val, bool) or not isinstance(val, str):
        chet(f"{label}: tooltip must be a string, got {type(val).__name__}")
    cleaned = _TOOLTIP_CTRL_RE.sub('', val).replace('\r\n', '\n').replace('\r', '\n').strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_TOOLTIP_LEN:
        cleaned = cleaned[:MAX_TOOLTIP_LEN]
    return cleaned


def _kiem_raw_links(e, i):
    """Validate optional `link` attributes inside `t: "raw"` elements against safe URL schemes."""
    raw_els = e.get('elements')
    if not isinstance(raw_els, list):
        chet(f"{_ten(e, i)}: raw element requires an 'elements' list")
    for r_el in raw_els:
        if not isinstance(r_el, dict):
            continue
        if 'link' in r_el and r_el['link'] not in (None, ''):
            lnk = r_el['link']
            if not isinstance(lnk, str) or not VSAN.is_safe_svg_href(lnk, tag='a'):
                chet(f"{_ten(e, i)}: unsafe link '{str(lnk)[:60]}' on raw element (only https://, #fragment, or relative paths are allowed)")


def _kiem_goc(e, i):
    """Check a primitive before it is built, so a missing or wrong-typed property names its element
    instead of surfacing as a bare KeyError/TypeError from deep inside the builder."""
    for k in CAN.get(e['t'], '').split():
        if k not in e:
            chet(f'{_ten(e, i)}: missing property {k}. See references/spec.md')
    for k in ('x', 'y', 'w', 'h', 'size', 'weight', 'bend', 'opacity'):
        if k in e and e[k] is not None and (isinstance(e[k], bool) or not isinstance(e[k], (int, float))):
            chet(f'{_ten(e, i)}: {k} must be a number, got {json.dumps(e[k], ensure_ascii=False)}')
    if 'link' in e:
        validate_link(e.get('link'), _ten(e, i))
    if 'tooltip' in e:
        validate_tooltip(e.get('tooltip'), _ten(e, i))
    if e['t'] == 'raw':
        _kiem_raw_links(e, i)
    elif e['t'] == 'image':
        data_url = e.get('dataURL')
        if data_url is not None and data_url != '' and not _is_allowed_image_data_url(data_url):
            chet(f"{_ten(e, i)}: unsafe image dataURL (only safe base64 data:image/* URLs are allowed)")
    if e['t'] in ('arrow', 'line'):
        if 'points' in e:
            pts = e['points']
            if (not isinstance(pts, list) or len(pts) < 2
                    or not all(isinstance(q, (list, tuple)) and len(q) == 2 and all(isinstance(c, (int, float)) for c in q) for q in pts)):
                chet(f'{_ten(e, i)}: points must be a list of two or more [x, y] pairs')
        elif e['t'] == 'line' or not ('from' in e and 'to' in e):
            chet(f"{_ten(e, i)}: needs `points`" + ('' if e['t'] == 'line' else ", or both `from` and `to`"))


def _with_sub_line(e, left=0):
    """A plain shape whose `sub` is a smaller grey line under the label, the two placed as one block, `left` units in.

    Lines are broken here and not by Excalidraw, because the `sub` starts where the label ends. `_need` is the size
    that holds the block when the shape does not: a higher box, or a round shape around the unbroken lines.
    """
    pid = e.get('id') or f"{e['t']}@{e['x']},{e['y']}"
    sizes = (e.get('size', 20), max(12, e.get('size', 20) - 4))
    written = texts = [str(e['text']), str(e['sub'])]

    def size_of(texts):
        return max(map(_sub_line_width, texts, sizes)), sum(map(VM.est_text_height, texts, sizes))

    def room(high):             # width of the shape at the edge of a block of this height
        off = min(1, high / e['h'])
        return (e['w'] - left) * {'ellipse': math.sqrt(1 - off * off), 'diamond': 1 - off}.get(e['t'], 1)

    for _ in range(3):          # a broken line makes the block higher, and a round shape is narrower there
        texts = [VEXT._wrap_text(txt, room(size_of(texts)[1]) - 10, s, _sub_line_width) for txt, s in zip(texts, sizes)]
    wide, high = size_of(texts)
    label_h = VM.est_text_height(texts[0], sizes[0])
    pad = e['h'] * {'ellipse': .15, 'diamond': .25}.get(e['t'], 0) + 5
    start = {'top': pad, 'bottom': e['h'] - pad - high}.get(e.get('valign'), (e['h'] - high) / 2)
    align = e.get('align', 'center')
    spare = (e['w'] - left) * .15           # so that Excalidraw does not break a line again that it measures a little wider
    x = e['x'] + left - spare * {'left': 0, 'right': 1}.get(align, .5)
    ghosts = [_khung({'x': x, 'y': e['y'] + y - 6, 'w': e['w'] - left + spare, 'h': h + 12, 'text': txt, 'size': s, 'color': c},
                     id=f'{pid}~{part}', align=align)
              for part, y, h, txt, s, c in (
                  ('lab', start, label_h, texts[0], sizes[0], e.get('textColor') or _mau_nhan(e, None)),
                  ('sub', start + label_h, high - label_h, texts[1], sizes[1], e.get('subColor', 'muted')))]
    base = {k: v for k, v in e.items() if k not in ('text', 'sub', 'subColor')} | {'id': pid}
    if wide > room(high - 6) - 10 or high > e['h'] - 2:
        k, more = {'ellipse': (1.42, 20), 'diamond': (2, 24)}.get(e['t'], (1, 14))
        wide, high = size_of(texts if e['t'] == 'box' else written)
        base['_need'] = (max(e['w'], math.ceil(k * wide + more + left)), max(e['h'], math.ceil(k * high + more)))
    return [base, *ghosts]


def _sub_line_width(txt, size):
    """Width of the text as Excalidraw measures it: about 5% more than the table says."""
    return VM.est_text_width(txt, size) * 1.05


def _box_co_icon(e):
    """Expand a plain `box` carrying `icon`/`logo` into the box + corner/inline icon badge."""
    base = {k: v for k, v in e.items() if k not in ('icon', 'logo', 'iconStyle', 'iconPos', 'iconSize')}
    pid = e.get('id') or f"box@{e['x']},{e['y']}"
    d = min(28, max(22, round(e['h'] * 0.44)))
    out = []
    if e.get('text') and e.get('sub'):
        out.extend(_with_sub_line(base, d + 8 if e.get('iconPos') == 'left' else 0))
    elif e.get('iconPos') == 'left' and e.get('text'):
        txt = base.pop('text')
        out.append(base)
        out.append(_khung({'x': e['x'] + d + 12, 'y': e['y'] + 2, 'w': max(e['w'] - d - 16, e['w'] * 0.6),
                           'h': e['h'] - 4, 'text': txt, 'size': e.get('size', 18),
                           'color': e.get('textColor') or _mau_nhan(e, None)}))
    else:
        out.append(base)
    out.extend(VC._place_badge(e, pid, e['x'] + e['w'] - 4, e['y'] + 4, d, e.get('color', 'ink'), _vc_ctx()))
    return out


def _tag_group(items, gid):
    """Attach Excalidraw group id `gid` to every visible child element of a composite component."""
    for c in items:
        if not isinstance(c, dict) or c.get('t') in ('anchor', 'arrow', 'fanout', 'fanin', 'pair', 'callout'):
            continue
        grps = list(c.get('_groups') or [])
        if gid not in grps:
            grps.append(gid)
        c['_groups'] = grps
        if c.get('t') == 'raw':
            for r in c.get('elements', []):
                rgrps = list(r.get('groupIds') or [])
                if gid not in rgrps:
                    rgrps.append(gid)
                r['groupIds'] = rgrps
    return items


def _body_box_of(kids, fallback_e):
    """Extract `(x, y, w, h)` anchor/primary box from expanded component elements for tag anchoring."""
    eid = fallback_e.get('id')
    for c in kids:
        if c.get('t') == 'anchor' and (not eid or c.get('id') == eid):
            return (c['x'], c['y'], c['w'], c['h'])
    for c in kids:
        if c.get('t') in SHAPES and not c.get('ghost') and '~' not in str(c.get('id', '')):
            return (c['x'], c['y'], c['w'], c['h'])
    return (fallback_e.get('x', 0), fallback_e.get('y', 0), fallback_e.get('w', 100), fallback_e.get('h', 56))


MULTI_ID_MACROS = frozenset({
    'sequence', 'swimlane', 'lanes', 'ring', 'tree', 'mindmap', 'gantt',
    'matrix', 'funnel', 'trace', 'sankey', 'wireframe',
})


def _tag_ve_id(items, full_id, *, preserve_distinct_ids=False):
    """Attach source spec `_ve_id` to expanded elements so `dung()` emits `customData.veId`."""
    if not full_id:
        return items
    for idx, c in enumerate(items):
        if not isinstance(c, dict):
            continue
        if preserve_distinct_ids and c.get('_ve_id'):
            continue
        if c.get('_ve_id') != full_id:
            items[idx] = dict(c, _ve_id=full_id)
    return items


def _tag_ve_interaction(items, link, tooltip, *, preserve_distinct=False):
    """Attach validated `_ve_link` and `_ve_tooltip` onto expanded elements."""
    if not link and not tooltip:
        return items
    for idx, c in enumerate(items):
        if not isinstance(c, dict) or c.get('t') == 'anchor':
            continue
        updates = {}
        if link and not (preserve_distinct and c.get('_ve_link')):
            updates['_ve_link'] = link
        if tooltip and not (preserve_distinct and c.get('_ve_tooltip')):
            updates['_ve_tooltip'] = tooltip
        if updates:
            items[idx] = {**c, **updates}
    return items


def _attach_ve_meta(el, ve_id, *, link=None, tooltip=None, src=None):
    """Attach `customData.veId` / `veRole` / `veTooltip` / v7 surface fx and `link` without clobbering existing metadata."""
    cd = dict(el.get('customData') or {})
    changed = False
    if ve_id:
        cd['veId'] = ve_id
        cd.setdefault('veRole', 'part')
        changed = True
    if tooltip:
        cd['veTooltip'] = tooltip
        changed = True
    if isinstance(src, dict):
        if src.get('_ve_elev'):
            cd['veElev'] = int(src['_ve_elev'])
            changed = True
        if src.get('_ve_surf'):
            cd['veSurf'] = str(src['_ve_surf'])
            changed = True
        if src.get('_ve_glow'):
            cd['veGlow'] = str(src['_ve_glow'])
            changed = True
        if src.get('_ve_fw'):
            cd['veFw'] = str(src['_ve_fw'])
            changed = True
        if src.get('_ve_tab'):
            cd['veTab'] = True
            changed = True
    if changed:
        el['customData'] = cd
    if link and not el.get('link'):
        el['link'] = link
    return el


def extract_element_meta(elements, raw=None) -> dict[str, dict[str, str]]:
    """Collect `{ve_id: {'link': ..., 'tooltip': ...}}` from compiled skeleton/raw or Excalidraw elements."""
    meta: dict[str, dict[str, str]] = {}
    pool = list(elements or ()) + list(raw or ())
    for el in pool:
        if not isinstance(el, dict):
            continue
        cd = el.get('customData') if isinstance(el.get('customData'), dict) else {}
        ve_id = cd.get('veId') or el.get('_ve_id') or el.get('id')
        if not isinstance(ve_id, str) or not ve_id or '~' in ve_id or ve_id.startswith(_AUTO_ID_PREFIXES):
            continue
        raw_link = el.get('link') or el.get('_ve_link')
        safe_link = None
        if isinstance(raw_link, str) and raw_link.strip():
            cand = raw_link.strip()
            if (
                not any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_link)
                and len(cand) <= MAX_LINK_LEN
                and VSAN.is_safe_svg_href(cand, tag='a')
            ):
                safe_link = cand
        raw_tip = cd.get('veTooltip') or el.get('_ve_tooltip') or el.get('tooltip')
        safe_tip = None
        if isinstance(raw_tip, str) and raw_tip.strip():
            t_clean = _TOOLTIP_CTRL_RE.sub('', raw_tip).replace('\r\n', '\n').replace('\r', '\n').strip()
            if t_clean:
                safe_tip = t_clean[:MAX_TOOLTIP_LEN]
        if safe_link or safe_tip:
            entry = meta.setdefault(ve_id, {})
            if safe_link and 'link' not in entry:
                entry['link'] = safe_link
            if safe_tip and 'tooltip' not in entry:
                entry['tooltip'] = safe_tip
    return meta


def _is_deco_el_id(eid):
    return '~ico~' in eid or '~gly~tag' in eid or '~gly~zpill' in eid or '~hach' in eid


def _assign_primary_roles(out, raw):
    """Mark the single primary body/container shape as `veRole: 'primary'` for each emitted `veId`."""
    by_ve_id = {}
    for el in out + raw:
        cd = el.get('customData')
        if isinstance(cd, dict) and isinstance(cd.get('veId'), str) and cd['veId']:
            by_ve_id.setdefault(cd['veId'], []).append(el)

    bindable = ('rectangle', 'ellipse', 'diamond')
    for ve_id, group in by_ve_id.items():
        primary = None
        # 1. Exact ID match that is not a transparent ghost or decoration
        for el in group:
            eid = str(el.get('id') or '')
            if eid == ve_id and el.get('strokeColor') != 'transparent' and not _is_deco_el_id(eid):
                primary = el
                break
        # 2. Explicit body / front-most stack card (`<id>~body`, `<id>~0`)
        if primary is None:
            for el in group:
                eid = str(el.get('id') or '')
                if eid in (f'{ve_id}~body', f'{ve_id}~0') and el.get('strokeColor') != 'transparent':
                    primary = el
                    break
        # 3. Largest non-ghost, non-decoration bindable shape (`>=` prefers front-most stacked element)
        if primary is None:
            best_area = -1.0
            for el in group:
                eid = str(el.get('id') or '')
                if (el.get('type') in bindable
                        and el.get('strokeColor') != 'transparent'
                        and not _is_deco_el_id(eid)):
                    area = float(el.get('width', 0) or 0) * float(el.get('height', 0) or 0)
                    if area >= best_area:
                        best_area = area
                        primary = el
        # 4. First non-decoration, non-text element (e.g. cylinder silhouette lines, arrows, icons)
        if primary is None:
            for el in group:
                eid = str(el.get('id') or '')
                if el.get('type') != 'text' and not _is_deco_el_id(eid):
                    primary = el
                    break
        # 5. Fallback to first element in group (e.g. text-only or ghost-only element)
        if primary is None and group:
            primary = group[0]
        if primary is not None:
            primary['customData'] = {**primary['customData'], 'veRole': 'primary'}


_AUTO_ID_PREFIXES = (
    'note@', 'badge@', 'icon@', 'frame@', 'bnd@', 'code@',
    'c4@', 'k8s@', 'uml@', 'state@', 'sticky@', 'bubble@', 'brace@',
    'gantt@', 'mindmap@', 'bar@', 'donut@', 'cloudzone@', 'cloudsvc@',
    'matrix@', 'funnel@', 'trace@', 'sankey@', 'wireframe@',
    'hex@', 'oct@', 'para@', 'trap@', 'chev@', 'pill@', 'cyl@', 'bnr@', 'box@', 'ellipse@', 'diamond@',
    'isostack@', 'actor@', 'cmp@',
    'ctxw@', 'pkt@', 'radar@', 'ds@', 'isoscene@',
)

_COMPOSITE_OUTER_ANCHOR_MACROS = frozenset({
    'swimlane', 'sequence', 'lanes', 'tree', 'flow', 'plot', 'steps', 'row', 'col',
})


def _kids_outer_bbox(kids):
    """Compute `(min_x, min_y, max_x, max_y)` across expanded base elements for composite macro outer anchors."""
    xs, ys = [], []
    for c in kids:
        if not isinstance(c, dict):
            continue
        ct = c.get('t')
        if ct in SHAPES + ('anchor', 'image'):
            xs += [c['x'], c['x'] + c['w'] + c.get('padR', 0)]
            ys += [c['y'] - c.get('padT', 0), c['y'] + c['h'] + c.get('padB', 0)]
        elif ct == 'text' and c.get('text'):
            sz = c.get('size', 16)
            tw = rong_chu(c['text'], sz)
            th = (str(c['text']).count('\n') + 1) * sz * 1.35
            al = c.get('align', 'left')
            tx = c['x'] - (tw / 2 if al == 'center' else (tw if al == 'right' else 0))
            xs += [tx, tx + tw]
            ys += [c['y'], c['y'] + th]
        elif c.get('points'):
            xs += [p[0] for p in c['points']]
            ys += [p[1] for p in c['points']]
    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs), max(ys)


_COLOR_MODE_TYPES = frozenset({
    'node', 'cloudsvc', 'db', 'cache', 'bucket', 'queue', 'pipe', 'gateway', 'lb',
    'service', 'stack', 'window', 'cloud', 'monitor', 'ai', 'rack', 'net', 'eip',
    'repo', 'lake', 'ledger', 'cluster', 'bus', 'k8s', 'c4', 'doc', 'person', 'actor',
})

_SHADOWABLE_TYPES = frozenset({
    'box', 'ellipse', 'diamond', 'card', 'service', 'node', 'cloudsvc', 'sticky',
    'c4', 'k8s', 'frame', 'cloudzone', 'hexagon', 'octagon', 'parallelogram',
    'trapezoid', 'chevron', 'stadium', 'pill', 'cylinder', 'banner',
})


_NON_BODY_ID_FRAGMENTS = (
    '~ico~', '~shd~', '~gly~stripe', '~gly~pill', '~gly~rep', '~gly~rib',
    '~gly~stat', '~gly~port', '~gly~zpill', '~gly~tag', '~gly~shade',
    '~gly~ld', '~gly~btr', '~gly~bfl', '~gly~st', '~hach',
)


def _normalize_elevation(raw, default: int = 0) -> int:
    if raw is None:
        return default
    if raw is True:
        return 1
    if raw is False:
        return 0
    try:
        v = int(raw)
        return max(0, min(3, v))
    except (TypeError, ValueError):
        return default


def _normalize_font_weight(raw) -> str | None:
    if raw is None:
        return None
    s = str(raw).strip().lower()
    return _FONT_WEIGHT_MAP.get(s)


_STATUS_DOT_COLORS: dict[str, str] = {
    'healthy': 'emerald', 'ok': 'emerald', 'up': 'emerald', 'active': 'emerald',
    'degraded': 'warn', 'warn': 'warn', 'warning': 'warn', 'slow': 'warn',
    'down': 'err', 'error': 'err', 'critical': 'err', 'failed': 'err',
    'beta': 'cyan', 'preview': 'cyan', 'new': 'cyan',
    'deprecated': 'muted', 'idle': 'muted', 'paused': 'muted',
}


def _build_status_dot_el(e_work: dict, bbox: tuple[float, float, float, float]) -> list[dict]:
    """Build a crisp semantic status indicator dot at top-right of `bbox` when `statusDot` is set."""
    raw_st = e_work.get('statusDot')
    if not raw_st:
        return []
    key = str(raw_st).strip().lower()
    col = _STATUS_DOT_COLORS.get(key)
    if col is None:
        tok = resolve_color_token(key)
        col = tok if tok in MAU else 'emerald'
    bx, by, bw, _bh = bbox
    if bw <= 10:
        return []
    eid = str(e_work.get('id') or f'st@{bx:.0f},{by:.0f}')
    # Place cleanly below top-right ribbon when both are present so neither hides the other
    cx = round(bx + bw - 13.0, 2)
    cy = round(by + (24.0 if e_work.get('ribbon') else 12.0), 2)
    fill_tok = col if col in ACCENT else 'soft'
    return [
        {'t': 'ellipse', 'id': f'{eid}~gly~statH', 'x': round(cx - 7.0, 2), 'y': round(cy - 7.0, 2),
         'w': 14.0, 'h': 14.0, 'ghost': True, 'fill': fill_tok, 'opacity': 35, 'rough': 0, '_no_accent': True},
        {'t': 'ellipse', 'id': f'{eid}~gly~statD', 'x': round(cx - 4.0, 2), 'y': round(cy - 4.0, 2),
         'w': 8.0, 'h': 8.0, 'color': col, 'fill': fill_tok, 'weight': 1.8, 'rough': 0, '_no_accent': True},
    ]


def _build_replicas_els(e_work: dict, bbox: tuple[float, float, float, float], kids: list[dict]) -> tuple[list[dict], list[dict]]:
    """Build universal staggered rear stack + `×N` badge pill when `replicas` is set and not already drawn."""
    raw_rep = e_work.get('replicas')
    if raw_rep is None or raw_rep is False or raw_rep == 1 or raw_rep == '1':
        return [], []
    if any('~gly~rep' in str(c.get('id', '')) for c in kids if isinstance(c, dict)):
        return [], []
    bx, by, bw, bh = bbox
    if bw <= 10 or bh <= 10:
        return [], []
    eid = str(e_work.get('id') or f'rep@{bx:.0f},{by:.0f}')
    col = str(e_work.get('color') or 'ink')
    rtxt = f'×{raw_rep}' if (isinstance(raw_rep, int) or str(raw_rep).isdigit()) else str(raw_rep)
    rw = max(46.0, round(rong_chu(rtxt, 12) * 1.32 + 24.0, 1))
    rh = 28.0
    under_els = [{
        't': 'box', 'id': f'{eid}~gly~repst', 'x': round(bx + 6.0, 2), 'y': round(by - 6.0, 2),
        'w': round(bw, 2), 'h': round(bh, 2), 'color': col, 'fill': 'soft',
        'weight': 1.2, 'opacity': 80, 'rough': 0, '_no_accent': True,
    }]
    over_els = [{
        't': 'box', 'id': f'{eid}~gly~rep', 'x': round(bx + bw - rw - 6.0, 2), 'y': round(by + bh - rh * 0.5, 2),
        'w': rw, 'h': rh, 'color': col, 'fill': 'soft', 'weight': 1.2, 'rough': 0,
        'text': rtxt, 'size': 12, 'textColor': 'ink', '_ve_fw': '600', '_ve_tab': True, '_no_accent': True,
    }]
    return under_els, over_els


def _iter_normalized_ports(ports_cfg) -> list[tuple[str, str, str, str | None]]:
    """Normalize `ports` spec into `(side, port_id, port_label, color)` tuples."""
    res: list[tuple[str, str, str, str | None]] = []
    if isinstance(ports_cfg, dict):
        for side in ('left', 'right', 'top', 'bottom'):
            items = ports_cfg.get(side)
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, dict):
                    pid_s = str(item.get('id') or item.get('name') or item.get('label') or '').strip()
                    plab = str(item.get('label') or item.get('name') or pid_s).strip()
                    pcol = item.get('color')
                else:
                    pid_s = str(item).strip()
                    plab = pid_s
                    pcol = None
                if pid_s:
                    res.append((side, pid_s, plab, pcol))
    elif isinstance(ports_cfg, list):
        for item in ports_cfg:
            if isinstance(item, dict):
                side = str(item.get('side') or 'right').strip().lower()
                if side not in ('left', 'right', 'top', 'bottom'):
                    side = 'right'
                pid_s = str(item.get('id') or item.get('name') or item.get('label') or '').strip()
                plab = str(item.get('label') or item.get('name') or pid_s).strip()
                pcol = item.get('color')
                if pid_s:
                    res.append((side, pid_s, plab, pcol))
    return res


def _build_ports_els(e_work: dict, bbox: tuple[float, float, float, float]) -> list[dict]:
    """Emit crisp pin circles, micro-labels, and named `nodeId:portId` sub-anchors on `bbox`."""
    ports_cfg = e_work.get('ports')
    if not ports_cfg:
        return []
    norm = _iter_normalized_ports(ports_cfg)
    if not norm:
        return []
    bx, by, bw, bh = bbox
    eid = str(e_work.get('id') or f'p@{bx:.0f},{by:.0f}')
    base_col = str(e_work.get('color') or 'ink')
    by_side: dict[str, list[tuple[str, str, str | None]]] = {'left': [], 'right': [], 'top': [], 'bottom': []}
    for side, pid_s, plab, pcol in norm:
        by_side[side].append((pid_s, plab, pcol))

    out: list[dict] = []
    seen_anc: set[str] = set()
    for side, plist in by_side.items():
        k = len(plist)
        if not k:
            continue
        for idx, (pid_s, plab, pcol) in enumerate(plist):
            frac = (idx + 1.0) / (k + 1.0)
            above_wire = (idx == 0) or (k == 1)
            if side == 'left':
                px, py = bx, by + bh * frac
                lx, ly, al = px - 9.0, (py - 18.0 if above_wire else py + 7.0), 'right'
            elif side == 'right':
                px, py = bx + bw, by + bh * frac
                lx, ly, al = px + 9.0, (py - 18.0 if above_wire else py + 7.0), 'left'
            elif side == 'top':
                px, py = bx + bw * frac, by
                lx, ly, al = px + 7.0, py - 18.0, 'left'
            else:
                px, py = bx + bw * frac, by + bh
                lx, ly, al = px + 7.0, py + 7.0, 'left'
            pc = str(pcol or base_col)
            ptok = resolve_color_token(pc)
            pfill = ptok if ptok in ACCENT else 'soft'
            out.append({
                't': 'ellipse', 'id': f'{eid}~gly~port~{side}_{idx}',
                'x': round(px - 4.0, 2), 'y': round(py - 4.0, 2), 'w': 8.0, 'h': 8.0,
                'color': pc, 'fill': pfill, 'weight': 1.6, 'rough': 0, '_no_accent': True,
            })
            if plab:
                out.append({
                    't': 'text', 'id': f'{eid}~gly~plab~{side}_{idx}',
                    'x': round(lx, 2), 'y': round(ly, 2), 'text': plab,
                    'size': 12, 'color': 'muted', 'align': al, 'mono': True, '_no_accent': True,
                })
            for alias_k in (pid_s, plab):
                aid = f'{eid}:{alias_k}'
                if alias_k and aid not in seen_anc:
                    seen_anc.add(aid)
                    out.append({
                        't': 'anchor', 'id': aid,
                        'x': round(px - 4.0, 2), 'y': round(py - 4.0, 2), 'w': 8.0, 'h': 8.0,
                        'portSide': side, 'under': True,
                    })
    return out


def _build_ribbon_el(e_work: dict, bbox: tuple[float, float, float, float]) -> list[dict]:
    """Build a crisp corner ribbon pill at top-right of `bbox` when `ribbon` is set."""
    raw_r = e_work.get('ribbon')
    if not raw_r:
        return []
    if isinstance(raw_r, dict):
        rtxt = str(raw_r.get('text') or raw_r.get('label') or '').strip()
        rcol = str(raw_r.get('color') or e_work.get('color') or 'orange')
    else:
        rtxt = str(raw_r).strip()
        rcol = str(e_work.get('color') or 'orange')
    if not rtxt:
        return []
    bx, by, bw, _bh = bbox
    if bw <= 4:
        return []
    eid = str(e_work.get('id') or f'rib@{bx:.0f},{by:.0f}')
    rtok = resolve_color_token(rcol)
    rfill = rtok if rtok in ACCENT else 'soft'
    rsz = 12
    rw = max(54.0, round(rong_chu(rtxt, rsz) * 1.32 + 28.0, 1))
    rh = 28.0
    rx = round(bx + bw - rw - 6.0, 1)
    ry = round(by - rh * 0.5, 1)
    tc = 'ink' if (rfill == 'soft' or rtok in ('warn', 'gold')) else rcol
    return [{
        't': 'box', 'id': f'{eid}~gly~rib', 'x': rx, 'y': ry, 'w': rw, 'h': rh,
        'color': rcol, 'fill': rfill, 'weight': 1.2, 'rough': 0, 'sharp': False,
        'text': rtxt, 'size': rsz, 'textColor': tc, '_ve_fw': '700', '_no_accent': True,
    }]


def _is_primary_fx_candidate(el: dict) -> bool:
    t = el.get('t')
    if t not in SHAPES and not (t == 'line' and el.get('closed')):
        return False
    if el.get('ghost') or el.get('under') or el.get('panel'):
        return False
    eid = str(el.get('id') or '')
    if any(frag in eid for frag in _NON_BODY_ID_FRAGMENTS):
        return False
    return True


def _short_side(e: dict) -> float:
    if 'points' in e:
        xs, ys = zip(*e['points'], strict=True)
        return min(max(xs) - min(xs), max(ys) - min(ys))
    return min(e.get('w') or 0, e.get('h') or 0)


def _hatch_parts(e: dict, kids: list[dict], body_idxs: list[int]) -> list[int]:
    """Which of the parts `kids` that shape `e` expanded to carry its hatching."""
    if '~gly~' in str(e.get('id')):                             # a detail inside a macro: only if it is drawn hatched anyway
        return [i for i, c in enumerate(kids) if c.get('fillStyle') == 'hachure']
    marked = [i for i, c in enumerate(kids) if c.get('_body')]
    return marked or body_idxs or ([0] if e.get('t') in _ZONE_TYPES else [])        # `contains` leaves a zone no body


def _hatched(c: dict, *, zone: bool) -> dict:
    """A filled shape of surface `hatch`: hachure unless the author chose a fill style, and paper under it (see `dung`)."""
    fill = resolve_color_token(c.get('fill')) if c.get('fill') else None
    if f'fill-{fill}' not in NEN or c.get('fillStyle') == 'solid':
        return c
    if 'fillStyle' not in c and not zone and (c.get('chart') or _short_side(c) < HACH_HEP and not c.get('_body')):
        return c
    look = {'sharp': True} if zone and c.get('t') == 'box' else {}
    return {**look, 'fillStyle': 'hachure', '_hatch': True, **c}


def _tag_v7_fx(kids: list[dict], e_work: dict, active: RenderContext) -> list[dict]:
    """Attach `_ve_elev`, `_ve_surf`, `_ve_glow`, `_ve_fw`, `_ve_tab` onto compiled children."""
    t = str(e_work.get('t') or '')
    is_container = t in ('frame', 'cloudzone', 'boundary', 'lanes', 'swimlane')
    explicit_elev = 'elevation' in e_work
    explicit_surf = 'surface' in e_work
    eff_elev = _normalize_elevation(e_work.get('elevation'), 0 if is_container else active.elevation)
    if not explicit_elev and (is_container or t not in _SHADOWABLE_TYPES):
        eff_elev = 0
    eff_surf = str(e_work.get('surface') if explicit_surf else active.surface).strip().lower()
    if eff_surf == 'gradient' and is_container and not explicit_surf:
        eff_surf = 'flat'
    raw_glow = e_work.get('glow')
    eff_glow = None
    if raw_glow is True:
        g_tok = resolve_color_token(e_work.get('color') or 'l4')
        eff_glow = g_tok if g_tok in ACCENT else 'l4'
    elif isinstance(raw_glow, str) and raw_glow.strip():
        eff_glow = resolve_color_token(raw_glow.strip())
    explicit_fw = _normalize_font_weight(e_work.get('fontWeight'))
    fp = active.font_preset

    needs_body_fx = bool(
        eff_elev or eff_surf != 'flat' or eff_glow or explicit_elev or explicit_surf or e_work.get('fillStyle')
    )
    needs_font_fx = bool(explicit_fw or fp in ('technical', 'editorial', 'mono-tech'))
    if not needs_body_fx and not needs_font_fx:
        return kids

    if needs_body_fx:
        # Identify primary body indices among kids
        body_idxs = [
            idx for idx, c in enumerate(kids)
            if isinstance(c, dict) and _is_primary_fx_candidate(c)
            and (str(c.get('id') or '').endswith('~body') or str(c.get('id') or '').endswith('~gly~body'))
        ]
        if not body_idxs:
            iso_idxs = [
                idx for idx, c in enumerate(kids)
                if isinstance(c, dict) and _is_primary_fx_candidate(c)
                and (str(c.get('id') or '').endswith('~gly~isol') or str(c.get('id') or '').endswith('~gly~isor'))
            ]
            if iso_idxs:
                body_idxs = iso_idxs
            else:
                body_idxs = [
                    idx for idx, c in enumerate(kids)
                    if isinstance(c, dict) and _is_primary_fx_candidate(c)
                ][:1]

        if eff_surf == 'glass' and is_container and not body_idxs:
            body_idxs = [
                idx for idx, c in enumerate(kids)
                if isinstance(c, dict) and c.get('t') == 'box' and not c.get('ghost')
                and str(c.get('id') or '').endswith('~body')
            ]

        if eff_elev or eff_surf != 'flat' or eff_glow or explicit_elev or explicit_surf:
            for idx in body_idxs:
                c = kids[idx]
                upd = {}
                if explicit_elev:
                    upd['_ve_elev'] = eff_elev
                elif eff_elev and not c.get('_ve_elev'):
                    upd['_ve_elev'] = eff_elev
                if eff_glow:
                    upd['_ve_glow'] = eff_glow
                if eff_surf == 'gradient' and (explicit_surf or not c.get('_ve_surf')):
                    ft = resolve_color_token(c.get('fill')) if c.get('fill') else None
                    if ft == 'soft' or (isinstance(ft, str) and ft in ACCENT):
                        upd['_ve_surf'] = f'gradient:{ft}'
                elif eff_surf == 'glass' and (explicit_surf or not c.get('_ve_surf')):
                    if c.get('fill'):
                        upd['_ve_surf'] = 'glass'
                elif explicit_surf and eff_surf == 'flat' and c.get('_ve_surf'):
                    upd['_ve_surf'] = None
                if upd:
                    kids[idx] = {**c, **upd}

        if eff_surf == 'hatch' and (t in _ZONE_TYPES or not is_container or explicit_surf):
            asked = {k: e_work[k] for k in ('fillStyle', 'weight') if e_work.get(k)}
            for idx in _hatch_parts(e_work, kids, body_idxs):       # leave out what a macro writes by default
                part = {k: v for k, v in kids[idx].items() if (k, v) not in (('fillStyle', 'solid'), ('weight', 1))}
                kids[idx] = _hatched({**part, **asked}, zone=is_container)
        elif e_work.get('fillStyle'):
            for idx in _hatch_parts(e_work, kids, body_idxs):
                if kids[idx].get('fill'):
                    kids[idx] = {**kids[idx], 'fillStyle': e_work['fillStyle']}

    if needs_font_fx:
        for idx, c in enumerate(kids):
            if not isinstance(c, dict):
                continue
            ct = c.get('t')
            cid = str(c.get('id') or '')
            if ct != 'text' and not (ct in SHAPES and c.get('text')):
                continue
            upd = {}
            if not c.get('_ve_fw'):
                if explicit_fw:
                    upd['_ve_fw'] = explicit_fw
                elif fp in ('technical', 'editorial', 'mono-tech'):
                    sz = float(c.get('size', 16) or 16)
                    if cid.endswith('~title') or cid == '_hdr~title' or sz >= 20:
                        upd['_ve_fw'] = '700'
                    elif (cid.endswith('~lab') or '~h' in cid
                          or (ct in SHAPES and sz >= 15 and not cid.endswith('~sub') and '~gly~' not in cid)):
                        upd['_ve_fw'] = '600'
            if c.get('mono') and not c.get('_ve_tab'):
                upd['_ve_tab'] = True
            if upd:
                kids[idx] = {**c, **upd}
    return kids


def _make_shadow_el(e_work: dict, bbox: tuple[float, float, float, float], active_style: str) -> dict | None:
    """Return a subtle `under: True` tokenized shadow element when `shadow` is enabled on `e_work` or style."""
    t = e_work.get('t')
    if t not in _SHADOWABLE_TYPES or e_work.get('ghost') or e_work.get('under') or e_work.get('panel'):
        return None
    eid = str(e_work.get('id') or '')
    if '~' in eid:
        return None
    active = get_active_ctx()
    eff_elev = _normalize_elevation(e_work.get('elevation'), 0 if t in ('frame', 'cloudzone') else active.elevation)
    if eff_elev >= 1 and str(e_work.get('shadow') or '').strip().lower() != 'hard':
        return None
    if 'shadow' in e_work:
        raw_sh = e_work.get('shadow')
    else:
        raw_sh = STYLE_PRESETS.get(active_style, {}).get('default_shadow', False)
        # Auto-shadow in modern-saas only applies to rectangular tiles/cards/boxes (never frames, iso cubes, or non-rectangular cloud silhouettes)
        if t in ('frame', 'cloudzone', 'hexagon', 'octagon', 'parallelogram', 'trapezoid', 'chevron', 'diamond', 'cylinder', 'banner'):
            raw_sh = False
        elif str(e_work.get('variant') or '').strip().lower() == 'iso':
            raw_sh = False
        elif t in ('node', 'cloudsvc'):
            eff_v = str(e_work.get('variant') or get_active_ctx().variant or 'silhouette').strip().lower()
            if eff_v in ('silhouette', 'iso', 'badge'):
                raw_sh = False
            elif eff_v == 'tile':
                # Only rectangular AWS tiles get box shadow; GCP hexagon & Azure chamfer tiles stay clean
                prov_m, _cat_m = _infer_element_cloud_meta(e_work)
                if prov_m in ('gcp', 'azure'):
                    raw_sh = False
    if not raw_sh:
        return None
    mode = 'hard' if str(raw_sh).strip().lower() == 'hard' else 'soft'
    bx, by, bw, bh = bbox
    if bw <= 4 or bh <= 4:
        return None
    dx, dy = (6.0, 6.0) if mode == 'hard' else (4.0, 5.0)
    op = 44 if mode == 'hard' else 28
    sh_t = 'ellipse' if t == 'ellipse' else ('diamond' if t == 'diamond' else 'box')
    sh_id = f"{eid or f's@{bx:.0f},{by:.0f}'}~shd~0"
    return {
        't': sh_t, 'id': sh_id,
        'x': round(bx + dx, 2), 'y': round(by + dy, 2),
        'w': round(bw, 2), 'h': round(bh, 2),
        'ghost': True, 'under': True, 'fill': 'l2', 'rough': 0,
        'opacity': op, '_no_accent': True,
    }

_CLOUD_CATEGORY_COLORS: dict[str, str] = {
    'compute': 'orange',
    'networking': 'l6',
    'network': 'l6',
    'edge': 'l6',
    'gateway': 'l6',
    'database': 'indigo',
    'data': 'indigo',
    'analytics': 'indigo',
    'storage': 'emerald',
    'cache': 'err',
    'messaging': 'magenta',
    'integration': 'magenta',
    'stream': 'magenta',
    'security': 'err',
    'auth': 'err',
    'ai': 'cyan',
    'ml': 'cyan',
    'observability': 'l3',
    'monitor': 'l3',
    'devops': 'gold',
    'cicd': 'gold',
    'client': 'l4',
    'container': 'orange',
}

_PROVIDER_MODE_COLORS: dict[str, str] = {
    'aws': 'orange',
    'gcp': 'l4',
    'azure': 'cyan',
    'k8s': 'indigo',
    'client': 'l4',
    'oss': 'emerald',
    'generic': 'l3',
}

_TIER_CATEGORY_COLORS: dict[str, str] = {
    'client': 'l4',
    'edge': 'l6',
    'networking': 'l6',
    'network': 'l6',
    'gateway': 'l6',
    'compute': 'orange',
    'container': 'orange',
    'messaging': 'magenta',
    'integration': 'magenta',
    'stream': 'magenta',
    'database': 'emerald',
    'data': 'emerald',
    'analytics': 'emerald',
    'storage': 'emerald',
    'cache': 'err',
    'security': 'err',
    'auth': 'err',
    'ai': 'cyan',
    'ml': 'cyan',
    'observability': 'l3',
    'monitor': 'l3',
    'devops': 'gold',
    'cicd': 'gold',
}


def _infer_element_cloud_meta(e: dict) -> tuple[str, str]:
    """Infer `(provider, category)` for semantic auto-coloring (`colorMode`: cloud/provider/tier)."""
    t = str(e.get('t') or '')
    prov = str(e.get('provider') or '').strip().lower()
    cat = str(e.get('category') or '').strip().lower()

    if t == 'node' and e.get('preset'):
        pre_meta = getattr(VC, 'preset_meta', None)
        if callable(pre_meta):
            pm = pre_meta(e['preset'])
            if pm:
                prov = prov or pm[0]
                cat = cat or pm[1]
        if not prov or not cat:
            pk = str(e['preset']).strip().lower()
            if not prov:
                if pk.startswith('aws-') or pk in ('ec2', 'lambda', 's3', 'rds', 'aurora', 'dynamodb', 'sqs', 'sns',
                                                   'kinesis', 'ecs', 'eks', 'fargate', 'cloudfront', 'route53',
                                                   'apigateway', 'eventbridge', 'cloudwatch', 'cognito', 'kms', 'waf',
                                                   'redshift', 'elasticache', 'secretsmanager', 'alb', 'nlb'):
                    prov = 'aws'
                elif pk.startswith('gcp-') or pk in ('gce', 'gke', 'gcs', 'bigquery', 'pubsub', 'cloudrun',
                                                     'cloudfunctions', 'spanner', 'firestore', 'dataflow', 'vertexai',
                                                     'cloudsql', 'bigtable', 'memorystore', 'apigee'):
                    prov = 'gcp'
                elif pk.startswith('azure-') or pk in ('aks', 'cosmosdb', 'servicebus', 'eventhubs', 'frontdoor',
                                                       'keyvault', 'entraid', 'appservice', 'synapse'):
                    prov = 'azure'
                elif pk in ('k8s', 'kubernetes', 'helm', 'istio', 'envoy', 'ingress', 'pod', 'deployment'):
                    prov = 'k8s'
            if not cat:
                key, entry = VC.resolve_preset(e['preset'])
                if entry is not None:
                    t = entry[0]
                    defaults = entry[4] if len(entry) > 4 and isinstance(entry[4], dict) else {}
                    e_kind = str(e.get('kind') or defaults.get('kind') or '').lower()
                else:
                    e_kind = str(e.get('kind') or '').lower()
            else:
                e_kind = str(e.get('kind') or '').lower()
    else:
        e_kind = str(e.get('kind') or '').lower()

    if not prov:
        if t == 'k8s':
            prov = 'k8s'
        elif t in ('window', 'person', 'actor'):
            prov = 'client'
        else:
            prov = 'oss'

    if not cat:
        if t in ('db', 'lake', 'ledger'):
            cat = 'database'
        elif t == 'cache':
            cat = 'cache'
        elif t in ('bucket', 'doc'):
            cat = 'storage'
        elif t in ('queue', 'pipe', 'bus', 'eip'):
            cat = 'messaging'
        elif t in ('gateway', 'lb', 'net', 'cloud'):
            cat = 'security' if e_kind in ('waf', 'auth', 'firewall', 'iam', 'kms', 'vault') else 'networking'
        elif t == 'ai':
            cat = 'ai'
        elif t == 'monitor':
            cat = 'observability'
        elif t == 'repo':
            cat = 'devops'
        elif t in ('window', 'person', 'actor'):
            cat = 'client'
        elif t == 'k8s':
            cat = 'security' if e_kind in ('secret',) else ('storage' if e_kind in ('pvc', 'configmap') else 'compute')
        elif t == 'service':
            if e_kind in ('lock', 'vault', 'auth', 'waf'):
                cat = 'security'
            elif e_kind in ('etl', 'cdc'):
                cat = 'analytics'
            else:
                cat = 'compute'
        elif t in ('stack', 'cluster', 'rack', 'c4'):
            cat = 'compute'
        else:
            cat = 'compute'

    return prov, cat


def _apply_color_mode_defaults(e: dict, mode: str) -> dict:
    """Apply automatic semantic `color` + `fill` when `colorMode` != 'minimal' and element has no explicit color/fill."""
    if mode in ('minimal', 'role') or not isinstance(e, dict):
        return e
    t = e.get('t')
    if t not in _COLOR_MODE_TYPES:
        return e
    if e.get('color') is not None or e.get('fill') is not None:
        return e
    eid = str(e.get('id', ''))
    if '~' in eid or e.get('_no_accent'):
        return e
    prov, cat = _infer_element_cloud_meta(e)
    if mode == 'provider':
        tok = _PROVIDER_MODE_COLORS.get(prov, _CLOUD_CATEGORY_COLORS.get(cat, 'l4'))
    elif mode == 'tier':
        tok = _TIER_CATEGORY_COLORS.get(cat, 'l4')
    else:  # 'cloud'
        tok = _CLOUD_CATEGORY_COLORS.get(cat, 'l4')
    out = dict(e)
    out['color'] = tok
    if t not in ('person',):
        out['fill'] = tok
    return out


_CAT_LEGEND_LABELS: dict[str, str] = {
    'compute': 'Compute',
    'container': 'Containers',
    'networking': 'Networking / Edge',
    'network': 'Networking',
    'edge': 'Edge / CDN',
    'gateway': 'Gateway',
    'database': 'Database',
    'data': 'Data / Analytics',
    'analytics': 'Analytics',
    'storage': 'Storage',
    'cache': 'Cache',
    'messaging': 'Messaging / Events',
    'integration': 'Integration',
    'stream': 'Streaming',
    'security': 'Security / Auth',
    'auth': 'Auth / IAM',
    'ai': 'AI / ML',
    'ml': 'AI / ML',
    'observability': 'Observability',
    'monitor': 'Observability',
    'devops': 'DevOps / CI-CD',
    'cicd': 'CI / CD',
    'client': 'Client / User',
}

_PROV_LEGEND_LABELS: dict[str, str] = {
    'aws': 'AWS',
    'gcp': 'Google Cloud',
    'azure': 'Microsoft Azure',
    'k8s': 'Kubernetes',
    'client': 'Users / Client',
    'oss': 'Open Source',
    'generic': 'Platform',
}

_EDGE_LEGEND_META: dict[str, tuple[str, str, str, dict]] = {
    'sync':        ('line',   'ink',     'Sync RPC',      {}),
    'async':       ('dashed', 'magenta', 'Async Event',   {}),
    'stream':      ('double', 'cyan',    'Data Stream',   {}),
    'mtls':        ('line',   'emerald', 'mTLS Secured',  {}),
    'encrypted':   ('line',   'emerald', 'Encrypted',     {}),
    'realtime':    ('line',   'l6',      'Real-time',     {}),
    'replication': ('double', 'indigo',  'Replication',   {}),
    'fallback':    ('dashed', 'warn',    'Fallback',      {'dotted': True}),
    'error':       ('dashed', 'err',     'Error Path',    {}),
}

_TOKEN_LEGEND_NAMES: dict[str, str] = {
    'orange': 'Compute / AWS',
    'l4': 'Primary / App',
    'indigo': 'Database',
    'emerald': 'Storage / OK',
    'l6': 'Edge / Gateway',
    'magenta': 'Async / Events',
    'cyan': 'AI / Stream',
    'err': 'Security / Error',
    'warn': 'Warning / Fallback',
    'l3': 'Observability',
    'gold': 'DevOps / Highlight',
    'node': 'Service / Node',
    'heap': 'Memory / Queue',
    'hot': 'Hot Path',
    'l7': 'Auxiliary',
}


def _iter_spec_dicts(items):
    """Yield every element dict recursively inside `group`/`row`/`col` wrappers."""
    for item in items or []:
        if not isinstance(item, dict):
            continue
        yield item
        if item.get('t') in ('group', 'row', 'col') and isinstance(item.get('elements'), list):
            yield from _iter_spec_dicts(item['elements'])


# ── colorMode `role`: one hue per category, one hue per zone ──
# Hues for categories and zones the tables above do not name, most distinct first.
ROLE_HUES = ('l4', 'orange', 'node', 'l6', 'hot', 'cyan', 'gold', 'magenta', 'l3', 'err', 'indigo', 'emerald')
# The cloud table gives cache and security one red, database and analytics one indigo; here every category reads apart.
_ROLE_CATEGORY_COLORS = {**_CLOUD_CATEGORY_COLORS, 'cache': 'hot', 'analytics': 'node'}
_ROLE_SHAPES = _COLOR_MODE_TYPES | {
    'box', 'ellipse', 'diamond', 'card', 'hexagon', 'octagon', 'parallelogram', 'trapezoid', 'chevron',
    'stadium', 'pill', 'cylinder',
}
_ZONE_TYPES = ('frame', 'cloudzone', 'boundary')


def role_category(e: dict) -> tuple[str, str | None] | None:
    """What an element's hue stands for: `(label, usual hue of that category or None)`; None without a category."""
    raw = str(e.get('category') or '').strip()
    if not raw:
        if e.get('t') not in _COLOR_MODE_TYPES:
            return None
        raw = _infer_element_cloud_meta(e)[1]
    key = raw.lower()
    return _CAT_LEGEND_LABELS.get(key, raw), _ROLE_CATEGORY_COLORS.get(key)


def role_hues(els: list[dict]) -> dict[str, tuple[str, str]]:
    """`{category: (label, hue)}` in order of appearance: the author's hue, else the usual one, else the next unused one.

    A red, amber or grey set by hand on one member marks that member, not its whole category.
    """
    label: dict[str, str] = {}
    usual: dict[str, str | None] = {}
    members: dict[str, list[str | None]] = {}
    for e in els:
        cat = role_category(e) if e.get('t') in _ROLE_SHAPES else None
        if cat:
            key = cat[0].casefold()
            label.setdefault(key, cat[0])
            usual.setdefault(key, cat[1])
            members.setdefault(key, []).append(resolve_color_token(e['color']) if e.get('color') else None)
    hues: dict[str, str] = {}
    for key, own in members.items():
        unmarked = [c for c in own if c not in ('err', 'warn', 'muted')]
        hue = next(filter(None, unmarked), None) if unmarked else own[0]
        if hue:
            hues[key] = hue
    for key, hue in usual.items():
        if hue and key not in hues and hue not in hues.values():
            hues[key] = hue
    unused = [h for h in ROLE_HUES if h not in hues.values()]
    for key in label:
        if key not in hues:
            hues[key] = unused.pop(0) if unused else ROLE_HUES[len(hues) % len(ROLE_HUES)]
    return {key: (label[key], hues[key]) for key in label}


def _own_elements(els: list) -> list[dict]:
    """The elements of the figure itself: what `extends` brought in dimmed is grey here, so it has no hue."""
    return list(_iter_spec_dicts([e for e in els if not (isinstance(e, dict) and e.get('_dim_base'))]))


def _apply_role_colors(els: list, *, hatch: bool) -> list:
    """Give shapes, zones and arrows the colours of colorMode `role`. Every key the author wrote wins."""
    flat = _own_elements(els)
    hues = role_hues(flat)
    taken = {hue for _, hue in hues.values()}
    pool = sorted(ROLE_HUES, key=lambda h: h in taken)
    zones = [e for e in flat if e.get('t') in _ZONE_TYPES and all(isinstance(e.get(k), (int, float)) for k in 'xywh')]
    preset = {id(z): VLAY.ZONE_STYLES.get(VLAY.resolve_cloud_zone(z) or '', {}) for z in zones}
    zone_hue: dict[int, str] = {}
    fresh = 0
    for z in zones:
        own = z.get('color') or preset[id(z)].get('color')
        if not own:
            own = pool[fresh % len(pool)]
            fresh += 1
        zone_hue[id(z)] = own

    def holds(z: dict, px: float, py: float) -> bool:
        return z['x'] <= px <= z['x'] + z['w'] and z['y'] <= py <= z['y'] + z['h']

    def around(px: float, py: float) -> str | None:
        inside = [z for z in zones if holds(z, px, py)]
        return zone_hue[id(min(inside, key=lambda z: z['w'] * z['h']))] if inside else None

    def is_leaf(z: dict) -> bool:
        return not any(o is not z and o['w'] * o['h'] < z['w'] * z['h']
                       and holds(z, o['x'] + o['w'] / 2, o['y'] + o['h'] / 2) for o in zones)

    def paint(e, spot=None):
        if not isinstance(e, dict) or e.get('_dim_base'):
            return e
        t = e.get('t')
        x, y = e.get('x'), e.get('y')
        if spot is None and isinstance(x, (int, float)) and isinstance(y, (int, float)):
            spot = (x + (e.get('w') or 2) / 2, y + (e.get('h') or 2) / 2)
        if t in ('group', 'row', 'col') and isinstance(e.get('elements'), list):
            return {**e, 'elements': [paint(c, spot) for c in e['elements']]}
        if id(e) in zone_hue:
            look = {}
            if not preset[id(e)].get('color'):
                look['color'] = zone_hue[id(e)]
                if e.get('fill') and not hatch:             # a filled zone is a pale panel, an empty one a dashed outline
                    look['opacity'] = 35
                elif not hatch:
                    look.update(dashed=True, sharp=e.get('dashed', True))
            if hatch:
                look['fill'] = VC._safe_fill(zone_hue[id(e)], 'soft') if is_leaf(e) else None
            return {**look, **e}
        if t in ('arrow', 'fanout', 'fanin', 'trunk'):
            return e if any(k in e for k in ('color', 'edgeKind', 'traffic')) else {'color': 'l2', **e}
        if t not in _ROLE_SHAPES or '~' in str(e.get('id', '')) or any(
                e.get(k) for k in ('ghost', 'panel', 'chart', 'under', '_no_accent')):
            return e
        cat = role_category(e)
        own = e.get('color') or (e.get('fill') if resolve_color_token(e.get('fill')) in ACCENT else None)
        hue = own or (hues[cat[0].casefold()][1] if cat else (spot and around(*spot)) or 'l4')
        look = {'color': hue, 'textColor': 'ink'}
        if t != 'person' and (resolve_color_token(hue) in ACCENT or resolve_color_token(hue) == 'l2'):
            look['fill'] = hue
        return {**look, **e}

    return [paint(e) for e in els]


def _role_legend_items(els: list) -> list[tuple[dict, tuple]]:
    """`(legend item, dedupe key)` per hue that stands for a category; empty when a legend would explain nothing."""
    labels: dict[str, list[str]] = {}
    for label, hue in role_hues(_own_elements(els)).values():
        labels.setdefault(hue, []).append(label)
    if len(labels) < 2 or any(e.get('t') == 'legend' for e in _iter_spec_dicts(els)):
        return []
    return [({'kind': 'box', 'color': hue, 'fill': hue if hue in ACCENT else 'soft', 'text': ', '.join(names)}, ('c', hue))
            for hue, names in labels.items()]


def _build_header_els(header_cfg, bbox: tuple[float, float, float, float]) -> list[dict]:
    """Build a publication-grade title banner cleanly above `bbox`."""
    cfg = {'title': header_cfg} if isinstance(header_cfg, str) else (dict(header_cfg) if isinstance(header_cfg, dict) else {})
    title = str(cfg.get('title') or '').strip()
    subtitle = str(cfg.get('subtitle') or '').strip()
    badge = str(cfg.get('badge') or '').strip()
    if not (title or subtitle or badge):
        return []
    min_x, min_y, max_x, _max_y = bbox
    span_w = max(max_x - min_x, 380.0)
    right_x = min_x + span_w
    t_sz = 24
    s_sz = 15
    t_lines = title.count('\n') + 1 if title else 0
    s_lines = subtitle.count('\n') + 1 if subtitle else 0
    t_h = round(t_lines * t_sz * 1.32) if title else 0
    s_h = round(s_lines * s_sz * 1.35) if subtitle else 0
    div_y = round(min_y - 20.0, 1)
    top_pad = 12.0
    total_h = (t_h if t_h else (28 if badge else 0)) + (s_h + 6 if s_h else 0) + top_pad
    hy = round(div_y - total_h, 1)

    res: list[dict] = []
    cur_y = hy
    title_w = rong_chu(title, t_sz) if title else 0.0
    if title:
        res.append({
            't': 'text', 'id': '_hdr~title', 'x': round(min_x, 1), 'y': round(cur_y, 1),
            'text': title, 'size': t_sz, 'color': 'ink', 'align': 'left', '_ve_fw': '700', '_no_accent': True,
        })
        cur_y += t_h + 4
    if subtitle:
        res.append({
            't': 'text', 'id': '_hdr~sub', 'x': round(min_x, 1), 'y': round(cur_y, 1),
            'text': subtitle, 'size': s_sz, 'color': 'muted', 'align': 'left', '_no_accent': True,
        })
    if badge:
        b_col = str(cfg.get('color') or 'l4')
        b_tok = resolve_color_token(b_col)
        b_fill = b_tok if b_tok in ACCENT else 'soft'
        b_sz = 13
        bw = max(72.0, round(rong_chu(badge, b_sz) + 26.0, 1))
        bh = 26.0
        bx = round(max(min_x + title_w + 24.0, right_x - bw), 1)
        by = round(hy + max(0.0, (t_h - bh) / 2.0), 1)
        right_x = max(right_x, bx + bw)
        res.append({
            't': 'box', 'id': '_hdr~gly~badge', 'x': bx, 'y': by, 'w': bw, 'h': bh,
            'text': badge, 'size': b_sz, 'color': b_col, 'fill': b_fill,
            'weight': 1.4, 'rough': 0, '_no_accent': True,
        })
    res.append({
        't': 'line', 'id': '_hdr~gly~div',
        'points': [[round(min_x, 1), div_y], [round(right_x, 1), div_y]],
        'color': 'line', 'weight': 1.2, 'rough': 0, '_no_accent': True,
    })
    return res


def _build_auto_legend_els(raw_els: list, expanded_els: list, pos, color_mode: str,
                           bbox: tuple[float, float, float, float]) -> list[dict]:
    """Auto-generate a deduplicated, collision-free legend from active colors, cloud roles, and `edgeKind`s."""
    items: list[dict] = []
    seen_keys: set[tuple] = set()
    found: list[tuple[str, str]] = []           # (category, color) of each shape

    max_items = len(ROLE_HUES) if color_mode == 'role' else 8

    def _add(item: dict, key: tuple):
        if key not in seen_keys and len(items) < max_items:
            seen_keys.add(key)
            items.append(item)

    # 1. Semantic categories / providers from spec elements when colorMode != 'minimal'
    if color_mode == 'role':
        roles = _role_legend_items(raw_els)
        if not roles:
            return []
        for item, key in roles:
            _add(item, key)
    elif color_mode != 'minimal':
        for e in _iter_spec_dicts(raw_els):
            t = e.get('t')
            if t not in _COLOR_MODE_TYPES:
                continue
            prov, cat = _infer_element_cloud_meta(e)
            if color_mode == 'provider':
                tok = _PROVIDER_MODE_COLORS.get(prov, 'l4')
                label = _PROV_LEGEND_LABELS.get(prov, prov.title())
                _add({'kind': 'box', 'color': tok, 'fill': tok if tok in ACCENT else 'soft', 'text': label}, ('p', prov))
            else:
                cmap = _TIER_CATEGORY_COLORS if color_mode == 'tier' else _CLOUD_CATEGORY_COLORS
                tok = resolve_color_token(e.get('color')) if e.get('color') else cmap.get(cat, 'l4')
                found.append((_CAT_LEGEND_LABELS.get(cat, cat.title()), tok))
        for label, tok in found:
            if len({c for name, c in found if name == label}) == 1:         # a name for several colors explains none
                _add({'kind': 'box', 'color': tok, 'fill': tok if tok in ACCENT else 'soft', 'text': label}, ('c', tok))

    # 2. Active edgeKind connectors
    for e in _iter_spec_dicts(raw_els):
        ek = e.get('edgeKind')
        if isinstance(ek, str):
            ek_k = ek.strip().lower()
            meta = _EDGE_LEGEND_META.get(ek_k)
            if meta:
                kind_s, col_s, lbl_s, extra = meta
                eff_c = resolve_color_token(e['color']) if e.get('color') else col_s
                it = {'kind': kind_s, 'color': eff_c, 'text': lbl_s, **extra}
                _add(it, ('e', ek_k))

    # 3. Fallback: distinct accent tokens on shapes if neither categories nor edgeKinds populated
    if not items and not found:
        for e in expanded_els:
            if not isinstance(e, dict) or e.get('_no_accent'):
                continue
            eid = str(e.get('id') or '')
            if '~gly~' in eid or '~shd~' in eid or '~ico~' in eid:
                continue
            for ck in ('color', 'fill'):
                cv = e.get(ck)
                if cv is not None:
                    tok = resolve_color_token(cv)
                    if tok in ACCENT:
                        lbl = _TOKEN_LEGEND_NAMES.get(tok, tok.upper())
                        _add({'kind': 'box', 'color': tok, 'fill': tok, 'text': lbl}, ('t', tok))

    if not items:
        return []

    min_x, min_y, max_x, max_y = bbox
    is_right = str(pos).strip().lower() == 'right'
    if is_right:
        leg_spec = {
            't': 'legend', 'id': '_auto_legend',
            'x': round(max_x + 36.0, 1), 'y': round(min_y, 1),
            'title': 'Legend', 'dir': 'y', 'frame': True, 'size': 14,
            'color': 'line', 'fill': 'soft', 'items': items,
        }
    else:
        span_w = max(max_x - min_x, 420.0)
        est_row_w = sum(44 + rong_chu(it['text'], 14) + 26 for it in items) + 28
        leg_spec = {
            't': 'legend', 'id': '_auto_legend',
            'x': round(min_x, 1), 'y': round(max_y + 28.0, 1),
            'frame': True, 'size': 14, 'gap': 22,
            'color': 'line', 'fill': 'soft', 'items': items,
        }
        if color_mode == 'role':      # as few lines as fit under the figure: a wider legend would shrink all its text
            ways = [{'dir': 'x'}] * (len(items) <= 5) + [{'cols': n} for n in range(min(4, len(items)), 1, -1)] + [{'dir': 'y'}]
            leg_spec.update(next((way for way in ways if m_legend({**leg_spec, **way})[0]['w'] <= span_w), ways[-1]))
        elif est_row_w <= span_w + 80 and len(items) <= 5:
            leg_spec['dir'] = 'x'
        else:
            leg_spec['cols'] = min(4, max(2, len(items)))
    kids = m_legend(leg_spec)
    return [dict(c, _no_accent=True) if isinstance(c, dict) else c for c in kids]


def _build_footer_els(footer_cfg, bbox: tuple[float, float, float, float]) -> list[dict]:
    """Build a subtle publication caption/source footer cleanly below `bbox`."""
    cfg = {'text': footer_cfg} if isinstance(footer_cfg, str) else (dict(footer_cfg) if isinstance(footer_cfg, dict) else {})
    left_txt = str(cfg.get('text') or '').strip()
    src_txt = str(cfg.get('source') or '').strip()
    right_txt = str(cfg.get('right') or '').strip()
    if not left_txt and src_txt:
        left_txt, src_txt = src_txt, ''
    if src_txt and not right_txt:
        right_txt = src_txt
    if not (left_txt or right_txt):
        return []
    min_x, _min_y, max_x, max_y = bbox
    span_w = max(max_x - min_x, 380.0)
    right_x = min_x + span_w
    div_y = round(max_y + 20.0, 1)
    f_col = str(cfg.get('color') or 'muted')
    sz = 13
    res: list[dict] = [{
        't': 'line', 'id': '_ftr~gly~div',
        'points': [[round(min_x, 1), div_y], [round(right_x, 1), div_y]],
        'color': 'line', 'weight': 1.0, 'rough': 0, '_no_accent': True,
    }]
    ty = round(div_y + 8.0, 1)
    lw = rong_chu(left_txt, sz) if left_txt else 0.0
    rw = rong_chu(right_txt, sz) if right_txt else 0.0
    if left_txt:
        res.append({
            't': 'text', 'id': '_ftr~left', 'x': round(min_x, 1), 'y': ty,
            'text': left_txt, 'size': sz, 'color': f_col, 'align': 'left', '_no_accent': True,
        })
    if right_txt:
        if left_txt and (lw + rw + 28.0 > span_w):
            l_lines = left_txt.count('\n') + 1
            res.append({
                't': 'text', 'id': '_ftr~right', 'x': round(min_x, 1),
                'y': round(ty + l_lines * sz * 1.35 + 4.0, 1),
                'text': right_txt, 'size': sz, 'color': f_col, 'align': 'left', '_no_accent': True,
            })
        else:
            res.append({
                't': 'text', 'id': '_ftr~right', 'x': round(right_x, 1), 'y': ty,
                'text': right_txt, 'size': sz, 'color': f_col, 'align': 'right', '_no_accent': True,
            })
    return res


def bung(els, *, ctx: RenderContext | None = None):
    tok = _ACTIVE_CTX.set(ctx) if ctx is not None else None
    is_top = not _IN_BUNG.get()
    bung_tok = _IN_BUNG.set(True) if is_top else None
    try:
        active = get_active_ctx(ctx)
        if is_top:
            lcfg = VAUTO.parse_layout_config(
                active.layout,
                layout_gap=active.layout_gap,
                layout_rank_gap=active.layout_rank_gap,
                layout_align=active.layout_align,
                chet=chet,
            )
            if lcfg is not None:
                els = VAUTO.apply_dag_layout(els, lcfg, bung, SHAPES, chet)
        els = VLAY.resolve_layout(els, bung, SHAPES, chet)
        authored = els
        if is_top and active.color_mode == 'role':
            els = _apply_role_colors(els, hatch=active.surface == 'hatch')
        out = []
        for i, e in enumerate(els):
            is_dim_base = isinstance(e, dict) and bool(e.get('_dim_base'))
            e_work = {k: v for k, v in e.items() if k != '_dim_base'} if is_dim_base else e
            if isinstance(e_work, dict) and not is_dim_base and active.color_mode != 'minimal':
                e_work = _apply_color_mode_defaults(e_work, active.color_mode)
            t = e_work.get('t') if isinstance(e_work, dict) else None
            el_link = None
            el_tooltip = None
            if isinstance(e_work, dict):
                if 'link' in e_work:
                    el_link = validate_link(e_work.get('link'), _ten(e_work, i))
                elif e_work.get('_ve_link'):
                    el_link = e_work.get('_ve_link')
                if 'tooltip' in e_work:
                    el_tooltip = validate_tooltip(e_work.get('tooltip'), _ten(e_work, i))
                elif e_work.get('_ve_tooltip'):
                    el_tooltip = e_work.get('_ve_tooltip')
            has_tags = isinstance(e_work, dict) and t not in ('frame', 'cloudzone') and (e_work.get('tag') is not None or bool(e_work.get('tags')))
            if t == 'box' and (e_work.get('icon') or e_work.get('logo')):
                _kiem_goc(e_work, i)
                drop_k = {'link', 'tooltip', '_ve_link', '_ve_tooltip', 'ribbon', 'statusDot', 'ports', 'replicas'}
                if has_tags:
                    drop_k |= {'tag', 'tags'}
                e_clean = {k: v for k, v in e_work.items() if k not in drop_k}
                kids = bung(_box_co_icon(e_clean))
                bb = _body_box_of(kids, e_work)
                if has_tags:
                    kids.extend(VLAY.build_component_tags(e_work, bb, ACCENT))
                rep_u, rep_o = _build_replicas_els(e_work, bb, kids)
                if rep_u:
                    kids = rep_u + kids + rep_o
                if e_work.get('statusDot'):
                    kids.extend(_build_status_dot_el(e_work, bb))
                if e_work.get('ribbon'):
                    kids.extend(_build_ribbon_el(e_work, bb))
                if e_work.get('ports'):
                    kids.extend(_build_ports_els(e_work, bb))
                kids = _tag_v7_fx(kids, e_work, active)
                sh_el = _make_shadow_el(e_work, bb, active.style)
                if sh_el is not None:
                    kids.insert(0, sh_el)
                if e_work.get('id'):
                    _tag_group(kids, f"grp_{e_work['id']}")
                    _tag_ve_id(kids, str(e_work['id']))
                _tag_ve_interaction(kids, el_link, el_tooltip)
                if is_dim_base:
                    kids = [_dim_expanded_elem(c) for c in kids]
                out.extend(kids)
            elif t in MACRO:
                try:
                    drop_k = {'link', 'tooltip', '_ve_link', '_ve_tooltip', 'ribbon', 'statusDot'}
                    if t != 'uml':
                        drop_k.add('ports')
                    if has_tags:
                        drop_k |= {'tag', 'tags'}
                    e_clean = {k: v for k, v in e_work.items() if k not in drop_k}
                    kids = bung(MACRO[t](e_clean))
                    if (t in _COMPOSITE_OUTER_ANCHOR_MACROS and e_work.get('id')
                            and not any(isinstance(c, dict) and c.get('id') == e_work['id']
                                        and c.get('t') in SHAPES + ('anchor',) for c in kids)):
                        bbox = _kids_outer_bbox(kids)
                        if bbox is not None:
                            bx0, by0, bx1, by1 = bbox
                            kids.append({'t': 'anchor', 'id': e_work['id'], 'x': bx0, 'y': by0,
                                         'w': max(1.0, bx1 - bx0), 'h': max(1.0, by1 - by0), 'under': True})
                    bb = _body_box_of(kids, e_work)
                    if has_tags:
                        tags = VLAY.build_component_tags(e_work, bb, ACCENT)
                        VCLD.clear_tile_tags(kids, tags)
                        kids.extend(tags)
                    if t not in ('service', 'k8s'):
                        rep_u, rep_o = _build_replicas_els(e_work, bb, kids)
                        if rep_u:
                            kids = rep_u + kids + rep_o
                    if e_work.get('statusDot'):
                        kids.extend(_build_status_dot_el(e_work, bb))
                    if e_work.get('ribbon'):
                        kids.extend(_build_ribbon_el(e_work, bb))
                    if e_work.get('ports') and t != 'uml':
                        kids.extend(_build_ports_els(e_work, bb))
                    kids = _tag_v7_fx(kids, e_work, active)
                    sh_el = _make_shadow_el(e_work, bb, active.style)
                    if sh_el is not None:
                        kids.insert(0, sh_el)
                    if t in GROUPED_MACROS and e_work.get('id'):
                        _tag_group(kids, f"grp_{e_work['id']}")
                    if t not in ('group', 'row', 'col') and e_work.get('id'):
                        _tag_ve_id(kids, str(e_work['id']), preserve_distinct_ids=(t in MULTI_ID_MACROS))
                    _tag_ve_interaction(
                        kids,
                        el_link,
                        el_tooltip,
                        preserve_distinct=(t in MULTI_ID_MACROS or t in ('group', 'row', 'col')),
                    )
                    if is_dim_base:
                        kids = [_dim_expanded_elem(c) for c in kids]
                    out.extend(kids)
                except KeyError as k:
                    chet(f"{_ten(e_work, i)}: missing property {k}. See references/spec.md")
                except (TypeError, ValueError, AttributeError, IndexError, ZeroDivisionError) as x:
                    chet(f"{_ten(e_work, i)}: a property has the wrong type or value ({type(x).__name__}: {x}). "
                         f"Compare it with references/spec.md")
            elif t in GOC:
                _kiem_goc(e_work, i)
                sh_el = (
                    _make_shadow_el(e_work, (float(e_work['x']), float(e_work['y']), float(e_work['w']), float(e_work['h'])), active.style)
                    if t in SHAPES else None
                )
                has_decor = any(e_work.get(k) for k in ('ribbon', 'statusDot', 'ports')) or (e_work.get('replicas') not in (None, False, 1, '1'))
                has_sub = t in SHAPES and bool(e_work.get('text') and e_work.get('sub'))
                if (has_tags or has_decor or has_sub or sh_el is not None) and t in SHAPES:
                    bb_s = (float(e_work['x']), float(e_work['y']), float(e_work['w']), float(e_work['h']))
                    e_clean = {k: v for k, v in e_work.items() if k not in ('tag', 'tags', 'ribbon', 'statusDot', 'ports', 'replicas', 'shadow', 'link', 'tooltip', '_ve_link', '_ve_tooltip')}
                    kids = ([sh_el] if sh_el is not None else []) + (_with_sub_line(e_clean) if has_sub else [e_clean])
                    rep_u, rep_o = _build_replicas_els(e_work, bb_s, kids)
                    if rep_u:
                        kids = rep_u + kids + rep_o
                    if has_tags:
                        kids.extend(VLAY.build_component_tags(e_work, bb_s, ACCENT))
                    if e_work.get('statusDot'):
                        kids.extend(_build_status_dot_el(e_work, bb_s))
                    if e_work.get('ribbon'):
                        kids.extend(_build_ribbon_el(e_work, bb_s))
                    if e_work.get('ports'):
                        kids.extend(_build_ports_els(e_work, bb_s))
                    kids = _tag_v7_fx(kids, e_work, active)
                    if e_work.get('id'):
                        _tag_group(kids, f"grp_{e_work['id']}")
                        _tag_ve_id(kids, str(e_work['id']))
                    _tag_ve_interaction(kids, el_link, el_tooltip)
                    if is_dim_base:
                        kids = [_dim_expanded_elem(c) for c in kids]
                    out.extend(kids)
                else:
                    eid = e_work.get('id')
                    extra_meta = {}
                    if (isinstance(eid, str) and eid and '_ve_id' not in e_work
                            and '~' not in eid and not eid.startswith(_AUTO_ID_PREFIXES)):
                        extra_meta['_ve_id'] = eid
                    if el_link:
                        extra_meta['_ve_link'] = el_link
                    if el_tooltip:
                        extra_meta['_ve_tooltip'] = el_tooltip
                    if extra_meta:
                        item_out = {**e_work, **extra_meta}
                    else:
                        item_out = e_work
                    item_out = _tag_v7_fx([item_out], e_work, active)[0]
                    if is_dim_base:
                        item_out = _dim_expanded_elem(item_out)
                    out.append(item_out)
            else:
                chet(f"{_ten(e_work, i)}: t='{t}' is not supported. Available: {' '.join(GOC[:6])} {' '.join(MACRO)}")
        if is_top and out and (active.header or active.auto_legend or active.footer):
            base_bbox = _kids_outer_bbox(out)
            if base_bbox is not None:
                if active.header:
                    out = _build_header_els(active.header, base_bbox) + out
                if active.auto_legend:
                    aleg_els = _build_auto_legend_els(authored, out, active.auto_legend, active.color_mode, base_bbox)
                    if aleg_els:
                        out.extend(aleg_els)
                if active.footer:
                    ftr_bbox = _kids_outer_bbox(out) or base_bbox
                    out.extend(_build_footer_els(active.footer, ftr_bbox))
        return out
    finally:
        if bung_tok is not None:
            _IN_BUNG.reset(bung_tok)
        if tok is not None:
            _ACTIVE_CTX.reset(tok)


def _filter_remove(items, bo):
    """Recursively filter IDs in `bo` out of `items` and any unprefixed `group` wrappers (dropping empty groups)."""
    if not bo:
        return list(items)
    res = []
    for x in items:
        if not isinstance(x, dict):
            res.append(x)
            continue
        if x.get('id') in bo:
            continue
        if x.get('t') == 'group' and not x.get('prefix'):
            sub = _filter_remove(x.get('elements', []), bo)
            if sub:
                gx = dict(x)
                gx['elements'] = sub
                res.append(gx)
            continue
        res.append(x)
    return res


def _load_spec_path(path: pathlib.Path, *, root_dir=None, json_err_prefix: str | None = None):
    """Load a spec dict from `.json`, `.yaml`, `.yml`, or `.ve`."""
    ext = path.suffix.lower()
    if ext in ('.yaml', '.yml', '.ve'):
        import ve_dsl as _vdsl
        try:
            return _vdsl.load_spec_file(path, root_dir=root_dir)
        except (_vdsl.DSLParseError, ValueError, OSError) as exc:
            chet(f'{path.name}: {exc}')
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as e:
        if json_err_prefix is not None:
            chet(f'{json_err_prefix}{e}')
        chet(f'{path.name} is not valid JSON: {e}')


def nap(path, seen=(), preloaded=None, *, root_dir=None):
    """Read a spec and resolve `extends` (progressively built figures).
    Pass `preloaded` to reuse an already-parsed spec dict without re-reading disk.
    When `root_dir` is provided, every resolved `extends` file in the recursive chain
    must stay strictly within `Path(root_dir).resolve()` without traversing symlinks."""
    raw_path = pathlib.Path(path)
    root_resolved = pathlib.Path(root_dir).resolve() if root_dir is not None else None
    if preloaded is not None:
        path = raw_path.resolve()
        if path in seen:
            chet(f'circular extends at {path.name}')
        spec = preloaded
    else:
        if root_resolved is not None:
            try:
                path = VFS.resolve_confined_path(
                    raw_path, base_dir=pathlib.Path.cwd(), root_dir=root_resolved, label='extends'
                )
            except ValueError as exc:
                chet(f"extends path escapes allowed root directory: {exc}")
            if path == root_resolved:
                chet(f"extends path escapes allowed root directory: {path.name}")
        else:
            path = raw_path.resolve()
        if path in seen:
            chet(f'circular extends at {path.name}')
        spec = _load_spec_path(path, root_dir=root_resolved)
    els = copy.deepcopy(spec.get('elements', []))
    if spec.get('extends'):
        raw_ext = spec['extends']
        if not isinstance(raw_ext, str) or not raw_ext.strip() or '\x00' in raw_ext:
            chet(f"invalid extends path in {path.name}")
        ext_cand = pathlib.Path(raw_ext)
        if root_resolved is not None:
            if ext_cand.is_absolute():
                chet(f"extends path escapes allowed root directory: {raw_ext}")
            try:
                ext_path = VFS.resolve_confined_path(
                    raw_ext, base_dir=path.parent, root_dir=root_resolved, label='extends'
                )
            except ValueError as exc:
                chet(f"extends path escapes allowed root directory: {exc}")
            if ext_path == root_resolved:
                chet(f"extends path escapes allowed root directory: {raw_ext}")
        else:
            ext_path = (path.parent / ext_cand).resolve()
        if not ext_path.is_file():
            chet(f"extends file not found: {spec['extends']} (from {path.name})")
        goc = nap(ext_path, seen + (path,), root_dir=root_resolved)
        bo = set(spec.get('remove', []))
        base = _filter_remove(goc, bo)
        if spec.get('dimBase', True):
            base = [dict(x, _dim_base=True) if isinstance(x, dict) else x for x in base]
        els = base + els
    return els


# ───────────────────────── build skeleton ─────────────────────────
HEAD = {'arrow': 'arrow', 'triangle': 'triangle', 'dot': 'circle', 'bar': 'bar', 'none': None,
        'one': 'crowfoot_one', 'many': 'crowfoot_many', 'one-many': 'crowfoot_one_or_many',
        'zero-one': 'crowfoot_one', 'zero-many': 'crowfoot_many', 'exactly-one': 'crowfoot_one',
        'crow-one': 'crowfoot_one', 'crow-many': 'crowfoot_many', 'crow-zero-one': 'crowfoot_one', 'crow-zero-many': 'crowfoot_many',
        'inherit': 'triangle_outline', 'hollow-triangle': 'triangle_outline',
        'compose': 'diamond', 'diamond-filled': 'diamond',
        'aggregate': 'diamond_outline', 'diamond-hollow': 'diamond_outline',
        'circle': 'circle_outline', 'circle-open': 'circle_outline',
        'cross': None}

HACH_HEP = 30        # a hachure shape whose short side is under this many units counts as narrow


def _paper_under(o: dict) -> dict:
    """Opaque paper with the outline of hatched shape `o`, so whatever lies below does not show between its lines."""
    u = {k: v for k, v in o.items() if k not in ('label', 'customData', 'link')}
    u.update(id=f"{o['id']}~hach~paper", strokeColor='transparent', backgroundColor=MAU['paper'], fillStyle='solid',
             strokeStyle='solid', roughness=0, opacity=100)
    return u


def _tag_text_on_hatch(out: list[dict], hatched: set[str]) -> None:
    """Mark every text that lies directly on a hatched shape: the SVG gives it a paper outline, so no line cuts a letter."""
    filled: list[tuple[str, float, float, float, float]] = []

    def on_hatch(px: float, py: float) -> bool:
        return next((b[0] for b in reversed(filled) if b[1] <= px <= b[3] and b[2] <= py <= b[4]), None) in hatched

    for o in out:
        kind = o['type']
        lies_on_hatch = False
        if kind in ('rectangle', 'ellipse', 'diamond'):
            if o.get('backgroundColor') not in (None, 'transparent'):
                filled.append((o['id'], o['x'], o['y'], o['x'] + o['width'], o['y'] + o['height']))
            lies_on_hatch = bool(o.get('label')) and on_hatch(o['x'] + o['width'] / 2, o['y'] + o['height'] / 2)
        elif kind == 'text':
            w, h = rong_chu(o['text'], o['fontSize']), cao_chu(o['text'], o['fontSize'])
            x = o['x'] - {'center': w / 2, 'right': w}.get(o.get('textAlign'), 0)
            lies_on_hatch = on_hatch(x + w / 2, o['y'] + h / 2)
        elif kind == 'arrow' and o.get('label'):
            mx, my, _ = VCONN.point_along([(o['x'] + p[0], o['y'] + p[1]) for p in o['points']], .5,
                                          curved=bool(o.get('roundness')))
            lies_on_hatch = on_hatch(mx, my)
        if lies_on_hatch:
            o['customData'] = {**(o.get('customData') or {}), 'veHalo': True}


def _hachure_ro(e, o):
    """Make a hachure fill visible where Excalidraw's own one is not."""
    f = resolve_color_token(e['fill'])
    if f == 'soft':
        o['backgroundColor'] = MAU['line']
        return None
    if min(e['w'], e['h']) < HACH_HEP and not e.get('text') and f in MAU:
        u = {k: v for k, v in o.items() if k != 'label'}
        u.update(id=f"{o['id']}~hach", strokeColor='transparent', backgroundColor=MAU[f], opacity=55,
                 strokeWidth=1.5)
        o['backgroundColor'] = 'transparent'
        return u
    return None


def _toward_corner(s, side, at, corner, far):
    """Where a corner route leaves shape `s`.

    A side pinned for one look can face away from the corner in another, where shapes have other sizes. The leg would
    then run back over `s`: leave from the side that faces the corner, or straight toward `far` when `s` spans it.
    """
    p = mep(s, side, at)
    k = 0 if side in ('left', 'right') else 1
    ahead = corner[k] - p[k] if side in ('right', 'bottom') else p[k] - corner[k]
    if ahead >= 0:
        return p
    lo, size = (s['x'], s['w']) if k == 0 else (s['y'], s['h'])
    if lo < corner[k] < lo + size:
        before = far[1 - k] < p[1 - k]
        facing = ('top' if before else 'bottom') if k == 0 else ('left' if before else 'right')
        return mep(s, facing, (corner[k] - lo) / size)
    return mep(s, {'left': 'right', 'right': 'left', 'top': 'bottom', 'bottom': 'top'}[side], at)


def _duong(e, a, b, than=None, *, existing_segments=None, hinh=None):
    """Points of a `from`/`to` arrow between shapes a and b, and whether its corners must stay sharp."""
    if e['from'] == e['to']:
        x, y, w = a['x'], a['y'], a['w']
        return [(x + w * .62, y - 4), (x + w * .7, y - 34), (x + w + 30, y - 30), (x + w + 34, y + 6),
                (x + w + 6, y + a['h'] * .3)], False
    r = e.get('route')
    if r == 'astar' and than is not None:
        return VCONN.astar_route_arrow(
            e, a, b, than, _duong, _xuyen,
            existing_segments=existing_segments, hinh=hinh,
        )
    if r == 'auto' and than is not None:
        return VCONN.auto_route_arrow(
            e, a, b, than, _duong, _xuyen,
            existing_segments=existing_segments, hinh=hinh,
        )
    if r in VCONN.U_ROUTES:
        return VCONN._u_route_pts(e, a, b, mep, lui)
    ca, cb = tam(a), tam(b)
    eff_fs = e.get('fromSide') or a.get('portSide')
    eff_ts = e.get('toSide') or b.get('portSide')
    if r in ('hv', 'vh'):
        eff_fs, eff_ts = VCONN.corner_sides(r, a, b, eff_fs, eff_ts)
    p = mep(a, eff_fs, e.get('fromAt', .5)) if eff_fs else None
    q = mep(b, eff_ts, e.get('toAt', .5)) if eff_ts else None
    if p is None:
        p = cat(a, *(q or cb))
    if q is None:
        q = cat(b, *p) if eff_fs else cat(b, *ca)
    if r in ('spline', 'cubic'):
        p2, q2 = lui(p, q), lui(q, p)
        return VCONN.cubic_spline_points(p2, q2, eff_fs, eff_ts, tension=e.get('tension', 0.45)), True
    if r in ('hv', 'vh', 'hvh', 'vhv'):
        first, last = (('left', 'right'), ('top', 'bottom')) if r == 'hv' else (('top', 'bottom'), ('left', 'right'))
        if r in ('hv', 'vh') and eff_fs in first and eff_ts in last:
            corner = (q[0], p[1]) if r == 'hv' else (p[0], q[1])
            p, q = (_toward_corner(a, eff_fs, e.get('fromAt', .5), corner, q),
                    _toward_corner(b, eff_ts, e.get('toAt', .5), corner, p))
            if abs(p[0] - q[0]) < .5 or abs(p[1] - q[1]) < .5:
                return [lui(p, q), lui(q, p)], True
        if r == 'hv':
            mid = [(q[0], p[1])]
        elif r == 'vh':
            mid = [(p[0], q[1])]
        elif r == 'hvh':
            mx = (p[0] + q[0]) / 2 + e.get('shift', 0)
            if 'shift' not in e and existing_segments:
                mx = VCONN.pick_clear_mid_coord(
                    'V', mx, p, q, existing_segments,
                    obstacles=than, a=a, b=b, xuyen_fn=_xuyen,
                )
            mid = [(mx, p[1]), (mx, q[1])]
        else:
            my = (p[1] + q[1]) / 2 + e.get('shift', 0)
            if 'shift' not in e and existing_segments:
                my = VCONN.pick_clear_mid_coord(
                    'H', my, p, q, existing_segments,
                    obstacles=than, a=a, b=b, xuyen_fn=_xuyen,
                )
            mid = [(p[0], my), (q[0], my)]
        p = lui(p, mid[0]) if math.hypot(mid[0][0] - p[0], mid[0][1] - p[1]) >= 1e-3 else lui(p, q)
        q = lui(q, mid[-1]) if math.hypot(mid[-1][0] - q[0], mid[-1][1] - q[1]) >= 1e-3 else lui(q, p)
        return [p] + mid + [q], True
    p, q = lui(p, q), lui(q, p)
    if e.get('bend'):
        L = math.hypot(q[0] - p[0], q[1] - p[1]) or 1
        nx, ny = -(q[1] - p[1]) / L, (q[0] - p[0]) / L
        return [p, ((p[0] + q[0]) / 2 + nx * e['bend'], (p[1] + q[1]) / 2 + ny * e['bend']), q], False
    return [p, q], False


def _obstacles(hinh, els=None):
    """All solid shape, semantic-component, and below-label bounding boxes that `route: "auto"` should steer around."""
    out = []
    anchors = []
    for hid, h in hinh.items():
        if h.get('ghost') or h.get('under') or '~' in str(hid):
            continue
        if h['t'] in SHAPES:
            out.append(h)
        elif h['t'] == 'anchor' and not str(hid).startswith('note@') and h.get('w', 0) >= 24 and h.get('h', 0) >= 24:
            out.append(h)
            anchors.append((hid, h))
    if els and anchors:
        for e in els:
            if not isinstance(e, dict) or e.get('t') != 'text' or not e.get('text'):
                continue
            sz = e.get('size', 16)
            tw = rong_chu(e['text'], sz)
            th = (str(e['text']).count('\n') + 1) * sz * 1.35
            al = e.get('align', 'left')
            tx = e['x'] - (tw / 2 if al == 'center' else (tw if al == 'right' else 0))
            ty = e['y']
            for hid, h in anchors:
                if abs((tx + tw / 2) - (h['x'] + h['w'] / 2)) <= max(h['w'] * 0.5, 24) and h['y'] + h['h'] <= ty <= h['y'] + h['h'] + 14:
                    out.append({'t': 'box', 'id': hid, 'x': tx - 2, 'y': ty - 2, 'w': tw + 4, 'h': th + 4})
                    break
    return out


def dung(spec_els, *, ctx: RenderContext | None = None):
    """Compile spec elements into Excalidraw skeleton elements.

    Returns the exact 5-tuple `(out, raw, hinh, lint_arrows, els)`.
    When `ctx` is supplied, compilation is completely isolated from module globals.
    """
    active = get_active_ctx(ctx)
    tok = _ACTIVE_CTX.set(active)
    try:
        els = bung(spec_els)
        hinh, user_ids = {}, set()
        for e in els:
            eid = e.get('id')
            if e['t'] in SHAPES + ('anchor',) and eid:
                is_auto = str(eid).startswith(_AUTO_ID_PREFIXES)
                if eid in user_ids and not is_auto:
                    chet(f"duplicate id '{eid}'")
                if '~' not in str(eid) and not is_auto:
                    user_ids.add(eid)
                hinh.setdefault(eid, e)
        if any(isinstance(e, dict) and e.get('t') in ('fanout', 'fanin', 'trunk', 'pair', 'callout') for e in els):
            # Guard with `_IN_BUNG = True` so high-level connector expansion never re-emits top-level header/autoLegend/footer!
            nested_tok = _IN_BUNG.set(True)
            try:
                els = VCONN.expand_high_level_connectors(els, hinh, mep, lui, chet, bung)
            finally:
                _IN_BUNG.reset(nested_tok)
            if any(isinstance(e, dict) and e.get('t') == 'callout' for e in els):
                tmp_els = []
                for e in els:
                    if isinstance(e, dict) and e.get('t') == 'callout':
                        c_kids = VLAY.expand_callout(e, hinh, chet)
                        if e.get('_ve_id'):
                            _tag_ve_id(c_kids, e['_ve_id'])
                        _tag_ve_interaction(c_kids, e.get('_ve_link'), e.get('_ve_tooltip'))
                        tmp_els.extend(c_kids)
                    else:
                        tmp_els.append(e)
                els = tmp_els
        if active.auto_spread:
            els = VCONN.spread_arrow_ports(els, hinh, auto_route=active.auto_route)
        than_auto = _obstacles(hinh, els)
        seg_tracker = VCONN.SegmentTracker()
        out, raw, lint_arrows, arrow_draw_meta = [], [], [], []
        hatched: set[str] = set()
        duoi = [e for e in els if e.get('under')]
        default_rough = active.default_rough
        default_sharp = active.default_sharp
        for i, e in enumerate(duoi + [e for e in els if not e.get('under')]):
            t = e['t']
            ve_id = e.get('_ve_id')
            el_link = e.get('_ve_link')
            el_tooltip = e.get('_ve_tooltip')
            if t == 'anchor':
                continue
            if t == 'raw':
                _kiem_raw_links(e, i)
                for r_el in e['elements']:
                    rc = dict(r_el)
                    _attach_ve_meta(rc, ve_id, link=el_link, tooltip=el_tooltip)
                    raw.append(rc)
                continue
            if t == 'arrow' and (e.get('edgeKind') or e.get('traffic')):
                e = VCONN.apply_edge_semantics(e, color_mode=active.color_mode)
            c = mau(e.get('color', 'ink'))
            chung = {'strokeColor': 'transparent' if e.get('ghost') else c, 'strokeWidth': e.get('weight', 2),
                     'roughness': e.get('rough', default_rough), 'opacity': e.get('opacity', 100),
                     'strokeStyle': 'dashed' if e.get('dashed') else ('dotted' if e.get('dotted') else 'solid')}
            grps = list(e['_groups']) if e.get('_groups') else None
            if t in SHAPES:
                o = {'type': {'box': 'rectangle'}.get(t, t), 'id': e.get('id') or f'_s{i}', 'x': e['x'], 'y': e['y'],
                     'width': e['w'], 'height': e['h'], 'backgroundColor': nen(e.get('fill')),
                     'fillStyle': e.get('fillStyle', 'solid'), **chung}
                if grps:
                    o['groupIds'] = grps
                if t == 'box':
                    is_sharp = e.get('sharp', default_sharp)
                    o['roundness'] = None if is_sharp else {'type': 3}
                if e.get('text'):
                    o['label'] = {'text': str(e['text']), 'fontSize': e.get('size', 20),
                                  'strokeColor': mau(e['textColor']) if e.get('textColor') else c,
                                  'textAlign': e.get('align', 'center'), 'verticalAlign': e.get('valign', 'middle')}
                if e.get('_hatch'):
                    hatched.add(o['id'])
                    grps = grps or [f"grp_{o['id']}"]
                    o['groupIds'] = grps
                    if e['_hatch'] == 'tile' or o['opacity'] >= 100:         # a translucent shape shows what it covers
                        out.append(_attach_ve_meta(_paper_under(o), ve_id, link=el_link, tooltip=el_tooltip))
                    if e['_hatch'] == 'tile':
                        o.update(backgroundColor=c, strokeColor='transparent')
                if o['fillStyle'] in ('hachure', 'cross-hatch') and e.get('fill') and not e.get('ghost'):
                    u = _hachure_ro(e, o) if e.get('_hatch') != 'tile' and not e.get('_body') else None
                    if u:
                        if grps:
                            u['groupIds'] = grps
                        out.append(_attach_ve_meta(u, ve_id, link=el_link, tooltip=el_tooltip))
                out.append(_attach_ve_meta(o, ve_id, link=el_link, tooltip=el_tooltip, src=e))
            elif t in ('arrow', 'line'):
                sharp = False
                el_id = e.get('id') or f'_{t}{i}'
                lint_idx = None
                if 'points' in e:
                    pts = [tuple(p) for p in e['points']]
                    if t == 'arrow':
                        lint_idx = len(lint_arrows)
                        lint_arrows.append((None, None, pts, _dau(e), dict(e, _el_id=el_id)))
                        if not e.get('axis') and not e.get('legend') and not e.get('bar'):
                            seg_tracker.add_polyline(pts)
                else:
                    for k in ('from', 'to'):
                        if e.get(k) not in hinh:
                            if any(x['t'] == 'text' and x.get('id') == e.get(k) for x in els):
                                chet(f"{_ten(e, i)}: {k}='{e.get(k)}' is a free `text`, which is not an arrow target: "
                                     f"draw the arrow with `points` ending about 6 units short of the text, or make it a box")
                            user_hinh = sorted(hid for hid in hinh if '~' not in str(hid))
                            chet(f"{_ten(e, i)}: {k}='{e.get(k)}' matches no id. Existing ids: {' '.join(user_hinh)[:300]}"
                                 f"{VS._suggest(e.get(k), user_hinh)}")
                    e_rt = e
                    if (active.auto_route and 'route' not in e and 'bend' not in e and e['from'] != e['to']
                            and not e.get('bar') and not e.get('note_ptr') and not e.get('axis')):
                        e_rt = dict(e, route='auto')
                    pts, sharp = _duong(
                        e_rt, hinh[e['from']], hinh[e['to']],
                        than=than_auto, existing_segments=seg_tracker, hinh=hinh,
                    )
                    if (t == 'arrow' and e_rt.get('route') not in ('auto', 'astar')
                            and not e.get('axis') and not e.get('legend') and not e.get('bar')):
                        seg_tracker.add_polyline(pts)
                    if sharp:
                        e = dict(e, sharp=True)
                    lint_idx = len(lint_arrows)
                    lint_arrows.append((e.get('from'), e.get('to'), pts, _dau(e), dict(e, _el_id=el_id)))
                cong = e.get('smooth', 'points' not in e and len(pts) > 2 and not e.get('sharp'))
                if e.get('id') and t == 'arrow':
                    mx, my, _ = VCONN.point_along(pts, 0.5, curved=cong)
                    hinh[e['id']] = {'t': 'anchor', 'id': e['id'], 'x': mx - 8, 'y': my - 8, 'w': 16, 'h': 16}
                corner_r = e.get('corner')
                if corner_r is None:
                    if e.get('elbow'):
                        corner_r = 10
                    elif sharp and active.elbow_radius > 0:
                        corner_r = active.elbow_radius
                    else:
                        corner_r = 0
                if t == 'arrow' and e.get('route') in ('spline', 'cubic'):
                    corner_r = 0
                draw_pts = VCONN.fillet_corners(pts, corner_r) if (corner_r and len(pts) >= 3 and not cong) else pts
                x0, y0 = draw_pts[0]
                o = {'type': t, 'id': el_id, 'x': x0, 'y': y0,
                     'points': [[px - x0, py - y0] for px, py in draw_pts], **chung}
                if grps:
                    o['groupIds'] = grps
                o['roundness'] = {'type': 2} if cong else None
                if t == 'line' and e.get('closed'):
                    o['points'].append([0, 0])
                    o['backgroundColor'] = nen(e.get('fill'))
                    o['fillStyle'] = e.get('fillStyle', 'solid')
                    if e.get('_hatch') and o['opacity'] >= 100:
                        grps = grps or [f"grp_{o['id']}"]
                        o['groupIds'] = grps
                        out.append(_attach_ve_meta(_paper_under(o), ve_id, link=el_link, tooltip=el_tooltip))
                deco_els, suppress_label = [], False
                tu_do = any(k in e for k in ('labelAt', 'labelDx', 'labelDy'))
                if t == 'arrow':
                    for k in ('head', 'tail'):
                        if e.get(k) is not None and e[k] not in HEAD:
                            chet(f"{_ten(e, i)}: {k}='{e[k]}' is not a head name. Use: {' '.join(HEAD)}")
                    o['endArrowhead'] = HEAD.get(e.get('head', 'arrow'), 'arrow')
                    o['startArrowhead'] = HEAD.get(e.get('tail', 'arrow' if e.get('both') else 'none'))
                    eff_lstyle = e.get('labelStyle') or (
                        STYLE_PRESETS[active.style].get('default_label_style')
                        if (e.get('text') and not e.get('axis') and not e.get('legend') and not e.get('bar'))
                        else None
                    )
                    if eff_lstyle and 'labelStyle' not in e:
                        e = dict(e, labelStyle=eff_lstyle)
                    if (any(e.get(k) is not None for k in ('step', 'edgeBadge', 'pill', 'protocol'))
                            or str(e.get('labelStyle') or '').strip().lower() in ('pill', 'auto-halo', 'halo')
                            or str(e.get('edgeKind') or '').strip().lower() in ('mtls', 'encrypted')
                            or e.get('_padlock')):
                        deco_els, suppress_label = VCONN.build_edge_decorations(
                            e, i, pts, c, mau, nen, rong_chu, TINT_TEXT_FAILS, ACCENT, curved=cong)
                        halo = next((d for d in deco_els if d['id'].endswith('~gly~pl') and d['strokeColor'] == 'transparent'), None)
                        line = VCONN.drawn_line(pts, cong)
                        if halo and VCONN.line_in_box(line, halo, inset=8):     # 5 of padding and 3 of leading: the letters
                            lint_arrows[lint_idx][4]['_halo'] = (halo['id'], line)      # it hides the line behind the words
                        elif halo:                                              # the words are beside the line, which goes over the background
                            deco_els.remove(halo)
                            out.append(_attach_ve_meta(halo, ve_id, link=el_link, tooltip=el_tooltip))
                    if e.get('double') and e.get('text') and not suppress_label:
                        tu_do = True
                    if e.get('text') and not tu_do and not suppress_label:
                        o['label'] = {'text': str(e['text']), 'fontSize': e.get('size', 16),
                                      'strokeColor': mau(e['labelColor']) if e.get('labelColor') else c}
                if t == 'arrow' and e.get('double') and len(draw_pts) >= 2:
                    rail_w = max(1.2, chung['strokeWidth'] * 0.75)
                    rail_chung = dict(chung, strokeWidth=rail_w)
                    has_st_head = bool(o.get('startArrowhead'))
                    has_end_head = bool(o.get('endArrowhead'))
                    rail_meta = []
                    for rk, off_d in enumerate((-2.2, 2.2)):
                        rpts = VCONN.offset_polyline(draw_pts, off_d)
                        if has_end_head and len(rpts) >= 2:
                            rpts[-1] = lui(rpts[-1], rpts[-2], 6)
                        if has_st_head and len(rpts) >= 2:
                            rpts[0] = lui(rpts[0], rpts[1], 6)
                        rx0, ry0 = rpts[0]
                        rail_el = {'type': 'line', 'id': f'{el_id}~gly~d{rk}', 'x': rx0, 'y': ry0,
                                   'points': [[px - rx0, py - ry0] for px, py in rpts],
                                   'roundness': o['roundness'], **rail_chung}
                        if grps:
                            rail_el['groupIds'] = grps
                        rail_meta.append((len(out), off_d, has_st_head, has_end_head))
                        out.append(_attach_ve_meta(rail_el, ve_id, link=el_link, tooltip=el_tooltip))
                    if not cong and lint_idx is not None:
                        arrow_draw_meta.append((rail_meta, pts, corner_r, e.get('from'), e.get('to'), e, lint_idx))
                    if o.get('endArrowhead'):
                        tip, prev = draw_pts[-1], draw_pts[-2]
                        t0 = lui(tip, prev, min(18, math.hypot(tip[0] - prev[0], tip[1] - prev[1]) * 0.5))
                        o['x'], o['y'] = t0[0], t0[1]
                        o['points'] = [[0, 0], [tip[0] - t0[0], tip[1] - t0[1]]]
                        o['roundness'] = None
                        if o.get('startArrowhead'):
                            st_tip, st_nxt = draw_pts[0], draw_pts[1]
                            s1 = lui(st_tip, st_nxt, min(18, math.hypot(st_nxt[0] - st_tip[0], st_nxt[1] - st_tip[1]) * 0.5))
                            tail_el = {'type': 'arrow', 'id': f'{el_id}~gly~tail', 'x': st_tip[0], 'y': st_tip[1],
                                       'points': [[0, 0], [s1[0] - st_tip[0], s1[1] - st_tip[1]]], 'roundness': None,
                                       'startArrowhead': o['startArrowhead'], 'endArrowhead': None, **chung}
                            if grps:
                                tail_el['groupIds'] = grps
                            out.append(_attach_ve_meta(tail_el, ve_id, link=el_link, tooltip=el_tooltip))
                            o['startArrowhead'] = None
                        out.append(_attach_ve_meta(o, ve_id, link=el_link, tooltip=el_tooltip, src=e))
                    elif o.get('startArrowhead'):
                        st_tip, st_nxt = draw_pts[0], draw_pts[1]
                        s1 = lui(st_tip, st_nxt, min(18, math.hypot(st_nxt[0] - st_tip[0], st_nxt[1] - st_tip[1]) * 0.5))
                        o['x'], o['y'] = st_tip[0], st_tip[1]
                        o['points'] = [[0, 0], [s1[0] - st_tip[0], s1[1] - st_tip[1]]]
                        o['roundness'] = None
                        out.append(_attach_ve_meta(o, ve_id, link=el_link, tooltip=el_tooltip, src=e))
                else:
                    out_idx = len(out)
                    out.append(_attach_ve_meta(o, ve_id, link=el_link, tooltip=el_tooltip, src=e))
                    if t == 'arrow' and not cong and lint_idx is not None:
                        arrow_draw_meta.append((out_idx, pts, corner_r, e.get('from'), e.get('to'), e, lint_idx))
                ER_ENDS = ('one', 'many', 'one-many', 'zero-one', 'zero-many', 'exactly-one', 'crow-one', 'crow-many', 'crow-zero-one', 'crow-zero-many')
                ve_lien = t == 'arrow' and chung['strokeStyle'] != 'solid'
                for k, (tip, prev) in (('head', (pts[-1], pts[-2])), ('tail', (pts[0], pts[1]))):
                    if ve_lien and e.get(k) in ER_ENDS:
                        L = math.hypot(tip[0] - prev[0], tip[1] - prev[1]) or 1
                        s = min(40, L)
                        p = (tip[0] + (prev[0] - tip[0]) / L * s, tip[1] + (prev[1] - tip[1]) / L * s)
                        a0, a1 = (p, tip) if k == 'head' else (tip, p)
                        o['endArrowhead' if k == 'head' else 'startArrowhead'] = None
                        out.append(_attach_ve_meta({'type': 'arrow', 'id': f'_erend{i}{k}', 'x': a0[0], 'y': a0[1],
                                    'points': [[0, 0], [a1[0] - a0[0], a1[1] - a0[1]]], 'roundness': None,
                                    'endArrowhead': HEAD[e[k]] if k == 'head' else None,
                                    'startArrowhead': HEAD[e[k]] if k == 'tail' else None, **dict(chung, strokeStyle='solid')}, ve_id))
                for k, (tip, prev) in (('head', (pts[-1], pts[-2])), ('tail', (pts[0], pts[1]))):
                    if t == 'arrow' and e.get(k) in ('zero-one', 'zero-many', 'crow-zero-one', 'crow-zero-many'):
                        L = math.hypot(tip[0] - prev[0], tip[1] - prev[1]) or 1
                        d = min(20, L * .5) + (14 if e[k] in ('zero-one', 'crow-zero-one') else 10)
                        cx, cy = tip[0] + (prev[0] - tip[0]) / L * d, tip[1] + (prev[1] - tip[1]) / L * d
                        out.append(_attach_ve_meta({'type': 'ellipse', 'id': f'_zero{i}{k}', 'x': cx - 6, 'y': cy - 6, 'width': 12,
                                    'height': 12, 'backgroundColor': MAU['paper'], 'fillStyle': 'solid',
                                    **dict(chung, strokeStyle='solid')}, ve_id))
                for k, (tip, prev) in (('head', (pts[-1], pts[-2])), ('tail', (pts[0], pts[1]))):
                    if t == 'arrow' and e.get(k) == 'cross':
                        r_x = 6.5
                        out.append(_attach_ve_meta({'type': 'line', 'id': f'_crs{i}{k}a', 'x': tip[0] - r_x, 'y': tip[1] - r_x,
                                    'points': [[0, 0], [2 * r_x, 2 * r_x]], 'roundness': None,
                                    **dict(chung, strokeStyle='solid')}, ve_id))
                        out.append(_attach_ve_meta({'type': 'line', 'id': f'_crs{i}{k}b', 'x': tip[0] - r_x, 'y': tip[1] + r_x,
                                    'points': [[0, 0], [2 * r_x, -2 * r_x]], 'roundness': None,
                                    **dict(chung, strokeStyle='solid')}, ve_id))
                for k, (tip, prev) in (('head', (pts[-1], pts[-2])), ('tail', (pts[0], pts[1]))):
                    if t == 'arrow' and e.get(k) == 'exactly-one':
                        L = math.hypot(tip[0] - prev[0], tip[1] - prev[1]) or 1
                        ux, uy = (prev[0] - tip[0]) / L, (prev[1] - tip[1]) / L
                        d = min(e.get('barGap', 22), L * .5)
                        bx, by = tip[0] + ux * d, tip[1] + uy * d
                        out.append(_attach_ve_meta({'type': 'line', 'id': f'_bar{i}{k}', 'x': bx + uy * 8, 'y': by - ux * 8,
                                    'points': [[0, 0], [-uy * 16, ux * 16]], 'roundness': None,
                                    **dict(chung, strokeStyle='solid')}, ve_id))
                if deco_els:
                    for d_el in deco_els:
                        out.append(_attach_ve_meta(d_el, ve_id, link=el_link, tooltip=el_tooltip))
                if t == 'arrow' and e.get('text') and tu_do and not suppress_label:
                    lx, ly, _, th = VCONN.label_box(e, pts, rong_chu, curved=cong)
                    out.append(_attach_ve_meta({'type': 'text', 'id': f'_lab{i}', 'x': lx, 'y': ly - th / 2, 'text': str(e['text']),
                                'fontSize': e.get('size', 16), 'strokeColor': mau(e['labelColor']) if e.get('labelColor') else c,
                                'textAlign': 'center', 'opacity': e.get('opacity', 100)}, ve_id, link=el_link, tooltip=el_tooltip))
            elif t == 'text':
                o = {'type': 'text', 'id': e.get('id') or f'_text{i}', 'x': e['x'], 'y': e['y'], 'text': str(e['text']),
                     'fontSize': e.get('size', 20), 'strokeColor': c, 'textAlign': e.get('align', 'left'),
                     'opacity': e.get('opacity', 100)}
                if grps:
                    o['groupIds'] = grps
                if e.get('mono'):
                    o['_mono'] = True
                out.append(_attach_ve_meta(o, ve_id, link=el_link, tooltip=el_tooltip, src=e))
            elif t == 'image':
                data_url = e.get('dataURL', '')
                if data_url is not None and data_url != '' and not _is_allowed_image_data_url(data_url):
                    chet(f"{_ten(e, i)}: unsafe image dataURL (only safe base64 data:image/* URLs are allowed)")
                o = {'type': 'image', 'id': e.get('id') or f'_img{i}', 'x': e['x'], 'y': e['y'],
                     'width': e['w'], 'height': e['h'], 'fileId': e['fileId'],
                     'status': 'saved', 'scale': [1, 1], 'opacity': e.get('opacity', 100),
                     '_dataURL': data_url or ''}
                if grps:
                    o['groupIds'] = grps
                out.append(_attach_ve_meta(o, ve_id, link=el_link, tooltip=el_tooltip, src=e))
        if arrow_draw_meta and (active.line_jumps or any(m[5].get('jump') for m in arrow_draw_meta)):
            for k, (out_idx, raw_pts, c_rad, a1, b1, sp1, l_idx1) in enumerate(arrow_draw_meta):
                if sp1.get('axis') or sp1.get('legend') or sp1.get('bar'):
                    continue
                explicit1 = bool(sp1.get('jump'))
                if not explicit1 and not active.line_jumps:
                    continue
                under_segs = []
                for j, (_oid2, raw_pts2, _cr2, a2, b2, sp2, l_idx2) in enumerate(arrow_draw_meta):
                    if j == k or sp2.get('axis') or sp2.get('legend') or sp2.get('bar'):
                        continue
                    explicit2 = bool(sp2.get('jump'))
                    if (active.line_jumps or explicit2) and j > k:
                        continue
                    if a1 is not None and (a1 == a2 or b1 == b2):
                        continue
                    for s_idx in range(len(raw_pts2) - 1):
                        under_segs.append((raw_pts2[s_idx], raw_pts2[s_idx + 1], l_idx2))
                if under_segs:
                    jpts, jump_idx, hit_tags = VCONN.apply_line_jumps(
                        raw_pts, under_segs, radius=sp1.get('jumpRadius', 6), return_meta=True)
                    if jump_idx:
                        final_pts = (VCONN.fillet_corners(jpts, c_rad, skip_indices=jump_idx)
                                     if (c_rad and len(jpts) >= 3) else jpts)
                        if isinstance(out_idx, list):
                            for rail_i, off_d, has_st_head, has_end_head in out_idx:
                                rpts = VCONN.offset_polyline(final_pts, off_d)
                                if has_end_head and len(rpts) >= 2:
                                    rpts[-1] = lui(rpts[-1], rpts[-2], 6)
                                if has_st_head and len(rpts) >= 2:
                                    rpts[0] = lui(rpts[0], rpts[1], 6)
                                rx0, ry0 = rpts[0]
                                out[rail_i]['x'], out[rail_i]['y'] = rx0, ry0
                                out[rail_i]['points'] = [[px - rx0, py - ry0] for px, py in rpts]
                        else:
                            jx0, jy0 = final_pts[0]
                            out[out_idx]['x'], out[out_idx]['y'] = jx0, jy0
                            out[out_idx]['points'] = [[px - jx0, py - jy0] for px, py in final_pts]
                        for l_idx2 in hit_tags:
                            if l_idx2 is not None:
                                lint_arrows[l_idx1][4].setdefault('_jumped_with', set()).add(l_idx2)
                                lint_arrows[l_idx2][4].setdefault('_jumped_with', set()).add(l_idx1)
        for o in out + raw:
            lab = o.get('label') if isinstance(o.get('label'), dict) else None
            for t_el in ([o] if o.get('type') == 'text' else []) + ([lab] if lab else []):
                if str(t_el.get('strokeColor', '')).lower() == MAU['warn'].lower():
                    t_el['strokeColor'] = MAU['ink']
        for o in out + raw:
            lab = o.get('label') if isinstance(o.get('label'), dict) else None
            if lab and o.get('fillStyle', 'solid') == 'solid':
                k_tint = TINT_TEXT_FAILS.get((str(o.get('backgroundColor', '')).lower(), str(lab.get('strokeColor', '')).lower()))
                if k_tint:
                    lab['strokeColor'] = MAU['ink']
        if hatched:
            _tag_text_on_hatch(out, hatched)
        _assign_primary_roles(out, raw)
        return out, raw, hinh, lint_arrows, els
    finally:
        _ACTIVE_CTX.reset(tok)


def _tach_files(sk):
    """Pop `_dataURL` off `image` skeleton elements into an Excalidraw v2 `files` dictionary."""
    files = {}
    for o in sk:
        if o.get('type') == 'image' and '_dataURL' in o:
            url = o.pop('_dataURL')
            if url is not None and url != '' and not _is_allowed_image_data_url(url):
                chet(f"image '{o.get('id', '?')}': unsafe image dataURL (only safe base64 data:image/* URLs are allowed)")
            fid = o['fileId']
            if url and fid not in files:
                mime = 'image/svg+xml'
                m_mime = re.match(r'^data:(image/[a-z0-9+.-]+);base64,', url.strip(), re.I)
                if m_mime:
                    mime = m_mime.group(1).lower()
                files[fid] = {'id': fid, 'mimeType': mime, 'dataURL': url,
                              'created': 1, 'lastRetrieved': 1}
    return files


# ───────────────────────── labels in another language ─────────────────────────
CAU_TRUC = {'t', 'id', 'from', 'to', 'color', 'fill', 'fillStyle', 'titleColor', 'textColor', 'numColor', 'edgeColor', 'labelColor', 'badgeColor',
            'kind', 'subKind', 'shape', 'lane', 'over', 'extends', 'remove', 'route', 'align', 'valign', 'dir', 'fromSide', 'toSide',
            'tail', 'labelPos', 'prefix', 'side', '_',
            'preset', 'icon', 'logo', 'iconStyle', 'iconPos', 'iconSize', 'replicas', 'bolt', 'tiers', 'fileId', 'dataURL',
            'corner', 'elbow', 'clearance', 'jumps', 'jump', 'jumpRadius', 'double', 'step', 'edgeBadge', 'stepAt', 'badgeAt',
            'stepColor', 'stepSize', 'labelStyle', 'pillFill', 'pillColor', 'pillAt', 'pillDx', 'pillDy', 'pillSize',
            'autoRoute', 'autoSpread', 'reqColor', 'resColor', 'reqDashed', 'resDashed', 'resWeight', 'reqHead', 'resHead',
            'reqStep', 'resStep', 'curved', 'spread',
            'rightOf', 'leftOf', 'below', 'above', 'alignX', 'alignY', 'alignLeft', 'alignRight', 'alignTop', 'alignBottom',
            'centerX', 'centerY', 'contains', 'padding', 'padX', 'padY', 'padTop', 'padBottom', 'padLeft', 'padRight',
            'zone', 'subColor', 'between', 'extend', 'pos', 'activate', 'deactivate', 'activateColor', 'sync', 'async',
            'style', 'target', 'transparent', 'frameless', 'standaloneSvg',
            'palette', 'colorMode', 'canvasBg', 'variant', 'shadow', 'surface', 'elevation', 'glow', 'fontPreset', 'fontWeight', 'statusDot', 'badgePos', 'ports', 'metrics', 'tech', 'edgeKind', 'traffic', 'autoLegend', '$schema', 'strategy', 'source', 'layout', 'layoutGap', 'layoutRankGap', 'layoutAlign',
            'external', 'provider', 'service', 'category', 'role', 'chamfer', 'skew', 'inset', 'inverted', 'capRatio', 'planeH', 'leaders', 'innerRatio', 'innerR', 'showPct', 'showValues', 'stacked', 'milestone',
            'dependsOn', 'rowH', 'labelW', 'headW', 'colW', 'laneH', 'today', 'depth', 'fold', 'tailSide',
            'history', 'initial', 'final', 'box', 'frame', 'targets', 'target', 'for', 'rankGap', 'nodeGap',
            'pad', 'mode', 'col', 'legend', 'labelAwareGap',
            'animate', 'show', 'highlight', 'dim', 'hide', 'cumulative', 'replace',
            'lineNumbers', 'startLine', 'diff', 'quadrant', 'showRates', 'totalMs',
            'bitsPerRow', 'maxTokens', 'quadrants', 'rings', 'blips', 'buckets', 'levels', 'cellW', 'cellH', 'links', 'slot', 'tension', 'busStyle', 'colSpan', 'rowSpan', 'tileSize', 'planeGap', 'showGrid', 'planes',
            'start', 'duration', 'status', 'nodeW', 'device', 'cols', 'url', 'link'}


def _chu(v, f, key=None, owner=None):
    """Map every reader-visible string of a spec through f."""
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if k in ('from', 'to') and isinstance(x, list):
                out[k] = [_chu(it, f, k, v) if isinstance(it, dict) else it for it in x]
            elif k in CAU_TRUC or (k == 'name' and v.get('t') == 'icon') or (k == 'head' and isinstance(x, str)):
                out[k] = x
            else:
                out[k] = _chu(x, f, k, v)
        return out
    if isinstance(v, list):
        return [_chu(x, f, key, owner) for x in v]
    if isinstance(v, str) and (any(c.isalpha() for c in v) or re.search(r'\d[.,]\d', v)):
        if key == 'items' and isinstance(owner, dict) and owner.get('t') == 'queue' and (v in MAU or v in LIT):
            return v
        return f(v)
    return v


def file_nhan(src, lang):
    return src.with_name(f'{src.stem}.{lang}.labels.json')


def rut_nhan(src, lang):
    """Write <spec>.<lang>.labels.json: {"label in the spec": "its translation"}."""
    spec = _load_spec_path(pathlib.Path(src))
    thay = []
    extract_obj = {'caption': spec.get('caption'), 'elements': nap(src, preloaded=spec)}
    if spec.get('title'):
        extract_obj['title'] = spec['title']
    if isinstance(spec.get('steps'), list):
        step_titles = [st.get('title') for st in spec['steps'] if isinstance(st, dict) and st.get('title')]
        if step_titles:
            extract_obj['step_titles'] = step_titles
    _chu(extract_obj, lambda s: thay.append(s) or s)
    f = file_nhan(src, lang)
    cu = json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}
    moi = {k: cu.get(k, k) for k in dict.fromkeys(thay)}
    f.write_text(json.dumps(moi, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    them = sum(k not in cu for k in moi)
    print(f'✓ {f}: {len(moi)} labels ({them} new). Translate the values, keep the keys, then render with --lang {lang}')


def _load_labels(src, lang):
    f = file_nhan(src, lang)
    if not f.exists():
        chet(f'no labels file {f.name}: create it with `ve.py {src.name} --extract-labels {lang}` and translate its values')
    try:
        return json.loads(f.read_text(encoding='utf-8'))
    except json.JSONDecodeError as e:
        chet(f'{f.name} is not valid JSON: {e}')


def dich(src, lang, els, caption, bang=None):
    """Translate labels in `els` and `caption`; returns the exact 4-tuple `(els, cap, thieu, dai)`."""
    if bang is None:
        bang = _load_labels(src, lang)
    thieu = []

    def tra(s):
        if s not in bang:
            thieu.append(s)
        return bang.get(s, s)
    els, cap = _chu(els, tra), _chu(caption, tra)
    return els, cap, list(dict.fromkeys(thieu)), _dai_ra(els0_nhan(bang))


def els0_nhan(bang):
    """(written label, translation) pairs of a labels file."""
    return [(k, v) for k, v in bang.items() if isinstance(v, str) and isinstance(k, str)]


def _dai_ra(cap):
    """Translations that came out 30%+ wider (and 30+ units) than the label they replace."""
    out = []
    for k, v in cap:
        a, b = max((rong_chu(l, 16) for l in k.split('\n')), default=0), max((rong_chu(l, 16) for l in v.split('\n')), default=0)
        if k != v and len(k) < 90 and b > a * 1.3 and b - a >= 30:
            out.append((k, v))
    return out


_DAU_VIET = re.compile(r'[ăâđêôơưĂÂĐÊÔƠƯáàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ]')


def _chua_dich(bang, lang):
    """Labels left identical to the Vietnamese original (still carrying Vietnamese diacritics)."""
    if not lang or lang == 'vi':
        return []
    return [k for k, v in els0_nhan(bang) if k == v and _DAU_VIET.search(v)]


# ───────────────────────── programmatic build API ─────────────────────────
def _normalize_spec_input(spec, base_dir=None, *, root_dir=None):
    """Normalize a spec dict, element list, or spec file path (`.json`/`.yaml`/`.yml`/`.ve`) into `(spec_dict, src_path, eff_base_dir)`."""
    if isinstance(spec, (str, pathlib.Path)):
        src_path = pathlib.Path(spec).resolve()
        if not src_path.is_file():
            chet(f'spec file not found: {spec}')
        spec_dict = _load_spec_path(src_path, root_dir=root_dir)
        if not isinstance(spec_dict, dict) or not ('elements' in spec_dict or 'extends' in spec_dict):
            chet('not a spec: it has no "elements" (a *.labels.json file goes to --lang, not to the renderer)')
        eff_base = pathlib.Path(base_dir).resolve() if base_dir is not None else src_path.parent
        return spec_dict, src_path, eff_base
    if isinstance(spec, list):
        eff_base = pathlib.Path(base_dir).resolve() if base_dir is not None else None
        return {'elements': copy.deepcopy(spec)}, None, eff_base
    if isinstance(spec, dict):
        if not ('elements' in spec or 'extends' in spec):
            chet('not a spec: it has no "elements"')
        eff_base = pathlib.Path(base_dir).resolve() if base_dir is not None else None
        return copy.deepcopy(spec), None, eff_base
    chet(f'spec must be a dict, list of elements, or file path; got {type(spec).__name__}')


def build_spec(spec, ctx: RenderContext | None = None, *, base_dir=None, lang: str | None = None,
               labels: dict | None = None, strict: bool = False, validate: bool = False,
               root_dir=None) -> dict:
    """Compile a spec (dict, list of elements, or JSON file path) in complete isolation.

    Never reads or mutates module-level globals. Suitable for Live Studio, MCP servers,
    or concurrent Python callers.
    """
    spec_dict, src_path, eff_base = _normalize_spec_input(spec, base_dir=base_dir, root_dir=root_dir)
    schema_errs, schema_warns = VS.validate_spec(
        spec_dict, sys.modules[__name__], strict_keys=strict, base_dir=eff_base,
        libs=ctx.libs if ctx is not None else None,
    )
    if validate and schema_errs:
        chet('; '.join(schema_errs))
    active_ctx = ctx.copy() if ctx is not None else RenderContext.from_spec(spec_dict, base_dir=eff_base, root_dir=root_dir)
    strat = spec_dict.get('strategy')
    if strat is not None and strat not in STRATEGIES:
        chet(f"strategy '{strat}' is not known. Use one of: {' '.join(STRATEGIES)} (references/strategies.md)")
    if src_path is not None:
        els = nap(src_path, preloaded=spec_dict, root_dir=root_dir)
    elif spec_dict.get('extends'):
        if eff_base is None:
            chet("spec uses 'extends' without a file path or base_dir")
        els = nap(eff_base / '_inline_.json', preloaded=spec_dict, root_dir=root_dir)
    else:
        els = copy.deepcopy(spec_dict.get('elements', []))
    cap = spec_dict.get('caption')
    warnings = list(schema_warns)
    if lang:
        if labels is not None:
            bang = labels
        elif src_path is not None:
            bang = _load_labels(src_path, lang)
        else:
            chet(f"lang='{lang}' requested for in-memory spec without `labels` dict")
        els, cap, thieu, dai = dich(src_path or pathlib.Path('figure.json'), lang, els, cap, bang=bang)
        chua = _chua_dich(bang, lang)
        if dai:
            warnings.append(
                f"{len(dai)} translations are 30%+ wider than the label they replace, and the layout is shared "
                f"with the original: shorten them or give the shape more room: "
                + ', '.join(f'“{v[:24]}”' for _, v in dai[:4]) + (' …' if len(dai) > 4 else ''))
        if thieu:
            fname = file_nhan(src_path, lang).name if src_path is not None else f'{lang}.labels.json'
            warnings.append(
                f"{len(thieu)} labels have no translation in {fname}, kept as written: "
                + ', '.join(f'“{t[:20]}”' for t in thieu[:5]) + (' …' if len(thieu) > 5 else ''))
        if chua:
            fname = file_nhan(src_path, lang).name if src_path is not None else f'{lang}.labels.json'
            warnings.append(
                f"{len(chua)} labels in {fname} still have untranslated Vietnamese text: "
                + ', '.join(f'“{t[:24]}”' for t in chua[:4]) + (' …' if len(chua) > 4 else ''))
    sk, raw, hinh, lint_arrows, goc = dung(els, ctx=active_ctx)
    return {
        'ctx': active_ctx,
        'spec': spec_dict,
        'elements': els,
        'caption': cap,
        'strategy': strat,
        'skeleton': sk,
        'raw': raw,
        'hinh': hinh,
        'lint_arrows': lint_arrows,
        'goc': goc,
        'precomputed': (sk, raw, hinh, lint_arrows, goc),
        'element_meta': extract_element_meta(sk, raw),
        'errors': list(schema_errs),
        'warnings': warnings,
    }
