"""Pictures for a time capsule link: the 1200x630 card chat apps show (/time-capsule/s/<token>/card.png) and the
1080x1920 story picture.

Text and shapes only: the name on the envelope, the day it was sealed, the day it opens and how many notes are
tucked in. Once it's open and the owner shows what's inside, how many promised titles got done. Nothing written
inside the capsule ever appears on a picture.
"""
from __future__ import annotations

from io import BytesIO

INK = (29, 20, 16)
PAPER = (250, 240, 222)
PAPER_SHADE = (232, 214, 186)
PAPER_LINE = (205, 182, 148)
WAX = (178, 52, 38)
WAX_DARK = (128, 32, 24)
WAX_LIGHT = (214, 98, 78)
AMBER = (233, 184, 114)
CREAM = (255, 246, 232)
MUTED = (184, 160, 132)
WIDTH, HEIGHT = 1200, 630
STORY_W, STORY_H = 1080, 1920


def _glow(image, center, rgb, strength, base=INK):
    from PIL import Image, ImageDraw
    layer = Image.new("RGB", image.size, base)
    draw = ImageDraw.Draw(layer)
    for step in range(18, 0, -1):
        radius, mix = step * 34, (1 - step / 18) * 0.55
        shade = tuple(int(b + (c - b) * mix) for b, c in zip(base, rgb))
        draw.ellipse((center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius), fill=shade)
    return Image.blend(image, layer, strength)


def _seal(draw, cx: float, cy: float, r: float, opened: bool = False) -> None:
    """A wax seal: a lumpy outer edge, a ring pressed in, and a small hourglass in the middle."""
    import math
    points = []
    for index in range(36):
        angle = index / 36 * math.tau
        wobble = r * (1 + 0.06 * math.sin(index * 2.7) + 0.04 * math.cos(index * 4.1))
        points.append((cx + math.cos(angle) * wobble, cy + math.sin(angle) * wobble))
    draw.polygon(points, fill=WAX)
    draw.ellipse((cx - r * 0.74, cy - r * 0.74, cx + r * 0.74, cy + r * 0.74), outline=WAX_DARK, width=max(2, int(r / 14)))
    draw.ellipse((cx - r * 0.62, cy - r * 0.62, cx + r * 0.62, cy + r * 0.62), fill=WAX_LIGHT if opened else WAX)
    s = r * 0.34
    draw.polygon([(cx - s, cy - s), (cx + s, cy - s), (cx, cy)], fill=WAX_DARK)
    draw.polygon([(cx - s, cy + s), (cx + s, cy + s), (cx, cy)], fill=WAX_DARK)
    if opened:
        draw.line((cx - r * 0.9, cy - r * 0.2, cx + r * 0.9, cy + r * 0.25), fill=INK, width=max(3, int(r / 10)))


def _envelope(draw, x0: float, y0: float, x1: float, y1: float, opened: bool = False) -> tuple[float, float]:
    """An envelope seen from the back. Returns where the seal goes."""
    w, h = x1 - x0, y1 - y0
    draw.rounded_rectangle((x0 + 10, y0 + 14, x1 + 10, y1 + 14), radius=18, fill=(14, 9, 7))
    draw.rounded_rectangle((x0, y0, x1, y1), radius=18, fill=PAPER)
    draw.polygon([(x0 + 6, y1 - 6), ((x0 + x1) / 2, y0 + h * 0.52), (x1 - 6, y1 - 6)], fill=PAPER_SHADE)
    draw.line([(x0 + 6, y1 - 6), ((x0 + x1) / 2, y0 + h * 0.52), (x1 - 6, y1 - 6)], fill=PAPER_LINE, width=3)
    if opened:
        draw.polygon([(x0 + 4, y0 + 4), ((x0 + x1) / 2, y0 - h * 0.42), (x1 - 4, y0 + 4)], fill=PAPER_SHADE,
                     outline=PAPER_LINE)
        for index in range(3):
            ly = y0 + h * 0.16 + index * h * 0.1
            draw.rounded_rectangle((x0 + w * 0.2, ly, x1 - w * (0.2 + index * 0.08), ly + max(6, h * 0.025)),
                                   radius=4, fill=PAPER_LINE)
        return (x0 + x1) / 2, y0 - h * 0.1
    draw.polygon([(x0 + 4, y0 + 4), ((x0 + x1) / 2, y0 + h * 0.56), (x1 - 4, y0 + 4)], fill=CREAM, outline=PAPER_LINE)
    return (x0 + x1) / 2, y0 + h * 0.56


def _status(facts: dict) -> tuple[str, str]:
    notes = max(0, int(facts.get("notes") or 0))
    if facts.get("open"):
        if facts.get("promised"):
            line = f"{facts.get('kept') or 0} of {facts['promised']} promised titles done"
        else:
            line = f"Opened {facts.get('opens_on') or ''}"
        return line, "Seal your own"
    if notes:
        line = f"{notes} note{'' if notes == 1 else 's'} tucked in"
    else:
        line = "Nobody has tucked a note in yet"
    return line, ("Tuck a note in" if facts.get("notes_open") else "Seal your own")


def render(facts: dict) -> bytes:
    from PIL import Image, ImageDraw
    from .routers.profiles import _fit, _font
    from .tonight_card import _wrap
    image = Image.new("RGB", (WIDTH, HEIGHT), INK)
    image = _glow(image, (WIDTH - 260, 300), AMBER, 0.42)
    image = _glow(image, (60, HEIGHT + 200), WAX, 0.45)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((36, 36, WIDTH - 36, HEIGHT - 36), radius=28, outline=(92, 66, 44), width=2)
    left, span = 84, 560
    opened = bool(facts.get("open"))
    eyebrow = f"TIME CAPSULE · SEALED {str(facts.get('sealed_on') or '').upper()}"
    eyebrow_font = _font(24, bold=True)
    draw.text((left, 80), _fit(draw, eyebrow, eyebrow_font, span + 40), font=eyebrow_font, fill=AMBER)
    name = (facts.get("name") or "A time capsule").strip()
    big = _font(78, bold=True)
    lines = _wrap(draw, f"{name}'s time capsule", big, span, 3)
    if len(lines) > 2:
        big = _font(58, bold=True)
        lines = _wrap(draw, f"{name}'s time capsule", big, span, 3)
    y = 124
    for line in lines:
        draw.text((left, y), line, font=big, fill=CREAM)
        y += big.size + 8
    when_font = _font(34, bold=True)
    when = "It's open" if opened else f"Opens {facts.get('opens_on') or ''}"
    draw.text((left, y + 18), _fit(draw, when, when_font, span), font=when_font, fill=AMBER)
    sub = "" if opened else (facts.get("wait") or "")
    if sub:
        draw.text((left, y + 64), _fit(draw, sub, _font(28), span), font=_font(28), fill=MUTED)

    cx, cy = _envelope(draw, 700, 170 if not opened else 230, 1110, 450 if not opened else 500, opened)
    _seal(draw, cx, cy if not opened else 470, 58 if not opened else 44, opened)

    line, action = _status(facts)
    baseline = HEIGHT - 128
    action_font = _font(26, bold=True)
    width = int(draw.textlength(action, font=action_font)) + 56
    draw.rounded_rectangle((left, baseline, left + width, baseline + 60), radius=30, fill=WAX)
    draw.text((left + 28, baseline + 30), action, font=action_font, fill=CREAM, anchor="lm")
    draw.text((left + width + 22, baseline + 30), _fit(draw, line, _font(24), 420), font=_font(24), fill=AMBER,
              anchor="lm")
    brand_font = _font(24, bold=True)
    brand = "omnitrackr.xyz"
    draw.text((WIDTH - 84 - draw.textlength(brand, font=brand_font), baseline + 30), brand, font=brand_font,
              fill=CREAM, anchor="lm")
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def render_story(facts: dict) -> bytes:
    """The tall picture for a story. Stories put their own bars at the top and bottom, so words sit inside."""
    from PIL import Image, ImageDraw
    from .routers.profiles import _fit, _font
    from .tonight_card import _wrap
    image = Image.new("RGB", (STORY_W, STORY_H), INK)
    image = _glow(image, (STORY_W / 2, 820), AMBER, 0.4)
    image = _glow(image, (80, STORY_H - 120), WAX, 0.4)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((48, 130, STORY_W - 48, STORY_H - 150), radius=36, outline=(120, 86, 56), width=3)
    middle = STORY_W / 2
    width = STORY_W - 220
    opened = bool(facts.get("open"))
    draw.text((middle, 250), "T I M E   C A P S U L E", font=_font(34, bold=True), fill=AMBER, anchor="mm")
    name = (facts.get("name") or "A time capsule").strip()
    big = _font(112, bold=True)
    lines = _wrap(draw, name, big, width, 2)
    if len(lines) == 2 or draw.textlength(lines[0], font=big) > width:
        big = _font(84, bold=True)
        lines = _wrap(draw, name, big, width, 2)
    y = 330
    for line in lines:
        draw.text((middle, y + big.size / 2), line, font=big, fill=CREAM, anchor="mm")
        y += big.size + 14
    draw.text((middle, y + 30), _fit(draw, f"Sealed {facts.get('sealed_on') or ''}", _font(38), width),
              font=_font(38), fill=MUTED, anchor="mm")

    top = max(y + 140, 640)
    cx, cy = _envelope(draw, 170, top + (120 if opened else 0), STORY_W - 170, top + 520, opened)
    _seal(draw, cx, cy if not opened else top + 480, 92 if not opened else 66, opened)

    baseline = STORY_H - 470
    when = "It's open" if opened else f"Opens {facts.get('opens_on') or ''}"
    draw.text((middle, baseline), _fit(draw, when, _font(64, bold=True), width), font=_font(64, bold=True),
              fill=AMBER, anchor="mm")
    line, action = _status(facts)
    sub = facts.get("wait") if not opened else line
    if sub:
        draw.text((middle, baseline + 80), _fit(draw, sub, _font(40), width), font=_font(40), fill=CREAM, anchor="mm")
    if not opened:
        draw.text((middle, baseline + 140), _fit(draw, line, _font(34, bold=True), width), font=_font(34, bold=True),
                  fill=AMBER, anchor="mm")
    tap = "Tap the link to tuck a note in" if action == "Tuck a note in" else "Seal your own at omnitrackr.xyz"
    draw.text((middle, baseline + 220), _fit(draw, tap, _font(42, bold=True), width), font=_font(42, bold=True),
              fill=CREAM, anchor="mm")
    draw.text((middle, baseline + 284), "omnitrackr.xyz", font=_font(30, bold=True), fill=MUTED, anchor="mm")
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
