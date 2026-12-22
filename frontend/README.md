# FORGE frontend

Next.js (App Router), React, React Three Fiber and Zustand. It needs FORGE's backend: every `/api/*` call
is proxied to it by a Next rewrite.

    cd backend && ./run.sh      # http://127.0.0.1:8000 (one-time setup: root README, "Quick start")
    cd frontend && npm ci && npm run dev    # http://localhost:3000

- `src/app/`: the pages (`/`, `/systems`, share pages). `src/components/`: the workspace, viewport and panels.
- `src/lib/`: the API client, types and stores.
- `e2e/`: Playwright tests that drive the real app against a real backend (`npm run test:e2e`).
- `shots/`: scripts that take the screenshots in `docs/screenshots/`.

To host the frontend separately, set `FORGE_API_URL` to a reachable backend at build time (`docs/DEPLOY.md`).
The project was started from the create-next-app template.
