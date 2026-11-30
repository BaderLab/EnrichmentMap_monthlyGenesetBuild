set -u
mkdir -p /tmp/bin /tmp/tool /tmp/versions /tmp/out /tmp/net
printf '#!/bin/bash\nexec python3 /harness/GeneSetTools/tests/shell/fakes/fake_curl.py "$@"\n' > /tmp/bin/curl; chmod +x /tmp/bin/curl
printf 'FAKEUSER:FAKEPASS\n' > /tmp/tool/biocyc_login; printf 'FAKEUSER:FAKEPASS\n' > /tmp/tool/drugbank_login
echo "https://hooks.slack.test/services/T000/B000/XXXX" > /tmp/tool/slack_webhook
S=/code/GeneSetTools/create_genesets_release.sh
for f in download_biocyc_data download_drugbank_data; do
	eval "$(awk -v n="$f" '$0 ~ "^function "n" *\\{" {p=1} p {print} p && /^}/ {exit}' $S)"
done
export PATH=/tmp/bin:$PATH FAKE_INTERNET=/tmp/net FAKE_CURL_LOG=/evidence/curl.log FAKE_SLACK_LOG=/evidence/slack.log
TOOLDIR=/tmp/tool; VERSIONS=/tmp/versions; DRUGSSRC=/tmp/out
cd /tmp/out
download_biocyc_data human /tmp/out > /evidence/biocyc_stdout.txt 2>&1; echo "download_biocyc_data exit=$?" >> /evidence/calls.txt
download_drugbank_data > /evidence/drugbank_stdout.txt 2>&1; echo "download_drugbank_data exit=$?" >> /evidence/calls.txt
grep -rnoE --include='*.sh' --include='*.py' --include='*.pl' --include='*.R' --include='*.Rmd' \
	-e "-u +[A-Za-z0-9._@+-]+:[^ ]+" /code/GeneSetTools | grep -v "/tests/" | cut -d: -f1 | sort | uniq -c \
	| sed 's#/code/##' > /evidence/hardcoded_logins_per_file.txt
