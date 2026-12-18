"""Aims 2.1 / 2.2: how many genes do the published symbol files lose in translation?

  symbol_loss.py --mirror raw/published --hgnc raw/reference/hgnc_complete_set.txt --outdir results/aim2/symbol_loss

For every mirrored release and source, the human protein-coding genes (HGNC) in the Entrez and
UniProt files are compared, gene set by gene set, with the symbol file made from the same source:
  genes_lost    genes that are in no set of the symbol file
  pairs_lost    (gene set, gene) pairs that are missing
Cause for the Entrez-native sources: QueryUniprotREST.java keeps only the last accession UniProt
returns for a gene; see docs/wiki/Modular-Build-and-Change-Tracking.md.
"""
import argparse
from pathlib import Path

import pandas as pd

from release_history import release_date
from release_stats import is_combined
from validate_release import namespace, translation_key

EXAMPLES = ["TP53", "AKT1", "ABL1", "ACTB", "EGFR"]


def read_sets(path):
    sets = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            p = line.rstrip("\r\n").split("\t")
            sets.setdefault(p[0].upper(), set()).update(g for g in p[2:] if g)
    return sets


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mirror", required=True)
    ap.add_argument("--hgnc", required=True)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    h = pd.read_csv(a.hgnc, sep="\t", dtype=str, low_memory=False).fillna("")
    h = h[(h["status"] == "Approved") & (h["locus_group"] == "protein-coding gene")]
    to_symbol = {"entrezgene": dict(zip(h["entrez_id"], h["symbol"])),
                 "uniprot": {u: s for us, s in zip(h["uniprot_ids"], h["symbol"]) for u in us.split("|") if u}}
    rows = []
    for rel in sorted((p for p in Path(a.mirror).iterdir() if release_date(p.name)), key=lambda p: release_date(p.name)):
        groups = {}
        for f in (rel / "Human").rglob("*.gmt"):
            if not is_combined(f.name) and f.stat().st_size:
                groups.setdefault(translation_key(f), {})[namespace(f.name)] = f
        for k, g in sorted(groups.items()):
            if "symbol" not in g:
                continue
            sym = read_sets(g["symbol"])
            for ns in ("entrezgene", "uniprot"):
                if ns not in g:
                    continue
                src = read_sets(g[ns])
                want = {s: {to_symbol[ns][x] for x in src[s] if x in to_symbol[ns]} for s in src.keys() & sym.keys()}
                genes = set().union(*want.values()) if want else set()
                if len(genes) < 20:
                    continue
                kept = set().union(*(sym[s] for s in want))
                pairs = sum(map(len, want.values()))
                lost = sum(len(want[s] - sym[s]) for s in want)
                rows.append({"release": rel.name, "date": release_date(rel.name), "file": k.replace(".gmt", ""),
                             "from": ns, "sets": len(want), "genes": len(genes), "genes_lost": len(genes - kept),
                             "genes_lost_pct": round(100 * len(genes - kept) / len(genes), 2),
                             "pairs": pairs, "pairs_lost_pct": round(100 * lost / pairs, 2),
                             **{f"{e}_sets": f"{sum(e in v for v in want.values())}->"
                                             f"{sum(e in want[s] and e in sym[s] for s in want)}" for e in EXAMPLES}})
        print("done", rel.name, flush=True)
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    df.to_csv(out / "symbol_loss.tsv", sep="\t", index=False)
    print(df[df["genes_lost_pct"] > 5][["release", "file", "from", "genes", "genes_lost", "genes_lost_pct"]].to_string(index=False))


if __name__ == "__main__":
    main()
