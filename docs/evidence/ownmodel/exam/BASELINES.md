# Rules-only baseline on PRACTICE

"Return the nearest example with the stated numbers put in", as plain code: `backend/forge/bench/ownmodel_baseline.py`.
A keyword choice among the four worked examples, then regular expressions that write the stated sizes, ratio, teeth, module, load,
mass, slope and object width into that example. It makes one answer per request and never sees FORGE's feedback, so one proposal
is the whole run. It declines only a request that names none of the parts it knows.

Run on PRACTICE (on the sealed exam it was run once, at the end, with the same one proposal: 9 of 48 designs and 3 of 12 declines; see
[`SEALED.md`](SEALED.md)):

    cd backend && python -m forge.bench.ownmodel_exam run ../docs/evidence/ownmodel/exam/practice.json --out /tmp/base \
        --source-func forge.bench.ownmodel_baseline:answer --proposals 1

| category | passed |
|---|---|
| near (8) | 7 |
| compose (16) | 1 |
| combine (8) | 0 |
| decline (8) | 0 |
| designs | 8 of 32 (25%) |
| declines | 0 of 8 (0%) |

The go/no-go bar (60% designs, 80% declines) is far from this baseline, and the rules fail exactly where a model has to do work:
putting parts together differently, combining two ideas, and noticing a part that does not exist.

Honesty note: the examiner wrote the practice requests and the baseline, so the baseline author had seen PRACTICE. The regular
expressions were adjusted twice against practice requests (a thickness phrase and a word-boundary bug). The number is therefore an
upper estimate for the same rules on unseen requests.
