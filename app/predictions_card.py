"""Pictures for Call it (app/predictions.py): one person's calls as a 1080x1350 post, and a 1200x630 league preview.

Posters arrive as raw bytes, fetched by the router through the tier list's image proxy
(allowlisted hosts only); a call with no poster gets a square in its format's colour, drawn
by the top nine's pictures (app/top_nine_card.py).
"""
from __future__ import annotations

from . import predictions
from . import top_nine_card as base

POST_W, POST_H = 1080, 1350
CARD_W, CARD_H = 1200, 630
SITE = "omnitrackr.xyz/predictions"
PALETTE = {"top": (12, 30, 24), "bottom": (6, 14, 12), "line": (40, 74, 60), "text": (240, 253, 244),
           "soft": (167, 196, 180), "accent": (190, 242, 100), "miss": (248, 113, 113)}


def _eyebrow(season: int) -> str:
    return f"CALL IT · {season}"


def _thumb(image, draw, box: tuple, tile, poster, font) -> None:
    """A poster, or (small rows have no room for the top nine's titled squares) a block in the format's colour."""
    size = (box[2] - box[0], box[3] - box[1])
    picture = base._picture(poster, size) if tile is not None and poster else None
    if picture is not None:
        image.paste(picture, box[:2], base._mask(size, 10))
        return
    if tile is None:
        draw.rounded_rectangle(box, radius=10, outline=PALETTE["line"], width=2)
        return
    colour = base.KIND_RGB.get(tile["kind"], PALETTE["accent"])
    draw.rounded_rectangle(box, radius=10, fill=tuple(int(part * 0.55) for part in colour))
    letter = base.KIND_WORD.get(tile["kind"], "?")[:1]
    size = int((box[3] - box[1]) * 0.42)
    letter_font = font(size, bold=True)
    width = draw.textlength(letter, font=letter_font)
    draw.text(((box[0] + box[2] - width) / 2, (box[1] + box[3]) / 2 - size * 0.62), letter, font=letter_font,
              fill=(255, 255, 255))


def card_tiles(data: dict) -> list:
    """The league's most common call on each question (first given when nobody agrees), up to six."""
    tiles = []
    for question in predictions.QUESTION_IDS:
        counts: dict = {}
        first: dict = {}
        for row in data["standings"]:
            tile = row["picks"].get(question)
            if not tile:
                continue
            mark = predictions.identity(tile["title"])
            counts[mark] = counts.get(mark, 0) + 1
            first.setdefault(mark, tile)
        if counts:
            best = max(counts, key=lambda mark: counts[mark])
            tiles.append(first[best])
    return tiles[:6]


def render_post(data: dict, posters: dict) -> bytes:
    """1080x1350 (4:5): "<name>'s calls for 2027", one row per question."""
    from PIL import ImageDraw
    font, fit = base._fonts()
    image = base._background((POST_W, POST_H), PALETTE)
    draw = ImageDraw.Draw(image)
    pad = 64
    draw.text((pad, 56), _eyebrow(data["season"]), font=font(28, bold=True), fill=PALETTE["accent"])
    name_font = font(60, bold=True)
    who = base._ink(data["name"]) or "My"
    draw.text((pad, 94), fit(draw, f"{who}'s calls for {data['season']}", name_font, POST_W - pad * 2),
              font=name_font, fill=PALETTE["text"])
    settled = set(data.get("settled") or [])
    hits = set(data.get("hits") or [])
    called = sum(1 for question in predictions.QUESTION_IDS if question in data["picks"])
    sub = (f"{len(hits)} right so far, {len(settled)} answers in" if settled
           else f"{called} calls. Ask me again in December")
    draw.text((pad, 172), fit(draw, sub, font(26), POST_W - pad * 2), font=font(26), fill=PALETTE["soft"])
    top = 232
    bottom = POST_H - (226 if data.get("wildcard") else 104)
    rows = predictions.QUESTIONS
    row_h = (bottom - top) // len(rows)
    thumb_h = row_h - 14
    thumb_w = int(thumb_h * 0.75)
    label_font, title_font = font(20, bold=True), font(max(26, int(row_h * 0.3)), bold=True)
    text_x = pad + thumb_w + 24
    width = POST_W - text_x - pad - 120
    for index, (question, label, _kind, _how, _day) in enumerate(rows):
        y = top + index * row_h
        tile = data["picks"].get(question)
        _thumb(image, draw, (pad, y, pad + thumb_w, y + thumb_h), tile, posters.get(index), font)
        draw.text((text_x, y + 6), fit(draw, label.upper(), label_font, width + 120), font=label_font,
                  fill=PALETTE["accent"])
        # A title in a script the font can't draw (鬼滅の刃) would leave the row empty, as if nothing was called.
        title = (base._ink(tile["title"]) or "Called. See the league page") if tile else "No call"
        draw.text((text_x, y + 34), fit(draw, title, title_font, width), font=title_font,
                  fill=PALETTE["text"] if tile and base._ink(tile["title"]) else PALETTE["soft"])
        if question in settled and tile:
            word, colour = ("RIGHT", PALETTE["accent"]) if question in hits else ("MISSED", PALETTE["miss"])
            mark_font = font(22, bold=True)
            draw.text((POST_W - pad - draw.textlength(word, font=mark_font), y + 40), word, font=mark_font,
                      fill=colour)
    if data.get("wildcard"):
        # Two lines of wild card end above the footer (at 176 the second line ran into it).
        y = POST_H - 214
        draw.line((pad, y, POST_W - pad, y), fill=PALETTE["line"], width=2)
        draw.text((pad, y + 18), "WILD CARD", font=font(20, bold=True), fill=PALETTE["accent"])
        for line_index, line in enumerate(base._wrap(draw, base._ink(data["wildcard"], bold=False), font(26),
                                                     POST_W - pad * 2, 2)):
            draw.text((pad, y + 48 + line_index * 34), line, font=font(26), fill=PALETTE["text"])
    footer = font(26, bold=True)
    y = POST_H - 64
    draw.text((pad, y), "Play on OmniTrackr", font=footer, fill=PALETTE["soft"])
    draw.text((POST_W - pad - draw.textlength(SITE, font=footer), y), SITE, font=footer, fill=PALETTE["text"])
    return base._save(image, "JPEG")


def render_card(data: dict, posters: dict) -> bytes:
    """1200x630 link preview: the league's name and score on the left, its most common calls on the right."""
    from PIL import ImageDraw
    font, fit = base._fonts()
    image = base._background((CARD_W, CARD_H), PALETTE)
    draw = ImageDraw.Draw(image)
    tiles = card_tiles(data)
    cell_w, cell_h, gap, columns = 150, 200, 12, 3
    lines = 2 if len(tiles) > 3 else 1
    grid_w = cell_w * columns + gap * (columns - 1)
    left = CARD_W - 48 - grid_w
    top = (CARD_H - (cell_h * lines + gap * (lines - 1))) // 2
    for index in range(columns * lines):
        row, column = divmod(index, columns)
        x, y = left + column * (cell_w + gap), top + row * (cell_h + gap)
        tile = tiles[index] if index < len(tiles) else None
        base._square(image, (x, y, x + cell_w, y + cell_h), tile, posters.get(index), PALETTE, 12, 0.5)
    pad = 56
    width = left - pad - 40
    draw.text((pad, 60), _eyebrow(data["season"]), font=font(24, bold=True), fill=PALETTE["accent"])
    name_font = font(54, bold=True)
    y = 96
    for line in base._wrap(draw, base._ink(data["name"]) or f"Call it {data['season']}", name_font, width, 2):
        draw.text((pad, y), line, font=name_font, fill=PALETTE["text"])
        y += 64
    y += 18
    item_font = font(25)
    standing = data["standings"]
    if data["settled"] and standing:
        lead = standing[0]
        draw.text((pad, y), fit(draw, f"{base._ink(lead['name'], bold=False)} leads with {lead['points']}",
                                item_font, width), font=item_font, fill=PALETTE["soft"])
        y += 38
    for line in ("The biggest film of the year", "Game of the Year", "The Emmys, the Booker and more"):
        draw.text((pad, y), fit(draw, line, item_font, width), font=item_font, fill=PALETTE["soft"])
        y += 36
    people = len(standing)
    ask = f"{people} playing. Make your calls" if people else "Make the first calls"
    draw.text((pad, CARD_H - 112), fit(draw, ask, font(28, bold=True), width), font=font(28, bold=True),
              fill=PALETTE["accent"])
    draw.text((pad, CARD_H - 70), SITE, font=font(22, bold=True), fill=PALETTE["text"])
    return base._save(image, "PNG")


RENDERERS = {"post": render_post, "card": render_card}
