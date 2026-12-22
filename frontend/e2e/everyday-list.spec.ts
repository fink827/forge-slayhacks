import { expect, test } from "@playwright/test";

test.setTimeout(300_000);
const SLOW = { timeout: 120_000 };

test("the start page lists the everyday things, and one click makes one", async ({ page }) => {
  await page.goto("/parts");
  const list = page.getByTestId("everyday-list");
  await expect(list.getByRole("heading", { name: "Everyday things: click one to make it" })).toBeVisible();
  await expect(list.getByRole("button", { name: "Phone stand", exact: true })).toBeVisible();
  await expect(list.getByRole("button", { name: "Star", exact: true })).toHaveCount(0);
  const more = list.getByRole("button", { name: /^See all \d+$/ });
  const count = Number((await more.innerText()).match(/\d+/)![0]);
  await more.click();
  await expect(more).toHaveCount(0);
  await expect(list.getByRole("button")).toHaveCount(count + 1);      // and “Surprise me”
  await list.getByRole("group", { name: "Gifts and ornaments" }).getByRole("button", { name: "Star", exact: true }).click();
  await expect(page.getByLabel("Design name")).toHaveValue("Star", SLOW);
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
});

test("“Surprise me” makes one of them and says that it was picked at random", async ({ page }) => {
  await page.goto("/parts");
  await page.getByTestId("everyday-list").getByRole("button", { name: "Surprise me" }).click();
  await expect(page.getByText(/this one was picked at random/).first()).toBeVisible(SLOW);
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
});

test("the same list is behind “See everything FORGE makes”, also with a part open", async ({ page }) => {
  await page.goto("/parts");
  await page.getByTestId("everyday-list").getByRole("button", { name: "Phone stand", exact: true }).click();
  await expect(page.getByLabel("Design name")).toHaveValue("Phone stand", SLOW);
  const box = page.getByLabel("Describe your part or change").first();
  await box.fill("a new model zeppelin");
  await box.press("Enter");
  const q = page.getByTestId("refusal-question");
  await expect(q).toContainText("Nothing was changed on the open part", SLOW);
  await q.getByRole("button", { name: "See everything FORGE makes" }).click();
  await q.getByTestId("everyday-list").getByRole("button", { name: "Chess king" }).click();
  await expect(page.getByLabel("Design name")).toHaveValue("Chess king", SLOW);
});

test("the suggestions under an open object fit that object, and one of them changes it", async ({ page }) => {
  await page.goto("/parts");
  const box = page.getByLabel("Describe your part or change").first();
  await box.fill("a coaster");
  await box.press("Enter");
  await expect(page.getByLabel("Design name")).toHaveValue("Coaster", SLOW);
  await expect(page.getByRole("button", { name: "Add an M5 tapped hole" })).toHaveCount(0);
  await page.getByRole("button", { name: "Make it say HI" }).click();
  await expect(page.getByText("Added “HI” in raised capitals.").first()).toBeVisible(SLOW);
  await expect(page.getByRole("button", { name: "Make it say HI" })).toHaveCount(0, SLOW);
});
