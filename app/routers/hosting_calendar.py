"""/supporters/2027: the 2027 hosting calendar, and the forms supporters use to put their name on a day.
See app/hosting_calendar.py for how money becomes days."""
from __future__ import annotations

import calendar as calendar_lib
from datetime import date
from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from .. import hosting_calendar as hc, support_asks, supporters
from ..dependencies import get_db, get_optional_current_user

router = APIRouter(tags=["supporters"])

CSS_VERSION = "20261204-calendar-1"
JS_VERSION = "20261204-calendar-1"
SITE = "https://omnitrackr.xyz"
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# Messages after a form, by code, so nothing typed ends up on the page.
NOTICES = {
    "picked": "Done. That day has your name on it.",
    "moved": "Taken back. That day goes back to filling in from the front.",
    "taken": "Someone already picked that day. Try another one.",
    "full": "You've placed all your days. Take one back to move it.",
    "none": "There are no days on this account yet. They show up once a Ko-fi payment is linked to it.",
    "bad": f"Pick a day in {hc.YEAR}.",
    "closed": f"The {hc.YEAR} calendar is closed.",
    "mine": "That day is already yours.",
}


def _e(value) -> str:
    return escape(str(value), quote=True)


def _money(value: float) -> str:
    return f"${value:,.0f}" if float(value).is_integer() else f"${value:,.2f}"


def _person(request: Request) -> bool:
    from .tier_list import _person as person
    return person(request)


def _head() -> str:
    return (f'<link rel="stylesheet" href="/static/hosting-calendar.css?v={CSS_VERSION}">'
            f'<script src="/static/hosting-calendar.js?v={JS_VERSION}" defer></script>')


def _kofi_button(label: str = "Support on Ko-fi ↗", ghost: bool = False) -> str:
    return (f'<a class="button{" button--ghost" if ghost else ""}" data-kofi data-kofi-place="calendar" '
            f'href="{_e(supporters.KOFI_URL)}" target="_blank" rel="noopener noreferrer">{_e(label)}</a>')


def _who(cal: hc.Calendar, info: dict) -> str:
    person = cal.people.get(info["user_id"]) if info["user_id"] else None
    if person and person["name"]:
        number = f" (#{person['number']})" if person["number"] else ""
        return f"{person['name']}{number}"
    if person and person["number"]:
        return f"supporter #{person['number']}"
    return "a supporter"


# ---------------------------------------------------------------- the year, drawn

def _month_html(cal: hc.Calendar, month: int, today: date, mine: set) -> str:
    first = date(hc.YEAR, month, 1)
    length = calendar_lib.monthrange(hc.YEAR, month)[1]
    name = f"{first:%B}"
    cells = []
    covered = 0
    for number in range(1, length + 1):
        day = date(hc.YEAR, month, number)
        info = cal.days.get(day)
        classes = ["hc-day"]
        if info:
            covered += 1
            classes.append("hc-day--covered")
            if info["picked"]:
                classes.append("hc-day--picked")
            label = f"{hc.short_date(day)}: covered by {_who(cal, info)}"
            if info["picked"]:
                label += ", who picked it"
        else:
            label = f"{hc.short_date(day)}: not covered yet"
        if day in mine:
            classes.append("hc-day--mine")
            label += " (yours)"
        if day == today:
            classes.append("hc-day--today")
            label += ", today"
        if number == 1:
            classes.append(f"hc-day--start{first.weekday() + 1}")
        cells.append(f'<li id="d-{day.isoformat()}" class="{" ".join(classes)}" data-day="{day.isoformat()}" '
                     f'title="{_e(label)}"><span aria-hidden="true">{number}</span><span class="hc-sr">{_e(label)}</span></li>')
    state = "full" if covered == length else ("some" if covered else "none")
    count = "every day covered" if covered == length else f"{covered} of {length} days"
    heads = "".join(f'<span>{day[:1]}</span>' for day in WEEKDAYS)
    return (f'<section class="hc-month hc-month--{state}" aria-labelledby="hc-m{month}">'
            f'<header class="hc-month__head"><h3 id="hc-m{month}">{name}</h3><p>{_e(count)}</p></header>'
            f'<div class="hc-month__weekdays" aria-hidden="true">{heads}</div>'
            f'<ol class="hc-month__days" aria-label="{_e(name)} {hc.YEAR}">{"".join(cells)}</ol></section>')


def _strip_html(cal: hc.Calendar) -> str:
    """Twelve small bars, one per month, for the hero."""
    bars = []
    for index, count in enumerate(cal.month_counts()):
        length = calendar_lib.monthrange(hc.YEAR, index + 1)[1]
        step = int(round(count * 20 / length)) * 5 if count else 0
        bars.append(f'<li><span class="hc-strip__bar"><span class="hc-strip__fill hc-fill--{step}"></span></span>'
                    f'<span class="hc-strip__label">{date(hc.YEAR, index + 1, 1):%b}</span></li>')
    return f'<ol class="hc-strip" aria-hidden="true">{"".join(bars)}</ol>'


def _status_line(cal: hc.Calendar) -> str:
    if cal.through:
        return f"Hosting is paid for straight through {hc.short_date(cal.through)}, {hc.YEAR}."
    if cal.covered:
        return "January 1 is still open. Whoever covers it starts the year."
    return "Nothing is covered yet. The first coffee pays for January 1."


def _stats_html(cal: hc.Calendar) -> str:
    coffee = hc.coffee_words(cal.cost)
    return ('<dl class="hc-stats">'
            f'<div><dt>Days covered</dt><dd><strong>{cal.covered}</strong> of {hc.DAYS_IN_YEAR}</dd></div>'
            f'<div><dt>The whole year</dt><dd><strong>{_e(_money(cal.year_cost))}</strong></dd></div>'
            f'<div><dt>One $3 coffee</dt><dd><strong>{_e(coffee)}</strong></dd></div>'
            '</dl>')


# ---------------------------------------------------------------- the member's panel

def _share_url(day: date) -> str:
    return f"{SITE}{hc.PATH}#d-{day.isoformat()}"


def _member_html(db: Session, user, notice: str, picked_day: Optional[date]) -> str:
    login = f'/?next={quote(hc.PATH, safe="")}#login'
    notice_html = f'<p class="hc-notice" role="status">{_e(notice)}</p>' if notice else ""
    if user is None:
        return ('<section class="hc-panel hc-yours" id="yours" aria-labelledby="hc-yours">'
                f'<h2 id="hc-yours">Put your name on a day</h2>{notice_html}'
                '<p>Supported already? <a href="' + _e(login) + '">Log in</a> to see your days and choose where they go. '
                'Pick a birthday, the day a game you\'re waiting for comes out, or any day you like.</p></section>')
    view = hc.member_view(db, user.id)
    earned, picked, free = view["earned"], view["picked"], view["free"]
    if earned <= 0:
        supporter = supporters.get_supporter(db, user.id)
        before = (" Support from before December went to 2026's bills, so it isn't on this calendar."
                  if supporter is not None else "")
        return ('<section class="hc-panel hc-yours" id="yours" aria-labelledby="hc-yours">'
                f'<h2 id="hc-yours">Put your name on a day</h2>{notice_html}'
                f'<p>Every coffee buys {_e(hc.coffee_words())} of hosting, and once it\'s linked to your account you can '
                f'choose which days are yours.{_e(before)}</p>'
                '<p class="hc-muted">Pay on Ko-fi with the same email as your OmniTrackr account and it links by itself. '
                'Otherwise put your supporter code from <a href="/#supporter">Account → Supporter</a> in the Ko-fi message.</p>'
                f'<p class="hc-actions">{_kofi_button("Buy a $3 coffee ↗")}</p></section>')
    days_word = "day" if earned == 1 else "days"
    lines = []
    for day in sorted(picked):
        lines.append(
            f'<li><a href="#d-{day.isoformat()}">{_e(hc.long_date(day))}</a>'
            f'<form method="post" action="{hc.PATH}/unpick"><input type="hidden" name="day" value="{day.isoformat()}">'
            '<button type="submit" class="hc-link-button">Take back</button></form></li>')
    picked_html = f'<ul class="hc-picks">{"".join(lines)}</ul>' if lines else ""
    if free:
        rest = ("It fills in from the front" if free == 1 else "They fill in from the front")
        status = (f"You've placed {len(picked)} of your {earned} {days_word}." if picked else
                  f"Your support covers {earned} {days_word} of {hc.YEAR}.")
        free_line = (f"{status} {free} {'is' if free == 1 else 'are'} still free to place. {rest} "
                     "of the calendar until you pick.")
        form = (f'<form class="hc-pick" method="post" action="{hc.PATH}/pick" data-hc-pick>'
                '<label for="hc-day">Pick a day</label>'
                f'<input id="hc-day" name="day" type="date" min="{hc.FIRST_DAY.isoformat()}" max="{hc.LAST_DAY.isoformat()}" required>'
                '<button type="submit" class="button">Put my name on it</button></form>'
                '<p class="hc-muted">Or press an open day on the calendar below.</p>'
                if hc.picks_open() else "")
    else:
        free_line = f"All {earned} of your {days_word} are placed. Take one back to move it."
        form = ""
    share = ""
    if picked_day is not None and picked_day in picked:
        url = _share_url(picked_day)
        share = ('<div class="hc-share">'
                 f'<p>Your day is {_e(hc.long_date(picked_day))}. Here\'s a link straight to it:</p>'
                 f'<p class="hc-share__row"><code>{_e(url)}</code>'
                 f'<button type="button" class="button button--ghost" data-hc-copy="{_e(url)}">Copy link</button>'
                 f'<button type="button" class="button button--ghost" data-hc-share="{_e(url)}" '
                 f'data-hc-share-text="{_e(f"I covered OmniTrackr hosting on {hc.short_date(picked_day)}, {hc.YEAR}.")}" hidden>Share</button>'
                 '<span class="hc-share__status" role="status" aria-live="polite"></span></p></div>')
    return ('<section class="hc-panel hc-yours hc-yours--member" id="yours" aria-labelledby="hc-yours">'
            f'<h2 id="hc-yours">Your days</h2>{notice_html}{share}<p>{_e(free_line)}</p>{picked_html}{form}'
            '<p class="hc-muted">Your username shows on your days if you\'re on the supporter wall '
            '(<a href="/#supporter">Account → Supporter</a>). If not, they show your supporter number.</p></section>')


# ---------------------------------------------------------------- the page

FAQ = (
    ("Is this really what hosting costs?",
     "Yes. The numbers come from the same list as \"Where the money goes\" on the supporters page: the web server, "
     "the database, email and title data. One day is the yearly total split over 365."),
    ("What counts toward the calendar?",
     "Every Ko-fi payment from December 1, 2026 to the end of 2027: one-time coffees, monthly memberships and gifts. "
     "Everything before December went to 2026's bills."),
    ("Do I have to pick a day?",
     "No. Days nobody picks fill in from January 1 onward, in the order the money came in. Picking only moves your "
     "days to where you want them."),
    ("I support monthly. How does that work?",
     "Each month's payment adds its days to your total, and you can place them whenever you like."),
    ("What about gifts?",
     "A gift pays for hosting like any other coffee. Those days fill in from the front and show as a supporter's. "
     "The person who opens the gift gets the perks."),
    ("What happens if the whole year gets covered?",
     "Then 2027 is paid for, and anything past that pays for the time to build new things."),
)


def page_html(db: Session, user, notice: str = "", picked_day: Optional[date] = None) -> str:
    cal = hc.build(db)
    today = hc._now().date()
    mine = set(hc.member_view(db, user.id)["picked"]) if user is not None and cal.cost else set()
    founding = supporters.founding_deadline()
    founding_html = (f'<p class="hc-founding"><span aria-hidden="true">★</span> Support before 2027 and you\'re also '
                     f'a founding supporter for good. {_e(founding)}</p>' if founding else "")
    if not cal.cost:
        body = ('<section class="hc-panel"><p>The hosting numbers aren\'t set up yet, so there\'s no calendar to show. '
                'The <a href="/supporters">supporters page</a> has everything else.</p></section>')
        stats = ""
        strip = ""
    else:
        months = "".join(_month_html(cal, month, today, mine) for month in range(1, 13))
        body = (_member_html(db, user, notice, picked_day)
                + '<section class="hc-year" aria-labelledby="hc-year-title">'
                f'<div class="hc-year__head"><h2 id="hc-year-title">{hc.YEAR}, day by day</h2>'
                '<ul class="hc-legend" aria-label="What the colors mean">'
                '<li><span class="hc-key hc-key--covered"></span>Covered</li>'
                '<li><span class="hc-key hc-key--picked"></span>Picked by a supporter</li>'
                + ('<li><span class="hc-key hc-key--mine"></span>Yours</li>' if mine else "")
                + '<li><span class="hc-key"></span>Still open</li></ul></div>'
                f'<div class="hc-months" data-hc-months>{months}</div></section>')
        stats = _stats_html(cal)
        strip = _strip_html(cal)
    faq = "".join(f'<details class="hc-faq__item"><summary>{_e(q)}</summary><p>{_e(a)}</p></details>' for q, a in FAQ)
    costs = ""
    if cal.cost:
        items = supporters.monthly_costs()
        rows = "".join(f'<li><span>{_e(item["label"])}</span><strong>{_e(_money(item["amount"] * 12))}</strong></li>'
                       for item in items)
        total = (f'<li class="hc-bill__total"><span>The year</span><strong>{_e(_money(cal.year_cost))}</strong></li>'
                 if rows else "")
        costs = ('<section class="hc-panel hc-money" aria-labelledby="hc-money"><h2 id="hc-money">Where the money goes</h2>'
                 f'<p>The {hc.YEAR} bill, line by line, at this month\'s prices.</p>'
                 f'<ul class="hc-bill">{rows}{total}</ul></section>' if rows else "")
    year_words = _money(cal.year_cost) if cal.year_cost else "the hosting bill"
    lead = (f"Running OmniTrackr for a year costs about {_e(year_words)}. This page is that bill drawn as "
            f"{hc.DAYS_IN_YEAR} days. Every coffee on Ko-fi fills in days from January 1, and supporters can put "
            "their name on the day they want.")
    return (
        '<article class="hc" data-hc-page>'
        '<header class="hc-hero"><div class="hc-hero__copy">'
        f'<p class="eyebrow">Keep OmniTrackr free in {hc.YEAR}</p>'
        f'<h1>The {hc.YEAR} hosting calendar</h1>'
        f'<p class="hc-lead">{lead}</p>'
        f'{founding_html}'
        f'<p class="hc-actions">{_kofi_button()}<a class="button button--ghost" href="#yours">Pick your day</a></p></div>'
        '<aside class="hc-hero__meter" aria-label="How much of the year is covered">'
        f'<p class="hc-hero__status">{_e(_status_line(cal)) if cal.cost else ""}</p>{stats}{strip}'
        '<p class="hc-muted">Nothing is locked behind support. Every tracking feature stays free either way.</p></aside>'
        '</header>'
        f'{body}'
        '<section class="hc-panel hc-how" aria-labelledby="hc-how"><h2 id="hc-how">How it works</h2><ol class="hc-steps">'
        f'<li><h3>Send a coffee</h3><p>A $3 coffee on Ko-fi covers {_e(hc.coffee_words() or "part of a day")} of '
        'hosting and turns on every supporter perk for 30 days. Monthly memberships add days each month.</p></li>'
        '<li><h3>It finds your account</h3><p>Use the same email as on OmniTrackr and the payment links by itself, '
        'usually within a minute.</p></li>'
        '<li><h3>Pick your day</h3><p>Come back here and choose where your days go. Your username, or your supporter '
        'number, goes on them for the rest of the year.</p></li></ol>'
        f'<p class="hc-actions">{_kofi_button("Buy a $3 coffee ↗")}<a class="button button--ghost" href="/supporters">'
        'See the supporter perks</a><a class="button button--ghost" href="/supporters/gift">Give one as a gift</a></p></section>'
        f'{costs}'
        f'<section class="hc-panel hc-faq" aria-labelledby="hc-faq"><h2 id="hc-faq">Questions</h2>{faq}</section>'
        '</article>')


def _private(response: Response) -> Response:
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


@router.get(hc.PATH, include_in_schema=False)
def calendar_page(request: Request, done: str = Query("", max_length=16), day: str = Query("", max_length=10),
                  user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    from .discover import page
    if _person(request):
        support_asks.count("calendar_seen")
    notice = NOTICES.get(done, "")
    picked_day = hc.parse_day(day) if done == "picked" else None
    content = page_html(db, user, notice=notice, picked_day=picked_day)
    title = f"The {hc.YEAR} hosting calendar"
    description = (f"OmniTrackr's {hc.YEAR} hosting bill drawn as {hc.DAYS_IN_YEAR} days. Every Ko-fi coffee fills in "
                   "days, and supporters can put their name on the day they want.")
    return _private(page(title, description, hc.PATH, content, indexable=False, head=_head(), member=user is not None))


def _back(code: str, day: Optional[date] = None) -> RedirectResponse:
    query = f"?done={code}"
    anchor = "#yours"
    if day is not None and code == "picked":
        query += f"&day={day.isoformat()}"
    return RedirectResponse(f"{hc.PATH}{query}{anchor}", status_code=303)


@router.post(hc.PATH + "/pick", include_in_schema=False)
def pick_day(request: Request, day: str = Form("", max_length=20), user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    if user is None:
        return RedirectResponse(f'/?next={quote(hc.PATH, safe="")}#login', status_code=303)
    value = hc.parse_day(day)
    if value is None:
        return _back("bad")
    try:
        hc.pick(db, user, value)
    except hc.PickError as error:
        return _back(error.code)
    support_asks.count("calendar_pick")
    return _back("picked", value)


@router.post(hc.PATH + "/unpick", include_in_schema=False)
def unpick_day(request: Request, day: str = Form("", max_length=20), user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    if user is None:
        return RedirectResponse(f'/?next={quote(hc.PATH, safe="")}#login', status_code=303)
    value = hc.parse_day(day)
    if value is None:
        return _back("bad")
    try:
        hc.unpick(db, user, value)
    except hc.PickError as error:
        return _back(error.code)
    return _back("moved")
