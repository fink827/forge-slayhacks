import { expect, test } from "@playwright/test";
import { openCheck } from "./helpers";

// Design review: fixes for warnings and failures, each confirmed on the rebuilt part
// (backend/forge/review.py). Real backend, real CAD kernel, no mocks.

test("design review: a thin-walled enclosure is fixed in one click, and the rebuilt part's checks are shown before → after", async ({ page }) => {
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("an enclosure 80 x 50 x 30 mm with 1 mm walls");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });

  // the chat tab says so without being asked, and the Checks tab carries the count
  await expect(page.getByTestId("review-strip")).toContainText("2 checks need attention: 1 can be fixed now");
  await expect(page.getByTestId("review-badge")).toHaveText("2");
  await page.getByTestId("strip-review").click();

  const card = page.getByTestId("review-card");
  await expect(card.getByTestId("review-summary")).toHaveText("2 checks need attention: 1 can be fixed now, 1 is a measurement taken again after a fix.");
  await expect(card.getByTestId("fix-wall")).toContainText("Wall thickness 1 → 1.6 mm");          // the exact change, before anything is applied
  await expect(card.getByTestId("nofix-wall_raycast")).toContainText("Measured again after every fix");
  await expect(page.getByTestId("check-wall")).toHaveAttribute("data-status", "fail");
  await openCheck(page, "wall_raycast");
  await expect(page.getByTestId("check-wall_raycast")).toContainText("min 1.00 mm");

  await card.getByTestId("fix-all").click();
  const last = page.getByTestId("review-last");
  await expect(last).toBeVisible({ timeout: 60_000 });
  await expect(last).toContainText("→ v2");
  await expect(last).toContainText("Wall thickness 1 → 1.6 mm");
  const rows = last.getByTestId("fix-table");
  await expect(rows).toContainText(/Wall thickness\s*fail\s*pass/);
  await expect(rows).toContainText(/Measured minimum wall \(ray-cast\)\s*warn\s*pass/);
  await expect(rows).toContainText("min 1.60 mm");                                               // read from the rebuilt part
  await expect(card.getByTestId("review-summary")).toHaveText("No warnings or failures are left.");
  await expect(page.getByTestId("review-badge")).toHaveCount(0);
  await expect(page.getByTestId("check-wall")).toHaveAttribute("data-status", "pass");
  await expect(page.getByTestId("check-wall_raycast")).toHaveAttribute("data-status", "pass");

  // the fix is an ordinary version: in the parameters, in Design history, in the chat, and undoable
  await page.getByRole("tab", { name: "Sizes" }).click();
  await expect(page.locator('input[title^="Side wall thickness"]')).toHaveValue("1.6");
  await page.getByRole("tab", { name: "Chat" }).click();
  await expect(page.getByText(/Design review changed Wall thickness 1 → 1\.6 mm .* The part was rebuilt and every check run again: 2 now pass/)).toBeVisible();
  await expect(page.getByText("Design review · rules, verified by rebuild")).toBeVisible();        // not labelled as an interpreter
  await expect(page.getByTestId("review-strip")).toHaveCount(0);
  await page.getByRole("button", { name: /Design history/ }).click();
  await expect(page.getByText("Design review: Wall thickness 1 → 1.6 mm")).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByTestId("review-strip")).toContainText("2 checks need attention", { timeout: 30_000 });
});

test("design review: “fix the warnings” in the chat reshapes a wheel; a fix that changes a fit is left as the user's call", async ({ page }) => {
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("a 65 mm wheel, 15 mm wide, with an 11 mm round bore and a 1.5 mm web");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("review-strip")).toContainText("3 checks need attention: 3 can be fixed now");
  const edit = page.getByPlaceholder(/Describe a change/);
  await edit.fill("fix the warnings");
  await edit.press("Enter");
  await expect(page.getByText("→ v2")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/Design review changed Hub diameter 14 → 15\.1 mm .*Web thickness 1\.5 → 2 mm .*Web position center → flush .*3 now pass/)).toBeVisible();
  await expect(page.getByText("No warnings or failures are left.")).toBeVisible();
  await expect(page.getByTestId("review-strip")).toHaveCount(0);
  await page.getByRole("tab", { name: "Sizes" }).click();
  await expect(page.locator('input[title^="Outer diameter of the central hub"]')).toHaveValue("15.1");

  // a bracket too narrow for its holes: both cures change how it fits, so nothing is applied for the user
  await page.getByRole("button", { name: "New Design" }).click();
  await prompt.fill("a bracket 12 mm wide with 4.3 mm holes");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("review-strip")).toContainText("1 check needs attention");
  await expect(page.getByTestId("strip-fix")).toHaveCount(0);
  await page.getByTestId("strip-review").click();
  const card = page.getByTestId("review-card");
  await expect(card.getByTestId("review-summary")).toHaveText("1 check needs attention: 1 needs your decision.");
  await expect(card.getByTestId("fix-all")).toHaveCount(0);
  await expect(card.getByTestId("fix-edge_dist")).toContainText("Width 12 → 12.9 mm");
  await expect(card.getByTestId("fix-edge_dist")).toContainText("Hole Ø 4.3 → 4 mm");
  await expect(card.getByTestId("fix-edge_dist").getByText("your call")).toHaveCount(2);
  await card.getByTestId("fix-edge_dist-0").click();                                             // the user decides: wider
  await expect(page.getByTestId("review-last")).toContainText("→ v2", { timeout: 60_000 });
  await expect(page.getByTestId("review-last")).toContainText(/Hole-to-side-edge distance\s*warn\s*pass/);
  await expect(card.getByTestId("review-summary")).toHaveText("No warnings or failures are left.");

  // with a warning present, the Checks tab's count takes no room: the six labels still fit the 340 px panel
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByTestId("review-badge")).toHaveText("1", { timeout: 30_000 });
  await page.setViewportSize({ width: 1100, height: 900 });
  const clipped = await page.evaluate(() => ["Chat", "Sizes", "Steps", "Checks", "Goals", "Strength", "Print"].filter((l) => {
    const b = document.querySelector<HTMLButtonElement>(`aside button[aria-label="${l}"]`)!;
    const span = b.querySelector("span")!;
    const r = b.getBoundingClientRect(), panel = b.closest("aside")!.getBoundingClientRect();
    return b.scrollWidth > b.clientWidth || span.scrollWidth > Math.ceil(span.getBoundingClientRect().width) || r.left < panel.left - 0.5 || r.right > panel.right + 0.5;
  }));
  expect(clipped).toEqual([]);
});

test("design review: a load the bracket carries with too little margin is sized from the review card", async ({ page }) => {
  test.setTimeout(420_000);
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill("Will it hold 15 kg on the shelf?");
  await box.press("Enter");
  await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 150_000 });               // a real finite-element run
  await page.getByRole("tab", { name: "Checks", exact: true }).click();
  const strength = page.getByTestId("review-strength");
  await expect(strength).toContainText(/Strength under 147 N: safety factor 0\.9\d/);            // a smooth spot is just over the strength; the 99th percentile alone says about 1.7
  await expect(strength).toContainText("away from the supports and sharp corners");
  await expect(page.getByTestId("review-summary")).toHaveText("No check has a warning or failure; the load you analysed is below.");
  await strength.getByTestId("fix-strength").click();
  // the existing sizing search: repeated FEA, the result confirmed on the fine mesh, saved as a version
  await expect(page.getByTestId("opt-result")).toContainText(/Thickness 4 → 6\.3 mm/, { timeout: 360_000 });   // thicker, not lighter: the hot spot decides
  await expect(page.getByTestId("opt-result")).toContainText(/SF 2\.\d\d/);
  await expect(page.getByText("v2", { exact: true })).toBeVisible();
  // the sized bracket is analysed once more under the same load before the answer is written to the chat
  await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 150_000 });
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  await expect(page.getByText(/Sized for 147 N at safety factor ≥ 2: thickness 4 → 6\.3 mm/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/safety factor 2\.\d\d ≥ 2 under 147 N/)).toBeVisible();
  await expect(page.getByText(/confirmed on the fine mesh/).first()).toBeVisible();
});

test("design review: a part started from a template says in the Sizes tab that a check needs attention, and fixes it there", async ({ page }) => {
  await page.goto("/parts");
  await page.getByText("Motor Wheel", { exact: true }).click();                                  // opens on the Sizes tab
  await expect(page.getByText("v1", { exact: true }).first()).toBeVisible();
  const strip = page.getByTestId("review-strip");
  await expect(strip).toContainText("1 check needs attention: 1 can be fixed now");              // the centred web's overhang
  const web = page.locator("select").filter({ has: page.locator('option[value="flush"]') });       // the "Web position" parameter
  await expect(web).toHaveValue("center");
  await strip.getByTestId("strip-fix").click();
  await expect(page.getByText("v2", { exact: true }).first()).toBeVisible({ timeout: 60_000 });
  await expect(web).toHaveValue("flush");                                                         // the parameter itself changed
  await expect(strip).toHaveCount(0);
  await page.getByRole("tab", { name: "Checks" }).click();
  await expect(page.getByTestId("review-last")).toContainText(/Print orientation\s*warn\s*pass/);
  await openCheck(page, "orientation");
  await expect(page.getByTestId("check-orientation")).toContainText(/Best: \+Z up \(as modelled\) — \d+ mm² of >45° overhang/);
});

test("design review: screws set too long clash with the motor; the fix puts the standard screw back and the overlap is measured again", async ({ page }) => {
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a NEMA 17 motor mount assembly with a 4 mm plate and an 8 mm output shaft 60 mm long.");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("review-strip")).toHaveCount(0);                                  // as built: nothing to fix
  await page.getByRole("tab", { name: "Sizes" }).click();
  const screw = page.locator('input[title^="0 picks the ISO 4762 length"]');
  await screw.fill("12");
  await screw.press("Enter");
  await expect(page.getByText("v2", { exact: true }).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("review-strip")).toContainText("2 checks need attention: 1 can be fixed now");
  await page.getByTestId("strip-review").click();
  const card = page.getByTestId("review-card");
  await expect(page.getByTestId("assembly-interference")).toContainText("4 overlaps between parts");
  await expect(card.getByTestId("fix-screw")).toContainText("Motor screw length: the ISO 4762 length that fits this plate");
  await expect(card.getByTestId("nofix-interference")).toContainText("Measured again after every fix");
  await card.getByTestId("fix-all").click();
  const last = page.getByTestId("review-last");
  await expect(last).toContainText("→ v3", { timeout: 90_000 });
  await expect(last).toContainText(/Motor screw length\s*fail\s*pass/);
  await expect(last).toContainText(/Interference between parts\s*fail\s*pass/);                   // the exact boolean, run again
  await expect(page.getByTestId("assembly-interference")).toContainText("No two parts overlap");
  await expect(card.getByTestId("review-summary")).toHaveText("No warnings or failures are left.");
});
