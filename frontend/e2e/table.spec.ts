// "See it on your table" (components/systems/OnTable.tsx, TablePage.tsx): what an iPhone is handed, the code a computer shows,
// read back here by a decoder of its own, and what is said before a link is made.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { qr } from "../src/lib/qr";

const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const ANDROID = "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";
const SLOW = { timeout: 240_000 };
// a site a phone could reach has a name: this one is this computer, under a name only this browser knows
const site = () => `http://forge.test:${new URL(test.info().project.use.baseURL!).port}`;
test.use({ launchOptions: { args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--host-resolver-rules=MAP forge.test 127.0.0.1"] } });

// ---- a QR reader written from the standard, sharing nothing with lib/qr.ts but the standard
const BLOCKS: Record<number, [number, number[]]> = {      // level M: error-correction bytes a block, data bytes of each block
  1: [10, [16]], 2: [16, [28]], 3: [26, [44]], 4: [18, [32, 32]], 5: [24, [43, 43]], 6: [16, [27, 27, 27, 27]], 7: [18, [31, 31, 31, 31]],
  8: [22, [38, 38, 39, 39]], 9: [22, [36, 36, 36, 37, 37]], 10: [26, [43, 43, 43, 43, 44]] };
function times(a: number, b: number): number {            // in GF(256), by shifting
  let p = 0;
  for (; b; b >>= 1) { if (b & 1) p ^= a; a = (a << 1) ^ (a & 0x80 ? 0x11d : 0); }
  return p;
}
function decode(m: boolean[][]): string {
  const must = (ok: boolean, what: string) => { if (!ok) throw new Error(`The code is wrong: ${what}`); };
  const n = m.length, v = (n - 17) / 4, at = (r: number, c: number) => Number(m[r][c]);
  // the corners, the timing lines
  for (const [r0, c0] of [[0, 0], [0, n - 7], [n - 7, 0]]) for (let r = 0; r < 7; r++) for (let c = 0; c < 7; c++) {
    const ring = Math.min(r, c, 6 - r, 6 - c);
    must(at(r0 + r, c0 + c) === (ring === 1 ? 0 : 1), "a corner square");
  }
  for (let i = 8; i < n - 8; i++) must(at(6, i) === 1 - (i % 2) && at(i, 6) === 1 - (i % 2), "the timing lines");
  // the format, at both places: 15 bits, most significant first
  const one = [[8, 0], [8, 1], [8, 2], [8, 3], [8, 4], [8, 5], [8, 7], [8, 8], [7, 8], [5, 8], [4, 8], [3, 8], [2, 8], [1, 8], [0, 8]];
  const two = [...Array.from({ length: 7 }, (_, i) => [n - 1 - i, 8]), ...Array.from({ length: 8 }, (_, i) => [8, n - 8 + i])];
  const word = (p: number[][]) => p.reduce((x, [r, c]) => x * 2 + at(r, c), 0);
  must(word(one) === word(two), "the format is there twice");
  const format = word(one) ^ 0b101010000010010;
  let rest = format;
  for (let i = 14; i >= 10; i--) if (rest & (1 << i)) rest ^= 0b10100110111 << (i - 10);
  must(rest === 0, "the format's own check");
  must(format >> 13 === 0, "level M");
  const mask = (format >> 10) & 7;
  const on = [(i: number, j: number) => (i + j) % 2, (i: number) => i % 2, (_: number, j: number) => j % 3, (i: number, j: number) => (i + j) % 3,
    (i: number, j: number) => (Math.floor(i / 2) + Math.floor(j / 3)) % 2, (i: number, j: number) => ((i * j) % 2) + ((i * j) % 3),
    (i: number, j: number) => (((i * j) % 2) + ((i * j) % 3)) % 2, (i: number, j: number) => (((i + j) % 2) + ((i * j) % 3)) % 2][mask];
  const centres: Record<number, number[]> = { 1: [], 2: [18], 3: [22], 4: [26], 5: [30], 6: [34], 7: [22, 38], 8: [24, 42], 9: [26, 46], 10: [28, 50] };
  const marks = [6, ...centres[v]].flatMap((r) => [6, ...centres[v]].map((c) => [r, c])).filter(([r, c]) => v > 1 && !(r === 6 && c === 6) && !(r === 6 && c === n - 7) && !(r === n - 7 && c === 6));
  const free = (r: number, c: number) => !(r === 6 || c === 6 || (r < 9 && c < 9) || (r < 9 && c >= n - 8) || (r >= n - 8 && c < 9)
    || (v >= 7 && ((r < 6 && c >= n - 11) || (c < 6 && r >= n - 11))) || marks.some(([a, b]) => Math.abs(a - r) < 3 && Math.abs(b - c) < 3));
  const bits: number[] = [];
  let up = true;
  for (let c = n - 1; c > 0; c -= 2, up = !up) {
    if (c === 6) c--;
    for (let i = 0; i < n; i++) for (const x of [c, c - 1]) { const r = up ? n - 1 - i : i; if (free(r, x)) bits.push(at(r, x) ^ Number(on(r, x) === 0)); }
  }
  const [ec, sizes] = BLOCKS[v], bytes: number[] = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(bits.slice(i, i + 8).reduce((a, b) => a * 2 + b, 0));
  must(bytes.length === sizes.reduce((a, b) => a + b + ec, 0), "the size of the version");
  const blocks: number[][] = sizes.map(() => []);
  let k = 0;
  for (let i = 0; i < Math.max(...sizes); i++) sizes.forEach((s, b) => { if (i < s) blocks[b].push(bytes[k++]); });
  for (let i = 0; i < ec; i++) blocks.forEach((b) => b.push(bytes[k++]));
  for (const b of blocks) for (let i = 0, x = 1; i < ec; i++, x = times(x, 2)) must(b.reduce((s, y) => times(s, x) ^ y, 0) === 0, "the error correction");
  const data = blocks.flatMap((b, i) => b.slice(0, sizes[i])).flatMap((b) => [...b.toString(2).padStart(8, "0")].map(Number));
  const take = (count: number) => data.splice(0, count).reduce((a, b) => a * 2 + b, 0);
  must(take(4) === 4, "bytes");
  const length = take(v > 9 ? 16 : 8);
  return new TextDecoder().decode(Uint8Array.from({ length }, () => take(8)));
}
/** The code on screen, read from its picture. */
async function scan(page: Page): Promise<string> {
  const svg = page.getByTestId("qr").locator("svg");
  await expect(svg).toBeVisible(SLOW);
  const n = Number((await svg.getAttribute("viewBox"))!.split(" ")[2]);
  const png = (await svg.screenshot()).toString("base64");
  const rows = await page.evaluate(async ([src, n]) => {
    const im = new Image(); im.src = `data:image/png;base64,${src}`; await im.decode();
    const c = document.createElement("canvas"); c.width = im.width; c.height = im.height;
    const g = c.getContext("2d")!; g.drawImage(im, 0, 0);
    const s = im.width / (n as number);
    return Array.from({ length: n as number }, (_, r) => Array.from({ length: n as number }, (_, x) => g.getImageData(Math.floor((x + 0.5) * s), Math.floor((r + 0.5) * s), 1, 1).data[0] < 128));
  }, [png, n] as const);
  // four light squares on every side
  for (let i = 0; i < n; i++) for (const b of [4, n - 5]) for (const o of [0, 1, 2, 3]) { const e = b === 4 ? o : n - 1 - o; if (rows[e][i] || rows[i][e]) throw new Error(`The code has no light border: ${n} squares, ${e} ${i}`); }
  return decode(rows.slice(4, -4).map((r) => r.slice(4, -4)));
}
const open = async (page: Page, at: string) => { await page.goto(`${site()}${at}`); await expect(page.getByTestId("sys-checks-pill")).toBeVisible(SLOW); };
const phone = (browser: Browser, userAgent: string) => browser.newContext({ userAgent, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
const axe = async (page: Page) => expect((await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze()).violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);

test("the QR code says what it was given, in every size it comes in", () => {
  const seen = new Set<number>();
  for (let n = 1; n <= 213; n++) {
    const text = `https://forge.example/table?share=${"aZ9_-é"[n % 5]}`.slice(0, n).padEnd(n, "k7Q-");
    const m = qr(text);
    seen.add((m.length - 17) / 4);
    expect(decode(m)).toBe(text);
  }
  expect([...seen].sort((a, b) => a - b)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
  expect(decode(qr("grün ✓"))).toBe("grün ✓");
  expect(() => qr("x".repeat(214))).toThrow(/too long/);
});

test("a computer: an example's code needs no link; a machine of one's own is told what a link means first; a phone opens both", async ({ page, browser }) => {
  test.setTimeout(900_000);
  const links: string[] = [];
  page.on("request", (r) => { if (r.url().includes("/table/link")) links.push(r.method()); });
  await page.setViewportSize({ width: 1211, height: 760 });
  await open(page, "/systems?example=robot_chassis");
  await page.getByTestId("table-open").click();
  const box = page.getByTestId("phone-dialog");
  expect(await scan(page)).toBe(`${site()}/table?example=robot_chassis`);
  await expect(box.getByTestId("table-facts")).toContainText("17 × 16 × 9 cm.", SLOW);
  await expect(box.getByTestId("table-facts")).toContainText("0.08 m/s here. It is designed for 0.3 m/s");
  await axe(page);
  await page.keyboard.press("Escape");
  await expect(box).toHaveCount(0);
  await expect(page.getByTestId("table-open")).toBeFocused();

  // the same box from the steps to build it
  await page.getByTestId("sys-guide").click();
  await page.getByTestId("guide-phone").click();
  await expect(box).toContainText("the steps to build it");
  expect(await scan(page)).toBe(`${site()}/table?example=robot_chassis`);
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("guide")).toBeVisible();      // Escape closed the box, not the steps
  await page.getByTestId("guide-close").click();

  // changed: it is nowhere but here
  const line = page.getByRole("textbox", { name: "Change it" });
  await line.fill("left wheel 100");
  await line.press("Enter");
  await expect(page.getByTestId("sys-unsaved")).toBeVisible(SLOW);
  await page.getByTestId("table-open").click();
  await expect(box.getByTestId("phone-before")).toContainText("Anyone who has the link can open it.");
  await expect(box.getByTestId("phone-before")).toContainText("nothing about you, and it can be deleted after 60 days");
  await expect(box.getByTestId("qr")).toHaveCount(0);
  expect(links).toEqual([]);
  await box.getByTestId("phone-make").click();
  const url = await scan(page);
  expect(url).toMatch(/^http:\/\/forge\.test:\d+\/table\?share=[A-Za-z0-9_-]{20,}$/);
  expect(links).toEqual(["POST"]);

  // an iPhone with that address
  const ios = await phone(browser, IPHONE), p = await ios.newPage();
  await p.goto(url);
  const ar = p.getByTestId("table-page-ar");
  await expect(ar).toBeVisible(SLOW);
  expect((await ar.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  expect(await ar.evaluate((a) => [a.getAttribute("rel"), a.childElementCount, a.firstElementChild!.tagName])).toEqual(["ar", 1, "IMG"]);
  const href = (await ar.getAttribute("href"))!;
  expect(href).toMatch(/^\/api\/systems\/share\/[A-Za-z0-9_-]+\/Two-wheel-robot-base\.usdz#allowsContentScaling=0$/);
  const file = await p.request.get(href.split("#")[0]);
  expect(file.headers()["content-type"]).toBe("model/vnd.usdz+zip");
  expect(file.headers()["content-disposition"]).toBeUndefined();
  const v = JSON.parse(file.headers()["x-forge-verification"]);
  expect([v.ok, v.turning, v.end_to_start_mm < 0.02, Math.abs(v.lowest_mm) < 0.01]).toEqual([true, 2, true, true]);
  expect(v.size_mm[2]).toBeGreaterThan(94);      // the wheels of the change, not the example's
  expect(await p.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await axe(p);
  await p.getByTestId("table-page-guide").click();
  await expect(p.getByTestId("guide")).toBeVisible(SLOW);
  await expect(p.getByTestId("guide-phone")).toHaveCount(0);       // it is on the phone already
  await ios.close();
});

test("a phone: one press on the machine page goes to AR, on an iPhone and on Android", async ({ browser }) => {
  test.setTimeout(600_000);
  for (const [agent, id, want] of [[IPHONE, "table-ar", /\/api\/systems\/table\/example\/gripper\/Two-finger-gripper\.usdz#allowsContentScaling=0$/],
                                   [ANDROID, "table-scene", /^intent:\/\/arvr\.google\.com\/scene-viewer\/1\.2\?file=.*Two-finger-gripper\.glb.*mode=ar_preferred.*resizable=false.*browser_fallback_url=/]] as const) {
    const c = await phone(browser, agent), p = await c.newPage();
    await p.addInitScript(() => document.addEventListener("click", (e) => {      // this browser has no AR: the press is noted and stopped there
      const a = (e.target as Element).closest?.("a"); const h = a?.getAttribute("href") ?? "";
      if (h.startsWith("intent:") || h.includes(".usdz")) { e.preventDefault(); ((window as unknown as { went: string[] }).went ??= []).push(h); } }, true));
    await open(p, "/systems?example=gripper");
    const b = p.getByTestId("table-open");
    expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await b.click();
    await expect.poll(() => p.evaluate(() => (window as unknown as { went?: string[] }).went?.length ?? 0), SLOW).toBe(1);
    expect((await p.evaluate(() => (window as unknown as { went: string[] }).went))[0]).toMatch(want);
    await b.click();
    expect(await p.evaluate(() => (window as unknown as { went: string[] }).went.length)).toBe(2);    // again, without asking the server
    await expect(p.getByTestId(id)).toHaveCount(1);
    await expect(p.getByTestId("phone-dialog")).toHaveCount(0);
    await c.close();
  }
});

test("a page only this computer can open says so instead of showing a code", async ({ page }) => {
  test.setTimeout(400_000);
  await page.goto("/systems?example=robot_chassis");
  await expect(page.getByTestId("sys-checks-pill")).toBeVisible(SLOW);
  await page.getByTestId("table-open").click();
  await expect(page.getByTestId("phone-here")).toContainText("on your computer only");
  await expect(page.getByTestId("qr")).toHaveCount(0);
});
