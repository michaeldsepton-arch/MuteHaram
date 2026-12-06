"""Build an Ear Check round: today's Normal vs a newly trained version, blind.

Moments come from (1) the 'Music here' spots and (2) films the new version never trained on, at places with music
in the original where the two versions disagree most (the detector only picks WHERE to ask; the user's ears judge).
Each moment is cleaned exactly like playback (10 s windows, middle 6 s kept) by both versions.

  A/B pairs : the same moment, both versions, sides shuffled
  tap clips : moments heard once per version, far apart in the list, version unknown to the listener

Writes logs/earcheck/<round>/{round.json, secret.json, clips/*.mp3}. Nothing is played.
"""
import argparse, copy, glob, json, os, random, subprocess, sys, tempfile, time
import numpy as np, torch, soundfile as sf

PC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PC)
from safetensors.torch import load_file
from muteharam_pc.model import load_network
from muteharam_pc import engine

SR = 44100
W, H = 441000, 264600
MG = (W - H) // 2


def free_mb():
    try:
        return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=10).stdout.split()[0])
    except Exception:
        return 99999


@torch.no_grad()
def clean(net, tg, dev, x):
    """Like playback: 10 s windows every 6 s, the middle 6 s of each kept. x [n, 2] -> [n, 2]."""
    n = len(x)
    xx = np.concatenate([x, np.zeros((-n % H, 2), np.float32)])
    pad = np.concatenate([np.zeros((MG, 2), np.float32), xx, np.zeros((MG, 2), np.float32)])
    out = []
    for b in range(len(xx) // H):
        while free_mb() < 1500:
            torch.cuda.empty_cache(); time.sleep(10)
        w = pad[b * H:b * H + W]
        est = net(torch.from_numpy(np.ascontiguousarray(w.T)).to(dev)[:, None, :])[:, tg, :].float().cpu().numpy().T
        out.append((w - est)[MG:MG + H])
    return np.concatenate(out)[:n]


def decode(path, start=None, dur=None):
    cmd = ["ffmpeg", "-loglevel", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}", "-t", f"{dur:.3f}"]
    cmd += ["-i", path, "-vn", "-ac", "2", "-ar", str(SR), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).reshape(-1, 2).astype(np.float32) / 32768


def to_mp3(y, path):
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as t:
        tmp = t.name
    sf.write(tmp, np.clip(y, -1, 1), SR)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-b:a", "160k", path], check=True)
    os.remove(tmp)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", default="r2", help="training run name (uses its best.safetensors) or a file path")
    ap.add_argument("--round", default=None)
    ap.add_argument("--films", nargs="+", default=["ys-s1e8", "m545611"], help="films the candidate never trained on")
    ap.add_argument("--pairs-spots", type=int, default=6)
    ap.add_argument("--pairs-films", type=int, default=6)
    ap.add_argument("--tap-moments", type=int, default=10)
    ap.add_argument("--clip-s", type=float, default=10.0)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--baseline", default=None, help="compare against these weights instead of today's Normal")
    ap.add_argument("--labels", nargs=2, default=["today's Normal", "new version"], help="names for baseline, candidate")
    ap.add_argument("--force", nargs="*", default=[], help="film:start moments always heard as A/B pairs")
    a = ap.parse_args()

    rng = random.Random(a.seed if a.seed is not None else time.time())
    cand = a.candidate if os.path.exists(a.candidate) else os.path.join(PC, "logs", "train-audio", "runs", a.candidate, "best.safetensors")
    name = a.round or time.strftime("round-%Y%m%d-%H%M")
    rdir = os.path.join(PC, "logs", "earcheck", name)
    os.makedirs(os.path.join(rdir, "clips"), exist_ok=True)

    if torch.cuda.is_available():
        torch.cuda.set_per_process_memory_fraction(0.3)
    old, dev, tg = load_network("music")
    new = copy.deepcopy(old)
    if a.baseline:
        old = copy.deepcopy(old)
        old.load_state_dict(load_file(a.baseline))
        old.eval()
    new.load_state_dict(load_file(cand))
    new.eval()
    score = engine._detector(dev)
    L = int(a.clip_s * SR)

    # (1) the reported spots: the whole clip (10 s before the tap to 2 s after)
    spots = []
    for fp in sorted(glob.glob(os.path.join(PC, "logs", "music-reports", "*-original.flac"))):
        x, _ = sf.read(fp, dtype="float32")
        spots.append({"source": "report:" + os.path.basename(fp)[:-14], "start": 0.0, "x": x})

    # (2) film moments with music in the original, ranked by how differently the two versions sound to the detector
    moments = []
    for film in a.films:
        path = os.path.join(PC, "logs", "train-audio", "films", film + ".m4a")
        x = decode(path)
        for s in range(30 * SR, len(x) - L - 30 * SR, 30 * SR):          # a 10 s look every 30 s
            w = x[s:s + L]
            m0, v0 = score(w)
            if m0 < 0.3:
                continue
            yo, yn = clean(old, tg, dev, w), clean(new, tg, dev, w)
            mo, vo = score(yo)
            mn, vn = score(yn)
            moments.append({"source": film, "start": s / SR, "x16": (w * 32767).astype(np.int16),
                            "diff": abs(mo - mn) + abs(vo - vn), "orig": [m0, v0], "old": [mo, vo], "new": [mn, vn]})
        del x
        print(f"{film}: {len(moments)} music moments so far", flush=True)
    forced = []
    for fs in a.force:                                                 # e.g. scenes where voices were lost before
        film, st = fs.split(":")
        x = decode(os.path.join(PC, "logs", "train-audio", "films", film + ".m4a"), float(st), a.clip_s)
        forced.append({"source": film, "start": float(st), "x16": (x * 32767).astype(np.int16)})
    moments = [m for m in moments if (m["source"], m["start"]) not in {(f["source"], f["start"]) for f in forced}]
    moments.sort(key=lambda m: -m["diff"])
    n_top = (a.pairs_films + a.tap_moments) // 2
    top, rest = moments[:n_top], moments[n_top:]
    rng.shuffle(rest)
    chosen = top + rest[:a.pairs_films + a.tap_moments - n_top]
    rng.shuffle(chosen)
    film_pairs, tap_moms = chosen[:a.pairs_films], chosen[a.pairs_films:]
    film_pairs = forced + film_pairs[:max(0, a.pairs_films - len(forced))]
    spot_pairs = rng.sample(spots, min(a.pairs_spots, len(spots)))

    items, secret, k = [], {}, 0
    def outputs(m):
        x = m["x"] if "x" in m else m["x16"].astype(np.float32) / 32767
        return clean(old, tg, dev, x), clean(new, tg, dev, x)

    for m in spot_pairs + film_pairs:                                  # blind A/B pairs
        k += 1
        iid = f"p{k:02d}"
        yo, yn = outputs(m)
        new_is_a = rng.random() < 0.5
        to_mp3(yn if new_is_a else yo, os.path.join(rdir, "clips", f"{iid}a.mp3"))
        to_mp3(yo if new_is_a else yn, os.path.join(rdir, "clips", f"{iid}b.mp3"))
        x0 = m["x"] if "x" in m else m["x16"].astype(np.float32) / 32767
        to_mp3(x0, os.path.join(rdir, "clips", f"{iid}o.mp3"))          # the original, music and all
        items.append({"id": iid, "type": "ab", "clips": {"A": f"{iid}a.mp3", "B": f"{iid}b.mp3"}, "original": f"{iid}o.mp3"})
        secret[iid] = {"source": m["source"], "start": m["start"], "A": "new" if new_is_a else "old",
                       "B": "old" if new_is_a else "new"}

    taps = []                                                          # each tap moment once per version
    for j, m in enumerate(tap_moms):
        yo, yn = outputs(m)
        for ver, y in (("old", yo), ("new", yn)):
            taps.append((j, ver, y, m))
    for _ in range(200):                                               # keep a moment's two versions far apart
        rng.shuffle(taps)
        pos = {}
        for i, (j, *_r) in enumerate(taps):
            pos.setdefault(j, []).append(i)
        if all(abs(p[0] - p[1]) >= 5 for p in pos.values()):
            break
    for j, m in enumerate(tap_moms):                                   # the originals, music and all, to compare with
        to_mp3(m["x16"].astype(np.float32) / 32767, os.path.join(rdir, "clips", f"o{j:02d}.mp3"))
    tap_items = []
    for t, (j, ver, y, m) in enumerate(taps, 1):
        iid = f"t{t:02d}"
        to_mp3(y, os.path.join(rdir, "clips", f"{iid}.mp3"))
        tap_items.append({"id": iid, "type": "tap", "clips": {"X": f"{iid}.mp3"}, "original": f"o{j:02d}.mp3"})
        secret[iid] = {"source": m["source"], "start": m["start"], "moment": j, "X": ver}

    # mix: a pair after every two tap clips
    ab_items = items
    items = []
    while tap_items or ab_items:
        items += tap_items[:2]; tap_items = tap_items[2:]
        if ab_items:
            items.append(ab_items.pop(0))
    json.dump({"round": name, "candidate": "hidden", "items": items}, open(os.path.join(rdir, "round.json"), "w"), indent=1)
    json.dump({"candidate": cand, "baseline": a.baseline or "today's Normal",
               "labels": {"old": a.labels[0], "new": a.labels[1]}, "items": secret}, open(os.path.join(rdir, "secret.json"), "w"), indent=1)
    print(f"round {name}: {sum(i['type'] == 'ab' for i in items)} pairs, {sum(i['type'] == 'tap' for i in items)} tap clips")
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "make_offline_page.py"), name])


if __name__ == "__main__":
    main()
