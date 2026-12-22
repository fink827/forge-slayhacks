import type { GenResult } from "./types/generative";
import type { TourSystem } from "./store/core";

const num = (v: unknown) => (typeof v === "number" ? (Number.isInteger(v) ? String(v) : String(+v.toFixed(2))) : String(v));

/** What the guided demo says about a finished generative run. Every figure is read from the run itself.
 *  The method decides the wording: only FORGE's separate quadratic-tetrahedron solver ("p2-tet") is called a
 *  different solver; the voxel fallback is the optimiser's own model. The stiffness comparison is said either way
 *  it went: below 1 the result is less stiff than the original, and the caption says so. It is the ratio of peak
 *  deflections, so it is called an estimate. The mass is the one delivered, beside the original's. */
export function genOutcome(r: Pick<GenResult, "mass" | "verification">): { caption: string; credit: string } {
  const v = r.verification;
  const sf = v.results.safety_factor_p99.toFixed(2);
  const was = v.original?.safety_factor_p99;
  // the 99th-percentile factor, said as that; and the governing verdict when the check gives one (it can be lower)
  const sfText = (was != null && Number.isFinite(was) ? `Safety factor ${was.toFixed(2)} → ${sf}` : `Safety factor ${sf}`) +
    " (99th percentile of stress)";
  const g = v.verdict;
  const governs = g && Number.isFinite(g.safety_factor) ? ` Governing safety factor ${g.safety_factor.toFixed(2)}: ${g.text}.` : "";
  const k = v.comparison?.stiffness_ratio;
  const est = `estimated from peak deflection${v.method === "voxel" ? ", on different meshes" : ""}`;
  // within 2 % either way, said as about the same, with the ratio to three places: rounding must not hide the side
  const stiff = k == null || !Number.isFinite(k) ? ""
    : Math.abs(k - 1) < 0.02 ? ` About as stiff as the original under the same load (ratio ${k.toFixed(3)}, ${est}).`
    : k >= 1 ? ` About ${k.toFixed(k < 1.1 ? 2 : 1)} times as stiff as the original under the same load (${est}).`
    : ` Less stiff than the original: about ${k.toFixed(2)} times its stiffness under the same load (${est}).`;
  const mass = `${r.mass.original_g.toFixed(1)} g → ${r.mass.generated_g.toFixed(1)} g (${r.mass.saved_pct.toFixed(1)} % saved)`;
  return v.method === "p2-tet"
    ? { credit: "a generative redesign checked by a second solver",
        caption: `Generative design: ${mass}, then checked by a different solver on a new mesh. ${sfText}.${governs}${stiff} The result is a mesh, not an editable part.` }
    : { credit: "a generative redesign checked only with the optimiser's own voxel model (weaker evidence)",
        caption: `Generative design: ${mass}. Checked only with the optimiser's own voxel model, which is weaker evidence. ${sfText}.${governs}${stiff}` };
}

/** What the guided demo says about its change to the robot base, read from the Systems page's answer:
 *  the edit itself, then the linked values that followed it, or why it was refused. */
export function systemsOutcome(r: Pick<TourSystem, "part" | "param" | "ok" | "rows" | "failing" | "errors" | "unfinished">): string {
  if (r.unfinished) return `A whole machine: this step did not finish. ${r.unfinished} The demo goes on.`;
  const rows = r.rows ?? [];
  const at = rows.findIndex((x) => x.ref === `${r.part}.${r.param}`);
  const first = at >= 0 ? rows[at] : undefined;
  const rest = rows.filter((_, i) => i !== at);
  const edit = first ? `${first.ref} ${num(first.before)} → ${num(first.after)}` : `The change to ${r.part}.${r.param}`;
  if (!r.ok) return `A whole machine: ${edit} was refused, and nothing changed. ${(r.errors ?? []).slice(0, 1).join(" ")}`.trim();
  const also = rest.length
    ? ` What else changed: ${rest.slice(0, 3).map((x) => `${x.ref} ${num(x.before)} → ${num(x.after)}`).join("; ")}` +
      `${rest.length > 3 ? ` and ${rest.length - 3} more` : ""}, each by its rule.`
    : " Nothing else is linked to it.";
  const checks = r.failing?.length ? ` Rebuilt and checked: ${r.failing.join(" and ")} now fail${r.failing.length === 1 ? "s" : ""}.` : " Rebuilt and checked: no check fails.";
  return `A whole machine: ${edit}.${also}${checks}`;
}

/** The first reason of a refusal, cut to its headline: up to the first semicolon or full stop, and no further than
 *  its second clause ("Interference between parts: 22 pairs of parts overlap"). The page's card has all of it. */
export const shortReason = (s: string) => s.split(/;|\.(?:\s|$)/)[0].split(": ").slice(0, 2).join(": ").trim();

/** What the short demo says when the robot base refuses its change, read from the Systems page's answer. */
export function refusedOutcome(r: Pick<TourSystem, "part" | "param" | "rows" | "errors">): string {
  const row = (r.rows ?? []).find((x) => x.ref === `${r.part}.${r.param}`);
  const edit = row ? `${row.ref} ${num(row.before)} → ${num(row.after)}` : `the change to ${r.part}.${r.param}`;
  const why = shortReason(r.errors?.[0] ?? "");
  return `The robot base refused ${edit}, and nothing changed.${why ? ` Why: ${why}.` : ""} The card on the page lists every reason.`;
}
