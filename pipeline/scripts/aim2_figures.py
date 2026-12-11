"""Decision-focused figures for Aim 2 (mapping + GO), drawn only from result tables.

  aim2_figures.py mapping --results DIR --before legacy_master --after branch_translate --outdir OUT
  aim2_figures.py go --counts results/aim2/go_funnel/go_funnel_counts.tsv --issue22 DIR --outdir OUT

mapping:
  mapping_paired_<source>.png   same IDs, status under BEFORE vs AFTER (counts in every cell)
  mapping_unresolved.png        unresolved IDs by source, method and reason
  mapping_geneset_impact.png    per gene set: change in usable (valid) members AFTER - BEFORE,
                                and sets that fall below / rise above the 15-gene GSEA default
go:
  go_history.png                unique GO IDs per release, one parser and counting rule, with
                                verified input/build changes annotated
  go_issue22.png                duplicate GO IDs per release, go.obo vs go-basic.obo, + today's Java run
"""
import argparse
import glob
from pathlib import Path

import numpy as np
import pandas as pd

from plotstyle import GRID, SERIES, TEXT2, plt

CUTOFF = 15
STATUS_ORDER = ["correct", "correct + extra", "wrong / guessed", "missed", "correctly not mapped",
                "mapped, no truth", "unmapped, no truth", "not supported"]


def status(r):
    c, d = r["correctness"], r["decision"]
    if c == "not_compared":
        return "not supported"
    if c == "correct":
        return "correct"
    if c == "correct_plus_extra":
        return "correct + extra"
    if c in ("wrong", "partial", "guessed_one", "mapped_withdrawn_symbol", "returned_all_candidates"):
        return "wrong / guessed"
    if c == "missed":
        return "missed"
    if c in ("correct_unmapped", "correct_refused"):
        return "correctly not mapped"
    return "mapped, no truth" if d in ("mapped", "mapped_multi") else "unmapped, no truth"


def load_calls(results):
    frames = [pd.read_csv(f, sep="\t", dtype=str, keep_default_na=False)
              for f in sorted(glob.glob(f"{results}/calls_*.tsv.gz"))]
    df = pd.concat(frames)
    df["status"] = df.apply(status, axis=1)
    return df


def paired(df, before, after, outdir):
    for src, g in df.groupby("source"):
        b = g[g.method == before].set_index("input_id")["status"]
        a = g[g.method == after].set_index("input_id")["status"]
        if b.empty or a.empty:
            continue
        m = pd.crosstab(b, a).reindex(index=STATUS_ORDER, columns=STATUS_ORDER, fill_value=0)
        m = m.loc[m.sum(axis=1) > 0, m.sum(axis=0) > 0]
        fig, ax = plt.subplots(figsize=(1.2 * m.shape[1] + 2.5, 0.55 * m.shape[0] + 1.8))
        ax.imshow(np.log1p(m.values), cmap="Blues", aspect="auto")
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                v = m.values[i, j]
                if v:
                    dark = np.log1p(v) > 0.6 * np.log1p(m.values.max())
                    ax.text(j, i, f"{v:,}", ha="center", va="center", fontsize=9,
                            color="white" if dark else "#0b0b0b", fontweight="bold" if i != j else "normal")
        ax.set_xticks(range(m.shape[1]), m.columns, rotation=30, ha="right")
        ax.set_yticks(range(m.shape[0]), m.index)
        ax.set_xlabel(f"after: {after}")
        ax.set_ylabel(f"before: {before}")
        ax.grid(False)
        ax.set_title(f"{src}: same {len(b):,} IDs, status before → after\n", loc="left")
        ax.text(0, 1.015, "Off-diagonal cells changed status. Truth = pinned HGNC complete set; "
                "'no truth' = HGNC cannot place the ID.", transform=ax.transAxes, fontsize=7.5, color=TEXT2)
        fig.savefig(Path(outdir) / f"mapping_paired_{src}.png")
        plt.close(fig)


def unresolved(df, outdir):
    u = df[(df.failure_reason != "")]
    t = u.groupby(["source", "method", "failure_reason"]).size().unstack(fill_value=0)
    reasons = list(t.columns)
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(t) + 1.6))
    left = np.zeros(len(t))
    labels = [f"{s}  ·  {m}" for s, m in t.index]
    for k, r in enumerate(reasons):
        ax.barh(labels, t[r].values, left=left, color=SERIES[k % len(SERIES)], label=r.replace("_", " "),
                height=0.62)
        left += t[r].values
    for y, v in enumerate(left):
        ax.annotate(f"{int(v):,}", (v, y), xytext=(4, 0), textcoords="offset points", va="center",
                    fontsize=8, color=TEXT2)
    ax.invert_yaxis()
    ax.set_xlabel("unique input IDs not mapped")
    ax.set_title("Why IDs are not mapped, by source and method", loc="left")
    ax.legend(fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
    ax.grid(axis="y", visible=False)
    fig.savefig(Path(outdir) / "mapping_unresolved.png")
    plt.close(fig)


def impact(results, before, after, outdir):
    files = [f for f in sorted(glob.glob(f"{results}/membership_*.tsv.gz"))
             if {f"valid_{before}", f"valid_{after}"} <= set(pd.read_csv(f, sep="\t", nrows=0).columns)]
    if not files:
        return
    fig, axes = plt.subplots(1, len(files), figsize=(5.2 * len(files), 3.8), squeeze=False)
    rows = []
    for ax, f in zip(axes[0], files):
        m = pd.read_csv(f, sep="\t")
        src = m["source"].iloc[0]
        d = m[f"valid_{after}"] - m[f"valid_{before}"]
        cross_down = ((m[f"out_genes_{before}"] >= CUTOFF) & (m[f"out_genes_{after}"] < CUTOFF)).sum()
        cross_up = ((m[f"out_genes_{before}"] < CUTOFF) & (m[f"out_genes_{after}"] >= CUTOFF)).sum()
        clipped = d.clip(-10, 10).value_counts().sort_index()
        colors = [SERIES[7] if x < 0 else (GRID if x == 0 else SERIES[2]) for x in clipped.index]
        ax.bar(clipped.index, clipped.values, color=colors, width=0.8)
        ax.set_yscale("log")
        for x, v in clipped.items():
            ax.annotate(f"{v:,}", (x, v), xytext=(0, 2), textcoords="offset points", ha="center",
                        fontsize=7, color=TEXT2)
        ax.set_xlabel("change in valid members (after − before), clipped at ±10")
        ax.set_ylabel("gene sets (log)")
        ax.set_title(f"{src}: {len(m):,} gene sets", loc="left")
        ax.text(0.98, 0.97, f"gained ≥1: {int((d > 0).sum()):,}\nlost ≥1: {int((d < 0).sum()):,}\n"
                f"fell below {CUTOFF} genes: {int(cross_down)}\nrose to ≥{CUTOFF}: {int(cross_up)}",
                transform=ax.transAxes, va="top", ha="right", fontsize=8, color=TEXT2)
        ax.grid(axis="x", visible=False)
        rows.append({"source": src, "gene_sets": len(m), "gained": int((d > 0).sum()), "lost": int((d < 0).sum()),
                     "unchanged": int((d == 0).sum()), "valid_members_before": int(m[f"valid_{before}"].sum()),
                     "valid_members_after": int(m[f"valid_{after}"].sum()),
                     f"fell_below_{CUTOFF}": int(cross_down), f"rose_to_{CUTOFF}": int(cross_up)})
        top = m.assign(delta=d).sort_values("delta")
        pd.concat([top.head(15), top.tail(15)]).to_csv(Path(outdir) / f"geneset_extremes_{src}.tsv",
                                                      sep="\t", index=False)
    fig.suptitle(f"Usable gene-set members, before = {before}, after = {after}", x=0.01, y=1.06, ha="left",
                 fontweight="bold")
    fig.text(0.01, -0.04, f"Valid member = input ID mapped to its HGNC Entrez ID. {CUTOFF} = GSEA's default "
             "minimum set size (the build applies no cutoff); size here = distinct Entrez IDs after mapping.",
             fontsize=7.5, color=TEXT2)
    fig.savefig(Path(outdir) / "mapping_geneset_impact.png")
    plt.close(fig)
    pd.DataFrame(rows).to_csv(Path(outdir) / "geneset_impact_summary.tsv", sep="\t", index=False)


# ------------------------------------------------------------------ GO
def go_figs(counts, issue22, outdir):
    # committed table: results/aim2/go_funnel/go_funnel_counts.tsv (release, mode, iea, branch, stage, value)
    d = pd.read_csv(counts, sep="\t")
    d = d[d.branch == "GOALL"].pivot_table(index=["release", "mode", "iea"], columns="stage", values="value")
    t = d.reset_index().rename(columns={"unique_go_ids": "unique", "duplicate_go_ids": "dups"})
    t["release"] = pd.to_datetime(t["release"])
    t["mode"] = t["mode"].replace({"legacy_goBasic": "legacyGoBasic"})
    notes = [("2021-05-28", "build switches to go.obo\n(f13239b, 2021-05-28)"),
             ("2024-09-13", "NOT filter added\n(59afacb, 2024-09-13)"),
             ("2025-10-15", "GO 2025-07-22 → 2026-01-23:\n1,253 terms obsoleted")]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharex=True)
    for ax, iea, title in zip(axes, ("no_GO_iea", "with_GO_iea"), ("No IEA", "With IEA")):
        series = [("fixed", "unique", "GO itself (own-branch, non-obsolete terms)", SERIES[2], -7),
                  ("legacy", "unique", "legacy rule, unique IDs", SERIES[0], 7),
                  ("legacy", "lines", "legacy rule, GOALL lines (incl. duplicates)", SERIES[1], 0)]
        for mode, col, lab, c, dy in series:
            s = t[(t["mode"] == mode) & (t.iea == iea)].sort_values("release")
            ax.plot(s["release"], s[col], marker="o", color=c, label=lab)
            first, last = s[col].iloc[0], s[col].iloc[-1]
            ax.annotate(f"{100 * (last / first - 1):+.1f}%", (s["release"].iloc[-1], last), xytext=(6, dy),
                        textcoords="offset points", va="center", fontsize=8, color=c)
        for (x, txt), yf in zip(notes, (1.0, 0.86, 1.0)):
            ax.axvline(pd.Timestamp(x), color=GRID, lw=1.2, ls="--", zorder=0)
            ax.annotate(txt, (pd.Timestamp(x), yf), xycoords=("data", "axes fraction"), xytext=(3, -3),
                        textcoords="offset points", fontsize=6.8, color=TEXT2, va="top")
        ax.set_title(title, loc="left", pad=8)
        ax.set_ylabel("GO gene sets")
    axes[0].legend(fontsize=7.5, loc="lower left")
    fig.text(0.01, -0.06, "Same Python port of the legacy GO code (21,182/21,182 identical to the Java tool on "
             "2026-11-30 inputs) applied to 17 archived GO releases (release.geneontology.org, 2021-01-01 to "
             "2026-08-05).\nDenominator: unique GO IDs in GOALL (BP+MF+CC). 'GO itself' keeps each branch's own "
             "non-obsolete terms. Archive months, not published Bader Lab files. The rebuild uses each release's go.obo\n"
             "throughout, so the dashed 2021-05-28 line marks when the PUBLISHED build changed ontology file, not a change "
             "in these series.", fontsize=7.5, color=TEXT2)
    fig.savefig(Path(outdir) / "go_history.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 3.6))
    for mode, lab, c in (("legacy", "go.obo (current build)", SERIES[1]),
                         ("legacyGoBasic", "go-basic.obo", SERIES[2])):
        for iea, ls in (("no_GO_iea", "-"), ("with_GO_iea", ":")):
            s = t[(t["mode"] == mode) & (t.iea == iea)].sort_values("release")
            ax.plot(s["release"], s["dups"], ls=ls, marker="o", color=c,
                    label=f"{lab}, {iea.replace('_GO_iea', ' IEA').replace('_', ' ')}")
    live = pd.read_csv(Path(issue22) / "issue22_summary.tsv", sep="\t")
    for r in live.itertuples():
        c = SERIES[1] if r.ontology == "go.obo" else SERIES[2]
        ax.scatter(pd.Timestamp("2026-11-30"), r.goall_duplicate_ids, marker="*", s=140, color=c, zorder=5)
    ax.annotate("2026-11-30 live inputs,\nlegacy Java in Docker (★)", (pd.Timestamp("2026-11-30"), 1274),
                xytext=(-120, -30), textcoords="offset points", fontsize=7.5, color=TEXT2,
                arrowprops=dict(arrowstyle="-", color=TEXT2, lw=0.8))
    ax.set_ylabel("duplicate GO IDs in GOALL")
    ax.set_title("Issue #22: duplicates come from go.obo's cross-branch part_of links", loc="left")
    ax.legend(fontsize=7.5, loc="center left")
    fig.text(0.01, -0.05, "Same GAF and parser per release; only the ontology file differs. All duplicates are BP "
             "terms written into the MF file.", fontsize=7.5, color=TEXT2)
    fig.savefig(Path(outdir) / "go_issue22.png")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mapping")
    m.add_argument("--results", required=True)
    m.add_argument("--before", default="legacy_master")
    m.add_argument("--after", default="branch_translate")
    m.add_argument("--outdir", required=True)
    g = sub.add_parser("go")
    g.add_argument("--counts", required=True)
    g.add_argument("--issue22", required=True)
    g.add_argument("--outdir", required=True)
    a = ap.parse_args()
    Path(a.outdir).mkdir(parents=True, exist_ok=True)
    if a.cmd == "mapping":
        df = load_calls(a.results)
        paired(df, a.before, a.after, a.outdir)
        unresolved(df, a.outdir)
        impact(a.results, a.before, a.after, a.outdir)
    else:
        go_figs(a.counts, a.issue22, a.outdir)


if __name__ == "__main__":
    main()
