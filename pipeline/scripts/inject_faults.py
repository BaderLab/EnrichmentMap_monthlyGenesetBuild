"""Aim 3.2: inject known build errors into a clean release and measure how many the validator catches.

  inject_faults.py --release DIR --hgnc hgnc_complete_set.txt [--history release_history.tsv] [--expect GLOB ...]
                   [--trials 20] [--seed 1] [--drift-glob GLOB] [--full-release] --outdir OUT

Six fault types, as in the proposal; each trial picks a random file (and gene set source) and
changes only that file in a copy of the release (the other files are symlinked):

  duplicate_ids     a gene set repeated under the same ID with a different gene list
  empty_set         a gene set left with no genes
  truncated         a file cut off at a random byte (as an interrupted download or full disk would)
  reverted_symbols  10% of one source's genes set back to a previous HGNC symbol (symbol files)
  missing_source    every gene set of one source removed
  count_drop_30     30% of one source's gene sets removed

A fault counts as detected when the validator reports a FAIL (or a drift WARN for count_drop_30 and
missing_source, which a maintainer must confirm) that it did not report on the clean release.
Writes detection.tsv (per fault type), trials.tsv (per trial) and sensitivity.tsv (detection of
symbol reversion and count drops at smaller sizes).
"""
import argparse
import os
import random
import shutil
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from release_stats import split_name  # noqa: E402
from validate_release import namespace, validate  # noqa: E402

FAULTS = ["duplicate_ids", "empty_set", "truncated", "reverted_symbols", "missing_source", "count_drop_30"]


def previous_symbols(hgnc):
    """approved symbol -> a previous symbol that is not itself approved now (unambiguous)."""
    h = pd.read_csv(hgnc, sep="\t", dtype=str, low_memory=False).fillna("")
    h = h[h["status"] == "Approved"]
    approved = set(h["symbol"])
    owners = defaultdict(set)
    for sym, prev in zip(h["symbol"], h["prev_symbol"]):
        for p in prev.split("|"):
            if p:
                owners[p].add(sym)
    back = {}
    for p, syms in owners.items():
        if len(syms) == 1 and p not in approved:
            back.setdefault(next(iter(syms)), p)
    return back


def read_lines(path):
    return Path(path).read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)


def by_source(lines):
    out = defaultdict(list)
    for i, line in enumerate(lines):
        if line.strip():
            out[split_name(line.split("\t", 1)[0])[0]].append(i)
    return out


# ------------------------------------------------------------------ the faults
def f_duplicate_ids(lines, rng, **_):
    i = rng.choice([k for k, l in enumerate(lines) if len(l.split("\t")) > 3])
    parts = lines[i].rstrip("\n").split("\t")
    genes = parts[2:]
    keep = rng.sample(genes, max(1, len(genes) // 2))
    lines.insert(i + 1, "\t".join(parts[:2] + keep) + "\n")
    return lines, f"line {i + 1} repeated with {len(keep)} of {len(genes)} genes"


def f_empty_set(lines, rng, **_):
    i = rng.choice([k for k, l in enumerate(lines) if l.strip()])
    parts = lines[i].rstrip("\n").split("\t")
    lines[i] = "\t".join(parts[:2]) + "\t\n"
    return lines, f"line {i + 1} emptied"


def f_truncated(lines, rng, **_):
    data = "".join(lines)
    cut = rng.randrange(len(data) // 10, len(data))
    return [data[:cut]], f"cut at byte {cut} of {len(data)}"


def f_reverted_symbols(lines, rng, back, fraction=0.10, source=None, **_):
    groups = by_source(lines)
    src = source or rng.choice(sorted(groups))
    genes = sorted({g for i in groups[src] for g in lines[i].rstrip("\n").split("\t")[2:] if g})
    candidates = [g for g in genes if g in back]
    n = max(1, round(fraction * len(genes)))
    chosen = set(rng.sample(candidates, min(n, len(candidates))))
    for i in groups[src]:
        parts = lines[i].rstrip("\n").split("\t")
        lines[i] = "\t".join(parts[:2] + [back[g] if g in chosen else g for g in parts[2:]]) + "\n"
    return lines, f"{len(chosen)} of {len(genes)} {src} genes reverted"


def f_missing_source(lines, rng, source=None, **_):
    groups = by_source(lines)
    src = source or rng.choice(sorted(groups))
    drop = set(groups[src])
    return [l for k, l in enumerate(lines) if k not in drop], f"{src}: {len(drop)} gene sets removed"


def f_count_drop(lines, rng, fraction=0.30, source=None, **_):
    groups = by_source(lines)
    src = source or rng.choice(sorted(groups))
    drop = set(rng.sample(groups[src], round(fraction * len(groups[src]))))
    return [l for k, l in enumerate(lines) if k not in drop], f"{src}: {len(drop)} of {len(groups[src])} removed"


FUNCS = {"duplicate_ids": f_duplicate_ids, "empty_set": f_empty_set, "truncated": f_truncated,
         "reverted_symbols": f_reverted_symbols, "missing_source": f_missing_source,
         "count_drop_30": f_count_drop}


# ------------------------------------------------------------------ running trials
def copy_with(release, target, new_lines):
    """A copy of the release in a temp dir: every file symlinked except `target`, which is rewritten."""
    tmp = Path(tempfile.mkdtemp(prefix="fault_"))
    for f in Path(release).rglob("*.gmt"):
        dest = tmp / f.relative_to(release)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if f == target:
            if new_lines is not None and "".join(new_lines):
                dest.write_text("".join(new_lines))
        else:
            os.symlink(f.resolve(), dest)
    return tmp


def findings(rep):
    """The set of problems a report raises (FAIL anywhere, WARN from drift), ignoring PASS rows."""
    bad = rep[(rep["status"] == "FAIL") | ((rep["status"] == "WARN") & (rep["level"] == "drift"))]
    bad = bad[bad["check"] != "history_available"]
    return set(zip(bad["level"], bad["check"], bad["file"], bad["source"], bad["detail"].str[:60]))


def eligible(files, fault, drift_files):
    if fault == "reverted_symbols":
        return [f for f in files if namespace(f.name) == "symbol" and "Human" in str(f)]
    if fault in ("missing_source", "count_drop_30"):
        return drift_files  # these need history, which exists for the drift files
    return files


def run(release, hgnc, history, trials, seed, drift_glob, full_release, ensembl=(), expect=(), sens=True):
    release = Path(release).resolve()
    rng = random.Random(seed)
    back = previous_symbols(hgnc)
    kw = dict(hgnc=hgnc, history=history, ensembl=ensembl, drift_glob=drift_glob, full_release=full_release,
              expect=expect)
    clean_rep = validate(release, **kw)
    if (clean_rep["status"] == "FAIL").any():
        bad = clean_rep[clean_rep["status"] == "FAIL"]
        raise SystemExit("the clean release already fails checks, so detection can't be measured:\n"
                         + bad[["check", "file", "detail"]].to_string(index=False))
    clean = findings(clean_rep)
    files = sorted(p for p in release.rglob("*.gmt") if p.is_file())
    drift_files = sorted(p for p in release.rglob(drift_glob) if p.is_file() and p.name.endswith("symbol.gmt"))
    rows = []

    def trial(fault, target, func_kwargs, label):
        lines, what = FUNCS[fault](read_lines(target), rng, back=back, **func_kwargs)
        tmp = copy_with(release, target, lines)
        try:
            rep = validate(tmp, **kw)
        finally:
            shutil.rmtree(tmp)
        new = findings(rep) - clean
        rows.append({"fault": label, "file": str(target.relative_to(release)), "what": what,
                     "detected": bool(new), "n_new_findings": len(new),
                     "caught_by": "; ".join(sorted({f"{lv}:{ck}" for lv, ck, *_ in new}))})

    for fault in FAULTS:
        pool = eligible(files, fault, drift_files)
        for _ in range(trials if pool else 0):
            trial(fault, rng.choice(pool), {}, fault)
    if sens:  # how small a change is still caught
        for frac in (0.01, 0.02, 0.05, 0.10, 0.20):
            for _ in range(max(3, trials // 4)):
                pool = eligible(files, "reverted_symbols", drift_files)
                if pool:
                    trial("reverted_symbols", rng.choice(pool), {"fraction": frac}, f"reverted_symbols_{int(frac * 100)}pct")
        for frac in (0.05, 0.10, 0.20, 0.30):
            for _ in range(max(3, trials // 4)):
                if drift_files:
                    trial("count_drop_30", rng.choice(drift_files), {"fraction": frac}, f"count_drop_{int(frac * 100)}pct")
    return pd.DataFrame(rows), clean


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", required=True)
    ap.add_argument("--hgnc", required=True)
    ap.add_argument("--ensembl", nargs="*", default=[])
    ap.add_argument("--history")
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--drift-glob", default="*.gmt")
    ap.add_argument("--full-release", action="store_true")
    ap.add_argument("--expect", nargs="*", default=[], help="globs of files that must exist (passed to the validator)")
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    df, clean = run(a.release, a.hgnc, a.history, a.trials, a.seed, a.drift_glob, a.full_release, a.ensembl, a.expect)
    df.to_csv(out / "trials.tsv", sep="\t", index=False)
    main_rows = df[df["fault"].isin(FAULTS)]
    det = main_rows.groupby("fault", sort=False).agg(trials=("detected", "size"), detected=("detected", "sum"))
    det["detection_pct"] = (100 * det["detected"] / det["trials"]).round(1)
    det.to_csv(out / "detection.tsv", sep="\t")
    sens = df[~df["fault"].isin(FAULTS)].groupby("fault", sort=False).agg(
        trials=("detected", "size"), detected=("detected", "sum"))
    sens["detection_pct"] = (100 * sens["detected"] / sens["trials"]).round(1)
    sens.to_csv(out / "sensitivity.tsv", sep="\t")
    (out / "clean_findings.txt").write_text("\n".join(map(str, sorted(clean))) + "\n")
    print(det.to_string())
    print(sens.to_string())
    print(f"findings on the clean release (not counted): {len(clean)}")


if __name__ == "__main__":
    main()
