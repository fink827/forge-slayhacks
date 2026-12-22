# A language model as the design engineer, measured

A model gets a written design brief and FORGE's 14 MCP tools. It designs the part and saves it.
Then FORGE's deterministic checker (`check_requirements`: mass, size, fine-mesh FEA safety
factor and deflection, FORGE's own checks, parameters) grades the **saved design** against the
brief's requirements, independently of anything the model said. The model is the only AI here;
the CAD kernel, the measurements, the FEA and the grader are engineering code.

- Briefs: `backend/scripts/agent_briefs/dev.json` (10, for development) and `test.json` (30,
  held out). Both were committed (`[revision omitted]`, 2026-12-04) before any model ran, each with a
  witness design showing it can be met (`agent_briefs/witness/`, `agent_brief_witness.py`).
- Harness: `backend/scripts/agent_bench.py` (`backend/forge/bench/`). Temperature 0, caps per run: 30 turns, 40 tool calls, 300,000 tokens, 20 minutes.
- The prompt was written before the first run and has not been changed since; nothing was tuned
  on either set.
- The tables below are copied from the generated pages; those pages, `results.json` and the
  transcripts are the source.

## Results (2026-12-05)

| Model | Where it ran | Development set | Held-out set | Generated page |
|---|---|---|---|---|
| `gemini-3.5-flash-lite` | Google's free tier | 9 of 10 | **51 of 55 runs**: 29 of 30 on attempt 1, 22 of 25 on attempt 2. After one tool fix (below): 28 of 30, or 27 after [the recheck of 2026-12-11](test/recheck-2026-12-11.md) | [dev](dev/README.md), [test](test/README.md) |
| `gemini-4-hydrogen` | Google's free tier | 1 of 1 run | not run | [dev](dev/README.md) |
| `qwen2.5-7b-instruct` (Q4_K_M) | `llama-server` on the developer's M1 laptop | 0 of 2 finished | 0 of 4 finished | [dev](dev/README.md), [test](test/README.md) |

On the held-out set `gemini-3.5-flash-lite` took a median of 7 turns, 54,905 tokens and 32.4 s
per run, and 462 of the 463 numbers with units in its final answers were found in FORGE's tool
results or the brief (the other, "29.42 N", was the model's own conversion of 3 kg, which is
right but came from no tool).

## One run, readable

[`run-view/`](run-view/) has two runs of the same held-out brief (a PETG shelf bracket for 12 kg)
as pages: [attempt 1](run-view/t01-bracket-12kg__a1.html), which passed (nine tool calls, one
refused, the wall sized by FEA from 2 to 3.8 mm), and [attempt 2](run-view/t01-bracket-12kg__a2.html),
which saved nothing (the model sent its design back with a field name the tools refused then, and
repeated the call until the token cap). `backend/scripts/agent_run_view.py <transcript.json>`
makes such a page from any transcript; it only copies or shortens what the transcript and its
grade hold (`backend/tests/test_agent_run_view.py`). `docs/screenshots/34-ai-design-run.png` is a
picture of the first page.

## What happened that the tables don't show

- **Why `gemini-4-hydrogen` has one run.** That free key allows it 20 requests a day. It passed
  the first development brief (12 turns), and the daily limit ended the second brief mid-run
  (kept as an incomplete transcript, not graded). The full runs therefore used
  `gemini-3.5-flash-lite`, whose free limit was enough.
- **A harness bug found by the first real run, and a deleted transcript.** The first run against
  Gemini failed with HTTP 400 on its second request: Gemini's thinking models need each tool
  call's `extra_content` (a "thought signature") sent back, and the harness dropped it. Fixed in
  `[revision omitted]` with a test. That one broken transcript (no design decision of the model in it) was
  deleted and the brief re-run. It is the only transcript ever removed from this folder.
- **Attempt 2 and what it found.** After attempt 1 (29 of 30), one brief was re-run to prepare a
  video shot and failed, so every held-out brief was run a second time to measure the spread.
  Google's free daily quota ended that run after 25 briefs (the 26th is kept as an interrupted
  transcript, not graded): 22 passed. Two that had passed did not save a design (t01, t05): the
  model rewrote the design by hand with `part_type` where a spec has `template`, every tool
  answered "Say which part type to build", and the model kept trying until a cap or its own
  final answer. The third was t17 again. So the same model, prompt and temperature gave 97 %
  and 88 %; the honest summary is 51 of 55. FORGE's tools were then changed to accept
  `part_type` inside a spec and to say what is missing when neither name is there (with a
  test); the 55 runs above were all made **before** that change.
- **Re-run after that fix (2026-12-06).** All 30 held-out briefs were run once more on the same
  model, prompt and temperature against the fixed tools, under the label
  `gemini-3.5-flash-lite@generativelanguage.googleapis.com+after-revision-omitted`: **28 of 30 passed.**
  No run ended without a saved design, which is what the fix was for; one attempt per brief cannot
  show that this failure is gone. The two failures are both a graded parameter left at its
  default: t17 again (below), and t18, which had passed twice before (the brief asks for two set
  screws; the model saved one and said the design met the brief). So the score did not go up:
  29, 22 of 25 and 28 are the same model varying from run to run. The fix was made after seeing
  held-out runs, so this run is reported beside the 51 of 55 and not in place of it.
- **The held-out failure in both attempts (t17).** The brief asks for a square-flange bearing housing "with
  four M4 bolt holes" and requires the parameter `bolt_count` to equal 4. The model set the style
  to square and left `bolt_count` at 3. FORGE's square flange always has 4 holes and ignores that
  parameter, so the part has 4 holes while the graded parameter says 3. The requirement is
  arguably unfair; the brief was committed before the run, so it stays, and the run counts as
  failed.
- **The development-set failure (d05).** Asked for a sheet-metal U-channel, the model built it as
  a free-form "custom" part instead of FORGE's sheet-metal part type, so none of the sheet-metal
  requirements could be met: a real miss by the model.
- **The local model.** Qwen2.5-7B could call the tools but could not use their results: it
  passed an empty `spec` back, or repeated one failing call (for example `build_part`, then
  `size_for_load` with an empty spec, again and again) until the 20-minute or token cap ended the
  run. One run ended with an answer but no saved design. It never saved a design, so every
  finished run is graded "no design". Two more runs (d03, t05) were ended by the harness after
  the local server timed out on 7 requests in a row; they are kept as interrupted transcripts
  and not graded. We stopped there, after about 3 hours: 6 finished runs of 40. An earlier
  probe of the same model, made while the laptop was busy with a test suite and therefore
  unfairly slow, was set aside and is not in this folder.
- **Speed on the local model** was about 13 tokens a second on a quiet laptop, so the 20-minute
  cap allowed it 10 to 29 turns.

## What this does and does not show

It shows that a current small hosted model, with only FORGE's tools and a fixed prompt, can
carry a written engineering brief through to a part that verifiably meets it, and that a 7B
local model cannot. It does not show more than that: the 40 briefs were written by this
project and stay inside FORGE's part types; each was run at most twice, which is enough to see
that results vary from run to run but not to put a number on the spread; one model family did all the passing; and a free tier can change or go away.

## Run it yourself

```bash
cd backend
.venv/bin/python scripts/agent_bench.py run --set test --forge http://127.0.0.1:8000 \
  --base-url https://generativelanguage.googleapis.com/v1beta/openai --model gemini-3.5-flash-lite --key-env GEMINI_API_KEY
.venv/bin/python scripts/agent_bench.py grade --set test --forge http://127.0.0.1:8000
.venv/bin/python scripts/agent_bench.py evidence --set test
```

The key is read from `backend/.env` (git-ignored) or the environment and is never written to a
transcript, a log or this folder.
