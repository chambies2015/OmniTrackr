"""The link picture of a bracket (app/brackets.py): 1200x630, the open round's matchups or the winner.

Posters arrive as raw bytes, fetched by the router through the tier list's image proxy
(allowlisted hosts only). A title with no poster is drawn in its format's colour with its
name on it, by the top nine's pictures (app/top_nine_card.py).
"""
from __future__ import annotations

from . import top_nine_card as base

CARD_W, CARD_H = 1200, 630
SITE = "omnitrackr.xyz/bracket"
PALETTE = {"top": (24, 18, 48), "bottom": (9, 7, 22), "line": (60, 52, 100), "text": (248, 246, 255),
           "soft": (196, 190, 228), "accent": (251, 191, 36)}


def _poster(image, box: tuple[int, int, int, int], tile: dict, poster, scale: float) -> None:
    base._square(image, box, tile, poster, PALETTE, 12, scale)


def _done(image, draw, facts: dict, posters: dict) -> None:
    font, fit = base._fonts()
    pad = 56
    box = (pad, 60, pad + 360, 60 + 480)
    draw.rounded_rectangle((box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6), radius=18, fill=PALETTE["accent"])
    _poster(image, box, facts["champion"], posters.get("champion"), 1.0)
    left = box[2] + 56
    width = CARD_W - left - pad
    draw.text((left, 74), "BRACKET · WINNER", font=font(24, bold=True), fill=PALETTE["accent"])
    name_font = font(30, bold=True)
    draw.text((left, 112), fit(draw, base._ink(facts["name"]) or "A bracket", name_font, width), font=name_font,
              fill=PALETTE["soft"])
    title_font = font(64, bold=True)
    lines = base._wrap(draw, base._ink(facts["champion"]["title"]) or "The winner", title_font, width, 3)
    y = 170
    for line in lines:
        draw.text((left, y), line, font=title_font, fill=PALETTE["text"])
        y += 74
    runner = facts.get("runner_up")
    if runner:
        score = facts.get("score") or [0, 0]
        line = f"Beat {base._ink(runner['title'], bold=False)} in the final"
        if sum(score):
            line += f", {score[0]} votes to {score[1]}"
        body = font(26)
        for part in base._wrap(draw, line, body, width, 2):
            y += 6
            draw.text((left, y + 10), part, font=body, fill=PALETTE["soft"])
            y += 34
    footer = font(24, bold=True)
    draw.text((left, CARD_H - 96), "Make your own bracket", font=footer, fill=PALETTE["accent"])
    draw.text((left, CARD_H - 62), SITE, font=footer, fill=PALETTE["text"])


def _open(image, draw, facts: dict, posters: dict) -> None:
    font, fit = base._fonts()
    pad = 52
    draw.text((pad, 44), f"BRACKET · {facts['round_name'].upper()}", font=font(24, bold=True),
              fill=PALETTE["accent"])
    name_font = font(48, bold=True)
    draw.text((pad, 78), fit(draw, base._ink(facts["name"]) or "A bracket", name_font, CARD_W - pad * 2),
              font=name_font, fill=PALETTE["text"])
    pairs = facts["pairs"][:4]
    count = len(pairs)
    if not count:
        return
    columns = 2 if count > 1 else 1
    rows = (count + columns - 1) // columns
    area_top, area_bottom = 160, CARD_H - 84
    gap_x, gap_y = 40, 20
    cell_w = (CARD_W - pad * 2 - gap_x * (columns - 1)) // columns
    cell_h = (area_bottom - area_top - gap_y * (rows - 1)) // rows
    poster_h = cell_h
    poster_w = min(int(poster_h * 0.72), (cell_w - 70) // 2)
    small = poster_h < 250
    vs_font = font(30 if small else 40, bold=True)
    for index, (first, second) in enumerate(pairs):
        row, column = divmod(index, columns)
        x = pad + column * (cell_w + gap_x)
        y = area_top + row * (cell_h + gap_y)
        inner = poster_w * 2 + 70
        x += (cell_w - inner) // 2
        _poster(image, (x, y, x + poster_w, y + poster_h), first, posters.get((index, 0)), 0.5 if small else 0.8)
        right = x + poster_w + 70
        _poster(image, (right, y, right + poster_w, y + poster_h), second, posters.get((index, 1)),
                0.5 if small else 0.8)
        text = "vs"
        width = draw.textlength(text, font=vs_font)
        draw.text((x + poster_w + (70 - width) / 2, y + poster_h / 2 - 24), text, font=vs_font,
                  fill=PALETTE["accent"])
    footer = font(24, bold=True)
    more = len(facts["pairs"]) - count
    line = "Vote on every matchup" + (f" (and {more} more)" if more > 0 else "")
    draw.text((pad, CARD_H - 62), line, font=footer, fill=PALETTE["soft"])
    draw.text((CARD_W - pad - draw.textlength(SITE, font=footer), CARD_H - 62), SITE, font=footer,
              fill=PALETTE["text"])


def render_card(facts: dict, posters: dict) -> bytes:
    from PIL import ImageDraw
    image = base._background((CARD_W, CARD_H), PALETTE)
    draw = ImageDraw.Draw(image)
    if facts.get("done"):
        _done(image, draw, facts, posters)
    else:
        _open(image, draw, facts, posters)
    return base._save(image, "PNG")


def poster_wants(facts: dict) -> dict:
    """Which poster goes where: {"champion": url} or {(pair, side): url}."""
    if facts.get("done"):
        image = facts["champion"].get("image")
        return {"champion": image} if image else {}
    wants = {}
    for index, pair in enumerate(facts["pairs"][:4]):
        for side, tile in enumerate(pair):
            if tile.get("image"):
                wants[(index, side)] = tile["image"]
    return wants
