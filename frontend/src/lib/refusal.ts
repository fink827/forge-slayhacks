// What a refused change says, for a person. No imports that need a browser: a test calls it directly.
import type { SysPart } from "./systems";

/** Why a change was refused, in the reader's words. The overlap check writes its pairs with the ids a
 *  specification uses ("motor_l/Motor and wheel_r by 7608.19 mm³"), which is what a model that has to repair
 *  it needs; a person reads the parts' names. Only that check's sentence is rewritten, and in it only the two
 *  parts of each pair it reports: an id is also a word ("by", "and", "parts"), so nothing is replaced by where
 *  its letters happen to stand. The refusal carries no pair ids of its own, hence the two shapes read here:
 *  "A and B by 4.00 mm³" and "A hits B as it turns (by 1.20 mm)", each at the start of a list or after its separator. */
export function refusalText(e: string, parts: Pick<SysPart, "id" | "label" | "components">[]): string {
  const head = "Interference between parts: ";
  if (!e.startsWith(head)) return e;
  const said = new Map<string, string>();
  for (const p of parts) {
    said.set(p.id, p.label);
    for (const c of p.components) {                         // a solid of a part: "motor_l/Shaft" is the left motor's shaft
      const solid = c.startsWith(`${p.id}/`) ? c.slice(p.id.length + 1) : "";
      said.set(c, !solid || p.label.toLowerCase().includes(solid.toLowerCase()) ? p.label : `${p.label} (${solid.toLowerCase()})`);
    }
  }
  const name = (id: string) => said.get(id) ?? id;         // a name the model on screen does not have stays as written
  const mm3 = (v: string) => (Number(v) >= 100 ? Math.round(Number(v)).toLocaleString("en-GB") : v);
  const part = "((?:(?!; |: |\\. ).)+?)";                    // one part of a pair: it does not run across a separator
  const pairs = new RegExp(`(^|: |; |\\. )(?:${part} and ${part} by (\\d+(?:\\.\\d+)?) mm³|${part} hits ${part} as it turns \\(by )`, "g");
  return head + e.slice(head.length)
    .replace(/^(\d+) (pairs?) of parts overlap: /, (_, n, word) => `with this change, ${n} ${word} of parts would overlap${Number(n) > 3 ? ". The three largest: " : ": "}`)
    .replace(pairs, (_, lead, a, b, v, hitter, hit) => (a !== undefined
      ? `${lead}${name(a)} and ${name(b)} by ${mm3(v)} mm³`
      : `${lead}${name(hitter)} hits ${name(hit)} as it turns (by `));
}
