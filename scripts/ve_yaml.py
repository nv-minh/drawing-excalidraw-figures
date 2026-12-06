"""Hardened zero-dependency pure-Python YAML 1.1/1.2 subset parser.

Pure Python 3.11+ stdlib only (zero external dependencies).

Security & resource caps:
  - `MAX_INPUT_BYTES = 4 * 1024 * 1024` (4 MiB input size cap)
  - `MAX_YAML_DEPTH = 64` (container & recursion depth cap)
  - `MAX_ALIAS_NODES = 50_000` (cumulative alias / merge expansion node budget)

Supported features:
  - Single- and multi-document YAML streams (`---` / `...`), plus fast JSON path
  - Mappings, sequences, nested mixed structures, and inline/multi-line flow `{...}` / `[...]`
  - Block scalars (`|`, `>`, `|-`, `>-`, `|+`, `>+`, and explicit indent indicators like `|2`)
  - Anchors (`&a`), aliases (`*a`), and YAML 1.1 merge keys (`<<`) across:
      * Single mapping merge (`<<: *a`)
      * Flow sequence merge (`<<: [*a, *b]`)
      * Block sequence merge (`<<:\n  - *a\n  - *b`)
      * Merge key as first or sibling key of a sequence-item mapping (`- <<: *a\n  name: api`)
      * Flow mapping merge (`{<<: *a, name: api}`)
  - Linear-time scanning using precompiled regexes (`pattern.match(s, pos)`) with zero
    quadratic string slicing.
"""
from __future__ import annotations

import json
import re
import textwrap
from collections import OrderedDict
from typing import Any

MAX_INPUT_BYTES = 4 * 1024 * 1024  # 4 MiB cap
MAX_YAML_DEPTH = 64                # Maximum container / parser recursion depth
MAX_ALIAS_NODES = 50_000           # Cumulative YAML alias / merge expansion node budget


class YAMLParseError(ValueError):
    """Raised when YAML input violates size/depth/alias safety caps or cannot be parsed."""


# Precompiled patterns (used with `.match(s, pos)` / `.fullmatch(s)` to avoid quadratic slicing)
_CODE_FENCE_RE = re.compile(r'^```[a-zA-Z0-9_-]*\s*\n(.*?)\n```\s*$', flags=re.S)
_BLOCK_SCALAR_RE = re.compile(r'^([|>])([+-]?[1-9]?|[1-9]?[+-]?)\s*$')
_DOC_START_RE = re.compile(r'^---(?:\s+#.*|\s*)$')
_DOC_END_RE = re.compile(r'^\.\.\.(?:\s+#.*|\s*)$')
_DIRECTIVE_RE = re.compile(r'^%(?:YAML|TAG)\b')
_ANCHOR_ONLY_RE = re.compile(r'&([^\s,\[\]{}]+)')
_ANCHOR_LEAD_RE = re.compile(r'^&([^\s,\[\]{}]+)(?:\s+(.*))?$')
_ANCHOR_PREFIX_RE = re.compile(r'^&([^\s,\[\]{}]+)\s+')
_TYPE_TAG_RE = re.compile(r'^!![a-zA-Z0-9_-]+\s+(.*)$')
_INT_RE = re.compile(r'-?(?:0|[1-9]\d*)')
_FLOAT_RE = re.compile(r'-?(?:0|[1-9]\d*)\.\d+(?:[eE][+-]?\d+)?')
_HEX4_RE = re.compile(r'[0-9a-fA-F]{4}')

_DOUBLE_ESC_MAP: dict[str, str] = {
    'n': '\n',
    'r': '\r',
    't': '\t',
    '\\': '\\',
    '"': '"',
    '/': '/',
}


def _check_input_size(text: str, label: str = 'YAML input') -> None:
    """Enforce `MAX_INPUT_BYTES` cap before parsing untrusted YAML/JSON text."""
    limit = MAX_INPUT_BYTES
    if len(text) > limit or len(text.encode('utf-8')) > limit:
        raise YAMLParseError(f'{label} exceeds maximum allowed size of {limit} bytes')


def _check_nesting_depth(obj: Any, max_depth: int | None = None, label: str = 'YAML') -> None:
    """Iteratively verify container nesting depth does not exceed `max_depth`."""
    limit = MAX_YAML_DEPTH if max_depth is None else max_depth
    stack: list[tuple[Any, int]] = [(obj, 0)]
    while stack:
        cur, depth = stack.pop()
        if depth > limit:
            raise YAMLParseError(f'{label} nesting depth exceeds maximum of {limit}')
        if isinstance(cur, dict):
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))


def _bounded_copy(obj: Any, budget: list[int], *, depth: int = 0) -> Any:
    """Deep-copy a parsed YAML value while enforcing node expansion budget and depth cap."""
    max_depth = MAX_YAML_DEPTH
    max_nodes = MAX_ALIAS_NODES
    if depth > max_depth:
        raise YAMLParseError(f'YAML nesting depth exceeds maximum of {max_depth}')
    budget[0] += 1
    if budget[0] > max_nodes:
        raise YAMLParseError(f'YAML alias expansion exceeds maximum node budget ({max_nodes})')
    if isinstance(obj, OrderedDict):
        out_od: OrderedDict[str, Any] = OrderedDict()
        for k, v in obj.items():
            out_od[k] = _bounded_copy(v, budget, depth=depth + 1)
        return out_od
    if isinstance(obj, dict):
        return {k: _bounded_copy(v, budget, depth=depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_bounded_copy(item, budget, depth=depth + 1) for item in obj]
    return obj


def _apply_yaml_merge(
    target_dict: dict[str, Any],
    merge_val: Any,
    budget: list[int],
    *,
    depth: int = 0,
) -> None:
    """Merge a YAML `<<` value (single dict or sequence of dicts) into `target_dict`.

    Preserves keys already set explicitly in `target_dict`. For sequences of mappings,
    entries are merged left-to-right so earlier entries take precedence over later ones
    per the YAML 1.1 merge key specification.
    """
    if isinstance(merge_val, dict):
        for mk, mv in merge_val.items():
            if mk not in target_dict:
                target_dict[mk] = _bounded_copy(mv, budget, depth=depth)
    elif isinstance(merge_val, list):
        for item in merge_val:
            if isinstance(item, dict):
                for mk, mv in item.items():
                    if mk not in target_dict:
                        target_dict[mk] = _bounded_copy(mv, budget, depth=depth)


def _strip_code_fence(text: str) -> str:
    """Strip an outer markdown ```...``` fence if a caller pasted a fenced snippet."""
    t = text.strip()
    m = _CODE_FENCE_RE.match(t)
    return m.group(1) if m else text


def _strip_yaml_comment(line: str) -> str:
    """Strip trailing `# ...` YAML comment outside single or double quotes."""
    in_sq = False
    in_dq = False
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if in_sq:
            if ch == "'":
                if i + 1 < n and line[i + 1] == "'":
                    i += 2
                    continue
                in_sq = False
        elif in_dq:
            if ch == '\\' and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_dq = False
        else:
            if ch == "'":
                in_sq = True
            elif ch == '"':
                in_dq = True
            elif ch == '#' and (i == 0 or line[i - 1].isspace()):
                return line[:i].rstrip()
        i += 1
    return line.rstrip()


def _split_top_level(s: str, sep_ch: str) -> list[str]:
    """Split `s` on `sep_ch` outside single/double quotes and nested `[]`, `{}`, `()`."""
    parts: list[str] = []
    cur: list[str] = []
    in_sq = False
    in_dq = False
    depth = 0
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if in_sq:
            if ch == "'":
                if i + 1 < n and s[i + 1] == "'":
                    cur.append("''")
                    i += 2
                    continue
                in_sq = False
            cur.append(ch)
            i += 1
            continue
        if in_dq:
            if ch == '\\' and i + 1 < n:
                cur.append(ch)
                cur.append(s[i + 1])
                i += 2
                continue
            if ch == '"':
                in_dq = False
            cur.append(ch)
            i += 1
            continue
        if ch == "'":
            in_sq = True
        elif ch == '"':
            in_dq = True
        elif ch in '([{':
            depth += 1
        elif ch in ')]}' and depth > 0:
            depth -= 1
        elif ch == sep_ch and depth == 0:
            parts.append(''.join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    tail = ''.join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _split_yaml_kv(text: str) -> tuple[str, bool, str]:
    """Split a YAML `key: value` line outside quotes and flow brackets.

    Requires `:` at end of string or followed by whitespace (so URLs like `https://...`
    and image refs like `nginx:1.27` do not split falsely).
    """
    in_sq = False
    in_dq = False
    depth = 0
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if in_sq:
            if ch == "'":
                if i + 1 < n and text[i + 1] == "'":
                    i += 2
                    continue
                in_sq = False
        elif in_dq:
            if ch == '\\' and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_dq = False
        else:
            if ch == "'":
                in_sq = True
            elif ch == '"':
                in_dq = True
            elif ch in '[{':
                depth += 1
            elif ch in ']}' and depth > 0:
                depth -= 1
            elif ch == ':' and depth == 0:
                if i + 1 == n or text[i + 1].isspace():
                    return text[:i].strip(), True, text[i + 1:].strip()
        i += 1
    return text.strip(), False, ''


def _flow_delta(s: str) -> int:
    """Compute net bracket depth change (`[`/`{` minus `]`/`}`) outside quotes."""
    in_sq = False
    in_dq = False
    delta = 0
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if in_sq:
            if ch == "'":
                if i + 1 < n and s[i + 1] == "'":
                    i += 2
                    continue
                in_sq = False
        elif in_dq:
            if ch == '\\' and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_dq = False
        else:
            if ch == "'":
                in_sq = True
            elif ch == '"':
                in_dq = True
            elif ch in '[{':
                delta += 1
            elif ch in ']}':
                delta -= 1
        i += 1
    return delta


def _unquote_yaml_double(inner: str) -> str:
    """Unescape common YAML double-quoted escape sequences in linear time."""
    out: list[str] = []
    i, n = 0, len(inner)
    while i < n:
        ch = inner[i]
        if ch == '\\' and i + 1 < n:
            nxt = inner[i + 1]
            mapped = _DOUBLE_ESC_MAP.get(nxt)
            if mapped is not None:
                out.append(mapped)
                i += 2
                continue
            if nxt == 'u' and i + 5 < n:
                m_hex = _HEX4_RE.match(inner, i + 2)
                if m_hex is not None:
                    out.append(chr(int(m_hex.group(0), 16)))
                    i += 6
                    continue
        out.append(ch)
        i += 1
    return ''.join(out)


def parse_yaml_scalar(
    val: str,
    anchors: dict[str, Any] | None = None,
    *,
    is_key: bool = False,
    _depth: int = 0,
    _budget: list[int] | None = None,
) -> Any:
    """Parse a YAML scalar, flow sequence `[...]`, flow mapping `{...}`, or alias `*name`."""
    max_depth = MAX_YAML_DEPTH
    if _depth > max_depth:
        raise YAMLParseError(f'YAML nesting depth exceeds maximum of {max_depth}')
    budget = _budget if _budget is not None else [0]
    s = val.strip()
    if not s:
        return '' if is_key else None
    if not is_key and s in ('null', 'Null', 'NULL', '~'):
        return None

    # Strip optional leading YAML anchor `&anchor `
    anchor_name: str | None = None
    if not is_key and s.startswith('&'):
        m_a = _ANCHOR_LEAD_RE.match(s)
        if m_a:
            anchor_name = m_a.group(1)
            rest = (m_a.group(2) or '').strip()
            if not rest:
                return None
            s = rest

    # Resolve `*alias`
    if not is_key and s.startswith('*'):
        aname = s[1:].strip()
        if anchors is not None and aname in anchors:
            return _bounded_copy(anchors[aname], budget, depth=_depth)
        return s

    # Strip explicit YAML type tags like `!!str `
    if not is_key and s.startswith('!!'):
        m_t = _TYPE_TAG_RE.match(s)
        if m_t:
            s = m_t.group(1).strip()

    res: Any
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        res = _unquote_yaml_double(s[1:-1])
    elif len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        res = s[1:-1].replace("''", "'")
    elif not is_key and s.startswith('[') and s.endswith(']'):
        inner = s[1:-1].strip()
        if not inner:
            res = []
        else:
            res = [
                parse_yaml_scalar(p, anchors, _depth=_depth + 1, _budget=budget)
                for p in _split_top_level(inner, ',')
            ]
    elif not is_key and s.startswith('{') and s.endswith('}'):
        inner = s[1:-1].strip()
        if not inner:
            res = {}
        else:
            out_m: OrderedDict[str, Any] = OrderedDict()
            for part in _split_top_level(inner, ','):
                k, has_kv, v = _split_yaml_kv(part)
                if has_kv:
                    k_val = str(parse_yaml_scalar(k, anchors, is_key=True, _depth=_depth + 1, _budget=budget))
                    if k_val == '<<':
                        merged = parse_yaml_scalar(v, anchors, _depth=_depth + 1, _budget=budget)
                        _apply_yaml_merge(out_m, merged, budget, depth=_depth + 1)
                    else:
                        out_m[k_val] = parse_yaml_scalar(v, anchors, _depth=_depth + 1, _budget=budget)
            res = out_m
    elif is_key:
        res = s
    else:
        low = s.lower()
        if low == 'true':
            res = True
        elif low == 'false':
            res = False
        elif _INT_RE.fullmatch(s):
            res = int(s)
        elif _FLOAT_RE.fullmatch(s):
            res = float(s)
        else:
            res = s

    if anchor_name and anchors is not None:
        anchors[anchor_name] = _bounded_copy(res, budget, depth=_depth)
    return res


def _parse_block_header(m_bs: re.Match[str]) -> tuple[str, str, int | None]:
    """Decode `(style, chomp, explicit_indent)` from a `_BLOCK_SCALAR_RE` match."""
    style = m_bs.group(1)
    mods = m_bs.group(2) or ''
    chomp = 'clip'
    explicit_indent: int | None = None
    for ch in mods:
        if ch == '-':
            chomp = 'strip'
        elif ch == '+':
            chomp = 'keep'
        elif '1' <= ch <= '9':
            explicit_indent = int(ch)
    return style, chomp, explicit_indent


def _fold_block_scalar(
    raw_lines: list[str],
    style: str,
    *,
    chomp: str = 'clip',
    base_indent: int = 0,
    explicit_indent: int | None = None,
) -> str:
    """Format collected YAML block scalar lines (`|` literal or `>` folded)."""
    if not raw_lines:
        return ''
    non_empty = [ln for ln in raw_lines if ln.strip()]
    if not non_empty:
        return '\n' * len(raw_lines) if chomp == 'keep' else ''

    auto_ind = min(len(ln) - len(ln.lstrip(' ')) for ln in non_empty)
    if explicit_indent is not None:
        dedent_n = min(base_indent + explicit_indent, auto_ind)
    else:
        dedent_n = auto_ind

    dedented = [ln[dedent_n:] if len(ln) >= dedent_n else '' for ln in raw_lines]
    trailing_blanks = 0
    while dedented and not dedented[-1].strip():
        dedented.pop()
        trailing_blanks += 1

    if style == '>':
        paras: list[str] = []
        cur: list[str] = []
        for ln in dedented:
            if not ln.strip():
                if cur:
                    paras.append(' '.join(cur))
                    cur = []
                paras.append('')
            else:
                cur.append(ln.strip())
        if cur:
            paras.append(' '.join(cur))
        body = '\n'.join(paras)
    else:
        body = '\n'.join(dedented)

    if chomp == 'keep':
        return body + ('\n' * (1 + trailing_blanks))
    return body


def _strip_leading_anchor(text: str) -> str:
    """Strip a leading `&anchor ` token if present, using precompiled regex match."""
    m = _ANCHOR_PREFIX_RE.match(text)
    return text[m.end():].strip() if m else text


def _tokenize_yaml_docs(text: str) -> list[list[tuple[int, str, str | None]]]:
    """Split raw YAML text into per-document logical lines `(indent, text, block_scalar_or_None)`.

    Handles multi-document `---` / `...` boundaries, block scalars (`|` / `>` with chomp and
    indent indicators), comments `#`, and multi-line flow collections (`[...]` / `{...}`).
    """
    raw_lines = [ln.replace('\t', '  ') for ln in text.splitlines()]
    docs: list[list[tuple[int, str, str | None]]] = []
    cur_doc: list[tuple[int, str, str | None]] = []

    i, n = 0, len(raw_lines)
    while i < n:
        raw = raw_lines[i]
        # Skip YAML directives (`%YAML 1.2`, `%TAG ...`) at column 0
        if not cur_doc and _DIRECTIVE_RE.match(raw):
            i += 1
            continue
        # Document start/end markers at column 0
        if _DOC_START_RE.match(raw):
            if cur_doc:
                docs.append(cur_doc)
                cur_doc = []
            i += 1
            continue
        if _DOC_END_RE.match(raw):
            if cur_doc:
                docs.append(cur_doc)
                cur_doc = []
            i += 1
            continue

        cleaned = _strip_yaml_comment(raw)
        if not cleaned.strip():
            i += 1
            continue

        indent = len(cleaned) - len(cleaned.lstrip(' '))
        body = cleaned.lstrip(' ')
        i += 1

        # Check for block scalar value on `key: |`, `- key: |`, or `- |`
        block_meta: tuple[str, str, int | None] | None = None
        block_parent_ind = indent
        probe = body
        if probe == '-' or probe.startswith('- '):
            item_rest = probe[1:].lstrip(' ')
            item_key_ind = indent + (len(probe) - len(item_rest))
            m_bs = _BLOCK_SCALAR_RE.match(_strip_leading_anchor(item_rest))
            if m_bs:
                block_meta = _parse_block_header(m_bs)
                block_parent_ind = indent
            else:
                _k, has_kv, v_part = _split_yaml_kv(item_rest)
                if has_kv:
                    m_bs2 = _BLOCK_SCALAR_RE.match(_strip_leading_anchor(v_part))
                    if m_bs2:
                        block_meta = _parse_block_header(m_bs2)
                        block_parent_ind = item_key_ind
        else:
            _k, has_kv, v_part = _split_yaml_kv(probe)
            if has_kv:
                m_bs = _BLOCK_SCALAR_RE.match(_strip_leading_anchor(v_part))
                if m_bs:
                    block_meta = _parse_block_header(m_bs)
                    block_parent_ind = indent

        if block_meta is not None:
            b_style, b_chomp, b_explicit = block_meta
            buf: list[str] = []
            while i < n:
                nxt = raw_lines[i]
                if not nxt.strip():
                    buf.append('')
                    i += 1
                    continue
                nxt_ind = len(nxt) - len(nxt.lstrip(' '))
                if nxt_ind <= block_parent_ind:
                    break
                buf.append(nxt)
                i += 1
            cur_doc.append((
                indent,
                body,
                _fold_block_scalar(
                    buf,
                    b_style,
                    chomp=b_chomp,
                    base_indent=block_parent_ind,
                    explicit_indent=b_explicit,
                ),
            ))
            continue

        # Join multi-line flow collections (`[...]` or `{...}` with unclosed bracket depth)
        depth = _flow_delta(body)
        if depth > 0:
            joined = [body]
            while i < n and depth > 0:
                nxt_clean = _strip_yaml_comment(raw_lines[i]).strip()
                i += 1
                if not nxt_clean:
                    continue
                joined.append(nxt_clean)
                depth += _flow_delta(nxt_clean)
            body = ' '.join(joined)

        cur_doc.append((indent, body, None))

    if cur_doc:
        docs.append(cur_doc)
    return docs


def _parse_yaml_doc_lines(lines: list[tuple[int, str, str | None]]) -> Any:
    """Parse one tokenized YAML document into nested Python dicts/lists/scalars."""
    if not lines:
        return None
    anchors: dict[str, Any] = {}
    alias_budget: list[int] = [0]
    n = len(lines)
    max_depth = MAX_YAML_DEPTH

    def _is_list_line(txt: str) -> bool:
        return txt == '-' or txt.startswith('- ')

    def _has_nested_value(pos: int, key_ind: int) -> bool:
        return pos < n and (
            lines[pos][0] > key_ind
            or (lines[pos][0] == key_ind and _is_list_line(lines[pos][1]))
        )

    def _parse_mapping_entry_into(
        target: OrderedDict[str, Any],
        k_raw: str,
        v_raw: str,
        bs: str | None,
        pos: int,
        key_ind: int,
        depth: int,
    ) -> int:
        k_clean = str(parse_yaml_scalar(k_raw, anchors, is_key=True, _depth=depth + 1, _budget=alias_budget))
        if k_clean == '<<':
            if v_raw:
                merged = parse_yaml_scalar(v_raw, anchors, _depth=depth + 1, _budget=alias_budget)
            elif _has_nested_value(pos, key_ind):
                merged, pos = _parse_block(pos, lines[pos][0], depth + 1)
            else:
                merged = None
            _apply_yaml_merge(target, merged, alias_budget, depth=depth + 1)
            return pos

        if bs is not None:
            m_anc = _ANCHOR_PREFIX_RE.match(v_raw.strip())
            if m_anc:
                anchors[m_anc.group(1)] = bs
            target[k_clean] = bs
            return pos

        if v_raw:
            m_anc = _ANCHOR_ONLY_RE.fullmatch(v_raw.strip())
            if m_anc and _has_nested_value(pos, key_ind):
                sub_v, pos = _parse_block(pos, lines[pos][0], depth + 1)
                anchors[m_anc.group(1)] = _bounded_copy(sub_v, alias_budget, depth=depth + 1)
                target[k_clean] = sub_v
            else:
                target[k_clean] = parse_yaml_scalar(v_raw, anchors, _depth=depth + 1, _budget=alias_budget)
            return pos

        if _has_nested_value(pos, key_ind):
            sub_v, pos = _parse_block(pos, lines[pos][0], depth + 1)
            target[k_clean] = sub_v
        else:
            target[k_clean] = None
        return pos

    def _parse_mapping_into(
        mapping: OrderedDict[str, Any],
        idx: int,
        map_ind: int,
        depth: int,
    ) -> int:
        if depth > max_depth:
            raise YAMLParseError(f'YAML nesting depth exceeds maximum of {max_depth}')
        while idx < n:
            ind, txt, bs = lines[idx]
            if ind < map_ind:
                break
            if ind > map_ind:
                idx += 1
                continue
            if _is_list_line(txt):
                break
            k, has_kv, v = _split_yaml_kv(txt)
            idx += 1
            if not has_kv:
                continue
            idx = _parse_mapping_entry_into(mapping, k, v, bs, idx, map_ind, depth)
        return idx

    def _parse_block(idx: int, min_indent: int, depth: int = 0) -> tuple[Any, int]:
        if depth > max_depth:
            raise YAMLParseError(f'YAML nesting depth exceeds maximum of {max_depth}')
        if idx >= n:
            return None, idx
        first_ind, first_txt, _first_bs = lines[idx]
        if first_ind < min_indent:
            return None, idx

        # Inline flow document at root (e.g. `[a, b]` or `{a: 1}`)
        if (first_txt.startswith('{') and first_txt.endswith('}')) or (
            first_txt.startswith('[') and first_txt.endswith(']')
        ):
            return parse_yaml_scalar(first_txt, anchors, _depth=depth, _budget=alias_budget), idx + 1

        # Sequence block
        if _is_list_line(first_txt):
            arr: list[Any] = []
            list_ind = first_ind
            while idx < n:
                ind, txt, bs = lines[idx]
                if ind < list_ind:
                    break
                if ind > list_ind:
                    # Unexpected deeper indent outside item: advance safely to prevent hang
                    idx += 1
                    continue
                if not _is_list_line(txt):
                    break
                item_raw = txt[1:]
                item_body = item_raw.lstrip(' ')
                item_key_ind = list_ind + 1 + (len(item_raw) - len(item_body))
                idx += 1

                if not item_body:
                    if idx < n and lines[idx][0] > list_ind:
                        val, idx = _parse_block(idx, lines[idx][0], depth + 1)
                        arr.append(val)
                    else:
                        arr.append(None)
                    continue

                if bs is not None and _BLOCK_SCALAR_RE.match(_strip_leading_anchor(item_body)):
                    m_anc = _ANCHOR_PREFIX_RE.match(item_body.strip())
                    if m_anc:
                        anchors[m_anc.group(1)] = bs
                    arr.append(bs)
                    continue

                # Anchor-only sequence item (`- &anc` followed by nested block)
                m_item_anc = _ANCHOR_ONLY_RE.fullmatch(item_body.strip())
                if m_item_anc and idx < n and lines[idx][0] > list_ind:
                    sub_v, idx = _parse_block(idx, lines[idx][0], depth + 1)
                    anchors[m_item_anc.group(1)] = _bounded_copy(sub_v, alias_budget, depth=depth + 1)
                    arr.append(sub_v)
                    continue

                # Nested inline sequence (`- - a`)
                if _is_list_line(item_body):
                    sub_val = parse_yaml_scalar(item_body[1:].strip(), anchors, _depth=depth + 1, _budget=alias_budget)
                    arr.append([sub_val])
                    continue

                k, has_kv, v = _split_yaml_kv(item_body)
                if has_kv and not (item_body.startswith('{') or item_body.startswith('[')):
                    item_dict: OrderedDict[str, Any] = OrderedDict()
                    idx = _parse_mapping_entry_into(item_dict, k, v, bs, idx, item_key_ind, depth)
                    # Consume sibling keys directly into `item_dict` so both `- <<: *a\n  k: 1`
                    # and `- k: 1\n  <<: *a` obey YAML 1.1 merge precedence!
                    if idx < n and lines[idx][0] > list_ind and not _is_list_line(lines[idx][1]):
                        idx = _parse_mapping_into(item_dict, idx, lines[idx][0], depth + 1)
                    arr.append(item_dict)
                else:
                    arr.append(parse_yaml_scalar(item_body, anchors, _depth=depth + 1, _budget=alias_budget))
            return arr, idx

        # Mapping block
        mapping: OrderedDict[str, Any] = OrderedDict()
        idx = _parse_mapping_into(mapping, idx, first_ind, depth)
        return mapping, idx

    parsed, _ = _parse_block(0, lines[0][0], 0)
    return parsed


def parse_yaml_documents(text: str) -> list[Any]:
    """Parse a single- or multi-document YAML (or JSON) string into a list of Python values."""
    if not isinstance(text, str) or not text.strip():
        return []
    _check_input_size(text, 'YAML input')
    unfenced = _strip_code_fence(text)
    # Trim only leading/trailing blank lines before dedenting so line 1 indentation is preserved
    lines_raw = unfenced.splitlines()
    while lines_raw and not lines_raw[0].strip():
        lines_raw.pop(0)
    while lines_raw and not lines_raw[-1].strip():
        lines_raw.pop()
    if not lines_raw:
        return []
    raw = textwrap.dedent('\n'.join(lines_raw))
    raw_stripped = raw.strip()
    if not raw_stripped:
        return []

    # Fast exact JSON path when input is a single JSON document
    if raw_stripped[0] in '{[':
        try:
            parsed_json = json.loads(raw_stripped)
        except json.JSONDecodeError:
            parsed_json = None
        except RecursionError as exc:
            raise YAMLParseError(f'YAML/JSON nesting depth exceeds maximum of {MAX_YAML_DEPTH}') from exc
        else:
            _check_nesting_depth(parsed_json, MAX_YAML_DEPTH, 'YAML/JSON')
            return [parsed_json]

    doc_streams = _tokenize_yaml_docs(raw)
    out: list[Any] = []
    for doc_lines in doc_streams:
        val = _parse_yaml_doc_lines(doc_lines)
        if val is not None:
            out.append(val)
    return out


# Compatibility alias matching `ve_importers_infra.parse_yaml_docs`
parse_yaml_docs = parse_yaml_documents


def parse_yaml(text: str) -> Any:
    """Parse a single YAML (or JSON) document and return the first non-empty value."""
    docs = parse_yaml_documents(text)
    return docs[0] if docs else None


__all__ = [
    'MAX_INPUT_BYTES',
    'MAX_YAML_DEPTH',
    'MAX_ALIAS_NODES',
    'YAMLParseError',
    'parse_yaml',
    'parse_yaml_documents',
    'parse_yaml_docs',
    'parse_yaml_scalar',
]
