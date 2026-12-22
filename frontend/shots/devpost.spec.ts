import { expect, Page, test } from "@playwright/test";
import path from "node:path";

const OUT = path.resolve(__dirname, "../../docs/screenshots");
const shot = (page: Page, name: string) => page.screenshot({ path: path.join(OUT, `${name}.png`) });

/** Let WebGL settle (env map, damping) before capturing. */
async function settle(page: Page, ms = 1500) {
  await page.waitForLoadState("networkidle");
  // hide the Next.js dev-mode badge so it doesn't appear in published images
  await page.addStyleTag({ content: "nextjs-portal{display:none!important}" });
  await page.waitForTimeout(ms);
}

async function wheelDemo(page: Page) {
  await page.goto("/");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Design a 65 mm diameter wheel, 15 mm wide, with a 4 mm D-shaped shaft hole and a recessed groove for a rubber tire.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible();
  const edit = page.getByPlaceholder(/Describe a change/);
  await edit.fill("Make the wheel 20% wider and add traction grooves");
  await edit.press("Enter");
  await expect(page.getByText("→ v2")).toBeVisible();
  await expect(page.getByText("Z 18.00 mm")).toBeVisible();
}

test("01 landing", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("From an idea to an")).toBeVisible();
  await settle(page, 600);
  await shot(page, "01-landing");
});

test("02–05 wheel demo, analysis, drawings, compare", async ({ page }) => {
  await wheelDemo(page);
  await settle(page);
  await shot(page, "02-wheel-conversational-edit");

  await page.getByRole("tab", { name: "Analysis" }).click();
  await expect(page.getByText("Min wall (ray-cast)").first()).toBeVisible();
  await page.getByTitle("Thinnest-wall locations (ray-cast)").click();
  await settle(page, 800);
  await shot(page, "03-analysis-measured-vs-estimated");

  await page.getByRole("tab", { name: "Make", exact: true }).click();
  await expect.poll(async () => page.locator("aside polyline").count()).toBeGreaterThan(100);
  await page.getByText("Drawing views (HLR)").scrollIntoViewIfNeeded();
  await settle(page, 600);
  await shot(page, "04-make-drawings-print-orientation");

  // Version compare: ghost of v1 over v2
  await page.getByTitle("Thinnest-wall locations (ray-cast)").click();
  await page.getByRole("button", { name: "Design History" }).click();
  const v1 = page.locator("aside .group").filter({ hasText: "v1" }).first();
  await v1.hover();
  await v1.getByText("Compare with current").click();
  await expect(page.getByTitle("Close comparison")).toBeVisible();
  // pull the camera back so the comparison card doesn't cover the part
  await page.mouse.move(900, 380);
  for (let i = 0; i < 4; i++) { await page.mouse.wheel(0, 120); await page.waitForTimeout(80); }
  await settle(page, 1500);
  await shot(page, "05-version-compare");

  // Feature tree → faces: the traction-groove faces traced through the build history
  await page.getByTitle("Close comparison").click();
  await page.getByRole("button", { name: "Projects" }).click();
  await page.getByRole("tab", { name: "Features" }).click();
  await page.locator('[data-feature="Traction grooves"]').click();
  await expect(page.getByText(/^Feature:/)).toBeVisible();
  await page.getByRole("button", { name: "Reset" }).click();
  await settle(page, 1500);
  await shot(page, "07-feature-tree-face-highlight");
});

test("06 gear pair assembly", async ({ page }) => {
  await page.goto("/");
  await page.getByText("Gear Pair (assembly)", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Analysis" }).click();
  await expect(page.getByText("Contact ratio").first()).toBeVisible();
  await settle(page);
  await shot(page, "06-gear-pair-assembly");
});

test("08–09 timing pulley and bearing housing, with sidebar thumbnails", async ({ page }) => {
  await page.goto("/");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a 20-tooth GT2 pulley for a 6 mm belt with a 5 mm D-shaft bore and two M3 set screws.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible();
  await page.getByRole("tab", { name: "Analysis" }).click();
  await expect(page.getByText("Groove profile is community-measured")).toBeVisible();
  await settle(page);
  await shot(page, "08-timing-pulley");

  await page.getByRole("button", { name: "New Design" }).click();
  const p2 = page.getByPlaceholder(/Say what you want to make/).first();
  await p2.fill("Design a pillow block for a 608 bearing with M5 mounting slots.");
  await p2.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible();
  await page.getByRole("tab", { name: "Features" }).click();
  await page.locator('[data-feature="Bearing pocket"]').click();
  await expect(page.locator("aside img[data-thumb]")).toHaveCount(2);
  await settle(page, 1500);
  await shot(page, "09-bearing-housing-thumbnails");
});

async function ask(page: Page, text: string) {
  await page.goto("/");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill(text);
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 90_000 });
}

test("10 real ISO thread: hex bolt, thread feature highlighted", async ({ page }) => {
  test.setTimeout(180_000);
  await ask(page, "Make an M8 x 30 hex bolt.");
  await page.getByRole("tab", { name: "Analysis" }).click();
  await expect(page.getByText(/ISO 68-1 basic profile/)).toBeVisible();
  await settle(page, 2000);
  await shot(page, "10-iso-thread-bolt");
});

test("11 helical gear pair", async ({ page }) => {
  test.setTimeout(180_000);
  await ask(page, "Design a 3:1 helical gear pair, module 1.5, 20° helix.");
  await page.getByRole("tab", { name: "Analysis" }).click();
  await expect(page.getByText(/Overlap contact ratio/)).toBeVisible();
  await settle(page, 2000);
  await shot(page, "11-helical-gear-pair");
});

test("12 lofted duct", async ({ page }) => {
  test.setTimeout(180_000);
  await ask(page, "Make a hollow duct from a 40 x 20 mm rectangle to a 25 mm circle over 50 mm with 2 mm walls");
  await page.getByRole("tab", { name: "Features" }).click();
  await page.locator('[data-feature="1. loft"]').click();
  await settle(page, 2000);
  await shot(page, "12-loft-duct");
});

test("13 FEA: will the bracket hold 5 kg?", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Assistant", exact: true }).click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill("Will it hold 5 kg on the shelf?");
  await box.press("Enter");
  await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 120_000 });
  await settle(page, 2500);
  await shot(page, "13-fea-stress-bracket");
  await page.getByRole("tab", { name: "Assistant", exact: true }).click();
  await expect(page.getByText(/safety factor \d/)).toBeVisible();
  await settle(page, 1200);
  await shot(page, "14-fea-verdict-in-chat");
});

test("15 belt drive in motion", async ({ page }) => {
  test.setTimeout(180_000);
  await ask(page, "Make a GT2 belt drive with a 20-tooth driver and a 60-tooth driven pulley about 80 mm apart.");
  await page.getByRole("tab", { name: "Analysis" }).click();
  await page.getByRole("button", { name: "Play motion" }).click();
  await settle(page, 2500);
  await shot(page, "15-belt-drive-motion");
});

test("16 guided demo tour", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto("/");
  await page.getByRole("button", { name: /Run the guided demo/ }).click();
  await expect(page.getByTestId("tour-caption")).toContainText("2/8", { timeout: 60_000 });
  await expect(page.getByText("Z 18.00 mm")).toBeVisible({ timeout: 60_000 });
  await settle(page, 1500);
  await shot(page, "16-guided-demo-tour");
  await page.getByRole("button", { name: "Stop" }).click();
});

test("17 sizing optimiser", async ({ page }) => {
  test.setTimeout(300_000);
  await page.goto("/");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Assistant", exact: true }).click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill("Make it as light as possible while still holding 5 kg with a safety factor of 2");
  await box.press("Enter");
  await expect(page.getByTestId("opt-result")).toBeVisible({ timeout: 240_000 });
  await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 90_000 });
  await page.getByTestId("opt-result").scrollIntoViewIfNeeded();
  await settle(page, 2500);
  await shot(page, "17-sizing-optimiser");
});
