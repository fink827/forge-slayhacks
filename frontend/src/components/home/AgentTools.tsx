"use client";
import { useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";

/** FORGE for AI agents: what one did with it in a recorded run, and the one line that connects another. */
export default function AgentTools() {
  const [url, setUrl] = useState("/api/mcp"), [copied, setCopied] = useState(false);
  useEffect(() => setUrl(`${window.location.origin}/api/mcp`), []);      // this site's own address, wherever it runs
  const line = `claude mcp add --transport http forge ${url}`;
  const copy = async () => { try { await navigator.clipboard.writeText(line); setCopied(true); setTimeout(() => setCopied(false), 2500); } catch { /* the line can be selected */ } };
  return (
    <div className="grid gap-6 rounded-xl bg-panel p-5 ring-1 ring-white/[0.08] sm:p-8 lg:grid-cols-2 lg:gap-12" data-testid="home-agents">
      <div>
        <p className="max-w-[52ch] text-[19px] leading-snug text-slate-100 sm:text-[22px]">In a recorded run, Gemini&rsquo;s first bracket was 2 mm thick, and FORGE measured it as too weak for the brief.</p>
        <p className="mt-4 max-w-[52ch] text-[16px] leading-snug text-slate-300">It asked FORGE to size it. FORGE answered 3.8 mm, and that one met every requirement.</p>
      </div>
      <div className="min-w-0 self-center">
        <p className="text-[15px] leading-snug text-slate-300">21 tools: build, change, check, size and save parts and machines. No key. In Claude Code:</p>
        <div className="mt-3 flex items-center gap-2 rounded-lg bg-ground p-2 pl-3 ring-1 ring-white/10">
          <code tabIndex={0} className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap font-mono text-[13px] text-slate-100" data-testid="home-agents-line">{line}</code>
          <button type="button" onClick={copy} aria-label="Copy the line" className="hit-44 grid h-9 w-9 shrink-0 place-items-center rounded-md text-slate-300 ring-1 ring-white/15 hover:bg-white/[0.06]">{copied ? <Check size={15} /> : <Copy size={15} />}</button>
        </div>
        <p role="status" className="mt-2 text-[13px] leading-snug text-slate-400">{copied ? "Copied." : "Any other MCP client can use the same address."}</p>
      </div>
    </div>
  );
}
