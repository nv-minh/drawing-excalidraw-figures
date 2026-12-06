"""Comprehensive test suite for Wave 2 Track D:
Clickable Interactive SVG `link`/`tooltip`, Offline HTML Architecture Explorer,
Pure-Python APNG & GIF89a Animation Export, Social Card `--target og`, and
5 Markdown Sync Dialects.
"""
from __future__ import annotations

import ast
import json
import os
import pathlib
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
ENGINE = ROOT / 'engine'
for _p in (str(SCRIPTS), str(ENGINE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import theme as T  # noqa: E402
import ve  # noqa: E402
import ve_anim_export as VAE  # noqa: E402
import ve_core as VCORE  # noqa: E402
import ve_explorer as VEXP  # noqa: E402
import ve_schema as VS  # noqa: E402
import ve_svg_sanitize as SVGS  # noqa: E402
import ve_sync_md as VSM  # noqa: E402


# ═══════════════════════════ HELPERS: PNG / APNG / GIF PARSERS ═══════════════════════════

def _pack_png_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(payload, zlib.crc32(chunk_type)) & 0xFFFFFFFF
    return struct.pack('>I', len(payload)) + chunk_type + payload + struct.pack('>I', crc)


def _make_rgba_png(width: int, height: int, rgba: bytes | bytearray, *, filter_type: int = 0) -> bytes:
    """Create a valid 8-bit RGBA PNG byte buffer using pure stdlib."""
    assert len(rgba) == width * height * 4
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        row = bytes(rgba[y * stride:(y + 1) * stride])
        if filter_type == 0:
            raw.append(0)
            raw.extend(row)
        elif filter_type == 1:  # Sub filter
            raw.append(1)
            for i in range(stride):
                left = row[i - 4] if i >= 4 else 0
                raw.append((row[i] - left) & 0xFF)
        else:
            raise ValueError(f'unsupported test filter {filter_type}')
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    return (
        b'\x89PNG\r\n\x1a\n'
        + _pack_png_chunk(b'IHDR', ihdr)
        + _pack_png_chunk(b'IDAT', zlib.compress(bytes(raw), level=6))
        + _pack_png_chunk(b'IEND', b'')
    )


def _make_rgb_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """Create a valid 8-bit RGB (color type 2) PNG."""
    row = b'\x00' + bytes(rgb) * width
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return (
        b'\x89PNG\r\n\x1a\n'
        + _pack_png_chunk(b'IHDR', ihdr)
        + _pack_png_chunk(b'IDAT', zlib.compress(row * height, level=6))
        + _pack_png_chunk(b'IEND', b'')
    )


def _make_solid_rgba_png(width: int, height: int, rgba_pixel: tuple[int, int, int, int], *, filter_type: int = 0) -> bytes:
    return _make_rgba_png(width, height, bytes(rgba_pixel) * (width * height), filter_type=filter_type)


def _parse_apng_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    """Parse all PNG/APNG chunks and strictly verify signature and every CRC32."""
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    pos = 8
    chunks: list[tuple[bytes, bytes]] = []
    while pos < len(data):
        assert pos + 12 <= len(data)
        length, ctype = struct.unpack('>I4s', data[pos:pos + 8])
        payload = data[pos + 8:pos + 8 + length]
        assert len(payload) == length
        stored_crc = struct.unpack('>I', data[pos + 8 + length:pos + 12 + length])[0]
        calc_crc = zlib.crc32(payload, zlib.crc32(ctype)) & 0xFFFFFFFF
        assert stored_crc == calc_crc, f'CRC mismatch in chunk {ctype!r}'
        chunks.append((ctype, payload))
        pos += 12 + length
    assert pos == len(data)
    return chunks


def _decode_gif_lzw(raw_stream: bytes, min_code_size: int) -> bytes:
    """Strict CompuServe GIF89a variable-width LSB-first LZW decoder for round-trip verification."""
    clear_code = 1 << min_code_size
    eoi_code = clear_code + 1
    code_size = min_code_size + 1
    next_code = eoi_code + 1
    table: dict[int, bytes] = {i: bytes((i,)) for i in range(clear_code)}
    bit_buf = 0
    bit_cnt = 0
    pos = 0
    n = len(raw_stream)

    def read_code(w: int) -> int:
        nonlocal bit_buf, bit_cnt, pos
        while bit_cnt < w:
            assert pos < n, 'truncated GIF LZW stream'
            bit_buf |= raw_stream[pos] << bit_cnt
            pos += 1
            bit_cnt += 8
        val = bit_buf & ((1 << w) - 1)
        bit_buf >>= w
        bit_cnt -= w
        return val

    out = bytearray()
    prev: bytes | None = None
    while True:
        code = read_code(code_size)
        if code == clear_code:
            table = {i: bytes((i,)) for i in range(clear_code)}
            code_size = min_code_size + 1
            next_code = eoi_code + 1
            prev = None
            continue
        if code == eoi_code:
            break
        if code in table:
            entry = table[code]
        elif code == next_code and prev is not None:
            entry = prev + prev[:1]
        else:
            raise AssertionError(f'Invalid LZW code {code} (next_code={next_code}, code_size={code_size})')
        out.extend(entry)
        if prev is not None and next_code < 4096:
            table[next_code] = prev + entry[:1]
            next_code += 1
            if next_code == (1 << code_size) and code_size < 12:
                code_size += 1
        prev = entry
    return bytes(out)


def _parse_gif89a(data: bytes) -> dict:
    """Full structural GIF89a parser + LZW pixel decoder for verification."""
    assert data[:6] == b'GIF89a'
    w, h, lsd_packed, bg_idx, aspect = struct.unpack('<HHBBB', data[6:13])
    has_gct = bool(lsd_packed & 0x80)
    gct_size = 1 << ((lsd_packed & 0x07) + 1) if has_gct else 0
    pos = 13
    gct: list[tuple[int, int, int]] = []
    if has_gct:
        raw_gct = data[pos:pos + gct_size * 3]
        assert len(raw_gct) == gct_size * 3
        gct = [(raw_gct[i], raw_gct[i + 1], raw_gct[i + 2]) for i in range(0, len(raw_gct), 3)]
        pos += gct_size * 3

    netscape_loops: int | None = None
    frames: list[dict] = []
    pending_gce: dict | None = None

    while pos < len(data):
        intro = data[pos]
        pos += 1
        if intro == 0x3B:  # Trailer
            break
        if intro == 0x21:  # Extension
            label = data[pos]
            pos += 1
            if label == 0xFF:  # Application Extension
                blk_len = data[pos]
                pos += 1
                app_id = data[pos:pos + blk_len]
                pos += blk_len
                sub_parts = []
                while True:
                    slen = data[pos]
                    pos += 1
                    if slen == 0:
                        break
                    sub_parts.append(data[pos:pos + slen])
                    pos += slen
                if app_id == b'NETSCAPE2.0' and sub_parts and len(sub_parts[0]) >= 3 and sub_parts[0][0] == 1:
                    netscape_loops = struct.unpack('<H', sub_parts[0][1:3])[0]
            elif label == 0xF9:  # Graphic Control Extension
                blk_len = data[pos]
                assert blk_len == 4
                pos += 1
                gce_packed, delay_cs, trans_idx = struct.unpack('<BHB', data[pos:pos + 4])
                pos += 4
                assert data[pos] == 0x00
                pos += 1
                pending_gce = {
                    'disposal': (gce_packed >> 2) & 0x07,
                    'has_transparency': bool(gce_packed & 0x01),
                    'delay_cs': delay_cs,
                    'transparent_index': trans_idx,
                }
            else:
                while True:
                    slen = data[pos]
                    pos += 1
                    if slen == 0:
                        break
                    pos += slen
        elif intro == 0x2C:  # Image Descriptor
            left, top, iw, ih, img_packed = struct.unpack('<HHHHB', data[pos:pos + 9])
            pos += 9
            assert img_packed == 0  # non-interlaced, uses GCT
            min_cs = data[pos]
            pos += 1
            lzw_chunks = []
            while True:
                slen = data[pos]
                pos += 1
                if slen == 0:
                    break
                lzw_chunks.append(data[pos:pos + slen])
                pos += slen
            pixels = _decode_gif_lzw(b''.join(lzw_chunks), min_cs)
            assert len(pixels) == iw * ih
            frames.append({
                'left': left,
                'top': top,
                'width': iw,
                'height': ih,
                'min_code_size': min_cs,
                'gce': pending_gce,
                'indices': pixels,
            })
            pending_gce = None
        else:
            raise AssertionError(f'Unexpected GIF block introducer 0x{intro:02x} at offset {pos - 1}')

    assert pos == len(data), 'Trailing bytes after GIF trailer'
    return {
        'width': w,
        'height': h,
        'bg_index': bg_idx,
        'aspect': aspect,
        'gct': gct,
        'netscape_loops': netscape_loops,
        'frames': frames,
    }


_SAMPLE_TOKEN_SVG = (
    '<svg viewBox="0 0 320 140" xmlns="http://www.w3.org/2000/svg" class="dg">'
    '<defs><mask id="m1"><path d="M0 0h10v10h-10Z" fill="var(--card)"/></mask></defs>'
    '<g data-ve-id="api">'
    '<rect x="10" y="20" width="110" height="50" fill="var(--fill-l4)" stroke="var(--l4)"/>'
    '<text x="65" y="50" fill="var(--ink)">Orders API</text>'
    '</g>'
    '<g data-ve-id="db">'
    '<rect x="180" y="20" width="110" height="50" fill="var(--fill-l3)" stroke="var(--l3)"/>'
    '<text x="235" y="50" fill="var(--ink)">Postgres DB</text>'
    '</g>'
    '</svg>'
)

_SIMPLE_MD_SPEC = {
    'layout': 'dag-lr',
    'elements': [
        {'t': 'box', 'id': 'a', 'text': 'Client', 'fill': 'soft'},
        {'t': 'box', 'id': 'b', 'text': 'Server', 'fill': 'soft'},
        {'t': 'arrow', 'from': 'a', 'to': 'b', 'text': 'HTTPS'},
    ],
}

_TINY_PNG = _make_solid_rgba_png(2, 2, (237, 240, 244, 255))


def _make_fake_md_renderer(calls: list[dict] | None = None):
    recorded = calls if calls is not None else []

    def _render(spec, out_dir: pathlib.Path, name: str, ctx):
        recorded.append({'name': name, 'svg_only': ctx.svg_only})
        (out_dir / f'{name}.svg').write_text(_SAMPLE_TOKEN_SVG, encoding='utf-8')
        if not ctx.svg_only:
            (out_dir / f'{name}-light.png').write_bytes(_TINY_PNG)
            (out_dir / f'{name}-dark.png').write_bytes(_TINY_PNG)
        return {'ok': True, 'errors': [], 'warnings': []}

    return _render, recorded


# ═══════════════════════════ 1. GLOBAL INVARIANTS & STDLIB AST ═══════════════════════════

class TestTrackDInvariants:
    def test_no_forbidden_middle_dot_in_track_d_files(self):
        track_d_files = [
            SCRIPTS / 've_core.py',
            SCRIPTS / 've_explorer.py',
            SCRIPTS / 've_anim_export.py',
            SCRIPTS / 've_sync_md.py',
            pathlib.Path(__file__),
        ]
        for path in track_d_files:
            content = path.read_text(encoding='utf-8')
            assert '\u00b7' not in content, f'Forbidden U+00B7 middle dot found in {path.name}'

    def test_ve_anim_export_is_strictly_pure_stdlib(self):
        src = (SCRIPTS / 've_anim_export.py').read_text(encoding='utf-8')
        tree = ast.parse(src, filename='ve_anim_export.py')
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split('.')[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split('.')[0])
        forbidden = {'PIL', 'Pillow', 'numpy', 'np', 'cv2', 'imageio', 'ffmpeg', 'scipy', 'skimage'}
        assert not (imported & forbidden), f'Forbidden third-party imports: {sorted(imported & forbidden)}'
        non_stdlib = imported - sys.stdlib_module_names
        assert not non_stdlib, f've_anim_export.py must be pure stdlib, found: {sorted(non_stdlib)}'

    def test_ve_explorer_uses_only_stdlib_and_repo_modules(self):
        src = (SCRIPTS / 've_explorer.py').read_text(encoding='utf-8')
        tree = ast.parse(src, filename='ve_explorer.py')
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split('.')[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split('.')[0])
        allowed_repo = {'theme', 've_core', 've_fs_guard', 've_schema', 've_svg_sanitize'}
        unexpected = imported - sys.stdlib_module_names - allowed_repo
        assert not unexpected, f'Unexpected imports in ve_explorer.py: {sorted(unexpected)}'


# ═══════════════════════════ 2. VE_CORE: LINK, TOOLTIP & TARGET OG ═══════════════════════════

class TestVeCoreInteractiveAndOgTarget:
    def test_og_social_card_target_dimensions_and_context(self):
        assert 'og' in VCORE.TARGETS
        assert VCORE.TARGETS['og'] == {'col': 1200, 'max_w': 1200, 'max_h': 630}
        assert ve.TARGETS['og'] == {'col': 1200, 'max_w': 1200, 'max_h': 630}

        ctx = VCORE.RenderContext(target='og')
        assert ctx.cot == 1200
        assert ctx.max_w == 1200
        assert ctx.max_h == 630

        ctx_spec = VCORE.RenderContext.from_spec({'target': 'og', 'elements': []})
        assert ctx_spec.target == 'og'
        assert (ctx_spec.cot, ctx_spec.max_w, ctx_spec.max_h) == (1200, 1200, 630)

        errs, _warns = VS.validate_spec({'target': 'og', 'elements': []}, VCORE)
        assert errs == []

    @pytest.mark.parametrize('safe_link', [
        'https://example.com/docs/orders',
        '#section-architecture',
        './runbook.html',
        '/docs/api.html',
        'services/orders.md',
    ])
    def test_safe_link_and_tooltip_propagate_on_shapes_and_macros(self, safe_link):
        spec_els = [
            {
                't': 'box',
                'id': 'gw',
                'x': 20,
                'y': 20,
                'w': 140,
                'h': 56,
                'text': 'Gateway',
                'link': safe_link,
                'tooltip': 'Edge ingress router',
            },
            {
                't': 'db',
                'id': 'pg',
                'x': 240,
                'y': 20,
                'w': 96,
                'h': 72,
                'text': 'Orders DB',
                'link': 'https://db.example.com/orders',
                'tooltip': 'Primary PostgreSQL 16 instance',
            },
            {
                't': 'arrow',
                'id': 'e1',
                'from': 'gw',
                'to': 'pg',
                'text': 'SQL',
                'link': '#sql-path',
                'tooltip': 'Connection pooled via PgBouncer',
            },
        ]
        res = VCORE.dung(spec_els)
        # Preserve exact 5-tuple invariant
        assert len(res) == 5
        sk, raw, _hinh, _la, _goc = res

        gw_els = [e for e in sk if (e.get('customData') or {}).get('veId') == 'gw']
        assert gw_els
        assert all(e.get('link') == safe_link for e in gw_els)
        assert all(e['customData'].get('veTooltip') == 'Edge ingress router' for e in gw_els)
        assert any(e['customData'].get('veRole') == 'primary' for e in gw_els)

        pg_els = [e for e in sk + raw if (e.get('customData') or {}).get('veId') == 'pg']
        assert pg_els
        assert all(e.get('link') == 'https://db.example.com/orders' for e in pg_els)
        assert all(e['customData'].get('veTooltip') == 'Primary PostgreSQL 16 instance' for e in pg_els)

        e1_els = [e for e in sk if (e.get('customData') or {}).get('veId') == 'e1']
        assert e1_els
        assert e1_els[0].get('link') == '#sql-path'
        assert e1_els[0]['customData'].get('veTooltip') == 'Connection pooled via PgBouncer'

        meta = VCORE.extract_element_meta(sk, raw)
        assert meta['gw'] == {'link': safe_link, 'tooltip': 'Edge ingress router'}
        assert meta['pg'] == {
            'link': 'https://db.example.com/orders',
            'tooltip': 'Primary PostgreSQL 16 instance',
        }
        assert meta['e1'] == {'link': '#sql-path', 'tooltip': 'Connection pooled via PgBouncer'}

    def test_build_spec_exposes_element_meta_and_preserves_dich_4tuple(self):
        spec = {
            'elements': [
                {
                    't': 'service',
                    'id': 'auth',
                    'x': 40,
                    'y': 40,
                    'w': 150,
                    'h': 64,
                    'text': 'Auth Service',
                    'link': 'https://auth.example.com',
                    'tooltip': 'OAuth2 + OIDC issuer',
                },
            ],
        }
        built = VCORE.build_spec(spec)
        assert built['element_meta']['auth'] == {
            'link': 'https://auth.example.com',
            'tooltip': 'OAuth2 + OIDC issuer',
        }

        # dich() keeps exact 4-tuple and NEVER translates link URLs
        translated = VCORE.dich(
            pathlib.Path('fig.json'),
            'vi',
            spec['elements'],
            'Auth caption',
            bang={
                'Auth Service': 'Dich vu Xac thuc',
                'OAuth2 + OIDC issuer': 'Bo cap phat OAuth2',
                'Auth caption': 'Chu thich',
                'https://auth.example.com': 'SHOULD_NOT_TRANSLATE',
            },
        )
        assert len(translated) == 4
        t_els, t_cap, _thieu, _dai = translated
        assert t_cap == 'Chu thich'
        assert t_els[0]['text'] == 'Dich vu Xac thuc'
        assert t_els[0]['tooltip'] == 'Bo cap phat OAuth2'
        assert t_els[0]['link'] == 'https://auth.example.com'

    @pytest.mark.parametrize('bad_link', [
        'javascript:alert(1)',
        'JAVASCRIPT:alert(1)',
        '  java\tscript:alert(1)',
        'data:text/html,<script>alert(1)</script>',
        'vbscript:msgbox(1)',
        'file:///etc/passwd',
        'http://insecure.example.com/docs',
        '//evil.example.com/phish',
        'https://example.com/ok\nX-Injected: 1',
        'https://example.com/' + 'a' * 2100,
        123,
        True,
    ])
    def test_unsafe_links_rejected_on_elements_and_macros(self, bad_link):
        with pytest.raises(VCORE.Loi):
            VCORE.dung([{'t': 'box', 'id': 'x', 'x': 0, 'y': 0, 'w': 100, 'h': 50, 'link': bad_link}])
        with pytest.raises(VCORE.Loi):
            VCORE.dung([{'t': 'db', 'id': 'd', 'x': 0, 'y': 0, 'w': 90, 'h': 70, 'text': 'DB', 'link': bad_link}])

    def test_tooltip_length_cap_and_type_validation(self):
        long_tip = 'A' * 750
        sk, raw, *_ = VCORE.dung([
            {'t': 'box', 'id': 'b', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'tooltip': f' \x00{long_tip}\x07 '},
        ])
        tip = sk[0]['customData']['veTooltip']
        assert len(tip) == VCORE.MAX_TOOLTIP_LEN
        assert '\x00' not in tip and '\x07' not in tip

        for bad_tip in (123, True, ['tip'], {'a': 1}):
            with pytest.raises(VCORE.Loi):
                VCORE.dung([{'t': 'box', 'id': 'b', 'x': 0, 'y': 0, 'w': 120, 'h': 50, 'tooltip': bad_tip}])


# ═══════════════════════════ 3. VE_EXPLORER: SVG INTERACTIVITY & HTML ═══════════════════════════

class TestVeExplorer:
    def test_inject_svg_interactivity_wraps_links_and_tooltips_and_passes_audit(self):
        meta = {
            'api': {
                'link': 'https://docs.example.com/orders',
                'tooltip': 'Orders REST API (uses #111A2B surface)',
            },
            'db': {
                'link': '#erd',
                'tooltip': 'Primary DB <script>alert(1)</script>',
                'view': 'erd',
            },
        }
        out = VEXP.inject_svg_interactivity(_SAMPLE_TOKEN_SVG, meta)

        # Must remain 100% theme.audit clean (zero raw hexes, even with hex inside tooltip!)
        assert T.audit(out) == []

        root = ET.fromstring(out)
        anchors = [el for el in root.iter() if el.tag.endswith('}a') or el.tag == 'a']
        assert len(anchors) == 2

        by_href = {a.attrib['href']: a for a in anchors}
        assert 'https://docs.example.com/orders' in by_href
        api_a = by_href['https://docs.example.com/orders']
        assert api_a.attrib.get('target') == '_blank'
        assert api_a.attrib.get('rel') == 'noopener noreferrer'
        api_titles = [c for c in api_a if c.tag.endswith('}title') or c.tag == 'title']
        assert len(api_titles) == 1
        assert '#111A2B' in (api_titles[0].text or '')

        db_a = by_href['#erd']
        assert db_a.attrib.get('rel') == 'noopener noreferrer'
        assert db_a.attrib.get('data-ve-view') == 'erd'
        assert '<script>' not in out
        assert '&lt;script&gt;alert(1)&lt;/script&gt;' in out

        # Idempotency: second call does not double-wrap <a> or duplicate <title>
        out2 = VEXP.inject_svg_interactivity(out, meta)
        assert T.audit(out2) == []
        root2 = ET.fromstring(out2)
        anchors2 = [el for el in root2.iter() if el.tag.endswith('}a') or el.tag == 'a']
        assert len(anchors2) == 2
        for a in anchors2:
            assert not any(c.tag.endswith('}a') or c.tag == 'a' for c in a)

    @pytest.mark.parametrize('evil_link', [
        'javascript:alert(1)',
        'JavaScript:alert(1)',
        'data:text/html,<script>alert(1)</script>',
        'vbscript:msgbox(1)',
        'file:///etc/passwd',
        'http://insecure.example.com/',
        '//evil.example.com/',
    ])
    def test_inject_svg_interactivity_blocks_unsafe_links(self, evil_link):
        # Default mode strips unsafe links silently while keeping safe tooltip
        out = VEXP.inject_svg_interactivity(
            _SAMPLE_TOKEN_SVG,
            {'api': {'link': evil_link, 'tooltip': 'Safe description'}},
        )
        assert 'javascript:' not in out.lower()
        assert 'vbscript:' not in out.lower()
        assert 'data:text/html' not in out.lower()
        assert '<a ' not in out
        assert 'Safe description' in out
        assert T.audit(out) == []

        # Strict mode raises ValueError
        with pytest.raises(ValueError):
            VEXP.inject_svg_interactivity(
                _SAMPLE_TOKEN_SVG,
                {'api': {'link': evil_link}},
                strict_links=True,
            )

    def test_inject_svg_interactivity_rejects_xxe_invalid_and_oversized(self):
        with pytest.raises(ValueError):
            VEXP.inject_svg_interactivity('<!DOCTYPE svg [<!ENTITY x "a">]><svg/>', {'api': {'tooltip': 'x'}})
        with pytest.raises(ValueError):
            VEXP.inject_svg_interactivity('<html><body>nope</body></html>', {'api': {'tooltip': 'x'}})
        with pytest.raises(ValueError):
            VEXP.inject_svg_interactivity('<svg>' + ('a' * (VEXP.MAX_SVG_BYTES + 64)) + '</svg>', {})

    def test_inject_svg_interactivity_never_creates_nested_anchors(self):
        # Case 1: sibling <g data-ve-id="api"> directly followed by sibling <a data-ve-id="api">
        # Case 2: <g data-ve-id="db"> containing a descendant <a>
        svg_with_existing_a = (
            '<svg viewBox="0 0 300 120" xmlns="http://www.w3.org/2000/svg">'
            '<g data-ve-id="api"><rect x="10" y="10" width="60" height="40" fill="var(--fill-l4)"/></g>'
            '<a data-ve-id="api" href="https://old.example.com/a"><text x="20" y="35" fill="var(--ink)">API</text></a>'
            '<g data-ve-id="db"><a href="https://old.example.com/db"><rect x="120" y="10" width="60" height="40" fill="var(--fill-l3)"/></a></g>'
            '</svg>'
        )
        meta = {
            'api': {'link': 'https://docs.example.com/api', 'tooltip': 'API node'},
            'db': {'link': 'https://docs.example.com/db', 'tooltip': 'DB node'},
        }
        out = VEXP.inject_svg_interactivity(svg_with_existing_a, meta)
        assert T.audit(out) == []

        root = ET.fromstring(out)
        anchors = [el for el in root.iter() if el.tag.endswith('}a') or el.tag == 'a']
        assert len(anchors) == 3
        for a in anchors:
            # No descendant of any <a> may itself be an <a>
            descendants = list(a.iter())[1:]
            assert not any(d.tag.endswith('}a') or d.tag == 'a' for d in descendants), f'Nested <a> found in {out}'
            assert a.attrib.get('href') in ('https://docs.example.com/api', 'https://docs.example.com/db')
            assert a.attrib.get('target') == '_blank'
            assert a.attrib.get('rel') == 'noopener noreferrer'

    def test_build_interactive_html_features_palettes_views_and_csp(self):
        interactive_overview = VEXP.inject_svg_interactivity(
            _SAMPLE_TOKEN_SVG,
            {
                'api': {'link': 'https://docs.example.com/api', 'tooltip': 'Orders service'},
                'db': {'link': '#erd', 'tooltip': 'Jump to ERD', 'view': 'erd'},
            },
        )
        views = {
            'overview': interactive_overview,
            'module-deps': _SAMPLE_TOKEN_SVG,
            'erd': _SAMPLE_TOKEN_SVG,
            'api': _SAMPLE_TOKEN_SVG,
            'infra': _SAMPLE_TOKEN_SVG,
            'ci-cd': _SAMPLE_TOKEN_SVG,
        }
        html_doc = VEXP.build_interactive_html(
            interactive_overview,
            title='Payment Platform <Explorer>',
            caption='Multi-view "offline" architecture',
            palette='ocean',
            views=views,
            inline_fonts=False,
        )

        # CSP & zero middle dots & XSS-escaped title/caption
        assert SVGS.HTML_CSP_META in html_doc
        assert '\u00b7' not in html_doc
        assert 'Payment Platform &lt;Explorer&gt;' in html_doc
        assert 'Multi-view &quot;offline&quot; architecture' in html_doc

        # Pan/zoom, search, hover tooltip, theme toggle controls present
        for elem_id in (
            'id="ve-viewport"',
            'id="ve-stage"',
            'id="ve-search"',
            'id="ve-search-count"',
            'id="ve-zoom-in"',
            'id="ve-zoom-out"',
            'id="ve-zoom-fit"',
            'id="ve-zoom-reset"',
            'id="ve-palette"',
            'id="ve-theme"',
            'id="ve-tooltip"',
            'id="ve-tabs"',
        ):
            assert elem_id in html_doc, f'Missing UI control {elem_id}'

        # All 5 WCAG palettes from ve_schema.PALETTES wired in both <select> and CSS
        assert 'data-palette="ocean"' in html_doc
        for pal_name in VS.PALETTES:
            assert f'value="{pal_name}"' in html_doc
            if pal_name != 'default':
                assert f':root[data-palette="{pal_name}"]' in html_doc

        # All 6 views rendered as clickable tabs with prefixed SVG IDs (no mask collisions)
        for vkey in views:
            assert f'data-view="{vkey}"' in html_doc
        assert 'id="v1-m1"' in html_doc
        assert 'id="v2-m1"' in html_doc
        assert 'id="v6-m1"' in html_doc

        # 100% offline: no external <script src=...> or <link href=...>
        assert not re.search(r'<script[^>]+src=', html_doc, re.I)
        assert not re.search(r'<link[^>]+href=["\']https?://', html_doc, re.I)

        # Verify extracted inline JS parses cleanly with Node (if available)
        if shutil.which('node'):
            m_js = re.search(r'<script>(.*?)</script>', html_doc, re.S)
            assert m_js is not None
            with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False, encoding='utf-8') as fh:
                fh.write(m_js.group(1))
                js_path = fh.name
            try:
                proc = subprocess.run(['node', '--check', js_path], capture_output=True, text=True, timeout=10)
                assert proc.returncode == 0, f'Explorer JS syntax error: {proc.stderr}'
            finally:
                os.unlink(js_path)

    def test_build_interactive_html_sanitizes_malicious_svg_and_palette(self):
        evil_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">'
            '<script>alert("svg-xss")</script>'
            '<foreignObject><div>evil</div></foreignObject>'
            '<a href="javascript:alert(2)"><rect width="40" height="20"/></a>'
            '<style>@import url("https://evil.com/x.css");</style>'
            '<g data-ve-id="ok"><text>Safe</text></g>'
            '</svg>'
        )
        evil_palette = {
            'name': 'evil',
            'tokens': {'l4': ('#112233;</style><script>alert(3)</script>', '#445566')},
            'fills': {},
        }
        html_doc = VEXP.build_interactive_html(
            evil_svg,
            title='Safe</script><script>alert(4)</script>',
            palette=evil_palette,
            inline_fonts=False,
        )
        assert 'alert("svg-xss")' not in html_doc
        assert 'alert(1)' not in html_doc
        assert 'alert(2)' not in html_doc
        assert 'alert(3)' not in html_doc
        assert '<script>alert(4)</script>' not in html_doc
        assert '<foreignObject' not in html_doc
        assert 'https://evil.com/x.css' not in html_doc
        assert 'Safe' in html_doc

    def test_write_interactive_html_atomic_and_symlink_confined(self, tmp_path):
        sandbox = tmp_path / 'sandbox'
        outside = tmp_path / 'outside'
        sandbox.mkdir()
        outside.mkdir()

        out_ok = sandbox / 'nested' / 'explorer.html'
        written = VEXP.write_interactive_html(
            out_ok,
            _SAMPLE_TOKEN_SVG,
            title='Confined Explorer',
            inline_fonts=False,
            root_dir=sandbox,
        )
        assert written == out_ok.resolve()
        assert written.is_file()
        assert SVGS.HTML_CSP_META in written.read_text(encoding='utf-8')

        # Block root_dir escape via ..
        with pytest.raises(ValueError):
            VEXP.write_interactive_html(
                sandbox / '..' / 'outside' / 'escape.html',
                _SAMPLE_TOKEN_SVG,
                inline_fonts=False,
                root_dir=sandbox,
            )

        # Block leaf symlink overwrite
        target_outside = outside / 'victim.html'
        target_outside.write_text('do-not-touch', encoding='utf-8')
        leaf_link = sandbox / 'sym.html'
        leaf_link.symlink_to(target_outside)
        with pytest.raises(ValueError):
            VEXP.write_interactive_html(leaf_link, _SAMPLE_TOKEN_SVG, inline_fonts=False, root_dir=sandbox)
        assert target_outside.read_text(encoding='utf-8') == 'do-not-touch'

        # Block `<nonexistent>/../<symlink>/child` bypass
        dir_link = sandbox / 'dir_link'
        dir_link.symlink_to(outside)
        with pytest.raises(ValueError):
            VEXP.write_interactive_html(
                sandbox / 'missing' / '..' / 'dir_link' / 'evil.html',
                _SAMPLE_TOKEN_SVG,
                inline_fonts=False,
                root_dir=sandbox,
            )


# ═══════════════════════════ 4. PURE-STDLIB APNG & GIF89A EXPORT ═══════════════════════════

class TestPureStdlibAnimExport:
    def test_apng_multiframe_chunks_crcs_delays_and_canvas_normalization(self, tmp_path):
        # Mix color types, scanline filters, and slightly different frame dimensions
        f0_path = tmp_path / 'step-1.png'
        f1_path = tmp_path / 'step-2.png'
        f2_path = tmp_path / 'step-3.png'
        f0_path.write_bytes(_make_rgb_png(16, 12, (30, 90, 232)))
        f1_path.write_bytes(_make_solid_rgba_png(24, 16, (0, 143, 121, 255), filter_type=1))
        f2_path.write_bytes(_make_solid_rgba_png(20, 14, (214, 41, 75, 180)))

        out_apng = tmp_path / 'out' / 'steps.apng'
        meta = VAE.encode_apng(
            [f0_path, f1_path, f2_path],
            out_apng,
            delay_ms=[800, 1200, 1500],
            loop=2,
            root_dir=tmp_path,
        )
        assert meta['ok'] is True
        assert meta['format'] == 'apng'
        assert (meta['width'], meta['height']) == (24, 16)
        assert meta['frames'] == 3
        assert meta['loop'] == 2
        assert out_apng.is_file()

        blob = out_apng.read_bytes()
        chunks = _parse_apng_chunks(blob)
        ctypes = [c[0] for c in chunks]
        assert ctypes == [b'IHDR', b'acTL', b'fcTL', b'IDAT', b'fcTL', b'fdAT', b'fcTL', b'fdAT', b'IEND']

        # Verify IHDR
        w, h, bd, ct, comp, flt, ilace = struct.unpack('>IIBBBBB', chunks[0][1])
        assert (w, h, bd, ct, comp, flt, ilace) == (24, 16, 8, 6, 0, 0, 0)

        # Verify acTL
        num_frames, num_plays = struct.unpack('>II', chunks[1][1])
        assert (num_frames, num_plays) == (3, 2)

        # Verify fcTL & fdAT sequence numbers (0, 1, 2, 3, 4) and delays
        fctl0 = struct.unpack('>IIIIIHHBB', chunks[2][1])
        fctl1 = struct.unpack('>IIIIIHHBB', chunks[4][1])
        fdat1_seq = struct.unpack('>I', chunks[5][1][:4])[0]
        fctl2 = struct.unpack('>IIIIIHHBB', chunks[6][1])
        fdat2_seq = struct.unpack('>I', chunks[7][1][:4])[0]
        assert [fctl0[0], fctl1[0], fdat1_seq, fctl2[0], fdat2_seq] == [0, 1, 2, 3, 4]
        assert (fctl0[5], fctl0[6]) == (800, 1000)
        assert (fctl1[5], fctl1[6]) == (1200, 1000)
        assert (fctl2[5], fctl2[6]) == (1500, 1000)

        # Verify frame 0 centered inside 24x16 canvas: corner (0,0) padded transparent, center (12,8) is RGB(30,90,232,255)
        raw0 = zlib.decompress(chunks[3][1])
        assert len(raw0) == 16 * (1 + 24 * 4)
        # Filter byte of row 0 is 0, pixel (0,0) is transparent padding
        assert raw0[0] == 0
        assert tuple(raw0[1:5]) == (0, 0, 0, 0)
        # Row 8 (center): offset = 8 * (1 + 96) + 1 + 12 * 4
        off_c0 = 8 * (1 + 24 * 4) + 1 + 12 * 4
        assert tuple(raw0[off_c0:off_c0 + 4]) == (30, 90, 232, 255)

        # Verify frame 1 full 24x16 canvas RGBA(0, 143, 121, 255)
        raw1 = zlib.decompress(chunks[5][1][4:])
        assert tuple(raw1[1:5]) == (0, 143, 121, 255)

        # Verify frame 2 centered inside 24x16 canvas preserves alpha=180
        raw2 = zlib.decompress(chunks[7][1][4:])
        assert tuple(raw2[1:5]) == (0, 0, 0, 0)
        off_c2 = 8 * (1 + 24 * 4) + 1 + 12 * 4
        assert tuple(raw2[off_c2:off_c2 + 4]) == (214, 41, 75, 180)

    def test_gif89a_exact_diagram_frames_lzw_roundtrip_and_transparency(self, tmp_path):
        # Frame 0: crisp 4-color diagram with transparent corner
        w, h = 24, 16
        f0_buf = bytearray(w * h * 4)
        f1_buf = bytearray(w * h * 4)
        palette_cols = [
            (237, 240, 244, 255),  # paper
            (30, 90, 232, 255),    # l4 blue
            (0, 143, 121, 255),    # l3 teal
            (17, 26, 43, 255),     # ink
        ]
        for y in range(h):
            for x in range(w):
                idx = (y * w + x) * 4
                if x < 2 and y < 2:
                    f0_buf[idx:idx + 4] = bytes((0, 0, 0, 0))
                    f1_buf[idx:idx + 4] = bytes((0, 0, 0, 0))
                else:
                    col0 = palette_cols[(x // 6 + y // 4) % len(palette_cols)]
                    col1 = palette_cols[((x // 6 + y // 4) + 1) % len(palette_cols)]
                    f0_buf[idx:idx + 4] = bytes(col0)
                    f1_buf[idx:idx + 4] = bytes(col1)

        p0 = tmp_path / 'f0.png'
        p1 = tmp_path / 'f1.png'
        p0.write_bytes(_make_rgba_png(w, h, f0_buf))
        p1.write_bytes(_make_rgba_png(w, h, f1_buf))

        out_gif = tmp_path / 'diagram.gif'
        meta = VAE.encode_gif([p0, p1], out_gif, delay_ms=1200, loop=0, max_colors=256, root_dir=tmp_path)
        assert meta['ok'] is True
        assert meta['format'] == 'gif'
        assert (meta['width'], meta['height']) == (w, h)
        assert meta['frames'] == 2
        assert meta['colors'] == 5  # 4 exact diagram colors + 1 transparent slot
        assert out_gif.is_file()

        parsed = _parse_gif89a(out_gif.read_bytes())
        assert (parsed['width'], parsed['height']) == (w, h)
        assert parsed['netscape_loops'] == 0
        assert len(parsed['frames']) == 2
        for frame in parsed['frames']:
            assert frame['gce']['delay_cs'] == 120
            assert frame['gce']['has_transparency'] is True
            assert frame['gce']['disposal'] == 2

        # Verify exact RGB + transparency round-trip on EVERY pixel of both frames
        gct = parsed['gct']
        for orig_buf, parsed_frame in ((f0_buf, parsed['frames'][0]), (f1_buf, parsed['frames'][1])):
            t_idx = parsed_frame['gce']['transparent_index']
            for i, p_idx in enumerate(parsed_frame['indices']):
                r, g, b, a = orig_buf[i * 4:i * 4 + 4]
                if a < 128:
                    assert p_idx == t_idx
                else:
                    assert gct[p_idx] == (r, g, b)

    def test_gif89a_median_cut_quantization_and_lzw_4096_reset(self, tmp_path):
        # 128x100 = 12,800 noisy pixels with > 1,000 unique RGB colors -> triggers BOTH median-cut AND LZW 4096 resets!
        w, h = 128, 100
        rng = random.Random(2026)
        rgba = bytearray(w * h * 4)
        for y in range(h):
            for x in range(w):
                i = (y * w + x) * 4
                rgba[i] = (x * 2 + rng.randrange(0, 16)) & 0xFF
                rgba[i + 1] = (y * 2 + rng.randrange(0, 16)) & 0xFF
                rgba[i + 2] = ((x + y) + rng.randrange(0, 32)) & 0xFF
                rgba[i + 3] = 255
        png_path = tmp_path / 'noisy.png'
        png_path.write_bytes(_make_rgba_png(w, h, rgba))

        out_gif = tmp_path / 'noisy.gif'
        meta = VAE.encode_gif([png_path], out_gif, delay_ms=500, loop=3, max_colors=64, root_dir=tmp_path)
        assert meta['colors'] <= 64
        parsed = _parse_gif89a(out_gif.read_bytes())
        assert parsed['netscape_loops'] == 3
        assert len(parsed['frames']) == 1
        assert len(parsed['frames'][0]['indices']) == w * h
        assert parsed['frames'][0]['gce']['delay_cs'] == 50
        # Median-cut keeps average channel error small
        gct = parsed['gct']
        total_err = 0
        for idx_px, pal_i in enumerate(parsed['frames'][0]['indices']):
            pr, pg, pb = gct[pal_i]
            o = idx_px * 4
            total_err += abs(pr - rgba[o]) + abs(pg - rgba[o + 1]) + abs(pb - rgba[o + 2])
        mean_channel_err = total_err / (w * h * 3)
        assert mean_channel_err < 22.0

    def test_anim_export_rejects_invalid_inputs_and_symlink_escapes(self, tmp_path):
        sandbox = tmp_path / 'sandbox'
        outside = tmp_path / 'outside'
        sandbox.mkdir()
        outside.mkdir()

        good_png = sandbox / 'frame.png'
        good_png.write_bytes(_TINY_PNG)
        out_png = outside / 'ext.png'
        out_png.write_bytes(_TINY_PNG)

        # Validation errors
        with pytest.raises(ValueError):
            VAE.encode_apng([], sandbox / 'empty.apng', root_dir=sandbox)
        with pytest.raises(ValueError):
            VAE.encode_gif([], sandbox / 'empty.gif', root_dir=sandbox)
        with pytest.raises(ValueError):
            VAE.encode_apng(str(good_png), sandbox / 'single.apng', root_dir=sandbox)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            VAE.encode_apng([good_png], sandbox / 'bad.apng', delay_ms=0, root_dir=sandbox)
        with pytest.raises(ValueError):
            VAE.encode_gif([good_png], sandbox / 'bad.gif', delay_ms=True, root_dir=sandbox)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            VAE.encode_gif([good_png], sandbox / 'bad.gif', max_colors=300, root_dir=sandbox)
        with pytest.raises(ValueError):
            VAE.encode_gif([good_png], sandbox / 'bad.gif', loop=-1, root_dir=sandbox)

        # Bool / non-int RgbaFrame dimensions rejected cleanly
        for bad_w, bad_h in ((True, True), (True, 2), (2, False), (2.0, 2), (0, 2)):
            bad_frame = VAE.RgbaFrame(bad_w, bad_h, bytearray(4))  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                VAE.encode_apng_bytes([bad_frame])
            with pytest.raises(ValueError):
                VAE.encode_gif_bytes([bad_frame])

        # Input symlink escape blocked
        in_sym = sandbox / 'in_sym.png'
        in_sym.symlink_to(out_png)
        with pytest.raises(ValueError):
            VAE.encode_apng([in_sym], sandbox / 'a.apng', root_dir=sandbox)
        with pytest.raises(ValueError):
            VAE.encode_gif([in_sym], sandbox / 'a.gif', root_dir=sandbox)

        # Output leaf symlink overwrite blocked
        victim = outside / 'victim.gif'
        victim.write_bytes(b'untouched')
        out_sym = sandbox / 'out_sym.gif'
        out_sym.symlink_to(victim)
        with pytest.raises(ValueError):
            VAE.encode_gif([good_png], out_sym, root_dir=sandbox)
        assert victim.read_bytes() == b'untouched'

        # Output `<missing>/../<symlink>/escape.apng` bypass blocked
        dir_sym = sandbox / 'dir_sym'
        dir_sym.symlink_to(outside)
        with pytest.raises(ValueError):
            VAE.encode_apng(
                [good_png],
                sandbox / 'missing' / '..' / 'dir_sym' / 'escape.apng',
                root_dir=sandbox,
            )


# ═══════════════════════════ 5. VE_SYNC_MD: 5 MARKDOWN DIALECTS ═══════════════════════════

class TestSyncMdDialects:
    def test_all_five_dialects_png_and_svg_embed_formats(self):
        digest = 'a1b2c3d4e5f6'
        assert VSM.VALID_DIALECTS == ('github', 'obsidian', 'slidev', 'marp', 'docusaurus')

        # 1. github (default)
        gh_png = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='png')
        assert '<picture>' in gh_png
        assert 'srcset="diagrams/arch-dark.png"' in gh_png
        assert '<img alt="System Arch" src="diagrams/arch-light.png">' in gh_png
        gh_svg = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='svg', dialect='github')
        assert '<img alt="System Arch" src="diagrams/arch.svg">' in gh_svg

        # 2. obsidian
        obs_png = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='png', dialect='obsidian')
        assert '![[diagrams/arch-light.png]]' in obs_png
        obs_svg = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='svg', dialect='obsidian')
        assert '![[diagrams/arch.svg]]' in obs_svg

        # 3. slidev
        sl_png = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='png', dialect='slidev')
        assert 'class="mx-auto max-h-96 dark:hidden"' in sl_png
        assert 'class="mx-auto max-h-96 hidden dark:block"' in sl_png
        assert 'src="diagrams/arch-light.png"' in sl_png
        assert 'src="diagrams/arch-dark.png"' in sl_png
        sl_svg = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='svg', dialect='slidev')
        assert '<img src="diagrams/arch.svg" alt="System Arch" class="mx-auto max-h-96" />' in sl_svg

        # 4. marp
        mp_png = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='png', dialect='marp')
        assert '![w:900 center System Arch](diagrams/arch-light.png)' in mp_png
        mp_svg = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='svg', dialect='marp')
        assert '![w:900 center System Arch](diagrams/arch.svg)' in mp_svg

        # 5. docusaurus
        dc_png = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='png', dialect='docusaurus')
        assert '<ThemedImage' in dc_png
        assert "light: 'diagrams/arch-light.png'" in dc_png
        assert "dark: 'diagrams/arch-dark.png'" in dc_png
        dc_svg = VSM.render_marker_html(name='arch', digest=digest, alt='System Arch', fmt='svg', dialect='docusaurus')
        assert '<ThemedImage' in dc_svg
        assert "light: 'diagrams/arch.svg'" in dc_svg
        assert "dark: 'diagrams/arch.svg'" in dc_svg

        # Invalid dialect rejected
        with pytest.raises(ValueError):
            VSM.render_marker_html(name='arch', digest=digest, alt='x', fmt='png', dialect='unknown')

    @pytest.mark.parametrize('dialect,expected_token', [
        ('github', '<picture>'),
        ('obsidian', '![[diagrams/flow-light.png]]'),
        ('slidev', 'mx-auto max-h-96'),
        ('marp', '![w:900 center'),
        ('docusaurus', '<ThemedImage'),
    ])
    def test_sync_markdown_files_idempotent_across_all_five_dialects(self, tmp_path, dialect, expected_token):
        md_file = tmp_path / f'doc-{dialect}.md'
        md_file.write_text(
            f'```excalidraw name=flow\n{json.dumps(_SIMPLE_MD_SPEC)}\n```\n',
            encoding='utf-8',
        )
        r1, c1 = _make_fake_md_renderer()
        s1 = VSM.sync_markdown_files([md_file], dialect=dialect, renderer=r1)
        assert s1.ok is True
        assert s1.rendered == 1
        assert len(c1) == 1
        content1 = md_file.read_text(encoding='utf-8')
        assert expected_token in content1

        # 2nd sync is idempotent (0 renders, byte-identical)
        r2, c2 = _make_fake_md_renderer()
        s2 = VSM.sync_markdown_files([md_file], dialect=dialect, renderer=r2)
        assert s2.ok is True and s2.rendered == 0 and s2.skipped == 1 and c2 == []
        assert md_file.read_text(encoding='utf-8') == content1

        # --check passes cleanly for same dialect, detects drift for different dialect
        sc_ok = VSM.sync_markdown_files([md_file], dialect=dialect, check=True)
        assert sc_ok.ok is True and sc_ok.out_of_sync == []

        other_dialect = 'obsidian' if dialect != 'obsidian' else 'github'
        sc_drift = VSM.sync_markdown_files([md_file], dialect=other_dialect, check=True)
        assert sc_drift.ok is False and len(sc_drift.out_of_sync) == 1

    def test_per_block_dialect_override_and_xss_escaping_all_dialects(self, tmp_path):
        md_file = tmp_path / 'mixed.md'
        evil_alt = 'Bad [x] <script>alert(1)</script>'
        md_file.write_text(
            f'<!-- ve:sync name=obs dialect=obsidian alt="{evil_alt}" -->\n'
            f'```excalidraw\n{json.dumps(_SIMPLE_MD_SPEC)}\n```\n\n'
            f'<!-- ve:sync name=mp dialect=marp alt="{evil_alt}" -->\n'
            f'```excalidraw\n{json.dumps(_SIMPLE_MD_SPEC)}\n```\n\n'
            f'<!-- ve:sync name=dc dialect=docusaurus alt="{evil_alt}" -->\n'
            f'```excalidraw\n{json.dumps(_SIMPLE_MD_SPEC)}\n```\n',
            encoding='utf-8',
        )
        r, _ = _make_fake_md_renderer()
        summary = VSM.sync_markdown_files([md_file], dialect='github', renderer=r)
        assert summary.ok is True
        out = md_file.read_text(encoding='utf-8')
        assert '![[diagrams/obs-light.png]]' in out
        assert '![w:900 center Bad \\[x\\] &lt;script&gt;alert(1)&lt;/script&gt;](diagrams/mp-light.png)' in out
        assert '<ThemedImage' in out
        assert 'alt="Bad [x] &lt;script&gt;alert(1)&lt;/script&gt;"' in out
        # No raw <script> anywhere inside generated ve:begin..ve:end markers
        for m in re.finditer(r'<!-- ve:begin .*?<!-- ve:end -->', out, re.S):
            assert '<script>' not in m.group(0)

    def test_sync_markdown_files_invalid_dialect_reports_error(self, tmp_path):
        md_file = tmp_path / 'err.md'
        md_file.write_text(f'```excalidraw name=x\n{json.dumps(_SIMPLE_MD_SPEC)}\n```\n', encoding='utf-8')
        s = VSM.sync_markdown_files([md_file], dialect='invalid-dialect')
        assert s.ok is False
        assert any('unsupported dialect' in e for e in s.errors)
