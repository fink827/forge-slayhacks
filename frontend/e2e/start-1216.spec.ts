import { expect, test, type Page } from "@playwright/test";

// The start screen's picture tiles and its way in to a recorded run of the Systems Architect (2026-12-16). Real backend
// without a key, no mocks: a tile's click is a live request, and the recording is built and checked again by today's code.
test.setTimeout(300_000);
const SLOW = { timeout: 120_000 };
const PHONE = { width: 375, height: 812 };
const SIZES = [{ width: 1440, height: 900 }, { width: 1280, height: 800 }, { width: 768, height: 1024 }, PHONE];
const TILES = ["phone-stand", "bracket", "gear", "box", "wheel", "hook"];
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const start = async (page: Page) => {
  await page.goto("/parts");
  await expect(page.getByText("Or start from a template")).toBeVisible();
};

test("at every size the request box and all six tiles are on the first screen, with the box first", async ({ page }) => {
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await start(page);
    const box = (await page.locator("[data-landing] textarea").boundingBox())!;
    expect(box.y, `${size.width}: the box is on screen`).toBeGreaterThan(0);
    expect(box.y + box.height, `${size.width}: the box is on screen`).toBeLessThan(size.height);
    await expect(page.locator("[data-landing] textarea")).toBeFocused();
    await expect(page.getByTestId("start-tiles").getByRole("listitem")).toHaveCount(TILES.length);
    for (const id of TILES) {
      const t = (await page.getByTestId(`tile-${id}`).boundingBox())!;
      expect(t.y, `${size.width}: ${id} is under the box`).toBeGreaterThan(box.y + box.height);
      expect(t.y + t.height, `${size.width}: ${id} is on the first screen`).toBeLessThanOrEqual(size.height);
      expect(t.x).toBeGreaterThanOrEqual(0);
      expect(t.x + t.width).toBeLessThanOrEqual(size.width);
    }
    // the recorded run is offered by name, and never as anything but a recording
    await expect(page.getByTestId("open-recorded")).toHaveText("See how an AI designed an assembly" + "recorded");
    expect(await sideScroll(page)).toBe(0);
  }
});

test("the pictures are small files of a fixed size with alt text, and the page does not move when they arrive", async ({ page }) => {
  // every picture is held back: the page is laid out without them first
  let release = () => {};
  const gate = new Promise<void>((r) => { release = r; });
  const sizes: Record<string, number> = {};
  await page.route("**/start/*.webp", async (route) => {
    const r = await route.fetch();
    sizes[new URL(route.request().url()).pathname] = (await r.body()).length;
    await gate;
    await route.fulfill({ response: r });
  });
  await page.goto("/parts", { waitUntil: "domcontentloaded" });   // "load" would wait for the pictures
  await expect(page.getByText("Or start from a template")).toBeVisible();
  await expect(page.getByTestId("everyday-list")).toBeVisible();   // its own request: the first heading is the list's only once it is there
  const where = () => page.evaluate(() => ["[data-testid='start-tiles']", "[data-testid='open-recorded']", "[data-landing] h2"].map((q) => {
    const r = document.querySelector(q)!.getBoundingClientRect();
    return [Math.round(r.y), Math.round(r.height)];
  }));
  const before = await where();
  release();
  const imgs = page.getByTestId("start-tiles").locator("img");
  await expect(imgs).toHaveCount(TILES.length);
  await expect.poll(() => imgs.evaluateAll((all) => all.every((i) => (i as HTMLImageElement).complete && (i as HTMLImageElement).naturalWidth === 480))).toBe(true);
  expect(await where()).toEqual(before);
  for (const id of TILES) {
    const img = page.getByTestId(`tile-${id}`).locator("img");
    await expect(img).toHaveAttribute("width", "240");
    await expect(img).toHaveAttribute("height", "180");
    expect((await img.getAttribute("alt"))!.length, `${id}: alt text`).toBeGreaterThan(20);
    expect(sizes[`/start/${id}.webp`], `${id}: a small file`).toBeLessThan(20_000);
  }
  expect(Object.values(sizes).reduce((a, b) => a + b, 0)).toBeLessThan(90_000);
  // the name a screen reader gets starts with the words on the tile and says what the click does
  await expect(page.getByRole("button", { name: /^Phone stand: sends the request “A phone stand”$/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Wheel: sends the request for a 65 mm wheel/ })).toBeVisible();
});

test("a part tile sends its request live: by mouse the phone stand, by keyboard the gear", async ({ page }) => {
  await start(page);
  let chats = 0;
  page.on("request", (r) => { if (/\/api\/projects\/[^/]+\/chat/.test(r.url())) chats++; });
  await page.getByTestId("tile-phone-stand").click();
  await expect(page.getByLabel("Design name")).toHaveValue("Phone stand", SLOW);
  await expect(page.locator("canvas[data-view-ready]")).toBeVisible(SLOW);
  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log).toContainText("A phone stand");                       // the request is in the conversation, as if typed
  await expect(page.getByText("Rule-based parser", { exact: true })).toBeVisible();   // and answered by the offline parser, said as that
  expect(chats).toBe(1);
  await page.evaluate(() => localStorage.clear());
  await start(page);
  await page.getByTestId("tile-gear").focus();
  await expect(page.getByTestId("tile-gear")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Design name")).toHaveValue("Spur / Helical Gear", SLOW);
  expect(chats).toBe(2);
});

test("on a phone the bracket and the box tiles build their parts", async ({ page }) => {
  await page.setViewportSize(PHONE);
  for (const [id, name] of [["bracket", "L-Bracket"], ["box", "Electronics Enclosure"]]) {
    await page.evaluate(() => localStorage.clear()).catch(() => undefined);
    await start(page);
    await page.getByTestId(`tile-${id}`).tap().catch(() => page.getByTestId(`tile-${id}`).click());
    await expect(page.getByLabel("Design name")).toHaveValue(name, SLOW);
    await expect(page.locator("canvas[data-view-ready]")).toBeVisible(SLOW);
    expect(await sideScroll(page)).toBe(0);
  }
});

for (const size of [SIZES[0], PHONE]) {
  test(`${size.width} px: Machines in the header opens the robot base, and the refused change is asked of the server and refused`, async ({ page }) => {
    await page.setViewportSize(size);
    await start(page);
    await page.getByTestId("site-nav").getByRole("link", { name: "Machines" }).click();
    await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
    await expect(page.getByTestId("sys-checks-pill")).toContainText("checks pass", SLOW);
    await expect(page.getByTestId("sys-change")).toHaveCount(0);            // opening it changes nothing
    let asked = 0;
    page.on("request", (r) => { if (r.url().endsWith("/api/systems/change")) asked++; });
    await page.goto("/systems?try=narrow-deck");
    const card = page.getByTestId("sys-change");
    await expect(card).toContainText("Change refused; nothing was changed", SLOW);
    await expect(card).toBeInViewport();
    expect(asked, "the refusal is the server's answer to a live request").toBe(1);
    await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base");
    await expect(page.locator("#sys-width")).not.toHaveValue("40");         // the deck is as it was
    await expect(page.getByTestId("sys-checks-pill")).toContainText("checks pass");
    expect(await sideScroll(page)).toBe(0);
  });

  test(`${size.width} px: the recorded AI run opens from the start screen, is marked as a recording throughout, and its proposal passes today's checks`, async ({ page }) => {
    await page.setViewportSize(size);
    let model = 0;                                                          // no model is asked, and no key is needed
    page.on("request", (r) => { if (r.url().includes("/api/systems/architect")) model++; });
    await start(page);
    await page.getByTestId("open-recorded").click();
    const box = page.getByTestId("sys-new"), rec = page.getByTestId("sys-recorded");
    await expect(box.getByRole("heading", { name: "An AI designing an assembly: a recording" })).toBeVisible(SLOW);
    await expect(page.getByTestId("sys-recorded-intro")).toContainText("Replayed here: the request, the proposals and FORGE's answers of that day. Computed now: the build and today's checks.");
    await expect(rec).toContainText("A recording, not a live run");
    await expect(rec).toContainText("Saved on 9 December 2026 from Google Gemini (gemini-3.5-flash-lite)");
    await expect(rec).toContainText("h2_inspection_bridge");
    await expect(rec).toContainText("5 of the 13, this one among them");
    await expect(rec).toContainText("a grader written after the outputs were seen");
    await expect(rec).toContainText("Nothing is sent to a model now");
    await expect(rec).toContainText("I need a freestanding inspection bridge.");
    // the day's answers, dated and in the past tense: FORGE refused two proposals before it accepted the third
    const tries = page.getByTestId("sys-recorded-attempts").locator("li");
    await expect(tries).toHaveCount(3);
    await expect(tries.nth(0)).toContainText("Proposal 1, on 9 December 2026: built, but FORGE's checks failed");
    await expect(tries.nth(1)).toContainText("Proposal 2, on 9 December 2026: FORGE could not build it");
    await expect(tries.nth(2)).toContainText("Proposal 3, on 9 December 2026: built, no check failed");
    // today's verdict is computed now, by FORGE alone
    const today = page.getByTestId("sys-recorded-today");
    await expect(today).toContainText("It passed on 9 December 2026. Today's code agrees: built again just now, proposal 3 fails none of today's 3 checks.", SLOW);
    await expect(box.getByTestId("sys-request")).toHaveCount(0);            // the box is about the recording; the rest is one press away
    expect(await sideScroll(page)).toBe(0);
    await page.getByTestId("sys-recorded-build").click();
    await expect(page.getByTestId("sys-name")).toHaveText("Inspection bridge", SLOW);
    const card = page.getByTestId("sys-proposal");
    await expect(card).toContainText("Recording of 9 December 2026, not a live run");
    await expect(card).toContainText("Proposed by Google Gemini · gemini-3.5-flash-lite; built and checked by FORGE again now");
    await expect(page.getByTestId("sys-proposal-recorded")).toContainText("Not a live run: the model was not asked now.");
    await expect(page.getByTestId("sys-proposal-recorded")).toContainText("Built again just now, the same specification fails no check.");
    await expect(card).not.toContainText("of your key");
    await expect(page.getByTestId("sys-checks-pill")).toContainText("All 3 checks pass");
    expect(model).toBe(0);
  });
}

test("the recording's box still leads to everything else: a live run with a key, the examples, the other recording", async ({ page }) => {
  await page.goto("/systems?recorded=h2_inspection_bridge");
  await expect(page.getByTestId("sys-recorded")).toContainText("A recording, not a live run", SLOW);
  await page.getByTestId("sys-recorded-more").click();
  await expect(page.getByRole("heading", { name: "New machine" })).toBeVisible();
  // with FORGE's own model on the server, the key box is folded under "Use a bigger model, with your own key" (the box asked
  // the server which when the recording opened it): opened as a visitor with a key would
  const bigger = page.getByTestId("sys-bigger");
  if (await bigger.count() && !(await bigger.evaluate((d) => (d as HTMLDetailsElement).open))) await bigger.locator("summary").click();
  await expect(page.getByTestId("sys-request")).toBeVisible();
  await expect(page.getByTestId("sys-design")).toBeDisabled();              // no key: no live run
  await expect(page.getByTestId("sys-open-example")).toBeVisible();
  await expect(page.getByTestId("sys-recorded")).toContainText("h2_inspection_bridge");   // the recording stays open
  // closed and opened again from the page's own button, the box is the usual one, with both recordings on offer
  await page.getByTestId("sys-new").getByRole("button", { name: "Close" }).click();
  await page.getByTestId("sys-new-button").click();
  await expect(page.getByRole("heading", { name: "New machine" })).toBeVisible();
  await expect(page.getByTestId("sys-recorded-open")).toBeVisible();
  await expect(page.getByTestId("sys-recorded-open-gears")).toHaveText("Another recording: a gear reduction that passed on its day and fails a check FORGE has added since");
  // an address with a recording nobody has opens the robot base as usual
  await page.goto("/systems?recorded=nosuchrun");
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await expect(page.getByTestId("sys-new")).toHaveCount(0);
});
