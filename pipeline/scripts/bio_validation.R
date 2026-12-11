# Aim 3.3: do legacy and new gene sets support the same biology?
#
#   Rscript scripts/bio_validation.R --ranks raw/protocol/Supplementary_Table2_MesenvsImmuno_RNASeq_ranks.rnk \
#       --drivers raw/protocol/Supplementary_Table1_Cancer_drivers.txt \
#       --legacy LEGACY.gmt --new NEW.gmt --outdir results/aim3/bio_validation [--gsea-legacy DIR --gsea-new DIR]
#
# Reruns the two analyses of the enrichment protocol (Reimand et al. 2019) with each gene set file:
#   1. GSEA of mesenchymal vs immunoreactive ovarian cancer (ranked list), with fgsea
#      (gene sets of 15-200 genes, as the protocol), and optionally the GSEA 4 CLI reports
#   2. g:Profiler on the 127 cancer driver genes (ordered query, BH FDR, custom GMT upload)
# and compares them: Jaccard index of the significant gene sets (FDR < 0.05), Spearman correlation
# of the GSEA normalised enrichment scores, the protocol's positive-control themes, and a cause for
# every gene set that is significant with only one file.
suppressPackageStartupMessages({
  library(fgsea)
  library(gprofiler2)
  library(data.table)
})

args <- commandArgs(trailingOnly = TRUE)
opt <- function(name, default = NULL) {
  i <- match(paste0("--", name), args)
  if (is.na(i)) default else args[i + 1]
}
ranks_file <- opt("ranks"); drivers_file <- opt("drivers")
gmt <- list(legacy = opt("legacy"), new = opt("new"))
outdir <- opt("outdir"); dir.create(outdir, recursive = TRUE, showWarnings = FALSE)
gsea_dirs <- list(legacy = opt("gsea-legacy"), new = opt("gsea-new"))
FDR <- 0.05

read_gmt <- function(path) {
  lines <- readLines(path, warn = FALSE)
  parts <- strsplit(lines, "\t", fixed = TRUE)
  sets <- lapply(parts, function(p) unique(p[-(1:2)][p[-(1:2)] != ""]))
  names(sets) <- vapply(parts, `[`, "", 1)
  sets
}
set_id <- function(n) sub("^.*%", "", n)   # NAME%SOURCE%ID -> ID, so files can be matched

sets <- lapply(gmt, read_gmt)
ids <- lapply(sets, function(s) setNames(names(s), set_id(names(s))))

# ---------------------------------------------------------------- 1. GSEA (fgsea)
rnk <- fread(ranks_file)
stats <- setNames(rnk[[2]], rnk[[1]])
stats <- stats[!duplicated(names(stats))]
set.seed(42)
gsea <- lapply(names(sets), function(k) {
  r <- fgsea(pathways = sets[[k]], stats = stats, minSize = 15, maxSize = 200, eps = 0)
  r <- r[, .(pathway, id = set_id(pathway), size, NES, pval, padj)]
  fwrite(r, file.path(outdir, sprintf("fgsea_%s.tsv", k)), sep = "\t")
  r
})
names(gsea) <- names(sets)

# GSEA 4 CLI reports, if given: gsea_report_for_na_pos_*.tsv / _neg_
read_cli <- function(dir) {
  if (is.null(dir)) return(NULL)
  fs <- list.files(dir, pattern = "^gsea_report_for_na_(pos|neg)_.*\\.tsv$", recursive = TRUE, full.names = TRUE)
  if (!length(fs)) return(NULL)
  r <- rbindlist(lapply(fs, fread), fill = TRUE)
  r[, .(pathway = NAME, id = set_id(NAME), NES = as.numeric(NES), padj = as.numeric(`FDR q-val`))]
}
cli <- lapply(gsea_dirs, read_cli)

# ---------------------------------------------------------------- 2. g:Profiler on driver genes
drivers <- strsplit(gsub("\r", "\n", paste(readLines(drivers_file, warn = FALSE), collapse = "\n")), "\n")[[1]]
drivers <- unique(trimws(drivers[drivers != ""]))
gp <- lapply(names(gmt), function(k) {
  org <- upload_GMT_file(gmtfile = gmt[[k]])
  r <- gost(query = drivers, organism = org, ordered_query = TRUE, correction_method = "fdr",
            user_threshold = 1, significant = FALSE, domain_scope = "annotated")$result
  r <- as.data.table(r)[, .(pathway = term_id, id = set_id(term_id), term_size, intersection_size, padj = p_value)]
  r <- r[term_size >= 5 & term_size <= 350]     # the protocol's size filter
  fwrite(r, file.path(outdir, sprintf("gprofiler_%s.tsv", k)), sep = "\t")
  r
})
names(gp) <- names(gmt)

# ---------------------------------------------------------------- comparisons
jaccard <- function(a, b) if (length(union(a, b))) length(intersect(a, b)) / length(union(a, b)) else NA
sig <- function(r) unique(r[padj < FDR, id])
cmp <- list()
add <- function(analysis, l, n) {
  sl <- sig(l); sn <- sig(n)
  m <- merge(l, n, by = "id", suffixes = c("_legacy", "_new"))
  rho <- if ("NES_legacy" %in% names(m)) suppressWarnings(cor(m$NES_legacy, m$NES_new, method = "spearman")) else NA
  cmp[[analysis]] <<- data.table(analysis = analysis, sig_legacy = length(sl), sig_new = length(sn),
                                 sig_both = length(intersect(sl, sn)), jaccard = round(jaccard(sl, sn), 3),
                                 tested_both = nrow(m), spearman_NES = round(rho, 3))
}
add("GSEA (fgsea)", gsea$legacy, gsea$new)
if (!is.null(cli$legacy) && !is.null(cli$new)) add("GSEA (GSEA 4 CLI)", cli$legacy, cli$new)
add("g:Profiler (127 drivers)", gp$legacy, gp$new)
summary <- rbindlist(cmp)
fwrite(summary, file.path(outdir, "comparison.tsv"), sep = "\t")
print(summary)

# positive controls: the protocol's subtype themes (GO BP terms) must be significant, in the
# right direction (NES > 0 = mesenchymal, NES < 0 = immunoreactive), with both files
controls <- data.table(
  id = c("GO:0030198", "GO:0001525", "GO:0030199", "GO:0060337", "GO:0034340", "GO:0002250", "GO:0050852"),
  theme = c("extracellular matrix organization", "angiogenesis", "collagen fibril organization",
            "type I interferon-mediated signaling", "response to type I interferon", "adaptive immune response",
            "T cell receptor signaling pathway"),
  expected = c("mesenchymal", "mesenchymal", "mesenchymal", "immunoreactive", "immunoreactive",
               "immunoreactive", "immunoreactive"))
for (k in names(gsea)) {
  g <- gsea[[k]][, .(id, NES, padj)]
  controls <- merge(controls, setnames(g, c("NES", "padj"), paste0(c("NES_", "padj_"), k)), by = "id", all.x = TRUE)
}
controls[, recovered_legacy := !is.na(padj_legacy) & padj_legacy < FDR &
           ifelse(expected == "mesenchymal", NES_legacy > 0, NES_legacy < 0)]
controls[, recovered_new := !is.na(padj_new) & padj_new < FDR &
           ifelse(expected == "mesenchymal", NES_new > 0, NES_new < 0)]
fwrite(controls, file.path(outdir, "positive_controls.tsv"), sep = "\t")
print(controls[, .(theme, expected, NES_legacy, padj_legacy, NES_new, padj_new, recovered_legacy, recovered_new)])

# every gene set significant with only one file, and why
explain <- function(analysis, l, n, lo = 15, hi = 200) {
  sl <- sig(l); sn <- sig(n)
  only <- c(setdiff(sl, sn), setdiff(sn, sl))
  if (!length(only)) return(NULL)
  rbindlist(lapply(only, function(i) {
    in_l <- i %in% names(ids$legacy); in_n <- i %in% names(ids$new)
    gl <- if (in_l) sets$legacy[[ids$legacy[[i]]]] else character()
    gn <- if (in_n) sets$new[[ids$new[[i]]]] else character()
    q_other <- if (i %in% sl) n[id == i, padj] else l[id == i, padj]
    tested_l <- i %in% l$id; tested_n <- i %in% n$id
    cause <- if (!in_l || !in_n) {
      "gene set only in one file (GO term added/retired or only in one build)"
    } else if (!tested_l || !tested_n) {
      sprintf("size moved across the %d-%d limit (%d vs %d genes in the ranked list)", lo, hi,
              length(intersect(gl, names(stats))), length(intersect(gn, names(stats))))
    } else if (length(q_other) && !is.na(q_other[1]) && q_other[1] < 2 * FDR) {
      sprintf("borderline: FDR %.3f with the other file", q_other[1])
    } else if (jaccard(gl, gn) < 0.95) {
      sprintf("members changed (Jaccard %.2f; %d genes only legacy, %d only new)", jaccard(gl, gn),
              length(setdiff(gl, gn)), length(setdiff(gn, gl)))
    } else {
      "same members (Jaccard >= 0.95): permutation noise / multiple-testing set changed"
    }
    data.table(analysis = analysis, id = i, name = sub("%.*$", "", c(ids$legacy[i], ids$new[i])[!is.na(c(ids$legacy[i], ids$new[i]))][1]),
               significant_in = if (i %in% sl) "legacy only" else "new only",
               genes_legacy = length(gl), genes_new = length(gn), member_jaccard = round(jaccard(gl, gn), 3),
               fdr_other = if (length(q_other)) signif(q_other[1], 3) else NA, cause = cause)
  }))
}
disc <- rbindlist(list(explain("GSEA (fgsea)", gsea$legacy, gsea$new),
                       explain("g:Profiler (127 drivers)", gp$legacy, gp$new, 5, 350)), fill = TRUE)
fwrite(disc, file.path(outdir, "discrepant_pathways.tsv"), sep = "\t")
if (nrow(disc)) print(disc[, .N, by = .(analysis, cause = sub(" \\(.*|:.*", "", cause))])
cat(sprintf("\n%d discrepant gene sets, all with a cause assigned: %s\n", nrow(disc),
            if (nrow(disc)) all(!is.na(disc$cause)) else TRUE))
