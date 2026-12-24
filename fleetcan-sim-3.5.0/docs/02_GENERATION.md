# 2. Simulation and generation methodology

A session is fully determined by its specification and seed. Generation has seven stages:

1. **Design.** A seeded step fixes the fleet, road network, observation time, clocks, online periods, attacks and harmless events.
2. **Traffic.** SUMO 1.28.0 moves the vehicles at a 0.1 s step.
3. **Signals and encoding.** A vehicle model turns motion into signals; a DBC definition encodes them into CAN frames.
4. **Attacks.** An attack engine adds or changes frames. The signal model never sees attack information.
5. **Bus.** A logical bus model decides when each frame is sent.
6. **Validation.** 32 numbered checks accept or reject the session. A rejected session is never repaired.
7. **Export.** Vehicle clocks and online periods are applied and the files written.

## Traffic and driving

Six seeded synthetic road networks are used; no real map is involved.

| Network | Character | Speed limits (km/h) |
|---|---|---|
| U1 | Town centre | 30–50 |
| U2 | Suburb | 30–60 |
| U3 | Mixed town | 40–60 |
| U4 | Town with a ring road | 30–60, ring 100 |
| U5 | Outskirts | 50–80 |
| U6 | Expressway | 40–70, expressway 110 |

Networks are irregular grids with curves, T-junctions and mixed speed limits. Sixty per cent of junctions have fixed-time traffic lights. Lightweight sessions hold 20, 50, 100 or 200 vehicles and detailed sessions 20 or 50. The observation time is 120–300 s after a 60 s warm-up that is not recorded.

Vehicles follow the Intelligent Driver Model (IDM). Each draws its own acceleration, deceleration, headway and imperfection around calibrated medians, with a slow drift of preferred speed and random slowdowns on roads below 60 km/h. States are interpolated to 10 ms with a monotone cubic spline. Accelerator and brake come from a pedal model fitted to calibration vehicles.

*Model choice.* A second car-following model, EIDM, scored better on the fitted distances but drove through some junctions with sideways accelerations of up to 46 m/s². It was excluded by a physical check that was added after its results had been seen (`06_VALIDATION_PROTOCOL.md`, change 3; `validation/evidence/model_selection_physical_check.csv`).

## Vehicles

Two vehicle types exist. **Lightweight**: eight profiles (A–H) with small synthetic message sets. Each copies the counter and checksum style of a different public car platform. **Detailed** (`comprehensive_TL` in the files): one Toyota-like profile, built from per-message summary statistics of 12 cars of one real platform (period, length, change rate, constant bits, counter type). Its identifiers were drawn at random and its payload contents are synthetic; it was not derived from an existing DBC file.

| Profile | Messages | Signals | Periods (ms) | Message modes | Integrity fields |
|---|---|---|---|---|---|
| A | 6 | 20 | 10–1,000 | 5p, 1s | 4-bit sum, counter |
| B | 5 | 12 | 10–1,000 | 4p, 1s | 8-bit sum |
| C | 6 | 16 | 10–1,000 | 5p, 1s | CRC-8, counter |
| D | 9 | 23 | 20–1,000 | 6p, 2m, 1s | CRC-8, counter |
| E | 11 | 32 | 10–1,000 | 7p, 2m, 1e, 1s | CRC-8, counter |
| F | 13 | 46 | 10–1,000 | 10p, 1m, 1e, 1s | 4-bit sum, counter |
| G | 15 | 44 | 10–1,000 | 10p, 2m, 2e, 1s | CRC-8, counter |
| H | 17 | 49 | 10–1,000 | 12p, 2m, 2e, 1s | CRC-8, counter |
| Detailed | 93 | 264 | 10–6,800 | 89p, 2m, 2s | 4-bit and 8-bit sums |

Message modes: p periodic, m mixed, e event, s sporadic. Every car is an instance with its own optional messages and timing, and no instance occurs in two splits. A second detailed profile, Honda-like, remains in the generator but was not accepted by our tests and is **not in the dataset**.

## Bus and clocks

Each vehicle has one classical CAN bus at 500 kbit/s. Frame duration follows the exact bit count including CRC-15 and bit stuffing. The lowest identifier wins arbitration, each node has a queue of 32 frames, and a frame that has not been sent within 100 ms is dropped. ECU clocks have a rate error (80 ppm standard deviation); period jitter follows a Student-t distribution with a scale per period class (median 0.19–0.69 ms), capped at a fifth of the period.

Not modelled: bit-level arbitration races, error and overload frames, retransmission, bus-off, the physical layer, CAN FD and remote frames. Two nodes that send the same identifier at once are serialised instead of producing a bit error.

Vehicle clocks belong to one of three classes, applied at export:

| Class | Share | Residual offset | Drift | Re-synchronisation |
|---|---|---|---|---|
| Good | 50% | 10 ms (standard deviation) | ≤ 2 ppm | Every 60 s |
| Moderate | 35% | 200 ms (standard deviation) | ≤ 20 ppm | Every 300 s |
| Poor | 15% | Initial offset up to ±2 s | ≤ 50 ppm | None |

## Parameters and their sources

Every parameter in `generator/config/v31/parameters.yaml` and `config/v32/parameters.yaml` states its source and whether it is fitted, taken from a reference, a design choice or assumed. Notes such as "Amendment 10" or "Stage 3B" refer to the protocol changes listed in `06_VALIDATION_PROTOCOL.md`.

Real recordings were used only to compute statistics: driving limits, pedal constants and message structure from commaCarSegments, and message timing from ROAD, CAN-MIRGU, can-train-and-test and the HCRL/OCSLab 2019 challenge. None is redistributed.

**Assumptions without a public reference:** campaign timing, quality of fleet clocks, upload and offline behaviour, assignment of messages to ECUs, and the meaning of messages marked `structure_only`. They cannot be validated. Benchmark results are broken down by clock class, campaign pattern, offline share, fleet size and road network in `benchmarks/reference_results/std_sensitivity.csv`; these figures describe associations, not effects.

## Selection of sessions

**Sessions were selected.** 1,112 sessions were generated for the 1,066 of the full edition. A session was rejected when any vehicle braked harder than 9 m/s² (17) or crossed a slow junction lane more than 3 m/s above its limit (15), or when it failed the independent check (9) or repeated a training attack's bytes in a test split (3); two more left with their twins. All were replaced from reserve seeds. Rejection was not random: junction rejections occurred only on U4 and U6, and larger fleets were rejected more often. The most extreme braking and junction speeds are therefore missing. Do not use the data to study them.
