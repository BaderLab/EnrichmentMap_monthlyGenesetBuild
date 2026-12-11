#process GO
GOSRC=${SOURCE}/GO
mkdir ${GOSRC}
download_GOhuman_data
GOOBO=${GOSRC}/go.obo
cd ${GOSRC}
gunzip *.gz
for file in *.goa*; do
	process_gaf $file "9606" "bp" ${GOOBO}
	process_gaf_noiea  $file "9606" "bp" ${GOOBO}
	process_gaf $file "9606" "mf" ${GOOBO}
	process_gaf_noiea  $file "9606" "mf" ${GOOBO}
	process_gaf $file "9606" "cc" ${GOOBO}
	process_gaf_noiea  $file "9606" "cc" ${GOOBO}
done

#GO with create two files _UniProt.gmt and _Uniprot_symbol.gmt
#before going on move all the _symbol.gmt to .gmt_symbol
for file in *UniProt_symbol.gmt; do
	mv $file ${file}_symbol
done

#the redundant file generated from the go annotation file makes things messing in the directory.
# remove the extra files
rm *.gmt_symbol

cat *_${WITHIEA}*UniProt.gmt > Human_GOALL_${WITHIEA}_${dir_name}_UniProt.gmt
cat *_${NOIEA}*UniProt.gmt > Human_GOALL_${NOIEA}_${dir_name}_UniProt.gmt
