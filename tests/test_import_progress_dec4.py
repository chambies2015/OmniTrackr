"""Dec 4 2026: MyAnimeList and AniList progress becomes a private checkpoint on new, unfinished titles."""
import json

from app import models
from app.import_studio import parse_csv

MAL = """<?xml version="1.0" encoding="UTF-8" ?>
<myanimelist>
  <anime>
    <series_title><![CDATA[Frieren]]></series_title>
    <series_episodes>28</series_episodes>
    <my_watched_episodes>12</my_watched_episodes>
    <my_score>0</my_score>
    <my_status>Watching</my_status>
  </anime>
  <anime>
    <series_title><![CDATA[Cowboy Bebop]]></series_title>
    <series_episodes>26</series_episodes>
    <my_watched_episodes>26</my_watched_episodes>
    <my_score>9</my_score>
    <my_status>Completed</my_status>
  </anime>
  <anime>
    <series_title><![CDATA[Mushishi]]></series_title>
    <my_watched_episodes>0</my_watched_episodes>
    <my_status>Plan to Watch</my_status>
  </anime>
  <manga>
    <manga_title><![CDATA[Berserk]]></manga_title>
    <my_read_chapters>120</my_read_chapters>
    <my_status>Reading</my_status>
  </manga>
  <anime>
    <series_title><![CDATA[Monster]]></series_title>
    <my_watched_episodes>30</my_watched_episodes>
    <my_status>Watching</my_status>
  </anime>
</myanimelist>
"""

ANILIST = {
    "source": "anilist", "user": "someone",
    "anime": {"lists": [{"entries": [
        {"status": "CURRENT", "progress": 7, "score": 0,
         "media": {"id": 1, "title": {"english": "Dandadan"}, "startDate": {"year": 2024}, "episodes": 12, "format": "TV"}},
    ]}]},
    "manga": {"lists": [{"entries": [
        {"status": "PAUSED", "progress": 33, "score": 0,
         "media": {"id": 2, "title": {"english": "Vagabond"}, "format": "MANGA"}},
        {"status": "CURRENT", "progress": 5, "score": 0,
         "media": {"id": 3, "title": {"english": "Spice and Wolf"}, "format": "NOVEL"}},
    ]}]},
}


def by_title(rows):
    return {row.title: row for row in rows}


def test_mal_progress_is_read_for_unfinished_titles_only():
    _, rows = parse_csv(MAL.encode(), filename="animelist.xml")
    items = by_title(rows)
    assert items["Frieren"].extra == {"progress": {"unit": "episode", "position": 12}}
    assert items["Berserk"].extra == {"progress": {"unit": "chapter", "position": 120}}
    assert items["Cowboy Bebop"].extra is None
    assert items["Mushishi"].extra is None


def test_anilist_progress_includes_light_novels_as_chapters():
    _, rows = parse_csv(json.dumps(ANILIST).encode(), filename="anilist-someone.json")
    items = by_title(rows)
    assert items["Dandadan"].extra["progress"] == {"unit": "episode", "position": 7}
    assert items["Vagabond"].extra["progress"] == {"unit": "chapter", "position": 33}
    assert items["Spice and Wolf"].category == "books"
    assert items["Spice and Wolf"].extra["progress"] == {"unit": "chapter", "position": 5}


def test_apply_saves_checkpoints_and_leaves_existing_titles_alone(authenticated_client, db_session):
    user_id = db_session.query(models.User).one().id
    db_session.add(models.Anime(user_id=user_id, title="Monster", year=2004, watched=False))
    db_session.commit()
    files = {"file": ("animelist.xml", MAL.encode(), "text/xml")}
    preview = authenticated_client.post("/import-studio/preview/", files=files, data={"source": "auto"})
    assert preview.status_code == 200, preview.text
    data = preview.json()
    frieren = next(item for item in data["preview"] if item["title"] == "Frieren")
    assert frieren["values"]["progress"] == {"unit": "episode", "position": 12}
    applied = authenticated_client.post(
        "/import-studio/apply/", files={"file": ("animelist.xml", MAL.encode(), "text/xml")},
        data={"source": "auto", "fingerprint_confirmation": data["fingerprint"]},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["progress_count"] == 2
    checkpoints = {(c.category, c.unit, c.position) for c in db_session.query(models.ProgressCheckpoint).all()}
    assert checkpoints == {("anime", "episode", 12), ("manga", "chapter", 120)}
    monster = db_session.query(models.Anime).filter_by(title="Monster").one()
    assert db_session.query(models.ProgressCheckpoint).filter_by(item_id=monster.id, category="anime").count() == 0
