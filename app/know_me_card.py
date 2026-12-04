"""The 1200x630 picture chat apps show for a taste quiz link (/know-me/q/<token>/card.png).

Text and shapes only: the quiz's name, how many questions, how many people played and who leads. No titles from the
member's library ever go on it, so the picture never gives an answer away.
"""
from __future__ import annotations

from io import BytesIO

NIGHT = (24, 18, 48)
NIGHT_LINE = (70, 56, 120)
CREAM = (255, 247, 236)
MUTED = (182, 170, 214)
# The four answer tiles, game-show style.
TILES = ((255, 122, 89), (255, 196, 61), (72, 199, 176), (139, 122, 255))
WIDTH, HEIGHT = 1200, 630


def _glow(image, center, rgb, strength):
    from PIL import Image, ImageDraw
    layer = Image.new("RGB", image.size, NIGHT)
    draw = ImageDraw.Draw(layer)
    for step in range(18, 0, -1):
        radius, mix = step * 30, (1 - step / 18) * 0.55
        shade = tuple(int(b + (c - b) * mix) for b, c in zip(NIGHT, rgb))
        draw.ellipse((center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius), fill=shade)
    return Image.blend(image, layer, strength)


def status_line(facts: dict) -> str:
    plays = max(0, int(facts.get("plays") or 0))
    if not plays:
        return "Nobody has played yet. Be first."
    played = f"{plays} played"
    if facts.get("leader") and facts.get("best"):
        return f"{played} · {facts['leader']} leads, {facts['best']}"
    return played


def render(facts: dict) -> bytes:
    from PIL import Image, ImageDraw
    from .routers.profiles import _fit, _font
    from .tonight_card import _wrap
    image = Image.new("RGB", (WIDTH, HEIGHT), NIGHT)
    image = _glow(image, (WIDTH - 220, 120), TILES[3], 0.5)
    image = _glow(image, (120, HEIGHT + 120), TILES[0], 0.45)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((36, 36, WIDTH - 36, HEIGHT - 36), radius=28, outline=NIGHT_LINE, width=2)
    left, span = 84, 640
    questions = max(0, int(facts.get("questions") or 0))
    eyebrow_font = _font(24, bold=True)
    draw.text((left, 82), f"TASTE QUIZ · {questions} QUESTIONS", font=eyebrow_font, fill=TILES[1])
    name = (facts.get("name") or "a friend").strip()
    text = f"How well do you know {name}'s taste?"
    big = _font(70, bold=True)
    lines = _wrap(draw, text, big, span, 4)
    if len(lines) > 3:
        big = _font(54, bold=True)
        lines = _wrap(draw, text, big, span, 4)
    y = 128
    for line in lines:
        draw.text((left, y), line, font=big, fill=CREAM)
        y += big.size + 8

    # Four answer tiles on the right, one of them ticked.
    tile_font = _font(44, bold=True)
    x0, y0, size, gap = 790, 150, 150, 22
    for index, (letter, color) in enumerate(zip("ABCD", TILES)):
        col, row = index % 2, index // 2
        x, top = x0 + col * (size + gap), y0 + row * (size + gap)
        draw.rounded_rectangle((x + 6, top + 8, x + size + 6, top + size + 8), radius=26, fill=(12, 8, 26))
        draw.rounded_rectangle((x, top, x + size, top + size), radius=26, fill=color)
        draw.text((x + size / 2, top + size / 2), letter, font=tile_font, fill=NIGHT, anchor="mm")
        if index == 2:
            cx, cy, r = x + size - 18, top + 18, 26
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=CREAM)
            draw.line([(cx - 12, cy + 1), (cx - 3, cy + 10), (cx + 13, cy - 9)], fill=NIGHT, width=6)

    baseline = HEIGHT - 128
    action = "Play the quiz"
    action_font = _font(26, bold=True)
    width = int(draw.textlength(action, font=action_font)) + 56
    draw.rounded_rectangle((left, baseline, left + width, baseline + 60), radius=30, fill=TILES[0])
    draw.text((left + 28, baseline + 30), action, font=action_font, fill=NIGHT, anchor="lm")
    draw.text((left + width + 22, baseline + 30), _fit(draw, status_line(facts), _font(24), 560), font=_font(24),
              fill=MUTED, anchor="lm")
    brand_font = _font(22, bold=True)
    brand = "omnitrackr.xyz"
    draw.text((WIDTH - 84 - draw.textlength(brand, font=brand_font), HEIGHT - 70), brand, font=brand_font,
              fill=CREAM, anchor="lm")
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
