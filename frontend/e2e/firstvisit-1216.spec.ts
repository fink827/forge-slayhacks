import { expect, test, type Page, type Route } from "@playwright/test";
import { pickPart } from "./helpers";

// The first five minutes of a visitor without a key, desktop and phone (walk of 2026-12-16). Real backend; a test that
// needs a wait, a lost request or a browser without WebGL makes that one thing here and says so.
test.setTimeout(240_000);

const PHONE = { width: 375, height: 812 };
const SLOW = { timeout: 90_000 };
const BRACKET = "A bracket 60 mm wide and 4 mm thick with 5 mm holes";
const ask = async (page: Page, text: string) => {
  const box = page.locator("textarea:visible").last();
  await box.fill(text);
  await box.press("Enter");
};
const bracket = async (page: Page) => {
  await page.goto("/parts");
  await ask(page, BRACKET);
  await expect(page.locator("canvas[data-view-ready]")).toBeVisible(SLOW);
};
const openRobot = async (page: Page) => {
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("checks pass", SLOW);
};
const box = async (page: Page, id: string) => (await page.getByTestId(id).boundingBox())!;
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
/** Holds every matching request until `release`. */
async function hold(page: Page, url: string) {
  let release = () => {};
  const gate = new Promise<void>((r) => { release = r; });
  await page.route(url, async (route: Route) => { await gate; await route.continue().catch(() => undefined); });
  return () => release();
}

// ---------------------------------------------------------------- the start screen
test("phone start screen: the parts to start from are on the first screen, and on a part Export is on the menu's line", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.goto("/parts");
  for (const id of ["phone-stand", "wheel", "hook"]) {
    const tile = await box(page, `tile-${id}`);
    expect(tile.y + tile.height, id).toBeLessThan(PHONE.height - 60);
  }
  await expect(page.getByRole("button", { name: "Open menu" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Export", exact: true })).toHaveCount(0);   // nothing to export yet
  expect(await sideScroll(page)).toBe(0);
  await page.getByTestId("tile-phone-stand").click();
  await expect(page.getByLabel("Design name")).toHaveValue("Phone stand", { timeout: 120_000 });
  const menu = (await page.getByRole("button", { name: "Open menu" }).boundingBox())!;
  const exp = (await page.getByRole("button", { name: "Export", exact: true }).boundingBox())!;
  expect(Math.abs(exp.y + exp.height / 2 - (menu.y + menu.height / 2))).toBeLessThan(4);
  expect(exp.x + exp.width).toBeLessThanOrEqual(PHONE.width);
  expect(await sideScroll(page)).toBe(0);
});

test("a first request that never reached the server goes back into the box, and can be sent again", async ({ page }) => {
  await page.goto("/parts");
  await expect(page.getByText("Or start from a template")).toBeVisible();
  await page.route("**/api/projects", (r) => (r.request().method() === "POST" ? r.abort() : r.continue()));
  const start = page.locator("[data-landing] textarea");
  await start.fill(BRACKET);
  await start.press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: "Cannot reach the FORGE" })).toBeVisible();
  await expect(start).toHaveValue(BRACKET);
  await page.unroute("**/api/projects");
  await start.press("Enter");
  await expect(page.locator("canvas")).toBeVisible(SLOW);
  await expect(page.getByPlaceholder(/Describe a change/)).toHaveValue("");   // sent: nothing comes back
});

test("the wait for a first part counts and says how long is usual", async ({ page }) => {
  await page.goto("/parts");
  const release = await hold(page, "**/api/projects/*/chat");
  await ask(page, BRACKET);
  const wait = page.locator("main").getByRole("status").filter({ hasText: "Interpreting request" });
  await expect(wait).toContainText("Usually a few seconds; an assembly takes longer.");
  await expect(wait).toContainText(/[2-9] s/);
  release();
  await expect(page.locator("canvas")).toBeVisible(SLOW);
});

// ---------------------------------------------------------------- the 3D view
test("until the 3D view has drawn, it says so instead of showing an empty area", async ({ page }) => {
  // no frame is drawn until the test lets it: what a slow line or a slow graphics card does for a moment
  await page.addInitScript(() => {
    const w = window as unknown as { __draw: boolean }, raf = window.requestAnimationFrame.bind(window);
    w.__draw = false;
    window.requestAnimationFrame = (cb) => raf(function again(t) { if (w.__draw) cb(t); else raf(again); });
  });
  for (const part of [false, true]) {
    if (part) { await page.goto("/parts"); await ask(page, BRACKET); } else await openRobot(page);
    await expect(page.locator("canvas")).toBeAttached(SLOW);
    await expect(page.getByTestId("view-loading")).toHaveText("Drawing the 3D view…");
    await page.evaluate(() => { (window as unknown as { __draw: boolean }).__draw = true; });
    await expect(page.getByTestId("view-loading")).toHaveCount(0);
  }
});

test("a browser without WebGL is told why there is no 3D view; the numbers are still there", async ({ page }) => {
  await page.addInitScript(() => {
    const get = HTMLCanvasElement.prototype.getContext as (kind: string, ...rest: unknown[]) => unknown;
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
      return kind.startsWith("webgl") ? null : get.call(this, kind, ...rest);
    } as typeof HTMLCanvasElement.prototype.getContext;
  });
  await openRobot(page);
  await expect(page.getByTestId("view-loading")).toContainText("This browser can't show the 3D view");
  await page.goto("/parts");
  await ask(page, BRACKET);
  await expect(page.getByTestId("view-loading")).toContainText("This browser can't show the 3D view", SLOW);
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByText("40.00 × 60.00 × 40.00")).toBeVisible();
});

test("the first picture of a part shows all of it: nothing is cut off at the view's edges", async ({ page }) => {
  for (const size of [{ width: 1440, height: 900 }, { width: 1280, height: 800 }, { width: 768, height: 1024 }, PHONE]) {
    await page.setViewportSize(size);
    await page.evaluate(() => localStorage.clear()).catch(() => undefined);
    await bracket(page);
    const { edge, inside } = await page.evaluate(() => {
      const c = document.querySelector("canvas") as HTMLCanvasElement, o = document.createElement("canvas");
      o.width = c.width; o.height = c.height;
      const ctx = o.getContext("2d")!;
      ctx.drawImage(c, 0, 0);
      const { data: d } = ctx.getImageData(0, 0, o.width, o.height);
      let edge = 0, inside = 0;   // light grey: the part's own faces (the grid and the ground are dark)
      for (let y = 0; y < o.height; y++) for (let x = 0; x < o.width; x++) {
        const i = (y * o.width + x) * 4;
        if (Math.min(d[i], d[i + 1], d[i + 2]) < 120) continue;
        if (x < 3 || y < 3 || x >= o.width - 3 || y >= o.height - 3) edge++; else inside++;
      }
      return { edge, inside };
    });
    expect(inside, `${size.width} px: the part is drawn`).toBeGreaterThan(5000);
    expect(edge, `${size.width} px: light pixels on the edge`).toBe(0);
  }
});

// ---------------------------------------------------------------- the header's menus
test("the export menu closes on Escape and gives the focus back; the share box closes from its top right corner", async ({ page }) => {
  await bracket(page);
  const exp = page.getByRole("button", { name: "Export", exact: true });
  await exp.click();
  await expect(page.getByText("STEP (AP214)")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByText("STEP (AP214)")).toHaveCount(0);
  await expect(exp).toBeFocused();
  await page.getByTestId("share-button").click();
  const pop = page.getByTestId("share-popover"), close = pop.getByRole("button", { name: "Close" });
  await expect(page.getByTestId("share-link")).toBeVisible();
  const p = (await pop.boundingBox())!, c = (await close.boundingBox())!, t = (await pop.getByText(/Read-only link to version/).boundingBox())!;
  expect(p.x + p.width - (c.x + c.width)).toBeLessThan(16);
  expect(t.y - p.y).toBeLessThan(20);   // the title is the first line: the cross no longer takes one of its own
  await close.click();
  await expect(pop).toHaveCount(0);
});

test("Save part says Saved only when it was saved", async ({ page }) => {
  await bracket(page);
  await page.route("**/api/components", (r) => (r.request().method() === "POST" ? r.abort() : r.continue()));
  const save = page.getByRole("button", { name: "Save part" });
  // the label goes back by itself after 1.8 s: every label the button has had is kept, so a short wrong one is seen too
  await save.evaluate((e) => {
    const w = window as unknown as { __labels: (string | null)[] };
    w.__labels = [];
    new MutationObserver(() => w.__labels.push(e.getAttribute("aria-label"))).observe(e, { attributes: true, attributeFilter: ["aria-label"] });
  });
  await save.click();
  await expect(page.getByRole("alert").filter({ hasText: "Cannot reach the FORGE" })).toBeVisible();
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => (window as unknown as { __labels: (string | null)[] }).__labels)).toEqual([]);
  await page.unroute("**/api/components");
  await save.click();
  await expect(page.getByRole("button", { name: "Saved", exact: true })).toBeVisible();
});

test("on a phone the imported part's switch is clear of the tools and of the size tags", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.goto("/parts");
  await page.getByTestId("step-sample").click();
  await page.getByTestId("step-build").click(SLOW);
  await expect(page.locator("canvas[data-view-ready]")).toBeVisible(SLOW);
  const tools = await box(page, "view-tools"), ref = await box(page, "reference-toggle");
  expect(ref.x).toBeGreaterThanOrEqual(tools.x + tools.width);
  expect(ref.x + ref.width).toBeLessThanOrEqual(PHONE.width);
  // whatever is on top where its words are is the switch itself
  expect(await page.getByTestId("reference-toggle").evaluate((e) => {
    const r = e.getBoundingClientRect();
    return [0.1, 0.5, 0.9].every((k) => e.contains(document.elementFromPoint(r.x + r.width * k, r.y + r.height / 2)));
  })).toBe(true);
});

test("a highlighted feature's label is clear of the motion controls", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/parts");
  await ask(page, "Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.");
  const play = page.getByRole("button", { name: "Play motion" });
  await expect(play).toBeVisible(SLOW);
  await page.getByRole("tab", { name: "Steps" }).click();
  await page.getByRole("tabpanel").getByText("Tire groove").click();
  const label = page.getByTestId("view-hints").getByText("Feature:");
  await expect(label).toBeVisible();
  const a = (await label.boundingBox())!, b = (await play.boundingBox())!;
  expect(a.y + a.height).toBeLessThanOrEqual(b.y);
});

// ---------------------------------------------------------------- whole machines
test("the first wait for a machine counts and says how long is usual", async ({ page }) => {
  const release = await hold(page, "**/api/systems/build");
  await page.goto("/systems");
  const wait = page.getByTestId("sys-first-wait");
  await expect(wait).toContainText("Usually under 30 seconds.");
  await expect(wait.getByTestId("sys-elapsed")).toHaveText(/^[2-9] s$/);
  release();
  await expect(page.getByTestId("sys-checks-pill")).toBeVisible(SLOW);
  await expect(wait).toHaveCount(0);
});

test("on a phone, Checks after a refused change shows the checks, not the refusal's card again", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await openRobot(page);
  await pickPart(page, "deck");
  await page.locator("#sys-width").fill("40");
  await page.locator("#sys-width").press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Change refused; nothing was changed", SLOW);
  await expect(page.getByTestId("sys-change")).toBeInViewport();
  for (const open of ["sys-tab-checks", "sys-checks-pill"]) {
    await page.getByTestId("sys-tab-part").click();
    await page.getByTestId(open).click();
    await expect.poll(async () => (await box(page, "sys-tab-body")).y - (await box(page, "sys-panel")).y).toBeLessThan(4);
    await expect(page.getByTestId("sys-checks").locator("> div").first()).toBeInViewport({ ratio: 0.9 });
  }
  await expect(page.getByTestId("sys-change")).toBeAttached();   // it is still there, above
});

test("on a phone, a shared machine keeps every button on the screen", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await openRobot(page);
  await page.getByTestId("sys-save").click();
  await page.getByTestId("sys-share").click(SLOW);
  await expect(page.getByTestId("sys-share-stop")).toBeVisible();
  for (const id of ["sys-new-button", "sys-share", "sys-share-stop", "sys-undo", "sys-export-assembly", "sys-export-package"]) {
    const b = await box(page, id);
    expect(b.x, id).toBeGreaterThanOrEqual(0);
    expect(b.x + b.width, id).toBeLessThanOrEqual(PHONE.width);
  }
  expect(await sideScroll(page)).toBe(0);
});

test("on a phone, the share link and the package's wait come into view when a tab is open at its own content", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await openRobot(page);
  await page.getByTestId("sys-save").click();
  await page.getByTestId("sys-share").click(SLOW);
  await expect(page.getByTestId("sys-link")).toBeInViewport({ ratio: 0.9 });
  await page.getByTestId("sys-tab-bom").click();
  await expect(page.getByTestId("sys-link")).not.toBeInViewport();   // the tab opened at its own content, under the card
  await page.getByTestId("sys-share").click();
  await expect(page.getByTestId("sys-link")).toBeInViewport({ ratio: 0.9 });
  await page.getByTestId("sys-tab-bom").click();
  await expect(page.getByTestId("sys-link")).not.toBeInViewport();
  await page.getByTestId("sys-export-package").click();
  await expect(page.getByTestId("sys-exporting")).toBeInViewport({ ratio: 0.9 });
  await page.getByTestId("sys-exporting").getByRole("button", { name: "Cancel" }).click();
});

// ---------------------------------------------------------------- no dead ends
test("a machine link that does not exist offers a way on; a lost connection can be tried again", async ({ page }) => {
  await page.goto("/systems?share=nosuchlink");
  await expect(page.getByRole("alert").filter({ hasText: "This link does not exist or was withdrawn." })).toBeVisible(SLOW);
  await page.getByRole("link", { name: "Open the two-wheel robot base" }).click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await page.route("**/api/systems/**", (r) => r.abort());
  await page.goto("/systems");
  const again = page.getByRole("button", { name: "Try again" });
  await expect(again).toBeVisible();
  await page.unroute("**/api/systems/**");
  await again.click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
});

test("an address the site does not have is answered in the app's own look", async ({ page }) => {
  expect((await page.goto("/nosuchpage"))!.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "There is no page at this address" })).toBeVisible();
  await page.getByRole("link", { name: "Open FORGE" }).click();
  await expect(page.getByRole("heading", { name: "Change a machine in plain words." })).toBeVisible();
});

test("a shared part being built is not called 'No design yet.'", async ({ page, browser, baseURL }) => {
  await bracket(page);
  await page.getByTestId("share-button").click();
  const url = await page.getByTestId("share-link").inputValue();
  const visitor = await (await browser.newContext({ baseURL })).newPage();
  const release = await hold(visitor, "**/api/build");
  await visitor.goto(url);
  await expect(visitor.getByText("The measurements appear here once the part is built.")).toBeVisible();
  await expect(visitor.getByText("No design yet.")).toHaveCount(0);
  release();
  await expect(visitor.getByText("40.00 × 60.00 × 40.00")).toBeVisible(SLOW);
  await visitor.context().close();
});
