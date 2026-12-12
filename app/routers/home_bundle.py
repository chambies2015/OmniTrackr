"""The signed-in home's start-up requests, answered in one response.

The home page asks for about fifty small JSON answers on every visit (one or more
per card). home-prefetch.js used to send each of them on its own as the page loaded.
On a phone that meant fifty requests, each with the session cookie and headers going
up a slow uplink, queued six at a time on an HTTP/1.1 connection, and fifty trips
through the server's middleware before any card had its data.

GET /api/home/bundle?a=<address>&a=<address>... runs those same requests inside the
server, a few at a time, and streams each answer back as one line of JSON as soon as
it is ready:

    {"a": "/api/streaming", "s": 200, "t": "application/json", "b": "<body text>"}

Each address goes through the whole app exactly as if the browser had asked for it
(same cookie and token, same middleware, same rate limits), so every endpoint keeps
its own checks and nothing about what a card shows can change. Only a fixed list of
home addresses can be asked for, only with GET, and never this address itself.

The page treats the bundle as a head start, not a promise: an answer that is missing,
not a 2xx, or arrives after the stream broke is fetched again on its own, the way
it was before the bundle existed.
"""
from __future__ import annotations

import asyncio
import json
from typing import Iterable
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.datastructures import Headers

from .. import auth
from ..dependencies import get_db, oauth2_scheme, session_scope, session_user

router = APIRouter(tags=["home"])

BUNDLE_PATH = "/api/home/bundle"
# Marks a request made from inside a bundle, so a bundle can never ask for another.
INNER_HEADER = b"x-omnitrackr-home-bundle"

# The paths home-prefetch.js may ask for (query strings are free). Keep in step with
# ADDRESSES there; tests/test_home_bundle.py checks the two agree.
ALLOWED_PATHS = frozenset({
    "/library/page/movies",
    "/statistics/pulse/",
    "/statistics/today/",
    "/api/streaming",
    "/api/together",
    "/api/break/home",
    "/api/swaps",
    "/api/year-in-review-so-far",
    "/friends",
    "/api/site-stats/access",
    "/api/for-you/picks",
    "/api/for-you/starter-picks",
    "/api/for-you/coming-up",
    "/api/goals",
    "/api/friend-feed",
    "/api/review-inbox",
    "/api/challenge",
    "/api/seasonal/current",
    "/activity/on-this-day/",
    "/api/new-year-challenge",
    "/api/awards/card",
    "/api/advent-calendar",
    "/notifications/count",
    "/api/friend-recs/inbox",
    "/account/tab-visibility",
    "/custom-tabs/",
    "/account/privacy",
    "/statistics/insights/",
    "/api/for-you/first-week",
    "/next-up/",
    "/statistics/home/",
    "/api/week-one",
    "/api/backlog-draw",
    "/api/your-week",
    "/api/winter-quests",
    "/api/rankings/card",
    "/api/recommend-me/home",
    "/api/taste-match/friends",
    "/api/supporter",
    "/library/tags",
    "/library/views/movies",
    "/library/recommenders",
    "/api/time-capsule/home",
    "/api/know-me/home",
    "/api/weekly-question/home",
    "/api/shelf-reset/home",
    "/api/yearbook/home",
    "/next-up/suggestions",
    "/api/bingo",
    "/api/year-in-review-season",
})

MAX_ADDRESSES = 64
MAX_ADDRESS_LENGTH = 300
# Answers worked on at once. The browser used to send six at a time over HTTP/1.1;
# this keeps the same pressure on the database gate and the thread pool.
PARALLEL = 6
# An answer that takes longer than this is left for the page to fetch on its own.
ANSWER_SECONDS = 20.0

# Request headers an inner request carries over from the bundle request. Everything an
# endpoint, a rate limit or the bot filter reads; never Accept-Encoding (inner answers
# stay plain text) or conditional/range headers.
CARRIED_HEADERS = frozenset({
    b"host", b"cookie", b"authorization", b"user-agent", b"accept-language",
    b"x-forwarded-for", b"x-forwarded-proto", b"x-real-ip", b"cf-connecting-ip",
    b"true-client-ip", b"forwarded", b"origin", b"referer",
    b"sec-fetch-site", b"sec-fetch-mode", b"sec-fetch-dest", b"sec-ch-ua", b"sec-ch-ua-mobile",
    b"sec-ch-ua-platform",
})


def allowed_address(address: str) -> bool:
    if not isinstance(address, str) or not address or len(address) > MAX_ADDRESS_LENGTH:
        return False
    if not address.startswith("/") or address.startswith("//") or "\\" in address or "#" in address:
        return False
    if any(ord(ch) < 0x21 or ord(ch) == 0x7F for ch in address):
        return False
    path = urlsplit(address).path
    return path in ALLOWED_PATHS


def clean_addresses(values: Iterable[str]) -> list[str]:
    """The asked-for addresses that may be answered, once each, in the order asked."""
    seen: set[str] = set()
    found: list[str] = []
    for value in values:
        if value in seen or not allowed_address(value):
            continue
        seen.add(value)
        found.append(value)
        if len(found) >= MAX_ADDRESSES:
            break
    return found


def inner_scope(scope: dict, address: str) -> dict:
    parts = urlsplit(address)
    headers = [(name, value) for name, value in scope.get("headers", []) if name in CARRIED_HEADERS]
    headers.append((b"accept", b"application/json"))
    headers.append((INNER_HEADER, b"1"))
    inner = {
        "type": "http",
        "asgi": scope.get("asgi", {"version": "3.0"}),
        "http_version": scope.get("http_version", "1.1"),
        "method": "GET",
        "scheme": scope.get("scheme", "http"),
        "server": scope.get("server"),
        "client": scope.get("client"),
        "root_path": scope.get("root_path", ""),
        "path": parts.path,
        "raw_path": parts.path.encode("latin-1", "ignore"),
        "query_string": parts.query.encode("latin-1", "ignore"),
        "headers": headers,
        "state": {},
    }
    if "extensions" in scope:
        inner["extensions"] = {}
    return inner


async def run_inner(app, scope: dict, address: str) -> dict:
    """One address through the whole app; {"a", "s", "t", "b"} (status 0: it failed)."""
    status = 0
    content_type = ""
    chunks: list[bytes] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal status, content_type
        if message["type"] == "http.response.start":
            status = int(message["status"])
            content_type = Headers(raw=message.get("headers", [])).get("content-type", "")
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    try:
        await asyncio.wait_for(app(inner_scope(scope, address), receive, send), ANSWER_SECONDS)
    except Exception:
        # Starlette sends a 500 and then raises; a timeout sends nothing. Either way the
        # page fetches this one again on its own and sees whatever it would have seen.
        status = 0 if status in (0, 200) else status
    body = b"".join(chunks)
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        status, text = 0, ""
    return {"a": address, "s": status, "t": content_type, "b": text}


@router.get(BUNDLE_PATH)
async def home_bundle(request: Request):
    if request.headers.get(INNER_HEADER.decode()):
        raise HTTPException(status_code=404, detail="Not found")
    addresses = clean_addresses(request.query_params.getlist("a"))
    if not addresses:
        raise HTTPException(status_code=400, detail="Nothing to answer")

    # Signed in? Checked once here, with a session held only for the lookup, so the
    # inner requests are free to take every database slot they need.
    token = await oauth2_scheme(request)
    token_value = token or request.cookies.get(auth.AUTH_COOKIE_NAME)
    if not token_value:
        raise HTTPException(status_code=401, detail="Could not validate credentials")
    provider = request.app.dependency_overrides.get(get_db, get_db)
    async with session_scope(provider) as db:
        user, _ = await asyncio.to_thread(session_user, token_value, db)
    if user is None:
        raise HTTPException(status_code=401, detail="Could not validate credentials")

    app = request.app
    scope = dict(request.scope)

    async def lines():
        gate = asyncio.Semaphore(PARALLEL)
        done: asyncio.Queue = asyncio.Queue()

        async def one(address: str):
            async with gate:
                answer = await run_inner(app, scope, address)
            await done.put(answer)

        tasks = [asyncio.create_task(one(address)) for address in addresses]
        try:
            for _ in tasks:
                answer = await done.get()
                yield (json.dumps(answer, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        finally:
            for task in tasks:
                task.cancel()

    return StreamingResponse(
        lines(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "Vary": "Cookie, Authorization", "X-Accel-Buffering": "no"},
    )
