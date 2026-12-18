"""Aim 3.2: run the release checks on real published releases: how often do they raise something,
and is it a real problem?

  false_alarms.py --mirror raw/published --history results/aim2/release_history/release_history.tsv \
                  --hgnc raw/reference/hgnc_complete_set.txt --outdir results/aim3/false_alarms

Each mirrored human release is checked as a full release against the releases before it (as the
check would have run that month). The combined *AllPathways* files only repeat the per-source
files, so they are left out. Every finding is one of:
  baseline   raised in the first mirrored release, which has no checked release before it
  standing   the same check already failed for the same file and source in the release before
             and it did not get clearly worse (a known problem nobody has fixed yet)
  new        not there the month before, or clearly worse (over 1.5 times and 10 more)
`new` is what a maintainer would have to look at each month, so false alarms are counted there.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from release_history import release_date  # noqa: E402
from release_stats import file_key, is_combined  # noqa: E402
from validate_release import validate  # noqa: E402


def linked_release(rel, folder):
    """A folder of links to the per-source symbol, Entrez and UniProt files of a mirrored release."""
    for ns in ("symbol", "entrezgene", "UniProt"):
        for f in (rel / "Human" / ns).rglob("*.gmt"):
            if not is_combined(f.name):
                dest = Path(folder) / "Human" / ns / f.relative_to(rel / "Human" / ns)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(f.resolve(), dest)
    return Path(folder)


def key(r):
    return (r["check"], file_key(Path(str(r["file"])).name), str(r["source"]))


def worse(now, before):
    try:
        now, before = float(now), float(before)
    except (TypeError, ValueError):
        return False
    return now > 1.5 * before and now - before > 10


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mirror", required=True)
    ap.add_argument("--history", required=True)
    ap.add_argument("--hgnc", required=True)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    hist = pd.read_csv(a.history, sep="\t", parse_dates=["date"], low_memory=False)
    rows, per, before = [], [], None
    for rel in sorted((p for p in Path(a.mirror).iterdir() if release_date(p.name)), key=lambda p: release_date(p.name)):
        d = release_date(rel.name)
        with tempfile.TemporaryDirectory() as tmp:
            rep = validate(linked_release(rel, tmp), hgnc=a.hgnc, history=hist[hist["date"] < pd.Timestamp(d)].copy(),
                           date=str(d), full_release=True)
        # content of the Entrez / UniProt files repeats the symbol files; structure and symbols are enough
        rep = rep[~rep["file"].astype(str).str.contains(r"Human/(?:entrezgene|UniProt)/")]
        bad = rep[(rep["status"] == "FAIL") | ((rep["status"] == "WARN") & (rep["check"] != "history_available"))].copy()
        keys = [key(r) for _, r in bad.iterrows()]
        bad.insert(0, "release", rel.name)
        bad["kind"] = ["baseline" if before is None else
                       "new" if k not in before or worse(v, before[k]) else "standing"
                       for k, v in zip(keys, bad["value"])]
        before = dict(zip(keys, bad["value"]))
        rows.append(bad)
        n = bad.groupby(["status", "kind"]).size()
        per.append({"release": rel.name, "date": d, "checks": len(rep),
                    **{f"{s.lower()}_{k}": int(n.get((s, k), 0)) for s in ("FAIL", "WARN") for k in ("baseline", "standing", "new")}})
        print(per[-1], flush=True)
    findings = pd.concat(rows, ignore_index=True)
    findings.to_csv(out / "findings.tsv", sep="\t", index=False)
    pd.DataFrame(per).to_csv(out / "per_release.tsv", sep="\t", index=False)
    by = findings.groupby(["level", "check", "status", "kind"]).size().rename("n").reset_index()
    by.to_csv(out / "by_check.tsv", sep="\t", index=False)
    print(by.to_string(index=False))


if __name__ == "__main__":
    main()
