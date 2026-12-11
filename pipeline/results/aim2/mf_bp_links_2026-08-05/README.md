# Molecular function → biological process links behind the GO duplicates (issue #22)

GO release 2026-08-05 (`go.obo`, `goa_human.gaf.gz`). The ontology is parsed the way the legacy
`Ontology.java` parses it (`is_a` plus `relationship: part_of`). Human annotations are propagated up
the tree with NOT annotations removed, once without IEA and once with IEA (`iea` column).

Made with: `scripts/mf_bp_links.py --obo raw/go/2026-08-05/go.obo --gaf raw/go/2026-08-05/goa_human.gaf.gz --outdir results/aim2/mf_bp_links_2026-08-05`

- `mf_bp_links.tsv`: every MF term that is `part_of` a BP term (786 links, listed once per IEA setting).
  The other columns say whether the MF term has human genes, how many it has, and how many BP terms the
  link brings into the MF file (the target plus all its BP parents).
- `mf_bp_duplicates.tsv`: every BP term that ends up in the MF file. For each one: whether it is a link
  target or only a parent, which links bring it in, and its gene count in the BP file compared with the
  MF-file copy.

These are recomputed from the ontology and the GAF, so the totals (1,318 no IEA / 1,331 with IEA) are a
little higher than the duplicates in the full rebuild (1,282 / 1,330).
