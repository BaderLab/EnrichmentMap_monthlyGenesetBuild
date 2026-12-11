"""Aim 3.1: the checks a release must pass before it is published. Run as the last workflow step:

  pytest tests/release --release-dir build/2026-12/GO_human --hgnc ... --history ... --expect ...

A failed technical or content check fails the run, so Snakemake does not publish. Drift is
reported as a warning for a maintainer to confirm.
"""
import warnings

from conftest import listing


def test_technical(report):
    bad = report[(report["level"] == "technical") & (report["status"] == "FAIL")]
    assert bad.empty, "technical checks failed:\n" + listing(bad)


def test_content(report):
    bad = report[(report["level"] == "content") & (report["status"] == "FAIL")]
    assert bad.empty, "content checks failed:\n" + listing(bad)


def test_drift(report):
    flagged = report[(report["level"] == "drift") & (report["status"] == "WARN")]
    for r in flagged.itertuples():
        warnings.warn(f"drift: {r.check} {r.source} {r.value}% (allowed {r.limit}) {r.detail}")
