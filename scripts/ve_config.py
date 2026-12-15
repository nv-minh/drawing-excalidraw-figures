"""Project configuration discovery, validation, and CLI default merging (`ve.config.json` / `.verc.json`).

Pure Python 3.11+ stdlib only (zero external dependencies).

Provides:
  - `find_config_path(start_dir, root_dir=None)` — walks upward from `start_dir` to `root_dir`
    (or the nearest git root / safe boundary) looking for `ve.config.json` or `.verc.json`,
    failing closed on any symlinked directory or config file.
  - `load_project_config(start_dir=None, config_path=None, root_dir=None) -> dict` — loads,
    symlink-checks (`ve_fs_guard.open_readonly_nofollow`), and validates project config.
  - `validate_project_config(cfg) -> list[str]` — validates keys, types, ranges, semantic
    color tokens, and confined paths with `difflib` typo hints.
  - `merge_cli_defaults(cfg, cli_overrides) -> dict` — merges project defaults with explicit
    CLI overrides (supporting camelCase, snake_case, and `--flag` keys) without mutating inputs.
"""
from __future__ import annotations

import copy
import difflib
import json
import math
import os
import pathlib
import re
import stat
import sys
import tempfile
from typing import Any

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_core as _vc  # noqa: E402
import ve_fs_guard as _fsg  # noqa: E402
import ve_schema as _vs  # noqa: E402

CONFIG_FILENAMES: tuple[str, ...] = ('ve.config.json', '.verc.json')
MAX_CONFIG_BYTES: int = 256 * 1024  # 256 KiB cap

SUPPORTED_CONFIG_KEYS: frozenset[str] = frozenset({
    'palette',
    'colorMode',
    'canvasBg',
    'variant',
    'surface',
    'elevation',
    'fontPreset',
    'style',
    'target',
    'scale',
    'standaloneSvg',
    'transparent',
    'frameless',
    'mdDialect',
    'auditVisual',
    'strict',
    'outDir',
    'lang',
    'brand',
})

CONFIG_META_KEYS: frozenset[str] = frozenset({'$schema', '_'})

BRAND_KEYS: frozenset[str] = frozenset({'name', 'watermark', 'accent'})

VALID_MD_DIALECTS: tuple[str, ...] = (
    'github',
    'obsidian',
    'slidev',
    'marp',
    'docusaurus',
)

# Canonical target pool (includes Wave 2 'og' social card target for forward compatibility)
_VALID_TARGETS: frozenset[str] = frozenset(_vc.TARGETS) | frozenset({'og'})

_LANG_RE = re.compile(r'^[A-Za-z]{2,8}(?:[-_][A-Za-z0-9]{2,8})*$')
_HEX_RE = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$')

# Mapping from CLI flag / snake_case / camelCase aliases to canonical project config keys
_CLI_KEY_ALIASES: dict[str, str] = {
    'palette': 'palette',
    '--palette': 'palette',
    'colorMode': 'colorMode',
    'color_mode': 'colorMode',
    '--color-mode': 'colorMode',
    'canvasBg': 'canvasBg',
    'canvas_bg': 'canvasBg',
    '--canvas-bg': 'canvasBg',
    'variant': 'variant',
    '--variant': 'variant',
    'surface': 'surface',
    '--surface': 'surface',
    'elevation': 'elevation',
    '--elevation': 'elevation',
    'fontPreset': 'fontPreset',
    'font_preset': 'fontPreset',
    '--font-preset': 'fontPreset',
    'style': 'style',
    '--style': 'style',
    'target': 'target',
    '--target': 'target',
    'scale': 'scale',
    '--scale': 'scale',
    'standaloneSvg': 'standaloneSvg',
    'standalone_svg': 'standaloneSvg',
    '--standalone-svg': 'standaloneSvg',
    'transparent': 'transparent',
    '--transparent': 'transparent',
    'frameless': 'frameless',
    '--frameless': 'frameless',
    'mdDialect': 'mdDialect',
    'md_dialect': 'mdDialect',
    '--md-dialect': 'mdDialect',
    'auditVisual': 'auditVisual',
    'audit_visual': 'auditVisual',
    '--audit-visual': 'auditVisual',
    'strict': 'strict',
    '--strict': 'strict',
    'outDir': 'outDir',
    'out_dir': 'outDir',
    '--out': 'outDir',
    '-o': 'outDir',
    'lang': 'lang',
    '--lang': 'lang',
    'brand': 'brand',
}


class ConfigError(ValueError):
    """Raised when a project config file violates confinement, JSON syntax, or schema rules."""


def _is_finite_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _has_control_chars(text: str) -> bool:
    return '\x00' in text or any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


def _suggest(val: str, pool: Any) -> str:
    near = difflib.get_close_matches(str(val), [str(x) for x in pool], n=3, cutoff=0.45)
    return f" Did you mean: {', '.join(near)}?" if near else ''


def _has_git_marker(directory: pathlib.Path) -> bool:
    """Return True if `directory` contains a real (non-symlink) `.git` dir or worktree `.git` file."""
    git_entry = directory / '.git'
    try:
        st = os.lstat(git_entry)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return False
    return stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)


def find_config_path(
    start_dir: str | os.PathLike[str] | None,
    root_dir: str | os.PathLike[str] | None = None,
) -> pathlib.Path | None:
    """Walk upward from `start_dir` to `root_dir` (or git root) looking for `ve.config.json` or `.verc.json`.

    Fails closed (`ConfigError` / `ValueError`) if `start_dir`, `root_dir`, any traversed ancestor,
    or a candidate config file is a symlink or escapes `root_dir`.
    """
    raw_start = pathlib.Path.cwd() if start_dir is None else pathlib.Path(start_dir)

    stop_root: pathlib.Path | None = None
    if root_dir is not None:
        try:
            stop_root = _fsg.validate_no_symlink_path(root_dir, label='root_dir')
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        if stop_root.exists() and not stop_root.is_dir():
            raise ConfigError(f'root_dir must be a directory: {root_dir}')

    try:
        start_resolved = _fsg.validate_no_symlink_path(raw_start, root_dir=stop_root, label='start_dir')
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    if start_resolved.exists() and not start_resolved.is_dir():
        cur = start_resolved.parent
        if stop_root is not None and not cur.is_relative_to(stop_root):
            raise ConfigError(f'start_dir escapes allowed root {stop_root}: {start_dir}')
    else:
        cur = start_resolved

    temp_root = pathlib.Path(tempfile.gettempdir()).resolve()

    visited: set[pathlib.Path] = set()
    while True:
        if cur in visited:
            break
        visited.add(cur)

        # Verify current directory itself is not a symlink (except exempted OS root aliases)
        try:
            _fsg.validate_no_symlink_path(cur, root_dir=stop_root, label='config search dir')
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc

        for fname in CONFIG_FILENAMES:
            cand = cur / fname
            try:
                st = os.lstat(cand)
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise ConfigError(f'Cannot inspect config candidate {cand}: {exc}') from exc
            if stat.S_ISLNK(st.st_mode):
                raise ConfigError(f'Refusing to load symlinked config file: {cand}')
            if stat.S_ISREG(st.st_mode):
                return _fsg.validate_no_symlink_path(cand, root_dir=stop_root, label='config file')
            raise ConfigError(f'Config path is not a regular file: {cand}')

        if stop_root is not None and cur == stop_root:
            break
        if stop_root is None and _has_git_marker(cur):
            break

        parent = cur.parent
        if parent == cur:
            break
        if stop_root is not None:
            if not parent.is_relative_to(stop_root):
                break
        else:
            if parent == temp_root or _fsg.is_blocked_default_out_dir(parent):
                break
        cur = parent

    return None


def _reject_json_constant(token: str) -> Any:
    raise ConfigError(f'Non-standard JSON constant {token!r} is not allowed in config')


def _validate_palette_file(
    resolved_pal: pathlib.Path,
    raw_ps: str,
    errors: list[str],
) -> None:
    """Validate that a resolved palette file is safe, non-sensitive, valid JSON, and valid palette schema."""
    if _fsg.is_sensitive_home_path(resolved_pal):
        errors.append(f'palette path rejected (sensitive or system path): {raw_ps}')
        return
    if not resolved_pal.is_file():
        errors.append(
            f"palette '{raw_ps}' not found (built-in: {' '.join(_vs.PALETTES)}).{_suggest(raw_ps, _vs.PALETTES)}"
        )
        return
    try:
        pal_raw = _fsg.open_readonly_nofollow(resolved_pal, max_bytes=MAX_CONFIG_BYTES)
        pal_obj = json.loads(pal_raw.decode('utf-8'), parse_constant=_reject_json_constant)
    except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append(f"palette file '{raw_ps}' is invalid: {exc}")
        return

    class _PalFileErr(Exception):
        pass

    def _raise_pfile(msg: str) -> None:
        raise _PalFileErr(msg)

    try:
        _vs._normalize_custom_palette(pal_obj, resolved_pal.stem, _raise_pfile)
    except _PalFileErr as exc:
        errors.append(str(exc))


def validate_project_config(
    cfg: Any,
    *,
    base_dir: str | os.PathLike[str] | None = None,
    root_dir: str | os.PathLike[str] | None = None,
) -> list[str]:
    """Validate a project config mapping and return a list of error strings (`[]` if valid)."""
    errors: list[str] = []
    if not isinstance(cfg, dict):
        return [f'project config must be a JSON object, got {type(cfg).__name__}']

    allowed_all = SUPPORTED_CONFIG_KEYS | CONFIG_META_KEYS
    for key in cfg:
        if not isinstance(key, str) or key not in allowed_all:
            errors.append(
                f"unknown config key {key!r}.{_suggest(str(key), SUPPORTED_CONFIG_KEYS)}"
            )

    # palette: built-in name, confined JSON file path, or custom palette object
    if 'palette' in cfg and cfg['palette'] is not None:
        pal = cfg['palette']
        if isinstance(pal, str):
            ps = pal.strip()
            if not ps or _has_control_chars(ps):
                errors.append('palette must be a non-empty built-in name or safe file path')
            elif ps not in _vs.PALETTES:
                if base_dir is not None or root_dir is not None:
                    eff_base = pathlib.Path(base_dir) if base_dir is not None else pathlib.Path(root_dir)  # type: ignore[arg-type]
                    try:
                        resolved_pal = _fsg.resolve_confined_path(
                            ps, base_dir=eff_base, root_dir=root_dir, label='palette'
                        )
                    except ValueError as exc:
                        errors.append(f'palette path rejected: {exc}')
                    else:
                        _validate_palette_file(resolved_pal, ps, errors)
                else:
                    cand_p = pathlib.Path(ps)
                    try:
                        safe_p = _fsg.validate_no_symlink_path(cand_p, label='palette')
                    except ValueError as exc:
                        errors.append(f'palette path rejected: {exc}')
                    else:
                        _validate_palette_file(safe_p, ps, errors)
        elif isinstance(pal, dict):
            class _PalErr(Exception):
                pass

            def _raise_pal(msg: str) -> None:
                raise _PalErr(msg)

            try:
                _vs._normalize_custom_palette(pal, 'config', _raise_pal)
            except _PalErr as exc:
                errors.append(str(exc))
        else:
            errors.append(f'palette must be a string or object, got {type(pal).__name__}')

    # colorMode
    if 'colorMode' in cfg and cfg['colorMode'] is not None:
        cm = cfg['colorMode']
        if not isinstance(cm, str) or cm not in _vc.VALID_COLOR_MODES:
            errors.append(
                f"colorMode {cm!r} is invalid (use: {' '.join(_vc.VALID_COLOR_MODES)})."
                f"{_suggest(str(cm), _vc.VALID_COLOR_MODES)}"
            )

    # canvasBg
    if 'canvasBg' in cfg and cfg['canvasBg'] is not None:
        cb = cfg['canvasBg']
        if not isinstance(cb, str) or cb not in _vc.VALID_CANVAS_BGS:
            errors.append(
                f"canvasBg {cb!r} is invalid (use: {' '.join(_vc.VALID_CANVAS_BGS)})."
                f"{_suggest(str(cb), _vc.VALID_CANVAS_BGS)}"
            )

    # variant
    if 'variant' in cfg and cfg['variant'] is not None:
        vr = cfg['variant']
        if not isinstance(vr, str) or vr not in _vc.VALID_VARIANTS:
            errors.append(
                f"variant {vr!r} is invalid (use: {' '.join(_vc.VALID_VARIANTS)})."
                f"{_suggest(str(vr), _vc.VALID_VARIANTS)}"
            )

    # surface
    if 'surface' in cfg and cfg['surface'] is not None:
        sf = cfg['surface']
        if not isinstance(sf, str) or sf not in _vc.VALID_SURFACES:
            errors.append(
                f"surface {sf!r} is invalid (use: {' '.join(_vc.VALID_SURFACES)})."
                f"{_suggest(str(sf), _vc.VALID_SURFACES)}"
            )

    # elevation
    if 'elevation' in cfg and cfg['elevation'] is not None:
        ev = cfg['elevation']
        if not isinstance(ev, bool) and (not isinstance(ev, int) or not (0 <= ev <= 3)):
            errors.append(f"elevation {ev!r} is invalid (use: 0 1 2 3 or boolean).")

    # fontPreset
    if 'fontPreset' in cfg and cfg['fontPreset'] is not None:
        fp = cfg['fontPreset']
        if not isinstance(fp, str) or fp not in _vc.VALID_FONT_PRESETS:
            errors.append(
                f"fontPreset {fp!r} is invalid (use: {' '.join(_vc.VALID_FONT_PRESETS)})."
                f"{_suggest(str(fp), _vc.VALID_FONT_PRESETS)}"
            )

    # style
    if 'style' in cfg and cfg['style'] is not None:
        st = cfg['style']
        if not isinstance(st, str) or st not in _vc.STYLES:
            errors.append(
                f"style {st!r} is invalid (use: {' '.join(_vc.STYLES)}).{_suggest(str(st), _vc.STYLES)}"
            )

    # target
    if 'target' in cfg and cfg['target'] is not None:
        tg = cfg['target']
        if not isinstance(tg, str) or tg not in _VALID_TARGETS:
            valid_list = sorted(_VALID_TARGETS)
            errors.append(
                f"target {tg!r} is invalid (use: {' '.join(valid_list)}).{_suggest(str(tg), valid_list)}"
            )

    # scale
    if 'scale' in cfg and cfg['scale'] is not None:
        sc = cfg['scale']
        if not _is_finite_num(sc) or not (0.5 <= float(sc) <= 4.0):
            errors.append(f'scale must be a finite number between 0.5 and 4.0, got {sc!r}')

    # boolean options
    for bkey in ('standaloneSvg', 'transparent', 'frameless', 'auditVisual', 'strict'):
        if bkey in cfg and cfg[bkey] is not None:
            if not isinstance(cfg[bkey], bool):
                errors.append(f'{bkey} must be a boolean, got {type(cfg[bkey]).__name__}')

    # mdDialect
    if 'mdDialect' in cfg and cfg['mdDialect'] is not None:
        md = cfg['mdDialect']
        if not isinstance(md, str) or md not in VALID_MD_DIALECTS:
            errors.append(
                f"mdDialect {md!r} is invalid (use: {' '.join(VALID_MD_DIALECTS)})."
                f"{_suggest(str(md), VALID_MD_DIALECTS)}"
            )

    # outDir
    if 'outDir' in cfg and cfg['outDir'] is not None:
        od = cfg['outDir']
        if not isinstance(od, str) or not od.strip() or _has_control_chars(od):
            errors.append('outDir must be a non-empty path string without control characters')
        else:
            od_s = od.strip()
            if base_dir is not None or root_dir is not None:
                eff_base = pathlib.Path(base_dir) if base_dir is not None else pathlib.Path(root_dir)  # type: ignore[arg-type]
                try:
                    resolved_od = _fsg.resolve_confined_path(
                        od_s, base_dir=eff_base, root_dir=root_dir, label='outDir'
                    )
                except ValueError as exc:
                    errors.append(f'outDir rejected: {exc}')
                else:
                    if _fsg.is_blocked_default_out_dir(resolved_od):
                        errors.append(f'outDir points to a blocked system or home directory: {od_s}')
            else:
                od_p = pathlib.Path(od_s)
                if od_p.is_absolute():
                    try:
                        resolved_od = _fsg.validate_no_symlink_path(od_p, label='outDir')
                    except ValueError as exc:
                        errors.append(f'outDir rejected: {exc}')
                    else:
                        if _fsg.is_blocked_default_out_dir(resolved_od):
                            errors.append(f'outDir points to a blocked system or home directory: {od_s}')

    # lang
    if 'lang' in cfg and cfg['lang'] is not None:
        lg = cfg['lang']
        if not isinstance(lg, str) or not _LANG_RE.fullmatch(lg.strip()):
            errors.append(f'lang must be a valid language tag (e.g. "en", "vi", "pt-BR"), got {lg!r}')

    # brand: {"name", "watermark", "accent"}
    if 'brand' in cfg and cfg['brand'] is not None:
        br = cfg['brand']
        if not isinstance(br, dict):
            errors.append(f'brand must be an object, got {type(br).__name__}')
        else:
            for bk in br:
                if not isinstance(bk, str) or bk not in BRAND_KEYS:
                    errors.append(
                        f"brand.{bk}: unknown key {bk!r}.{_suggest(str(bk), BRAND_KEYS)}"
                    )
            if 'name' in br and br['name'] is not None:
                bn = br['name']
                if not isinstance(bn, str) or not bn.strip() or len(bn) > 120 or _has_control_chars(bn):
                    errors.append('brand.name must be a non-empty string (<= 120 chars, no control chars)')
            if 'watermark' in br and br['watermark'] is not None:
                bw = br['watermark']
                if isinstance(bw, bool):
                    pass
                elif isinstance(bw, str):
                    if len(bw) > 120 or _has_control_chars(bw):
                        errors.append('brand.watermark string must be <= 120 chars with no control chars')
                else:
                    errors.append(f'brand.watermark must be a string or boolean, got {type(bw).__name__}')
            if 'accent' in br and br['accent'] is not None:
                ba = br['accent']
                valid_colors = set(_vc.MAU) | set(_vc.LIT) | set(_vc.COLOR_ALIASES)
                if not isinstance(ba, str) or not ba.strip():
                    errors.append('brand.accent must be a semantic color token string')
                elif _HEX_RE.fullmatch(ba.strip()):
                    errors.append(
                        f"brand.accent {ba!r} must be a semantic theme token (not a raw hex color)"
                    )
                elif ba not in valid_colors:
                    errors.append(
                        f"brand.accent {ba!r} is not a valid semantic color token.{_suggest(ba, sorted(valid_colors))}"
                    )

    return errors


def load_project_config(
    start_dir: str | os.PathLike[str] | None = None,
    config_path: str | os.PathLike[str] | None = None,
    root_dir: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Discover (or open explicit `config_path`), read safely via `O_NOFOLLOW`, and validate project config.

    Returns `{}` when `config_path` is None and no project config file is found.
    Raises `FileNotFoundError` when an explicit `config_path` does not exist, and `ConfigError`
    (subclass of `ValueError`) on symlink traversal, root escape, invalid JSON, or invalid config schema.
    """
    stop_root: pathlib.Path | None = None
    if root_dir is not None:
        try:
            stop_root = _fsg.validate_no_symlink_path(root_dir, label='root_dir')
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc

    if config_path is not None:
        try:
            cfg_file = _fsg.validate_no_symlink_path(config_path, root_dir=stop_root, label='config_path')
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        if not cfg_file.exists():
            raise FileNotFoundError(f'Config file not found: {config_path}')
    else:
        try:
            cfg_file = find_config_path(start_dir, root_dir=stop_root)
        except ConfigError:
            raise
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        if cfg_file is None:
            return {}

    try:
        raw_bytes = _fsg.open_readonly_nofollow(cfg_file, max_bytes=MAX_CONFIG_BYTES)
    except FileNotFoundError:
        raise
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    except OSError as exc:
        raise ConfigError(f'Failed to read config file {cfg_file}: {exc}') from exc

    try:
        text = raw_bytes.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise ConfigError(f'Config file {cfg_file} is not valid UTF-8: {exc}') from exc

    try:
        parsed = json.loads(text, parse_constant=_reject_json_constant)
    except ConfigError:
        raise
    except json.JSONDecodeError as exc:
        raise ConfigError(f'Config file {cfg_file} is not valid JSON: {exc}') from exc

    # When root_dir is omitted (default auto-discovery), confine palette/outDir to the config directory
    effective_root = stop_root if stop_root is not None else cfg_file.parent
    errs = validate_project_config(parsed, base_dir=cfg_file.parent, root_dir=effective_root)
    if errs:
        joined = '; '.join(errs)
        raise ConfigError(f'Invalid project config ({cfg_file.name}): {joined}')

    # Strip `$schema` / `_` metadata keys and return a clean deep-copied dict
    out: dict[str, Any] = {}
    for k, v in parsed.items():
        if k in SUPPORTED_CONFIG_KEYS and v is not None:
            out[k] = copy.deepcopy(v)
    return out


def merge_cli_defaults(
    cfg: dict[str, Any] | None,
    cli_overrides: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge project config defaults with CLI overrides (explicit non-None CLI values always win).

    Accepts canonical camelCase config keys (`standaloneSvg`, `outDir`, `mdDialect`, `auditVisual`),
    snake_case equivalents (`standalone_svg`, `out_dir`, `md_dialect`, `audit_visual`), or CLI flag
    names (`--style`, `--palette`, `--standalone-svg`, `--out`, `-o`, etc.) in `cli_overrides`.
    Never mutates `cfg` or `cli_overrides`.
    """
    merged: dict[str, Any] = {}
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            if k in CONFIG_META_KEYS or v is None:
                continue
            canon = _CLI_KEY_ALIASES.get(k, k)
            merged[canon] = copy.deepcopy(v)

    if isinstance(cli_overrides, dict):
        for k, v in cli_overrides.items():
            if v is None:
                continue
            canon = _CLI_KEY_ALIASES.get(k, k)
            if canon == 'brand' and isinstance(v, dict) and isinstance(merged.get('brand'), dict):
                brand_merged = dict(merged['brand'])
                for bk, bv in v.items():
                    if bv is not None:
                        brand_merged[bk] = copy.deepcopy(bv)
                merged['brand'] = brand_merged
            else:
                merged[canon] = copy.deepcopy(v)

    return merged


__all__ = [
    'BRAND_KEYS',
    'CONFIG_FILENAMES',
    'CONFIG_META_KEYS',
    'ConfigError',
    'MAX_CONFIG_BYTES',
    'SUPPORTED_CONFIG_KEYS',
    'VALID_MD_DIALECTS',
    'find_config_path',
    'load_project_config',
    'merge_cli_defaults',
    'validate_project_config',
]
