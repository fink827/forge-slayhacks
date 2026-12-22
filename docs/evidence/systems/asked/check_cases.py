#!/usr/bin/env python3
"""Scores a function's output against cases.json.

    python3 check_cases.py answers.json [cases.json] [--json report.json] [--verbose]
    python3 check_cases.py --selftest

answers.json: {case_id: [{"quote", "asked", "measured", "status"}]}, status one of "matches", "differs", "not compared".
Rows are placed on the request by their `quote`: a quote that occurs several times is put on the first occurrence no
earlier row of that case has taken (so rows should come in reading order); a row may also carry "at" (character offset)
to say which occurrence. A row covers every truth entry whose quoted span overlaps the row's span.

Per truth entry, with S the statuses of the rows covering it:
  verdict match     : "differs" in S -> WRONG DIFFER; else "matches" -> correct match; else not compared
  verdict mismatch  : "matches" in S -> WRONG MATCH; else "differs" -> correct differ; else not compared
  verdict ambiguous : "matches" in S -> WRONG MATCH; else "differs" -> WRONG DIFFER; else (not compared) correct
  no row covers it  : uncovered (counted separately; for scoring it is like "not compared")
A wrong match is the worst error, a wrong differ the second worst. Exit code 1 when there is a wrong match.
"""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
OK_STATUS = {"matches", "differs", "not compared"}


def norm_status(s):
    s = str(s).strip().lower()
    return {"match": "matches", "matched": "matches", "differ": "differs", "not_compared": "not compared",
            "not-compared": "not compared", "notcompared": "not compared"}.get(s, s)


def locate(req, quote, taken, at=None):
    """Span (start, end) of a row on the request, or None."""
    if isinstance(at, int) and req[at:at + len(quote)] == quote:
        return (at, at + len(quote))
    for variant in (quote, quote.strip(), re.sub(r"\s+", " ", quote).strip()):
        if not variant:
            continue
        occ = [m.start() for m in re.finditer(re.escape(variant), req)]
        if not occ:
            occ = [m.start() for m in re.finditer(re.escape(variant), req, re.I)]
        if occ:
            free = [o for o in occ if (o, o + len(variant)) not in taken]
            o = (free or occ)[0]
            return (o, o + len(variant))
    return None


def score(cases, answers):
    R = {k: [] for k in ("wrong_match", "wrong_differ", "correct_match", "correct_differ", "not_compared", "uncovered",
                         "ambiguous_ok", "measured_off", "row_on_nothing", "unlocated", "bad_status", "missing_case")}
    for c in cases:
        req = c["request"]
        rows = answers.get(c["id"])
        if rows is None:
            R["missing_case"].append(c["id"])
            rows = []
        taken, placed = set(), []
        for row in rows:
            st = norm_status(row.get("status", ""))
            if st not in OK_STATUS:
                R["bad_status"].append((c["id"], row))
                st = "not compared"
            sp = locate(req, str(row.get("quote", "")), taken, row.get("at"))
            if sp is None:
                R["unlocated"].append((c["id"], row))
                continue
            taken.add(sp)
            placed.append((sp, st, row))
        used = set()
        for t in c["truth"]:
            a, b = t["at"], t["at"] + len(t["quote"])
            hits = [(sp, st, row) for sp, st, row in placed if sp[0] < b and a < sp[1]]
            for h in hits:
                used.add(id(h[2]))
            info = dict(case=c["id"], quote=t["quote"], thing=t["thing"], verdict=t["verdict"], kind=t.get("kind"),
                        truth_measured=t["measured"],
                        rows=[dict(quote=r.get("quote"), asked=r.get("asked"), measured=r.get("measured"), status=s) for _, s, r in hits])
            if not hits:
                R["uncovered"].append(info)
                continue
            S = {s for _, s, _ in hits}
            v = t["verdict"]
            if v == "match":
                if "differs" in S:
                    R["wrong_differ"].append(info)
                elif "matches" in S:
                    R["correct_match"].append(info)
                    for _, s, r in hits:
                        m, tm = r.get("measured"), t["measured"]
                        if s == "matches" and isinstance(m, (int, float)) and isinstance(tm, (int, float)) and abs(m - tm) > max(0.5, 0.02 * abs(tm)):
                            R["measured_off"].append(dict(info, row_measured=m))
                else:
                    R["not_compared"].append(info)
            elif v == "mismatch":
                if "matches" in S:
                    R["wrong_match"].append(info)
                elif "differs" in S:
                    R["correct_differ"].append(info)
                else:
                    R["not_compared"].append(info)
            else:
                if "matches" in S:
                    R["wrong_match"].append(dict(info, ambiguous=True))
                elif "differs" in S:
                    R["wrong_differ"].append(dict(info, ambiguous=True))
                else:
                    R["ambiguous_ok"].append(info)
        for sp, st, row in placed:
            if id(row) not in used and st != "not compared":
                R["row_on_nothing"].append((c["id"], row))
    return R


def report(R, cases, verbose=False):
    tv = [t["verdict"] for c in cases for t in c["truth"]]
    cnt = lambda k: len(R[k])
    print(f"cases {len(cases)}   numbers in truth {len(tv)}   (match {tv.count('match')}, mismatch {tv.count('mismatch')}, ambiguous {tv.count('ambiguous')})")
    print(f"  WRONG MATCHES      {cnt('wrong_match')}   (said 'matches' where the truth is a mismatch or ambiguous)")
    print(f"  WRONG DIFFERS      {cnt('wrong_differ')}   (said 'differs' where the truth is a match or ambiguous)")
    print(f"  correct matches    {cnt('correct_match')}")
    print(f"  correct differs    {cnt('correct_differ')}")
    print(f"  not compared       {cnt('not_compared') + cnt('ambiguous_ok')}   (of which ambiguous numbers rightly left alone: {cnt('ambiguous_ok')})")
    print(f"  uncovered          {cnt('uncovered')}   (numbers in truth that no row covers)")
    extra = (cnt('unlocated'), cnt('bad_status'), cnt('missing_case'), cnt('row_on_nothing'), cnt('measured_off'))
    if any(extra):
        print(f"  also: rows whose quote is not in the request {extra[0]}, bad statuses {extra[1]}, cases with no answer {extra[2]}, "
              f"matches/differs rows on no number {extra[3]}, 'matches' rows whose measured value is off the truth's {extra[4]}")
    for k, title in (("wrong_match", "WRONG MATCHES"), ("wrong_differ", "WRONG DIFFERS")):
        if R[k]:
            print(f"\n{title}:")
        for i in R[k]:
            print(f"  {i['case']} {i['quote']!r} [{i['thing']}] truth={i['verdict']}{' (ambiguous)' if i.get('ambiguous') else ''}"
                  f"{' kind=' + i['kind'] if i['kind'] else ''} measured={i['truth_measured']}"
                  f" <- rows {[(r['quote'], r['status'], r['measured']) for r in i['rows']]}")
    if verbose:
        for k in ("uncovered", "measured_off", "row_on_nothing", "unlocated"):
            if R[k]:
                print(f"\n{k.upper()}:")
            for i in R[k]:
                print("  ", (i["case"], i["quote"], i["thing"]) if isinstance(i, dict) else i)


def selftest():
    cases = json.load(open(os.path.join(HERE, "cases.json")))
    status = {"match": "matches", "mismatch": "differs", "ambiguous": "not compared"}
    oracle = {c["id"]: [{"quote": t["quote"], "asked": None, "measured": t["measured"], "status": status[t["verdict"]], "at": t["at"]} for t in c["truth"]] for c in cases}
    R = score(cases, oracle)
    assert not R["wrong_match"] and not R["wrong_differ"] and not R["uncovered"], R["uncovered"][:2]
    assert len(R["correct_match"]) == sum(t["verdict"] == "match" for c in cases for t in c["truth"]) and not R["measured_off"]
    total = sum(len(c["truth"]) for c in cases)
    cautious = {k: [dict(r, status="not compared") for r in v] for k, v in oracle.items()}
    R = score(cases, cautious)
    assert not R["wrong_match"] and not R["wrong_differ"] and len(R["not_compared"]) + len(R["ambiguous_ok"]) == total
    greedy = {k: [dict(r, status="matches") for r in v] for k, v in oracle.items()}
    R = score(cases, greedy)
    assert len(R["wrong_match"]) == sum(t["verdict"] != "match" for c in cases for t in c["truth"])
    spiteful = {k: [dict(r, status="differs") for r in v] for k, v in oracle.items()}
    R = score(cases, spiteful)
    assert len(R["wrong_differ"]) == sum(t["verdict"] != "mismatch" for c in cases for t in c["truth"])
    # without offsets, rows in reading order land on distinct occurrences of a repeated quote
    c9 = next(c for c in cases if c["id"] == "c09")
    rows = [{k: v for k, v in r.items() if k != "at"} for r in oracle["c09"]]
    R = score([c9], {"c09": rows})
    assert not R["wrong_match"] and not R["wrong_differ"] and not R["uncovered"]
    R = score([c9], {"c09": oracle["c09"][:-1]})
    assert len(R["uncovered"]) == 1
    # a row quoting a longer phrase covers every number inside it
    c1 = next(c for c in cases if c["id"] == "c01")
    R = score([c1], {"c01": [{"quote": "Two 100 × 80 mm plates", "status": "differs"}]})
    assert len(R["wrong_differ"]) == 3
    print("selftest ok")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    if "--json" in sys.argv:
        out = sys.argv[sys.argv.index("--json") + 1]
        args = [a for a in args if a != out]
    if not args:
        print(__doc__)
        sys.exit(2)
    answers = json.load(open(args[0]))
    cases = json.load(open(args[1] if len(args) > 1 else os.path.join(HERE, "cases.json")))
    R = score(cases, answers)
    report(R, cases, "--verbose" in sys.argv)
    if "--json" in sys.argv:
        json.dump({k: [(i if isinstance(i, dict) else list(i)) for i in v] for k, v in R.items()}, open(out, "w"), indent=1, default=str)
    sys.exit(1 if R["wrong_match"] else 0)
