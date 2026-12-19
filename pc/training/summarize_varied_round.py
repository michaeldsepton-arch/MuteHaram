"""Summarize a varied Ear Check without combining judging and feedback scenes."""
import argparse
import json
from collections import Counter
from pathlib import Path

PC = Path(__file__).resolve().parent.parent
ROUNDS = PC / "logs" / "earcheck"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("round")
    args = parser.parse_args()
    name = args.round
    if Path(name).name != name or name in ("", ".", ".."):
        parser.error("Round must be a simple folder name")
    folder = ROUNDS / name
    secret = json.loads((folder / "secret.json").read_text(encoding="utf-8"))
    entries = secret["items"]
    labels = secret.get("labels", {"old": "baseline", "new": "candidate"})
    path = folder / "answers.jsonl"
    answers = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            answer = json.loads(line)
            answers[answer["item"]] = answer
    print(f"{name}: {len(answers)} of {len(entries)} items answered")
    for split, category_label in (("decision", "fresh"), ("decision", "regression"), ("feedback", "all")):
        chosen = {key: entry for key, entry in entries.items()
                  if entry["split"] == split
                  and (category_label == "all" or
                       (entry["category"] == "regression") == (category_label == "regression"))}
        results = Counter()
        notes = []
        for key, entry in chosen.items():
            if key not in answers:
                continue
            answer = answers[key]
            if answer.get("unfinished"):
                continue
            results["answered"] += 1
            if "A" in entry:
                results["pairs"] += 1
                choice = answer.get("choice")
                if choice == "same":
                    results["same"] += 1
                elif choice in ("A", "B"):
                    results["pick_" + entry[choice]] += 1
            else:
                results["single_" + entry["X"]] += 1
            for side, marks in answer.get("marks", {}).items():
                if side not in ("A", "B", "X") or side not in entry:
                    continue
                version = entry[side]
                results[version + "_heard"] += 1
                results[version + "_music"] += bool(marks)
                results[version + "_dull"] += bool(answer.get("dull", {}).get(side))
                results[version + "_missing"] += bool(answer.get("missing", {}).get(side))
            note = answer.get("note", "").strip()
            if note:
                notes.append((key, note))
        titles = sorted({entry["source"] for entry in chosen.values()})
        print(f"\n{split} / {category_label}: {results['answered']}/{len(chosen)} answered")
        print("  titles:", ", ".join(titles))
        print(f"  A/B pairs {results['pairs']}: {labels['old']} {results['pick_old']}, "
              f"{labels['new']} {results['pick_new']}, same {results['same']}")
        print(f"  singles heard: {labels['old']} {results['single_old']}, {labels['new']} {results['single_new']}")
        for version in ("old", "new"):
            label = labels[version]
            print(f"  {label}: music tapped {results[version + '_music']}/{results[version + '_heard']}, "
                  f"dull {results[version + '_dull']}, missing {results[version + '_missing']}")
        for key, note in notes:
            print(f"  note {key}: {note}")
    print("\nSingles use different scenes, so their counts are not matched comparisons.")
    print("Detector categories are suggestions. Read notes, including notes without taps.")


if __name__ == "__main__":
    main()
