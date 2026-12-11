"""Aim 2.1: which identifier mappings fail, why, and did the branch changes help?

Every method maps the SAME pinned input IDs to the SAME target namespace (Entrez Gene).
The input IDs come from real gene sets: the IDs in a source's GMT files, written one per
"probe" gene set (probe subcommand) so the real legacy Java tool can be run on them and
each output row is exactly one ID's mapping.

  probe     GMT files -> probe GMT (one gene set per unique ID)
  evaluate  per-ID calls of every method -> calls TSV, summaries, gene-set impact, audit sample

Methods (whichever are given):
  legacy_master   GenesetTools.jar built from master (production code), UniProt REST
  legacy_branch   GenesetTools.jar built from feature/reena-bugfixes (taxId restriction, batching fixes)
  branch_translate  pipeline/scripts/translate.py (UniProt REST + HGNC previous-symbol rescue,
                  no silent alias guesses, re-ask for omitted IDs)
  bridgedb        BridgeDb web service, Ensembl 111 data (build 2024-10-22), xrefsBatch
  ensembl116      Ensembl 116 release files (UniProt -> ENSG -> Entrez); no symbol lookup in these files

Ground truth = the pinned HGNC complete set: for a UniProt accession, the Entrez IDs of approved
HGNC genes that list it; for a symbol, the approved gene it is (or uniquely was) the symbol of.
Inputs HGNC can't place are reported as "no_ground_truth", never scored.
"""
import argparse
import csv
import gzip
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd
import requests

from common import USER_AGENT, read_gmt, sha256

TARGET = "entrezgene"
SIZE_CUTOFF = 15  # GSEA's default minimum gene set size; the build itself applies no cutoff


# ------------------------------------------------------------------ probe
def probe(gmts, out):
    ids = sorted({g for p in gmts for _, _, gs in read_gmt(p) for g in gs})
    with open(out, "w") as fh:
        for i in ids:
            fh.write(f"PROBE%{i}\tprobe\t{i}\n")
    print(f"{len(ids)} unique IDs from {len(gmts)} files -> {out}")


# ------------------------------------------------------------------ method readers
def read_java(path):
    """Java translate output on a probe GMT -> {id: set(targets)} (absent row = nothing returned)."""
    out = {}
    for name, _d, genes in read_gmt(path):
        out[name.split("%")[-1]] = set(genes)
    return out


def read_translate(path):
    """translate.py <out>.mapping.tsv -> ({id: set}, {id: status}, {id: note})"""
    m, st, notes = {}, {}, {}
    with open(path) as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            m[r["native_id"]] = set(filter(None, r.get(TARGET, "").split("|")))
            st[r["native_id"]] = r["status"]
            notes[r["native_id"]] = r["note"]
    return m, st, notes


def bridgedb(ids, code, cache, species="Human"):
    """-> ({id: set(Entrez)}, set(ids whose request failed)). Cached per input file."""
    cpath = Path(cache)
    if cpath.exists():
        d = json.loads(cpath.read_text())
        return {k: set(v) for k, v in d["calls"].items()}, set(d["errors"])
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    calls, errors = {}, set()
    ids = sorted(ids)
    for i in range(0, len(ids), 200):
        chunk = ids[i:i + 200]
        for attempt in range(3):
            try:
                r = s.post(f"https://webservice.bridgedb.org/{species}/xrefsBatch/{code}",
                           data="\n".join(chunk), headers={"Content-Type": "text/plain"}, timeout=300)
                r.raise_for_status()
                for line in r.text.splitlines():
                    p = line.split("\t")
                    if len(p) >= 3:
                        calls[p[0]] = {x[2:] for x in p[2].split(",") if x.startswith("L:")}
                break
            except requests.RequestException:
                if attempt == 2:
                    errors.update(chunk)
                time.sleep(5 * (attempt + 1))
    cpath.parent.mkdir(parents=True, exist_ok=True)
    cpath.write_text(json.dumps({"calls": {k: sorted(v) for k, v in calls.items()}, "errors": sorted(errors),
                                 "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
    return calls, errors


def ensembl_files(uniprot_tsv, entrez_tsv):
    gene_entrez = defaultdict(set)
    with gzip.open(entrez_tsv, "rt") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            gene_entrez[r["gene_stable_id"]].add(r["xref"])
    acc = defaultdict(set)
    with gzip.open(uniprot_tsv, "rt") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            acc[r["xref"].split("-")[0]] |= gene_entrez.get(r["gene_stable_id"], set())
    return acc


def uniprot_file(dat, ns):
    """UniProt's own per-organism idmapping.dat (cached real data, same release as the REST service).
    uniprot input: accession -> GeneID rows. symbol input: primary Gene_Name -> accessions -> GeneID,
    i.e. the REST route the legacy tool takes (Gene_Name -> UniProtKB, taxId 9606 -> GeneID)."""
    acc_gene, name_acc = defaultdict(set), defaultdict(set)
    with gzip.open(dat, "rt") as fh:
        for line in fh:
            acc, kind, val = line.rstrip("\n").split("\t")
            acc = acc.split("-")[0]
            if kind == "GeneID":
                acc_gene[acc].add(val)
            elif kind == "Gene_Name" and ns == "symbol":
                name_acc[val].add(acc)
    if ns == "uniprot":
        return acc_gene
    return {n: set().union(*(acc_gene.get(a, set()) for a in accs)) for n, accs in name_acc.items()}


# ------------------------------------------------------------------ HGNC classification + truth
def split(v):
    return [x for x in v.split("|") if x]


def hgnc_reference(path, withdrawn_path):
    h = pd.read_csv(path, sep="\t", dtype=str, low_memory=False).fillna("")
    h = h[h["status"] == "Approved"]
    ref = {"by_symbol": {}, "prev": defaultdict(set), "alias": defaultdict(set),
           "uniprot": defaultdict(set), "record": {}}
    for _, r in h.iterrows():
        ref["by_symbol"][r["symbol"]] = r["entrez_id"]
        ref["record"][r["symbol"]] = {k: r[k] for k in ("hgnc_id", "symbol", "entrez_id", "uniprot_ids",
                                                         "prev_symbol", "alias_symbol", "locus_group")}
        for p in split(r["prev_symbol"]):
            ref["prev"][p].add(r["symbol"])
        for a in split(r["alias_symbol"]):
            ref["alias"][a].add(r["symbol"])
        for a in split(r["uniprot_ids"]):
            ref["uniprot"][a].add(r["symbol"])
    w = pd.read_csv(withdrawn_path, sep="\t", dtype=str).fillna("")
    ref["withdrawn"] = set(w["WITHDRAWN_SYMBOL"])
    return ref


def classify(i, ns, ref):
    """-> (input_class, truth set of Entrez IDs or None, HGNC symbol(s) used as reference)"""
    if ns == "uniprot":
        syms = ref["uniprot"].get(i, set())
        ent = {ref["by_symbol"][s] for s in syms if ref["by_symbol"].get(s)}
        if ent:
            return ("in_hgnc_multi_gene" if len(ent) > 1 else "in_hgnc"), ent, "|".join(sorted(syms))
        return "not_in_hgnc", None, ""
    if i in ref["by_symbol"]:
        e = ref["by_symbol"][i]
        return "approved_symbol", ({e} if e else None), i
    cands = ref["prev"].get(i, set()) | ref["alias"].get(i, set())
    if len(cands) > 1:
        return "ambiguous_alias", None, "|".join(sorted(cands))
    if len(cands) == 1:
        s = next(iter(cands))
        kind = "renamed_previous_symbol" if i in ref["prev"] else "unique_alias"
        e = ref["by_symbol"].get(s)
        return kind, ({e} if e else None), s
    if i in ref["withdrawn"]:
        return "withdrawn_symbol", set(), ""
    return "unknown_to_hgnc", None, ""


def correctness(cls, truth, got):
    if cls == "withdrawn_symbol":
        return "correct_unmapped" if not got else "mapped_withdrawn_symbol"
    if cls == "ambiguous_alias":
        if not got:
            return "correct_refused"
        return "guessed_one" if len(got) == 1 else "returned_all_candidates"
    if truth is None:
        return "no_ground_truth"
    if not got:
        return "missed"
    if got == truth:
        return "correct"
    if truth <= got:
        return "correct_plus_extra"
    if got & truth:
        return "partial"
    return "wrong"


# ------------------------------------------------------------------ evaluate
def evaluate(a):
    ref = hgnc_reference(a.hgnc, a.withdrawn)
    ids = sorted({n.split("%")[-1] for n, _d, _g in read_gmt(a.probe)})
    ns = a.input_ns
    methods, versions, unsupported = {}, {}, set()
    errors = defaultdict(set)
    tr_status, tr_notes = {}, {}

    if a.legacy_master:
        methods["legacy_master"] = read_java(a.legacy_master)
        versions["legacy_master"] = f"GenesetTools.jar master {a.master_commit}, UniProt {a.uniprot_release}"
    if a.legacy_branch:
        methods["legacy_branch"] = read_java(a.legacy_branch)
        versions["legacy_branch"] = f"GenesetTools.jar branch {a.branch_commit}, UniProt {a.uniprot_release}"
    if a.translate:
        m, tr_status, tr_notes = read_translate(a.translate)
        methods["branch_translate"] = m
        man = json.loads(Path(a.translate.replace(".mapping.tsv", ".manifest.json")).read_text())
        versions["branch_translate"] = (f"translate.py {a.branch_commit}, UniProt {man.get('uniprot_release')}, "
                                        f"HGNC {a.hgnc_date}")
    if a.uniprot_dat:
        methods["uniprot_file"] = uniprot_file(a.uniprot_dat, ns)
        versions["uniprot_file"] = f"UniProt {a.uniprot_dat_release} HUMAN_9606_idmapping.dat (cached file)"
    code = {"uniprot": "S", "symbol": "H"}[ns]
    m, err = bridgedb(ids, code, Path(a.cache) / f"bridgedb_{a.source}.json")
    methods["bridgedb"] = m
    errors["bridgedb"] = err
    versions["bridgedb"] = "BridgeDb webservice, Ensembl 111 (build 2024-10-22)"
    if ns == "uniprot":
        methods["ensembl116"] = ensembl_files(a.ens_uniprot, a.ens_entrez)
    else:
        methods["ensembl116"] = {}
        unsupported.add("ensembl116")
    versions["ensembl116"] = "Ensembl 116 uniprot.tsv + entrez.tsv files"

    uniprot_based = [k for k in ("legacy_master", "legacy_branch", "branch_translate", "uniprot_file")
                     if k in methods]
    rows = []
    for i in ids:
        cls, truth, refsym = classify(i, ns, ref)
        for meth, calls in methods.items():
            got = calls.get(i, set())
            if meth in unsupported:
                decision, reason, corr = "unsupported", "unsupported_namespace", "not_compared"
            else:
                if meth == "branch_translate" and tr_status.get(i) == "ambiguous":
                    decision = "refused_ambiguous"
                elif not got:
                    decision = "unmapped"
                else:
                    decision = "mapped" if len(got) == 1 else "mapped_multi"
                reason = ""
                if decision in ("unmapped", "refused_ambiguous"):
                    if i in errors.get(meth, ()):
                        reason = "service_error"
                    elif cls == "ambiguous_alias":
                        reason = "ambiguous_alias"
                    elif cls == "withdrawn_symbol":
                        reason = "withdrawn_symbol"
                    elif cls == "renamed_previous_symbol":
                        reason = "renamed_symbol_not_resolved"
                    elif meth in uniprot_based and any(methods[o].get(i) for o in uniprot_based if o != meth):
                        reason = "uniprot_result_omitted_in_this_call"
                    else:
                        reason = "absent_from_method_reference"
                corr = correctness(cls, truth, got)
            rows.append({
                "source": a.source, "species": a.species, "input_id": i, "input_namespace": ns,
                "target_namespace": TARGET, "method": meth, "method_version": versions[meth],
                "candidates": "|".join(sorted(got)), "n_candidates": len(got), "decision": decision,
                "failure_reason": reason, "hgnc_input_class": cls,
                "hgnc_reference": refsym, "hgnc_truth": "|".join(sorted(truth)) if truth else "",
                "correctness": corr,
                "translate_status": tr_status.get(i, "") if meth == "branch_translate" else "",
                "translate_note": tr_notes.get(i, "") if meth == "branch_translate" else "",
            })
    calls = pd.DataFrame(rows)
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    calls.to_csv(out / f"calls_{a.source}.tsv.gz", sep="\t", index=False)

    # --- per-ID summary: coverage and correctness are separate columns
    summ = []
    for meth, g in calls.groupby("method", sort=False):
        n = len(g)
        mapped = g["decision"].isin(["mapped", "mapped_multi"])
        scored = g[~g["correctness"].isin(["no_ground_truth", "not_compared"])]
        summ.append({
            "source": a.source, "method": meth, "method_version": versions[meth], "unique_input_ids": n,
            "supported": "no" if meth in unsupported else "yes",
            "mapped": int(mapped.sum()), "coverage_pct": round(100 * mapped.mean(), 2),
            "mapped_multi": int((g["decision"] == "mapped_multi").sum()),
            "refused_ambiguous": int((g["decision"] == "refused_ambiguous").sum()),
            "ids_with_ground_truth": len(scored),
            "correct_pct_of_truth": round(100 * scored["correctness"].isin(
                ["correct", "correct_unmapped", "correct_refused"]).mean(), 2) if len(scored) else None,
            "wrong_or_guessed": int(scored["correctness"].isin(["wrong", "guessed_one", "partial",
                                                               "mapped_withdrawn_symbol"]).sum()),
            **{f"reason_{k}": v for k, v in Counter(g["failure_reason"][g["failure_reason"] != ""]).items()},
        })
    pd.DataFrame(summ).to_csv(out / f"summary_ids_{a.source}.tsv", sep="\t", index=False)

    # --- gene-set memberships
    lookup = {(r.method, r.input_id): r for r in calls.itertuples()}
    mem = []
    for gmt in a.gmts:
        for name, _d, genes in read_gmt(gmt):
            genes = set(genes)
            row = {"source": a.source, "file": Path(gmt).name, "gene_set": name, "input_members": len(genes)}
            for meth in methods:
                if meth in unsupported:
                    continue
                recs = [lookup[(meth, x)] for x in genes]
                row[f"mapped_{meth}"] = sum(r.decision in ("mapped", "mapped_multi") for r in recs)
                row[f"valid_{meth}"] = sum(r.correctness in ("correct", "correct_plus_extra") for r in recs)
                row[f"invalid_{meth}"] = sum(r.correctness in ("wrong", "guessed_one", "partial",
                                                                "mapped_withdrawn_symbol") for r in recs)
                row[f"out_genes_{meth}"] = len(set().union(*(set(filter(None, r.candidates.split("|")))
                                                             for r in recs))) if recs else 0
            mem.append(row)
    mem = pd.DataFrame(mem)
    mem.to_csv(out / f"membership_{a.source}.tsv.gz", sep="\t", index=False)

    msumm = []
    for meth in methods:
        if meth in unsupported:
            continue
        msumm.append({"source": a.source, "method": meth, "gene_sets": len(mem),
                      "memberships": int(mem["input_members"].sum()),
                      "mapped_memberships": int(mem[f"mapped_{meth}"].sum()),
                      "valid_memberships": int(mem[f"valid_{meth}"].sum()),
                      "invalid_memberships": int(mem[f"invalid_{meth}"].sum()),
                      "sets_with_0_mapped": int((mem[f"mapped_{meth}"] == 0).sum()),
                      f"sets_below_{SIZE_CUTOFF}_out_genes": int((mem[f"out_genes_{meth}"] < SIZE_CUTOFF).sum())})
    pd.DataFrame(msumm).to_csv(out / f"summary_memberships_{a.source}.tsv", sep="\t", index=False)

    # --- examples: legacy production vs branch translate
    if "legacy_master" in methods and "branch_translate" in methods:
        L = calls[calls.method == "legacy_master"].set_index("input_id")
        B = calls[calls.method == "branch_translate"].set_index("input_id")
        both = pd.DataFrame({"legacy": L["candidates"], "branch": B["candidates"],
                             "branch_decision": B["decision"], "branch_note": B["translate_note"],
                             "legacy_reason": L["failure_reason"], "branch_reason": B["failure_reason"],
                             "class": L["hgnc_input_class"], "truth": L["hgnc_truth"],
                             "legacy_correct": L["correctness"], "branch_correct": B["correctness"]})
        lm, bm = both["legacy"] != "", both["branch"] != ""
        both["change"] = "unchanged_mapped"
        both.loc[~lm & bm, "change"] = "newly_rescued"
        both.loc[lm & ~bm, "change"] = "newly_lost"
        both.loc[~lm & ~bm, "change"] = "still_unresolved"
        both.loc[lm & bm & (both["legacy"] != both["branch"]), "change"] = "mapped_differently"
        both.reset_index().to_csv(out / f"paired_{a.source}.tsv", sep="\t", index=False)
        print(both["change"].value_counts().to_string())

        # reproducible audit sample of disagreements against the HGNC record
        dis = both[both["change"] != "unchanged_mapped"].reset_index()
        dis = dis[dis["change"] != "still_unresolved"]
        sample = dis.sample(n=min(a.audit_n, len(dis)), random_state=1) if len(dis) else dis
        audit = []
        for r in sample.itertuples():
            syms = (sorted(ref["uniprot"].get(r.input_id, set())) if ns == "uniprot"
                    else [x for x in classify(r.input_id, ns, ref)[2].split("|") if x])
            recs = [ref["record"][s] for s in syms if s in ref["record"]]
            audit.append({"input_id": r.input_id, "change": r.change, "legacy": r.legacy, "branch": r.branch,
                          "hgnc_records": json.dumps(recs), "hgnc_truth": r.truth,
                          "agrees_with_hgnc": ("legacy" if r.legacy_correct == "correct" else "") +
                          (" branch" if r.branch_correct == "correct" else "")})
        pd.DataFrame(audit).to_csv(out / f"audit_{a.source}.tsv", sep="\t", index=False)

    (out / f"inputs_{a.source}.json").write_text(json.dumps({
        "probe": Path(a.probe).name, "probe_sha256": sha256(a.probe), "unique_ids": len(ids),
        "gmts": {Path(g).name: sha256(g) for g in a.gmts},
        "hgnc_sha256": sha256(a.hgnc), "hgnc_date": a.hgnc_date,
        "versions": versions}, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe")
    p.add_argument("--gmt", nargs="+", required=True)
    p.add_argument("--out", required=True)
    e = sub.add_parser("evaluate")
    e.add_argument("--source", required=True)
    e.add_argument("--species", default="human")
    e.add_argument("--input-ns", choices=["uniprot", "symbol"], required=True)
    e.add_argument("--probe", required=True)
    e.add_argument("--gmts", nargs="+", required=True, help="the source's gene-set GMTs (membership impact)")
    e.add_argument("--legacy-master")
    e.add_argument("--legacy-branch")
    e.add_argument("--translate", help="translate.py <out>.mapping.tsv")
    e.add_argument("--master-commit", default="")
    e.add_argument("--branch-commit", default="")
    e.add_argument("--uniprot-release", default="")
    e.add_argument("--uniprot-dat", help="UniProt HUMAN_9606_idmapping.dat.gz (cached-data comparator)")
    e.add_argument("--uniprot-dat-release", default="")
    e.add_argument("--hgnc", required=True)
    e.add_argument("--hgnc-date", default="")
    e.add_argument("--withdrawn", required=True)
    e.add_argument("--ens-uniprot", required=True)
    e.add_argument("--ens-entrez", required=True)
    e.add_argument("--cache", required=True)
    e.add_argument("--audit-n", type=int, default=20)
    e.add_argument("--outdir", required=True)
    a = ap.parse_args()
    if a.cmd == "probe":
        probe(a.gmt, a.out)
    else:
        evaluate(a)


if __name__ == "__main__":
    main()
