"""Clickable Interactive SVG post-processor and single-file Offline HTML Architecture Explorer.

Pure Python 3.11+ stdlib + sibling `ve_*` / `engine/theme` modules (zero external dependencies).

Provides:
  - `inject_svg_interactivity(svg_text, element_meta_by_veid)` — safely wraps matching
    `data-ve-id` elements/groups with `<a href="..." target="_blank" rel="noopener noreferrer">`
    (validated via `ve_svg_sanitize.is_safe_svg_href`) and `<title>` tooltips, preserving
    `engine.theme.audit(svg) == []`.
  - `build_interactive_html(svg_text, *, title=..., caption=..., palette=..., views=...)` —
    single-file, 100% offline Architecture Explorer with pan/zoom, instant node search and
    highlight, Light/Dark + all 13 WCAG palettes from `ve_schema.PALETTES`, hover tooltip card,
    cross-view drill-down tabs, `ve_svg_sanitize.sanitize_svg_for_html`, and strict CSP.
  - `write_interactive_html(out_path, ..., root_dir=None)` — symlink-safe atomic write via
    `ve_fs_guard.atomic_write_text_nofollow`.
"""
from __future__ import annotations

import base64
import html as _html
import json
import os
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

_SCR_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCR_DIR not in sys.path:
    sys.path.insert(0, _SCR_DIR)

_SKILL_DIR = pathlib.Path(__file__).resolve().parents[1]
_ROOT = next(
    (p for p in (_SKILL_DIR, *_SKILL_DIR.parents) if (p / 'engine' / 'theme.py').exists()),
    _SKILL_DIR,
)
_ENG_DIR = str(_ROOT / 'engine')
if _ENG_DIR not in sys.path:
    sys.path.insert(0, _ENG_DIR)

import theme as T  # noqa: E402
import ve_fs_guard as _fsg  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_svg_sanitize as _svgsan  # noqa: E402

SVG_NS = _svgsan.SVG_NS
XLINK_NS = _svgsan.XLINK_NS

ET.register_namespace('', SVG_NS)
ET.register_namespace('xlink', XLINK_NS)

MAX_LINK_LEN = 2048
MAX_TOOLTIP_LEN = 500
MAX_SVG_BYTES = 4 * 1024 * 1024
INTERACTIVE_STYLE_ID = 've-interactive-css'

_XML_DECL_RE = re.compile(r'^(\s*<\?xml\b[^?]*\?>\s*)', re.I)
_DOCTYPE_OR_ENTITY_RE = re.compile(r'<!\s*(?:DOCTYPE|ENTITY)\b', re.I)
_XML_STYLESHEET_RE = re.compile(r'<\?\s*xml-stylesheet\b', re.I)
_CTRL_KEEP_NL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+')
_SAFE_LANG_RE = re.compile(r'^[A-Za-z0-9_-]{1,24}$')
_SAFE_VIEW_KEY_RE = re.compile(r'^[A-Za-z0-9._-]{1,64}$')
_STANDALONE_STYLE_RE = re.compile(r'<style(?:\s+[^>]*)?>[^<]*svg\[data-ve-fig\][^<]*</style>', re.S)

_SKIP_SVG_CONTAINERS: frozenset[str] = frozenset({
    'defs',
    'mask',
    'clipPath',
    'pattern',
    'symbol',
    'filter',
    'marker',
    'style',
    'metadata',
    'title',
    'desc',
})

_VIEW_LABELS: dict[str, str] = {
    'overview': 'Overview',
    'module-deps': 'Module Deps',
    'erd': 'ERD',
    'api': 'API',
    'infra': 'Infra',
    'ci-cd': 'CI / CD',
    'diagram': 'Diagram',
}


def _split_qname(tag: str) -> tuple[str, str]:
    if tag.startswith('{') and '}' in tag:
        ns, local = tag[1:].split('}', 1)
        return ns, local
    return '', tag


def _local_tag(el: ET.Element) -> str:
    return _split_qname(el.tag)[1]


def _make_tag(ns: str, local: str) -> str:
    return f'{{{ns}}}{local}' if ns else local


def _clean_safe_link(raw_link: object, *, strict: bool = False) -> str | None:
    """Validate an interactive link via `ve_svg_sanitize.is_safe_svg_href(..., tag='a')`."""
    if raw_link is None or raw_link == '':
        return None
    if not isinstance(raw_link, str):
        if strict:
            raise ValueError(f'link must be a string, got {type(raw_link).__name__}')
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_link):
        if strict:
            raise ValueError('link contains forbidden control characters')
        return None
    cleaned = raw_link.strip()
    if not cleaned or len(cleaned) > MAX_LINK_LEN or not _svgsan.is_safe_svg_href(cleaned, tag='a'):
        if strict:
            raise ValueError(f'unsafe link URL rejected: {cleaned[:60]!r}')
        return None
    return cleaned


def _clean_tooltip(raw_tooltip: object) -> str | None:
    """Normalize plain-text tooltip string (control-char stripped, capped at `MAX_TOOLTIP_LEN`)."""
    if raw_tooltip is None or raw_tooltip == '' or isinstance(raw_tooltip, bool):
        return None
    if not isinstance(raw_tooltip, str):
        return None
    cleaned = _CTRL_KEEP_NL_RE.sub('', raw_tooltip).replace('\r\n', '\n').replace('\r', '\n').strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_TOOLTIP_LEN:
        cleaned = cleaned[:MAX_TOOLTIP_LEN]
    return cleaned


def _set_tooltip_child(el: ET.Element, tooltip: str, ns: str) -> None:
    """Insert or replace `<title data-ve-tooltip="1">` as the first child of `el` (idempotent)."""
    title_tag = _make_tag(ns, 'title')
    for ch in list(el):
        if _local_tag(ch) == 'title' and ch.attrib.get('data-ve-tooltip') == '1':
            el.remove(ch)
    title_el = ET.Element(title_tag, {'data-ve-tooltip': '1'})
    title_el.text = tooltip
    el.insert(0, title_el)


def _apply_anchor_attrs(a_el: ET.Element, safe_link: str) -> None:
    """Set safe `href`, `rel`, and `target` attributes on an SVG `<a>` element."""
    a_el.set('href', safe_link)
    a_el.set('rel', 'noopener noreferrer')
    if safe_link.startswith('#'):
        a_el.attrib.pop('target', None)
    else:
        a_el.set('target', '_blank')
    a_el.set('data-ve-link', '1')


def inject_svg_interactivity(
    svg_text: str,
    element_meta_by_veid: dict[str, dict] | None,
    *,
    strict_links: bool = False,
) -> str:
    """Inject safe clickable `<a>` links and `<title>` tooltips into matching `data-ve-id` SVG nodes.

    - Validates every `link` via `ve_svg_sanitize.is_safe_svg_href(link, tag='a')` (rejecting
      `javascript:`, `data:`, `vbscript:`, `file:`, `http://`, and protocol-relative `//...`).
    - Wraps matching `data-ve-id` groups/elements (and merges consecutive siblings sharing the
      same `data-ve-id`) with `<a href="..." target="_blank" rel="noopener noreferrer">`.
    - Adds `<title>` tooltips without injecting raw hex colors, preserving `T.audit(svg) == []`.
    - Idempotent when called repeatedly on the same SVG.
    """
    if not isinstance(svg_text, str) or not svg_text.strip():
        raise ValueError('svg_text must be a non-empty SVG XML string')
    if len(svg_text.encode('utf-8')) > MAX_SVG_BYTES:
        raise ValueError(f'svg_text exceeds safety cap ({MAX_SVG_BYTES} bytes)')

    xml_decl = ''
    m_decl = _XML_DECL_RE.match(svg_text)
    body = svg_text
    if m_decl:
        xml_decl = m_decl.group(1)
        body = svg_text[m_decl.end():]

    if _DOCTYPE_OR_ENTITY_RE.search(body) or _XML_STYLESHEET_RE.search(body):
        raise ValueError('SVG contains disallowed DOCTYPE, ENTITY, or xml-stylesheet declaration')

    try:
        root = ET.fromstring(body.strip())
    except ET.ParseError as exc:
        raise ValueError(f'Invalid SVG XML: {exc}') from exc

    root_ns, root_local = _split_qname(root.tag)
    if root_ns not in ('', SVG_NS) or root_local != 'svg':
        raise ValueError(f'Expected root <svg> element, got <{root_local}>')

    if not element_meta_by_veid or not isinstance(element_meta_by_veid, dict):
        ET.register_namespace('', SVG_NS)
        ET.register_namespace('xlink', XLINK_NS)
        rendered = ET.tostring(root, encoding='unicode')
        return (xml_decl + rendered) if xml_decl else rendered

    # Pre-normalize metadata map once
    norm_meta: dict[str, dict[str, str]] = {}
    for raw_id, entry in element_meta_by_veid.items():
        if not isinstance(raw_id, str) or not raw_id or not isinstance(entry, dict):
            continue
        raw_link = entry['link'] if 'link' in entry else entry.get('href')
        safe_link = _clean_safe_link(raw_link, strict=strict_links)
        raw_tip = entry['tooltip'] if 'tooltip' in entry else entry.get('title')
        safe_tip = _clean_tooltip(raw_tip)
        raw_view = entry.get('view') or entry.get('target_view')
        safe_view = (
            raw_view.strip()
            if isinstance(raw_view, str) and _SAFE_VIEW_KEY_RE.fullmatch(raw_view.strip())
            else None
        )
        if safe_link or safe_tip or safe_view:
            item: dict[str, str] = {}
            if safe_link:
                item['link'] = safe_link
            if safe_tip:
                item['tooltip'] = safe_tip
            if safe_view:
                item['view'] = safe_view
            norm_meta[raw_id] = item

    if not norm_meta:
        ET.register_namespace('', SVG_NS)
        ET.register_namespace('xlink', XLINK_NS)
        rendered = ET.tostring(root, encoding='unicode')
        return (xml_decl + rendered) if xml_decl else rendered

    a_tag = _make_tag(root_ns, 'a')
    any_links = False

    def _match_veid(el: ET.Element) -> str | None:
        vid = el.attrib.get('data-ve-id')
        if vid and vid in norm_meta:
            return vid
        eid = el.attrib.get('id')
        if eid and eid in norm_meta:
            return eid
        return None

    def _contains_anchor(el: ET.Element) -> bool:
        return any(_local_tag(node) == 'a' for node in el.iter())

    def _process_children(parent: ET.Element, *, inside_anchor: bool) -> None:
        nonlocal any_links
        parent_local = _local_tag(parent)
        if parent_local in _SKIP_SVG_CONTAINERS:
            return

        orig_children = list(parent)
        if not orig_children:
            return

        new_children: list[ET.Element] = []
        idx = 0
        total = len(orig_children)

        while idx < total:
            ch = orig_children[idx]
            ch_local = _local_tag(ch)

            if ch_local in _SKIP_SVG_CONTAINERS:
                new_children.append(ch)
                idx += 1
                continue

            # Idempotent update of an existing wrapper `<a data-ve-link="1" data-ve-id="...">`
            if ch_local == 'a' and ch.attrib.get('data-ve-link') == '1':
                vid = _match_veid(ch)
                if vid is not None:
                    meta = norm_meta[vid]
                    if meta.get('link'):
                        _apply_anchor_attrs(ch, meta['link'])
                        any_links = True
                    if meta.get('view'):
                        ch.set('data-ve-view', meta['view'])
                    if meta.get('tooltip'):
                        _set_tooltip_child(ch, meta['tooltip'], root_ns)
                    new_children.append(ch)
                    idx += 1
                    continue

            vid = _match_veid(ch)
            if vid is not None:
                meta = norm_meta[vid]
                safe_link = meta.get('link')
                safe_tip = meta.get('tooltip')

                if ch_local == 'a':
                    if meta.get('view'):
                        ch.set('data-ve-view', meta['view'])
                    if safe_link:
                        _apply_anchor_attrs(ch, safe_link)
                        any_links = True
                    if safe_tip:
                        _set_tooltip_child(ch, safe_tip, root_ns)
                    _process_children(ch, inside_anchor=True)
                    new_children.append(ch)
                    idx += 1
                    continue

                if safe_link and not inside_anchor and not _contains_anchor(ch):
                    # Group consecutive non-anchor siblings sharing the same data-ve-id
                    run = [ch]
                    j = idx + 1
                    while (
                        j < total
                        and _match_veid(orig_children[j]) == vid
                        and _local_tag(orig_children[j]) != 'a'
                        and not _contains_anchor(orig_children[j])
                    ):
                        run.append(orig_children[j])
                        j += 1

                    a_el = ET.Element(a_tag)
                    a_el.set('data-ve-id', vid)
                    _apply_anchor_attrs(a_el, safe_link)
                    if meta.get('view'):
                        a_el.set('data-ve-view', meta['view'])
                    if safe_tip:
                        _set_tooltip_child(a_el, safe_tip, root_ns)
                    for item in run:
                        if meta.get('view'):
                            item.set('data-ve-view', meta['view'])
                        a_el.append(item)
                        _process_children(item, inside_anchor=True)
                    new_children.append(a_el)
                    any_links = True
                    idx = j
                    continue

                # Skip wrapping when already inside <a>, when ch contains a descendant <a>, or when link is absent
                if meta.get('view'):
                    ch.set('data-ve-view', meta['view'])
                if safe_tip:
                    _set_tooltip_child(ch, safe_tip, root_ns)
                if safe_link and _contains_anchor(ch):
                    for desc in ch.iter():
                        if _local_tag(desc) == 'a':
                            desc_vid = desc.attrib.get('data-ve-id')
                            if not desc_vid or desc_vid == vid:
                                _apply_anchor_attrs(desc, safe_link)
                                if meta.get('view'):
                                    desc.set('data-ve-view', meta['view'])
                                any_links = True
                _process_children(ch, inside_anchor=inside_anchor)
                new_children.append(ch)
                idx += 1
                continue

            _process_children(ch, inside_anchor=(inside_anchor or ch_local == 'a'))
            new_children.append(ch)
            idx += 1

        # Replace children cleanly in parent
        parent[:] = new_children

    _process_children(root, inside_anchor=False)

    # Inject a minimal token-free hover cursor/opacity rule when links exist (0 raw hexes -> T.audit == [])
    for ch in list(root):
        if _local_tag(ch) == 'style' and ch.attrib.get('id') == INTERACTIVE_STYLE_ID:
            root.remove(ch)

    if any_links:
        style_el = ET.Element(_make_tag(root_ns, 'style'), {'id': INTERACTIVE_STYLE_ID})
        style_el.text = (
            'a[data-ve-link]{cursor:pointer}'
            'a[data-ve-link]:hover{opacity:.86}'
            'a[data-ve-link]:focus-visible{outline:2px solid var(--l4);outline-offset:2px}'
        )
        insert_at = 0
        for i, ch in enumerate(root):
            if _local_tag(ch) in ('metadata', 'defs', 'style', 'title', 'desc'):
                insert_at = i + 1
            else:
                break
        root.insert(insert_at, style_el)

    ET.register_namespace('', SVG_NS)
    ET.register_namespace('xlink', XLINK_NS)
    rendered = ET.tostring(root, encoding='unicode')
    return (xml_decl + rendered) if xml_decl else rendered


# ───────────────────────── Offline HTML Architecture Explorer ─────────────────────────

def _strip_standalone_tokens(svg_text: str) -> str:
    """Remove standalone scoped token `<style>` so the HTML Explorer theme/palette switcher controls colors."""
    if not svg_text or 'svg[data-ve-fig]' not in svg_text:
        return svg_text
    cleaned = _STANDALONE_STYLE_RE.sub('', svg_text)
    cleaned = re.sub(r'\s+data-ve-fig="[^"]*"', '', cleaned, count=1)
    return cleaned


def _inline_fonts_css() -> str:
    """Inline local WOFF2 fonts as data URLs so the HTML Explorer is 100% offline."""
    fonts_dir = _ROOT / 'assets' / 'fonts'
    css_file = fonts_dir / 'fonts.css'
    if not css_file.is_file():
        return ''
    try:
        css = css_file.read_text(encoding='utf-8')
    except OSError:
        return ''

    def _embed(match: re.Match[str]) -> str:
        rel_name = match.group(1).strip().strip('"\'')
        target = fonts_dir / rel_name
        try:
            raw = target.read_bytes()
        except OSError:
            return match.group(0)
        b64 = base64.b64encode(raw).decode('ascii')
        return f'url(data:font/woff2;base64,{b64})'

    return re.sub(r'url\(([^)]+\.woff2)\)', _embed, css)


def _tokens_css() -> str:
    tok_file = _ROOT / 'dist' / 'assets' / 'tokens.css'
    if tok_file.is_file():
        try:
            return tok_file.read_text(encoding='utf-8')
        except OSError:
            pass
    return T.stylesheet()


_PALETTE_KEY_RE = re.compile(r'^[a-z][a-z0-9-]{0,40}$')
_HEX_COLOR_RE = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$')


def _palette_rules_for(name: str, pal: dict) -> str:
    """Build `[data-palette="<name>"]` light + dark CSS custom property rules (strictly validated)."""
    tokens = pal.get('tokens') or {}
    fills = pal.get('fills') or {}
    if not tokens and not fills:
        return ''
    safe_name = re.sub(r'[^a-zA-Z0-9_-]+', '-', str(name)).strip('-') or 'custom'
    l_parts: list[str] = []
    d_parts: list[str] = []
    for section in (tokens, fills):
        if not isinstance(section, dict):
            continue
        for k, pair in section.items():
            if not isinstance(k, str) or not _PALETTE_KEY_RE.fullmatch(k):
                continue
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                continue
            lh, dh = pair[0], pair[1]
            if (
                not isinstance(lh, str)
                or not isinstance(dh, str)
                or not _HEX_COLOR_RE.fullmatch(lh)
                or not _HEX_COLOR_RE.fullmatch(dh)
            ):
                continue
            l_parts.append(f'--{k}:{lh}')
            d_parts.append(f'--{k}:{dh}')
    if not l_parts:
        return ''
    l_css = ';'.join(l_parts)
    d_css = ';'.join(d_parts)
    return (
        f':root[data-palette="{safe_name}"],:root[data-theme="light"][data-palette="{safe_name}"]{{{l_css}}}\n'
        f':root[data-theme="dark"][data-palette="{safe_name}"]{{{d_css}}}\n'
        f'@media (prefers-color-scheme:dark){{:root:not([data-theme="light"])[data-palette="{safe_name}"]{{{d_css}}}}}\n'
    )


def _resolve_initial_palette(palette: str | dict | None) -> tuple[str, dict[str, dict]]:
    """Return `(initial_palette_name, palette_catalog)` including all 12 `ve_schema.PALETTES`."""
    catalog: dict[str, dict] = {
        k: {'name': k, 'tokens': dict(v.get('tokens') or {}), 'fills': dict(v.get('fills') or {})}
        for k, v in VS.PALETTES.items()
    }
    if palette is None or palette == '':
        return 'default', catalog
    if isinstance(palette, str):
        p_name = palette.strip()
        if p_name in catalog:
            return p_name, catalog
        return 'default', catalog
    if isinstance(palette, dict):
        p_name = str(palette.get('name') or 'custom').strip() or 'custom'
        if p_name in catalog and not palette.get('tokens') and not palette.get('fills'):
            return p_name, catalog
        safe_name = re.sub(r'[^a-zA-Z0-9_-]+', '-', p_name).strip('-') or 'custom'
        catalog[safe_name] = {
            'name': safe_name,
            'tokens': dict(palette.get('tokens') or {}),
            'fills': dict(palette.get('fills') or {}),
        }
        return safe_name, catalog
    return 'default', catalog


def _human_view_label(key: str) -> str:
    low = key.strip().lower()
    if low in _VIEW_LABELS:
        return _VIEW_LABELS[low]
    return ' '.join(part.capitalize() for part in re.split(r'[-_\s]+', key.strip()) if part) or key


def _safe_json_for_script(obj: object) -> str:
    """JSON-serialize data safely for embedding inside `<script>` (prevents `</script>` breakout)."""
    return (
        json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
        .replace('&', '\\u0026')
        .replace('<', '\\u003c')
        .replace('>', '\\u003e')
    )


_EXPLORER_HTML = r"""<!doctype html>
<html lang="%(lang)s" data-theme="light" data-palette="%(initial_palette)s">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
%(csp)s
<title>%(title)s</title>
<style>
%(tokens)s
%(palettes_css)s
%(fonts)s
*,*::before,*::after{box-sizing:border-box}
html,body{height:100%%;margin:0}
body{background:var(--bg,#E8EDF4);color:var(--ink,#111A2B);font-family:Nunito,system-ui,-apple-system,sans-serif;display:flex;flex-direction:column;overflow:hidden}
.ve-topbar{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 16px;background:var(--card,#FFFFFF);border-bottom:1px solid var(--line,#C9D4E3);flex-wrap:wrap;z-index:20}
.ve-brand{min-width:140px}
.ve-title{margin:0;font-size:17px;font-weight:700;line-height:1.25}
.ve-caption{font-size:13px;color:var(--muted,#5C6B82);margin-top:2px}
.ve-controls{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ve-search-wrap{display:flex;align-items:center;gap:6px;background:var(--paper,#EDF0F4);border:1px solid var(--line,#C9D4E3);border-radius:8px;padding:3px 8px}
.ve-search-wrap:focus-within{border-color:var(--l4,#1E5AE8)}
.ve-search-input{border:none;outline:none;background:transparent;color:var(--ink,#111A2B);font:500 13px/1.3 Nunito,system-ui,sans-serif;width:180px}
.ve-search-count{font-size:12px;font-weight:700;color:var(--muted,#5C6B82);min-width:44px;text-align:right}
.ve-btn,.ve-select{appearance:none;border:1px solid var(--line,#C9D4E3);background:var(--paper,#EDF0F4);color:var(--ink,#111A2B);border-radius:8px;padding:5px 10px;font:600 13px/1.2 Nunito,system-ui,sans-serif;cursor:pointer}
.ve-btn:hover,.ve-select:hover{background:var(--fill-soft,#F2F6FB);border-color:var(--l4,#1E5AE8)}
.ve-btn-icon{padding:3px 7px;font-size:12px;border-radius:6px}
.ve-zoom-group{display:inline-flex;align-items:center;gap:4px}
.ve-zoom-pct{font-size:12px;font-weight:700;color:var(--muted,#5C6B82);min-width:42px;text-align:center}
.ve-tabs{display:flex;align-items:center;gap:6px;padding:8px 16px;background:var(--card,#FFFFFF);border-bottom:1px solid var(--line,#C9D4E3);overflow-x:auto;z-index:15}
.ve-tab{appearance:none;border:1px solid var(--line,#C9D4E3);background:var(--paper,#EDF0F4);color:var(--muted,#5C6B82);border-radius:999px;padding:5px 13px;font:600 13px/1.2 Nunito,system-ui,sans-serif;cursor:pointer;white-space:nowrap}
.ve-tab:hover{color:var(--ink,#111A2B);border-color:var(--l4,#1E5AE8)}
.ve-tab.is-active{background:var(--l4,#1E5AE8);border-color:var(--l4,#1E5AE8);color:var(--chip-fg,#FFFFFF)}
.ve-viewport{position:relative;flex:1;overflow:hidden;cursor:grab;user-select:none;background:var(--bg,#E8EDF4)}
.ve-viewport.is-panning{cursor:grabbing}
.ve-stage{position:absolute;top:0;left:0;transform-origin:0 0;will-change:transform}
.ve-view{display:none;padding:24px}
.ve-view.is-active{display:block}
.ve-card{background:var(--paper,#EDF0F4);border:1px solid var(--line,#C9D4E3);border-radius:14px;padding:20px;box-shadow:0 8px 28px var(--shadow,rgba(17,26,43,.07))}
.ve-card svg{display:block;max-width:none;height:auto}
.ve-search-dim{opacity:.22;transition:opacity .15s ease}
.ve-search-hit{opacity:1!important;filter:drop-shadow(0 0 6px var(--l4,#1E5AE8))}
.ve-search-current{opacity:1!important;filter:drop-shadow(0 0 10px var(--warn,#E8930C))}
.ve-tooltip{position:fixed;z-index:40;max-width:340px;padding:8px 11px;border-radius:9px;background:var(--card,#FFFFFF);color:var(--ink,#111A2B);border:1px solid var(--line-strong,var(--line,#C9D4E3));box-shadow:0 8px 24px var(--shadow,rgba(17,26,43,.14));pointer-events:none;font-size:13px;line-height:1.4}
.ve-tooltip[hidden]{display:none}
.ve-tooltip-id{font-weight:700;font-size:12px;color:var(--l4,#1E5AE8);margin-bottom:2px}
.ve-tooltip-body{white-space:pre-wrap;word-break:break-word}
.ve-tooltip-link{margin-top:4px;font-size:11px;color:var(--muted,#5C6B82);word-break:break-all}
.ve-statusbar{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:6px 16px;font-size:12px;color:var(--muted,#5C6B82);background:var(--card,#FFFFFF);border-top:1px solid var(--line,#C9D4E3)}
@media (prefers-reduced-motion:reduce){.ve-search-dim{transition:none}}
</style>
</head>
<body>
<header class="ve-topbar">
  <div class="ve-brand">
    <h1 class="ve-title">%(title)s</h1>
    %(caption_html)s
  </div>
  <div class="ve-controls">
    <div class="ve-search-wrap" role="search">
      <input type="search" id="ve-search" class="ve-search-input" placeholder="Search nodes or IDs (/)" aria-label="Search diagram nodes">
      <span id="ve-search-count" class="ve-search-count"></span>
      <button type="button" id="ve-search-clear" class="ve-btn ve-btn-icon" aria-label="Clear search" title="Clear search">x</button>
    </div>
    <div class="ve-zoom-group" aria-label="Zoom controls">
      <button type="button" id="ve-zoom-out" class="ve-btn" aria-label="Zoom out" title="Zoom out (-)">-</button>
      <span id="ve-zoom-pct" class="ve-zoom-pct">100%%</span>
      <button type="button" id="ve-zoom-in" class="ve-btn" aria-label="Zoom in" title="Zoom in (+)">+</button>
      <button type="button" id="ve-zoom-fit" class="ve-btn" title="Fit diagram to viewport">Fit</button>
      <button type="button" id="ve-zoom-reset" class="ve-btn" title="Reset zoom to 100%% (0)">100%%</button>
    </div>
    <label for="ve-palette" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)">Palette</label>
    <select id="ve-palette" class="ve-select" aria-label="Color palette">
%(palette_options_html)s
    </select>
    <button type="button" id="ve-theme" class="ve-btn" aria-label="Toggle light or dark theme">Dark</button>
  </div>
</header>
%(tabs_html)s
<main id="ve-viewport" class="ve-viewport" tabindex="0" aria-label="Interactive diagram canvas">
  <div id="ve-stage" class="ve-stage">
%(views_html)s
  </div>
</main>
<div id="ve-tooltip" class="ve-tooltip" role="tooltip" hidden>
  <div id="ve-tooltip-id" class="ve-tooltip-id"></div>
  <div id="ve-tooltip-body" class="ve-tooltip-body"></div>
  <div id="ve-tooltip-link" class="ve-tooltip-link"></div>
</div>
<footer class="ve-statusbar">
  <span>Scroll to zoom | Drag to pan | Click linked nodes to open or drill down</span>
  <span id="ve-status-view">%(initial_view_label)s</span>
</footer>
<script>
(function(){
  var VIEW_KEYS = %(view_keys_json)s;
  var viewport = document.getElementById('ve-viewport');
  var stage = document.getElementById('ve-stage');
  var searchInput = document.getElementById('ve-search');
  var searchCount = document.getElementById('ve-search-count');
  var searchClear = document.getElementById('ve-search-clear');
  var zoomOutBtn = document.getElementById('ve-zoom-out');
  var zoomInBtn = document.getElementById('ve-zoom-in');
  var zoomFitBtn = document.getElementById('ve-zoom-fit');
  var zoomResetBtn = document.getElementById('ve-zoom-reset');
  var zoomPct = document.getElementById('ve-zoom-pct');
  var paletteSel = document.getElementById('ve-palette');
  var themeBtn = document.getElementById('ve-theme');
  var statusView = document.getElementById('ve-status-view');
  var tooltipEl = document.getElementById('ve-tooltip');
  var tooltipId = document.getElementById('ve-tooltip-id');
  var tooltipBody = document.getElementById('ve-tooltip-body');
  var tooltipLink = document.getElementById('ve-tooltip-link');
  var viewNodes = Array.prototype.slice.call(document.querySelectorAll('.ve-view'));
  var tabButtons = Array.prototype.slice.call(document.querySelectorAll('.ve-tab'));

  var state = { scale: 1, tx: 24, ty: 24, activeView: VIEW_KEYS[0] || '', matches: [], matchIdx: -1 };
  var panning = false, moved = false, startX = 0, startY = 0, startTx = 0, startTy = 0;

  function applyTransform(){
    stage.style.transform = 'translate(' + state.tx.toFixed(1) + 'px,' + state.ty.toFixed(1) + 'px) scale(' + state.scale.toFixed(4) + ')';
    if (zoomPct) zoomPct.textContent = Math.round(state.scale * 100) + '%%';
  }

  function activeViewEl(){
    for (var i = 0; i < viewNodes.length; i++){
      if (viewNodes[i].classList.contains('is-active')) return viewNodes[i];
    }
    return viewNodes[0] || null;
  }

  function fitToViewport(){
    var v = activeViewEl();
    if (!v || !viewport) return;
    var svg = v.querySelector('svg');
    var vw = viewport.clientWidth || 960;
    var vh = viewport.clientHeight || 640;
    var sw = 800, sh = 500;
    if (svg){
      var vb = svg.getAttribute('viewBox');
      if (vb){
        var parts = vb.trim().split(/[\s,]+/);
        if (parts.length === 4){
          sw = parseFloat(parts[2]) || sw;
          sh = parseFloat(parts[3]) || sh;
          if (!svg.style.width) svg.style.width = sw + 'px';
          if (!svg.style.height) svg.style.height = sh + 'px';
        }
      } else {
        var r = svg.getBoundingClientRect();
        if (r.width > 0 && r.height > 0){
          sw = r.width / state.scale;
          sh = r.height / state.scale;
        }
      }
    }
    var cardW = sw + 88;
    var cardH = sh + 88;
    var s = Math.min((vw - 32) / cardW, (vh - 32) / cardH, 1.25);
    state.scale = Math.max(0.2, Math.min(4, isFinite(s) && s > 0 ? s : 1));
    state.tx = Math.max(12, (vw - cardW * state.scale) / 2);
    state.ty = Math.max(12, (vh - cardH * state.scale) / 2);
    applyTransform();
  }

  function zoomAt(factor, cx, cy){
    var next = Math.max(0.2, Math.min(8, state.scale * factor));
    var ratio = next / state.scale;
    state.tx = cx - (cx - state.tx) * ratio;
    state.ty = cy - (cy - state.ty) * ratio;
    state.scale = next;
    applyTransform();
  }

  function resetZoom(){
    state.scale = 1;
    state.tx = 24;
    state.ty = 24;
    applyTransform();
  }

  function clearSearchHighlights(root){
    if (!root) return;
    var flagged = root.querySelectorAll('.ve-search-hit,.ve-search-dim,.ve-search-current');
    flagged.forEach(function(el){
      el.classList.remove('ve-search-hit', 've-search-dim', 've-search-current');
    });
  }

  function collectSearchableTargets(svg){
    var seen = [];
    var byId = svg.querySelectorAll('[data-ve-id]');
    byId.forEach(function(el){
      var vid = el.getAttribute('data-ve-id');
      var par = el.parentElement;
      if (par && par !== svg && par.getAttribute && par.getAttribute('data-ve-id') === vid) return;
      if (seen.indexOf(el) === -1) seen.push(el);
    });
    var texts = svg.querySelectorAll('text');
    texts.forEach(function(t){
      var host = t.closest('[data-ve-id]') || t.parentElement || t;
      if (host && host !== svg && host.parentElement && host.parentElement !== svg &&
          host.getAttribute('data-ve-id') && host.parentElement.getAttribute('data-ve-id') === host.getAttribute('data-ve-id')){
        host = host.parentElement;
      }
      if (host && host !== svg && seen.indexOf(host) === -1) seen.push(host);
    });
    return seen;
  }

  function runSearch(query){
    var v = activeViewEl();
    if (!v) return;
    var svg = v.querySelector('svg');
    if (!svg) return;
    clearSearchHighlights(svg);
    state.matches = [];
    state.matchIdx = -1;
    var q = (query || '').trim().toLowerCase();
    if (!q){
      if (searchCount) searchCount.textContent = '';
      return;
    }
    var targets = collectSearchableTargets(svg);
    var hits = [];
    targets.forEach(function(el){
      var vid = (el.getAttribute('data-ve-id') || '').toLowerCase();
      var txt = (el.textContent || '').toLowerCase();
      if ((vid && vid.indexOf(q) !== -1) || (txt && txt.indexOf(q) !== -1)){
        hits.push(el);
      }
    });
    if (hits.length){
      Array.prototype.slice.call(svg.children).forEach(function(ch){
        var tag = (ch.tagName || '').toLowerCase();
        if (tag === 'defs' || tag === 'style' || tag === 'metadata' || tag === 'title' || tag === 'desc') return;
        ch.classList.add('ve-search-dim');
      });
      hits.forEach(function(el){
        el.classList.remove('ve-search-dim');
        el.classList.add('ve-search-hit');
        var top = el;
        while (top && top.parentElement && top.parentElement !== svg){
          top = top.parentElement;
        }
        if (top && top.parentElement === svg){
          top.classList.remove('ve-search-dim');
        }
      });
      state.matches = hits;
      focusMatch(0);
    } else if (searchCount){
      searchCount.textContent = '0';
    }
  }

  function focusMatch(idx){
    if (!state.matches.length) return;
    state.matches.forEach(function(el){ el.classList.remove('ve-search-current'); });
    state.matchIdx = ((idx %% state.matches.length) + state.matches.length) %% state.matches.length;
    var cur = state.matches[state.matchIdx];
    cur.classList.add('ve-search-current');
    if (searchCount) searchCount.textContent = (state.matchIdx + 1) + '/' + state.matches.length;
    if (viewport && cur.getBoundingClientRect){
      var vr = viewport.getBoundingClientRect();
      var er = cur.getBoundingClientRect();
      if (er.width > 0 || er.height > 0){
        var cx = er.left + er.width / 2;
        var cy = er.top + er.height / 2;
        state.tx += (vr.left + vr.width / 2) - cx;
        state.ty += (vr.top + vr.height / 2) - cy;
        applyTransform();
      }
    }
  }

  function switchView(viewKey){
    if (!viewKey) return false;
    var found = false;
    viewNodes.forEach(function(node){
      var isTarget = node.getAttribute('data-view') === viewKey;
      node.classList.toggle('is-active', isTarget);
      if (isTarget) found = true;
    });
    if (!found) return false;
    state.activeView = viewKey;
    tabButtons.forEach(function(btn){
      var act = btn.getAttribute('data-view') === viewKey;
      btn.classList.toggle('is-active', act);
      btn.setAttribute('aria-selected', act ? 'true' : 'false');
      if (act && statusView) statusView.textContent = btn.textContent || viewKey;
    });
    hideTooltip();
    fitToViewport();
    if (searchInput && searchInput.value.trim()){
      runSearch(searchInput.value);
    }
    return true;
  }

  function hideTooltip(){
    if (tooltipEl) tooltipEl.hidden = true;
  }

  function findInteractiveTarget(node){
    var cur = node;
    while (cur && cur !== stage && cur !== document.body){
      if (cur.tagName){
        var hasId = cur.hasAttribute('data-ve-id');
        var hasLink = cur.tagName.toLowerCase() === 'a' && cur.hasAttribute('href');
        var directTitle = null;
        for (var i = 0; i < cur.children.length; i++){
          if (cur.children[i].tagName && cur.children[i].tagName.toLowerCase() === 'title'){
            directTitle = cur.children[i];
            break;
          }
        }
        if (hasId || hasLink || directTitle){
          return { el: cur, titleEl: directTitle };
        }
      }
      cur = cur.parentElement;
    }
    return null;
  }

  function updateTooltip(ev){
    if (!tooltipEl || panning) return;
    var hit = findInteractiveTarget(ev.target);
    if (!hit){ hideTooltip(); return; }
    var el = hit.el;
    var vid = el.getAttribute('data-ve-id') || '';
    var anchor = el.tagName.toLowerCase() === 'a' ? el : el.closest('a[href]');
    var titleEl = hit.titleEl;
    if (!titleEl && anchor){
      for (var j = 0; j < anchor.children.length; j++){
        if (anchor.children[j].tagName && anchor.children[j].tagName.toLowerCase() === 'title'){
          titleEl = anchor.children[j];
          break;
        }
      }
    }
    var titleText = titleEl ? (titleEl.textContent || '').trim() : '';
    var href = anchor ? (anchor.getAttribute('href') || '').trim() : '';
    if (!titleText && !href && !vid){ hideTooltip(); return; }
    tooltipId.textContent = vid;
    tooltipId.style.display = vid ? 'block' : 'none';
    tooltipBody.textContent = titleText;
    tooltipBody.style.display = titleText ? 'block' : 'none';
    tooltipLink.textContent = href ? ('Link: ' + href) : '';
    tooltipLink.style.display = href ? 'block' : 'none';
    tooltipEl.hidden = false;
    var pad = 14;
    var tw = tooltipEl.offsetWidth || 220;
    var th = tooltipEl.offsetHeight || 54;
    var left = Math.min(window.innerWidth - tw - 10, ev.clientX + pad);
    var top = Math.min(window.innerHeight - th - 10, ev.clientY + pad);
    tooltipEl.style.left = Math.max(8, left) + 'px';
    tooltipEl.style.top = Math.max(8, top) + 'px';
  }

  if (viewport){
    viewport.addEventListener('wheel', function(ev){
      ev.preventDefault();
      var rect = viewport.getBoundingClientRect();
      var factor = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
      zoomAt(factor, ev.clientX - rect.left, ev.clientY - rect.top);
    }, { passive: false });

    viewport.addEventListener('pointerdown', function(ev){
      if (ev.button !== 0) return;
      panning = true;
      moved = false;
      startX = ev.clientX;
      startY = ev.clientY;
      startTx = state.tx;
      startTy = state.ty;
      viewport.classList.add('is-panning');
      hideTooltip();
    });

    window.addEventListener('pointermove', function(ev){
      if (panning){
        var dx = ev.clientX - startX;
        var dy = ev.clientY - startY;
        if (Math.abs(dx) > 4 || Math.abs(dy) > 4) moved = true;
        state.tx = startTx + dx;
        state.ty = startTy + dy;
        applyTransform();
      } else {
        updateTooltip(ev);
      }
    });

    window.addEventListener('pointerup', function(){
      if (!panning) return;
      panning = false;
      viewport.classList.remove('is-panning');
    });

    viewport.addEventListener('pointerleave', hideTooltip);

    viewport.addEventListener('click', function(ev){
      if (moved){ ev.preventDefault(); moved = false; return; }
      var viewTarget = ev.target && ev.target.closest ? ev.target.closest('[data-ve-view]') : null;
      if (viewTarget){
        var vk = viewTarget.getAttribute('data-ve-view');
        if (vk && VIEW_KEYS.indexOf(vk) !== -1){
          ev.preventDefault();
          switchView(vk);
          return;
        }
      }
      var anchor = ev.target && ev.target.closest ? ev.target.closest('a[href]') : null;
      if (anchor){
        var href = (anchor.getAttribute('href') || '').trim();
        if (href.charAt(0) === '#'){
          var slug = href.slice(1).replace(/^v\d+-/, '');
          if (slug.indexOf('view-') === 0) slug = slug.slice(5);
          if (VIEW_KEYS.indexOf(slug) !== -1){
            ev.preventDefault();
            switchView(slug);
          }
        }
      }
    });
  }

  if (zoomInBtn) zoomInBtn.addEventListener('click', function(){
    var rect = viewport.getBoundingClientRect();
    zoomAt(1.2, rect.width / 2, rect.height / 2);
  });
  if (zoomOutBtn) zoomOutBtn.addEventListener('click', function(){
    var rect = viewport.getBoundingClientRect();
    zoomAt(1 / 1.2, rect.width / 2, rect.height / 2);
  });
  if (zoomFitBtn) zoomFitBtn.addEventListener('click', fitToViewport);
  if (zoomResetBtn) zoomResetBtn.addEventListener('click', resetZoom);

  if (searchInput){
    searchInput.addEventListener('input', function(){ runSearch(searchInput.value); });
    searchInput.addEventListener('keydown', function(ev){
      if (ev.key === 'Enter' && state.matches.length){
        ev.preventDefault();
        focusMatch(state.matchIdx + (ev.shiftKey ? -1 : 1));
      } else if (ev.key === 'Escape'){
        searchInput.value = '';
        runSearch('');
        searchInput.blur();
      }
    });
  }
  if (searchClear) searchClear.addEventListener('click', function(){
    if (searchInput){ searchInput.value = ''; searchInput.focus(); }
    runSearch('');
  });

  if (paletteSel){
    paletteSel.addEventListener('change', function(){
      document.documentElement.setAttribute('data-palette', paletteSel.value || 'default');
    });
  }

  function toggleTheme(){
    var root = document.documentElement;
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    if (themeBtn) themeBtn.textContent = next === 'dark' ? 'Light' : 'Dark';
  }
  if (themeBtn) themeBtn.addEventListener('click', toggleTheme);

  tabButtons.forEach(function(btn){
    btn.addEventListener('click', function(){
      switchView(btn.getAttribute('data-view'));
    });
  });

  document.addEventListener('keydown', function(ev){
    if (ev.target && (ev.target.tagName === 'INPUT' || ev.target.tagName === 'SELECT' || ev.target.tagName === 'TEXTAREA')) return;
    if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
    if (ev.key === '/'){ ev.preventDefault(); if (searchInput) searchInput.focus(); }
    else if (ev.key === '+' || ev.key === '='){ ev.preventDefault(); zoomInBtn && zoomInBtn.click(); }
    else if (ev.key === '-'){ ev.preventDefault(); zoomOutBtn && zoomOutBtn.click(); }
    else if (ev.key === '0'){ ev.preventDefault(); resetZoom(); }
    else if (ev.key === 'f' || ev.key === 'F'){ ev.preventDefault(); fitToViewport(); }
    else if (ev.key === 't' || ev.key === 'T'){ ev.preventDefault(); toggleTheme(); }
  });

  window.addEventListener('resize', fitToViewport);
  fitToViewport();
})();
</script>
</body>
</html>
"""


def build_interactive_html(
    svg_text: str = '',
    *,
    title: str = 'Diagram',
    caption: str = '',
    palette: str | dict | None = None,
    views: dict[str, str] | None = None,
    lang: str = 'en',
    inline_fonts: bool = True,
) -> str:
    """Build a single-file, 100% offline interactive HTML Architecture Explorer.

    Features:
      - Pan & zoom (mouse wheel, click-drag, zoom +/-, fit, 100%% reset)
      - Instant node search & highlight box across `<text>` and `data-ve-id` elements
      - Light / Dark theme toggle and all 13 WCAG palettes from `ve_schema.PALETTES`
      - Floating hover tooltip card (populated strictly via `textContent`)
      - Clickable cross-view drill-down tabs when `views: dict[str, str]` is supplied
      - Strict SVG sanitization (`ve_svg_sanitize.sanitize_svg_for_html`) and `HTML_CSP_META`
    """
    ordered_views: list[tuple[str, str]] = []
    if isinstance(views, dict) and views:
        seen_keys: set[str] = set()
        for raw_k, raw_v in views.items():
            k = str(raw_k).strip()
            if not k or k in seen_keys:
                continue
            seen_keys.add(k)
            ordered_views.append((k, str(raw_v or '')))
        if isinstance(svg_text, str) and svg_text.strip():
            existing_svgs = {v.strip() for _, v in ordered_views}
            if svg_text.strip() not in existing_svgs and 'overview' not in seen_keys and 'diagram' not in seen_keys:
                ordered_views.insert(0, ('overview', svg_text))
    else:
        ordered_views.append(('diagram', str(svg_text or '')))

    initial_palette, palette_catalog = _resolve_initial_palette(palette)
    palettes_css = ''.join(_palette_rules_for(name, pdata) for name, pdata in palette_catalog.items())

    palette_option_lines: list[str] = []
    for pname in palette_catalog:
        esc_p = _html.escape(pname, quote=True)
        sel_attr = ' selected' if pname == initial_palette else ''
        palette_option_lines.append(
            f'      <option value="{esc_p}"{sel_attr}>{_html.escape(pname.capitalize(), quote=True)}</option>'
        )

    multi_view = len(ordered_views) > 1
    tab_lines: list[str] = []
    view_blocks: list[str] = []
    view_keys: list[str] = []
    initial_view_label = _human_view_label(ordered_views[0][0])

    for idx, (vkey, raw_svg) in enumerate(ordered_views, 1):
        view_keys.append(vkey)
        stripped = _strip_standalone_tokens(raw_svg)
        safe_svg = _svgsan.sanitize_svg_for_html(stripped) if stripped.strip() else ''
        if safe_svg and multi_view:
            safe_svg = _svgsan.prefix_svg_ids(safe_svg, f'v{idx}-')
        esc_key = _html.escape(vkey, quote=True)
        esc_label = _html.escape(_human_view_label(vkey), quote=True)
        act_cls = ' is-active' if idx == 1 else ''
        sel_str = 'true' if idx == 1 else 'false'
        view_blocks.append(
            f'    <section class="ve-view{act_cls}" data-view="{esc_key}" role="tabpanel">\n'
            f'      <div class="ve-card">{safe_svg}</div>\n'
            f'    </section>'
        )
        if multi_view:
            tab_lines.append(
                f'  <button type="button" class="ve-tab{act_cls}" role="tab" '
                f'aria-selected="{sel_str}" data-view="{esc_key}">{esc_label}</button>'
            )

    tabs_html = (
        '<nav id="ve-tabs" class="ve-tabs" role="tablist" aria-label="Architecture views">\n'
        + '\n'.join(tab_lines)
        + '\n</nav>'
        if multi_view
        else ''
    )

    caption_str = str(caption or '').strip()
    caption_html = f'<div class="ve-caption">{_html.escape(caption_str, quote=True)}</div>' if caption_str else ''
    raw_lang = str(lang or 'en').strip()
    safe_lang = _html.escape(raw_lang if _SAFE_LANG_RE.fullmatch(raw_lang) else 'en', quote=True)

    return _EXPLORER_HTML % {
        'lang': safe_lang,
        'initial_palette': _html.escape(initial_palette, quote=True),
        'csp': _svgsan.HTML_CSP_META,
        'title': _html.escape(str(title or 'Diagram'), quote=True),
        'tokens': _tokens_css(),
        'palettes_css': palettes_css,
        'fonts': _inline_fonts_css() if inline_fonts else '',
        'caption_html': caption_html,
        'palette_options_html': '\n'.join(palette_option_lines),
        'tabs_html': tabs_html,
        'views_html': '\n'.join(view_blocks),
        'initial_view_label': _html.escape(initial_view_label, quote=True),
        'view_keys_json': _safe_json_for_script(view_keys),
    }


def write_interactive_html(
    out_path: str | os.PathLike[str],
    svg_text: str = '',
    *,
    title: str = 'Diagram',
    caption: str = '',
    palette: str | dict | None = None,
    views: dict[str, str] | None = None,
    lang: str = 'en',
    inline_fonts: bool = True,
    root_dir: str | os.PathLike[str] | None = None,
) -> pathlib.Path:
    """Build and atomically write an interactive HTML Architecture Explorer without following symlinks."""
    resolved_out = _fsg.validate_no_symlink_path(
        out_path,
        root_dir=root_dir,
        label='interactive HTML output path',
    )
    html_doc = build_interactive_html(
        svg_text,
        title=title,
        caption=caption,
        palette=palette,
        views=views,
        lang=lang,
        inline_fonts=inline_fonts,
    )
    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    _fsg.atomic_write_text_nofollow(resolved_out, html_doc)
    return resolved_out


__all__ = [
    'INTERACTIVE_STYLE_ID',
    'MAX_LINK_LEN',
    'MAX_TOOLTIP_LEN',
    'build_interactive_html',
    'inject_svg_interactivity',
    'write_interactive_html',
]
