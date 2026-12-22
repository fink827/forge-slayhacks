// FORGE Systems: Devpost gallery screenshots from the LIVE site (no key, no model, no account).
//   cd frontend && node shots/systems-live.mjs            # every shot
//   node shots/systems-live.mjs 03 05                     # only the shots whose number is given
// Output: ../docs/screenshots/systems/*.png at 1440 × 900, device scale factor 2.
// Every build is awaited, every 3D view is checked for content (pixel spread) before saving, and
// nothing in the page is changed except what a visitor can do with mouse and keyboard.
import { chromium } from "playwright";
import sharp from "sharp";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SITE = process.env.FORGE_SITE ?? "https://34-46-139-213.sslip.io";
const here = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(here, "../../docs/screenshots/systems");
const PKG = path.resolve(here, "../../docs/screenshots/systems/.package");   // downloaded zip (not committed)
fs.mkdirSync(OUT, { recursive: true });
const only = process.argv.slice(2);
const want = (n) => only.length === 0 || only.includes(n);
const T = 120_000;

const browser = await chromium.launch({
  headless: true,
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
});

async function newPage(viewport = { width: 1440, height: 900 }, mobile = false) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 2, isMobile: mobile, hasTouch: mobile, acceptDownloads: true });
  const page = await ctx.newPage();
  page.setDefaultTimeout(T);
  return page;
}

const id = (page, t) => page.getByTestId(t);
async function waitIdle(page) {
  // a build in flight shows sys-busy; wait until it is gone and the network is quiet
  await page.waitForTimeout(300);
  await id(page, "sys-busy").waitFor({ state: "detached", timeout: T }).catch(() => {});
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(1500);   // camera damping, env map
}
async function textOf(page, t) { return (await id(page, t).first().innerText()).replace(/\s+/g, " "); }
async function until(page, t, re) {
  await page.waitForFunction(([t, src]) => new RegExp(src).test(document.querySelector(`[data-testid="${t}"]`)?.textContent ?? ""),
    [t, re.source], { timeout: T });
}

async function openRobot(page) {
  await page.goto(`${SITE}/systems`);
  await until(page, "sys-checks-pill", /[Cc]hecks?/);
  await until(page, "sys-name", /Two-wheel robot base/);
  await waitIdle(page);
}
async function openExample(page, which, name) {
  await openRobot(page);
  await id(page, "sys-new-button").click();
  await id(page, `sys-open-example-${which}`).click();
  await until(page, "sys-name", new RegExp(name));
  await waitIdle(page);
}

/** The 3D view must have content: many distinct colours and real spread, not a flat background. */
async function canvasOk(page) {
  const canvas = page.locator("canvas").first();
  const buf = await canvas.screenshot();
  const { channels } = await sharp(buf).stats();
  const spread = channels.slice(0, 3).reduce((s, c) => s + c.stdev, 0) / 3;
  const { data, info } = await sharp(buf).resize(200).raw().toBuffer({ resolveWithObject: true });
  const colours = new Set();
  for (let i = 0; i < data.length; i += info.channels) colours.add((data[i] >> 3) << 10 | (data[i + 1] >> 3) << 5 | (data[i + 2] >> 3));
  if (spread < 8 || colours.size < 40) throw new Error(`3D view looks blank (stdev ${spread.toFixed(1)}, ${colours.size} colours)`);
  return { spread: +spread.toFixed(1), colours: colours.size };
}

async function shot(page, name, { canvas = true } = {}) {
  await page.evaluate(() => document.activeElement?.blur?.());   // no focus ring on the last control used
  await waitIdle(page);
  const spinners = await page.locator(".animate-spin:visible").count();
  if (spinners) throw new Error(`${name}: ${spinners} spinner(s) still visible`);
  const c = canvas ? await canvasOk(page) : null;
  const file = path.join(OUT, `${name}.png`);
  await page.screenshot({ path: file });
  console.log(`saved ${name}.png`, c ? `(canvas stdev ${c.spread}, ${c.colours} colours)` : "");
}

async function setField(page, sel, value, expect) {
  const f = page.locator(sel);
  await f.fill(String(value));
  await f.press("Enter");
  await until(page, "sys-change", expect);
  await waitIdle(page);
}

const t0 = Date.now();
const timed = async (label, fn) => { const s = Date.now(); await fn(); console.log(`  ${label}: ${((Date.now() - s) / 1000).toFixed(1)} s`); };

// 01, 02, 03, 04, 05, 06: the robot base
if (["01", "02", "03", "04", "05", "06"].some(want)) {
  const page = await newPage();
  await timed("robot base opens", () => openRobot(page));
  if (want("01")) await shot(page, "01-robot-base");
  if (want("02")) {
    await id(page, "sys-explode").fill("1");
    await page.mouse.move(1000, 500);
    await page.mouse.wheel(0, 250);   // pull the camera back so the exploded parts fit the view
    await shot(page, "02-robot-base-exploded");
    await id(page, "sys-explode").fill("0");
  }
  if (want("03")) {
    await id(page, "sys-part-motor_l").click();
    await until(page, "sys-source", /DWG/);
    await shot(page, "03-motor-fixed-by-source");
  }
  if (want("04")) {
    await id(page, "sys-part-wheel_l").click();
    await timed("wheel 90 → 100", () => setField(page, "#sys-diameter", 100, /Change applied|Change refused|now fails/));
    await id(page, "sys-change").scrollIntoViewIfNeeded();
    await shot(page, "04-wheel-diameter-change");
    await id(page, "sys-undo").click();
    await until(page, "sys-summary", /170 × 160 × 90 mm/);
  }
  if (want("05")) {
    await id(page, "sys-part-deck").click();
    await timed("deck width 40 (refused)", () => setField(page, "#sys-width", 40, /Change refused/));
    await id(page, "sys-show-where").click();
    await until(page, "sys-focus", /refused change/);
    await shot(page, "05-refused-change-show-where");
    await id(page, "sys-show-where").click();
  }
  if (want("06")) {
    await page.locator("canvas").click({ position: { x: 5, y: 300 } });
    await id(page, "sys-tab-checks").click();
    // start the panel at the Tipping card, so Drive torque (formula, assumptions) shows whole below it
    await id(page, "sys-check-drive").evaluate((e) => e.previousElementSibling.scrollIntoView({ block: "start" }));
    await shot(page, "06-checks-formula-assumptions");
  }
  await page.context().close();
}

if (want("07")) {
  const page = await newPage();
  await timed("gear reduction opens", () => openExample(page, "gear_reduction", "Single-stage gear reduction"));
  await id(page, "sys-tab-checks").click();
  // the one warning (Held along the axis, "Retention") sits below the first cards: start the panel there
  await id(page, "sys-check-retention").evaluate((e) => e.scrollIntoView({ block: "start" }));
  await shot(page, "07-gear-reduction-checks");
  await page.context().close();
}

if (want("08") || want("09")) {
  const page = await newPage();
  await timed("gripper opens", () => openExample(page, "gripper", "Two-finger gripper"));
  // the default view looks down on the plates and hides the fingers: orbit as a visitor would
  await page.mouse.move(1000, 500); await page.mouse.down();
  await page.mouse.move(1150, 530, { steps: 10 }); await page.mouse.move(1300, 560, { steps: 10 }); await page.mouse.up();
  await id(page, "sys-tab-checks").click();
  await id(page, "sys-check-jaw").evaluate((e) => e.scrollIntoView({ block: "start" }));
  if (want("08")) await shot(page, "08-gripper-closed");
  if (want("09")) {
    await id(page, "sys-pose").fill("30");
    await until(page, "sys-pose-value", /30°/);
    await shot(page, "09-gripper-open-full-travel");
  }
  await page.context().close();
}

if (want("10")) {
  const page = await newPage();
  await openRobot(page);
  await id(page, "sys-part-bracket_l").click();
  await id(page, "sys-strength-run").click();
  await timed("bracket strength (FEA)", () => until(page, "sys-strength-result", /Pass|Fail|Not checked/));
  // the result card is collapsed to its headline; a visitor opens "Details" to read the numbers and assumptions
  await id(page, "sys-strength-result").locator("summary").first().click();
  await id(page, "sys-strength-result").scrollIntoViewIfNeeded();
  await shot(page, "10-bracket-strength");
  await page.context().close();
}

if (want("11")) {
  const page = await newPage({ width: 390, height: 844 }, true);
  await openRobot(page);
  await shot(page, "11-phone-390");
  await page.context().close();
}

if (want("12")) {
  const page = await newPage();
  await openRobot(page);
  fs.mkdirSync(PKG, { recursive: true });
  const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 240_000 }), id(page, "sys-export-package").click()]);
  const zip = path.join(PKG, dl.suggestedFilename());
  await dl.saveAs(zip);
  console.log("package saved:", zip);
  await page.context().close();
}

await browser.close();
console.log(`done in ${((Date.now() - t0) / 1000).toFixed(0)} s`);
