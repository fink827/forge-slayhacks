"""The printable side of the build package: an assembly drawing and REPORT.pdf.

  drawing.pdf   sheet 1: top, front and right views of the placed system at one standard scale
                (third angle), an isometric view, the overall size from the exact bounding box, a
                title block that counts the check results. Sheet 2: an exploded isometric view
                with numbered balloons, and the parts list they point into. Then one dimensioned
                sheet per made part (part_sheets.py).
  REPORT.pdf    the first two sheets, then the text of ASSEMBLY.md and VALIDATION.md.

The report prints the lines of the two .md files themselves, so it cannot disagree with them. The views
are the single-part product's: OCC hidden-line removal read through `engine._svg_polylines`. A balloon's
leader ends on a pixel where its part is the nearest thing to the viewer (a depth buffer of the exploded
solids); a part that is covered everywhere gets no balloon, and the parts list says so.

Some shapes take hidden-line removal minutes (one modelled M5 thread: over two). The drawing is then
left out, the first sheet of the report says why, and the package is not held back. The sheets of the
parts that can be projected are still in drawing.pdf.
"""
from __future__ import annotations

import io
import os
import re
import tempfile
import time
import unicodedata

import cadquery as cq
import numpy as np
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas

from .. import engine
from ..report import ACCENT, INK, LINE, MUTED, STATUS, _view
from .build import Assembled
from .view import _explode

HONEST = "Designed and checked by FORGE; not built or tested"
DRAWING_BUDGET_S = 15.0   # no further view is started after this long; the drawing is then left out
M = 14 * mm
BLOCK = 46                # height of the title block
CLEAR = 0.3               # an exploded layout is good enough when every item shows this share of itself
SCALES = (0.1, 0.2, 0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 7.5, 10, 15, 20, 25, 50, 100)   # 1:n, as engineers' scales go
_UNIT = re.compile(r"(?<=\d) (?=(?:mm|N|kg|g|MPa|rev|m/s|s|%)(?![a-z])|× \d)|(?<=\d ×) (?=\d)|(?<=\bISO) (?=\d)")
#       ^ the spaces in "0.20 mm", "5 × 16" and "ISO 888": no line break there
# page right and page up in system coordinates, per view of engine.VIEWS (Z up; right × up points
# at the viewer)
AXES = {"front": ((1, 0, 0), (0, 0, 1)), "right": ((0, 1, 0), (0, 0, 1)), "top": ((1, 0, 0), (0, 1, 0)),
        "iso": ((1 / 2 ** .5, 1 / 2 ** .5, 0), (-1 / 6 ** .5, 1 / 6 ** .5, 2 / 6 ** .5))}
MARK_COLOR = {"PASS": STATUS["pass"], "WARNING": STATUS["warn"], "FAIL": STATUS["fail"], "NOT CHECKED": MUTED}
DIM_COLOR = HexColor("#2563eb")   # as report._view
_SUP = str.maketrans({"⁰": "^0", "⁴": "^4", "⁵": "^5", "⁶": "^6", "⁷": "^7", "⁸": "^8", "⁹": "^9", "\t": " ", "­": "-"})


# ------------------------------------------------------------------------------------ text
def printable(text: str) -> str:
    """The text as the PDF's standard fonts can print it: "?" for a character they do not have
    (reportlab would print a black box)."""
    font = pdfmetrics.getFont("Helvetica")
    fonts = [font, *font.substitutionFonts]

    def one(ch: str) -> str:
        if " " <= ch <= "~":
            return ch
        f, b = pdfmetrics.unicode2T1(ch, fonts)[0]
        return "?" if f.fontName == "ZapfDingbats" and b == b"n" and ch != "■" else ch
    return "".join(one(ch) for ch in str(text).translate(_SUP))


def squash(text: str) -> str:
    """Text for comparing what was printed with what a PDF reader gets back: no white space (lines
    wrap), no hyphens (pdfium replaces one at a line's end), one form per character (µ and μ)."""
    return re.sub(r"[\s­\x00-\x1f￾￿-]", "", unicodedata.normalize("NFKC", text))


def _split(text: str, font: str, size: float, width: float) -> list[str]:
    """Lines no wider than `width`. A number stays with its unit, and a word wider than the line (a
    long formula or id) is cut instead of running off the page."""
    def wide(t: str) -> bool:
        return pdfmetrics.stringWidth(t, font, size) > width
    lines = [""]
    for w in _UNIT.sub("\0", text).split():
        w = w.replace("\0", " ")
        if lines[-1] and not wide(f"{lines[-1]} {w}"):
            lines[-1] += " " + w
            continue
        if lines[-1]:
            lines.append("")
        while wide(w) and len(w) > 1:
            n = len(w) - 1
            while n > 1 and wide(w[:n]):
                n -= 1
            lines[-1:] = [w[:n], ""]
            w = w[n:]
        lines[-1] = w
    return lines


class _Doc:
    """A canvas that counts its pages and prints only characters its fonts have."""

    def __init__(self, title: str):
        self.buf, self.pages = io.BytesIO(), 0
        self.c = canvas.Canvas(self.buf, pagesize=A4)
        self.c.setTitle(printable(title))
        for meth in ("drawString", "drawCentredString", "drawRightString"):
            orig = getattr(self.c, meth)
            setattr(self.c, meth, lambda x, y, t, *a, _o=orig, **k: _o(x, y, printable(t), *a, **k))

    def page(self, size: tuple[float, float], title: str) -> tuple[float, float]:
        """Start a page with the header of the single-part report; returns (width, y below the header)."""
        if self.pages:
            self.c.showPage()
        self.pages += 1
        c, (W, H) = self.c, size
        c.setPageSize(size)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(M, H - M, "FORGE")
        c.setFillColor(ACCENT)
        c.circle(M + c.stringWidth("FORGE", "Helvetica-Bold", 13) + 4, H - M + 1, 2, stroke=0, fill=1)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 8)
        c.drawRightString(W - M, H - M, _split(printable(title), "Helvetica", 8, W - 2 * M - 70)[0])
        c.drawRightString(W - M, M - 14, f"Page {self.pages}")
        c.setStrokeColor(LINE)
        c.setLineWidth(1)
        c.line(M, H - M - 6, W - M, H - M - 6)
        return W, H - M - 12

    def done(self) -> tuple[bytes, int]:
        self.c.save()
        return self.buf.getvalue(), self.pages


# ------------------------------------------------------------------------------------ views
class NoDrawing(Exception):
    """Why this system gets no drawing, as a sentence for the report."""


def _in_time(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise NoDrawing(f"projecting this machine's views takes longer than the {DRAWING_BUDGET_S:.0f} s allowed for it.")


def _lines(shape: cq.Shape, right_up) -> list[list[tuple[float, float]]]:
    """Visible edges of one view, in millimetres along the page's right and up: the name of one of
    engine.VIEWS, or the two directions."""
    if isinstance(right_up, str):
        d, right_up = engine.VIEWS[right_up][0], AXES[right_up]
    else:
        d = tuple(float(v) for v in np.cross(*right_up))
    svg = cq.exporters.getSVG(shape, {"projectionDir": d, "showHidden": False, "width": 400, "height": 400, "showAxes": False})
    ax = gp_Ax2(gp_Pnt(), gp_Dir(*d))   # the frame the exporter projects into
    uv = np.array([[a.X(), a.Y(), a.Z()] for a in (ax.XDirection(), ax.YDirection())])
    turn = np.array(right_up) @ uv.T
    return [(np.array(pl) @ turn.T).tolist() for pl in engine._svg_polylines(svg)[0]]


def _bounds(lines: list) -> list[float]:
    pts = np.concatenate([np.array(pl) for pl in lines]) if lines else np.zeros((1, 2))
    return [*pts.min(axis=0).tolist(), *pts.max(axis=0).tolist()]


def views(built: Assembled, deadline: float = float("inf")) -> dict:
    """The four views in the format of engine.drawing_views. Hidden lines are left out, as is usual
    for an assembly. The bounds of the three orthographic views, and so the dimensions printed on
    them, are the build's exact bounding box, not the drawn lines."""
    shape = engine._display_compound(built.components)
    lo, hi = np.array(built.bbox["min"]), np.array(built.bbox["max"])
    out = {}
    for key, (_, label) in engine.VIEWS.items():
        _in_time(deadline)
        lines, ax = _lines(shape, key), np.array(AXES[key])
        out[key] = {"label": label, "visible": lines, "hidden": [],
                    "bounds": _bounds(lines) if key == "iso" else [*(ax @ lo).tolist(), *(ax @ hi).tolist()]}
    return out


def _past_screws(built: Assembled, points: dict[str, np.ndarray], move: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """`move` with every part that no screw holds (a wheel on a shaft) taken out past the screws whose
    heads it covers, so a screw is drawn between the parts it goes between. A set screw does not bolt
    its wheel down: it goes along with it, and out along its own axis. Changes `move`."""
    bolts = [j for j in built.joints if j.get("screw_id") and not j.get("press_on")]
    clamps = [j for j in built.joints if j.get("screw_id") and j.get("press_on")]
    held = {j["screw_id"] for j in clamps} | {q for j in bolts for q in [s["part"] for s in j.get("stack", [])] + [j["into"], j["at"].split(".")[0], j["screw_id"]]}
    gap = 0.04 * float(np.linalg.norm(built.bbox["size"]))

    def box(p, moved: bool) -> tuple[np.ndarray, np.ndarray]:
        pts = np.concatenate([points[c.name].reshape(-1, 3) + (move[c.name] if moved else 0) for c in p.world])
        return pts.min(axis=0), pts.max(axis=0)
    for q in (p for p in built.parts.values() if p.id not in held):
        (lo, hi), push = box(q, False), np.zeros(3)
        for s in (built.parts[j["screw_id"]] for j in bolts):
            head = s.transform[:3, 2]
            k = int(np.abs(head).argmax())
            (slo, shi), sign, across = box(s, False), np.sign(head[k]), [a for a in range(3) if a != k]
            if abs(head[k]) > 0.9 and sign * ((lo + hi) - (slo + shi))[k] > 0 and all(lo[a] < shi[a] and hi[a] > slo[a] for a in across):
                (mlo, mhi), (tlo, thi) = box(q, True), box(s, True)
                need = thi[k] + gap - mlo[k] if sign > 0 else mhi[k] - tlo[k] + gap
                if need > abs(push[k]):
                    push[k] = sign * need
        for c in q.world:
            move[c.name] = move[c.name] + push
    for j in clamps:
        for c in built.parts[j["screw_id"]].world:
            move[c.name] = move[c.name] + move[built.parts[j["into"]].world[0].name]
    return move


def _stacked(built: Assembled, points: dict[str, np.ndarray], space: float = 0.04) -> dict[str, np.ndarray]:
    """Per solid, a shift that pulls the system apart along one line, the direction most screws point:
    parts keep their order along it, and each moves until its box is `space` (a share of the system's
    diagonal) clear of those before it. A
    screw comes after everything it clamps, on its head's side. A drawing aid, as view._explode is.
    `points`: the vertices of each solid's triangles, by name."""
    screws = {j["screw_id"]: j for j in built.joints if j.get("screw_id")}
    along = [int(np.abs(built.parts[i].transform[:3, 2]).argmax()) for i in screws]
    k = max(range(3), key=lambda a: (along.count(a), a))   # no screws: Z
    across, gap = [a for a in range(3) if a != k], space * float(np.linalg.norm(built.bbox["size"]))
    lo, hi, key = {}, {}, {}
    for p in built.parts.values():
        pts = np.concatenate([points[c.name].reshape(-1, 3) for c in p.world]).round(4)
        lo[p.id], hi[p.id] = pts.min(axis=0), pts.max(axis=0)
        key[p.id] = (lo[p.id][k] + hi[p.id][k]) / 2
    for i, j in screws.items():
        head = built.parts[i].transform[k, 2]
        held = [key[q] for q in {s["part"] for s in j.get("stack", [])} | {j["into"], j["at"].split(".")[0]} if q in key and q not in screws]
        if abs(head) > 0.5:
            key[i] = max([hi[i][k], *held]) if head > 0 else min([lo[i][k], *held]) - 1e-6
    out: dict[str, float] = {}
    for i in sorted(key, key=key.get):   # a tie keeps the order of the specification: a plate, then the bearing in it
        out[i] = max((hi[q][k] + d + gap - lo[i][k] for q, d in out.items()
                      if all(lo[i][a] < hi[q][a] - 1e-6 and hi[i][a] > lo[q][a] + 1e-6 for a in across)), default=0.0)
    return {c.name: np.eye(3)[k] * out[p.id] for p in built.parts.values() for c in p.world}


def _triangles(shape: cq.Shape, tol: float) -> np.ndarray:
    """(n, 3, 3) triangles of a copy of the solid (meshing the build's own solids would change what
    their bounding boxes measure). Through a binary STL file: reading the mesh face by face took
    seconds for a gear."""
    with tempfile.TemporaryDirectory() as tmp:
        f = os.path.join(tmp, "s.stl")
        shape.copy().exportStl(f, tol, 0.5, ascii=False)
        with open(f, "rb") as fh:
            raw = fh.read()
    return np.frombuffer(raw, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84)["v"].astype(float)


def _seen(solids: list[tuple[int, np.ndarray]], px: int) -> tuple[dict[int, tuple[float, float] | None], float]:
    """(per item number, a point of the isometric view where that item is the nearest thing to the
    viewer: the middle of the largest visible patch of one of its solids, or None: covered everywhere;
    the smallest share of itself any of those solids shows). A part seen only through a hole in
    another has a point but a small share. `solids`: (item, triangles)."""
    from scipy.ndimage import distance_transform_edt

    right, up = np.array(AXES["iso"])
    frame = np.array([right, up, np.cross(right, up)])
    t3 = [t @ frame.T for _, t in solids]   # millimetres
    tris = [t.copy() for t in t3]           # pixels, below
    flat = np.concatenate([t.reshape(-1, 3) for t in tris])[:, :2]
    start, end = flat.min(axis=0), flat.max(axis=0)
    mm_px = max(*(end - start), 1e-6) / px
    W, H = (int(v) + 2 for v in (end - start) / mm_px)
    depth, solid = np.full((H, W), -np.inf), np.full((H, W), -1)
    face = np.zeros((H, W))   # a number for the way each pixel's surface faces, so an edge is a jump in it
    whole = []   # pixels each solid would cover by itself
    for k, P in enumerate(tris):
        alone = np.zeros((H, W), bool)
        P[..., :2] = (P[..., :2] - start) / mm_px
        area = (P[:, 1, 0] - P[:, 0, 0]) * (P[:, 2, 1] - P[:, 0, 1]) - (P[:, 1, 1] - P[:, 0, 1]) * (P[:, 2, 0] - P[:, 0, 0])
        low, high = np.ceil(P[..., :2].min(axis=1)).astype(int), np.floor(P[..., :2].max(axis=1)).astype(int)
        front = (area > 1e-9) & (low <= high).all(axis=1)   # facing the viewer and over at least one pixel centre
        normal = np.cross(t3[k][:, 1] - t3[k][:, 0], t3[k][:, 2] - t3[k][:, 0])
        facing = normal @ (0.5, 0.3, 0.8) / np.maximum(np.linalg.norm(normal, axis=1), 1e-12)
        for (A, B, C), ar, way, (i0, j0), (i1, j1) in zip(P[front], area[front], facing[front], low[front].tolist(), high[front].tolist()):
            X, Y = np.arange(i0, i1 + 1)[None, :] - A[0], np.arange(j0, j1 + 1)[:, None] - A[1]
            wb = (X * (C[1] - A[1]) - Y * (C[0] - A[0])) / ar
            wc = ((B[0] - A[0]) * Y - (B[1] - A[1]) * X) / ar
            z = A[2] + wb * (B[2] - A[2]) + wc * (C[2] - A[2])
            box = (slice(j0, j1 + 1), slice(i0, i1 + 1))
            inside = (wb >= -1e-9) & (wc >= -1e-9) & (wb + wc <= 1 + 1e-9)
            alone[box] |= inside
            hit = inside & (z > depth[box])
            depth[box][hit], solid[box][hit], face[box][hit] = z[hit], k, way
        whole.append(max(int(alone.sum()), 1))
    edge = np.zeros((H, W), bool)
    edge[:, 1:] |= np.abs(np.diff(face, axis=1)) > 0.05
    edge[1:] |= np.abs(np.diff(face, axis=0)) > 0.05
    best: dict[int, tuple[float, tuple[float, float] | None, float]] = {item: (1.0, None, 0.0) for item, _ in solids}
    for k, (item, _) in enumerate(solids):   # over one pixel from the patch's edge, so the dot sits on the part
        d = distance_transform_edt(np.pad(solid == k, 1))[1:-1, 1:-1]
        if d.max() > best[item][0]:
            flat_part = distance_transform_edt(np.pad((solid == k) & ~edge, 1))[1:-1, 1:-1]   # clear of edges and holes, if there is room
            j, i = np.unravel_index(int((flat_part if flat_part.max() > 3 else d).argmax()), d.shape)
            best[item] = (float(d.max()), (float(start[0] + i * mm_px), float(start[1] + j * mm_px)),
                          int((solid == k).sum()) / whole[k])
    return {item: at for item, (_, at, _) in best.items()}, min((share for *_, share in best.values()), default=1.0)


def exploded(built: Assembled, rows: list[dict], px: int = 400, deadline: float = float("inf")) -> dict:
    """{lines, bounds, anchors: {item: point or None}} of the exploded isometric view. The layout is
    the page's exploded view; when that leaves an item covered, or all but covered, the stacked
    layout, with more space between the parts until each shows. If none does, the one that shows most."""
    item_of = {pid: r["item"] for r in rows for pid in r["ids"]}
    solids = [(c.name, item_of[p.id], c.shape) for p in built.parts.values() for c in p.world]
    tol = max(float(np.linalg.norm(built.bbox["size"])) / px, 0.05)
    tris = [_triangles(s, tol) for _, _, s in solids]

    points = {name: t for (name, _, _), t in zip(solids, tris)}

    def layouts():
        # the page moves every solid by itself; here a motor keeps its shaft: each part goes with its largest solid
        by = {e["component"]: np.array(e["direction"]) * e["distance"] for e in _explode(built)}
        lead = {p.id: max(p.world, key=lambda c: float(np.prod(np.ptp(points[c.name].reshape(-1, 3), axis=0)))).name for p in built.parts.values()}
        yield _past_screws(built, points, {c.name: by[lead[p.id]] for p in built.parts.values() for c in p.world})
        for space in (0.04, 0.1, 0.2, 0.3):
            yield _stacked(built, points, space)
    best = None
    for move in layouts():
        anchors, share = _seen([(item, t + move[name]) for (name, item, _), t in zip(solids, tris)], px)
        score = (-list(anchors.values()).count(None), min(share, CLEAR))
        if best is None or score > best[0]:
            best = (score, move, anchors)
        if best[0] == (0, CLEAR) or time.monotonic() > deadline - DRAWING_BUDGET_S / 2:   # the rest is for projecting it
            break
    _, move, anchors = best
    _in_time(deadline)
    lines = _lines(cq.Compound.makeCompound([s.moved(cq.Location(cq.Vector(*move[n]))) for n, _, s in solids]), "iso")
    return {"lines": lines, "bounds": _bounds(lines), "anchors": anchors}


def drawing(built: Assembled, rows: list[dict]) -> tuple[dict, dict]:
    """(views, exploded view), or NoDrawing with the reason."""
    # a template gives a solid a simplified display_shape when the real one is too heavy to project
    heavy = [p.label for p in built.parts.values() if any(c.display_shape is not None for c in p.components)]
    if heavy:
        raise NoDrawing(f"{', '.join(heavy)} {'has' if len(heavy) == 1 else 'have'} modelled threads, which take minutes to project.")
    deadline = time.monotonic() + DRAWING_BUDGET_S
    try:
        return views(built, deadline), exploded(built, rows, deadline=deadline)
    except NoDrawing:
        raise
    except Exception as e:   # a kernel error in a projection is no reason to lose the CAD files
        raise NoDrawing(f"the projection failed ({type(e).__name__}).") from e


def _cross(p, a, q, b) -> bool:
    def side(u, v, w):
        return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0]) > 0
    return side(p, a, q) != side(p, a, b) and side(q, b, p) != side(q, b, a)


def balloons(points: dict[int, tuple[float, float]], box: tuple[float, float, float, float], r: float) -> dict[int, tuple[float, float]]:
    """Where each item's balloon goes: two columns at the sides of `box`, each balloon as near its
    part's height as its neighbours allow, then swapped until no two leaders cross."""
    x0, y0, x1, y1 = box
    order = sorted(points, key=lambda i: points[i][0])
    out: dict[int, tuple[float, float]] = {}
    for x, col in ((x0 + r, order[:len(order) // 2]), (x1 - r, order[len(order) // 2:])):
        pitch = min(2 * r + 4, (y1 - y0 - 2 * r) / max(len(col) - 1, 1))
        ys: list[float] = []
        for i in sorted(col, key=lambda i: -points[i][1]):
            ys.append(min(points[i][1], y1 - r, ys[-1] - pitch if ys else y1 - r))
        for k in range(len(ys) - 1, -1, -1):
            ys[k] = max(ys[k], y0 + r + (len(ys) - 1 - k) * pitch)
        out |= {i: (x, y) for i, y in zip(sorted(col, key=lambda i: -points[i][1]), ys)}
    ids = list(out)
    for _ in range(len(ids) ** 2):   # each swap shortens the leaders, so this ends; the count is a backstop
        pair = next(((i, j) for k, i in enumerate(ids) for j in ids[k + 1:] if _cross(points[i], out[i], points[j], out[j])), None)
        if pair is None:
            break
        out[pair[0]], out[pair[1]] = out[pair[1]], out[pair[0]]
    return out


# ------------------------------------------------------------------------------------ sheets
def results(validation_md: str, names: bool = True) -> str:
    """One line for the title block, read from VALIDATION.md: how many checks have each status, the
    ones that did not pass by name, and what was done about strength."""
    found = re.findall(rf"^## (.+): ({'|'.join(MARK_COLOR)})$", validation_md, re.M)
    if not found:
        return ""
    said = []
    for mark in ("FAIL", "WARNING", "NOT CHECKED", "PASS"):
        titles = [t for t, m in found if m == mark]
        if titles:
            said.append(f"{len(titles)} {mark}" + (f" ({', '.join(titles)})" if names and mark != "PASS" else ""))
    fea = re.search(r"\d+ analysed, \d+ not checked", validation_md)
    return f"{len(found)} checks: {', '.join(said)} · strength of the parts: {fea[0] if fea else 'not run'}"


def _title_block(doc: _Doc, built: Assembled, rows: list[dict], validation_md: str, note: str, y: float, w: float,
                 part: str = "") -> None:
    """`part`: on the sheet of one made part, its name; its size is then in the sheet, not here."""
    c, x, h, qty = doc.c, M, BLOCK, sum(r["qty"] for r in rows)
    made = sum(r["qty"] for r in rows if r["process"] != "Purchased")
    c.setStrokeColor(LINE)
    c.setLineWidth(1)
    c.rect(x, y, w, h)
    c.setFillColor(INK)
    name, size = printable(built.resolved.spec.name + (f" · {part}" if part else "")), 12.0
    while size > 6 and c.stringWidth(name, "Helvetica-Bold", size) > w * 0.55:
        size -= 0.5
    c.setFont("Helvetica-Bold", size)
    c.drawString(x + 8, y + h - 16, name)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(x + 8, y + 19, HONEST)
    checks, size = next(((t, z) for z, names in ((8, True), (7.5, True), (7, True), (8, False))
                         if c.stringWidth(t := printable(results(validation_md, names)), "Helvetica", z) < w - 16 or not names))
    c.setFont("Helvetica", size)
    c.drawString(x + 8, y + 8, checks)
    c.setFont("Helvetica", 8)
    c.drawRightString(x + w - 8, y + h - 16, f"{qty} parts: {made} made, {qty - made} purchased · {time.strftime('%Y-%m-%d')}")
    c.setFillColor(MUTED)
    c.drawRightString(x + w - 8, y + 19, ("" if part else "Overall size " + " × ".join(f"{v:.1f}" for v in built.bbox["size"]) + " mm (exact geometry) · ") + note)


def _parts_table(doc: _Doc, rows: list[dict], anchors: dict, x: float, y: float, w: float, floor: float, title: str) -> None:
    """One row per bill-of-materials item, in the largest text that fits the sheet; a list too long
    for it in the smallest goes on further sheets."""
    c = doc.c

    def layout(size: float) -> tuple[list, list]:
        fixed = [2.6 * size + 6, 2.4 * size + 6, 6.4 * size + 8]
        rest = w - sum(fixed)
        cols = [("Item", fixed[0]), ("Qty", fixed[1]), ("Part", rest * 0.42), ("Make or buy", fixed[2]), ("Source of dimensions", rest * 0.58)]
        out = []
        for r in rows:
            source = r["source"] or f"This design ({r['material']})"
            if anchors.get(r["item"], ()) is None:
                source += ". No balloon: covered by other parts in this view"
            cells = [_split(printable(t), "Helvetica", size, cw - 5) for t, (_, cw) in
                     zip((str(r["item"]), str(r["qty"]), r["part"], r["process"], source), cols)]
            out.append((cells, max(map(len, cells)) * (size + 1) + 4))
        return cols, out

    for size in (8, 7.5, 7):
        cols, cells_of = layout(size)
        if y - 13 - sum(h for _, h in cells_of) >= floor:
            break

    def head(y: float) -> float:
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Bold", size - 0.5)
        cx = x
        for t, cw in cols:
            c.drawString(cx, y, t)
            cx += cw
        return y - 5
    y = head(y - 8)
    for k in range(len(rows)):
        cells, h = cells_of[k]
        if y - h < floor:
            W, y = doc.page(landscape(A4), title + " (continued)")
            x, w, floor = M, W - 2 * M, M
            cols, cells_of = layout(size)
            cells, h = cells_of[k]
            y = head(y - 8)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(x, y, x + w, y)
        c.setFillColor(INK)
        c.setFont("Helvetica", size)
        cx = x
        for lines, (_, cw) in zip(cells, cols):
            for n, t in enumerate(lines):
                c.drawString(cx, y - (size + 1) * (n + 1), t)
            cx += cw
        y -= h


DIM = 26   # room for the dimension left of and below a view


def _ortho(c: canvas.Canvas, view: dict, x: float, y: float, w: float, h: float, s: float) -> None:
    """One view at `s` points per millimetre, in the middle of its box, with its overall dimensions.
    Boxes of one column (or row) hold views of one width (or height), so the views line up."""
    c.setStrokeColor(LINE)
    c.setLineWidth(1)
    c.rect(x, y, w, h)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 7)
    c.drawString(x + 4, y + h - 10, view["label"].upper())
    x0, y0, x1, y1 = view["bounds"]
    ox = x + DIM + (w - DIM - 8 - (x1 - x0) * s) / 2 - x0 * s
    oy = y + DIM + (h - DIM - 14 - (y1 - y0) * s) / 2 - y0 * s
    _polylines(c, view["visible"], ox, oy, s, 0.6)
    X0, X1, Y0, Y1 = ox + x0 * s, ox + x1 * s, oy + y0 * s, oy + y1 * s
    yb, xl = Y0 - 10, X0 - 10
    c.setStrokeColor(DIM_COLOR)
    c.setFillColor(DIM_COLOR)
    c.setLineWidth(0.4)
    for a, b in (((X0, Y0 - 3), (X0, yb - 3)), ((X1, Y0 - 3), (X1, yb - 3)), ((X0, yb), (X1, yb)),
                 ((X0 - 3, Y0), (xl - 3, Y0)), ((X0 - 3, Y1), (xl - 3, Y1)), ((xl, Y0), (xl, Y1))):
        c.line(*a, *b)
    for px, py, dx, dy in ((X0, yb, 1, 0), (X1, yb, -1, 0), (xl, Y0, 0, 1), (xl, Y1, 0, -1)):
        p = c.beginPath()
        p.moveTo(px, py)
        p.lineTo(px + dx * 4 - dy * 1.4, py + dy * 4 + dx * 1.4)
        p.lineTo(px + dx * 4 + dy * 1.4, py + dy * 4 - dx * 1.4)
        p.close()
        c.drawPath(p, fill=1, stroke=0)
    c.setFont("Helvetica", 8)
    c.drawCentredString((X0 + X1) / 2, yb - 9, f"{x1 - x0:.2f}".rstrip("0").rstrip("."))
    c.saveState()
    c.translate(xl - 4, (Y0 + Y1) / 2)
    c.rotate(90)
    c.drawCentredString(0, 0, f"{y1 - y0:.2f}".rstrip("0").rstrip("."))
    c.restoreState()


def _polylines(c: canvas.Canvas, lines: list, ox: float, oy: float, s: float, width: float) -> None:
    c.setStrokeColor(INK)
    c.setLineWidth(width)
    for pl in lines:
        p = c.beginPath()
        p.moveTo(ox + pl[0][0] * s, oy + pl[0][1] * s)
        for px, py in pl[1:]:
            p.lineTo(ox + px * s, oy + py * s)
        c.drawPath(p)


def arrange(size: list[float], w: float, h: float) -> tuple[float, float, float, str]:
    """How sheet 1 shares w × h points between the views of a system of `size` (x, y, z): (width of
    the left column, height of the upper row, points per mm, the scale as text). One scale for the
    three orthographic views, the largest of SCALES that fits."""
    x, y, z = (max(float(v), 1e-6) for v in size)
    ew, eh = DIM + 16, DIM + 15   # what a box needs besides the view
    left = ew + (w - 2 * ew) * min(max(x / (x + y), 0.3), 0.7)
    upper = eh + (h - 2 * eh) * min(max(y / (y + z), 0.3), 0.7)
    most = min((left - ew) / x, (w - left - ew) / y, (upper - eh) / y, (h - upper - eh) / z)
    n = next((n for n in SCALES if mm / n <= most), None)
    if n is None:
        return left, upper, most, "not to scale"
    return left, upper, mm / n, f"{1 / n:g}:1 on A4" if n < 1 else f"1:{n:g} on A4"


def _drawing_pages(doc: _Doc, built: Assembled, rows: list[dict], validation_md: str, vs: dict, ex: dict) -> None:
    c, size, name = doc.c, landscape(A4), built.resolved.spec.name
    W, top = doc.page(size, f"{name} · assembly drawing")
    low = M + BLOCK + 8
    left, upper, s, scale = arrange(built.bbox["size"], W - 2 * M - 8, top - low - 8)
    right, lower, x2, y2 = W - 2 * M - 8 - left, top - low - 8 - upper, M + left + 8, top - upper
    # third angle: top above front, right beside it
    _ortho(c, vs["top"], M, y2, left, upper, s)
    _view(c, vs["iso"], x2, y2, right, upper)
    _ortho(c, vs["front"], M, low, left, lower, s)
    _ortho(c, vs["right"], x2, low, right, lower, s)
    _title_block(doc, built, rows, validation_md, f"third-angle projection · top, front, right {scale} · isometric not to scale", M, W - 2 * M)

    title = f"{name} · exploded view and parts list"
    W, top = doc.page(size, title)
    _title_block(doc, built, rows, validation_md, "exploded view not to scale", M, W - 2 * M)
    bx, by, bw, bh = M, low, (W - 2 * M) * 0.56, top - low
    c.setStrokeColor(LINE)
    c.rect(bx, by, bw, bh)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 7)
    c.drawString(bx + 4, by + bh - 10, "EXPLODED ISOMETRIC: PARTS MOVED APART TO SHOW THEM")
    x0, y0, x1, y1 = ex["bounds"]
    s = min((bw - 80) / max(x1 - x0, 1e-6), (bh - 34) / max(y1 - y0, 1e-6))
    ox, oy = bx + bw / 2 - (x0 + x1) / 2 * s, by + (bh - 14) / 2 - (y0 + y1) / 2 * s
    _polylines(c, ex["lines"], ox, oy, s, 0.45)
    pts = {i: (ox + a[0] * s, oy + a[1] * s) for i, a in ex["anchors"].items() if a is not None}
    r = 8.0
    for i, (cx, cy) in balloons(pts, (bx + 6, by + 6, bx + bw - 6, by + bh - 16), r).items():
        px, py = pts[i]
        c.setStrokeColor(ACCENT)
        c.setFillColor(ACCENT)
        c.setLineWidth(0.6)
        c.line(cx + (r if px > cx else -r), cy, px, py)
        c.circle(px, py, 1.4, stroke=0, fill=1)
        c.circle(cx, cy, r, stroke=1, fill=0)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 8)
        c.drawCentredString(cx, cy - 2.8, str(i))
    _parts_table(doc, rows, ex["anchors"], bx + bw + 10, top, W - M - bx - bw - 10, by, title)


def _no_drawing_page(doc: _Doc, built: Assembled, rows: list[dict], validation_md: str, why: str) -> None:
    title = f"{built.resolved.spec.name} · parts list"
    W, top = doc.page(landscape(A4), title)
    _title_block(doc, built, rows, validation_md, "no assembly drawing", top - BLOCK, W - 2 * M)
    doc.c.setFillColor(INK)
    doc.c.setFont("Helvetica", 8)
    y = top - BLOCK
    for t in _split(printable(f"No assembly drawing: {why}"), "Helvetica", 8, W - 2 * M):
        y -= 12
        doc.c.drawString(M, y, t)
    _parts_table(doc, rows, {}, M, y - 8, W - 2 * M, M, title)


# ------------------------------------------------------------------------------------ the report's text
def _clauses(line: str, font: str, size: float, width: float) -> list[str]:
    """A paragraph over five lines long that is mostly a list run together with semicolons (what
    holds each part along its axis): its sentences, and that list one clause to a line, marked
    "- ". The words and their order stay as they are. Anything else comes back whole."""
    if len(_split(line, font, size, width)) <= 5:
        return [line]
    out, plain = [], []
    for sentence in re.split(r"(?<=\.) ", line):
        items = re.split(r"(?<=;) ", sentence)
        if len(items) < 5:
            plain.append(sentence)
            continue
        if plain:
            out.append(" ".join(plain))
            plain = []
        out += ["- " + t for t in items]
    return out + ([" ".join(plain)] if plain else []) if out else [line]


def _markdown_pages(doc: _Doc, md: str, title: str) -> None:
    """Print a package .md file: the subset package.py writes (headings, lists, numbered steps, `code`)."""
    c = doc.c
    W, y = doc.page(A4, title)
    y -= 6
    lines = [t for raw in md.splitlines() for t in _clauses(printable(raw.replace("`", "")), "Helvetica", 8.5, W - 2 * M)]
    for before, line in zip(["", *lines], lines):
        if not line.strip():
            y -= 4 if before.strip() else 0   # two blank lines are one
            continue
        x, font, size, color, keep, number = M, "Helvetica", 8.5, INK, 0, ""
        if m := re.match(r"(#+) (.*)", line):
            level, line = len(m[1]), m[2]
            font, size, keep = "Helvetica-Bold", {1: 14, 2: 10.5}.get(level, 9.5), 48
            y -= 5 if level > 1 else 8
        elif m := re.match(r"( *)- (.*)", line):
            x, line = M + (28 if m[1] else 10), m[2]
        elif m := re.match(r"(\d+\.) (.*)", line):
            x, number, line, keep = M + 18, m[1], m[2], 22
        elif line == "Assumptions:":
            keep = 22
        elif re.match(r"Basis: ", line):
            color = MUTED
        mark = next((m for m in MARK_COLOR if keep == 48 and line.endswith(": " + m)), None)
        if mark:
            x += 11
        parts = _split(line, font, size, W - M - x)
        lead = size * 1.3
        if y - lead * min(len(parts), 3) - keep < M:
            W, y = doc.page(A4, title + " (continued)")
            y -= 6
        for k, t in enumerate(parts):
            y -= lead
            if y < M:
                W, y = doc.page(A4, title + " (continued)")
                y -= 6 + lead
            if k == 0 and mark:
                c.setFillColor(MARK_COLOR[mark])
                c.rect(M, y, 7, 7, stroke=0, fill=1)
            elif k == 0 and number:
                c.setFillColor(color)
                c.setFont(font, size)
                c.drawString(M, y, number)
            elif k == 0 and x > M:
                c.setFillColor(MUTED)
                c.circle(x - 5, y + 2.8, 1, stroke=0, fill=1)
            c.setFillColor(color)
            c.setFont(font, size)
            c.drawString(x, y, t)


def read_back(data: bytes, pages: int, expect: list[str]) -> dict:
    """Open the PDF again: the page count, and that a reader can extract each expected text."""
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
        text = squash("".join(p.get_textpage().get_text_range() for p in pdf))
        n = len(pdf)
        pdf.close()
    except Exception as e:
        return {"ok": False, "error": f"the PDF does not open: {e}"}
    missing = [t for t in expect if squash(printable(t)) not in text]
    return {"ok": n == pages and not missing, "pages": n, "expected_pages": pages, "missing": missing}


def sheets(built: Assembled, rows: list[dict], assembly_md: str, validation_md: str) -> tuple[list[tuple[str, bytes, dict]], dict]:
    """([(file name, PDF, read-back report)], {seconds, no_drawing}): drawing.pdf and REPORT.pdf, or
    REPORT.pdf alone when neither the system nor any part can be projected. `no_drawing`: why there
    is no assembly drawing."""
    from . import part_sheets   # it draws with this module's helpers

    t0, name, why = time.monotonic(), built.resolved.spec.name, None
    try:
        vs, ex = drawing(built, rows)
    except NoDrawing as e:
        why = str(e)
    t1 = time.monotonic()
    parts = part_sheets.part_sheets(built, rows)
    out = []
    for fname in ("drawing.pdf", "REPORT.pdf"):
        if fname == "drawing.pdf" and why is not None and all(p.why for p in parts):
            continue   # nothing to draw
        doc = _Doc(name)
        expect = [name, HONEST, *(r["part"] for r in rows)]
        if why is None:
            _drawing_pages(doc, built, rows, validation_md, vs, ex)
        else:
            _no_drawing_page(doc, built, rows, validation_md, why)
        if fname == "drawing.pdf":
            for p in parts:
                part_sheets.pages(doc, built, rows, validation_md, p)
            expect += [f"{name} · {p.label}" for p in parts]
        else:
            _markdown_pages(doc, assembly_md, f"{name} · assembly")
            _markdown_pages(doc, validation_md, f"{name} · validation")
            expect += [ln.lstrip("# ") for ln in validation_md.splitlines() if ln.startswith("#")]
        data, pages = doc.done()
        out.append((fname, data, read_back(data, pages, expect)))
    return out, {"seconds": round(time.monotonic() - t0, 2), "no_drawing": why, "part_sheets": len(parts),
                 "part_sheets_seconds": round(time.monotonic() - t1, 2), "parts_without_views": {p.ids[0]: p.why for p in parts if p.why}}
