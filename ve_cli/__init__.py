"""Entry-point shim package for `drawing-excalidraw-figures` (`ve` and `ve-mcp`).

Works identically from:
  - a direct repository checkout (`python3 -m ve_cli ...`)
  - an editable install (`pip install -e .`, `pipx install -e .`, `uv tool install -e .`)
  - a self-contained Zero-Node wheel install (`pip install .`, `pipx install .`, `uv tool install .`)
    with prebuilt bundles embedded under `ve_cli/_bundles/`

Optional overrides:
  - Set `VE_ROOT=/path/to/drawing-excalidraw-figures` to point a globally installed
    `ve` / `ve-mcp` wheel at an editable checkout containing prebuilt `.cache/ve.bundle.js`.
  - Set `VE_BUNDLE_DIR=/path/to/bundles` to point directly at a directory containing
    prebuilt `ve.bundle.js` / `exca.bundle.js` bundles.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import sys

PACKAGE_NAME = 'drawing-excalidraw-figures'
__version__ = '3.0.0'

__all__ = [
    'PACKAGE_NAME',
    '__version__',
    'bootstrap_paths',
    'resolve_packaged_bundle_dir',
    'resolve_runtime_root',
    'resolve_share_dir',
]


def resolve_packaged_bundle_dir() -> pathlib.Path | None:
    """Return the wheel-embedded `ve_cli/_bundles` directory when it contains prebuilt JS bundles."""
    bundle_dir = pathlib.Path(__file__).resolve().parent / '_bundles'
    if (bundle_dir / 've.bundle.js').is_file() or (bundle_dir / 'exca.bundle.js').is_file():
        return bundle_dir
    return None


def _has_runtime_layout(root: pathlib.Path) -> bool:
    """Return True if `root` contains both `scripts/ve.py` and `engine/excalidraw.py`."""
    return (root / 'scripts' / 've.py').is_file() and (root / 'engine' / 'excalidraw.py').is_file()


def resolve_runtime_root() -> pathlib.Path:
    """Locate the runtime root containing `scripts/`, `engine/`, `assets/`, and `dist/`."""
    env_root = os.environ.get('VE_ROOT')
    if env_root:
        candidate = pathlib.Path(env_root).expanduser().resolve()
        if _has_runtime_layout(candidate):
            return candidate

    pkg_file = pathlib.Path(__file__)
    candidates: list[pathlib.Path] = [
        pkg_file.resolve().parents[1],
        pkg_file.parent.parent,
    ]

    scripts_spec = importlib.util.find_spec('scripts')
    if scripts_spec and scripts_spec.submodule_search_locations:
        for loc in scripts_spec.submodule_search_locations:
            candidates.append(pathlib.Path(loc).resolve().parent)

    seen: set[pathlib.Path] = set()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if _has_runtime_layout(resolved):
            return resolved

    raise RuntimeError(
        f'Could not locate {PACKAGE_NAME} runtime root containing scripts/ve.py and engine/excalidraw.py.'
    )


def resolve_share_dir(root: pathlib.Path | None = None) -> pathlib.Path | None:
    """Locate the directory containing `package.json` (checkout root or installed `share/` dir)."""
    runtime_root = root if root is not None else resolve_runtime_root()
    if (runtime_root / 'package.json').is_file():
        return runtime_root
    share_dir = pathlib.Path(sys.prefix) / 'share' / PACKAGE_NAME
    if (share_dir / 'package.json').is_file():
        return share_dir
    return None


def bootstrap_paths(root: pathlib.Path | None = None) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    """Ensure runtime root, `engine/`, and `scripts/` are present on `sys.path`.

    Returns `(runtime_root, scripts_dir, engine_dir)`.
    """
    runtime_root = root.resolve() if root is not None else resolve_runtime_root()
    scripts_dir = runtime_root / 'scripts'
    engine_dir = runtime_root / 'engine'

    for entry in (str(runtime_root), str(engine_dir), str(scripts_dir)):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    return runtime_root, scripts_dir, engine_dir
