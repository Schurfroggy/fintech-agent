"""Retrieve the original FinVerBench rounded batch displays and their annotations by commit."""
import hashlib
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REV = "8aef2f48befdab5c57cc383a521711fe11c2df98"
DATA = ROOT/"local-experiments/datasets/finverbench"/REV
BASE = "https://raw.githubusercontent.com/SiluPanda/finverification-bench/" + REV + "/"
BATCH = "results/claude_rounded/"
FILES = [BATCH+"sample_index.json", *[BATCH+f"batch_{i:03d}.json" for i in range(11)],
         "src/evaluation/prompts.py","src/evaluation/claude_direct_eval.py","src/evaluation/run_deepinfra_rounded.py",
         "src/benchmark/error_taxonomy.py","src/benchmark/error_injection.py",
         "data/benchmark/benchmark_rounded.json","paper/main.tex"]

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def fetch(name):
    p=DATA/name
    p.parent.mkdir(parents=True,exist_ok=True)
    receipt=p.with_name(p.name+'.source.json')
    if receipt.is_file():
        r=json.loads(receipt.read_bytes())
        if r['url']!=BASE+name or r['sha256']!=sha(p):
            raise RuntimeError('Receipt mismatch: '+name)
        return
    temp=p.with_name(p.name+'.part')
    subprocess.run(['curl','-q','-fsSL','--max-time','240','--retry','2',BASE+name,'-o',str(temp)],check=True)
    if p.exists():
        if sha(temp)!=sha(p):
            raise RuntimeError('Existing artifact differs: '+name)
        temp.unlink()
    else:
        temp.rename(p)
    with receipt.open('x',encoding='utf-8') as f:
        json.dump({'url':BASE+name,'bytes':p.stat().st_size,'sha256':sha(p)},f,indent=2)
        f.write('\n')
    print(name,p.stat().st_size,flush=True)

if __name__=='__main__':
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch,FILES))
