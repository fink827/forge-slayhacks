import { expect, test } from "@playwright/test";

test("a load the sizes were not chosen for: one press runs the strength check", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/parts");
  const box = page.getByPlaceholder(/Say what you want to make/).first();
  await box.fill("a shelf bracket that holds 5 kg");
  await box.press("Enter");
  await expect(page.getByText("The sizes were not chosen for 5 kg.")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Will it hold 5 kg?", exact: true }).first().click();
  await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 120_000 });
});
