# Held-out set re-measured on rc11, 2026-12-11

**Result: 18 of 30 met every requirement (5 already did before solving)**, against 19 of 30 on 2026-12-06 (`test.json`, unchanged).

- Code: `main` at [revision omitted] (rc11, live as [revision omitted]; the later commit is docs only). The held-out set and the solver were not changed or tuned. No model key: the start is the offline parser (deterministic).
- Command, in `backend/`: `python scripts/solver_eval.py test --out ../docs/evidence/solver/test-2026-12-11-rc11.json`. Run 2026-12-11 about 14:00–14:43 ET on the developer's M1 Mac.
- **Only one brief differs from 2026-12-06: t04-bracket-long, met → not met.** It took 617 s and the solver says "the time limit was reached before every shape was tried" (`forge/solve.py` starts no new finite-element search after 420 s). During those minutes the Mac's load rose to 13–35, because other sessions were running tests. The 2026-12-10 re-measure showed that the same code meets t04 with no time limit (width 22.5 mm, 6.7 mm + gusset).
- The other three brackets the 2026-12-10 run lost to the budget (t01, t02, t30) were met this time. So the hot-spot sizing rule from 2026-12-09 did not lose any brief on its own. It does make the bracket searches slower (t01–t04: 513, 518, 99, 617 s), which brings them near the 420 s budget.
- Not like-for-like, for the same reason as the 2026-12-10 note: when the budget is hit, the result depends on machine speed. **Quote 18 of 30 only with that caveat, or keep quoting 19 of 30 (2026-12-06) with its date.**
