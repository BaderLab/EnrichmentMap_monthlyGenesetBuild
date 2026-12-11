#!/bin/bash
#
# Issues #42/#43: run one revision's cron and summary scripts, unchanged, against
# stand-ins, in the build image with --network none.
#
#   run_cron_fixture.sh RUN_ID REVISION CASE OUT_ROOT
#
# CASE  summaries_fail   create_summaries.sh: Mouse render fails (R error), Rat renders empty
#       summaries_ok     create_summaries.sh: all three render
#       cron_fail        create_genesets_cronjob.sh: the build exits 1
#       cron_ok          create_genesets_cronjob.sh: the build exits 0
#       stats_fail       create_genesets_stats_cronjob.sh: create_summaries.sh exits 1
#       stats_ok         create_genesets_stats_cronjob.sh: create_summaries.sh exits 0
#
# Stand-ins (from GeneSetTools/tests/shell): curl = fake_curl.py (logs every Slack post,
# sends nothing), docker = fake R render, perl = no-op. The README destination and the stats
# cron folder are hard-coded server paths in master; scratch folders are mounted at exactly
# those paths, so both revisions run unmodified. Slack webhook = fake URL.
set -uo pipefail
ID=$1; REV=$2; CASE=$3; ROOT=$(mkdir -p "$4" && cd "$4" && pwd)
HARNESS_REPO=${HARNESS_REPO:-$HOME/bcb430/repo}
IMAGE=${IMAGE:-geneset_build:reena-aed093a}
D=$ROOT/$ID
if [ -e "$D" ]; then echo "$D exists"; exit 2; fi
mkdir -p "$D"/{code,readme_dest,stats_dir,home,evidence}
SHA=$(git -C "$HARNESS_REPO" rev-parse "$REV")
git -C "$HARNESS_REPO" archive "$SHA" GeneSetTools | tar -x -C "$D/code"
IMAGE_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
for sp in Human Mouse Rat; do mkdir -p "$D/readme_dest/$sp"; echo "<html>OLD $sp report</html>" > "$D/readme_dest/$sp/README.html"; done

cat > "$D/inner.sh" <<'INNER'
set -u
F=/harness/GeneSetTools/tests/shell/fakes
mkdir -p /tmp/bin
printf '#!/bin/bash\nexec python3 %s/fake_curl.py "$@"\n' "$F" > /tmp/bin/curl
# fake docker, same as tests/shell/test_cron_and_summaries.sh
cat > /tmp/bin/docker <<'EOF'
#!/bin/bash
all="$*"
species=$(echo "$all" | sed -n "s/.*species='\([A-Za-z]*\)'.*/\1/p")
out=$(echo "$all" | sed -n "s/.*output_file='\/home\/rstudio\/projects\/\([^']*\)'.*/\1/p")
echo "processing file: Geneset_tracking.Rmd ($species)"
if [ "${FAKE_DOCKER_FAIL:-}" = "$species" ]; then
	echo "Error in merge(stats_summary_table, stats): fake R failure for $species" >&2
	echo "Execution halted" >&2
	exit 1
fi
if [ "${FAKE_DOCKER_EMPTY:-}" = "$species" ]; then : > "$out"; exit 0; fi
echo "<html>new report for $species</html>" > "$out"
EOF
printf '#!/bin/bash\nexit 0\n' > /tmp/bin/perl
chmod +x /tmp/bin/*
export PATH=/tmp/bin:$PATH FAKE_SLACK_LOG=/evidence/slack.log FAKE_CURL_LOG=/evidence/curl.log FAKE_INTERNET=/tmp
README=/home/geneset-cron/geneset_build_drive/EM_Genesets/current_release
STATS=/home/geneset-cron/em_genesets_code_drive/EnrichmentMap_monthlyGenesetBuild/GeneSetTools/geneset_tracking
(cd $README && for sp in Human Mouse Rat; do printf "%s\t%s\n" $sp "$(cat $sp/README.html)"; done) > /evidence/readme_before.tsv
case "$CASE" in
	summaries_*)
		mkdir -p /tmp/s && cp /code/GeneSetTools/geneset_tracking/create_summaries.sh /tmp/s/ && cd /tmp/s
		[ "$CASE" = summaries_fail ] && export FAKE_DOCKER_FAIL=Mouse FAKE_DOCKER_EMPTY=Rat
		bash ./create_summaries.sh > /evidence/stdout.txt 2>&1; echo $? > /evidence/exit_code
		cp /tmp/s/processing_output_* /evidence/ 2>/dev/null ;;
	cron_*)
		T=/work/home/EnrichmentMap_monthlyGenesetBuild/GeneSetTools; mkdir -p $T
		cp /code/GeneSetTools/create_genesets_cronjob.sh $T/
		echo "https://hooks.slack.test/services/T000/B000/XXXX" > $T/slack_webhook
		rc=0; [ "$CASE" = cron_fail ] && rc=1
		printf '#!/bin/bash\necho "fake build"\nexit %s\n' $rc > $T/create_genesets_release.sh; chmod +x $T/*.sh
		HOMEDIR=/work/home bash $T/create_genesets_cronjob.sh > /evidence/stdout.txt 2>&1; echo $? > /evidence/exit_code ;;
	stats_*)
		cp /code/GeneSetTools/geneset_tracking/create_genesets_stats_cronjob.sh $STATS/
		echo "https://hooks.slack.test/services/T000/B000/XXXX" > $STATS/slack_webhook
		rc=0; [ "$CASE" = stats_fail ] && rc=1
		printf '#!/bin/bash\nexit %s\n' $rc > $STATS/create_summaries.sh; chmod +x $STATS/*.sh
		bash $STATS/create_genesets_stats_cronjob.sh > /evidence/stdout.txt 2>&1; echo $? > /evidence/exit_code ;;
esac
(cd $README && for sp in Human Mouse Rat; do printf "%s\t%s\n" $sp "$(cat $sp/README.html)"; done) > /evidence/readme_after.tsv
touch /evidence/slack.log
INNER

CMD=(docker run --rm --name "fixture_$ID" --network none --user "$(id -u):$(id -g)"
	-v "$D/code":/code:ro -v "$HARNESS_REPO":/harness:ro -v "$D/evidence":/evidence -v "$D/inner.sh":/inner.sh:ro
	-v "$D/readme_dest":/home/geneset-cron/geneset_build_drive/EM_Genesets/current_release
	-v "$D/stats_dir":/home/geneset-cron/em_genesets_code_drive/EnrichmentMap_monthlyGenesetBuild/GeneSetTools/geneset_tracking
	-v "$D/home":/work/home -e CASE="$CASE" "$IMAGE" bash /inner.sh)
s=$(date -u +%FT%TZ)
"${CMD[@]}" > "$D/evidence/container.log" 2>&1
e=$(date -u +%FT%TZ)
[ -f "$ROOT/runs.tsv" ] || printf "run_id\ttested_sha\tcase\tharness_sha\timage_id\tstarted_utc\tfinished_utc\tscript_exit\tcommand\n" > "$ROOT/runs.tsv"
printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" "$ID" "$SHA" "$CASE" "$(git -C "$HARNESS_REPO" rev-parse HEAD)" "$IMAGE_ID" \
	"$s" "$e" "$(cat "$D/evidence/exit_code" 2>/dev/null || echo none)" "${CMD[*]}" >> "$ROOT/runs.tsv"
echo "$ID ${SHA:0:7} $CASE exit=$(cat "$D/evidence/exit_code" 2>/dev/null)"
