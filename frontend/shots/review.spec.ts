import { expect, Page, test } from "@playwright/test";
import path from "node:path";

// Design review (backend/forge/review.py): a wheel with three warnings, before and after "Fix all".
const OUT = path.resolve(__dirname, "../../docs/screenshots");
const shot = (page: Page, name: string) => page.screenshot({ path: path.join(OUT, `${name}.png`) });

async function settle(page: Page, ms = 1500) {
  await page.waitForLoadState("networkidle");
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.waitForTimeout(ms);
}

test("32–33 design review: three warnings, then fixed and re-measured", async ({ page }) => {
  await page.goto("/");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("a 65 mm wheel, 15 mm wide, with an 11 mm round bore and a 1.5 mm web");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible();
  await page.getByTestId("strip-review").click();
  await expect(page.getByTestId("review-card")).toContainText("3 checks need attention: 3 can be fixed now.");
  await settle(page);
  await shot(page, "32-design-review-warnings");

  await page.getByTestId("fix-all").click();
  await expect(page.getByTestId("review-last")).toContainText("→ v2", { timeout: 60_000 });
  await expect(page.getByTestId("review-last")).toContainText(/Print orientation\s*warn\s*pass/);
  await settle(page);
  await shot(page, "33-design-review-fixed");
});
