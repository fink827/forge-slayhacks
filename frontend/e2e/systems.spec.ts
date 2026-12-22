import { expect, test } from "@playwright/test";
import { openSysCheck, pickPart } from "./helpers";

// FORGE Systems (brief 10): several parts as one design. Real backend, real CAD kernel: the robot
// base is built, measured and checked on the server for every step below. No model is called.
test("Systems: the robot base opens, an edit shows what else changed, a breaking edit is refused", async ({ page }) => {
  test.setTimeout(480_000);
  await page.goto("/parts");
  await page.getByTestId("site-nav").getByRole("link", { name: "Machines" }).click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", { timeout: 60_000 });
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning");
  await expect(page.getByTestId("sys-summary")).toContainText("170 × 160 × 90 mm");
  await expect(page.getByTestId("sys-summary")).toContainText("25 parts");
  await expect(page.locator("canvas")).toBeVisible();

  // a purchased part names the documents its numbers come from
  await pickPart(page, "motor_l");
  await expect(page.getByTestId("sys-source")).toContainText("DWG A0842");
  await expect(page.getByTestId("sys-part-panel")).toContainText("390 g (datasheet)");

  // a value another part drives is shown with its rule and has no input
  await pickPart(page, "wheel_l");
  await expect(page.getByTestId("driven-bore_diameter")).toContainText("5");
  await expect(page.getByTestId("driven-flat_depth")).toContainText("0.5");
  await expect(page.getByTestId("sys-part-panel")).toContainText("motor_l.shaft_diameter - motor_l.shaft_flat_across");

  // an edit: the other wheel and both skids follow, and no check fails
  const dia = page.locator("#sys-diameter");
  await dia.fill("100");
  await dia.press("Enter");
  const card = page.getByTestId("sys-change");
  await expect(card).toContainText("Change applied; no check fails", { timeout: 60_000 });
  await expect(card).toContainText("wheel_l.diameter: 90 → 100");
  const also = page.getByTestId("sys-also-changed");
  await expect(also).toContainText("wheel_r.diameter: 90 → 100");
  await expect(also).toContainText("skid_front.height: 8.35 → 13.35");
  await expect(page.getByTestId("sys-summary")).toContainText("× 100 mm");

  // an edit that makes parts overlap is refused, and the value goes back
  await pickPart(page, "deck");
  const width = page.locator("#sys-width");
  await width.fill("40");
  await width.press("Enter");
  await expect(card).toContainText("Change refused", { timeout: 60_000 });
  await expect(page.getByTestId("sys-refused")).toContainText("overlap");
  await expect(width).toHaveValue("120");

  // undo returns to the first build
  await page.getByTestId("sys-undo").click();
  await expect(page.getByTestId("sys-summary")).toContainText("170 × 160 × 90 mm");

  // the checks say what each rests on; the calculated ones show their formula and assumptions
  await page.getByTestId("sys-tab-checks").click();
  await expect(page.getByTestId("sys-check-ground")).toContainText("measured");
  await openSysCheck(page, "drive");
  await expect(page.getByTestId("sys-check-drive")).toContainText("59.0 N·cm");
  await expect(page.getByTestId("sys-check-drive")).toContainText("Assumes: rolling resistance");
  await expect(page.getByTestId("sys-checks")).toContainText("has not been built or tested physically");

  // the duty: a payload the motors cannot move is accepted as a change, and the check fails
  await pickPart(page, "deck");
  await page.locator("canvas").click({ position: { x: 5, y: 300 } });   // empty space: back to the system
  await page.getByTestId("sys-tab-part").click();
  const payload = page.locator("#duty-payload_kg");
  await expect(payload).toHaveValue("1");
  await payload.fill("30");
  await payload.press("Enter");
  await expect(card).toContainText("Drive torque now fails", { timeout: 60_000 });
  await expect(page.getByTestId("sys-checks-pill")).toContainText("1 of 9 checks fail");
  await page.getByTestId("sys-undo").click();
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning");

  // the parts list names what to buy and where its dimensions come from
  await page.getByTestId("sys-tab-bom").click();
  await expect(page.getByTestId("sys-bom")).toContainText("ISO 4762 M3×8");
  await expect(page.getByTestId("sys-bom")).toContainText("StepperOnline 17HS19-2004S1");

  // the build package leaves as a zip the server read back
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("sys-export-package").click()]);
  expect(dl.suggestedFilename()).toBe("two_wheel_robot_base_build_package.zip");
  await expect(page.getByTestId("sys-file")).toContainText("read every CAD file in it back");

  // the same package again, with a strength analysis of every part whose loads can be derived
  // before it runs, the card says which parts will not be checked, and why: none of them counts as a pass
  const plan = page.getByTestId("sys-strength-plan");
  await expect(page.getByTestId("sys-file-nostrength")).toContainText("Strength was not checked.");
  await expect(plan).toContainText("3 parts can be checked");
  await expect(plan).not.toContainText("will be analysed");
  await expect(page.getByTestId("sys-strength-plan-note")).toContainText(/120 s .*never as a pass/);
  await plan.getByText("4 parts are left out: why").click();
  await expect(page.getByTestId("sys-strength-plan-wont-wheel_l")).toContainText("Left wheel");
  await expect(page.getByTestId("sys-strength-plan-wont").getByRole("listitem")).toHaveCount(4);
  const [dl2] = await Promise.all([page.waitForEvent("download", { timeout: 240_000 }), page.getByTestId("sys-package-strength").click()]);
  expect(dl2.suggestedFilename()).toBe("two_wheel_robot_base_build_package.zip");
  await expect(page.getByTestId("sys-file-strength")).toContainText("3 parts analysed, 4 not checked");
  // after it: each part's verdict and safety factor are on the card, and an unchecked part is not a pass
  await expect(page.getByTestId("sys-file-strength-rows").getByRole("listitem")).toHaveCount(7);
  await expect(page.getByTestId("sys-file-strength-row-bracket_l")).toContainText(/(Pass|Warning|Fail) · safety factor [\d.]+ against 2 asked/);
  await expect(page.getByTestId("sys-file-strength-row-wheel_l")).toContainText("Not checked");
  await expect(page.getByTestId("sys-file-strength-row-wheel_l")).not.toContainText("Pass");
  // and in the part's own panel, instead of a bare "Check strength"
  await pickPart(page, "bracket_l");
  await expect(page.getByTestId("sys-strength-packaged-line")).toContainText(/safety factor [\d.]+ against 2 asked/);
  await expect(page.getByTestId("sys-strength-run")).toHaveText("Check again");
  await pickPart(page, "wheel_l");
  await expect(page.getByTestId("sys-strength-packaged-line")).toContainText("Not checked:");
  await expect(page.getByTestId("sys-strength-packaged")).not.toContainText("Pass");
});

test("Systems: save, change, reopen, and a share link another browser can open but not change", async ({ page, browser }) => {
  test.setTimeout(240_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 60_000 });
  await page.getByTestId("sys-save").click();
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 1", { timeout: 60_000 });
  await expect(page).toHaveURL(/\/systems\?id=[0-9a-f]{12}$/);

  // an accepted change is stored as the next version, and survives a reload
  await pickPart(page, "deck");
  const length = page.locator("#sys-length");
  await length.fill("180");
  await length.press("Enter");
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 2", { timeout: 60_000 });
  await page.reload();
  await expect(page.getByTestId("sys-summary")).toContainText("180 × 160 × 90 mm", { timeout: 60_000 });
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 2");

  // share: another browser sees it, is told its changes are not saved, and has no Save or Share
  await page.getByTestId("sys-share").click();
  const url = await page.getByTestId("sys-link-url").inputValue();
  expect(url).toMatch(/\/systems\?share=[A-Za-z0-9_-]{20,}$/);
  const other = await browser.newContext();
  const visitor = await other.newPage();
  await visitor.goto(url);
  await expect(visitor.getByTestId("sys-summary")).toContainText("180 × 160 × 90 mm", { timeout: 60_000 });
  await expect(visitor.getByTestId("sys-shared-view")).toBeVisible();
  await expect(visitor.getByTestId("sys-save")).toHaveCount(0);
  await expect(visitor.getByTestId("sys-share")).toHaveCount(0);
  await other.close();

  // the New dialog lists the saved system and the example; without a key the architect cannot start
  await page.getByTestId("sys-new-button").click();
  const dlg = page.getByTestId("sys-new");
  await expect(dlg).toContainText("saved · version 2");
  await expect(dlg.getByTestId("sys-design")).toBeDisabled();
  await expect(dlg).toContainText("Expect failures");
  await dlg.getByRole("button", { name: /^Delete / }).first().click();
  await expect(dlg).not.toContainText("saved · version 2");
  await dlg.getByTestId("sys-open-example").click();
  await expect(page.getByTestId("sys-summary")).toContainText("170 × 160 × 90 mm", { timeout: 60_000 });
  await expect(page.getByTestId("sys-saved")).toHaveCount(0);
});

// The second system goes through the same page and the same server code as the first.
test("Systems: the gear reduction opens, a tooth-count edit moves the axis, an impossible load fails a check", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toBeVisible({ timeout: 60_000 });
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example-gear_reduction").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Single-stage gear reduction", { timeout: 60_000 });
  await expect(page.getByTestId("sys-checks-pill")).toContainText("9 of 12 checks pass, 2 warnings, 1 without a result");     // eng-fix 12-14: two rows added (flats: warning; motor shaft load: not checked)
  await expect(page.getByTestId("sys-summary")).toContainText("25 parts");

  // the checks: the mesh is measured, the teeth are calculated, the gear is keyed to its shaft by a flat
  await page.getByTestId("sys-tab-checks").click();
  await expect(page.getByTestId("sys-check-shaft_stress")).toContainText("Shaft stress");
  await expect(page.getByTestId("sys-check-shaft_stress").getByRole("img", { name: "Pass" })).toBeVisible();     // the bought hardened D-shaft: safety factor 2.31 with the factor of 2 assumed at its flat (4.63 before 12-14)
  await expect(page.getByTestId("sys-check-headline-shaft_stress")).toHaveText(/^Pass · safety factor 2\.31 · worst at 15\.0 mm along the shaft$/);
  await expect(page.getByTestId("sys-check-details-shaft_stress")).not.toHaveAttribute("open", "");
  // the paragraph is under Details: open it, then read the material, its strength and the factor in it
  await page.getByTestId("sys-check-details-shaft_stress").getByText("Details").click();
  await expect(page.getByTestId("sys-check-shaft_stress")).toContainText("Bearing steel 100Cr6, hardened");
  await expect(page.getByTestId("sys-check-shaft_stress")).toContainText("1700 MPa");
  await expect(page.getByTestId("sys-check-shaft_stress")).toContainText("safety factor 2.31. 2 or more is asked");     // 1700 / (2 × 367.3): the production check's 4.628 halved by the assumed factor at the flat
  await expect(page.getByTestId("sys-check-shaft_stress")).toContainText("stress-concentration factor of 2 assumed at a flat");
  // eng-fix 12-14: what the flats carry is calculated and warns; the pinion's push on the motor is derived and compared with nothing
  await expect(page.getByTestId("sys-check-headline-flat_torque")).toHaveText(/^Warning · safety factor 0\.289$/);
  await openSysCheck(page, "flat_torque");
  await expect(page.getByTestId("sys-check-flat_torque")).toContainText("173 MPa at its edge against a tensile strength of 50 MPa for PETG");
  await openSysCheck(page, "motor_shaft_load");
  await expect(page.getByTestId("sys-check-motor_shaft_load")).toContainText("Not checked: no sourced radial rating");
  await expect(page.getByTestId("sys-check-bearing_load").getByRole("img", { name: "Pass" })).toBeVisible();
  await expect(page.getByTestId("sys-check-retention").getByRole("img", { name: "Warning" })).toBeVisible();     // the one warning: nothing clamps the bought shaft
  await openSysCheck(page, "retention");
  await expect(page.getByTestId("sys-check-retention")).toContainText("shaft is free toward bearing_back");
  // the bought shaft is a purchased part: its page says so and names its seller's page
  await pickPart(page, "shaft");
  await expect(page.getByTestId("sys-part-head")).toContainText("Output shaft");
  await expect(page.getByText(/^Purchased · .* g \(from its modelled solid\)/)).toBeVisible();
  await expect(page.getByTestId("sys-source")).toContainText("KB-3D");
  await page.getByTestId("sys-tab-checks").click();
  await openSysCheck(page, "mesh");
  await expect(page.getByTestId("sys-check-mesh")).toContainText("47.250 mm apart");
  await expect(page.getByTestId("sys-check-mesh")).toContainText("measured");
  await openSysCheck(page, "teeth");
  await expect(page.getByTestId("sys-check-teeth")).toContainText("safety factor 2.1 against its tensile strength");     // Lewis at 2 × the holding torque since 12-14 (4.2 without the factor)
  await expect(page.getByTestId("sys-check-teeth")).toContainText("Shigley");
  await openSysCheck(page, "coupling");
  await expect(page.getByTestId("sys-check-coupling")).toContainText("the shapes carry the torque");

  // one tooth fewer on the gear: the axes move together and the checks still hold
  await pickPart(page, "gear");
  const teeth = page.locator("#sys-teeth");
  await teeth.fill("44");
  await teeth.press("Enter");
  const card = page.getByTestId("sys-change");
  await expect(card).toContainText("gear.teeth: 45 → 44", { timeout: 60_000 });
  await page.getByTestId("sys-tab-checks").click();
  await openSysCheck(page, "mesh");
  await expect(page.getByTestId("sys-check-mesh")).toContainText("46.500 mm apart");

  // a load the motor cannot hold is accepted as a change, and the torque check fails
  await page.locator("canvas").click({ position: { x: 5, y: 300 } });
  await page.getByTestId("sys-tab-part").click();
  const load = page.locator("#duty-load_torque_ncm");
  await expect(load).toHaveValue("50");
  await load.fill("140");                                               // 132.75 N·cm at the output: 0.95 ×. (120, 1.11 ×, warns since 12-14, as in the other systems)
  await load.press("Enter");
  await expect(card).toContainText("Output torque now fails", { timeout: 60_000 });
  await expect(page.getByTestId("sys-checks-pill")).toContainText("1 of 12 checks fail");
});

// The Open slider draws the turn the gripper's checks measure. The gap is read from the triangles
// where the page has drawn them (each mesh's own world matrix), not from the slider's number.
test("Systems: the gripper's Open slider turns the fingers to the measured jaw opening; systems that do not move have none", async ({ page }) => {
  test.setTimeout(300_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 60_000 });
  await expect(page.getByTestId("sys-explode")).toBeVisible();
  await expect(page.getByTestId("sys-pose")).toHaveCount(0);
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example-gear_reduction").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Single-stage gear reduction", { timeout: 60_000 });
  await expect(page.getByTestId("sys-pose")).toHaveCount(0);

  await page.getByTestId("sys-new-button").click();
  const [res] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith("/api/systems/build") && r.request().method() === "POST", { timeout: 90_000 }),
    page.getByTestId("sys-open-example-gripper").click()]);
  const build = await res.json();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-finger gripper", { timeout: 90_000 });
  const slider = page.getByTestId("sys-pose");
  await expect(slider).toHaveAttribute("max", "30");
  await expect(slider).toHaveValue("0");
  await expect(page.getByTestId("sys-pose-value")).toHaveText("0°");

  const [ga, gb] = build.motion.groups;
  const name = (id: string) => build.parts.find((p: { id: string }) => p.id === id).components[0] as string;
  const fingers = [
    { name: name(build.spec.duty.finger_a), origin: ga.origin, lever: build.duty.lever_mm[0] },
    { name: name(build.spec.duty.finger_b), origin: gb.origin, lever: build.duty.lever_mm[1] }];
  expect(ga.components).toContain(fingers[0].name);
  expect(gb.components).toContain(fingers[1].name);
  /** Smallest distance between the fingers' 1 mm contact strips, from the drawn triangles, and each finger's drawn matrix. */
  const drawn = () => page.evaluate(async ({ fingers, axis }) => {
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));   // let the frame with the new pose render
    type V = [number, number, number];
    type Obj = { matrixWorld: { elements: number[] }; geometry: { attributes: { position: { array: Float32Array } }; index: { array: Uint32Array } } };
    const scene = (document.querySelector("canvas") as unknown as { __forgeScene: { getObjectByName(n: string): Obj } }).__forgeScene;
    const sub = (a: V, b: V): V => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
    const dot = (a: V, b: V) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const u0 = sub(fingers[1].origin as V, fingers[0].origin as V), n = Math.hypot(...u0);
    const u: V = [u0[0] / n, u0[1] / n, u0[2] / n], k = axis as V;
    const v: V = [k[1] * u[2] - k[2] * u[1], k[2] * u[0] - k[0] * u[2], k[0] * u[1] - k[1] * u[0]];   // along the closed fingers
    const strips: V[][] = [], matrices: number[][] = [];
    for (const f of fingers) {
      const mesh = scene.getObjectByName(f.name), P = mesh.geometry.attributes.position.array, I = mesh.geometry.index.array;
      const e = mesh.matrixWorld.elements;
      const at = (i: number): V => [P[3 * i], P[3 * i + 1], P[3 * i + 2]];
      const y = (p: V) => dot(sub(p, f.origin as V), v);
      const lo = f.lever - 0.5, hi = f.lever + 0.5, pts: V[] = [];
      for (let i = 0; i < P.length / 3; i++) if (y(at(i)) >= lo - 1e-6 && y(at(i)) <= hi + 1e-6) pts.push(at(i));
      for (let t = 0; t < I.length; t += 3) for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) {
        const pa = at(I[t + a]), pb = at(I[t + b]), ya = y(pa), yb = y(pb);
        for (const cut of [lo, hi]) if ((ya - cut) * (yb - cut) < 0) {
          const s = (cut - ya) / (yb - ya);
          pts.push([pa[0] + s * (pb[0] - pa[0]), pa[1] + s * (pb[1] - pa[1]), pa[2] + s * (pb[2] - pa[2])]);
        }
      }
      strips.push(pts.map((p): V => [e[0] * p[0] + e[4] * p[1] + e[8] * p[2] + e[12], e[1] * p[0] + e[5] * p[1] + e[9] * p[2] + e[13],
                                     e[2] * p[0] + e[6] * p[1] + e[10] * p[2] + e[14]]));
      matrices.push(Array.from(e));
    }
    let gap = Infinity;
    for (const p of strips[0]) for (const q of strips[1]) gap = Math.min(gap, Math.hypot(...sub(p, q)));
    return { gap, matrices };
  }, { fingers, axis: ga.axis as number[] });

  // closed, as built: the 4 mm the check measured, and nothing is moved
  const closed = await drawn();
  expect(closed.gap).toBeCloseTo(build.duty.jaw.closed_mm, 2);
  expect(closed.matrices[0]).toEqual([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);

  // fully open: the gap on screen is the Jaw opening check's open value
  await slider.fill("30");
  await expect(page.getByTestId("sys-pose-value")).toHaveText("30°");
  const open = await drawn();
  expect(build.duty.jaw.open_mm).toBeCloseTo(75.741, 2);
  expect(open.gap).toBeCloseTo(build.duty.jaw.open_mm, 2);
  await page.getByTestId("sys-tab-checks").click();
  await openSysCheck(page, "jaw");
  await expect(page.getByTestId("sys-check-jaw")).toContainText(`${open.gap.toFixed(2)} mm`);
  // the two fingers turn opposite ways by the same angle (31 teeth each): the rotations are each other's inverse
  const rot = (m: number[]) => [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]];
  const [ra, rb] = open.matrices.map(rot);
  [0, 1, 2].forEach((i) => [0, 1, 2].forEach((j) => expect(ra[3 * i + j]).toBeCloseTo(rb[3 * j + i], 6)));
  expect((ra[0] + ra[4] + ra[8] - 1) / 2).toBeCloseTo(Math.cos(Math.PI / 6), 6);

  // halfway, then with the exploded view as well: the turn stays, the solid is only shifted
  await slider.fill("15");
  const half = await drawn();
  expect(half.gap).toBeGreaterThan(closed.gap + 10);
  expect(half.gap).toBeLessThan(open.gap - 10);
  await page.getByTestId("sys-explode").fill("1");
  const both = await drawn();
  expect(rot(both.matrices[0])).toEqual(rot(half.matrices[0]));
  expect(both.matrices[0].slice(12, 15)).not.toEqual(half.matrices[0].slice(12, 15));

  // back to closed and unexploded: exactly as built
  await page.getByTestId("sys-explode").fill("0");
  await slider.fill("0");
  expect((await drawn()).matrices).toEqual(closed.matrices);
});

// Phone width: the same page in one column. The parts list is a tab of the panel, the buttons share one row.
// The third system, and the strength check that runs only when asked.
test("Systems: the gripper opens with its measured jaw, and a bracket's strength is analysed on request", async ({ page }) => {
  test.setTimeout(300_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 60_000 });

  // strength of the left motor bracket under the loads the robot base puts on it: a real FEA run
  await pickPart(page, "bracket_l");
  await page.getByTestId("sys-strength-run").click();
  const res = page.getByTestId("sys-strength-result");
  await expect(res).toContainText("Pass", { timeout: 180_000 });
  await expect(res).toContainText("calculated");
  // the headline first, from the check's own fields; the paragraph under "Details" (closed until opened)
  await expect(page.getByTestId("sys-strength-headline")).toContainText(/^Pass · safety factor [\d.]+ against 2 asked$/);
  await expect(page.getByTestId("sys-strength-details")).not.toHaveAttribute("open", "");
  await page.getByTestId("sys-strength-details").getByText("Details").click();
  await expect(res).toContainText("MPa");
  await expect(res).toContainText("Assumes:");
  // a wheel's load case is not modelled: said, not passed
  await pickPart(page, "wheel_l");
  await page.getByTestId("sys-strength-run").click();
  await expect(page.getByTestId("sys-strength-result")).toContainText("Not checked", { timeout: 120_000 });

  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example-gripper").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-finger gripper", { timeout: 90_000 });
  await expect(page.getByTestId("sys-checks-pill")).toContainText("12 of 13 checks pass, 1 warning");     // the 13th, Torque through the flats, warns (12-14)
  await page.getByTestId("sys-tab-checks").click();
  await openSysCheck(page, "jaw");
  await expect(page.getByTestId("sys-check-jaw")).toContainText("8.75 mm closed");
  await expect(page.getByTestId("sys-check-jaw")).toContainText("75.74 mm");
  await openSysCheck(page, "grip");
  await expect(page.getByTestId("sys-check-grip")).toContainText("3.68 N");

  // an object wider than the jaw opens is accepted as a change, and the jaw check fails
  await page.locator("canvas").click({ position: { x: 5, y: 300 } });
  await page.getByTestId("sys-tab-part").click();
  const width = page.locator("#duty-object_width");
  await expect(width).toHaveValue("40");
  await width.fill("90");
  await width.press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Jaw opening now fails", { timeout: 90_000 });
});

test("Systems: a check or a refused change shows where it applies in the view", async ({ page }) => {
  test.setTimeout(240_000);
  // the solids drawn highlighted (the parts named) and dimmed (the rest), read from the scene
  const drawn = () => page.evaluate(() => {
    type M = { isMesh?: boolean; name: string; userData: { focus?: boolean; dim?: boolean } };
    const scene = (document.querySelector("canvas") as unknown as { __forgeScene: { traverse(f: (o: M) => void): void } }).__forgeScene;
    const on: string[] = [], dim: string[] = [];
    scene.traverse((o) => { if (o.isMesh && o.userData.focus) on.push(o.name); if (o.isMesh && o.userData.dim) dim.push(o.name); });
    return { on: on.sort(), dim: dim.length };
  });
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 60_000 });

  // checks that pass name no parts, so only the warning (Torque through the flats, since 12-14) can be clicked
  await page.getByTestId("sys-tab-checks").click();
  await expect(page.getByTestId("sys-check-interference")).toContainText("No two parts overlap");
  await expect(page.locator('[data-testid^="sys-check-"][role="button"]')).toHaveCount(1);
  await expect(page.getByTestId("sys-check-flat_torque")).toHaveAttribute("role", "button");

  // a refused change: "Show where" lights the parts the overlap names on the unchanged model
  await pickPart(page, "deck");
  const width = page.locator("#sys-width");
  await width.fill("40");
  await width.press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Change refused", { timeout: 60_000 });
  expect((await drawn()).on).toEqual([]);
  await page.getByTestId("sys-show-where").click();
  await expect(page.getByTestId("sys-focus")).toContainText("Where the refused change fails");
  await expect.poll(async () => (await drawn()).on).toEqual(expect.arrayContaining(["motor_l/Motor", "motor_r/Motor", "bracket_l", "bracket_r"]));
  const lit = await drawn();
  expect(lit.on).not.toContain("deck");
  expect(lit.dim).toBeGreaterThan(0);
  await expect(page.getByTestId("sys-summary")).toContainText("170 × 160 × 90 mm");   // the model is as it was
  await page.getByTestId("sys-show-where").click();                                    // again: cleared
  await expect(page.getByTestId("sys-focus")).toHaveCount(0);
  await expect.poll(drawn).toEqual({ on: [], dim: 0 });   // the scene is drawn a frame after the panel

  // a system saved with that overlap (work in progress is kept): its interference check is clickable
  const H = { "X-Forge-Client": "e2e-check-focus-0001" };
  const ex = await (await page.request.get("/api/systems/examples")).json();
  const bad = JSON.parse(JSON.stringify(ex.examples[0].spec));
  bad.parts.find((p: { id: string }) => p.id === "deck").params.width = 40;
  const saved = await (await page.request.post("/api/systems/saved", { data: { spec: bad }, headers: H })).json();
  const { token } = await (await page.request.post(`/api/systems/saved/${saved.system.id}/share`, { data: {}, headers: H })).json();
  await page.goto(`/systems?share=${token}`);
  await expect(page.getByTestId("sys-checks-pill")).toContainText("checks fail", { timeout: 60_000 });
  // the panel is usable a moment before the 3D scene exists, and `drawn` reads the scene
  await page.waitForFunction(() => !!(document.querySelector("canvas") as unknown as { __forgeScene?: object } | null)?.__forgeScene);
  await page.getByTestId("sys-tab-checks").click();
  const check = page.getByTestId("sys-check-interference");
  await expect(check).toHaveAttribute("role", "button");
  await expect(page.getByTestId("sys-check-ground")).not.toHaveAttribute("role", "button");
  await check.click();
  await expect(check).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("sys-focus")).toContainText("Parts overlapping");
  await expect.poll(async () => (await drawn()).on).toEqual(expect.arrayContaining(["motor_l/Motor", "motor_r/Motor"]));
  await page.locator("canvas").click({ position: { x: 5, y: 300 } });   // empty space clears it
  await expect(page.getByTestId("sys-focus")).toHaveCount(0);
  await expect.poll(async () => (await drawn()).on).toEqual([]);
  await page.request.delete(`/api/systems/saved/${saved.system.id}`, { headers: H });
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("Systems, phone 390 × 844: the robot base fits, a part is picked and changed, the checks open", async ({ page }) => {
    test.setTimeout(240_000);
    await page.goto("/systems");
    await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", { timeout: 60_000 });
    await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning");
    await expect(page.locator("canvas")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    // the top bar buttons are on screen, whole (Share takes Save's place once saved)
    for (const id of ["sys-new-button", "sys-save", "sys-undo", "sys-export-assembly", "sys-export-package"]) {
      const box = (await page.getByTestId(id).boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(390);
    }

    // the parts list is a tab; picking a part opens its values
    await pickPart(page, "wheel_l");
    await expect(page.getByTestId("sys-part-panel")).toContainText("Left wheel");
    const dia = page.locator("#sys-diameter");
    await dia.fill("100");
    await dia.press("Enter");
    const card = page.getByTestId("sys-change");
    await expect(card).toContainText("Change applied; no check fails", { timeout: 60_000 });
    await expect(card).toContainText("wheel_l.diameter: 90 → 100");
    await expect(card).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

    await page.getByTestId("sys-tab-checks").click();
    await expect(page.getByTestId("sys-check-ground")).toContainText("measured");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

    // the New dialog fits too
    await page.getByTestId("sys-new-button").click();
    await expect(page.getByTestId("sys-open-example")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });
});

test("Systems: a share link can be ended from the page, and is dead afterwards", async ({ page, browser }) => {
  test.setTimeout(240_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 60_000 });
  await page.getByTestId("sys-save").click();
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 1", { timeout: 60_000 });
  // not shared yet: nothing to stop
  await expect(page.getByTestId("sys-share-stop")).toHaveCount(0);
  await page.getByTestId("sys-share").click();
  const url = await page.getByTestId("sys-link-url").inputValue();
  await expect(page.getByTestId("sys-share-stop")).toBeVisible();
  const other = await browser.newContext();
  const visitor = await other.newPage();
  await visitor.goto(url);
  await expect(visitor.getByTestId("sys-shared-view")).toBeVisible({ timeout: 60_000 });
  // the owner ends it: the control and the link go, and the link answers "gone" to a new visitor and to the API
  await page.getByTestId("sys-share-stop").click();
  await expect(page.getByTestId("sys-share-stop")).toHaveCount(0);
  await expect(page.getByTestId("sys-link")).toHaveCount(0);
  const token = new URL(url).searchParams.get("share")!;
  expect((await page.request.get(`/api/systems/share/${token}`)).status()).toBe(404);
  await visitor.reload();
  await expect(visitor.getByText("This link does not exist or was withdrawn.")).toBeVisible({ timeout: 60_000 });
  await expect(visitor.getByTestId("sys-shared-view")).toHaveCount(0);
  await other.close();
  // and it stays ended after a reload of the owner's page; sharing again gives a working link
  await page.reload();
  await expect(page.getByTestId("sys-saved")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("sys-share-stop")).toHaveCount(0);
});
