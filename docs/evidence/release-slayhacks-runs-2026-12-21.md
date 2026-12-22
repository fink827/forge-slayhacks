# SLAY HACKS release: test runs (2026-12-21)

Copied from the raw logs (not checked in: they hold local paths).

## Backend: the whole `tests` folder at `[revision omitted]`

15,024 tests: **15,015 passed, 9 skipped, none failed.**

The folder ran in 12 parallel groups on a Linux machine (WSL, Python 3.14), 17:05 to 18:43 ET. 15,011 passed, 9 were
skipped and 4 failed there:

- `test_systems_made.py::test_one_built_again_today_is_its_file`
- `test_ownmodel_exam.py::test_the_sealed_exam_is_refused_without_final_and_every_sealed_run_is_logged`
- `test_systems_recolour.py::test_it_is_the_answer_a_build_gives[robot_chassis]`
- `test_systems_build_cache.py::test_the_low_priority_worker_is_one`

The same four failed there in the run before, on code that changes nothing they test. They depend on that machine
(its Python version and how it runs worker processes). At 18:45 they were run again at `[revision omitted]` on the development Mac,
where the release is built: `4 passed`. They count as passed. No assertion or tolerance was changed.

An earlier run of this folder ended without a summary, partway through `test_systems_watch.py`, on both machines.
The cause was a real bug, fixed in `[revision omitted]`. `gmsh.initialize()` sets SIGPIPE back to the operating system's default. After
that, any write to a closed connection by a process that had meshed a part ended that process.
`tests/test_fea_pipes.py` fails without the fix and passes with it. In this run, the group holding those files finished
(`360 passed`).

## Browser: all 55 spec files at `[revision omitted]`

404 tests: **398 passed, 6 skipped, none failed** (`398 passed (1.2h)`, 13:58 to 15:15 ET). The run used a local production
build and a local database, never the live site. The skipped tests need a stand-in model server or a stub provider
(`FORGE_E2E_OWN_PORT`, `e2e/stub-*.mjs`), which this run did not start. From `[revision omitted]` to `[revision omitted]` only the backend
changed, so this run stands for the release.

## After those runs: the changes of the evening, to `[revision omitted]`

The last changes before the release were made after the two full runs above: more ways to word a change to a machine, and
fixes from a test of every feature. They added 210 backend tests and 10 browser tests.

**Browser, all 57 spec files:** 414 tests. Taking each test's latest result: **372 passed, 42 skipped, none failed.** They ran
in parts between 21:29 and 23:20 ET, at commits from `[revision omitted]` to `[revision omitted]`, on a local production build. Seven tests failed in
an earlier part and passed when run again: four after a fix, and three when run on a computer with less other work. All 42
skipped tests need a stand-in model server or a stub provider, which these runs did not start.

**Backend at `[revision omitted]`:** the files that test the changed code: `462 passed`. The whole folder (15,234 tests) has not been
run in one go at this commit.
