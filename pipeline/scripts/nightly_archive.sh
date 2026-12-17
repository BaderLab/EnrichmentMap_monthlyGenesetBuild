#!/bin/bash
# Night-time jobs against the Bader Lab download server (it asks for downloads 9 pm - 8 am ET).
# Each step resumes where it stopped, so run it every night until it reports everything done:
#
#   crontab:  5 21 * * *  cd /path/to/repo/pipeline && bash scripts/nightly_archive.sh >> logs_nightly.txt 2>&1
#
#   1. release_history (Aim 2.2): counts for every published release (summaries only, no files kept)
#   2. fetch_published: the newest 12 releases' human GMTs and build logs (Aims 1.1, 2.3, 3.2)
#   3. once both are complete: false alarms of the release checks (3.2), decay of the static
#      sources that are not in git (2.3)
set -u
cd "$(dirname "$0")/.."
PY=${PY:-python3}
[ -x .venv/bin/python ] && PY=.venv/bin/python && export PATH="$PWD/.venv/bin:$PATH"
ARCHIVE=https://download.baderlab.org/EM_Genesets/
echo "=== $(TZ=America/Toronto date) nightly archive run"

snakemake -c1 release_history && hist_done=1 || hist_done=0
$PY scripts/fetch_published.py --archive $ARCHIVE --out raw/published --releases 12 && pub_done=1 || pub_done=0
echo "release_history done=$hist_done  fetch_published done=$pub_done"

if [ $hist_done = 1 ] && [ $pub_done = 1 ]; then
	latest=$(ls -d raw/published/*/ | $PY -c 'import sys; from datetime import datetime as d
r=[l.strip().rstrip("/") for l in sys.stdin]; print(max(r, key=lambda p: d.strptime(p.split("/")[-1], "%B_%d_%Y")))')
	snakemake -c1 reference_files   # HGNC table for false_alarms; no-op once downloaded
	$PY scripts/false_alarms.py --mirror raw/published --history results/aim2/release_history/release_history.tsv \
		--hgnc raw/reference/hgnc_complete_set.txt --outdir results/aim3/false_alarms
	snakemake -c1 --forcerun source_status source_status --config published="$latest"
	echo "ALL NIGHT JOBS DONE - results in results/aim2/release_history, results/aim3/false_alarms, results/aim2/status"
fi
