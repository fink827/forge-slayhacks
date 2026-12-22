import { expect, test, type Page } from "@playwright/test";

// The real-world proof on the front page: the shelf bracket FORGE designed, printed on a 3D printer and loaded to 13 lb.
// What it says is limited to what was seen (PRINT_THIS/evidence/LOG.md): one test, so no claim about the safety factor.
const SIZES = [{ name: "1440 × 900", width: 1440, height: 900 }, { name: "390 × 844", width: 390, height: 844 }];

const held = (page: Page) => page.getByTestId("home-held");

for (const size of SIZES) {
  test(`${size.name}: the proof is below the first screen, says what was seen and what it does not show`, async ({ page }) => {
    await page.setViewportSize({ width: size.width, height: size.height });
    await page.goto("/");
    await expect(page.getByTestId("home-tour")).toBeVisible();
    // the first screen is as it was: the proof is further down
    const top = (await page.getByRole("heading", { name: "We printed one. It held 13 lb." }).boundingBox())!.y + (await page.evaluate(() => window.scrollY));
    expect(top, "the proof starts below the first screen").toBeGreaterThan(size.height);
    await held(page).scrollIntoViewIfNeeded();
    const words = (await held(page).innerText()).replace(/\s+/g, " ");
    for (const must of ["checked it for 5 kg", "3D printer", "PLA", "13 lb (5.9 kg)", "about a minute", "one test of one bracket", "doesn’t prove FORGE’s safety factor", "PETG", "weaker across their layers"]) {
      expect(words, must).toContain(must);
    }
    for (const never of [/fail/i, /borrow/i, /attempt/i, /\bsafe\b/i]) expect(words).not.toMatch(never);
    // the picture arrived, is described, and sits inside the screen
    const img = held(page).getByRole("img");
    await expect(img).toHaveAttribute("alt", /orange 3D-printed shelf bracket/);
    await expect.poll(() => img.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth)).toBeGreaterThan(0);
    const b = (await img.boundingBox())!;
    expect(b.x).toBeGreaterThanOrEqual(0);
    expect(b.x + b.width).toBeLessThanOrEqual(size.width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), "no sideways scroll").toBeLessThanOrEqual(0);
    // the demo video link is on the page
    await expect(page.getByTestId("home-demo-video")).toHaveCount(1);
    await page.screenshot({ path: process.env.PROOF_SHOTS ? `${process.env.PROOF_SHOTS}/${size.width}-proof.png` : undefined });
  });
}

test("the footer no longer says nothing has been built, and the picture carries no metadata", async ({ page, request }) => {
  await page.goto("/");
  const foot = page.locator("footer");
  await expect(foot).toContainText("Only the shelf bracket above was load-tested, once.");
  await expect(foot).not.toContainText("None of these machines has been built");
  const bytes = (await (await request.get("/home/proof-bracket.webp")).body()).toString("latin1");
  expect(bytes.startsWith("RIFF")).toBe(true);
  for (const tag of ["EXIF", "Exif", "XMP", "GPS", "ICCP"]) expect(bytes, `no ${tag} chunk`).not.toContain(tag);
});
