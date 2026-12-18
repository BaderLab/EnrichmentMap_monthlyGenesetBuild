"""Aim 3.1: check a gene set release before it is published.

  validate_release.py --release DIR [--hgnc hgnc_complete_set.txt] [--history release_history.tsv]
                      [--expect GLOB ...] --out report.tsv

DIR is any folder of .gmt files: a pipeline build, or a published Bader Lab release.
Three levels of check (one report row per check, file and source):

  technical  FAIL  expected files exist (--expect; with --full-release also every file of the
                   last release in the history); files are not empty and end with a newline;
                   every line has >= 3 tab-separated fields; names look like NAME%SOURCE%ID;
                   with --full-release, no source of the last release is missing
  content    FAIL  gene set IDs are unique per file; no empty gene sets; no gene twice in a set;
                   genes are valid in the file's namespace (see below); translation kept the
                   genes: at most 5% of the protein-coding genes of the Entrez or UniProt file are
                   missing from the symbol file (when DIR holds both)
  drift      WARN  each series' month-to-month change in gene set count and median size is
                   compared with its own history: flagged when it is further from the median
                   change than 3 median absolute deviations (MAD floor: 1 percentage point)

Exit status 1 if any FAIL (the release must not be published), else 0. WARN rows are for a
maintainer to confirm: a real source update can look like drift.

Namespaces are read from the file name (_symbol, _entrezgene, _ensembl, _UniProt). For human
files the genes are checked against HGNC: approved symbols, their Entrez and Ensembl IDs. Other
species and UniProt are checked for format only. A real release always holds a few genes that
are no longer approved (static sources decay, Aim 2.3), so the invalid-gene check fails only when
a source's share of invalid genes is above its last 12 releases (median + 3 MAD, floor 1 point) or,
with no history, above 5%.
"""
import argparse
import fnmatch
import functools
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from release_stats import file_key, is_combined, series_source, series_table, split_name, summarise_release  # noqa: E402

FORMAT = {
    "entrezgene": re.compile(r"^\d+$"),
    "ensembl": re.compile(r"^ENS[A-Z]*G\d{11}$"),
    "uniprot": re.compile(r"^([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2})(-\d+)?$"),
    "symbol": re.compile(r"^\S+$"),
}
NAME_RE = re.compile(r"^.+%[^%\t]+%[^%\t]+$")
NO_HISTORY_INVALID_PCT = 5.0
INVALID_HISTORY = 12  # releases: static sources decay, so only the last year or so is comparable
MAX_LOST_PCT = 5.0    # human genes of a file that may be missing from its symbol translation
MAD_FLOOR = 1.0  # percentage points


def namespace(fname):
    """The ID type from the file name; the last marker wins (Human_GO_bp_UniProt_symbol.gmt -> symbol)."""
    f = fname.lower()
    found = {ns: f.rfind("_" + ns) for ns in ("symbol", "entrezgene", "ensembl", "uniprot")}
    ns, pos = max(found.items(), key=lambda kv: kv[1])
    return ns if pos >= 0 else None


def species(path):
    p = str(path)
    for sp in ("Human", "Mouse", "Rat", "Woodchuck"):
        if f"/{sp}/" in p or Path(p).name.startswith(sp + "_") or f"GO_{sp.lower()}/" in p:
            return sp
    return "Unknown"


@functools.lru_cache(maxsize=4)
def load_reference(hgnc=None, ensembl=()):
    """Valid human IDs: HGNC approved symbols and Entrez IDs; Ensembl gene IDs from HGNC plus the
    Ensembl release files (which also hold the alternate-haplotype genes HGNC leaves out)."""
    valid = {}
    if hgnc:
        h = pd.read_csv(hgnc, sep="\t", dtype=str, low_memory=False).fillna("")
        h = h[h["status"] == "Approved"]
        valid = {"symbol": set(h["symbol"]), "entrezgene": set(h["entrez_id"]) - {""},
                 "ensembl": set(h["ensembl_gene_id"]) - {""}}
    for f in ensembl:
        ids = pd.read_csv(f, sep="\t", usecols=["gene_stable_id"], dtype=str)["gene_stable_id"]
        valid.setdefault("ensembl", set()).update(ids)
    return valid


def robust_limit(values, floor=MAD_FLOOR):
    """median and allowed distance (3 MAD, at least `floor`) of a list of numbers."""
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values)
    return med, max(3 * mad, floor)


class Report:
    def __init__(self):
        self.rows = []

    def add(self, level, check, status, file="", source="", value="", limit="", detail=""):
        self.rows.append({"level": level, "check": check, "status": status, "file": file,
                          "source": source, "value": value, "limit": limit, "detail": detail})

    def frame(self):
        return pd.DataFrame(self.rows, columns=["level", "check", "status", "file", "source",
                                                "value", "limit", "detail"])


def check_file(path, root, valid, report):
    """Technical and content checks for one GMT file. Returns its namespace, species and invalid genes."""
    name = str(Path(path).relative_to(root))
    data = Path(path).read_bytes()
    if not data.strip():
        report.add("technical", "file_not_empty", "FAIL", name, detail="file is empty")
        return {}
    if not data.endswith(b"\n"):
        report.add("technical", "ends_with_newline", "FAIL", name, detail="last line has no newline (truncated?)")
    lines = data.decode("utf-8", errors="replace").splitlines()
    ns, sp = namespace(Path(path).name), species(path)
    fmt = FORMAT.get(ns)
    ref = valid.get(ns) if (valid and sp == "Human") else None

    few_fields, bad_names, empty_sets, dup_gene_sets = [], [], [], []
    ids = Counter()
    genes_by_source, invalid_by_source = {}, {}
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            few_fields.append(i)
        if not NAME_RE.match(parts[0]):
            bad_names.append(i)
        src, gid = split_name(parts[0])
        ids[gid] += 1
        genes = [g for g in parts[2:] if g]
        if not genes:
            empty_sets.append(i)
        if len(genes) != len(set(genes)):
            dup_gene_sets.append(i)
        gs = genes_by_source.setdefault(src, set())
        gs.update(genes)
    for src, genes in genes_by_source.items():
        bad = {g for g in genes if fmt and not fmt.match(g)}
        if ref is not None:
            bad |= genes - ref
        invalid_by_source[src] = (len(bad), len(genes), sorted(bad)[:5])

    def res(check, level, bad_lines, what):
        if bad_lines:
            report.add(level, check, "FAIL", name, value=len(bad_lines),
                       detail=f"{what}; first at line(s) {', '.join(map(str, bad_lines[:5]))}")
        else:
            report.add(level, check, "PASS", name, value=0)

    res("three_fields", "technical", few_fields, "lines with fewer than 3 tab-separated fields")
    res("name_format", "technical", bad_names, "names not NAME%SOURCE%ID")
    res("no_empty_sets", "content", empty_sets, "gene sets with no genes")
    res("no_duplicate_genes", "content", dup_gene_sets, "gene sets listing a gene twice")
    # per file, not per source: issue #22's duplicates carry different source labels (GOBP / GOMF)
    dups = {k: v for k, v in ids.items() if v > 1}
    if dups:
        ex = ", ".join(list(dups)[:5])
        report.add("content", "unique_ids", "FAIL", name, value=sum(v - 1 for v in dups.values()),
                   detail=f"{len(dups)} IDs appear more than once, e.g. {ex}")
    else:
        report.add("content", "unique_ids", "PASS", name, value=0)
    return {"ns": ns, "species": sp, "invalid": invalid_by_source}


def check_invalid(results, history_series, report):
    for name, r in results.items():
        if r["ns"] is None:
            continue
        # summed over the labels of one source (WP1, WP2, ...), as in the history
        merged = {}
        for src, (n_bad, n_all, ex) in r["invalid"].items():
            m = merged.setdefault(series_source(src, name), [0, 0, []])
            m[0], m[1], m[2] = m[0] + n_bad, m[1] + n_all, sorted(set(m[2]) | set(ex))[:5]
        iea = re.search(r"(no_GO_iea|with_GO_iea)", name)
        for src, (n_bad, n_all, ex) in merged.items():
            if n_all == 0:
                continue
            pct = 100 * n_bad / n_all
            hist = history_series.get(f"{src} {iea.group(1)}" if iea else src, history_series.get(src, []))
            if len(hist) >= 3:
                med, allowed = robust_limit(hist)
                limit, how = med + allowed, "history median + 3 MAD"
            else:
                limit, how = NO_HISTORY_INVALID_PCT, "no history: fixed limit"
            status = "FAIL" if pct > limit else "PASS"
            report.add("content", "valid_genes", status, name, src, value=round(pct, 2), limit=round(limit, 2),
                       detail=f"{n_bad} of {n_all} {r['ns']} IDs not valid ({how})" + (f", e.g. {', '.join(ex)}" if n_bad else ""))


def translation_key(path):
    """Same key for the namespaces of one source file: Human_IOB_May_01_2026_{Entrezgene,symbol}.gmt"""
    return re.sub(r"_(symbol|entrezgene|uniprot)(?=[_.])", "", file_key(Path(path).name), flags=re.I).lower()


def file_genes(path):
    genes = set()
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            genes.update(g for g in line.rstrip("\r\n").split("\t")[2:] if g)
    return genes


def check_translation(files, hgnc, report):
    """Did translating to symbols keep the genes? Compares the human protein-coding genes (HGNC) of
    each Entrez / UniProt file with those of the matching symbol file. A file that silently lost
    genes is well formed, so no other check sees it."""
    h = pd.read_csv(hgnc, sep="\t", dtype=str, low_memory=False).fillna("")
    if not {"locus_group", "entrez_id", "uniprot_ids"} <= set(h.columns):
        return
    h = h[(h["status"] == "Approved") & (h["locus_group"] == "protein-coding gene")]
    to_symbol = {"entrezgene": dict(zip(h["entrez_id"], h["symbol"])),
                 "uniprot": {u: s for us, s in zip(h["uniprot_ids"], h["symbol"]) for u in us.split("|") if u}}
    by_ns = {}
    for f in files:
        if species(f) == "Human" and not is_combined(Path(f).name):
            by_ns.setdefault(translation_key(f), {})[namespace(Path(f).name)] = f
    for group in by_ns.values():
        if "symbol" not in group:
            continue
        sym = file_genes(group["symbol"])
        for ns in ("entrezgene", "uniprot"):
            if ns not in group:
                continue
            expected = {to_symbol[ns][g] for g in file_genes(group[ns]) if g in to_symbol[ns]}
            if len(expected) < 20:
                continue
            lost = sorted(expected - sym)
            pct = 100 * len(lost) / len(expected)
            report.add("content", "genes_kept", "FAIL" if pct > MAX_LOST_PCT else "PASS", Path(group["symbol"]).name,
                       ns, value=round(pct, 2), limit=MAX_LOST_PCT,
                       detail=f"{len(lost)} of {len(expected)} protein-coding genes of the {ns} file are missing"
                              + (f", e.g. {', '.join(lost[:5])}" if lost else ""))


def check_drift(cur, hist, report, full_release=False):
    """Compare the candidate's month-to-month change with each series' own history."""
    if hist is None or hist.empty or cur.empty:
        report.add("drift", "history_available", "WARN", detail="no history given: drift not checked")
        return
    hs = series_table(hist)
    cs = series_table(cur)
    last_date = hs["date"].max()
    last = hs[hs["date"] == last_date].set_index("series")
    for metric in ("unique_ids", "median_size"):
        piv = hs.pivot(index="date", columns="series", values=metric).sort_index()
        for _, row in cs.iterrows():
            s = row["series"]
            if s not in last.index or s not in piv:
                report.add("drift", f"{metric}_change", "WARN", source=s, detail="new series: not in the last release")
                continue
            ser = piv[s].dropna()
            prev = last.loc[s, metric]
            if not prev:
                continue
            change = 100 * (row[metric] - prev) / prev
            deltas = (100 * ser.pct_change()).dropna().tolist()
            if len(deltas) < 3:
                report.add("drift", f"{metric}_change", "WARN", source=s, value=round(change, 2),
                           detail="fewer than 3 past changes: cannot judge")
                continue
            med, allowed = robust_limit(deltas)
            status = "WARN" if abs(change - med) > allowed else "PASS"
            report.add("drift", f"{metric}_change", status, source=s, value=round(change, 2),
                       limit=f"{med - allowed:.2f}..{med + allowed:.2f}",
                       detail=f"{prev:g} -> {row[metric]:g} vs last release ({last_date})")
    if not full_release:
        return
    # a source in the last release that is gone now is structural, not drift
    gone = sorted(set(last.index) - set(cs["series"]))
    for s in gone:
        report.add("technical", "source_present", "FAIL", source=s,
                   detail=f"in the last release ({last_date}) but missing now")
    if not gone:
        report.add("technical", "source_present", "PASS", value=0)


def check_expected(root, files, expect, hist, report, full_release=False):
    names = [str(Path(f).relative_to(root)) for f in files]
    for pat in expect:
        ok = any(fnmatch.fnmatch(n, pat) for n in names)
        report.add("technical", "expected_file", "PASS" if ok else "FAIL", pat,
                   detail="" if ok else "no file matches")
    if full_release and hist is not None and not hist.empty:
        last = hist[hist["date"] == hist["date"].max()]
        have = {file_key(Path(n).name) for n in names}
        for f in sorted(set(last["file"]) - have):
            report.add("technical", "expected_file", "FAIL", f, detail="in the last release but missing now")


def validate(root, hgnc=None, history=None, expect=(), date=None, ensembl=(), drift_glob="*.gmt",
             full_release=False):
    root = Path(root)
    report = Report()
    files = sorted(p for p in root.rglob("*.gmt") if p.is_file())
    if not files:
        report.add("technical", "has_gmt_files", "FAIL", str(root), detail="no .gmt files")
        return report.frame()
    valid = load_reference(hgnc, tuple(ensembl))
    hist = None
    if history is not None:
        hist = history if isinstance(history, pd.DataFrame) else pd.read_csv(history, sep="\t", parse_dates=["date"])
        hist["date"] = pd.to_datetime(hist["date"])
    check_expected(root, files, expect, hist, report, full_release)
    results = {}
    for f in files:
        r = check_file(f, root, valid, report)
        if r:
            results[str(f.relative_to(root))] = r
    hist_invalid = {}
    if hist is not None and not hist.empty and hist["genes_not_approved_symbol"].notna().any():
        st = series_table(hist)
        for s, g in st.groupby("series"):
            hist_invalid[s] = g.sort_values("date")["not_approved_pct"].dropna().tolist()[-INVALID_HISTORY:]
    check_invalid(results, hist_invalid, report)
    if hgnc:
        check_translation(files, hgnc, report)
    date = pd.Timestamp(date) if date else (hist["date"].max() + pd.Timedelta(days=30) if hist is not None and not hist.empty
                                            else pd.Timestamp.today().normalize())
    cur = summarise_release(root, date, drift_glob, valid.get("symbol"), release="candidate")
    check_drift(cur, hist, report, full_release)
    return report.frame()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", required=True, help="folder of .gmt files")
    ap.add_argument("--hgnc", help="hgnc_complete_set.txt (validates human symbols / Entrez / Ensembl)")
    ap.add_argument("--ensembl", nargs="*", default=[],
                    help="Ensembl release .tsv.gz files with gene_stable_id (valid Ensembl gene IDs)")
    ap.add_argument("--history", help="release_history.tsv (Aim 2.2) for drift and source checks")
    ap.add_argument("--expect", nargs="*", default=[], help="glob(s) of files that must exist")
    ap.add_argument("--drift-glob", default="*.gmt",
                    help="which human symbol files stand for the release in drift checks "
                         "(pipeline build: 'translated/*_symbol.gmt')")
    ap.add_argument("--full-release", action="store_true",
                    help="DIR is a whole release: every file and source of the last history release must be there")
    ap.add_argument("--date", help="release date of the candidate (default: a month after the history)")
    ap.add_argument("--out", required=True, help="report .tsv")
    a = ap.parse_args()
    rep = validate(a.release, a.hgnc, a.history, a.expect, a.date, a.ensembl, a.drift_glob, a.full_release)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    rep.to_csv(a.out, sep="\t", index=False)
    counts = rep["status"].value_counts().to_dict()
    print(f"{a.release}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    for _, r in rep[rep["status"] != "PASS"].head(30).iterrows():
        print(f"  {r['status']:4} {r['level']:9} {r['check']:20} {r['file']} {r['source']} {r['detail']}")
    sys.exit(1 if (rep["status"] == "FAIL").any() else 0)


if __name__ == "__main__":
    main()
