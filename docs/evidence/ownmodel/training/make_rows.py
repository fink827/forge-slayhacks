"""Training rows as the site sends them.  python make_rows.py OUT --rows DIR(first.jsonl, repair.jsonl) --edits DIR(edits-*.jsonl)
The dev part is split by a hash of the first user message, so a machine's repair row is on the same side as its first answer."""
import argparse, glob, hashlib, json, random
from collections import Counter
p = argparse.ArgumentParser(); p.add_argument("out"); p.add_argument("--rows", nargs="*", default=[]); p.add_argument("--edits", nargs="*", default=[]); p.add_argument("--repair-share", type=float, default=1.0)
a = p.parse_args(); n, seen, out = Counter(), set(), {"train": [], "dev": []}
def put(kind, messages, group):
    whole = json.dumps(messages)
    if whole in seen: n["copy"] += 1; return
    seen.add(whole); side = "dev" if int(hashlib.sha256(group.encode()).hexdigest(), 16) % 60 == 0 else "train"
    out[side].append(json.dumps({"kind": kind, "messages": messages}, ensure_ascii=False)); n[f"{side} {kind}"] += 1
random.seed(1)
for d in a.rows:
    for kind, f in (("first", "first.jsonl"), ("repair", "repair.jsonl")):
        for line in open(f"{d}/{f}"):
            m = json.loads(line)["messages"]
            if kind == "repair" and random.random() > a.repair_share: continue
            put(kind, m, m[1]["content"].lower())
for d in a.edits:
    for f in sorted(glob.glob(d + "/edits-*.jsonl")):
        for line in open(f):
            try: r = json.loads(line)
            except ValueError: n["cut line"] += 1; continue
            put("change", r["messages"], str(r["seed"]))
for side, rows in out.items(): random.shuffle(rows); open(f"{a.out}_{side}.jsonl", "w").write("\n".join(rows) + "\n")
print(dict(n))
