import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// FORGE's own small model in the New box of /systems (backend/forge/systems/own.py). Real backend, real builds and checks; the model
// itself is a scripted stand-in (backend/scripts/llama_stand_in.py), so nothing here says how good the real one is:
//   FORGE_E2E_WEB_PORT=3098 FORGE_E2E_API_PORT=8098 FORGE_E2E_OWN_PORT=8198 npx playwright test own-model
const ON = !!process.env.FORGE_E2E_OWN_PORT;
const SLOW = { timeout: 300_000 };
const sideScroll = (page: Page) => page.evaluate(() => {
  const d = document.querySelector("dialog");
  return Math.max(document.documentElement.scrollWidth - document.documentElement.clientWidth, d ? d.scrollWidth - d.clientWidth : 0);
});
const openNew = async (page: Page) => {
  await page.goto("/systems");
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await page.getByTestId("sys-new-button").click();
  await expect(page.getByTestId("sys-new")).toBeVisible();
};
const axe = async (page: Page, where = "dialog") => {
  const { violations } = await new AxeBuilder({ page }).include(where).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
};

test.describe("without the model", () => {
  test.skip(ON, "the stand-in is on");
  test("the New box is as it was: nothing offers a model, and a visitor's key comes first", async ({ page }) => {
    const status = page.waitForResponse((r) => r.url().endsWith("/api/systems/own"));
    await openNew(page);
    expect(await (await status).json()).toEqual({ available: false });
    await expect(page.getByTestId("own-model")).toHaveCount(0);
    await expect(page.getByTestId("sys-bigger")).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Describe the machine" })).toBeVisible();
    await expect(page.getByTestId("sys-request")).toBeVisible();
  });
});

test.describe("with the stand-in", () => {
  test.skip(!ON, "needs FORGE_E2E_OWN_PORT");
  test.setTimeout(600_000);

  for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }])
    test(`${size.width} px: an example by keyboard, a failure FORGE sends back, then the machine beside what was asked`, async ({ page }) => {
      await page.setViewportSize(size);
      await openNew(page);
      const box = page.getByTestId("own-model");
      await expect(box).toContainText("No key needed.");
      await expect(box).toContainText("it can be wrong");
      await expect(box).toContainText("Those checks are ordinary code, not AI.");
      await expect(box).not.toContainText("%");                       // no accuracy figure until one is measured
      await expect(page.getByTestId("sys-request")).toBeHidden();      // the bigger model is one step away
      await expect(page.getByTestId("own-go")).toBeDisabled();
      expect(await sideScroll(page)).toBe(0);
      await axe(page);

      let keyless = true;
      page.on("request", (r) => { if (r.url().endsWith("/api/systems/own") && Object.keys(r.headers()).some((h) => /llm|anthropic/.test(h))) keyless = false; });
      await box.getByRole("button", { name: /^Gear reduction/ }).focus();
      await page.keyboard.press("Enter");
      const request = page.getByTestId("own-request");
      await expect(request).toHaveValue(/18-tooth pinion/);
      await expect(request).toBeFocused();
      await page.keyboard.press("End");
      await page.keyboard.type(` Seen at ${size.width} px.`);          // not the same request twice: that one would be answered from memory
      await page.keyboard.press("Enter");
      await expect(page.getByTestId("own-go")).toHaveText("Stop");
      const steps = page.getByTestId("own-progress");
      await expect(steps).toContainText("Proposal 1 of 3: the model is writing it");
      await expect(steps).toContainText("Proposal 1 of 3: FORGE is building and checking it", SLOW);
      await expect(steps).toContainText("Proposal 1 of 3: built, but FORGE's checks fail", SLOW);
      await expect(steps).toContainText("Interference between parts");
      await expect(page.getByTestId("own-said")).toContainText("Proposal 1: built, but FORGE's checks fail. Proposal 2 of 3:");
      expect(await sideScroll(page)).toBe(0);
      await axe(page);

      const card = page.getByTestId("sys-proposal");
      await expect(card).toContainText("Designed by FORGE's own AI model, which can be wrong. Built and checked by FORGE's code.", SLOW);
      await expect(card).toContainText("stand-in, not a model; built and checked by FORGE");
      await expect(card).toContainText("Accepted on proposal 2 of 2.");
      await expect(card).toContainText("No key was used.");
      await expect(card.getByTestId("sys-asked").locator("tbody tr", { hasText: "64-tooth" })).toHaveAttribute("data-status", "matches", SLOW);
      await expect(page.getByTestId("sys-new")).toHaveCount(0);
      expect(keyless).toBe(true);
      expect(await sideScroll(page)).toBe(0);
    });

  for (const size of [{ width: 1211, height: 908 }, { width: 390, height: 844 }])
    test(`${size.width} px: one part typed into the front page's box is offered at once, and Enter makes it`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto("/");
      const request = page.getByTestId("own-request"), offer = page.getByTestId("own-part");
      await request.fill("a phone stand");
      await request.press("Enter");
      await expect(offer).toContainText("Phone stand: that is one part.");
      await expect(page.getByTestId("own-part-make")).toBeFocused();
      await expect(page.getByTestId("own-part-make")).toBeInViewport();
      await expect(page.getByTestId("own-progress")).toHaveCount(0);      // the model was not asked
      expect(await sideScroll(page)).toBe(0);
      await axe(page, "[data-testid=own-model]");
      await request.fill("a phone stand, please");                        // other words: the offer is gone
      await expect(offer).toHaveCount(0);
      await request.press("Enter");
      await page.getByTestId("own-part-machine").click();
      await expect(page.getByTestId("own-progress")).toContainText("Proposal 1 of 3");
      await page.getByTestId("own-go").click();
      await request.press("Enter");
      await expect(page.getByTestId("own-part-make")).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(/\/parts/);
      await expect(page.getByText("Phone stand").first()).toBeVisible(SLOW);
    });

  test("on the front page a request turned down shows the closest machines, and one opens", async ({ page }) => {
    await page.setViewportSize({ width: 1211, height: 908 });
    await page.goto("/");
    const request = page.getByTestId("own-request");
    await expect(request).toBeVisible();
    await request.fill("A toy car driven by a clock spring");
    await request.press("Enter");
    const near = page.getByTestId("own-closest");
    await expect(near.getByRole("link")).toHaveCount(3, SLOW);
    expect(await sideScroll(page)).toBe(0);
    await axe(page, "[data-testid=own-model]");
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/declined-1211.png` });
    await page.setViewportSize({ width: 390, height: 844 });
    await near.scrollIntoViewIfNeeded();
    expect(await sideScroll(page)).toBe(0);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/declined-390.png` });
    await near.getByRole("link").first().click();
    await expect(page).toHaveURL(/\/systems\?made=/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Two-wheel robot base", SLOW);
  });

  test("it can be stopped, it can decline, and text FORGE can't read ends without a machine", async ({ page }) => {
    await openNew(page);
    const request = page.getByTestId("own-request"), go = page.getByTestId("own-go");
    await request.fill("A toy car driven by a clock spring");
    await go.click();
    await expect(page.getByTestId("own-declined")).toContainText("FORGE has no springs", SLOW);
    await expect(page.getByTestId("own-declined")).toContainText("It can be wrong");
    // a "no" leads somewhere: a car is nearest to a robot base
    const near = page.getByTestId("own-closest");
    await expect(near).toContainText("The closest it has designed:");
    await expect(near.getByRole("link")).toHaveCount(3);
    await expect(near.getByRole("link").first()).toHaveText("Two-wheel robot base");
    await request.fill("Some nonsense that can't be built");
    await go.click();
    await expect(page.getByTestId("own-error")).toContainText("FORGE could not build a machine from what it wrote", SLOW);
    await expect(page.getByTestId("own-progress").getByRole("listitem")).toHaveCount(3);
    await page.getByTestId("own-model").getByRole("button", { name: /^Robot base/ }).click();
    await expect(page.getByTestId("own-progress")).toHaveCount(0);
    await go.click();
    await expect(go).toHaveText("Stop");
    await go.click();
    await expect(go).toHaveText("Build it");
    await expect(go).toBeFocused();
    await expect(page.getByTestId("own-said")).toHaveText("Stopped. Nothing was changed.");
    // the bigger model with a visitor's own key and the recorded runs are still there
    await page.getByTestId("sys-bigger").locator("summary").click();
    await expect(page.getByTestId("sys-request")).toBeVisible();
    await expect(page.getByTestId("sys-design")).toBeDisabled();
    await expect(page.getByTestId("sys-recorded-open")).toBeVisible();
  });

  test("a full line and a server that went away are said in words, and the next visitor is not offered it", async ({ page }) => {
    await openNew(page);
    await page.route("**/api/systems/own", (route) => route.request().method() === "POST"
      ? route.fulfill({ status: 503, json: { detail: "FORGE's own model is busy: it works on one request at a time, and 3 more are waiting." } })
      : route.fulfill({ json: { available: false } }));
    await page.getByTestId("own-request").fill("A two-wheel robot base");
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("own-error")).toContainText("is busy");
    await page.getByRole("button", { name: "Close" }).click();
    await page.getByTestId("sys-new-button").click();
    await expect(page.getByTestId("own-model")).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Describe the machine" })).toBeVisible();
  });
});
