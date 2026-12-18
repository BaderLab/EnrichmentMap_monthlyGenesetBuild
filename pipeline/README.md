# Modular gene set build (Aim 1) and change tracking (Aim 2)

A Snakemake workflow that sits next to the legacy `GeneSetTools/create_genesets_release.sh`.
It doesn't replace the legacy build yet. Each source is its own job, so one failure no longer
stops the rest, and the Aim 2 analyses run from the same code.

## Setup

```bash
cd pipeline
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests          # GO module tests (toy ontology reproducing issue #22)
```

## What to run

| Command | What it does | When |
|---|---|---|
| `snakemake -c4 --keep-going monthly_raw` | Aim 1.2: downloads every live source in `sources.yaml` (one job per file, retries, SHA-256 + provenance JSON) and builds GO with the Python GO module | any time |
| `snakemake -c4 go_funnel` | Aim 2.2: rebuilds GO from 17 archived GO releases (2021–2026) and counts gene sets after every step | any time |
| `snakemake -c4 mapping_benchmark` | Aim 2.1: legacy UniProt vs BridgeDb vs Ensembl vs g:Profiler, plus a labelled 200-symbol test set | any time |
| `snakemake -c2 translated_go` | Aim 2.1 adopted method: translates this month's GO gene sets to Entrez/symbol/Ensembl (`scripts/translate.py`) and converts them to mouse and rat with Ensembl Compara (`scripts/orthologs.py`). Each output has a `.manifest.json` (UniProt or Ensembl release, counts, checksums) and a `.mapping.tsv` (every ID and what it became) | monthly, after `monthly_raw` |
| `snakemake -c1 orthology_benchmark` | Aim 2.1: HomoloGene (legacy) vs Ensembl Compara for mouse/rat, plus woodchuck table coverage | any time |
| `snakemake -c1 source_status` | Aim 2.3: classifies every source (active/static/unavailable) and plots identifier decay of static sources | monthly, after `monthly_raw` |
| `snakemake -c1 --forcerun publish publish` | Aims 1.2, 1.3, 3.1: checks each source (`validate_release.py`), publishes it or carries it forward from the last release, and writes a manifest per GMT (checked against `schemas/gmt_manifest.schema.json`) into `release/<month>/` | monthly, after `translated_go` |
| `python -m pytest tests/release --release-dir DIR --hgnc ...` | Aim 3.1: the release checks on any folder of GMT files, as a pytest run | before any publish |
| `python scripts/inject_faults.py --release DIR ...` | Aim 3.2: six fault types, detection rates | any time |
| `python scripts/mapping_by_source.py ...` | Aim 2.1: mapping benchmark per source | any time |
| `bash scripts/run_bio_validation.sh LEGACY.gmt NEW.gmt OUT` (+ `Rscript scripts/em_themes.R` with Cytoscape open) | Aim 3.3: GSEA CLI, fgsea, g:Profiler and EnrichmentMap themes, legacy vs new | any time |
| `snakemake -c1 release_history` | Aim 2.2: summarises every published Bader Lab release | **only 9 pm–8 am ET** (the server's rule). It refuses to start outside that window, stops when the window closes, and resumes the next night. |
| `bash scripts/nightly_archive.sh` | release_history, a mirror of the newest 12 releases, then false alarms (3.2) and decay of the static sources not in git (2.3) | **nightly from cron, 9 pm ET** |

## Files

- `sources.yaml`: source registry (Aim 1.1). Adding or retiring a source means editing one entry.
- `scripts/go_build.py`: Python port of `GOGeneSetFileMaker.java` + `Ontology.java`. Checked against the
  Java tool on GO release 2026-08-05: **21,466 / 21,466 no-IEA gene sets identical** for UniProt and symbol output.
  `--mode fixed` keeps each branch to its own non-obsolete terms (the reference for "what GO contains").
- `scripts/compare_gmt.py`: per-gene-set Jaccard parity check between two GMT files.
- `results/aim2/…`: tables (`.tsv`) and figures (`.png`) for each analysis.
- `results/issue_verification/` (not in `master`, 30 MB): the recorded runs behind the issue #22–#53
  checks are kept at tag `issue-verification-evidence-2026-11-30`. The scripts in
  `scripts/issue_verification/` write a fresh copy.

## Findings so far (18 Nov 2026)

**GO decline (2.2): it comes from GO, not from the pipeline.** Across the 17 rebuilt GO releases, the legacy
build's unique GO IDs stay within 0.31% of GO's own count (`go_genesets_over_time.png`). From Jan 2021 to Aug 2026:
legacy −1.2% vs GO −1.1% (no IEA); legacy −5.6% vs GO −5.6% (with IEA). The larger drop that line
counts show (−2.9% / −7.2%) is an artifact of the duplicates. The NOT-filter fix (Sept 2024) removes only
~40 gene sets.

**Duplicates (issue #22): cause found, one-line fix.** The legacy code follows `part_of` links across GO
branches, so the MF file also contains BP terms. That gives ~1,300 duplicate IDs in every GOALL file
(1,282 / 1,330 in Aug 2026). The code has done this since 2012. The duplicates appeared in Oct 2021
because commit `f13239b` (May 2021) switched from `gene_ontology.1_2.obo` to the full `go.obo`, which has
those cross-branch links. Running the **same legacy code with `go-basic.obo`** gives **0 duplicates** in every
release, and its counts match the GO reference to within 15 gene sets (`go_duplicates_over_time.png`).
**Adopted (Dec 2026):** `create_genesets_release.sh` now downloads `go-basic.obo` instead of `go.obo`,
as agreed with Ruth.

**Mapping (2.1).** UniProt → Entrez on 19,776 GO accessions: the legacy UniProt service is the most
accurate (95.4% agree with HGNC, 0.5% one-to-many). Ensembl 94.2%, BridgeDb 93.9%, g:Profiler 91.8%.
On symbols, only the legacy route resolves renamed genes (76%). BridgeDb and g:Profiler resolve 0% of
previous symbols. But the legacy route silently picks one gene for 22% of shared aliases.

**Adopted method (2.1).** `translate.py` keeps UniProt (the most accurate) and fixes what the benchmark
found. It records the UniProt release (2026_04 on 18 Nov 2026) and the full ID table with every build. It
rescues renamed genes through HGNC previous symbols, refuses to guess shared aliases, and keeps both genes when
one protein comes from duplicated genes (e.g. DEFB4A/DEFB4B) instead of one at random. On the 200-symbol test
set it scores 100% unambiguous, 98% renamed, 100% shared alias, 100% withdrawn (legacy: 98 / 76 / 78 / 100).
It also re-asks UniProt for IDs missing from a "finished" job: on 18 Nov 2026 UniProt twice returned a job
with ~1,600 of ~2,600 symbols missing (all mapped fine on the second ask). Without the re-ask, Human GO BP
with-IEA symbol coverage was 90.65% instead of 99.83%. The legacy Java code has no such check.
`orthologs.py` uses Ensembl Compara 116 (one-to-one, plus high-confidence one-to-many). On this month's GO BP
no-IEA sets it maps 90.2% of genes to mouse and 86.2% to rat, vs 88.8% and 81.7% with HomoloGene, and keeps
35 more mouse and 141 more rat gene sets.

**Orthology (2.1).** HomoloGene (legacy, frozen since 2014) finds a mouse ortholog for 85.6% of human
protein-coding genes and a rat ortholog for 78.4%. Ensembl Compara 116 finds 90.8% and 88.5%. Where both map
a gene they agree on the ortholog 98.7% / 97.3% of the time. 1.9% of HomoloGene's rat IDs are retired at NCBI.

**Decay (2.3).** 5.2% of the July 2011 KEGG symbols are no longer approved HGNC symbols; checking previous
symbols would rescue all but 0.8%. NCI-Nature: 1.9% of UniProt IDs; IOB: 0.1% of Entrez IDs.

**Failure isolation (1.2).** With Panther's URL broken on purpose, the other 11 downloads and the GO build
finished. Rerunning after the fix ran only the Panther job.

## Not done yet

- Scope (agreed with Ruth, Dec 2026): the pipeline runs next to the legacy build. GO is fully ported. The
  other sources are downloaded here but still parsed by the legacy Java/Perl tools (`*_legacy` in
  `sources.yaml`). Porting them, and woodchuck conversion, is future work.
- Night jobs ran on 16-17 December 2026 (`release_history`, the mirror, false alarms, decay). Results and the
  genes lost in the published symbol files: `docs/wiki/Modular-Build-and-Change-Tracking.md`, section 12.
- Aim 1.1 build-log audit (needs the logs) and the EnrichmentMap themes of Aim 3.3 (needs Cytoscape).
- Note: Ensembl 116 keeps human-rat pairs only in the human Compara dump and human-mouse pairs only in the
  mouse dump, so `orthology_benchmark.py` reads both.
- Caveats: the archived GO files are the GO Consortium copies of the EBI GOA files the live build downloads.
  BioMart was unreachable on 18 Nov 2026, so the benchmark uses Ensembl 116 release files. BridgeDb's
  data is Ensembl 111 (built Oct 2024).
