"""Train ONE model at Normal's size and speed (TIGER-DnR music network) to do what the listener-picked blend of the
teachers does (Ear Check rounds 2 and 3: "strict_voicesafe").

Practice material (from build_targets.py):
  * real film moments with music  -> what should be left = the teachers' blend
  * music-free film pieces        -> what should be left = the piece itself (nothing may be taken away)
Starts from today's Normal weights. Saves to logs/train-audio/runs/<run>/: last.pt (resume), best.safetensors,
log.txt. The best version is picked by how close it gets to the blend on films it never trains on, without
taking anything from music-free sound; the listener's ears then judge it in Ear Check.
Graphics card: capped, steps aside while less than 2.5 GB is free or logs/train-audio/PAUSE exists.
"""
import argparse, glob, math, os, random, sys, time
import numpy as np, torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import train_normal as TN
from train_normal import td, load_network, ROOT, SR

TGT = os.path.join(ROOT, "targets")


class Moments:
    """Teacher material: film moments x and what should be left y (int16, memory-mapped)."""
    def __init__(self, films):
        self.banks = []
        for f in films:
            p = os.path.join(TGT, f"{f}-x.npy")
            if os.path.exists(p):
                self.banks.append((np.load(p, mmap_mode="r"), np.load(os.path.join(TGT, f"{f}-y.npy"), mmap_mode="r")))
        self.n = sum(len(x) for x, _ in self.banks)

    def pair(self, rng, n):
        x, y = self.banks[rng.randrange(len(self.banks))]
        i = rng.randrange(len(x)); s = rng.randrange(0, x.shape[1] - n + 1); ch = rng.randrange(2)
        xx = x[i, s:s + n, ch].astype(np.float32) / 32768
        yy = y[i, s:s + n, ch].astype(np.float32) / 32768
        g = rng.uniform(0.5, 1.0) / max(1e-3, np.abs(xx).max())       # louder and quieter versions
        return yy * g, (xx - yy) * g                                    # (what should be left, what to take out)


class VoiceMixes:
    """Practice with a known answer: music-free film pieces WITH talking (detector voice >= 0.5), with music-only
    film pieces laid over them at random loudness. What should be left is exactly the talking piece, so any voice the
    model takes away is a plain mistake (Ear Check s1: the student dulled or removed voices, e.g. "I love you")."""
    def __init__(self, pieces, names, voice_min=0.5):
        self.p = pieces
        self.voiced = []
        for n in names:
            a = np.load(os.path.join(ROOT, "pieces", f"{n}-clean.npy"), mmap_mode="r")
            st = np.load(os.path.join(ROOT, "pieces", f"{n}-clean-stats.npy"))
            ok = (st[:, 0] <= TN.Pieces.CLEAN["det_max"]) & (st[:, 2] <= TN.Pieces.CLEAN["normal_music_max_db"]) & (st[:, 1] >= voice_min)
            if ok.any():
                self.voiced.append((a, np.flatnonzero(ok)))
        self.n = sum(len(i) for _, i in self.voiced)

    def pair(self, rng, n):
        c = TN.Pieces._crop(self.voiced, rng, n)
        m = TN.Pieces._crop(self.p.hard if self.p.hard and rng.random() < 0.5 else self.p.music, rng, n)
        if rng.random() < 0.3:                                          # sometimes two music layers (score + song)
            m = m + TN.Pieces._crop(self.p.music, rng, n) * rng.uniform(0.3, 1.0)
        rc, rm = np.sqrt((c ** 2).mean()) + 1e-5, np.sqrt((m ** 2).mean()) + 1e-5
        m = m * (rc / rm) * 10 ** (rng.uniform(-12, 6) / 20)            # music from much quieter to louder than the voice
        g = rng.uniform(0.5, 1.0) / max(1e-3, np.abs(c + m).max())
        return c * g, m * g


def voice_lost(rest, clean):
    """How much of what should be left (talking) is missing, over the whole range voices use (100 Hz - 8 kHz).
    Only what is MISSING counts, not what is left over."""
    lost = 0.0
    for n_fft, hop in ((2048, 512), (1024, 256)):
        A, B = TN.stft_mag(rest, n_fft, hop), TN.stft_mag(clean, n_fft, hop)
        f = torch.fft.rfftfreq(n_fft, 1 / SR).to(rest.device)
        band = (f >= 100) & (f < 8000)
        lost = lost + (torch.log1p(B[:, band] * 100) - torch.log1p(A[:, band] * 100)).clamp(min=0).mean()
    return lost / 2


def sdr(a, b):
    return float(10 * torch.log10((b ** 2).sum() + 1e-8) - 10 * torch.log10(((a - b) ** 2).sum() + 1e-8))


@torch.no_grad()
def evaluate(net, tg, dev, val_m, val_c, val_v=()):
    """-> (closeness to the blend on held-out film moments, dB; untouched-when-no-music, dB; lost crispness;
    voices kept under music, dB (how close to the talking alone); voice lost)."""
    net.eval()
    close, keep, crisp = [], [], []
    for c, m in val_m:
        mix = torch.from_numpy(c + m).to(dev)[None, None]
        est = net(mix)[:, tg][0].float(); rest = mix[0, 0] - est; cc = torch.from_numpy(c).to(dev)
        if (cc ** 2).mean() > 1e-7:
            close.append(sdr(rest, cc))
        else:                                                           # blend says: all music, nothing left
            close.append(min(40.0, float(-10 * torch.log10((rest ** 2).mean() / ((mix[0, 0] ** 2).mean() + 1e-9) + 1e-9))))
        crisp.append(float(TN.losses(rest[None], cc[None], est[None], torch.from_numpy(m).to(dev)[None])["crisp"]))
    for c, _ in val_c:
        mix = torch.from_numpy(c).to(dev)[None, None]
        est = net(mix)[:, tg][0].float()
        keep.append(sdr(mix[0, 0] - est, mix[0, 0]))
    vk, vl = [], []
    for c, m in val_v:
        mix = torch.from_numpy(c + m).to(dev)[None, None]
        est = net(mix)[:, tg][0].float(); rest = mix[0, 0] - est; cc = torch.from_numpy(c).to(dev)
        vk.append(sdr(rest, cc)); vl.append(float(voice_lost(rest[None], cc[None])))
    net.train()
    return (float(np.mean(close)), float(np.mean(keep)), float(np.mean(crisp)),
            float(np.mean(vk)) if vk else 0.0, float(np.mean(vl)) if vl else 0.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="s1")
    ap.add_argument("--val", nargs="+", default=["ys-s1e8", "m545611"])
    ap.add_argument("--updates", type=int, default=3000)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--gpu-share", type=float, default=0.35)
    ap.add_argument("--secs", type=float, default=3.0)
    ap.add_argument("--lr", type=float, default=4e-5)
    ap.add_argument("--p-clean", type=float, default=0.25, help="share of music-free practice")
    ap.add_argument("--eval-every", type=int, default=250)
    ap.add_argument("--no-ckpt", action="store_true", help="keep in-between results (faster, needs much more graphics memory)")
    ap.add_argument("--init", default=None, help="start from these weights (a .safetensors) instead of today's Normal")
    ap.add_argument("--p-voice", type=float, default=0.0, help="share of voice practice (talking + music, known answer)")
    ap.add_argument("--voice-w", type=float, default=0.0, help="extra weight on voice that goes missing")
    a = ap.parse_args()

    out = os.path.join(ROOT, "runs", a.run)
    os.makedirs(out, exist_ok=True)
    logf = open(os.path.join(out, "log.txt"), "a", encoding="utf-8")
    def log(*s):
        line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in s)
        print(line, flush=True); logf.write(line + "\n"); logf.flush()

    torch.cuda.set_per_process_memory_fraction(a.gpu_share)
    if not a.no_ckpt:                                                   # memory saving: recompute instead of keep
        td.Recurrent.forward = TN._ckpt_forward
    TN.be_polite(log)
    net, dev, tg = load_network("music")
    if a.init:
        from safetensors.torch import load_file
        net.load_state_dict(load_file(a.init))
    net = net.float().train()
    for p in net.parameters():
        p.requires_grad_(True)

    films = sorted(os.path.basename(p)[:-6] for p in glob.glob(os.path.join(TGT, "*-x.npy")))
    tr_f = [f for f in films if f not in a.val]
    trm, vam = Moments(tr_f), Moments([f for f in films if f in a.val])
    names = sorted(os.path.basename(p)[:-16] for p in glob.glob(os.path.join(ROOT, "pieces", "*-music-stats.npy")))
    trc = TN.Pieces([n for n in names if n not in a.val])
    vac = TN.Pieces([n for n in names if n in a.val])
    log(f"training: {trm.n} film moments from {len(tr_f)} films + {trc.n_clean} music-free pieces; "
        f"judging: {vam.n} moments, {vac.n_clean} music-free pieces")
    n = int(a.secs * SR)
    vr = random.Random(99)
    val_m = [vam.pair(vr, int(6 * SR)) for _ in range(100)]
    val_c = [(TN.Pieces._crop(vac.clean, vr, int(6 * SR)), None) for _ in range(60)]
    trv, vav = VoiceMixes(trc, [n for n in names if n not in a.val]), VoiceMixes(vac, [n for n in names if n in a.val])
    val_v = [vav.pair(vr, int(6 * SR)) for _ in range(60)] if a.p_voice > 0 else []
    if a.p_voice > 0:
        log(f"voice practice: {trv.n} talking pieces, {trc.n_music} music pieces; judging: {vav.n} talking pieces")

    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=0.0)
    step, best = 0, -1e9
    last = os.path.join(out, "last.pt")
    if os.path.exists(last):
        st = torch.load(last, map_location="cpu", weights_only=False)
        net.load_state_dict(st["net"]); opt.load_state_dict(st["opt"]); step, best = st["step"], st["best"]
        log(f"resumed at update {step}")
    else:
        close, keep, crisp, vk, vl = evaluate(net, tg, dev, val_m, val_c, val_v)
        log(f"{'starting weights' if a.init else 'today' + chr(39) + 's Normal'}: closeness to the blend {close:.2f} dB, "
            f"untouched-when-no-music {keep:.1f} dB, lost crispness {crisp:.3f}, voices kept {vk:.2f} dB, voice lost {vl:.3f}")
    rng = random.Random(step + 11)
    t0 = time.time()
    while step < a.updates:
        lr = a.lr * min(1.0, (step + 1) / 100) * (0.5 * (1 + math.cos(math.pi * step / a.updates)))
        for g in opt.param_groups:
            g["lr"] = lr
        acc = {}
        for _ in range(a.accum):
            TN.be_polite(log)
            u = rng.random(); voice = False
            if u < a.p_voice:
                c, m = trv.pair(rng, n); voice = True
            elif u < a.p_voice + a.p_clean:
                c = TN.Pieces._crop(trc.clean, rng, n); c = c * rng.uniform(0.3, 1.0) / max(1e-3, np.abs(c).max())
                m = np.zeros_like(c)
            else:
                c, m = trm.pair(rng, n)
            mix = torch.from_numpy(c + m).to(dev)[None, None]
            try:
                est = net(mix)[:, tg]
                l = TN.losses(mix[:, 0] - est, torch.from_numpy(c).to(dev)[None], est, torch.from_numpy(m).to(dev)[None])
                tot = TN.total(l)
                if voice and a.voice_w > 0:
                    l["vlost"] = voice_lost(mix[:, 0] - est, torch.from_numpy(c).to(dev)[None])
                    tot = tot + a.voice_w * l["vlost"]
                (tot / a.accum).backward()
            except (torch.cuda.OutOfMemoryError, RuntimeError) as e:
                if "out of memory" not in str(e):
                    raise
                log("out of graphics memory (card busy?): skipping one pair, stepping aside")
                net.zero_grad(set_to_none=True); torch.cuda.empty_cache(); time.sleep(5)
                continue
            for k, v in l.items():
                acc[k] = acc.get(k, 0) + float(v) / a.accum
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step(); opt.zero_grad(set_to_none=True)
        step += 1
        if step % 25 == 0:
            log(f"update {step}/{a.updates} lr {lr:.1e} " + " ".join(f"{k} {v:.3f}" for k, v in acc.items()) +
                f" | {(time.time() - t0) / 25:.1f}s per update")
            t0 = time.time()
        if step % a.eval_every == 0 or step == a.updates:
            close, keep, crisp, vk, vl = evaluate(net, tg, dev, val_m, val_c, val_v)
            score = close + 0.5 * min(keep, 30) - 20 * crisp + (vk - 20 * vl if val_v else 0.0)
            log(f"judging films: closeness to the blend {close:.2f} dB, untouched-when-no-music {keep:.1f} dB, "
                f"lost crispness {crisp:.3f}, voices kept {vk:.2f} dB, voice lost {vl:.3f}  (score {score:.2f}, best {best:.2f})")
            from safetensors.torch import save_file
            # every judged version is kept (small), so the listener can compare e.g. the crispest and the strongest
            save_file({k: v.detach().cpu().contiguous() for k, v in net.state_dict().items()},
                      os.path.join(out, f"step{step}.safetensors"))
            if score > best:
                best = score
                save_file({k: v.detach().cpu().contiguous() for k, v in net.state_dict().items()},
                          os.path.join(out, "best.safetensors"))
                log("  saved as best")
            torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "step": step, "best": best}, last)
            torch.cuda.empty_cache()
        elif step % 50 == 0:
            torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "step": step, "best": best}, last)
    log("done")


if __name__ == "__main__":
    main()
