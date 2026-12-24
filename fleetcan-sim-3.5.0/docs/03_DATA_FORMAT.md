# 3. Data format, structure and data dictionary

| Path | Content | May a detector use it? |
|---|---|---|
| `frames/<split>/<session>.parquet` | CAN frames | **Yes** |
| `operator_metadata/` | Vehicle model of each vehicle, upload times | **Yes** |
| `vehicle_definitions/` | DBC file of each vehicle model, `messages.csv` | **Yes** |
| `labels/<split>/<session>.parquet` | Label of every frame | **No**, training target and scoring only |
| `ground_truth/` | Sessions, vehicles, attacks, campaigns, look-alike sets, benign events | **No** |
| `splits.csv` | Split and fleet type of each session | Yes |
| `DATA_DICTIONARY.csv` | Every column of every file: type, unit, meaning | |
| `SHA256SUMS`, `croissant.json`, `DATASHEET.md`, `CHANGELOG.md`, `CITATION.cff`, `LICENSE.txt` | Checksums, machine-readable description, documentation | |

Row *n* of a label file describes row *n* of the frame file of the same name. Vehicles follow one another inside a file; within a vehicle, rows are in the order of its own clock.

## Time

- `local_ts_ns` in the frame file is the **vehicle's own clock**. Clocks of different vehicles differ by an unknown offset and drift. A fleet-level detector must cope with that.
- `sim_time_ns` in the label file is the true time since the start of the session, the same for all vehicles.
- Time columns in `ground_truth/` that end in `_s` are true time since session start; those that end in `_local_ns` follow the vehicle's clock.

## Vehicle types, identifiers, checksums and roads

- `lightweight`: models A to H, small message sets (5 to 17 defined messages). Cheap to store; meant for fleet-size studies. **Less realistic than the other type.**
- `comprehensive_TL`: about 80 messages per car (93 defined), following the message structure of one real Toyota-like main bus. Messages marked `structure_only` in `vehicle_definitions/messages.csv` change like real ones but **carry no meaning**. In signal names, `_K` followed by a number is a constant field and `_X` followed by a number is a changing field without meaning; both also occur inside `simulated` messages. Units are part of the signal name (`speed_kmh`).

**Identifiers outside the DBC files.** Harmless events add frames with `0x7DF`, `0x7E0`, `0x7E8` (diagnosis), `0x6A0` (vehicle mode) and, during load peaks, other identifiers. They are labelled `event`. A rule that treats every unknown identifier as an attack raises false alarms here.

Checksums and counters are named in the DBC files (`..._Checksum`, `..._Counter`). Counters rise by one per frame and wrap. Checksums are computed over identifier and payload with the checksum field set to 0. They are our own simple methods, not a manufacturer's:

| Field | Method |
|---|---|
| 4 bits | Sum of all payload half-bytes and of the identifier's parts (two low half-bytes, rest above bit 8), negated, lowest 4 bits |
| 8 bits, sum | Sum of payload bytes, both identifier bytes and the length, lowest 8 bits |
| 8 bits, CRC | Polynomial 0x1D, start 0xFF, over both identifier bytes and the payload, inverted at the end |

Road networks: U1 town centre, U2 suburb, U3 mixed town, U4 ring road, U5 outskirts, U6 expressway. Events: `scheduled_poll`, `ota_rollout`, `mode_change` (whole fleet); `diag_session`, `bus_load_spike`, `sensor_dropout`, `ecu_reset` (one vehicle).

Do not mix the two types in one training set without saying so.

## Reading the data

```python
import sys; sys.path.insert(0, "tools")
from fleetcan import FleetCAN
ds = FleetCAN(".")                    # folder of one edition
s = ds.sessions("trainA")[0]          # a session
v = ds.vehicles(s)[0]                 # a vehicle in it
frames = ds.frames(s, v)              # what a detector may see
labels = ds.labels(s, v)              # same rows, same order
attacks = ds.truth("attacks")         # one row per attack burst
```

The files are plain Parquet and CSV, so the loader is optional. `croissant.json` describes the package in the Croissant 1.0 format; it has not been run through the official Croissant checker.

## Data dictionary

`DATA_DICTIONARY.csv` in every package is the machine-readable form of this table. The package checker compares it with the files.

### `splits.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | no | Session identifier (s_ and 16 hexadecimal digits). A hash; it carries no meaning |
| `split` | text |  | no | Data split: trainB, validationB, trainA, validationA, T1, T2, T3, T4 or T5. See README, section Splits |
| `fleet_type` | text |  | no | lightweight (small synthetic message sets, for fleet studies) or comprehensive_TL (about 80 messages per car, structure of one real Toyota-like main bus) |

### `frames/*/*.parquet`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `vehicle` | text |  | no | Vehicle identifier (v_ and 12 hexadecimal digits). Valid inside one session only |
| `local_ts_ns` | int64 | ns since 1970-01-01 UTC | no | Time at the end of the frame on the bus by the vehicle's OWN clock (offset and drift included). Dates are synthetic |
| `can_id` | uint16 |  | no | 11-bit CAN identifier |
| `dlc` | uint8 | bytes | no | Payload length (0 to 8) |
| `data` | binary |  | no | Payload; its length equals dlc |

### `labels/*/*.parquet`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `row` | int64 |  | yes | Row number inside the vehicle's part of the frame file. Both files have the same order |
| `vehicle` | text |  | yes | Same value as in the frame file (for checking the alignment) |
| `kind` | text |  | yes | benign (own traffic), event (harmless extra traffic, NOT an attack) or attack |
| `attack` | text |  | yes | Attack that sent or changed this frame (key of attacks.csv); empty otherwise |
| `campaign` | text |  | yes | Coordinated campaign of that attack (key of campaigns.csv); empty for independent attacks |
| `event` | text |  | yes | Harmless event that sent this frame (column event_vehicle of benign_events.csv); empty otherwise |
| `sim_time_ns` | int64 | ns since session start | yes | True simulation time shared by all vehicles of a session |

### `operator_metadata/vehicle_profiles.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | no | Session identifier |
| `vehicle` | text |  | no | Vehicle identifier |
| `profile` | text |  | no | Vehicle model known to a fleet operator (A to H or TL); names the DBC file in vehicle_definitions |

### `operator_metadata/uploads.parquet`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | no | Session identifier |
| `vehicle` | text |  | no | Vehicle identifier |
| `batch_close_local_ns` | int64 | ns since 1970-01-01 UTC | no | Vehicle clock when an upload batch was closed |
| `server_receipt_ns` | int64 | ns since 1970-01-01 UTC | no | Server clock when the batch arrived |
| `sync_status` | text |  | no | Clock quality class reported by the vehicle |

### `ground_truth/sessions.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | yes | Session identifier |
| `scenario` | text |  | yes | S0-plain and S0-sync: no attack. S1: one attack. S2-*: independent attacks. S3: coordinated, common start. S4: coordinated, staggered. S5: campaign plus look-alikes. S6: campaign with deviating members. S2-twin: independent twin of a coordinated session |
| `has_campaign` | bool |  | yes | True if the session holds a coordinated campaign |
| `vehicles` | int |  | yes | Number of vehicles in the session |
| `duration_s` | float | s | yes | Length of the observed time |
| `road_network` | text |  | yes | Synthetic road network |
| `clock_class` | text |  | yes | Clock quality of the fleet |
| `dynamic_membership` | bool |  | yes | True if vehicles may join or leave during the session |
| `start_utc_s` | float | s since 1970-01-01 UTC | yes | Synthetic start of the session; true time = start_utc_s + sim_time |
| `pair` | text |  | yes | Matched pair (T5 only); the two sessions of a pair differ only in start times |
| `pair_role` | text |  | yes | coordinated or independent (T5 only) |
| `seed` | int |  | yes | Random seed of the session in the generator |

### `ground_truth/vehicles.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | yes | Session identifier |
| `vehicle` | text |  | yes | Vehicle identifier |
| `profile` | text |  | yes | Vehicle model |
| `car` | text |  | yes | Individual car (timing errors and equipment). No car occurs in two splits |
| `clock_class` | text |  | yes | Clock quality of this vehicle |
| `drift_ppm` | float | parts per million | yes | Clock drift |
| `offset0_s` | float | s | yes | Clock offset at session start |
| `online` | JSON | s | yes | List of [start; end] intervals in which the vehicle was observed |

### `ground_truth/attacks.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | yes | Session identifier |
| `attack` | text |  | yes | Attack identifier. Empty if the attack was scheduled after the end of the session (status censored) |
| `vehicle` | text |  | yes | Attacked vehicle |
| `family` | text |  | yes | flooding, fuzzy, malfunction or replay |
| `mode` | text |  | yes | Kind of attack within its family. flooding: zero, unused, own_target or own_highest (which identifier is sent). fuzzy: id, payload or both. malfunction: inject or replace. replay: all_messages or some_messages. See README section 6. Empty if status is censored |
| `campaign` | text |  | yes | Campaign; empty for independent attacks |
| `coordinated` | bool |  | yes | True if the attack belongs to a campaign |
| `lookalike_set` | text |  | yes | Group of independent attacks made to look alike; empty otherwise |
| `variant` | text |  | yes | How an independent attack was placed: isolated, sep (far apart), ovl (overlapping), cc (common harmless cause), twin. Empty for campaign attacks |
| `burst` | int |  | yes | 0 for the first burst of an attack; 1 and above for repetitions |
| `start_s` | float | s since session start | yes | Planned start (true time) |
| `end_s` | float | s since session start | yes | Planned end (true time) |
| `duration_s` | float | s | yes | Planned duration |
| `start_local_ns` | int64 | ns since 1970-01-01 UTC | yes | Planned start by the vehicle's own clock |
| `end_local_ns` | int64 | ns since 1970-01-01 UTC | yes | Planned end by the vehicle's own clock |
| `first_frame_s` | float | s since session start | yes | First attack frame on the bus. Can lie before the released part if the vehicle was offline |
| `last_frame_s` | float | s since session start | yes | Last attack frame on the bus |
| `truncated_by_session_end` | bool |  | yes | True if the planned end lies after the session |
| `ratio_level` | float |  | yes | Planned share of attack frames in the traffic. Not meaningful for malfunction with mode replace because it adds no frames |
| `realised_ratio_median` | float |  | yes | Median share of attack frames over windows of 100 frames that hold any |
| `realised_ratio_max` | float |  | yes | Largest such share |
| `attack_windows` | int |  | yes | Number of such windows |
| `recipe` | text |  | yes | Content of this attack itself. C...: specific, occurs in one split only. G...: generic (random payloads, replay), may occur in several |
| `recipe_relation` | text |  | yes | How recipes within a group relate: same, varied or different; empty for single attacks |
| `pattern` | text |  | yes | Start pattern of the campaign: simultaneous, chain, tree or waves |
| `member_pattern` | text |  | yes | Deviation in the campaign (S6): join_late, leave_early, intermittent or rolling |
| `parameters` | JSON |  | yes | Exact parameters of the attack; keys are explained in README section 6 |
| `status` | text |  | yes | observed: frames are released. launched_unobserved: created, but none released. censored: never launched |
| `frames_generated` | int | frames | yes | Attack frames created |
| `frames_dropped_on_bus` | int | frames | yes | Of these, lost on the overloaded bus |
| `frames_removed_offline` | int | frames | yes | Of these, not released because the vehicle was offline |
| `frames_released` | int | frames | yes | Of these, in the released files |

### `ground_truth/campaigns.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | yes | Session identifier |
| `campaign` | text |  | yes | Campaign identifier |
| `scenario` | text |  | yes | Scenario of the campaign (S3 to S6) |
| `family` | text |  | yes | Attack family |
| `members` | int |  | yes | Number of attacked vehicles planned |
| `command_s` | float | s since session start | yes | Time of the attacker's command |
| `stop_command` | bool |  | yes | True if all attacks end on one common command |
| `ratio_level` | text |  | yes | Planned share of attack frames, or mixed |
| `duration_median_s` | float | s | yes | Median of the common duration law; empty if each attack has its own |
| `duration_cv` | float |  | yes | Spread of that law |
| `pattern` | text |  | yes | Start pattern |
| `member_pattern` | text |  | yes | Deviation of members (S6) |
| `recipe` | text |  | yes | Base recipe of the campaign. With recipe_relation same, every attack uses it; with varied, attacks use it or a variation of it; with different, it is usually not sent at all. Use attacks.csv for what was sent |
| `recipe_relation` | text |  | yes | same, varied or different |
| `timing` | JSON |  | yes | Parameters of the start pattern and the vehicles that deviate |

### `ground_truth/lookalike_sets.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | yes | Session identifier |
| `lookalike_set` | text |  | yes | Identifier of the group |
| `variant` | text |  | yes | sep, ovl, cc or twin (see attacks.csv) |
| `members` | int |  | yes | Number of attacks planned |
| `family` | text |  | yes | Attack family |
| `recipe_relation` | text |  | yes | same, varied or different |
| `parameters` | JSON |  | yes | Parameters shared by the group |

### `ground_truth/benign_events.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `session` | text |  | yes | Session identifier |
| `event` | text |  | yes | Event; one fleet event covers several vehicles |
| `event_vehicle` | text |  | yes | Part of the event in one vehicle (key used in the labels) |
| `scope` | text |  | yes | fleet (several vehicles at about the same time) or vehicle |
| `type` | text |  | yes | Fleet: scheduled_poll, ota_rollout, mode_change. Vehicle: diag_session, bus_load_spike, sensor_dropout, ecu_reset |
| `vehicle` | text |  | yes | Vehicle |
| `start_s` | float | s since session start | yes | Start (true time) |
| `duration_s` | float | s | yes | Duration |
| `adds_traffic` | bool |  | yes | True: extra frames, labelled event. False: frames are missing, nothing is labelled |

### `vehicle_definitions/messages.csv`

| Column | Type | Unit | Hidden from detectors | Meaning |
|---|---|---|---|---|
| `profile` | text |  | no | Vehicle model |
| `message` | text |  | no | Message name in the DBC file |
| `can_id` | text |  | no | CAN identifier (hexadecimal) |
| `period_ms` | float | ms | no | Nominal period; empty for messages without one |
| `length` | int | bytes | no | Payload length |
| `content` | text |  | no | simulated (driving signals), rule_based (body functions), structure_only (changes like a real message but means NOTHING) or constant |
