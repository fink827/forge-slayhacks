import { expect, test, type Page } from "@playwright/test";

// What the judges of 2026-12-21 found on the Parts page. Real backend without a key, no mocks.
// The section slider's place and the section of the last design: parts-faults.spec.ts, 16.
test.setTimeout(300_000);
const SLOW = { timeout: 120_000 };

async function ask(page: Page, text: string) {
  const box = page.getByLabel("Describe your part or change").first();
  await box.fill(text);
  await box.press("Enter");
}
const chip = (page: Page, name: string) => page.getByTestId("suggestions").getByRole("button", { name, exact: true });

test("a pulley's belt pitch is not a print check, and one passing check is said in the singular", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "Make a 20-tooth GT2 pulley for a 6 mm belt with a 5 mm D-shaft bore and two M3 set screws.");
  const checks = page.getByTestId("print-card-checks");
  await expect(checks).toContainText("Fail:", SLOW);
  await expect(checks).not.toContainText("Pitch");
  await expect(checks).toContainText("The other print check passes.");
});

test("a bolt is not offered the length it has, and is once it has another; its 3D view shows the keyboard's focus", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "an M8 bolt 40 mm long");
  await expect(chip(page, "Make it M6")).toBeVisible(SLOW);
  await expect(chip(page, "Make it 40 mm long")).toHaveCount(0);

  const view = page.getByRole("application", { name: /^3D view of the current design/ });
  const ring = () => view.evaluate((e) => { const s = getComputedStyle(e, "::after"); return `${s.outlineStyle} ${s.outlineWidth}`; });
  await view.focus();
  await page.keyboard.press("Shift+Tab");
  await expect(view).not.toBeFocused();
  expect(await ring()).not.toBe("solid 2px");
  await page.keyboard.press("Tab");
  await expect(view).toBeFocused();
  expect(await ring()).toBe("solid 2px");

  await ask(page, "make it 30 mm long");
  await expect(chip(page, "Make it 40 mm long")).toBeVisible(SLOW);
});

test("a left-hand thread is refused with the ordinary bolt offered, not built right-handed", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "an M8 bolt with a left-hand thread");
  const said = page.getByRole("log", { name: "Conversation" });
  await expect(said).toContainText("FORGE does not make a left-hand thread.", SLOW);
  await expect(said).toContainText("The nearest part it makes is a hex bolt");
  await expect(page.locator("canvas")).toHaveCount(0);
});

test("1024 px, after a refusal: the tiles' names are whole, and the chat box's example stays above its hint", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto("/parts");
  await ask(page, "a car engine");
  await expect(page.getByRole("log", { name: "Conversation" })).toContainText("simple machines are made under Machines", SLOW);
  const cut = await page.getByTestId("start-tiles").locator("button").evaluateAll((all) => all.filter((b) => {
    const label = b.querySelector("span")!, words = document.createRange();
    words.selectNodeContents(label);
    const w = words.getBoundingClientRect(), l = label.getBoundingClientRect();
    return w.right > l.right || w.top < l.top - 1 || w.bottom > l.bottom + 1;
  }).map((b) => b.textContent));
  expect(cut).toEqual([]);
  // the example, measured as if it were typed: it needs no more room than the box has above the hint
  const over = await page.locator("aside textarea").evaluate((e: HTMLTextAreaElement) => {
    e.value = e.placeholder;
    const more = e.scrollHeight - e.clientHeight;
    e.value = "";
    return more;
  });
  expect(over).toBeLessThanOrEqual(1);
});

test("a U-channel's flat pattern shows both of its bends", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "Make a sheet metal U-channel from 2 mm aluminium, 40 mm and 30 mm flanges, 50 mm wide.");
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
  await page.getByRole("tab", { name: "Print" }).click();
  const flat = page.getByTestId("flat-pattern");
  await expect(flat).toContainText(/Bend lines\s*\d+\.\d\d, \d+\.\d\d mm/, SLOW);
  await expect(flat.locator("svg line")).toHaveCount(2);
});
