"""Run generator 3.2 pilot sessions. Writes only below --out; refuses any folder that belongs to Dataset 3.0.
Usage: .venv/bin/python scripts/v32_run.py --kind comprehensive|lightweight|benchmark|benchmark_comprehensive --out DIR [--workers 4] [--sessions 0 5]"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

if __name__ == "__main__":
    import v31_run
    import v32_design
    from src import v31_release
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=["comprehensive", "lightweight", "benchmark", "benchmark_comprehensive"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--sessions", type=int, nargs="*")
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    v31_run.guard(out)
    out.mkdir(parents=True, exist_ok=True)
    S = v32_design.small_benchmark(a.kind.endswith("comprehensive")) if a.kind.startswith("benchmark") else v32_design.pilot3(a.kind, "pilot33")
    S = [S[i] for i in a.sessions] if a.sessions else S
    with ProcessPoolExecutor(a.workers) as ex:
        for r in ex.map(v31_run.run, S, [str(out)] * len(S)):
            print(json.dumps(r), flush=True)
    v31_release.write_index(out / "release", S)
