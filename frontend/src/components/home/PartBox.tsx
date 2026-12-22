"use client";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import Link from "next/link";
import Soft from "@/components/Soft";
import { ArrowUp } from "lucide-react";
import { givePart } from "@/lib/handoff";
import { START_TILES, TILE_H, TILE_W } from "@/lib/startTiles";

/** One part in plain words. It needs no model: FORGE's own rules read it. The parts page makes it. */
export default function PartBox() {
  const router = useRouter();
  const [text, setText] = useState("");
  const make = (words: string) => { givePart(words); router.push("/parts"); };
  const submit = (e: FormEvent) => { e.preventDefault(); if (text.trim()) make(text.trim()); };
  return (
    <div data-testid="home-part">
      <form onSubmit={submit} className="flex items-center gap-2 rounded-xl bg-raised p-2 pl-4 ring-1 ring-white/10 focus-within:ring-2 focus-within:ring-accent-soft">
        <input value={text} onChange={(e) => setText(e.target.value)} aria-label="Describe a part" data-testid="home-part-words" maxLength={2000} enterKeyHint="go"
          placeholder="A phone stand, a 65 mm wheel…" className="min-w-0 flex-1 bg-transparent py-1.5 text-[16px] text-slate-100 outline-none placeholder:text-slate-500 focus-visible:outline-none" />
        <button type="submit" disabled={!text.trim()} aria-label="Make it" className="hit-44 grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-accent text-on-accent hover:bg-accent-hover disabled:bg-white/10 disabled:text-slate-500"><ArrowUp size={18} /></button>
      </form>
      <ul className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {START_TILES.slice(0, 4).map((t) => (
          <li key={t.id}>
            <button type="button" onClick={() => make(t.ask)} data-testid={`home-part-${t.id}`} title={t.does}
              className="block w-full overflow-hidden rounded-xl bg-white/[0.03] text-left ring-1 ring-white/10 transition-colors hover:bg-white/[0.07] hover:ring-white/25">
              <Soft fit="cover" src={`/start/${t.id}.webp`} width={TILE_W} height={TILE_H} alt="" loading="lazy" className="block aspect-[4/3] h-auto w-full origin-[0%_45%] scale-[1.17] object-cover" />
              <span className="relative block bg-panel px-3 py-2.5 text-[14px] font-medium text-slate-100">{t.label}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-4 text-[14px] text-slate-400">
        <Link href="/parts" className="hit text-slate-200 underline decoration-white/30 underline-offset-4 hover:text-slate-50">All parts</Link>: everyday things, templates, a sketch, or a STEP file of your own.
      </p>
    </div>
  );
}
