"""Create a varied, blind Ear Check using existing film audio on this PC.

The detector proposes categories. Only the listener can confirm what is present.
The two held-out titles are marked separately in secret.json for later reporting.
"""
import argparse
import copy
import glob
import json
import os
import random
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file

PC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PC))
from muteharam_pc import engine
from muteharam_pc.model import load_network

SR = 44100
W, H = 10 * SR, 6 * SR
MARGIN = (W - H) // 2
ROOT = PC / "logs" / "train-audio"
ROUNDS = PC / "logs" / "earcheck"
HELD_OUT = ("ys-s1e8", "m545611")
REGRESSIONS = (("m545611", 2580), ("m545611", 6150))
MIN_GAP = 90


def load_history():
    """Remember previous source times, including the music-only review indices."""
    history = {}
    for filename in ROUNDS.glob("*/secret.json"):
        with filename.open(encoding="utf-8") as handle:
            data = json.load(handle)
        for item in data.get("items", {}).values():
            source = item.get("source")
            if not source or source.startswith("report:"):
                continue
            start = item.get("start")
            if start is None and "index" in item:
                stats_path = ROOT / "pieces" / (source + "-music-stats.npy")
                if stats_path.exists():
                    stats = np.load(stats_path, mmap_mode="r")
                    index = int(item["index"])
                    if 0 <= index < len(stats):
                        start = float(stats[index, 4])
            if start is not None:
                history.setdefault(source, set()).add(float(start))
    return history


def is_fresh(history, source, start):
    return all(abs(start - previous) >= MIN_GAP for previous in history.get(source, ()))


def film_duration(path):
    cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration",
           "-of", "default=noprint_wrappers=1:nokey=1", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def decode(path, start, duration):
    cmd = ["ffmpeg", "-loglevel", "error", "-ss", str(start), "-t", str(duration),
           "-i", str(path), "-vn", "-ac", "2", "-ar", str(SR), "-f", "s16le", "-"]
    result = subprocess.run(cmd, capture_output=True, check=True)
    data = np.frombuffer(result.stdout, np.int16)
    if len(data) < int(duration * SR) * 2:
        raise ValueError(f"Audio too short: {path.name} at {start}")
    return data.reshape(-1, 2).astype(np.float32) / 32768


def wait_for_card():
    while True:
        try:
            result = subprocess.run(["nvidia-smi", "--query-gpu=memory.free",
                                     "--format=csv,noheader,nounits"],
                                    capture_output=True, text=True, timeout=10, check=True)
            free = int(result.stdout.strip().splitlines()[0].strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            free = 0
        if free >= 2500 and not (ROOT / "PAUSE").exists():
            return
        print("Waiting for the shared graphics card.", flush=True)
        torch.cuda.empty_cache()
        time.sleep(15)


def context_windows(source, start, duration):
    """Read the player's grid-aligned windows, with silence only outside the file."""
    start_frame = int(round(start * SR))
    length = int(round(duration * SR))
    first_block = start_frame // H
    last_block = (start_frame + length - 1) // H
    window_start = first_block * H - MARGIN
    frames = (last_block - first_block) * H + W
    before = max(0, -window_start)
    read_start = max(0, window_start)
    read_frames = frames - before
    path = ROOT / "films" / (source + ".m4a")
    cmd = ["ffmpeg", "-loglevel", "error", "-ss", f"{read_start / SR:.9f}",
           "-t", f"{read_frames / SR:.9f}", "-i", str(path), "-vn",
           "-ac", "2", "-ar", str(SR), "-f", "s16le", "-"]
    result = subprocess.run(cmd, capture_output=True, check=True)
    raw = np.frombuffer(result.stdout, np.int16).reshape(-1, 2)
    expected = min(read_frames, max(0, int(round(film_duration(path) * SR)) - read_start))
    if len(raw) < expected - 2048:
        raise ValueError(f"Could not read complete surrounding audio: {source} at {start}")
    audio = np.zeros((frames, 2), dtype=np.float32)
    count = min(read_frames, len(raw))
    audio[before:before + count] = raw[:count].astype(np.float32) / 32768
    return audio, start_frame - first_block * H, length


@torch.no_grad()
def clean_context(net, target, dev, context, offset, length):
    """Run the same 10-second windows and six-second grid used by playback."""
    blocks = []
    for start in range(0, len(context) - W + 1, H):
        wait_for_card()
        window = context[start:start + W]
        inp = torch.from_numpy(np.ascontiguousarray(window.T)).to(dev)[:, None, :]
        estimate = net(inp)[:, target, :].float().cpu().numpy().T
        blocks.append((window - estimate)[MARGIN:MARGIN + H])
    result = np.concatenate(blocks)
    if len(result) < offset + length:
        raise ValueError("Not enough cleaned audio to cover the scene")
    return result[offset:offset + length]



def mp3(audio, path):
    """Encode in memory, so film sound is only written inside the round folder."""
    samples = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    cmd = ["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(SR),
           "-ac", "2", "-i", "pipe:0", "-b:a", "160k", "-f", "mp3", "pipe:1"]
    encoded = subprocess.run(cmd, input=samples, capture_output=True, check=True).stdout
    Path(path).write_bytes(encoded)


def build_catalog(films, rng):
    """Make shuffled 30-second grid positions. Selection rotates titles first."""
    catalog = {}
    for film in films:
        path = ROOT / "films" / (film + ".m4a")
        duration = film_duration(path)
        starts = list(range(30, max(30, int(duration) - 40), 30))
        rng.shuffle(starts)
        catalog[film] = starts
    return catalog


def pick_dialogue(films, catalog, counts, history, detector, rng, exploratory=False):
    titles = list(films)
    rng.shuffle(titles)
    titles.sort(key=lambda name: counts[name])
    checked = 0
    for film in titles:
        while catalog[film]:
            start = catalog[film].pop()
            if not is_fresh(history, film, start):
                continue
            x = decode(ROOT / "films" / (film + ".m4a"), start, 10)
            wait_for_card()
            music, voice = detector(x)
            checked += 1
            if checked % 25 == 0:
                print(f"Checked {checked} possible scenes for this selection.", flush=True)
            if voice < 0.20 or (not exploratory and music < 0.20):
                continue
            history.setdefault(film, set()).add(start)
            counts[film] += 1
            return {"source": film, "start": start, "duration": 10, "x": x,
                    "category": "exploratory" if exploratory else "dialogue_music",
                    "detector": [music, voice]}
    raise RuntimeError("Not enough fresh dialogue candidates. Try another seed or add source titles.")


def pick_control(films, counts, history, detector, rng, kind):
    titles = list(films)
    rng.shuffle(titles)
    titles.sort(key=lambda name: counts[name])
    for film in titles:
        stats_path = ROOT / "pieces" / (film + "-" + ("clean" if kind == "music_free" else "music") + "-stats.npy")
        if not stats_path.exists():
            continue
        stats = np.load(stats_path)
        indices = list(range(len(stats)))
        rng.shuffle(indices)
        for index in indices:
            row = stats[index]
            start = float(row[4])
            if not is_fresh(history, film, start):
                continue
            if kind == "music_free" and not (row[0] <= 0.05 and row[1] >= 0.35 and row[2] <= -25):
                continue
            if kind == "music_only" and not (row[0] >= 0.3 and row[1] <= 0.10):
                continue
            x = decode(ROOT / "films" / (film + ".m4a"), start, 6)
            wait_for_card()
            music, voice = detector(x)
            history.setdefault(film, set()).add(start)
            counts[film] += 1
            return {"source": film, "start": start, "duration": 6, "x": x,
                    "category": kind, "detector": [music, voice]}
    raise RuntimeError(f"Not enough fresh {kind} candidates.")


def select_scenes(films, detector, rng):
    held = [f for f in HELD_OUT if f in films]
    training = [f for f in films if f not in HELD_OUT]
    if len(held) != 2 or len(training) < 6:
        raise ValueError("Both held-out titles and at least six training titles are required.")
    history = load_history()
    for source, start in REGRESSIONS:
        history.setdefault(source, set()).add(start)
    catalog = build_catalog(films, rng)
    counts = Counter()
    pairs = [pick_dialogue(held, catalog, counts, history, detector, rng) for _ in range(6)]
    for source, start in REGRESSIONS:
        x = decode(ROOT / "films" / (source + ".m4a"), start, 10)
        pairs.append({"source": source, "start": start, "duration": 10, "x": x,
                      "category": "regression", "detector": None})
    singles = []
    for group, normal_count, random_count in ((held, 5, 1), (training, 5, 1)):
        singles.extend(pick_dialogue(group, catalog, counts, history, detector, rng)
                       for _ in range(normal_count))
        singles.extend(pick_dialogue(group, catalog, counts, history, detector, rng, exploratory=True)
                       for _ in range(random_count))
    for kind in ("music_only", "music_free"):
        singles.append(pick_control(held, counts, history, detector, rng, kind))
        singles.extend(pick_control(training, counts, history, detector, rng, kind) for _ in range(2))
    return pairs, singles


def assign_versions(scenes, rng):
    """Balance old and new across scene categories and the decision/feedback split."""
    groups = {}
    for scene in scenes:
        category = "dialogue_music" if scene["category"] == "exploratory" else scene["category"]
        split = "decision" if scene["source"] in HELD_OUT else "feedback"
        groups.setdefault((category, split), []).append(scene)
    pairs = []
    totals = Counter()
    keys = list(groups)
    rng.shuffle(keys)
    for key in keys:
        group = groups[key]
        rng.shuffle(group)
        if totals["old"] == totals["new"]:
            first = rng.choice(("old", "new"))
        else:
            first = "old" if totals["old"] < totals["new"] else "new"
        second = "new" if first == "old" else "old"
        for i, scene in enumerate(group):
            version = first if i % 2 == 0 else second
            totals[version] += 1
            pairs.append((scene, version))
    rng.shuffle(pairs)
    return pairs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--labels", nargs=2, default=["baseline", "candidate"])
    parser.add_argument("--round", default=None)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    seed = args.seed if args.seed is not None else time.time_ns()
    rng = random.Random(seed)
    name = args.round or time.strftime("round-%Y%m%d-%H%M%S")
    if Path(name).name != name or name in ("", ".", ".."):
        parser.error("Round must be a simple folder name")
    rdir = ROUNDS / name
    if rdir.exists():
        parser.error("Round already exists. Choose another name.")
    for path in (args.candidate, args.baseline):
        if not Path(path).is_file():
            parser.error("Model file not found: " + path)
    films = sorted(p.stem for p in (ROOT / "films").glob("*.m4a")
                   if (ROOT / "targets" / (p.stem + "-x.npy")).exists())
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is not available on this PC.")
    torch.cuda.set_per_process_memory_fraction(0.35)
    wait_for_card()
    detector = engine._detector("cuda")
    pairs, singles = select_scenes(films, detector, rng)
    print("Selected 8 pairs and 18 singles from", len(set(s["source"] for s in pairs + singles)),
          "titles or episodes.", flush=True)
    del detector
    engine._EXTRA.pop("ast", None)
    torch.cuda.empty_cache()
    wait_for_card()
    old, dev, target = load_network("music")
    old.load_state_dict(load_file(args.baseline))
    old.eval()
    new = copy.deepcopy(old)
    new.load_state_dict(load_file(args.candidate))
    new.eval()
    (rdir / "clips").mkdir(parents=True, exist_ok=False)
    items, secrets = [], {}
    rng.shuffle(pairs)
    for i, scene in enumerate(pairs, 1):
        iid = f"p{i:02d}"
        context, offset, length = context_windows(scene["source"], scene["start"], scene["duration"])
        old_audio = clean_context(old, target, dev, context, offset, length)
        new_audio = clean_context(new, target, dev, context, offset, length)
        new_a = rng.choice((True, False))
        mp3(new_audio if new_a else old_audio, rdir / "clips" / (iid + "a.mp3"))
        mp3(old_audio if new_a else new_audio, rdir / "clips" / (iid + "b.mp3"))
        mp3(scene["x"], rdir / "clips" / (iid + "o.mp3"))
        items.append({"id": iid, "type": "ab", "clips": {"A": iid + "a.mp3",
                      "B": iid + "b.mp3"}, "original": iid + "o.mp3"})
        secrets[iid] = {"source": scene["source"], "start": scene["start"],
                        "duration": scene["duration"], "category": scene["category"],
                        "split": "decision" if scene["source"] in HELD_OUT else "feedback",
                        "detector": scene["detector"], "A": "new" if new_a else "old",
                        "B": "old" if new_a else "new"}
        print(f"Rendered pair {i}/8", flush=True)
    for i, (scene, version) in enumerate(assign_versions(singles, rng), 1):
        iid = f"t{i:02d}"
        context, offset, length = context_windows(scene["source"], scene["start"], scene["duration"])
        audio = clean_context(old if version == "old" else new, target, dev, context, offset, length)
        mp3(audio, rdir / "clips" / (iid + ".mp3"))
        mp3(scene["x"], rdir / "clips" / (iid + "o.mp3"))
        items.append({"id": iid, "type": "tap", "clips": {"X": iid + ".mp3"},
                      "original": iid + "o.mp3"})
        secrets[iid] = {"source": scene["source"], "start": scene["start"],
                        "duration": scene["duration"], "category": scene["category"],
                        "split": "decision" if scene["source"] in HELD_OUT else "feedback",
                        "detector": scene["detector"], "X": version}
        print(f"Rendered single {i}/18", flush=True)
    rng.shuffle(items)
    (rdir / "round.json").write_text(json.dumps({"round": name, "candidate": "hidden", "items": items},
                                               indent=1), encoding="utf-8")
    (rdir / "secret.json").write_text(json.dumps({"candidate": args.candidate, "baseline": args.baseline,
        "seed": seed, "labels": {"old": args.labels[0], "new": args.labels[1]}, "items": secrets}, indent=1), encoding="utf-8")
    subprocess.run([sys.executable, str(PC / "training" / "make_offline_page.py"), name], check=True)
    print("Round ready:", rdir / f"ear-check-{name}.html", flush=True)


if __name__ == "__main__":
    main()
