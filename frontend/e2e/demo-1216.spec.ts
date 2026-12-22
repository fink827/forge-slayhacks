import { test, expect, type Page } from "@playwright/test";
import fs from "fs";
import path from "path";

// The guided demo of 16 December 2026: the start screen's first button runs a short tour of six steps, each a real
// request (nothing stored or pre-recorded); the full tour of nine steps is one button further. Both have Back, Pause,
// Next, Skip to the end and Stop. These tests drive the real app and the real kernel.

/** DEMO_SHOTS=<folder>: one picture per step is saved there (the folder is outside the repository). */
const SHOTS = process.env.DEMO_SHOTS;
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.waitForTimeout(700);   // the 3D view has drawn the part
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
}

/** What each step's caption says once its result is there, in order. */
const RESULT = [
  /^One typed sentence became a real solid in [\d.]+ s: a phone stand, [\d.]+ × [\d.]+ × [\d.]+ mm, \d+ g in PLA, measured on the geometry\.$/,
  /^Changed by words\. FORGE answered: Updated width 70 → 100 mm\. Rebuilt and measured again in [\d.]+ s, as version 2; the one before is kept\.$/,
  /^The fix: Web position center → flush\. The wheel was rebuilt and measured again: “Print orientation” now passes\. Checks with a warning or failure: 1 before, 0 after\.$/,
  /^The robot base refused deck\.width 120 → 40, and nothing changed\. Why: Interference between parts: \d+ pairs of parts overlap\. The card on the page lists every reason\.$/,
  /^“Will it hold 5 kg on the shelf\?” (First estimate, on a coarse mesh \([\d,.\s]+ unknowns, solved in \d+ s\): .+, safety factor [\d.]+\. An estimate, not the result: the fine check is still running\.|The fine mesh answered: .+)$/,
  /^Export: .+ written as a STEP file \(\d+ KB\) and read back by the kernel: 1 solid, volume differs by [\d.e+-]+ %\. Nothing is saved to your computer unless you press Download STEP\.$/,
];

const cap = (page: Page) => page.getByTestId("tour-caption");
const start = async (page: Page) => {
  await page.goto("/parts");
  await page.getByRole("button", { name: "Run the guided demo" }).click();
  await expect(cap(page)).toHaveAttribute("data-kind", "short");
  await expect(page.getByTestId("tour-step")).toHaveText("1/6");
};

/** Everything the screen reader's live region said, in order. */
async function listen(page: Page) {
  await page.addInitScript(() => {
    const heard: string[] = [];
    (window as unknown as { __heard: string[] }).__heard = heard;
    const watch = () => {
      const el = document.querySelector('[data-testid="tour-status"]');
      if (!el) { setTimeout(watch, 50); return; }
      new MutationObserver(() => { const t = el.textContent ?? ""; if (t && heard[heard.length - 1] !== t) heard.push(t); })
        .observe(el, { childList: true, characterData: true, subtree: true });
    };
    watch();
  });
  return () => page.evaluate(() => (window as unknown as { __heard: string[] }).__heard);
}

/** The caption stands in the page's flow: it ends where the view begins, inside the window, with every control in reach. */
async function clear(page: Page) {
  const boxes = await page.evaluate(() => {
    const r = (el: Element | null) => { const b = el?.getBoundingClientRect(); return b ? { top: b.top, bottom: b.bottom, left: b.left, right: b.right } : null; };
    const c = document.querySelector('[data-testid="tour-caption"]')!;
    return { cap: r(c)!, main: r(document.querySelector("main")), buttons: [...c.querySelectorAll("button")].map((b) => r(b)!),
             width: window.innerWidth, height: window.innerHeight, scroll: document.documentElement.scrollWidth };
  });
  expect(boxes.main, "the view is on the page").not.toBeNull();
  expect(boxes.cap.bottom, "the caption ends above the view").toBeLessThanOrEqual(boxes.main!.top + 1);
  expect(boxes.cap.top).toBeGreaterThanOrEqual(0);
  expect(boxes.cap.bottom, "the caption leaves more than half the window").toBeLessThan(boxes.height * 0.5);
  expect(boxes.scroll, "nothing is wider than the window").toBeLessThanOrEqual(boxes.width);
  for (const b of boxes.buttons) { expect(b.left).toBeGreaterThanOrEqual(0); expect(b.right).toBeLessThanOrEqual(boxes.width); }
}

async function whole(page: Page, tag: string) {
  const heard = await listen(page);
  const downloads: string[] = [];
  page.on("download", (d) => downloads.push(d.suggestedFilename()));
  const t0 = Date.now();
  await start(page);
  const at: string[] = [];
  for (let i = 0; i < RESULT.length; i++) {
    await expect(page.getByTestId("tour-step")).toHaveText(`${i + 1}/6`, { timeout: 120_000 });
    await expect(page.getByTestId("tour-text")).toHaveText(RESULT[i], { timeout: 300_000 });
    at.push(`${i + 1}: ${((Date.now() - t0) / 1000).toFixed(1)} s`);
    await clear(page);
    if (i === 2) {   // the fix is on the page, not only in the caption
      await expect(page.getByTestId("review-last")).toContainText(/Print orientation\s*warn\s*pass/);
      await expect(page.getByTestId("review-last")).toBeInViewport();
    }
    if (i === 3) {   // the Systems page, with its own card of the refusal, and nothing changed
      await expect(page).toHaveURL(/\/systems\?example=robot_chassis$/);
      await expect(page.getByTestId("sys-refused")).toContainText("overlap");
      await expect(page.getByTestId("sys-refused")).toBeInViewport();
      await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base");
    }
    if (i === 4) {   // the estimate is the page's own card: named an estimate while the fine check runs
      const stage = await page.getByTestId("ask-fea").getAttribute("data-stage");
      expect(["estimate", "answer"]).toContain(stage);
      await expect(page.getByTestId("ask-fea")).toBeInViewport();
    }
    await shot(page, `${tag}-step-${i + 1}`);
  }
  await expect(page.getByTestId("tour-text")).toContainText("That was the short demo: a phone stand built from one typed sentence, a change made by words, a check that caught a printing problem and the fix for it, a robot base that refused a change its checks fail", { timeout: 60_000 });
  await expect(page.getByTestId("tour-step")).toHaveText("Done");
  console.log(`short tour (${tag}): results at ${at.join(", ")}; closing card at ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  await clear(page);
  await shot(page, `${tag}-step-7-closing`);
  // nothing was downloaded by the demo itself; the button saves the file the export step checked
  expect(downloads).toEqual([]);
  await page.getByTestId("tour-download").click();
  await expect.poll(() => downloads.length).toBe(1);
  expect(downloads[0]).toMatch(/\.step$/i);
  // each step and each result was said once, and nothing twice in a row
  const said = await heard();
  for (let i = 0; i < RESULT.length; i++) {
    const body = new RegExp(RESULT[i].source.replace(/^\^/, `^Demo step ${i + 1} of 6\\. `));
    expect(said.filter((s) => body.test(s)), `result ${i + 1} is announced once`).toHaveLength(1);
  }
  expect(said.filter((s) => s.startsWith("Demo step 1 of 6.")).length).toBe(2);   // what it does, then what came of it
  expect(said[said.length - 1]).toMatch(/^Demo done\. That was the short demo/);
  // closing the card leaves the app as any visitor has it: nothing running for the demo
  await page.getByRole("button", { name: "Close" }).click();
  await expect(cap(page)).toHaveCount(0);
  await expect(page.getByTestId("tour-status")).toHaveText("");
  await expect(page.getByTestId("ask-fea")).not.toHaveAttribute("data-stage", "running");
  await expect(page.getByTestId("ask-fea")).not.toHaveAttribute("data-stage", "estimate");
}

test("the short tour, at 1440 by 900: six real steps, each said once, the caption over nothing", async ({ page }) => {
  test.setTimeout(900_000);
  await whole(page, "desktop");
});

test("the short tour, on a phone (375 by 812)", async ({ page }) => {
  test.setTimeout(900_000);
  await page.setViewportSize({ width: 375, height: 812 });
  await whole(page, "phone");
});

test("the start screen names both tours and how long each takes; the full tour is still there", async ({ page }) => {
  await page.goto("/parts");
  await expect(page.getByTestId("tour-short")).toHaveAttribute("title", /short tour: 6 steps, about a minute and a half when the server is free, longer when it is busy/);
  await expect(page.getByTestId("tour-full")).toHaveCount(0);      // one button on the start screen; the long tour waits under "How it works"
  await page.getByTestId("how-it-works").click();
  await expect(page.getByTestId("tour-full")).toHaveAttribute("title", /nine steps, with a belt drive and a generative redesign\. Allow five minutes or more\./);
  await page.getByTestId("tour-full").click();
  await expect(cap(page)).toHaveAttribute("data-kind", "full");
  await expect(page.getByTestId("tour-step")).toHaveText("1/9");
  await expect(cap(page)).toContainText("Plain language → validated parametric spec → OpenCascade B-rep");
  // the full tour has the same controls; Back is never offered in it
  await expect(page.getByTestId("tour-back")).toBeDisabled();
  await page.getByTestId("tour-skip").click();
  await expect(page.getByTestId("tour-step")).toHaveText("Done");
  await expect(page.getByTestId("tour-text")).toContainText("The demo was skipped to its end.");
  await cap(page).getByRole("button", { name: "Close" }).click();       // the tour's own Close: a fast build may have put the print card's beside it
  await expect(cap(page)).toHaveCount(0);
});

test("Skip to the end, by keyboard and with reduced motion: the closing card names only what was shown", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await start(page);
  // the keyboard is on the controls from the start: Pause has the focus, Next and Skip to the end follow it
  await expect(page.getByTestId("tour-pause")).toBeFocused();
  await expect(page.getByTestId("tour-text")).toHaveText(RESULT[0], { timeout: 120_000 });
  expect(await page.evaluate(() => document.querySelector('[data-testid="tour-caption"]')!.getAnimations({ subtree: true }).filter((a) => a.playState === "running").length)).toBe(0);
  await page.keyboard.press("Tab");
  await expect(page.getByTestId("tour-next")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByTestId("tour-skip")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("tour-step")).toHaveText("Done");
  await expect(page.getByTestId("tour-text")).toHaveText(/^The demo was skipped to its end\. It showed a phone stand built from one typed sentence\. Next:/);
  await expect(page.getByTestId("tour-new")).toBeFocused();   // the keyboard stays on the card
  // the phone stand is on screen and the app is usable: the closing card's New design gives the start screen
  await page.keyboard.press("Enter");
  await expect(cap(page)).toHaveCount(0);
  await expect(page.locator("[data-landing]")).toBeVisible();
});

test("Pause holds a step, Next goes on, Back shows a step again and says so", async ({ page }) => {
  test.setTimeout(300_000);
  await start(page);
  await expect(page.getByTestId("tour-text")).toHaveText(RESULT[0], { timeout: 120_000 });
  await page.getByTestId("tour-pause").click();
  await expect(cap(page)).toHaveAttribute("data-paused", "true");
  await expect(page.getByTestId("tour-paused")).toBeVisible();
  await expect(page.getByTestId("tour-back")).toBeDisabled();   // there is no step before the first
  await page.waitForTimeout(12_000);                            // longer than the step's reading time
  await expect(page.getByTestId("tour-step")).toHaveText("1/6");
  await expect(page.getByTestId("tour-text")).toHaveText(RESULT[0]);
  // Resume, by keyboard: the demo goes on by itself
  await page.getByTestId("tour-pause").focus();
  await page.keyboard.press("Space");
  await expect(cap(page)).toHaveAttribute("data-paused", "false");
  await expect(page.getByTestId("tour-step")).toHaveText("2/6", { timeout: 30_000 });
  await expect(page.getByTestId("tour-text")).toHaveText(RESULT[1], { timeout: 120_000 });
  await expect(page.getByText("Updated width 70 → 100 mm.").first()).toBeVisible();   // the edit really happened
  // Back: step 1 again, said to be shown again and when it was first shown; no request is sent for it
  const sent: string[] = [];
  page.on("request", (r) => { if (r.method() !== "GET" && r.url().includes("/api/")) sent.push(r.url()); });
  await page.getByTestId("tour-back").click();
  await expect(page.getByTestId("tour-step")).toHaveText("1/6");
  await expect(page.getByTestId("tour-text")).toHaveText(/^Shown again, not computed again \(first shown at \d.*\)\. One typed sentence became a real solid/);
  await expect(page.getByTestId("tour-status")).toHaveText(/^Demo step 1 of 6\. Shown again, not computed again/);   // heard as that, too
  await expect(cap(page)).toHaveAttribute("data-paused", "true");   // it waits there
  expect(sent).toEqual([]);
  // Next, by keyboard: on to step 2, also shown again, then step 3 is computed for the first time
  await page.getByTestId("tour-next").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("tour-step")).toHaveText("2/6");
  await expect(page.getByTestId("tour-text")).toHaveText(/^Shown again, not computed again .*Changed by words/);
  expect(sent).toEqual([]);
  await page.getByTestId("tour-next").click();
  await expect(page.getByTestId("tour-step")).toHaveText("3/6");
  await expect(page.getByTestId("tour-text")).not.toContainText("Shown again");
  await page.getByTestId("tour-stop").click();
  await expect(cap(page)).toHaveCount(0);
});

/** Steps 1 to 3 hurried with Next (each still really computed), and step 4 left with Next: to the strength step. */
async function toStrength(page: Page) {
  await start(page);
  for (let i = 0; i < 3; i++) {
    await expect(page.getByTestId("tour-step")).toHaveText(`${i + 1}/6`, { timeout: 120_000 });
    await expect(page.getByTestId("tour-text")).toHaveText(RESULT[i], { timeout: 180_000 });
    await page.getByTestId("tour-next").click();
  }
  await expect(page.getByTestId("tour-step")).toHaveText("4/6", { timeout: 60_000 });
  await expect(page).toHaveURL(/\/systems\?example=robot_chassis$/);
  await page.getByTestId("tour-next").click();   // the machine step is left before its answer; the demo says so and goes on
  await expect(page.getByTestId("tour-step")).toHaveText("5/6", { timeout: 60_000 });
  await expect(page).toHaveURL(/\/parts$/);
}

test("leaving midway: Stop during the strength check stops the check; the app is usable and nothing arrives later", async ({ page }) => {
  test.setTimeout(600_000);
  const dropped: string[] = [];
  page.on("requestfailed", (r) => { if (/\/api\/fea(\/estimate)?$/.test(r.url())) dropped.push(new URL(r.url()).pathname); });
  await toStrength(page);
  // the fine solve is out (and usually the estimate is already shown) when the visitor leaves
  await expect(page.getByTestId("tour-text")).toHaveText(RESULT[4], { timeout: 240_000 });
  const stage = await page.getByTestId("ask-fea").getAttribute("data-stage");
  await page.getByTestId("tour-stop").click();
  await expect(cap(page)).toHaveCount(0);
  await expect(page.getByTestId("tour-status")).toHaveText("");
  if (stage === "estimate") {
    // the question's card is gone, the panel waits for nothing, and the request was dropped by the browser
    await expect(page.getByTestId("ask-fea")).toHaveAttribute("data-stage", "none");
    await expect.poll(() => dropped).toContain("/api/fea");
    await expect(page.getByTestId("fea-results")).toHaveCount(0);
    // the conversation is on the Chat tab: read it there, go on with nothing pressed, and read it again
    await page.getByRole("tab", { name: "Chat" }).click();
    const talk = page.getByRole("log", { name: "Conversation" });
    await expect(talk).toBeAttached();   // hidden while it is empty
    const before = await talk.textContent();
    await page.waitForTimeout(8_000);
    expect(await talk.textContent()).toBe(before);
    await page.getByRole("tab", { name: "Strength", exact: true }).click();
    await expect(page.getByTestId("ask-fea")).toHaveAttribute("data-stage", "none");
    await expect(page.getByTestId("fea-results")).toHaveCount(0);
  }
  // usable: the visitor's own request is taken at once and answered
  await page.getByRole("tab", { name: "Chat" }).click();
  const box = page.getByLabel("Describe your part or change").first();
  await box.fill("Make it 6 mm thick");
  await expect(page.getByRole("button", { name: "Send" }).first()).toBeEnabled();
  await box.press("Enter");
  await expect(page.getByText("Updated Thickness 4.0 → 6.0 mm.").first()).toBeVisible({ timeout: 120_000 });
  await expect(cap(page)).toHaveCount(0);
});

test("leaving while the question is still being read: no check starts afterwards and nothing is answered", async ({ page }) => {
  test.setTimeout(600_000);
  const solves: string[] = [];
  page.on("request", (r) => { if (/\/api\/fea(\/estimate)?$/.test(r.url())) solves.push(r.url()); });
  let letGo = () => {}, asked = () => {};
  const held = new Promise<void>((done) => { letGo = done; }), out = new Promise<void>((done) => { asked = done; });
  await page.route("**/api/projects/*/chat", async (r) => {
    if (/Will it hold 5 kg/.test(r.request().postData() ?? "")) { asked(); await held; }
    await r.continue();
  });
  await toStrength(page);
  await out;                                    // the sentence is with the server: there is no strength card yet
  await page.getByTestId("tour-stop").click();
  await expect(cap(page)).toHaveCount(0);
  const answered = page.waitForResponse((r) => /\/chat$/.test(r.url()));
  letGo();
  await answered;
  await page.waitForTimeout(5_000);
  expect(solves).toEqual([]);
  await expect(page.getByText(/safety factor/i)).toHaveCount(0);
});

test("when the fine mesh does not finish, the caption says which mesh answered", async ({ page }) => {
  test.setTimeout(600_000);
  await page.route("**/api/fea", async (r) => {
    if (/"quality":"fine"/.test(r.request().postData() ?? "")) return r.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Busy (test)" }) });
    return r.continue();
  });
  await page.route("**/api/fea/estimate", (r) => r.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Busy (test)" }) }));
  await toStrength(page);
  await expect(page.getByTestId("tour-text")).toContainText("The fine check did not finish, so the normal mesh answered", { timeout: 240_000 });
});

test("a step that fails says so and the demo goes on", async ({ page }) => {
  test.setTimeout(600_000);
  await page.route("**/api/projects/*/fix", (r) => r.fulfill({ status: 504, contentType: "application/json", body: JSON.stringify({ detail: "Gateway timeout (test)" }) }));
  await start(page);
  for (let i = 0; i < 2; i++) {
    await expect(page.getByTestId("tour-text")).toHaveText(RESULT[i], { timeout: 180_000 });
    await page.getByTestId("tour-next").click();
  }
  await expect(page.getByTestId("tour-step")).toHaveText("3/6", { timeout: 60_000 });
  await expect(page.getByTestId("tour-text")).toHaveText("The fix: this step did not finish. The reason is shown on the page. The demo goes on.", { timeout: 180_000 });
  await expect(page.getByRole("alert").filter({ hasText: "Gateway timeout (test)" })).toBeVisible();
  await expect(page.getByTestId("tour-status")).toContainText("this step did not finish");
  // it goes on by itself, to the robot base
  await expect(page.getByTestId("tour-step")).toHaveText("4/6", { timeout: 60_000 });
  await expect(page).toHaveURL(/\/systems\?example=robot_chassis$/);
  // and the closing card does not claim the step that failed
  await page.getByTestId("tour-skip").click();
  await expect(page.getByTestId("tour-text")).toHaveText(/^The demo was skipped to its end\. It showed a phone stand built from one typed sentence and a change made by words\. Next:/);
  await page.getByRole("button", { name: "Close" }).click();
});

test("a slow server: each wait says what is being computed and counts the seconds; the results are the real ones", async ({ page }) => {
  test.setTimeout(600_000);
  // every request that changes or computes something is answered 4 s late
  await page.route("**/api/**", async (r) => {
    if (r.request().method() === "GET") return r.continue();
    await new Promise((f) => setTimeout(f, 4000));
    await r.continue().catch(() => undefined);
  });
  await start(page);
  const wait = page.getByTestId("tour-wait");
  await expect(wait).toContainText("Computing on the server now: the sentence is read into a parametric spec, and the CAD kernel builds and measures the solid.");
  await expect(page.getByTestId("tour-elapsed")).toHaveText(/^[3-9] s$/, { timeout: 20_000 });   // counted, second by second
  // Next while the request is out: it cannot be dropped, the caption says so, and the demo goes on when it is answered
  await page.getByTestId("tour-next").click();
  await expect(page.getByTestId("tour-next-queued")).toBeVisible();
  await expect(page.getByTestId("tour-step")).toHaveText("2/6", { timeout: 120_000 });
  await expect(wait).toContainText("the change is read, the spec edited and the solid rebuilt and measured");
  await expect(page.getByTestId("tour-text")).toHaveText(RESULT[1], { timeout: 120_000 });
  const took = Number(/measured again in ([\d.]+) s/.exec(await page.getByTestId("tour-text").textContent() ?? "")?.[1]);
  expect(took).toBeGreaterThanOrEqual(4);   // the time it says is the time it took, delay and all
  await expect(wait).toHaveCount(0);
  await page.getByTestId("tour-stop").click();
  await expect(cap(page)).toHaveCount(0);
});
