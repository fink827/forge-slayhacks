import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// A tested fix at a warning of the build (backend/forge/systems/warn_fix.py): the robot base's wheels are too weak at the flat of their bore.
// "Find a fix" asks the server, which builds and checks each change in full; one click makes it as an ordinary change; undo takes it back.
const SLOW = { timeout: 300_000 };
const serious = async (page: Page) => (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze())
  .violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" ")}`);

for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test(`${size.width} px: the weak flat of the wheels gets a tested fix in one click, and undo takes it back`, async ({ page }) => {
    test.setTimeout(900_000);
    await page.setViewportSize(size);
    await page.goto("/systems");
    await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", { timeout: 60_000 });
    const pill = page.getByTestId("sys-checks-pill");
    await expect(pill).toContainText("8 of 9 checks pass, 1 warning");

    const find = page.getByTestId("sys-warnfix-find-flat_torque");
    await expect(find).toBeVisible();
    await expect(find).toHaveText(/Find a fix/);
    await find.focus();
    await page.keyboard.press("Enter");
    const first = page.getByTestId("sys-warnfix-flat_torque-0");
    await expect(first).toBeVisible(SLOW);
    await expect(first).toBeFocused();                                   // the answer takes the keyboard to the first fix
    await expect(first).toContainText("Make both wheels");
    await expect(first).toContainText(/Safety factor 0\.41 → \d/);
    await expect(first).toContainText("all 9 checks pass");
    await expect(page.getByTestId("sys-warnfix-note")).toContainText("first-order estimate");
    await expect(page.getByTestId("sys-warnfix-note")).toContainText("no AI");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(await serious(page)).toEqual([]);
    await page.screenshot({ path: `${process.env.FORGE_SHOTS ?? "/tmp"}/warn-fix-${size.width}-found.png` });

    await page.keyboard.press("Enter");                                  // one click, from the keyboard
    const card = page.getByTestId("sys-change");
    await expect(card).toContainText("Done: Make both wheels", SLOW);
    await expect(card).toContainText("wheel_l.material: PETG →");
    await expect(card).toContainText("wheel_r.material: PETG →");
    await expect(pill).toContainText("All 9 checks pass", SLOW);
    await expect(page.getByTestId("sys-warnfix-find-flat_torque")).toHaveCount(0);
    await page.screenshot({ path: `${process.env.FORGE_SHOTS ?? "/tmp"}/warn-fix-${size.width}-done.png` });

    await page.getByTestId("sys-undo").click();                          // both wheels back in one step
    await expect(pill).toContainText("8 of 9 checks pass, 1 warning", SLOW);
    await expect(page.getByTestId("sys-warnfix-find-flat_torque")).toBeVisible();

    // the same button in the list of all checks
    await page.getByTestId("sys-tab-checks").click();
    await expect(page.getByTestId("sys-warnfix-find-flat_torque")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  });
}

test("a fix that does not exist is said in plain words, and not offered", async ({ page }) => {
  test.setTimeout(300_000);
  await page.route("**/api/systems/warnings/fix", (r) => r.fulfill({ json: {
    check: "flat_torque", title: "Torque through the flats", headline: "FORGE found no change that clears it.", choices: [], tried: [{ text: "Make both wheels brass", why: "Fasteners would get worse" }],
    none: "No material FORGE has is strong enough for this flat. A metal hub or a clamping hub pinned or screwed to the part would be needed, and FORGE has no such part to add.",
    rebuilt: 1, finished: true, seconds: 12, estimate: true } }));
  await page.goto("/systems");
  await expect(page.getByTestId("sys-name")).toHaveText("Two-wheel robot base", { timeout: 60_000 });
  await page.getByTestId("sys-warnfix-find-flat_torque").click();
  await expect(page.getByTestId("sys-warnfix-headline")).toHaveText("FORGE found no change that clears it.");
  await expect(page.getByTestId("sys-warnfix-none")).toContainText("FORGE has no such part to add");
  await expect(page.getByTestId("sys-warnfix-flat_torque-0")).toHaveCount(0);
});
