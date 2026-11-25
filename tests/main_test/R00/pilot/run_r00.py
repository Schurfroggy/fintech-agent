"""Execute the frozen R00 conditions serially. A new run never replaces an old one."""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from fetch_r00 import DATA_REV, UP_REV
from run_common import EXP, ROOT, finish, hash_file, json_out, jsonl, offline_env, read_rows, start

FREEZE = EXP / "manifests/r00-v2"
REFERENCE = EXP / "manifests/reference/r00-v2/facts.jsonl"
ARMS = ("R-U", "R-P")
AS_OF = "2024-01-01"

def execute(run, case, arm):
    case_id = case["case_id"]
    work = EXP / "work" / run.name / case_id / arm
    work.parent.mkdir(exist_ok=True, parents=True)
    raw = run / "raw" / case_id / arm
    raw.mkdir(parents=True)
    pdf = (ROOT / case["pdf_path"]).resolve()
    if not pdf.is_relative_to(EXP) or hash_file(pdf) != case["pdf_sha256"]:
        raise ValueError("Frozen PDF identity mismatch")
    args = [".venv/bin/python","-B","local-experiments/src/read_r00.py","--arm",arm,
            "--pdf",str(pdf.relative_to(ROOT)),"--symbol",case["issuer_id"],
            "--out-dir",str(work.relative_to(ROOT))]
    argv = [sys.executable,"-B",str(EXP/"src/read_r00.py"),"--arm",arm,"--pdf",str(pdf),
            "--symbol",case["issuer_id"],"--out-dir",str(work)]
    start_time = time.monotonic()
    try:
        cp = subprocess.run(argv,cwd=work.parent,env=offline_env(work.parent/("tmp-"+arm)),
                            timeout=300,capture_output=True,text=True)
        status = "completed" if cp.returncode == 0 else "failed"
        code = None if cp.returncode == 0 else f"exit_{cp.returncode}"
        logs = cp.stdout + cp.stderr
    except subprocess.TimeoutExpired:
        status, code, logs = "timeout", "wall_clock_300s", "Time limit exceeded"
    elapsed = round((time.monotonic()-start_time)*1000)
    (raw/"execution.log").write_text(logs)
    output = None
    fields = []
    if (work/"result.json").is_file():
        shutil.copyfile(work/"result.json",raw/"result.json")
        output = str((raw/"result.json").relative_to(run))
        result = json.loads((raw/"result.json").read_text())
        fields = result.get("fields")
        if (result.get("arm"), result.get("symbol"), result.get("input_sha256"), result.get("as_of_date"),
                result.get("model_calls")) != (arm,case["issuer_id"],case["pdf_sha256"],AS_OF,0):
            raise ValueError("Raw extraction identity or offline budget mismatch")
        if result["raw_output"]:
            native = (work / result["raw_output"]).resolve()
            if not native.is_relative_to(work) or not native.is_file():
                raise ValueError("Missing native extraction output")
            shutil.copyfile(native,raw/native.name)
        elif result["status"] == "completed":
            raise ValueError("Completed extraction lacks native output")
        if (work / "error.log").is_file():
            shutil.copyfile(work / "error.log", raw / "error.log")
        if status == "completed" and result.get("status") != "completed":
            status = result["status"]
            code = result.get("error_code") or ("native_" + status)
        required = {"statement","concept","period","currency","scope","value","unit","source_id"}
        if not isinstance(fields,list) or any(not required.issubset(row) for row in fields):
            status, code, fields = "invalid_output", "invalid_fields", []
        elif not fields and status == "completed":
            status, code = "partial", "no_fields"
    elif status == "completed":
        status, code = "invalid_output", "missing_result"
    if status not in {"completed","partial"}:
        fields = []
    rec = {"case_id":case_id,"arm_id":arm,"attempt":1,"status":status,
           "input_sha256":case["pdf_sha256"],"result":fields,"evidence":[f["source_id"] for f in fields],
           "raw_output_path":output,"elapsed_ms":elapsed,"error_code":code,
           "native_work_directory":str(work.relative_to(ROOT))}
    return rec, args

def main():
    scripts = ["fetch_r00.py","freeze_r00.py","read_r00.py","score_r00.py","run_r00.py","validate_r00.py"]
    scripts += ["preflight_cn.py","protocol_guards.py"]
    run, manifest = start("R00-pilot",scripts)
    common = {k: manifest[k] for k in ("protocol_version","exp_id","run_id")}
    cases_file = FREEZE / "cases.jsonl"
    frozen = read_rows(cases_file)
    if len(frozen)!=4 or len({c["issuer_id"] for c in frozen})!=4:
        raise ValueError("Expected four distinct frozen dev issuers")
    stamp = json.loads((FREEZE/"freeze.json").read_text())
    if hash_file(EXP/"src/freeze_r00.py") != stamp["freeze_program_sha256"]:
        raise ValueError("Sampling script differs from registration")
    for name, expected in stamp["files_sha256"].items():
        if hash_file(ROOT/name) != expected:
            raise ValueError("Sample or annotation differs from registration: " + name)
    copied = []
    for case in frozen:
        copied.append({**case,"exp_id":"R00-pilot","split":"dev",
                       "sources":[{"path":case["pdf_path"],"sha256":case["pdf_sha256"]}],
                       "applicable_arms":list(ARMS),"input_version":DATA_REV})
    jsonl(run/"cases.jsonl",copied)
    jsonl(run/"requests.jsonl",[])
    order = [(c, arm) for i,c in enumerate(copied) for arm in (ARMS if i%2==0 else ARMS[::-1])]
    frozen_paths = [path for folder in (FREEZE,REFERENCE.parent) for path in folder.rglob("*") if path.is_file()]
    pinned = [file for file in (EXP/"datasets/upstream"/UP_REV).rglob("*") if file.is_file()]
    pinned += [file for file in (EXP/"datasets/finar"/DATA_REV).glob("*") if file.is_file()]
    pinned += list((EXP/"schemas").glob("*.json")) + list((EXP/"configs").rglob("*.json"))
    pinned += [ROOT/"data/canonical/canonical_taxonomy.yaml",ROOT/"schemas/reader_output.schema.json"]
    manifest.update(registration_revision="r00-v2",
                    registration_note="Before any formal prediction, the crosswalk was restricted to fields exposed by both CN exporters and their canonical adapters. Four issuers and their original PDF digests were preserved. The superseded registration and its code are retained.",
                    predecessor_registry="local-experiments/manifests/r00-v1/freeze.json",
                    dataset_version=DATA_REV,baseline_version=UP_REV,fiscal_year=2023,as_of_date=AS_OF,
                    reference_version=str(REFERENCE.relative_to(ROOT)),reference_sha256=hash_file(REFERENCE),
                    frozen_sha256={str(p.relative_to(ROOT)):hash_file(p) for p in sorted(set(frozen_paths+pinned))},
                    execution_order=[{"case_id":c["case_id"],"arm_id":arm} for c,arm in order],
                    entrypoint=".venv/bin/python -B local-experiments/src/run_r00.py")
    json_out(run/"before_extraction.json",manifest)
    preds = []
    for case, arm in order:
        rec, command = execute(run,case,arm)
        manifest["commands"].append(command)
        preds.append({**common,**rec})
        print(case["issuer_id"],arm,rec["status"],len(rec["result"]),flush=True)
        # Append at completion so the preceding attempts survive a process interruption.
        with (run/"predictions.jsonl").open("x" if len(preds)==1 else "a",encoding="utf-8") as f:
            f.write(json.dumps(preds[-1],ensure_ascii=False,allow_nan=False)+"\n")
    if any(hash_file(ROOT/path)!=sha for path,sha in (manifest["frozen_sha256"]|manifest["code_sha256"]).items()):
        raise RuntimeError("A frozen file changed during extraction")
    score_args = ["-B",str(EXP/"src/score_r00.py"),"--run-dir",str(run),"--reference",str(REFERENCE)]
    manifest["commands"].append([".venv/bin/python","-B","local-experiments/src/score_r00.py","--run-dir",
                                 str(run.relative_to(ROOT)),"--reference",str(REFERENCE.relative_to(ROOT))])
    subprocess.run([sys.executable,*score_args],cwd=ROOT,env=offline_env(EXP/"work"/run.name/"score-tmp"),check=True)
    finish(run,manifest)
    from validate_r00 import validate
    print(validate(run),flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
