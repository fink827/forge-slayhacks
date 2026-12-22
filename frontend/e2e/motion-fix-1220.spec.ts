import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { openRun } from "./helpers";

// Run, stop, fix, run: a machine an AI model proposed, whose fault shows only in motion (backend/forge/systems/motion_fix.py)
const SLOW = { timeout: 300_000 };
const serious = async (page: Page) => (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze())
  .violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" ")}`);

for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test(`${size.width} px: one click runs the AI's arm into its screw, the next raises it, and it turns all the way round`, async ({ page }) => {
    test.setTimeout(900_000);
    await page.setViewportSize(size);
    await page.goto("/systems");
    const pill = page.getByTestId("sys-checks-pill"), check = page.getByTestId("sys-run-check"), run = page.getByTestId("sys-run");
    const open = page.getByTestId("sys-open-stopped");
    await expect(open).toContainText("An AI model designed it on 8 December 2026", SLOW);
    await open.focus();
    await page.keyboard.press("Enter");

    await expect(page.getByTestId("sys-name")).toHaveText("Motor with Arm", SLOW);
    await expect(page.getByTestId("sys-proposal")).toContainText("Recording of 8 December 2026, not a live run");
    await expect(page.getByTestId("sys-proposal")).toContainText("Proposed by Google Gemini · gemini-3.5-flash-lite");
    await expect(check).toHaveAttribute("data-status", "collision", SLOW);
    await expect(check).toContainText("Arm meets ISO 4762 M3×10 after 9.5°");
    await expect(page.getByTestId("sys-proposal-ran")).toContainText("Run, it fails: Arm meets");
    await expect(pill).toContainText("1 of 4 checks fail");
    await expect(page).toHaveURL(/run=dev_arm_90/);

    const fix = page.getByTestId("sys-fix-0");
    await expect(fix).toBeVisible(SLOW);
    await expect(fix).toContainText("Raise Arm by 3.5 mm");
    await expect(fix).toContainText("Turns all the way round, all 3 checks pass");
    await expect(page.getByTestId("sys-fix-1")).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
    expect(await serious(page)).toEqual([]);

    await fix.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("sys-change")).toContainText("Done: Raise Arm by 3.5 mm. No check fails", SLOW);
    await expect(page.getByTestId("sys-change")).toContainText("arm on motor.shaft, offset: 6 → 9.5");
    await expect(check).toHaveAttribute("data-status", "clear", SLOW);
    await expect(run).toHaveText("Pause");
    await expect(pill).toContainText("All 4 checks pass");
    await openRun(page);                                          // the run is one line until its details are asked for
    await expect(page.getByTestId("sys-run-live")).toContainText(/[1-9]\.\d\d turns/, SLOW);      // past where it stopped, and on
    await expect(page.getByTestId("sys-fix")).toHaveCount(0);

    await page.getByTestId("sys-tab-checks").click();
    await expect(page.getByTestId("sys-check-motion")).toContainText("Turned through 360° in 24 steps");
    await page.getByTestId("sys-undo").click();                   // the model as it was: its failed run is still what is known of it
    await expect(pill).toContainText("1 of 4 checks fail", SLOW);
  });
}

test("a fix that is not there is said, with what a change would have to clear; a stated size is left to the visitor", async ({ page }) => {
  test.setTimeout(600_000);
  const none = { choices: [], stated: null, tried: [{ text: "Raise Arm by 9 mm", why: "Arm would sit on 2 mm of the shaft of Motor instead of 10 mm" }], looked: 7, rebuilt: 1, finished: true, seconds: 9, failing: ["Fasteners"],
    headline: "FORGE found no single change that clears it." };
  let answer: object = none;
  await page.route("**/api/systems/motion/fix", (r) => r.fulfill({ json: answer }));
  await page.goto("/systems?run=dev_arm_90");
  const fix = page.getByTestId("sys-fix");
  await expect(fix).toContainText("FORGE found no single change that clears it.", SLOW);
  await expect(page.getByTestId("sys-fix-failing")).toContainText("It already fails Fasteners as it stands");
  await page.getByTestId("sys-fix-details").locator("summary").click();
  await expect(fix).toContainText("Raise Arm by 9 mm: no. Arm would sit on 2 mm of the shaft");
  await expect(page.getByTestId("sys-fix-0")).toHaveCount(0);

  answer = { ...none, failing: [], headline: "Only a size that is fixed would clear it.", stated: { text: "Make Arm 20 mm shorter", number: "Length: 50 → 30 mm", result: "", why: "your request says 50 mm" } };
  await page.goto("/systems?run=dev_arm_90");
  await expect(page.getByTestId("sys-fix-stated")).toContainText("Make Arm 20 mm shorter would do it (Length: 50 → 30 mm), but your request says 50 mm.", SLOW);
  await expect(page.getByTestId("sys-fix-0")).toHaveCount(0);
});
