import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// "How it works" and "Why this size?" (backend/forge/systems/explain.py, components/systems/HowItWorks.tsx, WhySize.tsx).
// That every sentence is true of its machine is tested in backend/tests/test_systems_explain.py; here: what a visitor gets.
const SLOW = { timeout: 240_000 };
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
/** FORGE_E2E_SHOTS=<folder> keeps a picture of each step. */
const shot = async (page: Page, name: string) => { if (process.env.FORGE_E2E_SHOTS) { await page.waitForTimeout(400); await page.screenshot({ path: `${process.env.FORGE_E2E_SHOTS}/${name}.png` }); } };
const axe = async (page: Page, box: string) => {
  const r = await new AxeBuilder({ page }).include(`[data-testid="${box}"]`).analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
};
type Canvas = HTMLCanvasElement & { __forgeScene: import("three").Scene };
/** The solids drawn bright, and how many have turned from where they were built. */
const scene = (page: Page) => page.evaluate(() => {
  const bright: string[] = []; let moved = 0;
  const shown = (document.querySelector("canvas") as Canvas | null)?.__forgeScene;
  if (!shown) return { bright: 0, moved: 0 };                          // the viewer has not handed over its scene yet: asked again
  shown.traverse((o) => {
    if (!(o as import("three").Mesh).isMesh || !o.parent || o.parent.matrixAutoUpdate) return;
    if (o.userData.focus) bright.push(o.name);
    if (!o.parent.matrix.equals(o.parent.matrix.clone().identity())) moved++;
  });
  return { bright: bright.length, moved };
});

for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test(`${size.width} px: the gear reduction is told in steps, by keyboard, and its parts light up and turn`, async ({ page }) => {
    test.setTimeout(400_000);
    await page.setViewportSize(size);
    await page.goto("/systems?example=gear_reduction");
    const open = page.getByTestId("sys-how"), bar = page.getByTestId("how-bar"), title = page.getByTestId("how-title");
    await expect(open).toBeEnabled(SLOW);
    await shot(page, `how-${size.width}-page`);
    await axe(page, "sys-how");
    await open.focus();
    await page.keyboard.press("Enter");
    await expect(bar).toHaveAttribute("data-step", "motor", SLOW);
    await expect(title).toBeFocused();
    await expect(page).toHaveURL(/example=gear_reduction&how=1/);
    await expect(page.getByTestId("sys-verbs")).toBeHidden();
    await expect(page.getByTestId("how-words")).toContainText("Shaft");
    await expect.poll(() => scene(page).then((s) => s.moved), SLOW).toBeGreaterThan(0);
    for (let i = 1; i <= 6; i++) {
      await expect(bar).toHaveAttribute("data-at", String(i));
      await expect.poll(() => scene(page).then((s) => s.bright)).toBeGreaterThan(0);
      expect(await sideScroll(page)).toBe(0);
      await shot(page, `how-${size.width}-${i}`);
      if (i === 3) {
        await expect(title).toContainText("The pinion turns the output gear");
        await expect(page.getByTestId("how-say")).toContainText("18 teeth and the output gear has 45");
        await expect(page.getByTestId("how-say")).toContainText("2.5 times slower and 2.5 times stronger (before losses)");
        await axe(page, "how-bar");
        const pause = page.getByTestId("how-play");
        await pause.click();
        await expect(pause).toHaveText("Turn it");
      }
      if (i < 6) await page.keyboard.press("ArrowRight");
    }
    await expect(page.getByTestId("how-play")).toHaveCount(0);                    // what holds it together stands still
    await expect(page.getByTestId("how-next")).toHaveText("Done");
    await page.keyboard.press("ArrowLeft");
    await expect(bar).toHaveAttribute("data-at", "5");
    await page.keyboard.press("Escape");
    await expect(bar).toHaveCount(0);
    await expect(open).toBeFocused();
    await expect(page).toHaveURL(/example=gear_reduction$/);
    await expect(page.getByTestId("sys-verbs")).toBeVisible();
    expect(await scene(page)).toEqual({ bright: 0, moved: 0 });
  });

  test(`${size.width} px: a part says why each of its sizes is what it is, and shows what follows`, async ({ page }) => {
    test.setTimeout(400_000);
    await page.setViewportSize(size);
    await page.goto("/systems?example=robot_chassis");
    await page.getByTestId("sys-tab-bom").click(SLOW);
    await page.getByTestId("sys-part-wheel_l").click();
    const why = page.getByTestId("why-size");
    await expect(why).toBeVisible(SLOW);
    const row = (param: string) => why.locator(`[data-param="${param}"]`);
    await expect(row("diameter")).toContainText("90 mm");
    await expect(row("diameter").getByTestId("why-follow")).toContainText("the right wheel's diameter");
    await row("bore_diameter").locator("summary").click();
    await expect(row("bore_diameter")).toContainText("The shaft of the left motor is 5 mm thick. The hole is 0.3 mm wider");
    await why.scrollIntoViewIfNeeded();
    await shot(page, `why-${size.width}`);
    await axe(page, "why-size");
    expect(await sideScroll(page)).toBe(0);
    await row("diameter").getByTestId("why-show").click();
    await expect(page.getByTestId("sys-focus")).toBeVisible();
    await expect.poll(() => scene(page).then((s) => s.bright)).toBeGreaterThan(1);
    await shot(page, `why-${size.width}-follow`);
  });
}

test("a link opens a machine of /made with its steps, and its sizes quote the request", async ({ page }) => {
  test.setTimeout(400_000);
  await page.goto("/systems?made=p04&how=1");
  await expect(page.getByTestId("how-bar")).toHaveAttribute("data-step", "motor", SLOW);
  await expect(page).toHaveURL(/made=p04&how=1/);
  for (let i = 0; i < 3; i++) await page.getByTestId("how-next").click();
  await shot(page, "how-p04");
  await page.getByTestId("how-close").click();
  await page.getByTestId("sys-tab-bom").click();
  await page.getByTestId("sys-part-finger_a").click();
  await expect(page.getByTestId("why-size")).toContainText("You asked for it: “90mm long”.", SLOW);
  await shot(page, "why-p04");
});

test("without a motor it turns by hand; with reduced motion only when asked", async ({ page }) => {
  test.setTimeout(400_000);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/systems?made=m2102777&how=1");
  await expect(page.getByTestId("how-bar")).toHaveAttribute("data-step", "hand", SLOW);
  await expect(page.getByTestId("how-say")).toContainText("no motor");
  await page.waitForTimeout(800);
  expect((await scene(page)).moved).toBe(0);
  await page.getByTestId("how-play").click();
  await expect.poll(() => scene(page).then((s) => s.moved)).toBeGreaterThan(0);
  await page.getByTestId("how-next").click();
  await expect(page.getByTestId("how-title")).toContainText("Gear 1 turns gear 2");
  await shot(page, "how-hand");
});
