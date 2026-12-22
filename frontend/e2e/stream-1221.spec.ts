import { expect, test, type Page } from "@playwright/test";

// The wait for FORGE's own model, on the front page: its text appears piece by piece while it writes, long before the run ends,
// under a label that says who writes it, and a try that FORGE's code turned down is said to be one, with the number of the next.
// The model is the scripted stand-in (backend/scripts/llama_stand_in.py, 0.8 s a piece as playwright.config.ts starts it), so
// nothing here says how good or fast the real one is:
//   FORGE_E2E_OWN_PORT=8198 npx playwright test stream-1221
const OWN = !!process.env.FORGE_E2E_OWN_PORT;
const SLOW = { timeout: 180_000 };
test.setTimeout(400_000);

type Seen = { at: number; text: string; caption: string; height: number; tags: number };
/** Every change of the model's text box from now on: its text, the label above it, its height, and how many elements are in it. */
const record = (page: Page) => page.evaluate(() => {
  const w = window as unknown as { __seen: Seen[] };
  w.__seen = [];
  const look = () => {
    const pre = document.querySelector("[data-testid='own-text']") as HTMLElement | null;
    if (!pre) return;
    const s = { at: performance.now(), text: pre.textContent ?? "", caption: document.querySelector("[data-testid='own-caption']")?.textContent ?? "",
                height: Math.round(pre.getBoundingClientRect().height), tags: pre.querySelectorAll("*").length };
    const last = w.__seen[w.__seen.length - 1];
    if (!last || last.text !== s.text || last.caption !== s.caption || last.height !== s.height) w.__seen.push(s);
  };
  new MutationObserver(look).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
});
const seen = (page: Page) => page.evaluate(() => (window as unknown as { __seen: Seen[] }).__seen);
const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test.describe("the model's text as it writes", () => {
  test.skip(!OWN, "needs FORGE_E2E_OWN_PORT");

  for (const [size, motion] of [[{ width: 1211, height: 908 }, "no-preference"], [{ width: 390, height: 844 }, "reduce"]] as const)
    test(`${size.width} px, ${motion === "reduce" ? "reduced motion" : "motion"}: text arrives before the end, labelled, and try 2 says why`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.emulateMedia({ reducedMotion: motion });
      await page.goto("/");
      await record(page);
      // the stand-in's first gear reduction puts a bigger gear between plates too small for it; FORGE's checks turn it down
      await page.getByTestId("own-request").fill(`A NEMA 17 motor with an 18-tooth pinion that drives a 64-tooth gear, streamed at ${size.width} px.`);
      await page.getByTestId("own-go").click();
      const caption = page.getByTestId("own-caption"), text = page.getByTestId("own-text");
      await expect(caption).toHaveText("FORGE's own model is writing…");
      await expect(text).toContainText("teeth=64", SLOW);
      await expect(page.getByTestId("own-progress")).toContainText("Proposal 1 of 3: FORGE is building and checking it", SLOW);
      await expect(caption).toHaveText("What FORGE's own model wrote, try 1 of 3");

      const one = (await seen(page)).filter((s) => s.caption === "FORGE's own model is writing…");
      const words = [...new Set(one.map((s) => s.text))].filter(Boolean);
      expect(words.length).toBeGreaterThanOrEqual(3);                                     // piece by piece, not all at once
      words.slice(1).forEach((t, i) => expect(t.startsWith(words[i])).toBe(true));          // each piece adds to what was there
      expect(words[0]).not.toContain("teeth=64");
      expect(words[words.length - 1]).toContain("from gear_reduction\ngear: teeth=64");
      expect(one[one.length - 1].at - one.find((s) => s.text)!.at).toBeGreaterThan(1500);    // and the words came over seconds
      expect(new Set((await seen(page)).map((s) => s.height)).size).toBe(1);               // one height throughout: nothing jumps
      expect(Math.max(...one.map((s) => s.tags))).toBeLessThanOrEqual(1);                  // plain text, and the cursor at most

      const cursor = text.locator("span[aria-hidden]");
      await expect(cursor).toHaveCount(0);                                                 // gone once the model has stopped
      await expect(page.getByTestId("own-progress")).toContainText("Proposal 1 of 3: built, but FORGE's checks fail", SLOW);
      await expect(caption).toHaveText("FORGE's code rejected proposal 1, so the model is trying again: try 2 of 3. FORGE's own model is writing…", SLOW);
      await expect(text).toContainText("back: length=145", SLOW);
      await expect(cursor).toHaveCount(1);
      const animation = await cursor.evaluate((c) => getComputedStyle(c).animationName);
      expect(animation === "none").toBe(motion === "reduce");                               // the cursor blinks only for those who allow motion
      expect(await sideScroll(page)).toBe(0);
      await page.screenshot({ path: test.info().outputPath(`try2-${size.width}.png`) });

      await page.getByTestId("own-go").click();                                           // Stop: the second build isn't this test's
      await expect(page.getByTestId("own-said")).toHaveText("Stopped. Nothing was changed.");
    });
});
