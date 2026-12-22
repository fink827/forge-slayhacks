# "What was asked, and what FORGE measured": how well it reads a request

Measured 2026-12-19. The code is `backend/forge/systems/asked.py`. It is ordinary code, no model. After the Systems Architect
builds a machine, it lists each number of the request as "matches", "differs" or "not compared". It does not change the
Architect, the checks or any published score.

## Results

| set | who wrote it | numbers | matches | differs | not compared | wrong "matches" |
|---|---|---|---|---|---|---|
| 82 requests with known answers, **first full run** | a separate AI agent (Claude) that had not seen the code | 417 | 276 | 18 (+3, see below) | 117 | **0** |
| the same, after the fixes | not independent any more | 417 | 283 | 18 (+3) | 110 | 0 |
| about 400 requests of a reviewer | another AI agent (Claude), judged by hand | about 630 rows | about 275 | about 115 | the rest | 0; about 20 wrong "differs", fixed since |
| the Architect's two held-out sets, saved designs, **run once with the final code** | Claude (set 1), Codex (set 2) | 123 | 71 | 0 | 52 | 0 found by reading |

- In the first set 49 of the 417 numbers were wrong on purpose: 18 were called "differs", the others "not compared".
- "+3": a row about several numbers at once ("two 625 bearings" where two 608 were built) differs although one of them is right.
- An attempt before the first full run crashed on a motor's size. That was fixed first; nothing was scored before it.
- Three numbers were uncovered: "half", "a third", "twice".

## What it does not catch

**On the held-out designs it flagged none of the three numbers known to be wrong.** All three were "not compared":

| request | asked | built | why it was not compared |
|---|---|---|---|
| `held_three_plates` | "35 mm between one plate and the next" | 47 mm | what the gap is between can't be told |
| `h2_lap_splice` | "a 24 mm lap" | 76 mm | no part is called "lap" |
| `h2_opposed_fences` | "a 44 mm clear channel" | 66 mm | no part is called "channel" |

The first is the run that gave the idea for this list. Said as "plates held 35 mm apart" it is flagged (a test does that); in
the request's own words it is not. The code was not changed after this run.

So: a "differs" is worth reading, a "matches" held in every case checked, and "not compared" means a person has to look.
Positions, holes, laps, inside sizes, limits ("at least") and relations ("half as wide") are not compared.

## Files

`asked/cases.json` (requests, machines, true answers), `asked/check_cases.py` (scores an output), `asked/cases_first_run.json`,
`asked/cases_after_fixes.json`, `asked/heldout_rows_2026-12-19.json`. Tests: `backend/tests/test_systems_asked.py`.
