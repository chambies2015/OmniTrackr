"""Dec 4 2026 pass on custom tabs, Add a friend, the cover pickers, Add to collection and the finish reflection."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "app/static/member-look.css").read_text(encoding="utf-8")
INDEX = (ROOT / "app/templates/index.html").read_text(encoding="utf-8")
DASH = ROOT / "app/static/dashboard"
TABS = (DASH / "custom-tabs.js").read_text(encoding="utf-8")
MANAGER = (DASH / "lazy/custom-tab-manager.js").read_text(encoding="utf-8")
CORE = (DASH / "core.js").read_text(encoding="utf-8")
STUDIO = (DASH / "lazy/collection-studio.js").read_text(encoding="utf-8")
BLOCK = CSS[CSS.index("Custom tabs, Add a friend, cover pickers"):]


def test_stylesheet_version_bumped():
    assert INDEX.count("/static/member-look.css?v=20261210-recommend-1") == 1


def test_custom_tab_phone_cards_use_the_tabs_own_labels():
    # Every value cell carries its field's label; phones print it instead of the movie column names.
    assert 'data-label="${escapeHtml(field.label)}"' in TABS
    assert "content: attr(data-label);" in BLOCK
    assert ".custom-shelf .custom-shelf__table td::before { content: none; }" in BLOCK


def test_custom_tab_form_fields_have_visible_labels():
    gen = TABS[TABS.index("function generateCustomTabFormFields"):TABS.index("async function handleAddCustomTabItem")]
    assert gen.count('for="${id}"') >= 2
    # Ids the add and edit code read stay the same.
    assert "const id = `customTab${tab.id}Field${field.key}`;" in gen
    assert 'id="customTab${tab.id}PosterUrl"' in TABS and 'type="text" id="customTab${tab.id}PosterUrl"' in TABS


def test_existing_field_keys_are_never_rewritten():
    add = MANAGER[MANAGER.index("function addCustomTabField"):MANAGER.index("function validateFieldKey")]
    assert "if (keyInput && labelInput && !(fieldData && fieldData.key))" in add
    assert '<input type="hidden" id="fieldKey${fieldId}">' in add
    # Values stay the API's field types; only the visible names changed.
    for value in ("text", "number", "date", "boolean", "rating", "review", "status"):
        assert f'<option value="{value}">' in add


def test_generated_keys_pass_the_server_pattern():
    body = MANAGER[MANAGER.index("function customTabFieldKeyFor"):]
    assert "if (/^[0-9]/.test(base)) base = `f_${base}`;" in body
    assert "if (!base) base = 'field';" in body
    assert re.fullmatch(r"^[a-zA-Z_][a-zA-Z0-9_]*$", "f_2nd_score")


def test_danger_buttons_beat_the_important_red():
    assert "background-color: transparent !important;" in BLOCK


def test_cover_pickers_are_keyboard_reachable_and_drawn():
    assert "function makeSearchResultPickable(item)" in CORE
    for name in ("books", "music", "manga", "podcasts", "audiobooks"):
        source = (DASH / f"lazy/metadata-{name}.js").read_text(encoding="utf-8")
        assert "makeSearchResultPickable(item);" in source
        assert "No Cover" not in source
        assert '<div class="search-result-cover">' in source
    assert INDEX.count('class="modal-content search-picker-modal"') == 5


def test_add_a_friend_uses_the_shared_dialog_header():
    modal = INDEX[INDEX.index('<div id="friendRequestModal"'):INDEX.index("<!-- Image Popup Modal -->")]
    assert 'class="modal-close" data-action="close-friend-request-modal"' in modal
    assert 'for="friendRequestUsername"' in modal
    assert "close-button" not in modal
    assert "'friend-request': closeFriendRequestModal," in CORE


def test_collection_picker_can_start_a_collection():
    assert "function collectionPickerNewForm(first)" in STUDIO
    assert "await addToCollection(created.id);" in STUDIO
    assert "Create your first collection in the Collections tab" not in STUDIO


def test_custom_tab_manager_has_no_inline_styles():
    modal = INDEX[INDEX.index('<div id="customTabManagerModal"'):INDEX.index("<!-- Music Search Results Modal -->")]
    assert 'style="display: none;"' in modal
    assert modal.count("style=") == 2


def test_no_ad_like_class_names():
    assert not re.search(r"\.ad-|class=\"ad-", BLOCK)
