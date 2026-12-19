"""Summarize votes.jsonl from serve.py.

  python analyze.py [votes.jsonl] [--queue queue.json]

Per group: win rate of the new arm (B) over the old arm (A), mean strength,
tag counts, position bias. Then repeat consistency and a comparison of every
test group against the noise and control groups.

Strength score per vote: new much +2, new slightly +1, same 0, old slightly -1,
old much -2. "Both bad" votes are counted separately and left out of the mean.
If a pair was voted more than once, the latest vote wins.
"""
import argparse
import json
import math
import os
from collections import Counter, defaultdict

SCORE = {("cand", "much"): 2, ("cand", "slight"): 1, ("same", ""): 0, ("base", "slight"): -1, ("base", "much"): -2}


def wilson(k, n, z=1.96):
    if not n:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - r) / d, (c + r) / d)


def load(path):
    votes = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                v = json.loads(line)
                votes[v["id"]] = v
    return votes


def stats(vs):
    c = Counter(v["winner"] for v in vs)
    new, old, same, bad = c["cand"], c["base"], c["same"], c["both_bad"]
    scores = [SCORE[(v["winner"], v.get("strength", "") if v["winner"] != "same" else "")] for v in vs if v["winner"] in ("cand", "base", "same")]
    left = sum(1 for v in vs if v["side_choice"] == "left")
    sided = sum(1 for v in vs if v["side_choice"] in ("left", "right"))
    return {"n": len(vs), "new": new, "old": old, "same": same, "bad": bad,
            "rate": new / (new + old) if new + old else None,
            "ci": wilson(new, new + old), "mean": sum(scores) / len(scores) if scores else None,
            "left": left, "sided": sided}


def fmt(x, p=2):
    return "-" if x is None else f"{x:.{p}f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("votes", nargs="?", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "votes.jsonl"))
    ap.add_argument("--queue", help="queue json, to report how many pairs are still unrated")
    a = ap.parse_args()
    votes = load(a.votes)
    if not votes:
        raise SystemExit("no votes yet")

    groups = defaultdict(list)
    kind_of = {}
    for v in votes.values():
        if v.get("kind") == "repeat":
            continue
        groups[v["group"]].append(v)
        kind_of[v["group"]] = v.get("kind", "test")

    print(f"{len(votes)} votes, {len(groups)} groups\n")
    print(f"{'group':32} {'kind':8} {'n':>4} {'new':>4} {'old':>4} {'same':>5} {'bad':>4} {'win rate':>9} {'95% CI':>13} {'mean':>6} {'left%':>6}")
    S = {}
    for g in sorted(groups):
        s = S[g] = stats(groups[g])
        ci = f"{s['ci'][0]:.2f}-{s['ci'][1]:.2f}" if s["new"] + s["old"] else "-"
        lp = f"{100 * s['left'] / s['sided']:.0f}" if s["sided"] else "-"
        print(f"{g[:32]:32} {kind_of[g]:8} {s['n']:>4} {s['new']:>4} {s['old']:>4} {s['same']:>5} {s['bad']:>4} {fmt(s['rate']):>9} {ci:>13} {fmt(s['mean']):>6} {lp:>6}")
    print("\nwin rate = new / (new + old), ties and both-bad excluded. left% far from 50 means a position bias.")

    print("\ntag counts (which side the rater said has the problem)")
    any_tag = False
    for g in sorted(groups):
        tc = defaultdict(lambda: Counter())
        for v in groups[g]:
            who = "old" if v["winner"] == "cand" else "new" if v["winner"] == "base" else "both"
            for t in v.get("tags", []):
                tc[t][who] += 1
        for t, c in sorted(tc.items(), key=lambda kv: -sum(kv[1].values())):
            any_tag = True
            print(f"  {g[:32]:32} {t:20} new={c['new']} old={c['old']} both={c['both']}")
    if not any_tag:
        print("  (none)")

    if any("flip_seen" in v for v in votes.values()):
        print("\nsplit by whether the FLIP map was shown before the vote")
        for g in sorted(groups):
            for seen in (False, True):
                vs = [v for v in groups[g] if v.get("flip_seen", False) == seen]
                if vs:
                    s = stats(vs)
                    print(f"  {g[:32]:32} {'flip seen' if seen else 'no flip':9} n={s['n']} new={s['new']} old={s['old']} same={s['same']} bad={s['bad']} win rate {fmt(s['rate'])} mean {fmt(s['mean'])}")

    reps = [v for v in votes.values() if v.get("kind") == "repeat"]
    agree = n = 0
    for r in reps:
        o = votes.get(r["id"].removesuffix("#rep"))
        if o:
            n += 1
            agree += o["winner"] == r["winner"]
    print(f"\nrepeat consistency: {agree}/{n} same answer" + (f" ({100 * agree / n:.0f}%)" if n else ""))

    noise = [v for g in groups if kind_of[g] == "noise" for v in groups[g]]
    control = [v for g in groups if kind_of[g] == "control" for v in groups[g]]
    ns = stats(noise) if noise else None
    cs = stats(control) if control else None
    print("\ntest vs noise / control")
    if cs:
        print(f"  control (identical pairs): {cs['same']}/{cs['n']} voted same, {cs['bad']} both bad; left% = {100 * cs['left'] / cs['sided']:.0f}" if cs["sided"] else f"  control: {cs['same']}/{cs['n']} voted same")
    if ns:
        print(f"  noise: win rate {fmt(ns['rate'])} (new {ns['new']}, old {ns['old']}, same {ns['same']}), mean {fmt(ns['mean'])}")
    for g in sorted(groups):
        if kind_of[g] != "test":
            continue
        s = S[g]
        line = f"  {g}: win rate {fmt(s['rate'])} [{s['ci'][0]:.2f}-{s['ci'][1]:.2f}], mean {fmt(s['mean'])}"
        if ns and ns["rate"] is not None and s["rate"] is not None:
            lo, hi = s["ci"]
            if lo <= ns["rate"] <= hi:
                line += f"  -> indistinguishable from noise ({fmt(ns['rate'])})"
            elif s["rate"] > ns["rate"]:
                line += f"  -> better than noise ({fmt(ns['rate'])})"
            else:
                line += f"  -> worse than noise ({fmt(ns['rate'])})"
        elif not ns:
            line += "  (no noise group to compare with)"
        print(line)

    if a.queue:
        with open(a.queue, encoding="utf-8") as f:
            ids = {p["id"] for p in json.load(f)}
        print(f"\nunrated pairs: {len(ids - set(votes))} of {len(ids)}")


if __name__ == "__main__":
    main()
