"""Pin FinDVer testmini inputs for the joint calibration required by the protocol."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from run_common import EXP, hash_file, json_out
REV="e8bb237def4ce555a606a45edba22666e31df248"
SOURCE="yilunzhao/FinDVer"
DATA=EXP/"datasets/findver"/REV
RAW=f"https://raw.githubusercontent.com/{SOURCE}/{REV}/"

def obtain(path, url, blob=None):
    path.parent.mkdir(exist_ok=True,parents=True)
    receipt=path.with_name(path.name+".source.json")
    if not path.exists():
        part=path.with_name(path.name+".part")
        subprocess.run(["curl","-q","-fsSL","--retry","2","--max-time","120",url,"-o",str(part)],check=True)
        if blob:
            data=part.read_bytes()
            if hashlib.sha1(b"blob "+str(len(data)).encode()+b"\x00"+data).hexdigest()!=blob:
                raise ValueError("Git object digest mismatch: "+path.name)
        part.rename(path)
    info={"url":url,"revision":REV,"sha256":hash_file(path),"blob":blob}
    if receipt.exists():
        if json.loads(receipt.read_bytes())!=info:
            raise ValueError("Receipt mismatch: "+path.name)
    else:
        json_out(receipt,info)
    return path

def tree():
    path=obtain(DATA/"tree.json",f"https://api.github.com/repos/{SOURCE}/git/trees/{REV}?recursive=1")
    obj=json.loads(path.read_bytes())
    if obj.get("truncated") or obj["sha"]!=REV:
        raise ValueError("Incomplete source tree")
    return {x["path"]:x for x in obj["tree"] if x["type"]=="blob"}

def fetch(name, files):
    from urllib.parse import quote
    if name not in files:
        raise ValueError("Not in author tree: "+name)
    return obtain(DATA/name, RAW+quote(name,safe="/"), files[name]["sha"])

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--files",nargs="*",default=[])
    args=p.parse_args()
    files=tree()
    for name in args.files:
        print(fetch(name,files))
    print([x for x in files if "testmini" in x and x.startswith("data/")][:12])
    print([x for x in files if x.startswith("financial_reports/")][:5])

def sample_cases():
    import random
    records=json.loads((DATA/"data/testmini.json").read_bytes())
    rng=random.Random(42)
    chosen=[]
    candidates={}
    for task in ("ie","numeric"):
        for polarity in (True,False):
            pool=sorted((r for r in records if r["subset"]==task and r["entailment_label"] is polarity),
                        key=lambda r:r["example_id"])
            candidates[f"{task}_{polarity}"]=[r["example_id"] for r in pool]
            chosen.extend(rng.sample(pool,2))
    return candidates,chosen
