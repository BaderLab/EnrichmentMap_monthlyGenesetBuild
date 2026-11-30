# Issue verification evidence (#22-#53)

Evidence behind the wiki page "GitHub Issue Verification". Every run used `--network none`,
fake credentials (`FAKEUSER:FAKEPASS`, a fake Slack URL that is only logged) and a scratch
output directory. Production, the public download site and live Slack were not touched.
Host paths are replaced by `<VM_WORKDIR>` / `<VM_HOME>`, the user id by `<uid:gid>`.

| Folder | Runs | Harness (`pipeline/scripts/issue_verification/`) | Issues |
|---|---|---|---|
| `issue22/` | I22-01..06 | `run_issue22.sh`, `goall_compare.py` | #22 |
| `sandbox/` | SB-01..06 | `run_build_sandbox.sh` (whole `create_genesets_release.sh`, fake internet, publish dir = scratch) | #23-#36, #39, #43 |
| `cron/` | FX-01..12 | `run_cron_fixture.sh` | #42, #43 |
| `uniprot/` | UF-01..20 | `run_uniprot_fixture.sh`, `fake_uniprot_https.py`, `uniprot_summary.py` | #37-#41 |
| `login/` | LG-01..02 | `run_login_fixture.sh` | #36 |
| `rmd/` | RM-01..12 | `run_rmd_fixture.sh`, `rmd_fixture.R` | #44-#51 |
| `entrypoint/` | EP-01..05 | `run_entrypoint_fixture.sh` | #52 |

Each folder has `runs.tsv` (one row per execution: run id, exact tested SHA, harness SHA,
image id, UTC start/finish, exit status, full command) and one `<RUN>/evidence/` folder.
Odd run numbers are the baseline `11c38c7` (master); even ones are the PR branch. The PR
SHAs differ between folders only because verification scripts were committed in between:
`git diff b3487ab 2bf69ef -- GeneSetTools Docker_instance` (excluding tests and
`run_go_only_test.sh`) is empty, so every PR run tested the same build code.

Images: build `geneset_build:reena-aed093a` (`sha256:cbb5780a2ded...`); summaries
`risserlin/bcb420-base-image:winter2022` (R 4.1.2, the production base, `sha256:e36febf9dff8...`);
`issue_verif_r44` (`rocker/tidyverse:4.4.2` + RCurl, test image for #44 only, `sha256:0c4a8225eb48...`).
