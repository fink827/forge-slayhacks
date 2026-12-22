import clsx from "clsx";
import { BAR, release, shown, type Results } from "@/lib/learned";

interface Row { name: string; note?: string; value: number | null; main?: boolean }

/** One exam's score for one kind of request: a table whose last column is a bar on a scale of 0 to 100 %.
 *  A row without a measured value says so and draws no bar. `bar`: the score the model must reach, fixed beforehand. */
function Chart({ title, unit, of, rows, bar, id }: { title: string; unit: string; of: number; rows: Row[]; bar?: number; id: string }) {
  const ticks = [0, 25, 50, 75, 100];
  return (
    <div className="min-w-0" data-testid={`chart-${id}`}>
      <h4 className="text-[13px] font-semibold text-slate-100">{title} <span className="font-normal text-slate-400">of {of}</span></h4>
      <div className="relative mt-3">
        <table className="w-full border-collapse text-left text-[13px]">
          <thead className="sr-only"><tr><th scope="col">Who answered</th><th scope="col">{unit} of {of}</th><th scope="col">Share</th></tr></thead>
          <tbody>
            {rows.map((r) => {
              const pct = r.value === null ? null : Math.round((100 * r.value) / of);
              return (
                <tr key={r.name} data-measured={r.value !== null}>
                  <th scope="row" className="w-[138px] py-1.5 pr-3 align-middle font-normal leading-tight text-slate-200 sm:w-[168px]">
                    {r.name}{r.note && <span className="block text-[11px] text-slate-500">{r.note}</span>}
                  </th>
                  <td className="w-[34px] py-1.5 pr-3 text-right align-middle font-mono tabular-nums text-slate-100">
                    {r.value}
                  </td>
                  <td className="py-1.5 align-middle">
                    <div className="relative h-[18px]">
                      {pct === null
                        ? <span className="relative z-[1] bg-ground pr-2 text-[12px] leading-[18px] text-slate-400">Not measured yet</span>
                        : <>
                            <span aria-hidden className={clsx("absolute inset-y-0 left-0 rounded-r", r.main ? "bg-slate-200" : "bg-slate-700")} style={{ width: `max(2px, ${pct}%)` }} />
                            <span className={clsx("absolute inset-y-0 z-[1] whitespace-nowrap font-mono text-[12px] leading-[18px]", pct > 82 ? "pr-2" : "ml-1 pl-1",
                              pct > 82 ? r.main ? "text-ground" : "text-slate-100" : "bg-ground pr-1 text-slate-100")}
                              style={pct > 82 ? { right: `${100 - pct}%` } : { left: `${pct}%` }}>{pct}%</span>
                          </>}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {/* the scale, drawn behind the bars' column only */}
        <div aria-hidden className="pointer-events-none absolute inset-y-0 left-[172px] right-0 -z-0 sm:left-[202px]">
          {ticks.map((t) => <span key={t} className="absolute inset-y-0 w-px bg-white/[0.07]" style={{ left: `${t}%` }} />)}
          {bar !== undefined && <span className="absolute inset-y-0 border-l-[1.5px] border-dashed border-slate-500" style={{ left: `${bar}%` }} />}
        </div>
      </div>
      <div aria-hidden className="relative ml-[172px] mt-1 h-4 font-mono text-[11px] text-slate-500 sm:ml-[202px]">
        {ticks.map((t) => <span key={t} className={clsx("absolute", t === 0 ? "" : t === 100 ? "-translate-x-full" : "-translate-x-1/2")} style={{ left: `${t}%` }}>{t}{t === 100 ? "%" : ""}</span>)}
      </div>
      {bar !== undefined && <p className="mt-1 text-[12px] text-slate-400">Dashed line: the {bar}% it must reach to be released.</p>}
    </div>
  );
}

/** What the practice charts alone don't say, in plain sentences, from the results file only. */
export function notes(r: Results): string[] {
  const p = r.practice, out: string[] = [];
  const changes = p.changes_of ? p.rounds.filter((x) => shown(x.changes, p.changes_of!) !== null) : [];
  if (changes.length && changes[0].round > 1)
    out.push(`The changes are ${p.changes_of} requests to change a machine, in everyday words, with one answer each. They were first asked of round ${changes[0].round}.`);
  changes.forEach((x, i) => {
    const before = changes[i - 1];
    // a dip of one or two is left to the chart
    if (!before || before.changes! - x.changes! < 3) return;
    out.push(`Round ${x.round} changed fewer machines right than round ${before.round}: ${x.changes} of ${p.changes_of} against ${before.changes}.`);
    const back = changes.slice(i + 1).find((y) => y.changes! >= before.changes!);
    if (back) out[out.length - 1] += ` Round ${back.round} won them back: ${back.changes} of ${p.changes_of}.`;
  });
  for (const x of p.rounds) {
    const e = x.earlier && shown(x.earlier.designs, p.designs_of), now = shown(x.designs, p.designs_of);
    if (e !== null && e !== undefined && now !== null && e !== now)
      out.push(`Round ${x.round} was measured twice: ${e} of ${p.designs_of} machines right with the exam's older code, and ${now} with the code that measured round ${x.round + 1}. The charts show ${now}, so that the rounds are compared alike.`);
    if (x.picked)
      out.push(`Two versions of round ${x.round} were trained. The one shown was picked on lessons kept out of training, before either sat the practice exam. The other one never sat it.`);
  }
  const last = p.rounds.filter((x) => x.round > 0 && shown(x.first_try, p.first_try_of ?? 0) !== null).at(-1);
  if (last && p.first_try_of)
    out.push(`On its first answer, before FORGE sent anything back, round ${last.round} was right for ${last.first_try} of all ${p.first_try_of} requests.`);
  return out;
}

/** What the sealed exam decided, in plain sentences: null until it is measured, and nothing when it missed no condition, because
 *  the answer time on the server, which the results file does not hold, still decides then. */
export function sealedSaid(r: Results): string[] | null {
  const v = release(r), s = r.sealed;
  if (!v || !v.missed.length) return null;
  const after = s.after.designs!, copy = s.copy_rule.designs!;
  const short = v.missed.map((m) => m.what === "designs" ? `It missed the line on machines designed right: ${m.got} of ${s.designs_of}, where it needed ${m.need}.`
    : m.what === "declines" ? `It missed the line on impossible requests declined: ${m.got} of ${s.declines_of}, where it needed ${m.need}.`
    : m.what === "gain" ? `It designed only ${m.got} points more machines right than before training, where it needed ${m.need}.`
    : `It designed no more machines right than the copying rule: ${after} against ${copy}.`);
  const met = (["declines", "gain", "copy"] as const).filter((w) => !v.missed.some((m) => m.what === w)).map((w) =>
    w === "declines" ? `${s.after.declines} of ${s.declines_of} impossible requests declined (it needed ${Math.ceil((BAR.declines * s.declines_of) / 100 - 1e-9)})`
    : w === "gain" ? `${Math.round((100 * (after - s.before.designs!)) / s.designs_of)} points better on designs than before training (it needed ${BAR.gain})`
    : `more machines right than the copying rule (${after} against ${copy})`);
  const list = met.length > 1 ? `${met.slice(0, -1).join(", ")} and ${met.at(-1)}` : met[0];
  return [...short, "So the model is not released, and this site doesn’t use it.", ...(met.length ? [`It met the rest: ${list}.`] : [])];
}

export default function Scores({ results: r }: { results: Results }) {
  const p = r.practice, s = r.sealed;
  const round = (n: number) => (n === 0 ? "Before training" : `After round ${n}`);
  const kinds = [
    { key: "designs" as const, title: "Machines designed right", unit: "Passed" },
    { key: "declines" as const, title: "Impossible requests declined", unit: "Declined" },
  ];
  const note = (x: Results["practice"]["rounds"][number]) => {
    const n = x.lessons, lessons = typeof n === "number" && n > 0 ? `${n.toLocaleString("en-US")} lessons` : undefined;
    return x.picked && lessons ? `${lessons}, picked of two` : lessons;
  };
  const COPY = { name: "Copying", note: "nearest example, sizes filled in" };
  const MANUAL = "given FORGE’s manual";
  const taken = [s.copy_rule, s.before, s.after].some((x) => kinds.some((k) => shown(x[k.key], s[`${k.key}_of`]) !== null));
  const changed = p.changes_of ? p.rounds.filter((x) => shown(x.changes, p.changes_of!) !== null) : [];
  const said = notes(r), verdict = sealedSaid(r);
  const open = [...p.rounds.map((x) => shown(x.designs, p.designs_of)), shown(s.after.designs, s.designs_of)].some((x) => x === null);
  return (
    <div className="space-y-10">
      {open && <p className="max-w-[68ch] text-[13px] leading-relaxed text-slate-400" data-testid="scores-open">
        Scores appear here only once they are measured. The plain rule &ldquo;copy the nearest example&rdquo; is ordinary code and the score to beat.</p>}
      <div data-testid="practice">
        <h3 className="text-[15px] font-semibold text-slate-50">Practice exam, round by round</h3>
        {shown(p.rounds.find((x) => x.round === 0)?.designs, p.designs_of) !== null && <p className="mt-1 max-w-[68ch] text-[13px] leading-relaxed text-slate-400">
          To be fair to the model before training, it was given the manual of FORGE&rsquo;s shorthand and five worked examples to read before each request. Without them it got none right.</p>}
        <div className="mt-4 grid gap-x-14 gap-y-8 lg:grid-cols-2">
          {kinds.map((k) => (
            <Chart key={k.key} id={`practice-${k.key}`} title={k.title} unit={k.unit} of={p[`${k.key}_of`]}
              rows={[{ ...COPY, value: shown(p.copy_rule[k.key], p[`${k.key}_of`]) },
                ...p.rounds.map((x) => ({ name: round(x.round), note: x.round > 0 ? note(x) : MANUAL, value: shown(x[k.key], p[`${k.key}_of`]), main: x.round > 0 }))]} />
          ))}
          {changed.length > 0 && p.changes_of && (
            <Chart id="practice-changes" title="Machines changed as asked" unit="Right" of={p.changes_of}
              rows={changed.map((x) => ({ name: round(x.round), note: note(x), value: shown(x.changes, p.changes_of!), main: true }))} />
          )}
        </div>
        {said.length > 0 && <ul className="mt-5 max-w-[68ch] space-y-1.5 text-[13px] leading-relaxed text-slate-400" data-testid="practice-notes">
          {said.map((x, i) => <li key={i}>{x}</li>)}</ul>}
        {r.measured_on && <p className="mt-3 text-[12px] text-slate-500">Practice exam measured {r.measured_on}.</p>}
      </div>
      <div data-testid="sealed">
        <h3 className="text-[15px] font-semibold text-slate-50">Sealed exam, taken once</h3>
        <p className="mt-1 max-w-[68ch] text-[13px] leading-relaxed text-slate-400">
          The line was drawn before any result. To be released, the model must also beat its untrained self by {BAR.gain} points on designs, and the copying rule.
          It {taken ? "had" : "gets"} up to {r.tries} tries at a request, with FORGE&rsquo;s reasons in between.</p>
        {!taken ? (
          <p className="mt-4 text-[14px] text-slate-200"><span className="font-semibold text-slate-50">Not measured yet.</span>{" "}
            The line: {BAR.designs}% of {s.designs_of} machines designed right, and {BAR.declines}% of {s.declines_of} impossible requests declined.</p>
        ) : <div className="mt-4 grid gap-x-14 gap-y-8 lg:grid-cols-2">
          {kinds.map((k) => (
            <Chart key={k.key} id={`sealed-${k.key}`} title={k.title} unit={k.unit} of={s[`${k.key}_of`]} bar={BAR[k.key]}
              rows={[{ ...COPY, value: shown(s.copy_rule[k.key], s[`${k.key}_of`]) },
                { name: "Before training", note: MANUAL, value: shown(s.before[k.key], s[`${k.key}_of`]) },
                { name: "After training", note: s.round ? `round ${s.round}` : undefined, value: shown(s.after[k.key], s[`${k.key}_of`]), main: true }]} />
          ))}
        </div>}
        {verdict && <div className="mt-5 max-w-[68ch] rounded-lg bg-white/[0.03] p-4 text-[14px] leading-relaxed text-slate-300 ring-1 ring-white/[0.08]" data-testid="sealed-verdict">
          <p><span className="font-semibold text-slate-50">{verdict[0]}</span> {verdict.slice(1).join(" ")}</p></div>}
        {taken && s.measured_on && <p className="mt-3 text-[12px] text-slate-500">Sealed exam taken once, on {s.measured_on}.</p>}
      </div>
    </div>
  );
}
