"""Sort film sound into practice pieces for training Normal's model (numbers only, nothing is played).

For every film in logs/train-audio/films/*.m4a, each 6 s piece is checked by the music detector and by today's Normal:
  clean/   no music at all (talking and sound effects): the answer the model should give
  music/   music only (no voice, hardly any effects): the layer to mix in and take out again
Pieces are stored as int16 .npy, 44.1 kHz stereo, in logs/train-audio/pieces/<film>-{clean,music}.npy.

Graphics card: capped at 35 % and waits while less than 1.5 GB is free (another app shares it).
"""
import glob, os, subprocess, sys, time
import numpy as np, torch

PC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PC)
from muteharam_pc.model import load_network
from muteharam_pc import engine

SR, PIECE = 44100, 6 * 44100
ROOT = os.path.join(PC, "logs", "train-audio")
OUT = os.path.join(ROOT, "pieces")
CLEAN_MUSIC_MAX = 0.03      # detector: no music heard at all
MUSIC_MIN, MUSIC_VOICE_MAX = 0.6, 0.03
TIGER_MUSIC_MAX_DB = -30.0  # clean: Normal also finds (almost) no music in it
TIGER_OTHER_MAX_DB = -12.0  # music: Normal finds hardly anything else in it


def free_mb():
    try:
        return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=10).stdout.split()[0])
    except Exception:
        return 99999


def wait_for_room():
    while free_mb() < 1500:
        torch.cuda.empty_cache(); time.sleep(10)


def decode(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vn", "-ac", "2", "-ar", str(SR),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).reshape(-1, 2)


def db(a, ref):
    return 10 * np.log10((a ** 2).mean() + 1e-10) - 10 * np.log10((ref ** 2).mean() + 1e-10)


def main():
    if torch.cuda.is_available():
        torch.cuda.set_per_process_memory_fraction(0.35)
    wait_for_room()
    net, dev, tg = load_network("music")
    score = engine._detector(dev)
    os.makedirs(OUT, exist_ok=True)
    for path in sorted(glob.glob(os.path.join(ROOT, "films", "*.m4a"))):
        name = os.path.basename(path)[:-4]
        if (sys.argv[1:] and name not in sys.argv[1:]) or name.endswith(".part") or os.path.exists(os.path.join(OUT, name + "-music-stats.npy")):
            continue
        x16 = decode(path)
        keep = {"clean": [], "music": []}
        stats = {"clean": [], "music": []}
        t0 = time.time()
        for s in range(0, len(x16) - PIECE, PIECE):
            p16 = x16[s:s + PIECE]
            p = p16.astype(np.float32) / 32768
            if np.abs(p).max() < 0.01:          # silence teaches nothing
                continue
            m, v = score(p)
            kind = "clean" if m <= 0.1 else "music" if (m >= 0.3 and v <= 0.15) else None
            if kind is None:
                continue
            wait_for_room()
            with torch.no_grad():
                est = net(torch.from_numpy(np.ascontiguousarray(p.T)).to(dev)[:, None, :])[:, tg, :].float().cpu().numpy().T
            keep[kind].append(p16)
            # detector music, detector voice, Normal's music (dB vs piece), what Normal leaves (dB vs piece), time
            stats[kind].append([float(m), float(v), float(db(est, p)), float(db(p - est, p)), s / SR])
        for kind in ("clean", "music"):
            np.save(os.path.join(OUT, f"{name}-{kind}.npy"),
                    np.stack(keep[kind]) if keep[kind] else np.zeros((0, PIECE, 2), np.int16))
            np.save(os.path.join(OUT, f"{name}-{kind}-stats.npy"), np.array(stats[kind], np.float32).reshape(-1, 5))
        print(f"{name}: {len(x16)/SR/60:.0f} min -> {len(keep['clean'])} maybe-clean, {len(keep['music'])} maybe-music "
              f"pieces ({time.time()-t0:.0f}s)", flush=True)
        if dev.type == "cuda":
            torch.cuda.empty_cache()
    print("all-done")


if __name__ == "__main__":
    main()
