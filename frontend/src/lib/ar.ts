// A machine on the visitor's own table, through their phone: the files forge/systems/table.py makes, and what opens them.
import { call, type SysSpec } from "./systems";

/** Safari on an iPhone or iPad (iPadOS reports itself as a Mac with a touch screen): there an
 *  `<a rel="ar">` link to a USDZ file opens AR Quick Look. */
export function canOpenAr(): boolean {
  if (typeof window === "undefined") return false;
  const a = document.createElement("a");
  if (a.relList?.supports?.("ar")) return true;
  const ua = navigator.userAgent;
  return /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
}

/** What the visitor holds: `apple` and `android` can show it on the table themselves, `computer` hands it to a phone. */
export type Device = "apple" | "android" | "computer";
export const device = (): Device => (canOpenAr() ? "apple" : /Android/.test(navigator.userAgent) ? "android" : "computer");

export interface TableFiles {
  name: string; size_mm: [number, number, number]; moves: "drives" | "turns" | "swings" | null; seconds: number | null;
  /** How fast it goes there next to the real speed; why it stands still. One of the two. */
  says: string | null; still: string | null;
  bytes: Record<"usdz" | "glb" | "webp", number>; files: Record<"usdz" | "glb" | "webp", string>;
  /** How long a link to a machine that is not saved lasts, at least. */
  days: number;
}

/** Where a machine is: on this page only, behind a link, or an example of FORGE's. */
export type Where = { spec: SysSpec } | { share: string } | { example: string };
const kept = new Map<string, Promise<TableFiles>>();
export function tableFiles(w: Where): Promise<TableFiles> {
  const key = JSON.stringify(w);
  let p = kept.get(key);
  if (!p) {
    p = "spec" in w ? call<TableFiles>("/table", { spec: w.spec })
      : "share" in w ? call<TableFiles>(`/share/${encodeURIComponent(w.share)}/table`) : call<TableFiles>(`/table/example/${encodeURIComponent(w.example)}`);
    kept.set(key, p);
    p.catch(() => kept.delete(key));
    if (kept.size > 4) kept.delete(kept.keys().next().value as string);
  }
  return p;
}
/** The server forgets files after a while: ask again. */
export const forgetTable = () => kept.clear();
export const tableLink = (spec: SysSpec) => call<{ token: string; days: number }>("/table/link", { spec });

/** The link AR Quick Look opens; with scaling off a pinch cannot make a machine look larger than it is. */
export const quickLook = (f: TableFiles) => `${f.files.usdz}#allowsContentScaling=0`;
/** Google's Scene Viewer, part of Google Play services for AR; a phone without it comes back to `back`. */
export function sceneViewer(f: TableFiles, back: string): string {
  const q = new URLSearchParams({ file: new URL(f.files.glb, window.location.href).href, mode: "ar_preferred", resizable: "false", title: f.name });
  return `intent://arvr.google.com/scene-viewer/1.2?${q}#Intent;scheme=https;package=com.google.android.googlequicksearchbox;action=android.intent.action.VIEW;S.browser_fallback_url=${encodeURIComponent(back)};end;`;
}

/** The button as a picture: AR Quick Look wants the link's only child to be an image. */
export const AR_BUTTON = "data:image/svg+xml;utf8," + encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="56" viewBox="0 0 320 56"><rect width="320" height="56" rx="10" fill="#f0692d"/>' +
  '<g transform="translate(8)"><g fill="none" stroke="#1d1009" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"><path d="M48 17l10 5.500v11.500l-10 5.500-10-5.500v-11.500z"/><path d="M38 22.500l10 5.500 10-5.500M48 28v11.500"/></g>' +
  '<text x="74" y="35" font-family="-apple-system,Helvetica,Arial,sans-serif" font-size="19" font-weight="600" fill="#1d1009">See it on your table</text></g></svg>');

export const cm = (mm: number) => (mm / 10).toLocaleString("en-US", { maximumFractionDigits: 1 });
export const sizeOf = (f: TableFiles) => `${f.size_mm.map(cm).join(" × ")} cm`;
