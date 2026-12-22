// Apart from lib/made.ts, so that the machine page does not carry the data of the whole wall.
import { systems, type ArchResult, type SysBuild } from "./systems";

/** A machine as the machine page opens it: the kept answer, and what FORGE built from it. */
export async function openMade(id: string): Promise<{ build: SysBuild; query: string; proposal: { r: ArchResult; request: string } }> {
  const m = await systems.made(id), ok = !m.build.checks.some((c) => c.status === "fail");
  const r: ArchResult = {
    ok, build: m.build, notes: [], tokens: 0, stopped_by: null, provider: "FORGE's own model", model: m.model, error: null, own: true, cached: true, made: m.date,
    attempts: [{ n: 1, ok, built: true, problems: [], parts: m.build.parts.length }],
  };
  return { build: m.build, query: `made=${encodeURIComponent(id)}`, proposal: { r, request: m.request } };
}
