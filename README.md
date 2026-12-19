# blind-ab

A small local tool for blind A/B comparison of images and videos. You see two
outputs side by side, with the sides shuffled and unlabeled, and vote which is
better and by how much. Votes go to a plain `votes.jsonl` file. Python standard
library only, no installs.

## Run it

```
python serve.py            # http://localhost:8780/blind.html
```

The bundled example (`example/queue.json`, two images and one clip with a sine
tone) opens by default. Pick another queue with `?q=`:

```
http://localhost:8780/blind.html?q=queue.json
```

`python serve.py 9000` changes the port, `--host 0.0.0.0` shares it on the local
network, `--votes FILE` changes where votes are written.

## Why blind, noise controls and flipped repeats

- **Blind, shuffled sides.** Raters who know which side is "new" tend to favour
  it (or distrust it). Each pair gets a random side, and you only see LEFT/RIGHT.
- **Noise arm.** Two runs of the same model with different seeds already differ.
  If a candidate "wins" 60% of the time but the same model with another seed also
  "wins" 55%, the candidate is not better, it is just different. The noise group
  gives you that yardstick.
- **Identical controls.** A-vs-A pairs should be rated "same" and split 50/50
  between left and right when forced. If they are not, the rater (or the UI) is
  biased.
- **Flipped repeats.** Some pairs come back with the sides swapped. Agreement
  with the first answer tells you how reliable the rater is.

## Build a queue from your outputs

Put outputs where `serve.py` can serve them (any folder under this one, for
example `data/`, which is git-ignored), named after the same job in each arm:

```
data/baseline/job_001.mp4        data/candidate/job_001.mp4        data/baseline_seed2/job_001.mp4
```

```
python build_queue.py --a data/baseline --b data/candidate \
    --noise data/baseline_seed2 --controls 5 --repeats 6 \
    --name "candidate vs baseline" --label-a baseline --label-b candidate \
    --out queue.json
```

Files are matched by stem. Rebuilding after adding data keeps existing ids and
side assignments, so earlier votes stay valid. Use `--limit N` to sample, and
`--root DIR` if the served folder is not this one.

### FLIP difference maps (optional)

`--flip` adds an [NVIDIA FLIP](https://github.com/NVlabs/flip) error map (LDR)
for every image pair. It needs [uv](https://docs.astral.sh/uv/): the maps are
computed under `uv run --with flip-evaluator --with pillow` (FLIP's own loader
reads no JPEG), at build time only. The viewer
and the other scripts stay standard library.

```
python build_queue.py --a data/baseline --b data/candidate ... --flip --out data/q.json
```

The maps go to `data/q_flip/` (PNG, magma: black = no visible difference), and
each entry gets `flip_file` and `flip_mean`. Rebuilds reuse maps already
computed. Video pairs get no map.

`--ppd` sets FLIP's pixels per degree. The default 85.5 is a phone at 30 cm:
an image 1062 px wide on a screen 6.5 cm wide, so
`ppd = 0.30 * 1062 / 0.065 * pi / 180`. Recompute it for another screen.

In the viewer `D` toggles the map over both sides. It is off on every new pair.
The map is the same on both sides, so it does not tell which side is which, and
the mean is never shown. A vote cast after the map was shown records
`flip_seen: true` (`false` otherwise; queues without maps don't record it), and
`analyze.py` splits each group by it.

### Queue json format

A list of pairs:

```json
{
  "id": "candidate vs baseline/job_001",
  "group": "candidate vs baseline",
  "kind": "test",
  "job": "job_001",
  "base": "baseline",
  "cand": "candidate",
  "base_file": "data/baseline/job_001.mp4",
  "cand_file": "data/candidate/job_001.mp4",
  "video": true,
  "cand_left": false
}
```

- `id`: unique and stable; votes are keyed by it. Repeats end in `#rep`.
- `kind`: `test`, `noise`, `control` or `repeat`.
- `base_file` / `cand_file`: paths relative to the served folder. `base` is the
  old/baseline arm (A), `cand` the new/candidate arm (B).
- `cand_left`: whether the candidate is shown on the left.
- `video`: true for mp4/webm, false for images.
- `flip_file`, `flip_mean`: only with `--flip`, see above.

## Keyboard

| key | action |
| --- | --- |
| `1` | left much better |
| `2` or left arrow | left slightly better |
| `3` or down arrow | same |
| `4` or right arrow | right slightly better |
| `5` | right much better |
| `B` | both bad |
| hold `Space` | swap sides while held (the label shows "swapped") |
| `P` | pause / play both videos together |
| `M` | mute / unmute all |
| `U` | back to the previous pair |
| `F` | fit to pane |
| `D` | show / hide the FLIP map (queues built with `--flip`) |
| `C` / `Esc` | focus / leave the comment box (keys are ignored while typing) |

Mouse: wheel zooms, drag pans, double click toggles 1:1 and fit. Click tags to
mark what is wrong with the worse side. Letter shortcuts use the physical key,
so they also work on non-Latin layouts.

### Sound

Videos start muted. Hover a video to hear it; the other stays silent. The
hovered side owns the sound, also while you swap sides with `Space`. Browsers
block sound before the first click or key press, so a "click once to enable
sound" hint shows until you interact with the page.

## Analyze

```
python analyze.py votes.jsonl --queue queue.json
```

Prints, per group: counts, win rate of the new arm (ties and both-bad
excluded) with a 95% Wilson interval, mean strength (+2 new much ... -2 old
much), left-side share (position bias), tag counts by side, repeat consistency,
and a comparison of each test group with the noise group and the identical
controls. The in-page "Results" screen shows the same tables for the current
browser's votes.

The latest vote per pair id wins, so re-rating a pair replaces the earlier
answer.
