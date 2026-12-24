#!/usr/bin/env bash
# Generator 3.1: the six 3.0 grids with wider, finer corners and a lower turn limit (defect D4). 3.0 networks are unchanged.
# Usage: scripts/v31_networks.sh OUT_DIR RADIUS_M LIMIT_MPS2
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; OUT="$1"; R="$2"; LIM="$3"; mkdir -p "$OUT"
NG="$("$ROOT/.venv/bin/python" -c 'import sumo,os;print(os.path.join(sumo.SUMO_HOME,"bin","netgenerate"))')"
gen() { "$NG" --grid --grid.x-number "$2" --grid.y-number "$3" --grid.length "$4" --default.speed "$5" --default.lanenumber "$6" \
  --tls.guess true --tls.guess.threshold 0 --seed 42 --default.junctions.radius "$R" --junctions.corner-detail 20 \
  --junctions.internal-link-detail 20 --junctions.limit-turn-speed "$LIM" -o "$OUT/$1.net.xml" >/dev/null 2>&1; }
gen N1_grid4x4_200m_50 4 4 200 13.89 1
gen N2_grid5x5_150m_50 5 5 150 13.89 1
gen N3_grid6x6_200m_50 6 6 200 13.89 1
gen N4_grid5x4_250m_70 5 4 250 19.44 1
gen N5_grid7x7_120m_30 7 7 120 8.33 1
gen N6_grid6x5_300m_80 6 5 300 22.22 2
