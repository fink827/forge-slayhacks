"""ISO 286 limits and fits for holes and shafts up to 180 mm (hole-basis system).

Tables from ISO 286-1 / ISO 286-2, values in micrometres per nominal-size range:

- standard tolerance grades IT5 … IT11;
- shaft fundamental deviations: d, e, f, g, h (upper deviation es, clearance side) and
  k, m, n, p (lower deviation ei, transition and interference side); js is ±IT/2;
- the hole is always H (lower deviation 0), the usual hole-basis choice because one reamer or
  drill size then serves every fit.

`fit(*parse("25 H7/g6"))` gives both sets of limits and the smallest and largest clearance, and
names the kind of fit. Nothing here is specific to 3D printing: an FDM printer holds roughly
±0.1 to ±0.2 mm, coarser than every band tabulated here, so `printing_note` says how to reach
the fit (drill or ream the hole) and what clearance to design between two printed parts.
"""
from __future__ import annotations

import re

# upper limit of each nominal-size range (over the previous value, up to and including this one)
RANGES = (3, 6, 10, 18, 30, 50, 80, 120, 180)
IT: dict[int, tuple[int, ...]] = {
    5:  (4, 5, 6, 8, 9, 11, 13, 15, 18),
    6:  (6, 8, 9, 11, 13, 16, 19, 22, 25),
    7:  (10, 12, 15, 18, 21, 25, 30, 35, 40),
    8:  (14, 18, 22, 27, 33, 39, 46, 54, 63),
    9:  (25, 30, 36, 43, 52, 62, 74, 87, 100),
    10: (40, 48, 58, 70, 84, 100, 120, 140, 160),
    11: (60, 75, 90, 110, 130, 160, 190, 220, 250),
}
# shafts on the clearance side: upper deviation es
ES: dict[str, tuple[int, ...]] = {
    "d": (-20, -30, -40, -50, -65, -80, -100, -120, -145),
    "e": (-14, -20, -25, -32, -40, -50, -60, -72, -85),
    "f": (-6, -10, -13, -16, -20, -25, -30, -36, -43),
    "g": (-2, -4, -5, -6, -7, -9, -10, -12, -14),
    "h": (0, 0, 0, 0, 0, 0, 0, 0, 0),
}
# shafts on the transition / interference side: lower deviation ei
# (k as tabulated for grades IT4 to IT7, which is where k fits are used)
EI: dict[str, tuple[int, ...]] = {
    "k": (0, 1, 1, 1, 2, 2, 2, 3, 3),
    "m": (2, 4, 6, 7, 8, 9, 11, 13, 15),
    "n": (4, 8, 10, 12, 15, 17, 20, 23, 27),
    "p": (6, 12, 15, 18, 22, 26, 32, 37, 43),
}
SHAFT_LETTERS = (*ES, "js", *EI)
# what each common hole-basis fit is for (ISO 286-1 annex / general workshop usage)
USE = {
    "H11/d11": "very loose running fit: covers, parts that must assemble easily",
    "H9/d9": "loose running fit: large temperature changes, high speeds or dirty conditions",
    "H8/f7": "close running fit: shafts in plain bearings, accurate location at moderate speed",
    "H7/g6": "sliding fit: parts that move and turn freely but locate accurately",
    "H7/h6": "locational clearance fit: snug, assembled and taken apart by hand",
    "H7/js6": "locational transition fit: accurate location, light tapping to assemble",
    "H7/k6": "locational transition fit: accurate location, a mallet to assemble",
    "H7/m6": "tight transition fit: location with a small chance of clearance, pressed lightly",
    "H7/n6": "tight transition fit: more interference likely, needs a press",
    "H7/p6": "locational interference fit: rigid and aligned, pressed together",
}
FDM_TOLERANCE_MM = 0.15  # typical for a tuned desktop FDM printer: ±0.1 to ±0.2 mm


def _range(size: float) -> int:
    if not 1 <= size <= RANGES[-1]:
        raise ValueError(f"Nominal size must be between 1 and {RANGES[-1]} mm.")
    return next(i for i, hi in enumerate(RANGES) if size <= hi)


def tolerance(size: float, grade: int) -> float:
    """Standard tolerance IT`grade` for a nominal size, in mm."""
    if grade not in IT:
        raise ValueError(f"Tolerance grade IT{grade} isn't tabulated (IT5 to IT11 are).")
    return IT[grade][_range(size)] / 1000


def hole_limits(size: float, grade: int) -> tuple[float, float]:
    """(lower, upper) deviation of an H hole, in mm."""
    return 0.0, tolerance(size, grade)


def shaft_limits(size: float, letter: str, grade: int) -> tuple[float, float]:
    """(lower, upper) deviation of a shaft, in mm."""
    t = tolerance(size, grade)
    i = _range(size)
    if letter == "js":
        return -t / 2, t / 2
    if letter in ES:
        es = ES[letter][i] / 1000
        return es - t, es
    if letter in EI:
        if letter == "k" and not 4 <= grade <= 7:
            raise ValueError("k shafts are tabulated here for grades IT5 to IT7.")
        ei = EI[letter][i] / 1000
        return ei, ei + t
    raise ValueError(f"Shaft deviation '{letter}' isn't tabulated ({', '.join(SHAFT_LETTERS)} are).")


def parse(text: str) -> tuple[float, int, str, int]:
    """'25 H7/g6', 'Ø25H7/g6' or '25 mm H7 g6' → (25.0, 7, 'g', 6)."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*H\s*(\d{1,2})\s*[/ ]\s*(js|[a-z])\s*(\d{1,2})", text.replace("Ø", " ").replace("ø", " "))
    if not m:
        raise ValueError("Write a fit like '25 H7/g6': nominal size, hole grade, shaft letter and grade.")
    return float(m.group(1)), int(m.group(2)), m.group(3), int(m.group(4))


def fit(size: float, hole_grade: int, shaft_letter: str, shaft_grade: int) -> dict:
    """Limits and character of the fit `size` H`hole_grade`/`shaft_letter``shaft_grade`.
    Clearances are hole minus shaft, so a negative clearance is an interference."""
    EIh, ESh = hole_limits(size, hole_grade)
    ei, es = shaft_limits(size, shaft_letter, shaft_grade)
    cmin, cmax = EIh - es, ESh - ei
    kind = "clearance" if cmin >= 0 else "interference" if cmax <= 0 else "transition"
    code = f"H{hole_grade}/{shaft_letter}{shaft_grade}"
    return {
        "designation": f"{size:g} {code}", "code": code, "size_mm": size,
        "hole": {"code": f"H{hole_grade}", "lower_mm": EIh, "upper_mm": ESh, "min_mm": size + EIh, "max_mm": size + ESh},
        "shaft": {"code": f"{shaft_letter}{shaft_grade}", "lower_mm": ei, "upper_mm": es, "min_mm": size + ei, "max_mm": size + es},
        "min_clearance_mm": cmin, "max_clearance_mm": cmax, "kind": kind,
        "use": USE.get(code, ""),
        "printing_note": printing_note(size, hole_grade, shaft_grade, kind),
    }


def printing_note(size: float, hole_grade: int, shaft_grade: int, kind: str) -> str:
    """ISO fits assume machined parts. No tabulated band reaches a desktop printer's ±0.15 mm
    (the widest here, IT11 at 180 mm, is 0.25 mm), so the note always says how to get there."""
    return (f"The tolerance bands ({1000 * tolerance(size, hole_grade):.0f} and {1000 * tolerance(size, shaft_grade):.0f} µm) are "
            f"tighter than a desktop printer's usual ±{FDM_TOLERANCE_MM:g} mm. Print the hole undersize and drill or ream it to "
            f"{size:g} H{hole_grade}, and use ground or turned stock for the shaft"
            + ("; press fits in plastic also relax over time." if kind == "interference" else ".")
            + " Between two printed parts, design a clearance of about 0.2 mm (snug) to 0.4 mm (free) on the diameter "
              "instead, and test it on your printer.")


def recommend(purpose: str) -> str:
    """A hole-basis fit code for a plain-language purpose: sliding, running, locating, press."""
    p = purpose.lower()
    if any(w in p for w in ("press", "interference", "permanent")):
        return "H7/p6"
    if any(w in p for w in ("tap", "mallet", "transition", "dowel")):
        return "H7/k6"
    if any(w in p for w in ("slide", "sliding", "free", "slip")):
        return "H7/g6"
    if any(w in p for w in ("bearing", "running", "rotat", "spin", "turn")):
        return "H8/f7"
    if any(w in p for w in ("loose", "easy", "cover")):
        return "H11/d11"
    return "H7/h6"
