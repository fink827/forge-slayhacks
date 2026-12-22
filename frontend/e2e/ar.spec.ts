import { expect, test } from "@playwright/test";

// AR view (roadmap #12): a shared design opens in AR Quick Look on an iPhone or iPad. A headless
// browser can't run AR, so this checks what Safari is handed: an <a rel="ar"> whose only child is an
// image and whose address serves a verified USDZ file at true size; and the hint everywhere else.
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";

test("AR view: a share link offers AR Quick Look on an iPhone and a hint with the USDZ elsewhere", async ({ page, browser }) => {
  test.setTimeout(120_000);
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByTestId("share-button").click();
  const link = page.getByTestId("share-link");
  await expect(link).toHaveValue(/\/s\/[A-Za-z0-9_-]{20,}$/);
  const url = await link.inputValue();

  // on a desktop browser: no AR control, a one-line hint and the file to download
  const desk = await browser.newContext();
  const visitor = await desk.newPage();
  await visitor.goto(url);
  await expect(visitor.getByTestId("share-name")).toHaveText("L-Bracket", { timeout: 30_000 });
  await expect(visitor.getByTestId("share-ar-hint")).toContainText("Open this link on an iPhone or iPad");
  await expect(visitor.getByTestId("share-ar")).toHaveCount(0);
  const usdz = await visitor.getByTestId("share-usdz").getAttribute("href");
  expect(usdz).toMatch(/^\/api\/share\/[A-Za-z0-9_-]{20,}\/L-Bracket\.usdz$/);
  const res = await visitor.request.get(usdz!);
  expect(res.status()).toBe(200);
  expect(res.headers()["content-type"]).toBe("model/vnd.usdz+zip");
  expect(res.headers()["content-disposition"]).toBeUndefined();
  const v = JSON.parse(res.headers()["x-forge-verification"]);
  expect(v.ok).toBe(true);
  expect(v.meters_per_unit).toBe(1);
  expect(v.size_m[0]).toBeCloseTo(0.04, 4);   // the 40 mm bracket is 0.04 m wide in the file
  const body = await res.body();
  expect(body.subarray(0, 4).toString("latin1")).toBe("PK\u0003\u0004");
  await desk.close();

  // on an iPhone: the AR Quick Look link, true size kept
  const phone = await browser.newContext({ userAgent: IPHONE, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const mobile = await phone.newPage();
  await mobile.goto(url);
  await expect(mobile.getByTestId("share-name")).toHaveText("L-Bracket", { timeout: 30_000 });
  const ar = mobile.getByTestId("share-ar");
  await expect(ar).toBeVisible();
  await expect(ar).toHaveAttribute("rel", "ar");
  await expect(ar).toHaveAttribute("href", /^\/api\/share\/[A-Za-z0-9_-]{20,}\/L-Bracket\.usdz#allowsContentScaling=0$/);
  expect(await ar.evaluate((a) => [a.children.length, a.children[0]?.tagName])).toEqual([1, "IMG"]);
  await expect(mobile.getByTestId("share-ar-hint")).toHaveCount(0);
  await phone.close();

  await page.getByTestId("share-stop").click();
});
