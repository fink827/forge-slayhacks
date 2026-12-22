// A stub OpenAI-compatible provider for e2e/llm-providers.spec.ts: it plays a model so the Settings
// and chat flow can be tested with no network and no real key. It is NOT an AI: it answers every
// request with a scripted DesignAction (a wheel whose diameter is the first "<n> mm" in the
// request). Start it, then start the backend with
//   FORGE_LLM_BASE_URL=http://127.0.0.1:8399/v1 FORGE_LLM_MODEL=stub-model
// Keys: "stub-good-key-0001" is accepted, anything else is answered with 401.
import http from "node:http";

const PORT = Number(process.env.STUB_PORT || 8399);
const GOOD = "Bearer stub-good-key-0001";

function send(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

/** A scripted design run: build a thinner bracket, save it, then answer (with a number no tool gave). */
function agentTurn(messages) {
  const done = messages.filter((m) => m.role === "tool").map((m) => JSON.parse(m.content));
  const call = (name, args) => ({ role: "assistant", content: null, tool_calls: [{ id: `c${done.length}`, type: "function", function: { name, arguments: JSON.stringify(args) } }] });
  const message = done.length === 0 ? call("build_part", { part_type: "bracket", params: { thickness: 2.5 } })
    : done.length === 1 ? call("save_design", { spec: done[0].spec })
      : { role: "assistant", content: "Scripted reply, not a model. It holds 99.9 kg." };
  return { model: "stub-model", choices: [{ index: 0, finish_reason: message.content ? "stop" : "tool_calls", message }], usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } };
}

http.createServer((req, res) => {
  let raw = "";
  req.on("data", (c) => { raw += c; });
  req.on("end", () => {
    const auth = req.headers.authorization;
    if (auth && auth !== GOOD) return send(res, 401, { error: { message: "invalid key", code: "invalid_api_key" } });
    if (req.method === "GET" && req.url === "/v1/models") return send(res, 200, { object: "list", data: [{ id: "stub-model" }] });
    if (req.method === "POST" && req.url === "/v1/chat/completions") {
      const body = JSON.parse(raw || "{}");
      if (body.tools) return send(res, 200, agentTurn(body.messages)); // "Design it for me"
      const last = String(body.messages?.at(-1)?.content || "");
      const ask = last.split("New request:").at(-1) || last;
      const d = Number((ask.match(/(\d+(?:\.\d+)?)\s*mm/) || [])[1] || 65);
      const action = { action: "create", template: "wheel", name: "Stub wheel", material: "",
        param_updates: [{ name: "diameter", value: d }], features_json: "",
        explanation: `Stub provider: a ${d} mm wheel (scripted reply, not a model).`,
        assumptions: [], warnings: [], load_n: 0, target_sf: 0, max_deflection_mm: 0 };
      return send(res, 200, { model: "stub-model", choices: [{ index: 0, finish_reason: "stop",
        message: { role: "assistant", content: JSON.stringify(action) } }],
        usage: { prompt_tokens: 1, completion_tokens: 1 } });
    }
    send(res, 404, { error: { message: "not found" } });
  });
}).listen(PORT, "127.0.0.1", () => console.log(`stub OpenAI-compatible provider on ${PORT}`));
