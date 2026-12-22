import { defineConfig, devices } from "@playwright/test";

// Devpost screenshots: `npm run screenshots` → ../docs/screenshots/*.png
// Drives the real app (real backend + CAD kernel, headless WebGL). Not part of `test:e2e`.
export default defineConfig({
  testDir: "./shots",
  timeout: 180_000,
  expect: { timeout: 45_000 },
  workers: 1,
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://localhost:3000",
    viewport: { width: 1600, height: 960 },
    deviceScaleFactor: 2,
    launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] },
  },
  webServer: [
    { command: "bash ../backend/run.sh", url: "http://127.0.0.1:8000/api/health", reuseExistingServer: true, timeout: 180_000,
      env: { FORGE_RATE_AI: "0", FORGE_RATE_CAD: "0" } },
    { command: "npm run dev", url: "http://localhost:3000", reuseExistingServer: true, timeout: 180_000 },
  ],
});
