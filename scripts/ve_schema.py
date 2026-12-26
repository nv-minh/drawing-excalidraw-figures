"""JSON Schema generator, strict spec validator (with `difflib` suggestions), and curated color palettes.

Zero external dependencies — runs synchronously before launching Chromium so typos, invalid enums,
unknown keys, bad dimensions, and missing IDs fail fast in milliseconds.
"""
from __future__ import annotations

import difflib
import json
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / 'engine') not in sys.path:
    sys.path.insert(0, str(ROOT / 'engine'))
import theme as T  # noqa: E402
import ve_components as VC  # noqa: E402
import ve_connectors as VCONN  # noqa: E402
import ve_layout as VLAY  # noqa: E402
import ve_svg_sanitize as _SVGSAN  # noqa: E402


# ───────────────────────── Curated Color Palettes ─────────────────────────
# Each palette overrides a subset of T.TOKENS / T.FILL_TOKENS in (light, dark) pairs.
# All pairs are tuned for >= 4.5:1 text readability on paper/card and >= 5:1 ink on fills.
PALETTES: dict[str, dict[str, dict[str, tuple[str, str]]]] = {
    'default': {'tokens': {}, 'fills': {}},
    'warm': {
        'tokens': {
            'paper': ('#FAF7F2', '#1C1917'),
            'card':  ('#FFFDF9', '#25211E'),
            'bg':    ('#F2ECE3', '#151210'),
            'ink':   ('#261F1A', '#F2ECE4'),
            'muted': ('#6E6259', '#ABA097'),
            'line':  ('#C9BEB2', '#4D443D'),
            'fill-soft': ('#F1EBE1', '#2E2924'),
            'l4':      ('#B85D3B', '#E89270'),   # terracotta
            'l3':      ('#5C7A4B', '#98BF82'),   # olive
            'l6':      ('#8E4A6B', '#D48EB0'),   # plum
            'l7':      ('#7B5E3B', '#CFAF86'),   # bronze
            'err':     ('#B83737', '#EF7B7B'),   # crimson
            'warn':    ('#A86A14', '#F0B85A'),   # amber
            'node':    ('#3F7D58', '#7EC89B'),   # sage
            'heap':    ('#8A4F24', '#DCA270'),   # sienna
            'hot':     ('#A8325E', '#EB84AA'),   # mulberry
            'orange':  ('#B54812', '#F59B69'),   # burnt orange
            'cyan':    ('#29707A', '#73C6D1'),   # dusty teal
            'emerald': ('#2E734B', '#74C998'),   # pine sage
            'indigo':  ('#4F528C', '#A1A4E3'),   # warm slate-indigo
            'magenta': ('#943B78', '#DC8CC2'),   # orchid plum
            'gold':    ('#8F6810', '#EBC463'),   # ochre gold
        },
        'fills': {
            'fill-l4':      ('#F6DDD2', '#522C1D'),
            'fill-l3':      ('#DFEBDA', '#273820'),
            'fill-l6':      ('#EFE0E8', '#462535'),
            'fill-l7':      ('#EDE4D6', '#3E301E'),
            'fill-err':     ('#F7D7D7', '#582222'),
            'fill-warn':    ('#F8E5C4', '#523811'),
            'fill-node':    ('#D5ECD9', '#1D3E2A'),
            'fill-heap':    ('#F2DFCD', '#4A2C16'),
            'fill-hot':     ('#F5D8E4', '#4F1F33'),
            'fill-orange':  ('#F9DEC9', '#572A13'),
            'fill-cyan':    ('#D6EAEF', '#183C42'),
            'fill-emerald': ('#D4ECDD', '#183D28'),
            'fill-indigo':  ('#E1E2F2', '#282A4A'),
            'fill-magenta': ('#F0DCEB', '#471F3A'),
            'fill-gold':    ('#F7EBC9', '#4A360D'),
        },
    },
    'slate': {
        'tokens': {
            'paper': ('#F4F6F9', '#13171F'),
            'card':  ('#FFFFFF', '#1B212C'),
            'bg':    ('#E9EEF4', '#0E1117'),
            'ink':   ('#17202E', '#E6ECF4'),
            'muted': ('#5A677A', '#97A5B8'),
            'line':  ('#BDC7D6', '#3C4759'),
            'fill-soft': ('#E8EDF5', '#242C3B'),
            'l4':      ('#3B5BDB', '#8AA2FF'),   # indigo
            'l3':      ('#2B7A78', '#6AD1CE'),   # slate-teal
            'l6':      ('#5F4B8B', '#B09AE0'),   # slate-violet
            'l7':      ('#495057', '#ADB5BD'),   # steel
            'err':     ('#C23B4B', '#F07E8B'),
            'warn':    ('#9C6F19', '#E5B95C'),
            'node':    ('#2F7A53', '#71C99A'),
            'heap':    ('#87562E', '#D9A477'),
            'hot':     ('#AD316E', '#EE84B8'),
            'orange':  ('#B34714', '#F59B6E'),
            'cyan':    ('#1C7394', '#69CBEB'),
            'emerald': ('#1F7A58', '#68CFA8'),
            'indigo':  ('#3A4BB8', '#8F9EF5'),
            'magenta': ('#8E3599', '#D88AE3'),
            'gold':    ('#8C6B14', '#E8C666'),
        },
        'fills': {
            'fill-l4':      ('#DCE3FC', '#223166'),
            'fill-l3':      ('#D4EFEF', '#163B3A'),
            'fill-l6':      ('#E4DFF2', '#31264A'),
            'fill-l7':      ('#E2E6EA', '#2E343B'),
            'fill-err':     ('#F6D8DC', '#592028'),
            'fill-warn':    ('#F5E7C6', '#4E3910'),
            'fill-node':    ('#D4ECDF', '#1A3E2B'),
            'fill-heap':    ('#F0E1D2', '#472E1A'),
            'fill-hot':     ('#F6D8E7', '#4F1C36'),
            'fill-orange':  ('#F9DFD0', '#542613'),
            'fill-cyan':    ('#D3ECF5', '#133B4A'),
            'fill-emerald': ('#D2EFE3', '#133E2E'),
            'fill-indigo':  ('#DCE0F8', '#20285E'),
            'fill-magenta': ('#EEDAF2', '#441C4A'),
            'fill-gold':    ('#F5EBC9', '#47370F'),
        },
    },
    'ocean': {
        'tokens': {
            'paper': ('#F2F8FA', '#0F1A22'),
            'card':  ('#FAFEFF', '#162530'),
            'bg':    ('#E5F0F5', '#0A1218'),
            'ink':   ('#102836', '#E4F2F8'),
            'muted': ('#4E6E80', '#8FB0C2'),
            'line':  ('#B2CBD9', '#324E60'),
            'fill-soft': ('#E4F1F6', '#1E3240'),
            'l4':      ('#006D9C', '#56BFE8'),   # deep ocean
            'l3':      ('#00857A', '#52D1C6'),   # seafoam teal
            'l6':      ('#3D5A99', '#8CAAEB'),   # marine blue
            'l7':      ('#5E60CE', '#A6A8F5'),   # cobalt
            'err':     ('#C94A38', '#F28A7B'),   # coral red
            'warn':    ('#B07414', '#F0BC5E'),   # sand gold
            'node':    ('#1E8264', '#63CFAF'),   # kelp green
            'heap':    ('#8F5624', '#E0A36C'),
            'hot':     ('#B52D70', '#F086BA'),
            'orange':  ('#B24810', '#F59E6C'),
            'cyan':    ('#007499', '#52CEEE'),
            'emerald': ('#0E7D5C', '#5AD4AF'),
            'indigo':  ('#354DB3', '#8AA0F5'),
            'magenta': ('#8F34A3', '#D98AE8'),
            'gold':    ('#836309', '#EDC95F'),
        },
        'fills': {
            'fill-l4':      ('#CBEAF7', '#133C52'),
            'fill-l3':      ('#CCF0EC', '#113F3A'),
            'fill-l6':      ('#DAE3F7', '#213154'),
            'fill-l7':      ('#E0E0FA', '#2E2F66'),
            'fill-err':     ('#F9DCD7', '#59241D'),
            'fill-warn':    ('#F7E6C4', '#523810'),
            'fill-node':    ('#CEEFE5', '#154033'),
            'fill-heap':    ('#F2E1CE', '#472C15'),
            'fill-hot':     ('#F7D8E8', '#4F1A36'),
            'fill-orange':  ('#F9DFCE', '#542611'),
            'fill-cyan':    ('#CBEFF7', '#0F3C4D'),
            'fill-emerald': ('#CBF0E4', '#0E3F30'),
            'fill-indigo':  ('#D9E0F9', '#1D295C'),
            'fill-magenta': ('#EEDBF4', '#431C4D'),
            'fill-gold':    ('#F7ECC6', '#4A380C'),
        },
    },
    'pastel': {
        'tokens': {
            'paper': ('#FBFBFD', '#1B1C24'),
            'card':  ('#FFFFFF', '#232530'),
            'bg':    ('#F1F2F7', '#14151C'),
            'ink':   ('#272936', '#ECEEF6'),
            'muted': ('#6A6E82', '#A6AAC0'),
            'line':  ('#CBCEDF', '#45485C'),
            'fill-soft': ('#F0F1F8', '#2C2F3E'),
            'l4':      ('#4C6EF5', '#91A7FF'),   # periwinkle
            'l3':      ('#208C7E', '#6EE0D0'),   # mint
            'l6':      ('#845EF7', '#BBA6FF'),   # lavender
            'l7':      ('#C25B8E', '#F09CC5'),   # rose
            'err':     ('#D65363', '#F593A0'),   # soft berry
            'warn':    ('#B57622', '#F2C174'),   # peach amber
            'node':    ('#3E8E5A', '#83D19E'),   # sage
            'heap':    ('#9E6334', '#E5B084'),
            'hot':     ('#C24485', '#F294C4'),
            'orange':  ('#B54D1D', '#F7A983'),
            'cyan':    ('#197294', '#77D4F2'),
            'emerald': ('#1F7858', '#75D9B3'),
            'indigo':  ('#505CD6', '#9FA7FA'),
            'magenta': ('#A349B5', '#E39CF0'),
            'gold':    ('#87660B', '#F0D06E'),
        },
        'fills': {
            'fill-l4':      ('#E2E8FE', '#27356E'),
            'fill-l3':      ('#D6F5F0', '#16453F'),
            'fill-l6':      ('#ECE6FE', '#3A2B69'),
            'fill-l7':      ('#FAE3EE', '#54263D'),
            'fill-err':     ('#FCE0E4', '#5C232B'),
            'fill-warn':    ('#FCEBD2', '#543914'),
            'fill-node':    ('#DCF4E4', '#1E452C'),
            'fill-heap':    ('#F5E4D5', '#4D3019'),
            'fill-hot':     ('#FBE0EE', '#541F3B'),
            'fill-orange':  ('#FCE4D7', '#592B16'),
            'fill-cyan':    ('#D8F2FA', '#164152'),
            'fill-emerald': ('#D8F5E9', '#164534'),
            'fill-indigo':  ('#E3E5FC', '#282E66'),
            'fill-magenta': ('#F4E2F8', '#4A2254'),
            'fill-gold':    ('#FCF1CE', '#4D3B0F'),
        },
    },
    # ── v6 Curated Palettes (Cloud, Developer Themes & Colorblind-Safe) ──
    'cloud-vivid': {
        'tokens': {
            'paper': ('#F8FAFC', '#0F172A'),
            'card':  ('#FFFFFF', '#1E293B'),
            'bg':    ('#EEF2F7', '#090E1A'),
            'ink':   ('#0F172A', '#F1F5F9'),
            'muted': ('#475569', '#94A3B8'),
            'line':  ('#CBD5E1', '#334155'),
            'fill-soft': ('#F1F5F9', '#1E293B'),
            'l4':      ('#1A56DB', '#60A5FA'),   # GCP blue
            'l3':      ('#0D7A6F', '#2DD4BF'),   # analytics teal
            'l6':      ('#7C3AED', '#C084FC'),   # AI violet
            'l7':      ('#5B21B6', '#A78BFA'),   # AWS networking purple
            'err':     ('#DC2626', '#F87171'),   # security red
            'warn':    ('#B45309', '#FBBF24'),   # caution amber
            'node':    ('#15803D', '#4ADE80'),   # healthy green
            'heap':    ('#9A3412', '#FB923C'),   # disk rust
            'hot':     ('#BE185D', '#F472B6'),   # cache hot pink
            'orange':  ('#C2410C', '#FB923C'),   # AWS compute orange
            'cyan':    ('#0369A1', '#38BDF8'),   # Azure sky cyan
            'emerald': ('#047857', '#34D399'),   # AWS S3 emerald
            'indigo':  ('#3730A3', '#818CF8'),   # AWS DB indigo
            'magenta': ('#A21CAF', '#E879F9'),   # AWS integration magenta
            'gold':    ('#A16207', '#FACC15'),   # billing / sticky gold
        },
        'fills': {
            'fill-l4':      ('#DBEAFE', '#1E3A8A'),
            'fill-l3':      ('#CCFBF1', '#134E4A'),
            'fill-l6':      ('#F3E8FF', '#4C1D95'),
            'fill-l7':      ('#EDE9FE', '#3B1E78'),
            'fill-err':     ('#FEE2E2', '#7F1D1D'),
            'fill-warn':    ('#FEF3C7', '#6B3410'),
            'fill-node':    ('#DCFCE7', '#14532D'),
            'fill-heap':    ('#FFEDD5', '#5C240E'),
            'fill-hot':     ('#FCE7F3', '#6E143B'),
            'fill-orange':  ('#FFEDD5', '#61250C'),
            'fill-cyan':    ('#E0F2FE', '#0C4A6E'),
            'fill-emerald': ('#D1FAE5', '#064E3B'),
            'fill-indigo':  ('#E0E7FF', '#27236E'),
            'fill-magenta': ('#FAE8FF', '#5E1369'),
            'fill-gold':    ('#FEF9C3', '#5C3C09'),
        },
    },
    'nord': {
        'tokens': {
            'paper': ('#ECEFF4', '#242933'),
            'card':  ('#F7F9FC', '#2E3440'),
            'bg':    ('#E5E9F0', '#1D222B'),
            'ink':   ('#2E3440', '#ECEFF4'),
            'muted': ('#4C566A', '#9AA5B8'),
            'line':  ('#C2CAD8', '#434C5E'),
            'fill-soft': ('#E5E9F0', '#343B4A'),
            'l4':      ('#3B6699', '#81A1C1'),   # Nord Frost 3
            'l3':      ('#236D6B', '#8FBCBB'),   # Nord Frost 0
            'l6':      ('#834E7A', '#C892BD'),   # Nord Aurora purple
            'l7':      ('#4F5D95', '#9AB0E0'),   # Nord Frost 4
            'err':     ('#A63845', '#E07A85'),   # Nord Aurora red
            'warn':    ('#9E6716', '#EBCB8B'),   # Nord Aurora yellow
            'node':    ('#487842', '#A3BE8C'),   # Nord Aurora green
            'heap':    ('#8F4F2D', '#D99771'),   # Nord Aurora rust
            'hot':     ('#A33E68', '#E38AB0'),   # Arctic berry
            'orange':  ('#A34824', '#D08770'),   # Nord Aurora orange
            'cyan':    ('#26708A', '#88C0D0'),   # Nord Frost 1
            'emerald': ('#2E785D', '#8AC7AF'),   # Boreal pine
            'indigo':  ('#3F5494', '#8DA5E8'),   # Arctic indigo
            'magenta': ('#8F428C', '#D694D2'),   # Aurora violet
            'gold':    ('#7C5E12', '#EBCB8B'),   # Aurora gold
        },
        'fills': {
            'fill-l4':      ('#D8E3F0', '#2E4057'),
            'fill-l3':      ('#D7ECEB', '#274647'),
            'fill-l6':      ('#ECDFEA', '#472E43'),
            'fill-l7':      ('#DCE0F0', '#313954'),
            'fill-err':     ('#F2D8DC', '#572830'),
            'fill-warn':    ('#F5E8CE', '#4F3E1E'),
            'fill-node':    ('#DDEBD8', '#2F452E'),
            'fill-heap':    ('#F0DFD3', '#4D3021'),
            'fill-hot':     ('#F2DAE5', '#4F2739'),
            'fill-orange':  ('#F5DFD6', '#542F22'),
            'fill-cyan':    ('#D6E9F0', '#25424D'),
            'fill-emerald': ('#D6EBE3', '#244538'),
            'fill-indigo':  ('#DAE0F2', '#2B3657'),
            'fill-magenta': ('#EEDCEE', '#4A2948'),
            'fill-gold':    ('#F5ECD0', '#4D3E1C'),
        },
    },
    'catppuccin': {
        'tokens': {
            'paper': ('#EFF1F5', '#1E1E2E'),
            'card':  ('#FAFBFD', '#26263A'),
            'bg':    ('#E6E9EF', '#181825'),
            'ink':   ('#2E3044', '#CDD6F4'),
            'muted': ('#5C5F77', '#A6ADC8'),
            'line':  ('#BCC0CC', '#45475A'),
            'fill-soft': ('#E6E9EF', '#313244'),
            'l4':      ('#195CE6', '#89B4FA'),   # Blue
            'l3':      ('#126F74', '#94E2D5'),   # Teal
            'l6':      ('#7E36D6', '#CBA6F7'),   # Mauve
            'l7':      ('#5C52C7', '#B4BEFE'),   # Lavender
            'err':     ('#C7143A', '#F38BA8'),   # Red
            'warn':    ('#B06500', '#F9E2AF'),   # Peach/Yellow
            'node':    ('#2E7D22', '#A6E3A1'),   # Green
            'heap':    ('#9A4E22', '#EBA0AC'),   # Maroon
            'hot':     ('#BA3480', '#F5C2E7'),   # Pink
            'orange':  ('#B34208', '#FAB387'),   # Peach
            'cyan':    ('#04738C', '#89DCEB'),   # Sky
            'emerald': ('#197A50', '#94E2B8'),   # Mint
            'indigo':  ('#3649B8', '#99AAFF'),   # Sapphire
            'magenta': ('#9C2FA8', '#E29CF0'),   # Orchid
            'gold':    ('#835D04', '#F9E2AF'),   # Yellow
        },
        'fills': {
            'fill-l4':      ('#D9E5FD', '#263866'),
            'fill-l3':      ('#D4F0F0', '#1C4245'),
            'fill-l6':      ('#E9DCFC', '#3E2861'),
            'fill-l7':      ('#E2E0FA', '#302C5C'),
            'fill-err':     ('#FAD7DF', '#5C2232'),
            'fill-warn':    ('#FBE9C8', '#523B1B'),
            'fill-node':    ('#D8F2D5', '#224524'),
            'fill-heap':    ('#F5E0D5', '#4D2C26'),
            'fill-hot':     ('#F9DBE9', '#572844'),
            'fill-orange':  ('#FCE1D2', '#5C311E'),
            'fill-cyan':    ('#D4EFF5', '#1B414D'),
            'fill-emerald': ('#D4F2E4', '#1B4533'),
            'fill-indigo':  ('#DCE1FA', '#262F61'),
            'fill-magenta': ('#F2DCF8', '#4A2254'),
            'fill-gold':    ('#FAF0CB', '#4D3D19'),
        },
    },
    'tokyo-night': {
        'tokens': {
            'paper': ('#F4F5FA', '#1A1B26'),
            'card':  ('#FFFFFF', '#24283B'),
            'bg':    ('#E9EBF3', '#13141C'),
            'ink':   ('#1E2235', '#C0CAF5'),
            'muted': ('#565F89', '#8E99C7'),
            'line':  ('#C3C9DE', '#3B4261'),
            'fill-soft': ('#EAECEF', '#292E42'),
            'l4':      ('#2959AA', '#7AA2F7'),   # Tokyo Blue
            'l3':      ('#16756F', '#73DACA'),   # Tokyo Teal
            'l6':      ('#6D43B8', '#BB9AF7'),   # Tokyo Purple
            'l7':      ('#4B4BA6', '#9D7CD8'),   # Tokyo Violet
            'err':     ('#B82644', '#F7768E'),   # Tokyo Red
            'warn':    ('#9A6700', '#E0AF68'),   # Tokyo Amber
            'node':    ('#3D7826', '#9ECE6A'),   # Tokyo Green
            'heap':    ('#8F4E1E', '#E09B68'),   # Warm Copper
            'hot':     ('#B52B75', '#F282C0'),   # Neon Pink
            'orange':  ('#BA4E0A', '#FF9E64'),   # Tokyo Orange
            'cyan':    ('#0F6D8F', '#7DCFFF'),   # Tokyo Cyan
            'emerald': ('#197A54', '#73D9A6'),   # Tokyo Emerald
            'indigo':  ('#384CB8', '#8DA2FA'),   # Electric Indigo
            'magenta': ('#952FA8', '#DF85F0'),   # Neon Magenta
            'gold':    ('#8C6B0A', '#E0AF68'),   # Tokyo Gold
        },
        'fills': {
            'fill-l4':      ('#DCE5F7', '#24345C'),
            'fill-l3':      ('#D4F0EC', '#1A403E'),
            'fill-l6':      ('#E7DFFA', '#372859'),
            'fill-l7':      ('#E1E1F7', '#2E2A54'),
            'fill-err':     ('#F9D8DF', '#592331'),
            'fill-warn':    ('#F7E9C8', '#4F3A1C'),
            'fill-node':    ('#DFEFD5', '#2B4222'),
            'fill-heap':    ('#F4E1D0', '#4A2D18'),
            'fill-hot':     ('#F8D9E9', '#541F3D'),
            'fill-orange':  ('#FCE1CE', '#592F1A'),
            'fill-cyan':    ('#D4EEF8', '#1A3E52'),
            'fill-emerald': ('#D5F0E4', '#1A4232'),
            'fill-indigo':  ('#DCE1FA', '#26305E'),
            'fill-magenta': ('#F1DCF7', '#472154'),
            'fill-gold':    ('#F7ECC8', '#4A3918'),
        },
    },
    'solarized': {
        'tokens': {
            'paper': ('#FDF6E3', '#002B36'),
            'card':  ('#FFFDF5', '#073642'),
            'bg':    ('#F3EBD3', '#00212B'),
            'ink':   ('#073642', '#EEE8D5'),
            'muted': ('#586E75', '#93A1A1'),
            'line':  ('#CFC6AE', '#2E5661'),
            'fill-soft': ('#EEE8D5', '#0B3E4B'),
            'l4':      ('#1C6EA4', '#5CAEE0'),   # Sol Blue
            'l3':      ('#1A7A71', '#4ECDC4'),   # Sol Cyan-Teal
            'l6':      ('#5B5EA6', '#9CA0E6'),   # Sol Violet
            'l7':      ('#6D4B9E', '#B494E3'),   # Deep Violet
            'err':     ('#C22926', '#F27472'),   # Sol Red
            'warn':    ('#946B00', '#E0B538'),   # Sol Yellow
            'node':    ('#597500', '#A4C73E'),   # Sol Green
            'heap':    ('#8C4F16', '#DB9D5E'),   # Warm Umber
            'hot':     ('#B82B6B', '#F07EB2'),   # Sol Magenta
            'orange':  ('#B84214', '#F0885B'),   # Sol Orange
            'cyan':    ('#167580', '#4DC8D6'),   # Sol Cyan
            'emerald': ('#1F7A4D', '#5CD49A'),   # Deep Green
            'indigo':  ('#3B50A3', '#8BA0EB'),   # Sol Indigo
            'magenta': ('#9C2B87', '#E37ED0'),   # Sol Orchid
            'gold':    ('#8A6A00', '#E5BE49'),   # Sol Gold
        },
        'fills': {
            'fill-l4':      ('#D8EAF5', '#103D57'),
            'fill-l3':      ('#D5EFEB', '#0E4240'),
            'fill-l6':      ('#E2E3F5', '#272952'),
            'fill-l7':      ('#E7DFF5', '#31234D'),
            'fill-err':     ('#F9D9D7', '#541E1D'),
            'fill-warn':    ('#F7E9BD', '#47360A'),
            'fill-node':    ('#E5EFC8', '#2E3D0B'),
            'fill-heap':    ('#F3E0CB', '#452A12'),
            'fill-hot':     ('#F7D8E6', '#4F1B33'),
            'fill-orange':  ('#F9DDD0', '#522211'),
            'fill-cyan':    ('#D4EEF2', '#0D3F47'),
            'fill-emerald': ('#D5EFE2', '#10402A'),
            'fill-indigo':  ('#DCE1F5', '#1F2B54'),
            'fill-magenta': ('#F2DAF0', '#471B40'),
            'fill-gold':    ('#F7EBC0', '#45350A'),
        },
    },
    'forest': {
        'tokens': {
            'paper': ('#F5F7F2', '#111A14'),
            'card':  ('#FCFDFB', '#18241C'),
            'bg':    ('#E9EFE5', '#0B120D'),
            'ink':   ('#17261C', '#E6F0E8'),
            'muted': ('#4E6354', '#94AB9B'),
            'line':  ('#C2D1C6', '#334739'),
            'fill-soft': ('#E8F0E8', '#203025'),
            'l4':      ('#286685', '#73BBE0'),   # Stream Blue
            'l3':      ('#1B7865', '#62D1BA'),   # Fern Teal
            'l6':      ('#734F8C', '#C09AD9'),   # Heather
            'l7':      ('#4D5E8C', '#99ACD9'),   # Mountain Slate
            'err':     ('#B83735', '#ED7B79'),   # Berry Red
            'warn':    ('#9E6B12', '#E8B858'),   # Amber Leaf
            'node':    ('#24753A', '#6BD487'),   # Pine Green
            'heap':    ('#854D22', '#D99E6E'),   # Cedar Bark
            'hot':     ('#A83464', '#EB84AE'),   # Wild Rose
            'orange':  ('#BA4E1A', '#F09769'),   # Terracotta
            'cyan':    ('#1B7387', '#68CCE3'),   # Creek Cyan
            'emerald': ('#147A4B', '#5AD99D'),   # Moss Emerald
            'indigo':  ('#3D4E99', '#91A2EB'),   # Dusk Indigo
            'magenta': ('#8F388A', '#D98AD4'),   # Woodland Plum
            'gold':    ('#8A6A0C', '#E8C65E'),   # Sunlit Ochre
        },
        'fills': {
            'fill-l4':      ('#D7E8F2', '#183B4D'),
            'fill-l3':      ('#D3EFE9', '#134037'),
            'fill-l6':      ('#E9E0F0', '#392847'),
            'fill-l7':      ('#DFE4F2', '#26304A'),
            'fill-err':     ('#F6D8D7', '#54201F'),
            'fill-warn':    ('#F6E8C7', '#4D360E'),
            'fill-node':    ('#D3EED9', '#174023'),
            'fill-heap':    ('#F0E0D1', '#452B16'),
            'fill-hot':     ('#F5D8E4', '#4D1D32'),
            'fill-orange':  ('#F7DFD2', '#522613'),
            'fill-cyan':    ('#D3ECF2', '#133C47'),
            'fill-emerald': ('#D0F0E0', '#10402A'),
            'fill-indigo':  ('#DCE0F5', '#212A52'),
            'fill-magenta': ('#EEDCEB', '#451E43'),
            'fill-gold':    ('#F5EBC7', '#47370D'),
        },
    },
    'okabe-ito': {
        # Scientific colorblind-safe palette (Okabe & Ito) tuned for WCAG AA in Light & Dark
        'tokens': {
            'paper': ('#F7F8FA', '#12151C'),
            'card':  ('#FFFFFF', '#1A1F29'),
            'bg':    ('#ECEFF4', '#0B0D12'),
            'ink':   ('#11161F', '#EDF1F7'),
            'muted': ('#525D70', '#9AA6BA'),
            'line':  ('#C2CAD6', '#384152'),
            'fill-soft': ('#EDF0F5', '#232936'),
            'l4':      ('#005A9C', '#56B4E9'),   # Okabe Blue / Sky
            'l3':      ('#007A5E', '#3DD1A9'),   # Okabe Bluish Green
            'l6':      ('#9E4A7D', '#E096C2'),   # Okabe Reddish Purple
            'l7':      ('#2B4C8C', '#7FA4EB'),   # Deep Navy
            'err':     ('#B53A00', '#F07F4D'),   # Okabe Vermilion
            'warn':    ('#9E6300', '#E69F00'),   # Okabe Orange-Amber
            'node':    ('#007855', '#36CC9F'),   # Okabe Teal-Green
            'heap':    ('#7D4E1D', '#D49E66'),   # Earth Ochre
            'hot':     ('#A63D78', '#E88AC0'),   # Reddish Magenta
            'orange':  ('#B85500', '#F2A33C'),   # Okabe Orange
            'cyan':    ('#006E9C', '#56B4E9'),   # Okabe Sky Blue
            'emerald': ('#007D5C', '#3ED4AC'),   # Bluish Emerald
            'indigo':  ('#004D8C', '#69A8E8'),   # Deep Okabe Blue
            'magenta': ('#94437A', '#DE8EC4'),   # Okabe Purple
            'gold':    ('#876C00', '#F0E442'),   # Okabe Yellow
        },
        'fills': {
            'fill-l4':      ('#D2E6F7', '#113757'),
            'fill-l3':      ('#CEF0E6', '#0D4034'),
            'fill-l6':      ('#F3DFEB', '#4A243C'),
            'fill-l7':      ('#D9E3F5', '#1C2E52'),
            'fill-err':     ('#F9DCD0', '#54210B'),
            'fill-warn':    ('#F8E6C4', '#4D330A'),
            'fill-node':    ('#CEEFE4', '#0D3F30'),
            'fill-heap':    ('#EFE0CF', '#422B14'),
            'fill-hot':     ('#F5DCEB', '#4D1F3B'),
            'fill-orange':  ('#FAE2C8', '#542A0A'),
            'fill-cyan':    ('#CFEAFA', '#0E3C52'),
            'fill-emerald': ('#CDF0E7', '#0D4033'),
            'fill-indigo':  ('#D2E3F5', '#103052'),
            'fill-magenta': ('#F2DDEB', '#47213B'),
            'fill-gold':    ('#F7F0C4', '#473B0A'),
        },
    },
    # Excalidraw's own Open Color swatches on white paper; strokes are one step darker where the original is under 4.5:1
    'excalidraw': {
        'tokens': {
            'paper': ('#FFFFFF', '#121212'),
            'card':  ('#FFFFFF', '#1B1C1F'),
            'bg':    ('#F8F9FA', '#0B0B0C'),
            'ink':   ('#1E1E1E', '#E9ECEF'),
            'muted': ('#5C6370', '#A5ADB8'),
            'line':  ('#CED4DA', '#3B4048'),
            'fill-soft': ('#F1F3F5', '#1F2226'),
            'l2':      ('#495057', '#ADB5BD'),   # gray
            'l3':      ('#087F5B', '#38D9A9'),   # teal
            'l4':      ('#1971C2', '#74C0FC'),   # blue
            'l6':      ('#6741D9', '#B197FC'),   # violet
            'l7':      ('#5F3DC4', '#9775FA'),   # deep violet
            'err':     ('#E03131', '#FF8787'),   # red
            'warn':    ('#A15C00', '#FFD43B'),   # amber
            'node':    ('#28823A', '#69DB7C'),   # green
            'heap':    ('#8A4B1A', '#E8A86B'),   # brown
            'hot':     ('#C2255C', '#FAA2C1'),   # pink
            'orange':  ('#CF4A0E', '#FFA94D'),   # orange
            'cyan':    ('#0B7285', '#66D9E8'),   # cyan
            'emerald': ('#4A7C0C', '#A9E34B'),   # lime
            'indigo':  ('#3B5BDB', '#91A7FF'),   # indigo
            'magenta': ('#9C36B5', '#E599F7'),   # grape
            'gold':    ('#9A6700', '#FFE066'),   # yellow
        },
        'fills': {
            'fill-l2':      ('#E9ECEF', '#2B3035'),
            'fill-l3':      ('#96F2D7', '#0B3D2E'),
            'fill-l4':      ('#A5D8FF', '#123A5C'),
            'fill-l6':      ('#D0BFFF', '#33246B'),
            'fill-l7':      ('#E5DBFF', '#2B1F57'),
            'fill-err':     ('#FFC9C9', '#5C1A1A'),
            'fill-warn':    ('#FFEC99', '#4D3800'),
            'fill-node':    ('#B2F2BB', '#17401F'),
            'fill-heap':    ('#F0DCC8', '#43270F'),
            'fill-hot':     ('#FCC2D7', '#551430'),
            'fill-orange':  ('#FFD8A8', '#56260A'),
            'fill-cyan':    ('#99E9F2', '#0B3B44'),
            'fill-emerald': ('#D8F5A2', '#2C3F0B'),
            'fill-indigo':  ('#BAC8FF', '#1F2C66'),
            'fill-magenta': ('#EEBEFA', '#481A54'),
            'fill-gold':    ('#FFF3BF', '#4D3C00'),
        },
    },
}


def load_palette(spec_val, chet_fn):
    """Resolve `--palette` / spec `palette` (built-in name or JSON file path) into a normalized dict."""
    if not spec_val or spec_val == 'default':
        return {'name': 'default', 'tokens': {}, 'fills': {}}
    if isinstance(spec_val, dict):
        return _normalize_custom_palette(spec_val, 'inline', chet_fn)
    name = str(spec_val).strip()
    if name in PALETTES:
        return {'name': name, **PALETTES[name]}
    p = pathlib.Path(name)
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
        except json.JSONDecodeError as ex:
            chet_fn(f"palette file '{name}' is not valid JSON: {ex}")
        if not isinstance(data, dict):
            chet_fn(f"palette file '{name}' must contain a JSON object")
        return _normalize_custom_palette(data, p.stem, chet_fn)
    near = difflib.get_close_matches(name, list(PALETTES), n=3, cutoff=0.45)
    hint = f" Did you mean: {', '.join(near)}?" if near else ''
    chet_fn(f"palette '{name}' is not a built-in palette ({' '.join(PALETTES)}) or an existing JSON file.{hint}")


_PALETTE_KEY_RE = re.compile(r'[a-z][a-z0-9-]*')
_HEX_COLOR_RE = re.compile(r'#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})')


def _validate_palette_key(k, section, name, chet_fn):
    if not isinstance(k, str) or not _PALETTE_KEY_RE.fullmatch(k):
        chet_fn(f"palette '{name}': invalid {section} key {k!r} (must match ^[a-z][a-z0-9-]*$)")


def _validate_palette_hex(val, where, name, chet_fn):
    if not isinstance(val, str) or not _HEX_COLOR_RE.fullmatch(val):
        chet_fn(f"palette '{name}': {where} must be a valid hex color (#RGB/#RGBA/#RRGGBB/#RRGGBBAA), got {val!r}")
    return val


def _normalize_custom_palette(data, name, chet_fn):
    """Accept either `{tokens: {k: [l, d]}, fills: {...}}` or `{light: {k: hex}, dark: {k: hex}}`."""
    if not isinstance(data, dict):
        chet_fn(f"palette '{name}' must be a JSON object")
    for sec in ('tokens', 'fills', 'light', 'dark', 'fillLight', 'fillDark'):
        sec_val = data.get(sec)
        if sec_val is not None and not isinstance(sec_val, dict):
            chet_fn(f"palette '{name}': '{sec}' must be a JSON object, got {type(sec_val).__name__}")
    tokens: dict[str, tuple[str, str]] = {}
    fills: dict[str, tuple[str, str]] = {}
    if 'tokens' in data or 'fills' in data:
        for k, pair in (data.get('tokens') or {}).items():
            _validate_palette_key(k, 'tokens', name, chet_fn)
            if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
                chet_fn(f"palette '{name}': tokens['{k}'] must be a [lightHex, darkHex] pair")
            lh = _validate_palette_hex(pair[0], f"tokens['{k}'][0]", name, chet_fn)
            dh = _validate_palette_hex(pair[1], f"tokens['{k}'][1]", name, chet_fn)
            tokens[k] = (lh, dh)
        for k, pair in (data.get('fills') or {}).items():
            _validate_palette_key(k, 'fills', name, chet_fn)
            fk = k if k.startswith('fill-') else f'fill-{k}'
            if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
                chet_fn(f"palette '{name}': fills['{k}'] must be a [lightHex, darkHex] pair")
            lh = _validate_palette_hex(pair[0], f"fills['{k}'][0]", name, chet_fn)
            dh = _validate_palette_hex(pair[1], f"fills['{k}'][1]", name, chet_fn)
            fills[fk] = (lh, dh)
    else:
        light = data.get('light') or {}
        dark = data.get('dark') or {}
        fill_l = data.get('fillLight') or {}
        fill_d = data.get('fillDark') or {}
        for k in set(light) | set(dark):
            _validate_palette_key(k, 'light/dark', name, chet_fn)
            base = T.TOKENS.get(k) or T.UI_TOKENS.get(k) or ('#171B24', '#EDF0F4')
            lh = _validate_palette_hex(light[k], f"light['{k}']", name, chet_fn) if k in light else base[0]
            dh = _validate_palette_hex(dark[k], f"dark['{k}']", name, chet_fn) if k in dark else base[1]
            tokens[k] = (lh, dh)
        for k in set(fill_l) | set(fill_d):
            _validate_palette_key(k, 'fillLight/fillDark', name, chet_fn)
            fk = k if k.startswith('fill-') else f'fill-{k}'
            base = T.FILL_TOKENS.get(fk, ('#E2E8F0', '#2D3748'))
            lh = _validate_palette_hex(fill_l[k], f"fillLight['{k}']", name, chet_fn) if k in fill_l else base[0]
            dh = _validate_palette_hex(fill_d[k], f"fillDark['{k}']", name, chet_fn) if k in fill_d else base[1]
            fills[fk] = (lh, dh)
    return {'name': name, 'tokens': tokens, 'fills': fills}


def palette_css(pal, scoped_svg=False):
    """Build CSS variable override snippet for a non-default palette."""
    if not pal or (not pal.get('tokens') and not pal.get('fills')):
        return ''
    light_parts = [f'--{k}:{v[0]}' for k, v in pal.get('tokens', {}).items()]
    light_parts += [f'--{k}:{v[0]}' for k, v in pal.get('fills', {}).items()]
    dark_parts = [f'--{k}:{v[1]}' for k, v in pal.get('tokens', {}).items()]
    dark_parts += [f'--{k}:{v[1]}' for k, v in pal.get('fills', {}).items()]
    l_css, d_css = ';'.join(light_parts), ';'.join(dark_parts)
    if scoped_svg:
        return (f'svg[data-ve-fig]{{{l_css}}}'
                f'@media (prefers-color-scheme:dark){{svg[data-ve-fig]{{{d_css}}}}}'
                f'[data-theme="light"] svg[data-ve-fig],svg[data-ve-fig][data-theme="light"]{{{l_css}}}'
                f'[data-theme="dark"] svg[data-ve-fig],svg[data-ve-fig][data-theme="dark"]{{{d_css}}}')
    return (f':root,:root[data-theme="light"]{{{l_css}}}'
            f'@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{{d_css}}}}}'
            f':root[data-theme="dark"]{{{d_css}}}')


def remap_exca_palette(els, pal):
    """Remap default light hexes in `.excalidraw` elements to the active palette's light hexes."""
    if not pal or (not pal.get('tokens') and not pal.get('fills')):
        return els
    hex_map = {}
    for k, (lh, _dh) in pal.get('tokens', {}).items():
        if k in T.LIGHT:
            hex_map[T.LIGHT[k].lower()] = lh
    for k, (lh, _dh) in pal.get('fills', {}).items():
        if k in T.FILL_LIGHT:
            hex_map[T.FILL_LIGHT[k].lower()] = lh
    if not hex_map:
        return els
    out = []
    for e in els:
        ne = dict(e)
        for fld in ('strokeColor', 'backgroundColor'):
            v = ne.get(fld)
            if isinstance(v, str) and v.lower() in hex_map:
                ne[fld] = hex_map[v.lower()]
        out.append(ne)
    return out


# ───────────────────────── Spec Schema & Keys ─────────────────────────
SPEC_TOP_KEYS = frozenset({
    '$schema', '_', 'title', 'caption', 'strategy', 'source',
    'elements', 'extends', 'remove', 'dimBase',
    'style', 'target', 'iconStyle', 'palette', 'colorMode', 'canvasBg', 'variant',
    'surface', 'elevation', 'fontPreset',
    'autoLegend', 'header', 'footer',
    'elbow', 'corner', 'autoRoute', 'autoSpread', 'jumps',
    'transparent', 'frameless', 'standaloneSvg',
    'layout', 'layoutGap', 'layoutRankGap', 'layoutAlign',
    'steps', 'animate', 'awsLint',
})

RELATIVE_KEYS = frozenset({
    'rightOf', 'leftOf', 'below', 'above',
    'alignX', 'alignY', 'alignLeft', 'alignRight', 'alignTop', 'alignBottom',
    'centerX', 'centerY', 'gap', 'relGap', 'gapX', 'gapY', 'dx', 'dy',
})

COMMON_KEYS = frozenset({
    't', 'id', 'x', 'y', 'w', 'h', '_',
    'color', 'fill', 'fillStyle', 'textColor', 'weight', 'dashed', 'dotted', 'rough', 'opacity', 'sharp',
    'under', 'ghost', 'panel', 'chart', 'text', 'sub', 'size', 'align', 'valign',
    'icon', 'logo', 'iconStyle', 'iconPos', 'iconSize', 'tag', 'tags', 'labelPos', 'step',
    'shadow', 'variant', 'subColor', 'category',
    'surface', 'elevation', 'glow', 'ribbon', 'fontWeight',
    'statusDot', 'badgePos', 'metrics', 'tech', 'ports', 'replicas', 'colSpan', 'rowSpan',
    'link', 'tooltip',
}) | RELATIVE_KEYS

TYPE_KEYS: dict[str, frozenset[str]] = {
    'box': COMMON_KEYS,
    'ellipse': COMMON_KEYS,
    'diamond': COMMON_KEYS,
    'text': COMMON_KEYS | {'mono'},
    'image': COMMON_KEYS | {'fileId', 'dataURL'},
    'raw': COMMON_KEYS | {'elements'},
    'anchor': COMMON_KEYS | {'shape'},
    'line': COMMON_KEYS | {'points', 'closed', 'smooth', 'corner', 'elbow'},
    'arrow': COMMON_KEYS | {
        'from', 'to', 'points', 'fromSide', 'toSide', 'fromAt', 'toAt',
        'route', 'shift', 'bend', 'tension', 'smooth', 'corner', 'elbow', 'clearance',
        'head', 'tail', 'both', 'barGap',
        'edgeKind', 'traffic',
        'labelAt', 'labelDx', 'labelDy', 'labelColor', 'labelStyle',
        'step', 'edgeBadge', 'stepAt', 'badgeAt', 'stepColor', 'stepSize',
        'pill', 'protocol', 'pillFill', 'pillColor', 'pillAt', 'pillDx', 'pillDy', 'pillSize',
        'double', 'jump', 'jumpRadius', 'axis', 'legend', 'bar', 'note_ptr',
    },
    'fanout': COMMON_KEYS | {
        'from', 'to', 'dir', 'side', 'fromAt', 'toAt', 'shift', 'corner', 'elbow', 'head', 'labelColor', 'labelDx', 'labelDy',
        'edgeKind', 'traffic', 'busStyle',
        'step', 'stepColor', 'pill', 'protocol', 'pillColor', 'pillFill', 'pillDx', 'pillDy', 'pillSize',
        'labelStyle', 'double',
    },
    'fanin': COMMON_KEYS | {
        'from', 'to', 'dir', 'side', 'fromAt', 'toAt', 'shift', 'corner', 'elbow', 'head', 'labelColor', 'labelDx', 'labelDy', 'labelAt',
        'edgeKind', 'traffic', 'busStyle',
        'step', 'stepColor', 'pill', 'protocol', 'pillColor', 'pillFill', 'pillDx', 'pillDy', 'pillSize',
        'labelStyle', 'double',
    },
    'trunk': COMMON_KEYS | {
        'from', 'to', 'dir', 'side', 'fromAt', 'toAt', 'shift', 'corner', 'elbow', 'head', 'labelColor', 'labelDx', 'labelDy', 'labelAt',
        'edgeKind', 'traffic', 'busStyle',
        'step', 'stepColor', 'pill', 'protocol', 'pillColor', 'pillFill', 'pillDx', 'pillDy', 'pillSize',
        'labelStyle', 'double',
    },
    'pair': COMMON_KEYS | {
        'from', 'to', 'req', 'res', 'reqColor', 'resColor', 'reqDashed', 'resDashed', 'resWeight',
        'reqHead', 'resHead', 'reqStep', 'resStep', 'reqPill', 'resPill',
        'edgeKind', 'traffic',
        'spread', 'curved', 'bend', 'fromSide', 'toSide', 'route', 'clearance', 'elbow', 'corner', 'double', 'jump', 'labelColor', 'labelStyle',
    },
    'callout': COMMON_KEYS | {'from', 'to', 'fromSide', 'toSide', 'fromAt', 'toAt', 'title', 'titleColor', 'corner', 'elbow', 'labelColor'},
    'frame': COMMON_KEYS | {'title', 'titleColor', 'subColor', 'zone', 'provider', 'contains', 'padding', 'padX', 'padY', 'padTop', 'padBottom', 'padLeft', 'padRight'},
    'cloudzone': COMMON_KEYS | {'title', 'titleColor', 'subColor', 'zone', 'provider', 'contains', 'padding', 'padX', 'padY', 'padTop', 'padBottom', 'padLeft', 'padRight'},
    'boundary': COMMON_KEYS | {'dir', 'x1', 'x2', 'y1', 'y2', 'between', 'extend'},
    'cells': COMMON_KEYS | {'dir', 'cw', 'ch', 'labels', 'widths', 'marks', 'index', 'title', 'titleColor'},
    'grid': COMMON_KEYS | {'cw', 'ch', 'rows', 'marks', 'title'},
    'table': COMMON_KEYS | {'cols', 'rh', 'head', 'rows', 'marks', 'title'},
    'entity': COMMON_KEYS | {'name', 'fields'},
    'code': COMMON_KEYS | {'title', 'lineNumbers', 'startLine', 'highlight', 'diff'},
    'axis': COMMON_KEYS | {'dir', 'length', 'ticks', 'label'},
    'span': COMMON_KEYS | {'dir', 'x1', 'x2', 'y1', 'y2', 'side'},
    'plot': COMMON_KEYS | {'bars', 'lines', 'thresholds', 'max', 'xmax', 'xlabel', 'ylabel', 'xticks', 'yticks'},
    'sequence': COMMON_KEYS | {'actors', 'messages', 'step', 'aw'},
    'tree': COMMON_KEYS | {'dir', 'nw', 'nh', 'dx', 'dy', 'root', 'edgeColor', 'lines'},
    'ring': COMMON_KEYS | {'cx', 'cy', 'r', 'arcs', 'nodes', 'ticks'},
    'lanes': COMMON_KEYS | {'labelW', 'lanes'},
    'swimlane': COMMON_KEYS | {'lanes', 'nodes', 'edges', 'laneW', 'laneH', 'rowH', 'headH', 'headW', 'labelW', 'colW', 'nw', 'nh', 'dir'},
    'start': COMMON_KEYS | {'d'},
    'end': COMMON_KEYS | {'d'},
    'badge': COMMON_KEYS | {'d', 'n'},
    'cross': COMMON_KEYS | {'seq'},
    'check': COMMON_KEYS,
    'note': COMMON_KEYS | {'to', 'fromSide', 'toSide', 'fromAt', 'toAt', 'route', 'shift', 'bend', 'head'},
    'legend': COMMON_KEYS | {'dir', 'items', 'title', 'titleColor', 'frame', 'box', 'cols'},
    'steps': COMMON_KEYS | {'items', 'title', 'start', 'numColor'},
    'card': COMMON_KEYS | {'title', 'titleColor', 'mono'},
    'flow': COMMON_KEYS | {'steps', 'title', 'textSize', 'start', 'exampleX', 'exampleMono'},
    'group': COMMON_KEYS | {'dx', 'dy', 'dim', 'prefix', 'elements'},
    'row': COMMON_KEYS | {'elements'},
    'col': COMMON_KEYS | {'elements'},
    'icon': COMMON_KEYS | {'name', 'keepText'},
    'db': COMMON_KEYS | {'kind', 'tiers'},
    'cache': COMMON_KEYS | {'bolt'},
    'bucket': COMMON_KEYS,
    'queue': COMMON_KEYS | {'kind', 'items', 'n', 'mw'},
    'pipe': COMMON_KEYS | {'segments'},
    'gateway': COMMON_KEYS | {'kind'},
    'lb': COMMON_KEYS | {'kind'},
    'service': COMMON_KEYS | {'kind', 'replicas'},
    'stack': COMMON_KEYS | {'n'},
    'window': COMMON_KEYS | {'kind', 'title'},
    'cloud': COMMON_KEYS | {'kind'},
    'doc': COMMON_KEYS,
    'person': COMMON_KEYS,
    'monitor': COMMON_KEYS | {'kind'},
    'ai': COMMON_KEYS | {'kind'},
    'rack': COMMON_KEYS | {'kind'},
    'net': COMMON_KEYS | {'kind'},
    'eip': COMMON_KEYS | {'kind'},
    'repo': COMMON_KEYS | {'kind'},
    'lake': COMMON_KEYS | {'kind'},
    'ledger': COMMON_KEYS | {'kind'},
    'cluster': COMMON_KEYS | {'kind'},
    'bus': COMMON_KEYS | {'kind'},
    'node': COMMON_KEYS | {'preset', 'kind', 'provider', 'service', 'category', 'replicas', 'bolt', 'tiers', 'segments', 'items', 'n', 'mw', 'title'},
    'cloudsvc': COMMON_KEYS | {'provider', 'service', 'kind', 'category'},
    # Phase P4 semantic & diagram primitives
    'c4': COMMON_KEYS | {'kind', 'tech', 'title', 'desc', 'badge', 'contains', 'padding', 'padX', 'padY', 'padTop', 'padBottom', 'padLeft', 'padRight', 'external'},
    'k8s': COMMON_KEYS | {'kind', 'title', 'replicas', 'contains', 'padding', 'padX', 'padY', 'padTop', 'padBottom', 'padLeft', 'padRight'},
    'uml': COMMON_KEYS | {'kind', 'title', 'name', 'stereotype', 'attributes', 'attrs', 'methods', 'fields', 'ports'},
    'state': COMMON_KEYS | {'kind', 'title', 'name', 'actions', 'entry', 'exit', 'do', 'history', 'd', 'contains', 'padding', 'padX', 'padY', 'padTop', 'padBottom', 'padLeft', 'padRight', 'final', 'initial'},
    'brace': COMMON_KEYS | {'side', 'x1', 'x2', 'y1', 'y2', 'dir', 'depth', 'for', 'target', 'targets'},
    'sticky': COMMON_KEYS | {'title', 'titleColor', 'author', 'fold'},
    'bubble': COMMON_KEYS | {'to', 'tail', 'tailSide', 'toSide', 'title'},
    'gantt': COMMON_KEYS | {'tasks', 'start', 'end', 'unit', 'ticks', 'rowH', 'labelW', 'title', 'titleColor', 'today'},
    'mindmap': COMMON_KEYS | {'root', 'children', 'layout', 'dir', 'dx', 'dy', 'nw', 'nh'},
    'bar': COMMON_KEYS | {'dir', 'bars', 'items', 'data', 'series', 'stacked', 'max', 'title', 'titleColor', 'showValues', 'unit', 'legend', 'labelW', 'rowH'},
    'donut': COMMON_KEYS | {'cx', 'cy', 'r', 'innerR', 'innerRatio', 'slices', 'centerText', 'centerLabel', 'centerSub', 'legend', 'showPct', 'title', 'titleColor', 'unit'},
    # Phase P7 next-gen primitives
    'matrix': COMMON_KEYS | {'title', 'titleColor', 'xAxis', 'yAxis', 'quadrants', 'items'},
    'funnel': COMMON_KEYS | {'title', 'titleColor', 'stages', 'showRates', 'unit'},
    'trace': COMMON_KEYS | {'title', 'titleColor', 'spans', 'unit', 'totalMs', 'labelW', 'rowH'},
    'sankey': COMMON_KEYS | {'title', 'titleColor', 'nodes', 'flows', 'unit', 'nodeW'},
    'wireframe': COMMON_KEYS | {'device', 'title', 'titleColor', 'url', 'sections', 'blocks'},
    # Phase P9C geometric shapes, 2.5D isostack, rich actors & comparison matrix
    'hexagon': COMMON_KEYS | {'kind'},
    'octagon': COMMON_KEYS | {'chamfer'},
    'parallelogram': COMMON_KEYS | {'skew'},
    'trapezoid': COMMON_KEYS | {'inset', 'inverted'},
    'chevron': COMMON_KEYS | {'dir'},
    'stadium': COMMON_KEYS,
    'pill': COMMON_KEYS,
    'cylinder': COMMON_KEYS | {'capRatio'},
    'banner': COMMON_KEYS | {'both'},
    'isostack': COMMON_KEYS | {'title', 'titleColor', 'layers', 'planeH', 'depth', 'gap', 'leaders', 'labelSize'},
    'actor': COMMON_KEYS | {'role', 'kind'},
    'comparison': COMMON_KEYS | {'title', 'titleColor', 'columns', 'cols', 'rows', 'cornerLabel', 'labelW', 'colW', 'rowH', 'headH'},
    # Phase P10C AI & Systems Diagrams
    'context_window': COMMON_KEYS | {'title', 'titleColor', 'segments', 'maxTokens'},
    'packet': COMMON_KEYS | {'title', 'titleColor', 'fields', 'bitsPerRow', 'rowH'},
    'radar': COMMON_KEYS | {'title', 'titleColor', 'r', 'rings', 'quadrants', 'blips', 'legend'},
    'datastruct': COMMON_KEYS | {'title', 'titleColor', 'kind', 'nodes', 'links', 'items', 'levels', 'buckets', 'cellW', 'cellH', 'rowH', 'gapX', 'gapY', 'head', 'tail'},
    'isoscene': COMMON_KEYS | {'title', 'titleColor', 'tileSize', 'planeGap', 'showGrid', 'planes', 'nodes', 'edges'},
}

VALID_SIDES = ('top', 'bottom', 'left', 'right')
VALID_BUS_DIRS = ('right', 'left', 'down', 'up')
VALID_ROUTES = ('auto', 'astar', 'hv', 'vh', 'hvh', 'vhv', 'u-top', 'u-bottom', 'u-left', 'u-right', 'spline', 'cubic')
VALID_FILL_STYLES = ('solid', 'hachure', 'cross-hatch')
VALID_ALIGNS = ('left', 'center', 'right')
VALID_VALIGNS = ('top', 'middle', 'bottom')
VALID_ICON_STYLES = ('brand', 'vector', 'none')
VALID_COLOR_MODES = ('minimal', 'cloud', 'provider', 'tier', 'role')
VALID_CANVAS_BGS = ('plain', 'dot-grid', 'grid', 'blueprint')
VALID_VARIANTS = ('silhouette', 'tile', 'card', 'badge', 'iso')
VALID_SURFACES = ('flat', 'gradient', 'glass', 'hatch')
VALID_FONT_PRESETS = ('auto', 'sketch', 'technical', 'editorial', 'mono-tech')
VALID_FONT_WEIGHTS = ('normal', 'regular', 'medium', 'semibold', 'bold', '400', '500', '600', '700')
VALID_STATUS_DOTS = ('healthy', 'ok', 'up', 'active', 'degraded', 'warn', 'warning', 'slow', 'down', 'error', 'critical', 'failed', 'beta', 'preview', 'new', 'deprecated', 'idle', 'paused')
VALID_BADGE_POS = ('corner', 'top-right', 'tr', 'none')
VALID_DATASTRUCT_KINDS = ('btree', 'linked-list', 'ring-buffer', 'hash-table', 'lsm-levels')
VALID_ACTOR_ROLES = ('user', 'developer', 'admin', 'bot', 'team', 'attacker')
VALID_EDGE_KINDS = ('sync', 'async', 'stream', 'mtls', 'encrypted', 'realtime', 'replication', 'fallback', 'error')
VALID_TRAFFIC_LEVELS = ('high', 'medium', 'low')
VALID_AUTO_LEGEND = ('bottom', 'right')
VALID_HEADER_KEYS = frozenset({'title', 'subtitle', 'badge', 'color', 'align'})
VALID_FOOTER_KEYS = frozenset({'text', 'source', 'right', 'color'})
VALID_ICON_POS = ('badge', 'top-right', 'top-left', 'bottom-right', 'bottom-left', 'tr', 'tl', 'br', 'bl', 'top', 'left')
VALID_LABEL_POS = ('inside', 'below', 'above', 'left', 'right', 'center')
VALID_LABEL_STYLES = ('plain', 'pill', 'auto-halo', 'halo')
VALID_LAYOUT_MODES = ('manual', 'dag-lr', 'dag-tb', 'dag-auto', 'radial', 'grid', 'bento')
VALID_LAYOUT_ALIGNS = ('center', 'start', 'end')
VALID_LAYOUT_DICT_KEYS = frozenset({
    'mode', 'rankGap', 'nodeGap', 'pad', 'align', 'labelAwareGap',
    'center', 'radius', 'ringGap', 'startAngle', 'cols', 'gapX', 'gapY', 'rowH', 'width',
})
VALID_C4_KINDS = ('person', 'system', 'container', 'component', 'external', 'boundary')
VALID_K8S_KINDS = ('ingress', 'ing', 'svc', 'service', 'deployment', 'deploy', 'pod', 'statefulset', 'sts', 'pvc', 'secret', 'configmap', 'cm', 'cronjob', 'cj', 'namespace', 'ns')
VALID_UML_KINDS = ('class', 'interface', 'abstract', 'component')
VALID_STATE_KINDS = ('state', 'initial', 'final', 'choice', 'composite')
VALID_SWIMLANE_DIRS = ('vertical', 'horizontal', 'y', 'x', 'v', 'h')
VALID_LEGEND_KINDS = ('box', 'line', 'dashed', 'double', 'dot', 'icon')
VALID_BUBBLE_TAILS = ('bl', 'br', 'tl', 'tr', 'left', 'right', 'top', 'bottom', 'thought')
VALID_MINDMAP_LAYOUTS = ('radial', 'right', 'left')
VALID_BAR_DIRS = ('vertical', 'horizontal', 'v', 'h', 'x', 'y')
VALID_ANIMATE_MODES = ('flow', 'pulse', 'steps', 'packets')
VALID_STEP_OBJ_KEYS = frozenset({'title', 'notes', 'show', 'highlight', 'dim', 'hide', 'cumulative', 'replace'})
VALID_MATRIX_QUADRANTS = ('tl', 'tr', 'bl', 'br')
VALID_TRACE_STATUSES = ('ok', 'error', 'warn')
VALID_WIREFRAME_DEVICES = ('browser', 'mobile', 'tablet', 'modal')
VALID_WIREFRAME_KINDS = ('nav', 'header', 'hero', 'sidebar', 'cards', 'form', 'table', 'chart', 'list', 'cta', 'footer', 'split')


def _suggest(val, pool):
    near = difflib.get_close_matches(str(val), [str(x) for x in pool], n=3, cutoff=0.5)
    return f" Did you mean: {', '.join(near)}?" if near else ''


def _is_finite_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _collect_declared_ids(els, out_ids):
    for e in els or []:
        if not isinstance(e, dict):
            continue
        t = e.get('t')
        eid = e.get('id')
        if isinstance(eid, str) and eid:
            out_ids.add(eid)
        if t in ('group', 'row', 'col') and isinstance(e.get('elements'), list):
            pref = e.get('prefix', '') if t == 'group' else ''
            sub_ids = set()
            _collect_declared_ids(e['elements'], sub_ids)
            for sid in sub_ids:
                out_ids.add(pref + sid if pref else sid)
        elif t == 'flow' and isinstance(e.get('steps'), list) and eid:
            for idx in range(len(e['steps'])):
                out_ids.add(f'{eid}.{idx}')
        elif t == 'cells' and isinstance(e.get('labels'), list) and eid:
            for idx in range(len(e['labels'])):
                out_ids.add(f'{eid}.{idx}')
        elif t == 'grid' and isinstance(e.get('rows'), list) and eid:
            for ri, row in enumerate(e['rows']):
                if isinstance(row, list):
                    for ci in range(len(row)):
                        out_ids.add(f'{eid}.{ri}.{ci}')
        elif t == 'table' and isinstance(e.get('rows'), list) and eid:
            if isinstance(e.get('head'), list):
                for ci in range(len(e['head'])):
                    out_ids.add(f'{eid}.h.{ci}')
            for ri, row in enumerate(e['rows']):
                out_ids.add(f'{eid}.{ri}')
                if isinstance(row, list):
                    for ci in range(len(row)):
                        out_ids.add(f'{eid}.{ri}.{ci}')
        elif t == 'plot' and isinstance(e.get('bars'), list):
            pid = eid or 'plot'
            for bi in range(len(e['bars'])):
                out_ids.add(f'{pid}.{bi}')
        elif t == 'bar' and eid:
            blist = e.get('bars') or e.get('items') or e.get('data')
            if isinstance(blist, list):
                stacked = bool(e.get('stacked')) or any(
                    isinstance(b, dict) and ('segments' in b or 'values' in b) for b in blist
                )
                for bi, b in enumerate(blist):
                    if isinstance(b, dict) and b.get('gap'):
                        continue
                    out_ids.add(f'{eid}.{bi}')
                    if stacked and isinstance(b, dict):
                        segs = b.get('segments') if isinstance(b.get('segments'), list) else (
                            b.get('values') if isinstance(b.get('values'), list) else None
                        )
                        if segs is not None:
                            for si in range(len(segs)):
                                out_ids.add(f'{eid}.{bi}.{si}')
        elif t == 'ring':
            out_ids.add(eid or 'ring')
            for nd in e.get('nodes') or []:
                if isinstance(nd, dict) and nd.get('id'):
                    out_ids.add(nd['id'])
        elif t == 'lanes' and isinstance(e.get('lanes'), list):
            for ln in e['lanes']:
                if isinstance(ln, dict) and ln.get('id'):
                    out_ids.add(ln['id'])
        elif t == 'sequence' and isinstance(e.get('actors'), list):
            for a in e['actors']:
                if isinstance(a, dict) and a.get('id'):
                    out_ids.add(a['id'])
        elif t == 'swimlane' and isinstance(e.get('nodes'), list):
            for n in e['nodes']:
                if isinstance(n, dict) and n.get('id'):
                    out_ids.add(n['id'])
        elif t == 'tree' and isinstance(e.get('root'), dict):
            dem = [0]
            tid = eid or 'tree'
            def _walk_tree(node):
                if isinstance(node, dict):
                    nid = node.get('id') or f'{tid}.{dem[0]}'
                    dem[0] += 1
                    out_ids.add(nid)
                    for ch in node.get('children') or []:
                        _walk_tree(ch)
            _walk_tree(e['root'])
        elif t == 'mindmap':
            dem = [0]
            mid = eid or 'mindmap'
            def _walk_mm(node):
                if isinstance(node, dict):
                    nid = node.get('id') or f'{mid}.{dem[0]}'
                    dem[0] += 1
                    out_ids.add(nid)
                    for ch in node.get('children') or []:
                        _walk_mm(ch)
                elif isinstance(node, str):
                    out_ids.add(f'{mid}.{dem[0]}')
                    dem[0] += 1
            if isinstance(e.get('root'), dict):
                root_obj = dict(e['root'])
                if e.get('children') and not root_obj.get('children'):
                    root_obj['children'] = e['children']
                _walk_mm(root_obj)
            else:
                _walk_mm({'text': e.get('root', ''), 'children': e.get('children') or []})
        elif t == 'gantt' and isinstance(e.get('tasks'), list):
            for tk in e['tasks']:
                if isinstance(tk, dict) and tk.get('id'):
                    out_ids.add(str(tk['id']))
        elif t == 'code' and eid:
            raw_val = e.get('text')
            raw_txt = '' if raw_val is None else str(raw_val)
            n_lines = (raw_txt.count('\n') + 1) if raw_txt else 0
            raw_sl = e.get('startLine', 1)
            start_ln = int(raw_sl) if isinstance(raw_sl, int) and not isinstance(raw_sl, bool) and raw_sl >= 1 else 1
            for idx in range(n_lines):
                out_ids.add(f'{eid}.line.{start_ln + idx}')
        elif t == 'matrix' and isinstance(e.get('items'), list):
            for idx, it in enumerate(e['items']):
                if not isinstance(it, dict):
                    continue
                it_id = it.get('id')
                if isinstance(it_id, str) and it_id:
                    out_ids.add(it_id)
                    if eid and not it_id.startswith(f'{eid}.'):
                        out_ids.add(f'{eid}.{it_id}')
                elif eid:
                    out_ids.add(f'{eid}.{idx}')
        elif t == 'funnel' and isinstance(e.get('stages'), list):
            for idx, st in enumerate(e['stages']):
                if not isinstance(st, dict):
                    continue
                if eid:
                    out_ids.add(f'{eid}.{idx}')
                st_id = st.get('id')
                if isinstance(st_id, str) and st_id:
                    out_ids.add(st_id)
                    if eid and not st_id.startswith(f'{eid}.'):
                        out_ids.add(f'{eid}.{st_id}')
        elif t == 'trace' and isinstance(e.get('spans'), list):
            for idx, sp in enumerate(e['spans']):
                if not isinstance(sp, dict):
                    continue
                if eid:
                    out_ids.add(f'{eid}.{idx}')
                sp_id = sp.get('id')
                if isinstance(sp_id, str) and sp_id:
                    out_ids.add(sp_id)
                    if eid and not sp_id.startswith(f'{eid}.'):
                        out_ids.add(f'{eid}.{sp_id}')
        elif t == 'sankey' and isinstance(e.get('nodes'), list):
            for nd in e['nodes']:
                if isinstance(nd, dict) and isinstance(nd.get('id'), str) and nd['id']:
                    nid = nd['id']
                    out_ids.add(nid)
                    if eid and not nid.startswith(f'{eid}.'):
                        out_ids.add(f'{eid}.{nid}')
        elif t == 'wireframe':
            secs = e.get('sections') if isinstance(e.get('sections'), list) else e.get('blocks')
            if isinstance(secs, list):
                for idx, sec in enumerate(secs):
                    if not isinstance(sec, dict):
                        continue
                    sec_id = sec.get('id')
                    if isinstance(sec_id, str) and sec_id:
                        if eid:
                            out_ids.add(sec_id if sec_id.startswith(f'{eid}.') else f'{eid}.{sec_id}')
                        else:
                            out_ids.add(sec_id)
                    elif eid:
                        out_ids.add(f'{eid}.{idx}')
        elif t == 'isostack' and isinstance(e.get('layers'), list):
            for idx, lay in enumerate(e['layers']):
                if isinstance(lay, dict) and isinstance(lay.get('id'), str) and lay['id']:
                    out_ids.add(lay['id'])
                if eid:
                    out_ids.add(f'{eid}.{idx}')
        elif t == 'entity' and isinstance(e.get('fields'), list) and eid:
            skip_f = {'pk', 'fk', 'uk', 'ix', 'idx', 'not', 'null', 'unique', 'key', 'primary', 'foreign'}
            for idx, fstr in enumerate(e['fields']):
                out_ids.add(f'{eid}.{idx}')
                for tok in re.split(r'[\s,]+', str(fstr or '').strip()):
                    cl = re.sub(r'^[*+#🔑•-]+|[:;()]+$', '', tok).strip()
                    if cl and cl.lower() not in skip_f and re.match(r'^[A-Za-z_][A-Za-z0-9_.-]*$', cl):
                        out_ids.add(f'{eid}.{cl}')
                        break
        elif t == 'context_window' and isinstance(e.get('segments'), list) and eid:
            for idx, seg in enumerate(e['segments']):
                out_ids.add(f'{eid}.{idx}')
                if isinstance(seg, dict) and isinstance(seg.get('id'), str) and seg['id']:
                    out_ids.add(f"{eid}.{seg['id']}")
        elif t == 'packet' and isinstance(e.get('fields'), list) and eid:
            for idx, fld in enumerate(e['fields']):
                out_ids.add(f'{eid}.{idx}')
                if isinstance(fld, dict) and isinstance(fld.get('id'), str) and fld['id']:
                    out_ids.add(f"{eid}.{fld['id']}")
        elif t == 'radar' and isinstance(e.get('blips'), list) and eid:
            for idx, bl in enumerate(e['blips']):
                out_ids.add(f'{eid}.{idx}')
                if isinstance(bl, dict) and isinstance(bl.get('id'), str) and bl['id']:
                    out_ids.add(f"{eid}.{bl['id']}")
        elif t == 'datastruct' and eid:
            for idx, nd in enumerate(e.get('nodes') or []):
                if isinstance(nd, dict) and isinstance(nd.get('id'), str) and nd['id']:
                    out_ids.add(f"{eid}.{nd['id']}")
                out_ids.add(f'{eid}.{idx}')
            for idx, lv in enumerate(e.get('levels') or []):
                if isinstance(lv, dict) and isinstance(lv.get('id'), str) and lv['id']:
                    out_ids.add(f"{eid}.{lv['id']}")
                out_ids.add(f'{eid}.L{idx}')
            for idx in range(len(e.get('items') or [])):
                out_ids.add(f'{eid}.{idx}')
        elif t == 'isoscene':
            for nd in (e.get('nodes') or []):
                if isinstance(nd, dict) and isinstance(nd.get('id'), str) and nd['id']:
                    nid = nd['id']
                    out_ids.add(nid)
                    if eid:
                        out_ids.add(f'{eid}.{nid}')
        # Register named ports sub-anchors (`nodeId:portId`) on any element with `ports`
        if eid and e.get('ports') and t != 'uml':
            pcfg = e['ports']
            if isinstance(pcfg, dict):
                for _sd in ('left', 'right', 'top', 'bottom'):
                    for it in (pcfg.get(_sd) or []):
                        if isinstance(it, dict):
                            for k in ('id', 'name', 'label'):
                                v = it.get(k)
                                if isinstance(v, str) and v.strip():
                                    out_ids.add(f'{eid}:{v.strip()}')
                        elif isinstance(it, str) and it.strip():
                            out_ids.add(f'{eid}:{it.strip()}')
            elif isinstance(pcfg, list):
                for it in pcfg:
                    if isinstance(it, dict):
                        for k in ('id', 'name', 'label'):
                            v = it.get(k)
                            if isinstance(v, str) and v.strip():
                                out_ids.add(f'{eid}:{v.strip()}')


def validate_spec(spec, ve_mod, strict_keys=False, base_dir=None, libs=None):
    """Validate a raw spec dict BEFORE Chromium launch. Returns `(errors, warnings)`."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(spec, dict):
        return ['spec root must be a JSON object'], []
    if 'elements' not in spec and 'extends' not in spec:
        errors.append('spec is missing "elements" (or "extends")')
        return errors, warnings

    # Top-level unknown keys
    for k in spec:
        if k not in SPEC_TOP_KEYS:
            msg = f"top-level key '{k}' is unknown.{_suggest(k, SPEC_TOP_KEYS)}"
            (errors if strict_keys else warnings).append(msg)

    # Top-level enum checks
    if spec.get('style') is not None and spec['style'] not in ve_mod.STYLES:
        errors.append(f"style '{spec['style']}' is invalid (use: {' '.join(ve_mod.STYLES)}).{_suggest(spec['style'], ve_mod.STYLES)}")
    if spec.get('target') is not None and spec['target'] not in ve_mod.TARGETS:
        errors.append(f"target '{spec['target']}' is invalid (use: {' '.join(ve_mod.TARGETS)}).{_suggest(spec['target'], ve_mod.TARGETS)}")
    if spec.get('iconStyle') is not None and spec['iconStyle'] not in VALID_ICON_STYLES:
        errors.append(f"iconStyle '{spec['iconStyle']}' is invalid (use: {' '.join(VALID_ICON_STYLES)}).{_suggest(spec['iconStyle'], VALID_ICON_STYLES)}")
    if spec.get('colorMode') is not None and spec['colorMode'] not in VALID_COLOR_MODES:
        errors.append(f"colorMode '{spec['colorMode']}' is invalid (use: {' '.join(VALID_COLOR_MODES)}).{_suggest(spec['colorMode'], VALID_COLOR_MODES)}")
    if spec.get('canvasBg') is not None and spec['canvasBg'] not in VALID_CANVAS_BGS:
        errors.append(f"canvasBg '{spec['canvasBg']}' is invalid (use: {' '.join(VALID_CANVAS_BGS)}).{_suggest(spec['canvasBg'], VALID_CANVAS_BGS)}")
    if spec.get('variant') is not None and spec['variant'] not in VALID_VARIANTS:
        errors.append(f"variant '{spec['variant']}' is invalid (use: {' '.join(VALID_VARIANTS)}).{_suggest(spec['variant'], VALID_VARIANTS)}")
    if spec.get('surface') is not None and spec['surface'] not in VALID_SURFACES:
        errors.append(f"surface '{spec['surface']}' is invalid (use: {' '.join(VALID_SURFACES)}).{_suggest(spec['surface'], VALID_SURFACES)}")
    if spec.get('elevation') is not None:
        ev_v = spec['elevation']
        if not isinstance(ev_v, bool) and (not isinstance(ev_v, int) or not (0 <= ev_v <= 3)):
            errors.append(f"elevation '{ev_v}' is invalid (use: 0 1 2 3 or boolean).")
    if spec.get('fontPreset') is not None and spec['fontPreset'] not in VALID_FONT_PRESETS:
        errors.append(f"fontPreset '{spec['fontPreset']}' is invalid (use: {' '.join(VALID_FONT_PRESETS)}).{_suggest(spec['fontPreset'], VALID_FONT_PRESETS)}")
    if 'awsLint' in spec and spec['awsLint'] is not None and not isinstance(spec['awsLint'], bool):
        errors.append(f"awsLint must be a boolean, got {spec['awsLint']!r}")
    aleg_v = spec.get('autoLegend')
    if aleg_v is not None and not isinstance(aleg_v, bool):
        if not isinstance(aleg_v, str) or aleg_v not in VALID_AUTO_LEGEND:
            errors.append(f"autoLegend '{aleg_v}' is invalid (use: true false bottom right).{_suggest(aleg_v, VALID_AUTO_LEGEND)}")
    hdr_v = spec.get('header')
    if hdr_v is not None:
        if isinstance(hdr_v, dict):
            for hk in hdr_v:
                if hk not in VALID_HEADER_KEYS:
                    msg = f"header.{hk}: unknown key '{hk}'.{_suggest(hk, VALID_HEADER_KEYS)}"
                    (errors if strict_keys else warnings).append(msg)
        elif not isinstance(hdr_v, str):
            errors.append(f"header must be a string or object, got {type(hdr_v).__name__}")
    ftr_v = spec.get('footer')
    if ftr_v is not None:
        if isinstance(ftr_v, dict):
            for fk in ftr_v:
                if fk not in VALID_FOOTER_KEYS:
                    msg = f"footer.{fk}: unknown key '{fk}'.{_suggest(fk, VALID_FOOTER_KEYS)}"
                    (errors if strict_keys else warnings).append(msg)
        elif not isinstance(ftr_v, str):
            errors.append(f"footer must be a string or object, got {type(ftr_v).__name__}")
    if spec.get('strategy') is not None and spec['strategy'] not in ve_mod.STRATEGIES:
        errors.append(f"strategy '{spec['strategy']}' is invalid.{_suggest(spec['strategy'], ve_mod.STRATEGIES)}")
    pal_v = spec.get('palette')
    if isinstance(pal_v, str):
        if pal_v not in PALETTES:
            p_abs = pathlib.Path(pal_v)
            p_rel = (pathlib.Path(base_dir) / pal_v) if base_dir else None
            if not p_abs.is_file() and not (p_rel and p_rel.is_file()):
                errors.append(f"palette '{pal_v}' not found (built-in: {' '.join(PALETTES)}).{_suggest(pal_v, PALETTES)}")
    elif isinstance(pal_v, dict):
        class _PalValidationErr(Exception):
            pass

        def _pal_err(msg):
            raise _PalValidationErr(msg)

        try:
            _normalize_custom_palette(pal_v, 'inline', _pal_err)
        except _PalValidationErr as ex:
            errors.append(str(ex))
    elif pal_v is not None:
        errors.append(f"palette must be a built-in name, file path, or object, got {type(pal_v).__name__}")
    lay_v = spec.get('layout')
    if lay_v is not None:
        if isinstance(lay_v, str):
            if lay_v not in VALID_LAYOUT_MODES:
                errors.append(f"layout '{lay_v}' is invalid (use: {' '.join(VALID_LAYOUT_MODES)}).{_suggest(lay_v, VALID_LAYOUT_MODES)}")
        elif isinstance(lay_v, dict):
            for lk in lay_v:
                if lk not in VALID_LAYOUT_DICT_KEYS:
                    msg = f"layout.{lk}: unknown key '{lk}'.{_suggest(lk, VALID_LAYOUT_DICT_KEYS)}"
                    (errors if strict_keys else warnings).append(msg)
            lm = lay_v.get('mode', 'dag-lr')
            if lm not in VALID_LAYOUT_MODES:
                errors.append(f"layout.mode '{lm}' is invalid (use: {' '.join(VALID_LAYOUT_MODES)}).{_suggest(lm, VALID_LAYOUT_MODES)}")
            for lnk in ('rankGap', 'nodeGap', 'pad'):
                if lnk in lay_v and lay_v[lnk] is not None and (not _is_finite_num(lay_v[lnk]) or lay_v[lnk] < 0):
                    errors.append(f"layout.{lnk} must be a non-negative finite number, got {lay_v[lnk]!r}")
            la = lay_v.get('align')
            if la is not None and la not in VALID_LAYOUT_ALIGNS:
                errors.append(f"layout.align '{la}' is invalid (use: {' '.join(VALID_LAYOUT_ALIGNS)}).{_suggest(la, VALID_LAYOUT_ALIGNS)}")
            lag = lay_v.get('labelAwareGap')
            if lag is not None and not isinstance(lag, bool):
                errors.append(f"layout.labelAwareGap must be a boolean, got {lag!r}")
            lc = lay_v.get('center')
            if lc is not None and (not isinstance(lc, str) or not lc.strip()):
                errors.append(f"layout.center must be a non-empty string node id, got {lc!r}")
            for lpk in ('radius', 'ringGap'):
                if lpk in lay_v and lay_v[lpk] is not None and (not _is_finite_num(lay_v[lpk]) or lay_v[lpk] <= 0):
                    errors.append(f"layout.{lpk} must be a positive finite number, got {lay_v[lpk]!r}")
            if 'startAngle' in lay_v and lay_v['startAngle'] is not None and not _is_finite_num(lay_v['startAngle']):
                errors.append(f"layout.startAngle must be a finite number, got {lay_v['startAngle']!r}")
            if 'cols' in lay_v and lay_v['cols'] is not None:
                lcols = lay_v['cols']
                if isinstance(lcols, bool) or not isinstance(lcols, int) or lcols < 1:
                    errors.append(f"layout.cols must be an integer >= 1, got {lcols!r}")
            for lgk in ('gapX', 'gapY'):
                if lgk in lay_v and lay_v[lgk] is not None and (not _is_finite_num(lay_v[lgk]) or lay_v[lgk] < 0):
                    errors.append(f"layout.{lgk} must be a non-negative finite number, got {lay_v[lgk]!r}")
        else:
            errors.append(f"layout must be a string ({' '.join(VALID_LAYOUT_MODES)}) or object, got {type(lay_v).__name__}")
    if spec.get('layoutAlign') is not None and spec['layoutAlign'] not in VALID_LAYOUT_ALIGNS:
        errors.append(f"layoutAlign '{spec['layoutAlign']}' is invalid (use: {' '.join(VALID_LAYOUT_ALIGNS)}).")
    for lnk in ('layoutGap', 'layoutRankGap'):
        if spec.get(lnk) is not None and (not _is_finite_num(spec[lnk]) or spec[lnk] < 0):
            errors.append(f"{lnk} must be a non-negative finite number, got {spec[lnk]!r}")
    anim_v = spec.get('animate')
    if anim_v is not None and not isinstance(anim_v, bool):
        if not isinstance(anim_v, str) or anim_v not in VALID_ANIMATE_MODES:
            errors.append(
                f"animate '{anim_v}' is invalid (use: {' '.join(VALID_ANIMATE_MODES)} or boolean)."
                f"{_suggest(anim_v, VALID_ANIMATE_MODES)}"
            )
    steps_v = spec.get('steps')
    if steps_v is not None:
        if not isinstance(steps_v, list):
            errors.append(f"'steps' must be an array of step definition objects, got {type(steps_v).__name__}")
        else:
            for si, st_obj in enumerate(steps_v):
                if not isinstance(st_obj, dict):
                    errors.append(f"steps[{si}]: step entry must be a JSON object")
                    continue
                for sk in st_obj:
                    if sk not in VALID_STEP_OBJ_KEYS:
                        msg = f"steps[{si}].{sk}: unknown key '{sk}'.{_suggest(sk, VALID_STEP_OBJ_KEYS)}"
                        (errors if strict_keys else warnings).append(msg)
                if 'title' in st_obj and st_obj['title'] is not None and not isinstance(st_obj['title'], str):
                    errors.append(f"steps[{si}].title must be a string")
                if 'notes' in st_obj and st_obj['notes'] is not None and not isinstance(st_obj['notes'], str):
                    errors.append(f"steps[{si}].notes must be a string")
                for lk in ('show', 'highlight', 'dim', 'hide'):
                    lv = st_obj.get(lk)
                    if lv is not None:
                        if not isinstance(lv, list):
                            errors.append(f"steps[{si}].{lk} must be a list of element IDs")
                        else:
                            for li, item in enumerate(lv):
                                ok_item = (
                                    (isinstance(item, str) and bool(item.strip()))
                                    or (isinstance(item, int) and not isinstance(item, bool) and item >= 0)
                                )
                                if not ok_item:
                                    errors.append(f"steps[{si}].{lk}[{li}]: expected element ID string or index >= 0, got {item!r}")
                for bk in ('cumulative', 'replace'):
                    if bk in st_obj and st_obj[bk] is not None and not isinstance(st_obj[bk], bool):
                        errors.append(f"steps[{si}].{bk} must be a boolean")

    els = spec.get('elements')
    if els is not None and not isinstance(els, list):
        errors.append('"elements" must be a JSON array')
        return errors, warnings

    all_types = set(ve_mod.GOC) | set(ve_mod.MACRO)
    color_aliases = getattr(ve_mod, 'COLOR_ALIASES', {})
    base_fills = {'soft', 'code', 'ink'} | {k[5:] for k in T.FILL_LIGHT} | set(ve_mod.LIT)
    fill_aliases = {k for k, v in color_aliases.items() if v in base_fills}
    color_tokens = set(ve_mod.MAU) | set(ve_mod.LIT) | set(color_aliases) | {'code-fg'}
    fill_tokens = base_fills | fill_aliases
    head_tokens = set(ve_mod.HEAD)
    zone_tokens = set(VLAY.ZONE_STYLES)
    preset_tokens = set(VC.PRESETS) | set(VC.PRESET_ALIASES)
    eff_libs = libs
    if eff_libs is None:
        ctx_var = getattr(ve_mod, '_ACTIVE_CTX', None) or getattr(getattr(ve_mod, '_vc', None), '_ACTIVE_CTX', None)
        active_ctx = ctx_var.get() if ctx_var is not None else None
        if active_ctx is not None and getattr(active_ctx, 'libs', None):
            eff_libs = active_ctx.libs
    nap_icon_fn = (lambda: ve_mod._nap_icon(libs=eff_libs)) if eff_libs is not None else ve_mod._nap_icon
    vec_db = nap_icon_fn()
    vec_pool = set(vec_db) | {k for k, v in VC.VECTOR_FALLBACK.items() if v in vec_db}
    logo_pool = set(VC._nap_logos().get('icons', {})) | set(VC._nap_logos().get('aliases', {})) | set(vec_db)
    top_icon_style = spec.get('iconStyle') if spec.get('iconStyle') in VALID_ICON_STYLES else 'brand'

    declared_ids: set[str] = set()
    _collect_declared_ids(els or [], declared_ids)
    has_extends = bool(spec.get('extends'))
    lay_mode = lay_v.get('mode', 'dag-lr') if isinstance(lay_v, dict) else (lay_v if isinstance(lay_v, str) else 'manual')
    has_dag_layout = lay_mode in ('dag-lr', 'dag-tb', 'dag-auto', 'radial', 'grid', 'bento')
    _COORDS_OPTIONAL_TYPES = frozenset({
        'arrow', 'line', 'fanout', 'fanin', 'trunk', 'pair', 'callout',
        'group', 'boundary', 'anchor', 'donut', 'brace', 'bubble',
    })
    _AUTO_POS_KEYS = (
        'rightOf', 'leftOf', 'below', 'above', 'alignX', 'alignY',
        'alignLeft', 'alignRight', 'alignTop', 'alignBottom', 'centerX', 'centerY',
        'contains', 'between', 'targets', 'target', 'for', 'cx', 'cy', 'x1', 'y1', 'points',
    )

    def _check_color(val, key, where):
        if val is None:
            return
        if not isinstance(val, str) or val not in color_tokens:
            errors.append(f"{where}: {key}='{val}' is not a valid color token.{_suggest(val, color_tokens)}")

    def _check_fill(val, key, where):
        if val is None or val == '':
            return
        if not isinstance(val, str) or val not in fill_tokens:
            errors.append(f"{where}: {key}='{val}' is not a valid fill token.{_suggest(val, fill_tokens)}")

    def _has_id(ref_id, pref=''):
        return ref_id in declared_ids or (bool(pref) and (pref + ref_id) in declared_ids)

    def _check_elem(e, path, local_prefix='', in_container=False):
        if not isinstance(e, dict):
            errors.append(f"{path}: element must be a JSON object")
            return
        t = e.get('t')
        if not isinstance(t, str) or t not in all_types:
            errors.append(f"{path}: unknown element type t='{t}'.{_suggest(t, all_types)}")
            return
        allowed = TYPE_KEYS.get(t, COMMON_KEYS)
        for k in e:
            if k not in allowed and not k.startswith('_'):
                msg = f"{path} (t='{t}'): unknown key '{k}'.{_suggest(k, allowed)}"
                (errors if strict_keys else warnings).append(msg)
        if (not has_dag_layout and not has_extends and not in_container
                and t not in _COORDS_OPTIONAL_TYPES
                and not any(k in e for k in _AUTO_POS_KEYS)):
            for ck in ('x', 'y'):
                if ck not in e:
                    errors.append(f"{path} (t='{t}'): missing required '{ck}' (set coordinates, relative positioning, or top-level 'layout')")

        # Numeric & positive dimension checks
        for dk in ('w', 'h', 'cw', 'ch', 'rh', 'd', 'r', 'size', 'textSize', 'stepSize', 'pillSize', 'iconSize', 'labelW', 'rowH'):
            if dk in e and e[dk] is not None:
                # `cells` with explicit `widths` may set unused `cw: 0` (row) or `ch: 0` (col)
                allow_zero = t == 'cells' and e.get('widths') and dk in ('cw', 'ch')
                if not _is_finite_num(e[dk]) or (e[dk] < 0 if allow_zero else e[dk] <= 0):
                    errors.append(f"{path} (t='{t}'): {dk} must be a positive finite number, got {e[dk]!r}")
        for nk in ('x', 'y', 'x1', 'x2', 'y1', 'y2', 'cx', 'cy', 'dx', 'dy', 'shift', 'bend', 'weight', 'corner',
                   'gap', 'relGap', 'gapX', 'gapY', 'padX', 'padY', 'padTop', 'padBottom', 'padLeft', 'padRight',
                   'fromAt', 'toAt', 'labelAt', 'stepAt', 'pillAt'):
            if nk in e and e[nk] is not None:
                if not _is_finite_num(e[nk]):
                    errors.append(f"{path} (t='{t}'): {nk} must be a finite number, got {e[nk]!r}")
        if 'padding' in e and e['padding'] is not None:
            pv_pad = e['padding']
            ok_pad = _is_finite_num(pv_pad) or (
                isinstance(pv_pad, list) and len(pv_pad) == 2 and all(_is_finite_num(v) for v in pv_pad)
            )
            if not ok_pad:
                errors.append(f"{path} (t='{t}'): padding must be a finite number or [px, py] pair, got {pv_pad!r}")
        if 'weight' in e and _is_finite_num(e['weight']) and e['weight'] < 0:
            errors.append(f"{path} (t='{t}'): weight must be >= 0, got {e['weight']!r}")
        if 'opacity' in e and e['opacity'] is not None:
            if not _is_finite_num(e['opacity']) or not (0 <= e['opacity'] <= 100):
                errors.append(f"{path} (t='{t}'): opacity must be 0..100, got {e['opacity']!r}")
        if 'step' in e and e['step'] is not None:
            sv = e['step']
            if t == 'sequence':
                if not _is_finite_num(sv) or sv <= 0:
                    errors.append(f"{path} (t='sequence'): step must be a positive finite number, got {sv!r}")
            elif isinstance(sv, int) and not isinstance(sv, bool):
                if sv < 1:
                    errors.append(f"{path} (t='{t}'): step must be an integer >= 1, got {sv!r}")
            elif isinstance(sv, list):
                if not sv or not all(isinstance(x, int) and not isinstance(x, bool) and x >= 1 for x in sv):
                    errors.append(f"{path} (t='{t}'): step list must contain integers >= 1, got {sv!r}")
            elif t in ('arrow', 'fanout', 'fanin') and isinstance(sv, str) and sv.strip():
                pass
            else:
                errors.append(f"{path} (t='{t}'): step must be an integer >= 1 or list of integers >= 1, got {sv!r}")

        # Color / fill / enum checks
        for ck in ('color', 'textColor', 'labelColor', 'titleColor', 'subColor', 'stepColor', 'pillColor',
                   'badgeColor', 'edgeColor', 'numColor', 'reqColor', 'resColor'):
            if ck in e:
                _check_color(e[ck], ck, f"{path} (t='{t}')")
        for fk in ('fill', 'pillFill'):
            if fk in e:
                _check_fill(e[fk], fk, f"{path} (t='{t}')")
        if e.get('fillStyle') is not None and e['fillStyle'] not in VALID_FILL_STYLES:
            errors.append(f"{path} (t='{t}'): fillStyle='{e['fillStyle']}' is invalid.{_suggest(e['fillStyle'], VALID_FILL_STYLES)}")
        if e.get('align') is not None and e['align'] not in VALID_ALIGNS:
            errors.append(f"{path} (t='{t}'): align='{e['align']}' is invalid.{_suggest(e['align'], VALID_ALIGNS)}")
        if e.get('valign') is not None and e['valign'] not in VALID_VALIGNS:
            errors.append(f"{path} (t='{t}'): valign='{e['valign']}' is invalid.{_suggest(e['valign'], VALID_VALIGNS)}")
        for sk in ('fromSide', 'toSide'):
            if e.get(sk) is not None and e[sk] not in VALID_SIDES:
                errors.append(f"{path} (t='{t}'): {sk}='{e[sk]}' is invalid.{_suggest(e[sk], VALID_SIDES)}")
        if e.get('route') is not None and e['route'] not in VALID_ROUTES:
            errors.append(f"{path} (t='{t}'): route='{e['route']}' is invalid.{_suggest(e['route'], VALID_ROUTES)}")
        if t in ('arrow', 'fanout', 'fanin', 'trunk', 'note'):
            for hk in ('head', 'tail'):
                hv = e.get(hk)
                if hv is not None:
                    if not isinstance(hv, str) or hv not in head_tokens:
                        errors.append(f"{path} (t='{t}'): {hk}='{hv}' is invalid.{_suggest(hv, head_tokens)}")
        if t == 'pair':
            for hk in ('reqHead', 'resHead'):
                hv = e.get(hk)
                if hv is not None:
                    if not isinstance(hv, str) or hv not in head_tokens:
                        errors.append(f"{path} (t='pair'): {hk}='{hv}' is invalid.{_suggest(hv, head_tokens)}")
        if t in ('fanout', 'fanin', 'trunk') and e.get('dir') is not None and e['dir'] not in VALID_BUS_DIRS:
            errors.append(f"{path} (t='{t}'): dir='{e['dir']}' is invalid.{_suggest(e['dir'], VALID_BUS_DIRS)}")
        if e.get('zone') is not None and e['zone'] not in zone_tokens:
            errors.append(f"{path} (t='{t}'): zone='{e['zone']}' is invalid.{_suggest(e['zone'], zone_tokens)}")
        if e.get('iconStyle') is not None and e['iconStyle'] not in VALID_ICON_STYLES:
            errors.append(f"{path} (t='{t}'): iconStyle='{e['iconStyle']}' is invalid.{_suggest(e['iconStyle'], VALID_ICON_STYLES)}")
        if e.get('iconPos') is not None and str(e['iconPos']).strip().lower() not in VALID_ICON_POS:
            errors.append(f"{path} (t='{t}'): iconPos='{e['iconPos']}' is invalid.{_suggest(e['iconPos'], VALID_ICON_POS)}")
        if e.get('labelStyle') is not None and e['labelStyle'] not in VALID_LABEL_STYLES:
            errors.append(f"{path} (t='{t}'): labelStyle='{e['labelStyle']}' is invalid.{_suggest(e['labelStyle'], VALID_LABEL_STYLES)}")
        if e.get('edgeKind') is not None:
            ek_v = str(e['edgeKind']).strip().lower()
            if ek_v not in VALID_EDGE_KINDS:
                errors.append(f"{path} (t='{t}'): edgeKind='{e['edgeKind']}' is invalid.{_suggest(e['edgeKind'], VALID_EDGE_KINDS)}")
        if e.get('traffic') is not None:
            tr_v = str(e['traffic']).strip().lower()
            if tr_v not in VALID_TRAFFIC_LEVELS:
                errors.append(f"{path} (t='{t}'): traffic='{e['traffic']}' is invalid.{_suggest(e['traffic'], VALID_TRAFFIC_LEVELS)}")
        if e.get('surface') is not None:
            sf_v = str(e['surface']).strip().lower()
            if sf_v not in VALID_SURFACES:
                errors.append(f"{path} (t='{t}'): surface='{e['surface']}' is invalid.{_suggest(e['surface'], VALID_SURFACES)}")
        if e.get('elevation') is not None:
            ev_v = e['elevation']
            if not isinstance(ev_v, bool) and (not isinstance(ev_v, int) or not (0 <= ev_v <= 3)):
                errors.append(f"{path} (t='{t}'): elevation='{ev_v}' is invalid (use: 0 1 2 3 or boolean).")
        if e.get('glow') is not None and not isinstance(e['glow'], bool):
            _check_color(e['glow'], 'glow', f"{path} (t='{t}')")
        if e.get('fontWeight') is not None:
            fw_v = str(e['fontWeight']).strip().lower()
            if fw_v not in VALID_FONT_WEIGHTS:
                errors.append(f"{path} (t='{t}'): fontWeight='{e['fontWeight']}' is invalid.{_suggest(e['fontWeight'], VALID_FONT_WEIGHTS)}")
        if e.get('ribbon') is not None:
            rb_v = e['ribbon']
            if isinstance(rb_v, dict):
                if rb_v.get('color') is not None:
                    _check_color(rb_v['color'], 'ribbon.color', f"{path} (t='{t}')")
            elif not isinstance(rb_v, str):
                errors.append(f"{path} (t='{t}'): ribbon must be a string or object")
        if e.get('badgePos') is not None:
            bp_v = str(e['badgePos']).strip().lower()
            if bp_v not in VALID_BADGE_POS:
                errors.append(f"{path} (t='{t}'): badgePos='{e['badgePos']}' is invalid.{_suggest(e['badgePos'], VALID_BADGE_POS)}")
        if t == 'datastruct' and e.get('kind') is not None:
            dk = str(e['kind']).strip().lower()
            if dk not in VALID_DATASTRUCT_KINDS:
                errors.append(f"{path} (t='datastruct'): kind='{e['kind']}' is invalid.{_suggest(e['kind'], VALID_DATASTRUCT_KINDS)}")
        if e.get('statusDot') is not None:
            sd_v = str(e['statusDot']).strip().lower()
            if sd_v not in VALID_STATUS_DOTS and sd_v not in color_tokens:
                errors.append(f"{path} (t='{t}'): statusDot='{e['statusDot']}' is invalid.{_suggest(e['statusDot'], VALID_STATUS_DOTS)}")
        if t == 'c4' and e.get('kind') is not None and str(e['kind']).lower() not in VALID_C4_KINDS:
            errors.append(f"{path} (t='c4'): kind='{e['kind']}' is invalid.{_suggest(e['kind'], VALID_C4_KINDS)}")
        if t == 'k8s' and e.get('kind') is not None and str(e['kind']).lower() not in VALID_K8S_KINDS:
            errors.append(f"{path} (t='k8s'): kind='{e['kind']}' is invalid.{_suggest(e['kind'], VALID_K8S_KINDS)}")
        if t == 'uml' and e.get('kind') is not None and str(e['kind']).lower() not in VALID_UML_KINDS:
            errors.append(f"{path} (t='uml'): kind='{e['kind']}' is invalid.{_suggest(e['kind'], VALID_UML_KINDS)}")
        if t == 'state' and e.get('kind') is not None and str(e['kind']).lower() not in VALID_STATE_KINDS:
            errors.append(f"{path} (t='state'): kind='{e['kind']}' is invalid.{_suggest(e['kind'], VALID_STATE_KINDS)}")
        if t == 'swimlane' and e.get('dir') is not None and str(e['dir']).lower() not in VALID_SWIMLANE_DIRS:
            errors.append(f"{path} (t='swimlane'): dir='{e['dir']}' is invalid.{_suggest(e['dir'], VALID_SWIMLANE_DIRS)}")
        if t == 'brace' and e.get('side') is not None and str(e['side']).lower() not in VALID_SIDES:
            errors.append(f"{path} (t='brace'): side='{e['side']}' is invalid.{_suggest(e['side'], VALID_SIDES)}")
        if t == 'bubble':
            tv = e.get('tail') or e.get('tailSide')
            if tv is not None and str(tv).lower() not in VALID_BUBBLE_TAILS:
                errors.append(f"{path} (t='bubble'): tail='{tv}' is invalid.{_suggest(tv, VALID_BUBBLE_TAILS)}")
        if t == 'mindmap':
            ml = e.get('layout') or e.get('dir')
            if ml is not None and str(ml).lower() not in VALID_MINDMAP_LAYOUTS:
                errors.append(f"{path} (t='mindmap'): layout='{ml}' is invalid.{_suggest(ml, VALID_MINDMAP_LAYOUTS)}")
        if t == 'bar' and e.get('dir') is not None and str(e['dir']).lower() not in VALID_BAR_DIRS:
            errors.append(f"{path} (t='bar'): dir='{e['dir']}' is invalid.{_suggest(e['dir'], VALID_BAR_DIRS)}")
        if t == 'donut' and e.get('innerRatio') is not None:
            ir = e['innerRatio']
            if not _is_finite_num(ir) or not (0 <= ir < 1):
                errors.append(f"{path} (t='donut'): innerRatio must be in [0, 1), got {ir!r}")
        if t == 'code':
            if 'lineNumbers' in e and e['lineNumbers'] is not None and not isinstance(e['lineNumbers'], bool):
                errors.append(f"{path} (t='code'): lineNumbers must be a boolean, got {e['lineNumbers']!r}")
            if 'diff' in e and e['diff'] is not None and not isinstance(e['diff'], bool):
                errors.append(f"{path} (t='code'): diff must be a boolean, got {e['diff']!r}")
            if 'startLine' in e and e['startLine'] is not None:
                sl = e['startLine']
                if not (isinstance(sl, int) and not isinstance(sl, bool) and sl >= 1):
                    errors.append(f"{path} (t='code'): startLine must be an integer >= 1, got {sl!r}")
            if 'highlight' in e and e['highlight'] is not None:
                hl = e['highlight']
                if not isinstance(hl, list) or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 1 for v in hl):
                    errors.append(f"{path} (t='code'): highlight must be a list of integers >= 1, got {hl!r}")
        if t == 'wireframe' and e.get('device') is not None:
            if str(e['device']).strip().lower() not in VALID_WIREFRAME_DEVICES:
                errors.append(f"{path} (t='wireframe'): device='{e['device']}' is invalid.{_suggest(e['device'], VALID_WIREFRAME_DEVICES)}")
        if t == 'funnel' and 'showRates' in e and e['showRates'] is not None and not isinstance(e['showRates'], bool):
            errors.append(f"{path} (t='funnel'): showRates must be a boolean, got {e['showRates']!r}")
        if t == 'trace' and e.get('totalMs') is not None:
            if not _is_finite_num(e['totalMs']) or e['totalMs'] <= 0:
                errors.append(f"{path} (t='trace'): totalMs must be a positive finite number, got {e['totalMs']!r}")
        if t == 'sankey' and e.get('nodeW') is not None:
            if not _is_finite_num(e['nodeW']) or e['nodeW'] <= 0:
                errors.append(f"{path} (t='sankey'): nodeW must be a positive finite number, got {e['nodeW']!r}")

        # Preset & icon checks
        if t == 'node':
            pre = e.get('preset')
            if not pre:
                errors.append(f"{path} (t='node'): missing required 'preset'")
            elif VC.resolve_preset(pre)[0] is None:
                errors.append(f"{path} (t='node'): preset='{pre}' does not exist.{VC.name_hint(str(pre), 'preset', logo_pool)}")
        eff_ic_style = e.get('iconStyle') if e.get('iconStyle') is not None else top_icon_style
        for ik in ('icon', 'logo'):
            iv = e.get(ik)
            if iv and eff_ic_style != 'none':
                key = str(iv).strip().lower()
                if eff_ic_style == 'vector':
                    if VC._giai_icon(iv, 'vector', nap_icon_fn, ve_mod._engine_icons()) is None:
                        errors.append(
                            f"{path} (t='{t}'): {ik}='{iv}' has no vector icon (iconStyle='vector').{_suggest(key, vec_pool)}"
                        )
                else:
                    if key not in logo_pool and VC._giai_icon(iv, eff_ic_style, nap_icon_fn, ve_mod._engine_icons()) is None:
                        errors.append(f"{path} (t='{t}'): {ik}='{iv}' does not exist.{VC.name_hint(key, 'icon', logo_pool)}")
        if t == 'icon' and e.get('name') and eff_ic_style != 'none':
            nv = str(e['name']).strip().lower()
            if eff_ic_style == 'vector':
                if nv not in vec_db and VC._giai_icon(nv, 'vector', nap_icon_fn, ve_mod._engine_icons()) is None:
                    errors.append(
                        f"{path} (t='icon'): name='{e['name']}' has no vector icon (iconStyle='vector').{_suggest(nv, vec_pool)}"
                    )
            else:
                if nv not in logo_pool and VC._giai_icon(nv, eff_ic_style, nap_icon_fn, ve_mod._engine_icons()) is None:
                    errors.append(f"{path} (t='icon'): name='{e['name']}' does not exist.{VC.name_hint(nv, 'icon', logo_pool)}")

        # Relative & connector reference ID checks (skip when `extends` brings external IDs)
        if not has_extends:
            for rk in ('rightOf', 'leftOf', 'below', 'above', 'alignX', 'alignY',
                       'alignLeft', 'alignRight', 'alignTop', 'alignBottom', 'centerX', 'centerY'):
                rv = e.get(rk)
                if isinstance(rv, str) and not _has_id(rv, local_prefix):
                    errors.append(f"{path} (t='{t}'): {rk}='{rv}' references unknown id.{_suggest(rv, declared_ids)}")
                elif rk in ('centerX', 'centerY') and isinstance(rv, list):
                    for r_idx, rid in enumerate(rv):
                        if isinstance(rid, str) and rid:
                            if not _has_id(rid, local_prefix):
                                errors.append(f"{path} (t='{t}'): {rk}[{r_idx}]='{rid}' references unknown id.{_suggest(rid, declared_ids)}")
                        else:
                            errors.append(f"{path} (t='{t}'): {rk}[{r_idx}] must be a non-empty id string, got {rid!r}")
            if isinstance(e.get('contains'), list):
                for ci, cid in enumerate(e['contains']):
                    if isinstance(cid, str) and not _has_id(cid, local_prefix):
                        errors.append(f"{path}.contains[{ci}]: unknown id '{cid}'.{_suggest(cid, declared_ids)}")
            if isinstance(e.get('between'), list):
                for bi, bid in enumerate(e['between']):
                    if isinstance(bid, str) and not _has_id(bid, local_prefix):
                        errors.append(f"{path}.between[{bi}]: unknown id '{bid}'.{_suggest(bid, declared_ids)}")
            if t in ('arrow', 'pair', 'callout'):
                for role in ('from', 'to'):
                    rv = e.get(role)
                    if isinstance(rv, str) and not _has_id(rv, local_prefix):
                        errors.append(f"{path} (t='{t}'): {role}='{rv}' references unknown id.{_suggest(rv, declared_ids)}")
            elif t == 'note':
                rv = e.get('to')
                if isinstance(rv, str) and not _has_id(rv, local_prefix):
                    errors.append(f"{path} (t='note'): to='{rv}' references unknown id.{_suggest(rv, declared_ids)}")
            elif t == 'bubble':
                rv = e.get('to')
                if isinstance(rv, str) and not _has_id(rv, local_prefix):
                    errors.append(f"{path} (t='bubble'): to='{rv}' references unknown id.{_suggest(rv, declared_ids)}")
            elif t == 'brace':
                raw_tgts = e.get('targets') or e.get('target') or e.get('for')
                tids = raw_tgts if isinstance(raw_tgts, list) else ([raw_tgts] if isinstance(raw_tgts, str) else [])
                for bi, tid in enumerate(tids):
                    if isinstance(tid, str) and not _has_id(tid, local_prefix):
                        errors.append(f"{path}.targets[{bi}]: unknown id '{tid}'.{_suggest(tid, declared_ids)}")
            elif t == 'fanout':
                rv = e.get('from')
                if isinstance(rv, str) and not _has_id(rv, local_prefix):
                    errors.append(f"{path} (t='fanout'): from='{rv}' references unknown id.{_suggest(rv, declared_ids)}")
            elif t == 'fanin':
                rv = e.get('to')
                if isinstance(rv, str) and not _has_id(rv, local_prefix):
                    errors.append(f"{path} (t='fanin'): to='{rv}' references unknown id.{_suggest(rv, declared_ids)}")

        # Security checks on element interactive link/tooltip, image dataURL, and raw element links/dataURLs
        if 'link' in e and e['link'] is not None and e['link'] != '':
            el_lnk = e['link']
            if not isinstance(el_lnk, str) or any(ord(ch) < 32 or ord(ch) == 127 for ch in el_lnk):
                errors.append(
                    f"{path} (t='{t}'): unsafe or invalid link {el_lnk!r} "
                    "(only https://, relative paths, or #fragments without control characters are allowed)"
                )
            else:
                el_lnk_c = el_lnk.strip()
                if not el_lnk_c or len(el_lnk_c) > 2048 or not _SVGSAN.is_safe_svg_href(el_lnk_c, tag='a'):
                    errors.append(
                        f"{path} (t='{t}'): unsafe link URL {el_lnk!r} "
                        "(only https://, relative paths, or #fragments are allowed)"
                    )
        if 'tooltip' in e and e['tooltip'] is not None:
            el_tip = e['tooltip']
            if not isinstance(el_tip, str):
                errors.append(f"{path} (t='{t}'): tooltip must be a string, got {type(el_tip).__name__}")
            elif len(el_tip) > 500:
                errors.append(f"{path} (t='{t}'): tooltip must be <= 500 characters, got {len(el_tip)}")
        if t == 'image':
            durl = e.get('dataURL')
            if durl is not None:
                if not isinstance(durl, str) or not _SVGSAN.is_safe_data_image_url(durl):
                    errors.append(
                        f"{path} (t='image'): unsafe or invalid dataURL (must be a safe base64 data:image/ URL)"
                    )
        elif t == 'raw':
            raw_els = e.get('elements')
            if raw_els is not None and not isinstance(raw_els, list):
                errors.append(f"{path} (t='raw'): 'elements' must be a list")
            elif isinstance(raw_els, list):
                for ri, r_el in enumerate(raw_els):
                    if not isinstance(r_el, dict):
                        errors.append(f"{path}.elements[{ri}]: raw element must be an object")
                        continue
                    link_v = r_el.get('link')
                    if link_v is not None:
                        if not isinstance(link_v, str) or (
                            link_v.strip() and not _SVGSAN.is_safe_svg_href(link_v, tag='a')
                        ):
                            errors.append(
                                f"{path}.elements[{ri}]: unsafe link URL {link_v!r} (only https://, relative paths, or #fragments are allowed)"
                            )
                    r_durl = r_el.get('dataURL')
                    if r_durl is not None:
                        if not isinstance(r_durl, str) or not _SVGSAN.is_safe_data_image_url(r_durl):
                            errors.append(
                                f"{path}.elements[{ri}]: unsafe or invalid dataURL (must be a safe base64 data:image/ URL)"
                            )

        # Nested containers & sub-items
        if t in ('group', 'row', 'col') and isinstance(e.get('elements'), list):
            next_pref = (local_prefix + e.get('prefix', '')) if t == 'group' else local_prefix
            for ci, child in enumerate(e['elements']):
                _check_elem(child, f"{path}.elements[{ci}]", next_pref, in_container=True)
        elif t == 'table':
            cols = e.get('cols')
            if isinstance(cols, list):
                for ci, cw in enumerate(cols):
                    if not _is_finite_num(cw) or cw <= 0:
                        errors.append(f"{path}.cols[{ci}]: column width must be positive, got {cw!r}")
            head = e.get('head')
            if head is not None:
                if not isinstance(head, list):
                    errors.append(f"{path}.head: header must be a list")
                elif isinstance(cols, list) and len(head) > len(cols):
                    errors.append(f"{path}.head: header has {len(head)} cells, exceeds {len(cols)} columns")
            rows = e.get('rows')
            if isinstance(rows, list):
                for ri, row in enumerate(rows):
                    if not isinstance(row, list):
                        errors.append(f"{path}.rows[{ri}]: row must be a list")
                    elif isinstance(cols, list) and len(row) > len(cols):
                        errors.append(f"{path}.rows[{ri}]: row has {len(row)} cells, exceeds {len(cols)} columns")
        elif t == 'plot':
            for bi, bar in enumerate(e.get('bars') or []):
                if not isinstance(bar, dict):
                    errors.append(f"{path}.bars[{bi}]: bar must be an object")
                elif not bar.get('gap') and ('value' not in bar or not _is_finite_num(bar['value'])):
                    errors.append(f"{path}.bars[{bi}]: bar missing finite numeric 'value'")
        elif t == 'sequence':
            actors = e.get('actors')
            actor_ids = set()
            if not isinstance(actors, list) or not actors:
                errors.append(f"{path} (t='sequence'): 'actors' must be a non-empty list")
            else:
                for ai, a in enumerate(actors):
                    if not isinstance(a, dict) or not a.get('id') or 'label' not in a:
                        errors.append(f"{path}.actors[{ai}]: actor must have 'id' and 'label'")
                    else:
                        actor_ids.add(a['id'])
                        if a.get('preset') and VC.resolve_preset(a['preset'])[0] is None:
                            errors.append(f"{path}.actors[{ai}]: unknown preset '{a['preset']}'.{_suggest(a['preset'], preset_tokens)}")
            msgs = e.get('messages')
            if not isinstance(msgs, list):
                errors.append(f"{path} (t='sequence'): 'messages' must be a list")
            else:
                for mi, m in enumerate(msgs):
                    if not isinstance(m, dict):
                        errors.append(f"{path}.messages[{mi}]: message must be an object")
                        continue
                    for role in ('from', 'to'):
                        if m.get(role) and actor_ids and m[role] not in actor_ids:
                            errors.append(f"{path}.messages[{mi}]: {role}='{m[role]}' matches no actor.{_suggest(m[role], actor_ids)}")
                    for ak in ('activate', 'deactivate'):
                        if isinstance(m.get(ak), str) and actor_ids and m[ak] not in actor_ids:
                            errors.append(f"{path}.messages[{mi}]: {ak}='{m[ak]}' matches no actor.{_suggest(m[ak], actor_ids)}")
        elif t == 'swimlane':
            lanes = e.get('lanes')
            lane_ids = set()
            if not isinstance(lanes, list) or not lanes:
                errors.append(f"{path} (t='swimlane'): 'lanes' must be a non-empty list")
            else:
                for li, ln in enumerate(lanes):
                    if not isinstance(ln, dict) or not ln.get('id') or 'label' not in ln:
                        errors.append(f"{path}.lanes[{li}]: lane must have 'id' and 'label'")
                    else:
                        lane_ids.add(ln['id'])
                        if 'color' in ln:
                            _check_color(ln['color'], 'color', f"{path}.lanes[{li}]")
                        if 'fill' in ln:
                            _check_fill(ln['fill'], 'fill', f"{path}.lanes[{li}]")
            nodes = e.get('nodes')
            node_ids = set()
            if not isinstance(nodes, list):
                errors.append(f"{path} (t='swimlane'): 'nodes' must be a list")
            else:
                for ni, nd in enumerate(nodes):
                    if not isinstance(nd, dict) or not nd.get('id') or not nd.get('lane'):
                        errors.append(f"{path}.nodes[{ni}]: node must have 'id' and 'lane'")
                        continue
                    node_ids.add(nd['id'])
                    if lane_ids and nd['lane'] not in lane_ids:
                        errors.append(f"{path}.nodes[{ni}]: lane='{nd['lane']}' matches no lane.{_suggest(nd['lane'], lane_ids)}")
                    if nd.get('preset') and VC.resolve_preset(nd['preset'])[0] is None:
                        errors.append(f"{path}.nodes[{ni}]: unknown preset '{nd['preset']}'.{_suggest(nd['preset'], preset_tokens)}")
            for ei, ed in enumerate(e.get('edges') or []):
                if not isinstance(ed, dict):
                    errors.append(f"{path}.edges[{ei}]: edge must be an object")
                    continue
                for role in ('from', 'to'):
                    if ed.get(role) and node_ids and ed[role] not in node_ids:
                        errors.append(f"{path}.edges[{ei}]: {role}='{ed[role]}' matches no node.{_suggest(ed[role], node_ids)}")
        elif t == 'fanout' and isinstance(e.get('to'), list):
            for ti, item in enumerate(e['to']):
                tid = item['id'] if isinstance(item, dict) else item
                if not has_extends and isinstance(tid, str) and not _has_id(tid, local_prefix):
                    errors.append(f"{path}.to[{ti}]: unknown id '{tid}'.{_suggest(tid, declared_ids)}")
        elif t == 'fanin' and isinstance(e.get('from'), list):
            for fi, item in enumerate(e['from']):
                fid = item['id'] if isinstance(item, dict) else item
                if not has_extends and isinstance(fid, str) and not _has_id(fid, local_prefix):
                    errors.append(f"{path}.from[{fi}]: unknown id '{fid}'.{_suggest(fid, declared_ids)}")
        elif t == 'legend' and isinstance(e.get('items'), list):
            for li, it in enumerate(e['items']):
                if not isinstance(it, dict):
                    errors.append(f"{path}.items[{li}]: legend item must be an object")
                    continue
                if it.get('kind') is not None and str(it['kind']).lower() not in VALID_LEGEND_KINDS:
                    errors.append(f"{path}.items[{li}]: kind='{it['kind']}' is invalid.{_suggest(it['kind'], VALID_LEGEND_KINDS)}")
                if 'color' in it:
                    _check_color(it['color'], 'color', f"{path}.items[{li}]")
                if 'fill' in it:
                    _check_fill(it['fill'], 'fill', f"{path}.items[{li}]")
        elif t == 'gantt':
            tlist = e.get('tasks')
            if not isinstance(tlist, list) or not tlist:
                errors.append(f"{path} (t='gantt'): 'tasks' must be a non-empty list")
            else:
                for ti, tk in enumerate(tlist):
                    if not isinstance(tk, dict):
                        errors.append(f"{path}.tasks[{ti}]: task must be an object")
                        continue
                    if 'start' not in tk or not _is_finite_num(tk['start']):
                        errors.append(f"{path}.tasks[{ti}]: task missing finite numeric 'start'")
                    if 'end' in tk and tk['end'] is not None and not _is_finite_num(tk['end']):
                        errors.append(f"{path}.tasks[{ti}]: task 'end' must be a finite number")
                    if 'color' in tk:
                        _check_color(tk['color'], 'color', f"{path}.tasks[{ti}]")
                    if 'fill' in tk:
                        _check_fill(tk['fill'], 'fill', f"{path}.tasks[{ti}]")
        elif t == 'bar':
            for si, sr in enumerate(e.get('series') or []):
                if isinstance(sr, dict):
                    if 'color' in sr:
                        _check_color(sr['color'], 'color', f"{path}.series[{si}]")
                    if 'fill' in sr:
                        _check_fill(sr['fill'], 'fill', f"{path}.series[{si}]")
            blist = e.get('bars') or e.get('items') or e.get('data')
            if not isinstance(blist, list) or not blist:
                errors.append(f"{path} (t='bar'): 'bars' must be a non-empty list")
            else:
                for bi, b in enumerate(blist):
                    if not isinstance(b, dict):
                        errors.append(f"{path}.bars[{bi}]: bar must be an object")
                        continue
                    if b.get('gap'):
                        continue
                    if 'color' in b:
                        _check_color(b['color'], 'color', f"{path}.bars[{bi}]")
                    if 'fill' in b:
                        _check_fill(b['fill'], 'fill', f"{path}.bars[{bi}]")
                    if 'segments' in b:
                        for si, sg in enumerate(b['segments'] or []):
                            if not isinstance(sg, dict) or not _is_finite_num(sg.get('value')):
                                errors.append(f"{path}.bars[{bi}].segments[{si}]: segment missing finite numeric 'value'")
                            else:
                                if 'color' in sg:
                                    _check_color(sg['color'], 'color', f"{path}.bars[{bi}].segments[{si}]")
                                if 'fill' in sg:
                                    _check_fill(sg['fill'], 'fill', f"{path}.bars[{bi}].segments[{si}]")
                    elif 'values' in b:
                        if not isinstance(b['values'], list) or not all(_is_finite_num(v) for v in b['values']):
                            errors.append(f"{path}.bars[{bi}]: 'values' must be a list of finite numbers")
                    elif 'value' not in b or not _is_finite_num(b['value']):
                        errors.append(f"{path}.bars[{bi}]: bar missing finite numeric 'value'")
        elif t == 'donut':
            slist = e.get('slices')
            if not isinstance(slist, list) or not slist:
                errors.append(f"{path} (t='donut'): 'slices' must be a non-empty list")
            else:
                for si, sl in enumerate(slist):
                    if not isinstance(sl, dict) or not _is_finite_num(sl.get('value')) or sl['value'] < 0:
                        errors.append(f"{path}.slices[{si}]: slice missing non-negative finite numeric 'value'")
                    else:
                        if 'color' in sl:
                            _check_color(sl['color'], 'color', f"{path}.slices[{si}]")
                        if 'fill' in sl:
                            _check_fill(sl['fill'], 'fill', f"{path}.slices[{si}]")
        elif t == 'matrix':
            qraw = e.get('quadrants')
            if qraw is not None:
                if isinstance(qraw, list):
                    if len(qraw) > 4:
                        errors.append(f"{path} (t='matrix'): 'quadrants' list supports at most 4 items, got {len(qraw)}")
                    for qi, qd in enumerate(qraw):
                        if not isinstance(qd, dict):
                            errors.append(f"{path}.quadrants[{qi}]: quadrant must be an object")
                        else:
                            if 'color' in qd:
                                _check_color(qd['color'], 'color', f"{path}.quadrants[{qi}]")
                            if 'fill' in qd:
                                _check_fill(qd['fill'], 'fill', f"{path}.quadrants[{qi}]")
                elif isinstance(qraw, dict):
                    for qk, qd in qraw.items():
                        if str(qk).strip().lower() not in VALID_MATRIX_QUADRANTS:
                            errors.append(f"{path}.quadrants: unknown key '{qk}' (use: tl tr bl br)")
                        elif not isinstance(qd, dict):
                            errors.append(f"{path}.quadrants.{qk}: quadrant must be an object")
                        else:
                            if 'color' in qd:
                                _check_color(qd['color'], 'color', f"{path}.quadrants.{qk}")
                            if 'fill' in qd:
                                _check_fill(qd['fill'], 'fill', f"{path}.quadrants.{qk}")
                else:
                    errors.append(f"{path} (t='matrix'): 'quadrants' must be a list or object")
            ilist = e.get('items')
            if ilist is not None:
                if not isinstance(ilist, list):
                    errors.append(f"{path} (t='matrix'): 'items' must be a list")
                else:
                    for ii, it in enumerate(ilist):
                        if not isinstance(it, dict):
                            errors.append(f"{path}.items[{ii}]: item must be an object")
                            continue
                        for coord in ('x', 'y'):
                            if coord in it and it[coord] is not None:
                                if not _is_finite_num(it[coord]) or not (0.0 <= float(it[coord]) <= 1.0):
                                    errors.append(f"{path}.items[{ii}]: {coord} must be in [0, 1], got {it[coord]!r}")
                        if 'quadrant' in it and it['quadrant'] is not None:
                            qv = it['quadrant']
                            ok_q = (isinstance(qv, int) and not isinstance(qv, bool) and 0 <= qv <= 3) or (
                                isinstance(qv, str) and qv.strip().lower() in VALID_MATRIX_QUADRANTS
                            )
                            if not ok_q:
                                errors.append(f"{path}.items[{ii}]: quadrant='{qv}' is invalid (use: tl tr bl br or 0..3)")
                        if 'color' in it:
                            _check_color(it['color'], 'color', f"{path}.items[{ii}]")
                        if 'fill' in it:
                            _check_fill(it['fill'], 'fill', f"{path}.items[{ii}]")
        elif t == 'funnel':
            stlist = e.get('stages')
            if not isinstance(stlist, list) or not stlist:
                errors.append(f"{path} (t='funnel'): 'stages' must be a non-empty list")
            else:
                for si, st in enumerate(stlist):
                    if not isinstance(st, dict):
                        errors.append(f"{path}.stages[{si}]: stage must be an object")
                        continue
                    if 'value' in st and st['value'] is not None:
                        sv = st['value']
                        if not (isinstance(sv, str) or (_is_finite_num(sv) and sv >= 0)):
                            errors.append(f"{path}.stages[{si}]: 'value' must be a non-negative number or string, got {sv!r}")
                    if 'color' in st:
                        _check_color(st['color'], 'color', f"{path}.stages[{si}]")
                    if 'fill' in st:
                        _check_fill(st['fill'], 'fill', f"{path}.stages[{si}]")
                    if 'textColor' in st:
                        _check_color(st['textColor'], 'textColor', f"{path}.stages[{si}]")
        elif t == 'trace':
            splist = e.get('spans')
            if not isinstance(splist, list) or not splist:
                errors.append(f"{path} (t='trace'): 'spans' must be a non-empty list")
            else:
                for si, sp in enumerate(splist):
                    if not isinstance(sp, dict):
                        errors.append(f"{path}.spans[{si}]: span must be an object")
                        continue
                    if 'start' not in sp or not _is_finite_num(sp['start']) or sp['start'] < 0:
                        errors.append(f"{path}.spans[{si}]: span missing non-negative finite numeric 'start'")
                    if 'duration' not in sp or not _is_finite_num(sp['duration']) or sp['duration'] < 0:
                        errors.append(f"{path}.spans[{si}]: span missing non-negative finite numeric 'duration'")
                    if 'depth' in sp and sp['depth'] is not None:
                        if not (isinstance(sp['depth'], int) and not isinstance(sp['depth'], bool) and sp['depth'] >= 0):
                            errors.append(f"{path}.spans[{si}]: 'depth' must be an integer >= 0, got {sp['depth']!r}")
                    if sp.get('status') is not None and str(sp['status']).strip().lower() not in VALID_TRACE_STATUSES:
                        errors.append(f"{path}.spans[{si}]: status='{sp['status']}' is invalid.{_suggest(sp['status'], VALID_TRACE_STATUSES)}")
                    if 'color' in sp:
                        _check_color(sp['color'], 'color', f"{path}.spans[{si}]")
                    if 'fill' in sp:
                        _check_fill(sp['fill'], 'fill', f"{path}.spans[{si}]")
        elif t == 'sankey':
            nlist = e.get('nodes')
            s_node_ids: set[str] = set()
            if not isinstance(nlist, list) or not nlist:
                errors.append(f"{path} (t='sankey'): 'nodes' must be a non-empty list")
            else:
                for ni, nd in enumerate(nlist):
                    if not isinstance(nd, dict) or not nd.get('id'):
                        errors.append(f"{path}.nodes[{ni}]: sankey node must be an object with 'id'")
                        continue
                    nid = str(nd['id'])
                    if nid in s_node_ids:
                        errors.append(f"{path}.nodes[{ni}]: duplicate sankey node id '{nid}'")
                    else:
                        s_node_ids.add(nid)
                    if 'col' in nd and not (isinstance(nd['col'], int) and not isinstance(nd['col'], bool)):
                        errors.append(f"{path}.nodes[{ni}]: 'col' must be an integer, got {nd['col']!r}")
                    if 'color' in nd:
                        _check_color(nd['color'], 'color', f"{path}.nodes[{ni}]")
                    if 'fill' in nd:
                        _check_fill(nd['fill'], 'fill', f"{path}.nodes[{ni}]")
            flist = e.get('flows')
            if not isinstance(flist, list):
                errors.append(f"{path} (t='sankey'): 'flows' must be a list")
            else:
                for fi, fl in enumerate(flist):
                    if not isinstance(fl, dict):
                        errors.append(f"{path}.flows[{fi}]: flow must be an object")
                        continue
                    for role in ('from', 'to'):
                        rv = fl.get(role)
                        if not isinstance(rv, str) or (s_node_ids and rv not in s_node_ids):
                            errors.append(f"{path}.flows[{fi}]: {role}='{rv}' matches no sankey node.{_suggest(rv, s_node_ids)}")
                    if 'value' not in fl or not _is_finite_num(fl['value']) or fl['value'] <= 0:
                        errors.append(f"{path}.flows[{fi}]: flow missing positive finite numeric 'value'")
                    if 'color' in fl:
                        _check_color(fl['color'], 'color', f"{path}.flows[{fi}]")
                    if 'fill' in fl:
                        _check_fill(fl['fill'], 'fill', f"{path}.flows[{fi}]")
        elif t == 'wireframe':
            secs = e.get('sections') if 'sections' in e else e.get('blocks')
            if secs is not None:
                if not isinstance(secs, list):
                    errors.append(f"{path} (t='wireframe'): 'sections' must be a list")
                else:
                    for si, sec in enumerate(secs):
                        if not isinstance(sec, dict):
                            errors.append(f"{path}.sections[{si}]: section must be an object")
                            continue
                        if sec.get('kind') is not None and str(sec['kind']).strip().lower() not in VALID_WIREFRAME_KINDS:
                            errors.append(f"{path}.sections[{si}]: kind='{sec['kind']}' is invalid.{_suggest(sec['kind'], VALID_WIREFRAME_KINDS)}")
                        if 'cols' in sec and sec['cols'] is not None:
                            if not (isinstance(sec['cols'], int) and not isinstance(sec['cols'], bool) and 1 <= sec['cols'] <= 12):
                                errors.append(f"{path}.sections[{si}]: cols must be an integer between 1 and 12, got {sec['cols']!r}")
                        if 'h' in sec and sec['h'] is not None:
                            if not _is_finite_num(sec['h']) or sec['h'] <= 0:
                                errors.append(f"{path}.sections[{si}]: h must be a positive finite number, got {sec['h']!r}")
                        if 'color' in sec:
                            _check_color(sec['color'], 'color', f"{path}.sections[{si}]")
                        if 'fill' in sec:
                            _check_fill(sec['fill'], 'fill', f"{path}.sections[{si}]")

    for idx, el in enumerate(els or []):
        _check_elem(el, f"elements[{idx}]")

    return errors, warnings


_SCHEMA_PARTS_CACHE: dict[tuple, tuple[list[str], ...]] = {}


def generate_json_schema(ve_mod) -> dict:
    """Generate a Draft 2020-12 JSON Schema for diagram spec files (kept in sync with code)."""
    color_aliases = getattr(ve_mod, 'COLOR_ALIASES', {})
    ckey = (
        id(ve_mod), len(ve_mod.MAU), len(color_aliases), len(ve_mod.GOC), len(ve_mod.MACRO),
        len(VC.PRESETS), len(VC.PRESET_ALIASES), len(ve_mod.STRATEGIES), len(VLAY.ZONE_STYLES), len(ve_mod.HEAD),
    )
    parts = _SCHEMA_PARTS_CACHE.get(ckey)
    if parts is None:
        base_fills = {'soft', 'code', 'ink'} | {k[5:] for k in T.FILL_LIGHT} | set(ve_mod.LIT)
        fill_aliases = {k for k, v in color_aliases.items() if v in base_fills}
        parts = (
            sorted(set(ve_mod.MAU) | set(ve_mod.LIT) | set(color_aliases) | {'code-fg'}),
            sorted(base_fills | fill_aliases),
            sorted(set(ve_mod.GOC) | set(ve_mod.MACRO)),
            sorted(set(VC.PRESETS) | set(VC.PRESET_ALIASES)),
            sorted(ve_mod.STRATEGIES),
            sorted(VLAY.ZONE_STYLES),
            sorted(ve_mod.HEAD),
        )
        _SCHEMA_PARTS_CACHE[ckey] = parts
    color_tokens, fill_tokens, all_types, presets, strategies, zones, heads = (list(p) for p in parts)

    return {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        '$id': 'https://github.com/nv-minh/drawing-excalidraw-figures/assets/spec.schema.json',
        'title': 'Drawing Excalidraw Figures Spec',
        'description': 'Declarative JSON specification for hand-drawn Excalidraw technical diagrams.',
        'type': 'object',
        'additionalProperties': False,
        'properties': {
            '$schema': {'type': 'string'},
            '_': {'type': 'string', 'description': 'Optional author note ignored by the renderer.'},
            'title': {'type': 'string'},
            'caption': {'type': 'string'},
            'strategy': {'type': 'string', 'enum': strategies},
            'source': {'type': 'string', 'description': 'Relative path to article/source text for number verification.'},
            'extends': {'type': 'string', 'description': 'Relative path to base spec JSON for progressive figures.'},
            'remove': {'type': 'array', 'items': {'type': 'string'}},
            'dimBase': {'type': 'boolean', 'default': True},
            'style': {'type': 'string', 'enum': list(ve_mod.STYLES), 'default': 'sketch'},
            'target': {'type': 'string', 'enum': list(ve_mod.TARGETS), 'default': 'article'},
            'iconStyle': {'type': 'string', 'enum': list(VALID_ICON_STYLES), 'default': 'brand'},
            'colorMode': {'type': 'string', 'enum': list(VALID_COLOR_MODES), 'default': 'minimal'},
            'canvasBg': {'type': 'string', 'enum': list(VALID_CANVAS_BGS), 'default': 'plain'},
            'variant': {'type': 'string', 'enum': list(VALID_VARIANTS), 'default': 'silhouette'},
            'surface': {'type': 'string', 'enum': list(VALID_SURFACES), 'default': 'flat'},
            'elevation': {'oneOf': [{'type': 'boolean'}, {'type': 'integer', 'minimum': 0, 'maximum': 3}], 'default': 0},
            'fontPreset': {'type': 'string', 'enum': list(VALID_FONT_PRESETS), 'default': 'auto'},
            'autoLegend': {
                'description': 'Auto-generate a deduplicated legend from active colors, cloud roles, and edgeKinds.',
                'oneOf': [
                    {'type': 'boolean'},
                    {'type': 'string', 'enum': list(VALID_AUTO_LEGEND)},
                ],
                'default': False,
            },
            'header': {
                'description': 'Optional publication-grade title banner above the diagram.',
                'oneOf': [
                    {'type': 'string'},
                    {
                        'type': 'object',
                        'additionalProperties': False,
                        'properties': {
                            'title': {'type': 'string'},
                            'subtitle': {'type': 'string'},
                            'badge': {'type': 'string'},
                            'color': {'$ref': '#/$defs/color'},
                            'align': {'type': 'string', 'enum': list(VALID_ALIGNS)},
                        },
                    },
                ],
            },
            'footer': {
                'description': 'Optional publication caption/source bar below the diagram.',
                'oneOf': [
                    {'type': 'string'},
                    {
                        'type': 'object',
                        'additionalProperties': False,
                        'properties': {
                            'text': {'type': 'string'},
                            'source': {'type': 'string'},
                            'right': {'type': 'string'},
                            'color': {'$ref': '#/$defs/color'},
                        },
                    },
                ],
            },
            'palette': {
                'anyOf': [
                    {'type': 'string', 'enum': list(PALETTES)},
                    {'type': 'string', 'description': 'Path to custom palette JSON file.'},
                    {'type': 'object'},
                ]
            },
            'elbow': {'type': 'boolean'},
            'corner': {'type': 'number', 'minimum': 0},
            'autoRoute': {'type': 'boolean', 'default': False},
            'autoSpread': {'type': 'boolean', 'default': True},
            'jumps': {'type': 'boolean', 'default': False},
            'transparent': {'type': 'boolean', 'default': False},
            'frameless': {'type': 'boolean', 'default': False},
            'standaloneSvg': {'type': 'boolean', 'default': False},
            'awsLint': {
                'type': 'boolean',
                'default': True,
                'description': 'Enable AWS scope, container hierarchy, and diagram hygiene checks.',
            },
            'layout': {
                'oneOf': [
                    {'type': 'string', 'enum': list(VALID_LAYOUT_MODES)},
                    {
                        'type': 'object',
                        'additionalProperties': False,
                        'properties': {
                            'mode': {'type': 'string', 'enum': list(VALID_LAYOUT_MODES), 'default': 'dag-lr'},
                            'rankGap': {'type': 'number', 'minimum': 0},
                            'nodeGap': {'type': 'number', 'minimum': 0},
                            'pad': {'type': 'number', 'minimum': 0},
                            'align': {'type': 'string', 'enum': list(VALID_LAYOUT_ALIGNS), 'default': 'center'},
                            'labelAwareGap': {'type': 'boolean'},
                            'center': {'type': 'string', 'minLength': 1},
                            'radius': {'type': 'number', 'exclusiveMinimum': 0},
                            'ringGap': {'type': 'number', 'exclusiveMinimum': 0},
                            'startAngle': {'type': 'number'},
                            'cols': {'type': 'integer', 'minimum': 1},
                            'gapX': {'type': 'number', 'minimum': 0},
                            'gapY': {'type': 'number', 'minimum': 0},
                            'rowH': {'type': 'number', 'exclusiveMinimum': 0},
                            'width': {'type': 'number', 'exclusiveMinimum': 0},
                        },
                    },
                ],
                'default': 'manual',
            },
            'layoutGap': {'type': 'number', 'minimum': 0},
            'layoutRankGap': {'type': 'number', 'minimum': 0},
            'layoutAlign': {'type': 'string', 'enum': ['center', 'start', 'end']},
            'steps': {
                'type': 'array',
                'description': 'Optional explicit progressive storytelling step definitions for --steps.',
                'items': {
                    'type': 'object',
                    'additionalProperties': False,
                    'properties': {
                        'title': {'type': 'string'},
                        'notes': {'type': 'string'},
                        'show': {
                            'type': 'array',
                            'items': {'oneOf': [{'type': 'string'}, {'type': 'integer', 'minimum': 0}]},
                        },
                        'highlight': {
                            'type': 'array',
                            'items': {'oneOf': [{'type': 'string'}, {'type': 'integer', 'minimum': 0}]},
                        },
                        'dim': {
                            'type': 'array',
                            'items': {'oneOf': [{'type': 'string'}, {'type': 'integer', 'minimum': 0}]},
                        },
                        'hide': {
                            'type': 'array',
                            'items': {'oneOf': [{'type': 'string'}, {'type': 'integer', 'minimum': 0}]},
                        },
                        'cumulative': {'type': 'boolean', 'default': True},
                        'replace': {'type': 'boolean', 'default': False},
                    },
                },
            },
            'animate': {
                'description': 'Pure-CSS SVG animation mode (true defaults to "flow").',
                'oneOf': [
                    {'type': 'boolean'},
                    {'type': 'string', 'enum': list(VALID_ANIMATE_MODES)},
                ],
            },
            'elements': {
                'type': 'array',
                'items': {'$ref': '#/$defs/element'},
            },
        },
        'anyOf': [{'required': ['elements']}, {'required': ['extends']}],
        '$defs': {
            'color': {'type': 'string', 'enum': color_tokens},
            'fill': {'type': 'string', 'enum': fill_tokens},
            'side': {'type': 'string', 'enum': list(VALID_SIDES)},
            'route': {'type': 'string', 'enum': list(VALID_ROUTES)},
            'head': {'type': 'string', 'enum': heads},
            'zone': {'type': 'string', 'enum': zones},
            'preset': {'type': 'string', 'enum': presets},
            'element': {
                'type': 'object',
                'required': ['t'],
                'properties': {
                    't': {'type': 'string', 'enum': all_types},
                    'id': {'type': 'string'},
                    'x': {'type': 'number'},
                    'y': {'type': 'number'},
                    'w': {'type': 'number', 'exclusiveMinimum': 0},
                    'h': {'type': 'number', 'exclusiveMinimum': 0},
                    'text': {'type': 'string'},
                    'sub': {'type': 'string'},
                    'size': {'type': 'number', 'exclusiveMinimum': 0},
                    'color': {'$ref': '#/$defs/color'},
                    'fill': {'$ref': '#/$defs/fill'},
                    'fillStyle': {'type': 'string', 'enum': list(VALID_FILL_STYLES)},
                    'textColor': {'$ref': '#/$defs/color'},
                    'weight': {'type': 'number', 'minimum': 0},
                    'dashed': {'type': 'boolean'},
                    'dotted': {'type': 'boolean'},
                    'sharp': {'type': 'boolean'},
                    'opacity': {'type': 'number', 'minimum': 0, 'maximum': 100},
                    'link': {'type': 'string', 'maxLength': 2048},
                    'tooltip': {'type': 'string', 'maxLength': 500},
                    'category': {'type': 'string'},
                    'preset': {'$ref': '#/$defs/preset'},
                    'icon': {'type': 'string'},
                    'logo': {'type': 'string'},
                    'iconStyle': {'type': 'string', 'enum': list(VALID_ICON_STYLES)},
                    'iconPos': {'type': 'string', 'enum': list(VALID_ICON_POS)},
                    'variant': {'type': 'string', 'enum': list(VALID_VARIANTS)},
                    'surface': {'type': 'string', 'enum': list(VALID_SURFACES)},
                    'elevation': {'oneOf': [{'type': 'boolean'}, {'type': 'integer', 'minimum': 0, 'maximum': 3}]},
                    'glow': {'oneOf': [{'type': 'boolean'}, {'$ref': '#/$defs/color'}]},
                    'ribbon': {'oneOf': [{'type': 'string'}, {'type': 'object'}]},
                    'statusDot': {'type': 'string'},
                    'badgePos': {'type': 'string', 'enum': list(VALID_BADGE_POS)},
                    'metrics': {'oneOf': [{'type': 'array'}, {'type': 'object'}]},
                    'tech': {'oneOf': [{'type': 'string'}, {'type': 'array', 'items': {'type': 'string'}}]},
                    'ports': {'oneOf': [{'type': 'object'}, {'type': 'array'}]},
                    'replicas': {'oneOf': [{'type': 'integer', 'minimum': 1}, {'type': 'string'}]},
                    'fontWeight': {'oneOf': [{'type': 'integer', 'enum': [400, 500, 600, 700]}, {'type': 'string', 'enum': list(VALID_FONT_WEIGHTS)}]},
                    'shadow': {
                        'oneOf': [
                            {'type': 'boolean'},
                            {'type': 'string', 'enum': ['soft', 'hard']},
                        ],
                    },
                    'role': {'type': 'string', 'enum': list(VALID_ACTOR_ROLES)},
                    'zone': {'$ref': '#/$defs/zone'},
                    'from': {},
                    'to': {},
                    'fromSide': {'$ref': '#/$defs/side'},
                    'toSide': {'$ref': '#/$defs/side'},
                    'route': {'$ref': '#/$defs/route'},
                    'head': {'oneOf': [{'$ref': '#/$defs/head'}, {'type': 'array'}]},
                    'tail': {'oneOf': [{'$ref': '#/$defs/head'}, {'type': 'string', 'enum': list(VALID_BUBBLE_TAILS)}]},
                    'reqHead': {'$ref': '#/$defs/head'},
                    'resHead': {'$ref': '#/$defs/head'},
                    'edgeKind': {'type': 'string', 'enum': list(VALID_EDGE_KINDS)},
                    'traffic': {'type': 'string', 'enum': list(VALID_TRAFFIC_LEVELS)},
                    'labelStyle': {'type': 'string', 'enum': list(VALID_LABEL_STYLES)},
                    'rightOf': {'type': 'string'},
                    'leftOf': {'type': 'string'},
                    'below': {'type': 'string'},
                    'above': {'type': 'string'},
                    'centerX': {'oneOf': [{'type': 'string'}, {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1}]},
                    'centerY': {'oneOf': [{'type': 'string'}, {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1}]},
                    'contains': {'type': 'array', 'items': {'type': 'string'}},
                    'padding': {
                        'oneOf': [
                            {'type': 'number'},
                            {'type': 'array', 'items': {'type': 'number'}, 'minItems': 2, 'maxItems': 2},
                        ],
                    },
                    'padTop': {'type': 'number'},
                    'padBottom': {'type': 'number'},
                    'padLeft': {'type': 'number'},
                    'padRight': {'type': 'number'},
                    'step': {
                        'description': 'Storytelling step number(s) (>= 1), edge step badge, or sequence row spacing in px.',
                        'anyOf': [
                            {'type': 'integer', 'minimum': 1},
                            {'type': 'array', 'items': {'type': 'integer', 'minimum': 1}, 'minItems': 1},
                            {'type': 'number', 'exclusiveMinimum': 0},
                            {'type': 'string'},
                        ],
                    },
                    'lineNumbers': {'type': 'boolean'},
                    'startLine': {'type': 'integer', 'minimum': 1},
                    'highlight': {'type': 'array', 'items': {'type': 'integer', 'minimum': 1}},
                    'diff': {'type': 'boolean'},
                    'xAxis': {'oneOf': [{'type': 'string'}, {'type': 'object'}]},
                    'yAxis': {'oneOf': [{'type': 'string'}, {'type': 'object'}]},
                    'quadrants': {'oneOf': [{'type': 'array'}, {'type': 'object'}]},
                    'stages': {'type': 'array', 'items': {'type': 'object'}},
                    'showRates': {'type': 'boolean'},
                    'spans': {'type': 'array', 'items': {'type': 'object'}},
                    'totalMs': {'type': 'number', 'exclusiveMinimum': 0},
                    'labelW': {'type': 'number', 'exclusiveMinimum': 0},
                    'rowH': {'type': 'number', 'exclusiveMinimum': 0},
                    'unit': {'type': 'string'},
                    'nodes': {'type': 'array', 'items': {'type': 'object'}},
                    'flows': {'type': 'array', 'items': {'type': 'object'}},
                    'nodeW': {'type': 'number', 'exclusiveMinimum': 0},
                    'device': {'type': 'string', 'enum': list(VALID_WIREFRAME_DEVICES)},
                    'url': {'type': 'string'},
                    'sections': {
                        'type': 'array',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'cols': {'type': 'integer', 'minimum': 1, 'maximum': 12},
                                'h': {'type': 'number', 'exclusiveMinimum': 0},
                            },
                        },
                    },
                    'blocks': {
                        'type': 'array',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'cols': {'type': 'integer', 'minimum': 1, 'maximum': 12},
                                'h': {'type': 'number', 'exclusiveMinimum': 0},
                            },
                        },
                    },
                },
            },
        },
    }


def write_schema_file(ve_mod, path=None) -> pathlib.Path:
    target = pathlib.Path(path) if path else (ROOT / 'assets' / 'spec.schema.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    schema = generate_json_schema(ve_mod)
    target.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return target
