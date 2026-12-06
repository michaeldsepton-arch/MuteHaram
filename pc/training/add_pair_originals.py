"""Give an existing Ear Check round's A/B pairs their original (music and all), then remake the offline page.
   python training/add_pair_originals.py <round>      Nothing is played."""
import glob, json, os, subprocess, sys
import soundfile as sf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_round import decode, to_mp3, PC

name = sys.argv[1]
rdir = os.path.join(PC, "logs", "earcheck", name)
rnd = json.load(open(os.path.join(rdir, "round.json"), encoding="utf-8"))
secret = json.load(open(os.path.join(rdir, "secret.json"), encoding="utf-8"))["items"]
for it in rnd["items"]:
    if it["type"] != "ab" or it.get("original"):
        continue
    s = secret[it["id"]]
    if s["source"].startswith("report:"):
        x, _ = sf.read(glob.glob(os.path.join(PC, "logs", "music-reports", s["source"][7:] + "*-original.flac"))[0], dtype="float32")
    else:
        x = decode(os.path.join(PC, "logs", "train-audio", "films", s["source"] + ".m4a"), s["start"], 10.0)
    to_mp3(x, os.path.join(rdir, "clips", it["id"] + "o.mp3"))
    it["original"] = it["id"] + "o.mp3"
json.dump(rnd, open(os.path.join(rdir, "round.json"), "w"), indent=1)
print(sum(1 for i in rnd["items"] if i["type"] == "ab" and i.get("original")), "pairs have their original")
subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "make_offline_page.py"), name])
