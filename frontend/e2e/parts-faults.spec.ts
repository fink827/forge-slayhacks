import { expect, test, type APIRequestContext, type Page, type Route } from "@playwright/test";

// The single-part pages when answers come late or get lost, by keyboard, and on a phone: the findings of
// the independent audit of 2026-12-08. Tests are named by finding number. Real backend: a
// late answer is the real one held on its way to the page, a lost one is dropped.
test.setTimeout(240_000);
const SLOW = { timeout: 90_000 };

/** A workspace of its own with these designs in it (made over the API), open on the start screen. */
async function workspace(page: Page, request: APIRequestContext, ...templates: string[]) {
  const id = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  const out: { id: string; name: string }[] = [];
  for (const template of templates) {
    const res = await request.post("/api/projects", { data: { template }, headers: { "X-Forge-Client": id }, timeout: 90_000 });
    expect(res.ok()).toBe(true);
    out.push((await res.json()).project);
  }
  await page.addInitScript((c) => localStorage.setItem("forge.client", c), id);
  return { id, projects: out };
}
/** No request of the page's own is running. */
const idle = (page: Page) => expect.poll(async () => (await page.locator("header").getByRole("status").allTextContents()).join(""), SLOW).toBe("");
const row = (page: Page, name: string) => page.locator("aside button[data-closes-drawer]").filter({ hasText: name }).first();
const openProject = async (page: Page, name: string) => {
  await row(page, name).click();
  await expect(page.getByLabel("Design name")).toHaveValue(name, SLOW);
  await expect(page.locator("canvas").first()).toBeVisible(SLOW);
  await idle(page);
};
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });
const panel = (page: Page) => page.getByRole("tabpanel");

/** Holds the next matching request until `release`: `seen` resolves once the server has answered it.
 *  `release` returns once the page has had the answer and time to show it. */
async function hold(page: Page, url: RegExp, method = "POST") {
  let open = () => {}, seen = () => {}, sent = () => {};
  const gate = new Promise<void>((r) => { open = r; }), arrived = new Promise<void>((r) => { seen = r; }), done = new Promise<void>((r) => { sent = r; });
  let used = false;
  await page.route(url, async (route: Route) => {
    if (used || route.request().method() !== method) return route.fallback();
    used = true;
    const res = await route.fetch({ timeout: 180_000 });
    seen();
    await gate;
    await route.fulfill({ response: res }).catch(() => undefined);   // the page may have dropped it
    sent();
  });
  return { seen: arrived, release: async () => { open(); await done; await page.waitForTimeout(1500); } };
}
/** The WCAG contrast of two opaque colours given as [r, g, b]. */
const contrast = (a: number[], b: number[]) => {
  const lum = (c: number[]) => c.map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// ---------------------------------------------------------------- 1: which design is on screen
test("1a: a late answer for one project does not put its model under another project's name", async ({ page, request }) => {
  const { projects: [a] } = await workspace(page, request, "bracket", "wheel");
  await page.goto("/parts");
  const held = await hold(page, new RegExp(`/api/projects/${a.id}/build`), "GET");
  await row(page, "L-Bracket").click();
  await held.seen;
  await openProject(page, "Motor Wheel");
  await tab(page, "Sizes").click();
  await expect(panel(page)).toContainText("Motor Wheel", SLOW);
  await held.release();
  await expect(page.getByLabel("Design name")).toHaveValue("Motor Wheel");
  await expect(panel(page)).toContainText("Motor Wheel");
  await expect(panel(page)).not.toContainText("L-Bracket");
});

test("1b: a project whose geometry does not arrive leaves the open design as it was", async ({ page, request }) => {
  const { projects: [, b] } = await workspace(page, request, "bracket", "wheel");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Sizes").click();
  await page.route(new RegExp(`/api/projects/${b.id}/build`), (r) => r.abort());
  await row(page, "Motor Wheel").click();
  await expect(page.getByRole("alert").filter({ hasText: "Cannot reach the FORGE backend" })).toBeVisible();
  await expect(page.getByLabel("Design name")).toHaveValue("L-Bracket");
  await expect(panel(page)).toContainText("L-Bracket");
});

test("a stored design that cannot be built says why, whichever tab is open, and the part open before is gone", async ({ page, request }) => {
  const { projects: [, b] } = await workspace(page, request, "bracket", "wheel");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Sizes").click();      // this tab lists the errors of a refused edit itself, and has nothing to list them on here
  await page.route(new RegExp(`/api/projects/${b.id}/build`), (r) => r.fulfill({ status: 422,
    json: { error: "The design specification is invalid.", errors: ["Hub wall around the bore would be under 1 mm."] } }));
  await row(page, "Motor Wheel").click();
  await expect(page.getByLabel("Design name")).toHaveValue("Motor Wheel");
  const alert = page.getByRole("alert").filter({ hasText: "Motor Wheel can't be shown" });
  await expect(alert).toContainText("Hub wall around the bore would be under 1 mm.");
  await expect(page.locator("canvas")).toHaveCount(0);
  await expect(panel(page)).not.toContainText("L-Bracket");
});

test("1c: an edit or a chat answer that arrives after another project was opened does not touch it", async ({ page, request }) => {
  await workspace(page, request, "bracket", "wheel");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Sizes").click();
  let held = await hold(page, /\/api\/projects\/\w+\/versions$/);
  await panel(page).getByLabel("Thickness", { exact: true }).fill("5");
  await panel(page).getByLabel("Thickness", { exact: true }).press("Enter");
  await held.seen;
  await openProject(page, "Motor Wheel");
  await held.release();
  await expect(page.getByLabel("Design name")).toHaveValue("Motor Wheel");
  await expect(panel(page)).not.toContainText("L-Bracket");

  // an answer with no new geometry (here a question) used to swap the project and leave the model
  await tab(page, "Chat").click();
  held = await hold(page, /\/api\/projects\/\w+\/chat$/);
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill("What does it weigh?");
  await box.press("Enter");
  await held.seen;
  await openProject(page, "L-Bracket");
  await held.release();
  await expect(page.getByLabel("Design name")).toHaveValue("L-Bracket");
  // and the edit that was on its way is in the bracket it was made for
  await expect(page.getByText("v2", { exact: true }).first()).toBeVisible();
});

test("1d: a strength answer for the chat goes to the project it was asked in", async ({ page, request }) => {
  await workspace(page, request, "bracket", "wheel");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  const held = await hold(page, /\/api\/projects\/\w+\/notes$/);
  await tab(page, "Chat").click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill("Will it hold 5 kg on the shelf?");
  await box.press("Enter");
  await held.seen;
  await openProject(page, "Motor Wheel");
  await held.release();
  await expect(page.getByLabel("Design name")).toHaveValue("Motor Wheel");
  await openProject(page, "L-Bracket");
  await tab(page, "Chat").click();
  await expect(page.getByText(/safety factor \d+\.\d\d against PETG's tensile strength/)).toBeVisible();
});

test("1e: a size found for one project is never saved into another", async ({ page, request }) => {
  const { id, projects: [a, b] } = await workspace(page, request, "bracket", "wheel");
  const get = async (pid: string) => (await request.get(`/api/projects/${pid}`, { headers: { "X-Forge-Client": id } })).json();
  const spec = (await get(a.id)).versions[0].spec;
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Strength").click();
  // a real search takes minutes; this is the shape of its answer, with a real bracket spec in it
  const run = { value: 3, sf: 2.5, mass_g: 9, max_disp_mm: 0.2, valid: true, quality: "fine", ok: true };
  const result = { label: "Thickness", param: "thickness", unit: "mm", from: 4, to: 3, target_sf: 2, size_mm: 60, mass_change_pct: -20, setup: "Test.",
                   start: { ...run, value: 4, mass_g: 11 }, final: run, evaluations: [run], spec: { ...spec, params: { ...spec.params, thickness: 3 } } };
  let go = () => {};
  const gate = new Promise<void>((r) => { go = r; });
  await page.route(/\/api\/optimize\/stream$/, async (r) => { await gate; await r.fulfill({ contentType: "application/x-ndjson", body: JSON.stringify({ type: "result", data: result }) + "\n" }); });
  await page.getByRole("button", { name: "Optimise" }).click();
  await openProject(page, "Motor Wheel").catch(() => undefined);
  const note = page.waitForResponse(/\/api\/projects\/\w+\/notes$/, SLOW);
  go();
  await note;
  expect((await get(b.id)).versions).toHaveLength(1);
  await expect(page.getByLabel("Design name")).toHaveValue("Motor Wheel");
  expect((await get(a.id)).messages.at(-1).content).toContain("Not saved as a version");
});

// ---------------------------------------------------------------- 2: FEA
const toFea = async (page: Page) => {
  await openProject(page, "L-Bracket");
  await tab(page, "Strength").click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await expect(page.getByTestId("fea-pick-fixture").locator("span").last()).toHaveText("2", SLOW);
};
test("2a: a stress result for a load that was changed meanwhile is not shown", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await toFea(page);
  await panel(page).getByRole("button", { name: "coarse" }).click();
  const held = await hold(page, /\/api\/fea$/);
  await page.getByRole("button", { name: "Run analysis" }).click();
  await held.seen;
  await page.getByLabel(/Force \(N\)/).fill("100");
  await held.release();
  await expect(page.getByTestId("fea-results")).toHaveCount(0);
  await expect(panel(page)).toContainText("The set-up changed");
  // the new load can be run straight away, and its result is the one shown
  await page.getByRole("button", { name: "Run analysis" }).click();
  await expect(page.getByTestId("fea-results").getByText(/reactions -?0\.0 \/ -?0\.0 \/ 100\.0 N/)).toBeVisible(SLOW);
});

test("2b: frequencies for supports or a mesh that were changed meanwhile are not shown", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await toFea(page);
  await page.getByTestId("fea-kind-modal").click();
  await panel(page).getByRole("button", { name: "coarse" }).click();
  const held = await hold(page, /\/api\/fea\/modal$/);
  await page.getByTestId("modal-run").click();
  await held.seen;
  await panel(page).getByRole("button", { name: "normal" }).click();
  await held.release();
  await expect(page.getByTestId("modal-results")).toHaveCount(0);
  await expect(page.getByTestId("modal-run")).toBeEnabled();
});

// ---------------------------------------------------------------- 3: picking without a pointer
test("3a: a face can be fixed, inspected and measured from by keyboard", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Strength").click();
  const fixed = page.getByTestId("fea-pick-fixture");
  await fixed.focus();
  await page.keyboard.press("Enter");
  const faces = panel(page).getByRole("combobox", { name: "Face" });
  await faces.focus();
  await faces.selectOption({ index: 1 });   // the browser's own list: arrow keys, or typing a name
  await page.keyboard.press("Tab");
  await expect(panel(page).getByRole("button", { name: "Add this face" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(fixed.locator("span").last()).toHaveText("1");
  await expect(panel(page).getByRole("button", { name: "Remove this face" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(fixed.locator("span").last()).toHaveText("0");
  await panel(page).getByRole("button", { name: "Cancel picking" }).press("Enter");

  const main = page.getByRole("main");
  await main.getByRole("button", { name: "Select face (S)" }).press("Enter");
  await main.getByRole("combobox", { name: "Face" }).selectOption({ index: 1 });
  await expect(main.getByText(/^Face #\d+$/)).toBeVisible();

  // the upright's two holes are 18 mm apart: the answer is text, not only a drawing
  await main.getByRole("button", { name: "Measure distance (M)" }).press("Enter");
  const list = main.getByRole("combobox", { name: "Face" });
  const holes = await list.locator("option").filter({ hasText: "Upright holes" }).evaluateAll((o) => o.map((x) => (x as HTMLOptionElement).value));
  expect(holes).toHaveLength(2);
  await list.selectOption(holes[0]);
  await main.getByRole("button", { name: "Use its centre" }).press("Enter");
  await list.selectOption(holes[1]);
  await main.getByRole("button", { name: "Use its centre" }).press("Enter");
  await expect(main.getByTestId("measure-result")).toHaveText("18.000 mm");
});

test("3b: the view turns, moves and zooms from the keyboard", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  const view = page.getByRole("application", { name: /^3D view/ });
  await view.focus();
  // the dimension tags follow the model, so where they are says where the camera is
  const at = () => page.evaluate(() => [...document.querySelectorAll("div.whitespace-nowrap.font-mono")]
    .filter((d) => /^[XYZ] /.test(d.textContent ?? "")).map((d) => { const r = d.getBoundingClientRect(); return `${r.left.toFixed(0)},${r.top.toFixed(0)}`; }).join(" "));
  await page.waitForTimeout(1000);
  for (const key of ["ArrowLeft", "ArrowUp", "Shift+ArrowRight", "+", "-"]) {
    const before = await at();
    for (let i = 0; i < 3; i++) await page.keyboard.press(key);
    await expect.poll(at, { message: key }).not.toBe(before);
    await page.waitForTimeout(600);
  }
});

// ---------------------------------------------------------------- 4, 5: keyboard
test("4: the STEP file chooser takes the keyboard focus, visibly", async ({ page }) => {
  await page.goto("/parts");
  await page.getByRole("button", { name: /guided demo/ }).focus();
  let found = false;
  for (let i = 0; i < 4 && !found; i++) {
    await page.keyboard.press("Tab");
    found = await page.evaluate(() => (document.activeElement as HTMLElement)?.dataset.testid === "step-file");
  }
  expect(found).toBe(true);
  expect(await page.getByTestId("step-file").evaluate((e) => getComputedStyle(e.closest("label")!).boxShadow)).toContain("0px 0px 0px 2px");
  const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.keyboard.press("Space")]);
  expect(chooser.isMultiple()).toBe(false);
});

test("5: the phone menu holds the focus, closes on Escape and gives the focus back", async ({ page, request }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  const trigger = page.getByRole("button", { name: "Open menu" });
  const inMenu = () => page.evaluate(() => !!document.activeElement?.closest('dialog, [role="dialog"]'));
  await trigger.focus();
  await page.keyboard.press("Enter");
  const menu = page.getByRole("dialog", { name: "Menu" });
  await expect(menu).toBeVisible();
  await expect.poll(inMenu).toBe(true);
  for (let i = 0; i < 25; i++) {
    await page.keyboard.press("Tab");
    // past the last control the browser's own bar is next, where the page has no focused element
    expect(await page.evaluate(() => document.activeElement === document.body || !!document.activeElement?.closest('dialog, [role="dialog"]'))).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(trigger).toBeFocused();
  // picking a design in the menu closes it; a menu left open does not block a window made wide
  await trigger.click();
  await menu.getByRole("button", { name: /L-Bracket/ }).first().click();
  await expect(menu).toHaveCount(0);
  await expect(page.getByLabel("Design name")).toHaveValue("L-Bracket", SLOW);
  await trigger.click();
  await page.setViewportSize({ width: 1200, height: 812 });
  await expect(menu).toHaveCount(0);
  await tab(page, "Print").click();
});

// ---------------------------------------------------------------- 6, 8: the shared page
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const share = async (request: APIRequestContext, id: string, pid: string) =>
  `/s/${(await (await request.post(`/api/projects/${pid}/share`, { data: {}, headers: { "X-Forge-Client": id } })).json()).token}`;

test("6: the shared page fits a short phone with the AR bar", async ({ page, request, browser, baseURL }) => {
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  const url = await share(request, id, a.id);
  for (const [width, height] of [[320, 568], [375, 667]]) {
    const phone = await browser.newContext({ baseURL, userAgent: IPHONE, viewport: { width, height } });
    const p = await phone.newPage();
    await p.goto(url);
    await expect(p.getByTestId("share-ar")).toBeVisible();
    await expect(p.locator("canvas").first()).toBeVisible(SLOW);
    expect(await p.locator("aside").evaluate((e) => e.getBoundingClientRect().bottom), `${width}`).toBeLessThanOrEqual(height);
    expect(await p.getByRole("tabpanel").evaluate((e) => e.clientHeight), `${width}`).toBeGreaterThan(100);
    await phone.close();
  }
});

test("8: a download or a copy that fails on the shared page says so, and can be tried again", async ({ page, request }) => {
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  const url = await share(request, id, a.id);
  await page.goto(url);
  await expect(page.getByTestId("share-step")).toBeEnabled(SLOW);
  let fail = true;
  await page.route(/\/api\/export\/step$/, (r) => (fail ? r.fulfill({ status: 503, json: { error: "The server is busy." } }) : r.fallback()));
  await page.getByTestId("share-step").click();
  const alert = page.getByTestId("share-error");
  await expect(alert).toContainText("The server is busy.");
  await expect(page.getByTestId("share-view")).toBeVisible();
  fail = false;
  await Promise.all([page.waitForEvent("download", SLOW), page.getByTestId("share-step").click()]);
  await expect(alert).toHaveCount(0);
  await page.route(/\/api\/projects$/, (r) => (r.request().method() === "POST" ? r.abort() : r.fallback()));
  await page.getByTestId("share-copy").click();
  await expect(alert).toContainText("Cannot reach the FORGE backend");
  await expect(page).toHaveURL(/\/s\//);
});

// ---------------------------------------------------------------- 7: Share
test("7: a share link belongs to the project it was made for, and a failed stop is not shown as done", async ({ page, request }) => {
  await workspace(page, request, "bracket", "wheel");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  const held = await hold(page, /\/api\/projects\/\w+\/share$/);
  await page.getByTestId("share-button").click();
  await held.seen;
  await openProject(page, "Motor Wheel");
  await held.release();
  await expect(page.getByTestId("share-popover")).toHaveCount(0);

  await page.getByTestId("share-button").click();
  await expect(page.getByTestId("share-link")).toHaveValue(/\/s\//);
  let drop = true;
  await page.route(/\/api\/projects\/\w+\/share$/, (r) => (drop && r.request().method() === "DELETE" ? r.abort() : r.fallback()));
  await page.getByTestId("share-stop").click();
  await expect(page.getByTestId("share-popover").getByRole("alert")).toContainText("may still work");
  await expect(page.getByTestId("share-link")).toHaveValue(/\/s\//);
  drop = false;
  await page.getByTestId("share-stop").click();
  await expect(page.getByTestId("share-popover")).toHaveCount(0);
});

// ---------------------------------------------------------------- 9: result rows
test("9: load cases and vibration modes can be chosen by keyboard", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await toFea(page);
  await panel(page).getByRole("button", { name: "coarse" }).click();
  await page.getByTestId("fea-add-case").click();
  await page.getByRole("button", { name: "Run analysis (2 load cases)" }).click();
  const envelope = page.getByTestId("fea-case-table").getByRole("button", { name: /^Envelope/ });
  await expect(envelope).toHaveAttribute("aria-pressed", "false", SLOW);
  await envelope.press("Enter");
  await expect(envelope).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("fea-legend-case")).toHaveText("Envelope of 2 load cases");
  await page.getByTestId("fea-kind-modal").click();
  await page.getByTestId("modal-run").click();
  await page.getByTestId("modal-row-3").getByRole("button").press("Enter", SLOW);
  await expect(page.getByTestId("modal-legend")).toContainText("Mode 3 ·");
});

// ---------------------------------------------------------------- 10: contrast
test("10: focus rings have 3:1 and the AR badge 4.5:1", async ({ page, request, browser, baseURL }) => {
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  /** The ring of `sel` (its box-shadow, or that of the box around it) against the surface behind it, as drawn. */
  const ring = (label: string, up: number) => page.getByLabel(label, { exact: true }).first().evaluate(async (el, n) => {
    (el as HTMLElement).focus();
    await new Promise((r) => setTimeout(r, 400));
    let box = el as HTMLElement;
    for (let i = 0; i < n; i++) box = box.parentElement!;
    const c = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    const layers: string[] = [];
    for (let e: HTMLElement | null = box.parentElement; e; e = e.parentElement) layers.unshift(getComputedStyle(e).backgroundColor);
    const paint = (over: string[]) => { c.clearRect(0, 0, 1, 1); for (const l of over) { c.fillStyle = l; c.fillRect(0, 0, 1, 1); } return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3); };
    const shadow = getComputedStyle(box).boxShadow.split(/,(?![^(]*\))/).map((s) => s.trim()).find((s) => /0px 0px 0px [12]px/.test(s)) ?? "";
    const colour = shadow.replace(/ 0px.*$/, "");
    return { ring: paint([...layers, colour]), around: paint(layers), inside: paint([...layers, getComputedStyle(box).backgroundColor]) };
  }, up);
  const check = async (label: string, up: number) => {
    const r = await ring(label, up);
    expect(contrast(r.ring, r.around), `${label}, against what is around it`).toBeGreaterThanOrEqual(3);
    expect(contrast(r.ring, r.inside), `${label}, against its own fill`).toBeGreaterThanOrEqual(3);
  };
  await check("Design name", 0);
  await tab(page, "Sizes").click();
  await check("Thickness", 1);
  await tab(page, "Chat").click();
  await check("Describe your part or change", 1);
  await tab(page, "Checks").click();
  await check("ISO 286 fit", 0);

  const phone = await browser.newContext({ baseURL, userAgent: IPHONE, viewport: { width: 390, height: 844 } });
  const p = await phone.newPage();
  await p.goto(await share(request, id, a.id));
  const svg = decodeURIComponent((await p.getByTestId("share-ar").locator("img").getAttribute("src"))!);
  const rgb = (h: string) => (h.length === 3 ? [...h].map((x) => x + x) : h.match(/../g)!).map((x) => parseInt(x, 16));
  const [fill, text] = [/<rect[^>]*fill="#(\w+)"/.exec(svg)![1], /<text[^>]*fill="#(\w+)"/.exec(svg)![1]];
  expect(contrast(rgb(fill), rgb(text))).toBeGreaterThanOrEqual(4.5);
  await phone.close();
});

// ---------------------------------------------------------------- 11, 12, 13
test("11: replies, the busy line and a drawing that fails are announced", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await workspace(page, request, "wheel");
  await page.goto("/parts");
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("dialog", { name: "Menu" }).getByRole("button", { name: /Motor Wheel/ }).first().click();
  await expect(page.getByLabel("Design name")).toHaveValue("Motor Wheel", SLOW);
  await tab(page, "Chat").click();
  const log = page.getByRole("log");
  await expect(log).toBeAttached();
  const held = await hold(page, /\/api\/projects\/\w+\/chat$/);
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill("Make the wheel 20% wider");
  await box.press("Enter");
  await held.seen;
  await expect(page.locator("header").getByRole("status")).toContainText("Interpreting");
  // the counting seconds are for the eye only: read out, they would interrupt every second
  expect(await page.locator('[role="status"] span.font-mono:not([aria-hidden])').count()).toBe(0);
  await held.release();
  await expect(log).toContainText("v2", SLOW);
  await expect(page.locator("header").getByRole("status")).toHaveText("");
  await page.route(/\/api\/drawing$/, (r) => r.abort());
  await tab(page, "Print").click();
  await expect(panel(page).getByRole("alert")).toContainText("Cannot reach the FORGE backend");
});

test("12: the sidebar's row actions show on keyboard focus, and the compact save button has a name", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  const del = page.getByRole("button", { name: "Delete L-Bracket" });
  await page.mouse.move(700, 500);
  await row(page, "L-Bracket").focus();
  await page.keyboard.press("Tab");
  await expect(del).toBeFocused();
  await expect(del).toHaveCSS("opacity", "1");
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(page.getByRole("button", { name: "Save part" })).toBeVisible();
});

test("13: the design tabs are one tab stop, move with the arrows and name their panel", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Chat").click();
  await page.keyboard.press("ArrowRight");
  await expect(tab(page, "Sizes")).toBeFocused();
  await expect(tab(page, "Sizes")).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("End");
  await expect(tab(page, "Print")).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(tab(page, "Chat")).toBeFocused();
  await expect(page.getByRole("tabpanel", { name: "Chat" })).toBeVisible();
  await page.keyboard.press("Tab");
  expect(await page.evaluate(() => document.activeElement?.getAttribute("role"))).not.toBe("tab");
});

// ---------------------------------------------------------------- 14
test("14: with reduced motion the chat jumps and a vibration mode stands still until asked", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.addInitScript(() => {
    const w = window as unknown as { scrolls: string[] };
    w.scrolls = [];
    const real = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (o) { w.scrolls.push(typeof o === "object" ? String(o.behavior) : "auto"); return real.call(this, o); };
  });
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await toFea(page);
  await page.getByTestId("fea-kind-modal").click();
  await panel(page).getByRole("button", { name: "coarse" }).click();
  await page.getByTestId("modal-run").click();
  await expect(page.getByTestId("modal-results")).toBeVisible(SLOW);
  await expect(page.getByTestId("modal-animate")).not.toBeChecked();
  await page.getByTestId("modal-animate").check();
  await tab(page, "Chat").click();
  const seen = await page.evaluate(() => (window as unknown as { scrolls: string[] }).scrolls);
  expect(seen.length).toBeGreaterThan(0);
  expect(seen).not.toContain("smooth");
});

// ---------------------------------------------------------------- 15, 16: phone
test("15: small buttons take a touch over at least 24 by 24 pixels", async ({ page, request }) => {
  const { id, projects: [a] } = await workspace(page, request, "bracket");
  await request.put(`/api/projects/${a.id}/requirements`, { data: { requirements: { max_mass_g: 50 } }, headers: { "X-Forge-Client": id } });
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/parts");
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("dialog", { name: "Menu" }).getByRole("button", { name: /L-Bracket/ }).first().click();
  await expect(page.getByLabel("Design name")).toHaveValue("L-Bracket", SLOW);
  /** How far from its centre a touch still lands on the control, as a width and a height. */
  const target = async (name: string | RegExp, role: "button" | "switch" = "button") => {
    const el = page.getByRole(role, { name }).first();
    return el.evaluate((e) => {
      e.scrollIntoView({ block: "center" });   // at the edge of the screen part of it would be cut off
      const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
      const reach = (dx: number, dy: number) => { let n = 0; while (n < 60 && e.contains(document.elementFromPoint(x + dx * (n + 0.5), y + dy * (n + 0.5)))) n++; return n; };
      return [reach(1, 0) + reach(-1, 0) - 1, reach(0, 1) + reach(0, -1) - 1];
    });
  };
  const seen: Record<string, number[]> = {};
  await tab(page, "Strength").click();
  await page.getByTestId("fea-add-case").click();
  seen.case = await target("Remove load case 2");
  await tab(page, "Goals").click();
  seen.edit = await target(/^Edit: Mass/);
  seen.remove = await target(/^Remove: Mass/);
  await tab(page, "Sizes").click();
  seen.switch = await target(/.*/, "switch");
  seen.tool = await target("Select face (S)");
  await page.setViewportSize({ width: 320, height: 568 });   // the tools share a height of 216 px here
  seen.toolShort = await target("Select face (S)");
  for (const [k, [w, h]] of Object.entries(seen)) { expect(w, k).toBeGreaterThanOrEqual(24); expect(h, k).toBeGreaterThanOrEqual(24); }
});

test("16: at every width the section slider is clear of the camera buttons and on screen", async ({ page, request }) => {
  await workspace(page, request, "bracket", "motor_mount");
  await page.goto("/parts");
  for (const name of ["L-Bracket", "Motor Mount (assembly)"]) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openProject(page, name);
    await expect(page.getByLabel("Section position")).toHaveCount(0);      // the last design's cut is not carried over
    await page.getByTitle("Section plane (Z)").click();
    for (const [width, height] of [[320, 568], [375, 667], [1024, 768], [1280, 800], [1440, 900]]) {
      await page.setViewportSize({ width, height });
      const bad = await page.evaluate(() => {
        const up = (e: Element) => e.closest(".bg-raised")!.getBoundingClientRect();
        const s = up(document.querySelector('[aria-label="Section position"]')!), out: string[] = [];
        if (s.left < 0 || s.right > innerWidth) out.push(`off screen: ${s.left} to ${s.right}`);
        const others: Record<string, Element | null> = { camera: document.querySelector('[title="Reset camera"]'), tools: document.querySelector('[title="Section plane (Z)"]'), components: document.querySelector('[data-testid="components-toggle"]') };
        for (const [k, e] of Object.entries(others)) {
          const o = e && up(e);
          if (o && s.left < o.right && o.left < s.right && s.top < o.bottom && o.top < s.bottom) out.push(`over the ${k}`);
        }
        if (others.components && up(others.components).bottom > document.querySelector("main + aside")!.getBoundingClientRect().top && innerWidth < 768) out.push("the components run over the tabs");
        if (innerWidth < 640 && !others.components && document.elementFromPoint(s.right - 20, s.bottom + 12)?.tagName !== "CANVAS") out.push("the model cannot be touched below the slider");
        return out;
      });
      expect(bad, `${name} at ${width}`).toEqual([]);
    }
  }
});

// 16 failed once on a loaded machine (release candidate rc11, 2026-12-11): read 8 ms after the window grew
// from 320 to 375 px, the 3D drawing was still 320 px wide, so a touch at the right of the view landed on
// nothing. The drawing fills the view at every moment, before the renderer has caught up with a new size.
test("16b: the 3D drawing fills the view at once when the view grows", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await page.setViewportSize({ width: 1440, height: 900 });
  await openProject(page, "L-Bracket");
  const main = page.locator("main").first();
  await main.evaluate((m) => { m.style.flex = "none"; m.style.width = "600px"; });
  await expect.poll(() => page.locator("canvas").first().evaluate((c) => Math.round(c.getBoundingClientRect().width))).toBe(600);
  // grow it back and look in the same task, before any resize observer or frame can run
  const seen = await main.evaluate((m) => {
    m.style.flex = ""; m.style.width = "";
    const v = m.getBoundingClientRect(), c = m.querySelector("canvas")!.getBoundingClientRect();
    const hit = document.elementFromPoint(v.right - 20, v.top + v.height / 2);
    return { view: Math.round(v.width), drawing: Math.round(c.width), hit: hit?.tagName };
  });
  expect(seen.view).toBeGreaterThan(600);
  expect(seen.drawing, "the drawing is as wide as the view").toBe(seen.view);
  expect(seen.hit, "a touch at the right of the view reaches the model").toBe("CANVAS");
});

// ---------------------------------------------------------------- 17, 18
test("17: a late fit answer does not replace a newer one", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  await page.goto("/parts");
  await openProject(page, "L-Bracket");
  await tab(page, "Checks").click();
  const fit = page.getByTestId("fit-advisor"), held = await hold(page, /\/api\/fits$/);
  await fit.getByRole("button", { name: "Look up" }).click();
  await held.seen;
  await fit.getByLabel("ISO 286 fit").fill("40 H7/g6");
  await fit.getByRole("button", { name: "Look up" }).click();
  await expect(page.getByTestId("fit-result")).toContainText("40 H7/g6");
  await held.release();
  await expect(page.getByTestId("fit-result")).toContainText("40 H7/g6");
  await expect(fit.getByRole("status")).toContainText("40 H7/g6");
});

test("18: a list that does not load says so, offers a retry and does not hide the other one", async ({ page, request }) => {
  await workspace(page, request, "bracket");
  let drop = true;
  await page.route(/\/api\/components$/, (r) => (drop ? r.abort() : r.fallback()));
  const held = await hold(page, /\/api\/projects$/, "GET");
  await page.goto("/parts");
  await held.seen;
  const side = page.locator("aside").first();
  await expect(side).not.toContainText("No projects yet");
  await held.release();
  await expect(row(page, "L-Bracket")).toBeVisible();
  await side.getByRole("button", { name: "Saved parts" }).click();
  await expect(side.getByRole("alert")).toContainText("could not be loaded");
  drop = false;
  await side.getByRole("button", { name: "Try again" }).click();
  await expect(side).toContainText("Save a design with “Save part”");
});
