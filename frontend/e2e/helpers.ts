// Shared helpers for the e2e specs.
import type { Page } from "@playwright/test";

export async function cyanPixels(page: Page) {
  return page.evaluate(() => {
    const c = document.querySelector("canvas") as HTMLCanvasElement;
    const o = document.createElement("canvas");
    o.width = c.width; o.height = c.height;
    const ctx = o.getContext("2d")!;
    ctx.drawImage(c, 0, 0);
    const d = ctx.getImageData(0, 0, o.width, o.height).data;
    let n = 0;
    for (let i = 0; i < d.length; i += 4) if (d[i + 2] - d[i] > 60 && d[i + 1] - d[i] > 40) n++;
    return n;
  });
}

/** Pixels in the viewport that are clearly orange — the colour of a generated (topology-optimised) mesh. */
export async function orangePixels(page: Page) {
  return page.evaluate(() => {
    const c = document.querySelector("canvas") as HTMLCanvasElement;
    const o = document.createElement("canvas");
    o.width = c.width; o.height = c.height;
    const ctx = o.getContext("2d")!;
    ctx.drawImage(c, 0, 0);
    const d = ctx.getImageData(0, 0, o.width, o.height).data;
    let n = 0;
    for (let i = 0; i < d.length; i += 4) if (d[i] > 120 && d[i] - d[i + 2] > 70 && d[i] - d[i + 1] > 25 && d[i + 1] > d[i + 2]) n++;
    return n;
  });
}

/** Open the "Details" of a system check's card (Checks tab of /systems): since 2026-12-16 a card opens with one plain
 *  sentence, and its full text, formula and assumptions sit under Details. */
export async function openSysCheck(page: Page, id: string) {
  const d = page.getByTestId(`sys-check-details-${id}`);
  if ((await d.getAttribute("open")) === null) await d.locator("summary").click();
}

/** The same for a single part's engineering check (Checks tab). */
export async function openCheck(page: Page, id: string) {
  const d = page.getByTestId(`check-details-${id}`);
  if ((await d.getAttribute("open")) === null) await d.locator("summary").click();
}

/** Picks a part of the machine on screen from its list, which is under "Parts" in the panel. */
export async function pickPart(page: Page, id: string) {
  await page.getByTestId("sys-tab-bom").click();
  await page.getByTestId(`sys-part-${id}`).click();
}

/** Opens what the line about the running machine folds away. */
export async function openRun(page: Page) {
  const more = page.getByTestId("sys-run-more");
  await more.waitFor();
  if (await more.getAttribute("aria-expanded") !== "true") await more.click();
}
