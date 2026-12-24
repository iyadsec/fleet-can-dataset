"""Generator 3.1 mobility: SUMO at its own step, per-vehicle drivers, smooth 10 ms states and a driver pedal model.

Differences from 3.0 (src/sumo_controller.py, which is unchanged and still used for 3.0 configurations):
  1. SUMO runs at `mobility_step_s` (0.1 s). In 3.0 it ran at 10 ms, so the driver imperfection was redrawn 100 times a second.
  2. Every vehicle has its own vType (`driver_population`).
  3. The whole mobility run is computed first. Speed is interpolated with a monotone cubic (PCHIP) that passes through every
     SUMO value, so acceleration is continuous. Attacks never influence mobility, and triggers only see the current state.
  4. Accelerator and brake come from `PedalModel`, whose constants are fitted on calibration vehicles (config/v31/parameters.yaml).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from .sumo_controller import SumoController, VehicleState

FITTED = ("Krauss", "IDM", "EIDM")


def driver_population(vehicle_ids: list[str], seed: int, model: dict) -> dict[str, dict]:
    """One parameter set per vehicle: median x exp(N(0, cv)), clipped at +-2.5 cv. Streams depend on (seed, vehicle) only."""
    from .config import derive_seed
    out = {}
    for v in vehicle_ids:
        rng = np.random.default_rng(derive_seed(seed, f"v31/driver/{v}"))
        cv = model.get("driver_cv", {})
        p = {}
        for k in ("accel", "decel", "tau", "sigma"):
            z = float(np.clip(rng.normal(), -2.5, 2.5))             # always drawn, so adding a parameter never shifts the others
            if k in model["params"]:
                p[k] = round(float(model["params"][k]) * math.exp(z * float(cv.get(k, 0.0))), 3)
        if "sigma" in p:
            p["sigma"] = min(p["sigma"], 1.0)
        out[v] = p
    return out


def vtype_xml(vid: str, model: dict, p: dict) -> str:
    cf = model["car_follow_model"]
    if cf not in FITTED:
        raise ValueError(f"unknown car-following model {cf}")
    extra = "".join(f' {k}="{v}"' for k, v in sorted((model.get("fixed") or {}).items()))
    vals = "".join(f' {k}="{v}"' for k, v in p.items())
    # emergencyDecel is a capability: kept at the physical 9 m/s2 so that gentle everyday braking never limits collision avoidance
    return f'<vType id="d_{vid}" vClass="passenger" length="4.5" maxSpeed="40" carFollowModel="{cf}" emergencyDecel="{model.get("emergency_decel", 9)}"{vals}{extra}/>'


def patch_routes(xml: str, vehicle_ids: list[str], seed: int, model: dict) -> tuple[str, dict]:
    """Replace the single 3.0 vehicle type by one type per vehicle."""
    from .route_generator import VTYPE
    if xml.count(VTYPE) != 1:
        raise ValueError("route file does not contain exactly one 3.0 vType")
    pop = driver_population(vehicle_ids, seed, model)
    xml = xml.replace(VTYPE, "\n    ".join(vtype_xml(v, model, pop[v]) for v in vehicle_ids))
    for v in vehicle_ids:
        old = f'<vehicle id="{v}" type="car_a"'
        if xml.count(old) != 1:
            raise ValueError(f"vehicle {v} not found once in the route file")
        xml = xml.replace(old, f'<vehicle id="{v}" type="d_{v}"')
    return xml, pop


def pchip(tk: np.ndarray, yk: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Monotone cubic interpolation (Fritsch-Carlson) and its first derivative. No overshoot between knots."""
    h, d = np.diff(tk), np.diff(yk) / np.diff(tk)
    m = np.zeros_like(yk)
    if len(yk) > 2:
        w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
        ok = d[:-1] * d[1:] > 0
        with np.errstate(divide="ignore", invalid="ignore"):
            hm = (w1 + w2) / (w1 / d[:-1] + w2 / d[1:])
        m[1:-1] = np.where(ok, hm, 0.0)
    m[0], m[-1] = d[0], d[-1]
    i = np.clip(np.searchsorted(tk, t, side="right") - 1, 0, len(h) - 1)
    s = (t - tk[i]) / h[i]
    a, b = yk[i], yk[i + 1]
    y = (1 + 2 * s) * (1 - s) ** 2 * a + s * (1 - s) ** 2 * h[i] * m[i] + s * s * (3 - 2 * s) * b + s * s * (s - 1) * h[i] * m[i + 1]
    dy = (6 * s * s - 6 * s) / h[i] * (a - b) + (3 * s * s - 4 * s + 1) * m[i] + (3 * s * s - 2 * s) * m[i + 1]
    return y, dy


def follow_heading(ang: np.ndarray, v: np.ndarray, dt: float, radius_m: float, lateral_mps2: float) -> tuple[np.ndarray, int]:
    """Generator 3.3: heading of a car that cannot turn tighter than `radius_m` nor exceed `lateral_mps2`. Returns the heading and the number of steps
    in which a limit was active. Slow or parked cars keep their heading until they move."""
    lim = np.minimum(v / radius_m, lateral_mps2 / np.maximum(v, .1)) * dt
    if np.all(np.abs(np.diff(ang)) <= lim[1:] + 1e-12):
        return ang, 0
    out, cur, n = np.empty_like(ang), ang[0], 0
    for i, (a, m) in enumerate(zip(ang.tolist(), lim.tolist())):
        d = a - cur
        if abs(d) > m:
            n += v[i] > .5
            d = math.copysign(m, d)
        cur += d
        out[i] = cur
    return out, n


def smooth(y: np.ndarray, dt: float, width_s: float) -> np.ndarray:
    """Zero-phase Hann smoothing (whole trajectories are known in advance); constant signals are unchanged."""
    n = int(round(width_s / dt)) | 1
    if n < 3:
        return y
    w = np.hanning(n + 2)[1:-1]
    w /= w.sum()
    return np.convolve(np.pad(y, n // 2, mode="edge"), w, "valid")


@dataclass
class PedalModel:
    """Accelerator and brake from speed and acceleration. States: drive, coast, brake, stationary.

    coast_decel(v): deceleration with both pedals released; brake used when the demanded deceleration exceeds brake_on(v).
    A driver does not react to every small change: the demand is the acceleration smoothed over `demand_smooth_s`."""
    p: dict
    rng: np.random.Generator

    def run(self, t: np.ndarray, v: np.ndarray, a: np.ndarray) -> dict[str, np.ndarray]:
        p, dt, n = self.p, float(t[1] - t[0]), len(t)
        kmh = v * 3.6
        dem = smooth(a, dt, p["demand_smooth_s"])
        coast = np.interp(kmh, p["coast_speed_kmh"], p["coast_decel_mps2"])
        shift = float(np.clip(self.rng.normal(0.0, p["brake_on_sd_mps2"]), -2 * p["brake_on_sd_mps2"], 2 * p["brake_on_sd_mps2"]))
        on = np.maximum(np.interp(kmh, p["brake_on_speed_kmh"], p["brake_on_decel_mps2"]) + shift, coast + 0.05)
        off = np.minimum(on, coast + p["brake_off_margin_mps2"])
        hi, lo = -dem > on, -dem < off
        brake = np.zeros(n, bool)
        state = False
        edges = np.flatnonzero(np.diff(hi.astype(np.int8)) | np.diff(lo.astype(np.int8))) + 1
        prev = 0
        for e in [*edges.tolist(), n]:                                     # hysteresis, evaluated only where an input changes
            if hi[prev]:
                state = True
            elif lo[prev]:
                state = False
            brake[prev:e] = state
            prev = e
        still = v < p["still_speed_mps"]
        d = np.diff(np.r_[0, still.astype(np.int8), 0])
        for i, j in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
            hold = self.rng.random() < p["stop_brake_p"]
            lead = float(self.rng.exponential(p["release_lead_mean_s"])) if self.rng.random() > p["hold_throughout_p"] else 0.0
            k = max(i, j - int(lead / dt))
            brake[i:j] = False
            if hold:
                brake[i:k] = True
        brake = self._dwell(brake, int(p["min_brake_s"] / dt), int(p["min_release_s"] / dt))
        gas = (dem > -coast + p["gas_margin_mps2"]) & ~still
        gas = self._dwell(gas, int(p["min_gas_s"] / dt), int(p["min_gas_gap_s"] / dt))
        gap = max(1, int(round(float(np.exp(self.rng.normal(math.log(p["transfer_median_s"]), p["transfer_sd_log"]))) / dt)))
        blocked = brake.copy()                                             # foot moves from one pedal to the other
        s = np.flatnonzero(np.diff(brake.astype(np.int8)) == 1) + 1
        e = np.flatnonzero(np.diff(brake.astype(np.int8)) == -1) + 1
        for x in s:
            blocked[max(0, x - gap):x] = True
        for x in e:
            blocked[x:x + max(1, gap // 2)] = True
        gas &= ~blocked
        pos = p["pedal_base_pct"] + p["pedal_per_accel"] * np.maximum(dem + coast, 0.0) + p["pedal_per_mps"] * v
        if p.get("load_sd_mps2"):                                          # gradient, wind, load: slow change of the force needed
            m = int(math.ceil(n * dt)) + 2                                 # first-order process sampled at 1 s
            k = math.exp(-1.0 / p["load_tau_s"])
            x = np.empty(m)
            x[0] = self.rng.normal()
            for i in range(1, m):
                x[i] = k * x[i - 1] + math.sqrt(1 - k * k) * self.rng.normal()
            pos = pos + p["pedal_per_accel"] * p["load_sd_mps2"] * np.interp(np.arange(n) * dt, np.arange(m), x)
        pos = np.where(gas, np.clip(pos, p["pedal_min_pct"], 100.0), 0.0)
        pos = np.where(gas | (smooth(pos, dt, p["pedal_smooth_s"]) > 0.4) & ~brake, smooth(pos, dt, p["pedal_smooth_s"]), 0.0)
        return {"pedal_pct": pos, "brake_active": brake.astype(np.int8),
                "brake_decel_mps2": np.where(brake, np.maximum(-a - coast * (~still), 0.0), 0.0)}

    @staticmethod
    def _dwell(x: np.ndarray, n_on: int, n_off: int) -> np.ndarray:
        """Remove gaps shorter than n_off, then pulses shorter than n_on."""
        x = x.copy()
        for val, n in ((False, n_off), (True, n_on)):
            d = np.diff(np.r_[0, (x == val).astype(np.int8), 0])
            for i, j in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
                if j - i < n and i > 0 and j < len(x):
                    x[i:j] = not val
        return x


@dataclass(frozen=True)
class DrivenState(VehicleState):
    """3.1 state: mobility plus the driver's pedals."""
    pedal_pct: float = 0.0
    brake_active: int = 0
    brake_decel_mps2: float = 0.0
    yaw_rate_dps: float = 0.0


def response(v: np.ndarray, dt: float, tau_s: float, jerk: float) -> np.ndarray:
    """Vehicle response layer (candidate M6): acceleration follows the demand with a first-order lag and a jerk limit;
    a slow position correction keeps the distance to the SUMO trajectory bounded."""
    out, a, x, xs = np.empty_like(v), 0.0, 0.0, 0.0
    cur = out[0] = v[0]
    for i in range(1, len(v)):
        xs += v[i] * dt
        x += cur * dt
        tgt = (v[i] - cur) / max(tau_s, dt) + 0.05 * (xs - x)
        a += float(np.clip(tgt - a, -jerk * dt, jerk * dt))
        cur = max(0.0, cur + a * dt)
        if v[i] == 0.0 and cur < 0.3:
            cur, a = 0.0, 0.0
        out[i] = cur
    return out


class PreferredSpeed:
    """Generator 3.2: a driver's preferred speed wanders around its own level (Ornstein-Uhlenbeck process of its logarithm, 1 s updates)."""
    every = 10

    def __init__(self, p: dict, seed: int):
        self.sd, self.k, self.seed, self.base, self.x, self.rng = p["sd_log"], math.exp(-1.0 / p["tau_s"]), seed, {}, {}, {}
        self.now = {}

    def update(self, vehicle, ids: list[str]) -> None:
        from .config import derive_seed
        for v in ids:
            if v not in self.base:
                self.base[v] = vehicle.getSpeedFactor(v)
                self.rng[v] = np.random.default_rng(derive_seed(self.seed, f"v32/speed/{v}"))
                self.x[v] = self.rng[v].normal()
            else:
                self.x[v] = self.k * self.x[v] + math.sqrt(1 - self.k ** 2) * self.rng[v].normal()
            f = self.base[v] * math.exp(self.sd * float(np.clip(self.x[v], -2.5, 2.5)))
            self.now[v] = float(np.clip(f, 0.7, 1.3))
            vehicle.setSpeedFactor(v, self.now[v])


class Slowdowns:
    """Generator 3.3: brief, smooth reductions of the preferred speed while driving, as for a bump, a parked car or a pedestrian.
    Poisson in time while moving; depth and length are drawn per event; the reduction follows sin^2, so it has no step."""
    every = 5

    def __init__(self, p: dict, seed: int):
        self.p, self.seed, self.rng, self.ev, self.last = p, seed, {}, {}, {}

    def factors(self, t: float, dt: float, moving: dict[str, bool]) -> dict[str, float]:
        """Factor for every vehicle whose reduction is under way or has just ended (then 1.0)."""
        from .config import derive_seed
        out = {}
        for v, mv in moving.items():
            r = self.rng.get(v)
            if r is None:
                r = self.rng[v] = np.random.default_rng(derive_seed(self.seed, f"v33/slow/{v}"))
            if v in self.ev:
                t0, n, d = self.ev[v]
                if t >= t0 + n:
                    del self.ev[v]
                    out[v] = 1.0
                else:
                    out[v] = 1.0 - d * math.sin(math.pi * (t - t0) / n) ** 2
            elif r.random() < dt * self.p["per_min"] / 60.0 and mv:
                n = float(np.clip(math.exp(r.normal(math.log(self.p["length_s"]), .4)), 2.0, 20.0))
                self.ev[v] = (t, n, float(np.clip(math.exp(r.normal(math.log(self.p["depth"]), .5)), .02, .6)))
        return out


class JunctionSpeed:
    """Physical check P4: speed on slow junction lanes (limit below 9 m/s) above the lane's limit."""

    def __init__(self, conn):
        self.lane, self.limit, self.worst = conn.lane, {}, 0.0

    def see(self, s) -> None:
        if s.edge_id.startswith(":"):
            if s.lane_id not in self.limit:
                self.limit[s.lane_id] = self.lane.getMaxSpeed(s.lane_id)
            if self.limit[s.lane_id] < 9.0:
                self.worst = max(self.worst, s.speed_mps - self.limit[s.lane_id])


class MobilityV31:
    """Same interface as SumoController (start / step / sim_time_ns / vehicles_remaining / close)."""

    def __init__(self, sumo_config: str, step_length_s: float, seed: int, duration_s: float, model: dict, pedal: dict,
                 pedal_seed: int, label: str = "fleet"):
        self.fine_ns, self.seed, self.duration_s = round(step_length_s * 1e9), seed, duration_s
        self.model, self.pedal, self.pedal_seed = model, pedal, pedal_seed
        self.coarse = SumoController(sumo_config, float(model["mobility_step_s"]), seed, label)
        self.index, self.tracks, self.checks, self._meta = 0, {}, {}, {}

    @property
    def version(self):
        return self.coarse.version

    @property
    def cmd(self):
        return self.coarse.cmd

    def start(self) -> None:
        from .config import derive_seed
        c = self.coarse
        c.start()
        raw: dict[str, list] = {}
        warm = round(float(self.model.get("warmup_s", 0.0)) / c.step_length_s)      # 3.2: traffic is already moving when recording starts
        n = int(math.ceil(self.duration_s / c.step_length_s)) + 3 + warm
        coll = emer = tele = 0
        drift = PreferredSpeed(self.model["speed_drift"], self.seed) if self.model.get("speed_drift") else None
        dips = Slowdowns(self.model["slowdowns"], self.seed) if self.model.get("slowdowns") else None       # 3.3; needs speed_drift
        if dips and not drift:
            raise ValueError("slowdowns need speed_drift")
        top = (self.model.get("slowdowns") or {}).get("below_limit_kmh")                # 3.4: bumps, parked cars and pedestrians belong to town roads
        limit: dict[str, float] = {}

        def town(s) -> bool:
            if s.lane_id not in limit:
                limit[s.lane_id] = c._conn.lane.getMaxSpeed(s.lane_id) * 3.6
            return limit[s.lane_id] < top
        slow = JunctionSpeed(c._conn) if warm else None                               # 3.2 only: physical check P4
        try:
            for q in range(n):
                states = c.step()
                if drift and q % drift.every == 0:
                    drift.update(c._conn.vehicle, [s.vehicle_id for s in states])
                if dips and q % dips.every == 0:
                    for v, f in dips.factors(q * c.step_length_s, dips.every * c.step_length_s, {s.vehicle_id: s.speed_mps > 4.0 and (top is None or town(s)) for s in states}).items():
                        c._conn.vehicle.setSpeedFactor(v, max(.15, drift.now[v] * f))
                for s in states:
                    if slow:
                        slow.see(s)
                    if q >= warm and not s.vehicle_id.startswith("bg_"):               # other road users are never recorded
                        raw.setdefault(s.vehicle_id, []).append(replace(s, sim_time_ns=s.sim_time_ns - warm * c.step_ns) if warm else s)
                sim = c._conn.simulation
                coll += sim.getCollidingVehiclesNumber()
                emer += sim.getEmergencyStoppingVehiclesNumber()
                tele += sim.getStartingTeleportNumber()
        finally:
            c.close()
        self.checks = {"collisions": coll, "emergency_stops": emer, "teleports": tele}
        if slow:
            self.checks["max_junction_overspeed"] = slow.worst
        dt = self.fine_ns / 1e9
        worst = 0.0
        for vid, S in raw.items():
            tk = np.array([s.sim_time_ns for s in S]) / 1e9
            vk = np.array([max(s.speed_mps, 0.0) for s in S])
            if self.model.get("response"):
                vk2 = response(vk, c.step_length_s, **self.model["response"])
                self.checks.setdefault("speed_rmse_to_sumo", []).append(float(np.sqrt(np.mean((vk2 - vk) ** 2))))
                self.checks.setdefault("max_position_error_m", []).append(float(np.abs(np.cumsum(vk2 - vk)).max() * c.step_length_s))
                vk = vk2
            k0, k1 = round(S[0].sim_time_ns / self.fine_ns), min(round(S[-1].sim_time_ns / self.fine_ns), round(self.duration_s * 1e9 / self.fine_ns))
            t = np.arange(k0, k1 + 1) * dt
            v, a = pchip(tk, vk, t)
            v = np.maximum(v, 0.0)
            at = np.searchsorted(t, tk[(tk <= t[-1] + 1e-9)] - 1e-6)
            worst = max(worst, float(np.abs(v[at] - vk[:len(at)]).max()))
            self.checks["max_accel"] = max(self.checks.get("max_accel", 0.0), float(a.max()))
            self.checks["max_decel"] = max(self.checks.get("max_decel", 0.0), float(-a.min()))
            ang = np.unwrap(np.radians([s.angle_deg for s in S]))
            ang = np.interp(t, tk, ang)
            ang = smooth(ang, dt, float(self.model.get("heading_smooth_s", 0.6)))
            if self.model.get("turning"):                                  # 3.3
                ang, k = follow_heading(ang, v, dt, **self.model["turning"])
                self.checks["heading_limited_s"] = round(self.checks.get("heading_limited_s", 0.0) + k * dt, 2)
            yaw = -np.degrees(np.gradient(ang, dt))                       # SUMO headings run clockwise
            yaw[v < 0.1] = 0.0
            self.checks["max_lateral_accel"] = max(self.checks.get("max_lateral_accel", 0.0), float(np.abs(np.radians(yaw) * v).max()))
            ped = PedalModel(self.pedal, np.random.default_rng(derive_seed(self.pedal_seed, f"v31/pedal/{vid}"))).run(t, v, a)
            self.tracks[vid] = (k0, {"v": v, "a": a, "ang": np.degrees(ang) % 360.0, "yaw": yaw, "x": np.interp(t, tk, [s.x_m for s in S]),
                                     "y": np.interp(t, tk, [s.y_m for s in S]), **ped})
            self._meta[vid] = (np.round(tk * 1e9 / self.fine_ns).astype(int), [(s.lane_id, s.edge_id, s.route_id) for s in S])
        self.checks["max_speed_error_at_sumo_steps"] = worst

    @property
    def sim_time_ns(self) -> int:
        return self.index * self.fine_ns

    def step(self) -> list[DrivenState]:
        self.index += 1
        out = []
        for vid in sorted(self.tracks):
            k0, T = self.tracks[vid]
            i = self.index - k0
            if 0 <= i < len(T["v"]):
                kn, names = self._meta[vid]
                lane, edge, route = names[max(0, int(np.searchsorted(kn, self.index, side="right")) - 1)]
                out.append(DrivenState(self.sim_time_ns, vid, float(T["v"][i]), float(T["a"][i]), float(T["x"][i]), float(T["y"][i]),
                                       float(T["ang"][i]), lane, edge, route, float(T["pedal_pct"][i]), int(T["brake_active"][i]),
                                       float(T["brake_decel_mps2"][i]), float(T["yaw"][i])))
        return out

    def vehicles_remaining(self) -> int:
        return int(any(self.index - k0 < len(T["v"]) - 1 for k0, T in self.tracks.values()))

    def close(self) -> None:
        pass
