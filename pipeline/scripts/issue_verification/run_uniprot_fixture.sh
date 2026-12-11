#!/bin/bash
#
# Issues #37-#41: run one revision's GenesetTools (compiled from that revision's src/)
# against a fake UniProt ID-mapping service, in the build image with --network none.
# rest.uniprot.org resolves to 127.0.0.1 inside the container (/etc/hosts line), where
# fake_uniprot_https.py serves HTTPS with a throw-away certificate that only this
# container's Java trust store accepts. The same server, inputs and options are used
# for every revision; master hard-codes https://rest.uniprot.org/idmapping and the PR
# head uses it by default, so neither needs changing.
#
#   run_uniprot_fixture.sh RUN_ID REVISION CASE OUT_ROOT
#
# CASE              server mode  command
#   ok_2500         ok           translate 2,500 UniProt IDs -> symbol
#   ok_2000         ok           translate 2,000 UniProt IDs -> symbol
#   running         running      translate 10 IDs, job never finishes      (bounded: timeout 700 s)
#   run_hang        run_hang     translate 10 IDs, /run never answers      (bounded: timeout 700 s)
#   run_500         run_500      translate 10 IDs, /run answers HTTP 500
#   status_err      status_err   translate 10 IDs, job status ERROR
#   symbol_taxid    ok           translate symbols -> UniProt, organism 9606
#   bad_args        -            translate with an unknown option
#   missing_gmt     -            translate --gmt of a file that does not exist
#   convert_missing -            convertGeneSets --gmt of a file that does not exist
set -uo pipefail
ID=$1; REV=$2; CASE=$3; ROOT=$(mkdir -p "$4" && cd "$4" && pwd)
HARNESS_REPO=${HARNESS_REPO:-$HOME/bcb430/repo}
IMAGE=${IMAGE:-geneset_build:reena-aed093a}
HERE=$HARNESS_REPO/pipeline/scripts/issue_verification
D=$ROOT/$ID
if [ -e "$D" ]; then echo "$D exists"; exit 2; fi
mkdir -p "$D"/{code,work,evidence}
SHA=$(git -C "$HARNESS_REPO" rev-parse "$REV")
git -C "$HARNESS_REPO" archive "$SHA" GeneSetTools/src GeneSetTools/lib | tar -x -C "$D/code"
IMAGE_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
C=$ROOT/certs
if [ ! -s "$C/server.pem" ]; then
	mkdir -p "$C"
	openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=rest.uniprot.org" \
		-addext "subjectAltName=DNS:rest.uniprot.org" -keyout "$C/server.key" -out "$C/server.pem" 2> /dev/null
fi

cat > "$D/inner.sh" <<'INNER'
set -u
echo '127.0.0.1 rest.uniprot.org' >> /etc/hosts
cd /code/GeneSetTools
javac --release 11 -nowarn -encoding UTF-8 -d /tmp/classes -cp "lib/*" src/*.java > /evidence/javac.log 2>&1 \
	|| { echo 95 > /evidence/exit_code; exit 0; }
keytool -importcert -noprompt -alias fake -file /certs/server.pem -keystore /tmp/ts.jks -storepass changeit > /dev/null 2>&1
mode=ok
case "$CASE" in running|run_hang|run_500|status_err) mode=$CASE ;; esac
python3 /harness/fake_uniprot_https.py --port 443 --cert /certs/server.pem --key /certs/server.key \
	--mode $mode --log /evidence/server_requests.jsonl > /evidence/server.log 2>&1 &
for i in $(seq 50); do (echo > /dev/tcp/127.0.0.1/443) 2> /dev/null && break; sleep 0.1; done
cd /work
gmt() { python3 -c "import sys; n=int(sys.argv[1]); print('TESTSET%test%TESTSET\ttest set\t' + '\t'.join('Q%05d' % i for i in range(n)))" "$1" > Human_test_UniProt.gmt; }
JAVA=(java -Djavax.net.ssl.trustStore=/tmp/ts.jks -Djavax.net.ssl.trustStorePassword=changeit -Xmx2G -cp "/tmp/classes:/code/GeneSetTools/lib/*" GenesetTools)
case "$CASE" in
	ok_2500) gmt 2500; ARGS=(translate --gmt Human_test_UniProt.gmt --organism 9606 --oldID UniProt --newID symbol) ;;
	ok_2000) gmt 2000; ARGS=(translate --gmt Human_test_UniProt.gmt --organism 9606 --oldID UniProt --newID symbol) ;;
	running|run_hang|run_500|status_err) gmt 10; ARGS=(translate --gmt Human_test_UniProt.gmt --organism 9606 --oldID UniProt --newID symbol) ;;
	symbol_taxid) printf 'TESTSET%%test%%TESTSET\ttest set\tTP53\tBRCA1\tEGFR\n' > Human_test_symbol.gmt
		ARGS=(translate --gmt Human_test_symbol.gmt --organism 9606 --oldID symbol --newID UniProt) ;;
	bad_args) ARGS=(translate --no-such-option x) ;;
	missing_gmt) ARGS=(translate --gmt does_not_exist.gmt --organism 9606 --oldID UniProt --newID symbol) ;;
	convert_missing) ARGS=(convertGeneSets --gmt does_not_exist.gmt --homology /dev/null --newtaxid 10090 --outfile out.gmt) ;;
esac
printf '%s ' "${JAVA[@]}" "${ARGS[@]}" > /evidence/java_command.txt
ls -la /work > /evidence/work_before.txt
s=$(date +%s.%N)
timeout 700 "${JAVA[@]}" "${ARGS[@]}" > /evidence/stdout.txt 2> /evidence/stderr.txt
echo $? > /evidence/exit_code
python3 -c "import sys; print('%.1f' % (float(sys.argv[2]) - float(sys.argv[1])))" "$s" "$(date +%s.%N)" > /evidence/runtime_seconds
ls -la /work > /evidence/work_after.txt
for f in /work/*.gmt; do [ "$f" = /work/Human_test_UniProt.gmt ] && [ "$CASE" != symbol_taxid ] && continue
	[ "$f" = /work/Human_test_symbol.gmt ] && [ "$CASE" = symbol_taxid ] && continue
	cp "$f" /evidence/output_$(basename "$f"); done 2> /dev/null
cp /work/*.log /evidence/ 2> /dev/null
cp /work/Human_test_*.gmt /evidence/ 2> /dev/null
chown -R "$HOST_UID" /evidence /work
INNER

CMD=(docker run --rm --name "uniprot_$ID" --network none
	-v "$D/code":/code:ro -v "$HERE":/harness:ro -v "$C":/certs:ro -v "$D/work":/work -v "$D/evidence":/evidence
	-v "$D/inner.sh":/inner.sh:ro -e CASE="$CASE" -e HOST_UID="$(id -u):$(id -g)" "$IMAGE" bash /inner.sh)
s=$(date -u +%FT%TZ)
"${CMD[@]}" > "$D/evidence/container.log" 2>&1
e=$(date -u +%FT%TZ)
[ -f "$ROOT/runs.tsv" ] || printf "run_id\ttested_sha\tcase\tharness_sha\timage_id\tstarted_utc\tfinished_utc\tjava_exit\truntime_s\tcommand\n" > "$ROOT/runs.tsv"
printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" "$ID" "$SHA" "$CASE" "$(git -C "$HARNESS_REPO" rev-parse HEAD)" "$IMAGE_ID" \
	"$s" "$e" "$(cat "$D/evidence/exit_code" 2>/dev/null || echo none)" "$(cat "$D/evidence/runtime_seconds" 2>/dev/null)" "${CMD[*]}" >> "$ROOT/runs.tsv"
echo "$ID ${SHA:0:7} $CASE exit=$(cat "$D/evidence/exit_code" 2>/dev/null) runtime=$(cat "$D/evidence/runtime_seconds" 2>/dev/null)s"
