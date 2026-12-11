"""Issue #22 follow-up: which molecular function -> biological process links cause the duplicates.

  mf_bp_links.py --obo go.obo --gaf goa_human.gaf.gz --outdir OUT

Parses the ontology the way the legacy Ontology.java does (is_a + "relationship: part_of" only),
propagates human GAF annotations up (NOT removed; with and without IEA), and writes:
  mf_bp_links.tsv       every MF term part_of a BP term: whether it has human annotations, how many
                        genes it carries into the BP side, and how many BP terms the link brings
                        into the MF file (the target plus its BP ancestors)
  mf_bp_duplicates.tsv  every BP term written into the MF file: direct link target or ancestor,
                        which links bring it in, and its gene count in the BP file vs the MF file
"""
import argparse
import csv
import gzip
import sys
from collections import defaultdict
from pathlib import Path

NS = {"biological_process": "bp", "molecular_function": "mf", "cellular_component": "cc"}


def parse_obo(path):
    ns, name, par, obs, partof = {}, {}, defaultdict(set), set(), []
    cur = None
    with open(path) as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith("["):
                cur = "" if line == "[Term]" else None
                continue
            if cur is None:
                continue
            if line.startswith("id: "):
                cur = line[4:]
            elif line.startswith("namespace: "):
                ns[cur] = NS[line[11:]]
            elif line.startswith("name: "):
                name[cur] = line[6:]
            elif line.startswith("is_obsolete: true"):
                obs.add(cur)
            elif line.startswith("is_a: "):
                par[cur].add(line[6:].split("!")[0].strip())
            elif line.startswith("relationship: part_of"):
                t = line.split("relationship: part_of")[1].split("!")[0].strip()
                par[cur].add(t)
                partof.append((cur, t))
    return ns, name, par, obs, partof


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--obo", required=True)
    ap.add_argument("--gaf", required=True)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    sys.setrecursionlimit(100000)
    ns, name, par, obs, partof = parse_obo(a.obo)
    memo = {}

    def anc(t):
        if t not in memo:
            s = {t}
            for p in par.get(t, ()):
                s |= anc(p)
            memo[t] = s
        return memo[t]

    links = [(m, b) for m, b in partof if ns.get(m) == "mf" and ns.get(b) == "bp" and m not in obs]
    other = [(x, y) for x, y in partof if x in ns and y in ns and ns[x] != ns[y] and (x, y) not in set(links)]
    print(f"MF part_of BP links: {len(links)}; other cross-branch part_of links: {len(other)}")

    # direct annotations per aspect, per IEA setting
    ann = {iea: {"F": defaultdict(set), "P": defaultdict(set)} for iea in ("no_GO_iea", "with_GO_iea")}
    with gzip.open(a.gaf, "rt") as fh:
        for line in fh:
            if line.startswith("!"):
                continue
            c = line.split("\t")
            if c[8] not in ("F", "P") or "NOT" in c[3]:
                continue
            ann["with_GO_iea"][c[8]][c[4]].add(c[1])
            if c[6] != "IEA":
                ann["no_GO_iea"][c[8]][c[4]].add(c[1])

    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    lrows, drows = [], []
    for iea, by_aspect in ann.items():
        files = {}
        for aspect, branch in (("F", "mf"), ("P", "bp")):
            g = defaultdict(set)
            for t, genes in by_aspect[aspect].items():
                for x in anc(t):
                    g[x] |= genes
            files[branch] = g
        mf_file, bp_file = files["mf"], files["bp"]
        pulled = {}  # link -> BP terms it brings into the MF file
        for m, b in links:
            pulled[(m, b)] = {x for x in anc(b) if ns.get(x) == "bp"} if m in mf_file else set()
        reach = defaultdict(list)
        for lk, terms in pulled.items():
            for x in terms:
                reach[x].append(lk)
        for m, b in sorted(links):
            only = sum(1 for x in pulled[(m, b)] if len({l[1] for l in reach[x]}) == 1)
            lrows.append([iea, m, name.get(m, ""), b, name.get(b, ""), "yes" if m in mf_file else "no",
                          len(mf_file.get(m, ())), len(pulled[(m, b)]), only])
        targets = {b for (m, b), t in pulled.items() if t}
        dups = sorted(x for x in mf_file if ns.get(x) == "bp")
        for x in dups:
            lk = sorted(reach[x])
            drows.append([iea, x, name.get(x, ""), "direct_target" if x in targets else "ancestor",
                          len({l[1] for l in lk}), len(bp_file.get(x, ())), len(mf_file[x]),
                          len(mf_file[x] - bp_file.get(x, set())),
                          "; ".join(f"{m} {name.get(m, '')} -> {b}" for m, b in lk)])
        print(f"{iea}: {len(dups)} BP terms in MF file, "
              f"{sum(1 for r in drows if r[0] == iea and r[3] == 'direct_target')} direct targets, "
              f"{len([1 for t in pulled.values() if t])} links used")

    with open(out / "mf_bp_links.tsv", "w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["iea", "mf_id", "mf_name", "bp_id", "bp_name", "mf_has_human_genes", "mf_genes",
                    "bp_terms_brought_into_mf_file", "bp_terms_only_this_target_brings"])
        w.writerows(lrows)
    with open(out / "mf_bp_duplicates.tsv", "w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["iea", "bp_id", "bp_name", "how_reached", "n_link_targets_reaching_it",
                    "genes_in_bp_file", "genes_in_mf_file_copy", "mf_copy_genes_not_in_bp_copy",
                    "links_bringing_it_in"])
        w.writerows(drows)


if __name__ == "__main__":
    main()
