# 4. Attacks, campaigns and ground truth

| Family | What happens |
|---|---|
| `flooding` | Extra frames with one identifier at a fixed rate, from a few to more than 1,000 per second. Four modes, see below |
| `fuzzy` | Random identifiers or payloads |
| `malfunction` | Wrong but well-formed values in a real message. `mode` in `parameters`: `inject` adds frames, `replace` changes the vehicle's own frames |
| `replay` | Traffic recorded earlier is sent again |

The column `mode` in `attacks.csv` tells kinds of attack apart within a family:

| Family | Mode | Meaning |
|---|---|---|
| `flooding` | `zero` | Identifier 0x000, as in nearly all public recordings of flooding |
| | `unused` | 0x001 to 0x07F: higher priority than everything the vehicle sends, and never sent by it |
| | `own_target` | The identifier that carries speed, engine speed, accelerator, brake or steering |
| | `own_highest` | The vehicle's own identifier of highest priority. No public recording of this kind is known to us |
| `fuzzy` | `id`, `payload`, `both` | What is random: the identifier, the payload, or both |
| `malfunction` | `inject`, `replace` | Frames are added, or the vehicle's own frames carry the wrong value |
| `replay` | `all_messages`, `some_messages` | Which of the recorded messages are sent again |

**The four flooding modes were given equal shares by design.** This does not say how often each occurs in reality; no source states that. Public real recordings label high-rate injection on an existing identifier as spoofing or malfunction, not as flooding.

Keys in `parameters`: `can_id`, `dlc`, `payload`, `rate_hz` (frames sent); `id_mode` (flooding: same as `mode`); `id_in_use` (flooding: true if the vehicle sends this identifier itself); `id_range` (range of random identifiers); `mode` (fuzzy: identifiers, payload or both; malfunction: see above); `message`, `signal`, `manipulation` (what is falsified and how: `constant`, `offset`, `scale`, `ramp`); `stale_checksum` (the checksum does not fit the false value); `can_ids`, `window_s` or `window_relative_s`, `time_offset_ms` (replay: which traffic, from which time in the session or relative to the attack start, and how late).

Campaign start patterns: `simultaneous` (all at once, with small delays), `chain` (one after the other), `tree` (spreading), `waves`.

| Scenario | Content |
|---|---|
| `S0-plain`, `S0-sync` | No attack; `S0-sync` adds harmless events on many vehicles at the same time |
| `S1` | One attacked vehicle |
| `S2-sep`, `S2-ovl`, `S2-cc` | Independent attacks: far apart, overlapping, or around a common harmless cause |
| `S3`, `S4` | Campaign with a common start; campaign with staggered starts |
| `S5` | Campaign and look-alike independent attacks in one session |
| `S6` | Campaign whose members join late, leave early, or stop at times |
| `S2-twin` | Independent twin of a coordinated session (T5) |

## Intensity, duration and targets

Attack intensity is a share of the normal frame rate: 3%, 5%, 10%, 25% or 50%. Fuzzing sends 200–1,500 frames per second. Durations follow a log-uniform law with a median between 5 and 90 s. Attacks aim at a vehicle function, which each profile maps to its own identifier:

| Profile | Speed | Engine speed | Accelerator | Brake | Steering |
|---|---|---|---|---|---|
| A | 0x120 | 0x100 | 0x150 | 0x180 | 0x200 |
| B | 0x1A0 | 0x0C1 | 0x2B0 | 0x2B0 | 0x0D0 |
| C | 0x131 | 0x101 | 0x101 | 0x190 | 0x200 |
| D | 0x368 | 0x228 | 0x228 | 0x3D4 | 0x2E8 |
| E | 0x364 | 0x2A0 | 0x2A0 | 0x388 | 0x2C8 |
| F | 0x270 | 0x2AC | 0x2AC | 0x3F4 | 0x24C |
| G | 0x380 | 0x2A0 | 0x2A0 | 0x2B8 | 0x37C |
| H | 0x0F4 | 0x110 | 0x110 | 0x1F8 | 0x190 |

The same target identifiers therefore occur in training and test, except for the models E and H.

## Campaigns

One function builds every group of attacks, coordinated or not. The two kinds differ only in start times and in whether a common stop command ends them, so that group size, contents and targets carry no information about coordination.

- **Group size:** 2, 3, 5, 10, 20 or 50, at most half the fleet.
- **Contents within a group:** equal (40%), varied by up to 15% (30%) or different (30%).
- **Start:** simultaneous, with delays and stragglers, or staggered as a chain, a tree or waves, with a cadence of 0.2 to 60 s.

A **twin pair** (scenario `S2-twin` and its coordinated partner, split T5) shares fleet, traffic, targets and contents; only the planned start times differ.

**Campaigns are designed, not observed.** No public record of a real fleet-wide CAN attack exists to compare them with.

## Harmless irregular traffic

Diagnostic requests and replies (OBD-II style, not UDS), software roll-outs, scheduled polls, mode changes, sensor drop-outs, ECU resets and load spikes are present and are not attacks.

## How ground truth is made

| Level | Where |
|---|---|
| Frame | `labels`: `kind` is `benign`, `event` or `attack` |
| Attack on one vehicle | `attacks.csv`. One row per burst; most attacks have one burst (`burst` = 0) |
| Vehicle | `vehicles.csv` joined with `attacks.csv` |
| Campaign | `campaigns.csv`; its attacks carry the same `campaign` in `attacks.csv` |
| Session | `sessions.csv`: scenario, `has_campaign` |

Three points are easy to get wrong:

1. **`event` is not an attack.** It marks harmless extra traffic, such as a diagnostic session or an update. A detector that raises an alarm there raises a false alarm.
2. **`status` in `attacks.csv`.** `observed`: frames are in the files. `launched_unobserved`: the attack ran, but no frame was released (vehicle offline or bus overloaded). `censored`: it would have started after the end of the session. Use `observed` for detection scores.
3. **A missing campaign is information.** An attack with an empty `campaign` is independent. If `lookalike_set` is filled, it belongs to a group of independent attacks made to look like a campaign. Joining them into a campaign is an error.

The simulator writes a label when it creates a frame, so labels are exact by construction. They were then recounted by a separate program that shares no code with the generator (`tools/check_package.py` in each package): row alignment of frames and labels, counts and status per attack, membership of campaigns and look-alike sets, and agreement of each attack's mode with its frames.
