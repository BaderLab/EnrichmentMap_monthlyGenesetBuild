#!/bin/bash
#
# Issue #52: start the build image through one revision's docker-entrypoint.sh. Everything
# else is held constant: the same code copy (PR head GeneSetTools) with the same
# pre-built "old" GenesetTools.jar, mounted where the image expects it ($HOMEDIR/
# EnrichmentMap_monthlyGenesetBuild). Records whether ant runs at start-up, the jar's
# SHA-256 before/after, the start-up time and the exit status of the container command.
#
#   run_entrypoint_fixture.sh RUN_ID ENTRYPOINT_REVISION CASE OUT_ROOT
#
# CASE  valid       Java source compiles
#       broken_src  a compile error is added to src/GenesetTools.java in the copy
#       build_step  (PR head only) run GeneSetTools/build_jar.sh on the broken source:
#                   the explicit build step that replaces the start-up rebuild
set -uo pipefail
ID=$1; REV=$2; CASE=$3; ROOT=$(mkdir -p "$4" && cd "$4" && pwd)
HARNESS_REPO=${HARNESS_REPO:-$HOME/bcb430/repo}
IMAGE=${IMAGE:-geneset_build:reena-aed093a}
D=$ROOT/$ID
if [ -e "$D" ]; then echo "$D exists"; exit 2; fi
mkdir -p "$D"/{repo,evidence}
SHA=$(git -C "$HARNESS_REPO" rev-parse "$REV")
HSHA=$(git -C "$HARNESS_REPO" rev-parse HEAD)
git -C "$HARNESS_REPO" archive "$SHA" Docker_instance/docker-entrypoint.sh | tar -x -O > "$D/entrypoint.sh"
chmod 755 "$D/entrypoint.sh"
git -C "$HARNESS_REPO" archive "$HSHA" GeneSetTools | tar -x -C "$D/repo"
cp "$HARNESS_REPO/GeneSetTools/GenesetTools.jar" "$D/repo/GeneSetTools/GenesetTools.jar"   # the "old" jar
if [ "$CASE" != valid ]; then
	printf '\nclass BrokenOnPurpose { this does not compile }\n' >> "$D/repo/GeneSetTools/src/GenesetTools.java"
fi
sha256sum "$D/repo/GeneSetTools/GenesetTools.jar" | cut -d' ' -f1 > "$D/evidence/jar_sha256_before.txt"
HOMEDIR=$(docker image inspect "$IMAGE" --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^HOMEDIR=//p')
IMAGE_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
if [ "$CASE" = build_step ]; then
	INNER="bash $HOMEDIR/EnrichmentMap_monthlyGenesetBuild/GeneSetTools/build_jar.sh; echo command_exit=\$?"
else
	INNER="echo container command ran; echo command_exit=0"
fi
CMD=(docker run --rm --name "entry_$ID" --network none --user "$(id -u):$(id -g)"
	-v "$D/entrypoint.sh":/usr/local/bin/docker-entrypoint.sh:ro
	-v "$D/repo":"$HOMEDIR/EnrichmentMap_monthlyGenesetBuild" "$IMAGE" bash -c "$INNER")
s=$(date -u +%FT%TZ); t0=$(date +%s.%N)
"${CMD[@]}" > "$D/evidence/container.log" 2>&1; rc=$?
t1=$(date +%s.%N); e=$(date -u +%FT%TZ)
echo "$rc" > "$D/evidence/docker_exit"
python3 -c "import sys; print('%.1f' % (float(sys.argv[2]) - float(sys.argv[1])))" "$t0" "$t1" > "$D/evidence/seconds"
sha256sum "$D/repo/GeneSetTools/GenesetTools.jar" | cut -d' ' -f1 > "$D/evidence/jar_sha256_after.txt"
grep -c "BUILD SUCCESSFUL\|BUILD FAILED\|Buildfile:" "$D/evidence/container.log" > "$D/evidence/ant_lines" || true
cp "$D/entrypoint.sh" "$D/evidence/entrypoint_as_run.sh"
[ -f "$ROOT/runs.tsv" ] || printf "run_id\tentrypoint_sha\tcode_sha\tcase\timage_id\tstarted_utc\tfinished_utc\tdocker_exit\tseconds\tcommand\n" > "$ROOT/runs.tsv"
printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" "$ID" "$SHA" "$HSHA" "$CASE" "$IMAGE_ID" "$s" "$e" "$rc" "$(cat "$D/evidence/seconds")" "${CMD[*]}" >> "$ROOT/runs.tsv"
rm -rf "$D/repo/GeneSetTools/staticSrcFiles" "$D/repo/GeneSetTools/lib"
echo "$ID ${SHA:0:7} $CASE docker_exit=$rc seconds=$(cat "$D/evidence/seconds") jar_changed=$([ "$(cat "$D/evidence/jar_sha256_before.txt")" = "$(cat "$D/evidence/jar_sha256_after.txt")" ] && echo no || echo yes) ant_lines=$(cat "$D/evidence/ant_lines")"
