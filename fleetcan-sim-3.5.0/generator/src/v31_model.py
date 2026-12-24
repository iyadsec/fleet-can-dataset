"""Generator 3.1 vehicle quantities and payload helpers. Used only when a profile's powertrain says model: v31."""
from __future__ import annotations

import math


def checksum(kind: str, can_id: int, data: bytes) -> int:
    """Checksum over the ID and the payload with the checksum field set to 0. SYNTHETIC algorithms, not an OEM's."""
    if kind == "sum4":
        s = sum((b >> 4) + (b & 15) for b in data) + (can_id & 15) + ((can_id >> 4) & 15) + (can_id >> 8)
        return (-s) & 15
    if kind == "sum8":
        return (sum(data) + (can_id & 0xFF) + (can_id >> 8) + len(data)) & 0xFF
    if kind == "crc8":                                   # polynomial 0x1D (SAE J1850), initial value 0xFF
        c = 0xFF
        for b in (can_id >> 8, can_id & 0xFF, *data):
            c ^= b
            for _ in range(8):
                c = ((c << 1) ^ 0x1D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
        return c ^ 0xFF
    raise ValueError(kind)


def set_bits(data: bytes, start: int, length: int, value: int) -> bytes:
    """Write a little-endian field."""
    x = int.from_bytes(data, "little")
    x = (x & ~(((1 << length) - 1) << start)) | (value << start)
    return x.to_bytes(len(data), "little")


def seal(spec, msg, data: bytes) -> bytes:
    """Recompute the checksum of a message that has one."""
    name = next((s for s, q in spec.signals.items() if q.startswith("checksum:")), None)
    if name is None:
        return data
    sig = msg.get_signal_by_name(name)
    data = set_bits(data, sig.start, sig.length, 0)
    return set_bits(data, sig.start, sig.length, checksum(spec.signals[name][9:], msg.frame_id, data))


class VehicleModel31:
    """Speed, yaw and pedals come from the mobility layer; gear and engine speed react to speed AND pedal."""

    def __init__(self, powertrain: dict, chassis: dict, seed: int = 0):
        self.p, self.c = powertrain, chassis
        self.dist, self._dist_s, self.rng = 0.0, None, None                  # 3.2: slow change of load (gradient, air conditioning, temperature)
        if powertrain["engine_speed"].get("load_sd_rpm"):
            import numpy as np
            self.rng = np.random.default_rng(seed)
            self.dist = float(self.rng.normal())
        self.g, self._shift_ns, self._eng_ns, self.engine, self.rpm, self._t = 1, -10**18, -10**18, True, None, None

    def quantities(self, s) -> dict[str, float]:
        p, e, t = self.p, self.p["engine_speed"], s.sim_time_ns
        v, pedal = max(s.speed_mps, 0.0), s.pedal_pct
        kmh = v * 3.6
        wheel = v / p["wheel_radius_m"] * 60.0 / (2 * math.pi) * p["final_drive"]
        want = e["c0"] + e["per_kmh"] * kmh + e["per_pedal"] * pedal
        if self.rng is not None:
            sec = t // 10**9
            if self._dist_s is not None and sec != self._dist_s:             # first-order process, 1 s steps, 10 s memory
                self.dist = 0.9048 * self.dist + 0.4258 * float(self.rng.normal())
            self._dist_s = sec
            want += e["load_sd_rpm"] * self.dist
        ratios = p["gear_ratios"]
        best = min(range(len(ratios)), key=lambda i: abs(wheel * ratios[i] - want)) + 1 if v > 0.5 else 1
        if self._t is None and "transmission" in p:                          # 3.3: a recording may begin at speed; start in the matching gear
            self.g = best
        if best != self.g and t - self._shift_ns >= e["min_shift_gap_s"] * 1e9:
            now, new = wheel * ratios[self.g - 1], wheel * ratios[best - 1]
            if abs(new - want) < 0.8 * abs(now - want) or v <= 0.5:          # hysteresis
                self.g, self._shift_ns = (best if v <= 0.5 else self.g + (1 if best > self.g else -1)), t
        kind = p["engine_type"]
        if kind != "conventional":
            on = not (v < 0.1 and s.brake_active) if kind == "start_stop" else \
                (pedal > p["hybrid_engine_on"]["pedal_pct"] or kmh > p["hybrid_engine_on"]["speed_kmh"])
            gap = 0.3 if kind == "start_stop" else p["hybrid_engine_on"]["min_state_s"]
            if on != self.engine and t - self._eng_ns >= gap * 1e9:
                self.engine, self._eng_ns = on, t
        mech = wheel * ratios[self.g - 1]
        slip = 4.0 * pedal * max(0.0, 1.0 - kmh / 40.0)                      # torque converter at low speed
        if p.get("transmission") == "cvt":                                   # 3.2: continuously variable; ratio limits, no steps
            mech = min(max(want, wheel * min(ratios)), wheel * max(ratios))
        target = max(p["idle_rpm"], mech + slip) if self.engine else 0.0
        dt = 0.0 if self._t is None else (t - self._t) / 1e9
        self._t = t
        self.rpm = target if self.rpm is None else self.rpm + (target - self.rpm) * min(1.0, dt / 0.25)
        rpm = self.rpm if self.rpm > (400.0 if "transmission" in p else 1.0) else 0.0      # 3.2: below cranking speed the sensor reports 0
        steer = 0.0
        if v > 0.5:
            steer = math.degrees(math.atan(self.c["wheelbase_m"] * math.radians(s.yaw_rate_dps) / v)) * self.c["steering_ratio"]
        return {"speed_kmh": kmh, "accel_mps2": s.accel_mps2, "engine_rpm": rpm, "gear": self.g, "pedal_pct": pedal,
                "brake_active": s.brake_active, "brake_decel_mps2": s.brake_decel_mps2, "yaw_rate_dps": s.yaw_rate_dps,
                "steering_angle_deg": steer}
