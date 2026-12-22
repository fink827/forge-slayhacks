"use client";
import { Check, KeyRound, Loader2, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import clsx from "clsx";
import { useForge } from "@/lib/store";
import { providerById, providersOf, shortName } from "@/lib/llm";
import { KEY_PROVIDER_LS, lsGet } from "@/lib/store/util";

/** Bring-your-own-key: the visitor picks a provider this server accepts (Anthropic, or a free-tier
 *  OpenAI-compatible one) and pastes their key. The key is held in this tab's memory (or, if they
 *  opt in, this browser's localStorage) and sent only with AI requests. The server never stores it. */
export default function ApiKeySettings({ compact, without }: {
  compact?: boolean;
  /** A provider that what this key is for cannot use: not offered here (as long as another one is). */
  without?: string;
}) {
  const { health, userKey, keyProvider, keyRemembered, keyStatus, setKey, clearKey } = useForge();
  const [draft, setDraft] = useState("");
  const [remember, setRemember] = useState(false);
  const [pick, setPick] = useState<string | null>(null);   // null: the default below
  const llm = health?.llm;
  const all = providersOf(health);
  const providers = without && all.some((x) => x.id !== without) ? all.filter((x) => x.id !== without) : all;
  // A keyless site (no server model) defaults to the free Gemini choice, the path FORGE was measured on,
  // unless the visitor chose another provider before; every provider stays in the list.
  const free = !llm?.configured && !lsGet(KEY_PROVIDER_LS) && providers.some((x) => x.id === "gemini") ? "gemini" : null;
  const p = providers.find((x) => x.id === (pick ?? free ?? keyProvider)) ?? providers[0];
  const active = providerById(health, keyProvider);
  const link = "text-slate-100 underline decoration-white/30 underline-offset-2 hover:decoration-white/70";
  const use = () => { if (draft.trim()) { setKey(draft, remember, p.id); setDraft(""); } };

  if (llm && !llm.byok && !llm.configured) {
    return <p className="text-[12px] text-slate-500">AI interpretation is disabled on this deployment; FORGE&apos;s own fixed rules read your words.</p>;
  }

  return (
    <div className="space-y-2 text-[13px]">
      {llm?.configured && !userKey && (
        <p className="text-slate-400">
          {llm.server_provider && llm.server_provider !== "anthropic"
            ? `This server runs its own model (${llm.server_model}). You can still use your own key instead.`
            : "This server has its own Claude key configured. You can still use yours instead."}
        </p>
      )}
      {userKey ? (
        <div className="rounded-lg bg-emerald-500/[0.07] p-2.5 ring-1 ring-emerald-500/20">
          <div className="flex items-center gap-2 text-emerald-300">
            <ShieldCheck size={13} />
            <span className="font-medium">Your key is active</span>
            <span className="ml-auto font-mono text-[11px] text-emerald-300/70">{userKey.slice(0, userKey.startsWith("sk-") ? 6 : 4)}…{userKey.slice(-4)}</span>
          </div>
          <div className="mt-1 text-[12px] text-slate-300" data-testid="llm-active-provider">
            {active.label}{active.model ? <> · <span className="font-mono text-[11px]">{active.model}</span></> : null}
          </div>
          <div className="mt-0.5 text-[12px] text-slate-400">
            {keyRemembered ? "Remembered in this browser." : "Kept in this tab's memory only — gone when you close it."}
          </div>
          <button onClick={clearKey} className="mt-1.5 flex items-center gap-1 text-[12px] text-red-300 hover:underline"><X size={11} />Remove key</button>
        </div>
      ) : (
        <>
          {providers.length > 1 && (
            <label className="flex items-center gap-2 text-[12px] text-slate-400">
              <span className="shrink-0">Provider</span>
              <select data-testid="llm-provider" aria-label="AI provider" value={p.id} onChange={(e) => setPick(e.target.value)}
                className="min-w-0 flex-1 rounded-md bg-ground px-2 py-1.5 text-[13px] text-slate-100 outline-none ring-1 ring-white/[0.08] focus:ring-accent/50">
                {providers.map((x) => <option key={x.id} value={x.id}>{x.label}{x.id === "anthropic" ? " (paid)" : x.id === "custom" ? "" : " (free tier)"}</option>)}
              </select>
            </label>
          )}
          {!compact && (
            <p className="text-slate-400">
              Paste your own {p.keys_url
                ? <a className={link} href={p.keys_url} target="_blank" rel="noreferrer">{p.id === "anthropic" ? "Anthropic" : p.label} API key</a>
                : "key"} to
              let {p.id === "anthropic" ? "Claude" : <span className="font-mono text-[12px]">{p.model}</span>} interpret your requests.
              {p.id === "anthropic" ? " Usage is billed to your account." : ""}
            </p>
          )}
          {p.id !== "anthropic" && (
            <p className="text-[12px] leading-snug text-slate-500" data-testid="llm-free-tier">{p.free_tier}</p>
          )}
          <div className="flex gap-1.5">
            <div className="flex flex-1 items-center rounded-md bg-ground ring-1 ring-white/[0.08] focus-within:ring-accent/50">
              <KeyRound size={12} className="ml-2 text-slate-500" />
              <input type="password" autoComplete="off" spellCheck={false} value={draft} placeholder={p.key_hint}
                aria-label={`${shortName(p)} API key`}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") use(); }}
                className="w-full min-w-0 bg-transparent px-2 py-1.5 font-mono text-[12px] text-slate-100 outline-none placeholder:text-slate-600" />
            </div>
            <button disabled={!draft.trim() || keyStatus?.state === "checking"} onClick={use}
              className="rounded-md bg-white/10 px-2.5 text-[12px] text-slate-100 hover:bg-white/15 disabled:opacity-40">Use</button>
          </div>
          <label className="flex items-center gap-2 text-[12px] text-slate-400">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} className="accent-accent" />
            Remember on this device (kept in this browser)
          </label>
        </>
      )}
      {keyStatus && keyStatus.state !== "ok" && (
        <div role={keyStatus.state === "error" ? "alert" : "status"} className={clsx("flex items-center gap-1.5 text-[12px]", keyStatus.state === "error" ? "text-red-300" : "text-slate-400")}>
          {keyStatus.state === "checking" ? <Loader2 size={11} className="animate-spin" /> : <X size={11} />}{keyStatus.message}
        </div>
      )}
      {keyStatus?.state === "ok" && userKey && !compact && (
        <div role="status" className="flex items-center gap-1.5 text-[12px] text-emerald-300/80"><Check size={11} />{keyStatus.message}</div>
      )}
      {!compact && (
        <p className="text-[11px] leading-snug text-slate-500">
          The key is sent only with AI requests, over the same connection as the app, and is used for that single request: FORGE&apos;s
          server passes it to the provider you chose and to no one else, and never writes it to disk, its database or its logs.
          Without a key, FORGE&apos;s own fixed rules read your words.
        </p>
      )}
    </div>
  );
}
