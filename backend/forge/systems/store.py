"""Saved systems: a table of their own beside the single-part projects (forge/db.py), so nothing
that expects a project to hold one template ever meets a system. Same database file, same
per-browser workspace id, same kind of share token."""
from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from typing import Any

from .. import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS systems (
  id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, spec_json TEXT NOT NULL,
  summary_json TEXT, version INTEGER NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
  share_token TEXT
);
CREATE INDEX IF NOT EXISTS idx_systems_owner ON systems(owner, updated_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_systems_share ON systems(share_token) WHERE share_token IS NOT NULL;
CREATE TABLE IF NOT EXISTS system_versions (
  system_id TEXT NOT NULL REFERENCES systems(id) ON DELETE CASCADE, number INTEGER NOT NULL,
  spec_json TEXT NOT NULL, message TEXT NOT NULL, created_at REAL NOT NULL,
  PRIMARY KEY (system_id, number)
);
-- which request made a version, so a page whose answer got lost can tell its own write from another tab's.
-- A table of its own: older code inserts into system_versions by position
CREATE TABLE IF NOT EXISTS system_writes (
  system_id TEXT NOT NULL REFERENCES systems(id) ON DELETE CASCADE, number INTEGER NOT NULL, op TEXT NOT NULL,
  PRIMARY KEY (system_id, number)
);
"""
KEEP_VERSIONS = 50
# what a record needs of its row. Whether the design is readable is SQLite's answer, so a list never loads the designs
_COLS = ("id, name, version, created_at, updated_at, share_token, summary_json, "
         "CASE WHEN json_valid(spec_json) THEN json_type(spec_json) = 'object' ELSE 0 END AS readable")
log = logging.getLogger("forge.systems")
_ready: str | None = None


def _conn():
    """db.conn(), with these tables made once per database file (tests switch files)."""
    global _ready
    if _ready != db.DB_PATH:
        with db.conn() as c:
            c.executescript(SCHEMA)
        _ready = db.DB_PATH
    return db.conn()


def summary(build: dict) -> dict[str, Any]:
    """The few numbers a list shows, taken from a build the server just made."""
    return {"size_mm": build["bbox"]["size"], "mass_g": build["mass"]["made_g"], "parts": len(build["parts"]),
            "checks": {c["id"]: c["status"] for c in build["checks"]}}


class Damaged(Exception):
    """A stored design that cannot be read."""


class Stale(Exception):
    """A write that starts from another version than the stored one."""

    def __init__(self, version: int, base: int):
        super().__init__(f"This machine was changed somewhere else: it is now at version {version}, and this started "
                         f"from version {base}. Nothing was saved.")


def _object(text: str) -> dict | None:
    """The stored JSON object, or None when it is damaged: not JSON, not an object, or holding what no
    answer can carry (NaN, infinity, half a character)."""
    try:
        v = json.loads(text)
        json.dumps(v, ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, RecursionError):
        return None
    return v if isinstance(v, dict) else None


def _spec(r) -> dict:
    spec = _object(r["spec_json"])
    if spec is None:
        log.error("Saved system %s has a damaged spec_json", r["id"])
        raise Damaged(f"“{r['name']}” cannot be opened: its saved data is damaged. Nothing was deleted, and other "
                      "saved systems are not affected.")
    return spec


def _row(r) -> dict:
    """A saved system without its design. A damaged summary is left out: the design is what counts,
    and opening it measures everything again."""
    s = _object(r["summary_json"]) if r["summary_json"] else None
    if r["summary_json"] and s is None:
        log.error("Saved system %s has a damaged summary_json", r["id"])
    return {"id": r["id"], "name": r["name"], "version": r["version"], "created_at": r["created_at"],
            "updated_at": r["updated_at"], "shared": bool(r["share_token"]), "summary": s, "readable": bool(r["readable"])}


def count(owner: str) -> int:
    with _conn() as c:
        return int(c.execute("SELECT COUNT(*) FROM systems WHERE owner=?", (owner,)).fetchone()[0])


def listing(owner: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute(f"SELECT {_COLS} FROM systems WHERE owner=? ORDER BY updated_at DESC", (owner,)).fetchall()
    return [_row(r) for r in rows]


def get(sid: str, owner: str) -> dict | None:
    """The record and its versions; `spec` gives the design."""
    with _conn() as c:
        r = c.execute(f"SELECT {_COLS} FROM systems WHERE id=? AND owner=?", (sid, owner)).fetchone()
        if not r:
            return None
        out = _row(r)
        out["versions"] = [dict(v) for v in c.execute(
            "SELECT number, message, created_at, op FROM system_versions LEFT JOIN system_writes USING (system_id, number) "
            "WHERE system_id=? ORDER BY number DESC", (sid,))]
    return out


def create(owner: str, build: dict, message: str = "Saved") -> dict:
    sid, now, spec = db._uid(), time.time(), json.dumps(build["spec"])
    with _conn() as c:
        c.execute("INSERT INTO systems (id, owner, name, spec_json, summary_json, version, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,1,?,?)", (sid, owner, build["spec"]["name"], spec, json.dumps(summary(build)), now, now))
        c.execute("INSERT INTO system_versions VALUES (?,?,?,?,?)", (sid, 1, spec, message[:200], now))
    return get(sid, owner)


def check_base(sid: str, owner: str, base: int | None) -> bool:
    """False: no such system. Raises Stale when it is not at version `base` (None: any version will do)."""
    with _conn() as c:
        r = c.execute("SELECT version FROM systems WHERE id=? AND owner=?", (sid, owner)).fetchone()
    if r and base is not None and r["version"] != base:
        raise Stale(r["version"], base)
    return r is not None


def add_version(sid: str, owner: str, build: dict, message: str, base: int | None = None,
                op: str | None = None) -> dict | None:
    """The accepted spec becomes the system's next version; old versions past the last 50 go. With
    `base`, only if the system is still at that version: compared and counted up in one statement, so of
    two writes from the same version one is stored and the other raises Stale. `op`: the request's own id."""
    now, spec = time.time(), json.dumps(build["spec"])
    with _conn() as c:
        done = c.execute("UPDATE systems SET spec_json=?, summary_json=?, name=?, version=version+1, updated_at=? "
                         "WHERE id=? AND owner=? AND version=COALESCE(?, version)",
                         (spec, json.dumps(summary(build)), build["spec"]["name"], now, sid, owner, base)).rowcount
        if done:
            n = c.execute("SELECT version FROM systems WHERE id=?", (sid,)).fetchone()["version"]
            c.execute("INSERT INTO system_versions VALUES (?,?,?,?,?)", (sid, n, spec, message[:200], now))
            if op:
                c.execute("INSERT OR REPLACE INTO system_writes VALUES (?,?,?)", (sid, n, op))
            for table in ("system_versions", "system_writes"):
                c.execute(f"DELETE FROM {table} WHERE system_id=? AND number<=?", (sid, n - KEEP_VERSIONS))
    if not done:
        check_base(sid, owner, base)
        return None
    return get(sid, owner)


def spec(sid: str, owner: str, number: int | None = None) -> tuple[int, dict] | None:
    """(version, design) as it is now, or as it was in version `number`; read together, so they belong together. Raises Damaged when it cannot be read."""
    with _conn() as c:
        if number is None:
            r = c.execute("SELECT id, name, version, spec_json FROM systems WHERE id=? AND owner=?", (sid, owner)).fetchone()
        else:
            r = c.execute("SELECT s.id, s.name, v.number AS version, v.spec_json FROM system_versions v JOIN systems s ON s.id=v.system_id "
                          "WHERE s.id=? AND s.owner=? AND v.number=?", (sid, owner, number)).fetchone()
    return (r["version"], _spec(r)) if r else None


def delete(sid: str, owner: str) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM systems WHERE id=? AND owner=?", (sid, owner)).rowcount > 0


def prune(owner_prefix: str, keep: int, days: float = 0) -> None:
    """Keep the newest `keep` systems of the owners whose id starts with `owner_prefix` (the MCP tools'
    saves, each under an owner of its own), and all younger than `days`; the others go, and their links with them."""
    with _conn() as c:
        c.execute("DELETE FROM systems WHERE substr(owner, 1, ?) = ? AND created_at <= ? AND id NOT IN (SELECT id FROM systems "
                  "WHERE substr(owner, 1, ?) = ? ORDER BY created_at DESC, rowid DESC LIMIT ?)",
                  (len(owner_prefix), owner_prefix, time.time() - days * 86400, len(owner_prefix), owner_prefix, keep))


def count_prefix(owner_prefix: str) -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM systems WHERE substr(owner, 1, ?) = ?", (len(owner_prefix), owner_prefix)).fetchone()[0]


def share(sid: str, owner: str) -> str | None:
    """A read-only link to the system as it is each time the link is opened. The token is 128
    random bits and the only secret; sharing twice gives the same link."""
    with _conn() as c:
        r = c.execute("SELECT share_token FROM systems WHERE id=? AND owner=?", (sid, owner)).fetchone()
        if not r:
            return None
        if r["share_token"]:
            return r["share_token"]
        token = secrets.token_urlsafe(16)
        c.execute("UPDATE systems SET share_token=? WHERE id=?", (token, sid))
    return token


def unshare(sid: str, owner: str) -> bool:
    with _conn() as c:
        return c.execute("UPDATE systems SET share_token=NULL WHERE id=? AND owner=?", (sid, owner)).rowcount > 0


def shared(token: str) -> dict | None:
    """What a share link shows: the name and the spec. Not the owner, the versions or their messages."""
    with _conn() as c:
        r = c.execute("SELECT id, name, spec_json, summary_json, updated_at FROM systems WHERE share_token=?", (token,)).fetchone()
    return {"name": r["name"], "spec": _spec(r), "summary": _object(r["summary_json"]) if r["summary_json"] else None,
            "updated_at": r["updated_at"]} if r else None


# A copy of a machine that is open on a page and not saved, kept so that a phone can open it. An owner no browser can be: a
# workspace id has no colon (routes/common.py). The same machine keeps its one copy and its one link.
PHONE = "phone:"


def for_phone(spec: dict, summary: dict) -> str:
    """The share token of the copy of `spec`, which is made when there is none. Asked for again, its time starts again."""
    text, now = json.dumps(spec), time.time()
    owner = PHONE + hashlib.sha256(text.encode()).hexdigest()[:32]
    with _conn() as c:
        r = c.execute("SELECT share_token FROM systems WHERE owner=?", (owner,)).fetchone()
        if r:
            c.execute("UPDATE systems SET created_at=? WHERE owner=?", (now, owner))
            return r["share_token"]
        sid, token = db._uid(), secrets.token_urlsafe(16)
        c.execute("INSERT INTO systems (id, owner, name, spec_json, summary_json, version, created_at, updated_at, share_token) "
                  "VALUES (?,?,?,?,?,1,?,?,?)", (sid, owner, spec["name"], text, json.dumps(summary), now, now, token))
        c.execute("INSERT INTO system_versions VALUES (?,?,?,?,?)", (sid, 1, text, "Opened on a phone", now))
    return token
