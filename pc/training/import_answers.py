"""Read the answers pasted from the offline Ear Check page into the round's answers.jsonl, then summarize.

  python training/import_answers.py <file with the pasted text>
The text starts with "EARCHECK <round> [...]".
"""
import json, os, subprocess, sys, time

PC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
text = open(sys.argv[1], encoding="utf-8").read().strip()
start = text.index("EARCHECK ")
_, name, rest = text[start:].split(" ", 2)
rows = json.loads(rest[:rest.rindex("]") + 1])
rdir = os.path.join(PC, "logs", "earcheck", name)
ids = {it["id"] for it in json.load(open(os.path.join(rdir, "round.json"), encoding="utf-8"))["items"]}
n = 0
with open(os.path.join(rdir, "answers.jsonl"), "a", encoding="utf-8") as f:
    for r in rows:
        if r.get("i") in ids:
            f.write(json.dumps({"item": r["i"], "round": name, "marks": r.get("m") or {}, "dull": r.get("d") or {},
                                "missing": r.get("x") or {}, "choice": r.get("c"), "note": r.get("n") or "", "unfinished": bool(r.get("u")),
                                "at": time.strftime("%Y-%m-%d %H:%M:%S"), "from": "offline page"}) + "\n")
            n += 1
print(f"{n} answers added to {name}")
subprocess.run([sys.executable, os.path.join(PC, "training", "summarize_round.py"), name])
