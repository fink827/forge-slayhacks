# The same request at every age of the model

The first answers shown at the top of the page `/how-it-learned`, word for word, as the practice exam's runner saved them
(`backend/forge/bench/ownmodel_exam.py`). One folder for each age of the model: `r0` is Qwen3.5 0.8B before any training, `r1`, `r2`
and `r6` are the rounds in [`TRAINING.md`](../TRAINING.md). Rounds 3 to 5 are left out to keep the row short. `ages.json` has their names.

- The four requests were picked by hand, out of the 40 in [`exam/practice.json`](../exam/practice.json), because the change is easy to
  see in 3D. They are no measure of how good the model is; the scores in `TRAINING.md` are, and they allow three tries.
- One pick was changed after reading the answers. Asked for a robot arm with servos (`p33`), the model before training also said no, but
  in its own words and because it is "not a robot". The exam counts only the shorthand's `cannot`, so a cross beside that answer would
  have been unfair. The latch with a solenoid (`p36`) stands there instead: before training the model wrote numbers for it.
- Every age got the same prompt. The model before training had never been shown FORGE's shorthand, so it fails at the first line.
- `python scripts/ownmodel_ages.py` (from `backend/`) reads, builds and grades these answers again and writes what the page shows. It
  stops if a verdict differs from the recorded one. Nothing in it is AI.
