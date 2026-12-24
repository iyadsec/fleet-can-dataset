"""Generator 3.1 session design. Reuses the 3.0 design laws (scripts/fcs3_design.py, unchanged) and applies the corrections of version 3.1.

Levels (Pilot 2 adds one group at a time, same seeds):
  0  3.0 behaviour (control)
  1  + driving: driver model, pedals, gears, corrected networks
  2  + timing: round periods x ECU clock error, jitter in ms
  3  + payload and traffic: 3.1 profiles, rare messages, in-use flooding IDs, stale checksums, S6 patterns, recipe relation, no duplicate vehicles
"""
from __future__ import annotations

import contextlib
import copy
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import fcs2_design as F2                                                                # noqa: E402
import fcs3_design as D                                                                 # noqa: E402
from src.config import _load_profiles, derive_seed                                      # noqa: E402

PAR = {k: v["value"] for k, v in yaml.safe_load((ROOT / "config/v31/parameters.yaml").read_text()).items()}
RAW31 = yaml.safe_load((ROOT / "config/v31/profiles.yaml").read_text())["profiles"]
PROF31 = _load_profiles(RAW31, ROOT)
S6_PATTERNS = ("join_late", "leave_early", "rolling", "intermittent")
SEED_BASE = {"pilot31": 4_100_000, "train31": 4_200_000, "validation31": 4_300_000, "T1": 4_400_000, "T2": 4_500_000, "T3": 4_600_000, "T4": 4_700_000}
FREE = ("pilot31",)                                                     # pilots are never released: no split rule applies


# ------------------------------------------------------------------------------------------------ instance corrections
def jitter_for(period_ms: float, rng) -> tuple[float, float]:
    med = next(j for hi, j in PAR["jitter_ms_by_period"] if period_ms <= hi)
    sd = med * float(np.exp(np.clip(rng.normal(), -2, 2) * PAR["jitter_log_spread"]))
    return round(sd, 4), round(min(PAR["jitter_cap_share"] * period_ms, 12.0 * sd), 4)


def correct_instance(name: str, p: dict, family: str, level: int, dbc_senders) -> dict:
    """Apply the corrections of one level to a 3.0 instance. Own random streams: the other draws of the instance stay the same."""
    p = copy.deepcopy(p)
    fam = family[-1]
    if level >= 1:
        pt = p["powertrain"]
        f = float(np.mean(pt["upshift_speeds_kmh"]) / np.mean(D.BASE_RAW[family]["powertrain"]["upshift_speeds_kmh"]))     # reuse the 3.0 shift draw
        e = dict(PAR["engine_speed"])
        e["c0"] = round(e["c0"] * f, 1)
        p["powertrain"] = {"model": "v31", "idle_rpm": pt["idle_rpm"], "wheel_radius_m": pt["wheel_radius_m"], "final_drive": pt["final_drive"],
                           "gear_ratios": PAR["gear_ratios"], "engine_speed": e, "engine_type": PAR["engine_type"][fam],
                           "hybrid_engine_on": PAR["hybrid_engine_on"], "max_torque_nm": pt.get("max_torque_nm", 250)}
    if level >= 2:
        rng = np.random.default_rng(derive_seed(4_000_000, f"v31/timing/{name}"))
        ppm = {}
        for m in p["messages"]:
            if m.get("mode") == "sporadic":
                continue
            base = next(x for x in D.BASE_RAW[family]["messages"] if x["name"] == m["name"])
            style = PAR["payload_style"][fam]["period_map"] or {}
            per = float({int(k): v for k, v in style.items()}.get(int(base["period_ms"]), base["period_ms"]))
            ecu = dbc_senders[m["name"]]
            if ecu not in ppm:
                ppm[ecu] = round(float(np.clip(rng.normal(), -3, 3)) * PAR["ecu_clock_ppm_sd"], 2)
            sd, cap = jitter_for(per, rng)
            m.update(offset_ms=round(m["offset_ms"] / m["period_ms"] * per * 0.999, 3), period_ms=per, jitter_ms=sd, jitter_max_ms=cap, clock_ppm=ppm[ecu])
        p["jitter_fraction"] = None
    return p


@contextlib.contextmanager
def profiles31():
    """The 3.0 design functions read profiles from module-level tables; swap them for the 3.1 tables and always restore them."""
    a, b = dict(F2.PROF), dict(D.BASE_RAW)
    F2.PROF.clear(), F2.PROF.update(PROF31)
    D.BASE_RAW.clear(), D.BASE_RAW.update(RAW31)
    try:
        yield
    finally:
        F2.PROF.clear(), F2.PROF.update(a)
        D.BASE_RAW.clear(), D.BASE_RAW.update(b)


def distinct_instances(s: dict, split: str, seed: int) -> None:
    """D25: no vehicle instance twice in a fleet."""
    rng = np.random.default_rng(derive_seed(seed, "v31/instances"))
    s["instances"], s["instance_profiles"] = {}, {}
    for fam in sorted(set(s["fleet"].values())):
        vs = [v for v, f in s["fleet"].items() if f == fam]
        if len(vs) > D.INSTANCE_POOL:
            raise ValueError("instance pool smaller than the fleet's share of one family")
        for v, i in zip(vs, rng.permutation(D.INSTANCE_POOL)):
            name, ip = D.instance_profile(fam, split, int(i))
            s["instances"][v], s["instance_profiles"][name] = name, ip


# ------------------------------------------------------------------------------------------------ recipes
def recipe(rng, fam: str, base: dict, relation: str) -> dict:
    if relation == "same":
        return base
    if relation == "varied":
        return D.jitter_procedure(base, rng)
    return D.sample_procedure(fam, rng) if hasattr(D, "sample_procedure") else F2.sample_procedure(fam, rng)


def vary_recipes(s: dict, seed: int) -> None:
    """D22: campaigns and look-alike groups draw the relation between their recipes from the SAME law, and it is recorded.
    Intensity (rate) stays as designed; only the recipe's content changes."""
    rng = np.random.default_rng(derive_seed(seed, "v31/recipes"))
    law = PAR["recipe_relation"]
    groups = [(("campaign", lc["logical_campaign"]), [m["vehicle"] for m in lc["members"]], lc["family"], lc) for lc in s["plan"]["logical_campaigns"]]
    for ls in s["plan"]["lookalike_sets"]:
        mem = [i for i in s["plan"]["independent_attacks"] if i["set"] == ls["set"]]
        groups.append((("set", ls["set"]), [m["vehicle"] for m in mem], ls["family"], ls))
    iso = [i for i in s["plan"]["independent_attacks"] if not i["set"]]
    groups += [(("single", i["attack"]), [i["vehicle"]], i["family"], i) for i in iso]
    for (kind, gid), vehicles, fam, rec in groups:
        rel = str(rng.choice(list(law), p=list(law.values())))
        base = F2.sample_procedure(fam, rng)
        in_use = fam == "flooding" and rng.random() < PAR["flooding_in_use_id_p"]
        stale = fam == "malfunction" and rng.random() < PAR["stale_checksum_p"]
        rec["recipe_relation"] = rel if kind != "single" else ""
        rec["procedure_id"] = base["procedure_id"]
        for v in dict.fromkeys(vehicles):
            proc = recipe(rng, fam, base, rel)
            for c in s["generator"]["campaigns"]:
                own = c["campaign_id"].split("__")[0] == gid if kind == "campaign" else v in c["targets"] and c["campaign_id"].startswith(gid)
                if own and v in c["vehicle_params"]:
                    c["vehicle_params"][v] = apply_recipe(c["vehicle_params"][v], proc, fam, s["fleet"][v], in_use, stale)
            for a in s["generator"]["attacks"]:
                if a["type"] == fam and a["vehicle"] == v and a["attack_id"] == gid:
                    a["params"] = apply_recipe(a["params"], proc, fam, s["fleet"][v], in_use, stale)


def apply_recipe(old: dict, proc: dict, fam: str, profile: str, in_use: bool, stale: bool) -> dict:
    """Recipe content from `proc`; rate, duration and replay window from the 3.0 design draw."""
    p = {k: v for k, v in proc["params"].items() if k not in ("rate_hz", "rate_multiplier", "window_length_s", "roles_subset", "source_vehicle")}
    if fam == "replay":
        return {**old, "time_offset_ms": p["time_offset_ms"]}
    tgt = p.pop("target", None)
    out = {**p}
    for k in ("rate_hz", "rng_scope"):
        if k in old:
            out[k] = old[k]
    if fam == "malfunction":
        m, sig = PROF31[profile].roles[tgt]
        out.update(message=m, signal=sig)
        man = out["manipulation"]
        for k in ("value", "offset", "factor", "to"):
            if k in man:
                lim = F2.MALF_LIMIT[tgt][k]
                man[k] = round(float(min(lim, max(-lim, man[k]))), 3)
        if out["mode"] == "inject":
            out.setdefault("rate_hz", round(1000.0 / next(x.period_ms for x in PROF31[profile].messages if x.name == m), 3))
            out["stale_checksum"] = stale
        else:
            out.pop("rate_hz", None)
    elif tgt:
        out["can_id"] = F2.frame_id(profile, PROF31[profile].roles[tgt][0])
    if fam in ("flooding", "fuzzy"):
        out.setdefault("rate_hz", proc["params"]["rate_hz"])
    if fam == "flooding" and in_use:                                     # lowest identifier the vehicle really sends
        with profiles31():
            out["can_id"] = min(F2.frame_id(profile, x.name) for x in PROF31[profile].messages)
        out["id_in_use"] = True
    return out


# ------------------------------------------------------------------------------------------------ split rules (C3)
def allowed(split: str, family: str, network: str, combo: tuple) -> bool:
    sp = PAR["split"]
    if split in FREE:
        return True
    return ((family not in sp["held_out_families"] or split == "T2") and (network not in sp["held_out_networks"] or split == "T3")
            and (list(combo) not in sp["held_out_combinations"] or split == "T4"))


def check_split(sessions: list[dict]) -> list[str]:
    """X4: any vehicle instance, seed or recipe in two splits, or a held-out item outside its test group. Empty list = pass."""
    err, seen = [], {}
    for s in sessions:
        sp, net = s["split"], s["network"]
        topo = [lc["timing"].get("topology") for lc in s["plan"]["logical_campaigns"]]
        items = [("seed", s["seed"])] + [("instance", i) for i in s["instances"].values()]
        items += [("recipe", lc["procedure_id"]) for lc in s["plan"]["logical_campaigns"]] + [("recipe", i["procedure_id"]) for i in s["plan"]["independent_attacks"]]
        for it in items:
            if seen.setdefault(it, sp) != sp:
                err.append(f"{it[0]} {it[1]} in {seen[it]} and {sp}")
        for fam in set(s["fleet"].values()):
            if not allowed(sp, fam, "", ()):
                err.append(f"held-out family {fam} in {sp}")
        if not allowed(sp, "", net, ()):
            err.append(f"held-out network {net} in {sp}")
        for lc, t in zip(s["plan"]["logical_campaigns"], topo):
            if not allowed(sp, "", "", (lc["family"], t)):
                err.append(f"held-out combination {lc['family']}/{t} in {sp}")
        dup = [k for k, n in Counter(s["instances"].values()).items() if n > 1]
        if dup:
            err.append(f"{s['session_id']}: instance used twice {dup[:2]}")
    return err


@contextlib.contextmanager
def split_rules(split: str):
    """Restrict the 3.0 fleet and network draws to what this split may use."""
    nets, fleet = D.split_networks, D.fleet_members
    sec = lambda n: yaml.safe_load((ROOT / "config" / "fcs3" / "fleets" / f"fleet_{n}.yaml").read_text())["fleet"]      # noqa: E731

    def members(n, seed):
        from src.config import build_fleet
        fams = [f for f in D.PROFILES if allowed(split, f, "", ())]
        x = sec(n)
        x["profile_assignment"] = {**(x.get("profile_assignment") or {}), "profiles": fams}
        return build_fleet(x, {p: None for p in fams}, seed)[0]
    if split not in FREE:
        D.split_networks = lambda _: [n for n in D.NET_CAP if n in PAR["split"]["held_out_networks"]] if split == "T3" else \
            [n for n in D.NET_CAP if allowed(split, "", n, ())]
        D.fleet_members = members
    try:
        yield
    finally:
        D.split_networks, D.fleet_members = nets, fleet


# ------------------------------------------------------------------------------------------------ resolution
def resolve(spec: dict, seed: int, split: str = "pilot31", level: int = 3) -> dict:
    from src.can_generator import load_dbc
    D.SEED_BASE.setdefault(split, SEED_BASE[split])
    spec = dict(spec)
    if level < 3:
        spec.pop("s6_pattern", None)                                     # 3.0 never passed the pattern (defect D10)
    elif spec["group"] == "S6" and spec.get("s6_pattern") not in S6_PATTERNS:
        raise ValueError("an S6 session needs its pattern")
    with profiles31() if level >= 3 else contextlib.nullcontext(), split_rules(split):
        s = D.resolve(spec, seed, split)
        combos = [(lc["family"], lc["timing"].get("topology")) for lc in s["plan"]["logical_campaigns"]]
        if not all(allowed(split, "", "", c) for c in combos) or (split == "T4" and combos and not any(
                list(c) in PAR["split"]["held_out_combinations"] for c in combos)):
            raise ValueError("attack combination not allowed in this split")
        if level >= 3:
            distinct_instances(s, split, seed)
            vary_recipes(s, seed)
        raw = RAW31 if level >= 3 else D.BASE_RAW
        for name, p in list(s["instance_profiles"].items()):
            fam = name.split("__")[0]
            db = load_dbc(ROOT / raw[fam]["dbc"])
            send = {m.name: (m.senders or ["ECU"])[0] for m in db.messages}
            s["instance_profiles"][name] = correct_instance(name, p, fam, level, send)
    s = D.plain(s)
    s["level"], s["split"] = level, split
    s["network_dir"] = "sumo/network/v31" if level >= 1 else "sumo/network/fcs3"
    s["mobility"] = {"driver_model": PAR["mobility"], "pedal": PAR["pedal"]} if level >= 1 else None
    return s


PILOT2 = [{"group": "S0-plain", "N": 20}, {"group": "S1", "N": 20, "family": "flooding"}, {"group": "S2-sep", "N": 20, "family": "fuzzy"},
          {"group": "S2-cc", "N": 20, "family": "malfunction"}, {"group": "S3", "N": 20, "family": "flooding"}, {"group": "S3", "N": 20, "family": "replay"},
          {"group": "S4", "N": 20, "family": "malfunction", "topology": "tree"}, {"group": "S5", "N": 20, "family": "fuzzy"},
          {"group": "S6", "N": 20, "family": "flooding", "s6_pattern": "join_late"}, {"group": "S6", "N": 20, "family": "malfunction", "s6_pattern": "leave_early"},
          {"group": "S6", "N": 20, "family": "replay", "s6_pattern": "rolling"}, {"group": "S6", "N": 20, "family": "fuzzy", "s6_pattern": "intermittent"}]


def pilot2(level: int) -> list[dict]:
    """A seed whose design draw is infeasible at level 0 or 3 is skipped for ALL levels, so the four versions stay matched."""
    out = []
    for i, sp in enumerate(PILOT2):
        for k in range(20):
            try:
                seed = SEED_BASE["pilot31"] + 20 * i + k
                a, b = resolve(sp, seed, level=0), resolve(sp, seed, level=3)
                assert a["N"] == b["N"] and a["T_obs_s"] == b["T_obs_s"]
                s = resolve(sp, seed, level=level)
                s["session_id"] = s["session_id"][:15] + str(level)
                out.append(s)
                break
            except ValueError:
                continue
        else:
            raise RuntimeError(f"no feasible seed for {sp}")
    return out


if __name__ == "__main__":
    print(D.NET_SPLIT, D.NET_CAP)
    for lv in range(4):
        S = pilot2(lv)
        print(lv, [(s["group"], s["seed"] % 1000, round(s["T_obs_s"]), s["network"][:2]) for s in S])
    print("split check on the pilot:", check_split(pilot2(3)) or "clean")
    s = S[7]
    print(json.dumps(s["generator"]["campaigns"][0]["vehicle_params"], indent=0)[:900])
