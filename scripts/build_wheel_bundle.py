#!/usr/bin/env python3
"""Stage, build, clean, and verify Zero-Node wheels for `drawing-excalidraw-figures`.

Pure Python 3 stdlib CLI:
  python3 scripts/build_wheel_bundle.py stage [--slim-only] [--rebuild] [--json]
  python3 scripts/build_wheel_bundle.py clean
  python3 scripts/build_wheel_bundle.py verify <wheel.whl> [--json]
  python3 scripts/build_wheel_bundle.py build [--out-dir dist] [--slim-only] [--rebuild] [--sdist] [--json]

Design:
  - Source commits NEVER track the ~17 MB JS bundles (`ve_cli/_bundles/` is gitignored).
  - Right before wheel build, `stage_bundles()` copies `.cache/ve.bundle.js` (and
    `.cache/exca.bundle.js` unless `slim_only=True`) into `ve_cli/_bundles/` alongside
    `bundle-manifest.json` containing SHA-256 checksums, sizes, version, and UTC timestamp.
  - `pyproject.toml` embeds `ve_cli/_bundles/*.js` and `ve_cli/_bundles/*.json` into `.whl`.
  - `clean_staged_bundles()` removes `ve_cli/_bundles/` (always called in `finally:` by `build`).
  - `verify_wheel_zero_node()` audits the built `.whl` zip (manifest checksums, zero leaked
    `node_modules/`) and runs an isolated subprocess against the unpacked wheel with NO `node`
    on `PATH` to confirm `ve_cli.resolve_packaged_bundle_dir()` (and `engine.excalidraw` when
    Playwright is available) resolves packaged bundles cleanly without Node.js.
"""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import datetime
import hashlib
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from typing import Any

PACKAGE_NAME = 'drawing-excalidraw-figures'
BUNDLE_SUBDIR = pathlib.Path('ve_cli') / '_bundles'
MANIFEST_NAME = 'bundle-manifest.json'
SLIM_BUNDLE_NAME = 've.bundle.js'
FULL_BUNDLE_NAME = 'exca.bundle.js'
MAX_WHEEL_UNCOMPRESSED_BYTES = 256 * 1024 * 1024  # 256 MiB

__all__ = [
    'BUNDLE_SUBDIR',
    'FULL_BUNDLE_NAME',
    'MANIFEST_NAME',
    'MAX_WHEEL_UNCOMPRESSED_BYTES',
    'SLIM_BUNDLE_NAME',
    'build_distributions',
    'clean_staged_bundles',
    'main',
    'sha256_file',
    'stage_bundles',
    'verify_wheel_zero_node',
]


def _default_repo_root() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent.parent


def sha256_file(path: pathlib.Path) -> str:
    """Return lowercase SHA-256 hex digest of `path`."""
    h = hashlib.sha256()
    with pathlib.Path(path).open('rb') as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _read_project_version(repo_root: pathlib.Path) -> str:
    pyproject = repo_root / 'pyproject.toml'
    if pyproject.is_file():
        data = tomllib.loads(pyproject.read_text(encoding='utf-8'))
        version = (data.get('project') or {}).get('version')
        if isinstance(version, str) and version.strip():
            return version.strip()
    return '0.0.0'


def _build_node_free_path(orig_path: str) -> str:
    """Filter `PATH` to exclude every directory containing an executable `node` binary."""
    kept: list[str] = []
    node_names = ('node', 'node.exe', 'node.cmd') if os.name == 'nt' else ('node',)
    for raw_entry in (orig_path or '').split(os.pathsep):
        entry = raw_entry.strip()
        if not entry:
            continue
        p = pathlib.Path(entry)
        has_node = False
        for nm in node_names:
            cand = p / nm
            if cand.is_file() and os.access(str(cand), os.X_OK):
                has_node = True
                break
        if not has_node:
            kept.append(entry)
    return os.pathsep.join(kept)


def _node_free_env(pythonpath: pathlib.Path) -> dict[str, str]:
    """Return a clean subprocess environment with `PYTHONPATH` isolated and NO `node` on `PATH`."""
    env = {
        k: v for k, v in os.environ.items()
        if k not in ('PYTHONPATH', 'VE_ROOT', 'VE_BUNDLE_DIR')
    }
    env['PYTHONPATH'] = str(pythonpath)
    env['PATH'] = _build_node_free_path(env.get('PATH', ''))
    return env


def _safe_extract_zip(
    zf: zipfile.ZipFile,
    dest: pathlib.Path,
    *,
    max_total_bytes: int = MAX_WHEEL_UNCOMPRESSED_BYTES,
) -> None:
    """Safely extract zip members into `dest`, rejecting zip-slip, symlinks, and zip bombs."""
    dest_resolved = dest.resolve()
    total_bytes = 0
    for info in zf.infolist():
        unix_mode = (info.external_attr >> 16) & 0o170000
        if unix_mode == 0o120000:
            raise ValueError(f'Unsafe symlink wheel member rejected: {info.filename!r}')

        target = (dest_resolved / info.filename).resolve()
        if target != dest_resolved and dest_resolved not in target.parents:
            raise ValueError(f'Unsafe wheel member path escapes target directory: {info.filename!r}')

        if info.file_size < 0:
            raise ValueError(f'Invalid negative file_size in wheel member: {info.filename!r}')
        if total_bytes + info.file_size > max_total_bytes:
            raise ValueError(
                f'Wheel uncompressed size exceeds safety cap of {max_total_bytes} bytes '
                f'(at member {info.filename!r})'
            )

        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info, 'r') as src, target.open('wb') as dst:
            while True:
                chunk = src.read(65536)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_total_bytes:
                    raise ValueError(
                        f'Wheel uncompressed size exceeds safety cap of {max_total_bytes} bytes '
                        f'(while extracting {info.filename!r})'
                    )
                dst.write(chunk)


def stage_bundles(
    repo_root: pathlib.Path | str,
    *,
    slim_only: bool = False,
    rebuild: bool = False,
) -> dict[str, Any]:
    """Ensure prebuilt JS bundles exist in `.cache/` and stage them into `ve_cli/_bundles/`.

    Writes `ve_cli/_bundles/bundle-manifest.json` with version, SHA-256 digests, sizes,
    `slim_only`, and UTC `built_at` timestamp. Returns the parsed manifest dict.
    """
    root = pathlib.Path(repo_root).resolve()
    cache_dir = root / '.cache'
    required = [SLIM_BUNDLE_NAME] if slim_only else [SLIM_BUNDLE_NAME, FULL_BUNDLE_NAME]

    missing = [name for name in required if not (cache_dir / name).is_file()]
    if rebuild or missing:
        bundle_script = root / 'scripts' / 'excalidraw-bundle.mjs'
        if not bundle_script.is_file():
            raise FileNotFoundError(f'Bundle build script not found: {bundle_script}')
        try:
            proc = subprocess.run(
                ['node', str(bundle_script)],
                cwd=str(root),
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            raise RuntimeError(
                f'Node.js is required to build missing bundles ({", ".join(missing or required)}): {exc}'
            ) from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or '').strip()[:600]
            raise RuntimeError(f'Failed to build Excalidraw bundles with node (rc={proc.returncode}): {detail}')

    for name in required:
        src = cache_dir / name
        if not src.is_file():
            raise FileNotFoundError(f'Expected prebuilt bundle missing after build: {src}')
        if src.stat().st_size <= 0:
            raise ValueError(f'Prebuilt bundle is empty (0 bytes): {src}')

    dest_dir = root / BUNDLE_SUBDIR
    if dest_dir.is_symlink():
        dest_dir.unlink()
    elif dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    files_meta: dict[str, dict[str, Any]] = {}
    for name in required:
        src = cache_dir / name
        dst = dest_dir / name
        shutil.copy2(src, dst)
        files_meta[name] = {
            'sha256': sha256_file(dst),
            'size': dst.stat().st_size,
        }

    manifest: dict[str, Any] = {
        'schema_version': 1,
        'package': PACKAGE_NAME,
        'version': _read_project_version(root),
        'slim_only': bool(slim_only),
        'built_at': datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00', 'Z'),
        'files': files_meta,
        'sha256': {name: meta['sha256'] for name, meta in files_meta.items()},
        'sizes': {name: meta['size'] for name, meta in files_meta.items()},
    }
    manifest_path = dest_dir / MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


def clean_staged_bundles(repo_root: pathlib.Path | str) -> None:
    """Remove staged `ve_cli/_bundles/` (and any stale `build/lib/ve_cli/_bundles/`)."""
    root = pathlib.Path(repo_root).resolve()
    for target in (root / BUNDLE_SUBDIR, root / 'build' / 'lib' / BUNDLE_SUBDIR):
        if target.is_symlink():
            target.unlink()
        elif target.exists():
            shutil.rmtree(target)


def _find_forbidden_archive_members(
    member_names: Sequence[str],
    *,
    allow_bundles: bool,
) -> list[str]:
    """Detect leaked dev/secret/cache artifacts in wheels and sdists."""
    bad: list[str] = []
    for raw_name in member_names:
        norm = str(raw_name).replace('\\', '/')
        parts = pathlib.PurePosixPath(norm).parts
        low_parts = [p.lower() for p in parts]
        leaf = low_parts[-1] if low_parts else ''

        if (
            'node_modules' in low_parts
            or '.git' in low_parts
            or '.cache' in low_parts
            or '.ve-pr-diffs' in low_parts
            or '__pycache__' in low_parts
            or any(p == '.env' or p.startswith('.env.') for p in low_parts)
            or leaf == '.ds_store'
            or leaf.endswith('.pem')
            or leaf.endswith('.key')
            or leaf.endswith('.p12')
            or leaf.endswith('.pfx')
            or leaf.endswith('.pyc')
            or leaf.startswith('id_rsa')
            or (not allow_bundles and 've_cli/_bundles' in norm)
        ):
            bad.append(raw_name)
    return sorted(bad)


def verify_wheel_zero_node(wheel_path: pathlib.Path | str) -> dict[str, Any]:
    """Verify a built `.whl` is self-contained, checksum-valid, free of leaked artifacts, and Zero-Node."""
    whl = pathlib.Path(wheel_path).resolve()
    if not whl.is_file():
        raise FileNotFoundError(f'Wheel file not found: {whl}')

    verified_bundles: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(whl, 'r') as zf:
        names = set(zf.namelist())

        # 1. Confirm zero node_modules, .env*, .git/, .cache/, *.pem, or *.key leaked into the wheel
        leaked = _find_forbidden_archive_members(sorted(names), allow_bundles=True)
        if leaked:
            raise ValueError(f'Wheel leaked forbidden entries ({len(leaked)} total): {leaked[:5]}')

        # 2. Confirm slim bundle & manifest are embedded inside ve_cli/_bundles/
        slim_member = f've_cli/_bundles/{SLIM_BUNDLE_NAME}'
        manifest_member = f've_cli/_bundles/{MANIFEST_NAME}'
        if slim_member not in names:
            raise ValueError(f'Wheel is missing embedded slim bundle: {slim_member}')
        if manifest_member not in names:
            raise ValueError(f'Wheel is missing embedded bundle manifest: {manifest_member}')

        manifest = json.loads(zf.read(manifest_member).decode('utf-8'))
        if not isinstance(manifest, dict):
            raise ValueError('bundle-manifest.json must be a JSON object')
        for req_key in ('version', 'slim_only', 'built_at'):
            if req_key not in manifest:
                raise ValueError(f'bundle-manifest.json missing required key: {req_key!r}')

        files_meta = manifest.get('files')
        if not isinstance(files_meta, dict) or SLIM_BUNDLE_NAME not in files_meta:
            sha_map = manifest.get('sha256')
            size_map = manifest.get('sizes')
            if not isinstance(sha_map, dict) or SLIM_BUNDLE_NAME not in sha_map:
                raise ValueError('bundle-manifest.json missing file checksum entries for ve.bundle.js')
            files_meta = {
                fname: {'sha256': digest, 'size': (size_map or {}).get(fname)}
                for fname, digest in sha_map.items()
            }

        slim_only = bool(manifest.get('slim_only', False))
        expected_bundles = [SLIM_BUNDLE_NAME] if slim_only else [SLIM_BUNDLE_NAME, FULL_BUNDLE_NAME]
        for fname in expected_bundles:
            if fname not in files_meta:
                raise ValueError(f'bundle-manifest.json missing entry for {fname}')

        # 3. Validate bundle keys, SHA-256, and byte sizes of every embedded bundle
        allowed_bundle_names = (SLIM_BUNDLE_NAME, FULL_BUNDLE_NAME)
        for fname, meta in files_meta.items():
            if fname not in allowed_bundle_names:
                raise ValueError(
                    f'bundle-manifest.json contains unexpected or unsafe bundle key: {fname!r} '
                    f'(allowed: {", ".join(allowed_bundle_names)})'
                )
            if not isinstance(meta, dict):
                raise ValueError(f'bundle-manifest.json entry for {fname!r} must be an object')
            member = f've_cli/_bundles/{fname}'
            if member not in names:
                raise ValueError(f'Manifest lists {fname!r} but {member!r} is missing from wheel')
            raw = zf.read(member)
            if not raw:
                raise ValueError(f'Embedded bundle {member!r} is empty (0 bytes)')
            actual_sha = hashlib.sha256(raw).hexdigest()
            expected_sha = meta.get('sha256')
            if actual_sha != expected_sha:
                raise ValueError(
                    f'SHA-256 mismatch for {member}: expected {expected_sha}, got {actual_sha}'
                )
            expected_size = meta.get('size')
            if expected_size is not None and len(raw) != int(expected_size):
                raise ValueError(
                    f'Byte size mismatch for {member}: expected {expected_size}, got {len(raw)}'
                )
            verified_bundles[fname] = {'sha256': actual_sha, 'size': len(raw)}

        # 4. Unpack into a clean temp dir and probe Zero-Node resolution with PATH stripped of `node`
        with tempfile.TemporaryDirectory(prefix='ve-whl-verify-') as td:
            unpacked = pathlib.Path(td) / 'site-packages'
            unpacked.mkdir(parents=True, exist_ok=True)
            _safe_extract_zip(zf, unpacked)

            env = _node_free_env(unpacked)
            probe_code = (
                'import importlib.util, json, pathlib, shutil, subprocess, sys\n'
                'assert shutil.which("node") is None, f"node unexpectedly on PATH: {shutil.which(\'node\')}"\n'
                'import ve_cli\n'
                'rt = ve_cli.resolve_runtime_root()\n'
                'pkg_bdir = ve_cli.resolve_packaged_bundle_dir()\n'
                'assert pkg_bdir is not None, "resolve_packaged_bundle_dir() returned None"\n'
                'assert (pkg_bdir / "ve.bundle.js").is_file(), f"ve.bundle.js missing under {pkg_bdir}"\n'
                've_cli.bootstrap_paths(rt)\n'
                'engine_checked = False\n'
                'engine_bundle = None\n'
                'if importlib.util.find_spec("playwright") is not None:\n'
                '    import excalidraw as exca\n'
                '    def _forbid_subproc(*a, **kw):\n'
                '        raise AssertionError(f"subprocess.run must never be called for packaged bundle: {a}")\n'
                '    exca.subprocess.run = _forbid_subproc\n'
                '    resolved = exca.resolve_bundle_dir()\n'
                '    assert resolved == pkg_bdir, f"resolve_bundle_dir()={resolved} != {pkg_bdir}"\n'
                '    ensured = exca._ensure_bundle(prefer_slim=True)\n'
                '    assert ensured == (pkg_bdir / "ve.bundle.js"), f"_ensure_bundle()={ensured}"\n'
                '    assert "/ve_cli/_bundles/ve.bundle.js" in exca.VE_PAGE\n'
                '    engine_checked = True\n'
                '    engine_bundle = str(ensured)\n'
                'print(json.dumps({\n'
                '    "node_on_path": shutil.which("node"),\n'
                '    "runtime_root": str(rt),\n'
                '    "packaged_bundle_dir": str(pkg_bdir),\n'
                '    "engine_checked": engine_checked,\n'
                '    "engine_bundle": engine_bundle,\n'
                '}))\n'
            )
            proc = subprocess.run(
                [sys.executable, '-c', probe_code],
                cwd=td,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f'Zero-Node wheel verification probe failed (rc={proc.returncode}):\n'
                    f'{proc.stdout}{proc.stderr}'
                )
            probe_result = json.loads(proc.stdout.strip().splitlines()[-1])
            expected_pkg_dir = str((unpacked / BUNDLE_SUBDIR).resolve())
            if probe_result.get('packaged_bundle_dir') != expected_pkg_dir:
                raise RuntimeError(
                    f'Expected packaged_bundle_dir={expected_pkg_dir}, got {probe_result.get("packaged_bundle_dir")}'
                )

    return {
        'ok': True,
        'wheel': str(whl),
        'version': manifest['version'],
        'slim_only': slim_only,
        'bundles': verified_bundles,
        'manifest': manifest,
        'zero_node_probe': probe_result,
    }


def _invoke_backend_build(
    repo_root: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    kind: str,
    backend: str = 'auto',
) -> pathlib.Path:
    """Build either `'wheel'` or `'sdist'` into `out_dir` using `setuptools.build_meta` or `python -m build`."""
    if kind not in ('wheel', 'sdist'):
        raise ValueError(f'Unsupported build kind: {kind!r}')

    use_backend = backend
    if use_backend == 'auto':
        if importlib.util.find_spec('setuptools.build_meta') is not None:
            use_backend = 'setuptools'
        elif importlib.util.find_spec('build') is not None:
            use_backend = 'build'
        else:
            raise RuntimeError(
                'Neither `setuptools.build_meta` nor `build` is installed; '
                'install `setuptools>=77` or `build`.'
            )

    if use_backend == 'setuptools':
        fn_name = 'build_wheel' if kind == 'wheel' else 'build_sdist'
        script = (
            'import os, setuptools.build_meta as bm\n'
            f'os.chdir({str(repo_root)!r})\n'
            f'artifact = bm.{fn_name}({str(out_dir)!r})\n'
            'print("ARTIFACT=" + artifact)\n'
        )
        proc = subprocess.run(
            [sys.executable, '-c', script],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f'setuptools.build_meta.{fn_name} failed (rc={proc.returncode}):\n'
                f'{proc.stdout}\n{proc.stderr}'
            )
        for line in reversed(proc.stdout.splitlines()):
            if line.startswith('ARTIFACT='):
                return (out_dir / line[len('ARTIFACT='):].strip()).resolve()
        raise RuntimeError(f'Could not parse artifact filename from setuptools output:\n{proc.stdout}')

    if use_backend == 'build':
        before = set(out_dir.iterdir())
        flag = '--wheel' if kind == 'wheel' else '--sdist'
        proc = subprocess.run(
            [sys.executable, '-m', 'build', flag, '--outdir', str(out_dir)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f'python -m build {flag} failed (rc={proc.returncode}):\n'
                f'{proc.stdout}\n{proc.stderr}'
            )
        ext = '.whl' if kind == 'wheel' else '.tar.gz'
        created = sorted(p for p in out_dir.iterdir() if p not in before and p.name.endswith(ext))
        if not created:
            created = sorted(out_dir.glob(f'*{ext}'), key=lambda p: p.stat().st_mtime, reverse=True)
        if not created:
            raise RuntimeError(f'Expected {ext} artifact not found in {out_dir}')
        return created[0].resolve()

    raise ValueError(f'Unknown build backend: {backend!r}')


def _verify_sdist_clean(sdist_path: pathlib.Path) -> None:
    """Confirm built source distribution contains zero staged JS bundles, `node_modules/`, or secret/dev artifacts."""
    with tarfile.open(sdist_path, 'r:gz') as tf:
        bad = _find_forbidden_archive_members(tf.getnames(), allow_bundles=False)
    if bad:
        raise ValueError(f'sdist unexpectedly contains forbidden entries: {bad[:5]}')


def build_distributions(
    repo_root: pathlib.Path | str,
    *,
    out_dir: pathlib.Path | str | None = None,
    slim_only: bool = False,
    rebuild: bool = False,
    with_sdist: bool = False,
    verify: bool = True,
    backend: str = 'auto',
) -> dict[str, Any]:
    """Stage prebuilt bundles, build `.whl` (and optional clean `.tar.gz` sdist), verify, and clean."""
    root = pathlib.Path(repo_root).resolve()
    dist_dir = pathlib.Path(out_dir).resolve() if out_dir is not None else (root / 'dist')
    dist_dir.mkdir(parents=True, exist_ok=True)

    had_build_dir = (root / 'build').exists()
    egg_info_dir = root / f'{PACKAGE_NAME.replace("-", "_")}.egg-info'
    had_egg_info = egg_info_dir.exists()

    sdist_path: pathlib.Path | None = None
    try:
        if with_sdist:
            clean_staged_bundles(root)
            sdist_path = _invoke_backend_build(root, dist_dir, kind='sdist', backend=backend)
            _verify_sdist_clean(sdist_path)

        manifest = stage_bundles(root, slim_only=slim_only, rebuild=rebuild)
        wheel_path = _invoke_backend_build(root, dist_dir, kind='wheel', backend=backend)
        verification = verify_wheel_zero_node(wheel_path) if verify else None
    finally:
        clean_staged_bundles(root)
        if not had_build_dir and (root / 'build').exists():
            shutil.rmtree(root / 'build', ignore_errors=True)
        if not had_egg_info and egg_info_dir.exists():
            shutil.rmtree(egg_info_dir, ignore_errors=True)

    result: dict[str, Any] = {
        'ok': True,
        'wheel': str(wheel_path),
        'sdist': str(sdist_path) if sdist_path is not None else None,
        'manifest': manifest,
        'verification': verification,
    }
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='build_wheel_bundle.py',
        description='Stage, clean, verify, and build Zero-Node wheels for drawing-excalidraw-figures.',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    p_stage = sub.add_parser('stage', help='Stage prebuilt .cache/*.bundle.js into ve_cli/_bundles/.')
    p_stage.add_argument('--repo-root', default=str(_default_repo_root()), help='Repository root directory.')
    p_stage.add_argument('--slim-only', action='store_true', help='Stage only ve.bundle.js (omit exca.bundle.js).')
    p_stage.add_argument('--rebuild', action='store_true', help='Force rebuilding bundles via Node before staging.')
    p_stage.add_argument('--json', action='store_true', help='Emit machine-readable JSON output.')

    p_clean = sub.add_parser('clean', help='Remove staged ve_cli/_bundles/ directory.')
    p_clean.add_argument('--repo-root', default=str(_default_repo_root()), help='Repository root directory.')

    p_verify = sub.add_parser('verify', help='Verify a built .whl is checksum-valid and Zero-Node.')
    p_verify.add_argument('wheel', help='Path to the built .whl file.')
    p_verify.add_argument('--json', action='store_true', help='Emit machine-readable JSON output.')

    p_build = sub.add_parser('build', help='Stage bundles, build .whl (+ optional clean sdist), verify, and clean.')
    p_build.add_argument('--repo-root', default=str(_default_repo_root()), help='Repository root directory.')
    p_build.add_argument('--out-dir', default=None, help='Output directory for built distributions (default: <repo>/dist).')
    p_build.add_argument('--slim-only', action='store_true', help='Embed only ve.bundle.js (omit exca.bundle.js).')
    p_build.add_argument('--rebuild', action='store_true', help='Force rebuilding bundles via Node before staging.')
    p_build.add_argument('--sdist', action='store_true', help='Also build a clean .tar.gz sdist without JS bundles.')
    p_build.add_argument('--no-verify', action='store_true', help='Skip post-build Zero-Node wheel verification.')
    p_build.add_argument(
        '--backend',
        choices=('auto', 'setuptools', 'build'),
        default='auto',
        help='Wheel/sdist build backend (default: auto).',
    )
    p_build.add_argument('--json', action='store_true', help='Emit machine-readable JSON output.')

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == 'stage':
            manifest = stage_bundles(args.repo_root, slim_only=args.slim_only, rebuild=args.rebuild)
            if args.json:
                print(json.dumps(manifest, indent=2))
            else:
                total_mb = sum(manifest['sizes'].values()) / (1024 * 1024)
                print(
                    f"✓ staged {len(manifest['files'])} bundle(s) ({total_mb:.2f} MB) "
                    f"into {pathlib.Path(args.repo_root).resolve() / BUNDLE_SUBDIR}"
                )
            return 0

        if args.command == 'clean':
            clean_staged_bundles(args.repo_root)
            print(f"✓ cleaned {pathlib.Path(args.repo_root).resolve() / BUNDLE_SUBDIR}")
            return 0

        if args.command == 'verify':
            report = verify_wheel_zero_node(args.wheel)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                names = ', '.join(sorted(report['bundles']))
                print(f"✓ verified Zero-Node wheel: {report['wheel']} ({names})")
            return 0

        if args.command == 'build':
            res = build_distributions(
                args.repo_root,
                out_dir=args.out_dir,
                slim_only=args.slim_only,
                rebuild=args.rebuild,
                with_sdist=args.sdist,
                verify=not args.no_verify,
                backend=args.backend,
            )
            if args.json:
                print(json.dumps(res, indent=2))
            else:
                print(f"✓ built Zero-Node wheel: {res['wheel']}")
                if res['sdist']:
                    print(f"✓ built clean sdist:     {res['sdist']}")
            return 0
    except Exception as exc:
        print(f'✗ {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
