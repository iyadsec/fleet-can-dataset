# 9. Independent benchmark results

Reference results, not a ranking of methods. All values can be recomputed with the published scripts (`11_REPRODUCIBILITY.md`); the transfer test and AutoHack's detector also need files that users obtain from their publishers; the complete tables are in `benchmarks/reference_results/`.

**Setting.** One vehicle and one second is one decision. The alarm limit is set on validation data at 1 false alarm per 1,000 normal seconds and kept for all tests. 17 features; identifier values are not features; default settings; no tuning. 95% intervals resample whole sessions. Results are not comparable with frame-level results on other datasets.

## 1. Detection, lightweight vehicles, standard edition, T1–T4

84 sessions with 570 attacks.

| Detector | Recall | False alarms per 1,000 | Precision | F1 | AUROC | PR-AUC | Attacks found |
|---|---|---|---|---|---|---|---|
| timing and new-ID rule | 0.81 (0.74–0.88) | 0.92 (0.43–1.74) | 0.94 | 0.87 | 0.962 | 0.897 | 0.87 |
| isolation forest | 0.62 (0.51–0.71) | 0.93 (0.76–1.14) | 0.92 | 0.74 | 0.930 | 0.711 | 0.71 |
| logistic regression | 0.89 (0.82–0.96) | 6.75 (2.93–11.31) | 0.71 | 0.79 | 0.958 | 0.841 | 0.94 |
| random forest | 0.92 (0.85–0.98) | 9.47 (4.06–16.21) | 0.64 | 0.75 | 0.963 | 0.912 | 0.96 |
| gradient boosting | 0.92 (0.85–0.98) | 9.80 (4.41–16.64) | 0.63 | 0.75 | 0.964 | 0.849 | 0.96 |
| XGBoost | 0.92 (0.85–0.98) | 5.90 (2.68–10.06) | 0.74 | 0.82 | 0.964 | 0.861 | 0.96 |
| signal check | 0.57 (0.49–0.64) | 1.36 (0.85–2.02) | 0.88 | 0.69 | 0.857 | 0.669 | 0.67 |

On detailed vehicles (35 sessions, 221 attacks) the rule reaches a recall of 0.98 at 0.43 false alarms per 1,000, XGBoost 0.98 at 0.61 and the random forest 0.98 at 9.0. Most intervals overlap, so no best detector is named.

**False alarms come from unfamiliar buses.** On lightweight models seen in training the forest stays near its target (0.28 in T1, 0.43 in T3). On new models in T2 it raises 329 per 1,000 (276–398). Report false alarms per split and per car, never pooled only.

## 2. Recall by attack mode, lightweight vehicles

| Family | Mode | Sessions / attacks | Rule recall | Forest recall | Class |
|---|---|---|---|---|---|
| Flooding | 0x000 | 11 / 37 | 0.83 (0.48–0.97) | 1.00 (0.72–1.00) | Intermediate |
| Flooding | Unused identifier | 7 / 19 | 0.73 (0.43–1.00) | 1.00 (0.59–1.00) | Not classified |
| Flooding | Target identifier | 10 / 33 | 0.95 (0.89–0.99) | 1.00 (0.69–1.00) | Intermediate |
| Flooding | Top priority | 11 / 38 | 0.85 (0.74–0.99) | 1.00 (1.00–1.00) | Intermediate |
| Fuzzing | Identifier | 17 / 44 | 0.83 (0.74–0.92) | 1.00 (0.80–1.00) | Intermediate |
| Fuzzing | Payload | 16 / 63 | 0.74 (0.58–0.86) | 1.00 (0.79–1.00) | Intermediate |
| Fuzzing | Both | 16 / 42 | 0.81 (0.67–0.97) | 1.00 (0.79–1.00) | Intermediate |
| Malfunction | Inject | 18 / 77 | 0.85 (0.73–0.90) | 0.98 (0.92–1.00) | Intermediate |
| Malfunction | Replace | 11 / 28 | 0.00 (0.00–0.28) | 0.01 (0.00–0.02) | Challenging |
| Replay | All messages | 11 / 42 | 1.00 (0.99–1.00) | 1.00 (0.72–1.00) | Detector-dependent |
| Replay | Selected messages | 20 / 147 | 0.98 (0.96–0.99) | 1.00 (0.99–1.00) | Detector-dependent |

A mode is *readily detected* if both detectors reach a lower bound of recall of at least 0.90 with at most 2 false alarms per 1,000 (upper bound); *challenging* if the upper bound of recall is below 0.50 for both; *detector-dependent* if they disagree; otherwise *intermediate*. Below 10 sessions a mode is not classified, which covers every mode on detailed vehicles.

**Replaced values** are almost invisible to traffic-based detectors: none finds more than 3% of attacked seconds. In the hard-attack set (31 lightweight sessions, 147 such attacks) the rule finds none, the forest 2% and a check of related signals 47% (34–60%, on the 142 attacks against car models with training data).

**Third-party detector.** AutoHack's published code, unmodified and retrained on part of our training split, works on single frames. Its random forest finds 96% of flooding frames (macro F1 0.70). XGBoost with the raw identifier marks 0.3% of the frames that flood the target identifier as an attack of any kind, and 97% without it, in only two sessions.

## 3. Harmless irregular traffic

False alarms per 1,000 on detailed vehicles for detectors trained with all traffic, without harmless irregular traffic, and without the same amount of ordinary traffic (control):

| Kind of normal second | Seconds | Forest: all | Forest: without | Forest: control | XGBoost: all | XGBoost: without | XGBoost: control |
|---|---|---|---|---|---|---|---|
| Diagnostic exchange | 1,646 | 14.6 | 281.9 | 14.6 | 0.0 | 198.7 | 0.0 |
| ECU reset | 121 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| Sensor drop-out | 169 | 0.0 | 0.0 | 0.0 | 5.9 | 0.0 | 17.8 |
| Load spike | 336 | 65.5 | 0.0 | 50.6 | 98.2 | 0.0 | 0.0 |
| Fleet roll-out | 2,122 | 27.8 | 0.0 | 28.3 | 0.0 | 0.0 | 0.0 |
| Fleet mode change | 3,711 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.1 |
| Scheduled poll | 1,109 | 14.4 | 0.0 | 14.4 | 0.9 | 0.0 | 6.3 |
| Other event-driven traffic | 9,939 | 14.8 | 0.0 | 14.8 | 0.2 | 0.0 | 1.9 |
| Ordinary seconds | 65,696 | 13.8 | 0.0 | 13.8 | 0.5 | 0.0 | 2.0 |
| All normal seconds | 252,208 | 9.0 | 1.8 | 9.0 | 0.6 | 1.3 | 2.1 |

## 4. Campaign recognition

With every attack given, close start times separate campaigns from their independent twins with an AUROC of 0.92 (0.79–0.95), against look-alikes in T1–T4 with 0.65 (0.47–0.93, inconclusive), and against harmless fleet events with 0.33 (0.17–0.61). From real alarms:

| Alarms from | Test | Campaigns found | Sessions without a campaign that raise a campaign alarm | Harmless fleet events reported as a campaign |
|---|---|---|---|---|
| timing and new-ID rule | T1–T4 | 0.66 (0.55–0.77) of 65 | 0.24 (0.13–0.35) of 54 | 2 of 34 |
| timing and new-ID rule | T5 | 0.64 (0.45–0.82) of 22 | 0.41 (0.23–0.64) of 22 | 1 of 12 |
| random forest | T1–T4 | 0.78 (0.68–0.88) of 65 | 0.52 (0.39–0.65) of 54 | 9 of 34 |
| random forest | T5 | 0.82 (0.64–0.95) of 22 | 0.68 (0.50–0.86) of 22 | 7 of 12 |
| XGBoost | T1–T4 | 0.80 (0.69–0.88) of 65 | 0.50 (0.37–0.63) of 54 | 10 of 34 |
| XGBoost | T5 | 0.82 (0.64–0.95) of 22 | 0.68 (0.50–0.86) of 22 | 5 of 12 |

## 5. Shortcut checks

- **Joint test on 56 twin pairs: passed.** Ten properties other than start times give 0.502 (0.463–0.543).
- Simple rules catch 50–100% of simulated attack frames, depending on family and vehicle type, and 97–100% in 20 real attack recordings.
- **The road network is slightly associated with attacks** (AUROC 0.42 and 0.53 for two networks). Do not use it as a feature.
- One of nine vehicle models can partly be recognised across sessions from its message periods.

## 6. Transfer to real cars: failed

Primary test on can-train-and-test (four cars, 40,524 normal seconds in 69 recordings), rules fixed beforehand. Only the first row is the primary test.

| Detector (training data) | Flooding (11 recordings) | Fuzzing (14) | Injection (54) | False alarms |
|---|---|---|---|---|
| Random forest (FleetCAN-Sim) | 1.00 (0.72–1.00) | 1.00 (0.77–1.00) | 1.00 (0.93–1.00) | **993.5 (974–1,000)** |
| Random forest (other real cars) | 1.00 (0.72–1.00) | 0.93 (0.58–1.00) | 0.95 (0.70–1.00) | 168 (15–652) |
| Random forest (same real car) | 0.99 (0.98–1.00) | 0.78 (0.44–0.98) | 0.97 (0.80–1.00) | 6.4 (3.0–9.5) |
| Rule (untrained) | 0.99 (0.98–1.00) | 0.35 (0.10–0.69) | 0.62 (0.14–0.93) | 0.27 (0–1.1) |
| XGBoost (FleetCAN-Sim) | 0.99 (0.98–1.00) | 0.63 (0.27–0.96) | 0.82 (0.45–0.95) | 0.17 (0–0.7) |

- **The forest does not transfer.** It alarms in almost every normal second, mainly because real buses carry more frames per second (1,450–2,570) than the simulated detailed vehicles (about 970).
- A forest trained on *other real cars* also breaks the limit, and even one trained on the same car does not meet it.
- Its ranking survives (AUROC 0.995 flooding, 0.86 fuzzing, 0.94 injection). Resetting the alarm limit on normal traffic of the target car lowers false alarms to 64 per 1,000 (2–162), still too many.
- XGBoost stayed within the limit on these four cars, but raised 230 and 641 false alarms per 1,000 on CAN-MIRGU and ROAD. It was one of eight detectors in a secondary analysis: a lead, not a finding.
- The target cars are not independent of the generator: their attack-free files helped to calibrate its timing. This could only favour transfer.
- In the other direction, a forest trained on the real cars raises 421 false alarms per 1,000 on detailed vehicles with its own limit.
