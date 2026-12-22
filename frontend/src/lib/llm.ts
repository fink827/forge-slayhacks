// Which AI provider reads the requests: the visitor's own key (Anthropic, or one of the free-tier
// OpenAI-compatible providers this server accepts), the server's own model, or none (the offline
// rule-based parser, which is not AI).
import type { Health, LlmProvider } from "./types";

const ANTHROPIC: LlmProvider = {
  id: "anthropic", label: "Anthropic Claude", model: "", key_hint: "sk-ant-…",
  keys_url: "https://console.anthropic.com/settings/keys", free_tier: "Paid: usage is billed to your Anthropic account.",
  key_optional: false,
};

/** Providers this server accepts a key for (an older server only knows Anthropic). */
export function providersOf(health: Health | null): LlmProvider[] {
  const list = health?.llm.providers;
  return list?.length ? list : [{ ...ANTHROPIC, model: health?.llm.model || "" }];
}

export function providerById(health: Health | null, id: string): LlmProvider {
  const all = providersOf(health);
  return all.find((p) => p.id === id) || all[0];
}

/** Short name in sentences and the chat: "Claude", "Google Gemini", "Groq". */
export function shortName(p: LlmProvider | null | undefined): string {
  return !p || p.id === "anthropic" ? "Claude" : p.label;
}

/** What reads the requests right now, for status lines; null when the offline parser does. */
export function activeAi(health: Health | null, userKey: string | null, keyProvider: string):
    { name: string; model: string; yours: boolean } | null {
  if (userKey) {
    const p = providerById(health, keyProvider);
    return { name: shortName(p), model: p.model, yours: true };
  }
  if (health?.llm.configured) {
    const sp = health.llm.server_provider;
    if (sp && sp !== "anthropic") {
      const p = health.llm.providers?.find((x) => x.id === sp);
      return { name: p?.label || "This server's model", model: health.llm.server_model || p?.model || "", yours: false };
    }
    return { name: "Claude", model: health.llm.model || "", yours: false };
  }
  return null;
}
