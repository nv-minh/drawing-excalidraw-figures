"""Strict SVG-namespace allowlist sanitizer, CSS sanitizer, and XML attribute-only ID prefixer.

Pure Python 3.11+ stdlib only (zero external dependencies).

Provides:
  - `SVG_NS`, `XLINK_NS`, `ALLOWED_SVG_TAGS` — strict SVG allowlist constants
  - `HTML_CSP_META`, `HTML_CSP_META_NOSCRIPT` — strict Content-Security-Policy `<meta>` headers
  - `is_safe_data_image_url(url)` — validates `t: "image"` `dataURL` values
  - `is_safe_svg_href(href, *, tag="")` — tag-aware href/xlink:href validator
  - `sanitize_css_text(css)` — strips `@import`, `expression()`, `behavior`, `-moz-binding`,
    and non-fragment `url(...)` while preserving `url(#local)`, `var(--token)`, `@keyframes`, `@media`
  - `sanitize_svg_for_html(svg)` — blocks `<!DOCTYPE`/`<!ENTITY`, enforces SVG namespace +
    tag allowlist (blocking XHTML breakout, `<script>`, `<foreignObject>`, SMIL, `on*`, etc.)
  - `prefix_svg_ids(svg, prefix)` — XML attribute-only ID/reference prefixing without mutating `<text>`/`<tspan>`
"""
from __future__ import annotations

import base64
import binascii
import functools
import re
import urllib.parse
import xml.etree.ElementTree as ET

SVG_NS = 'http://www.w3.org/2000/svg'
XLINK_NS = 'http://www.w3.org/1999/xlink'
_XML_NS = 'http://www.w3.org/XML/1998/namespace'

# Register canonical prefixes so ElementTree serializes clean `<svg ...>` without `ns0:` prefixes
ET.register_namespace('', SVG_NS)
ET.register_namespace('xlink', XLINK_NS)

ALLOWED_SVG_TAGS: frozenset[str] = frozenset({
    'svg',
    'g',
    'defs',
    'mask',
    'clipPath',
    'path',
    'rect',
    'circle',
    'ellipse',
    'line',
    'polyline',
    'polygon',
    'text',
    'tspan',
    'image',
    'title',
    'desc',
    'style',
    'a',
    'linearGradient',
    'radialGradient',
    'stop',
    'pattern',
    'symbol',
    'use',
    'filter',
    'feGaussianBlur',
    'feOffset',
    'feMerge',
    'feMergeNode',
    'feDropShadow',
    'marker',
    'metadata',
})

HTML_CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; img-src \'self\' data:; style-src \'unsafe-inline\'; '
    'script-src \'unsafe-inline\'; font-src \'self\' data:; base-uri \'none\'; '
    'form-action \'none\'; frame-ancestors \'none\'">'
)

HTML_CSP_META_NOSCRIPT = (
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; img-src \'self\' data:; style-src \'unsafe-inline\'; '
    'script-src \'none\'; font-src \'self\' data:; base-uri \'none\'; '
    'form-action \'none\'; frame-ancestors \'none\'">'
)

_URL_REF_ATTRS: frozenset[str] = frozenset({
    'mask',
    'clip-path',
    'fill',
    'stroke',
    'filter',
    'marker',
    'marker-start',
    'marker-mid',
    'marker-end',
    'style',
})

_FORBIDDEN_ATTRS: frozenset[str] = frozenset({
    'formaction',
    'action',
    'srcdoc',
    'src',
    'actuate',
    'data',
    'codebase',
    'background',
    'ping',
    'poster',
    'dynsrc',
    'lowsrc',
})

_MAX_EMBEDDED_SVG_BYTES = 2 * 1024 * 1024
_MAX_EMBEDDED_SVG_NODES = 20_000

_XML_DECL_RE = re.compile(r'^\s*<\?xml\b[^?]*\?>\s*', re.I)
_DOCTYPE_OR_ENTITY_RE = re.compile(r'<!\s*(?:DOCTYPE|ENTITY)\b', re.I)
_XML_STYLESHEET_RE = re.compile(r'<\?\s*xml-stylesheet\b', re.I)
_CTRL_RE = re.compile(r'[\x00-\x1f\x7f]+')
_URL_HASH_RE = re.compile(r'url\(\s*(["\']?)#([^)"\'\s]+)\1\s*\)', re.I)

_RASTER_DATA_RE = re.compile(
    r'^data:image/(png|jpeg|jpg|gif|webp);base64,([A-Za-z0-9+/=\s]+)$',
    re.I,
)
_SVG_B64_DATA_RE = re.compile(
    r'^data:image/svg\+xml(?:;[a-z0-9_.-]+=[a-z0-9_.-]+)*;base64,([A-Za-z0-9+/=\s]+)$',
    re.I,
)
_SVG_PLAIN_DATA_RE = re.compile(
    r'^data:image/svg\+xml(?:;[a-z0-9_.-]+(?:=[a-z0-9_.-]+)?)*,(.*)$',
    re.I | re.S,
)

_SAFE_LOCAL_URL_FRAGMENT_RE = re.compile(r'^#[A-Za-z0-9_.:-]+$')

_CSS_COMMENT_RE = re.compile(r'/\*.*?(?:\*/|$)', re.S)
_CSS_IMPORT_RE = re.compile(r'@import\b(?:[^;"\']|"[^"]*"|\'[^\']*\')*(?:;|$)', re.I)
_CSS_BEHAVIOR_RE = re.compile(r'(?:behavior|-moz-binding)\s*:[^;{}]*;?', re.I)
_CSS_TAG_BREAKOUT_RE = re.compile(r'<\s*/?\s*(?:style|script)\b', re.I)
_CSS_HEX_ESC_RE = re.compile(r'\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?')
_CSS_EXPR_START_RE = re.compile(r'\bexpression\s*\(', re.I)
_CSS_URL_START_RE = re.compile(r'\burl\s*\(', re.I)
_SVG_OPEN_TAG_RE = re.compile(r'(<svg\b)')


def _split_qname(tag_or_attr: str) -> tuple[str, str]:
    """Split an ElementTree `{ns}local` name into `(namespace_uri, local_name)`."""
    if tag_or_attr.startswith('{') and '}' in tag_or_attr:
        ns, local = tag_or_attr[1:].split('}', 1)
        return ns, local
    return '', tag_or_attr


def _attr_local_name(attr_name: str) -> str:
    _, local = _split_qname(attr_name)
    if ':' in local:
        return local.rsplit(':', 1)[-1]
    return local


def _decode_css_escape_at(s: str, pos: int) -> tuple[str, int]:
    """Decode one CSS backslash escape starting at `s[pos] == '\\\\'`."""
    n = len(s)
    if pos + 1 >= n:
        return '', n
    m_hex = _CSS_HEX_ESC_RE.match(s, pos)
    if m_hex is not None:
        cp = int(m_hex.group(1), 16)
        if cp == 0 or cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF or cp < 0x20 or cp == 0x7F:
            return '', m_hex.end()
        return chr(cp), m_hex.end()
    nxt = s[pos + 1]
    if nxt in '\r\n\f':
        return '', pos + 2
    if ord(nxt) < 0x20 or ord(nxt) == 0x7F:
        return '', pos + 2
    return nxt, pos + 2


def _normalize_css_escapes_outside_strings(css: str) -> str:
    """Decode CSS backslash escapes outside quoted strings so keywords cannot be obfuscated."""
    if '\\' not in css:
        return css
    out: list[str] = []
    in_sq = False
    in_dq = False
    i, n = 0, len(css)
    while i < n:
        ch = css[i]
        if in_sq:
            if ch == '\\' and i + 1 < n:
                out.append(ch)
                out.append(css[i + 1])
                i += 2
                continue
            if ch == "'":
                in_sq = False
            out.append(ch)
            i += 1
            continue
        if in_dq:
            if ch == '\\' and i + 1 < n:
                out.append(ch)
                out.append(css[i + 1])
                i += 2
                continue
            if ch == '"':
                in_dq = False
            out.append(ch)
            i += 1
            continue
        if ch == "'":
            in_sq = True
            out.append(ch)
            i += 1
        elif ch == '"':
            in_dq = True
            out.append(ch)
            i += 1
        elif ch == '\\':
            decoded, nxt_i = _decode_css_escape_at(css, i)
            out.append(decoded)
            i = nxt_i
        else:
            out.append(ch)
            i += 1
    return ''.join(out)


def _decode_css_string_escapes(s: str) -> str:
    """Decode all CSS backslash escapes inside a `url(...)` argument for target inspection."""
    if '\\' not in s:
        return s
    out: list[str] = []
    i, n = 0, len(s)
    while i < n:
        if s[i] == '\\':
            decoded, i = _decode_css_escape_at(s, i)
            out.append(decoded)
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def _find_matching_paren(s: str, open_idx: int) -> int:
    """Return index of matching `)` for `s[open_idx] == '('`, respecting quotes & nested parens."""
    depth = 1
    in_sq = False
    in_dq = False
    i = open_idx + 1
    n = len(s)
    while i < n:
        ch = s[i]
        if in_sq:
            if ch == '\\' and i + 1 < n:
                i += 2
                continue
            if ch == "'":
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
            elif ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return n - 1


def _strip_css_expressions(css: str) -> str:
    """Replace any CSS `expression(...)` call (with balanced parens) with `none`."""
    out: list[str] = []
    pos = 0
    n = len(css)
    while pos < n:
        m = _CSS_EXPR_START_RE.search(css, pos)
        if m is None:
            out.append(css[pos:])
            break
        out.append(css[pos:m.start()])
        close_idx = _find_matching_paren(css, m.end() - 1)
        out.append('none')
        pos = close_idx + 1
    return ''.join(out)


def _sanitize_css_urls(css: str) -> tuple[str, bool]:
    """Filter CSS `url(...)` calls: keep ONLY safe local `#fragment` URLs, replace others with `none`.

    Returns `(sanitized_css, had_unsafe_url)`.
    """
    out: list[str] = []
    pos = 0
    n = len(css)
    had_unsafe = False
    while pos < n:
        m = _CSS_URL_START_RE.search(css, pos)
        if m is None:
            out.append(css[pos:])
            break
        out.append(css[pos:m.start()])
        open_idx = m.end() - 1
        close_idx = _find_matching_paren(css, open_idx)
        raw_inner = css[open_idx + 1:close_idx].strip()

        # Unquote optional matching `'...'` or `"..."`
        unquoted = raw_inner
        if len(unquoted) >= 2 and unquoted[0] == unquoted[-1] and unquoted[0] in ("'", '"'):
            unquoted = unquoted[1:-1]
        decoded_target = _CTRL_RE.sub('', _decode_css_string_escapes(unquoted)).strip()

        if _SAFE_LOCAL_URL_FRAGMENT_RE.fullmatch(decoded_target) and '\\' not in raw_inner:
            out.append(css[m.start():close_idx + 1])
        else:
            had_unsafe = True
            out.append('none')
        pos = close_idx + 1
    return ''.join(out), had_unsafe


def sanitize_css_text(css: str) -> str:
    """Sanitize CSS inside SVG `<style>` blocks or `style` attributes.

    Strips `@import`, `expression(...)`, `behavior:...`, `-moz-binding:...`, HTML tag breakouts,
    and any `url(...)` whose target is not a local fragment `#...`, while preserving
    `url(#mask-id)`, `var(--token)`, `@keyframes`, `@media`, and normal CSS selectors.
    """
    if not isinstance(css, str) or not css:
        return ''
    s = _CSS_COMMENT_RE.sub('', css)
    s = _normalize_css_escapes_outside_strings(s)
    s = _CSS_IMPORT_RE.sub('', s)
    s = _CSS_BEHAVIOR_RE.sub('', s)
    s = _strip_css_expressions(s)
    s, _ = _sanitize_css_urls(s)
    s = _CSS_TAG_BREAKOUT_RE.sub('', s)
    return s


def _css_has_unsafe_construct(css: str) -> bool:
    """Return True if `css` contains any disallowed CSS construct (`@import`, `expression`, external `url()`)."""
    if not isinstance(css, str) or not css.strip():
        return False
    s = _CSS_COMMENT_RE.sub('', css)
    s = _normalize_css_escapes_outside_strings(s)
    if _CSS_IMPORT_RE.search(s):
        return True
    if _CSS_BEHAVIOR_RE.search(s):
        return True
    if _CSS_EXPR_START_RE.search(s):
        return True
    if _CSS_TAG_BREAKOUT_RE.search(s):
        return True
    _, had_unsafe_url = _sanitize_css_urls(s)
    return had_unsafe_url


def _parse_svg_xml(svg: str) -> ET.Element | None:
    """Parse SVG XML safely after rejecting `<!DOCTYPE`, `<!ENTITY`, and `<?xml-stylesheet`."""
    if not isinstance(svg, str) or not svg.strip():
        return None
    cleaned = _XML_DECL_RE.sub('', svg).strip()
    if not cleaned:
        return None
    if _DOCTYPE_OR_ENTITY_RE.search(cleaned) or _XML_STYLESHEET_RE.search(cleaned):
        return None
    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError as exc:
        if 'unbound prefix' in str(exc) and 'xlink:' in cleaned and 'xmlns:xlink' not in cleaned:
            patched = _SVG_OPEN_TAG_RE.sub(
                r'\1 xmlns:xlink="http://www.w3.org/1999/xlink"',
                cleaned,
                count=1,
            )
            try:
                root = ET.fromstring(patched)
            except ET.ParseError:
                return None
        else:
            return None
    root_ns, root_local = _split_qname(root.tag)
    if root_ns not in ('', SVG_NS) or root_local != 'svg':
        return None
    return root


def _is_valid_base64_payload(payload: str) -> bytes | None:
    compact = re.sub(r'\s+', '', payload)
    if not compact:
        return None
    try:
        return base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        return None


def _is_safe_embedded_svg_text(decoded_svg: str) -> bool:
    """Verify decoded SVG from a `data:image/svg+xml` URL contains only safe allowlisted SVG."""
    if not decoded_svg or len(decoded_svg) > _MAX_EMBEDDED_SVG_BYTES:
        return False
    root = _parse_svg_xml(decoded_svg)
    if root is None:
        return False

    node_count = 0
    for el in root.iter():
        node_count += 1
        if node_count > _MAX_EMBEDDED_SVG_NODES:
            return False
        ns, local = _split_qname(el.tag)
        if ns not in ('', SVG_NS) or local not in ALLOWED_SVG_TAGS:
            return False
        if local == 'style':
            if len(el) > 0:
                return False
            if _css_has_unsafe_construct(el.text or ''):
                return False
        for k, v in el.attrib.items():
            attr_ns, _ = _split_qname(k)
            if attr_ns not in ('', SVG_NS, XLINK_NS, _XML_NS):
                return False
            lname = _attr_local_name(k).lower()
            if lname.startswith('on') or lname in _FORBIDDEN_ATTRS:
                return False
            if lname == 'href':
                if not _is_safe_svg_href_inner(v, tag=local, allow_svg_data=False):
                    return False
            elif lname == 'style' or lname in _URL_REF_ATTRS:
                if _css_has_unsafe_construct(v):
                    return False
    return True


def _is_safe_data_image_inner(cleaned: str, *, allow_percent_svg: bool, allow_svg_data: bool) -> bool:
    m_raster = _RASTER_DATA_RE.fullmatch(cleaned)
    if m_raster is not None:
        return _is_valid_base64_payload(m_raster.group(2)) is not None

    if not allow_svg_data:
        return False

    m_svg_b64 = _SVG_B64_DATA_RE.fullmatch(cleaned)
    if m_svg_b64 is not None:
        raw = _is_valid_base64_payload(m_svg_b64.group(1))
        if raw is None or len(raw) > _MAX_EMBEDDED_SVG_BYTES:
            return False
        try:
            decoded = raw.decode('utf-8')
        except UnicodeDecodeError:
            return False
        return _is_safe_embedded_svg_text(decoded)

    if allow_percent_svg:
        header, sep, _ = cleaned.partition(',')
        if sep and ';base64' in header.lower():
            return False
        m_svg_plain = _SVG_PLAIN_DATA_RE.fullmatch(cleaned)
        if m_svg_plain is not None:
            raw_body = m_svg_plain.group(1)
            if len(raw_body) > _MAX_EMBEDDED_SVG_BYTES * 3:
                return False
            decoded = urllib.parse.unquote(raw_body)
            return _is_safe_embedded_svg_text(decoded)

    return False


_MAX_CACHED_DATA_URL_LEN = 65_536


@functools.lru_cache(maxsize=512)
def _is_safe_data_image_cached(cleaned: str) -> bool:
    return _is_safe_data_image_inner(cleaned, allow_percent_svg=False, allow_svg_data=True)


def is_safe_data_image_url(url: str) -> bool:
    """Validate a `t: "image"` `dataURL` value.

    Accepts ONLY:
      - `data:image/(png|jpeg|jpg|gif|webp);base64,<valid-base64>`
      - `data:image/svg+xml;base64,<valid-base64>` whose decoded SVG passes strict allowlist validation

    Rejects `http://`, `https://`, `file://`, `javascript:`, `vbscript:`, `data:text/html`, etc.
    """
    if not isinstance(url, str) or not url or '\x00' in url:
        return False
    cleaned = _CTRL_RE.sub('', url).strip()
    if not cleaned:
        return False
    if len(cleaned) <= _MAX_CACHED_DATA_URL_LEN:
        return _is_safe_data_image_cached(cleaned)
    return _is_safe_data_image_inner(cleaned, allow_percent_svg=False, allow_svg_data=True)


def _is_safe_local_fragment(cleaned: str) -> bool:
    if not cleaned.startswith('#'):
        return False
    return not any(ch.isspace() or ch in '<>"\'\\' for ch in cleaned)


def _is_safe_anchor_href(cleaned: str) -> bool:
    if _is_safe_local_fragment(cleaned):
        return True
    if any(ch.isspace() for ch in cleaned) or '\\' in cleaned:
        return False
    if cleaned.startswith('//'):
        return False

    low = cleaned.lower()
    if low.startswith('https://'):
        parsed = urllib.parse.urlsplit(cleaned)
        return parsed.scheme.lower() == 'https' and bool(parsed.netloc)

    # Reject any explicit scheme (`javascript:`, `vbscript:`, `data:`, `file:`, `http:`, etc.)
    prefix = re.split(r'[/?#]', cleaned, maxsplit=1)[0]
    if ':' in prefix:
        return False
    return True


def _is_safe_svg_href_inner(href: str, *, tag: str = '', allow_svg_data: bool = True) -> bool:
    if not isinstance(href, str):
        return False
    cleaned = _CTRL_RE.sub('', href).strip()
    if not cleaned:
        return False

    if _is_safe_local_fragment(cleaned):
        return True

    local_tag = _attr_local_name(tag).strip().lower() if tag else ''
    if local_tag == 'image':
        return _is_safe_data_image_inner(
            cleaned,
            allow_percent_svg=True,
            allow_svg_data=allow_svg_data,
        )
    if local_tag == 'a':
        return _is_safe_anchor_href(cleaned)
    return False


def is_safe_svg_href(href: str, *, tag: str = '') -> bool:
    """Validate an SVG `href` / `xlink:href` attribute value according to its owning element tag.

    - Local fragment refs (`#id`) are allowed on any tag.
    - `<image>` additionally allows raster `data:image/(png|jpeg|jpg|gif|webp);base64,...`
      and `data:image/svg+xml` (base64 or percent-encoded) ONLY when the decoded SVG passes
      strict allowlist validation with no scripts, handlers, `foreignObject`, or external URLs.
    - `<a>` additionally allows `https://...` and safe schemeless relative paths (rejecting
      `javascript:`, `vbscript:`, `data:`, `file:`, `http://`, and protocol-relative `//...`).
    - All other tags (`<use>`, etc.) allow ONLY `#...` local fragment references.
    """
    return _is_safe_svg_href_inner(href, tag=tag, allow_svg_data=True)


def sanitize_svg_for_html(svg: str) -> str:
    """Parse SVG with XML ElementTree and enforce a strict SVG-namespace element & attribute allowlist.

    Blocks `<!DOCTYPE` / `<!ENTITY`, non-SVG XML namespaces (e.g. XHTML breakout), disallowed
    tags (`<script>`, `<foreignObject>`, `<iframe>`, `<animate>`, `<set>`, `<handler>`, etc.),
    `on*` event handlers, dangerous attributes (`formaction`, `action`, `srcdoc`, `src`), unsafe
    `href`/`xlink:href` values, and unsafe CSS constructs in `<style>` and `style` attributes.
    """
    root = _parse_svg_xml(svg)
    if root is None:
        return ''

    def _clean_node(el: ET.Element) -> None:
        _, el_local = _split_qname(el.tag)
        if el_local == 'style':
            # `<style>` must only contain sanitized CSS text, never nested elements
            for ch in list(el):
                el.remove(ch)
            el.text = sanitize_css_text(el.text or '')
        else:
            for ch in list(el):
                ch_ns, ch_local = _split_qname(ch.tag)
                if ch_ns not in ('', SVG_NS) or ch_local not in ALLOWED_SVG_TAGS:
                    el.remove(ch)
                else:
                    _clean_node(ch)

        for k, v in list(el.attrib.items()):
            attr_ns, _ = _split_qname(k)
            if attr_ns not in ('', SVG_NS, XLINK_NS, _XML_NS):
                el.attrib.pop(k, None)
                continue
            lname = _attr_local_name(k).lower()
            if lname.startswith('on') or lname in _FORBIDDEN_ATTRS:
                el.attrib.pop(k, None)
                continue
            if lname == 'href':
                if not is_safe_svg_href(v, tag=el_local):
                    el.attrib.pop(k, None)
                continue
            if lname == 'style':
                cleaned_css = sanitize_css_text(v)
                if cleaned_css.strip():
                    el.set(k, cleaned_css)
                else:
                    el.attrib.pop(k, None)
                continue
            if lname in _URL_REF_ATTRS:
                el.set(k, sanitize_css_text(v))

    _clean_node(root)
    ET.register_namespace('', SVG_NS)
    ET.register_namespace('xlink', XLINK_NS)
    return ET.tostring(root, encoding='unicode')


def prefix_svg_ids(svg: str, prefix: str) -> str:
    """Prefix SVG element IDs and internal attribute references via XML ElementTree only.

    Rewrites ONLY element `id` attributes, `#...` references in `href`/`xlink:href`, and
    `url(#...)` references in SVG presentation/style attributes (`clip-path`, `mask`, `filter`,
    `fill`, `stroke`, `marker*`, `style`). Never mutates `<text>` or `<tspan>` inner text.
    """
    if not isinstance(svg, str) or not svg or not prefix:
        return svg if isinstance(svg, str) else ''
    root = _parse_svg_xml(svg)
    if root is None:
        return ''

    def _rewrite_url(m: re.Match[str]) -> str:
        quote, ident = m.group(1), m.group(2)
        return f'url({quote}#{prefix}{ident}{quote})'

    for el in root.iter():
        for k, v in list(el.attrib.items()):
            if not v:
                continue
            lname = _attr_local_name(k).lower()
            if lname == 'id':
                el.set(k, f'{prefix}{v}')
            elif lname == 'href' and v.startswith('#') and len(v) > 1:
                el.set(k, f'#{prefix}{v[1:]}')
            elif lname in _URL_REF_ATTRS and 'url(' in v.lower():
                updated = _URL_HASH_RE.sub(_rewrite_url, v)
                if updated != v:
                    el.set(k, updated)

    ET.register_namespace('', SVG_NS)
    ET.register_namespace('xlink', XLINK_NS)
    return ET.tostring(root, encoding='unicode')


__all__ = [
    'SVG_NS',
    'XLINK_NS',
    'ALLOWED_SVG_TAGS',
    'HTML_CSP_META',
    'HTML_CSP_META_NOSCRIPT',
    'is_safe_svg_href',
    'is_safe_data_image_url',
    'sanitize_css_text',
    'sanitize_svg_for_html',
    'prefix_svg_ids',
]
