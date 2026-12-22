import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { pickPart } from "./helpers";

// WCAG 2.1 A/AA scan (axe-core) of the Systems page and the single-part page. Real backend, no mocks.
// The test fails on any serious or critical violation; `FORGE_AXE_REPORT=1` lists every violation found.
test.setTimeout(240_000);
const SLOW = { timeout: 90_000 };
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

/** A workspace of its own with one design in it, made over the API. */
async function workspace(page: Page, request: APIRequestContext, template: string) {
  const id = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  const res = await request.post("/api/projects", { data: { template }, headers: { "X-Forge-Client": id }, timeout: 90_000 });
  expect(res.ok()).toBe(true);
  await page.addInitScript((c) => localStorage.setItem("forge.client", c), id);
  return (await res.json()).project as { name: string };
}

const found: string[] = [];
async function scan(page: Page, state: string, collect = false) {
  const { violations, passes } = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(passes.length, `${state}: axe ran its rules`).toBeGreaterThan(10);
  if (process.env.FORGE_AXE_REPORT)
    for (const v of violations)
      console.log(`AXE ${state} | ${v.impact} | ${v.id} | ${v.nodes.length} nodes | ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" ;; ")}`);
  const bad = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  const lines = bad.map((v) => `${state}: ${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(", ")}`);
  if (collect) found.push(...lines);
  else expect(lines, "serious or critical axe violations").toEqual([]);
}

test("axe: the Systems page, the system's parts and its checks have no serious or critical violations", async ({ page }) => {
  await page.goto("/parts");
  await page.getByTestId("site-nav").getByRole("link", { name: "Machines" }).click();
  await expect(page.getByTestId("sys-name")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("sys-checks-pill")).toBeVisible(SLOW);
  await expect(page.locator("canvas")).toBeVisible();
  await scan(page, "systems:opened");
  await pickPart(page, "motor_l");
  await expect(page.getByTestId("sys-source")).toBeVisible(SLOW);
  await scan(page, "systems:purchased-part");
  await pickPart(page, "wheel_l");
  await expect(page.getByTestId("sys-part-panel")).toBeVisible();
  await scan(page, "systems:made-part");
});

test("axe: the start screen with its picture tiles, and the recorded run it leads to, have no serious or critical violations", async ({ page }) => {
  for (const size of [{ width: 1440, height: 900 }, { width: 375, height: 812 }]) {
    await page.setViewportSize(size);
    await page.goto("/parts");
    await expect(page.getByText("Or start from a template")).toBeVisible();
    const imgs = page.getByTestId("start-tiles").locator("img");
    await expect.poll(() => imgs.evaluateAll((all) => all.length === 6 && all.every((i) => (i as HTMLImageElement).naturalWidth > 0))).toBe(true);
    await scan(page, `start:${size.width}`);
    await page.getByTestId("open-recorded").click();
    await expect(page.getByTestId("sys-recorded-today")).toContainText("Today's code agrees", SLOW);
    await scan(page, `start:recording:${size.width}`);
  }
});

test("axe: the single-part page has no serious or critical violations", async ({ page, request }) => {
  const project = await workspace(page, request, "bracket");
  await page.goto("/parts");
  await page.locator("aside button[data-closes-drawer]").filter({ hasText: project.name }).first().click();
  await expect(page.getByLabel("Design name")).toBeVisible(SLOW);
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
  await scan(page, "part:opened");
  const tabs = page.getByRole("tab");
  const count = await tabs.count();
  expect(count, "the part page has its tabs").toBeGreaterThanOrEqual(7);
  for (let i = 0; i < count; i++) {
    const tab = tabs.nth(i);
    await tab.click();
    await expect(tab).toHaveAttribute("aria-selected", "true");
    await scan(page, `part:tab ${i + 1} of ${count} (${(await tab.getAttribute("id")) ?? "?"})`, true);
  }
  expect(found, "serious or critical axe violations on the part tabs").toEqual([]);
});

test("keyboard: the New system dialog keeps focus inside, closes on Escape and returns focus to its button", async ({ page }) => {
  await page.goto("/systems");
  await expect(page.getByTestId("sys-name")).toBeVisible({ timeout: 60_000 });
  const opener = page.getByTestId("sys-new-button");
  await opener.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByTestId("sys-new");
  await expect(dialog).toBeVisible();
  // the built-in examples load after the dialog opens: count its controls once they are there
  await expect(dialog.getByText("built-in example", { exact: true })).toHaveCount(3);
  // Where focus is: the index of the dialog's control that has it, "browser" (a modal dialog may hand focus to the
  // browser's own controls after its last one, so the page has no focused element), or "behind" (the page behind the
  // dialog: never allowed).
  const where = () => page.evaluate(() => {
    const d = document.querySelector("dialog[data-testid=sys-new]")!;
    const controls = [...d.querySelectorAll<HTMLElement>("a[href], button, input, select, textarea, summary, [tabindex]")]
      .filter((e) => !e.matches(":disabled") && e.tabIndex >= 0 && e.getClientRects().length > 0 && e.checkVisibility())     // not what a closed fold holds;
    const a = document.activeElement;
    if (a && d.contains(a)) return { at: controls.indexOf(a as HTMLElement), of: controls.length };
    return !a || a === document.body ? { at: "browser" as const, of: controls.length } : { at: "behind" as const, of: controls.length, what: a.tagName };
  });
  const traverse = async (key: "Tab" | "Shift+Tab") => {
    const { of: n } = await where();
    expect(n, "the dialog has controls to reach").toBeGreaterThan(3);
    const reached = new Set<number>();
    let before = await where();
    for (let i = 0; i < n * 2 + 2; i++) {
      await page.keyboard.press(key);
      const now = await where();
      expect(now.at, `${key} ${i + 1} never lands on the page behind the dialog`).not.toBe("behind");
      if (before.at === "browser") expect(now.at, `${key} ${i + 1}: a trip through the browser comes back to the dialog`).not.toBe("browser");
      if (typeof now.at === "number") reached.add(now.at);
      before = now;
    }
    expect([...reached].sort((x, y) => x - y), `${key} reaches every control of the dialog`).toEqual([...Array(n).keys()]);
  };
  await page.keyboard.press("Tab");
  expect(typeof (await where()).at, "focus is in the dialog after the first Tab").toBe("number");
  await traverse("Tab");
  await traverse("Shift+Tab");
  // with FORGE's own model the box to describe a machine comes first
  const own = dialog.getByTestId("own-request");
  if (await own.count()) {
    await dialog.getByRole("button", { name: "Close" }).focus();
    await page.keyboard.press("Tab");
    await expect(own).toBeFocused();
  }
  // tab order follows the page: the close button, the machines to open, then the plate starter, before the description box
  if (await own.count()) await dialog.getByTestId("sys-open-example").focus();
  else {
    await dialog.getByRole("button", { name: "Close" }).focus();
    await page.keyboard.press("Tab");
    await expect(dialog.getByTestId("sys-open-example")).toBeFocused();
  }
  for (const id of ["sys-open-example-gear_reduction", "sys-open-example-gripper"]) {
    await page.keyboard.press("Tab");
    await expect(dialog.getByTestId(id)).toBeFocused();
  }
  await page.keyboard.press("Tab");
  await expect(dialog.getByRole("button", { name: "Start with a mounting plate" })).toBeFocused();
  await page.keyboard.press("Tab");
  if (await own.count()) await expect(dialog.getByTestId("sys-bigger").locator("summary").first()).toBeFocused();      // the bigger model is folded away
  else await expect(dialog.getByLabel("Describe the machine")).toBeFocused();
  // Escape closes it and focus is back on the button that opened it
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
});
