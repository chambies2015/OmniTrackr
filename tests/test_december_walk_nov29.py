"""Nov 29 2026: the fourth frozen-clock walk of December and January, on November-Updates with #352-#358.

The walk read every page at 40 moments from November 28 2026 to February 1 2027 (guest, a long-time member,
a member with an unanswered support note and a member who joins on December 5) and rendered the signed-in
home on desktop and phone at ten of them. No page errored. What it found was on December bingo, which
stays up as a record after December: four of its sentences were written for December and read wrong in
January.

- "Finish something from 2026" said "Anything released this year".
- The 2027 pledge square asked what you want to finish "next year".
- The three-formats square linked to "This month's challenge" at /#challenge, which in January is
  January's challenge. It links to the December challenge page now.
- How we chose the squares ended with "the things people already do here this month".
"""
from datetime import datetime

from app import bingo
from app.bingo_data import EDITIONS

JAN_10 = datetime(2027, 1, 10, 12, 0)


def _squares(year):
    return {item["key"]: item for item in EDITIONS[year]["squares"]}


def test_bingo_words_still_hold_in_january(client, monkeypatch):
    monkeypatch.setattr(bingo, "_now", lambda: JAN_10)
    page = client.get("/holidays/bingo").text
    assert "The 2026 cards are closed" in page
    assert "Anything released in 2026" in page and "Anything released this year" not in page
    assert "finish in 2027. It takes about a minute." in page and "finish next year" not in page
    assert "already do here in December." in page and "already do here this month" not in page
    assert 'href="/challenges/december-2026">The December challenge' in page
    assert "This month&#x27;s challenge" not in page and "This month's challenge" not in page


def test_bingo_squares_name_their_own_year():
    squares = _squares(2026)
    assert "2026" in squares["new"]["detail"]
    assert "2027" in squares["pledge"]["detail"]
    assert squares["formats"]["help"] == ("/challenges/december-2026", "The December challenge")
    for item in squares.values():
        assert "this year" not in item["detail"] and "next year" not in item["detail"], item["key"]
