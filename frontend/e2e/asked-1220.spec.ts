import { expect, test, type Page } from "@playwright/test";

// "What was asked, and what FORGE measured" (backend/forge/systems/asked.py): on the recorded AI run, without a key
const SLOW = { timeout: 240_000 };
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test(`${size.width} px: the recorded run shows each number of its request beside the measured one, in the box and on the card`, async ({ page }) => {
    await page.setViewportSize(size);
    let asked = 0, model = 0;
    page.on("request", (r) => { if (r.url().endsWith("/api/systems/asked")) asked++; if (r.url().includes("/api/systems/architect")) model++; });
    await page.goto("/systems?recorded=h2_inspection_bridge");
    const inBox = page.getByTestId("sys-recorded").getByTestId("sys-asked");
    await expect(inBox.getByTestId("sys-asked-summary")).toHaveText(/^All \d+ numbers match\.$/, SLOW);
    const row = inBox.locator("tbody tr", { hasText: "142 × 46 × 8 mm" });
    await expect(row).toHaveAttribute("data-status", "matches");
    await expect(row).toContainText("142 × 46 × 8 mm matches");
    await expect(row).toContainText("measured on the solid");
    await expect(inBox.locator('tr[data-status="differs"]')).toHaveCount(0);
    await expect(inBox).toContainText("Found by ordinary code, not by the model.");
    expect(await sideScroll(page)).toBe(0);
    await page.getByTestId("sys-recorded-build").click();
    const onCard = page.getByTestId("sys-proposal").getByTestId("sys-asked");
    await expect(onCard.locator("tbody tr", { hasText: "142 × 46 × 8 mm" })).toHaveAttribute("data-status", "matches", SLOW);
    expect(asked).toBe(1);                   // the card shows the answer the box already had
    expect(model).toBe(0);
    expect(await sideScroll(page)).toBe(0);
  });
}

test("a difference is listed first and in words, and a failed comparison says so and can be asked again", async ({ page }) => {
  let n = 0;
  await page.route("**/api/systems/asked", (route) => {
    n++;
    if (n === 1) return route.fulfill({ status: 503, json: { error: "The server is busy." } });
    return route.fulfill({ json: { left_out: 2, summary: { matches: 1, differs: 1, "not compared": 1 }, rows: [
      { quote: "Two plates", asked: "2", thing: "Lower plate, Upper plate", measured: "2", status: "matches", basis: "counted", why: "" },
      { quote: "35 mm apart", asked: "35 mm", thing: "Lower plate, Upper plate: clear gap between them", measured: "47 mm", status: "differs", basis: "measured on the solid", why: "" },
      { quote: "75 mm wide", asked: "75 mm", thing: "", measured: null, status: "not compared", basis: null, why: "no part here is called “phone”" }] } });
  });
  await page.goto("/systems?recorded=h2_inspection_bridge");
  const box = page.getByTestId("sys-recorded").getByTestId("sys-asked");
  await expect(box.getByRole("alert")).toContainText("The numbers could not be compared: The server is busy.", SLOW);
  await box.getByRole("button", { name: "Try again" }).click();
  await expect(box.getByTestId("sys-asked-summary")).toHaveText("3 numbers in the request: 1 differs, 1 matches, 1 is not compared.");
  await expect(box.locator("tbody tr").nth(0)).toContainText("47 mm differs");
  await expect(box.locator("tbody tr").nth(2)).toContainText("not compared: no part here is called “phone”");
  await expect(box).toContainText("2 more numbers were left out of this list.");
});
