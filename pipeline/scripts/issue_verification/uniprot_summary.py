"""Summarise run_uniprot_fixture.sh runs: one row per run, from what the fake server saw.

  uniprot_summary.py OUT_ROOT > uniprot_summary.tsv

Columns: run, case, java exit, runtime, /run requests, IDs sent (total / unique), IDs in
the input GMT, input IDs never sent, taxId values sent, status checks, results requests,
requests for job "null", output GMT genes and how many are MAPPED_ values.
"""
import csv
import glob
import json
import os
import sys

root = sys.argv[1]
cases = {r["run_id"]: r for r in csv.DictReader(open(os.path.join(root, "runs.tsv")), delimiter="\t")}
cols = ["run", "tested_sha", "case", "java_exit", "runtime_s", "run_requests", "ids_sent", "ids_sent_unique",
        "input_ids", "input_ids_never_sent", "taxId_values", "status_checks", "results_requests",
        "null_job_requests", "output_gmt", "output_genes", "output_mapped"]
w = csv.writer(sys.stdout, delimiter="\t")
w.writerow(cols)
for d in sorted(glob.glob(os.path.join(root, "UF-*"))):
    rid = os.path.basename(d)
    E = os.path.join(d, "evidence")
    rq = os.path.join(E, "server_requests.jsonl")
    reqs = [json.loads(l) for l in open(rq)] if os.path.exists(rq) else []
    runs = [r for r in reqs if r["req"] == "run"]
    sent = [i for r in runs for i in r["ids"]]
    st = [r for r in reqs if r["req"] == "status"]
    res = [r for r in reqs if r["req"] == "results"]
    inp = set()
    for f in glob.glob(os.path.join(d, "work", "Human_test_*.gmt")):
        pass
    src = os.path.join(d, "work", "Human_test_UniProt.gmt")
    if cases[rid]["case"] == "symbol_taxid":
        src = os.path.join(d, "work", "Human_test_symbol.gmt")
    if os.path.exists(src) and cases[rid]["case"] not in ("bad_args", "missing_gmt", "convert_missing"):
        inp = set(open(src).readline().rstrip("\n").split("\t")[2:])
    outs = sorted(glob.glob(os.path.join(E, "output_*.gmt")))
    genes = mapped = 0
    for f in outs:
        for line in open(f):
            t = line.rstrip("\n").split("\t")[2:]
            genes += len(t)
            mapped += sum(1 for x in t if x.startswith("MAPPED_"))
    ex = open(os.path.join(E, "exit_code")).read().strip() if os.path.exists(os.path.join(E, "exit_code")) else ""
    rt = open(os.path.join(E, "runtime_seconds")).read().strip() if os.path.exists(os.path.join(E, "runtime_seconds")) else ""
    w.writerow([rid, cases[rid]["tested_sha"][:7], cases[rid]["case"], ex, rt, len(runs), len(sent), len(set(sent)),
                len(inp), len(inp - set(sent)) if inp else "", ",".join(sorted({str(r["taxId"]) for r in runs})),
                len(st), len(res), sum(1 for r in st + res if r["job"] == "null"),
                ",".join(os.path.basename(f) for f in outs) or "none", genes, mapped])
