"""Ko-fi supporter tier: the Ko-fi webhook, the member's supporter settings, and admin linking."""
from __future__ import annotations

from html import escape
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import email as email_utils, gift_memberships, models, public_profiles, support_asks, supporters
from ..admin_access import is_site_admin
from ..csp import strict_html_response
from ..dependencies import get_current_user, get_db
from ..site_chrome import message_page

router = APIRouter(tags=["supporters"])


def _e(value) -> str:
    return escape(str(value), quote=True)


# ---------------------------------------------------------------- /supporters page sections

def _money(value: float) -> str:
    return f"${value:,.0f}" if float(value).is_integer() else f"${value:,.2f}"


def _calendar_html(db: Session) -> str:
    """Dec 2026 to the end of 2027: the hosting calendar's summary takes the monthly meter's place. Both count the
    same payments, and "December's hosting 0%" next to a calendar for 2027 would say two things about one coffee."""
    from .. import hosting_calendar as hc
    if hc._now() >= hc.COUNT_UNTIL or not hc.day_cost():
        return ""
    cal = hc.build(db)
    from .hosting_calendar import _status_line, _strip_html
    return ('<section class="support-goal support-goal--calendar" aria-labelledby="goal-heading">'
            f'<div class="support-goal__head"><h2 id="goal-heading">{hc.YEAR} hosting</h2>'
            f'<p><strong>{cal.covered}</strong> of {hc.DAYS_IN_YEAR} days covered</p></div>'
            f'{_strip_html(cal)}'
            f'<p class="support-goal__start">{_e(_status_line(cal))}</p>'
            f'<p class="hc-goal-link"><a href="{hc.PATH}">Open the {hc.YEAR} calendar</a> and pick the day '
            'your coffee covers.</p></section>')


def _goal_html(db: Session) -> str:
    calendar = _calendar_html(db)
    if calendar:
        return calendar
    progress = supporters.goal_progress(db)
    if progress is None:
        return ""
    percent = progress["percent"]
    goal = _money(progress["goal"])
    costs = sum(item["amount"] for item in supporters.monthly_costs())
    # "Past the goal goes into features" is only true when the goal covers the bills listed further down.
    past = " Anything past the goal goes into new features." if costs <= progress["goal"] else ""
    if percent < 5:
        # An empty bar at 0% reads as "nobody pays". Say what the goal is and that the first coffee starts it.
        return (
            '<section class="support-goal support-goal--start" aria-labelledby="goal-heading">'
            f'<div class="support-goal__head"><h2 id="goal-heading">{_e(progress["month"])}\'s hosting</h2>'
            f'<p><strong>{_e(goal)}</strong> goal</p></div>'
            '<p class="support-goal__start">Nothing in yet this month. The first $3 coffee starts the meter.</p>'
            f'<p class="support-goal__note">Servers, the database, email and title data.{past}</p>'
            '</section>'
        )
    return (
        '<section class="support-goal" aria-labelledby="goal-heading">'
        f'<div class="support-goal__head"><h2 id="goal-heading">{_e(progress["month"])}\'s hosting</h2>'
        f'<p><strong>{percent}%</strong> of {_e(goal)} covered</p></div>'
        f'<div class="support-goal__bar" role="progressbar" aria-label="Hosting covered this month" aria-valuemin="0" '
        f'aria-valuemax="100" aria-valuenow="{percent}"><span class="support-goal__fill support-goal__fill--{percent // 5 * 5}"></span></div>'
        f'<p class="support-goal__note">Servers, the database, email and title data.{past}</p>'
        '</section>'
    )


# Without KOFI_MONTHLY_COSTS the page still says where the money goes, just without numbers.
COST_PLACES = (
    ("The web server", "Runs the site, the app and every page you open, all day."),
    ("The database", "Holds every library, review, list and diary entry."),
    ("Email", "Verification, password resets, release alerts and the weekly digest."),
    ("The domain", "omnitrackr.xyz, renewed every year."),
)


def _costs_html() -> str:
    costs = supporters.monthly_costs()
    if not costs:
        rows = "".join(f'<li><strong>{_e(name)}</strong><span>{_e(note)}</span></li>' for name, note in COST_PLACES)
        return f'<ul class="support-costs support-costs--plain">{rows}</ul>'
    total = sum(item["amount"] for item in costs)
    rows = "".join(
        f'<li><strong>{_e(item["label"])}</strong><span class="support-costs__amount">{_e(_money(item["amount"]))}</span>'
        f'<span class="support-costs__bar" aria-hidden="true"><span class="support-costs__fill support-costs__fill--{_share(item["amount"], total)}"></span></span></li>'
        for item in costs)
    return (f'<ul class="support-costs">{rows}</ul>'
            f'<p class="support-costs__total">About <strong>{_e(_money(total))}</strong> a month in all. '
            f'That\'s {_e(_coffees(total))} on Ko-fi.</p>')


def _share(amount: float, total: float) -> int:
    """The item's share of the total, rounded to a 5% step for a CSS class (no inline styles under the CSP)."""
    if total <= 0:
        return 0
    return max(5, min(100, int(round(amount * 20 / total)) * 5)) if amount > 0 else 0


def _coffees(total: float) -> str:
    count = max(1, int(-(-total // 3)))  # $3 coffees, rounded up
    return "one $3 coffee" if count == 1 else f"{count} $3 coffees"


# ---------------------------------------------------------------- "Try it on"

TRY_NAMES = {
    "filmstrip": "Film strip", "film": "Film reel", "gilded": "Gilded",
}


def _try_group(kind: str, legend: str, options, start: str, tags: dict) -> str:
    buttons = []
    for value in options:
        label = TRY_NAMES.get(value, value.replace("_", " ").capitalize())
        tag = tags.get(value)
        extra = f' <small>{_e(tag)}</small>' if tag else ""
        swatch = (f'<span class="support-try__dot support-try__dot--{_e(value)}" aria-hidden="true"></span>'
                  if kind in ("accent", "theme") else "")
        buttons.append(f'<button type="button" class="support-try__chip" data-try="{_e(kind)}" data-value="{_e(value)}" '
                       f'aria-pressed="{"true" if value == start else "false"}">{swatch}{_e(label)}{extra}</button>')
    return (f'<fieldset class="support-try__group"><legend>{_e(legend)}</legend>'
            f'<div class="support-try__chips">{"".join(buttons)}</div></fieldset>')


def _try_controls_html() -> str:
    gold = {"gold": "Gold"}
    members = {name: "Members" for name in supporters.MEMBER_BANNERS + supporters.MEMBER_FRAMES + supporters.MEMBER_THEMES}
    return "".join((
        _try_group("theme", "App theme", ("default",) + supporters.ALL_THEMES, "default", {**members, "gilded": "Gold"}),
        _try_group("accent", "Profile color", supporters.ACCENTS, "violet", gold),
        _try_group("banner", "Banner", ("none",) + supporters.ALL_BANNERS, "aurora", members),
        _try_group("frame", "Avatar frame", ("none",) + supporters.ALL_FRAMES, "halo", members),
    ))


def _try_badge_html(db: Session) -> str:
    """The badge on the try-on profile: the one the next supporter would get, number and all."""
    following = supporters.next_number(db)
    if supporters.founding_open():
        return f'<span class="support-sample support-try__badge" data-try-badge>★ Founding supporter #{following}</span>'
    return f'<span class="support-sample support-try__badge" data-try-badge>♥ Supporter #{following}</span>'


def _try_keep_html() -> str:
    """Under the try-on: what the look needs and one button to get it. supporters-page.js keeps the words
    in step with the picks, saves the look for signed-in members and shows their code after the press."""
    founding = "1" if supporters.founding_open() else "0"
    return (
        f'<div class="support-try__keep" data-try-keep data-founding="{founding}" '
        f'data-kofi-url="{_e(supporters.KOFI_URL)}" data-tiers-url="{_e(supporters.tiers_url())}">'
        '<p class="support-try__summary" data-try-summary aria-live="polite"></p>'
        '<p class="support-try__need" data-try-need hidden></p>'
        '<p class="support-try__go"><a class="site-btn site-btn--primary" data-kofi data-kofi-place="try" data-try-go '
        f'href="{_e(supporters.KOFI_URL)}" target="_blank" rel="noopener noreferrer">Keep this look: buy a $3 coffee ↗</a></p>'
        '<p class="support-try__hint" data-try-hint>Your picks stay on this device. <a href="/">Log in</a> here before you '
        'pay and they move to your account, so they go on by themselves when your perks switch on.</p>'
        '<div class="support-try__after" data-try-after role="status" hidden></div>'
        '</div>'
    )


# What each Ko-fi tier adds, on top of every supporter perk. Lower tiers' extras carry up.
TIER_EXTRAS = {
    "popcorn": ("A Popcorn member tag beside your badge", "Two member app themes: Midnight and Matinee",
                "Member frames and banners: neon and orbit frames, neon, marquee and comic banners"),
    "season_pass": ("Everything in Popcorn", "Your banner and frame can move: a sheen, a turning halo, a flickering neon"),
    "directors_cut": ("Everything in Season Pass", "Gold for your profile from the first month",
                      "Your name in the Director's Cut credits at the top of the wall"),
}


def _coffee_card() -> str:
    """The one-time option, beside the memberships, so a first-time supporter sees the small step too."""
    founding = "<li>Founding supporter for good if it's before 2027</li>" if supporters.founding_open() else ""
    return ('<article class="support-tier support-tier--coffee">'
            '<p class="support-tier__price"><strong>$3</strong> once</p>'
            '<h3>A coffee</h3>'
            f'<ul><li>Every supporter perk for 30 days</li>{founding}'
            '<li>Give more if you like, and send another whenever you want</li></ul>'
            f'<a class="site-btn site-btn--ghost" data-kofi data-kofi-place="coffee" href="{_e(supporters.KOFI_URL)}" '
            'target="_blank" rel="noopener noreferrer">Buy a coffee ↗</a>'
            '</article>')


def _tiers_html() -> str:
    url = supporters.tiers_url()
    cards = [_coffee_card()]
    for tier in supporters.TIERS:
        extras = "".join(f"<li>{_e(line)}</li>" for line in TIER_EXTRAS.get(tier["slug"], ()))
        cards.append(
            f'<article class="support-tier support-tier--{_e(tier["slug"])}">'
            f'<p class="support-tier__price"><strong>{_e(_money(tier["price"]))}</strong> a month</p>'
            f'<h3>{_e(tier["name"])}</h3>'
            f'<ul>{extras}</ul>'
            f'<a class="site-btn site-btn--{"primary" if tier["rank"] == 2 else "ghost"}" data-kofi '
            f'data-kofi-place="{_e(tier["slug"])}" href="{_e(url)}" '
            f'target="_blank" rel="noopener noreferrer">Join {_e(tier["name"])} ↗</a>'
            '</article>')
    return f'<div class="support-tiers">{"".join(cards)}</div>'


def _wall_entry(entry: dict) -> str:
    classes = ["support-wall__name"]
    if entry["accent"]:
        classes.append(f"support-wall__name--{entry['accent']}")
    if not entry["active"]:
        classes.append("support-wall__name--past")
    mark = "★" if entry["founding"] else "♥"
    since = entry["since"]
    title = ("Founding supporter" if entry["founding"] else "Supporter") + (f" since {since:%B} {since.year}" if since else "")
    if entry.get("tier"):
        title += f' · {entry["tier"]} member'
    if not entry["active"]:
        title += " (past)"
    number = supporters.number_text(entry.get("number"))
    if number:
        title += f" · supporter {number}"
    name = f'<span class="support-wall__mark" aria-hidden="true">{mark}</span>{_e(entry["name"])}'
    if number:
        name += f' <small class="support-wall__number">{_e(number)}</small>'
    if entry["path"]:
        return f'<li><a class="{" ".join(classes)}" href="{_e(entry["path"])}" title="{_e(title)}">{name}</a></li>'
    return f'<li><span class="{" ".join(classes)}" title="{_e(title)}">{name}</span></li>'


def _wall_html(db: Session) -> str:
    entries = supporters.wall(db)
    if not entries:
        founding = ", and the first few will be founding supporters" if supporters.founding_open() else ""
        return ('<p class="support-wall__empty">No names here yet. Supporters can add theirs from '
                f'<a href="/#supporter">Account → Supporter</a>{founding}.</p>')
    credits = [entry for entry in entries if entry.get("credits")]
    rest = [entry for entry in entries if not entry.get("credits")]
    html = ""
    if credits:
        names = "".join(_wall_entry(entry) for entry in credits)
        html += ('<div class="support-credits"><p class="support-credits__title">Director\'s Cut</p>'
                 f'<ul class="support-wall__list support-credits__list">{names}</ul></div>')
    if rest:
        html += f'<ul class="support-wall__list">{"".join(_wall_entry(entry) for entry in rest)}</ul>'
    return html


def _count_html(db: Session) -> str:
    count = supporters.active_count(db)
    following = supporters.next_number(db)
    if following == 1:
        # Nobody yet. Said plainly, it's an opening rather than a ghost town.
        return ('<p class="support-hero__count">Nobody has supported OmniTrackr yet. Whoever goes first is '
                '<strong>supporter #1</strong>, and the number stays on their badge.</p>')
    if count < 3:  # a tiny count reads as a ghost town; the next number says the same thing better
        return f'<p class="support-hero__count">The next supporter will be <strong>#{following}</strong>.</p>'
    return (f'<p class="support-hero__count"><strong>{count}</strong> members support OmniTrackr right now. '
            f'The next one will be #{following}.</p>')


def _founding_html() -> str:
    line = supporters.founding_deadline()
    if not line:
        return ""
    return f'<p class="support-hero__founding"><span aria-hidden="true">★</span> {_e(line)}</p>'


def _number_perk_html(db: Session) -> str:
    following = supporters.next_number(db)
    mark, label = ("★", "Founding supporter") if supporters.founding_open() else ("♥", "Supporter")
    gold = " support-sample--gold" if supporters.founding_open() else ""
    open_now = "Nobody has it yet, so #1 is still open." if following == 1 else f"The next one is #{following}."
    return ('<article class="support-perk support-perk--new support-perk--number">'
            f'<p class="support-perk__preview"><span class="support-sample{gold}">{mark} {label} #{following}</span></p>'
            '<h3>Your supporter number</h3>'
            '<p>Supporters are numbered in the order they first supported, and the number goes on your badge, '
            f'your profile card and the wall. It never changes, even if you take a break. {_e(open_now)}</p>'
            '</article>')


def _coffee_html() -> str:
    return f'<p class="support-hero__coffee">{_e(support_asks.coffee_line())}</p>'


def _recent_html() -> str:
    """The newest feature entries from the changelog, so visitors can see the work support pays for."""
    entries = support_asks.recent_work()
    if not entries:
        return ""
    rows = "".join(
        f'<li><a href="/changelog#{_e(anchor)}"><span class="support-recent__date">{_e(date)}</span>'
        f'<span class="support-recent__title">{_e(title)}</span></a></li>'
        for anchor, date, title in entries)
    return (f'<ol class="support-recent">{rows}</ol>'
            '<p class="support-recent__more"><a href="/changelog">Read the whole changelog</a></p>')


def page_sections(db: Session) -> dict:
    """Live parts of /supporters: the hosting goal, the supporter count, the ways to support, recent work and the wall.
    All text is escaped."""
    return {"<!--SUPPORTERS_GOAL-->": _goal_html(db), "<!--SUPPORTERS_COUNT-->": _count_html(db),
            "<!--SUPPORTERS_COSTS-->": _costs_html(), "<!--SUPPORTERS_TRY-->": _try_controls_html(),
            "<!--SUPPORTERS_TIERS-->": _tiers_html(), "<!--SUPPORTERS_WALL-->": _wall_html(db),
            "<!--SUPPORTERS_COFFEE-->": _coffee_html(), "<!--SUPPORTERS_RECENT-->": _recent_html(),
            "<!--SUPPORTERS_FOUNDING-->": _founding_html(), "<!--SUPPORTERS_NUMBER-->": _number_perk_html(db),
            "<!--SUPPORTERS_GIFT_FOUNDING-->": _gift_founding_html(), "<!--SUPPORTERS_TRY_BADGE-->": _try_badge_html(db),
            "<!--SUPPORTERS_TRY_KEEP-->": _try_keep_html()}


def _gift_founding_html() -> str:
    if not supporters.founding_open():
        return ""
    return " Gifts bought before 2027 make a founding supporter, even if they're opened in January."


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


@router.post("/api/kofi/webhook", include_in_schema=False)
async def kofi_webhook(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Ko-fi posts form data with one field, ``data``, holding the payment as JSON."""
    try:
        form = await request.form()
        raw = form.get("data")
    except Exception:
        raw = None
    try:
        result = supporters.handle_webhook(db, supporters.parse_payload(raw if isinstance(raw, str) else None))
    except supporters.WebhookError as error:
        raise HTTPException(status_code=error.status, detail=error.detail)
    gift_id, email = result.pop("_gift_id", None), result.pop("_email", None)
    if gift_id and email and supporters.looks_like_email(email):
        gift = db.get(models.GiftMembership, gift_id)
        if gift is not None:
            # The gift's links go to the address that paid, the only one Ko-fi tells us about.
            background.add_task(gift_memberships.send_links, email, [gift_memberships.email_item(gift)])
    return result


class SupporterSettingsUpdate(BaseModel):
    show_badge: Optional[bool] = None
    on_wall: Optional[bool] = None
    accent: Optional[str] = Field(None, max_length=16)
    banner: Optional[str] = Field(None, max_length=24)
    banner_motion: Optional[bool] = None
    app_theme: Optional[str] = Field(None, max_length=24)
    frame: Optional[str] = Field(None, max_length=24)


@router.get("/api/supporter")
def supporter_status(response: Response, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _no_store(response)
    supporters.link_pending_by_email(db, user)
    return supporters.status_payload(db, user)


@router.put("/api/supporter")
def update_supporter(
    payload: SupporterSettingsUpdate,
    request: Request,
    response: Response,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _no_store(response)
    try:
        supporters.save_settings(db, user, payload.model_dump(exclude_unset=True))
    except PermissionError as error:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(error))
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(error))
    return supporters.status_payload(db, user)


# ---------------------------------------------------------------- site owner

def _require_admin(user: models.User) -> None:
    if not is_site_admin(user):
        raise HTTPException(status_code=403, detail="Only the site owner can manage Ko-fi payments")


class LinkPayment(BaseModel):
    message_id: str = Field(..., min_length=1, max_length=80)
    username: str = Field(..., min_length=1, max_length=254)


class SetAsidePayment(BaseModel):
    message_id: str = Field(..., min_length=1, max_length=80)
    set_aside: bool = True


def _member_json(member: models.User) -> dict:
    return {"username": member.username, "verified": bool(member.is_verified)}


@router.get("/api/supporters/unmatched")
def unmatched(response: Response, email: str = Query("", max_length=254), user: models.User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    """Ko-fi payments that could not be tied to a member automatically. ``email`` narrows them to one payer."""
    _no_store(response)
    _require_admin(user)
    email = email.strip()
    if email and not supporters.looks_like_email(email):
        raise HTTPException(status_code=422, detail="Type a whole email address, like name@example.com")
    result = {"payments": supporters.unmatched_payments(db, email=email or None), "waiting": supporters.waiting_count(db),
              "tests": supporters.test_count(db)}
    if email:
        result["members"] = [_member_json(member) for member in supporters.members_with_email(db, email)]
    return result


def _find_member(db: Session, who: str) -> Optional[models.User]:
    """A member by username (an @ in front is fine) or by email."""
    who = who.strip()
    if supporters.looks_like_email(who):
        exact = db.query(models.User).filter(func.lower(models.User.email) == who.lower()).limit(2).all()
        if len(exact) == 1:
            return exact[0]
        same_inbox = supporters.members_with_email(db, who)
        return same_inbox[0] if len(same_inbox) == 1 else None
    return db.query(models.User).filter(models.User.username == who.lstrip("@")).first()


@router.post("/api/supporters/link")
def link(payload: LinkPayment, response: Response, user: models.User = Depends(get_current_user),
         db: Session = Depends(get_db)):
    _no_store(response)
    _require_admin(user)
    member = _find_member(db, payload.username)
    if member is None:
        raise HTTPException(status_code=404, detail="No member with that username or email")
    try:
        supporters.link_payment(db, payload.message_id, member)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error))
    return {"linked": True, "username": member.username, "profile": public_profiles.profile_path(member)}


@router.post("/api/supporters/set-aside")
def set_aside(payload: SetAsidePayment, response: Response, user: models.User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    """Take a payment off the "to link" list (a refund or a duplicate), or put it back."""
    _no_store(response)
    _require_admin(user)
    try:
        supporters.set_aside(db, payload.message_id, payload.set_aside)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error))
    return {"set_aside": payload.set_aside}


# ---------------------------------------------------------------- "I donated but don't see my badge"

class ClaimPayment(BaseModel):
    value: str = Field(..., min_length=3, max_length=254)


CLAIM_EMAIL_SENT = ("If a Ko-fi payment from that address is waiting, we've emailed it a link. Open it to switch your "
                    "perks on. Nothing after a few minutes? Check spam, or try the transaction ID from your Ko-fi receipt.")


async def _send_claim(email: str, username: str, token: str) -> None:
    try:
        await email_utils.send_kofi_claim_email(email, username, f"{email_utils.APP_URL}/supporter/claim?token={token}")
    except Exception:  # the member sees the same reply either way
        print("Failed to send Ko-fi claim email.")


@router.post("/api/supporter/claim")
def claim(payload: ClaimPayment, request: Request, background: BackgroundTasks, response: Response,
          user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Find a Ko-fi payment that didn't link: by the Ko-fi email (confirmed by email) or by transaction ID."""
    _no_store(response)
    value = payload.value.strip()
    if supporters.looks_like_email(value):
        result = supporters.claim_by_email(db, user, value)
        if "linked" in result:
            if result["linked"]:
                return {"status": "linked", "message": "Found it. Your supporter perks are on. Thank you!",
                        "supporter": supporters.status_payload(db, user)}
            return {"status": "none", "message": "Nothing from your OmniTrackr email is waiting. If you used another "
                    "email on Ko-fi, type that one, or the transaction ID from your Ko-fi receipt."}
        if result["send"]:
            background.add_task(_send_claim, value, user.username, supporters.claim_token(user.id, value))
        return {"status": "email_sent", "message": CLAIM_EMAIL_SENT}
    if not supporters.claim_by_transaction(db, user, value):
        raise HTTPException(status_code=404, detail="We couldn't find a waiting payment with that transaction ID. "
                            "Ko-fi can take a minute to tell us about a new payment, and payments from before Oct 30 "
                            "can only be found by email.")
    return {"status": "claimed", "message": "Found it. The site owner confirms transaction-ID claims by hand, "
            "usually within a day, and your perks switch on then."}


def _claim_page(heading: str, message: str, token: str = "", confirm: bool = False):
    # On the confirm step the button below is the only call to action.
    actions = () if confirm else (("Open my supporter settings", "/#supporter"), ("See supporter perks", "/supporters"))
    page = message_page("Ko-fi support", heading, message, eyebrow="Ko-fi support", actions=actions)
    if confirm:
        # A button, so a mail app scanning the link can't confirm on someone's behalf.
        form = (f'<form method="post" action="/supporter/claim?token={escape(token, quote=True)}" class="site-message__actions">'
                '<button class="site-btn site-btn--primary" type="submit">Yes, link my Ko-fi payment</button></form>')
        page = page.replace('<div class="site-message__actions">', form + '<div class="site-message__actions">', 1)
    response = strict_html_response(page)
    _no_store(response)
    return response


EXPIRED = ("This link has expired", "Links work for 3 days. Ask for a new one from Account → Supporter → "
           "\u201cI donated but don't see my badge\u201d.")


@router.get("/supporter/claim", include_in_schema=False)
def claim_confirm_page(request: Request, token: str = Query("", max_length=400), db: Session = Depends(get_db)):
    data = supporters.read_claim_token(token)
    member = db.get(models.User, data["u"]) if data else None
    if member is None or not member.is_active:
        return _claim_page(*EXPIRED)
    return _claim_page("Link this Ko-fi payment?",
                       f"Your Ko-fi payment will be linked to the OmniTrackr account @{member.username}, and its "
                       "supporter perks switch on right away.", token=token, confirm=True)


@router.post("/supporter/claim", include_in_schema=False)
def claim_confirm(request: Request, token: str = Query("", max_length=400), db: Session = Depends(get_db)):
    result = supporters.confirm_claim(db, token)
    if result is None:
        return _claim_page(*EXPIRED)
    member, linked = result
    if not linked:
        return _claim_page("Already linked", f"There's nothing left to link for this email. If @{member.username} "
                           "still doesn't show the supporter badge, write to us from the Contact page.")
    return _claim_page("Thank you!", f"Your Ko-fi support is linked to @{member.username} and the supporter perks are on. "
                       "Pick a profile accent and banner in Account → Supporter.")
