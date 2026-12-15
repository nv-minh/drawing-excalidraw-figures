"""Compact 1:1 `.ve` Architecture DSL compiler, reverse-emitter, and native multi-format spec loader.

Pure Python 3.11+ stdlib only (zero external dependencies).

Provides:
  - `DSLParseError(ValueError)` — strict syntax/security error with `line` number
  - `parse_dsl(text) -> dict` — compiles `.ve` DSL text into a schema-valid `ve` JSON spec dict
  - `emit_dsl(spec) -> str` — deterministically converts any valid `ve` JSON spec dict into
    clean, readable `.ve` DSL that round-trips cleanly back through `parse_dsl()`
  - `load_spec_file(path, root_dir=None) -> dict` — symlink-confined loader supporting
    `.json`, `.yaml`, `.yml`, and `.ve` specs via `ve_yaml.py` and `ve_fs_guard.py`

Security & DoS caps:
  - `MAX_DSL_BYTES = 4 * 1024 * 1024` (4 MiB UTF-8 input cap)
  - `MAX_DSL_DEPTH = 32` (maximum nesting depth for zones, frames, lists, and maps)
  - `MAX_DSL_ELEMENTS = 5_000` (maximum emitted elements)
  - `MAX_DSL_TOKENS = 200_000` (maximum lexer token budget)
  - Rejects raw `#hex` colors in favor of semantic theme tokens from `engine/theme.py`
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import difflib
import json
import math
import os
import pathlib
import re
import sys
from typing import Any

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

import ve_components as _vcomp  # noqa: E402
import ve_core as _vc  # noqa: E402
import ve_fs_guard as _fsg  # noqa: E402
import ve_schema as _vs  # noqa: E402
import ve_yaml as _vy  # noqa: E402

MAX_DSL_BYTES: int = 4 * 1024 * 1024  # 4 MiB input cap
MAX_SPEC_BYTES: int = MAX_DSL_BYTES
MAX_DSL_DEPTH: int = 32               # Maximum nesting depth
MAX_DSL_ELEMENTS: int = 5_000         # Maximum emitted elements
MAX_DSL_TOKENS: int = 200_000         # Maximum lexer tokens

SUPPORTED_SPEC_EXTENSIONS: tuple[str, ...] = ('.json', '.yaml', '.yml', '.ve')

_HEX_COLOR_RE = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$')
_HEX_LITERAL_RE = re.compile(r'#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b')
_IDENT_SAFE_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_.-]*$')
_HEX4_RE = re.compile(r'[0-9a-fA-F]{4}')

_COLOR_ATTR_KEYS: frozenset[str] = frozenset({
    'color',
    'fill',
    'textColor',
    'labelColor',
    'titleColor',
    'subColor',
    'stepColor',
    'pillColor',
    'pillFill',
    'badgeColor',
    'edgeColor',
    'numColor',
    'reqColor',
    'resColor',
})

_PAIR_ONLY_KEYS: frozenset[str] = frozenset({
    'req',
    'res',
    'reqColor',
    'resColor',
    'reqDashed',
    'resDashed',
    'resWeight',
    'reqHead',
    'resHead',
    'reqStep',
    'resStep',
    'reqPill',
    'resPill',
    'spread',
    'curved',
})

_DIRECTIVE_ORDER: tuple[str, ...] = (
    'title',
    'caption',
    'strategy',
    'layout',
    'layoutGap',
    'layoutRankGap',
    'layoutAlign',
    'style',
    'palette',
    'colorMode',
    'canvasBg',
    'variant',
    'surface',
    'elevation',
    'fontPreset',
    'autoLegend',
    'header',
    'footer',
    'target',
    'iconStyle',
    'elbow',
    'corner',
    'autoRoute',
    'autoSpread',
    'jumps',
    'transparent',
    'frameless',
    'standaloneSvg',
    'animate',
    'source',
    'extends',
    'remove',
    'dimBase',
    'steps',
)

_DIRECTIVE_NAMES: frozenset[str] = frozenset(_DIRECTIVE_ORDER)

_BOOL_DIRECTIVES: frozenset[str] = frozenset({
    'autoRoute',
    'autoSpread',
    'jumps',
    'transparent',
    'frameless',
    'standaloneSvg',
    'dimBase',
})

_NUM_DIRECTIVES: frozenset[str] = frozenset({
    'corner',
    'elevation',
    'layoutGap',
    'layoutRankGap',
})

_STR_DIRECTIVES: frozenset[str] = frozenset({
    'title',
    'caption',
    'strategy',
    'layoutAlign',
    'style',
    'colorMode',
    'canvasBg',
    'variant',
    'surface',
    'fontPreset',
    'autoLegend',
    'header',
    'footer',
    'target',
    'iconStyle',
    'source',
    'extends',
})

_COORDS_OPTIONAL_TYPES: frozenset[str] = frozenset({
    'arrow',
    'line',
    'fanout',
    'fanin',
    'trunk',
    'pair',
    'callout',
    'group',
    'boundary',
    'anchor',
    'donut',
    'brace',
    'bubble',
})

_AUTO_POS_KEYS: frozenset[str] = frozenset({
    'rightOf',
    'leftOf',
    'below',
    'above',
    'alignX',
    'alignY',
    'alignLeft',
    'alignRight',
    'alignTop',
    'alignBottom',
    'centerX',
    'centerY',
    'contains',
    'between',
    'targets',
    'target',
    'for',
    'cx',
    'cy',
    'x1',
    'y1',
    'points',
})

_RELATIVE_DEP_KEYS: tuple[str, ...] = (
    'rightOf',
    'leftOf',
    'below',
    'above',
    'alignX',
    'alignY',
    'alignLeft',
    'alignRight',
    'alignTop',
    'alignBottom',
    'centerX',
    'centerY',
)

# Element types that are cleanly written with shorthand `id[type, ...]`
_NODE_SHORTHAND_TYPES: frozenset[str] = frozenset({
    'box',
    'ellipse',
    'diamond',
    'c4',
    'k8s',
    'cloudsvc',
    'service',
    'db',
    'cache',
    'bucket',
    'queue',
    'pipe',
    'gateway',
    'lb',
    'stack',
    'window',
    'cloud',
    'doc',
    'person',
    'monitor',
    'ai',
    'rack',
    'net',
    'eip',
    'repo',
    'lake',
    'ledger',
    'cluster',
    'bus',
    'uml',
    'state',
    'sticky',
    'card',
    'hexagon',
    'octagon',
    'parallelogram',
    'trapezoid',
    'chevron',
    'stadium',
    'pill',
    'cylinder',
    'banner',
    'actor',
})

_ALL_PRESET_NAMES: frozenset[str] = frozenset(_vcomp.PRESETS) | frozenset(_vcomp.PRESET_ALIASES)
_ALL_TYPE_NAMES: frozenset[str] = frozenset(_vs.TYPE_KEYS)
_EXACT_TYPE_ONLY: frozenset[str] = _ALL_TYPE_NAMES - _ALL_PRESET_NAMES


class DSLParseError(ValueError):
    """Raised when `.ve` DSL text has a syntax error, invalid value, or exceeds safety caps."""

    def __init__(self, message: str, *, line: int | None = None) -> None:
        self.line = line
        prefix = f'Line {line}: ' if line is not None and not message.startswith(f'Line {line}:') else ''
        super().__init__(f'{prefix}{message}')


@dataclass(frozen=True)
class _Tok:
    kind: str   # IDENT, STRING, NUMBER, ARROW, LBRACK, RBRACK, LBRACE, RBRACE, COLON, COMMA, EQ, SEMI, NEWLINE, EOF
    value: Any
    line: int


# ───────────────────────── Lexer ─────────────────────────

_DOUBLE_ESC: dict[str, str] = {
    'n': '\n',
    'r': '\r',
    't': '\t',
    '\\': '\\',
    '"': '"',
    "'": "'",
    '/': '/',
}


def _check_dsl_size(text: str) -> None:
    if not isinstance(text, str):
        raise DSLParseError(f'DSL input must be a string, got {type(text).__name__}', line=1)
    if len(text) > MAX_DSL_BYTES or len(text.encode('utf-8')) > MAX_DSL_BYTES:
        raise DSLParseError(f'DSL input exceeds maximum allowed size of {MAX_DSL_BYTES} bytes', line=1)


def _tokenize(text: str) -> list[_Tok]:
    """Linear-time tokenizer for `.ve` DSL with `#` / `//` comments, quotes, arrows, and line tracking."""
    tokens: list[_Tok] = []
    n = len(text)
    i = 0
    line = 1

    def _emit(kind: str, val: Any, ln: int) -> None:
        if len(tokens) >= MAX_DSL_TOKENS:
            raise DSLParseError(f'DSL token count exceeds maximum budget ({MAX_DSL_TOKENS})', line=ln)
        tokens.append(_Tok(kind, val, ln))

    while i < n:
        ch = text[i]

        # Horizontal whitespace
        if ch in ' \t\r':
            i += 1
            continue

        # Newline
        if ch == '\n':
            _emit('NEWLINE', '\n', line)
            line += 1
            i += 1
            continue

        # `//` line comment
        if ch == '/' and i + 1 < n and text[i + 1] == '/':
            i += 2
            while i < n and text[i] != '\n':
                i += 1
            continue

        # `#` comment OR raw `#hex` literal right after `=` / `:`
        if ch == '#':
            prev_kind = tokens[-1].kind if tokens else None
            if prev_kind in ('EQ', 'COLON') and _HEX_LITERAL_RE.match(text, i):
                m_hex = _HEX_LITERAL_RE.match(text, i)
                assert m_hex is not None
                raise DSLParseError(
                    f"raw hex color '{m_hex.group(0)}' is not allowed; use a semantic theme token "
                    f'(e.g. l4, l3, node, err, warn, muted, ink, soft)',
                    line=line,
                )
            i += 1
            while i < n and text[i] != '\n':
                i += 1
            continue

        # Quoted string (`"..."` or `'...'`)
        if ch in ('"', "'"):
            quote = ch
            start_line = line
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = text[i]
                if c == '\\':
                    if i + 1 >= n:
                        raise DSLParseError('unterminated escape in string literal', line=start_line)
                    nxt = text[i + 1]
                    if nxt in _DOUBLE_ESC:
                        buf.append(_DOUBLE_ESC[nxt])
                        i += 2
                        continue
                    if nxt == 'u' and i + 5 < n:
                        m_u = _HEX4_RE.match(text, i + 2)
                        if m_u is not None:
                            buf.append(chr(int(m_u.group(0), 16)))
                            i += 6
                            continue
                    if nxt == '\n':
                        line += 1
                        i += 2
                        continue
                    buf.append(nxt)
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    closed = True
                    break
                if c == '\n':
                    line += 1
                buf.append(c)
                i += 1
            if not closed:
                raise DSLParseError('unterminated string literal', line=start_line)
            _emit('STRING', ''.join(buf), start_line)
            continue

        # Multi-character arrows (longest first)
        if text.startswith('<-->', i):
            _emit('ARROW', '<-->', line)
            i += 4
            continue
        if text.startswith('-.->', i):
            _emit('ARROW', '-.->', line)
            i += 4
            continue
        if text.startswith('<->', i):
            _emit('ARROW', '<->', line)
            i += 3
            continue
        if text.startswith('-->', i):
            _emit('ARROW', '-->', line)
            i += 3
            continue
        if text.startswith('->', i):
            _emit('ARROW', '->', line)
            i += 2
            continue

        # Single-character punctuation
        if ch == '[':
            _emit('LBRACK', '[', line)
            i += 1
            continue
        if ch == ']':
            _emit('RBRACK', ']', line)
            i += 1
            continue
        if ch == '{':
            _emit('LBRACE', '{', line)
            i += 1
            continue
        if ch == '}':
            _emit('RBRACE', '}', line)
            i += 1
            continue
        if ch == ':':
            _emit('COLON', ':', line)
            i += 1
            continue
        if ch == ',':
            _emit('COMMA', ',', line)
            i += 1
            continue
        if ch == '=':
            _emit('EQ', '=', line)
            i += 1
            continue
        if ch == ';':
            _emit('SEMI', ';', line)
            i += 1
            continue

        # Number (int or float, optionally negative, with optional scientific exponent)
        if ch.isdigit() or (ch == '-' and i + 1 < n and text[i + 1].isdigit()):
            start = i
            if ch == '-':
                i += 1
            while i < n and text[i].isdigit():
                i += 1
            is_float = False
            if i < n and text[i] == '.' and i + 1 < n and text[i + 1].isdigit():
                is_float = True
                i += 1
                while i < n and text[i].isdigit():
                    i += 1
            if i < n and text[i] in ('e', 'E'):
                exp_idx = i + 1
                if exp_idx < n and text[exp_idx] in ('+', '-'):
                    exp_idx += 1
                if exp_idx < n and text[exp_idx].isdigit():
                    is_float = True
                    i = exp_idx + 1
                    while i < n and text[i].isdigit():
                        i += 1
            raw_num = text[start:i]
            val_num: int | float = float(raw_num) if is_float else int(raw_num)
            if isinstance(val_num, float) and not math.isfinite(val_num):
                raise DSLParseError(f'non-finite numeric literal {raw_num!r}', line=line)
            _emit('NUMBER', val_num, line)
            continue

        # Identifier / unquoted token (allows internal `-` and `.` unless starting an arrow)
        if ch.isalpha() or ch == '_':
            start = i
            i += 1
            while i < n:
                c = text[i]
                if c.isalnum() or c == '_':
                    i += 1
                    continue
                if c == '.':
                    # Allow dotted IDs like `patch.line.19` and `tr.pay_err`
                    if i + 1 < n and (text[i + 1].isalnum() or text[i + 1] == '_'):
                        i += 1
                        continue
                    break
                if c == '-':
                    # Stop before arrow operators `->`, `-->`, `-.->`
                    if text.startswith('->', i) or text.startswith('-->', i) or text.startswith('-.->', i):
                        break
                    if i + 1 < n and (text[i + 1].isalnum() or text[i + 1] == '_'):
                        i += 1
                        continue
                    break
                break
            _emit('IDENT', text[start:i], line)
            continue

        raise DSLParseError(f'unexpected character {ch!r}', line=line)

    _emit('EOF', None, line)
    return tokens


# ───────────────────────── Parser ─────────────────────────

def _suggest(val: str, pool: Any) -> str:
    near = difflib.get_close_matches(str(val), [str(x) for x in pool], n=3, cutoff=0.45)
    return f" Did you mean: {', '.join(near)}?" if near else ''


def _assert_no_raw_hex(attrs: Any, line: int) -> None:
    stack: list[Any] = [attrs]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if k in _COLOR_ATTR_KEYS and isinstance(v, str) and _HEX_COLOR_RE.fullmatch(v.strip()):
                    raise DSLParseError(
                        f"raw hex color {v!r} on '{k}' is not allowed; use a semantic theme token",
                        line=line,
                    )
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append(item)


class _Parser:
    def __init__(self, tokens: list[_Tok]) -> None:
        self.tokens = tokens
        self.pos = 0
        self.n = len(tokens)
        self.spec: dict[str, Any] = {}
        self.nodes_and_zones: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self.declared_ids: set[str] = set()
        self.element_count: int = 0

    def _peek(self, offset: int = 0) -> _Tok:
        idx = self.pos + offset
        if idx < self.n:
            return self.tokens[idx]
        return self.tokens[-1]

    def _advance(self) -> _Tok:
        tok = self._peek()
        if self.pos < self.n - 1:
            self.pos += 1
        return tok

    def _skip_seps(self, *, allow_comma: bool = False) -> None:
        while self._peek().kind in ('NEWLINE', 'SEMI') or (allow_comma and self._peek().kind == 'COMMA'):
            self._advance()

    def _skip_newlines(self) -> None:
        while self._peek().kind == 'NEWLINE':
            self._advance()

    def _expect(self, kind: str, what: str | None = None) -> _Tok:
        tok = self._peek()
        if tok.kind != kind:
            exp = what or kind
            raise DSLParseError(f'expected {exp}, got {tok.kind} ({tok.value!r})', line=tok.line)
        return self._advance()

    def _count_element(self, line: int) -> None:
        self.element_count += 1
        if self.element_count > MAX_DSL_ELEMENTS:
            raise DSLParseError(
                f'DSL element count exceeds maximum budget ({MAX_DSL_ELEMENTS})',
                line=line,
            )

    def _register_id(self, eid: str, line: int) -> None:
        if eid in self.declared_ids:
            raise DSLParseError(f"duplicate element id '{eid}'", line=line)
        self.declared_ids.add(eid)

    # ── Values (scalars, lists, maps) ──

    def _parse_value(self, depth: int) -> Any:
        if depth > MAX_DSL_DEPTH:
            raise DSLParseError(f'nesting depth exceeds maximum of {MAX_DSL_DEPTH}', line=self._peek().line)
        tok = self._peek()
        if tok.kind == 'STRING':
            self._advance()
            return tok.value
        if tok.kind == 'NUMBER':
            self._advance()
            return tok.value
        if tok.kind == 'IDENT':
            self._advance()
            if tok.value == 'true':
                return True
            if tok.value == 'false':
                return False
            if tok.value == 'null':
                return None
            return tok.value
        if tok.kind == 'LBRACK':
            return self._parse_list(depth + 1)
        if tok.kind == 'LBRACE':
            return self._parse_map(depth + 1)
        raise DSLParseError(f'expected value, got {tok.kind} ({tok.value!r})', line=tok.line)

    def _parse_list(self, depth: int) -> list[Any]:
        if depth > MAX_DSL_DEPTH:
            raise DSLParseError(f'nesting depth exceeds maximum of {MAX_DSL_DEPTH}', line=self._peek().line)
        open_tok = self._expect('LBRACK', "'['")
        items: list[Any] = []
        self._skip_newlines()
        while self._peek().kind != 'RBRACK':
            if self._peek().kind == 'EOF':
                raise DSLParseError("unclosed '[' list", line=open_tok.line)
            items.append(self._parse_value(depth))
            self._skip_newlines()
            if self._peek().kind == 'COMMA':
                self._advance()
                self._skip_newlines()
            elif self._peek().kind != 'RBRACK':
                tok = self._peek()
                raise DSLParseError(f"expected ',' or ']' in list, got {tok.kind} ({tok.value!r})", line=tok.line)
        self._advance()  # consume `]`
        return items

    def _parse_map(self, depth: int) -> dict[str, Any]:
        if depth > MAX_DSL_DEPTH:
            raise DSLParseError(f'nesting depth exceeds maximum of {MAX_DSL_DEPTH}', line=self._peek().line)
        open_tok = self._expect('LBRACE', "'{'")
        out: dict[str, Any] = {}
        self._skip_seps(allow_comma=False)
        while self._peek().kind != 'RBRACE':
            if self._peek().kind == 'EOF':
                raise DSLParseError("unclosed '{' attribute map", line=open_tok.line)
            ktok = self._peek()
            if ktok.kind in ('IDENT', 'STRING'):
                key = str(self._advance().value)
            else:
                raise DSLParseError(f'expected attribute key, got {ktok.kind} ({ktok.value!r})', line=ktok.line)
            sep_tok = self._peek()
            if sep_tok.kind in ('COLON', 'EQ'):
                self._advance()
            else:
                raise DSLParseError(f"expected ':' or '=' after key '{key}'", line=sep_tok.line)
            val = self._parse_value(depth)
            out[key] = val
            # Allow `,`, `;`, or newline between entries
            if self._peek().kind in ('COMMA', 'SEMI', 'NEWLINE'):
                while self._peek().kind in ('COMMA', 'SEMI', 'NEWLINE'):
                    self._advance()
            elif self._peek().kind != 'RBRACE':
                tok = self._peek()
                raise DSLParseError(
                    f"expected ',', newline, or '}}' after attribute '{key}', got {tok.kind} ({tok.value!r})",
                    line=tok.line,
                )
        self._advance()  # consume `}`
        return out

    def _parse_bracket_attrs(self, depth: int) -> tuple[str | None, dict[str, Any]]:
        """Parse `[positional, k=v, k2: v2, ...]` returning `(positional_or_None, attrs)`."""
        if depth > MAX_DSL_DEPTH:
            raise DSLParseError(f'nesting depth exceeds maximum of {MAX_DSL_DEPTH}', line=self._peek().line)
        open_tok = self._expect('LBRACK', "'['")
        positional: str | None = None
        attrs: dict[str, Any] = {}
        first = True
        self._skip_newlines()
        while self._peek().kind != 'RBRACK':
            if self._peek().kind == 'EOF':
                raise DSLParseError("unclosed '[' attribute list", line=open_tok.line)
            ktok = self._peek()
            if first and ktok.kind == 'IDENT' and self._peek(1).kind not in ('EQ', 'COLON'):
                positional = str(self._advance().value)
                first = False
            else:
                first = False
                if ktok.kind in ('IDENT', 'STRING'):
                    key = str(self._advance().value)
                else:
                    raise DSLParseError(
                        f'expected attribute name in [...], got {ktok.kind} ({ktok.value!r})',
                        line=ktok.line,
                    )
                if self._peek().kind not in ('EQ', 'COLON'):
                    raise DSLParseError(
                        f"expected '=' or ':' after '{key}' in [...]",
                        line=self._peek().line,
                    )
                self._advance()
                attrs[key] = self._parse_value(depth + 1)
            self._skip_newlines()
            if self._peek().kind == 'COMMA':
                self._advance()
                self._skip_newlines()
            elif self._peek().kind != 'RBRACK':
                tok = self._peek()
                raise DSLParseError(
                    f"expected ',' or ']' in attribute list, got {tok.kind} ({tok.value!r})",
                    line=tok.line,
                )
        self._advance()  # consume `]`
        return positional, attrs

    # ── Top-level entry ──

    def parse(self) -> dict[str, Any]:
        self._skip_seps()
        while self._peek().kind != 'EOF':
            self._parse_statement(depth=0, container_children=None)
            self._skip_seps()

        all_elements = list(self.nodes_and_zones) + list(self.edges)
        spec = dict(self.spec)
        spec['elements'] = all_elements

        # Auto-apply `layout: "dag-auto"` if user omitted `layout` and any positioned node lacks coords
        if 'layout' not in spec and _needs_auto_layout(all_elements):
            spec['layout'] = 'dag-auto'
        return spec

    def _is_directive_start(self, depth: int) -> bool:
        if depth != 0:
            return False
        t0 = self._peek(0)
        if t0.kind != 'IDENT' or t0.value not in _DIRECTIVE_NAMES:
            return False
        t1 = self._peek(1)
        # List-valued directives (`steps [...]`, `remove [...]`) start with `[` followed by `{`, string, or `]`
        if t0.value in ('steps', 'remove') and t1.kind == 'LBRACK':
            # Peek past any newlines inside `[`
            off = 2
            while self._peek(off).kind == 'NEWLINE':
                off += 1
            t2 = self._peek(off)
            if t2.kind in ('LBRACE', 'STRING', 'RBRACK'):
                return True
            return False
        # Disambiguate from a node or edge whose id matches a directive name
        if t1.kind in ('ARROW', 'LBRACK', 'COLON', 'EQ', 'EOF', 'NEWLINE', 'SEMI', 'RBRACE'):
            return False
        return True

    def _is_zone_or_frame_start(self) -> bool:
        t0 = self._peek(0)
        if t0.kind != 'IDENT' or t0.value not in ('zone', 'cloudzone', 'frame'):
            return False
        t1 = self._peek(1)
        return t1.kind == 'IDENT'

    def _is_element_stmt_start(self) -> bool:
        t0 = self._peek(0)
        if t0.kind != 'IDENT' or t0.value != 'element':
            return False
        t1 = self._peek(1)
        return t1.kind == 'IDENT'

    def _parse_statement(self, *, depth: int, container_children: list[str] | None) -> None:
        if depth > MAX_DSL_DEPTH:
            raise DSLParseError(f'nesting depth exceeds maximum of {MAX_DSL_DEPTH}', line=self._peek().line)

        if self._is_directive_start(depth):
            self._parse_directive(depth)
            return

        if self._is_zone_or_frame_start():
            zid = self._parse_zone_or_frame(depth)
            if container_children is not None and zid not in container_children:
                container_children.append(zid)
            return

        if self._is_element_stmt_start():
            eid = self._parse_generic_element(depth)
            if container_children is not None and eid and eid not in container_children:
                container_children.append(eid)
            return

        t0 = self._peek(0)
        if t0.kind != 'IDENT':
            raise DSLParseError(f'unexpected token {t0.kind} ({t0.value!r}) at statement start', line=t0.line)

        t1 = self._peek(1)
        if t1.kind == 'ARROW':
            self._parse_edge(depth)
            return

        if t1.kind in ('LBRACK', 'COLON'):
            nid = self._parse_node(depth)
            if container_children is not None and nid not in container_children:
                container_children.append(nid)
            return

        # Inside a zone/frame block, bare identifier references (`frame grp "Core" { a, b }`)
        if container_children is not None and t1.kind in ('COMMA', 'NEWLINE', 'SEMI', 'RBRACE'):
            ref_tok = self._advance()
            ref_id = str(ref_tok.value)
            if ref_id not in container_children:
                container_children.append(ref_id)
            return

        raise DSLParseError(
            f"unexpected statement starting with '{t0.value}' followed by {t1.kind} ({t1.value!r})",
            line=t0.line,
        )

    def _parse_directive(self, depth: int) -> None:
        dtok = self._advance()
        name = str(dtok.value)
        line = dtok.line

        if name == 'layout':
            vtok = self._peek()
            if vtok.kind == 'LBRACE':
                val = self._parse_map(depth + 1)
                self.spec['layout'] = val
                return
            if vtok.kind in ('IDENT', 'STRING'):
                mode = str(self._advance().value)
                if self._peek().kind == 'LBRACE':
                    opts = self._parse_map(depth + 1)
                    opts = dict(opts)
                    opts['mode'] = mode
                    self.spec['layout'] = opts
                else:
                    self.spec['layout'] = mode
                return
            raise DSLParseError(f"layout directive expects a mode or object, got {vtok.kind}", line=line)

        if name == 'elbow':
            val = self._parse_value(depth + 1)
            if not isinstance(val, (bool, int, float)):
                raise DSLParseError(f'elbow directive expects boolean or number, got {val!r}', line=line)
            self.spec['elbow'] = val
            return

        if name == 'palette':
            val = self._parse_value(depth + 1)
            if not isinstance(val, (str, dict)):
                raise DSLParseError(f'palette directive expects palette name, path, or object, got {val!r}', line=line)
            self.spec['palette'] = val
            return

        if name == 'animate':
            val = self._parse_value(depth + 1)
            if not isinstance(val, (bool, str)):
                raise DSLParseError(f'animate directive expects boolean or mode string, got {val!r}', line=line)
            self.spec['animate'] = val
            return

        if name == 'autoLegend':
            val = self._parse_value(depth + 1)
            if not isinstance(val, (bool, str)):
                raise DSLParseError(f'autoLegend directive expects boolean or position string, got {val!r}', line=line)
            self.spec['autoLegend'] = val
            return

        if name in ('header', 'footer'):
            val = self._parse_value(depth + 1)
            if not isinstance(val, (str, dict)):
                raise DSLParseError(f'{name} directive expects string or object, got {val!r}', line=line)
            self.spec[name] = val
            return

        if name in ('steps', 'remove'):
            val = self._parse_value(depth + 1)
            if not isinstance(val, list):
                raise DSLParseError(f'{name} directive expects a list [...], got {type(val).__name__}', line=line)
            self.spec[name] = val
            return

        if name in _BOOL_DIRECTIVES:
            val = self._parse_value(depth + 1)
            if not isinstance(val, bool):
                raise DSLParseError(f'{name} directive expects true/false, got {val!r}', line=line)
            self.spec[name] = val
            return

        if name in _NUM_DIRECTIVES:
            val = self._parse_value(depth + 1)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                raise DSLParseError(f'{name} directive expects a finite number, got {val!r}', line=line)
            self.spec[name] = val
            return

        if name in _STR_DIRECTIVES:
            val = self._parse_value(depth + 1)
            if not isinstance(val, str):
                raise DSLParseError(f'{name} directive expects a string, got {val!r}', line=line)
            self.spec[name] = val
            return

        self.spec[name] = self._parse_value(depth + 1)

    def _parse_node(self, depth: int) -> str:
        id_tok = self._expect('IDENT', 'node id')
        nid = str(id_tok.value)
        line = id_tok.line
        self._register_id(nid, line)
        self._count_element(line)

        positional: str | None = None
        attrs: dict[str, Any] = {}
        if self._peek().kind == 'LBRACK':
            positional, attrs = self._parse_bracket_attrs(depth + 1)

        label_text: str | None = None
        if self._peek().kind == 'COLON':
            self._advance()
            ltok = self._peek()
            if ltok.kind in ('STRING', 'IDENT'):
                label_text = str(self._advance().value)
            else:
                raise DSLParseError(f"expected label string after ':' for '{nid}'", line=ltok.line)

        if self._peek().kind == 'LBRACE':
            extra = self._parse_map(depth + 1)
            attrs.update(extra)

        _assert_no_raw_hex(attrs, line)

        elem: dict[str, Any] = {}
        explicit_t = attrs.pop('t', None)
        if explicit_t is not None:
            if not isinstance(explicit_t, str) or explicit_t not in _ALL_TYPE_NAMES:
                raise DSLParseError(
                    f"unknown element type t='{explicit_t}'.{_suggest(str(explicit_t), _ALL_TYPE_NAMES)}",
                    line=line,
                )
            elem['t'] = explicit_t
            elem['id'] = nid
            if positional is not None and explicit_t == 'node' and 'preset' not in attrs:
                elem['preset'] = positional
        elif positional is None:
            elem['t'] = 'box'
            elem['id'] = nid
        elif positional in _EXACT_TYPE_ONLY:
            elem['t'] = positional
            elem['id'] = nid
        elif positional == 'k8s' and 'kind' in attrs and str(attrs['kind']).lower() in _vs.VALID_K8S_KINDS:
            elem['t'] = 'k8s'
            elem['id'] = nid
        elif _vcomp.resolve_preset(positional)[0] is not None:
            elem['t'] = 'node'
            elem['id'] = nid
            elem['preset'] = positional
        else:
            pool = sorted(_ALL_PRESET_NAMES | _ALL_TYPE_NAMES)
            raise DSLParseError(
                f"unknown preset or element type '{positional}' on '{nid}'.{_suggest(positional, pool)}",
                line=line,
            )

        if label_text is not None and 'text' not in attrs:
            elem['text'] = label_text

        for k, v in attrs.items():
            elem[k] = v

        self.nodes_and_zones.append(elem)
        return nid

    def _parse_zone_or_frame(self, depth: int) -> str:
        kw_tok = self._advance()
        kw = str(kw_tok.value)
        line = kw_tok.line
        if depth + 1 > MAX_DSL_DEPTH:
            raise DSLParseError(f'nesting depth exceeds maximum of {MAX_DSL_DEPTH}', line=line)

        id_tok = self._expect('IDENT', f'{kw} id')
        zid = str(id_tok.value)
        self._register_id(zid, id_tok.line)
        self._count_element(line)

        positional: str | None = None
        attrs: dict[str, Any] = {}
        if self._peek().kind == 'LBRACK':
            positional, attrs = self._parse_bracket_attrs(depth + 1)

        title_str: str | None = None
        if self._peek().kind == 'STRING':
            title_str = str(self._advance().value)

        _assert_no_raw_hex(attrs, line)

        # Parse `{ ... }` block (mandatory for zone/frame)
        self._skip_newlines()
        open_tok = self._expect('LBRACE', f"'{{' body for {kw} '{zid}'")
        child_ids: list[str] = []
        self._skip_seps(allow_comma=True)
        while self._peek().kind != 'RBRACE':
            if self._peek().kind == 'EOF':
                raise DSLParseError(f"unclosed '{{' block for {kw} '{zid}'", line=open_tok.line)
            self._parse_statement(depth=depth + 1, container_children=child_ids)
            self._skip_seps(allow_comma=True)
        self._advance()  # consume `}`

        elem_t = 'cloudzone' if kw in ('zone', 'cloudzone') else 'frame'
        elem: dict[str, Any] = {'t': elem_t, 'id': zid}
        if positional is not None and 'zone' not in attrs:
            elem['zone'] = positional
        if title_str is not None and 'title' not in attrs:
            elem['title'] = title_str
        for k, v in attrs.items():
            elem[k] = v

        # Merge any explicit `contains` attribute with child statements/references
        existing_contains = elem.get('contains')
        merged_contains: list[str] = []
        if isinstance(existing_contains, list):
            for cid in existing_contains:
                s_cid = str(cid)
                if s_cid not in merged_contains:
                    merged_contains.append(s_cid)
        for cid in child_ids:
            if cid not in merged_contains:
                merged_contains.append(cid)
        if merged_contains:
            elem['contains'] = merged_contains

        # Emit AFTER child nodes & nested zones so auto-fit resolves inner containers first
        self.nodes_and_zones.append(elem)
        return zid

    def _parse_generic_element(self, depth: int) -> str | None:
        el_tok = self._advance()  # consume `element`
        line = el_tok.line
        type_tok = self._expect('IDENT', 'element type')
        elem_t = str(type_tok.value)
        if elem_t not in _ALL_TYPE_NAMES:
            raise DSLParseError(
                f"unknown element type '{elem_t}'.{_suggest(elem_t, _ALL_TYPE_NAMES)}",
                line=type_tok.line,
            )
        self._count_element(line)

        eid: str | None = None
        if self._peek().kind == 'IDENT':
            eid = str(self._advance().value)
            self._register_id(eid, line)

        self._skip_newlines()
        attrs = self._parse_map(depth + 1)
        _assert_no_raw_hex(attrs, line)

        if eid is None and isinstance(attrs.get('id'), str) and attrs['id']:
            eid = attrs['id']
            self._register_id(eid, line)

        elem: dict[str, Any] = {'t': elem_t}
        if eid is not None:
            elem['id'] = eid
        for k, v in attrs.items():
            if k == 't':
                continue
            elem[k] = v

        if elem_t in ('arrow', 'pair') and isinstance(elem.get('from'), str) and isinstance(elem.get('to'), str) and 'points' not in elem:
            self.edges.append(elem)
        else:
            self.nodes_and_zones.append(elem)
        return eid

    def _parse_edge(self, depth: int) -> None:
        src_tok = self._expect('IDENT', 'source node id')
        line = src_tok.line
        hops: list[tuple[str, str, str, int]] = []
        cur_src = str(src_tok.value)

        while self._peek().kind == 'ARROW':
            op_tok = self._advance()
            dst_tok = self._expect('IDENT', 'target node id')
            dst = str(dst_tok.value)
            hops.append((cur_src, str(op_tok.value), dst, op_tok.line))
            cur_src = dst

        label_text: str | None = None
        if self._peek().kind == 'COLON':
            self._advance()
            ltok = self._peek()
            if ltok.kind in ('STRING', 'IDENT'):
                label_text = str(self._advance().value)
            else:
                raise DSLParseError(f"expected edge label string after ':'", line=ltok.line)

        attrs: dict[str, Any] = {}
        if self._peek().kind == 'LBRACE':
            attrs = self._parse_map(depth + 1)

        _assert_no_raw_hex(attrs, line)

        last_idx = len(hops) - 1
        for idx, (frm, op, to, hline) in enumerate(hops):
            self._count_element(hline)
            hop_attrs = dict(attrs) if idx == last_idx else {}
            hop_label = label_text if idx == last_idx else None

            if 'id' in hop_attrs and isinstance(hop_attrs['id'], str) and hop_attrs['id']:
                self._register_id(hop_attrs['id'], hline)

            if op == '<->' and any(k in hop_attrs for k in _PAIR_ONLY_KEYS):
                edge: dict[str, Any] = {'t': 'pair', 'from': frm, 'to': to}
                if hop_label is not None and 'req' not in hop_attrs:
                    edge['req'] = hop_label
                for k, v in hop_attrs.items():
                    if k != 't':
                        edge[k] = v
                self.edges.append(edge)
                continue

            edge = {'t': 'arrow', 'from': frm, 'to': to}
            if op == '-->':
                edge['dashed'] = True
            elif op == '-.->':
                edge['dotted'] = True
            elif op == '<->':
                edge['both'] = True
            elif op == '<-->':
                edge['both'] = True
                edge['dashed'] = True

            if hop_label is not None and 'text' not in hop_attrs:
                edge['text'] = hop_label

            for k, v in hop_attrs.items():
                if k != 't':
                    edge[k] = v

            self.edges.append(edge)


def _needs_auto_layout(elements: list[dict[str, Any]]) -> bool:
    for e in elements:
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        if t in _COORDS_OPTIONAL_TYPES:
            continue
        if any(k in e for k in _AUTO_POS_KEYS):
            continue
        if 'x' not in e or 'y' not in e:
            return True
    return False


def parse_dsl(text: str) -> dict[str, Any]:
    """Compile `.ve` Architecture DSL text into a `ve` JSON spec dictionary.

    Enforces 4 MiB input size cap, depth cap (`MAX_DSL_DEPTH = 32`), element budget,
    and semantic-token-only color rules (rejecting raw `#hex` colors).
    """
    _check_dsl_size(text)
    tokens = _tokenize(text)
    parser = _Parser(tokens)
    return parser.parse()


# ───────────────────────── Reverse Emitter (`emit_dsl`) ─────────────────────────

def _quote_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _is_bare_ident(s: str) -> bool:
    if not s or s in ('true', 'false', 'null'):
        return False
    return bool(_IDENT_SAFE_RE.fullmatch(s))


def _format_val(val: Any, *, allow_bare: bool = False) -> str:
    if val is None:
        return 'null'
    if isinstance(val, bool):
        return 'true' if val else 'false'
    if isinstance(val, (int, float)):
        if isinstance(val, float) and not math.isfinite(val):
            raise DSLParseError(f'non-finite float value is not allowed in DSL: {val!r}')
        return repr(val)
    if isinstance(val, str):
        if allow_bare and _is_bare_ident(val):
            return val
        return _quote_str(val)
    if isinstance(val, list):
        inner = ', '.join(_format_val(v, allow_bare=False) for v in val)
        return f'[{inner}]'
    if isinstance(val, dict):
        parts: list[str] = []
        for k, v in val.items():
            k_str = str(k) if _is_bare_ident(str(k)) else _quote_str(str(k))
            parts.append(f'{k_str}: {_format_val(v, allow_bare=False)}')
        return '{' + ', '.join(parts) + '}'
    return _quote_str(str(val))


def _format_kv_pairs(attrs: dict[str, Any], *, sep: str = '=', allow_bare_keys: frozenset[str] = frozenset()) -> list[str]:
    parts: list[str] = []
    for k, v in attrs.items():
        k_str = k if _is_bare_ident(k) else _quote_str(k)
        v_str = _format_val(v, allow_bare=(k in allow_bare_keys))
        if sep == '=':
            parts.append(f'{k_str}={v_str}')
        else:
            parts.append(f'{k_str}: {v_str}')
    return parts


_BARE_ATTR_VALUE_KEYS: frozenset[str] = frozenset({
    'color',
    'fill',
    'fillStyle',
    'textColor',
    'labelColor',
    'titleColor',
    'subColor',
    'stepColor',
    'pillColor',
    'pillFill',
    'reqColor',
    'resColor',
    'align',
    'valign',
    'fromSide',
    'toSide',
    'route',
    'head',
    'tail',
    'reqHead',
    'resHead',
    'dir',
    'zone',
    'kind',
    'iconStyle',
    'iconPos',
    'labelPos',
    'labelStyle',
    'edgeKind',
    'traffic',
    'variant',
    'shadow',
    'role',
    'provider',
    'service',
    'category',
    'rightOf',
    'leftOf',
    'below',
    'above',
    'alignX',
    'alignY',
    'alignLeft',
    'alignRight',
    'alignTop',
    'alignBottom',
    'centerX',
    'centerY',
})


def _emit_element_line(el: dict[str, Any], indent: str = '') -> str:
    """Emit a single non-container spec element as a deterministic `.ve` line."""
    t = str(el.get('t', ''))
    eid = el.get('id')
    has_dsl_id = isinstance(eid, str) and _is_bare_ident(eid)

    # Edge: arrow with from & to (and no explicit raw `points`)
    if t == 'arrow' and isinstance(el.get('from'), str) and isinstance(el.get('to'), str) and 'points' not in el:
        frm = el['from']
        to = el['to']
        if _is_bare_ident(frm) and _is_bare_ident(to):
            is_both = bool(el.get('both'))
            is_dashed = bool(el.get('dashed'))
            is_dotted = bool(el.get('dotted'))
            if is_both and is_dashed:
                op = '<-->'
            elif is_both:
                op = '<->'
            elif is_dashed:
                op = '-->'
            elif is_dotted:
                op = '-.->'
            else:
                op = '->'
            skip_keys = {'t', 'from', 'to', 'text'}
            if is_both:
                skip_keys.add('both')
            if is_dashed and op in ('-->', '<-->'):
                skip_keys.add('dashed')
            if is_dotted and op == '-.->':
                skip_keys.add('dotted')
            extra = {k: v for k, v in el.items() if k not in skip_keys}
            line = f'{indent}{frm} {op} {to}'
            if isinstance(el.get('text'), str):
                line += f': {_quote_str(el["text"])}'
            elif 'text' in el and el['text'] is not None:
                extra = {'text': el['text'], **extra}
            if extra:
                kvs = ', '.join(_format_kv_pairs(extra, sep=':', allow_bare_keys=_BARE_ATTR_VALUE_KEYS))
                line += f' {{{kvs}}}'
            return line

    # Edge: pair with from & to
    if t == 'pair' and isinstance(el.get('from'), str) and isinstance(el.get('to'), str):
        frm = el['from']
        to = el['to']
        if _is_bare_ident(frm) and _is_bare_ident(to):
            extra = {k: v for k, v in el.items() if k not in ('t', 'from', 'to')}
            if not any(k in extra for k in _PAIR_ONLY_KEYS):
                extra['req'] = ''
            kvs = ', '.join(_format_kv_pairs(extra, sep=':', allow_bare_keys=_BARE_ATTR_VALUE_KEYS))
            return f'{indent}{frm} <-> {to} {{{kvs}}}'

    # Node preset shorthand: `id[preset, ...]: "Label"`
    if t == 'node' and has_dsl_id and isinstance(el.get('preset'), str) and _is_bare_ident(el['preset']):
        preset = el['preset']
        extra = {k: v for k, v in el.items() if k not in ('t', 'id', 'preset', 'text')}
        bracket_items = [preset] + _format_kv_pairs(extra, sep='=', allow_bare_keys=_BARE_ATTR_VALUE_KEYS)
        line = f'{indent}{eid}[{", ".join(bracket_items)}]'
        if isinstance(el.get('text'), str):
            line += f': {_quote_str(el["text"])}'
        elif 'text' in el and el['text'] is not None:
            extra_txt = {'text': el['text']}
            line += ' {' + ', '.join(_format_kv_pairs(extra_txt, sep=':')) + '}'
        return line

    # Plain box shorthand: `id: "Label"` or `id[color=l4]: "Label"`
    if t == 'box' and has_dsl_id:
        extra = {k: v for k, v in el.items() if k not in ('t', 'id', 'text')}
        line = f'{indent}{eid}'
        if extra:
            kvs = ', '.join(_format_kv_pairs(extra, sep='=', allow_bare_keys=_BARE_ATTR_VALUE_KEYS))
            line += f'[{kvs}]'
        if isinstance(el.get('text'), str):
            line += f': {_quote_str(el["text"])}'
        elif not extra:
            line += '[box]'
        return line

    # Other node-like types with DSL-safe id: `id[type, ...]` or `id[t=type, ...]`
    if t in _NODE_SHORTHAND_TYPES and has_dsl_id:
        extra = {k: v for k, v in el.items() if k not in ('t', 'id', 'text')}
        if t in _EXACT_TYPE_ONLY:
            bracket_items = [t] + _format_kv_pairs(extra, sep='=', allow_bare_keys=_BARE_ATTR_VALUE_KEYS)
        else:
            # Type name overlaps with a preset (e.g. `service`, `db`, `k8s`, `cache`): use explicit `t=`
            bracket_items = [f't={t}'] + _format_kv_pairs(extra, sep='=', allow_bare_keys=_BARE_ATTR_VALUE_KEYS)
        line = f'{indent}{eid}[{", ".join(bracket_items)}]'
        if isinstance(el.get('text'), str):
            line += f': {_quote_str(el["text"])}'
        return line

    # Generic fallback for all other element types (`code`, `trace`, `matrix`, `funnel`, `boundary`, `note`, etc.)
    extra = {k: v for k, v in el.items() if k != 't'}
    if has_dsl_id:
        extra = {k: v for k, v in extra.items() if k != 'id'}
        kvs = ', '.join(_format_kv_pairs(extra, sep=':', allow_bare_keys=_BARE_ATTR_VALUE_KEYS))
        return f'{indent}element {t} {eid} {{{kvs}}}'
    kvs = ', '.join(_format_kv_pairs(extra, sep=':', allow_bare_keys=_BARE_ATTR_VALUE_KEYS))
    return f'{indent}element {t} {{{kvs}}}'


def _can_nest_zones(elements: list[dict[str, Any]]) -> tuple[bool, dict[str, str], dict[str, list[str]]]:
    """Check whether container `contains` forms a clean forest without breaking relative-position order."""
    by_id: dict[str, dict[str, Any]] = {}
    order_idx: dict[str, int] = {}
    for idx, el in enumerate(elements):
        if isinstance(el, dict) and isinstance(el.get('id'), str) and el['id']:
            by_id[el['id']] = el
            order_idx[el['id']] = idx

    parent_of: dict[str, str] = {}
    children_of: dict[str, list[str]] = {}
    for el in elements:
        if not isinstance(el, dict):
            continue
        if el.get('t') not in ('frame', 'cloudzone'):
            continue
        cid = el.get('id')
        if not isinstance(cid, str) or not _is_bare_ident(cid):
            continue
        contains = el.get('contains')
        if not isinstance(contains, list) or not contains:
            continue
        ch_list: list[str] = []
        for child_id in contains:
            if not isinstance(child_id, str) or child_id not in by_id or not _is_bare_ident(child_id):
                return False, {}, {}
            if child_id in parent_of or child_id == cid:
                return False, {}, {}
            parent_of[child_id] = cid
            ch_list.append(child_id)
        children_of[cid] = ch_list

    if not children_of:
        return False, {}, {}

    # Check cycle freedom
    for nid in parent_of:
        seen: set[str] = {nid}
        cur = parent_of.get(nid)
        while cur is not None:
            if cur in seen:
                return False, {}, {}
            seen.add(cur)
            cur = parent_of.get(cur)

    # Check that relative layout deps do not get inverted if children are nested inside containers
    for el in elements:
        if not isinstance(el, dict):
            continue
        eid = el.get('id')
        if not isinstance(eid, str):
            continue
        for rk in _RELATIVE_DEP_KEYS:
            ref = el.get(rk)
            if isinstance(ref, str) and ref in order_idx:
                if parent_of.get(eid) != parent_of.get(ref):
                    return False, {}, {}

    return True, parent_of, children_of


def emit_dsl(spec: dict[str, Any]) -> str:
    """Deterministically serialize a valid `ve` JSON spec dict into readable `.ve` DSL text."""
    if not isinstance(spec, dict):
        raise DSLParseError(f'emit_dsl expects a spec dict, got {type(spec).__name__}')

    lines: list[str] = []

    # 1. Header directives in canonical deterministic order
    for key in _DIRECTIVE_ORDER:
        if key not in spec or spec[key] is None:
            continue
        val = spec[key]
        if key == 'layout':
            if isinstance(val, str):
                lines.append(f'layout {_format_val(val, allow_bare=True)}')
            elif isinstance(val, dict):
                mode = str(val.get('mode', 'dag-auto'))
                rest = {k: v for k, v in val.items() if k != 'mode'}
                if rest:
                    lines.append(f'layout {_format_val(mode, allow_bare=True)} {_format_val(rest)}')
                else:
                    lines.append(f'layout {_format_val(mode, allow_bare=True)}')
            continue
        if key in ('title', 'caption', 'source', 'extends'):
            lines.append(f'{key} {_quote_str(str(val))}')
        elif key in ('palette', 'header', 'footer'):
            if isinstance(val, dict):
                lines.append(f'{key} {_format_val(val)}')
            elif key == 'palette':
                lines.append(f'{key} {_format_val(val, allow_bare=True)}')
            else:
                lines.append(f'{key} {_quote_str(str(val))}')
        else:
            lines.append(f'{key} {_format_val(val, allow_bare=True)}')

    elements = spec.get('elements')
    if not isinstance(elements, list):
        return ('\n'.join(lines) + '\n') if lines else ''

    # If original spec had explicit manual coords (no `layout` key), preserve manual mode explicitly
    # only if `_needs_auto_layout` would otherwise flip it.
    if 'layout' not in spec and elements and _needs_auto_layout(elements):
        lines.append('layout manual')

    if lines and elements:
        lines.append('')

    can_nest, parent_of, children_of = _can_nest_zones(elements)
    by_id: dict[str, dict[str, Any]] = {
        el['id']: el
        for el in elements
        if isinstance(el, dict) and isinstance(el.get('id'), str) and el['id']
    }

    def _emit_zone_block(z_el: dict[str, Any], indent: str, *, nest_children: bool) -> list[str]:
        kw = 'zone' if z_el.get('t') == 'cloudzone' else 'frame'
        zid = str(z_el['id'])
        zone_style = z_el.get('zone')
        title = z_el.get('title')
        extra = {k: v for k, v in z_el.items() if k not in ('t', 'id', 'zone', 'title', 'contains')}

        bracket_items: list[str] = []
        if isinstance(zone_style, str) and _is_bare_ident(zone_style):
            bracket_items.append(zone_style)
        elif zone_style is not None:
            extra = {'zone': zone_style, **extra}
        bracket_items.extend(_format_kv_pairs(extra, sep='=', allow_bare_keys=_BARE_ATTR_VALUE_KEYS))

        hdr = f'{indent}{kw} {zid}'
        if bracket_items:
            hdr += f'[{", ".join(bracket_items)}]'
        if isinstance(title, str):
            hdr += f' {_quote_str(title)}'

        contains = z_el.get('contains') if isinstance(z_el.get('contains'), list) else []
        if not contains:
            return [f'{hdr} {{}}']

        if not nest_children:
            refs = ', '.join(str(c) for c in contains)
            return [f'{hdr} {{ {refs} }}']

        block = [f'{hdr} {{']
        for cid in contains:
            child = by_id.get(str(cid))
            if child is None:
                block.append(f'{indent}  {cid}')
            elif child.get('t') in ('frame', 'cloudzone') and isinstance(child.get('id'), str) and _is_bare_ident(child['id']):
                block.extend(_emit_zone_block(child, indent + '  ', nest_children=True))
            else:
                block.append(_emit_element_line(child, indent + '  '))
        block.append(f'{indent}}}')
        return block

    emitted_body: list[str] = []
    emitted_edges: list[str] = []

    for el in elements:
        if not isinstance(el, dict):
            continue
        t = el.get('t')
        eid = el.get('id')

        if can_nest and isinstance(eid, str) and eid in parent_of:
            # Emitted nested inside its parent zone/frame
            continue

        if t in ('frame', 'cloudzone') and isinstance(eid, str) and _is_bare_ident(eid):
            raw_contains = el.get('contains')
            bare_contains = not isinstance(raw_contains, list) or all(
                isinstance(c, str) and _is_bare_ident(c) for c in raw_contains
            )
            if bare_contains:
                emitted_body.extend(_emit_zone_block(el, '', nest_children=(can_nest and eid in children_of)))
                continue

        if t in ('arrow', 'pair') and isinstance(el.get('from'), str) and isinstance(el.get('to'), str) and 'points' not in el:
            emitted_edges.append(_emit_element_line(el, ''))
            continue

        emitted_body.append(_emit_element_line(el, ''))

    lines.extend(emitted_body)
    if emitted_body and emitted_edges:
        lines.append('')
    lines.extend(emitted_edges)

    return '\n'.join(lines).rstrip() + '\n'


# ───────────────────────── Native Multi-Format Spec Loader ─────────────────────────

def _to_plain_python(obj: Any) -> Any:
    """Recursively convert `OrderedDict` values from `ve_yaml` into plain Python dicts/lists."""
    if isinstance(obj, (OrderedDict, dict)):
        return {k: _to_plain_python(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_plain_python(item) for item in obj]
    return obj


def is_supported_spec_path(path: str | os.PathLike[str]) -> bool:
    """Return True if `path` ends with `.json`, `.yaml`, `.yml`, or `.ve`."""
    return pathlib.Path(path).suffix.lower() in SUPPORTED_SPEC_EXTENSIONS


def load_spec_file(
    path: str | os.PathLike[str],
    root_dir: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Safely load a diagram spec from `.json`, `.yaml`, `.yml`, or `.ve` without following symlinks.

    Enforces `ve_fs_guard.validate_no_symlink_path`, `open_readonly_nofollow(..., max_bytes=4 MiB)`,
    nesting depth caps, and returns a plain JSON-compatible spec dictionary.
    """
    safe_root: pathlib.Path | None = None
    if root_dir is not None:
        safe_root = _fsg.validate_no_symlink_path(root_dir, label='root_dir')
    safe_path = _fsg.validate_no_symlink_path(path, root_dir=safe_root, label='spec file')
    ext = safe_path.suffix.lower()
    if ext not in SUPPORTED_SPEC_EXTENSIONS:
        raise ValueError(
            f"Unsupported spec file extension '{ext}' "
            f"(supported: {', '.join(SUPPORTED_SPEC_EXTENSIONS)}): {path}"
        )

    raw_bytes = _fsg.open_readonly_nofollow(safe_path, max_bytes=MAX_SPEC_BYTES)
    try:
        text = raw_bytes.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise DSLParseError(f'Spec file {safe_path.name} is not valid UTF-8: {exc}') from exc

    if ext == '.json':
        def _reject_const(token: str) -> Any:
            raise DSLParseError(f'Non-standard JSON constant {token!r} is not allowed in {safe_path.name}')

        try:
            parsed = json.loads(text, parse_constant=_reject_const)
        except DSLParseError:
            raise
        except json.JSONDecodeError as exc:
            raise DSLParseError(f'Invalid JSON in {safe_path.name}: {exc}', line=exc.lineno) from exc
        except RecursionError as exc:
            raise DSLParseError(f'JSON nesting depth exceeded in {safe_path.name}') from exc
        try:
            _vy._check_nesting_depth(parsed, _vy.MAX_YAML_DEPTH, 'JSON')
        except _vy.YAMLParseError as exc:
            raise DSLParseError(str(exc)) from exc
        if not isinstance(parsed, dict):
            raise DSLParseError(f'JSON spec root in {safe_path.name} must be an object, got {type(parsed).__name__}')
        return parsed

    if ext in ('.yaml', '.yml'):
        try:
            parsed_yaml = _vy.parse_yaml(text)
        except _vy.YAMLParseError as exc:
            raise DSLParseError(f'Invalid YAML in {safe_path.name}: {exc}') from exc
        plain = _to_plain_python(parsed_yaml)
        if not isinstance(plain, dict):
            raise DSLParseError(
                f'YAML spec root in {safe_path.name} must be a mapping, got {type(plain).__name__}'
            )
        return plain

    # `.ve` Architecture DSL
    return parse_dsl(text)


__all__ = [
    'DSLParseError',
    'MAX_DSL_BYTES',
    'MAX_DSL_DEPTH',
    'MAX_DSL_ELEMENTS',
    'MAX_DSL_TOKENS',
    'MAX_SPEC_BYTES',
    'SUPPORTED_SPEC_EXTENSIONS',
    'emit_dsl',
    'is_supported_spec_path',
    'load_spec_file',
    'parse_dsl',
]
