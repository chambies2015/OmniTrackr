"""November 29 2026 pass before the AdSense resubmit: /titles and /daily explain themselves, six binge guides grow."""
import json
import re
from html import unescape

from app import corrections_log, daily, title_charts, title_pages, trending
from app.binge_guides import GUIDES as BINGE
from app.routers import daily as daily_router
from tests.test_title_pages import add_movie, member


def _json_ld(html):
    found = []
    for block in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        data = json.loads(unescape(block))
        found.extend(data if isinstance(data, list) else data.get("@graph", [data]))
    return found


def test_titles_directory_explains_its_numbers(client, db_session):
    empty = client.get("/titles").text
    assert "How this page is counted" not in empty  # nothing listed, nothing to explain
    for index in range(2):
        add_movie(db_session, member(db_session, f"hub{index}"), title="Arrival", year=2016)
    db_session.commit()
    html = client.get("/titles").text
    assert "How this page is counted" in html and "What a title page holds" in html
    assert html.index("How this page is counted") > html.index("Arrival")
    # The figures are the ones the code applies.
    assert f"{title_pages.MIN_RATINGS_SHOWN} members have rated it" in html
    assert f"once {title_pages.SPREAD_MIN_RATINGS} have" in html
    assert f"about {title_pages.AD_MIN_REVIEW_WORDS} words" in html
    assert f"A title needs {title_charts.CHART_MIN_RATINGS} ratings" in html
    assert "18 most-tracked titles" in html and "every 10 minutes" in html
    assert 'href="/trending"' in html


def test_member_charts_use_an_before_a_vowel(client):
    for kind, noun in (("anime", "an anime"), ("album", "an album"), ("audiobook", "an audiobook"), ("movie", "a movie"),
                       ("tv", "a TV show")):
        html = client.get(f"/titles/{kind}").text
        assert f"who rated {noun} in their own library" in html, kind
        assert f"{noun[0].upper()}{noun[1:]} joins this chart once" in html, kind
        assert "a anime" not in html and "a album" not in html and "a audiobook" not in html


def test_trending_counts_get_thousands_separators():
    assert trending._plural(1074, "title") == "1,074 titles"
    assert trending._plural(1, "member") == "1 member"


def test_daily_explains_how_puzzles_are_made_and_what_it_keeps(client):
    html = client.get("/daily").text
    assert "How the puzzles are made" in html and "What the game keeps about you" in html
    assert f"the bank holds {len(daily.PUZZLES)} so far" in html
    assert daily_router._bank_words().endswith(" albums") and daily_router._bank_words().count(",") == 4
    assert html.index("What the game keeps about you") < html.index("Track what you guess")
    # What the page says is sent with a guess is what the API takes.
    assert set(daily_router.DailyGuess.model_fields) == {"guess", "attempt"}
    script = open("app/static/daily.js", encoding="utf-8").read()
    assert "localStorage" in script and "Only puzzles played on their own day count" in script


def test_binge_guides_from_nov29_show_their_additions_and_log_them(client):
    change = next(change for change in corrections_log.guide_changes() if change.date == "2026-11-29")
    logged = dict(change.pages)
    assert len(logged) == len(corrections_log._NOV29_ADDED) == 12
    for slug, (section_id, answers) in corrections_log._NOV29_ADDED.items():
        guide = BINGE[slug]
        assert guide["reviewed"] == "2026-11-29", slug
        html = client.get(f"/binge-calculator/{slug}").text
        line = logged[f"/binge-calculator/{slug}"]
        if section_id:
            heading = next(title for sid, title, _ in guide["sections"] if sid == section_id)
            assert f'id="{section_id}"' in html and heading in line, slug
        faq = next(item for item in _json_ld(html) if item.get("@type") == "FAQPage")
        assert len(faq["mainEntity"]) == len(guide["faq"]), slug
        for question, _ in guide["faq"][len(guide["faq"]) - answers:]:
            assert question in line, slug
        assert "—" not in line and "  " not in line
    for slug in corrections_log._NOV29_ADDED:
        text = " ".join(p for _, _, paras in BINGE[slug]["sections"] for p in paras)
        text += " ".join(a for _, a in BINGE[slug]["faq"])
        assert "—" not in text and "  " not in text, slug
