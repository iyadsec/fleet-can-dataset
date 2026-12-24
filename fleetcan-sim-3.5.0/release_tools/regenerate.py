"""Regenerate released sessions from their specification and compare them with a package.

    python release_tools/regenerate.py OUT SESSION [SESSION ...] [--package PACKAGE]

SESSION is a public name such as s_0123456789abcdef. OUT is a new folder. With --package, the frame and label files are compared
byte for byte with the package's SHA256SUMS. Needs the packages in generator/requirements.lock.txt (SUMO 1.28.0 included)."""
import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "generator"), str(HERE.parent / "generator/scripts")]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out"), ap.add_argument("sessions", nargs="+"), ap.add_argument("--package")
    a = ap.parse_args()
    import package_release
    import v31_run
    out, bad = Path(a.out).resolve(), 0
    (out / "run").mkdir(parents=True)
    with gzip.open(HERE / "session_specifications.jsonl.gz", "rt") as f:
        spec = {s["session_id"]: s for s in map(json.loads, f)}
    want = {}
    if a.package:
        want = {f: h for h, f in (x.split("  ", 1) for x in (Path(a.package) / "SHA256SUMS").read_text().splitlines())}
    for name in a.sessions:
        s = spec[name.removeprefix("s_")]
        r = v31_run.run(s, str(out / "run"))
        if r["status"] != "ok":
            print(name, "FAILED", r.get("detail")), (bad := bad + 1)
            continue
        package_release.frames_and_labels(out / "run/release", s["session_id"], out, s["split"])
        for kind in ("frames", "labels"):
            f = f"{kind}/{s['split']}/s_{s['session_id']}.parquet"
            same = hashlib.sha256((out / f).read_bytes()).hexdigest() == want.get(f) if want else None
            print(f, {None: "written", True: "IDENTICAL", False: "DIFFERENT"}[same], flush=True)
            bad += same is False
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
