# Serving FORGE's own small model

The front page and `/systems` can offer a box, "Describe a machine", that needs no key: a small open model trained for FORGE proposes the
machine, and FORGE builds and checks it. The model runs on the same server as the site, in llama.cpp's `llama-server`.

The model is AI. Reading its text (`backend/forge/systems/shorthand.py`), building and checking are ordinary code.

The model trained for FORGE missed the bar of its sealed exam ([`evidence/ownmodel/TRAINING.md`](evidence/ownmodel/TRAINING.md)), so it is
not released and the site runs without it. This page says how a model is served when there is one.

| Piece | Where |
| --- | --- |
| The text the model is given, the loop, the line, the limits | `backend/forge/systems/own.py` |
| The routes `GET` and `POST /api/systems/own` | `backend/forge/routes/systems.py` |
| The box, and `OWN_MODEL_MEASURED`, the one place for a success rate | `frontend/src/components/systems/OwnModelBox.tsx` |
| The container | `docker-compose.own-model.yml` |
| The scripted stand-in (not a model) | `backend/scripts/llama_stand_in.py` |

**State on 2026-12-20.** Nothing here has run on the server. The prompt text, the grammar, the stream and cancelling were
tried on the development Mac against llama-server build 12774 with an unrelated model, and the pages have since run there with
the model of training round 1. How the model was trained: [`evidence/ownmodel/TRAINING.md`](evidence/ownmodel/TRAINING.md). Docker is not installed there,
so the compose file has only been read by a test, never started.

## Switch it on

Only after the model has passed its exam, and only with the owner's go-ahead for the release.

1. Put the GGUF file on the server in `~/forge/models/` (git ignores that folder). Compare its checksum with the one
   written down when it was made: `sha256sum ~/forge/models/<file>.gguf`. The container runs without root's extra rights,
   so the file must be readable for everyone: `chmod 644`.
2. The image is pinned to `server-b12808` and its fingerprint. FORGE was tried against b12774, which has no image; this is the next
   number that has one (looked up on 2026-12-20). Run all four examples in step 5 on it. Another build goes in `.env` as `FORGE_LLAMA_TAG`.
3. In `~/forge/.env`:

   ```bash
   FORGE_OWN_MODEL_FILE=<file>.gguf
   FORGE_OWN_MODEL_NAME=<what the page calls it, for example Qwen3.5 0.8B, trained for FORGE>
   ```
4. Start it. This restarts the backend once, because its settings change:

   ```bash
   cd ~/forge && docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.own-model.yml up -d --build
   ```
5. Check it: `docker ps` shows `forge-own-model` as healthy, and `curl https://<host>/api/systems/own` answers
   `"available":true`. Open `/systems`, New, and run one of the four examples.
6. Measure that the site is not slower (below). If it is, switch the model off.

From then on every deploy needs the third `-f`, or the model is left out.

## Speed on 2 CPU threads (measured 2026-12-20)

Mac with 8 cores under a load of 25 to 30, llama-server build 12774, `--threads 2`, no graphics card, the site's own prompt and grammar,
temperature 0, model `r3`. Variants ran interleaved on the same requests; medians. The Mac was shared, so compare rows within a table only.

| Variant (Q8_0 unless noted) | Requests | Median seconds | Tokens/s | Drafts accepted | Same answer as base |
| --- | --- | --- | --- | --- | --- |
| base (grammar on) | 12 | 9.55 | 29.2 | | |
| grammar off | 12 | 9.55 | 30.6 | | 12 of 12 |
| `ngram-mod` (defaults) | 12 | 10.82 | 30.5 | 315 of 640 | 12 of 12 |
| `ngram-map-k` (defaults) | 12 | 9.48 | 31.1 | 25 of 72 | 12 of 12 |
| `ngram-cache` with a static table of 1000 training answers | 12 | 12.55 | 17.9 | 1689 of 4907 | 12 of 12 |

| Second run, other requests | Requests | Median seconds | Tokens/s | Drafts accepted | Same answer as base |
| --- | --- | --- | --- | --- | --- |
| base | 10 | 12.16 | 22.1 | | |
| flash attention off | 10 | 12.48 | 21.6 | | 10 of 10 |
| Q4_K_M | 10 | 15.76 | 17.1 | | 7 of 10 |
| `ngram-mod` n-match 6, n 3 to 12 | 10 | 14.53 | 18.7 | 242 of 1188 | 10 of 10 |
| `ngram-map-k` n 4, m 8 | 10 | 13.74 | 20.3 | 147 of 681 | 10 of 10 |
| `ngram-cache` static, up to 8 drafted | 10 | 19.77 | 14.7 | 1324 of 4072 | 10 of 10 |

What it says:

- Speculation without a second model never won. Many drafts are right (about half with `ngram-mod`, a quarter with the static table), but on two threads
  checking several tokens in one step costs about as much as writing them one by one, so the seconds do not fall. Answers were identical in
  every case (22 of 22 requests per variant, a smaller number than the 100 asked for: the queue for the shared Mac took most of the time).
- The grammar costs nothing measurable. Flash attention on or off makes no difference. Q4_K_M was slower here (this Mac) and changed 3 answers in 10:
  do not use it.
- Reading the request takes about 1.3 s of the 9 to 12 s; the fixed start of the prompt is 25 tokens, so keeping it in the cache saves nothing.
- The switch is `FORGE_OWN_SPEC` in `.env` (default `none`, the measured winner). Try `FORGE_OWN_SPEC=ngram-mod` on the real server before relying on
  any of this: an x86 server may behave differently from this Mac. These runs cover b12774, the image is b12808.

Not built, only proposed: `own.run` waits for the whole text before `shorthand.read` and the build. Reading finished lines while the rest is written
would save at most the build time of the first parts, but parts link to each other's dimensions (`motor.flange`), so a part can only be built once
the lines it names are in. That needs a dependency-ordered pre-build into the worker cache and is not simple enough to do safely here.

## Where the seconds of one answer go (measured 2026-12-21)

`backend/scripts/own_speed.py` asks the real server code ten everyday sentences, one at a time, with `r6b` (Q8_0), llama-server `--threads 2`, and
splits each answer into reading the request, writing the machine, building and checking it, and the comparison with what was asked. It starts
a fresh server for every pass, so nothing is kept from an earlier one. Set `FORGE_LOG_JOBS=1` to log each CAD job's wait and run time; the
model's own read and write times are logged on every request (`own model: read ... wrote ...`).

- Typical answer: one try. Writing takes about 2 to 30 s (14 to 40 tokens per second, 44 to 513 tokens), building and checking about 1 to 40 s.
  Asking the same thing again costs nothing: a request seen before is answered from memory. The queue was empty (one visitor).
- The comparison with the request is about 0.01 s: its answer is already made while the machine is built.
- Reading the request takes 0.4 to 1.2 s. The prompt cache cannot help: the fixed start of the prompt is 25 tokens, and a retry's prompt must stay as
  trained.
- **Building and checking was the largest part on the Mac, and is now half. On the server's operating system the gain is small.** cadquery
  lists a shape's faces and edges by looping over an OpenCascade map in Python; a build asks thousands of times. `forge/occ_speed.py` asks
  the map for its entries by number instead: the same entries in the same order (a test compares both on real parts).
  - On a Mac (Apple silicon, Python 3.14.3) the loop takes about 0.3 ms per entry, the listing of faces about 200 times faster (116 ms against 0.58 ms for 34 shapes), and the build
    seconds over the ten sentences, three passes each, went from 533 to 263. The two profiles that were read before and after: the
    gripper's build 23 s to 14 s, the two-wheel robot's 20 s to 7.5 s.
  - On Linux (x86-64, WSL Ubuntu, Intel Core Ultra 9 285H, Python 3.14.4, the same cadquery 2.8.0 and cadquery-ocp 7.9.3.1.1) the loop is
    cheap already: the listing is 12 times faster for faces and 5 times for edges (best of 30, 34 shapes), but it was 0.2 to 0.3 % of an
    unpatched build. Whole builds, best of 3 or 4, alternating with and without the change: robot base 2.52 s to 2.41 s, gear reduction
    3.52 s to 3.38 s, motor stand 0.73 s to 0.71 s, gripper 6.76 s to 6.63 s (first pass only). That is 2 to 5 % shorter.
  - The site's server is Linux, so the small figure is the one to expect there; it does not answer twice as fast. Its Python is 3.12 (the
    Dockerfile); that was not measured, and neither was the real server.
- Nothing the model writes changes (the same number of tokens in every pass before and after), and neither does the retry count.
- Tried, no gain: `ngram-mod` and `ngram-map-k` (1 token in about 2 right, but on 2 threads the seconds do not fall: medians 11.1 and 12.1 s against 12.6 s,
  two passes of six sentences), the compose file's one thread (writing 24 tokens per second against 28 on two), Q4_K_M (median 15.2 s against 13.6 s;
  the same token count on all ten sentences; not switched, the answers are not proven the same).

## Switch it off

One command. The site keeps running and nothing is restarted; within about ten seconds the box is no longer offered:

```bash
docker stop forge-own-model
```

It stays off after a reboot. `docker start forge-own-model` brings it back. To take it out for good, deploy without
`-f docker-compose.own-model.yml` and add `--remove-orphans`.

## The second use: changing the machine on screen

The line "Change it" under the 3D view of `/systems` is always there, with the model or without it.

- `backend/forge/systems/plain_edit.py` is ordinary code and reads the simple sentences ("wheel 80 mm", "make the deck 10 mm longer").
  It accounts for every word or it does not read the sentence at all. Such a change needs no model and no place in the line.
- Everything else goes to the model, if `FORGE_OWN_MODEL_URL` is set: up to three proposals, each one built and checked, with FORGE's reasons
  in between. These runs share the line, the limits and the cancelling above with "Describe a machine". Without the model the visitor is told
  which words the code could not place.
- `POST /api/systems/say` streams both (`backend/forge/routes/systems_say.py`). What changed, before and after, is worked out by code from the two
  machines (`own_change.rows`), never by the model. A change whose parts don't fit is refused whole; the machine stays as it was.
- The model has to be trained for this too: its instructions are in `own_edit.py`, and they differ from the first use's.

## What keeps it out of the way

- The container has the lowest CPU weight there is (`cpu_shares: 2`; an ordinary container has 1024) and at most one of the two
  vCPUs. It gets what the others leave over.
- Its memory is limited (1.5 GB), and the kernel ends it before anything else when memory runs out. With the backend's
  6 GB limit the two can ask for 7.5 of the machine's 8 GB, so watch `docker stats` in the first hours. A 2B model needs
  about `FORGE_OWN_MEMORY=2560m`; then lower `FORGE_BACKEND_MEMORY` to `5g`.
- It is on a network of its own, without a port on the machine and without a way to the internet. Its files are read-only.
- FORGE asks one question at a time. Three more requests may wait; the next visitor is told that it is busy.
- A machine it proposes is built as a "long" job: every visitor's own build that waits for a worker goes first. One that
  is already being built is not interrupted, so a visitor can still wait for that one to end.
- A visitor who leaves stops their run: the connection closes and llama-server stops writing. A build that
  has already started is finished first; its result is thrown away.

| Setting | Default | What it is |
| --- | --- | --- |
| `FORGE_OWN_MODEL_URL` | unset: off | Address of llama-server. The compose file sets it |
| `FORGE_OWN_MODEL_NAME` | "a small model trained for FORGE" | The name on the page. Change it with the file |
| `FORGE_OWN_SECONDS` | 180 | Hard limit for one request, from its turn to its end |
| `FORGE_OWN_QUEUE` | 3 | Requests that may wait |
| `FORGE_RATE_OWN` | 6 | Requests a minute from one address |
| `FORGE_OWN_GRAMMAR` | 1 | 0: let the model write anything, not only shorthand lines. The reader is as strict either way |
| `FORGE_OWN_CPUS`, `FORGE_OWN_THREADS`, `FORGE_OWN_MEMORY` | 1.0, 1, 1536m | The container's share |

Answers to identical requests are kept in the backend's memory (the last 12). Restart the backend after changing the model
file without changing its name: `docker restart $(docker compose ps -q backend)`.

## Is the site slower with it?

Measure on the server itself, with nobody else on the site, and write the numbers down in `docs/evidence/`. Compare three
states, because an idle model and a writing one cost different things:

- **A**: the model stopped (`docker stop forge-own-model`)
- **B**: the model running, nobody asking
- **C**: the model running and busy the whole time

For C, keep it busy from a second terminal. Each request has another number in it, so that no kept answer is used:

```bash
for i in $(seq 1 40); do curl -sN -m 300 -H 'Content-Type: application/json' -H 'X-Forge-Client: own-model-timing-0001' \
  -d "{\"request\":\"A two-wheel robot base with $((60 + i)) mm wheels\"}" https://<host>/api/systems/own | tail -c 300 >/dev/null; sleep 11; done
```

In each state, time what a visitor waits for, five times each, and compare the medians:

```bash
H='X-Forge-Client: own-model-timing-0002'
# a system that is not one of the kept examples
curl -s https://<host>/api/systems/examples | python3 -c 'import json,sys; s=json.load(sys.stdin)["examples"][0]["spec"]; s["name"]="timing"; print(json.dumps({"spec": s}))' > /tmp/robot.json
for i in 1 2 3 4 5; do curl -s -o /dev/null -w '%{time_total}\n' -H "$H" -H 'Content-Type: application/json' -d @/tmp/robot.json https://<host>/api/systems/build; done
# one part, and the page itself
for i in 1 2 3 4 5; do curl -s -o /dev/null -w '%{time_total}\n' -H "$H" -H 'Content-Type: application/json' -d '{"spec":{"template":"bracket","params":{}}}' https://<host>/api/build; done
for i in 1 2 3 4 5; do curl -s -o /dev/null -w '%{time_total}\n' https://<host>/; done
```

Then run the steps of the demo by hand once in state C. `python3 backend/scripts/host_timing.py https://<host> --skip-high`
in states A and C covers the heaviest requests.

C includes the builds FORGE makes of the model's proposals, which share the two workers with visitors. That is part of the
cost, so it belongs in the number. The plan's condition is that the demo's steps stay as fast as they are now: if the
medians of C are above those of A by more than A's own five runs differ from each other, it is slower. Try
`FORGE_OWN_CPUS=0.5` once; if that does not settle it, leave it off.

Also note how long an answer takes from the click to the machine. The plan asks for under 60 s.

## On your own computer

With a real model file (llama.cpp from Homebrew, the same options as the container):

```bash
llama-server --model <file>.gguf --host 127.0.0.1 --port 8198 --ctx-size 4096 --parallel 1 --predict 1024 --threads 2 --cache-ram 0 --no-webui --offline
cd backend && FORGE_OWN_MODEL_URL=http://127.0.0.1:8198 FORGE_OWN_MODEL_NAME="<name>" bash run.sh
cd frontend && npm run dev
```

Without one, start the stand-in instead of the first line. Its answers are written by hand, and the name says so:

```bash
python3 backend/scripts/llama_stand_in.py --port 8198
FORGE_OWN_MODEL_NAME="stand-in, not a model"
```

Tests: `pytest tests/test_systems_own.py`, and in `frontend/`
`FORGE_E2E_WEB_PORT=3098 FORGE_E2E_API_PORT=8098 FORGE_E2E_OWN_PORT=8198 npx playwright test own-model`.

## What training must use

The text is part of the model: a model trained on other words than it is asked with gets worse. `own.training_row(request,
shorthand)` makes a row, `own.prompt(messages)` the exact text, and a test holds it to the letter. For a first proposal:

```text
<|im_start|>system
You design machines for FORGE. Answer in FORGE shorthand only.<|im_end|>
<|im_start|>user
{own.clean(request)}<|im_end|>
<|im_start|>assistant
<think>

</think>

{shorthand}<|im_end|>
```

This is what Qwen3.5's own template writes with `enable_thinking=False` (compared on 2026-12-19, for both kinds of row).
For a repair, the messages go on with the failed proposal as the assistant's turn, without the `<think>` lines, and FORGE's
reply as the user's: `own.messages(request, (failed_text, problems, advice))`.
