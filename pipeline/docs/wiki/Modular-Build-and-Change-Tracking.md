# Modular Build and Change Tracking

*Status as of 11 December 2026. Code lives in [`pipeline/`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/tree/master/pipeline).*

This page covers the new Snakemake workflow that runs next to the legacy monthly build (`GeneSetTools/create_genesets_release.sh`), and what it shows about how the gene sets have changed since 2021.

**Short answer to "are we losing GO gene sets?"** The pipeline isn't losing them. The decline comes from GO itself. But every GOALL file has carried about 1,300 duplicate GO IDs since October 2021, and a one-line change fixes that.

---

## Contents

1. [Why a new workflow](#why-a-new-workflow)
2. [How it is organised](#how-it-is-organised)
3. [Running it](#running-it)
4. [Findings](#findings)
   - [GO gene set decline](#1-go-gene-set-decline)
   - [Duplicate GO IDs (issue #22)](#2-duplicate-go-ids-issue-22)
   - [Identifier mapping benchmark](#3-identifier-mapping-benchmark)
   - [Cross-species conversion](#4-cross-species-conversion)
   - [Static sources and identifier decay](#5-static-sources-and-identifier-decay)
   - [Failure isolation](#6-failure-isolation)
   - [Mapping per source](#7-identifier-mapping-per-source)
   - [Release checks (Aim 3.1)](#8-release-checks-aim-31)
   - [Fault injection (Aim 3.2)](#9-fault-injection-aim-32)
   - [Publishing, carry-forward and manifests (Aims 1.2, 1.3)](#10-publishing-carry-forward-and-manifests-aims-12-13)
   - [Biological validation (Aim 3.3)](#11-biological-validation-aim-33)
5. [Scope](#scope)
6. [Recommendations](#recommendations)
7. [Still to do](#still-to-do)
8. [Caveats](#caveats)

---

## Why a new workflow

The legacy build is one ~2,150-line Bash script that processes every source in a fixed order. When one source breaks, the script keeps going and publishes an incomplete release, and the only fix is to rerun the whole ~18-hour build. Nothing checks the outputs automatically, so problems such as the GO duplicates were only found by people reading the files.

The new workflow:

- runs **one job per source and file**, so a failure stays inside that source;
- **reruns only what is missing** after a fix;
- records a **SHA-256 checksum, URL, download time and `Last-Modified` date** for every downloaded file;
- reads every source from one registry file, `sources.yaml`.

It runs next to the legacy build, which stays the production build (see [Scope](#scope)). GO is fully ported: built, translated, converted to mouse and rat, checked, and published with a manifest per file.

## How it is organised

```
pipeline/
  sources.yaml          one entry per source: URL, format, native ID, parser, live/static
  config.yaml           GO releases, Ensembl release, HGNC months to analyse
  Snakefile             the workflow
  scripts/
    go_build.py             Python port of GOGeneSetFileMaker.java + Ontology.java
    compare_gmt.py          per-gene-set Jaccard parity check
    fetch_url.py            download with retries + checksum
    mapping_benchmark.py    Aim 2.1
    orthology_benchmark.py  Aim 2.1
    go_funnel_report.py     Aim 2.2
    release_history.py      Aim 2.2 (Bader Lab archive)
    source_status.py        Aim 2.3
    mapping_by_source.py    Aim 2.1, per source
    validate_release.py     Aim 3.1: technical, content and drift checks of any folder of GMT files
    inject_faults.py        Aim 3.2: six fault types, detection rates
    false_alarms.py         Aim 3.2: the checks on real published releases
    publish_release.py      Aims 1.2, 1.3: per-source publish, carry-forward, manifests
    bio_validation.R        Aim 3.3: fgsea / GSEA CLI / g:Profiler, legacy vs new
    em_themes.R             Aim 3.3: EnrichmentMap + AutoAnnotate themes in Cytoscape
    nightly_archive.sh      the jobs that may only run 9 pm-8 am ET
  schemas/gmt_manifest.schema.json
  tests/                pytest (tests/release: the release checks as the last workflow step)
  results/aim1-3/       tables (.tsv) and figures (.png)
```

**The GO module matches the legacy Java tool exactly.** On GO release 2026-08-05, all 21,466 no-IEA gene sets are identical (Jaccard = 1) for both UniProt and symbol output.

## Running it

```bash
cd pipeline
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests
```

| Command | What it does | When |
|---|---|---|
| `snakemake -c4 --keep-going monthly_raw` | Download every live source and build GO | any time |
| `snakemake -c4 go_funnel` | Rebuild GO from 17 archived GO releases and count gene sets after each step | any time |
| `snakemake -c4 mapping_benchmark` | Compare four ID-mapping methods | any time |
| `snakemake -c1 orthology_benchmark` | HomoloGene vs Ensembl Compara for mouse and rat | any time |
| `snakemake -c1 source_status` | Classify sources and measure identifier decay | monthly |
| `snakemake -c4 --keep-going translated_go` | Build, translate and convert GO for human, mouse, rat | monthly |
| `snakemake -c1 --forcerun publish publish` | Check each source, publish it or carry it forward, write manifests | monthly, after the build |
| `snakemake -c1 release_history` | Summarise every published release on download.baderlab.org | **9 pm-8 am ET only** |
| `bash scripts/nightly_archive.sh` | release_history + mirror of the newest 12 releases + false alarms + decay | **nightly (cron), 9 pm** |
| `bash scripts/run_bio_validation.sh LEGACY.gmt NEW.gmt OUT` | Aim 3.3 enrichment comparison | any time |

> **Download window.** The Bader Lab download server asks for downloads between 9 pm and 8 am Eastern. `release_history` refuses to start outside that window, stops when it closes, and picks up where it left off the next night.

---

## Findings

### 1. GO gene set decline

**Question:** Unique GO gene sets in the published files fell between 2021 and 2026. Is that GO curation or our pipeline?

**Method:** I rebuilt GO gene sets from 17 archived GO releases (January 2021 to August 2026) with the legacy logic, counting the gene sets left after each step. I compared the counts with a reference that keeps only what GO itself defines: each branch's own, non-obsolete terms.

![GO gene sets per release](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/go_funnel/go_genesets_over_time.png?raw=true)

**Result:** In every release, the legacy build's unique GO IDs (blue) track GO's own count (green) to within 0.31%.

| Jan 2021 to Aug 2026 | No IEA | With IEA |
|---|---|---|
| GO itself (reference) | -1.1% | -5.6% |
| Legacy build, unique GO IDs | -1.2% | -5.6% |
| Legacy build, GOALL **lines** | -2.9% | -7.2% |

**The decline is GO curation, not the pipeline.** The bigger drop you see when counting lines (orange) comes from the duplicates described below. The September 2024 fix that removes NOT-qualified annotations changes the count by only about 40 gene sets.

This chart shows where in the processing the change happens:

![Change per processing stage](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/go_funnel/go_stage_change.png?raw=true)

Annotations grew by 50%, but GO retired 13.6% of its live terms, so annotations now sit on fewer terms.

Data: [`go_stage_change.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/go_funnel/go_stage_change.tsv), [`go_funnel_counts.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/go_funnel/go_funnel_counts.tsv)

### 2. Duplicate GO IDs (issue #22)

**Cause.** When the build propagates genes up the ontology, it follows both `is_a` and `part_of` links, including `part_of` links that cross from one GO branch to another. So when the molecular function (MF) file is built, biological process (BP) terms that an MF term is `part_of` get written into the MF file. GOALL concatenates the BP, MF and CC files, so those terms appear twice, with different gene lists.

**Why it started in October 2021.** The code has done this since 2012. In May 2021, commit `f13239b` switched the ontology file from `gene_ontology.1_2.obo` to the full `go.obo`, which contains the cross-branch links. Those months fall in the archive gap, so October 2021 is the first published release that shows the duplicates.

![Duplicate GO IDs](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/go_funnel/go_duplicates_over_time.png?raw=true)

**Fix.** Running the **same legacy code with `go-basic.obo`** (the GO edition without cross-branch links) gives **0 duplicates in every release**. Its counts match the GO reference to within 15 gene sets. **Adopted in December 2026:** `create_genesets_release.sh` now downloads `go-basic.obo` instead of `go.obo` for human, mouse and rat, as agreed with Ruth.

| Aug 2026 | No IEA | With IEA |
|---|---|---|
| Duplicates with `go.obo` (current) | 1,282 | 1,330 |
| Duplicates with `go-basic.obo` | 0 | 0 |

The same count appears in the live EBI files built this month (Nov 2026): 1,274 / 1,319 duplicates.

### 3. Identifier mapping benchmark

Four methods were compared:

| Method | What it is |
|---|---|
| **legacy** | UniProt ID-mapping REST, as GenesetTools does it (symbol to UniProt with taxId 9606 to Entrez) |
| **bridgedb** | BridgeDb web service (its data: Ensembl 111, built Oct 2024) |
| **ensembl** | Ensembl release 116 mapping files (BioMart was down on 18 Nov 2026) |
| **gprofiler** | g:Profiler g:Convert |

**Test A: UniProt to Entrez** on all 19,776 UniProt accessions in the human GO annotation file, scored against HGNC.

![UniProt mapping](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/mapping/mapping_uniprot.png?raw=true)

| Method | Coverage | Agrees with HGNC | One-to-many |
|---|---|---|---|
| legacy | 95.0% | **95.4%** | **0.5%** |
| ensembl | 94.8% | 94.2% | 1.4% |
| bridgedb | 94.2% | 93.9% | 1.3% |
| gprofiler | 94.5% | 91.8% | 3.7% |

**Test B: symbol to Entrez** on a labelled set of 200 symbols, 50 per category, saved as a regression test in [`symbol_testset.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/mapping/symbol_testset.tsv).

![Symbol test set](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/mapping/mapping_symbol_testset.png?raw=true)

| % correct | Unambiguous | Renamed (previous symbol) | Shared alias (should not guess) | Withdrawn (should not map) |
|---|---|---|---|---|
| legacy | 98 | **76** | 78 | 100 |
| bridgedb | 94 | 0 | 100 | 100 |
| gprofiler | 94 | 0 | 92 | 100 |

**Takeaways:**

- The legacy UniProt route is the most accurate method for UniProt IDs, the native ID of GO, Reactome and most BioPAX sources.
- It is the only method that resolves **renamed** genes. BridgeDb and g:Profiler don't map previous symbols at all, which matters for old static sources such as KEGG (2011).
- But the legacy route **silently picks one gene for 22% of shared aliases**, so a gene set can quietly gain the wrong gene.
- Its weak point is reproducibility: UniProt's mapping changes every release, and the build doesn't record which release it used.

### 4. Cross-species conversion

Mouse and rat gene sets are converted from human with **HomoloGene**, which NCBI stopped updating in 2014. This test compares it with current **Ensembl Compara** orthologues, measured on human protein-coding genes. It also checks the woodchuck homology table from 2021.

![Cross-species conversion](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/orthology/orthology.png?raw=true)

| | Mouse: HomoloGene | Mouse: Compara | Rat: HomoloGene | Rat: Compara |
|---|---|---|---|---|
| Human genes with an ortholog | 85.6% | **90.8%** | 78.4% | **88.5%** |
| Of those, exactly one ortholog | 97.8% | 95.4% | 98.7% | 94.8% |
| Ortholog IDs retired at NCBI | 0.7% | 0.1% | 1.9% | 0.04% |

Out of 19,298 human protein-coding genes:

- **HomoloGene misses many genes.** Compara finds a mouse ortholog for 1,446 genes that HomoloGene can't convert, and a rat ortholog for 2,676. HomoloGene finds 446 (mouse) and 728 (rat) that Compara doesn't.
- **Where both map a gene, they agree** on the ortholog 98.7% (mouse) and 97.3% (rat) of the time.
- **HomoloGene is decaying**, most clearly in rat: 1.9% of its rat gene IDs no longer exist at NCBI.
- **Woodchuck:** the 2021 homology table covers 90.5% of human protein-coding genes; 0.46% of its human gene IDs are no longer current in HGNC.

So because HomoloGene is frozen, the mouse and rat conversions cover about 5 (mouse) and 10 (rat) percentage points fewer human genes than Compara would. It is slightly less often one-to-one, so the conversion needs a rule for genes with several orthologs.

Data: [`orthology_summary.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/orthology/orthology_summary.tsv)

### 5. Static sources and identifier decay

Every source in `sources.yaml` is classified each month:

| Class | Rule | What the build does |
|---|---|---|
| **active** | default | download and process in full |
| **static** | content unchanged for 12 months | reuse the archived file; re-translate IDs only |
| **unavailable** | download failed in 2 consecutive months | carry the last good version forward and alert maintainers |

Any change of class is flagged `needs_review` for a maintainer to confirm. Current classes: [`source_status.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/status/source_status.tsv).

**Identifier decay** is the share of a static source's genes that no longer match an approved HGNC identifier, measured against HGNC monthly snapshots from 2021 to 2026.

![Identifier decay](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/status/decay.png?raw=true)

| Source | ID type | Genes | Not current (Oct 2026) | After previous-symbol rescue |
|---|---|---|---|---|
| KEGG (July 2011) | symbol | 5,963 | 5.2% | 0.8% |
| NCI-Nature (2014) | UniProt | 2,571 | 1.9% | n/a |
| MSigDB TF targets | Entrez | 19,096 | 1.0% | n/a |
| DrugBank | UniProt | 3,022 | 0.7% | n/a |
| HumanCyc | UniProt | 1,103 | 0.3% | n/a |
| NetPath | Entrez | 1,157 | 0.2% | n/a |
| IOB (July 2011) | Entrez | 861 | 0.1% | n/a |
| MSigDB miR targets | Entrez | 16,874 | 0.1% | n/a |
| MSigDB C2 | Entrez | 3,147 | 0.03% | n/a |

The files of HumanCyc, NetPath, DrugBank and MSigDB are only on the build server, so their native IDs come from the newest published release that still holds them. MSigDB Hallmark is published without its Entrez file, so its decay can't be measured.

Symbols decay much faster than stable IDs, which supports storing stable identifiers alongside symbols. For KEGG, looking up unambiguous previous symbols would recover most of the lost genes.

### 6. Failure isolation

To test failure isolation, Panther's download URL was broken on purpose:

- Panther failed after 3 tries.
- **The other 11 downloads and the GO build all completed.**
- After the URL was restored, the rerun executed **only** the Panther job.

The test also caught a bug in the new GO module. A compressed file saved without a `.gz` ending was read as text and produced 0 gene sets with no error, the same silent-empty failure the legacy build has. Fixed: compression is now detected from the file's contents, and `go_build.py` exits with an error if it writes no gene sets.


### 7. Identifier mapping per source

The benchmark in section 3 used GO's UniProt IDs only. `mapping_by_source.py` repeats it for every source whose native IDs are available: each source's own files, cut to human IDs where a source covers many species (Panther, PathBank, Reactome).

![Mapping per source](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/mapping_by_source/mapping_by_source.png?raw=true)

- **UniProt sources** (GO, Panther, PathBank, Reactome, NCI): the legacy UniProt service is the most accurate for every source (95.7-99.6% agree with HGNC), as for GO.
- **Entrez sources** (WikiPathways, PFOCR, HPO, IOB): BridgeDb, the Ensembl files and g:Profiler all agree with HGNC 97-99.9%.
- **The build's own Entrez route loses genes.** It goes `GeneID -> UniProtKB -> symbol`, and the first step keeps only one accession per gene. In the published symbol files 17-27% of the protein-coding genes of these sources are missing (section 12).
- **Symbols** (KEGG): the adopted method (UniProt + HGNC previous symbols, no guessing) is the most accurate, 99.5%.

Data: [`mapping_by_source.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/mapping_by_source/mapping_by_source.tsv)

### 8. Release checks (Aim 3.1)

`validate_release.py` checks any folder of GMT files at three levels:

| Level | Checks | On failure |
|---|---|---|
| Technical | expected files exist and aren't empty or cut off; every line has 3+ fields; names are `NAME%SOURCE%ID`; for a full release, no file or source of the last release is missing | blocks the release |
| Content | gene set IDs unique per file; no empty sets; no gene twice in a set; genes valid for the namespace (HGNC symbols and Entrez IDs, Ensembl gene IDs from HGNC and the Ensembl release) | blocks the release |
| Drift | month-to-month change of each source's gene set count and median size, against the median + 3 MAD of its own history (at least 1 percentage point) | flagged for a maintainer |

The invalid-gene check uses each source's own history too, because static sources always carry some retired symbols (section 5).

- The checks run as the last workflow step (`publish`) and as a pytest suite (`tests/release`). GitHub Actions runs the pipeline and legacy tests and the checks on a small made-up release on every push (`.github/workflows/tests.yml`).
- **They catch issue #22.** The November build made with `go.obo` fails with 1,274 / 1,319 duplicate IDs in GOALL. The same IDs carry different source labels (GObp / GOmf), so uniqueness is checked per file, not per source.
- They found two things nobody had reported. About 12% of the Ensembl IDs in the GO files are genes on alternate haplotypes of chromosome 6 (e.g. RPS18, OR14J1). They are real Ensembl genes, but HGNC lists only the primary-assembly ID, so the reference had to include the Ensembl release. And the GO Consortium's archived GAFs include RNAcentral (`URS…`) and ComplexPortal (`CPX-…`) rows that the EBI file doesn't have, so archived rebuilds need `go_build.py --db UniProtKB`.

### 9. Fault injection (Aim 3.2)

`inject_faults.py` puts one error into a copy of a clean release, runs the checks, and counts the error as found when the checks report something new. It was run on the GO release of 5 August 2026, built as production now builds it (`go-basic.obo`). The drift history was the 16 GO releases before it (`results/aim3/go_history`). 20 trials per fault type:

| Fault | Detected | Caught by |
|---|---|---|
| Duplicated ID with different genes | **20 / 20** | unique IDs |
| Empty gene set | **20 / 20** | no empty sets |
| Truncated file | **20 / 20** | last line without newline, invalid genes, drift |
| Symbols reverted to previous names (10% of a source) | **20 / 20** | invalid genes |
| Missing source | **20 / 20** | expected files |
| 30% drop in a source's gene sets | **20 / 20** | drift |

The clean release raised nothing. Smaller changes: reverting **2%** of a source's symbols is caught every time, 1% is not. A **5%** drop in gene sets is caught every time.

Data: [`detection.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim3/fault_injection_go_2026-08-05/detection.tsv), [`sensitivity.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim3/fault_injection_go_2026-08-05/sensitivity.tsv), [`trials.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim3/fault_injection_go_2026-08-05/trials.tsv)

**False alarms on real releases:** `false_alarms.py` runs the checks on the newest 12 published human releases (April 2025 to November 2026), each against the releases before it. A finding is *standing* if the same check already failed the month before, and *new* otherwise. Leaving out the first release, which has nothing to compare with:

- **Every new failure was a real defect in the file; none was a false alarm.** There were 62 in 11 releases. Many are minor: one to 19 gene sets that lost all their genes in translation.
- **Every release would have been blocked**, because 18-31 known problems stand every month (duplicate GO IDs, empty gene sets, genes lost in translation, PFOCR names). Blocking only makes sense on *new* failures until those are fixed.
- **The drift warnings do give false alarms.** Of 42 new warnings, many are ordinary source updates or a small median size moving by one gene (6 to 7 genes is +17%).

The checks were corrected on these same releases (WikiPathways pathway IDs were counted as sources, combined files were counted again, and a check for genes lost in translation was added), so these rates are not an independent test.

Data: [`findings.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim3/false_alarms/findings.tsv)

### 10. Publishing, carry-forward and manifests (Aims 1.2, 1.3)

`publish_release.py` assembles a month from the builds, one source at a time:

1. It stages the files under the Bader Lab names, plus GOALL files made from the branch files.
2. It runs the release checks on them.
3. A source that passes is published. A source whose build is missing or fails a check is **carried forward** from the newest earlier release and marked as such. Only a source with nothing to carry forward stops the run.
4. It writes a manifest next to every GMT, checked against `schemas/gmt_manifest.schema.json`. The manifest records:
   - every input (URL, download time, `Last-Modified`, SHA-256)
   - the mapping versions (UniProt release, HGNC file checksum, Ensembl release)
   - the code commit and whether the working tree had changes
   - the container image
   - the validation result

It always writes `release_status.tsv` and `release_summary.md`, also when sources failed.

**December 2026:** GO for human (32 files), mouse (8) and rat (8) was built with `go-basic.obo`, passed every check with no drift warnings, and was published. The November build made with `go.obo` was blocked by the duplicate check. The tests cover a source that fails and is carried forward, a build that fails a check, and a month with nothing to carry forward.

Evidence: [`results/aim1/publish_2026-12`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/tree/master/pipeline/results/aim1/publish_2026-12)

### 11. Biological validation (Aim 3.3)

`run_bio_validation.sh` reruns the protocol's two analyses (Reimand et al. 2019, data from [BaderLab/Cytoscape_workflows](https://github.com/BaderLab/Cytoscape_workflows/tree/master/EnrichmentMapPipeline/data)) with a legacy and a new GO BP file:

- **GSEA** of mesenchymal vs immunoreactive ovarian cancer, with the GSEA 4 CLI (protocol settings) and with `fgsea`.
- **g:Profiler** on the 127 cancer driver genes (ordered query, custom GMT).

It compares the significant gene sets (Jaccard), the enrichment scores (Spearman), and the protocol's subtype themes as positive controls. It gives a cause for every gene set that is significant with only one file. `em_themes.R` builds both enrichment maps in Cytoscape, clusters them into themes with AutoAnnotate, and matches the themes.

The new file is the pipeline's December 2026 release. The legacy file is a published one, October 2026 (intact) or November 2026 (12% of its genes missing, section 12):

| | October vs December | November vs December |
|---|---|---|
| GSEA (fgsea), Jaccard of significant sets | 0.936 | 0.796 |
| GSEA 4 CLI, Jaccard | 0.934 | 0.799 |
| g:Profiler, Jaccard | 0.970 | 0.845 |
| Spearman of the enrichment scores | 0.999 | 0.991 |
| Gene sets significant with only one file | 123 | 512 |
| Positive controls recovered | 7 of 7 | 7 of 7 |

With an intact legacy file, old and new sets support the same biology. With the damaged November file, about one in five significant gene sets differs, and nothing in the file shows that something is wrong. The main themes survive. Every difference has a cause in `discrepant_pathways.tsv`. The EnrichmentMap themes (`em_themes.R`) still need Cytoscape.

### 12. What the published releases contained (Aim 2.2)

`release_history.py` summarised all 189 published human releases (September 2011 to November 2026).

**Genes lost in translation.** `symbol_loss.py` compares each symbol file with the Entrez or UniProt file it was made from:

| Source (November 2026) | Protein-coding genes | Missing from the symbol file |
|---|---|---|
| NetPath | 1,153 | 22.4% |
| IOB | 1,180 | 21.1% |
| HPO (DiseasePhenotypes) | 5,210 | 18.6% |
| WikiPathways | 8,721 | 18.3% |
| PFOCR | 14,247 | 17.0% |

- **TP53, AKT1, ABL1 and ACTB are in none of these symbol files**, in any of the 12 releases checked. TP53 is in 91 WikiPathways gene sets in the Entrez file and in 0 in the symbol file.
- **Cause.** `QueryUniprotREST.java` (`getJobResults`) stores the results with `convertedIds.put(from, <one ID>)`, so when UniProt returns several accessions for a gene, each overwrites the one before. For TP53 only `Q53GA5` is left, which has no gene name. Checked against UniProt on 17 December 2026 for 104 of the lost WikiPathways genes: the last accession gives the right symbol for 5, all accessions together for 104.
- **Since December 2020.** NetPath, IOB, HPO and MSigDB all drop 14-22% in the release of 10 December 2020, the first after the build moved from Synergizer to UniProt (commit `4caf599`, 4 December 2020).
- The UniProt files of these sources carry the same wrong choice of accession. UniProt-native sources (Reactome, Panther, NCI) are not affected.

**Incomplete UniProt answers.** GO files lost about 12% of their protein-coding genes in two releases: BP with IEA in October 2026 (2,030 genes; CC no-IEA lost 1,049) and BP no-IEA in November 2026 (1,955 genes, including AKT1). The other GO files of the same months lost under 1%. The pattern fits UniProt jobs that came back incomplete, which the pipeline's `translate.py` already asks for again and the legacy build doesn't.

**Empty or missing files**

| Release | Problem |
|---|---|
| May, September, October, November 2026 | all six DrugBank files empty |
| September 2025, October and November 2026 | HumanCyc empty |
| November 2025, September, October, November 2026 | MSigDB C2, Hallmark and TF files hold each gene set up to 7 times, mostly without genes (C2: 2,928 of 3,416 lines); the miR file is missing |
| November 2025 | WikiPathways missing |
| 2 March 2026 | one Reactome file empty (a second one is complete) |
| 4 September 2024 | GOALL with IEA has no MF gene sets |
| 10 December 2020 | GOALL files hold every line twice; GO BP has 5 genes in total (fixed the next day) |

In the MSigDB files the gene set name is nested in itself (`X%MSIGDBHALLMARK%X%MSIGDBHALLMARK%X`), which looks like files that were already translated being processed again. That has to be confirmed on the build server.

Data: [`symbol_loss.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/symbol_loss/symbol_loss.tsv), [`release_history.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/release_history/release_history.tsv), [`change_points.tsv`](https://github.com/BaderLab/EnrichmentMap_monthlyGenesetBuild/blob/master/pipeline/results/aim2/release_history/change_points.tsv)

---

## Scope

The proposal's Aim 1.2 deliverable was a workflow *replacing* the legacy cron script. Agreed with Ruth Isserlin (December 2026): the new workflow **runs next to the legacy build**, and the legacy script stays the production build. GO is fully ported. It is built, translated, converted, checked and published by the new workflow, matching the legacy Java tool on all 21,466 no-IEA gene sets. The other sources are downloaded by the new workflow but still parsed by the legacy tools. Porting them is future work (see [Still to do](#still-to-do)). Woodchuck conversion stays in the legacy build.

## Recommendations

1. **Download `go-basic.obo` instead of `go.obo`** in `create_genesets_release.sh`. This removes all ~1,300 duplicate GO IDs (issue #22) without changing any other gene set. *Done (December 2026).*
2. **Keep the UniProt mapping, but record its version** (UniProt release and date) with every release, and save the mapping table used so a release can be rebuilt.
3. **Flag shared aliases** instead of letting the translator pick one gene.
4. **Rescue renamed symbols in static sources** through HGNC previous symbols before translation.
5. **Replace HomoloGene with Ensembl Compara** for mouse and rat conversion, with a rule for one-to-many orthologs and the Ensembl release recorded.
6. **Count unique gene set IDs, not lines**, in summary reports and monitoring.
7. **Run the release checks before every publish** (`validate_release.py` on the release folder, or `pytest tests/release`). They would have blocked every GOALL file with duplicates since October 2021.
8. **Fix the Entrez -> symbol / UniProt translation** in `QueryUniprotREST.java`: keep every accession UniProt returns instead of the last one, or map Entrez IDs directly with HGNC, BridgeDb or the Ensembl files (97-99.9% accurate for these sources). It affects every release since December 2020.
9. **Ask UniProt again for IDs missing from a finished job**, as `translate.py` does, and fail when a symbol file loses more than 5% of its source's genes (the `genes_kept` check).

## Still to do

- Build-log audit: runtimes and failure points of the last six builds (Aim 1.1).

Future work (out of scope, see [Scope](#scope)):

- Port the BioPAX sources (Reactome, Panther, PathBank, HumanCyc, NCI, NetPath, IOB), HPO and DrugBank. They are still parsed by the legacy Java/Perl tools (`*_legacy` in `sources.yaml`).
- Woodchuck conversion in the new workflow.

## Caveats

- The archived GO annotation files come from the GO Consortium (release.geneontology.org). They are copies of the EBI GOA files the live build downloads, so counts may differ slightly from what the build saw at the time.
- `gene_ontology.1_2.obo` isn't archived, so the duplicate timing rests on the code history plus the `go-basic.obo` test, not on a rebuild with the original file.
- Ensembl BioMart was unreachable on 18 Nov 2026, so Ensembl results use the release 116 download files.
- Duplicate counts here come from rebuilds and may differ slightly from the published files (1,296 / 1,344 in April 2026).
- The GO drift history for Aim 3 is rebuilt from archived GO releases (UniProtKB rows only), not taken from published files, until `release_history` has run.
