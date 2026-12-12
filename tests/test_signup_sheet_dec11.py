"""Guides and other public pages (Dec 11 2026): the Start tracking sheet on every screen, an early
"keep a list" note for screens without the rail, the rail note above About this guide, and a link
back to the page after signing up with nothing saved."""
from pathlib import Path

from app import guide_layout, site_chrome

ROOT = Path(__file__).resolve().parents[1]
SITE_NAV = (ROOT / "app/static/site-nav.js").read_text(encoding="utf-8")
GUEST_LIST = (ROOT / "app/static/guest-list.js").read_text(encoding="utf-8")
CSS = (ROOT / "app/static/guide-reader.css").read_text(encoding="utf-8")

BODY = ('<p>Intro one.</p><p>Intro two.</p><section id="picks"><h2>Picks</h2>'
        '<button data-guest-kind="movie" data-guest-slug="up-2009" data-guest-title="Up">Save</button></section>')


def test_inline_note_goes_after_the_opening_paragraphs():
    out = guide_layout._keep_inline(BODY)
    note = out.index('class="guide-keep" data-guest-only')
    assert out.index("Intro two.") < note < out.index('<section id="picks">')
    assert 'href="/#signup" data-guide-signup' in out[note:]


def test_inline_note_needs_save_buttons_and_an_intro():
    assert guide_layout._keep_inline(BODY.replace("data-guest-kind=", "data-x=")) == BODY.replace("data-guest-kind=", "data-x=")
    starts_with_section = '<section><h2>A</h2><p>x</p></section><button data-guest-kind="movie">'
    assert guide_layout._keep_inline(starts_with_section) == starts_with_section


def test_rail_note_sits_above_about_this_guide():
    rail = guide_layout._rail([("#picks", "Picks")], 5, None, "", guide_layout._keep(BODY))
    assert rail.index("guide-toc") < rail.index("guide-rail__keep") < rail.index("guide-rail__about")


def test_inline_note_only_without_the_rail():
    assert "@media (min-width: 1180px) { .guide-keep { display: none; } }" in CSS
    assert guide_layout.CSS_VERSION == "20261211-keep-1"


def test_sheet_on_every_screen_and_names_the_page():
    sheet = SITE_NAV[SITE_NAV.index('"Start tracking" opens a small sheet'):]
    assert "phone.matches" not in sheet
    assert "' Your new library links back to ' + page + '.'" in sheet
    assert site_chrome.SITE_NAV_JS_VERSION == "20261211-sheet-1"


def test_link_back_after_sign_up_without_saved_titles():
    block = GUEST_LIST[GUEST_LIST.index("function offerReturn()"):GUEST_LIST.index("async function importList")]
    assert "readReturn()" in block and "forgetReturn()" in block and "toast(\"You're signed in.\", back)" in block
    importer = GUEST_LIST[GUEST_LIST.index("async function importList"):]
    assert importer.index("offerReturn()") < importer.index("/api/guest-list/import")
