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
