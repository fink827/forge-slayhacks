"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import clsx from "clsx";

const PAGES: { href: string; label: string; /** On a phone. */ short?: string }[] = [
  { href: "/systems", label: "Machines" },
  { href: "/parts", label: "Parts" },
  { href: "/made", label: "Made by our AI", short: "AI made" },
  { href: "/how-it-learned", label: "How it learned" },
];

export function Mark({ size = 18 }: { size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden className="shrink-0"><path d="M6 4h20l-4 7H13l-1.5 4H20l-3.5 6H9.2L7 28H3z" fill="#f0692d" /></svg>;
}

/** The one navigation: the same row at the top of every page. FORGE is home. */
export default function SiteNav({ clear = false }: { clear?: boolean }) {
  const at = (usePathname() ?? "/").replace(/(.)\/$/, "$1");
  const home = at === "/";
  return (
    <nav aria-label="FORGE" data-testid="site-nav"
      className={clsx("relative z-30 flex h-10 w-full shrink-0 items-stretch gap-0 px-1 text-[13px] sm:gap-1 sm:px-3", clear ? "lg:px-6" : "border-b border-white/[0.07] bg-panel")}>
      <Link href="/" aria-label="FORGE, home" aria-current={home ? "page" : undefined} className="hit-44v flex items-center gap-2 rounded-md px-1.5 text-[15px] font-bold tracking-[0.04em] text-slate-50 sm:mr-4">
        <Mark /><span className="max-[389px]:hidden">FORGE</span>
      </Link>
      {PAGES.map((p) => {
        const here = at === p.href;
        return (
          <Link key={p.href} href={p.href} aria-current={here ? "page" : undefined}
            onClick={(e) => { if (here) e.preventDefault(); }}     /* already here: what is open stays, and so does its address */
            className={clsx("hit-44v relative flex items-center whitespace-nowrap rounded-md px-1.5 transition-colors max-[359px]:px-1 sm:px-3", here ? "text-slate-50" : "text-slate-400 hover:text-slate-100")}>
            {p.short ? <><span className="sm:hidden">{p.short}</span><span className="max-sm:hidden">{p.label}</span></> : p.label}
            {here && <i aria-hidden className="absolute inset-x-1.5 bottom-0 h-0.5 bg-accent sm:inset-x-3" />}
          </Link>
        );
      })}
    </nav>
  );
}
