"""Options for the release checks (Aim 3.1). Without --release-dir these tests are skipped, so a
plain `pytest tests` run only runs the unit tests."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))


def pytest_addoption(parser):
    g = parser.getgroup("release checks")
    g.addoption("--release-dir", help="folder of .gmt files to check")
    g.addoption("--hgnc")
    g.addoption("--ensembl", nargs="*", default=[])
    g.addoption("--history")
    g.addoption("--expect", nargs="*", default=[])
    g.addoption("--drift-glob", default="*.gmt")
    g.addoption("--full-release", action="store_true")
    g.addoption("--release-date")
    g.addoption("--report", help="write the full check report (.tsv) here")


@pytest.fixture(scope="session")
def report(request):
    opt = request.config.getoption
    if not opt("--release-dir"):
        pytest.skip("no --release-dir given")
    from validate_release import validate
    rep = validate(opt("--release-dir"), hgnc=opt("--hgnc"), history=opt("--history"),
                   expect=opt("--expect"), date=opt("--release-date"), ensembl=opt("--ensembl"),
                   drift_glob=opt("--drift-glob"), full_release=opt("--full-release"))
    if opt("--report"):
        Path(opt("--report")).parent.mkdir(parents=True, exist_ok=True)
        rep.to_csv(opt("--report"), sep="\t", index=False)
    return rep


def listing(rows: pd.DataFrame):
    return "\n".join(f"  {r.check} {r.file} {r.source} {r.detail}" for r in rows.itertuples())
