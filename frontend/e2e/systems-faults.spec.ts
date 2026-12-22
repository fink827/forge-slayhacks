import { expect, test, type Page, type Route } from "@playwright/test";
import { pickPart } from "./helpers";

// FORGE Systems when answers come late, get lost or say no, and the smaller findings of the
// independent frontend audit (2026-12-08). Real
// backend. A test that needs a late or lost answer holds or drops the real one on its way back;
// the few that need an answer the examples never give say so and edit or write it here.
test.setTimeout(240_000);

const open = async (page: Page, example?: "gear_reduction" | "gripper") => {
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 60_000 });
  if (example) await pick(page, example);
};
const NAME = { gear_reduction: "Single-stage gear reduction", gripper: "Two-finger gripper" };
const pick = async (page: Page, example: "gear_reduction" | "gripper") => {
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId(`sys-open-example-${example}`).click();
  await expect(page.getByTestId("sys-name")).toHaveText(NAME[example], { timeout: 90_000 });
};
const save = async (page: Page) => {
  await page.getByTestId("sys-save").click();
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 1", { timeout: 60_000 });
};
const type = async (page: Page, id: string, v: string) => { await page.locator(id).fill(v); await page.locator(id).press("Enter"); };
const idle = (page: Page) => expect(page.getByTestId("sys-busy")).toHaveCount(0, { timeout: 60_000 });
const size = (page: Page) => page.getByTestId("sys-summary");

/** Holds the next matching request: `seen` once it is made (and, with `answered`, once the server has
 *  answered it), then nothing reaches the page until `release`. */
async function hold(page: Page, url: RegExp, method: string, answered = true) {
  let release = () => {}, seen = () => {};
  const gate = new Promise<void>((r) => { release = r; }), arrived = new Promise<void>((r) => { seen = r; });
  let used = false;
  await page.route(url, async (route: Route) => {
    if (used || route.request().method() !== method) return route.fallback();
    used = true;
    const res = answered ? await route.fetch() : null;
    seen();
    await gate;
    await (res ? route.fulfill({ response: res }) : route.continue()).catch(() => undefined);   // the page may have cancelled it
  });
  return { seen: arrived, release };
}

// ---------------------------------------------------------------- 1: late answers
test("1a: a share answer that arrives after another system was opened does not touch it", async ({ page }) => {
  await open(page);
  await save(page);
  const robot = new URL(page.url()).searchParams.get("id");
  const held = await hold(page, /\/saved\/\w+\/share$/, "POST");
  await page.getByTestId("sys-share").click();
  await held.seen;
  await pick(page, "gear_reduction");
  held.release();
  await page.waitForTimeout(500);
  await expect(page.getByTestId("sys-saved")).toHaveCount(0);
  await expect(page.getByTestId("sys-link")).toHaveCount(0);
  // the next edit of the gears is not stored in the robot's record
  await pickPart(page, "gear");
  const [req] = await Promise.all([page.waitForRequest(/\/api\/systems\/change$/), type(page, "#sys-teeth", "44")]);
  expect(req.postDataJSON().system_id).toBeUndefined();
  await idle(page);
  await page.goto(`/systems?id=${robot}`);
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", { timeout: 60_000 });
});

test("1b: opening another system while an edit is on its way ends on the other system", async ({ page }) => {
  await open(page);
  await save(page);
  await pickPart(page, "deck");
  const held = await hold(page, /\/api\/systems\/change$/, "POST");
  await type(page, "#sys-length", "180");
  await held.seen;
  await page.getByTestId("sys-new-button").click();
  const early = page.waitForRequest(/\/api\/systems\/build$/, { timeout: 5_000 }).then(() => true, () => false);
  await page.getByTestId("sys-open-example-gear_reduction").click();
  // a page that opens it beside the edit must have it on screen before the edit's answer arrives
  if (await early) await expect(page.getByTestId("sys-name")).toHaveText(NAME.gear_reduction, { timeout: 90_000 });
  held.release();
  await page.waitForTimeout(500);
  await idle(page);
  await expect(page.getByTestId("sys-name")).toHaveText(NAME.gear_reduction);
  await expect(page.getByTestId("sys-saved")).toHaveCount(0);
  await expect(page).toHaveURL(/\/systems$/);
});

// ---------------------------------------------------------------- 2: formulas
test("2: a feature that follows another part still follows it after a save, a reopen and an edit", async ({ page }) => {
  await open(page, "gear_reduction");
  await save(page);
  await page.reload();
  await expect(page.getByTestId("sys-name")).toHaveText(NAME.gear_reduction, { timeout: 60_000 });
  await pickPart(page, "pinion");
  await type(page, "#sys-face_width", "11");
  // the shaft's flat starts at the gear and the sleeve ends at it: as frozen numbers they overlapped and this was refused
  await expect(page.getByTestId("sys-change")).toContainText("Change applied; no check fails", { timeout: 60_000 });
  await expect(page.getByTestId("sys-also-changed")).toContainText("shaft.feature 1.depth: 34 → 34.5");
});

// ---------------------------------------------------------------- 3: undo
test("3a: an undo the server did not store is not shown as done, and can be tried again", async ({ page }) => {
  await open(page);
  await save(page);
  await pickPart(page, "deck");
  await type(page, "#sys-length", "180");
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 2", { timeout: 60_000 });
  let drop = true;
  await page.route(/\/api\/systems\/saved\/\w+$/, (r) => (drop && r.request().method() === "PUT" ? r.abort() : r.fallback()));
  await page.getByTestId("sys-undo").click();
  await expect(page.getByTestId("sys-change")).toContainText("Undo not saved; the saved machine is still version 2", { timeout: 60_000 });
  await expect(size(page)).toContainText("180 × 160 × 90 mm");
  drop = false;
  await page.getByTestId("sys-undo").click();
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 3", { timeout: 60_000 });
  await expect(size(page)).toContainText("170 × 160 × 90 mm");
  await page.reload();
  await expect(size(page)).toContainText("170 × 160 × 90 mm", { timeout: 60_000 });
});

test("3b: a slow undo cannot overwrite a later edit: nothing can be edited until it is stored", async ({ page }) => {
  await open(page);
  await save(page);
  await pickPart(page, "deck");
  await type(page, "#sys-length", "180");
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 2", { timeout: 60_000 });
  const held = await hold(page, /\/api\/systems\/saved\/\w+$/, "PUT", false);
  await page.getByTestId("sys-undo").click();
  await held.seen;
  await expect(page.locator("#sys-length")).toBeDisabled();
  await expect(size(page)).toContainText("180 × 160 × 90 mm");
  held.release();
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 3", { timeout: 60_000 });
  await type(page, "#sys-length", "190");
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 4", { timeout: 60_000 });
  await page.reload();
  await expect(size(page)).toContainText("190 × 160 × 90 mm", { timeout: 60_000 });
});

// ---------------------------------------------------------------- 4, 13, 16: files
test("4: a file that arrives late says what it was made from, and is not built again from another system", async ({ page }) => {
  await open(page);
  const held = await hold(page, /\/export\/package\/zip$/, "POST");
  await page.getByTestId("sys-export-package").click();
  await held.seen;
  await pick(page, "gripper");
  const [dl] = await Promise.all([page.waitForEvent("download"), held.release()]);
  expect(dl.suggestedFilename()).toBe("two_wheel_robot_base_build_package.zip");
  const card = page.getByTestId("sys-file");
  await expect(card).toContainText("Two-wheel robot base");
  await expect(card).toContainText("not from the one on screen now");
  await expect(page.getByTestId("sys-package-strength")).toHaveCount(0);
});

test("4, 16: a part's file names the part; its texts say what was checked; no export starts during a rebuild", async ({ page }) => {
  await open(page);
  await pickPart(page, "deck");
  await expect(page.getByTestId("sys-part-panel")).toContainText("in the part's own coordinates");
  const held = await hold(page, /\/export\/part\/stl/, "POST");
  await page.getByTestId("sys-part-stl").click();
  await held.seen;
  await pickPart(page, "wheel_l");
  await Promise.all([page.waitForEvent("download"), held.release()]);
  await expect(page.getByTestId("sys-file")).toContainText("Deck, Two-wheel robot base");
  await expect(page.getByTestId("sys-file")).toContainText(/it is watertight, and its volume is within 0\.\d\d % of the model's/);
  const change = await hold(page, /\/api\/systems\/change$/, "POST");
  await type(page, "#sys-diameter", "100");
  await change.seen;
  await expect(page.getByTestId("sys-export-package")).toBeDisabled();
  await expect(page.getByTestId("sys-export-assembly")).toBeDisabled();
  change.release();
  await expect(page.getByTestId("sys-export-package")).toBeEnabled();
});

test("13: a failed export says why in the server's words, and one under way can be cancelled", async ({ page }) => {
  await open(page);
  const url = /\/export\/package\/zip$/, card = page.getByTestId("sys-file"), go = page.getByTestId("sys-export-package");
  await page.route(url, (r) => r.abort(), { times: 1 });
  await go.click();
  await expect(card).toContainText("Cannot reach the FORGE server.");
  await page.route(url, (r) => r.fulfill({ status: 422, json: { detail: "Strength checks go into the build package only." } }), { times: 1 });
  await go.click();
  await expect(card).toContainText("Strength checks go into the build package only.");
  const held = await hold(page, url, "POST", false);
  await go.click();
  await held.seen;
  await page.getByTestId("sys-exporting").getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByTestId("sys-exporting")).toHaveCount(0);
  await expect(card).toHaveCount(0);
  await expect(go).toBeEnabled();
  held.release();
});

// ---------------------------------------------------------------- 5: delete
test("5: deleting the open system leaves it on screen as not saved, and it can be saved again", async ({ page }) => {
  await open(page);
  await save(page);
  await page.getByTestId("sys-new-button").click();
  const dlg = page.getByTestId("sys-new");
  await dlg.getByRole("button", { name: "Delete Two-wheel robot base" }).click();
  await expect(dlg).not.toContainText("saved · version");
  await dlg.getByRole("button", { name: "Close" }).click();
  await expect(page.getByTestId("sys-saved")).toHaveCount(0);
  await expect(page).toHaveURL(/\/systems$/);
  await pickPart(page, "wheel_l");
  await type(page, "#sys-diameter", "100");
  await expect(page.getByTestId("sys-change")).toContainText("Change applied", { timeout: 60_000 });
  await save(page);
  // deleted from another tab: the edit says so and the page can save again
  const id = new URL(page.url()).searchParams.get("id");
  await page.evaluate((i) => fetch(`/api/systems/saved/${i}`, { method: "DELETE", headers: { "X-Forge-Client": localStorage.getItem("forge.client") ?? "" } }), id);
  await type(page, "#sys-diameter", "90");
  await expect(page.getByTestId("sys-change")).toContainText("no longer saved on the server", { timeout: 60_000 });
  await expect(page.getByTestId("sys-save")).toBeEnabled();
});

// ---------------------------------------------------------------- 6: a lost answer is not a refusal
test("6a: a change that was stored but whose answer got lost is shown as stored, not as refused", async ({ page }) => {
  await open(page);
  await save(page);
  await pickPart(page, "deck");
  await page.route(/\/api\/systems\/change$/, async (r) => { await r.fetch(); await r.abort(); }, { times: 1 });
  await type(page, "#sys-length", "180");
  const card = page.getByTestId("sys-change");
  await expect(card).toBeVisible({ timeout: 60_000 });
  await idle(page);
  await expect(card).not.toContainText("refused");
  await expect(card).toContainText("the saved machine is now version 2");
  await expect(size(page)).toContainText("180 × 160 × 90 mm");
  await page.getByTestId("sys-undo").click();
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 3", { timeout: 60_000 });
  await expect(size(page)).toContainText("170 × 160 × 90 mm");
});

test("6b: while the saved system cannot be looked up, the page says so and edits nothing", async ({ page }) => {
  await open(page);
  await save(page);
  await pickPart(page, "deck");
  let offline = true;
  await page.route(/\/api\/systems\/(change$|saved\/)/, async (r) => {
    if (!offline) return r.fallback();
    if (r.request().url().endsWith("/change")) await r.fetch();
    await r.abort();
  });
  await type(page, "#sys-length", "180");
  const card = page.getByTestId("sys-change");
  await expect(card).toContainText("Change could not be confirmed: it may or may not be saved", { timeout: 60_000 });
  await expect(page.locator("#sys-length")).toBeDisabled();
  offline = false;
  await page.getByTestId("sys-recheck").click();
  await expect(card).toContainText("the saved machine is now version 2", { timeout: 60_000 });
  await expect(page.locator("#sys-length")).toHaveValue("180");
  await expect(page.locator("#sys-length")).toBeEnabled();
});

test("6c: a failed save, share or open is called that", async ({ page }) => {
  await open(page);
  const card = page.getByTestId("sys-change");
  await page.route(/\/api\/systems\/saved$/, (r) => r.fulfill({ status: 429, json: { detail: "Workspace limit of 200 systems reached" } }), { times: 1 });
  await page.getByTestId("sys-save").click();
  await expect(card).toContainText("Not saved");
  await expect(card).toContainText("Workspace limit of 200 systems reached");
  await expect(card).not.toContainText("refused");
  // a 5xx in FORGE's own words is an answer; one without is not
  await page.route(/\/api\/systems\/saved$/, (r) => r.fulfill({ status: 507, json: { error: "The server is full, so nothing was saved.", errors: [] } }), { times: 1 });
  await page.getByTestId("sys-save").click();
  await expect(card).toContainText("Not savedThe server is full");
  await page.route(/\/api\/systems\/saved$/, (r) => r.fulfill({ status: 500, body: "Internal Server Error" }), { times: 1 });
  await page.getByTestId("sys-save").click();
  await expect(card).toContainText("Saving could not be confirmed");
  await save(page);
  await page.route(/\/share$/, (r) => r.abort(), { times: 1 });
  await page.getByTestId("sys-share").click();
  await expect(card).toContainText("Could not make the share link");
  await page.getByTestId("sys-new-button").click();
  await expect(page.getByTestId("sys-open-example-gripper")).toBeVisible();
  await page.route(/\/api\/systems\/build$/, (r) => r.abort(), { times: 1 });
  await page.getByTestId("sys-open-example-gripper").click();
  await expect(card).toContainText("Could not open that machine; this one is unchanged");
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 1");
});

test("6d: a change or undo from an old version is not stored; the page says so and shows the newest", async ({ page }) => {
  await open(page);
  await save(page);
  const other = await page.context().newPage();   // the same browser, so the same saved systems
  await other.goto(page.url());
  await expect(other.getByTestId("sys-saved")).toHaveText("saved · version 1", { timeout: 60_000 });
  const edit = async (p: Page, v: string, version: number) => {
    await pickPart(p, "deck");
    await type(p, "#sys-length", v);
    await expect(p.getByTestId("sys-saved")).toHaveText(`saved · version ${version}`, { timeout: 60_000 });
  };
  await edit(other, "180", 2);
  // the newer version cannot be loaded at first: nothing can be edited until it is
  let offline = true;
  await page.route(/\/api\/systems\/saved\/\w+$/, (r) => (offline ? r.abort() : r.fallback()));
  await pickPart(page, "deck");
  await type(page, "#sys-length", "190");
  const card = page.getByTestId("sys-change");
  await expect(card).toContainText("Change not saved, and the newer version of this machine could not be loaded", { timeout: 60_000 });
  await expect(page.locator("#sys-length")).toBeDisabled();
  offline = false;
  await page.getByTestId("sys-recheck").click();
  await expect(card).toContainText("Change not saved: this machine was changed somewhere else. Version 2, the newest, is now shown", { timeout: 60_000 });
  await expect(size(page)).toContainText("180 × 160 × 90 mm");
  await edit(page, "190", 3);
  // the other tab's undo would have put back 170 over this 190
  await other.getByTestId("sys-undo").click();
  await expect(other.getByTestId("sys-change")).toContainText("Undo not saved: this machine was changed somewhere else. Version 3", { timeout: 60_000 });
  await expect(size(other)).toContainText("190 × 160 × 90 mm");
  await expect(other.getByTestId("sys-undo")).toBeDisabled();
});

test("6e: a change that never arrived is not called saved because another tab saved one", async ({ page }) => {
  await open(page);
  await save(page);
  const other = await page.context().newPage();
  await other.goto(page.url());
  await expect(other.getByTestId("sys-saved")).toHaveText("saved · version 1", { timeout: 60_000 });
  await pickPart(page, "deck");
  await page.route(/\/api\/systems\/change$/, async (r) => {   // lost on its way there, while the other tab stores version 2
    await pickPart(other, "deck");
    await type(other, "#sys-length", "180");
    await expect(other.getByTestId("sys-saved")).toHaveText("saved · version 2", { timeout: 60_000 });
    await r.abort();
  }, { times: 1 });
  await type(page, "#sys-length", "190");
  await expect(page.getByTestId("sys-change")).toContainText("Change not saved: this machine was changed somewhere else. Version 2", { timeout: 90_000 });
  await expect(size(page)).toContainText("180 × 160 × 90 mm");
  await expect(page.getByTestId("sys-undo")).toBeDisabled();
});

// ---------------------------------------------------------------- 7: strength
test("7: a strength check goes on while other tabs and parts are looked at, and is not started twice", async ({ page }) => {
  await open(page);
  let runs = 0;
  page.on("request", (r) => { if (r.url().endsWith("/api/systems/strength")) runs++; });
  const held = await hold(page, /\/api\/systems\/strength$/, "POST");
  await pickPart(page, "wheel_l");
  await page.getByTestId("sys-strength-run").click();
  await page.getByTestId("sys-tab-checks").click();
  await page.getByTestId("sys-tab-part").click();
  await expect(page.getByTestId("sys-strength-run")).toHaveText("Analysing…");
  await expect(page.getByTestId("sys-strength-run")).toBeDisabled();
  await expect(page.getByTestId("sys-strength-progress")).toContainText(/Meshing and solving .*wheel/i);
  await expect(page.getByTestId("sys-strength-progress")).toContainText(/\d+ s/, { timeout: 5_000 });   // the elapsed-seconds counter
  await pickPart(page, "deck");
  await expect(page.getByTestId("sys-strength-run")).toHaveText("Check strength");   // another part has its own
  await held.seen;
  held.release();
  await pickPart(page, "wheel_l");
  await expect(page.getByTestId("sys-strength-result")).toContainText("Not checked");
  expect(runs).toBe(1);
  // a changed model has no result yet
  await type(page, "#sys-diameter", "100");
  await expect(page.getByTestId("sys-change")).toContainText("Change applied", { timeout: 60_000 });
  await expect(page.getByTestId("sys-strength-result")).toHaveCount(0);
});

// ---------------------------------------------------------------- 8, 9, 12: the New dialog
test("8: the New dialog takes the focus, keeps it, closes on Escape and gives it back", async ({ page }) => {
  await open(page);
  await page.getByTestId("sys-new-button").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("sys-open-example")).toBeVisible();
  const where = () => page.evaluate(() => { const a = document.activeElement; return !a || a === document.body ? "browser" : a.closest('[data-testid="sys-new"]') ? "dialog" : "page"; });
  expect(await where()).toBe("dialog");
  for (let i = 0; i < 30; i++) { await page.keyboard.press("Tab"); expect(await where()).not.toBe("page"); }
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("sys-new")).toHaveCount(0);
  await expect(page.getByTestId("sys-new-button")).toBeFocused();
});

test("9: lists that cannot be loaded and a delete that fails say so", async ({ page }) => {
  await open(page);
  await save(page);
  let offline = true;
  await page.route(/\/api\/systems\/(examples|saved)/, (r) => (offline ? r.abort() : r.fallback()));
  await page.getByTestId("sys-new-button").click();
  const dlg = page.getByTestId("sys-new");
  await expect(dlg).toContainText("Could not load the examples: Cannot reach the FORGE server.");
  await expect(dlg).toContainText("Could not load the saved machines: Cannot reach the FORGE server.");
  offline = false;
  for (const i of [1, 0]) await dlg.getByRole("button", { name: "Try again" }).nth(i).click();
  await expect(dlg.getByTestId("sys-open-example")).toBeVisible();
  await expect(dlg).toContainText("saved · version 1");
  offline = true;
  await dlg.getByRole("button", { name: /^Delete / }).click();
  await expect(dlg.getByTestId("sys-not-deleted")).toContainText("The delete was not confirmed: Cannot reach the FORGE server.");
  await expect(page.getByTestId("sys-saved")).toHaveText("saved · version 1");
});

test("9b: a damaged saved system is listed as damaged, and opening it says so", async ({ page }) => {
  await open(page);
  await save(page);
  // the server's answers for a damaged row (tests/test_systems_saved.py makes a real one)
  await page.route(/\/api\/systems\/saved$/, async (r) => {
    const res = await r.fetch(), b = await res.json();
    await r.fulfill({ response: res, json: { systems: [...b.systems, { ...b.systems[0], id: "bad1", name: "Old arm", summary: null, readable: false }] } });
  });
  await page.route(/\/saved\/bad1$/, (r) => r.fulfill({ status: 500, json: { detail: "“Old arm” cannot be opened: its saved data is damaged." } }));
  await page.getByTestId("sys-new-button").click();
  const rows = page.getByTestId("sys-new").getByRole("button", { name: /saved · version/ });
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).not.toContainText("damaged");
  await expect(rows.last()).toContainText("damaged, cannot be opened");
  await rows.last().click();
  await expect(page.getByTestId("sys-change")).toContainText("Could not open that machine; this one is unchanged");
  await expect(page.getByTestId("sys-change")).toContainText("“Old arm” cannot be opened: its saved data is damaged.");
});

test("11, 12: an architect run that breaks off says so; its proposals are not called better than they are", async ({ page }) => {
  // no model is called: the answers are written here, and the key is a made-up string that never leaves this test
  await page.addInitScript(() => { localStorage.setItem("forge.anthropicKey", "not-a-key"); localStorage.setItem("forge.keyProvider", "gemini"); });
  await open(page);
  const lines = (...e: unknown[]) => ({ contentType: "application/x-ndjson", body: e.map((x) => JSON.stringify(x) + "\n").join("") });
  let answer: Parameters<Route["fulfill"]>[0] = lines({ type: "working", text: "Waiting" });
  await page.route(/\/api\/systems\/architect$/, (r) => r.fulfill(answer));
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-request").fill("A stand that holds one motor.");
  const error = page.getByTestId("sys-arch-error"), go = page.getByTestId("sys-design");
  await go.click();
  await expect(error).toContainText("The connection ended before the run did, so there is no result.");
  answer = { body: '{"type": "working", "te\n' };
  await go.click();
  await expect(error).toContainText("sent something this page cannot read");
  answer = { status: 422, json: { detail: [{ loc: ["body", "request"], msg: "String should have at most 2000 characters", type: "string_too_long" }] } };
  await go.click();
  await expect(error).toHaveText("String should have at most 2000 characters");
  const ex = await (await page.request.get("/api/systems/examples")).json();
  const build = await (await page.request.post("/api/systems/build", { data: { spec: ex.examples[1].spec } })).json();
  const attempts = [1, 2].map((n) => ({ n, ok: false, built: true, problems: ["Drive torque: too little"], parts: 3 }));
  const data = { ok: false, build: null, notes: [], attempts, tokens: 10, stopped_by: "its limit", provider: "P", model: "M", error: null };
  answer = lines({ type: "attempt", n: 1, ok: true, built: true, problems: [], parts: 3 }, { type: "result", data });
  await go.click();
  await expect(page.getByTestId("sys-attempts")).toContainText("Proposal 1: built, no check fails");
  answer = lines({ type: "result", data: { ...data, build } });
  await go.click();
  await expect(page.getByTestId("sys-proposal")).toContainText("This is the last one FORGE could build");
  await expect(page.getByTestId("sys-name")).toHaveText(NAME.gear_reduction);
});

// ---------------------------------------------------------------- 10, 11, 14, 15: what the panels say
test("10: a part's panel lists every joint that cuts or clamps it", async ({ page }) => {
  await open(page);
  await pickPart(page, "bracket_l");
  const panel = page.getByTestId("sys-part-panel");
  const ex = await (await page.request.get("/api/systems/examples")).json();
  const cut = ex.examples[0].spec.joints.filter((j: { through?: string[] }) => j.through?.includes("bracket_l"));
  expect(cut.length).toBeGreaterThan(4);   // the motor's four screws and its pilot, at least
  await expect(panel).toContainText(`Screws and openings · ${cut.length}`);
  for (const j of cut) await expect(panel).toContainText(j.title);
  await pick(page, "gear_reduction");
  await pickPart(page, "bearing_front");
  await expect(panel).toContainText(/blind seat Ø[\d.]+ mm, [\d.]+ mm deep; [\d.]+ mm lip behind it/);
});

test("11: warnings and checks without a result are not counted as passes", async ({ page }) => {
  // the robot base passes 8 of its 9 (Torque through the flats warns); two more statuses are changed on the way to the page
  await page.route(/\/api\/systems\/build$/, async (r) => {
    const res = await r.fetch(), b = await res.json();
    b.checks[0].status = "warn"; b.checks[1].status = "unknown";
    await r.fulfill({ response: res, json: b });
  });
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("6 of 9 checks pass, 2 warnings, 1 without a result", { timeout: 60_000 });
  await page.getByTestId("sys-details").locator("summary").click();
  await expect(page.getByText("One that only asks more of them than they can do is made, and the check that fails says so.")).toBeVisible();
  // 15: each card says its status in words
  await page.getByTestId("sys-tab-checks").click();
  await expect(page.getByTestId("sys-checks").getByRole("img", { name: "Warning" })).toHaveCount(2);     // the changed one and Torque through the flats
  await expect(page.getByTestId("sys-checks").getByRole("img", { name: "No result" })).toHaveCount(1);
  await expect(page.getByTestId("sys-checks").getByText("Pass", { exact: true })).toHaveCount(6);
});

test("14: leaving a field untouched sends nothing, and text that is no number is named", async ({ page }) => {
  await open(page);
  const payload = page.locator("#duty-payload_kg");
  await type(page, "#duty-payload_kg", "1.0004");
  await expect(page.getByTestId("sys-change")).toContainText("Change applied", { timeout: 60_000 });
  await idle(page);
  await expect(payload).toHaveValue("1");
  let sent = 0;
  page.on("request", (r) => { if (r.url().endsWith("/api/systems/change")) sent++; });
  await payload.focus();
  await page.keyboard.press("Tab");
  await expect(payload).toHaveValue("1");
  await page.waitForTimeout(300);
  expect(sent).toBe(0);
  await type(page, "#duty-payload_kg", "abc");
  await expect(page.getByTestId("sys-bad-number")).toHaveText("“abc” is not a number.");
  await expect(payload).toHaveValue("1");
  expect(sent).toBe(0);
});

test("15: selection, affected parts and the parts list work without sight or mouse", async ({ page }) => {
  await open(page);
  await pickPart(page, "motor_l");
  await expect(page.getByTestId("sys-tab-part")).toHaveAttribute("aria-current", "true");
  await expect(page.getByRole("combobox", { name: "Model" })).toBeVisible();
  await page.getByTestId("sys-tab-bom").click();
  await expect(page.getByTestId("sys-part-motor_l")).toHaveAttribute("aria-current", "true");
  const deck = page.getByTestId("sys-bom").getByRole("button", { name: "Deck" });
  await deck.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("sys-part-panel")).toContainText("Deck");        // its values open at once
  await page.getByTestId("sys-tab-bom").click();
  await expect(deck).toHaveAttribute("aria-current", "true");
  await page.getByTestId("sys-tab-part").click();
  await type(page, "#sys-width", "40");
  await page.getByTestId("sys-show-where").click({ timeout: 60_000 });
  await expect(page.getByTestId("sys-where-names")).toContainText("Left motor bracket");
});

// ---------------------------------------------------------------- 17, 18: the view and narrow screens
test("17: a new system opens unexploded, and Fit frames the exploded parts", async ({ page }) => {
  await open(page);
  await page.getByTestId("sys-explode").fill("1");
  await page.getByRole("button", { name: "Fit the view" }).click();
  /** The farthest any solid's drawn corner is from the middle of the view: 1 is its edge. */
  const reach = () => page.evaluate(async () => {
    await new Promise((r) => setTimeout(r, 1500));   // the camera's damping
    type V = { project(c: unknown): V; x: number; y: number; applyMatrix4(m: unknown): V; clone(): V; set(x: number, y: number, z: number): V };
    type O = { isMesh?: boolean; isPerspectiveCamera?: boolean; name: string; matrixWorld: unknown;
               geometry: { computeBoundingBox(): void; boundingBox: { min: V & { z: number }; max: V & { z: number } } } };
    const scene = (document.querySelector("canvas") as unknown as { __forgeScene: { traverse(f: (o: O) => void): void } }).__forgeScene;
    let cam: O | null = null, out = 0;
    const solids: O[] = [];
    scene.traverse((o) => { if (o.isPerspectiveCamera) cam = o; if (o.isMesh && o.name) solids.push(o); });
    for (const o of solids) {
      o.geometry.computeBoundingBox();
      const { min, max } = o.geometry.boundingBox;
      for (const x of [min.x, max.x]) for (const y of [min.y, max.y]) for (const z of [min.z, max.z]) {
        const p = min.clone().set(x, y, z).applyMatrix4(o.matrixWorld).project(cam);
        out = Math.max(out, Math.abs(p.x), Math.abs(p.y));
      }
    }
    return { out, solids: solids.length };
  });
  const r = await reach();
  expect(r.solids).toBeGreaterThan(20);
  expect(r.out).toBeLessThanOrEqual(1);
  await pick(page, "gripper");
  await expect(page.getByTestId("sys-explode")).toHaveValue("0");
});

test("18: duty labels are whole at 320 px, and the view's controls fit between the columns from 768 px up", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 700 });
  await open(page);
  const label = page.locator('label[for="duty-payload_height"]');
  await expect(label).toBeVisible();
  expect(await label.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true);
  for (const width of [768, 1023, 1024]) {
    await page.setViewportSize({ width, height: 800 });
    await page.waitForTimeout(300);
    const main = (await page.locator("main").boundingBox())!, fit = (await page.getByRole("button", { name: "Fit the view" }).boundingBox())!;
    expect(fit.x + fit.width).toBeLessThanOrEqual(main.x + main.width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  // picked from the list that the part's panel replaces, the focus goes to the part
  await page.setViewportSize({ width: 390, height: 844 });
  await pickPart(page, "wheel_l");
  await expect(page.getByTestId("sys-part-head")).toBeFocused();
});
