// Photographs a benchmark run page made by backend/scripts/agent_run_view.py.
//   node shots/run-view.mjs <page.html> <out.png>
import { chromium } from "@playwright/test";
import { pathToFileURL } from "node:url";
const [src, out] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 960 }, deviceScaleFactor: 2 });
await page.goto(pathToFileURL(src).href);
const overflow = await page.evaluate(() => document.documentElement.scrollHeight - innerHeight);
await page.screenshot({ path: out });
await browser.close();
console.log(out, overflow > 0 ? `(the page is ${overflow} px taller than the picture)` : "(whole page in the picture)");
