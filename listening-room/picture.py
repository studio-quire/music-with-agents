"""A small picture of the notes under a drawing, with the drawing on top, for a reader who can't hear the piece.

draw(mark, notes) -> a path (an ink mark) or [path or None, path or None] (a link, one per end that is a drawing).
Pictures go to the data folder's pictures/; bars are numbered from 1 as in the app, pitches labelled at each C.
"""
import os

from PIL import Image, ImageDraw, ImageFont

import lib

HAND = (255, 79, 134)
OTHER = (255, 161, 51)
LEFT, TOP, BOTTOM = 46, 40, 34


def _font(size, bold=False):
    # Pillow looks in the system's font folders for a bare name
    names = ("segoeuib.ttf", "arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf") if bold else         ("segoeui.ttf", "arial.ttf", "Arial.ttf", "DejaVuSans.ttf")
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _box(place):
    xs = [x for s in place["strokes"] for x, _ in s]
    us = [u for s in place["strokes"] for _, u in s]
    return min(xs), max(xs), min(us), max(us)


def picture(place, notes, colour, path):
    score = lib.Score(notes)
    a, b, lo, hi = _box(place)
    bars = score.bars
    i0 = score.bar_index(max(0.0, a - score.beat16))
    i1 = score.bar_index(min(bars[-1][0], b + score.beat16))
    x0, x1 = bars[i0][0], bars[i1][0] + bars[i1][1]
    rows = notes["rows"]
    u0, u1 = max(rows["bottom"], lo - 5), min(rows["hi"] + 1, hi + 5)
    sx = max(6.0, min(40.0, 1000 / (x1 - x0)))
    sy = max(7.0, min(18.0, 460 / max(1.0, u1 - u0)))
    W = int(LEFT + (x1 - x0) * sx + 16)
    H = int(TOP + (u1 - u0) * sy + BOTTOM)
    X = lambda p: LEFT + (p - x0) * sx
    Y = lambda u: TOP + (u1 - u) * sy
    img = Image.new("RGB", (W, H), (8, 11, 26))
    d = ImageDraw.Draw(img)
    small, label = _font(12), _font(13, True)

    for m in range(int(u0) // 12 * 12, int(u1) + 1, 12):
        if u0 <= m <= u1:
            d.line([(LEFT, Y(m)), (W, Y(m))], fill=(26, 30, 48))
            d.text((6, Y(m) - 8), lib.note_name(m), font=small, fill=(150, 160, 190))
    for i in range(i0, i1 + 1):
        start, ln = bars[i]
        d.line([(X(start), TOP - 6), (X(start), H - BOTTOM)], fill=(44, 50, 72))
        d.text((X(start) + 3, TOP - 22), str(i + 1), font=small, fill=(170, 180, 205))
        k = 1
        while k * score.beat16 < ln - 1e-6:
            xb = X(start + k * score.beat16)
            d.line([(xb, TOP), (xb, H - BOTTOM)], fill=(22, 26, 42))
            k += 1
    for start, name in notes["sections"]:
        if x0 <= start < x1:
            d.line([(X(start), 4), (X(start), H - BOTTOM)], fill=(110, 125, 165))
            d.text((X(start) + 4, 2), name, font=label, fill=(220, 228, 248))
    first = score.section(x0)
    if not any(x0 <= s < x1 for s, _ in notes["sections"]):
        d.text((LEFT + 4, 2), first, font=label, fill=(220, 228, 248))

    present = []
    for t in notes["tracks"]:
        c = tuple(t["colour"])
        shown = False
        for s, dur, m, v in t["events"]:
            if s > x1 or s + dur < x0:
                continue
            u = m if t["kind"] == "pitched" else t["u"]
            if not u0 - 0.5 <= u <= u1 + 0.5:
                continue
            shown = True
            k = 0.6 + 0.4 * v
            col = tuple(int(ch * k) for ch in c)
            if t["kind"] == "pitched":
                h = max(2.0, min(sy * 0.8, t.get("h", 4) * sy / 8))
                d.rounded_rectangle([X(s), Y(u) - h / 2, max(X(s) + 3, X(s + dur) - 1), Y(u) + h / 2], radius=h / 2, fill=col)
            else:
                r = 3
                d.ellipse([X(s) - r, Y(u) - r, X(s) + r, Y(u) + r], fill=col)
        if shown:
            present.append(t)

    for width, col in ((7, (0, 0, 0)), (3, colour)):
        for s in place["strokes"]:
            pts = [(X(x), Y(u)) for x, u in s]
            if len(pts) == 1:
                pts = pts * 2
            d.line(pts, fill=col, width=width, joint="curve")

    x = 8
    for t in present:
        name = t["name"]
        w = d.textlength(name, font=small)
        if x + w + 26 > W:
            break
        d.rounded_rectangle([x, H - 22, x + 14, H - 14], radius=3, fill=tuple(t["colour"]))
        d.text((x + 18, H - 26), name, font=small, fill=(200, 208, 228))
        x += w + 32
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path)
    return path


def draw(mark, notes):
    colour = HAND if mark["by"] == lib.LISTENER else OTHER
    base = os.path.join(lib.PICTURES, f"{mark['piece']}-{mark['version']}-{mark['id']}")
    if mark["kind"] == "ink":
        return picture(mark["place"], notes, colour, base + ".png")
    return [picture(e, notes, colour, f"{base}-{end}.png") if e["type"] == "ink" else None
            for e, end in zip(mark["ends"], ("from", "to"))]
