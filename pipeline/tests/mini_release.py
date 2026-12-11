"""A small, made-up release for the Aim 3 tests (and the GitHub Actions run): two human symbol
files with 40 gene sets each, an HGNC table that knows those genes (and some previous symbols),
and six months of history with ~1% changes per month."""
import random
from pathlib import Path

import pandas as pd

GENES = [f"GENE{i}" for i in range(1, 201)]
PREV = {g: f"OLD{g}" for g in GENES[:120]}  # previous symbols, no longer approved
SOURCES = {"Pathways/Human_REACTOME_symbol.gmt": "REACTOME",
           "Pathways/Human_PANTHER_symbol.gmt": "PANTHER"}
N_SETS = 40


def gmt_lines(source, rng, n=N_SETS):
    lines = []
    for i in range(1, n + 1):
        genes = sorted(rng.sample(GENES, rng.randint(15, 40)))
        lines.append(f"set {i}%{source}%{source[:2]}-{i:04d}\tset {i}\t" + "\t".join(genes) + "\n")
    return lines


def write_release(root, seed=0):
    root = Path(root)
    rng = random.Random(seed)
    for rel, src in SOURCES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("".join(gmt_lines(src, rng)))
    return root


def write_hgnc(path):
    rows = [{"hgnc_id": f"HGNC:{i}", "symbol": g, "status": "Approved", "entrez_id": str(1000 + i),
             "ensembl_gene_id": f"ENSG{i:011d}", "prev_symbol": PREV.get(g, ""), "alias_symbol": ""}
            for i, g in enumerate(GENES, 1)]
    pd.DataFrame(rows).to_csv(path, sep="\t", index=False)
    return path


def write_history(path, months=6, seed=0):
    """Six months before the release write_release(seed) makes: the same median sizes, and gene set
    counts that move by one or two sets every month."""
    import statistics
    rel_rng = random.Random(seed)
    medians = {src: statistics.median(len(l.split("\t")) - 2 for l in gmt_lines(src, rel_rng))
               for src in SOURCES.values()}
    rng = random.Random(seed)
    rows = []
    for m in range(months):
        date = pd.Timestamp("2026-01-01") + pd.DateOffset(months=m)
        for rel, src in SOURCES.items():
            n = N_SETS + rng.choice([-2, -1, 1, 2])
            rows.append({"release": date.strftime("%B_%d_%Y"), "date": date, "division": "Pathways",
                         "file": Path(rel).name, "source": src, "lines": n, "unique_ids": n,
                         "duplicate_ids": 0, "median_size": medians[src],
                         "unique_genes": 200, "genes_not_approved_symbol": rng.choice([0, 1])})
    pd.DataFrame(rows).to_csv(path, sep="\t", index=False)
    return path
