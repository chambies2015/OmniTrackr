"""Sign-up pass (Dec 11 2026): desktop hero sign-up row on the first screen, side panel in the sign-up pop-up."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANDING = (ROOT / "app/templates/public_landing.html").read_text(encoding="utf-8")
CSS = (ROOT / "app/static/public-landing.css").read_text(encoding="utf-8")
JS = (ROOT / "app/static/public-landing.js").read_text(encoding="utf-8")


def test_dialog_has_side_panel_before_the_form_slot():
    dialog = LANDING[LANDING.index('<dialog id="authDialog"'):LANDING.index("</dialog>")]
    assert 'data-auth-side' in dialog and 'aria-label="What you get"' in dialog
    assert dialog.index("data-auth-side") < dialog.index("data-auth-dialog-slot")
    # Hidden until the script decides the sign-up form is showing.
    assert '<aside class="lp-auth-side" data-auth-side aria-label="What you get" hidden>' in dialog


def test_assets_bumped():
    assert "/static/public-landing.css?v=20261211-signup-1" in LANDING
    assert "/static/public-landing.js?v=20261211-signup-1" in LANDING


def test_desktop_hero_rules_keep_signup_row_up():
    block = CSS[CSS.index("Sign-up pass (Dec 11 2026)"):]
    assert ".lp-hero__news a:nth-child(n+2) { display: none; }" in block
    assert ".lp-quick__list { flex-wrap: wrap; max-height: 40px; overflow: hidden;" in block
    assert '.lp-auth-dialog[data-side="signup"]' in block
    # test_homepage_stage reads the last reduced-motion block; this pass adds none.
    assert "prefers-reduced-motion" not in block


def test_side_panel_only_uses_safe_cover_addresses():
    assert "function drawAuthSide()" in JS and "function fitQuickPicks()" in JS
    assert "img.referrerPolicy = 'no-referrer'" in JS
    assert ".innerHTML" not in JS[JS.index("function wallCovers"):JS.index("function drawAuthSide")]
