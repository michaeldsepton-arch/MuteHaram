"""Ear Check round for choosing HOW to combine the teachers: today's Normal vs each blend recipe, blind tap clips.

Moments: where the listener heard music left by Normal in the last round (reported spots and film moments),
plus a few where Normal sounded clean (to catch blends that take away too much).
Each moment is heard once per version, versions far apart in the list. Writes logs/earcheck/<round>/ and the
offline page. Nothing is played.
"""
import argparse, glob, json, os, random, subprocess, sys, time
import numpy as np, soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teachers as T
from make_round import decode, to_mp3

PC = T.PC
# (source, start s, length s): from round-20261204-0602 answers
MOMENTS = [
    ("report:20261121-211603-3010s", 0, None), ("report:20261119-190653-1141s", 0, None),
    ("report:20261117-205010-732s", 0, None), ("report:20261121-191020-1652s", 0, None),
    ("m545611", 7710, 10), ("m545611", 3720, 10), ("m545611", 510, 10),       # music heard after Normal
    ("m545611", 6300, 10), ("ys-s1e8", 750, 10),                              # Normal sounded clean
]


def load_moment(src, start, dur):
    if src.startswith("report:"):
        fp = glob.glob(os.path.join(PC, "logs", "music-reports", src[7:] + "*-original.flac"))[0]
        x, sr = sf.read(fp, dtype="float32")
        assert sr == T.SR
        return x
    return decode(os.path.join(PC, "logs", "train-audio", "films", src + ".m4a"), start, dur)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", default=None)
    ap.add_argument("--reuse", default=None, help="an earlier blend round: use its saved teacher outputs (no graphics card)")
    ap.add_argument("--moments", type=int, nargs="+", default=None, help="which moments (numbers in MOMENTS)")
    ap.add_argument("--versions", nargs="+", default=None, help="normal and/or recipe names")
    a = ap.parse_args()
    rng = random.Random(time.time())
    name = a.round or time.strftime("blend-%Y%m%d-%H%M")
    rdir = os.path.join(PC, "logs", "earcheck", name)
    os.makedirs(os.path.join(rdir, "clips"), exist_ok=True)

    mom = a.moments if a.moments is not None else list(range(len(MOMENTS)))
    clips = [load_moment(*MOMENTS[j]) for j in mom]
    print(f"{len(clips)} moments, {sum(len(c) for c in clips) / T.SR:.0f} s", flush=True)
    t0 = time.time()
    if a.reuse:
        z = np.load(os.path.join(PC, "logs", "earcheck", a.reuse, "teachers.npz"))
        keys = {k.rsplit("_", 1)[0] for k in z.files}
        parts = {k: [z[f"{k}_{j}"].astype(np.float32) for j in mom] for k in keys}
    else:
        parts = T.run_teachers(clips, log=lambda s: print(f"{time.time() - t0:.0f}s {s}", flush=True))
    if not a.reuse:
        np.savez_compressed(os.path.join(rdir, "teachers.npz"),
                        **{f"{k}_{i}": v[i].astype(np.float16) for k, v in parts.items() for i in range(len(clips))})

    versions = a.versions or ["normal"] + list(T.RECIPES)
    taps = []
    for j, x in enumerate(clips):
        p = {k: v[j] for k, v in parts.items()}
        for ver in versions:
            y = p["normal_rest"] if ver == "normal" else T.blend(x, p, ver)
            taps.append((j, ver, y))
    for _ in range(500):                                   # a moment's versions far apart
        rng.shuffle(taps)
        pos = {}
        for i, (j, *_r) in enumerate(taps):
            pos.setdefault(j, []).append(i)
        if all(min(np.diff(sorted(v))) >= min(4, len(taps) // (2 * len(versions))) for v in pos.values()):
            break
    for j, x in enumerate(clips):                          # the originals, to compare with (music and all)
        to_mp3(x, os.path.join(rdir, "clips", f"o{j:02d}.mp3"))
    items, secret = [], {}
    for t, (j, ver, y) in enumerate(taps, 1):
        iid = f"t{t:02d}"
        to_mp3(y, os.path.join(rdir, "clips", f"{iid}.mp3"))
        items.append({"id": iid, "type": "tap", "clips": {"X": f"{iid}.mp3"}, "original": f"o{j:02d}.mp3"})
        secret[iid] = {"source": MOMENTS[mom[j]][0], "start": MOMENTS[mom[j]][1], "moment": mom[j], "X": ver}
    json.dump({"round": name, "candidate": "hidden", "items": items}, open(os.path.join(rdir, "round.json"), "w"), indent=1)
    json.dump({"candidate": "blend recipes", "recipes": T.RECIPES, "items": secret},
              open(os.path.join(rdir, "secret.json"), "w"), indent=1)
    print(f"round {name}: {len(items)} tap clips", flush=True)
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "make_offline_page.py"), name])


if __name__ == "__main__":
    main()
