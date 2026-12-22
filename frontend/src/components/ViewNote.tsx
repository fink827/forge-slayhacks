"use client";
import { useEffect, useState } from "react";
import { Box } from "lucide-react";

/** three.js needs WebGL 2. A locked-down browser or one without graphics has none, and the view would stay empty without a word. */
function hasWebGL(): boolean {
  try {
    const gl = document.createElement("canvas").getContext("webgl2");
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
    return !!gl;
  } catch { return false; }
}

/** What stands in the 3D area until the model is drawn: the 3D code is a file of its own (about 1 MB) that arrives
 *  after the numbers on a slow line, and an empty area looks broken. */
export default function ViewNote() {
  const [ok, setOk] = useState(true);
  useEffect(() => setOk(hasWebGL()), []);
  return (
    <div data-testid="view-loading" className="pointer-events-none absolute inset-0 grid place-items-center p-4">
      <div className="flex max-w-sm items-center gap-3 rounded-lg bg-raised px-4 py-3 text-[13px] leading-snug text-slate-300 ring-1 ring-white/10">
        <Box size={16} className={ok ? "shrink-0 animate-pulse text-accent" : "shrink-0 text-slate-500"} />
        {ok ? "Drawing the 3D view…" : "This browser can't show the 3D view: WebGL 2 is off or not supported. The sizes, the checks and the downloads still work."}
      </div>
    </div>
  );
}
