"""Mirror the newest published Bader Lab releases (human) for the analyses that need whole files:
static-source decay of HumanCyc / DrugBank / NetPath / MSigDB (Aim 2.3), false alarms of the
release checks on real releases (Aim 3.2), and the build summary logs (Aims 1.1, 2.1).

  fetch_published.py --archive https://download.baderlab.org/EM_Genesets/ --out raw/published \
                     [--releases 12] [--namespaces symbol UniProt entrezgene]

Downloads only between 9 pm and 8 am Toronto time, as the server asks; stops when the window
closes and resumes where it stopped on the next run (finished files are kept, a release is
marked done when complete). Mirrors <release>/Human/<namespace>/**.gmt and the top-level
*.txt / *.log files of each release.
"""
import argparse
import time
from datetime import datetime
from pathlib import Path

from release_history import ET, S, in_window, listing, release_date


def fetch(url, dest):
    tmp = dest.with_suffix(dest.suffix + ".part")
    with S.get(url, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
    tmp.rename(dest)


def walk(url):
    """Every file URL under a listing URL (recursing into sub-folders)."""
    for h in listing(url):
        if h.endswith("/"):
            yield from walk(url + h)
        else:
            yield url + h


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archive", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--releases", type=int, default=12)
    ap.add_argument("--namespaces", nargs="*", default=["symbol", "UniProt", "entrezgene"])
    ap.add_argument("--window", nargs=2, type=int, default=[21, 8])
    a = ap.parse_args()
    if not in_window(*a.window):
        raise SystemExit(f"It is {datetime.now(ET):%H:%M} ET; the server asks for downloads between "
                         f"{a.window[0]}:00 and {a.window[1]}:00 ET.")
    archive = a.archive.rstrip("/") + "/"
    rels = sorted((d for d in listing(archive) if release_date(d)), key=release_date)[-a.releases:]
    incomplete = []
    for rel in rels:
        name = rel.strip("/")
        root = Path(a.out) / name
        if (root / "_done").exists():
            continue
        base = archive + name + "/"
        failed = 0
        urls = [base + f for f in listing(base) if f.endswith((".txt", ".log"))]
        for ns in a.namespaces:
            try:
                urls += [u for u in walk(f"{base}Human/{ns}/") if u.endswith(".gmt")]
            except Exception as e:  # noqa: BLE001
                print(f"{name}: could not list Human/{ns}/ ({e})")
                failed += 1
        for u in urls:
            dest = root / u[len(base):]
            if dest.exists():
                continue
            if not in_window(*a.window):
                raise SystemExit("download window closed - rerun after 9 pm ET to resume")
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                fetch(u, dest)
            except Exception as e:  # noqa: BLE001
                print(f"  failed {u}: {e}")
                failed += 1
                continue
            time.sleep(1)
        if failed:  # no marker, so the next run retries the missing files
            incomplete.append(name)
            continue
        (root / "_done").write_text("")
        print(f"done {name}: {len(urls)} files")
    if incomplete:
        raise SystemExit(f"incomplete, rerun to retry: {', '.join(incomplete)}")


if __name__ == "__main__":
    main()
