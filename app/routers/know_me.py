""""How well do you know my taste?" (/know-me): a quiz written from a member's library, played through its link."""
from __future__ import annotations

import hashlib
import json
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from html import escape
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import funnel, know_me as km, models
from ..dependencies import get_current_user, get_db, get_optional_current_user
from ..integer_bounds import PositiveDatabaseId
from .discover import page

router = APIRouter(tags=["know-me"])
CSS_VERSION = "20261204-knowme-1"
JS_VERSION = "20261204-knowme-1"
TITLE = "How well do you know my taste? A quiz made from your own library"
DESCRIPTION = ("Make a ten-question quiz from the films, shows, books and games you track, send the link to family "
               "and friends, and see who knows your taste best on your own scoreboard. Free, and nobody needs an "
               "account to play.")


def _e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True).replace("{", "&#123;").replace("}", "&#125;")


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


def _fail(error: km.QuizError):
    raise HTTPException(error.status, str(error))


def _person(request: Request) -> bool:
    from .tier_list import _person as person
    return person(request)


def _image(url) -> Optional[str]:
    from ..tier_list import image_allowed
    return url if url and image_allowed(url) else None


def _json_block(element_id: str, data) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<script type="application/json" id="{element_id}">{payload}</script>'


def _safe_questions(questions: list[dict]) -> list[dict]:
    """Pictures only from hosts the site already trusts for covers."""
    out = []
    for question in questions:
        question = dict(question)
        if question.get("image") and not _image(question["image"]):
            question.pop("image")
        options = []
        drop_art = any(option.get("image") and not _image(option["image"]) for option in question["options"])
        for option in question["options"]:
            option = dict(option)
            if drop_art:
                option.pop("image", None)
            options.append(option)
        question["options"] = options
        out.append(question)
    return out


# ------------------------------------------------------------------ payloads

class Making(BaseModel):
    name: Optional[str] = Field(None, max_length=km.NAME_MAX * 2)
    seed: Optional[int] = Field(None, ge=1, le=2 ** 31 - 1)


class Renaming(BaseModel):
    name: str = Field(..., max_length=km.NAME_MAX * 2)


class Checking(BaseModel):
    index: int = Field(..., ge=0, le=50)
    choice: int = Field(..., ge=0, le=10)


class Finishing(BaseModel):
    choices: list[Optional[int]] = Field(..., max_length=50)
    name: Optional[str] = Field(None, max_length=km.NAME_MAX * 2)
    website: Optional[str] = Field(None, max_length=200)  # left empty by people; filled by form bots


class Hiding(BaseModel):
    hidden: bool


# ------------------------------------------------------------------ shared pieces

def _shell(title: str, path: str, content: str, *, member: bool, indexable: bool = False, structured_data=None,
           description: str = DESCRIPTION, share_image: Optional[str] = None):
    head = (f'<link rel="stylesheet" href="/static/know-me.css?v={CSS_VERSION}">'
            f'<script src="/static/know-me.js?v={JS_VERSION}" defer></script>')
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


def _player(mode: str, name: str, questions: list[dict], *, token: str = "", member: bool = False,
            owner: bool = False, played: Optional[dict] = None) -> str:
    """The quiz itself. know-me.js draws it from the JSON block; without scripts the board below still shows."""
    data = {"mode": mode, "name": name, "questions": _safe_questions(questions), "token": token,
            "member": member, "owner": owner, "played": played}
    return (f'<section class="km-play" id="knowMePlay" aria-label="The quiz" data-mode="{_e(mode)}">'
            + _json_block("knowMeData", data)
            + '<noscript><p class="km-hint">The quiz needs JavaScript turned on.</p></noscript>'
            '<div class="km-stage" data-km-stage></div></section>')


def _board_html(rows: list[dict], *, owner: bool = False, total: int = 0) -> str:
    if not rows:
        return ('<p class="km-hint" data-km-empty>Nobody has played yet. '
                + ("Send the link to someone who thinks they know you." if owner else "You could be first.") + '</p>')
    items = []
    for row in rows:
        tools = ""
        if owner:
            tools = ('<span class="km-board__tools">'
                     f'<button type="button" class="km-link-button" data-km-hide="{int(row["id"])}" '
                     f'data-hidden="{"1" if row["hidden"] else "0"}">{"Show" if row["hidden"] else "Hide"}</button>'
                     f'<button type="button" class="km-link-button" data-km-remove="{int(row["id"])}">Remove</button>'
                     '</span>')
        items.append(
            f'<li class="km-board__row{" km-board__row--hidden" if row["hidden"] else ""}">'
            f'<span class="km-board__place">{int(row["place"])}</span>'
            f'<span class="km-board__name">{_e(row["name"] or "Someone")}'
            + ('<span class="km-board__tag">member</span>' if row["member"] else "")
            + ('<span class="km-board__tag">hidden</span>' if row["hidden"] else "")
            + f'</span><span class="km-board__score">{int(row["score"])}<small>/{int(row["total"])}</small></span>'
            f'{tools}</li>')
    return f'<ol class="km-board" data-km-board>{"".join(items)}</ol>'


STEPS = ('<ol class="km-steps">'
         '<li><strong>We write the questions</strong><span>Ten of them, from the titles you track and the scores '
         'you gave. You see every one before anyone else does.</span></li>'
         '<li><strong>You send the link</strong><span>To the family chat, a friend, your sister who swears she '
         'knows you. Nobody needs an account to play.</span></li>'
         '<li><strong>They guess</strong><span>Which film you rated higher, which book isn\'t on your shelf, how many '
         'things you\'ve finished. Each answer shows the truth right away.</span></li>'
         '<li><strong>Scores land on your board</strong><span>Everyone sees who knows you best. You can hide or '
         'remove any score.</span></li></ol>')


def _guide() -> str:
    feelings = "".join(f"<li><strong>{_e(label)}</strong> for a score of {_e(hint)}</li>"
                       for label, hint, _floor in km.FEELINGS)
    return (
        '<section class="km-guide editorial" aria-labelledby="kmGuideTitle">'
        '<h2 id="kmGuideTitle">How the taste quiz works</h2>'
        '<p>Most "how well do you know me" quizzes ask the person who made them to type out every question and '
        'every answer. This one is written for you. OmniTrackr already knows what you\'ve watched, read, played '
        'and listened to, and what you thought of it, because you track it here. The quiz turns that into ten '
        'questions with answers that are actually true, then hands the link to the people who think they know '
        'you.</p>'
        '<h3>The kinds of question</h3>'
        '<p><strong>Which did you rate higher?</strong> Two titles from the same shelf, at least a point and a '
        'half apart, so it\'s never a coin flip between a 7 and a 7.5.</p>'
        '<p><strong>Which of these four did you rate highest, or lowest?</strong> One clear favourite (or one '
        'clear dud) against three that scored well away from it.</p>'
        '<p><strong>What did you think of it?</strong> One title and four answers:</p>'
        f'<ul class="km-guide__list">{feelings}</ul>'
        '<p><strong>Have you finished it?</strong> Something from your library, done or still waiting. This is '
        'the one that catches people out, because everyone assumes you finished the show you never stop talking '
        'about.</p>'
        '<p><strong>Which one isn\'t in your library?</strong> Three titles you track and one well-known title you '
        'don\'t. The stranger comes from our Essential 100 lists, so it\'s always something people have heard '
        'of.</p>'
        '<p><strong>What do you have the most of, and how many have you finished?</strong> Two questions about the '
        'shape of your library as a whole.</p>'
        '<h3>What it can see</h3>'
        '<p>The quiz only reads shelves you show in your library and haven\'t made private. Reviews and notes are '
        'never used. The questions are fixed when you make the quiz, so if you rate something differently '
        'tomorrow the answers don\'t change under someone halfway through. If you want questions that match your '
        'library today, ask for a new set. That clears the board, so people play the new set from zero.</p>'
        '<h3>Before you send it</h3>'
        '<p>You see every question and its answer first. Take out any you don\'t want people to see, as long as '
        f'{km.QUESTIONS_KEEP_MIN} or more are left and nobody has played yet. You can also change the name people '
        'see on the quiz. It starts as your username, but "Mum" or your first name reads better in a family '
        'chat.</p>'
        '<h3>The board</h3>'
        '<p>When someone finishes, they add their name and their score goes on your board, highest first. Ties '
        'share a place. People without an account type a name; members show up under their username and can '
        'play each quiz once. You get a note on the bell when a new score comes in. You can hide a score, which '
        'takes it off the public board but keeps it on yours, or remove it completely.</p>'
        '<h3>Questions people ask</h3>'
        '<dl class="km-faq">'
        '<dt>Do my friends need an account?</dt><dd>No. They open the link, play, and type a name for the board. '
        'If they want a quiz of their own, that part needs a free account, because the questions come from a '
        'library.</dd>'
        '<dt>How big does my library need to be?</dt><dd>About ten rated titles is enough for a full quiz. Rated '
        'titles from two or three different shelves make the best mix. The <a href="/taste-quiz">one-minute taste '
        'quiz</a> is the fastest way to rate a batch at once.</dd>'
        '<dt>Can people cheat?</dt><dd>A determined cousin could. It\'s a party game, not an exam. If a score looks '
        'wrong, remove it.</dd>'
        '<dt>Can I turn the link off?</dt><dd>Yes, at any time. Turning it back on makes a new link, so the old '
        'one stops working.</dd>'
        '<dt>Does it cost anything?</dt><dd>No. The quiz, like the rest of OmniTrackr, is free.</dd></dl>'
        '</section>')


# ------------------------------------------------------------------ pages

@router.get("/know-me", include_in_schema=False)
def know_me_page(request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    if user is None:
        back = quote("/know-me", safe="")
        content = (
            '<header class="hero km-hero"><p class="eyebrow">TASTE QUIZ FOR FRIENDS</p>'
            '<h1>How well do they know your taste?</h1>'
            '<p>Make a ten-question quiz from the films, shows, books and games you track. Send it to family over '
            'the holidays and see who actually knows what you like.</p>'
            '<div class="km-hero__actions">'
            f'<a class="button" rel="nofollow" href="/?next={back}#signup" data-km-signup>Make mine, free</a>'
            '<a class="button button--ghost" href="#try">Try Maya\'s first</a></div></header>'
            f'<section class="km-intro" aria-label="How it works">{STEPS}</section>'
            '<section class="km-try" id="try" aria-labelledby="kmTryTitle">'
            '<h2 id="kmTryTitle">Try one: how well do you know Maya?</h2>'
            '<p class="km-hint">Maya is made up, but her quiz was written by the same code that writes yours, from a '
            'sample library of 21 titles.</p>'
            + _player("sample", km.SAMPLE_NAME, km.sample_questions(), member=False)
            + '</section>' + _guide())
        return _shell(TITLE, "/know-me", content, member=False, indexable=True, structured_data={
            "@context": "https://schema.org", "@type": "WebPage", "name": TITLE, "description": DESCRIPTION,
            "url": "https://omnitrackr.xyz/know-me", "inLanguage": "en-US",
            "publisher": {"@type": "Organization", "name": "OmniTrackr", "url": "https://omnitrackr.xyz/"},
        })
    quiz = km.mine(db, user.id)
    if quiz is None:
        content = _maker(db, user)
    else:
        content = _manager(db, quiz)
        km.seen(db, quiz)
        db.commit()
    response = _shell("Your taste quiz", "/know-me", content, member=True, indexable=True)
    _private(response)
    return response


def _question_list(questions: list[dict], *, removable: bool) -> str:
    items = []
    for index, question in enumerate(questions):
        options = "".join(
            f'<li class="{"km-answer" if i == question["answer"] else ""}">{_e(option["label"])}'
            + (' <span class="km-answer__mark">answer</span>' if i == question["answer"] else "") + '</li>'
            for i, option in enumerate(question["options"]))
        remove = (f'<button type="button" class="km-link-button" data-km-drop="{index}">Take this one out</button>'
                  if removable else "")
        items.append(f'<li class="km-preview__item"><p class="km-preview__prompt">{_e(question["prompt"])}</p>'
                     f'<ul class="km-preview__options">{options}</ul>{remove}</li>')
    return f'<ol class="km-preview">{"".join(items)}</ol>'


def _maker(db: Session, user) -> str:
    questions, seed = km.draft(db, user)
    hero = ('<header class="hero km-hero km-hero--member"><p class="eyebrow">TASTE QUIZ FOR FRIENDS</p>'
            '<h1>How well do they know your taste?</h1>'
            '<p>Your quiz is written from your own library. Check the questions, pick the name people see, and get a '
            'link to send.</p></header>')
    if len(questions) < km.QUESTIONS_MIN:
        return (hero + '<section class="km-card km-short"><h2>A few more ratings first</h2>'
                f'<p>We could only write {len(questions)} good questions from your library so far, and a quiz needs '
                f'{km.QUESTIONS_MIN}. Most questions compare scores, so rated titles are what count. About ten, '
                'from two or three shelves, is plenty.</p>'
                '<div class="km-row"><a class="button" href="/taste-quiz">Rate a batch in a minute</a>'
                '<a class="button button--ghost" href="/app">Open my library</a></div></section>' + _guide())
    named = km.named(questions, user.username)
    return (hero
            + '<section class="km-card km-make" id="make" aria-labelledby="kmMakeTitle">'
            '<h2 id="kmMakeTitle">Your questions</h2>'
            '<p class="km-hint">Only you can see the answers. Don\'t like the mix? '
            '<a href="/know-me">Shuffle for a different set</a>.</p>'
            + _question_list(named, removable=False)
            + f'<form class="km-form" data-km-make data-seed="{int(seed)}" novalidate>'
            '<div class="km-field"><label for="kmName">Name people see on the quiz</label>'
            f'<input id="kmName" name="name" type="text" maxlength="{km.NAME_MAX}" value="{_e(user.username)}" '
            'autocomplete="nickname"><p class="km-hint">Your first name or "Mum" reads better in a family chat than '
            'a username.</p></div>'
            '<div class="km-row"><button class="button" type="submit">Make my quiz and get the link</button></div>'
            '<p class="km-status" data-km-status role="status" aria-live="polite"></p></form></section>'
            + _guide())


def _manager(db: Session, quiz) -> str:
    view = km.owner_view(db, quiz)
    stats = view["stats"]
    played = stats["plays"]
    summary = ("Nobody has played yet." if not played else
               f'{km.plural(played, "person has", "people have")} played. The best score is {stats["best"]} of '
               f'{stats["total"]} and the average is {km.score_text(stats["average"])}.')
    if view["url"]:
        share = ('<section class="km-card km-share" id="share" aria-labelledby="kmShareTitle">'
                 '<h2 id="kmShareTitle">Send it</h2>'
                 '<p>Anyone with this link can play. Group chats show a picture card with your name on it.</p>'
                 f'<div class="km-share__row"><input class="km-share__url" type="text" readonly value="{_e(view["url"])}" '
                 'aria-label="Your quiz link" data-km-url>'
                 '<button class="button" type="button" data-km-copy>Copy link</button>'
                 '<button class="button button--ghost" type="button" data-km-share hidden>Share…</button></div>'
                 f'<p class="km-row"><a href="{_e(view["path"])}">See it the way they will</a></p>'
                 '<p class="km-status" data-km-status role="status" aria-live="polite"></p></section>')
    else:
        share = ('<section class="km-card km-share" id="share"><h2>Send it</h2>'
                 '<p>The link is off, so nobody can play. Turning it on makes a new link.</p>'
                 '<div class="km-row"><button class="button" type="button" data-km-link="on">Turn the link on</button>'
                 '</div><p class="km-status" data-km-status role="status" aria-live="polite"></p></section>')
    removable = played == 0 and len(view["questions"]) > km.QUESTIONS_KEEP_MIN
    return (
        '<header class="hero km-hero km-hero--member"><p class="eyebrow">TASTE QUIZ FOR FRIENDS</p>'
        f'<h1>How well do they know {_e(quiz.name)}?</h1><p>{_e(summary)}</p></header>'
        f'<div class="km-app" id="knowMeApp">{share}'
        '<section class="km-card" id="board" aria-labelledby="kmBoardTitle"><h2 id="kmBoardTitle">Your board</h2>'
        + _board_html(view["board"], owner=True, total=stats["total"])
        + '<p class="km-status" data-km-board-status role="status" aria-live="polite"></p></section>'
        '<section class="km-card" id="questions" aria-labelledby="kmQuestionsTitle">'
        '<h2 id="kmQuestionsTitle">The questions</h2>'
        + ('<p class="km-hint">People have played, so these are fixed now. A new set clears the board.</p>'
           if played else '<p class="km-hint">Take out any you\'d rather not ask. Once someone plays, they\'re '
                          'fixed.</p>')
        + (f'<p class="km-hint">{km.plural(view["closed"], "question is", "questions are")} about a shelf you\'ve '
           'hidden or made private since, so players don\'t see '
           + ("it" if view["closed"] == 1 else "them") + '. A new set leaves that shelf out.</p>'
           if view["closed"] else "")
        + _question_list(view["questions"], removable=removable)
        + '<p class="km-status" data-km-questions-status role="status" aria-live="polite"></p></section>'
        '<section class="km-card km-settings" id="settings" aria-labelledby="kmSettingsTitle">'
        '<h2 id="kmSettingsTitle">Settings</h2>'
        '<form class="km-form km-rename" data-km-rename novalidate><div class="km-field">'
        '<label for="kmRename">Name people see on the quiz</label>'
        f'<div class="km-share__row"><input id="kmRename" name="name" type="text" maxlength="{km.NAME_MAX}" '
        f'value="{_e(quiz.name)}"><button class="button button--ghost" type="submit">Save name</button></div></div>'
        '</form>'
        '<div class="km-row">'
        f'<button class="button button--ghost" type="button" data-km-new data-seed="0">New set of questions</button>'
        + ('<button class="button button--ghost" type="button" data-km-link="off">Turn the link off</button>'
           if view["url"] else "")
        + '<button class="button button--ghost km-danger" type="button" data-km-delete>Delete the quiz</button></div>'
        '<p class="km-hint">A new set is written from your library as it is today. It clears the board.</p>'
        '<p class="km-status" data-km-settings-status role="status" aria-live="polite"></p></section></div>'
        + _guide())


@router.get("/know-me/q/{token}", include_in_schema=False)
def play_page(token: str, request: Request, user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    quiz = km.by_token(db, token)
    if quiz is None:
        return _message("Link not working", "This quiz isn't here",
                        "Whoever sent it may have turned the link off or made a new one. Ask them for the latest "
                        "link, or make your own.",
                        (("Make my own", "/know-me"), ("See what OmniTrackr does", "/about")))
    owner = user is not None and user.id == quiz.user_id
    live = km.live_questions(db, quiz)
    if not live:
        return _message("Quiz closed", "This quiz is closed for now",
                        "Every question was about a shelf its owner has since made private, so there's nothing to "
                        "play. Ask them for a new set, or make your own.",
                        (("Make my own", "/know-me"), ("See what OmniTrackr does", "/about")))
    if not owner and _person(request):
        db.query(models.KnowMeQuiz).filter(models.KnowMeQuiz.id == quiz.id).update(
            {models.KnowMeQuiz.opened: models.KnowMeQuiz.opened + 1}, synchronize_session=False)
        db.commit()
        if user is None:
            funnel.record("know_me_link_opened", request)
    stats = km.stats(db, quiz)
    questions = km.public_questions(km.named(live, quiz.name))
    played = None
    mine = km.play_of(db, quiz, user)
    if mine is not None:
        played = {"score": int(mine.score), "total": int(mine.total)}
    path = km.path_for(quiz)
    facts = [km.plural(stats["total"], "question")]
    if stats["plays"]:
        facts.append(f'{km.plural(stats["plays"], "person has", "people have")} played')
        facts.append(f'best score {stats["best"]} of {stats["total"]}')
    owner_note = ('<p class="km-owner-note">This is your quiz, the way other people see it. You can play it to '
                  'check, but your own score doesn\'t go on the board. <a href="/know-me">Back to your board</a></p>'
                  if owner else "")
    back = quote("/know-me", safe="")
    own_cta = "" if owner else (
        '<section class="km-card km-own" aria-labelledby="kmOwnTitle"><h2 id="kmOwnTitle">Make your own</h2>'
        '<p>OmniTrackr writes the questions from the films, shows, anime, games, books and music you track. Send '
        'yours back and find out how well they know you.</p>'
        '<div class="km-row">'
        + ('<a class="button" href="/know-me">Make my quiz</a>' if user is not None else
           f'<a class="button" rel="nofollow" href="/?next={back}#signup" data-km-signup>Make mine, free</a>'
           '<a class="button button--ghost" href="/know-me">How it works</a>')
        + '</div></section>')
    content = (
        f'<article class="km-app km-shared" id="knowMeApp">{owner_note}'
        '<header class="hero km-hero km-hero--play"><p class="eyebrow">TASTE QUIZ</p>'
        f'<h1>How well do you know {_e(quiz.name)}\'s taste?</h1>'
        f'<p class="km-facts">{_e(" · ".join(facts))}</p></header>'
        + _player("play", quiz.name, questions, token=quiz.token, member=user is not None, owner=owner, played=played)
        + '<section class="km-card" id="board" aria-labelledby="kmBoardTitle">'
        f'<h2 id="kmBoardTitle">{_e(quiz.name)}\'s board</h2>'
        + _board_html(km.board(db, quiz)) + '</section>' + own_cta + '</article>')
    card = km.card_facts(db, quiz)
    version = hashlib.sha256(json.dumps(card, sort_keys=True).encode()).hexdigest()[:10]
    from ..digest import app_url
    description = (f"{km.plural(stats['total'], 'question')} about {quiz.name}'s films, shows, books and games. "
                   "See how many you get right and where you land on the board.")
    response = _shell(f"How well do you know {quiz.name}'s taste?", path, content, member=user is not None,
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


@router.get("/know-me/q/{token}/card.png", include_in_schema=False)
def quiz_card(token: str, request: Request, db: Session = Depends(get_db)):
    """The image chat apps show for a quiz link."""
    quiz = km.by_token(db, token)
    if quiz is None:
        raise HTTPException(404, "This link doesn't work anymore")
    facts = km.card_facts(db, quiz)
    fingerprint = hashlib.sha256(json.dumps(facts, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    etag = f'"{fingerprint}"'
    headers = {"Cache-Control": "private, max-age=300", "ETag": etag, "X-Content-Type-Options": "nosniff",
               "X-Robots-Tag": "noindex"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    cache = _card_cache()
    key = ("know-me", quiz.id, fingerprint)
    png = cache.get(key)
    if png is None:
        from .. import know_me_card
        try:
            png = know_me_card.render(facts)
        except Exception:
            raise HTTPException(404, "Picture unavailable")
        cache.put(key, png)
    return Response(content=png, media_type="image/png", headers=headers)


# ------------------------------------------------------------------ API: the owner

def _own(db: Session, user) -> models.KnowMeQuiz:
    quiz = km.mine(db, user.id)
    if quiz is None:
        raise HTTPException(404, "You haven't made a quiz yet.")
    return quiz


@router.get("/api/know-me")
def my_quiz(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    quiz = km.mine(db, user.id)
    return {"quiz": km.owner_view(db, quiz) if quiz else None}


@router.post("/api/know-me")
def make_quiz(payload: Making, request: Request, response: Response, user=Depends(get_current_user),
              db: Session = Depends(get_db)):
    _private(response)
    try:
        quiz, new = km.make(db, user, name=payload.name, seed=payload.seed)
    except km.QuizError as error:
        db.rollback()
        _fail(error)
    db.commit()
    funnel.record("know_me_made" if new else "know_me_new_set", request)
    return {"new": new, "path": km.path_for(quiz), "url": km.url_for(quiz)}


@router.patch("/api/know-me")
def rename_quiz(request: Request, payload: Renaming, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    quiz = _own(db, user)
    try:
        km.rename(db, quiz, payload.name)
    except km.QuizError as error:
        db.rollback()
        _fail(error)
    db.commit()
    return {"name": quiz.name}


@router.delete("/api/know-me")
def delete_quiz(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    km.delete(db, _own(db, user))
    db.commit()
    return {"deleted": True}


@router.post("/api/know-me/link")
def link_on(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    quiz = _own(db, user)
    km.link(db, quiz, True)
    db.commit()
    return {"path": km.path_for(quiz), "url": km.url_for(quiz)}


@router.delete("/api/know-me/link")
def link_off(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    km.link(db, _own(db, user), False)
    db.commit()
    return {"path": None}


@router.delete("/api/know-me/questions/{index}")
def drop_question(request: Request, index: int, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    if not 0 <= index <= 50:
        raise HTTPException(404, "That question isn't on your quiz.")
    quiz = _own(db, user)
    try:
        km.drop_question(db, quiz, index)
    except km.QuizError as error:
        db.rollback()
        _fail(error)
    db.commit()
    return {"questions": len(km.questions_of(quiz))}


@router.patch("/api/know-me/plays/{play_id}")
def hide_play(request: Request, play_id: PositiveDatabaseId, payload: Hiding, response: Response, user=Depends(get_current_user),
              db: Session = Depends(get_db)):
    _private(response)
    try:
        km.set_hidden(db, _own(db, user), play_id, payload.hidden)
    except km.QuizError as error:
        _fail(error)
    db.commit()
    return {"hidden": payload.hidden}


@router.delete("/api/know-me/plays/{play_id}")
def remove_play(request: Request, play_id: PositiveDatabaseId, response: Response, user=Depends(get_current_user),
                db: Session = Depends(get_db)):
    _private(response)
    try:
        km.remove_play(db, _own(db, user), play_id)
    except km.QuizError as error:
        _fail(error)
    db.commit()
    return {"removed": True}


@router.get("/api/know-me/home")
def home_card(request: Request, response: Response, user=Depends(get_current_user), db: Session = Depends(get_db)):
    _private(response)
    return km.home(db, user)


# ------------------------------------------------------------------ API: playing

def _playable(db: Session, token: str) -> models.KnowMeQuiz:
    quiz = km.by_token(db, token)
    if quiz is None:
        raise HTTPException(404, "This quiz's link doesn't work anymore.")
    return quiz


@router.post("/api/know-me/q/{token}/check")
def check_answer(request: Request, token: str, payload: Checking, response: Response, db: Session = Depends(get_db)):
    _private(response)
    quiz = _playable(db, token)
    try:
        return km.check(quiz, payload.index, payload.choice, km.live_questions(db, quiz))
    except km.QuizError as error:
        _fail(error)


@router.post("/api/know-me/q/{token}/plays")
def finish_play(token: str, payload: Finishing, request: Request, response: Response,
                user=Depends(get_optional_current_user), db: Session = Depends(get_db)):
    _private(response)
    quiz = _playable(db, token)
    if (payload.website or "").strip():
        # Form bots fill every box. Answer like a real play so they learn nothing, and keep nothing.
        return {"score": 0, "total": len(km.live_questions(db, quiz)), "place": 1, "board": []}
    from ..visitor_identity import client_address
    try:
        play, place = km.finish(db, quiz, list(payload.choices), user=user, guest_name=payload.name,
                                address=client_address(request))
    except km.QuizError as error:
        db.rollback()
        _fail(error)
    db.commit()
    funnel.record("know_me_played" if user is not None else "know_me_played_guest", request)
    compared = km.beaten_by(db, quiz, int(play.score))
    return {"score": int(play.score), "total": int(play.total), "place": place, "id": play.id,
            "verdict": km.verdict(int(play.score), int(play.total), quiz.name), **compared,
            "board": km.board(db, quiz)}
