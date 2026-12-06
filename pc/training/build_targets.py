"""Make the combined model's practice material: real film moments with music, and what the teachers say should be
left once the music is gone (the blend the listener picked by ear: "strict_voicesafe", Ear Check rounds 2 and 3).

For every film: a 10 s look every 10 s; moments where the detector hears music (it only picks WHERE to look) are
taken, up to --per-film of them spread over the film. All four teachers run over those moments (one model at a
time on the graphics card, stepping aside for other programs), and the blend is saved:
  logs/train-audio/targets/<film>-x.npy   int16 [N, 441000, 2]   the original moments
  logs/train-audio/targets/<film>-y.npy   int16 [N, 441000, 2]   what should be left (the blend)
  logs/train-audio/targets/<film>-info.npy float [N, 2]          start (s), detector music
Films already done are skipped, so it can be stopped and started again. Nothing is played.
"""
import argparse, glob, os, subprocess, sys, time
import numpy as np, torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teachers as T

PC = T.PC
ROOT = os.path.join(PC, "logs", "train-audio")
OUT = os.path.join(ROOT, "targets")
W = 10 * T.SR
RECIPE = "strict_voicesafe"


def decode16(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vn", "-ac", "2", "-ar", str(T.SR),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).reshape(-1, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--films", nargs="*", default=None)
    ap.add_argument("--per-film", type=int, default=50)
    ap.add_argument("--min-music", type=float, default=0.25)
    ap.add_argument("--val", nargs="+", default=["ys-s1e8", "m545611"], help="judging films: fewer moments")
    ap.add_argument("--per-val-film", type=int, default=20)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    logf = open(os.path.join(OUT, "log.txt"), "a", encoding="utf-8")
    def log(s):
        line = time.strftime("%H:%M:%S ") + s
        print(line, flush=True); logf.write(line + "\n"); logf.flush()

    films = a.films or sorted(os.path.basename(p)[:-4] for p in glob.glob(os.path.join(ROOT, "films", "*.m4a")))
    films = sorted(films, key=lambda f: f in a.val)            # judging films last
    from muteharam_pc import engine
    for film in films:
        if os.path.exists(os.path.join(OUT, f"{film}-info.npy")):
            continue
        t0 = time.time()
        x16 = decode16(os.path.join(ROOT, "films", film + ".m4a"))
        T.polite()
        score = engine._detector("cuda" if torch.cuda.is_available() else "cpu")
        cand = []
        for s in range(0, len(x16) - W, W):
            m, _v = score(x16[s:s + W].astype(np.float32) / 32768)
            if m >= a.min_music:
                cand.append((s, float(m)))
        torch.cuda.empty_cache()
        k = a.per_val_film if film in a.val else a.per_film
        if len(cand) > k:                                       # spread over the whole film
            cand = [cand[int(i)] for i in np.linspace(0, len(cand) - 1, k)]
        log(f"{film}: {len(cand)} moments with music (of {len(x16) // W} looks), choosing took {time.time() - t0:.0f}s")
        if not cand:
            np.save(os.path.join(OUT, f"{film}-info.npy"), np.zeros((0, 2), np.float32)); continue
        clips = [x16[s:s + W].astype(np.float32) / 32768 for s, _ in cand]
        del x16
        # the first three teachers' answers are kept on disk, so a restart only has SAM left to do
        cache = os.path.join(OUT, f"{film}-parts.npz")
        if os.path.exists(cache):
            with np.load(cache) as z:                           # closed again, so it can be deleted at the end
                parts = {k: [z[f"{k}_{j}"].astype(np.float32) for j in range(len(clips))]
                         for k in {f.rsplit("_", 1)[0] for f in z.files}}
            log(f"  {film}: Normal, Bandit and RoFormer answers reused")
        else:
            parts = T.run_teachers(clips, log=lambda s: log(f"  {film}{s}"), which=("normal", "bandit", "roformer"))
            np.savez(cache, **{f"{k}_{j}": v[j].astype(np.float16) for k, v in parts.items() for j in range(len(clips))})
        parts.update(T.run_teachers(clips, log=lambda s: log(f"  {film}{s}"), which=("sam",)))
        ys = []
        for j, x in enumerate(clips):
            ys.append(T.blend(x, {kk: v[j] for kk, v in parts.items()}, RECIPE))
        to16 = lambda arr: (np.clip(np.stack(arr), -1, 1) * 32767).astype(np.int16)
        np.save(os.path.join(OUT, f"{film}-x.npy"), to16(clips))
        np.save(os.path.join(OUT, f"{film}-y.npy"), to16(ys))
        np.save(os.path.join(OUT, f"{film}-info.npy"), np.array([[s / T.SR, m] for s, m in cand], np.float32))
        if os.path.exists(cache):
            os.remove(cache)
        log(f"{film}: saved {len(clips)} moments in {(time.time() - t0) / 60:.0f} min")
    log("all films done")


if __name__ == "__main__":
    main()
