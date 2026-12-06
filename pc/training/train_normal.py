"""Refine Normal's model (TIGER-DnR, music network) on practice pairs made from real film sound.

Practice pair = a music-free film piece (talking + effects) + a music-only film piece laid over it at a random volume.
The model must find the music in the mix; what is left must match the music-free piece. The loss also weighs:
  * the 2-8 kHz detail of what is left (voices must stay crisp, no muffling),
  * pairs with no music at all (nothing may be taken away then: effects and voices stay).
Starts from today's Normal weights and nudges them (small learning rate), so what it does well is kept.

Saves to logs/train-audio/runs/<run>/: last.pt (to resume), best.safetensors (best on films it never trains on),
log.txt. Graphics card: capped at 35 %, waits while less than 1.5 GB is free, pauses while the file
logs/train-audio/PAUSE exists. Nothing is played.
"""
import argparse, glob, json, math, os, random, subprocess, sys, time
import numpy as np, torch
from torch.utils.checkpoint import checkpoint

PC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PC)
from muteharam_pc.tiger import tiger_dnr as td
from muteharam_pc.model import load_network, TARGET_INDEX

ROOT = os.path.join(PC, "logs", "train-audio")
SR = 44100


def _ckpt_forward(self, x):
    """The model's repeated block, with memory-saving checkpoints (same result, less graphics memory)."""
    B, nband, N, T = x.shape
    x = x.permute(0, 2, 1, 3).contiguous()
    mixture = x.clone()
    for i in range(self.iter):
        inp = x if i == 0 else self.concat_block(mixture + x)
        x = checkpoint(self.freq_time_process, inp, B, nband, N, T, use_reentrant=False)
    return x.permute(0, 2, 1, 3).contiguous()


def free_mb():
    try:
        return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=10).stdout.split()[0])
    except Exception:
        return 99999


MIN_FREE_MB = 2500   # step aside while less than this is free (another program shares the card)


def be_polite(log):
    waited = False
    while free_mb() < MIN_FREE_MB or os.path.exists(os.path.join(ROOT, "PAUSE")):
        if not waited:
            log("pausing: graphics card busy or PAUSE file present")
            waited = True
        torch.cuda.empty_cache(); time.sleep(15)
    if waited:
        log("resuming")


class Pieces:
    # which pieces to use, from the numbers the sorter stored (detector music, detector voice, Normal's music dB,
    # what Normal leaves dB): music-free = no music heard and Normal finds none; music-only = music, no voice,
    # and hardly anything but music in it (so sound effects are not taught as music)
    CLEAN = dict(det_max=0.05, normal_music_max_db=-25.0)
    # music-only is judged by Bandit (a second model), not by Normal, so music Normal misses is kept
    MUSIC = dict(det_min=0.3, voice_max=0.1, bandit_speech_max_db=-15.0, bandit_sfx_max_db=-10.0)
    HARD_DB = -8.0   # music where Normal leaves this much or more is "hard": practised half of the time

    def __init__(self, names):
        self.clean, self.music, self.hard = [], [], []
        for n in names:
            for kind in ("clean", "music"):
                a = np.load(os.path.join(ROOT, "pieces", f"{n}-{kind}.npy"), mmap_mode="r")
                st = np.load(os.path.join(ROOT, "pieces", f"{n}-{kind}-stats.npy"))
                if kind == "clean":
                    ok = (st[:, 0] <= self.CLEAN["det_max"]) & (st[:, 2] <= self.CLEAN["normal_music_max_db"])
                    if ok.any():
                        self.clean.append((a, np.flatnonzero(ok)))
                    continue
                bd = np.load(os.path.join(ROOT, "pieces", f"{n}-music-bandit.npy"))
                ok = ((st[:, 0] >= self.MUSIC["det_min"]) & (st[:, 1] <= self.MUSIC["voice_max"])
                      & (bd[:, 0] <= self.MUSIC["bandit_speech_max_db"]) & (bd[:, 1] <= self.MUSIC["bandit_sfx_max_db"]))
                hard = ok & (st[:, 3] > self.HARD_DB)
                if ok.any():
                    self.music.append((a, np.flatnonzero(ok)))
                if hard.any():
                    self.hard.append((a, np.flatnonzero(hard)))
        self.n_clean = sum(len(i) for _, i in self.clean)
        self.n_music = sum(len(i) for _, i in self.music)
        self.n_hard = sum(len(i) for _, i in self.hard)

    @staticmethod
    def _crop(bank, rng, n):
        a, idx = bank[rng.randrange(len(bank))]
        p = a[idx[rng.randrange(len(idx))]]
        s = rng.randrange(0, p.shape[0] - n + 1)
        return p[s:s + n, rng.randrange(2)].astype(np.float32) / 32768

    def pair(self, rng, n, p_nomusic=0.15):
        c = self._crop(self.clean, rng, n)
        if rng.random() < p_nomusic:
            return c, np.zeros_like(c)
        m = self._crop(self.hard if self.hard and rng.random() < 0.5 else self.music, rng, n)
        if rng.random() < 0.3:                       # sometimes two music layers (score + song)
            m = m + self._crop(self.music, rng, n) * rng.uniform(0.3, 1.0)
        rc, rm = np.sqrt((c ** 2).mean() + 1e-9), np.sqrt((m ** 2).mean() + 1e-9)
        snr = rng.uniform(-6, 15)                    # how much louder the talking is than the music (dB)
        m = m * (rc / rm) * 10 ** (-snr / 20)
        g = rng.uniform(0.3, 1.0) / max(1e-3, np.abs(c + m).max())
        return c * g, m * g


def stft_mag(x, n_fft, hop):
    return torch.stft(x, n_fft, hop, window=torch.hann_window(n_fft, device=x.device), return_complex=True).abs()


def losses(rest, clean, est_music, music):
    """rest = mix - est_music (what the listener hears); clean = what they should hear."""
    out = {}
    out["snr"] = -(10 * torch.log10((clean ** 2).sum(-1) + 1e-8) -
                   10 * torch.log10(((rest - clean) ** 2).sum(-1) + 1e-8)).clamp(max=40).mean() / 10
    spec = 0.0
    crisp = 0.0
    for n_fft, hop in ((2048, 512), (1024, 256), (512, 128)):
        A, B = stft_mag(rest, n_fft, hop), stft_mag(clean, n_fft, hop)
        spec = spec + (A - B).abs().mean() / (B.mean() + 1e-6) + (torch.log1p(A * 100) - torch.log1p(B * 100)).abs().mean()
        f = torch.fft.rfftfreq(n_fft, 1 / SR).to(rest.device)
        band = (f >= 2000) & (f < 8000)
        # crispness: punish detail that is lost (rest weaker than clean) more than detail left over
        lost = (torch.log1p(B[:, band] * 100) - torch.log1p(A[:, band] * 100)).clamp(min=0)
        crisp = crisp + lost.mean()
    out["spec"] = spec / 3
    out["crisp"] = crisp / 3
    out["music"] = (est_music - music).abs().mean() / (music.abs().mean() + clean.abs().mean() * 0.1 + 1e-6)
    return out


def total(l):
    return l["snr"] + l["spec"] + 2.0 * l["crisp"] + 0.5 * l["music"]


def make_val(pieces, n_pairs, n, seed=1234):
    rng = random.Random(seed)
    return [pieces.pair(rng, n) for _ in range(n_pairs)]


@torch.no_grad()
def evaluate(net, tg, dev, val):
    net.eval()
    imp, keep, crisp = [], [], []
    for c, m in val:
        mix = torch.from_numpy(c + m).to(dev)[None, None]
        est = net(mix)[:, tg][0].float()
        rest = mix[0, 0] - est
        cc = torch.from_numpy(c).to(dev)
        def sdr(a, b):
            return float(10 * torch.log10((b ** 2).sum() + 1e-8) - 10 * torch.log10(((a - b) ** 2).sum() + 1e-8))
        if np.abs(m).max() > 0:
            imp.append(sdr(rest, cc) - sdr(mix[0, 0], cc))          # how much closer to the music-free sound
        else:
            keep.append(sdr(rest, cc))                               # nothing to remove: how untouched it stays
        crisp.append(float(losses(rest[None], cc[None], est[None], torch.from_numpy(m).to(dev)[None])["crisp"]))
    net.train()
    return float(np.mean(imp)), float(np.mean(keep)) if keep else float("nan"), float(np.mean(crisp))


def load_spots():
    """The 21 'Music here' spots as 63 windows of 10 s (the middle 6 s is judged), like playback cuts them."""
    import soundfile as sf
    W, H = 441000, 264600
    mg = (W - H) // 2
    out = []
    for fp in sorted(glob.glob(os.path.join(PC, "logs", "music-reports", "*-original.flac"))):
        x, _ = sf.read(fp, dtype="float32")
        pad = np.concatenate([np.zeros((mg, 2), np.float32), x, np.zeros((mg, 2), np.float32)])
        out += [pad[b * H:b * H + W] for b in range(len(x) // H)]
    return out, slice(mg, mg + H)


@torch.no_grad()
def judge_spots(net, tg, dev, score, spots, c):
    """-> list of (detector music, detector voice) on what the listener would hear, per window."""
    net.eval()
    res = []
    for w in spots:
        est = net(torch.from_numpy(np.ascontiguousarray(w.T)).to(dev)[:, None, :])[:, tg, :].float().cpu().numpy().T
        res.append(score((w - est)[c]))
    net.train()
    return res


def spot_summary(res, base):
    left = sum(m >= 0.15 for m, _ in res)
    weaker = sum(v < 0.8 * bv for (_, v), (_, bv) in zip(res, base) if bv >= 0.15)
    return left, weaker


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="r1")
    ap.add_argument("--val", nargs="+", default=["ys-s1e8", "m545611"], help="films kept out of training (to judge)")
    ap.add_argument("--updates", type=int, default=4000)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--batch", type=int, default=1, help="practice pairs per step (accum x batch = pairs per update)")
    ap.add_argument("--gpu-share", type=float, default=0.35)
    ap.add_argument("--secs", type=float, default=3.0)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--eval-every", type=int, default=250)
    a = ap.parse_args()

    out = os.path.join(ROOT, "runs", a.run)
    os.makedirs(out, exist_ok=True)
    logf = open(os.path.join(out, "log.txt"), "a", encoding="utf-8")
    def log(*s):
        line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in s)
        print(line, flush=True); logf.write(line + "\n"); logf.flush()

    torch.cuda.set_per_process_memory_fraction(a.gpu_share)
    td.Recurrent.forward = _ckpt_forward
    be_polite(log)
    net, dev, tg = load_network("music")
    net = net.float().train()
    for p in net.parameters():
        p.requires_grad_(True)
    names = sorted(os.path.basename(p)[:-16] for p in glob.glob(os.path.join(ROOT, "pieces", "*-music-stats.npy")))
    train_names = [n for n in names if n not in a.val] or names   # (a quick test with a single film)
    tr, va = Pieces(train_names), Pieces([n for n in names if n in a.val])
    log(f"training films {len(train_names)}: {tr.n_clean} clean / {tr.n_music} music pieces ({tr.n_hard} hard); "
        f"judging films {a.val}: {va.n_clean} clean / {va.n_music} music pieces")
    n = int(a.secs * SR)
    val = make_val(va, 120, int(6 * SR))
    from muteharam_pc import engine
    score_fn = engine._detector(dev)
    spots, sc = load_spots()
    base_json = os.path.join(out, "spots-baseline.json")
    if os.path.exists(base_json):
        spot_base = [tuple(r) for r in json.load(open(base_json))]
    else:
        spot_base = judge_spots(net, tg, dev, score_fn, spots, sc)
        json.dump(spot_base, open(base_json, "w"))
    b_left, _ = spot_summary(spot_base, spot_base)
    log(f"today's Normal on the {len(spots)} reported windows: music still heard in {b_left}")

    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=0.0)
    step, best = 0, -1e9
    last = os.path.join(out, "last.pt")
    if os.path.exists(last):
        st = torch.load(last, map_location="cpu", weights_only=False)
        net.load_state_dict(st["net"]); opt.load_state_dict(st["opt"]); step, best = st["step"], st["best"]
        log(f"resumed at update {step}")
    else:
        imp, keep, crisp = evaluate(net, tg, dev, val)
        log(f"today's Normal on the judging films: music-removal gain {imp:+.2f} dB, untouched-when-no-music "
            f"{keep:.1f} dB, lost crispness {crisp:.3f}")
        json.dump({"imp": imp, "keep": keep, "crisp": crisp}, open(os.path.join(out, "baseline.json"), "w"))
    rng = random.Random(step + 7)
    t0 = time.time()
    while step < a.updates:
        lr = a.lr * min(1.0, (step + 1) / 100) * (0.5 * (1 + math.cos(math.pi * step / a.updates)))
        for g in opt.param_groups:
            g["lr"] = lr
        acc = {}
        for _ in range(a.accum):
            be_polite(log)
            pairs = [tr.pair(rng, n) for _ in range(a.batch)]
            c = np.stack([p[0] for p in pairs]); m = np.stack([p[1] for p in pairs])
            mix = torch.from_numpy(c + m).to(dev)[:, None]
            try:
                est = net(mix)[:, tg]
                l = losses(mix[:, 0] - est, torch.from_numpy(c).to(dev), est, torch.from_numpy(m).to(dev))
                (total(l) / a.accum).backward()
            except (torch.cuda.OutOfMemoryError, RuntimeError) as e:
                if "out of memory" not in str(e):
                    raise
                log("out of graphics memory (card busy?): skipping one pair, stepping aside")
                net.zero_grad(set_to_none=True); acc = {}
                opt.zero_grad(set_to_none=True); torch.cuda.empty_cache(); time.sleep(5)
                continue
            for k, v in l.items():
                acc[k] = acc.get(k, 0) + float(v) / a.accum
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step(); opt.zero_grad(set_to_none=True)
        step += 1
        if step % 25 == 0:
            log(f"update {step}/{a.updates} lr {lr:.1e} " + " ".join(f"{k} {v:.3f}" for k, v in acc.items()) +
                f" | {(time.time()-t0)/25:.1f}s per update")
            t0 = time.time()
        if step % a.eval_every == 0 or step == a.updates:
            imp, keep, crisp = evaluate(net, tg, dev, val)
            s_left, s_weak = spot_summary(judge_spots(net, tg, dev, score_fn, spots, sc), spot_base)
            # the reported spots weigh in: each window with music still heard, or a weaker voice, costs points
            score = imp + 0.5 * min(keep, 30) - 20 * crisp - 0.3 * (s_left - b_left) - 0.5 * s_weak
            log(f"judging films: music-removal gain {imp:+.2f} dB, untouched-when-no-music {keep:.1f} dB, "
                f"lost crispness {crisp:.3f} | reported spots: music heard in {s_left} (was {b_left}), "
                f"voice weaker in {s_weak}  (score {score:.2f}, best {best:.2f})")
            if score > best:
                best = score
                from safetensors.torch import save_file
                save_file({k: v.detach().cpu().contiguous() for k, v in net.state_dict().items()},
                          os.path.join(out, "best.safetensors"))
                log("  saved as best")
            torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "step": step, "best": best}, last)
            torch.cuda.empty_cache()
        elif step % 50 == 0:                                   # a resume point often, in case the card is taken
            torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "step": step, "best": best}, last)
    log("done")


if __name__ == "__main__":
    main()
