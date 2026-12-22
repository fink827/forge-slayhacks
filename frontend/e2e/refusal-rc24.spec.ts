import { expect, test, type Page } from "@playwright/test";

// Codex's review of rc24 (2026-12-15) in the browser: H1, H2, M1 and M4. Real backend without a key, no mocks.
test.setTimeout(400_000);
const SLOW = { timeout: 120_000 };
const name = (page: Page) => page.getByLabel("Design name");
async function ask(page: Page, text: string) {
  const box = page.getByLabel("Describe your part or change").first();
  await box.fill(text);
  await expect(page.getByRole("button", { name: "Send" }).first()).toBeEnabled(SLOW);
  await box.press("Enter");
}

test("a hinge on my box asks and keeps the box; the timing pulley in the whole list fails no check", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a box for an Arduino");
  await expect(name(page)).toHaveValue("Electronics Enclosure", SLOW);
  await ask(page, "a hinge on my box");
  await expect(page.getByRole("log", { name: "Conversation" })).toContainText("say “make a new hinge”", SLOW);
  await expect(name(page)).toHaveValue("Electronics Enclosure");
  await ask(page, "a toothbrush");
  await page.getByRole("button", { name: "See everything FORGE makes" }).click(SLOW);
  const built = page.waitForResponse((r) => r.url().endsWith("/chat") && r.request().method() === "POST", SLOW);
  await page.getByTestId("refusal-all").getByRole("button", { name: "Timing Belt Pulley" }).click();
  const { build } = await (await built).json();
  expect(build.spec.template).toBe("timing_pulley");
  expect(build.analysis.checks.filter((c: { status: string }) => ["fail", "warn"].includes(c.status))).toEqual([]);
  await expect(name(page)).toHaveValue("Timing Belt Pulley", SLOW);
});

async function picture(page: Page) {
  const canvas = page.locator("canvas[data-view-ready]").first();
  await expect(canvas).toBeVisible(SLOW);
  await page.mouse.move(5, 5);
  await page.waitForTimeout(1_500);
  return (await canvas.screenshot()).toString("base64");
}
/** The share of pixels that differ clearly between two pictures of the 3D view. */
const differing = (page: Page, a: string, b: string) => page.evaluate(async (two) => {
  const [p, q] = await Promise.all(two.map(async (d) => {
    const img = new Image();
    img.src = `data:image/png;base64,${d}`;
    await img.decode();
    const c = document.createElement("canvas");
    [c.width, c.height] = [img.width, img.height];
    const g = c.getContext("2d")!;
    g.drawImage(img, 0, 0);
    return g.getImageData(0, 0, c.width, c.height).data;
  }));
  if (p.length !== q.length) return 1;
  let n = 0;
  for (let i = 0; i < p.length; i += 4) if (Math.abs(p[i] - q[i]) + Math.abs(p[i + 1] - q[i + 1]) + Math.abs(p[i + 2] - q[i + 2]) > 60) n++;
  return n / (p.length / 4);
}, [a, b]);

test("a component hidden in the gear pair does not hide the gear that replaces it", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a gear with 30 teeth");
  await expect(name(page)).toHaveValue("Spur / Helical Gear", SLOW);
  const shown = await picture(page);                    // the same gear with nothing hidden
  await ask(page, "make a new 3:1 gear pair");
  await expect(name(page)).toHaveValue(/Gear Pair/, SLOW);
  const gear = page.getByTestId("components-panel").getByRole("button", { name: "Gear", exact: true });
  await gear.click(SLOW);
  await expect(gear).toHaveAttribute("aria-pressed", "false");
  await ask(page, "a gear with 30 teeth");
  await expect(name(page)).toHaveValue("Spur / Helical Gear", SLOW);
  const share = await differing(page, shown, await picture(page));
  console.log(`pixels that differ from the gear with nothing hidden: ${(share * 100).toFixed(2)} %`);
  expect(share).toBeLessThan(0.02);
  await ask(page, "undo");                              // the pair is back, with every component shown
  await expect(gear).toHaveAttribute("aria-pressed", "true", SLOW);
});

test("a visitor's request during the guided demo ends it, and the demo never touches their part", async ({ page }) => {
  await page.goto("/parts");
  await page.getByTestId("how-it-works").click();
  await page.getByTestId("tour-full").click();   // the first button is now the short tour (e2e/demo-1216.spec.ts)
  // the first two steps are requests of the demo itself; the third only shows the checks, so the visitor can type
  await expect(page.getByTestId("tour-caption")).toContainText("Every number is measured", SLOW);
  await page.getByRole("tab", { name: "Chat" }).click();
  await ask(page, "a toothbrush");
  await expect(page.getByTestId("tour-caption")).toHaveCount(0);
  await expect(page.getByTestId("refusal-question")).toBeVisible(SLOW);
  await page.getByRole("button", { name: "See everything FORGE makes" }).click();
  await page.getByTestId("refusal-all").getByRole("button", { name: "Spur / Helical Gear" }).click();
  await expect(name(page)).toHaveValue("Spur / Helical Gear", SLOW);
  await page.waitForTimeout(15_000);                    // the demo's next step, a design review of its wheel, would have begun
  await expect(name(page)).toHaveValue("Spur / Helical Gear");
  await expect(page.getByRole("log", { name: "Conversation" })).not.toContainText(/design review/i);
  await expect(page.getByTestId("tour-caption")).toHaveCount(0);
});

test("the timing pulley and the belt drive opened from the templates show no failed check and name their belt", async ({ page }) => {
  const shown = async (part: string) => {
    await expect(name(page)).toHaveValue(part, SLOW);
    await page.getByRole("tab", { name: "Checks" }).click();
    const checks = page.locator('[data-testid^="check-"][data-status]');
    await expect(checks.first()).toBeVisible(SLOW);
    expect(await checks.count()).toBeGreaterThan(3);
    await expect(page.locator('[data-testid^="check-"][data-status="fail"]')).toHaveCount(0);
    await page.getByRole("tab", { name: "Chat" }).click();
    await expect(page.getByRole("log", { name: "Conversation" })).toContainText("this is for an HTD 5M belt 9 mm wide");
  };
  await page.goto("/parts");
  await page.getByRole("button", { name: /^Belt Drive \(assembly\)/ }).click(SLOW);      // the start screen
  await shown("Belt Drive (assembly)");
  await page.getByRole("button", { name: "Templates", exact: true }).or(page.getByRole("tab", { name: "Templates", exact: true })).first().click();
  await page.getByRole("button", { name: /^Timing Belt Pulley/ }).click(SLOW);           // the sidebar's Templates page
  await shown("Timing Belt Pulley");
});
