"""Nov 30 2026 core tracker sweep: backup restores, library search spacing, Excel CSVs, phone notices."""
import json
from pathlib import Path

import pytest

from app import models
from app.import_studio import parse_csv

ROOT = Path(__file__).resolve().parents[1]


def _backup(**lists):
    data = {"movies": [], "tv_shows": []}
    data.update(lists)
    return {"file": ("backup.json", json.dumps(data).encode("utf-8"), "application/json")}


class TestRestoreKeepsDuplicateEntries:
    def test_two_entries_with_the_same_identity_both_come_back(self, authenticated_client, db_session):
        first = {"title": "Heat", "director": "Michael Mann", "year": 1995, "rating": 9.0, "review": "First watch"}
        second = {"title": "Heat", "director": "Michael Mann", "year": 1995, "rating": 7.0, "review": "Rewatch"}
        restored = authenticated_client.post("/import/file/", files=_backup(movies=[first, second]))
        assert restored.status_code == 200
        assert restored.json()["movies_created"] == 2
        rows = db_session.query(models.Movie).order_by(models.Movie.id).all()
        assert [(row.rating, row.review) for row in rows] == [(9.0, "First watch"), (7.0, "Rewatch")]

    def test_restoring_the_same_backup_again_adds_nothing(self, authenticated_client, db_session):
        games = [{"title": "Hades", "release_date": None, "rating": 9.0},
                 {"title": "Hades", "release_date": None, "rating": 8.0}]
        assert authenticated_client.post("/import/file/", files=_backup(video_games=games)).json()["video_games_created"] == 2
        again = authenticated_client.post("/import/file/", files=_backup(video_games=games)).json()
        assert (again["video_games_created"], again["video_games_updated"]) == (0, 2)
        ratings = sorted(row.rating for row in db_session.query(models.VideoGame).all())
        assert ratings == [8.0, 9.0]

    def test_a_single_entry_still_updates_the_existing_title(self, authenticated_client, db_session):
        db_session.add(models.Book(user_id=1, title="Dune", author="Frank Herbert", year=1965, rating=6.0))
        db_session.commit()
        book = {"title": "Dune", "author": "Frank Herbert", "year": 1965, "rating": 9.0}
        result = authenticated_client.post("/import/file/", files=_backup(books=[book])).json()
        assert (result["books_created"], result["books_updated"]) == (0, 1)
        assert db_session.query(models.Book).one().rating == 9.0


class TestLibrarySearchIgnoresOuterSpaces:
    @pytest.fixture
    def shelf(self, db_session):
        db_session.add_all([
            models.Book(user_id=1, title="Dune", author="Frank Herbert", year=1965),
            models.Book(user_id=1, title="Emma", author="Jane Austen", year=1815),
        ])
        db_session.commit()

    @pytest.mark.parametrize("typed", ["Dune ", " dune", "  Dune  "])
    def test_library_page(self, authenticated_client, shelf, typed):
        page = authenticated_client.get("/library/page/books", params={"search": typed}).json()
        assert [item["title"] for item in page["items"]] == ["Dune"]

    @pytest.mark.parametrize("typed", ["Dune ", " dune"])
    def test_category_list(self, authenticated_client, shelf, typed):
        found = authenticated_client.get("/books/", params={"search": typed}).json()
        assert [item["title"] for item in found] == ["Dune"]

    def test_only_spaces_lists_everything(self, authenticated_client, shelf):
        assert authenticated_client.get("/library/page/books", params={"search": "   "}).json()["total"] == 2


class TestExcelCsvEncodings:
    ROWS = "title,type,year\nAmélie,movie,2001\nCrème brûlée,book,2010\n"

    @pytest.mark.parametrize("encoding", ["cp1252", "utf-16", "utf-8-sig"])
    def test_excel_saves_are_read(self, encoding):
        _, rows = parse_csv(self.ROWS.encode(encoding), "auto", None, {}, "list.csv")
        assert [row.title for row in rows] == ["Amélie", "Crème brûlée"]

    def test_preview_shows_the_accented_title(self, authenticated_client):
        preview = authenticated_client.post(
            "/import-studio/preview/",
            files={"file": ("list.csv", self.ROWS.encode("cp1252"), "text/csv")}, data={"source": "auto"},
        )
        assert preview.status_code == 200
        assert preview.json()["preview"][0]["title"] == "Amélie"

    def test_binary_files_are_still_refused(self, authenticated_client):
        refused = authenticated_client.post(
            "/import-studio/preview/", files={"file": ("list.csv", b"\xff\xfe\x00", "text/csv")}
        )
        assert refused.status_code == 400


def test_phone_notices_move_above_an_open_action_sheet():
    css = (ROOT / "app/static/app-theme.css").read_text(encoding="utf-8")
    assert "body.has-app-dock.row-sheet-open .app-notices { bottom: auto; top:" in css
    js = (ROOT / "app/static/dashboard/library.js").read_text(encoding="utf-8")
    assert "document.body?.classList.toggle('row-sheet-open', menu.open || !!document.querySelector?.('details.row-menu[open]'))" in js
    html = (ROOT / "app/templates/index.html").read_text(encoding="utf-8")
    assert "/static/app-theme.css?v=20261130-sheet-1" in html


class TestStartWallNeedsMoreThanTwoTypedCopies:
    @staticmethod
    def _entry(title, members, image=None):
        from app import title_pages
        base = title_pages.slugify(title)
        return {"kind": "movie", "title": title, "year": 2001, "slug": f"{base}-2001", "base": base,
                "image": image, "members": members}

    def test_two_members_without_a_cover_stay_off_the_wall(self):
        from app import start_flow
        index = [self._entry("<script>alert(1)</script>", 2), self._entry("Amelie", 2, "https://image.tmdb.org/t/p/w342/a.jpg"),
                 self._entry("Memento", 3)]
        ids = [card["id"] for card in start_flow.deck(index, {}, ["movie"])]
        assert ids[:2] == ["movie/memento-2001", "movie/amelie-2001"]
        assert not any("script" in card_id for card_id in ids)

    def test_a_cover_that_is_not_a_web_address_does_not_count(self):
        from app import start_flow
        ids = [card["id"] for card in start_flow.deck([self._entry("Typo Film", 2, "N/A")], {}, ["movie"])]
        assert "movie/typo-film-2001" not in ids
