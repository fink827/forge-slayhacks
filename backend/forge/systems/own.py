"""FORGE's own small model: it proposes a machine in FORGE's shorthand, with no key, on FORGE's own server.

The model is AI. Everything else here is ordinary code: the text it is given, the reading of its answer
(shorthand.py), the build and the checks. Off unless FORGE_OWN_MODEL_URL holds the address of a llama-server
(llama.cpp) that only this backend can reach; docs/OWN_MODEL_SERVING.md says how it is run.

WHAT TRAINING MUST USE. A training row is made with `training_row`, or with the two functions it is made of:

    messages(request)                              [system, user]: the first proposal
    messages(request, (answer, problems, advice))  [system, user, assistant, user]: the next one, after FORGE's reply
    prompt(messages)                               the exact text sent to the model

`prompt` writes what Qwen3.5's own chat template writes with enable_thinking=False, so a trainer may hand the
messages to `apply_chat_template(..., add_generation_prompt=True, enable_thinking=False)` and gets the same text. FORGE
renders it itself and sends it to llama-server's /completion, so the copy of a template in a GGUF file can't
change it. The answer is bare shorthand, as shorthand.write makes it, ended by <|im_end|>. Every request, in training too,
goes through `clean`.

The model's text is untrusted. Nothing but `shorthand.read` consumes it: it is never run or logged. The visitor who asked may
watch it being written: `plain_text` of it goes to their page, a few times a second, and is shown there as text, marked as the
model's. Apart from that they see FORGE's own sentences about it (which may quote a word of it), the sentence of a `cannot`
line, marked as the model's words, and the machine FORGE built.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
import unicodedata
from collections import OrderedDict
from functools import lru_cache
from typing import Any, AsyncIterator, Awaitable, Callable

import httpx

from ..engine import DesignError
from ..templates import TEMPLATES
from ..worker import TIMEOUT_S, CadBusy, CadTimeout
from . import architect, kind, mend, repair, shorthand
from .asked import DIFFER, misnamed
from .library import LIBRARY

log = logging.getLogger("forge.api")

ROUNDS = 3                                                          # proposals for one request
MAX_SECONDS = float(os.environ.get("FORGE_OWN_SECONDS", "180"))     # one request, from its turn to its end
MAX_WAITING = int(os.environ.get("FORGE_OWN_QUEUE", "3"))           # requests that may wait behind the one at work
REPLY_TOKENS = 1000        # a typical machine takes under 250, the longest the factory makes about 900
REPLY_CHARS = 6000         # far more than REPLY_TOKENS can be
TEMPERATURES = (0.0, 0.9, 0.9)      # the first proposal is the model's likeliest; a repair has to stray from it, or it is the same again
GRAMMAR = os.environ.get("FORGE_OWN_GRAMMAR", "1") != "0"           # let the model write shorthand lines only
MIN_REQUEST, MAX_REQUEST = 3, 500   # characters
KEEP = 12                  # finished answers kept in memory, about 1.7 MB each
PROVIDER = "FORGE's own model"


def address() -> str | None:
    """Where the model is served, or None: then this whole feature is off."""
    url = os.environ.get("FORGE_OWN_MODEL_URL", "").strip().rstrip("/")
    if url and not re.fullmatch(r"https?://[^\s/]+(/[^\s]*)?", url):
        log.warning("FORGE_OWN_MODEL_URL is not an http(s) address; FORGE's own model stays off")
        return None
    return url or None


def label() -> str:
    """The model's name as the page shows it. The owner of the server sets it together with the file it serves."""
    return os.environ.get("FORGE_OWN_MODEL_NAME", "").strip()[:80] or "a small model trained for FORGE"


# ------------------------------------------------------------------------------- what the model is told
SYSTEM = "You design machines for FORGE. Answer in FORGE shorthand only."


def clean(text: str) -> str:
    """A visitor's text as one line of ordinary characters. Control and invisible characters go, and a "<" that could begin one
    of the model's control words (<|im_end|>, </think>) is set apart from what follows, so a request can't end its own
    turn and speak as the system."""
    text = "".join(" " if c.isspace() else c for c in text if c.isspace() or unicodedata.category(c)[0] != "C")
    return " ".join(re.sub(r"<(?=[|/A-Za-z])", "< ", text).split())


def _shorter(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0] + "…"


def _in_shorthand(text: str) -> str:
    """repair.py words its advice for models that write JSON: the same advice in the words of the shorthand."""
    text = re.sub(r'add the joint \{"kind": "pass", "at": "([\w.]+)", "through": \["(\w+)"\]\}', r"add the line `pass \1 thru \2`", text)
    for json_words, words in (('"reverse": true', "`reverse`"), ('"reverse": false', "no `reverse`"), ('"clearance": ', "c=")):
        text = text.replace(json_words, words)
    return re.sub(r'"(\w+)": (-?[\w.]+)', r"\1=\2", text).replace('"depth"', "depth=").replace('"opening"', "opening=")


def differences(asked: dict) -> list[str]:
    """What asked.py found to differ from the request, worded for the model. Numbers it could not compare are no problem."""
    return [_shorter(f"The request says \"{r['quote']}\", but {r['thing'] or 'it'} is {r['measured']}.", 200)
            for r in asked.get("rows", []) if r["status"] == DIFFER and r["measured"]]


def feedback(problems: list[str], advice: list[str]) -> str:
    """FORGE's reply to a proposal that failed. Short: a small model reads it on two processor cores."""
    out = ["FORGE did not accept that:", *("- " + _shorter(clean(p), 200) for p in problems[:4])]
    if advice:
        out += ["What would fix it:", *("- " + _shorter(clean(_in_shorthand(a)), 240) for a in advice[:3])]
    return "\n".join([*out, "Write the whole machine again."])


def messages(request: str, previous: tuple[str, list[str], list[str]] | None = None) -> list[dict]:
    """Everything the model is told. `previous`: its last answer, what was wrong with it and what would fix it."""
    out = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": clean(request)}]
    if previous:
        answer, problems, advice = previous
        lines = [clean(line) for line in answer.split("\n")]
        out += [{"role": "assistant", "content": "\n".join(x for x in lines if x)}, {"role": "user", "content": feedback(problems, advice)}]
    return out


def prompt(msgs: list[dict]) -> str:
    """The messages as the text the model reads, up to where its answer starts."""
    return "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in msgs) + "<|im_start|>assistant\n<think>\n\n</think>\n\n"


def training_row(request: str, answer: str, previous: tuple[str, list[str], list[str]] | None = None) -> dict:
    """One row for training: the messages with the answer last."""
    return {"messages": [*messages(request, previous), {"role": "assistant", "content": answer.strip()}]}


@lru_cache(maxsize=1)
def grammar() -> str:
    """A llama.cpp grammar (GBNF) of shorthand lines, made from the shorthand's own words so that it can't fall behind
    them. It settles what a line starts with, and that a part is one FORGE has; `shorthand.read` judges the rest."""
    def any_of(words) -> str:
        return " | ".join(json.dumps(w) for w in words)

    plain = [k for k in shorthand.KEYWORDS if k not in ("name", "from", "cannot")]
    return "\n".join([
        'root ::= "cannot " text | line ("\\n" line)*',
        'line ::= "name " text | "from " base | (' + any_of(plain) + ') (" " word)+ | mate | part',
        'mate ::= ref " " (">" | "=") " " ref (" " word)*',
        'part ::= [a-z] [a-z0-9_]* ("*" [0-9]*)? ": " (kind | key "=" word) (" " word)*',
        "kind ::= " + any_of([*dict.fromkeys([*shorthand.SHAPES, *TEMPLATES]), *("@" + i for i in LIBRARY)]),
        "base ::= " + any_of(shorthand.BASES),
        'ref ::= [a-z] [a-z0-9_*]* "." [a-z] [a-z0-9_*]*',
        "key ::= [a-z] [a-z0-9_]*",
        'word ::= ([!#-~] | "\\"" [ !#-~]* "\\"")+',
        "text ::= [^\\x00-\\x1F\\x7F]+",
    ]) + "\n"


# ------------------------------------------------------------------------------- the model's server
class Down(Exception):
    """The model's server does not answer, or not as a llama-server does."""


class TooLong(Exception):
    """This question is more text than the model reads at once. It is there, and answers everyone else."""


_client_options: dict = {"follow_redirects": False, "trust_env": False}     # never through a proxy, never elsewhere


async def generate(url: str, text: str, temperature: float, seconds: float, rules: str | None = None,
                   so_far: Callable[[str], None] | None = None) -> tuple[str, int, bool]:
    """(answer, tokens read and written, was it cut off). `rules`: a grammar in place of a new machine's; `so_far` is
    called with the answer as far as it is written. TimeoutError after `seconds`, TooLong for a question the model can't hold. Cancelling this closes the connection, and llama-server stops writing."""
    ask = {"prompt": text, "n_predict": REPLY_TOKENS, "temperature": temperature, "top_p": 0.95, "stream": True, "cache_prompt": True,
           "stop": ["<|im_end|>", "<|im_start|>"]} | ({"grammar": rules or grammar()} if GRAMMAR else {})
    got, size = [], 0
    try:
        async with asyncio.timeout(seconds), httpx.AsyncClient(timeout=httpx.Timeout(None, connect=5), **_client_options) as c:
            async with c.stream("POST", url + "/completion", json=ask) as r:
                if r.status_code != 200:
                    if r.status_code == 400 and b"exceed_context_size" in await r.aread():
                        raise TooLong
                    raise Down(f"HTTP {r.status_code}")
                async for line in r.aiter_lines():
                    if line.startswith("error:"):
                        raise Down("an error in the stream")
                    if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                        continue
                    ev = json.loads(line[5:])
                    if "error" in ev:
                        raise Down("an error in the stream")
                    got.append(str(ev.get("content") or ""))
                    size += len(got[-1])
                    if so_far and got[-1]:
                        so_far("".join(got))
                    if ev.get("stop"):
                        used = int(ev.get("tokens_evaluated") or 0) + int(ev.get("tokens_predicted") or 0)
                        t = ev.get("timings") or {}      # llama-server's own clock: how long the reading and the writing took
                        if t:
                            log.info("own model: read %s tokens (%s cached) in %.2f s, wrote %s tokens in %.2f s", t.get("prompt_n"), ev.get("tokens_cached"),
                                     float(t.get("prompt_ms") or 0) / 1000, t.get("predicted_n"), float(t.get("predicted_ms") or 0) / 1000)
                        return "".join(got), used, ev.get("stop_type") == "limit"
                    if size > REPLY_CHARS:
                        return "".join(got), 0, True
    except (httpx.HTTPError, ValueError, AttributeError, TypeError) as e:
        raise Down(type(e).__name__) from None
    raise Down("the answer broke off")


CHECK_S = 10.0             # how long the answer to "is it there?" is believed
_seen: tuple[str, float, bool] = ("", 0.0, False)      # address, when, was it there


def _note(url: str, up: bool) -> None:
    global _seen
    _seen = (url, time.monotonic(), up)


async def available() -> bool:
    """Is the model's server up and its model loaded? Asked at most every CHECK_S, and not while it is writing for someone."""
    url = address()
    if url is None:
        return False
    if _seen[0] == url and (time.monotonic() - _seen[1] < CHECK_S or _seen[2] and LINE.busy):
        return _seen[2]
    try:
        async with httpx.AsyncClient(timeout=2.0, **_client_options) as c:
            up = (await c.get(url + "/health")).status_code == 200
    except httpx.HTTPError:
        up = False
    _note(url, up)
    return up


# ------------------------------------------------------------------------------- one at a time
class Refused(Exception):
    """No place in the line; `status` is the HTTP status that says why."""

    def __init__(self, status: int, why: str):
        super().__init__(why)
        self.status = status


class _Place:
    def __init__(self, owner: str, ip: str):
        self.owner, self.ip, self.moved = owner, ip, asyncio.Event()


class Line:
    """The visitors whose request is being worked on (the first) or waits (the rest), in the order they came."""
    PER_ADDRESS = 2        # places one address may hold: a household, not a script

    def __init__(self) -> None:
        self._places: list[_Place] = []

    @property
    def busy(self) -> bool:
        return bool(self._places)

    def join(self, owner: str, ip: str) -> _Place:
        if any(p.owner == owner for p in self._places) or sum(p.ip == ip for p in self._places) >= self.PER_ADDRESS:
            raise Refused(409, "FORGE's own model is already working on a request of yours. Wait for it to end, or stop it, then try again.")
        if len(self._places) > MAX_WAITING:
            raise Refused(503, f"FORGE's own model is busy: it works on one request at a time, and {MAX_WAITING} more are waiting. "
                               "Try again in a minute or two. The examples open right away.")
        self._places.append(_Place(owner, ip))
        return self._places[-1]

    def leave(self, place: _Place) -> None:
        if place in self._places:
            self._places.remove(place)
            for p in self._places:
                p.moved.set()

    async def turn(self, place: _Place) -> AsyncIterator[int]:
        """How many are ahead, each time that changes; it ends when nobody is."""
        while ahead := self._places.index(place):
            place.moved.clear()
            yield ahead
            await place.moved.wait()


LINE = Line()


# ------------------------------------------------------------------------------- answers already found
_kept: "OrderedDict[str, dict]" = OrderedDict()


def _key(request: str) -> str:
    return json.dumps([address(), label(), clean(request)])


def kept(request: str) -> dict | None:
    """The finished answer to exactly this request, if one is kept: in memory only, so a restart starts empty. Only a machine
    that passed and a refusal are kept; after a failed run, asking again asks the model again."""
    out = _kept.get(_key(request))
    if out is None:
        return None
    _kept.move_to_end(_key(request))
    return out | {"cached": True}


def _keep(request: str, out: dict) -> None:
    _kept[_key(request)] = out
    while len(_kept) > KEEP:
        _kept.popitem(last=False)


# ------------------------------------------------------------------------------- propose, build, check, repair
def read(text: str) -> tuple[dict | None, str | None, list[str]]:
    """(spec, the reason of a `cannot` line, what is wrong with the text). The only reader of the model's text."""
    try:
        spec = shorthand.read(text)
    except shorthand.ShorthandError as e:
        return None, None, e.errors
    except Exception as e:  # noqa: BLE001  a text the reader did not expect is one it can't read
        log.warning("The shorthand reader failed on a model's text: %s", type(e).__name__)
        return None, None, ["FORGE could not read that."]
    if "cannot" in spec:
        return None, clean(spec["cannot"])[:300].rstrip("."), []
    return spec, None, repair.precheck(spec)


def read_named(text: str) -> tuple[dict | None, str | None, list[str], dict | None]:
    """As `read`, and the machine goes by a name that fits it: (spec, refusal, problems, what was wrong with the model's name or None).
    The model names its machine in a line of its own and nothing holds it to that: "gripper" stood over one motor turning an arm. A name
    that names a part or a kind of machine the machine doesn't have (asked.misnamed, ordinary code) is replaced, before anything is built,
    by what the machine is in kind.py's words, and what the model called it is kept to be said."""
    spec, refused, problems = read(text)
    named = misnamed(spec) if spec is not None and not problems else None
    return (spec | {"name": named["name"]} if named else spec), refused, problems, named


def _judged(build: dict) -> tuple[list[str], list[str]]:
    problems = architect.judge(build)
    return problems, repair.advice(build) if problems else []


async def _compared(asked_job: Callable[[dict, str], Awaitable[dict]], spec: dict, request: str, seconds: float) -> list[str]:
    """The numbers that differ, after the kind of thing when that differs (kind.py). A comparison that can't be made is no reason to turn a machine down."""
    wrong = [p] if (p := kind.problem(kind.compare(request, spec))) else []
    try:
        return wrong + differences(await asyncio.wait_for(asked_job(spec, request), max(0.1, seconds)))
    except TimeoutError:
        return wrong
    except (CadBusy, CadTimeout, DesignError):
        return wrong
    except Exception as e:  # noqa: BLE001
        log.warning("The comparison with the request failed: %s", type(e).__name__)
        return wrong


def _far(problems: list[str]) -> int:
    """How far a machine that passes the checks is from the request: another kind of thing is farther than any number."""
    return len(problems) + 100 * any(p.startswith(kind.PROBLEM) for p in problems)


TELL_S = 0.25              # the model's text goes to the page at most this often


def plain_text(text: str) -> str:
    """The model's text for the page: printable characters and line ends."""
    return "".join(c for c in text if c == "\n" or c.isprintable())[:REPLY_CHARS]


async def _watched(job: Callable[[Callable[[dict], None]], Awaitable[Any]]) -> AsyncIterator[tuple[dict | None, Any]]:
    """`job(say)` runs; what it says comes out as (event, None) at once, and its result last as (None, result). Closing this, or
    cancelling whoever reads it, stops the job."""
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.ensure_future(job(q.put_nowait))
    task.add_done_callback(lambda _t: q.put_nowait(None))
    try:
        while (ev := await q.get()) is not None:
            yield ev, None
        yield None, await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def _mended(text: str, problems: list[str], request: str, build_job: Callable[[dict, float, Callable[[dict], None]], Awaitable[dict]],
                  asked_job: Callable[[dict, str], Awaitable[dict]] | None, left: Callable[[], float]) -> tuple[mend.Mend, dict, dict, dict | None] | None:
    """(the mend, its spec, its build, what was wrong with its name) when FORGE's ordinary code (mend.py) can correct `text` into a proposal that reads, builds, fails no
    check and has the numbers of the request. Nothing here asks the model. At most `mend.MAX_BUILDS` builds, none started after about
    `mend.MAX_SECONDS` seconds; a build that has started may take its own time limit (on a busy server one build alone takes longer than
    MAX_SECONDS), and never past the request's own time limit."""
    got: dict = {}

    async def judge(candidate: str) -> list[str]:
        spec, _, wrong, named = await asyncio.to_thread(read_named, candidate)
        if spec is None or wrong:
            return wrong or ["not a machine"]
        try:
            build = await asyncio.wait_for(build_job(spec, max(0.1, left()), lambda _ev: None), max(0.1, left()))
        except DesignError as e:
            return list(e.errors) or [str(e)]
        except (CadBusy, CadTimeout):
            return ["FORGE could not build it in time."]
        problems, _ = await asyncio.to_thread(_judged, build)
        if not problems and asked_job is not None:
            problems = await _compared(asked_job, spec, request, left())
        if not problems:
            got["spec"], got["build"], got["named"] = spec, build, named
        return problems

    try:
        found = await asyncio.wait_for(mend.search(text, problems, request, judge, left), max(0.1, min(left(), mend.MAX_SECONDS + build_seconds())))
    except TimeoutError:
        return None
    except Exception as e:  # noqa: BLE001  a mender that fails is no reason to lose the proposal
        log.warning("The mender failed: %s", type(e).__name__)
        return None
    return (found, got["spec"], got["build"], got["named"]) if found and got else None


def next_try(request: str, tried: list[tuple[str, list[str], list[str]]]) -> tuple[list[dict[str, str]], float, bool]:
    """(what the model is asked, its temperature, whether from scratch) after the proposals `tried`, each (text, problems, advice). The
    model is told what was wrong with its last one. When it answered that with the same text again, telling it once more brings the
    same a third time, so it starts from scratch, without its old answer in front of it. When its last two were both another kind of thing
    than asked (kind.py) and the request's first word says nothing of the kind ("something that can hold my camera"), it starts from scratch
    too, asked in the kind FORGE read from the request ("a stand that can hold my camera"): `asked_as` says it. The exam asks in the same way."""
    again = len(tried) > 1 and tried[-1][0].strip() == tried[-2][0].strip()
    other = kind.restated(request) if len(tried) > 1 and all(any(p.startswith(kind.PROBLEM) for p in t[1]) for t in tried[-2:]) else None
    afresh = again or other is not None
    return messages(other or request, tried[-1] if tried and not afresh else None), TEMPERATURES[min(len(tried), len(TEMPERATURES) - 1)], afresh


def asked_as(request: str, msgs: list[dict]) -> str | None:
    """The words the model was asked in, when they are not the request's (next_try)."""
    return None if msgs[1]["content"] == clean(request) else msgs[1]["content"]


async def run(request: str, build_job: Callable[[dict, float, Callable[[dict], None]], Awaitable[dict]],
              asked_job: Callable[[dict, str], Awaitable[dict]] | None = None) -> AsyncIterator[dict]:
    """`working` and `attempt` events, then one `result` or `error`; between them, for somebody who watches, `text` (what the
    model has written so far), `solids` (the placed parts, to draw) and `check` (one finished check), each with the proposal's
    number. `build_job(spec, seconds, say)` builds in the worker pool and says the last two.
    `asked_job(spec, request)` compares the numbers of the request with the machine: one that passes every check but is not
    what was asked goes back to the model too, and the one nearest to the request is the answer, whatever comes after it.
    Closing the iterator stops the model at once."""
    url = address()
    began = time.monotonic()
    attempts: list[dict] = []
    shown: dict | None = None
    best: tuple[int, dict] | None = None        # (differences from the request, build) of the machine to fall back on
    tried: list[tuple[str, list[str], list[str]]] = []
    tokens, stopped, refused = 0, f"its limit of {ROUNDS} proposals", None
    names: list[tuple[dict, dict]] = []         # (a build, what the model called that machine) where FORGE's code gave it another name

    def left() -> float:
        return began + MAX_SECONDS - time.monotonic()

    def working(n: int, stage: str, text: str) -> dict:
        return {"type": "working", "n": n, "of": ROUNDS, "stage": stage, "text": text}

    def result(ok: bool) -> dict:
        return {"ok": ok, "build": shown, "notes": [], "attempts": attempts, "tokens": tokens, "stopped_by": None if ok else stopped,
                "kind": kind.compare(request, shown["spec"]) if shown and "spec" in shown else None, "nearest": bool(best and best[0]),
                "refusal": kind.refusal(request, refused) if refused else None,
                "renamed": next((named for build, named in names if build is shown), None),
                "declined": refused, "mended": next((a["mended"] for a in attempts if a.get("mended") and a["ok"]), []), "provider": PROVIDER, "model": label(), "error": None, "own": True, "cached": False,
                "seconds": round(time.monotonic() - began, 1)}

    try:
        for n in range(1, ROUNDS + 1):
            msgs, warmth, afresh = next_try(request, tried)
            said_as = asked_as(request, msgs)
            yield working(n, "writing", "The model is writing a proposal" if n == 1 else f"The model is starting again from scratch, asked for “{said_as}”" if said_as
                          else "The model is starting again from scratch" if afresh else "The model is writing a new proposal with FORGE's reasons") | ({"asked_as": said_as} if said_as else {})
            asked, previous = prompt(msgs), tried[-1] if tried else None

            async def write(say, asked=asked, warmth=warmth, n=n):
                last = [0.0]

                def so_far(t: str) -> None:
                    if time.monotonic() - last[0] >= TELL_S:
                        last[0] = time.monotonic()
                        say({"type": "text", "n": n, "text": plain_text(t)})
                got = await generate(url or "", asked, warmth, max(0.1, left()), so_far=so_far)
                say({"type": "text", "n": n, "text": plain_text(got[0])})
                return got
            async with contextlib.aclosing(_watched(write)) as writing:
                async for ev, got in writing:
                    if ev:
                        yield ev
                    else:
                        text, used, cut = got
            _note(url or "", True)
            tokens += used
            spec, build, advice, named = None, None, [], None
            if cut:         # half a text may read as a whole, smaller machine
                problems = [f"The answer was longer than {REPLY_TOKENS} tokens and was cut off."]
            elif previous and text.strip() == previous[0].strip():       # the same machine fails in the same way
                problems, advice = ["This is the same proposal again.", *(p for p in previous[1] if not p.startswith("This is the same"))], previous[2]
            else:
                spec, refused, problems, named = await asyncio.wait_for(asyncio.to_thread(read_named, text.strip()), max(0.1, left()))
                if refused and (said := kind.refusal(request, refused))["can"] and not said["holds"] and n < ROUNDS:
                    problems, refused = [f"FORGE can make {said['can']} with its parts. Write the machine."], None     # a reason the request doesn't bear out
                elif refused:
                    stopped = "the conclusion that FORGE has no parts for this"
                    break
                if not problems:
                    yield working(n, "building", "FORGE is building and checking it")
                    try:
                        async def make(say, spec=spec, n=n):
                            return await asyncio.wait_for(build_job(spec, max(0.1, left()), lambda ev: say(ev | {"n": n})), max(0.1, left()))
                        async with contextlib.aclosing(_watched(make)) as making:
                            async for ev, got in making:
                                if ev:
                                    yield ev
                                else:
                                    build = got
                        if named:
                            names.append((build, named))
                        problems, advice = await asyncio.to_thread(_judged, build)
                        if best is None:
                            shown = build
                        if not problems and asked_job is not None:
                            yield working(n, "comparing", "FORGE is comparing it with your request")
                            problems = await _compared(asked_job, spec, request, left())
                            if best is None or _far(problems) < best[0]:
                                best, shown = (_far(problems), build), build
                    except CadBusy:
                        yield {"type": "error", "errors": [], "message": "The server is busy with other people's parts, and those go first. "
                                                                         "Nothing is wrong with your request: try it again in a minute."}
                        return
                    except CadTimeout:
                        problems = ["FORGE stopped building it: it takes too long. Use fewer or simpler parts."]
                    except DesignError as e:
                        problems = list(e.errors) or [str(e)]
                        advice = repair.explain(problems)
            fixed = None
            if problems and not cut and not problems[0].startswith("This is the same proposal") and not _far(problems) >= 100 and left() > 2:
                yield working(n, "mending", "FORGE's own code is trying to correct a slip in it")
                fixed = await _mended(text, problems, request, build_job, asked_job, left)
            if fixed:       # still this proposal: what FORGE's code changed in it is said, and both texts are kept
                found, spec, build, named = fixed
                if named:
                    names.append((build, named))
                attempts.append({"n": n, "ok": True, "built": True, "problems": [], "advice": [], "parts": len(spec["parts"]),
                                 "mended": list(found.says), "model_problems": [_shorter(p, 400) for p in problems[:8]],
                                 "model_text": plain_text(text), "mended_text": plain_text(found.text)})
                best, shown, problems = (0, build), build, []
            else:
                attempts.append({"n": n, "ok": not problems, "built": build is not None, "problems": [_shorter(p, 400) for p in problems[:8]],
                                 "advice": advice[:8], "parts": len(spec["parts"]) if spec else 0})
            if said_as:
                attempts[-1]["asked_as"] = said_as
            yield {"type": "attempt", **attempts[-1]}
            if not problems:
                out = result(True)
                _keep(request, out)
                yield {"type": "result", "data": out}
                return
            tried.append((text, problems, advice))
    except TimeoutError:
        stopped = f"its time limit of {MAX_SECONDS:.0f} seconds"
    except TooLong:          # its answer, and what FORGE said of it, left no room for another try
        stopped = "the length of text the model can read"
    except Down as e:
        if best:
            yield {"type": "result", "data": result(True)}
            return
        log.warning("FORGE's own model did not answer: %s", e)
        _note(url or "", False)
        yield {"type": "error", "errors": [], "message": "FORGE's own model is not answering right now. The rest of FORGE works as usual: "
                                                         "open an example below, or use a bigger model with your own key."}
        return
    if best:            # it passes FORGE's checks; the page shows which numbers differ
        refused = None
    out = result(best is not None)
    if refused or best and best[0] < 100:      # another kind of thing than asked: the next visitor asks the model again
        _keep(request, out)
    yield {"type": "result", "data": out}


def build_seconds() -> float:
    """The time limit of one build for the model. A shade over an ordinary build's, which makes it a "long" job to the worker
    pool: every visitor's own build that waits for a worker goes first (worker.py)."""
    return TIMEOUT_S + 1
