import { expect, test } from "@playwright/test";

// Finite-element analysis, convergence and load-driven sizing.

test("FEA: suggested supports on a bracket, solve, stress results and legend", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByRole("button", { name: "Run analysis" }).click();
  const results = page.getByTestId("fea-results");
  await expect(results).toBeVisible({ timeout: 90_000 });
  await expect(results.getByText("Safety factor")).toBeVisible();
  // eng-fix 2026-12-14: what the verdict rests on is said in plain words, with the hot spot's own factor beside it
  await expect(results.getByText("Safety factor (99th-percentile stress)")).toBeVisible();
  await expect(results).toContainText("at the single highest point:");
  expect(Number(await page.getByTestId("fea-peak-sf").innerText())).toBeGreaterThan(0);
  await expect(page.getByTestId("fea-basis")).toContainText("unless a lower factor overrules it");
  await expect(page.getByTestId("fea-verdict")).toContainText(/^Verdict: .+, on a safety factor of \d/);
  await expect(results.getByText(/reactions -?0\.0 \/ -?0\.0 \/ 50\.0 N/)).toBeVisible();  // equilibrium
  await expect(page.getByText("von Mises stress")).toBeVisible();  // legend over the viewport
  // The shelf bends: by hand, 50 N × 21.5 mm on a 30 × 4 mm section is σ = 6 M / (b t²) = 13.4 MPa, a factor of 3.7
  // against 50 MPa. The 99th percentile by volume reads about 5.3, so the card also gives the lowest factor the
  // analysis found away from the supports and sharp corners, and that one is not above the hand figure.
  const headline = Number(await results.locator("div.font-mono").first().innerText());
  const lowest = page.getByTestId("fea-lowest");
  await expect(lowest).toContainText("away from the supports and sharp corners");
  const hot = Number(await page.getByTestId("fea-lowest-factor").innerText());
  expect(headline).toBeGreaterThan(5);
  expect(hot).toBeGreaterThan(2.8);
  expect(hot).toBeLessThan(3.75);
  expect(hot).toBeLessThan(headline);
  // changing the design invalidates the result
  await page.getByRole("tab", { name: "Sizes" }).click();
  const thick = page.locator("div.grid", { has: page.getByText("Thickness", { exact: true }) }).locator("input").first();
  await thick.fill("5");
  await thick.press("Enter");
  await expect(page.getByText("v2", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await expect(page.getByText(/design changed since this analysis/)).toBeVisible();
});

// branch review 6: a smooth factor of 0.9999 printed "1.00" beside the tile's "1.00"; a factor under 1 gets the digits
// that show it
for (const [factor, shown] of [[0.996, "0.996"], [0.9999, "0.9999"]] as const)
test(`FEA: a hot spot just under 1 (${shown}) is named beside a p99 tile that prints 1.00`, async ({ page }) => {
  test.setTimeout(120_000);
  // RC10 review 2: the backend can judge a smooth-surface factor of 0.996 ("likely to fail") while the 99th
  // percentile is 1.0005, which the tile prints as 1.00; the hot-spot line was hidden for a gap under 0.005. The solve
  // is real; only its two figures are set to that case on the way back.
  await page.route(/\/api\/fea$/, async (route) => {
    const res = await route.fetch();
    const j = await res.json();
    j.results.safety_factor_p99 = 1.0005;
    j.verdict = { ...j.verdict, load_factor: factor, load_basis: "smooth" };
    await route.fulfill({ response: res, json: j });
  });
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByRole("button", { name: "Run analysis" }).click();
  const results = page.getByTestId("fea-results");
  await expect(results).toBeVisible({ timeout: 90_000 });
  await expect(results.locator("div.font-mono").first()).toHaveText("1.00");
  await expect(page.getByTestId("fea-lowest-factor")).toHaveText(shown);
  await expect(page.getByRole("status").filter({ hasText: "Analysis finished" })).toContainText(`at ${shown} times the load`);
});

test("FEA: the case that decides is the one named, when it is not the one with the lowest 99th percentile", async ({ page }) => {
  test.setTimeout(150_000);
  // Codex's second review of rc25: case 1 had the lowest p99 factor and was called the governing one, while the verdict
  // came from a weak section in case 2. The solve is real; case 2's section and verdict are set on the way back.
  const why = "every way through the part from a loaded area to the supports reaches 45.5 MPa or more (safety factor 1.10)";
  await page.route(/\/api\/fea$/, async (route) => {
    const res = await route.fetch();
    const j = await res.json();
    const v = { ...j.cases[1].verdict, safety_factor: 1.1, text: "likely to fail", reason: why, case: "25 N +Y", load_factor: 1.1, load_basis: "section" };
    j.cases[1].verdict = v;
    j.verdict = v;
    await route.fulfill({ response: res, json: j });
  });
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByTestId("fea-add-case").click();
  await page.getByRole("button", { name: "Run analysis (2 load cases)" }).click();
  await expect(page.getByTestId("fea-case-table")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByTestId("fea-case-1")).toContainText("governs");
  await expect(page.getByTestId("fea-case-1")).toContainText("1.10");
  await expect(page.getByTestId("fea-case-0")).not.toContainText("governs");
  await expect(page.getByTestId("fea-shown-case")).toContainText("load case “25 N +Y”");
  const verdict = page.getByTestId("fea-verdict");
  await expect(verdict).toContainText("likely to fail, on a safety factor of 1.10 in “25 N +Y”");
  await expect(verdict).toContainText(why);
});

test("FEA: when the envelope decides, its row is marked, and each case shows its own notes", async ({ page }) => {
  test.setTimeout(150_000);
  // Codex's third review of rc25: the line said "of the envelope" while the badge stayed on a case
  await page.route(/\/api\/fea$/, async (route) => {
    const res = await route.fetch();
    const j = await res.json();
    j.verdict = { ...j.verdict, safety_factor: 1.05, text: "likely to fail", reason: null, case: null };
    j.cases[0].notes = ["Only about the shelf."];
    j.cases[1].notes = ["Only about the push."];
    await route.fulfill({ response: res, json: j });
  });
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByTestId("fea-add-case").click();
  await page.getByRole("button", { name: "Run analysis (2 load cases)" }).click();
  const table = page.getByTestId("fea-case-table");
  await expect(table).toBeVisible({ timeout: 90_000 });
  await expect(table.getByText("governs")).toHaveCount(1);
  await expect(page.getByTestId("fea-case-envelope")).toContainText("governs");
  await expect(page.getByTestId("fea-verdict")).toContainText("on a safety factor of 1.05 of the envelope");
  for (const [i, mine, other] of [[0, "shelf", "push"], [1, "push", "shelf"]] as const) {
    await page.getByTestId(`fea-case-${i}`).click();
    await expect(page.getByText(`Only about the ${mine}.`)).toBeVisible();
    await expect(page.getByText(`Only about the ${other}.`)).toHaveCount(0);
  }
  await page.getByTestId("fea-case-envelope").click();
  await expect(page.getByText(/^•?Only about/)).toHaveCount(0);
  await expect(page.getByText(/2 load cases on the same supports/)).toBeVisible();
});

test("FEA: self-weight as a body force, and a streamed mesh-convergence check", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByTestId("fea-gravity").check();
  await page.getByRole("button", { name: "Run analysis" }).click();
  await expect(page.getByText(/incl\. weight 0\.1\d+ N/)).toBeVisible({ timeout: 90_000 });  // ≈ 11 g of PLA
  await expect(page.getByText(/Includes the part's own weight/)).toBeVisible();
  const conv = page.getByTestId("fea-convergence");
  await conv.getByRole("button", { name: "Check" }).click();
  await expect(conv.getByRole("button", { name: /[12]\/3 meshes/ })).toBeVisible({ timeout: 60_000 });  // rows stream in
  await expect(conv).toContainText(/Normal → fine mesh: p99 stress changes [\d.]+ %/, { timeout: 120_000 });
  await expect(conv.locator("tbody tr")).toHaveCount(3);
});

test("plain-language load check runs FEA and answers in the chat", async ({ page }) => {
  test.setTimeout(150_000);
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  const box = page.getByPlaceholder(/Describe a change/);
  const fineRun = page.waitForResponse((res) => res.url().endsWith("/api/fea") && res.request().method() === "POST", { timeout: 120_000 });
  const coarseRun = page.waitForResponse((res) => res.url().endsWith("/api/fea/estimate"), { timeout: 120_000 });
  await box.fill("Will it hold 5 kg on the shelf?");
  await box.press("Enter");
  await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 120_000 });
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  await expect(page.getByText(/safety factor \d+\.\d\d against PETG's tensile strength/)).toBeVisible();
  await expect(page.getByText(/under 49 N \(≈ 5\.0 kg\)/)).toBeVisible();
  // the answer is the fine mesh's, and says how much the coarse mesh differs (2026-12-16: the coarse run is the first
  // estimate, and no normal-mesh run is made beside the fine one any more): both figures, each its own mesh's, and
  // the direction
  await expect(page.getByText(/From the fine mesh; the coarse mesh gives \d+\.\d\d/)).toBeVisible();
  const fine = await (await fineRun).json();
  const first = await (await coarseRun).json();
  expect(fine.mesh.dofs).toBeGreaterThan(first.data.mesh.dofs);
  const f = fine.results.safety_factor_p99, c = first.data.results.safety_factor_p99;
  expect(Math.abs(c / f - 1)).toBeGreaterThan(0.005);      // on this bracket the two meshes do differ
  await expect(page.getByText(`safety factor ${f.toFixed(2)} against PETG's tensile strength`)).toBeVisible();
  await expect(page.getByText(`From the fine mesh; the coarse mesh gives ${c.toFixed(2)} (${Math.abs(100 * (c / f - 1)).toFixed(0)} % ${c > f ? "higher" : "lower"}), so the mesh moves the answer by about that much.`)).toBeVisible();
  await expect(page.getByText("FEA · gmsh + scikit-fem")).toBeVisible();
});

test("sizing from plain language: lightest bracket for 5 kg at SF 2, saved as a new version", async ({ page }) => {
  test.setTimeout(420_000);  // the answer is confirmed on the fine mesh (about a minute on an idle Mac, 2–3× that here)
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill("Make it as light as possible while still holding 5 kg with a safety factor of 2");
  await box.press("Enter");
  // the search streams in: runs appear (and the trade-off chart draws) before it finishes
  await expect(page.getByTestId("opt-live")).toContainText(/[2-9] FEA runs so far/, { timeout: 120_000 });
  await expect(page.getByTestId("opt-live").getByTestId("opt-chart")).toBeVisible();
  await expect(page.getByTestId("opt-result")).toBeVisible({ timeout: 360_000 });
  await expect(page.getByTestId("opt-result").getByTestId("opt-chart")).toBeVisible();
  await expect(page.getByTestId("opt-result")).toContainText(/Thickness 4 → 3\.3 mm/);   // the hot spot decides (2.5 mm by the 99th percentile alone)
  await expect(page.getByText("v2", { exact: true })).toBeVisible();
  await expect(page.getByTestId("fea-results")).toBeVisible({ timeout: 90_000 });
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  await expect(page.getByText(/finite-element runs:/)).toBeVisible();
});

test("FEA: two load cases on a bracket, the governing one and the envelope", async ({ page }) => {
  test.setTimeout(150_000);
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByTestId("fea-add-case").click();  // 25 N sideways (+Y) on the same faces
  const solved = page.waitForResponse((res) => res.url().endsWith("/api/fea") && res.request().method() === "POST");
  await page.getByRole("button", { name: "Run analysis (2 load cases)" }).click();
  const run = await (await solved).json();
  const table = page.getByTestId("fea-case-table");
  await expect(table).toBeVisible({ timeout: 90_000 });
  await expect(table.locator("tbody tr")).toHaveCount(3);  // two cases and the envelope
  await expect(page.getByTestId("fea-case-0")).toContainText("50 N −Z");
  await expect(page.getByTestId("fea-case-1")).toContainText("25 N +Y");
  await expect(table.getByText("governs")).toHaveCount(1);
  // the headline tiles are the governing case; its reactions balance its own load
  await expect(page.getByTestId("fea-shown-case")).toContainText("load case “50 N −Z”");
  await expect(page.getByTestId("fea-results").getByText(/reactions -?0\.0 \/ -?0\.0 \/ 50\.0 N/)).toBeVisible();
  await page.getByTestId("fea-case-1").click();
  await expect(page.getByTestId("fea-results").getByText(/reactions -?0\.0 \/ -25\.0 \/ -?0\.0 N/)).toBeVisible();
  await expect(page.getByTestId("fea-legend-case")).toHaveText("Load case: 25 N +Y");
  await page.getByTestId("fea-case-envelope").click();
  await expect(page.getByTestId("fea-legend-case")).toHaveText("Envelope of 2 load cases");
  await expect(page.getByText(/2 load cases on the same supports/)).toBeVisible();
  // The "lowest factor" line belongs to what is shown: a case's own factor and basis beside that case's p99 tile
  // (it used to take the lowest of the whole run, so the 25 N case showed the 50 N case's factor), and on the
  // envelope the lowest of the cases, naming the case.
  type V = { load_factor: number; load_basis: string; load_is: string };
  const fmt = (x: number) => x.toPrecision(3);
  const tile = page.getByTestId("fea-results").locator("div.font-mono").first();
  const line = (v: V, p99: number) => v.load_basis !== "p99" && v.load_factor < p99 - 0.005;
  for (const i of [0, 1]) {
    const c = run.cases[i];
    const own: V = c.verdict;
    expect(own.load_factor).toBeLessThanOrEqual(c.results.safety_factor_p99 + 1e-9);  // the lowest of its three measures
    await page.getByTestId(`fea-case-${i}`).click();
    await expect(tile).toHaveText(fmt(c.results.safety_factor_p99));
    if (line(own, c.results.safety_factor_p99)) {
      await expect(page.getByTestId("fea-lowest-factor")).toHaveText(fmt(own.load_factor));
      await expect(page.getByTestId("fea-lowest")).toContainText(own.load_is.slice(1));  // its first letter is a capital there
    } else {
      await expect(page.getByTestId("fea-lowest")).toHaveCount(0);
    }
  }
  const lowest = run.cases.reduce((a: { verdict: V }, b: { verdict: V }) => (b.verdict.load_factor < a.verdict.load_factor ? b : a));
  expect(lowest.verdict.load_factor).toBeCloseTo(run.verdict.load_factor, 9);  // the run's verdict is the lowest case's
  await page.getByTestId("fea-case-envelope").click();
  if (line(lowest.verdict, run.envelope.safety_factor_p99)) {
    await expect(page.getByTestId("fea-lowest")).toContainText(`Lowest of the individual cases, in “${lowest.name}”`);
    await expect(page.getByTestId("fea-lowest-factor")).toHaveText(fmt(lowest.verdict.load_factor));
  }
});

test("FEA: vibration modes of a bolted bracket", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByTestId("fea-kind-modal").click();
  await expect(page.getByTestId("modal-support-note")).toContainText("free in space");
  await page.getByRole("button", { name: "Suggest" }).click();
  await expect(page.getByTestId("modal-support-note")).toContainText("2 fixed faces");
  // a vibration run has no load: the fixed faces stay marked, the loaded face and its arrow do not
  const marks = page.locator("canvas[data-sim-markers]").first();
  await expect(marks).toHaveAttribute("data-sim-markers", /\bfixed\b/);
  await expect(marks).not.toHaveAttribute("data-sim-markers", /\b(load|arrow)\b/);
  await page.getByTestId("fea-kind-static").click();    // the same set-up as a stress run does carry the load, face and arrow
  await expect(marks).toHaveAttribute("data-sim-markers", /\bfixed\b.*\bload\b.*\barrow\b/);
  await page.getByTestId("fea-kind-modal").click();
  await expect(marks).toHaveAttribute("data-sim-markers", /\bfixed\b/);
  await expect(marks).not.toHaveAttribute("data-sim-markers", /\b(load|arrow)\b/);
  await page.getByTestId("modal-run").click();
  const results = page.getByTestId("modal-results");
  await expect(results).toBeVisible({ timeout: 90_000 });
  await expect(page.getByTestId("modal-table").locator("tbody tr")).toHaveCount(6);
  const f1 = await page.getByTestId("modal-f1").innerText();
  expect(f1).toMatch(/^\d{3} Hz$/);  // a few hundred hertz for a bolted PETG bracket
  await expect(page.getByTestId("modal-legend")).toContainText(`Mode 1 · ${f1}`);
  await expect(page.getByTestId("modal-mass-note")).toContainText("how strongly shaking the supports along X, Y or Z excites this mode");
  await page.getByTestId("modal-row-3").click();
  await expect(page.getByTestId("modal-legend")).toContainText("Mode 3 ·");
  await page.getByTestId("modal-animate").uncheck();
  await expect(results).toContainText("Fixed faces are held rigidly");
});

test("FEA: a face can be put on a sliding support, and a face has one role at a time", async ({ page }) => {
  await page.goto("/parts");
  const prompt = page.getByPlaceholder(/Say what you want to make/).first();
  await prompt.fill("Make a 60 x 40 x 20 mm block");
  await prompt.press("Enter");
  await expect(page.getByText("→ v1")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  const slider = page.getByTestId("fea-pick-slider"), fixed = page.getByTestId("fea-pick-fixture");
  await expect(slider).toContainText("Sliding faces (rollers, pins)");
  await slider.click();
  await expect(page.getByText(/Click faces in the viewport to put them on sliding supports/)).toBeVisible();
  // a new canvas is 300 x 150 until it is laid out; its middle is somewhere else then
  await expect.poll(async () => (await page.locator("canvas").first().boundingBox())?.height ?? 0).toBeGreaterThan(400);
  // every click takes its point from the canvas rectangle in the very read that finds the viewer's drawn frame:
  // the committed design, ready for it, a frame of this size and of the camera as it is now (its revision is
  // bumped when Fit or a view preset moves it): a frame left over from before cannot match
  const clickMid = async () => {
    const h = await page.waitForFunction(() => {
      const c = document.querySelector("canvas"); if (!c) return false;
      const r = c.getBoundingClientRect(), d = c.getAttribute("data-view-design"), f = c.getAttribute("data-view-frame") ?? "";
      if (!d || c.getAttribute("data-view-ready") !== d || r.height <= 400) return false;
      if (!f.startsWith(`${d}|${Math.round(r.width)}x${Math.round(r.height)}|${c.getAttribute("data-view-rev") ?? 0}|`)) return false;
      return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
    });
    const m = (await h.jsonValue()) as { x: number; y: number };
    await page.mouse.click(m.x, m.y);
  };
  await clickMid();                                           // the block fills the middle of the view
  await expect(slider.locator("span").last()).toHaveText("1");
  await fixed.click();
  await clickMid();                                           // the same face, now fixed instead
  await expect(fixed.locator("span").last()).toHaveText("1");
  await expect(slider.locator("span").last()).toHaveText("0");
  // generative design says it leaves sliding supports out
  await slider.click();
  await clickMid();
  await expect(slider.locator("span").last()).toHaveText("1");
  await page.getByTestId("fea-mode-generate").click();
  await expect(page.getByTestId("gen-sliders-note")).toContainText("1 sliding support is left out");
});

test("FEA: on a phone-width screen the vibration legend is one line until it is opened", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByTestId("fea-kind-modal").click();
  await page.getByRole("button", { name: "Suggest" }).click();
  await page.getByTestId("modal-run").click();
  await expect(page.getByTestId("modal-results")).toBeVisible({ timeout: 90_000 });
  const legend = page.getByTestId("modal-legend"), body = page.getByTestId("modal-legend-body");
  await expect(legend).toContainText("Mode 1 ·");
  await expect(body).toBeHidden();
  expect((await legend.boundingBox())!.height).toBeLessThan(50);       // a title and a button, not the key
  await page.getByTestId("modal-legend-toggle").click();
  await expect(body).toBeVisible();
  await expect(body).toContainText("moves most");
  await page.getByTestId("modal-legend-toggle").click();
  await expect(body).toBeHidden();
});

// ---------------------------------------------------------------------------------------------------------------
// A strength question from the chat: a first estimate on the coarse mesh while the fine check runs, then the written
// answer on the tab the question opened. (On the 2-vCPU server the question took 77 s with nothing but a counter, and
// its written answer was on the other tab.) The fine check's response is held back here until the estimate has been
// looked at; every solve is real.
const QUESTION = "Will it hold 5 kg on the shelf?";
async function askOnBracket(page: import("@playwright/test").Page, refuseFine = false) {
  let release = () => {};
  const held = new Promise<void>((ok) => { release = ok; });
  await page.route(/\/api\/fea$/, async (route) => {
    if (refuseFine) {
      await held;
      return route.fulfill({ status: 503, json: { error: "Busy", errors: ["Busy"] } });
    }
    const res = await route.fetch({ timeout: 0 });
    await held;
    await route.fulfill({ response: res }).catch(() => undefined);   // the page may have closed
  });
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill(QUESTION);
  await box.press("Enter");
  return release;
}
const ANSWER = /Holds with margin: safety factor \d+\.\d\d against PETG's tensile strength \(\d+ MPa\) under 49 N \(≈ 5\.0 kg\)/;

test("a strength question: a first estimate named as one, then the written answer on the Strength tab and in the chat", async ({ page }) => {
  test.setTimeout(240_000);
  const release = await askOnBracket(page);
  const card = page.getByTestId("ask-fea");
  await expect(card).toHaveAttribute("data-stage", "estimate", { timeout: 120_000 });   // the question opened the Strength tab
  await expect(card).toHaveAttribute("role", "status");                                   // read out, like the tab's other results
  const first = page.getByTestId("ask-estimate");
  await expect(first).toContainText("First estimate on a coarse mesh, the fine check is running:");
  await expect(first).toContainText(/holds with margin, safety factor \d+\.\d\d under 49 N \(≈ 5\.0 kg\)/);
  await expect(first).toContainText(/The coarse mesh has [\d,.\s]+ unknowns and took \d+ s/);
  // review R5, 12: the promise says exactly what is kept (the answer compares the coarse figure, and names its verdict
  // if the two differ) and what is not
  await expect.soft(first).toContainText("It is not the result: it is not drawn on the part, stored with the version or graded");
  await expect.soft(first).toContainText("The answer written into the conversation is the fine mesh's; it will say how this coarse figure compares, and name this verdict if the two differ.");
  await expect(card).toContainText("Fine check running.");
  await expect(card.getByTestId("ask-elapsed")).toHaveText(/^\d+ s$/);
  await expect(card).toBeInViewport();
  // an estimate is words only: no result, nothing on the part, the button still says it is solving
  await expect(page.getByTestId("fea-results")).toHaveCount(0);
  await expect(page.getByTestId("fea-verdict")).toHaveCount(0);
  await expect(page.getByTestId("fea-legend")).toHaveCount(0);
  await expect(page.getByRole("button").filter({ hasText: "Meshing and solving" })).toBeDisabled();
  const estimateSf = (await first.innerText()).match(/safety factor (\d+\.\d\d)/)![1];
  // the user goes back to the conversation: the estimate is there too, and no answer has been written into it
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  await expect(page.getByTestId("ask-chat")).toContainText(`holds with margin, safety factor ${estimateSf}`);
  await expect(page.getByTestId("ask-chat")).toBeInViewport();
  await expect(page.getByRole("log", { name: "Conversation" })).not.toContainText("safety factor");
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await expect(page.getByTestId("ask-estimate")).toBeVisible();     // still the estimate after coming back
  release();
  // the fine result replaces the estimate, with the written answer on this tab
  await expect(card).toHaveAttribute("data-stage", "answer", { timeout: 120_000 });
  const answer = page.getByTestId("ask-answer");
  await expect(answer).toContainText(ANSWER);
  await expect(answer).toContainText(`From the fine mesh; the coarse mesh gives ${estimateSf} (`);   // the estimate's own figure
  await expect(answer).toContainText("It is also in the Chat tab.");
  await expect(card).toBeInViewport();
  await expect(page.getByTestId("ask-estimate")).toHaveCount(0);
  await expect(card).not.toContainText("First estimate");            // they agree on the verdict: nothing more is said of it
  await expect(page.getByRole("status").filter({ hasText: "Answer to your question" })).toContainText(ANSWER);
  await expect(page.getByRole("status").filter({ hasText: "Analysis finished" })).toHaveCount(0);   // announced once, by the answer
  await expect(page.getByTestId("fea-results")).toBeVisible();
  await expect(page.getByTestId("fea-verdict")).toContainText(/^Verdict: holds with margin, on a safety factor of \d/);
  // the fine mesh's own figure, which the coarse one is not
  const fineSf = (await answer.innerText()).match(/safety factor (\d+\.\d\d) against/)![1];
  expect(fineSf).not.toBe(estimateSf);
  expect(Number(await page.getByTestId("fea-results").locator("div.font-mono").first().innerText())).toBeCloseTo(Number(fineSf), 2);
  // and in the conversation, once: there the answer is the message, so the card is gone
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  await expect(page.getByRole("log", { name: "Conversation" }).getByText(ANSWER)).toHaveCount(1);
  await expect(page.getByTestId("ask-chat")).toHaveAttribute("data-stage", "none");
  await expect(page.getByTestId("ask-chat")).toBeEmpty();
  // the answer can be put away on the Strength tab; the result stays
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await page.getByRole("button", { name: "Hide this answer" }).click();
  await expect(card).toHaveAttribute("data-stage", "none");
  await expect(card).toBeEmpty();
  await expect(page.getByTestId("fea-results")).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "Analysis finished" })).toHaveCount(0);   // nor afterwards
  // review R5, 14: a run the user starts now is its own run, and is announced as any other (the put-away card kept it silent)
  await page.getByRole("button", { name: "Run analysis" }).click();
  await expect(page.getByRole("status").filter({ hasText: /Analysis finished, safety factor from the 99th-percentile stress \d/ })).toHaveCount(1, { timeout: 120_000 });
  await expect(card).toHaveAttribute("data-stage", "none");
});

test("a strength question: the fallback mesh is named while it runs, and a retry keeps its own fine result when the fallback comes late", async ({ page }) => {
  test.setTimeout(240_000);
  // Review R5, 13. The first fine check is refused as a busy server refuses it; the normal-mesh fallback is real and held
  // back until the user's retry of the fine mesh (real) has finished.
  const busy = "The server is busy with other people's parts and analyses, so this was not started.";
  const started = page.waitForRequest((r) => r.url().endsWith("/api/fea") && r.postDataJSON().quality === "normal", { timeout: 120_000 });
  let fine = 0, release = () => {};
  const held = new Promise<void>((ok) => { release = ok; });
  await page.route(/\/api\/fea$/, async (route) => {
    const quality = route.request().postDataJSON().quality;
    if (quality === "fine" && fine++ === 0) return route.fulfill({ status: 503, json: { error: busy, errors: [busy] } });
    if (quality !== "normal") return route.continue();
    const res = await route.fetch({ timeout: 0 });
    await held;
    await route.fulfill({ response: res }).catch(() => undefined);
  });
  await page.goto("/parts");
  await page.getByText("L-Bracket", { exact: true }).click();
  await expect(page.getByText("v1", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill(QUESTION);
  await box.press("Enter");
  const card = page.getByTestId("ask-fea");
  await expect.soft(card).toHaveAttribute("data-stage", "fallback", { timeout: 60_000 });
  await expect.soft(page.getByTestId("ask-fallback")).toContainText(`The fine check did not finish (${busy}). The normal mesh is being solved to answer from instead`);
  await expect.soft(card).not.toContainText("Fine check running");
  await expect(page.getByRole("alert").filter({ hasText: busy })).toBeVisible();
  await started;
  const retried = page.waitForResponse((res) => res.url().endsWith("/api/fea") && res.request().postDataJSON().quality === "fine" && res.status() === 200, { timeout: 120_000 });
  await page.getByRole("button", { name: "Run analysis" }).click();
  const fineRun = await (await retried).json();
  const dofs = `${fineRun.mesh.dofs.toLocaleString("en-US")} dofs`;
  await expect(page.getByText(dofs)).toBeVisible();
  await expect.soft(card).toHaveAttribute("data-stage", "none");       // the retry is the user's own run: the question's card is gone
  await finishObsoleteSolve(page, release);
  await expect(page.getByRole("button", { name: "fine", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText(dofs)).toBeVisible();                  // still the fine mesh's result
  await expect(page.getByRole("status").filter({ hasText: "Analysis finished" })).toHaveCount(1);
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  await expect(page.getByRole("log", { name: "Conversation" })).not.toContainText("This is the normal mesh: the fine-mesh check didn't finish");
});

test("a strength question at phone width: an estimate that disagrees with the fine check is said plainly, with a measured expected time", async ({ page }) => {
  test.setTimeout(240_000);
  await page.setViewportSize({ width: 390, height: 844 });
  // The coarse and fine solves are real. On the way back the estimate's verdict is set to one the fine mesh will not
  // give, and the expected time to what a server that has timed three fine checks sends.
  await page.route(/\/api\/fea\/estimate$/, async (route) => {
    const res = await route.fetch({ timeout: 0 });
    const est = await res.json();
    expect(Object.keys(est).sort()).toEqual(["data", "expected", "quality"]);   // the estimate and nothing after it
    expect(est.quality).toBe("coarse");
    expect(est.data.surface).toBeUndefined();                       // it carries nothing a result is drawn from
    expect(est.data.verdict.text).toBe("holds with margin");
    est.data.verdict = { ...est.data.verdict, text: "likely to fail", safety_factor: 0.93 };
    est.expected = { fine_s: 42, runs: 3 };
    await route.fulfill({ response: res, json: est });
  });
  const release = await askOnBracket(page);
  const card = page.getByTestId("ask-fea");
  await expect(card).toHaveAttribute("data-stage", "estimate", { timeout: 120_000 });
  await expect(page.getByTestId("ask-estimate")).toContainText("likely to fail, safety factor 0.93 under 49 N");
  await expect(page.getByTestId("ask-expected")).toHaveText(
    "Expect about 40 s in all: this coarse run's time, scaled by the last 3 fine checks timed on this server.");
  const fits = async () => {
    await expect(card).toBeInViewport({ ratio: 0.99 });
    const b = (await card.boundingBox())!;
    expect(b.x).toBeGreaterThanOrEqual(0);
    expect(b.x + b.width).toBeLessThanOrEqual(390);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);  // no sideways scrolling
  };
  await fits();
  release();
  await expect(card).toHaveAttribute("data-stage", "answer", { timeout: 120_000 });
  const said = /The first estimate on the coarse mesh said “likely to fail” \(safety factor 0\.93\); the fine mesh says “holds with margin” \(\d+\.\d\d\), and that is the answer\./;
  const answer = page.getByTestId("ask-answer");
  await expect(answer).toContainText(ANSWER);
  await expect(answer).toContainText(said);
  await fits();
  await expect(page.getByTestId("fea-verdict")).toContainText("Verdict: holds with margin");   // the result is the fine mesh's
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log.getByText(said)).toHaveCount(1);
  await expect(log.getByText(said)).toBeInViewport();
});

test("a strength question: changing the set-up while it runs drops the estimate and the result, as before", async ({ page }) => {
  test.setTimeout(240_000);
  const release = await askOnBracket(page);
  const card = page.getByTestId("ask-fea");
  await expect(card).toHaveAttribute("data-stage", "estimate", { timeout: 120_000 });
  await page.locator("label", { hasText: "Force (N)" }).locator("input").fill("60");
  await expect(card).toHaveAttribute("data-stage", "none");         // the estimate was for 49 N
  await expect(card).toBeEmpty();
  await expect(page.getByText("The set-up changed while this was being solved, so that result is not shown. Run it again.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Run analysis" })).toBeEnabled();
  await finishObsoleteSolve(page, release);
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  await expect(page.getByRole("log", { name: "Conversation" }).getByText(ANSWER)).toHaveCount(0);
  await page.getByRole("tab", { name: "Strength", exact: true }).click();
  await expect(card).toHaveAttribute("data-stage", "none");
  await expect(page.getByTestId("fea-results")).toHaveCount(0);
});

async function finishObsoleteSolve(page: import("@playwright/test").Page, release: () => void) {
  const notes: string[] = [];
  page.on("request", (req) => { if (req.url().endsWith("/notes")) notes.push(req.url()); });
  const solve = page.waitForResponse(/\/api\/fea$/, { timeout: 120_000 });
  release();
  await (await solve).finished();
  await page.waitForTimeout(500);
  expect(notes).toEqual([]);
}

test("editing the bracket while fine runs leaves the new version's chat alone", async ({ page }) => {
  test.setTimeout(240_000);
  const release = await askOnBracket(page);
  await expect(page.getByTestId("ask-estimate")).toBeVisible({ timeout: 120_000 });
  await page.getByRole("tab", { name: "Chat", exact: true }).click();
  const box = page.getByPlaceholder(/Describe a change/);
  await box.fill("make it 20% wider");
  await box.press("Enter");
  await expect(page.getByText("v2", { exact: true }).first()).toBeVisible({ timeout: 120_000 });
  await finishObsoleteSolve(page, release);
  await expect(page.getByRole("log", { name: "Conversation" }).getByText(ANSWER)).toHaveCount(0);
});

test("an obsolete fine failure does not start the normal mesh", async ({ page }) => {
  test.setTimeout(240_000);
  const meshes: string[] = [];
  page.on("request", (req) => { if (req.url().endsWith("/api/fea")) meshes.push(req.postDataJSON().quality); });
  const release = await askOnBracket(page, true);
  await expect(page.getByTestId("ask-estimate")).toBeVisible({ timeout: 120_000 });
  await page.locator("label", { hasText: "Force (N)" }).locator("input").fill("60");
  await expect(page.getByTestId("ask-fea")).toHaveAttribute("data-stage", "none");
  await finishObsoleteSolve(page, release);
  expect(meshes).toEqual(["fine"]);
});
