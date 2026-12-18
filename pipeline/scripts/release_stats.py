"""Per-file, per-source counts for a GMT release, shared by release_history.py (published
archive, Aim 2.2) and validate_release.py (a new build, Aim 3.1), so both measure the same way.
"""
import re
import statistics
from collections import defaultdict

import pandas as pd


def split_name(name):
    """'NAME%SOURCE%ID' -> (SOURCE upper-cased, ID); names without two '%' -> ('UNKNOWN', name).
    WikiPathways names end in a species (NAME%WikiPathways_DATE%WP123%Homo sapiens): the ID is WP123."""
    bits = name.split("%")
    if len(bits) >= 4 and re.fullmatch(r"WP\d+", bits[-2], re.I):
        return bits[-2].upper(), bits[-2].upper()
    if len(bits) >= 3:
        return bits[-2].upper(), bits[-1]
    return "UNKNOWN", name


def summarise_lines(lines, approved=None):
    """Summarise the lines of one GMT file per gene set source.

    Returns {SOURCE: {lines, unique_ids, duplicate_ids, median_size, unique_genes,
    genes_not_approved_symbol}}. The last is None when no approved-symbol set is given.
    """
    per = defaultdict(lambda: {"lines": 0, "ids": [], "sizes": [], "genes": set()})
    for raw in lines:
        raw = raw.rstrip("\r\n")
        if not raw:
            continue
        parts = raw.split("\t")
        src, gid = split_name(parts[0])
        genes = [g for g in parts[2:] if g]
        d = per[src]
        d["lines"] += 1
        d["ids"].append(gid)
        d["sizes"].append(len(genes))
        d["genes"].update(genes)
    out = {}
    for src, d in per.items():
        out[src] = {"lines": d["lines"], "unique_ids": len(set(d["ids"])),
                    "duplicate_ids": d["lines"] - len(set(d["ids"])),
                    "median_size": statistics.median(d["sizes"]) if d["sizes"] else 0,
                    "unique_genes": len(d["genes"]),
                    "genes_not_approved_symbol": len(d["genes"] - approved) if approved else None}
    return out


def file_key(name):
    """Human_Reactome_November_01_2026_symbol.gmt -> Human_Reactome_symbol.gmt"""
    return re.sub(r"_[A-Z][a-z]+_\d{2}_\d{4}", "", name)


def is_combined(name):
    """The *AllPathways* files only concatenate the per-source files."""
    return "AllPathways" in name


def series_source(source, file=""):
    """One name per real source. Labels that hold an ID or a version are not sources of their own:
    WP123 -> WIKIPATHWAYS, REACTOME DATABASE ID RELEASE 98 -> REACTOME, the BioCyc labels inside the
    HumanCyc file -> HUMANCYC, and PFOCR names (PMC123__F1, no source) -> PFOCR."""
    if re.fullmatch(r"WP\d+", source):
        return "WIKIPATHWAYS"
    if source.startswith("REACTOME"):
        return "REACTOME"
    if source in ("ARACYC", "BIOCYC", "ECOCYC", "HUMANCYC"):
        return "HUMANCYC"
    if source == "UNKNOWN" and "PFOCR" in file:
        return "PFOCR"
    return source


def series_table(df):
    """One row per (date, series): the time series that drift checks and change points use.

    GO branch files are skipped in favour of GOALL so GO terms are not counted twice; a series is
    the gene set source, plus the IEA flavour for GO. Columns: date, series, unique_ids,
    median_size, not_approved_pct.
    """
    if df.empty:
        return pd.DataFrame(columns=["date", "series", "unique_ids", "median_size", "not_approved_pct"])
    df = df[~df["file"].map(is_combined)].copy()
    df["source"] = [series_source(str(s), f) for s, f in zip(df["source"], df["file"])]
    # GO: use GOALL where the release has it, else the branch files (a pipeline build has no GOALL symbol file)
    has_all = df[df["file"].str.contains("GOALL")].groupby("date").size()
    is_go = df["division"] == "GO"
    use_all = df["date"].isin(has_all.index)
    keep = df[~is_go | (use_all & df["file"].str.contains("GOALL")) | (~use_all & is_go)].copy()
    iea = keep["file"].str.extract(r"(no_GO_iea|with_GO_iea)")[0].fillna("")
    keep["series"] = (keep["source"] + " " + iea).str.rstrip()
    g = keep.groupby(["date", "series"])
    out = g.agg(unique_ids=("unique_ids", "sum"), median_size=("median_size", "median"),
                unique_genes=("unique_genes", "sum")).reset_index()
    if "genes_not_approved_symbol" in keep and keep["genes_not_approved_symbol"].notna().any():
        na = g["genes_not_approved_symbol"].sum(min_count=1).reset_index(drop=True)
        out["not_approved_pct"] = 100 * na / out["unique_genes"].where(out["unique_genes"] > 0)
    else:
        out["not_approved_pct"] = float("nan")
    return out.drop(columns="unique_genes")


def summarise_release(root, date, pattern="*.gmt", approved=None, release=None):
    """Summarise every human symbol GMT under root (matching pattern) into release_history rows."""
    from pathlib import Path
    root = Path(root)
    rows = []
    for f in sorted(root.rglob(pattern)):
        if not f.is_file() or not f.name.lower().endswith("symbol.gmt") or is_combined(f.name):
            continue
        if not (f.name.startswith("Human") or "/Human/" in str(f)):
            continue
        rel = f.relative_to(root).parts
        div = next((p for p in rel[:-1] if p in DIVISIONS), "GO" if "_GO" in f.name else "Pathways")
        with open(f, encoding="utf-8", errors="replace") as fh:
            for src, v in summarise_lines(fh, approved).items():
                rows.append({"release": release or str(date), "date": pd.Timestamp(date), "division": div,
                             "file": file_key(f.name), "source": src, **v})
    return pd.DataFrame(rows)


DIVISIONS = {"GO", "Pathways", "Disease", "DrugTargets", "miRs", "MiRs", "TranscriptionFactors"}
