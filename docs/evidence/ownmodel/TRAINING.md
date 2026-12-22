# How FORGE's own model was trained, and how to repeat it

FORGE's own model is Qwen3.5 0.8B (Apache 2.0, by the Qwen team), trained further on machines that FORGE's code had generated,
built and measured. The model is AI. The generator, the reader, the CAD builder, the checks and the exam's grader are ordinary code.

It missed the bar of its sealed exam on designs (27 of 48, where it needed 29), so it is not released: see "Scores" below.

## What it learns

A request in plain words goes in, and a short text comes out:

```
A two-wheel robot base with 96 mm wheels that carries 1.8 kg.

from robot_base
wheel_l: diameter=96
duty payload_kg=1.8
```

`backend/forge/systems/shorthand.py` reads that text strictly. A line it can't read is an error that names the line, and nothing in the
text is ever run as code. If a part can't be made, the right answer is `cannot` and a reason.

## Where the lessons come from

`backend/forge/ownmodel/` writes a request and a machine together, builds the machine with FORGE's own builder, and keeps the pair only
if it builds, no check fails, and every number in the request is found on the built machine. No AI is used in these steps. In a sample of
320 seeds, 304 pairs were accepted. [`FACTORY.md`](FACTORY.md) has the sample, the mistakes planted in wrong first answers, and what the
generator can't cover. [`EDITS.md`](EDITS.md) has the same for changes to a machine.

## The rounds

Each round went on from the weights of the one before it.

| | Round 1 | Round 2 |
|---|---|---|
| Started from | Qwen3.5 0.8B | round 1's weights |
| Lessons | 11,398 | 20,154 |
| of them: first answers, corrections of a wrong answer, changes to a machine | 11,398, 0, 0 | 15,794, 1,234, 3,126 |
| Method | LoRA, rank 32, learning rate 2e-4, 16 rows a step | the same |
| Longest row | 1,280 tokens | 2,048 tokens |
| Steps | 1,425 (two passes) | 1,829 of 1,890, stopped by its limit of 200 minutes |

Both ran on one gaming laptop with an NVIDIA RTX 5070 Ti (12 GB), PyTorch 2.11.0 with CUDA 12.8, transformers 5.27.1, peft 0.22.0 and
accelerate 1.16.0. Round 2 held at most 8.9 GB of the card's memory, and at its end the model gave
81 % of the rows set aside letter for letter.

The later rounds ran on the same laptop. Every row of them was written and checked by FORGE's code, as above.

| | Lessons | What was new in them | Length |
|---|---|---|---|
| Round 3 | 33,605 | four batches of first answers, corrections of wrong answers (1,479 of them the model's own), and every change lesson so far | one pass |
| Round 4 | 20,496 | 6,000 older lessons drawn at random, requests in everyday words, lessons aimed at kinds of machine round 3 got wrong, and changes to a machine; no corrections | 2,562 steps (two passes), 131 minutes |
| Round 5 | 7,830 | 3,330 lessons on requests close to what FORGE can't make, some to decline and some to build, with 4,500 of round 4's lessons again | 490 steps (one pass), 19 minutes |
| Round 6 | 12,787 | round 5's 3,330 again, 3,400 first answers of round 4's lessons drawn afresh, and 6,057 changes to a machine (2,543 of them new) | 800 steps (one pass), 34 minutes |

Round 6 used LoRA with rank 96 and learning rate 1.5e-4. Two versions of round 6 were trained, on 15,015 and 12,787 lessons. The rule for
choosing between them was written down before the second one's numbers: the one with more of 610 new change lessons right, if it also
got at least 243 of 301 first answers and 67 of 69 refusals right. All of these lessons were kept out of training. The second version got
590 of the 610 against 582, 253 first answers and 68 refusals, so it was picked. Only the picked version sat the practice exam. Its weights,
in llama.cpp's GGUF format at 8 bits, have the SHA-256 `903c3e88f1e5d5672c137e266c493fdebb1eff8fc9e38dbe6a2f5c410c42514c`.

## Scores

**Practice exam** ([`exam/practice.json`](exam/practice.json)): 32 machines to design and 8 requests to decline. A design passes only if it
builds, no check fails and what the request states is measured on the result. Up to three proposals, with FORGE's reasons in between.
Every answer of these runs is in [`exam/runs/`](exam/runs/), word for word (`practice_round_N.json`), except round 4's.

| | Designs right | Impossible requests declined | Right on the first answer, of all 40 |
|---|---|---|---|
| Copy the nearest example and put the numbers in (ordinary code) | 8 of 32 | 0 of 8 | |
| Qwen3.5 0.8B before training, given only the request | 0 of 32 | 0 of 8 | 0 |
| Qwen3.5 0.8B before training, with the manual and five worked examples | 1 of 32 | 2 of 8 | 1 |
| Round 1 | 16 of 32 | 8 of 8 | 23 |
| Round 2 | 22 of 32 | 8 of 8 | 29 |
| Round 3 | 21 of 32 | 6 of 8 | 27 |
| Round 4 | 24 of 32 | 5 of 8 | 29 |
| Round 5 | 24 of 32 | 8 of 8 | 31 |
| Round 6, the final model | 25 of 32 | 8 of 8 | 31 |

Before training the model had never seen the shorthand, so being given only the request is not a fair test of it: it answers in prose that
FORGE can't read (two of its eight "not declined" answers were refusals in its own words). The fair comparison is the second line, where it
reads the shorthand's manual and five lessons before each request (`source_shown` in `backend/forge/bench/ownmodel_source.py`). That line is the
"before training" score everywhere else.

By kind, round 6 got 7 of 8 near an example, 13 of 16 put together differently and 5 of 8 with two ideas combined (round 2: 7, 11 and 4).
Each round was measured when it was trained, with the exam's code of that day, except round 5: it got 23 of 32 and 8 of 8 then, and 24 and
8 when it sat the exam again with the code that measured round 6. The table shows the second, so that rounds 5 and 6 are compared alike.
Round 4's run was kept only on the training laptop; the others are here. The practice exam was read between rounds to decide what to train
next, so it is not an independent score. In between, FORGE's loop changed too: since round 1 a machine that passes the checks but differs
from the request is also sent back to the model.

**Sealed exam** ([`exam/SEALED.md`](exam/SEALED.md)): 48 machines to design and 12 requests to decline, written before training by a separate AI
agent that had not seen the training data. Its SHA-256 was committed first. Each line of the table below took it once, on 2026-12-21.

| | Designs right | Impossible requests declined |
|---|---|---|
| Copy the nearest example (ordinary code) | 9 of 48 | 3 of 12 |
| Qwen3.5 0.8B before training, with the manual and five worked examples | 2 of 48 | 8 of 12 |
| Round 6, the final model | 27 of 48 | 12 of 12 |

The bar for releasing it was fixed before any result: at least 29 of 48 designs and 10 of 12 declines, at least 20 points better than before
training, better than the copy rule, and a typical answer in under 60 seconds on the real server.

**The model missed the bar on designs, 27 of 48, so it is not released.** The site does not use it, and the model file is not published.
It met the rest: 12 of 12 declines, 52 points better on designs than before training (56 % against 4 %) and better than the copy rule (27
against 9); its answer time was not needed. By kind, it got 6 of 12 near an example, 14 of 24 put together differently and 7 of 12 with two
ideas combined. No design was declined by mistake, and it took 1.37 proposals a request on average. Before training, the model declined
19 of the 48 designs by mistake.

How it was run: code at the commit of the sealed run, on a development Mac, the Q8 GGUF of round 6 (r6b) in llama.cpp, up to three
proposals with FORGE's reasons in between, and without the mender (the code that corrects small slips in the model's text). The model
before training read the manual and five worked examples (`source_shown`, with a 16,384-token context), as on the practice exam. The copy
rule gives one answer a request. As [`exam/SEALED.md`](exam/SEALED.md) says, the run printed only pass or fail per request and the counts
by kind, and its output is kept outside the repository.

**Changing a machine** ([`exam/practice_edits.json`](exam/practice_edits.json), 30 requests, one answer each; runs in
`exam/runs/changes_round_N.json`): round 2 got 25 of 30, round 3 26, round 4 25, round 5 22 and round 6 25. Round 5 fell to 22: four of
its eight misses were text FORGE can't read. Round 6 was trained to win them back, with more change lessons, and did: it gets four of
round 5's misses right and misses one new one. Round 1 did not sit this part.

## Repeat it

You need the base model (Hugging Face `Qwen/Qwen3.5-0.8B`, revision `2fc06364715b967f1860aea9cf38778875588b17`), an NVIDIA card with about
12 GB, and many hours of processor time for the lessons: a pair took 13 seconds at the median on a busy Mac.

1. Make lessons, from `backend/`. Any number of machines can take different seeds, and the command goes on where it stopped.

   ```bash
   PYTHONPATH=. python -m forge.ownmodel.verify run --seeds 1000000:1020000 --workers 12 --out data
   PYTHONPATH=. python -m forge.ownmodel.verify rows data --to rows
   PYTHONPATH=. python -m forge.ownmodel.verify_edits run --seeds 5000000:5005000 --workers 6 --out edits    # changes to a machine
   ```
2. Join them, with a part set aside by a hash of the request, and train.

   ```bash
   T=../docs/evidence/ownmodel/training
   python $T/make_rows.py lessons --rows rows --edits edits
   python $T/train.py --model models/Qwen3.5-0.8B --data lessons_train.jsonl --dev lessons_dev.jsonl --out runs/a --epochs 2 --max-len 2048
   ```
3. Turn `runs/a/model` into one GGUF file with llama.cpp's converter (build b12774 was used here).

   ```bash
   python llama.cpp/convert_hf_to_gguf.py runs/a/model --outtype q8_0 --outfile forge-own-Q8_0.gguf
   ```
4. Serve it ([`OWN_MODEL_SERVING.md`](../../OWN_MODEL_SERVING.md), "On your own computer") and give it the practice exam.

   ```bash
   FORGE_OWN_MODEL_URL=http://127.0.0.1:8198 PYTHONPATH=. python -m forge.bench.ownmodel_exam run \
       ../docs/evidence/ownmodel/exam/practice.json --out practice_out \
       --source-func forge.bench.ownmodel_source:source --convert forge.bench.ownmodel_source:convert
   ```

`training/train.py` is the trainer as it was used. `training/make_rows.py` is the script that joined round 2's rows, with the name of the
change files corrected. Round 1 was joined by an earlier script that also left out pairs with a sentence that wasn't true of their machine;
`verify rows` does that now. The steps have not been run again from this copy, and a repeat will give slightly different weights.

## Limits

- It is a small model. On the practice exam round 6 still got 7 of 32 machines wrong: two in text FORGE can't read, three that FORGE
  could not build or whose checks failed, and two that pass every check but differ from the request.
- The requests in the lessons come from templates, all in English. People write in more ways than that.
- It works with the parts FORGE has: plates, brackets, blocks, wheels, spur gears, shafts, bearings, screws and NEMA 17 motors. Trains of
  three or more gears, frames made of bars, couplings and electronics are not in the lessons.
- A machine that passes is right by calculation and CAD measurement. One has been made: a box with a lid, 3D-printed, and its lid fits. No
  machine that moves has been built.
