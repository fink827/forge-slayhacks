# Deploying FORGE publicly (without spending your API credits)

FORGE has two services:

| Service | What it needs | Good hosts |
|---|---|---|
| **backend** (FastAPI + CadQuery/OpenCascade) | Docker, ≥ 1 GB RAM (OpenCascade is heavy), optionally a persistent disk for SQLite | Render (Docker web service), Fly.io, Railway, any VM |
| **frontend** (Next.js) | Node 20+, build-time env `FORGE_API_URL` | Vercel, Netlify, or the same host as the backend |

## Keep your key out of it

- **Don't** set `ANTHROPIC_API_KEY` on the hosted backend. Leave `backend/.env` empty or don't create it.
- `FORGE_ALLOW_BYOK=true` (the default) lets each visitor paste **their own** key in Settings.
  That key is sent only with that visitor's AI requests, and the server never writes it to disk, the
  database, or logs. In the visitor's browser it lives in the tab's memory, or in localStorage if they
  tick "remember". A visitor key goes to the provider they chose (Anthropic, or Gemini, Groq or
  OpenRouter). The server's own model is the owner's choice and is configured only through the process
  environment: `ANTHROPIC_API_KEY`, or `FORGE_LLM_BASE_URL` with `FORGE_LLM_API_KEY`; `GET /api/health`
  shows `llm.configured` and `llm.server_provider`. A public host should set neither.
- Visitors without a key get the offline rule-based parser. It covers every template and the
  demo phrases, and costs nothing.
- To record your demo video with Claude, run FORGE locally with your key in `backend/.env`, or
  paste your key into the hosted app's Settings without ticking "remember".
- Set a monthly spend limit on your key in the Anthropic Console anyway, as a backstop.

**Chosen (the author, 2026-11-12): Option B, one x86-64 VM, ≥ 2 vCPU and 4 GB. Step-by-step
runbook with HTTPS: [`DEPLOY_VM.md`](DEPLOY_VM.md).** Vercel caps a request it
proxies to an external backend (a `rewrites` destination, which is how the frontend reaches the
API) at **120 s** ([vercel.com/docs/limits](https://vercel.com/docs/limits), "Proxied request
timeout", checked 2026-11-12). A "Fast" generative run takes about 1½ min and a "High" one
3–5 min, streamed over one response; whether Vercel cuts a response that is already streaming
at 120 s is not stated and was not tested. On one VM the only proxy is Next.js itself
(`proxyTimeout` 600 s in `next.config.ts`) plus Caddy/nginx, which you configure.

CI is set to build both images and start them on x86-64 Linux on every push to `main` (the "Docker
images build and start" job; the release checks below were
also run on the development Mac and are recorded in `docs/evidence/`): the health check through the frontend proxy must report CAD, FEA
and generative design available and no server key, and a bracket must build.

## Option A — Render (backend) + Vercel (frontend)

Not recommended: Vercel's 120 s proxy limit (above) is shorter than a "High" generative run.

1. Push `forge/` to a GitHub repo. `.gitignore` already excludes `.env`, `.venv`,
   `node_modules` and `data/`.
2. **Render → New → Web Service → your repo**
   - Root directory `backend` (relative to this repository's root), runtime **Docker** (uses `backend/Dockerfile`).
   - Instance: at least the 1 GB plan; CAD builds are CPU-heavy.
   - Env vars: `FORGE_CORS_ORIGINS=https://<your-vercel-app>.vercel.app`.
     Optional: `FORGE_RATE_AI`, `FORGE_RATE_CAD`, `FORGE_CAD_WORKERS=1` on small instances. Generative
     runs have their own pool (`FORGE_LONG_WORKERS`, default 1: also the number of generative runs at a
     time), so the API uses `FORGE_CAD_WORKERS + FORGE_LONG_WORKERS` worker processes once a
     generative run has started. An idle, warmed worker uses about 125 MB on macOS (measured
     2026-11-12); a running FEA or generative job uses more (not measured yet: check on the host).
   - Persistent disk mounted at `/data` if you want projects to survive restarts. Free
     instances have no disk, so the database resets on every deploy or sleep.
   - Health check path: `/api/health`.
3. **Vercel → New Project → same repo**
   - Root directory `frontend`, framework Next.js.
   - Env var `FORGE_API_URL=https://<your-render-service>.onrender.com`. This is used at
     *build* time for the `/api/*` rewrite, so redeploy after changing it.
4. Open the Vercel URL, then go to Settings in the sidebar. It should say "Kernel ready ·
   offline parser" and show the optional key field.

## Option B — one VM with Docker Compose

```bash
git clone <repo> forge && cd forge
docker compose up -d --build       # http://127.0.0.1:3000 on this machine only (Docker Compose ≥ 2.24)
```

`backend/.env` is optional and should stay absent or empty for a key-less public deployment.
The backend image runs a smoke test during `docker build` (import the API, then build and mesh
a wheel), and on x86-64 fails if FEA or generative design can't load, so a missing system
library shows up as a build error. The CI "Docker images build and start" job builds and starts
them on x86-64 Linux (green on 2026-11-12; its first run found the missing
`libgomp1`). Still watch the first build's output on the host.

FEA needs gmsh and pyamg, which ship no Linux-arm64 wheels: on an arm64 host the install skips
them, and both the Strength tab and generative design are unavailable (the rest works). Use an x86-64
host, or `platform: linux/amd64` in compose, to keep both. FEA runs use up to 180 s of worker time
(twice the build limit, at least 180 s; normal quality takes 2–8 s on a laptop).

Put Caddy or nginx in front for HTTPS. Visitor keys must only ever travel over HTTPS. Behind
Caddy/nginx, requests pass two proxies (the reverse proxy, then Next.js), so set
`FORGE_TRUSTED_PROXIES: "2"` in `docker-compose.yml` to rate-limit by the real client IP.

## Abuse protection that is already built in

- Per-IP rate limits: `FORGE_RATE_AI` (default 20/min) for chat and key checks, and
  `FORGE_RATE_CAD` (default 120/min) for builds and exports.
- Each CAD job runs in a separate process with a hard timeout (`FORGE_CAD_TIMEOUT`: 45 s in the
  worker's code, 90 s in `docker-compose.prod.yml`; FEA gets twice that, at least 180 s, and the longer
  routes set their own limits).
  A job waits for a free worker before it starts (its limit starts then); when the wait is too
  long or too many are waiting it is refused with HTTP 503 and nothing runs (`FORGE_QUEUE`,
  `FORGE_QUEUE_WAIT`, `FORGE_LONG_QUEUE`, `FORGE_LONG_WAIT` in `backend/forge/worker.py`).
  With `FORGE_CAD_WORKERS=3` or more, one worker never takes a long job, so builds go on while somebody runs analyses.
  Parameters are bounded, and pattern counts are capped.
- Each browser gets an anonymous workspace ID, so visitors can't see each other's projects.
  `FORGE_MAX_PROJECTS` (200) caps the projects per workspace.
- Limitation: workspace IDs are not authentication. Anyone who copies another browser's ID
  could read that workspace. That's fine for a demo, but add real auth before storing anything
  sensitive.
- Client IP for rate limiting: `FORGE_TRUSTED_PROXIES` is the number of reverse proxies in
  front of the backend that **append** to `X-Forwarded-For`. The backend uses that many hops
  from the right, so client-supplied entries to the left are ignored. The base `docker-compose.yml`
  uses 1 (Next → backend on localhost); behind Caddy/nginx → Next → backend that is two hops, and
  `docker-compose.prod.yml` sets 2. Next.js itself only *sets* the header when it's missing,
  so never expose Next directly without a proxy if you rely on the limits. For Vercel →
  Render, the right value depends on the hops those platforms add. This wasn't verified
  here. Check `client_ip` by logging once, then set it (often 2).
- Limitation: rate-limit counts live in process memory, so they reset on restart and aren't
  shared across replicas. Put a CDN/WAF rate limit in front for anything bigger than a
  hackathon demo.

## What the 2026-11-10 features change for a deployment

Checked against the code merged into `main` on 2026-11-11:

- **One new Python dependency:** `scikit-image==0.26.0` in `backend/requirements.txt` (marching
  cubes for generative-design meshes). The Docker image installs `requirements.txt`, so it is
  picked up; verified by the CI "Docker images build and start" job (it checks
  `generative: true` in the image's health report; green on 2026-11-12).
- **One new page route:** `/s/[token]` (read-only share links), served by the frontend like any
  other page; the API it calls is `/api/share/<token>`, under the existing `/api` proxy.
- **Share links live in the SQLite database** (`db.shares`). On a host without a persistent
  disk the database, and with it every share link, every project and every stored FEA run,
  vanishes when the container is replaced or the filesystem is reset (a plain restart of the same
  container keeps its writable layer). Give the backend a persistent disk at `/data`
  (`FORGE_DB=/data/forge.db` in the image; the compose file already mounts a volume there) if
  links should survive.
- **No new required environment variables.** One optional one: `FORGE_GENERATIVE_TIMEOUT`
  (seconds, default 600) caps a generative-design run. Generative design streams its progress
  over one long HTTP response, so a proxy in front of the backend must not cut responses
  shorter than that.
- Real helical threads are capped at 52 turns per part, a limit timed on an Apple M1 against the
  default `FORGE_CAD_TIMEOUT` of 45 s (about 22 s at the limit). A slower host may need a
  longer `FORGE_CAD_TIMEOUT`.

## Verifying a deployment

```bash
curl https://<backend>/api/health
# {"status":"ok","cad":"ok", ..., "llm":{"configured":false,"byok":true,"mode":"byok"}}
```

`configured:false` confirms no server key is in use.
