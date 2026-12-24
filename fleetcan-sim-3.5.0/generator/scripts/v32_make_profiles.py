"""Generator 3.2 comprehensive profiles: Toyota-like (TL) and Honda-like (HL).

Input is config/v32/skeleton_{TL,HL}.csv: one row per message of ONE real platform's main bus, holding only medians of summary statistics over 12 cars
(period, length, change rates, constant bits, counter type, share of cars that have the message). It holds no identifier, payload or recording.
Everything else is made here: new identifiers (same priority order), names, layouts, contents and constants. The number of messages follows the table and is never adjusted.
`config/v32/filler.yaml` holds the filler widths and refresh rates found by scripts of verification stage 2 so that each message keeps its change rate and constant bits.
Usage: .venv/bin/python scripts/v32_make_profiles.py   -> dbc/v32_comprehensive_{tl,hl}.dbc, config/v32/{comprehensive.yaml,message_catalogue.csv}"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import cantools
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.v32_structure import RULE_BASED                                                 # noqa: E402

Signal, Message = cantools.database.can.Signal, cantools.database.can.Message
MIN_CARS = .25                                                                            # messages of rarer equipment variants are left out
RESERVED = {0x7DF, 0x7E0, 0x7E8, 0x6A0}                                                   # diagnostics and fleet mode message
# quantity: (bits, scale, offset, signed, bits that usually move)
Q = {"speed_kmh": (16, .01, 0, 0, 12), "accel_mps2": (10, .02, 0, 1, 8), "yaw_rate_dps": (12, .05, 0, 1, 9), "lat_accel_mps2": (10, .02, 0, 1, 8), "steering_angle_deg": (16, .1, 0, 1, 11),
     "engine_rpm": (14, .5, 0, 0, 12), "gear": (4, 1, 0, 0, 2), "pedal_pct": (8, .4, 0, 0, 7), "brake_active": (1, 1, 0, 0, 1), "brake_decel_mps2": (12, .01, 0, 0, 8), "engine_torque_nm": (12, .25, 0, 0, 10),
     "throttle_pct": (8, .4, 0, 0, 7), "coolant_temp_c": (8, 1, -40, 0, 2), "oil_temp_c": (8, 1, -40, 0, 2), "ambient_temp_c": (8, 1, -40, 0, 0), "battery_v": (8, .1, 0, 0, 2), "fuel_pct": (8, .5, 0, 0, 1),
     "odometer_km": (24, .1, 0, 0, 3), "turn_signal": (2, 1, 0, 0, 2), "headlight": (1, 1, 0, 0, 0), "door_locked": (1, 1, 0, 0, 0), "wiper": (1, 1, 0, 0, 0), "fan_level": (3, 1, 0, 0, 1), "cabin_temp_c": (6, .5, 0, 0, 1),
     "belt": (1, 1, 0, 0, 0), "park_brake": (1, 1, 0, 0, 0), "door_open": (1, 1, 0, 0, 0), "interior_light": (1, 1, 0, 0, 0), "lamp_phase": (2, 1, 0, 0, 1),
     **{f"wheel_{w}_kmh": (16, .01, 0, 0, 12) for w in ("fl", "fr", "rl", "rr")}}
WHEELS = ["wheel_fl_kmh", "wheel_fr_kmh", "wheel_rl_kmh", "wheel_rr_kmh"]
# row of the skeleton -> functions. ASSUMED here from rate and behaviour; not a statement about what the real message means.
USE = {"TL": {0: ["steering_angle_deg", "yaw_rate_dps"], 1: ["speed_kmh", "accel_mps2"], 4: WHEELS, 5: ["speed_kmh"], 6: ["throttle_pct"], 7: ["engine_torque_nm"], 10: ["brake_active", "brake_decel_mps2"],
              11: ["pedal_pct", "throttle_pct"], 12: ["engine_rpm", "engine_torque_nm", "pedal_pct"], 16: ["yaw_rate_dps"], 20: ["accel_mps2", "lat_accel_mps2", "yaw_rate_dps"], 28: ["speed_kmh", "gear"],
              42: ["fan_level", "cabin_temp_c"], 52: ["door_locked", "belt", "park_brake"], 56: ["battery_v"], 57: ["turn_signal", "headlight", "wiper"], 59: ["lamp_phase"], 60: ["door_open", "interior_light"], 72: ["coolant_temp_c", "ambient_temp_c"],
              76: ["odometer_km", "fuel_pct"], 95: ["brake_active", "turn_signal", "gear"], 97: ["lamp_phase", "door_open"]},
       "HL": {1: ["engine_rpm", "engine_torque_nm"], 2: ["steering_angle_deg"], 3: ["pedal_pct", "engine_torque_nm"], 4: ["speed_kmh", "yaw_rate_dps"], 5: ["accel_mps2", "lat_accel_mps2"], 6: ["brake_active", "brake_decel_mps2"], 7: ["speed_kmh"],
              8: ["gear"], 10: ["throttle_pct"], 15: WHEELS[:3], 17: ["speed_kmh"], 18: ["throttle_pct", "gear"], 20: ["yaw_rate_dps"], 9: ["turn_signal", "lamp_phase"], 19: ["brake_active", "door_locked", "belt"], 24: ["headlight", "wiper"],
              28: ["coolant_temp_c", "battery_v"], 32: ["fuel_pct"], 33: ["fan_level", "cabin_temp_c"], 37: ["door_open", "interior_light"], 49: ["park_brake", "ambient_temp_c"]}}
ROLE = {"TL": {"vehicle_speed": (5, "speed_kmh"), "engine_rpm": (12, "engine_rpm"), "accelerator": (12, "pedal_pct"), "brake": (10, "brake_decel_mps2"), "steering": (0, "steering_angle_deg")},
        "HL": {"vehicle_speed": (7, "speed_kmh"), "engine_rpm": (1, "engine_rpm"), "accelerator": (3, "pedal_pct"), "brake": (6, "brake_decel_mps2"), "steering": (2, "steering_angle_deg")}}
RANDOM = {"TL": {18}, "HL": {13}}                                                         # every byte changes in every frame: protected content
MIXED = {"TL": {95: ["turn_signal", "gear", "brake_active"], 97: ["turn_signal", "door_open"]}, "HL": {}}          # the messages that are not strictly periodic in the recordings
# messages sent together in the recordings (verification stage2/evidence: k4_schedule_*.csv, fixed phase within a car and the same
# offset inside a group in every car; k5_order_*.csv, frames sent back to back). One group = one clock; Toyota-like messages run on independent timers
TICK = {"TL": [[28, 29], [13, 23], [5, 16]],
        "HL": [[3, 6], [4, 7], [5, 8], [9, 11, 12, 13, 14, 15, 20, 25, 30, 42, 53], [16, 17, 18], [19, 22, 23, 29, 35, 40, 51, 54, 55], [24, 26], [27, 32, 34, 52], [28, 33, 37, 38, 41, 49]]}
SLOTTED = {"HL"}                                                                          # 3.3: each group has its own slot in its cycle, and slower members travel with it (verification stage3a, c1_honda)
ON_DEMAND = {"TL"}                                                                        # 3.3: the Honda source platform has no irregular message
ECUS = {"TL": ["ENGINE", "TRANSMISSION", "BRAKE", "STEERING", "BODY", "CLIMATE", "CLUSTER", "GATEWAY", "SAFETY"], "HL": ["ENGINE", "BRAKE", "STEERING", "BODY", "CLUSTER", "GATEWAY"]}
STYLE = {"TL": dict(platform="TOYOTA_COROLLA_TSS2", counter=0, checksum="sum8", base="profile_B"), "HL": dict(platform="HONDA_CIVIC_BOSCH", counter=2, checksum="sum4", base="profile_F")}


def rows(tag: str) -> dict[int, dict]:
    return {int(r["rank"]): {k: (float(v) if v else float("nan")) for k, v in r.items()} for r in csv.DictReader(open(ROOT / f"config/v32/skeleton_{tag}.csv"))}


def build(filler: dict | None = None) -> dict:
    fp = ROOT / "config/v32/filler.yaml"
    filler = filler if filler is not None else (yaml.safe_load(fp.read_text()) if fp.exists() else {})
    light = yaml.safe_load((ROOT / "config/v31/profiles.yaml").read_text())["profiles"]
    out, cat = {}, []
    for tag, st in STYLE.items():
        R, rng, fill = rows(tag), np.random.default_rng([3232, ord(tag[0])]), filler.get(tag, {})
        free = [i for i in range(0x088, 0x7A0) if i not in RESERVED]
        ids = np.sort(rng.choice(free, len(R), replace=False))                             # priority order kept
        msgs, specs = [], []
        tick = {r: f"tick{i}" for i, g in enumerate(TICK[tag]) for r in g}
        for r, f in R.items():
            if f["cars"] < MIN_CARS:
                continue
            size, use = int(f["dlc"]), USE[tag].get(r, [])
            name = f"{tag}_M{r:03d}"
            changing = not (f["distinct"] <= 1 or f["change"] == 0) and not (f["core_vocab"] <= 1 and r not in RANDOM[tag] and not use)
            rare = f["n"] < 20 and f["distinct"] > 1
            ctr = 4 if f["ctr4"] > .95 else 2 if f["ctr2"] > .95 else 0
            csum = st["checksum"] if (ctr and tag == "HL") or (tag == "TL" and changing and f["fast_bytes"] >= 1 and r not in RANDOM[tag] and use and r != 4) else ""
            tb = ctr + {"": 0, "sum4": 4, "sum8": 8}[csum]
            room = 8 * size - (8 if tb else 0)
            sig, smap, at = [], {}, 0

            def put(label, bits, q, scale=1, off=0, signed=False):
                nonlocal at
                if at + bits > room:
                    return False
                raw = (-(2 ** (bits - 1)), 2 ** (bits - 1) - 1) if signed else (0, 2 ** bits - 1)
                conv = cantools.database.conversion.BaseConversion.factory(scale=scale, offset=off)
                sig.append(Signal(f"{name}_{label}", at, bits, "little_endian", is_signed=bool(signed), conversion=conv, minimum=raw[0] * scale + off, maximum=raw[1] * scale + off))
                smap[sig[-1].name] = q
                at += bits
                return True
            labels, active = [], tb
            if changing or rare:
                for q in use:
                    b, sc, off, sg, mv = Q[q]
                    if put(q.rsplit("_", 1)[0] if q.startswith("wheel") else q, b, q, sc, off, sg):
                        active += mv
                        labels.append("rule_based" if q in RULE_BASED or q in ("turn_signal", "headlight", "door_locked") else "simulated")
                want = round((1 - f["const_bits"]) * 8 * size) - active
                want = int(fill.get(r, {}).get("bits", max(want, 0 if use else 1)))
                want = min(want, room - at)
                vocab = max(2, round(f["core_vocab"] if f["core_vocab"] == f["core_vocab"] else f["distinct"]))
                k = 0
                fixed = {0: 0, 2: 1.5, 4: 1.875}[ctr] + {"": 0, "sum4": 2, "sum8": 4}[csum] + .4 * (active - tb)                # bits that counter, checksum and functions change anyway
                per_bit = max(1.0, f["flips"] - fixed if f["flips"] == f["flips"] else 1.0) / max(1, want)
                while want > 0:
                    b = min(want, 16)
                    kind = f"rnd:{k}" if r in RANDOM[tag] else f"code:{tag}{r}.{k}:{min(vocab, 64)}:{per_bit * b:.2f}" if vocab <= 60 or b < 6 else f"ctx:{tag}{r}.{k}:{per_bit * b:.2f}"
                    put(f"X{k}", b, kind)
                    want, k = want - b, k + 1
                if k:
                    labels.append("structure_only")
            label = min(labels, key=["simulated", "rule_based", "structure_only"].index) if labels else "constant"
            k = 0
            while at < room:                                                               # remaining bits never change
                b = min(32, room - at)
                put(f"K{k}", b, f"const:{int(rng.integers(0, 2 ** b)) if rng.random() < .5 else 0}")
                k += 1
            if csum:
                w = 4 if csum == "sum4" else 8
                sig.append(Signal(f"{name}_Checksum", 8 * size - 8, w, "little_endian", minimum=0, maximum=2 ** w - 1))
                smap[sig[-1].name] = f"checksum:{csum}"
            if ctr:
                sig.append(Signal(f"{name}_Counter", 8 * size - 8 + (4 if csum else 0), ctr, "little_endian", minimum=0, maximum=2 ** ctr - 1))
                smap[sig[-1].name] = "counter"
            ecu = ECUS[tag][int(rng.integers(len(ECUS[tag])))]
            msgs.append(Message(int(ids[list(R).index(r)]), name, size, sig, senders=[ecu]))
            per = f["period_ms"]
            g = min(GRID, key=lambda x: abs(x - per) / x)
            per = float(g) if abs(g - per) / g < .0005 else round(per, 2)                  # real schedules slip against each other: differences above 0.05% are kept
            if r in tick:
                mates = [R[q]["period_ms"] for q in R if tick.get(q) == tick[r]]
                per = float(g) * float(np.median([z / min(GRID, key=lambda y: abs(y - z) / y) for z in mates]))
                per = float(g) if abs(per - g) / g < .0005 else round(per, 3)
            m = dict(name=name, period_ms=per, offset_ms=0.0, signals=smap, fit_p=round(f["cars"], 2) if f["cars"] < .9 else 1.0)
            if rare:
                m.update(mode="sporadic", rate_per_min=round(60000 / per, 2), burst=[1, 1], burst_gap_ms=[40, 200])
            elif r in MIXED[tag]:
                m.update(mode="mixed", watch=MIXED[tag][r], min_interval_ms=50.0, change_threshold=0.0)
            if r in tick:
                m["tick"] = tick[r]
                if tag in SLOTTED:
                    m["tick_ms"] = float(min(100, *(round(R[q]["period_ms"] / 10) * 10 for q in R if tick.get(q) == tick[r])))
            if changing and not rare and r not in RANDOM[tag] and ROLE[tag]["vehicle_speed"][0] != r:
                mv, sl = (f["core_move"], f["core_still"]) if tag == "HL" and ctr else (f["move"], f["still"])         # 3.3: the core only where a counter moves anyway
                mv = f["core_rate"] if mv != mv else mv
                sl = mv if sl != sl else sl
                p = fill.get(r, {}).get("refresh", [min(1.0, mv), min(1.0, sl)])
                if min(p) < 1.0:
                    m["refresh"] = [round(float(max(x, .0005)), 4) for x in p]
            specs.append(m)
            cat.append(dict(profile=f"comprehensive_{tag}", message=name, can_id=f"0x{int(ids[list(R).index(r)]):03X}", label=label, functions=" ".join(use if changing or rare else []), period_ms=per, length=size,
                            counter_bits=ctr, checksum=csum, fitted_in_share_of_cars=m["fit_p"], meaning="assumed" if use and (changing or rare) else "none"))
        if tag in ON_DEMAND:
            rid = next(i for i in range(int(max(ids)) + 5, 0x7C0) if i not in RESERVED)         # rare on-demand message, as in the lightweight profiles
            rn = f"{tag}_ONDEMAND"
            msgs.append(Message(rid, rn, 8, [Signal(f"{rn}_Code", 0, 3, "little_endian", minimum=0, maximum=7)], senders=["BODY"]))
            lm = next(m for m in light[st["base"]]["messages"] if m.get("mode") == "sporadic")
            specs.append({**lm, "name": rn, "signals": {f"{rn}_Code": "vocab:8"}, "fit_p": 1.0})
            cat.append(dict(profile=f"comprehensive_{tag}", message=rn, can_id=f"0x{rid:03X}", label="rule_based", functions="on-demand request", period_ms="", length=8, counter_bits=0, checksum="", fitted_in_share_of_cars=1.0, meaning="assumed"))
        path = ROOT / "dbc" / f"v32_comprehensive_{tag.lower()}.dbc"
        path.write_text(cantools.database.can.Database(messages=msgs, nodes=[cantools.database.can.Node(s) for s in sorted({s for x in msgs for s in x.senders})]).as_dbc_string())
        db = cantools.database.load_file(str(path), strict=True)
        b = light[st["base"]]
        roles = {}
        for k, (r, q) in ROLE[tag].items():
            m = next(x for x in specs if x["name"] == f"{tag}_M{r:03d}")
            roles[k] = [m["name"], next(s for s, x in m["signals"].items() if x == q)]
            db.get_message_by_name(m["name"]).get_signal_by_name(roles[k][1])
        out[f"comprehensive_{tag}"] = dict(
            description=f"Comprehensive profile {tag}: follows the main-bus structure of one real platform; SYNTHETIC identifiers and contents, not a copy of that car", dbc=f"dbc/{path.name}",
            style_platform=st["platform"], nominal_bitrate=500000, powertrain=b["powertrain"], chassis=b["chassis"], bus=b["bus"], roles=roles, messages=specs,
            noise={"accel_mps2": .03, "yaw_rate_dps": .06, "lat_accel_mps2": .03, "engine_rpm": 4.0, "engine_torque_nm": .8, "steering_angle_deg": .08, "battery_v": .03, **({f"moving:{w}": .03 for w in WHEELS[:3]} if tag == "HL" else {})})
    (ROOT / "config/v32/comprehensive.yaml").write_text("# GENERATED by scripts/v32_make_profiles.py. Do not edit by hand.\n" + yaml.safe_dump({"profiles": out}, sort_keys=False, width=170))
    with open(ROOT / "config/v32/message_catalogue.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(cat[0]))
        w.writeheader(), w.writerows(cat)
    return out


GRID = [10, 12, 15, 20, 24.1, 25, 30, 31.7, 40, 48.2, 50, 60, 64.5, 80, 100, 120, 200, 250, 300, 500, 1000, 1024, 1300, 2000, 3000, 5000]

if __name__ == "__main__":
    for k, p in build().items():
        print(k, len(p["messages"]), "messages defined,", round(sum(m["fit_p"] for m in p["messages"]), 1), "per vehicle on average")
