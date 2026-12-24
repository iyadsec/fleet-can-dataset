# 10. Limitations and intended use

## Not suitable for

- claims about a specific real vehicle or manufacturer;
- evidence that a detector works on real cars, safety cases or type approval;
- training a detector for direct use in real cars;
- physical effects of attacks, research on driving behaviour, estimates of how often attacks occur;
- absolute bus-load studies;
- comparing detection scores with those of other datasets.

## Limitations

1. *Jerk and braking at speed.* Jerk is inconclusive against its limit, with the value above the limit. Brake applications above 60 km/h are 2.6–3.5 times too frequent. We make no claim of realistic jerk or of realistic braking at speed. Results from signal-based detectors that use these features carry this caveat.
2. *Short-term burstiness.* Load variation in 10 ms windows is outside the limit against AutoHack. We make no claim about 10 ms bursts.
3. *Traffic volume and coverage.* The detailed type carries about half the frames of a real bus. The lightweight type has 10 identifiers and about a sixth of the traffic. Results from rate-based detectors and from the lightweight type do not transfer to full buses, and we label them as such. The cost is measured: a forest trained on the detailed type flags almost every normal second of real cars, mainly because they send more frames.
4. *Make-specific structure.* Structural fidelity is shown only for Toyota- and Lexus-like buses. It is not shown for Subaru, Mazda or Volkswagen.
5. *Inconclusive measures.* Acceleration, launch and stops per km (Final A), and launch and lateral acceleration (Final B), are reported as inconclusive, not as agreement.
6. *One reference vehicle for timing.* Timing is validated against a single independent vehicle.
7. *Designed campaigns.* No public record of real fleet-wide CAN attack campaigns exists, so campaign timing is designed rather than observed. Campaign-recognition results therefore measure performance on designed patterns, not on real adversaries.
8. *No physical response.* An attack changes the frames sent but not the vehicle's subsequent motion. Detectors that check physical consistency, for example a brake command without any deceleration, cannot be evaluated realistically.
9. *Attack coverage and protocols.* The attacks cover flooding, fuzzing, malfunction and replay on a single logical bus. Suspension attacks, diagnostic spoofing and multi-bus attacks are not included. Diagnostic traffic is a simplified OBD-II-style request and response, not UDS.
10. *Few unseen target identifiers.* Attack targets are vehicle functions, so target identifiers are shared between training and test except for models E and H. Evaluation on unseen target identifiers is therefore limited. They occur in five test sessions of the full edition, too few for a conclusion.
11. *Detection difficulty.* Most attack modes are easy to rank: AUROC exceeds 0.99 for flooding, fuzzing and replay. We therefore report recall and false alarms at fixed operating points, and we use the hard-attack set and campaign recognition, rather than headline AUROC, to rank methods.
12. *Selection by physical checks.* A session was rejected when any vehicle braked harder than 9 m/s², or crossed a slow junction lane more than 3 m/s above its limit. Of the 1,112 sessions generated for the 1,066 of the full edition, 32 were rejected by these two checks. Twelve more were rejected afterwards: nine failed the independent check of the released files and three training sessions held an attack whose first 20 frames equalled those of a test attack. Two sessions left with a rejected twin. Each was replaced by the next feasible reserve seed of the same specification. Rejection was not random. All 15 junction rejections fell on two of the six road networks (U4 and U6; Fisher exact p = 4 × 10⁻⁶), and larger fleets were rejected more often, because one vehicle is enough to reject a session. All 17 braking rejections were emergency stops of lightweight vehicles at the 9 m/s² limit, which they exceeded only by floating-point rounding. The released data therefore lacks the extreme tails of braking and junction speed. In scenario S6, sessions in which chance hid the assigned member pattern were also replaced, so the pattern is visible more reliably than it would be in practice.
13. *Attack content seen during development.* Of the 1,475 session-specific recipes in the full edition, 22 had been used in development sets, 14 of them in test splits T1–T3. Two campaigns in T1 and two twin pairs in T5 also vary content used in development.
14. *Replay of unsent frames.* A replay attack copies the vehicle's planned traffic. If a benign drop-out or ECU reset falls into the copied window, the attack repeats frames that were never on the bus. Of 1,464 observed replay attacks in the full edition, one contains such a frame (1 of 4,977,017 replayed frames); three sessions with larger shares were replaced.
15. *Few sessions per attack mode.* In the standard edition, one of 11 modes on lightweight vehicles and all 11 on detailed vehicles have fewer than 10 test sessions, so methods cannot be ranked there.
16. *No direct transfer.* The primary transfer test failed. Detectors trained on FleetCAN-Sim must be recalibrated and tested on real traffic before any use in real cars, and even a recalibrated forest raised too many false alarms.

## Effect on intended uses

(a) traffic-based detection on single vehicles; (b) signal-based detection; (c) campaign recognition; (d) false alarms on harmless irregular traffic; (e) generalisation to new models, roads and combinations; (f) synthetic-to-real transfer; (g) bus-load and rate studies. R: restricts; P: prevents; –: no effect.

| Limitation | (a) | (b) | (c) | (d) | (e) | (f) | (g) |
|---|---|---|---|---|---|---|---|
| 1 Jerk and braking at speed | – | R | – | – | – | R | – |
| 2 10 ms burstiness | R | – | – | R | – | R | R |
| 3 Traffic volume and coverage | R | R | – | R | R | R | P |
| 4 Make-specific structure | R | R | – | – | R | R | R |
| 7 Designed campaigns | – | – | R | R | – | – | – |
| 8 No physical response | – | P | – | – | – | – | – |
| 9 Single bus, simplified diagnostics | R | – | – | R | – | R | R |
| 10 Few unseen target identifiers | – | – | – | – | R | – | – |
| 12 Selection by physical checks | – | R | – | – | R | R | – |
| 13 Content seen in development | – | – | – | – | R | – | – |
| 15 Few sessions per mode | R | R | – | – | R | – | – |
| 16 No direct transfer | – | – | – | – | R | P | – |
| Deferred external reproduction | R | R | R | R | R | R | R |

Use (g) is prevented for absolute claims only. Use (f) is prevented for direct use without recalibration; studying the transfer problem itself remains possible.
