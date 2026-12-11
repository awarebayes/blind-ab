"""Build a blind A/B queue from two folders of outputs.

Files are matched across folders by stem (file name without extension), so
arm A and arm B must name their outputs after the same job.

  python build_queue.py --a data/baseline --b data/candidate \
      --noise data/baseline_seed2 --controls 5 --repeats 6 --out queue.json

Entries (all share the same json shape, see README):
  test     A vs B                         what you are evaluating
  noise    A vs --noise dir               same model, another seed: the "how big is random variation" yardstick
  control  A vs A (identical file)        sanity check: should read as "same" and ~50/50 left/right
  repeat   copy of random test pairs with sides flipped: measures how consistent the rater is

Sides are randomised per pair from a stable hash, so rebuilding after adding
data keeps the existing ids and sides (and therefore existing votes) valid.
"""
import argparse
import json
import os
import random

VIDEO = {".mp4", ".webm", ".mov", ".m4v"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def scan(d):
    out = {}
    for root, _, files in os.walk(d):
        for f in sorted(files):
            stem, ext = os.path.splitext(f)
            if ext.lower() in VIDEO | IMAGE:
                out.setdefault(stem, os.path.join(root, f))
    return out


def rel(path, root):
    r = os.path.relpath(os.path.abspath(path), root)
    if r.startswith(".."):
        raise SystemExit(f"{path} is outside the serve root {root}; put outputs under that folder or pass --root")
    return r.replace(os.sep, "/")


def entry(pid, group, kind, job, base_name, cand_name, base_file, cand_file, seed):
    return {
        "id": pid, "group": group, "kind": kind, "job": job,
        "base": base_name, "cand": cand_name,
        "base_file": base_file, "cand_file": cand_file,
        "video": os.path.splitext(base_file)[1].lower() in VIDEO,
        "cand_left": random.Random(f"{seed}/side/{pid}").random() < 0.5,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--a", required=True, help="arm A folder: the baseline / old")
    ap.add_argument("--b", required=True, help="arm B folder: the candidate / new")
    ap.add_argument("--noise", help="folder with arm A's model re-run with another seed")
    ap.add_argument("--controls", type=int, default=0, help="number of identical A-vs-A pairs")
    ap.add_argument("--repeats", type=int, default=0, help="number of test pairs repeated with sides flipped")
    ap.add_argument("--name", default="test", help="group name for the A-vs-B pairs")
    ap.add_argument("--label-a", default="A")
    ap.add_argument("--label-b", default="B")
    ap.add_argument("--limit", type=int, default=0, help="max pairs per group (random sample, stable)")
    ap.add_argument("--seed", default="1")
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)), help="folder served by serve.py; queue paths are relative to it")
    ap.add_argument("--out", default="queue.json")
    a = ap.parse_args()

    root = os.path.abspath(a.root)
    A, B = scan(a.a), scan(a.b)
    N = scan(a.noise) if a.noise else {}
    rng = random.Random(a.seed)

    def pick(names):
        names = sorted(names)
        if a.limit and len(names) > a.limit:
            names = sorted(random.Random(f"{a.seed}/limit").sample(names, a.limit))
        return names

    q = []
    test_names = pick(set(A) & set(B))
    for s in test_names:
        q.append(entry(f"{a.name}/{s}", a.name, "test", s, a.label_a, a.label_b, rel(A[s], root), rel(B[s], root), a.seed))
    if a.noise:
        g = f"{a.name} noise"
        for s in pick(set(A) & set(N)):
            q.append(entry(f"{g}/{s}", g, "noise", s, a.label_a, f"{a.label_a} (other seed)", rel(A[s], root), rel(N[s], root), a.seed))
    if a.controls:
        names = sorted(A)
        for s in random.Random(f"{a.seed}/controls").sample(names, min(a.controls, len(names))):
            q.append(entry(f"control/{s}", "control (identical)", "control", s, a.label_a, a.label_a, rel(A[s], root), rel(A[s], root), a.seed))
    tests = [p for p in q if p["kind"] == "test"]
    for p in random.Random(f"{a.seed}/repeats").sample(tests, min(a.repeats, len(tests))):
        q.append(dict(p, id=p["id"] + "#rep", kind="repeat", cand_left=not p["cand_left"]))
    rng.shuffle(q)

    missing = sorted((set(A) ^ set(B)))
    if missing:
        print(f"note: {len(missing)} names exist in only one of A/B and were skipped, e.g. {missing[:3]}")
    if not q:
        raise SystemExit("no matching files found")
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(q, f, indent=1)
    kinds = {}
    for p in q:
        kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
    print(f"wrote {a.out}: {len(q)} pairs {kinds}")


if __name__ == "__main__":
    main()
