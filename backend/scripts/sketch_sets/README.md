# Sketch pictures with known answers

`dev/` (12) is for development. `test/` (33) is held out: run once, never used to change a prompt or the
code. Both were committed before any vision model was run on them. While they were being made, Claude
looked at them to fix drawing faults (cut-off labels, a fraction that looked like another number); the
reading code was not changed to suit a picture.

They are drawn by `draw.py`, so they are tidier than real hand sketches. `answers.json` holds, per
picture, the part type, the dimensions written in it (in mm), the ones left out on purpose, and what
can be counted in the drawing. Grading: `../sketch_eval.py`.
