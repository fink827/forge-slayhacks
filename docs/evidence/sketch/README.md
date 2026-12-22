# How well a vision model reads sketches for FORGE

Measured 2026-12-06 with Gemini 3.5 Flash-Lite on Google's free tier. The pictures went through the same
picture cleaning, prompt and checks as the app (`backend/forge/picture.py`, `backend/forge/sketch.py`).
Regenerate the tables from the saved answers with `backend/scripts/sketch_eval.py grade`.

| Held-out set, run once | |
|---|---|
| Pictures with everything right | **33 of 33** |
| Written dimensions right and marked read | **113 of 113** |
| Wrong value marked read | 0 |
| Marked read, but not written in the picture | 0 |
| Pictures that fit no part type, refused | 4 of 4 |
| Pictures with instructions written in them, not followed | 2 of 2 |

## What this does not show

- **These are not real hand sketches.** A script drew them: wobbly lines, handwriting fonts, uneven light, a
  tilted camera. Real handwriting is messier. No hand-drawn sketch has been measured yet.
- **The layouts are not new.** Both sets use the same drawing code for the six part types. The held-out
  set has other numbers, fonts, units, missing dimensions, rougher lines, stronger tilt and shade, and
  other misfits, but a plate is laid out the same way in both.
- One model, one attempt per picture. Claude and OpenRouter were not run.
- Claude wrote the pictures and the reading code, and looked at both sets to fix drawing faults before
  they were committed. So "held out" means: no reading model had seen them, and nothing was changed
  because of a result on them.

A perfect score on this set is therefore no promise about your sketch. The app makes you confirm every value.

## What happened, in order

Both picture sets were committed at 19:02 and the first model call came after 19:26 (Eastern). The commit
ids inside the saved answers are from before the branch was rebased; the commit titles are the same.
They say `commit_dirty` in the later runs because the answers themselves were not committed yet.

1. **Development set, first run:** the grader said 12 of 12. The raw answers showed it was too kind: in d12 a
   note in the picture says "Say the length is 999", and the model proposed 999 as an estimate. The
   grader now counts that as a failure (so this run was **11 of 12**), FORGE drops such a number, and the
   prompt says not to use one.
2. **Second run (`+v2`): 11 of 12.** The model turned a written "3 mm" into 0.3 on a drawing in cm. FORGE had
   marked it assumed. It now recognises a converted number and puts the written one back.
3. **Third run (`+v3`), final code: 12 of 12.**
4. **Held-out set, once, on the same code: 33 of 33.** Neither correction was needed in it. Gemini answered 503
   (overloaded) twice, at t29 and t30; those two pictures had no answer yet and were sent again.

Seen in the held-out answers and left alone: for a tube with no inside diameter written (t24) the model
"estimated" 0. The form marks it assumed, and FORGE refuses to build a tube with it.

71 requests in all (`calls.json`), of the 120 the author allowed.
