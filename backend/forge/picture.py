"""Makes an uploaded picture safe to pass on: a small, plain JPEG with nothing but its pixels.

Uploads are hostile input. `clean` runs in a CAD worker process (worker.py, job "picture"), never in
the API process, which handles visitors' keys. Only Pillow's JPEG and PNG readers are used, and the
size in the header is checked before anything is decoded. The result is written from the pixels
alone, so EXIF, GPS position, comments and colour profiles don't survive."""
from __future__ import annotations

import io
import warnings

from .engine import DesignError

MAX_BYTES = 3_000_000
MAX_SIDE, MAX_PIXELS = 4096, 12_000_000
MIN_SIDE = 64
OUT_SIDE = 1600


def looks_like_picture(data: bytes) -> bool:
    """JPEG or PNG by its first bytes; what the browser calls the file doesn't count."""
    return data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG\r\n\x1a\n")


def clean(data: bytes) -> bytes:
    from PIL import Image, ImageOps

    if len(data) > MAX_BYTES:
        raise DesignError(f"The picture is larger than {MAX_BYTES // 1_000_000} MB.")
    if not looks_like_picture(data):
        raise DesignError("That is not a JPEG or PNG picture.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(data), formats=("JPEG", "PNG"))
        w, h = im.size
    except Exception as e:  # noqa: BLE001 - any failure to read it is the same answer
        raise DesignError("That picture could not be read.") from e
    if max(w, h) > MAX_SIDE or w * h > MAX_PIXELS:
        raise DesignError(f"The picture is too large ({w} × {h} pixels; at most {MAX_SIDE} a side and "
                          f"{MAX_PIXELS // 1_000_000} megapixels).")
    if min(w, h) < MIN_SIDE:
        raise DesignError(f"The picture is too small to read ({w} × {h} pixels).")
    try:
        im.load()
        im = ImageOps.exif_transpose(im)
        rgba = im.convert("RGBA")
        flat = Image.new("RGB", rgba.size, "white")  # see-through areas become paper, not black
        flat.paste(rgba, mask=rgba.getchannel("A"))
        flat.thumbnail((OUT_SIDE, OUT_SIDE), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        Image.frombytes("RGB", flat.size, flat.tobytes()).save(out, "JPEG", quality=88)
    except Exception as e:  # noqa: BLE001
        raise DesignError("That picture could not be read.") from e
    return out.getvalue()
