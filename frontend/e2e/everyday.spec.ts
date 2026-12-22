import { expect, test, type Page } from "@playwright/test";

// Everyday objects without a key (backend forge/everyday.py): a request typed in the chat is built, its own sizes are
// in the Params panel and the recipe rebuilds it from there, and a chat edit changes the same sizes. A cold judge got
// only a question for "a stand for my phone" on 2026-12-16. Real backend without a key, no mocks.
test.setTimeout(300_000);
const SLOW = { timeout: 120_000 };
const box = (page: Page) => page.getByLabel("Describe your part or change");

async function ask(page: Page, text: string) {
  await box(page).first().fill(text);
  await box(page).first().press("Enter");
}

test("a phone stand is typed, resized in Params and resized again in the chat", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a stand for my phone");
  await expect(page.getByLabel("Design name")).toHaveValue("Phone stand", SLOW);
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log).toContainText("Created a phone stand: width 70 mm, base depth 120 mm, height 90 mm");
  await expect(log).toContainText("Read by fixed rules, not AI.");
  await expect(log).not.toContainText("Template");   // "Template custom" says nothing to a visitor
  await expect(page.getByText("Rule-based parser", { exact: true })).toBeVisible();   // never posed as a model
  await expect(page.getByTestId("refusal-question")).toHaveCount(0);

  // Params: the stand's own sizes with their units, not the Custom Part's box
  await page.getByRole("tab", { name: "Sizes" }).click();
  const sizes = page.getByTestId("recipe-sizes");
  await expect(sizes.getByRole("textbox")).toHaveCount(7);
  for (const name of ["Width", "Base depth", "Height", "Thickness", "Back angle", "Slot", "Lip"]) await expect(sizes.getByLabel(name, { exact: true })).toBeVisible();
  await expect(sizes.getByLabel("Width", { exact: true })).toHaveValue("70");
  await expect(page.getByLabel("Length", { exact: true })).toHaveCount(0);            // the inert box sizes are not offered
  await expect(page.getByLabel("Base shape")).toHaveCount(0);

  // a size set there is rebuilt by the recipe and saved as a version
  await sizes.getByLabel("Width", { exact: true }).fill("85");
  await sizes.getByLabel("Width", { exact: true }).press("Enter");
  await expect(page.getByRole("button", { name: /^Design history\s*2$/ })).toBeVisible(SLOW);
  await expect(sizes.getByLabel("Width", { exact: true })).toHaveValue("85");

  // a value outside the size's range is refused with the reason, and the part keeps its size
  await sizes.getByLabel("Height", { exact: true }).fill("400");
  await sizes.getByLabel("Height", { exact: true }).press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: "design invalid" })).toContainText("The height of a phone stand can be 50 to 250 mm; 400 mm was asked for.", SLOW);
  await expect(sizes.getByLabel("Height", { exact: true })).toHaveValue("90");

  // after a reload the sizes are still the stand's own
  await page.reload();
  await page.getByRole("tab", { name: "Sizes" }).click();
  await expect(page.getByTestId("recipe-sizes").getByLabel("Width", { exact: true })).toHaveValue("85", SLOW);

  // a chat edit changes the same size
  await page.getByRole("tab", { name: "Chat" }).click();
  await ask(page, "make it 10 mm wider");
  await expect(page.getByRole("log", { name: "Conversation" })).toContainText("Updated width 85 → 95 mm.", SLOW);
  await page.getByRole("tab", { name: "Sizes" }).click();
  await expect(page.getByTestId("recipe-sizes").getByLabel("Width", { exact: true })).toHaveValue("95", SLOW);
});

test("a word that makes it another thing gets the question, and a stated load is answered as a load", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a fish hook");
  const q = page.getByTestId("refusal-question");
  await expect(q).toContainText("FORGE's rules don't know “fish hook”: nothing was built.", SLOW);
  // its first list, things for the home, is open from the start
  await page.getByTestId("refusal-parts").getByRole("button", { name: /Wall hook/ }).click();
  await expect(page.getByLabel("Design name")).toHaveValue("Wall hook", SLOW);
  await ask(page, "a hook that holds 20 kg on the wall");
  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log).toContainText("Strap made 10 mm thick for the 20 kg", SLOW);
  await expect(log).toContainText("An estimate, not a promise");
  await expect(log).not.toContainText("Not used: 20 kg");
});

// Codex R5, finding 3: a size set in Params asks the backend to rebuild the spec and then saves it. With the answer
// delayed and another project opened meanwhile, the stand's spec was saved as a version of that other project.
test("a slow resize answer is dropped when another project was opened meanwhile, and no second edit starts under it", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a coaster");
  await expect(page.getByLabel("Design name")).toHaveValue("Coaster", SLOW);
  await page.getByRole("button", { name: "New Design" }).click();
  await ask(page, "a stand for my phone");
  await expect(page.getByLabel("Design name")).toHaveValue("Phone stand", SLOW);

  let hold = true, asked = 0;
  const release: (() => void)[] = [];
  await page.route("**/api/everyday/resize", async (route) => {
    asked++;
    if (hold) await new Promise<void>((go) => release.push(go));
    await route.continue();
  });
  let saved = 0;
  page.on("request", (r) => { if (r.method() === "POST" && /\/api\/projects\/[^/]+\/versions$/.test(r.url())) saved++; });

  await page.getByRole("tab", { name: "Sizes" }).click();
  const sizes = page.getByTestId("recipe-sizes");
  await sizes.getByLabel("Width", { exact: true }).fill("85");
  await sizes.getByLabel("Width", { exact: true }).press("Enter");
  await expect.poll(() => asked).toBe(1);
  // busy from the first request: a second edit does not start under it
  await sizes.getByLabel("Height", { exact: true }).fill("100");
  await sizes.getByLabel("Height", { exact: true }).press("Enter");
  await page.waitForTimeout(300);
  expect(asked).toBe(1);

  // the user opens the coaster while the stand's answer is still on its way
  await page.getByRole("button", { name: "Projects", exact: false }).first().click();
  await page.getByRole("button", { name: /^Coaster/ }).click();
  await expect(page.getByLabel("Design name")).toHaveValue("Coaster", SLOW);
  const answered = page.waitForResponse((r) => r.url().includes("/api/everyday/resize"));
  hold = false;
  release.forEach((go) => go());
  await answered;
  await page.waitForTimeout(1500);
  expect(saved).toBe(0);                                       // nothing was written anywhere
  await expect(page.getByLabel("Design name")).toHaveValue("Coaster");
  await page.getByRole("tab", { name: "Sizes" }).click();
  await expect(page.getByTestId("recipe-sizes").getByRole("textbox")).toHaveCount(4);   // still the coaster's four sizes
  await expect(page.getByRole("button", { name: /^Design history\s*1$/ })).toBeVisible();

  // the stand is as it was, and an edit made now goes through
  await page.getByRole("button", { name: /^Phone stand/ }).click();
  await expect(page.getByLabel("Design name")).toHaveValue("Phone stand", SLOW);
  await page.getByRole("tab", { name: "Sizes" }).click();
  await expect(sizes.getByLabel("Width", { exact: true })).toHaveValue("70");
  await sizes.getByLabel("Width", { exact: true }).fill("85");
  await sizes.getByLabel("Width", { exact: true }).press("Enter");
  await expect(sizes.getByLabel("Width", { exact: true })).toHaveValue("85", SLOW);
  await expect(page.getByRole("button", { name: /^Design history\s*2$/ })).toBeVisible(SLOW);
  expect(saved).toBe(1);
});
