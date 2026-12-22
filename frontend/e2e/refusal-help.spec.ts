import { expect, test, type Page } from "@playwright/test";

// A request for something FORGE doesn't make gets a question and parts that build, not a list of part names; and
// another part's name starts that part (the author on the live site, 2026-12-14). Real backend without a key, no mocks.
test.setTimeout(300_000);
const SLOW = { timeout: 120_000 };
const box = (page: Page) => page.getByLabel("Describe your part or change");

async function ask(page: Page, text: string) {
  await box(page).first().fill(text);
  await box(page).first().press("Enter");
}

test("a model zeppelin: the question, a job, a part, and it builds", async ({ page }) => {
  await page.goto("/parts");
  await expect(page.getByTestId("what-forge-makes")).toHaveText("Makes mechanical parts: brackets, gears, enclosures, wheels, pulleys, fasteners, hinges. Also simple things for the home or desk: a phone stand, a wall hook, a knob, a drawer handle.");
  await expect(page.getByTestId("refusal-pointer")).toHaveCount(0);
  await ask(page, "a model zeppelin");
  const q = page.getByTestId("refusal-question");
  await expect(q).toContainText("FORGE can't make “model zeppelin”.", SLOW);
  await expect(page.getByTestId("refusal-parts").getByRole("button", { name: /Phone stand/ })).toBeVisible();   // open from the start
  await expect(q).toContainText("What does your part need to do?");
  await expect(q).toBeInViewport();
  await expect(page.getByText("Rule-based parser", { exact: true })).toBeVisible();   // never posed as a model
  await expect(q).not.toContainText(/anthropic|claude/i);
  // the start screen points to it, and the pointer leads there
  await page.getByTestId("refusal-pointer").click();
  await expect(q.getByRole("button", { name: "Make something for the home or desk" })).toBeFocused();
  // the whole list is still there, behind its toggle
  await expect(page.getByTestId("refusal-all")).toHaveCount(0);
  await q.getByRole("button", { name: "See everything FORGE makes" }).click();
  await expect(page.getByTestId("refusal-all").getByRole("button")).toHaveCount(17);
  await q.getByRole("button", { name: "Hold something up" }).click();
  await expect(page.getByTestId("refusal-parts").getByRole("button")).toHaveCount(3);
  await page.getByTestId("refusal-parts").getByRole("button", { name: /Shelf L-bracket/ }).click();
  await expect(page.getByLabel("Design name")).toHaveValue("L-Bracket", SLOW);
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
  await expect(q).toHaveCount(0);   // answered: the old question is plain text
});

test("a gear asked for while a box is open is a new gear; a change stays a change", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a box for an Arduino");
  await expect(page.getByLabel("Design name")).toHaveValue("Electronics Enclosure", SLOW);
  await ask(page, "make it 20% wider");
  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log).toContainText(/Updated Width/, SLOW);
  await ask(page, "a gear with 30 teeth");
  await expect(page.getByLabel("Design name")).toHaveValue("Spur / Helical Gear", SLOW);
  await expect(log).toContainText("Started a new part instead of changing the Electronics Enclosure");
  // something FORGE doesn't make, with a part open: the same question, and the part stays
  await ask(page, "a toothbrush");
  await expect(page.getByTestId("refusal-question")).toContainText("Nothing was changed on the open part.", SLOW);
  await expect(page.getByLabel("Design name")).toHaveValue("Spur / Helical Gear");
});

test("on a phone the question is in view and its buttons fit", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/parts");
  await ask(page, "a toothbrush");   // "a phone stand" builds since forge/everyday.py
  const q = page.getByTestId("refusal-question");
  await expect(q.getByText("What does your part need to do?")).toBeInViewport(SLOW);
  await expect(q.getByRole("button", { name: "Hold something up" })).toBeInViewport();
  await q.getByRole("button", { name: "Fasten things together" }).click();
  const nut = page.getByTestId("refusal-parts").getByRole("button", { name: /M8 nut/ });
  await nut.scrollIntoViewIfNeeded();
  for (const b of await q.getByRole("button").all()) {
    const r = (await b.boundingBox())!;
    expect(r.x).toBeGreaterThanOrEqual(0);
    expect(r.x + r.width).toBeLessThanOrEqual(375);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await nut.click();
  await expect(page.getByLabel("Design name")).toHaveValue(/Threaded Fastener/, SLOW);
});

test("a missing length names the group of choices", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a rod 9 mm thick");
  await expect(page.getByTestId("refusal-question").getByRole("group", {
    name: "To build the rod I also need the length.", exact: true,
  })).toBeVisible(SLOW);
});
