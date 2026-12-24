# 11. Artifact and reproducibility appendix

## 1. Extent of testing

| Tested | Result |
|---|---|
| Regeneration in a clean environment on the generating computer | 10 of 10 random sessions, 410 of 410 files identical |
| Regeneration of sessions of the final dataset | 12 sessions, 1,152 data, label and truth files identical |
| Regeneration from the archived source alone | 1 session identical |
| Unit tests from the archived source alone | 73 of 73 pass |
| Reference numbers with the packaged tool | 2,210 of 2,210 (standard) and 2,492 of 2,492 (full) equal to three decimals |
| Benchmark tables from the published scripts | 24 of 24 recomputed tables equal to three decimals, and in the transfer table all 1,152 rows of the primary target. Not rerun from this archive: the six tables of AutoHack's detector and the transfer rows of the four other real datasets |
| **Second computer** | **Not done** |
| **Researchers outside the project** | **Not done** |
| **Linux, Windows** | **Not tested** |

Everything was run by the authors on one computer (Apple M4 Pro, 12 cores, 24 GB, macOS).

## 2. Requirements

| Tier | Purpose | CPU | Memory | Disk |
|---|---|---|---|---|
| T0 | Verify an edition | 2 cores | 8 GB (full edition: 16 GB) | Edition size + 1 GB |
| T1 | Reproduce the benchmarks on the standard edition | 8 cores | 24 GB | 15 GB + 20 GB |
| T2 | Regenerate sessions | 6 or more cores | 24 GB (about 3.5 GB per worker) | 70 GB for the full edition |

Python 3.13. The dataset tools and benchmarks need `tools/requirements.txt` of a package or `benchmarks/env_benchmark.txt`. Regeneration needs `generator/requirements.lock.txt`, which includes SUMO 1.28.0.

## 3. Check the integrity of a download

```bash
python verify_release.py PATH_TO_DOWNLOADED_ARCHIVES
```
```bash
python verify_release.py --unpack PATH_TO_DOWNLOADED_ARCHIVES TARGET_FOLDER
```
```bash
python TARGET_FOLDER/standard/tools/check_package.py TARGET_FOLDER/standard
```

The first command compares every archive with `SHA256SUMS`. The second also unpacks them and compares every file with the edition's own checksums. The third checks schemas, labels, attack counts, partitions and leakage, and prints `PASS: every check` or the faults found. It takes about 65 minutes for the full edition; without options it covers everything.

## 4. Experiments and pass criteria

| Experiment | Reproduces | Time | Pass criterion |
|---|---|---|---|
| R0 Checksums | Tables 5–7 | 1 min | All checksums equal |
| R1 Features and baselines | the detection table | 20 min | Every value equal to 3 decimals with the pinned packages |
| R2 Difficulty classes | Table 11 | 2 min, with R4 and R5 | Identical classes |
| R3 Benign irregular traffic | Table 12 | 8 min | Equal to 3 decimals |
| R4 Campaign recognition | Table 13 | with R2 | Equal to 3 decimals |
| R5 Overlap audit | Section 7.6 | with R2 | Identical counts; no shared session, instance, recipe, payload or schedule |
| R8 AutoHack detector | Section 7.3 | 32 min | Confusion matrix equal to the unmodified script |
| R9 Transfer to real data | Table 14 | 15 min | Every value equal to 3 decimals; needs the public real recordings, which the user obtains |
| R6 Regeneration | Section 6.6 | Median 5 min per session (1–26 min), six at a time | Regenerated sessions identical byte for byte |
| R7 Fidelity measures | Table 8, Figures 3–4 | Not timed | Documented by scripts and printed outputs; a rerun needs the public reference data and our folder layout |

Table, figure and section numbers refer to the paper. R0: section 3. R1–R5: `benchmarks/README.md`. A quicker route to the baseline numbers is `python tools/reproduce.py .` inside an edition. R8 needs AutoHack's code and R9 the public real recordings, which users obtain themselves.

## 5. Regenerate a session

```bash
pip install -r generator/requirements.lock.txt
```
```bash
python release_tools/regenerate.py OUT s_ac43f6979c55bab4 --package PATH_TO_FULL_EDITION
```

`release_tools/session_specifications.jsonl.gz` holds the specification of all 1,066 sessions. Each file is reported as IDENTICAL or DIFFERENT. A session takes 1 to 26 minutes and up to 3.5 GB of memory; 27 GB of free disk space are required.

## 6. Fidelity measures (R7)

The real reference recordings are not redistributed, so the validation cannot be re-run from this archive alone. `validation/` holds the scripts as they were run and their printed outputs, as documentation of the method. The scripts expect the authors' folder layout.
