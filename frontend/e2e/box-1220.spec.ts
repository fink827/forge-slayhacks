import { expect, test, type Page } from "@playwright/test";

// A machine of one part, as round five makes "a box with a lid": the page counts one part, the change it suggests names the box in
// the singular, and its parts list has the screws the lid takes. Real backend, builds and checks; the model is the scripted stand-in (backend/scripts/llama_stand_in.py), so nothing here
// says how good the real one is:
//   FORGE_E2E_WEB_PORT=3098 FORGE_E2E_API_PORT=8098 FORGE_E2E_OWN_PORT=8198 npx playwright test box-1220
const SLOW = { timeout: 300_000 };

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

  test("a box with a lid is 1 part, and the change offered is to make the box, not the boxs, from aluminium", async ({ page }) => {
    await ask(page, "a box with a lid");
    await page.getByTestId("own-part-machine").click();          // FORGE's rules offer the one-part enclosure first: ask the model for a machine
    await expect(page.getByTestId("sys-name")).toHaveText("Box with a screwed-on lid", SLOW);
    const summary = page.getByTestId("sys-summary");
    await expect(summary.getByText(/^1 part$/)).toBeVisible(SLOW);
    await expect(summary).not.toContainText("1 parts");
    const ideas = page.getByTestId("say-ideas");
    await expect(ideas).toContainText("Make the box from aluminium", SLOW);
    await expect(ideas).not.toContainText("boxs");

    // the parts list has the four screws the lid takes, by the rule the build package lists them by (2026-12-21), and names the lid
    await page.getByTestId("sys-tab-bom").click();
    const bom = page.getByTestId("sys-bom");
    await expect(bom).toContainText("Screws, chosen by FORGE · 4");
    const screws = page.getByTestId("sys-part-screw_box/lid1");
    await expect(screws).toHaveText("ISO 4762 M3×8");
    await expect(bom.getByTestId("sys-bom-of")).toHaveText("For Box");
    await expect(bom).toContainText("Box: Lid");
    await expect(bom).not.toContainText("box_lid");
    await screws.click();                                          // picks the box the screws go into
    await expect(page.getByTestId("sys-part-panel")).toContainText("Box");
  });
});
