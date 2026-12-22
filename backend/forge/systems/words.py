"""Numbers as the checks' sentences print them. A sentence must not contradict the status beside it:
a factor of 1.99 against a required 2 fails, so it is never printed as "2.0"."""
from __future__ import annotations

import math


def factor(k: float, *marks: float, places: int = 1) -> str:
    """`k` to `places` decimals; more of them, up to three more, when rounding would print a mark that
    `k` is under (1.992 against 2 → "1.99"). Past that the digits are cut instead of rounded."""
    for p in range(places, places + 4):
        text = f"{k:.{p}f}"
        if not any(k < m <= float(text) for m in marks):
            return text
    q = 10 ** (places + 3)
    return f"{math.floor(k * q) / q:.{places + 3}f}"


def rpm(n: float) -> str:
    """Revolutions per minute: whole from 10 up, two significant figures below (a wheel that turns at
    0.2 rev/min is not standing still)."""
    return f"{n:.0f}" if n >= 10 or n == 0 else f"{n:.2g}"
