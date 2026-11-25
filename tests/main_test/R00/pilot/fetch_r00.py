"""Acquire the public, pinned inputs for R00. Run with the project Python."""
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = Path(__file__).resolve().parents[1] / "datasets"
DATA_REV = "a75026d0f2302432b7e52463865090f753d02bf6"
UP_REV = "67b5b4609fab507d27fb736978f61e7cfca6d9c4"
HF = "https://huggingface.co/datasets/SAIFS-AiHub/FinAR-Bench/resolve/" + DATA_REV
RAW = "https://raw.githubusercontent.com/ZF-Utokyo/FinReporting/" + UP_REV
ITEMS = [(BASE / "finar" / DATA_REV / name, HF + "/" + name + "?download=true") for name in ("dev.txt", "pdf_data.zip", "README.md")]
UP_FILES = ("CN/export_three_statements_excel_cn.py", "extract_consolidated_statements.py", "extract_statements.py", "llm_cn_verifier.py", "schemas/CN_Schemas.xlsx")
ITEMS += [(BASE / "upstream" / UP_REV / name, RAW + "/" + name) for name in UP_FILES]

def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()

def fetch(item):
    path, url = item
    path.parent.mkdir(parents=True, exist_ok=True)
    receipt = path.with_name(path.name + ".source.json")
    if receipt.exists():
        data = json.loads(receipt.read_text())
        if data["url"] != url or data["sha256"] != sha(path):
            raise ValueError("Source changed " + path.name)
        return
    if path.exists():
        raise FileExistsError(path)
    part = path.with_name(path.name + ".part")
    subprocess.run(["curl", "-q", "-fsSL", "--retry", "2", "--max-time", "240", url, "-o", str(part)], check=True)
    part.rename(path)
    with receipt.open("x") as file:
        json.dump({"url":url, "sha256":sha(path), "bytes":path.stat().st_size},file,indent=2)
        file.write("\n")
    print(path.name, path.stat().st_size, flush=True)

if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch,ITEMS))
