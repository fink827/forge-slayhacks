import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// The front page: a real machine that moves, the three machines one click away, and no box that answers nothing.
// Real backend, no mocks. The half with FORGE's own model talks to a scripted stand-in, see own-model.spec.ts:
//   FORGE_E2E_OWN_PORT=8198 npx playwright test home
const OWN = !!process.env.FORGE_E2E_OWN_PORT;
test.setTimeout(240_000);
const SLOW = { timeout: 120_000 };
const PHONE = { width: 390, height: 844 };
const read = (f: string) => JSON.parse(readFileSync(new URL(`../src/data/${f}`, `file://${__filename}`), "utf8"));
const IDS = ["gear_reduction", "gripper", "robot_chassis"] as const;
const NAMES = { gear_reduction: /gear/i, gripper: /gripper/i, robot_chassis: /^Two-wheel robot base$/ };

type Shown = { id: string; value: number; apart: number; running: boolean };
const state = (page: Page) => page.evaluate(() => (document.querySelector("[data-testid='home-canvas']") as HTMLCanvasElement & { __forgeStage: { state: Shown } }).__forgeStage.state);
const live = (page: Page) => expect(page.getByTestId("home-canvas")).toHaveAttribute("data-live", "true", SLOW);
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const axe = async (page: Page) => {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
};

test("a real machine moves by itself, can be stopped and changed, and costs the server nothing", async ({ page }) => {
  const asked: string[] = [], errors: string[] = [];
  page.on("request", (r) => { const p = new URL(r.url()).pathname; if (p.startsWith("/api")) asked.push(p); });
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Change a machine in plain words.");
  await live(page);
  const a = await state(page);
  expect(a).toMatchObject({ id: "gear_reduction", running: true });
  await expect.poll(async () => (await state(page)).value, "it turns").not.toBe(a.value);
  await page.getByTestId("home-run").click();
  await expect(page.getByTestId("home-run")).toHaveAccessibleName("Run the machine");
  const b = await state(page);
  expect(b.running).toBe(false);
  await page.waitForTimeout(600);
  expect((await state(page)).value, "stopped is stopped").toBe(b.value);
  await page.getByTestId("home-show-robot_chassis").click();
  await expect(page.getByTestId("home-stage")).toHaveAttribute("data-machine", "robot_chassis", SLOW);
  await expect(page.getByTestId("home-open")).toHaveAttribute("href", "/systems?example=robot_chassis&play=1");
  expect([...new Set(asked)], "one question: is FORGE's own model there").toEqual(["/api/systems/own"]);
  expect(errors).toEqual([]);
});

test("with reduced motion it stands still until the visitor runs it", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await live(page);
  const a = await state(page);
  expect(a.running).toBe(false);
  await page.waitForTimeout(800);
  expect(await state(page)).toEqual(a);
  await page.getByTestId("home-run").click();
  await expect.poll(async () => (await state(page)).value).not.toBe(a.value);
});

test("the page is whole before its solids arrive, and without them", async ({ page }) => {
  let solids = 0;
  await page.route("**/home/*.bin", (r) => { solids++; return r.abort(); });
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const picture = page.getByTestId("home-stage").locator("img");
  await expect(picture).toBeVisible();
  await expect.poll(() => picture.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBe(900);
  await expect(page.getByTestId(OWN ? "own-request" : "home-try-wheel")).toBeVisible();
  await expect.poll(() => solids, "asked for, and refused").toBeGreaterThan(0);
  await expect(picture).toBeVisible();
  await expect(page.getByTestId("home-open")).toBeVisible();
});

for (const id of IDS)
  test(`one click on its picture opens the ${id}`, async ({ page }) => {
    await page.goto("/");
    const card = page.getByTestId(`home-machine-${id}`), c = read("home-machines.json").machines.find((m: { id: string }) => m.id === id);
    await expect(card).toContainText(`${c.parts} parts`);
    await card.click();
    await expect(page).toHaveURL(new RegExp(`/systems\\?example=${id}$`));
    await expect(page.getByTestId("sys-name")).toHaveText(NAMES[id], SLOW);
    // the numbers on the card are those of the machine that opens
    await expect(page.getByTestId("sys-checks-pill")).toContainText({ gear_reduction: "9 of 12", gripper: "12 of 13", robot_chassis: "8 of 9" }[id], SLOW);
    expect(c.checks.pass).toBe({ gear_reduction: 9, gripper: 12, robot_chassis: 8 }[id]);
  });

test.describe("without FORGE's own model", () => {
  test.skip(OWN, "the stand-in is on");

  test("a sentence typed on the front page changes the robot base", async ({ page }) => {
    await page.goto("/");
    await page.getByTestId("home-change").fill("make the wheels 100 mm");
    await page.getByTestId("home-change").press("Enter");
    await expect(page).toHaveURL(/\/systems$/);
    await expect(page.getByTestId("say-ended")).toContainText("100", SLOW);
    await expect(page.getByTestId("say-undo")).toBeVisible();
    // it is said once: coming back to the page does not say it again
    await page.goto("/systems");
    await expect(page.getByTestId("sys-guide")).toBeVisible(SLOW);
    await expect(page.getByTestId("say-ended")).toHaveCount(0);
  });

  test("no box for a model is offered; the two changes are made live on the robot base", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByTestId("home-try")).toBeVisible();
    await expect(page.getByTestId("own-model")).toHaveCount(0);
    await page.getByTestId("home-try-wheel").click();
    const card = page.getByTestId("sys-change");
    await expect(card).toContainText("Change applied; no check fails", SLOW);
    for (const follows of ["wheel_r.diameter: 90", "skid_front.height", "skid_rear.height"]) await expect(card).toContainText(follows);
    await page.getByTestId("site-nav").getByRole("link", { name: "FORGE, home" }).click();
    await page.getByTestId("home-try-deck").click();
    await expect(page.getByTestId("sys-change")).toContainText("Change refused", SLOW);
    await expect(page.getByTestId("sys-change")).toContainText("Show where");
  });
});

test.describe("with FORGE's own model", () => {
  test.skip(!OWN, "needs FORGE_E2E_OWN_PORT");

  for (const size of [{ width: 1440, height: 900 }, PHONE])
    test(`${size.width} px: the box is ready to send, and its machine opens with what was asked`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto("/");
      const box = page.getByTestId("own-model");
      await expect(box).toContainText("can be wrong");
      await expect(page.getByTestId("own-go")).toBeEnabled();
      await expect(page.getByTestId("home-try-wheel")).toBeVisible();      // what stands there without the model is still on the page
      await axe(page);
      await box.getByRole("button", { name: /^Motor and wheel/ }).click();
      const words = await page.getByTestId("own-request").inputValue();
      await page.getByTestId("own-go").click();
      await expect(page).toHaveURL(/\/systems$/, SLOW);
      await expect(page.getByTestId("sys-name")).toHaveText("Motor stand", SLOW);
      await expect(page.getByText(words.slice(0, 40)).first()).toBeVisible();
      await expect(page.getByRole("region", { name: "What was asked, and what FORGE measured" })).toBeVisible();
      await expect(page.getByTestId("sys-run")).toHaveText("Pause", SLOW);            // it lands already running
    });
});

test.describe("the wait for FORGE's own model", () => {
  test.skip(!OWN, "needs FORGE_E2E_OWN_PORT");

  for (const size of [{ width: 1211, height: 908 }, PHONE])
    test(`${size.width} px: its text, the parts before they are checked, and each check are shown as they come`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto("/");
      await live(page);
      const stage = page.getByTestId("home-stage");
      await page.getByTestId("own-request").fill(`A motor on a bracket with a 60 mm wheel on its shaft, seen at ${size.width} px`);
      await page.getByTestId("own-go").click();
      await expect(stage).toHaveAttribute("data-machine", "none");               // the example has made room
      await expect(page.getByTestId("home-mine")).toHaveText("Your machine will stand here.");
      await expect(page.getByTestId("own-text")).toContainText("from motor_stand", SLOW);
      await expect(stage).toHaveAttribute("data-machine", "mine", SLOW);
      await expect(page.getByTestId("home-mine")).toHaveText("Your machine. FORGE is checking it now.");
      await expect(page.getByTestId("own-watch")).toContainText("parts built and put together");
      await expect(page.getByTestId("own-checks").getByRole("listitem").nth(1)).toBeVisible(SLOW);
      expect(await sideScroll(page)).toBe(0);
      await expect(page).toHaveURL(/\/systems$/, SLOW);
      await expect(page.getByTestId("sys-asked-summary")).toBeVisible(SLOW);
    });

  test("stopped, the page is as it was; with reduced motion the machine lands standing still", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    await live(page);
    await page.getByTestId("own-request").fill("A motor on a bracket with a 60 mm wheel on its shaft, stopped once");
    await page.getByTestId("own-go").click();
    await expect(page.getByTestId("home-stage")).toHaveAttribute("data-machine", "none");
    await page.getByTestId("own-go").click();
    await expect(page.getByTestId("home-stage")).toHaveAttribute("data-machine", "gear_reduction", SLOW);
    await expect(page.getByTestId("own-go")).toHaveText("Build it");
    await page.getByTestId("own-go").click();
    await expect(page).toHaveURL(/\/systems$/, SLOW);
    await expect(page.getByTestId("sys-run")).toHaveText("Run it", SLOW);
  });

  test("pointing at an example shows that machine", async ({ page }) => {
    await page.goto("/");
    await live(page);
    await page.getByTestId("own-model").getByRole("button", { name: /^Gripper/ }).hover();
    await expect(page.getByTestId("home-stage")).toHaveAttribute("data-machine", "gripper", SLOW);
  });
});

test("one part: words or a picture, made on the parts page", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("home-part-words").fill("A wall hook");
  await page.getByTestId("home-part-words").press("Enter");
  await expect(page).toHaveURL(/\/parts$/);
  await expect(page.getByText(/Created a wall hook/)).toBeVisible(SLOW);
  await page.getByTestId("site-nav").getByRole("link", { name: "FORGE, home" }).click();
  await page.getByTestId("home-part-gear").click();
  await expect(page).toHaveURL(/\/parts$/);
  await expect(page.getByText(/Created an? .*gear/i).first()).toBeVisible(SLOW);
});

test("the results are the ones in the file", async ({ page }) => {
  const r = read("home-results.json"), box = page.getByTestId("home-results");
  await page.goto("/");
  await expect(box).toContainText(`${r.strength.safety_factor.toFixed(1)}×`);
  await expect(box).toContainText(`${r.package.files} files`);
  await expect(box).toContainText(`${r.print.pieces} pieces`);
  await expect(page.getByTestId("home-proof").locator("tbody tr").first()).toBeVisible();
  await page.getByTestId("home-learned").click();
  await expect(page).toHaveURL(/\/how-it-learned$/);
});

test("one navigation on every page, and it says where you are", async ({ page }) => {
  for (const [path, here] of [["/", "FORGE, home"], ["/systems", "Machines"], ["/parts", "Parts"], ["/made", "Made by our AI"], ["/how-it-learned", "How it learned"]]) {
    await page.goto(path);
    const nav = page.getByTestId("site-nav");
    await expect(nav.getByRole("link")).toHaveCount(5);
    await expect(nav.getByRole("link", { name: here })).toHaveAttribute("aria-current", "page");
    await expect(nav.locator("[aria-current]")).toHaveCount(1);
  }
});

test("on a phone the words, the moving machine and the first thing to do fit the first screen", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.goto("/");
  await live(page);
  for (const id of ["home-stage", "home-open", OWN ? "own-request" : "home-try-wheel"]) {
    const b = (await page.getByTestId(id).boundingBox())!;
    expect(b.y, id).toBeGreaterThan(0);
    expect(b.y + b.height, id).toBeLessThanOrEqual(PHONE.height);
    expect(b.x + b.width, id).toBeLessThanOrEqual(PHONE.width);
  }
  expect(await sideScroll(page)).toBe(0);
  await axe(page);
});

test("the next section shows its top edge on the first screen", async ({ page }) => {
  for (const size of [{ width: 1211, height: 908 }, { width: 1440, height: 900 }]) {
    await page.setViewportSize(size);
    await page.goto("/");
    await live(page);
    const next = (await page.getByTestId("home-machine-gear_reduction").locator("xpath=ancestor::section[1]").getByRole("heading").first().boundingBox())!;
    expect(next.y).toBeLessThan(size.height);
  }
});

test("at desktop size nothing serious for assistive technology", async ({ page }) => {
  await page.goto("/");
  await live(page);
  expect(await sideScroll(page)).toBe(0);
  await axe(page);
});

test("a click on the way out is not lost when the machine arrives at that moment", async ({ page }) => {
  // the build's answer lands while the next page is being fetched
  await page.route(/\/parts\/?\?_rsc=/, async (r) => { await new Promise((f) => setTimeout(f, 2500)); await r.continue(); });
  let answer = () => {};
  const gate = new Promise<void>((f) => { answer = f; });
  let built = () => {};
  const ready = new Promise<void>((f) => { built = f; });
  await page.route("**/api/systems/build", async (r) => { const got = await r.fetch({ timeout: 0 }); built(); await gate; await r.fulfill({ response: got }); });
  await page.goto("/systems?example=robot_chassis");
  await ready;
  const fetching = page.waitForRequest(/\/parts\/?\?_rsc=/);
  await page.getByTestId("site-nav").getByRole("link", { name: "Parts" }).click();
  await fetching;
  answer();
  await expect(page).toHaveURL(/\/parts$/, SLOW);
});
