# Aim 3.3 (themes): build an enrichment map in Cytoscape for the legacy and the new GSEA results,
# cluster it into themes with AutoAnnotate, and compare the themes.
#
#   (Cytoscape 3.10+ open, with the EnrichmentMap and AutoAnnotate apps installed)
#   Rscript scripts/em_themes.R --outdir results/aim3/bio_validation [--rnk raw/protocol/...rnk]
#
# Reads <outdir>/gsea_legacy and <outdir>/gsea_new (GSEA 4 CLI output of run_bio_validation.sh)
# and the GMT files those runs used. Protocol settings: FDR q < 0.01, similarity cutoff 0.375 with
# the combined coefficient (0.5 Jaccard + 0.5 overlap), MCL clusters labelled by AutoAnnotate.
# Writes themes_<run>.tsv (gene set -> theme), theme_match.tsv (each legacy theme's best match
# among the new themes, by Jaccard of their gene sets) and the two networks as .cys sessions.
suppressPackageStartupMessages({
  library(RCy3)
  library(data.table)
})
args <- commandArgs(trailingOnly = TRUE)
opt <- function(name, default = NULL) { i <- match(paste0("--", name), args); if (is.na(i)) default else args[i + 1] }
outdir <- normalizePath(opt("outdir"))
rnk <- normalizePath(opt("rnk", "raw/protocol/Supplementary_Table2_MesenvsImmuno_RNASeq_ranks.rnk"))
cytoscapePing()

report_files <- function(dir) {
  f <- list.files(dir, pattern = "^gsea_report_for_na_(pos|neg)_.*\\.tsv$", recursive = TRUE, full.names = TRUE)
  rpt <- list.files(dir, pattern = "\\.rpt$", recursive = TRUE, full.names = TRUE)[1]
  gmt <- sub("^param\tgmx\t", "", grep("^param\tgmx\t", readLines(rpt), value = TRUE))
  list(pos = grep("_pos_", f, value = TRUE), neg = grep("_neg_", f, value = TRUE), gmt = gmt)
}

themes <- list()
for (run in c("legacy", "new")) {
  f <- report_files(file.path(outdir, paste0("gsea_", run)))
  closeSession(FALSE)
  commandsRun(sprintf(paste(
    'enrichmentmap build analysisType="gsea" gmtFile="%s" enrichmentsDataset1="%s" enrichments2Dataset1="%s"',
    'ranksDataset1="%s" pvalue=1.0 qvalue=0.01 similaritycutoff=0.375 coefficients=COMBINED combinedConstant=0.5'),
    f$gmt, f$pos, f$neg, rnk))
  net <- getNetworkSuid()
  renameNetwork(paste("EM", run), network = net)
  commandsRun(paste('autoannotate annotate-clusterBoosted clusterAlgorithm=MCL',
                    'labelColumn="EnrichmentMap::GS_DESCR" maxWords=3 network=SUID:', net))
  nodes <- as.data.table(getTableColumns("node", network = net))
  cl <- grep("mclCluster|__autoAnnotate.*[Cc]luster", names(nodes), value = TRUE)[1]
  t <- nodes[, .(gene_set = name, id = sub("^.*%", "", name), cluster = get(cl),
                 nes = get(grep("NES", names(nodes), value = TRUE)[1]))]
  # theme label: the AutoAnnotate label when the cluster has one, else the most common words
  labels <- t[!is.na(cluster), .(label = {
    w <- tolower(unlist(strsplit(gsub("%.*$", "", gene_set), "[^A-Za-z0-9]+")))
    w <- w[nchar(w) > 3 & !w %in% c("regulation", "positive", "negative", "process", "cellular", "response")]
    paste(head(names(sort(table(w), decreasing = TRUE)), 3), collapse = " ")
  }, size = .N, mean_nes = mean(nes)), by = cluster]
  t <- merge(t, labels, by = "cluster", all.x = TRUE)
  fwrite(t, file.path(outdir, sprintf("themes_%s.tsv", run)), sep = "\t")
  saveSession(file.path(outdir, sprintf("em_%s.cys", run)))
  exportImage(file.path(outdir, sprintf("em_%s.png", run)), type = "PNG", zoom = 200)
  themes[[run]] <- t
}

# match each legacy theme (cluster with >= 3 gene sets) to its best new theme
big <- function(t) t[!is.na(cluster), .(ids = list(unique(id)), label = label[1], size = .N, mean_nes = mean_nes[1]), by = cluster][size >= 3]
L <- big(themes$legacy); N <- big(themes$new)
match <- rbindlist(lapply(seq_len(nrow(L)), function(i) {
  j <- vapply(N$ids, function(x) length(intersect(x, L$ids[[i]])) / length(union(x, L$ids[[i]])), 0)
  b <- which.max(j)
  data.table(legacy_theme = L$label[i], legacy_sets = L$size[i], legacy_direction = sign(L$mean_nes[i]),
             new_theme = N$label[b], new_sets = N$size[b], new_direction = sign(N$mean_nes[b]),
             jaccard = round(j[b], 3), matched = j[b] >= 0.5 && sign(L$mean_nes[i]) == sign(N$mean_nes[b]))
}))
fwrite(match, file.path(outdir, "theme_match.tsv"), sep = "\t")
cat(sprintf("%d of %d legacy themes (>= 3 gene sets) have a matching new theme (Jaccard >= 0.5, same direction)\n",
            sum(match$matched), nrow(match)))
print(match[order(-legacy_sets)][1:min(.N, 25)])
