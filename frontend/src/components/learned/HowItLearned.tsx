import type { ReactNode } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import examples from "@/data/own-model-examples.json";
import ages from "@/data/own-model-ages.json";
import results from "@/data/own-model-results.json";
import { progress, release, type Ages, type Example, type Results } from "@/lib/learned";
import SiteNav from "@/components/SiteNav";
import Explorer from "./Explorer";
import Fold from "./Fold";
import SameRequest from "./SameRequest";
import Scores from "./Scores";

const R = results as Results;
const A = ages as Ages;
/** How much each age of the model was trained on: r1, r2, ... are the rounds of the scores. */
const trained = A.ages.map(({ id }) => {
  const n = R.practice.rounds.find((r) => `r${r.round}` === id)?.lessons;
  return id === "r0" ? "no lessons" : id === "now" ? "the released model" : n ? `${n.toLocaleString("en-US")} lessons${id === "r1" ? "" : " that round"}` : null;
});
const stillWrong = A.requests.filter((r) => !r.answers.at(-1)!.right).length;

function Section({ id, title, lead, children }: { id?: string; title: string; lead?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="border-t border-white/[0.08] py-10 sm:py-12">
      <h2 className="text-[20px] font-semibold text-slate-50">{title}</h2>
      {lead && <p className="mt-2 max-w-[68ch] text-[14px] leading-relaxed text-slate-300">{lead}</p>}
      <div className="mt-6">{children}</div>
    </section>
  );
}

function List({ title, items }: { title: string; items: ReactNode[] }) {
  return (
    <div>
      <h3 className="text-[14px] font-semibold text-slate-100">{title}</h3>
      <ul className="mt-3 space-y-2.5 text-[13px] leading-relaxed text-slate-300">
        {items.map((x, i) => <li key={i} className="border-t border-white/[0.08] pt-2.5">{x}</li>)}
      </ul>
    </div>
  );
}

/** One page that shows how FORGE's small model is taught: real pairs of the generator, FORGE's verdict on each, the scores
 *  (src/data/own-model-results.json, null until measured) and the limits. Nothing on it asks the server for anything. */
export default function HowItLearned() {
  const { learned, round, lessons, ownLessons } = progress(R);
  const model = [R.model.name, R.model.size].filter(Boolean).join(" ");
  const designs = R.sealed.designs_of, declines = R.sealed.declines_of, sealed = release(R);
  const out = !!sealed?.missed.length;          // it missed the bar of the sealed exam: not released, not on this site
  return (
    <div className="min-h-dvh bg-ground text-slate-200">
      <SiteNav />
      <main className="mx-auto max-w-[1360px] px-4 sm:px-6">
        <div className="pb-6 pt-7 sm:pt-8">
          <h1 className="max-w-[30ch] text-[25px] font-semibold leading-tight text-slate-50 sm:max-w-none sm:text-[30px]">
            {learned ? "A small open model learned to design machines." : "A small open model is learning to design machines."}{" "}
            <span className="text-slate-400">{learned ? "Its teacher built every answer and measured it." : "Its teacher builds every answer and measures it."}</span>
          </h1>
          <p className="mt-3 max-w-[92ch] text-[14px] leading-relaxed text-slate-300 sm:text-[15px]">
            Nice words don&rsquo;t count here. FORGE turns each answer into real 3D solids, then checks that the parts fit, that screws, bearings and motors pass their checks,
            and that every size is the one asked for. Only answers that pass become lessons.
            {lessons > 0 && <> {round > 1 ? <>It was trained in {round} rounds, each going on from the one before. The last used </> : <>The model has trained on </>}
              <span className="font-mono text-slate-100">{lessons.toLocaleString("en-US")}</span> of them
              {ownLessons > 0 && <>, <span className="font-mono text-slate-100">{ownLessons.toLocaleString("en-US")}</span> written by the model itself</>}.</>}
          </p>
          {sealed && R.sealed.after.designs !== null && R.sealed.before.designs !== null && <p className="mt-3 max-w-[92ch] text-[15px] leading-relaxed text-slate-100 sm:text-[16px]" data-testid="learned-result">
            On a sealed exam, taken once, it went from {R.sealed.before.designs} to <strong className="font-semibold text-slate-50">{R.sealed.after.designs} of {designs}</strong> machines designed right.
            {out && sealed.missed[0].what === "designs" && <> The line, set beforehand, was {sealed.missed[0].need}, so the model is not released.</>}</p>}
        </div>
        <section className="pb-10 sm:pb-12">
          <h2 className="mb-4 text-[20px] font-semibold text-slate-50">The same request, before and after training</h2>
          <SameRequest data={A} notes={trained}>
            Each is the model&rsquo;s first answer, word for word, built and judged by FORGE&rsquo;s ordinary code. Before training it was asked in exactly the same words.
            We picked these from a practice exam: {A.requests.length - stillWrong} because the change is easy to see{stillWrong > 0 && `, and ${stillWrong} because ${stillWrong === 1 ? "it is" : "they are"} still wrong`};{" "}
            <a href="#scores" className="text-slate-200 underline underline-offset-2 hover:text-slate-50">the scores on all of them, with up to {R.tries} tries each, are below</a>.
            Orange marks the parts at fault. Where a right machine has something that turns, it runs.
          </SameRequest>
        </section>
        <Section title="Where its first lessons came from"
          lead="FORGE’s generator, which is ordinary code, writes a request and an answer. FORGE builds the answer and measures it, and throws out the bad ones.">
          <Fold summary={`Look at ${examples.examples.length} of them`}>
            <Explorer examples={examples.examples as Example[]} />
          </Fold>
        </Section>
        <Section id="scores" title="Does it work?"
          lead="Two exams, each with machines to design and requests that should be declined. An answer passes only if FORGE can build it, no check fails, and everything the request states is measured on the result.">
          <Scores results={R} />
        </Section>
        <Section title="What to know before you believe it">
          <div className="grid gap-x-10 gap-y-8 md:grid-cols-2 xl:grid-cols-4">
            <List title="What it can’t do" items={[
              "Use parts FORGE doesn't have. It works with plates, brackets, wheels, gears, shafts, bearings, simple blocks and NEMA 17 motors. For the rest, the right answer is no.",
              "Invent a new kind of mechanism. It puts known parts together in new ways.",
              "Prove a machine in the real world. FORGE's checks are calculations and CAD measurements. One thing it designed has been 3D-printed, a box with a lid, and the lid fits. No machine that moves has been built.",
            ]} />
            <List title="How it is tested" items={[
              `On a sealed exam of ${designs + declines} requests: ${designs} machines to design and ${declines} to decline. A separate AI agent that had not seen the training data wrote it, before training.`,
              `The trained model ${sealed ? "took" : "takes"} it once, at the end. Scores by round come from a separate practice exam. We looked at its results between rounds to decide what to teach next, so the sealed one is the one that counts.`,
              <>The sealed file&rsquo;s SHA-256 fingerprint is in the repository, so a later change would show: <span className="font-mono text-[12px] text-slate-400">904d7575&#8230;a925f97</span></>,
            ]} />
            <List title="What is AI" items={[
              <>The small model: {model}, an open model under the {R.model.licence} licence, trained further on FORGE&rsquo;s lessons. It reads the request and writes the shorthand.</>,
            ]} />
            <List title="What is ordinary code" items={[
              "The generator that writes the first lessons, request and shorthand both.",
              "The reader that turns shorthand into a machine, and the CAD kernel that builds its solids.",
              "Every check and measurement, the verdict, and the grading of the exams.",
            ]} />
          </div>
        </Section>
        <section className="flex flex-col items-start gap-4 border-t border-white/[0.08] py-10 sm:flex-row sm:items-center sm:justify-between sm:py-12" data-testid="learned-end">
          {out ? <>
            <p className="max-w-[60ch] text-[16px] leading-snug text-slate-300"><span className="block text-[20px] font-semibold text-slate-50">The model missed its line, so it is not on this site.</span>
              FORGE&rsquo;s ordinary code still builds the example machines, checks them, runs them and makes the simple changes you ask for in plain words.</p>
            <Link href="/systems" className="inline-flex min-h-11 shrink-0 items-center gap-2 rounded-md bg-accent px-5 text-[15px] font-semibold text-on-accent hover:bg-accent-hover">
              Open a machine<ArrowRight size={16} aria-hidden />
            </Link>
          </> : <>
            <p className="text-[20px] font-semibold text-slate-50">Ask it for a machine nobody has asked for yet.</p>
            <Link href="/" className="inline-flex min-h-11 items-center gap-2 rounded-md bg-accent px-5 text-[15px] font-semibold text-on-accent hover:bg-accent-hover">
              Describe a machine<ArrowRight size={16} aria-hidden />
            </Link>
          </>}
        </section>
      </main>
    </div>
  );
}
