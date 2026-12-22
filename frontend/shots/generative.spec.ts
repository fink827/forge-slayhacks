import { expect, Page, test } from "@playwright/test";
import path from "node:path";

// Generative-design screenshots, from a real run in the real app (no mocks):
//   npx playwright test --config shots.config.ts shots/generative.spec.ts
// → docs/screenshots/18…20-*.png (Devpost set) and docs/evidence/generative/ui-*.png

const SHOTS = path.resolve(__dirname, "../../docs/screenshots");
const EVIDENCE = path.resolve(__dirname, "../../docs/evidence/generative");

async function settle(page: Page, ms = 1500) {
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.waitForTimeout(ms);
}
async function shot(page: Page, name: string, evidence: string) {
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
  await page.screenshot({ path: path.join(EVIDENCE, `${evidence}.png`) });
}

test("18–20 generative design: a bracket grows into its bounding box, verified by FEA", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "FEA", exact: true }).click();
  await page.getByTestId("fea-mode-generate").click();
  await page.getByTestId("gen-panel").getByRole("button", { name: "Suggest" }).click();
  await expect(page.getByTestId("gen-run")).toBeEnabled();
  await page.getByTestId("gen-domain-bbox").click();
  await page.getByTestId("gen-res-fast").click();
  await page.getByTestId("gen-run").click();

  // live: the shape forming, about a third of the way through
  await expect(page.getByTestId("gen-iter")).toHaveText(/^iteration (3[5-9]|[4-9]\d|\d{3})$/, { timeout: 300_000 });
  await settle(page, 400);
  await shot(page, "18-generative-design-live", "ui-live");

  await expect(page.getByTestId("gen-result")).toBeVisible({ timeout: 600_000 });
  await settle(page, 2500);
  await shot(page, "19-generative-design-result", "ui-result");

  await page.getByTestId("gen-view-both").click();
  await page.getByTestId("gen-stress").check();
  await page.getByTestId("gen-verified").scrollIntoViewIfNeeded();
  await settle(page, 2000);
  await shot(page, "20-generative-design-verified", "ui-verified");
});
