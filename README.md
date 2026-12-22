# FORGE: an engineering design studio

> Say how a machine should change. FORGE rebuilds it as real CAD, checks it, runs it to see what hits, and guides you through building it.

> **About this copy.** This repository is a public copy of the author's development repository, made on 2026-12-22, so it doesn't carry that history; commit numbers of that history are marked as omitted. Internal working notes and 3 files over 5 MB (`docs/demo/forge-demo.mp4`, `docs/evidence/generative/bracket_part.stl`, `docs/evidence/generative/bracket_part_stress.stl`; available on request) were left out; [`NOTICE.md`](NOTICE.md) covers third-party licences and binary distribution.

![An arm stopped on a screw head, with a tested fix](docs/screenshots/own-model/02-run-it-collision-and-fix.png)

An AI model, Google Gemini, designed this robot arm, and it passed FORGE's checks. Then FORGE ran the machine, and the arm hit its own screw after 9.5°.
FORGE showed where they hit, tested a fix and offered it as one click. The checks, the motion and the fix are ordinary engineering code,
and so is everything FORGE does with a machine: it builds it as solid CAD parts with its screws and holes, checks it, runs it and makes simple changes to it.

Live site, no key and no sign-in: https://34-46-139-213.sslip.io. Video: https://www.youtube.com/watch?v=RFLw3aKymlI.

FORGE's own AI model, a 0.8-billion-parameter model trained for FORGE on one gaming laptop, took a sealed exam written before training.
It got 27 of 48 machines fully right and declined 12 of 12 impossible requests. The bar, fixed before any result, was 29 of 48, so the
model missed it and is not released: the site doesn't use it, and its file is not published. How it was trained and every score are
below.

## What you can do

**Watch it work, 1 minute** on the front page walks through all of this on the real page.

Start from an example: the two-wheel robot base, the gear reduction or the gripper. Then:

| | |
|---|---|
| **Run it** turns the machine and looks for parts that hit each other. The arm above had passed its other checks and then met its own screw after 9.5°. FORGE tries changes of one value, tests each in full, and offers up to three that clear it. | **Change it** takes a sentence such as "make the wheels 100 mm". The other wheel, both skids and two screws follow, each with its old and new value. A change that makes parts overlap is refused, with the reason. ![The wheels changed by a sentence, with what else changed](docs/screenshots/own-model/03-change-it.png) |

**Build it** is a step-by-step 3D guide for a phone at the bench. It lays out the parts, shows each one going on, and works out whether a
straight hex key reaches each screw. If one can't, it says so.

**See it on your table** shows a code for your phone. The phone then stands the whole machine on your table in AR, at its real size and
running: the robot base drives, the gears turn at their ratio, the gripper closes. iPhone and iPad use Apple's Quick Look, Android uses
Scene Viewer (tried on an iPhone, not yet on an Android phone).

<img src="docs/screenshots/own-model/04-build-it-phone.png" width="260" alt="A step of the guide on a phone: the last screws of the gripper, and a hex key that reaches them straight">

**Drive it** writes the Arduino program that runs the machine's stepper motors, with a wiring table and the numbers from that machine: steps
for one turn, gear ratio, millimetres for a step. FORGE's tests compile such programs, count the motor pulses and compare them with the
machine's motion. **Play it** shows the program on the 3D machine: a
robot base drives across the floor, with the line of code that runs and the steps of each motor. It has not been run on real electronics,
and the page says so.

**Build package** downloads one zip: STEP files, print files, dimensioned drawings, a parts list with the source of each bought part, the
steps and the check report.

**Colours.** "Make the wheels green and the deck black" is answered at once, because nothing has to be built again.

**A picture with every link.** A shared machine's link shows the machine itself, its size and its checks, with any warning in plain sight.
**Save a picture** keeps what is on the screen as a poster.

**How it works** walks through a machine step by step, with the reason each part has the size it has.

**AI agents can use all of it** through 21 tools (MCP), with no key. In Claude Code:

```bash
claude mcp add --transport http forge https://34-46-139-213.sslip.io/api/mcp
```

In a recorded run, Gemini's first bracket was 2 mm thick and FORGE measured it as too weak. Gemini asked FORGE to size it, got 3.8 mm, and
that one met every requirement.

Two pages show the work of FORGE's own model, which is not on the site. `/made` is a wall of machines it designed in practice, each under
the sentence that asked for it. `/how-it-learned` shows real lessons in 3D, with FORGE's verdict on each, and every score with the bar it
missed.

One part, such as "a phone stand", "a hook" or "a box with a lid", is made by FORGE's own rules, without AI: **Or make one part** on the
front page.

Single parts are under **Parts**: 17 part types, stress analysis, shape optimisation and drawings. A shelf bracket from it was 3D-printed
and held 13 lb. [`docs/REFERENCE.md`](docs/REFERENCE.md) covers all of it.

## What is AI and what is not

FORGE's own model is AI, and it is not on the site. When a model is connected, it reads the request and writes a short text such as this:

```
from robot_base
wheel_l: diameter=96
duty payload_kg=1.8
```

Everything after that is ordinary code: the reader of that text, the CAD builder, the checks, the comparison with the request, the motion
and the search for a fix, the build guide and the package. Simple changes ("wheel 80 mm") are read by ordinary code too, and the page says
so. Text from the model is never run as a program.

With your own key (Gemini, Groq or OpenRouter) a larger model can propose machines instead. That is optional.

## Run it yourself

You need Python 3.12 or newer and Node 20 or newer. Use two terminals, both starting in the repository's folder.

```bash
git clone https://github.com/fink827/forge-slayhacks && cd forge-slayhacks
```

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh                    # http://127.0.0.1:8000, ready when /api/health answers
```

```bash
cd frontend
npm install
npm run dev                 # http://localhost:3000
```

The first start of the backend can take two minutes or more. Without the model you have the example machines, Run it, Change it for simple
sentences, Build it, the package and all the single parts. The box "Describe a machine" appears once a model answers.

### With a model

FORGE's own model missed its bar and is not published. The code that asks a model is here: it talks to a
[llama.cpp](https://github.com/ggml-org/llama.cpp) server at the address in `FORGE_OWN_MODEL_URL`. To see the pages that use a model,
`python3 backend/scripts/llama_stand_in.py --port 8198` gives answers written by hand, and says so. Then start the backend with its address:

```bash
cd backend
FORGE_OWN_MODEL_URL=http://127.0.0.1:8198 FORGE_OWN_MODEL_NAME="stand-in, not a model" ./run.sh
```

### With Docker

```bash
docker compose up --build   # http://localhost:3000, without the model
```

This needs Docker Compose 2.24 or newer. On an ARM computer, such as a Mac with an M chip, the Docker version has no stress analysis; the
two-terminal way above has it.

A server with HTTPS is in [`docs/DEPLOY_VM.md`](docs/DEPLOY_VM.md), and serving a model in
[`docs/OWN_MODEL_SERVING.md`](docs/OWN_MODEL_SERVING.md).

## How the model was trained

1. Ordinary code writes a request and a machine that answers it.
2. FORGE builds the machine. The pair is kept only if it builds, no check fails, and every number in the request is found on the result.
   In a sample of 320, 304 were kept.
3. Some lessons also show a wrong first answer and FORGE's reasons, so the model learns to correct itself.
4. Qwen3.5 0.8B, an open model, is trained on those lessons on a laptop with an RTX 5070 Ti (12 GB).
5. A practice exam shows what to train next. The sealed exam was taken once, at the end.

| | Practice: designs | Practice: declined | Sealed: designs | Sealed: declined |
|---|---|---|---|---|
| Copy the nearest example (ordinary code) | 8 of 32 | 0 of 8 | 9 of 48 | 3 of 12 |
| The model before training, with the shorthand's manual and five worked examples in front of it | 1 of 32 | 2 of 8 | 2 of 48 | 8 of 12 |
| Round 1, 11,398 lessons | 16 of 32 | 8 of 8 | | |
| Round 2 | 22 of 32 | 8 of 8 | | |
| Round 3 | 21 of 32 | 6 of 8 | | |
| Round 4 | 24 of 32 | 5 of 8 | | |
| Round 5 | 24 of 32 | 8 of 8 | | |
| Round 6, the final model | 25 of 32 | 8 of 8 | 27 of 48 | 12 of 12 |

The bar for releasing the model was fixed before any result: at least 29 of 48 designs and 10 of 12 declines on the sealed exam, at least
20 points better on designs than before training, better than the copy rule, and a typical answer in under 60 seconds on the server.
Round 6 missed on designs, 27 of 48, so the model is not released: the site doesn't use it, and its file is not published. It met the
declines (12 of 12), the gain (52 points) and the copy rule (27 against 9). The sealed exam was run once for each of its three lines, on Dec 21, 2026, on a
development Mac. The models had up to three proposals, with FORGE's reasons in between, and the mender, the code that corrects small slips
in a model's text, was off. The copy rule gives one answer.

![Machines the model designed in practice, running, each beside the sentence that asked for it](docs/screenshots/own-model/wall-loop.gif)

A design counts only if everything the request states is measured on the result. The sealed exam was written by a separate AI agent that
had not seen the training data, and its fingerprint was committed before training. The commands, settings and scripts to repeat all this
are in [`docs/evidence/ownmodel/TRAINING.md`](docs/evidence/ownmodel/TRAINING.md).

## Architecture

```
 Browser: Next.js, React Three Fiber
    │  /api/*
    ▼
 FastAPI ──► a model, if one is connected (llama.cpp, no internet) ──► a few lines of text
    │   ▲                                                                    │
    │   └── up to 3 proposals: FORGE's reasons go back ◄──┐                  ▼
    │                                                     │        strict reader (shorthand.py)
    ▼                                                     │                  │
 SQLite: saved machines                                   │                  ▼
                              CAD workers: CadQuery / OpenCascade solids, screws and holes
                                 ├─ checks: overlaps, mates, loads, screws, shafts, bearings
                                 ├─ asked against measured (asked.py)
                                 ├─ motion and the search for a fix (motion.py, motion_fix.py)
                                 ├─ build guide and hex-key reach (guide.py, way.py)
                                 └─ build package: STEP, STL, drawings, parts list, report
```

The machine code is in `backend/forge/systems/`, the lesson generator in `backend/forge/ownmodel/`, the exam's grader in
`backend/forge/bench/`, and the pages in `frontend/src/`.

## Limits

- Only three things FORGE designed have been 3D-printed: a shelf bracket, a phone stand and a box with a lid. Only the bracket was load-tested,
  once, with 13 lb (5.9 kg). It was printed in PLA; FORGE's strength calculation was for PETG, and one test doesn't prove the safety factor. No machine has been built. Results are calculations and CAD measurements. Don't rely on them where a failure could
  hurt someone.
- FORGE's own model is not on the site: it missed its bar. It is small and can be wrong; on the sealed exam it got 21 of 48 machines
  wrong. It knows the parts FORGE has (plates, brackets, blocks, wheels, spur gears, shafts, bearings, screws and NEMA 17 motors) and only
  English.
- "Asked against measured" doesn't catch everything. On 123 numbers of earlier test requests it confirmed 71 and marked 52 "not compared".
  It missed all three numbers known to be wrong ([evidence](docs/evidence/systems/ASKED.md)).
- Run it looks at 24 positions, so a brief contact between two of them can be missed. Build it checks a straight key, and not your hand,
  the key's handle or cables.
- All three example machines warn that a printed bore on a motor's flat is weak at twice the motor's holding torque. A real build wants a
  metal or clamping hub there.
- Fatigue, vibration, wear, wiring and print tolerances are not checked.

## Tests

15,234 backend tests and 414 browser tests. Every test that failed in the last runs passed when it was run again, four of them on a second computer: [`docs/evidence/release-slayhacks-runs-2026-12-21.md`](docs/evidence/release-slayhacks-runs-2026-12-21.md).

```bash
cd backend && .venv/bin/python -m pytest -q
cd frontend && npx playwright install chromium && npm run test:e2e
```

## Who made it, and with what

FORGE is one student's idea, started on Nov 7, 2026 and directed by that student, who also printed and load-tested its parts.
Claude Code (Anthropic) wrote most of the code, the training code included. OpenAI Codex wrote reviews, plans, some tests and first drafts
of a few features. Neither is part of the app. The dates are in [`docs/HISTORY.md`](docs/HISTORY.md).
FORGE is entered in several student hackathons in December 2026.

## Licence

FORGE's own code is under the [MIT licence](LICENSE). Qwen3.5 0.8B is under Apache 2.0; the version trained here is not distributed. The libraries
keep their own licences, notably gmsh (GPL-2.0-or-later), which Docker images and desktop builds include. All of them are in
[`NOTICE.md`](NOTICE.md).
