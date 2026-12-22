import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Results } from "../src/lib/learned";

// /made: machines FORGE's own model designed, and opening one. What the page must show is read from its data files, so that this
// holds for the next model's machines too.
const read = <T,>(f: string) => JSON.parse(readFileSync(new URL(`../src/data/${f}`, `file://${__filename}`), "utf8")) as T;
interface M { id: string; request: string; parts: number; checks: Record<string, number>; warnings: string[]; moves: string | null }
const { machines, model } = read<{ machines: M[]; model: string }>("made-machines.json");
const results = read<Results>("own-model-results.json");
const plain = (s: string) => s.replace(/\s+/g, " ").trim();
/** The sealed exam's line for machines designed right, in percent, fixed on 2026-12-19 before any result. */
const LINE = 60;
const runs = machines.find((m) => m.moves === "drives" || m.moves === "turns")!, warned = machines.find((m) => m.warnings.length === 1);

test("the wall: every machine with its sentence, its picture and what its checks say", async ({ page }) => {
  const errors: string[] = [], asked: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => { const p = new URL(r.url()).pathname; if (p.startsWith("/api") || p.endsWith(".bin")) asked.push(p); });
  await page.goto("/made");
  await expect(page.getByTestId("made-machine")).toHaveCount(machines.length);
  expect(machines.length).toBeGreaterThanOrEqual(20);
  for (const m of machines) {
    const li = page.locator(`[data-testid="made-machine"][data-id="${m.id}"]`);
    await expect(li.getByRole("link").first()).toHaveAccessibleName(`“${plain(m.request)}”`);
    await expect(li).toContainText(`${m.parts} parts`);
    await li.scrollIntoViewIfNeeded();
    await expect.poll(() => li.locator("img").evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth)).toBe(960);
  }
  if (warned) await expect(page.locator(`[data-id="${warned.id}"]`)).toContainText(`1 warns: ${warned.warnings[0].toLowerCase()}`);
  // how often it is right, from the results file, with the way to the scores: the machines are answers of practice, so the practice
  // exam's last round leads
  const lastRound = results.practice.rounds.filter((r) => r.round > 0 && r.designs !== null).at(-1)!;
  await expect(page.getByTestId("made-score")).toContainText(`${lastRound.designs} of ${results.practice.designs_of} machines right`);
  // the machines are the answers of one round: when that is not the last one, the page names it and its own score
  const wall = Number(/round (\d+)$/.exec(model)?.[1]);
  if (wall && wall !== lastRound.round)
    await expect(page.getByTestId("made-score")).toContainText(`Round ${wall} got ${results.practice.rounds.find((r) => r.round === wall)!.designs}.`);
  // the sealed exam, once taken; below its line the page says the model is not released and not on this site
  const s = results.sealed;
  if (s.after.designs !== null) {
    await expect(page.getByTestId("made-score")).toContainText(`On the sealed exam, taken once, ${s.round ? `round ${s.round}` : "it"} got ${s.after.designs} of ${s.designs_of}`);
    if (s.after.designs < Math.ceil((LINE * s.designs_of) / 100 - 1e-9)) {
      await expect(page.getByTestId("made-score")).toContainText(`short of the ${Math.ceil((LINE * s.designs_of) / 100 - 1e-9)} it needed.`);
      await expect(page.getByTestId("made-not-released")).toHaveText("So the model is not released, and this site doesn’t use it.");
    }
  } else await expect(page.getByTestId("made-not-released")).toHaveCount(0);
  expect(asked.filter((p) => p !== "/api/systems/own"), "nothing is fetched until a machine is pointed at").toEqual([]);
  await page.getByTestId("made-score").getByRole("link").click();
  await expect(page).toHaveURL(/how-it-learned#scores$/);
  await expect(page.locator("#scores")).toBeAttached();
  expect(errors).toEqual([]);
});

test("below the sealed exam's line, the front page says the machines of the wall are answers of practice and the model is not on this site", async ({ page }) => {
  const s = results.sealed, missed = s.after.designs !== null && s.after.designs < Math.ceil((LINE * s.designs_of) / 100 - 1e-9);
  await page.goto("/");
  const said = page.getByTestId("home-made-not-released");
  if (!missed) { await expect(said).toHaveCount(0); return; }
  await expect(said).toContainText("Answers it gave in practice. It missed the line set for its sealed exam, so the model is not released, and this site doesn’t use it.");
  await said.getByRole("link", { name: "See the scores" }).click();
  await expect(page).toHaveURL(/how-it-learned#scores$/);
});

test("pointed at, a machine runs in the place of its picture; with reduced motion the picture stays", async ({ page }) => {
  await page.goto("/made");
  const li = page.locator(`[data-id="${runs.id}"]`), link = page.getByTestId(`made-open-${runs.id}`);
  await link.hover();
  await expect(li).toHaveAttribute("data-live", "true", { timeout: 30_000 });
  await expect(li.locator("canvas")).toBeVisible();
  await page.mouse.move(2, 2);
  await expect(li.locator("canvas")).toHaveCount(0);
  await expect(li.locator("img")).toBeVisible();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await link.hover();
  await page.waitForTimeout(800);
  await expect(page.locator("canvas")).toHaveCount(0);
});

test("one click opens the machine, running, with the sentence and what FORGE found beside it, and nothing is built for it", async ({ page }) => {
  const posts: string[] = [];
  page.on("request", (r) => { if (r.method() === "POST") posts.push(new URL(r.url()).pathname); });
  await page.goto("/made");
  await page.getByTestId(`made-open-${runs.id}`).click();
  const t0 = Date.now();
  await expect(page.getByTestId("sys-proposal")).toContainText(plain(runs.request), { timeout: 30_000 });
  console.log(`opened in ${Date.now() - t0} ms`);
  await expect(page).toHaveURL(new RegExp(`/systems\\?made=${runs.id}$`));
  await expect(page.getByTestId("sys-asked-summary")).not.toContainText("Measuring");
  await expect(page.getByTestId("sys-asked").locator("tr[data-status=differs]")).toHaveCount(0);
  await expect(page.getByTestId("sys-proposal")).toContainText("Designed by FORGE's own AI model");
  await expect(page.getByTestId("sys-proposal-made")).toContainText("first answer");
  await expect(page.getByTestId("sys-run-check")).toHaveAttribute("data-status", "clear", { timeout: 30_000 });
  expect(posts.filter((p) => /systems\/(build|asked|motion)$/.test(p))).toEqual([]);
  // the address opens it again, and the way back is in the card
  await page.reload();
  await expect(page.getByTestId("sys-proposal")).toContainText(plain(runs.request), { timeout: 30_000 });
  await page.getByTestId("sys-proposal-made").getByRole("link").click();
  await expect(page.getByTestId("made")).toBeVisible();
});

test("a machine that is gone from the wall says so", async ({ page }) => {
  await page.goto("/systems?made=gone");
  await expect(page.getByText("no longer among the ones")).toBeVisible({ timeout: 30_000 });
});

test("its sentence goes into the front page's box to be changed, while the model is there", async ({ page }) => {
  await page.route("**/api/systems/own", (r) => r.fulfill({ json: { available: true, model: "a stand-in", min: 8, max: 500 } }));
  await page.goto("/made");
  await page.getByTestId(`made-ask-${runs.id}`).click();
  await expect(page).toHaveURL(/\/$/);
  const box = page.getByTestId("home-ask").locator("textarea");
  await expect(box).toHaveValue(runs.request);
  await expect(box).toBeFocused();
  // without it nobody is sent to a box that isn't there
  await page.unroute("**/api/systems/own");
  await page.route("**/api/systems/own", (r) => r.fulfill({ json: { available: false } }));
  await page.goto("/made");
  await expect(page.getByTestId("made-machine").first()).toBeVisible();
  await expect(page.locator("[data-testid^=made-ask-]")).toHaveCount(0);
});

for (const [w, h] of [[1440, 900], [1211, 800], [390, 844]]) {
  test(`at ${w} px nothing sticks out, and a screen reader and a keyboard get on`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/made");
    await expect(page.getByTestId("made-machine").first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    const bad = (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze()).violations;
    expect(bad.map((v) => `${v.id}: ${v.nodes[0].target}`)).toEqual([]);
    await page.getByTestId(`made-open-${machines[0].id}`).focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`made=${machines[0].id}$`));
  });
}
