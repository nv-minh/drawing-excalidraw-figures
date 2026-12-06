"""PR Architecture Diff Bot & Docs Drift Gate (`scripts/ve_pr_bot.py`).

Automates two CI workflows using 100% Python 3 stdlib + existing repo modules
(`ve_diff`, `ve_sync_md`, `ve_importers`, `ve_core`, `ve_render`, `ve_schema`):

  1. **PR Architecture Diff Bot (`--mode pr-diff`)**:
     - Discovers changed architecture/schema/infra files between two git refs
       (`*.sql`, `docker-compose*.yml|yaml`, `compose*.yml|yaml`, Kubernetes YAML
       manifests, `.github/workflows/*.yml|yaml`, `*.prisma`, `openapi*/swagger*`,
       `*.tf`, `*.ve.json`, `diagrams/*.json`, plus optional `--patterns`).
     - Handles Added (`A`), Modified (`M`), Deleted (`D`), and Renamed (`R`) files,
       producing schema-valid Excalidraw diff specs via `ve_diff`.
     - Optionally renders all diff diagrams in a single warm Playwright session
       (or injectable `renderer`) into `<out_dir>/<safe_slug>-diff-{light,dark}.png` + `.svg`.
     - Formats an idempotent, sticky (`<!-- ve-pr-diff-bot -->`) GitHub PR comment
       with strict HTML/Markdown/URL escaping to prevent comment injection.

  2. **Docs Diagram Drift Gate (`--mode docs-check`)**:
     - Wraps `ve_sync_md.sync_markdown_files(..., check=True)` to verify that embedded
       Excalidraw/Mermaid blocks in Markdown docs are up-to-date, emitting GitHub Actions
       annotations and exiting 1 on drift.

  3. **Combined Mode (`--mode both`)**:
     - Runs both PR diff generation and the docs drift gate in a single pass.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import errno
import glob
import html as _html
import json
import os
import pathlib
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from typing import Any, Callable, Sequence
from urllib.parse import quote as _url_quote, urlsplit as _urlsplit, urlunsplit as _urlunsplit

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_core as _vc  # noqa: E402
from ve_core import COT, GOC_WEB, Loi, RenderContext  # noqa: E402
import ve_diff as VD  # noqa: E402
import ve_importers as VI  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_sync_md as VSM  # noqa: E402


# ═══════════════════════════ CONSTANTS & RE-EXPORTS ═══════════════════════════

STICKY_MARKER = '<!-- ve-pr-diff-bot -->'
DEFAULT_OUT_DIR = '.ve-pr-diffs'
DEFAULT_MAX_FILES = 10
MAX_PR_COMMENT_CHARS = 60_000

_K8S_DIRS = frozenset({'k8s', 'deploy', 'manifests'})
_YAML_EXTS = frozenset({'.yml', '.yaml'})
_OPENAPI_EXTS = frozenset({'.json', '.yml', '.yaml'})
_K8S_APIVERSION_RE = re.compile(r'(?m)^\s*apiVersion\s*:')
_K8S_KIND_RE = re.compile(r'(?m)^\s*kind\s*:')

_SAFE_URL_SCHEMES = frozenset({'http', 'https'})
_ALLOWED_MODES = ('pr-diff', 'docs-check', 'both')

# Reuse hardened git validation helpers from `ve_diff`
_validate_git_ref = VD._validate_git_ref
_validate_git_path = VD._validate_git_path


# ═══════════════════════════ DATA MODELS ═══════════════════════════

@dataclass
class ChangedArchFile:
    """One changed architecture/schema/infra file discovered between two git refs."""
    path: str
    status: str  # 'A' | 'M' | 'D' | 'R'
    fmt: str     # 'sql' | 'compose' | 'k8s' | 'gha' | 'prisma' | 'openapi' | 'terraform' | 'spec' | 'mermaid' | 'auto'
    old_path: str | None = None
    similarity: int | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            'path': self.path,
            'status': self.status,
            'format': self.fmt,
        }
        if self.old_path is not None:
            d['oldPath'] = self.old_path
        if self.similarity is not None:
            d['similarity'] = self.similarity
        return d


@dataclass
class PrFileDiff:
    """Diff & optional render outputs for one changed architecture file."""
    path: str
    status: str
    fmt: str
    slug: str
    old_path: str | None = None
    summary: VD.DiffSummary | None = None
    spec: dict[str, Any] | None = None
    spec_path: pathlib.Path | None = None
    light_png: pathlib.Path | None = None
    dark_png: pathlib.Path | None = None
    svg_path: pathlib.Path | None = None
    excalidraw_path: pathlib.Path | None = None
    error: str | None = None
    render_errors: list[str] = field(default_factory=list)
    render_warnings: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.summary is not None and self.summary.has_changes)

    def to_dict(self) -> dict[str, Any]:
        outputs: dict[str, str] = {}
        if self.spec_path is not None:
            outputs['spec'] = str(self.spec_path)
        if self.svg_path is not None:
            outputs['svg'] = str(self.svg_path)
        if self.light_png is not None:
            outputs['lightPng'] = str(self.light_png)
        if self.dark_png is not None:
            outputs['darkPng'] = str(self.dark_png)
        if self.excalidraw_path is not None:
            outputs['excalidraw'] = str(self.excalidraw_path)
        d: dict[str, Any] = {
            'path': self.path,
            'status': self.status,
            'format': self.fmt,
            'slug': self.slug,
            'hasChanges': self.has_changes,
            'summary': self.summary.to_dict() if self.summary is not None else None,
            'outputs': outputs,
            'error': self.error,
            'renderErrors': list(self.render_errors),
            'renderWarnings': list(self.render_warnings),
        }
        if self.old_path is not None:
            d['oldPath'] = self.old_path
        return d


@dataclass
class PrBotReport:
    """Aggregate report returned by `run_pr_diff`."""
    base_ref: str
    head_ref: str
    files: list[PrFileDiff] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    truncated_count: int = 0
    out_dir: pathlib.Path | None = None
    rendered: bool = False
    comment_markdown: str = ''
    comment_path: pathlib.Path | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return any(f.has_changes for f in self.files)

    @property
    def changed_count(self) -> int:
        return sum(1 for f in self.files if f.has_changes)

    @property
    def ok(self) -> bool:
        return not self.errors and not any(f.error or f.render_errors for f in self.files)

    def to_dict(self) -> dict[str, Any]:
        return {
            'ok': self.ok,
            'baseRef': self.base_ref,
            'headRef': self.head_ref,
            'hasChanges': self.has_changes,
            'changedCount': self.changed_count,
            'totalFiles': len(self.files),
            'truncatedCount': self.truncated_count,
            'skippedFiles': list(self.skipped_files),
            'outDir': str(self.out_dir) if self.out_dir is not None else None,
            'rendered': self.rendered,
            'commentPath': str(self.comment_path) if self.comment_path is not None else None,
            'errors': list(self.errors),
            'files': [f.to_dict() for f in self.files],
        }


# ═══════════════════════════ ESCAPING & PATH SAFETY ═══════════════════════════

def _strip_leading_dot_slash(path_str: str) -> str:
    """Normalize slashes and strip leading `./` segments without touching dotfiles like `.github/`."""
    norm = str(path_str or '').replace('\\', '/')
    while norm.startswith('./'):
        norm = norm[2:]
    return norm.lstrip('/')


def _sanitize_utf8(val: Any) -> str:
    """Replace any lone UTF-16 surrogates so UTF-8 encoding and `json.dumps` never fail."""
    s = str(val if val is not None else '')
    try:
        s.encode('utf-8')
        return s
    except UnicodeEncodeError:
        return s.encode('utf-8', errors='replace').decode('utf-8')


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a POSIX glob (supporting `**` across zero or more directories) to regex."""
    pat = _strip_leading_dot_slash(pattern)
    # Collapse repeated `**/` segments and excessive `*` runs to prevent exponential backtracking (ReDoS)
    pat = re.sub(r'\*{3,}', '**', pat)
    pat = re.sub(r'(?:\*\*/)+', '**/', pat)
    pat = re.sub(r'(?:\*\*/)+\*\*$', '**', pat)
    parts: list[str] = ['^']
    i, n = 0, len(pat)
    while i < n:
        ch = pat[i]
        if ch == '*':
            if i + 1 < n and pat[i + 1] == '*':
                if i + 2 < n and pat[i + 2] == '/':
                    if parts[-1] != '(?:.*/)?':
                        parts.append('(?:.*/)?')
                    i += 3
                    continue
                if parts[-1] != '.*':
                    parts.append('.*')
                i += 2
                continue
            if parts[-1] not in ('[^/]*', '.*'):
                parts.append('[^/]*')
        elif ch == '?':
            parts.append('[^/]')
        else:
            parts.append(re.escape(ch))
        i += 1
    parts.append('$')
    return re.compile(''.join(parts), re.I)


def _glob_match(rel_posix_path: str, pattern: str) -> bool:
    norm = _strip_leading_dot_slash(rel_posix_path)
    if not norm or not pattern:
        return False
    return bool(_glob_to_regex(pattern).match(norm))


def _escape_html_text(val: Any) -> str:
    """Strictly HTML-escape untrusted text for PR comments (neutralizing tags & comment close)."""
    raw = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+', '', _sanitize_utf8(val))
    raw = re.sub(r'[\r\n]+', ' ', raw).strip()
    escaped = _html.escape(raw, quote=True)
    # Prevent closing HTML comments (`-->`) inside markdown/HTML fragments
    escaped = escaped.replace('--&gt;', '--&#x3e;').replace('-->', '--&#x3e;')
    return escaped


def _escape_md_inline(val: Any) -> str:
    """Escape text for Markdown prose / table cells (both HTML and Markdown syntax safe)."""
    escaped = _escape_html_text(val)
    escaped = (
        escaped
        .replace('\\', '\\\\')
        .replace('|', '\\|')
        .replace('`', '\\`')
        .replace('[', '\\[')
        .replace(']', '\\]')
        .replace('*', '\\*')
        .replace('_', '\\_')
    )
    return escaped


def _escape_md_code_html(val: Any) -> str:
    """Render untrusted text safely inside an inline `<code>...</code>` element.

    HTML `<code>` avoids backtick breakout attacks while remaining crisp in GitHub PR comments.
    Pipe characters are escaped as `&#124;` so untrusted values cannot break GFM Markdown tables.
    """
    return f'<code>{_escape_html_text(val).replace("|", "&#124;")}</code>'


def _escape_gha_prop(val: Any) -> str:
    """Escape a GitHub Actions workflow-command property value."""
    s = str(val or '')
    return (
        s.replace('%', '%25')
        .replace('\r', '%0D')
        .replace('\n', '%0A')
        .replace(':', '%3A')
        .replace(',', '%2C')
    )


def _escape_gha_data(val: Any) -> str:
    """Escape a GitHub Actions workflow-command message body."""
    s = str(val or '')
    return s.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')


def _validate_and_join_image_url(prefix: str, filename: str) -> str:
    """Join an `image_url_prefix` and safe asset filename, strictly rejecting unsafe URL schemes."""
    if not isinstance(prefix, str) or not prefix.strip():
        raise ValueError('image_url_prefix must be a non-empty string')
    raw_prefix = prefix.strip()
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_prefix):
        raise ValueError('image_url_prefix contains disallowed control characters')
    if any(ch.isspace() for ch in raw_prefix):
        raise ValueError('image_url_prefix must not contain whitespace characters')
    if ',' in raw_prefix:
        raise ValueError('image_url_prefix must not contain commas (breaks HTML srcset)')
    if any(ch in raw_prefix for ch in ('"', "'", '<', '>', '`', '\\')):
        raise ValueError('image_url_prefix contains disallowed HTML/URL characters')

    parsed = _urlsplit(raw_prefix)
    scheme = parsed.scheme.lower()
    if scheme:
        if scheme not in _SAFE_URL_SCHEMES:
            raise ValueError(
                f"Unsafe URL scheme {scheme!r} in image_url_prefix (only http/https or relative paths allowed)"
            )
        if not parsed.netloc:
            raise ValueError('image_url_prefix with http/https scheme must include a host')
        base_path = parsed.path.rstrip('/')
        safe_fname = _url_quote(filename, safe='._-')
        joined_path = f'{base_path}/{safe_fname}' if base_path else f'/{safe_fname}'
        final_url = _urlunsplit((scheme, parsed.netloc, joined_path, parsed.query, ''))
        return _html.escape(final_url, quote=True)

    # Relative path prefix (no scheme): forbid leading `/` (including protocol-relative `//`), `:` in first segment, or `..`
    if raw_prefix.startswith('/') or ':' in raw_prefix.split('/', 1)[0]:
        raise ValueError(f'Unsafe or unsupported image_url_prefix: {raw_prefix!r}')
    segs = [seg for seg in raw_prefix.rstrip('/').split('/') if seg != '']
    if any(seg == '..' for seg in segs):
        raise ValueError('Parent traversal ".." is forbidden in image_url_prefix')
    safe_segs = [_url_quote(seg, safe='._-~') for seg in segs]
    safe_fname = _url_quote(filename, safe='._-')
    rel_url = '/'.join([*safe_segs, safe_fname]) if safe_segs else safe_fname
    return _html.escape(rel_url, quote=True)


def _safe_slug(rel_path: str, used: set[str]) -> str:
    """Derive a strictly sanitized, unique filename slug from a repo-relative path."""
    base = VSM.sanitize_diagram_name(rel_path, fallback='arch')
    cand = base
    k = 2
    while cand in used:
        cand = f'{base}-{k}'
        k += 1
    used.add(cand)
    return cand


def _ensure_within_dir(file_path: pathlib.Path, parent_dir: pathlib.Path) -> pathlib.Path:
    """Verify `file_path` stays strictly inside `parent_dir` and traverses zero symlinks."""
    resolved_parent = parent_dir.resolve()
    try:
        st_target = os.lstat(file_path)
    except FileNotFoundError:
        st_target = None
    except OSError as exc:
        raise ValueError(f'Unsafe output path ({file_path}): {exc}') from exc
    if st_target is not None and stat.S_ISLNK(st_target.st_mode):
        raise ValueError(f'Refusing to write through symlink inside output directory: {file_path}')

    raw_parent = pathlib.Path(os.path.abspath(str(parent_dir)))
    raw_file = pathlib.Path(os.path.abspath(str(file_path)))
    for base_cand in (resolved_parent, raw_parent):
        if raw_file.is_relative_to(base_cand):
            cur = base_cand
            for part in raw_file.relative_to(base_cand).parts:
                cur = cur / part
                try:
                    st_cur = os.lstat(cur)
                except FileNotFoundError:
                    break
                except OSError as exc:
                    raise ValueError(f'Unsafe output path ({cur}): {exc}') from exc
                if stat.S_ISLNK(st_cur.st_mode):
                    raise ValueError(f'Refusing to write through symlink inside output directory: {cur}')
            break

    resolved_file = file_path.resolve()
    if not resolved_file.is_relative_to(resolved_parent) or resolved_file == resolved_parent:
        raise ValueError(f'Refusing to write outside output directory: {file_path}')
    return resolved_file


def _os_root_symlink_prefixes() -> tuple[pathlib.Path, ...]:
    """Return known OS root-level symlink aliases (e.g. macOS `/tmp` -> `/private/tmp`, `/var` -> `/private/var`)."""
    if os.name == 'nt':
        return ()
    cands: list[pathlib.Path] = [pathlib.Path('/tmp'), pathlib.Path('/var')]
    for base in (tempfile.gettempdir(), os.getcwd()):
        p = pathlib.Path(os.path.abspath(base))
        for anc in p.parents:
            if len(anc.parts) == 2 and anc.parts[0] == '/' and anc not in cands:
                cands.append(anc)
    return tuple(cands)


def _is_inside_working_tree(cand: pathlib.Path, tree_roots: tuple[pathlib.Path, ...]) -> bool:
    for root in tree_roots:
        if cand == root or cand.is_relative_to(root):
            return True
    return False


def _validate_no_symlink_path(
    raw_path: str | pathlib.Path,
    *,
    repo_root: pathlib.Path | None = None,
    label: str = 'output path',
) -> pathlib.Path:
    """Walk every path component from root via `os.lstat()` BEFORE calling `.resolve()` or `mkdir()`.

    Exempts OS root symlinks (e.g. macOS `/tmp` -> `/private/tmp`, `/var` -> `/private/var`)
    ONLY when outside the repository working tree and never at the target leaf itself.
    Strictly rejects any symlink inside the repository working tree or at the target leaf itself.
    """
    p = pathlib.Path(raw_path)
    if '\x00' in str(p):
        raise ValueError(f'{label} contains NUL byte')

    raw_base = repo_root if repo_root is not None else pathlib.Path(os.path.abspath(os.getcwd()))
    raw_joined = p if p.is_absolute() else (raw_base / p)

    tree_roots_list: list[pathlib.Path] = []
    for base_cand in (repo_root, pathlib.Path(os.path.abspath(os.getcwd()))):
        if base_cand is None:
            continue
        raw_b = pathlib.Path(os.path.abspath(str(base_cand)))
        if raw_b not in tree_roots_list:
            tree_roots_list.append(raw_b)
        try:
            res_b = base_cand.resolve()
            if res_b not in tree_roots_list:
                tree_roots_list.append(res_b)
        except OSError:
            pass
    tree_roots = tuple(tree_roots_list)
    os_aliases = _os_root_symlink_prefixes()

    parts = raw_joined.parts
    if parts:
        cur = pathlib.Path(parts[0])
        effective_indices = [idx for idx in range(1, len(parts)) if parts[idx] != '.']
        last_idx = effective_indices[-1] if effective_indices else 0
        for idx in range(1, len(parts)):
            part = parts[idx]
            if part == '.':
                continue
            if part == '..':
                cur = cur.parent
                continue
            cur = cur / part
            is_leaf = (idx == last_idx)
            try:
                st_cur = os.lstat(cur)
            except FileNotFoundError:
                break
            except OSError as exc:
                raise ValueError(f'Unsafe {label} component ({cur}): {exc}') from exc
            if stat.S_ISLNK(st_cur.st_mode):
                exempt = (
                    not is_leaf
                    and cur in os_aliases
                    and not _is_inside_working_tree(cur, tree_roots)
                )
                if not exempt:
                    raise ValueError(f'Refusing to use symlink in {label}: {cur}')

    norm_leaf = pathlib.Path(os.path.abspath(str(raw_joined)))
    try:
        st_leaf = os.lstat(norm_leaf)
    except FileNotFoundError:
        st_leaf = None
    except OSError as exc:
        raise ValueError(f'Unsafe {label} ({norm_leaf}): {exc}') from exc
    if st_leaf is not None and stat.S_ISLNK(st_leaf.st_mode):
        raise ValueError(f'Refusing to use symlink as {label}: {norm_leaf}')

    return norm_leaf.resolve()


def _atomic_write_text(target: pathlib.Path, content: str, *, label: str = 'output file') -> None:
    """Atomically write UTF-8 text via `mkstemp(dir=parent)` + `O_NOFOLLOW` target check + `os.replace()`."""
    data = _sanitize_utf8(content).encode('utf-8')
    parent = target.parent

    def _assert_target_not_symlink() -> None:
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

    _assert_target_not_symlink()
    fd, tmp_name = tempfile.mkstemp(dir=str(parent), prefix='.ve-tmp-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
            fh.flush()
        _assert_target_not_symlink()
        os.replace(tmp_name, str(target))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _resolve_repo_dir(repo_dir: str | pathlib.Path | None) -> pathlib.Path | None:
    if repo_dir is None:
        return None
    p = pathlib.Path(repo_dir).resolve()
    if not p.is_dir():
        raise ValueError(f'repo_dir does not exist or is not a directory: {repo_dir}')
    return p


def _resolve_merge_base(
    safe_base: str,
    safe_head: str,
    *,
    cwd: pathlib.Path | None = None,
) -> str:
    """Resolve `git merge-base <base> <head>`, falling back to `<base>` when histories are unrelated."""
    proc = subprocess.run(
        ['git', 'merge-base', safe_base, safe_head],
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        check=False,
        shell=False,
    )
    if proc.returncode == 0:
        lines = (proc.stdout or b'').decode('utf-8', errors='replace').strip().splitlines()
        if lines:
            sha = lines[0].strip()
            try:
                return _validate_git_ref(sha, role='merge_base')
            except ValueError:
                pass
    return safe_base


# ═══════════════════════════ GIT DIFF & FILE DISCOVERY ═══════════════════════════

def _git_diff_name_status(
    base_ref: str,
    head_ref: str,
    *,
    cwd: pathlib.Path | None = None,
) -> list[tuple[str, str, str | None, int | None]]:
    """Run `git diff --name-status -z -M` safely with `shell=False`.

    Tries `<base>...<head>` (merge-base PR diff) first and falls back to
    `<base> <head>` when no merge-base exists (e.g. shallow clone or direct trees).
    Returns a list of `(status, path, old_path_or_None, similarity_or_None)`.
    """
    safe_base = _validate_git_ref(base_ref, role='base_ref')
    safe_head = _validate_git_ref(head_ref, role='head_ref')

    cmd_three_dot = [
        'git', 'diff', '--name-status', '-z', '-M',
        f'{safe_base}...{safe_head}', '--',
    ]
    proc = subprocess.run(
        cmd_three_dot,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        check=False,
        shell=False,
    )
    if proc.returncode != 0:
        cmd_two_ref = [
            'git', 'diff', '--name-status', '-z', '-M',
            safe_base, safe_head, '--',
        ]
        proc = subprocess.run(
            cmd_two_ref,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            check=False,
            shell=False,
        )
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or b'').decode('utf-8', errors='replace').strip()
        raise ValueError(
            f'git diff {safe_base}...{safe_head} failed (exit {proc.returncode}): {err_msg}'
        )

    raw_bytes = proc.stdout
    if not raw_bytes:
        return []

    tokens = raw_bytes.split(b'\x00')
    # Drop trailing empty token after final NUL
    if tokens and tokens[-1] == b'':
        tokens.pop()

    entries: list[tuple[str, str, str | None, int | None]] = []
    i, n = 0, len(tokens)
    while i < n:
        status_tok = tokens[i].decode('utf-8', errors='replace').strip()
        i += 1
        if not status_tok:
            continue
        code = status_tok[0].upper()
        if code in ('R', 'C'):
            if i + 1 >= n:
                break
            try:
                old_p = tokens[i].decode('utf-8', errors='strict')
                new_p = tokens[i + 1].decode('utf-8', errors='strict')
            except UnicodeDecodeError:
                i += 2
                continue
            i += 2
            sim_str = status_tok[1:]
            sim = int(sim_str) if sim_str.isdigit() else None
            if code == 'R':
                entries.append(('R', new_p, old_p, sim))
            else:
                # Copy -> treat target as newly added
                entries.append(('A', new_p, None, sim))
        else:
            if i >= n:
                break
            try:
                p1 = tokens[i].decode('utf-8', errors='strict')
            except UnicodeDecodeError:
                i += 1
                continue
            i += 1
            if code in ('A', 'M', 'D'):
                entries.append((code, p1, None, None))
            elif code == 'T':
                entries.append(('M', p1, None, None))
    return entries


def _classify_arch_path(rel_path: str) -> str | None:
    """Classify a repository-relative POSIX path into a known architecture format, or None."""
    norm = _strip_leading_dot_slash(rel_path)
    if not norm:
        return None
    p = pathlib.PurePosixPath(norm)
    name_low = p.name.lower()
    ext = p.suffix.lower()
    parts_low = [seg.lower() for seg in p.parts]

    # 1. SQL DDL
    if ext in ('.sql', '.ddl'):
        return 'sql'

    # 2. Prisma schema (`*.prisma`, `**/schema.prisma`)
    if ext == '.prisma' or name_low == 'schema.prisma':
        return 'prisma'

    # 3. Terraform HCL (`*.tf`)
    if ext == '.tf':
        return 'terraform'

    # 4. GitHub Actions workflows (`.github/workflows/*.yml|yaml`)
    if (
        len(parts_low) == 3
        and parts_low[0] == '.github'
        and parts_low[1] == 'workflows'
        and ext in _YAML_EXTS
    ):
        return 'gha'

    # 5. OpenAPI / Swagger (`openapi*.json|yml|yaml`, `swagger*.json|yml|yaml`)
    if (name_low.startswith('openapi') or name_low.startswith('swagger')) and ext in _OPENAPI_EXTS:
        return 'openapi'

    # 6. Docker Compose (`docker-compose*.yml|yaml`, `compose*.yml|yaml`)
    if (name_low.startswith('docker-compose') or name_low.startswith('compose')) and ext in _YAML_EXTS:
        return 'compose'

    # 7. Native Excalidraw specs (`*.ve.json`, `diagrams/*.json`, `**/diagrams/*.json`)
    if name_low.endswith('.ve.json'):
        return 'spec'
    if (
        ext == '.json'
        and not name_low.endswith('.labels.json')
        and len(parts_low) >= 2
        and parts_low[-2] == 'diagrams'
    ):
        return 'spec'

    # 8. Kubernetes manifest directories (`k8s/**/*.yml|yaml`, `deploy/**/*.yml|yaml`, `manifests/**/*.yml|yaml`)
    if ext in _YAML_EXTS and any(seg in _K8S_DIRS for seg in parts_low[:-1]):
        return 'k8s'

    return None


def _looks_like_k8s_yaml(text: str) -> bool:
    return bool(_K8S_APIVERSION_RE.search(text) and _K8S_KIND_RE.search(text))


def _infer_format_from_blob(text: str, rel_path: str) -> str:
    """Detect format for a user-pattern-matched file from its content and filename."""
    stripped = (text or '').lstrip()
    if stripped.startswith('{'):
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            ext_fmt = VD._is_external_json_format(obj)
            if ext_fmt is not None:
                return ext_fmt
            if VD._normalize_ve_spec_dict(obj) is not None:
                return 'spec'
    try:
        return VI.detect_format(text, filename=rel_path)
    except Loi:
        return 'auto'


def _safe_git_show_optional(rev: str, rel_path: str, *, cwd: pathlib.Path | None) -> str | None:
    try:
        return VD._git_show(rev, rel_path, cwd=cwd)
    except ValueError:
        return None


def find_changed_arch_files(
    base_ref: str,
    head_ref: str,
    *,
    repo_dir: str | pathlib.Path | None = None,
    patterns: Sequence[str] | None = None,
) -> list[ChangedArchFile]:
    """Discover changed architecture/schema/infra files between `base_ref` and `head_ref`.

    Strictly validates both git refs before invoking `git diff --name-status` with
    `shell=False`. Recognizes SQL, Docker Compose, Kubernetes manifests (by directory
    or `apiVersion:` + `kind:` content), GitHub Actions workflows, Prisma schemas,
    OpenAPI/Swagger specs, Terraform `.tf`, native `*.ve.json` / `diagrams/*.json` specs,
    and any caller-supplied glob `patterns`.
    """
    safe_base = _validate_git_ref(base_ref, role='base_ref')
    safe_head = _validate_git_ref(head_ref, role='head_ref')
    cwd = _resolve_repo_dir(repo_dir)
    effective_base = _resolve_merge_base(safe_base, safe_head, cwd=cwd)
    user_patterns = [str(p).strip() for p in (patterns or []) if str(p).strip()]

    raw_entries = _git_diff_name_status(safe_base, safe_head, cwd=cwd)
    results: list[ChangedArchFile] = []

    for status, path, old_path, similarity in raw_entries:
        try:
            safe_path = _validate_git_path(path)
            safe_old = _validate_git_path(old_path) if old_path is not None else None
        except ValueError:
            # Skip any exotic/control-char path that fails strict git-path validation
            continue

        fmt = _classify_arch_path(safe_path)
        if fmt is None and safe_old is not None:
            fmt = _classify_arch_path(safe_old)

        # Fallback 1: any changed `.yml`/`.yaml` matching Kubernetes `apiVersion:` + `kind:`
        if fmt is None and pathlib.PurePosixPath(safe_path).suffix.lower() in _YAML_EXTS:
            probe_rev = effective_base if status == 'D' else safe_head
            blob = _safe_git_show_optional(probe_rev, safe_path, cwd=cwd)
            if blob is not None and _looks_like_k8s_yaml(blob):
                fmt = 'k8s'

        # Fallback 2: explicit caller `--patterns`
        if fmt is None and user_patterns:
            matched_user = any(_glob_match(safe_path, pat) for pat in user_patterns) or (
                safe_old is not None and any(_glob_match(safe_old, pat) for pat in user_patterns)
            )
            if matched_user:
                probe_rev = effective_base if status == 'D' else safe_head
                blob = _safe_git_show_optional(probe_rev, safe_path, cwd=cwd)
                fmt = _infer_format_from_blob(blob or '', safe_path)

        if fmt is not None:
            results.append(ChangedArchFile(
                path=safe_path,
                status=status,
                fmt=fmt,
                old_path=safe_old,
                similarity=similarity,
            ))

    results.sort(key=lambda item: item.path)
    return results


# ═══════════════════════════ PR DIFF RUNNER ═══════════════════════════

def _diff_single_changed_file(
    cf: ChangedArchFile,
    safe_base: str,
    safe_head: str,
    *,
    cwd: pathlib.Path | None,
    hide_unchanged: bool,
) -> VD.DiffResult:
    """Compute a `DiffResult` for an Added, Modified, Deleted, or Renamed architecture file."""
    if cf.status == 'M':
        return VD.diff_git(
            safe_base,
            safe_head,
            cf.path,
            repo_dir=cwd,
            fmt=None,
            title=f'Architecture Diff: {cf.path}',
            hide_unchanged=hide_unchanged,
        )

    if cf.status == 'A':
        new_text = VD._git_show(safe_head, cf.path, cwd=cwd)
        new_spec = VD.parse_spec_or_import(new_text, filename=cf.path)
        return VD.diff_specs(
            {},
            new_spec,
            title=f'Architecture Added: {cf.path}',
            hide_unchanged=hide_unchanged,
        )

    if cf.status == 'D':
        old_text = VD._git_show(safe_base, cf.path, cwd=cwd)
        old_spec = VD.parse_spec_or_import(old_text, filename=cf.path)
        return VD.diff_specs(
            old_spec,
            {},
            title=f'Architecture Removed: {cf.path}',
            hide_unchanged=hide_unchanged,
        )

    if cf.status == 'R':
        src_old = cf.old_path or cf.path
        old_text = VD._git_show(safe_base, src_old, cwd=cwd)
        new_text = VD._git_show(safe_head, cf.path, cwd=cwd)
        old_spec = VD.parse_spec_or_import(old_text, filename=src_old)
        new_spec = VD.parse_spec_or_import(new_text, filename=cf.path)
        return VD.diff_specs(
            old_spec,
            new_spec,
            title=f'Architecture Diff: {src_old} → {cf.path}',
            hide_unchanged=hide_unchanged,
        )

    raise ValueError(f'Unsupported git status {cf.status!r} for {cf.path}')


def _build_render_ctx(
    spec: dict[str, Any],
    *,
    style: str | None,
    palette: str | dict[str, Any] | None,
    base_dir: pathlib.Path,
) -> RenderContext:
    cli_flags: dict[str, object] = {'--standalone-svg': True}
    if style:
        cli_flags['--style'] = style
    cli_pal = None
    if palette is not None and palette != '':
        cli_pal = VS.load_palette(palette, _vc.chet)
    return RenderContext.from_spec(
        spec,
        cli_flags=cli_flags,
        cli_pal=cli_pal,
        base_dir=base_dir,
    )


def _render_diff_batch(
    render_items: list[tuple[PrFileDiff, RenderContext]],
    out_dir: pathlib.Path,
    *,
    renderer: Callable | None = None,
    engine_fn: Callable | None = None,
) -> None:
    """Render all diff specs in a single warm Playwright session (or injectable `renderer`)."""
    if not render_items:
        return
    out_dir.mkdir(parents=True, exist_ok=True)

    def _record_outputs(item: PrFileDiff, render_name: str, rec: dict[str, Any] | None) -> None:
        if rec is None:
            rec = {'ok': True, 'errors': [], 'warnings': []}
        item.render_warnings.extend(str(w) for w in (rec.get('warnings') or ()))
        if not rec.get('ok', True):
            errs = rec.get('errors') or ['render failed']
            item.render_errors.extend(str(e) for e in errs)
            return
        svg_p = out_dir / f'{render_name}.svg'
        light_p = out_dir / f'{render_name}-light.png'
        dark_p = out_dir / f'{render_name}-dark.png'
        exca_p = out_dir / f'{render_name}.excalidraw'
        if svg_p.is_file() and svg_p.stat().st_size > 0:
            item.svg_path = svg_p
        if light_p.is_file() and light_p.stat().st_size > 0:
            item.light_png = light_p
        if dark_p.is_file() and dark_p.stat().st_size > 0:
            item.dark_png = dark_p
        if exca_p.is_file() and exca_p.stat().st_size > 0:
            item.excalidraw_path = exca_p

    if renderer is not None:
        for item, job_ctx in render_items:
            render_name = f'{item.slug}-diff'
            try:
                for suf in ('.excalidraw', '.svg', '-light.png', '-dark.png'):
                    _ensure_within_dir(out_dir / f'{render_name}{suf}', out_dir)
                rec = renderer(item.spec, out_dir, render_name, job_ctx)
            except (Loi, Exception) as exc:
                msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                rec = {'ok': False, 'errors': [msg], 'warnings': []}
            _record_outputs(item, render_name, rec)
        return

    eng = (engine_fn or _vr._engine)()
    from playwright.sync_api import sync_playwright
    eng._ensure_bundle(prefer_slim=True)

    with sync_playwright() as pw:
        browser = _vr._launch(pw)
        pages_by_scale: dict[float, tuple] = {}
        page_errors: list[str] = []
        try:
            for item, job_ctx in render_items:
                render_name = f'{item.slug}-diff'
                sc = job_ctx.scale
                if sc not in pages_by_scale:
                    bctx = browser.new_context(device_scale_factor=sc)
                    exca_pg, preview_pg = _vr._init_browser_pages(
                        bctx, GOC_WEB, eng, page_errors, cot=job_ctx.cot or COT,
                    )
                    pages_by_scale[sc] = (exca_pg, preview_pg, bctx)
                pages = pages_by_scale[sc]
                try:
                    for suf in ('.excalidraw', '.svg', '-light.png', '-dark.png'):
                        _ensure_within_dir(out_dir / f'{render_name}{suf}', out_dir)
                    rec = _vr.render_spec(
                        item.spec,
                        out_dir,
                        name=render_name,
                        ctx=job_ctx,
                        standalone=True,
                        base_dir=out_dir,
                        quiet=True,
                        engine_fn=engine_fn,
                        _pages=pages,
                    )
                except (Loi, Exception) as exc:
                    msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                    if page_errors:
                        msg = f'{msg} | {page_errors[-1][:200]}'
                    rec = {'ok': False, 'errors': [msg], 'warnings': []}
                _record_outputs(item, render_name, rec)
        finally:
            for _exca_pg, _prev_pg, bctx in pages_by_scale.values():
                try:
                    bctx.close()
                except Exception:
                    pass
            try:
                browser.close()
            except Exception:
                pass


def run_pr_diff(
    base_ref: str,
    head_ref: str,
    *,
    repo_dir: str | pathlib.Path | None = None,
    out_dir: str | pathlib.Path | None = DEFAULT_OUT_DIR,
    render: bool = False,
    style: str | None = None,
    palette: str | dict[str, Any] | None = None,
    hide_unchanged: bool = False,
    max_files: int = DEFAULT_MAX_FILES,
    patterns: Sequence[str] | None = None,
    image_url_prefix: str | None = None,
    renderer: Callable | None = None,
    engine_fn: Callable | None = None,
) -> PrBotReport:
    """Discover changed architecture files, diff each one, optionally render, and build PR comment."""
    safe_base = _validate_git_ref(base_ref, role='base_ref')
    safe_head = _validate_git_ref(head_ref, role='head_ref')
    cwd = _resolve_repo_dir(repo_dir)

    if not isinstance(max_files, int) or isinstance(max_files, bool) or max_files < 1:
        raise ValueError(f'max_files must be a positive integer, got {max_files!r}')

    if style is not None and style != '' and style not in _vc.STYLES:
        raise ValueError(f"Invalid style {style!r} (use: {' '.join(_vc.STYLES)})")
    if palette is not None and palette != '':
        try:
            VS.load_palette(palette, _vc.chet)
        except Loi as exc:
            raise ValueError(str(exc)) from exc
    if image_url_prefix is not None and image_url_prefix.strip():
        # Validate prefix up-front so unsafe schemes fail fast even if 0 files changed
        _validate_and_join_image_url(image_url_prefix, 'probe-diff-light.png')

    resolved_out: pathlib.Path | None = None
    if out_dir is not None:
        resolved_out = _validate_no_symlink_path(out_dir, repo_root=cwd, label='out_dir')

    effective_base = _resolve_merge_base(safe_base, safe_head, cwd=cwd)

    discovered = find_changed_arch_files(
        safe_base,
        safe_head,
        repo_dir=cwd,
        patterns=patterns,
    )

    capped = discovered[:max_files]
    skipped = [cf.path for cf in discovered[max_files:]]

    report = PrBotReport(
        base_ref=safe_base,
        head_ref=safe_head,
        skipped_files=skipped,
        truncated_count=len(skipped),
        out_dir=resolved_out,
        rendered=bool(render and capped),
    )

    if not capped:
        report.comment_markdown = format_pr_comment(report, image_url_prefix=image_url_prefix)
        return report

    used_slugs: set[str] = set()
    render_queue: list[tuple[PrFileDiff, RenderContext]] = []

    for cf in capped:
        slug = _safe_slug(cf.path, used_slugs)
        item = PrFileDiff(
            path=cf.path,
            status=cf.status,
            fmt=cf.fmt,
            slug=slug,
            old_path=cf.old_path,
        )
        try:
            diff_res = _diff_single_changed_file(
                cf,
                effective_base,
                safe_head,
                cwd=cwd,
                hide_unchanged=hide_unchanged,
            )
            item.summary = diff_res.summary
            item.spec = diff_res.spec

            if resolved_out is not None:
                resolved_out.mkdir(parents=True, exist_ok=True)
                spec_file = _ensure_within_dir(resolved_out / f'{slug}-diff.json', resolved_out)
                _atomic_write_text(
                    spec_file,
                    json.dumps(diff_res.spec, ensure_ascii=False, indent=2) + '\n',
                    label='spec JSON output',
                )
                item.spec_path = spec_file

            if render:
                if resolved_out is None:
                    raise ValueError('out_dir is required when render=True')
                job_ctx = _build_render_ctx(
                    diff_res.spec,
                    style=style,
                    palette=palette,
                    base_dir=resolved_out,
                )
                render_queue.append((item, job_ctx))
        except (ValueError, Loi, OSError, json.JSONDecodeError) as exc:
            msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
            item.error = msg
            report.errors.append(f'{cf.path}: {msg}')

        report.files.append(item)

    if render and render_queue and resolved_out is not None:
        _render_diff_batch(
            render_queue,
            resolved_out,
            renderer=renderer,
            engine_fn=engine_fn,
        )
        for item, _ctx in render_queue:
            for rerr in item.render_errors:
                report.errors.append(f'{item.path} (render): {rerr}')

    report.comment_markdown = format_pr_comment(report, image_url_prefix=image_url_prefix)
    return report


# ═══════════════════════════ PR COMMENT FORMATTER ═══════════════════════════

_STATUS_LABELS = {
    'A': 'Added',
    'M': 'Modified',
    'D': 'Deleted',
    'R': 'Renamed',
}


def _format_edges_cell(summary: VD.DiffSummary) -> str:
    parts: list[str] = []
    if summary.added_edges:
        parts.append(f'+{summary.added_edges}')
    if summary.removed_edges:
        parts.append(f'-{summary.removed_edges}')
    if summary.modified_edges:
        parts.append(f'~{summary.modified_edges}')
    return ' / '.join(parts) if parts else '0'


def _format_file_diff_bullets(summary: VD.DiffSummary) -> list[str]:
    """Build strictly HTML/Markdown-escaped diff bullets from a `DiffSummary`."""
    lines: list[str] = [
        (
            f'**Nodes:** `+{summary.added_nodes}` added, `-{summary.removed_nodes}` removed, '
            f'`~{summary.modified_nodes}` modified ({summary.unchanged_nodes} unchanged) | '
            f'**Edges:** `+{summary.added_edges}` / `-{summary.removed_edges}` / `~{summary.modified_edges}`'
        ),
        '',
    ]

    if not summary.has_changes:
        lines.append('_No architectural changes detected._')
        return lines

    status_tag = {
        'added': '+ Added',
        'removed': '- Removed',
        'modified': '~ Modified',
    }

    changed_nodes = [nc for nc in summary.node_changes if nc.status != 'unchanged']
    for nc in changed_nodes:
        tag = status_tag.get(nc.status, nc.status)
        id_code = _escape_md_code_html(nc.id)
        label = _escape_md_inline(nc.label)
        bullet = f'- **{tag}** {id_code} — {label}'
        if nc.changes:
            details = '; '.join(_escape_md_inline(ch) for ch in nc.changes)
            bullet += f' ({details})'
        lines.append(bullet)

    changed_edges = [ec for ec in summary.edge_changes if ec.status != 'unchanged']
    for ec in changed_edges:
        tag = status_tag.get(ec.status, ec.status)
        src_code = _escape_md_code_html(ec.src)
        dst_code = _escape_md_code_html(ec.dst)
        bullet = f'- **{tag} edge** {src_code} → {dst_code}'
        if ec.changes:
            details = '; '.join(_escape_md_inline(ch) for ch in ec.changes)
            bullet += f' ({details})'
        lines.append(bullet)

    return lines


def format_pr_comment(
    report: PrBotReport,
    *,
    image_url_prefix: str | None = None,
    title: str | None = None,
    docs_result: dict[str, Any] | None = None,
    max_chars: int = MAX_PR_COMMENT_CHARS,
) -> str:
    """Format an idempotent, sticky (`<!-- ve-pr-diff-bot -->`) GitHub PR comment.

    All untrusted strings (file paths, titles, node labels, edge labels, refs, errors)
    are strictly HTML- and Markdown-escaped; `image_url_prefix` is validated to forbid
    unsafe URL schemes (`javascript:`, `data:`, etc.). Output is capped cleanly below
    GitHub's 65,536-character comment limit while keeping all HTML/Markdown tags closed.
    """
    prefix = image_url_prefix.strip() if isinstance(image_url_prefix, str) and image_url_prefix.strip() else None
    if prefix is not None:
        _validate_and_join_image_url(prefix, 'probe-diff-light.png')

    heading = _escape_md_inline(title.strip() if isinstance(title, str) and title.strip() else 'Architecture Diff')
    base_code = _escape_md_code_html(report.base_ref)
    head_code = _escape_md_code_html(report.head_ref)

    header_lines: list[str] = [
        STICKY_MARKER,
        f'## {heading}',
        '',
        f'Comparing {base_code} → {head_code}',
        '',
    ]

    table_rows: list[str] = []
    if not report.files:
        header_lines.append('_No architecture, schema, or infrastructure files changed in this PR._')
    else:
        header_lines.extend([
            '| File | Format | + Added | - Removed | ~ Modified | Edges |',
            '| --- | --- | ---: | ---: | ---: | --- |',
        ])
        for item in report.files:
            if item.status == 'R' and item.old_path:
                file_cell = f'{_escape_md_code_html(item.old_path)} → {_escape_md_code_html(item.path)}'
            else:
                file_cell = _escape_md_code_html(item.path)
            fmt_cell = _escape_md_code_html(item.fmt)
            if item.summary is not None:
                add_c = f'+{item.summary.added_nodes}'
                rem_c = f'-{item.summary.removed_nodes}'
                mod_c = f'~{item.summary.modified_nodes}'
                edge_c = _format_edges_cell(item.summary)
            else:
                add_c = rem_c = mod_c = edge_c = 'error'
            table_rows.append(f'| {file_cell} | {fmt_cell} | {add_c} | {rem_c} | {mod_c} | {edge_c} |')

    truncated_meta_lines: list[str] = []
    if report.files and report.truncated_count > 0:
        total = len(report.files) + report.truncated_count
        truncated_meta_lines.extend([
            '',
            f'_Showing {len(report.files)} of {total} changed architecture files '
            f'({report.truncated_count} omitted by max-files limit)._',
        ])

    # Build per-file <details> sections as structured parts so truncation never breaks tags
    detail_blocks: list[tuple[list[str], list[str], list[str]]] = []
    for item in report.files:
        status_lbl = _STATUS_LABELS.get(item.status, item.status)
        if item.status == 'R' and item.old_path:
            sum_file = f'{_escape_md_code_html(item.old_path)} → {_escape_md_code_html(item.path)}'
        else:
            sum_file = _escape_md_code_html(item.path)

        if item.summary is not None:
            headline_esc = _escape_html_text(item.summary.headline())
        else:
            headline_esc = 'Diff error'

        open_lines = [
            '',
            '<details open>',
            f'<summary><strong>{sum_file}</strong> ({_escape_html_text(status_lbl)}) — {headline_esc}</summary>',
            '',
        ]
        body_lines: list[str] = []
        if item.error:
            body_lines.append(f'- **Error:** {_escape_md_inline(item.error)}')
        elif item.summary is not None:
            if prefix is not None:
                light_name = item.light_png.name if item.light_png is not None else f'{item.slug}-diff-light.png'
                dark_name = item.dark_png.name if item.dark_png is not None else f'{item.slug}-diff-dark.png'
                esc_dark = _validate_and_join_image_url(prefix, dark_name)
                esc_light = _validate_and_join_image_url(prefix, light_name)
                alt_text = _escape_html_text(f'Architecture diff for {item.path}')
                body_lines.extend([
                    '<picture>',
                    f'  <source media="(prefers-color-scheme: dark)" srcset="{esc_dark}">',
                    f'  <source media="(prefers-color-scheme: light)" srcset="{esc_light}">',
                    f'  <img alt="{alt_text}" src="{esc_light}">',
                    '</picture>',
                    '',
                ])
            body_lines.extend(_format_file_diff_bullets(item.summary))

        if item.render_errors:
            body_lines.append('')
            for rerr in item.render_errors:
                body_lines.append(f'- **Render error:** {_escape_md_inline(rerr)}')

        close_lines = ['', '</details>']
        detail_blocks.append((open_lines, body_lines, close_lines))

    docs_lines: list[str] = []
    if docs_result is not None:
        docs_lines.extend(['', '### Docs Diagram Drift Gate', ''])
        if docs_result.get('ok'):
            docs_lines.append(
                f"All {docs_result.get('total_blocks', 0)} diagram block(s) across "
                f"{docs_result.get('total_files', 0)} Markdown file(s) are up-to-date."
            )
        else:
            docs_lines.append('Diagram drift detected — run `ve.py --sync-md` locally to update:')
            docs_lines.append('')
            for item in docs_result.get('out_of_sync') or []:
                docs_lines.append(f'- {_escape_md_inline(item)}')
            for err in docs_result.get('errors') or []:
                docs_lines.append(f'- **Error:** {_escape_md_inline(err)}')

    # Fast path: assemble complete comment and return if within GitHub's size cap
    all_lines = list(header_lines) + table_rows + truncated_meta_lines
    for o_ln, b_ln, c_ln in detail_blocks:
        all_lines.extend(o_ln)
        all_lines.extend(b_ln)
        all_lines.extend(c_ln)
    all_lines.extend(docs_lines)
    full_text = '\n'.join(all_lines) + '\n'
    limit = max(2048, int(max_chars))
    if len(full_text) <= limit:
        return full_text

    # Structured truncation keeping valid Markdown tables and balanced <details>/<picture> tags
    trunc_notice = (
        '\n\n_Comment truncated to stay under GitHub\'s 65,536-character limit. '
        'See workflow artifacts for full details._\n'
    )
    docs_text = ''
    if docs_lines:
        raw_docs = '\n'.join(docs_lines)
        max_docs_budget = min(len(raw_docs), max(1024, limit // 6))
        if len(raw_docs) <= max_docs_budget:
            docs_text = '\n' + raw_docs
        else:
            kept_doc_lines: list[str] = []
            used_d = 0
            doc_omit = '- _... additional drift items omitted due to comment size limit._'
            for dl in docs_lines:
                if used_d + len(dl) + 1 + len(doc_omit) + 2 > max_docs_budget:
                    break
                kept_doc_lines.append(dl)
                used_d += len(dl) + 1
            kept_doc_lines.append(doc_omit)
            docs_text = '\n' + '\n'.join(kept_doc_lines)

    budget = limit - len(trunc_notice) - len(docs_text)
    out_lines: list[str] = list(header_lines)
    cur_len = sum(len(ln) + 1 for ln in out_lines)

    # Fit summary table rows cleanly
    omitted_rows = 0
    for r_idx, row in enumerate(table_rows):
        row_note = f'\n_... {len(table_rows) - r_idx} additional table row(s) omitted._'
        if cur_len + len(row) + 1 + len(row_note) + 4 > budget:
            omitted_rows = len(table_rows) - r_idx
            break
        out_lines.append(row)
        cur_len += len(row) + 1
    if omitted_rows:
        note_ln = f'_... {omitted_rows} additional table row(s) omitted._'
        out_lines.extend(['', note_ln])
        cur_len += len(note_ln) + 2
    for m_ln in truncated_meta_lines:
        if cur_len + len(m_ln) + 1 <= budget:
            out_lines.append(m_ln)
            cur_len += len(m_ln) + 1

    # Fit per-file <details> sections without ever leaving unclosed HTML tags
    for b_idx, (o_ln, b_ln, c_ln) in enumerate(detail_blocks):
        full_block = o_ln + b_ln + c_ln
        block_len = sum(len(ln) + 1 for ln in full_block)
        if cur_len + block_len <= budget:
            out_lines.extend(full_block)
            cur_len += block_len
            continue

        # Try partial bullets inside this <details> block, always closing </details>
        omit_bullet = '- _... additional changes omitted due to comment size limit._'
        overhead = sum(len(ln) + 1 for ln in (o_ln + [omit_bullet] + c_ln))
        if cur_len + overhead <= budget:
            kept_body: list[str] = []
            used_body = 0
            avail_body = budget - cur_len - overhead
            in_picture = False
            pic_buf: list[str] = []
            for bl in b_ln:
                if bl == '<picture>':
                    in_picture = True
                    pic_buf = [bl]
                    continue
                if in_picture:
                    pic_buf.append(bl)
                    if bl == '</picture>':
                        in_picture = False
                        pic_len = sum(len(pl) + 1 for pl in pic_buf)
                        if used_body + pic_len <= avail_body:
                            kept_body.extend(pic_buf)
                            used_body += pic_len
                        pic_buf = []
                    continue
                if used_body + len(bl) + 1 > avail_body:
                    break
                kept_body.append(bl)
                used_body += len(bl) + 1
            out_lines.extend(o_ln)
            out_lines.extend(kept_body)
            out_lines.append(omit_bullet)
            out_lines.extend(c_ln)
            cur_len += sum(len(ln) + 1 for ln in (o_ln + kept_body + [omit_bullet] + c_ln))
        else:
            rem_files = len(detail_blocks) - b_idx
            rem_note = f'_... {rem_files} additional file diff section(s) omitted._'
            if cur_len + len(rem_note) + 2 <= budget:
                out_lines.extend(['', rem_note])
                cur_len += len(rem_note) + 2
        break

    result = '\n'.join(out_lines) + docs_text + trunc_notice
    if len(result) > limit:
        # Extreme fallback (e.g., gigantic heading/ref line)
        safe_prefix = f'{STICKY_MARKER}\n## Architecture Diff\n'
        result = safe_prefix + trunc_notice
    return result


# ═══════════════════════════ DOCS SYNC GATE WRAPPER ═══════════════════════════

def _split_md_path_string(raw: str) -> list[str]:
    """Split a raw path/glob specification string while preserving real paths with spaces."""
    s = raw.strip()
    if not s:
        return []
    p = pathlib.Path(s)
    if p.exists():
        return [s]
    if '\n' not in s and ',' not in s and not any(ch in s for ch in ('*', '?', '[')):
        # Preserve a single explicit file path whose parent exists (e.g. a missing file in a dir with spaces)
        if p.parent != pathlib.Path('.') and p.parent.exists():
            return [s]
    out: list[str] = []
    for line in s.splitlines():
        for chunk in line.split(','):
            chunk = chunk.strip()
            if not chunk:
                continue
            if pathlib.Path(chunk).exists():
                out.append(chunk)
                continue
            try:
                out.extend(shlex.split(chunk))
            except ValueError:
                out.extend(chunk.split())
    return out


def _expand_md_paths(
    md_paths: str | pathlib.Path | Sequence[str | pathlib.Path],
    *,
    repo_dir: str | pathlib.Path | None = None,
    warnings: list[str] | None = None,
) -> list[pathlib.Path]:
    """Normalize and glob-expand Markdown paths while rejecting symlinks and enforcing root containment."""
    raw_items: list[str] = []
    if isinstance(md_paths, pathlib.Path):
        raw_items = [str(md_paths)]
    elif isinstance(md_paths, str):
        raw_items = _split_md_path_string(md_paths)
    else:
        for item in md_paths:
            if isinstance(item, pathlib.Path):
                raw_items.append(str(item))
            else:
                raw_items.extend(_split_md_path_string(str(item)))

    explicit_repo = _resolve_repo_dir(repo_dir) if repo_dir is not None else None
    base_dir = explicit_repo if explicit_repo is not None else pathlib.Path.cwd().resolve()
    os_aliases = _os_root_symlink_prefixes()

    def _safe_md_path(cand: pathlib.Path, *, enforce_containment: bool, allow_missing: bool) -> pathlib.Path | None:
        raw_abs = cand if cand.is_absolute() else (base_dir / cand)
        parts = raw_abs.parts
        if parts:
            cur = pathlib.Path(parts[0])
            eff = [idx for idx in range(1, len(parts)) if parts[idx] != '.']
            last_idx = eff[-1] if eff else 0
            for idx in range(1, len(parts)):
                part = parts[idx]
                if part == '.':
                    continue
                if part == '..':
                    cur = cur.parent
                    continue
                cur = cur / part
                is_leaf = (idx == last_idx)
                try:
                    st = os.lstat(cur)
                except FileNotFoundError:
                    if not allow_missing:
                        return None
                    break
                except OSError:
                    return None
                if stat.S_ISLNK(st.st_mode):
                    exempt = (
                        not is_leaf
                        and cur in os_aliases
                        and not (cur == base_dir or cur.is_relative_to(base_dir))
                    )
                    if not exempt:
                        if warnings is not None:
                            warnings.append(f'Skipped symlink Markdown path: {cur}')
                        return None

        norm_abs = pathlib.Path(os.path.abspath(str(raw_abs)))
        try:
            st_leaf = os.lstat(norm_abs)
        except FileNotFoundError:
            if not allow_missing:
                return None
            st_leaf = None
        except OSError:
            return None
        if st_leaf is not None:
            if stat.S_ISLNK(st_leaf.st_mode):
                if warnings is not None:
                    warnings.append(f'Skipped symlink Markdown path: {norm_abs}')
                return None
            if not stat.S_ISREG(st_leaf.st_mode):
                return None

        resolved = norm_abs.resolve()
        if enforce_containment and not resolved.is_relative_to(base_dir):
            if warnings is not None:
                warnings.append(f'Skipped Markdown path outside repository root: {cand}')
            return None
        return resolved

    out: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()
    for token in raw_items:
        tok_p = pathlib.Path(token)
        is_abs_tok = tok_p.is_absolute()
        enforce = (explicit_repo is not None) or (not is_abs_tok)
        if any(ch in token for ch in ('*', '?', '[')):
            if not is_abs_tok and explicit_repo is not None:
                matches = sorted(glob.glob(token, root_dir=str(explicit_repo), recursive=True))
                cands = [explicit_repo / m for m in matches]
            else:
                matches = sorted(glob.glob(token, recursive=True))
                cands = [pathlib.Path(m) for m in matches]
            for cp in cands:
                safe_p = _safe_md_path(cp, enforce_containment=enforce, allow_missing=False)
                if safe_p is not None and safe_p not in seen:
                    seen.add(safe_p)
                    out.append(safe_p)
        else:
            safe_p = _safe_md_path(tok_p, enforce_containment=enforce, allow_missing=True)
            if safe_p is not None and safe_p not in seen:
                seen.add(safe_p)
                out.append(safe_p)
    return out


def run_docs_check(
    md_paths: str | pathlib.Path | Sequence[str | pathlib.Path],
    *,
    include_mermaid: bool = False,
    assets_dir: str | pathlib.Path | None = None,
    repo_dir: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    """Run `ve_sync_md.sync_markdown_files(..., check=True)` and format GitHub CI reports.

    Returns a structured dict containing `ok`, `exit_code`, `out_of_sync`, `errors`,
    `annotations` (`::error ...` workflow commands), `summary_markdown`, and `text_report`.
    """
    expand_warnings: list[str] = []
    resolved_paths = _expand_md_paths(md_paths, repo_dir=repo_dir, warnings=expand_warnings)
    summary = VSM.sync_markdown_files(
        resolved_paths,
        assets_dir=assets_dir,
        include_mermaid=include_mermaid,
        check=True,
    )

    annotations: list[str] = []
    for fres in summary.files:
        file_prop = _escape_gha_prop(str(fres.path))
        for blk in fres.blocks:
            status = blk.get('status')
            line = blk.get('line', 1)
            name = blk.get('name', 'diagram')
            if status == 'out_of_sync':
                reasons = '; '.join(str(r) for r in (blk.get('reasons') or ('out of sync',)))
                msg = _escape_gha_data(
                    f"Diagram '{name}' is out of sync ({reasons}). Run `ve.py --sync-md` to update."
                )
                annotations.append(f'::error file={file_prop},line={line},title=Docs Diagram Drift::{msg}')
            elif status == 'error':
                errs = '; '.join(str(e) for e in (blk.get('errors') or ('invalid diagram block',)))
                msg = _escape_gha_data(f"Diagram '{name}' error: {errs}")
                annotations.append(f'::error file={file_prop},line={line},title=Docs Diagram Error::{msg}')
        if not fres.blocks and fres.errors:
            for err in fres.errors:
                annotations.append(
                    f'::error file={file_prop},title=Docs Diagram Error::{_escape_gha_data(err)}'
                )

    md_lines: list[str] = ['## Docs Diagram Drift Check', '']
    if summary.ok:
        md_lines.append(
            f'All **{summary.total_blocks}** diagram block(s) across '
            f'**{len(summary.files)}** Markdown file(s) are in sync.'
        )
    else:
        md_lines.extend([
            f'Drift detected across **{len(summary.files)}** Markdown file(s) '
            f'({len(summary.out_of_sync)} out-of-sync, {len(summary.errors)} error(s)).',
            '',
            '| File | Blocks | Up-to-date | Out-of-sync | Errors |',
            '| --- | ---: | ---: | ---: | ---: |',
        ])
        for fres in summary.files:
            md_lines.append(
                f'| {_escape_md_code_html(fres.path.name)} | {fres.total_blocks} | '
                f'{fres.skipped} | {len(fres.out_of_sync)} | {len(fres.errors)} |'
            )
        if summary.out_of_sync:
            md_lines.extend(['', '### Out-of-Sync Diagrams', ''])
            for item in summary.out_of_sync:
                md_lines.append(f'- {_escape_md_inline(item)}')
        if summary.errors:
            md_lines.extend(['', '### Errors', ''])
            for err in summary.errors:
                md_lines.append(f'- {_escape_md_inline(err)}')
        md_lines.extend([
            '',
            'Fix locally by running: `python3 scripts/ve.py --sync-md <your-docs.md>`',
        ])

    return {
        'ok': summary.ok,
        'exit_code': summary.exit_code,
        'total_files': len(summary.files),
        'total_blocks': summary.total_blocks,
        'up_to_date': summary.skipped,
        'out_of_sync': list(summary.out_of_sync),
        'errors': list(summary.errors),
        'warnings': list(summary.warnings) + expand_warnings,
        'annotations': annotations,
        'summary_markdown': '\n'.join(md_lines) + '\n',
        'text_report': VSM.format_sync_summary(summary),
        'files': [f.to_dict() for f in summary.files],
    }


# ═══════════════════════════ CLI ENTRYPOINT ═══════════════════════════

def _parse_patterns_arg(raw_patterns: list[str] | None) -> list[str]:
    out: list[str] = []
    for entry in raw_patterns or []:
        for line in str(entry).splitlines():
            for chunk in line.split(','):
                tok = chunk.strip()
                if tok:
                    out.append(tok)
    return out


def _write_github_outputs(
    output_file: pathlib.Path,
    *,
    has_changes: bool,
    has_docs_drift: bool = False,
    comment_path: pathlib.Path | None,
    out_dir: pathlib.Path | None,
    changed_count: int,
) -> None:
    """Append key=value lines safely to `$GITHUB_OUTPUT`."""
    pairs = {
        'has-changes': 'true' if has_changes else 'false',
        'has-docs-drift': 'true' if has_docs_drift else 'false',
        'comment-path': str(comment_path) if comment_path is not None else '',
        'out-dir': str(out_dir) if out_dir is not None else '',
        'changed-count': str(int(changed_count)),
    }
    lines: list[str] = []
    for k, v in pairs.items():
        clean_v = _sanitize_utf8(v).replace('\r', '').replace('\n', '')
        lines.append(f'{k}={clean_v}\n')
    with output_file.open('a', encoding='utf-8') as fh:
        fh.writelines(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='ve_pr_bot.py',
        description='PR Architecture Diff Bot & Docs Diagram Drift Gate for drawing-excalidraw-figures.',
    )
    parser.add_argument(
        '--mode',
        choices=_ALLOWED_MODES,
        default='pr-diff',
        help='Execution mode: pr-diff (default), docs-check, or both.',
    )
    parser.add_argument('--base', default=None, help='Base git ref (e.g. origin/main or HEAD~1).')
    parser.add_argument('--head', default='HEAD', help='Head git ref (default: HEAD).')
    parser.add_argument('--repo-dir', default=None, help='Path to git repository root (default: cwd).')
    parser.add_argument('--out', default=DEFAULT_OUT_DIR, help=f'Output directory (default: {DEFAULT_OUT_DIR}).')
    parser.add_argument('--render', action='store_true', help='Render diff specs to PNG/SVG via Playwright.')
    parser.add_argument(
        '--style',
        choices=tuple(_vc.STYLES),
        default=None,
        help='Diagram style override (sketch, clean, blueprint).',
    )
    parser.add_argument('--palette', default=None, help='Color palette name or JSON file path.')
    parser.add_argument('--hide-unchanged', action='store_true', help='Omit unchanged nodes from diff diagrams.')
    parser.add_argument(
        '--max-files',
        type=int,
        default=DEFAULT_MAX_FILES,
        help=f'Maximum changed architecture files to process (default: {DEFAULT_MAX_FILES}).',
    )
    parser.add_argument(
        '--patterns',
        action='append',
        default=[],
        help='Additional glob pattern(s) for architecture file discovery (repeatable or comma-separated).',
    )
    parser.add_argument(
        '--image-url-prefix',
        default=None,
        help='Public base URL prefix for rendered diff PNGs inside PR comments.',
    )
    parser.add_argument(
        '--comment-out',
        default=None,
        help='Write the sticky GitHub PR comment Markdown to this path.',
    )
    parser.add_argument(
        '--md-paths',
        nargs='+',
        default=[],
        help='Markdown file paths or globs for --mode docs-check / both.',
    )
    parser.add_argument(
        '--include-mermaid',
        action='store_true',
        help='Also check plain ```mermaid fences in docs-check mode.',
    )
    parser.add_argument(
        '--assets-dir',
        default=None,
        help='Override assets directory for docs-check mode.',
    )
    parser.add_argument(
        '--github-output',
        default=None,
        help='Write GitHub Action outputs (has-changes, has-docs-drift, comment-path, out-dir, changed-count) to file.',
    )
    parser.add_argument(
        '--github-step-summary',
        default=None,
        help='Append Markdown summary to a GitHub Step Summary file.',
    )
    parser.add_argument('--json', action='store_true', help='Emit structured JSON output to stdout.')
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    mode: str = args.mode
    repo_dir = pathlib.Path(args.repo_dir).resolve() if args.repo_dir else None
    raw_out_dir = pathlib.Path(args.out) if args.out else None

    pr_report: PrBotReport | None = None
    docs_res: dict[str, Any] | None = None
    fatal_errors: list[str] = []

    if mode in ('pr-diff', 'both'):
        base_ref = (args.base or os.environ.get('GITHUB_BASE_REF') or 'HEAD~1').strip()
        head_ref = (args.head or 'HEAD').strip()
        try:
            pr_report = run_pr_diff(
                base_ref,
                head_ref,
                repo_dir=repo_dir,
                out_dir=raw_out_dir,
                render=bool(args.render),
                style=args.style,
                palette=args.palette,
                hide_unchanged=bool(args.hide_unchanged),
                max_files=int(args.max_files),
                patterns=_parse_patterns_arg(args.patterns),
                image_url_prefix=args.image_url_prefix,
            )
        except (ValueError, Loi, OSError) as exc:
            fatal_errors.append(str(exc))

    if mode in ('docs-check', 'both'):
        md_inputs: list[str] = []
        for entry in args.md_paths or []:
            md_inputs.append(entry)
        if not md_inputs:
            md_inputs = ['README.md', 'docs/**/*.md']
        try:
            docs_res = run_docs_check(
                md_inputs,
                include_mermaid=bool(args.include_mermaid),
                assets_dir=args.assets_dir,
                repo_dir=repo_dir,
            )
        except (ValueError, Loi, OSError) as exc:
            fatal_errors.append(str(exc))

    # Re-format combined comment if `both` mode ran both checks, and write comment atomically
    comment_path: pathlib.Path | None = None
    comment_body: str | None = None
    if pr_report is not None:
        if docs_res is not None:
            pr_report.comment_markdown = format_pr_comment(
                pr_report,
                image_url_prefix=args.image_url_prefix,
                docs_result=docs_res,
            )
        comment_body = pr_report.comment_markdown
    elif docs_res is not None:
        comment_body = f'{STICKY_MARKER}\n{docs_res["summary_markdown"]}'

    if args.comment_out and comment_body is not None:
        try:
            cp = _validate_no_symlink_path(args.comment_out, repo_root=repo_dir, label='comment_out')
            cp.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_text(cp, comment_body, label='PR comment output')
            if pr_report is not None:
                pr_report.comment_path = cp
            comment_path = cp
        except (ValueError, OSError) as exc:
            fatal_errors.append(str(exc))

    has_docs_drift = bool(docs_res is not None and not docs_res.get('ok', True))
    resolved_out_for_output = pr_report.out_dir if pr_report is not None else (
        raw_out_dir.resolve() if raw_out_dir is not None and not raw_out_dir.is_symlink() else None
    )

    # Write GitHub Action outputs if requested
    if args.github_output:
        gh_out = pathlib.Path(args.github_output)
        gh_out.parent.mkdir(parents=True, exist_ok=True)
        _write_github_outputs(
            gh_out,
            has_changes=bool(pr_report.has_changes) if pr_report is not None else False,
            has_docs_drift=has_docs_drift,
            comment_path=comment_path,
            out_dir=resolved_out_for_output,
            changed_count=pr_report.changed_count if pr_report is not None else 0,
        )

    # Append GitHub Step Summary if requested
    if args.github_step_summary:
        summary_file = pathlib.Path(args.github_step_summary)
        summary_file.parent.mkdir(parents=True, exist_ok=True)
        chunks: list[str] = []
        if pr_report is not None:
            chunks.append(pr_report.comment_markdown)
        elif docs_res is not None:
            chunks.append(docs_res['summary_markdown'])
        if chunks:
            with summary_file.open('a', encoding='utf-8') as fh:
                fh.write('\n'.join(chunks) + '\n')

    # Determine exit code
    overall_ok = not fatal_errors
    if pr_report is not None and not pr_report.ok:
        overall_ok = False
    if docs_res is not None and not docs_res['ok']:
        overall_ok = False

    if args.json:
        payload: dict[str, Any] = {
            'ok': overall_ok,
            'mode': mode,
            'errors': fatal_errors,
        }
        if pr_report is not None:
            payload['prDiff'] = pr_report.to_dict()
            payload['hasChanges'] = pr_report.has_changes
            payload['changedCount'] = pr_report.changed_count
            payload['commentPath'] = str(comment_path) if comment_path is not None else None
        if docs_res is not None:
            payload['docsCheck'] = docs_res
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for err in fatal_errors:
            print(f'✗ {err}', file=sys.stderr)
        if pr_report is not None:
            if not pr_report.files:
                print(f'✓ pr-diff ({pr_report.base_ref}..{pr_report.head_ref}): 0 architecture files changed')
            else:
                print(
                    f"{'✓' if pr_report.ok else '✗'} pr-diff ({pr_report.base_ref}..{pr_report.head_ref}): "
                    f'{len(pr_report.files)} file(s), {pr_report.changed_count} with architectural changes'
                )
                for item in pr_report.files:
                    if item.error:
                        print(f'  ✗ {item.path}: {item.error}')
                    elif item.summary is not None:
                        print(f'  • [{item.status}] {item.path} ({item.fmt}): {item.summary.headline()}')
                    for rerr in item.render_errors:
                        print(f'    ✗ render: {rerr}')
                if comment_path is not None:
                    print(f'  → comment: {comment_path}')
        if docs_res is not None:
            for ann in docs_res.get('annotations') or []:
                print(ann)
            print(docs_res['text_report'])

    return 0 if overall_ok else 1


__all__ = [
    'STICKY_MARKER',
    'DEFAULT_OUT_DIR',
    'DEFAULT_MAX_FILES',
    'ChangedArchFile',
    'PrFileDiff',
    'PrBotReport',
    '_validate_git_ref',
    '_validate_git_path',
    'find_changed_arch_files',
    'run_pr_diff',
    'format_pr_comment',
    'run_docs_check',
    'build_arg_parser',
    'main',
]


if __name__ == '__main__':
    raise SystemExit(main())
