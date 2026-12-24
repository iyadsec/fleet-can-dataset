#!/bin/sh
# All analyses of the scores; run r1_run.sh first. About 2 minutes. With FLEETCAN_REAL, the rules of shortcut check S1 are also applied to public real attacks.
PY=${PYTHON:-python3}; D=${FLEETCAN_PACKAGES:?set FLEETCAN_PACKAGES}; S=$(cd "$(dirname "$0")" && pwd); R=${FLEETCAN_RESULTS:?set FLEETCAN_RESULTS}; W=${FLEETCAN_WORK:?set FLEETCAN_WORK}
mkdir -p "$R"; cd "$W"
$PY -B "$S/a1_detection.py" scores_card.json "$D/standard" "$R/std" 5 standard=scores_standard:"$D/standard" hard_attack=scores_hard_attack:"$D/hard_attack" > log_a1.txt 2>&1 &
$PY -B "$S/a3_fleet.py" scores_card.json scores_standard "$D/standard" "$R/std" > log_a3.txt 2>&1 &
$PY -B "$S/a4_overlap.py" "$R/all" standard=std:"$D/standard" standard_hard=std,hard:"$D/full" full=std,full:"$D/full" --e7 scores_standard:std:"$D/standard":scores_card.json:standard:std:"$D/standard" --e7 scores_full:full:"$D/full":scores_card.json:full:std:"$D/standard" > log_a4.txt 2>&1 &
if [ -n "$FLEETCAN_REAL" ]; then $PY -B "$S/a5_shortcuts.py" "$D/standard" "$D/full" std_ids.parquet "$R/std" 3 "$FLEETCAN_REAL/can-train-and-test" > log_a5.txt 2>&1 &
else $PY -B "$S/a5_shortcuts.py" "$D/standard" "$D/full" std_ids.parquet "$R/std" 3 > log_a5.txt 2>&1 & fi
wait
$PY -B "$S/a1_detection.py" scores_card.json "$D/standard" "$R/full" 4 full=scores_full:"$D/full" > log_a1full.txt 2>&1
$PY -B "$S/a6_difficulty.py" "$R/std_detection.csv" "$R/std" standard=std:"$D/standard" hard_attack=hard:"$D/hard_attack" > log_a6.txt 2>&1
$PY -B "$S/a6_difficulty.py" "$R/full_detection.csv" "$R/full" full=full:"$D/full" >> log_a6.txt 2>&1
$PY -B "$S/v1_recompute.py" "$D/standard" std "$R/std" scores > log_v1.txt 2>&1
echo "tables written to $R"
