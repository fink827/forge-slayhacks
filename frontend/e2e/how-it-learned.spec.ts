import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type { Scene } from "three";
import type { Ages, Example, Results } from "../src/lib/learned";

// /how-it-learned: real pairs of the generator with FORGE's verdict, and the scores of src/data/own-model-results.json.
// What the page must show is read from its two data files, so the spec holds before and after the scores are measured.
test.setTimeout(240_000);     // seven machines drawn without a graphics card
const read = <T,>(f: string) => JSON.parse(readFileSync(new URL(`../src/data/${f}`, `file://${__filename}`), "utf8")) as T;
const { examples } = read<{ examples: Example[] }>("own-model-examples.json");
const results = read<Results>("own-model-results.json");
const ages = read<Ages>("own-model-ages.json");
const SLOW = { timeout: 60_000 };
/** The line of the sealed exam, in percent, fixed on 2026-12-19 before any result. */
const LINE = { designs: 60, declines: 80 };
/** The first lessons wait behind one line: opened, as a visitor opens them. */
const lessons = (page: Page) => page.getByTestId("learned-fold").locator("summary").click();

/** The parts drawn in the selection colour. */
const pointedAt = (page: Page) => page.evaluate(() => {
  const scene = (document.querySelector("[data-testid=learned-view] canvas") as HTMLCanvasElement & { __forgeScene?: Scene }).__forgeScene;
  const out = new Set<string>();       // a motor is two solids of one part: motor_l/Motor and motor_l/Shaft
  scene?.traverse((o) => { if (o.userData.focus) out.add(o.name.split("/")[0]); });
  return [...out].sort();
});

test("the visitor steps through every example: its words, its solids, and FORGE's verdict", async ({ page }) => {
  const asked: string[] = [], errors: string[] = [];
  page.on("request", (r) => { if (new URL(r.url()).pathname.startsWith("/api")) asked.push(r.url()); });
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/how-it-learned");
  await expect(page.getByTestId("learned-explorer")).toHaveCount(0);      // folded away until asked for
  await lessons(page);
  expect(examples.filter((e) => !e.kept).length).toBeGreaterThanOrEqual(2);
  for (const [i, e] of examples.entries()) {
    await expect(page.getByTestId("learned-request")).toContainText(e.request);
    expect((await page.getByTestId("learned-shorthand").innerText()).split("\n").filter(Boolean)).toEqual(e.shorthand.split("\n"));
    await expect(page.getByTestId("learned-verdict")).toContainText(e.kept ? "Kept" : "Thrown out");
    if (e.declined) await expect(page.getByTestId("learned-view")).toContainText("Nothing is built");
    else {
      await expect(page.getByTestId("learned-view")).toHaveAttribute("data-shown", e.id, SLOW);
      await expect(page.getByTestId("learned-view").locator("canvas")).toBeVisible(SLOW);
      await expect.poll(() => pointedAt(page)).toEqual(e.focus!.slice().sort());
    }
    if (e.title === "Gripper") {
      await page.getByTestId("learned-open").click();
      await expect(page.getByTestId("learned-open")).toHaveText("Close it");
    }
    if (!e.kept) await expect(page.getByTestId("learned-why")).toContainText(e.why![0].check);
    if (e.measured?.length) await expect(page.getByTestId("learned-measured").locator("tbody tr")).toHaveCount(e.measured.length);
    if (i < examples.length - 1) await page.getByTestId("learned-next").click();
  }
  expect(asked, "the page costs the server nothing").toEqual([]);
  expect(errors).toEqual([]);
});

interface Drawn { state: ({ focus: string[]; turns: boolean } | null)[]; seen: { frames: number } }
const drawn = (page: Page) => page.evaluate(() => {
  const s = (document.querySelector("[data-testid=ages] canvas") as HTMLCanvasElement & { __ages: Drawn }).__ages;
  return { state: s.state, frames: s.seen.frames };
});
/** Each drawn window has something in it: the canvas is transparent where nothing is drawn. */
const filled = (page: Page, age: string) => page.evaluate((id) => {
  const c = document.querySelector("[data-testid=ages] canvas") as HTMLCanvasElement, r = c.getBoundingClientRect();
  const w = document.querySelector(`[data-testid=ages-${id}] [role=img]`)!.getBoundingClientRect(), k = c.width / r.width;
  (c as HTMLCanvasElement & { __ages: { turn(d: number): void } }).__ages.turn(0);     // drawn now, so that it can be read in this very frame
  const copy = new OffscreenCanvas(Math.round(w.width * k), Math.round(w.height * k)).getContext("2d")!;
  copy.drawImage(c, (r.left - w.left) * k, (r.top - w.top) * k);
  const d = copy.getImageData(0, 0, copy.canvas.width, copy.canvas.height).data;
  let n = 0;
  for (let i = 3; i < d.length; i += 4) if (d[i] > 200) n++;
  return n / (d.length / 4);
}, age);

test("the same request at every age: the recorded answers, their verdicts, and the machines that were built", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });       // standing still, so that a picture can be read back
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/how-it-learned");
  for (const r of ages.requests) {
    expect(r.answers.map((a) => a.age)).toEqual(ages.ages.map((a) => a.id));
    await page.getByTestId(`ages-pick-${r.id}`).click();
    await expect(page.getByTestId("ages")).toHaveAttribute("data-shown", r.id, SLOW);
    await expect(page.getByTestId("ages-request")).toContainText(r.request);
    expect((await drawn(page)).state).toEqual(r.answers.map((a) => (a.kind === "built" ? { focus: a.focus, turns: a.runs } : null)));
    for (const [i, a] of r.answers.entries()) {
      // the page's file says what the recorded first answer says
      const kept = JSON.parse(readFileSync(new URL(`../../docs/evidence/ownmodel/ages/${a.age}/${r.id}.json`, `file://${__filename}`), "utf8"));
      expect([kept.n, kept.kind, kept.built, !!kept.grade?.pass]).toEqual([1, { unread: "invalid", unbuilt: "spec", built: "spec", declined: "decline" }[a.kind], a.kind === "built", a.right]);
      expect(kept.answer.trim().startsWith(a.text)).toBe(true);
      const at = page.getByTestId(`ages-${a.age}`);
      await expect(at.getByRole("heading")).toContainText(ages.ages[i].label);
      await expect(at.getByTestId("ages-verdict")).toContainText(a.line);
      await expect(at.getByTestId("ages-verdict")).toContainText(a.right ? /Matches|Right to say no/ : /Wrong|Can’t be/);
      if (a.kind === "built") expect(await filled(page, a.age), `${r.id} ${a.age} is drawn`).toBeGreaterThan(0.03);
      else await expect(at.locator("p").first()).toContainText(a.kind === "declined" ? "No." : a.text.split("\n")[0]);
    }
  }
  expect(errors).toEqual([]);
});

test("the machines run only on screen and until paused; with reduced motion they wait to be asked", async ({ page }) => {
  const first = ages.requests.find((r) => r.answers.some((a) => a.runs))!;
  const moving = async () => { const a = (await drawn(page)).frames; await page.waitForTimeout(700); return (await drawn(page)).frames > a; };
  const open = async () => {
    await page.goto("/how-it-learned");
    await page.getByTestId(`ages-pick-${first.id}`).click();
    await expect(page.getByTestId("ages")).toHaveAttribute("data-shown", first.id, SLOW);
  };
  await open();
  await expect.poll(moving).toBe(true);
  await page.getByRole("heading", { name: "What to know before you believe it" }).scrollIntoViewIfNeeded();
  await expect.poll(moving).toBe(false);
  await page.getByTestId("ages").scrollIntoViewIfNeeded();
  await expect.poll(moving).toBe(true);
  await page.getByRole("button", { name: "Pause the machines" }).click();
  await expect.poll(moving).toBe(false);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open();
  await expect(page.getByRole("button", { name: "Run the machines" })).toBeVisible();
  expect(await moving()).toBe(false);
  const before = (await drawn(page)).frames;
  await page.getByRole("button", { name: "Turn all to the left" }).focus();
  await page.keyboard.press("Enter");
  await expect.poll(async () => (await drawn(page)).frames).toBe(before + 1);
  await page.getByRole("button", { name: "Run the machines" }).click();
  await expect.poll(moving).toBe(true);
});

test("every score on the page is the one in the results file, and a missing one says so", async ({ page }) => {
  await page.goto("/how-it-learned");
  // "learned" is said only of a model that beats itself before training and the copying rule
  const at = (n: number) => results.practice.rounds.find((r) => r.round === n)?.designs ?? null;
  const last = results.practice.rounds.filter((r) => r.round > 0 && r.designs !== null).at(-1)?.designs ?? null;
  const learned = last !== null && at(0) !== null && last > at(0)! && last > results.practice.copy_rule.designs!;
  await expect(page.getByRole("heading", { level: 1 })).toContainText(learned ? "model learned to" : "model is learning to");
  for (const kind of ["designs", "declines"] as const) {
    const p = results.practice, s = results.sealed;
    for (const [id, of, values] of [
      [`practice-${kind}`, p[`${kind}_of`], [p.copy_rule, ...p.rounds].map((x) => x[kind])],
      [`sealed-${kind}`, s[`${kind}_of`], [s.copy_rule, s.before, s.after].map((x) => x[kind])],
    ] as const) {
      if (id.startsWith("sealed") && [s.copy_rule, s.before, s.after].every((x) => x.designs === null && x.declines === null)) {
        await expect(page.getByTestId("sealed")).toContainText("Not measured yet");
        await expect(page.getByTestId(`chart-${id}`)).toHaveCount(0);
        continue;
      }
      const rows = page.getByTestId(`chart-${id}`).locator("tbody tr");
      await expect(rows).toHaveCount(values.length);
      for (const [i, v] of values.entries())
        await expect(rows.nth(i).locator("td").last()).toHaveText(v === null ? "Not measured yet" : `${Math.round((100 * v) / of)}%`);
    }
  }
  // changes to a machine: only the rounds that sat that part, and a drop is said in words
  const p = results.practice, changed = p.rounds.filter((r) => typeof r.changes === "number");
  if (changed.length && p.changes_of) {
    const rows = page.getByTestId("chart-practice-changes").locator("tbody tr");
    await expect(rows).toHaveCount(changed.length);
    for (const [i, r] of changed.entries()) await expect(rows.nth(i).locator("td").last()).toHaveText(`${Math.round((100 * r.changes!) / p.changes_of)}%`);
    if (changed.some((r, i) => i > 0 && changed[i - 1].changes! - r.changes! >= 3))
      await expect(page.getByTestId("practice-notes")).toContainText("changed fewer machines right");
  }
  if (p.rounds.some((r) => r.picked)) await expect(page.getByTestId("practice-notes")).toContainText("picked on lessons kept out of training");
  // the sealed exam against its line: a miss is said plainly, and the end of the page offers no model to ask
  const s = results.sealed, end = page.getByTestId("learned-end");
  if (s.after.designs !== null && s.after.declines !== null) {
    const need = (k: "designs" | "declines") => Math.ceil((LINE[k] * s[`${k}_of`]) / 100 - 1e-9);
    if (s.after.designs < need("designs")) {
      const verdict = page.getByTestId("sealed-verdict");
      await expect(verdict).toContainText(`It missed the line on machines designed right: ${s.after.designs} of ${s.designs_of}, where it needed ${need("designs")}.`);
      await expect(verdict).toContainText("So the model is not released, and this site doesn’t use it.");
      if (s.after.declines >= need("declines")) await expect(verdict).toContainText(`${s.after.declines} of ${s.declines_of} impossible requests declined (it needed ${need("declines")})`);
      if (s.round) await expect(page.getByTestId("chart-sealed-designs").locator("tbody tr").last()).toContainText(`round ${s.round}`);
      await expect(end).toContainText("The model missed its line, so it is not on this site.");
      await expect(end.getByRole("link")).toHaveText("Open a machine");
      await expect(end.getByRole("link")).toHaveAttribute("href", "/systems");
      await expect(end).not.toContainText("Describe a machine");
    }
  } else await expect(end.getByRole("link")).toHaveText("Describe a machine");
});

test("keyboard, reduced motion, a phone's width, and axe", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const size of [{ width: 1440, height: 900 }, { width: 1211, height: 760 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(size);
    await page.goto("/how-it-learned");
    await lessons(page);
    await expect(page.getByTestId("learned-view")).toHaveAttribute("data-shown", examples[0].id, SLOW);
    const request = ages.requests[1], pick = page.getByTestId(`ages-pick-${request.id}`);
    await pick.focus();
    await page.keyboard.press("Enter");
    await expect(pick).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("status").filter({ hasText: request.title })).toHaveCount(1);
    await expect(page.getByTestId("ages")).toHaveAttribute("data-shown", request.id, SLOW);
    const second = page.getByTestId(`learned-pick-${examples[1].id}`);
    await second.focus();
    await page.keyboard.press("Enter");
    await expect(second).toHaveAttribute("aria-current", "step");
    await expect(page.getByRole("status").filter({ hasText: examples[1].title })).toHaveCount(1);
    await expect(page.getByTestId("learned-view")).toHaveAttribute("data-shown", examples[1].id, SLOW);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), `sideways scroll at ${size.width}`).toBeLessThanOrEqual(0);
    // the wheel scrolls the page, also over the 3D view
    await page.getByTestId("learned-view").scrollIntoViewIfNeeded();
    await page.getByTestId("learned-view").hover();
    const before = await page.evaluate(() => scrollY);
    await page.mouse.wheel(0, 300);
    await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(before + 100);
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`), `axe at ${size.width}`).toEqual([]);
  }
});
