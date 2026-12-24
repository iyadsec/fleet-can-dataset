# 6. Verification and validation protocol

This is the consolidated public version of the protocol. It gives the rules as they stood when they were applied, every change made on the way and what was known at the time of each change.

**Who did this.** The authors wrote the protocol, chose the limits and ran every test themselves. *Independent* here means that recordings were not used to build the generator, not that another group did the work. The protocol was not deposited in a public registry and was not externally reviewed. Its successive versions were dated and hashed before use; section 8 lists the hashes.

## 1. Methodological basis

- **Sargent's framework for simulation models** (Sargent, 2010; Sargent, 2013). Validity is judged for a stated purpose, and conceptual model validation, computerised model verification, operational validation and data validity are treated apart. We follow the framework; we do not claim certification or compliance. We also follow its advice not to combine results into one validity score.
- **Li et al.** (Li et al., 2026) for statistical measures of synthetic CAN traffic. We used four of their raw measures: variation of inter-arrival times, gap ratio, normalised identifier entropy and Gini coefficient. Our code reproduced their published values for ROAD to the published precision; for CAN-MIRGU entropy and Gini agree, and the variation is 1.93 against 1.95 and the gap ratio 2.56% against 2.6%. We did not use their combined scores or treat their suggested ranges as thresholds. Payload measures are our own.
- **AutoHack** (Song et al., 2026) for artifact practice: labels defined at frame transmission, separate training and test sessions, event-driven traffic, hardware tiers and numeric pass criteria. AutoHack's recordings served as an independent timing reference and were never used to train, tune or test a detector.

**Verification** asks whether the output matches the generator's specification. **Validation** asks whether it resembles real vehicles for the stated purpose. A pass in one says nothing about the other.

**Simulation-based and physical validation.** Everything here is simulation-based: distributions of simulated traffic were compared with recordings of real vehicles. No test was made on a physical vehicle, no attack was injected into a real bus, and no physical effect of an attack was verified.

## 2. Purpose against which validity is judged

Labelled, reproducible CAN traffic of simulated fleets of 20 to 200 cars, for developing and comparing methods that detect attacks and link them across a fleet. Outside this purpose: manufacturer message content, physical effects of attacks and detection performance on real cars.

## 3. Roles of real recordings

| Role | Recordings | Use |
|---|---|---|
| Calibration | commaCarSegments: 18 platforms, 216 cars, 432 segments. ROAD: 12 normal captures. CAN-MIRGU: one benign file. can-train-and-test: 8 attack-free files of 4 cars. HCRL/OCSLab 2019 challenge | Generator parameters and acceptance limits |
| Development | commaCarSegments D1 (7 platforms), D2 (17), D3 (120 cars) | Comparing generator versions; each set is spent |
| **Independent validation** | commaCarSegments **Final A**: 7 unseen models, 84 cars, 168 segments. **Final B**: 8 models of 3 unseen manufacturers, 96 cars, 192 segments. **AutoHack**: one 2023 Hyundai | Opened once each, on 21 December 2026, after the generator was frozen |

The sets were drawn from the publisher's file list before any log was downloaded. No platform, model line, device, drive or file is shared between the validation sets and any other set.

| Set | Platforms |
|---|---|
| Calibration | Chrysler Pacifica 2019 Hybrid; Ford F-150 Mk14; Honda Accord, Civic (Bosch), CR-V 5G, Insight, Odyssey, Pilot; Hyundai Elantra 2021, Palisade, Santa Fe 2022, Sonata, Tucson 4th gen; Lexus RX TSS2; Toyota Avalon 2019, Camry, Corolla TSS2, Sienna |
| Final A | Chevrolet Volt; Ford Explorer; Jeep Grand Cherokee; Lexus ES TSS2, NX TSS2; RAM 1500; Toyota Highlander TSS2 |
| Final B | Mazda CX-5 2022, CX-9 2021; Subaru Forester, Impreza, Outback; Volkswagen Golf Mk7, Jetta Mk7, Tiguan Mk2 |

**Limits of this independence.** Final A and B come from the same collection as most calibration data. Some Final A cars share a manufacturer with calibration cars. A device was taken to be one car; drivers are unknown. AutoHack's training file had been read once before, for an integrity check of rows, labels, time order and frame lengths. The verdicts therefore rest on its test files, which had not been opened.

## 4. Measures, limits and decisions

**Driving.** Nine distances between simulated and real distributions: acceleration, jerk, braking to a stop, launch, sideways acceleration per turn, brake duration, brake applications per km, time stationary, stops per km. Each is divided by the typical difference between two real car models, so 1 means "as far as another real model".

**Structure.** Sixteen measures: identifier entropy, Gini, share of the ten per cent most frequent identifiers, non-cyclic frames, number of period classes, periods on a list of round periods, static, slow and always-changing identifiers, constant bits, 8-byte identifiers, context-dependent identifiers, co-occurrence, next-identifier uncertainty, co-change and distinct payloads per frame.

**Limits.** 90th percentile of the distance of one real calibration model from the others:

| Measure | Limit |
|---|---|
| Acceleration | 1.56 |
| Jerk | 1.80 |
| Braking to a stop | 1.57 |
| Launch from rest | 1.47 |
| Lateral acceleration per turn | 1.62 |
| Brake duration | 1.48 |
| Brake applications per km | 2.26 |
| Time stationary | 2.05 |
| Stops per km | 2.06 |
| Median bus-structure distance | 1.24 |

**Weaknesses of these limits.** They were proposed with the development results known. They are somewhat generous, because single models have few recordings and noisy distances. They measure closeness to typical cars, not fitness for a particular detector. The structure limit was inconclusive on development cars, which was stated before validation.

**Decision.** With the 95% interval from 300 hierarchical resamples: **within** if the whole interval is at or below the limit, **outside** if it lies above, otherwise **inconclusive**. Inconclusive is never read as agreement, and a value above its limit is flagged. Final A and B are judged apart. Ten measures on two sets give twenty intervals, of which about one may miss by chance; no correction is applied.

**Structure rule (pass or fail).** On unseen Toyota and Lexus models, the detailed vehicle must have a lower median distance than the lightweight one and be closer on at least 9 of 16 measures; ties count against it; at least 3 usable models are needed.

**Timing rule.** Against AutoHack, per period class: median jitter may differ by no more than the four calibration cars with suitable time stamps differ from one another. If more than 5% of neighbouring frames lie closer than physically possible, or time steps are coarser than 0.05 ms, timing counts as not validated. The same principle applies to load variation in 1 s and 10 ms windows.

**Not judged.** Payload statistics are reported without a verdict because no limit could be justified.

## 5. Exact checks (pass or fail, every released session and package)

| Group | Content |
|---|---|
| X1–X6 | Labels agree with attack records; one status per attack; campaign deviations visible; nothing crosses splits; one split per session; the dictionary lists every value |
| X7 | Same seed and versions give identical bytes |
| X8, X9 | No collision, emergency stop or speed mismatch; frames obey bus timing and priority |
| X10–X12 | Planted faults are reported; every parameter has a source or is marked assumed; no third-party frame in the release |
| P1–P6 | No collision, emergency stop or teleport; sideways acceleration at most 8 m/s²; forward at most 5 m/s², braking at most 9 m/s²; junction lanes entered at most 3 m/s above their limit; speed equals SUMO's; no pedal conflict, engine speed plausible |
| M1–M6 | No internal names or paths; one form of every identifier; complete dictionary; aligned labels and recounted attacks; consistent pairs, campaigns and look-alikes; attack mode agrees with the frames |
| L1–L3 | No car, seed or specific recipe in two splits; no attack payload sequence shared by training and test; names and order say nothing about coordination |

A session that fails is replaced by the next feasible reserve seed of the same specification, a twin pair as a whole. Generation stops if one reason accounts for more than 2% of sessions.

**Shortcut checks.** S1 simple rules on simulated and real attacks; S2 linking by one cue; S3 session attributes against labels; S4 recognising a vehicle across sessions; S5 attack durations. The joint test on twin pairs passes if its AUROC lies in 0.45–0.55 or its interval includes 0.5.

## 6. Benchmark and transfer rules

- Unit: one vehicle and one second. Alarm limits on validation data only: 1 false alarm per 1,000 normal seconds (main), 0.1 and 10 (reported).
- Intervals from resampling whole sessions. No ranking or class below 10 sessions with the attack. Default settings, no tuning.
- The benchmark is not blind to development results: the authors expected replaced values to be hard and few modes to meet the false-alarm bound.
- **Transfer to real cars.** Primary test, fixed beforehand: random forest trained on detailed vehicles, one normal recording of the target car as reference, alarm limit from FleetCAN-Sim, on can-train-and-test. *No worse than a reference detector* requires the lower bound of the paired recall difference above −0.10 **and** the upper bound of the detector's own false alarms at or below 2 per 1,000. *Worse* needs one clear breach. *Transfers* requires "no worse" against both the untrained rule and a forest trained on other real cars.
- Both margins are conventions chosen by the authors, not published standards and not externally reviewed. They were fixed and hashed before any real recording was scored.
- Transfer results are never evidence of realism.

## 7. Changes and deviations

Rules were never edited in place; each change was written down with its reason and with what had been seen. None was made after the validation recordings were opened, except the entries marked †, which concern generation or benchmarks and changed no acceptance criterion.

| # | When (2026) | Change | Known at the time |
|---|---|---|---|
| 1 | 19 Dec | Correction of fact: AutoHack's training file had been read once for integrity | No simulation run |
| 2 | 19 Dec | Code for jitter, burstiness and new normal identifiers fixed; list of round periods extended from calibration cars | Calibration data |
| 3 | 19 Dec | **Physical turning limit (8 m/s²) added.** It removed the best-scoring driver model, EIDM; IDM was selected, with a worse score | **Development results of both models** |
| 4 | 19 Dec | Physical limits P1–P6; selection score with seven distances; rules for campaign artifacts, detailed profiles and splits | Two looks at development set D1 |
| 5 | 20 Dec | Two distances added (time stationary, stops per km); new development set D2, one look; matched twins; baseline rules | D1 spent |
| 6 | 20 Dec | Fault in the simulated roads repaired: sharp corners on fast ring roads. Selection repeated with equal seeds, twice | Calibration cars |
| 7 | 20 Dec | Minimum turning radius of 5 m, because SUMO's heading jumps at some junctions. Fourth comparison on calibration cars, which makes calibration results optimistic | Calibration cars |
| 8 | 20 Dec | Two generator faults repaired: engine speed at start, duplicated polls. One error of the independent checker corrected | After the look at D2 |
| 9 | 20 Dec | Order of work: validation before full generation. **The D2 structure results were withdrawn**, because repair 8 had changed their inputs. Second correction of the checker | D2 results |
| 10 | 20 Dec | Fast-road braking reduced; payload changes smoothed; equal attack durations in twins; name leak removed; metadata, leakage and usability checks added; development set D3, one look | Diagnosis on calibration cars |
| 11 | 20 Dec | Four flooding identifiers in equal shares, a design choice that claims nothing about frequency | Before any detector ran on the changed data |
| 12 | 20 Dec | Signal check added as a baseline; coverage of hard attacks measured | Baselines by mode on development data |
| 13 | 21 Dec | Transfer test, sensitivity breakdown and third-party detector specified. AutoHack then excluded from any detector use | Development results |
| 14 | 21 Dec | The ten limits adopted; three-way decision with "inconclusive"; second-computer and human tests **deferred** | Development results; validation sets still closed |
| 15 † | 23 Dec | Transfer margins and recording rules (duplicates, shared drives, suitability of normal seconds) | All synthetic benchmark results; no detector scored on real recordings |

**Deviations and corrections during generation and benchmarking †**

| Event | Handling |
|---|---|
| The generation runner stopped when all rejections together passed 2%, although the rule is 2% per reason | Runner corrected to the written rule; generator and criteria unchanged |
| The frozen replacement function did not keep the fleet size of twin pairs, although the written rule requires the same specification | The original size is passed to the same function, for every pair; recorded as a deviation from that function |
| Nine sessions failed the independent check and three training sessions repeated the first 20 frames of a test attack | Replaced by reserve seeds. The checker was not changed, although two of the nine were sound data |
| Four sessions of scenario S6 in which chance hid the pattern | Replaced; the pattern is therefore always visible |
| The column `recipe` gave the campaign's base recipe for varied attacks | Corrected in all editions |
| The packaged scoring tool stopped on large editions (joining bit masks) | One function corrected; no data changed |
| The structure script stopped after printing "no decision" for Final B | Not run again, because the set may be opened only once; all measures had been printed |
| The transfer scoring stopped in one variant without timing features | Two rules that need such features left out of that variant; main scores unchanged |

**Rejected or withdrawn results.** The Honda-like detailed profile failed its rule at first, later passed on D2, and that pass was withdrawn (change 9). No validation set contains a Honda, so the profile is not in the dataset.

## 8. Hashes of the original protocol texts

The original working documents are kept by the authors. These SHA-256 values identify them:

| Text | SHA-256 |
|---|---|
| Protocol 1.0, 19 December | `1ae8e6e3e749403eadf0b122b5d9fce673f5c5bbc14a5a7bd77b822af2d7375a` |
| Change 1 | `3624dd01782c1c4c5db33f6765a5c07f15ee6542a8df79c739d510e67c113f45` |
| Change 2 | `122cfdd04668b2f480341c5eb68e69b8f2fe35fbf6bd2d067cb9f30028d9b4e8` |
| Change 3 | `e88a1581423236755594f1a6f20adcaeb49d9d6029c2af644fc2495ffe79bc06` |
| Change 4 | `d74d8e619332223d84d79df17d31245cc838a86bd076093a696d1af77f93098c` |
| Change 5 | `c71e22e71df9a0bac9f415808984183205e75dcca5a00e27d3c481a124fc9a30` |
| Change 6 | `6cb04fa10e86523a61278a46d1267f0fc1124503f0c1f094b8f7fac33f1d7fd6` |
| Change 7 | `252ca7df1ea2e7291d41faa45ad29ecbdb740925b1f4970bd8d107ead36d5617` |
| Change 8 | `c9839a956e25751204bc78d9bd59c9540f06722c3608fd956bf38dee4a256210` |
| Change 9 | `0baa446f6eb9d2be090f3de2685f7b97035b4b7ec147d2f773db73ce7daa9f99` |
| Change 10 | `84aaab8d39c182db8bb840847d64030ddcc398cecb549d90d7248fe308f3e01e` |
| Change 11 | `472ab924844e98c2f5ddd7d87dc853070ebf33b5bd55774b70488384f74ff7a1` |
| Change 12 | `ea738b7b00e1e40ee36ff2c3cbca68d40d2b906d188a468b68b2f8c8bdc564bb` |
| Change 13 | `91a29908438625a6b52523a44f80943765d6a060973a2b799d13fdc2f3426363` |
| Change 14 | `6b35c6692659a43f5628dd62586079946e4396b56aa3ec7c86b81fe6ef0ad782` |
| Protocol 1.2, 20 December | `68ad85e2704e5ca990748c65f7fecc5af3fd0e08606e88e0af6e1ffd3f85aaff` |
| Protocol 2.0, 21 December, final | `02db51ad8970a94c15c618300ac9aa975aaa4d686554b401e5bd71fa986a01b3` |
| Benchmark configuration, 23 December | `4eeba99b686e58d2fc8ed7445d1761d09b3052f4665f00f0ecbc8985f184cadd` |
| Change 15 | `6129393c409be5677cf2dd17dc3f6390d99d2434d0be1b6f050e76190a592647` |
| Change 15, clarifications | `df69c094461f5d0a9997b4de1c1a62786056c66cdd7cd7c4aa520e2834f2f06b` |

## 9. Not carried out

Reproduction on a second computer (criterion: 10 of 10 sessions identical) and a usability test with human researchers outside the project were planned and deferred. **Neither is claimed.**

## References

- Li, Junhui; Ersotelos, Nikolaos; Tsompanas, Michail-Antisthenis; Epiphaniou, Gregory. Challenges and opportunities of synthetic data generation for machine learning-based intrusion detection systems in in-vehicle networks. *Vehicular Communications*, 2026, vol. 58, article 100998, doi:10.1016/j.vehcom.2025.100998.
- Sargent, Robert G. Verification and validation of simulation models. *Proceedings of the 2010 Winter Simulation Conference*, 2010, pp. 166–183, doi:10.1109/WSC.2010.5679166.
- Sargent, Robert G. An introduction to verification and validation of simulation models. *2013 Winter Simulations Conference (WSC)*, 2013, pp. 321–327, doi:10.1109/WSC.2013.6721430.
- Song, Yuchan; Ahn, Sejun; Baek, Seungjin; Kim, Hyeonseong; Kim, Huy Kang; Jeon, Sanghoon. AutoHack: A Physically Verified Multi-Bus CAN Dataset for Intrusion Detection System Evaluation. *4th USENIX Symposium on Vehicle Security and Privacy (VehicleSec '26)*, 2026, pp. 237–252.
