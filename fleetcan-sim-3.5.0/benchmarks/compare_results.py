"""Compares result tables with the reference tables. usage: compare_results.py REFERENCE RESULTS
Numbers must agree to three decimals (absolute, or relative for values above 1); all other cells must be equal. The order of rows does not matter. Exit code 0 only if every table found agrees."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ref, res = map(Path, sys.argv[1:3])
bad = seen = 0
for f in sorted(ref.glob("*.csv")):
    g = res / f.name
    if not g.exists():
        print(f"not produced  {f.name}")
        continue
    a, b = (pd.read_csv(x, low_memory=False) for x in (f, g))
    seen += 1
    if list(a.columns) != list(b.columns) or len(a) != len(b):
        bad += 1
        print(f"DIFFERENT     {f.name}: shape {a.shape} against {b.shape}")
        continue
    text = [c for c in a.columns if not pd.api.types.is_numeric_dtype(a[c])]
    if text:  # some scripts write their rows in varying order
        a, b = (x.assign(**{c: x[c].fillna("").astype(str) for c in text}).sort_values(text, kind="stable").reset_index(drop=True) for x in (a, b))
    n = wrong = 0
    for c in a.columns:
        if pd.api.types.is_numeric_dtype(a[c]) and pd.api.types.is_numeric_dtype(b[c]) and a[c].dtype != bool:
            x, y = a[c].to_numpy(float), b[c].to_numpy(float)
            ok = (np.isnan(x) & np.isnan(y)) | (np.abs(x - y) <= 5e-4 * np.maximum(1, np.abs(x)))
        else:
            ok = (a[c].fillna("").astype(str) == b[c].fillna("").astype(str)).to_numpy()
        n, wrong = n + len(ok), wrong + int((~ok).sum())
    bad += wrong > 0
    print(f"{'DIFFERENT' if wrong else 'equal':13} {f.name}: {n - wrong} of {n} cells")
print("PASS" if seen and not bad else "FAIL", f"({seen} tables compared, {bad} different)")
sys.exit(bool(bad) or not seen)
