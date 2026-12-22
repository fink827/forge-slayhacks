import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";

// What a shared machine looks like where its link is pasted, the picture to keep, and the one share button. Real backend and
// CAD kernel. SHARE_SHOTS=<folder> also keeps the screenshots and the pictures, to be looked at.
const SHOTS = process.env.SHARE_SHOTS;
const keep = async (name: string, data: Buffer) => { if (SHOTS) await writeFile(`${SHOTS}/${name}`, data); };
const shot = async (page: Page, name: string) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

/** A picture's width and height, from its own first bytes. */
function size(b: Buffer): [number, number] {
  if (b.readUInt32BE(0) === 0x89504e47) return [b.readUInt32BE(16), b.readUInt32BE(20)];
  for (let i = 2; i < b.length;) {
    const marker = b[i + 1];
    if (marker >= 0xc0 && marker <= 0xc3) return [b.readUInt16BE(i + 7), b.readUInt16BE(i + 5)];
    i += 2 + b.readUInt16BE(i + 2);
  }
  throw new Error("not a PNG or JPEG");
}

async function tags(request: APIRequestContext, path: string) {
  const html = await (await request.get(path, { timeout: 120_000 })).text();
  const head = html.slice(0, html.indexOf("</head>"));
  const meta = (name: string) => new RegExp(`<meta (?:property|name)="${name}" content="([^"]*)"`).exec(head)?.[1]?.replace(/&amp;/g, "&").replace(/&#x27;/g, "'").replace(/&quot;/g, '"');
  return { title: meta("og:title"), description: meta("og:description"), image: meta("og:image"), card: meta("twitter:card"), twitter: meta("twitter:title") };
}

async function picture(request: APIRequestContext, address: string) {
  const u = new URL(address);
  const res = await request.get(u.pathname + u.search, { timeout: 180_000, maxRedirects: 0 });
  expect(res.status(), address).toBe(200);
  return { type: res.headers()["content-type"], body: await res.body() };
}

async function saved(page: Page, name: string) {
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Save a picture" }).first().click()]);
  expect(download.suggestedFilename()).toMatch(/^[a-z0-9-]+-forge\.png$/);
  const body = await readFile(await download.path());
  await keep(name, body);
  return body;
}

/** How many pixels of a PNG are near a colour. */
const near = (page: Page, png: Buffer, rgb: [number, number, number]) => page.evaluate(async ([data, want]) => {
  const image = await createImageBitmap(await (await fetch(`data:image/png;base64,${data}`)).blob());
  const c = new OffscreenCanvas(image.width, image.height).getContext("2d")!;
  c.drawImage(image, 0, 0);
  const p = c.getImageData(0, 0, image.width, image.height).data;
  let n = 0;
  for (let i = 0; i < p.length; i += 4) {
    const [r, g, b] = [p[i], p[i + 1], p[i + 2]], k = Math.max(r, g, b) / Math.max(...(want as number[]));
    if (k > 0.45 && Math.abs(r - k * (want as number[])[0]) < 30 && Math.abs(g - k * (want as number[])[1]) < 30 && Math.abs(b - k * (want as number[])[2]) < 30) n++;
  }
  return n;
}, [png.toString("base64"), rgb] as const);

const ORANGE: [number, number, number] = [240, 105, 45], BLUE: [number, number, number] = [61, 125, 232];

async function open(page: Page, address: string) {
  await page.goto(address);
  await expect(page.getByTestId("sys-checks-pill")).toContainText("checks", { timeout: 180_000 });
  await expect(page.locator("canvas")).toBeVisible();
  await page.waitForFunction(() => !!(document.querySelector("canvas") as HTMLCanvasElement & { __forgeScene?: unknown }).__forgeScene);
}

test("every page's link has a title, a text and a 1200 × 630 picture of its own", async ({ request }) => {
  test.setTimeout(300_000);
  const want: [string, RegExp, RegExp][] = [
    ["/", /FORGE/, /\/opengraph-image/],
    ["/made", /our own AI/, /\/og\/made\.jpg$/],
    ["/how-it-learned", /learns/, /\/og\/how-it-learned\.jpg$/],
    ["/systems", /built and checked/, /\/og\/machine\.jpg$/],
    ["/systems?made=p04", /Two-finger gripper/, /\/og\/made-p04\.jpg$/],
    ["/systems?example=gear_reduction", /gear reduction/, /\/og\/gear_reduction\.jpg$/],
    ["/table?example=gripper", /gripper/i, /\/og\/gripper\.jpg$/],
  ];
  for (const [path, title, image] of want) {
    const t = await tags(request, path);
    expect(t.title, path).toMatch(title);
    expect(t.image, path).toMatch(/^https?:\/\//);
    expect(t.image, path).toMatch(image);
    expect(t.card, path).toBe("summary_large_image");
    expect(t.twitter, path).toBeTruthy();
    const p = await picture(request, t.image!);
    expect(size(p.body), path).toEqual([1200, 630]);
  }
  // a made machine's text: its sentence, its checks with the warning named, and who did what
  const made = await tags(request, "/systems?made=p04");
  expect(made.description).toContain("gripper w/ two fingers");
  expect(made.description).toContain("1 warns: torque through the flats");
  expect(made.description).toMatch(/AI model; ordinary code built it in CAD and checked it/);
});

test("Share: the link has a preview of the real machine, and one button copies or shares it", async ({ page, request, browser }) => {
  test.setTimeout(600_000);
  await page.addInitScript(() => Object.defineProperty(navigator, "share", { value: undefined, configurable: true }));
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.setViewportSize({ width: 1211, height: 908 });
  await open(page, "/systems?example=robot_chassis");
  await page.getByTestId("sys-save").click();
  await page.getByTestId("sys-share").click({ timeout: 120_000 });
  const card = page.getByTestId("sys-link");
  await expect(card).toBeInViewport();
  const url = await page.getByTestId("sys-link-url").inputValue();
  await card.getByRole("button", { name: "Copy link" }).click();
  await expect(page.getByTestId("sys-link-said")).toHaveText("Link copied.");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(url);
  expect((await new AxeBuilder({ page }).include("[data-testid=sys-link]").analyze()).violations).toEqual([]);
  await shot(page, "share-card-1211");

  const u = new URL(url), t = await tags(request, u.pathname + u.search);
  expect(t.title).toBe("Two-wheel robot base");
  expect(t.description).toContain("25 parts, 170 × 160 × 90 mm");
  expect(t.description).toMatch(/8 of 9 checks pass, 1 warns/);
  expect(t.image).toMatch(/\/api\/systems\/share\/[\w-]+\/preview\?v=\d+$/);
  // the first request may find the picture still being drawn: the machine's figures stand in, never cached, and a later one has it
  const at = new URL(t.image!);
  let body: Buffer = Buffer.alloc(0);
  await expect(async () => {
    const res = await request.get(at.pathname + at.search, { maxRedirects: 0, timeout: 30_000 });
    expect(res.status()).toBe(200);
    expect(res.headers()["cache-control"]).toContain("max-age");      // the drawing itself, not the card of words
    body = await res.body();
    // the figures stand in while it is drawn, and the text names the warnings once it is
    expect((await tags(request, u.pathname + u.search)).description).toContain("1 warns: torque through the flats");
  }).toPass({ timeout: 240_000, intervals: [3000] });
  expect(size(body)).toEqual([1200, 630]);
  await keep("preview-shared-robot.jpg", body);

  // with a share sheet: the link and the picture, from one press
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  await phone.addInitScript(() => {
    Object.defineProperty(navigator, "canShare", { value: () => true, configurable: true });
    Object.defineProperty(navigator, "share", { configurable: true, value: async (d: ShareData) => {
      const f = d.files?.[0];
      (window as unknown as { shared: unknown }).shared = { title: d.title, text: d.text, url: d.url, file: f && { name: f.name, type: f.type, size: f.size } };
    } });
  });
  const small = await phone.newPage();
  await open(small, `/systems?example=gripper`);
  await small.getByTestId("sys-save").click();
  await small.getByTestId("sys-share").click({ timeout: 120_000 });
  const button = small.getByRole("button", { name: "Share link and picture" });
  await expect(button).toBeVisible();
  expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(30);
  await shot(small, "share-card-390");
  await button.click();
  const got = await small.waitForFunction(() => (window as unknown as { shared?: unknown }).shared).then((h) => h.jsonValue()) as { title: string; text: string; file: { name: string; type: string; size: number } };
  expect(got.title).toBe("Two-finger gripper");
  expect(got.text).toContain("/systems?share=");
  expect(got.file.type).toBe("image/png");
  expect(got.file.name).toBe("two-finger-gripper-forge.png");
  expect(got.file.size).toBeGreaterThan(50_000);

  // the link withdrawn: its picture and its figures are gone
  await small.getByTestId("sys-share-stop").click();
  await expect(small.getByTestId("sys-link")).toHaveCount(0);
  await phone.close();
});

test("Save a picture: the machine as it is turned, whole, taken apart, and in its colours", async ({ page, request }) => {
  test.setTimeout(600_000);
  await page.setViewportSize({ width: 1211, height: 908 });
  await open(page, "/systems?made=p04");
  await shot(page, "picture-button-1211");
  const canvas = () => page.evaluate(() => { const c = document.querySelector("canvas")!; return [c.width, c.height]; });
  let before = await canvas();                     // once the page around it has settled
  await expect(async () => { const was = before; await page.waitForTimeout(700); before = await canvas(); expect(before).toEqual(was); }).toPass({ timeout: 20_000 });
  const whole = await saved(page, "poster-made-gripper.png");
  expect(size(whole)[0]).toBe(1600);
  expect(await near(page, whole, ORANGE)).toBeGreaterThan(8000);
  expect(await canvas()).toEqual(before);          // the view is as it was

  await page.getByTestId("sys-explode").fill("1");
  const apart = await saved(page, "poster-made-gripper-apart.png");
  expect(apart.equals(whole)).toBe(false);
  expect(await near(page, apart, ORANGE)).toBeGreaterThan(5000);

  // a part in a colour: made through the API, seen through its share link
  const api = { "X-Forge-Client": "share-1220-spec-colour-workspace" };
  const spec = (await (await request.get("/api/systems/examples")).json()).examples[0].spec;
  const deck = spec.parts.find((p: { id: string }) => p.id === "deck");
  deck.color = "blue";
  const made = await (await request.post("/api/systems/saved", { headers: api, data: { spec }, timeout: 180_000 })).json();
  const { token } = await (await request.post(`/api/systems/saved/${made.system.id}/share`, { headers: api })).json();
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, `/systems?share=${token}`);
  await expect(page.getByRole("button", { name: "Save a picture" }).first()).toBeInViewport();
  // the words that say it is a shared view stay clear of the buttons beside them
  const words = (await page.getByTestId("sys-shared-view").boundingBox())!, next = (await page.getByTestId("sys-new-button").boundingBox())!;
  expect(words.x + words.width).toBeLessThanOrEqual(next.x);
  await shot(page, "picture-button-390");
  const blue = await saved(page, "poster-colour-robot-390.png");
  expect(size(blue)[0]).toBe(1600);
  expect(await near(page, blue, BLUE)).toBeGreaterThan(8000);
});

// ---------------------------------------------------------------------------------------------- the machines of the wall move
const { machines: wall } = JSON.parse(readFileSync(path.join(__dirname, "../src/data/made-machines.json"), "utf8")) as { machines: { id: string; moves: string | null }[] };
const turns = wall.find((m) => m.moves === "turns")!, still = wall.find((m) => !m.moves)!;
/** How far the machine on the one canvas has moved, and whether its clock runs. */
const moved = (page: Page) => page.getByTestId("made-canvas").evaluate((c) => (c as HTMLCanvasElement & { __forgeStage: { state: { id: string; value: number; running: boolean } } }).__forgeStage.state);
const middle = (page: Page, id: string) => page.locator(`[data-id="${id}"] [data-slot]`).evaluate((el) => el.scrollIntoView({ block: "center" }));

test("on a phone the machine in the middle of the screen moves, one at a time, and nothing is fetched before a scroll", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await context.newPage(), fetched: string[] = [], errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => { const p = new URL(r.url()).pathname; if (p.endsWith(".bin") || p.startsWith("/api/systems/made/")) fetched.push(p); });
  await page.goto("/made");
  await page.waitForTimeout(1500);
  expect(fetched).toEqual([]);
  await expect(page.locator("canvas")).toHaveCount(0);

  await middle(page, turns.id);
  await expect(page.locator(`[data-id="${turns.id}"] [data-slot]`)).toHaveAttribute("data-live", "true", { timeout: 30_000 });
  await expect(page.locator("canvas")).toHaveCount(1);
  await expect.poll(async () => (await moved(page)).value).toBeGreaterThan(30);       // degrees of its motor's shaft
  await shot(page, "wall-phone");

  // one with nothing that moves takes its place: turned a little, its parts where they are
  await middle(page, still.id);
  await expect(page.locator(`[data-id="${still.id}"] [data-slot]`)).toHaveAttribute("data-live", "true", { timeout: 30_000 });
  await expect(page.locator("canvas")).toHaveCount(1);
  expect((await moved(page)).id).toBe(still.id);
  expect(fetched.filter((p) => p.startsWith("/api/")), "scrolling past asks the server to build nothing").toEqual([]);

  // the middle of the screen is between machines, or above the first: nothing moves
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(800);
  const up = await page.locator("[data-slot]").first().evaluate((el) => el.getBoundingClientRect().top > window.innerHeight * 0.55);
  if (up) await expect(page.locator("canvas")).toHaveCount(0);
  expect(errors).toEqual([]);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await middle(page, turns.id);
  await page.waitForTimeout(1200);
  await expect(page.locator("canvas")).toHaveCount(0);
  await context.close();
});

test("the moving machine starts exactly where its picture stands", async ({ page }) => {
  await page.setViewportSize({ width: 1211, height: 908 });
  await page.goto("/made");
  for (const id of [turns.id, still.id, "p04"].filter((x) => wall.some((m) => m.id === x))) {
    const slot = page.locator(`[data-id="${id}"] [data-slot]`);
    await slot.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await expect.poll(() => slot.locator("img").evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth)).toBe(960);
    await page.mouse.move(2, 2);
    const before = await slot.screenshot();
    await slot.hover();
    await expect(slot).toHaveAttribute("data-live", "true", { timeout: 30_000 });
    // held at its first frame, the canvas is compared with the picture it replaced
    await page.getByTestId("made-canvas").evaluate((c) => {
      const s = (c as HTMLCanvasElement & { __forgeStage: { pause(): void; again(): void; draw(): void } }).__forgeStage;
      s.pause(); s.again(); s.draw();
    });
    const after = await slot.screenshot();
    await keep(`first-frame-${id}-picture.png`, before);
    await keep(`first-frame-${id}-live.png`, after);
    const apart = await page.evaluate(async ([a, b]) => {
      const read = async (data: string) => {
        const i = await createImageBitmap(await (await fetch(`data:image/png;base64,${data}`)).blob());
        const c = new OffscreenCanvas(120, 80).getContext("2d")!;
        c.drawImage(i, 0, 0, 120, 80);
        return c.getImageData(0, 0, 120, 80).data;
      };
      const [x, y] = [await read(a), await read(b)];
      let sum = 0;
      for (let k = 0; k < x.length; k += 4) sum += Math.abs(x[k] - y[k]) + Math.abs(x[k + 1] - y[k + 1]) + Math.abs(x[k + 2] - y[k + 2]);
      return sum / (x.length / 4) / 3;
    }, [before.toString("base64"), after.toString("base64")] as const);
    console.log(`${id}: the first frame differs from the picture by ${apart.toFixed(2)} of 255 on average`);
    expect(apart).toBeLessThan(4);
    await page.mouse.move(2, 2);
    await expect(page.locator("canvas")).toHaveCount(0);
  }
});

test("on the front page one of the three moves at a time, and the large machine rests beside it", async ({ page }) => {
  await page.setViewportSize({ width: 1211, height: 908 });
  await page.goto("/");
  await expect(page.getByTestId("home-canvas")).toHaveAttribute("data-live", "true", { timeout: 60_000 });
  const big = () => page.getByTestId("home-canvas").evaluate((c) => (c as HTMLCanvasElement & { __forgeStage: { running: boolean } }).__forgeStage.running);
  await expect.poll(big).toBe(true);
  const row = page.getByTestId("home-made"), cards = row.getByRole("link");
  await cards.first().hover();
  await expect(row.locator("[data-slot]").first()).toHaveAttribute("data-live", "true", { timeout: 30_000 });
  await expect(row.locator("canvas")).toHaveCount(1);
  expect(await big()).toBe(false);
  await shot(page, "wall-front");
  await cards.nth(1).focus();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Tab");
  await page.mouse.move(2, 2);
  await cards.nth(1).hover();
  await expect(row.locator("[data-slot]").nth(1)).toHaveAttribute("data-live", "true", { timeout: 30_000 });
  await expect(row.locator("canvas")).toHaveCount(1);
});
