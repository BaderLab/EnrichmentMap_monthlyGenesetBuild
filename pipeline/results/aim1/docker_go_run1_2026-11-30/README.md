# Docker run 1: legacy Human GO step on live data, 30 Nov 2026

**Label: live-data run, stopped during translation (UniProt ID-mapping service outage).**

| | |
|---|---|
| Code | `feature/reena-bugfixes` at `aed093a` (Java, Dockerfile and `create_genesets_release.sh` unchanged since then up to `402c401`) |
| Image | `geneset_build:reena-aed093a`, see `image_id.txt` (built with `--build-arg UBUNTU_MIRROR=http://mirror.csclub.uwaterloo.ca/ubuntu`) |
| Jar | `GenesetTools.jar` built in the image by `build_jar.sh` (9 s), see `jars_sha256.txt` |
| Command | `docker run --rm -v <repo>:/code -v <runs>:/runs geneset_build:reena-aed093a /code/Docker_instance/run_go_only_test.sh /runs/go_live_aed093a` |
| Inputs | live: EBI GOA `goa_human.gaf.gz` (generated 2026-11-04, built against GO 2026-10-23) and `current.geneontology.org/ontology/go.obo` (data-version releases/2026-07-26), see `inputs_sha256.txt` |
| Start | 2026-11-30 13:34:38 UTC (`run_info.txt`) |
| Slack | not contacted: no webhook file, so every Slack `curl` failed with `no URL specified` (`container.log`) |
| Publishing / cron | not reached / not touched |

## What happened

1. **Download:** 148 MB GAF and 37 MB OBO in under a minute.
2. **`createGo`:** all six branch × IEA UniProt GMTs written by 13:35 (`createGo_outputs.tsv`: line counts and SHA-256).
   They are **identical to the Snakemake `go_current` output** built from the same bytes (`../parity_2026-11-30/`).
3. **Translation:**
   - The first `translate` call (BP no-IEA, UniProt → symbol) sent 16,913 IDs as 17 UniProt jobs.
   - UniProt left them in `RUNNING`/`NEW`.
   - After 100 status checks (≈8 min, the limit added on this branch) the tool stopped with `Unable to get Finished status from uniprot job:zISrMX2j50` (`translate_process.err`), and the build logged `ERROR: translating ... failed`.
   - The second call was waiting on UniProt when the run was stopped by hand at about 13:52 UTC. `gmt_counts.tsv` was therefore never written, and `run_info.txt` has no end time.
   - `git_commit=unknown` in `run_info.txt` is a bug in the harness (the image's git refuses a repo owned by another user), fixed in `402c401`.

## The outage, separately confirmed

- At 13:52–14:13 UTC, fresh uncached jobs sent from two different networks (the VM and a laptop) stayed `NEW`.
- `rest.uniprot.org/uniprotkb/search` answered in 0.7 s.
- So the ID-mapping job queue was stalled; the network and the build were fine.

Note for the branch code: master's polling loop never gives up (`attempt = attempt++`), while the branch stops after ≈8 min. That is the intended fail-loud behaviour, but on a slow UniProt day it turns a delay into a failed translation. The limit is a Java system property (`-Duniprot.status.max.checks`), so it can be raised with `JAVA_TOOL_OPTIONS` without a code change.
