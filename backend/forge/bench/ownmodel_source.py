"""FORGE's own model as a candidate for ownmodel_exam: it is asked exactly what the site asks it (systems/own.py).

    python -m forge.bench.ownmodel_exam run EXAM --out DIR --source-func forge.bench.ownmodel_source:source \
        --convert forge.bench.ownmodel_source:convert

FORGE_OWN_MODEL_URL is a llama-server (or anything that answers POST /completion the way it does). No grammar is sent: the score is
the model's own."""
from __future__ import annotations

import asyncio
import os

import httpx

from ..systems import mend, own, shorthand
from .ownmodel_exam import Answer


def split_feedback(text: str) -> tuple[list[str], list[str]]:
    """The exam's feedback back into (problems, advice), which own.py words for a small model."""
    problems: list[str] = []
    advice: list[str] = []
    into = problems
    for line in text.split("\n"):
        if line.startswith("What would fix it"):
            into = advice
        elif line.startswith("- "):
            into.append(line[2:])
    return problems, advice


def next_try(request: str, history: list[dict]) -> tuple[list[dict[str, str]], float]:
    """What the site asks next, and at which temperature, after the proposals of `history`."""
    msgs, warmth, _ = own.next_try(request, [(h["answer"], *split_feedback(h["feedback"] or "")) for h in history])
    return msgs, warmth


def prompt(request: str, history: list[dict]) -> str:
    return own.prompt(next_try(request, history)[0])


def source(request: str, history: list[dict]) -> str:
    msgs, warmth = next_try(request, history)
    r = httpx.post(os.environ["FORGE_OWN_MODEL_URL"].rstrip("/") + "/completion", timeout=600, json={
        "prompt": own.prompt(msgs), "n_predict": own.REPLY_TOKENS, "temperature": warmth, "top_p": 0.95, "stream": False,
        "stop": ["<|im_end|>", "<|im_start|>"]})
    r.raise_for_status()
    return r.json()["content"]


def convert(text: str) -> Answer:
    try:
        spec = shorthand.read(text)
    except shorthand.ShorthandError as e:
        return Answer("invalid", error=str(e))
    return Answer("decline", reason=str(spec["cannot"])) if "cannot" in spec else Answer("spec", spec=spec)


# ---------------------------------------------------------- the fair "before": the untrained model with the manual in front of it
def _manual() -> str:
    """The shorthand's own description (shorthand.py) and the five right lessons of the story page, as text."""
    import json
    from pathlib import Path

    pairs = json.loads((Path(__file__).resolve().parents[3] / "docs/evidence/ownmodel/story_pairs.json").read_text())["pairs"]
    right = [f"Request: {p['request']}\nAnswer:\n{p['shorthand']}" for p in pairs if p["seed"] not in (1109, 1020)]     # the two FORGE threw out
    return "\n\n".join([shorthand.__doc__ or "", "If a part can't be made with these, answer one line: cannot, and the reason.", "Examples:", *right])


def source_shown(request: str, history: list[dict]) -> str:
    """As `source`, with the manual and the examples before the request. For a model that was never taught the shorthand."""
    msgs, warmth = next_try(request, history)
    msgs[0] = {"role": "system", "content": own.clean(own.SYSTEM) + "\n\n" + _manual()}
    r = httpx.post(os.environ["FORGE_OWN_MODEL_URL"].rstrip("/") + "/completion", timeout=600, json={
        "prompt": own.prompt(msgs), "n_predict": own.REPLY_TOKENS, "temperature": warmth, "top_p": 0.95, "stream": False,
        "cache_prompt": True, "stop": ["<|im_end|>", "<|im_start|>"]})
    r.raise_for_status()
    return r.json()["content"]


def mender(text: str, problems: list[str], request: str) -> tuple[str, list[str]] | None:
    """FORGE's ordinary code that corrects small slips (systems/mend.py), as the site uses it after a failed proposal: (the corrected
    text, what was changed) when the corrected text reads, builds, fails no check and has the numbers of the request; else None.
    Use it with `--mend forge.bench.ownmodel_source:mender`."""
    from .ownmodel_exam import attempt, differences

    async def judge(candidate: str) -> list[str]:
        ans, built, found, _ = attempt(candidate, convert)
        if ans.kind != "spec":
            return found or [ans.error or "not a machine"]
        return found if built is None or found else differences(ans.spec, request)

    bad = mend.read_problems(text)
    found = asyncio.run(mend.search(text, [] if bad == ["cannot"] else bad or problems, request, judge))
    return (found.text, list(found.says)) if found else None
