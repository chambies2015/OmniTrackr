"""Addresses people type by hand that have no page of their own.

Someone who types omnitrackr.xyz/login or /privacy-policy used to land on the
404 page. These send them where they meant to go instead. None of the
addresses is in the sitemap, and the sign-in ones are temporary redirects
because the sign-in card lives on the homepage behind a #fragment.
"""
from fastapi import APIRouter
from fastapi.responses import RedirectResponse

router = APIRouter(include_in_schema=False)

# Sign-in and sign-up live on the homepage card; auth.js opens the right form
# from the fragment, and a signed-in member just gets their home screen.
SIGN_IN = {path: "/#login" for path in ("/login", "/log-in", "/signin", "/sign-in")}
SIGN_UP = {path: "/#signup" for path in ("/signup", "/sign-up", "/register", "/join")}

# Common spellings of pages that exist under a shorter name.
PAGES = {
    "/privacy-policy": "/privacy",
    "/terms-of-service": "/terms",
    "/terms-and-conditions": "/terms",
    "/tos": "/terms",
    "/contact-us": "/contact",
    "/about-us": "/about",
    "/help": "/faq",
    "/home": "/",
    "/dashboard": "/",
}

ALIASES = {**SIGN_IN, **SIGN_UP, **PAGES}


def _redirect_to(target: str, permanent: bool):
    async def endpoint() -> RedirectResponse:
        return RedirectResponse(target, status_code=301 if permanent else 302)
    return endpoint


for _path, _target in ALIASES.items():
    router.add_api_route(_path, _redirect_to(_target, _path in PAGES), methods=["GET"])
