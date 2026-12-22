import { expect, Page, test } from "@playwright/test";
import path from "node:path";

// Real-world part screenshots from the real app (no mocks):
//   npx playwright test --config shots.config.ts shots/real-parts.spec.ts
// → docs/screenshots/26-sheet-metal-flat-pattern.png, 27-snap-fit.png, 28-hinge.png

const SHOTS = path.resolve(__dirname, "../../docs/screenshots");

async function settle(page: Page, ms = 1500) {
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.waitForTimeout(ms);
}

async function make(page: Page, text: string) {
  await page.goto("/");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill(text);
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
}

test("26 sheet-metal bracket with its flat pattern", async ({ page }) => {
  await make(page, "Make a sheet metal bracket from 2 mm aluminium, 40 mm and 30 mm flanges, 50 mm wide, with two M4 holes in each flange.");
  await page.getByRole("tab", { name: "Make", exact: true }).click();
  await page.getByTestId("flat-pattern").scrollIntoViewIfNeeded();
  await settle(page, 2000);
  await page.screenshot({ path: path.join(SHOTS, "26-sheet-metal-flat-pattern.png") });
});

test("27 snap-fit clip with its strain check and an ISO 286 fit", async ({ page }) => {
  await make(page, "Make a snap-fit clip 20 mm long, 2 mm thick and 8 mm wide with a 1.5 mm hook in PETG.");
  await page.getByRole("tab", { name: "Analysis" }).click();
  await page.getByTestId("fit-advisor").getByRole("button", { name: "Look up" }).click();
  await expect(page.getByTestId("fit-result")).toBeVisible();
  await page.getByText("Strain during assembly").scrollIntoViewIfNeeded();
  await settle(page, 2000);
  await page.screenshot({ path: path.join(SHOTS, "27-snap-fit.png") });
});

test("28 hinge opened to a right angle", async ({ page }) => {
  await make(page, "Make a hinge 40 mm long with 25 mm leaves, 3 mm thick, 5 knuckles and a 3 mm pin, opened 100 degrees.");
  await page.getByRole("tab", { name: "Analysis" }).click();
  await page.getByTestId("assembly-report").scrollIntoViewIfNeeded();
  await settle(page, 2000);
  await page.screenshot({ path: path.join(SHOTS, "28-hinge.png") });
});
