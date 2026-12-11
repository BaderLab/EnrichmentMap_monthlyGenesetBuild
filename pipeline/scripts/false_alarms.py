"""Aim 3.2: run the release checks on real published releases to see how often they raise
something, and how much of that is a real problem.

  false_alarms.py --mirror raw/published --history results/aim2/release_history/release_history.tsv \
                  --hgnc raw/reference/hgnc_complete_set.txt --outdir results/aim3/false_alarms

Each mirrored release's Human/symbol folder is checked as a full release against the history
of the releases before it (as the check would have run that month). Findings are sorted into:
  known_real   problems known to be real: GO IDs duplicated across branches (issue #22)
  other        everything else: a false alarm, or a real problem nobody has reported yet
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from release_history import release_date  # noqa: E402
from validate_release import validate  # noqa: E402


def label(row):
    if row["check"] == "unique_ids" and "GO" in str(row["file"]) and "GO:" in str(row["detail"]):
        return "known_real"
    return "other"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mirror", required=True)
    ap.add_argument("--history", required=True)
    ap.add_argument("--hgnc", required=True)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    hist = pd.read_csv(a.history, sep="\t", parse_dates=["date"])
    rows, per = [], []
    for rel in sorted(Path(a.mirror).iterdir(), key=lambda p: release_date(p.name) or pd.Timestamp.min.date()):
        d = release_date(rel.name)
        sym = rel / "Human" / "symbol"
        if not d or not sym.exists():
            continue
        before = hist[hist["date"] < pd.Timestamp(d)]
        rep = validate(sym, hgnc=a.hgnc, history=before if not before.empty else None,
                       date=str(d), full_release=True)
        bad = rep[(rep["status"] == "FAIL") | ((rep["status"] == "WARN") & (rep["check"] != "history_available"))].copy()
        bad["release"] = rel.name
        bad["kind"] = bad.apply(label, axis=1) if not bad.empty else []
        rows.append(bad)
        per.append({"release": rel.name, "date": d, "checks": len(rep),
                    "fail": int((bad["status"] == "FAIL").sum()), "warn": int((bad["status"] == "WARN").sum()),
                    "fail_other": int(((bad["status"] == "FAIL") & (bad["kind"] == "other")).sum()),
                    "warn_other": int(((bad["status"] == "WARN") & (bad["kind"] == "other")).sum()),
                    "would_block": bool((bad["status"] == "FAIL").any())})
        print(per[-1])
    findings = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    findings.to_csv(out / "findings.tsv", sep="\t", index=False)
    summary = pd.DataFrame(per)
    summary.to_csv(out / "per_release.tsv", sep="\t", index=False)
    if not findings.empty:
        by = findings.groupby(["level", "check", "status", "kind"]).size().rename("n").reset_index()
        by.to_csv(out / "by_check.tsv", sep="\t", index=False)
        print(by.to_string(index=False))


if __name__ == "__main__":
    main()
