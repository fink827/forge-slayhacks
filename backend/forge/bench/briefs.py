"""Brief sets: `backend/scripts/agent_briefs/<set>.json`.

A set file is a JSON list of briefs, or an object `{"set": <name>, "briefs": [...]}`. Each brief
is `{id, request, requirements, tags}` with `requirements` in the shape
`validate_requirements` accepts. The shape is validated strictly: an unknown
key or a wrong type is refused with the reason, because a typo in a requirement must never make a
brief easier to pass. (FORGE's `check_requirements` validates the requirements again, with the
check ids and parameter names it knows; this loader checks only the shape.)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BRIEF_DIR = Path(__file__).resolve().parents[2] / "scripts" / "agent_briefs"
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SET = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

BRIEF_KEYS = {"id", "request", "requirements", "tags"}
REQ_KEYS = {"part_type", "material", "max_mass_g", "min_mass_g", "max_size_mm", "min_size_mm", "load",
            "no_failed_checks", "no_warnings", "checks_pass", "params", "derived"}
LOAD_KEYS = {"load_kg", "force_n", "min_safety_factor", "max_deflection_mm"}
RANGE_KEYS = {"min", "max", "equals"}


class BriefError(ValueError):
    """A brief set that does not have the shape section 3.1 defines."""


@dataclass(frozen=True)
class Brief:
    id: str
    request: str
    requirements: dict[str, Any]
    tags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "request": self.request, "requirements": self.requirements, "tags": list(self.tags)}


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _opt_num(where: str, v: Any, positive: bool = True) -> None:
    if v is None:
        return
    if not _num(v):
        raise BriefError(f"{where} must be a number or null, not {json.dumps(v)}")
    if positive and v <= 0:
        raise BriefError(f"{where} must be greater than 0")


def _size(where: str, v: Any) -> None:
    if v is None:
        return
    if not (isinstance(v, list) and len(v) == 3 and all(_num(x) and x > 0 for x in v)):
        raise BriefError(f"{where} must be a list of three positive numbers (mm) or null")


def _ranges(where: str, v: Any) -> None:
    if v is None:
        return
    if not isinstance(v, dict) or not v:
        raise BriefError(f"{where} must be an object of name → {{min, max}} or {{equals}}")
    for name, r in v.items():
        w = f"{where}.{name}"
        if not isinstance(name, str) or not name:
            raise BriefError(f"{where} has an empty name")
        if not isinstance(r, dict) or not r:
            raise BriefError(f"{w} must be an object with min / max, or equals")
        bad = set(r) - RANGE_KEYS
        if bad:
            raise BriefError(f"{w} has unknown key(s) {sorted(bad)}; allowed: min, max, equals")
        if "equals" in r and len(r) > 1:
            raise BriefError(f"{w}: give either equals, or min / max")
        for k in ("min", "max"):
            if k in r and not _num(r[k]):
                raise BriefError(f"{w}.{k} must be a number")
        if "equals" in r and not (_num(r["equals"]) or isinstance(r["equals"], (str, bool))):
            raise BriefError(f"{w}.equals must be a number, a string or true/false")
        if "min" in r and "max" in r and r["min"] > r["max"]:
            raise BriefError(f"{w}: min is greater than max")


def validate_requirements(req: Any, where: str = "requirements") -> dict[str, Any]:
    """Raise BriefError unless `req` has the shape of section 3.1. Returns it unchanged."""
    if not isinstance(req, dict):
        raise BriefError(f"{where} must be an object")
    bad = set(req) - REQ_KEYS
    if bad:
        raise BriefError(f"{where} has unknown key(s) {sorted(bad)}; allowed: {sorted(REQ_KEYS)}")
    for k in ("part_type", "material"):
        if k in req and req[k] is not None and not (isinstance(req[k], str) and req[k]):
            raise BriefError(f"{where}.{k} must be a non-empty string or null")
    for k in ("max_mass_g", "min_mass_g"):
        _opt_num(f"{where}.{k}", req.get(k))
    for k in ("max_size_mm", "min_size_mm"):
        _size(f"{where}.{k}", req.get(k))
    for k in ("no_failed_checks", "no_warnings"):
        if k in req and req[k] is not None and not isinstance(req[k], bool):
            raise BriefError(f"{where}.{k} must be true, false or null")
    if req.get("checks_pass") is not None:
        cp = req["checks_pass"]
        if not (isinstance(cp, list) and all(isinstance(c, str) and c for c in cp)):
            raise BriefError(f"{where}.checks_pass must be a list of check ids")
    load = req.get("load")
    if load is not None:
        if not isinstance(load, dict):
            raise BriefError(f"{where}.load must be an object")
        bad = set(load) - LOAD_KEYS
        if bad:
            raise BriefError(f"{where}.load has unknown key(s) {sorted(bad)}; allowed: {sorted(LOAD_KEYS)}")
        for k in LOAD_KEYS:
            _opt_num(f"{where}.load.{k}", load.get(k))
        given = [k for k in ("load_kg", "force_n") if load.get(k) is not None]
        if len(given) != 1:
            raise BriefError(f"{where}.load needs exactly one of load_kg or force_n")
        if load.get("min_safety_factor") is None and load.get("max_deflection_mm") is None:
            raise BriefError(f"{where}.load needs min_safety_factor or max_deflection_mm (else nothing is checked)")
    _ranges(f"{where}.params", req.get("params"))
    _ranges(f"{where}.derived", req.get("derived"))
    if not any(v is not None and v is not False for v in req.values()):
        raise BriefError(f"{where} checks nothing")
    return req


def parse_set(data: Any, name: str = "set") -> list[Brief]:
    """Validate a parsed set file and return its briefs in file order."""
    if isinstance(data, dict):
        bad = set(data) - {"set", "briefs", "about"}
        if bad:
            raise BriefError(f"{name}: unknown top-level key(s) {sorted(bad)}")
        data = data.get("briefs")
    if not isinstance(data, list) or not data:
        raise BriefError(f"{name}: expected a non-empty list of briefs")
    out: list[Brief] = []
    seen: set[str] = set()
    for i, b in enumerate(data):
        where = f"{name}[{i}]"
        if not isinstance(b, dict):
            raise BriefError(f"{where} must be an object")
        missing = {"id", "request", "requirements"} - set(b)
        if missing:
            raise BriefError(f"{where} is missing {sorted(missing)}")
        bad = set(b) - BRIEF_KEYS
        if bad:
            raise BriefError(f"{where} has unknown key(s) {sorted(bad)}; allowed: {sorted(BRIEF_KEYS)}")
        bid = b["id"]
        if not isinstance(bid, str) or not _ID.match(bid):
            raise BriefError(f"{where}.id must be lowercase letters, digits, - or _ (it names files)")
        if bid in seen:
            raise BriefError(f"{where}: duplicate id {bid!r}")
        seen.add(bid)
        if not isinstance(b["request"], str) or len(b["request"].strip()) < 10:
            raise BriefError(f"{where}.request must be the written brief (a sentence or more)")
        tags = b.get("tags", [])
        if not (isinstance(tags, list) and all(isinstance(t, str) and t for t in tags)):
            raise BriefError(f"{where}.tags must be a list of strings")
        validate_requirements(b["requirements"], f"{where}.requirements")
        out.append(Brief(bid, b["request"], b["requirements"], list(tags)))
    return out


def set_path(name_or_path: str) -> Path:
    """A set name (`example`) means `backend/scripts/agent_briefs/<name>.json`; a path is used as is."""
    p = Path(name_or_path)
    if p.suffix == ".json" or p.exists():
        return p
    if not _SET.match(name_or_path):
        raise BriefError(f"set name {name_or_path!r}: use lowercase letters, digits, - or _")
    return BRIEF_DIR / f"{name_or_path}.json"


def set_name(name_or_path: str) -> str:
    return set_path(name_or_path).stem


def load_set(name_or_path: str) -> list[Brief]:
    p = set_path(name_or_path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BriefError(f"no brief set at {p}") from None
    except json.JSONDecodeError as e:
        raise BriefError(f"{p.name} is not valid JSON: {e}") from None
    return parse_set(data, p.name)
