"""Limited overnight trial on reviewed expanded lessons with resource checks."""
from collections import defaultdict
from pathlib import Path
import hashlib
import json
import math
import os
import random
import time

# Check available resources before loading the training libraries.
if __name__ == "__main__":
    from overnight_audio_resources import wait_for_room
    wait_for_room()

import numpy as np
import torch
from filelock import FileLock
from safetensors.torch import load_file, save_file

from train_student import TN, overlap_loss
from overnight_audio_resources import wait_for_room as wait_for_card, configure

ROOT = Path(TN.ROOT)
PACK = ROOT / "hybrid-pilot/lessons-v2"
OUT = ROOT / "runs/hybrid-balanced-night-01"
INITIAL = ROOT / "runs/s2/best.safetensors"
BASE_HASH = "4f755b3caba1a4ca74ab31384dca4c3b79794f90fd3e9ddd95f427980e539a7d"
ISOLATED, UPDATES = 50, 250
SR = TN.SR

def log(message):
    line = time.strftime("%H:%M:%S ") + message
    print(line, flush=True)
    with (OUT / "log.txt").open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")

class Lessons:
    def __init__(self):
        raw = (PACK / "lessons.json").read_bytes()
        pack = json.loads(raw)
        self.sources = pack["sources"]
        self.check = pack["sets"]["check"]
        self.arrays = {}
        self.groups = defaultdict(list)
        digest = hashlib.sha256(raw)
        groups = defaultdict(set)
        assert pack["sample_rate"] == SR and pack["samples"] == SR * 6
        for key, item in sorted(self.sources.items()):
            assert item["group"] not in {"m545611", "ys-s1e8"} and Path(key).name == key
            arr = np.load(PACK / "audio" / (key + ".npy"), mmap_mode="r")
            assert arr.shape == (6*SR,) and arr.dtype == np.float32 and np.isfinite(arr).all()
            self.arrays[key] = arr
            digest.update(arr)
            groups[item["split"]].add(item["group"])
        assert groups["train"].isdisjoint(groups["check"])
        for split, rows in pack["sets"].items():
            for row in rows:
                for k in ("keep", "remove"):
                    if row[k]:
                        assert self.sources[row[k]]["split"] == split and self.sources[row[k]]["role"] == k
                if split == "train":
                    self.groups[self.category(row)].append(row)
        self.signature = digest.hexdigest()

    def category(self, row):
        if row["kind"] == "keep_alone":
            return "keep"
        kind = self.sources[row["remove"]]["kind"]
        music = "singing" if kind in ("solo_singing", "song") else "other"
        return row["kind"] + "_" + music

    def training_row(self, rng, step, slot):
        if step <= ISOLATED:
            group = ("keep", "music_alone_singing", "music_alone_other",
                     "music_alone_singing")[(step * 2 + slot) % 4]
        else:
            group = ("keep", "mixed_singing", "music_alone_singing",
                     "mixed_other", "mixed_other", "keep",
                     "mixed_singing", "music_alone_other",
                     "mixed_other", "mixed_singing")[(step * 2 + slot) % 10]
        return rng.choice(self.groups[group])

    def components(self, row, start, length):
        def part(role):
            key = row[role]
            if key is None:
                return np.zeros(length, np.float32)
            return self.arrays[key][start:start+length] * np.float32(row[role+"_gain"])
        return part("keep"), part("remove")

@torch.no_grad()
def score(net, target, dev, lessons, step):
    net.eval()
    values = defaultdict(list)
    for row in lessons.check:
        wait_for_card()
        c, m = lessons.components(row, 0, 6*SR)
        x = torch.from_numpy(c+m).to(dev)[None,None]
        est = net(x)[:,target][0]
        error = (est - torch.from_numpy(m).to(dev)).square().mean().item()
        # On mixtures the reference is the energy of the music added. For clean clips
        # the reference is the wanted audio. In both cases a larger result is better.
        ref = m if row["remove"] else c
        db = 10*math.log10((np.mean(ref.astype(np.float64)**2)+1e-10)/(error+1e-10))
        if not math.isfinite(db):
            raise ValueError("non-finite check")
        values[lessons.category(row)].append(db)
        time.sleep(.5)
    result = {key:round(float(np.median(v)),3) for key,v in values.items()}
    log(f"Check {step}: median dB {result}")
    (OUT/f"check{step}.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    net.train()

def gradient(net, target, dev, lessons, row, rng):
    n = 3 * SR
    c, m = lessons.components(row, rng.randint(0,3*SR), n)
    mix = torch.from_numpy(c+m).to(dev)[None,None]
    est = net(mix)[:,target]
    rest = mix[:,0]-est
    if row["kind"] == "music_alone" or not np.any(c):
        # Scale by the input energy so silence targets remain well-defined.
        ratio = rest.square().mean() / (mix[:,0].square().mean() + 1e-8)
        loss = 4 * torch.log1p(ratio)
    else:
        clean = torch.from_numpy(c).to(dev)[None]
        music = torch.from_numpy(m).to(dev)[None]
        loss = TN.total(TN.losses(rest,clean,est,music))
        if row["kind"] == "mixed":
            loss = loss + overlap_loss(rest,clean,music)
    if not torch.isfinite(loss).item():
        raise ValueError("non-finite training loss")
    (loss * .5).backward()
    time.sleep(.5)

def run():
    configure()
    lessons = Lessons()
    assert hashlib.sha256(INITIAL.read_bytes()).hexdigest() == BASE_HASH
    signature = (lessons.signature, BASE_HASH, hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    wait_for_card()
    torch.cuda.set_per_process_memory_fraction(.25)
    TN.td.Recurrent.forward = TN._ckpt_forward
    net, dev, target = TN.load_network("music", device="cuda")
    net.load_state_dict(load_file(str(INITIAL)))
    net.requires_grad_(True).train()
    opt = torch.optim.AdamW(net.parameters(), lr=0.00001, weight_decay=0)
    torch.manual_seed(615)
    step = 0
    last = OUT/"last.pt"
    if last.exists():
        state = torch.load(last, map_location="cpu", weights_only=True)
        if tuple(state["signature"]) != signature:
            raise ValueError("Run inputs changed since last checkpoint.")
        net.load_state_dict(state["model"])
        opt.load_state_dict(state["opt"])
        step = state["step"]
        torch.set_rng_state(state["cpu_rng"])
        torch.cuda.set_rng_state(state["cuda_rng"])
        del state
    log(f"Starting at {step}/{UPDATES}, 50 isolated updates, then 200 mixed with solo rehearsal; data {lessons.signature[:12]}")
    if step == 0:
        score(net, target, dev, lessons, 0)
    memory_failures = 0
    while step < UPDATES:
        next_step = step + 1
        rng = random.Random(615000 + next_step)
        opt.zero_grad(set_to_none=True)
        opt.param_groups[0]["lr"] = 1e-5 * min(1,next_step/15) * (.4+.6*(1+math.cos(math.pi*step/UPDATES))/2)
        try:
            for slot in range(2):
                wait_for_card()
                row = lessons.training_row(rng,next_step,slot)
                gradient(net,target,dev,lessons,row,rng)
        except torch.cuda.OutOfMemoryError:
            memory_failures += 1
            log("GPU memory busy. Retrying after a pause.")
            if memory_failures >= 3:
                raise SystemExit("Stopped after three memory failures. Checkpoint retained.")
        else:
            torch.nn.utils.clip_grad_norm_(net.parameters(),1.0,error_if_nonfinite=True)
            opt.step()
            step = next_step
            if step % 10 == 0 or step == 1:
                log(f"Completed {step}/{UPDATES}")
            if step in (50,125,250):
                path=OUT/f"step{step}.safetensors"
                save_file({k:v.detach().cpu().contiguous() for k,v in net.state_dict().items()},str(path)+".tmp")
                os.replace(str(path)+".tmp",path)
                score(net,target,dev,lessons,step)
            if step % 25 == 0:
                torch.save(dict(model=net.state_dict(),opt=opt.state_dict(),step=step,signature=signature,
                                cpu_rng=torch.get_rng_state(),cuda_rng=torch.cuda.get_rng_state()),OUT/"last.tmp")
                os.replace(OUT/"last.tmp",last)
            time.sleep(3)
            continue
        opt.zero_grad(set_to_none=True)
        torch.cuda.empty_cache()
        time.sleep(10)
    log("Singing pilot complete.")

if __name__ == "__main__":
    OUT.mkdir(parents=True,exist_ok=True)
    with FileLock(str(OUT/"run.lock"),timeout=0):
        run()

