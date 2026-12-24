#!/bin/sh
# Training ablation (about 8 minutes); then, if AUTOHACK_CODE and AUTOHACK_PYTHON are set, AutoHack's published detector (about 32 minutes). Run r1_run.sh first.
PY=${PYTHON:-python3}; D=${FLEETCAN_PACKAGES:?set FLEETCAN_PACKAGES}; S=$(cd "$(dirname "$0")" && pwd); R=${FLEETCAN_RESULTS:?set FLEETCAN_RESULTS}; W=${FLEETCAN_WORK:?set FLEETCAN_WORK}; X=T1,T2,T3,T4,trainA,trainB,validationA,validationB
mkdir -p "$R"; cd "$W"
( $PY -B "$S/a2_ablation.py" drops std "$D/standard" drop && for a in without control; do $PY -B "$S/f1_features.py" "$D/standard" "$D/standard" $X std_$a 8 drop_$a.parquet; done && $PY -B "$S/a2_ablation.py" evaluate std std_without std_control "$D/standard" drop "$R/std" ) > log_ablation.txt 2>&1
if [ -n "$AUTOHACK_CODE" ]; then A=${AUTOHACK_PYTHON:?set AUTOHACK_PYTHON}
( $A -B "$S/e2_prepare.py" "$D/standard" "$AUTOHACK_CODE" e2 4 trainA T1,T3,T4 && $A -B "$S/e2_run.py" e2 with_id "$AUTOHACK_CODE" "$R/e2" && $A -B "$S/e2_run.py" e2 without_id "$AUTOHACK_CODE" "$R/e2" ) > log_autohack.txt 2>&1; fi
echo "tables written to $R"
