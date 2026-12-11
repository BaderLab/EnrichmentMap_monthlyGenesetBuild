#!/bin/bash
#
# Aim 2.1 mapping benchmark on pinned inputs, run through Docker.
#
#   run_mapping_eval.sh GO_RUN_DIR OUT_DIR
#
# GO_RUN_DIR  output of Docker_instance/run_go_only_test.sh (its SRC/GO/*_UniProt.gmt are the
#             current-source input; createGo output, before translation)
# OUT_DIR     where probes, method outputs and results go
#
# Needs (environment, defaults shown):
#   BRANCH_REPO=$HOME/bcb430/repo     checkout of feature/reena-bugfixes with GenesetTools.jar built
#   MASTER_REPO=$HOME/bcb430/master   checkout of master with GenesetTools.jar built
#   BUILD_IMAGE=geneset_build:reena-<sha>   PIPE_IMAGE=geneset_pipeline:reena
set -euo pipefail
GO_RUN=$(cd "$1" && pwd)
OUT=$(mkdir -p "$2" && cd "$2" && pwd)
BRANCH_REPO=${BRANCH_REPO:-$HOME/bcb430/repo}
MASTER_REPO=${MASTER_REPO:-$HOME/bcb430/master}
BUILD_IMAGE=${BUILD_IMAGE:?set BUILD_IMAGE}
PIPE_IMAGE=${PIPE_IMAGE:-geneset_pipeline:reena}
BRANCH_SHA=$(git -C "$BRANCH_REPO" rev-parse --short HEAD)
MASTER_SHA=$(git -C "$MASTER_REPO" rev-parse --short HEAD)
GO_SRC=$(ls -d "$GO_RUN"/*/SRC/GO)

pipe() { docker run --rm --user "$(id -u):$(id -g)" -v "$BRANCH_REPO":/code -v "$OUT":/out -v "$GO_SRC":/gosrc:ro \
             -w /code/pipeline/scripts "$PIPE_IMAGE" "$@"; }
java_translate() {  # repo dir, probe file, oldID
	local repo=$1 probe=$2 old=$3 dir
	dir=$(dirname "$probe")
	docker run --rm -v "$repo":/code:ro -v "$dir":/work -w /work "$BUILD_IMAGE" \
		java -Xmx4G -jar /code/GeneSetTools/GenesetTools.jar translate --gmt "$(basename "$probe")" \
		--organism 9606 --oldID "$old" --newID entrezgene > "$dir/translate_stdout.txt" 2> "$dir/translate_stderr.txt"
}

mkdir -p "$OUT"/{probes,master,branch,translate,results,cache}
cp "$BRANCH_REPO"/GeneSetTools/staticSrcFiles/KEGG/July2011_Human_KEGG_symbol.gmt "$OUT/probes/"
echo "== probes"
pipe python mapping_eval.py probe --gmt /gosrc/Human_GO_bp_with_GO_iea_UniProt.gmt \
	/gosrc/Human_GO_mf_with_GO_iea_UniProt.gmt /gosrc/Human_GO_cc_with_GO_iea_UniProt.gmt \
	/gosrc/Human_GO_bp_no_GO_iea_UniProt.gmt /gosrc/Human_GO_mf_no_GO_iea_UniProt.gmt \
	/gosrc/Human_GO_cc_no_GO_iea_UniProt.gmt --out /out/probes/GOprobe_UniProt.gmt
pipe python mapping_eval.py probe --gmt /out/probes/July2011_Human_KEGG_symbol.gmt \
	--out /out/probes/KEGGprobe_symbol.gmt

UNIPROT_RELEASE=$(curl -sI "https://rest.uniprot.org/uniprotkb/P04637" | tr -d '\r' | awk -F': ' 'tolower($1)=="x-uniprot-release"{print $2}')
echo "UniProt release at start: $UNIPROT_RELEASE"

for side in master branch; do
	repo=$BRANCH_REPO; [ $side = master ] && repo=$MASTER_REPO
	for p in GOprobe_UniProt KEGGprobe_symbol; do
		mkdir -p "$OUT/$side/$p"; cp "$OUT/probes/$p.gmt" "$OUT/$side/$p/"
		old=UniProt; [ $p = KEGGprobe_symbol ] && old=symbol
		s=$(date +%s)
		java_translate "$repo" "$OUT/$side/$p/$p.gmt" $old && rc=0 || rc=$?
		echo "$side $p exit=$rc seconds=$(( $(date +%s)-s ))" | tee -a "$OUT/runs.txt"
	done
done

echo "== translate.py"
s=$(date +%s)
pipe python translate.py --gmt /out/probes/GOprobe_UniProt.gmt --from uniprot --to entrezgene --taxid 9606 \
	--hgnc ../raw/reference/hgnc_complete_set.txt --out /out/translate/GOprobe > "$OUT/translate/GO.log" 2>&1 \
	&& rc=0 || rc=$?
echo "translate GOprobe exit=$rc seconds=$(( $(date +%s)-s ))" | tee -a "$OUT/runs.txt"
s=$(date +%s)
pipe python translate.py --gmt /out/probes/KEGGprobe_symbol.gmt --from symbol --to entrezgene --taxid 9606 \
	--hgnc ../raw/reference/hgnc_complete_set.txt --out /out/translate/KEGGprobe > "$OUT/translate/KEGG.log" 2>&1 \
	&& rc=0 || rc=$?
echo "translate KEGGprobe exit=$rc seconds=$(( $(date +%s)-s ))" | tee -a "$OUT/runs.txt"

HGNC_DATE=$(python3 -c "import json;print(json.load(open('$BRANCH_REPO/pipeline/raw/reference/hgnc_complete_set.txt.json'))['last_modified'])")
common=(--hgnc ../raw/reference/hgnc_complete_set.txt --withdrawn ../raw/reference/withdrawn.txt
	--hgnc-date "$HGNC_DATE" --ens-uniprot ../raw/reference/ensembl_human_uniprot.tsv.gz
	--ens-entrez ../raw/reference/ensembl_human_entrez.tsv.gz --cache /out/cache --outdir /out/results
	--uniprot-dat ../raw/reference/uniprot_2026_04_HUMAN_9606_idmapping.dat.gz --uniprot-dat-release 2026_04
	--master-commit "$MASTER_SHA" --branch-commit "$BRANCH_SHA" --uniprot-release "$UNIPROT_RELEASE")
echo "== evaluate"
pipe python mapping_eval.py evaluate --source GO_2026-11-30 --input-ns uniprot \
	--probe /out/probes/GOprobe_UniProt.gmt --gmts /gosrc/Human_GO_bp_no_GO_iea_UniProt.gmt \
	/gosrc/Human_GO_mf_no_GO_iea_UniProt.gmt /gosrc/Human_GO_cc_no_GO_iea_UniProt.gmt \
	--legacy-master /out/master/GOprobe_UniProt/GOprobe_entrezgene.gmt \
	--legacy-branch /out/branch/GOprobe_UniProt/GOprobe_entrezgene.gmt \
	--translate /out/translate/GOprobe.mapping.tsv "${common[@]}"
pipe python mapping_eval.py evaluate --source KEGG_2011 --input-ns symbol \
	--probe /out/probes/KEGGprobe_symbol.gmt --gmts /out/probes/July2011_Human_KEGG_symbol.gmt \
	--legacy-master /out/master/KEGGprobe_symbol/KEGGprobe_entrezgene.gmt \
	--legacy-branch /out/branch/KEGGprobe_symbol/KEGGprobe_entrezgene.gmt \
	--translate /out/translate/KEGGprobe.mapping.tsv "${common[@]}"
echo "done: $OUT/results"
