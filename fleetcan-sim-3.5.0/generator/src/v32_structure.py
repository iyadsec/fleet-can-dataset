"""Generator 3.2: content of comprehensive profiles beyond the simulated driving signals.

Every message carries one label (config/v32/message_catalogue.csv):
  simulated       driving signals from the shared vehicle state
  rule_based      body and comfort functions: simple state machines that react to the drive (parameters assumed)
  structure_only  changing content whose meaning is unknown in public sources: right rate of change, NO meaning
  constant        never changes, apart from a counter or checksum
Quantity names in a profile:
  ctx:<seed>:<f>      smooth value 0..1 that follows a fixed mixture of driving quantities plus slow own variation (structure_only)
  code:<seed>:<n>:<f> one of n fixed bit patterns; moves to a neighbouring state at each refresh (structure_only)
  f (3.4) = bits that change per refresh on average, from the source car's table; without it every low digit was noise
  rnd:            random bits, as in protected or encrypted fields (structure_only)
  wiper, fan_level, cabin_temp_c, belt, park_brake, door_open, interior_light, lamp_phase (rule_based)
A message with `refresh: [moving, still]` takes over new values only with that probability per frame and repeats its last content otherwise."""
from __future__ import annotations

import functools
import math
import zlib

import numpy as np

RULE_BASED = {"wiper", "fan_level", "cabin_temp_c", "belt", "park_brake", "door_open", "interior_light", "lamp_phase"}
SCALE = {"speed_kmh": 110.0, "accel_mps2": 6.0, "engine_rpm": 5000.0, "pedal_pct": 80.0, "brake_decel_mps2": 5.0, "yaw_rate_dps": 40.0}
ACTIVITY = ("brake_active", "gear")
ACTIVE_SHARE = 0.25                                  # rough share of time within 1 s of a driver action; only sets the mean of the modulation


class StructureModel:
    def __init__(self, seed: int, names: set[str]):
        self.rng = np.random.default_rng(seed)
        r = self.rng
        self.ctx = {}
        for n in sorted(x for x in names if x.startswith("ctx:")):
            k = np.random.default_rng(zlib.crc32(n.rsplit(":", 1)[0].encode()))            # the mixture belongs to the profile, not to the vehicle
            w = k.normal(size=len(SCALE)) * (k.random(len(SCALE)) < .5)
            self.ctx[n] = dict(w=w, lag=float(k.uniform(.05, 2.0)), x=float(r.uniform(.3, .7)), own=float(r.normal()), level=float(r.uniform(.2, .6)))
        self.rain = r.random() < .2
        self.fan, self.temp, self.belt, self.lamp = int(r.integers(0, 6)), float(r.uniform(16, 26)), 1, 0.0
        self.park, self.door, self.light, self.wipe = 0, 0, 0, 0.0
        self._act, self._last, self._t = -10.0, None, None
        self._next_comfort = float(r.exponential(90.0))
        self.active = False

    def quantities(self, t_ns: int, q: dict) -> dict[str, float]:
        t = t_ns / 1e9
        dt = 0.0 if self._t is None else t - self._t
        self._t = t
        now = tuple(q[a] for a in ACTIVITY) + (q.get("turn_signal", 0),)
        if self._last is not None and now != self._last:
            self._act = t
        self._last = now
        self.active = t - self._act < 1.0
        base = np.array([q[k] / s for k, s in SCALE.items()])
        out = {}
        for n, c in self.ctx.items():
            c["own"] += dt * (-c["own"] / 20.0) + math.sqrt(dt / 10.0) * float(self.rng.normal())
            tgt = c["level"] + .35 * float(c["w"] @ base) + .05 * c["own"]
            c["x"] += (tgt - c["x"]) * min(1.0, dt / c["lag"])
            out[n] = min(max(c["x"], 0.0), 1.0)
        still = q["speed_kmh"] < .5
        if t >= self._next_comfort:                                                        # driver changes a comfort setting now and then
            if self.rng.random() < .5:
                self.fan = int(np.clip(self.fan + self.rng.choice([-1, 1]), 0, 7))
            else:
                self.temp = float(np.clip(self.temp + self.rng.choice([-.5, .5]), 16, 28))
            self._next_comfort = t + float(self.rng.exponential(90.0))
        self.wipe = (self.wipe + dt / 1.4) % 1.0 if self.rain else 0.0
        self.lamp = (self.lamp + dt * 1.5) % 1.0 if q.get("turn_signal") else 0.0
        if still and self.door == 0 and self.rng.random() < dt / 300.0:                    # somebody gets out, only while stationary
            self.door = self.light = 1
        elif self.door and (not still or self.rng.random() < dt / 6.0):
            self.door = self.light = 0
        out.update(wiper=int(self.wipe > .5), fan_level=self.fan, cabin_temp_c=self.temp, belt=self.belt, park_brake=self.park, door_open=self.door,
                   interior_light=self.light, lamp_phase=int(0 < self.lamp < .5) * q.get("turn_signal", 0))
        return out


def refresh_now(rng, refresh, speed_kmh: float, active: bool) -> bool:
    """Half of all refreshes of rarely changing messages cluster around driver actions, so that different messages change together."""
    p = refresh[0] if speed_kmh > 1.8 else refresh[1]
    if p < .5:
        p *= .5 + .5 * active / ACTIVE_SHARE
    return rng.random() < p


@functools.lru_cache(maxsize=65536)
def code_bits(name: str, state: int, length: int, flips: int) -> int:
    """Bit pattern of one state of a code field. Neighbouring states differ by `flips` bits; every bit is used once before any is used again."""
    r = np.random.default_rng(zlib.crc32(name.encode()))
    x, order = int(r.integers(0, 2 ** length)), []
    for _ in range(state):
        for _ in range(min(flips, length)):
            order = order or r.permutation(length).tolist()
            x ^= 1 << order.pop()
    return x


def next_code(rng, state: int | None, n: int) -> int:
    if state is None:
        return int(rng.integers(0, n))
    d = 1 if rng.random() < .5 else -1
    return state + d if 0 <= state + d < n else state - d


def next_value(rng, raw: int | None, target: int, flips: float, top: int) -> int:
    """Move towards `target` by at most 2**s digits, s chosen so that about `flips` bits change while it follows (one digit changes 2 bits on average).
    In one refresh of 20 it catches up completely, so that the upper digits move too."""
    if raw is None or rng.random() < .05:
        return target
    s = max(0, round(2 * (flips - 2)))
    gap = target - raw
    d = gap if 0 < abs(gap) <= 2 ** s else int(rng.integers(1, 2 ** s + 1)) * (1 if gap > 0 or (gap == 0 and rng.random() < .5) else -1)
    return raw + d if 0 <= raw + d <= top else raw - d


def moving_fields(rng, fields: dict[str, str]) -> set[str]:
    """Filler fields of one message that take a new value at this refresh; at least one. `fields`: signal -> quantity."""
    share = {s: float(q.split(":")[-1]) / (2.0 if q.startswith("ctx:") else 1.0) for s, q in fields.items()}
    out = {s for s, p in share.items() if rng.random() < p}
    return out or ({max(share, key=share.get)} if share else set())
