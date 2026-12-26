"""Pure-stdlib Pixel-Level Visual QA Probe (`--audit-visual`) & Visual Regression Diff (`--visual-diff`).

100% Python 3 standard library (`zlib`, `struct`, `math`, `pathlib`, `dataclasses`, `json`,
`collections`, `os`, `typing`) — ZERO Pillow, numpy, or OpenCV dependencies.

Capabilities:
  - Fast, bomb-safe pure-Python PNG decoder (`decode_png`) supporting 8-bit non-interlaced
    Grayscale (0), RGB (2), Indexed/Palette (3 + PLTE/tRNS), Grayscale+Alpha (4), and RGBA (6)
    across all 5 PNG scanline filters (None, Sub, Up, Average, Paeth).
  - Pure-Python RGBA PNG encoder (`encode_png`) for highlighted visual-diff artifacts.
  - Pixel-level Visual QA audit (`audit_png`, `audit_diagram_pair`) measuring:
      1. Edge clipping on `top` / `bottom` / `left` / `right` (card-frame aware for Playwright `#fig` renders)
      2. Tight content bounding box, whitespace ratio, content coverage, and horizontal/vertical balance
      3. Real rendered WCAG 2.1 contrast sampling of sharp text/stroke crests against their local
         neighborhood background (so text inside tinted boxes is verified against its box fill)
      4. Overall 0–100 score, blocking issues, non-blocking warnings, and JSON/text reporting
  - Pixel-level visual regression diff (`visual_diff_png`) with union-canvas size-mismatch support
    and vivid magenta (`#FF2E63`) + striped amber diff PNG highlighting.
"""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
import functools
import importlib
import json
import math
import os
import pathlib
import re
import stat
import struct
import sys
from typing import Any
import zlib

__all__ = [
    'MAX_DECOMPRESSED_BYTES',
    'MAX_DIMENSION',
    'MAX_PIXELS',
    'MAX_PNG_FILE_BYTES',
    'PngImage',
    'VisualAuditResult',
    'VisualDiffResult',
    'audit_diagram_pair',
    'audit_png',
    'contrast_ratio',
    'decode_png',
    'encode_png',
    'format_visual_audit',
    'format_visual_diff',
    'format_visual_diff_dirs',
    'main',
    'relative_luminance',
    'visual_diff_dirs',
    'visual_diff_png',
]

# ═══════════════════════════ CONSTANTS & WCAG LUT ═══════════════════════════

_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_NOT_ZERO = re.compile(rb'[^\0]')

# Safety caps against decompression bombs / absurd IHDR dimensions (~5000x5000)
MAX_PIXELS = 25_000_000
MAX_DIMENSION = 32_768
MAX_PNG_FILE_BYTES = 64 * 1024 * 1024
MAX_DECOMPRESSED_BYTES = MAX_PIXELS * 4 + 65_536

# Canonical light/dark fallback surfaces (mirrors `engine/theme.py` `--paper`)
_DEFAULT_LIGHT_BG: tuple[int, int, int] = (237, 240, 244)  # #EDF0F4
_DEFAULT_DARK_BG: tuple[int, int, int] = (13, 18, 25)      # #0D1219

# Diff highlight palette
_DIFF_CHANGED_RGBA = bytes((0xFF, 0x2E, 0x63, 0xFF))       # #FF2E63 vivid magenta/red
_DIFF_MISMATCH_A_RGBA = bytes((0xF5, 0x9E, 0x0B, 0xFF))    # #F59E0B bright amber stripe
_DIFF_MISMATCH_B_RGBA = bytes((0xB4, 0x53, 0x09, 0xFF))    # #B45309 deep amber stripe

# Precomputed sRGB -> linear luminance LUT for 8-bit channels (WCAG 2.1 / IEC 61966-2-1)
_SRGB_LINEAR: tuple[float, ...] = tuple(
    (i / 255.0) / 12.92 if (i / 255.0) <= 0.04045 else (((i / 255.0) + 0.055) / 1.055) ** 2.4
    for i in range(256)
)


# ═══════════════════════════ WCAG LUMINANCE HELPERS ═══════════════════════════

def relative_luminance(rgb: tuple[int, int, int]) -> float:
    """Compute WCAG 2.1 relative luminance in `[0.0, 1.0]` for an 8-bit sRGB tuple."""
    r, g, b = rgb
    return 0.2126 * _SRGB_LINEAR[r] + 0.7152 * _SRGB_LINEAR[g] + 0.0722 * _SRGB_LINEAR[b]


def contrast_ratio(rgb1: tuple[int, int, int], rgb2: tuple[int, int, int]) -> float:
    """Compute WCAG 2.1 contrast ratio `(L1 + 0.05) / (L2 + 0.05)` in `[1.0, 21.0]`."""
    l1 = relative_luminance(rgb1)
    l2 = relative_luminance(rgb2)
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f'#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}'


def _parse_rgb_spec(spec: str | tuple[int, int, int] | list[int]) -> tuple[int, int, int]:
    """Parse `'#RRGGBB'`, `'#RGB'`, or `(r, g, b)` into an 8-bit `(r, g, b)` tuple."""
    if isinstance(spec, str):
        hx = spec.strip().lstrip('#')
        if len(hx) == 3:
            hx = ''.join(ch * 2 for ch in hx)
        if len(hx) != 6:
            raise ValueError(f'Invalid hex RGB color: {spec!r}')
        try:
            return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
        except ValueError as exc:
            raise ValueError(f'Invalid hex RGB color: {spec!r}') from exc
    if isinstance(spec, (tuple, list)) and len(spec) == 3:
        vals = tuple(int(c) for c in spec)
        if any(c < 0 or c > 255 for c in vals):
            raise ValueError(f'RGB channel out of 0..255 range: {spec!r}')
        return (vals[0], vals[1], vals[2])
    raise ValueError(f'Expected hex color or (r, g, b) tuple, got {spec!r}')


# ═══════════════════════════ PURE-PYTHON PNG CODEC ═══════════════════════════

@dataclass
class PngImage:
    """Decoded 8-bit RGBA PNG image stored as a flat row-major `bytearray` (`width * height * 4`)."""
    width: int
    height: int
    rgba: bytearray

    def pixel_at(self, x: int, y: int) -> tuple[int, int, int, int]:
        """Return `(r, g, b, a)` at pixel `(x, y)`."""
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError(f'Pixel ({x}, {y}) out of bounds for {self.width}x{self.height}')
        i = (y * self.width + x) * 4
        return (self.rgba[i], self.rgba[i + 1], self.rgba[i + 2], self.rgba[i + 3])


def _fs_guard():
    """Load sibling pure-stdlib `ve_fs_guard` helper module."""
    mod = sys.modules.get('ve_fs_guard')
    if mod is not None:
        return mod
    scr_dir = str(pathlib.Path(__file__).resolve().parent)
    if scr_dir not in sys.path:
        sys.path.insert(0, scr_dir)
    return importlib.import_module('ve_fs_guard')


_validate_out_png_path_no_symlinks = functools.partial(
    _fs_guard().validate_no_symlink_path,
    label='out_diff_path',
)


def _read_png_bytes(data_or_path: bytes | bytearray | memoryview | str | os.PathLike[str]) -> tuple[bytes, str | None]:
    if isinstance(data_or_path, (bytes, bytearray)):
        if len(data_or_path) > MAX_PNG_FILE_BYTES:
            raise ValueError(f'PNG byte buffer ({len(data_or_path)} bytes) exceeds safety cap ({MAX_PNG_FILE_BYTES} bytes)')
        return bytes(data_or_path), None
    if isinstance(data_or_path, memoryview):
        if len(data_or_path) > MAX_PNG_FILE_BYTES:
            raise ValueError(f'PNG byte buffer ({len(data_or_path)} bytes) exceeds safety cap ({MAX_PNG_FILE_BYTES} bytes)')
        return data_or_path.tobytes(), None
    if isinstance(data_or_path, (str, os.PathLike)):
        p = pathlib.Path(data_or_path)
        fsg = _fs_guard()
        safe_p = fsg.validate_no_symlink_path(p, label='PNG path')
        try:
            raw = fsg.open_readonly_nofollow(safe_p, max_bytes=MAX_PNG_FILE_BYTES)
        except ValueError as exc:
            if 'exceeds maximum' in str(exc):
                raise ValueError(f'PNG file exceeds safety cap ({MAX_PNG_FILE_BYTES} bytes): {p}') from exc
            raise
        return raw, str(p)
    raise TypeError(f'Expected PNG bytes or file path, got {type(data_or_path).__name__}')


def _unfilter_paeth(row: bytes, above: bytes, bpp: int) -> bytearray:
    """Undo the Paeth filter run by run: about nine in ten bytes of a drawing are just what the filter predicts."""
    stride = len(row)
    out = bytearray(row)
    for c in range(bpp):
        out[c] = (row[c] + above[c]) & 0xFF
    packed = int.from_bytes(above, 'little')
    edges = (packed ^ (packed << (8 * bpp))).to_bytes(stride + bpp, 'little')      # not zero where the row above changes color
    i = stop = bpp
    while i < stride:
        if i >= stop:
            hit = _NOT_ZERO.search(row, i)
            stop = hit.start() // bpp * bpp if hit else stride
        if i < stop:                                                                # predicted exactly from here to `stop`
            left = out[i - bpp:i]
            if left == above[i - bpp:i]:
                out[i:stop] = above[i:stop]
                i = stop
                continue
            hit = _NOT_ZERO.search(edges, i, stop)
            flat = hit.start() // bpp * bpp if hit else stop
            if flat > i:
                out[i:flat] = left * ((flat - i) // bpp)
                i = flat
                continue
        for k in range(i, i + bpp):
            a, b, c = out[k - bpp], above[k], above[k - bpp]
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
            out[k] = (row[k] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        i += bpp
    return out


def _unfilter_scanlines(raw: bytes, width: int, height: int, bpp: int) -> bytearray:
    """Reconstruct raw pixel rows by reversing PNG scanline filters 0..4 (pure stdlib).

    A row is added to another as one big integer, so the per-byte work stays in C.
    """
    stride = width * bpp
    low7, high = int.from_bytes(b'\x7f' * stride, 'little'), int.from_bytes(b'\x80' * stride, 'little')
    full = low7 | high

    def add(a: int, b: int) -> int:
        return ((a & low7) + (b & low7)) ^ ((a ^ b) & high)      # byte by byte, modulo 256

    recon = bytearray()
    prev = bytes(stride)
    for y in range(height):
        start = y * (stride + 1) + 1
        ft, row = raw[start - 1], bytes(raw[start:start + stride])
        if ft == 1:  # Sub: a running sum per channel, doubled up in log2(width) steps
            total, shift = int.from_bytes(row, 'little'), 8 * bpp
            while shift < 8 * stride:
                total, shift = add(total, (total << shift) & full), shift * 2
            row = total.to_bytes(stride, 'little')
        elif ft == 2:  # Up
            row = add(int.from_bytes(row, 'little'), int.from_bytes(prev, 'little')).to_bytes(stride, 'little')
        elif ft == 3:  # Average
            cur = bytearray(row)
            for i in range(stride):
                cur[i] = (cur[i] + (((cur[i - bpp] if i >= bpp else 0) + prev[i]) >> 1)) & 0xFF
            row = bytes(cur)
        elif ft == 4:
            row = bytes(_unfilter_paeth(row, prev, bpp))
        elif ft != 0:
            raise ValueError(f'Unsupported PNG scanline filter type: {ft} at row {y}')
        recon += row
        prev = row
    return recon


def decode_png(
    data_or_path: bytes | bytearray | memoryview | str | os.PathLike[str],
    *,
    max_pixels: int = MAX_PIXELS,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> PngImage:
    """Decode a PNG file or byte buffer into an 8-bit RGBA `PngImage` using pure stdlib.

    Supports 8-bit non-interlaced PNG color types:
      - 0: Grayscale (+ optional tRNS transparent gray)
      - 2: Truecolor RGB (+ optional tRNS transparent RGB)
      - 3: Indexed-color Palette (PLTE + optional tRNS alpha table)
      - 4: Grayscale + Alpha
      - 6: Truecolor RGBA
    """
    data, _ = _read_png_bytes(data_or_path)
    if len(data) < 33 or data[:8] != _PNG_SIGNATURE:
        raise ValueError('Invalid PNG signature or truncated file')

    pos = 8
    total_len = len(data)
    ihdr: tuple[int, int, int, int, int, int, int] | None = None
    plte: bytes | None = None
    trns: bytes | None = None
    idat_parts: list[bytes] = []
    saw_iend = False

    while pos < total_len:
        if pos + 12 > total_len:
            raise ValueError('Truncated PNG chunk header')
        chunk_len, chunk_type = struct.unpack('>I4s', data[pos:pos + 8])
        data_start = pos + 8
        data_end = data_start + chunk_len
        crc_end = data_end + 4
        if crc_end > total_len:
            raise ValueError(f'Truncated PNG chunk {chunk_type!r}')
        payload = data[data_start:data_end]
        stored_crc = struct.unpack('>I', data[data_end:crc_end])[0]
        calc_crc = zlib.crc32(chunk_type)
        calc_crc = zlib.crc32(payload, calc_crc) & 0xFFFFFFFF
        if stored_crc != calc_crc:
            raise ValueError(f'PNG CRC mismatch in chunk {chunk_type!r}')

        if ihdr is None:
            if chunk_type != b'IHDR' or chunk_len != 13:
                raise ValueError('PNG must begin with a valid 13-byte IHDR chunk')
            ihdr = struct.unpack('>IIBBBBB', payload)
        elif chunk_type == b'PLTE':
            if chunk_len == 0 or chunk_len % 3 != 0 or chunk_len > 768:
                raise ValueError(f'Invalid PLTE chunk length: {chunk_len}')
            plte = payload
        elif chunk_type == b'tRNS':
            trns = payload
        elif chunk_type == b'IDAT':
            idat_parts.append(payload)
        elif chunk_type == b'IEND':
            saw_iend = True
            pos = crc_end
            break
        pos = crc_end

    if ihdr is None:
        raise ValueError('Missing IHDR chunk')
    if not saw_iend:
        raise ValueError('Missing IEND chunk')
    if not idat_parts:
        raise ValueError('Missing IDAT image data')

    width, height, bit_depth, color_type, compression, filter_method, interlace = ihdr
    if width <= 0 or height <= 0:
        raise ValueError(f'Invalid PNG dimensions: {width}x{height}')
    if width > MAX_DIMENSION or height > MAX_DIMENSION:
        raise ValueError(f'PNG dimensions {width}x{height} exceed safety cap ({MAX_DIMENSION}px per side)')
    pixel_count = width * height
    if pixel_count > max_pixels:
        raise ValueError(f'PNG pixel count {pixel_count} exceeds safety cap {max_pixels}')
    if compression != 0 or filter_method != 0:
        raise ValueError(f'Unsupported PNG compression/filter method: ({compression}, {filter_method})')
    if interlace != 0:
        raise ValueError(f'Interlaced PNGs are not supported (interlace={interlace})')
    if bit_depth != 8:
        raise ValueError(f'Unsupported PNG bit depth: {bit_depth} (expected 8)')

    bpp_by_type = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    if color_type not in bpp_by_type:
        raise ValueError(f'Unsupported PNG color type: {color_type}')
    bpp = bpp_by_type[color_type]

    expected_raw = height * (1 + width * bpp)
    if expected_raw > max_decompressed_bytes:
        raise ValueError(
            f'PNG raw scanline buffer ({expected_raw} bytes) exceeds safety cap ({max_decompressed_bytes})'
        )

    # Bounded streaming decompression blocks decompression bombs without allocating unbounded RAM
    compressed = b''.join(idat_parts)
    try:
        decomp = zlib.decompressobj()
        raw = decomp.decompress(compressed, expected_raw + 1)
        if decomp.unconsumed_tail or len(raw) > expected_raw:
            raise ValueError('PNG decompressed payload exceeds expected size (possible decompression bomb)')
        tail = decomp.flush()
        if len(raw) + len(tail) > expected_raw:
            raise ValueError('PNG decompressed payload exceeds expected size (possible decompression bomb)')
        raw += tail
    except zlib.error as exc:
        raise ValueError(f'Corrupt PNG zlib stream: {exc}') from exc

    if len(raw) != expected_raw:
        raise ValueError(f'PNG decompressed size mismatch: expected {expected_raw}, got {len(raw)}')

    recon = _unfilter_scanlines(raw, width, height, bpp)

    # Expand reconstructed scanlines into flat RGBA (using C-speed slice / translate ops)
    if color_type == 6:  # RGBA
        rgba = recon
    elif color_type == 2:  # RGB
        rgba = bytearray(pixel_count * 4)
        rgba[0::4] = recon[0::3]
        rgba[1::4] = recon[1::3]
        rgba[2::4] = recon[2::3]
        rgba[3::4] = b'\xff' * pixel_count
        if trns is not None and len(trns) == 6:
            tr, tg, tb = struct.unpack('>HHH', trns)
            tr &= 0xFF
            tg &= 0xFF
            tb &= 0xFF
            for p_idx in range(pixel_count):
                o = p_idx * 4
                if rgba[o] == tr and rgba[o + 1] == tg and rgba[o + 2] == tb:
                    rgba[o + 3] = 0
    elif color_type == 0:  # Grayscale
        rgba = bytearray(pixel_count * 4)
        rgba[0::4] = recon
        rgba[1::4] = recon
        rgba[2::4] = recon
        rgba[3::4] = b'\xff' * pixel_count
        if trns is not None and len(trns) == 2:
            tg = struct.unpack('>H', trns)[0] & 0xFF
            for p_idx in range(pixel_count):
                if recon[p_idx] == tg:
                    rgba[p_idx * 4 + 3] = 0
    elif color_type == 4:  # Grayscale + Alpha
        rgba = bytearray(pixel_count * 4)
        gray = recon[0::2]
        rgba[0::4] = gray
        rgba[1::4] = gray
        rgba[2::4] = gray
        rgba[3::4] = recon[1::2]
    else:  # color_type == 3: Indexed/Palette
        if plte is None:
            raise ValueError('Indexed PNG (color type 3) missing PLTE chunk')
        n_entries = len(plte) // 3
        if recon and max(recon) >= n_entries:
            raise ValueError(f'Palette index {max(recon)} out of range for {n_entries}-entry PLTE')
        lut_r = bytearray(256)
        lut_g = bytearray(256)
        lut_b = bytearray(256)
        lut_a = bytearray([255] * 256)
        for idx in range(n_entries):
            lut_r[idx] = plte[idx * 3]
            lut_g[idx] = plte[idx * 3 + 1]
            lut_b[idx] = plte[idx * 3 + 2]
        if trns is not None:
            if len(trns) > n_entries:
                raise ValueError(f'tRNS length ({len(trns)}) exceeds PLTE entries ({n_entries})')
            for idx, aval in enumerate(trns):
                lut_a[idx] = aval
        idx_bytes = bytes(recon)
        rgba = bytearray(pixel_count * 4)
        rgba[0::4] = idx_bytes.translate(bytes(lut_r))
        rgba[1::4] = idx_bytes.translate(bytes(lut_g))
        rgba[2::4] = idx_bytes.translate(bytes(lut_b))
        rgba[3::4] = idx_bytes.translate(bytes(lut_a))

    return PngImage(width=width, height=height, rgba=rgba)


def _pack_png_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(chunk_type)
    crc = zlib.crc32(payload, crc) & 0xFFFFFFFF
    return struct.pack('>I', len(payload)) + chunk_type + payload + struct.pack('>I', crc)


def encode_png(
    width: int,
    height: int,
    rgba: bytes | bytearray | memoryview,
    *,
    compression_level: int = 6,
) -> bytes:
    """Encode a flat row-major RGBA buffer (`width * height * 4` bytes) into a valid PNG."""
    if width <= 0 or height <= 0:
        raise ValueError(f'Invalid PNG dimensions: {width}x{height}')
    if width > MAX_DIMENSION or height > MAX_DIMENSION:
        raise ValueError(f'PNG dimensions {width}x{height} exceed safety cap ({MAX_DIMENSION}px per side)')
    if width * height > MAX_PIXELS:
        raise ValueError(f'PNG pixel count {width * height} exceeds safety cap {MAX_PIXELS}')
    expected = width * height * 4
    if len(rgba) != expected:
        raise ValueError(f'RGBA buffer length mismatch: expected {expected}, got {len(rgba)}')

    stride = width * 4
    mv = memoryview(rgba)
    scanlines = bytearray(height * (stride + 1))
    dst = 0
    for y in range(height):
        scanlines[dst] = 0  # Filter None
        src = y * stride
        scanlines[dst + 1:dst + 1 + stride] = mv[src:src + stride]
        dst += stride + 1

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(scanlines), level=compression_level)
    return (
        _PNG_SIGNATURE
        + _pack_png_chunk(b'IHDR', ihdr)
        + _pack_png_chunk(b'IDAT', idat)
        + _pack_png_chunk(b'IEND', b'')
    )


# ═══════════════════════════ PIXEL QA INTERNALS ═══════════════════════════

def _channel_delta(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> int:
    dr = c1[0] - c2[0]
    dg = c1[1] - c2[1]
    db = c1[2] - c2[2]
    if dr < 0:
        dr = -dr
    if dg < 0:
        dg = -dg
    if db < 0:
        db = -db
    return dr if (dr >= dg and dr >= db) else (dg if dg >= db else db)


def _modal_rgb(samples: list[tuple[int, int, int]]) -> tuple[tuple[int, int, int], float]:
    """Return `(dominant_rgb, agreement_fraction)` allowing ±4 channel jitter around the mode."""
    if not samples:
        return ((0, 0, 0), 0.0)
    mode = Counter(samples).most_common(1)[0][0]
    mr, mg, mb = mode
    matches = sum(
        1 for r, g, b in samples
        if abs(r - mr) <= 4 and abs(g - mg) <= 4 and abs(b - mb) <= 4
    )
    return mode, matches / len(samples)


@dataclass
class _CanvasFrame:
    """Detected card-frame geometry (Playwright `#fig` rounded border at 1x, 2x, 3x, ...)."""
    framed: bool
    bg_rgb: tuple[int, int, int]
    border_rgb: tuple[int, int, int] | None
    outer_bg_rgb: tuple[int, int, int] | None
    top_b: int
    bot_b: int
    left_b: int
    right_b: int
    corner_pad: int
    transparent_bg: bool = False
    border_px: int = 1
    scale_est: float = 1.0
    pattern_rgbs: tuple[tuple[int, int, int], ...] = ()


def _rgb_between(col: tuple[int, int, int], a: tuple[int, int, int], b: tuple[int, int, int], tol: int = 12) -> bool:
    """Return True when `col` is an anti-aliased blend lying between colors `a` and `b`."""
    return (
        min(a[0], b[0]) - tol <= col[0] <= max(a[0], b[0]) + tol
        and min(a[1], b[1]) - tol <= col[1] <= max(a[1], b[1]) + tol
        and min(a[2], b[2]) - tol <= col[2] <= max(a[2], b[2]) + tol
    )


def _detect_card_frame(img: PngImage) -> _CanvasFrame | None:
    """Detect uniform rounded card frame (e.g. `ve_render.py`'s `#fig` container) at 1x/2x/3x+ DPR.

    Scans inward `0..6` pixels on all 4 sides to measure dynamic border thickness `t_px`
    until pixels transition from uniform border color to uniform interior paper color, then
    scales `corner_pad` proportionally (and verifies rounded-corner extent along the inner
    border row) so HiDPI anti-aliased rounded corners never false-flag edge clipping.
    """
    w, h, rgba = img.width, img.height, img.rgba
    if w < 48 or h < 48:
        return None

    # Require opaque corners (transparent PNGs are frameless by construction)
    corners_alpha = [
        rgba[3],
        rgba[(w - 1) * 4 + 3],
        rgba[((h - 1) * w) * 4 + 3],
        rgba[((h - 1) * w + (w - 1)) * 4 + 3],
    ]
    if min(corners_alpha) < 240:
        return None

    def _row_samples(y: int) -> list[tuple[int, int, int]]:
        x0 = max(16, int(w * 0.20))
        x1 = min(w - 16, int(w * 0.80))
        step = max(1, (x1 - x0) // 64)
        base = y * w * 4
        return [(rgba[base + x * 4], rgba[base + x * 4 + 1], rgba[base + x * 4 + 2]) for x in range(x0, x1, step)]

    def _col_samples(x: int) -> list[tuple[int, int, int]]:
        y0 = max(16, int(h * 0.20))
        y1 = min(h - 16, int(h * 0.80))
        step = max(1, (y1 - y0) // 64)
        return [
            (rgba[(y * w + x) * 4], rgba[(y * w + x) * 4 + 1], rgba[(y * w + x) * 4 + 2])
            for y in range(y0, y1, step)
        ]

    def _side_idx(side: str, k: int) -> int:
        if side == 'top':
            return k
        if side == 'bottom':
            return h - 1 - k
        if side == 'left':
            return k
        return w - 1 - k

    # Dynamic border thickness scan (handles 1px @1x, 2px @2x, 3px @3x, fractional DPR, and 1px subpixel shift)
    detected: dict[str, tuple[int, tuple[int, int, int], tuple[int, int, int], int]] = {}
    for side in ('top', 'bottom', 'left', 'right'):
        sampler = _row_samples if side in ('top', 'bottom') else _col_samples
        dim = h if side in ('top', 'bottom') else w
        max_border = min(6, max(1, dim // 12))
        scan_len = min(max_border + 4, dim // 4)
        if scan_len < 3:
            continue
        stats = [_modal_rgb(sampler(_side_idx(side, k))) for k in range(scan_len)]

        found_side: tuple[int, tuple[int, int, int], tuple[int, int, int], int] | None = None
        for start_k in (0, 1):
            if start_k >= scan_len - 2:
                continue
            b_col, b_frac = stats[start_k]
            if b_frac < 0.82:
                continue
            # Scan inward 1..max_border px until we hit uniform interior paper
            p_end = min(start_k + max_border + 1, scan_len - 1)
            for p_k in range(start_k + 1, p_end):
                p_col, p_frac = stats[p_k]
                if p_frac < 0.82 or _channel_delta(b_col, p_col) < 10:
                    continue
                # Verify interior continues as paper one pixel deeper
                p2_col, p2_frac = stats[p_k + 1]
                if p2_frac < 0.75 or _channel_delta(p2_col, p_col) > 8:
                    continue
                # Confirm every pixel between start_k and p_k is solid border (or 1px AA blend right before paper)
                band_ok = True
                for bk in range(start_k + 1, p_k):
                    m_col, m_frac = stats[bk]
                    if m_frac < 0.75:
                        band_ok = False
                        break
                    if _channel_delta(m_col, b_col) <= 8:
                        continue
                    if bk == p_k - 1 and _rgb_between(m_col, b_col, p_col):
                        continue
                    band_ok = False
                    break
                if band_ok:
                    inner_b_idx = _side_idx(side, p_k - 1)
                    t_px = p_k - start_k
                    found_side = (inner_b_idx, b_col, p_col, t_px)
                    break
            if found_side is not None:
                detected[side] = found_side
                break

    if len(detected) < 3:
        return None

    # Verify consensus border color and paper color across detected sides
    b_cols = [v[1] for v in detected.values()]
    p_cols = [v[2] for v in detected.values()]
    border_rgb, b_agree = _modal_rgb(b_cols)
    paper_rgb, p_agree = _modal_rgb(p_cols)
    if b_agree < 0.75 or p_agree < 0.75 or _channel_delta(border_rgb, paper_rgb) < 10:
        return None

    # Keep only sides agreeing with consensus border & paper
    agreeing = {
        s: (v[0], v[3]) for s, v in detected.items()
        if _channel_delta(v[1], border_rgb) <= 8 and _channel_delta(v[2], paper_rgb) <= 8
    }
    if len(agreeing) < 3:
        return None

    thicknesses = sorted(v[1] for v in agreeing.values())
    border_px = max(1, thicknesses[len(thicknesses) // 2])

    top_b = agreeing['top'][0] if 'top' in agreeing else (border_px - 1)
    bot_b = agreeing['bottom'][0] if 'bottom' in agreeing else (h - border_px)
    left_b = agreeing['left'][0] if 'left' in agreeing else (border_px - 1)
    right_b = agreeing['right'][0] if 'right' in agreeing else (w - border_px)

    # Compute proportional corner_pad and confirm against actual rounded-corner extent on inner paper rows
    base_corner_pad = max(14, int(round(14 * border_px)))
    max_corner_scan = min(max(base_corner_pad + 6 * border_px, 20 * border_px), min(w, h) // 5)
    measured_extents: list[int] = []
    pr, pg, pb = paper_rgb

    def _is_paper_px(px: int, py: int) -> bool:
        idx = (py * w + px) * 4
        return (
            abs(rgba[idx] - pr) <= 6
            and abs(rgba[idx + 1] - pg) <= 6
            and abs(rgba[idx + 2] - pb) <= 6
        )

    for row_y in (top_b + 1, bot_b - 1):
        if not (0 <= row_y < h):
            continue
        for dx in range(1, max_corner_scan + 1):
            px = left_b + dx
            if px < w and _is_paper_px(px, row_y):
                measured_extents.append(dx + max(2, border_px))
                break
        for dx in range(1, max_corner_scan + 1):
            px = right_b - dx
            if px >= 0 and _is_paper_px(px, row_y):
                measured_extents.append(dx + max(2, border_px))
                break

    corner_pad = base_corner_pad
    if measured_extents:
        measured_extents.sort()
        med_ext = measured_extents[len(measured_extents) // 2]
        if med_ext > corner_pad:
            corner_pad = med_ext
    corner_pad = min(corner_pad, max(6, min(w, h) // 4))

    corner_rgbs = [
        (rgba[0], rgba[1], rgba[2]),
        (rgba[(w - 1) * 4], rgba[(w - 1) * 4 + 1], rgba[(w - 1) * 4 + 2]),
        (rgba[((h - 1) * w) * 4], rgba[((h - 1) * w) * 4 + 1], rgba[((h - 1) * w) * 4 + 2]),
        (rgba[((h - 1) * w + (w - 1)) * 4], rgba[((h - 1) * w + (w - 1)) * 4 + 1], rgba[((h - 1) * w + (w - 1)) * 4 + 2]),
    ]
    outer_bg, _ = _modal_rgb(corner_rgbs)

    return _CanvasFrame(
        framed=True,
        bg_rgb=paper_rgb,
        border_rgb=border_rgb,
        outer_bg_rgb=outer_bg,
        top_b=top_b,
        bot_b=bot_b,
        left_b=left_b,
        right_b=right_b,
        corner_pad=corner_pad,
        transparent_bg=False,
        border_px=border_px,
        scale_est=float(border_px),
    )


def _detect_canvas(
    img: PngImage,
    *,
    theme: str,
    expected_bg: str | tuple[int, int, int] | list[int] | None,
) -> tuple[_CanvasFrame, str]:
    """Detect background RGB, framed card geometry, and effective theme (`'light'` | `'dark'`)."""
    w, h, rgba = img.width, img.height, img.rgba
    if theme not in ('auto', 'light', 'dark'):
        raise ValueError(f"theme must be 'auto', 'light', or 'dark', got {theme!r}")

    explicit_bg = _parse_rgb_spec(expected_bg) if expected_bg is not None else None
    frame = _detect_card_frame(img)

    if frame is not None:
        if explicit_bg is not None:
            frame.bg_rgb = explicit_bg
        eff_theme = theme if theme != 'auto' else ('light' if relative_luminance(frame.bg_rgb) > 0.5 else 'dark')
        return frame, eff_theme

    # Frameless or transparent PNG: sample corners
    corner_coords = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    corner_rgba = [img.pixel_at(cx, cy) for cx, cy in corner_coords]
    transparent_corners = sum(1 for _, _, _, a in corner_rgba if a < 16)

    if transparent_corners >= 3:
        # Transparent background PNG
        if explicit_bg is not None:
            bg_rgb = explicit_bg
            eff_theme = theme if theme != 'auto' else ('light' if relative_luminance(bg_rgb) > 0.5 else 'dark')
        else:
            if theme == 'dark':
                bg_rgb = _DEFAULT_DARK_BG
                eff_theme = 'dark'
            elif theme == 'light':
                bg_rgb = _DEFAULT_LIGHT_BG
                eff_theme = 'light'
            else:
                # Infer intended theme from average luminance of opaque foreground pixels
                step_x = max(1, w // 48)
                step_y = max(1, h // 48)
                fg_lums: list[float] = []
                for y in range(0, h, step_y):
                    row = y * w * 4
                    for x in range(0, w, step_x):
                        i = row + x * 4
                        if rgba[i + 3] >= 128:
                            fg_lums.append(relative_luminance((rgba[i], rgba[i + 1], rgba[i + 2])))
                avg_lum = (sum(fg_lums) / len(fg_lums)) if fg_lums else 0.1
                if avg_lum > 0.55:
                    eff_theme = 'dark'
                    bg_rgb = _DEFAULT_DARK_BG
                else:
                    eff_theme = 'light'
                    bg_rgb = _DEFAULT_LIGHT_BG
        return (
            _CanvasFrame(
                framed=False,
                bg_rgb=bg_rgb,
                border_rgb=None,
                outer_bg_rgb=None,
                top_b=-1,
                bot_b=h,
                left_b=-1,
                right_b=w,
                corner_pad=0,
                transparent_bg=True,
            ),
            eff_theme,
        )

    if explicit_bg is not None:
        bg_rgb = explicit_bg
    else:
        # Mode across corners; break ties with edge midpoints so 1 clipped corner never fools detection
        corner_rgbs = [(r, g, b) for r, g, b, _ in corner_rgba]
        counts = Counter(corner_rgbs)
        top_color, top_cnt = counts.most_common(1)[0]
        if top_cnt >= 2:
            bg_rgb = top_color
        else:
            edge_samples = list(corner_rgbs)
            for cx, cy in ((w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)):
                r, g, b, _ = img.pixel_at(cx, cy)
                edge_samples.append((r, g, b))
            bg_rgb, _ = _modal_rgb(edge_samples)

    eff_theme = theme if theme != 'auto' else ('light' if relative_luminance(bg_rgb) > 0.5 else 'dark')
    return (
        _CanvasFrame(
            framed=False,
            bg_rgb=bg_rgb,
            border_rgb=None,
            outer_bg_rgb=None,
            top_b=-1,
            bot_b=h,
            left_b=-1,
            right_b=w,
            corner_pad=0,
            transparent_bg=False,
        ),
        eff_theme,
    )


def _flatten_rgb_over_bg(img: PngImage, bg_rgb: tuple[int, int, int]) -> bytearray:
    """Alpha-composite RGBA image onto opaque `bg_rgb`, returning flat RGB `bytearray` (`w * h * 3`)."""
    pixel_count = img.width * img.height
    rgba = img.rgba
    # Fast C-speed path when image is fully opaque (all alpha == 255)
    alpha_view = rgba[3::4]
    if alpha_view == b'\xff' * pixel_count:
        rgb = bytearray(pixel_count * 3)
        rgb[0::3] = rgba[0::4]
        rgb[1::3] = rgba[1::4]
        rgb[2::3] = rgba[2::4]
        return rgb

    br, bg, bb = bg_rgb
    rgb = bytearray(pixel_count * 3)
    src = 0
    dst = 0
    for _ in range(pixel_count):
        a = rgba[src + 3]
        if a == 255:
            rgb[dst] = rgba[src]
            rgb[dst + 1] = rgba[src + 1]
            rgb[dst + 2] = rgba[src + 2]
        elif a == 0:
            rgb[dst] = br
            rgb[dst + 1] = bg
            rgb[dst + 2] = bb
        else:
            inv = 255 - a
            rgb[dst] = (rgba[src] * a + br * inv) // 255
            rgb[dst + 1] = (rgba[src + 1] * a + bg * inv) // 255
            rgb[dst + 2] = (rgba[src + 2] * a + bb * inv) // 255
        src += 4
        dst += 3
    return rgb


def _detect_periodic_canvas_pattern(
    w: int,
    h: int,
    rgb: bytearray,
    frame: _CanvasFrame,
) -> tuple[tuple[int, int, int], ...]:
    """Detect subtle 2D-periodic canvas background patterns (`dot-grid`, `grid`, `blueprint`).

    Requires a color distinct from `frame.bg_rgb` (`delta >= 4`) with subtle contrast (`<= 2.15:1`)
    that repeats across a regular 2D lattice `(x + P, y)` and `(x, y + P)` for grid periods
    `P in (20, 24) * s_int` (at least 12 independent lattice hits). Real text/shapes/clipping
    never form a full-canvas subtle 2D periodic lattice, so real visual defects remain 100% caught.
    """
    if w < 80 or h < 80:
        return ()
    br, bg, bb = frame.bg_rgb
    w3 = w * 3
    s_int = max(1, int(round(max(1.0, float(getattr(frame, 'scale_est', 1.0))))))
    periods = tuple(p * s_int for p in (20, 24) if p * s_int < min(w, h) // 3)
    if not periods:
        return ()

    ax0 = (frame.left_b + frame.corner_pad) if frame.framed else 4
    ax1 = (frame.right_b - frame.corner_pad) if frame.framed else (w - 5)
    ay0 = (frame.top_b + frame.corner_pad) if frame.framed else 4
    ay1 = (frame.bot_b - frame.corner_pad) if frame.framed else (h - 5)
    if ax1 - ax0 < 60 or ay1 - ay0 < 60:
        return ()

    bg_lum = relative_luminance((br, bg, bb))
    srgb = _SRGB_LINEAR
    hits: Counter[tuple[int, int, int]] = Counter()
    max_p = max(periods)
    period_offsets = tuple((p * 3, p * w3, p * w3 + p * 3) for p in periods)
    scan_ys = list(range(ay0, min(ay0 + 70 * s_int, ay1 - max_p), max(1, s_int)))
    scan_ys += list(range(max(ay0, ay1 - 70 * s_int), ay1 - max_p, max(1, s_int)))
    step_x = max(1, s_int)
    span_px = (ax1 - max_p) - ax0
    if span_px <= 0:
        return ()
    span_b = span_px * 3
    x0_b = ax0 * 3
    bg_row_i = int.from_bytes(bytes((br, bg, bb)) * span_px, 'little')
    mv = memoryview(rgb)
    not_zero = _NOT_ZERO.search
    cr_cache: dict[int, bool] = {}

    for y in scan_ys:
        r0 = y * w3 + x0_b
        diff = int.from_bytes(mv[r0:r0 + span_b], 'little') ^ bg_row_i
        if not diff:
            continue
        dbuf = diff.to_bytes(span_b, 'little')
        pos = 0
        while pos < span_b:
            m = not_zero(dbuf, pos)
            if m is None:
                break
            px_off = m.start() // 3
            if step_x > 1:
                rem = px_off % step_x
                if rem:
                    px_off += step_x - rem
                    if px_off >= span_px:
                        break
                    pos = px_off * 3
                    if not (dbuf[pos] or dbuf[pos + 1] or dbuf[pos + 2]):
                        pos += step_x * 3
                        continue
                else:
                    pos = px_off * 3
            else:
                pos = px_off * 3
            i = r0 + pos
            pos += step_x * 3
            r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
            if abs(r - br) < 4 and abs(g - bg) < 4 and abs(b - bb) < 4:
                continue
            ck = (r << 16) | (g << 8) | b
            ok_cr = cr_cache.get(ck)
            if ok_cr is None:
                lum = 0.2126 * srgb[r] + 0.7152 * srgb[g] + 0.0722 * srgb[b]
                cr = (lum + 0.05) / (bg_lum + 0.05) if lum >= bg_lum else (bg_lum + 0.05) / (lum + 0.05)
                ok_cr = cr <= 2.65
                cr_cache[ck] = ok_cr
            if not ok_cr:
                continue
            for ox, oy, oxy in period_offsets:
                ix = i + ox
                if abs(rgb[ix] - r) <= 5 and abs(rgb[ix + 1] - g) <= 5 and abs(rgb[ix + 2] - b) <= 5:
                    iy = i + oy
                    if abs(rgb[iy] - r) <= 5 and abs(rgb[iy + 1] - g) <= 5 and abs(rgb[iy + 2] - b) <= 5:
                        ixy = i + oxy
                        if abs(rgb[ixy] - r) <= 5 and abs(rgb[ixy + 1] - g) <= 5 and abs(rgb[ixy + 2] - b) <= 5:
                            hits[((r >> 2) << 2, (g >> 2) << 2, (b >> 2) << 2)] += 1
                            break

    if not hits:
        return ()
    kept: list[tuple[int, int, int]] = []
    for col, cnt in hits.most_common(6):
        if cnt < 12:
            break
        if all(_channel_delta(col, prev) > 8 for prev in kept):
            kept.append(col)
        if len(kept) >= 3:
            break
    return tuple(kept)


def _is_pattern_px(col: tuple[int, int, int], bg_rgb: tuple[int, int, int], pat_rgbs: tuple[tuple[int, int, int], ...]) -> bool:
    for pcol in pat_rgbs:
        if _channel_delta(col, pcol) <= 12 or _rgb_between(col, bg_rgb, pcol, tol=8):
            return True
    return False


def _detect_edge_clipping(
    w: int,
    h: int,
    rgb: bytearray,
    frame: _CanvasFrame,
    *,
    delta_tol: int = 12,
) -> list[str]:
    """Inspect outermost 2px perimeter on `top`, `bottom`, `left`, `right` for foreground clipping."""
    br, bg, bb = frame.bg_rgb
    w3 = w * 3
    pat_rgbs = frame.pattern_rgbs

    def _is_fg(i: int) -> bool:
        r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
        dr = r - br
        dg = g - bg
        db = b - bb
        if dr < 0:
            dr = -dr
        if dg < 0:
            dg = -dg
        if db < 0:
            db = -db
        if not (dr >= delta_tol or dg >= delta_tol or db >= delta_tol):
            return False
        if pat_rgbs and _is_pattern_px((r, g, b), (br, bg, bb), pat_rgbs):
            return False
        return True

    def _is_non_frame_fg(i: int) -> bool:
        if not _is_fg(i):
            return False
        if frame.border_rgb is not None:
            if _channel_delta((rgb[i], rgb[i + 1], rgb[i + 2]), frame.border_rgb) <= 14:
                return False
        if frame.outer_bg_rgb is not None:
            if _channel_delta((rgb[i], rgb[i + 1], rgb[i + 2]), frame.outer_bg_rgb) <= 10:
                return False
        return True

    if frame.framed:
        x0 = min(w - 1, frame.left_b + frame.corner_pad)
        x1 = max(x0, frame.right_b - frame.corner_pad)
        y0 = min(h - 1, frame.top_b + frame.corner_pad)
        y1 = max(y0, frame.bot_b - frame.corner_pad)
        top_rows = [y for y in (frame.top_b + 1, frame.top_b + 2) if 0 <= y < h]
        bot_rows = [y for y in (frame.bot_b - 2, frame.bot_b - 1) if 0 <= y < h]
        left_cols = [x for x in (frame.left_b + 1, frame.left_b + 2) if 0 <= x < w]
        right_cols = [x for x in (frame.right_b - 2, frame.right_b - 1) if 0 <= x < w]
        check_fn = _is_non_frame_fg
    else:
        x0, x1 = 0, w - 1
        y0, y1 = 0, h - 1
        top_rows = [y for y in (0, 1) if y < h]
        bot_rows = [y for y in (h - 2, h - 1) if y >= 0]
        left_cols = [x for x in (0, 1) if x < w]
        right_cols = [x for x in (w - 2, w - 1) if x >= 0]
        check_fn = _is_fg

    clipped: list[str] = []

    def _check_rows(rows: list[int]) -> bool:
        hits = 0
        for y in rows:
            row_off = y * w3
            for x in range(x0, x1 + 1):
                if check_fn(row_off + x * 3):
                    hits += 1
                    if hits >= 2:
                        return True
        return False

    def _check_cols(cols: list[int]) -> bool:
        hits = 0
        for y in range(y0, y1 + 1):
            row_off = y * w3
            for x in cols:
                if check_fn(row_off + x * 3):
                    hits += 1
                    if hits >= 2:
                        return True
        return False

    if _check_rows(top_rows):
        clipped.append('top')
    if _check_rows(bot_rows):
        clipped.append('bottom')
    if _check_cols(left_cols):
        clipped.append('left')
    if _check_cols(right_cols):
        clipped.append('right')

    return clipped


def _ink_mask(rgb: bytearray, frame: _CanvasFrame, tol: int) -> bytes:
    """One byte per pixel: 1 where a channel is `tol` or more off the paper color and the color is not the canvas pattern."""
    channels = [bytes(rgb[c::3]) for c in range(3)]
    count = len(channels[0])

    def within(low: Sequence[int], high: Sequence[int]) -> int:
        """The pixels whose three channels all lie in `low..high`, as one integer with a byte per pixel."""
        found = -1
        for values, lo, hi in zip(channels, low, high):
            found &= int.from_bytes(values.translate(bytes(lo <= v <= hi for v in range(256))), 'little')
        return found

    bg = frame.bg_rgb
    skip = within([v - tol + 1 for v in bg], [v + tol - 1 for v in bg])
    for pat in frame.pattern_rgbs:                         # the two boxes of `_is_pattern_px`
        skip |= within([v - 12 for v in pat], [v + 12 for v in pat])
        skip |= within([min(p, v) - 8 for p, v in zip(pat, bg)], [max(p, v) + 8 for p, v in zip(pat, bg)])
    return (int.from_bytes(b'\1' * count, 'little') ^ skip).to_bytes(count, 'little')


def _measure_content_and_balance(
    w: int,
    h: int,
    rgb: bytearray,
    frame: _CanvasFrame,
    *,
    fg_delta_tol: int = 5,
) -> tuple[tuple[int, int, int, int] | None, float, float, float, float, int]:
    """Compute `(content_bbox, whitespace_ratio, content_coverage, balance_x, balance_y, fg_pixels)`.

    Uses `fg_delta_tol = 5` (catching even subtle low-contrast text like `#1A1D24` on `#14171F`)
    while masking out the 1px rounded card border & corners when `frame.framed` is `True`.
    """
    if frame.framed:
        ax0 = min(w - 1, frame.left_b + 2)
        ax1 = max(ax0, frame.right_b - 2)
        ay0 = min(h - 1, frame.top_b + 2)
        ay1 = max(ay0, frame.bot_b - 2)
        cpad = frame.corner_pad
        c_left = frame.left_b + cpad
        c_right = frame.right_b - cpad
        c_top = frame.top_b + cpad
        c_bot = frame.bot_b - cpad
    else:
        ax0, ax1 = 0, w - 1
        ay0, ay1 = 0, h - 1
        c_left = c_top = -1
        c_right = w
        c_bot = h

    active_w = max(1, ax1 - ax0 + 1)
    active_h = max(1, ay1 - ay0 + 1)

    ink = _ink_mask(rgb, frame, fg_delta_tol)
    fg_pixels = 0
    active_pixels = 0
    min_x, min_y = w, h
    max_x, max_y = -1, -1
    for y in range(ay0, ay1 + 1):
        x0, x1 = ax0, ax1
        if frame.framed and (y < c_top or y > c_bot):      # leave out the rounded corners
            x0, x1 = max(ax0, c_left), min(ax1, c_right)
            if x1 < x0:
                continue
        active_pixels += x1 - x0 + 1
        start, end = y * w + x0, y * w + x1 + 1
        found = ink.count(1, start, end)
        if found:
            fg_pixels += found
            min_x = min(min_x, ink.find(1, start) - y * w)
            max_x = max(max_x, ink.rfind(1, start, end) - y * w)
            min_y, max_y = min(min_y, y), y

    active_pixels = max(1, active_pixels)
    whitespace_ratio = round(1.0 - (fg_pixels / active_pixels), 4)

    if max_x < min_x:
        return (None, 1.0, 0.0, 0.0, 0.0, 0)

    bbox = (min_x, min_y, max_x, max_y)
    bbox_area = (max_x - min_x + 1) * (max_y - min_y + 1)
    content_coverage = round(min(1.0, bbox_area / active_pixels), 4)

    margin_left = min_x - ax0
    margin_right = ax1 - max_x
    margin_top = min_y - ay0
    margin_bottom = ay1 - max_y
    balance_x = round((margin_left - margin_right) / active_w, 4)
    balance_y = round((margin_top - margin_bottom) / active_h, 4)

    return (bbox, whitespace_ratio, content_coverage, balance_x, balance_y, fg_pixels)


HACHURE_RUN = 22        # CSS px: at that angle it rises further than a line of text is high, so no letter has such a stroke


def _hachure_probes(row: int, scale: int) -> list[tuple[list[tuple[int, ...]], ...]]:
    """Where a hachure stroke through a pixel goes on: byte offsets for every CSS px, three pixels across, both ways.

    Excalidraw draws hachure 49 degrees up to the right, and adds the normal to it for cross-hatch.
    """
    return [tuple([
        tuple(round(way * t * dx - k * dy) * 3 + round(way * t * dy + k * dx) * row for k in (0, -scale, scale))
        for t in range(scale, scale * (HACHURE_RUN + 1), scale)
    ] for way in (1, -1)) for dx, dy in ((0.656, -0.755), (0.755, 0.656))]


def _hachure_run(rgb: bytearray, i: int, delta: tuple[int, int, int], bg: tuple[int, int, int], probes) -> int:
    """How many CSS px the stroke at byte `i` runs on at a hachure angle, at most `HACHURE_RUN` each way.

    Such strokes are drawn by hand and thinner than a pixel: one may fade to a fifth, and be missing for a pixel.
    """
    c = max(range(3), key=lambda k: abs(delta[k]))
    low, high = sorted((bg[c] + delta[c] * 0.2, bg[c] + delta[c] * 2.5))
    at, end, best = i + c, len(rgb), 0
    for both_ways in probes:
        run = 0
        for steps in both_ways:
            missed = 0
            for across in steps:
                if any(0 <= at + o < end and low <= rgb[at + o] <= high for o in across):
                    run, missed = run + 1, 0
                elif missed:
                    break
                else:
                    missed = 1
        best = max(best, run)
        if best >= HACHURE_RUN:
            break
    return best


def _without_hachure(pale: list[tuple[float, tuple[int, ...], int]]) -> list[float]:
    """Contrast of the pale samples `(contrast, hue, run)` that are no hatching.

    A stroke that runs on is hatching. When a fifth of the strokes of one hue do, it is the hue of a hatched fill, and
    its shorter strokes, at a corner or beside a letter, are hatching too. Of the strokes of letters one in fifty does.
    """
    strokes: dict[tuple[int, ...], list[bool]] = {}
    for _, hue, run in pale:
        strokes.setdefault(hue, []).append(run >= HACHURE_RUN)
    fills = {hue for hue, long in strokes.items() if 5 * sum(long) >= len(long)}
    return [contrast for contrast, hue, run in pale if run < (9 if hue in fills else HACHURE_RUN)]


def _sample_wcag_contrast(
    w: int,
    h: int,
    rgb: bytearray,
    frame: _CanvasFrame,
    content_bbox: tuple[int, int, int, int] | None,
) -> tuple[float, float, float, float, int]:
    """Sample WCAG 2.1 contrast ratios of sharp text/stroke crests against local backgrounds.

    Returns `(p10_contrast, median_contrast, min_contrast, low_contrast_pct, sample_count)`.

    Algorithm:
      1. Primary pass (stroke/glyph ridge-crest detector):
         For candidate pixels inside `content_bbox`, checks horizontal (`x±4`) and vertical (`y±4`)
         flanks. When both opposite flanks agree and are locally flat (representing the true local
         background — including tinted box fills!) and the center pixel is a 2D crest standing out
         from that local background (suppressing anti-aliasing fringe halos), records true WCAG 2.1
         contrast `(L1 + 0.05) / (L2 + 0.05)`. Long unbroken straight guide rules and the strokes of
         hatched fills are excluded geometrically so decorative hatching/dividers do not masquerade
         as unreadable text.
      2. Fallback pass (step-edge local contrast):
         If fewer than 8 ridge samples exist (e.g., tiny images or pure solid-filled blocks with
         no thin strokes), samples local gradient transitions using the ±4px min/max luminance span.
    """
    if content_bbox is None or w < 3 or h < 3:
        return (0.0, 0.0, 0.0, 0.0, 0)

    srgb = _SRGB_LINEAR
    w3 = w * 3
    nbytes = len(rgb)
    pat_rgbs = frame.pattern_rgbs
    fbr, fbg, fbb = frame.bg_rgb

    scale_est = max(1.0, float(getattr(frame, 'scale_est', 1.0)))
    s_int = max(1, int(round(scale_est)))
    d = max(4, int(round(4 * scale_est)))
    pad_d = d + s_int + 1

    bx0, by0, bx1, by1 = content_bbox
    inner_x0 = max(pad_d, frame.left_b + frame.corner_pad if frame.framed else pad_d, bx0)
    inner_x1 = min(w - 1 - pad_d, frame.right_b - frame.corner_pad if frame.framed else w - 1 - pad_d, bx1)
    inner_y0 = max(pad_d, frame.top_b + frame.corner_pad if frame.framed else pad_d, by0)
    inner_y1 = min(h - 1 - pad_d, frame.bot_b - frame.corner_pad if frame.framed else h - 1 - pad_d, by1)

    ratios: list[float] = []
    pale: list[tuple[float, tuple[int, ...], int]] = []

    if inner_x1 >= inner_x0 and inner_y1 >= inner_y0:
        nbrs = (
            -w3 - 3, -w3, -w3 + 3, -3, 3, w3 - 3, w3, w3 + 3,
        )
        slants = _hachure_probes(w3, s_int)

        area = (inner_x1 - inner_x0 + 1) * (inner_y1 - inner_y0 + 1)
        css_area = area / (scale_est * scale_est)
        base_step = 3 if css_area > 450_000 else (2 if css_area > 60_000 else 1)
        step_xy = max(1, int(round(base_step * scale_est)))

        bg_tuple = (fbr, fbg, fbb)
        pat_cache_c: dict[int, bool] = {}
        d3 = d * 3
        dw = d * w3
        axes_steps = ((d3, s_int * 3, w3), (dw, s_int * w3, 3))
        x0_b = inner_x0 * 3
        span_px = inner_x1 - inner_x0 + 1
        span_b = span_px * 3
        mv = memoryview(rgb)
        not_zero = _NOT_ZERO.search
        for y in range(inner_y0, inner_y1 + 1, step_xy):
            r0 = y * w3 + x0_b
            r1 = r0 + span_b
            cur_i = int.from_bytes(mv[r0:r1], 'little')
            diff = (
                (cur_i ^ int.from_bytes(mv[r0 - d3:r1 - d3], 'little'))
                | (cur_i ^ int.from_bytes(mv[r0 + d3:r1 + d3], 'little'))
                | (cur_i ^ int.from_bytes(mv[r0 - dw:r1 - dw], 'little'))
                | (cur_i ^ int.from_bytes(mv[r0 + dw:r1 + dw], 'little'))
            )
            if not diff:
                continue
            dbuf = diff.to_bytes(span_b, 'little')
            pos = 0
            while pos < span_b:
                m = not_zero(dbuf, pos)
                if m is None:
                    break
                px_off = m.start() // 3
                if step_xy > 1:
                    rem = px_off % step_xy
                    if rem:
                        px_off += step_xy - rem
                        if px_off >= span_px:
                            break
                        pos = px_off * 3
                        if not (dbuf[pos] or dbuf[pos + 1] or dbuf[pos + 2]):
                            pos += step_xy * 3
                            continue
                    else:
                        pos = px_off * 3
                else:
                    pos = px_off * 3
                x = inner_x0 + px_off
                i = r0 + pos
                pos += step_xy * 3
                r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
                best_cr = 0.0

                for step, nstep, pstep in axes_steps:
                    il = i - step
                    ir = i + step
                    rl, gl, bl = rgb[il], rgb[il + 1], rgb[il + 2]
                    rr, gr, br_ = rgb[ir], rgb[ir + 1], rgb[ir + 2]

                    # Bit-exact fast skip on flat uniform fills/backgrounds (cdiff == 0 < 5)
                    if r == rl and g == gl and b == bl and r == rr and g == gr and b == br_:
                        continue

                    # Opposite flanks must agree on the same local background
                    if (
                        abs(rl - rr) > 8
                        or abs(gl - gr) > 8
                        or abs(bl - br_) > 8
                    ):
                        continue

                    bgr = (rl + rr) >> 1
                    bgg = (gl + gr) >> 1
                    bgb = (bl + br_) >> 1

                    dr = r - bgr
                    if dr < 0:
                        dr = -dr
                    dg = g - bgg
                    if dg < 0:
                        dg = -dg
                    db = b - bgb
                    if db < 0:
                        db = -db
                    cdiff = dr if (dr >= dg and dr >= db) else (dg if dg >= db else db)
                    if cdiff < 5:
                        continue

                    # Both flanks must be locally flat (avoids gaps between adjacent strokes)
                    il2 = il - nstep
                    ir2 = ir + nstep
                    if (
                        abs(rl - rgb[il2]) > 4
                        or abs(gl - rgb[il2 + 1]) > 4
                        or abs(bl - rgb[il2 + 2]) > 4
                        or abs(rr - rgb[ir2]) > 4
                        or abs(gr - rgb[ir2 + 1]) > 4
                        or abs(br_ - rgb[ir2 + 2]) > 4
                    ):
                        continue

                    if (
                        pat_rgbs
                        and abs(bgr - fbr) <= 8 and abs(bgg - fbg) <= 8 and abs(bgb - fbb) <= 8
                    ):
                        ck = (r << 16) | (g << 8) | b
                        is_pat = pat_cache_c.get(ck)
                        if is_pat is None:
                            is_pat = _is_pattern_px((r, g, b), bg_tuple, pat_rgbs)
                            pat_cache_c[ck] = is_pat
                        if is_pat:
                            continue

                    # 2D ridge-crest check eliminates anti-aliasing fringe halos
                    crest_limit = cdiff + (4 if (cdiff >> 1) > 4 else (cdiff >> 1))
                    is_crest = True
                    for dn in nbrs:
                        j = i + dn
                        nd1 = abs(rgb[j] - bgr)
                        nd2 = abs(rgb[j + 1] - bgg)
                        nd3 = abs(rgb[j + 2] - bgb)
                        if nd1 > crest_limit or nd2 > crest_limit or nd3 > crest_limit:
                            is_crest = False
                            break
                    if not is_crest:
                        continue

                    # Scale "same ink" tolerance proportionally to cdiff so subtle low-contrast text is never skipped
                    same_tol = cdiff // 3
                    if same_tol < 1:
                        same_tol = 1
                    elif same_tol > 10:
                        same_tol = 10

                    # Exclude long continuous horizontal/vertical structural dividers (>= 12 CSS px uniform)
                    ip1 = i - 6 * s_int * pstep
                    ip2 = i + 6 * s_int * pstep
                    if ip1 >= 0 and ip2 + 2 < nbytes:
                        if (
                            abs(rgb[ip1] - r) <= same_tol
                            and abs(rgb[ip1 + 1] - g) <= same_tol
                            and abs(rgb[ip1 + 2] - b) <= same_tol
                            and abs(rgb[ip2] - r) <= same_tol
                            and abs(rgb[ip2 + 1] - g) <= same_tol
                            and abs(rgb[ip2 + 2] - b) <= same_tol
                        ):
                            continue

                    # Exclude isolated 1px-2px vertical dashed guide lines (e.g. sequence lifelines):
                    # vertical segment at fixed x with a gap at y±8..10 AND another matching dash at y±14..24,
                    # plus completely empty background across x±4..8 at y-3, y, y+3 (scaled to DPR)
                    if step == d * 3 and x >= 9 * s_int and x < w - 9 * s_int and y >= 24 * s_int and y < h - 24 * s_int:
                        iu = i - 2 * s_int * w3
                        idn = i + 2 * s_int * w3
                        v_cont = (
                            (abs(rgb[iu] - r) <= same_tol and abs(rgb[iu + 1] - g) <= same_tol and abs(rgb[iu + 2] - b) <= same_tol)
                            or (abs(rgb[idn] - r) <= same_tol and abs(rgb[idn + 1] - g) <= same_tol and abs(rgb[idn + 2] - b) <= same_tol)
                        )
                        if v_cont:
                            # Confirm periodic vertical dash pattern along the exact same column x
                            periodic = False
                            for sign in (-1, 1):
                                g_off = i + sign * 9 * s_int * w3
                                if (
                                    abs(rgb[g_off] - bgr) <= 6
                                    and abs(rgb[g_off + 1] - bgg) <= 6
                                    and abs(rgb[g_off + 2] - bgb) <= 6
                                ):
                                    for d_dist in (15, 18, 21, 24):
                                        d_off = i + sign * d_dist * s_int * w3
                                        if (
                                            abs(rgb[d_off] - r) <= same_tol
                                            and abs(rgb[d_off + 1] - g) <= same_tol
                                            and abs(rgb[d_off + 2] - b) <= same_tol
                                        ):
                                            periodic = True
                                            break
                                if periodic:
                                    break
                            if periodic:
                                iso_v = True
                                for dy_off in (-3 * s_int * w3, 0, 3 * s_int * w3):
                                    row_chk = i + dy_off
                                    for dx_off in (-24 * s_int, -12 * s_int, 12 * s_int, 24 * s_int):
                                        j = row_chk + dx_off
                                        if (
                                            abs(rgb[j] - bgr) > 6
                                            or abs(rgb[j + 1] - bgg) > 6
                                            or abs(rgb[j + 2] - bgb) > 6
                                        ):
                                            iso_v = False
                                            break
                                    if not iso_v:
                                        break
                                if iso_v:
                                    continue

                    lc = 0.2126 * srgb[r] + 0.7152 * srgb[g] + 0.0722 * srgb[b]
                    lb = 0.2126 * srgb[bgr] + 0.7152 * srgb[bgg] + 0.0722 * srgb[bgb]
                    cr = (lc + 0.05) / (lb + 0.05) if lc >= lb else (lb + 0.05) / (lc + 0.05)
                    if cr > best_cr:
                        best_cr = cr
                        best_delta, best_bg = (r - bgr, g - bgg, b - bgb), (bgr, bgg, bgb)

                if best_cr >= 3.0:
                    ratios.append(best_cr)
                elif best_cr > 0.0:
                    top = max(map(abs, best_delta))
                    pale.append((best_cr, tuple(round(4 * v / top) for v in best_delta),
                                 _hachure_run(rgb, i, best_delta, best_bg, slants)))

    # The strokes of a hatched fill are pale on purpose and are no text
    ratios += _without_hachure(pale)

    # Fallback pass for solid-only shapes / small canvases where thin-stroke ridge detector had < 8 hits
    if len(ratios) < 8:
        fx0 = max(1, bx0 - 1)
        fx1 = min(w - 2, bx1 + 1)
        fy0 = max(1, by0 - 1)
        fy1 = min(h - 2, by1 + 1)
        f_area = max(1, (fx1 - fx0 + 1) * (fy1 - fy0 + 1))
        f_step = 2 if f_area > 80_000 else 1
        win_offsets = ((-3, 0), (-1, 0), (0, 0), (1, 0), (3, 0), (0, -3), (0, -1), (0, 1), (0, 3))

        for y in range(fy0, fy1 + 1, f_step):
            row = y * w3
            for x in range(fx0, fx1 + 1, f_step):
                i = row + x * 3
                r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
                ir = i + 3
                id_ = i + w3
                g_right = max(abs(r - rgb[ir]), abs(g - rgb[ir + 1]), abs(b - rgb[ir + 2]))
                g_down = max(abs(r - rgb[id_]), abs(g - rgb[id_ + 1]), abs(b - rgb[id_ + 2]))
                if g_right < 5 and g_down < 5:
                    continue
                lmin = 2.0
                lmax = -1.0
                for dx, dy in win_offsets:
                    nx = x + dx
                    ny = y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        j = ny * w3 + nx * 3
                        lum = 0.2126 * srgb[rgb[j]] + 0.7152 * srgb[rgb[j + 1]] + 0.0722 * srgb[rgb[j + 2]]
                        if lum < lmin:
                            lmin = lum
                        if lum > lmax:
                            lmax = lum
                if lmax >= lmin:
                    ratios.append((lmax + 0.05) / (lmin + 0.05))

    if not ratios:
        return (0.0, 0.0, 0.0, 0.0, 0)

    ratios.sort()
    n = len(ratios)
    p10 = round(ratios[int((n - 1) * 0.10)], 2)
    median = round(ratios[n // 2], 2)
    min_c = round(ratios[0], 2)
    low_cnt = sum(1 for c in ratios if c < 3.0)
    low_pct = round(low_cnt * 100.0 / n, 2)
    return (p10, median, min_c, low_pct, n)


# ═══════════════════════════ VISUAL AUDIT PUBLIC API ═══════════════════════════

@dataclass
class VisualAuditResult:
    """Structured pixel-level visual QA report for a single rendered diagram PNG."""
    path: str | None
    theme: str
    width: int
    height: int
    bg_rgb: tuple[int, int, int]
    content_bbox: tuple[int, int, int, int] | None
    whitespace_ratio: float
    balance_x: float
    balance_y: float
    clipped_edges: list[str]
    p10_contrast: float
    median_contrast: float
    low_contrast_pct: float
    score: int
    issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ok: bool = True
    # Additional diagnostic metrics
    content_coverage: float = 0.0
    min_foreground_contrast: float = 0.0
    contrast_samples: int = 0
    wcag_aa_ok: bool = True
    framed: bool = False

    @property
    def edge_clipping(self) -> bool:
        """True when one or more canvas edges exhibit content clipping."""
        return bool(self.clipped_edges)

    @property
    def balance_offset(self) -> float:
        """Maximum absolute margin imbalance across X and Y axes in `[0.0, 1.0]`."""
        return round(max(abs(self.balance_x), abs(self.balance_y)), 4)

    @property
    def low_contrast_ratio(self) -> float:
        """Fraction (`0.0 .. 1.0`) of sampled strokes below WCAG AA 3.0:1."""
        return round(self.low_contrast_pct / 100.0, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            'path': self.path,
            'theme': self.theme,
            'width': self.width,
            'height': self.height,
            'bg_rgb': list(self.bg_rgb),
            'bg_hex': _rgb_to_hex(self.bg_rgb),
            'content_bbox': list(self.content_bbox) if self.content_bbox is not None else None,
            'whitespace_ratio': self.whitespace_ratio,
            'content_coverage': self.content_coverage,
            'balance_x': self.balance_x,
            'balance_y': self.balance_y,
            'balance_offset': self.balance_offset,
            'clipped_edges': list(self.clipped_edges),
            'edge_clipping': self.edge_clipping,
            'p10_contrast': self.p10_contrast,
            'median_contrast': self.median_contrast,
            'min_foreground_contrast': self.min_foreground_contrast,
            'low_contrast_pct': self.low_contrast_pct,
            'low_contrast_ratio': self.low_contrast_ratio,
            'contrast_samples': self.contrast_samples,
            'wcag_aa_ok': self.wcag_aa_ok,
            'framed': self.framed,
            'score': self.score,
            'issues': list(self.issues),
            'warnings': list(self.warnings),
            'ok': self.ok,
        }


def audit_png(
    path_or_bytes: bytes | bytearray | memoryview | str | os.PathLike[str] | PngImage,
    *,
    theme: str = 'auto',
    expected_bg: str | tuple[int, int, int] | list[int] | None = None,
) -> VisualAuditResult:
    """Run pixel-level visual QA checks on a rendered PNG image."""
    if isinstance(path_or_bytes, PngImage):
        img = path_or_bytes
        src_path: str | None = None
    else:
        raw_bytes, src_path = _read_png_bytes(path_or_bytes)
        img = decode_png(raw_bytes)

    frame, eff_theme = _detect_canvas(img, theme=theme, expected_bg=expected_bg)
    rgb = _flatten_rgb_over_bg(img, frame.bg_rgb)
    frame.pattern_rgbs = _detect_periodic_canvas_pattern(img.width, img.height, rgb, frame)

    clipped_edges = _detect_edge_clipping(img.width, img.height, rgb, frame)
    bbox, ws_ratio, coverage, bal_x, bal_y, fg_pixels = _measure_content_and_balance(
        img.width, img.height, rgb, frame
    )
    p10_c, med_c, min_c, low_pct, n_samples = _sample_wcag_contrast(
        img.width, img.height, rgb, frame, bbox
    )

    issues: list[str] = []
    warnings: list[str] = []
    score = 100
    wcag_aa_ok = True

    # 1. Blank canvas check
    if fg_pixels == 0 or bbox is None:
        issues.append('Canvas is completely blank (zero foreground content pixels detected)')
        score -= 60
        wcag_aa_ok = False
    else:
        # 2. Edge clipping check
        if clipped_edges:
            issues.append(
                f"Edge clipping detected on {', '.join(clipped_edges)} edge(s): "
                f"diagram content touches the canvas boundary"
            )
            score -= min(45, 18 * len(clipped_edges))

        # 3. Real rendered WCAG 2.1 contrast check
        if n_samples > 0:
            if med_c < 3.0 or low_pct >= 50.0 or (low_pct >= 35.0 and p10_c < 2.0):
                wcag_aa_ok = False
                issues.append(
                    f"WCAG AA contrast failure in {eff_theme} theme: "
                    f"median={med_c:.2f}:1, p10={p10_c:.2f}:1, "
                    f"{low_pct:.1f}% of sampled sharp strokes below 3.0:1"
                )
                if med_c < 2.0:
                    score -= 45
                elif med_c < 3.0:
                    score -= 35
                else:
                    score -= 25
            else:
                if low_pct >= 20.0 or (p10_c < 2.5 and low_pct >= 12.0):
                    warnings.append(
                        f"Some low-contrast strokes in {eff_theme} theme "
                        f"(p10={p10_c:.2f}:1, {low_pct:.1f}% below 3.0:1; median={med_c:.2f}:1)"
                    )
                    score -= min(12, max(3, int(low_pct * 0.25)))
                if med_c < 4.5:
                    warnings.append(
                        f"Median foreground contrast ({med_c:.2f}:1) passes 3.0:1 graphical AA "
                        f"but is below 4.5:1 normal-text AA"
                    )
                    score -= 4

        # 4. Whitespace / dead space check
        if (ws_ratio > 0.90 and coverage < 0.25) or ws_ratio > 0.985:
            warnings.append(
                f"Excessive wasted whitespace / dead space "
                f"(whitespace={ws_ratio * 100:.1f}%, content coverage={coverage * 100:.1f}%)"
            )
            score -= 18 if (ws_ratio > 0.97 and coverage < 0.05) else 12

        # 5. Visual margin balance check
        imbalanced_axes: list[str] = []
        if abs(bal_x) > 0.35:
            side = 'left' if bal_x < 0 else 'right'
            imbalanced_axes.append(f'horizontal ({abs(bal_x) * 100:.1f}% shifted {side})')
        if abs(bal_y) > 0.35:
            side = 'top' if bal_y < 0 else 'bottom'
            imbalanced_axes.append(f'vertical ({abs(bal_y) * 100:.1f}% shifted {side})')
        if imbalanced_axes:
            warnings.append(f"Lopsided visual margin balance: {', '.join(imbalanced_axes)}")
            score -= min(18, 10 * len(imbalanced_axes))

    score = max(0, min(100, score))
    return VisualAuditResult(
        path=src_path,
        theme=eff_theme,
        width=img.width,
        height=img.height,
        bg_rgb=frame.bg_rgb,
        content_bbox=bbox,
        whitespace_ratio=ws_ratio,
        balance_x=bal_x,
        balance_y=bal_y,
        clipped_edges=clipped_edges,
        p10_contrast=p10_c,
        median_contrast=med_c,
        low_contrast_pct=low_pct,
        score=score,
        issues=issues,
        warnings=warnings,
        ok=(len(issues) == 0),
        content_coverage=coverage,
        min_foreground_contrast=min_c,
        contrast_samples=n_samples,
        wcag_aa_ok=wcag_aa_ok,
        framed=frame.framed,
    )


def audit_diagram_pair(
    light_png: bytes | bytearray | memoryview | str | os.PathLike[str] | PngImage,
    dark_png: bytes | bytearray | memoryview | str | os.PathLike[str] | PngImage,
) -> dict[str, Any]:
    """Audit both Light and Dark rendered PNGs together and return a combined structured report."""
    light_res = audit_png(light_png, theme='auto')
    dark_res = audit_png(dark_png, theme='auto')

    pair_issues: list[str] = []
    pair_warnings: list[str] = []

    if light_res.theme != 'light':
        pair_issues.append(
            f"Light PNG resolved as dark background ({_rgb_to_hex(light_res.bg_rgb)}); theme may be inverted"
        )
    if dark_res.theme != 'dark':
        pair_issues.append(
            f"Dark PNG resolved as light background ({_rgb_to_hex(dark_res.bg_rgb)}); dark mode may not have applied"
        )
    if (light_res.width, light_res.height) != (dark_res.width, dark_res.height):
        pair_warnings.append(
            f"Light ({light_res.width}x{light_res.height}) and Dark ({dark_res.width}x{dark_res.height}) "
            f"PNG dimensions differ"
        )

    combined_issues = (
        [f'[light] {m}' for m in light_res.issues]
        + [f'[dark] {m}' for m in dark_res.issues]
        + pair_issues
    )
    combined_warnings = (
        [f'[light] {m}' for m in light_res.warnings]
        + [f'[dark] {m}' for m in dark_res.warnings]
        + pair_warnings
    )

    combined_score = int(round((light_res.score + dark_res.score) / 2.0))
    if pair_issues:
        combined_score = max(0, combined_score - 20 * len(pair_issues))
    ok = light_res.ok and dark_res.ok and not pair_issues

    summary = (
        f"{'PASS' if ok else 'FAIL'} | score={combined_score}/100 "
        f"(light={light_res.score}, dark={dark_res.score}) | "
        f"issues={len(combined_issues)}, warnings={len(combined_warnings)}"
    )

    return {
        'ok': ok,
        'score': combined_score,
        'min_score': min(light_res.score, dark_res.score),
        'light': light_res.to_dict(),
        'dark': dark_res.to_dict(),
        'issues': combined_issues,
        'warnings': combined_warnings,
        'summary': summary,
    }


# ═══════════════════════════ VISUAL REGRESSION DIFF ═══════════════════════════

@dataclass
class VisualDiffResult:
    """Pixel-level visual regression comparison between baseline and current PNGs."""
    baseline_path: str | None
    current_path: str | None
    baseline_size: tuple[int, int]
    current_size: tuple[int, int]
    union_size: tuple[int, int]
    size_mismatch: bool
    diff_pixels: int
    total_pixels: int
    diff_pct: float
    mean_abs_error: float
    max_channel_delta: int
    diff_bbox: tuple[int, int, int, int] | None
    channel_tol: int
    max_diff_pct: float
    passed: bool
    diff_image_path: str | None = None
    diff_png_bytes: bytes | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            'baseline_path': self.baseline_path,
            'current_path': self.current_path,
            'baseline_size': list(self.baseline_size),
            'current_size': list(self.current_size),
            'union_size': list(self.union_size),
            'size_mismatch': self.size_mismatch,
            'diff_pixels': self.diff_pixels,
            'total_pixels': self.total_pixels,
            'diff_pct': self.diff_pct,
            'mean_abs_error': self.mean_abs_error,
            'max_channel_delta': self.max_channel_delta,
            'diff_bbox': list(self.diff_bbox) if self.diff_bbox is not None else None,
            'channel_tol': self.channel_tol,
            'max_diff_pct': self.max_diff_pct,
            'passed': self.passed,
            'diff_image_path': self.diff_image_path,
        }


def _dimmed_grayscale_row(rgba: bytearray, start: int, count: int) -> bytearray:
    """Convert `count` RGBA pixels starting at byte offset `start` into 25%-contrast neutral grayscale."""
    out = bytearray(count * 4)
    src = start
    dst = 0
    for _ in range(count):
        lum = (77 * rgba[src] + 150 * rgba[src + 1] + 29 * rgba[src + 2]) >> 8
        g = 192 + ((lum - 128) >> 2)
        out[dst] = g
        out[dst + 1] = g
        out[dst + 2] = g
        out[dst + 3] = 255
        src += 4
        dst += 4
    return out


def _validate_channel_tol(channel_tol: int) -> int:
    if isinstance(channel_tol, bool) or not isinstance(channel_tol, int) or channel_tol < 0:
        raise ValueError(f'channel_tol must be a non-negative integer, got {channel_tol!r}')
    return channel_tol


def _validate_threshold_pct(value: float, *, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0.0
    ):
        raise ValueError(f'{name} must be a non-negative finite number, got {value!r}')
    return float(value)


def visual_diff_png(
    baseline: bytes | bytearray | memoryview | str | os.PathLike[str] | PngImage,
    current: bytes | bytearray | memoryview | str | os.PathLike[str] | PngImage,
    *,
    out_diff_path: str | os.PathLike[str] | None = None,
    channel_tol: int = 8,
    max_diff_pct: float = 0.5,
    emit_diff_bytes: bool = False,
) -> VisualDiffResult:
    """Compare two PNGs pixel-by-pixel and optionally render a highlighted visual diff PNG.

    - Unchanged pixels are dimmed to soft grayscale (~25% contrast) for spatial context.
    - Changed pixels (`max channel delta > channel_tol`) are painted vivid magenta/red (`#FF2E63`).
    - Size-mismatch overhang regions are painted striped amber (`#F59E0B` / `#B45309`).
    """
    channel_tol = _validate_channel_tol(channel_tol)
    max_diff_pct = _validate_threshold_pct(max_diff_pct, name='max_diff_pct')

    safe_out_p: pathlib.Path | None = None
    if out_diff_path is not None:
        safe_out_p = _validate_out_png_path_no_symlinks(out_diff_path)

    raw_a: bytes | None = None
    if isinstance(baseline, PngImage):
        img_a = baseline
        base_path: str | None = None
    else:
        raw_a, base_path = _read_png_bytes(baseline)
        img_a = decode_png(raw_a)

    if isinstance(current, PngImage):
        img_b = current
        curr_path: str | None = None
    else:
        raw_b, curr_path = _read_png_bytes(current)
        if raw_a is not None and raw_a == raw_b:
            img_b = img_a
        else:
            img_b = decode_png(raw_b)

    bw, bh = img_a.width, img_a.height
    cw, ch = img_b.width, img_b.height
    union_w = bw if bw >= cw else cw
    union_h = bh if bh >= ch else ch
    size_mismatch = (bw != cw) or (bh != ch)
    total_pixels = union_w * union_h
    if union_w > MAX_DIMENSION or union_h > MAX_DIMENSION or total_pixels > MAX_PIXELS:
        raise ValueError(
            f'Union diff canvas {union_w}x{union_h} ({total_pixels} pixels) exceeds safety cap '
            f'({MAX_DIMENSION}px per side / {MAX_PIXELS} pixels)'
        )

    need_diff_img = (out_diff_path is not None) or emit_diff_bytes
    diff_buf = bytearray(total_pixels * 4) if need_diff_img else None

    rgba_a = img_a.rgba
    rgba_b = img_b.rgba

    diff_pixels = 0
    abs_err_sum = 0
    max_delta = 0
    min_x, min_y = union_w, union_h
    max_x, max_y = -1, -1

    # Ultra-fast exact-match path when dimensions & raw RGBA bytes are identical
    if not size_mismatch and rgba_a == rgba_b:
        if diff_buf is not None:
            diff_buf[:] = _dimmed_grayscale_row(rgba_b, 0, total_pixels)
    elif not size_mismatch:
        stride = union_w * 4
        for y in range(union_h):
            row_off = y * stride
            row_end = row_off + stride
            if rgba_a[row_off:row_end] == rgba_b[row_off:row_end]:
                if diff_buf is not None:
                    diff_buf[row_off:row_end] = _dimmed_grayscale_row(rgba_b, row_off, union_w)
                continue

            row_min_x = -1
            row_max_x = -1
            for x in range(union_w):
                i = row_off + x * 4
                r1, g1, b1, a1 = rgba_a[i], rgba_a[i + 1], rgba_a[i + 2], rgba_a[i + 3]
                r2, g2, b2, a2 = rgba_b[i], rgba_b[i + 1], rgba_b[i + 2], rgba_b[i + 3]
                dr = r1 - r2
                if dr < 0:
                    dr = -dr
                dg = g1 - g2
                if dg < 0:
                    dg = -dg
                db = b1 - b2
                if db < 0:
                    db = -db
                da = a1 - a2
                if da < 0:
                    da = -da

                abs_err_sum += dr + dg + db + da
                dmax = dr
                if dg > dmax:
                    dmax = dg
                if db > dmax:
                    dmax = db
                if da > dmax:
                    dmax = da
                if dmax > max_delta:
                    max_delta = dmax

                if dmax > channel_tol:
                    diff_pixels += 1
                    if row_min_x == -1:
                        row_min_x = x
                    row_max_x = x
                    if diff_buf is not None:
                        diff_buf[i:i + 4] = _DIFF_CHANGED_RGBA
                elif diff_buf is not None:
                    lum = (77 * r2 + 150 * g2 + 29 * b2) >> 8
                    gv = 192 + ((lum - 128) >> 2)
                    diff_buf[i] = gv
                    diff_buf[i + 1] = gv
                    diff_buf[i + 2] = gv
                    diff_buf[i + 3] = 255

            if row_min_x != -1:
                if row_min_x < min_x:
                    min_x = row_min_x
                if row_max_x > max_x:
                    max_x = row_max_x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    else:
        # Union-canvas comparison with striped amber rendering for mismatched overhang regions
        min_w = bw if bw < cw else cw
        min_h = bh if bh < ch else ch
        for y in range(union_h):
            in_both_y = y < min_h
            row_out = y * union_w * 4
            row_a = y * bw * 4
            row_b = y * cw * 4
            row_min_x = -1
            row_max_x = -1

            for x in range(union_w):
                out_i = row_out + x * 4
                if in_both_y and x < min_w:
                    ia = row_a + x * 4
                    ib = row_b + x * 4
                    r1, g1, b1, a1 = rgba_a[ia], rgba_a[ia + 1], rgba_a[ia + 2], rgba_a[ia + 3]
                    r2, g2, b2, a2 = rgba_b[ib], rgba_b[ib + 1], rgba_b[ib + 2], rgba_b[ib + 3]
                    dr = abs(r1 - r2)
                    dg = abs(g1 - g2)
                    db = abs(b1 - b2)
                    da = abs(a1 - a2)
                    abs_err_sum += dr + dg + db + da
                    dmax = max(dr, dg, db, da)
                    if dmax > max_delta:
                        max_delta = dmax
                    if dmax > channel_tol:
                        diff_pixels += 1
                        if row_min_x == -1:
                            row_min_x = x
                        row_max_x = x
                        if diff_buf is not None:
                            diff_buf[out_i:out_i + 4] = _DIFF_CHANGED_RGBA
                    elif diff_buf is not None:
                        lum = (77 * r2 + 150 * g2 + 29 * b2) >> 8
                        gv = 192 + ((lum - 128) >> 2)
                        diff_buf[out_i] = gv
                        diff_buf[out_i + 1] = gv
                        diff_buf[out_i + 2] = gv
                        diff_buf[out_i + 3] = 255
                else:
                    diff_pixels += 1
                    abs_err_sum += 255 * 4
                    max_delta = 255
                    if row_min_x == -1:
                        row_min_x = x
                    row_max_x = x
                    if diff_buf is not None:
                        stripe = ((x + y) >> 3) & 1
                        diff_buf[out_i:out_i + 4] = (
                            _DIFF_MISMATCH_A_RGBA if stripe == 0 else _DIFF_MISMATCH_B_RGBA
                        )

            if row_min_x != -1:
                if row_min_x < min_x:
                    min_x = row_min_x
                if row_max_x > max_x:
                    max_x = row_max_x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y

    diff_pct = round(diff_pixels * 100.0 / max(1, total_pixels), 4)
    mean_abs_error = round(abs_err_sum / max(1, total_pixels * 4), 4)
    diff_bbox = (min_x, min_y, max_x, max_y) if max_x >= min_x else None
    passed = (diff_pct <= max_diff_pct) and (not size_mismatch)

    diff_png_bytes: bytes | None = None
    diff_image_path: str | None = None
    if diff_buf is not None:
        encoded = encode_png(union_w, union_h, diff_buf)
        if out_diff_path is not None and safe_out_p is not None:
            safe_out_p = _validate_out_png_path_no_symlinks(out_diff_path)
            safe_out_p.parent.mkdir(parents=True, exist_ok=True)
            _fs_guard().atomic_write_bytes_nofollow(safe_out_p, encoded)
            diff_image_path = str(pathlib.Path(out_diff_path))
        if emit_diff_bytes:
            diff_png_bytes = encoded

    return VisualDiffResult(
        baseline_path=base_path,
        current_path=curr_path,
        baseline_size=(bw, bh),
        current_size=(cw, ch),
        union_size=(union_w, union_h),
        size_mismatch=size_mismatch,
        diff_pixels=diff_pixels,
        total_pixels=total_pixels,
        diff_pct=diff_pct,
        mean_abs_error=mean_abs_error,
        max_channel_delta=max_delta,
        diff_bbox=diff_bbox,
        channel_tol=channel_tol,
        max_diff_pct=max_diff_pct,
        passed=passed,
        diff_image_path=diff_image_path,
        diff_png_bytes=diff_png_bytes,
    )


# ═══════════════════════════ REPORT FORMATTERS ═══════════════════════════

def format_visual_audit(
    result: VisualAuditResult | dict[str, Any],
    *,
    as_json: bool = False,
) -> str:
    """Format a `VisualAuditResult` or `audit_diagram_pair()` dict as text or JSON."""
    if isinstance(result, VisualAuditResult):
        data = result.to_dict()
        is_pair = False
    elif isinstance(result, dict):
        data = result
        is_pair = ('light' in result and 'dark' in result)
    else:
        raise TypeError(f'Expected VisualAuditResult or dict, got {type(result).__name__}')

    if as_json:
        return json.dumps(data, indent=2, ensure_ascii=False)

    if is_pair:
        mark = '✓' if data.get('ok') else '✗'
        lines = [f"{mark} Visual QA Pair: {data.get('summary', '')}"]
        for key in ('light', 'dark'):
            sub = data[key]
            smark = '✓' if sub.get('ok') else '✗'
            clipped = ', '.join(sub.get('clipped_edges') or []) or 'none'
            lines.append(
                f"  {smark} {key.upper():5s} {sub['width']}x{sub['height']} "
                f"bg={sub['bg_hex']} score={sub['score']}/100 "
                f"whitespace={sub['whitespace_ratio'] * 100:.1f}% "
                f"contrast(p10/med)={sub['p10_contrast']:.2f}/{sub['median_contrast']:.2f} "
                f"low(<3:1)={sub['low_contrast_pct']:.1f}% clipped={clipped}"
            )
        for iss in data.get('issues') or []:
            lines.append(f'  ✗ {iss}')
        for warn in data.get('warnings') or []:
            lines.append(f'  • {warn}')
        return '\n'.join(lines)

    mark = '✓' if data['ok'] else '✗'
    label = data.get('path') or '<in-memory PNG>'
    clipped = ', '.join(data['clipped_edges']) if data['clipped_edges'] else 'none'
    bbox_str = str(tuple(data['content_bbox'])) if data['content_bbox'] is not None else 'none'
    lines = [
        f"{mark} Visual QA ({data['theme']}): {label}",
        f"  Size: {data['width']}x{data['height']} | BG: {data['bg_hex']} | Score: {data['score']}/100",
        f"  Content bbox: {bbox_str} | Coverage: {data['content_coverage'] * 100:.1f}% | "
        f"Whitespace: {data['whitespace_ratio'] * 100:.1f}% | "
        f"Balance(x,y): ({data['balance_x']:+.2f}, {data['balance_y']:+.2f})",
        f"  Contrast: p10={data['p10_contrast']:.2f}:1 | median={data['median_contrast']:.2f}:1 | "
        f"low(<3:1)={data['low_contrast_pct']:.1f}% ({data['contrast_samples']} samples) | "
        f"Clipped: {clipped}",
    ]
    for iss in data.get('issues') or []:
        lines.append(f'  ✗ {iss}')
    for warn in data.get('warnings') or []:
        lines.append(f'  • {warn}')
    return '\n'.join(lines)


def format_visual_diff(
    result: VisualDiffResult,
    *,
    as_json: bool = False,
) -> str:
    """Format a `VisualDiffResult` as human-readable text or JSON."""
    data = result.to_dict()
    if as_json:
        return json.dumps(data, indent=2, ensure_ascii=False)

    mark = '✓ PASS' if result.passed else '✗ FAIL'
    base_label = result.baseline_path or '<baseline>'
    curr_label = result.current_path or '<current>'
    bw, bh = result.baseline_size
    cw, ch = result.current_size
    size_info = (
        f'{bw}x{bh} vs {cw}x{ch} (SIZE MISMATCH; union {result.union_size[0]}x{result.union_size[1]})'
        if result.size_mismatch
        else f'{bw}x{bh}'
    )
    bbox_str = str(result.diff_bbox) if result.diff_bbox is not None else 'none'
    lines = [
        f'{mark} Visual Diff: {base_label} -> {curr_label}',
        f'  Dimensions: {size_info}',
        f'  Diff pixels: {result.diff_pixels}/{result.total_pixels} ({result.diff_pct:.4f}%, '
        f'limit <= {result.max_diff_pct:.4f}%, channel_tol={result.channel_tol})',
        f'  Error: mean_abs_error={result.mean_abs_error:.4f} | max_channel_delta={result.max_channel_delta} | '
        f'diff_bbox={bbox_str}',
    ]
    if result.diff_image_path:
        lines.append(f'  Diff image: {result.diff_image_path}')
    return '\n'.join(lines)


# ═══════════════════════════ BATCH DIRECTORY DIFF & CLI ═══════════════════════════

def _collect_png_files_no_symlinks(root_dir: pathlib.Path, *, label: str) -> dict[str, pathlib.Path]:
    """Recursively discover `*.png` files under `root_dir`, rejecting symlink dirs and files."""
    fsg = _fs_guard()
    found: dict[str, pathlib.Path] = {}
    for cur_root, dirnames, filenames in os.walk(str(root_dir), followlinks=False):
        cur_p = pathlib.Path(cur_root)
        # Reject any symlinked subdirectory inside the scan tree
        safe_dirs: list[str] = []
        for dname in sorted(dirnames):
            dp = cur_p / dname
            try:
                st = os.lstat(dp)
            except OSError as exc:
                raise ValueError(f'Unsafe {label} directory entry ({dp}): {exc}') from exc
            if stat.S_ISLNK(st.st_mode):
                raise ValueError(f'Refusing to traverse symlink in {label}: {dp}')
            safe_dirs.append(dname)
        dirnames[:] = safe_dirs

        for fname in sorted(filenames):
            if not fname.lower().endswith('.png'):
                continue
            fp = cur_p / fname
            safe_fp = fsg.validate_no_symlink_path(fp, root_dir=root_dir, label=f'{label} PNG')
            rel = safe_fp.relative_to(root_dir).as_posix()
            found[rel] = safe_fp
    return found


def _render_diff_dirs_markdown(report: dict[str, Any]) -> str:
    """Render a concise GitHub-flavored Markdown summary for `visual_diff_dirs()`."""
    status = 'PASS' if report['ok'] else 'FAIL'
    lines = [
        f"# Visual Regression Diff Summary ({status})",
        '',
        f"- **Baseline:** `{report['baseline_dir']}`",
        f"- **Candidate:** `{report['candidate_dir']}`",
        f"- **Threshold:** `<= {report['fail_threshold_pct']:.4f}%` (channel_tol={report['channel_tol']})",
        f"- **Compared:** {report['total_compared']} | **Changed:** {report['changed_count']} | "
        f"**Failed:** {report['failed_count']}",
        f"- **Max diff:** {report['max_diff_pct']:.4f}% | **Mean diff:** {report['mean_diff_pct']:.4f}%",
        '',
    ]
    if report['missing_in_candidate']:
        lines.append('## Missing in Candidate')
        lines.append('')
        for name in report['missing_in_candidate']:
            lines.append(f'- `{name}`')
        lines.append('')
    if report['added_in_candidate']:
        lines.append('## Added in Candidate')
        lines.append('')
        for name in report['added_in_candidate']:
            lines.append(f'- `{name}`')
        lines.append('')
    if report['results']:
        lines.extend([
            '## Compared Images',
            '',
            '| Image | Status | Diff % | Diff Pixels | Max Delta | Size Mismatch | Diff Artifact |',
            '| --- | --- | ---: | ---: | ---: | :---: | --- |',
        ])
        out_root = pathlib.Path(report['out_diff_dir']) if report.get('out_diff_dir') else None
        for row in report['results']:
            st_lbl = 'PASS' if row['passed'] else 'FAIL'
            raw_art = row.get('diff_image_path')
            if raw_art:
                art_p = pathlib.Path(raw_art)
                if out_root is not None:
                    try:
                        art = art_p.relative_to(out_root).as_posix()
                    except ValueError:
                        try:
                            art = art_p.resolve().relative_to(out_root.resolve()).as_posix()
                        except ValueError:
                            art = art_p.name
                else:
                    art = art_p.name
            else:
                art = '—'
            lines.append(
                f"| `{row['name']}` | {st_lbl} | {row['diff_pct']:.4f}% | "
                f"{row['diff_pixels']}/{row['total_pixels']} | {row['max_channel_delta']} | "
                f"{'yes' if row['size_mismatch'] else 'no'} | `{art}` |"
            )
        lines.append('')
    return '\n'.join(lines)


def visual_diff_dirs(
    baseline_dir: str | os.PathLike[str],
    candidate_dir: str | os.PathLike[str],
    *,
    out_diff_dir: str | os.PathLike[str] | None = None,
    channel_tol: int = 8,
    fail_threshold_pct: float = 0.5,
) -> dict[str, Any]:
    """Batch-compare all matching `*.png` files across `baseline_dir` and `candidate_dir`.

    Validates all input and output paths with `ve_fs_guard.validate_no_symlink_path()`.
    When `out_diff_dir` is provided, writes per-image `<stem>-diff.png` highlight images,
    `visual-diff-report.json`, and `visual-diff-summary.md` atomically without following symlinks.
    """
    channel_tol = _validate_channel_tol(channel_tol)
    fail_threshold_pct = _validate_threshold_pct(fail_threshold_pct, name='fail_threshold_pct')

    fsg = _fs_guard()
    safe_base = fsg.validate_no_symlink_path(baseline_dir, label='baseline_dir')
    safe_cand = fsg.validate_no_symlink_path(candidate_dir, label='candidate_dir')
    if not safe_base.exists():
        raise FileNotFoundError(f'baseline_dir does not exist: {baseline_dir}')
    if not safe_base.is_dir():
        raise ValueError(f'baseline_dir is not a directory: {baseline_dir}')
    if not safe_cand.exists():
        raise FileNotFoundError(f'candidate_dir does not exist: {candidate_dir}')
    if not safe_cand.is_dir():
        raise ValueError(f'candidate_dir is not a directory: {candidate_dir}')

    safe_out: pathlib.Path | None = None
    if out_diff_dir is not None:
        safe_out = fsg.validate_no_symlink_path(out_diff_dir, label='out_diff_dir')
        if safe_out.exists() and not safe_out.is_dir():
            raise ValueError(f'out_diff_dir is not a directory: {out_diff_dir}')

    base_files = _collect_png_files_no_symlinks(safe_base, label='baseline_dir')
    cand_files = _collect_png_files_no_symlinks(safe_cand, label='candidate_dir')

    matched_names = sorted(base_files.keys() & cand_files.keys())
    missing_in_candidate = sorted(base_files.keys() - cand_files.keys())
    added_in_candidate = sorted(cand_files.keys() - base_files.keys())

    if safe_out is not None:
        safe_out.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    changed_count = 0
    failed_count = 0
    diff_pcts: list[float] = []

    for rel_name in matched_names:
        base_p = base_files[rel_name]
        cand_p = cand_files[rel_name]
        diff_out_p: pathlib.Path | None = None
        if safe_out is not None:
            rel_p = pathlib.Path(rel_name)
            diff_out_p = fsg.validate_no_symlink_path(
                safe_out / rel_p.with_name(f'{rel_p.stem}-diff.png'),
                root_dir=safe_out,
                label='out_diff_dir PNG',
            )
        res = visual_diff_png(
            base_p,
            cand_p,
            out_diff_path=diff_out_p,
            channel_tol=channel_tol,
            max_diff_pct=fail_threshold_pct,
        )
        entry = res.to_dict()
        entry['name'] = rel_name
        results.append(entry)
        diff_pcts.append(res.diff_pct)
        if res.diff_pixels > 0 or res.size_mismatch:
            changed_count += 1
        if not res.passed:
            failed_count += 1

    total_compared = len(matched_names)
    max_diff_pct = round(max(diff_pcts), 4) if diff_pcts else 0.0
    mean_diff_pct = round(sum(diff_pcts) / len(diff_pcts), 4) if diff_pcts else 0.0
    ok = (failed_count == 0) and (len(missing_in_candidate) == 0)

    report: dict[str, Any] = {
        'ok': ok,
        'baseline_dir': str(safe_base),
        'candidate_dir': str(safe_cand),
        'out_diff_dir': str(safe_out) if safe_out is not None else None,
        'channel_tol': channel_tol,
        'fail_threshold_pct': fail_threshold_pct,
        'total_compared': total_compared,
        'changed_count': changed_count,
        'failed_count': failed_count,
        'max_diff_pct': max_diff_pct,
        'mean_diff_pct': mean_diff_pct,
        'missing_in_candidate': missing_in_candidate,
        'added_in_candidate': added_in_candidate,
        'results': results,
        'report_json_path': None,
        'summary_md_path': None,
    }

    if safe_out is not None:
        report_json_p = fsg.validate_no_symlink_path(
            safe_out / 'visual-diff-report.json', root_dir=safe_out, label='visual-diff-report.json',
        )
        summary_md_p = fsg.validate_no_symlink_path(
            safe_out / 'visual-diff-summary.md', root_dir=safe_out, label='visual-diff-summary.md',
        )
        report['report_json_path'] = str(report_json_p)
        report['summary_md_path'] = str(summary_md_p)
        fsg.atomic_write_text_nofollow(
            report_json_p, json.dumps(report, indent=2, ensure_ascii=False) + '\n',
        )
        fsg.atomic_write_text_nofollow(
            summary_md_p, _render_diff_dirs_markdown(report),
        )

    return report


def format_visual_diff_dirs(
    report: dict[str, Any],
    *,
    as_json: bool = False,
) -> str:
    """Format a `visual_diff_dirs()` report dict as human-readable text or JSON."""
    if as_json:
        return json.dumps(report, indent=2, ensure_ascii=False)

    mark = '✓ PASS' if report.get('ok') else '✗ FAIL'
    lines = [
        f"{mark} Batch Visual Diff: {report['baseline_dir']} -> {report['candidate_dir']}",
        f"  Compared: {report['total_compared']} | Changed: {report['changed_count']} | "
        f"Failed: {report['failed_count']} | Missing: {len(report['missing_in_candidate'])} | "
        f"Added: {len(report['added_in_candidate'])}",
        f"  Diff %: max={report['max_diff_pct']:.4f}% | mean={report['mean_diff_pct']:.4f}% | "
        f"limit <= {report['fail_threshold_pct']:.4f}% (channel_tol={report['channel_tol']})",
    ]
    for row in report.get('results') or []:
        rmark = '✓' if row['passed'] else '✗'
        extra = ' [SIZE MISMATCH]' if row.get('size_mismatch') else ''
        lines.append(
            f"  {rmark} {row['name']}: {row['diff_pct']:.4f}% "
            f"({row['diff_pixels']}/{row['total_pixels']} px, max_delta={row['max_channel_delta']}){extra}"
        )
    for miss in report.get('missing_in_candidate') or []:
        lines.append(f'  ✗ missing in candidate: {miss}')
    for add in report.get('added_in_candidate') or []:
        lines.append(f'  • added in candidate: {add}')
    if report.get('report_json_path'):
        lines.append(f"  Report JSON: {report['report_json_path']}")
    if report.get('summary_md_path'):
        lines.append(f"  Summary MD:  {report['summary_md_path']}")
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    """Standalone CLI entry point for batch directory diff, single visual diff, and Visual QA audits."""
    parser = argparse.ArgumentParser(
        prog='ve_visual_qa.py',
        description='Pure-stdlib pixel-level Visual QA audit and batch PNG regression diff tool.',
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        '--visual-diff-dir',
        nargs=2,
        metavar=('BASELINE_DIR', 'CANDIDATE_DIR'),
        help='Compare all matching *.png files across two directories.',
    )
    mode.add_argument(
        '--visual-diff',
        nargs=2,
        metavar=('BASELINE_PNG', 'CANDIDATE_PNG'),
        help='Compare two PNG images pixel-by-pixel.',
    )
    mode.add_argument(
        '--audit-pair',
        nargs=2,
        metavar=('LIGHT_PNG', 'DARK_PNG'),
        help='Run Visual QA on a Light/Dark PNG pair.',
    )
    mode.add_argument(
        '--audit',
        metavar='PNG',
        help='Run Visual QA on a single PNG image.',
    )

    parser.add_argument('--out-diff-dir', default=None, help='Output directory for batch diff PNGs and reports.')
    parser.add_argument('--out-diff', default=None, help='Output path for single-pair diff PNG.')
    parser.add_argument('--threshold', type=float, default=0.5, help='Max allowed diff percentage (default: 0.5).')
    parser.add_argument('--channel-tol', type=int, default=8, help='Per-channel RGB/A tolerance (default: 8).')
    parser.add_argument('--theme', choices=('auto', 'light', 'dark'), default='auto', help='Theme for --audit.')
    parser.add_argument('--json', dest='as_json', action='store_true', help='Emit machine-readable JSON output.')

    args = parser.parse_args(argv)
    try:
        if args.visual_diff_dir:
            base_dir, cand_dir = args.visual_diff_dir
            report = visual_diff_dirs(
                base_dir,
                cand_dir,
                out_diff_dir=args.out_diff_dir,
                channel_tol=args.channel_tol,
                fail_threshold_pct=args.threshold,
            )
            print(format_visual_diff_dirs(report, as_json=args.as_json))
            return 0 if report['ok'] else 1

        if args.visual_diff:
            base_png, cand_png = args.visual_diff
            res = visual_diff_png(
                base_png,
                cand_png,
                out_diff_path=args.out_diff,
                channel_tol=args.channel_tol,
                max_diff_pct=args.threshold,
            )
            print(format_visual_diff(res, as_json=args.as_json))
            return 0 if res.passed else 1

        if args.audit_pair:
            light_png, dark_png = args.audit_pair
            pair_rep = audit_diagram_pair(light_png, dark_png)
            print(format_visual_audit(pair_rep, as_json=args.as_json))
            return 0 if pair_rep['ok'] else 1

        single_rep = audit_png(args.audit, theme=args.theme)
        print(format_visual_audit(single_rep, as_json=args.as_json))
        return 0 if single_rep.ok else 1
    except (ValueError, FileNotFoundError, OSError) as exc:
        if args.as_json:
            print(json.dumps({'ok': False, 'error': str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f'✗ {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
