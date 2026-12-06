"""The teachers for the combined model: Normal (TIGER), Bandit v2, Kim's Mel-Band RoFormer and SAM Audio.

run_teachers(clips) runs every teacher over a list of clips ([n, 2] float32 at 44.1 kHz), ONE teacher at a time
(so only one model sits on the graphics card), and returns {teacher part: [outputs]}:
  normal_rest   what Normal keeps (cleaned exactly like playback)
  b_speech, b_sfx, b_music   Bandit's three parts
  r_voice       the RoFormer's voice
  s_rest        what SAM keeps when asked to take out "music"
blend(x, parts, recipe) mixes them into one answer per moment and frequency (see RECIPES).
Graphics card: capped, and every step waits while less than MIN_FREE_MB is free (another program shares the card).
"""
import os, struct, subprocess, sys, time
import numpy as np, torch

PC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PC)
TEACH = os.path.join(PC, "logs", "train-audio", "teachers")
SR = 44100
W, H = 441000, 264600
MG = (W - H) // 2
MIN_FREE_MB = 2500


def free_mb():
    try:
        return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=10).stdout.split()[0])
    except Exception:
        return 99999


def polite(need=MIN_FREE_MB):
    while free_mb() < need or os.path.exists(os.path.join(PC, "logs", "train-audio", "PAUSE")):
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        time.sleep(10)


@torch.no_grad()
def normal_clean(net, tg, dev, x):
    """Like playback: 10 s windows every 6 s, the middle 6 s of each kept."""
    n = len(x)
    xx = np.concatenate([x, np.zeros((-n % H, 2), np.float32)])
    pad = np.concatenate([np.zeros((MG, 2), np.float32), xx, np.zeros((MG, 2), np.float32)])
    out = []
    for b in range(len(xx) // H):
        polite()
        w = pad[b * H:b * H + W]
        est = net(torch.from_numpy(np.ascontiguousarray(w.T)).to(dev)[:, None, :])[:, tg, :].float().cpu().numpy().T
        out.append((w - est)[MG:MG + H])
    return np.concatenate(out)[:n]


def _roformer(dev):
    import yaml
    sys.path.insert(0, os.path.join(TEACH, "roformer"))
    from mbr_code.mel_band_roformer import MelBandRoformer
    cfg = yaml.load(open(os.path.join(TEACH, "roformer", "config.yaml")), Loader=yaml.FullLoader)
    mc = dict(cfg["model"]); mc["flash_attn"] = True       # memory-saving attention (same result)
    rof = MelBandRoformer(**mc)
    sd = torch.load(os.path.join(TEACH, "roformer", "model.ckpt"), map_location="cpu", weights_only=True)
    rof.load_state_dict(sd.get("state_dict", sd), strict=True)
    return rof.eval().to(dev)


def _rof(rof, dev, w):
    with torch.autocast("cuda", dtype=torch.float16, enabled=dev == "cuda"):
        return rof(torch.from_numpy(np.ascontiguousarray(w.T))[None].to(dev))[0].float().cpu().numpy().T


@torch.no_grad()
def _roformer_run(rof, dev, x, chunk=8 * SR, hop=4 * SR):
    """Overlapping 8 s pieces, cross-faded (the model's own training length)."""
    n = len(x)
    if n <= chunk:
        polite()
        return _rof(rof, dev, x)[:n]
    out = np.zeros_like(x); wsum = np.zeros((n, 1), np.float32)
    win = np.hanning(chunk).astype(np.float32)[:, None] + 1e-3
    starts = list(range(0, n - chunk, hop)) + [n - chunk]
    for s in starts:
        polite()
        y = _rof(rof, dev, x[s:s + chunk])
        out[s:s + chunk] += y * win; wsum[s:s + chunk] += win
    return out / wsum


def _sam_python():
    with open(os.path.join(TEACH, "sam", "python.txt"), encoding="utf-8") as f:
        return f.read().strip()


def run_teachers(clips, log=print, which=("normal", "bandit", "roformer", "sam")):
    parts = {}
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if torch.cuda.is_available():
        torch.cuda.set_per_process_memory_fraction(0.35)

    if "normal" in which:
        from muteharam_pc.model import load_network
        net, dev, tg = load_network("music")
        parts["normal_rest"] = [normal_clean(net, tg, dev, x) for x in clips]
        del net; torch.cuda.empty_cache(); log("  Normal done")

    if "bandit" in which:
        from muteharam_pc import bandit_model
        bm, bdev = bandit_model.load_bandit()
        for k in ("b_speech", "b_sfx", "b_music"):
            parts[k] = []
        for x in clips:
            out = {k: [] for k in ("speech", "sfx", "music")}
            for s in range(0, len(x), 10 * SR):                    # 10 s at a time keeps the memory small
                polite()
                r = bandit_model.separate(bm, bdev, x[s:s + 10 * SR], stems=("speech", "sfx", "music"))
                for k in out:
                    out[k].append(r[k])
            for k in out:
                parts["b_" + k].append(np.concatenate(out[k])[:len(x)])
        bandit_model._CACHE.clear(); del bm; torch.cuda.empty_cache(); log("  Bandit done")

    if "roformer" in which:
        rof = _roformer(dev)
        parts["r_voice"] = [_roformer_run(rof, dev, x) for x in clips]
        del rof; torch.cuda.empty_cache(); log("  RoFormer done")

    if "sam" in which:
        torch.cuda.empty_cache()

        def start_sam():
            polite(6000)                                       # SAM is the big one: start only with plenty of room
            q = subprocess.Popen([_sam_python(), "-I", os.path.join(os.path.dirname(__file__), "sam_worker.py")],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=open(os.path.join(PC, "logs", "train-audio", "sam-errors.txt"), "ab"),
                                 env=dict(os.environ, PYTHONIOENCODING="utf-8", HF_HUB_OFFLINE="1"))  # weights are on the PC: no internet check
            assert q.stdout.readline().strip() == b"READY", "SAM did not start"
            return q
        p = start_sam()
        parts["s_rest"] = []
        for x in clips:
            ys = []
            for s in range(0, len(x), 10 * SR):
                # SAM's own memory counts as "used", so waiting for free room while it is loaded would wait forever:
                # when the card is really squeezed, SAM is shut down (its room given back) and started again later
                if free_mb() < 500 or os.path.exists(os.path.join(PC, "logs", "train-audio", "PAUSE")):
                    p.stdin.close(); p.wait(timeout=60); log("  SAM stepped aside for another program")
                    p = start_sam()
                c = np.ascontiguousarray(x[s:s + 10 * SR], dtype=np.float32)
                p.stdin.write(struct.pack("<I", len(c)) + c.tobytes()); p.stdin.flush()
                raw = b""
                while len(raw) < c.nbytes:
                    raw += p.stdout.read(c.nbytes - len(raw))
                ys.append(np.frombuffer(raw, np.float32).reshape(-1, 2))
            parts["s_rest"].append(np.concatenate(ys)[:len(x)])
        p.stdin.close(); p.wait(timeout=60); log("  SAM done")
    return parts


# ---- blending: per moment and frequency, on the sizes (magnitudes) of the short-time spectrum --------------------
NFFT, HOP = 2048, 512


def _stft(y):
    return torch.stft(torch.from_numpy(np.ascontiguousarray(y.T)), NFFT, HOP, window=torch.hann_window(NFFT),
                      return_complex=True)


def _istft(Z, n):
    return torch.istft(Z, NFFT, HOP, window=torch.hann_window(NFFT), length=n).numpy().T.astype(np.float32)


RECIPES = {
    # what most teachers agree is NOT music is kept (the middle of Normal, Bandit and SAM)
    "median": "middle answer of Normal, Bandit and SAM",
    # music taken out wherever ANY teacher hears it, but voices kept where both voice models agree there is a voice
    "strict_voicesafe": "smallest answer of Normal, Bandit and SAM, voices protected",
    # the middle answer, with voices protected as above
    "median_voicesafe": "middle answer of Normal, Bandit and SAM, voices protected",
    # round 3 (round 2 by ear: the strict one removed the most music but muffled talking Bandit barely heard)
    # voice = halfway (geometric middle) between the two voice models, instead of the smaller one
    "strict_voicemid": "smallest answer of Normal, Bandit and SAM, voices protected by the middle of both voice models",
    # voice = the RoFormer's voice, but only at moments (spectrum frames) where Bandit also hears some talking;
    # elsewhere the smaller of the two (so singing in pure-music stretches is not let back in)
    "strict_voicegate": "smallest answer of Normal, Bandit and SAM, voices protected by the RoFormer where Bandit hears talking",
    # voice = the RoFormer's voice alone (it hears quiet talking, but may also keep singing)
    "strict_voiceR": "smallest answer of Normal, Bandit and SAM, voices protected by the RoFormer alone",
}


GATE_DB = -55.0      # Bandit's talking in a frame above this (dB, full scale) counts as "some talking"


def _gated(R, Bs):
    """R where Bandit hears talking in that frame (per channel), else the smaller of R and Bs."""
    e = (Bs ** 2).sum(dim=-2, keepdim=True) / (NFFT / 2) ** 2          # frame energy, about full-scale relative
    talk = 10 * torch.log10(e + 1e-12) > GATE_DB
    return torch.where(talk, R, torch.minimum(R, Bs))


def blend(x, p, recipe):
    """x: original [n, 2]; p: this clip's teacher parts (one array each). Returns what is kept [n, 2]."""
    n = len(x)
    X = _stft(x); ax = X.abs() + 1e-8
    N = _stft(p["normal_rest"]).abs()
    B = _stft(p["b_speech"] + p["b_sfx"]).abs()
    S = _stft(p["s_rest"]).abs()
    rest = torch.stack([N, B, S])
    if recipe.startswith("median"):
        keep = rest.median(dim=0).values
    else:
        keep = rest.min(dim=0).values
    R, Bs = _stft(p["r_voice"]).abs(), _stft(p["b_speech"]).abs()
    voice = {"voicesafe": lambda: torch.minimum(R, Bs), "voicemid": lambda: torch.sqrt(R * Bs),
             "voiceR": lambda: R, "voicegate": lambda: _gated(R, Bs)}.get(recipe.split("_")[-1])
    if voice:
        keep = torch.maximum(keep, voice())
    mask = (keep / ax).clamp(0, 1)
    return _istft(X * mask, n)
