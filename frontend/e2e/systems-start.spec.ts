import { expect, test } from "@playwright/test";
import { pickPart } from "./helpers";

test.beforeEach(async ({ page }) => {
  await page.route("**/api/systems/architect", async (route) => {
    await route.abort();
    throw new Error("The starter must not call the Systems Architect.");
  });
  await page.goto("/systems");
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", { timeout: 60_000 });
});

test("start a single plate, edit it, save and reopen it, then download its verified STEP", async ({ page }) => {
  test.setTimeout(240_000);
  const name = page.getByTestId("sys-name");
  const openNew = page.getByTestId("sys-new-button");
  const dialog = page.getByTestId("sys-new");
  const save = page.getByTestId("sys-save");
  const saved = page.getByTestId("sys-saved");

  await save.click();
  await expect(saved).toHaveText("saved · version 1");
  await expect(page).toHaveURL(/\/systems\?id=/);
  await openNew.click();
  await expect(dialog.getByText("Single-part starter, no AI needed", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "Start with a mounting plate" }).click();
  await expect(name).toHaveText("Mounting plate");
  await expect(page).toHaveURL(/\/systems$/);
  await expect(saved).toHaveCount(0);

  const plate = page.getByTestId("sys-part-plate");
  const length = page.locator("#sys-length");
  await page.getByTestId("sys-tab-bom").click();
  await expect(page.getByTestId("sys-parts").getByRole("button")).toHaveCount(1);
  const fixedPart = page.locator('dt:has-text("Fixed part") + dd');
  await page.getByTestId("sys-tab-part").click();
  await page.getByTestId("sys-details").locator("summary").click();
  await expect(fixedPart).toHaveText("Mounting plate");
  await page.getByTestId("sys-tab-bom").click();
  await plate.click();
  await expect(length).toHaveValue("100");
  await length.fill("120");
  await length.press("Tab");
  await expect(page.getByTestId("sys-change")).toContainText("Change applied");
  await expect(saved).toHaveCount(0);
  await save.click();
  await expect(saved).toHaveText("saved · version 1");

  await openNew.click();
  await dialog.getByTestId("sys-open-example").click();
  await expect(name).toHaveText("Two-wheel robot base");
  await openNew.click();
  await dialog.getByRole("button", { name: /^Mounting plate saved · version 1/ }).click();
  await expect(name).toHaveText("Mounting plate");
  await expect(saved).toHaveText("saved · version 1");
  await page.getByTestId("sys-tab-bom").click();
  await expect(page.getByTestId("sys-parts").getByRole("button")).toHaveCount(1);
  await page.getByTestId("sys-tab-part").click();
  await page.getByTestId("sys-details").locator("summary").click();
  await expect(fixedPart).toHaveText("Mounting plate");
  await page.getByTestId("sys-tab-bom").click();
  await plate.click();
  await expect(length).toHaveValue("120");

  const [download, response] = await Promise.all([
    page.waitForEvent("download"),
    page.waitForResponse((r) => r.url().endsWith("/api/systems/export/part/step?part=plate")),
    page.getByTestId("sys-part-step").click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/\.step$/);
  expect(await download.failure()).toBeNull();
  expect(JSON.parse(response.headers()["x-forge-verification"])).toMatchObject({ ok: true });
  await expect(page.getByTestId("sys-file")).toContainText("FORGE read it back before sending");
});

test("a refused starter build leaves the open saved system in place", async ({ page }) => {
  await page.getByTestId("sys-save").click();
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 1");
  const address = page.url();
  await pickPart(page, "deck");
  await expect(page.locator("#sys-length")).toHaveValue("170");

  await page.route("**/api/systems/build", (route) => route.fulfill({
    status: 422,
    json: { error: "The mounting plate could not be built.", errors: ["Plate geometry was refused."] },
  }), { times: 1 });
  await page.getByTestId("sys-new-button").click();
  await page.getByRole("button", { name: "Start with a mounting plate" }).click();
  const feedback = page.getByTestId("sys-change");
  await expect(feedback).toContainText("Could not build the mounting plate");
  await expect(feedback).toContainText("Plate geometry was refused.");
  await expect(page).toHaveURL(address);
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base");
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 1");
  await expect(page.locator("#sys-length")).toHaveValue("170");
});
