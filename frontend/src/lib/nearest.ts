// When every proposal of FORGE's own model failed a check: the machine to lead with. Apart from lib/made.ts and lib/openMade.ts, so the
// machine page loads the data of the wall only when it is needed.
import { openMade } from "./openMade";
import type { ArchResult, SysBuild } from "./systems";

/** The failed attempt, kept: it is one click away from the machine that leads. */
export interface Instead { r: ArchResult; request: string }

/** The machine of the wall (every one of them passes all its checks) nearest to `request`, opened as FORGE opens a machine of /made,
 *  with the failed attempt kept beside it. Null when there is none to lead with: the failed attempt is shown as it was. Ordinary
 *  matching of words (lib/made.ts closest): the page says the machine is the nearest it has, not that it is what was asked. */
export async function nearestFirst(r: ArchResult, request: string) {
  if (!r.own) return null;     // only FORGE's own model's failures: a run with a visitor's key keeps its last machine, and the wall is the own model's
  try {
    const m = (await import("./made")).closest(request, 1).machines[0];
    if (!m) return null;
    const o = await openMade(m.id);
    if (o.build.checks.some((c) => c.status === "fail")) return null;
    return { ...o, proposal: { ...o.proposal, instead: { r, request } satisfies Instead } };
  } catch { return null; }
}

/** What the failed attempt is, in a few words for the card that leads: how many checks fail in it. */
export function failures(build: SysBuild | null): { failed: number; of: number } {
  const c = build?.checks ?? [];
  return { failed: c.filter((x) => x.status === "fail").length, of: c.length };
}
