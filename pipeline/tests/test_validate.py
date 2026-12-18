"""Aim 3.1 / 3.2: the release validator and the fault injector, on a small made-up release."""
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import inject_faults  # noqa: E402
import mini_release  # noqa: E402
from validate_release import validate  # noqa: E402


@pytest.fixture()
def env(tmp_path):
    rel = mini_release.write_release(tmp_path / "release")
    hgnc = mini_release.write_hgnc(tmp_path / "hgnc.txt")
    hist = mini_release.write_history(tmp_path / "history.tsv")
    return rel, str(hgnc), str(hist)


def fails(rep):
    return rep[rep["status"] == "FAIL"]


def checks(rep, status):
    return set(rep.loc[rep["status"] == status, "check"])


def edit(path, fn):
    lines = Path(path).read_text().splitlines(keepends=True)
    Path(path).write_text("".join(fn(lines)))


def test_clean_release_passes(env):
    rel, hgnc, hist = env
    rep = validate(rel, hgnc=hgnc, history=hist, full_release=True)
    assert fails(rep).empty, fails(rep).to_string()
    assert "WARN" not in set(rep["status"]), rep[rep["status"] == "WARN"].to_string()


def test_duplicate_ids_across_source_labels(env):
    """Issue #22: the same GO ID under GOBP and GOMF in one GOALL file."""
    rel, hgnc, _ = env
    p = rel / "GO" / "Human_GOALL_no_GO_iea_symbol.gmt"
    p.parent.mkdir()
    p.write_text("a%GOBP%GO:0000001\ta\tGENE1\tGENE2\nb%GOMF%GO:0000001\tb\tGENE3\n")
    rep = validate(rel, hgnc=hgnc)
    bad = fails(rep)
    assert list(bad["check"]) == ["unique_ids"]
    assert "GO:0000001" in bad["detail"].iloc[0]


@pytest.mark.parametrize("change, check", [
    (lambda l: l + [l[0]], "unique_ids"),
    (lambda l: [l[0].split("\t")[0] + "\tset\t\n"] + l[1:], "no_empty_sets"),
    (lambda l: [l[0].rstrip("\n") + "\tGENE1\tGENE1\n"] + l[1:], "no_duplicate_genes"),
    (lambda l: ["no-percent-signs\tx\tGENE1\n"] + l[1:], "name_format"),
    (lambda l: ["only%TWO%FIELDS\tGENE1\n"] + l[1:], "three_fields"),
    (lambda l: l[:5] + [l[5][:20]], "ends_with_newline"),
])
def test_each_structural_error_fails(env, change, check):
    rel, hgnc, _ = env
    edit(rel / "Pathways/Human_REACTOME_symbol.gmt", change)
    rep = validate(rel, hgnc=hgnc)
    assert check in checks(rep, "FAIL")


def test_empty_file_and_missing_expected_file(env):
    rel, hgnc, _ = env
    (rel / "Pathways/Human_PANTHER_symbol.gmt").write_text("")
    rep = validate(rel, hgnc=hgnc, expect=["Pathways/*REACTOME*", "Pathways/*WIKIPATHWAYS*"])
    assert {"file_not_empty", "expected_file"} <= checks(rep, "FAIL")
    assert rep[(rep["check"] == "expected_file") & (rep["status"] == "PASS")]["file"].tolist() == ["Pathways/*REACTOME*"]


def test_invalid_symbols_against_history(env):
    rel, hgnc, hist = env
    back = mini_release.PREV
    edit(rel / "Pathways/Human_REACTOME_symbol.gmt",
         lambda l: [x if i % 2 else "\t".join(back.get(g, g) for g in x.rstrip("\n").split("\t")) + "\n"
                    for i, x in enumerate(l)])
    rep = validate(rel, hgnc=hgnc, history=hist)
    row = rep[(rep["check"] == "valid_genes") & (rep["source"] == "REACTOME")].iloc[0]
    assert row["status"] == "FAIL" and "history" in row["detail"]


def test_ensembl_reference_accepts_alt_haplotype_ids(tmp_path):
    rel = tmp_path / "r"
    rel.mkdir()
    (rel / "Human_X_ensembl.gmt").write_text("a%SRC%1\ta\tENSG00000000001\tENSG00000096150\n")
    hgnc = mini_release.write_hgnc(tmp_path / "hgnc.txt")
    ens = tmp_path / "ens.tsv"
    ens.write_text("gene_stable_id\txref\nENSG00000096150\t6222\n")
    without = validate(rel, hgnc=str(hgnc))
    with_ens = validate(rel, hgnc=str(hgnc), ensembl=[str(ens)])
    pct = lambda r: r.loc[r["check"] == "valid_genes", "value"].iloc[0]  # noqa: E731
    assert pct(without) == 50.0 and pct(with_ens) == 0.0


def test_drift_flags_a_30pct_drop_but_not_normal_change(env):
    rel, hgnc, hist = env
    edit(rel / "Pathways/Human_PANTHER_symbol.gmt", lambda l: l[: int(len(l) * 0.7)])
    rep = validate(rel, hgnc=hgnc, history=hist)
    warn = rep[(rep["status"] == "WARN") & (rep["check"] == "unique_ids_change")]
    assert warn["source"].tolist() == ["PANTHER"]
    assert fails(rep).empty  # drift is for a maintainer to confirm, it does not block


def test_missing_source_and_file_fail_for_a_full_release(env):
    rel, hgnc, hist = env
    (rel / "Pathways/Human_PANTHER_symbol.gmt").unlink()
    rep = validate(rel, hgnc=hgnc, history=hist, full_release=True)
    bad = fails(rep)
    assert set(bad["check"]) == {"expected_file", "source_present"}
    assert "PANTHER" in set(bad["source"])


def test_fault_injector_detects_every_fault_type(env, tmp_path):
    rel, hgnc, hist = env
    df, clean = inject_faults.run(rel, hgnc, hist, trials=6, seed=3, drift_glob="*.gmt",
                                  full_release=True, sens=False)
    assert not clean
    det = df.groupby("fault")["detected"].mean()
    assert set(det.index) == set(inject_faults.FAULTS)
    # a cut that lands exactly on a line end leaves a well-formed, shorter file; every other
    # fault type must always be caught
    assert (det.drop("truncated") == 1.0).all(), df[~df["detected"]].to_string()
    assert det["truncated"] >= 0.8


def test_combined_files_and_wikipathways_ids_do_not_create_drift(tmp_path):
    """Combined files repeat the per-source files; WP123 is an ID, not a source."""
    from release_stats import series_table, split_name, summarise_release
    d = tmp_path / "Human" / "symbol" / "Pathways"
    d.mkdir(parents=True)
    wp = "".join(f"P{i}%WikiPathways_20260101%WP{i}%Homo sapiens\tx\tGENE1\tGENE2\n" for i in range(5))
    (d / "Human_WikiPathways_symbol.gmt").write_text(wp)
    (d.parent / "Human_AllPathways_noPFOCR_symbol.gmt").write_text(wp)
    assert split_name("P1%WikiPathways_20260101%WP1%Homo sapiens") == ("WP1", "WP1")
    st = series_table(summarise_release(tmp_path, "2026-01-01"))
    assert st[["series", "unique_ids"]].values.tolist() == [["WIKIPATHWAYS", 5]]
    assert fails(validate(tmp_path)).empty


def test_genes_lost_in_translation_fail(tmp_path):
    hgnc = tmp_path / "hgnc.txt"
    hgnc.write_text("symbol\tstatus\tentrez_id\tensembl_gene_id\tuniprot_ids\tlocus_group\n" + "".join(
        f"GENE{i}\tApproved\t{i}\t\tP{i:05d}\tprotein-coding gene\n" for i in range(1, 41)))
    for ns, genes in (("Entrezgene", [str(i) for i in range(1, 41)]), ("symbol", [f"GENE{i}" for i in range(1, 37)])):
        (tmp_path / f"Human_X_May_01_2026_{ns}.gmt").write_text("a%SRC%1\ta\t" + "\t".join(genes) + "\n")
    rep = validate(tmp_path, hgnc=str(hgnc))
    row = rep[rep["check"] == "genes_kept"].iloc[0]
    assert row["status"] == "FAIL" and row["value"] == 10.0 and "GENE37" in row["detail"]
