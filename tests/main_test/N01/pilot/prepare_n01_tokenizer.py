"""Fetch only versioned tokenizer assets for the preregistered offline prompt counter."""
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from protocol_guards import publish_json_once

LOCAL = Path(__file__).resolve().parents[1]
REV = "37561816e66b5b9153b1b64c10968c18c1e6f4a0"
MODEL = "Qwen/Qwen3.8-27B"
DEST = LOCAL / "datasets" / "qwen-tokenizer" / REV
SOURCES = (
    ("https://huggingface.co", []),
    ("https://hf-mirror.com", ["--noproxy", "*"]),
)
FILES = ("chat_template.jinja", "tokenizer.json")

def prepare():
    DEST.mkdir(exist_ok=True, parents=True)
    receipt = DEST / "provenance.json"
    if receipt.exists():
        for name, row in json.loads(receipt.read_text())["files"].items():
            if hashlib.sha256((DEST / name).read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError("A registered tokenizer asset changed")
        return
    with TemporaryDirectory(dir=DEST) as tmp:
        staging = Path(tmp)
        for host, options in SOURCES:
            prefix = ["curl","-q","-fsSL","--connect-timeout","8","--max-time","60", *options]
            url = f"{host}/api/models/{MODEL}/tree/{REV}"
            listing = subprocess.run([*prefix,url],capture_output=True)
            if listing.returncode != 0:
                continue
            objects = {row["path"]: row for row in json.loads(listing.stdout)}
            assets = {}
            for name in FILES:
                url = f"{host}/{MODEL}/resolve/{REV}/{name}"
                path = staging / name
                command = subprocess.run([*prefix,url,"--output",str(path)],capture_output=True)
                if command.returncode:
                    break
                blob = path.read_bytes()
                sha = hashlib.sha256(blob).hexdigest()
                obj = objects[name]
                if "lfs" in obj:
                    ok = sha == obj["lfs"]["oid"]
                else:
                    ok = hashlib.sha1(f"blob {len(blob)}\0".encode()+blob).hexdigest() == obj["oid"]
                if len(blob) != obj["size"] or not ok:
                    raise ValueError("Downloaded asset disagrees with the pinned Git object")
                assets[name] = {"url":url, "sha256":sha,"git_object":obj["oid"],"size":len(blob)}
            if set(assets) == set(FILES):
                for name in FILES:
                    dest = DEST/name
                    if dest.exists() and dest.read_bytes() != (staging/name).read_bytes():
                        raise ValueError("An existing tokenizer asset differs")
                    if not dest.exists():
                        (staging/name).rename(dest)
                publish_json_once(receipt, {"model":MODEL,"revision":REV,"files":assets,
                    "canonical_registry":f"https://huggingface.co/{MODEL}/tree/{REV}"})
                return
    raise RuntimeError("Neither public source supplied the verified tokenizer files")

if __name__ == "__main__":
    prepare()
    print(DEST.relative_to(LOCAL.parent))
