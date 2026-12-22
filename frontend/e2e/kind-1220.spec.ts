import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// What kind of thing was asked for, and whether the machine is that kind (backend/forge/systems/kind.py, ordinary code). Real backend,
// builds and checks; the model is the scripted stand-in (backend/scripts/llama_stand_in.py), so nothing here says how good the real one is:
//   FORGE_E2E_WEB_PORT=3098 FORGE_E2E_API_PORT=8098 FORGE_E2E_OWN_PORT=8198 npx playwright test kind-1220
const SLOW = { timeout: 300_000 };
const shot = (page: Page, name: string) => (process.env.SHOTS ? page.screenshot({ path: `${process.env.SHOTS}/${name}.png` }) : Promise.resolve());
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const axe = async (page: Page, where: string) => {
  const { violations } = await new AxeBuilder({ page }).include(where).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
};
async function ask(page: Page, words: string) {
  await page.goto("/systems");
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", SLOW);
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("own-request").fill(words);
  await page.getByTestId("own-go").click();
}

test.describe("with the stand-in", () => {
  test.skip(!process.env.FORGE_E2E_OWN_PORT, "needs FORGE_E2E_OWN_PORT");
  test.setTimeout(600_000);

  for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    test(`${size.width} px: a drone is declined from FORGE's list at once, and the model is not asked`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto("/");
      const request = page.getByTestId("own-request");
      await request.fill(`A drone that flies for 20 minutes, seen at ${size.width} px`);
      await request.press("Enter");
      const no = page.getByTestId("own-declined");
      await expect(no).toContainText("FORGE can't make a drone.", SLOW);
      await expect(no).toContainText("It has no propellers or wings, so nothing it makes can fly or swim.");
      await expect(no).toContainText("This comes from FORGE's own list of what it can make, not from the AI model, which was not asked.");
      await expect(page.getByTestId("own-progress")).toHaveCount(0);
      await expect(page.getByTestId("own-closest").getByRole("link")).toHaveCount(3);
      expect(await sideScroll(page)).toBe(0);
      await axe(page, "[data-testid=own-model]");
      await no.scrollIntoViewIfNeeded();
      await shot(page, `drone-${size.width}`);
    });

    test(`${size.width} px: four wheels asked, two-wheel base made: the page leads with what it is not, not with the checks`, async ({ page }) => {
      await page.setViewportSize(size);
      await ask(page, `A robot car with four wheels, seen at ${size.width} px`);
      const lead = page.getByTestId("sys-not-asked");
      await expect(lead).toContainText("This is not a car with four wheels. FORGE made a two-wheel robot base instead.", SLOW);
      await expect(lead).toContainText("You asked for four wheels. This has two.", SLOW);
      await expect(lead).toContainText("FORGE's AI tried 3 times; this is the nearest.");
      await expect(lead.getByTestId("own-closest").getByRole("link")).toHaveCount(3);
      // it comes before the numbers that match and before the count of checks
      const card = page.getByTestId("sys-proposal");
      expect((await card.innerText()).indexOf("This is not a car")).toBeLessThan((await card.innerText()).indexOf("in the request"));
      expect(await sideScroll(page)).toBe(0);
      await axe(page, "[data-testid=sys-proposal]");
      await lead.scrollIntoViewIfNeeded();
      await shot(page, `four-wheels-${size.width}`);
    });
  }

  test("an arm with two joints that comes out as a robot base is called what it is", async ({ page }) => {
    await ask(page, "A robot arm with two joints, lifts 200 g");
    await expect(page.getByTestId("sys-not-asked")).toContainText("This is not a robot arm with two joints. FORGE made a two-wheel robot base instead.", SLOW);
    await shot(page, "arm-1440");
  });

  test("a motor screwed to nothing gets a plain line under what to look at and beside Drive it, and a request that comes with a base", async ({ page }) => {
    await ask(page, "A turntable for photographing shoes, 200 mm");
    const beside = page.getByTestId("sys-loose-drive");
    await expect(beside).toContainText("The motor isn't screwed to anything yet", SLOW);
    await expect(page.getByTestId("sys-drive")).toBeVisible();
    await expect(page.getByTestId("sys-loose")).toContainText("Ask for: “A motorized turntable with a 200 mm disc.”");
    await expect(page.getByTestId("sys-found")).toContainText("What to look at before you build it");
    await expect(page.getByTestId("sys-checks-pill")).not.toContainText("fail");        // no new failing check
    await shot(page, "loose-1440");
    await page.setViewportSize({ width: 390, height: 844 });
    await beside.scrollIntoViewIfNeeded();
    expect(await sideScroll(page)).toBe(0);
    await shot(page, "loose-390");
    await beside.getByRole("link").click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByTestId("own-request")).toHaveValue("A motorized turntable with a 200 mm disc.");
  });

  test("after three failed proposals a machine that works comes first, the failed one second", async ({ page }) => {
    await ask(page, "A wobbly robot base that drives on two wheels");
    await page.getByTestId("sys-instead-failed").click();          // the nearest machine that passes leads now (asked-gaps-1221.spec.ts); the failed one is one click away
    const close = page.getByTestId("sys-proposal-close");
    await expect(close).toContainText("This one is close and passes: open it", SLOW);
    await expect(close.getByRole("link")).toHaveCount(1);
    const card = await page.getByTestId("sys-proposal").innerText();
    expect(card.indexOf("This one is close")).toBeLessThan(card.indexOf("None of its"));
    await shot(page, "three-failed-1440");
  });

  test("three proposals and no machine at all: a machine that works still comes first", async ({ page }) => {
    await ask(page, "Some nonsense for the closest test");
    const close = page.getByTestId("own-none-close");
    await expect(close).toContainText("This one is close and passes: open it", SLOW);
    await expect(page.getByTestId("own-error")).toContainText("FORGE could not build a machine from what it wrote");
    const box = await page.getByTestId("own-model").innerText();
    expect(box.indexOf("This one is close")).toBeLessThan(box.indexOf("FORGE could not build a machine"));
  });

  test("a box twice for a request that names no kind: the third proposal is asked for the kind FORGE read, and the page says so", async ({ page }) => {
    await ask(page, "Something that can hold my camera");
    const said = page.getByTestId("sys-proposal-asked-as");
    await expect(said).toContainText("asked it for a stand that can hold my camera", SLOW);       // in a <q>: its marks are drawn, not text
    await expect(said).toContainText("still compared with your own words");
    await expect(page.getByTestId("sys-not-asked")).toHaveCount(0);
    await expect(page.getByTestId("sys-unconfirmed")).toHaveCount(0);
    await axe(page, "[data-testid=sys-proposal]");
    await shot(page, "asked-as-1440");
    await page.setViewportSize({ width: 390, height: 844 });
    await said.scrollIntoViewIfNeeded();
    expect(await sideScroll(page)).toBe(0);
    await shot(page, "asked-as-390");
  });

  test("a quadcopter frame and a robot that walks are declined from FORGE's list, each named with its article", async ({ page }) => {
    for (const [words, said] of [["A quadcopter frame with four motors", "FORGE can't make a quadcopter frame."], ["A humanoid robot that walks on two legs", "FORGE can't make a robot that walks."]]) {
      await page.goto("/");
      await page.getByTestId("own-request").fill(words);
      await page.getByTestId("own-request").press("Enter");
      await expect(page.getByTestId("own-declined")).toContainText(said, SLOW);
      await expect(page.getByTestId("own-declined")).toContainText("This comes from FORGE's own list of what it can make, not from the AI model, which was not asked.");
      await expect(page.getByTestId("own-progress")).toHaveCount(0);
      await shot(page, words.startsWith("A quad") ? "quadcopter-frame-1440" : "walks-1440");
    }
  });

  test("a winch with a hand-sized drum and a robot arm on one motor are what was asked: no box says FORGE can't confirm it", async ({ page }) => {
    for (const [words, name] of [["A winch that lifts 5 kg with a hand-sized drum", "Spool on a motor"], ["A robot arm that picks up a 200 g cup and drops it in a bin", "Arm turned by a motor"]]) {
      await ask(page, words);
      await expect(page.getByTestId("sys-name")).toHaveText(name, SLOW);
      await expect(page.getByTestId("sys-asked-summary")).toContainText("1 number in the request", SLOW);       // the comparison has come back
      await expect(page.getByTestId("sys-unconfirmed")).toHaveCount(0);
      await expect(page.getByTestId("sys-not-asked")).toHaveCount(0);
      await expect(page.getByTestId("sys-renamed")).toHaveCount(0);               // a name that holds is the model's own
      await shot(page, name.startsWith("Spool") ? "winch-1440" : "arm-one-motor-1440");
    }
  });

  test("a machine the AI named after a part it doesn't have is named by what it is, and the page says what the AI called it", async ({ page }) => {
    for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(size);
      await ask(page, "A robot arm that picks up a cup");                         // the stand-in answers as round six did: one motor turning an arm, named "gripper"
      await expect(page.getByTestId("sys-name")).toHaveText("Motor turning an arm", SLOW);
      const said = page.getByTestId("sys-renamed");
      await expect(said).toHaveText("FORGE's AI named this machine “gripper”, but it has no gripper. FORGE's code named it by what it is: a motor turning an arm.");
      await expect(page.getByTestId("sys-asked-summary")).toContainText("no number FORGE could compare", SLOW);
      await expect(page.getByTestId("sys-not-asked")).toHaveCount(0);             // a robot arm was asked for and one motor turning an arm is one
      expect(await sideScroll(page)).toBe(0);
      await axe(page, "[data-testid=sys-asked]");
      await said.scrollIntoViewIfNeeded();
      await shot(page, `renamed-${size.width}`);
    }
  });

  test("when nothing of the request can be confirmed the page says so before the checks", async ({ page }) => {
    await ask(page, "Something nice for my desk");
    await expect(page.getByTestId("sys-unconfirmed")).toContainText("FORGE can't confirm that this is what you asked for.", SLOW);
    await expect(page.getByTestId("sys-unconfirmed")).toContainText("Your request has no number FORGE could compare, and FORGE can't tell from your words what kind of thing you meant.");
    await shot(page, "unconfirmed-1440");
  });

  test("when FORGE read the kind and can't confirm the machine is one, the box names the kind and what the machine is", async ({ page }) => {
    for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(size);
      await ask(page, "A jointed robot arm that drops it in a bin");              // the stand-in answers with one motor turning an arm
      const box = page.getByTestId("sys-unconfirmed");
      await expect(box).toContainText("FORGE can't confirm that this is what you asked for.", SLOW);
      await expect(box).toContainText("FORGE read your words as a robot arm. This machine is a motor turning an arm, and FORGE can't tell whether that is the one you meant.");
      await expect(box).toContainText("Your request has no number FORGE could compare.");
      await expect(box).not.toContainText("can't tell from your words what kind of thing you meant");
      await expect(page.getByTestId("sys-not-asked")).toHaveCount(0);
      expect(await sideScroll(page)).toBe(0);
      await axe(page, "[data-testid=sys-asked]");
      await box.scrollIntoViewIfNeeded();
      await shot(page, `unconfirmed-kind-${size.width}`);
    }
  });
});
