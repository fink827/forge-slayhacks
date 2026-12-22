import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { openRun, pickPart } from "./helpers";

// "Run it" (backend/forge/systems/motion.py, components/systems/RunMachine.tsx): what turns, read from the drawn scene
const SLOW = { timeout: 240_000 };
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const STILL = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];

/** In one and the same frame: how each named solid is drawn turned and shifted, and where the grid is. */
const drawn = (page: Page, names: string[]) => page.evaluate(async (names) => {
  type Obj = { matrixWorld: { elements: number[] }; position: { x: number; y: number }; visible: boolean; type: string; material?: { uniforms?: { sectionSize?: unknown } } };
  const scene = (document.querySelector("canvas") as unknown as { __forgeScene: { getObjectByName(n: string): Obj | undefined; traverse(f: (o: Obj) => void): void } }).__forgeScene;
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  let grid = { x: 0, y: 0 };
  scene.traverse((o) => { if (o.material?.uniforms?.sectionSize) grid = { x: o.position.x, y: o.position.y }; });
  return { solids: names.map((n) => Array.from(scene.getObjectByName(n)!.matrixWorld.elements, (x) => x + 0)), grid, object: scene.getObjectByName("held-object")?.visible ?? null };
}, names);
const aboutY = (m: number[]) => Math.atan2(m[8], m[0]) * 180 / Math.PI;   // the angle of a turn about +y
const aboutZ = (m: number[]) => Math.atan2(m[1], m[0]) * 180 / Math.PI;
const wrap = (d: number, full: number) => ((d + full / 2) % full + full) % full - full / 2;

for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test(`${size.width} px: the robot base drives without its wheels slipping, pauses, and goes back to how it was built`, async ({ page }) => {
    test.setTimeout(400_000);
    await page.setViewportSize(size);
    let asked = 0;
    page.on("request", (r) => { if (r.url().endsWith("/api/systems/motion")) asked++; });
    await page.goto("/systems?example=robot_chassis");
    const run = page.getByTestId("sys-run"), panel = page.getByTestId("sys-run-panel");
    await expect(run).toHaveText("Run it", SLOW);
    await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning");
    await expect(panel).toHaveCount(0);
    expect(asked).toBe(0);                                  // nothing moves, and nothing is asked, before the click
    const parts = ["wheel_l", "wheel_r", "motor_l/Shaft", "deck", "motor_l/Motor"];
    await page.waitForFunction(() => {            // the 3D view is a piece of code of its own, and is drawn a moment later
      const c = document.querySelector("canvas") as unknown as { __forgeScene?: { getObjectByName(n: string): unknown } } | null;
      return !!c?.__forgeScene?.getObjectByName("wheel_l");
    });
    expect((await drawn(page, parts)).solids).toEqual(parts.map(() => STILL));

    await run.focus();
    await page.keyboard.press("Enter");
    await expect(run).toHaveText("Pause");
    await openRun(page);
    await expect(panel).toContainText("63.7 rev/min");      // 0.3 m/s on a 90 mm wheel
    await expect(panel).toContainText("0.3 m/s");
    await expect(page.getByTestId("sys-run-speed")).toHaveText("Shown at its real speed");
    await page.waitForTimeout(400);
    const a = await drawn(page, parts), b = await drawn(page, parts);
    const left = wrap(aboutY(b.solids[0]) - aboutY(a.solids[0]), 360);
    expect(Math.abs(left)).toBeGreaterThan(1);
    expect(wrap(aboutY(b.solids[1]) - aboutY(a.solids[1]), 360)).toBeCloseTo(left, 3);   // both the same way round
    expect(b.solids[2]).toEqual(b.solids[0]);                                            // the shaft goes with its wheel
    expect(b.solids[3]).toEqual(STILL);
    expect(b.solids[4]).toEqual(STILL);
    // no slip: the ground goes by as fast as the rim, backwards when the wheel rolls forwards (the grid repeats every 50 mm)
    expect(wrap(b.grid.x - a.grid.x, 50)).toBeCloseTo(wrap(-left * Math.PI / 180 * 45, 50), 2);

    await run.click();
    await expect(run).toHaveText("Run it");
    const held = await drawn(page, parts);
    await page.waitForTimeout(300);
    expect((await drawn(page, parts)).solids).toEqual(held.solids);

    const check = page.getByTestId("sys-run-check");
    await expect(check).toHaveAttribute("data-status", "clear", SLOW);
    await expect(check).toContainText("Turned through 360° in 24 steps: no part runs into another.");
    await expect(page.getByTestId("sys-checks-pill")).toContainText("9 of 10 checks pass, 1 warning");  // it counts from now on
    await expect(page.getByTestId("sys-fix")).toHaveCount(0);
    expect(await sideScroll(page)).toBe(0);
    for (const id of ["sys-run", "sys-run-reset", "sys-run-panel"]) {
      const r = (await page.getByTestId(id).boundingBox())!;
      expect(r.x).toBeGreaterThanOrEqual(0);
      expect(r.x + r.width).toBeLessThanOrEqual(size.width);
    }

    await page.getByTestId("sys-run-details").locator("summary").click();
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" ")}`)).toEqual([]);

    // a hidden tab pauses it
    await run.click();
    await expect(run).toHaveText("Pause");
    await page.evaluate(() => { Object.defineProperty(document, "hidden", { value: true, configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
    await expect(run).toHaveText("Run it");

    await page.getByTestId("sys-run-reset").click();
    await expect(panel).toHaveCount(0);
    const back = await drawn(page, parts);
    expect(back.solids).toEqual(parts.map(() => STILL));
    expect(back.grid).toEqual({ x: 0, y: 0 });
    await expect(page.getByTestId("sys-checks-pill")).toContainText("9 of 10 checks pass");              // also when it stands still again
    expect(asked).toBe(1);
  });
}

test("the gear reduction turns at 18 : 45 the other way round, also exploded; an edit stops it", async ({ page }) => {
  test.setTimeout(500_000);
  await page.emulateMedia({ reducedMotion: "reduce" });      // nothing plays by itself; the visitor's own click still runs it
  await page.goto("/systems?example=gear_reduction");
  await expect(page.getByTestId("sys-run")).toHaveText("Run it", SLOW);
  await expect(page.getByTestId("sys-checks-pill")).toContainText("9 of 12 checks pass");
  await page.getByTestId("sys-tab-checks").click();
  await expect(page.getByTestId("sys-check-not-run")).toContainText("Not run yet");
  await expect(page.getByTestId("sys-check-motion")).toHaveCount(0);
  await page.getByTestId("sys-run").click();
  await openRun(page);
  const parts = ["pinion", "gear", "shaft", "back"];
  for (const explode of ["0", "1"]) {
    await page.getByTestId("sys-explode").fill(explode);
    await page.waitForTimeout(300);
    const a = await drawn(page, parts), b = await drawn(page, parts);
    const [pinion, gear, shaft] = [0, 1, 2].map((i) => wrap(aboutZ(b.solids[i]) - aboutZ(a.solids[i]), 360));
    expect(Math.abs(pinion)).toBeGreaterThan(0.5);
    expect(gear / pinion).toBeCloseTo(-0.4, 3);
    expect(shaft).toBeCloseTo(gear, 6);
    expect(b.solids[3]).toEqual(a.solids[3]);
  }
  await expect(page.getByTestId("sys-run-speed")).toContainText("The design gives no speed; shown with Motor at 20 rev/min");
  await expect(page.getByTestId("sys-run-check")).toContainText("no part runs into another", SLOW);
  await page.getByTestId("sys-run-details").locator("summary").click();
  await expect(page.getByTestId("sys-run-details")).toContainText("12 positions across one tooth pitch");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("10 of 13 checks pass");
  await expect(page.getByTestId("sys-check-motion")).toContainText("Interference in motion");
  await expect(page.getByTestId("sys-check-motion")).toContainText("no part runs into another");
  await expect(page.getByTestId("sys-check-not-run")).toHaveCount(0);

  await pickPart(page, "back");
  const t = page.locator("#sys-width");
  await t.fill("86");
  await t.press("Enter");
  await expect(page.getByTestId("sys-run")).toHaveText("Run it");
  await expect(page.getByTestId("sys-run-panel")).toHaveCount(0);
  await expect(page.getByTestId("sys-change")).toBeVisible(SLOW);
  await expect(page.getByTestId("sys-checks-pill")).toContainText("of 12 checks pass");     // another machine: it has not run yet
});

test("the gripper closes on its object, and its slider goes no further than the object", async ({ page }) => {
  test.setTimeout(400_000);
  await page.goto("/systems?example=gripper");
  await expect(page.getByTestId("sys-run")).toHaveText("Run it", SLOW);
  await page.getByTestId("sys-run").click();
  await openRun(page);
  const live = page.getByTestId("sys-run-live"), slider = page.getByTestId("sys-pose");
  // looked at in every frame: the fingers stay on the object for a moment only
  await page.waitForFunction(() => /On the 40 mm object\s*14\.0°/.test(document.querySelector("[data-testid=sys-run-live]")?.textContent ?? ""), undefined, { polling: "raf", ...SLOW });
  await slider.fill("4.8");                                     // taking hold of the slider pauses it; the object is in the way
  await expect(page.getByTestId("sys-run")).toHaveText("Run it");
  await expect(page.getByTestId("sys-pose-value")).toHaveText("14.0°");
  await expect(live).toContainText("On the 40 mm object");
  expect((await drawn(page, ["finger_a"])).object).toBe(true);
  await slider.fill("21");
  const at = await drawn(page, ["finger_a", "finger_b"]);
  expect(aboutZ(at.solids[0])).toBeCloseTo(-aboutZ(at.solids[1]), 4);
  expect(Math.abs(aboutZ(at.solids[0]))).toBeCloseTo(21, 4);
  await expect(page.getByTestId("sys-run-check")).toContainText("the fingers reach the object and no part runs into another", SLOW);
  await page.getByTestId("sys-run-reset").click();
  await expect(page.getByTestId("sys-pose-value")).toHaveText("0°");
  expect((await drawn(page, ["finger_a", "finger_b"])).solids).toEqual([STILL, STILL]);
});

test("an arm that meets the base is stepped through first, then stops where the two touch; a plate has nothing to run", async ({ page }) => {
  test.setTimeout(400_000);
  // the Architect's example: a motor on a stand, here with a level arm on its shaft over a wide base
  const bolt = (at: string, title: string, more = {}) => ({ kind: "bolt", at, through: ["bracket"], title, ...more });
  const spec = {
    kind: "system", name: "Motor arm", ground: "base",
    parts: [
      { id: "base", template: "mounting_plate", name: "Base", material: "petg", params: { length: 90, width: 140, thickness: 6, corner_holes: false } },
      { id: "bracket", template: "bracket", name: "Motor bracket", material: "petg", params: { base_length: 50, thickness: 4, base_holes: 2, upright_holes: 0 } },
      { id: "motor", hardware: "nema17", name: "Motor" },
      { id: "arm", template: "custom", name: "Arm", material: "petg", params: { base_shape: "box", length: 110, width: 14, height: 6 } }],
    links: [{ set: "bracket.width", to: "motor.flange + 4" }, { set: "bracket.upright_height", to: "motor.flange + bracket.thickness + 10" }, { set: "bracket.hole_diameter", to: 3.4 }],
    mates: [{ a: "base.top", b: "bracket.base_bottom", kind: "against" }, { a: "bracket.upright_inner", b: "motor.face", kind: "against" },
      { a: "motor.shaft", b: "arm.bottom", kind: "align", offset: "motor.shaft_length - arm.height / 2" }],
    joints: [{ kind: "pass", at: "motor.pilot", through: ["bracket"], clearance: 0.3, title: "Pilot" }, { kind: "pass", at: "motor.shaft", through: ["arm"], clearance: 0.1, title: "Shaft" },
      ...[1, 2, 3, 4].map((i) => bolt(`motor.mount_${i}`, `Motor screw ${i}`)), ...[1, 2].map((i) => bolt(`bracket.base_hole_${i}`, `Bracket screw ${i}`, { size: "M3", into: "base" }))],
  };
  await page.route("**/api/systems/examples", (r) => r.fulfill({ json: { examples: [{ id: "robot_chassis", name: "Motor arm", spec }] } }));
  await page.goto("/systems");
  const run = page.getByTestId("sys-run"), check = page.getByTestId("sys-run-check");
  await expect(run).toHaveText("Run it", SLOW);
  await run.click();
  await expect(check).toHaveAttribute("data-status", "collision", SLOW);
  await expect(check).toContainText(/Arm meets Base after 25\.\d°/);
  // while the run shows that failure, the Machine tab never says that every check passes
  await expect(page.getByTestId("sys-found").locator("h3")).toHaveText(/^(The other checks pass|What to look at before you build it)$/);
  await expect(page.getByTestId("sys-run-assumed")).toContainText("Nothing in the design fixes Arm to the shaft of Motor");
  await expect(page.getByTestId("sys-run-live")).toContainText(/25\.\d°/, SLOW);
  await expect(run).toHaveText("Run it");                     // it stands where they touch
  await run.click();                                          // and goes back the other way, to where they touch again
  await expect(run).toHaveText("Pause");
  await expect(run).toHaveText("Run it", SLOW);
  await expect(page.getByTestId("sys-run-live")).toContainText(/25\.\d°/);

  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-new").getByRole("button", { name: "Start with a mounting plate" }).click();
  await expect(page.getByTestId("sys-name")).toHaveText("Mounting plate", SLOW);
  await expect(run).toBeDisabled();                           // the button stays in its place, greyed out, and says why
  await expect(run).toHaveAttribute("title", /\S/);
  await expect(page.getByTestId("sys-run-check")).toHaveCount(0);
});
