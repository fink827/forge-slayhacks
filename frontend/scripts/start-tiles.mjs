// The start screen's tile pictures, made again by the app itself.
//
//   node scripts/start-tiles.mjs [http://localhost:3000] [ids…]      (no ids: every tile)
//
// Needs FORGE running at that address (frontend and backend, no key). For every tile of src/lib/startTiles.ts that the
// page shows, it opens the start screen in a fresh browser profile, clicks the tile, waits for what the click builds
// and saves the 3D view's own pixels (the canvas, without the buttons drawn over it, the axis balls or the
// dimension lines) as public/start/<id>.webp,
// 480 x 360 (shown at 240 x 180 or smaller). Nothing is drawn by hand and nothing is taken from another build.
import { chromium } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const base = process.argv[2] || "http://localhost:3000";
const out = fileURLToPath(new URL("../public/start/", import.meta.url));
const W = 480, H = 360, SLOW = { timeout: 180_000 };
await mkdir(out, { recursive: true });
const browser = await chromium.launch({ args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] });
const first = await browser.newPage();
await first.goto(`${base}/parts`);
const only = process.argv.slice(3);
const ids = only.length ? only : await first.locator("[data-testid^='tile-']").evaluateAll((els) => els.map((e) => e.getAttribute("data-testid").slice(5)));
await first.close();
for (const id of ids) {
  // a view about 4:3 wide, so that the picture is nearly all of it
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 642 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  await page.goto(`${base}/parts`);
  await page.getByTestId(`tile-${id}`).click();
  await page.locator("canvas[data-view-ready]").first().waitFor(SLOW);
  // the part alone: the axis balls and the dimension lines are drawn into the same canvas, so switch them off
  for (const name of ["Axes gizmo", "Overall dimensions"]) {
    const button = page.getByRole("button", { name });
    if (await button.getAttribute("aria-pressed") === "true") await button.click();
  }
  await page.waitForTimeout(3000);   // the camera has settled on the whole object
  const got = await page.evaluate(([w, h]) => new Promise((done) => requestAnimationFrame(() => {
    const c = document.querySelector("canvas"), o = document.createElement("canvas");
    o.width = w; o.height = h;
    const cw = Math.min(c.width, c.height * w / h), ch = cw * h / w;
    o.getContext("2d").drawImage(c, (c.width - cw) / 2, (c.height - ch) / 2, cw, ch, 0, 0, w, h);
    done({ url: o.toDataURL("image/webp", 0.82), from: [c.width, c.height] });
  })), [W, H]);
  const bytes = Buffer.from(got.url.split(",")[1], "base64");
  await writeFile(`${out}${id}.webp`, bytes);
  console.log(`${id}: view ${got.from.join(" x ")} px -> ${id}.webp, ${bytes.length} bytes`);
  await ctx.close();
}
await browser.close();
