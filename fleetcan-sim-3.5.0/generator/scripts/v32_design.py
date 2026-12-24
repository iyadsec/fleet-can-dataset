"""Generator 3.2 session design (Stage 2). Builds on 3.1 (scripts/v31_design.py, unchanged behaviour) and changes three things:

  1. roads, routes, drivers and engine speed (config/v32/parameters.yaml);
  2. attacks: every group of attacks, coordinated or not, is realised by ONE function, `realise`, which is not told what kind of group it has.
     Only the start times (drawn earlier by the 3.0 laws) and a common stop command can differ;
  3. (3.3) `twin=True` builds the independent twin of a coordinated session: everything equal except start times and the common stop command;
  4. splits: a benign-only and an attack-inclusive training track with shared test sets, and two comprehensive vehicle profiles.
"""
from __future__ import annotations

import contextlib
import copy
import dataclasses
import hashlib
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import fcs2_design as F2                                                                # noqa: E402
import fcs3_design as D                                                                 # noqa: E402
import v31_design as V                                                                  # noqa: E402
from src import route_generator_v32                                                     # noqa: E402
from src.config import _load_profiles, derive_seed                                      # noqa: E402

PAR = {k: v["value"] for k, v in yaml.safe_load((ROOT / "config/v32/parameters.yaml").read_text()).items()}
LAW = PAR["group_law"]
LIGHT = list(D.PROFILES)
COMP_FILE = ROOT / "config/v32/comprehensive.yaml"
RAW32 = {**V.RAW31, **(yaml.safe_load(COMP_FILE.read_text())["profiles"] if COMP_FILE.exists() else {})}
COMP = [f for f in RAW32 if f not in V.RAW31]
COUNTERPART = {"comprehensive_TL": "profile_B", "comprehensive_HL": "profile_F"}        # lightweight family that follows the same real platform
PROF32 = _load_profiles(RAW32, ROOT)
NETDIR = "sumo/network/v33"                                                             # 3.3 roads; 3.2 used sumo/network/v32
NETS = {p.name: p for p in sorted((ROOT / NETDIR).glob("*.net.xml"))}
NET_CAP = {n: route_generator_v32.capacity(p) for n, p in NETS.items()}
# Training tracks: B = benign only (unsupervised), A = attack-inclusive (supervised). T1 to T4 are shared by both tracks.
SPLITS = {"pilot32": 5_000_000, "trainB": 5_100_000, "trainA": 5_200_000, "validationB": 5_300_000, "validationA": 5_400_000,
          "T1": 5_500_000, "T2": 5_600_000, "T3": 5_700_000, "T4": 5_800_000, "T5": 5_900_000, "pilot33": 6_000_000}
BENIGN_ONLY = ("trainB", "validationB")
FREE = ("pilot32", "pilot33")
GROUPS = ("S0-plain", "S0-sync", "S1", "S2-sep", "S2-ovl", "S2-cc", "S3", "S4", "S5", "S6")


# ------------------------------------------------------------------------------------------------ splits
def allowed(split: str, family: str = "", network: str = "", combo=()) -> bool:
    sp = PAR["split"]
    if split in FREE:
        return True
    return ((family not in sp["held_out_families"] or split == "T2") and (network not in sp["held_out_networks"] or split == "T3")
            and (list(combo) not in sp["held_out_combinations"] or split == "T4"))


TAKEN: dict[str, str] = {}                                # recipe content -> split; filled by build_matrix, empty for pilots


def content(proc: dict) -> str:
    """Identity of what an attack really sends. 3.0 recipe numbers also hash the rate and duration, which are drawn separately, so two numbers could
    hide the same content. 'G' marks generic recipes with nothing to memorise: random payloads, whole-range or payload fuzzing, and replay
    (which repeats the vehicle's own frames). These may occur in every split; all others (prefix 'C') belong to one split only."""
    p, f = proc["params"], proc["family"]
    if f == "flooding":
        m = p.get("id_mode")                                                              # 3.5: the sampled number counts only where it is really sent
        generic, key = p["payload"] == "random", (*((p["can_id"],) if m in (None, "unused") else (m, p.get("target"))), p["dlc"], p["payload"])
    elif f == "fuzzy":
        generic = p["mode"] == "payload" or p["id_range"] == [0, 2047]
        key = (p["mode"], p.get("target"), p.get("id_range"), p.get("payload"), p["dlc"])
    elif f == "malfunction":
        generic, key = False, (p["target"], sorted(p["manipulation"].items()), p["mode"])
    else:
        generic, key = True, (p["time_offset_ms"],)
    return ("G" if generic else "C") + hashlib.sha256(repr((f, key)).encode()).hexdigest()[:11]


FLOOD_MODES = tuple(V.PAR["flooding_id_mode"])


def flood_identifier(proc: dict, mode: str) -> dict:
    """3.5 (Amendment 11): which identifier a flooding recipe uses. zero: 0x000. unused: above every identifier the car sends. own_target: the message of
    a function, chosen by the recipe alone. own_highest: the car's identifier of highest priority. The last two are resolved per vehicle model."""
    p = dict(proc["params"], id_mode=mode)
    if mode == "zero":
        p["can_id"] = 0
    elif mode == "unused":
        p["can_id"] = max(1, p["can_id"])
    elif mode == "own_target" and "target" not in p:
        h = hashlib.sha256(repr((p["can_id"], p["dlc"], p["payload"])).encode()).hexdigest()
        p["target"] = F2.ROLES[int(h[:8], 16) % len(F2.ROLES)]
    return dict(proc, params=p)


def own_target_id(profile: str, role: str) -> int:
    """Identifier that carries the function; the next function if this one has the highest priority of all (that is the other mode)."""
    table = PROF32[profile]
    top = min(F2.frame_id(profile, x.name) for x in table.messages)
    k = F2.ROLES.index(role)
    return next(i for r in (*F2.ROLES[k:], *F2.ROLES[:k]) if (i := F2.frame_id(profile, table.roles[r][0])) != top)


def draw_recipe(rng, fam: str, split: str, base: dict | None = None, relation: str = "different", mode: str | None = None) -> dict:
    """Redrawn from the same stream while its content belongs to another split."""
    for _ in range(2000):
        p = V.recipe(rng, fam, base, relation) if base else D.sample_procedure(fam, rng)
        if fam == "flooding":
            p = flood_identifier(p, mode)
        c = content(p)
        if c[0] == "G" or TAKEN.get(c, split) == split or relation == "same":
            return p
    raise ValueError("no unused recipe")


def recipes_of(s: dict) -> set[str]:
    r = {m["procedure_id"] for x in s["plan"]["logical_campaigns"] for m in x["members"]} | {i["procedure_id"] for i in s["plan"]["independent_attacks"]}
    return {x for x in r if x[0] == "C"}


def check_split(sessions: list[dict]) -> list[str]:
    """X4 for two tracks. Empty list = pass."""
    err, seen = [], {}
    for s in sessions:
        sp = s["split"]
        items = [("seed", s["seed"]), ("session", s["session_id"]), ("route seed", derive_seed(s["seed"], "route_generation"))]
        items += [("instance", i) for i in s["instances"].values()] + [("recipe", r) for r in recipes_of(s)]
        for it in items:
            if seen.setdefault(it, sp) != sp:
                err.append(f"{it[0]} {it[1]} in {seen[it]} and {sp}")
        err += [f"held-out family {f} in {sp}" for f in set(s["fleet"].values()) if not allowed(sp, f)]
        if not allowed(sp, "", s["network"]):
            err.append(f"held-out network {s['network']} in {sp}")
        err += [f"held-out combination {lc['family']}/{lc['timing'].get('topology')} in {sp}" for lc in s["plan"]["logical_campaigns"]
                if not allowed(sp, "", "", (lc["family"], lc["timing"].get("topology")))]
        if sp in BENIGN_ONLY and (s["generator"]["campaigns"] or s["plan"]["logical_campaigns"] or s["plan"]["independent_attacks"]
                                  or any(a["type"] != "benign_event" for a in s["generator"]["attacks"])):
            err.append(f"{s['session_id']}: attack in benign-only split {sp}")
        err += [f"{s['session_id']}: instance {k} used twice" for k, n in Counter(s["instances"].values()).items() if n > 1]
    return err


@contextlib.contextmanager
def tables(split: str, families: list[str] | None):
    """Swap the module-level tables of the 3.0 design functions for the 3.2 ones; always restored."""
    pick = F2.stratified
    F2.stratified = lambda fleet, *a, **k: pick([dataclasses.replace(v, profile=COUNTERPART.get(v.profile, v.profile)) for v in fleet], *a, **k)      # same targets in matched pairs
    keep = (dict(F2.PROF), dict(D.BASE_RAW), D.NETWORKS, D.NET_CAP, D.split_networks, D.fleet_members)

    def members(n, seed):
        from src.config import build_fleet
        fams = families or [f for f in LIGHT if allowed(split, f)]
        x = yaml.safe_load((ROOT / "config" / "fcs3" / "fleets" / f"fleet_{n}.yaml").read_text())["fleet"]
        x["profile_assignment"] = {**(x.get("profile_assignment") or {}), "profiles": fams}
        return build_fleet(x, {p: None for p in fams}, seed)[0]
    F2.PROF.clear(), F2.PROF.update(PROF32)
    D.BASE_RAW.clear(), D.BASE_RAW.update(RAW32)
    D.NETWORKS, D.NET_CAP, D.fleet_members = list(NETS.values()), NET_CAP, members
    D.split_networks = lambda _: [n for n in NETS if (n in PAR["split"]["held_out_networks"] if split == "T3" else allowed(split, "", n))]
    try:
        yield
    finally:
        F2.stratified = pick
        F2.PROF.clear(), F2.PROF.update(keep[0])
        D.BASE_RAW.clear(), D.BASE_RAW.update(keep[1])
        D.NETWORKS, D.NET_CAP, D.split_networks, D.fleet_members = keep[2:]


# ------------------------------------------------------------------------------------------------ vehicles
def distinct_instances(s: dict, split: str, seed: int) -> None:
    """As in 3.1 (no vehicle twice in a fleet), in an order that gives both vehicles of a matched pair the same number."""
    rng = np.random.default_rng(derive_seed(seed, "v31/instances"))
    s["instances"], s["instance_profiles"] = {}, {}
    for fam in sorted(set(s["fleet"].values()), key=lambda f: COUNTERPART.get(f, f)):
        vs = [v for v, f in s["fleet"].items() if f == fam]
        if len(vs) > D.INSTANCE_POOL:
            raise ValueError("instance pool smaller than the fleet's share of one family")
        for v, i in zip(vs, rng.permutation(D.INSTANCE_POOL)):
            name, ip = D.instance_profile(fam, split, int(i))
            s["instances"][v], s["instance_profiles"][name] = name, ip


def correct_instance(name: str, p: dict, family: str, senders: dict) -> dict:
    """3.1 timing corrections plus the engine of the real platform this family follows."""
    p = copy.deepcopy(p)
    if family in COMP:                                                                    # same engine, gearing and body as the matching lightweight vehicle
        _, split_idx = name.split("__")
        keep = D.BASE_RAW.get(COUNTERPART[family])
        D.BASE_RAW[COUNTERPART[family]] = RAW32[COUNTERPART[family]]
        q = D.instance_profile(COUNTERPART[family], split_idx[:-3], int(split_idx[-3:]))[1]
        if keep is not None:
            D.BASE_RAW[COUNTERPART[family]] = keep
        p["powertrain"], p["chassis"] = q["powertrain"], q["chassis"]
    fam = COUNTERPART.get(family, family)[-1]
    style = V.PAR["payload_style"][fam]
    pt, eng = p["powertrain"], PAR["engine"][style["platform"]]
    f = float(np.mean(pt["upshift_speeds_kmh"]) / np.mean(RAW32[family]["powertrain"]["upshift_speeds_kmh"]))       # 3.0 draw: +-10% between vehicles
    e = dict(eng["engine_speed"])
    e["c0"] = round(e["c0"] * f, 1)
    p["powertrain"] = {"model": "v31", "transmission": eng["transmission"], "idle_rpm": round(eng["idle_rpm"] * pt["idle_rpm"] / RAW32[family]["powertrain"]["idle_rpm"]),
                       "wheel_radius_m": pt["wheel_radius_m"], "final_drive": pt["final_drive"], "gear_ratios": V.PAR["gear_ratios"], "engine_speed": e,
                       "engine_type": V.PAR["engine_type"][fam], "hybrid_engine_on": V.PAR["hybrid_engine_on"], "max_torque_nm": pt.get("max_torque_nm", 250)}
    if family in COMP:
        p["messages"] = fitted_messages(name, family)
        p["jitter_fraction"] = None
        return p
    rng = np.random.default_rng(derive_seed(4_000_000, f"v31/timing/{name}"))
    ppm, base = {}, {x["name"]: x for x in RAW32[family]["messages"]}
    remap = {} if family in COMP else {int(k): v for k, v in (style["period_map"] or {}).items()}                       # comprehensive profiles state real periods
    for m in p["messages"]:
        if m.get("mode") == "sporadic":
            continue
        b = base[m["name"]]["period_ms"]
        per = float(remap.get(int(b), b))
        ecu = senders[m["name"]]
        if ecu not in ppm:
            ppm[ecu] = round(float(np.clip(rng.normal(), -3, 3)) * V.PAR["ecu_clock_ppm_sd"], 2)
        sd, cap = V.jitter_for(per, rng)
        m.update(offset_ms=round(m["offset_ms"] / m["period_ms"] * per * 0.999, 3), period_ms=per, jitter_ms=sd, jitter_max_ms=cap, clock_ppm=ppm[ecu])
    p["jitter_fraction"] = None
    return p


def fitted_messages(name: str, family: str) -> list[dict]:
    """Messages of one comprehensive vehicle: equipment (each optional message with its observed share of cars), start phases and timing errors.
    Messages with the same tick share phase, clock and timing error; the others run on independent timers."""
    rng = np.random.default_rng(derive_seed(4_000_000, f"v32/vehicle/{name}"))
    ticks, out = {}, []
    for m in RAW32[family]["messages"]:
        m = copy.deepcopy(m)
        keep, u, ppm = rng.random() < m.pop("fit_p", 1.0), float(rng.random()), round(float(np.clip(rng.normal(), -3, 3)) * V.PAR["ecu_clock_ppm_sd"], 2)
        if not keep:
            continue
        if m.get("mode") == "sporadic":
            out.append(m)
            continue
        per = m["period_ms"]
        sd, cap = V.jitter_for(per, rng)
        off = u * per
        if m.get("tick_ms"):                                                              # 3.3, Honda-like: the group's slot, then whole cycles of the group
            base = m.pop("tick_ms")
            t = ticks.setdefault(m["tick"], dict(off=10.0 * int(u * base / 10), ppm=ppm, sd=sd, n=0))
            off, ppm, sd = t["off"] + .25 * t["n"] + base * int(u * 1e6 % max(1, round(per / base))), t["ppm"], t["sd"]
            cap, t["n"] = min(cap, .2 * per), t["n"] + 1
        elif m.get("tick"):
            t = ticks.setdefault(m["tick"], dict(off=u * 10.0, ppm=ppm, sd=sd, n=0))
            off, ppm, sd = t["off"] + .25 * t["n"] + 10.0 * int(u * 1e6 % max(1, int(per // 100))), t["ppm"], t["sd"]
            cap, t["n"] = min(cap, .2 * per), t["n"] + 1
        m.update(offset_ms=round(min(off, per * .999), 3), jitter_ms=sd, jitter_max_ms=cap, clock_ppm=ppm)
        out.append(m)
    return out


# ------------------------------------------------------------------------------------------------ attacks: one law for every group
def session_pattern(spec: dict, forced: str | None, seed: int) -> str | None:
    """S6 fixes the pattern of its campaign. The same four patterns occur, with the share S6 has among campaign-only sessions, in sessions without a
    campaign (S1, S2). Sessions holding both kinds (S5) have none. So a pattern says nothing about coordination at any level."""
    rng = np.random.default_rng(derive_seed(seed, "v32/pattern"))
    return forced or (str(rng.choice(V.S6_PATTERNS)) if spec["group"][:2] in ("S1", "S2") and rng.random() < LAW["member_pattern"] else None)


def member_pattern(rng, k: int, pat: str | None) -> tuple[str, dict[int, str]]:
    """Which members deviate under the session's pattern: (pattern, {member index: deviation})."""
    if not pat:
        return "", {}
    n = k if pat == "intermittent" else max(1, round(float(rng.uniform(.2, .5)) * k))
    return pat, {int(i): pat for i in rng.permutation(k)[:n]}


def realise(gid: str, members: list[tuple[str, float]], fam: str, fleet: dict, T: float, seed: int, split: str, forced: str | None = None,
            ends: list[float] | None = None, flood_mode: str | None = None) -> tuple[dict, list[dict]]:
    """Turn (vehicle, start time) pairs into attacks; `ends` fixes the end times. The caller must not pass, and this function cannot see, whether the group is coordinated.
    Returns the group's record and one unit per attack burst."""
    rng = np.random.default_rng(derive_seed(seed, f"v32/group/{gid}"))
    law = V.PAR["recipe_relation"]
    rel = str(rng.choice(list(law), p=list(law.values())))
    if fam == "flooding":                                                                 # own stream, so nothing else moves
        flood_mode = flood_mode or str(np.random.default_rng(derive_seed(seed, f"v35/flood/{gid}")).choice(FLOOD_MODES, p=list(V.PAR["flooding_id_mode"].values())))
    base = draw_recipe(rng, fam, split, mode=flood_mode)
    if fam == "flooding":
        rng.random()                                                                      # 3.4 drew the old switch here
    in_use = fam == "flooding" and flood_mode == "own_highest"
    stale = fam == "malfunction" and rng.random() < V.PAR["stale_checksum_p"]
    level = float(D.choice_p(rng, D.RATIO_LEVELS, D.RATIO_PROBS)) if rng.random() < LAW["intensity_same"] else None
    dur = D.duration_law(rng) if rng.random() < LAW["duration_law_same"] else None
    stream = rng.random() < LAW["stream_same_given_same_recipe"] and rel == "same"
    pat, dev = member_pattern(rng, len(members), forced)
    units = []
    for i, (v, st) in enumerate(members):
        proc = draw_recipe(rng, fam, split, base, rel, flood_mode)
        lv = level if level is not None else float(D.choice_p(rng, D.RATIO_LEVELS, D.RATIO_PROBS))
        dl = dur or D.duration_law(rng)
        d = dev.get(i)
        if d == "join_late":
            st = st + D.logu(rng, 10.0, 120.0)
        bursts = int(rng.integers(2, 5)) if d == "intermittent" else 1
        cut = float(rng.uniform(.3, .8)) if d == "rolling" else None
        for b in range(bursts):
            du = D.draw_duration(rng, dl)
            if d == "leave_early" or b:
                du = D.logu(rng, 3.0, 30.0)
            elif ends is not None:
                du = max(.5, ends[i] - st)
            old, du = D.member_attack(fam, proc, v, fleet[v], "shared", lv, rng, st, du)
            p = V.apply_recipe(old, proc, fam, fleet[v], in_use, stale) if fleet[v] in V.PROF31 else apply_comp(old, proc, fam, fleet[v], in_use, stale)
            p.pop("rng_scope", None)
            if fam == "flooding" and flood_mode == "own_target":
                p.update(can_id=own_target_id(fleet[v], proc["params"]["target"]), id_in_use=True)
            if stream:
                p["rng_group"] = gid
            units.append({"vehicle": v, "burst": b, "start_s": D.r3(st), "duration_s": D.r3(du), "ratio_level": lv, "procedure_id": content(proc), "params": p,
                          "offline_s": st + cut * du if cut else None, "deviation": d or ""})
            st = st + du + D.logu(rng, 3.0, 60.0)
    return {"recipe_relation": rel, "procedure_id": content(base), "s6_pattern": pat, "intensity_relation": "same" if level is not None else "own",
            "duration_relation": "same" if dur else "own", "shared_stream": stream, "duration_law": dur or {"median_s": None, "cv": None}, "ratio_level": level}, units


def observed_target(proc: dict, profile: str) -> int | None:
    """3.3: an attacker without a message database fuzzes the payload of some identifier seen on the bus, not of a known function. Decided by the recipe
    alone (half of all payload-fuzzing recipes), so the same recipe hits the same message in every vehicle of a family. Only messages every vehicle has."""
    h = int(hashlib.sha256(repr(sorted(proc["params"].items())).encode()).hexdigest()[:12], 16)
    if h % 2:
        return None
    m = [x for x in RAW32[profile]["messages"] if x.get("mode", "periodic") == "periodic" and x.get("fit_p", 1.0) >= 1.0]
    return F2.frame_id(profile, m[(h // 2) % len(m)]["name"])


def apply_comp(old, proc, fam, profile, in_use, stale):
    """V.apply_recipe reads the 3.1 profile table; comprehensive profiles need the 3.2 one."""
    keep = V.PROF31
    V.PROF31 = PROF32
    try:
        p = V.apply_recipe(old, proc, fam, profile, in_use, stale)
    finally:
        V.PROF31 = keep
    if fam == "fuzzy" and p.get("mode") == "payload":
        p["can_id"] = observed_target(proc, profile) or p["can_id"]
    return p


def common_duration(seed: int, gid: str) -> float:
    c = np.random.default_rng(derive_seed(seed, f"v32/stop/{gid}"))
    return D.draw_duration(c, D.duration_law(c))


def equal_run_time(rng, members: list[tuple[str, float]]) -> list[float]:
    """3.4: end times of independent attacks made with a tool of fixed run time. Durations follow the law of a campaign with a common stop command
    (a common duration minus the delay of each start), so almost equal durations say nothing about coordination. The end times differ."""
    d = D.draw_duration(rng, D.duration_law(rng))
    return [st + max(.5, d - x) for (_, st), x in zip(members, D.simultaneous_delays(rng, len(members), {}))]


def independent_starts(plan: dict, members: list[tuple[str, float]], T: float, seed: int) -> list[float]:
    """Start times of a twin: each vehicle's own draw from the marginal start-time law of campaign members. A vehicle is attacked within its observed
    time in the twin exactly when it is in the coordinated session, so both twins show the same number of attacked vehicles."""
    rng = np.random.default_rng(derive_seed(seed, "v33/twin"))

    def visible(v, t):
        return t < T - .5 and any(a <= t < b for a, b in plan["online"][v])
    out = []
    for v, t0 in members:
        for _ in range(5000):
            t = D.phantom_onset(rng, T)
            if visible(v, t) == visible(v, t0):
                break
        else:
            raise ValueError("no twin timing with the same visibility")
        out.append(t)
    return out


def rebuild_attacks(s: dict, seed: int, forced: str | None, twin: bool = False, flood_mode: str | None = None) -> None:
    """Replace every attack of a 3.0 design by the output of `realise`. `flood_mode` applies to the first group only."""
    T, fleet, plan = s["T_obs_s"], s["fleet"], s["plan"]
    if s["group"] == "S1":                                                                # 3.3: exactly one attack, so that two attacked vehicles never mean "unrelated" (Amendment 5)
        plan["independent_attacks"] = [i for i in plan["independent_attacks"] if i["attack"] == "I00"]
    groups = []                                                                          # (id, kind, family, [(vehicle, start)], record)
    for lc in plan["logical_campaigns"]:
        groups.append((lc["logical_campaign"], "campaign", lc["family"], [(m["vehicle"], m["start_s"]) for m in lc["members"] if m["burst"] == 0], lc))
    if twin:
        (gid, _, fam, members, lc), = groups
        lc["timing"].pop("offline_mid_attack", None)
        st = independent_starts(plan, members, T, seed)
        own_run = lc["command_s"] + common_duration(seed, gid) if lc.get("stop_command") else None                       # 3.4: the same durations as in the coordinated half
        twin_ends = [x + own_run - t0 for (_, t0), x in zip(members, st)] if own_run is not None else None
        rec = {"set": gid, "variant": "twin", "k": len(members), "family": fam, "public_tool": False, "matched_pair": plan["matched_pair"]["pair_id"]}
        groups, plan["logical_campaigns"], plan["lookalike_sets"] = [(gid, "set", fam, [(v, x) for (v, _), x in zip(members, st)], rec)], [], [rec]
    for ls in plan["lookalike_sets"] if not twin else []:
        groups.append((ls["set"], "set", ls["family"], [(i["vehicle"], i["start_s"]) for i in plan["independent_attacks"] if i["set"] == ls["set"]], ls))
    for i in plan["independent_attacks"]:
        if not i["set"]:
            groups.append((i["attack"], "single", i["family"], [(i["vehicle"], i["start_s"])], i))
    own = np.random.default_rng(derive_seed(seed, "v32/session"))
    if groups and s["group"] != "S1" and own.random() < LAW["unrelated_attack"]:          # an unrelated single attack can occur in any attacked session
        used = {v for g in groups for v, _ in g[3]}
        free = [v for v in fleet if v not in used]
        fam2 = str(own.choice([f for f in D.FAMILIES if f != groups[0][2]]))
        groups.append(("U00", "single", fam2, [(str(own.choice(free)), D.phantom_onset(own, T))], {"variant": "isolated"}))

    def seen(v, st):
        return st < T - 5.0 and any(a <= st + 5.0 and st < b - 5.0 for a, b in plan["online"][v])
    camps, atts, inds = [], [a for a in s["generator"]["attacks"] if a["type"] == "benign_event"], []
    for n, (gid, kind, fam, members, rec) in enumerate(groups):
        end = None
        if kind == "campaign" and rec.pop("stop_command", False):
            end = [rec["command_s"] + common_duration(seed, gid)] * len(members)
        elif twin and kind == "set":
            end = twin_ends
        elif kind == "set":
            c = np.random.default_rng(derive_seed(seed, f"v34/run/{gid}"))
            end = equal_run_time(c, members) if c.random() < LAW["equal_run_time"] else None
        info, units = realise(gid, members, fam, fleet, T, seed, s["split"], None if gid in ("U00", "I01") else forced, end, None if n else flood_mode)
        if sum(seen(u["vehicle"], u["start_s"]) for u in units if u["burst"] == 0) < min(2, len(members)):
            raise ValueError("fewer than two observable members")
        rec.pop("homogeneity", None), rec.pop("public_tool", None)
        rec.update({k: v for k, v in info.items() if k != "s6_pattern"})
        if kind == "campaign":
            rec["stop_command"], rec["homogeneity"] = end is not None, ""
            rec["timing"]["s6_pattern"] = info["s6_pattern"]
            dev = {"join_late": "join_late_members", "leave_early": "leave_early_member", "rolling": "offline_mid_attack"}.get(info["s6_pattern"])
            if dev:                                                                       # released truth names the deviating vehicles
                rec["timing"][dev] = sorted({u["vehicle"] for u in units if u["deviation"]})
            rec["members"], rec["generator_campaigns"] = [], []
            rec["ratio_level"] = info["ratio_level"] if info["ratio_level"] is not None else "mixed"
        elif kind == "set":
            rec.update(public_tool=False, member_pattern=info["s6_pattern"])
        for u in units:
            late = u["start_s"] >= T - .5
            if u["offline_s"] and u["offline_s"] < T - 1:
                plan["online"][u["vehicle"]] = [[a, min(b, u["offline_s"])] for a, b in plan["online"][u["vehicle"]] if a < u["offline_s"]]
            g = gid if u["burst"] == 0 else f"{gid}__b{u['burst'] + 1}"
            row = {k: u[k] for k in ("vehicle", "burst", "start_s", "duration_s", "ratio_level", "procedure_id", "deviation")}
            if late:
                row["beyond_horizon"] = True
            if kind == "campaign":
                rec["members"].append(row)
                c = next((c for c in camps if c["campaign_id"] == g), None)
                if not late:
                    if c is None:
                        c = {"campaign_id": g, "coordinated": False, "attack_type": fam, "start_s": rec["command_s"], "delay_pattern": "fixed", "relative_delays_s": [],
                             "targets": [], "durations_s": [], "params": {}, "vehicle_params": {}}
                        camps.append(c), rec["generator_campaigns"].append(g)
                    c["relative_delays_s"].append(D.r3(u["start_s"] - rec["command_s"])), c["targets"].append(u["vehicle"]), c["durations_s"].append(u["duration_s"])
                    c["vehicle_params"][u["vehicle"]] = u["params"]
                    c["coordinated"] = len(c["targets"]) >= 2
                continue
            j = [m for m, _ in members].index(u["vehicle"])
            iid = (f"{gid}{j:02d}" if kind == "set" else gid) + ("" if u["burst"] == 0 else f"__b{u['burst'] + 1}")
            inds.append({"attack": iid, "family": fam, "variant": rec.get("variant", "isolated"), "public_tool": False, "set": gid if kind == "set" else None, **row})
            if late:
                continue
            if s["group"] == "S1":
                p = dict(u["params"])
                if fam == "replay":
                    w = p.pop("window_relative_s")
                    p.update(window_s=[D.r3(u["start_s"] + w[0]), D.r3(u["start_s"] + w[1])])
                    p.pop("source_vehicle", None)                                         # 3.4: the attacked car itself, which is the default
                atts.append({"attack_id": iid, "type": fam, "vehicle": u["vehicle"], "start_s": u["start_s"], "duration_s": u["duration_s"], "params": p})
            else:
                camps.append({"campaign_id": iid, "coordinated": False, "attack_type": fam, "start_s": u["start_s"], "delay_pattern": "fixed", "relative_delays_s": [0.0],
                              "targets": [u["vehicle"]], "durations_s": [u["duration_s"]], "params": {}, "vehicle_params": {u["vehicle"]: u["params"]}})
    plan["independent_attacks"] = inds
    s["generator"] = {"campaigns": camps, "attacks": atts}


def group_size(spec: dict, N: int, seed: int) -> dict:
    """One law for the number of attacked vehicles. In S5 the campaign and the look-alike group TOGETHER follow it, which needs at least 4 vehicles;
    S2 sessions copy that minimum with the share S5 has among campaign sessions, so the number of attacked vehicles says nothing about coordination."""
    spec = dict(spec)
    g = spec["group"]
    if g[:2] in ("S2", "S3", "S4", "S5", "S6") and not spec.get("K"):
        ks = [k for k in LAW["sizes"] if k <= N // 2]
        zr = np.random.default_rng(derive_seed(seed, "v32/size"))
        k = int(zr.choice(ks))
        if g[:2] == "S2" and zr.random() < LAW["joint_size"]:
            few = int(zr.integers(2, 6))
            k = max(2, k - few) + few
        if g == "S5":
            rr = np.random.default_rng(derive_seed(seed, "fcs3/s5"))                      # the 3.0 code draws the look-alike size from this stream
            rr.random(), D.choice_p(rr, ["sep", "ovl", "cc"], [.4, .35, .25])
            k = max(2, k - int(rr.integers(2, 6)))
        spec["K"] = k
    return spec


# ------------------------------------------------------------------------------------------------ resolution
def drop_double_events(s: dict) -> None:
    """3.3: two scheduled polls can fall on the same clock time; a car must not send the same diagnostic requests twice (check V13)."""
    ev = s["plan"]["sync_events"]
    if len(ev) < 2:
        return
    busy = {x["vehicle"]: (x["start_s"], x["start_s"] + x["duration_s"], x["params"].get("kind")) for x in ev[0]["per_vehicle"]}
    for e in ev[1:]:
        if any(x["vehicle"] in busy and busy[x["vehicle"]][2] == x["params"].get("kind") and x["start_s"] < busy[x["vehicle"]][1] and busy[x["vehicle"]][0] < x["start_s"] + x["duration_s"]
               for x in e["per_vehicle"]):
            ev.remove(e)
            s["generator"]["attacks"] = [a for a in s["generator"]["attacks"] if not (a["type"] == "benign_event" and a["attack_id"].startswith(e["event_id"] + "_"))]


def resolve(spec: dict, seed: int, split: str = "pilot32", families: list[str] | None = None) -> dict:
    from src.can_generator import load_dbc
    if split in BENIGN_ONLY and not spec["group"].startswith("S0"):
        raise ValueError(f"{split} holds benign sessions only")
    if spec["group"] not in GROUPS:
        raise ValueError(f"group {spec['group']} not supported by generator 3.2")
    D.SEED_BASE.setdefault(split, SPLITS[split])
    spec = dict(spec)
    twin = spec.pop("twin", None)                                                         # None: ordinary session; False / True: coordinated / independent half of a pair
    if twin is not None and spec["group"] not in ("S3", "S4", "S6"):
        raise ValueError("only sessions with one campaign and nothing else have a twin")
    forced, net, flood_mode = spec.pop("s6_pattern", None), spec.pop("network", None), spec.pop("flood_mode", None)
    if flood_mode and flood_mode not in FLOOD_MODES:
        raise ValueError(f"unknown flooding mode {flood_mode}")
    if net and (net not in NETS or not allowed(split, "", net) or (split == "T3" and net not in PAR["split"]["held_out_networks"])):
        raise ValueError(f"network {net} not allowed in {split}")
    if (spec["group"] == "S6") != (forced in V.S6_PATTERNS):
        raise ValueError("an S6 session, and no other, needs its pattern")
    if forced == "rolling":
        spec.setdefault("topology", "tree")
    N = int(spec.get("N") or D.choice_p(np.random.default_rng(derive_seed(seed, "fcs3/N")), D.N_LEVELS, D.N_PROBS))
    with tables(split, families):
        if net:
            D.split_networks = lambda _: [net]
        s = D.resolve(group_size({**spec, "N": N}, N, seed), seed, split)
        combos = [(lc["family"], lc["timing"].get("topology")) for lc in s["plan"]["logical_campaigns"]]
        if not all(allowed(split, "", "", c) for c in combos) or (split == "T4" and combos and not any(list(c) in PAR["split"]["held_out_combinations"] for c in combos)):
            raise ValueError("attack combination not allowed in this split")
        distinct_instances(s, split, seed)
        if s["group"] == "S5" and s["plan"]["sync_events"] and np.random.default_rng(derive_seed(seed, "v32/event")).random() >= .5:     # S5 drew events twice as often
            s["plan"]["sync_events"] = []
            an = {a["anomaly_id"] for a in s["plan"]["anomalies"]}
            s["generator"]["attacks"] = [a for a in s["generator"]["attacks"] if a["type"] != "benign_event" or a["attack_id"] in an]
        drop_double_events(s)
        if twin is not None:
            pid = hashlib.sha256(f"v33|{seed}|pair".encode()).hexdigest()[:12]
            s["plan"]["matched_pair"] = {"pair_id": pid, "role": "independent" if twin else "coordinated"}
            s["session_id"] = hashlib.sha256(f"v34|{seed}|{'independent' if twin else 'coordinated'}".encode()).hexdigest()[:16]             # 3.4: the name says nothing
        rebuild_attacks(s, seed, session_pattern(spec, forced, seed), bool(twin), flood_mode)
        if twin:
            s["group"], s["scenario_id"] = "S2-twin", "S2"
        for name, p in list(s["instance_profiles"].items()):
            fam = name.split("__")[0]
            send = {m.name: (m.senders or ["ECU"])[0] for m in load_dbc(ROOT / RAW32[fam]["dbc"]).messages}
            s["instance_profiles"][name] = correct_instance(name, p, fam, send)
    s = D.plain(s)
    s["spec"] = {**spec, **({"twin": twin} if twin is not None else {}), **({"s6_pattern": forced} if forced else {}), **({"network": net} if net else {}), **({"flood_mode": flood_mode} if flood_mode else {}), **({"families": families} if families else {})}
    s.update(level=4, split=split, network_dir=NETDIR, route=dict(PAR["route"]), mobility={"driver_model": PAR["mobility"], "pedal": V.PAR["pedal"]},
             profiles_files=["config/v31/profiles.yaml", "config/v32/comprehensive.yaml"] if COMP else ["config/v31/profiles.yaml"])
    return s


PILOT3 = [dict(group="S0-plain"), dict(group="S1", family="flooding"), dict(group="S2-cc", family="fuzzy"), dict(group="S3", family="replay"), dict(group="S5", family="malfunction"),
          dict(group="S6", family="flooding", s6_pattern="join_late")]


def pilot3(kind: str, split: str = "pilot32") -> list[dict]:
    """Six 20-car sessions, one per network. kind 'comprehensive' or 'lightweight'; a seed must be feasible for both, so that the pairs stay matched."""
    fams = {"comprehensive": list(COUNTERPART), "lightweight": list(COUNTERPART.values())}
    out = []
    for i, (sp, net) in enumerate(zip(PILOT3, NETS)):
        for k in range(40):
            seed = SPLITS[split] + 100 * (i + 1) + k
            try:
                both = {f: resolve({**sp, "N": 20, "network": net}, seed, split, v) for f, v in fams.items()}
            except ValueError:
                continue
            for f, s in both.items():
                s["session_id"] = s["session_id"][:15] + {"comprehensive": "c", "lightweight": "a"}[f]
            out.append(both[kind])
            break
        else:
            raise RuntimeError(f"no feasible seed for {sp}")
    return out


SMALL = {"trainB": ["S0-plain"] * 8 + ["S0-sync"] * 4, "validationB": ["S0-plain"] * 2 + ["S0-sync"] * 2,
         "trainA": ["S0-plain", "S0-sync", "S1", "S1", "S2-sep", "S2-ovl", "S3", "S3", "S4", "S4", "S5", "S6"] * 2, "validationA": ["S0-plain", "S1", "S2-sep", "S3", "S4", "S5"],
         "T1": ["S0-plain", "S0-sync", "S1", "S1", "S2-sep", "S2-ovl", "S3", "S3", "S4", "S4", "S5", "S6"], "T2": ["S0-plain", "S1", "S2-sep", "S2-cc", "S3", "S3", "S4", "S5"],
         "T3": ["S0-plain", "S1", "S2-sep", "S2-cc", "S3", "S3", "S4", "S5"]}


SMALL_COMP = {"trainB": ["S0-plain"] * 3 + ["S0-sync"], "validationB": ["S0-plain", "S0-sync"], "trainA": ["S0-plain", "S1", "S1", "S2-sep", "S2-ovl", "S3", "S3", "S4", "S4", "S5", "S6", "S1"],
              "validationA": ["S0-plain", "S1", "S2-sep", "S3", "S4"], "T1": ["S0-plain", "S1", "S2-sep", "S2-ovl", "S3", "S4", "S5", "S6"], "T3": ["S0-plain", "S1", "S2-cc", "S3", "S4"]}


def balanced_modes(name: str):
    """Endless sequence of flooding modes: each block of four holds every mode once, in random order, so a mode says nothing about the scenario."""
    rng = np.random.default_rng(derive_seed(0, f"v35/balance/{name}"))
    while True:
        yield from (FLOOD_MODES[i] for i in rng.permutation(len(FLOOD_MODES)))


def add_twins(out: list[dict], n: int, k: int, N: int | None, families: list[str] | None = None) -> list[dict]:
    """Append n twin pairs (split T5), families of attack and S3 / S4 in turn. A pair whose specific attack content is already used in another split is skipped."""
    used = set().union(*(recipes_of(s) for s in out if s["split"] != "T5"))
    modes = balanced_modes("T5")
    for i in range(n):
        fam = D.FAMILIES[(i // 2) % 4]
        fm = {"flood_mode": next(modes)} if fam == "flooding" else {}
        for _ in range(400):
            k += 1
            try:
                pair = twins({"group": ("S3", "S4")[i % 2], "family": fam, **fm, **({"N": N} if N else {})}, k, "T5", families)
            except ValueError:
                continue
            if not used & set().union(*map(recipes_of, pair)):
                out += pair
                break
        else:
            raise RuntimeError("no feasible seed for a twin")
    return out


def small_benchmark(comprehensive: bool = False) -> list[dict]:
    """Small 20-car version of the split design for the baseline experiments (3.3). Seeds lie in the last tenth of each split's range, which the full
    matrix does not reach, so nothing here can reappear in a later release. T5: twins."""
    plan = {}
    for split, groups in (SMALL_COMP if comprehensive else SMALL).items():
        n, rows = 0, []
        for g in groups:
            x = {"group": g, "N": 20}
            if not g.startswith("S0"):
                x["family"], n = D.FAMILIES[n % 4], n + 1
            if g == "S6":
                x["s6_pattern"] = V.S6_PATTERNS[n % 4]
            rows.append(x)
        plan[split] = rows
    if comprehensive:                                                                     # the accepted profile only; one family, so no unseen-family set
        fam = ["comprehensive_TL"]
        return add_twins(build_matrix(plan, {k: fam for k in plan}, start=95_000), 4, SPLITS["T5"] + 95_000, 20, fam)
    plan["T4"] = [{"group": "S4", "family": f, "topology": t, "N": 20} for f, t in PAR["split"]["held_out_combinations"] for _ in range(2)] + [{"group": "S0-plain", "N": 20}] * 2
    return add_twins(build_matrix(plan, start=90_000), 8, SPLITS["T5"] + 90_000, 20)


def twins(spec: dict, seed: int, split: str = "pilot33", families: list[str] | None = None) -> list[dict]:
    """Coordinated session and its independent twin."""
    return [resolve({**spec, "twin": t}, seed, split, families) for t in (False, True)]


def build_matrix(plan: dict[str, list[dict]], families: dict[str, list[str]] | None = None, start: int = 0) -> list[dict]:
    """All sessions of all splits. A seed whose design is infeasible is skipped. Recipe content used by one split is withheld from the others."""
    out = []
    TAKEN.clear()
    try:
        for split, specs in plan.items():
            i, modes = start, balanced_modes(split)
            for sp in specs:
                if sp.get("family") == "flooding" and "flood_mode" not in sp:
                    sp = {**sp, "flood_mode": next(modes)}
                for _ in range(400):
                    seed = SPLITS[split] + i
                    i += 1
                    try:
                        s = resolve(sp, seed, split, (families or {}).get(split))
                        break
                    except ValueError:
                        continue
                else:
                    raise RuntimeError(f"no feasible seed for {sp} in {split}")
                TAKEN.update(dict.fromkeys(recipes_of(s), split))
                out.append(s)
    finally:
        TAKEN.clear()
    return out
