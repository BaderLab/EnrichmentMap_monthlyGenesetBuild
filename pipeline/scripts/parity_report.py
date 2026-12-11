"""Legacy vs pipeline parity for GO GMT files built from the SAME GAF + OBO (Aim 1.2).

For each file name present in both directories, compares gene sets keyed by the
normalised term ID (the last %-field of the name, e.g. GO:0006915) and reports:
  sets in each file, sets only in one, identical memberships, full-name and
  description mismatches, and duplicate term IDs (issue #22).

Usage:
  parity_report.py --legacy DIR --pipeline DIR --pattern 'Human_GO_*_UniProt.gmt' --out parity.tsv
Writes parity.tsv (one row per file) and parity_differences.tsv (every differing set).
Exits 1 if any file differs.
"""
import argparse
import csv
import glob
import os
import sys


def read(path):
    """-> (sets keyed by term ID, list of term IDs in file order, {id: (full name, description)})"""
    sets, order, meta = {}, [], {}
    with open(path) as fh:
        for line in fh:
            t = line.rstrip("\n").rstrip("\t").split("\t")
            if len(t) < 2:
                continue
            tid = t[0].split("%")[-1]
            order.append(tid)
            sets.setdefault(tid, set()).update(g for g in t[2:] if g)
            meta.setdefault(tid, (t[0], t[1]))
    return sets, order, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--legacy", required=True)
    ap.add_argument("--pipeline", required=True)
    ap.add_argument("--pattern", default="Human_GO*_UniProt.gmt")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    summary, diffs = [], []
    for lp in sorted(glob.glob(os.path.join(a.legacy, a.pattern))):
        fname = os.path.basename(lp)
        pp = os.path.join(a.pipeline, fname)
        if not os.path.exists(pp):
            summary.append({"file": fname, "note": "missing in pipeline"})
            continue
        ls, lo, lm = read(lp)
        ps, po, pm = read(pp)
        both = set(ls) & set(ps)
        ident = sum(1 for t in both if ls[t] == ps[t])
        name_mismatch = sum(1 for t in both if lm[t] != pm[t])
        for t in sorted(set(ls) | set(ps)):
            if ls.get(t) != ps.get(t):
                l_, p_ = ls.get(t, set()), ps.get(t, set())
                diffs.append({"file": fname, "term": t,
                              "legacy_n": len(l_) if t in ls else "absent",
                              "pipeline_n": len(p_) if t in ps else "absent",
                              "only_legacy": " ".join(sorted(l_ - p_)[:10]),
                              "only_pipeline": " ".join(sorted(p_ - l_)[:10])})
        summary.append({
            "file": fname,
            "legacy_lines": len(lo), "pipeline_lines": len(po),
            "legacy_unique_ids": len(ls), "pipeline_unique_ids": len(ps),
            "legacy_duplicate_ids": len(lo) - len(set(lo)),
            "pipeline_duplicate_ids": len(po) - len(set(po)),
            "only_legacy": len(set(ls) - set(ps)), "only_pipeline": len(set(ps) - set(ls)),
            "identical_membership": ident,
            "identical_pct": round(100 * ident / len(set(ls) | set(ps)), 4) if ls or ps else 100.0,
            "name_or_description_mismatch": name_mismatch,
            "legacy_memberships": sum(len(v) for v in ls.values()),
            "pipeline_memberships": sum(len(v) for v in ps.values()),
        })

    cols = list(summary[0].keys()) if summary else ["file"]
    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(summary)
    dpath = a.out.replace(".tsv", "_differences.tsv")
    with open(dpath, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["file", "term", "legacy_n", "pipeline_n", "only_legacy", "only_pipeline"],
                           delimiter="\t")
        w.writeheader()
        w.writerows(diffs)
    for s in summary:
        print("\t".join(str(s.get(c, "")) for c in cols))
    print(f"{len(diffs)} differing sets -> {dpath}")
    sys.exit(1 if diffs or any("note" in s for s in summary) else 0)


if __name__ == "__main__":
    main()
