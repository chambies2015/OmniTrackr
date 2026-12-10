"""Journal, Postcards and Collections look pass (Dec 4 2026)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
CSS = (STATIC / "member-look.css").read_text(encoding="utf-8")
INDEX = (ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
JOURNAL = (STATIC / "dashboard" / "lazy" / "activity-journal.js").read_text(encoding="utf-8")
POSTCARDS = (STATIC / "dashboard" / "lazy" / "postcards.js").read_text(encoding="utf-8")
COLLECTIONS = (STATIC / "dashboard" / "lazy" / "collections.js").read_text(encoding="utf-8")


def test_stylesheet_version_bumped_once():
    assert INDEX.count("/static/member-look.css?v=20261210-recommend-1") == 1


def test_rooms_block_is_scoped_to_the_three_tabs():
    block = CSS[CSS.index("Journal, Postcards and Collections (Dec 4 2026)"):]
    for tab in ("#activity-tab", "#recommendations-tab", "#collections-tab"):
        assert tab in block
    # Ad blockers hide generic "ad-*" names (see adblock pass, Dec 1).
    assert ".ad-" not in block


def test_secondary_buttons_are_outlined_in_these_tabs():
    assert "#collections-tab) .action-btn.secondary {" in CSS


def test_journal_rows_carry_format_and_a_day_tile():
    assert "article.dataset.format = entry.category" in JOURNAL
    assert "function buildActivityDayTile" in JOURNAL
    # The full date stays readable for screen readers beside the visible clock time.
    assert "full.className = 'sr-only'" in JOURNAL
    assert "activityIcon" not in JOURNAL


def test_postcard_replies_have_one_filled_button():
    assert "action === 'library' ? 'action-btn' : 'action-btn secondary'" in POSTCARDS


def test_collection_rows_without_covers_get_a_drawn_initial():
    assert "collection-card__thumb--drawn" in COLLECTIONS
    assert "row.dataset.format = item.category" in COLLECTIONS
