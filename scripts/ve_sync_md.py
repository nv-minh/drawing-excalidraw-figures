"""Automatic Markdown Diagram Sync (`ve.py --sync-md docs/*.md`).

Discovers fenced Excalidraw (`excalidraw`, `excalidraw-spec`, `ve`, `ve-spec`) and
opt-in Mermaid (`mermaid`, `mmd`) code blocks inside Markdown files, renders dirty
diagrams in a single warm Playwright dual-page batch, and inserts/updates idempotent
HTML `<picture>` (light/dark PNG) or `<img>` (standalone SVG) blocks wrapped in
`<!-- ve:begin ... -->` / `<!-- ve:end -->` markers.

100% Python 3 stdlib + existing repo modules (`ve_core`, `ve_render`, `ve_importers`,
`ve_schema`). Zero global state mutations.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import hashlib
import html as _html
import json
import os
import pathlib
import re
import stat
import sys
from typing import Callable, Sequence
from urllib.parse import quote as _url_quote

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_core as _vc  # noqa: E402
from ve_core import COT, GOC_WEB, Loi, RenderContext, chet, default_palette as _default_palette  # noqa: E402
import ve_fs_guard as _vfg  # noqa: E402
import ve_importers as _vi  # noqa: E402
import ve_render as _vr  # noqa: E402
import ve_schema as VS  # noqa: E402

# ───────────────────────── Constants & Patterns ─────────────────────────

SPEC_LANGS: frozenset[str] = frozenset({'excalidraw', 'excalidraw-spec', 've', 've-spec'})
MERMAID_LANGS: frozenset[str] = frozenset({'mermaid', 'mmd'})
VALID_FORMATS: tuple[str, ...] = ('png', 'svg')
VALID_DIALECTS: tuple[str, ...] = ('github', 'obsidian', 'slidev', 'marp', 'docusaurus')

_BOOL_ATTR_KEYS: frozenset[str] = frozenset({'collapse', 'transparent', 'frameless'})
_WIN_RESERVED_NAMES: frozenset[str] = frozenset({
    'CON', 'PRN', 'AUX', 'NUL',
    *(f'COM{i}' for i in range(1, 10)),
    *(f'LPT{i}' for i in range(1, 10)),
})

_OPEN_FENCE_RE = re.compile(r'^( {0,3})(`{3,}|~{3,})(.*)$')
_DIRECTIVE_RE = re.compile(r'^[ \t]*<!--\s*ve:(sync|ignore)(?:\s+(.*?))?\s*-->[ \t]*$', re.I)
_MARKER_BEGIN_RE = re.compile(r'^[ \t]*<!--\s*ve:begin(?:\s+(.*?))?\s*-->[ \t]*$', re.I)
_MARKER_END_RE = re.compile(r'^[ \t]*<!--\s*ve:end\s*-->[ \t]*$', re.I)
_DETAILS_OPEN_RE = re.compile(
    r'^[ \t]*<details(?:\s+[^>]*)?>[ \t]*(?:<summary(?:\s+[^>]*)?>.*?</summary>[ \t]*)?$',
    re.I,
)
_SUMMARY_LINE_RE = re.compile(r'^[ \t]*<summary(?:\s+[^>]*)?>.*?</summary>[ \t]*$', re.I)
_DETAILS_CLOSE_RE = re.compile(r'^[ \t]*</details>[ \t]*$', re.I)


# ───────────────────────── Public Data Structures ─────────────────────────

@dataclass
class DiagramBlock:
    """One syncable fenced diagram block discovered in a Markdown document."""

    index: int
    kind: str  # 'excalidraw' | 'mermaid'
    lang: str  # raw lowercased fence language tag
    name: str  # strictly sanitized diagram name ([a-zA-Z0-9_-]+)
    body: str  # raw code inside the fence
    line: int  # 1-based line number of opening fence
    fence_char: str  # '`' or '~'
    fence_len: int
    attrs: dict[str, str] = field(default_factory=dict)
    has_sync_directive: bool = False
    indent: str = ''
    fence_start: int = 0
    fence_end: int = 0
    block_start: int = 0
    block_end: int = 0
    is_collapsed: bool = False
    marker_start: int | None = None
    marker_end: int | None = None
    existing_name: str | None = None
    existing_hash: str | None = None
    marker_error: str | None = None

    @property
    def alt(self) -> str | None:
        return self.attrs.get('alt')

    @property
    def style(self) -> str | None:
        return self.attrs.get('style')

    @property
    def palette(self) -> str | None:
        return self.attrs.get('palette')

    @property
    def format(self) -> str | None:
        return self.attrs.get('format')

    @property
    def target(self) -> str | None:
        return self.attrs.get('target')

    @property
    def dialect(self) -> str | None:
        return self.attrs.get('dialect')

    @property
    def collapse(self) -> bool | None:
        raw = self.attrs.get('collapse')
        return _parse_bool(raw) if raw is not None else None


@dataclass
class SyncFileResult:
    """Per-file outcome returned inside `SyncSummary.files`."""

    path: pathlib.Path
    total_blocks: int = 0
    rendered: int = 0
    updated: int = 0
    skipped: int = 0
    changed: bool = False
    out_of_sync: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    assets: list[pathlib.Path] = field(default_factory=list)
    blocks: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and not self.out_of_sync

    def to_dict(self) -> dict:
        return {
            'path': str(self.path),
            'ok': self.ok,
            'totalBlocks': self.total_blocks,
            'rendered': self.rendered,
            'updated': self.updated,
            'skipped': self.skipped,
            'changed': self.changed,
            'outOfSync': list(self.out_of_sync),
            'planned': list(self.planned),
            'errors': list(self.errors),
            'warnings': list(self.warnings),
            'assets': [str(a) for a in self.assets],
            'blocks': list(self.blocks),
        }


@dataclass
class SyncSummary:
    """Aggregate result across all Markdown files processed by `sync_markdown_files`."""

    files: list[SyncFileResult] = field(default_factory=list)
    total_blocks: int = 0
    rendered: int = 0
    updated: int = 0
    skipped: int = 0
    files_changed: int = 0
    out_of_sync: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    check: bool = False
    dry_run: bool = False

    @property
    def ok(self) -> bool:
        if self.errors:
            return False
        if self.check and self.out_of_sync:
            return False
        return True

    @property
    def exit_code(self) -> int:
        return 0 if self.ok else 1

    def to_dict(self) -> dict:
        return {
            'ok': self.ok,
            'check': self.check,
            'dryRun': self.dry_run,
            'totalBlocks': self.total_blocks,
            'rendered': self.rendered,
            'updated': self.updated,
            'skipped': self.skipped,
            'filesChanged': self.files_changed,
            'outOfSync': list(self.out_of_sync),
            'planned': list(self.planned),
            'errors': list(self.errors),
            'warnings': list(self.warnings),
            'files': [f.to_dict() for f in self.files],
        }


# ───────────────────────── Sanitization & Parsing Helpers ─────────────────────────

def _parse_bool(val: str | bool | None) -> bool | None:
    if isinstance(val, bool):
        return val
    if val is None:
        return None
    s = str(val).strip().lower()
    if s in ('1', 'true', 'yes', 'on'):
        return True
    if s in ('0', 'false', 'no', 'off'):
        return False
    return None


def sanitize_diagram_name(raw: str | None, fallback: str = 'diagram') -> str:
    """Strictly sanitize a diagram name to `[a-zA-Z0-9_-]` with zero path-traversal risk.

    Removes path separators, dots (`..`), control characters, whitespace, and markup.
    Falls back to a sanitized `fallback` when the input reduces to empty.
    """
    def _clean(val: str | None) -> str:
        if not val:
            return ''
        s = str(val).replace('\x00', '').strip()
        # Strip any non-[a-zA-Z0-9_-] runs (including '/', '\\', '.', ':', quotes, spaces)
        s = re.sub(r'[^a-zA-Z0-9_-]+', '-', s)
        s = re.sub(r'-{2,}', '-', s)
        s = s.strip('-_')
        if len(s) > 96:
            s = s[:96].rstrip('-_')
        if s.upper() in _WIN_RESERVED_NAMES:
            s = f'd-{s}'
        return s

    cleaned = _clean(raw)
    if cleaned:
        return cleaned
    fb = _clean(fallback)
    return fb or 'diagram'


def parse_directive_attrs(text: str | None) -> dict[str, str]:
    """Parse `key=value`, `key="quoted value"`, `key='single quoted'`, and bare bool flags."""
    if not text:
        return {}
    s = text.strip()
    if len(s) >= 2 and s[0] == '{' and s[-1] == '}':
        s = s[1:-1].strip()
    attrs: dict[str, str] = {}
    i = 0
    n = len(s)
    while i < n:
        while i < n and (s[i].isspace() or s[i] == ','):
            i += 1
        if i >= n:
            break
        # Read key token
        key_start = i
        while i < n and (s[i].isalnum() or s[i] in ('_', '-')):
            i += 1
        key = s[key_start:i].lower()
        if not key:
            # Skip unexpected token up to next whitespace or comma
            while i < n and not s[i].isspace() and s[i] != ',':
                i += 1
            continue
        while i < n and s[i] in (' ', '\t'):
            i += 1
        if i < n and s[i] == '=':
            i += 1
            while i < n and s[i] in (' ', '\t'):
                i += 1
            if i >= n:
                attrs[key] = ''
                break
            if s[i] in ('"', "'"):
                q = s[i]
                i += 1
                buf: list[str] = []
                while i < n:
                    ch = s[i]
                    if ch == '\\' and i + 1 < n and s[i + 1] in (q, '\\'):
                        buf.append(s[i + 1])
                        i += 2
                        continue
                    if ch == q:
                        i += 1
                        break
                    buf.append(ch)
                    i += 1
                attrs[key] = ''.join(buf)
            else:
                val_start = i
                while i < n and not s[i].isspace() and s[i] != ',':
                    i += 1
                attrs[key] = s[val_start:i]
        elif key in _BOOL_ATTR_KEYS:
            attrs[key] = 'true'
    return attrs


def _split_info_string(info: str) -> tuple[str, dict[str, str]]:
    """Split a Markdown fence info string into `(lowercased_lang, attrs_dict)`."""
    s = info.strip()
    if not s:
        return '', {}
    m = re.match(r'^([^\s{]+)(.*)$', s)
    if not m:
        return '', {}
    lang = m.group(1).strip().lower()
    rest = m.group(2).strip()
    return lang, parse_directive_attrs(rest) if rest else {}


def _peek_json_name(body: str) -> str | None:
    """Extract top-level JSON `"name"` from a spec body if valid JSON object, else None."""
    try:
        data = json.loads(body)
    except Exception:
        return None
    if isinstance(data, dict):
        val = data.get('name')
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


@dataclass
class _LineInfo:
    index: int        # 0-based line index
    start: int        # char offset of line start
    content_end: int  # char offset before EOL
    end: int          # char offset after EOL
    text: str         # line text without EOL
    eol: str          # '\r\n', '\n', or ''


def _index_lines(text: str) -> list[_LineInfo]:
    out: list[_LineInfo] = []
    pos = 0
    for idx, raw in enumerate(text.splitlines(keepends=True)):
        if raw.endswith('\r\n'):
            eol = '\r\n'
            body = raw[:-2]
        elif raw.endswith('\n'):
            eol = '\n'
            body = raw[:-1]
        elif raw.endswith('\r'):
            eol = '\r'
            body = raw[:-1]
        else:
            eol = ''
            body = raw
        end = pos + len(raw)
        out.append(_LineInfo(idx, pos, end - len(eol), end, body, eol))
        pos = end
    return out


def _detect_eol(text: str) -> str:
    return '\r\n' if '\r\n' in text else '\n'


def _is_closing_fence(line_text: str, fence_char: str, fence_len: int) -> bool:
    m = re.match(r'^ {0,3}(`{3,}|~{3,})[ \t]*$', line_text)
    if not m:
        return False
    tok = m.group(1)
    return tok[0] == fence_char and len(tok) >= fence_len


def parse_markdown_blocks(
    md_text: str,
    *,
    include_mermaid: bool = False,
    md_stem: str | None = None,
) -> list[DiagramBlock]:
    """Scan Markdown text for syncable fenced diagram blocks.

    Supports both ```` ``` ```` and `~~~` fences of arbitrary length (>= 3), respecting
    CommonMark fence length/character matching so nested fences inside 4-backtick
    documentation blocks are never misparsed.
    """
    lines = _index_lines(md_text)
    n = len(lines)
    blocks: list[DiagramBlock] = []
    used_names: set[str] = set()
    safe_stem = sanitize_diagram_name(md_stem, fallback='diagram') if md_stem else None

    pending_sync_attrs: dict[str, str] | None = None
    pending_ignore = False
    details_open_idx: int | None = None

    i = 0
    while i < n:
        ln = lines[i]
        stripped = ln.text.strip()

        # Blank lines preserve pending directive / details context
        if not stripped:
            i += 1
            continue

        # Directive comment (`<!-- ve:sync ... -->` or `<!-- ve:ignore -->`)
        m_dir = _DIRECTIVE_RE.match(ln.text)
        if m_dir:
            verb = m_dir.group(1).lower()
            if verb == 'ignore':
                pending_ignore = True
                pending_sync_attrs = None
            else:
                pending_ignore = False
                pending_sync_attrs = parse_directive_attrs(m_dir.group(2))
            i += 1
            continue

        # Optional `<details>` / `<summary>` wrapper directly before a collapsed diagram fence
        if _DETAILS_OPEN_RE.match(ln.text):
            details_open_idx = i
            i += 1
            continue
        if details_open_idx is not None and _SUMMARY_LINE_RE.match(ln.text):
            i += 1
            continue

        # Check for fenced code block opener (CommonMark: 0-3 spaces, >=3 ` or ~)
        m_open = _OPEN_FENCE_RE.match(ln.text)
        if m_open:
            indent, fence_tok, raw_info = m_open.group(1), m_open.group(2), m_open.group(3)
            fence_char = fence_tok[0]
            fence_len = len(fence_tok)
            # CommonMark: info string of a backtick fence cannot contain backticks
            if fence_char == '`' and '`' in raw_info:
                pending_sync_attrs = None
                pending_ignore = False
                details_open_idx = None
                i += 1
                continue

            # Consume pending directives for this fence
            cur_sync_attrs = pending_sync_attrs
            cur_ignore = pending_ignore
            cur_details_open = details_open_idx
            pending_sync_attrs = None
            pending_ignore = False
            details_open_idx = None

            # Find matching closing fence
            close_idx: int | None = None
            j = i + 1
            while j < n:
                if _is_closing_fence(lines[j].text, fence_char, fence_len):
                    close_idx = j
                    break
                j += 1

            if close_idx is None:
                # Unclosed fence runs to EOF per CommonMark — do not sync or misparse inside it
                break

            lang, info_attrs = _split_info_string(raw_info)
            is_spec = lang in SPEC_LANGS
            is_mermaid = lang in MERMAID_LANGS
            has_sync_directive = cur_sync_attrs is not None
            should_sync = (
                not cur_ignore
                and (is_spec or (is_mermaid and (has_sync_directive or include_mermaid)))
            )

            if not should_sync:
                i = close_idx + 1
                continue

            kind = 'mermaid' if is_mermaid else 'excalidraw'
            body = ''.join(
                lines[k].text + (lines[k].eol if k < close_idx - 1 else '')
                for k in range(i + 1, close_idx)
            )
            merged_attrs: dict[str, str] = {}
            if cur_sync_attrs:
                merged_attrs.update(cur_sync_attrs)
            merged_attrs.update(info_attrs)

            block_num = len(blocks) + 1
            default_name = f'{safe_stem}-diagram-{block_num}' if safe_stem else f'diagram-{block_num}'
            raw_name = merged_attrs.get('name')
            if not raw_name and kind == 'excalidraw':
                raw_name = _peek_json_name(body)
            base_name = sanitize_diagram_name(raw_name, fallback=default_name)
            final_name = base_name
            suffix_n = 2
            while final_name in used_names:
                final_name = f'{base_name}-{suffix_n}'
                suffix_n += 1
            used_names.add(final_name)

            fence_start = ln.start
            fence_end = lines[close_idx].content_end
            block_start = fence_start
            block_end = fence_end
            is_collapsed = False
            after_idx = close_idx + 1

            # Check whether this fence is already wrapped in `<details>...</details>`
            if cur_details_open is not None:
                k = after_idx
                while k < n and not lines[k].text.strip():
                    k += 1
                if k < n and _DETAILS_CLOSE_RE.match(lines[k].text):
                    is_collapsed = True
                    block_start = lines[cur_details_open].start
                    block_end = lines[k].content_end
                    after_idx = k + 1

            # Check for an immediately following `<!-- ve:begin ... --> ... <!-- ve:end -->`
            marker_start: int | None = None
            marker_end: int | None = None
            existing_name: str | None = None
            existing_hash: str | None = None
            marker_error: str | None = None
            next_i = after_idx

            scan = after_idx
            while scan < n and not lines[scan].text.strip():
                scan += 1
            if scan < n:
                m_begin = _MARKER_BEGIN_RE.match(lines[scan].text)
                if m_begin:
                    b_attrs = parse_directive_attrs(m_begin.group(1))
                    existing_name = b_attrs.get('name')
                    existing_hash = b_attrs.get('hash')
                    end_idx: int | None = None
                    k = scan + 1
                    while k < n:
                        if _MARKER_END_RE.match(lines[k].text):
                            end_idx = k
                            break
                        if _MARKER_BEGIN_RE.match(lines[k].text):
                            break
                        k += 1
                    if end_idx is not None:
                        marker_start = lines[scan].start
                        marker_end = lines[end_idx].content_end
                        next_i = end_idx + 1
                    else:
                        marker_error = f"unclosed '<!-- ve:begin -->' marker at line {scan + 1}"
                        next_i = scan + 1

            blocks.append(DiagramBlock(
                index=block_num,
                kind=kind,
                lang=lang,
                name=final_name,
                body=body,
                line=i + 1,
                fence_char=fence_char,
                fence_len=fence_len,
                attrs=merged_attrs,
                has_sync_directive=has_sync_directive,
                indent=indent,
                fence_start=fence_start,
                fence_end=fence_end,
                block_start=block_start,
                block_end=block_end,
                is_collapsed=is_collapsed,
                marker_start=marker_start,
                marker_end=marker_end,
                existing_name=existing_name,
                existing_hash=existing_hash,
                marker_error=marker_error,
            ))
            i = next_i
            continue

        # Any other non-blank prose line clears pending directives/details context
        pending_sync_attrs = None
        pending_ignore = False
        details_open_idx = None
        i += 1

    return blocks


# ───────────────────────── Hashing & HTML Emission ─────────────────────────

def compute_block_hash(kind: str, body: str, options: dict[str, object]) -> str:
    """Compute a 12-hex-char SHA-256 hash over `(kind, normalized_body, normalized_options)`."""
    norm_body = body.replace('\r\n', '\n').replace('\r', '\n')
    payload = json.dumps(
        [kind, norm_body, options],
        sort_keys=True,
        ensure_ascii=False,
        separators=(',', ':'),
    )
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]


def _escape_attr_text(val: str) -> str:
    """Escape HTML attribute text cleanly (normalizing newlines to spaces)."""
    clean = re.sub(r'[\r\n]+', ' ', str(val)).strip()
    return _html.escape(clean, quote=True)


def _escape_attr_url(rel_posix_path: str) -> str:
    """URL-encode unsafe characters (spaces/quotes/angles) and HTML-escape a relative path."""
    quoted = _url_quote(str(rel_posix_path), safe='/._-~')
    return _html.escape(quoted, quote=True)


def _escape_md_alt(val: str) -> str:
    """Escape alt text for Markdown `![alt](src)` embeds (XSS-safe & bracket-safe)."""
    clean = re.sub(r'[\r\n]+', ' ', str(val)).strip()
    escaped = _html.escape(clean, quote=True)
    return escaped.replace('[', '\\[').replace(']', '\\]')


def _escape_obsidian_target(rel_posix_path: str) -> str:
    """Sanitize a relative POSIX asset path for an Obsidian `![[...]]` wikilink embed."""
    clean = re.sub(r'[\x00-\x1f\x7f\[\]|<>`"\']+', '', str(rel_posix_path)).strip()
    return clean


_DIGEST_RE = re.compile(r'[0-9a-fA-F]{8,64}')


def render_marker_html(
    *,
    name: str,
    digest: str,
    alt: str,
    fmt: str,
    light_src: str | None = None,
    dark_src: str | None = None,
    svg_src: str | None = None,
    eol: str = '\n',
    indent: str = '',
    dialect: str = 'github',
) -> str:
    """Build the idempotent `<!-- ve:begin ... -->` ... `<!-- ve:end -->` embed snippet.

    Supported dialects:
      - `'github'` (default): `<picture>` dark/light media sources or `<img alt=... src=...>`
      - `'obsidian'`: `![[path]]` Obsidian wikilink embed
      - `'slidev'`: `<img src="..." alt="..." class="mx-auto max-h-96 ..." />`
      - `'marp'`: `![w:900 center ...](path)` Marp slide image directive
      - `'docusaurus'`: `<ThemedImage alt="..." sources={{ light: '...', dark: '...' }} />`
    """
    if not isinstance(digest, str) or not _DIGEST_RE.fullmatch(digest):
        raise ValueError(f'invalid digest {digest!r}: expected 8-64 hex characters')
    eff_dialect = str(dialect or 'github').strip().lower()
    if eff_dialect not in VALID_DIALECTS:
        raise ValueError(f"unsupported dialect {dialect!r} (use: {' '.join(VALID_DIALECTS)})")

    safe_name = sanitize_diagram_name(name)
    esc_alt = _escape_attr_text(alt)
    begin = f'{indent}<!-- ve:begin name="{safe_name}" hash="{digest}" -->'
    end = f'{indent}<!-- ve:end -->'

    raw_svg = svg_src or f'diagrams/{safe_name}.svg'
    raw_dark = dark_src or f'diagrams/{safe_name}-dark.png'
    raw_light = light_src or f'diagrams/{safe_name}-light.png'

    if eff_dialect == 'obsidian':
        obs_target = _escape_obsidian_target(raw_svg if fmt == 'svg' else raw_light)
        body_lines = [f'{indent}![[{obs_target}]]']
    elif eff_dialect == 'slidev':
        if fmt == 'svg':
            esc_svg = _escape_attr_url(raw_svg)
            body_lines = [f'{indent}<img src="{esc_svg}" alt="{esc_alt}" class="mx-auto max-h-96" />']
        else:
            esc_light = _escape_attr_url(raw_light)
            esc_dark = _escape_attr_url(raw_dark)
            body_lines = [
                f'{indent}<img src="{esc_light}" alt="{esc_alt}" class="mx-auto max-h-96 dark:hidden" />',
                f'{indent}<img src="{esc_dark}" alt="{esc_alt}" class="mx-auto max-h-96 hidden dark:block" />',
            ]
    elif eff_dialect == 'marp':
        esc_md_alt = _escape_md_alt(alt)
        esc_src = _escape_attr_url(raw_svg if fmt == 'svg' else raw_light)
        alt_part = f' {esc_md_alt}' if esc_md_alt else ''
        body_lines = [f'{indent}![w:900 center{alt_part}]({esc_src})']
    elif eff_dialect == 'docusaurus':
        if fmt == 'svg':
            esc_svg = _escape_attr_url(raw_svg)
            l_val = d_val = esc_svg
        else:
            l_val = _escape_attr_url(raw_light)
            d_val = _escape_attr_url(raw_dark)
        body_lines = [
            f'{indent}<ThemedImage',
            f'{indent}  alt="{esc_alt}"',
            f'{indent}  sources={{{{',
            f"{indent}    light: '{l_val}',",
            f"{indent}    dark: '{d_val}',",
            f'{indent}  }}}}',
            f'{indent}/>',
        ]
    else:
        if fmt == 'svg':
            esc_svg = _escape_attr_url(raw_svg)
            body_lines = [f'{indent}<img alt="{esc_alt}" src="{esc_svg}">']
        else:
            esc_dark = _escape_attr_url(raw_dark)
            esc_light = _escape_attr_url(raw_light)
            body_lines = [
                f'{indent}<picture>',
                f'{indent}  <source media="(prefers-color-scheme: dark)" srcset="{esc_dark}">',
                f'{indent}  <source media="(prefers-color-scheme: light)" srcset="{esc_light}">',
                f'{indent}  <img alt="{esc_alt}" src="{esc_light}">',
                f'{indent}</picture>',
            ]

    return eol.join([begin, *body_lines, end])


# ───────────────────────── Block Compilation & Asset Planning ─────────────────────────

def _resolve_assets_dir(
    md_path: pathlib.Path,
    assets_dir: str | pathlib.Path | None,
    *,
    root_dir: pathlib.Path | None = None,
) -> pathlib.Path:
    cand: str | pathlib.Path = 'diagrams' if assets_dir is None else assets_dir
    try:
        return _vfg.resolve_confined_path(
            cand,
            base_dir=md_path.parent,
            root_dir=root_dir,
            allow_absolute_without_root=True,
            label='assets directory',
        )
    except ValueError as exc:
        chet(str(exc))


def _rel_posix(target: pathlib.Path, base_dir: pathlib.Path) -> str:
    rel = os.path.relpath(str(target), str(base_dir))
    return pathlib.PurePath(rel).as_posix()


def _resolve_palette_arg(
    raw_pal: str | dict | None,
    base_dir: pathlib.Path,
    *,
    root_dir: pathlib.Path | None = None,
) -> str | dict | None:
    if raw_pal is None or isinstance(raw_pal, dict):
        return raw_pal
    s = str(raw_pal).strip()
    if not s or s in VS.PALETTES:
        return s or None
    if root_dir is not None:
        try:
            resolved = _vfg.resolve_confined_path(
                s,
                base_dir=base_dir,
                root_dir=root_dir,
                allow_absolute_without_root=False,
                label='palette path',
            )
        except ValueError as exc:
            chet(str(exc))
        return str(resolved)
    p = pathlib.Path(s)
    if p.is_absolute():
        try:
            return str(_vfg.validate_no_symlink_path(p, label='palette path'))
        except ValueError as exc:
            chet(str(exc))
    rel = base_dir / s
    if rel.exists() or rel.is_symlink():
        try:
            return str(_vfg.validate_no_symlink_path(rel, label='palette path'))
        except ValueError as exc:
            chet(str(exc))
    if p.exists() or p.is_symlink():
        try:
            return str(_vfg.validate_no_symlink_path(p, label='palette path'))
        except ValueError as exc:
            chet(str(exc))
    return s


def _ensure_within_dir(file_path: pathlib.Path, parent_dir: pathlib.Path) -> pathlib.Path:
    """Verify `file_path` stays strictly inside `parent_dir` and traverses zero symlinks."""
    resolved_parent = parent_dir.resolve()
    try:
        resolved_file = _vfg.validate_no_symlink_path(
            file_path,
            root_dir=resolved_parent,
            label='assets directory file',
        )
    except ValueError as exc:
        chet(f'refusing to write unsafe path inside assets directory: {exc}')
    if resolved_file == resolved_parent:
        chet(f'refusing to write outside assets directory: {file_path}')
    return resolved_file


def _prepare_block_spec_and_ctx(
    block: DiagramBlock,
    md_path: pathlib.Path,
    *,
    default_format: str,
    default_style: str | None,
    default_palette: str | dict | None,
    default_target: str | None,
    default_scale: float,
    collapse_source: bool,
    root_dir: pathlib.Path | None = None,
) -> tuple[dict, RenderContext, str, str, bool]:
    """Parse/import a block's spec and build its isolated `RenderContext` and effective options."""
    base_dir = md_path.parent

    # Format validation
    eff_format = (block.format or default_format or 'png').strip().lower()
    if eff_format not in VALID_FORMATS:
        chet(f"unsupported format '{eff_format}' (use: {' '.join(VALID_FORMATS)})")

    # Parse spec dict
    if block.kind == 'mermaid':
        spec_title = block.attrs.get('title')
        spec_dict = _vi.import_source('mermaid', block.body, title=spec_title)
    else:
        try:
            raw_obj = json.loads(block.body)
        except json.JSONDecodeError as exc:
            chet(f'invalid JSON: {exc}')
        if not isinstance(raw_obj, dict) or not ('elements' in raw_obj or 'extends' in raw_obj):
            chet('excalidraw spec must be a JSON object with "elements" (or "extends")')
        spec_dict = copy.deepcopy(raw_obj)
        # `"name"` is allowed in embedded Markdown specs for diagram naming, but is not a schema key
        spec_dict.pop('name', None)

    # Effective alt text: explicit attr > spec title > spec caption > diagram name
    if 'alt' in block.attrs:
        eff_alt = block.attrs['alt']
    else:
        eff_alt = (
            (spec_dict.get('title') if isinstance(spec_dict.get('title'), str) and spec_dict['title'].strip() else None)
            or (spec_dict.get('caption') if isinstance(spec_dict.get('caption'), str) and spec_dict['caption'].strip() else None)
            or block.name
        )

    # Effective collapse flag
    blk_collapse = block.collapse
    if 'collapse' in block.attrs and blk_collapse is None:
        chet(f"invalid boolean value for collapse='{block.attrs['collapse']}'")
    eff_collapse = collapse_source if blk_collapse is None else blk_collapse

    # Confine embedded spec file paths (`palette`, `extends`, `source`) when `root_dir` is set
    if isinstance(spec_dict.get('palette'), str):
        validated_spec_pal = _resolve_palette_arg(spec_dict['palette'], base_dir, root_dir=root_dir)
        if validated_spec_pal is not None:
            spec_dict['palette'] = validated_spec_pal
    if root_dir is not None:
        for path_key, lbl in (('extends', 'extends path'), ('source', 'source path')):
            raw_v = spec_dict.get(path_key)
            if isinstance(raw_v, str) and raw_v.strip():
                try:
                    _vfg.resolve_confined_path(
                        raw_v,
                        base_dir=base_dir,
                        root_dir=root_dir,
                        allow_absolute_without_root=False,
                        label=lbl,
                    )
                except ValueError as exc:
                    chet(str(exc))

    # Build base_ctx from sync defaults
    base_pal_arg = _resolve_palette_arg(default_palette, base_dir, root_dir=root_dir)
    base_ctx = RenderContext(
        style=default_style or 'sketch',
        target=default_target or 'article',
        palette=base_pal_arg if base_pal_arg is not None else _default_palette(),
        scale=default_scale,
    )

    # Block-level overrides (higher precedence than JSON spec & sync defaults)
    cli_flags: dict[str, object] = {}
    if block.style:
        cli_flags['--style'] = block.style
    if block.target:
        cli_flags['--target'] = block.target
    if 'transparent' in block.attrs:
        bval = _parse_bool(block.attrs['transparent'])
        if bval is None:
            chet(f"invalid boolean value for transparent='{block.attrs['transparent']}'")
        if bval:
            cli_flags['--transparent'] = True
    if 'frameless' in block.attrs:
        bval = _parse_bool(block.attrs['frameless'])
        if bval is None:
            chet(f"invalid boolean value for frameless='{block.attrs['frameless']}'")
        if bval:
            cli_flags['--frameless'] = True
    if eff_format == 'svg':
        cli_flags['--standalone-svg'] = True

    cli_col: int | None = None
    if 'col' in block.attrs:
        raw_col = block.attrs['col'].strip()
        if not raw_col.isdigit() or int(raw_col) <= 0:
            chet(f"col must be a positive integer px width, got '{raw_col}'")
        cli_col = int(raw_col)

    cli_pal: dict | None = None
    if block.palette:
        pal_arg = _resolve_palette_arg(block.palette, base_dir, root_dir=root_dir)
        cli_pal = VS.load_palette(pal_arg, chet)

    eff_scale = default_scale
    if 'scale' in block.attrs:
        try:
            eff_scale = float(block.attrs['scale'])
        except ValueError:
            chet(f"scale must be a number between 0.5 and 4, got '{block.attrs['scale']}'")

    job_ctx = RenderContext.from_spec(
        spec_dict,
        cli_flags=cli_flags,
        cli_col=cli_col,
        cli_pal=cli_pal,
        scale=eff_scale,
        svg_only=(eff_format == 'svg'),
        base_dir=base_dir,
        base_ctx=base_ctx,
    )
    return spec_dict, job_ctx, eff_format, eff_alt, eff_collapse


@dataclass
class _PreparedBlockJob:
    file_idx: int
    block: DiagramBlock
    md_path: pathlib.Path
    assets_dir: pathlib.Path
    spec: dict
    ctx: RenderContext
    fmt: str
    alt: str
    collapse: bool
    digest: str
    expected_marker: str
    target_assets: list[pathlib.Path]
    needs_render: bool
    needs_md_update: bool
    needs_collapse_wrap: bool
    drift_reasons: list[str]
    schema_warnings: list[str]


# ───────────────────────── Public Sync Engine ─────────────────────────

def sync_markdown_files(
    paths: Sequence[str | pathlib.Path],
    *,
    assets_dir: str | pathlib.Path | None = None,
    format: str = 'png',
    dialect: str = 'github',
    include_mermaid: bool = False,
    check: bool = False,
    dry_run: bool = False,
    force: bool = False,
    default_style: str | None = None,
    default_palette: str | dict | None = None,
    collapse_source: bool = False,
    strict: bool = False,
    scale: float = 1.0,
    default_target: str | None = None,
    renderer: Callable | None = None,
    engine_fn: Callable | None = None,
    root_dir: str | pathlib.Path | None = None,
) -> SyncSummary:
    """Sync embedded diagram blocks across one or more Markdown files.

    Parameters
    ----------
    paths:
        Markdown file paths to scan and sync.
    assets_dir:
        Output directory for generated assets. When `None`, defaults to `<md_dir>/diagrams`.
        A relative path is resolved relative to each Markdown file's directory; an absolute
        path is shared across all files with relative POSIX links emitted in Markdown.
    format:
        Default output format: `'png'` (emits dark/light `<picture>`) or `'svg'`
        (emits standalone theme-aware `<img src="...">`).
    include_mermaid:
        When True, syncs all ```` ```mermaid ```` blocks (unless preceded by `<!-- ve:ignore -->`).
        When False, syncs Mermaid blocks only when preceded by `<!-- ve:sync ... -->`.
    check:
        CI verification mode: never modifies files or launches Chromium; records any stale
        or missing rendered blocks/assets in `summary.out_of_sync` (`summary.ok == False`).
    dry_run:
        Validation & planning mode: validates specs and reports planned updates without
        writing files or launching Chromium.
    force:
        Re-render all discovered diagrams even if their hash matches and assets exist.
    default_style / default_palette / default_target / scale:
        Default rendering configuration (overridden by spec JSON and block directives).
    collapse_source:
        When True (or directive `collapse=true`), wraps the fenced source block in
        `<details><summary>Diagram spec</summary>...</details>`.
    strict:
        Treat schema/lint warnings as hard errors.
    renderer:
        Optional injectable render callback `(spec, out_dir, name, ctx) -> dict | None`
        for fast unit testing without Chromium. When `None`, opens a single Playwright
        dual-page session to render all dirty diagrams across all files in one batch.
    """
    summary = SyncSummary(check=bool(check), dry_run=bool(dry_run))
    default_fmt = str(format or 'png').strip().lower()
    if default_fmt not in VALID_FORMATS:
        summary.errors.append(f"unsupported format '{format}' (use: {' '.join(VALID_FORMATS)})")
        return summary
    default_dialect = str(dialect or 'github').strip().lower()
    if default_dialect not in VALID_DIALECTS:
        summary.errors.append(f"unsupported dialect '{dialect}' (use: {' '.join(VALID_DIALECTS)})")
        return summary

    if isinstance(paths, (str, pathlib.Path)):
        paths = [paths]

    root_resolved: pathlib.Path | None = None
    if root_dir is not None:
        try:
            root_resolved = _vfg.validate_no_symlink_path(root_dir, label='root_dir')
        except ValueError as exc:
            summary.errors.append(f'invalid root_dir: {exc}')
            return summary

    # Track per-file text, EOL, and planned jobs across the entire batch
    file_states: list[dict] = []
    dirty_render_jobs: list[_PreparedBlockJob] = []

    for raw_path in paths:
        try:
            md_path = _vfg.validate_no_symlink_path(
                raw_path,
                root_dir=root_resolved,
                label='markdown file',
            )
        except ValueError as exc:
            fallback_p = pathlib.Path(str(raw_path))
            fres = SyncFileResult(path=fallback_p)
            summary.files.append(fres)
            err = f'{fallback_p}: {exc}'
            fres.errors.append(err)
            summary.errors.append(err)
            file_states.append({'md_path': fallback_p, 'text': '', 'eol': '\n', 'bom': '', 'jobs': []})
            continue

        fres = SyncFileResult(path=md_path)
        file_idx = len(summary.files)
        summary.files.append(fres)

        if not md_path.is_file():
            err = f'{md_path}: file not found'
            fres.errors.append(err)
            summary.errors.append(err)
            file_states.append({'md_path': md_path, 'text': '', 'eol': '\n', 'bom': '', 'jobs': []})
            continue

        try:
            raw_text = _vfg.open_readonly_nofollow(md_path).decode('utf-8')
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            err = f'{md_path}: failed to read file: {exc}'
            fres.errors.append(err)
            summary.errors.append(err)
            file_states.append({'md_path': md_path, 'text': '', 'eol': '\n', 'bom': '', 'jobs': []})
            continue

        bom = '\ufeff' if raw_text.startswith('\ufeff') else ''
        md_text = raw_text[1:] if bom else raw_text
        eol = _detect_eol(md_text)
        try:
            md_assets_dir = _resolve_assets_dir(md_path, assets_dir, root_dir=root_resolved)
        except Loi as exc:
            msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
            err = f'{md_path}: {msg}'
            fres.errors.append(err)
            summary.errors.append(err)
            file_states.append({'md_path': md_path, 'text': '', 'eol': '\n', 'bom': '', 'jobs': []})
            continue
        blocks = parse_markdown_blocks(
            md_text,
            include_mermaid=include_mermaid,
            md_stem=md_path.stem,
        )
        fres.total_blocks = len(blocks)
        summary.total_blocks += len(blocks)

        state_jobs: list[_PreparedBlockJob] = []
        file_states.append({
            'md_path': md_path,
            'text': md_text,
            'eol': eol,
            'bom': bom,
            'jobs': state_jobs,
        })

        for blk in blocks:
            if blk.marker_error:
                err = f'{md_path.name}:{blk.line} ({blk.name}): {blk.marker_error}'
                fres.errors.append(err)
                summary.errors.append(err)
                fres.blocks.append({
                    'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                    'status': 'error', 'errors': [blk.marker_error],
                })
                continue

            try:
                spec_dict, job_ctx, eff_fmt, eff_alt, eff_collapse = _prepare_block_spec_and_ctx(
                    blk,
                    md_path,
                    default_format=default_fmt,
                    default_style=default_style,
                    default_palette=default_palette,
                    default_target=default_target,
                    default_scale=scale,
                    collapse_source=collapse_source,
                    root_dir=root_resolved,
                )
            except Loi as exc:
                msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
                err = f'{md_path.name}:{blk.line} ({blk.name}): {msg}'
                fres.errors.append(err)
                summary.errors.append(err)
                fres.blocks.append({
                    'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                    'status': 'error', 'errors': [msg],
                })
                continue

            # Validate spec schema early (pure Python, zero Chromium)
            schema_errs, schema_warns = VS.validate_spec(
                spec_dict, _vc, strict_keys=strict, base_dir=md_path.parent
            )
            if schema_errs:
                for se in schema_errs:
                    err = f'{md_path.name}:{blk.line} ({blk.name}): {se}'
                    fres.errors.append(err)
                    summary.errors.append(err)
                fres.blocks.append({
                    'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                    'status': 'error', 'errors': list(schema_errs),
                })
                continue

            # Compute and validate ALL 4 rendered output paths strictly confined to md_assets_dir
            try:
                _ensure_within_dir(md_assets_dir / f'{blk.name}.excalidraw', md_assets_dir)
                svg_file = _ensure_within_dir(md_assets_dir / f'{blk.name}.svg', md_assets_dir)
                light_file = _ensure_within_dir(md_assets_dir / f'{blk.name}-light.png', md_assets_dir)
                dark_file = _ensure_within_dir(md_assets_dir / f'{blk.name}-dark.png', md_assets_dir)
                if eff_fmt == 'svg':
                    target_assets = [svg_file]
                    svg_rel = _rel_posix(svg_file, md_path.parent)
                    light_rel = None
                    dark_rel = None
                    rel_list = [svg_rel]
                else:
                    target_assets = [light_file, dark_file]
                    light_rel = _rel_posix(light_file, md_path.parent)
                    dark_rel = _rel_posix(dark_file, md_path.parent)
                    svg_rel = None
                    rel_list = [light_rel, dark_rel]
            except Loi as exc:
                msg = str(exc)[2:] if str(exc).startswith('✗ ') else str(exc)
                err = f'{md_path.name}:{blk.line} ({blk.name}): {msg}'
                fres.errors.append(err)
                summary.errors.append(err)
                fres.blocks.append({
                    'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                    'status': 'error', 'errors': [msg],
                })
                continue

            eff_dialect = (blk.dialect or default_dialect or 'github').strip().lower()
            if eff_dialect not in VALID_DIALECTS:
                msg = f"unsupported dialect '{eff_dialect}' (use: {' '.join(VALID_DIALECTS)})"
                err = f'{md_path.name}:{blk.line} ({blk.name}): {msg}'
                fres.errors.append(err)
                summary.errors.append(err)
                fres.blocks.append({
                    'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                    'status': 'error', 'errors': [msg],
                })
                continue

            norm_options = {
                'name': blk.name,
                'format': eff_fmt,
                'alt': eff_alt,
                'assets': rel_list,
                'style': job_ctx.style,
                'palette': job_ctx.palette,
                'target': job_ctx.target,
                'cot': job_ctx.cot,
                'scale': job_ctx.scale,
                'transparent': job_ctx.transparent_png,
                'frameless': job_ctx.frameless_png,
                'standalone_svg': job_ctx.standalone_svg,
            }
            if eff_dialect != 'github':
                norm_options['dialect'] = eff_dialect
            digest = compute_block_hash(blk.kind, blk.body, norm_options)
            expected_marker = render_marker_html(
                name=blk.name,
                digest=digest,
                alt=eff_alt,
                fmt=eff_fmt,
                light_src=light_rel,
                dark_src=dark_rel,
                svg_src=svg_rel,
                eol=eol,
                indent=blk.indent,
                dialect=eff_dialect,
            )

            missing_assets = [
                a for a in target_assets if not a.is_file() or a.stat().st_size == 0
            ]
            hash_matches = (blk.existing_hash == digest)
            marker_exists = (blk.marker_start is not None and blk.marker_end is not None)
            marker_matches = (
                marker_exists
                and md_text[blk.marker_start:blk.marker_end] == expected_marker
            )
            needs_collapse_wrap = bool(eff_collapse and not blk.is_collapsed)

            drift_reasons: list[str] = []
            if not marker_exists:
                drift_reasons.append('missing rendered block')
            elif not hash_matches:
                drift_reasons.append(f'hash mismatch ({blk.existing_hash or "none"} != {digest})')
            elif not marker_matches:
                drift_reasons.append('rendered HTML differs')
            if missing_assets:
                miss_rel = ', '.join(_rel_posix(a, md_path.parent) for a in missing_assets)
                drift_reasons.append(f'missing asset ({miss_rel})')
            if needs_collapse_wrap:
                drift_reasons.append('source block not collapsed in <details>')

            needs_render = bool((force and not check) or not hash_matches or bool(missing_assets))
            needs_md_update = bool(not marker_matches or needs_collapse_wrap)

            job = _PreparedBlockJob(
                file_idx=file_idx,
                block=blk,
                md_path=md_path,
                assets_dir=md_assets_dir,
                spec=spec_dict,
                ctx=job_ctx,
                fmt=eff_fmt,
                alt=eff_alt,
                collapse=eff_collapse,
                digest=digest,
                expected_marker=expected_marker,
                target_assets=target_assets,
                needs_render=needs_render,
                needs_md_update=needs_md_update,
                needs_collapse_wrap=needs_collapse_wrap,
                drift_reasons=drift_reasons,
                schema_warnings=list(schema_warns),
            )
            state_jobs.append(job)

            if not needs_render and not needs_md_update:
                fres.skipped += 1
                summary.skipped += 1
                fres.assets.extend(target_assets)
                fres.blocks.append({
                    'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                    'format': eff_fmt, 'hash': digest, 'status': 'skipped',
                })
                continue

            if check:
                reason_str = '; '.join(drift_reasons) or 'out of sync'
                fres.out_of_sync.append(f'{blk.name}: {reason_str}')
                summary.out_of_sync.append(f'{md_path.name}:{blk.name}: {reason_str}')
                fres.blocks.append({
                    'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                    'format': eff_fmt, 'hash': digest, 'status': 'out_of_sync',
                    'reasons': list(drift_reasons),
                })
                continue

            if dry_run:
                # Validate full pure-Python compilation/lint without launching Chromium
                dry_rec = _vr.render_spec(
                    spec_dict,
                    md_assets_dir,
                    name=blk.name,
                    ctx=job_ctx,
                    standalone=(eff_fmt == 'svg'),
                    dry_run=True,
                    strict=strict,
                    base_dir=md_path.parent,
                    quiet=True,
                    root_dir=root_resolved,
                )
                for w_msg in dry_rec.get('warnings', []):
                    w_full = f'{md_path.name}:{blk.line} ({blk.name}): {w_msg}'
                    fres.warnings.append(w_full)
                    summary.warnings.append(w_full)
                if not dry_rec.get('ok', False):
                    for err_msg in dry_rec.get('errors', ['validation failed']):
                        err = f'{md_path.name}:{blk.line} ({blk.name}): {err_msg}'
                        fres.errors.append(err)
                        summary.errors.append(err)
                    fres.blocks.append({
                        'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                        'format': eff_fmt, 'hash': digest, 'status': 'error',
                        'errors': list(dry_rec.get('errors', [])),
                    })
                    continue

                action = 'would render & update' if needs_render else 'would update markdown'
                reason_str = '; '.join(drift_reasons) if drift_reasons else 'forced'
                fres.updated += 1
                summary.updated += 1
                fres.changed = True
                fres.planned.append(f'{blk.name}: {action} ({reason_str})')
                summary.planned.append(f'{md_path.name}:{blk.name}: {action} ({reason_str})')
                fres.blocks.append({
                    'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                    'format': eff_fmt, 'hash': digest, 'status': 'planned',
                    'reasons': list(drift_reasons),
                })
                continue

            # Normal sync mode: queue dirty render jobs for a single warm batch
            if needs_render:
                dirty_render_jobs.append(job)

    if check or dry_run:
        summary.files_changed = sum(1 for f in summary.files if f.changed)
        return summary

    # ── Render all dirty diagrams in a single batch (Playwright opened at most once!) ──
    render_failed: set[int] = set()  # id(job) for jobs whose rendering failed

    def _handle_render_result(job: _PreparedBlockJob, rec: dict | None) -> None:
        fres = summary.files[job.file_idx]
        blk = job.block
        if rec is None:
            rec = {'ok': True, 'errors': [], 'warnings': []}
        for w_msg in rec.get('warnings', ()):
            w_full = f'{job.md_path.name}:{blk.line} ({blk.name}): {w_msg}'
            fres.warnings.append(w_full)
            summary.warnings.append(w_full)
        if not rec.get('ok', True):
            errs = rec.get('errors') or ['render failed']
            for err_msg in errs:
                err = f'{job.md_path.name}:{blk.line} ({blk.name}): {err_msg}'
                fres.errors.append(err)
                summary.errors.append(err)
            render_failed.add(id(job))
            fres.blocks.append({
                'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                'format': job.fmt, 'hash': job.digest, 'status': 'error',
                'errors': list(errs),
            })
            return
        missing_after = [a for a in job.target_assets if not a.is_file() or a.stat().st_size == 0]
        if missing_after:
            miss_str = ', '.join(str(a) for a in missing_after)
            err = f'{job.md_path.name}:{blk.line} ({blk.name}): renderer did not produce expected asset(s): {miss_str}'
            fres.errors.append(err)
            summary.errors.append(err)
            render_failed.add(id(job))
            fres.blocks.append({
                'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                'format': job.fmt, 'hash': job.digest, 'status': 'error',
                'errors': [err],
            })
            return
        fres.rendered += 1
        summary.rendered += 1

    if dirty_render_jobs:
        if renderer is not None:
            for job in dirty_render_jobs:
                job.assets_dir.mkdir(parents=True, exist_ok=True)
                try:
                    for suf in ('.excalidraw', '.svg', '-light.png', '-dark.png'):
                        _ensure_within_dir(job.assets_dir / f'{job.block.name}{suf}', job.assets_dir)
                    rec = renderer(job.spec, job.assets_dir, job.block.name, job.ctx)
                except (Loi, Exception) as exc:
                    msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                    rec = {'ok': False, 'errors': [msg], 'warnings': []}
                _handle_render_result(job, rec)
        else:
            eng = (engine_fn or _vr._engine)()
            from playwright.sync_api import sync_playwright
            eng._ensure_bundle(prefer_slim=True)

            with sync_playwright() as pw:
                browser = _vr._launch(pw)
                pages_by_scale: dict[float, tuple] = {}
                page_errors: list[str] = []
                try:
                    for job in dirty_render_jobs:
                        job.assets_dir.mkdir(parents=True, exist_ok=True)
                        sc = job.ctx.scale
                        if sc not in pages_by_scale:
                            bctx = browser.new_context(device_scale_factor=sc)
                            exca_pg, preview_pg = _vr._init_browser_pages(
                                bctx, GOC_WEB, eng, page_errors, cot=job.ctx.cot or COT,
                            )
                            pages_by_scale[sc] = (exca_pg, preview_pg, bctx)
                        pages = pages_by_scale[sc]
                        try:
                            for suf in ('.excalidraw', '.svg', '-light.png', '-dark.png'):
                                _ensure_within_dir(job.assets_dir / f'{job.block.name}{suf}', job.assets_dir)
                            rec = _vr.render_spec(
                                job.spec,
                                job.assets_dir,
                                name=job.block.name,
                                ctx=job.ctx,
                                standalone=(job.fmt == 'svg'),
                                strict=strict,
                                base_dir=job.md_path.parent,
                                quiet=True,
                                engine_fn=engine_fn,
                                _pages=pages,
                                root_dir=root_resolved,
                            )
                        except (Loi, Exception) as exc:
                            msg = str(exc)[2:] if isinstance(exc, Loi) and str(exc).startswith('✗ ') else str(exc)
                            if page_errors:
                                msg = f'{msg} | {page_errors[-1][:200]}'
                            rec = {'ok': False, 'errors': [msg], 'warnings': []}
                        _handle_render_result(job, rec)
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

    # ── Apply Markdown edits in reverse offset order per file ──
    for file_idx, state in enumerate(file_states):
        fres = summary.files[file_idx]
        jobs: list[_PreparedBlockJob] = state['jobs']
        if not jobs:
            continue

        md_text: str = state['text']
        eol: str = state['eol']
        edits: list[tuple[int, int, str]] = []

        for job in jobs:
            if not job.needs_render and not job.needs_md_update:
                continue
            if id(job) in render_failed:
                continue

            blk = job.block
            fres.updated += 1
            summary.updated += 1
            fres.assets.extend(job.target_assets)
            fres.blocks.append({
                'name': blk.name, 'kind': blk.kind, 'line': blk.line,
                'format': job.fmt, 'hash': job.digest,
                'status': 'rendered' if job.needs_render else 'updated',
                'assets': [str(a) for a in job.target_assets],
            })

            if not job.needs_md_update:
                continue

            if job.needs_collapse_wrap:
                raw_fence = md_text[blk.fence_start:blk.fence_end]
                ind = blk.indent
                wrapped = (
                    f'{ind}<details>{eol}'
                    f'{ind}<summary>Diagram spec</summary>{eol}{eol}'
                    f'{raw_fence}{eol}{eol}'
                    f'{ind}</details>'
                )
                if blk.marker_start is not None and blk.marker_end is not None:
                    edits.append((blk.fence_start, blk.marker_end, f'{wrapped}{eol}{job.expected_marker}'))
                else:
                    edits.append((blk.fence_start, blk.fence_end, f'{wrapped}{eol}{job.expected_marker}'))
            elif blk.marker_start is not None and blk.marker_end is not None:
                edits.append((blk.marker_start, blk.marker_end, job.expected_marker))
            else:
                edits.append((blk.block_end, blk.block_end, f'{eol}{job.expected_marker}'))

        if edits:
            new_text = md_text
            for start, end, replacement in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
                new_text = new_text[:start] + replacement + new_text[end:]
            if new_text != md_text:
                bom_prefix: str = state.get('bom', '')
                try:
                    _vfg.atomic_write_bytes_nofollow(
                        state['md_path'],
                        (bom_prefix + new_text).encode('utf-8'),
                    )
                except (ValueError, OSError) as exc:
                    err = f"{state['md_path']}: failed to write file safely: {exc}"
                    fres.errors.append(err)
                    summary.errors.append(err)
                else:
                    fres.changed = True
                    summary.files_changed += 1

    return summary


def format_sync_summary(summary: SyncSummary) -> str:
    """Render a concise human-readable CLI report for `SyncSummary`."""
    lines: list[str] = []
    mode_tag = ' (check)' if summary.check else (' (dry-run)' if summary.dry_run else '')
    for f in summary.files:
        status = '✓' if f.ok else '✗'
        parts = [f'{f.total_blocks} block(s)']
        if summary.check:
            parts.append(f'{f.skipped} up-to-date')
            if f.out_of_sync:
                parts.append(f'{len(f.out_of_sync)} out-of-sync')
        elif summary.dry_run:
            parts.append(f'{f.updated} planned')
            parts.append(f'{f.skipped} skipped')
        else:
            parts.append(f'{f.rendered} rendered')
            parts.append(f'{f.updated} updated')
            parts.append(f'{f.skipped} skipped')
        lines.append(f'{status} {f.path.name}{mode_tag}: ' + ' | '.join(parts))
        for item in f.out_of_sync:
            lines.append(f'  ✗ out-of-sync: {item}')
        for item in f.planned:
            lines.append(f'  • plan: {item}')
        for err in f.errors:
            lines.append(f'  ✗ {err}')
        for warn in f.warnings:
            lines.append(f'  • {warn}')
    if not lines:
        lines.append(f'✓ sync-md{mode_tag}: 0 files processed')
    return '\n'.join(lines)
