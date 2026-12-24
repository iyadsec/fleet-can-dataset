#!/bin/sh
# Features, signal scores and detector scores of the three editions. About 20 minutes with 12 cores and 24 GB.
set -e; PY=${PYTHON:-python3}; D=${FLEETCAN_PACKAGES:?set FLEETCAN_PACKAGES}; S=$(cd "$(dirname "$0")" && pwd); W=${FLEETCAN_WORK:?set FLEETCAN_WORK}; J=${JOBS:-10}; T=T1,T2,T3,T4,T5
mkdir -p "$W"; cd "$W"
$PY -B "$S/f1_features.py" "$D/standard" "$D/standard" $T,trainA,trainB,validationA,validationB std $J
$PY -B "$S/f1_features.py" "$D/hard_attack" "$D/standard" $T hard $J
$PY -B "$S/f2_signals.py" fit "$D/standard" std std_sig.pkl $J
$PY -B "$S/f2_signals.py" score "$D/standard" "$D/standard" std std_sig.pkl std_sig.parquet $J
$PY -B "$S/f2_signals.py" score "$D/hard_attack" "$D/standard" hard std_sig.pkl hard_sig.parquet $J
$PY -B "$S/f1_features.py" "$D/full" "$D/standard" $T full $J
$PY -B "$S/f2_signals.py" score "$D/full" "$D/standard" full std_sig.pkl full_sig.parquet $J
$PY -B "$S/d1_score.py" std std_sig.parquet scores hard_attack=hard:hard_sig.parquet full=full:full_sig.parquet
echo "scores written to $W"
