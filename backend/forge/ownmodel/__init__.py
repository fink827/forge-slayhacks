"""Training data for FORGE's own model: pairs of a request in plain words and the shorthand of a machine that answers it.

factory.py writes the pairs, words.py has their vocabulary, verify.py builds every pair with FORGE and keeps the ones whose
numbers are measured on the solids. All three are ordinary code; the model is trained elsewhere on what they produce."""
