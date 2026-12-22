import { expect, test, type Page } from "@playwright/test";

// The 3D view frames a part that replaces another one, and stays where the visitor left it for a change to the
// same part (2026-12-15: a gear made while an L-bracket was open sat half out of view). Real backend, no mocks.
test.setTimeout(400_000);
const SLOW = { timeout: 120_000 };
test.use({ viewport: { width: 1280, height: 800 } });

/** The camera's matrix and zoom once the design on screen has been drawn (Viewport.tsx, ReadySignal). */
async function camera(page: Page) {
  const canvas = page.locator("canvas[data-view-ready]").first();
  await expect(canvas).toBeVisible(SLOW);
  return (await canvas.getAttribute("data-view-frame"))!.split("|").slice(3).join(",").split(",").map(Number);
}
/** The largest difference between two cameras, in mm for the position (a rounded 0 is written "0.000" or "-0.000"). */
const apart = (a: number[], b: number[]) => Math.max(...a.map((v, i) => Math.abs(v - b[i])));
async function ask(page: Page, text: string) {
  const box = page.getByLabel("Describe your part or change").first();
  const before = await page.locator("canvas").first().getAttribute("data-view-design");
  await box.fill(text);
  await box.press("Enter");
  await expect(page.locator("canvas").first()).not.toHaveAttribute("data-view-design", before!, SLOW);
}

test("a new part that replaces the open one is framed; a change to the same part leaves the camera alone", async ({ page }, info) => {
  await page.goto("/parts");
  const first = page.getByLabel("Describe your part or change").first();
  await first.fill("a model zeppelin");
  await first.press("Enter");
  const q = page.getByTestId("refusal-question");
  await q.getByRole("button", { name: "Hold something up" }).click(SLOW);
  await page.getByTestId("refusal-parts").getByRole("button", { name: /Shelf L-bracket/ }).click();
  await expect(page.getByLabel("Design name")).toHaveValue("L-Bracket", SLOW);
  const bracket = await camera(page);

  await ask(page, "make it 20% wider");            // the same part: the camera stays
  expect(apart(await camera(page), bracket)).toBeLessThan(0.01);

  await ask(page, "a gear with 30 teeth");         // another part: the view is the one the Reset button gives
  await expect(page.getByLabel("Design name")).toHaveValue("Spur / Helical Gear", SLOW);
  const gear = await camera(page);
  await page.screenshot({ path: info.outputPath("gear.png") });
  expect(apart(gear, bracket)).toBeGreaterThan(1);
  const canvas = page.locator("canvas").first();
  const rev = await canvas.getAttribute("data-view-rev");
  await page.getByRole("button", { name: "Reset", exact: true }).click();
  await expect(canvas).not.toHaveAttribute("data-view-rev", rev!);
  expect(apart(await camera(page), gear)).toBeLessThan(0.01);

  await ask(page, "undo");                          // back to the bracket: framed again
  expect(apart(await camera(page), gear)).toBeGreaterThan(1);
});
