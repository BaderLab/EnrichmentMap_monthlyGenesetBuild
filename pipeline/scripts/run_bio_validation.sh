#!/bin/bash
# Aim 3.3: GSEA 4 CLI (GSEAPreranked, protocol parameters) + fgsea + g:Profiler for a legacy and a new
# gene set file, then the comparison (scripts/bio_validation.R).
#
#   scripts/run_bio_validation.sh LEGACY.gmt NEW.gmt OUTDIR
#
# Needs raw/protocol/ (the protocol's ranked list and driver genes, from
# github.com/BaderLab/Cytoscape_workflows) and GSEA 4.3.3 in raw/tools/GSEA_4.3.3.
set -eu
LEGACY=$1; NEW=$2; OUT=$3
RNK=raw/protocol/Supplementary_Table2_MesenvsImmuno_RNASeq_ranks.rnk
DRV=raw/protocol/Supplementary_Table1_Cancer_drivers.txt
GSEA=raw/tools/GSEA_4.3.3/gsea-cli.sh
mkdir -p "$OUT"
for k in legacy new; do
	gmt=$LEGACY; [ $k = new ] && gmt=$NEW
	rm -rf "$OUT/gsea_$k"
	# protocol: 1000 permutations, gene sets of 15-200 genes, weighted scoring, no collapsing
	$GSEA GSEAPreranked -gmx "$gmt" -rnk $RNK -nperm 1000 -set_min 15 -set_max 200 \
		-collapse No_Collapse -mode Max_probe -norm meandiv -scoring_scheme weighted \
		-rnd_seed 12345 -make_sets false -plot_top_x 0 -create_svgs false -zip_report false \
		-rpt_label $k -out "$OUT/gsea_$k" > "$OUT/gsea_$k.log" 2>&1
done
Rscript scripts/bio_validation.R --ranks $RNK --drivers $DRV --legacy "$LEGACY" --new "$NEW" --outdir "$OUT" \
	--gsea-legacy "$OUT/gsea_legacy" --gsea-new "$OUT/gsea_new"
