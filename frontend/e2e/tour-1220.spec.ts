// The front page's one-minute tour (components/tour/), walked through on the real app: every step presses the page's own
// controls and shows the server's own answer. Times of each step are printed. With FORGE_TOUR_WARM=1 (a server started
// with FORGE_WARM_EXAMPLES=1 whose log says "Tour ready") no step may keep a visitor waiting more than 2 seconds.
// TOUR_SHOTS=<folder> saves a screenshot of every step.
import { expect, test, type Page } from "@playwright/test";

const IDS = ["sentence", "run", "screw", "fixed", "change", "refuse", "drive", "guide", "you"];
const WARM = process.env.FORGE_TOUR_WARM === "1";
const SHOTS = process.env.TOUR_SHOTS;
/** A step's own wait, when the server has never been asked: two builds and a guide. */
const STEP = WARM ? 30_000 : 240_000;

/** Notes when each step starts and when its answer is on screen, in the page's own clock. */
async function clocked(page: Page) {
  await page.addInitScript(() => {
    const log: { step: number; from: number; shown?: number; state?: string }[] = [];
    (window as unknown as { __tour: typeof log }).__tour = log;
    new MutationObserver(() => {
      const bar = document.querySelector<HTMLElement>('[data-testid="mtour"]');
      if (!bar) return;
      const step = Number(bar.dataset.step);
      let now = log.at(-1);
      if (!now || now.step !== step) log.push(now = { step, from: performance.now() });
      if (bar.dataset.state !== "working" && now.shown === undefined) { now.shown = performance.now(); now.state = bar.dataset.state; }
    }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-step", "data-state"] });
  });
}
const times = (page: Page) => page.evaluate(() => (window as unknown as { __tour: { step: number; from: number; shown?: number; state?: string }[] }).__tour);

const bar = (page: Page) => page.getByTestId("mtour");
async function shown(page: Page, n: number) {
  await expect(bar(page)).toHaveAttribute("data-step", String(n), { timeout: STEP });
  await expect(bar(page)).toHaveAttribute("data-state", "shown", { timeout: STEP });
}

/** The strip has its own place: what the step talks about is on screen above it, and nothing of the page is under it. */
async function uncovered(page: Page, n: number) {
  const got = await page.evaluate(() => {
    const strip = document.querySelector('[data-testid="mtour"]')!.getBoundingClientRect();
    const at = document.querySelector("[data-tour-at]")?.getBoundingClientRect();
    const whole = document.querySelector('[data-testid="systems"], [data-testid="guide"]')?.getBoundingClientRect();
    return { top: strip.top, at: at && { top: at.top, bottom: at.bottom, left: at.left, right: at.right, height: at.height }, whole: whole?.bottom,
             wide: document.documentElement.scrollWidth - window.innerWidth, w: window.innerWidth };
  });
  expect(got.wide, `step ${n}: no sideways scroll`).toBeLessThanOrEqual(0);
  if (got.whole !== undefined) expect(got.whole, `step ${n}: the page ends above the caption`).toBeLessThanOrEqual(got.top + 1);
  expect(got.at, `step ${n}: what it talks about is outlined`).toBeTruthy();
  // what can be seen of it: from its top down to the strip, inside the screen
  const seen = Math.min(got.at!.bottom, got.top) - Math.max(got.at!.top, 0);
  expect(seen, `step ${n}: what it talks about is in view (${JSON.stringify(got.at)}, strip at ${got.top})`).toBeGreaterThan(Math.min(40, got.at!.height - 1));
  expect(got.at!.left).toBeGreaterThanOrEqual(-4);
  expect(got.at!.right).toBeLessThanOrEqual(got.w + 4);
}

/** What the real page shows at each step. */
async function onPage(page: Page, id: string) {
  if (id === "sentence") {
    await expect(page.getByTestId("sys-proposal")).toContainText("Two wheel robot, the deck is 8 inches long");
    await expect(page.getByTestId("sys-proposal")).toContainText("Designed by FORGE's own AI model");
    await expect(page.getByTestId("sys-run")).toHaveText("Run it");
    await expect(page.getByTestId("sys-asked-summary")).toContainText("match");
    expect(await page.getByTestId("sys-asked").locator('tr[data-status="differs"]').count()).toBe(0);
  }
  if (id === "run") await expect(page.getByTestId("sys-run-check")).toHaveAttribute("data-status", "clear");
  if (id === "screw") {
    await expect(page.getByTestId("sys-proposal")).toContainText("turning a flat arm 90 mm long");
    await expect(page.getByTestId("sys-run-check")).toHaveAttribute("data-status", "collision");
    await expect(page.getByTestId("sys-fix")).toHaveAttribute("data-state", "done");
    await expect(page.getByTestId("sys-fix-0")).toContainText("Raise Arm by 3.5 mm");
    await expect(page.getByTestId("mtour-caption")).toContainText("hits its own screw");
    await expect(page.getByTestId("sys-unsaved")).toHaveCount(0);
  }
  if (id === "fixed") {
    await expect(page.getByTestId("sys-unsaved")).toContainText("1 change");
    await expect(page.getByTestId("sys-run-check")).toHaveAttribute("data-status", "clear");
    await expect(page.getByTestId("mtour-caption")).toContainText("turns all the way round");
  }
  if (id === "change") {
    await expect(page.getByTestId("say-head")).toHaveText("Changed. No check fails.");
    await expect(page.getByTestId("say-card")).toContainText("Right wheel");
    await expect(page.getByTestId("say-card")).toContainText("skid");
  }
  if (id === "refuse") {
    await expect(page.getByTestId("say-head")).toHaveText("FORGE refused it. Nothing was changed.");
    // the refused machine is shown as the two overlapping motors, not as the unchanged one coloured orange
    await expect(page.getByTestId("say-show")).toHaveAttribute("aria-pressed", "false");
    await expect(page.getByTestId("sys-focus")).toHaveCount(0);
    await expect(page.getByTestId("sys-unsaved")).toContainText("1 change");
    await expect(page.getByTestId("mtour-picture")).toContainText("The two motors would overlap.");
    await expect.poll(() => page.getByTestId("mtour-picture").locator("img").evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth)).toBe(960);
  }
  if (id !== "refuse") await expect(page.getByTestId("mtour-picture")).toHaveCount(0);
  if (id === "drive") {
    await expect(page.getByTestId("drive-code")).toContainText("void");
    await expect(page.getByTestId("drive-motion")).toHaveAttribute("data-state", "clear");
    expect(await page.getByTestId("drive-dialog").evaluate((d) => d.matches(":modal")), "the tour's buttons stay in reach").toBe(false);
  }
  if (id !== "drive") await expect(page.getByTestId("drive-dialog")).toHaveCount(0);
  if (id === "guide") {
    await expect(page.getByTestId("guide")).toBeVisible();
    expect(Number(await page.getByTestId("guide").getAttribute("data-at"))).toBeGreaterThan(0);
    await expect(page.getByTestId("guide-sheet")).toContainText("wheel");
  }
  if (id === "you") {
    await expect(page.getByTestId("home")).toBeVisible();
    await expect.poll(() => page.evaluate(() => (document.activeElement as HTMLElement | null)?.closest('[data-testid="home-ask"], [data-testid="home-try"]') !== null)).toBe(true);
  }
}

async function walk(page: Page, size: string, byItself: boolean) {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));
  await clocked(page);
  await page.goto("/");
  await expect(page.getByTestId("home-tour")).toHaveText("Watch it work, 1 minute");
  if (SHOTS) { await page.waitForTimeout(2500); await page.screenshot({ path: `${SHOTS}/${size}-0-front.png` }); }
  await page.getByTestId("home-tour").click();
  const began = Date.now();
  for (let n = 1; n <= IDS.length; n++) {
    await shown(page, n);
    if (!byItself && n === 1) await page.getByTestId("mtour-pause").click();      // Pause holds from step to step
    await expect(bar(page)).toHaveAttribute("data-id", IDS[n - 1]);
    await onPage(page, IDS[n - 1]);
    await page.waitForTimeout(byItself ? 900 : 1200);       // the view settles: the guide's part moves in, the run turns
    await uncovered(page, n);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${size}-${n}-${IDS[n - 1]}.png` });
    if (!byItself && n < IDS.length) await page.getByTestId("mtour-next").click();
  }
  const whole = (Date.now() - began) / 1000;
  const log = (await times(page)).slice(0, IDS.length);
  const line = log.map((t) => `${IDS[t.step - 1]} ${((t.shown! - t.from) / 1000).toFixed(1)}`).join(" · ");
  console.log(`${size}: seconds until each step's answer: ${line}${byItself ? ` | the whole tour, moving on by itself: ${whole.toFixed(0)} s` : ""}`);
  if (WARM) for (const t of log) expect(t.shown! - t.from, `step ${t.step} on a warm server`).toBeLessThan(t.step === 1 ? 4000 : 2000);
  if (byItself) expect(whole).toBeLessThan(WARM ? 80 : 600);

  if (byItself) {      // Back from the front page: the machine is opened again, changed again, and its guide shown
    await page.getByTestId("mtour-back").click();
    await shown(page, IDS.length - 1);
    await onPage(page, "guide");
    await page.getByTestId("mtour-next").click();
    await shown(page, IDS.length);
    await onPage(page, "you");
  }
  await page.getByTestId("mtour-next").click();                 // "Done"
  await expect(bar(page)).toHaveCount(0);
  await expect(page.locator("html")).not.toHaveAttribute("data-tour", /.*/);
  await expect(page.locator("[data-tour-at]")).toHaveCount(0);
  expect(problems).toEqual([]);
}

test.describe.configure({ timeout: WARM ? 180_000 : 900_000 });

test("1440 × 900: one button, nine real steps, moving on by itself", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await walk(page, "1440", true);
});

test("1211 × 908: every step", async ({ page }) => {
  await page.setViewportSize({ width: 1211, height: 908 });
  await walk(page, "1211", false);
});

test("390 × 844: every step on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await walk(page, "390", false);
});

test("?tour=1, keyboard only: Next, Back with the machine as it was, Pause, Escape", async ({ page }) => {
  await page.goto("/?tour=1");
  await shown(page, 1);
  await expect(page).not.toHaveURL(/tour=1.*tour=|\/\?tour/);
  await expect(page.getByTestId("mtour-next")).toBeFocused();
  await expect(page.getByTestId("mtour-said")).toContainText("Tour step 1 of 9.");
  for (const n of [2, 3, 4]) { await page.keyboard.press("Enter"); await shown(page, n); }
  // Pause holds the step longer than it would take to move on
  await page.getByTestId("mtour-pause").focus();
  await page.keyboard.press("Enter");
  await page.waitForTimeout(9000);
  await expect(bar(page)).toHaveAttribute("data-step", "4");
  await page.keyboard.press("ArrowRight"); await shown(page, 5);
  await page.keyboard.press("ArrowRight"); await shown(page, 6); await onPage(page, "refuse");
  await page.keyboard.press("ArrowLeft"); await shown(page, 5); await onPage(page, "change");
  await page.keyboard.press("ArrowLeft"); await shown(page, 4); await onPage(page, "fixed");
  await page.keyboard.press("ArrowLeft"); await shown(page, 3); await onPage(page, "screw");
  await page.keyboard.press("ArrowLeft"); await shown(page, 2); await onPage(page, "run");
  await expect(page.getByTestId("sys-unsaved")).toHaveCount(0);

  await page.keyboard.press("Escape");
  await expect(bar(page)).toHaveCount(0);
  await expect(page.locator("h1")).toBeFocused();
  // a working page: the machine takes a change from the visitor
  await page.getByTestId("say-text").fill("make the wheels red");
  await page.getByTestId("say-go").click();
  await expect(page.getByTestId("say-card")).toContainText("red");
});

/** Back and Next across the steps that open another machine, on a computer too slow to keep up (the page gets a sixth of the
 *  processor). A step entered from another machine goes by way of the front page: the tour must stay on, show each step,
 *  and never be left waiting on one that cannot finish. */
test("Back and Next between machines, on a slow computer: the tour stays on and every step is shown", async ({ page }) => {
  test.setTimeout(12 * 60_000);
  const slow = await page.context().newCDPSession(page);
  await slow.send("Emulation.setCPUThrottlingRate", { rate: 6 });
  await page.goto("/?tour=1");
  await shown(page, 1);
  let at = 1;
  // 1 and 2 are the tour's machine, 3 and 4 the arm, 5 the tour's machine again: every change of machine, both ways, twice
  for (const to of [2, 3, 2, 3, 4, 5, 4, 3, 2, 1, 2, 3, 4, 5, 6, 5, 4, 3, 2]) {
    await page.keyboard.press(to > at ? "ArrowRight" : "ArrowLeft");
    at = to;
    await expect(bar(page), `step ${to}: the tour is still on`).toBeVisible({ timeout: 30_000 });
    await shown(page, to);
  }
  await onPage(page, "run");
});

/** A step waits on the server and on the page, and a step that cannot finish is shown as failed: it is never waited on for ever.
 *  The server here never answers the one question the first step starts with; the page's clock is moved on past the limit. */
test("a step that cannot finish is shown as failed, not waited on for ever", async ({ page }) => {
  await page.clock.install();
  await page.route("**/api/systems/made/**", () => undefined);
  await page.goto("/?tour=1");
  await expect(bar(page)).toHaveAttribute("data-step", "1");
  await expect(bar(page)).toHaveAttribute("data-state", "working");
  await page.clock.fastForward(125_000);
  await expect(bar(page)).toHaveAttribute("data-state", "failed", { timeout: 10_000 });
  await expect(page.getByTestId("mtour-caption")).toContainText("could not be shown");
  // the strip still answers: Leave ends it
  await page.keyboard.press("Escape");
  await expect(bar(page)).toHaveCount(0);
});

test("Escape while a step is working, and going elsewhere, both leave a working page", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("home-tour").click();
  await expect(bar(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(bar(page)).toHaveCount(0);
  await page.waitForTimeout(3000);       // a step that was left does nothing more
  await expect(bar(page)).toHaveCount(0);

  await page.goto("/?tour=1");
  await shown(page, 1);
  await page.getByTestId("site-nav").getByRole("link", { name: "Parts" }).click();
  await expect(page).toHaveURL(/\/parts$/);
  await expect(bar(page)).toHaveCount(0);
  await expect(page.locator("html")).not.toHaveAttribute("data-tour", /.*/);
});

test("less motion: the run is answered and the machine stands", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/?tour=1");
  await shown(page, 1);
  await page.getByTestId("mtour-next").click(); await shown(page, 2);
  await expect(page.getByTestId("sys-run-check")).toHaveAttribute("data-status", "clear");
  await expect(page.getByTestId("sys-run")).toHaveText("Run it");
  await expect(page.getByTestId("mtour-caption")).toContainText("Run it to watch");
});

test("with no model of our own, it ends on a machine to open", async ({ page }) => {
  await page.route("**/api/systems/own", (r) => r.fulfill({ json: { available: false } }));
  await page.goto("/?tour=1");
  await shown(page, 1);
  for (let n = 2; n <= IDS.length; n++) { await page.getByTestId("mtour-next").click(); await shown(page, n); }
  await expect(page.getByTestId("mtour-caption")).toHaveText("Now you: open a machine and change it.");
  await expect(page.getByTestId("own-request")).toHaveCount(0);
  await onPage(page, "you");
});
