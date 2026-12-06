"""Shared filesystem confinement, symlink-safe path validation, and atomic I/O helpers.

Pure Python 3.11+ stdlib only (zero external dependencies).

Provides:
  - `os_root_symlink_aliases()` / `is_exempt_os_alias()` — safe OS root prefix alias handling
    (e.g. macOS `/tmp -> /private/tmp`, `/var -> /private/var`, `/etc -> /private/etc`)
  - `validate_no_symlink_path()` — lexical normalization BEFORE prefix `os.lstat()` walk,
    closing the `<nonexistent>/../<symlink>/<child>` bypass and `<symlink>/../<sibling>` bypass
  - `resolve_confined_path()` — confined relative/absolute resolution against `base_dir` & `root_dir`
  - `is_sensitive_home_path()` / `is_blocked_default_out_dir()` — blocks credential dirs,
    shell profiles, system dirs, and direct `$HOME` root as output/scan root
  - `open_readonly_nofollow()` — `O_NOFOLLOW` bounded read rejecting symlinks and non-regular files
  - `atomic_write_bytes_nofollow()` / `atomic_write_text_nofollow()` — symlink-safe atomic writes
"""
from __future__ import annotations

import errno
import functools
import os
import pathlib
import re
import stat
import tempfile

_SENSITIVE_HOME_RELPATHS: tuple[str, ...] = (
    '.ssh',
    '.aws',
    '.kube',
    '.gnupg',
    '.config/gcloud',
    '.docker',
    '.azure',
    '.npmrc',
    '.pypirc',
    '.netrc',
    '.bashrc',
    '.zshrc',
    '.profile',
    '.bash_profile',
    '.zprofile',
    '.zshenv',
    '.bash_login',
)

_SYSTEM_BLOCKED_DIRS: tuple[pathlib.Path, ...] = tuple(
    pathlib.Path(p) for p in (
        '/etc',
        '/private/etc',
        '/usr',
        '/bin',
        '/sbin',
        '/System',
        '/Library',
        '/proc',
        '/sys',
        '/dev',
        '/boot',
        '/root',
    )
)

_VAR_BLOCKED_DIRS: tuple[pathlib.Path, ...] = (
    pathlib.Path('/var'),
    pathlib.Path('/private/var'),
)

_WIN_SYSTEM_RE = re.compile(
    r'^[A-Za-z]:[\\/](?:windows|program files(?: \(x86\))?|programdata|system volume information)(?:[\\/]|$)',
    re.I,
)


def _validate_raw_path_str(raw_path: str | os.PathLike[str], *, label: str = 'path') -> str:
    """Validate that `raw_path` is a non-empty string/PathLike free of NUL and control characters."""
    if not isinstance(raw_path, (str, os.PathLike)):
        raise ValueError(f'{label} must be a non-empty string or PathLike')
    raw_str = os.fspath(raw_path)
    if not isinstance(raw_str, str):
        raise ValueError(f'{label} must be a string path, not {type(raw_str).__name__}')
    if '\x00' in raw_str:
        raise ValueError(f'{label} contains NUL byte')
    if not raw_str.strip():
        raise ValueError(f'{label} must be a non-empty path')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_str):
        raise ValueError(f'{label} contains control characters')
    return raw_str


@functools.lru_cache(maxsize=1)
def os_root_symlink_aliases() -> tuple[pathlib.Path, ...]:
    """Return real OS root-level symlink aliases verified via `os.lstat()` (computed once).

    On macOS this typically yields `(/tmp, /var, /etc)` because `/tmp -> private/tmp`,
    `/var -> private/var`, and `/etc -> private/etc` are OS-managed root symlinks.
    On Windows or POSIX systems where these are regular directories, only actual root-level
    symlinks are returned.
    """
    if os.name == 'nt':
        return ()

    candidates: list[pathlib.Path] = [
        pathlib.Path('/tmp'),
        pathlib.Path('/var'),
        pathlib.Path('/etc'),
    ]
    probe_bases: list[str] = [tempfile.gettempdir()]
    try:
        probe_bases.append(os.getcwd())
    except OSError:
        pass
    try:
        probe_bases.append(str(pathlib.Path.home()))
    except (RuntimeError, OSError):
        pass

    for base in probe_bases:
        p = pathlib.Path(os.path.abspath(base))
        for anc in p.parents:
            if len(anc.parts) == 2 and anc.parts[0] == '/' and anc not in candidates:
                candidates.append(anc)

    verified: list[pathlib.Path] = []
    for cand in candidates:
        try:
            st = os.lstat(cand)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode):
            verified.append(cand)
    return tuple(verified)


def is_exempt_os_alias(cur: pathlib.Path, *, is_leaf: bool) -> bool:
    """Return True ONLY when `cur` is a non-leaf OS root symlink prefix alias.

    Never exempts user-created symlinks and never exempts leaf symlinks.
    """
    if is_leaf:
        return False
    return pathlib.Path(cur) in os_root_symlink_aliases()


def _walk_abs_no_symlinks(abs_path: pathlib.Path, *, label: str) -> None:
    """Walk every prefix of a lexically normalized absolute path with `os.lstat()`."""
    parts = abs_path.parts
    if not parts:
        return
    cur = pathlib.Path(parts[0])
    last_idx = len(parts) - 1
    for idx in range(1, len(parts)):
        part = parts[idx]
        if part in ('', '.'):
            continue
        cur = cur / part
        is_leaf = idx == last_idx
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            break
        except OSError as exc:
            raise ValueError(f'Unsafe {label} component ({cur}): {exc}') from exc
        if stat.S_ISLNK(st.st_mode) and not is_exempt_os_alias(cur, is_leaf=is_leaf):
            raise ValueError(f'Refusing to traverse symlink in {label}: {cur}')


def _walk_raw_prefixes_no_symlinks(raw_abs: pathlib.Path, *, label: str) -> None:
    """Walk prefixes of an uncollapsed path containing `..` to catch `<symlink>/../<sibling>`."""
    parts = raw_abs.parts
    if not parts:
        return
    cur = pathlib.Path(parts[0])
    last_idx = len(parts) - 1
    for idx in range(1, len(parts)):
        part = parts[idx]
        if part in ('', '.'):
            continue
        if part == '..':
            cur = cur.parent
            continue
        cur = cur / part
        is_leaf = idx == last_idx
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            break
        except OSError as exc:
            raise ValueError(f'Unsafe {label} component ({cur}): {exc}') from exc
        if stat.S_ISLNK(st.st_mode) and not is_exempt_os_alias(cur, is_leaf=is_leaf):
            raise ValueError(f'Refusing to traverse symlink in {label}: {cur}')


def validate_no_symlink_path(
    raw_path: str | os.PathLike[str],
    *,
    root_dir: str | os.PathLike[str] | None = None,
    base_dir: str | os.PathLike[str] | None = None,
    label: str = 'path',
) -> pathlib.Path:
    """Validate that `raw_path` traverses no symlinks and optionally stays within `root_dir`.

    Lexically collapses `..` via `os.path.abspath()` BEFORE walking every prefix with
    `os.lstat()`, closing the `<nonexistent>/../<symlink>/<child>` bypass, and also
    walks raw prefixes when `..` is present to catch `<symlink>/../<sibling>`.
    """
    raw_str = _validate_raw_path_str(raw_path, label=label)
    raw_p = pathlib.Path(raw_str)
    if not raw_p.is_absolute() and base_dir is not None:
        base_str = _validate_raw_path_str(base_dir, label=f'{label} base_dir')
        joined = pathlib.Path(base_str) / raw_p
    else:
        joined = raw_p

    # CRITICAL FIX: collapse `<nonexistent>/..` lexically FIRST, then lstat every prefix.
    norm_abs = pathlib.Path(os.path.abspath(str(joined)))
    _walk_abs_no_symlinks(norm_abs, label=label)

    # Defense-in-depth: also reject `<existing_symlink>/../<sibling>` before lexical collapse.
    if '..' in joined.parts:
        raw_abs = joined if joined.is_absolute() else (pathlib.Path(os.path.abspath(os.getcwd())) / joined)
        _walk_raw_prefixes_no_symlinks(raw_abs, label=label)

    resolved = norm_abs.resolve()

    if root_dir is not None:
        root_str = _validate_raw_path_str(root_dir, label=f'{label} root_dir')
        root_res = pathlib.Path(os.path.abspath(root_str)).resolve()
        if not resolved.is_relative_to(root_res):
            raise ValueError(f'{label} escapes allowed root {root_res}: {raw_path}')

    return resolved


def resolve_confined_path(
    raw_path: str | os.PathLike[str],
    *,
    base_dir: pathlib.Path | str | os.PathLike[str],
    root_dir: pathlib.Path | str | os.PathLike[str] | None = None,
    allow_absolute_without_root: bool = True,
    label: str = 'path',
) -> pathlib.Path:
    """Resolve `raw_path` relative to `base_dir` with symlink protection and optional `root_dir` confinement.

    When `root_dir` is provided, absolute paths are rejected unless they resolve cleanly inside
    `root_dir` without traversing symlinks, and relative paths are normalized against `base_dir`
    and verified to remain inside `root_dir.resolve()`.
    """
    raw_str = _validate_raw_path_str(raw_path, label=label)
    base_str = _validate_raw_path_str(base_dir, label=f'{label} base_dir')
    cand = pathlib.Path(raw_str)

    if root_dir is not None:
        if cand.is_absolute():
            return validate_no_symlink_path(cand, root_dir=root_dir, base_dir=None, label=label)
        return validate_no_symlink_path(cand, root_dir=root_dir, base_dir=base_str, label=label)

    if cand.is_absolute() and not allow_absolute_without_root:
        raise ValueError(f'Absolute {label} is not allowed without root_dir: {raw_path}')
    return validate_no_symlink_path(cand, root_dir=None, base_dir=base_str, label=label)


def _path_forms(path: pathlib.Path | str | os.PathLike[str]) -> tuple[pathlib.Path, ...]:
    """Return deduplicated `(abs_path, resolved_path)` forms for robust prefix comparisons."""
    raw = pathlib.Path(os.path.abspath(str(path)))
    forms = [raw]
    try:
        res = raw.resolve()
        if res not in forms:
            forms.append(res)
    except OSError:
        pass
    return tuple(forms)


def _is_fs_root(p: pathlib.Path) -> bool:
    if p == pathlib.Path('/'):
        return True
    return bool(p.drive and p == pathlib.Path(p.anchor))


def _home_forms() -> tuple[pathlib.Path, ...]:
    try:
        home_raw = pathlib.Path.home()
    except (RuntimeError, OSError):
        return ()
    return _path_forms(home_raw)


def _sensitive_home_targets(home_forms: tuple[pathlib.Path, ...]) -> list[pathlib.Path]:
    targets: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()
    for hf in home_forms:
        for rel in _SENSITIVE_HOME_RELPATHS:
            cand = hf / rel
            for form in (cand,):
                if form not in seen:
                    seen.add(form)
                    targets.append(form)
            try:
                res = cand.resolve()
                if res not in seen:
                    seen.add(res)
                    targets.append(res)
            except OSError:
                pass
    return targets


def is_sensitive_home_path(resolved: pathlib.Path | str | os.PathLike[str]) -> bool:
    """Return True if `resolved` points to a credential/key path, shell profile, system dir, or `$HOME` root."""
    raw_str = os.fspath(resolved)
    if isinstance(raw_str, str) and _WIN_SYSTEM_RE.match(raw_str.strip()):
        return True

    forms = _path_forms(resolved)
    for p in forms:
        if _is_fs_root(p):
            return True

    # System directories (check both raw and resolved forms, e.g. `/etc` and `/private/etc`)
    sys_targets: list[pathlib.Path] = []
    for sd in _SYSTEM_BLOCKED_DIRS:
        sys_targets.append(sd)
        try:
            sd_res = sd.resolve()
            if sd_res not in sys_targets:
                sys_targets.append(sd_res)
        except OSError:
            pass

    for p in forms:
        for sd in sys_targets:
            if p == sd or p.is_relative_to(sd):
                return True

    home_forms = _home_forms()
    if home_forms:
        for p in forms:
            if p in home_forms:
                return True
        sec_targets = _sensitive_home_targets(home_forms)
        for p in forms:
            for sec in sec_targets:
                if p == sec or p.is_relative_to(sec):
                    return True

    return False


def is_blocked_default_out_dir(resolved: pathlib.Path | str | os.PathLike[str]) -> bool:
    """Return True if `resolved` is unsafe as a default output directory or repository scan root.

    Blocks everything matched by `is_sensitive_home_path()`, plus ancestors of `$HOME` or
    credential directories (e.g. `/Users`, `$HOME/.config`), and `/var` outside the OS temp dir.
    """
    if is_sensitive_home_path(resolved):
        return True

    forms = _path_forms(resolved)

    # Block `/var` and `/private/var` except inside the user's OS temp dir (e.g. macOS `/private/var/folders/.../T`)
    temp_root = pathlib.Path(tempfile.gettempdir()).resolve()
    in_system_temp = (
        temp_root not in _VAR_BLOCKED_DIRS
        and any(p == temp_root or p.is_relative_to(temp_root) for p in forms)
    )
    if not in_system_temp:
        for p in forms:
            for vd in _VAR_BLOCKED_DIRS:
                if p == vd or p.is_relative_to(vd):
                    return True

    # Block `$HOME` itself, ancestors of `$HOME`, and ancestors of sensitive home paths (e.g. `$HOME/.config`)
    home_forms = _home_forms()
    if home_forms:
        for p in forms:
            for hf in home_forms:
                if p == hf or hf.is_relative_to(p):
                    return True
        sec_targets = _sensitive_home_targets(home_forms)
        for p in forms:
            for sec in sec_targets:
                if sec.is_relative_to(p):
                    return True

    return False


def open_readonly_nofollow(
    path: pathlib.Path | str | os.PathLike[str],
    *,
    max_bytes: int | None = None,
) -> bytes:
    """Read a regular file without following a leaf symlink (`O_NOFOLLOW`), with optional size cap."""
    raw_str = _validate_raw_path_str(path, label='file path')
    if max_bytes is not None and max_bytes < 0:
        raise ValueError(f'max_bytes must be non-negative, got {max_bytes}')

    o_nofollow = getattr(os, 'O_NOFOLLOW', 0)
    if o_nofollow == 0:
        st_pre = os.lstat(raw_str)
        if stat.S_ISLNK(st_pre.st_mode):
            raise ValueError(f'Refusing to follow symlink: {path}')

    flags = os.O_RDONLY | o_nofollow | getattr(os, 'O_BINARY', 0)
    try:
        fd = os.open(raw_str, flags)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, getattr(errno, 'EMLINK', -1)):
            raise ValueError(f'Refusing to follow symlink: {path}') from exc
        raise

    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f'Refusing to read non-regular file: {path}')

        if max_bytes is not None:
            if st.st_size > max_bytes:
                raise ValueError(f'File exceeds maximum allowed size of {max_bytes} bytes: {path}')
            chunks: list[bytes] = []
            total = 0
            limit = max_bytes + 1
            while total < limit:
                chunk = os.read(fd, min(65536, limit - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            if total > max_bytes:
                raise ValueError(f'File exceeds maximum allowed size of {max_bytes} bytes: {path}')
            return b''.join(chunks)

        chunks_all: list[bytes] = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks_all.append(chunk)
        return b''.join(chunks_all)
    finally:
        os.close(fd)


def _assert_target_not_symlink(target: pathlib.Path, *, label: str = 'output file') -> None:
    """Verify via `os.lstat()` and `O_NOFOLLOW` that an existing destination is a regular non-symlink file."""
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ValueError(f'Unsafe {label} ({target}): {exc}') from exc

    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f'Refusing to overwrite symlink {label}: {target}')
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f'Refusing to overwrite non-regular {label}: {target}')

    o_nofollow = getattr(os, 'O_NOFOLLOW', 0)
    if o_nofollow:
        try:
            fd_chk = os.open(str(target), os.O_RDONLY | o_nofollow)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, getattr(errno, 'EMLINK', -1)):
                raise ValueError(f'Refusing to overwrite symlink {label}: {target}') from exc
            if exc.errno != errno.ENOENT:
                raise ValueError(f'Unsafe {label} ({target}): {exc}') from exc
        else:
            os.close(fd_chk)


def atomic_write_bytes_nofollow(
    path: pathlib.Path | str | os.PathLike[str],
    data: bytes,
    *,
    mode: int | None = None,
) -> None:
    """Atomically write bytes to `path` via `mkstemp(dir=parent)` + `os.replace()`, refusing symlinks."""
    resolved_target = validate_no_symlink_path(path, label='output file')
    _assert_target_not_symlink(resolved_target)

    parent = resolved_target.parent
    fd, tmp_name = tempfile.mkstemp(dir=str(parent), prefix='.ve-tmp-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
            fh.flush()
        if mode is not None:
            os.chmod(tmp_name, mode)
        _assert_target_not_symlink(resolved_target)
        os.replace(tmp_name, str(resolved_target))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_text_nofollow(
    path: pathlib.Path | str | os.PathLike[str],
    text: str,
    *,
    encoding: str = 'utf-8',
    mode: int | None = None,
) -> None:
    """Atomically write text to `path` without following symlinks."""
    atomic_write_bytes_nofollow(path, text.encode(encoding), mode=mode)


__all__ = [
    'os_root_symlink_aliases',
    'is_exempt_os_alias',
    'validate_no_symlink_path',
    'resolve_confined_path',
    'is_sensitive_home_path',
    'is_blocked_default_out_dir',
    'open_readonly_nofollow',
    'atomic_write_bytes_nofollow',
    'atomic_write_text_nofollow',
]
