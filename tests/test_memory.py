"""Memory limits: pictures drawn a few at a time, page caches kept small, new highs logged."""
import asyncio

import pytest

from app import csp, memory


async def _receive():
    return {"type": "http.request", "body": b"", "more_body": False}


async def _discard(message):
    pass


def _scope(path, method="GET"):
    return {"type": "http", "method": method, "path": path, "headers": []}


def _most_at_once(path, requests=8, method="GET"):
    running = most = 0

    async def app(scope, receive, send):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def run():
        gate = memory.PictureGateMiddleware(app)
        await asyncio.gather(*[gate(_scope(path, method), _receive, _discard) for _ in range(requests)])

    asyncio.run(run())
    return most


@pytest.mark.parametrize("path", [
    "/recap/abc123/story.png", "/top-nine/abc123/post.jpg", "/u/dan/card.png", "/u/dan/widget/stats.png",
    "/predictions/abc123/calls/4.jpg", "/api/year-in-review/2026/card.png",
])
def test_share_pictures_are_drawn_two_at_a_time(path):
    assert _most_at_once(path) == memory.PICTURES_AT_ONCE


@pytest.mark.parametrize("path", ["/", "/about", "/omnitrackr_vortex.png", "/static/icons/icon-512.png", "/recap/abc123"])
def test_other_requests_are_not_held_back(path):
    assert _most_at_once(path) == 8


def test_a_slow_download_does_not_hold_a_drawing_place():
    async def run():
        finish = asyncio.Event()
        started = 0

        async def app(scope, receive, send):
            nonlocal started
            await send({"type": "http.response.start", "status": 200, "headers": []})
            started += 1
            await finish.wait()

        gate = memory.PictureGateMiddleware(app)
        tasks = [asyncio.create_task(gate(_scope("/recap/a/card.png"), _receive, _discard)) for _ in range(6)]
        await asyncio.sleep(0.05)
        assert started == 6
        finish.set()
        await asyncio.gather(*tasks)

    asyncio.run(run())


def test_a_failed_picture_gives_its_place_back():
    async def run():
        async def broken(scope, receive, send):
            raise RuntimeError("no picture")

        gate = memory.PictureGateMiddleware(broken)
        for _ in range(memory.PICTURES_AT_ONCE + 2):
            with pytest.raises(RuntimeError):
                await asyncio.wait_for(gate(_scope("/recap/a/card.png"), _receive, _discard), 1)

    asyncio.run(run())


def test_new_highs_are_logged_once_without_the_address(monkeypatch, capsys):
    sizes = iter([200, 350, 350, 355, 355, 400])
    monkeypatch.setattr(memory, "resident_mb", lambda: next(sizes))

    class Route:
        path = "/recap/{token}"

    async def app(scope, receive, send):
        scope["route"] = Route

    async def run():
        log = memory.MemoryLogMiddleware(app)
        for _ in range(3):
            await log(_scope("/recap/secret-token"), _receive, _discard)

    asyncio.run(run())
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert "350 MB" in lines[0] and "400 MB" in lines[1]
    assert "/recap/{token}" in lines[0] and "secret-token" not in "".join(lines)


def test_page_cache_counts_bytes_and_keeps_every_character():
    csp.clear_transform_cache()
    page = "<p>\u201cCaf\u00e9\u201d \u65e5\u672c \U0001f3ac \ud800</p>"
    first = csp.transform_html_for_csp(page, "abc")
    assert csp.transform_html_for_csp(page, "abc") == first == csp._transform(page, "abc", True, True, False)
    assert csp._cache_size == sum(len(value) for value in csp._cache.values()) > len(first)
    csp.clear_transform_cache()
