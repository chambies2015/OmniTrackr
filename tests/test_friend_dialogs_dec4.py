"""Dec 4 2026 restyle of the friend profile and collection studio dialogs (CSS + stat labels)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "app/static/member-look.css").read_text(encoding="utf-8")
INDEX = (ROOT / "app/templates/index.html").read_text(encoding="utf-8")
FRIEND = (ROOT / "app/static/dashboard/lazy/friend-profile.js").read_text(encoding="utf-8")


def test_stylesheet_version_bumped():
    assert INDEX.count("/static/member-look.css?v=20261210-recommend-1") == 1


def test_secondary_buttons_outlined_app_wide():
    assert "body.app-shell .action-btn.secondary,\nbody.app-shell .modal-content .action-btn.secondary {" in CSS


def test_friend_profile_rules_are_scoped_to_the_dialog():
    for rule in ("#friendProfileModal .stat-card::before { content: none;", "#friendProfileModal .accordion-header h3::before",
                 "#collectionStudioModal .collection-studio-modal__actions {"):
        assert rule in CSS
    # Phone sheets for the two dialogs only.
    assert ":is(#friendProfileModal, #collectionStudioModal).modal-overlay { align-items: flex-end; padding: 0; }" in CSS


def test_no_ad_like_class_names():
    assert ".ad-" not in CSS.split("Secondary buttons everywhere (Dec 4 2026)")[1]


def test_friend_stats_labels_have_no_colons():
    stats = FRIEND[FRIEND.index('<div class="friend-stats-compact">'):FRIEND.index("statsDiv.style.display")]
    assert ":</span>" not in stats
    assert "<span>Average rating</span>" in stats
    assert "Statistics Available" not in FRIEND
