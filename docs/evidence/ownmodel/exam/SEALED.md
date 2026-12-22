# The sealed exam

60 requests, held outside the repository in a folder only its owner can read. Nothing about the requests is committed.

- SHA-256 of exam.json: `904d75752d42c0773e6714759421b9e4a1537d2ccc1f20d7f9b9953b2a925f97`
- near the four examples: 12
- put together differently (compose): 24
- two ideas combined (combine): 12
- must be declined (a needed kind of part does not exist): 12
- designs: 48, each with a reference SystemSpec that FORGE builds with no failing check and that the grader gives full credit (48 of 48 pass; checked with `grade-refs`).

Use: `python -m forge.bench.ownmodel_exam run SEALED/exam.json --out DIR ... --final`. Without `--final` it refuses;
with it, each run is logged beside the sealed file, its output may not go inside a git repository, and it prints no
request and no reason, only pass or fail per id and the category counts.

## Result

Taken once for each line, on 2026-12-21, on a development Mac: up to three proposals with FORGE's reasons in between, without the mender.
The copy rule gives one answer a request. Below are only the counts by kind that each run printed; its output is kept outside the repository.

| | near (12) | compose (24) | combine (12) | designs (48) | declines (12) |
|---|---|---|---|---|---|
| Copy the nearest example (ordinary code) | 8 | 1 | 0 | 9 | 3 |
| Qwen3.5 0.8B before training, with the manual and five worked examples | 1 | 1 | 0 | 2 | 8 |
| Round 6, the final model | 6 | 14 | 7 | 27 | 12 |

The bar was at least 29 designs and 10 declines, among other conditions ([`../TRAINING.md`](../TRAINING.md)). The model missed it on
designs, so it is not released.
