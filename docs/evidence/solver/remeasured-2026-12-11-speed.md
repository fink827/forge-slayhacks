# Solver speed-up, measured 2026-12-11

Commit `[revision omitted]` (analyses of the same case run once inside `solve()`; the strong AMG preconditioner for
single cases), reviewed and corrected in the commit after it. `BUDGET_S` (420 s), mesh quality,
tolerances and pass criteria are unchanged. Nothing was tuned on the held-out set.

## Development set, before and after (same time, both runs on a busy machine, load 5–7)

| Brief | Before | After | Less time |
|---|---|---|---|
| d01-bracket-light | 341.6 s | 232.7 s | 31.9 % |
| d09-gusset-bracket | 301.6 s | 209.8 s | 30.4 % |

The other eight dev briefs take 0.4–12 s and did not change. Every field the evaluation script records
other than seconds (pass, requirements met, steps, parameter changes, unmet text) is the same on all 10
(`speed-dev-before.json`, `speed-dev-after.json`). Those fields do not include the full final specs or
FEA figures. Two earlier single runs on a quieter machine (load ≈ 6–10 over the run) gave 376 → 169 s (d01) and 346 → 139 s (d09), with the same final
dimensions (thickness 1.7 and 6.1 mm); they are one run each and were not repeated. **The commit message's
"about 40–55 % less time" overstated this: the paired recorded runs show about 30–32 %.**

## Numerical equivalence: what is and is not shown

The strong preconditioner uses the same residual tests but is a different iteration. On a 2.5 mm
bracket (coarse mesh) the stresses differ from the plain solver's by about 1e-9 MPa and a displacement by
4e-9 mm; the safety factor by about 3e-11. That does not guarantee the same side of a limit when a figure
sits on a limit to nine digits (the review built such a case with a deflection limit). The development
summaries above are unchanged. Equivalence on all geometries, loads and materials is not shown.

## Held-out set (30 briefs), once, 2026-12-11

**18 of 30** met every requirement (Dec 6: 19; loaded re-runs: 15 and 18). Raw rows:
`speed-test-after.json`. Load average when the run ended: 4.3 / 5.3 / 5.9 (1/5/15 min); it was 4.7 at
the start. **This run was not on a quiet machine**: the same session ran two dev evaluations, a 4-minute
and an 11-minute test run beside it, and other sessions use the machine.

| Brief | Dec 6 (s) | 2026-12-11 (s) | Passed |
|---|---|---|---|
| t01-bracket-12kg | 75.1 | 310.7 | yes |
| t02-bracket-abs | 88.2 | 129.6 | yes |
| t04-bracket-long | 171.2 | 497.7 | **no** (time limit) |
| t20-bracket-stiff | 139.3 | 86.4 | yes |
| t30-bracket-lightest | 77.3 | 158.7 | yes |
| t03 aluminium bracket | 31.9 | 30.5 | yes |

All other briefs take under 16 s. Full per-brief times are in `speed-test-after.json`.

- The only difference from Dec 6's 19 is **t04-bracket-long**: it ended with "the time limit was reached
  before every shape was tried" after 497.7 s, holding at 31.9 g against a 30 g limit. The speed-up was not enough for it on this
  loaded run. The Dec 6 time (171 s) was on an idle machine, so t01 (75 → 311 s) and t04 show how much load
  alone moves the times.
- Not an improvement in score: the speed-up cut the time, but the held-out result is still load-dependent. Because
  the run was contaminated by my own concurrent jobs, it does not show how the new code does on an idle machine.
  A clean re-run would be a second look at the held-out set, so I did not do one.
- The 11 non-bracket failures are the same ones as on Dec 6 (parameters that follow from several others, etc.).
