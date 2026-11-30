#!/bin/bash
#
# GitHub issue #22 (duplicate GO IDs in GOALL): the production GO block, run through
# Docker_instance/run_go_only_test.sh in the build image, stopped after createGo + GOALL
# (GO_STOP_AFTER_CREATEGO=1, so no UniProt web service, no Slack, no publishing).
#
#   run_issue22.sh RUNS_DIR
#
# Environment (defaults are the development-VM layout):
#   BRANCH_REPO  checkout of feature/reena-bugfixes with GenesetTools.jar built
#   MASTER_REPO  checkout of master with GenesetTools.jar built
#   PINNED       dir with goa_human.gaf.gz, go.obo, go-basic.obo from one GO release
#   ORIGINAL     dir with the 30 Nov inputs (live EBI GAF + go.obo + go-basic.obo)
#   IMAGE        build image tag
#
# Each run writes RUNS_DIR/<run id>/ (run_info.txt, container.log, GMTs) and one row
# to RUNS_DIR/runs.tsv.
set -uo pipefail
RUNS=$(mkdir -p "$1" && cd "$1" && pwd)
BRANCH_REPO=${BRANCH_REPO:-$HOME/bcb430/repo}
MASTER_REPO=${MASTER_REPO:-$HOME/bcb430/master}
PINNED=${PINNED:-$HOME/bcb430/inputs/go_release_2026-08-05}
ORIGINAL=${ORIGINAL:-$HOME/bcb430/runs/issue22_2026-11-30/inputs}
IMAGE=${IMAGE:-geneset_build:reena-aed093a}
IMAGE_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
BR_SHA=$(git -C "$BRANCH_REPO" rev-parse HEAD)
MA_SHA=$(git -C "$MASTER_REPO" rev-parse HEAD)

[ -f "$RUNS/runs.tsv" ] || printf "run_id\tcode\tcommit\tinputs\tgaf\tobo\timage_id\tstarted_utc\tfinished_utc\texit_code\tcommand\n" > "$RUNS/runs.tsv"

run() {  # run_id code(master|branch) inputs(pinned|original) gaf obo
	local id=$1 code=$2 inp=$3 gaf=$4 obo=$5 dir commit legacy=() cmd s e rc
	dir=$PINNED; [ "$inp" = original ] && dir=$ORIGINAL
	commit=$BR_SHA
	if [ "$code" = master ]; then commit=$MA_SHA; legacy=(-v "$MASTER_REPO":/legacy:ro -e LEGACY_REPO=/legacy); fi
	cmd=(docker run --rm --name "issue22_$id" --user "$(id -u):$(id -g)"
		-v "$BRANCH_REPO":/code:ro "${legacy[@]}" -v "$dir":/inputs:ro -v "$RUNS":/runs
		-e GO_STOP_AFTER_CREATEGO=1 -e GO_CACHED_GAF=/inputs/$gaf -e GO_CACHED_OBO=/inputs/$obo
		"$IMAGE" /code/Docker_instance/run_go_only_test.sh /runs/$id)
	s=$(date -u +%FT%TZ)
	"${cmd[@]}" > "$RUNS/$id.container.log" 2>&1; rc=$?
	e=$(date -u +%FT%TZ)
	mv "$RUNS/$id.container.log" "$RUNS/$id/container.log" 2>/dev/null
	printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" "$id" "$code" "${commit:0:7}" "$inp" "$gaf" "$obo" \
		"$IMAGE_ID" "$s" "$e" "$rc" "${cmd[*]}" >> "$RUNS/runs.tsv"
	echo "$id $code $inp $obo exit=$rc $s -> $e"
}

# pinned, compatible release: GAF and both ontologies from GO release 2026-08-05 (ontology 2026-07-26)
run I22-01 master pinned goa_human.gaf.gz go.obo
run I22-02 branch pinned goa_human.gaf.gz go.obo
run I22-03 branch pinned goa_human.gaf.gz go-basic.obo
run I22-04 master pinned goa_human.gaf.gz go-basic.obo
# the 30 Nov inputs behind the earlier "37 / 4" numbers (live EBI GAF built against GO 2026-10-23)
run I22-05 branch original gene_association.goa_human go.obo
run I22-06 branch original gene_association.goa_human go-basic.obo
