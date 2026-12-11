"""Pictures of a set of hot takes (app/hot_takes.py): a 1200x630 link preview and a 1080x1920 story.

Text only, no posters. The preview shows one take large (the hottest once enough people
have voted, the first until then) beside a thermometer for the whole set. The story lists
every take with its temperature so far, inside the area Instagram leaves clear of its bars.
"""
from __future__ import annotations

from io import BytesIO

from .top_nine_card import _background, _ink, _wrap

CARD_W, CARD_H = 1200, 630
STORY_W, STORY_H = 1080, 1920
SITE = "omnitrackr.xyz/hot-takes"

# bg top, bg bottom, card fill, line, text, soft text, accent (the flame), cool (agree)
PALETTES = {
    "ember": {"top": (58, 14, 10), "bottom": (18, 6, 8), "card": (78, 24, 16), "line": (120, 44, 28),
              "text": (255, 244, 236), "soft": (246, 190, 160), "accent": (255, 122, 48), "cool": (120, 200, 255)},
    "night": {"top": (20, 16, 44), "bottom": (8, 7, 20), "card": (34, 28, 70), "line": (60, 52, 110),
              "text": (246, 244, 255), "soft": (190, 184, 224), "accent": (255, 110, 90), "cool": (125, 211, 252)},
    "paper": {"top": (252, 246, 236), "bottom": (240, 228, 210), "card": (255, 252, 246), "line": (220, 204, 182),
              "text": (34, 26, 20), "soft": (110, 92, 76), "accent": (214, 64, 30), "cool": (37, 99, 235)},
}
# The thermometer runs from cool to hot as the share of "No way" answers climbs.
HEAT_RGB = ((96, 165, 250), (251, 191, 36), (251, 146, 60), (244, 63, 94), (220, 38, 38))


def _fonts():
    from .routers.profiles import _font
    return _font


def _palette(theme: str) -> dict:
    return PALETTES.get(theme) or PALETTES["ember"]


def _heat_colour(degrees) -> tuple:
    if degrees is None:
        return (150, 150, 160)
    return HEAT_RGB[min(4, int(degrees // 20))]


def _thermometer(draw, x: int, y: int, height: int, degrees, palette: dict, scale: float = 1.0) -> None:
    """A tube with a bulb at the bottom, filled to ``degrees`` (0-100) or empty when there's no answer yet."""
    tube_w = int(34 * scale)
    bulb = int(78 * scale)
    tube_top, tube_bottom = y, y + height - bulb // 2
    cx = x + bulb // 2
    colour = _heat_colour(degrees)
    draw.rounded_rectangle((cx - tube_w // 2, tube_top, cx + tube_w // 2, tube_bottom), radius=tube_w // 2,
                           fill=palette["card"], outline=palette["line"], width=max(2, int(3 * scale)))
    draw.ellipse((x, y + height - bulb, x + bulb, y + height), fill=colour, outline=palette["line"],
                 width=max(2, int(3 * scale)))
    if degrees is not None:
        inner = tube_bottom - tube_top - tube_w
        level = tube_bottom - int(inner * max(4, degrees) / 100) - tube_w // 2
        draw.rounded_rectangle((cx - tube_w // 2 + int(8 * scale), level, cx + tube_w // 2 - int(8 * scale),
                                tube_bottom + int(10 * scale)), radius=tube_w // 4, fill=colour)
    for step in range(1, 5):
        tick_y = tube_bottom - (tube_bottom - tube_top - tube_w) * step // 5 - tube_w // 2
        draw.line((cx + tube_w // 2 + int(6 * scale), tick_y, cx + tube_w // 2 + int(18 * scale), tick_y),
                  fill=palette["soft"], width=max(2, int(3 * scale)))


def _flame(draw, x: int, y: int, size: int, colour: tuple) -> None:
    """A small drawn flame (no emoji: the font has none)."""
    s = size
    outer = [(x + s * 0.5, y), (x + s * 0.82, y + s * 0.42), (x + s * 0.9, y + s * 0.7), (x + s * 0.72, y + s * 0.94),
             (x + s * 0.5, y + s), (x + s * 0.28, y + s * 0.94), (x + s * 0.1, y + s * 0.7), (x + s * 0.2, y + s * 0.45),
             (x + s * 0.34, y + s * 0.56), (x + s * 0.4, y + s * 0.3)]
    draw.polygon(outer, fill=colour)
    inner = [(x + s * 0.52, y + s * 0.46), (x + s * 0.7, y + s * 0.74), (x + s * 0.62, y + s * 0.92),
             (x + s * 0.42, y + s * 0.92), (x + s * 0.34, y + s * 0.76)]
    draw.polygon(inner, fill=(255, 214, 120))


def _fit_block(draw, text: str, width: int, max_lines: int, sizes: tuple) -> tuple:
    """The biggest font in ``sizes`` that sets ``text`` in at most ``max_lines`` lines, and those lines."""
    font = _fonts()
    for size in sizes:
        face = font(size, bold=True)
        lines = _wrap(draw, text, face, width, 99)
        if len(lines) <= max_lines:
            return face, size, lines
    face = font(sizes[-1], bold=True)
    return face, sizes[-1], _wrap(draw, text, face, width, max_lines)


def card(data: dict) -> bytes:
    """1200x630, what chat apps show for the link."""
    from PIL import ImageDraw
    font = _fonts()
    palette = _palette(data.get("theme"))
    canvas = _background((CARD_W, CARD_H), palette)
    draw = ImageDraw.Draw(canvas)
    pad = 64
    _flame(draw, pad, 50, 40, palette["accent"])
    draw.text((pad + 52, 56), "HOT TAKES", font=font(26, bold=True), fill=palette["accent"])
    name = _ink(data.get("name") or "") or "Hot takes"
    by = _ink(data.get("by") or "")
    head = f"{name} · by {by}" if by else name
    draw.text((pad, 104), _wrap(draw, head, font(26), 860, 1)[0], font=font(26), fill=palette["soft"])

    summary = data.get("summary") or {}
    hottest = summary.get("hottest")
    takes = data.get("takes") or []
    text = _ink(hottest["text"] if hottest else (takes[0]["text"] if takes else ""))
    face, size, lines = _fit_block(draw, f"“{text}”", 860, 4, (60, 54, 48, 42, 38))
    line_h = int(size * 1.2)
    y = 168 + max(0, (4 - len(lines)) * line_h // 2)
    for line in lines:
        draw.text((pad, y), line, font=face, fill=palette["text"])
        y += line_h

    count = len(takes)
    if hottest:
        foot = f"The hottest of {count} takes: {hottest['degrees']}% said No way"
    else:
        foot = f"{count} takes. Agree or disagree?"
    draw.text((pad, CARD_H - 92), foot, font=font(28, bold=True), fill=palette["soft"])
    draw.text((pad, CARD_H - 52), SITE, font=font(22), fill=palette["soft"])

    degrees = summary.get("degrees")
    _thermometer(draw, 1040, 80, 400, degrees, palette, 1.0)
    label = summary.get("label") or "Vote to find out"
    label_font = font(22, bold=True)
    lines = _wrap(draw, label, label_font, 200, 2)
    ly = 500
    if degrees is not None:
        small = font(16, bold=True)
        draw.text((1079 - draw.textlength("WHOLE SET", font=small) / 2, ly - 24), "WHOLE SET", font=small,
                  fill=palette["soft"])
    for line in lines:
        width = draw.textlength(line, font=label_font)
        draw.text((1079 - width / 2, ly), line, font=label_font, fill=palette["text"])
        ly += 28
    if degrees is not None:
        deg = f"{degrees}°"
        deg_font = font(30, bold=True)
        draw.text((1079 - draw.textlength(deg, font=deg_font) / 2, ly + 2), deg, font=deg_font,
                  fill=_heat_colour(degrees))
    out = BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def story(data: dict) -> bytes:
    """1080x1920, kept between Instagram's top bar (about 250px) and its reply box (about 300px)."""
    from PIL import ImageDraw
    font = _fonts()
    palette = _palette(data.get("theme"))
    canvas = _background((STORY_W, STORY_H), palette)
    draw = ImageDraw.Draw(canvas)
    pad = 80
    top = 260
    _flame(draw, pad, top, 54, palette["accent"])
    draw.text((pad + 70, top + 8), "HOT TAKES", font=font(40, bold=True), fill=palette["accent"])
    name = _ink(data.get("name") or "") or "Hot takes"
    name_lines = _wrap(draw, name, font(56, bold=True), STORY_W - pad * 2, 2)
    y = top + 84
    for line in name_lines:
        draw.text((pad, y), line, font=font(56, bold=True), fill=palette["text"])
        y += 66
    by = _ink(data.get("by") or "")
    if by:
        draw.text((pad, y + 4), _wrap(draw, f"by {by}", font(32), STORY_W - pad * 2, 1)[0], font=font(32),
                  fill=palette["soft"])
        y += 44
    y += 30

    takes = (data.get("takes") or [])[:7]
    bottom = STORY_H - 340
    gap = 16
    room = bottom - y - gap * max(0, len(takes) - 1)
    per = max(120, room // max(1, len(takes)))
    sizes = (48, 44, 40, 36, 32, 30, 28) if len(takes) <= 4 else (40, 36, 32, 30, 28)
    # Set each take first, then size each box to its words; the boxes split whatever room is left.
    blocks = []
    for take in takes:
        found = take.get("heat")
        text_w = STORY_W - pad * 2 - 110 - (200 if found else 0)
        max_lines = max(1, (min(per, 320) - 48) // 46)
        face, size, lines = _fit_block(draw, _ink(take.get("text") or ""), text_w, max_lines, sizes)
        line_h = int(size * 1.22)
        height = max(120 if found else 100, len(lines) * line_h + 52)
        blocks.append((take, found, face, line_h, lines, height))
    used = sum(block[5] for block in blocks) + gap * max(0, len(blocks) - 1)
    extra = max(0, (bottom - y - used) // max(1, len(blocks))) // 2
    blocks = [block[:5] + (block[5] + extra,) for block in blocks]
    for index, (take, found, face, line_h, lines, box_h) in enumerate(blocks):
        draw.rounded_rectangle((pad, y, STORY_W - pad, y + box_h), radius=26, fill=palette["card"],
                               outline=palette["line"], width=3)
        ty = y + (box_h - len(lines) * line_h) // 2
        draw.text((pad + 30, ty + 2), str(index + 1), font=font(34, bold=True), fill=palette["accent"])
        for line in lines:
            draw.text((pad + 84, ty), line, font=face, fill=palette["text"])
            ty += line_h
        if found:
            label_font = font(22, bold=True)
            colour = _heat_colour(found["degrees"])
            label_lines = _wrap(draw, found["label"], label_font, 180, 2)
            ly = y + box_h // 2 - 14 * len(label_lines) - 16
            for line in label_lines:
                width = draw.textlength(line, font=label_font)
                draw.text((STORY_W - pad - 24 - width, ly), line, font=label_font, fill=colour)
                ly += 28
            deg = f"{found['degrees']}°"
            deg_font = font(34, bold=True)
            draw.text((STORY_W - pad - 24 - draw.textlength(deg, font=deg_font), ly + 2), deg, font=deg_font,
                      fill=colour)
        y += box_h + gap

    foot_y = STORY_H - 300
    draw.text((pad, foot_y), "Agree or disagree?", font=font(48, bold=True), fill=palette["text"])
    draw.text((pad, foot_y + 64), "Tap the link and vote on each one.", font=font(32), fill=palette["soft"])
    draw.text((pad, foot_y + 112), SITE, font=font(28, bold=True), fill=palette["accent"])
    out = BytesIO()
    canvas.convert("RGB").save(out, format="JPEG", quality=88, optimize=True, progressive=True)
    return out.getvalue()


RENDERERS = {"card": card, "story": story}
