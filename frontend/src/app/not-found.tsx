import Link from "next/link";
import SiteNav from "@/components/SiteNav";

/** An address the site does not have: in the app's own look, with the ways on. */
export default function NotFound() {
  return (
    <div className="flex h-dvh flex-col bg-ground text-slate-200">
    <SiteNav />
    <main className="grid flex-1 place-items-center px-6">
      <div className="max-w-md text-center">
        <h1 className="text-[15px] font-semibold text-slate-100">There is no page at this address</h1>
        <p className="mt-2 text-[13px] leading-relaxed text-slate-400">The link may be mistyped or incomplete.</p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-3">
          <Link href="/" className="rounded-md bg-accent px-3 py-2 text-[13px] font-semibold text-on-accent hover:bg-accent-hover">Open FORGE</Link>
          <Link href="/systems" className="text-[13px] text-slate-300 underline">Open the two-wheel robot base</Link>
        </div>
      </div>
    </main>
    </div>
  );
}
