import { expect, test, type Page } from "@playwright/test";
import { pickPart } from "./helpers";

// What exists only on this page is not dropped without a word: a changed machine when the page is left, a model's proposal when
// another machine is opened. And the run's verdict is read whole at every size.
const OWN = !!process.env.FORGE_E2E_OWN_PORT;
const SLOW = { timeout: 300_000 };
const nav = (page: Page, name: string) => page.getByRole("navigation").first().getByRole("link", { name, exact: true }).click();

test("a changed machine that was not saved is there again after leaving the page, with its changes and its undo", async ({ page }) => {
  test.setTimeout(600_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass", SLOW);
  await nav(page, "Parts");                                              // nothing changed: nothing to keep
  await expect(page).toHaveURL(/\/parts/);
  await nav(page, "Machines");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass", SLOW);
  await expect(page.getByTestId("sys-left")).toHaveCount(0);

  await pickPart(page, "wheel_l");
  await page.locator("#sys-diameter").fill("100");
  await page.locator("#sys-diameter").press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Change applied", SLOW);
  const size = page.getByTestId("sys-summary").getByText(/ mm$/), edited = await size.innerText();
  await nav(page, "Parts");
  await expect(page).toHaveURL(/\/parts/);
  await nav(page, "Machines");
  const left = page.getByTestId("sys-left");
  await expect(left).toContainText("Two-wheel robot base with 1 change was not saved. It was set aside when you left this page.", SLOW);
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass", SLOW);
  await expect(size).not.toHaveText(edited);

  await nav(page, "How it learned");                                     // left again without going back to it: it is still kept
  await expect(page).toHaveURL(/how-it-learned/);
  await nav(page, "Machines");
  await expect(left).toContainText("with 1 change", SLOW);
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass", SLOW);
  await page.getByTestId("sys-left-restore").click();
  await expect(size).toHaveText(edited);
  await expect(left).toHaveCount(0);
  await page.getByTestId("sys-undo").click();
  await expect(size).not.toHaveText(edited);
});

test.describe("with the stand-in", () => {
  test.skip(!OWN, "needs FORGE_E2E_OWN_PORT");
  test("a machine the model proposed is set aside, not lost, when another one is opened, also once its card is closed", async ({ page }) => {
    test.setTimeout(600_000);
    await page.goto("/");
    await page.getByTestId("own-model").getByRole("button", { name: /^Motor and wheel/ }).click();
    await page.getByTestId("own-go").click();
    await expect(page.getByTestId("sys-name")).toHaveText("Motor stand", SLOW);
    const open = async (id: string, name: string) => {
      await page.getByTestId("sys-new-button").click();
      await page.getByTestId(id).click();
      await expect(page.getByTestId("sys-name")).toHaveText(name, SLOW);
    };
    const left = page.getByTestId("sys-left");
    await open("sys-open-example-gripper", "Two-finger gripper");
    await expect(left).toContainText("Motor stand, which the model proposed, was not saved. It was set aside when this machine opened.");
    await page.getByTestId("sys-left-restore").click();
    await expect(page.getByTestId("sys-name")).toHaveText("Motor stand");
    await expect(page.getByTestId("sys-proposal")).toContainText("You asked for");
    await expect(left).toHaveCount(0);                                   // the gripper is as it was opened: nothing of it to keep

    await page.getByTestId("sys-proposal").getByRole("button", { name: "Dismiss" }).click();
    await expect(page.getByTestId("sys-proposal")).toHaveCount(0);
    await nav(page, "Parts");
    await expect(page).toHaveURL(/\/parts/);
    await nav(page, "Machines");
    await expect(left).toContainText("Motor stand, which the model proposed, was not saved. It was set aside when you left this page.", SLOW);
    await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass", SLOW);
    await left.getByTestId("sys-left-drop").click();
    await expect(left).toHaveCount(0);
  });
});

// The server's answers here are written out, so that each kind of verdict comes up: the sentences are those of backend/forge/systems/motion.py
const CHECK = { lines: [], free: null, clash: null, positions: 24, tested: 24, finished: true };
const OUT = { motor: "motor_r", labels: ["Right motor", "Right wheel"], words: "Right motor turns Right wheel, but it is not screwed to Deck, or to anything that is: drawn still, and not checked in motion." };
const KINDS = [
  { kind: "clear", says: "It runs: no part hits another", small: "With every motor turned by the same angle",
    check: { ...CHECK, status: "clear", headline: "Turned through 360° in 24 steps, every motor by the same angle: no part runs into another." } },
  { kind: "left-out", says: "Right motor was not turned", small: "What was turned hit nothing", left_out: [OUT],
    check: { ...CHECK, status: "unknown", headline: `What was turned ran into nothing, but not everything was turned. ${OUT.words}` } },
  { kind: "hits", says: "Long reinforced lifting arm hits a screw", small: null,
    check: { ...CHECK, status: "collision", headline: "Long reinforced lifting arm meets ISO 4762 M3×10 after 9.5°.",
      clash: { a: "deck", b: "screw", a_label: "Long reinforced lifting arm", b_label: "ISO 4762 M3×10", parts: ["deck"], at: 9.5, angle_deg: 9.5, of: "Left motor", seen_deg: 10, volume_mm3: 3 } } },
];
for (const size of [{ width: 1211, height: 908 }, { width: 1024, height: 768 }, { width: 390, height: 844 }])
  test(`${size.width} px: the verdict of a run is read whole, beside a long machine name`, async ({ page }) => {
    test.setTimeout(600_000);
    await page.setViewportSize(size);
    let now = KINDS[0], hold: Promise<void> = Promise.resolve();
    await page.route("**/api/systems/build", async (route) => {
      const r = await route.fetch({ timeout: 300_000 }), body = await r.json();
      body.spec.name = "Two-wheel robot base with a raised deck for a camera and a lifting arm";
      if (body.run?.motion) body.run.motion.left_out = now.left_out ?? [];
      await route.fulfill({ response: r, json: body });
    });
    await page.route("**/api/systems/motion", async (route) => { await hold; await route.fulfill({ json: { motion: null, reason: null, row: null, check: now.check } }); });
    await page.route("**/api/systems/motion/fix", (route) => route.fulfill({ status: 500, json: { error: "not here" } }));
    for (now of KINDS) {
      let go = () => {};
      hold = new Promise<void>((r) => { go = r; });
      await page.goto("/systems");
      await expect(page.getByTestId("sys-run")).toHaveText("Run it", SLOW);
      expect(await page.locator("h1").evaluate((e) => e.getBoundingClientRect().height)).toBeLessThan(size.width < 1024 ? 46 : 26);   // a long name leaves the view its room
      await page.getByTestId("sys-run").click();
      const said = page.getByTestId("sys-run-verdict"), strip = page.getByTestId("sys-run-strip");
      const whole = () => strip.evaluate((e) => {
        const v = e.querySelector('[data-testid="sys-run-verdict"]')!, b = e.getBoundingClientRect();
        const t = document.createRange(); t.selectNodeContents(v); const r = t.getBoundingClientRect();
        const over = [...document.querySelectorAll('[data-testid="sys-explode"], [data-testid="sys-summary"]')].some((o) => {
          const q = o.getBoundingClientRect(); return q.left < b.right && b.left < q.right && q.top < b.bottom && b.top < q.bottom; });
        return { cut: v.scrollWidth > v.clientWidth + 1 || getComputedStyle(v).textOverflow === "ellipsis", inside: r.left >= b.left && r.right <= b.right && r.top >= b.top && r.bottom <= b.bottom, over, lines: Math.round(r.height / 18) };
      });
      const good = { cut: false, inside: true, over: false };
      await expect(said).toHaveText("Checking that no parts meet");
      expect(await whole()).toMatchObject(good);
      go();
      await expect(said).toHaveText(now.says);
      await expect(page.getByTestId("sys-run-check")).toContainText(now.check.headline);      // the whole sentence, for a screen reader
      if (now.small) await expect(strip).toContainText(now.small);
      expect(await whole()).toMatchObject(good);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
      if (process.env.FORGE_E2E_SHOTS) await page.screenshot({ path: `${process.env.FORGE_E2E_SHOTS}/verdict-${size.width}-${now.kind}.png` });
    }
  });
