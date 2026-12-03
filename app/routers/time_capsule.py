"""Time capsules (/time-capsule): a letter to your future self, sealed until the day you pick."""
from __future__ import annotations

import hashlib
import json
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from html import escape
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import funnel, models, time_capsule as tc
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..integer_bounds import PositiveDatabaseId
from .discover import page

router = APIRouter(tags=["time-capsule"])
CSS_VERSION = "20261203-capsule-1"
JS_VERSION = "20261203-capsule-1"
DESCRIPTION = ("Write a letter to your future self about what you're watching, reading and playing, pick three titles "
               "you mean to get to, and seal it for a month, six months or a year. Friends can tuck notes in. Free.")


def _e(value) -> str:
    # Braces too, so text from a member can never look like a page template placeholder.
    return escape(str(value if value is not None else ""), quote=True).replace("{", "&#123;").replace("}", "&#125;")


def _paragraphs(text: str) -> str:
    return "".join(f"<p>{_e(line)}</p>" for line in (text or "").split("\n") if line.strip())


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


def _fail(error: tc.CapsuleError):
    raise HTTPException(error.status, str(error))


def _person(request: Request) -> bool:
    from .tier_list import _person as person
    return person(request)


def _image(url) -> Optional[str]:
    from ..tier_list import image_allowed
    return url if url and image_allowed(url) else None


# ------------------------------------------------------------------ payloads

class Promise(BaseModel):
    category: str = Field(..., max_length=20)
    id: PositiveDatabaseId


class Sealing(BaseModel):
    name: Optional[str] = Field(None, max_length=tc.NAME_MAX * 2)
    letter: Optional[str] = Field(None, max_length=tc.LETTER_MAX * 2)
    answers: dict[str, str] = Field(default_factory=dict, max_length=8)
    promises: list[Promise] = Field(default_factory=list, max_length=10)
    length: str = Field(..., max_length=8)
    tz_minutes: int = Field(0, ge=-900, le=900)


class CapsuleSettings(BaseModel):
    notes_open: Optional[bool] = None
    show_inside: Optional[bool] = None


class Tucking(BaseModel):
    name: Optional[str] = Field(None, max_length=tc.GUEST_NAME_MAX * 2)
    note: str = Field(..., max_length=tc.NOTE_MAX * 2)
    website: Optional[str] = Field(None, max_length=200)  # left empty by people; filled by form bots


class Moderation(BaseModel):
    action: str = Field(..., max_length=10)


# ------------------------------------------------------------------ shared pieces

def _shell(title: str, path: str, content: str, *, member: bool, indexable: bool = False, structured_data=None,
           description: str = DESCRIPTION, share_image: Optional[str] = None):
    head = (f'<link rel="stylesheet" href="/static/time-capsule.css?v={CSS_VERSION}">'
            f'<script src="/static/time-capsule.js?v={JS_VERSION}" defer></script>')
    title = title.replace("{", "(").replace("}", ")")
    description = description.replace("{", "(").replace("}", ")")
    response = page(title, description, path, content, indexable=indexable, head=head, member=member,
                    structured_data=structured_data, share_image=share_image)
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


def _message(title: str, heading: str, message: str, actions, status: int = 404):
    from ..csp import strict_html_response
    from ..site_chrome import message_page
    response = strict_html_response(message_page(title, heading, message, actions=actions), status_code=status)
    _private(response)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _envelope(name: str, line: str, *, opened: bool = False, sample: bool = False, progress: Optional[float] = None,
              big: str = "") -> str:
    """The envelope drawn in CSS: the name on the front, a wax seal and, while sealed, how long is left."""
    meter = ""
    if progress is not None and not opened:
        meter = (f'<div class="tc-meter" role="img" aria-label="{int(progress * 100)}% of the wait is over">'
                 f'<span data-capsule-progress="{progress:.3f}"></span></div>')
    big_line = f'<p class="tc-envelope__big">{_e(big)}</p>' if big else ""
    return (f'<div class="tc-envelope{" tc-envelope--open" if opened else ""}{" tc-envelope--sample" if sample else ""}">'
            '<div class="tc-envelope__flap" aria-hidden="true"></div>'
            f'<div class="tc-envelope__seal" aria-hidden="true"><span></span></div>'
            f'<div class="tc-envelope__face"><p class="tc-envelope__to">{_e(name)}\'s time capsule</p>{big_line}'
            f'<p class="tc-envelope__line">{_e(line)}</p>{meter}</div></div>')


def _length_choices(chosen: str = "year") -> str:
    return "".join(
        f'<label class="tc-length"><input type="radio" name="length" value="{_e(key)}"'
        f'{" checked" if key == chosen else ""}><span>{_e(label)}</span></label>'
        for key, label, _months in tc.LENGTHS)


def _prompt_fields() -> str:
    out = []
    for key, question, hint in tc.PROMPTS:
        out.append(f'<div class="tc-field"><label for="tcAnswer-{key}">{_e(question)}</label>'
                   f'<input id="tcAnswer-{key}" name="answer-{key}" type="text" maxlength="{tc.ANSWER_MAX}" '
                   f'placeholder="{_e(hint)}" autocomplete="off" data-capsule-answer="{key}"></div>')
    return "".join(out)


def _letter_field() -> str:
    return ('<div class="tc-field tc-field--letter"><label for="tcLetter">Dear future me,</label>'
            f'<textarea id="tcLetter" name="letter" rows="9" maxlength="{tc.LETTER_MAX}" '
            'placeholder="What are you into right now? What are you hoping for? What do you think you\'ll have '
            'changed your mind about by the time you read this?" data-capsule-letter></textarea>'
            f'<p class="tc-hint"><span data-capsule-count>0</span>/{tc.LETTER_MAX}. Only you will ever read the '
            'letter.</p></div>')


def _promise_picker(options: list[dict]) -> str:
    if not options:
        return ('<fieldset class="tc-field tc-promises"><legend>Titles you mean to get to</legend>'
                '<p class="tc-hint">Everything on your list is finished, which is impressive. Add something you want '
                'to start and it shows up here.</p></fieldset>')
    items = []
    for option in options:
        image = _image(option.get("image"))
        art = (f'<img src="{_e(image)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" '
               'width="40" height="60">' if image else
               f'<span class="tc-option__blank" aria-hidden="true">{_e((option["title"] or "?")[:1].upper())}</span>')
        items.append(
            f'<li><label class="tc-option"><input type="checkbox" name="promise" '
            f'value="{_e(option["category"])}:{int(option["id"])}" data-capsule-promise>'
            f'<span class="tc-option__art">{art}</span><span class="tc-option__text"><strong>{_e(option["title"])}'
            f'</strong><span>{_e(option["format"])}</span></span></label></li>')
    return ('<fieldset class="tc-field tc-promises"><legend>Up to three titles you mean to get to before it opens '
            '<span class="tc-muted">(optional)</span></legend>'
            '<p class="tc-hint">When it opens, the capsule checks whether you finished them.</p>'
            '<input class="tc-filter" type="search" placeholder="Filter your list" aria-label="Filter your list" '
            'data-capsule-filter>'
            f'<ul class="tc-options" data-capsule-options>{"".join(items)}</ul>'
            f'<p class="tc-hint" data-capsule-picked>0 of {tc.PROMISES_MAX} picked</p></fieldset>')


def _form(member: bool, username: str = "", options: Optional[list[dict]] = None, can_seal: bool = True) -> str:
    if member and not can_seal:
        return ('<section class="tc-seal" id="seal"><h2>Seal a new one</h2>'
                f'<p>You have {tc.WAITING_MAX} capsules waiting to open, which is the most at once. You can seal '
                'another as soon as the next one opens.</p></section>')
    name_field = ""
    if member:
        name_field = ('<div class="tc-field"><label for="tcName">Name on the envelope</label>'
                      f'<input id="tcName" name="name" type="text" maxlength="{tc.NAME_MAX}" value="{_e(username)}" '
                      'autocomplete="nickname"></div>')
    promises = _promise_picker(options or []) if member else (
        '<p class="tc-hint tc-guest-note">Once you have an account you can also pick up to three titles from your '
        'list that you mean to get to. The capsule checks on them when it opens.</p>')
    button = "Seal it" if member else "Seal it with a free account"
    return (
        '<section class="tc-seal" id="seal" aria-labelledby="tcSealTitle">'
        f'<h2 id="tcSealTitle">{"Seal a time capsule" if member else "Write yours now"}</h2>'
        f'<form class="tc-form" data-capsule-form data-member="{"1" if member else "0"}" novalidate>'
        f'{name_field}{_letter_field()}'
        '<div class="tc-prompts"><p class="tc-prompts__title">A few quick answers <span class="tc-muted">(optional)</span>'
        f'</p>{_prompt_fields()}</div>'
        f'{promises}'
        '<fieldset class="tc-field tc-lengths"><legend>When should it open?</legend>'
        f'<div class="tc-lengths__list">{_length_choices()}</div>'
        f'<p class="tc-hint">It opens at {tc.OPEN_HOUR} am on the day, wherever you are. Until then nobody can read '
        'it, you included.</p></fieldset>'
        f'<div class="tc-row"><button class="button tc-seal__go" type="submit">{button}</button></div>'
        '<p class="tc-status" data-capsule-status role="status" aria-live="polite"></p>'
        '</form><noscript><p>Sealing needs JavaScript.</p></noscript></section>')


STEPS = ('<ol class="tc-steps">'
         '<li><strong>Write it</strong><span>A letter to yourself, a few quick answers about what you\'re into, and up '
         'to three titles you mean to get to.</span></li>'
         '<li><strong>Pick a day</strong><span>A month, three months, six months or a year from now.</span></li>'
         '<li><strong>Seal it</strong><span>Nobody can read it until then, including you. Send the link and friends '
         'can tuck notes in.</span></li>'
         '<li><strong>Open it</strong><span>On the day you get an email. See what you said, what you finished, and '
         'what everyone else wrote.</span></li></ol>')


def _guide() -> str:
    lengths = ", ".join(label.lower() for _key, label, _m in tc.LENGTHS[:-1]) + " or " + tc.LENGTHS[-1][1].lower()
    return (
        '<section class="tc-guide editorial" aria-labelledby="tcGuideTitle">'
        '<h2 id="tcGuideTitle">How an OmniTrackr time capsule works</h2>'
        '<p>Most of what we track is a record of the past: the date you finished a book, the score you gave a film. '
        'A time capsule goes the other way. You write down what you\'re into right now while it still feels '
        'obvious, then put it somewhere you can\'t get at it. When it opens, you get to find out which of your '
        'opinions lasted, which shows you never went back to, and whether you ever did read the book you swore you '
        'would start next week.</p>'
        '<h3>What goes inside</h3>'
        '<p>There are three parts and you only need one of them to seal it.</p>'
        '<p><strong>The letter.</strong> Up to 2,000 characters to yourself. Write about what you\'re watching and '
        'reading, what you\'re looking forward to, what you think you\'ll be into later. It\'s private: the share '
        'link never shows it, even after the capsule opens.</p>'
        '<p><strong>Four quick answers.</strong> Short questions that are fun to read back:</p>'
        '<ul class="tc-guide__list">' + "".join(f"<li>{_e(question)}</li>" for _k, question, _h in tc.PROMPTS) + '</ul>'
        '<p>Predictions are the best part. "That show gets a second season", "the game slips to next year", "I '
        'won\'t like the sequel". When the capsule opens you\'ll know.</p>'
        '<p><strong>Titles you mean to get to.</strong> Pick up to three things on your list that you haven\'t '
        'finished. When the capsule opens it checks your library and shows which ones you got done. It\'s a gentle '
        'way to make a promise to yourself without a deadline nagging you every day.</p>'
        '<h3>Picking when it opens</h3>'
        f'<p>You can choose {_e(lengths)}. A month is good for a first try or a single season of TV. Six months '
        'catches a change of season and a few big releases. A year is the classic: seal it now and read it next '
        'December, when you\'re making your next one. It opens at 9 am on the day, in your own time zone, and '
        'you can have up to three waiting at once.</p>'
        '<h3>Notes from other people</h3>'
        '<p>Every capsule has a link. It shows a sealed envelope with your name on it, when you sealed it and when '
        'it opens, and nothing from inside. Anyone with the link can tuck in a short note. You can\'t read the '
        'notes until opening day either. You\'ll hear that one arrived, but not what it says. Friends tend to '
        'write predictions about you ("you will have rewatched The Office twice by then"), which makes opening it '
        'more fun.</p>'
        '<p>Links, email addresses and phone numbers aren\'t allowed in notes. When the capsule opens you can hide or '
        'delete any note, and you can turn notes off or turn the link off at any time.</p>'
        '<h3>Opening day</h3>'
        '<p>You get one email that morning and a note on the bell. Opening it shows your letter and answers, the '
        'titles you promised with a tick for each one you finished, how your library changed since the day you '
        'sealed it, and every note people tucked in. After that you can let the link show your answers and '
        'promises, if you want to post how it went. The letter stays yours.</p>'
        '<h3>Questions people ask</h3>'
        '<dl class="tc-faq">'
        '<dt>Can I peek early?</dt><dd>No. That\'s the point. You can delete a sealed capsule if you change your '
        'mind, but you can\'t read it first.</dd>'
        '<dt>Can I change what I wrote?</dt><dd>Not once it\'s sealed. Seal another one with your new thoughts. '
        'Reading two side by side later is good fun.</dd>'
        '<dt>What if I delete a title I promised?</dt><dd>The capsule remembers its name and says it\'s no longer '
        'in your library.</dd>'
        '<dt>Do my friends need an account to tuck a note in?</dt><dd>No. They type a name and a note. Signed-in '
        'members show up with their username and can change their note until it opens.</dd>'
        '<dt>Does it cost anything?</dt><dd>No. Time capsules, like the rest of OmniTrackr, are free.</dd></dl>'
        '</section>')


def _sample() -> str:
    return ('<figure class="tc-sample" aria-label="An example time capsule">'
            + _envelope("Maya", "Sealed December 3, 2026 · Opens December 3, 2027", sample=True, progress=0.42,
                        big="Opens in 7 months")
            + '<figcaption>Maya sealed hers on the first weekend of December with a letter, four answers and three '
              'books she kept putting off. Two friends have tucked notes in since.</figcaption></figure>')


# ------------------------------------------------------------------ pages

@router.get("/time-capsule", include_in_schema=False)
def capsule_page(request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    title = "Time capsule: a letter to your future self about what you watch, read and play"
    if user is None:
        back = quote("/time-capsule", safe="")
        content = (
            '<header class="hero tc-hero"><p class="eyebrow">TIME CAPSULE</p>'
            '<h1>Write to the person you\'ll be next year</h1>'
            '<p>Seal a letter about what you\'re watching, reading and playing right now, add a prediction or two, and '
            'pick the day it opens. Until then nobody can read it, you included. Friends can tuck notes in.</p>'
            f'<div class="tc-hero__actions"><a class="button" href="#seal">Start writing</a>'
            f'<a class="button button--ghost" rel="nofollow" href="/?next={back}#login">I have an account</a></div>'
            '</header>'
            f'<section class="tc-intro" aria-label="What a time capsule looks like">{_sample()}'
            f'<div class="tc-intro__steps">{STEPS}</div></section>'
            + _form(False) + _guide())
        return _shell(title, "/time-capsule", content, member=False, indexable=True, structured_data={
            "@context": "https://schema.org", "@type": "WebPage", "name": title, "description": DESCRIPTION,
            "url": "https://omnitrackr.xyz/time-capsule", "inLanguage": "en-US",
            "publisher": {"@type": "Organization", "name": "OmniTrackr", "url": "https://omnitrackr.xyz/"},
        })
    data = tc.mine(db, user)
    blocks = []
    if data["opened"]:
        unread = [c for c in data["opened"] if c["unread"]]
        items = "".join(
            f'<li class="tc-card tc-card--open{" tc-card--unread" if c["unread"] else ""}">'
            f'<a href="/time-capsule/{int(c["id"])}"><strong>{"Ready to open" if c["unread"] else "Opened"}'
            f'</strong><span>Sealed {_e(c["sealed_on"])} · opened {_e(c["opens_on"])}</span>'
            + (f'<span class="tc-card__notes">{_e(tc.plural(c["notes"], "note"))} inside</span>' if c["notes"] else "")
            + '</a></li>' for c in data["opened"])
        heading = "Ready to open" if unread else "Opened"
        blocks.append(f'<section class="tc-list" aria-labelledby="tcOpenedTitle"><h2 id="tcOpenedTitle">{heading}</h2>'
                      f'<ul class="tc-cards">{items}</ul></section>')
    if data["sealed"]:
        items = "".join(
            f'<li class="tc-card"><a href="/time-capsule/{int(c["id"])}">'
            + _envelope(c["name"], f'Sealed {c["sealed_on"]} · Opens {c["opens_on"]}', progress=c["progress"],
                        big=c["wait"])
            + (f'<span class="tc-card__notes">{_e(tc.plural(c["notes"], "note"))} tucked in</span>' if c["notes"]
               else '<span class="tc-card__notes tc-muted">No notes tucked in yet</span>')
            + '</a></li>' for c in data["sealed"])
        blocks.append('<section class="tc-list" aria-labelledby="tcSealedTitle"><h2 id="tcSealedTitle">Sealed</h2>'
                      f'<ul class="tc-cards tc-cards--sealed">{items}</ul></section>')
    options = tc.promise_options(db, user) if data["can_seal"] else []
    content = (
        '<header class="hero tc-hero tc-hero--member"><p class="eyebrow">TIME CAPSULE</p>'
        '<h1>Your time capsules</h1>'
        '<p>Write to your future self, pick the day it opens, and leave it alone until then.</p></header>'
        f'<div class="tc-app" id="capsuleApp" data-view="mine">{"".join(blocks)}'
        f'{_form(True, user.username, options, data["can_seal"])}</div>'
        + _guide())
    response = _shell("Your time capsules", "/time-capsule", content, member=True, indexable=True)
    _private(response)
    return response


def _share_box(capsule) -> str:
    url = tc.url_for(capsule)
    if not url:
        return ('<section class="tc-share" id="share"><h2>Share it</h2><p>The link is off, so nobody can see the '
                'envelope or tuck a note in.</p><div class="tc-row">'
                '<button class="button" type="button" data-capsule-link="on">Turn the link on</button></div>'
                '<p class="tc-status" data-capsule-status role="status" aria-live="polite"></p></section>')
    sealed = not tc.is_open(capsule)
    lead = ("Send it to the people who should tuck a note in. They see the sealed envelope and nothing inside."
            if sealed else "The link shows that it's open. Turn on \"Show my answers\" to let people see how it went.")
    toggle = ""
    if sealed:
        toggle = ('<label class="tc-switch"><input type="checkbox" data-capsule-setting="notes_open"'
                  f'{" checked" if capsule.notes_open else ""}><span>Let people tuck notes in</span></label>')
    else:
        toggle = ('<label class="tc-switch"><input type="checkbox" data-capsule-setting="show_inside"'
                  f'{" checked" if capsule.show_inside else ""}><span>Show my answers and promised titles on the link '
                  '(never the letter)</span></label>')
    return (f'<section class="tc-share" id="share" aria-labelledby="tcShareTitle"><h2 id="tcShareTitle">Share it</h2>'
            f'<p>{lead}</p>'
            f'<div class="tc-share__row"><input class="tc-share__url" type="text" readonly value="{_e(url)}" '
            'aria-label="Your capsule link" data-capsule-url>'
            '<button class="button" type="button" data-capsule-copy>Copy link</button>'
            '<button class="button button--ghost" type="button" data-capsule-share hidden>Share…</button></div>'
            f'<div class="tc-row"><button class="tc-pill" type="button" data-capsule-story '
            f'data-src="{_e(tc.path_for(capsule))}/story.png">Save a picture for your story</button></div>'
            f'{toggle}'
            '<div class="tc-row tc-share__controls">'
            '<button class="tc-link-button" type="button" data-capsule-link="new">Make a new link</button>'
            '<button class="tc-link-button" type="button" data-capsule-link="off">Turn the link off</button></div>'
            '<p class="tc-status" data-capsule-status role="status" aria-live="polite"></p></section>')


def _delete_box(sealed: bool) -> str:
    words = ("Deleting it throws it away unread, notes and all. There's no getting it back." if sealed
             else "Deleting it removes the letter, answers and notes for good.")
    return ('<section class="tc-danger"><h2>Delete this capsule</h2>'
            f'<p class="tc-muted">{words}</p><div class="tc-row">'
            '<button class="tc-link-button" type="button" data-capsule-delete>Delete it</button>'
            '<button class="button tc-danger__confirm" type="button" data-capsule-delete-confirm hidden>'
            'Yes, delete it for good</button></div>'
            '<p class="tc-status" data-capsule-status role="status" aria-live="polite"></p></section>')


def _promise_html(entry: dict) -> str:
    status = entry["status"]
    if status == "done":
        badge = f'{_e(entry.get("done_word") or "Finished")} it'
    elif status == "done_before":
        badge = "Already done when you sealed it"
    elif status == "gone":
        badge = "No longer in your library"
    else:
        badge = "Still on your list"
    image = _image(entry.get("image"))
    art = (f'<img src="{_e(image)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" width="72" '
           'height="108">' if image else
           f'<span class="tc-option__blank" aria-hidden="true">{_e((entry["title"] or "?")[:1].upper())}</span>')
    title = _e(entry["title"])
    if entry.get("url"):
        title = f'<a href="{_e(entry["url"])}">{title}</a>'
    return (f'<li class="tc-promise tc-promise--{_e(status)}"><span class="tc-promise__art">{art}</span>'
            f'<span class="tc-promise__text"><strong>{title}</strong><span>{_e(entry.get("format") or "")}</span>'
            f'<span class="tc-promise__badge">{badge}</span></span></li>')


def _then_html(then: dict) -> str:
    if not (then["then_total"] or then["now_total"]):
        return ""
    since = then["finished_since"]
    lead = (f'When you sealed it you had {_e(tc.plural(then["then_total"], "title"))} in your library and had '
            f'finished {_e(then["then_finished"])}. Now it\'s {_e(then["now_total"])} and {_e(then["now_finished"])}.')
    rows = "".join(
        f'<li><strong>{_e(row["label"])}</strong><span>{_e(row["then"])} → {_e(row["now"])} on the list</span>'
        + (f'<span class="tc-then__done">+{_e(row["finished_since"])} finished</span>' if row["finished_since"] else "")
        + '</li>' for row in then["formats"][:9])
    return ('<section class="tc-then" aria-labelledby="tcThenTitle">'
            f'<h2 id="tcThenTitle">{_e(tc.plural(since, "title"))} finished since you sealed it</h2>'
            f'<p>{lead}</p><ul class="tc-then__list">{rows}</ul></section>')


def _notes_html(notes: list[dict], owner: bool) -> str:
    if not notes:
        return ""
    items = []
    for note in notes:
        hidden = note["status"] == "hidden"
        controls = ""
        if owner:
            controls = (f'<div class="tc-note__controls"><button class="tc-link-button" type="button" '
                        f'data-capsule-note="{int(note["id"])}" data-action="{"show" if hidden else "hide"}">'
                        f'{"Show it again" if hidden else "Hide it"}</button>'
                        f'<button class="tc-link-button" type="button" data-capsule-note="{int(note["id"])}" '
                        'data-action="delete">Delete</button></div>')
        items.append(f'<li class="tc-note{" tc-note--hidden" if hidden else ""}"><div class="tc-note__body">'
                     f'{_paragraphs(note["note"])}</div><p class="tc-note__by">{_e(note["name"])}'
                     f'<span>{_e(note["when"])}</span></p>{controls}</li>')
    return ('<section class="tc-notes" id="notes" aria-labelledby="tcNotesTitle">'
            f'<h2 id="tcNotesTitle">Notes tucked in ({len(notes)})</h2>'
            f'<ul class="tc-notes__wall">{"".join(items)}</ul></section>')


@router.get("/time-capsule/{capsule_id}", include_in_schema=False)
def own_capsule(capsule_id: PositiveDatabaseId, request: Request, user=Depends(get_optional_current_user),
                db: Session = Depends(get_db)):
    path = f"/time-capsule/{capsule_id}"
    if user is None:
        back = quote(path, safe="")
        return _message("Log in to open your capsule", "Log in to see this capsule",
                        "Time capsules are only for the person who sealed them. Log in and you'll come straight back.",
                        (("Log in", f"/?next={back}#login"),), status=200)
    capsule = tc.get_own(db, user.id, capsule_id)
    if capsule is None:
        return _message("Not found", "This capsule isn't here",
                        "It may have been deleted, or it belongs to someone else.",
                        (("Your time capsules", "/time-capsule"),))
    if request.query_params.get("utm_campaign") == "time-capsule" and request.query_params.get("utm_source") == "email":
        funnel.record("capsule_back_from_email", request)
    if not tc.is_open(capsule):
        info = tc.summary(db, capsule)
        notes = info["notes"]
        notes_line = (f'{tc.plural(notes, "note")} tucked in. You\'ll read {"it" if notes == 1 else "them"} when it opens.'
                      if notes else "No notes tucked in yet. Send the link to the people who should write one.")
        inside = info["inside"]
        content = (
            f'<article class="tc-app tc-capsule" id="capsuleApp" data-view="sealed" data-id="{int(capsule.id)}">'
            '<p class="tc-back"><a href="/time-capsule">← Your time capsules</a></p>'
            + _envelope(capsule.name, f'Sealed {info["sealed_on"]} · Opens {info["opens_on"]}', progress=info["progress"],
                        big=info["wait"])
            + '<section class="tc-sealed-facts">'
            + (f'<p>Inside: {_e(inside)}.</p>' if inside else "")
            + f'<p>{_e(notes_line)}</p>'
            f'<p class="tc-muted">It opens at {tc.OPEN_HOUR} am on {_e(info["opens_on"])}. You\'ll get an email that '
            'morning.</p></section>'
            + _share_box(capsule) + _delete_box(True) + '</article>')
        if request.query_params.get("sealed") == "1":
            content = content.replace('<section class="tc-sealed-facts">',
                                      '<p class="tc-sealed-banner" role="status">Sealed. See you on '
                                      f'{_e(info["opens_on"])}.</p><section class="tc-sealed-facts">', 1)
        response = _shell("Your sealed time capsule", path, content, member=True)
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        _private(response)
        return response
    data = tc.reveal(db, capsule, user)
    answers = "".join(f'<div class="tc-answer"><dt>{_e(a["question"])}</dt><dd>{_e(a["answer"])}</dd></div>'
                      for a in data["answers"])
    promises = "".join(_promise_html(entry) for entry in data["promises"])
    kept_line = ""
    if data["promises"]:
        kept_line = (f'<p class="tc-kept">{_e(data["kept"])} of {_e(len(data["promises"]))} done.</p>')
    content = (
        f'<article class="tc-app tc-capsule tc-capsule--open" id="capsuleApp" data-view="open" '
        f'data-id="{int(capsule.id)}" data-first="{"1" if data["first_read"] else "0"}">'
        '<p class="tc-back"><a href="/time-capsule">← Your time capsules</a></p>'
        '<header class="tc-open-head"><p class="eyebrow">TIME CAPSULE · OPENED</p>'
        f'<h1>From you, {_e(data["sealed_on"])}</h1>'
        f'<p>{_e(data["name"])} sealed this {_e(data["length"].lower().replace("in ", "", 1))} ago and it opened on '
        f'{_e(data["opened_on"])}.</p></header>'
        + (f'<section class="tc-letter" aria-labelledby="tcLetterTitle"><h2 id="tcLetterTitle">Dear future me,</h2>'
           f'<div class="tc-letter__body">{_paragraphs(data["letter"])}</div></section>' if data["letter"] else "")
        + (f'<section class="tc-answers" aria-labelledby="tcAnswersTitle"><h2 id="tcAnswersTitle">What you said then'
           f'</h2><dl>{answers}</dl></section>' if answers else "")
        + (f'<section class="tc-promised" aria-labelledby="tcPromisedTitle"><h2 id="tcPromisedTitle">What you meant to '
           f'get to</h2>{kept_line}<ul class="tc-promised__list">{promises}</ul></section>' if promises else "")
        + _then_html(data["then"])
        + _notes_html(data["notes"], owner=True)
        + '<section class="tc-next"><h2>Seal the next one</h2><p>Write to yourself again while this one is fresh. '
          'Reading two side by side later is half the fun.</p><div class="tc-row">'
          '<a class="button" href="/time-capsule#seal">Seal a new capsule</a></div></section>'
        + _share_box(capsule) + _delete_box(False) + '</article>')
    response = _shell("Your time capsule is open", path, content, member=True)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    _private(response)
    return response


def _tuck_html(capsule, info: dict, user, path: str) -> str:
    name = _e(capsule.name)
    if info["is_owner"]:
        return ('<section class="tc-tuck tc-tuck--owner" id="tuck"><h2>This is your capsule</h2>'
                '<p>This is what people see when they open your link.</p><div class="tc-row">'
                f'<a class="button" href="/time-capsule/{int(capsule.id)}">Back to your capsule</a></div></section>')
    if info["open"]:
        return ""
    if not info["notes_open"]:
        return (f'<section class="tc-tuck" id="tuck"><h2>Notes are off</h2><p>{name} isn\'t taking notes for this '
                'capsule right now.</p></section>')
    own = info.get("own")
    if user is not None:
        who = (f'<p class="tc-hint">Tucking it in as <strong>{_e(user.username)}</strong>. You can change it until '
               'the capsule opens.</p>')
        name_field = ""
    else:
        back = quote(path, safe="")
        who = (f'<p class="tc-hint">No account needed. <a href="/?next={back}#login" rel="nofollow">Log in</a> to '
               'sign it with your username instead.</p>')
        name_field = (f'<div class="tc-field"><label for="tcGuestName">Your name</label>'
                      f'<input id="tcGuestName" name="name" type="text" maxlength="{tc.GUEST_NAME_MAX}" required '
                      'autocomplete="nickname" placeholder="So they know who wrote it"></div>')
    remove = ('<button class="tc-link-button" type="button" data-capsule-untuck>Take my note back</button>'
              if own else "")
    return (
        f'<section class="tc-tuck" id="tuck" aria-labelledby="tcTuckTitle">'
        f'<h2 id="tcTuckTitle">{"Change your note" if own else "Tuck a note in"}</h2>'
        f'<p>{name} won\'t be able to read it until {_e(info["opens_on"])}. Write something for then: a prediction, '
        'a show you\'re sure they\'ll have finished, or what you\'re both into right now.</p>'
        f'{who}'
        f'<form class="tc-form" data-capsule-tuck data-token="{_e(capsule.token)}" novalidate>{name_field}'
        f'<div class="tc-field"><label for="tcNote">Your note</label>'
        f'<textarea id="tcNote" name="note" rows="4" maxlength="{tc.NOTE_MAX}" required '
        f'placeholder="By the time you read this you\'ll have…">{_e(own["note"]) if own else ""}</textarea>'
        f'<p class="tc-hint"><span data-capsule-count>0</span>/{tc.NOTE_MAX}. Links, email addresses and phone numbers '
        'aren\'t allowed.</p></div>'
        '<div class="tc-trap" aria-hidden="true"><label for="tcWebsite">Leave this empty</label>'
        '<input id="tcWebsite" name="website" type="text" tabindex="-1" autocomplete="off"></div>'
        f'<div class="tc-row"><button class="button" type="submit">{"Save my note" if own else "Tuck it in"}</button>'
        f'{remove}</div>'
        '<p class="tc-status" data-capsule-status role="status" aria-live="polite"></p></form>'
        '<noscript><p>Tucking a note in needs JavaScript.</p></noscript></section>')


@router.get("/time-capsule/s/{token}", include_in_schema=False)
def shared_capsule(token: str, request: Request, user=Depends(get_optional_current_user),
                   db: Session = Depends(get_db)):
    capsule = tc.by_token(db, token)
    if capsule is None:
        return _message("Link not working", "This time capsule isn't here",
                        "Whoever sent it may have turned the link off or made a new one. Ask them for the latest link, "
                        "or seal your own.",
                        (("Seal my own", "/time-capsule"), ("See what OmniTrackr does", "/about")))
    info = tc.public_view(db, capsule, user)
    path = tc.path_for(capsule)
    if not info["is_owner"] and _person(request):
        db.query(models.TimeCapsule).filter(models.TimeCapsule.id == capsule.id).update(
            {models.TimeCapsule.opened: models.TimeCapsule.opened + 1}, synchronize_session=False)
        db.commit()
        if user is None:
            funnel.record("capsule_link_opened", request)
    if info["open"]:
        line = f'Sealed {info["sealed_on"]} · Opened {info["opens_on"]}'
        big = "It's open"
    else:
        line = f'Sealed {info["sealed_on"]} · Opens {info["opens_on"]}'
        big = info["wait"]
    facts = []
    if info["inside"] and not info["open"]:
        facts.append(f"Inside: {info['inside']}.")
    if info["notes"]:
        facts.append(f"{tc.plural(info['notes'], 'note')} tucked in so far." if not info["open"]
                     else f"{tc.plural(info['notes'], 'note')} tucked in while it was sealed.")
    inside = ""
    if info["answers"] or info["promises"]:
        answers = "".join(f'<div class="tc-answer"><dt>{_e(a["question"])}</dt><dd>{_e(a["answer"])}</dd></div>'
                          for a in info["answers"])
        promises = "".join(_promise_html(entry) for entry in info["promises"])
        inside = ((f'<section class="tc-answers"><h2>What {_e(capsule.name)} said then</h2><dl>{answers}</dl></section>'
                   if answers else "")
                  + (f'<section class="tc-promised"><h2>What {_e(capsule.name)} meant to get to</h2>'
                     f'<p class="tc-kept">{_e(info["kept"])} of {_e(len(info["promises"]))} done.</p>'
                     f'<ul class="tc-promised__list">{promises}</ul></section>' if promises else ""))
    own_cta = ""
    if not info["is_owner"]:
        back = quote("/time-capsule", safe="")
        href = "/time-capsule#seal"
        own_cta = ('<section class="tc-own" aria-labelledby="tcOwnTitle"><h2 id="tcOwnTitle">Seal your own</h2>'
                   '<p>Write a letter to your future self about what you\'re watching, reading and playing, pick the '
                   'day it opens, and see what changed. OmniTrackr is a free tracker for films, shows, anime, games, '
                   'books and music.</p>'
                   f'<div class="tc-row"><a class="button" href="{_e(href)}" data-capsule-signup>Write mine</a>'
                   + (f'<a class="button button--ghost" rel="nofollow" href="/?next={back}#signup" '
                      'data-capsule-signup>Make a free account</a>' if user is None else "")
                   + '</div></section>')
    content = (
        f'<article class="tc-app tc-shared" id="capsuleApp" data-view="shared">'
        + _envelope(capsule.name, line, opened=info["open"], progress=None if info["open"] else
                    tc.summary(db, capsule)["progress"], big=big)
        + (f'<section class="tc-sealed-facts">{"".join(f"<p>{_e(fact)}</p>" for fact in facts)}</section>'
           if facts else "")
        + inside + _tuck_html(capsule, info, user, path) + own_cta + '</article>')
    card = tc.card_facts(db, capsule)
    version = hashlib.sha256(json.dumps(card, sort_keys=True).encode()).hexdigest()[:10]
    from ..digest import app_url
    if info["open"]:
        description = f"{capsule.name}'s time capsule opened on {info['opens_on']}."
    else:
        description = (f"{capsule.name} sealed a time capsule that opens on {info['opens_on']}. Tuck a note in for "
                       "them to read on the day.")
    response = _shell(f"{capsule.name}'s time capsule", path, content, member=user is not None,
                      description=description, share_image=f"{app_url()}{path}/card.png?v={version}")
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    _private(response)
    return response


_CARDS = None


def _card_cache():
    global _CARDS
    if _CARDS is None:
        from .profiles import _CardCache
        _CARDS = _CardCache(size=96)
    return _CARDS


def _picture(token: str, request: Request, db: Session, story: bool):
    capsule = tc.by_token(db, token)
    if capsule is None:
        raise HTTPException(404, "This link doesn't work anymore")
    facts = tc.card_facts(db, capsule)
    fingerprint = hashlib.sha256(json.dumps(facts, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    etag = f'"{"s" if story else ""}{fingerprint}"'
    headers = {"Cache-Control": "private, max-age=300", "ETag": etag, "X-Content-Type-Options": "nosniff",
               "X-Robots-Tag": "noindex"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    cache = _card_cache()
    key = ("capsule-story" if story else "capsule", capsule.id, fingerprint)
    png = cache.get(key)
    if png is None:
        from .. import time_capsule_card
        try:
            png = time_capsule_card.render_story(facts) if story else time_capsule_card.render(facts)
        except Exception:
            raise HTTPException(404, "Picture unavailable")
        cache.put(key, png)
    return Response(content=png, media_type="image/png", headers=headers)


@router.get("/time-capsule/s/{token}/card.png", include_in_schema=False)
def capsule_card(token: str, request: Request, db: Session = Depends(get_db)):
    """The image chat apps show for a capsule link."""
    return _picture(token, request, db, story=False)


@router.get("/time-capsule/s/{token}/story.png", include_in_schema=False)
def capsule_story(token: str, request: Request, db: Session = Depends(get_db)):
    """The 1080x1920 picture an owner saves for a story."""
    return _picture(token, request, db, story=True)


# ------------------------------------------------------------------ API

def _own(db: Session, user, capsule_id: int) -> models.TimeCapsule:
    capsule = tc.get_own(db, user.id, capsule_id)
    if capsule is None:
        raise HTTPException(404, "That capsule isn't yours or doesn't exist.")
    return capsule


@router.get("/api/time-capsule")
def my_capsules(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return tc.mine(db, user)


@router.post("/api/time-capsule")
def seal_capsule(payload: Sealing, request: Request, response: Response, user=Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _private(response)
    try:
        capsule = tc.seal(db, user, name=payload.name, letter=payload.letter, answers=payload.answers,
                          promises=[p.model_dump() for p in payload.promises], length=payload.length,
                          tz_minutes=payload.tz_minutes)
    except tc.CapsuleError as error:
        db.rollback()
        _fail(error)
    db.commit()
    funnel.record("capsule_sealed", request)
    return {"id": capsule.id, "path": f"/time-capsule/{capsule.id}", "opens_on": tc.day_label(capsule.opens_on)}


@router.delete("/api/time-capsule/{capsule_id}")
def delete_capsule(capsule_id: PositiveDatabaseId, request: Request, response: Response, user=Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _private(response)
    tc.delete(db, _own(db, user, capsule_id))
    db.commit()
    return {"deleted": True}


@router.patch("/api/time-capsule/{capsule_id}")
def change_capsule(capsule_id: PositiveDatabaseId, payload: CapsuleSettings, request: Request, response: Response,
                   user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    capsule = _own(db, user, capsule_id)
    try:
        tc.settings(db, capsule, notes_open=payload.notes_open, show_inside=payload.show_inside)
    except tc.CapsuleError as error:
        db.rollback()
        _fail(error)
    db.commit()
    return {"notes_open": capsule.notes_open, "show_inside": capsule.show_inside}


@router.post("/api/time-capsule/{capsule_id}/link")
def capsule_link_on(capsule_id: PositiveDatabaseId, request: Request, response: Response, user=Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Turn the link on, or swap it for a new one. The old link stops working; notes stay."""
    _private(response)
    capsule = _own(db, user, capsule_id)
    url = tc.new_link(db, capsule)
    db.commit()
    return {"url": url, "path": tc.path_for(capsule)}


@router.delete("/api/time-capsule/{capsule_id}/link")
def capsule_link_off(capsule_id: PositiveDatabaseId, request: Request, response: Response, user=Depends(get_current_user),
                     db: Session = Depends(get_db)):
    _private(response)
    tc.link_off(db, _own(db, user, capsule_id))
    db.commit()
    return {"url": None}


@router.post("/api/time-capsule/{capsule_id}/read")
def capsule_read(capsule_id: PositiveDatabaseId, request: Request, response: Response, user=Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """The owner opened it on opening day (or later): the home card stops saying it's waiting."""
    _private(response)
    first = tc.mark_read(db, _own(db, user, capsule_id))
    db.commit()
    if first:
        funnel.record("capsule_opened", request)
    return {"first": first}


@router.patch("/api/time-capsule/{capsule_id}/notes/{note_id}")
def moderate_note(capsule_id: PositiveDatabaseId, note_id: PositiveDatabaseId, payload: Moderation,
                  request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    capsule = _own(db, user, capsule_id)
    if payload.action not in ("show", "hide"):
        raise HTTPException(422, "Unknown action.")
    try:
        status = tc.moderate(db, capsule, note_id, payload.action)
    except tc.CapsuleError as error:
        _fail(error)
    db.commit()
    return {"status": status}


@router.delete("/api/time-capsule/{capsule_id}/notes/{note_id}")
def delete_note(capsule_id: PositiveDatabaseId, note_id: PositiveDatabaseId, request: Request, response: Response,
                user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    capsule = _own(db, user, capsule_id)
    try:
        tc.moderate(db, capsule, note_id, "delete")
    except tc.CapsuleError as error:
        _fail(error)
    db.commit()
    return {"deleted": True}


@router.get("/api/time-capsule/home")
def home_card(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return tc.home(db, user)


@router.post("/api/time-capsule/s/{token}/notes")
def tuck_note(token: str, payload: Tucking, request: Request, response: Response,
              user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    _private(response)
    capsule = tc.by_token(db, token)
    if capsule is None:
        raise HTTPException(404, "This capsule's link doesn't work anymore.")
    if (payload.website or "").strip():
        # Form bots fill every box. Answer like a real note so they learn nothing, and keep nothing.
        return {"new": True}
    from ..visitor_identity import client_address
    try:
        _row, new = tc.tuck(db, capsule, user=user, guest_name=payload.name, note=payload.note,
                            address=client_address(request))
    except tc.CapsuleError as error:
        db.rollback()
        _fail(error)
    db.commit()
    if new:
        funnel.record("capsule_note_tucked" if user is not None else "capsule_note_tucked_guest", request)
    return {"new": new}


@router.delete("/api/time-capsule/s/{token}/notes")
def untuck_note(token: str, request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    capsule = tc.by_token(db, token)
    if capsule is None:
        raise HTTPException(404, "This capsule's link doesn't work anymore.")
    try:
        removed = tc.untuck(db, capsule, user)
    except tc.CapsuleError as error:
        _fail(error)
    db.commit()
    return {"removed": removed}
