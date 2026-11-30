#!/bin/bash
#
# Issue #36: call one revision's download_biocyc_data and download_drugbank_data (loaded
# unchanged from its create_genesets_release.sh) with a logging fake curl and fake login
# files (FAKEUSER:FAKEPASS), in the build image with --network none. Records the -u value
# each curl call would send. Logins hard-coded in the tested revision are redacted.
# Also counts hard-coded "curl -u user:password" in that revision's scripts.
#
#   run_login_fixture.sh RUN_ID REVISION OUT_ROOT
set -uo pipefail
ID=$1; REV=$2; ROOT=$(mkdir -p "$3" && cd "$3" && pwd)
HARNESS_REPO=${HARNESS_REPO:-$HOME/bcb430/repo}
IMAGE=${IMAGE:-geneset_build:reena-aed093a}
D=$ROOT/$ID
if [ -e "$D" ]; then echo "$D exists"; exit 2; fi
mkdir -p "$D"/{code,evidence}
SHA=$(git -C "$HARNESS_REPO" rev-parse "$REV")
git -C "$HARNESS_REPO" archive "$SHA" GeneSetTools | tar -x -C "$D/code"
IMAGE_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
cat > "$D/inner.sh" <<'INNER'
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
INNER
CMD=(docker run --rm --name "login_$ID" --network none --user "$(id -u):$(id -g)" -v "$D/code":/code:ro
	-v "$HARNESS_REPO":/harness:ro -v "$D/evidence":/evidence -v "$D/inner.sh":/inner.sh:ro "$IMAGE" bash /inner.sh)
s=$(date -u +%FT%TZ); "${CMD[@]}" > "$D/evidence/container.log" 2>&1; e=$(date -u +%FT%TZ)
# redact real logins (same rule as run_build_sandbox.sh); never the fake one
python3 - "$D" <<'EOF'
import re, sys, pathlib
d = pathlib.Path(sys.argv[1]); secrets = set()
for f in (d / "code").rglob("*"):
    if f.is_file() and f.suffix in (".sh", ".py", ".pl", ".R", ".Rmd"):
        for m in re.finditer(r"-u +['\"]?([A-Za-z0-9._@+-]+:[^ '\"]+)", f.read_text(errors="ignore")):
            if "$" not in m.group(1) and "FAKE" not in m.group(1):
                secrets.add(m.group(1)); secrets.update(m.group(1).split(":", 1))
n = 0
for f in (d / "evidence").rglob("*"):
    if f.is_file():
        t = f.read_text(errors="ignore")
        for s in sorted(secrets, key=len, reverse=True):
            if len(s) >= 4 and s in t:
                t = t.replace(s, "<REDACTED>"); n += 1
        f.write_text(t)
(d / "evidence" / "redaction.txt").write_text(f"hard-coded login values found: {len([s for s in secrets if ':' in s])}; evidence files redacted: {n}\n")
EOF
rm -rf "$D/code"
[ -f "$ROOT/runs.tsv" ] || printf "run_id\ttested_sha\tharness_sha\timage_id\tstarted_utc\tfinished_utc\tcommand\n" > "$ROOT/runs.tsv"
printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\n" "$ID" "$SHA" "$(git -C "$HARNESS_REPO" rev-parse HEAD)" "$IMAGE_ID" "$s" "$e" "${CMD[*]}" >> "$ROOT/runs.tsv"
echo "$ID ${SHA:0:7} done"
