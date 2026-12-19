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
import argparse, glob, hashlib, json, math, os, random, sys, time
import numpy as np, torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import train_normal as TN
from train_normal import td, load_network, ROOT, SR

TGT = os.path.join(ROOT, "targets")


class Moments:
    """Teacher material: film moments x and what should be left y (int16, memory-mapped)."""
    def __init__(self, films, excluded=()):
        self.banks = []
        for f in films:
            p = os.path.join(TGT, f"{f}-x.npy")
            if os.path.exists(p):
                x = np.load(p, mmap_mode="r")
                y = np.load(os.path.join(TGT, f"{f}-y.npy"), mmap_mode="r")
                if excluded:
                    info = np.load(os.path.join(TGT, f"{f}-info.npy"))
                    indices = [i for i, row in enumerate(info)
                               if not any(name == f and float(row[0]) < end and float(row[0]) + 10 > start
                                          for name, start, end in excluded)]
                else:
                    indices = list(range(len(x)))
                if indices:
                    self.banks.append((x, y, indices))
        self.n = sum(len(indices) for _, _, indices in self.banks)

    def pair(self, rng, n):
        x, y, indices = self.banks[rng.randrange(len(self.banks))]
        i = rng.choice(indices); s = rng.randrange(0, x.shape[1] - n + 1); ch = rng.randrange(2)
        xx = x[i, s:s + n, ch].astype(np.float32) / 32768
        yy = y[i, s:s + n, ch].astype(np.float32) / 32768
        g = rng.uniform(0.5, 1.0) / max(1e-3, np.abs(xx).max())       # louder and quieter versions
        return yy * g, (xx - yy) * g                                    # (what should be left, what to take out)


class VoiceMixes:
    """Practice with a known answer: music-free film pieces WITH talking (detector voice >= 0.5), with music-only
    film pieces laid over them at random loudness. What should be left is exactly the talking piece, so any voice the
    model takes away is a plain mistake (Ear Check s1: the student dulled or removed voices, e.g. "I love you")."""
    def __init__(self, pieces, names, voice_min=0.5, enhanced=False, verified_music=(),
                 focus_voice=(), focus_music=()):
        self.p = pieces
        self.enhanced = enhanced
        self.verified_music = verified_music
        self.focus_voice = focus_voice
        self.focus_music = focus_music
        self.voiced = []
        for n in names:
            a = np.load(os.path.join(ROOT, "pieces", f"{n}-clean.npy"), mmap_mode="r")
            st = np.load(os.path.join(ROOT, "pieces", f"{n}-clean-stats.npy"))
            ok = (st[:, 0] <= TN.Pieces.CLEAN["det_max"]) & (st[:, 2] <= TN.Pieces.CLEAN["normal_music_max_db"]) & (st[:, 1] >= voice_min)
            if ok.any():
                self.voiced.append((a, np.flatnonzero(ok)))
        self.n = sum(len(i) for _, i in self.voiced)

    def pair(self, rng, n):
        voice_bank = self.voiced
        if self.focus_voice and rng.random() < 0.25:
            voice_bank = self.focus_voice
        c = TN.Pieces._crop(voice_bank, rng, n)
        if self.enhanced:
            # The source piece was selected for speech. Favor crops with energy,
            # while keeping random crops so quiet words still occur in training.
            for _ in range(3):
                if np.sqrt(np.mean(c ** 2)) > 0.01:
                    break
                c = TN.Pieces._crop(voice_bank, rng, n)
        music_bank = self.p.hard if self.p.hard and rng.random() < 0.5 else self.p.music
        if self.focus_music and rng.random() < 0.5:
            music_bank = self.focus_music
        elif self.enhanced and self.verified_music and rng.random() < 0.3:
            music_bank = self.verified_music
        m = TN.Pieces._crop(music_bank, rng, n)
        if rng.random() < 0.3:                                          # sometimes two music layers (score + song)
            m = m + TN.Pieces._crop(self.p.music, rng, n) * rng.uniform(0.3, 1.0)
        rc, rm = np.sqrt((c ** 2).mean()) + 1e-5, np.sqrt((m ** 2).mean()) + 1e-5
        m = m * (rc / rm) * 10 ** (rng.uniform(-30 if self.enhanced else -12, 6) / 20)            # music from much quieter to louder than the voice
        if self.enhanced and rng.random() < 0.3:
            fade_start = rng.randrange(max(1, n // 2))
            fade_end = min(n, fade_start + rng.randint(max(1, n // 12), max(1, n // 3)))
            envelope = np.ones(n, dtype=np.float32)
            envelope[:fade_start] = 0
            envelope[fade_start:fade_end] = np.linspace(0, 1, fade_end - fade_start, dtype=np.float32)
            m = m * envelope
        g = rng.uniform(0.5, 1.0) / max(1e-3, np.abs(c + m).max())
        return c * g, m * g


def exclude_music_pieces(pieces, excluded):
    rejected = {}
    for item in excluded:
        rejected.setdefault(item["film"], set()).add(int(item["index"]))
    for bank_name in ("music", "hard"):
        filtered = []
        for array, indices in getattr(pieces, bank_name):
            filename = os.path.basename(array.filename)
            film = filename[:-len("-music.npy")]
            allowed = np.array([i for i in indices if int(i) not in rejected.get(film, set())],
                               dtype=np.int64)
            if len(allowed):
                filtered.append((array, allowed))
        setattr(pieces, bank_name, filtered)
    if not pieces.music:
        raise ValueError("No usable music pieces remain after exclusions")


def focused_banks(entries, bank, suffix, training_films, validation_films):
    held_out = {"ys-s1e8", "m545611"}
    available = {}
    for array, indices in bank:
        film = os.path.basename(array.filename)[:-len(suffix)]
        available.setdefault(film, []).append((array, set(int(i) for i in indices)))
    selected, seen = [], set()
    for entry in entries:
        film, index = entry["film"], int(entry["index"])
        if film in held_out or film in validation_films or film not in training_films:
            raise ValueError(f"Feedback may only focus training films: {film}")
        key = (film, index)
        if key in seen:
            continue
        for array, indices in available.get(film, []):
            if index in indices:
                selected.append((array, np.array([index])))
                seen.add(key)
                break
        else:
            raise ValueError(f"Feedback piece is not in the allowed bank: {film} {index}")
    return selected


def overlap_loss(rest, clean, music):
    # Compare waveform error where both components have energy, scaled by the
    # added music. Weight is capped so quiet beds cannot dominate training.
    frame = max(1, SR // 50)
    length = (clean.shape[-1] // frame) * frame
    c = clean[..., :length].reshape(clean.shape[0], -1, frame)
    m = music[..., :length].reshape(music.shape[0], -1, frame)
    e = (rest[..., :length] - clean[..., :length]).reshape(clean.shape[0], -1, frame)
    ce = c.square().mean(-1)
    me = m.square().mean(-1)
    mask = ((ce > ce.amax(dim=-1, keepdim=True) * 0.02) &
            (me > me.amax(dim=-1, keepdim=True) * 0.02)).float()
    relative = e.square().mean(-1) / (me + ce * 0.01 + 1e-7)
    return (10 * torch.tanh(relative / 10) * mask).sum() / mask.sum().clamp(min=1)


def silence_loss(rest, mix):
    ratio = rest.square().mean() / (mix.square().mean() + 1e-8)
    return ratio / (1 + ratio)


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
    ap.add_argument("--s3-recipe", action="store_true", help="use the new practice recipe")
    ap.add_argument("--focus-feedback", help="labels from label_earcheck.py for focused practice")
    ap.add_argument("--verified-music", help="JSON list of {film, index} music pieces checked by a listener")
    ap.add_argument("--excluded-music", help="JSON list of music pieces containing unwanted sounds")
    ap.add_argument("--exclude-targets", help="JSON list of {film, start, end} known bad teacher targets")
    a = ap.parse_args()
    verified = []
    excluded = []
    excluded_music = []
    focus_data = None
    if a.focus_feedback:
        if not a.s3_recipe:
            ap.error("--focus-feedback requires --s3-recipe")
        if not {"ys-s1e8", "m545611"}.issubset(set(a.val)):
            ap.error("Feedback training must keep both decision titles held out")
        with open(a.focus_feedback, encoding="utf-8") as handle:
            focus_data = json.load(handle)
        if focus_data.get("schema") != 1:
            ap.error("Unsupported feedback label format")
    if a.s3_recipe:
        if a.no_ckpt:
            ap.error("--s3-recipe needs memory-saving checkpoints")
        if not a.init:
            ap.error("--s3-recipe requires --init with the s2 weights")
        if not a.verified_music:
            ap.error("--s3-recipe requires --verified-music with listener-confirmed music-only pieces")
        if not a.excluded_music:
            ap.error("--s3-recipe requires --excluded-music with the listener's rejected and uncertain pieces")
        with open(a.verified_music, encoding="utf-8") as f:
            verified = json.load(f)
        if not verified:
            ap.error("the verified music list is empty")
        if a.excluded_music:
            with open(a.excluded_music, encoding="utf-8") as f:
                excluded_music = json.load(f)
        if a.exclude_targets:
            with open(a.exclude_targets, encoding="utf-8") as f:
                excluded = [(r["film"], float(r["start"]), float(r["end"])) for r in json.load(f)]

    out = os.path.join(ROOT, "runs", a.run)
    if a.s3_recipe and os.path.isdir(out):
        previous = os.path.join(out, "last.pt")
        if not os.path.isfile(previous):
            ap.error("the run folder already exists without a checkpoint; choose a new run name")
        header = torch.load(previous, map_location="cpu", weights_only=False)
        if header.get("recipe") != "s3":
            ap.error("the run folder belongs to another recipe; choose a new run name")
        del header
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
    trm, vam = Moments(tr_f, excluded), Moments([f for f in films if f in a.val])
    verified_bank = []
    if a.s3_recipe:
        for item in verified:
            film, index = item["film"], int(item["index"])
            if film not in tr_f:
                raise ValueError(f"verified music must come from a training film: {film}")
            if any(row["film"] == film and int(row["index"]) == index for row in excluded_music):
                raise ValueError(f"music piece is both confirmed and excluded: {film} {index}")
            bank = np.load(os.path.join(ROOT, "pieces", f"{film}-music.npy"), mmap_mode="r")
            if not 0 <= index < len(bank):
                raise ValueError(f"invalid music piece index: {film} {index}")
            verified_bank.append((bank, np.array([index])))
    names = sorted(os.path.basename(p)[:-16] for p in glob.glob(os.path.join(ROOT, "pieces", "*-music-stats.npy")))
    trc = TN.Pieces([n for n in names if n not in a.val])
    vac = TN.Pieces([n for n in names if n in a.val])
    if a.s3_recipe and excluded_music:
        exclude_music_pieces(trc, excluded_music)
    log(f"training: {trm.n} film moments from {len(tr_f)} films + {trc.n_clean} music-free pieces; "
        f"judging: {vam.n} moments, {vac.n_clean} music-free pieces")
    n = int(a.secs * SR)
    vr = random.Random(99)
    val_m = [vam.pair(vr, int(6 * SR)) for _ in range(100)]
    val_c = [(TN.Pieces._crop(vac.clean, vr, int(6 * SR)), None) for _ in range(60)]
    trv, vav = VoiceMixes(trc, [n for n in names if n not in a.val], enhanced=a.s3_recipe, verified_music=verified_bank), VoiceMixes(vac, [n for n in names if n in a.val], enhanced=a.s3_recipe)
    focused_music = []
    if focus_data is not None:
        trv.focus_voice = focused_banks(focus_data.get("focus_voice", []), trv.voiced, "-clean.npy", tr_f, a.val)
        focused_music = focused_banks(focus_data.get("focus_music", []), verified_bank, "-music.npy", tr_f, a.val)
        trv.focus_music = focused_music
        log(f"feedback focus: {len(trv.focus_voice)} voice pieces, {len(focused_music)} confirmed music pieces")
    val_v = [vav.pair(vr, int(6 * SR)) for _ in range(60)] if (a.p_voice > 0 or a.s3_recipe) else []
    if a.p_voice > 0 or a.s3_recipe:
        log(f"voice practice: {trv.n} talking pieces, {trc.n_music} music pieces; judging: {vav.n} talking pieces")

    signature_data = {"verified": verified, "excluded_music": excluded_music, "excluded_targets": excluded,
                      "val": a.val, "seconds": a.secs, "accum": a.accum,
                      "updates": a.updates, "learning_rate": a.lr, "voice_weight": a.voice_w}
    if focus_data is not None:
        signature_data["focus_feedback"] = focus_data
    data_signature = hashlib.sha256(json.dumps(signature_data, sort_keys=True).encode()).hexdigest()
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=0.0)
    step, best = 0, -1e9
    last = os.path.join(out, "last.pt")
    if os.path.exists(last):
        st = torch.load(last, map_location="cpu", weights_only=False)
        expected_recipe = "s3" if a.s3_recipe else "legacy"
        if st.get("recipe", "legacy") != expected_recipe:
            raise ValueError("The existing checkpoint uses a different recipe; choose a new run name.")
        if a.s3_recipe and st.get("data_signature") != data_signature:
            raise ValueError("Practice selections changed since this run was saved; choose a new run name.")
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
        update_failed = False
        for _ in range(a.accum):
            TN.be_polite(log)
            u = rng.random(); voice = False; music_only = False
            if a.s3_recipe:
                if u < 0.60:
                    c, m = trv.pair(rng, n); voice = True
                elif u < 0.75:
                    c = TN.Pieces._crop(trc.clean, rng, n)
                    c = c * rng.uniform(0.3, 1.0) / max(1e-3, np.abs(c).max())
                    m = np.zeros_like(c)
                elif u < 0.80:
                    music_bank = verified_bank
                    if focused_music and rng.random() < 0.5:
                        music_bank = focused_music
                    m = TN.Pieces._crop(music_bank, rng, n)
                    m = m * rng.uniform(0.3, 1.0) / max(1e-3, np.abs(m).max())
                    c = np.zeros_like(m); music_only = True
                else:
                    c, m = trm.pair(rng, n)
            elif u < a.p_voice:
                c, m = trv.pair(rng, n); voice = True
            elif u < a.p_voice + a.p_clean:
                c = TN.Pieces._crop(trc.clean, rng, n); c = c * rng.uniform(0.3, 1.0) / max(1e-3, np.abs(c).max())
                m = np.zeros_like(c)
            else:
                c, m = trm.pair(rng, n)
            mix = torch.from_numpy(c + m).to(dev)[None, None]
            try:
                est = net(mix)[:, tg]
                clean = torch.from_numpy(c).to(dev)[None]
                music = torch.from_numpy(m).to(dev)[None]
                if music_only:
                    l = {"silence": silence_loss(mix[:, 0] - est, mix[:, 0])}
                    tot = l["silence"]
                else:
                    l = TN.losses(mix[:, 0] - est, clean, est, music)
                    tot = TN.total(l)
                    if voice and a.s3_recipe:
                        l["overlap"] = overlap_loss(mix[:, 0] - est, clean, music)
                        tot = tot + l["overlap"]
                    if voice and a.voice_w > 0:
                        l["vlost"] = voice_lost(mix[:, 0] - est, clean)
                        tot = tot + a.voice_w * l["vlost"]
                (tot / a.accum).backward()
            except (torch.cuda.OutOfMemoryError, RuntimeError) as e:
                if "out of memory" not in str(e):
                    raise
                log("out of graphics memory (card busy?): skipping one pair, stepping aside")
                net.zero_grad(set_to_none=True); torch.cuda.empty_cache(); time.sleep(5)
                update_failed = True
                break
            for k, v in l.items():
                acc[k] = acc.get(k, 0) + float(v) / a.accum
        if update_failed:
            continue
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
            save_file({k: v.detach().cpu().contiguous() for k, v in net.state_dict().items()},
                      os.path.join(out, f"step{step}.safetensors"))
            if score > best:
                best = score
                save_file({k: v.detach().cpu().contiguous() for k, v in net.state_dict().items()},
                          os.path.join(out, "best.safetensors"))
                log("  saved as best")
            torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "step": step, "best": best,
                        "recipe": "s3" if a.s3_recipe else "legacy", "data_signature": data_signature}, last)
            torch.cuda.empty_cache()
        elif step % 50 == 0:
            torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "step": step, "best": best,
                        "recipe": "s3" if a.s3_recipe else "legacy", "data_signature": data_signature}, last)
    log("done")


if __name__ == "__main__":
    main()

