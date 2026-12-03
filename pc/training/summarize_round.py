"""What the listener's ears said in an Ear Check round: today's Normal ("old") vs the trained version ("new")."""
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

tot = {v: {"clips": 0, "music": 0, "marks": 0, "dull": 0, "missing": 0} for v in ("old", "new")}
pref = {"old": 0, "new": 0, "same": 0}
pair_moments = {}
for iid, a in answers.items():
    s = secret[iid]
    for side, marks in a.get("marks", {}).items():
        v = s[side]
        t = tot[v]
        t["clips"] += 1
        t["music"] += bool(marks)
        t["marks"] += len(marks)
        t["dull"] += bool(a.get("dull", {}).get(side))
        t["missing"] += bool(a.get("missing", {}).get(side))
    if a.get("choice"):
        pref[a["choice"] if a["choice"] == "same" else s[a["choice"]]] += 1

print(f"round {name}: {len(answers)} of {len(secret)} items answered")
for v, label in (("old", "today's Normal"), ("new", "new version")):
    t = tot[v]
    if t["clips"]:
        print(f"  {label:15s}: music heard in {t['music']}/{t['clips']} clips ({t['marks']} taps), "
              f"voice dull {t['dull']}, something missing {t['missing']}")
print(f"  A/B: new better {pref['new']}, today's better {pref['old']}, same {pref['same']}")
