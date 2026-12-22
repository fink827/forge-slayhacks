import { expect, test } from "@playwright/test";

// The status bar (bottom left of the 3D view) and "See it on your table" (bottom right) never overlap: at 1024 px the
// gear reduction's long verdict used to run under the button, so a click there landed on the status text.
for (const width of [1024, 1280]) {
  for (const [example, name] of [["gear_reduction", "Single-stage gear reduction"], ["robot_chassis", "Two-wheel robot base"]]) {
    test(`${width} px, ${example}: the status bar stops short of the table button`, async ({ page }) => {
      await page.setViewportSize({ width, height: 768 });
      await page.goto(`/systems?example=${example}`);
      await expect(page.getByTestId("sys-name")).toHaveText(name, { timeout: 60_000 });
      const bar = page.getByTestId("sys-summary"), button = page.getByTestId("table-open");
      await expect(bar).toBeVisible({ timeout: 60_000 });
      await expect(button).toBeVisible({ timeout: 60_000 });
      const a = (await bar.boundingBox())!, b = (await button.boundingBox())!;
      const apart = a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y;
      expect(apart, `bar ${JSON.stringify(a)} button ${JSON.stringify(b)}`).toBe(true);
      // the button is what a click at its centre reaches
      const hit = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest('[data-testid="table-open"]') !== null,
        [b.x + b.width / 2, b.y + b.height / 2]);
      expect(hit).toBe(true);
    });
  }
}
