#!/bin/bash
#
# Run the WHOLE create_genesets_release.sh of one revision in the build image, in the
# sandbox from GeneSetTools/tests/shell/fakes (fake downloads, fake GenesetTools.jar,
# fake static files), with no network. Used to reproduce an issue on the affected
# revision and test the same case on the PR head.
#
#   run_build_sandbox.sh RUN_ID REVISION SCENARIO OUT_ROOT
#
# SCENARIO  success        normal build
#           convert_fail   every human->mouse/rat/woodchuck conversion fails (empty species files)
#           failures       Panther download 404s, WikiPathways human file missing from the
#                          index page, NCI BioPAX conversion fails, KEGG translation fails
#
# Publishing: OUT_ROOT/RUN_ID/publish is mounted at /mnt/build/EM_Genesets (the path master
# hard-codes) and PUBLISH_DIR points there too (the PR head's variable), so both revisions
# publish into this run's own scratch folder. It starts with the sandbox's previous release
# (October_01_2026) and a current_release link to it. Listings before/after are saved.
# Slack: the sandbox's slack_webhook is a fake URL and curl is a logging stand-in; the
# container has --network none, so nothing can leave it. BioCyc/DrugBank logins are fake
# files (FAKEUSER:FAKEPASS); real logins hard-coded in a revision are redacted from evidence.
#
# Env: HARNESS_REPO (checkout whose tests/fakes are used, default ~/bcb430/repo),
#      IMAGE (default geneset_build:reena-aed093a)
set -uo pipefail
ID=$1; REV=$2; SC=$3; ROOT=$(mkdir -p "$4" && cd "$4" && pwd)
HARNESS_REPO=${HARNESS_REPO:-$HOME/bcb430/repo}
IMAGE=${IMAGE:-geneset_build:reena-aed093a}
D=$ROOT/$ID
if [ -e "$D" ]; then echo "$D exists"; exit 2; fi
mkdir -p "$D"/{code,sb,publish,evidence}
SHA=$(git -C "$HARNESS_REPO" rev-parse "$REV")
HSHA=$(git -C "$HARNESS_REPO" rev-parse HEAD)
git -C "$HARNESS_REPO" archive "$SHA" GeneSetTools | tar -x -C "$D/code"
IMAGE_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')

cat > "$D/inner.sh" <<'INNER'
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
INNER

CMD=(docker run --rm --name "sandbox_$ID" --network none --user "$(id -u):$(id -g)"
	-v "$D/code":/code:ro -v "$HARNESS_REPO":/harness:ro -v "$D/sb":/sb
	-v "$D/publish":/mnt/build/EM_Genesets -v "$D/evidence":/evidence -v "$D/inner.sh":/inner.sh:ro
	-e SCENARIO="$SC" "$IMAGE" bash /inner.sh)
s=$(date -u +%FT%TZ)
"${CMD[@]}" > "$D/evidence/container.log" 2>&1; rc=$?
e=$(date -u +%FT%TZ)

# redact any login hard-coded in the tested revision (never the fake one)
python3 - "$D" <<'EOF'
import re, sys, pathlib
d = pathlib.Path(sys.argv[1])
secrets = set()
for f in (d / "code").rglob("*"):
    if f.is_file() and f.suffix in (".sh", ".py", ".pl", ".R", ".Rmd"):
        for m in re.finditer(r"-u +['\"]?([A-Za-z0-9._@+-]+:[^ '\"]+)", f.read_text(errors="ignore")):
            if "$" not in m.group(1) and "FAKE" not in m.group(1):
                secrets.add(m.group(1))
                secrets.update(m.group(1).split(":", 1))
n = 0
for f in (d / "evidence").rglob("*"):
    if f.is_file():
        t = f.read_text(errors="ignore")
        for s in sorted(secrets, key=len, reverse=True):
            if len(s) >= 4 and s in t:
                t = t.replace(s, "<REDACTED>"); n += 1
        f.write_text(t)
(d / "evidence" / "redaction.txt").write_text(
    f"hard-coded logins found in this revision's scripts: {len([s for s in secrets if ':' in s])}\n"
    f"evidence files where a hard-coded value was replaced by <REDACTED>: {n}\n")
EOF

ROW=$(printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s" "$ID" "$SHA" "$SC" "$HSHA" "$IMAGE_ID" "$s" "$e" \
	"$(cat "$D/evidence/exit_code" 2>/dev/null || echo none)" "${CMD[*]}")
[ -f "$ROOT/runs.tsv" ] || printf "run_id\ttested_sha\tscenario\tharness_sha\timage_id\tstarted_utc\tfinished_utc\tbuild_exit\tcommand\n" > "$ROOT/runs.tsv"
echo "$ROW" >> "$ROOT/runs.tsv"
echo "$ID ${SHA:0:7} $SC build_exit=$(cat "$D/evidence/exit_code" 2>/dev/null) container_exit=$rc"
