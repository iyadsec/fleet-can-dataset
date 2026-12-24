#!/usr/bin/env bash
# Downloads, checks and unpacks one edition of FleetCAN-Sim 3.5.0.
#   scripts/download_fleetcan_sim_3_5_0.sh sample|standard|hard_attack|full TARGET_FOLDER
# Needs curl and Python 3.12 or later. Free space: about twice the edition (sample 2 GB, hard_attack 4 GB, standard 30 GB, full 110 GB).
set -euo pipefail
[ $# -eq 2 ] || { sed -n '2,4p' "$0"; exit 2; }
case "$1" in sample|standard|hard_attack|full) ;; *) sed -n '2,4p' "$0"; exit 2;; esac
edition=$1; mkdir -p "$2"; target=$(cd "$2" && pwd)
base=${FLEETCAN_BASE_URL:-https://github.com/iyadsec/fleet-can-dataset/releases/download/dataset-fleetcan-sim-3.5.0}
dl="$target/download_$edition"; mkdir -p "$dl"; cd "$dl"
hash() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
for f in PARTS.sha256 SHA256SUMS verify_release.py; do curl -fsSL -o "$f" "$base/$f"; done
grep "  ${edition}__" PARTS.sha256 > parts.txt
while read -r want name; do
  whole=${name%.part-*}
  if [ "$whole" != "$name" ] && [ -f "$whole" ]; then continue; fi   # already joined
  if [ ! -f "$name" ] || [ "$(hash "$name" | cut -d' ' -f1)" != "$want" ]; then
    echo "downloading $name"; curl -fL --retry 5 -C - -o "$name" "$base/$name"
    [ "$(hash "$name" | cut -d' ' -f1)" = "$want" ] || { echo "FAIL: $name is damaged; delete it and run again"; exit 1; }
  fi
done < parts.txt
for first in *.part-aa; do
  [ -e "$first" ] || continue
  whole=${first%.part-aa}; cat "$whole".part-* > "$whole.tmp"; mv "$whole.tmp" "$whole"; rm -f "$whole".part-*
done
grep "  ${edition}__" SHA256SUMS > SHA256SUMS.tmp; mv SHA256SUMS.tmp SHA256SUMS
python3 verify_release.py --unpack . "$target"
echo "SUCCESS: $edition is in $target/$edition. You can delete $dl."
