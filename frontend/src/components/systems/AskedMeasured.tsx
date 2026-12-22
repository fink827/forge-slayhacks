"use client";
import { useEffect, useState } from "react";
import { Check, Loader2, Minus, X } from "lucide-react";
import clsx from "clsx";
import { systems, type Asked, type AskedMissing, type AskedRow, type Kind, type Renamed, type SysSpec } from "@/lib/systems";
import Closest from "./Closest";

const SHOWN: Record<AskedRow["status"], { Icon: typeof Check; tone: string }> = {
  matches: { Icon: Check, tone: "text-emerald-300" },
  differs: { Icon: X, tone: "text-amber-300" },
  "not compared": { Icon: Minus, tone: "text-slate-400" },
};
/** What needs reading first: a difference. */
const ORDER: AskedRow["status"][] = ["differs", "matches", "not compared"];

const said = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
function headline({ summary: s, rows }: Asked) {
  if (s.matches === rows.length) return rows.length === 1 ? "The number you gave matches." : `All ${rows.length} numbers match.`;
  const parts = [
    s.differs && said(s.differs, "differs", "differ"), s.matches && said(s.matches, "matches", "match"),
    s["not compared"] && said(s["not compared"], "is not compared", "are not compared"),
  ].filter(Boolean);
  return `${said(rows.length, "number", "numbers")} in the request: ${parts.join(", ")}.`;
}

/** Measuring needs the solids: a machine whose comparison was not made when it was built is built again, which takes longer while others
 *  wait. So the wait is counted, and said, and it ends (GIVE_UP). */
const GIVE_UP_S = 150;
function Waiting() {
  const [s, setS] = useState(0);
  useEffect(() => { const id = setInterval(() => setS((n) => n + 1), 1000); return () => clearInterval(id); }, []);
  return (
    <>
      <Loader2 size={14} aria-hidden className="mt-0.5 shrink-0 animate-spin text-accent" />
      <span>{s < 10 ? "Measuring the machine against that…" : `Still measuring, ${s} s. FORGE builds the machine again to measure it, which takes longer while others are waiting.`}</span>
    </>
  );
}

/** "You asked for a gripper. This machine has none." */
export function plainMissing(m: AskedMissing): string {
  const what = m.quote.replace(/^(?:an?|the|some)\s+/i, "");
  return m.kind === "absent" ? `You asked for ${m.quote}. This machine has no ${what}.` : `You asked for ${m.quote}. FORGE has no such part.`;
}

/** "FORGE's AI named this machine “gripper”, but it has no gripper. FORGE's code named it by what it is: a motor turning an arm." */
export function plainRenamed(n: Renamed): string {
  const said = n.said.length > 60 ? `${n.said.slice(0, 59)}…` : n.said, lacks = n.lacks.slice(0, 2).map((l) => `no ${l.what}`).join(" and ");
  return `FORGE's AI named this machine “${said}”, but it has ${lacks}. FORGE's code named it by what it is: ${n.is}.`;
}

const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
/** "You asked for four wheels. This has two." */
export function plainDifference(r: AskedRow): string {
  const n = Number(r.measured);
  if (r.basis === "counted" && Number.isInteger(n)) return `You asked for ${r.quote}. This has ${WORDS[n] ?? n}.`;
  const thing = r.thing ? r.thing.split(", ").map((w, i) => (i ? w : w.toLowerCase())).join(" ") : "it";
  return `You asked for ${r.quote}. Here the ${thing.replace(/^the /, "")} is ${r.measured}.`;
}

/** What leads when the machine is not what was asked, or can't be shown to be: before any number that matches, and before
 *  the count of checks. `tried`: how many proposals FORGE's AI made; `nearest`: this one passes the checks but is only the nearest. */
function Fit({ got, request, tried, nearest, others }: { got: Asked; request: string; tried?: number; nearest?: boolean; others: boolean }) {
  const no = got.kind?.answer === "no" ? got.kind : null;
  const differs = got.rows.filter((r) => r.status === "differs" && r.measured), missing = got.missing ?? [];
  if (no || differs.length || missing.length) return (
    <div role="alert" data-testid="sys-not-asked" className="mb-2 rounded-md bg-amber-500/[0.08] p-2.5 leading-snug text-amber-100 ring-1 ring-amber-500/25">
      {no && <p className="text-[14px] font-semibold text-amber-50">This is not {no.asked}. FORGE made {no.got} instead.</p>}
      {differs.slice(0, 3).map((r, i) => <p key={`${i}-${r.quote}`} className={clsx(no ? "mt-1" : "text-[14px] font-semibold text-amber-50")}>{plainDifference(r)}</p>)}
      {missing.slice(0, 3).map((m) => <p key={m.what} data-testid="sys-missing-lead" className={clsx(no || differs.length ? "mt-1" : "text-[14px] font-semibold text-amber-50")}>{plainMissing(m)}</p>)}
      {nearest && tried && tried > 1 ? <p className="mt-1">FORGE&apos;s AI tried {tried} times; this is the nearest.</p> : null}
      {others && <div className="mt-2"><Closest request={request} large={false} /></div>}
    </div>);
  if (got.kind?.answer === "unknown" && !got.summary.matches) return (
    <div data-testid="sys-unconfirmed" className="mb-2 rounded-md bg-white/[0.04] p-2.5 leading-snug text-slate-300 ring-1 ring-white/10">
      <p className="text-[14px] font-semibold text-slate-50">FORGE can&apos;t confirm that this is what you asked for.</p>
      <p className="mt-0.5">{plainUnconfirmed(got.kind, got.rows.length)} Its checks below say the parts fit together and hold; they don&apos;t say it is the thing you wanted.</p>
    </div>);
  return null;
}

/** Why FORGE can't say a machine is the thing asked for. When it read a kind from the words it names it, next to what the machine is:
 *  "FORGE read your words as a robot arm. This machine is a motor turning an arm, …". Only when it read none does it say so. */
export function plainUnconfirmed(kind: Kind, numbers: number): string {
  const none = numbers ? "No number of your request could be compared with it" : "Your request has no number FORGE could compare";
  return kind.asked && kind.got
    ? `FORGE read your words as ${kind.asked}. This machine is ${kind.got}, and FORGE can't tell whether that is the one you meant. ${none}.`
    : `${none}, and FORGE can't tell from your words what kind of thing you meant.`;
}

/** The numbers of a request next to what FORGE measured on the machine a model proposed. The checks say whether the
 *  machine fits together; this says whether it is the one that was asked for. Ordinary code, no model. */
export default function AskedMeasured({ spec, request, edited, by = false, tried, nearest, others = true }: {
  spec: SysSpec; request: string; edited?: boolean; by?: boolean; tried?: number; nearest?: boolean;
  /** Show the machines nearest to the request when this one isn't it; false where they are shown already. */
  others?: boolean;
}) {
  const [got, setGot] = useState<Asked | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    let live = true;
    setGot(null); setError(null);
    systems.asked(spec, request).then((a) => { if (live) setGot(a); }, (e) => { if (live) setError(e instanceof Error ? e.message : String(e)); });
    const giveUp = setTimeout(() => { if (live) setError(`FORGE did not answer in ${GIVE_UP_S} s.`); }, GIVE_UP_S * 1000);
    return () => { live = false; clearTimeout(giveUp); };
  }, [spec, request, tries]);

  const missing = got?.missing ?? [];
  const all = got && got.rows.length > 0 && !got.summary.differs && !got.summary["not compared"] && !missing.length;
  return (
    <section className="mt-3 text-[13px]" data-testid="sys-asked" aria-label="What was asked, and what FORGE measured">
      {got && !edited && <Fit got={got} request={request} tried={tried} nearest={nearest} others={others} />}
      <p role="status" data-testid="sys-asked-summary" className={clsx("flex items-start gap-2 font-medium leading-snug", got?.summary.differs ? "text-amber-200" : all ? "text-emerald-300" : "text-slate-200")}>
        {!got && !error && <Waiting />}
        {got && <span className="min-w-0">{got.rows.length ? headline(got) : "The request states no number FORGE could compare."}
          {missing.length > 0 && <span data-testid="sys-missing-count"> {said(missing.length, "thing you asked for is", "things you asked for are")} not in this machine.</span>}</span>}
      </p>
      {error && (
        <p role="alert" className="mt-1 text-red-300">The numbers could not be compared: {error}{" "}
          <button onClick={() => setTries((n) => n + 1)} className="underline underline-offset-2 hover:text-red-100">Try again</button></p>)}
      {missing.length > 0 && (
        <table data-testid="sys-asked-missing" className="mt-1 w-full table-fixed border-collapse text-left leading-snug">
          <caption className="sr-only">Parts and features you asked for that this machine does not have</caption>
          <thead className="sr-only"><tr><th scope="col" className="w-1/2">Asked</th><th scope="col">FORGE found</th></tr></thead>
          <tbody>
            {missing.map((m) => (
              <tr key={m.what} data-status="missing" className="border-t border-white/[0.06] align-top first:border-t-0">
                <td className="w-1/2 py-1.5 pr-3"><span className="break-words text-slate-100">{m.quote}</span></td>
                <td className="py-1.5">
                  <span className="flex gap-1.5 text-amber-300">
                    <X size={14} aria-hidden className="mt-0.5 shrink-0" />
                    <span className="min-w-0 break-words"><strong className="font-semibold">{m.what}: not in this machine</strong>
                      <span className="block text-[11px] text-slate-400">{m.why}</span></span>
                  </span>
                </td>
              </tr>))}
          </tbody>
        </table>)}
      {got && got.rows.length > 0 && <>
        <table className="mt-1 w-full table-fixed border-collapse text-left leading-snug">
          <thead className="sr-only"><tr><th scope="col" className="w-1/2">Asked</th><th scope="col">FORGE found</th></tr></thead>
          <tbody>
            {ORDER.flatMap((st) => got.rows.filter((r) => r.status === st)).map((r, i) => {
              const { Icon, tone } = SHOWN[r.status];
              return (
                <tr key={`${i}-${r.quote}`} data-status={r.status} className="border-t border-white/[0.06] align-top first:border-t-0">
                  <td className="w-1/2 py-1.5 pr-3">
                    <span className="break-words text-slate-100">{r.quote}</span>
                    {r.asked.includes("(") && <span className="block text-[11px] text-slate-400">{r.asked}</span>}
                    {r.thing && <span className="block text-[11px] text-slate-400">{r.thing}</span>}
                  </td>
                  <td className="py-1.5">
                    <span className={clsx("flex gap-1.5", tone)}>
                      <Icon size={14} aria-hidden className="mt-0.5 shrink-0" />
                      <span className="min-w-0 break-words">
                        {r.status === "not compared"
                          ? <>not compared: {r.why}{r.measured && ` (here: ${r.measured})`}</>
                          : <><strong className="font-semibold">{r.measured}</strong> {r.status === "matches" ? <span className="sr-only">matches</span> : r.status}</>}
                        {r.status !== "not compared" && r.basis && <span className="block text-[11px] text-slate-400">{r.basis}</span>}
                      </span>
                    </span>
                  </td>
                </tr>);
            })}
          </tbody>
        </table>
        {by && <p className="mt-1 text-[11px] text-slate-400">Found by ordinary code, not by the model.</p>}
        {(got.left_out > 0 || edited) && <p className="mt-1.5 text-[11px] leading-snug text-slate-400">
          {got.left_out > 0 && `${said(got.left_out, "more number was", "more numbers were")} left out of this list. `}
          {edited && "This is about the machine as the model proposed it, before your changes."}
        </p>}
      </>}
    </section>
  );
}
