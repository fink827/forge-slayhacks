import { expect, test, type Page } from "@playwright/test";
import { openCheck, openSysCheck } from "./helpers";

// 2026-12-16: every check opens with one plain sentence built from its own values and status; the full text, formula
// and assumptions are unchanged under "Details". After a part is built the Assistant shows a print card whose figures
// are the build's own (the Print tab's). Real backend without a key, no mocks. Desktop and phone.
test.setTimeout(420_000);
const SLOW = { timeout: 150_000 };
const PHONE = { width: 375, height: 812 };
const SHOTS = process.env.PLAIN_SHOTS || "";
const box = (page: Page) => page.getByLabel("Describe your part or change");
const shot = async (page: Page, name: string) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

async function ask(page: Page, text: string) {
  await box(page).first().fill(text);
  await box(page).first().press("Enter");
}

for (const [where, size] of [["desktop", { width: 1440, height: 900 }], ["phone", PHONE]] as const) {
  test(`${where}: a machine's checks open with a plain sentence; warn and not checked stay visible; the text is under Details`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto("/systems?example=gear_reduction");
    await expect(page.getByTestId("sys-checks-pill")).toContainText("checks pass", SLOW);
    await page.getByTestId("sys-tab-checks").click();

    // pass: the sentence, the status and the basis are on the card; the long text is folded
    const drive = page.getByTestId("sys-check-drive");
    await expect(page.getByTestId("sys-check-plain-drive")).toHaveText("At standstill the output has 2.7 times the torque the load needs; 2 times is asked.");
    await expect(drive.getByRole("img", { name: "Pass" })).toBeVisible();
    await expect(drive.getByText("calculated", { exact: true })).toBeVisible();
    await expect(page.getByTestId("sys-check-details-drive")).not.toHaveAttribute("open", "");
    await expect(drive.getByText("The load needs 50 N·cm at the output.", { exact: false })).toBeHidden();
    await openSysCheck(page, "drive");
    await expect(drive.getByText("The load needs 50 N·cm at the output. The motor holds 59 N·cm; through 18 : 45 teeth that is 132.8 N·cm, 2.7 times the load (at least 2× is asked of a stepper).")).toBeVisible();
    await expect(drive).toContainText("T_out = T_hold × z2 / z1 × η");
    await expect(drive).toContainText("Assumes: mesh efficiency 0.9");

    // warn: the sentence says what the check found and what to do, in the check's own words; the figures line is kept
    const flat = page.getByTestId("sys-check-flat_torque");
    await expect(flat.getByRole("img", { name: "Warning" })).toBeVisible();
    await expect(page.getByTestId("sys-check-plain-flat_torque")).toHaveText(
      "By a first-order estimate, the flat in Output gear has a safety factor of 0.29; 2 or more is asked. Use a metal hub or a clamping hub pinned or screwed to the part, or a stronger material.");
    await expect(page.getByTestId("sys-check-headline-flat_torque")).toHaveText("Warning · safety factor 0.289");
    await expect(page.getByTestId("sys-check-plain-retention")).toHaveText("Output shaft is free toward Back bearing: only friction in the fit holds it.");

    // not checked: never sounds fine
    const motor = page.getByTestId("sys-check-motor_shaft_load");
    await expect(motor.getByRole("img", { name: "No result" })).toBeVisible();
    await expect(page.getByTestId("sys-check-plain-motor_shaft_load")).toHaveText(/^Not checked: the maker's limit on the sideways load of the motor's shaft is not in FORGE's library\. The pinion pushes on it with 46\.5 N/);
    await expect(motor.getByText("not checked", { exact: true })).toBeVisible();
    await motor.scrollIntoViewIfNeeded();
    await shot(page, `${where}-machine-checks`);
    await openSysCheck(page, "motor_shaft_load");
    await expect(motor.getByText(/^Not checked: no sourced radial rating\./)).toBeVisible();

    // every card has its sentence
    const ids = ["mates", "interference", "fasteners", "mesh", "coupling", "drive", "teeth", "retention", "shaft_stress", "bearing_load", "flat_torque", "motor_shaft_load"];
    for (const id of ids) await expect(page.getByTestId(`sys-check-plain-${id}`)).not.toBeEmpty();
    await page.getByTestId("sys-check-mates").scrollIntoViewIfNeeded();
    await shot(page, `${where}-machine-checks-top`);
  });

  test(`${where}: a machine's failing check says so in its sentence`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto("/systems");
    await expect(page.getByTestId("sys-checks-pill")).toContainText("8 of 9 checks pass, 1 warning", SLOW);
    await page.getByTestId("sys-tab-part").click();
    const payload = page.locator("#duty-payload_kg");
    await payload.fill("30");
    await payload.press("Enter");
    await expect(page.getByTestId("sys-checks-pill")).toContainText("1 of 9 checks fail", SLOW);
    await page.getByTestId("sys-tab-checks").click();
    const drive = page.getByTestId("sys-check-drive");
    await expect(drive.getByRole("img", { name: "Fail" })).toBeVisible();
    await expect(page.getByTestId("sys-check-plain-drive")).toHaveText(/^At (standstill|this speed) each motor (holds|has) \d+(\.\d+)? times the torque its wheel needs: not enough\.$/);
    await drive.scrollIntoViewIfNeeded();
    await shot(page, `${where}-machine-fail`);
    await openSysCheck(page, "drive");
    await expect(drive).toContainText("τ = m (g (sin θ + Crr cos θ) + a) r / n");
  });

  test(`${where}: a part's checks fold the same way, and the print card shows the build's own figures`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto("/parts");
    await ask(page, "a mounting plate 100 x 60 mm, 1.5 mm thick");
    await expect(page.locator("canvas").first()).toBeVisible(SLOW);

    // the print card, by the answer: way up, material, filament (an estimate), the print checks, an STL button
    if (where === "phone") await page.getByRole("tab", { name: "Chat" }).click();
    const card = page.getByTestId("print-card");
    await expect(card).toBeVisible(SLOW);
    await expect(page.getByTestId("print-card-way")).toHaveText("As drawn (+Z up)");
    await expect(page.getByTestId("print-card-material")).toHaveText("PLA");
    await expect(page.getByTestId("print-card-filament")).toHaveText(/^about \d+\.\d g \(\d+\.\d\d m\), an estimate: 3 perimeters/);
    await expect(page.getByTestId("print-card-checks")).toContainText("print checks pass");
    await expect(card).not.toContainText(/\bAI\b/);
    await expect(box(page).first()).toBeInViewport({ ratio: 1 });           // the next question still has its box
    await shot(page, `${where}-print-card`);
    const said = (await page.getByTestId("print-card-filament").innerText()).match(/about (\d+\.\d) g \((\d+\.\d\d) m\)/)!;
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("print-card-stl").click()]);
    expect(dl.suggestedFilename()).toMatch(/\.stl$/);
    await expect(page.getByTestId("print-card-said")).toContainText("watertight");

    // the same figures as the Print tab; nothing is worked out twice
    await page.getByRole("tab", { name: "Print" }).click();
    const make = page.getByRole("region", { name: "Print" });
    await expect(make).toContainText(`${said[2]} m`);
    await expect(make).toContainText(`${said[1]} g`);
    await expect(make).toContainText("+Z up (as modelled)");

    // Analysis: warn is on the card with its sentence; the measured text is under Details
    await page.getByRole("tab", { name: "Checks" }).click();
    const thick = page.getByTestId("check-thickness");
    await expect(thick).toHaveAttribute("data-status", "warn");
    await expect(page.getByTestId("check-plain-thickness")).toHaveText("The plate is 1.50 mm thick, under the 2 mm asked.");
    await expect(page.getByTestId("check-details-thickness")).not.toHaveAttribute("open", "");
    await thick.scrollIntoViewIfNeeded();
    await shot(page, `${where}-part-checks`);
    await openCheck(page, "thickness");
    await expect(thick.getByText("1.50 mm", { exact: true })).toBeVisible();
    await openCheck(page, "wall_raycast");
    await expect(page.getByTestId("check-wall_raycast")).toContainText("min 1.50 mm, 5th pct");

    // easy to close, and it stays closed; one button brings it back
    await page.getByRole("tab", { name: "Chat" }).click();
    await page.getByTestId("print-card-close").click();
    await expect(card).toHaveCount(0);
    await expect(page.getByTestId("print-card-open")).toBeVisible();
    await shot(page, `${where}-print-card-closed`);
    await page.getByTestId("print-card-open").click();
    await expect(card).toBeVisible();

    // a metal is not printed: no card
    await ask(page, "make it aluminium");
    await expect(page.getByRole("log", { name: "Conversation" })).toContainText(/alumin/i, SLOW);
    await expect(page.getByRole("tab", { name: "Print" })).toBeVisible();
    await page.getByRole("tab", { name: "Print" }).click();
    await expect(page.getByRole("region", { name: "Print" })).toContainText("Machining stock", SLOW);
    await page.getByRole("tab", { name: "Chat" }).click();
    await expect(card).toHaveCount(0);
    await expect(page.getByTestId("print-card-open")).toHaveCount(0);
  });
}

test("an everyday object's printing note and the print card name the same way up; sheet metal has no card", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a stand for my phone");
  await expect(page.getByLabel("Design name")).toHaveValue("Phone stand", SLOW);
  await expect(page.getByRole("log", { name: "Conversation" })).toContainText("Print it standing, as drawn, no supports.");
  await expect(page.getByTestId("print-card-way")).toHaveText("As drawn (+Z up)", SLOW);
  await shot(page, "desktop-phone-stand-print-card");

  // the page opens the last design again (Workspace.tsx); a request typed before that lands would be read as a change to the
  // phone stand, so the new part is started the visitor's way, with New design, once the stand is back
  await page.goto("/parts");
  await expect(page.getByLabel("Design name")).toHaveValue("Phone stand", SLOW);
  await page.getByRole("button", { name: "New design", exact: true }).first().click();
  await expect(page.getByLabel("Design name")).toHaveCount(0);
  await ask(page, "Make a sheet metal bracket from 2 mm aluminium, 40 mm and 30 mm flanges, 50 mm wide, with two M4 holes in each flange.");
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
  await expect(page.getByRole("log", { name: "Conversation" })).toContainText(/sheet/i, SLOW);
  await expect(page.getByTestId("print-card")).toHaveCount(0);
  await expect(page.getByTestId("print-card-open")).toHaveCount(0);
});

test("an STL check belongs to the exported version", async ({ page }) => {
  await page.goto("/parts");
  await ask(page, "a mounting plate 100 x 60 mm, 1.5 mm thick");
  await expect(page.getByTestId("print-card")).toBeVisible(SLOW);
  await Promise.all([page.waitForEvent("download"), page.getByTestId("print-card-stl").click()]);
  await expect(page.getByTestId("print-card-said")).toContainText("watertight");
  await ask(page, "make it 4 mm thick");
  await expect(page.getByText("v2", { exact: true }).first()).toBeVisible(SLOW);
  await expect(page.getByTestId("print-card")).toBeVisible(SLOW);
  await expect(page.getByTestId("print-card-said")).toHaveCount(0);
});

test("the print card opens with storage blocked and keeps keyboard focus", async ({ page }) => {
  await page.addInitScript(() => {
    const read = Storage.prototype.getItem;
    Storage.prototype.getItem = function (key) {
      if (key === "forge.printcard") throw new DOMException("Blocked", "SecurityError");
      return read.call(this, key);
    };
  });
  await page.goto("/parts");
  await ask(page, "a mounting plate 100 x 60 mm, 1.5 mm thick");
  const close = page.getByTestId("print-card-close");
  await expect(close).toBeVisible(SLOW);
  await close.press("Enter");
  await expect(page.getByTestId("print-card-open")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(close).toBeFocused();
});

test("a late STL download leaves the new version's print card alone", async ({ page }) => {
  let release = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/export/stl", async (route) => {
    const response = await route.fetch();
    await held;
    await route.fulfill({ response });
  });
  await page.goto("/parts");
  await ask(page, "a mounting plate 100 x 60 mm, 1.5 mm thick");
  await expect(page.getByTestId("print-card")).toBeVisible(SLOW);
  await Promise.all([page.waitForRequest("**/export/stl"), page.getByTestId("print-card-stl").click()]);
  await ask(page, "make it 4 mm thick");
  await expect(page.getByText("v2", { exact: true }).first()).toBeVisible(SLOW);
  await expect(page.getByTestId("print-card-stl")).toBeEnabled(SLOW);
  const download = page.waitForEvent("download");
  release();
  await download;
  await expect(page.getByTestId("print-card-said")).toHaveCount(0);
});
