"""Builds a machine before and after a generated change and keeps the pair only if the change is what the request asks for, no more.

A seed is a short session: a machine of the factory, then a few changes one after another, each made to the machine the one before
left. A change is accepted when
  - its lines read, and the new machine builds with no failed check (the old one has none either);
  - every number of the request is covered by a claim and says its value;
  - what was asked is measured on the solids of both machines: 20 mm longer is the old length plus 20;
  - nothing else is different: every value that isn't asked for is the same or follows a link that was there, every other link, mate
    and screw is still the same line, and the parts not touched have the size they had;
  - what was true of the old machine still is (the motor sits under the plate, the arm is on its shaft), except what the change is about.
A change that isn't accepted is written down with its reasons, and the session goes on from the last good machine.

    python -m forge.ownmodel.verify_edits run --seeds 5000000:5004000 --workers 12 --out edits      # goes on where it stopped
    python -m forge.ownmodel.verify_edits report edits
    python -m forge.ownmodel.verify_edits show edits --n 12                                         # some accepted pairs, at random
    python -m forge.ownmodel.verify_edits one 5000000

A run writes edits-FIRST-LAST.jsonl, the accepted pairs, each with its finished training `messages`, and seeds-FIRST-LAST.jsonl, one
line for each seed with what was refused. Seeds start at 5,000,000: the factory's own pairs use lower ones. Ordinary code, no model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import multiprocessing.connection
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .verify import TOL, Solids, Worker, Wrong, fact, measure, size

STEPS = 3                        # changes asked of one machine
LONGEST = 3100                   # characters of a whole training row, about 950 tokens
NUMBER = re.compile(r"\d+(?:\.\d+)?")
UNIT = re.compile(r'\s*(mm|cm|inch(?:es)?|in\b|")', re.I)
WORDS = {"twice": 2.0, "double": 2.0, "half": 0.5, "halve": 0.5, "three times": 3.0, "1.5 times": 1.5, "one and a half times": 1.5, "four": 4.0}
NAMES = re.compile(r"NEMA ?\d+|17HS19-2004S1|SG90|12 V|GT2|T8|MGN12|\b6061 alu", re.I)          # numbers that are names


# ------------------------------------------------------------------------------------------ the words
def misread(request: str, claims: list[dict[str, Any]]) -> list[str]:
    """Reads every number of the request again, apart from the generator, and compares it with what it is meant to say."""
    bad = []
    spans = [tuple(c["at"]) for c in claims] + [m.span() for m in NAMES.finditer(request)]
    for m in [*NUMBER.finditer(request), *re.finditer(r"\b(twice|double|half|halve|three|four)\b", request, re.I)]:
        if not any(a <= m.start() and m.end() <= b for a, b in spans):
            bad.append(f"number not covered: {m[0]}")
    for c in claims:
        a, b = c["at"]
        text = request[a:b]
        if text != c["text"]:
            bad.append("claim out of place")
            continue
        low = text.lower()
        n = NUMBER.search(low)
        got = WORDS.get(low, float(n[0]) if n else None)
        if c["kind"] == "mm" and n:
            unit = UNIT.match(low, n.end())
            if not unit:
                bad.append(f"no unit: {text}")
                continue
            got *= {"mm": 1.0, "cm": 10.0}.get(unit[1], 25.4)
        elif c["kind"] == "kg" and n and re.search(r"\d\s*g$", low):
            got /= 1000
        elif c["kind"] == "ncm" and n and low.endswith("nm"):
            got *= 100
        if got is None or abs(got - c["value"]) > 1e-6:
            bad.append(f"words and value disagree: {text} is not {c['value']}")
    return bad


# ------------------------------------------------------------------------------------------ what was asked, on the solids
IS = {"arm": ("custom", "box"), "block": ("custom", "box"), "disc": ("custom", "cylinder"), "leg": ("custom", "cylinder"), "post": ("custom", "cylinder"),
      "wheel": ("wheel", None), "angle": ("bracket", None), "plate": ("mounting_plate", None)}


def _near(got: float, want: float, what: str) -> None:
    if abs(got - want) > TOL:
        raise Wrong(f"{what}: wanted {want:g}, measured {got:.3f}")


def _x(s: Solids, pid: str, plate: str) -> float:
    """Where a part is along its plate: a motor's axis, the middle of anything else."""
    p = s.axis(pid)[0] if s.spec.part(pid).hardware else s.middle(pid)
    return float((s._inverse(s.part(plate).transform) @ s.np.array([*p, 1.0]))[0])


def asked(op: dict[str, Any], a: Solids, b: Solids) -> None:
    """Raises Wrong unless machine `b` is `a` with this change."""
    what, ids = op["op"], op.get("parts", [])

    def change(before: Any, after: float, name: str) -> None:
        v = op["value"]
        _near(after, v if op["how"] == "to" else before() + v if op["how"] == "by" else before() * v, name)

    if what == "size":
        for p in ids:
            change(lambda p=p: size(a, p, op["dim"]), size(b, p, op["dim"]), f"{p} {op['dim']}")
    elif what == "gap":
        change(lambda: a.apart(op["lower"], op["upper"]), b.apart(op["lower"], op["upper"]), "between the plates")
    elif what == "teeth":
        for p in ids:
            _near(b.teeth(p), op["value"], f"teeth of {p}")
    elif what == "module":
        if any(abs(x - op["value"]) > 0.005 for x in measure(b, {"kind": "module", "parts": ids, "value": op["value"]})):
            raise Wrong("another module")
    elif what in ("material", "hardware"):
        for p in ids:
            got = b.part(p).material if what == "material" else b.spec.part(p).hardware
            if got != op["value"]:
                raise Wrong(f"{p} is {got}")
    elif what == "gone":
        if any(p in b.b.parts or p not in a.b.parts for p in ids):
            raise Wrong("a part that should go is there")
    elif what == "new":
        for p in ids:
            q = b.part(p) and b.spec.part(p)
            if p in a.b.parts:
                raise Wrong(f"{p} was there before")
            if op["is"] == "motor":
                if not q.hardware:
                    raise Wrong(f"{p} is no motor")
            elif (q.template, b.b.resolved.values[p].get("base_shape") if q.template == "custom" else None) != IS[op["is"]]:
                raise Wrong(f"{p} is no {op['is']}")
    elif what == "screw":
        made = [p.id for p in b.spec.parts if p.template]
        got = measure(b, {"kind": "screw", "parts": ids, "into": made})
        if set(got) != {op["value"]}:
            raise Wrong(f"screws are {sorted(set(got))}")
    elif what == "holes":
        for x in measure(b, {"kind": "corner_hole", "parts": ids, "all": 4}):
            _near(x, op["value"], "corner hole")
    elif what == "end":
        p, q = op["part"], op["plate"]
        (lo, hi), (plo, phi) = b.box(p, q), b.box(q)
        if op["side"] == "middle":
            _near(_x(b, p, q), 0, f"{p} off the middle")
        else:
            _near(float(phi[0] - hi[0] if op["side"] == "right" else lo[0] - plo[0]), 5, f"{p} from the end")
    elif what == "move":
        _near(_x(b, op["part"], op["plate"]) - _x(a, op["part"], op["plate"]), op["value"], f"{op['part']} moved")
    elif what == "pitch":
        for x in measure(b, {"kind": "pitch", "parts": ids}):
            _near(x, op["value"], "apart")
        if "sign" in op and (_x(b, ids[1], op["plate"]) - _x(b, ids[0], op["plate"])) * op["sign"] <= 0:
            raise Wrong("on the other side")
    elif what == "duty":
        change(lambda: float(getattr(a.spec.duty, op["key"])), float(getattr(b.spec.duty, op["key"])), op["key"])
    elif what not in ("flip", "fits"):                                # these two are told by the facts and by the checks
        raise Wrong(f"no way to measure “{what}”")


# ------------------------------------------------------------------------------------------ and nothing else
def unasked(ops: list[dict[str, Any]], before: dict, after: dict, a: Solids, b: Solids) -> list[str]:
    """Every difference between the two machines that the ops don't account for."""
    from ..systems.own_edit import difference

    d = difference(before, after)
    may: set[str] = set()                                             # values that may be set
    placed: set[str] = set()                                          # parts that may be placed anew
    screwed: set[str] = set()
    for op in ops:
        ids = op.get("parts", [])
        what = op["op"]
        may |= {f"{p}.{k}" for p in ids for k in {"size": [op.get("param", "")], "teeth": ["teeth"], "module": ["module"], "material": ["material"], "hardware": ["hardware", "body_length"],
                                                  "fits": ["bore_type", "flat_depth"], "screw": ["hole_diameter"], "holes": ["corner_holes", "corner_hole_diameter"]}.get(what, [])}
        if what == "duty":
            may.add("duty." + op["key"])
        if what in ("flip", "fits", "pitch"):
            placed |= set(ids)
        if what in ("move", "end"):
            placed.add(op["part"])
        if what == "screw":
            screwed |= set(ids)
    new, gone = ({p for op in ops if op["op"] == w for p in op["parts"]} for w in ("new", "gone"))
    out = [f"part {p} came" for p in d["new"] if p not in new] + [f"part {p} went" for p in d["gone"] if p not in gone]
    swapped = {p for op in ops if op["op"] == "hardware" for p in op["parts"]}
    for ref, v in d["values"].items():
        if ref == "ground" and (v["before"] or before["parts"][0]["id"]) in gone:
            continue                                                   # the part the others stood on went, so another one takes its place
        if v["how"] == "set" and ref not in may and ref.split(".")[0] not in swapped:
            out.append(f"{ref} was set: {v['before']} → {v['after']}")

    def parts(row: str) -> set[str]:
        return set(re.findall(r"(?<![\w.])([a-z][a-z0-9_]*)(?=\.|,|\s|$)", row))

    def head(row: str) -> str:
        w = row.split()
        return " ".join(w[:3] if len(w) > 2 and w[1] in (">", "=") else w[:2])

    frozen = {head(r) for r in d["rules"]["gone"] if parts(r) & gone}     # lines that read a part that went
    for side in ("gone", "new"):
        for row in d["rules"][side]:
            w = row.split()
            if parts(row) & (gone if side == "gone" else new) or head(row) in frozen:
                continue
            if w[0] == "link" and (w[1] in may or any(w[1] == f"{p}.{k}" for p in swapped for k in ("body_length",))):
                continue
            if w[0] == "bolt" and parts(row) & screwed or len(w) > 2 and w[1] in (">", "=") and w[2].split(".")[0] in placed:
                continue
            out.append(f"{'lost' if side == 'gone' else 'new'} line: {row}")
    changed = {ref.split(".")[0] for ref in d["values"]}
    for p in (x.id for x in a.spec.parts):
        if b.spec.part(p) and p not in changed:
            (alo, ahi), (blo, bhi) = a.box(p), b.box(p)
            if abs((ahi - alo) - (bhi - blo)).max() > TOL:
                out.append(f"{p} has another size")
    return out


def _true(facts: list[dict[str, Any]], s: Solids) -> list[str]:
    out = []
    for x in facts:
        try:
            fact(s, x)
        except Wrong as e:
            out.append(f"{x['fact']}: {e}")
    return out


# ------------------------------------------------------------------------------------------ one session
def start(seed: int) -> tuple[str, str, list[dict[str, Any]]]:
    """(family, shorthand, facts) of the machine a seed starts from: one of the factory's, a little more often one of FORGE's examples."""
    from ..systems.shorthand import BASES
    from .factory import generate

    rng = random.Random(f"forge-own-edits-start:{seed}")
    roll = rng.random()
    if roll < 0.05:
        name = rng.choice(list(BASES))
        return "example", f"from {name}", []
    if roll < 0.15:
        p = generate(seed, rng.choice(["from_robot", "from_gears", "from_gripper", "from_stand"]))
        return p.family, p.shorthand, p.facts
    k = seed
    while (p := generate(k)).family == "cannot":
        k += 10_000_000
    return p.family, p.shorthand, p.facts


def _build(spec: dict) -> tuple[Solids | None, list[str], list[str]]:
    from ..systems.build import assemble
    from ..systems.graph import SystemError_

    try:
        built = assemble(spec)
    except SystemError_ as e:
        return None, [f"not built: {x}" for x in e.errors], []
    return (Solids(built), [f"check {c['id']}: {c.get('detail', '')[:200]}" for c in built.checks if c["status"] == "fail"],
            sorted(c["id"] for c in built.checks if c["status"] == "warn"))


def judge(edit, before: dict, a: Solids) -> tuple[list[str], dict | None, Solids | None, list[str]]:
    """(reasons to refuse it, the new spec, its solids, the checks that warn)."""
    from ..systems import own_edit
    from ..systems.shorthand import ShorthandError

    why = [f"words: {x}" for x in misread(edit.request, edit.claims)]
    try:
        after = own_edit.apply(before, edit.answer)
    except ShorthandError as e:
        return why + [f"unreadable: {x}" for x in e.errors], None, None, []
    row = own_edit.training_row(before, edit.request, edit.answer)
    if sum(len(m["content"]) for m in row["messages"]) > LONGEST:
        why.append("too long")
    if "cannot" in after or edit.kinds == ["cannot"]:
        if not ("cannot" in after and edit.kinds == ["cannot"]):
            return why + ["declined, and shouldn't be, or the other way round"], None, None, []
        return why + untrue(edit.ops[0], a), None, None, []
    if why:
        return why, None, None, []
    b, why, warns = _build(after)
    if b is None or why:
        return why, None, None, []
    for op in edit.ops:
        try:
            asked(op, a, b)
        except Wrong as e:
            why.append(f"not as asked: {op['op']} {op.get('dim', '')}: {e}")
    why += [f"unasked: {x}" for x in unasked(edit.ops, before, after, a, b)]
    why += [f"not so any more: {x}" for x in _true(edit.facts, b)]
    return why, after, b, warns


def untrue(op: dict[str, Any], a: Solids) -> list[str]:
    """A refusal has to be right about the machine: what it calls absent is absent, what it calls bought is bought."""
    if op["why"] == "absent":
        have = {p.template or p.hardware.split("_")[0] for p in a.spec.parts}
        is_ = {"wheel": "wheel", "gear": "spur_gear", "bearing": "bearing", "motor": "nema17", "bracket": "bracket"}.get(op["is"])
        if is_ in have or op["is"] == "motor" and "stepperonline" in have or any(re.search(rf"(^|_){op['is']}(_|$)", p.id) for p in a.spec.parts):
            return [f"there is a {op['is']}"]
    if op["why"] == "fixed" and not all(a.spec.part(p).hardware for p in op["parts"]):
        return ["it is a made part"]
    return []


def session(seed: int, steps: int = STEPS) -> dict[str, Any]:
    """{"seed", "family", "pairs": [...], "refused": [...], "seconds"}"""
    from ..systems import own_edit, shorthand
    from .edits import propose

    begun = time.perf_counter()
    out: dict[str, Any] = {"seed": seed, "family": "?", "pairs": [], "refused": []}

    def no(step: int, why: list[str], edit: Any = None, took: float = 0.0) -> None:
        out["refused"].append({"step": step, "reasons": why, "seconds": round(took, 2)} | ({"kinds": edit.kinds, "request": edit.request, "answer": edit.answer} if edit else {}))

    try:
        out["family"], text, facts = start(seed)
        facts = [x for x in facts if x["fact"] != "whole"]
        spec = shorthand.read(text)
        s, why, _ = _build(spec)
        why = why or [f"not so: {x}" for x in _true(facts, s)]
    except Exception as e:                                             # noqa: BLE001  a machine that can't be drawn starts no session
        why = [f"crash: {type(e).__name__}: {str(e)[:200]}"]
    if why:
        no(-1, [f"start: {x}" for x in why])
    out["start_seconds"] = round(time.perf_counter() - begun, 2)
    done: list[str] = []
    for step in range(0 if why else steps):
        t, edit = time.perf_counter(), None
        try:
            edit = propose(spec, facts, random.Random(f"forge-own-edits-1:{seed}:{step}"))
            bad, after, b, warns = judge(edit, spec, s)
        except Exception as e:                                         # noqa: BLE001
            bad, after = [f"crash: {type(e).__name__}: {str(e)[:200]}"], None
        took = time.perf_counter() - t
        if bad:
            no(step, bad, edit, took)
            continue
        out["pairs"].append({"seed": seed, "step": step, "family": out["family"], "kinds": edit.kinds, "request": edit.request, "answer": edit.answer, "start": text, "done": list(done),
                             "ops": edit.ops, "claims": edit.claims, "warnings": warns, "seconds": round(took, 2)} | own_edit.training_row(spec, edit.request, edit.answer))
        if after is not None:
            spec, s, facts = after, b, edit.facts
            done.append(edit.answer)
    out["seconds"] = round(time.perf_counter() - begun, 2)
    return out


# ------------------------------------------------------------------------------------------ many
def version() -> str:
    """A fingerprint of the code that makes and judges the pairs."""
    here = Path(__file__).parent
    files = [here / n for n in ("edits.py", "verify_edits.py", "factory.py", "words.py", "verify.py")] + [here.parent / "systems" / n for n in ("own_edit.py", "shorthand.py")]
    return hashlib.sha256(b"".join(x.read_bytes() for x in files)).hexdigest()[:12]


def _work(pipe) -> None:
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[name] = "1"
    while (seed := pipe.recv()) is not None:
        pipe.send(session(seed))


class Team(Worker):
    """verify.py's worker process, at work on sessions."""

    def start(self) -> None:
        self.pipe, other = self.ctx.Pipe()
        self.process = self.ctx.Process(target=_work, args=(other,), daemon=True)
        self.process.start()
        other.close()
        self.seed, self.done = None, 0


def _lines(path: Path) -> list[dict[str, Any]]:
    """The whole lines of a file; a last one cut short by a stop doesn't count."""
    out = []
    for line in path.read_text(encoding="utf-8").split("\n")[:-1] if path.exists() else []:
        try:
            out.append(json.loads(line))
        except ValueError:
            break
    return out


def run(first: int, last: int, workers: int, out: Path, limit: float = 300, quiet: bool = False, stop_after: float | None = None) -> Counter:
    """The sessions of seeds first … last-1. Can be stopped at any time and started again with the same arguments."""
    out.mkdir(parents=True, exist_ok=True)
    mine = version()
    good, log = out / f"edits-{first}-{last}.jsonl", out / f"seeds-{first}-{last}.jsonl"
    seen = _lines(log)
    if other := {r["version"] for r in seen} - {mine}:
        raise SystemExit(f"{log} was written by another version of this code ({', '.join(other)}; this is {mine}). Use another --out.")
    have = {r["seed"] for r in seen}
    dump = lambda r: json.dumps(r, ensure_ascii=False) + "\n"                                        # noqa: E731
    kept = [r for r in _lines(good) if r["seed"] in have]                        # a seed counts once its own line is written
    for path, rows in ((good, kept), (log, seen)):
        part = path.with_suffix(".part")
        part.write_text("".join(map(dump, rows)), encoding="utf-8")
        part.replace(path)
    left = iter([x for x in range(first, last) if x not in have])
    total = last - first - len(have)
    tally: Counter = Counter()
    begun = time.monotonic()
    ctx = mp.get_context("spawn")
    team = [Team(ctx) for _ in range(min(workers, max(total, 1)))]
    with good.open("a", encoding="utf-8") as fg, log.open("a", encoding="utf-8") as fl:
        def keep(r: dict[str, Any]) -> None:
            pairs = r.pop("pairs", [])
            fg.write("".join(dump({"version": mine} | p) for p in pairs))
            fg.flush()
            fl.write(dump({"version": mine, "accepted": len(pairs)} | r))
            fl.flush()
            tally.update(seeds=1, accepted=len(pairs), refused=len(r["refused"]))
            n = tally["seeds"]
            if not quiet and (n % 25 == 0 or n == total):
                took = time.monotonic() - begun
                print(f"{n}/{total} seeds  {tally['accepted']} pairs accepted, {tally['refused']} refused  {tally['accepted'] / took * 3600:.0f} pairs an hour  "
                      f"{(total - n) * took / n / 3600:.2f} h left", flush=True)

        def feed(w: Team) -> bool:
            seed = None if stop_after and time.monotonic() - begun > stop_after else next(left, None)
            if seed is None:
                return False
            if w.done >= 80:                                           # frees the CAD kernel's memory
                w.stop()
                w.start()
            w.give(seed)
            return True

        busy = [w for w in team if feed(w)]
        while busy:
            ready = mp.connection.wait([w.pipe for w in busy], timeout=1.0)
            for w in list(busy):
                lost = None
                if w.pipe in ready:
                    try:
                        keep(w.pipe.recv())
                        w.done += 1
                    except (EOFError, OSError):                        # the process died inside the CAD kernel
                        lost = "crash: the process ended"
                elif time.monotonic() - w.since > limit:
                    lost = f"time limit: {limit:g} s"
                else:
                    continue
                if lost:
                    keep({"seed": w.seed, "family": "?", "refused": [{"step": -1, "reasons": [lost], "seconds": 0}], "seconds": round(time.monotonic() - w.since, 2)})
                    w.stop(kill=True)
                    w.start()
                if not feed(w):
                    busy.remove(w)
    for w in team:
        w.stop()
    return tally


# ------------------------------------------------------------------------------------------ what came out
def load(folder: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return [r for x in sorted(folder.glob("edits-*.jsonl")) for r in _lines(x)], [r for x in sorted(folder.glob("seeds-*.jsonl")) for r in _lines(x)]


def report(folder: Path) -> str:
    good, seeds = load(folder)
    bad = [x for r in seeds for x in r["refused"] if x["step"] >= 0]
    dead = [r for r in seeds if any(x["step"] < 0 for x in r["refused"])]
    spent = sum(r["seconds"] for r in seeds)
    L = [f"{len(seeds)} seeds, {len(dead)} without a machine to start from; {len(good)} pairs accepted, {len(bad)} refused ({len(good) / max(len(good) + len(bad), 1):.1%} accepted)",
         f"{spent / max(len(good), 1):.2f} s of one process for each accepted pair", "", f"{'kind of change':16}{'tried':>7}{'accepted':>10}{'rate':>7}{'s each':>8}{'answer, characters':>20}"]
    kinds: dict[str, list[list[dict[str, Any]]]] = defaultdict(lambda: [[], []])
    for k, rows in enumerate((good, bad)):
        for r in rows:
            kinds[r["kinds"][0] if len(r.get("kinds", ["?"])) == 1 else "several at once"  if "kinds" in r else "?"][k].append(r)
    for name, (g, b) in sorted(kinds.items(), key=lambda x: -len(x[1][0]) - len(x[1][1])):
        n = sorted(len(r["answer"]) for r in g) or [0]
        L.append(f"{name:16}{len(g) + len(b):7}{len(g):10}{len(g) / (len(g) + len(b)):7.0%}{sum(r['seconds'] for r in g + b) / len(g + b):8.2f}{f'{n[len(n) // 2]} … {n[-1]}':>20}")
    fam = Counter(r["family"] for r in good)
    L += ["", "machines the pairs start from: " + ", ".join(f"{k} {n}" for k, n in fam.most_common())]
    why: Counter = Counter()
    for x in bad + [x for r in dead for x in r["refused"] if x["step"] < 0]:
        why.update({re.sub(r"\d+(\.\d+)?", "#", y)[:90] for y in x["reasons"]})
    L += ["", "reasons for refusal (a change can have several):"] + [f"{n:6}  {x}" for x, n in why.most_common(25)]
    size_ = sorted(sum(len(m["content"]) for m in r["messages"]) for r in good) or [0]
    L += ["", f"characters of a whole row: median {size_[len(size_) // 2]}, 90 % under {size_[int(len(size_) * 0.9)]}, longest {size_[-1]} (about 3.2 to a token)",
          f"requests that occur twice, whatever the machine: {len(good) - len({r['request'].lower() for r in good})}; with the same machine: "
          f"{len(good) - len({r['messages'][1]['content'].lower() for r in good})}"]
    return "\n".join(L)


def show(folder: Path, n: int, seed: int) -> str:
    good, _ = load(folder)
    out = []
    for r in random.Random(seed).sample(good, min(n, len(good))):
        out.append(f"### {r['seed']}/{r['step']} ({', '.join(r['kinds'])})\n\n```\n{r['messages'][1]['content']}\n```\n\nAnswer:\n\n```\n{r['answer']}\n```\n")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m forge.ownmodel.verify_edits", description="Makes changes to machines and keeps those whose new machine is what was asked.")
    sub = p.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run", help="the sessions of a range of seeds; goes on where it stopped")
    r.add_argument("--seeds", required=True, help="first:last, the last not included, from 5000000 up")
    r.add_argument("--workers", type=int, default=2)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--limit", type=float, default=300, help="seconds a session may take (default 300)")
    r.add_argument("--stop-after", type=float, help="start no new session after this many minutes")
    q = sub.add_parser("report", help="accept rates, times, reasons, lengths")
    q.add_argument("folder", type=Path)
    h = sub.add_parser("show", help="accepted pairs, drawn at random")
    h.add_argument("folder", type=Path)
    h.add_argument("--n", type=int, default=12)
    h.add_argument("--seed", type=int, default=0)
    o = sub.add_parser("one", help="the session of one seed, with what was refused")
    o.add_argument("seed", type=int)
    a = p.parse_args(argv)
    if a.what == "run":
        from .edits import FIRST_SEED

        m = re.fullmatch(r"(\d+):(\d+)", a.seeds)
        if not m or int(m[1]) >= int(m[2]) or int(m[1]) < FIRST_SEED:
            p.error("--seeds is first:last from 5000000 up, for example 5000000:5004000")
        if hasattr(os, "nice"):
            os.nice(5)
        run(int(m[1]), int(m[2]), max(a.workers, 1), a.out, a.limit, stop_after=a.stop_after * 60 if a.stop_after else None)
    elif a.what == "report":
        print(report(a.folder))
    elif a.what == "show":
        print(show(a.folder, a.n, a.seed))
    else:
        s = session(a.seed)
        for x in s["pairs"]:
            print(f"--- step {x['step']}: {', '.join(x['kinds'])}\n{x['messages'][1]['content']}\n\n{x['answer']}\n")
        print(json.dumps({k: v for k, v in s.items() if k != "pairs"}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
