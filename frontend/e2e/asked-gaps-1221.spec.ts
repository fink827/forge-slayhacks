import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// What a request asks for that the machine does not have (backend/forge/systems/asked.py `lacking`), and what leads when all three
// proposals fail a check (components/systems/SystemsDialogs.tsx ProposalCard, lib/nearest.ts). Ordinary code both. Real backend, builds and
// checks; the model is the scripted stand-in (backend/scripts/llama_stand_in.py), so nothing here says how good the real one is:
//   FORGE_E2E_WEB_PORT=3196 FORGE_E2E_API_PORT=8096 FORGE_E2E_OWN_PORT=8296 npx playwright test asked-gaps-1221
const SLOW = { timeout: 300_000 };
const shot = (page: Page, name: string) => (process.env.SHOTS ? page.screenshot({ path: `${process.env.SHOTS}/${name}.png` }) : Promise.resolve());
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const axe = async (page: Page, where: string) => {
  const { violations } = await new AxeBuilder({ page }).include(where).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
};
async function ask(page: Page, words: string) {
  await page.goto("/systems");
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("own-request").fill(words);
  await page.getByTestId("own-go").click();
}

test.describe("with the stand-in", () => {
  test.skip(!process.env.FORGE_E2E_OWN_PORT, "needs FORGE_E2E_OWN_PORT");
  test.setTimeout(600_000);

  for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    test(`${size.width} px: a gripper asked for at the end, none there: the page says so before the checks`, async ({ page }) => {
      await page.setViewportSize(size);
      await ask(page, `A NEMA 17 motor on an L-bracket with a gripper at the end of its shaft, seen at ${size.width} px.`);
      const lead = page.getByTestId("sys-not-asked");
      await expect(lead.getByTestId("sys-missing-lead")).toHaveText("You asked for a gripper. This machine has no gripper.", SLOW);
      const missing = page.getByTestId("sys-asked-missing");
      await expect(missing).toContainText("a gripper");
      await expect(missing).toContainText("gripper: not in this machine");
      await expect(page.getByTestId("sys-asked-summary")).toContainText("1 thing you asked for is not in this machine.");
      await expect(page.getByTestId("sys-asked-summary")).not.toContainText("Measuring");
      await expect(page.getByTestId("sys-unconfirmed")).toHaveCount(0);            // what leads is the missing part, not "can't confirm"
      const card = await page.getByTestId("sys-proposal").innerText();
      expect(card.indexOf("This machine has no gripper")).toBeLessThan(card.indexOf("Designed by"));
      expect(await sideScroll(page)).toBe(0);
      await axe(page, "[data-testid=sys-proposal]");
      await lead.scrollIntoViewIfNeeded();
      await shot(page, `missing-gripper-${size.width}`);
    });
  }

  test("a part FORGE has none of is named with what FORGE lacks, in FORGE's own words", async ({ page }) => {
    await ask(page, "A two-wheel robot base with a camera on top, 80 mm wheels.");
    const missing = page.getByTestId("sys-asked-missing");
    await expect(missing).toContainText("camera: not in this machine", SLOW);
    await expect(missing).toContainText("FORGE can't make this part. It has no sensors or cameras");
    await expect(page.getByTestId("sys-missing-lead")).toHaveText("You asked for a camera. FORGE has no such part.");
    await shot(page, "missing-camera-1440");
  });

  test("a request that says no gripper, or has what it asks for, names nothing missing", async ({ page }) => {
    await ask(page, "A NEMA 17 motor on an L-bracket above a 120 x 80 mm base plate, with a 50 mm wheel on its shaft.");
    await expect(page.getByTestId("sys-asked-summary")).not.toContainText("Measuring", SLOW);
    await expect(page.getByTestId("sys-asked")).toContainText("All 3 numbers match.");
    await expect(page.getByTestId("sys-asked-missing")).toHaveCount(0);
    await expect(page.getByTestId("sys-missing-lead")).toHaveCount(0);
  });

  for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    test(`${size.width} px: three failed proposals: the nearest machine that passes leads, the failed one is one click away`, async ({ page }) => {
      await page.setViewportSize(size);
      await ask(page, `A wobbly robot base that drives on two wheels, seen at ${size.width} px`);
      const instead = page.getByTestId("sys-instead");
      await expect(instead).toContainText("This is not what you asked for.", SLOW);
      await expect(instead).toContainText("none of its proposals passes every check");
      await expect(instead).toContainText("the nearest machine it has designed that passes");
      await expect(page.getByTestId("sys-proposal")).toContainText("You asked for");
      await expect(page.getByTestId("sys-proposal")).toContainText("A wobbly robot base that drives on two wheels");
      // on screen: a machine of the wall, every check of it passes; and no measuring that never ends
      await expect(page).toHaveURL(/\/systems\?made=/);
      await expect(page.getByTestId("sys-checks-pill")).not.toContainText("fail");
      await expect(page.getByText("Measuring the machine against that")).toHaveCount(0);
      expect(await sideScroll(page)).toBe(0);
      await axe(page, "[data-testid=sys-proposal]");
      await instead.scrollIntoViewIfNeeded();
      await shot(page, `failed-leads-${size.width}`);

      // one click: the attempt that failed, as it was, with its own measuring finished and the machine that works beside it
      await page.getByTestId("sys-instead-failed").click();
      await expect(page.getByTestId("sys-instead")).toHaveCount(0);
      await expect(page.getByTestId("sys-proposal")).toContainText("None of its 3 proposals passes every check", SLOW);
      await expect(page.getByTestId("sys-proposal-close")).toContainText("This one is close and passes: open it");
      await expect(page.getByTestId("sys-checks-pill")).toContainText("fail");
      await expect(page.getByTestId("sys-asked-summary")).not.toContainText("Measuring", { timeout: 60_000 });
      await shot(page, `failed-attempt-${size.width}`);
    });
  }
});
