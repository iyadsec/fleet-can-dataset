# FleetCAN-Sim

A synthetic dataset of CAN traffic from vehicle fleets, with exact ground truth for attacks on single vehicles and for coordinated campaigns on many vehicles. This repository holds the documentation, the generator, the benchmarks and the validation evidence. The data are distributed as archives.

**All data are simulated.** Detectors trained on FleetCAN-Sim cannot be used directly in real cars: we tested this, and the primary transfer test failed. See [limitations and intended use](docs/10_LIMITATIONS_AND_USE.md).

Version 3.5.0-dev. The suffix is part of the generator's version name; the dataset is final and frozen.

## Documentation

| Guide | Content |
|---|---|
| [1 Dataset](docs/01_DATASET.md) | Purpose, contributions, editions, statistics, applications |
| [2 Generation](docs/02_GENERATION.md) | Simulation method and generation process |
| [3 Data format](docs/03_DATA_FORMAT.md) | Files, columns, clocks; [data dictionary](docs/DATA_DICTIONARY.csv) |
| [4 Attacks and ground truth](docs/04_ATTACKS.md) | Attack modes, campaigns, labels |
| [5 Splits](docs/05_SPLITS.md) | Training, validation and test partitions, known overlaps |
| [6 Validation protocol](docs/06_VALIDATION_PROTOCOL.md) | Method, limits, every change and deviation |
| [7 Validation results](docs/07_VALIDATION_RESULTS.md) | Passed, failed and inconclusive measures; FAIR assessment |
| [8 Comparison](docs/08_COMPARISON.md) | Other automotive CAN datasets |
| [9 Benchmark results](docs/09_BENCHMARK_RESULTS.md) | Detection, campaigns, generalisation, transfer to real cars |
| [10 Limitations and use](docs/10_LIMITATIONS_AND_USE.md) | What the dataset can and cannot support |
| [11 Reproducibility](docs/11_REPRODUCIBILITY.md) | Integrity checks, regeneration, extent of testing |

## Folders

| Folder | Content |
|---|---|
| `generator/` | Source of the frozen generator (commit `ef176d1`); [differences](SOURCE_CHANGES.md) are limited to comments and unused texts |
| `release_tools/` | Specifications of all 1,066 sessions, regeneration, packaging and integrity tools |
| `benchmarks/` | Benchmark scripts and reference results |
| `validation/` | Scripts and printed outputs of the validation |

## Quick start

Download the archives of the sample edition and `SHA256SUMS` into one folder, then:

```bash
python release_tools/verify_release.py --unpack ARCHIVES DATA
```
```bash
cd DATA/sample && pip install -r tools/requirements.txt && python tools/reproduce.py .
```

The second line trains the baselines and compares them with the published numbers. The sample is for trying the format, not for evaluating detectors; use the standard edition for that.

## Licence and citation

Code: Apache 2.0 (`LICENSE`, `NOTICE`). Data and documentation: CC BY 4.0 (`LICENSE-DATA.txt`). Third-party software and recordings are not included; `THIRD_PARTY_LICENCES.md` lists them. Please cite as described in `CITATION.cff`, and name the version and edition with every result.
