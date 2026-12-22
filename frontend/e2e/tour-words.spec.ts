import { test, expect } from "@playwright/test";
import { genOutcome, refusedOutcome, shortReason, systemsOutcome } from "../src/lib/tourWords";

// The demo's wording about a generative result depends on how it was verified. No browser needed.
const result = (method: "p2-tet" | "voxel") => ({
  mass: { original_g: 100, target_g: 60, generated_g: 61.25, saved_pct: 38.75 },
  verification: { method, results: { safety_factor_p99: 3.456 } },
}) as never;

test("p2-tet result: called a different solver", () => {
  const o = genOutcome(result("p2-tet"));
  expect(o.caption).toContain("100.0 g → 61.3 g (38.8 % saved), then checked by a different solver");
  expect(o.caption).toContain("Safety factor 3.46");
  expect(o.credit).toBe("a generative redesign checked by a second solver");
});

test("voxel fallback: never called a different or second solver", () => {
  const o = genOutcome(result("voxel"));
  expect(o.caption).toContain("Checked only with the optimiser's own voxel model, which is weaker evidence");
  expect(o.caption + o.credit).not.toMatch(/different solver|second solver|separate/);
  expect(o.credit).toContain("voxel model (weaker evidence)");
});

// H1 (judge pass 2026-12-14): every figure in the caption comes from the run, and a result less stiff than the
// original is said to be less stiff, never "times stiffer".
const compared = (k: number) => ({
  mass: { original_g: 100, target_g: 60, generated_g: 61.25, saved_pct: 38.75 },
  verification: { method: "p2-tet", results: { safety_factor_p99: 4.02 }, original: { safety_factor_p99: 5.36 },
                  comparison: { stiffness_ratio: k } },
}) as never;

test("stiffer than the original: the ratio and both safety factors, read from the run", () => {
  const o = genOutcome(compared(22.04));
  expect(o.caption).toContain("Safety factor 5.36 → 4.02");
  expect(o.caption).toContain("22.0 times as stiff as the original under the same load");
  expect(o.caption).not.toContain("Less stiff");
});

test("less stiff than the original: said plainly, with the ratio", () => {
  const o = genOutcome(compared(0.83));
  expect(o.caption).toContain("Less stiff than the original: about 0.83 times its stiffness under the same load (estimated from peak deflection)");
  expect(o.caption).not.toMatch(/times as stiff|stiffer/);
});

test("no comparison in the run: no stiffness claim at all", () => {
  const o = genOutcome(result("p2-tet"));
  expect(o.caption).not.toMatch(/stiff/i);
});

// M4: the demo's Systems step reports the change card's answer, nothing else
const rows = [
  { ref: "wheel_l.diameter", before: 90, after: 100 },
  { ref: "skid_front.height", before: 8.350000000000001, after: 13.350000000000001 },
  { ref: "skid_rear.height", before: 8.350000000000001, after: 13.350000000000001 },
  { ref: "wheel_r.diameter", before: 90, after: 100 },
];

test("systems step: the edit, then what else changed by its rule, then the checks", () => {
  const c = systemsOutcome({ part: "wheel_l", param: "diameter", ok: true, rows, failing: [], errors: [] });
  expect(c).toBe("A whole machine: wheel_l.diameter 90 → 100. What else changed: skid_front.height 8.35 → 13.35; " +
                 "skid_rear.height 8.35 → 13.35; wheel_r.diameter 90 → 100, each by its rule. Rebuilt and checked: no check fails.");
});

test("systems step: a failing check is named, and a refused change says nothing changed", () => {
  expect(systemsOutcome({ part: "wheel_l", param: "diameter", ok: true, rows, failing: ["Ground clearance"], errors: [] }))
    .toContain("Rebuilt and checked: Ground clearance now fails.");
  const no = systemsOutcome({ part: "wheel_l", param: "diameter", ok: false, rows: [], failing: [], errors: ["wheel_l.diameter: too large"] });
  expect(no).toBe("A whole machine: The change to wheel_l.diameter was refused, and nothing changed. wheel_l.diameter: too large");
  expect(no).not.toContain("What else changed");
});

// Codex review of fix A (M4): the percentile factor is said as that, the governing verdict is given when the check has
// one, and the stiffness comparison is called an estimate from peak deflection
test("safety factor basis: the 99th percentile is named, and a lower governing factor is reported", () => {
  const r = { mass: { original_g: 100, target_g: 60, generated_g: 61.25, saved_pct: 38.75 },
              verification: { method: "p2-tet", results: { safety_factor_p99: 1.8 }, original: { safety_factor_p99: 5.36 },
                              verdict: { safety_factor: 0.8, text: "likely to fail" }, comparison: { stiffness_ratio: 1.3 } } } as never;
  const o = genOutcome(r);
  expect(o.caption).toContain("Safety factor 5.36 → 1.80 (99th percentile of stress).");
  expect(o.caption).toContain("Governing safety factor 0.80: likely to fail.");
  expect(o.caption).toContain("About 1.3 times as stiff as the original under the same load (estimated from peak deflection)");
});

test("voxel fallback: the stiffness estimate says it compares different meshes", () => {
  const r = { mass: { original_g: 100, target_g: 60, generated_g: 61.25, saved_pct: 38.75 },
              verification: { method: "voxel", results: { safety_factor_p99: 2 }, comparison: { stiffness_ratio: 1.5 } } } as never;
  expect(genOutcome(r).caption).toContain("(estimated from peak deflection, on different meshes)");
});

test("systems step that did not finish: says so and why, never 'refused' or a change", () => {
  const c = systemsOutcome({ part: "wheel_l", param: "diameter", ok: false, rows: [], unfinished: "The machine page was left before the change was answered." });
  expect(c).toBe("A whole machine: this step did not finish. The machine page was left before the change was answered. The demo goes on.");
  expect(c).not.toMatch(/refused|What else changed/);
});

// Codex round 2: a ratio near 1 must not round onto the other side of it
test("near parity: said as about the same, with the ratio to three places", () => {
  const r = (k: number) => ({ mass: { original_g: 100, target_g: 60, generated_g: 61.25, saved_pct: 38.75 },
    verification: { method: "p2-tet", results: { safety_factor_p99: 2 }, comparison: { stiffness_ratio: k } } }) as never;
  expect(genOutcome(r(0.996)).caption).toContain("About as stiff as the original under the same load (ratio 0.996, estimated from peak deflection)");
  expect(genOutcome(r(0.996)).caption).not.toMatch(/1\.00 times|Less stiff/);
  expect(genOutcome(r(1.03)).caption).toContain("About 1.03 times as stiff");
  expect(genOutcome(r(0.95)).caption).toContain("Less stiff than the original: about 0.95 times");
});

// the short tour (16 December 2026): the robot base refuses a deck 40 mm wide; the caption gives the headline of the
// first reason the server sent, and leaves the rest to the page's card
test("short tour, refused change: the edit, that nothing changed, and the first reason's headline", () => {
  const why = "Interference between parts: 22 pairs of parts overlap: motor_l/Motor and motor_r/Motor by 58523.34 mm³; motor_l/Motor and wheel_r by 7608.19 mm³. wheel_l hits bracket_r as it turns (by 11.86 mm).";
  expect(shortReason(why)).toBe("Interference between parts: 22 pairs of parts overlap");
  expect(shortReason("wheel_l.diameter: too large")).toBe("wheel_l.diameter: too large");
  expect(shortReason("Too heavy by 3.5 g. Lighten it.")).toBe("Too heavy by 3.5 g");
  const c = refusedOutcome({ part: "deck", param: "width", rows: [{ ref: "deck.width", before: 120, after: 40 }], errors: [why] });
  expect(c).toBe("The robot base refused deck.width 120 → 40, and nothing changed. Why: Interference between parts: 22 pairs of parts overlap. The card on the page lists every reason.");
  expect(refusedOutcome({ part: "deck", param: "width", rows: [], errors: [] }))
    .toBe("The robot base refused the change to deck.width, and nothing changed. The card on the page lists every reason.");
});
