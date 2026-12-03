"""Second opinion on the music-only candidates: how much of each piece Bandit v2 calls speech or effects (dB vs the piece).
Saved next to the pieces as <film>-music-bandit.npy, so music that Normal misses is not thrown out for being "not music"."""
import glob, os, subprocess, sys, time
import numpy as np, torch
PC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PC)
from muteharam_pc import bandit_model

ROOT = os.path.join(PC, "logs", "train-audio", "pieces")


def free_mb():
    try:
        return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=10).stdout.split()[0])
    except Exception:
        return 99999


torch.cuda.set_per_process_memory_fraction(0.3)
model, dev = bandit_model.load_bandit()
for path in sorted(glob.glob(os.path.join(ROOT, "*-music.npy"))):
    out = path.replace("-music.npy", "-music-bandit.npy")
    if os.path.exists(out):
        continue
    a = np.load(path, mmap_mode="r")
    res, t0 = [], time.time()
    for p16 in a:
        while free_mb() < 1500:
            torch.cuda.empty_cache(); time.sleep(10)
        p = p16.astype(np.float32) / 32768
        st = bandit_model.separate(model, dev, p, stems=("speech", "sfx", "music"))
        e = (p ** 2).mean() + 1e-10
        res.append([10 * np.log10((st[k] ** 2).mean() / e + 1e-10) for k in ("speech", "sfx", "music")])
    np.save(out, np.array(res, np.float32).reshape(-1, 3))
    print(os.path.basename(path), len(a), f"{time.time()-t0:.0f}s", flush=True)
print("all-done")
