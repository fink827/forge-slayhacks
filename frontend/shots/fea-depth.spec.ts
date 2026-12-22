import { expect, Page, test } from "@playwright/test";
import path from "node:path";

// FEA-depth screenshots from real runs in the real app (no mocks):
//   npx playwright test --config shots.config.ts shots/fea-depth.spec.ts
// → docs/screenshots/21-fea-load-cases.png, 22-vibration-modes.png

const SHOTS = path.resolve(__dirname, "../../docs/screenshots");

async function settle(page: Page, ms = 1500) {
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.waitForTimeout(ms);
}

async function bracketFea(page: Page) {
  await page.goto("/");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "FEA", exact: true }).click();
}

test("21 load cases: a bracket under two loads, with the envelope", async ({ page }) => {
  test.setTimeout(240_000);
  await bracketFea(page);
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByTestId("fea-add-case").click();
  await page.getByRole("button", { name: "Run analysis (2 load cases)" }).click();
  await expect(page.getByTestId("fea-case-table")).toBeVisible({ timeout: 120_000 });
  await page.getByTestId("fea-case-envelope").click();
  await settle(page, 2000);
  await page.screenshot({ path: path.join(SHOTS, "21-fea-load-cases.png") });
});

test("22 vibration: the bracket's first natural frequency and mode shape", async ({ page }) => {
  test.setTimeout(240_000);
  await bracketFea(page);
  await page.getByTestId("fea-kind-modal").click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByTestId("modal-run").click();
  await expect(page.getByTestId("modal-results")).toBeVisible({ timeout: 120_000 });
  await page.getByTestId("modal-animate").uncheck();  // hold the shape at full swing for the picture
  await settle(page, 2000);
  await page.screenshot({ path: path.join(SHOTS, "22-vibration-modes.png") });
});
