"""Summarise local release folders into release_history.tsv rows (the format release_history.py
writes for the published archive), e.g. to give the validator a history built from rebuilt
releases.

  release_summary.py --release 2026-08-05=DIR [--release DATE=DIR ...] [--glob '*_symbol.gmt']
                     [--hgnc hgnc_complete_set.txt] --out history.tsv [--append]
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from release_stats import summarise_release  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", action="append", required=True, help="DATE=DIR")
    ap.add_argument("--glob", default="*.gmt")
    ap.add_argument("--hgnc")
    ap.add_argument("--out", required=True)
    ap.add_argument("--append", action="store_true")
    a = ap.parse_args()
    approved = None
    if a.hgnc:
        h = pd.read_csv(a.hgnc, sep="\t", dtype=str, low_memory=False).fillna("")
        approved = set(h.loc[h["status"] == "Approved", "symbol"])
    df = pd.concat([summarise_release(d, date, a.glob, approved) for date, d in
                    (r.split("=", 1) for r in a.release)], ignore_index=True)
    out = Path(a.out)
    if a.append and out.exists():
        df = pd.concat([pd.read_csv(out, sep="\t"), df], ignore_index=True)
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, sep="\t", index=False)
    print(f"{out}: {len(df)} rows")


if __name__ == "__main__":
    main()
