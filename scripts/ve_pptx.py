"""Pure-stdlib OOXML PowerPoint (`.pptx`) exporter for step-by-step diagram decks (`--steps-pptx`).

100% Python 3 standard library (`zipfile`, `struct`, `xml.sax.saxutils`, `pathlib`, `re`, `io`,
`dataclasses`) — ZERO external dependencies (`python-pptx`, `Pillow`, etc. not required).

Generates standards-compliant ECMA-376 / ISO 29500 PresentationML + DrawingML `.pptx` archives
that open cleanly in Microsoft PowerPoint, Apple Keynote, Google Slides, and LibreOffice Impress
with zero repair dialogs:
  - Complete OPC package parts (`[Content_Types].xml`, `_rels/.rels`, `docProps/core.xml`,
    `docProps/app.xml`, `ppt/presentation.xml`, `ppt/presProps.xml`, `ppt/viewProps.xml`,
    `ppt/tableStyles.xml`, `slideMasters`, `slideLayouts`, `theme`, `notesMasters`, per-slide
    `slides`, `notesSlides`, and embedded `media/image{i}.png`)
  - 16:9 widescreen (`12192000 × 6858000` EMU) and 4:3 (`9144000 × 6858000` EMU) layouts
  - Light (`#F8F9FA`) and Dark (`#0D1117`) themes plus custom `bg_hex`
  - Native editable PowerPoint header shapes (`Step i / N` badge + title + subtle divider)
  - Exact `contain` aspect-ratio fitting directly from PNG IHDR dimensions (zero distortion)
  - Speaker notes per slide (`Step i/N: <title>\\n<notes>`) backed by a valid `notesMaster`
  - Strict XML 1.0 escaping & control-character sanitization + deterministic zip packaging
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import io
import os
import pathlib
import re
import stat
import struct
import tempfile
import xml.sax.saxutils as saxutils
import zipfile
import zlib

__all__ = [
    'ASPECT_SIZES',
    'MAX_SLIDE_PNG_BYTES',
    'SlideInput',
    'THEME_PRESETS',
    'build_pptx_bytes',
    'export_from_steps_result',
    'export_steps_pptx',
    'read_png_dimensions',
]

# ───────────────────────── constants & presets ─────────────────────────
_XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_PNG_SIG = b'\x89PNG\r\n\x1a\n'
_ZIP_FIXED_TIME = (2026, 1, 1, 0, 0, 0)
_FIXED_ISO_TIMESTAMP = '2026-01-01T00:00:00Z'
_CREATOR_NAME = 'drawing-excalidraw-figures'

# Standard OOXML namespaces
_NS_CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
_NS_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
_NS_A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
_NS_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_NS_P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
_NS_CP = 'http://schemas.openxmlformats.org/package/2006/metadata/core-properties'
_NS_DC = 'http://purl.org/dc/elements/1.1/'
_NS_DCTERMS = 'http://purl.org/dc/terms/'
_NS_DCMITYPE = 'http://purl.org/dc/dcmitype/'
_NS_XSI = 'http://www.w3.org/2001/XMLSchema-instance'
_NS_EP = 'http://schemas.openxmlformats.org/officeDocument/2006/extended-properties'
_NS_VT = 'http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes'

# Relationship type URIs
_RT_OFFICE_DOC = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument'
_RT_CORE_PROPS = 'http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties'
_RT_EXT_PROPS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties'
_RT_SLIDE_MASTER = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster'
_RT_SLIDE_LAYOUT = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout'
_RT_NOTES_MASTER = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster'
_RT_NOTES_SLIDE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide'
_RT_SLIDE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide'
_RT_THEME = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme'
_RT_IMAGE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/image'
_RT_PRES_PROPS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps'
_RT_VIEW_PROPS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/viewProps'
_RT_TABLE_STYLES = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/tableStyles'

# Slide dimensions in EMUs (1 inch = 914400 EMU)
ASPECT_SIZES: dict[str, tuple[int, int, str, str | None]] = {
    # aspect: (cx_emu, cy_emu, presentation_format_label, sldSz_type_attr_or_None)
    '16:9': (12192000, 6858000, 'Widescreen', None),
    '4:3': (9144000, 6858000, 'On-screen Show (4:3)', 'screen4x3'),
}

# Portrait notes page size (7.5 in × 10 in)
_NOTES_CX = 6858000
_NOTES_CY = 9144000

# Visual theme presets (6-digit uppercase sRGB hex without '#')
THEME_PRESETS: dict[str, dict[str, str]] = {
    'light': {
        'name': 'VE Light',
        'bg': 'F8F9FA',
        'surface': 'FFFFFF',
        'text': '111A2B',
        'muted': '5C6B82',
        'accent': '1E5AE8',
        'accent2': '008F79',
        'accent3': '8F74BE',
        'accent4': 'E8930C',
        'accent5': 'D6294B',
        'accent6': '14621C',
        'badge_bg': 'E6EEFD',
        'badge_fg': '1E5AE8',
        'divider': 'DCE3EC',
        'lt1': 'F8F9FA',
        'dk1': '111A2B',
        'lt2': 'EDF0F4',
        'dk2': '334155',
    },
    'dark': {
        'name': 'VE Dark',
        'bg': '0D1117',
        'surface': '161B22',
        'text': 'E8EEF7',
        'muted': '8B949E',
        'accent': '5B8DFF',
        'accent2': '64D3C2',
        'accent3': 'B49ADD',
        'accent4': 'F5A623',
        'accent5': 'FF6B85',
        'accent6': '479A46',
        'badge_bg': '1B283E',
        'badge_fg': '79B8FF',
        'divider': '21262D',
        'lt1': 'E8EEF7',
        'dk1': '0D1117',
        'lt2': 'C9D1D9',
        'dk2': '161B22',
    },
}

# XML 1.0 illegal control chars, UTF-16 surrogates, and U+FFFE / U+FFFF non-characters
_ILLEGAL_XML_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
_XML_ESCAPE_ENTITIES = {'"': '&quot;', "'": '&apos;'}
_HEX_COLOR_RE = re.compile(r'^[0-9A-Fa-f]{6}$')
_HEX3_COLOR_RE = re.compile(r'^[0-9A-Fa-f]{3}$')
MAX_SLIDE_PNG_BYTES = 32 * 1024 * 1024


# ───────────────────────── public dataclass ─────────────────────────
@dataclass
class SlideInput:
    """Input definition for a single PowerPoint slide."""

    title: str
    image_path: str | pathlib.Path | None = None
    image_bytes: bytes | None = None
    notes: str = ''
    subtitle: str = ''


# ───────────────────────── validation & sanitization helpers ─────────────────────────
def _sanitize_xml_text(text: str) -> str:
    """Strip illegal XML 1.0 control characters while preserving valid Unicode, tabs, and newlines."""
    return _ILLEGAL_XML_RE.sub('', str(text))


def _xml_escape(text: str) -> str:
    """Sanitize and escape text for safe inclusion in XML element text and attribute values."""
    return saxutils.escape(_sanitize_xml_text(text), _XML_ESCAPE_ENTITIES)


def _clean_single_line(text: str) -> str:
    """Sanitize text and collapse line breaks into single spaces for titles/attributes."""
    cleaned = _sanitize_xml_text(text)
    return re.sub(r'[\r\n]+', ' ', cleaned).strip()


def _normalize_hex_color(value: str) -> str:
    """Validate and normalize a hex color string (with or without `#`) to 6 uppercase hex digits."""
    if not isinstance(value, str):
        raise ValueError(f'bg_hex must be a hex color string, got {type(value).__name__}')
    raw = value.strip()
    if raw.startswith('#'):
        raw = raw[1:]
    if _HEX3_COLOR_RE.match(raw):
        raw = ''.join(ch * 2 for ch in raw)
    if not _HEX_COLOR_RE.match(raw):
        raise ValueError(f"Invalid bg_hex color {value!r}; expected 6-digit hex like '#F8F9FA'")
    return raw.upper()


def _os_root_symlink_aliases() -> tuple[pathlib.Path, ...]:
    if os.name == 'nt':
        return ()
    cands: list[pathlib.Path] = [pathlib.Path('/tmp'), pathlib.Path('/var')]
    for base in (tempfile.gettempdir(), os.getcwd()):
        p = pathlib.Path(os.path.abspath(base))
        for anc in p.parents:
            if len(anc.parts) == 2 and anc.parts[0] == '/' and anc not in cands:
                cands.append(anc)
    return tuple(cands)


def _validate_out_path_no_symlinks(out_path: str | pathlib.Path) -> pathlib.Path:
    """Reject symlink `out_path` (or non-OS-root symlink parent) via `os.lstat()` BEFORE `.resolve()`."""
    p = pathlib.Path(out_path)
    if '\x00' in str(p):
        raise ValueError('out_path contains NUL byte')
    raw_cwd = pathlib.Path(os.path.abspath(os.getcwd()))
    raw_joined = p if p.is_absolute() else (raw_cwd / p)
    os_aliases = _os_root_symlink_aliases()

    parts = raw_joined.parts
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
                break
            except OSError as exc:
                raise ValueError(f'Unsafe out_path component ({cur}): {exc}') from exc
            if stat.S_ISLNK(st.st_mode):
                exempt = (
                    not is_leaf
                    and cur in os_aliases
                    and not (cur == raw_cwd or cur.is_relative_to(raw_cwd))
                )
                if not exempt:
                    raise ValueError(f'Refusing to write PPTX through symlink: {cur}')

    norm_leaf = pathlib.Path(os.path.abspath(str(raw_joined)))
    try:
        st_leaf = os.lstat(norm_leaf)
    except FileNotFoundError:
        st_leaf = None
    except OSError as exc:
        raise ValueError(f'Unsafe out_path ({norm_leaf}): {exc}') from exc
    if st_leaf is not None and stat.S_ISLNK(st_leaf.st_mode):
        raise ValueError(f'Refusing to write PPTX to symlink out_path: {norm_leaf}')

    return norm_leaf.resolve()


def read_png_dimensions(data: bytes) -> tuple[int, int]:
    """Validate PNG signature, IHDR chunk + CRC32, and chunk framing (`IDAT` + `IEND`), returning `(width, height)`.

    Raises `ValueError` if `data` is not a valid complete PNG or has non-positive/invalid dimensions.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError(f'PNG data must be bytes-like, got {type(data).__name__}')
    buf = bytes(data)
    if len(buf) < 24:
        raise ValueError(f'Invalid PNG data: expected at least 24 bytes, got {len(buf)}')
    if buf[:8] != _PNG_SIG:
        raise ValueError('Invalid PNG signature: missing \\x89PNG\\r\\n\\x1a\\n header')
    chunk_len = struct.unpack('>I', buf[8:12])[0]
    chunk_type = buf[12:16]
    if chunk_type != b'IHDR' or chunk_len != 13:
        raise ValueError(
            f'Invalid PNG IHDR chunk: type={chunk_type!r}, length={chunk_len} (expected b"IHDR", length 13)'
        )
    width, height = struct.unpack('>II', buf[16:24])
    if width <= 0 or height <= 0 or width >= 0x80000000 or height >= 0x80000000:
        raise ValueError(f'Invalid PNG dimensions: {width}x{height} (must be positive 31-bit integers)')
    if len(buf) < 33:
        raise ValueError(f'Invalid PNG data: truncated IHDR chunk (expected at least 33 bytes, got {len(buf)})')

    expected_crc = zlib.crc32(buf[12:29]) & 0xFFFFFFFF
    stored_crc = struct.unpack('>I', buf[29:33])[0]
    if stored_crc != expected_crc:
        raise ValueError('Invalid PNG IHDR chunk: CRC32 mismatch')

    pos = 33
    total = len(buf)
    has_idat = False
    has_iend = False
    while pos < total:
        if pos + 12 > total:
            raise ValueError('Invalid PNG data: truncated chunk header')
        c_len, c_type = struct.unpack('>I4s', buf[pos:pos + 8])
        next_pos = pos + 12 + c_len
        if next_pos > total:
            raise ValueError(f'Invalid PNG data: truncated chunk {c_type!r}')
        if c_type == b'IDAT':
            has_idat = True
        elif c_type == b'IEND':
            if c_len != 0:
                raise ValueError(f'Invalid PNG IEND chunk length: {c_len}')
            has_iend = True
            pos = next_pos
            break
        pos = next_pos

    if not has_idat:
        raise ValueError('Invalid PNG data: missing IDAT chunk')
    if not has_iend:
        raise ValueError('Invalid PNG data: missing IEND chunk')
    return (width, height)


def _load_slide_png(slide: SlideInput, index: int) -> tuple[bytes, int, int]:
    """Load and validate PNG bytes and pixel dimensions for a `SlideInput`."""
    if not isinstance(slide, SlideInput):
        raise ValueError(f'Slide {index} must be a SlideInput instance, got {type(slide).__name__}')
    if slide.image_bytes is not None:
        if len(slide.image_bytes) > MAX_SLIDE_PNG_BYTES:
            raise ValueError(
                f'Slide {index} PNG exceeds maximum size ({MAX_SLIDE_PNG_BYTES} bytes)'
            )
        raw = bytes(slide.image_bytes)
    elif slide.image_path is not None:
        path = pathlib.Path(slide.image_path)
        try:
            st = os.lstat(path)
        except FileNotFoundError as exc:
            raise ValueError(f'Slide {index} image_path does not exist: {path}') from exc
        except OSError as exc:
            raise ValueError(f'Slide {index} unreadable image_path ({path}): {exc}') from exc
        if stat.S_ISLNK(st.st_mode):
            raise ValueError(f'Slide {index} refusing to read symlink image_path: {path}')
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f'Slide {index} image_path is not a regular file: {path}')
        if st.st_size > MAX_SLIDE_PNG_BYTES:
            raise ValueError(
                f'Slide {index} PNG size ({st.st_size} bytes) exceeds maximum ({MAX_SLIDE_PNG_BYTES} bytes): {path}'
            )
        with path.open('rb') as fh:
            raw = fh.read(MAX_SLIDE_PNG_BYTES + 1)
        if len(raw) > MAX_SLIDE_PNG_BYTES:
            raise ValueError(
                f'Slide {index} PNG exceeds maximum size ({MAX_SLIDE_PNG_BYTES} bytes): {path}'
            )
    else:
        raise ValueError(f'Slide {index} must provide either image_bytes or image_path')
    w, h = read_png_dimensions(raw)
    return raw, w, h


def _fit_image_rect(
    img_w: int,
    img_h: int,
    box_x: int,
    box_y: int,
    box_w: int,
    box_h: int,
) -> tuple[int, int, int, int]:
    """Compute centered `(x, y, cx, cy)` EMU rectangle fitting `(img_w, img_h)` inside box (`contain`)."""
    scale = min(box_w / img_w, box_h / img_h)
    cx = max(1, int(round(img_w * scale)))
    cy = max(1, int(round(img_h * scale)))
    if cx > box_w:
        cx = box_w
    if cy > box_h:
        cy = box_h
    x = box_x + (box_w - cx) // 2
    y = box_y + (box_h - cy) // 2
    return (x, y, cx, cy)


# ───────────────────────── OOXML part builders ─────────────────────────
def _build_rels_xml(rels: Sequence[tuple[str, str, str]]) -> bytes:
    """Build an OPC `.rels` XML part from `(rid, rel_type, target)` tuples."""
    lines = [
        _XML_DECL,
        f'<Relationships xmlns="{_NS_REL}">\n',
    ]
    for rid, rtype, target in rels:
        lines.append(
            f'  <Relationship Id="{_xml_escape(rid)}" '
            f'Type="{_xml_escape(rtype)}" '
            f'Target="{_xml_escape(target)}"/>\n'
        )
    lines.append('</Relationships>\n')
    return ''.join(lines).encode('utf-8')


def _build_content_types_xml(slide_count: int) -> bytes:
    """Build `[Content_Types].xml` covering all package parts."""
    overrides: list[tuple[str, str]] = [
        ('/docProps/app.xml', 'application/vnd.openxmlformats-officedocument.extended-properties+xml'),
        ('/docProps/core.xml', 'application/vnd.openxmlformats-package.core-properties+xml'),
        ('/ppt/notesMasters/notesMaster1.xml', 'application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml'),
        ('/ppt/presProps.xml', 'application/vnd.openxmlformats-officedocument.presentationml.presProps+xml'),
        ('/ppt/presentation.xml', 'application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml'),
        ('/ppt/slideLayouts/slideLayout1.xml', 'application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml'),
        ('/ppt/slideMasters/slideMaster1.xml', 'application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml'),
        ('/ppt/tableStyles.xml', 'application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml'),
        ('/ppt/theme/theme1.xml', 'application/vnd.openxmlformats-officedocument.theme+xml'),
        ('/ppt/viewProps.xml', 'application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml'),
    ]
    for i in range(1, slide_count + 1):
        overrides.append(
            (f'/ppt/notesSlides/notesSlide{i}.xml', 'application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml')
        )
        overrides.append(
            (f'/ppt/slides/slide{i}.xml', 'application/vnd.openxmlformats-officedocument.presentationml.slide+xml')
        )
    overrides.sort(key=lambda pair: pair[0])

    lines = [
        _XML_DECL,
        f'<Types xmlns="{_NS_CT}">\n',
        '  <Default Extension="png" ContentType="image/png"/>\n',
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n',
        '  <Default Extension="xml" ContentType="application/xml"/>\n',
    ]
    for part_name, ctype in overrides:
        lines.append(f'  <Override PartName="{_xml_escape(part_name)}" ContentType="{_xml_escape(ctype)}"/>\n')
    lines.append('</Types>\n')
    return ''.join(lines).encode('utf-8')


def _build_core_props_xml(title: str) -> bytes:
    """Build `docProps/core.xml` with escaped metadata and deterministic timestamps."""
    esc_title = _xml_escape(_clean_single_line(title) or 'Diagram Deck')
    esc_creator = _xml_escape(_CREATOR_NAME)
    xml = (
        f'{_XML_DECL}'
        f'<cp:coreProperties xmlns:cp="{_NS_CP}" xmlns:dc="{_NS_DC}" '
        f'xmlns:dcterms="{_NS_DCTERMS}" xmlns:dcmitype="{_NS_DCMITYPE}" xmlns:xsi="{_NS_XSI}">\n'
        f'  <dc:title>{esc_title}</dc:title>\n'
        f'  <dc:creator>{esc_creator}</dc:creator>\n'
        f'  <cp:lastModifiedBy>{esc_creator}</cp:lastModifiedBy>\n'
        f'  <dcterms:created xsi:type="dcterms:W3CDTF">{_FIXED_ISO_TIMESTAMP}</dcterms:created>\n'
        f'  <dcterms:modified xsi:type="dcterms:W3CDTF">{_FIXED_ISO_TIMESTAMP}</dcterms:modified>\n'
        f'</cp:coreProperties>\n'
    )
    return xml.encode('utf-8')


def _build_app_props_xml(
    slide_titles: Sequence[str],
    *,
    theme_name: str,
    pres_format: str,
    paragraph_count: int,
) -> bytes:
    """Build `docProps/app.xml` strictly following ECMA-376 `CT_Properties` element order."""
    n = len(slide_titles)
    part_titles = [f'      <vt:lpstr>{_xml_escape(theme_name)}</vt:lpstr>\n']
    for t in slide_titles:
        part_titles.append(f'      <vt:lpstr>{_xml_escape(t)}</vt:lpstr>\n')
    xml = (
        f'{_XML_DECL}'
        f'<Properties xmlns="{_NS_EP}" xmlns:vt="{_NS_VT}">\n'
        f'  <PresentationFormat>{_xml_escape(pres_format)}</PresentationFormat>\n'
        f'  <Paragraphs>{paragraph_count}</Paragraphs>\n'
        f'  <Slides>{n}</Slides>\n'
        f'  <Notes>{n}</Notes>\n'
        f'  <TotalTime>0</TotalTime>\n'
        f'  <HiddenSlides>0</HiddenSlides>\n'
        f'  <MMClips>0</MMClips>\n'
        f'  <ScaleCrop>false</ScaleCrop>\n'
        f'  <HeadingPairs>\n'
        f'    <vt:vector size="4" baseType="variant">\n'
        f'      <vt:variant><vt:lpstr>Theme</vt:lpstr></vt:variant>\n'
        f'      <vt:variant><vt:i4>1</vt:i4></vt:variant>\n'
        f'      <vt:variant><vt:lpstr>Slide Titles</vt:lpstr></vt:variant>\n'
        f'      <vt:variant><vt:i4>{n}</vt:i4></vt:variant>\n'
        f'    </vt:vector>\n'
        f'  </HeadingPairs>\n'
        f'  <TitlesOfParts>\n'
        f'    <vt:vector size="{1 + n}" baseType="lpstr">\n'
        f'{"".join(part_titles)}'
        f'    </vt:vector>\n'
        f'  </TitlesOfParts>\n'
        f'  <LinksUpToDate>false</LinksUpToDate>\n'
        f'  <SharedDoc>false</SharedDoc>\n'
        f'  <HyperlinksChanged>false</HyperlinksChanged>\n'
        f'  <Application>{_xml_escape(_CREATOR_NAME)}</Application>\n'
        f'  <AppVersion>16.0000</AppVersion>\n'
        f'</Properties>\n'
    )
    return xml.encode('utf-8')


def _build_presentation_xml(slide_count: int, slide_cx: int, slide_cy: int, sld_sz_type: str | None) -> bytes:
    """Build `ppt/presentation.xml` strictly following ECMA-376 `CT_Presentation` element order."""
    sld_ids = []
    for i in range(1, slide_count + 1):
        # ST_SlideId must be >= 256; rId7..rId(6+N) match presentation.xml.rels
        sld_ids.append(f'    <p:sldId id="{255 + i}" r:id="rId{6 + i}"/>\n')
    type_attr = f' type="{_xml_escape(sld_sz_type)}"' if sld_sz_type else ''
    xml = (
        f'{_XML_DECL}'
        f'<p:presentation xmlns:a="{_NS_A}" xmlns:r="{_NS_R}" xmlns:p="{_NS_P}" '
        f'saveSubsetFonts="1">\n'
        f'  <p:sldMasterIdLst>\n'
        f'    <p:sldMasterId id="2147483648" r:id="rId1"/>\n'
        f'  </p:sldMasterIdLst>\n'
        f'  <p:notesMasterIdLst>\n'
        f'    <p:notesMasterId r:id="rId2"/>\n'
        f'  </p:notesMasterIdLst>\n'
        f'  <p:sldIdLst>\n'
        f'{"".join(sld_ids)}'
        f'  </p:sldIdLst>\n'
        f'  <p:sldSz cx="{slide_cx}" cy="{slide_cy}"{type_attr}/>\n'
        f'  <p:notesSz cx="{_NOTES_CX}" cy="{_NOTES_CY}"/>\n'
        f'</p:presentation>\n'
    )
    return xml.encode('utf-8')


def _build_pres_props_xml() -> bytes:
    xml = (
        f'{_XML_DECL}'
        f'<p:presentationPr xmlns:a="{_NS_A}" xmlns:r="{_NS_R}" xmlns:p="{_NS_P}"/>\n'
    )
    return xml.encode('utf-8')


def _build_view_props_xml() -> bytes:
    xml = (
        f'{_XML_DECL}'
        f'<p:viewPr xmlns:a="{_NS_A}" xmlns:r="{_NS_R}" xmlns:p="{_NS_P}">\n'
        f'  <p:normalViewPr><p:restoredLeft sz="15620"/><p:restoredTop sz="94660"/></p:normalViewPr>\n'
        f'  <p:slideViewPr><p:cSldViewPr><p:cViewPr>'
        f'<p:scale><a:sx n="100" d="100"/><a:sy n="100" d="100"/></p:scale>'
        f'<p:origin x="0" y="0"/></p:cViewPr><p:guideLst/></p:cSldViewPr></p:slideViewPr>\n'
        f'  <p:notesTextViewPr><p:cViewPr>'
        f'<p:scale><a:sx n="100" d="100"/><a:sy n="100" d="100"/></p:scale>'
        f'<p:origin x="0" y="0"/></p:cViewPr></p:notesTextViewPr>\n'
        f'  <p:gridSpacing cx="72008" cy="72008"/>\n'
        f'</p:viewPr>\n'
    )
    return xml.encode('utf-8')


def _build_table_styles_xml() -> bytes:
    xml = (
        f'{_XML_DECL}'
        f'<a:tblStyleLst xmlns:a="{_NS_A}" def="{{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}}"/>\n'
    )
    return xml.encode('utf-8')


def _build_theme_xml(palette: dict[str, str]) -> bytes:
    """Build `ppt/theme/theme1.xml` matching our Light or Dark visual palette."""
    tname = _xml_escape(palette['name'])
    xml = (
        f'{_XML_DECL}'
        f'<a:theme xmlns:a="{_NS_A}" name="{tname}">\n'
        f'  <a:themeElements>\n'
        f'    <a:clrScheme name="{tname}">\n'
        f'      <a:dk1><a:srgbClr val="{palette["dk1"]}"/></a:dk1>\n'
        f'      <a:lt1><a:srgbClr val="{palette["lt1"]}"/></a:lt1>\n'
        f'      <a:dk2><a:srgbClr val="{palette["dk2"]}"/></a:dk2>\n'
        f'      <a:lt2><a:srgbClr val="{palette["lt2"]}"/></a:lt2>\n'
        f'      <a:accent1><a:srgbClr val="{palette["accent"]}"/></a:accent1>\n'
        f'      <a:accent2><a:srgbClr val="{palette["accent2"]}"/></a:accent2>\n'
        f'      <a:accent3><a:srgbClr val="{palette["accent3"]}"/></a:accent3>\n'
        f'      <a:accent4><a:srgbClr val="{palette["accent4"]}"/></a:accent4>\n'
        f'      <a:accent5><a:srgbClr val="{palette["accent5"]}"/></a:accent5>\n'
        f'      <a:accent6><a:srgbClr val="{palette["accent6"]}"/></a:accent6>\n'
        f'      <a:hlink><a:srgbClr val="{palette["accent"]}"/></a:hlink>\n'
        f'      <a:folHlink><a:srgbClr val="{palette["accent3"]}"/></a:folHlink>\n'
        f'    </a:clrScheme>\n'
        f'    <a:fontScheme name="{tname}">\n'
        f'      <a:majorFont>\n'
        f'        <a:latin typeface="Calibri"/>\n'
        f'        <a:ea typeface=""/>\n'
        f'        <a:cs typeface=""/>\n'
        f'      </a:majorFont>\n'
        f'      <a:minorFont>\n'
        f'        <a:latin typeface="Calibri"/>\n'
        f'        <a:ea typeface=""/>\n'
        f'        <a:cs typeface=""/>\n'
        f'      </a:minorFont>\n'
        f'    </a:fontScheme>\n'
        f'    <a:fmtScheme name="{tname}">\n'
        f'      <a:fillStyleLst>\n'
        f'        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>\n'
        f'        <a:solidFill><a:schemeClr val="phClr"><a:tint val="90000"/></a:schemeClr></a:solidFill>\n'
        f'        <a:solidFill><a:schemeClr val="phClr"><a:shade val="85000"/></a:schemeClr></a:solidFill>\n'
        f'      </a:fillStyleLst>\n'
        f'      <a:lnStyleLst>\n'
        f'        <a:ln w="9525" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/><a:miter lim="800000"/></a:ln>\n'
        f'        <a:ln w="19050" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/><a:miter lim="800000"/></a:ln>\n'
        f'        <a:ln w="25400" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/><a:miter lim="800000"/></a:ln>\n'
        f'      </a:lnStyleLst>\n'
        f'      <a:effectStyleLst>\n'
        f'        <a:effectStyle><a:effectLst/></a:effectStyle>\n'
        f'        <a:effectStyle><a:effectLst/></a:effectStyle>\n'
        f'        <a:effectStyle><a:effectLst/></a:effectStyle>\n'
        f'      </a:effectStyleLst>\n'
        f'      <a:bgFillStyleLst>\n'
        f'        <a:solidFill><a:schemeClr val="phClr"/></a:solidFill>\n'
        f'        <a:solidFill><a:schemeClr val="phClr"><a:tint val="95000"/></a:schemeClr></a:solidFill>\n'
        f'        <a:solidFill><a:schemeClr val="phClr"><a:shade val="95000"/></a:schemeClr></a:solidFill>\n'
        f'      </a:bgFillStyleLst>\n'
        f'    </a:fmtScheme>\n'
        f'  </a:themeElements>\n'
        f'  <a:objectDefaults/>\n'
        f'  <a:extraClrSchemeLst/>\n'
        f'</a:theme>\n'
    )
    return xml.encode('utf-8')


def _build_slide_master_xml(theme_name: str, bg_color: str) -> bytes:
    """Build `ppt/slideMasters/slideMaster1.xml` with theme-appropriate color map and text styles."""
    if theme_name == 'dark':
        clr_map = (
            'bg1="dk1" tx1="lt1" bg2="dk2" tx2="lt2" '
            'accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" '
            'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"'
        )
    else:
        clr_map = (
            'bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" '
            'accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" '
            'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"'
        )

    xml = (
        f'{_XML_DECL}'
        f'<p:sldMaster xmlns:a="{_NS_A}" xmlns:r="{_NS_R}" xmlns:p="{_NS_P}">\n'
        f'  <p:cSld>\n'
        f'    <p:bg>\n'
        f'      <p:bgPr>\n'
        f'        <a:solidFill><a:srgbClr val="{bg_color}"/></a:solidFill>\n'
        f'        <a:effectLst/>\n'
        f'      </p:bgPr>\n'
        f'    </p:bg>\n'
        f'    <p:spTree>\n'
        f'      <p:nvGrpSpPr>\n'
        f'        <p:cNvPr id="1" name=""/>\n'
        f'        <p:cNvGrpSpPr/>\n'
        f'        <p:nvPr/>\n'
        f'      </p:nvGrpSpPr>\n'
        f'      <p:grpSpPr>\n'
        f'        <a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>\n'
        f'      </p:grpSpPr>\n'
        f'    </p:spTree>\n'
        f'  </p:cSld>\n'
        f'  <p:clrMap {clr_map}/>\n'
        f'  <p:sldLayoutIdLst>\n'
        f'    <p:sldLayoutId id="2147483649" r:id="rId1"/>\n'
        f'  </p:sldLayoutIdLst>\n'
        f'  <p:txStyles>\n'
        f'    <p:titleStyle>\n'
        f'      <a:lvl1pPr algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1">\n'
        f'        <a:defRPr sz="2400" b="1" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mj-lt"/><a:ea typeface="+mj-ea"/><a:cs typeface="+mj-cs"/></a:defRPr>\n'
        f'      </a:lvl1pPr>\n'
        f'    </p:titleStyle>\n'
        f'    <p:bodyStyle>\n'
        f'      <a:lvl1pPr marL="0" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1">\n'
        f'        <a:defRPr sz="1600" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr>\n'
        f'      </a:lvl1pPr>\n'
        f'    </p:bodyStyle>\n'
        f'    <p:otherStyle>\n'
        f'      <a:defPPr><a:defRPr lang="en-US"/></a:defPPr>\n'
        f'      <a:lvl1pPr marL="0" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1">\n'
        f'        <a:defRPr sz="1400" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr>\n'
        f'      </a:lvl1pPr>\n'
        f'    </p:otherStyle>\n'
        f'  </p:txStyles>\n'
        f'</p:sldMaster>\n'
    )
    return xml.encode('utf-8')


def _build_slide_layout_xml() -> bytes:
    """Build `ppt/slideLayouts/slideLayout1.xml` (clean Blank layout)."""
    xml = (
        f'{_XML_DECL}'
        f'<p:sldLayout xmlns:a="{_NS_A}" xmlns:r="{_NS_R}" xmlns:p="{_NS_P}" type="blank" preserve="1">\n'
        f'  <p:cSld name="Blank">\n'
        f'    <p:spTree>\n'
        f'      <p:nvGrpSpPr>\n'
        f'        <p:cNvPr id="1" name=""/>\n'
        f'        <p:cNvGrpSpPr/>\n'
        f'        <p:nvPr/>\n'
        f'      </p:nvGrpSpPr>\n'
        f'      <p:grpSpPr>\n'
        f'        <a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>\n'
        f'      </p:grpSpPr>\n'
        f'    </p:spTree>\n'
        f'  </p:cSld>\n'
        f'  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>\n'
        f'</p:sldLayout>\n'
    )
    return xml.encode('utf-8')


def _build_notes_master_xml() -> bytes:
    """Build `ppt/notesMasters/notesMaster1.xml` so speaker notes render reliably in all viewers."""
    xml = (
        f'{_XML_DECL}'
        f'<p:notesMaster xmlns:a="{_NS_A}" xmlns:r="{_NS_R}" xmlns:p="{_NS_P}">\n'
        f'  <p:cSld>\n'
        f'    <p:bg>\n'
        f'      <p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef>\n'
        f'    </p:bg>\n'
        f'    <p:spTree>\n'
        f'      <p:nvGrpSpPr>\n'
        f'        <p:cNvPr id="1" name=""/>\n'
        f'        <p:cNvGrpSpPr/>\n'
        f'        <p:nvPr/>\n'
        f'      </p:nvGrpSpPr>\n'
        f'      <p:grpSpPr>\n'
        f'        <a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>\n'
        f'      </p:grpSpPr>\n'
        f'      <p:sp>\n'
        f'        <p:nvSpPr>\n'
        f'          <p:cNvPr id="2" name="Slide Image Placeholder 1"/>\n'
        f'          <p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>\n'
        f'          <p:nvPr><p:ph type="sldImg"/></p:nvPr>\n'
        f'        </p:nvSpPr>\n'
        f'        <p:spPr>\n'
        f'          <a:xfrm><a:off x="685800" y="1143000"/><a:ext cx="5486400" cy="3086100"/></a:xfrm>\n'
        f'          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>\n'
        f'          <a:noFill/>\n'
        f'          <a:ln w="12700"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill></a:ln>\n'
        f'        </p:spPr>\n'
        f'      </p:sp>\n'
        f'      <p:sp>\n'
        f'        <p:nvSpPr>\n'
        f'          <p:cNvPr id="3" name="Notes Placeholder 2"/>\n'
        f'          <p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>\n'
        f'          <p:nvPr><p:ph type="body" idx="1"/></p:nvPr>\n'
        f'        </p:nvSpPr>\n'
        f'        <p:spPr>\n'
        f'          <a:xfrm><a:off x="685800" y="4572000"/><a:ext cx="5486400" cy="3886200"/></a:xfrm>\n'
        f'          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>\n'
        f'        </p:spPr>\n'
        f'        <p:txBody>\n'
        f'          <a:bodyPr vert="horz" lIns="91440" tIns="45720" rIns="91440" bIns="45720" rtlCol="0"/>\n'
        f'          <a:lstStyle/>\n'
        f'          <a:p><a:endParaRPr lang="en-US"/></a:p>\n'
        f'        </p:txBody>\n'
        f'      </p:sp>\n'
        f'    </p:spTree>\n'
        f'  </p:cSld>\n'
        f'  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
        f'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>\n'
        f'  <p:notesStyle>\n'
        f'    <a:lvl1pPr marL="0" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1">\n'
        f'      <a:defRPr sz="1200" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr>\n'
        f'    </a:lvl1pPr>\n'
        f'  </p:notesStyle>\n'
        f'</p:notesMaster>\n'
    )
    return xml.encode('utf-8')


def _build_notes_slide_xml(step_idx: int, total: int, slide_title: str, notes: str) -> tuple[bytes, int]:
    """Build `ppt/notesSlides/notesSlide{i}.xml` and return `(xml_bytes, paragraph_count)`."""
    clean_title = _clean_single_line(slide_title) or f'Step {step_idx}'
    header_line = f'Step {step_idx}/{total}: {clean_title}'
    clean_notes = _sanitize_xml_text(notes).replace('\r\n', '\n').replace('\r', '\n').strip()

    lines = [header_line]
    if clean_notes:
        lines.extend(clean_notes.split('\n'))

    paragraphs: list[str] = []
    for line in lines:
        if line:
            paragraphs.append(
                f'          <a:p><a:r><a:rPr lang="en-US" dirty="0"/>'
                f'<a:t>{_xml_escape(line)}</a:t></a:r>'
                f'<a:endParaRPr lang="en-US" dirty="0"/></a:p>\n'
            )
        else:
            paragraphs.append('          <a:p><a:endParaRPr lang="en-US" dirty="0"/></a:p>\n')

    xml = (
        f'{_XML_DECL}'
        f'<p:notes xmlns:a="{_NS_A}" xmlns:r="{_NS_R}" xmlns:p="{_NS_P}">\n'
        f'  <p:cSld>\n'
        f'    <p:spTree>\n'
        f'      <p:nvGrpSpPr>\n'
        f'        <p:cNvPr id="1" name=""/>\n'
        f'        <p:cNvGrpSpPr/>\n'
        f'        <p:nvPr/>\n'
        f'      </p:nvGrpSpPr>\n'
        f'      <p:grpSpPr>\n'
        f'        <a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>\n'
        f'      </p:grpSpPr>\n'
        f'      <p:sp>\n'
        f'        <p:nvSpPr>\n'
        f'          <p:cNvPr id="2" name="Slide Image Placeholder 1"/>\n'
        f'          <p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>\n'
        f'          <p:nvPr><p:ph type="sldImg"/></p:nvPr>\n'
        f'        </p:nvSpPr>\n'
        f'        <p:spPr/>\n'
        f'      </p:sp>\n'
        f'      <p:sp>\n'
        f'        <p:nvSpPr>\n'
        f'          <p:cNvPr id="3" name="Notes Placeholder 2"/>\n'
        f'          <p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>\n'
        f'          <p:nvPr><p:ph type="body" idx="1"/></p:nvPr>\n'
        f'        </p:nvSpPr>\n'
        f'        <p:spPr/>\n'
        f'        <p:txBody>\n'
        f'          <a:bodyPr/>\n'
        f'          <a:lstStyle/>\n'
        f'{"".join(paragraphs)}'
        f'        </p:txBody>\n'
        f'      </p:sp>\n'
        f'    </p:spTree>\n'
        f'  </p:cSld>\n'
        f'  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>\n'
        f'</p:notes>\n'
    )
    return xml.encode('utf-8'), len(paragraphs)


def _build_slide_xml(
    *,
    step_idx: int,
    total: int,
    slide: SlideInput,
    img_w: int,
    img_h: int,
    slide_cx: int,
    slide_cy: int,
    palette: dict[str, str],
    bg_color: str,
    show_header: bool,
) -> tuple[bytes, int]:
    """Build `ppt/slides/slide{i}.xml` and return `(xml_bytes, paragraph_count)`."""
    clean_title = _clean_single_line(slide.title) or f'Step {step_idx}'
    clean_sub = _clean_single_line(slide.subtitle)
    badge_label = f'Step {step_idx} / {total}'
    default_sub = f'{badge_label} — {clean_title}'
    alt_descr = default_sub if clean_title != badge_label else badge_label

    margin_x = 457200       # 0.5 in
    margin_bottom = 365760  # 0.4 in
    shapes: list[str] = []
    para_count = 0

    if show_header:
        margin_top = 274320   # 0.3 in
        header_h = 548640     # 0.6 in
        badge_w = 1371600     # 1.5 in
        badge_h = 381000      # 0.417 in
        badge_y = margin_top + (header_h - badge_h) // 2
        title_x = margin_x + badge_w + 182880  # +0.2 in gap
        title_w = max(914400, slide_cx - margin_x - title_x)
        divider_y = margin_top + header_h + 45720
        divider_h = 12700     # 1 pt hairline

        # 1. Native rounded-pill step counter badge (`Step i / N`)
        shapes.append(
            f'      <p:sp>\n'
            f'        <p:nvSpPr>\n'
            f'          <p:cNvPr id="2" name="Step Badge"/>\n'
            f'          <p:cNvSpPr/>\n'
            f'          <p:nvPr/>\n'
            f'        </p:nvSpPr>\n'
            f'        <p:spPr>\n'
            f'          <a:xfrm><a:off x="{margin_x}" y="{badge_y}"/><a:ext cx="{badge_w}" cy="{badge_h}"/></a:xfrm>\n'
            f'          <a:prstGeom prst="roundRect"><a:avLst><a:gd name="adj" fmla="val 50000"/></a:avLst></a:prstGeom>\n'
            f'          <a:solidFill><a:srgbClr val="{palette["badge_bg"]}"/></a:solidFill>\n'
            f'          <a:ln><a:noFill/></a:ln>\n'
            f'        </p:spPr>\n'
            f'        <p:txBody>\n'
            f'          <a:bodyPr wrap="none" lIns="73152" tIns="36576" rIns="73152" bIns="36576" anchor="ctr"/>\n'
            f'          <a:lstStyle/>\n'
            f'          <a:p>\n'
            f'            <a:pPr algn="ctr"/>\n'
            f'            <a:r>\n'
            f'              <a:rPr lang="en-US" sz="1200" b="1" dirty="0">\n'
            f'                <a:solidFill><a:srgbClr val="{palette["badge_fg"]}"/></a:solidFill>\n'
            f'                <a:latin typeface="+mj-lt"/>\n'
            f'              </a:rPr>\n'
            f'              <a:t>{_xml_escape(badge_label)}</a:t>\n'
            f'            </a:r>\n'
            f'            <a:endParaRPr lang="en-US" sz="1200" dirty="0"/>\n'
            f'          </a:p>\n'
            f'        </p:txBody>\n'
            f'      </p:sp>\n'
        )
        para_count += 1

        # 2. Native editable slide title shape (plus optional distinct subtitle run)
        show_distinct_sub = (
            bool(clean_sub)
            and clean_sub != clean_title
            and clean_sub != default_sub
            and clean_sub != badge_label
        )
        sub_run = ''
        if show_distinct_sub:
            sub_run = (
                f'            <a:r>\n'
                f'              <a:rPr lang="en-US" sz="1300" dirty="0">\n'
                f'                <a:solidFill><a:srgbClr val="{palette["muted"]}"/></a:solidFill>\n'
                f'                <a:latin typeface="+mn-lt"/>\n'
                f'              </a:rPr>\n'
                f'              <a:t>{_xml_escape("  —  " + clean_sub)}</a:t>\n'
                f'            </a:r>\n'
            )

        shapes.append(
            f'      <p:sp>\n'
            f'        <p:nvSpPr>\n'
            f'          <p:cNvPr id="3" name="Slide Title"/>\n'
            f'          <p:cNvSpPr txBox="1"/>\n'
            f'          <p:nvPr/>\n'
            f'        </p:nvSpPr>\n'
            f'        <p:spPr>\n'
            f'          <a:xfrm><a:off x="{title_x}" y="{margin_top}"/><a:ext cx="{title_w}" cy="{header_h}"/></a:xfrm>\n'
            f'          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>\n'
            f'          <a:noFill/>\n'
            f'          <a:ln><a:noFill/></a:ln>\n'
            f'        </p:spPr>\n'
            f'        <p:txBody>\n'
            f'          <a:bodyPr wrap="square" lIns="0" tIns="36576" rIns="0" bIns="36576" anchor="ctr"/>\n'
            f'          <a:lstStyle/>\n'
            f'          <a:p>\n'
            f'            <a:pPr algn="l"/>\n'
            f'            <a:r>\n'
            f'              <a:rPr lang="en-US" sz="1800" b="1" dirty="0">\n'
            f'                <a:solidFill><a:srgbClr val="{palette["text"]}"/></a:solidFill>\n'
            f'                <a:latin typeface="+mj-lt"/>\n'
            f'              </a:rPr>\n'
            f'              <a:t>{_xml_escape(clean_title)}</a:t>\n'
            f'            </a:r>\n'
            f'{sub_run}'
            f'            <a:endParaRPr lang="en-US" sz="1800" dirty="0"/>\n'
            f'          </a:p>\n'
            f'        </p:txBody>\n'
            f'      </p:sp>\n'
        )
        para_count += 1

        # 3. Subtle 1pt header divider bar
        shapes.append(
            f'      <p:sp>\n'
            f'        <p:nvSpPr>\n'
            f'          <p:cNvPr id="4" name="Header Divider"/>\n'
            f'          <p:cNvSpPr/>\n'
            f'          <p:nvPr/>\n'
            f'        </p:nvSpPr>\n'
            f'        <p:spPr>\n'
            f'          <a:xfrm><a:off x="{margin_x}" y="{divider_y}"/><a:ext cx="{slide_cx - 2 * margin_x}" cy="{divider_h}"/></a:xfrm>\n'
            f'          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>\n'
            f'          <a:solidFill><a:srgbClr val="{palette["divider"]}"/></a:solidFill>\n'
            f'          <a:ln><a:noFill/></a:ln>\n'
            f'        </p:spPr>\n'
            f'      </p:sp>\n'
        )

        box_x = margin_x
        box_y = divider_y + divider_h + 182880  # 0.2 in gap below divider
        box_w = slide_cx - 2 * margin_x
        box_h = slide_cy - box_y - margin_bottom
        pic_id = 5
    else:
        box_x = margin_x
        box_y = margin_bottom
        box_w = slide_cx - 2 * margin_x
        box_h = slide_cy - 2 * margin_bottom
        pic_id = 2

    img_x, img_y, img_cx, img_cy = _fit_image_rect(img_w, img_h, box_x, box_y, box_w, box_h)

    # Diagram picture element referencing rId2 (`../media/image{i}.png`)
    shapes.append(
        f'      <p:pic>\n'
        f'        <p:nvPicPr>\n'
        f'          <p:cNvPr id="{pic_id}" name="Diagram {step_idx}" descr="{_xml_escape(alt_descr)}"/>\n'
        f'          <p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>\n'
        f'          <p:nvPr/>\n'
        f'        </p:nvPicPr>\n'
        f'        <p:blipFill>\n'
        f'          <a:blip r:embed="rId2"/>\n'
        f'          <a:stretch><a:fillRect/></a:stretch>\n'
        f'        </p:blipFill>\n'
        f'        <p:spPr>\n'
        f'          <a:xfrm><a:off x="{img_x}" y="{img_y}"/><a:ext cx="{img_cx}" cy="{img_cy}"/></a:xfrm>\n'
        f'          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>\n'
        f'        </p:spPr>\n'
        f'      </p:pic>\n'
    )

    xml = (
        f'{_XML_DECL}'
        f'<p:sld xmlns:a="{_NS_A}" xmlns:r="{_NS_R}" xmlns:p="{_NS_P}">\n'
        f'  <p:cSld>\n'
        f'    <p:bg>\n'
        f'      <p:bgPr>\n'
        f'        <a:solidFill><a:srgbClr val="{bg_color}"/></a:solidFill>\n'
        f'        <a:effectLst/>\n'
        f'      </p:bgPr>\n'
        f'    </p:bg>\n'
        f'    <p:spTree>\n'
        f'      <p:nvGrpSpPr>\n'
        f'        <p:cNvPr id="1" name=""/>\n'
        f'        <p:cNvGrpSpPr/>\n'
        f'        <p:nvPr/>\n'
        f'      </p:nvGrpSpPr>\n'
        f'      <p:grpSpPr>\n'
        f'        <a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>\n'
        f'      </p:grpSpPr>\n'
        f'{"".join(shapes)}'
        f'    </p:spTree>\n'
        f'  </p:cSld>\n'
        f'  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>\n'
        f'</p:sld>\n'
    )
    return xml.encode('utf-8'), para_count


# ───────────────────────── public API ─────────────────────────
def build_pptx_bytes(
    slides: Sequence[SlideInput],
    *,
    title: str = 'Diagram Deck',
    theme: str = 'light',
    aspect: str = '16:9',
    show_header: bool = True,
    bg_hex: str | None = None,
) -> bytes:
    """Build a complete, deterministic `.pptx` archive in memory and return its bytes.

    Args:
        slides: Non-empty sequence of `SlideInput` objects (each providing valid PNG bytes or path).
        title: Presentation document title stored in `docProps/core.xml`.
        theme: Visual theme preset — `'light'` (default) or `'dark'`.
        aspect: Slide aspect ratio — `'16:9'` (default) or `'4:3'`.
        show_header: Render native editable PowerPoint step badge & title shapes above each diagram.
        bg_hex: Optional override for slide background color (e.g. `'#FFFFFF'` or `'0D1117'`).

    Raises:
        ValueError: If `slides` is empty, `theme`/`aspect`/`bg_hex` is invalid, or any PNG is invalid.
    """
    slide_list = list(slides)
    if not slide_list:
        raise ValueError('Cannot build PPTX: slides sequence must contain at least one SlideInput')

    theme_key = str(theme).strip().lower()
    if theme_key not in THEME_PRESETS:
        raise ValueError(f"Unsupported theme {theme!r}; expected one of: {', '.join(sorted(THEME_PRESETS))}")
    palette = THEME_PRESETS[theme_key]

    aspect_key = str(aspect).strip()
    if aspect_key not in ASPECT_SIZES:
        raise ValueError(f"Unsupported aspect ratio {aspect!r}; expected one of: {', '.join(ASPECT_SIZES)}")
    slide_cx, slide_cy, pres_format, sld_sz_type = ASPECT_SIZES[aspect_key]

    bg_color = _normalize_hex_color(bg_hex) if bg_hex is not None else palette['bg']

    # Validate & load all PNGs upfront before constructing archive parts
    loaded_slides: list[tuple[SlideInput, bytes, int, int]] = []
    for idx, sl in enumerate(slide_list, 1):
        png_bytes, img_w, img_h = _load_slide_png(sl, idx)
        loaded_slides.append((sl, png_bytes, img_w, img_h))

    n = len(loaded_slides)
    parts: dict[str, bytes] = {}

    # Package root & metadata
    parts['[Content_Types].xml'] = _build_content_types_xml(n)
    parts['_rels/.rels'] = _build_rels_xml([
        ('rId1', _RT_OFFICE_DOC, 'ppt/presentation.xml'),
        ('rId2', _RT_CORE_PROPS, 'docProps/core.xml'),
        ('rId3', _RT_EXT_PROPS, 'docProps/app.xml'),
    ])
    parts['docProps/core.xml'] = _build_core_props_xml(title)

    # Presentation root & shared parts
    parts['ppt/presentation.xml'] = _build_presentation_xml(n, slide_cx, slide_cy, sld_sz_type)
    pres_rels: list[tuple[str, str, str]] = [
        ('rId1', _RT_SLIDE_MASTER, 'slideMasters/slideMaster1.xml'),
        ('rId2', _RT_NOTES_MASTER, 'notesMasters/notesMaster1.xml'),
        ('rId3', _RT_PRES_PROPS, 'presProps.xml'),
        ('rId4', _RT_VIEW_PROPS, 'viewProps.xml'),
        ('rId5', _RT_THEME, 'theme/theme1.xml'),
        ('rId6', _RT_TABLE_STYLES, 'tableStyles.xml'),
    ]
    for i in range(1, n + 1):
        pres_rels.append((f'rId{6 + i}', _RT_SLIDE, f'slides/slide{i}.xml'))
    parts['ppt/_rels/presentation.xml.rels'] = _build_rels_xml(pres_rels)

    parts['ppt/presProps.xml'] = _build_pres_props_xml()
    parts['ppt/viewProps.xml'] = _build_view_props_xml()
    parts['ppt/tableStyles.xml'] = _build_table_styles_xml()
    parts['ppt/theme/theme1.xml'] = _build_theme_xml(palette)

    # Masters & blank slide layout
    parts['ppt/slideMasters/slideMaster1.xml'] = _build_slide_master_xml(theme_key, bg_color)
    parts['ppt/slideMasters/_rels/slideMaster1.xml.rels'] = _build_rels_xml([
        ('rId1', _RT_SLIDE_LAYOUT, '../slideLayouts/slideLayout1.xml'),
        ('rId2', _RT_THEME, '../theme/theme1.xml'),
    ])
    parts['ppt/slideLayouts/slideLayout1.xml'] = _build_slide_layout_xml()
    parts['ppt/slideLayouts/_rels/slideLayout1.xml.rels'] = _build_rels_xml([
        ('rId1', _RT_SLIDE_MASTER, '../slideMasters/slideMaster1.xml'),
    ])
    parts['ppt/notesMasters/notesMaster1.xml'] = _build_notes_master_xml()
    parts['ppt/notesMasters/_rels/notesMaster1.xml.rels'] = _build_rels_xml([
        ('rId1', _RT_THEME, '../theme/theme1.xml'),
    ])

    # Per-slide media, slide XML, notes XML, and rels
    total_paragraphs = 0
    slide_titles: list[str] = []
    for i, (sl, png_bytes, img_w, img_h) in enumerate(loaded_slides, 1):
        clean_title = _clean_single_line(sl.title) or f'Step {i}'
        slide_titles.append(clean_title)

        parts[f'ppt/media/image{i}.png'] = png_bytes

        slide_xml, slide_paras = _build_slide_xml(
            step_idx=i,
            total=n,
            slide=sl,
            img_w=img_w,
            img_h=img_h,
            slide_cx=slide_cx,
            slide_cy=slide_cy,
            palette=palette,
            bg_color=bg_color,
            show_header=show_header,
        )
        parts[f'ppt/slides/slide{i}.xml'] = slide_xml
        parts[f'ppt/slides/_rels/slide{i}.xml.rels'] = _build_rels_xml([
            ('rId1', _RT_SLIDE_LAYOUT, '../slideLayouts/slideLayout1.xml'),
            ('rId2', _RT_IMAGE, f'../media/image{i}.png'),
            ('rId3', _RT_NOTES_SLIDE, f'../notesSlides/notesSlide{i}.xml'),
        ])

        notes_xml, notes_paras = _build_notes_slide_xml(i, n, sl.title, sl.notes)
        parts[f'ppt/notesSlides/notesSlide{i}.xml'] = notes_xml
        parts[f'ppt/notesSlides/_rels/notesSlide{i}.xml.rels'] = _build_rels_xml([
            ('rId1', _RT_NOTES_MASTER, '../notesMasters/notesMaster1.xml'),
            ('rId2', _RT_SLIDE, f'../slides/slide{i}.xml'),
        ])

        total_paragraphs += slide_paras + notes_paras

    parts['docProps/app.xml'] = _build_app_props_xml(
        slide_titles,
        theme_name=palette['name'],
        pres_format=pres_format,
        paragraph_count=total_paragraphs,
    )

    # Package deterministically in sorted archive order with fixed timestamps
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode='w', compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname in sorted(parts.keys()):
            zi = zipfile.ZipInfo(filename=arcname, date_time=_ZIP_FIXED_TIME)
            zi.create_system = 3  # Unix
            zi.external_attr = 0o644 << 16
            zi.compress_type = zipfile.ZIP_STORED if arcname.lower().endswith('.png') else zipfile.ZIP_DEFLATED
            zf.writestr(zi, parts[arcname])
    return buf.getvalue()


def export_steps_pptx(
    slides: Sequence[SlideInput],
    out_path: str | pathlib.Path,
    *,
    title: str = 'Diagram Deck',
    theme: str = 'light',
    aspect: str = '16:9',
    show_header: bool = True,
    bg_hex: str | None = None,
) -> pathlib.Path:
    """Write a `.pptx` deck built from `slides` to `out_path` and return the resolved `Path`."""
    target = _validate_out_path_no_symlinks(out_path)
    data = build_pptx_bytes(
        slides,
        title=title,
        theme=theme,
        aspect=aspect,
        show_header=show_header,
        bg_hex=bg_hex,
    )
    target = _validate_out_path_no_symlinks(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix='.ve-pptx-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
            fh.flush()
        try:
            st_chk = os.lstat(target)
            if stat.S_ISLNK(st_chk.st_mode):
                raise ValueError(f'Refusing to overwrite symlink out_path: {target}')
        except FileNotFoundError:
            pass
        os.replace(tmp_name, str(target))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target


def _resolve_step_png(
    step_rec: dict,
    fallback_outputs: dict | None,
    out_dir: str | pathlib.Path | None,
    theme_key: str,
) -> tuple[str | pathlib.Path | None, bytes | None]:
    """Locate the Light or Dark PNG path/bytes for a single step entry from `ve_story.render_steps()`."""
    if step_rec.get('image_bytes') is not None:
        return None, bytes(step_rec['image_bytes'])

    preferred_keys = (
        ('darkPng', 'dark_png', 'dark', 'png')
        if theme_key == 'dark'
        else ('lightPng', 'light_png', 'light', 'png')
    )
    sources = [
        step_rec.get('outputs') if isinstance(step_rec.get('outputs'), dict) else {},
        fallback_outputs if isinstance(fallback_outputs, dict) else {},
        step_rec,
    ]
    for src in sources:
        for key in preferred_keys:
            val = src.get(key)
            if isinstance(val, (str, pathlib.Path)) and str(val).strip():
                return pathlib.Path(val), None

    if isinstance(step_rec.get('image_path'), (str, pathlib.Path)) and str(step_rec['image_path']).strip():
        return pathlib.Path(step_rec['image_path']), None

    step_name = step_rec.get('name')
    if out_dir and isinstance(step_name, str) and step_name.strip():
        clean_name = step_name.strip()
        if (
            '/' in clean_name
            or '\\' in clean_name
            or '..' in clean_name
            or '\x00' in clean_name
            or pathlib.Path(clean_name).name != clean_name
        ):
            raise ValueError(f'Unsafe step_name containing path traversal or separator: {step_name!r}')
        base_out = pathlib.Path(out_dir).resolve()
        cand = base_out / f'{clean_name}-{theme_key}.png'
        if not cand.resolve().is_relative_to(base_out):
            raise ValueError(f'Resolved step PNG path escapes out_dir: {step_name!r}')
        try:
            st = os.lstat(cand)
        except OSError:
            st = None
        if st is not None and not stat.S_ISLNK(st.st_mode) and stat.S_ISREG(st.st_mode):
            return cand, None

    return None, None


def export_from_steps_result(
    steps_result: dict,
    out_path: str | pathlib.Path,
    *,
    theme: str = 'light',
    aspect: str = '16:9',
    title: str | None = None,
    show_header: bool = True,
    bg_hex: str | None = None,
) -> pathlib.Path:
    """Export a `.pptx` slide deck directly from the dict returned by `ve_story.render_steps()`.

    Automatically selects each step's Light (`lightPng`) or Dark (`darkPng`) rendered PNG
    according to `theme`, carries forward step titles/subtitles/notes, and writes the deck
    to `out_path`.
    """
    if not isinstance(steps_result, dict):
        raise ValueError(f'steps_result must be a dict, got {type(steps_result).__name__}')

    theme_key = str(theme).strip().lower()
    if theme_key not in THEME_PRESETS:
        raise ValueError(f"Unsupported theme {theme!r}; expected one of: {', '.join(sorted(THEME_PRESETS))}")

    raw_steps = steps_result.get('steps')
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ValueError('steps_result contains no rendered steps')

    out_dir = steps_result.get('out_dir')
    top_step_outputs = (
        steps_result.get('outputs', {}).get('steps')
        if isinstance(steps_result.get('outputs'), dict)
        else None
    )

    slide_inputs: list[SlideInput] = []
    for idx, st in enumerate(raw_steps, 1):
        if not isinstance(st, dict):
            raise ValueError(f'Step entry {idx} in steps_result must be a dict, got {type(st).__name__}')
        fb_out = (
            top_step_outputs[idx - 1]
            if isinstance(top_step_outputs, list) and idx - 1 < len(top_step_outputs)
            else None
        )
        img_path, img_bytes = _resolve_step_png(st, fb_out, out_dir, theme_key)
        if img_path is None and img_bytes is None:
            expected_key = 'darkPng' if theme_key == 'dark' else 'lightPng'
            raise ValueError(
                f"Step {idx} ({st.get('name') or st.get('title') or idx}) has no {theme_key!r} PNG "
                f"(expected outputs[{expected_key!r}]; ensure steps were rendered without svg_only=True)"
            )
        step_num = st.get('step', idx)
        sl_title = str(st.get('title') or f'Step {step_num}')
        sl_sub = str(st.get('subtitle') or '')
        sl_notes = str(st.get('notes') or st.get('description') or '')
        slide_inputs.append(
            SlideInput(
                title=sl_title,
                image_path=img_path,
                image_bytes=img_bytes,
                notes=sl_notes,
                subtitle=sl_sub,
            )
        )

    deck_title = (
        str(title)
        if title is not None
        else str(steps_result.get('title') or steps_result.get('name') or 'Diagram Deck')
    )
    return export_steps_pptx(
        slide_inputs,
        out_path,
        title=deck_title,
        theme=theme_key,
        aspect=aspect,
        show_header=show_header,
        bg_hex=bg_hex,
    )
