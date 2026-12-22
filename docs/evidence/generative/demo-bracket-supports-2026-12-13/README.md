# The guided demo's generative bracket: every bolt hole kept (2026-12-13)

Judge pass rc21, finding 2. The demo's step 8 (default L-bracket, "bolted to a wall through its 2 upright holes",
49.05 N down on the shelf, draft resolution, 60 % mass target, Part domain) came back with one of the two wall
bolt holes gone, and its verified safety factor was computed with the part held by the remaining bore only.

| Run | Holes | Mass (target 6.81 g) | Verified SF (p99) | Fixed area found | Time (dev Mac) |
|---|---|---|---|---|---|
| Before the fix, `[revision omitted]` (`0-…png`) | 3 of 4 | 6.60 g | 4.10, **held by one bore** | 0.49 | 90 s |
| Strut fallback, `[revision omitted]` (`1-…png`) | 4 of 4 | 6.92 g | 4.13 | 0.94 | 93 s |
| Flange kept, optimised again, this branch (`2-…png`) | 4 of 4 | 6.81 g | 4.04 | 0.93 | 118 s |

Original part under the same load: SF 5.36 on the normal FEA mesh (the chat's answer, 5.07, is the fine mesh).

**Why the hole went.** Each fixed face is held in every direction, so one bolt hole can take the whole load and
moment by itself; a stiffness optimiser has no reason to keep a second one joined. It carved away what joined the
upper hole's kept ring to the rest, and the clean-up removed the ring as an island. The verification then mapped
the fixed faces together and needed only some of them.

**What changed.**
1. When the optimised design leaves a support joined to nothing, the part's own material between that support
   and the nearest used one (the mounting flange the bolts clamp) is kept solid and the optimisation is run
   again (`reconstruct.mounting_flange`, `pipeline.run`). The optimiser then joins the hole itself: image 2.
   It costs one more optimisation, only when a support was stranded (+25 s here).
2. If that can't be done (the flange would take over a quarter of the design space, or the kept material would
   use up the mass target), a strut at least as wide as the minimum member is added along the cheapest path
   where such a strut fits (never sealing a keep-out in; since [revision omitted]), and the
   result says so with its mass (`reconstruct._reconnect`): image 1.
3. The verification maps each fixed face on its own and refuses the result when one is missing, instead of
   analysing it held by the faces left (`verify._fixed_faces`).

Per-run numbers: `run-rc21.json` ([revision omitted]), `run-dev-branch.json` ([revision omitted]), `run-new.json` (same script, same machine, sequential).
Renders: the delivered triangle mesh, drawn with matplotlib.
Times are from a busy development Mac and only compare with each other.
