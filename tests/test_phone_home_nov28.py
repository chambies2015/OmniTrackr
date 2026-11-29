"""The guest homepage on phones (Nov 28 2026): covers to tap in the first screen, the poster wall
behind the headline, sideways runs of cards further down, and the phone funnel's saved-title step."""
import re

from app import funnel, guest_picks

CSS = open("app/static/public-landing.css", encoding="utf-8").read()
JS = open("app/static/public-landing.js", encoding="utf-8").read()
LANDING = open("app/templates/public_landing.html", encoding="utf-8").read()
PHONE = CSS[CSS.index("/* ---------- Phones first (Nov 28 2026)"):]


def items(count, image=True):
    kinds = (("movie", "Movie"), ("tv", "TV show"), ("anime", "Anime"), ("game", "Video game"))
    return [{"title": f"Title {n}", "label": kinds[n % 4][1], "kind": kinds[n % 4][0], "url": f"/titles/{kinds[n % 4][0]}/title-{n}",
             "image": f"https://img.example/{n}.jpg" if image else None} for n in range(count)]


def test_quick_picks_carry_covers_for_the_phone_row():
    html = guest_picks.quick_picks_html(items(12))
    assert html.count('class="lp-quick__pick"') == guest_picks.QUICK_RAIL == 10
    assert html.count('<img src="https://img.example/') == 10
    # Lazy: on wide screens the covers are display: none, so they are never fetched there.
    for tag in re.findall(r"<img [^>]+>", html):
        assert 'loading="lazy"' in tag and 'width="200"' in tag and 'alt=""' in tag and 'referrerpolicy="no-referrer"' in tag
    # Every button still says what it saves; the cover is decoration.
    assert 'aria-label="Save Title 0 (Movie)"' in html


def test_quick_picks_without_covers_show_a_letter():
    html = guest_picks.quick_picks_html(items(5, image=False))
    assert "<img" not in html and html.count('class="lp-quick__initial">T<') == 5


def test_quick_pick_cover_urls_are_escaped():
    hostile = [{**item, "image": 'https://img.example/x.jpg"><script>alert(1)</script>'} for item in items(4)]
    html = guest_picks.quick_picks_html(hostile)
    assert "<script>" not in html and "&quot;&gt;&lt;script&gt;" in html


def test_wide_screens_keep_four_text_chips():
    head = CSS[:CSS.index("@media (max-width: 640px)", CSS.index("/* ---------- Phones first (Nov 28 2026)"))]
    assert ".lp-quick__art { display: none; }" in head
    assert ".lp-quick__list > li:nth-child(n+5) { display: none; }" in head


def test_phone_hero_puts_covers_above_the_search_box():
    assert ".lp-search--hero { display: flex; flex-direction: column;" in PHONE
    order = {name: int(value) for name, value in re.findall(r"\.lp-search--hero \.(lp-[a-z_-]+) \{[^}]*order: (\d)", PHONE)}
    assert order["lp-search__label"] < order["lp-quick"] < order["lp-search__hint"] < order["lp-search__field"] < order["lp-search__results"]
    # Pressed covers show their tick on the cover, not the chip's leading mark.
    assert '.lp-quick__pick[aria-pressed="true"]::before { content: none; }' in PHONE
    # Results still push the covers and hint aside while they show (Nov 21 rule).
    assert ".lp-search--hero.lp-search--open :is(.lp-quick, .lp-search__hint) { display: none; }" in CSS


def test_poster_wall_sits_behind_the_headline_on_phones():
    stage = re.search(r"\n  \.lp-stage \{([^}]*)\}", PHONE).group(1)
    assert "position: absolute" in stage and "pointer-events: none" in stage and "z-index: 0" in stage
    assert re.search(r"opacity: \.(1|2)\d", stage)  # dim, so the headline and eyebrow keep their contrast
    assert ".lp-hero__copy { position: relative; z-index: 1; }" in PHONE
    # Motion still stops for people who ask for less (the last reduce block is the stage's).
    reduced = CSS[CSS.rindex("@media (prefers-reduced-motion: reduce)"):]
    assert ".lp-stage__col, .lp-stage__row, .lp-stage__card { animation: none; }" in reduced


def test_long_card_runs_scroll_sideways_on_phones_only():
    for selector in (".lp .lp-tour", ".lp .lp-tools__grid", ".lp .lp-reads__grid", ".lp .lp-voices__list", ".lp .lp-import__list"):
        assert selector in PHONE, selector
    assert "scroll-snap-type: x mandatory" in PHONE
    assert ".lp-railbar { display: none; }" in CSS[:CSS.index("@media (max-width: 640px)", CSS.index("/* ---------- Phones first"))]
    for rail in (".lp-tour", ".lp-tools__grid", ".lp-reads__grid", ".lp-voices__list", ".lp-import__list"):
        assert rail in JS[JS.index("var RAILS"):JS.index("var RAILS") + 200]
    assert "window.matchMedia('(max-width: 640px)')" in JS


def test_hero_cover_taps_are_counted():
    assert "report('home_hero_pick')" in JS
    assert "home_hero_pick" in funnel.CLIENT_EVENTS
    assert "home_hero_pick" in dict(funnel.GUEST)


def test_phone_funnel_shows_saved_a_title():
    names = [name for name, _ in funnel.PHONE_STEPS]
    assert names[:3] == ["landing_seen", "guest_pick_added", "signup_form_opened"]
    rows = funnel.phone_summary({"guest_pick_added": 9}, {"guest_pick_added": 4})
    assert rows[1] == {"event": "guest_pick_added", "label": "Saved a title before signing up", "count": 9, "phones": 4}


def test_homepage_loads_the_new_assets(client):
    page = client.get("/").text
    assert "/static/public-landing.css?v=20261128-phone-home-1" in page
    assert "/static/public-landing.js?v=20261129-phone-speed-1" in page
    assert "/static/public-landing.css?v=20261128-phone-home-1" in LANDING
