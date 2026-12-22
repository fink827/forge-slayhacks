import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { pickPart } from "./helpers";

// Changing the machine on screen by saying it: the line under the view of /systems (src/components/systems/say). Real backend, real builds
// and checks. The model is a scripted stand-in (backend/scripts/llama_stand_in.py), so nothing here says how good the real one is:
//   FORGE_E2E_WEB_PORT=3097 FORGE_E2E_API_PORT=8097 FORGE_E2E_OWN_PORT=8197 npx playwright test say
// FORGE_SAY_SHOTS=<folder> also writes pictures there.
const ON = !!process.env.FORGE_E2E_OWN_PORT;
const SLOW = { timeout: 300_000 };
const SIZES = [{ width: 1440, height: 900 }, { width: 390, height: 844 }];
const shot = async (page: Page, name: string) => { if (process.env.FORGE_SAY_SHOTS) await page.screenshot({ path: `${process.env.FORGE_SAY_SHOTS}/${name}.png` }); };
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const open = async (page: Page, query = "") => {
  await page.goto(`/systems${query}`);
  await expect(page.getByTestId("say-bar")).toBeVisible(SLOW);
};
const size = (page: Page) => page.evaluate(() => {      // the drawn width of one solid, read from the scene itself
  const scene = (document.querySelector("canvas") as unknown as { __forgeScene: { getObjectByName: (n: string) => { geometry: { boundingSphere: { radius: number } | null; computeBoundingSphere: () => void } } | undefined } }).__forgeScene;
  const names: string[] = [];
  (scene as unknown as { traverse: (f: (o: { name: string; type: string }) => void) => void }).traverse((o) => { if (o.type === "Mesh" && o.name.startsWith("wheel_l")) names.push(o.name); });
  const m = scene.getObjectByName(names[0])!;
  m.geometry.computeBoundingSphere();
  return m.geometry.boundingSphere!.radius;
});
const glow = (page: Page, part: string) => page.evaluate((p) => {
  const scene = (document.querySelector("canvas") as unknown as { __forgeScene: { traverse: (f: (o: { name: string; type: string; material?: { emissiveIntensity: number } }) => void) => void } }).__forgeScene;
  let most = 0;
  scene.traverse((o) => { if (o.type === "Mesh" && o.name.startsWith(p)) most = Math.max(most, o.material?.emissiveIntensity ?? 0); });
  return most;
}, part);
const colour = (page: Page, part: string) => page.evaluate((p) => {
  const scene = (document.querySelector("canvas") as unknown as { __forgeScene: { traverse: (f: (o: { name: string; type: string; material?: { color: { getHexString: () => string } } }) => void) => void } }).__forgeScene;
  let hex = "";
  scene.traverse((o) => { if (o.type === "Mesh" && o.name.startsWith(p)) hex = o.material!.color.getHexString(); });
  return hex;
}, part);
const axe = async (page: Page) => {
  const { violations } = await new AxeBuilder({ page }).include("[data-testid=say-bar]").include("[data-testid=sys-panel]").withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
};

test.setTimeout(900_000);

for (const s of SIZES)
  test(`${s.width} px: a simple change needs no AI, what followed is listed, the parts light up, and every step can be taken back`, async ({ page }) => {
    await page.setViewportSize(s);
    await open(page);
    const line = page.getByRole("textbox", { name: "Change it" }), said = page.getByTestId("say-said");
    await expect(page.getByTestId("say-ideas").getByRole("button").first()).toHaveText("Make the wheels 100 mm");
    expect(await sideScroll(page)).toBe(0);
    await axe(page);
    await shot(page, `say-${s.width}-1-start`);
    const before = await size(page);
    // a size of its own for each width: FORGE keeps finished answers, and one it has already given skips the plan
    const to = s.width > 500 ? 102 : 104;       // not 100: the page's own suggestion, whose answer is kept from the start

    // by keyboard alone
    await line.focus();
    await page.keyboard.type(`left wheel ${to}`);
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("say-now")).toBeVisible();
    await expect(page.getByTestId("say-go")).toHaveAccessibleName("Stop");
    await expect(page.getByTestId("say-plan")).toContainText(new RegExp(`Left wheel\\s*diameter\\s*90 mm\\s*${to} mm`));      // told before it is built
    expect(await glow(page, "wheel_l")).toBeGreaterThan(0);
    await shot(page, `say-${s.width}-2-working`);
    await expect(page.getByTestId("say-ended")).toContainText(`Left wheel, diameter: 90 mm → ${to} mm.`, SLOW);
    expect(await glow(page, "wheel_l")).toBeGreaterThan(0);
    await shot(page, `say-${s.width}-3-changed`);
    await expect(said).toContainText(`Left wheel, diameter from 90 mm to ${to} mm.`);
    expect(await size(page)).toBeGreaterThan(before * 1.05);
    await expect(line).toHaveValue("");
    // the hint is for the machine as it now stands: never the size it already has
    await expect(line).toHaveAttribute("placeholder", s.width > 500 ? "make the wheels 110 mm" : "in your words");
    const card = page.getByTestId("say-card");
    await expect(card).toContainText("Changed. No check fails.");
    await expect(page.getByTestId("say-rows").getByRole("row").last()).toHaveText(new RegExp(`Left wheel\\s*diameter\\s*90 mm\\s*${to} mm`));
    await expect(page.getByTestId("say-followed")).toContainText("Right wheel");
    await expect(page.getByTestId("say-followed")).toContainText(/Front and rear skid/);
    await expect(page.getByTestId("say-who")).toHaveText("Read by FORGE's code. No AI was used.");
    expect(await sideScroll(page)).toBe(0);
    await axe(page);
    await expect.poll(() => glow(page, "wheel_l"), { timeout: 20_000 }).toBe(0);      // it goes out again
    await page.getByTestId("say-show").click();
    await expect(page.getByTestId("sys-focus")).toContainText("What changed");
    await page.getByTestId("sys-focus-clear").click();

    // what is so already is said once, on the line, and adds no step
    await line.fill(`left wheel ${to}`);
    await line.press("Enter");
    await expect(page.getByTestId("say-ended")).toContainText(`is ${to} mm already`, SLOW);
    await expect(card).toHaveCount(0);

    // FORGE refuses a deck too narrow for its motors, in its own words, and nothing changes
    await line.fill("deck 40 mm wide");
    await line.press("Enter");
    await expect(page.getByTestId("say-ended")).toContainText("Refused; nothing was changed.", SLOW);
    await expect(page.getByTestId("say-why")).toContainText("with this change");
    await expect(line).toHaveValue("deck 40 mm wide");
    await page.getByTestId("say-show").click();
    await expect(page.getByTestId("sys-focus")).toContainText("Where it fails");
    await shot(page, `say-${s.width}-4-refused`);

    // the second change; then back to the start in one step
    await line.fill("carry 2 kg");
    await line.press("Enter");
    await expect(page.getByTestId("say-ended")).toContainText("1 kg → 2 kg", SLOW);
    const steps = page.getByTestId("say-history").getByRole("listitem");
    await expect(steps).toHaveCount(3);
    await expect(steps.nth(0)).toContainText("On screen");
    await expect(steps.nth(1)).toContainText(`“left wheel ${to}”`);
    await page.getByTestId("say-history").scrollIntoViewIfNeeded();
    await shot(page, `say-${s.width}-5-history`);
    await page.getByRole("button", { name: "Go back to: as it was opened" }).click();
    await expect(page.getByTestId("say-ended")).toContainText(`Undone. The machine is as it was before “left wheel ${to}”.`);
    await expect(page.getByTestId("say-history")).toHaveCount(0);
    expect(await size(page)).toBeCloseTo(before, 3);

    // "undo that" is understood too, and says so when there is nothing to undo
    await line.fill("undo that");
    await line.press("Enter");
    await expect(page.getByTestId("say-ended")).toContainText("nothing to undo", SLOW);
  });

test("a suggestion is one click, the panel's own edits join the history, and the header's Undo is the same Undo", async ({ page }) => {
  await open(page, "?example=gripper");
  await page.getByRole("button", { name: "Make the fingers 2 mm thicker" }).click();
  await expect(page.getByTestId("say-ended")).toContainText("Finger A, thickness: 6 mm → 8 mm.", SLOW);
  // a part picked while it is lit keeps the colour of a picked part when the light goes out
  await pickPart(page, "finger_a");
  await expect.poll(() => glow(page, "finger_a"), { timeout: 60_000 }).toBe(0);
  expect(await colour(page, "finger_a")).toBe("f0692d");
  expect(await colour(page, "finger_b")).not.toBe("f0692d");
  await page.getByTestId("sys-undo").click();
  await expect(page.getByTestId("say-ended")).toContainText("Undone.");
  await expect(page.getByTestId("sys-undo")).toBeDisabled();
  await pickPart(page, "finger_a");
  await page.locator("#sys-width").fill("13");
  await page.locator("#sys-width").press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Change applied", SLOW);
  await page.getByTestId("sys-whole").click();        // the changes are the whole machine's
  await expect(page.getByTestId("say-history")).toContainText("finger_a.width");
  // saved, the history still says what each change was
  await page.getByTestId("sys-save").click();
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 1", SLOW);
  await expect(page.getByTestId("say-history")).toContainText("finger_a.width");
});

test.describe("without the model", () => {
  test.skip(ON, "the stand-in is on");
  test("what code can't read is answered with the reason, and the sentence stays in the box", async ({ page }) => {
    await open(page);
    const line = page.getByTestId("say-text");
    await line.fill("make the arm 20 mm longer");
    await line.press("Enter");
    await expect(page.getByTestId("say-ended")).toContainText("couldn't place “arm”", SLOW);
    await expect(page.getByTestId("say-why")).toContainText("The parts here: deck");
    await expect(line).toHaveValue("make the arm 20 mm longer");
    await expect(page.getByTestId("say-ended")).not.toContainText("AI");
  });
});

test.describe("with the stand-in", () => {
  test.skip(!ON, "needs FORGE_E2E_OWN_PORT");
  for (const s of SIZES)
    test(`${s.width} px: the model's first answer is turned down, the second one applies; it can be stopped; it may say no`, async ({ page }) => {
      await page.setViewportSize(s);
      await open(page);
      const line = page.getByTestId("say-text");
      await expect(page.getByTestId("say-ideas").getByRole("button").last()).toHaveText("Make the deck sturdier");
      await line.fill("a slimmer deck");
      await line.press("Enter");
      await expect(page.getByTestId("say-now")).toContainText("The AI model is writing the change", SLOW);
      await expect(page.getByTestId("say-tries")).toContainText("Try 1: built, but turned down", SLOW);
      await shot(page, `say-${s.width}-6-model-second-try`);
      await expect(page.getByTestId("say-ended")).toContainText("Deck, width: 120 mm → 110 mm.", SLOW);
      await expect(page.getByTestId("say-who")).toContainText("Written by the AI model (stand-in, not a model), which can be wrong.");
      await shot(page, `say-${s.width}-7-model-changed`);
      await axe(page);

      await line.fill("put it on springs");
      await line.press("Enter");
      await expect(page.getByTestId("say-why")).toContainText("FORGE has no springs", SLOW);
      await line.fill("Make the deck sturdier");
      await line.press("Enter");
      await expect(page.getByTestId("say-now")).toContainText("AI model", SLOW);
      await page.getByTestId("say-go").click();
      await expect(page.getByTestId("say-ended")).toContainText("Stopped. Nothing was changed.");
      await expect(page.getByTestId("say-history").getByRole("listitem")).toHaveCount(2);
    });
});
