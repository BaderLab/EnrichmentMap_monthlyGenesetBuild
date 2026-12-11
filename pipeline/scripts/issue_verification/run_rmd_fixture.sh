#!/bin/bash
#
# Issues #44-#51: render one revision's Geneset_tracking.Rmd in an R image with
# --network none, against a fake download.baderlab.org (see rmd_fixture.R).
#
#   run_rmd_fixture.sh RUN_ID REVISION CASE IMAGE OUT_ROOT
#
# CASE partial | complete | unreachable | untrusted.  IMAGE: the production summaries base image
# (risserlin/bcb420-base-image:winter2022, R 4.1.2) or an R >= 4.3 image for #44.
# For 'partial' and 'complete' the fake site's certificate is added to the container's CA store
# (update-ca-certificates); for 'untrusted' it is not.
set -uo pipefail
ID=$1; REV=$2; CASE=$3; IMAGE=$4; ROOT=$(mkdir -p "$5" && cd "$5" && pwd)
HARNESS_REPO=${HARNESS_REPO:-$HOME/bcb430/repo}
HERE=$HARNESS_REPO/pipeline/scripts/issue_verification
D=$ROOT/$ID
if [ -e "$D" ]; then echo "$D exists"; exit 2; fi
mkdir -p "$D"/{code,evidence}
SHA=$(git -C "$HARNESS_REPO" rev-parse "$REV")
git -C "$HARNESS_REPO" archive "$SHA" GeneSetTools/geneset_tracking/Geneset_tracking.Rmd | tar -x -C "$D/code"
IMAGE_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
C=$ROOT/certs
if [ ! -s "$C/site.pem" ]; then
	mkdir -p "$C"
	openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=download.baderlab.org" \
		-addext "subjectAltName=DNS:download.baderlab.org" -keyout "$C/site.key" -out "$C/site.pem" 2> /dev/null
fi
cat > "$D/inner.sh" <<'INNER'
set -u
echo '127.0.0.1 download.baderlab.org' >> /etc/hosts
if [ "$CASE" = partial ] || [ "$CASE" = complete ]; then
	cp /certs/site.pem /usr/local/share/ca-certificates/fake_download_site.crt
	update-ca-certificates > /evidence/update_ca.log 2>&1
fi
timeout 900 Rscript /harness_iv/rmd_fixture.R /code/GeneSetTools/geneset_tracking/Geneset_tracking.Rmd \
	/harness_tests/test_geneset_tracking.R /evidence "$CASE" /certs/site.pem /certs/site.key > /evidence/rscript.log 2>&1
echo $? > /evidence/exit_code
rm -rf /evidence/sitework /evidence/srv
chown -R "$HOST_UID" /evidence
INNER
CMD=(docker run --rm --name "rmd_$ID" --network none -v "$D/code":/code:ro -v "$HERE":/harness_iv:ro
	-v "$HARNESS_REPO/GeneSetTools/tests/r":/harness_tests:ro -v "$C":/certs:ro -v "$D/evidence":/evidence
	-v "$D/inner.sh":/inner.sh:ro -e CASE="$CASE" -e HOST_UID="$(id -u):$(id -g)" "$IMAGE" bash /inner.sh)
s=$(date -u +%FT%TZ)
"${CMD[@]}" > "$D/container.log" 2>&1
e=$(date -u +%FT%TZ)
mv "$D/container.log" "$D/evidence/"
[ -f "$ROOT/runs.tsv" ] || printf "run_id\ttested_sha\tcase\timage\timage_id\tharness_sha\tstarted_utc\tfinished_utc\trscript_exit\tcommand\n" > "$ROOT/runs.tsv"
printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" "$ID" "$SHA" "$CASE" "$IMAGE" "$IMAGE_ID" "$(git -C "$HARNESS_REPO" rev-parse HEAD)" \
	"$s" "$e" "$(cat "$D/evidence/exit_code" 2>/dev/null || echo none)" "${CMD[*]}" >> "$ROOT/runs.tsv"
echo "$ID ${SHA:0:7} $CASE $IMAGE exit=$(cat "$D/evidence/exit_code" 2>/dev/null)"
