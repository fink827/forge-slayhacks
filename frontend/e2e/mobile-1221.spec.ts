// A judge's strict pass found the phone layout poor: at 390 x 844 the machine's view was about 230 px tall with the spool cut
// off at the left edge, and during the one-minute tour (/?tour=1) it shrank to a thumbnail. At the phone widths 375, 390 and 430
// the view must be tall enough to read the machine, and the whole machine, as the camera projects it, must lie inside the view.
import { expect, test, type Page } from "@playwright/test";

type Canvas = HTMLCanvasElement & { __forgeScene?: import("three").Scene; __forgeCamera?: import("three").PerspectiveCamera };
const PHONES: [number, number][] = [[390, 844], [375, 667], [430, 932]];

/** The canvas's rectangle, and the rectangle in it that the drawn solids cover (their boxes' corners, through the camera). */
async function view(page: Page) {
  const read = () => page.evaluate(() => {
    const c = document.querySelector("canvas") as Canvas | null;
    if (!c?.__forgeCamera || !c.__forgeScene) return null;
    const r = c.getBoundingClientRect(), cam = c.__forgeCamera, scene = c.__forgeScene;
    cam.updateMatrixWorld(); scene.updateMatrixWorld(true);
    const Vec = cam.position.constructor as new (x: number, y: number, z: number) => import("three").Vector3;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, solids = 0;
    scene.traverse((o) => {
      const mesh = o as import("three").Mesh;
      if (!mesh.isMesh || !mesh.name || mesh.geometry?.type === "PlaneGeometry") return;   // the solids are the named meshes; the floor's shadow plane is not one
      mesh.geometry.computeBoundingBox();
      const b = mesh.geometry.boundingBox!;
      solids++;
      for (const x of [b.min.x, b.max.x]) for (const y of [b.min.y, b.max.y]) for (const z of [b.min.z, b.max.z]) {
        const v = new Vec(x, y, z).applyMatrix4(mesh.matrixWorld).project(cam);
        const px = (v.x + 1) / 2 * r.width, py = (1 - v.y) / 2 * r.height;
        x0 = Math.min(x0, px); x1 = Math.max(x1, px); y0 = Math.min(y0, py); y1 = Math.max(y1, py);
      }
    });
    return { w: r.width, h: r.height, top: r.top, solids, x0, y0, x1, y1 };
  });
  // the camera settles (damping, a late layout): measure once two reads agree
  let last = await read();
  for (let i = 0; i < 40; i++) {
    await page.waitForTimeout(250);
    const now = await read();
    if (last && now && [now.w - last.w, now.h - last.h, now.x0 - last.x0, now.x1 - last.x1, now.y0 - last.y0, now.y1 - last.y1].every((d) => Math.abs(d) < 0.5)) return now;
    last = now;
  }
  return last;
}

function inside(v: NonNullable<Awaited<ReturnType<typeof view>>>, what: string) {
  expect(v.solids, `${what}: the machine's solids are drawn`).toBeGreaterThan(3);
  const m = 2;   // two pixels of edge are not a crop
  expect(v.x0, `${what}: the left edge of the machine is in the view (${JSON.stringify(v)})`).toBeGreaterThanOrEqual(m);
  expect(v.y0, `${what}: the top of the machine is in the view`).toBeGreaterThanOrEqual(m);
  expect(v.x1, `${what}: the right edge of the machine is in the view`).toBeLessThanOrEqual(v.w - m);
  expect(v.y1, `${what}: the bottom of the machine is in the view`).toBeLessThanOrEqual(v.h - m);
  // and it is not drawn tiny: it fills the view in one direction
  expect(Math.max((v.x1 - v.x0) / v.w, (v.y1 - v.y0) / v.h), `${what}: the machine fills the view`).toBeGreaterThan(0.45);
}

for (const [w, h] of PHONES) {
  test(`phone ${w} x ${h}: the machine's view is tall and frames the whole machine`, async ({ page }) => {
    test.setTimeout(240_000);
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/systems");
    await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", { timeout: 90_000 });
    await expect(page.locator("canvas")).toBeVisible();
    const v = (await view(page))!;
    // about 45 % of the screen: a judge saw 27 %
    expect(v.h, `the view is at least 40 % of the screen high (${v.h} of ${h})`).toBeGreaterThanOrEqual(0.4 * h);
    expect(v.w).toBeCloseTo(w, 0);
    inside(v, `${w} px`);
    // the page does not scroll sideways
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    // the controls that were there still are
    await expect(page.getByTestId("sys-verbs")).toBeVisible();
    await expect(page.getByTestId("sys-panel")).toBeVisible();
    // what does not fit scrolls below the toolbar (and below the guided demo's caption, which stands right after it): bringing a card into
    // sight, as the demo's steps do, never carries the toolbar or the caption out of the window
    const stay = await page.evaluate(() => {
      const root = document.querySelector('[data-testid="systems"]') as HTMLElement;
      const bar = root.querySelector("header") as HTMLElement;
      const panel = document.querySelector('[data-testid="sys-panel"]') as HTMLElement;
      const before = bar.getBoundingClientRect().top;
      (panel.lastElementChild ?? panel).scrollIntoView({ block: "end" });
      return { root: root.scrollTop, page: window.scrollY, moved: bar.getBoundingClientRect().top - before };
    });
    expect(stay, "the toolbar stays where it is").toEqual({ root: 0, page: 0, moved: 0 });
  });
}

test("phone 390 x 844, the one-minute tour: the strip leaves the machine readable", async ({ page }) => {
  test.setTimeout(300_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?tour=1");
  const bar = page.getByTestId("mtour");
  await expect(bar).toHaveAttribute("data-step", "1", { timeout: 90_000 });
  await expect(bar).toHaveAttribute("data-state", "shown", { timeout: 90_000 });
  await expect(page.locator("canvas")).toBeVisible({ timeout: 60_000 });
  const v = (await view(page))!;
  // the first step is about the sentence in the panel, which asks most of the room; the view keeps over a third of the screen
  // (a judge saw 224 px, 27 %)
  expect(v.h, `the view is at least 290 px high (${v.h})`).toBeGreaterThanOrEqual(290);
  inside(v, "the tour's first step");
  const strip = await bar.boundingBox();
  expect(strip!.y + strip!.height).toBeLessThanOrEqual(844 + 1);
  expect(v.top + v.h, "the view ends above the strip").toBeLessThanOrEqual(strip!.y + 1);
});
