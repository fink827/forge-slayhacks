"use client";
import { Camera, Copy, Share2 } from "lucide-react";
import { useEffect, useState, useSyncExternalStore } from "react";

const noChange = () => () => undefined;
const sheet = () => typeof navigator.share === "function";

/** What to do with a machine's share link. One button: the device's own share sheet where the browser has one, with the link and
 *  the picture, otherwise the link is copied. `picture` draws the poster of the view as it is now; `copied`: the link was copied
 *  as the card appeared. */
export default function ShareCard({ url, copied, name, picture, onSave }: {
  url: string; copied: boolean; name: string; picture: () => File | null; onSave: () => void;
}) {
  const has = useSyncExternalStore(noChange, sheet, () => false);
  const [said, setSaid] = useState(copied ? "Link copied." : "");
  useEffect(() => setSaid(copied ? "Link copied." : ""), [url, copied]);

  const copy = async () => {
    setSaid("");
    try { await navigator.clipboard.writeText(url); setSaid("Link copied."); }
    catch { setSaid("The link could not be copied. Select it below and copy it by hand."); }
  };
  async function share() {
    let file: File | null = null;
    try { file = picture(); } catch { /* the link goes without it */ }
    const withPicture = file && navigator.canShare?.({ files: [file] });
    try {
      // beside a file many apps drop the url field, so there the link is part of the words
      await navigator.share(withPicture ? { title: name, text: `${name}, built and checked in FORGE: ${url}`, files: [file!] } : { title: name, text: `${name}, built and checked in FORGE`, url });
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) await copy();   // closing the sheet is an answer
    }
  }

  const button = "hit-44v flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] ring-1";
  return (
    <div className="m-3 mb-0 rounded-lg bg-white/[0.03] p-2.5 text-[12px] text-slate-300 ring-1 ring-white/[0.08]" data-testid="sys-link">
      <p><span role="status" data-testid="sys-link-said">{said}</span> {said ? "" : "Copy this link. "}Anyone with it sees this machine as it is when they open it, and cannot change yours.</p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button onClick={has ? share : copy} data-testid="sys-link-share" className={`${button} bg-accent font-semibold text-on-accent ring-accent hover:bg-accent-hover`}>
          {has ? <><Share2 size={14} aria-hidden />Share link and picture</> : <><Copy size={14} aria-hidden />Copy link</>}
        </button>
        <button onClick={onSave} data-testid="sys-link-picture" className={`${button} text-slate-200 ring-white/15 hover:bg-white/[0.05]`}><Camera size={14} aria-hidden />Save a picture</button>
      </div>
      <input readOnly value={url} onFocus={(e) => e.target.select()} aria-label="Share link" data-testid="sys-link-url"
        className="mt-2 w-full rounded bg-ground px-2 py-1 font-mono text-[11px] text-slate-200 ring-1 ring-white/10" />
    </div>
  );
}
