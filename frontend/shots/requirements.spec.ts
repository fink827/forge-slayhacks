import { expect, Page, test } from "@playwright/test";
import path from "node:path";

// The Requirements tab and the solver, from the real app (no mocks, no AI model):
//   npx playwright test --config shots.config.ts shots/requirements.spec.ts
// → docs/screenshots/35-requirements.png, 36-requirements-met.png (the solver takes minutes)

const shot = (page: Page, name: string) => page.screenshot({ path: path.resolve(__dirname, `../../docs/screenshots/${name}.png`) });
const say = async (page: Page, text: string) => {
  const box = page.getByPlaceholder(/Describe a/).first();
  await box.fill(text);
  await box.press("Enter");
};

test("35–36 requirements: a mixed table, then “Meet the requirements”", async ({ page }) => {
  test.setTimeout(1_200_000);
  await page.goto("/");
  await say(page, "L bracket 60x40 mm in PETG");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await say(page, "it must hold 8 kg with a safety factor of 2, weigh under 12 g and fit in 80 x 60 x 60 mm");
  await page.getByRole("button", { name: "Open Requirements" }).click();
  await page.getByTestId("check-strength").click();
  await expect(page.getByTestId("req-load.min_safety_factor")).not.toHaveAttribute("data-status", "unchecked", { timeout: 300_000 });
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.waitForTimeout(2000);
  await shot(page, "35-requirements");
  await page.getByTestId("solve").click();
  await expect(page.getByTestId("solve-keep")).toBeVisible({ timeout: 900_000 });
  await page.getByTestId("solve-card").scrollIntoViewIfNeeded();
  await page.waitForTimeout(2000);
  await shot(page, "36-requirements-met");
});
