import { expect, Page, test } from "@playwright/test";
import path from "node:path";

// Assembly screenshots from the real app (no mocks):
//   npx playwright test --config shots.config.ts shots/assembly.spec.ts
// → docs/screenshots/23-assembly-mates.png, 24-assembly-exploded.png, 25-assembly-clash.png

const SHOTS = path.resolve(__dirname, "../../docs/screenshots");

async function settle(page: Page, ms = 1500) {
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.waitForTimeout(ms);
}

test("23–25 motor-mount assembly: mates, exploded view, a deliberate clash", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto("/");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a NEMA 17 motor mount assembly with a 4 mm plate and an 8 mm output shaft 60 mm long.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Analysis" }).click();
  await page.getByTestId("assembly-report").scrollIntoViewIfNeeded();
  await settle(page, 2000);
  await page.screenshot({ path: path.join(SHOTS, "23-assembly-mates.png") });

  await page.getByTestId("explode-slider").fill("1");
  await settle(page, 1500);
  await page.screenshot({ path: path.join(SHOTS, "24-assembly-exploded.png") });
  await page.getByTestId("explode-slider").fill("0");

  await page.getByRole("tab", { name: "Params" }).click();
  const len = page.locator("div.grid", { has: page.getByText("Motor screw length", { exact: true }) }).locator("input").first();
  await len.fill("12");
  await len.press("Enter");
  await expect(page.getByText("v2", { exact: true })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Analysis" }).click();
  await page.getByTestId("assembly-report").scrollIntoViewIfNeeded();
  await page.getByRole("button", { name: "X-ray" }).click();
  await settle(page, 2000);
  await page.screenshot({ path: path.join(SHOTS, "25-assembly-clash.png") });
});
