"""Answer HEAD for every page that answers GET.

FastAPI only registers the methods a route names, so a HEAD for /about,
/robots.txt or /sitemap.xml got 405 Method Not Allowed. Link checkers, uptime
monitors and some crawlers ask with HEAD first and read a 405 as a broken page.

A HEAD outside /api/ runs as a GET with the same headers (status, type,
length, caching) and an empty body. The scope carries HEAD_FLAG so funnel
counts skip it: a HEAD for a shared card isn't someone opening it. Site
traffic sits outside this middleware and still sees HEAD, which it never
counts.
"""
from __future__ import annotations

HEAD_FLAG = "omnitrackr.head"


def is_head(request) -> bool:
    try:
        return bool(request.scope.get(HEAD_FLAG))
    except Exception:
        return False


class HeadAsGetMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or scope.get("method") != "HEAD"
                or scope.get("path", "").startswith("/api/")):
            await self.app(scope, receive, send)
            return
        scope = {**scope, "method": "GET", HEAD_FLAG: True}
        finished = False

        async def head_send(message):
            nonlocal finished
            if message["type"] == "http.response.body":
                if finished or message.get("more_body", False):
                    return
                finished = True
                message = {"type": "http.response.body", "body": b"", "more_body": False}
            await send(message)

        await self.app(scope, receive, head_send)
