#!/bin/bash
#
# Test run of ONE step of the legacy monthly build: Human GO.
#
# It runs the real code. The function definitions and the Human GO block are
# cut out of GeneSetTools/create_genesets_release.sh when this script starts and
# then executed unchanged, so the test can't drift from the production script.
# Both extracts and their SHA-256 are saved next to the output.
#
# What it does NOT do: build any other source, publish (PUBLISH_DIR is never
# reached), post to Slack (it refuses to start if a slack_webhook file exists),
# or touch cron. All output goes to the directory you give it.
#
# Run inside the geneset_build container, with the repo mounted, e.g.
#   docker run --rm -v $HOME/bcb430/repo:/code -v $HOME/bcb430/runs:/runs \
#       geneset_build:<tag> /code/Docker_instance/run_go_only_test.sh /runs/go_live
#
# Cached inputs instead of a live download (the run is then labelled "cached"):
#   GO_CACHED_GAF=/runs/inputs/goa_human.gaf.gz GO_CACHED_OBO=/runs/inputs/go.obo \
#       .../run_go_only_test.sh /runs/go_cached
#
# Exit status: 0 if every expected GMT exists and is non-empty, 1 otherwise.

set -u
OUT=${1:?usage: run_go_only_test.sh OUTPUT_DIR}
TOOLDIR=$(cd "$(dirname "$0")/../GeneSetTools" && pwd)
RELEASE_SCRIPT=${TOOLDIR}/create_genesets_release.sh

if [ -e "${TOOLDIR}/slack_webhook" ]; then
	echo "refusing to run: ${TOOLDIR}/slack_webhook exists and the GO step posts to Slack"
	exit 2
fi
if [ ! -s "${TOOLDIR}/GenesetTools.jar" ]; then
	echo "GenesetTools.jar is missing - build it first with GeneSetTools/build_jar.sh"
	exit 2
fi
if [ -e "${OUT}" ] && [ -n "$(ls -A "${OUT}")" ]; then
	echo "refusing to run: ${OUT} is not empty"
	exit 2
fi
mkdir -p "${OUT}"
OUT=$(cd "${OUT}" && pwd)

# --- extract the production code -------------------------------------------
FUNCS=${OUT}/legacy_functions.sh
GOBLOCK=${OUT}/legacy_go_block.sh
# every function is defined before the first top-level statement (LOCAL=...)
awk '/^LOCAL=/{exit} {print}' "${RELEASE_SCRIPT}" > "${FUNCS}"
# the first "#process GO" block is Human; it ends where the versions are compiled
awk '/^#process GO$/{p=1} p{print} p && /_versions\.txt$/{exit}' "${RELEASE_SCRIPT}" > "${GOBLOCK}"
if ! grep -q "download_GOhuman_data" "${GOBLOCK}" ; then
	echo "could not find the Human GO block in ${RELEASE_SCRIPT}"
	exit 2
fi

MODE=live
if [ -n "${GO_CACHED_GAF:-}" ]; then MODE=cached; fi

{
	echo "mode=${MODE}"
	echo "started=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
	echo "release_script_sha256=$(sha256sum "${RELEASE_SCRIPT}" | cut -d' ' -f1)"
	echo "functions_sha256=$(sha256sum "${FUNCS}" | cut -d' ' -f1)"
	echo "go_block_sha256=$(sha256sum "${GOBLOCK}" | cut -d' ' -f1)"
	echo "jar_sha256=$(sha256sum "${TOOLDIR}/GenesetTools.jar" | cut -d' ' -f1)"
	# the image's git (Ubuntu 20.04) rejects a repo owned by another user, so read .git directly
	head_ref=$(cat "${TOOLDIR}/../.git/HEAD" 2>/dev/null)
	case "$head_ref" in
		ref:*) ref=${head_ref#ref: }
		       commit=$(cat "${TOOLDIR}/../.git/${ref}" 2>/dev/null || grep " ${ref}\$" "${TOOLDIR}/../.git/packed-refs" | cut -d' ' -f1) ;;
		*) commit=$head_ref ;;
	esac
	echo "git_commit=${commit:-unknown}"
	java -version 2>&1 | head -1 | sed 's/^/java=/'
} > "${OUT}/run_info.txt"

# --- same setup as the top of create_genesets_release.sh, rooted in OUT -----
source "${FUNCS}"

dir_name=$(date '+%B_%d_%Y')
CUR_RELEASE=${OUT}/${dir_name}
OUTPUTDIR=${CUR_RELEASE}/Human
UNIPROT=${OUTPUTDIR}/UniProt
EG=${OUTPUTDIR}/entrezgene
SYMBOL=${OUTPUTDIR}/symbol
ENSEMBL=${OUTPUTDIR}/ensembl
SOURCE=${CUR_RELEASE}/SRC
VERSIONS=${CUR_RELEASE}/version
GO=GO; PATHWAYS=Pathways; MIR=miRs; TF=TranscriptionFactors
DISEASE=DiseasePhenotypes; DRUGS=DrugTargets; MISC=Misc
NOIEA=no_GO_iea; WITHIEA=with_GO_iea

mkdir -p "${SOURCE}" "${VERSIONS}" "${UNIPROT}" "${EG}" "${ENSEMBL}" "${SYMBOL}"
for d in "${UNIPROT}" "${EG}" "${SYMBOL}" "${ENSEMBL}"; do createDivisionDirs "$d"; done

if [ "${MODE}" = cached ]; then
	# same file names the live download writes; only the source of the bytes differs
	function download_GOhuman_data {
		echo "[cached GO inputs: ${GO_CACHED_GAF} ${GO_CACHED_OBO}]"
		cp "${GO_CACHED_GAF}" "${GOSRC}/gene_association.goa_human.gz"
		cp "${GO_CACHED_OBO}" "${GOSRC}/go.obo"
		echo "GO_Human (cached) ${GO_CACHED_GAF}" > "${VERSIONS}/GO_Human.txt"
		echo "GO_OBO_FILE (cached) ${GO_CACHED_OBO}" > "${VERSIONS}/GO_OBO_FILE.txt"
	}
fi

# --- run the production GO block ---------------------------------------------
start=$(date +%s)
cd "${CUR_RELEASE}"
source "${GOBLOCK}"
end=$(date +%s)

# keep a copy of the exact inputs used, so a cached rerun can reproduce this one
mkdir -p "${OUT}/inputs"
gzip -c "${SOURCE}/GO/gene_association.goa_human" > "${OUT}/inputs/goa_human.gaf.gz" 2>/dev/null
cp "${SOURCE}/GO/go.obo" "${OUT}/inputs/go.obo" 2>/dev/null
( cd "${OUT}/inputs" && sha256sum * > SHA256SUMS )

# --- check the outputs ---------------------------------------------------------
status=0
: > "${OUT}/gmt_counts.tsv"
for idtype in UniProt entrezgene symbol ensembl; do
	for f in "${OUTPUTDIR}"/${idtype}/GO/Human_GO*.gmt; do
		if [ ! -s "$f" ]; then
			echo "EMPTY OR MISSING: $f"; status=1; continue
		fi
		printf "%s\t%s\t%s\n" "${f#${OUT}/}" "$(wc -l < "$f")" \
			"$(cut -f1 "$f" | awk -F% '{print $NF}' | sort -u | wc -l)" >> "${OUT}/gmt_counts.tsv"
	done
done
n=$(wc -l < "${OUT}/gmt_counts.tsv")
if [ "$n" -ne 32 ]; then
	echo "expected 32 GO GMT files (8 per ID type), found $n"; status=1
fi

{
	echo "finished=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
	echo "runtime_seconds=$((end-start))"
	echo "exit_status=${status}"
} >> "${OUT}/run_info.txt"
cat "${OUT}/run_info.txt"
exit ${status}
