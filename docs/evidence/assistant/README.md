# The in-app Assistant with a real model (free tier)

The app's Assistant can read requests with a language model when the user adds their own key in
**Settings**. Since 2026-12-04 that can be a free-tier key from Google Gemini, Groq or OpenRouter
(`backend/forge/llm_compat.py`), not only an Anthropic key. This folder holds the first runs of
that path against a real provider. Nothing here is a stub.

How it is measured: `backend/scripts/eval_claude.py --provider gemini` sends each request of a
fixed set through the same interpreter the app uses, then grades the answer deterministically
(the action, the part type, every stated parameter within 1 %, and the part must build in the CAD
kernel). The model is the only AI; the grading and the CAD are engineering code. The key is read
from the developer's own `backend/.env` and is never printed or written.

| Date | Model (provider, tier) | Set | Passed | Report |
|---|---|---|---|---|
| 2026-12-05 | `gemini-3.5-flash-lite` (Google Gemini, free) | held-out set `test3`, 62 everyday requests, scores only | **60 of 62** | [20261205-035254-test3.md](20261205-035254-test3.md) |
| 2026-12-05 | `gemini-3.5-flash-lite` (Google Gemini, free) | the script's 27 built-in cases | **23 of 27** | [20261205-034118-built-in.md](20261205-034118-built-in.md) |

Read these with care:

- One run per case, on one day, on one model. No prompt was changed for this model before or
  after the runs.
- All 4 built-in cases that did not pass were the provider answering "503" (server error), not a
  wrong reading; they count as not passed. In the app such a request falls back to the offline
  parser and says so. On `test3` the individual results are not kept (that set is scored
  blind), so we cannot say how many of its 2 were provider errors; the report shows 61 answered
  calls for 62 cases, so at least one was.
- The offline parser scores 62 of 62 and 27 of 27 on these sets today because it was later fixed
  on them; its first, blind score on `test3` was 53 of 62 (`docs/evidence/parser/`).
- Tokens: 700,916 in and 15,073 out for the 62 requests (about 11,500 per request: FORGE sends
  its whole part catalog each time).

The HTTP path the Settings page uses was also called once for real on 2026-12-05 with the same
key (`X-LLM-Provider: gemini`, `X-LLM-Key`): `POST /api/llm/check` answered "ok", and
`POST /api/interpret` with "A PETG shelf bracket, 60 mm base and 50 mm upright, 25 mm wide and
4 mm thick, with a gusset" came back from `gemini-4-hydrogen` as a PETG `bracket` with exactly
those five values and no errors. After these runs the app's default Gemini model was changed from
`gemini-4-hydrogen` to `gemini-3.5-flash-lite`: the first allowed this free key 20 requests a
day, and the second is the one measured above.

Not done: Groq and OpenRouter have not been called with a real key (their request handling is
tested against a stand-in only). The Anthropic (Claude) key path has still not been run with a
real key. The Settings page itself has not been clicked through with a real key; the browser
test uses a stand-in provider.
