import { defineConfig, devices } from "@playwright/test";

// End-to-end tests drive the real app: real backend, real CAD kernel, no mocks.
// Servers are started automatically (or reused if already running).
// The ports come only from FORGE_E2E_WEB_PORT and FORGE_E2E_API_PORT (default 3000 and 8000). An inherited PORT or
// FORGE_API_URL is never used: each server gets its own explicit PORT, and Next its own FORGE_API_URL, so the
// readiness URLs, the listening ports and Next's /api rewrite always agree (config-tests/ checks it). Running servers
// are reused only when nothing at all is overridden; with any override, or a PORT or FORGE_API_URL in the
// environment, both are started fresh (Playwright refuses to start when the port is taken).
const WEB = process.env.FORGE_E2E_WEB_PORT || "3000";
const API = process.env.FORGE_E2E_API_PORT || "8000";
const reuse = !process.env.FORGE_E2E_WEB_PORT && !process.env.FORGE_E2E_API_PORT && !process.env.FORGE_E2E_OWN_PORT && !process.env.PORT && !process.env.FORGE_API_URL;

// FORGE_E2E_OWN_PORT=<port> also starts the scripted stand-in for FORGE's own model there (backend/scripts/llama_stand_in.py)
// and points the backend at it: e2e/own-model.spec.ts. Without it the model is off, as on any server that has none.
const OWN = process.env.FORGE_E2E_OWN_PORT;

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: `http://localhost:${WEB}`, viewport: { width: 1440, height: 900 }, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: [
    { command: "bash ../backend/run.sh", url: `http://127.0.0.1:${API}/api/health`, reuseExistingServer: reuse, timeout: 180_000,
      env: { FORGE_RATE_AI: "0", FORGE_RATE_CAD: "0", PORT: API,
             ...(OWN ? { FORGE_RATE_OWN: "0", FORGE_OWN_MODEL_URL: `http://127.0.0.1:${OWN}`, FORGE_OWN_MODEL_NAME: "stand-in, not a model" } : {}) } },
    { command: `npm run dev -- -p ${WEB}`, url: `http://localhost:${WEB}`, reuseExistingServer: reuse, timeout: 180_000,
      env: { PORT: WEB, FORGE_API_URL: `http://127.0.0.1:${API}` } },
    ...(OWN ? [{ command: `python3 ../backend/scripts/llama_stand_in.py --port ${OWN} --delay 0.8`, url: `http://127.0.0.1:${OWN}/health`, reuseExistingServer: reuse }] : []),
  ],
});
