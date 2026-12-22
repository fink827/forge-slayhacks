import { expect, test } from "@playwright/test";
import { pickPart } from "./helpers";

// Group B of the judge's pass of 2026-12-14: accessibility
// basics (L4), values that don't apply to a Custom part's base shape (L6) and the axis gizmo on a phone (L8).
// Real backend, no mocks.
test.setTimeout(300_000);
const SLOW = { timeout: 90_000 };

test("L4: Systems has one h1, a tablist with a tabpanel, and a named 3D view", async ({ page }) => {
  await page.goto("/parts");
  await page.getByTestId("site-nav").getByRole("link", { name: "Machines" }).click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Machine: Two-wheel robot base");
  const tabs = page.getByRole("tablist", { name: "About this machine" }).getByRole("tab");
  await expect(tabs).toHaveCount(3);                      // Machine, Parts, Checks
  await expect(page.getByRole("tab", { name: "Machine", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.getByTestId("sys-tab-checks").click();
  await expect(page.getByRole("tab", { name: "Checks", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "sys-tab-btn-checks");
  await expect(page.getByRole("img", { name: /^3D view of the machine\./ })).toBeVisible();
  // the existing marker stays for the tests and tools that read it
  await expect(page.getByTestId("sys-tab-checks")).toHaveAttribute("aria-current", "true");
});

test("L4: the Systems tabs work from the keyboard: arrows, Home and End move and select; one Tab stop", async ({ page }) => {
  await page.goto("/parts");
  await page.getByTestId("site-nav").getByRole("link", { name: "Machines" }).click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  const system = page.getByRole("tab", { name: "Machine", exact: true });
  await system.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Parts", exact: true })).toBeFocused();
  await expect(page.getByRole("tab", { name: "Parts", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "Checks", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowRight");                 // wraps to the first
  await expect(system).toBeFocused();
  await page.keyboard.press("ArrowLeft");                  // and back to the last
  await expect(page.getByRole("tab", { name: "Checks", exact: true })).toBeFocused();
  await page.keyboard.press("Home");
  await expect(system).toBeFocused();
  // only the selected tab is a Tab stop
  await expect(page.locator('[role="tablist"] [role="tab"][tabindex="0"]')).toHaveCount(1);
  await expect(page.locator('[role="tablist"] [role="tab"][tabindex="-1"]')).toHaveCount(2);
});

test("L4: an open design has an h1 naming it", async ({ page, request }) => {
  const id = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  const res = await request.post("/api/projects", { data: { template: "bracket" }, headers: { "X-Forge-Client": id }, timeout: 90_000 });
  const name: string = (await res.json()).project.name;
  await page.addInitScript((c) => localStorage.setItem("forge.client", c), id);
  await page.goto("/parts");
  await page.locator("aside button[data-closes-drawer]").filter({ hasText: name }).first().click();
  await expect(page.getByLabel("Design name")).toHaveValue(name, SLOW);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`FORGE: ${name}`);
});

test("L6: a Custom part's values follow its base shape", async ({ page, request }) => {
  const id = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  const res = await request.post("/api/projects", { data: { template: "custom" }, headers: { "X-Forge-Client": id }, timeout: 90_000 });
  const name: string = (await res.json()).project.name;
  await page.addInitScript((c) => localStorage.setItem("forge.client", c), id);
  await page.goto("/parts");
  await page.locator("aside button[data-closes-drawer]").filter({ hasText: name }).first().click();
  await expect(page.getByLabel("Design name")).toHaveValue(name, SLOW);
  await page.getByRole("tab", { name: "Sizes", exact: true }).click();
  const has = (label: string) => page.getByText(label, { exact: true });
  await expect(has("Length").first()).toBeVisible(SLOW);          // box: length, width, height
  await expect(has("Width").first()).toBeVisible();
  await expect(has("Inner diameter")).toHaveCount(0);
  await expect(has("Diameter")).toHaveCount(0);
});

test("L8: on a phone the axis gizmo clears the status chip and the highlight banner on Systems", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/parts");
  await page.getByTestId("site-nav").getByRole("link", { name: "Machines" }).click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await page.waitForTimeout(2500);
  // the gizmo is drawn into the same canvas: find where its red (X axis) pixels are, in CSS pixels from the canvas top
  const reds = () => page.locator("canvas").first().evaluate((c) => {
    const cv = c as HTMLCanvasElement, r = cv.getBoundingClientRect(), k = cv.width / r.width;
    const shot = document.createElement("canvas"); shot.width = cv.width; shot.height = cv.height;
    const g = shot.getContext("2d")!; g.drawImage(cv, 0, 0);
    const d = g.getImageData(Math.floor(cv.width / 2), 0, cv.width - Math.floor(cv.width / 2), cv.height).data, w = cv.width - Math.floor(cv.width / 2);
    let y0 = 1e9, y1 = -1;
    for (let i = 0; i < d.length; i += 4) if (d[i] > 220 && d[i + 1] < 90 && d[i + 2] < 90) { const y = Math.floor(i / 4 / w) / k; y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
    const chip = document.querySelector('[data-testid="sys-summary"]')!.getBoundingClientRect();
    return { y0, y1, h: r.height, chipTop: chip.top - r.top };
  });
  const at = await reds();
  expect(at.y1).toBeGreaterThan(0);
  expect(at.y0).toBeGreaterThan(90);                 // below the explode slider and the highlight banner (top 44 to about 84 px)
  expect(at.y1).toBeLessThan(at.chipTop);            // and above the status chip
});

test("L8: in a short window the Systems gizmo stays inside the view", async ({ page }) => {
  await page.setViewportSize({ width: 568, height: 320 });
  await page.goto("/parts");
  await page.getByTestId("site-nav").getByRole("link", { name: "Machines" }).click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await page.waitForTimeout(2500);
  const at = await page.locator("canvas").first().evaluate((c) => {
    const cv = c as HTMLCanvasElement, r = cv.getBoundingClientRect(), k = cv.width / r.width;
    const shot = document.createElement("canvas"); shot.width = cv.width; shot.height = cv.height;
    const g = shot.getContext("2d")!; g.drawImage(cv, 0, 0);
    const d = g.getImageData(0, 0, cv.width, cv.height).data;
    let n = 0, y0 = 1e9;
    for (let i = 0; i < d.length; i += 4) if (d[i] > 220 && d[i + 1] < 90 && d[i + 2] < 90) { n++; y0 = Math.min(y0, Math.floor(i / 4 / cv.width) / k); }
    return { n, y0, h: r.height };
  });
  expect(at.h).toBeGreaterThan(40);
  expect(at.n).toBeGreaterThan(20);                  // the gizmo's X axis is drawn inside the canvas
});

test("L6: Systems lists every value of a Custom part, whatever its base shape", async ({ page }) => {
  await page.goto("/parts");
  await page.getByTestId("site-nav").getByRole("link", { name: "Machines" }).click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example-gripper").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-finger gripper", SLOW);
  await pickPart(page, "finger_a");
  const panel = page.getByTestId("sys-part-panel");
  // a Custom part with a box base: the cylinder and tube values are listed too (a link or a feature expression may read one)
  for (const label of ["Length", "Width", "Height", "Diameter", "Inner diameter"]) await expect(panel.getByText(label, { exact: true })).toBeVisible();
});

test("L4 (Codex rc23): a project with no geometry has one h1, not two", async ({ page, request }) => {
  const id = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  const res = await request.post("/api/projects", { data: { template: "bracket" }, headers: { "X-Forge-Client": id }, timeout: 90_000 });
  const project = (await res.json()).project;
  await page.addInitScript((c) => localStorage.setItem("forge.client", c), id);
  // the saved project comes back without a head version: it opens with no model, on the start screen's empty state
  await page.route(new RegExp(`/api/projects/${project.id}$`), async (route) => {
    const r = await route.fetch();
    const body = await r.json();
    await route.fulfill({ response: r, json: { ...body, head_version_id: null } });
  });
  await page.goto("/parts");
  await page.locator("aside button[data-closes-drawer]").filter({ hasText: project.name }).first().click();
  await expect(page.getByLabel("Design name")).toHaveValue(project.name, SLOW);
  await expect(page.locator("[data-landing]")).toBeVisible(SLOW);          // the start screen's empty state is showing
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`FORGE: ${project.name}`);
});

test("rc23 Low: a change the visitor makes while the demo's result caption shows ends the demo on that page", async ({ page }) => {
  test.setTimeout(600_000);
  await page.goto("/parts");
  await page.getByTestId("how-it-works").click();
  await page.getByTestId("tour-full").click();   // the first button is now the short tour (e2e/demo-1216.spec.ts)
  const cap = page.getByTestId("tour-caption");
  await expect(cap).toContainText("7/9", { timeout: 240_000 });
  await expect(page).toHaveURL(/\/systems\?example=robot_chassis$/);
  await expect(cap).toContainText(/A whole machine: wheel_l\.diameter \d+ → \d+\. What else changed:/, { timeout: 180_000 });
  // the visitor puts the wheel back by hand, unsaved
  const dia = page.locator("#sys-diameter");
  await dia.fill("90");
  await dia.press("Enter");
  await expect(cap).toHaveCount(0, { timeout: 30_000 });                  // the demo has stopped
  await page.waitForTimeout(25_000);                                      // longer than the caption's reading time
  await expect(page).toHaveURL(/\/systems\?example=robot_chassis$/);     // and did not go on to Parts
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base");
});
