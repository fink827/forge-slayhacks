"""The picture a link preview shows, 1200 x 630: the machine, its name, the sentence that asked for it when there is one, its
parts and what its checks say, in the page's colours and font.

A shared machine's picture is drawn here from the meshes of its own build (picture3d.py), so it shows its real solids and nothing
anybody uploaded. The ready-made pictures (scripts/share_cards.py) use the same layout. Deterministic drawing code: no AI."""
from __future__ import annotations

import base64
import io
import math
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 630
# frontend/src/app/globals.css
GROUND, INK, SOFT, MUTED, DIM = (22, 21, 19), (246, 244, 240), (200, 196, 189), (172, 168, 160), (151, 147, 137)
ACCENT, OK, WARN, BAD = (240, 105, 45), (52, 211, 153), (251, 191, 36), (248, 113, 113)
MOVES = "#f0692d"                      # frontend/src/lib/stage.ts: made parts that move
FONT = os.path.join(os.path.dirname(__file__), "card_fonts", "LibreFranklin-latin.woff2")
LEFT, COLUMN = 64, 500                 # the words' column
BOX = (588, 36, 1170, 594)             # where the machine goes


# ------------------------------------------------------------------------------------------------ the words
@lru_cache(maxsize=64)
def font(size: int, weight: int = 400) -> ImageFont.FreeTypeFont:
    try:
        f = ImageFont.truetype(FONT, size)
        f.set_variation_by_axes([weight])
    except (OSError, ValueError):      # a copy of FORGE without the file still draws its pictures
        f = ImageFont.load_default(size)
    return f


@lru_cache(maxsize=4096)
def _drawn(ch: str) -> bool:
    """Whether the font has this character (the file holds the Latin ones only; another would be a box)."""
    f = font(32)
    m, none = f.getmask(ch), f.getmask("\U000F0000")
    return m.size != none.size or bytes(m) != bytes(none)


def clean(text: str) -> str:
    """One line of printable characters the font can draw."""
    return " ".join("".join(c if c.isspace() or (c.isprintable() and _drawn(c)) else " " for c in text).split())


def wrap(text: str, f: ImageFont.FreeTypeFont, width: float, lines: int) -> list[str]:
    """At most `lines` lines; what does not fit ends in an ellipsis. A word wider than a line is cut."""
    out, cur = [], ""
    for word in text.split():
        while f.getlength(word) > width:
            k = max(1, next((i for i in range(len(word), 0, -1) if f.getlength(word[:i]) <= width), 1))
            if cur:
                out.append(cur)
                cur = ""
            out.append(word[:k])
            word = word[k:]
        joined = f"{cur} {word}".strip()
        if f.getlength(joined) <= width:
            cur = joined
        else:
            out.append(cur)
            cur = word
    if cur:
        out.append(cur)
    if len(out) > lines:
        last = out[lines - 1]
        while last and f.getlength(last + "…") > width:
            last = last[:-1]
        out = out[:lines - 1] + [last.rstrip(" ,.;:") + "…"]
    return out


def number(v: float) -> str:
    return f"{v:.1f}".removesuffix(".0")


def verdict(facts: dict) -> tuple[str, str]:
    """(how many checks pass, what the others are) in the words of the site's cards; a warning or a failure is named."""
    c = facts["checks"]
    total = sum(c.get(k, 0) for k in ("pass", "warn", "fail", "unknown"))
    if c.get("pass", 0) == total:
        return (f"All {total} checks pass" if total != 1 else "The one check passes"), ""
    rest = []
    for key, one, many, names in (("fail", "1 fails", "{} fail", facts.get("failing") or []),
                                  ("warn", "1 warns", "{} warn", facts.get("warnings") or [])):
        n = c.get(key, 0)
        if n:
            said = one if n == 1 else many.format(n)
            rest.append(said + (": " + ", ".join(t[:1].lower() + t[1:] for t in names) if names else ""))
    if c.get("unknown", 0):
        rest.append(f"{c['unknown']} without a result")
    return f"{c.get('pass', 0)} of {total} checks pass", " · ".join(rest)


def sizes(facts: dict) -> str:
    parts = facts.get("parts")
    said = [f"{parts} part{'' if parts == 1 else 's'}"] if parts else []
    if facts.get("size_mm"):
        said.append(" × ".join(number(v) for v in facts["size_mm"]) + " mm")
    return "  ·  ".join(said)


# ------------------------------------------------------------------------------------------------ the layout
def ground(centre: tuple[int, int] = (880, 320)) -> Image.Image:
    """The page's dark ground: a faint drawing grid and a warm light where the machine stands."""
    y, x = np.mgrid[0:H, 0:W]
    d = np.hypot((x - centre[0]) / 1.25, y - centre[1])
    glow = np.clip(1 - d / 420, 0, 1) ** 2
    line = ((x % 42 == 0) | (y % 42 == 0)) * np.clip(1 - d / 560, 0, 1)
    rgb = np.array(GROUND, float) + glow[..., None] * np.array([22.0, 13.0, 7.0]) + line[..., None] * 24
    return Image.fromarray(rgb.clip(0, 255).astype(np.uint8), "RGB")


def brand(draw: ImageDraw.ImageDraw, x: int = LEFT, y: int = 52) -> None:
    mark = [(6, 4), (26, 4), (22, 11), (13, 11), (11.5, 15), (20, 15), (16.5, 21), (9.2, 21), (7, 28), (3, 28)]   # SiteNav.tsx
    big = Image.new("L", (32 * 16, 32 * 16), 0)
    ImageDraw.Draw(big).polygon([(px * 16, py * 16) for px, py in mark], fill=255)
    size = 46
    draw._image.paste(ACCENT, (x - 4, y - 6), big.resize((size, size), Image.LANCZOS))
    f = font(32, 750)
    at = x + 46
    for ch in "FORGE":
        draw.text((at, y - 2), ch, font=f, fill=INK)
        at += f.getlength(ch) + 2


def place(canvas: Image.Image, picture: Image.Image, box: tuple[int, int, int, int] = BOX) -> None:
    """`picture` (clear background), cut to what is drawn on it and fitted into `box`."""
    picture = picture.convert("RGBA")
    # a shadow that runs off the picture's own edge would end in a straight line: it fades out instead
    a = np.asarray(picture.getchannel("A"), np.float32)
    h, w = a.shape
    fade = np.clip(np.minimum(np.arange(w), np.arange(w)[::-1]) / (0.06 * w), 0, 1)[None, :]
    fade = fade * np.clip(np.minimum(np.arange(h), np.arange(h)[::-1]) / (0.06 * h), 0, 1)[:, None]
    picture.putalpha(Image.fromarray(np.where(a < 160, a * fade, a).astype(np.uint8), "L"))
    seen = picture.getchannel("A").point(lambda a: 255 if a > 24 else 0).getbbox()
    if not seen:
        return
    picture = picture.crop(seen)
    k = min((box[2] - box[0]) / picture.width, (box[3] - box[1]) / picture.height)
    picture = picture.resize((max(1, round(picture.width * k)), max(1, round(picture.height * k))), Image.LANCZOS)
    at = (round((box[0] + box[2] - picture.width) / 2), round((box[1] + box[3] - picture.height) / 2))
    canvas.paste(picture, at, picture)


def card(picture: Image.Image | None, facts: dict, by: str) -> Image.Image:
    """One machine. `facts`: name, request (or None), parts, size_mm, checks {pass, warn, fail, unknown}, warnings, failing.
    `by`: who made it, at the foot."""
    im = ground()
    if picture is not None:
        place(im, picture)
    d = ImageDraw.Draw(im)
    brand(d)
    name = clean(facts["name"]) or "A machine"
    for size in (54, 46, 40):
        f = font(size, 700)
        head = wrap(name, f, COLUMN, 2)
        if len(head) == 1 or size == 40:
            break
    y = 128
    for line in head:
        d.text((LEFT, y), line, font=f, fill=INK)
        y += round(size * 1.16)

    # the figures stand on the foot; the sentence has the room that is left
    foot = wrap(by, font(19), COLUMN, 2)
    bottom = H - 40 - 27 * len(foot)
    for i, line in enumerate(foot):
        d.text((LEFT, H - 40 - 27 * (len(foot) - i)), line, font=font(19), fill=DIM)
    passes, rest = verdict(facts)
    others = wrap(clean(rest), font(22, 500), COLUMN, 3) if rest else []
    c = facts["checks"]
    tone = BAD if c.get("fail") else WARN if c.get("warn") or c.get("unknown") else OK
    block = bottom - 30 - 30 * len(others) - 40 - 44
    asked = clean(facts.get("request") or "")
    if not asked:
        block = min(block, y + 30)      # nothing to quote: the figures follow the name
    d.text((LEFT, block), sizes(facts), font=font(25, 500), fill=SOFT)
    d.ellipse((LEFT, block + 55, LEFT + 14, block + 69), fill=tone)
    d.text((LEFT + 26, block + 44), passes, font=font(29, 650), fill=INK)
    for i, line in enumerate(others):
        d.text((LEFT, block + 87 + 30 * i), line, font=font(22, 500), fill=tone)

    room = (block - 22 - (y + 14)) // 34
    if asked and room >= 1:
        said = wrap("“" + asked + "”", font(24), COLUMN - 20, min(5, room))
        if not said[-1].endswith("”"):
            said[-1] += "”"
        top = y + 16
        d.rectangle((LEFT, top + 4, LEFT + 3, top + 34 * len(said) - 4), fill=ACCENT)
        for i, line in enumerate(said):
            d.text((LEFT + 20, top + 34 * i), line, font=font(24), fill=MUTED)
    return im


def page(pictures: list[Image.Image], head: str, sub: str, foot: str) -> Image.Image:
    """A page of the site: its heading, and one machine or a few."""
    im = ground((900, 315))
    d = ImageDraw.Draw(im)
    if len(pictures) == 1:
        place(im, pictures[0])
    else:
        rows = (len(pictures) + 1) // 2
        w, h = 276, min(192, (H - 72 - 14 * (rows - 1)) // rows)
        top = (H - rows * h - 14 * (rows - 1)) // 2
        for i, picture in enumerate(pictures):
            x, y = 588 + (i % 2) * (w + 14), top + (i // 2) * (h + 14)
            d.rounded_rectangle((x, y, x + w, y + h), 14, fill=(28, 27, 25), outline=(52, 50, 46))
            place(im, picture, (x + 10, y + 8, x + w - 10, y + h - 8))
    brand(d)
    for size in (58, 50, 44):
        f = font(size, 700)
        lines = wrap(head, f, COLUMN - 10, 4)
        if len(lines) <= 3:
            break
    y = 140
    for line in lines:
        d.text((LEFT, y), line, font=f, fill=INK)
        y += round(size * 1.14)
    for i, line in enumerate(wrap(sub, font(26), COLUMN - 20, 4)):
        d.text((LEFT, y + 22 + 36 * i), line, font=font(26), fill=MUTED)
    lines = wrap(foot, font(21, 500), COLUMN, 2)
    for i, line in enumerate(lines):
        d.text((LEFT, H - 40 - 30 * (len(lines) - i)), line, font=font(21, 500), fill=SOFT)
    return im


def jpeg(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88, optimize=True, subsampling=0)
    return buf.getvalue()


# ------------------------------------------------------------------------------------------------ a build's own picture
@dataclass
class Solid:
    """What picture3d.draw reads of a solid."""
    name: str
    color: str
    P: np.ndarray
    I: np.ndarray
    group: int | None


def _motion(build: dict) -> dict | None:
    return (build.get("run") or {}).get("motion") or build.get("motion")      # SystemViewport.tsx, `moving`


def solids_of(build: dict) -> list[Solid]:
    """Every solid of a build (the answer of /api/systems/build) with the colour the page draws it in."""
    groups = (_motion(build) or {}).get("groups") or []
    of = {n: k for k, g in enumerate(groups) for n in g["components"]}
    out = []
    for c in build["components"]:
        m = c["mesh"]
        P = np.frombuffer(base64.b64decode(m["positions"]), "<f4").reshape(-1, 3).astype(np.float64)
        I = np.frombuffer(base64.b64decode(m["indices"]), "<u4").reshape(-1, 3).astype(np.int64)
        if not len(I):
            continue
        orange = c["name"] in of and c["kind"] != "purchased" and not c.get("painted")
        out.append(Solid(c["name"], MOVES if orange else c["color"], P, I, of.get(c["name"])))
    return out


def hiding(solids: list[Solid], build: dict) -> set[str]:
    """Plates that lie over flat gears and would hide them: drawn see-through, as the page draws them while the gears run."""
    groups = (_motion(build) or {}).get("groups") or []
    gears = {n for g in groups for n in (g.get("mesh") or [])}
    if not groups or not gears or not all(abs(g["axis"][2]) > 0.99 for g in groups):
        return set()
    part_of = {c["name"]: c["part"] for c in build["components"]}
    turning = {n for g in groups for n in g["components"]}
    wheels = [s for s in solids if s.name in gears or part_of.get(s.name) in gears] or solids
    level = min((s.P[:, 2].min() + s.P[:, 2].max()) / 2 for s in wheels)
    w, d = build["bbox"]["size"][:2]
    return {s.name for s in solids if s.name not in turning and s.P[:, 2].min() > level
            and np.ptp(s.P[:, 0]) * np.ptp(s.P[:, 1]) > 0.25 * w * d}


def picture_of(build: dict, size: int = 720) -> Image.Image:
    from . import picture3d

    solids = solids_of(build)
    draw = lambda skip: Image.open(io.BytesIO(picture3d.draw(solids, None, size, skip=skip))).convert("RGBA")  # noqa: E731
    full = draw(frozenset())
    hide = hiding(solids, build)
    if not hide:
        return full
    # mostly the view without them, a little of the view with them (weighted by how opaque each pixel is)
    a, b = (np.asarray(x, np.float32) for x in (draw(frozenset(hide)), full))
    alpha = a[..., 3:] * 0.78 + b[..., 3:] * 0.22
    rgb = (a[..., :3] * a[..., 3:] * 0.78 + b[..., :3] * b[..., 3:] * 0.22) / np.maximum(alpha, 1e-6)
    return Image.fromarray(np.concatenate([rgb, alpha], axis=2).round().clip(0, 255).astype(np.uint8), "RGBA")


def facts_of(build: dict) -> dict[str, Any]:
    """What the page says about this build when it has just opened it."""
    count = {k: 0 for k in ("pass", "warn", "fail", "unknown")}
    for c in build["checks"]:
        count[c["status"] if c["status"] in count else "unknown"] += 1
    size = build["bbox"]["size"]
    return {"name": build["spec"]["name"], "request": None, "parts": len(build["parts"]),
            "size_mm": [round(float(v), 1) for v in size if math.isfinite(v)], "checks": count,
            "warnings": [c["title"] for c in build["checks"] if c["status"] == "warn"],
            "failing": [c["title"] for c in build["checks"] if c["status"] == "fail"]}


SHARED_BY = "Every part is built in CAD and checked by FORGE’s code."


def render(build: dict) -> tuple[bytes, dict]:
    """(the preview of a shared machine as a JPEG, its facts)."""
    facts = facts_of(build)
    return jpeg(card(picture_of(build), facts, SHARED_BY)), facts
