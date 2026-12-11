"""Issue #22 test: same GAF, same legacy Java createGo, only the ontology file differs.

  issue22_report.py --gaf GAF --obo go.obo --basic go-basic.obo --obo-dir DIR --basic-dir DIR --outdir OUT

DIR = createGo output built with that ontology (Human_GO_{bp,mf,cc}_{with,no}_GO_iea_UniProt.gmt).
Writes:
  issue22_summary.tsv      per IEA setting x ontology: lines, unique IDs, duplicate IDs in GOALL,
                           duplicates whose copies differ in genes, sets per branch file by namespace
  issue22_duplicates.tsv   every duplicated GO ID: branches it appears in, gene counts per copy
  issue22_membership.tsv   terms built with BOTH ontologies in the same branch file: identical or not
  gaf_obo_mismatch.tsv     GO IDs annotated in the GAF but absent from / obsolete in the ontology
  terms_lost_with_go_basic.tsv  terms that are only in another branch's file (they leave GOALL with go-basic)
"""
import argparse
import csv
from collections import defaultdict
from pathlib import Path

from go_build import BRANCH_NS, parse_obo

BRANCHES = ["bp", "mf", "cc"]
NS_BRANCH = {v: k for k, v in BRANCH_NS.items()}


def read(path):
    out = {}
    with open(path) as fh:
        for line in fh:
            t = line.rstrip("\n").rstrip("\t").split("\t")
            out[t[0].split("%")[-1]] = set(x for x in t[2:] if x)
    return out


def main():
    ap = argparse.ArgumentParser()
    for k in ("gaf", "obo", "basic", "obo_dir", "basic_dir", "outdir"):
        ap.add_argument("--" + k.replace("_", "-"), dest=k, required=True)
    a = ap.parse_args()
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    terms = parse_obo(a.obo)
    ns_of = {t: NS_BRANCH.get(v["namespace"], "other") for t, v in terms.items()}

    summary, dups, memb, lost = [], [], [], []
    for iea in ("no_GO_iea", "with_GO_iea"):
        built = {}
        for label, d in (("go.obo", a.obo_dir), ("go-basic.obo", a.basic_dir)):
            files = {b: read(Path(d) / f"Human_GO_{b}_{iea}_UniProt.gmt") for b in BRANCHES}
            built[label] = files
            where = defaultdict(list)
            for b in BRANCHES:
                for t in files[b]:
                    where[t].append(b)
            lines = sum(len(files[b]) for b in BRANCHES)
            dup_ids = {t: bs for t, bs in where.items() if len(bs) > 1}
            differing = sum(1 for t, bs in dup_ids.items() if len({frozenset(files[b][t]) for b in bs}) > 1)
            row = {"iea": iea, "ontology": label, "goall_lines": lines, "goall_unique_ids": len(where),
                   "goall_duplicate_ids": lines - len(where), "duplicates_with_different_genes": differing}
            for b in BRANCHES:
                kinds = defaultdict(int)
                for t in files[b]:
                    k = ns_of.get(t, "not_in_obo")
                    kinds["own_branch" if k == b else ("not_in_obo" if k == "not_in_obo" else "other_branch")] += 1
                for k in ("own_branch", "other_branch", "not_in_obo"):
                    row[f"{b}_{k}"] = kinds[k]
            summary.append(row)
            if label == "go.obo":
                for t, bs in sorted(dup_ids.items()):
                    dups.append({"iea": iea, "go_id": t, "name": terms.get(t, {}).get("name", ""),
                                 "namespace": ns_of.get(t, "not_in_obo"), "in_files": ",".join(bs),
                                 "genes_per_copy": ",".join(str(len(built[label][b][t])) for b in bs)})
        # terms that leave GOALL entirely with go-basic: foreign-branch terms in a file whose own
        # branch file does not have them (their genes only arrive through a cross-branch link)
        ob = built["go.obo"]
        for b in BRANCHES:
            for t in sorted(ob[b]):
                own = ns_of.get(t)
                if own in BRANCHES and own != b and t not in ob[own]:
                    lost.append({"iea": iea, "go_id": t, "name": terms[t]["name"], "namespace": own,
                                 "only_in_file": b, "genes": len(ob[b][t])})
        for b in BRANCHES:
            o, s = built["go.obo"][b], built["go-basic.obo"][b]
            shared = set(o) & set(s)
            same = sum(1 for t in shared if o[t] == s[t])
            memb.append({"iea": iea, "branch_file": b, "terms_go_obo": len(o), "terms_go_basic": len(s),
                         "only_go_obo": len(set(o) - set(s)), "only_go_basic": len(set(s) - set(o)),
                         "only_go_obo_own_branch": sum(1 for t in set(o) - set(s) if ns_of.get(t) == b),
                         "shared_terms": len(shared), "shared_identical_membership": same,
                         "shared_changed_membership": len(shared) - same})

    # GAF vs ontology release mismatch
    annotated = defaultdict(int)
    with open(a.gaf) as fh:
        for line in fh:
            if not line.startswith("!"):
                t = line.split("\t")
                if len(t) > 4:
                    annotated[t[4]] += 1
    mism = [{"go_id": g, "annotations": n,
             "status": "absent_from_ontology" if g not in terms else "obsolete_in_ontology"}
            for g, n in sorted(annotated.items()) if g not in terms or terms[g]["obsolete"]]

    def write(name, rows):
        if not rows:
            Path(out / name).write_text("")
            return
        with open(out / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, list(rows[0]), delimiter="\t")
            w.writeheader()
            w.writerows(rows)
    write("issue22_summary.tsv", summary)
    write("issue22_duplicates.tsv", dups)
    write("issue22_membership.tsv", memb)
    write("gaf_obo_mismatch.tsv", mism)
    write("terms_lost_with_go_basic.tsv", lost)
    for r in summary:
        print(r)
    for r in memb:
        print(r)
    print("terms lost with go-basic:", {i: sum(1 for x in lost if x["iea"] == i) for i in ("no_GO_iea", "with_GO_iea")})
    print(f"GAF GO IDs absent/obsolete in ontology: {len(mism)} "
          f"({sum(m['annotations'] for m in mism)} annotation lines)")


if __name__ == "__main__":
    main()
