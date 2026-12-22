// What a link to FORGE shows where it is pasted: a title, two lines and a 1200 x 630 picture. The ready-made pictures are in
// public/og (backend/scripts/share_cards.py); a shared machine's is drawn by the server from its own solids
// (backend/forge/systems/share_card.py). Server-side code: the pages' metadata is made from it.
import type { Metadata } from "next";
import made from "@/data/made-machines.json";
import home from "@/data/home-machines.json";

export interface Checks { pass: number; warn: number; fail: number; unknown: number }

const SIZE = { width: 1200, height: 630 };
const AI = "Proposed by FORGE’s own small AI model; ordinary code built it in CAD and checked it.";
const CODE = "Built in CAD and checked by FORGE’s code.";

export function preview(title: string, description: string, image: string, alt: string, heading = title): Metadata {
  return {
    title, description,
    openGraph: { type: "website", siteName: "FORGE", title: heading, description, images: [{ url: image, ...SIZE, alt }] },
    twitter: { card: "summary_large_image", title: heading, description, images: [{ url: image, alt }] },
  };
}

/** What the checks say. A warning or a failure is always counted, and named when its title is known. */
export function checksSaid(c: Checks, warnings: string[] = [], failing: string[] = []): string {
  const all = c.pass + c.warn + c.fail + c.unknown;
  if (c.pass === all) return all === 1 ? "The one check passes" : `All ${all} checks pass`;
  const named = (n: number, one: string, many: string, titles: string[]) =>
    n ? `${n} ${n === 1 ? one : many}${titles.length ? `: ${titles.map((t) => t[0].toLowerCase() + t.slice(1)).join(", ")}` : ""}` : "";
  return [`${c.pass} of ${all} checks pass`, named(c.fail, "fails", "fail", failing), named(c.warn, "warns", "warn", warnings),
    c.unknown ? `${c.unknown} without a result` : ""].filter(Boolean).join(", ");
}

const sizeSaid = (s?: number[] | null) => (s?.length ? `${s.map((v) => +v.toFixed(1)).join(" × ")} mm` : "");
const figures = (parts?: number | null, size?: number[] | null) => [parts ? `${parts} part${parts === 1 ? "" : "s"}` : "", sizeSaid(size)].filter(Boolean).join(", ");
const sentences = (...all: string[]) => all.filter(Boolean).map((s) => (/[.!?…”]$/.test(s) ? s : `${s}.`)).join(" ");
const cut = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s);

/** /systems with nothing in its address. */
export const MACHINE = preview("A machine, built and checked · FORGE",
  "Real CAD parts that fit and move. Change a size and everything linked follows. Ordinary code builds and checks every part.",
  "/og/machine.jpg", "FORGE: a two-wheel robot base in 3D, drawn from its CAD parts.");

export interface Shared { name: string; parts: number | null; size_mm: number[] | null; checks: Checks | null; warnings: string[]; failing: string[]; v: number }

/** /systems?share=…: `facts` is the answer of /api/systems/share/<token>/about. */
export function shared(token: string, facts: Shared): Metadata {
  const said = sentences(figures(facts.parts, facts.size_mm), facts.checks ? checksSaid(facts.checks, facts.warnings, facts.failing) : "", CODE);
  return preview(`${facts.name} · FORGE`, cut(said, 300), `/api/systems/share/${token}/preview?v=${facts.v}`,
    `FORGE: ${facts.name} in 3D, drawn from its CAD parts, with its parts, size and checks.`, facts.name);
}

/** The preview of /systems (and of /table) for an address that names a machine; null for one that names none. */
export async function forAddress(q: Record<string, string | string[] | undefined>): Promise<Metadata | null> {
  const one = (k: string) => (typeof q[k] === "string" ? (q[k] as string) : "");
  const token = one("share");
  if (/^[A-Za-z0-9_-]{16,64}$/.test(token)) {
    try {
      const r = await fetch(`${process.env.FORGE_API_URL}/api/systems/share/${token}/about`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
      if (r.ok) return shared(token, (await r.json()) as Shared);
    } catch { /* the server did not answer: the page's own preview stands in */ }
    return null;
  }
  const m = made.machines.find((x) => x.id === one("made"));
  if (m) {
    return preview(`${m.name} · made by FORGE’s AI`, cut(sentences(`“${m.request}”`, figures(m.parts, m.size_mm), checksSaid(m.checks, m.warnings), AI), 400),
      `/og/made-${m.id}.jpg`, `FORGE: ${m.name} in 3D, with the sentence that asked for it and what its checks say.`, m.name);
  }
  const ex = home.machines.find((x) => x.id === one("example"));
  if (ex) {
    return preview(`${ex.name} · FORGE`, sentences(figures(ex.parts, ex.size_mm), checksSaid(ex.checks), CODE),
      `/og/${ex.id}.jpg`, `FORGE: ${ex.name} in 3D, with its parts, size and checks.`, ex.name);
  }
  return null;
}
