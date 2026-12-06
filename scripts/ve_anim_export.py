"""Pure-Python stdlib APNG and GIF89a animation encoders (`--steps-apng` / `--steps-gif`).

100% Python 3.11+ standard library ONLY (`collections`, `dataclasses`, `importlib`, `math`,
`os`, `pathlib`, `struct`, `sys`, `typing`, `zlib`) -- ZERO Pillow, ffmpeg, numpy, or external
dependencies.

Capabilities:
  - Self-contained, decompression-bomb-safe pure-stdlib PNG RGBA decoder (`decode_png`)
    supporting 8-bit non-interlaced Grayscale (0), RGB (2), Indexed/Palette (3 + PLTE/tRNS),
    Grayscale+Alpha (4), and RGBA (6) across all 5 PNG scanline filters (None, Sub, Up,
    Average, Paeth).
  - True W3C RGBA APNG encoder (`encode_apng`, `encode_apng_bytes`) emitting valid PNG
    signature, `IHDR`, `acTL`, `fcTL`, `IDAT`, `fdAT`, and `IEND` chunks with IEEE CRC32s
    and automatic canvas normalization when frames differ in dimensions.
  - True CompuServe GIF89a encoder (`encode_gif`, `encode_gif_bytes`) with NETSCAPE2.0
    loop extension, exact-or-weighted-median-cut <=256-color palette quantization tuned for
    crisp diagrams, Graphic Control Extension frame delays and transparency, and variable-width
    LSB-first LZW bitstream compression with 4096-entry dictionary reset.
  - All file reads and atomic writes route through sibling `ve_fs_guard` (`O_NOFOLLOW`,
    symlink rejection, optional `root_dir` confinement).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
import importlib
import math
import os
import pathlib
import struct
import sys
import zlib

__all__ = [
    'MAX_DECOMPRESSED_BYTES',
    'MAX_DIMENSION',
    'MAX_FRAMES',
    'MAX_PIXELS',
    'MAX_PNG_FILE_BYTES',
    'RgbaFrame',
    'decode_png',
    'encode_apng',
    'encode_apng_bytes',
    'encode_gif',
    'encode_gif_bytes',
]

_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_GIF89A_HEADER = b'GIF89a'

# Safety caps against memory exhaustion / decompression bombs
MAX_FRAMES = 256
MAX_DIMENSION = 16_384
MAX_PIXELS = 16_000_000
MAX_PNG_FILE_BYTES = 32 * 1024 * 1024
MAX_DECOMPRESSED_BYTES = MAX_PIXELS * 4 + 65_536


@dataclass
class RgbaFrame:
    """Decoded 8-bit RGBA frame stored as flat row-major `bytearray` (`width * height * 4`)."""

    width: int
    height: int
    rgba: bytearray


def _fs_guard():
    """Load sibling pure-stdlib `ve_fs_guard` without non-stdlib static imports."""
    mod = sys.modules.get('ve_fs_guard')
    if mod is not None:
        return mod
    scr_dir = str(pathlib.Path(__file__).resolve().parent)
    if scr_dir not in sys.path:
        sys.path.insert(0, scr_dir)
    return importlib.import_module('ve_fs_guard')


def _pack_png_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(chunk_type)
    crc = zlib.crc32(payload, crc) & 0xFFFFFFFF
    return struct.pack('>I', len(payload)) + chunk_type + payload + struct.pack('>I', crc)


def _unfilter_scanlines(raw: bytes, width: int, height: int, bpp: int) -> bytearray:
    """Reverse PNG scanline filters 0..4 (None, Sub, Up, Average, Paeth)."""
    stride = width * bpp
    recon = bytearray(height * stride)
    prev = bytearray(stride)
    mv = memoryview(raw)
    for y in range(height):
        src = y * (stride + 1)
        ft = raw[src]
        src += 1
        off = y * stride
        if ft == 0:
            recon[off:off + stride] = mv[src:src + stride]
            prev = recon[off:off + stride]
        elif ft == 1:
            cur = bytearray(mv[src:src + stride])
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
            recon[off:off + stride] = cur
            prev = cur
        elif ft == 2:
            cur = bytearray(mv[src:src + stride])
            for i in range(stride):
                cur[i] = (cur[i] + prev[i]) & 0xFF
            recon[off:off + stride] = cur
            prev = cur
        elif ft == 3:
            cur = bytearray(mv[src:src + stride])
            for i in range(bpp):
                cur[i] = (cur[i] + (prev[i] >> 1)) & 0xFF
            for i in range(bpp, stride):
                cur[i] = (cur[i] + ((cur[i - bpp] + prev[i]) >> 1)) & 0xFF
            recon[off:off + stride] = cur
            prev = cur
        elif ft == 4:
            cur = bytearray(mv[src:src + stride])
            for i in range(bpp):
                cur[i] = (cur[i] + prev[i]) & 0xFF
            for i in range(bpp, stride):
                a = cur[i - bpp]
                b = prev[i]
                c = prev[i - bpp]
                pa = b - c
                pb = a - c
                pc = pa + pb
                if pa < 0:
                    pa = -pa
                if pb < 0:
                    pb = -pb
                if pc < 0:
                    pc = -pc
                if pa <= pb and pa <= pc:
                    pr = a
                elif pb <= pc:
                    pr = b
                else:
                    pr = c
                cur[i] = (cur[i] + pr) & 0xFF
            recon[off:off + stride] = cur
            prev = cur
        else:
            raise ValueError(f'Unsupported PNG scanline filter type: {ft} at row {y}')
    return recon


def _read_png_bytes(
    data_or_path: bytes | bytearray | memoryview | str | os.PathLike[str],
    *,
    root_dir: str | os.PathLike[str] | None = None,
) -> bytes:
    if isinstance(data_or_path, (bytes, bytearray)):
        if len(data_or_path) > MAX_PNG_FILE_BYTES:
            raise ValueError(f'PNG byte buffer ({len(data_or_path)} bytes) exceeds safety cap ({MAX_PNG_FILE_BYTES})')
        return bytes(data_or_path)
    if isinstance(data_or_path, memoryview):
        if len(data_or_path) > MAX_PNG_FILE_BYTES:
            raise ValueError(f'PNG byte buffer ({len(data_or_path)} bytes) exceeds safety cap ({MAX_PNG_FILE_BYTES})')
        return data_or_path.tobytes()
    if isinstance(data_or_path, (str, os.PathLike)):
        fsg = _fs_guard()
        safe_p = fsg.validate_no_symlink_path(
            data_or_path,
            root_dir=root_dir,
            label='input PNG frame path',
        )
        return fsg.open_readonly_nofollow(safe_p, max_bytes=MAX_PNG_FILE_BYTES)
    raise TypeError(f'Expected PNG bytes or path, got {type(data_or_path).__name__}')


def decode_png(
    data_or_path: bytes | bytearray | memoryview | str | os.PathLike[str],
    *,
    root_dir: str | os.PathLike[str] | None = None,
    max_pixels: int = MAX_PIXELS,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> RgbaFrame:
    """Decode an 8-bit non-interlaced PNG file or bytes buffer into an `RgbaFrame` (pure stdlib)."""
    data = _read_png_bytes(data_or_path, root_dir=root_dir)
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
        calc_crc = zlib.crc32(payload, zlib.crc32(chunk_type)) & 0xFFFFFFFF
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
        raise ValueError(f'PNG dimensions {width}x{height} exceed safety cap ({MAX_DIMENSION}px)')
    pixel_count = width * height
    if pixel_count > max_pixels:
        raise ValueError(f'PNG pixel count {pixel_count} exceeds safety cap ({max_pixels})')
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

    if color_type == 6:
        rgba = recon
    elif color_type == 2:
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
    elif color_type == 0:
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
    elif color_type == 4:
        rgba = bytearray(pixel_count * 4)
        gray = recon[0::2]
        rgba[0::4] = gray
        rgba[1::4] = gray
        rgba[2::4] = gray
        rgba[3::4] = recon[1::2]
    else:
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

    return RgbaFrame(width=width, height=height, rgba=rgba)


# ───────────────────────── Common Validation & Canvas Normalization ─────────────────────────

def _validate_positive_int(val: object, *, name: str, minimum: int = 1, maximum: int | None = None) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f'{name} must be an integer, got {val!r}')
    if val < minimum:
        raise ValueError(f'{name} must be >= {minimum}, got {val}')
    if maximum is not None and val > maximum:
        raise ValueError(f'{name} must be <= {maximum}, got {val}')
    return val


def _normalize_delays(delay_ms: int | Sequence[int], n_frames: int) -> list[int]:
    if isinstance(delay_ms, (list, tuple)):
        if len(delay_ms) != n_frames:
            raise ValueError(f'delay_ms sequence length ({len(delay_ms)}) must match frame count ({n_frames})')
        return [_validate_positive_int(d, name=f'delay_ms[{i}]', minimum=10, maximum=600_000) for i, d in enumerate(delay_ms)]
    d_val = _validate_positive_int(delay_ms, name='delay_ms', minimum=10, maximum=600_000)
    return [d_val] * n_frames


def _load_frames(
    frame_inputs: Sequence[str | os.PathLike[str] | bytes | bytearray | RgbaFrame],
    *,
    root_dir: str | os.PathLike[str] | None = None,
) -> list[RgbaFrame]:
    if isinstance(frame_inputs, (str, bytes, bytearray, os.PathLike)):
        raise ValueError('frame_paths must be a sequence of PNG paths or buffers, not a single path/buffer')
    items = list(frame_inputs)
    if not items:
        raise ValueError('frame_paths must contain at least one PNG frame')
    if len(items) > MAX_FRAMES:
        raise ValueError(f'Frame count ({len(items)}) exceeds safety cap ({MAX_FRAMES})')

    decoded: list[RgbaFrame] = []
    for item in items:
        if isinstance(item, RgbaFrame):
            w_val = _validate_positive_int(item.width, name='RgbaFrame.width', minimum=1, maximum=MAX_DIMENSION)
            h_val = _validate_positive_int(item.height, name='RgbaFrame.height', minimum=1, maximum=MAX_DIMENSION)
            if w_val * h_val > MAX_PIXELS:
                raise ValueError(f'RgbaFrame pixel count {w_val * h_val} exceeds safety cap ({MAX_PIXELS})')
            if not isinstance(item.rgba, (bytes, bytearray)) or len(item.rgba) != w_val * h_val * 4:
                raise ValueError('RgbaFrame buffer length mismatch')
            decoded.append(RgbaFrame(width=w_val, height=h_val, rgba=bytearray(item.rgba)))
        else:
            decoded.append(decode_png(item, root_dir=root_dir))
    return decoded


def _normalize_canvas(
    frames: list[RgbaFrame],
    *,
    pad_rgba: tuple[int, int, int, int] = (0, 0, 0, 0),
) -> tuple[int, int, list[bytearray]]:
    """Normalize all frames to the max `(width, height)` canvas, centering smaller frames."""
    canvas_w = max(f.width for f in frames)
    canvas_h = max(f.height for f in frames)
    if canvas_w > MAX_DIMENSION or canvas_h > MAX_DIMENSION:
        raise ValueError(f'Canvas dimensions {canvas_w}x{canvas_h} exceed safety cap ({MAX_DIMENSION}px)')
    if canvas_w * canvas_h > MAX_PIXELS:
        raise ValueError(f'Canvas pixel count {canvas_w * canvas_h} exceeds safety cap ({MAX_PIXELS})')

    pad_pixel = bytes(pad_rgba)
    dst_stride = canvas_w * 4
    out: list[bytearray] = []
    for frame in frames:
        if frame.width == canvas_w and frame.height == canvas_h:
            out.append(frame.rgba)
            continue
        buf = bytearray(pad_pixel * (canvas_w * canvas_h))
        ox = (canvas_w - frame.width) // 2
        oy = (canvas_h - frame.height) // 2
        src_stride = frame.width * 4
        mv = memoryview(frame.rgba)
        for y in range(frame.height):
            dst_off = (oy + y) * dst_stride + ox * 4
            src_off = y * src_stride
            buf[dst_off:dst_off + src_stride] = mv[src_off:src_off + src_stride]
        out.append(buf)
    return canvas_w, canvas_h, out


# ───────────────────────── Pure-Python W3C APNG Encoder ─────────────────────────

def _ms_to_apng_delay(ms: int) -> tuple[int, int]:
    """Convert millisecond delay into a valid uint16 `(delay_num, delay_den)` rational pair."""
    if ms <= 65_535:
        return (ms, 1000)
    g = math.gcd(ms, 1000)
    num, den = ms // g, 1000 // g
    if num <= 65_535 and den <= 65_535:
        return (num, den)
    return (min(65_535, max(1, round(ms / 1000.0))), 1)


def _compress_rgba_scanlines(width: int, height: int, rgba: bytearray | bytes, *, level: int = 6) -> bytes:
    """Pack filter-0 RGBA scanlines and zlib-compress them for `IDAT` / `fdAT`."""
    stride = width * 4
    mv = memoryview(rgba)
    scanlines = bytearray(height * (stride + 1))
    dst = 0
    for y in range(height):
        scanlines[dst] = 0
        src = y * stride
        scanlines[dst + 1:dst + 1 + stride] = mv[src:src + stride]
        dst += stride + 1
    return zlib.compress(bytes(scanlines), level=level)


def encode_apng_bytes(
    frame_inputs: Sequence[str | os.PathLike[str] | bytes | bytearray | RgbaFrame],
    *,
    delay_ms: int | Sequence[int] = 1200,
    loop: int = 0,
    pad_rgba: tuple[int, int, int, int] = (0, 0, 0, 0),
    compression_level: int = 6,
    root_dir: str | os.PathLike[str] | None = None,
) -> tuple[bytes, dict]:
    """Encode PNG frames into W3C-compliant RGBA APNG bytes + metadata dict."""
    loop_count = _validate_positive_int(loop, name='loop', minimum=0, maximum=0xFFFFFFFF)
    comp_lvl = _validate_positive_int(compression_level, name='compression_level', minimum=0, maximum=9)
    frames = _load_frames(frame_inputs, root_dir=root_dir)
    delays = _normalize_delays(delay_ms, len(frames))
    canvas_w, canvas_h, norm_buffers = _normalize_canvas(frames, pad_rgba=pad_rgba)

    chunks: list[bytes] = [_PNG_SIGNATURE]
    # 1. IHDR (8-bit truecolor RGBA)
    ihdr_payload = struct.pack('>IIBBBBB', canvas_w, canvas_h, 8, 6, 0, 0, 0)
    chunks.append(_pack_png_chunk(b'IHDR', ihdr_payload))

    # 2. acTL (must precede IDAT)
    actl_payload = struct.pack('>II', len(norm_buffers), loop_count)
    chunks.append(_pack_png_chunk(b'acTL', actl_payload))

    # 3. Frames: fcTL(0) + IDAT for frame 0; fcTL(seq) + fdAT(seq+1) for frames 1..N-1
    seq = 0
    for idx, (rgba_buf, d_ms) in enumerate(zip(norm_buffers, delays)):
        d_num, d_den = _ms_to_apng_delay(d_ms)
        # dispose_op=0 (NONE), blend_op=0 (SOURCE: full RGBA replacement)
        fctl_payload = struct.pack(
            '>IIIIIHHBB',
            seq,
            canvas_w,
            canvas_h,
            0,
            0,
            d_num,
            d_den,
            0,
            0,
        )
        chunks.append(_pack_png_chunk(b'fcTL', fctl_payload))
        seq += 1

        compressed = _compress_rgba_scanlines(canvas_w, canvas_h, rgba_buf, level=comp_lvl)
        if idx == 0:
            chunks.append(_pack_png_chunk(b'IDAT', compressed))
        else:
            fdat_payload = struct.pack('>I', seq) + compressed
            chunks.append(_pack_png_chunk(b'fdAT', fdat_payload))
            seq += 1

    # 4. IEND
    chunks.append(_pack_png_chunk(b'IEND', b''))
    blob = b''.join(chunks)

    meta = {
        'ok': True,
        'format': 'apng',
        'width': canvas_w,
        'height': canvas_h,
        'frames': len(norm_buffers),
        'delay_ms': delay_ms if isinstance(delay_ms, int) else list(delays),
        'loop': loop_count,
        'bytes': len(blob),
    }
    return blob, meta


def encode_apng(
    frame_paths: Sequence[str | os.PathLike[str] | bytes | bytearray | RgbaFrame],
    out_path: str | os.PathLike[str],
    *,
    delay_ms: int | Sequence[int] = 1200,
    loop: int = 0,
    pad_rgba: tuple[int, int, int, int] = (0, 0, 0, 0),
    compression_level: int = 6,
    root_dir: str | os.PathLike[str] | None = None,
) -> dict:
    """Encode PNG frames into a W3C APNG file via symlink-safe atomic write."""
    fsg = _fs_guard()
    resolved_out = fsg.validate_no_symlink_path(
        out_path,
        root_dir=root_dir,
        label='APNG output path',
    )
    blob, meta = encode_apng_bytes(
        frame_paths,
        delay_ms=delay_ms,
        loop=loop,
        pad_rgba=pad_rgba,
        compression_level=compression_level,
        root_dir=root_dir,
    )
    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    fsg.atomic_write_bytes_nofollow(resolved_out, blob)
    meta['path'] = str(resolved_out)
    return meta


# ───────────────────────── Pure-Python GIF89a + Median-Cut + LZW Encoder ─────────────────────────

def _median_cut_palette(
    rgb_counts: Counter[tuple[int, int, int]],
    max_opaque: int,
) -> list[tuple[int, int, int]]:
    """Build a crisp diagram palette of at most `max_opaque` RGB triples via exact/median-cut quantization."""
    if not rgb_counts:
        return [(255, 255, 255)]
    if len(rgb_counts) <= max_opaque:
        # Lossless exact diagram palette sorted by descending frequency
        return [rgb for rgb, _ in rgb_counts.most_common(max_opaque)]

    # Group into 6-bit-per-channel weighted buckets `[weight, sum_r, sum_g, sum_b]`
    buckets_map: dict[tuple[int, int, int], list[int]] = {}
    for (r, g, b), cnt in rgb_counts.items():
        key = (r >> 2, g >> 2, b >> 2)
        acc = buckets_map.get(key)
        if acc is None:
            buckets_map[key] = [cnt, r * cnt, g * cnt, b * cnt]
        else:
            acc[0] += cnt
            acc[1] += r * cnt
            acc[2] += g * cnt
            acc[3] += b * cnt

    # Each entry: `(mean_r, mean_g, mean_b, weight, sum_r, sum_g, sum_b)`
    items: list[tuple[int, int, int, int, int, int, int]] = [
        (acc[1] // acc[0], acc[2] // acc[0], acc[3] // acc[0], acc[0], acc[1], acc[2], acc[3])
        for acc in buckets_map.values()
    ]

    if len(items) <= max_opaque:
        items.sort(key=lambda it: it[3], reverse=True)
        return [(it[0], it[1], it[2]) for it in items[:max_opaque]]

    def _box_stats(box: list[tuple[int, int, int, int, int, int, int]]) -> tuple[float, int]:
        r_min = r_max = box[0][0]
        g_min = g_max = box[0][1]
        b_min = b_max = box[0][2]
        w_sum = 0
        for it in box:
            r, g, b, w = it[0], it[1], it[2], it[3]
            if r < r_min:
                r_min = r
            elif r > r_max:
                r_max = r
            if g < g_min:
                g_min = g
            elif g > g_max:
                g_max = g
            if b < b_min:
                b_min = b
            elif b > b_max:
                b_max = b
            w_sum += w
        dr = r_max - r_min
        dg = g_max - g_min
        db = b_max - b_min
        if dg >= dr and dg >= db:
            axis, span = 1, dg
        elif dr >= db:
            axis, span = 0, dr
        else:
            axis, span = 2, db
        score = float(span) * (float(w_sum) ** 0.35) if span > 0 else 0.0
        return score, axis

    boxes: list[list[tuple[int, int, int, int, int, int, int]]] = [items]
    while len(boxes) < max_opaque:
        best_idx = -1
        best_score = -1.0
        best_axis = 0
        for idx, box in enumerate(boxes):
            if len(box) < 2:
                continue
            sc, ax = _box_stats(box)
            if sc > best_score:
                best_score = sc
                best_idx = idx
                best_axis = ax
        if best_idx < 0 or best_score <= 0.0:
            break

        target = boxes.pop(best_idx)
        target.sort(key=lambda it: it[best_axis])
        total_w = sum(it[3] for it in target)
        half_w = total_w / 2.0
        acc_w = 0
        split_at = 1
        for i, it in enumerate(target):
            acc_w += it[3]
            if acc_w >= half_w:
                split_at = max(1, min(len(target) - 1, i + 1))
                break
        boxes.append(target[:split_at])
        boxes.append(target[split_at:])

    palette: list[tuple[int, int, int]] = []
    seen: set[tuple[int, int, int]] = set()
    # Order by descending pixel weight so dominant diagram colors appear first
    boxes.sort(key=lambda b: sum(it[3] for it in b), reverse=True)
    for box in boxes:
        w_sum = sum(it[3] for it in box)
        sr = sum(it[4] for it in box)
        sg = sum(it[5] for it in box)
        sb = sum(it[6] for it in box)
        col = (
            max(0, min(255, round(sr / w_sum))),
            max(0, min(255, round(sg / w_sum))),
            max(0, min(255, round(sb / w_sum))),
        )
        if col not in seen:
            seen.add(col)
            palette.append(col)
    return palette or [(255, 255, 255)]


def _build_global_palette_and_indices(
    norm_buffers: list[bytearray],
    max_colors: int,
) -> tuple[list[tuple[int, int, int]], int | None, list[bytes]]:
    """Quantize all frames onto a shared GIF Global Color Table (`<= max_colors` entries)."""
    rgb_counts: Counter[tuple[int, int, int]] = Counter()
    has_transparency = False

    for buf in norm_buffers:
        n_px = len(buf) // 4
        alphas = buf[3::4]
        if alphas.count(255) == n_px:
            rgb_counts.update(zip(buf[0::4], buf[1::4], buf[2::4]))
        else:
            for r, g, b, a in zip(buf[0::4], buf[1::4], buf[2::4], alphas):
                if a < 128:
                    has_transparency = True
                else:
                    rgb_counts[(r, g, b)] += 1

    max_opaque = max(1, max_colors - (1 if has_transparency else 0))
    opaque_palette = _median_cut_palette(rgb_counts, max_opaque)

    if has_transparency:
        transparent_index: int | None = len(opaque_palette)
        palette = opaque_palette + [(0, 0, 0)]
    else:
        transparent_index = None
        palette = opaque_palette

    # Precompute exact lookup table for every unique opaque RGB seen across all frames
    rgb_to_idx: dict[tuple[int, int, int], int] = {}
    if len(rgb_counts) <= len(opaque_palette) and all(rgb in opaque_palette for rgb in rgb_counts):
        for idx, rgb in enumerate(opaque_palette):
            rgb_to_idx[rgb] = idx
    else:
        for rgb in rgb_counts:
            r, g, b = rgb
            best_i = 0
            best_d = 1 << 30
            for i, (pr, pg, pb) in enumerate(opaque_palette):
                dr = r - pr
                dg = g - pg
                db = b - pb
                d = 2 * dr * dr + 4 * dg * dg + 3 * db * db
                if d < best_d:
                    best_d = d
                    best_i = i
                    if d == 0:
                        break
            rgb_to_idx[rgb] = best_i

    indexed_frames: list[bytes] = []
    for buf in norm_buffers:
        n_px = len(buf) // 4
        alphas = buf[3::4]
        if transparent_index is None or alphas.count(255) == n_px:
            indexed = bytes(map(rgb_to_idx.__getitem__, zip(buf[0::4], buf[1::4], buf[2::4])))
        else:
            ti = transparent_index
            indexed = bytes(
                ti if a < 128 else rgb_to_idx[(r, g, b)]
                for r, g, b, a in zip(buf[0::4], buf[1::4], buf[2::4], alphas)
            )
        indexed_frames.append(indexed)

    return palette, transparent_index, indexed_frames


def _gif_lzw_compress(indices: bytes, min_code_size: int) -> bytes:
    """True variable-width LSB-first GIF89a LZW encoder with 4096-entry CLEAR reset."""
    clear_code = 1 << min_code_size
    eoi_code = clear_code + 1
    code_size = min_code_size + 1
    next_code = eoi_code + 1
    limit = 1 << code_size

    out = bytearray()
    bit_buf = 0
    bit_count = 0

    def _emit(code: int, width: int) -> None:
        nonlocal bit_buf, bit_count
        bit_buf |= code << bit_count
        bit_count += width
        while bit_count >= 8:
            out.append(bit_buf & 0xFF)
            bit_buf >>= 8
            bit_count -= 8

    # Always begin LZW stream with CLEAR code
    _emit(clear_code, code_size)

    if indices:
        table: dict[int, int] = {}
        prefix = indices[0]
        for px in indices[1:]:
            # Pack (prefix, px) into a single int key (prefix < 4096, px < 256)
            key = (prefix << 8) | px
            hit = table.get(key)
            if hit is not None:
                prefix = hit
            else:
                _emit(prefix, code_size)
                if next_code < 4095:
                    table[key] = next_code
                    if next_code == limit and code_size < 12:
                        code_size += 1
                        limit = 1 << code_size
                    next_code += 1
                else:
                    _emit(clear_code, code_size)
                    table.clear()
                    code_size = min_code_size + 1
                    next_code = eoi_code + 1
                    limit = 1 << code_size
                prefix = px
        _emit(prefix, code_size)

    _emit(eoi_code, code_size)
    if bit_count > 0:
        out.append(bit_buf & 0xFF)
    return bytes(out)


def _pack_gif_subblocks(data: bytes) -> bytes:
    """Split a GIF data stream into <=255-byte length-prefixed sub-blocks terminated by 0x00."""
    parts: list[bytes] = []
    mv = memoryview(data)
    n = len(data)
    pos = 0
    while pos < n:
        end = min(n, pos + 255)
        parts.append(bytes((end - pos,)))
        parts.append(bytes(mv[pos:end]))
        pos = end
    parts.append(b'\x00')
    return b''.join(parts)


def encode_gif_bytes(
    frame_inputs: Sequence[str | os.PathLike[str] | bytes | bytearray | RgbaFrame],
    *,
    delay_ms: int | Sequence[int] = 1200,
    loop: int = 0,
    max_colors: int = 256,
    pad_rgba: tuple[int, int, int, int] = (0, 0, 0, 0),
    root_dir: str | os.PathLike[str] | None = None,
) -> tuple[bytes, dict]:
    """Encode PNG frames into a valid CompuServe GIF89a byte stream + metadata dict."""
    loop_count = _validate_positive_int(loop, name='loop', minimum=0, maximum=65_535)
    color_cap = _validate_positive_int(max_colors, name='max_colors', minimum=2, maximum=256)
    frames = _load_frames(frame_inputs, root_dir=root_dir)
    delays = _normalize_delays(delay_ms, len(frames))
    canvas_w, canvas_h, norm_buffers = _normalize_canvas(frames, pad_rgba=pad_rgba)
    if canvas_w > 65_535 or canvas_h > 65_535:
        raise ValueError(f'GIF dimensions {canvas_w}x{canvas_h} exceed 65535px GIF89a limit')

    palette, transparent_index, indexed_frames = _build_global_palette_and_indices(norm_buffers, color_cap)

    gct_bits = max(1, (len(palette) - 1).bit_length())
    gct_size = 1 << gct_bits
    gct_packed = 0x80 | 0x70 | (gct_bits - 1)
    bg_index = transparent_index if transparent_index is not None else 0

    gct_bytes = bytearray(gct_size * 3)
    for i, (r, g, b) in enumerate(palette):
        o = i * 3
        gct_bytes[o] = r
        gct_bytes[o + 1] = g
        gct_bytes[o + 2] = b

    parts: list[bytes] = [
        _GIF89A_HEADER,
        struct.pack('<HHBBB', canvas_w, canvas_h, gct_packed, bg_index, 0),
        bytes(gct_bytes),
        # NETSCAPE2.0 looping Application Extension
        b'\x21\xff\x0bNETSCAPE2.0\x03\x01' + struct.pack('<H', loop_count) + b'\x00',
    ]

    min_code_size = max(2, gct_bits)
    has_trans = transparent_index is not None
    disposal = 2 if has_trans else 1
    gce_packed = (disposal << 2) | (1 if has_trans else 0)
    trans_byte = transparent_index if has_trans else 0

    for idx_buf, d_ms in zip(indexed_frames, delays):
        delay_cs = max(1, min(65_535, round(d_ms / 10.0)))
        # Graphic Control Extension (8 bytes)
        parts.append(struct.pack('<BBBBHBB', 0x21, 0xF9, 0x04, gce_packed, delay_cs, trans_byte, 0x00))
        # Image Descriptor (10 bytes, full canvas)
        parts.append(struct.pack('<BHHHHB', 0x2C, 0, 0, canvas_w, canvas_h, 0x00))
        # LZW Minimum Code Size + sub-blocked bitstream
        lzw_stream = _gif_lzw_compress(idx_buf, min_code_size)
        parts.append(bytes((min_code_size,)))
        parts.append(_pack_gif_subblocks(lzw_stream))

    # GIF Trailer
    parts.append(b'\x3b')
    blob = b''.join(parts)

    meta = {
        'ok': True,
        'format': 'gif',
        'width': canvas_w,
        'height': canvas_h,
        'frames': len(indexed_frames),
        'colors': len(palette),
        'delay_ms': delay_ms if isinstance(delay_ms, int) else list(delays),
        'loop': loop_count,
        'bytes': len(blob),
    }
    return blob, meta


def encode_gif(
    frame_paths: Sequence[str | os.PathLike[str] | bytes | bytearray | RgbaFrame],
    out_path: str | os.PathLike[str],
    *,
    delay_ms: int | Sequence[int] = 1200,
    loop: int = 0,
    max_colors: int = 256,
    pad_rgba: tuple[int, int, int, int] = (0, 0, 0, 0),
    root_dir: str | os.PathLike[str] | None = None,
) -> dict:
    """Encode PNG frames into a GIF89a animation file via symlink-safe atomic write."""
    fsg = _fs_guard()
    resolved_out = fsg.validate_no_symlink_path(
        out_path,
        root_dir=root_dir,
        label='GIF output path',
    )
    blob, meta = encode_gif_bytes(
        frame_paths,
        delay_ms=delay_ms,
        loop=loop,
        max_colors=max_colors,
        pad_rgba=pad_rgba,
        root_dir=root_dir,
    )
    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    fsg.atomic_write_bytes_nofollow(resolved_out, blob)
    meta['path'] = str(resolved_out)
    return meta
