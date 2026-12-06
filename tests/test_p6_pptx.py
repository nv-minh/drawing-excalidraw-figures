"""Tests for Phase P6 Item #5: Pure-stdlib PowerPoint `.pptx` exporter (`scripts/ve_pptx.py`)."""
from __future__ import annotations

import ast
import io
import pathlib
import posixpath
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib

import pytest

import ve_pptx
from ve_pptx import (
    SlideInput,
    build_pptx_bytes,
    export_from_steps_result,
    export_steps_pptx,
    read_png_dimensions,
)
import ve_story

ROOT = pathlib.Path(__file__).resolve().parents[1]

NS = {
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
    'ct': 'http://schemas.openxmlformats.org/package/2006/content-types',
    'rel': 'http://schemas.openxmlformats.org/package/2006/relationships',
    'dc': 'http://purl.org/dc/elements/1.1/',
    'ep': 'http://schemas.openxmlformats.org/officeDocument/2006/extended-properties',
    'vt': 'http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes',
}


# ───────────────────────── test helpers ─────────────────────────
def _png_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
    return struct.pack('>I', len(payload)) + chunk_type + payload + struct.pack('>I', crc)


def make_minimal_png(width: int, height: int, rgb: tuple[int, int, int] = (30, 90, 232)) -> bytes:
    """Create a genuine minimal valid RGB PNG image using pure stdlib (`struct` + `zlib`)."""
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    # Use a compact compressed scanline buffer; zlib compresses uniform rows to a few bytes even for 1600x400.
    row = b'\x00' + bytes(rgb) * width
    raw = row * height
    idat = zlib.compress(raw, level=1)
    return b'\x89PNG\r\n\x1a\n' + _png_chunk(b'IHDR', ihdr) + _png_chunk(b'IDAT', idat) + _png_chunk(b'IEND', b'')


def _resolve_rel_target(rels_path: str, target: str) -> str:
    """Resolve an OPC relationship `Target` relative to the source part owning `rels_path`."""
    if target.startswith('/'):
        return target.lstrip('/')
    if rels_path == '_rels/.rels':
        source_dir = ''
    else:
        # e.g. 'ppt/slides/_rels/slide1.xml.rels' -> source part dir is 'ppt/slides'
        rels_dir = posixpath.dirname(rels_path)
        assert rels_dir.endswith('_rels'), f'Unexpected rels path: {rels_path}'
        source_dir = posixpath.dirname(rels_dir)
    joined = posixpath.join(source_dir, target) if source_dir else target
    return posixpath.normpath(joined)


def _rels_path_for_part(part_path: str) -> str:
    d, name = posixpath.split(part_path)
    return posixpath.join(d, '_rels', f'{name}.rels') if d else f'_rels/{name}.rels'


def _assert_valid_ooxml_archive(pptx_bytes: bytes) -> zipfile.ZipFile:
    """Exhaustively verify ZIP integrity, XML well-formedness, content types, and ALL relationships."""
    zf = zipfile.ZipFile(io.BytesIO(pptx_bytes), 'r')
    assert zf.testzip() is None, 'Corrupt ZIP CRC detected'

    names = set(zf.namelist())
    assert '[Content_Types].xml' in names
    assert '_rels/.rels' in names

    # 1. Every XML and .rels file in the archive must parse cleanly with zero errors
    parsed: dict[str, ET.Element] = {}
    for name in zf.namelist():
        if name.endswith('.xml') or name.endswith('.rels'):
            raw = zf.read(name)
            try:
                parsed[name] = ET.fromstring(raw)
            except ET.ParseError as exc:
                pytest.fail(f'Invalid XML in {name}: {exc}')

    # 2. Content types must match every XML part (excluding [Content_Types].xml)
    ct_root = parsed['[Content_Types].xml']
    overrides = {
        el.attrib['PartName'].lstrip('/'): el.attrib['ContentType']
        for el in ct_root.findall('ct:Override', NS)
    }
    for part_name in overrides:
        assert part_name in names, f'[Content_Types].xml Override points to missing part: {part_name}'
    for name in names:
        if name.endswith('.xml') and name != '[Content_Types].xml':
            assert name in overrides, f'XML part missing [Content_Types].xml Override: {name}'

    # 3. Every Target in every .rels file must resolve to an actual zip entry
    rels_maps: dict[str, dict[str, str]] = {}
    for name, root in parsed.items():
        if not name.endswith('.rels'):
            continue
        rid_map: dict[str, str] = {}
        for rel in root.findall('rel:Relationship', NS):
            rid = rel.attrib['Id']
            target = rel.attrib['Target']
            assert rid not in rid_map, f'Duplicate relationship Id {rid} in {name}'
            resolved = _resolve_rel_target(name, target)
            assert resolved in names, f'Broken relationship in {name}: {rid} -> {target!r} (resolved {resolved!r})'
            rid_map[rid] = resolved
        rels_maps[name] = rid_map

    # 4. Every r:id / r:embed attribute in any XML part must exist in that part's .rels file
    r_id_attr = f'{{{NS["r"]}}}id'
    r_embed_attr = f'{{{NS["r"]}}}embed'
    for name, root in parsed.items():
        if name.endswith('.rels'):
            continue
        rids_used: list[str] = []
        for elem in root.iter():
            for attr in (r_id_attr, r_embed_attr):
                if attr in elem.attrib:
                    rids_used.append(elem.attrib[attr])
        if rids_used:
            rp = _rels_path_for_part(name)
            assert rp in rels_maps, f'Part {name} uses r:id/r:embed but has no rels file {rp}'
            for rid in rids_used:
                assert rid in rels_maps[rp], f'Part {name} references unknown {rid} not in {rp}'

    return zf


# ───────────────────────── tests ─────────────────────────
def test_pure_stdlib_imports_only():
    """scripts/ve_pptx.py must import strictly from Python 3 stdlib (zero external deps)."""
    src = (ROOT / 'scripts' / 've_pptx.py').read_text(encoding='utf-8')
    tree = ast.parse(src)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split('.')[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split('.')[0])
    non_stdlib = imported - sys.stdlib_module_names
    assert not non_stdlib, f've_pptx.py must be pure stdlib, found non-stdlib imports: {sorted(non_stdlib)}'


def test_multislide_ooxml_package_integrity_and_relationships():
    """3-slide deck with wide/square/tall PNGs produces valid ZIP, XML, and zero broken rels."""
    png_wide = make_minimal_png(1600, 400, (30, 90, 232))
    png_sq = make_minimal_png(600, 600, (0, 143, 121))
    png_tall = make_minimal_png(300, 1200, (143, 116, 190))

    slides = [
        SlideInput(title='Ingress Gateway', image_bytes=png_wide, notes='Edge traffic enters here.'),
        SlideInput(title='Auth Service', image_bytes=png_sq, notes='Verifies JWT claims.\nChecks revocation cache.'),
        SlideInput(title='Primary Database', image_bytes=png_tall, notes='Persists transaction atomically.'),
    ]
    data = build_pptx_bytes(slides, title='Microservices Walkthrough', theme='light', aspect='16:9')
    zf = _assert_valid_ooxml_archive(data)
    names = set(zf.namelist())

    # Required OOXML structure parts
    for expected in (
        '[Content_Types].xml',
        '_rels/.rels',
        'docProps/core.xml',
        'docProps/app.xml',
        'ppt/presentation.xml',
        'ppt/_rels/presentation.xml.rels',
        'ppt/slideMasters/slideMaster1.xml',
        'ppt/slideMasters/_rels/slideMaster1.xml.rels',
        'ppt/slideLayouts/slideLayout1.xml',
        'ppt/slideLayouts/_rels/slideLayout1.xml.rels',
        'ppt/theme/theme1.xml',
        'ppt/notesMasters/notesMaster1.xml',
        'ppt/notesMasters/_rels/notesMaster1.xml.rels',
    ):
        assert expected in names

    for i, expected_png in enumerate((png_wide, png_sq, png_tall), 1):
        assert f'ppt/slides/slide{i}.xml' in names
        assert f'ppt/slides/_rels/slide{i}.xml.rels' in names
        assert f'ppt/notesSlides/notesSlide{i}.xml' in names
        assert f'ppt/notesSlides/_rels/notesSlide{i}.xml.rels' in names
        assert zf.read(f'ppt/media/image{i}.png') == expected_png

    # Check ID ranges required by PowerPoint schema
    pres = ET.fromstring(zf.read('ppt/presentation.xml'))
    master_id = int(pres.find('.//p:sldMasterId', NS).attrib['id'])
    assert master_id >= 2147483648
    sld_ids = [int(el.attrib['id']) for el in pres.findall('.//p:sldId', NS)]
    assert sld_ids == [256, 257, 258]

    master = ET.fromstring(zf.read('ppt/slideMasters/slideMaster1.xml'))
    layout_id = int(master.find('.//p:sldLayoutId', NS).attrib['id'])
    assert layout_id >= 2147483648

    # Check docProps metadata
    core = ET.fromstring(zf.read('docProps/core.xml'))
    assert core.find('dc:title', NS).text == 'Microservices Walkthrough'
    app = ET.fromstring(zf.read('docProps/app.xml'))
    assert app.find('ep:Slides', NS).text == '3'
    assert app.find('ep:Notes', NS).text == '3'

    # Check unique cNvPr ids inside every slide spTree
    for i in range(1, 4):
        sld = ET.fromstring(zf.read(f'ppt/slides/slide{i}.xml'))
        ids = [int(el.attrib['id']) for el in sld.findall('.//p:cNvPr', NS)]
        assert len(ids) == len(set(ids)), f'Duplicate cNvPr ids in slide{i}.xml: {ids}'


@pytest.mark.parametrize('aspect,expected_cx,expected_cy', [
    ('16:9', 12192000, 6858000),
    ('4:3', 9144000, 6858000),
])
@pytest.mark.parametrize('show_header', [True, False])
def test_aspect_ratio_fitting_contain_within_bounds(aspect, expected_cx, expected_cy, show_header):
    """Images of wide, square, tall, and odd ratios preserve aspect ratio (<0.5% err) inside slide bounds."""
    dims = [
        (1600, 400),   # wide 4:1
        (600, 600),    # square 1:1
        (300, 1200),   # tall 1:4
        (1373, 719),   # non-integer ratio
    ]
    slides = [
        SlideInput(title=f'Shape {w}x{h}', image_bytes=make_minimal_png(w, h))
        for w, h in dims
    ]
    data = build_pptx_bytes(slides, aspect=aspect, show_header=show_header)
    zf = _assert_valid_ooxml_archive(data)

    pres = ET.fromstring(zf.read('ppt/presentation.xml'))
    sld_sz = pres.find('p:sldSz', NS)
    assert int(sld_sz.attrib['cx']) == expected_cx
    assert int(sld_sz.attrib['cy']) == expected_cy

    for idx, (src_w, src_h) in enumerate(dims, 1):
        sld = ET.fromstring(zf.read(f'ppt/slides/slide{idx}.xml'))
        pic = sld.find('.//p:pic', NS)
        assert pic is not None
        off = pic.find('./p:spPr/a:xfrm/a:off', NS)
        ext = pic.find('./p:spPr/a:xfrm/a:ext', NS)
        x, y = int(off.attrib['x']), int(off.attrib['y'])
        cx, cy = int(ext.attrib['cx']), int(ext.attrib['cy'])

        # Strictly within slide bounds
        assert x >= 0 and y >= 0
        assert cx > 0 and cy > 0
        assert x + cx <= expected_cx
        assert y + cy <= expected_cy

        # Aspect ratio preserved within 0.5%
        src_ratio = src_w / src_h
        placed_ratio = cx / cy
        rel_err = abs(placed_ratio - src_ratio) / src_ratio
        assert rel_err < 0.005, f'Aspect ratio distortion {rel_err:.4%} for {src_w}x{src_h}'

        # Centered horizontally within slide
        left_pad = x
        right_pad = expected_cx - (x + cx)
        assert abs(left_pad - right_pad) <= 2

        # When header is present, image must never collide with header shapes
        sp_nodes = sld.findall('./p:cSld/p:spTree/p:sp', NS)
        if show_header:
            assert len(sp_nodes) >= 2
            max_hdr_bottom = 0
            for sp in sp_nodes:
                h_off = sp.find('./p:spPr/a:xfrm/a:off', NS)
                h_ext = sp.find('./p:spPr/a:xfrm/a:ext', NS)
                max_hdr_bottom = max(max_hdr_bottom, int(h_off.attrib['y']) + int(h_ext.attrib['cy']))
            assert y > max_hdr_bottom
        else:
            assert len(sp_nodes) == 0


def test_speaker_notes_and_header_text_presence():
    """Speaker notes and editable header shapes contain expected step counters, titles, and notes."""
    png = make_minimal_png(800, 450)
    slides = [
        SlideInput(title='DNS Lookup', subtitle='Resolver to Authoritative', image_bytes=png, notes='Line 1\nLine 2'),
        SlideInput(title='TLS Handshake', subtitle='Step 2 / 2 — TLS Handshake', image_bytes=png, notes=''),
    ]
    data = build_pptx_bytes(slides, show_header=True)
    zf = _assert_valid_ooxml_archive(data)

    # Slide 1 header shapes: badge + title + distinct subtitle
    s1 = ET.fromstring(zf.read('ppt/slides/slide1.xml'))
    s1_texts = [t.text for t in s1.findall('.//a:t', NS) if t.text]
    assert 'Step 1 / 2' in s1_texts
    assert 'DNS Lookup' in s1_texts
    assert any('Resolver to Authoritative' in t for t in s1_texts)

    # Slide 2 subtitle duplicates default header format -> should not duplicate redundantly
    s2 = ET.fromstring(zf.read('ppt/slides/slide2.xml'))
    s2_texts = [t.text for t in s2.findall('.//a:t', NS) if t.text]
    assert 'Step 2 / 2' in s2_texts
    assert 'TLS Handshake' in s2_texts
    assert sum('TLS Handshake' in t for t in s2_texts) == 1

    # Speaker notes in notesSlide1.xml and notesSlide2.xml
    n1 = ET.fromstring(zf.read('ppt/notesSlides/notesSlide1.xml'))
    n1_texts = [t.text for t in n1.findall('.//a:t', NS) if t.text]
    assert n1_texts == ['Step 1/2: DNS Lookup', 'Line 1', 'Line 2']

    n2 = ET.fromstring(zf.read('ppt/notesSlides/notesSlide2.xml'))
    n2_texts = [t.text for t in n2.findall('.//a:t', NS) if t.text]
    assert n2_texts == ['Step 2/2: TLS Handshake']


def test_xml_escaping_unicode_and_control_char_stripping():
    """Special XML chars, Vietnamese diacritics, emoji, and illegal control chars never corrupt XML."""
    png = make_minimal_png(400, 300)
    nasty_title = '<script>&"Tiếng Việt 🚀\x00\x01\x07\x0b\x0c\x1f'
    nasty_notes = "Check <a & b> == \"ok\" && 'safe' — Tiếng Việt 🚀\x00\x02\nSecond line\x08!"
    nasty_deck = 'Deck <1> & "Tiếng Việt" 🚀\x00'

    data = build_pptx_bytes(
        [SlideInput(title=nasty_title, subtitle='<sub & "x">\x00', image_bytes=png, notes=nasty_notes)],
        title=nasty_deck,
    )
    zf = _assert_valid_ooxml_archive(data)

    # Verify decoded text preserves valid chars and strips illegal XML 1.0 control chars
    core = ET.fromstring(zf.read('docProps/core.xml'))
    assert core.find('dc:title', NS).text == 'Deck <1> & "Tiếng Việt" 🚀'

    sld1 = ET.fromstring(zf.read('ppt/slides/slide1.xml'))
    sld_texts = ''.join(t.text or '' for t in sld1.findall('.//a:t', NS))
    assert '<script>&"Tiếng Việt 🚀' in sld_texts
    assert '<sub & "x">' in sld_texts
    assert '\x00' not in sld_texts

    notes1 = ET.fromstring(zf.read('ppt/notesSlides/notesSlide1.xml'))
    notes_lines = [t.text or '' for t in notes1.findall('.//a:t', NS)]
    assert notes_lines[0] == 'Step 1/1: <script>&"Tiếng Việt 🚀'
    assert notes_lines[1] == "Check <a & b> == \"ok\" && 'safe' — Tiếng Việt 🚀"
    assert notes_lines[2] == 'Second line!'


def test_themes_light_dark_and_custom_bg_hex():
    """Light, Dark, and custom bg_hex apply exact expected sRGB colors to slides and theme."""
    png = make_minimal_png(640, 360)
    sl = [SlideInput(title='Overview', image_bytes=png)]

    light_zf = _assert_valid_ooxml_archive(build_pptx_bytes(sl, theme='light'))
    light_bg = ET.fromstring(light_zf.read('ppt/slides/slide1.xml')).find('.//p:bg//a:srgbClr', NS)
    assert light_bg.attrib['val'] == 'F8F9FA'

    dark_zf = _assert_valid_ooxml_archive(build_pptx_bytes(sl, theme='dark'))
    dark_bg = ET.fromstring(dark_zf.read('ppt/slides/slide1.xml')).find('.//p:bg//a:srgbClr', NS)
    assert dark_bg.attrib['val'] == '0D1117'
    dark_master = ET.fromstring(dark_zf.read('ppt/slideMasters/slideMaster1.xml'))
    assert dark_master.find('p:clrMap', NS).attrib['bg1'] == 'dk1'

    custom_zf = _assert_valid_ooxml_archive(build_pptx_bytes(sl, theme='light', bg_hex='#1a2b3c'))
    custom_bg = ET.fromstring(custom_zf.read('ppt/slides/slide1.xml')).find('.//p:bg//a:srgbClr', NS)
    assert custom_bg.attrib['val'] == '1A2B3C'

    short_zf = _assert_valid_ooxml_archive(build_pptx_bytes(sl, theme='dark', bg_hex='abc'))
    short_bg = ET.fromstring(short_zf.read('ppt/slides/slide1.xml')).find('.//p:bg//a:srgbClr', NS)
    assert short_bg.attrib['val'] == 'AABBCC'


def test_deterministic_byte_for_byte_output():
    """Repeated builds with identical inputs produce identical bytes, sorted entries, and fixed timestamps."""
    slides = [
        SlideInput(title='Step A', image_bytes=make_minimal_png(500, 300), notes='Alpha'),
        SlideInput(title='Step B', image_bytes=make_minimal_png(500, 500), notes='Beta'),
    ]
    b1 = build_pptx_bytes(slides, title='Deterministic', theme='dark', aspect='4:3')
    b2 = build_pptx_bytes(slides, title='Deterministic', theme='dark', aspect='4:3')
    assert b1 == b2

    with zipfile.ZipFile(io.BytesIO(b1), 'r') as zf:
        names = zf.namelist()
        assert names == sorted(names)
        for info in zf.infolist():
            assert info.date_time == (2026, 1, 1, 0, 0, 0)


def test_export_steps_pptx_writes_file_from_image_paths(tmp_path):
    """export_steps_pptx loads PNGs from disk paths, creates parent dirs, and writes a valid .pptx."""
    p1 = tmp_path / 'img1.png'
    p2 = tmp_path / 'img2.png'
    p1.write_bytes(make_minimal_png(1200, 600))
    p2.write_bytes(make_minimal_png(800, 800))

    out_file = tmp_path / 'nested' / 'deck.pptx'
    ret = export_steps_pptx(
        [
            SlideInput(title='First', image_path=p1, notes='From disk 1'),
            SlideInput(title='Second', image_path=str(p2), notes='From disk 2'),
        ],
        out_file,
        title='Disk Deck',
    )
    assert ret == out_file.resolve()
    assert ret.is_file()
    zf = _assert_valid_ooxml_archive(ret.read_bytes())
    assert zf.read('ppt/media/image1.png') == p1.read_bytes()
    assert zf.read('ppt/media/image2.png') == p2.read_bytes()


def test_export_from_steps_result_light_dark_and_ve_story_alignment(tmp_path):
    """export_from_steps_result seamlessly consumes ve_story.render_steps() dicts and switches light/dark PNGs."""
    # Generate real StepSpecs via ve_story.build_step_specs (pure Python) so titles/subtitles align 1:1
    spec = {
        'title': 'Order Pipeline',
        'elements': [
            {'t': 'box', 'id': 'client', 'label': 'Client', 'x': 40, 'y': 60, 'w': 140, 'h': 64},
            {'t': 'box', 'id': 'api', 'label': 'Order API', 'x': 260, 'y': 60, 'w': 150, 'h': 64},
            {'t': 'box', 'id': 'db', 'label': 'Postgres', 'x': 490, 'y': 60, 'w': 140, 'h': 64},
            {'t': 'arrow', 'from': 'client', 'to': 'api', 'label': '① POST /orders'},
            {'t': 'arrow', 'from': 'api', 'to': 'db', 'label': '② INSERT row'},
        ],
    }
    step_specs = ve_story.build_step_specs(spec)
    assert len(step_specs) >= 2

    light_pngs: list[bytes] = []
    dark_pngs: list[bytes] = []
    step_records: list[dict] = []
    for ss in step_specs:
        step_name = f'order-step-{ss.step}'
        lp = tmp_path / f'{step_name}-light.png'
        dp = tmp_path / f'{step_name}-dark.png'
        lb = make_minimal_png(960, 420, (240, 244, 250))
        db = make_minimal_png(960, 420, (13, 17, 23))
        lp.write_bytes(lb)
        dp.write_bytes(db)
        light_pngs.append(lb)
        dark_pngs.append(db)
        step_records.append({
            'step': ss.step,
            'total': ss.total,
            'title': ss.title,
            'subtitle': ss.subtitle,
            'name': step_name,
            'ok': True,
            'width': 960.0,
            'height': 420.0,
            'elements': len(ss.spec['elements']),
            'errors': [],
            'warnings': [],
            'svg': '<svg/>',
            'outputs': {
                'svg': str(tmp_path / f'{step_name}.svg'),
                'excalidraw': str(tmp_path / f'{step_name}.excalidraw'),
                'lightPng': str(lp),
                'darkPng': str(dp),
            },
        })

    steps_result = {
        'ok': True,
        'name': 'order',
        'out_dir': str(tmp_path),
        'step_count': len(step_records),
        'steps': step_records,
        'html_deck': str(tmp_path / 'order-steps.html'),
        'outputs': {
            'steps': [r['outputs'] for r in step_records],
            'html': str(tmp_path / 'order-steps.html'),
        },
    }

    # Export Light deck
    light_pptx = export_from_steps_result(steps_result, tmp_path / 'order-light.pptx', theme='light')
    lzf = _assert_valid_ooxml_archive(light_pptx.read_bytes())
    for i, lb in enumerate(light_pngs, 1):
        assert lzf.read(f'ppt/media/image{i}.png') == lb
    assert ET.fromstring(lzf.read('docProps/core.xml')).find('dc:title', NS).text == 'order'

    # Export Dark deck with custom title + 4:3 aspect
    dark_pptx = export_from_steps_result(
        steps_result,
        tmp_path / 'order-dark.pptx',
        theme='dark',
        aspect='4:3',
        title='Order Pipeline (Dark)',
    )
    dzf = _assert_valid_ooxml_archive(dark_pptx.read_bytes())
    for i, db in enumerate(dark_pngs, 1):
        assert dzf.read(f'ppt/media/image{i}.png') == db
    assert ET.fromstring(dzf.read('docProps/core.xml')).find('dc:title', NS).text == 'Order Pipeline (Dark)'
    assert ET.fromstring(dzf.read('ppt/slides/slide1.xml')).find('.//p:bg//a:srgbClr', NS).attrib['val'] == '0D1117'


def test_read_png_dimensions_and_error_handling(tmp_path):
    """Invalid PNGs, empty slide lists, missing files, and bad options raise clean ValueError."""
    assert read_png_dimensions(make_minimal_png(123, 456)) == (123, 456)

    with pytest.raises(ValueError, match='PNG'):
        read_png_dimensions(b'not a png at all 12345678901234567890')
    with pytest.raises(ValueError, match='24 bytes'):
        read_png_dimensions(b'\x89PNG\r\n\x1a\nshort')
    with pytest.raises(ValueError, match='IHDR'):
        read_png_dimensions(b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'NOPE' + struct.pack('>II', 10, 10))
    with pytest.raises(ValueError, match='dimensions'):
        read_png_dimensions(b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + struct.pack('>II', 0, 100))
    with pytest.raises(ValueError, match='bytes-like'):
        read_png_dimensions('not-bytes')  # type: ignore[arg-type]

    # Empty slides list
    with pytest.raises(ValueError, match='at least one'):
        build_pptx_bytes([])

    # Missing image data or non-existent path
    with pytest.raises(ValueError, match='image_bytes or image_path'):
        build_pptx_bytes([SlideInput(title='Empty')])
    with pytest.raises(ValueError, match='does not exist'):
        build_pptx_bytes([SlideInput(title='Missing', image_path=tmp_path / 'missing.png')])

    # Corrupt PNG bytes inside SlideInput
    with pytest.raises(ValueError, match='PNG'):
        build_pptx_bytes([SlideInput(title='Bad', image_bytes=b'GIF89a' + b'\x00' * 30)])

    # Invalid options
    valid_sl = [SlideInput(title='Ok', image_bytes=make_minimal_png(100, 100))]
    with pytest.raises(ValueError, match='theme'):
        build_pptx_bytes(valid_sl, theme='neon')
    with pytest.raises(ValueError, match='aspect'):
        build_pptx_bytes(valid_sl, aspect='21:9')
    with pytest.raises(ValueError, match='bg_hex'):
        build_pptx_bytes(valid_sl, bg_hex='not-a-color')

    # export_from_steps_result error cases (empty or svg_only without PNGs)
    with pytest.raises(ValueError, match='no rendered steps'):
        export_from_steps_result({'steps': []}, tmp_path / 'empty.pptx')
    with pytest.raises(ValueError, match='svg_only'):
        export_from_steps_result(
            {'name': 'x', 'steps': [{'step': 1, 'title': 'A', 'outputs': {'svg': 'a.svg'}}]},
            tmp_path / 'svg_only.pptx',
        )
