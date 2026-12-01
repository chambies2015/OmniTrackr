"""Ad blockers hide elements by class name, whatever the element is.

EasyList (on by default in uBlock Origin, AdBlock and Adblock Plus) has the
generic rule ``##.ad-calendar``. The advent calendar's whole article carried
that class, so for anyone with an ad blocker the page was blank between the
header and the footer (Dec 1 2026). The Fanboy annoyance list does the same
for ``.share-wrap`` and ``.social-head``.

These tests keep our own content off those names. Affiliate links are left
alone on purpose: hiding them is what the lists mean to do.
"""
import re
from datetime import datetime
from pathlib import Path

import pytest

from app import advent_calendar as advent

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
TEMPLATES = ROOT / "app" / "templates"

# Generic element-hiding rules from EasyList and Fanboy's annoyance list that
# matched OmniTrackr class names on Dec 1 2026, plus near neighbours that a
# future "ad-" prefixed component could easily pick.
BLOCKED = {
    "ad-calendar", "ad-cell", "ad-grid", "ad-hero", "ad-loader", "ad-board", "ad-door",
    "share-wrap", "share-footer", "social-head",
}

ADVENT_FILES = [STATIC / "advent-calendar.css", STATIC / "advent-calendar.js",
                ROOT / "app" / "routers" / "advent_calendar.py"]


def _classes(html: str) -> set[str]:
    return {name for value in re.findall(r'class="([^"]*)"', html) for name in value.split()}


@pytest.fixture
def december(monkeypatch):
    monkeypatch.delenv("ADVENT_CALENDAR_OPENS", raising=False)
    monkeypatch.setattr(advent, "_now", lambda: datetime(2026, 12, 1, 18, 0))


@pytest.mark.parametrize("path", ["/holidays/advent-calendar", "/holidays/advent-calendar/2026/1"])
def test_advent_pages_use_no_ad_prefixed_classes(client, december, path):
    page = client.get(path)
    assert page.status_code == 200
    classes = _classes(page.text)
    assert "advent-calendar" in classes
    assert not [name for name in classes if name.startswith("ad-")]
    assert not classes & BLOCKED


def test_signed_in_advent_page_uses_no_ad_prefixed_classes(authenticated_client, december):
    page = authenticated_client.get("/holidays/advent-calendar#door-1")
    assert page.status_code == 200
    assert 'id="door-1"' in page.text
    assert not [name for name in _classes(page.text) if name.startswith("ad-")]


def test_advent_css_and_js_select_no_ad_prefixed_classes():
    for path in ADVENT_FILES:
        text = path.read_text(encoding="utf-8")
        # "/static/ad-loader.js" is the real ad script; anything else named ad-* is ours.
        found = set(re.findall(r'(?<![\w/.-])\.?ad-[a-z][\w-]*', text)) - {"ad-loader"}
        assert not found, f"{path.name}: {sorted(found)}"


def test_no_stylesheet_or_template_uses_a_blocked_class():
    for path in list(STATIC.glob("*.css")) + list(TEMPLATES.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        css = set(re.findall(r"\.([A-Za-z][\w-]*)", text)) if path.suffix == ".css" else _classes(text)
        hits = css & BLOCKED
        assert not hits, f"{path.name}: {sorted(hits)}"
