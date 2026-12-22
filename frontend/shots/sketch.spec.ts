import { expect, test } from "@playwright/test";
import path from "node:path";

// Start from a sketch, with the keyless example (a recorded model answer; the form and the build are live):
//   npx playwright test --config shots.config.ts shots/sketch.spec.ts
// → docs/screenshots/37-sketch-to-cad.png

test("37 sketch to CAD: the sketch beside the values to confirm", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Start from a sketch" }).click();
  await page.getByTestId("sketch-example").click();
  await page.getByRole("button", { name: "Confirm Outside Ø", exact: true }).click();
  await page.getByRole("button", { name: "Confirm Thickness", exact: true }).click();
  await page.getByTestId("sketch-card").evaluate((el) => el.scrollIntoView({ block: "start" }));
  await expect(page.getByTestId("sketch-recorded")).toBeInViewport({ ratio: 1 });  // the label belongs in the picture
  await expect(page.getByTestId("sketch-build")).toHaveText("4 values left to confirm");
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.resolve(__dirname, "../../docs/screenshots/37-sketch-to-cad.png") });
});
