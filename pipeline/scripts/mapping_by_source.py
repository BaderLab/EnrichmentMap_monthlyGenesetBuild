"""Aim 2.1, per source: map every source's native identifiers with the four methods and report
coverage, one-to-many and agreement with HGNC, per method and source.

  mapping_by_source.py --hgnc ... --ens-entrez ... --ens-uniprot ... --raw raw --repo .. \
                       [--month 2026-11] --cache raw/mapping_cache --outdir results/aim2/mapping_by_source
                       [--published DIR]   # native-ID GMTs of the static sources not in git

Native IDs, from the files the build reads:
  UniProt   GO (GAF), Panther and PathBank (BioPAX), Reactome (BioPAX, if downloaded),
            NCI-Nature (static BioPAX); HumanCyc and DrugBank from --published UniProt GMTs
  Entrez    WikiPathways and PFOCR (GMT), HPO (annotations), IOB (static BioPAX);
            NetPath and the MSigDB collections from --published entrezgene GMTs
  symbol    KEGG (static GMT)

UniProt and symbol IDs are mapped to Entrez (truth: HGNC's UniProt / previous-symbol links);
Entrez IDs to HGNC symbols (truth: HGNC's Entrez column). For Entrez IDs there is no "legacy"
row: the build's one-step GeneID -> Gene_Name request is rejected by UniProt; "uniprot_2step"
(GeneID -> UniProtKB -> Gene_Name) is the closest UniProt route that works. Panther and PathBank cover many species,
so UniProt IDs are first cut to the human ones (in HGNC or the Ensembl human release); the number
left out is reported.
"""
import argparse
import csv
import gzip
import io
import re
import tarfile
import zipfile
from collections import defaultdict
from pathlib import Path

import pandas as pd

import mapping_benchmark as mb
import translate
from common import open_text, read_gmt
from plotstyle import SERIES, plt

UNIPROT_XREF = re.compile(
    r'<bp:id[^>]*>([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})(?:-\d+)?</bp:id>\s*'
    r'<bp:db[^>]*>\s*uniprot[^<]*</bp:db>|'
    r'<bp:db[^>]*>\s*uniprot[^<]*</bp:db>\s*<bp:id[^>]*>([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})(?:-\d+)?</bp:id>',
    re.I)
ENTREZ_XREF = re.compile(r'(?:Entrez[^"]*|NCBI[^"]*)">\s*<bp:id[^>]*>(\d+)<', re.I)


# ------------------------------------------------------------------ native IDs per source
def uniprot_ids(text):
    return {a or b for a, b in UNIPROT_XREF.findall(text)}


def biopax_texts(path):
    """Yield the text of every .owl in a BioPAX download (plain, gzip, tar.gz or zip)."""
    data = Path(path).read_bytes()
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if n.endswith(".owl"):
                    yield z.read(n).decode(errors="replace")
        return
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
        try:
            with tarfile.open(fileobj=io.BytesIO(data)) as t:
                for m in t.getmembers():
                    if m.isfile() and m.name.endswith(".owl"):
                        yield t.extractfile(m).read().decode(errors="replace")
            return
        except tarfile.ReadError:
            pass
    yield data.decode(errors="replace")


def from_biopax(path):
    out = set()
    for txt in biopax_texts(path):
        out |= uniprot_ids(txt)
    return out


def gmt_genes(path):
    return {g for _, _, gs in read_gmt(path) for g in gs}


def gaf_uniprot(path):
    accs = set()
    with open_text(path) as fh:
        for line in fh:
            t = line.split("\t")
            if not line.startswith("!") and len(t) > 1 and t[0] == "UniProtKB":
                accs.add(t[1].split("-")[0])
    return accs


def hpo_entrez(path):
    with open_text(path) as fh:
        rows = csv.reader(fh, delimiter="\t")
        head = next(rows)
        col = head.index("ncbi_gene_id") if "ncbi_gene_id" in head else 0
        return {r[col].replace("NCBIGene:", "") for r in rows if len(r) > col and r[col]}


def latest(raw, source, fname, month=None):
    """raw/<source>/<month>/<fname>; without --month the newest month that has the file."""
    if month:
        return raw / source / month / fname
    found = sorted((raw / source).glob(f"*/{fname}"))
    return found[-1] if found else raw / source / "none" / fname


def native_ids(a):
    raw, m, repo = Path(a.raw), a.month, Path(a.repo)
    src = {}

    def add(name, kind, fn, path):
        if Path(path).exists():
            ids = fn(path)
            if ids:
                src[name] = (kind, ids)
                print(f"{name}: {len(ids):,} {kind} IDs")
        else:
            print(f"{name}: {path} not found - skipped")

    add("GO", "uniprot", gaf_uniprot, latest(raw, "GO_human", "gaf.download", m))
    add("Panther", "uniprot", from_biopax, latest(raw, "Panther", "biopax.download", m))
    add("PathBank", "uniprot", from_biopax, latest(raw, "PathBank", "biopax.download", m))
    add("Reactome", "uniprot", from_biopax, latest(raw, "Reactome", "biopax.download", m))
    add("NCI_Nature", "uniprot", from_biopax, repo / "GeneSetTools/staticSrcFiles/NCI/NCI-Nature_Curated.bp3.owl.gz")
    add("WikiPathways", "entrez", gmt_genes, latest(raw, "WikiPathways", "gmt.download", m))
    add("PFOCR", "entrez", gmt_genes, latest(raw, "PFOCR", "gmt.download", m))
    add("HPO", "entrez", hpo_entrez, latest(raw, "HPO", "annotations.download", m))
    iob = repo / "GeneSetTools/staticSrcFiles/IOB"
    if iob.exists():
        ids = set()
        for f in iob.glob("*.owl"):
            ids |= set(ENTREZ_XREF.findall(f.read_text(errors="replace")))
        if ids:
            src["IOB"] = ("entrez", ids)
    add("KEGG", "symbol", gmt_genes, repo / "GeneSetTools/staticSrcFiles/KEGG/July2011_Human_KEGG_symbol.gmt")
    if a.published:  # static sources only on the build server: their published native-ID files
        for f in sorted(Path(a.published).glob("*.gmt")):
            name, kind = f.stem.rsplit("__", 1) if "__" in f.stem else (f.stem, "")
            if kind in ("uniprot", "entrez"):
                add(name, kind, gmt_genes, f)
    return src


# ------------------------------------------------------------------ Entrez -> symbol
def gprofiler_to(ids, target):
    out = defaultdict(set)
    for c in mb.chunks(ids, 2000):
        r = mb.S.post("https://biit.cs.ut.ee/gprofiler/api/convert/convert/", timeout=300,
                      json={"organism": "hsapiens", "target": target, "query": c, "numeric_ns": "ENTREZGENE_ACC"})
        r.raise_for_status()
        for row in r.json()["result"]:
            if row.get("name") not in (None, "None", "N/A"):
                out[row["incoming"]].add(row["name"])
    return out


def bridgedb_symbol(ids):
    out = defaultdict(set)
    for c in mb.chunks(ids, 200):
        r = mb.S.post("https://webservice.bridgedb.org/Human/xrefsBatch/L", data="\n".join(c),
                      headers={"Content-Type": "text/plain"}, timeout=300)
        r.raise_for_status()
        for line in r.text.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                for x in parts[2].split(","):
                    if x.startswith("H:"):
                        out[parts[0]].add(x[2:])
    return out


def uniprot_2step_symbol(ids):
    """UniProt ID mapping in two steps, GeneID -> UniProtKB -> Gene_Name.

    Not what the legacy build does: GenesetTools asks UniProt for GeneID -> Gene_Name (and
    GeneID -> Ensembl) in one job, and UniProt rejects both combinations as invalid (checked
    11 Dec 2026), so for Entrez-native sources the legacy route returns nothing. This is the
    closest working UniProt route."""
    acc = defaultdict(set)
    for c in mb.chunks(ids, 5000):
        for k, v in mb.uniprot_job(c, "GeneID", "UniProtKB", tax="9606").items():
            acc[k] |= v
    accs = sorted(set().union(*acc.values())) if acc else []
    names = defaultdict(set)
    for c in mb.chunks(accs, 5000):
        for k, v in mb.uniprot_job(c, "UniProtKB_AC-ID", "Gene_Name").items():
            names[k] |= v
    return {e: set().union(*(names.get(x, set()) for x in xs)) for e, xs in acc.items()}


def ensembl_entrez_symbol(ens_entrez, h, ids):
    """Ensembl release file: Entrez -> Ensembl gene -> HGNC symbol (Ensembl's own HGNC link via HGNC file)."""
    ens_sym = defaultdict(set)
    for e, s in zip(h["ensembl_gene_id"], h["symbol"]):
        if e:
            ens_sym[e].add(s)
    out = defaultdict(set)
    ids = set(ids)
    with gzip.open(ens_entrez, "rt") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r["xref"] in ids:
                out[r["xref"]] |= ens_sym.get(r["gene_stable_id"], set())
    return out


# ------------------------------------------------------------------ scoring
def score(name, kind, ids, calls, truth, human=None):
    rows = []
    q = sorted(ids & human) if human is not None else sorted(ids)
    with_truth = [x for x in q if x in truth]
    for m, c in calls.items():
        mapped = [x for x in q if c.get(x)]
        rows.append({
            "source": name, "id_type": kind, "method": m, "n_native": len(ids),
            "n_query": len(q), "n_not_human": len(ids) - len(q) if human is not None else 0,
            "coverage_pct": round(100 * len(mapped) / max(len(q), 1), 2),
            "one_to_many_pct": round(100 * sum(len(c[x]) > 1 for x in mapped) / max(len(mapped), 1), 2),
            "n_with_truth": len(with_truth),
            "accuracy_pct": round(100 * sum(c.get(x, set()) == truth[x] for x in with_truth) / max(len(with_truth), 1), 2),
        })
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hgnc", required=True)
    ap.add_argument("--ens-entrez", required=True)
    ap.add_argument("--ens-uniprot", required=True)
    ap.add_argument("--raw", default="raw")
    ap.add_argument("--repo", default="..")
    ap.add_argument("--month", help="use raw/<source>/<month>; default: each source's newest download")
    ap.add_argument("--published")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)

    h = mb.load_hgnc(a.hgnc)
    src = native_ids(a)

    # UniProt -> Entrez, all sources' human accessions in one query per method
    u_truth = mb.uniprot_truth(h)
    ens_u = defaultdict(set)
    with gzip.open(a.ens_uniprot, "rt") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            ens_u[r["xref"].split("-")[0]].add(r["gene_stable_id"])
    human = set(u_truth) | set(ens_u)
    all_u = sorted(set().union(*(ids for k, ids in src.values() if k == "uniprot")) & human)
    u_calls = {
        "legacy": mb.cached(a.cache, "bysource_uniprot_legacy", lambda: mb.legacy_uniprot(all_u)),
        "bridgedb": mb.cached(a.cache, "bysource_uniprot_bridgedb", lambda: mb.bridgedb(all_u, "S")),
        "ensembl": mb.ensembl_uniprot(a.ens_uniprot, a.ens_entrez, all_u),
        "gprofiler": mb.cached(a.cache, "bysource_uniprot_gprofiler", lambda: mb.gprofiler(all_u)),
    }

    # Entrez -> HGNC symbol
    e_truth = {e: {s} for e, s in zip(h["entrez_id"], h["symbol"]) if e}
    all_e = sorted(set().union(*(ids for k, ids in src.values() if k == "entrez")))
    e_calls = {
        "uniprot_2step": mb.cached(a.cache, "bysource_entrez_legacy", lambda: uniprot_2step_symbol(all_e)),
        "bridgedb": mb.cached(a.cache, "bysource_entrez_bridgedb", lambda: bridgedb_symbol(all_e)),
        "ensembl": ensembl_entrez_symbol(a.ens_entrez, h, all_e),
        "gprofiler": mb.cached(a.cache, "bysource_entrez_gprofiler", lambda: gprofiler_to(all_e, "HGNC")),
    }

    # symbol -> Entrez (KEGG): truth = approved symbol's Entrez, or the one gene a previous symbol now is
    s_truth = {s: {e} for s, e in zip(h["symbol"], h["entrez_id"]) if e}
    prev = defaultdict(set)
    for s, ps, e in zip(h["symbol"], h["prev_symbol"], h["entrez_id"]):
        for p in filter(None, ps.split("|")):
            if e:
                prev[p].add(e)
    for p, es in prev.items():
        if p not in s_truth and len(es) == 1:
            s_truth[p] = es
    all_s = sorted(set().union(*(ids for k, ids in src.values() if k == "symbol")))
    s_calls = {
        "legacy": mb.cached(a.cache, "bysource_symbol_legacy", lambda: mb.legacy_symbol(all_s)),
        "bridgedb": mb.cached(a.cache, "bysource_symbol_bridgedb", lambda: mb.bridgedb(all_s, "H")),
        "gprofiler": mb.cached(a.cache, "bysource_symbol_gprofiler", lambda: mb.gprofiler(all_s)),
        "adopted": mb.cached(a.cache, "bysource_symbol_adopted",
                             lambda: translate.map_ids(all_s, "symbol", ["entrezgene"], "9606", h)[0]["entrezgene"]),
    }

    rows = []
    for name, (kind, ids) in src.items():
        if kind == "uniprot":
            rows += score(name, kind, ids, u_calls, u_truth, human)
        elif kind == "entrez":
            rows += score(name, kind, ids, e_calls, e_truth)
        else:
            rows += score(name, kind, ids, s_calls, s_truth)
    df = pd.DataFrame(rows)
    df.to_csv(out / "mapping_by_source.tsv", sep="\t", index=False)
    print(df.to_string(index=False))

    piv = df.pivot(index="source", columns="method", values="accuracy_pct")
    order = df.drop_duplicates("source").set_index("source")["id_type"].sort_values().index
    piv = piv.loc[order]
    meths = [m for m in ("legacy", "uniprot_2step", "bridgedb", "ensembl", "gprofiler", "adopted") if m in piv]
    fig, ax = plt.subplots(figsize=(11, 4))
    w = 0.8 / len(meths)
    for i, m in enumerate(meths):
        xs = [k + (i - (len(meths) - 1) / 2) * w for k in range(len(piv))]
        ax.bar(xs, piv[m].fillna(0), width=w * 0.9, color=SERIES[i], label=m)
    kinds = df.drop_duplicates("source").set_index("source")["id_type"]
    ax.set_xticks(range(len(piv)), [f"{s}\n({kinds[s]})" for s in piv.index], fontsize=8)
    ax.set_ylabel("% agreeing with HGNC")
    ax.set_ylim(0, 105)
    ax.set_title("Identifier mapping per source and method (UniProt/symbol -> Entrez, Entrez -> HGNC symbol)")
    ax.legend(ncol=len(meths), fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.2))
    ax.grid(axis="x", visible=False)
    fig.savefig(out / "mapping_by_source.png")
    plt.close(fig)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
