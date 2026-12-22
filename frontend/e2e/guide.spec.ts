// "Build it": the machine on screen as steps for a person at a workbench (components/systems/BuildGuide.tsx).
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type * as THREE from "three";

const PHONE = { width: 390, height: 844 };
const guide = (p: Page) => p.getByTestId("guide");
const ready = (p: Page) => expect(p.getByTestId("guide-start")).toBeEnabled({ timeout: 240_000 });

/** Per part that is drawn: how far it stands from where the machine has it, in mm. */
const drawn = (p: Page) => p.evaluate(() => {
  const c = document.querySelector("canvas") as (HTMLCanvasElement & { __forgeScene?: THREE.Scene }) | null;
  const out: Record<string, number> = {};
  c?.__forgeScene?.traverse((o) => { if (o.userData.part && o.visible) { const e = o.matrix.elements; out[o.userData.part] = Math.hypot(e[12], e[13], e[14]) + Math.abs(e[0] - 1) + Math.abs(e[5] - 1); } });
  return out;
});

test("a phone: lay out, tick, step through, and come back to the same place", async ({ page }) => {
  test.setTimeout(400_000);
  await page.setViewportSize(PHONE);
  await page.goto("/systems?example=robot_chassis");
  await expect(page.getByTestId("sys-checks-pill")).toBeVisible({ timeout: 120_000 });
  await page.getByTestId("sys-guide").click();
  await expect(page).toHaveURL(/example=robot_chassis&guide=1/);
  await ready(page);
  await expect(page.getByTestId("guide-checked")).toContainText("A straight hex key reaches all 16 screws");
  await expect(page.getByTestId("guide-checked")).toContainText("Step 7: the right motor has to be tipped");
  await page.getByTestId("guide-tick").first().click();
  await expect(page.getByTestId("guide-ticked")).toHaveText("1 of 13");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  await page.getByTestId("guide-start").click();
  await expect(guide(page)).toHaveAttribute("data-at", "1");
  await expect(guide(page)).toHaveAttribute("data-phase", "done", { timeout: 60_000 });
  const first = await drawn(page);
  expect(Object.keys(first).sort()).toEqual(["deck", "screw_1", "skid_front"]);          // what is still to come is not drawn
  expect(Math.max(...Object.values(first))).toBeLessThan(1e-4);                         // and what is built is in its place
  for (const b of ["guide-next", "guide-back", "guide-again"]) expect((await page.getByTestId(b).boundingBox())!.height).toBeGreaterThanOrEqual(44);

  // left half way and gone on: nothing stays where it was on its way in
  await page.getByTestId("guide-next").click();
  await page.waitForTimeout(1300);
  await page.getByTestId("guide-next").click();
  await expect(guide(page)).toHaveAttribute("data-phase", "done", { timeout: 60_000 });
  expect(Math.max(...Object.values(await drawn(page)))).toBeLessThan(1e-4);

  await page.reload();
  await expect(guide(page)).toHaveAttribute("data-at", "3", { timeout: 240_000 });
  await page.getByTestId("guide-jump").selectOption("0");
  await expect(page.getByTestId("guide-ticked")).toHaveText("1 of 13");
  await page.getByTestId("guide-close").click();
  await expect(page.getByTestId("sys-guide")).toBeVisible();
  await expect(page).toHaveURL(/example=robot_chassis$/);
});

test("the second motor is shown tipped on its way in", async ({ page }) => {
  await page.goto("/systems?example=robot_chassis&guide=1");
  await ready(page);
  await page.getByTestId("guide-jump").selectOption("7");
  await expect(page.getByTestId("guide-sheet")).toContainText("the left motor leaves only 16 mm");
  await expect.poll(async () => (await drawn(page)).motor_r ?? 0, { timeout: 30_000, intervals: [50] }).toBeGreaterThan(20);
  await expect(guide(page)).toHaveAttribute("data-phase", "done", { timeout: 60_000 });
  expect((await drawn(page)).motor_r).toBeLessThan(1e-4);
});

test("keys, the browser's Back, and no motion for who asked for none", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/systems?example=gripper");
  await expect(page.getByTestId("sys-guide")).toBeEnabled({ timeout: 120_000 });
  await page.getByTestId("sys-guide").click();
  await ready(page);
  await page.getByTestId("guide-start").click();
  await expect(page.getByTestId("view-loading")).toHaveCount(0);
  const apart = (await drawn(page)).motor;
  expect(apart).toBeGreaterThan(20);                         // beside its place, and it stays there
  await page.waitForTimeout(1500);
  expect((await drawn(page)).motor).toBe(apart);
  await page.getByTestId("guide-again").click();             // "Show it in place"
  await expect.poll(async () => (await drawn(page)).motor).toBeLessThan(1e-4);
  await page.keyboard.press("ArrowRight");
  await expect(guide(page)).toHaveAttribute("data-at", "2");
  await expect(page.getByTestId("guide").getByRole("status")).toContainText("Step 2 of 10. Slide the drive gear onto the motor's shaft");
  await page.keyboard.press("ArrowLeft");
  await expect(guide(page)).toHaveAttribute("data-at", "1");
  await page.goBack();
  await expect(page.getByTestId("sys-guide")).toBeVisible();
  await expect(page).toHaveURL(/example=gripper$/);
});

test("a machine that is only on this page survives a reload", async ({ page }) => {
  test.setTimeout(300_000);
  await page.goto("/systems?recorded=h2_inspection_bridge");
  await page.getByTestId("sys-recorded-build").click({ timeout: 120_000 });
  await expect(page.getByTestId("sys-proposal")).toBeVisible({ timeout: 120_000 });
  await page.getByTestId("sys-guide").click();
  await expect(page).toHaveURL(/guide=\w{6,}$/);
  await ready(page);
  await expect(page.getByTestId("guide-checked")).toContainText("A straight hex key reaches all 4 screws");
  await page.getByTestId("guide-start").click();
  await page.reload();
  await expect(guide(page)).toHaveAttribute("data-at", "1", { timeout: 240_000 });
  await expect(page.getByTestId("guide-sheet")).toContainText("2 M4×25 screws");
});

test("readable by rule, on a phone and a desktop", async ({ page }) => {
  for (const size of [PHONE, { width: 1440, height: 900 }]) {
    await page.setViewportSize(size);
    await page.goto("/systems?example=gear_reduction&guide=1");
    await ready(page);
    for (const at of ["0", "7", "10"]) {
      await page.getByTestId("guide-jump").selectOption(at);
      const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
      expect(r.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" | ")}`)).toEqual([]);
    }
  }
});

test("the front page leads to the gripper's steps, and Back leads home", async ({ page }) => {
  test.setTimeout(300_000);
  await page.goto("/");
  await page.getByTestId("home-guide").click();
  await ready(page);
  await expect(page.getByRole("heading", { name: "Lay out your parts" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Two-finger gripper");
  await page.goBack();
  await expect(page.getByTestId("home-guide")).toBeVisible();
});
