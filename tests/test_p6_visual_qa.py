"""Tests for Phase P6 Item #7: Pure-stdlib Pixel-Level Visual QA Probe & Visual Regression Diff.

Covers:
  1. Pure-stdlib AST check (zero Pillow, numpy, OpenCV, or non-stdlib imports in `scripts/ve_visual_qa.py`).
  2. Pure-Python PNG encoder/decoder roundtrips across ALL 5 PNG scanline filters (None, Sub, Up,
     Average, Paeth, plus mixed-row filters) and ALL 5 8-bit color types (Grayscale, RGB, Palette+PLTE/tRNS,
     Grayscale+Alpha, RGBA), multi-IDAT chunks, and security/validation guards (bad signature, CRC,
     decompression bomb, max-pixel bomb, interlaced, unsupported bit depth).
  3. WCAG 2.1 sRGB luminance & contrast math verification.
  4. Edge clipping detection on unframed AND Playwright-style framed card PNGs (`top`, `bottom`,
     `left`, `right`, plus clean padded canvases).
  5. Real rendered WCAG 2.1 contrast sampling — dark-mode invisible `#1A1D24` on `#14171F`,
     high-contrast `#E8EDF5` on `#14171F`, local tinted-box contrast (`#111A2B` vs `#E8EEF7` inside
     dark-blue `#324E8A` box), transparent PNGs, and blank canvas detection.
  6. Content bounding box, whitespace ratio, content coverage, and visual margin balance checks.
  7. Visual regression diff (`visual_diff_png`) — identical PNGs, within-tolerance jitter, exact
     10x10 red block diff (`diff_pixels == 100`, exact `diff_bbox`, decodable highlighted `#FF2E63`
     diff PNG), `max_diff_pct` pass/fail boundary, `emit_diff_bytes`, and union-canvas dimension
     mismatch with striped amber overhang.
  8. Text/JSON formatters (`format_visual_audit`, `format_visual_diff`) and `audit_diagram_pair`
     (including theme-inversion detection).
  9. Real repository Light/Dark PNG pairs in `docs/images/examples/` AND `@pytest.mark.slow`
     end-to-end Chromium render of `examples/01-request-flow.json`.
"""
from __future__ import annotations

import ast
import json
import math
import pathlib
import random
import struct
import subprocess
import sys
import zlib

import pytest

import ve_visual_qa as qa
from ve_visual_qa import (
    MAX_PIXELS,
    PngImage,
    VisualAuditResult,
    VisualDiffResult,
    audit_diagram_pair,
    audit_png,
    contrast_ratio,
    decode_png,
    encode_png,
    format_visual_audit,
    format_visual_diff,
    relative_luminance,
    visual_diff_png,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
VISUAL_QA_PATH = ROOT / 'scripts' / 've_visual_qa.py'
EXAMPLES_IMG_DIR = ROOT / 'docs' / 'images' / 'examples'


# ═══════════════════════════ SYNTHETIC PNG BUILDERS ═══════════════════════════

def _pack_chunk(ctype: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
    return struct.pack('>I', len(payload)) + ctype + payload + struct.pack('>I', crc)


def _apply_png_filter(raw_rows: list[bytes], bpp: int, filters: list[int]) -> bytes:
    """Encode raw pixel scanlines using explicit per-row PNG filter types (0..4)."""
    stride = len(raw_rows[0])
    out = bytearray()
    prev = bytes(stride)
    for y, row in enumerate(raw_rows):
        ft = filters[y % len(filters)]
        out.append(ft)
        if ft == 0:
            out.extend(row)
        elif ft == 1:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                out.append((row[i] - a) & 0xFF)
        elif ft == 2:
            for i in range(stride):
                out.append((row[i] - prev[i]) & 0xFF)
        elif ft == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                out.append((row[i] - ((a + prev[i]) >> 1)) & 0xFF)
        elif ft == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                out.append((row[i] - pr) & 0xFF)
        else:
            raise ValueError(f'Unknown filter {ft}')
        prev = row
    return bytes(out)


def _build_custom_png(
    width: int,
    height: int,
    color_type: int,
    raw_rows: list[bytes],
    *,
    filters: list[int] | None = None,
    plte: bytes | None = None,
    trns: bytes | None = None,
    split_idat: int = 1,
    bit_depth: int = 8,
    interlace: int = 0,
) -> bytes:
    bpp_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    bpp = bpp_map[color_type]
    filtered = _apply_png_filter(raw_rows, bpp, filters or [0])
    compressed = zlib.compress(filtered, level=6)
    ihdr = struct.pack('>IIBBBBB', width, height, bit_depth, color_type, 0, 0, interlace)
    chunks = [b'\x89PNG\r\n\x1a\n', _pack_chunk(b'IHDR', ihdr)]
    if plte is not None:
        chunks.append(_pack_chunk(b'PLTE', plte))
    if trns is not None:
        chunks.append(_pack_chunk(b'tRNS', trns))
    if split_idat <= 1:
        chunks.append(_pack_chunk(b'IDAT', compressed))
    else:
        step = max(1, len(compressed) // split_idat)
        for off in range(0, len(compressed), step):
            chunks.append(_pack_chunk(b'IDAT', compressed[off:off + step]))
    chunks.append(_pack_chunk(b'IEND', b''))
    return b''.join(chunks)


class _Canvas:
    """Minimal pure-Python RGBA drawing surface for synthetic QA test fixtures."""

    def __init__(self, width: int, height: int, bg: tuple[int, int, int, int] = (237, 240, 244, 255)) -> None:
        self.w = width
        self.h = height
        self.rgba = bytearray(bytes(bg) * (width * height))

    def fill_rect(self, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int, int]) -> None:
        """Fill inclusive rectangle `[x0..x1] x [y0..y1]`."""
        c = bytes(color)
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            row = y * self.w * 4
            for x in range(max(0, x0), min(self.w, x1 + 1)):
                i = row + x * 4
                self.rgba[i:i + 4] = c

    def stroke_rect(self, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int, int], thickness: int = 2) -> None:
        self.fill_rect(x0, y0, x1, y0 + thickness - 1, color)
        self.fill_rect(x0, y1 - thickness + 1, x1, y1, color)
        self.fill_rect(x0, y0, x0 + thickness - 1, y1, color)
        self.fill_rect(x1 - thickness + 1, y0, x1, y1, color)

    def draw_glyph_row(
        self,
        start_x: int,
        start_y: int,
        count: int,
        color: tuple[int, int, int, int],
        *,
        spacing: int = 16,
    ) -> None:
        """Draw crisp 9x13 'H'/'E'-style 2px-stroke synthetic text glyphs."""
        for k in range(count):
            ox = start_x + k * spacing
            oy = start_y
            # Vertical left & right stems (2px wide)
            self.fill_rect(ox, oy, ox + 1, oy + 12, color)
            if k % 2 == 0:
                # 'H'
                self.fill_rect(ox + 7, oy, ox + 8, oy + 12, color)
                self.fill_rect(ox, oy + 5, ox + 8, oy + 6, color)
            else:
                # 'E'
                self.fill_rect(ox, oy, ox + 8, oy + 1, color)
                self.fill_rect(ox, oy + 5, ox + 7, oy + 6, color)
                self.fill_rect(ox, oy + 11, ox + 8, oy + 12, color)

    def to_png(self) -> bytes:
        return encode_png(self.w, self.h, self.rgba)


def _make_framed_card_canvas(
    width: int = 360,
    height: int = 220,
    *,
    paper: tuple[int, int, int] = (237, 240, 244),
    border: tuple[int, int, int] = (201, 212, 227),
    outer_bg: tuple[int, int, int] = (232, 237, 244),
) -> _Canvas:
    """Create a canvas mimicking `ve_render.py`'s `#fig` 1px bordered rounded card."""
    c = _Canvas(width, height, (*paper, 255))
    c.stroke_rect(0, 0, width - 1, height - 1, (*border, 255), thickness=1)
    # Paint 4 outer rounded-corner triangles with outer_bg
    for dy in range(6):
        span = 6 - dy
        for dx in range(span):
            for px, py in (
                (dx, dy),
                (width - 1 - dx, dy),
                (dx, height - 1 - dy),
                (width - 1 - dx, height - 1 - dy),
            ):
                i = (py * width + px) * 4
                c.rgba[i:i + 4] = bytes((*outer_bg, 255))
    return c


# ═══════════════════════════ 1. PURE-STDLIB AST CHECK ═══════════════════════════

def test_pure_stdlib_only_no_external_imports():
    """`scripts/ve_visual_qa.py` must use 100% Python 3 stdlib (zero Pillow/numpy/OpenCV)."""
    source = VISUAL_QA_PATH.read_text(encoding='utf-8')
    tree = ast.parse(source, filename=str(VISUAL_QA_PATH))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split('.')[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split('.')[0])

    forbidden = {'PIL', 'Pillow', 'numpy', 'np', 'cv2', 'scipy', 'skimage', 'imageio', 'matplotlib'}
    assert not (imported & forbidden), f'Forbidden third-party imports found: {sorted(imported & forbidden)}'
    non_stdlib = imported - sys.stdlib_module_names
    assert not non_stdlib, f've_visual_qa.py must be pure stdlib, found: {sorted(non_stdlib)}'


# ═══════════════════════════ 2. PNG CODEC & SECURITY GUARDS ═══════════════════════════

@pytest.mark.parametrize('filter_seq', [[0], [1], [2], [3], [4], [0, 1, 2, 3, 4]])
def test_png_decode_all_five_scanline_filters_rgba(filter_seq):
    """All 5 PNG scanline filters (None/Sub/Up/Average/Paeth + mixed) decode bit-for-bit."""
    w, h = 29, 23
    raw_rows: list[bytes] = []
    expected = bytearray()
    for y in range(h):
        row = bytearray()
        for x in range(w):
            r = (x * 19 + y * 37 + 11) & 0xFF
            g = (x * 53 + y * 13 + 71) & 0xFF
            b = (x * 7 + y * 89 + 193) & 0xFF
            a = 255 if (x + y) % 5 else 128
            row.extend((r, g, b, a))
        raw_rows.append(bytes(row))
        expected.extend(row)

    png_bytes = _build_custom_png(w, h, color_type=6, raw_rows=raw_rows, filters=filter_seq, split_idat=3)
    img = decode_png(png_bytes)
    assert img.width == w
    assert img.height == h
    assert img.rgba == expected
    assert img.pixel_at(0, 0) == (11, 71, 193, 128)


@pytest.mark.parametrize('bpp', [1, 2, 3, 4])
@pytest.mark.parametrize('filter_seq', [[1], [2], [3], [4], [4, 2], [4, 1, 3]])
def test_unfilter_a_drawing_with_flat_areas_and_edges(filter_seq, bpp):
    """Flat areas, borders, a slanted line and noise: what a drawing has, and where the decoder takes its shortcuts."""
    w, h = 61, 40
    paper, fill, ink = bytes((250, 251, 255, 255))[:bpp], bytes((231, 245, 9, 255))[:bpp], bytes((25, 113, 194, 128))[:bpp]
    rows = []
    for y in range(h):
        px = [paper] * w
        if 5 <= y <= 30:
            px[8:41] = [ink] + [ink if y in (5, 30) else fill] * 31 + [ink]
        px[(y * 3) % w] = ink
        if y > 33:
            px[20:50] = [bytes((x * 7 * (c + 1) + y * 13) & 0xFF for c in range(bpp)) for x in range(30)]
        rows.append(b''.join(px))
    raw = _apply_png_filter(rows, bpp, filter_seq)
    assert bytes(qa._unfilter_scanlines(raw, w, h, bpp)) == b''.join(rows)


def test_content_box_counts_every_pixel_that_differs_from_paper():
    """A rounded card with a dot grid: the box and the share of ink follow from the plain definition, pixel by pixel."""
    rng, w, h = random.Random(4), 90, 70
    bg, dot = (250, 251, 255), (228, 232, 240)
    frame = qa._CanvasFrame(framed=True, bg_rgb=bg, border_rgb=(200, 200, 200), outer_bg_rgb=bg, top_b=1, bot_b=h - 2,
                             left_b=1, right_b=w - 2, corner_pad=9, pattern_rgbs=(dot,))
    px = {(x, y): bg for x in range(w) for y in range(h)}
    px |= {(x, y): dot for x in range(5, w, 10) for y in range(5, h, 10)}
    px |= {(rng.randrange(w), rng.randrange(h)): tuple(rng.randrange(256) for _ in 'rgb') for _ in range(60)}
    px |= {(30, y): tuple(c - d for c in bg) for y, d in ((20, 4), (21, 5))}      # one step below and at the tolerance

    def active(x, y):
        return 3 <= x <= w - 4 and 3 <= y <= h - 4 and (10 <= y <= h - 11 or 10 <= x <= w - 11)

    def is_ink(c):
        return max(abs(a - b) for a, b in zip(c, bg)) >= 5 and not qa._is_pattern_px(c, bg, (dot,))

    ink = [(x, y) for (x, y), c in px.items() if active(x, y) and is_ink(c)]
    xs, ys = zip(*ink)
    rgb = bytearray(b''.join(bytes(px[x, y]) for y in range(h) for x in range(w)))
    box, blank, _cover, bal_x, bal_y, count = qa._measure_content_and_balance(w, h, rgb, frame)
    assert box == (min(xs), min(ys), max(xs), max(ys)) and count == len(ink) > 30
    assert blank == round(1 - len(ink) / sum(active(x, y) for x, y in px), 4)
    assert bal_x == round((min(xs) - 3 - (w - 4 - max(xs))) / (w - 6), 4)
    assert bal_y == round((min(ys) - 3 - (h - 4 - max(ys))) / (h - 6), 4)


def test_png_encode_decode_roundtrip(tmp_path):
    """`encode_png` -> write to disk -> `decode_png` preserves exact RGBA bytes."""
    c = _Canvas(37, 19, (12, 34, 56, 255))
    c.fill_rect(5, 3, 20, 14, (255, 46, 99, 200))
    raw = c.to_png()
    out_file = tmp_path / 'roundtrip.png'
    out_file.write_bytes(raw)

    img = decode_png(out_file)
    assert (img.width, img.height) == (37, 19)
    assert img.rgba == c.rgba
    assert img.pixel_at(10, 8) == (255, 46, 99, 200)
    assert img.pixel_at(0, 0) == (12, 34, 56, 255)


def test_png_decode_color_types_rgb_gray_gray_alpha_palette():
    """Verify decoding of RGB (2), Grayscale (0), Grayscale+Alpha (4), and Palette (3 + PLTE/tRNS)."""
    w, h = 8, 6

    # Color type 2: RGB + tRNS transparent magenta key
    rgb_rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            if (x, y) == (2, 1):
                row.extend((255, 0, 255))
            else:
                row.extend(((x * 30) & 255, (y * 40) & 255, 100))
        rgb_rows.append(bytes(row))
    rgb_png = _build_custom_png(w, h, color_type=2, raw_rows=rgb_rows, filters=[4], trns=struct.pack('>HHH', 255, 0, 255))
    img_rgb = decode_png(rgb_png)
    assert img_rgb.pixel_at(2, 1) == (255, 0, 255, 0)
    assert img_rgb.pixel_at(3, 2) == (90, 80, 100, 255)

    # Color type 0: Grayscale + tRNS transparent gray value 42
    gray_rows = [bytes(((x * 17 + y * 11) & 255) if (x, y) != (1, 1) else 42 for x in range(w)) for y in range(h)]
    gray_png = _build_custom_png(w, h, color_type=0, raw_rows=gray_rows, filters=[3], trns=struct.pack('>H', 42))
    img_gray = decode_png(gray_png)
    assert img_gray.pixel_at(1, 1) == (42, 42, 42, 0)
    assert img_gray.pixel_at(2, 0) == (34, 34, 34, 255)

    # Color type 4: Grayscale + Alpha
    ga_rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            row.extend(((x * 25) & 255, (y * 50) & 255))
        ga_rows.append(bytes(row))
    ga_png = _build_custom_png(w, h, color_type=4, raw_rows=ga_rows, filters=[2])
    img_ga = decode_png(ga_png)
    assert img_ga.pixel_at(4, 3) == (100, 100, 100, 150)

    # Color type 3: Indexed/Palette (PLTE + partial tRNS)
    plte = bytes([
        10, 20, 30,     # idx 0 -> alpha 0 from tRNS
        200, 100, 50,   # idx 1 -> alpha 128 from tRNS
        240, 245, 250,  # idx 2 -> default alpha 255
    ])
    trns = bytes([0, 128])
    pal_rows = [bytes((x + y) % 3 for x in range(w)) for y in range(h)]
    pal_png = _build_custom_png(w, h, color_type=3, raw_rows=pal_rows, filters=[1], plte=plte, trns=trns)
    img_pal = decode_png(pal_png)
    assert img_pal.pixel_at(0, 0) == (10, 20, 30, 0)
    assert img_pal.pixel_at(1, 0) == (200, 100, 50, 128)
    assert img_pal.pixel_at(2, 0) == (240, 245, 250, 255)


def test_png_security_and_validation_guards():
    """Malformed magic, bad CRC, pixel-cap bomb, decompression bomb, and unsupported formats raise ValueError."""
    # 1. Invalid magic / truncated
    with pytest.raises(ValueError, match='signature'):
        decode_png(b'NOT A PNG FILE AT ALL')
    with pytest.raises(ValueError, match='signature|Truncated'):
        decode_png(b'\x89PNG\r\n\x1a\n' + b'\x00' * 10)

    # 2. Pixel cap bomb (6000x6000 = 36M > MAX_PIXELS = 25M)
    ihdr_huge = struct.pack('>IIBBBBB', 6000, 6000, 8, 6, 0, 0, 0)
    huge_png = b'\x89PNG\r\n\x1a\n' + _pack_chunk(b'IHDR', ihdr_huge) + _pack_chunk(b'IDAT', zlib.compress(b'\x00')) + _pack_chunk(b'IEND', b'')
    with pytest.raises(ValueError, match='exceeds safety cap'):
        decode_png(huge_png)

    # 3. Decompression bomb: tiny 4x4 IHDR, but zlib payload expands to 2 MB of zeros
    ihdr_tiny = struct.pack('>IIBBBBB', 4, 4, 8, 6, 0, 0, 0)
    bomb_idat = zlib.compress(b'\x00' * (2 * 1024 * 1024), level=9)
    bomb_png = b'\x89PNG\r\n\x1a\n' + _pack_chunk(b'IHDR', ihdr_tiny) + _pack_chunk(b'IDAT', bomb_idat) + _pack_chunk(b'IEND', b'')
    with pytest.raises(ValueError, match='decompression bomb|exceeds expected size'):
        decode_png(bomb_png)

    # 4. Corrupt CRC
    valid = _Canvas(4, 4).to_png()
    corrupt = bytearray(valid)
    corrupt[-1] ^= 0xFF
    with pytest.raises(ValueError, match='CRC mismatch'):
        decode_png(bytes(corrupt))

    # 5. Interlaced PNG rejected
    interlaced = _build_custom_png(4, 4, color_type=6, raw_rows=[b'\x00' * 16] * 4, interlace=1)
    with pytest.raises(ValueError, match='Interlaced'):
        decode_png(interlaced)

    # 6. Unsupported 16-bit depth rejected
    ihdr_16 = struct.pack('>IIBBBBB', 2, 2, 16, 2, 0, 0, 0)
    png_16 = b'\x89PNG\r\n\x1a\n' + _pack_chunk(b'IHDR', ihdr_16) + _pack_chunk(b'IDAT', zlib.compress(b'\x00' * 26)) + _pack_chunk(b'IEND', b'')
    with pytest.raises(ValueError, match='bit depth'):
        decode_png(png_16)

    # 7. Invalid scanline filter byte
    ihdr_ok = struct.pack('>IIBBBBB', 2, 2, 8, 2, 0, 0, 0)
    bad_flt = zlib.compress(b'\x09' + b'\x00' * 6 + b'\x00' + b'\x00' * 6)
    bad_flt_png = b'\x89PNG\r\n\x1a\n' + _pack_chunk(b'IHDR', ihdr_ok) + _pack_chunk(b'IDAT', bad_flt) + _pack_chunk(b'IEND', b'')
    with pytest.raises(ValueError, match='filter type'):
        decode_png(bad_flt_png)

    # 8. Palette missing PLTE
    no_plte = _build_custom_png(2, 2, color_type=3, raw_rows=[b'\x00\x00', b'\x00\x00'], plte=None)
    with pytest.raises(ValueError, match='PLTE'):
        decode_png(no_plte)

    # 9. MAX_PIXELS constant sanity
    assert MAX_PIXELS == 25_000_000


# ═══════════════════════════ 3. WCAG 2.1 LUMINANCE & CONTRAST ═══════════════════════════

def test_wcag_luminance_and_contrast_math():
    """Verify exact WCAG 2.1 sRGB linearization and contrast ratio boundaries."""
    assert relative_luminance((0, 0, 0)) == pytest.approx(0.0, abs=1e-9)
    assert relative_luminance((255, 255, 255)) == pytest.approx(1.0, abs=1e-9)
    assert contrast_ratio((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0, abs=1e-6)
    assert contrast_ratio((255, 255, 255), (0, 0, 0)) == pytest.approx(21.0, abs=1e-6)
    assert contrast_ratio((120, 120, 120), (120, 120, 120)) == pytest.approx(1.0, abs=1e-6)

    # Verify dark-mode pair values used in tests
    assert contrast_ratio((0x1A, 0x1D, 0x24), (0x14, 0x17, 0x1F)) < 1.15
    assert contrast_ratio((0xE8, 0xED, 0xF5), (0x14, 0x17, 0x1F)) > 14.5
    # Repo light ink (#111A2B) on light paper (#EDF0F4)
    assert contrast_ratio((0x11, 0x1A, 0x2B), (0xED, 0xF0, 0xF4)) > 14.5


# ═══════════════════════════ 4. EDGE CLIPPING DETECTION ═══════════════════════════

def test_edge_clipping_right_edge_flagged_and_clean_padded_passes():
    """Dark stroke hitting right edge flags `clipped_edges == ['right']` and `ok is False`; clean padded passes."""
    # Clean padded PNG
    clean = _Canvas(320, 200, (237, 240, 244, 255))
    clean.stroke_rect(40, 35, 280, 165, (17, 26, 43, 255), thickness=2)
    clean.draw_glyph_row(80, 92, 10, (17, 26, 43, 255))

    res_clean = audit_png(clean.to_png())
    assert isinstance(res_clean, VisualAuditResult)
    assert res_clean.theme == 'light'
    assert res_clean.clipped_edges == []
    assert res_clean.edge_clipping is False
    assert res_clean.ok is True
    assert res_clean.score == 100
    assert res_clean.issues == []

    # Same PNG with dark stroke hitting the right edge (x = 318..319)
    clipped = _Canvas(320, 200, (237, 240, 244, 255))
    clipped.stroke_rect(40, 35, 280, 165, (17, 26, 43, 255), thickness=2)
    clipped.draw_glyph_row(80, 92, 10, (17, 26, 43, 255))
    clipped.fill_rect(318, 60, 319, 130, (17, 26, 43, 255))

    res_clip = audit_png(clipped.to_png())
    assert res_clip.clipped_edges == ['right']
    assert res_clip.edge_clipping is True
    assert res_clip.ok is False
    assert any('right' in issue.lower() and 'clip' in issue.lower() for issue in res_clip.issues)


def test_edge_clipping_multiple_edges_and_framed_card_awareness():
    """Detects top/bottom/left clipping and ignores uniform 1px Playwright card frame chrome."""
    # Unframed clipping on top + left
    c = _Canvas(240, 180, (255, 255, 255, 255))
    c.draw_glyph_row(50, 80, 8, (17, 26, 43, 255))
    c.fill_rect(80, 0, 140, 1, (17, 26, 43, 255))     # top clip
    c.fill_rect(0, 60, 1, 110, (17, 26, 43, 255))     # left clip
    res = audit_png(c.to_png())
    assert res.clipped_edges == ['top', 'left']
    assert res.ok is False

    # Framed card (emulating Playwright `#fig`) with clean inner content -> NO false edge clipping!
    card = _make_framed_card_canvas(360, 220)
    card.stroke_rect(40, 40, 320, 180, (17, 26, 43, 255), thickness=2)
    card.draw_glyph_row(90, 104, 10, (17, 26, 43, 255))
    res_card = audit_png(card.to_png())
    assert res_card.framed is True
    assert res_card.bg_rgb == (237, 240, 244)
    assert res_card.clipped_edges == []
    assert res_card.ok is True

    # Framed card where diagram content actually slams into the right inner border -> flagged!
    card.fill_rect(357, 70, 358, 140, (214, 41, 75, 255))
    res_card_clip = audit_png(card.to_png())
    assert res_card_clip.framed is True
    assert res_card_clip.clipped_edges == ['right']
    assert res_card_clip.ok is False


# ═══════════════════════════ 5. WCAG CONTRAST PROBE ═══════════════════════════

def test_wcag_contrast_dark_mode_low_vs_high():
    """Near-invisible `#1A1D24` on `#14171F` fails WCAG AA; crisp `#E8EDF5` on `#14171F` passes."""
    dark_bg = (0x14, 0x17, 0x1F, 255)

    def _draw_text_card(fg: tuple[int, int, int, int]) -> bytes:
        c = _Canvas(300, 180, dark_bg)
        c.draw_glyph_row(34, 34, 15, fg)
        c.draw_glyph_row(34, 83, 15, fg)
        c.draw_glyph_row(34, 132, 15, fg)
        return c.to_png()

    # Failing dark-mode image: near-invisible #1A1D24 text on #14171F surface
    res_bad = audit_png(_draw_text_card((0x1A, 0x1D, 0x24, 255)))
    assert res_bad.theme == 'dark'
    assert res_bad.bg_rgb == (0x14, 0x17, 0x1F)
    assert res_bad.low_contrast_pct >= 90.0
    assert res_bad.low_contrast_ratio >= 0.90
    assert res_bad.p10_contrast < 1.2
    assert res_bad.median_contrast < 1.2
    assert res_bad.wcag_aa_ok is False
    assert res_bad.ok is False
    assert any('contrast' in iss.lower() or 'wcag' in iss.lower() for iss in res_bad.issues)

    # Passing dark-mode image: high-contrast #E8EDF5 text on #14171F surface
    res_good = audit_png(_draw_text_card((0xE8, 0xED, 0xF5, 255)))
    assert res_good.theme == 'dark'
    assert res_good.low_contrast_pct == 0.0
    assert res_good.p10_contrast > 14.0
    assert res_good.median_contrast > 14.0
    assert res_good.wcag_aa_ok is True
    assert res_good.ok is True
    assert res_good.issues == []
    assert res_good.warnings == []
    assert res_good.score == 100


def test_wcag_contrast_checks_text_against_local_tinted_box_fill():
    """Text inside a tinted box is measured against the box's fill, NOT the outer canvas background."""
    # Dark-blue tinted box (#324E8A) on light paper (#EDF0F4):
    # - Buggy dark ink (#111A2B) inside #324E8A has ~2.05:1 local contrast (FAIL!) even though
    #   #111A2B vs #EDF0F4 canvas would falsely look like 15.2:1!
    c_bad = _Canvas(340, 200, (0xED, 0xF0, 0xF4, 255))
    c_bad.fill_rect(30, 30, 310, 170, (0x32, 0x4E, 0x8A, 255))
    c_bad.draw_glyph_row(60, 70, 12, (0x11, 0x1A, 0x2B, 255))
    c_bad.draw_glyph_row(60, 115, 12, (0x11, 0x1A, 0x2B, 255))
    res_bad = audit_png(c_bad.to_png())
    assert res_bad.median_contrast < 2.5
    assert res_bad.low_contrast_pct >= 80.0
    assert res_bad.wcag_aa_ok is False
    assert res_bad.ok is False

    # Same dark-blue tinted box (#324E8A), now with crisp light ink (#E8EEF7) -> ~7.5:1 (PASS!)
    c_good = _Canvas(340, 200, (0xED, 0xF0, 0xF4, 255))
    c_good.fill_rect(30, 30, 310, 170, (0x32, 0x4E, 0x8A, 255))
    c_good.draw_glyph_row(60, 70, 12, (0xE8, 0xEE, 0xF7, 255))
    c_good.draw_glyph_row(60, 115, 12, (0xE8, 0xEE, 0xF7, 255))
    res_good = audit_png(c_good.to_png())
    assert res_good.median_contrast > 6.5
    assert res_good.low_contrast_pct == 0.0
    assert res_good.wcag_aa_ok is True
    assert res_good.ok is True


def _hatch(c: _Canvas, box, color, *, gap: float, cross: bool = False) -> None:
    """Fill `box` with thin anti-aliased strokes the way Excalidraw does: 49 degrees up to the right, plus the normal for `cross`."""
    x0, y0, x1, y1 = box
    slant = [(math.sin(math.radians(49)), math.cos(math.radians(49)))]
    slant += [(-slant[0][1], slant[0][0])] if cross else []
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            cover = max(max(0.0, 1.05 - abs((x * nx + y * ny) % gap - gap / 2)) for nx, ny in slant)
            i = (y * c.w + x) * 4
            c.rgba[i:i + 3] = bytes(round(a + (b - a) * min(1.0, cover)) for a, b in zip(c.rgba[i:i + 3], color))


@pytest.mark.parametrize('paper, ink, pale', [((255, 255, 255), (30, 30, 30), (165, 216, 255)),
                                              ((18, 18, 18), (222, 226, 230), (20, 58, 92))])
@pytest.mark.parametrize('cross', [False, True])
def test_hatching_is_a_fill_and_not_faint_text(cross, paper, ink, pale):
    """The strokes of a hatched block are pale on purpose; faint text next to it is still reported."""
    c = _Canvas(420, 260, (*paper, 255))
    _hatch(c, (20, 20, 250, 170), pale, gap=11 if cross else 8, cross=cross)
    c.fill_rect(40, 60, 200, 84, (*paper, 255))
    c.draw_glyph_row(46, 66, 9, (*ink, 255))
    fine = audit_png(c.to_png())
    assert fine.ok and fine.low_contrast_pct < 12 and fine.median_contrast > 10

    for y in (184, 226):
        c.draw_glyph_row(24, y, 23, (*pale, 255))
    faint = audit_png(c.to_png())
    assert not faint.ok and faint.low_contrast_pct > 60


def test_blank_canvas_and_transparent_png_handling():
    """Blank canvas fails with explicit issue; transparent PNG infers theme and audits cleanly."""
    blank = _Canvas(200, 120, (237, 240, 244, 255))
    res_blank = audit_png(blank.to_png())
    assert res_blank.content_bbox is None
    assert res_blank.whitespace_ratio == 1.0
    assert res_blank.ok is False
    assert any('blank' in i.lower() for i in res_blank.issues)

    # Transparent PNG with dark strokes -> auto-inferred light surface
    trans = _Canvas(260, 160, (0, 0, 0, 0))
    trans.stroke_rect(30, 25, 230, 135, (17, 26, 43, 255), thickness=2)
    trans.draw_glyph_row(65, 74, 8, (17, 26, 43, 255))
    res_trans = audit_png(trans.to_png())
    assert res_trans.theme == 'light'
    assert res_trans.clipped_edges == []
    assert res_trans.ok is True


# ═══════════════════════════ 6. WHITESPACE & VISUAL BALANCE ═══════════════════════════

def test_whitespace_and_imbalance_flagged_on_tiny_corner_dot():
    """Tiny dot in top-left of huge 800x600 blank canvas triggers high whitespace and imbalance warnings."""
    c = _Canvas(800, 600, (237, 240, 244, 255))
    c.fill_rect(24, 24, 39, 39, (17, 26, 43, 255))

    res = audit_png(c.to_png())
    assert res.content_bbox == (24, 24, 39, 39)
    assert res.whitespace_ratio > 0.99
    assert res.content_coverage < 0.01
    assert res.balance_x < -0.85
    assert res.balance_y < -0.85
    assert res.balance_offset > 0.85
    assert any('whitespace' in w.lower() or 'dead space' in w.lower() for w in res.warnings)
    assert any('balance' in w.lower() for w in res.warnings)
    assert res.score < 80


# ═══════════════════════════ 7. VISUAL REGRESSION DIFF ═══════════════════════════

def test_visual_diff_identical_and_within_tolerance():
    """Identical PNGs report 0 diff; jitter <= `channel_tol` passes cleanly."""
    base = _Canvas(120, 80, (237, 240, 244, 255))
    base.fill_rect(20, 20, 100, 60, (30, 90, 232, 255))
    base_png = base.to_png()

    res_same = visual_diff_png(base_png, base_png)
    assert isinstance(res_same, VisualDiffResult)
    assert res_same.diff_pixels == 0
    assert res_same.total_pixels == 120 * 80
    assert res_same.diff_pct == 0.0
    assert res_same.mean_abs_error == 0.0
    assert res_same.max_channel_delta == 0
    assert res_same.diff_bbox is None
    assert res_same.size_mismatch is False
    assert res_same.passed is True

    # Subtle +/-4 channel shift within channel_tol=8
    jittered = _Canvas(120, 80, (237, 240, 244, 255))
    jittered.fill_rect(20, 20, 100, 60, (34, 86, 236, 255))
    res_jit = visual_diff_png(base_png, jittered.to_png(), channel_tol=8)
    assert res_jit.diff_pixels == 0
    assert res_jit.max_channel_delta == 4
    assert res_jit.passed is True


def test_visual_diff_10x10_block_exact_pixels_bbox_and_diff_png(tmp_path):
    """Changing a 10x10 red block yields exact `diff_pixels == 100`, exact `diff_bbox`, and valid diff PNG."""
    base = _Canvas(200, 150, (237, 240, 244, 255))
    base.stroke_rect(15, 15, 185, 135, (17, 26, 43, 255), thickness=2)

    curr = _Canvas(200, 150, (237, 240, 244, 255))
    curr.stroke_rect(15, 15, 185, 135, (17, 26, 43, 255), thickness=2)
    curr.fill_rect(30, 40, 39, 49, (214, 41, 75, 255))  # exact 10x10 block

    out_diff = tmp_path / 'sub' / 'diff.png'
    res_pass = visual_diff_png(base.to_png(), curr.to_png(), out_diff_path=out_diff, max_diff_pct=0.5)
    assert res_pass.diff_pixels == 100
    assert res_pass.total_pixels == 30_000
    assert res_pass.diff_pct == pytest.approx(100 * 100.0 / 30_000, abs=1e-4)
    assert res_pass.diff_bbox == (30, 40, 39, 49)
    assert res_pass.size_mismatch is False
    assert res_pass.max_channel_delta > 150
    assert res_pass.passed is True  # 0.3333% <= 0.5%
    assert res_pass.diff_image_path == str(out_diff)
    assert out_diff.is_file()

    # Decode highlighted diff PNG and verify pixel semantics
    diff_img = decode_png(out_diff)
    assert (diff_img.width, diff_img.height) == (200, 150)
    # Inside changed 10x10 block -> vivid magenta #FF2E63
    assert diff_img.pixel_at(35, 45) == (0xFF, 0x2E, 0x63, 0xFF)
    # Outside changed block -> dimmed neutral grayscale (R == G == B, alpha == 255)
    r, g, b, a = diff_img.pixel_at(5, 5)
    assert r == g == b and a == 255 and 160 <= r <= 230

    # Stricter threshold fails cleanly
    res_fail = visual_diff_png(base.to_png(), curr.to_png(), max_diff_pct=0.1, emit_diff_bytes=True)
    assert res_fail.passed is False
    assert res_fail.diff_png_bytes is not None
    assert decode_png(res_fail.diff_png_bytes).width == 200


def test_visual_diff_dimension_mismatch_union_canvas_and_amber_stripes(tmp_path):
    """Mismatched PNG dimensions compare on union canvas, flag `size_mismatch=True`, and stripe overhang amber."""
    a = _Canvas(100, 80, (237, 240, 244, 255))
    b = _Canvas(120, 90, (237, 240, 244, 255))
    out_diff = tmp_path / 'mismatch.png'

    res = visual_diff_png(a.to_png(), b.to_png(), out_diff_path=out_diff)
    assert res.baseline_size == (100, 80)
    assert res.current_size == (120, 90)
    assert res.union_size == (120, 90)
    assert res.size_mismatch is True
    assert res.passed is False
    # Overhang pixels = 120*90 - 100*80 = 10800 - 8000 = 2800
    assert res.diff_pixels == 2800
    assert res.total_pixels == 10_800
    assert res.diff_bbox == (0, 0, 119, 89)

    diff_img = decode_png(out_diff)
    assert (diff_img.width, diff_img.height) == (120, 90)
    # Shared unchanged corner is neutral grayscale
    r, g, b_, a_ = diff_img.pixel_at(10, 10)
    assert r == g == b_ and a_ == 255
    # Overhang pixels are striped amber (#F59E0B or #B45309)
    amber_palette = {(0xF5, 0x9E, 0x0B, 0xFF), (0xB4, 0x53, 0x09, 0xFF)}
    overhang_colors = {diff_img.pixel_at(x, 85) for x in range(100, 120)}
    assert overhang_colors.issubset(amber_palette)
    assert len(overhang_colors) == 2  # both stripe bands present


# ═══════════════════════════ 8. FORMATTERS & PAIR API ═══════════════════════════

def test_formatters_and_pair_theme_inversion_detection():
    """`format_visual_audit`, `format_visual_diff`, and `audit_diagram_pair` produce valid text & JSON."""
    light = _Canvas(300, 180, (237, 240, 244, 255))
    light.stroke_rect(35, 30, 265, 150, (17, 26, 43, 255), thickness=2)
    light.draw_glyph_row(75, 84, 9, (17, 26, 43, 255))
    light_png = light.to_png()

    dark = _Canvas(300, 180, (13, 18, 25, 255))
    dark.stroke_rect(35, 30, 265, 150, (232, 238, 247, 255), thickness=2)
    dark.draw_glyph_row(75, 84, 9, (232, 238, 247, 255))
    dark_png = dark.to_png()

    single = audit_png(light_png)
    txt = format_visual_audit(single, as_json=False)
    assert 'Visual QA (light)' in txt and 'Score: 100/100' in txt
    parsed_single = json.loads(format_visual_audit(single, as_json=True))
    assert parsed_single['ok'] is True and parsed_single['bg_hex'] == '#EDF0F4'

    pair = audit_diagram_pair(light_png, dark_png)
    assert pair['ok'] is True
    assert pair['score'] == 100
    assert pair['light']['theme'] == 'light'
    assert pair['dark']['theme'] == 'dark'
    pair_txt = format_visual_audit(pair, as_json=False)
    assert 'Visual QA Pair' in pair_txt and 'LIGHT' in pair_txt and 'DARK' in pair_txt
    parsed_pair = json.loads(format_visual_audit(pair, as_json=True))
    assert parsed_pair['ok'] is True

    # Theme inversion check: passing light PNG as dark PNG must fail!
    inverted = audit_diagram_pair(light_png, light_png)
    assert inverted['ok'] is False
    assert any('dark' in iss.lower() for iss in inverted['issues'])

    # Diff formatter (text & JSON)
    dres = visual_diff_png(light_png, dark_png)
    dtxt = format_visual_diff(dres, as_json=False)
    assert 'FAIL' in dtxt and 'Visual Diff' in dtxt
    parsed_diff = json.loads(format_visual_diff(dres, as_json=True))
    assert parsed_diff['passed'] is False
    assert 'diff_png_bytes' not in parsed_diff


# ═══════════════════════════ 9. REAL REPO PNG CHECKS ═══════════════════════════

@pytest.mark.parametrize(
    'stem',
    [
        '11-sequence',
        '22-swimlane',
        '24-er-crowfoot',
        '31-cloud-vpc-zones',
        '32-event-mesh-pipeline',
        '33-sequence-activations',
    ],
)
def test_real_repo_light_dark_png_pairs_pass_visual_audit(stem):
    """Real Playwright-rendered Light/Dark PNGs in `docs/images/examples/` audit cleanly (`ok is True`)."""
    light_path = EXAMPLES_IMG_DIR / f'{stem}-light.png'
    dark_path = EXAMPLES_IMG_DIR / f'{stem}-dark.png'
    assert light_path.is_file() and dark_path.is_file(), f'Missing fixture pair for {stem}'

    report = audit_diagram_pair(light_path, dark_path)
    assert report['ok'] is True, f'{stem} failed visual QA: {report["issues"]}'
    assert report['score'] >= 95, f'{stem} unexpected low score: {report["score"]}'
    assert report['light']['theme'] == 'light'
    assert report['dark']['theme'] == 'dark'
    assert report['light']['framed'] is True
    assert report['dark']['framed'] is True
    assert report['light']['clipped_edges'] == []
    assert report['dark']['clipped_edges'] == []
    assert report['light']['median_contrast'] >= 4.5
    assert report['dark']['median_contrast'] >= 4.5

    # Self-diff of a real repo PNG is exact 0.0%
    self_diff = visual_diff_png(light_path, light_path)
    assert self_diff.passed is True
    assert self_diff.diff_pct == 0.0


@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('stem', ['22-swimlane', '24-er-crowfoot'])
def test_faint_letters_are_not_mistaken_for_hatching(stem, theme, monkeypatch):
    """A real figure without hatching, its ink washed out to about 1.4:1: the check still sees the strokes of its letters."""
    img = decode_png(EXAMPLES_IMG_DIR / f'{stem}-{theme}.png')
    r, g, b = audit_png(img).bg_rgb
    wash = [bytes(round(p + (v - p) * .2) for v in range(256)) for p in (r, g, b)]
    rgba = bytearray(img.rgba)
    for k in range(3):
        rgba[k::4] = rgba[k::4].translate(wash[k])
    faint = audit_png(PngImage(img.width, img.height, rgba))
    assert not faint.ok and faint.low_contrast_pct > 95
    monkeypatch.setattr(qa, '_hachure_run', lambda *_: 0)          # the rule is off
    assert faint.contrast_samples > .95 * audit_png(PngImage(img.width, img.height, rgba)).contrast_samples


def test_real_hatched_figures_have_no_faint_strokes():
    """Zones, tiles and blocks in the style `hatch`, with letters and icons on the hatching."""
    ref = ROOT / 'docs' / 'images' / 'reference'
    for name in ('hatch', 'roles'):
        for theme in ('light', 'dark'):
            res = audit_png(ref / f'{name}-{theme}.png')
            assert res.ok and not res.warnings, f'{name}-{theme}: {res.low_contrast_pct}% {res.warnings}'


@pytest.mark.slow
def test_slow_chromium_render_01_request_flow_visual_audit(tmp_path):
    """End-to-end Chromium render of `examples/01-request-flow.json` passes `audit_diagram_pair` cleanly."""
    spec = ROOT / 'examples' / '01-request-flow.json'
    proc = subprocess.run(
        [sys.executable, str(ROOT / 'scripts' / 've.py'), str(spec), '--out', str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 and ('Playwright is not installed' in proc.stderr or 'No browser' in proc.stderr or 'could not start' in proc.stderr):
        pytest.skip(f'Chromium unavailable in this environment: {proc.stderr.strip()[:160]}')
    assert proc.returncode == 0, f've.py failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}'

    light_png = tmp_path / '01-request-flow-light.png'
    dark_png = tmp_path / '01-request-flow-dark.png'
    assert light_png.is_file() and dark_png.is_file()

    report = audit_diagram_pair(light_png, dark_png)
    assert report['ok'] is True, f'01-request-flow failed visual QA: {report["issues"]}'
    assert report['score'] >= 90
    assert report['light']['clipped_edges'] == []
    assert report['dark']['clipped_edges'] == []
    assert report['light']['theme'] == 'light'
    assert report['dark']['theme'] == 'dark'
