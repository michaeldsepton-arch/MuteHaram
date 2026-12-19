"""Blind singing-pilot round: real player-grid film excerpts and two known-answer controls."""
import base64
from collections import Counter
import copy
import json
from pathlib import Path
import random
import subprocess
import sys
import zipfile

import numpy as np
import torch
from safetensors.torch import load_file

import make_varied_round as ear
from train_singing_pilot2 import INITIAL, OUT, PACK

NAME = "round-20261206-singing-pilot-02"
SEED = 6152250

def film_scene(source, start, seconds, category):
    return dict(source=source,start=start,duration=seconds,category=category,
                x=ear.decode(ear.ROOT/"films"/(source+".m4a"),start,seconds))

def vocal_context(src):
    with zipfile.ZipFile(PACK.parent/"sources/vocadito-v3.zip") as archive:
        raw = archive.read(src["member"])
    audio = subprocess.run(["ffmpeg","-v","error","-threads","1","-i","pipe:0","-vn",
                            "-ar",str(ear.SR),"-ac","1","-f","f32le","pipe:1"],
                           input=raw,capture_output=True,check=True).stdout
    audio = np.frombuffer(audio,np.float32)
    first = src["start_sample"]-ear.MARGIN
    result = np.zeros(ear.W,np.float32)
    lo,hi = max(0,first), min(len(audio),first+ear.W)
    result[lo-first:hi-first] = audio[lo:hi]
    return result

def controls(rng):
    pack = json.loads((PACK/"lessons.json").read_text(encoding="utf-8"))
    sources = pack["sources"]
    rows = pack["sets"]["check"]
    def is_singer(row):
        return row["remove"] and sources[row["remove"]]["kind"]=="solo_singing"
    mixed = rng.choice([r for r in rows if is_singer(r) and r["kind"]=="mixed"
                        and sources[r["keep"]]["kind"]=="speech" and r["relative_db"] in (-12,0,6)])
    solo = rng.choice([r for r in rows if is_singer(r) and r["kind"]=="music_alone"
                       and sources[r["remove"]]["group"]!=sources[mixed["remove"]]["group"]])
    scenes=[]
    for row in (mixed,solo):
        key=row["remove"]
        ctx=vocal_context(sources[key])*row["remove_gain"]
        expected=np.load(PACK/"audio"/(key+".npy"))*row["remove_gain"]
        if row["keep"]:
            k=sources[row["keep"]]
            # The stored lesson was cut after resampling the complete film.
            # Match that resampler's phase, including the real surrounding sound.
            first=int(k["start"]*ear.SR)-ear.MARGIN
            assert first >= 0
            raw=subprocess.check_output(["ffmpeg","-v","error","-i",str(ear.ROOT/"films"/(k["film"]+".m4a")),
                     "-vn","-af",f"aresample=44100,atrim=start_sample={first}:end_sample={first+ear.W}",
                     "-ar","44100","-ac","2","-f","s16le","-"])
            c=np.frombuffer(raw,np.int16).reshape(ear.W,2).astype(np.float32)/32768
            ctx+=c[:,k["channel"]]*row["keep_gain"]
            expected+=np.load(PACK/"audio"/(row["keep"]+".npy"))*row["keep_gain"]
        assert np.allclose(ctx[ear.MARGIN:ear.MARGIN+ear.H],expected,atol=2e-6)
        ctx=np.repeat(ctx[:,None],2,axis=1)
        scenes.append(dict(source="practice-check-"+key,start=0,duration=6,
                           category="known_answer_"+row["kind"],context=ctx,
                           x=ctx[ear.MARGIN:ear.MARGIN+ear.H],split="diagnostic",lesson=row))
    return scenes

def select(rng):
    films=sorted(p.stem for p in (ear.ROOT/"films").glob("*.m4a")
                 if (ear.ROOT/"targets"/(p.stem+"-x.npy")).exists())
    held=list(ear.HELD_OUT)
    train=[f for f in films if f not in held]
    history=ear.load_history()
    known=[("m545611",2580,10,"regression"),("ys-s1e8",2370,10,"regression"),
           ("t292741-s1e6",1860,6,"reviewed_singing"),("ys-s1e4",250,6,"reviewed_singing")]
    for f,t,_,_ in known:
        history.setdefault(f,set()).add(t)
    counts=Counter(f for f,_,_,_ in known)
    catalog=ear.build_catalog(films,rng)
    detector=ear.engine._detector("cuda")
    # Earlier rounds exhausted one reserved episode. The two pack-check films
    # are separate from this trial's lessons, though s2 previously saw these titles.
    pairs=[ear.pick_dialogue([film],catalog,counts,history,detector,rng)
           for film in ("m545611", "t292741-s1e1", "t292741-s1e5", "m1078605")]
    pairs.extend(film_scene(*entry) for entry in known)
    pairs.extend(controls(rng))
    singles=[]
    for group,num in ((held,2),(train,6)):
        singles.extend(ear.pick_dialogue(group,catalog,counts,history,detector,rng,exploratory=(i==num-1))
                       for i in range(num))
        for kind in ("music_only","music_free"):
            singles.append(ear.pick_control(group,counts,history,detector,rng,kind))
    del detector
    ear.engine._EXTRA.pop("ast",None)
    torch.cuda.empty_cache()
    return pairs,singles

def main():
    candidate=OUT/"step250.safetensors"
    assert candidate.exists()
    dest=ear.ROUNDS/NAME
    if dest.exists():
        raise FileExistsError(dest)
    torch.cuda.set_per_process_memory_fraction(.35)
    ear.wait_for_card()
    rng=random.Random(SEED)
    pairs,singles=select(rng)
    print(f"Selected {len(pairs)} pairs and {len(singles)} singles",flush=True)
    ear.wait_for_card()
    old,dev,target=ear.load_network("music")
    old.load_state_dict(load_file(str(INITIAL)))
    new=copy.deepcopy(old)
    new.load_state_dict(load_file(str(candidate)))
    nets={"old":old.eval(),"new":new.eval()}
    # Write under logs, then publish the finished folder in a single rename.
    stage=ear.ROUNDS/(NAME+"-building")
    (stage/"clips").mkdir(parents=True,exist_ok=False)
    items,secret=[],{}
    rng.shuffle(pairs)
    sides=["old"]*(len(pairs)//2)+["new"]*(len(pairs)-len(pairs)//2)
    rng.shuffle(sides)
    assignments=[(f"p{i:02d}",s,{"A":side,"B":"new" if side=="old" else "old"})
                 for i,(s,side) in enumerate(zip(pairs,sides),1)]
    assignments.extend((f"t{i:02d}",s,{"X":v}) for i,(s,v) in
                       enumerate(ear.assign_versions(singles,rng),1))
    for key,scene,versions in assignments:
        if "context" in scene:
            ctx,offset,length=scene["context"],0,ear.H
        else:
            ctx,offset,length=ear.context_windows(scene["source"],scene["start"],scene["duration"])
        clips={}
        for side,version in versions.items():
            audio=ear.clean_context(nets[version],target,dev,ctx,offset,length)
            if not np.isfinite(audio).all():
                raise ValueError(key)
            clips[side]=key+side.lower()+".mp3"
            ear.mp3(audio,stage/"clips"/clips[side])
        orig=key+"o.mp3"
        ear.mp3(scene["x"],stage/"clips"/orig)
        items.append(dict(id=key,type="ab" if "A" in clips else "tap",clips=clips,original=orig))
        meta={k:v for k,v in scene.items() if k not in {"x","context"}}
        meta.setdefault("split","decision" if scene["source"] in ear.HELD_OUT else "feedback")
        secret[key]=dict(meta,**versions)
        print("Rendered",key,flush=True)
    rng.shuffle(items)
    (stage/"round.json").write_text(json.dumps(dict(round=NAME,items=items)),encoding="utf-8")
    (stage/"secret.json").write_text(json.dumps(dict(labels={"old":"s2","new":"singing pilot 2"},
        baseline=str(INITIAL),candidate=str(candidate),items=secret,seed=SEED),indent=2),encoding="utf-8")
    subprocess.run([sys.executable,"-B",str(ear.PC/"training/make_offline_page.py"),stage.name],check=True)
    generated=stage/f"ear-check-{stage.name}.html"
    html=generated.read_text(encoding="utf-8").replace("chat with Claude","chat with Codex")
    credit='Solo vocal excerpts adapted from <a href="https://doi.org/10.5281/zenodo.5578807">vocadito</a> by Bittner, Pasalo, Bosch, Meseguer Brocal and Rubinstein. Cropped, level-adjusted and processed under <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.'
    html=html.replace("</body>",'<footer class="note">'+credit+"</footer></body>")
    assert credit in html and '"round": "'+NAME+'"' in html
    for clip in (stage/"clips").glob("*.mp3"):
        assert base64.b64encode(clip.read_bytes()).decode() in html
    final=stage/f"ear-check-{NAME}.html"
    final.write_text(html,encoding="utf-8")
    generated.unlink()
    stage.rename(dest)
    print("Ready:",dest/final.name,flush=True)

if __name__=="__main__":
    main()

