set -u
python3 /harness/GeneSetTools/tests/shell/fakes/make_sandbox.py /sb /code/GeneSetTools > /evidence/make_sandbox.log 2>&1 \
	|| { echo 90 > /evidence/exit_code; exit 90; }
case "$SCENARIO" in
	success) ;;
	convert_fail) export FAKE_FAIL_CONVERT=Human ;;
	failures)
		rm /sb/internet/data.pantherdb.org/ftp/pathway/current_release/BioPAX.tar.gz
		f=/sb/internet/data.wikipathways.org/current/gmt/index.html
		grep -v Homo_sapiens "$f" > "$f.new" && mv "$f.new" "$f"
		export FAKE_FAIL_TOGSEA=NCI-Nature FAKE_FAIL_TRANSLATE=KEGG ;;
	*) echo "unknown scenario $SCENARIO"; exit 91 ;;
esac
printf 'FAKEUSER:FAKEPASS\n' > /sb/tool/biocyc_login
printf 'FAKEUSER:FAKEPASS\n' > /sb/tool/drugbank_login
cp -a /sb/publish/. /mnt/build/EM_Genesets/
listing() { (cd /mnt/build/EM_Genesets && find . -printf '%y\t%p\t%l\n' | sort); }
listing > /evidence/publish_before.txt
date -u +%FT%TZ > /evidence/build_started_utc
cd /sb/tool && env PATH=/sb/bin:$PATH FAKE_INTERNET=/sb/internet FAKE_CURL_LOG=/evidence/curl.log \
	FAKE_SLACK_LOG=/evidence/slack.log FAKE_JAVA_LOG=/evidence/java.log PUBLISH_DIR=/mnt/build/EM_Genesets \
	bash ./create_genesets_release.sh > /evidence/build.log 2>&1
echo $? > /evidence/exit_code
date -u +%FT%TZ > /evidence/build_finished_utc
listing > /evidence/publish_after.txt
readlink /mnt/build/EM_Genesets/current_release > /evidence/current_release_after.txt
DATE=$(date '+%B_%d_%Y')
(cd /sb/tool && find "$DATE" -type f -printf '%s\t%p\n' | sort -k2) > /evidence/output_files.tsv
sha256sum /sb/tool/create_genesets_release.sh > /evidence/script_sha256.txt
