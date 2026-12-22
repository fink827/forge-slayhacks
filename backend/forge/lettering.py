"""Original block alphabet. Each base-32 digit is a row of five pixels, top first."""
import math
import unicodedata
from functools import cache
from typing import Literal

import cadquery as cq
from pydantic import BaseModel, Field, field_validator

ROWS = {
    "A": "evhhvhh", "B": "urhvhru", "C": "vgggggv", "D": "urhhhru",
    "E": "vgguggv", "F": "vgguggg", "G": "vggnhhv", "H": "hhhvhhh",
    "I": "v44444v", "J": "7111hve", "K": "hjmsmjh", "L": "ggggggv",
    "M": "hrrvlhh", "N": "hptnjhh", "O": "vhhhhhv", "P": "vhhvggg",
    "Q": "vhhhlnv", "R": "vhhvmjh", "S": "vggv11v", "T": "v444444",
    "U": "hhhhhhv", "V": "hhhrae4", "W": "hhllvrh", "X": "hreeerh",
    "Y": "hre4444", "Z": "v136cov", "0": "erhhhre", "1": "c44444v",
    "2": "v11vggv", "3": "v11f11v", "4": "hhhv111", "5": "vggv11f",
    "6": "vggvhhv", "7": "v113264", "8": "vhhvhhv", "9": "vhhv11v",
    " ": "0000000", ".": "0000004", ",": "000004c", "!": "4444404", "?": "v117404",
    "&": "eaecsvn", "-": "000e000", "'": "4400000", "#": "aavavaa",
    "+": "004e400", "/": "1136cog", ":": "0040040", "♥": "arvvve4",
}
MAX_CHARS = 32
MIN_HEIGHT = 5.6


def check_text(value: str) -> str:
    if len(value) > MAX_CHARS:
        raise ValueError(f"That is too long for one line: the lettering holds {MAX_CHARS} characters.")
    if not value.strip(" "):
        raise ValueError("Give some letters or symbols to print.")
    for c in value:
        if c not in ROWS and not "a" <= c <= "z":
            raise ValueError(f"FORGE can't draw “{c}” ({unicodedata.name(c, f'U+{ord(c):04X}').lower()}). It has the letters A to Z, numbers and . , ! ? & - ' # + / : ♥")
    return value


class TextOp(BaseModel, extra="forbid"):
    op: Literal["text"]
    text: str = Field(min_length=1, max_length=MAX_CHARS)
    x: float = Field(default=0, ge=-1000, le=1000)
    y: float = Field(default=0, ge=-1000, le=1000)
    z: float = Field(ge=-1000, le=1000)
    height: float = Field(ge=MIN_HEIGHT, le=100)
    depth: float = Field(ge=0.2, le=20)
    mode: Literal["add", "cut"] = "add"
    centered: bool = True

    _validate = field_validator("text")(check_text)


@cache
def outlines(char):
    """Cancel shared edges. Each remaining vertex has exactly one successor."""
    edges = set()
    for y, row in enumerate(reversed(ROWS[char])):
        for x in range(5):
            if int(row, 32) & (16 >> x):
                corners = [(x, y), (x+1, y), (x+1, y+1), (x, y+1)]
                for a, b in zip(corners, corners[1:] + corners[:1]):
                    if (b, a) in edges:
                        edges.remove((b, a))
                    else:
                        edges.add((a, b))
    links = dict(sorted(edges))
    assert len(links) == len(edges), char
    loops = []
    while links:
        start = point = next(iter(links))
        loop = []
        while True:
            loop.append(point)
            point = links.pop(point)
            if point == start:
                break
        # On this grid a corner's two neighbours differ in both coordinates.
        loops.append([p for i, p in enumerate(loop)
                      if all(a != b for a, b in zip(loop[i-1], loop[(i+1) % len(loop)]))])
    return loops


def _support_area(shape, z):
    """Upward faces at the baseline lose exactly the footprint of the lettering."""
    return sum(face.Area() for face in shape.Faces()
               if face.geomType() == "PLANE" and face.normalAt().z > 0.99999999
               and abs(face.Center().z - z) < 1e-6)


def apply_text(body, f: TextOp):
    unit = f.height / 7
    x = f.x - ((6 * len(f.text) - 1) * unit / 2 if f.centered else 0)
    y = f.y - (f.height / 2 if f.centered else 0)
    tools = []
    pixels = 0
    for c in f.text.upper():
        loops = outlines(c)
        if loops:
            wp = cq.Workplane("XY", origin=(x, y, f.z))
            for loop in loops:
                wp = wp.polyline([(a * unit, b * unit) for a, b in loop]).close()
            tools.extend(wp.extrude(f.depth if f.mode == "add" else -f.depth, combine=False).vals())
            pixels += sum(int(row, 32).bit_count() for row in ROWS[c])
        x += 6 * unit
    tool = cq.Compound.makeCompound(tools)
    result = body.union(tool) if f.mode == "add" else body.cut(tool)
    delta = result.val().Volume() - body.val().Volume()
    area = pixels * unit**2
    contact = _support_area(body.val(), f.z) - _support_area(result.val(), f.z)
    if (len(result.val().Solids()) != 1
            or not math.isclose(contact, area, rel_tol=1e-7, abs_tol=1e-6)
            or not math.isclose(delta if f.mode == "add" else -delta, area * f.depth,
                                rel_tol=1e-7, abs_tol=1e-6)):
        raise ValueError("Place all the text on a flat face with room for every stroke")
    return result
