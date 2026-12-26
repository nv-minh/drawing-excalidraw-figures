#!/usr/bin/env python3
"""Warm Playwright renderer daemon for `drawing-excalidraw-figures` (`ve.py --daemon`).

Keeps a single Chromium instance and dual warm pages (`exca_pg` loaded with
`.cache/ve.bundle.js` and `preview_pg` loaded with `XEM_SHELL` + 4 local fonts)
resident on a dedicated Playwright worker thread so repeated diagram renders skip
the ~1.5–3s browser cold boot.

Transport & security:
  - Unix domain socket (`AF_UNIX`) at `.cache/ve-daemon.sock` (override via
    `VE_DAEMON_SOCKET` or `socket_path`), automatically falling back to
    `/tmp/ve-daemon-<uid>-<repo_hash8>.sock` when the workspace socket path
    exceeds 95 bytes (macOS `sun_path` limit is 104 bytes).
  - Socket and sibling `.meta.json` are created with owner-only `0600` permissions.
  - Wire framing uses 4-byte big-endian length-prefixed UTF-8 JSON (and also accepts
    newline-delimited JSON starting with `{`), capping payloads at 16 MiB before
    allocating memory.
  - Strict command allowlist (`ping`, `status`, `render`, `shutdown`); no arbitrary
    code execution, with output path and filename validation.

Lifecycle:
  - Tracks mtimes of `.cache/ve.bundle.js`, `.cache/exca.bundle.js`,
    `dist/assets/tokens.css`, and `engine/theme.py` and reloads warm pages
    automatically when bundles are rebuilt.
  - Catches `(Exception, SystemExit)` (including `Loi(SystemExit)`) on every render
    so bad specs return structured errors without killing the daemon; recovers from
    Playwright crashes by tearing down and restarting Chromium cleanly.
  - Auto-shuts down after `idle_timeout` seconds (default 300s), cleanly closing
    Playwright and removing its socket and `.meta.json` files.

CLI usage:
    python3 scripts/ve_daemon.py serve  [--socket PATH] [--idle-timeout 300] [--no-warmup]
    python3 scripts/ve_daemon.py start  [--socket PATH] [--idle-timeout 300] [--wait 15] [--json]
    python3 scripts/ve_daemon.py stop   [--socket PATH] [--timeout 5] [--json]
    python3 scripts/ve_daemon.py status [--socket PATH] [--json]
"""
from __future__ import annotations

import argparse
from collections import OrderedDict, deque
import contextlib
import datetime
import errno
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]
import hashlib
import inspect
import json
import math
import os
import pathlib
import queue
import re
import selectors
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Sequence

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_core as _vc  # noqa: E402
import ve_fs_guard as _vfg  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_schema as VS  # noqa: E402
from ve_core import COT, GOC_WEB, ROOT, Loi, RenderContext  # noqa: E402


# ───────────────────────── constants & exceptions ─────────────────────────
PROTOCOL_VERSION = 1
DEFAULT_IDLE_TIMEOUT = 300.0
MAX_PAYLOAD_BYTES = 16 * 1024 * 1024  # 16 MiB
MAX_UNIX_SOCK_BYTES = 95              # macOS AF_UNIX sun_path limit is 104 bytes
HARD_UNIX_SOCK_BYTES = 103
MAX_CONCURRENT_CONNS = 16
MAX_EXTRA_PREVIEW_SCALES = 4
MAX_TITLE_CAPTION_CHARS = 2000

ALLOWED_COMMANDS = frozenset({'ping', 'status', 'render', 'shutdown'})
ALLOWED_PAGE_SUFFIXES = frozenset({'.html', '.htm', '.pdf'})
_LANG_RE = re.compile(r'^[A-Za-z0-9_-]{1,24}$')

_FORBIDDEN_OUT_PREFIXES: tuple[pathlib.Path, ...] = tuple(
    pathlib.Path(p) for p in (
        '/etc', '/private/etc', '/usr', '/bin', '/sbin',
        '/System', '/Library', '/dev', '/proc', '/sys', '/boot',
        '/var/db', '/var/root', '/var/run',
        '/private/var/db', '/private/var/root', '/private/var/run',
    )
)


class DaemonError(RuntimeError):
    """Base error raised by the renderer daemon."""


class DaemonNotRunningError(ConnectionError):
    """Raised when a client tries to contact a daemon that is not running."""


class DaemonAlreadyRunningError(DaemonError):
    """Raised when attempting to start a daemon on a socket already served by a live process."""

    def __init__(self, message: str, *, pid: int | None = None):
        super().__init__(message)
        self.pid = pid


class PayloadTooLargeError(ValueError):
    """Raised when a framed JSON message exceeds `MAX_PAYLOAD_BYTES`."""

    def __init__(self, message: str, *, framing: str = 'len'):
        super().__init__(message)
        self.framing = framing


class FrameDecodeError(ValueError):
    """Raised when a framed message has malformed JSON, UTF-8, or frame syntax."""

    def __init__(self, message: str, *, framing: str = 'len', code: str = 'INVALID_FRAME'):
        super().__init__(message)
        self.framing = framing
        self.code = code


class FrameEOFError(EOFError):
    """Raised on truncated frame header or body while preserving detected framing."""

    def __init__(self, message: str, *, framing: str = 'len'):
        super().__init__(message)
        self.framing = framing


# ───────────────────────── socket / meta / freshness helpers ─────────────────────────
def _is_dir_writable(path: pathlib.Path) -> bool:
    """Return True if `path` or its nearest existing ancestor is a writable directory."""
    cur = path
    while True:
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            parent = cur.parent
            if parent == cur:
                return False
            cur = parent
            continue
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode):
            try:
                resolved = cur.resolve()
                st_res = resolved.stat()
                return (
                    stat.S_ISDIR(st_res.st_mode)
                    and bool(st_res.st_mode & 0o222)
                    and os.access(str(resolved), os.W_OK | os.X_OK)
                )
            except OSError:
                return False
        if not stat.S_ISDIR(st.st_mode):
            return False
        return bool(st.st_mode & 0o222) and os.access(str(cur), os.W_OK | os.X_OK)


def _verify_private_dir(path: pathlib.Path) -> pathlib.Path:
    """Verify `path` is a real directory owned by the current user with mode `0700`."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        raise PermissionError(f'Refusing to use symlinked daemon runtime directory: {path}')
    if not stat.S_ISDIR(st.st_mode):
        raise PermissionError(f'Daemon runtime path is not a directory: {path}')
    if hasattr(os, 'getuid') and st.st_uid != os.getuid():
        raise PermissionError(
            f'Daemon runtime directory {path} is owned by uid {st.st_uid}, expected {os.getuid()}'
        )
    if stat.S_IMODE(st.st_mode) & 0o077 != 0:
        raise PermissionError(
            f'Daemon runtime directory {path} has insecure permissions '
            f'{oct(stat.S_IMODE(st.st_mode))}; expected 0700'
        )
    return path


def _ensure_private_dir(path: pathlib.Path) -> pathlib.Path:
    """Create (mode `0700`) if missing and strictly verify a private per-user runtime directory."""
    try:
        old_umask = os.umask(0o077)
        try:
            os.mkdir(str(path), 0o700)
        finally:
            os.umask(old_umask)
    except FileExistsError:
        pass
    return _verify_private_dir(path)


def _private_runtime_dir(repo_hash8: str) -> pathlib.Path:
    """Return a verified `0700` per-user directory for daemon socket/meta/log/lock files.

    Uses `$XDG_RUNTIME_DIR/ve-daemon` if `XDG_RUNTIME_DIR` is set, owned by the current
    user, has mode `0700`, and keeps the socket path <= `MAX_UNIX_SOCK_BYTES`; otherwise
    uses `/tmp/ve-daemon-<uid>/`.
    """
    uid = os.getuid() if hasattr(os, 'getuid') else 0
    sock_name = f've-daemon-{repo_hash8}.sock'
    xdg = os.environ.get('XDG_RUNTIME_DIR', '').strip()
    if xdg:
        xdg_path = pathlib.Path(xdg)
        xdg_valid = False
        try:
            _verify_private_dir(xdg_path)
            xdg_valid = True
        except (OSError, PermissionError):
            xdg_valid = False
        if xdg_valid:
            xdg_dir = xdg_path / 've-daemon'
            if len(str(xdg_dir / sock_name).encode('utf-8')) <= MAX_UNIX_SOCK_BYTES:
                return _ensure_private_dir(xdg_dir)

    return _ensure_private_dir(pathlib.Path('/tmp') / f've-daemon-{uid}')


def _is_safe_cache_dir(cache_dir: pathlib.Path) -> bool:
    """Return True if `<repo>/.cache` is safe to host `ve-daemon.sock`.

    Verifies that `.cache` (when it exists) is a real directory (not a symlink),
    owned by the current user (`st_uid == os.getuid()`), NOT group- or world-writable
    (`(st_mode & 0o022) == 0`), and writable by the current user. When `.cache` does
    not exist yet, applies the same ownership/permission check to `cache_dir.parent`
    (the repo root) if it exists; falls back to `_is_dir_writable(cache_dir)` only when
    neither path exists on disk yet.
    """
    uid = os.getuid() if hasattr(os, 'getuid') else None
    for candidate in (cache_dir, cache_dir.parent):
        try:
            st = os.lstat(candidate)
        except FileNotFoundError:
            continue
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return False
        if uid is not None and st.st_uid != uid:
            return False
        if stat.S_IMODE(st.st_mode) & 0o022 != 0:
            return False
        return bool(st.st_mode & 0o222) and os.access(str(candidate), os.W_OK | os.X_OK)
    return _is_dir_writable(cache_dir)


def default_socket_path(repo_root: str | pathlib.Path | None = None) -> pathlib.Path:
    """Return the default Unix domain socket path for this repository.

    Priority:
      1. `VE_DAEMON_SOCKET` environment variable (when `repo_root` is `None`).
      2. `<repo_root>/.cache/ve-daemon.sock` if <= 95 UTF-8 bytes, owner-owned,
         not group-/world-writable, and writable.
      3. Private `0700` per-user directory (`$XDG_RUNTIME_DIR/ve-daemon` if set and
         owned/`0700`, else `/tmp/ve-daemon-<uid>/`) with `ve-daemon-<repo_hash8>.sock`.
    """
    if repo_root is None:
        env_sock = os.environ.get('VE_DAEMON_SOCKET', '').strip()
        if env_sock:
            return pathlib.Path(env_sock)
        root = ROOT.resolve()
    else:
        root = pathlib.Path(repo_root).resolve()

    cand = root / '.cache' / 've-daemon.sock'
    if len(str(cand).encode('utf-8')) <= MAX_UNIX_SOCK_BYTES and _is_safe_cache_dir(cand.parent):
        return cand

    repo_hash8 = hashlib.sha256(str(root).encode('utf-8')).hexdigest()[:8]
    return _private_runtime_dir(repo_hash8) / f've-daemon-{repo_hash8}.sock'


def meta_path_for(socket_path: str | pathlib.Path) -> pathlib.Path:
    """Return the sibling `.meta.json` path for a daemon Unix socket."""
    p = pathlib.Path(socket_path)
    if p.suffix == '.sock':
        return p.with_suffix('.meta.json')
    return p.parent / f'{p.name}.meta.json'


def log_path_for(socket_path: str | pathlib.Path) -> pathlib.Path:
    """Return the sibling startup `.log` path for a detached daemon subprocess."""
    p = pathlib.Path(socket_path)
    if p.suffix == '.sock':
        return p.with_suffix('.log')
    return p.parent / f'{p.name}.log'


def lock_path_for(socket_path: str | pathlib.Path) -> pathlib.Path:
    """Return the sibling startup `.lock` path for a daemon Unix socket."""
    p = pathlib.Path(socket_path)
    if p.suffix == '.sock':
        return p.with_suffix('.lock')
    return p.parent / f'{p.name}.lock'


def _open_private_log(log_path: pathlib.Path) -> int:
    """Open daemon startup log with `O_NOFOLLOW` and owner-only `0600` permissions."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(str(log_path), flags, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PermissionError(f'Refusing to write daemon log to non-regular file: {log_path}')
        if hasattr(os, 'fchmod'):
            os.fchmod(fd, 0o600)
        else:
            os.chmod(str(log_path), 0o600)
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextlib.contextmanager
def _startup_lock(lock_path: pathlib.Path):
    """Serialize concurrent daemon startups on a sibling `.lock` file (`O_NOFOLLOW` + `flock`)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(str(lock_path), flags, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PermissionError(f'Refusing to lock non-regular file: {lock_path}')
        if hasattr(os, 'fchmod'):
            os.fchmod(fd, 0o600)
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
    finally:
        os.close(fd)


def _write_private_json(path: pathlib.Path, data: dict) -> None:
    """Atomically write JSON with owner-only `0600` permissions using `mkstemp` (symlink-safe)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        st_existing = path.lstat()
    except FileNotFoundError:
        st_existing = None
    if st_existing is not None and not stat.S_ISREG(st_existing.st_mode):
        raise PermissionError(f'Refusing to overwrite non-regular metadata file: {path}')

    payload = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f'.{path.name}.')
    tmp_path = pathlib.Path(tmp_name)
    try:
        try:
            if hasattr(os, 'fchmod'):
                os.fchmod(fd, 0o600)
            else:
                os.chmod(tmp_name, 0o600)
            view = memoryview(payload)
            written = 0
            while written < len(payload):
                written += os.write(fd, view[written:])
        finally:
            os.close(fd)
        os.replace(tmp_name, str(path))
        os.chmod(str(path), 0o600)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_meta(meta_path: pathlib.Path) -> dict | None:
    try:
        st = meta_path.lstat()
        if not stat.S_ISREG(st.st_mode):
            return None
        obj = json.loads(meta_path.read_text(encoding='utf-8'))
        return obj if isinstance(obj, dict) else None
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _pid_alive(pid: int) -> bool | None:
    """Return True if process exists, False if dead/reaped, None if EPERM (other user)."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    # Reap if `pid` happens to be a direct child zombie of the current process.
    if hasattr(os, 'waitpid') and hasattr(os, 'WNOHANG'):
        try:
            wpid, _status = os.waitpid(pid, os.WNOHANG)
            if wpid == pid:
                return False
        except ChildProcessError:
            pass
        except OSError:
            pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return None
    except OSError:
        return False


def _is_ve_daemon_pid(pid: int) -> bool:
    """Verify via `ps` (POSIX) that `pid` actually belongs to a `ve_daemon` / `ve.py` process.

    Prevents signalling an unrelated process if a stale `.meta.json` PID was reused by the OS.
    """
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == 'nt':
        return False
    try:
        proc = subprocess.run(
            ['ps', '-p', str(pid), '-o', 'command='],
            capture_output=True,
            text=True,
            timeout=2.0,
            shell=False,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if proc.returncode != 0:
        return False
    cmdline = (proc.stdout or '').strip().lower()
    if not cmdline:
        return False
    return 've_daemon' in cmdline or 've.py' in cmdline


def _tracked_asset_paths(repo_root: pathlib.Path) -> dict[str, pathlib.Path]:
    env_bdir = os.environ.get('VE_BUNDLE_DIR', '').strip()
    if env_bdir and repo_root.resolve() == ROOT.resolve():
        bdir = pathlib.Path(env_bdir).expanduser().resolve()
    else:
        bdir = repo_root / '.cache'
    return {
        've_bundle': bdir / 've.bundle.js',
        'exca_bundle': bdir / 'exca.bundle.js',
        'tokens_css': repo_root / 'dist' / 'assets' / 'tokens.css',
        'theme_py': repo_root / 'engine' / 'theme.py',
    }


def _bundle_fingerprint(repo_root: pathlib.Path) -> tuple[dict[str, int], float]:
    """Return `(mtime_ns_by_key, max_bundle_mtime_seconds)` for watched repo assets."""
    paths = _tracked_asset_paths(repo_root)
    ns_map: dict[str, int] = {}
    bundle_secs: list[float] = []
    for key, p in paths.items():
        try:
            st = p.stat()
            ns_map[key] = st.st_mtime_ns
            if key in ('ve_bundle', 'exca_bundle'):
                bundle_secs.append(st.st_mtime)
        except OSError:
            ns_map[key] = 0
    max_bundle_mtime = max(bundle_secs) if bundle_secs else 0.0
    return ns_map, round(max_bundle_mtime, 6)


# ───────────────────────── input & path validation ─────────────────────────
def _validate_name(raw_name: Any) -> str:
    if not isinstance(raw_name, str):
        raise ValueError('name must be a string')
    name = raw_name.strip()
    if (
        not name
        or name in ('.', '..')
        or name.startswith('.')
        or '\x00' in name
        or '/' in name
        or '\\' in name
        or '..' in name
        or pathlib.Path(name).name != name
    ):
        raise ValueError(
            f"invalid name {raw_name!r}: must be a single filename stem without '/', '\\\\', '..', leading '.', or NUL"
        )
    return name


def _validate_out_dir(
    raw_out_dir: Any,
    *,
    allowed_out_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    if not isinstance(raw_out_dir, str) or not raw_out_dir.strip():
        raise ValueError('out_dir must be a non-empty string path')
    if '\x00' in raw_out_dir:
        raise ValueError('out_dir contains NUL byte')
    resolved = _vfg.validate_no_symlink_path(raw_out_dir, label='out_dir')
    if resolved == pathlib.Path('/'):
        raise ValueError('refusing to write outputs to filesystem root /')
    if _vfg.is_blocked_default_out_dir(resolved):
        raise ValueError(f'refusing to write outputs inside restricted or sensitive directory: {resolved}')
    for forbidden in _FORBIDDEN_OUT_PREFIXES:
        if resolved == forbidden or resolved.is_relative_to(forbidden):
            raise ValueError(f'refusing to write outputs inside restricted system directory: {resolved}')
    if allowed_out_roots:
        if not any(resolved == root or resolved.is_relative_to(root) for root in allowed_out_roots):
            raise ValueError(f'out_dir {resolved} is outside allowed output roots')
    if resolved.exists() and not resolved.is_dir():
        raise ValueError(f'out_dir exists and is not a directory: {resolved}')
    return resolved


def _validate_spec_path(raw_path: Any) -> pathlib.Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError('spec_path must be a non-empty string path')
    if '\x00' in raw_path:
        raise ValueError('spec_path contains NUL byte')
    p = pathlib.Path(raw_path).resolve()
    if not p.is_file():
        raise ValueError(f'spec file not found: {raw_path}')
    return p


def _validate_output_file_path(
    raw_path: Any,
    out_dir: pathlib.Path,
    *,
    field: str,
    require_suffix: str | Sequence[str] | set[str] | frozenset[str] | None = None,
    allowed_out_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError(f'{field} must be a non-empty string path')
    if '\x00' in raw_path:
        raise ValueError(f'{field} contains NUL byte')
    resolved = _vfg.validate_no_symlink_path(raw_path, base_dir=out_dir, label=field)
    if _vfg.is_sensitive_home_path(resolved):
        raise ValueError(f'refusing to write {field} inside sensitive or system path: {resolved}')
    _validate_out_dir(str(resolved.parent), allowed_out_roots=allowed_out_roots)
    if require_suffix is not None:
        if isinstance(require_suffix, str):
            allowed_suffixes = {require_suffix.lower()}
        else:
            allowed_suffixes = {s.lower() for s in require_suffix}
        if resolved.suffix.lower() not in allowed_suffixes:
            expected = ', '.join(sorted(allowed_suffixes))
            raise ValueError(f'{field} path must end with {expected}: {raw_path}')
    return resolved


def _validate_render_request(
    req: dict,
    *,
    allowed_out_roots: Sequence[pathlib.Path] | None = None,
) -> dict:
    """Validate and normalize a `render` RPC request dict."""
    has_path = req.get('spec_path') is not None
    has_spec = req.get('spec') is not None
    if has_path == has_spec:
        raise ValueError('render requires exactly one of "spec_path" or "spec"')

    spec_path: pathlib.Path | None = None
    spec_dict: dict | None = None
    if has_path:
        spec_path = _validate_spec_path(req['spec_path'])
    else:
        raw_spec = req['spec']
        if not isinstance(raw_spec, dict):
            raise ValueError('spec must be a JSON object')
        # Sandbox inline specs (without spec_path) from reading arbitrary host filesystem paths
        if raw_spec.get('extends'):
            raise ValueError('"extends" file references are not allowed with inline spec RPC')
        if raw_spec.get('source'):
            raise ValueError('"source" file references are not allowed with inline spec RPC')
        if raw_spec.get('libs') or raw_spec.get('lib'):
            raise ValueError('"libs" file references are not allowed with inline spec RPC')
        sp_pal = raw_spec.get('palette')
        if isinstance(sp_pal, str):
            if '\x00' in sp_pal:
                raise ValueError('spec.palette contains NUL byte')
            if sp_pal.strip() and sp_pal.strip() not in VS.PALETTES:
                raise ValueError(
                    f"unknown built-in palette '{sp_pal}'; external palette file paths are not allowed "
                    f"with inline spec RPC (use one of: {' '.join(VS.PALETTES)}, or pass an inline palette object)"
                )
        spec_dict = raw_spec

    lang = req.get('lang')
    if lang is not None:
        if not isinstance(lang, str) or '\x00' in lang or any(ord(ch) < 32 or ord(ch) == 127 for ch in lang):
            raise ValueError('invalid lang value')
        stripped_lang = lang.strip()
        if not stripped_lang:
            lang = None
        else:
            if not _LANG_RE.fullmatch(stripped_lang):
                raise ValueError(
                    f'invalid lang value {lang!r}: must match ^[A-Za-z0-9_-]{{1,24}}$'
                )
            lang = stripped_lang

    raw_name = req.get('name')
    if raw_name is None:
        if spec_path is not None:
            default_stem = f'{spec_path.stem}-{lang}' if lang else spec_path.stem
            name = _validate_name(default_stem)
        else:
            name = 'figure'
    else:
        name = _validate_name(raw_name)

    raw_out = req.get('out_dir')
    out_dir: pathlib.Path | None
    if raw_out is not None:
        out_dir = _validate_out_dir(raw_out, allowed_out_roots=allowed_out_roots)
    elif spec_path is not None:
        out_dir = _validate_out_dir(str(spec_path.parent), allowed_out_roots=allowed_out_roots)
    else:
        out_dir = None

    style = req.get('style')
    if style is not None:
        if not isinstance(style, str) or style not in _vc.STYLES:
            raise ValueError(f"invalid style {style!r}: use {' '.join(_vc.STYLES)}")

    target = req.get('target')
    if target is not None:
        if not isinstance(target, str) or target not in _vc.TARGETS:
            raise ValueError(f"invalid target {target!r}: use {' '.join(_vc.TARGETS)}")

    col = req.get('col')
    if col is not None:
        if isinstance(col, bool) or not isinstance(col, int) or not (100 <= col <= 10000):
            raise ValueError('col must be an integer between 100 and 10000')

    scale = req.get('scale')
    if scale is not None:
        if isinstance(scale, bool):
            raise ValueError('scale must be a number between 0.5 and 4')
        try:
            scale = float(scale)
        except (TypeError, ValueError) as exc:
            raise ValueError(f'scale must be a number between 0.5 and 4, got {req.get("scale")!r}') from exc
        if not math.isfinite(scale) or not (0.5 <= scale <= 4.0):
            raise ValueError(f'scale must be a finite number between 0.5 and 4, got {scale!r}')

    palette = req.get('palette')
    if palette is not None:
        if isinstance(palette, str):
            if '\x00' in palette:
                raise ValueError('palette contains NUL byte')
            if spec_dict is not None and palette.strip() and palette.strip() not in VS.PALETTES:
                raise ValueError(
                    f"unknown built-in palette '{palette}'; external palette file paths are not allowed "
                    f"with inline spec RPC (use one of: {' '.join(VS.PALETTES)}, or pass an inline palette object)"
                )
        elif not isinstance(palette, dict):
            raise ValueError('palette must be a string or JSON object')

    libs = req.get('libs')
    if libs is not None:
        if not isinstance(libs, list) or any(not isinstance(x, str) or '\x00' in x for x in libs):
            raise ValueError('libs must be a list of file path strings')
        if spec_dict is not None and libs:
            raise ValueError('"libs" file paths are not allowed with inline spec RPC')

    source = req.get('source')
    if source is not None:
        if not isinstance(source, str) or '\x00' in source:
            raise ValueError('source must be a string path')
        if spec_dict is not None:
            raise ValueError('"source" file path is not allowed with inline spec RPC')

    animate = req.get('animate')
    if animate is not None:
        if isinstance(animate, bool):
            animate = 'flow' if animate else None
        elif isinstance(animate, str):
            am = animate.strip().lower()
            if not am:
                animate = None
            elif am in ('flow', 'pulse', 'steps'):
                animate = am
            else:
                raise ValueError(f"invalid animate mode {animate!r}: use flow, pulse, or steps")
        else:
            raise ValueError('animate must be "flow", "pulse", "steps", or a boolean')

    pdf_val = req.get('pdf', False)
    page_val = req.get('page', None)
    if pdf_val and page_val:
        raise ValueError('specify either pdf or page, not both')

    eff_page: bool | pathlib.Path | None = None
    is_pdf = False
    if isinstance(pdf_val, bool):
        if pdf_val:
            if out_dir is None:
                raise ValueError('pdf=True requires out_dir (or spec_path)')
            eff_page = out_dir / f'{name}.pdf'
            is_pdf = True
    elif isinstance(pdf_val, str):
        base_out = out_dir if out_dir is not None else pathlib.Path.cwd()
        eff_page = _validate_output_file_path(
            pdf_val, base_out, field='pdf', require_suffix='.pdf', allowed_out_roots=allowed_out_roots
        )
        is_pdf = True
    else:
        raise ValueError('pdf must be a boolean or .pdf file path')

    if page_val is not None and page_val is not False:
        if page_val is True:
            if out_dir is None:
                raise ValueError('page=True requires out_dir (or spec_path)')
            eff_page = True
        elif isinstance(page_val, str):
            base_out = out_dir if out_dir is not None else pathlib.Path.cwd()
            eff_page = _validate_output_file_path(
                page_val,
                base_out,
                field='page',
                require_suffix=ALLOWED_PAGE_SUFFIXES,
                allowed_out_roots=allowed_out_roots,
            )
            is_pdf = eff_page.suffix.lower() == '.pdf'
        else:
            raise ValueError('page must be a boolean or file path')

    title = req.get('title')
    if title is not None:
        if not isinstance(title, str):
            raise ValueError('title must be a string')
        if '\x00' in title:
            raise ValueError('title contains NUL byte')
        if len(title) > MAX_TITLE_CAPTION_CHARS:
            raise ValueError(f'title exceeds maximum length of {MAX_TITLE_CAPTION_CHARS} characters')

    caption = req.get('caption')
    if caption is not None:
        if not isinstance(caption, str):
            raise ValueError('caption must be a string')
        if '\x00' in caption:
            raise ValueError('caption contains NUL byte')
        if len(caption) > MAX_TITLE_CAPTION_CHARS:
            raise ValueError(f'caption exceeds maximum length of {MAX_TITLE_CAPTION_CHARS} characters')

    return {
        'spec_path': spec_path,
        'spec': spec_dict,
        'out_dir': out_dir,
        'name': name,
        'style': style,
        'palette': palette,
        'target': target,
        'col': col,
        'scale': scale,
        'svg_only': bool(req.get('svg_only', False)),
        'strict': bool(req.get('strict', False)),
        'aws_check': bool(req.get('aws_check', False)),
        'pdf': is_pdf,
        'page': eff_page,
        'title': title,
        'caption': caption,
        'lang': lang,
        'libs': list(libs) if libs is not None else None,
        'standalone': bool(req.get('standalone', False)),
        'transparent': bool(req.get('transparent', False)),
        'frameless': bool(req.get('frameless', False)),
        'source': source,
        'animate': animate,
        'include_svg': bool(req.get('include_svg', out_dir is None)),
        'dry_run': bool(req.get('dry_run', False)),
    }


# ───────────────────────── framed JSON wire protocol ─────────────────────────
def _recv_exact(conn: socket.socket, n: int) -> bytes:
    """Read exactly `n` bytes from `conn`, returning shorter bytes only on clean EOF."""
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        chunk = conn.recv(min(remaining, 65536))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b''.join(chunks)


def send_frame(conn: socket.socket, obj: dict, *, framing: str = 'len') -> None:
    """Serialize `obj` as UTF-8 JSON and write it to `conn` using `len` or `ndjson` framing."""
    raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise PayloadTooLargeError(
            f'Response payload ({len(raw)} bytes) exceeds {MAX_PAYLOAD_BYTES} byte limit',
            framing=framing,
        )
    if framing == 'ndjson':
        conn.sendall(raw + b'\n')
    else:
        conn.sendall(struct.pack('>I', len(raw)) + raw)


def recv_frame(conn: socket.socket, *, max_bytes: int = MAX_PAYLOAD_BYTES) -> tuple[Any, str]:
    """Read one JSON message from `conn`, auto-detecting length-prefixed vs NDJSON framing.

    Returns `(decoded_obj, framing)` or `(None, 'len')` on immediate clean EOF.
    Raises `PayloadTooLargeError` immediately before allocating unbounded memory when
    a length prefix or streaming line exceeds `max_bytes`.
    """
    first = _recv_exact(conn, 1)
    if not first:
        return None, 'len'

    if first == b'{':
        buf = bytearray(first)
        while True:
            if len(buf) > max_bytes:
                raise PayloadTooLargeError(
                    f'Payload exceeds maximum allowed size of {max_bytes} bytes',
                    framing='ndjson',
                )
            chunk = conn.recv(min(65536, max_bytes + 1 - len(buf)))
            if not chunk:
                break
            nl = chunk.find(b'\n')
            if nl != -1:
                buf.extend(chunk[:nl])
                break
            buf.extend(chunk)
        if len(buf) > max_bytes:
            raise PayloadTooLargeError(
                f'Payload exceeds maximum allowed size of {max_bytes} bytes',
                framing='ndjson',
            )
        try:
            return json.loads(buf.decode('utf-8')), 'ndjson'
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise FrameDecodeError(f'Invalid JSON: {exc}', framing='ndjson', code='INVALID_JSON') from exc

    rest_hdr = _recv_exact(conn, 3)
    if len(rest_hdr) < 3:
        raise FrameEOFError('Truncated frame length header', framing='len')
    (length,) = struct.unpack('>I', first + rest_hdr)
    if length == 0:
        raise FrameDecodeError('Empty frame payload (length 0)', framing='len', code='INVALID_FRAME')
    if length > max_bytes:
        raise PayloadTooLargeError(
            f'Payload length {length} exceeds maximum allowed size of {max_bytes} bytes',
            framing='len',
        )
    body = _recv_exact(conn, length)
    if len(body) < length:
        raise FrameEOFError(
            f'Truncated frame body: expected {length} bytes, got {len(body)}',
            framing='len',
        )
    try:
        return json.loads(body.decode('utf-8')), 'len'
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise FrameDecodeError(f'Invalid JSON: {exc}', framing='len', code='INVALID_JSON') from exc


def send_request(
    socket_path: str | pathlib.Path,
    payload: dict,
    *,
    timeout: float = 60.0,
) -> dict:
    """Send one RPC request to a Unix domain socket and return the decoded response dict."""
    sock_str = str(socket_path)
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_PAYLOAD_BYTES:
        raise PayloadTooLargeError(
            f'Request payload ({len(raw)} bytes) exceeds {MAX_PAYLOAD_BYTES} byte limit',
            framing='len',
        )
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(sock_str)
        hung_up: OSError | None = None
        try:
            conn.sendall(struct.pack('>I', len(raw)) + raw)
        except OSError as exc:
            if exc.errno not in (errno.EPIPE, errno.ECONNRESET, errno.ENOTCONN):
                raise
            hung_up = exc    # a busy daemon answers and closes without reading; its answer is still waiting
        resp, _framing = recv_frame(conn)
        if not isinstance(resp, dict):
            raise hung_up or DaemonError('Daemon returned an empty or malformed response')
        return resp


# ───────────────────────── dedicated Playwright worker ─────────────────────────
def _build_preview_page(bctx, base: str, loi: deque[str], *, cot: int = COT):
    """Initialize a standalone warm `preview_pg` on `bctx` with `XEM_SHELL` and 4 local fonts."""
    _vr._phuc_vu(bctx)
    preview_pg = bctx.new_page()
    preview_pg.on('pageerror', lambda e: loi.append(str(e)))
    preview_pg.route('**/__xem_shell.html', lambda r: r.fulfill(body=_vr.XEM_SHELL, content_type='text/html'))
    preview_pg.set_viewport_size({'width': cot + 66, 'height': 400})
    preview_pg.goto(base + '/__xem_shell.html')
    preview_pg.evaluate("""async () => {
      await Promise.all([
        document.fonts.load("16px 'Patrick Hand'"),
        document.fonts.load("15px 'IBM Plex Mono'"),
        document.fonts.load('400 16px Nunito', 'Ăâề đư'),
        document.fonts.load('600 16px Nunito', '0123456789')
      ]);
      await document.fonts.ready;
      return true;
    }""")
    return preview_pg


class _PlaywrightWorker:
    """Single-thread Playwright worker owning a warm Chromium browser + dual pages.

    Playwright's sync API binds greenlets to the thread that calls `sync_playwright().start()`.
    All browser calls therefore run strictly on this worker thread.
    """

    def __init__(
        self,
        *,
        repo_root: pathlib.Path,
        engine_fn: Callable[[], Any] | None = None,
        on_bundle_reload: Callable[[float], None] | None = None,
    ):
        self._repo_root = repo_root
        self._engine_fn = engine_fn
        self._on_bundle_reload = on_bundle_reload

        self._queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._started = False

        # Owned exclusively by worker thread once started:
        self._pw_cm: Any = None
        self._browser: Any = None
        self._bctx_1x: Any = None
        self._exca_pg: Any = None
        self._preview_pg_1x: Any = None
        self._extra_previews: OrderedDict[float, tuple[Any, Any]] = OrderedDict()
        self._loi: deque[str] = deque(maxlen=20)
        self._fingerprint: dict[str, int] | None = None

        # Read from status thread:
        self._state_lock = threading.Lock()
        self._browser_ready = False
        self._reloads = 0
        self._bundle_mtime = _bundle_fingerprint(self._repo_root)[1]

    @property
    def browser_ready(self) -> bool:
        with self._state_lock:
            return self._browser_ready

    @property
    def reloads(self) -> int:
        with self._state_lock:
            return self._reloads

    @property
    def bundle_mtime(self) -> float:
        with self._state_lock:
            return self._bundle_mtime

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._thread = threading.Thread(
            target=self._run_loop, name='ve-daemon-pw', daemon=True
        )
        self._thread.start()

    def warmup(self, *, timeout: float = 90.0) -> None:
        self.start()
        res = self._submit('warmup', None, timeout=timeout)
        if 'error' in res:
            raise res['error']

    def render(self, req: dict, *, timeout: float = 90.0) -> dict:
        self.start()
        res = self._submit('render', req, timeout=timeout)
        if 'error' in res:
            raise res['error']
        return res['result']

    def close(self, *, timeout: float = 10.0) -> None:
        if not self._started:
            return
        if self._thread is not None and self._thread.is_alive():
            done_evt = threading.Event()
            self._queue.put(('stop', None, {}, done_evt))
            done_evt.wait(timeout=timeout)
            self._thread.join(timeout=timeout)
        self._started = False

    def _submit(self, op: str, payload: Any, *, timeout: float) -> dict:
        if self._thread is None or not self._thread.is_alive():
            raise DaemonError('Playwright worker thread is not running')
        out_box: dict = {}
        done_evt = threading.Event()
        self._queue.put((op, payload, out_box, done_evt))
        if not done_evt.wait(timeout=timeout):
            raise TimeoutError(f'Playwright worker timed out after {timeout:.1f}s during {op}')
        return out_box

    def _set_ready(self, ready: bool, *, bundle_mtime: float | None = None) -> None:
        with self._state_lock:
            self._browser_ready = ready
            if bundle_mtime is not None:
                self._bundle_mtime = bundle_mtime

    def _teardown_contexts(self) -> None:
        for bctx, _pg in self._extra_previews.values():
            try:
                bctx.close()
            except Exception:
                pass
        self._extra_previews.clear()
        if self._bctx_1x is not None:
            try:
                self._bctx_1x.close()
            except Exception:
                pass
        self._bctx_1x = None
        self._exca_pg = None
        self._preview_pg_1x = None
        self._set_ready(False)

    def _teardown_browser(self) -> None:
        self._teardown_contexts()
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw_cm is not None:
            try:
                self._pw_cm.stop()
            except Exception:
                pass
            self._pw_cm = None
        self._fingerprint = None
        self._set_ready(False)

    def _is_healthy(self) -> bool:
        if self._browser is None or self._exca_pg is None or self._preview_pg_1x is None:
            return False
        try:
            if hasattr(self._browser, 'is_connected') and not self._browser.is_connected():
                return False
            if hasattr(self._exca_pg, 'is_closed') and self._exca_pg.is_closed():
                return False
            if hasattr(self._preview_pg_1x, 'is_closed') and self._preview_pg_1x.is_closed():
                return False
        except Exception:
            return False
        return True

    def _load_primary_contexts(self, eng) -> float:
        """Create primary `device_scale_factor=1.0` context with warm `exca_pg` and `preview_pg`."""
        self._teardown_contexts()
        self._loi.clear()
        bctx = self._browser.new_context(device_scale_factor=1.0)
        try:
            exca_pg, preview_pg = _vr._init_browser_pages(
                bctx, GOC_WEB, eng, self._loi, cot=COT
            )
        except BaseException:
            try:
                bctx.close()
            except Exception:
                pass
            raise
        self._bctx_1x = bctx
        self._exca_pg = exca_pg
        self._preview_pg_1x = preview_pg
        fp, bundle_mtime = _bundle_fingerprint(self._repo_root)
        self._fingerprint = fp
        self._set_ready(True, bundle_mtime=bundle_mtime)
        return bundle_mtime

    def _ensure_warm_pages(self) -> tuple[bool, bool]:
        """Ensure Chromium and dual pages are warm and fresh.

        Returns `(was_warm, reloaded)`.
        """
        eng = (self._engine_fn or _vr._engine)()
        eng._ensure_bundle(prefer_slim=True)

        if not self._is_healthy():
            self._teardown_browser()
            from playwright.sync_api import sync_playwright
            try:
                self._pw_cm = sync_playwright()
                pw = self._pw_cm.start()
                self._browser = _vr._launch(pw)
                self._load_primary_contexts(eng)
            except BaseException:
                self._teardown_browser()
                raise
            return False, False

        cur_fp, _cur_mtime = _bundle_fingerprint(self._repo_root)
        if self._fingerprint is not None and cur_fp != self._fingerprint:
            try:
                new_mtime = self._load_primary_contexts(eng)
            except BaseException:
                self._teardown_browser()
                raise
            with self._state_lock:
                self._reloads += 1
            if self._on_bundle_reload is not None:
                try:
                    self._on_bundle_reload(new_mtime)
                except Exception:
                    pass
            return True, True

        return True, False

    def _pages_for_scale(self, scale: float):
        """Return `(exca_pg, preview_pg, bctx)` matching `scale` (reusing warm `exca_pg`)."""
        scale_key = round(float(scale), 4)
        if abs(scale_key - 1.0) < 1e-6:
            return (self._exca_pg, self._preview_pg_1x, self._bctx_1x)

        slot = self._extra_previews.get(scale_key)
        if slot is not None:
            bctx_s, preview_s = slot
            try:
                if not (hasattr(preview_s, 'is_closed') and preview_s.is_closed()):
                    self._extra_previews.move_to_end(scale_key)
                    return (self._exca_pg, preview_s, bctx_s)
            except Exception:
                pass
            self._extra_previews.pop(scale_key, None)
            try:
                bctx_s.close()
            except Exception:
                pass

        while len(self._extra_previews) >= MAX_EXTRA_PREVIEW_SCALES:
            _old_key, (old_bctx, _old_pg) = self._extra_previews.popitem(last=False)
            try:
                old_bctx.close()
            except Exception:
                pass

        bctx_s = self._browser.new_context(device_scale_factor=scale_key)
        try:
            preview_s = _build_preview_page(bctx_s, GOC_WEB, self._loi, cot=COT)
        except BaseException:
            try:
                bctx_s.close()
            except Exception:
                pass
            raise
        self._extra_previews[scale_key] = (bctx_s, preview_s)
        return (self._exca_pg, preview_s, bctx_s)

    def _execute_render(self, req: dict) -> dict:
        t0 = time.monotonic()
        spec_path: pathlib.Path | None = req['spec_path']
        spec_input: pathlib.Path | dict = spec_path if spec_path is not None else req['spec']
        name: str = req['name']
        dry_run: bool = req['dry_run']

        # Normalize spec & build isolated RenderContext BEFORE touching browser
        base_dir = spec_path.parent if spec_path is not None else None
        spec_dict, src_path, eff_base = _vc._normalize_spec_input(spec_input, base_dir=base_dir)

        cli_flags: dict[str, Any] = {}
        if req['style'] is not None:
            cli_flags['--style'] = req['style']
        if req['target'] is not None:
            cli_flags['--target'] = req['target']
        if req['transparent']:
            cli_flags['--transparent'] = True
        if req['frameless']:
            cli_flags['--frameless'] = True
        if req['standalone']:
            cli_flags['--standalone-svg'] = True
        if req.get('aws_check'):
            cli_flags['--aws-check'] = True

        cli_pal = None
        if req['palette'] is not None:
            pal_arg = req['palette']
            if (
                isinstance(pal_arg, str)
                and pal_arg not in VS.PALETTES
                and not pathlib.Path(pal_arg).is_file()
                and eff_base is not None
            ):
                rel = eff_base / pal_arg
                if rel.is_file():
                    pal_arg = str(rel)
            cli_pal = VS.load_palette(pal_arg, _vc.chet)

        ctx = RenderContext.from_spec(
            spec_dict,
            cli_flags=cli_flags,
            cli_col=req['col'],
            cli_pal=cli_pal,
            scale=req['scale'],
            svg_only=req['svg_only'],
            libs=req['libs'],
            base_dir=eff_base,
        )

        tmp_obj: tempfile.TemporaryDirectory | None = None
        out_dir: pathlib.Path
        if req['out_dir'] is not None:
            out_dir = req['out_dir']
        else:
            tmp_obj = tempfile.TemporaryDirectory(prefix='ve-daemon-')
            out_dir = pathlib.Path(tmp_obj.name)

        try:
            was_warm = False
            reloaded = False
            pages = None
            if not dry_run:
                was_warm, reloaded = self._ensure_warm_pages()
                pages = self._pages_for_scale(ctx.scale)

            self._loi.clear()
            render_kwargs: dict[str, Any] = dict(
                name=name,
                ctx=ctx,
                page=req['page'] if req['page'] is not None else False,
                standalone=req['standalone'],
                dry_run=dry_run,
                strict=req['strict'],
                base_dir=eff_base,
                lang=req['lang'],
                source=req['source'],
                quiet=True,
                engine_fn=self._engine_fn,
                _pages=pages,
                animate=req.get('animate'),
            )
            try:
                sig = inspect.signature(_vr.render_spec)
                has_var_kw = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in sig.parameters.values()
                )
                if req.get('title') is not None and (has_var_kw or 'title' in sig.parameters):
                    render_kwargs['title'] = req['title']
                if req.get('caption') is not None and (has_var_kw or 'caption' in sig.parameters):
                    render_kwargs['caption'] = req['caption']
            except (TypeError, ValueError):
                pass
            rec = _vr.render_spec(
                src_path if src_path is not None else spec_dict,
                out_dir,
                **render_kwargs,
            )

            outputs = dict(rec.get('outputs') or {}) if req['out_dir'] is not None else {}
            if req['pdf'] and 'page' in outputs:
                outputs.setdefault('pdf', outputs['page'])

            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            resp: dict[str, Any] = {
                'ok': bool(rec.get('ok')),
                'name': rec.get('name', name),
                'dryRun': bool(rec.get('dryRun', dry_run)),
                'elements': int(rec.get('elements', 0)),
                'style': rec.get('style', ctx.style),
                'palette': rec.get('palette', (ctx.palette or {}).get('name', 'default')),
                'errors': list(rec.get('errors') or []),
                'warnings': list(rec.get('warnings') or []),
                'outputs': outputs,
                'elapsed_ms': elapsed_ms,
                'warm': was_warm,
                'reloaded': reloaded,
            }
            for k in ('width', 'height', 'scale', 'smallestText'):
                if k in rec:
                    resp[k] = rec[k]
            if req['include_svg'] and rec.get('svg') is not None:
                resp['svg'] = rec['svg']
            return resp
        finally:
            if tmp_obj is not None:
                tmp_obj.cleanup()

    def _run_loop(self) -> None:
        try:
            while True:
                op, payload, out_box, done_evt = self._queue.get()
                if op == 'stop':
                    try:
                        self._teardown_browser()
                    finally:
                        done_evt.set()
                    break
                if op == 'warmup':
                    try:
                        self._ensure_warm_pages()
                        out_box['result'] = True
                    except (Exception, SystemExit) as exc:
                        out_box['error'] = exc
                        self._teardown_browser()
                    finally:
                        done_evt.set()
                elif op == 'render':
                    try:
                        out_box['result'] = self._execute_render(payload)
                    except Loi as exc:
                        # Spec/input/lint error: keep warm Playwright alive!
                        msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
                        out_box['result'] = {
                            'ok': False,
                            'name': payload.get('name', 'figure'),
                            'error': msg,
                            'errors': [msg],
                            'warnings': [],
                            'outputs': {},
                        }
                    except (Exception, SystemExit) as exc:
                        # Possible Playwright crash (`TargetClosedError`, etc.): tear down cleanly
                        # so the next request gets a freshly started browser.
                        self._teardown_browser()
                        page_err = f' | {self._loi[-1][:200]}' if self._loi else ''
                        msg = f'{type(exc).__name__}: {exc}{page_err}'
                        out_box['result'] = {
                            'ok': False,
                            'name': payload.get('name', 'figure'),
                            'error': msg,
                            'errors': [msg],
                            'warnings': [],
                            'outputs': {},
                        }
                    finally:
                        done_evt.set()
        finally:
            self._teardown_browser()


# ───────────────────────── DaemonServer ─────────────────────────
class DaemonServer:
    """Warm Unix-domain-socket RPC renderer daemon.

    Testable both in-process with an injected `renderer` callable (no Chromium)
    and in production mode with a persistent single-thread Playwright worker.
    """

    def __init__(
        self,
        *,
        socket_path: str | pathlib.Path | None = None,
        idle_timeout: float = DEFAULT_IDLE_TIMEOUT,
        renderer: Callable[[dict], dict] | None = None,
        engine_fn: Callable[[], Any] | None = None,
        warmup: bool = True,
        repo_root: str | pathlib.Path | None = None,
        allowed_out_roots: Sequence[str | pathlib.Path] | None = None,
        conn_timeout: float = 30.0,
    ):
        self._repo_root = pathlib.Path(repo_root).resolve() if repo_root is not None else ROOT.resolve()
        self.socket_path = (
            pathlib.Path(socket_path)
            if socket_path is not None
            else default_socket_path(repo_root=repo_root)
        )
        self.meta_path = meta_path_for(self.socket_path)
        self.idle_timeout = float(idle_timeout)
        self._custom_renderer = renderer
        self._engine_fn = engine_fn
        self._warmup = bool(warmup)
        if allowed_out_roots is not None:
            self._allowed_out_roots: list[pathlib.Path] | None = [
                pathlib.Path(p).expanduser().resolve() for p in allowed_out_roots
            ]
        else:
            env_roots = os.environ.get('VE_DAEMON_ALLOWED_ROOTS', '').strip()
            if env_roots:
                self._allowed_out_roots = [
                    pathlib.Path(p.strip()).expanduser().resolve()
                    for p in env_roots.split(os.pathsep)
                    if p.strip()
                ]
            else:
                self._allowed_out_roots = None
        self._conn_timeout = float(conn_timeout)

        self._stop_evt = threading.Event()
        self._state_lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._conn_sem = threading.Semaphore(MAX_CONCURRENT_CONNS)
        self._client_threads: set[threading.Thread] = set()
        self._client_threads_lock = threading.Lock()

        self._sock: socket.socket | None = None
        self._bound_inode: int | None = None
        self._server_thread: threading.Thread | None = None
        self._started = False
        self._stopped = False

        self._started_mono = 0.0
        self._started_wall = 0.0
        self._last_activity = 0.0
        self._active_requests = 0
        self._renders = 0
        self._custom_reloads = 0
        self._custom_fp: dict[str, int] | None = None
        self._bundle_mtime = _bundle_fingerprint(self._repo_root)[1]

        self._worker: _PlaywrightWorker | None = None
        if self._custom_renderer is None:
            self._worker = _PlaywrightWorker(
                repo_root=self._repo_root,
                engine_fn=self._engine_fn,
                on_bundle_reload=self._on_bundle_reload,
            )

    @property
    def is_running(self) -> bool:
        return self._started and not self._stopped and not self._stop_evt.is_set()

    @property
    def renders(self) -> int:
        with self._state_lock:
            return self._renders

    @property
    def reloads(self) -> int:
        if self._worker is not None:
            return self._worker.reloads
        with self._state_lock:
            return self._custom_reloads

    @property
    def browser_ready(self) -> bool:
        if self._worker is not None:
            return self._worker.browser_ready
        return self.is_running

    @property
    def uptime_s(self) -> float:
        if not self._started_mono:
            return 0.0
        return max(0.0, time.monotonic() - self._started_mono)

    @property
    def idle_s(self) -> float:
        with self._state_lock:
            if not self._last_activity:
                return 0.0
            if self._active_requests > 0:
                return 0.0
            return max(0.0, time.monotonic() - self._last_activity)

    def _on_bundle_reload(self, new_mtime: float) -> None:
        with self._state_lock:
            self._bundle_mtime = new_mtime
        self._write_meta()

    def _write_meta(self) -> None:
        with self._state_lock:
            bundle_mtime = self._worker.bundle_mtime if self._worker is not None else self._bundle_mtime
        started_iso = datetime.datetime.fromtimestamp(
            self._started_wall, tz=datetime.timezone.utc
        ).isoformat(timespec='seconds')
        meta = {
            'pid': os.getpid(),
            'socket': str(self.socket_path),
            'started_at': round(self._started_wall, 6),
            'started_at_iso': started_iso,
            'idle_timeout': self.idle_timeout,
            'protocol_version': PROTOCOL_VERSION,
            'bundle_mtime': bundle_mtime,
        }
        _write_private_json(self.meta_path, meta)

    def _prepare_socket_path(self) -> None:
        sock_bytes = len(str(self.socket_path).encode('utf-8'))
        if sock_bytes > HARD_UNIX_SOCK_BYTES:
            raise ValueError(
                f'Unix socket path is {sock_bytes} bytes (max {HARD_UNIX_SOCK_BYTES}): {self.socket_path}. '
                f'Use default_socket_path() or a shorter path under /tmp.'
            )
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            st = self.socket_path.lstat()
        except FileNotFoundError:
            st = None

        if st is not None:
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISSOCK(st.st_mode):
                raise DaemonError(f'Refusing to overwrite non-socket path: {self.socket_path}')

            # 1. Check if an active daemon already responds to ping
            pong = ping_daemon(socket_path=self.socket_path, timeout=0.5)
            if pong is not None:
                raise DaemonAlreadyRunningError(
                    f'Daemon already running on {self.socket_path} (pid={pong.get("pid")})',
                    pid=pong.get('pid'),
                )

            # 2. Check sibling .meta.json PID liveness
            meta = _read_meta(self.meta_path)
            if meta is not None and isinstance(meta.get('pid'), int):
                alive = _pid_alive(meta['pid'])
                if alive is None:
                    raise DaemonError(f'Existing daemon socket is owned by another user: {self.socket_path}')
                if alive and meta['pid'] != os.getpid():
                    # Brief retry in case sibling daemon is mid-startup
                    time.sleep(0.15)
                    pong = ping_daemon(socket_path=self.socket_path, timeout=0.5)
                    if pong is not None:
                        raise DaemonAlreadyRunningError(
                            f'Daemon already running on {self.socket_path} (pid={pong.get("pid")})',
                            pid=pong.get('pid'),
                        )

            # 3. Socket refuses connections / process dead -> stale socket; unlink safely
            try:
                self.socket_path.unlink(missing_ok=True)
            except OSError as exc:
                raise DaemonError(f'Failed to clean stale socket {self.socket_path}: {exc}') from exc

        # Clean up stale .meta.json if it's a regular file; reject symlink/non-regular file
        try:
            mst = self.meta_path.lstat()
            if stat.S_ISLNK(mst.st_mode) or not stat.S_ISREG(mst.st_mode):
                raise PermissionError(f'Refusing to overwrite non-regular metadata path: {self.meta_path}')
            self.meta_path.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
        except PermissionError:
            raise
        except OSError:
            pass

    def start(self) -> DaemonServer:
        """Bind socket (`0600`), warm Playwright (when enabled), and write `.meta.json` (`0600`)."""
        with self._lifecycle_lock:
            if self._started:
                return self
            sock_bytes = len(str(self.socket_path).encode('utf-8'))
            if sock_bytes > HARD_UNIX_SOCK_BYTES:
                raise ValueError(
                    f'Unix socket path is {sock_bytes} bytes (max {HARD_UNIX_SOCK_BYTES}): {self.socket_path}. '
                    f'Use default_socket_path() or a shorter path under /tmp.'
                )
            with _startup_lock(lock_path_for(self.socket_path)):
                self._prepare_socket_path()

                # Pre-warm Playwright BEFORE accepting connections so clients waiting on `ping`
                # get an immediately warm renderer.
                if self._worker is not None:
                    self._worker.start()
                    if self._warmup:
                        try:
                            self._worker.warmup()
                        except BaseException:
                            self._worker.close()
                            raise
                else:
                    fp, bm = _bundle_fingerprint(self._repo_root)
                    self._custom_fp = fp
                    self._bundle_mtime = bm

                srv_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    old_umask = os.umask(0o177)
                    try:
                        srv_sock.bind(str(self.socket_path))
                    finally:
                        os.umask(old_umask)
                    os.chmod(str(self.socket_path), 0o600)
                    srv_sock.listen(16)
                    srv_sock.setblocking(False)
                    self._bound_inode = self.socket_path.lstat().st_ino
                except BaseException:
                    try:
                        srv_sock.close()
                    except Exception:
                        pass
                    try:
                        st = self.socket_path.lstat()
                        if stat.S_ISSOCK(st.st_mode):
                            self.socket_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    if self._worker is not None:
                        self._worker.close()
                    raise

                now_mono = time.monotonic()
                self._started_mono = now_mono
                self._started_wall = time.time()
                self._last_activity = now_mono
                self._sock = srv_sock
                self._started = True
                self._stopped = False
                self._stop_evt.clear()
                self._write_meta()
                return self

    def start_background(self) -> DaemonServer:
        """Start the daemon and run `serve_forever()` in a background thread."""
        self.start()
        self._server_thread = threading.Thread(
            target=self.serve_forever, name='ve-daemon-srv', daemon=True
        )
        self._server_thread.start()
        return self

    def request_stop(self) -> None:
        """Signal-safe shutdown trigger."""
        self._stop_evt.set()

    def _status_payload(self, *, idle_override: float | None = None) -> dict:
        with self._state_lock:
            renders = self._renders
            active = self._active_requests
            last_act = self._last_activity
            custom_reloads = self._custom_reloads
            custom_bm = self._bundle_mtime
        uptime = max(0.0, time.monotonic() - self._started_mono) if self._started_mono else 0.0
        if idle_override is not None:
            idle = max(0.0, idle_override)
        else:
            idle = 0.0 if (active > 0 or not last_act) else max(0.0, time.monotonic() - last_act)
        reloads = self._worker.reloads if self._worker is not None else custom_reloads
        bundle_mtime = self._worker.bundle_mtime if self._worker is not None else custom_bm
        return {
            'ok': True,
            'running': True,
            'pid': os.getpid(),
            'socket': str(self.socket_path),
            'started_at': round(self._started_wall, 6),
            'uptime_s': round(uptime, 3),
            'idle_s': round(idle, 3),
            'idle_timeout': self.idle_timeout,
            'renders': renders,
            'reloads': reloads,
            'browser_ready': self.browser_ready,
            'protocol_version': PROTOCOL_VERSION,
            'bundle_mtime': bundle_mtime,
        }

    def _dispatch_request(self, msg: Any, *, idle_before: float | None = None) -> tuple[dict, bool]:
        """Process one decoded request dict. Returns `(response_dict, should_stop)`."""
        if not isinstance(msg, dict):
            return {
                'ok': False,
                'error': 'Request must be a JSON object',
                'errors': ['Request must be a JSON object'],
                'code': 'INVALID_REQUEST',
            }, False

        cmd = msg.get('cmd')
        if not isinstance(cmd, str) or cmd not in ALLOWED_COMMANDS:
            return {
                'ok': False,
                'error': f'Unknown command {cmd!r}; allowed: {", ".join(sorted(ALLOWED_COMMANDS))}',
                'errors': [f'Unknown command {cmd!r}'],
                'code': 'UNKNOWN_COMMAND',
            }, False

        if cmd == 'ping':
            return {
                'ok': True,
                'pong': True,
                'pid': os.getpid(),
                'protocol_version': PROTOCOL_VERSION,
                'ready': self.browser_ready,
            }, False

        if cmd == 'status':
            return self._status_payload(idle_override=idle_before), False

        if cmd == 'shutdown':
            return {
                'ok': True,
                'stopping': True,
                'pid': os.getpid(),
            }, True

        # cmd == 'render'
        t0 = time.monotonic()
        try:
            validated = _validate_render_request(msg, allowed_out_roots=self._allowed_out_roots)
        except ValueError as exc:
            return {
                'ok': False,
                'error': str(exc),
                'errors': [str(exc)],
                'warnings': [],
                'outputs': {},
                'code': 'INVALID_PARAMS',
            }, False

        with self._state_lock:
            self._renders += 1

        if self._custom_renderer is not None:
            reloaded = False
            cur_fp, cur_bm = _bundle_fingerprint(self._repo_root)
            if self._custom_fp is not None and cur_fp != self._custom_fp:
                self._custom_fp = cur_fp
                with self._state_lock:
                    self._custom_reloads += 1
                    self._bundle_mtime = cur_bm
                self._write_meta()
                reloaded = True
            try:
                res = self._custom_renderer(validated)
                if not isinstance(res, dict):
                    raise TypeError(f'custom renderer must return dict, got {type(res).__name__}')
                out = dict(res)
                out.setdefault('ok', True)
                out.setdefault('name', validated['name'])
                out.setdefault('errors', [])
                out.setdefault('warnings', [])
                out.setdefault('outputs', {})
                out.setdefault('elapsed_ms', round((time.monotonic() - t0) * 1000.0, 2))
                out.setdefault('warm', True)
                out.setdefault('reloaded', reloaded)
                return out, False
            except Loi as exc:
                msg_text = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
                return {
                    'ok': False,
                    'name': validated['name'],
                    'error': msg_text,
                    'errors': [msg_text],
                    'warnings': [],
                    'outputs': {},
                    'elapsed_ms': round((time.monotonic() - t0) * 1000.0, 2),
                }, False
            except (Exception, SystemExit) as exc:
                msg_text = f'{type(exc).__name__}: {exc}'
                return {
                    'ok': False,
                    'name': validated['name'],
                    'error': msg_text,
                    'errors': [msg_text],
                    'warnings': [],
                    'outputs': {},
                    'elapsed_ms': round((time.monotonic() - t0) * 1000.0, 2),
                }, False

        assert self._worker is not None
        try:
            resp = self._worker.render(validated)
            return resp, False
        except (Exception, SystemExit) as exc:
            msg_text = f'{type(exc).__name__}: {exc}'
            return {
                'ok': False,
                'name': validated['name'],
                'error': msg_text,
                'errors': [msg_text],
                'warnings': [],
                'outputs': {},
                'elapsed_ms': round((time.monotonic() - t0) * 1000.0, 2),
            }, False

    def _handle_client(self, conn: socket.socket) -> None:
        should_stop = False
        try:
            conn.settimeout(self._conn_timeout)
            with self._state_lock:
                now = time.monotonic()
                idle_before = 0.0 if (self._active_requests > 0 or not self._last_activity) else max(0.0, now - self._last_activity)
                self._active_requests += 1
                self._last_activity = now
            try:
                try:
                    msg, framing = recv_frame(conn)
                except PayloadTooLargeError as exc:
                    try:
                        send_frame(
                            conn,
                            {
                                'ok': False,
                                'error': str(exc),
                                'errors': [str(exc)],
                                'code': 'PAYLOAD_TOO_LARGE',
                            },
                            framing=exc.framing,
                        )
                    except OSError:
                        pass
                    return
                except FrameDecodeError as exc:
                    try:
                        send_frame(
                            conn,
                            {
                                'ok': False,
                                'error': str(exc),
                                'errors': [str(exc)],
                                'code': exc.code,
                            },
                            framing=exc.framing,
                        )
                    except OSError:
                        pass
                    return
                except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                    try:
                        send_frame(
                            conn,
                            {
                                'ok': False,
                                'error': f'Invalid JSON: {exc}',
                                'errors': [f'Invalid JSON: {exc}'],
                                'code': 'INVALID_JSON',
                            },
                            framing=getattr(exc, 'framing', 'len'),
                        )
                    except OSError:
                        pass
                    return
                except (EOFError, ValueError) as exc:
                    try:
                        send_frame(
                            conn,
                            {
                                'ok': False,
                                'error': str(exc),
                                'errors': [str(exc)],
                                'code': 'INVALID_FRAME',
                            },
                            framing=getattr(exc, 'framing', 'len'),
                        )
                    except OSError:
                        pass
                    return
                except (TimeoutError, OSError):
                    return

                if msg is None:
                    return

                resp, should_stop = self._dispatch_request(msg, idle_before=idle_before)
                try:
                    send_frame(conn, resp, framing=framing)
                except (OSError, PayloadTooLargeError):
                    pass
            finally:
                with self._state_lock:
                    self._active_requests = max(0, self._active_requests - 1)
                    self._last_activity = time.monotonic()
        finally:
            try:
                conn.close()
            except OSError:
                pass
            self._conn_sem.release()
            cur = threading.current_thread()
            with self._client_threads_lock:
                self._client_threads.discard(cur)
            if should_stop:
                self._stop_evt.set()

    def serve_forever(self) -> None:
        """Accept requests until stopped by `shutdown`, signal, or idle timeout."""
        if not self._started:
            self.start()
        assert self._sock is not None

        poll_s = 0.2
        if self.idle_timeout > 0:
            poll_s = min(0.2, max(0.02, self.idle_timeout / 5.0))

        sel = selectors.DefaultSelector()
        try:
            sel.register(self._sock, selectors.EVENT_READ)
            while not self._stop_evt.is_set():
                try:
                    events = sel.select(timeout=poll_s)
                except InterruptedError:
                    continue
                except (OSError, ValueError):
                    break

                for _key, _mask in events:
                    while not self._stop_evt.is_set():
                        try:
                            conn, _addr = self._sock.accept()
                        except BlockingIOError:
                            break
                        except OSError:
                            break
                        if not self._conn_sem.acquire(blocking=False):
                            try:
                                conn.settimeout(1.0)
                                send_frame(
                                    conn,
                                    {'ok': False, 'error': 'Server busy', 'code': 'BUSY'},
                                    framing='len',
                                )
                            except OSError:
                                pass
                            try:
                                conn.close()
                            except OSError:
                                pass
                            continue
                        t = threading.Thread(
                            target=self._handle_client,
                            args=(conn,),
                            name='ve-daemon-conn',
                            daemon=True,
                        )
                        with self._client_threads_lock:
                            self._client_threads.add(t)
                        t.start()

                if self.idle_timeout > 0:
                    with self._state_lock:
                        is_idle = (
                            self._active_requests == 0
                            and (time.monotonic() - self._last_activity) >= self.idle_timeout
                        )
                    if is_idle:
                        self._stop_evt.set()
                        break
        finally:
            try:
                sel.close()
            except Exception:
                pass
            self._teardown_resources()

    def _cleanup_files(self) -> None:
        was_bound = self._bound_inode is not None
        # Remove socket only if it matches the inode we bound
        if self._bound_inode is not None:
            try:
                st = self.socket_path.lstat()
                if stat.S_ISSOCK(st.st_mode) and st.st_ino == self._bound_inode:
                    self.socket_path.unlink(missing_ok=True)
            except OSError:
                pass
            self._bound_inode = None

        # Remove .meta.json only if it belongs to this daemon instance
        meta = _read_meta(self.meta_path)
        if (
            meta is not None
            and meta.get('pid') == os.getpid()
            and abs(float(meta.get('started_at', -1)) - round(self._started_wall, 6)) < 1e-3
        ):
            try:
                self.meta_path.unlink(missing_ok=True)
            except OSError:
                pass

        # Remove sibling startup .log if we successfully bound and are shutting down cleanly.
        # Keep `.lock` intact so concurrent `flock()` callers serialize on a single inode.
        if was_bound:
            log_p = log_path_for(self.socket_path)
            try:
                st_log = log_p.lstat()
                if stat.S_ISREG(st_log.st_mode):
                    log_p.unlink(missing_ok=True)
            except OSError:
                pass

    def _teardown_resources(self) -> None:
        with self._lifecycle_lock:
            if self._stopped:
                return
            self._stopped = True
            self._stop_evt.set()

            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None

        # Join in-flight client handlers (never joining ourselves)
        cur = threading.current_thread()
        with self._client_threads_lock:
            threads = [t for t in self._client_threads if t is not cur]
        deadline = time.monotonic() + 3.0
        for t in threads:
            rem = max(0.05, deadline - time.monotonic())
            t.join(timeout=rem)

        if self._worker is not None:
            self._worker.close(timeout=10.0)

        self._cleanup_files()

    def stop(self) -> None:
        """Stop the server, close Playwright, join threads, and remove socket + `.meta.json`."""
        self._stop_evt.set()
        cur = threading.current_thread()
        srv_t = self._server_thread
        if srv_t is not None and srv_t is not cur and srv_t.is_alive():
            srv_t.join(timeout=5.0)
        self._teardown_resources()

    def __enter__(self) -> DaemonServer:
        return self.start_background()

    def __exit__(self, *_exc) -> None:
        self.stop()


# ───────────────────────── client API ─────────────────────────
def ping_daemon(
    *,
    socket_path: str | pathlib.Path | None = None,
    timeout: float = 2.0,
) -> dict | None:
    """Ping a running daemon. Returns response dict if alive, else `None`."""
    sock = pathlib.Path(socket_path) if socket_path is not None else default_socket_path()
    if not sock.exists():
        return None
    try:
        resp = send_request(sock, {'cmd': 'ping'}, timeout=timeout)
        if resp.get('ok') and resp.get('pong'):
            return resp
        return None
    except (OSError, DaemonError, ValueError):
        return None


def daemon_status(
    *,
    socket_path: str | pathlib.Path | None = None,
    timeout: float = 2.0,
) -> dict:
    """Query status of the warm renderer daemon."""
    sock = pathlib.Path(socket_path) if socket_path is not None else default_socket_path()
    if sock.exists():
        try:
            resp = send_request(sock, {'cmd': 'status'}, timeout=timeout)
            if resp.get('ok'):
                return {
                    'running': True,
                    'pid': resp.get('pid'),
                    'uptime_s': float(resp.get('uptime_s', 0.0)),
                    'renders': int(resp.get('renders', 0)),
                    'reloads': int(resp.get('reloads', 0)),
                    'idle_s': float(resp.get('idle_s', 0.0)),
                    'idle_timeout': resp.get('idle_timeout'),
                    'browser_ready': bool(resp.get('browser_ready', False)),
                    'protocol_version': resp.get('protocol_version', PROTOCOL_VERSION),
                    'bundle_mtime': resp.get('bundle_mtime'),
                    'socket': str(sock),
                }
        except (OSError, DaemonError, ValueError):
            pass
    return {
        'running': False,
        'pid': None,
        'uptime_s': 0.0,
        'renders': 0,
        'idle_s': 0.0,
        'socket': str(sock),
    }


def start_daemon_background(
    *,
    socket_path: str | pathlib.Path | None = None,
    idle_timeout: float = DEFAULT_IDLE_TIMEOUT,
    wait_ready_s: float = 15.0,
    no_warmup: bool = False,
) -> dict:
    """Spawn a detached `ve_daemon.py serve` process and wait until `ping` succeeds.

    Idempotent: if a healthy daemon is already listening on `socket_path`, returns
    its current `daemon_status()` immediately without spawning a duplicate process.
    """
    sock = pathlib.Path(socket_path) if socket_path is not None else default_socket_path()
    sock_bytes = len(str(sock).encode('utf-8'))
    if sock_bytes > HARD_UNIX_SOCK_BYTES:
        raise ValueError(
            f'Unix socket path is {sock_bytes} bytes (max {HARD_UNIX_SOCK_BYTES}): {sock}'
        )

    if ping_daemon(socket_path=sock, timeout=1.0) is not None:
        return daemon_status(socket_path=sock)

    sock.parent.mkdir(parents=True, exist_ok=True)
    log_path = log_path_for(sock)

    cmd = [
        sys.executable,
        str(pathlib.Path(__file__).resolve()),
        'serve',
        '--socket', str(sock),
        '--idle-timeout', str(idle_timeout),
        '--detach',
        '--log-file', str(log_path),
    ]
    if no_warmup:
        cmd.append('--no-warmup')

    # Double-spawn via `--detach`: intermediate launcher spawns the session-leader
    # daemon and exits immediately so PID 1 adopts & reaps the daemon with zero zombies
    # even when `start_daemon_background()` is called from a long-lived Python process.
    launcher = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=min(10.0, max(5.0, float(wait_ready_s))),
    )
    if launcher.returncode != 0:
        detail = (launcher.stderr or launcher.stdout or '').strip()[-800:]
        raise DaemonError(
            f'Failed to spawn renderer daemon (exit {launcher.returncode})'
            + (f':\n{detail}' if detail else '')
        )
    try:
        daemon_pid = int(launcher.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise DaemonError(f'Daemon launcher did not return a valid PID: {launcher.stdout!r}') from exc

    deadline = time.monotonic() + float(wait_ready_s)
    while time.monotonic() < deadline:
        if ping_daemon(socket_path=sock, timeout=0.5) is not None:
            return daemon_status(socket_path=sock)
        if _pid_alive(daemon_pid) is False:
            # Another concurrent starter may have won the race and already bound the socket
            if ping_daemon(socket_path=sock, timeout=0.5) is not None:
                try:
                    if stat.S_ISREG(log_path.lstat().st_mode):
                        log_path.unlink(missing_ok=True)
                except OSError:
                    pass
                return daemon_status(socket_path=sock)
            detail = ''
            try:
                if stat.S_ISREG(log_path.lstat().st_mode):
                    detail = log_path.read_text(encoding='utf-8', errors='replace').strip()[-800:]
            except OSError:
                pass
            try:
                if stat.S_ISREG(log_path.lstat().st_mode):
                    log_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise DaemonError(
                'Renderer daemon exited early during startup'
                + (f':\n{detail}' if detail else '')
            )
        time.sleep(0.05)

    # Timed out waiting for readiness — terminate spawned process group cleanly
    try:
        os.killpg(daemon_pid, signal.SIGTERM)
    except OSError:
        try:
            os.kill(daemon_pid, signal.SIGTERM)
        except OSError:
            pass
    t_kill = time.monotonic() + 2.0
    while time.monotonic() < t_kill and _pid_alive(daemon_pid) is True:
        time.sleep(0.05)
    if _pid_alive(daemon_pid) is True:
        try:
            os.killpg(daemon_pid, signal.SIGKILL)
        except OSError:
            try:
                os.kill(daemon_pid, signal.SIGKILL)
            except OSError:
                pass
    detail = ''
    try:
        if stat.S_ISREG(log_path.lstat().st_mode):
            detail = log_path.read_text(encoding='utf-8', errors='replace').strip()[-800:]
    except OSError:
        pass
    try:
        if stat.S_ISREG(log_path.lstat().st_mode):
            log_path.unlink(missing_ok=True)
    except OSError:
        pass
    raise TimeoutError(
        f'Timed out after {wait_ready_s:.1f}s waiting for renderer daemon on {sock}'
        + (f':\n{detail}' if detail else '')
    )


def stop_daemon(
    *,
    socket_path: str | pathlib.Path | None = None,
    timeout: float = 5.0,
) -> bool:
    """Stop a running daemon cleanly and wait until socket + PID files are removed.

    Returns `True` if a running daemon was stopped, `False` if no daemon was running.
    """
    sock = pathlib.Path(socket_path) if socket_path is not None else default_socket_path()
    meta_path = meta_path_for(sock)
    log_path = log_path_for(sock)
    meta = _read_meta(meta_path)
    pid = meta.get('pid') if (meta and isinstance(meta.get('pid'), int)) else None

    stopped = False
    if sock.exists():
        try:
            resp = send_request(sock, {'cmd': 'shutdown'}, timeout=min(float(timeout), 2.0))
            if resp.get('ok'):
                stopped = True
                if isinstance(resp.get('pid'), int):
                    pid = resp['pid']
        except (OSError, DaemonError, ValueError):
            pass

    is_self = pid == os.getpid()

    if stopped:
        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            sock_gone = not sock.exists()
            meta_gone = not meta_path.exists()
            pid_gone = True if (pid is None or is_self) else (_pid_alive(pid) is False)
            if sock_gone and meta_gone and pid_gone:
                break
            time.sleep(0.05)

    # Fallback SIGTERM if an external daemon process is still alive AND verified to be ve_daemon
    pid_reused = False
    if pid is not None and not is_self and _pid_alive(pid) is True:
        if _is_ve_daemon_pid(pid):
            stopped = True
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            deadline = time.monotonic() + max(1.0, float(timeout) / 2.0)
            while time.monotonic() < deadline:
                if _pid_alive(pid) is False:
                    break
                time.sleep(0.05)
            if _pid_alive(pid) is True and _is_ve_daemon_pid(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
                time.sleep(0.05)
        else:
            # PID in stale .meta.json was reused by an unrelated process; do not signal it.
            pid_reused = True

    # Clean up any lingering stale socket/meta/log files once process is gone (or PID was reused)
    if pid is None or is_self or pid_reused or _pid_alive(pid) is False:
        try:
            if sock.exists() and stat.S_ISSOCK(sock.lstat().st_mode):
                sock.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            if meta_path.exists() and stat.S_ISREG(meta_path.lstat().st_mode):
                meta_path.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            if log_path.exists() and stat.S_ISREG(log_path.lstat().st_mode):
                log_path.unlink(missing_ok=True)
        except OSError:
            pass

    return stopped


def _resolve_client_palette(palette, spec_parent: pathlib.Path | None):
    if not isinstance(palette, str):
        return palette
    s = palette.strip()
    if not s or s in VS.PALETTES:
        return s
    p = pathlib.Path(s)
    if p.is_file():
        return str(p.resolve())
    if spec_parent is not None:
        rel = spec_parent / s
        if rel.is_file():
            return str(rel.resolve())
    return s


def render_via_daemon(
    spec_path_or_dict: str | pathlib.Path | dict,
    *,
    out_dir: str | pathlib.Path | None = None,
    name: str | None = None,
    style: str | None = None,
    palette: str | dict | None = None,
    scale: float | None = None,
    svg_only: bool = False,
    strict: bool = False,
    pdf: bool | str | pathlib.Path = False,
    auto_start: bool = True,
    socket_path: str | pathlib.Path | None = None,
    idle_timeout: float = DEFAULT_IDLE_TIMEOUT,
    timeout: float = 60.0,
    target: str | None = None,
    col: int | None = None,
    lang: str | None = None,
    libs: Sequence[str | pathlib.Path] | None = None,
    standalone: bool = False,
    transparent: bool = False,
    frameless: bool = False,
    source: str | pathlib.Path | None = None,
    page: bool | str | pathlib.Path | None = None,
    title: str | None = None,
    caption: str | None = None,
    include_svg: bool | None = None,
    dry_run: bool = False,
    animate: str | bool | None = None,
    aws_check: bool = False,
) -> dict:
    """Render a diagram spec via the warm renderer daemon (auto-starting it if needed)."""
    sock = pathlib.Path(socket_path) if socket_path is not None else default_socket_path()

    req: dict[str, Any] = {'cmd': 'render'}
    spec_parent: pathlib.Path | None = None
    if isinstance(spec_path_or_dict, (str, pathlib.Path)):
        sp = pathlib.Path(spec_path_or_dict).resolve()
        spec_parent = sp.parent
        req['spec_path'] = str(sp)
        eff_out = pathlib.Path(out_dir).resolve() if out_dir is not None else sp.parent
        req['out_dir'] = str(eff_out)
        if name is not None:
            req['name'] = name
        else:
            req['name'] = f'{sp.stem}-{lang}' if lang else sp.stem
    elif isinstance(spec_path_or_dict, dict):
        req['spec'] = spec_path_or_dict
        req['out_dir'] = str(pathlib.Path(out_dir).resolve()) if out_dir is not None else None
        req['name'] = name if name is not None else 'figure'
    else:
        raise TypeError(
            f'spec_path_or_dict must be a path or dict, got {type(spec_path_or_dict).__name__}'
        )

    if style is not None:
        req['style'] = style
    if palette is not None:
        req['palette'] = _resolve_client_palette(palette, spec_parent)
    if scale is not None:
        req['scale'] = float(scale)
    if svg_only:
        req['svg_only'] = True
    if strict:
        req['strict'] = True
    if isinstance(pdf, pathlib.Path):
        req['pdf'] = str(pdf.resolve())
    elif isinstance(pdf, str):
        req['pdf'] = str(pathlib.Path(pdf).resolve())
    elif pdf:
        req['pdf'] = True
    if isinstance(page, pathlib.Path):
        req['page'] = str(page.resolve())
    elif isinstance(page, str):
        req['page'] = str(pathlib.Path(page).resolve())
    elif page is True:
        req['page'] = True
    if title is not None:
        req['title'] = title
    if caption is not None:
        req['caption'] = caption
    if target is not None:
        req['target'] = target
    if col is not None:
        req['col'] = int(col)
    if lang is not None:
        req['lang'] = lang
    if libs is not None:
        req['libs'] = [str(pathlib.Path(x).resolve()) for x in libs]
    if standalone:
        req['standalone'] = True
    if transparent:
        req['transparent'] = True
    if frameless:
        req['frameless'] = True
    if source is not None:
        req['source'] = str(pathlib.Path(source).resolve())
    if include_svg is not None:
        req['include_svg'] = bool(include_svg)
    if dry_run:
        req['dry_run'] = True
    if animate is not None:
        req['animate'] = animate
    if aws_check:
        req['aws_check'] = True

    try:
        return send_request(sock, req, timeout=timeout)
    except OSError as first_exc:
        if not auto_start:
            raise DaemonNotRunningError(
                f'Renderer daemon is not running at {sock} ({first_exc})'
            ) from first_exc

    start_daemon_background(
        socket_path=sock,
        idle_timeout=idle_timeout,
        wait_ready_s=min(max(15.0, float(timeout)), 60.0),
    )
    return send_request(sock, req, timeout=timeout)


# ───────────────────────── CLI entrypoint ─────────────────────────
def _run_serve(args: argparse.Namespace) -> int:
    if getattr(args, 'detach', False):
        sock = pathlib.Path(args.socket) if args.socket else default_socket_path()
        sock.parent.mkdir(parents=True, exist_ok=True)
        log_path = pathlib.Path(args.log_file) if args.log_file else log_path_for(sock)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        child_cmd = [
            sys.executable,
            str(pathlib.Path(__file__).resolve()),
            'serve',
            '--socket', str(sock),
            '--idle-timeout', str(args.idle_timeout),
        ]
        if args.no_warmup:
            child_cmd.append('--no-warmup')
        log_fd = _open_private_log(log_path)
        try:
            proc = subprocess.Popen(
                child_cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log_fd,
                start_new_session=True,
                close_fds=True,
            )
        finally:
            os.close(log_fd)
        print(proc.pid)
        return 0

    srv = DaemonServer(
        socket_path=args.socket,
        idle_timeout=args.idle_timeout,
        warmup=not args.no_warmup,
    )

    def _on_signal(_signum, _frame):
        srv.request_stop()

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    try:
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, _on_signal)
            signal.signal(signal.SIGTERM, _on_signal)
        srv.start()
        srv.serve_forever()
    except DaemonAlreadyRunningError as exc:
        print(f'✗ {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='ve_daemon.py',
        description='Manage the warm Playwright Excalidraw renderer daemon.',
    )
    sub = parser.add_subparsers(dest='action', required=True)

    p_serve = sub.add_parser('serve', help='Run the renderer daemon in the foreground.')
    p_serve.add_argument('--socket', default=None, help='Unix domain socket path.')
    p_serve.add_argument(
        '--idle-timeout', type=float, default=DEFAULT_IDLE_TIMEOUT,
        help='Auto-shutdown after N idle seconds (0 disables).',
    )
    p_serve.add_argument(
        '--no-warmup', action='store_true',
        help='Defer Playwright Chromium startup until the first render request.',
    )
    p_serve.add_argument(
        '--detach', action='store_true',
        help=argparse.SUPPRESS,
    )
    p_serve.add_argument(
        '--log-file', default=None,
        help=argparse.SUPPRESS,
    )

    p_start = sub.add_parser('start', help='Start the renderer daemon in the background.')
    p_start.add_argument('--socket', default=None, help='Unix domain socket path.')
    p_start.add_argument(
        '--idle-timeout', type=float, default=DEFAULT_IDLE_TIMEOUT,
        help='Auto-shutdown after N idle seconds.',
    )
    p_start.add_argument(
        '--wait', type=float, default=15.0,
        help='Seconds to wait for daemon readiness.',
    )
    p_start.add_argument('--no-warmup', action='store_true', help='Defer Chromium launch.')
    p_start.add_argument('--json', action='store_true', dest='as_json', help='Print JSON output.')

    p_stop = sub.add_parser('stop', help='Stop the running renderer daemon.')
    p_stop.add_argument('--socket', default=None, help='Unix domain socket path.')
    p_stop.add_argument('--timeout', type=float, default=5.0, help='Shutdown wait timeout.')
    p_stop.add_argument('--json', action='store_true', dest='as_json', help='Print JSON output.')

    p_status = sub.add_parser('status', help='Show daemon status.')
    p_status.add_argument('--socket', default=None, help='Unix domain socket path.')
    p_status.add_argument('--json', action='store_true', dest='as_json', help='Print JSON output.')

    args = parser.parse_args(argv)

    if args.action == 'serve':
        return _run_serve(args)

    if args.action == 'start':
        try:
            st = start_daemon_background(
                socket_path=args.socket,
                idle_timeout=args.idle_timeout,
                wait_ready_s=args.wait,
                no_warmup=args.no_warmup,
            )
        except Exception as exc:
            if args.as_json:
                print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
            else:
                print(f'✗ failed to start daemon: {exc}', file=sys.stderr)
            return 1
        if args.as_json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            print(f"✓ daemon running (pid={st['pid']}, socket={st['socket']})")
        return 0

    if args.action == 'stop':
        stopped = stop_daemon(socket_path=args.socket, timeout=args.timeout)
        sock = str(pathlib.Path(args.socket) if args.socket else default_socket_path())
        if args.as_json:
            print(json.dumps({'stopped': stopped, 'socket': sock}, ensure_ascii=False, indent=2))
        elif stopped:
            print(f'✓ daemon stopped ({sock})')
        else:
            print(f'• daemon was not running ({sock})')
        return 0

    if args.action == 'status':
        st = daemon_status(socket_path=args.socket)
        if args.as_json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        elif st['running']:
            print(
                f"✓ daemon running: pid={st['pid']} · uptime={st['uptime_s']:.1f}s · "
                f"renders={st['renders']} · idle={st['idle_s']:.1f}s · socket={st['socket']}"
            )
        else:
            print(f"• daemon stopped (socket={st['socket']})")
        return 0 if st['running'] else 1

    return 1


if __name__ == '__main__':
    sys.exit(main())
