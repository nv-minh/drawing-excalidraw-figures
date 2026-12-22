"""The landing page (docs/index.html): it shows what the READMEs show, in two languages and two themes."""
from __future__ import annotations

import pathlib
import re

import pytest

import build_reference_sheets as REF
import ve

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs'
HTML = (DOCS / 'index.html').read_text(encoding='utf-8')
README = {lang: (ROOT / name).read_text(encoding='utf-8') for lang, name in (('en', 'README.md'), ('vi', 'README.vi.md'))}
NOTE = {lang: re.search(r'^> (app .+)$', text, re.M).group(1) for lang, text in README.items()}


def test_the_page_shows_the_reference_pictures_of_the_readme():
    """All but the eight styles, which the playground shows, and the figure from the note, which opens the page."""
    in_readme = set(re.findall(r'docs/images/reference/([\w-]+)-light\.png', README['vi'])) - {'note-vi'}
    on_page = set(re.findall(r'<img data-base="images/reference/([\w-]+)"', HTML))
    assert on_page == in_readme


def test_the_page_opens_with_the_note_of_the_readme_and_its_figure():
    assert f'>{NOTE["vi"]}<' in HTML and NOTE['en'] in HTML
    for lang in ('vi', 'en'):
        assert f'images/hero/note-{lang}.svg' in HTML
        svg = (DOCS / 'images' / 'hero' / f'note-{lang}.svg').read_text(encoding='utf-8')
        shown = ''.join(re.findall(r'<text[^>]*>([^<]*)</text>', svg)).replace(' ', '')
        labels = [e.get('text') or e.get('title') for e in REF.from_note(lang)['elements']]
        for label in filter(None, labels):
            assert re.sub(r'\s', '', label) in shown, f'draw it again: python3 scripts/build_gallery_demos.py ({label!r})'


@pytest.fixture(scope='module')
def site(docs_url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = ve._vr._launch(p)

        def visit(lang='vi', theme='light', width=1440, motion='reduce'):
            context = browser.new_context(viewport={'width': width, 'height': 900}, color_scheme=theme, reduced_motion=motion)
            context.add_init_script(f"localStorage.setItem('nn', '{lang}')")
            page = context.new_page()
            page.set_default_timeout(8000)
            page.goto(docs_url)
            page.wait_for_selector('#heroframe svg')
            return page
        yield visit
        browser.close()


@pytest.mark.slow
def test_a_dashed_line_is_still_dashed_when_the_first_figure_is_drawn(site):
    page = site(motion='no-preference')
    dashed = '[...document.querySelectorAll("#heroframe svg [stroke-dasharray]")]'
    assert page.evaluate(f'{dashed}.length') > 0
    assert page.evaluate(f'{dashed}.every(e => getComputedStyle(e).strokeDasharray.split(",").length > 1 && !e.hasAttribute("pathLength"))')


@pytest.mark.slow
def test_the_first_figure_is_large_enough_to_read(site):
    for width, least in ((1440, 420), (390, 300)):
        page = site(width=width)
        scale = page.evaluate('(() => { const s = document.querySelector("#heroframe svg"); return s.getScreenCTM().a * s.viewBox.baseVal.width; })()')
        assert scale >= least, f'{width} px: the figure is {scale:.0f} px wide'


@pytest.mark.slow
def test_the_note_and_its_figure_change_language_together(site):
    page = site()
    words = '(document.querySelector("#heroframe svg")?.textContent || "")'
    assert page.inner_text('#heroghi') == NOTE['vi'] and 'Hàng đợi' in page.evaluate(words)
    page.click('#nn')
    page.wait_for_function(f'{words}.includes("Queue")')
    assert page.inner_text('#heroghi') == NOTE['en']
    page.click('#figswitch button:nth-of-type(2)')
    assert not page.is_visible('#heroghi')
    page.click('#nn')
    page.click('#figswitch button:nth-of-type(1)')
    page.wait_for_function(f'{words}.includes("Hàng đợi")')
    assert page.inner_text('#heroghi') == NOTE['vi']


@pytest.mark.slow
def test_no_vietnamese_is_left_on_the_english_page(site):
    page = site(lang='en')
    left = page.evaluate(r'''() => {
      const vietnamese = /[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]/i, found = [];
      const drawing = e => e.closest('#heroframe, #pg-stage, script, style');
      const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) if (vietnamese.test(walk.currentNode.nodeValue) && !drawing(walk.currentNode.parentElement)) found.push(walk.currentNode.nodeValue.trim());
      for (const e of document.querySelectorAll('[alt], [aria-label], [data-ten], [data-c]'))
        for (const a of ['alt', 'aria-label', 'data-ten', 'data-c']) if (vietnamese.test(e.getAttribute(a) || '') && !drawing(e) && e.id !== 'nn') found.push(`${a}: ${e.getAttribute(a)}`);
      return found;
    }''')
    assert left == []


@pytest.mark.slow
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_a_reference_picture_opens_at_full_size_in_the_theme_on_show(site, theme):
    page = site(theme=theme)
    pairs = page.evaluate('[...document.querySelectorAll("a.goc")].map(a => [a.href, a.querySelector("img").src])')
    assert len(pairs) >= 10
    assert all(link == picture and link.endswith(f'-{theme}.png') for link, picture in pairs)


@pytest.mark.slow
@pytest.mark.parametrize('lang', ['vi', 'en'])
def test_the_page_never_scrolls_sideways(site, lang):
    for width in (360, 390, 768, 1024, 1361, 1440):
        page = site(lang=lang, width=width)
        assert page.evaluate('document.documentElement.scrollWidth - innerWidth') <= 0, f'{width} px wide'
        assert page.evaluate('(() => { const n = document.querySelector("nav .wrap"); return n.scrollWidth - n.clientWidth; })()') <= 0, f'nav, {width} px wide'


@pytest.mark.slow
def test_a_link_in_the_menu_shows_the_heading_of_its_section(site):
    """The menu stays at the top of the window, so a section must not start behind it."""
    page = site()
    links = page.evaluate('[...document.querySelectorAll("nav a[href^=\'#\']")].map(a => a.getAttribute("href")).filter(h => h.length > 1)')
    assert len(links) >= 9
    hidden = page.evaluate('''links => {
      document.documentElement.style.scrollBehavior = 'auto';
      return links.filter(id => {
        location.hash = id;
        return document.querySelector(id + ' h2').getBoundingClientRect().top < document.querySelector('nav').getBoundingClientRect().bottom;
      });
    }''', links)
    assert hidden == []
