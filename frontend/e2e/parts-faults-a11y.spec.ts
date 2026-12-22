import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

// Accessibility and phone layout of the single-part pages: the findings of the audit of 2026-12-11.
// Tests are named by finding number. Real backend, no mocks, except where
// a sizing run's answer is given (a real search takes minutes).
test.setTimeout(240_000);
const SLOW = { timeout: 90_000 };
const PHONE = { width: 375, height: 812 };
const LONG = "W".repeat(180) + ".step";

/** A workspace of its own with these designs in it (made over the API), open on the start screen. */
async function workspace(page: Page, request: APIRequestContext, ...templates: string[]) {
  const id = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  const out: { id: string; name: string }[] = [];
  for (const template of templates) {
    const res = await request.post("/api/projects", { data: { template }, headers: { "X-Forge-Client": id }, timeout: 90_000 });
    expect(res.ok()).toBe(true);
    out.push((await res.json()).project);
  }
  await page.addInitScript((c) => localStorage.setItem("forge.client", c), id);
  return { id, projects: out };
}
const idle = (page: Page) => expect.poll(async () => (await page.locator("header").getByRole("status").allTextContents()).join(""), SLOW).toBe("");
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });
const panel = (page: Page) => page.getByRole("tabpanel");
/** Opens a design from the sidebar (on a wide window: the phone menu is tested in parts-faults 15). */
async function openProject(page: Page, name: string) {
  await page.locator("aside button[data-closes-drawer]").filter({ hasText: name }).first().click();
  await expect(page.getByLabel("Design name")).toHaveValue(name, SLOW);
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
  await idle(page);
}
const share = async (request: APIRequestContext, id: string, pid: string) =>
  `/s/${(await (await request.post(`/api/projects/${pid}/share`, { data: {}, headers: { "X-Forge-Client": id } })).json()).token}`;

/** How far from its centre a touch still lands on the control, as a width and a height (a larger
 *  touch area drawn by ::before counts; a neighbour on top of it does not). Sampled at the middle of
 *  each pixel, so a control 44 px wide measures 44. */
const reach = (el: ReturnType<Page["locator"]>) => el.evaluate((e) => {
  e.scrollIntoView({ block: "center" });
  const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const go = (dx: number, dy: number) => { let n = 0; while (n < 60 && e.contains(document.elementFromPoint(x + dx * (n + 0.5), y + dy * (n + 0.5)))) n++; return n; };
  return [go(1, 0) + go(-1, 0), go(0, 1) + go(0, -1)];
});
/** Nothing in the page scrolls sideways (text fields scroll their own text; the row of suggested
 *  requests is one scrolling row on a phone on purpose). */
const noSideScroll = (page: Page) => page.evaluate(() =>
  [...document.querySelectorAll("*")].filter((e) => e.scrollWidth > e.clientWidth + 1 && !["visible", "hidden", "clip"].includes(getComputedStyle(e).overflowX)
    && !["INPUT", "TEXTAREA"].includes(e.tagName) && !e.matches('[data-testid="suggestions"]'))
    .map((e) => `${e.tagName}.${e.className}`.slice(0, 120)));

// ---------------------------------------------------------------- 1
test("1: a STEP file with a long unbroken name keeps its result on a phone screen, Dismiss included", async ({ page }) => {
  const exported = await page.request.post("/api/export/step?component=Motor", { data: { spec: { template: "motor_mount" } } });
  expect(exported.ok()).toBe(true);
  await page.setViewportSize(PHONE);
  await page.goto("/parts");
  await page.getByTestId("step-file").setInputFiles({ name: LONG, mimeType: "model/step", buffer: await exported.body() });
  const result = page.getByTestId("step-result");
  await expect(result).toContainText("Found 4 round holes", SLOW);
  const dismiss = result.getByRole("button", { name: "Dismiss the import" });
  const box = (await dismiss.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(PHONE.width);
  expect(await result.evaluate((e) => e.getBoundingClientRect().right)).toBeLessThanOrEqual(PHONE.width);
  expect(await noSideScroll(page)).toEqual([]);
  await dismiss.click();
  await expect(result).toHaveCount(0);
});

// ---------------------------------------------------------------- 2
test("2: on a phone the common controls take a touch over 44 px (header buttons at least 44 high)", async ({ page, request, browser, baseURL }) => {
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await page.setViewportSize(PHONE);
  await tab(page, "Chat").click();
  await page.getByPlaceholder(/Describe a change/).fill("x");   // Send is enabled
  const seen: Record<string, number[]> = {};
  seen.send = await reach(page.getByRole("button", { name: "Send" }));
  const voice = page.getByTestId("voice-button");
  if (await voice.count()) seen.voice = await reach(voice);
  for (const t of ["Chat", "Sizes", "Strength"]) seen[`tab ${t}`] = await reach(tab(page, t));
  await page.getByTestId("share-button").click();
  await expect(page.getByTestId("share-link")).toHaveValue(/\/s\//);
  seen.copy = await reach(page.getByRole("button", { name: "Copy link" }));
  await page.keyboard.press("Escape");
  for (const [k, [w, h]] of Object.entries(seen)) { expect(w, k).toBeGreaterThanOrEqual(44); expect(h, k).toBeGreaterThanOrEqual(44); }
  // the header row has no room for 44 px widths at 375 px: 44 high, and no narrower than drawn
  const head: Record<string, number[]> = {};
  for (const n of ["Open menu", "Undo (⌘Z)", "Redo (⌘⇧Z)", "Share design"]) head[n] = await reach(page.getByRole("button", { name: n }));
  for (const [k, [w, h]] of Object.entries(head)) { expect(w, k).toBeGreaterThanOrEqual(28); expect(h, k).toBeGreaterThanOrEqual(44); }

  const url = await share(request, id, a.id);
  const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
  const phone = await browser.newContext({ baseURL, userAgent: IPHONE, viewport: PHONE });
  const p = await phone.newPage();
  await p.goto(url);
  await expect(p.getByTestId("share-step")).toBeEnabled(SLOW);
  const shared: Record<string, number[]> = {};
  for (const t of ["share-step", "share-stl", "share-copy", "share-ar"]) shared[t] = await reach(p.getByTestId(t));
  await phone.close();
  for (const [k, [w, h]] of Object.entries(shared)) { expect(w, k).toBeGreaterThanOrEqual(44); expect(h, k).toBeGreaterThanOrEqual(44); }
});

test("2b: with both Undo and Redo enabled, a click 1 px inside Undo's right edge undoes", async ({ page, request }) => {
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  const H = { "X-Forge-Client": id };
  const spec = (await (await request.get(`/api/projects/${a.id}`, { headers: H })).json()).versions[0].spec;
  for (const t of [3, 3.5]) {
    const res = await request.post(`/api/projects/${a.id}/versions`, { headers: H, timeout: 90_000,
      data: { spec: { ...spec, params: { ...spec.params, thickness: t } }, message: `thickness ${t}` } });
    expect(res.ok()).toBe(true);
  }
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await page.setViewportSize(PHONE);
  const undo = page.getByRole("button", { name: "Undo (⌘Z)" }), redo = page.getByRole("button", { name: "Redo (⌘⇧Z)" });
  await undo.click();   // head is now the middle version: both are enabled
  await idle(page);
  await expect(undo).toBeEnabled();
  await expect(redo).toBeEnabled();
  const u = (await undo.boundingBox())!, r = (await redo.boundingBox())!;
  expect(u.x + u.width).toBeLessThanOrEqual(r.x);   // the drawn faces do not overlap
  await page.mouse.click(u.x + u.width - 1, u.y + u.height / 2);
  await idle(page);
  await expect(undo).toBeDisabled();   // it went back to the first version; Redo would have left Undo enabled
  await expect(redo).toBeEnabled();
});

// ---------------------------------------------------------------- 3
test("3: a long unbroken word in the chat wraps inside its bubble on a phone", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await page.setViewportSize(PHONE);
  await tab(page, "Chat").click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill(`Please look at ${LONG}`);
  await box.press("Enter");
  const bubble = page.getByRole("log", { name: "Conversation" }).getByText(LONG);
  await expect(bubble).toBeVisible();
  await idle(page);
  expect(await bubble.evaluate((e) => e.getBoundingClientRect().right)).toBeLessThanOrEqual(PHONE.width);
  expect(await noSideScroll(page)).toEqual([]);
});

// ---------------------------------------------------------------- 4
test("4: starting a face pick by keyboard keeps the focus on the button pressed", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Strength").click();
  const fixed = page.getByTestId("fea-pick-fixture");
  await fixed.focus();
  await page.keyboard.press("Enter");
  await expect(fixed).toHaveAttribute("aria-pressed", "true");
  await expect(fixed).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByTestId("fea-pick-load")).toBeFocused();
  await page.keyboard.press("Enter");   // switching to another pick keeps the focus too
  await expect(page.getByTestId("fea-pick-load")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("fea-pick-load")).toBeFocused();
});

// ---------------------------------------------------------------- 5
test("5: the share popover is named, takes the focus, closes with Escape or Close, and says the link was copied", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await page.setViewportSize(PHONE);
  const trigger = page.getByRole("button", { name: "Share design" });
  await trigger.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Share link" });
  await expect(page.getByTestId("share-link")).toHaveValue(/\/s\//);
  await expect(page.getByTestId("share-link")).toBeFocused();
  await expect(page.getByTestId("share-copied")).toHaveText("Link copied");
  await expect(page.getByTestId("share-copied")).toHaveAttribute("aria-live", "polite");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await expect(page.getByTestId("share-copied")).toHaveText("");

  await trigger.press("Enter");
  await expect(page.getByTestId("share-link")).toBeFocused();
  await page.evaluate(() => navigator.clipboard.writeText(""));
  // every manual copy is a fresh announcement: the live region is emptied and filled again after the click
  await page.getByTestId("share-copied").evaluate((el) => {
    const seen: string[] = [];
    (window as unknown as { __copied: string[] }).__copied = seen;
    new MutationObserver(() => seen.push(el.textContent ?? "")).observe(el, { childList: true, characterData: true, subtree: true });
  });
  await dialog.getByRole("button", { name: "Copy link" }).click();
  await expect(page.getByTestId("share-copied")).toHaveText("Link copied");
  // Read until both changes are in: the line above can still see the text of the first copy, before it is emptied.
  await expect.poll(async () => {
    const seen = await page.evaluate(() => (window as unknown as { __copied: string[] }).__copied);
    return seen.indexOf("") >= 0 && seen.slice(seen.indexOf("")).includes("Link copied");
  }).toBe(true);
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(/\/s\//);
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();

  // Escape also closes it after the focus has left it (here: Tab to the Export button)
  await trigger.press("Enter");
  await expect(page.getByTestId("share-link")).toBeFocused();
  await page.getByRole("button", { name: "Export" }).focus();
  await expect(dialog).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();

  // Stop sharing removes the button that has the focus: the focus goes back to the Share button
  await trigger.press("Enter");
  await page.getByTestId("share-stop").click();
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

// ---------------------------------------------------------------- 6
test("6a: a mesh-convergence check says when it starts, each mesh done, and its verdict", async ({ page, request }) => {
  test.setTimeout(480_000);   // three analyses, the fine one slow on a busy machine
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Strength").click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByRole("button", { name: "Run analysis" }).click();
  await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 180_000 });
  const conv = page.getByTestId("fea-convergence");
  const status = conv.getByRole("status");
  await expect(status).toHaveCount(1);       // mounted before the check starts, so that a change is read out
  await expect(status).toHaveText("");
  await status.evaluate((el) => {   // every text the region shows, in order, from here on
    const seen: string[] = [el.textContent ?? ""];
    (window as unknown as { __conv: string[] }).__conv = seen;
    new MutationObserver(() => { const t = el.textContent ?? ""; if (seen[seen.length - 1] !== t) seen.push(t); })
      .observe(el, { childList: true, characterData: true, subtree: true });
  });
  await conv.getByRole("button", { name: "Check" }).click();
  await expect(status).toHaveText(/^Mesh convergence: (converged|nearly converged|not converged)\. /, { timeout: 300_000 });
  const seen = await page.evaluate(() => (window as unknown as { __conv: string[] }).__conv);
  const progress = seen.filter((t) => t.startsWith("Checking"));
  // the start, and each mesh finished before the last (the last row may arrive together with the verdict)
  expect(progress.slice(0, 3)).toEqual(["Checking mesh convergence: 0 of 3 meshes done", "Checking mesh convergence: 1 of 3 meshes done", "Checking mesh convergence: 2 of 3 meshes done"]);
  for (const t of seen) expect(t, "no running clock in any message").not.toMatch(/\d s\b/);
});

test("6b: a download on the shared page says when it has started", async ({ page, request }) => {
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  await page.goto(await share(request, id, a.id));
  await expect(page.getByTestId("share-step")).toBeEnabled(SLOW);
  const status = page.getByTestId("share-status");
  await expect(status).toHaveAttribute("aria-live", "polite");
  await expect(status).toHaveText("");
  await Promise.all([page.waitForEvent("download", SLOW), page.getByTestId("share-step").click()]);
  await expect(status).toHaveText("The STEP file is downloading.");
});

// ---------------------------------------------------------------- 7
test("7: each sizing trial says in words whether it meets the limits, and the outcome is read out", async ({ page, request }) => {
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  const spec = (await (await request.get(`/api/projects/${a.id}`, { headers: { "X-Forge-Client": id } })).json()).versions[0].spec;
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Strength").click();
  // the shape of a real search's answer: the 2.5 mm trial is strong enough but bends too far (ok: false)
  const run = { value: 3, sf: 2.5, mass_g: 9, max_disp_mm: 0.2, valid: true, quality: "fine", ok: true };
  const stiff = { ...run, value: 2.5, sf: 2.1, mass_g: 7.5, max_disp_mm: 1.4, quality: "coarse", ok: false };
  const result = { label: "Thickness", param: "thickness", unit: "mm", from: 4, to: 3, target_sf: 2, size_mm: 60, mass_change_pct: -20, setup: "Test.",
                   note: "Test note.", load_n: 50, start: { ...run, value: 4, mass_g: 11 }, final: { ...run, load_is: "it yields", load_factor: 2.5 },
                   evaluations: [stiff, run], spec: { ...spec, params: { ...spec.params, thickness: 3 } } };
  // the write answers with version 2, but by then another client's write has made 3 the head: the
  // announcement names the version this write made
  await page.route(/\/api\/projects\/[^/]+\/versions$/, async (r) => {
    const res = await r.fetch();
    const body = await res.json();
    body.project.versions.push({ ...body.version, id: "other-client-v3", number: body.version.number + 1 });
    body.project.head_version_id = "other-client-v3";
    await r.fulfill({ response: res, json: body });
  });
  await page.route(/\/api\/optimize\/stream$/, (r) => r.fulfill({ contentType: "application/x-ndjson", body: JSON.stringify({ type: "result", data: result }) + "\n" }));
  await panel(page).getByLabel("Max defl. (mm)").fill("1");
  await page.getByRole("button", { name: "Optimise" }).click();
  const card = page.getByTestId("opt-result");
  await expect(card).toBeVisible(SLOW);
  await expect(card.locator("tr").filter({ hasText: "2.5 mm" })).toContainText("misses limits");
  await expect(card.locator("tr").filter({ hasText: "3 mm" })).toContainText("meets limits");
  await expect(card.getByTestId("opt-chart").locator("title").first()).toContainText("misses limits");
  await expect(page.getByTestId("opt-status")).toHaveText(/^Sizing finished: thickness 4 → 3 mm, saved as version 2\.$/, SLOW);
});

// ---------------------------------------------------------------- 8
test("8: the self-weight multiplier is named in words and described", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Strength").click();
  await page.getByTestId("fea-gravity").check();
  const field = panel(page).getByRole("spinbutton", { name: "Self-weight multiplier (g)" });
  await expect(field).toBeVisible();
  await expect(field).toHaveAccessibleDescription(/own weight as a body force/);
});

// ---------------------------------------------------------------- 9
test("9: each drawing view is an image named by its label, the overall size in its description", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Print").click();
  const front = panel(page).getByRole("img", { name: /^Front/ });
  await expect(front).toBeVisible(SLOW);
  await expect(front).toHaveAccessibleDescription(/^Overall width [\d.]+ mm, height [\d.]+ mm\.$/);
  await expect(panel(page).getByRole("img", { name: /^Iso/ })).toBeVisible();
});

// ---------------------------------------------------------------- judge pass of 2026-12-13, second part, finding 9
test("judge 9a: removing a saved component asks first, and No keeps it", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await page.getByRole("button", { name: "Save part" }).click();
  const side = page.locator("aside").first();
  const remove = side.getByRole("button", { name: "Remove L-Bracket" });
  await expect(remove).toHaveCount(1, SLOW);
  const saved = side.getByRole("button", { name: /^L-Bracket PETG/ });   // Remove takes a click once its row is under the pointer
  const asked: string[] = [];
  page.once("dialog", (d) => { asked.push(d.message()); void d.dismiss(); });
  await saved.hover();
  await remove.click();
  expect(asked).toEqual(["Remove “L-Bracket” from Saved parts? Your projects stay as they are."]);
  await page.waitForTimeout(1500);   // a removal would have been sent and the list read again by now
  await expect(remove).toHaveCount(1);
  page.once("dialog", (d) => { asked.push(d.message()); void d.accept(); });
  await saved.hover();
  await remove.click();
  await expect(remove).toHaveCount(0, SLOW);
  await expect(side).toContainText("Save a design with “Save part”");
  expect(asked).toHaveLength(2);
});

test("judge 9b: at 390 px a 33-character design name is whole, on the design and on its shared page", async ({ page, request }) => {
  const NAME = "Round flange or disc from a sketch", WIDE = { width: 390, height: 844 };
  const whole = (el: ReturnType<Page["locator"]>) => el.evaluate((e) => e.scrollWidth <= e.clientWidth);
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  const name = page.getByLabel("Design name");
  await name.fill(NAME);
  await name.press("Enter");
  await idle(page);
  await page.setViewportSize(WIDE);
  await expect(name).toHaveValue(NAME);
  await expect(name).toBeVisible();
  expect(await whole(name), "the name in the design's header").toBe(true);
  // the row of buttons keeps its 44 px of touch height and nothing leaves the screen
  for (const n of ["Open menu", "Undo (⌘Z)", "Redo (⌘⇧Z)", "Share design"]) {
    const [w, h] = await reach(page.getByRole("button", { name: n }));
    expect(w, n).toBeGreaterThanOrEqual(28);
    expect(h, n).toBeGreaterThanOrEqual(44);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(WIDE.width);
  expect(await noSideScroll(page)).toEqual([]);

  await page.goto(await share(request, id, a.id));
  const shared = page.getByTestId("share-name");
  await expect(shared).toHaveText(NAME, SLOW);
  expect(await whole(shared), "the name on the shared page").toBe(true);
  for (const t of ["share-step", "share-stl", "share-copy"]) {
    const b = (await page.getByTestId(t).boundingBox())!;
    expect(b.x + b.width, t).toBeLessThanOrEqual(WIDE.width);
    const [w, h] = await reach(page.getByTestId(t));
    expect(w, t).toBeGreaterThanOrEqual(44);
    expect(h, t).toBeGreaterThanOrEqual(44);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(WIDE.width);
});
