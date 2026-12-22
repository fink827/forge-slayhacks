// The words on "Save a picture" (lib/poster.ts draws them), taken from what the machine page is showing.
import { fmtVal, type ArchResult, type SysBuild, type SysCheck, type SysStatus } from "@/lib/systems";
import { pngFile, poster, type PosterFacts, type Shot } from "@/lib/poster";

export interface OnScreen {
  build: SysBuild;
  /** A model's proposal, when the machine came from one. */
  proposal?: { r: ArchResult; request: string; recorded?: string } | null;
  /** Changes made since it was opened. */
  changes: number;
  checks: SysCheck[];
  worst: SysStatus;
  /** The status line's words. */
  verdict: string;
  explode: number;
}

const NOTE = { fail: "Fails", warn: "Warning", unknown: "No result" } as const;

export function pictureFacts({ build, proposal, changes, checks, worst, verdict, explode }: OnScreen): PosterFacts {
  const label = (id: string) => build.parts.find((p) => p.id === id)?.label ?? id;
  const parts = build.parts.length, unweighed = build.mass.without_mass;
  const who = !proposal ? "" : proposal.recorded ? `Proposed by ${proposal.r.provider}, in a recording. `
    : `Proposed by ${proposal.r.own ? "FORGE’s own small AI model" : proposal.r.provider}, which can be wrong. `;
  return {
    name: build.spec.name,
    sentence: proposal?.request,
    since: proposal && changes ? `Changed since: ${changes} change${changes === 1 ? "" : "s"}.` : undefined,
    figures: [`${build.bbox.size.map((v) => fmtVal(v)).join(" × ")} mm`, `${parts} part${parts === 1 ? "" : "s"}`,
      `${build.mass.made_g.toFixed(0)} g${unweighed.length ? ` without ${unweighed.map(label).join(", ")}` : ""}`],
    verdict,
    tone: worst,
    notes: checks.filter((c) => c.status !== "pass").sort((a, b) => Object.keys(NOTE).indexOf(a.status) - Object.keys(NOTE).indexOf(b.status))
      .map((c) => ({ text: `${NOTE[c.status as keyof typeof NOTE]}: ${c.title}`, tone: c.status as keyof typeof NOTE })),
    apart: explode > 0,
    by: `${who}Built in CAD and checked by FORGE’s code.`,
  };
}

/** The poster of what is on screen, as a file; null while there is no view to draw. */
export function picturePoster(shot: Shot | null, on: OnScreen): File | null {
  if (!shot) return null;
  const canvas = poster(shot, pictureFacts(on));
  return canvas && pngFile(canvas, on.build.spec.name);
}
