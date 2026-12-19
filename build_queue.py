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

--flip adds an NVIDIA FLIP error map per image pair (PNG in <queue>_flip/ next
to the queue) and its mean to the queue entry. The maps are computed under
`uv run --with flip-evaluator --with pillow`; without --flip nothing beyond
the standard library is needed.
"""
import argparse
import hashlib
import json
import os
import random
import subprocess
import sys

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


def flip_worker(spec_path):
    import flip_evaluator
    import numpy as np
    from PIL import Image

    def load(path):
        return np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255

    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    means_path = os.path.join(spec["dir"], "means.json")
    means = {}
    if os.path.exists(means_path):
        with open(means_path, encoding="utf-8") as f:
            means = json.load(f)
    for k, (name, (ref, test)) in enumerate(sorted(spec["pairs"].items()), 1):
        emap, mean, _ = flip_evaluator.evaluate(load(ref), load(test), "LDR", parameters={"ppd": spec["ppd"]})
        Image.fromarray(np.clip(emap * 255 + 0.5, 0, 255).astype(np.uint8)).save(os.path.join(spec["dir"], name))
        means[name] = float(mean)
        print(f"flip {k}/{len(spec['pairs'])} {name} mean {mean:.4f}", flush=True)
    with open(means_path, "w", encoding="utf-8") as f:
        json.dump(means, f, indent=1)


def add_flip(q, root, out, ppd):
    d = os.path.splitext(os.path.abspath(out))[0] + "_flip"
    os.makedirs(d, exist_ok=True)
    pairs = {}
    for p in q:
        if p["video"]:
            continue
        name = hashlib.sha1(f"{p['base_file']}|{p['cand_file']}|{ppd}".encode()).hexdigest()[:16] + ".png"
        p["flip_file"] = rel(os.path.join(d, name), root)
        pairs[name] = [os.path.join(root, p["base_file"]), os.path.join(root, p["cand_file"])]
    means_path = os.path.join(d, "means.json")
    means = {}
    if os.path.exists(means_path):
        with open(means_path, encoding="utf-8") as f:
            means = json.load(f)
    todo = {n: ab for n, ab in pairs.items() if n not in means or not os.path.exists(os.path.join(d, n))}
    if todo:
        spec = os.path.join(d, "todo.json")
        with open(spec, "w", encoding="utf-8") as f:
            json.dump({"ppd": ppd, "dir": d, "pairs": todo}, f)
        subprocess.run(["uv", "run", "--no-project", "--with", "flip-evaluator", "--with", "pillow", "python",
                        os.path.abspath(__file__), "--flip-worker", spec], check=True)
        os.remove(spec)
        with open(means_path, encoding="utf-8") as f:
            means = json.load(f)
    for p in q:
        if "flip_file" in p:
            p["flip_mean"] = round(means[os.path.basename(p["flip_file"])], 6)
    print(f"flip: {len(pairs)} maps ({len(todo)} new) in {d}, ppd {ppd}")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--flip-worker":
        return flip_worker(sys.argv[2])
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
    ap.add_argument("--flip", action="store_true", help="add an NVIDIA FLIP error map and mean per image pair (needs uv)")
    ap.add_argument("--ppd", type=float, default=85.5, help="FLIP pixels per degree (default: phone at 30 cm, see README)")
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
    if a.flip:
        add_flip(q, root, a.out, a.ppd)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(q, f, indent=1)
    kinds = {}
    for p in q:
        kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
    print(f"wrote {a.out}: {len(q)} pairs {kinds}")


if __name__ == "__main__":
    main()
