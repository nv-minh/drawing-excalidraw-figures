"""The part of the reference about an element type, key or section (`ve.py --explain arrow frame layout`)."""
from __future__ import annotations

import json
import re

import ve_schema as VS
from ve_core import ROOT, chet

EXAMPLE_MAX = 400
_CODE = re.compile(r'`([^`]+)`')
_BULLET = re.compile(r'\s*- (\*\*.+?\*\*|`[^`]+`(?: / `[^`]+`)*)')
_SAMPLE = re.compile(r'\s*`?\{"t":"(\w+)"')


def _names(line: str) -> set[str]:
    """What a line is about: the names in a heading, in the first cell of a row, in the title of a bullet, or the type of a sample."""
    if sample := _SAMPLE.match(line):
        return {sample[1]}
    if line.startswith('|'):
        return set(_CODE.findall(line.split('|')[1]))
    bullet = _BULLET.match(line)
    return set(_CODE.findall(bullet[1] if bullet else line if line.startswith('#') else ''))


def _sections() -> list[tuple[str, list[str]]]:
    """`(heading, lines)` for each heading of `references/spec.md`; nothing when this install has no reference."""
    path = ROOT / 'references' / 'spec.md'
    out: list[tuple[str, list[str]]] = []
    fenced = False
    for line in path.read_text(encoding='utf-8').splitlines() if path.is_file() else ():
        fenced ^= line.startswith('```')
        if line.startswith('##') and not fenced:
            out.append((line, []))
        elif out and line.strip() and not line.startswith('```'):
            out[-1][1].append(line)
    return out


def _topic(heading: str) -> str:
    """`## Layout and Reuse` is called `layout`."""
    return heading[3:].split()[0].lower() if heading.startswith('## ') else ''


def _passages(name: str, sections: list[tuple[str, list[str]]]) -> list[str]:
    """The lines about `name`: a whole section, or just the rows and bullets of its own where it shares one."""
    out: list[str] = []
    whole = False
    for heading, lines in sections:
        if heading.startswith('## '):
            whole = _topic(heading) == name
        own, keep = [], False
        for line in lines:
            if not line.startswith(' '):
                keep = name in _names(line)
            if keep or name in _names(line):
                own.append(line)
        if whole or name in _names(heading):
            shared = any(not _SAMPLE.match(line) for line in own)      # each name of the heading has a bullet
            out += [heading, *(own if shared and not whole else lines)]
        else:
            out += own
    return out


def _elements(items: list) -> list[dict]:
    """Every element of a spec, those inside groups too."""
    found = [e for e in items if isinstance(e, dict)]
    return found + [e for g in found for e in _elements(g.get('elements') or [])]


def _example(name: str) -> str:
    """The fullest element of this type in the templates that still fits on a line, else the names of templates to open."""
    fits, stems = ('', ''), []
    for path in sorted((ROOT / 'examples').glob('[0-9]*.json')):
        for el in _elements(json.loads(path.read_text(encoding='utf-8')).get('elements') or []):
            if el.get('t') == name:
                stems.append(path.stem)
                line = json.dumps(el, ensure_ascii=False, separators=(',', ':'))
                if len(fits[1]) < len(line) <= EXAMPLE_MAX:
                    fits = path.stem, line
    if fits[1]:
        return f'Example (examples/{fits[0]}.json): {fits[1]}'
    return 'Templates: ' + ' '.join(f'examples/{s}.json' for s in list(dict.fromkeys(stems))[:3]) if stems else ''


def explain(names: list[str]) -> str:
    """What the reference, the schema and the templates say about each name; without a name, what can be asked."""
    sections = _sections()
    names = [n for arg in names for n in arg.split(',') if n]
    if not names:
        return ('Element types: ' + ' '.join(sorted(VS.TYPE_KEYS))
                + '\nSections: ' + ' '.join(filter(None, (_topic(h) for h, _ in sections)))
                + '\nAny key works too: ve.py --explain arrow frame fillStyle layout')
    out = []
    for name in names:
        part = _passages(name, sections)
        if name in VS.TYPE_KEYS:
            own = ' '.join(sorted(VS.TYPE_KEYS[name] - VS.COMMON_KEYS))
            part += [f'Own keys: {own}' if own else 'Own keys: none', _example(name)]
        elif not part:
            known = {n for h, lines in sections for line in (h, *lines) for n in _names(line)} | {_topic(h) for h, _ in sections}
            chet(f"nothing is called '{name}' in the reference.{VS._suggest(name, sorted(known | set(VS.TYPE_KEYS)))}")
        out.append('\n'.join([f'== {name} ==', *filter(None, part)]))
    if any(n in VS.TYPE_KEYS for n in names):
        out.append('Every element also takes the common keys and the placing keys: --explain common layout')
    if not sections:
        out.append('This install has no references/spec.md: only the keys are listed.')
    return '\n\n'.join(out)
