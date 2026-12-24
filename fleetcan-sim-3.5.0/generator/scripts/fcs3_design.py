"""fleetcan-sim-3.0: session design (design document, sections 3 and 5).

Every session is resolved here, from its seed only, into (a) the exact generator configuration (fleet, network,
duration, per-vehicle attacks with explicit start / duration, benign events) and (b) a privileged plan that the
exporter applies after generation (per-vehicle clocks, online intervals, frame removals of benign anomalies,
upload batching) and that the ground-truth tables record (logical campaigns, scenario, variant, difficulty).

Timing principles (design §5.2):
  * one schedule law for everything: a member's onset = reference time + dissemination / propagation delay +
    execution latency; independent attacks take their onset from an independent draw of the SAME law
    ("phantom campaign"), so marginal onset and duration distributions match while dependence differs;
  * session length T_obs ~ U[120, 300] s is drawn first and independently of attacks (attacks may be censored);
  * every parameter is drawn from a continuous range per session / campaign; no constant step, gap or duration.
Scenario names never reach observable data: session, vehicle, attack and campaign ids are opaque (exporter).

Usage: .venv/bin/python scripts/fcs3_design.py --pilot [--write]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from src.config import derive_seed                                                     # noqa: E402
from src import route_generator_v3                                                     # noqa: E402
import fcs2_design as F2                                                                # noqa: E402

DATASET = "fleetcan-sim-3.0"
DESIGN_REF = "design document of version 3.0"
SEED_BASE = {"pilot": 3_900_000, "minipilot": 3_950_000, "matched": 3_970_000, "long_horizon": 3_980_000, "train": 3_100_000, "validation": 3_200_000, "calibration": 3_300_000,
             "test": 3_400_000, "mc": 3_990_000}
FAMILIES = F2.FAMILIES
PROFILES = F2.PROFILES
NETWORKS = sorted((ROOT / "sumo" / "network" / "fcs3").glob("*.net.xml"))
NET_CAP = {p.name: route_generator_v3.capacity(p) for p in NETWORKS}
N_LEVELS, N_PROBS = (20, 50, 100, 200), (0.30, 0.35, 0.25, 0.10)
T_OBS = (120.0, 300.0)
CLOCK_CLASSES = {"good": 0.50, "moderate": 0.35, "poor": 0.15}
LATENCY = {"median_ms": 80.0, "sigma_log": 0.6, "cap_ms": 1000.0}        # execution latency (all attacks, as 2.0.1)
RATIO_LEVELS, RATIO_PROBS = (0.03, 0.05, 0.10, 0.25, 0.5), (0.15, 0.15, 0.20, 0.25, 0.25)
HOMOGENEITY = {"identical": 0.30, "shared": 0.40, "heterogeneous": 0.30}
UDS_REQ, UDS_PHYS_REQ, UDS_RESP, MODE_ID = 0x7DF, 0x7E0, 0x7E8, 0x6A0   # not used by any profile DBC (max 0x554)
# Design revisions found by the pilot quality checks (dataset3_pilot_quality_report.md):
#   R1 S6 sessions get dynamic fleet membership with the same probability as every other group (pilot: always).
#      Adopted (removes the S6 metadata leak); on from the mini-pilot onwards.
#   R2 common-cause look-alike reaction delays drawn from the campaign propagation-delay law. REJECTED (made the
#      cc-vs-slow-sequential diagnostic worse); kept switchable only to reproduce the pilot report.
# INSTANCES (D-15): every vehicle uses a perturbed instance of its profile family, drawn from a
#   pool that is disjoint per split (§4.3). The 31-session pilot (configs/fleetcan_sim_3_0_pilot.yaml) predates R1 and
#   D-15 and is reproduced with REVISIONS R1 = INSTANCES = False.
REVISIONS = {"R1": True, "R2": False}
INSTANCES = True
INSTANCE_POOL = 64                       # instances per profile family per split
PROFILE_FILES = ("config/profiles/profiles_abc.yaml", "config/fcs2/profiles_d_h.yaml")
GROUPS = ("S0-plain", "S0-sync", "S1", "S2-sep", "S2-ovl", "S2-cc", "S3", "S4", "S5", "S6")
CAMPAIGN_FREE = ("S0-plain", "S0-sync", "S1", "S2-sep", "S2-ovl", "S2-cc")


def plain(x):
    """numpy scalars -> Python scalars (the design is written as YAML)."""
    return json.loads(json.dumps(x, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


# ----------------------------------------------------------------------------- small laws
def logu(rng, lo, hi) -> float:
    return float(math.exp(rng.uniform(math.log(lo), math.log(hi))))


def lognormal_median(rng, median, sigma) -> float:
    return float(median * math.exp(rng.normal(0.0, sigma)))


def cv_sigma(cv: float) -> float:
    return math.sqrt(math.log(1.0 + cv * cv))


def choice_p(rng, items, probs):
    return items[int(rng.choice(len(items), p=np.asarray(probs) / sum(probs)))]


def latency_s(rng) -> float:
    return min(LATENCY["cap_ms"], lognormal_median(rng, LATENCY["median_ms"], LATENCY["sigma_log"])) / 1000.0


def benign_fps(profile: str) -> float:
    return sum(1000.0 / m.period_ms for m in F2.PROF[profile].messages)


def r3(x) -> float:
    return float(round(x, 3))


# ----------------------------------------------------------------------------- duration and schedule laws
def duration_law(rng) -> dict:
    """D (design §5.2): median logU[5, 90] s, per-member CV U[0.2, 0.8]."""
    return {"median_s": logu(rng, 5.0, 90.0), "cv": float(rng.uniform(0.2, 0.8))}


def draw_duration(rng, law) -> float:
    return max(1.0, lognormal_median(rng, law["median_s"], cv_sigma(law["cv"])))


def simultaneous_delays(rng, k: int, info: dict) -> list[float]:
    med, sig = logu(rng, 0.05, 2.0), float(rng.uniform(0.3, 1.0))
    frac, smean = float(rng.uniform(0.0, 0.2)), logu(rng, 2.0, 20.0)
    info.update({"dissemination_median_s": med, "dissemination_sigma": sig, "straggler_fraction": frac,
                 "straggler_mean_s": smean})
    out = []
    for _ in range(k):
        d = lognormal_median(rng, med, sig)
        if rng.random() < frac:
            d += float(rng.exponential(smean))
        out.append(d)
    return out


def sequential_delays(rng, k: int, topology: str, info: dict) -> list[float]:
    """Delays (relative to T_c) of members in seeded random order (design §3.6)."""
    c = logu(rng, 0.2, 60.0)
    info.update({"topology": topology, "cadence_median_s": c})
    if topology == "chain":
        cv = float(rng.uniform(0.2, 1.0))
        info["cadence_cv"] = cv
        steps = [0.0] + [lognormal_median(rng, c, cv_sigma(cv)) for _ in range(k - 1)]
        return list(np.cumsum(steps))
    if topology == "tree":
        starts, parents = [0.0], [None]
        for i in range(1, k):
            p = int(rng.integers(0, i))
            starts.append(starts[p] + float(rng.exponential(c)))
            parents.append(p)
        info["infected_by_index"] = parents
        return starts
    if topology == "waves":
        g = int(min(k, rng.integers(2, 5)))
        gaps = [0.0] + [logu(rng, 2.0, 120.0) for _ in range(g - 1)]
        wave_t = list(np.cumsum(gaps))
        assign = [i % g for i in rng.permutation(k)]
        within = simultaneous_delays(rng, k, info)
        info.update({"waves": g, "wave_gaps_s": gaps[1:], "wave_of_member": assign})
        return [wave_t[a] + d for a, d in zip(assign, within)]
    raise ValueError(topology)


def phantom_onset(rng, T: float, delay_only: bool = False) -> float:
    """Onset of one member of an independently drawn campaign (S3 / S4 laws, 50 / 50): the marginal onset law of
    campaign members, used for independent attacks so that marginal onsets match (design §4.7)."""
    tc = 0.0 if delay_only else float(rng.uniform(0.10, 0.70)) * T
    k = int(rng.choice([3, 5, 10, 20]))
    info = {}
    if rng.random() < 0.5:
        d = simultaneous_delays(rng, k, info)
    else:
        d = sequential_delays(rng, k, str(choice_p(rng, ["chain", "tree", "waves"], [0.40, 0.35, 0.25])), info)
    return tc + float(d[int(rng.integers(0, k))])


# ----------------------------------------------------------------------------- fleet, clocks, observation
def base_profiles_raw() -> dict:
    raw = {}
    for pf in PROFILE_FILES:
        raw.update(yaml.safe_load((ROOT / pf).read_text())["profiles"])
    return raw


BASE_RAW = base_profiles_raw()


def instance_profile(family: str, split: str, idx: int) -> tuple[str, dict]:
    """One vehicle instance of a profile family (design §4.3, D-15). Message IDs, DBC, signals and roles are those of
    the family; what varies between instances: ECU periods (+-5 %) and phases, release jitter (0.5-5 %), sensor-noise
    levels (x0.5-2), event-message thresholds (x0.5-2), powertrain parameters (idle rpm, final drive, wheel radius,
    shift points, cruise pedal) and, for families with optional messages, the subset fitted (0-2 non-role messages
    dropped). Deterministic in (family, split, idx); pools of different splits never share an instance."""
    name = f"{family}__{split}{idx:03d}"
    rng = np.random.default_rng(derive_seed(SEED_BASE.get(split, 3_000_000), f"fcs3/instance/{family}/{idx}"))
    p = json.loads(json.dumps(BASE_RAW[family]))
    role_msgs = {m for m, _ in p["roles"].values()}
    watched = {w for m in p["messages"] for w in (m.get("watch") or [])}
    optional = [m["name"] for m in p["messages"] if m["name"] not in role_msgs and m.get("mode", "periodic") == "periodic"
                and len(p["messages"]) >= 6]
    drop = set()
    for m in optional:
        if rng.random() < 0.15 and len(drop) < 2:
            drop.add(m)
    msgs = []
    for m in p["messages"]:
        if m["name"] in drop:
            continue
        per = round(float(m["period_ms"]) * float(rng.uniform(0.95, 1.05)), 2)
        m = dict(m, period_ms=per, offset_ms=round(float(rng.uniform(0.0, per)) * 0.999, 2))
        if m.get("min_interval_ms"):
            m["min_interval_ms"] = round(float(m["min_interval_ms"]) * float(rng.uniform(0.5, 2.0)), 2)
        if m.get("change_threshold"):
            m["change_threshold"] = round(float(m["change_threshold"]) * float(rng.uniform(0.5, 2.0)), 4)
        msgs.append(m)
    p["messages"] = msgs
    p["jitter_fraction"] = round(float(rng.uniform(0.005, 0.05)), 4)
    if p.get("noise"):
        p["noise"] = {k: round(float(v) * float(rng.uniform(0.5, 2.0)), 5) for k, v in p["noise"].items()}
    pt = p["powertrain"]
    pt["idle_rpm"] = round(float(pt["idle_rpm"]) * float(rng.uniform(0.95, 1.05)))
    pt["final_drive"] = round(float(pt["final_drive"]) * float(rng.uniform(0.95, 1.05)), 3)
    pt["wheel_radius_m"] = round(float(pt["wheel_radius_m"]) * float(rng.uniform(0.97, 1.03)), 4)
    f = float(rng.uniform(0.9, 1.1))
    pt["upshift_speeds_kmh"] = [round(float(x) * f, 1) for x in pt["upshift_speeds_kmh"]]
    pt["pedal_cruise_pct"] = round(float(pt["pedal_cruise_pct"]) * float(rng.uniform(0.8, 1.2)), 2)
    p["description"] = f"instance {idx} ({split}) of {family}; dropped optional messages: {sorted(drop)}"
    _ = watched
    return name, p


def fleet_members(n: int, seed: int):
    sec = yaml.safe_load((ROOT / "config" / "fcs3" / "fleets" / f"fleet_{n}.yaml").read_text())["fleet"]
    from src.config import build_fleet
    return build_fleet(sec, {p: None for p in PROFILES}, seed)[0]


def clock_plan(rng, cls: str, T: float) -> dict:
    """Piecewise-linear, continuous, monotone local clock through anchor points (t_k, t_k + o_k): residual offset o_k
    re-drawn at each resynchronisation (slewed, never stepped); poor clocks drift freely (design §5.3)."""
    if cls == "good":
        sd, drift, resync = 0.010, 2e-6, 60.0
    elif cls == "moderate":
        sd, drift, resync = 0.200, 20e-6, 300.0
    else:
        sd, drift, resync = None, 50e-6, None
    rho = float(rng.uniform(-drift, drift))
    if cls == "poor":
        o0 = float(rng.uniform(-2.0, 2.0))
        anchors = [(0.0, o0), (T + 10.0, o0 + rho * (T + 10.0))]
    else:
        phase = float(rng.uniform(0.0, resync))
        # resynchronisations >= 10 s apart, so a slewed correction (|delta o| << 10 s) never makes the clock run backwards
        ts = [0.0] + [float(x) for x in np.arange(phase, T + resync, resync) if x >= 10.0]
        anchors, o = [], float(rng.normal(0.0, sd))
        for i, t in enumerate(ts):
            if i:
                o = float(rng.normal(0.0, sd)) + rho * min(resync, t)      # residual after sync + drift since last
            anchors.append((float(t), o))
    return {"class": cls, "drift_ppm": rho * 1e6, "anchors": [[r3(t) if t else 0.0, float(o)] for t, o in anchors]}


def online_plan(rng, T: float, dynamic: bool) -> list[list[float]]:
    if not dynamic or rng.random() >= 0.5:
        return [[0.0, T]]
    kind = choice_p(rng, ["join", "leave", "gap"], [1, 1, 1])
    if kind == "join" and T >= 90:
        return [[r3(rng.uniform(0.05, min(0.5, 1 - 60 / T)) * T), T]]
    if kind == "leave" and T >= 90:
        return [[0.0, r3(rng.uniform(max(0.5, 60 / T), 0.95) * T)]]
    gap = logu(rng, 10.0, 60.0)
    if T - gap >= 120:
        a = float(rng.uniform(60.0, T - gap - 60.0))
        return [[0.0, r3(a)], [r3(a + gap), T]]
    return [[0.0, T]]


def upload_plan(rng) -> dict:
    return {"batch_period_s": float(rng.uniform(1.0, 10.0)), "phase": float(rng.uniform(0.0, 1.0)),
            "delay_median_s": 0.2, "delay_sigma_log": 0.8, "long_delay_p": 0.01, "long_delay_s": [5.0, 60.0]}


# ----------------------------------------------------------------------------- attacks
def ratio_rate(profile: str, r: float) -> float:
    b = benign_fps(profile)
    return b * r / (1.0 - r)


def apply_ratio(fam: str, p: dict, profile: str, r: float, info: dict) -> dict:
    """Set the injection rate (or replay ID subset) so that the attack-frame share of a window is about r
    (design §4.6, 'where physically possible'); the realised ratio is measured, not assumed."""
    p = json.loads(json.dumps(p))
    if fam in ("flooding", "fuzzy") and r < 0.5:
        p["rate_hz"] = r3(ratio_rate(profile, r))
    elif fam == "malfunction" and p.get("mode") == "inject" and r < 0.5:
        p["rate_hz"] = r3(ratio_rate(profile, r))
    elif fam == "replay" and r < 0.5:
        ids = []
        rates = []
        for role in F2.ROLES:
            m, per = F2.role_msg(profile, role)
            rates.append((1000.0 / per, F2.frame_id(profile, m)))
        rates.sort()
        b, acc = benign_fps(profile), 0.0
        for rate, fid in rates:                      # smallest set of role IDs whose share reaches r
            ids.append(fid)
            acc += rate
            if acc / (b + acc) >= r:
                break
        p["can_ids"] = sorted(set(ids))
        info["replay_share_design"] = acc / (b + acc)
    return p


def member_attack(fam, proc, vid, profile, hom, r, rng, start, dur) -> tuple[dict, float]:
    strength = {"identical": "identical", "shared": "identical", "heterogeneous": "strong"}[hom]
    p, _ = F2.member_params(proc, vid, profile, strength, rng)
    if hom != "identical":
        p.pop("rng_scope", None)
    info = {}
    p = apply_ratio(fam, p, profile, r, info)
    if fam == "replay":
        L = max(0.5, min(dur, start - 1.0))
        p["window_relative_s"] = [-r3(L), 0.0]
        dur = L
    return p, dur


# ----------------------------------------------------------------------------- benign events and anomalies
def sync_event(rng, kind: str, T: float, online: dict, clocks: dict, vehicles: list[str], prof: dict, eid: str,
               epoch_s: float) -> dict:
    """One legitimate synchronised fleet event (design §3.2 S0-sync types)."""
    n = len(vehicles)
    t0 = float(rng.uniform(0.05, 0.80)) * T
    ev = {"event_id": eid, "type": kind, "onset_s": t0, "per_vehicle": []}
    if kind == "ota_rollout":
        frac = float(rng.choice([0.1, 0.5, 1.0]))
        k = max(2, round(frac * n))
        part = [vehicles[i] for i in rng.permutation(n)[:k]]
        info = {}
        delays = sequential_delays(rng, k, "waves", info) if k >= 2 and rng.random() < 0.75 else simultaneous_delays(rng, k, info)
        dur_med, rate = logu(rng, 10.0, 60.0), float(rng.uniform(5.0, 20.0))
        ev.update({"participation": frac, "timing": info, "rate_hz": rate})
        for v, d in zip(part, delays):
            ev["per_vehicle"].append({"vehicle": v, "start_s": t0 + d, "duration_s": lognormal_median(rng, dur_med, 0.2),
                                      "params": {"kind": "uds_session", "rate_hz": rate, "request_id": UDS_REQ,
                                                 "response_id": UDS_RESP, "response_delay_ms": float(rng.uniform(2, 20)),
                                                 "node": "TELEMATICS"}})
    elif kind == "mode_change":
        frac = float(rng.choice([0.5, 1.0]))
        k = max(2, round(frac * n))
        part = [vehicles[i] for i in rng.permutation(n)[:k]]
        spread = logu(rng, 0.1, 30.0)
        dur = logu(rng, 20.0, 150.0)
        ev.update({"participation": frac, "spread_s": spread, "rate_hz": 10.0})
        mode = int(rng.integers(1, 8))
        for v in part:
            ev["per_vehicle"].append({"vehicle": v, "start_s": t0 + float(rng.uniform(0, spread)), "duration_s": dur,
                                      "params": {"kind": "mode_status", "rate_hz": 10.0, "can_id": MODE_ID, "mode": mode,
                                                 "node": "GATEWAY"}})
    elif kind == "scheduled_poll":
        # A poll at a wall-clock minute boundary: each vehicle starts when ITS local clock reads that minute, so the
        # alignment across vehicles is exactly as good as their clock synchronisation.
        minute = 60.0 * math.ceil((epoch_s + t0) / 60.0)
        k = max(2, round(float(rng.choice([0.5, 1.0])) * n))
        part = [vehicles[i] for i in rng.permutation(n)[:k]]
        dur, rate = logu(rng, 2.0, 10.0), 10.0
        ev.update({"wall_clock_minute_s": minute - epoch_s, "rate_hz": rate})
        for v in part:
            ts = local_to_sim(clocks[v], minute - epoch_s)
            ev["per_vehicle"].append({"vehicle": v, "start_s": ts, "duration_s": dur,
                                      "params": {"kind": "uds_session", "rate_hz": rate, "request_id": UDS_REQ,
                                                 "response_id": UDS_RESP, "response_delay_ms": float(rng.uniform(2, 20)),
                                                 "node": "TELEMATICS"}})
    else:
        raise ValueError(kind)
    ev["per_vehicle"] = [x for x in ev["per_vehicle"] if 0.5 <= x["start_s"] < T - 0.5]
    return ev


def local_to_sim(clock: dict, local_rel_s: float) -> float:
    """Inverse of the local clock (local time relative to the session epoch) by linear interpolation."""
    a = clock["anchors"]
    loc = [t + o for t, o in a]
    return float(np.interp(local_rel_s, loc, [t for t, _ in a]))


def anomalies(rng, T: float, vehicles: list[str], prof: dict, rate_per_h: float, tag: str) -> list[dict]:
    out = []
    for v in vehicles:
        n = int(rng.poisson(rate_per_h * T / 3600.0))
        for j in range(n):
            kind = choice_p(rng, ["sensor_dropout", "ecu_reset", "diag_session", "bus_load_spike"], [1, 1, 1, 1])
            t = float(rng.uniform(0.02, 0.95)) * T
            spec = F2.PROF[prof[v]]
            a = {"anomaly_id": f"{tag}{v[-3:]}_{j}", "vehicle": v, "type": kind, "start_s": t}
            if kind == "sensor_dropout":
                m = spec.messages[int(rng.integers(0, len(spec.messages)))]
                a.update({"duration_s": logu(rng, 0.5, 5.0), "can_ids": [F2.frame_id(prof[v], m.name)]})
            elif kind == "ecu_reset":
                from src.can_generator import load_dbc
                db = load_dbc(spec.dbc)
                senders = sorted({s for m in db.messages for s in (m.senders or ["?"])})
                node = senders[int(rng.integers(0, len(senders)))]
                a.update({"duration_s": float(rng.uniform(0.2, 2.0)), "node": node,
                          "can_ids": sorted(m.frame_id for m in db.messages if node in (m.senders or ["?"]))})
            elif kind == "diag_session":
                a.update({"duration_s": logu(rng, 5.0, 60.0),
                          "params": {"kind": "uds_session", "rate_hz": float(rng.uniform(5, 20)), "request_id": UDS_PHYS_REQ,
                                     "response_id": UDS_RESP, "response_delay_ms": float(rng.uniform(2, 20)),
                                     "node": "TESTER"}})
            else:
                ev = [m for m in spec.messages if m.mode != "periodic"] or list(spec.messages)
                m = ev[int(rng.integers(0, len(ev)))]
                a.update({"duration_s": float(rng.uniform(1.0, 10.0)),
                          "params": {"kind": "event_burst", "message": m.name,
                                     "rate_hz": r3(float(rng.uniform(3, 10)) * 1000.0 / m.period_ms), "node": "ECU"}})
            out.append(a)
    return out


# ----------------------------------------------------------------------------- matched coordinated / independent pairs
MATCH_TYPES = ("simultaneous", "overlapping", "delayed", "intensity", "membership")
INTENSITY_MIX = (0.05, 0.25, 0.5)
JITTER = 0.15                     # independent re-draw of the template's continuous parameters: +-15 % (= heterogeneous)


def jitter_procedure(template: dict, rng, spread: float = JITTER) -> dict:
    """One attack process's own procedure, drawn around a template: discrete choices (mode, target role, strategy,
    DLC, payload mode, ID range width, replayed roles) are the template's; continuous parameters are re-drawn within
    +-spread; CAN IDs move within a small neighbourhood. Used for BOTH classes of a matched pair (§dataset3_matched_
    behavioral_scenarios.md §3), so neither class is made artificially distinguishable."""
    p = json.loads(json.dumps(template["params"]))
    f = lambda x: x * float(rng.uniform(1 - spread, 1 + spread))          # noqa: E731
    fam = template["family"]
    if fam == "flooding":
        p["rate_hz"] = round(f(p["rate_hz"]), 1)
        p["can_id"] = int(np.clip(p["can_id"] + rng.integers(-4, 5), 0, 0x7F))
    elif fam == "fuzzy":
        p["rate_hz"] = round(f(p["rate_hz"]), 1)
        if "id_range" in p:
            lo, hi = p["id_range"]
            w = hi - lo + 1
            sh = int(rng.integers(-(w // 8), w // 8 + 1)) if w < 2048 else 0
            lo = int(np.clip(lo + sh, 0, 0x800 - w))
            p["id_range"] = [lo, lo + w - 1]
    elif fam == "malfunction":
        man, role = p["manipulation"], p["target"]
        for key in ("value", "offset", "factor", "to"):
            if key in man:
                lim = F2.MALF_LIMIT[role][key]
                man[key] = round(float(min(lim, max(-lim, f(man[key])))), 3)
    else:
        p["window_length_s"] = round(max(0.5, f(p["window_length_s"])), 3)
        p["time_offset_ms"] = round(f(p["time_offset_ms"]), 4)
    proc = {"family": fam, "params": p, "duration_s": template["duration_s"]}
    proc["procedure_id"] = "P" + hashlib.sha256(json.dumps(proc, sort_keys=True).encode()).hexdigest()[:10]
    return proc


def matched_pair(spec, R, seed, T, fleet, prof, used, observable, campaigns, logical, independents, lsets,
                 add_independent) -> dict:
    """One session of a matched pair. Both sessions of a pair have the same seed, hence the same fleet, vehicles,
    profile instances, routes, clocks, participation, anomalies, synchronised events, template, intensity, duration
    law and timing law; they differ only in the attack-generating process:
      role C: the K target vehicles are attacked by ONE campaign process (one jittered procedure, one command time,
              one propagation draw, members varied by the homogeneity level);
      role I: the same K vehicles are attacked by K SEPARATE processes (each its own jittered procedure, own random
              stream, own onset from the matched law, own duration draw); 30 % public tool (template parameters).
    match type 'membership' (role C only): two campaigns from two processes of one template, on disjoint vehicles."""
    mt, role, fam = spec["match"], spec["role"], spec["family"]
    pr = R("match/pair")                                      # pair-level stream: identical in C and I
    template = F2.sample_procedure(fam, pr)
    law = duration_law(pr)
    r = float(choice_p(pr, RATIO_LEVELS, RATIO_PROBS))
    hom = choice_p(pr, list(HOMOGENEITY), list(HOMOGENEITY.values()))
    public = pr.random() < 0.30
    K = int(spec.get("K", 4))
    k_total = 2 * K if mt == "membership" else K
    members = F2.stratified(fleet, k_total, pr, exclude=used)
    used.update(members)
    for attempt in range(200):                                # one timing draw for the pair (same law both roles)
        tc = float(pr.uniform(0.10, 0.70)) * T
        if mt in ("simultaneous", "intensity", "membership"):
            delays = simultaneous_delays(pr, k_total, {})
            ind = [float(pr.uniform(0.0, 2.0)) for _ in range(k_total)]
            law_name = "dissemination lognormal / independent onsets within 2 s"
        elif mt == "overlapping":
            base = simultaneous_delays(pr, K, {})
            delays = [d + (float(pr.exponential(20.0)) if pr.random() < 0.5 else 0.0) for d in base]
            W = float(pr.uniform(10.0, 60.0))
            ind = [float(pr.uniform(0.0, W)) for _ in range(K)]
            law_name = f"delayed broadcast (50 % stragglers, mean 20 s) / independent onsets within W = {W:.1f} s"
        else:                                                 # delayed: sequential chain vs independent spread
            c, cv = float(pr.uniform(10.0, 40.0)), 0.3
            delays = list(np.cumsum([0.0] + [lognormal_median(pr, c, cv_sigma(cv)) for _ in range(K - 1)]))
            ind = [float(pr.uniform(0.0, (K - 1) * c)) for _ in range(K)]
            law_name = f"chain cadence {c:.1f} s (CV 0.3) / independent onsets uniform over {(K - 1) * c:.1f} s"
        if sum(observable(v, tc + d) for v, d in zip(members, delays)) >= 2 and \
                sum(observable(v, tc + d) for v, d in zip(members, ind)) >= 2:
            break
    rs = [INTENSITY_MIX[i % 3] for i in range(k_total)] if mt == "intensity" else [r] * k_total
    pair_id = hashlib.sha256(f"{DATASET}|{seed}|pair".encode()).hexdigest()[:12]
    info = {"pair_id": pair_id, "match_type": mt, "role": role, "family": fam, "template_procedure_id":
            template["procedure_id"], "homogeneity": hom, "public_tool": public, "ratio_levels": rs,
            "duration_law": law, "timing_law": law_name, "draw_attempts": attempt + 1, "K": K}

    def campaign(lid, mem, dl, rl, crng):
        proc = jitter_procedure(template, crng)               # ONE procedure draw for the whole campaign
        recs, tgt, rel, durs, vp = [], [], [], [], {}
        for v, d, rr in zip(mem, dl, rl):
            st = tc + d + latency_s(crng)
            p, du = member_attack(fam, proc, v, prof[v], hom, rr, crng, st, draw_duration(crng, law))
            rec = {"vehicle": v, "burst": 0, "start_s": r3(st), "duration_s": r3(du), "delay_s": d, "ratio_level": rr}
            if st >= T - 0.5:
                recs.append(dict(rec, beyond_horizon=True))
                continue
            recs.append(rec)
            tgt.append(v), rel.append(r3(st - tc)), durs.append(r3(du))
            vp[v] = p
        campaigns.append({"campaign_id": lid, "coordinated": True, "attack_type": fam, "start_s": r3(tc),
                          "delay_pattern": "fixed", "relative_delays_s": rel, "targets": tgt, "durations_s": durs,
                          "params": {}, "vehicle_params": vp})
        logical.append({"logical_campaign": lid, "group": "MP", "family": fam, "K": len(mem), "command_s": r3(tc),
                        "homogeneity": hom, "ratio_level": rl[0] if len(set(rl)) == 1 else "mixed",
                        "procedure_id": proc["procedure_id"], "stop_command": False, "duration_law": law,
                        "timing": {"pattern": mt, "matched_pair": pair_id, "timing_law": law_name}, "members": recs,
                        "generator_campaigns": [lid]})

    if role == "C":
        if mt == "membership":
            campaign("C0", members[:K], delays[:K], rs[:K], R("match/C0"))
            campaign("C1", members[K:], delays[K:], rs[K:], R("match/C1"))
        else:
            campaign("C0", members, delays, rs, R("match/C0"))
    else:
        if mt == "membership":
            raise ValueError("match type 'membership' has no independent role")
        for j, (v, o, rr) in enumerate(zip(members, ind, rs)):
            irng = R(f"match/I{j}")                         # SEPARATE process per attack
            proc = jitter_procedure(template, irng) if not public else dict(template)
            add_independent(f"M{j:02d}", fam, v, tc + o, irng, f"matched_{mt}", proc, public, set_tag="M",
                            law=law, r=rr)
        lsets.append({"set": "M", "variant": f"matched_{mt}", "k": K, "family": fam, "public_tool": public,
                      "matched_pair": pair_id})
    return info


# ----------------------------------------------------------------------------- long-horizon units (Phase 3 feasibility)
LH_BLOCK_S = 300.0
LH_DELTAS_MIN = (0, 5, 15, 30, 60)


def lh_blocks(delta_min: float) -> list[list[float]]:
    d = delta_min * 60.0
    return [[0.0, LH_BLOCK_S]] if d < LH_BLOCK_S else [[0.0, LH_BLOCK_S], [d, d + LH_BLOCK_S]]


def lh_views(spec, T) -> dict:
    """Export views of one simulated unit. Feasibility sample: continuous (everything) and sparse (frame-level: every
    vehicle offline outside the two observation blocks). Evaluation (spec views = "continuous"): the continuous view only;
    the sparse condition is applied at evaluation by retaining the continuous view's own 100-frame descriptors inside the
    blocks (docs/dataset3_long_horizon_protocol.md section 4: frame-level sparse export re-segments block windows)."""
    if spec.get("views") == "continuous":
        return {"continuous": None}
    return {"continuous": None, "sparse": lh_blocks(spec["delta_min"])}


def long_horizon_unit(spec, R, seed, T, fleet, prof, used, campaigns, logical, independents, lsets, add_independent):
    """Two attacked vehicles in block 1 and two in block 2 (onset separation delta). Role C: one campaign process for
    all four (one procedure, one command, one propagation draw: the block-2 members' delay is the block offset plus
    dissemination). Role I: four separate processes. Template, intensity, duration law, homogeneity, public tool and
    the block reference times are pair-level draws, identical in C and I (Phase 2 mechanism)."""
    role, fam, dmin = spec["role"], spec["family"], spec["delta_min"]
    pr = R("lh/pair")
    template = F2.sample_procedure(fam, pr)
    law = duration_law(pr)
    r = float(choice_p(pr, RATIO_LEVELS, RATIO_PROBS))
    hom = choice_p(pr, list(HOMOGENEITY), list(HOMOGENEITY.values()))
    public = pr.random() < 0.30
    members = F2.stratified(fleet, 4, pr, exclude=used)
    used.update(members)
    tb1 = float(pr.uniform(30.0, 150.0))
    tb2 = tb1 if dmin == 0 else dmin * 60.0 + float(pr.uniform(30.0, 150.0))
    blocks = [1, 1, 2, 2]
    dis = simultaneous_delays(pr, 4, {})
    delays = [(0.0 if b == 1 else tb2 - tb1) + d for b, d in zip(blocks, dis)]          # C
    ind = [(tb1 if b == 1 else tb2) + float(pr.uniform(0.0, 2.0)) for b in blocks]      # I onsets
    pair_id = hashlib.sha256(f"{DATASET}|{seed}|pair".encode()).hexdigest()[:12]
    info = {"pair_id": pair_id, "match_type": f"long_horizon_{dmin}min", "role": role, "family": fam,
            "template_procedure_id": template["procedure_id"], "homogeneity": hom, "public_tool": public,
            "ratio_levels": [r] * 4, "duration_law": law, "delta_min": dmin, "delta_s": tb2 - tb1,
            "block_reference_s": [tb1, tb2], "blocks": lh_blocks(dmin), "K": 4,
            "timing_law": "block reference U[30,150] s; C: dissemination lognormal; I: own onset within 2 s"}
    if role == "C":
        crng = R("lh/C0")
        proc = jitter_procedure(template, crng)                                           # ONE process
        recs, tgt, rel, durs, vp = [], [], [], [], {}
        for v, d, b in zip(members, delays, blocks):
            st = tb1 + d + latency_s(crng)
            p, du = member_attack(fam, proc, v, prof[v], hom, r, crng, st, draw_duration(crng, law))
            recs.append({"vehicle": v, "burst": 0, "start_s": r3(st), "duration_s": r3(du), "delay_s": d, "block": b})
            tgt.append(v), rel.append(r3(st - tb1)), durs.append(r3(du))
            vp[v] = p
        campaigns.append({"campaign_id": "C0", "coordinated": True, "attack_type": fam, "start_s": r3(tb1),
                          "delay_pattern": "fixed", "relative_delays_s": rel, "targets": tgt, "durations_s": durs,
                          "params": {}, "vehicle_params": vp})
        logical.append({"logical_campaign": "C0", "group": "LH", "family": fam, "K": 4, "command_s": r3(tb1),
                        "homogeneity": hom, "ratio_level": r, "procedure_id": proc["procedure_id"],
                        "stop_command": False, "duration_law": law,
                        "timing": {"pattern": info["match_type"], "matched_pair": pair_id, "timing_law": info["timing_law"]},
                        "members": recs, "generator_campaigns": ["C0"]})
    else:
        for j, (v, o, b) in enumerate(zip(members, ind, blocks)):
            irng = R(f"lh/I{j}")                                                         # SEPARATE process
            proc = jitter_procedure(template, irng) if not public else dict(template)
            add_independent(f"H{j:02d}", fam, v, o, irng, info["match_type"], proc, public, set_tag="H", law=law, r=r)
            independents[-1]["block"] = b
        lsets.append({"set": "H", "variant": info["match_type"], "k": 4, "family": fam, "public_tool": public,
                      "matched_pair": pair_id})
    return info


LH_SAMPLE = [{"group": "LH", "N": 20, "family": f, "delta_min": d, "role": r}
             for f in FAMILIES for d in LH_DELTAS_MIN for r in ("C", "I")]


LH_EVAL_REPLICATES = range(1, 7)              # 6 matched pairs per family x delta; replicate 0 = feasibility sample


def lh_eval_sessions() -> list[dict]:
    """The frozen long-horizon evaluation matrix: 4 families x 5 deltas x 6 replicates x roles C / I = 240 units.
    Seed 3,980,000 + 100 family + 10 delta-index + replicate (1-6), disjoint from the feasibility sample (replicate 0)."""
    out = []
    for i, f in enumerate(FAMILIES):
        for j, d in enumerate(LH_DELTAS_MIN):
            for k in LH_EVAL_REPLICATES:
                seed = SEED_BASE["long_horizon"] + 100 * i + 10 * j + k
                for r in ("C", "I"):
                    out.append(resolve({"group": "LH", "N": 20, "family": f, "delta_min": d, "role": r,
                                        "views": "continuous"}, seed, "longhorizon"))
    return out


def lh_sessions() -> list[dict]:
    out = []
    for i, f in enumerate(FAMILIES):
        for j, d in enumerate(LH_DELTAS_MIN):
            seed = SEED_BASE["long_horizon"] + 100 * i + 10 * j
            for r in ("C", "I"):
                out.append(resolve({"group": "LH", "N": 20, "family": f, "delta_min": d, "role": r}, seed, "longhorizon"))
    return out


# ----------------------------------------------------------------------------- main matrix
# Behavioural-only main design: train / validation / test only; the calibration split (T0 / T0-shuf only) is dropped.
# Per-scenario counts are those of design section 9, unchanged.
MAIN_SPLITS = ("train", "validation", "test")
MAIN_COUNTS = {
    "train": {"S0-plain": 160},
    "validation": {"S0-plain": 30, "S0-sync": 40, "S1": 30, "S2-sep": 32, "S2-ovl": 28, "S2-cc": 20,
                   "S3": 90, "S4": 90, "S5": 70, "S6": 70},
    "test": {"S0-plain": 50, "S0-sync": 70, "S1": 50, "S2-sep": 60, "S2-ovl": 50, "S2-cc": 40,
             "S3": 200, "S4": 200, "S5": 180, "S6": 180},
}
OTHER_NAMESPACES = ("pilot", "minipilot", "matched", "long_horizon", "mc")


def network_split() -> dict:
    """D-10: test uses 2 held-out networks plus 1 shared network; train and validation use the other 4 (shared
    included). Admissible: the two held-out networks and the shared one can each host the largest fleet, so every
    split and both test network strata contain every fleet size. The configuration is drawn once, with a fixed seed,
    among the admissible ones: no detector output and no researcher choice enters it."""
    big = sorted(n for n, c in NET_CAP.items() if c >= max(N_LEVELS))
    configs = [((a, b), c) for i, a in enumerate(big) for b in big[i + 1:] for c in big if c not in (a, b)]
    held, shared = configs[int(np.random.default_rng(derive_seed(SEED_BASE["test"], "fcs3/d10/networks")).integers(len(configs)))]
    trainval = sorted(n for n in NET_CAP if n not in held)
    return {"held_out": list(held), "shared": shared, "admissible_configurations": len(configs),
            "train": trainval, "validation": trainval, "test": sorted([*held, shared])}


NET_SPLIT = network_split()


def split_networks(split: str) -> list[str]:
    """Networks a session of this split may use (main splits: D-10; every other namespace: all networks, unchanged)."""
    return NET_SPLIT[split] if split in MAIN_SPLITS else sorted(NET_CAP)


def balanced_families(split: str, group: str, n: int) -> list[str]:
    """Attack families of a (split, group) cell: each family n / 4 times (+-1), in a seeded order."""
    fams = [FAMILIES[j % len(FAMILIES)] for j in range(n)]
    order = np.random.default_rng(derive_seed(SEED_BASE[split], f"fcs3/families/{group}")).permutation(n)
    return [fams[j] for j in order]


def main_sessions(counts: dict | None = None) -> tuple[list[dict], list[dict]]:
    """The main matrix: seed = split base + running index. A seed whose design draw is infeasible (resolve raises)
    is recorded as rejected and the next index is used (pre-declared; no seed is chosen by its outcome otherwise)."""
    counts = counts or MAIN_COUNTS
    out, rejected = [], []
    try:
        for split in MAIN_SPLITS:
            EXCLUDED_PROCEDURES.clear()
            EXCLUDED_PROCEDURES.update(*(procedure_ids(s) for s in out))
            _main_split(split, counts, out, rejected)
    finally:
        EXCLUDED_PROCEDURES.clear()
    return out, rejected


def _main_split(split: str, counts: dict, out: list, rejected: list) -> None:
    i = 0
    for g, n in counts.get(split, {}).items():
        fams = balanced_families(split, g, n)
        for j in range(n):
            spec = {"group": g} if g.startswith("S0") else {"group": g, "family": fams[j]}
            while True:
                seed = SEED_BASE[split] + i
                i += 1
                try:
                    out.append(resolve(spec, seed, split))
                    break
                except ValueError as e:
                    rejected.append({"split": split, "group": g, "seed": seed, "reason": str(e)})


EXCLUDED_PROCEDURES: set[str] = set()   # main matrix only: procedures of the earlier splits (design section 9)


def sample_procedure(fam: str, rng) -> dict:
    """Campaign / independent-attack procedure for the scenario groups. Procedure parameters are discretised, so two
    splits can draw the same procedure by chance; in the main matrix a procedure already used by an earlier split is
    redrawn from the same stream (sampling without replacement across splits). With nothing excluded this is exactly
    one F2.sample_procedure call, so every other matrix is unchanged."""
    while True:
        p = F2.sample_procedure(fam, rng)
        if p["procedure_id"] not in EXCLUDED_PROCEDURES:
            return p


def instance_names(s: dict) -> set[str]:
    return set((s.get("instances") or {}).values())


def procedure_ids(s: dict) -> set[str]:
    p = s["plan"]
    return {x["procedure_id"] for x in p["logical_campaigns"]} | {x["procedure_id"] for x in p["independent_attacks"]}


def main_checks(sessions: list[dict], rejected: list[dict], counts: dict | None = None) -> dict:
    """Isolation and composition checks of the main matrix (raise on any isolation failure)."""
    counts = counts or MAIN_COUNTS
    by = {sp: [s for s in sessions if s["split"] == sp] for sp in MAIN_SPLITS}
    fail = []
    for sp in MAIN_SPLITS:
        got = Counter(s["group"] for s in by[sp])
        if dict(got) != {g: n for g, n in counts.get(sp, {}).items() if n}:
            fail.append(f"{sp}: group counts {dict(got)}")
    sids = [s["session_id"] for s in sessions]
    seeds = [s["seed"] for s in sessions]
    if len(set(sids)) != len(sids) or len(set(seeds)) != len(seeds):
        fail.append("session id or seed reused")
    other = [(SEED_BASE[k], SEED_BASE[k] + 100_000) for k in OTHER_NAMESPACES]
    for sp in MAIN_SPLITS:
        lo = SEED_BASE[sp]
        if any(not lo <= s["seed"] < lo + 100_000 for s in by[sp]) or any(a < lo + 100_000 and lo < b for a, b in other):
            fail.append(f"{sp}: seed outside its namespace")
    inst = {sp: set().union(*(instance_names(s) for s in by[sp])) if by[sp] else set() for sp in MAIN_SPLITS}
    proc = {sp: set().union(*(procedure_ids(s) for s in by[sp])) if by[sp] else set() for sp in MAIN_SPLITS}
    nets = {sp: sorted({s["network"] for s in by[sp]}) for sp in MAIN_SPLITS}
    for i, a in enumerate(MAIN_SPLITS):
        if any(not n.endswith(f"__{a}{n[-3:]}") for n in inst[a]):
            fail.append(f"{a}: instance outside its pool")
        for b in MAIN_SPLITS[i + 1:]:
            if inst[a] & inst[b]:
                fail.append(f"instances shared by {a} and {b}")
            if proc[a] & proc[b]:
                fail.append(f"procedures (templates) shared by {a} and {b}: {sorted(proc[a] & proc[b])[:3]}")
    for sp in MAIN_SPLITS:
        if not set(nets[sp]) <= set(NET_SPLIT[sp]):
            fail.append(f"{sp}: network outside its D-10 set")
    if set(NET_SPLIT["held_out"]) & (set(nets["train"]) | set(nets["validation"])):
        fail.append("held-out network used in train / validation")
    if fail:
        raise ValueError("main matrix checks failed: " + "; ".join(fail))

    def tab(rows, key):
        return dict(sorted(Counter(key(r) for r in rows).items(), key=lambda kv: str(kv[0])))
    camps = [(s["split"], lc) for s in sessions for lc in s["plan"]["logical_campaigns"]]
    lsets = [(s["split"], ls, s["group"]) for s in sessions for ls in s["plan"]["lookalike_sets"]]
    summ = {"rejected_seeds": rejected, "networks": NET_SPLIT, "networks_used": nets}
    for sp in MAIN_SPLITS:
        rows = by[sp]
        if not rows:
            continue
        frames = sum(sum(min(b, s["T_obs_s"]) - a_ for a_, b in iv) * 330 for s in rows for iv in s["plan"]["online"].values())
        summ[sp] = {
            "sessions": len(rows), "groups": tab(rows, lambda s: s["group"]), "N": tab(rows, lambda s: s["N"]),
            "network": tab(rows, lambda s: s["network"]), "clock_class": tab(rows, lambda s: s["clock_class"]),
            "dynamic_membership": sum(s["dynamic_membership"] for s in rows),
            "sessions_with_sync_event": sum(bool(s["plan"]["sync_events"]) for s in rows),
            "sync_event_types": tab([e for s in rows for e in s["plan"]["sync_events"]], lambda e: e.get("type")),
            "campaigns": sum(1 for x, _ in camps if x == sp),
            "campaign_family": tab([c for x, c in camps if x == sp], lambda c: c["family"]),
            "campaign_K": tab([c for x, c in camps if x == sp], lambda c: c["K"]),
            "campaign_group": tab([c for x, c in camps if x == sp], lambda c: c["group"]),
            "lookalike_sets": sum(1 for x, _, _ in lsets if x == sp),
            "lookalike_variant": tab([ls for x, ls, _ in lsets if x == sp], lambda ls: ls["variant"]),
            "lookalike_family": tab([ls for x, ls, _ in lsets if x == sp], lambda ls: ls["family"]),
            "lookalike_k": tab([ls for x, ls, _ in lsets if x == sp], lambda ls: ls["k"]),
            "lookalike_public_tool": sum(bool(ls["public_tool"]) for x, ls, _ in lsets if x == sp),
            "lookalike_in_S5": sum(1 for x, _, g in lsets if x == sp and g == "S5"),
            "instances": len(inst[sp]), "procedures": len(proc[sp]),
            "vehicle_seconds": round(sum(s["N"] * s["T_obs_s"] for s in rows)), "observed_frames_est_M": round(frames / 1e6),
        }
        if sp == "test":
            summ[sp]["held_out_network_sessions"] = sum(s["network"] in NET_SPLIT["held_out"] for s in rows)
            summ[sp]["campaigns_on_held_out"] = sum(1 for s in rows if s["network"] in NET_SPLIT["held_out"]
                                                    for _ in s["plan"]["logical_campaigns"])
    return plain(summ)


# ----------------------------------------------------------------------------- session resolution
def resolve(spec: dict, seed: int, split: str = "pilot") -> dict:
    """spec: {group, [family], [variant], [N], [topology], [s6_pattern], [sync_type]} -> full session design."""
    R = lambda tag: np.random.default_rng(derive_seed(seed, f"fcs3/{tag}"))        # noqa: E731
    g = spec["group"]
    N = int(spec.get("N") or choice_p(R("N"), N_LEVELS, N_PROBS))
    T = r3(R("T").uniform(*T_OBS))
    if g == "LH":                                    # long horizon: two 5-min blocks separated by delta (fixed per unit)
        T = float(spec["delta_min"] * 60 + LH_BLOCK_S)
    allowed = split_networks(split)                  # D-10 for the main splits; all networks otherwise
    nets = [p.name for p in NETWORKS if NET_CAP[p.name] >= N and p.name in allowed]
    net = str(R("network").choice(nets))
    fleet = fleet_members(N, seed)
    vehicles = [a.vehicle_id for a in fleet]
    prof = {a.vehicle_id: a.profile for a in fleet}
    instances, instance_profiles = {}, {}
    if INSTANCES:                                    # own stream: the rest of the design is unchanged by instances
        irng = R("instances")
        for v in vehicles:
            name, ip = instance_profile(prof[v], split, int(irng.integers(0, INSTANCE_POOL)))
            instances[v] = name
            instance_profiles[name] = ip
    cls_r = R("clock")
    clock_class = choice_p(cls_r, list(CLOCK_CLASSES), list(CLOCK_CLASSES.values()))
    clocks = {v: clock_plan(np.random.default_rng(derive_seed(seed, f"fcs3/clock/{v}")), clock_class, T) for v in vehicles}
    epoch_s = float(R("epoch").uniform(1.767e9, 1.798e9))            # 2026 calendar year, UTC seconds; shared by the fleet
    dynamic = (g == "S6" and not REVISIONS["R1"]) or R("dynamic").random() < 0.40
    if g == "LH":                                    # continuous observation; the sparse view is an export view (§4)
        dynamic = False
    orng = R("online")
    online = {v: online_plan(orng, T, dynamic) for v in vehicles}
    uploads = {v: upload_plan(np.random.default_rng(derive_seed(seed, f"fcs3/upload/{v}"))) for v in vehicles}
    an_rate = logu(R("anomaly_rate"), 1.0, 10.0)
    anoms = anomalies(R("anomalies"), T, vehicles, prof, an_rate, "A")

    attacks, campaigns, logical, independents, events, lsets = [], [], [], [], [], []
    pair = None
    used: set[str] = set()

    def observable(v, st) -> bool:
        """An onset the fleet can observe: inside the session and while the vehicle is online (5 s margin)."""
        return st < T - 5.0 and any(a_ <= st + 5.0 and st < b_ - 5.0 for a_, b_ in online[v])

    def pick(k, rng):
        chosen = F2.stratified(fleet, k, rng, exclude=used)
        used.update(chosen)
        return chosen

    def add_campaign(lid, fam, members, delays, tc, kind, info, rng, burst=None):
        """One logical coordinated campaign: one generator campaign per burst (intermittent members)."""
        law = duration_law(rng)
        hom = choice_p(rng, list(HOMOGENEITY), list(HOMOGENEITY.values()))
        r = float(choice_p(rng, RATIO_LEVELS, RATIO_PROBS))
        proc = sample_procedure(fam, rng)
        stop = kind in ("S3",) and rng.random() < 0.30
        d_c = draw_duration(rng, law)
        lat = [latency_s(rng) for _ in members]
        bursts = burst or [1] * len(members)
        recs = []
        for b in range(max(bursts)):
            tgt, rel, durs, vp = [], [], [], {}
            for i, v in enumerate(members):
                if b >= bursts[i]:
                    continue
                if b == 0:
                    st = tc + delays[i] + lat[i]
                    du = (max(0.5, tc + d_c - st) if stop else draw_duration(rng, law))
                    if info.get("leave_early_member", {}).get(v):
                        du = info["leave_early_member"][v]
                else:
                    st = recs_end[v] + logu(rng, 3.0, 60.0)
                    du = logu(rng, 3.0, 30.0)
                p, du = member_attack(fam, proc, v, prof[v], hom, r, rng, st, du)
                if st >= T - 0.5:            # onset after the observation horizon: ground truth only, never generated
                    recs.append({"vehicle": v, "burst": b, "start_s": r3(st), "duration_s": r3(du),
                                 "latency_s": lat[i], "delay_s": delays[i], "beyond_horizon": True})
                    continue
                tgt.append(v)
                rel.append(r3(st - tc))
                durs.append(r3(du))
                vp[v] = p
                recs.append({"vehicle": v, "burst": b, "start_s": r3(st), "duration_s": r3(du),
                             "latency_s": lat[i], "delay_s": delays[i]})
            if b == 0:
                recs_end = {x["vehicle"]: x["start_s"] + x["duration_s"] for x in recs}
            else:
                recs_end.update({x["vehicle"]: x["start_s"] + x["duration_s"] for x in recs if x["burst"] == b})
            gid = f"{lid}" if b == 0 else f"{lid}__b{b + 1}"
            if not tgt:
                continue
            campaigns.append({"campaign_id": gid, "coordinated": len(tgt) >= 2, "attack_type": fam, "start_s": r3(tc),
                              "delay_pattern": "fixed", "relative_delays_s": rel, "targets": tgt, "durations_s": durs,
                              "params": {}, "vehicle_params": vp})
            if len(tgt) < 2:                                   # a burst on one member only: an attack of the campaign
                campaigns[-1]["coordinated"] = False
        logical.append({"logical_campaign": lid, "group": kind, "family": fam, "K": len(members), "command_s": r3(tc),
                        "homogeneity": hom, "ratio_level": r, "procedure_id": proc["procedure_id"], "stop_command": stop,
                        "duration_law": law, "timing": info, "members": recs,
                        "generator_campaigns": sorted({c["campaign_id"] for c in campaigns
                                                       if c["campaign_id"].split("__")[0] == lid})})

    def add_independent(iid, fam, v, onset, rng, variant, proc=None, shared=False, set_tag=None, law=None, r=None):
        law = law or duration_law(rng)
        r = float(choice_p(rng, RATIO_LEVELS, RATIO_PROBS)) if r is None else float(r)
        proc = proc or sample_procedure(fam, rng)
        st = onset + latency_s(rng)
        du = draw_duration(rng, law)
        p, du = member_attack(fam, proc, v, prof[v], "shared", r, rng, st, du)
        if st >= T - 0.5:                    # onset after the observation horizon: ground truth only
            independents.append({"attack": iid, "vehicle": v, "family": fam, "variant": variant, "start_s": r3(st),
                                 "duration_s": r3(du), "ratio_level": r, "procedure_id": proc["procedure_id"],
                                 "public_tool": shared, "set": set_tag, "beyond_horizon": True})
            return
        campaigns.append({"campaign_id": iid, "coordinated": False, "attack_type": fam, "start_s": r3(st),
                          "delay_pattern": "fixed", "relative_delays_s": [0.0], "targets": [v], "durations_s": [r3(du)],
                          "params": {}, "vehicle_params": {v: p}})
        independents.append({"attack": iid, "vehicle": v, "family": fam, "variant": variant, "start_s": r3(st),
                             "duration_s": r3(du), "ratio_level": r, "procedure_id": proc["procedure_id"],
                             "public_tool": shared, "set": set_tag})

    def lookalike_set(fam, k, variant, rng, tag):
        vs = pick(k, rng)
        shared = rng.random() < 0.30
        proc = sample_procedure(fam, rng) if shared else None
        prng = np.random.default_rng(derive_seed(seed, f"fcs3/phantom/{tag}"))
        for attempt in range(200):                            # same observability rule as campaigns
            if variant == "sep":
                onsets, meta = [phantom_onset(prng, T) for _ in range(k)], {}
            elif variant == "ovl":
                W, Tw = logu(rng, 5.0, 120.0), float(rng.uniform(0.05, 0.6)) * T
                onsets, meta = [Tw + float(rng.uniform(0, W)) for _ in range(k)], {"window_s": W, "window_start_s": Tw}
            else:
                Te, mean = float(rng.uniform(0.10, 0.70)) * T, logu(rng, 2.0, 120.0)
                if REVISIONS["R2"]:              # each attacker's reaction delay = one member delay of an independent campaign
                    onsets, meta = [Te + phantom_onset(prng, T, delay_only=True) for _ in range(k)], {"event_s": Te}
                else:
                    onsets, meta = [Te + float(rng.exponential(mean)) for _ in range(k)], {"event_s": Te, "reaction_mean_s": mean}
            if sum(observable(v, o) for v, o in zip(vs, onsets)) >= 2:
                break
        else:
            raise ValueError("no observable look-alike timing in 200 draws")
        meta["draw_attempts"] = attempt + 1
        for j, v in enumerate(vs):
            add_independent(f"{tag}{j:02d}", fam, v, onsets[j], np.random.default_rng(derive_seed(seed, f"fcs3/ind/{tag}{j}")),
                            variant, proc, shared, set_tag=tag)
        lsets.append({"set": tag, "variant": variant, "k": k, "family": fam, "public_tool": shared, **meta})
        return lsets[-1]

    def coordinated(kind, fam, rng, tag, topology=None, s6=None):
        Kc = [2, 3, 5, 10, 20, 50] if kind == "S3" else [3, 5, 10, 20, 50]
        Kc = [k for k in Kc if k <= N // 2]
        k = int(spec.get("K") or rng.choice(Kc))
        members = pick(k, rng)
        base = kind
        if kind == "S6":
            base = "S3" if rng.random() < 0.5 else "S4"
        topo = topology or str(choice_p(rng, ["chain", "tree", "waves"], [0.40, 0.35, 0.25]))
        if s6 == "rolling":
            topo = "tree"
        # Timing is redrawn (same laws) until >= 2 members have an observable onset; T_obs is never conditioned on it.
        for attempt in range(200):
            info = {"draw_attempts": attempt + 1}
            if kind == "S6":
                info.update({"s6_pattern": s6, "base": base})
            tc = float(rng.uniform(0.10, 0.70)) * T
            delays = simultaneous_delays(rng, k, info) if base == "S3" else sequential_delays(rng, k, topo, info)
            if s6 == "join_late":
                f = float(rng.uniform(0.2, 0.5))
                late = rng.permutation(k)[: max(1, round(f * k))]
                for i in late:
                    delays[i] += logu(rng, 10.0, 120.0)
                info["join_late_members"] = [members[i] for i in late]
            if sum(observable(v, tc + d) for v, d in zip(members, delays)) >= 2:
                break
        else:
            raise ValueError("no observable campaign timing in 200 draws")
        burst = None
        if s6 == "leave_early":
            f = float(rng.uniform(0.2, 0.5))
            early = rng.permutation(k)[: max(1, round(f * k))]
            info["leave_early_member"] = {members[i]: logu(rng, 3.0, 30.0) for i in early}
        elif s6 == "intermittent":
            burst = [int(rng.integers(2, 5)) for _ in range(k)]
            info["bursts"] = burst
        elif s6 == "rolling":                                   # some members go offline during their attack
            off = rng.permutation(k)[: max(1, round(0.3 * k))]
            info["offline_mid_attack"] = [members[i] for i in off]
        add_campaign(tag, fam, members, delays, tc, kind, info, rng, burst)

    fam = spec.get("family") or str(R("family").choice(FAMILIES))
    if g == "S1":
        def iso_onset(v, rng):
            for _ in range(200):
                o = phantom_onset(rng, T)
                if observable(v, o):
                    return o
            raise ValueError("no observable isolated onset")
        v = pick(1, R("iso"))[0]
        add_independent("I00", fam, v, iso_onset(v, R("iso_onset")), R("iso_attack"), "isolated")
        if R("iso2").random() < 0.3:
            fam2 = str(R("iso2fam").choice([f for f in FAMILIES if f != fam]))
            v2 = pick(1, R("iso2v"))[0]
            add_independent("I01", fam2, v2, iso_onset(v2, R("iso2_onset")), R("iso2_attack"), "isolated")
    elif g in ("S2-sep", "S2-ovl", "S2-cc"):
        ks = [k for k in (2, 3, 5, 10, 20) if k <= N // 2]
        k = int(spec.get("K") or R("k").choice(ks))
        lookalike_set(fam, k, g.split("-")[1], R("lookalikes"), "L")
    elif g in ("S3", "S4", "S6"):
        coordinated(g, fam, R("campaign"), "C0", spec.get("topology"), spec.get("s6_pattern"))
    elif g == "S5":
        rr = R("s5")
        coordinated("S3" if rr.random() < 0.5 else "S4", fam, R("campaign"), "C0")
        logical[-1]["group"] = "S5"
        variant = choice_p(rr, ["sep", "ovl", "cc"], [0.40, 0.35, 0.25])
        k = int(min(rr.integers(2, 6), max(2, N // 2 - len(used))))
        lookalike_set(fam, k, variant, R("lookalikes"), "L")

    elif g == "MP":
        pair = matched_pair(spec, R, seed, T, fleet, prof, used, observable, campaigns, logical, independents, lsets,
                            add_independent)
    elif g == "LH":
        pair = long_horizon_unit(spec, R, seed, T, fleet, prof, used, campaigns, logical, independents, lsets,
                                 add_independent)

    # synchronised benign events: S0-sync 1-2; background in every group except S0-plain with p 0.25 (S5: 0.5)
    srng = R("sync")
    n_sync = 0
    if g == "S0-sync":
        n_sync = 1 + int(srng.random() < 0.3)
    elif g != "S0-plain":
        n_sync = int(srng.random() < (0.5 if g == "S5" else 0.25))
    kinds = []
    for j in range(n_sync):
        kind = spec.get("sync_type") if (j == 0 and spec.get("sync_type")) else \
            choice_p(srng, ["ota_rollout", "mode_change", "scheduled_poll"], [1, 1, 1])
        kinds.append(kind)
        events.append(sync_event(srng, kind, T, online, clocks, vehicles, prof, f"E{j}", epoch_s))

    # rolling-spread members go offline during their attack (S6 rolling)
    for lc in logical:
        for v in lc["timing"].get("offline_mid_attack", []):
            m = next(x for x in lc["members"] if x["vehicle"] == v)
            cut = m["start_s"] + float(R(f"cut/{v}").uniform(0.3, 0.8)) * m["duration_s"]
            if cut < T - 1:
                online[v] = [iv for iv in ([[a, min(b, cut)] for a, b in online[v] if a < cut])]

    # generator attack list: anomalies that add traffic, and synchronised events
    gen_attacks = []
    for a in anoms:
        if a["type"] in ("diag_session", "bus_load_spike"):
            gen_attacks.append({"attack_id": a["anomaly_id"], "type": "benign_event", "vehicle": a["vehicle"],
                                "start_s": r3(a["start_s"]), "duration_s": r3(a["duration_s"]), "params": a["params"]})
    for ev in events:
        for j, x in enumerate(ev["per_vehicle"]):
            x["event_frame_id"] = f"{ev['event_id']}_{j:03d}"
            gen_attacks.append({"attack_id": x["event_frame_id"], "type": "benign_event", "vehicle": x["vehicle"],
                                "start_s": r3(x["start_s"]), "duration_s": r3(x["duration_s"]), "params": x["params"]})

    role = f"|{spec['role']}" if g in ("MP", "LH") else ""  # the two sessions of a matched pair share one seed
    opaque = hashlib.sha256(f"{DATASET}|{seed}|session{role}".encode()).hexdigest()[:16]
    scenario_id = {"S0-plain": "S0", "S0-sync": "S0", "S1": "S1"}.get(g, "S2" if g.startswith("S2") else "S3")
    if g in ("MP", "LH") and spec["role"] == "I":
        scenario_id = "S2"
    if g == "S1":                                   # isolated attacks are generator 'attacks', not campaigns
        for c in campaigns:
            v = c["targets"][0]
            p = dict(c["vehicle_params"][v])
            if c["attack_type"] == "replay":
                w = p.pop("window_relative_s")
                p["window_s"] = [r3(c["start_s"] + w[0]), r3(c["start_s"] + w[1])]
                p["source_vehicle"] = v
            gen_attacks.append({"attack_id": c["campaign_id"], "type": c["attack_type"], "vehicle": v,
                                "start_s": c["start_s"], "duration_s": c["durations_s"][0], "params": p})
        campaigns = []
    if g in ("S2-sep", "S2-ovl", "S2-cc") and len(campaigns) < 2:
        raise ValueError("S2 needs >= 2 independent attacks")
    return plain({"session_id": opaque, "seed": seed, "group": g, "scenario_id": scenario_id, "N": N, "T_obs_s": T,
            "network": net, "clock_class": clock_class, "epoch_s": epoch_s, "dynamic_membership": dynamic,
            "anomaly_rate_per_vehicle_h": an_rate, "spec": spec, "fleet": {v: prof[v] for v in vehicles},
            "split": split, "instances": instances, "instance_profiles": instance_profiles,
            "generator": {"campaigns": campaigns, "attacks": gen_attacks},
            "plan": {"clocks": clocks, "online": online, "uploads": uploads, "anomalies": anoms, "sync_events": events,
                     "logical_campaigns": logical, "independent_attacks": independents, "lookalike_sets": lsets,
                     "matched_pair": pair, "long_horizon": pair if g == "LH" else None},
            "views": lh_views(spec, T) if g == "LH" else None})


# ----------------------------------------------------------------------------- pilot
PILOT = [
    {"group": "S0-plain", "N": 20}, {"group": "S0-plain", "N": 50}, {"group": "S0-plain", "N": 20},
    {"group": "S0-sync", "N": 20, "sync_type": "ota_rollout"}, {"group": "S0-sync", "N": 50, "sync_type": "mode_change"},
    {"group": "S0-sync", "N": 20, "sync_type": "scheduled_poll"}, {"group": "S0-sync", "N": 100, "sync_type": "ota_rollout"},
    {"group": "S1", "N": 20, "family": "fuzzy"}, {"group": "S1", "N": 50, "family": "replay"},
    {"group": "S1", "N": 20, "family": "malfunction"},
    {"group": "S2-sep", "N": 20, "family": "flooding"}, {"group": "S2-sep", "N": 50, "family": "malfunction"},
    {"group": "S2-ovl", "N": 20, "family": "fuzzy"}, {"group": "S2-ovl", "N": 50, "family": "replay"},
    {"group": "S2-cc", "N": 20, "family": "malfunction"}, {"group": "S2-cc", "N": 50, "family": "flooding"},
    {"group": "S3", "N": 20, "family": "flooding"}, {"group": "S3", "N": 50, "family": "fuzzy"},
    {"group": "S3", "N": 20, "family": "replay"}, {"group": "S3", "N": 200, "family": "malfunction"},
    {"group": "S4", "N": 20, "family": "malfunction", "topology": "chain"},
    {"group": "S4", "N": 50, "family": "flooding", "topology": "tree"},
    {"group": "S4", "N": 20, "family": "fuzzy", "topology": "waves"},
    {"group": "S4", "N": 100, "family": "replay", "topology": "chain"},
    {"group": "S5", "N": 20, "family": "fuzzy"}, {"group": "S5", "N": 50, "family": "malfunction"},
    {"group": "S5", "N": 20, "family": "flooding"},
    {"group": "S6", "N": 20, "family": "flooding", "s6_pattern": "join_late"},
    {"group": "S6", "N": 50, "family": "replay", "s6_pattern": "leave_early"},
    {"group": "S6", "N": 20, "family": "fuzzy", "s6_pattern": "rolling"},
    {"group": "S6", "N": 20, "family": "malfunction", "s6_pattern": "intermittent"},
]


def pilot_sessions() -> list[dict]:
    return [resolve(s, SEED_BASE["pilot"] + i) for i, s in enumerate(PILOT)]


# Eight-session mini-pilot (after R1 and D-15): one session per scenario family, with the hard timing strata
MINIPILOT = [
    {"group": "S0-sync", "N": 50, "sync_type": "scheduled_poll"},
    {"group": "S1", "N": 20, "family": "flooding"},
    {"group": "S2-ovl", "N": 50, "family": "malfunction"},
    {"group": "S2-cc", "N": 20, "family": "fuzzy"},
    {"group": "S3", "N": 50, "family": "replay"},
    {"group": "S4", "N": 20, "family": "flooding", "topology": "tree"},
    {"group": "S5", "N": 50, "family": "malfunction"},
    {"group": "S6", "N": 50, "family": "fuzzy", "s6_pattern": "join_late"},
]


# Phase 2 matched-pair quality check: every family x match type; C and I sessions of a pair share one seed
MATCHED = [{"group": "MP", "N": 20, "family": f, "match": m, "role": r}
           for f in FAMILIES for m in MATCH_TYPES for r in (("C",) if m == "membership" else ("C", "I"))]


def matched_sessions() -> list[dict]:
    out = []
    for i, f in enumerate(FAMILIES):
        for j, m in enumerate(MATCH_TYPES):
            seed = SEED_BASE["matched"] + 10 * i + j
            for r in (("C",) if m == "membership" else ("C", "I")):
                out.append(resolve({"group": "MP", "N": 20, "family": f, "match": m, "role": r}, seed, "matched"))
    return out


def minipilot_sessions() -> list[dict]:
    return [resolve(s, SEED_BASE["minipilot"] + i, "minipilot") for i, s in enumerate(MINIPILOT)]


MAIN_SHARD = 60                                   # sessions per matrix file (the runner loads one file at a time)


def write_main(write: bool) -> None:
    sessions, rejected = main_sessions()
    summ = main_checks(sessions, rejected)
    print(json.dumps({k: (v if k in ("networks", "rejected_seeds") else {kk: v[kk] for kk in ("sessions", "campaigns",
          "lookalike_sets", "observed_frames_est_M")}) for k, v in summ.items() if k != "networks_used"}, indent=1))
    if not write:
        return
    d = ROOT / "configs" / "fleetcan_sim_3_0_main"
    d.mkdir(parents=True, exist_ok=False)            # sealing: never overwrite an existing main matrix
    files = []
    for sp in MAIN_SPLITS:
        rows = [s for s in sessions if s["split"] == sp]
        for k in range(0, len(rows), MAIN_SHARD):
            f = d / f"main_{sp}_{k // MAIN_SHARD:02d}.yaml"
            doc = {"dataset": DATASET, "matrix_id": "fleetcan-sim-3.0-main-v1", "design": DESIGN_REF,
                   "amendment": "A-1", "revisions": dict(REVISIONS),
                   "instances": INSTANCES, "seed_base": SEED_BASE, "split": sp, "shard": k // MAIN_SHARD,
                   "networks": NET_SPLIT, "sessions": rows[k:k + MAIN_SHARD]}
            f.write_text("# GENERATED by scripts/fcs3_design.py --main --write\n" + yaml.safe_dump(doc, sort_keys=False, width=160))
            files.append(f)
    with open(d / "SPLITS.csv", "w") as fh:
        fh.write("session_id,split,group,N,T_obs_s,network,seed\n")
        for s in sessions:
            fh.write(f"{s['session_id']},{s['split']},{s['group']},{s['N']},{s['T_obs_s']},{s['network']},{s['seed']}\n")
    (d / "main_checks.json").write_text(json.dumps(summ, indent=1))
    files += [d / "SPLITS.csv", d / "main_checks.json"]
    lines = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}" for f in files]
    (d / "MANIFEST.sha256").write_text("\n".join(lines) + "\n")
    print("sealed", d, "manifest", hashlib.sha256((d / "MANIFEST.sha256").read_bytes()).hexdigest())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--minipilot", action="store_true")
    ap.add_argument("--matched", action="store_true")
    ap.add_argument("--long-horizon-sample", action="store_true")
    ap.add_argument("--long-horizon-eval", action="store_true")
    ap.add_argument("--main", action="store_true", help="the main matrix (amendment A-1): sealed shards, no generation")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    if a.main:
        return write_main(a.write)
    if a.pilot + a.minipilot + a.matched + a.long_horizon_sample + a.long_horizon_eval != 1:
        sys.exit("choose --pilot, --minipilot or --matched (full generation is not started from here)")
    if a.pilot:                                      # the 31-session pilot as generated (before R1 and D-15)
        REVISIONS["R1"] = False
        globals()["INSTANCES"] = False
    sessions = (pilot_sessions() if a.pilot else minipilot_sessions() if a.minipilot else
                matched_sessions() if a.matched else lh_sessions() if a.long_horizon_sample else lh_eval_sessions())
    print(f"pilot sessions {len(sessions)}; groups {Counter(s['group'] for s in sessions)}")
    est = sum(sum(min(b, s["T_obs_s"]) - a_ for a_, b in iv) * 330 for s in sessions for iv in s["plan"]["online"].values())
    print(f"vehicle-seconds {sum(s['N'] * s['T_obs_s'] for s in sessions):.0f}; observed frames ~{est / 1e6:.0f} M")
    if a.write:
        tag = ("pilot" if a.pilot else "minipilot" if a.minipilot else "matched" if a.matched else
               "long_horizon_sample" if a.long_horizon_sample else "long_horizon_eval")
        out = ROOT / "configs" / f"fleetcan_sim_3_0_{tag}.yaml"
        doc = {"dataset": DATASET, "matrix_id": f"fleetcan-sim-3.0-{tag}-v1", "design": DESIGN_REF,
               "revisions": dict(REVISIONS), "instances": INSTANCES if not a.pilot else False,
               "seed_base": SEED_BASE,
               "pilot_specs": (PILOT if a.pilot else MINIPILOT if a.minipilot else MATCHED if a.matched else
                               LH_SAMPLE if a.long_horizon_sample else {"replicates": list(LH_EVAL_REPLICATES),
                                                                        "families": list(FAMILIES),
                                                                        "deltas_min": list(LH_DELTAS_MIN)}),
               "sessions": sessions}
        out.write_text(f"# GENERATED by scripts/fcs3_design.py --{tag} --write\n" + yaml.safe_dump(doc, sort_keys=False, width=160))
        print("written", out, hashlib.sha256(out.read_bytes()).hexdigest()[:12])


if __name__ == "__main__":
    main()
