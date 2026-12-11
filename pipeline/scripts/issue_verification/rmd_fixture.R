# Issues #44-#51: render one revision's Geneset_tracking.Rmd, unchanged, against a fake
# download.baderlab.org and record what happened.
#
#   Rscript rmd_fixture.R RMD HARNESS_TEST OUT CASE CERT KEY
#
# The fake site is built by the same code as GeneSetTools/tests/r/test_geneset_tracking.R
# (that block is read from the harness file): three good releases, and a newest release
# that is a partial build (no summary files, a listed log that 404s). It is served over
# HTTPS at https://download.baderlab.org/EM_Genesets/ - the URL both revisions use -
# which the caller maps to 127.0.0.1 in a --network none container.
#
# CASE  partial     certificate trusted by the system store; render the report
#       unreachable no server at all; render the report
#       untrusted   certificate NOT trusted (self-signed); render the report
#       complete    as partial, but the partial newest release is taken off the site, so
#                   every listed release is a good one (isolates #44 from #47)
args <- commandArgs(TRUE)
rmd <- args[1]; harness <- args[2]; out <- args[3]; case <- args[4]; cert <- args[5]; key <- args[6]
dir.create(out, recursive = TRUE, showWarnings = FALSE)
res <- list(case = case, r_version = R.version.string)
note <- function(k, v) res[[k]] <<- paste(v, collapse = " | ")

# ---- the fake site, built by the harness test's own code ----
work <- file.path(out, "sitework"); dir.create(work, showWarnings = FALSE)
h <- readLines(harness)
a <- which(startsWith(h, 'site <- file.path(work, "site")'))[1]
b <- which(startsWith(h, "free_port <- function"))[1] - 1
if (is.na(a) || is.na(b)) stop("could not find the fake-site block in ", harness)
eval(parse(text = h[a:b]))
srv <- file.path(out, "srv"); dir.create(srv, showWarnings = FALSE)
file.symlink(site, file.path(srv, "EM_Genesets"))
if (case == "complete") {
  unlink(file.path(site, "November_01_2026"), recursive = TRUE)
  idx <- readLines(file.path(site, "index.html"))
  writeLines(idx[!grepl("November_01_2026", idx, fixed = TRUE)], file.path(site, "index.html"))
}
note("site_block_lines", sprintf("%d-%d of %s", a, b, basename(harness)))

if (case != "unreachable") {
  py <- file.path(out, "https_server.py")
  writeLines(c("import http.server, ssl, sys, os, functools",
               "os.chdir(sys.argv[1])",
               "httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 443), http.server.SimpleHTTPRequestHandler)",
               "ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(sys.argv[2], sys.argv[3])",
               "httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)",
               "httpd.serve_forever()"), py)
  system2("bash", c("-c", shQuote(sprintf("python3 %s %s %s %s > %s 2>&1 &", py, srv, cert, key,
                                          file.path(out, "https_server.log")))), wait = TRUE)
  Sys.sleep(2)
}

# ---- render, exactly as create_summaries.sh would (minus pandoc) ----
home <- file.path(out, "home"); dir.create(file.path(home, "figures"), recursive = TRUE)
file.copy(rmd, home)
options(geneset_tracking.download_tries = 2, geneset_tracking.max_wait = 0)  # same for both revisions
err <- NULL; warn <- character()
t0 <- Sys.time()
withCallingHandlers(
  tryCatch(rmarkdown::render(file.path(home, "Geneset_tracking.Rmd"), params = list(species = "Human", home_dir = home),
                             run_pandoc = FALSE, quiet = TRUE, envir = new.env(), intermediates_dir = home,
                             knit_root_dir = home),
           error = function(e) err <<- conditionMessage(e)),
  warning = function(w) { warn <<- c(warn, conditionMessage(w)); invokeRestart("muffleWarning") })
note("render_seconds", round(as.numeric(difftime(Sys.time(), t0, units = "secs")), 1))
note("render_error", if (is.null(err)) "none" else gsub("[\r\n]+", " ", err))
note("warnings", if (length(warn)) unique(substr(warn, 1, 160)) else "none")

png(file.path(out, "blank.png"), width = 600, height = 600, pointsize = 14); plot.new(); dev.off()
note("blank_png_bytes", file.size(file.path(out, "blank.png")))
figs <- list.files(file.path(home, "figures"), pattern = "\\.png$", recursive = TRUE, full.names = TRUE)
note("figures", if (length(figs)) sprintf("%s=%d", basename(figs), file.size(figs)) else "none")
md <- list.files(home, pattern = "\\.md$", full.names = TRUE)
mdtext <- if (length(md)) paste(readLines(md[1], warn = FALSE), collapse = "\n") else ""
for (f in c("Overall_geneset_stats.png", "Pathway_identifier_stats.png", "Drugbank_identifier_stats.png",
            "Mir_identifier_stats.png", "Disease_identifier_stats.png"))
  note(paste0("in_report:", f), grepl(f, mdtext, fixed = TRUE))
logs <- list.files(home, pattern = "\\.log$", full.names = TRUE)
note("downloaded_logs", if (length(logs)) sprintf("%s=%d", basename(logs), file.size(logs)) else "none")
note("ssl_verify_off_in_rmd", any(grepl("ssl.verify(peer|host) *= *FALSE", readLines(rmd))))

writeLines(sprintf("%s\t%s", names(res), unlist(res)), file.path(out, "result.tsv"))
cat(readLines(file.path(out, "result.tsv")), sep = "\n")
