"""Freeze future formal sample IDs offline; never run a formal prediction."""
from collections import Counter, defaultdict
import hashlib
import json
import random
import re

from online_common import ROOT, LOCAL, DESIGN, dump, digest, jsonl, rows
import freeze_n01 as ndata


def freeze_n(dest):
    spec = next(e for e in DESIGN["experiments"] if e["id"] == "N01")["sampling_spec"]
    old = rows(ROOT / spec["eligibility_manifest"])
    official, locations = ndata.load_official()
    parsed = {k: ndata.parse_display(v["formatted_statements"]) for k, v in official.items()}
    pools = {s: [] for s in spec["strata_quotas"]}
    excluded = set(spec["excluded_issuers"])
    for rec in sorted(old, key=lambda r: r["instance_id"]):
        ident = rec["instance_id"]
        observed = ndata.visible_check(parsed[ident], parsed[rec["clean_instance_id"]], official[ident]["ground_truth"])
        assert observed["eligible"] == rec["eligible"]
        if rec["eligible"] and ident.split("__")[0] not in excluded:
            pools[rec["stratum"]].append(ident)
    assert {s: len(v) for s, v in pools.items()} == spec["candidate_counts"]
    rng = random.Random(42)
    chosen = {s: rng.sample(pools[s], n) for s, n in spec["strata_quotas"].items()}
    visible = dest / "N01/visible"
    visible.mkdir(parents=True)
    cases, references = [], []
    sources = set()
    for b in range(3):
        for s, n in spec["per_batch_quotas"].items():
            for ident in chosen[s][b*n:(b+1)*n]:
                v = parsed[ident]
                cid = "n01-" + hashlib.sha256(v["formatted_statements"].encode()).hexdigest()[:16]
                p = visible / (cid + ".json")
                dump(p, v)
                issuer = ident.split("__")[0]
                cases.append({"case_id": cid, "issuer_id": issuer, "batch": b + 1,
                              "split": "authors_rounded_diagnostic", "stratum": "rounded_display",
                              "visible_path": str(p.relative_to(ROOT)), "visible_sha256": digest(p)})
                references.append({"case_id": cid, "issuer_id": issuer, "instance_id": ident,
                                   "stratum": s, **official[ident]["ground_truth"], "source": locations[ident]})
                sources.add(locations[ident]["source_file"])
    assert len(cases) == len({r["case_id"] for r in cases}) == 60
    assert not ({r["issuer_id"] for r in cases} & excluded)
    jsonl(dest / "N01/cases.jsonl", cases)
    jsonl(dest / "N01/reference.jsonl", references)
    dump(dest / "N01/sampling.json", {"seed": 42, "candidates": pools, "chosen": chosen,
                                      "excluded_issuers": sorted(excluded), "prediction_started": False})
    return {"cases": 60, "companies": len({r["issuer_id"] for r in cases}),
            "strata": dict(Counter(r["stratum"] for r in references)),
            "source_sha256": {p: digest(ROOT / p) for p in sorted(sources)}}


def freeze_e(dest):
    base = LOCAL / "full-datasets/findver/e8bb237def4ce555a606a45edba22666e31df248"
    spec = next(e for e in DESIGN["experiments"] if e["id"] == "E01")["sampling_spec"]
    tests = json.loads((base / "data/test.json").read_text())
    development = json.loads((base / "data/testmini.json").read_text())
    reports = {}

    def report(name):
        if name not in reports:
            reports[name] = json.loads((base / "financial_reports" / name).read_text())
        return reports[name]

    def cik(row):
        match = re.search(r"/data/(\d+)/", report(row["report"])["url"])
        assert match
        return str(int(match[1]))

    excluded = {cik(r) for r in development}
    pools = {s: defaultdict(list) for s in spec["strata_quotas"]}
    for row in sorted(tests, key=lambda r: r["example_id"]):
        if row["subset"] not in {"ie", "numeric"} or cik(row) in excluded:
            continue
        assert type(row["entailment_label"]) is bool
        s = row["subset"] + ("_true" if row["entailment_label"] else "_false")
        pools[s][cik(row)].append(row)
    assert {s: sum(map(len, p.values())) for s, p in pools.items()} == spec["candidate_counts"]
    rng = random.Random(42)
    choices = {s: sorted(p) for s, p in pools.items()}
    for ids in choices.values():
        rng.shuffle(ids)
    slots = [(s, i) for s, n in spec["strata_quotas"].items() for i in range(n)]
    owner = {}

    def assign(slot, seen):
        for company in choices[slot[0]]:
            if company in seen:
                continue
            seen.add(company)
            if company not in owner or assign(owner[company], seen):
                owner[company] = slot
                return True
        return False

    for slot in slots:
        assert assign(slot, set()), "Cannot satisfy distinct-company quotas"
    allocation = {slot: company for company, slot in owner.items()}
    cases, references, ablation = [], [], []
    visible = dest / "E01/visible"
    visible.mkdir(parents=True)
    source_files = {base / "data/test.json", base / "data/testmini.json"}
    for slot in slots:
        s, index = slot
        company = allocation[slot]
        row = rng.choice(pools[s][company])
        native = report(row["report"])
        docs = [{"id": f'C{unit["id"]}', "source_id": unit["id"], "text": unit["context"], "type": unit["type"]}
                for unit in native["context"] if unit["context"].strip()]
        assert len({d["id"] for d in docs}) == len(docs)
        cid = row["example_id"]
        p = visible / (cid + ".json")
        dump(p, {"claim": row["statement"], "report": row["report"], "source_url": native["url"], "documents": docs})
        cases.append({"case_id": cid, "issuer_id": company, "batch": index // 10 + 1,
                      "kind": row["subset"], "split": "test", "visible_path": str(p.relative_to(ROOT)), "visible_sha256": digest(p)})
        references.append({"case_id": cid, "issuer_id": company, "stratum": s,
                           "label": "entailed" if row["entailment_label"] else "refuted",
                           "relevant_context": row["relevant_context"], "report": row["report"]})
        source_files.add(base / "financial_reports" / row["report"])
    selected_by_id = {r["case_id"]: r for r in references}
    for batch in (1, 2, 3):
        for s in pools:
            eligible = sorted(c["case_id"] for c in cases if c["batch"] == batch and selected_by_id[c["case_id"]]["stratum"] == s)
            ablation.extend({"case_id": cid, "batch": batch, "stratum": s} for cid in rng.sample(eligible, 2))
    assert len(cases) == len({c["issuer_id"] for c in cases}) == 120
    assert len(ablation) == len({c["case_id"] for c in ablation}) == 24
    jsonl(dest / "E01/cases.jsonl", cases)
    jsonl(dest / "E01/reference.jsonl", references)
    jsonl(dest / "E01/E08-preselected.jsonl", ablation)
    dump(dest / "E01/sampling.json", {"seed": 42, "excluded_development_ciks": sorted(excluded),
                                      "candidate_ids": {s: {c: [r["example_id"] for r in rr] for c, rr in p.items()} for s, p in pools.items()},
                                      "algorithm": "Seeded company lists, augmenting-path quota matching, seeded within-company selection; no predictions inspected",
                                      "prediction_started": False})
    source_files.update(base / "financial_reports" / name for name in reports)
    return {"cases": 120, "companies": 120, "ablation_cases": 24,
            "strata": dict(Counter(r["stratum"] for r in references)),
            "source_sha256": {str(p.relative_to(ROOT)): digest(p) for p in sorted(source_files)}}


def freeze(dest):
    dest.mkdir()
    result = {"N01": freeze_n(dest), "E01": freeze_e(dest), "prediction_started": False}
    result["files_sha256"] = {str(p.relative_to(ROOT)): digest(p) for p in sorted(dest.rglob("*")) if p.is_file()}
    dump(dest / "freeze.json", result)
    return result
