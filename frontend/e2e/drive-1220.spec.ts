import AxeBuilder from "@axe-core/playwright";
import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

// "Drive it" (backend/forge/systems/drive.py, components/systems/DriveIt.tsx). That the program moves the machine as
// drawn is proved in backend/tests/test_systems_drive.py, which compiles and runs it, and checks the preview's timeline
// against its pulses; here: what a visitor gets.
const SLOW = { timeout: 240_000 };
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
/** FORGE_E2E_SHOTS=<folder> keeps a picture of each step. */
const shot = async (page: Page, name: string) => { if (process.env.FORGE_E2E_SHOTS) await page.screenshot({ path: `${process.env.FORGE_E2E_SHOTS}/${name}.png` }); };

for (const size of [{ width: 1440, height: 900 }, { width: 1211, height: 908 }, { width: 390, height: 844 }]) {
  test(`${size.width} px: the robot base gives its program, wiring and numbers, by keyboard`, async ({ page, context }) => {
    test.setTimeout(400_000);
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.setViewportSize(size);
    await page.goto("/systems?example=robot_chassis");
    const button = page.getByTestId("sys-drive"), dialog = page.getByTestId("drive-dialog");
    await expect(button).toBeEnabled(SLOW);
    await expect(page.getByTestId("sys-run")).toHaveText("Run it", SLOW);
    await shot(page, `page-${size.width}`);
    expect(await sideScroll(page)).toBe(0);
    await button.focus();
    await page.keyboard.press("Enter");
    await expect(dialog).toBeVisible();
    await expect(page.getByTestId("drive-code")).toContainText("void forward(float mm)", SLOW);
    await expect(dialog).toContainText("not AI");
    await expect(page.getByTestId("drive-untested")).toContainText("has not run this program on real electronics");
    await expect(page.getByTestId("drive-untested")).toContainText("current limit by hand");
    await expect(page.getByTestId("drive-motion")).toHaveAttribute("data-state", "clear", SLOW);
    await expect(page.getByTestId("drive-wiring").locator("tbody tr")).toHaveCount(2);
    await expect(page.getByTestId("drive-wiring")).toContainText("Left motor");
    await expect(page.getByTestId("drive-facts")).toContainText("Wheel diameter90 mm");
    await expect(page.getByTestId("drive-facts")).toContainText("1,600");
    await expect(page.getByTestId("drive-does")).toContainText("Drives 200 mm forward");
    await shot(page, `drive-${size.width}`);
    expect(await sideScroll(page)).toBe(0);
    expect(await dialog.evaluate((d) => d.scrollWidth - d.clientWidth)).toBeLessThanOrEqual(0);
    const axe = await new AxeBuilder({ page }).include('[data-testid="drive-dialog"]').analyze();
    expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);

    await page.getByTestId("drive-copy").click();
    await expect(page.getByTestId("drive-copy")).toHaveText("Copied");
    const code = await page.getByTestId("drive-code").textContent();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(code);
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("drive-download").click()]);
    expect(download.suggestedFilename()).toBe("two_wheel_robot_base.ino");
    expect(await readFile((await download.path())!, "utf-8")).toBe(code);
    if (size.width === 390) {
      await page.getByTestId("drive-facts").scrollIntoViewIfNeeded();
      await shot(page, "drive-390-below");
    }
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(button).toBeFocused();
  });
}

test("the gear reduction and the gripper say what they will do", async ({ page }) => {
  test.setTimeout(400_000);
  for (const [id, call, row] of [["gear_reduction", "turnOutput(1);", "Gear ratio2.5 : 1"], ["gripper", "open();", "Opens to30° from parallel"]]) {
    await page.goto(`/systems?example=${id}`);
    await expect(page.getByTestId("sys-drive")).toBeEnabled(SLOW);
    await page.getByTestId("sys-drive").click();
    await expect(page.getByTestId("drive-code")).toContainText(call, SLOW);
    await expect(page.getByTestId("drive-facts")).toContainText(row);
    await expect(page.getByTestId("drive-motion")).not.toHaveAttribute("data-state", "checking", SLOW);
    await shot(page, `drive-${id}`);
    await page.getByTestId("drive-close").click();
    await expect(page.getByTestId("drive-dialog")).toHaveCount(0);
  }
});

test("a machine of /made with motors has it; one with no motor does not", async ({ page }) => {
  test.setTimeout(400_000);
  await page.goto("/systems?made=m2103816");
  await expect(page.getByTestId("sys-drive")).toBeEnabled(SLOW);
  await page.getByTestId("sys-drive").click();
  await expect(page.getByTestId("drive-code")).toContainText("turnMotor(3,", SLOW);
  await expect(page.getByTestId("drive-wiring").locator("tbody tr")).toHaveCount(4);
  await expect(page.getByTestId("drive-warning").first()).toContainText("Check your motor's datasheet");
  await expect(page.getByTestId("drive-motion")).not.toHaveAttribute("data-state", "checking", SLOW);
  await shot(page, "drive-made-4-motors");
  await page.goto("/systems?made=m2100438");
  await expect(page.getByTestId("sys-run")).toBeVisible(SLOW);
  await expect(page.getByTestId("sys-drive")).toHaveCount(0);
});

// ------------------------------------------------------------------------------------------------ "Play it"
type Canvas = HTMLCanvasElement & { __forgeScene: import("three").Scene; __forgeCamera: import("three").Camera };
/** A canvas of the page is there from the moment it is made, but it says what it draws (__forgeScene) a moment later:
 *  the helpers below wait for that, on a quick machine the test would reach it first. */
const drawn = (page: Page) => page.waitForFunction(() => [...document.querySelectorAll("canvas")].some((c) => (c as HTMLCanvasElement & { __forgeScene?: unknown }).__forgeScene));
/** The body of the machine as drawn: how far it has gone on the ground (mm) and how far it has turned (degrees). */
const body = async (page: Page) => { await drawn(page); return page.evaluate(() => {
  const e = (document.querySelector("canvas") as Canvas).__forgeScene.getObjectByName("preview-body")!.matrix.elements;
  return { x: e[12], y: e[13], turned: Math.round((Math.atan2(e[1], e[0]) * 180) / Math.PI) };
}); };
const camera = async (page: Page) => { await drawn(page); return page.evaluate(() => (document.querySelector("canvas") as Canvas).__forgeCamera.position.toArray().map((v) => Math.round(v))); };
const moved = async (page: Page) => { await drawn(page); return page.evaluate(() => {
  let n = 0;
  (document.querySelector("canvas") as Canvas).__forgeScene.traverse((o) => {
    if ((o as import("three").Mesh).isMesh && o.parent && !o.parent.matrixAutoUpdate && !o.parent.matrix.equals(o.parent.matrix.clone().identity())) n++;
  });
  return n;
}); };

async function play(page: Page, id: string) {
  await page.goto(`/systems?example=${id}`);
  await expect(page.getByTestId("sys-drive")).toBeEnabled(SLOW);
  await expect(page.getByTestId("sys-run")).toHaveText("Run it", SLOW);
  await page.getByTestId("sys-drive").click();
  await expect(page.getByTestId("drive-play")).toBeEnabled(SLOW);
}

for (const size of [{ width: 1440, height: 900 }, { width: 1211, height: 908 }, { width: 390, height: 844 }]) {
  test(`${size.width} px: Play it drives the base on screen and leaves the view as it was`, async ({ page }) => {
    test.setTimeout(400_000);
    await page.setViewportSize(size);
    await play(page, "robot_chassis");
    await page.waitForTimeout(1500);                                             // the camera's damping
    const stood = await camera(page);
    await page.getByTestId("drive-play").click();
    const bar = page.getByTestId("play-bar");
    await expect(page.getByTestId("drive-dialog")).toHaveCount(0);
    await expect(bar).toHaveAttribute("data-state", "playing");
    await expect(page.getByTestId("play-toggle")).toBeFocused();
    await expect(page.getByTestId("sys-verbs")).toBeHidden();
    await expect(bar).toContainText("no slip, no load");
    await expect(page.getByTestId("play-line")).toHaveText("forward(200);", SLOW);
    await page.keyboard.press("Enter");                                          // pause, by keyboard
    await expect(bar).toHaveAttribute("data-state", "paused");
    await shot(page, `play-${size.width}-forward`);
    expect(await sideScroll(page)).toBe(0);
    const axe = await new AxeBuilder({ page }).include('[data-testid="play-bar"]').analyze();
    expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("play-line")).toHaveText("turnLeft(90);", SLOW);
    await page.waitForTimeout(500);
    await shot(page, `play-${size.width}-turning`);
    await expect(bar).toHaveAttribute("data-state", "done", SLOW);
    await expect(page.getByTestId("play-line")).toHaveText("turnRight(90);");
    await expect(bar).toContainText("then stop(); finished");
    await expect(page.getByTestId("play-steps")).toContainText("of 644 steps");
    const end = await body(page);                                                // forward and back, left and right again
    expect(Math.abs(end.x)).toBeLessThan(1);
    expect(Math.abs(end.y)).toBeLessThan(1);
    expect(end.turned).toBe(0);
    await page.keyboard.press("Escape");
    await expect(bar).toHaveCount(0);
    await expect(page.getByTestId("sys-drive")).toBeFocused();
    await expect(page.getByTestId("sys-verbs")).toBeVisible();
    expect(await moved(page)).toBe(0);
    expect(await body(page)).toEqual({ x: 0, y: 0, turned: 0 });
    await expect.poll(() => camera(page)).toEqual(stood);
  });
}

test("with reduced motion the moves are stepped through: 200 mm and 90 degrees on the ground", async ({ page }) => {
  test.setTimeout(400_000);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await play(page, "robot_chassis");
  await page.getByTestId("drive-play").click();
  const next = page.getByTestId("play-step"), line = page.getByTestId("play-line");
  await expect(page.getByTestId("play-bar")).toHaveAttribute("data-state", "paused");
  await expect(line).toHaveText("delay(3000);");
  await next.click();
  await expect(line).toHaveText("forward(200);");
  await expect(page.getByTestId("play-steps")).toContainText("Left motor 1,132 of 1,132 steps");
  const gone = () => body(page).then((b) => Math.hypot(b.x, b.y));
  await expect.poll(gone).toBeCloseTo(200, 0);
  expect((await body(page)).turned).toBe(0);
  await shot(page, "play-step-forward");
  await next.click();
  await expect(line).toHaveText("back(200);");
  await expect.poll(gone).toBeLessThan(1);
  await next.click();
  await expect(line).toHaveText("turnLeft(90);");
  await expect.poll(() => body(page).then((b) => b.turned)).toBe(90);
  await shot(page, "play-step-left");
  await page.getByTestId("play-close").click();
  await expect.poll(() => body(page)).toEqual({ x: 0, y: 0, turned: 0 });
});

test("the gear reduction's gears and the gripper's fingers move as the program says", async ({ page }) => {
  test.setTimeout(400_000);
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const [id, first, second] of [["gear_reduction", "turnOutput(1);", "turnOutput(-1);"], ["gripper", "open();", "close();"]]) {
    await play(page, id);
    await page.getByTestId("drive-play").click();
    await page.getByTestId("play-step").click();
    await expect(page.getByTestId("play-line")).toHaveText(first);
    await expect.poll(() => moved(page)).toBeGreaterThan(0);
    await shot(page, `play-${id}-1`);
    await page.getByTestId("play-step").click();
    await expect(page.getByTestId("play-line")).toHaveText(second);
    await shot(page, `play-${id}-2`);
    await page.getByTestId("play-close").click();
    await expect.poll(() => moved(page)).toBe(0);
  }
});

test("parts that meet are said before anything plays, and while it plays", async ({ page }) => {
  test.setTimeout(400_000);
  await page.goto("/systems?run=dev_arm_90");                                    // the recorded machine that stops on its screw
  await expect(page.getByTestId("sys-drive")).toBeEnabled(SLOW);
  await page.getByTestId("sys-drive").click();
  await expect(page.getByTestId("drive-motion")).toHaveAttribute("data-state", "collision", SLOW);
  await expect(page.getByTestId("drive-motion")).toContainText("Do not power it as it is");
  await expect(page.getByTestId("drive-play")).toHaveText("Play it anyway");
  await shot(page, "drive-meets");
  await page.getByTestId("drive-play").click();
  await expect(page.getByTestId("play-warning")).toContainText("Arm meets");
  await shot(page, "play-meets");
});

// ------------------------------------------------------------------------------------------------ "Drive it there"
type Ground = { pivot: [number, number, number]; ahead: [number, number, number]; up: [number, number, number] };

/** Open the base's program at its start, with the floor to point at; gives back where its ground is. */
async function there(page: Page): Promise<Ground> {
  await page.goto("/systems?example=robot_chassis");
  await expect(page.getByTestId("sys-drive")).toBeEnabled(SLOW);
  const answer = page.waitForResponse((r) => r.url().endsWith("/api/systems/drive"), SLOW);
  await page.getByTestId("sys-drive").click();
  const ground = (await (await answer).json()).drive.play.ground as Ground;
  await expect(page.getByTestId("drive-there-open")).toBeEnabled(SLOW);
  await page.getByTestId("drive-there-open").click();
  await expect(page.getByTestId("play-bar")).toHaveAttribute("data-state", "paused");
  await expect(page.getByTestId("drive-there")).toContainText("Click the floor: it drives there.");
  await page.waitForTimeout(1500);                                               // the camera's damping
  return ground;
}

/** Where on the page a point of the floor is: mm ahead and left of where the base began. */
const onScreen = (page: Page, g: Ground, ahead: number, left: number) => page.evaluate(([g, ahead, left]) => {
  const canvas = document.querySelector("canvas") as Canvas, cam = canvas.__forgeCamera;
  const up = g.up, a = g.ahead, l = [up[1] * a[2] - up[2] * a[1], up[2] * a[0] - up[0] * a[2], up[0] * a[1] - up[1] * a[0]];
  const floor = canvas.__forgeScene.getObjectByName("preview-body")!;
  let z = Infinity;
  floor.traverse((o) => {
    const mesh = o as import("three").Mesh;
    if (!mesh.isMesh) return;
    mesh.geometry.computeBoundingBox();
    z = Math.min(z, mesh.geometry.boundingBox!.min.z);
  });
  const at = cam.position.clone().set(g.pivot[0] + a[0] * ahead + l[0] * left, g.pivot[1] + a[1] * ahead + l[1] * left, z).project(cam);
  const box = canvas.getBoundingClientRect();
  return { x: box.left + ((at.x + 1) / 2) * box.width, y: box.top + ((1 - at.y) / 2) * box.height };
}, [g, ahead, left] as const);

/** Where the drawn base has got to: mm ahead and left of where it began. */
const reached = (page: Page, g: Ground) => page.evaluate((g) => {
  const scene = (document.querySelector("canvas") as Canvas).__forgeScene, body = scene.getObjectByName("preview-body")!;
  const at = body.position.clone().set(...g.pivot).applyMatrix4(body.matrix);
  const d = [at.x - g.pivot[0], at.y - g.pivot[1], at.z - g.pivot[2]], a = g.ahead, up = g.up;
  const l = [up[1] * a[2] - up[2] * a[1], up[2] * a[0] - up[0] * a[2], up[0] * a[1] - up[1] * a[0]];
  return { ahead: d[0] * a[0] + d[1] * a[1] + d[2] * a[2], left: d[0] * l[0] + d[1] * l[1] + d[2] * l[2] };
}, g);

for (const size of [{ width: 1440, height: 900 }, { width: 1211, height: 908 }, { width: 390, height: 844 }]) {
  test.describe(`${size.width} px`, () => {
    const touch = size.width < 500;
    test.use({ viewport: size, hasTouch: touch });
    test(`${size.width} px: points on the floor become the program's own moves`, async ({ page }) => {
      test.setTimeout(400_000);
      const g = await there(page);
      const tap = async (ahead: number, left: number) => {
        const at = await onScreen(page, g, ahead, left);
        if (touch) await page.touchscreen.tap(at.x, at.y); else await page.mouse.click(at.x, at.y);
      };
      const points = page.getByTestId("path-point"), said = page.getByTestId("path-said"), bar = page.getByTestId("play-bar");
      const sent = () => page.waitForRequest((r) => r.url().endsWith("/api/systems/drive") && !!r.postDataJSON().path, SLOW);

      let request = sent();
      let asked = 0;
      page.on("request", (r) => { if (r.url().endsWith("/api/systems/drive") && !!r.postDataJSON().path) asked++; });
      await tap(180, 90);
      await tap(180, 90);                                                        // a double tap
      const first = (await request).postDataJSON().path[0];
      expect(Math.abs(first.ahead - 180)).toBeLessThan(6);                       // the tap is read where it was made
      expect(Math.abs(first.left - 90)).toBeLessThan(6);
      await expect(points).toHaveCount(1);
      await expect(said).toContainText(/1: turn left \d+°, drive \d+ mm\. Stops [\d.]+ mm from your point\./);
      await expect(bar).toHaveAttribute("data-state", "done", SLOW);
      let end = await reached(page, g);
      expect(Math.hypot(end.ahead - first.ahead, end.left - first.left)).toBeLessThan(6);
      expect(asked).toBe(1);                                                     // the double tap added one point
      await expect(points).toHaveCount(1);
      await tap(180, 90);                                                        // where it now stands
      await expect(said).toContainText("That is the machine itself");
      await expect(points).toHaveCount(1);

      // a drag turns the view and adds no point
      const stood = await camera(page), from = await onScreen(page, g, 0, -150);
      if (touch) {
        const cdp = await page.context().newCDPSession(page);
        const at = (type: string, x: number) => cdp.send("Input.dispatchTouchEvent", { type: type as "touchStart", touchPoints: type === "touchEnd" ? [] : [{ x, y: from.y }] });
        await at("touchStart", from.x);
        for (let i = 1; i <= 8; i++) await at("touchMove", from.x + i * 10);
        await at("touchEnd", 0);
      } else {
        await page.mouse.move(from.x, from.y);
        await page.mouse.down();
        await page.mouse.move(from.x + 90, from.y, { steps: 8 });
        await page.mouse.up();
      }
      await expect.poll(() => camera(page)).not.toEqual(stood);
      await page.waitForTimeout(1500);
      await expect(points).toHaveCount(1);

      request = sent();
      await tap(40, 200);
      const second = (await request).postDataJSON().path[1];
      await expect(points).toHaveCount(2);
      await expect(bar).toHaveAttribute("data-state", "done", SLOW);
      await tap(-120, 40);                                                       // behind it: it turns round
      await expect(points).toHaveCount(3);
      await expect(bar).toHaveAttribute("data-state", "done", SLOW);
      await page.waitForTimeout(300);
      await shot(page, `there-${size.width}`);
      expect(await sideScroll(page)).toBe(0);
      const axe = await new AxeBuilder({ page }).include('[data-testid="play-bar"]').analyze();
      expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);

      await page.getByTestId("path-undo").click();
      await expect(points).toHaveCount(2);
      end = await reached(page, g);
      expect(Math.hypot(end.ahead - second.ahead, end.left - second.left)).toBeLessThan(6);
      const download = page.waitForEvent("download");
      await page.getByTestId("path-download").click();
      const file = await download;
      expect(file.suggestedFilename()).toBe("two_wheel_robot_base.ino");
      const code = await readFile(await file.path(), "utf8");
      const moves = code.split("drivers(true);")[1].split("stop();")[0];
      expect(moves.match(/forward\(\d+\);/g)).toHaveLength(2);
      expect(moves).not.toContain("back(");

      // the box of the program shows the same text, and the way back to the standard one
      await page.getByTestId("play-close").click();
      await page.getByTestId("sys-drive").click();
      await expect(page.getByTestId("drive-path-note")).toContainText("2 moves", SLOW);
      expect(await page.getByTestId("drive-code").textContent()).toBe(code);
      await shot(page, `there-program-${size.width}`);
      await page.getByTestId("drive-standard").click();
      await expect(page.getByTestId("drive-code")).toContainText("forward(200);", SLOW);
      await expect(page.getByTestId("drive-path-note")).toHaveCount(0);
    });
  });
}

test("the same path can be typed, by keyboard; a gripper has no floor to drive on", async ({ page }) => {
  test.setTimeout(400_000);
  await page.emulateMedia({ reducedMotion: "reduce" });
  const g = await there(page);
  await page.getByTestId("path-typed").focus();
  await page.keyboard.press("Enter");
  await page.getByTestId("path-left").focus();
  await page.keyboard.press("Enter");                                            // turn left 90, then its drive
  await expect(page.getByTestId("path-said")).toHaveText("1: turn left 90°.");
  await page.getByTestId("path-mm").fill("150");
  await page.getByTestId("path-mm").press("Enter");
  await expect(page.getByTestId("path-moves").locator("li")).toHaveText(["turn left 90°, drive 150 mm"]);
  const end = await reached(page, g);
  expect(Math.abs(end.ahead)).toBeLessThan(2);
  expect(Math.abs(end.left - 150)).toBeLessThan(2);
  await page.getByTestId("path-forward").click();
  await expect(page.getByTestId("path-moves").locator("li")).toHaveCount(2);
  await page.getByTestId("path-mm").fill("2.5");
  await page.getByTestId("path-forward").click();
  await expect(page.getByTestId("path-said")).toContainText("whole number");
  await shot(page, "there-typed");
  await page.getByTestId("path-clear").click();
  await expect(page.getByTestId("path-point")).toHaveCount(0);
  await expect.poll(() => body(page)).toEqual({ x: 0, y: 0, turned: 0 });

  await play(page, "gripper");
  await expect(page.getByTestId("drive-there-open")).toHaveCount(0);
  await page.getByTestId("drive-play").click();
  await expect(page.getByTestId("play-bar")).toBeVisible();
  await expect(page.getByTestId("drive-there")).toHaveCount(0);
});
