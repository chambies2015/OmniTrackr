"""
Helpers for serving HTML with a strict nonce-based Content Security Policy.
"""
from collections import OrderedDict
import hashlib
from html import escape
from html.parser import HTMLParser
import re
import secrets
import threading

from fastapi.responses import HTMLResponse


SCRIPT_SOURCES = (
    "'self'",
    "https://www.googletagmanager.com",
    "https://www.google-analytics.com",
    "https://pagead2.googlesyndication.com",
)


def build_csp(nonce: str | None = None, allow_inline_script: bool = False, allow_inline_style: bool = False) -> str:
    script_sources = list(SCRIPT_SOURCES)
    style_sources = ["'self'", "https://fonts.googleapis.com"]

    if nonce:
        script_sources.append(f"'nonce-{nonce}'")
        style_sources.append(f"'nonce-{nonce}'")
    if allow_inline_script:
        script_sources.append("'unsafe-inline'")
    if allow_inline_style:
        style_sources.append("'unsafe-inline'")

    return (
        "default-src 'self'; "
        f"script-src {' '.join(script_sources)}; "
        f"style-src {' '.join(style_sources)}; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: https: http:; "
        # Analytics hosts follow Google's GA4 CSP guide: hits go to regional *.google-analytics.com and
        # *.analytics.google.com endpoints, and with Google Signals to stats.g.doubleclick.net and www.google.com.
        # graphql.anilist.co: the Import Studio reads a member's public AniList lists from the browser.
        "connect-src 'self' https://*.google-analytics.com https://analytics.google.com https://*.analytics.google.com "
        "https://*.googletagmanager.com https://stats.g.doubleclick.net https://www.google.com "
        "https://graphql.anilist.co; "
        "frame-src https://www.google.com https://www.youtube-nocookie.com; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'; "
        "upgrade-insecure-requests;"
    )


def build_ad_csp(nonce: str) -> str:
    """Policy for public pages that load Google AdSense.

    Google supports only a strict, nonce-based CSP for AdSense: adsbygoogle.js
    loads further scripts, frames, and requests from domains that change over
    time (ad frames, ad quality checks, and the Privacy & messaging consent
    dialog). 'strict-dynamic' trusts what the nonced loader adds, while
    'unsafe-inline' and https: are fallbacks that modern browsers ignore.
    See https://support.google.com/adsense/answer/16283098.
    """
    return (
        "default-src 'self'; "
        f"script-src 'nonce-{nonce}' 'unsafe-inline' 'unsafe-eval' 'strict-dynamic' https: http:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: https: http:; "
        "connect-src 'self' https:; "
        "frame-src https:; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'; "
        "upgrade-insecure-requests;"
    )


AD_LOADER_TAG = '<script src="/static/ad-loader.js"'
# What secrets.token_urlsafe gives; any other nonce is parsed in directly, never swapped in.
_URL_SAFE = re.compile(r"[A-Za-z0-9_-]+")


def _safe_style_declarations(style: str) -> str | None:
    declarations = style.replace("\x00", "").strip()
    lower_declarations = declarations.lower()
    if (
        "<" in declarations
        or ">" in declarations
        or "{" in declarations
        or "}" in declarations
        or "</style" in lower_declarations
        or "<script" in lower_declarations
        or "</script" in lower_declarations
    ):
        return None
    return declarations


class _CSPHTMLTransformer(HTMLParser):
    def __init__(self, nonce: str, add_nonces: bool = True, extract_styles: bool = True,
                 nonce_external_scripts: bool = False):
        super().__init__(convert_charrefs=False)
        self.nonce = nonce
        self.nonce_external_scripts = nonce_external_scripts
        self.add_nonces = add_nonces
        self.extract_styles = extract_styles
        self.output: list[str] = []
        self.styles: dict[str, str] = {}
        self.style_block_inserted = False

    def class_name_for(self, style: str) -> str:
        if style not in self.styles:
            self.styles[style] = f"csp-style-{len(self.styles) + 1}"
        return self.styles[style]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.output.append(self.render_start_tag(tag, attrs))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.output.append(self.render_start_tag(tag, attrs, self_closing=True))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "head":
            self.inject_style_block()
        self.output.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        self.output.append(data)

    def handle_entityref(self, name: str) -> None:
        self.output.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self.output.append(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        self.output.append(f"<!--{data}-->")

    def handle_decl(self, decl: str) -> None:
        self.output.append(f"<!{decl}>")

    def handle_pi(self, data: str) -> None:
        self.output.append(f"<?{data}>")

    def close(self) -> None:
        super().close()
        self.inject_style_block()

    def has_attr(self, attrs: list[tuple[str, str | None]], name: str) -> bool:
        return any(attr_name.lower() == name for attr_name, _ in attrs)

    def render_start_tag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
        self_closing: bool = False,
    ) -> str:
        normalized_tag = tag.lower()
        rendered_attrs: list[tuple[str, str | None]] = []
        generated_class = None

        for attr_name, attr_value in attrs:
            normalized_attr_name = attr_name.lower()
            if self.extract_styles and normalized_tag != "style" and normalized_attr_name == "style":
                if attr_value is not None:
                    safe_style = _safe_style_declarations(attr_value)
                    if safe_style:
                        generated_class = self.class_name_for(safe_style)
                continue
            rendered_attrs.append((attr_name, attr_value))

        if generated_class:
            rendered_attrs = self.add_or_extend_class(rendered_attrs, generated_class)

        should_nonce = (
            self.add_nonces
            and not self.has_attr(rendered_attrs, "nonce")
            and (
                normalized_tag == "style"
                or (normalized_tag == "script" and (
                    self.nonce_external_scripts or not self.has_attr(rendered_attrs, "src")
                ))
            )
        )
        if should_nonce:
            rendered_attrs.append(("nonce", self.nonce))

        suffix = " />" if self_closing else ">"
        return f"<{tag}{self.render_attrs(rendered_attrs)}{suffix}"

    def add_or_extend_class(
        self,
        attrs: list[tuple[str, str | None]],
        generated_class: str,
    ) -> list[tuple[str, str | None]]:
        for index, (attr_name, attr_value) in enumerate(attrs):
            if attr_name.lower() == "class":
                existing_classes = (attr_value or "").strip()
                combined_classes = f"{existing_classes} {generated_class}".strip()
                attrs[index] = (attr_name, combined_classes)
                return attrs
        attrs.append(("class", generated_class))
        return attrs

    def render_attrs(self, attrs: list[tuple[str, str | None]]) -> str:
        rendered = []
        for attr_name, attr_value in attrs:
            if attr_value is None:
                rendered.append(f" {escape(attr_name, quote=True)}")
            else:
                rendered.append(f' {escape(attr_name, quote=True)}="{escape(attr_value, quote=True)}"')
        return "".join(rendered)

    def style_block(self) -> str:
        if not self.styles:
            return ""
        style_rules = "\n".join(f".{class_name} {{{style}}}" for style, class_name in self.styles.items())
        return f'<style nonce="{escape(self.nonce, quote=True)}">\n{style_rules}\n</style>\n'

    def inject_style_block(self) -> None:
        if self.style_block_inserted:
            return
        block = self.style_block()
        if block:
            self.output.append(block)
            self.style_block_inserted = True


def _transform(html: str, nonce: str, add_nonces: bool, extract_styles: bool, nonce_external_scripts: bool) -> str:
    transformer = _CSPHTMLTransformer(
        nonce, add_nonces=add_nonces, extract_styles=extract_styles,
        nonce_external_scripts=nonce_external_scripts,
    )
    transformer.feed(html)
    transformer.close()
    return "".join(transformer.output)


# Every HTML response is parsed once to give its inline scripts and styles a fresh
# nonce. Most pages are the same text on every request (guides, trackers, the
# changelog), and parsing a long one took tens of milliseconds each time. So the
# parse is done once with a stand-in nonce and kept; each request then swaps its own
# nonce in for the stand-in. The nonce is only ever written as-is into attribute
# values (it is URL-safe text, which escaping leaves alone), so the swapped copy is
# exactly what parsing with the real nonce gives.
_STAND_IN = "cspnonce" + secrets.token_hex(16)
# Kept as UTF-8: one curly quote makes Python hold a whole page at two bytes a character.
_CACHE_BYTES = 8 * 1024 * 1024
_CACHE_ENTRY_LIMIT = 2 * 1024 * 1024
_cache: "OrderedDict[tuple, bytes]" = OrderedDict()
_cache_size = 0
_cache_lock = threading.Lock()


def clear_transform_cache() -> None:
    global _cache_size
    with _cache_lock:
        _cache.clear()
        _cache_size = 0


def transform_html_for_csp(html: str, nonce: str, add_nonces: bool = True, extract_styles: bool = True,
                           nonce_external_scripts: bool = False) -> str:
    flags = (bool(add_nonces), bool(extract_styles), bool(nonce_external_scripts))
    if len(html) > _CACHE_ENTRY_LIMIT or _STAND_IN in html or not _URL_SAFE.fullmatch(nonce or ""):
        return _transform(html, nonce, *flags)
    key = (hashlib.blake2b(html.encode("utf-8", "surrogatepass"), digest_size=20).digest(), len(html), flags)
    with _cache_lock:
        cached = _cache.get(key)
        if cached is not None:
            _cache.move_to_end(key)
    if cached is not None:
        page = cached.decode("utf-8", "surrogatepass")
    else:
        page = _transform(html, _STAND_IN, *flags)
        _remember(key, page.encode("utf-8", "surrogatepass"))
    return page.replace(_STAND_IN, nonce)


def _remember(key: tuple, value: bytes) -> None:
    global _cache_size
    size = len(value)
    with _cache_lock:
        if key in _cache:
            return
        _cache[key] = value
        _cache_size += size
        while _cache_size > _CACHE_BYTES and _cache:
            _, dropped = _cache.popitem(last=False)
            _cache_size -= len(dropped)


def add_nonce_to_inline_tags(html: str, nonce: str) -> str:
    return transform_html_for_csp(html, nonce, add_nonces=True, extract_styles=False)


def extract_inline_styles(html: str, nonce: str) -> str:
    return transform_html_for_csp(html, nonce, add_nonces=False, extract_styles=True)


def nonce_html_response(
    html: str,
    status_code: int = 200,
    allow_inline_style: bool = False,
    allow_inline_script: bool = False,
) -> HTMLResponse:
    nonce = secrets.token_urlsafe(16)
    if AD_LOADER_TAG in html and not allow_inline_script:
        # Under 'strict-dynamic' only nonced scripts run, so every script tag
        # on an ad page carries the nonce, including same-origin files.
        return HTMLResponse(
            transform_html_for_csp(html, nonce, nonce_external_scripts=True),
            status_code=status_code,
            headers={"Content-Security-Policy": build_ad_csp(nonce)},
        )
    return HTMLResponse(
        transform_html_for_csp(html, nonce),
        status_code=status_code,
        headers={
            "Content-Security-Policy": build_csp(
                nonce=nonce,
                allow_inline_script=allow_inline_script,
                allow_inline_style=allow_inline_style,
            )
        },
    )


def strict_html_response(html: str, status_code: int = 200) -> HTMLResponse:
    return nonce_html_response(html, status_code=status_code)
