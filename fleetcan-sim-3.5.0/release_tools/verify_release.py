"""Checks downloaded FleetCAN-Sim archives. Needs only Python 3.12 or later.

verify_release.py ARCHIVES                   compares every archive in the folder ARCHIVES with its SHA256SUMS
verify_release.py --unpack ARCHIVES TARGET   the same, then unpacks into TARGET and compares every file with the edition's own SHA256SUMS

You may download only some archives: missing ones are listed, not counted as errors. Exit code 0 means that everything present is intact.
"""
import hashlib
import os
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 22):
            h.update(block)
    return h.hexdigest()


def compare(folder, listing):
    """Compares files with a list of 'hash  name' lines. Returns names of intact, damaged and missing files."""
    want = {name: h for h, name in (line.split("  ", 1) for line in listing.read_text().splitlines() if line.strip())}
    here = [n for n in want if (folder / n).is_file()]
    with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as ex:
        got = dict(zip(here, ex.map(lambda n: sha(folder / n), here)))
    return ([n for n in here if got[n] == want[n]], [n for n in here if got[n] != want[n]], [n for n in want if n not in got])


def main(args):
    unpack = args[:1] == ["--unpack"]
    args = args[unpack:]
    if len(args) != 1 + unpack:
        sys.exit(__doc__)
    src = Path(args[0])
    if not (src / "SHA256SUMS").is_file():
        sys.exit(f"no SHA256SUMS in {src}")
    good, bad, missing = compare(src, src / "SHA256SUMS")
    known = {*good, *bad, *missing}
    extra = [p.name for p in src.glob("*.tar") if p.name not in known]
    print(f"archives: {len(good)} intact, {len(bad)} damaged, {len(missing)} not downloaded, {len(extra)} not in the list")
    for n in bad + extra:
        print("  FAULT", n)
    for n in missing:
        print("  not downloaded", n)
    fault = bool(bad or extra or not good)
    if unpack and not fault:
        target = Path(args[1])
        editions = set()
        for n in sorted(good):
            if n.endswith(".tar") and "__" in n:
                with tarfile.open(src / n) as t:
                    t.extractall(target, filter="data")
                editions.add(n.split("__")[0])
        for e in sorted(editions):
            d = target / e
            if not (d / "SHA256SUMS").is_file():
                print(f"{e}: unpacked, but {e}__documents.tar is needed to check its files")
                fault = True
                continue
            g, b, m = compare(d, d / "SHA256SUMS")
            listed = {*g, *b, *m, "SHA256SUMS"}
            x = [p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file() and p.relative_to(d).as_posix() not in listed]
            print(f"{e}: {len(g)} files intact, {len(b)} damaged, {len(m)} missing (archives not downloaded), {len(x)} not in the list")
            for n in b + x:
                print("  FAULT", n)
            fault |= bool(b or x)
    print("FAULTS FOUND" if fault else "PASS")
    sys.exit(fault)


if __name__ == "__main__":
    main(sys.argv[1:])
