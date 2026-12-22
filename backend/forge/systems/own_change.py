"""One sentence about the machine on screen, from the words to the changed machine. Ordinary code reads the simple ones (plain_edit.py);
FORGE's own small model proposes the lines for the rest (own_edit.py). Either way FORGE builds the whole machine again and checks it, and
the change applies whole or not at all: a machine whose parts no longer fit together is refused, as in POST /api/systems/change.

    by_code(spec, reading, build_job, bought)     events of a change that code has read
    by_model(spec, request, build_job, bought)    events of up to own.ROUNDS proposals, with FORGE's reasons in between

Both give `working` (and `attempt`) events, then one `result` or `error`. What changed (`rows`) is worked out from the two machines, not
told by the model.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, AsyncIterator, Awaitable, Callable

from ..engine import DesignError
from ..materials import MATERIALS
from ..worker import CadBusy, CadTimeout
from . import kind, own, own_edit, plain_edit, repair
from .graph import resolve
from .library import LIBRARY
from .shorthand import ShorthandError
from .view import purchased_diff, purchased_from_bom

log = logging.getLogger("forge.api")
Job = Callable[[dict, float], Awaitable[dict]]
TEMPERATURES = (0.1, 0.3, 0.5)
AFRESH = 0.8
BUSY = "The server is busy with other people's parts. Nothing was changed, and nothing is wrong with your request: try it again in a minute."


# ------------------------------------------------------------------------------- what changed, in plain words
MOVES = {"offset": "distance to what holds it", "dx": "place along its holder", "dy": "place across its holder", "angle": "angle"}


def _group(names: list[str]) -> str:
    """"Spacer 1", "Spacer 2", "Spacer 3" → "Spacers 1 to 3"; "Left wheel", "Right wheel" → "Left and right wheel"."""
    if len(names) == 1:
        return names[0]
    cut = [re.fullmatch(r"(.+?) (\d+|[A-Z])", n) for n in names]
    if all(cut) and len({m[1] for m in cut}) == 1:
        ends = [m[2] for m in cut]
        run = len(ends) > 2 and [ord(x[-1]) for x in ends] == list(range(ord(ends[0][-1]), ord(ends[0][-1]) + len(ends)))
        return f"{cut[0][1]}s " + (f"{ends[0]} to {ends[-1]}" if run else plain_edit._list(ends))
    tail = {n.split(" ", 1)[1] for n in names if " " in n}
    if len(names) == 2 and len(tail) == 1 and all(" " in n for n in names):
        return f"{names[0].split(' ')[0]} and {names[1].split(' ')[0].lower()} {tail.pop()}"
    return plain_edit._list([n if i == 0 else plain_edit.the(n).removeprefix("the ") for i, n in enumerate(names)])


def rows(before: dict, after: dict, build: dict | None = None, bought: dict[str, str] | None = None) -> list[dict]:
    """Every difference as {parts, name, what, before, after, how, why}, what was asked first. how: "set", "follows" (a rule of the
    machine carried it along) or "picked" (FORGE chose another screw). Equal changes of several parts are one row."""
    d = own_edit.difference(before, after)
    a, b = resolve(before), resolve(after)
    out: list[dict] = []

    def row(pid: str, what: str, x: str, y: str, how: str, why: str = "") -> None:
        same = next((r for r in out if (r["what"], r["before"], r["after"], r["how"]) == (what, x, y, how) and pid not in r["parts"]), None)
        if same and pid != "duty":
            same["parts"].append(pid)
        else:
            out.append({"parts": [pid], "what": what, "before": x, "after": y, "how": how, "why": why})

    for pid in d["new"]:
        row(pid, "new part", "", _made_of(b.spec.part(pid)), "set")
    for pid in d["gone"]:
        row(pid, "removed", _made_of(a.spec.part(pid)), "", "set")
    for ref, v in d["values"].items():
        pid, _, param = ref.partition(".")
        if pid == "duty":
            if v["before"] is None and param != "kind" and not v["after"]:
                continue                     # a job that is new: what it leaves at nothing is not a change
            name, unit = plain_edit.DUTY.get(param, (param.replace("_", " "), ""))
            row("duty", name, plain_edit.amount(v["before"], unit), plain_edit.amount(v["after"], unit), v["how"])
        elif ref == "ground":
            row(v["after"] or "", "the fixed part", "", "yes", "set")
        elif param == "material":
            row(pid, "material", *(MATERIALS.get(v[k], {}).get("name", str(v[k])) for k in ("before", "after")), v["how"])
        elif param in ("hardware", "template"):
            if param == "hardware" and v["after"]:
                row(pid, "bought part", *(LIBRARY[v[k]].name if v[k] in LIBRARY else "a made part" for k in ("before", "after")), "set")
            elif param == "template":
                row(pid, "kind of part", *(str(v[k] or "bought").replace("_", " ") for k in ("before", "after")), "set")
        elif param == "color":
            row(pid, "colour", v["before"] or "default", v["after"] or "default", v["how"])
        elif param == "features":
            row(pid, "holes and shapes cut in it", "", "changed", "set")
        else:
            part = b.spec.part(pid)
            name, unit = plain_edit.size_name(part, param, b.values[pid])
            why = ""
            if v["how"] == "follows" and (rule := b.driven.get(ref)):
                why = next((ln.why for ln in b.spec.links if ln.set == ref), "") or "follows " + plain_edit._list(
                    list(dict.fromkeys(_ref(b, r) for r in rule["reads"]))[:3])
            row(pid, name, plain_edit.amount(v["before"], unit), plain_edit.amount(v["after"], unit), v["how"], why)
    _places(a, b, set(d["new"]) | set(d["gone"]), row)
    if build is not None and bought:
        now = purchased_from_bom(build.get("bom") or [])
        screws: dict[tuple[str, str], list[str]] = {}
        for r in purchased_diff(bought, now):
            if r["ref"].startswith("screw_"):
                screws.setdefault((r["before"], r["after"]), []).append(r["ref"])
        for (x, y), ids in screws.items():
            n = len(ids)
            out.append({"parts": [i for i in ids if i in now], "name": f"{n} screw{'s' * (n > 1)}", "what": "chosen by FORGE",
                        "before": "" if x == "none" else x, "after": "" if y == "none" else y, "how": "picked", "why": "FORGE picks screws from the sizes"})
    names = {p.id: p.name or p.id for r in (a, b) for p in r.spec.parts} | {"duty": "The job"}
    for r in out:
        r.setdefault("name", _group([names.get(i, i) for i in r["parts"]]))
    out.sort(key=lambda r: ("set", "follows", "picked").index(r["how"]))
    return out


def _made_of(p: Any) -> str:
    return LIBRARY[p.hardware].name if p.hardware in LIBRARY else MATERIALS.get(p.made_of, {}).get("name", "")


def _ref(res: Any, ref: str) -> str:
    pid, _, param = ref.partition(".")
    p = res.spec.part(pid)
    return f"the {plain_edit.size_name(p, param, res.values[pid])[0]} of {plain_edit.the(p.name or p.id)}" if p else ref


def _moved(b: Any, old: Any, m: Any, skip: set[str], row: Callable[..., None]) -> None:
    """One mate that is written differently: the part is on another one, or stands somewhere else on it."""
    pid = m.b.split(".")[0]
    if pid in skip:
        return
    if (old.a, old.b) != (m.a, m.b):
        on = b.spec.part(m.a.split(".")[0])
        row(pid, "place", "", "now on " + plain_edit.the(on.name or on.id), "set")
        return
    for k, name in MOVES.items():
        x, y = getattr(old, k, None), getattr(m, k, None)
        if x != y and isinstance(x, (int, float, type(None))) and isinstance(y, (int, float, type(None))):
            row(pid, name, *(plain_edit.amount(v or 0, "°" if k == "angle" else "mm") for v in (x, y)), "set")
        elif x != y:
            row(pid, name, "", "changed", "set")


def _places(a: Any, b: Any, skip: set[str], row: Callable[..., None]) -> None:
    """What stands somewhere else, and what is screwed or cut differently."""
    # a part can be held by several mates (a gear between its shaft and its finger), so each is compared with its own one: the mate
    # between the same two faces, else one that holds the same part
    left, came = [m for m in a.spec.mates if m not in b.spec.mates], [m for m in b.spec.mates if m not in a.spec.mates]
    for same in (lambda o, m: (o.a, o.b) == (m.a, m.b), lambda o, m: o.b.split(".")[0] == m.b.split(".")[0]):
        for m in list(came):
            old = next((o for o in left if same(o, m)), None)
            if old is None:
                continue
            left.remove(old)
            came.remove(m)
            _moved(b, old, m, skip, row)
    for res, rest, word in ((b, came, "now also on "), (a, left, "no longer on ")):      # a hold that is new, or gone
        for m in rest:
            pid, on = m.b.split(".")[0], res.spec.part(m.a.split(".")[0])
            if pid not in skip and on.id not in skip:
                row(pid, "place", "", word + plain_edit.the(on.name or on.id), "set")
    key = lambda j: (j.kind, j.at)                                                               # noqa: E731
    old_j, new_j = ({key(j): j for j in r.spec.joints} for r in (a, b))
    for k in dict.fromkeys([*old_j, *new_j]):
        x, y, pid = old_j.get(k), new_j.get(k), k[1].split(".")[0]
        if x == y or pid in skip:
            continue
        what = "screws" if k[0] == "bolt" else "opening" if k[0] == "pass" else "set screw"
        size = lambda j: "" if j is None else str(getattr(j, "size", None) or "yes")               # noqa: E731
        row(pid, what, size(x) or "none", size(y) or "none" if size(x) != size(y) else "changed", "set")


# ------------------------------------------------------------------------------- is it what was said?
_SAID = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|inch(?:es)?|in\b|\"|%|percent|kg|g\b|grams?|teeth|°|degrees?)", re.I)


def unmet(request: str, before: dict, after: dict) -> list[str]:
    """The sizes of the request that are nowhere in what changed: not as a new value, nor as the step to it. Said to the model, and to
    the visitor if it stays so. A help, not a proof: it can't tell whether the right part got the size."""
    d = own_edit.difference(before, after)
    nums: list[tuple[float, float]] = [(float(v["before"]), float(v["after"])) for v in d["values"].values()
                                       if all(isinstance(v[k], (int, float)) and not isinstance(v[k], bool) for k in ("before", "after"))]
    loose = [float(x) for line in d["rules"]["new"] for x in re.findall(r"\d+(?:\.\d+)?", line)]
    b = resolve(after)
    loose += [float(v) for pid in d["new"] for v in b.values[pid].values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    gone = [float(x) for line in d["rules"]["gone"] for x in re.findall(r"\d+(?:\.\d+)?", line)] + [0.0]
    out = []
    for m in _SAID.finditer(own.clean(request)):
        v, u = float(m[1]), m[2].lower()
        if u in ("%", "percent"):
            ok = any(x and abs(abs(y / x - 1) * 100 - v) < 0.6 for x, y in nums)
        else:
            q = v * (10 if u.startswith("c") else 25.4 if u[0] in 'i"' else 0.001 if u[0] == "g" else 1)
            near = lambda x: abs(x - q) < max(1e-3 * q, 1e-6) + 0.006 * (u[0] in 'i"')                                                 # noqa: E731
            ok = any(near(y) or near(abs(y - x)) or near(2 * y) for x, y in nums) or any(near(y) or near(abs(y - x)) for y in loose for x in gone)
        if not ok:
            out.append(m[0].strip())
    return list(dict.fromkeys(out))


_ABSENT = re.compile(r"^there (?:is|are) no (.+?) on this machine$", re.I)


def wrongly_absent(spec: dict, why: str) -> list[str]:
    """The parts that the model says aren't there and are: its "cannot" is false then. Nothing if it may be right."""
    m = _ABSENT.match(why.strip().rstrip("."))
    parts = resolve(spec).spec.parts if m else []
    words = re.findall(r"[a-z]+", m[1].lower()) if m else []
    return [p.name or p.id for p in parts if plain_edit._Part(p).called(words)]


# ------------------------------------------------------------------------------- build it, or say why not
def _gate(build: dict) -> list[dict]:
    """The failed checks that refuse a change (build.py, Assembled.failing)."""
    return [c for c in build["checks"] if c["status"] == "fail" and c.get("gate", True)]


def _result(kind: str, by: str, began: float, **more: Any) -> dict:
    return {"type": "result", "data": {"kind": kind, "by": by, "model": own.label() if by == "model" else None, "build": None, "rows": [], "errors": [],
                                       "error_parts": [], "failing": [], "unmet": [], "note": "", "attempts": [], "why": "",
                                       "seconds": round(time.monotonic() - began, 1)} | more}


def said(kind: str, why: str, detail: str = "") -> dict:
    """The result of a sentence that nothing was built for. `detail`: the limit that stopped it, told after `why`."""
    return _result(kind, "code", time.monotonic(), why=why, errors=[why, f"In detail: {detail}"] if detail else [])


def _changed(by: str, began: float, spec: dict, build: dict, bought: dict[str, str] | None, **more: Any) -> dict:
    return _result("changed", by, began, build=build, rows=rows(spec, build["spec"], build, bought),
                   failing=[c["title"] for c in build["checks"] if c["status"] == "fail"], **more)


def _refused(by: str, began: float, errors: list[str], build: dict | None, **more: Any) -> dict:
    parts = [p for c in _gate(build) for p in c.get("parts") or []] if build else []
    return _result("refused", by, began, errors=errors, error_parts=list(dict.fromkeys(parts)), **more)


async def _plan(spec: dict, new: dict) -> list[dict]:
    """What is about to change, to show while it is built. Nothing is promised: FORGE may refuse it."""
    try:
        return await asyncio.to_thread(rows, spec, new)
    except ValueError:
        return []


async def by_code(spec: dict, reading: plain_edit.Reading, build_job: Job, bought: dict[str, str] | None = None) -> AsyncIterator[dict]:
    began = time.monotonic()
    try:
        new = await asyncio.to_thread(own_edit.apply, spec, reading.answer)
        yield {"type": "working", "n": 1, "of": 1, "stage": "building", "text": "FORGE is building and checking it", "rows": await _plan(spec, new)}
        build = await build_job(new, own.MAX_SECONDS)
    except CadBusy:
        yield {"type": "error", "errors": [], "message": BUSY}
        return
    except CadTimeout:
        yield _refused("code", began, ["Building it takes too long, so FORGE stopped."], None)
        return
    except (DesignError, ShorthandError) as e:
        yield _refused("code", began, list(getattr(e, "errors", None) or [str(e)]), None)
        return
    if bad := _gate(build):
        yield _refused("code", began, [f"{c['title']}: {c['detail']}" for c in bad], build)
        return
    yield _changed("code", began, spec, build, bought, note=reading.note)


def _read(spec: dict, text: str) -> tuple[dict | None, str | None, list[str]]:
    """(the new machine, the reason of a `cannot` line, what is wrong). The only reader of the model's answer."""
    try:
        new = own_edit.apply(spec, text)
        if "cannot" in new:
            return None, own.clean(new["cannot"])[:300].rstrip("."), []
        problems = repair.precheck(new)
        if not problems:
            d = own_edit.difference(spec, new)
            if not (d["new"] or d["gone"] or d["values"] or d["rules"]["new"] or d["rules"]["gone"]):
                problems = ["That changes nothing."]
        return new, None, problems
    except ShorthandError as e:
        return None, None, e.errors
    except ValueError as e:
        return None, None, [str(e)]
    except Exception as e:  # noqa: BLE001  a text the reader did not expect is one it can't read
        log.warning("The reader of changes failed on a model's text: %s", type(e).__name__)
        return None, None, ["FORGE could not read that."]


async def by_model(spec: dict, request: str, build_job: Job, bought: dict[str, str] | None = None) -> AsyncIterator[dict]:
    """Up to own.ROUNDS proposals. One that builds but misses a size of the request goes back as well, and the nearest is the answer.
    Everything is awaited in the caller's task, so closing the iterator stops the model at once."""
    url, began = own.address() or "", time.monotonic()
    attempts: list[dict] = []
    best: tuple[list[str], dict] | None = None
    last: tuple[list[str], dict | None] = ([], None)
    previous: tuple[str, list[str], list[str]] | None = None
    stopped = f"its limit of {own.ROUNDS} proposals"
    afresh = False                              # the last answer was no change at all: told of it, the model mostly says it again

    def left() -> float:
        return max(0.1, began + own.MAX_SECONDS - time.monotonic())

    def working(n: int, stage: str, text: str) -> dict:
        return {"type": "working", "n": n, "of": own.ROUNDS, "stage": stage, "text": text}

    try:
        for n in range(1, own.ROUNDS + 1):
            yield working(n, "writing", "The model is writing the change" if n == 1 else "The model is trying again with FORGE's reasons")
            msgs = await asyncio.to_thread(own_edit.messages, spec, request, previous)
            text, _, cut = await own.generate(url, own.prompt(msgs), AFRESH if afresh else TEMPERATURES[min(n, len(TEMPERATURES)) - 1],
                                               left(), own_edit.grammar())
            own._note(url, True)
            new, build, advice, miss, afresh = None, None, [], [], False
            if cut:
                problems = [f"The answer was longer than {own.REPLY_TOKENS} tokens and was cut off."]
            elif previous and text.strip() == previous[0].strip():
                problems, advice = ["This is the same answer again.", *(p for p in previous[1] if not p.startswith("This is the same"))], previous[2]
            else:
                new, declined, problems = await asyncio.wait_for(asyncio.to_thread(_read, spec, text.strip()), left())
                if declined and (here := await asyncio.to_thread(wrongly_absent, spec, declined)):
                    problems, afresh = [f"The model said \"{declined}\", but this machine has {plain_edit._list([plain_edit.the(x) for x in here])}."], True
                elif declined and best is None:       # its reason is shown only when it names a part FORGE has none of, and the sentence asks for one
                    holds = (await asyncio.to_thread(kind.refusal, request, declined))["holds"]
                    yield _result("declined", "model", began, why=declined, attempts=attempts, holds=holds,
                                  ideas=[] if holds else await asyncio.to_thread(plain_edit.suggest, spec))
                    return
                elif declined:
                    break
            if new is not None and not problems:
                yield working(n, "building", "FORGE is building and checking it") | {"rows": await _plan(spec, new)}
                try:
                    build = await asyncio.wait_for(build_job(new, left()), left())
                    problems = [f"{c['title']}: {c['detail']}" for c in _gate(build)]
                    if problems:
                        advice = await asyncio.to_thread(repair.advice, build)
                    else:
                        miss = unmet(request, spec, build["spec"])
                        problems = [f"The request says \"{x}\", but nothing became that size or changed by it." for x in miss]
                        if best is None or len(miss) < len(best[0]):
                            best = miss, build
                except CadBusy:
                    yield {"type": "error", "errors": [], "message": BUSY}
                    return
                except CadTimeout:
                    problems = ["FORGE stopped building it: it takes too long. Change less."]
                except DesignError as e:
                    problems = list(e.errors) or [str(e)]
                    advice = repair.explain(problems)
            if new is not None or not last[0]:
                last = problems, build if not miss else None
            attempts.append({"n": n, "ok": not problems, "built": build is not None, "problems": [own._shorter(p, 400) for p in problems[:8]]})
            yield {"type": "attempt", **attempts[-1]}
            if not problems:
                break
            previous = None if afresh else (text, problems, advice)
    except TimeoutError:
        stopped = f"its time limit of {own.MAX_SECONDS:.0f} seconds"
    except own.TooLong:      # this machine, not the model: it stays on offer to everyone
        stopped = "the length of text the model can read"
        if best is None and not attempts:
            last = ["This machine is too long for FORGE's own model to read. Changes of one part and one size, like “10 mm longer”, work without it."], None
    except own.Down as e:
        if best is None:
            log.warning("FORGE's own model did not answer: %s", e)
            own._note(url, False)
            yield {"type": "error", "errors": [], "message": "FORGE's own model is not answering right now, so nothing was changed. Changes of one part and "
                                                             "one size, like “10 mm longer”, work without it."}
            return
    if best:
        yield _changed("model", began, spec, best[1], bought, unmet=best[0], attempts=attempts)
    else:
        yield _refused("model", began, last[0], last[1], attempts=attempts, stopped_by=stopped)
