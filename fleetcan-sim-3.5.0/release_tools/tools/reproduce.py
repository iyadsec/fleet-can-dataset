"""Run the baselines and compare every number with the published ones (tools/expected_results.csv) to three decimals.

    python tools/reproduce.py PACKAGE
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

here, package = Path(__file__).resolve().parent, sys.argv[1]
key = ["task", "fleet", "test", "method", "metric"]
with tempfile.TemporaryDirectory() as d:
    subprocess.run([sys.executable, str(here / "baseline.py"), package, "--out", f"{d}/r.csv"], check=True)
    got = pd.read_csv(f"{d}/r.csv").set_index(key).value
want = pd.read_csv(here / "expected_results.csv").set_index(key).value
both = pd.concat({"published": want, "yours": got}, axis=1)
bad = both[((both.published - both.yours).abs() > .0005) | (both.published.isna() != both.yours.isna())]
print(f"{len(both) - len(bad)} of {len(both)} numbers agree to three decimals")
if len(bad):
    from importlib.metadata import version
    print("Your versions:", {p: version(p) for p in ("numpy", "pandas", "pyarrow", "scikit-learn", "scipy")}, "- compare with tools/requirements.txt; a different scikit-learn changes gradient boosting in the second or third decimal")
    print(bad.to_string())
sys.exit(bool(len(bad)))
