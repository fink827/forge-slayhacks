import { expect, test } from "@playwright/test";
import { openSysCheck } from "./helpers";

// "Holding torque" (backend/forge/systems/arm.py): whether an arm's motor can hold it and its load, standing still. Real
// backend and CAD kernel; no model is called. The machine is a PETG bar 100 × 20 × 10 mm on a motor's shaft, the shaft 10 mm
// from one end, hung on a wall (tipped 90°) with 0.5 kg at its far corner: 25.4 g × 40 mm and 0.5 kg at 90 mm along, 10 mm
// across make 45.4 N·cm, against the 59 N·cm the motor's datasheet gives.
const LEVER = {
  kind: "system", name: "Lever", ground: "plate",
  parts: [
    { id: "plate", template: "mounting_plate", name: "Plate", material: "steel1018", params: { length: 100, width: 80, thickness: 6, corner_holes: false } },
    { id: "motor", hardware: "stepperonline_17hs19_2004s1", name: "Motor" },
    { id: "arm", template: "custom", name: "Arm", material: "petg", params: { base_shape: "box", length: 100, width: 20, height: 10 } },
  ],
  mates: [
    { a: "plate.bottom", b: "motor.face", kind: "against" },
    { a: "motor.shaft", b: "arm.bottom", kind: "against", offset: "plate.thickness+4", dx: "arm.length/2-10" },
  ],
  joints: [
    { kind: "pass", at: "motor.pilot", through: ["plate"], clearance: 0.3 },
    ...[1, 2, 3, 4].map((n) => ({ kind: "bolt", at: `motor.mount_${n}`, through: ["plate"] })),
    { kind: "pass", at: "motor.shaft", through: ["arm"], clearance: 0.1 },
  ],
  duty: { kind: "arm", payload_kg: 0.5, tilt_deg: 90 },
};

test("An arm's holding torque is on the page like the other checks, and a load the motor cannot hold is refused", async ({ page, request }) => {
  test.setTimeout(480_000);
  const api = { "X-Forge-Client": "arm-1221-spec-holding-torque-box" };
  const made = await (await request.post("/api/systems/saved", { headers: api, data: { spec: LEVER }, timeout: 180_000 })).json();
  const { token } = await (await request.post(`/api/systems/saved/${made.system.id}/share`, { headers: api })).json();
  await page.goto(`/systems?share=${token}`);
  await expect(page.getByTestId("sys-name")).toHaveText("Lever", { timeout: 120_000 });

  // the card: a plain sentence on top; the numbers, the formula and what it assumes under Details
  await page.getByTestId("sys-tab-checks").click();
  const row = page.getByTestId("sys-check-arm_hold");
  await expect(row).toContainText("Motors holding the arm");
  await expect(row.getByRole("img", { name: "Warning" })).toBeVisible();
  await expect(row).toContainText("calculated");
  await expect(page.getByTestId("sys-check-plain-arm_hold")).toContainText("1.3 times the torque it takes to hold the arm stretched out");
  await openSysCheck(page, "arm_hold");
  await expect(row).toContainText("Engineering name: Holding torque");
  await expect(row).toContainText("Arm and the 500 g load");
  await expect(row).toContainText("holding it still takes 45.4 N·cm");
  await expect(row).toContainText("Motor holds 59 N·cm at standstill");
  await expect(row).toContainText("T_need = g · |Σ mᵢ rᵢ| · sin β");
  await expect(row).toContainText("Assumes: the motors are powered and standing still");
  await expect(row).toContainText("is a point mass at the point of Arm furthest from its joint's axis");

  // the duty: its two numbers, like the other jobs'
  await page.getByTestId("sys-tab-part").click();
  const duty = page.getByTestId("sys-duty"), load = page.locator("#duty-payload_kg"), tilt = page.locator("#duty-tilt_deg");
  await expect(duty).toContainText("Load at the tool end");
  await expect(duty).toContainText("Tipped from how it is drawn");
  await expect(load).toHaveValue("0.5");
  await expect(tilt).toHaveValue("90");

  // 1 kg takes 89.8 N·cm, more than the motor holds: the change is refused and the load stays
  const card = page.getByTestId("sys-change");
  await load.fill("1");
  await load.press("Enter");
  await expect(card).toContainText("Change refused", { timeout: 120_000 });
  await expect(page.getByTestId("sys-refused")).toContainText("Holding torque");
  await expect(page.getByTestId("sys-refused")).toContainText("89.8 N·cm");
  await expect(load).toHaveValue("0.5");

  // standing as it is drawn the shaft is upright, and the weight asks nothing of the motor
  await tilt.fill("0");
  await tilt.press("Enter");
  await expect(card).toContainText("Change applied; no check fails", { timeout: 120_000 });
  await page.getByTestId("sys-tab-checks").click();
  await expect(row.getByRole("img", { name: "Pass" })).toBeVisible();
  await expect(page.getByTestId("sys-check-plain-arm_hold")).toContainText("its weight asks no torque of the motors");
  await openSysCheck(page, "arm_hold");
  await expect(row).toContainText("Lying level (the machine on its side, the arm stretched out level) it would take 45.4 N·cm");

  // on a phone the card stays inside the page
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(row).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});
