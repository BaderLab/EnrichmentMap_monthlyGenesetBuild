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
