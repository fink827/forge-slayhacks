# "Meet the requirements", measured

The button in the Requirements tab runs `backend/forge/solve.py`: deterministic engineering code, no
AI. `backend/scripts/solver_eval.py` ran it on the two brief sets in `backend/scripts/agent_briefs/`,
and `requirements.evaluate` (fine-mesh FEA included) judged every final part.

| Brief set | Met every requirement | Of those, already met before solving |
|---|---|---|
| Development (10) | 10 | 6 |
| **Held out (30)** | **19** | **5** |

- The held-out set was run once, on 2026-12-06 at commit `[revision omitted]`, and nothing was changed after
  it. The development set was used to fix the solver and the offline parser (its first run gave 9 of 10),
  so its 10 of 10 says little about new briefs.
- Every brief can be met: each has a witness design (`agent_briefs/witness/`). The 11 it did not meet
  are the solver's limits (or its starting design's), not impossible briefs.
- Start: what the offline parser makes of the brief's sentence, or the part type's default when that
  is another part type or nothing (3 of the 30). A wrong start counts against the result.
- Time per held-out brief on the developer's M1 laptop: median 4 s, longest 171 s.

**Not the same task as the language model's.** In [`../agent/`](../agent/README.md)
`gemini-3.5-flash-lite` met 51 of 55 held-out runs (28 of 30 after one tool fix). It had only the
brief's sentence and had to work out the requirements itself; the solver is handed them as an object.
Even with that help the solver met fewer. What it offers is that it needs no key, gives the same steps
each time, and says which requirement it could not meet.

On the website (2 vCPU), a 60 × 40 mm PETG bracket for 8 kg at a safety factor of 2 under 12 g met
both requirements in 574 s (one run, 2026-12-06).

Files: `dev.json`, `test.json` (per brief: start, steps, changes, what was not met and why).
