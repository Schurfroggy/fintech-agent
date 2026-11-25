"""Freeze the FinVerBench sample, using official displays to audit visibility, without model access."""
import hashlib
import json
import random
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

from fetch_n01 import DATA, REV, BATCH, FILES, ROOT, sha

EXP = ROOT/"local-experiments"
VISIBLE = EXP/"manifests/n01-v1"
REFERENCE = EXP/"manifests/reference/n01-v1"
TABLES = {"INCOME STATEMENT":"income_statement", "BALANCE SHEET":"balance_sheet",
          "CASH FLOW STATEMENT":"cash_flow_statement"}
SPECIAL = {"Property, Plant & Equipment":"property_plant_equipment",
           "Total Liabilities & Equity":"total_liabilities_and_equity",
           "Depreciation & Amortization":"depreciation_amortization",
           "Cash and Equivalents":"cash_and_equivalents"}
NUMBER = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
ROW = re.compile(r"\s+(.+?)\s{2,}("+NUMBER+r")(?:\s+("+NUMBER+r"))?\s*")
STRATA = [("clean",4),("AE",1),("CL",1),("YOY",1),("MR",1)]

def json_bytes(obj, indent=None):
    return (json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=indent)+"\n").encode()

def document(o):
    return json_bytes(o,2)

def lines(rows):
    return b"".join(json_bytes(r) for r in rows)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def paths(base):
    return str(base.relative_to(ROOT))

def publish(files):
    for name, content in files.items():
        if name.exists() and name.read_bytes()!=content:
            raise RuntimeError(f"Refusing to overwrite a different freeze: {paths(name)}")
    for name, content in files.items():
        if not name.exists():
            name.parent.mkdir(parents=True,exist_ok=True)
            with name.open("xb") as f:
                f.write(content)

def parse_display(raw):
    """Retain the exact display plus its lossless numeric coordinates. The first BS number is Current."""
    text=raw.splitlines()
    heading = re.fullmatch(r"(.+) — Financial Statements \(in millions of USD\)",text[0])
    fiscal = re.fullmatch(r"Period: FY(\d{4})",text[1])
    if not heading or not fiscal:
        raise ValueError("Unrecognized original identity / units")
    fiscal_year=int(fiscal[1])
    section = None
    cells = []
    for n,line in enumerate(text[2:],3):
        if line in TABLES:
            section = TABLES[line]
            continue
        if (not line.strip() or set(line.strip()) in ({"="},{"-"})
                or re.fullmatch(r"\s+Current\s+Prior\s*",line)):
            continue
        m=ROW.fullmatch(line)
        if not m or not section:
            raise ValueError("Unrecognized author row: "+line)
        label=m[1]
        concept=SPECIAL.get(label,re.sub(r"[^a-z0-9]+","_",label.lower()).strip("_"))
        for i,val in enumerate(m.groups()[1:]):
            if val is None:
                continue
            prefix=section
            if section=="balance_sheet":
                prefix += (".current_year" if i==0 else ".prior_year")
            elif i:
                raise ValueError("Unexpected second numeric column: "+line)
            cells.append({"id":f"{prefix}.{concept}","statement":section,
                          "period":f"FY{fiscal_year-i}","concept":concept,"label":label,
                          "value":val.replace(",",""),"line":n,"column":"current" if i==0 else "prior"})
    if len({c["id"] for c in cells})!=len(cells) or {c["statement"] for c in cells}!=set(TABLES.values()):
        raise ValueError("Missing statement or duplicate source coordinates")
    return {"company":heading[1],"period":f"FY{fiscal_year}","units":"USD million","formatted_statements":raw,"cells":cells}

def visible_check(doc, clean, gold):
    """Compare every displayed numeric cell against the matched original clean case before sampling."""
    def vals(x):
        return {c["id"]:Decimal(c["value"]) for c in x["cells"]}
    a,b=vals(clean),vals(doc)
    if a.keys()!=b.keys() or (clean["company"],clean["period"])!=(doc["company"],doc["period"]):
        raise ValueError("Incompatible paired display")
    changed=sorted(k for k in a if a[k]!=b[k])
    loc=gold["error_location"]
    if not gold["has_error"]:
        if changed or loc is not None:
            raise ValueError("Invalid clean case")
        return {"eligible":True,"reason":"clean_reference","changed_cells":[]}
    if loc not in b and not changed:
        return {"eligible":False,"reason":"target_not_displayed_and_numeric_display_identical_to_clean",
                "changed_cells":[]}
    if changed != [loc]:
        raise ValueError(f"Ambiguous visible case {loc}, changes={changed}")
    # The rounded release retains the old unrounded annotation. Confirm its number agrees
    # within 0.5 reporting unit, so the display itself provides the observed target value.
    if abs(b[loc]-Decimal(str(gold["modified_value"])))>Decimal("0.5"):
        raise ValueError("Target diverges from disclosed rounding: "+loc)
    return {"eligible":True,"reason":"target_in_table_and_changed_relative_to_clean",
            "changed_cells":changed,"clean_display_value":str(a[loc]),"rounded_display_value":str(b[loc])}

def load_official():
    index=json.loads((DATA/BATCH/"sample_index.json").read_text())
    full=json.loads((DATA/"data/benchmark/benchmark_rounded.json").read_text())
    batches = {}
    locations = {}
    for i in range(11):
        source=BATCH+f"batch_{i:03}.json"
        for pos,item in enumerate(json.loads((DATA/source).read_bytes())):
            ident=item["instance_id"]
            if ident in batches: raise ValueError("Duplicated batch record")
            batches[ident]=item
            locations[ident]={"source_file":paths(DATA/source),"source_record_index":pos}
    if len(index)!=108 or len(batches)!=108 or len(full)!=108:
        raise ValueError("Expected 108 in each official representation")
    if {r['instance_id']:r for r in full}!=batches:
        raise ValueError("Released batch data diverge from rounded benchmark")
    if {r['instance_id']:r['ground_truth'] for r in index}!={k:v['ground_truth'] for k,v in batches.items()}:
        raise ValueError("Released index and batch annotations diverge")
    return batches,locations

def main():
    registered = {}
    for name in FILES:
        path=DATA/name
        receipt=json.loads(path.with_name(path.name+'.source.json').read_text())
        if sha(path)!=receipt["sha256"]:
            raise RuntimeError("Download hash mismatch: "+name)
        registered[name]=receipt
    records, locations=load_official()
    parsed={k:parse_display(r["formatted_statements"]) for k,r in records.items()}
    pools={s:[] for s,_ in STRATA}
    audit=[]
    for ident in sorted(records):
        r=records[ident]; gold=r["ground_truth"]
        clean_id=ident.split("__")[0]+"__clean"
        out=visible_check(parsed[ident],parsed[clean_id],gold)
        s=gold["error_category"] or "clean"
        scope={"instance_id":ident,"clean_instance_id":clean_id,"stratum":s,"has_error":gold["has_error"],
               "target_id":gold["error_location"],"source_rounded_flag":r["_rounded"],
               "raw_reference_sha256":digest(r["formatted_statements"].encode()),**locations[ident],**out}
        audit.append(scope)
        if out["eligible"]:
            pools[s].append(ident)
    exclusions=[r for r in audit if not r["eligible"]]
    if [len(pools[s]) for s,_ in STRATA]!=[43,16,24,15,7] or len(exclusions)!=3:
        raise RuntimeError("Visibility profile differs from pinned diagnostic sample")
    rng=random.Random(42)
    chosen={s:rng.sample(pools[s],n) for s,n in STRATA}
    # Stable opaque labels are computed from the visible text, not from author IDs that encode errors.
    alias={i:"n01-"+digest(parsed[i]["formatted_statements"].encode())[:16] for s,_ in STRATA for i in chosen[s]}
    selected=[i for s,_ in STRATA for i in chosen[s]]
    if len(set(alias.values()))!=len(selected): raise ValueError("Opaque ID collision")
    calibration=[alias[chosen["clean"][0]],alias[chosen["AE"][0]]]
    files={}
    cases=[]
    facts=[]
    audited={r["instance_id"]:r for r in audit}
    for orig in selected:
        v=parsed[orig]; gold=records[orig]["ground_truth"]
        case_id=alias[orig]
        p=VISIBLE/"visible"/f"{case_id}.json"
        files[p]=document(v)
        company=orig.split("__")[0]
        common={"case_id":case_id,"issuer_id":company}
        cases.append({**common,"exp_id":"N01-pilot","split":"authors_rounded_diagnostic",
                      "stratum":"rounded_display","period":v["period"],"applicable_arms":["N-E","N-L","N-H"],
                      "input_version":REV,"visible_path":paths(p),"visible_sha256":digest(files[p]),
                      "sources":[{"path":paths(p),"sha256":digest(files[p])}]})
        facts.append({**common,"instance_id":orig,"target_id":gold["error_location"],**gold,
                      "rounded_display_value":audited[orig].get("rounded_display_value"),
                      "clean_display_value":audited[orig].get("clean_display_value"),
                      "source":locations[orig],"reference_version":"n01-v1"})
    files[VISIBLE/"cases.jsonl"]=lines(cases)
    files[REFERENCE/"facts.jsonl"]=lines(facts)
    files[REFERENCE/"visibility.jsonl"]=lines(audit)
    files[REFERENCE/"sampling.json"]=document({
        "source_revision":REV,"seed":42,"order":"Python unicode sorted(instance_id); one shared random.Random(42)",
        "stratum_order":[s for s,_ in STRATA],"candidate_order_by_stratum":pools,"chosen":chosen,
        "excluded":exclusions,"calibration":calibration,
        "calibration_rule":"First sampled clean and first sampled arithmetic case before other methods run.",
        "author_id_to_case_id":alias,"blinding":"Only content of opaque visible/*.json is passed to a method."})
    files[VISIBLE/"freeze.json"]=document({
        "registration":"n01-v1","dataset_revision":REV,"data_url":"https://github.com/SiluPanda/finverification-bench/tree/"+REV,
        "download_sha256":registered,"freeze_program_sha256":sha(Path(__file__)),
        "eligibility_counts":{s:len(pools[s]) for s,_ in STRATA},"audited":len(audit),"excluded":len(exclusions),
        "calibration_case_ids":calibration,"case_count":len(cases),
        "files_sha256":{paths(p):digest(v) for p,v in files.items()}})
    publish(files)
    print("audited",len(audit),"excluded",len(exclusions),"selected",len(cases),"calibration",*calibration)

if __name__=="__main__":
    main()
