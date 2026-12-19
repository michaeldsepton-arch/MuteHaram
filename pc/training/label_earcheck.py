"""Turn Ear Check answers into traceable labels and optional focused practice.

Example:
  python training/label_earcheck.py round-20261206-120000 --output logs/train-audio/feedback/round.json

The generated focus list can be supplied to train_student.py with --focus-feedback.
No audio is rendered, and held-out scenes never enter the focus list.
"""
import argparse
import json
import math
import os
import subprocess
from pathlib import Path

import numpy as np

PC = Path(__file__).resolve().parent.parent
ROOT = PC / "logs" / "train-audio"
ROUNDS = PC / "logs" / "earcheck"
HELD_OUT = {"ys-s1e8", "m545611"}
POINT_MARGIN = 0.5
VOICE_NEARBY_SECONDS = 90


def load_answers(path):
    latest = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            answer = json.loads(line)
            latest[answer["item"]] = answer
    return latest


def usable_source(source, split):
    """Require a real training title, regardless of metadata supplied by the round."""
    if not isinstance(source, str) or not source or source.startswith("report:"):
        return False
    if Path(source).name != source or source in HELD_OUT or split == "decision":
        return False
    return (ROOT / "targets" / (source + "-x.npy")).is_file()


def voice_candidates(source, start, end):
    """Find detector-selected clean voice pieces near the flagged training scene."""
    path = ROOT / "pieces" / (source + "-clean-stats.npy")
    data = ROOT / "pieces" / (source + "-clean.npy")
    if not path.exists() or not data.exists():
        return []
    stats = np.load(path, mmap_mode="r")
    center = (start + end) / 2
    candidates = []
    for index, row in enumerate(stats):
        if row[0] <= 0.05 and row[2] <= -25 and row[1] >= 0.5:
            distance = max(0.0, abs(float(row[4]) + 3 - center) - 3)
            if distance <= VOICE_NEARBY_SECONDS:
                candidates.append((distance, int(index), float(row[4])))
    candidates.sort()
    return candidates[:2]


def music_candidates(source, windows, confirmed):
    """Use previously confirmed music pieces overlapping a marked window or span."""
    path = ROOT / "pieces" / (source + "-music-stats.npy")
    if not path.exists():
        return []
    stats = np.load(path, mmap_mode="r")
    matched = []
    for item in confirmed:
        if item["film"] != source:
            continue
        index = int(item["index"])
        if not 0 <= index < len(stats):
            continue
        start = float(stats[index, 4])
        if any(start <= end and start + 6 >= begin for begin, end in windows):
            matched.append((index, start))
    return matched


def model_identity(secret, name):
    labels = secret.get("labels", {})
    path = secret.get("baseline") if name in ("old", "normal") else secret.get("candidate")
    return {"version": name, "label": labels.get(name, name), "weights": path}


def clip_duration(folder, item, public_item):
    if isinstance(item.get("duration"), (int, float)):
        return float(item["duration"])
    clips = public_item.get("clips", {})
    if not clips:
        raise ValueError(f"Missing clip metadata in {folder.name}")
    filename = next(iter(clips.values()))
    path = (folder / "clips" / filename).resolve()
    if path.parent != (folder / "clips").resolve():
        raise ValueError("Invalid clip path")
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                            capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def make_record(round_name, item_id, item, answer, secret, duration):
    source = item.get("source")
    start = item.get("start")
    start = float(start) if isinstance(start, (int, float)) and math.isfinite(start) else None
    duration = float(duration)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError(f"Invalid duration for {round_name}/{item_id}")
    note = str(answer.get("note") or "").strip()
    per_side = []
    for side in ("A", "B", "X"):
        version = item.get(side)
        if not isinstance(version, str):
            continue
        raw = answer.get("marks", {}).get(side, [])
        points = []
        for mark in raw:
            if isinstance(mark, (int, float)) and math.isfinite(mark) and 0 <= mark <= duration:
                points.append(float(mark))
        span = None
        note_lower = note.lower()
        if len(points) == 2 and (not note or ("between" in note_lower and " at " not in note_lower)):
            span = {"start": min(points), "end": max(points),
                    "interpretation": "two taps" if not note else "note says between"}
        per_side.append({
            "side": side,
            "model": model_identity(secret, version),
            "music_taps_seconds": points,
            "music_tap_windows": [{"start": max(0, t - POINT_MARGIN),
                                   "end": min(duration, t + POINT_MARGIN)} for t in points],
            "music_span": span,
            "voice_dull": bool(answer.get("dull", {}).get(side)),
            "something_missing": bool(answer.get("missing", {}).get(side)),
        })
    eligible = start is not None and usable_source(source, item.get("split"))
    return {
        "round": round_name, "item": item_id, "source": source, "start": start,
        "duration": duration, "split": item.get("split", "unknown"),
        "category": item.get("category", "unknown"),
        "training_eligible": eligible, "unfinished": bool(answer.get("unfinished")),
        "choice": answer.get("choice"), "note": note, "sides": per_side,
        "raw_answer": {"marks": answer.get("marks", {}), "dull": answer.get("dull", {}),
                       "missing": answer.get("missing", {})},
        "review": {
            "span_uncertain": bool(note and any(side["music_taps_seconds"] for side in per_side)),
            "note_needs_reading": bool(note),
            "preferred_output_needs_quality_review": answer.get("choice") in ("A", "B"),
            "teacher_target_needs_review": any(side["voice_dull"] or side["something_missing"]
                                               or side["music_taps_seconds"] for side in per_side)
        },
    }


def make_labels(names, confirmed):
    records, focus_voice, focus_music, voice_keys, music_keys = [], [], [], set(), set()
    excluded_teacher_targets = []
    exclusion_keys = set()
    for name in names:
        if Path(name).name != name or name in ("", ".", ".."):
            raise ValueError(f"Invalid round name: {name}")
        folder = ROUNDS / name
        secret = json.loads((folder / "secret.json").read_text(encoding="utf-8"))
        items = secret["items"]
        public = json.loads((folder / "round.json").read_text(encoding="utf-8"))
        public_items = {entry["id"]: entry for entry in public["items"]}
        for item_id, answer in load_answers(folder / "answers.jsonl").items():
            if item_id not in items:
                raise ValueError(f"Unknown item {item_id} in {name}")
            if item_id not in public_items:
                raise ValueError(f"Missing public item {item_id} in {name}")
            duration = clip_duration(folder, items[item_id], public_items[item_id])
            record = make_record(name, item_id, items[item_id], answer, secret, duration)
            records.append(record)
            if not record["training_eligible"] or record["unfinished"]:
                continue
            source, start = record["source"], record["start"]
            end = start + record["duration"]
            if any(side["voice_dull"] for side in record["sides"]):
                for distance, index, piece_start in voice_candidates(source, start, end):
                    key = (source, index)
                    if key not in voice_keys:
                        voice_keys.add(key)
                        focus_voice.append({"film": source, "index": index,
                                            "piece_start": piece_start, "distance_seconds": distance,
                                            "evidence": {"round": name, "item": item_id}})
            for side in record["sides"]:
                if (side["model"]["version"] == "strict_voicesafe" and
                        (side["music_taps_seconds"] or side["voice_dull"] or side["something_missing"])):
                    key = (source, start, end)
                    if key not in exclusion_keys:
                        exclusion_keys.add(key)
                        excluded_teacher_targets.append({"film": source, "start": start, "end": end})
            windows = [(start + w["start"], start + w["end"])
                       for side in record["sides"] for w in side["music_tap_windows"]]
            for side in record["sides"]:
                span = side["music_span"]
                if span:
                    windows.append((start + span["start"], start + span["end"]))
            for index, piece_start in music_candidates(source, windows, confirmed):
                key = (source, index)
                if key not in music_keys:
                    music_keys.add(key)
                    focus_music.append({"film": source, "index": index, "piece_start": piece_start,
                                        "evidence": {"round": name, "item": item_id}})
    return {
        "schema": 1, "rounds": names, "held_out_titles": sorted(HELD_OUT),
        "point_margin_seconds": POINT_MARGIN,
        "records": records, "focus_voice": focus_voice, "focus_music": focus_music,
        "excluded_teacher_targets": excluded_teacher_targets,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("rounds", nargs="+")
    parser.add_argument("--verified-music", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--output-exclusions", help="optional list for --exclude-targets")
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        parser.error("Output already exists; choose a new file to preserve previous labels")
    exclusions_path = Path(args.output_exclusions) if args.output_exclusions else None
    if exclusions_path and exclusions_path.exists():
        parser.error("Exclusion output already exists; choose a new file")
    if exclusions_path and exclusions_path.resolve() == output.resolve():
        parser.error("Outputs must be different files")
    confirmed = json.loads(Path(args.verified_music).read_text(encoding="utf-8"))
    data = make_labels(args.rounds, confirmed)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    if exclusions_path:
        exclusions_path.parent.mkdir(parents=True, exist_ok=True)
        with exclusions_path.open("x", encoding="utf-8") as handle:
            json.dump(data["excluded_teacher_targets"], handle, indent=2)
            handle.write("\n")
    eligible = sum(row["training_eligible"] and not row["unfinished"] for row in data["records"])
    print(f"{len(data['records'])} answers recorded, {eligible} eligible training scenes")
    print(f"{len(data['focus_voice'])} nearby voice pieces and {len(data['focus_music'])} confirmed music pieces")
    print(f"Saved {output}")


if __name__ == "__main__":
    main()
