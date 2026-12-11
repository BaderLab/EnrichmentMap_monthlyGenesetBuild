"""Aims 1.2, 1.3, 3.1: publishing a month, carrying a failed source forward, and the manifests."""
import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import mini_release  # noqa: E402

SCRIPT = HERE.parent / "scripts" / "publish_release.py"
SCHEMA = json.loads((HERE.parent / "schemas" / "gmt_manifest.schema.json").read_text())
BR, IEA = ("bp", "mf", "cc"), ("no_GO_iea", "with_GO_iea")
N = len(mini_release.GENES)


def uniprot(i):
    digits = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return f"P0{digits[i // 36 % 36]}{digits[i % 36]}A{i % 10}"


def gmt(path, label, offset, ids):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for k in range(6):
        genes = [ids(1 + (offset + k * 7 + j) % N) for j in range(8)]
        lines.append(f"t{offset + k}%GO{label}%GO:{offset + k:07d}\tt\t" + "\t".join(genes) + "\n")
    path.write_text("".join(lines))


def fake_build(root, month, *, skip_mouse=False, dup=False):
    b = root / "build" / month
    ns_ids = {"UniProt": uniprot, "symbol": lambda i: mini_release.GENES[i - 1],
              "entrezgene": lambda i: str(1000 + i), "ensembl": lambda i: f"ENSG{i:011d}"}
    for bi, br in enumerate(BR):
        for iea in IEA:
            off = 3 if (dup and br == "mf") else bi * 100  # dup: MF reuses GO:0000003-5 from BP
            stem = f"Human_GO_{br}_{iea}"
            gmt(b / "GO_human" / f"{stem}_UniProt.gmt", br, off, ns_ids["UniProt"])
            for ns in ("symbol", "entrezgene", "ensembl"):
                gmt(b / "GO_human/translated" / f"{stem}_{ns}.gmt", br, off, ns_ids[ns])
            (b / "GO_human/translated" / f"{stem}.manifest.json").write_text(
                json.dumps({"method": "UniProt ID mapping REST", "uniprot_release": "2026_05"}))
            for sp in ("mouse", "rat"):
                if sp == "mouse" and skip_mouse:
                    continue
                gmt(b / f"GO_{sp}" / f"Ortholog_GO_{br}_{iea}.gmt", br, off, ns_ids["entrezgene"])
                (b / f"GO_{sp}" / f"Ortholog_GO_{br}_{iea}.manifest.json").write_text(
                    json.dumps({"method": "compara", "ensembl_release": "116", "species": sp}))
    for role in ("gaf", "obo"):
        p = root / "raw/GO_human" / month / f"{role}.download.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"url": f"https://example.org/{role}", "downloaded_utc": "2026-12-01T00:00:00+00:00",
                                 "last_modified": None, "sha256": "0" * 64}))


def publish(root, month):
    hgnc = mini_release.write_hgnc(root / "hgnc.txt")
    r = subprocess.run([sys.executable, str(SCRIPT), "--month", month, "--build", str(root / "build"),
                        "--raw", str(root / "raw"), "--releases", str(root / "release"), "--hgnc", str(hgnc)],
                       capture_output=True, text=True)
    status = pd.read_csv(root / "release" / month / "release_status.tsv", sep="\t").set_index("source")
    return r, status


def test_month_publishes_with_manifests(tmp_path):
    fake_build(tmp_path, "2026-11")
    r, status = publish(tmp_path, "2026-11")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (status["status"] == "published").all()
    rel = tmp_path / "release/2026-11"
    # 6 branch files x 4 namespaces + 2 GOALL x 4 for human; 6 + 2 for mouse and rat
    assert status.loc["GO_human", "files"] == 32 and status.loc["GO_mouse", "files"] == 8
    gmts = sorted(rel.rglob("*.gmt"))
    assert len(gmts) == 48
    for g in gmts:
        man = json.loads(Path(str(g)[:-4] + ".manifest.json").read_text())
        jsonschema.validate(man, SCHEMA)
        assert man["source"]["status"] == "fresh" and man["validation"]["fails"] == 0
    sym = json.loads((rel / "Human/GO/Human_GO_bp_no_GO_iea_symbol.manifest.json").read_text())
    assert sym["identifier_mapping"]["uniprot_release"] == "2026_05"
    assert {i["role"] for i in sym["inputs"]} == {"gaf", "obo"}
    assert "release_summary.md" in {p.name for p in rel.iterdir()}


def test_failed_source_is_carried_forward_and_others_publish(tmp_path):
    fake_build(tmp_path, "2026-11")
    publish(tmp_path, "2026-11")
    fake_build(tmp_path, "2026-12", skip_mouse=True)
    r, status = publish(tmp_path, "2026-12")
    assert r.returncode == 0, r.stdout + r.stderr
    assert status.loc["GO_human", "status"] == "published"
    assert status.loc["GO_rat", "status"] == "published"
    assert status.loc["GO_mouse", "status"] == "carried_forward"
    assert status.loc["GO_mouse", "from_release"] == "2026-11"
    man = json.loads((tmp_path / "release/2026-12/Mouse/GO/Mouse_GO_bp_no_GO_iea_entrezgene.manifest.json").read_text())
    jsonschema.validate(man, SCHEMA)
    assert man["source"] == {"name": "GO_mouse", "status": "carried_forward", "carried_forward_from": "2026-11"}
    assert "GO_mouse" in (tmp_path / "release/2026-12/release_summary.md").read_text()


def test_build_failing_checks_is_not_published(tmp_path):
    """Issue #22-style duplicates: the build exists but fails validation, so last month is kept."""
    fake_build(tmp_path, "2026-11")
    publish(tmp_path, "2026-11")
    fake_build(tmp_path, "2026-12", dup=True)
    r, status = publish(tmp_path, "2026-12")
    assert status.loc["GO_human", "status"] == "carried_forward"
    assert "unique_ids" in status.loc["GO_human", "detail"]
    ok = tmp_path / "release/2026-11/Human/GO/Human_GOALL_no_GO_iea_symbol.gmt"
    assert (tmp_path / "release/2026-12/Human/GO/Human_GOALL_no_GO_iea_symbol.gmt").read_text() == ok.read_text()


def test_nothing_to_carry_forward_fails_the_run(tmp_path):
    fake_build(tmp_path, "2026-12", skip_mouse=True)
    r, status = publish(tmp_path, "2026-12")
    assert r.returncode == 1
    assert status.loc["GO_mouse", "status"] == "missing"
    assert status.loc["GO_human", "status"] == "published"
