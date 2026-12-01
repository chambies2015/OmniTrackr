"""Nov 30 2026 end-user sweep of the social, sharing and seasonal pages: the fixes it made."""
from app import models
from app.routers import yearbook as yearbook_router
from tests.test_title_pages import LONG_REVIEW, add_movie, member

PAGE = "/titles/movie/interstellar-2014"


def _me(db):
    return db.query(models.User).filter_by(username="testuser").one()


def test_your_own_review_says_so_instead_of_offering_helpful_and_report(authenticated_client, db_session):
    other = add_movie(db_session, member(db_session, "a"), review=LONG_REVIEW, review_public=True)
    mine = add_movie(db_session, _me(db_session), review=LONG_REVIEW + " Mine.", review_public=True)
    db_session.commit()

    html = authenticated_client.get(PAGE).text
    section = html[html.index('id="community-title"'):html.index('id="write-review"')]
    assert section.count("title-review__actions--mine") == 1
    assert f'data-review-id="{mine.id}"' not in section  # no Helpful button on your own card
    assert f'data-review-id="{other.id}"' in section  # other members' cards keep it
    assert '<span class="title-review__mine">Your review</span>' in section and 'href="#write-review">Edit it</a>' in section
    assert "Edit your review of Interstellar" in html and "Add your review of Interstellar" not in html


def test_signed_out_and_other_members_still_get_helpful_on_every_card(client, db_session):
    first = add_movie(db_session, member(db_session, "a"), review=LONG_REVIEW, review_public=True)
    second = add_movie(db_session, member(db_session, "b"), review=LONG_REVIEW + " Again.", review_public=True)
    db_session.commit()

    html = client.get(PAGE).text
    assert "title-review__actions--mine" not in html
    assert f'data-review-id="{first.id}"' in html and f'data-review-id="{second.id}"' in html
    assert "Add your review of Interstellar" in html


def _shelves(*counts):
    names = ["films", "shows", "games", "books", "anime", "albums", "manga", "podcasts", "audiobooks"]
    return {"total": sum(counts), "shelves": [{"category": names[i], "count": n, "label": f"{n} {names[i]}"}
                                              for i, n in enumerate(counts)]}


def test_yearbook_numbers_add_up_to_the_heading_when_shelves_are_cut():
    html = yearbook_router._numbers_html(_shelves(5, 2, 2, 2, 1, 1, 1, 1, 1), 2026)
    assert "16 titles finished in 2026" in html
    chips = html.split("<li>")[1:]
    assert len(chips) == 6
    assert chips[-1].startswith("4 more</li>")  # five shelves shown, the last four folded into one chip


def test_yearbook_numbers_show_every_shelf_when_six_or_fewer():
    html = yearbook_router._numbers_html(_shelves(5, 2, 2, 2, 1, 1), 2026)
    assert "more</li>" not in html and html.count("<li>") == 6
