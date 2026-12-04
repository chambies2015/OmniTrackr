"""Pictures of a group year board (app/our_year.py): a 1080x1350 post for the group chat and a 1200x630 link preview.

Each question shows the group's most-picked answer (the first one given, when nobody agreed)
with its poster. Posters arrive as raw bytes, fetched by the router through the tier list's
image proxy (allowlisted hosts only); a title with no poster gets a square in its format's
colour, drawn by the top nine's pictures (app/top_nine_card.py).
"""
from __future__ import annotations

from . import top_nine_card as base

POST_W, POST_H = 1080, 1350
CARD_W, CARD_H = 1200, 630
SITE = "omnitrackr.xyz/our-year"
PALETTE = {"top": (22, 18, 48), "bottom": (10, 8, 24), "line": (56, 50, 100), "text": (246, 244, 255),
           "soft": (190, 184, 224), "accent": (251, 191, 36)}


def _eyebrow(year: int) -> str:
    return f"OUR YEAR · {year}"


def _people(names: list, limit: int = 3) -> str:
    shown = [base._ink(name, bold=False) or "?" for name in names[:limit]]
    rest = len(names) - len(shown)
    return ", ".join(shown) + (f" +{rest}" if rest > 0 else "")


def _rows(data: dict) -> list:
    """(prompt label, top answer or None, its names) for each question, in the board's order."""
    rows = []
    for section in data["summary"]["prompts"]:
        group = section["groups"][0] if section["groups"] else None
        rows.append((section["label"], group["tile"] if group else None, group["names"] if group else []))
    return rows


def render_post(data: dict, posters: dict) -> bytes:
    """1080x1350 (4:5): the board's name, then each question with the group's answer."""
    from PIL import ImageDraw
    font, fit = base._fonts()
    image = base._background((POST_W, POST_H), PALETTE)
    draw = ImageDraw.Draw(image)
    pad = 64
    draw.text((pad, 58), _eyebrow(data["year"]), font=font(28, bold=True), fill=PALETTE["accent"])
    name_font = font(64, bold=True)
    draw.text((pad, 96), fit(draw, base._ink(data["name"]) or f"Our {data['year']}", name_font, POST_W - pad * 2),
              font=name_font, fill=PALETTE["text"])
    people = len(data["summary"]["people"])
    draw.text((pad, 178), f"{people} {'person' if people == 1 else 'people'} answered", font=font(26),
              fill=PALETTE["soft"])
    rows = _rows(data)
    top, bottom = 240, POST_H - 96
    row_h = min(150, (bottom - top) // max(1, len(rows)))
    thumb_h = row_h - 18
    thumb_w = int(thumb_h * 0.75)
    label_font, title_font, names_font = font(22, bold=True), font(max(26, int(row_h * 0.24)), bold=True), font(22)
    text_x = pad + thumb_w + 28
    width = POST_W - text_x - pad
    for index, (label, tile, names) in enumerate(rows):
        y = top + index * row_h
        box = (pad, y, pad + thumb_w, y + thumb_h)
        base._square(image, box, tile, posters.get(index), PALETTE, 12, max(0.3, thumb_h / 400))
        draw.text((text_x, y + 4), fit(draw, label.upper(), label_font, width), font=label_font, fill=PALETTE["accent"])
        title = (base._ink(tile["title"]) or base.KIND_WORD.get(tile.get("kind"), "").capitalize()) if tile else "No answers yet"
        draw.text((text_x, y + 34), fit(draw, title, title_font, width), font=title_font,
                  fill=PALETTE["text"] if tile else PALETTE["soft"])
        if names:
            line = _people(names) + (f"  ·  {len(names)} picked it" if len(names) > 1 else "")
            draw.text((text_x, y + 40 + int(row_h * 0.28)), fit(draw, line, names_font, width), font=names_font,
                      fill=PALETTE["soft"])
    footer = font(26, bold=True)
    y = POST_H - 70
    draw.text((pad, y), "Made on OmniTrackr", font=footer, fill=PALETTE["soft"])
    draw.text((POST_W - pad - draw.textlength(SITE, font=footer), y), SITE, font=footer, fill=PALETTE["text"])
    return base._save(image, "JPEG")


def render_card(data: dict, posters: dict) -> bytes:
    """1200x630 link preview: the name and the ask on the left, the group's answers as posters on the right."""
    from PIL import ImageDraw
    font, fit = base._fonts()
    image = base._background((CARD_W, CARD_H), PALETTE)
    draw = ImageDraw.Draw(image)
    rows = _rows(data)
    cell_w, cell_h, gap = 150, 200, 12
    columns = 3
    shown = rows[:6]
    lines = 1 if len(shown) <= 3 else 2
    grid_w = cell_w * columns + gap * (columns - 1)
    left = CARD_W - 48 - grid_w
    top = (CARD_H - (cell_h * lines + gap * (lines - 1))) // 2
    for index in range(columns * lines):
        row, column = divmod(index, columns)
        x, y = left + column * (cell_w + gap), top + row * (cell_h + gap)
        tile = shown[index][1] if index < len(shown) else None
        base._square(image, (x, y, x + cell_w, y + cell_h), tile, posters.get(index), PALETTE, 12, 0.5)
    pad = 56
    width = left - pad - 40
    draw.text((pad, 60), _eyebrow(data["year"]), font=font(24, bold=True), fill=PALETTE["accent"])
    name_font = font(56, bold=True)
    y = 96
    for line in base._wrap(draw, base._ink(data["name"]) or f"Our {data['year']}", name_font, width, 2):
        draw.text((pad, y), line, font=name_font, fill=PALETTE["text"])
        y += 66
    y += 16
    item_font = font(24)
    for label, _tile, _names in rows[:4]:
        draw.text((pad, y), fit(draw, label, item_font, width), font=item_font, fill=PALETTE["soft"])
        y += 36
    if len(rows) > 4:
        draw.text((pad, y), f"and {len(rows) - 4} more", font=item_font, fill=PALETTE["soft"])
    people = len(data["summary"]["people"])
    ask = (f"{people} answered. Add yours" if people else "Be the first to answer")
    draw.text((pad, CARD_H - 112), fit(draw, ask, font(28, bold=True), width), font=font(28, bold=True),
              fill=PALETTE["accent"])
    draw.text((pad, CARD_H - 70), SITE, font=font(22, bold=True), fill=PALETTE["text"])
    return base._save(image, "PNG")


RENDERERS = {"post": render_post, "card": render_card}
PICTURE_NAMES = {"post": "post.jpg", "card": "card.png"}
