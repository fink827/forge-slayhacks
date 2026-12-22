import { expect, test, type Page } from "@playwright/test";

// The Goals tab: what the part must do, stated in words, measured on every version
// (backend/forge/requirements.py). Real backend, real CAD kernel and FEA, no mocks, no AI.

async function say(page: Page, text: string) {
  const prompt = page.getByPlaceholder(/Say what you want to make|Ask for a change|change/i).first();
  await prompt.fill(text);
  await prompt.press("Enter");
}
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });

test("requirements: stated in the chat, checked on every version, and a strength result is never carried over to another version", async ({ page, browser }) => {
  test.setTimeout(300_000);
  await page.goto("/parts");
  await say(page, "L bracket 60x40");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await say(page, "it must hold 2 kg with a safety factor of 2 and weigh under 25 g, and look friendly");
  await expect(page.getByText(/Requirements saved\. The part must weigh at most 25 g; hold 2 kg/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/Not understood as a requirement: “look friendly”/)).toBeVisible();
  await page.getByRole("button", { name: "Open Goals" }).click();

  await expect(page.getByTestId("req-headline")).toHaveText("1 of 2 met, 1 not checked");
  await expect(page.getByTestId("req-badge")).toHaveText("1/2");
  const mass = page.getByTestId("req-max_mass_g"), sf = page.getByTestId("req-load.min_safety_factor");
  await expect(mass).toHaveAttribute("data-status", "pass");
  await expect(sf).toHaveAttribute("data-status", "unchecked");
  await page.getByTestId("check-strength").click();
  await expect(sf).not.toHaveAttribute("data-status", "unchecked", { timeout: 180_000 });
  const measured = (await sf.locator("dd").nth(1).textContent())!;
  expect(measured).toMatch(/^\d+\.\d\d$/);

  // an edit: the mass is measured again, the strength is not carried over
  await tab(page, "Chat").click();
  await say(page, "make it 12 mm thick");
  await expect(page.getByText("→ v2")).toBeVisible({ timeout: 30_000 });
  await tab(page, "Goals").click();
  await expect(page.getByTestId("req-headline")).toContainText("0 of 2 met", { timeout: 30_000 });
  await expect(mass).toHaveAttribute("data-status", "fail");
  await expect(sf).toHaveAttribute("data-status", "unchecked");
  await expect(sf.locator("dd").nth(1)).toHaveText("not checked yet");
  await expect(page.getByTestId("req-earlier")).toContainText(`v1 measured ${measured}`);

  // undo: the stored result belongs to that design again
  await page.keyboard.press("ControlOrMeta+z");
  await expect(sf.locator("dd").nth(1)).toHaveText(measured, { timeout: 30_000 });
  await expect(mass).toHaveAttribute("data-status", "pass");

  // a visitor with the link sees them, checked on the shared version, and can't change them
  const sharedHeadline = (await page.getByTestId("req-headline").textContent())!;
  await page.getByTestId("share-button").click();
  await expect(page.getByTestId("share-link")).toHaveValue(/\/s\//);
  const url = await page.getByTestId("share-link").inputValue();
  const other = await browser.newContext();
  const visitor = await other.newPage();
  await visitor.goto(url);
  await visitor.getByRole("tab", { name: "Goals" }).click();
  await expect(visitor.getByTestId("req-headline")).toHaveText(sharedHeadline, { timeout: 30_000 });
  await expect(visitor.getByTestId("req-load.min_safety_factor").locator("dd").nth(1)).toHaveText(measured);
  await expect(visitor.getByRole("button", { name: /^(Remove|Edit):/ })).toHaveCount(0);
  await other.close();
});

test("requirements: words and the form in the tab; a row is edited and removed; they survive a reload", async ({ page }) => {
  await page.goto("/parts");
  await say(page, "a 40 x 20 x 10 mm block");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await tab(page, "Goals").click();
  await page.getByLabel("What must this part do?").fill("under 5 g and waterproof");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  const mass = page.getByTestId("req-max_mass_g");
  await expect(mass).toHaveAttribute("data-status", "fail", { timeout: 30_000 });
  await expect(mass).toContainText("9.92 g"); // 40 × 20 × 10 mm × 1.24 g/cm³
  await expect(page.getByTestId("req-said")).toContainText("“waterproof”");

  await page.getByRole("button", { name: "Edit: Mass, at most" }).click();
  await page.getByLabel("Mass in grams").fill("12");
  await page.getByTestId("req-form").getByRole("button", { name: "Save" }).click();
  await expect(mass).toHaveAttribute("data-status", "pass", { timeout: 30_000 });

  await page.getByRole("button", { name: "Add requirement" }).click();
  await page.getByLabel("Kind of requirement").selectOption("max_size_mm");
  for (const [i, v] of ["40", "20", "9"].entries()) await page.getByLabel(`Size ${i + 1} in millimetres`).fill(v);
  await page.getByTestId("req-form").getByRole("button", { name: "Save" }).click();
  await expect(page.getByTestId("req-headline")).toHaveText("1 of 2 met", { timeout: 30_000 });
  await expect(page.locator('[data-testid^="req-m"]').first()).toHaveAttribute("data-status", "fail"); // what is not met comes first

  await page.reload();
  await tab(page, "Goals").click();
  await expect(page.getByTestId("req-headline")).toHaveText("1 of 2 met", { timeout: 30_000 });
  await page.getByRole("button", { name: "Remove: Overall size, at most" }).click();
  await expect(page.getByTestId("req-headline")).toHaveText("1 of 1 met", { timeout: 30_000 });
  await page.getByRole("button", { name: "Remove: Mass, at most" }).click();
  await expect(page.getByLabel("What must this part do?")).toBeVisible();
  await expect(page.getByTestId("req-badge")).toHaveCount(0);
});

test("requirements: “Meet the requirements” changes the part, shows the checker's verdict, and saves only what is kept", async ({ page }) => {
  await page.goto("/parts");
  await say(page, "a 40 x 20 x 10 mm block");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await say(page, "it must weigh under 7 g");
  await expect(page.getByText(/Requirements saved/)).toBeVisible({ timeout: 30_000 });
  await tab(page, "Goals").click();
  await expect(page.getByTestId("agent-start")).toBeDisabled(); // the AI step needs the user's own key, and says so
  await expect(page.getByTestId("agent-note")).toContainText("needs your own key");
  await page.getByTestId("solve").click();
  await expect(page.getByTestId("solve-verdict")).toHaveText("Every requirement is met", { timeout: 60_000 });
  await expect(page.getByTestId("solve-step")).toContainText(/Height\s*10\s*7\.0/); // 7 g ÷ (40 × 20 mm × 1.24 g/cm³) = 7.06 mm
  await expect(page.getByTestId("req-headline")).toHaveText("0 of 1 met"); // the design itself is untouched
  await page.getByTestId("solve-end").click();
  await expect(page.getByTestId("solve")).toBeVisible();

  await page.getByTestId("solve").click();
  await page.getByTestId("solve-keep").click({ timeout: 60_000 });
  await expect(page.getByTestId("req-headline")).toHaveText("1 of 1 met", { timeout: 30_000 });
  await expect(page.getByTestId("solve-card")).toHaveCount(0);

  // what can't be met is said, with the number the checker measured
  await page.getByLabel("Add or change in words").fill("under 0.1 g");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByTestId("req-headline")).toHaveText("0 of 1 met", { timeout: 30_000 });
  await page.getByTestId("solve").click();
  await expect(page.getByTestId("solve-verdict")).toHaveText("Can't meet all of them: 0 of 1 met", { timeout: 60_000 });
  await expect(page.getByTestId("solve-open")).toContainText("wanted ≤ 0.1 g");
  await expect(page.getByTestId("solve-card")).toContainText("The lightest this part gets");
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("requirements: the tab and its form fit a 390 px screen", async ({ page }) => {
    await page.goto("/parts");
    await say(page, "L bracket 60x40");
    await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
    await tab(page, "Goals").click();
    await page.getByLabel("What must this part do?").fill("hold 8 kg, under 15 g, fit in 80 x 60 x 60 mm, PETG, print without supports");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByTestId("req-headline")).toContainText("of 5 met", { timeout: 30_000 });
    await page.getByRole("button", { name: "Edit: Overall size, at most" }).click();
    await expect(page.getByTestId("req-form")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    const panel = page.getByTestId("requirements-panel");
    expect(await panel.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);
    const clipped = await page.evaluate(() => [...document.querySelectorAll<HTMLElement>("aside [role=tab]")]
      .filter((b) => b.scrollWidth > b.clientWidth || b.getBoundingClientRect().right > 390).map((b) => b.textContent));
    expect(clipped).toEqual([]);
  });
});
