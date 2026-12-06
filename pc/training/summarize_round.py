"""What the listener's ears said in an Ear Check round, per version (e.g. today's Normal "old" vs a trained "new",
or Normal vs blend recipes). Also a per-moment table for tap rounds."""
import json, os, sys

PC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ROUNDS = os.path.join(PC, "logs", "earcheck")
name = sys.argv[1] if len(sys.argv) > 1 else max(
    (d for d in os.listdir(ROUNDS) if os.path.exists(os.path.join(ROUNDS, d, "secret.json"))),
    key=lambda d: os.path.getmtime(os.path.join(ROUNDS, d, "round.json")))
rdir = os.path.join(ROUNDS, name)
secret = json.load(open(os.path.join(rdir, "secret.json")))["items"]
answers = {}
if os.path.exists(os.path.join(rdir, "answers.jsonl")):
    for line in open(os.path.join(rdir, "answers.jsonl"), encoding="utf-8"):
        a = json.loads(line)
        answers[a["item"]] = a                                  # the last answer for an item counts

LABEL = {"old": "today's Normal", "new": "new version", "normal": "today's Normal"}
LABEL.update(json.load(open(os.path.join(rdir, "secret.json"), encoding="utf-8")).get("labels", {}))
tot, pref, per_moment = {}, {"same": 0}, {}
for iid, a in answers.items():
    s = secret[iid]
    for side, marks in a.get("marks", {}).items():
        if side not in s:                                       # e.g. "O", the original played for comparison
            continue
        v = s[side]
        t = tot.setdefault(v, {"clips": 0, "music": 0, "marks": 0, "dull": 0, "missing": 0})
        t["clips"] += 1
        t["music"] += bool(marks)
        t["marks"] += len(marks)
        t["dull"] += bool(a.get("dull", {}).get(side))
        t["missing"] += bool(a.get("missing", {}).get(side))
        if "moment" in s:
            flag = ("M" if marks else ".") + ("d" if a.get("dull", {}).get(side) else "") + ("?" if a.get("missing", {}).get(side) else "")
            per_moment.setdefault(s["moment"], {})[v] = flag
    if a.get("choice"):
        k = a["choice"] if a["choice"] == "same" else s[a["choice"]]
        pref[k] = pref.get(k, 0) + 1

print(f"round {name}: {len(answers)} of {len(secret)} items answered")
for v, t in tot.items():
    print(f"  {LABEL.get(v, v):18s}: music heard in {t['music']}/{t['clips']} clips ({t['marks']} taps), "
          f"voice dull {t['dull']}, something missing {t['missing']}")
if len(pref) > 1 or pref["same"]:
    print("  A/B: " + ", ".join(f"{LABEL.get(k, k)} better {n}" if k != "same" else f"same {n}" for k, n in pref.items()))
notes = [(iid, a["note"].strip()) for iid, a in sorted(answers.items()) if a.get("note", "").strip()]
if notes:
    print("  notes:")
    for iid, n in notes:
        s = secret[iid]
        who = s.get("X") or f"A={s.get('A')} B={s.get('B')}"
        print(f"    {iid} ({LABEL.get(who, who)}, moment {s.get('moment', '-')}): {n}")
if per_moment:
    vs = list(tot)
    print("  per moment (M music heard, d voice dull, ? something missing):  " + "  ".join(vs))
    for m in sorted(per_moment):
        print(f"    moment {m}: " + "  ".join(f"{per_moment[m].get(v, '-'):>{len(v)}}" for v in vs))
