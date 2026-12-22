// Node unit test (no browser): the e2e config under different environments. Run: node --test config-tests/
// For each case it builds the environment each server would really get (process env + the webServer entry's env),
// then checks that the ports, readiness URLs and Next's /api rewrite agree.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";

const ROOT = new URL("..", import.meta.url).pathname;
const CLEAN = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(PORT|FORGE_API_URL|FORGE_E2E_.*)$/.test(k)));

const probe = `
  const cfg = (await import(process.cwd() + "/playwright.config.ts")).default;
  const out = { baseURL: cfg.use.baseURL, servers: [] };
  for (const w of cfg.webServer) {
    const env = { ...process.env, ...w.env };
    const o = { command: w.command, url: w.url, reuse: w.reuseExistingServer, PORT: env.PORT };
    if (/npm run dev/.test(w.command)) {
      process.env.FORGE_API_URL = env.FORGE_API_URL; if (env.FORGE_API_URL === undefined) delete process.env.FORGE_API_URL;
      const nc = (await import(process.cwd() + "/next.config.ts")).default;
      o.rewrite = (await nc.rewrites())[0].destination;
      o.cliPort = Number(/-p (\\d+)/.exec(w.command)?.[1]);
    }
    out.servers.push(o);
  }
  console.log(JSON.stringify(out));
`;
function evaluate(extra) {
  const text = execFileSync(process.execPath, ["--input-type=module", "-e", probe], { cwd: ROOT, env: { ...CLEAN, ...extra }, encoding: "utf8" });
  return JSON.parse(text.trim().split("\n").pop());
}

/** The checks every case must pass for the web port `web` and the API port `api`. */
function agrees(c, web, api, reuse) {
  const [be, fe] = c.servers;
  assert.equal(be.PORT, String(api), "the backend listens on the API port");
  assert.equal(be.url, `http://127.0.0.1:${api}/api/health`, "its readiness URL is that port");
  assert.equal(fe.cliPort, web, "Next is told the web port on its command line");
  assert.equal(fe.PORT, String(web), "and in its PORT");
  assert.equal(fe.url, `http://localhost:${web}`, "its readiness URL is that port");
  assert.equal(c.baseURL, `http://localhost:${web}`, "the tests open that port");
  assert.equal(fe.rewrite, `http://127.0.0.1:${api}/api/:path*`, "Next rewrites /api to the backend's port");
  assert.equal(be.reuse, reuse); assert.equal(fe.reuse, reuse);
}

test("nothing set: 3000 and 8000, running servers are reused", () => agrees(evaluate({}), 3000, 8000, true));
test("an inherited PORT is ignored by both servers, and servers are started fresh", () => agrees(evaluate({ PORT: "8123" }), 3000, 8000, false));
test("an API port override of 8000 beats an inherited FORGE_API_URL", () =>
  agrees(evaluate({ FORGE_E2E_API_PORT: "8000", FORGE_API_URL: "http://127.0.0.1:8123" }), 3000, 8000, false));
test("both ports overridden", () => agrees(evaluate({ FORGE_E2E_WEB_PORT: "3731", FORGE_E2E_API_PORT: "8731" }), 3731, 8731, false));
test("only the API port overridden: Next stays on 3000 but is started fresh and rewrites to it", () =>
  agrees(evaluate({ FORGE_E2E_API_PORT: "8731" }), 3000, 8731, false));
