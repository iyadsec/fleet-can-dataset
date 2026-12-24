# 5. Training, validation and test partitions

Do not make your own random split: frames, vehicles and attack contents would leak.

| Split | Use | New compared with training |
|---|---|---|
| `trainB`, `validationB` | Training and limits for methods that learn normal traffic only. **No attacks** | |
| `trainA`, `validationA` | Training and limits for methods that need attack examples | |
| `T1` | Test | New cars and attacks, same vehicle models and roads |
| `T2` | Test | Vehicle models E and H. **The sessions also hold known models.** For a new-model score use only vehicles of models E and H |
| `T3` | Test | Road networks |
| `T4` | Test | Combinations of attack family and start pattern |
| `T5` | Test of campaign recognition: pairs of sessions with the same fleet, traffic, attacked vehicles and attack contents. In one the attacks are coordinated, in the other independent | Only the planned start times differ. An attack that starts late can be cut by the end of the session, so attack lengths may differ slightly. Vehicle names differ: match the two sessions by `car` in `vehicles.csv` |

Within an edition, no car, random seed or specific attack content (`recipe` beginning with C) occurs in two splits. Generic contents (G: random payloads, replay) may. Nor do the first 20 frames of a specific attack repeat between training and test. **Similar contents do occur**: an attack may use a value close to one in training. In particular, two T5 pairs of the full edition vary contents of `trainA` by up to 15%. Both sessions of such a pair do so alike, so the comparison within the pair stays fair.

**The sample edition is an exploratory resource, not an evaluation benchmark.** It was made from development sessions. Seven of its attack recipes also occur in the full edition, four of them in another role (training, validation or test). Never report scores on it, and never combine it with another edition.

**Attack contents seen during development.** 22 of the 1,475 specific recipes of the full edition had already been used in development sets of the generator and the baselines. 14 of them are in test splits T1, T2 and T3; T4 and T5 have none. A few more groups are variations, within 15%, of contents used in development: 2 campaigns in T1 and 2 twin pairs in T5. `KNOWN_OVERLAP.csv` lists all of them (column `match`: `exact` or `varied`). They do not leak from training to test inside an edition, but "new attacks" in T1 to T3 means new to the training data, not new to the authors. Report T1 to T3 with and without these attacks.

Set alarm limits on validation data. Use each test split once.

Models E and H occur in no training split. A detector needs a rule for them: the supplied baseline learns each such car from its own first 30 seconds, which are then not scored.

## Benchmark tasks

| | Task A: detection | Task B: campaign recognition |
|---|---|---|
| Question | Is this vehicle under attack in this second? | Do two attacks of one session belong to one campaign? |
| Unit | One vehicle and one second of its own clock. Attacked if it holds at least one attack frame. Seconds with `event` frames count as normal | A pair of observed attacks, within a campaign or within a look-alike group |
| Alarm limit | 1 false alarm per 1,000 normal units on `validationA` and `validationB` together | None; AUROC |
| Not scored | First and last second of a vehicle; the learning time of unknown models | Attacks that were not observed |
| Report | Recall and false alarms per 1,000 at the alarm limit, with 95% intervals from resampling whole sessions, and AUROC; for each test split, fleet type, **attack family and mode**; with the number of sessions, attacks and seconds behind each figure. For T2, also the score on vehicles of models E and H alone | AUROC against look-alike groups and against independent twins (T5) separately |

Unsupervised methods learn from `trainB` only. Supervised methods learn from `trainA`; using `trainB` as well is allowed if stated.

## Size of the partitions, full edition

| Split | Sessions | Purpose |
|---|---|---|
| trainB, validationB | 200, 42 | Attack-free training and threshold setting |
| trainA, validationA | 200, 80 | Training and validation with attacks |
| T1 | 200 | Test: new cars, new attack instances |
| T2 | 40 | Test: vehicle models not seen in training (lightweight only) |
| T3 | 120 | Test: road networks not seen in training (U3, U5) |
| T4 | 72 | Test: held-out combinations of attack family and campaign pattern |
| T5 | 112 | Test: twin pairs (56) for controlled campaign recognition |

The partitions were fixed by the session design, before any session was generated. An audit of all 192 pairs of partitions found no shared session, vehicle instance, seed, specific recipe, payload sequence or campaign schedule between training and test (`benchmarks/reference_results/all_overlap.csv`).
