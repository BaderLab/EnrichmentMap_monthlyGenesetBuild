"""Aims 1.2, 1.3 and 3.1: assemble a release from this month's builds, one source at a time.

  publish_release.py --month 2026-12 [--build build] [--raw raw] [--releases release]
                     --hgnc raw/reference/hgnc_complete_set.txt [--ensembl ...] [--history H.tsv]

For every source the pipeline builds (GO_human; GO_mouse and GO_rat from Ensembl Compara):

  1. stage its GMT files under the Bader Lab names, plus GOALL files made from the branch files;
  2. run the release checks (validate_release.py) on them;
  3. if they pass, publish them; if the build is missing or a check FAILs, carry forward that
     source's files from the newest earlier release and mark them as carried forward (one failed
     source no longer holds back the others, and nothing broken is published);
  4. write a manifest next to every GMT (source files, checksums, mapping versions, code commit,
     container, validation) and check it against schemas/gmt_manifest.schema.json.

It always writes release/<month>/release_status.tsv and release_summary.md, also when sources
failed, so a bad month still has a report. Exit status 1 only if a source has neither a passing
build nor an earlier release to carry forward.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from validate_release import validate  # noqa: E402

HERE = Path(__file__).resolve().parent
SCHEMA = json.loads((HERE.parent / "schemas" / "gmt_manifest.schema.json").read_text())
BRANCHES, IEAS = ("bp", "mf", "cc"), ("no_GO_iea", "with_GO_iea")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def code_version():
    repo = HERE.parents[1]
    try:
        commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"],
                                    capture_output=True, text=True).stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        commit, dirty = "unknown", None
    return {"git_commit": commit, "git_dirty": dirty}


def container():
    """Set PIPELINE_IMAGE (and PIPELINE_IMAGE_DIGEST) when running in the pipeline container."""
    return {"image": os.environ.get("PIPELINE_IMAGE", "none"),
            "digest": os.environ.get("PIPELINE_IMAGE_DIGEST", "")}


def read_json(p):
    return json.loads(Path(p).read_text()) if Path(p).exists() else None


# ------------------------------------------------------------------ what each source publishes
def plan_go(source, month, build, raw):
    """[(build file, release name, build manifest)] for one GO source."""
    b = Path(build) / month
    items = []
    if source == "GO_human":
        for br in BRANCHES:
            for iea in IEAS:
                stem = f"Human_GO_{br}_{iea}"
                man = b / "GO_human/translated" / f"{stem}.manifest.json"
                items.append((b / "GO_human" / f"{stem}_UniProt.gmt", f"Human/GO/{stem}_UniProt.gmt", None))
                for ns in ("symbol", "entrezgene", "ensembl"):
                    items.append((b / "GO_human/translated" / f"{stem}_{ns}.gmt", f"Human/GO/{stem}_{ns}.gmt", man))
        inputs = [("gaf", Path(raw) / "GO_human" / month / "gaf.download.json"),
                  ("obo", Path(raw) / "GO_human" / month / "obo.download.json")]
        return "Human", items, inputs
    sp = {"GO_mouse": "Mouse", "GO_rat": "Rat"}[source]
    for br in BRANCHES:
        for iea in IEAS:
            stem = f"GO_{br}_{iea}"
            items.append((b / source / f"Ortholog_{stem}.gmt", f"{sp}/GO/{sp}_{stem}_entrezgene.gmt",
                          b / source / f"Ortholog_{stem}.manifest.json"))
    # mouse/rat come from the human gene sets, so their inputs are the human GO downloads
    inputs = [("gaf", Path(raw) / "GO_human" / month / "gaf.download.json"),
              ("obo", Path(raw) / "GO_human" / month / "obo.download.json")]
    return sp, items, inputs


SOURCES = ["GO_human", "GO_mouse", "GO_rat"]


def goall(stage, species):
    """GOALL = the three branch files concatenated, per IEA flavour and namespace (as the legacy build)."""
    made = []
    for iea in IEAS:
        for ns in ("UniProt", "symbol", "entrezgene", "ensembl"):
            parts = [stage / f"{species}/GO/{species}_GO_{br}_{iea}_{ns}.gmt" for br in BRANCHES]
            if all(p.exists() for p in parts):
                out = stage / f"{species}/GO/{species}_GOALL_{iea}_{ns}.gmt"
                out.write_text("".join(p.read_text() for p in parts))
                made.append(out)
    return made


def mapping_info(man):
    m = read_json(man) if man else None
    if not m:
        return {"method": "none (native UniProt IDs from the GAF)"}
    keep = ("method", "uniprot_release", "uniprot_release_date", "hgnc_file_sha256", "ensembl_release",
            "rule", "species")
    return {k: m[k] for k in keep if k in m} | {"build_manifest_sha256": sha256(man)}


def count_sets(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return sum(1 for line in fh if line.strip())


def write_manifest(gmt, rel_root, month, source, status, inputs, mapping, validation, carried_from=None):
    man = {
        "schema_version": "1.0",
        "file": str(Path(gmt).relative_to(rel_root)),
        "sha256": sha256(gmt),
        "gene_sets": count_sets(gmt),
        "release": month,
        "written_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {"name": source, "status": status, "carried_forward_from": carried_from},
        "inputs": inputs,
        "identifier_mapping": mapping,
        "code": code_version(),
        "container": container(),
        "validation": validation,
    }
    jsonschema.validate(man, SCHEMA)
    Path(str(gmt)[:-4] + ".manifest.json").write_text(json.dumps(man, indent=2) + "\n")
    return man


def previous_release(releases, month, source):
    """Newest earlier release in which this source was published (fresh or carried)."""
    for d in sorted((p for p in Path(releases).iterdir() if p.is_dir() and p.name < month), reverse=True):
        st = d / "release_status.tsv"
        if st.exists():
            s = pd.read_csv(st, sep="\t")
            if ((s["source"] == source) & (s["status"].isin(["published", "carried_forward"]))).any():
                return d
    return None


def publish_source(source, a, out, report_dir):
    species, items, inputs_meta = plan_go(source, a.month, a.build, a.raw)
    stage = Path(a.releases) / f".{a.month}.{source}.staging"
    shutil.rmtree(stage, ignore_errors=True)
    missing = [str(src) for src, _, _ in items if not src.exists()]
    status, detail, validation = None, "", {"report": "", "fails": None, "warnings": None}
    if missing:
        status, detail = "failed", f"{len(missing)} build file(s) missing, e.g. {missing[0]}"
    else:
        for src, name, _ in items:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, stage / name)
        goall(stage, species)
        expect = [str(p.relative_to(stage)) for p in sorted(stage.rglob("*.gmt"))]
        rep = validate(stage, hgnc=a.hgnc, history=a.history if species == "Human" else None,
                       expect=expect, ensembl=a.ensembl, drift_glob="*_symbol.gmt")
        rpath = report_dir / f"{source}.validation.tsv"
        rep.to_csv(rpath, sep="\t", index=False)
        fails = int((rep["status"] == "FAIL").sum())
        warns = int(((rep["status"] == "WARN") & (rep["check"] != "history_available")).sum())
        validation = {"report": str(rpath.relative_to(out)), "fails": fails, "warnings": warns}
        status = "failed" if fails else "published"
        if fails:
            detail = "; ".join(sorted(set(rep.loc[rep["status"] == "FAIL", "check"])))

    if status == "published":
        inputs = []
        for role, p in inputs_meta:
            m = read_json(p) or {}
            inputs.append({"role": role, "url": m.get("url", ""), "downloaded_utc": m.get("downloaded_utc", ""),
                           "last_modified": m.get("last_modified"), "sha256": m.get("sha256", "")})
        mans = {name: man for _, name, man in items}
        for gmt in sorted(stage.rglob("*.gmt")):
            rel = str(gmt.relative_to(stage))
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(gmt), dest)
            # a GOALL file is made from branch files that share one mapping: take the bp file's
            man = mans.get(rel) or mans.get(rel.replace("GOALL", "GO_bp"))
            write_manifest(dest, out, a.month, source, "fresh", inputs, mapping_info(man), validation)
        n = len(list(out.glob(f"{species}/GO/*.gmt")))
        shutil.rmtree(stage, ignore_errors=True)
        return {"source": source, "status": "published", "files": n, "from_release": a.month,
                "detail": f"{validation['warnings']} drift warning(s)" if validation["warnings"] else ""}

    shutil.rmtree(stage, ignore_errors=True)
    prev = previous_release(a.releases, a.month, source)
    if prev is None:
        return {"source": source, "status": "missing", "files": 0, "from_release": "",
                "detail": f"build failed ({detail}) and no earlier release to carry forward"}
    n = 0
    for gmt in sorted(prev.glob(f"{species}/GO/*.gmt")):
        dest = out / gmt.relative_to(prev)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(gmt, dest)
        old = read_json(str(gmt)[:-4] + ".manifest.json") or {}
        origin = (old.get("source") or {}).get("carried_forward_from") or prev.name
        write_manifest(dest, out, a.month, source, "carried_forward", old.get("inputs", []),
                       old.get("identifier_mapping", {"method": "unknown"}), validation, carried_from=origin)
        n += 1
    return {"source": source, "status": "carried_forward", "files": n, "from_release": prev.name,
            "detail": f"this month's build failed: {detail}"}


def summary_md(month, status):
    lines = [f"# Gene set release {month}", "",
             "| Source | Status | Files | Files from release | Notes |", "|---|---|---|---|---|"]
    for r in status.itertuples():
        lines.append(f"| {r.source} | {r.status} | {r.files} | {r.from_release} | {r.detail} |")
    bad = status[status["status"] != "published"]
    lines += ["", "All sources were built and passed the release checks." if bad.empty else
              f"{len(bad)} source(s) not built this month: see the notes. Carried-forward files are "
              "last month's and are marked as such in their manifests."]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", required=True, help="YYYY-MM: build/<month> and the release folder name")
    ap.add_argument("--build", default="build")
    ap.add_argument("--raw", default="raw")
    ap.add_argument("--releases", default="release")
    ap.add_argument("--hgnc", required=True)
    ap.add_argument("--ensembl", nargs="*", default=[])
    ap.add_argument("--history", help="release_history.tsv for drift checks of the human files")
    ap.add_argument("--sources", nargs="*", default=SOURCES)
    a = ap.parse_args()
    a.ensembl = tuple(a.ensembl)

    out = Path(a.releases) / a.month
    if out.exists():
        shutil.rmtree(out)
    report_dir = out / "validation"
    report_dir.mkdir(parents=True)
    rows = [publish_source(s, a, out, report_dir) for s in a.sources]
    status = pd.DataFrame(rows)
    status.to_csv(out / "release_status.tsv", sep="\t", index=False)
    (out / "release_summary.md").write_text(summary_md(a.month, status))
    print(status.to_string(index=False))
    sys.exit(1 if (status["status"] == "missing").any() else 0)


if __name__ == "__main__":
    main()
