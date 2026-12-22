# FORGE: development timeline

This repository is a one-commit public copy of a private development repository. The private history has
**880 commits that are not merges** (at `[revision omitted]`, 2026-12-19), the first on **2026-11-07**. This page
is generated from that history and carries counts and dates only, no commit messages.

## Commits per day (not counting merges)

| Date | Commits | Date | Commits | Date | Commits |
|---|---|---|---|---|---|
| Nov 7 | 29 | Nov 30 | 38 | Dec 7 | 35 |
| Nov 8 | 5 | Dec 1 | 17 | Dec 8 | 61 |
| Nov 9 | 7 | Dec 3 | 20 | Dec 9 | 28 |
| Nov 10 | 38 | Dec 4 | 28 | Dec 10 | 4 |
| Nov 11 | 10 | Dec 5 | 37 | Dec 11 | 49 |
| Nov 12 | 22 | Dec 6 | 55 | Dec 12 | 20 |
| Nov 27 | 10 | | | Dec 13 | 74 |
| Nov 28 | 28 | | | Dec 14 | 21 |
| Nov 29 | 14 | | | Dec 15 | 30 |
| | | | | Dec 16 | 77 |
| | | | | Dec 17 | 105 |
| | | | | Dec 18 | 17 |
| | | | | Dec 19 | 1 |

There are no commits from Nov 13 to Nov 26, and none on Dec 2 (the day the first demo server was broken
into and deleted; see "Reliability & security" in REFERENCE.md).

## When the major parts first appeared

Dates are the first commit that touches the code named in the second column.

| First commit | What | Where |
|---|---|---|
| Nov 7 | Baseline import: the first night's work, with the parametric part types, the CAD kernel build, the finite-element analysis and the request interpreter already in it | `backend/forge/fea.py`, `backend/forge/ai.py` |
| Nov 9 | Topology optimisation (generative design) | `backend/forge/topopt/` |
| Nov 27 | Desktop app packaging | `desktop/` |
| Nov 30 | Design review: fixes that are checked on the rebuilt part | `backend/forge/review.py` |
| Dec 3 | FORGE as an MCP server | `backend/forge/routes/mcp.py` |
| Dec 4 | Requirements the part is held to | `backend/forge/requirements.py` |
| Dec 6 | Sketch to CAD | `backend/forge/sketch.py` |
| Dec 7 | Systems (several parts as one machine), its strength checks, its build package and the Systems Architect | `backend/forge/systems/` |
| Dec 8 to 9 | Held-out benchmarks of the Architect | `docs/evidence/systems/` |
| Dec 11 to 19 | Review passes, fixes and release candidates rc20 to rc30 | `docs/evidence/` |
| Dec 19 to 20 | FORGE's own small model: the lesson generator, the sealed exam, the first two training rounds, and the pages that use it | `backend/forge/ownmodel/`, `backend/forge/systems/own.py`, `docs/evidence/ownmodel/` |
| Dec 19 to 20 | Run it (motion and its fix), Change it, Build it | `backend/forge/systems/motion.py`, `plain_edit.py`, `guide.py` |

The counts above stop at `[revision omitted]`; the work of Dec 19 and 20 in the last two rows came after it.
