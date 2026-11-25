"""Run the two offline identity checks on the classroom originals."""
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from run_common import EXP, ROOT, PROTO, finish, hash_file, jsonl, offline_env, start, summary_out

def main():
    scripts = ["run_preflight.py","preflight_cn.py","preflight_us.py","validate_preflight.py","protocol_guards.py"]
    run, manifest = start("N00-pre", scripts)
    common = {k: manifest[k] for k in ("protocol_version","exp_id","run_id")}
    pack = ROOT / "annual-reports-10"
    sec = json.loads((pack / "sec-filings.json").read_bytes())["GOOGL"]
    cases = []
    for market, issuer, files in [
        ("CN", "300750", [pack / "reports/300750-CATL-2025.pdf"]),
        ("US", "GOOGL", [pack/"reports"/sec["html_file"], pack/"xbrl"/sec["file"]])]:
        sources = [{"path":str(path.relative_to(ROOT)), "sha256":hash_file(path)} for path in files]
        cases.append({"exp_id":"N00-pre","case_id":f"{issuer}-FY2025","issuer_id":issuer,"stratum":market,
                      "split":"classroom-preflight","sources":sources,"applicable_arms":["Reader"],
                      "input_version":manifest["code_commit"],"fiscal_year":2025})
    jsonl(run / "cases.jsonl",cases)
    jsonl(run / "requests.jsonl",[])
    scores, preds, summary, report_rows = [], [], [], []
    manifest.update(dataset_version=manifest["code_commit"],entrypoint=".venv/bin/python -B local-experiments/src/run_preflight.py",
                    schema_sha256=hash_file(EXP/"schemas/n00-pre.schema.json"),
                    execution_order=[case["case_id"] for case in cases])
    for case in cases:
        key = {**common,"case_id":case["case_id"],"arm_id":"Reader","attempt":1}
        entry = EXP / "src" / ("preflight_" + case["stratum"].lower() + ".py")
        work = EXP / "work" / run.name / case["case_id"] / "Reader"
        raw = run / "raw" / case["case_id"]
        raw.mkdir(parents=True)
        work.parent.mkdir(parents=True,exist_ok=True)
        argv = [sys.executable,"-B",str(entry),"--out-dir",str(work)]
        manifest["commands"].append([".venv/bin/python","-B",str(entry.relative_to(ROOT)),"--out-dir",str(work.relative_to(ROOT))])
        started = time.monotonic()
        try:
            cp = subprocess.run(argv,cwd=work.parent,env=offline_env(work.parent / "tmp"),timeout=300,
                                capture_output=True,text=True)
            logs = cp.stdout + cp.stderr
            code = cp.returncode
        except subprocess.TimeoutExpired:
            logs, code = "Preflight timed out after 300 seconds.",124
        elapsed = round((time.monotonic()-started)*1000)
        (raw / "execution.log").write_text(logs)
        checks = []
        if (work/"checks.json").exists():
            shutil.copyfile(work/"checks.json",raw/"checks.json")
            checks = json.loads((raw/"checks.json").read_bytes())["checks"]
        if not checks:
            checks = [{"id":"execution","passed":False,"detail":f"exit={code}"}]
        result = None
        if (work/"result.json").exists():
            shutil.copyfile(work/"result.json",raw/"result.json")
            result = json.loads((raw/"result.json").read_bytes())
        complete = code == 0 and result is not None and all(x["passed"] for x in checks)
        input_digest = hashlib.sha256(json.dumps(case["sources"],sort_keys=True).encode()).hexdigest()
        pred = {**key,"status":"completed" if complete else "failed","input_sha256":input_digest,
                "result":{"issuer":case["issuer_id"],"reader_status":result["status"]} if result else None,
                "evidence":[str((raw/"checks.json").relative_to(run))] if (raw/"checks.json").exists() else [],
                "raw_output_path":str((raw/"result.json").relative_to(run)) if result else None,
                "elapsed_ms":elapsed,"error_code":None if complete else f"preflight_exit_{code}"}
        preds.append(pred)
        for item in checks:
            n = int(item["passed"])
            scores.append({**key,"metric_id":"check_pass_rate","target_id":item["id"],"score":n,
                           "numerator":n,"denominator":1,"unit":"ratio","status":"scored",
                           "reference_version":manifest["code_commit"],"prediction_ref":"predictions.jsonl#"+case["case_id"],
                           "reason":item["detail"],"manual_review_ref":None})
        n = sum(int(item["passed"]) for item in checks)
        summary.append({**common,"arm_id":"Reader","stratum":case["stratum"],"metric_id":"check_pass_rate",
                        "n_planned":1,"n_attempted":1,"n_completed":int(complete),"n_pending":0,
                        "n_failed":int(not complete),"numerator":n,"denominator":len(checks),"value":n/len(checks),"unit":"ratio"})
        report_rows.append(f"| {case['issuer_id']} | FY2025 | {pred['status']} | {n}/{len(checks)} | {elapsed/1000:.2f} |")
    jsonl(run/"predictions.jsonl",preds)
    jsonl(run/"scores.jsonl",scores)
    summary_out(run/"summary.csv",summary)
    report = [f"# N00-pre 原件与读取身份核验\n\n运行编号 `{run.name}`。固定代码 `{manifest['code_commit']}`。\n",
              "两份课堂财报按规约直接指定。宁德时代以 PDF 封面、股票代码、报告期及三表金额页核对；Alphabet 以同次 SEC 申报的 HTML 和 XML 配对，并将原文锚点与 Reader 的字段核对。两家所用检查项不同。",
              "| 证券代码 | 财年 | 执行状态 | 通过项／检查项 | 耗时（秒） |","|---|---|---|---:|---:|",*report_rows,
              "旧 GOOGL 归档记为 AAPL。此运行使用本地 Alphabet 原件重建读取结果，原件和旧归档指纹见 raw/GOOGL-FY2025/checks.json。每个检查项的判据和证据保存在 scores.jsonl。",
              "模型调用和 token 均为 0。检查覆盖身份、样本证据和输出格式。财报字段准确率另由 R00-pilot 的独立开发集参考值衡量。",
              "在仓库根目录执行 `.venv/bin/python -B local-experiments/src/run_preflight.py` 生成新运行目录。"]
    (run/"report.md").write_text("\n\n".join(report[:2])+"\n\n"+"\n".join(report[2:6])+"\n\n"+"\n\n".join(report[6:])+"\n")
    finish(run,manifest)
    from validate_preflight import validate
    print(validate(run),flush=True)
    return 0 if all(row["status"]=="completed" for row in preds) else 1

if __name__ == "__main__":
    raise SystemExit(main())
