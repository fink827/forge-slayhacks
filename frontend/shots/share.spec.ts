import { expect, test } from "@playwright/test";
import path from "node:path";

// Share-link screenshot from the real app (no mocks):
//   npx playwright test --config shots.config.ts shots/share.spec.ts
// → docs/screenshots/31-share-page.png

test("31 a shared design, as someone with the link sees it", async ({ page, browser }) => {
  test.setTimeout(180_000);
  await page.goto("/");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a NEMA 17 motor mount assembly with a 4 mm plate and an 8 mm output shaft 60 mm long.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("share-button").click();
  const url = await page.getByTestId("share-link").inputValue();
  const other = await browser.newContext({ viewport: { width: 1600, height: 960 }, deviceScaleFactor: 2 });
  const visitor = await other.newPage();
  await visitor.goto(url);
  await expect(visitor.getByText("Engineering checks")).toBeVisible({ timeout: 30_000 });
  await visitor.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await visitor.waitForTimeout(2500);
  await visitor.screenshot({ path: path.resolve(__dirname, "../../docs/screenshots/31-share-page.png") });
  await other.close();
});
