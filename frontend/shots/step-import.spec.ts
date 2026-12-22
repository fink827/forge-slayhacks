import { expect, test } from "@playwright/test";
import path from "node:path";

// STEP-import screenshots from the real app (no mocks):
//   npx playwright test --config shots.config.ts shots/step-import.spec.ts
// → docs/screenshots/29-step-import.png, 30-adapter-plate-on-import.png

const SHOTS = path.resolve(__dirname, "../../docs/screenshots");

test("29–30 STEP import: recognised bolt pattern, then the plate on the imported motor", async ({ page }) => {
  test.setTimeout(180_000);
  const exported = await page.request.post("/api/export/step?component=Motor", { data: { spec: { template: "motor_mount" } } });
  await page.goto("/");
  await page.getByTestId("step-file").setInputFiles({ name: "nema17-motor.step", mimeType: "model/step", buffer: await exported.body() });
  await expect(page.getByTestId("step-checks")).toBeVisible({ timeout: 60_000 });
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.getByTestId("step-import").scrollIntoViewIfNeeded();
  await page.waitForTimeout(800);
  await page.screenshot({ path: path.join(SHOTS, "29-step-import.png") });
  await page.getByTestId("step-build").click();
  await expect(page.getByTestId("reference-toggle")).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(2500);
  await page.screenshot({ path: path.join(SHOTS, "30-adapter-plate-on-import.png") });
});
