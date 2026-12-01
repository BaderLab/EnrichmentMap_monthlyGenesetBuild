"""Compare two GOALL GMT files written by the production GO block (issue #22).

  goall_compare.py --label RUNPAIR --before GOALL.gmt --after GOALL.gmt --outdir OUT [--example GO:0051716 ...]

Set ID = text after the last '%' of column 1 (the GO ID). Writes/append:
  goall_compare.tsv   one row per pair: lines, unique IDs, duplicate IDs, duplicates whose copies
                      differ in genes (before and after); IDs removed / added; for IDs in both:
                      single-copy IDs with identical / changed genes, duplicated IDs whose surviving
                      row equals one of the copies, and rows whose name or description changed
  goall_removed_<label>.tsv, goall_added_<label>.tsv
  goall_examples_<label>.txt   the full rows of the example IDs before and after (genes truncated)
"""
import argparse
import csv
from collections import defaultdict
from pathlib import Path


def read(path):
    rows = defaultdict(list)
    with open(path) as fh:
        for line in fh:
            t = line.rstrip("\n").split("\t")
            gid = t[0].split("%")[-1]
            rows[gid].append({"name": t[0], "desc": t[1] if len(t) > 1 else "",
                              "genes": frozenset(x for x in t[2:] if x), "raw": line.rstrip("\n")})
    return rows


def stats(rows):
    lines = sum(len(v) for v in rows.values())
    dup = {k: v for k, v in rows.items() if len(v) > 1}
    return lines, len(rows), lines - len(rows), sum(1 for v in dup.values() if len({r["genes"] for r in v}) > 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--example", nargs="*", default=[])
    a = ap.parse_args()
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    b, f = read(a.before), read(a.after)
    bl, bu, bd, bdd = stats(b)
    al, au, ad, add = stats(f)
    removed = sorted(set(b) - set(f))
    added = sorted(set(f) - set(b))
    single_same = single_changed = dup_matches = dup_nomatch = text_changed = 0
    for gid in set(b) & set(f):
        after = f[gid][0]
        if len(b[gid]) == 1:
            if b[gid][0]["genes"] == after["genes"]:
                single_same += 1
            else:
                single_changed += 1
            if (b[gid][0]["name"], b[gid][0]["desc"]) != (after["name"], after["desc"]):
                text_changed += 1
        else:
            if any(r["genes"] == after["genes"] for r in b[gid]):
                dup_matches += 1
            else:
                dup_nomatch += 1
    row = {"pair": a.label, "before_file": Path(a.before).name, "after_file": Path(a.after).name,
           "before_lines": bl, "before_unique_ids": bu, "before_duplicate_ids": bd,
           "before_duplicates_differing_genes": bdd,
           "after_lines": al, "after_unique_ids": au, "after_duplicate_ids": ad,
           "after_duplicates_differing_genes": add,
           "ids_removed": len(removed), "ids_added": len(added),
           "single_copy_ids_identical_genes": single_same, "single_copy_ids_changed_genes": single_changed,
           "duplicated_ids_after_equals_one_copy": dup_matches, "duplicated_ids_after_matches_no_copy": dup_nomatch,
           "single_copy_name_or_description_changed": text_changed}
    tsv = out / "goall_compare.tsv"
    new = not tsv.exists()
    with open(tsv, "a", newline="") as fh:
        w = csv.DictWriter(fh, list(row), delimiter="\t")
        if new:
            w.writeheader()
        w.writerow(row)
    for name, ids, src in (("removed", removed, b), ("added", added, f)):
        with open(out / f"goall_{name}_{a.label}.tsv", "w") as fh:
            fh.write("go_id\tname\tgenes\n")
            for gid in ids:
                fh.write(f"{gid}\t{src[gid][0]['name']}\t{len(src[gid][0]['genes'])}\n")
    with open(out / f"goall_examples_{a.label}.txt", "w") as fh:
        for gid in a.example:
            for tag, src in (("BEFORE", b), ("AFTER", f)):
                for r in src.get(gid, []):
                    t = r["raw"].split("\t")
                    more = f" ... (+{len(t) - 8} more)" if len(t) > 8 else ""
                    fh.write(f"{tag}\t{len(r['genes'])} genes\t" + "\t".join(t[:8]) + more + "\n")
                if gid not in src:
                    fh.write(f"{tag}\t{gid} not present\n")
    print(row)


if __name__ == "__main__":
    main()
