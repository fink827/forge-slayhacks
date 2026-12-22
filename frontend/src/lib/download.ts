import { api, baseHeaders } from "./api";

/** What the server read back from a file before sending it (the X-Forge-Verification header). */
export interface Verification {
  ok: boolean; format: string; volume_error_pct?: number; watertight?: boolean; reimported_solids?: number; triangles?: number;
  components?: number; bytes: number;
  checks?: { flat_length_mm: number; flat_width_mm: number; holes: number; bend_lines: number };
}

/** Fetch one export of a saved version from the export route and hand it to the browser as a download.
 *  Returns the server's verification of the file, when it sent one; throws with the server's reason. */
export async function saveExport(pid: string, vid: string, fmt: string, component?: string): Promise<Verification | null> {
  const res = await fetch(api.exportUrl(pid, vid, fmt, component), { headers: baseHeaders() });
  if (!res.ok) {
    const b = await res.json().catch(() => ({}));
    const detail = Array.isArray(b.detail) ? b.detail.map((d: { msg?: string }) => d.msg).join("; ") : b.detail;      // as in lib/api.ts
    throw new Error(b.error || detail || `Export failed (${res.status})`);
  }
  const v = res.headers.get("X-Forge-Verification");
  const blob = await res.blob();
  const cd = res.headers.get("Content-Disposition") || "";
  const fname = /filename="([^"]+)"/.exec(cd)?.[1] || `forge.${fmt}`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = fname; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  return v ? JSON.parse(v) : null;
}
