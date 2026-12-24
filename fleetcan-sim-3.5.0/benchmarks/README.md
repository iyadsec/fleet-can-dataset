# Benchmark scripts

These scripts produced every benchmark table of the paper. Only their fixed folders were replaced by environment variables (`paths.py`). `reference_results/` holds the published tables.

## Run

```bash
pip install -r env_benchmark.txt
```
```bash
export FLEETCAN_PACKAGES=/path/to/unpacked/editions FLEETCAN_WORK=/path/to/work FLEETCAN_RESULTS=/path/to/results
```
```bash
./r1_run.sh && ./r2_analyses.sh
```
```bash
python compare_results.py reference_results $FLEETCAN_RESULTS
```

`compare_results.py` lists tables that were not produced. Use absolute paths. Python 3.13, 24 GB of memory and about 20 GB of disk space are needed. `JOBS` sets the number of processes (default 10). `PYTHON` names the interpreter.

| Script | Reproduces | Time (12 cores) |
|---|---|---|
| `r1_run.sh` | Features and scores of all detectors | 20 min |
| `r2_analyses.sh` | `std_*`, `full_*`, `all_*` except the ablation: detection, difficulty classes, campaigns, overlap audit, shortcut checks, sensitivity | 2 min |
| `r3_slow.sh` | `std_ablation_*`; with AutoHack's code also `e2_*` | 8 min; 32 min |
| Transfer test, below | `t_*` | 15 min |

Without real recordings, the lines "real" of `std_S1_rules.csv` and `std_S1_false_alarms.csv` are missing, and these two tables are reported as different.

## AutoHack's detector

Its code is not included. Download it from the authors' archive (Zenodo 20321379), create an environment from `env_autohack.txt` (Python 3.11) and set `AUTOHACK_CODE` to its folder and `AUTOHACK_PYTHON` to that interpreter.

## Transfer test to real cars

The recordings are not included. Obtain them from their publishers (`../THIRD_PARTY_LICENCES.md`) and set `FLEETCAN_REAL` and `FLEETCAN_REFERENCE`; `paths.py` names the expected folders. `ctt_hashes.txt` lists the SHA-256 of every can-train-and-test file we used. For the primary test, from `FLEETCAN_WORK`:

```bash
python t1_load.py ctt 8 && python t2_suitability.py 8 && python t3_score.py features ctt 8 && python t3_score.py score ctt && python t4_decide.py
```

With this target alone, `t_primary.csv` can be compared directly, and `t_transfer.csv` holds the rows of `ctt` only. `python t3_score.py synthetic && python t5_more.py` then produces `t_synthetic.csv` and `t_diagnosis.csv`.

`t1_load.py` and `t3_score.py` also accept `mirgu`, `road` and `hcrl`; `t1b_comma.py` prepares commaCarSegments and needs opendbc. `v4_transfer.py` is a second, separately written computation of the primary result.
