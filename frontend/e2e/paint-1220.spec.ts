import { expect, test, type Page } from "@playwright/test";
import { pickPart } from "./helpers";

// The colour of a printed part, said or clicked (src/components/systems: Swatches in the part's panel; backend/forge/systems/paint.py).
// Real backend, real builds, no key. PAINT_SHOTS=<folder> also writes pictures.
const SLOW = { timeout: 300_000 };
const SIZES = [{ width: 1280, height: 860 }, { width: 390, height: 844 }];
const shot = async (page: Page, name: string) => { if (process.env.PAINT_SHOTS) await page.screenshot({ path: `${process.env.PAINT_SHOTS}/${name}.png` }); };
const colour = (page: Page, part: string) => page.evaluate((p) => {      // the colour a solid is drawn in, read from the scene itself
  const scene = ((document.querySelector("canvas") ?? {}) as unknown as { __forgeScene?: { traverse: (f: (o: { name: string; type: string; material?: { color: { getHexString: () => string } } }) => void) => void } }).__forgeScene;
  const seen: string[] = [];
  if (!scene) return "";
  scene.traverse((o) => { if (o.type === "Mesh" && o.name.startsWith(p)) seen.push(o.material!.color.getHexString()); });
  return seen[0] ?? "";
}, part);

test.setTimeout(900_000);

for (const s of SIZES)
  test(`${s.width} px: a colour is said or clicked, shows in the view and the lists, can be taken back, and what is bought or unknown is answered`, async ({ page }) => {
    await page.setViewportSize(s);
    await page.goto("/systems");
    await expect(page.getByTestId("say-bar")).toBeVisible(SLOW);
    const line = page.getByRole("textbox", { name: "Change it" });
    await expect.poll(() => colour(page, "wheel_l"), SLOW).not.toBe("");
    const plain = await colour(page, "deck"), moving = "f0692d";      // the wheels turn, so they wear the accent until they are given a colour

    // said
    await line.fill("make the wheels green");
    await line.press("Enter");
    await expect(page.getByTestId("say-ended")).toContainText("Left and right wheel", SLOW);
    await expect(page.getByTestId("say-ended")).toContainText("colour");
    await expect(page.getByTestId("say-ended")).toContainText("green");
    await expect.poll(() => colour(page, "wheel_l"), { timeout: 15_000 }).toBe("3fb866");
    await expect.poll(() => colour(page, "wheel_r"), { timeout: 15_000 }).toBe("3fb866");
    await expect.poll(() => colour(page, "deck"), { timeout: 15_000 }).toBe(plain);
    await shot(page, `paint-${s.width}-1-said`);

    // answered, not changed
    await line.fill("make the wheels gold");
    await line.press("Enter");
    await expect(page.getByTestId("say-why")).toContainText("orange, red, yellow, green, blue, purple, pink, white, grey, black", SLOW);
    await expect(page.getByTestId("say-ended")).not.toContainText("AI");
    await line.fill("make the motor red");
    await line.press("Enter");
    await expect(page.getByTestId("say-why")).toContainText("bought", SLOW);
    await expect.poll(() => colour(page, "wheel_l"), { timeout: 15_000 }).toBe("3fb866");

    // clicked, by keyboard
    await pickPart(page, "deck");
    const group = page.getByTestId("sys-swatches");
    await expect(group).toBeVisible();
    await expect(group.getByRole("button", { name: "Orange" })).toHaveAttribute("aria-pressed", "false");
    await group.getByRole("button", { name: "Red" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("sys-change")).toContainText("Change applied", SLOW);
    await expect(group.getByRole("button", { name: "Red" })).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => colour(page, "deck"), { timeout: 15_000 }).toBe("e0454b");
    await shot(page, `paint-${s.width}-2-clicked`);

    // the lists say it
    await page.getByTestId("sys-whole").click();
    await page.getByTestId("sys-tab-bom").click();
    await expect(page.getByTestId("sys-bom")).toContainText("PETG, red");

    // undone, and the default swatch
    await page.getByTestId("sys-undo").click();
    await expect.poll(() => colour(page, "deck"), SLOW).toBe(plain);
    await pickPart(page, "wheel_l");
    await page.getByTestId("sys-swatch-default").click();
    await expect(page.getByTestId("sys-change")).toContainText("Change applied", SLOW);
    await expect.poll(() => colour(page, "wheel_l"), { timeout: 15_000 }).toBe(moving);
    await expect.poll(() => colour(page, "wheel_r"), { timeout: 15_000 }).toBe("3fb866");
    await expect(page.getByTestId("sys-swatch-default")).toBeDisabled();
    await shot(page, `paint-${s.width}-3-default`);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  });

test("a bought part has no swatches", async ({ page }) => {
  await page.goto("/systems");
  await expect(page.getByTestId("say-bar")).toBeVisible(SLOW);
  await pickPart(page, "motor_l");
  await expect(page.getByTestId("sys-part-panel")).toBeVisible();
  await expect(page.getByTestId("sys-swatches")).toHaveCount(0);
});
