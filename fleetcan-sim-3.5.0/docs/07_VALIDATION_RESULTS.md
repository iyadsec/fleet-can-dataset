# 7. Verification and validation results

Rules and their weaknesses: `06_VALIDATION_PROTOCOL.md`. Printed outputs of the validation runs: `validation/evidence/`.

## 1. Eight validation dimensions

| Dimension | Kind | Result | Status |
|---|---|---|---|
| 1. Driving realism | Validation | Of 18 comparisons, 11 within their limit, 7 inconclusive, none outside. Jerk above its limit in value on both sets; braking above 60 km/h 2.6–3.5 times too frequent | **Limited support** |
| 2. Temporal fidelity | Validation | Jitter agrees with the one independent car in all period classes of both test buses. Load variation in 10 ms windows **outside** (1.83, limit 1.49) | **Supported except 10 ms bursts; one car** |
| 3. Statistical fidelity | Validation | Detailed type: median distance 0.67 (Final A), 1.30 (Final B). Traffic volume about half (detailed) and a sixth (lightweight) of real buses | **No verdict; near the models of Final A, further from Final B** |
| 4. Structural fidelity | Validation, pass or fail | Final A: rule passed (15 of 16 measures). Final B: no decision possible, no Toyota or Lexus in the set | **Pass for Toyota and Lexus only** |
| 5. Ground truth and integrity | Verification, pass or fail | All 1,066 sessions and all four editions pass every check | **Pass** |
| 6. Independent validation | – | Final A, Final B and AutoHack opened once each after freezing | **Done by the authors** |
| 7. Research utility | Utility | Shortcut test passed (0.502, 0.463–0.543); benchmarks completed; **primary transfer test to real cars failed** | **Shown for comparing methods; not for training detectors for real cars.** Human usability test deferred |
| 8. Reproducibility and generalisation | Verification | Regeneration identical byte for byte, same computer; tests on unseen models, roads and combinations reported | **One computer only** |

## 2. Driving realism

Simulated: 48 runs. Normalised distance with 95% interval, against unseen car models.

| Measure | Limit | Final A | Class | Final B | Class |
|---|---|---|---|---|---|
| Acceleration | 1.56 | 1.19 (0.88–1.69) | inconclusive | 1.03 (0.81–1.51) | within |
| Jerk | 1.80 | 2.21 (1.62–3.06) | inconclusive† | 2.07 (1.58–2.82) | inconclusive† |
| Braking to a stop | 1.57 | 0.63 (0.38–1.15) | within | 0.57 (0.38–1.44) | within |
| Launch | 1.47 | 0.63 (0.40–1.53) | inconclusive | 0.53 (0.36–1.89) | inconclusive |
| Lateral acceleration | 1.62 | 0.53 (0.27–0.99) | within | 0.76 (0.33–2.09) | inconclusive |
| Brake duration | 1.48 | 0.35 (0.36–0.84)‡ | within | 0.68 (0.43–1.24) | within |
| Brakes per km | 2.26 | 0.97 (0.08–2.15) | within | 0.93 (0.02–2.01) | within |
| Time stationary | 2.05 | 0.13 (0.03–1.43) | within | 0.38 (0.03–1.43) | within |
| Stops per km | 2.06 | 0.59 (0.02–2.17) | inconclusive | 0.29 (0.02–1.54) | within |

† Value above the limit. ‡ The resampling interval lies slightly above the point value; reported as computed.

| Physical value | Real, Final A | Real, Final B | FleetCAN-Sim |
|---|---|---|---|
| 99th percentile of jerk (m/s³) | 1.70 | 1.71 | 1.92 |
| Brake applications per km below 60 km/h | 5.64 | 5.23 | 4.16 |
| Brake applications per km above 60 km/h | 0.60 | 0.81 | **2.08** |

The excess braking on fast roads was known and stated before the sets were opened. The last generator change made jerk slightly worse and fast-road braking better.

## 3. Temporal fidelity (AutoHack, one 2023 Hyundai)

| Measure | Result |
|---|---|
| Jitter, main bus (C-CAN), test file | Detailed type within in 7 of 7 period classes; lightweight 5 of 5 |
| Jitter, second bus (P-CAN), test file | Detailed type within in 6 of 6 |
| Jitter, training file (weaker evidence) | Detailed type within in 6 of 7 (C-CAN) and 4 of 6 (P-CAN) |
| Load variation, 1 s windows | Within: ratio 5.5, limit 29.1 |
| Load variation, 10 ms windows | **Outside**: ratio 1.83, limit 1.49 |

One car can show agreement with that car, not general validity.

## 4. Statistical and structural fidelity

| | Identifiers | Frames per second |
|---|---|---|
| Real cars (median) | 103–111 | 1,931–1,977 |
| Detailed type | 79 | 993 |
| Lightweight type | 10 | 304 |

Structure rule on Final A (Lexus ES, Lexus NX, Toyota Highlander): median distance 0.34 (0.18–0.47) for the detailed type against 2.61 for the lightweight type, closer on 15 of 16 measures, the same decision in 100% of resamples. Against AutoHack, descriptively: closer on 11 of 15 measures (0.91 against 1.97). The largest remaining gap is the joint change of identifiers (0.48 against Final A, 8.5 against AutoHack).

## 5. Ground truth and integrity

- All 1,066 sessions of the full edition pass all checks of protocol section 5; 1,112 were generated to reach this (`02_GENERATION.md`).
- Fault test of the checker: 26 of 27 planted faults found; the last one was found once more pairs were compared.
- Twin pairs: in all 56, every vehicle without an attack is identical in both sessions (2,658 vehicles).

## 6. Twelve verification and validation activities

| # | Activity | In Sargent's terms | Done | Open |
|---|---|---|---|---|
| 1 | Generation and version freezing | – | Generator frozen at commit `ef176d1`; unchanged since | – |
| 2 | Acceptance criteria | Validity for a stated purpose | Fixed and hashed before use | Not externally reviewed |
| 3 | Conceptual model validation | Conceptual model validity | Per component; every parameter with a source or marked assumed; twin pairs as controlled comparison | Assumptions without reference cannot be validated |
| 4 | Simulation verification | Computerised model verification | Unit tests, bus and mobility checks, planted faults, all released sessions | – |
| 5 | Statistical fidelity | Operational validity | Sections 2–4 | Timing against one car; payload without limits |
| 6 | Ground truth | Data validity | Recounted on all released sessions | – |
| 7 | Integrity | Data validity | Checksums and package checks on all editions | – |
| 8 | Characterisation | – | Statistics measured from the released files | – |
| 9 | Comparison with other datasets | – | `08_COMPARISON.md` | – |
| 10 | Independent IDS benchmark | – | `09_BENCHMARK_RESULTS.md`; one third-party detector run unchanged | – |
| 11 | Cross-dataset evaluation | – | Done; **primary test negative** | Verdict on one dataset of four cars |
| 12 | Reproducibility | – | Same computer | **Second computer and human testers not done** |

## 7. FAIR assessment

FAIR (Wilkinson et al., 2016) describes whether data can be found and reused, not whether it is realistic.

| Principle | In place | Open |
|---|---|---|
| Findable | Version, edition and generator commit in every package; citation metadata | Persistent identifier and repository entry come with publication |
| Accessible | Open formats; no special software | Public address comes with publication |
| Interoperable | Parquet, CSV, DBC; checked data dictionary; Croissant description | Croissant description not officially checked |
| Reusable | Licences, provenance, partitions, ground truth, known overlaps, limitations, checksums, benchmarks | Author metadata come with publication |

## 8. Simulation-based, not physical

These results compare simulated with recorded traffic. They do not show that a detector works in a real car, how a real vehicle reacts to an attack, or how a real attacker coordinates a fleet.

## References

- Wilkinson, Mark D.; Dumontier, Michel; Aalbersberg, IJsbrand Jan; Appleton, Gabrielle; et al. The FAIR Guiding Principles for scientific data management and stewardship. *Scientific Data*, 2016, vol. 3, article 160018, doi:10.1038/sdata.2016.18.
