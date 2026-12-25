"""Keeps the web process inside its memory limit (512 MB on Render's smaller plans).

Three things live here:

- tune_allocator() tells the C library to hand freed memory back to the system. By
  default glibc keeps a separate heap for every busy thread, and FastAPI answers plain
  functions on up to 40 threads, so memory from finished requests piled up in dozens of
  half-empty heaps and the process only ever grew.
- PictureGateMiddleware and picture_slot() let a couple of pictures be drawn at once.
  A share card or story takes 20 MB or more while it is drawn, and a link posted in a
  group chat is fetched by many apps in the same second.
- MemoryLogMiddleware writes a line to the log when the process reaches a new high, with
  the kind of page that was being answered, so a restart can be traced afterwards.
"""
import asyncio
import ctypes
import os
import platform
import re
from contextlib import asynccontextmanager
from weakref import WeakKeyDictionary

# mallopt() parameter numbers from glibc's malloc.h, with the environment variable that
# sets the same thing. A variable set on the server wins over the value here.
_MALLOC_SETTINGS = (
    (-8, "MALLOC_ARENA_MAX", 2),
    (-3, "MALLOC_MMAP_THRESHOLD_", 128 * 1024),  # Bigger blocks are returned as soon as they are freed.
    (-1, "MALLOC_TRIM_THRESHOLD_", 128 * 1024),
)

PICTURES_AT_ONCE = 2
# Drawn pictures all sit below a page (/recap/<token>/story.png); files served from disk don't.
_PICTURE_PATH = re.compile(r"^/(?!static/)[^/]+/.+\.(?:png|jpg)$")

LOG_FROM_MB = 300
LOG_STEP_MB = 20


def tune_allocator() -> bool:
    """Apply the settings above; True when they took. Call before the first thread starts."""
    if platform.libc_ver()[0] != "glibc":
        return False
    try:
        mallopt = ctypes.CDLL(None).mallopt
        mallopt.argtypes, mallopt.restype = (ctypes.c_int, ctypes.c_int), ctypes.c_int
        return all([mallopt(number, value) == 1 for number, name, value in _MALLOC_SETTINGS if not os.getenv(name)])
    except (AttributeError, OSError):
        return False


_picture_gates: "WeakKeyDictionary" = WeakKeyDictionary()


@asynccontextmanager
async def picture_slot():
    """Hold one of the PICTURES_AT_ONCE places for work that decodes or draws a picture."""
    loop = asyncio.get_running_loop()
    gate = _picture_gates.get(loop)  # One per event loop: tests run several.
    if gate is None:
        gate = _picture_gates[loop] = asyncio.Semaphore(PICTURES_AT_ONCE)
    async with gate:
        yield


class PictureGateMiddleware:
    """Draw at most PICTURES_AT_ONCE share pictures at a time; the rest wait on the event loop.

    The place is given back when the answer starts, so a slow download doesn't hold it.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET" or not _PICTURE_PATH.match(scope["path"]):
            await self.app(scope, receive, send)
            return
        slot = picture_slot()
        await slot.__aenter__()
        held = True

        async def release():
            nonlocal held
            if held:
                held = False
                await slot.__aexit__(None, None, None)

        async def send_and_release(message):
            if message["type"] == "http.response.start":
                await release()
            await send(message)

        try:
            await self.app(scope, receive, send_and_release)
        finally:
            await release()


def resident_mb() -> int:
    """Memory the process holds right now, in MB (0 where /proc doesn't exist)."""
    try:
        with open("/proc/self/statm", "rb") as statm:
            return int(statm.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // (1024 * 1024)
    except (OSError, ValueError, IndexError):
        return 0


class MemoryLogMiddleware:
    """One log line each time the process passes its last high by LOG_STEP_MB."""

    def __init__(self, app):
        self.app = app
        self.high = LOG_FROM_MB - LOG_STEP_MB

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        before = resident_mb()
        try:
            await self.app(scope, receive, send)
        finally:
            now = resident_mb()
            if now >= self.high + LOG_STEP_MB:
                self.high = now
                # The route's pattern, not the address: share links carry private tokens.
                page = getattr(scope.get("route"), "path", None) or "/" + scope["path"].split("/")[1]
                print(f"Memory: new high of {now} MB (was {before} MB when this request began), "
                      f"after {scope['method']} {page}", flush=True)
