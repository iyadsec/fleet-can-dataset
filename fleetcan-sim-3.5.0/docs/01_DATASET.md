# 1. The dataset

## Description

FleetCAN-Sim is a synthetic dataset of Controller Area Network (CAN) traffic from fleets of 20 to 200 simulated vehicles observed over the same minutes. Every frame is labelled, every attack is recorded on five levels (frame, attack, vehicle, campaign, session), and attacks may be single, independent, or part of a **campaign**: attacks on several vehicles started by one command.

All traffic is simulated. No recording of a real vehicle is contained.

## Purpose

Public CAN intrusion datasets record one vehicle at a time. They cannot answer questions that arise when many vehicles are watched together: does an attack recur on other vehicles, are simultaneous anomalies one campaign or a coincidence, and how many false alarms arise across a fleet? FleetCAN-Sim is meant for **developing and comparing methods that detect attacks on CAN traffic and that link attacks across a fleet**. It complements recordings of real vehicles and does not replace them.

## Scientific contributions

1. **Fleet-scale data with campaign ground truth**, including controls: independent attacks made to look like a campaign, harmless fleet-wide events, and 56 twin pairs of sessions that share fleet, traffic, targets and attack contents and differ only in coordination.
2. **A generator compared with real vehicles it had not been built from**, under limits fixed beforehand. Favourable, inconclusive and unfavourable results are all reported (`07_VALIDATION_RESULTS.md`).
3. **Reference benchmarks** at a fixed false-alarm rate, by attack mode and test split, with checks for artificial shortcuts and a transfer test to real cars, which failed (`09_BENCHMARK_RESULTS.md`).
4. **A reproducible artifact**: seeded sessions, checksums, an independent package checker and reference numbers with numeric pass criteria (`11_REPRODUCIBILITY.md`).

## Editions

| Edition | Sessions | Vehicle-hours | Attacks launched | Campaigns | Vehicle streams | CAN frames | Attacks observed |
|---|---|---|---|---|---|---|---|
| Sample | 46 | 49.6 | 147 | 20 | 920 | 84,427,991 | 142 |
| Standard | 304 | 897.9 | 2,003 | 129 | 16,549 | 1,426,451,007 | 1,972 |
| Hard-attack | 41 | 107.3 | 285 | 31 | 2,200 | 165,007,379 | 282 |
| Full | 1,066 | 3,438.2 | 5,806 | 440 | 63,069 | 5,211,025,421 | 5,725 |

| Edition | Use |
|---|---|
| Sample | Learning the format and testing code. Built from development seeds; never report scores on it |
| Standard | Main benchmark: training, validation and test splits |
| Hard-attack | Additional test set, rich in attacks that are hard to detect; scored separately |
| Full | All 1,066 sessions; contains the standard and hard-attack sessions |

Do not combine editions: standard and hard-attack are subsets of full.

## Composition of the full edition

Attack bursts by mode. *Unobserved*: launched, but no frame was released because the vehicle was offline or its bus overloaded. *Censored*: due after the session ended; the mode is then unknown, so the number is given once per family.

| Family | Mode | Observed | Unobserved | Censored (family) | Sessions |
|---|---|---|---|---|---|
| Flooding | 0x000 | 453 | 4 | 70 | 65 |
|  | Unused identifier | 248 | 2 |  | 60 |
|  | Target identifier | 428 | 2 |  | 64 |
|  | Top-priority identifier | 430 | 4 |  | 65 |
| Fuzzing | Identifier | 417 | 6 | 32 | 108 |
|  | Payload | 473 | 10 |  | 98 |
|  | Both | 492 | 8 |  | 100 |
| Malfunction | Inject | 802 | 8 | 94 | 148 |
|  | Replace | 518 | 9 |  | 108 |
| Replay | All messages | 225 | 9 | 64 | 50 |
|  | Selected messages | 1,239 | 19 |  | 188 |
| **Total** | 11 modes | 5,725 | 81 | 260 | |

Sessions by scenario:

| Scenario | Sessions |
|---|---|
| S0 attack-free (plain / with synchronised fleet events) | 394 (215 / 179) |
| S1 single attack | 48 |
| S2 look-alike (separated / overlapping / common cause / twin) | 184 (48 / 48 / 32 / 56) |
| S3 simultaneous campaign | 124 |
| S4 staggered campaign | 172 |
| S5 campaign plus look-alikes | 80 |
| S6 deviating campaign | 64 |

Other design variables:

| Variable | Distribution |
|---|---|
| Fleet sizes, lightweight | 20 to 200 vehicles |
| Fleet sizes, detailed | 20 or 50 vehicles |
| Clock classes | good 525, moderate 369, poor 172 |
| Road networks | U1–U6, with U3 and U5 held out for T3 |

## Recommended research applications

| Application | Supported by | Keep in mind |
|---|---|---|
| Comparing traffic-based detectors on single vehicles | Four attack families in 11 modes; fixed false-alarm protocol; reference results | Report recall and false alarms, not AUROC alone |
| Recognising coordinated campaigns, correlating alerts across a fleet | Labelled campaigns, look-alikes, twin pairs, imperfect vehicle clocks | Campaign patterns are designed, not observed |
| Studying false alarms on harmless irregular traffic | Labelled diagnostics, roll-outs, polls, drop-outs, resets, load spikes | Diagnostics are simplified; no UDS |
| Generalisation to new cars, models, roads and attack combinations | Splits T1–T4 | Few sessions on unseen target identifiers; no conclusion possible there |
| Attacks that replace existing values, signal-based detection | `malfunction` with mode `replace`, DBC files, related signals | Jerk and fast-road braking differ from real driving; vehicles do not react to attacks |
| Studying the gap between synthetic and real data | Generator source, reference results, transfer protocol | Direct use on real cars failed. Set alarm limits and test on the target car |
| Teaching and testing of tools | Sample edition, loader, package checker | – |

Uses that are **not** supported are listed in `10_LIMITATIONS_AND_USE.md`.
