# Issue #22 verification runs (30 Nov 2026)

GitHub issue: https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/issues/22 (opened by mziehm; duplicate GO IDs in GOALL).

All six runs execute the **production Human GO block** of `GeneSetTools/create_genesets_release.sh`, unchanged, inside the build image `geneset_build:reena-aed093a` (`sha256:cbb5780a2ded00d0a93c40b18e5ff732bc5114532d5a5fa17cce1bdb9c692d6f`). They go through `Docker_instance/run_go_only_test.sh` with `GO_STOP_AFTER_CREATEGO=1`: createGo for 3 branches × 2 IEA settings, then the block's own UniProt GOALL `cat` lines. The runs had:
- no UniProt web service and no translation;
- no Slack (no webhook file);
- no publishing.

Driver: `pipeline/scripts/issue_verification/run_issue22.sh` (commit `b918aa8`). The extracted GO block that ran is in `runs/legacy_go_block_as_run.sh`; it's identical on master and the branch (`go_block_sha256=73aa6d41…`).

| Run | Code | Inputs | Ontology given to createGo |
|---|---|---|---|
| I22-01 | master `11c38c7` | pinned | go.obo |
| I22-02 | branch `b918aa8` | pinned | go.obo |
| I22-03 | branch `b918aa8` | pinned | go-basic.obo |
| I22-04 | master `11c38c7` | pinned | go-basic.obo |
| I22-05 | branch `b918aa8` | original | go.obo |
| I22-06 | branch `b918aa8` | original | go-basic.obo |

**Pinned inputs:** GAF and both ontologies from GO release 2026-08-05: GAF generated 2026-07-28 against GO 2026-07-26; ontologies `data-version: releases/2026-07-26`. Checksums are in `pinned_inputs_SHA256SUMS`; URLs in `pinned_inputs_SOURCES.txt`.

**Original inputs:** the 30 Nov live EBI GAF (generated 2026-11-04, built against GO 2026-10-23) with the same two ontology files. These are the inputs behind the earlier "37 / 4" numbers. Checksums are in `runs/I22-05/inputs_SHA256SUMS`.

## Files

| File | Contents |
|---|---|
| `runs.tsv` | One row per run: command, commit, image ID, UTC start and end, exit code. Host paths are replaced with `<placeholders>` |
| `runs/<id>/` | `run_info.txt` (script, block, jar and harness SHA-256; commit; Java; runtime; exit), `container.log`, `gmt_counts.tsv`, `gmt_SHA256SUMS`, `inputs_SHA256SUMS` |
| `master_vs_branch.txt` | Byte comparison of all 8 UniProt GMTs, master vs branch |
| `analysis/goall_compare.tsv` | GOALL before/after per pair and IEA setting: duplicates, IDs removed or added, membership changes |
| `analysis/goall_examples_*.txt` | Full rows of GO:0051716 (the reporter's example) and GO:0009106 |
| `analysis/goall_removed_*.tsv` | GO IDs that leave GOALL with go-basic.obo |
| `analysis/report_{pinned,original}/` | `issue22_report.py` output: per-branch-file breakdown, every duplicate, GAF/ontology mismatch |
| `gmt/` | GOALL UniProt files from I22-02 (go.obo) and I22-03 (go-basic.obo), gzipped |
