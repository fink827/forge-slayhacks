import { expect, test, type Page } from "@playwright/test";
import { refusalText } from "../src/lib/refusal";
import { pickPart } from "./helpers";

// Findings of the judge's-eye pass of 2026-12-11, each written before the code changed.

/** Opens the New machine box. On a server with FORGE's own model the key box is folded under "Use a bigger model, with
 *  your own key" (SystemsDialogs.tsx): it is opened, as a visitor with a key would, once the server has said which. */
async function newWithKeyBox(page: Page) {
  const own = page.waitForResponse((r) => new URL(r.url()).pathname.endsWith("/own") && r.request().method() === "GET");
  await page.getByTestId("sys-new-button").click();
  if ((await (await own).json()).available) await page.getByTestId("sys-bigger").locator("summary").click();
}

test("Systems: the mass line names the parts it leaves out by their names, not their ids", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toBeVisible({ timeout: 300_000 });
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example-gear_reduction").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Single-stage gear reduction", { timeout: 300_000 });
  const summary = page.getByTestId("sys-summary");
  await expect(summary).toContainText("without Back bearing, Front bearing");
  await expect(summary).not.toContainText("bearing_back");
});

test("Systems: a refused change's card goes when another system is opened, not when its build arrives", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 300_000 });
  await pickPart(page, "deck");
  const width = page.locator("#sys-width");
  await width.fill("40");
  await width.press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Change refused", { timeout: 300_000 });
  // hold the next build back, so the time in between can be looked at
  let release: () => void = () => undefined;
  const held = new Promise<void>((r) => { release = r; });
  await page.route("**/api/systems/build", async (route) => { await held; await route.continue(); });
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example-gear_reduction").click();
  await expect(page.getByTestId("sys-change")).toHaveCount(0);
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base");   // the build has not arrived
  release();
  await expect(page.getByTestId("sys-name")).toHaveText("Single-stage gear reduction", { timeout: 300_000 });
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("FEA, phone 390 × 844: the stress legend is not under the tool column", async ({ page }) => {
    test.setTimeout(900_000);
    await page.goto("/parts");
    await page.getByText("L-Bracket", { exact: true }).click();
    await expect(page.getByText("v1", { exact: true })).toBeVisible({ timeout: 300_000 });
    await page.getByRole("tab", { name: "Strength", exact: true }).click();
    await page.getByRole("button", { name: "Suggest" }).click();
    await page.getByRole("button", { name: "Run analysis" }).click();
    await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 600_000 });
    const legend = (await page.getByTestId("fea-legend").boundingBox())!;
    const tools = (await page.getByTestId("view-tools").boundingBox())!;
    const apart = legend.x >= tools.x + tools.width || legend.y >= tools.y + tools.height;
    expect(apart, `legend at x ${legend.x}, y ${legend.y}; tools to x ${tools.x + tools.width}, y ${tools.y + tools.height}`).toBe(true);
    expect(legend.x + legend.width).toBeLessThanOrEqual(390);
  });
});

test("Start screen: the guided demo's button promises no length, before or after the server answers", async ({ page }) => {
  // a fixed number of minutes was false on every host; the button says no number whatever the server reports
  let release: () => void = () => undefined;
  const held = new Promise<void>((r) => { release = r; });
  await page.route("**/api/health", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    body.host = { ...(body.host ?? {}), demo_minutes: 5 };
    await held;
    await route.fulfill({ response: res, json: body });
  });
  await page.goto("/parts");
  const demo = page.getByRole("button", { name: /guided demo/ });
  await expect(demo).toBeVisible();
  await expect(demo).toHaveText("Run the guided demo");
  await expect(page.getByText("Settings for Claude")).toHaveCount(0);
  const answered = page.waitForResponse("**/api/health");
  release();
  await answered;                                            // "after" means after: the answer is in the page
  await expect(demo).toHaveText("Run the guided demo");
  await page.unrouteAll({ behavior: "ignoreErrors" });       // the page may ask again as the test ends
});

// ---- A review of the live site, items 3 and 4

test("Systems: an edited example that is replaced can be opened again, with its changes and its undo", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 300_000 });
  await expect(page.getByTestId("sys-unsaved")).toHaveCount(0);
  const size = page.getByTestId("sys-summary").getByText(/ mm$/);
  const stock = await size.innerText();
  await pickPart(page, "wheel_l");
  const d = page.locator("#sys-diameter");
  await d.fill("100");
  await d.press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Change applied", { timeout: 300_000 });
  await expect(page.getByTestId("sys-unsaved")).toHaveText("not saved · 1 change");
  const edited = await size.innerText();
  expect(edited).not.toBe(stock);
  await page.getByTestId("sys-panel").evaluate((e) => e.scrollTo(0, 9999));   // as after reading down the panel

  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example-gear_reduction").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Single-stage gear reduction", { timeout: 300_000 });
  const left = page.getByTestId("sys-left");
  await expect(left).toContainText("Two-wheel robot base");
  await expect(left).toContainText("1 change");
  await expect(left).toBeInViewport();
  await expect(page.getByTestId("sys-unsaved")).toHaveCount(0);   // the gear reduction itself is as opened

  await page.getByTestId("sys-left-restore").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base");
  await expect(size).toHaveText(edited);                                                  // the 100 mm wheels are back
  await expect(page.getByTestId("sys-left")).toHaveCount(0);
  await expect(page.getByTestId("sys-unsaved")).toHaveText("not saved · 1 change");
  await page.getByTestId("sys-undo").click();                                            // and so is the step back
  await expect(size).toHaveText(stock);
  await expect(page.getByTestId("sys-unsaved")).toHaveCount(0);
});

test("Systems: a change and a build package say what is being done and for how long", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 300_000 });
  // hold the answers back, so the waiting can be looked at
  let release: () => void = () => undefined;
  const held = new Promise<void>((r) => { release = r; });
  await page.route("**/api/systems/change", async (route) => { await held; await route.continue(); });
  let send: () => void = () => undefined;
  const kept = new Promise<void>((r) => { send = r; });
  await page.route("**/api/systems/export/package/zip", async (route) => { await kept; await route.abort(); });

  await pickPart(page, "wheel_l");
  const d = page.locator("#sys-diameter");
  await d.fill("100");
  await d.press("Enter");
  const pending = page.getByTestId("sys-pending");
  await expect(pending).toContainText("wheel_l.diameter");
  await expect(pending).toContainText("all 9 checks");
  // exactly what FORGE does (backend test_a_change_that_only_overloads_the_machine_is_applied_with_its_failing_check)
  await expect(pending).toContainText("If the parts no longer fit together, nothing changes.");
  await expect(pending).not.toContainText("breaks the machine");
  await expect(pending).toContainText(/\b[1-9]\d* s\b/, { timeout: 15_000 });   // the seconds count up
  release();
  await expect(page.getByTestId("sys-change")).toContainText("Change applied", { timeout: 300_000 });
  await expect(pending).toHaveCount(0);

  await page.getByTestId("sys-export-package").click();
  const making = page.getByTestId("sys-exporting");
  await expect(making).toContainText("read back");
  await expect(making).toContainText("Usually under a minute");
  await expect(making.getByTestId("sys-elapsed")).toHaveText(/^[1-9]\d* s$/, { timeout: 15_000 });   // it counts
  send();
  await expect(making).toHaveCount(0);
});

// ---- Codex's review, item 2: without a key nothing of the Architect could be seen where the app introduces it

test("Systems: without a key, a recorded Architect run can be read and its proposal built, always marked as a recording", async ({ page }) => {
  test.setTimeout(900_000);
  let asked = 0;                                                        // the model is never asked: no request goes to the architect
  page.on("request", (r) => { if (r.url().includes("/api/systems/architect")) asked++; });
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 300_000 });
  await newWithKeyBox(page);
  await page.getByTestId("sys-request").fill("A stand that holds one NEMA 17 motor above a base plate.");
  await expect(page.getByTestId("sys-design")).toBeDisabled();          // a request but no key: the live run is not on offer
  // The box checks the recorded proposal against today's code when it opens: FORGE's own build, no model. Its
  // answer is held back here until the box has been read as a visitor sees it while that runs.
  let built = "", builds = 0, letGo = () => {};
  const held = new Promise<void>((r) => { letGo = r; });
  await page.route("**/api/systems/build", async (route) => {
    builds++;
    const r = await route.fetch({ timeout: 600_000 });
    built = await r.text();
    await held;
    await route.fulfill({ response: r, body: built });
  });
  // 2026-12-16: the box's first recording is now the inspection bridge, which passes today's checks (e2e/start-1216.spec.ts);
  // this one, the gear reduction that a newer check fails, is the second link
  await page.getByTestId("sys-recorded-open-gears").click();
  const rec = page.getByTestId("sys-recorded");
  await expect(rec).toContainText("A recording, not a live run");
  await expect(rec).toContainText("8 December 2026");
  await expect(rec).toContainText("gemini-3.5-flash-lite");
  await expect(rec).toContainText("Nothing is sent to a model now");
  await expect(rec).toContainText("one of the 8 of 12 that passed the checks FORGE had on that day");
  // what FORGE answered then is dated on every line and in the past tense: it is not today's verdict
  const tries = page.getByTestId("sys-recorded-attempts").locator("li");
  await expect(tries).toHaveCount(2);
  await expect(tries.nth(0)).toContainText("Proposal 1, on 8 December 2026: built, but FORGE's checks failed");
  await expect(tries.nth(0)).toContainText("Interference between parts");
  await expect(tries.nth(1)).toContainText("Proposal 2, on 8 December 2026: built, no check failed");
  await expect(rec).not.toContainText("no check fails");
  const today = page.getByTestId("sys-recorded-today");
  const go = page.getByTestId("sys-recorded-build");
  await expect(today).toContainText("FORGE is building proposal 2 again and running today's checks on it. No model is asked.");
  await expect(today.getByTestId("sys-recorded-elapsed")).toHaveText(/^\d+ s$/);
  await expect(go).toBeDisabled();                                      // nobody builds it before today's verdict is on screen
  expect(builds).toBe(1);
  letGo();
  await expect(today).toContainText("It passed on 8 December 2026. Today's code finds a problem: 1 of 12 checks fails.", { timeout: 600_000 });
  // 0.41, not 0.47: 6061-T6 aluminium's yield is the T6 minimum, 240 MPa, not 276 MPa (corrected on
  // 2026-12-13 to the T6 minimum, with its source): the recorded shaft's von Mises stress
  // is 586.7 MPa either way, and 240 / 586.7 = 0.409
  // eng-fix 2026-12-14: 0.20, half of that 0.41: the worst stretch has the flat, and its stress now carries the assumed
  // stress-concentration factor of 2 (2 × 586.7 = 1173.5 MPa; 240 / 1173.5 = 0.204). Two more rows exist since then too
  await expect(today).toContainText("Shaft strength: safety factor 0.20; 2 or more is asked.");
  await expect(today).toContainText("Shaft strength, Load on the bearings, Parts turning with their shaft and Load on the motor’s shaft are not among the 8 checks FORGE ran on 8 December 2026");
  await expect(today).toContainText("In a live run FORGE sends a failing check back to the model for another proposal; a recording ends here.");
  await expect(go).toBeEnabled();
  await expect(go).toHaveText("Build it and see the failing check");
  expect(asked).toBe(0);

  await go.click();
  await expect(page.getByTestId("sys-name")).toHaveText("Single-stage gear reduction 5:1", { timeout: 600_000 });
  expect(builds).toBe(1);                                               // the build that gave today's verdict is the one that opens: the server is not asked twice
  const card = page.getByTestId("sys-proposal");
  await expect(card).toContainText("Recording of 8 December 2026");
  await expect(page.getByTestId("sys-proposal-recorded")).toContainText("Not a live run");
  await expect(page.getByTestId("sys-proposal-recorded")).toContainText("it fails a check of today's code");
  await expect(card).not.toContainText("of your key");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("1 of 12 checks fail");
  await page.getByTestId("sys-tab-checks").click();                     // today's code fails the recorded shaft: it takes 5900 N·mm, aluminium
  await expect(page.getByTestId("sys-check-shaft_stress").getByRole("img", { name: "Fail" })).toBeVisible();
  await expect(page.getByTestId("sys-checks-pill")).toContainText("1 of 12 checks fail");
  await expect(page.getByTestId("sys-proposal-edited")).toHaveCount(0);
  await page.unroute("**/api/systems/build");

  // the proposal is changed: what the card says about the recording is no longer about the model on screen.
  // A real edit, answered by the real backend: the back plate's length 160 → 164 (its twin, the front plate, follows).
  // (2026-12-14: the recorded shaft is a cylinder, whose box fields are no longer listed, and the pinion's face width is
  // refused by the backend because it makes the gear and the shaft overlap.)
  await pickPart(page, "back");
  await page.locator("#sys-length").fill("164");
  await page.locator("#sys-length").press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Change applied", { timeout: 600_000 });
  await expect(page.locator("#sys-length")).toHaveValue("164");
  await expect(page.getByTestId("sys-change")).toContainText("front.length");
  await page.getByTestId("sys-whole").click();                          // the proposal is about the whole machine
  const edited = page.getByTestId("sys-proposal-edited");
  await expect(edited).toHaveText("You have changed it since (1 change).");
  // what was measured on the proposal is not shown as if it were of the machine on screen: it is folded away under that name
  await expect(page.getByTestId("sys-proposal").getByText("What the model's proposal measured")).toBeVisible();
  await expect(page.getByTestId("sys-proposal").getByTestId("sys-asked")).toBeHidden();
  await expect(page.getByTestId("sys-proposal-recorded")).toContainText("it failed a check of today's code");   // built again when opened here; the day's own verdict is not claimed
  await expect(page.getByTestId("sys-proposal-recorded")).not.toContainText("just now");

  // set aside and brought back, it is still a recording, and still a changed one
  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", { timeout: 300_000 });
  await expect(page.getByTestId("sys-proposal")).toHaveCount(0);
  await page.getByTestId("sys-left-restore").click();
  await expect(page.getByTestId("sys-proposal")).toContainText("Recording of 8 December 2026");
  await expect(page.getByTestId("sys-proposal-edited")).toContainText("You have changed it since");
  expect(asked).toBe(0);
});

// ---- A review of this branch, items 2 and 4

test("Systems: an edited system stays marked and recoverable when its undo steps have run out", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 300_000 });
  // the first change is FORGE's own answer; the 20 after it get the same answer again, at once (21 real rebuilds add nothing here)
  let body = "";
  await page.route("**/api/systems/change", async (route) => {
    if (body) { await route.fulfill({ status: 200, contentType: "application/json", body }); return; }
    const r = await route.fetch({ timeout: 600_000 });
    body = await r.text();
    await route.fulfill({ response: r, body });
  });
  await pickPart(page, "wheel_l");
  const d = page.locator("#sys-diameter");
  for (let i = 1; i <= 21; i++) {                       // the page keeps 20 undo steps
    await d.fill(i === 1 ? "100" : i % 2 ? "101" : "102");
    await d.press("Enter");
    await expect(page.getByTestId("sys-unsaved")).toHaveText(`not saved · ${i} change${i === 1 ? "" : "s"}`, { timeout: 300_000 });
    await expect(page.getByTestId("sys-busy")).toHaveCount(0);
  }
  const undo = page.getByTestId("sys-undo");
  for (let i = 0; i < 20; i++) await undo.click();
  await expect(undo).toBeDisabled();
  await expect(page.getByTestId("sys-unsaved")).toHaveText("not saved · 1 change");   // the first change is still in the model

  await page.getByTestId("sys-new-button").click();
  await page.getByTestId("sys-open-example-gear_reduction").click();
  await expect(page.getByTestId("sys-name")).toHaveText("Single-stage gear reduction", { timeout: 300_000 });
  await expect(page.getByTestId("sys-left")).toContainText("Two-wheel robot base with 1 change");
  await page.getByTestId("sys-left-restore").click();
  await expect(page.getByTestId("sys-unsaved")).toHaveText("not saved · 1 change");
});

test("Systems: a refusal that arrives after another system was asked for is not shown on the way there", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 300_000 });
  let refuse: () => void = () => undefined, build: () => void = () => undefined;
  const refusal = new Promise<void>((r) => { refuse = r; }), opening = new Promise<void>((r) => { build = r; });
  await page.route("**/api/systems/change", async (route) => {
    await refusal;
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      ok: false, build: null, error_parts: ["deck"], errors: ["Interference between parts: the two motors overlap."],
      changed: [{ ref: "deck.width", before: 120, after: 40, via: null }] }) });
  });
  await pickPart(page, "deck");
  await page.locator("#sys-width").fill("40");
  await page.locator("#sys-width").press("Enter");
  await expect(page.getByTestId("sys-pending")).toBeVisible();

  await page.route("**/api/systems/build", async (route) => { await opening; await route.continue(); });
  await page.getByTestId("sys-new-button").click();
  const asked = page.waitForRequest("**/api/systems/build");
  await page.getByTestId("sys-open-example-gear_reduction").click();
  refuse();                                             // the refusal lands; the gear reduction is asked for next and held
  await asked;
  await expect(page.getByTestId("sys-pending")).toHaveCount(0);
  await expect(page.getByTestId("sys-busy")).toContainText("Building the machine");
  await expect(page.getByTestId("sys-change")).toHaveCount(0);   // nothing about the robot's deck on the way to the gears
  build();
  await expect(page.getByTestId("sys-name")).toHaveText("Single-stage gear reduction", { timeout: 300_000 });
  await expect(page.getByTestId("sys-change")).toHaveCount(0);
});

// ---- the judge's-eye pass of the live site on rc21, findings 8 and 9

test("Systems: a refused change names the parts that would overlap by their names, not their ids", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 300_000 });
  await pickPart(page, "deck");
  await page.locator("#sys-width").fill("40");
  await page.locator("#sys-width").press("Enter");
  await expect(page.getByTestId("sys-change")).toContainText("Change refused; nothing was changed", { timeout: 300_000 });
  const why = page.getByTestId("sys-refused");
  await expect(why).toContainText(/^Interference between parts: with this change, \d+ pairs of parts would overlap\. The three largest: Left motor and Right motor by [\d,]+ mm³; /);
  await expect(why).toContainText(/Left wheel hits Right motor bracket as it turns \(by [\d.]+ mm\)/);
  await expect(why).not.toContainText(/motor_[lr]|wheel_[lr]|bracket_[lr]|\/Motor/);   // no id, and no solid's path, is left in it
  await expect(why).not.toContainText(/\d\.\d\d mm³/);                                  // a volume of thousands of mm³ is not given to a hundredth
});

test("Systems: without a key, the Architect's box offers only providers it works with, and says so before a key is typed", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/systems");
  await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", { timeout: 300_000 });
  await newWithKeyBox(page);
  const box = page.getByTestId("sys-new");
  const pick = box.getByTestId("llm-provider");
  await expect(pick).toBeVisible();
  await expect(pick.locator("option[value=anthropic]")).toHaveCount(0);  // Claude is the one provider the Architect refuses
  await expect(pick).not.toHaveValue("anthropic");
  await expect(pick.locator("option")).not.toHaveCount(0);
  await expect(box.getByTestId("sys-arch-providers")).toContainText("This does not work with a Claude key yet: use a Gemini, Groq or OpenRouter key.");
  await expect(box).toContainText("The machines at the top need none.");
});

// Codex's review before the merge: the names went in wherever an id's letters stood as a word, so a part whose id is
// "by" turned the sentence's own "by" into its name. Only the two parts of a reported pair are written out by name.
test("Systems: a refusal's part names replace the ids of the reported pairs, never a word of the sentence", () => {
  const part = (id: string, label: string, components = [id]) => ({ id, label, components });
  const robot = [part("motor_l", "Left motor", ["motor_l/Motor", "motor_l/Shaft"]), part("motor_r", "Right motor", ["motor_r/Motor", "motor_r/Shaft"]),
                 part("wheel_l", "Left wheel"), part("wheel_r", "Right wheel"), part("bracket_l", "Left motor bracket"), part("bracket_r", "Right motor bracket")];
  // the sentence the server sends for the robot base with its deck 40 mm wide, as it was read on 13 December 2026
  expect(refusalText("Interference between parts: 22 pairs of parts overlap: motor_l/Motor and motor_r/Motor by 58523.34 mm³; motor_l/Motor and wheel_r by 7608.19 mm³; "
    + "wheel_l and motor_r/Motor by 7608.19 mm³. wheel_l hits bracket_r as it turns (by 11.86 mm); wheel_l hits motor_r as it turns (by 27.76 mm); "
    + "wheel_r hits bracket_l as it turns (by 11.86 mm).", robot))
    .toBe("Interference between parts: with this change, 22 pairs of parts would overlap. The three largest: Left motor and Right motor by 58,523 mm³; "
    + "Left motor and Right wheel by 7,608 mm³; Left wheel and Right motor by 7,608 mm³. Left wheel hits Right motor bracket as it turns (by 11.86 mm); "
    + "Left wheel hits Right motor as it turns (by 27.76 mm); Right wheel hits Left motor bracket as it turns (by 11.86 mm).");
  // parts whose ids are words of the sentence itself
  const words = [part("by", "Base plate"), part("wheel", "Wheel"), part("and", "Anchor"), part("parts", "Spare parts"), part("it", "Idler"),
                 part("hits", "Hitch"), part("turns", "Turnstile"), part("pair", "Pair of jaws"), part("motor", "Motor", ["motor/Motor", "motor/Shaft"])];
  expect(refusalText("Interference between parts: 1 pair of parts overlap: wheel and by by 4.00 mm³", words))
    .toBe("Interference between parts: with this change, 1 pair of parts would overlap: Wheel and Base plate by 4.00 mm³");
  expect(refusalText("Interference between parts: 4 pairs of parts overlap: and and parts by 250.00 mm³; pair and motor/Shaft by 12.50 mm³; it and hits by 0.31 mm³. "
    + "turns hits by as it turns (by 1.20 mm); it hits and as it turns (by 0.50 mm).", words))
    .toBe("Interference between parts: with this change, 4 pairs of parts would overlap. The three largest: Anchor and Spare parts by 250 mm³; "
    + "Pair of jaws and Motor (shaft) by 12.50 mm³; Idler and Hitch by 0.31 mm³. Turnstile hits Base plate as it turns (by 1.20 mm); Idler hits Anchor as it turns (by 0.50 mm).");
  // a name the model does not have stays as the server wrote it, and another check's sentence is not touched at all
  expect(refusalText("Interference between parts: 1 pair of parts overlap: wheel and ghost by 4.00 mm³", words))
    .toBe("Interference between parts: with this change, 1 pair of parts would overlap: Wheel and ghost by 4.00 mm³");
  expect(refusalText("Mates: wheel does not sit on by", words)).toBe("Mates: wheel does not sit on by");
});
