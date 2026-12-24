"""Generator 3.2: roads and routes, driver, engine, comprehensive profiles, splits, matched pairs and physical limits (Protocol Amendment 4)."""
import copy
import csv
import inspect
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import v31_design as V                                                   # noqa: E402
import v31_run                                                           # noqa: E402
import v31_verify                                                        # noqa: E402
import v32_design as W                                                   # noqa: E402
import v32_make_profiles as K                                            # noqa: E402
from src import route_generator_v32 as RG                                # noqa: E402
from src.can_generator import VehicleCanGenerator, load_dbc              # noqa: E402
from src.config import _load_profiles                                    # noqa: E402
from src.sumo_controller import VehicleState                             # noqa: E402
from src.v31_model import VehicleModel31                                 # noqa: E402

TL_DBC = "fcd741a8ad9506804595696fb25ccb28d6697df092e6d3b6b562bedee069c2d5"                    # commit 181a1a9
TL_YAML = "702b3c6e1f1f3d445ae36e42b9ed8af143d4c404aaa0abe331a87b8b22dd980a"
SYNC_SEED = 5390003
PAIRS = {k: W.pilot3(k) for k in ("comprehensive", "lightweight")}


def feasible(spec, split, n=1, start=0, **kw):
    out = []
    for k in range(start, start + 300):
        try:
            out.append(W.resolve(spec, W.SPLITS[split] + k, split, **kw))
        except ValueError:
            continue
        if len(out) == n:
            return out
    raise AssertionError("no feasible seed")


# --- roads and routes
def test_networks_are_reproducible(tmp_path):
    N = W.PAR["network_signals"]
    r = subprocess.run([sys.executable, "-B", "scripts/v32_networks.py", str(tmp_path), "--signals", str(N["share"]), "--allway", str(N["all_way_stops"]), "--tls", N["type"], "--cycle", str(N["cycle_s"]), "--round-corners"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    strip = lambda p: [x for x in p.read_text().splitlines() if "<!--" not in x and "generated on" not in x and "output-file" not in x and "value=" not in x]
    assert len(W.NETS) == 6
    for n, p in W.NETS.items():
        assert strip(p) == strip(tmp_path / n), n


def test_routes_follow_connected_roads_and_depend_on_the_seed():
    p = next(iter(W.NETS.values()))
    ids = [f"vehicle_{i:03d}" for i in range(1, 21)]
    a, b, c = (RG.generate(p, ids, s, 120.0, .18) for s in (5, 5, 6))
    assert repr(a) == repr(b) != repr(c)


def test_every_session_has_room_for_its_fleet():
    assert min(W.NET_CAP.values()) >= 100


# --- engine

def test_engine_speed_is_zero_or_running():
    from src.mobility31 import DrivenState
    fam = "profile_A"
    s = feasible({"group": "S0-plain", "N": 20}, "pilot32")[0]
    name = next(n for n in s["instance_profiles"] if n.startswith(fam))
    p = copy.deepcopy(s["instance_profiles"][name]["powertrain"])
    assert p["model"] == "v31" and p["transmission"] in ("cvt", "stepped")
    f = inspect.signature(DrivenState).parameters
    m = VehicleModel31(p, s["instance_profiles"][name]["chassis"], 1)
    base = {k: 0.0 for k in f if f[k].default is inspect.Parameter.empty}
    r = []
    for i in range(6000):
        v = 12.0 * (i % 2000 > 700)
        kw = {**base, "vehicle_id": "x", "sim_time_ns": i * 10**7, "speed_mps": v}
        r.append(m.quantities(DrivenState(**{k: kw[k] for k in kw if k in f}))["engine_rpm"])
    r = np.array(r)
    assert ((r == 0) | ((r >= 400) & (r <= 7000))).all()


def test_a_recording_that_begins_at_speed_starts_in_the_right_gear():
    """Found in the 3.3 benchmark set: first gear at 100 km/h gave 10,000 rpm."""
    from src.mobility31 import DrivenState
    f = inspect.signature(DrivenState).parameters
    n = 0
    for s in feasible({"group": "S0-plain", "N": 20}, "pilot33", 3, 60_000):
        for p in s["instance_profiles"].values():
            for v in (3.0, 15.0, 33.0):
                m = VehicleModel31(p["powertrain"], p["chassis"], 1)
                kw = {k: 0.0 for k in f if f[k].default is inspect.Parameter.empty}
                r = [m.quantities(DrivenState(**{**kw, "vehicle_id": "x", "sim_time_ns": i * 10**7, "speed_mps": v, "pedal_pct": 15.0}))["engine_rpm"] for i in range(500)]
                assert max(r) <= 7000, (p["powertrain"]["transmission"], v, max(r))
                n += p["powertrain"]["transmission"] == "stepped"
    assert n > 20


def test_one_car_never_sends_the_same_scheduled_poll_twice():
    s = next(x for x in W.small_benchmark() if x["group"] == "S0-sync" and x["seed"] == SYNC_SEED)
    assert len(s["plan"]["sync_events"]) == 1 and not any(a["attack_id"].startswith("E1_") for a in s["generator"]["attacks"])


# --- comprehensive profiles
def test_comprehensive_profiles_are_reproducible():
    files = [ROOT / "config/v32/comprehensive.yaml", ROOT / "config/v32/message_catalogue.csv", *sorted((ROOT / "dbc").glob("v32_*.dbc"))]
    before = [f.read_bytes() for f in files]
    K.build()
    assert before == [f.read_bytes() for f in files] and len(files) == 4


def test_message_count_follows_the_skeleton():
    for tag in ("TL", "HL"):
        want = sum(r["cars"] >= K.MIN_CARS for r in K.rows(tag).values())
        assert len(W.RAW32[f"comprehensive_{tag}"]["messages"]) == want + (tag in K.ON_DEMAND)


def test_skeleton_files_hold_no_identifier_or_payload():
    for tag in ("TL", "HL"):
        head = next(csv.reader(open(ROOT / f"config/v32/skeleton_{tag}.csv")))
        assert not {"id", "can_id", "data", "payload", "key", "device"} & set(head)


def test_every_message_is_labelled_and_filler_has_no_meaning():
    C = list(csv.DictReader(open(ROOT / "config/v32/message_catalogue.csv")))
    assert {c["label"] for c in C} == {"simulated", "rule_based", "structure_only", "constant"}
    assert all(c["meaning"] == "none" and not c["functions"] for c in C if c["label"] in ("structure_only", "constant"))
    assert len(C) == sum(len(W.RAW32[f]["messages"]) for f in W.COMP)


def test_equipment_varies_between_vehicles_but_roles_are_always_fitted():
    s = PAIRS["comprehensive"][0]
    n = set()
    for p in s["instance_profiles"].values():
        names = {m["name"] for m in p["messages"]}
        n.add(len(names))
        assert {m for m, _ in p["roles"].values()} <= names
    assert len(n) > 2


def run_vehicle(name, p, seconds=20):
    from src.mobility31 import DrivenState
    g = VehicleCanGenerator("v", "vcan0", _load_profiles({name: p}, ROOT)[name], 0, 0.0, 1, 1)
    f = inspect.signature(DrivenState).parameters
    base = {k: 0.0 for k in f if f[k].default is inspect.Parameter.empty}
    out = []
    for i in range(seconds * 100):
        kw = {**base, "vehicle_id": "v", "sim_time_ns": i * 10**7, "speed_mps": 10 + 3 * np.sin(i / 200)}
        out += g.frames_for_step(DrivenState(**{k: kw[k] for k in kw if k in f}), 10**7)
    return out


def test_constant_messages_stay_constant_and_counters_run():
    C = {c["message"]: c for c in csv.DictReader(open(ROOT / "config/v32/message_catalogue.csv"))}
    for fam in W.COMP:
        name, p = next((n, p) for n, p in PAIRS["comprehensive"][0]["instance_profiles"].items() if n.startswith(fam))
        F, db = run_vehicle(name, p), load_dbc(ROOT / W.RAW32[fam]["dbc"])
        by = {}
        for x in F:
            by.setdefault(x.message, []).append(x.data)
        for m, d in by.items():
            c = C[m]
            if c["label"] == "constant" and not int(c["counter_bits"]):
                assert len(set(d)) == 1, m
            if int(c["counter_bits"]):
                v = [db.get_message_by_name(m).decode(x)[f"{m}_Counter"] for x in d]
                assert all((b - a) % 2 ** int(c["counter_bits"]) == 1 for a, b in zip(v, v[1:])), m


# --- matched pairs
def test_pairs_differ_only_in_the_profile():
    for a, b in zip(*PAIRS.values()):
        assert (a["seed"], a["network"], a["T_obs_s"], a["plan"]["online"]) == (b["seed"], b["network"], b["T_obs_s"], b["plan"]["online"])
        f = lambda s: [(c["attack_type"], c["start_s"], c["targets"], c["relative_delays_s"], c["durations_s"]) for c in s["generator"]["campaigns"]]
        assert f(a) == f(b)
        for v, fam in a["fleet"].items():
            assert W.COUNTERPART[fam] == b["fleet"][v]
            assert a["instance_profiles"][a["instances"][v]]["powertrain"] == b["instance_profiles"][b["instances"][v]]["powertrain"]


# --- coordination must not change how an attack is made
def test_realise_is_not_told_whether_the_group_is_coordinated():
    assert not {"coordinated", "kind", "group", "campaign"} & set(inspect.signature(W.realise).parameters)


def test_s6_needs_a_pattern_and_unknown_groups_are_refused():
    for bad in ({"group": "S6", "N": 20}, {"group": "S3", "N": 20, "s6_pattern": "rolling"}, {"group": "S0", "N": 20}, {"group": "LH", "N": 20}):
        with pytest.raises(ValueError):
            W.resolve(bad, 5_000_001)


@pytest.mark.parametrize("pat,key", [("join_late", "join_late_members"), ("leave_early", "leave_early_member"), ("rolling", "offline_mid_attack")])
def test_truth_names_the_deviating_vehicles(pat, key):
    """Found in Pilot 3 by the independent release check."""
    s = feasible({"group": "S6", "N": 20, "s6_pattern": pat}, "pilot32", 1, 900)[0]
    lc = s["plan"]["logical_campaigns"][0]
    assert lc["timing"][key] and set(lc["timing"][key]) == {m["vehicle"] for m in lc["members"] if m["deviation"]}


# --- 3.3: twins, attack counts, targets
def attacks_of(s):
    U = [m for lc in s["plan"]["logical_campaigns"] for m in lc["members"]] + s["plan"]["independent_attacks"]
    return sorted((u["vehicle"], u["burst"], u["procedure_id"], u["ratio_level"]) for u in U), sorted((u["vehicle"], u["start_s"]) for u in U)


def test_twins_differ_only_in_timing():
    n = 0
    for k in range(40):
        try:
            a, b = W.twins({"group": ("S3", "S4")[k % 2], "N": 20}, W.SPLITS["pilot33"] + 50_000 + k)
        except ValueError:
            continue
        (x, tx), (y, ty) = attacks_of(a), attacks_of(b)
        assert x == y and tx != ty
        assert (a["fleet"], a["instances"], a["seed"], a["network"], a["T_obs_s"]) == (b["fleet"], b["instances"], b["seed"], b["network"], b["T_obs_s"])
        assert a["plan"]["logical_campaigns"] and not b["plan"]["logical_campaigns"] and not any(c["coordinated"] for c in b["generator"]["campaigns"])
        assert a["plan"]["matched_pair"]["pair_id"] == b["plan"]["matched_pair"]["pair_id"] and a["session_id"] != b["session_id"]
        n += 1
    assert n > 20
    with pytest.raises(ValueError):
        W.resolve({"group": "S5", "N": 20, "twin": True}, W.SPLITS["pilot33"])


def test_single_attack_sessions_have_one_attacked_vehicle():
    for s in feasible({"group": "S1", "N": 20}, "pilot33", 12, 51_000):
        assert len({i["vehicle"] for i in s["plan"]["independent_attacks"]}) == 1


def test_payload_fuzzing_may_hit_any_message_of_a_comprehensive_car():
    rng, hit = np.random.default_rng(1), set()
    with W.tables("pilot33", None):
        always = {W.F2.frame_id("comprehensive_TL", m["name"]) for m in W.RAW32["comprehensive_TL"]["messages"] if m.get("fit_p", 1.0) >= 1.0}
        for _ in range(3000):
            p = W.D.sample_procedure("fuzzy", rng)
            if p["params"]["mode"] == "payload":
                t = W.observed_target(p, "comprehensive_TL")
                assert t == W.observed_target(p, "comprehensive_TL")
                hit.add(t)
    assert None in hit and len(hit) > 20 and hit - {None} <= always


# --- 3.3: driving
def test_heading_follows_a_jump_within_the_turning_circle():
    from src.mobility31 import follow_heading
    v, ang = np.full(400, 5.7), np.r_[np.zeros(100), np.full(300, np.pi / 2)]
    out, n = follow_heading(ang, v, .01, 5.0, 7.0)
    assert n > 0 and np.abs(np.diff(out)).max() <= min(5.7 / 5, 7 / 5.7) * .01 + 1e-9 and abs(out[-1] - np.pi / 2) < 1e-9
    same, k = follow_heading(np.linspace(0, .5, 400), v, .01, 5.0, 7.0)
    assert k == 0 and (same == np.linspace(0, .5, 400)).all()


def test_slowdowns_are_smooth_and_only_start_while_moving():
    from src.mobility31 import Slowdowns
    s = Slowdowns(dict(per_min=20.0, depth=.2, length_s=6.0), 3)
    f = [s.factors(i * .5, .5, {"a": True, "b": False}) for i in range(600)]
    a = np.array([x.get("a", 1.0) for x in f])
    assert not any("b" in x for x in f) and .35 < a.min() < .95 and a.max() == 1.0 and np.abs(np.diff(a)).max() < .5


def test_the_accepted_toyota_like_profile_is_frozen():
    """Accepted in Stage 2. Since then only the number of changing filler bits was added (Amendment 10): without it the profile is the same, byte for byte."""
    import hashlib
    import re
    assert hashlib.sha256((ROOT / "dbc/v32_comprehensive_tl.dbc").read_bytes()).hexdigest() == TL_DBC
    assert hashlib.sha256(re.sub(r'"((?:ctx:[^:"]+)|(?:code:[^:"]+:\d+)):[\d.]+"', r'"\1"', json.dumps(W.RAW32["comprehensive_TL"], sort_keys=True)).encode()).hexdigest() == TL_YAML


# --- 3.4
def test_filler_values_change_about_as_many_bits_as_asked():
    from src.v32_structure import code_bits, next_code, next_value
    rng = np.random.default_rng(0)
    for f in (2, 4, 6):                                                  # the target keeps moving, as while driving
        raw, n, tgt = 30000, [], 20000
        for i in range(4000):
            tgt = int(32767 + 32000 * np.sin(i / 60))
            new = next_value(rng, raw, tgt, f, 65535)
            assert 0 <= new <= 65535 and new != raw or raw == tgt
            n.append((new ^ raw).bit_count())
            raw = new
        assert abs(np.mean(n) - f) < 1.0, (f, np.mean(n))
    assert {(code_bits("x", k, 16, 3) ^ code_bits("x", k + 1, 16, 3)).bit_count() for k in range(5)} == {3}
    s, seen = None, set()
    for _ in range(500):
        s = next_code(rng, s, 5)
        seen.add(s)
    assert seen == set(range(5))


def test_slowdowns_only_begin_on_town_roads():
    src = inspect.getsource(__import__("src.mobility31", fromlist=["x"]).MobilityV31.start)
    assert W.PAR["mobility"]["slowdowns"]["below_limit_kmh"] == 60 and "top is None or town(s)" in src


def durations(s):
    return sorted((m["vehicle"], m["burst"], m["duration_s"]) for x in ([m for lc in s["plan"]["logical_campaigns"] for m in lc["members"]], s["plan"]["independent_attacks"]) for m in x)


def test_twins_have_equal_durations_also_with_a_common_stop_and_neutral_names():
    stop = close = total = 0
    last = []
    for k in range(90):
        try:
            a, b = W.twins({"group": "S3", "N": 20, "family": ("flooding", "fuzzy", "malfunction")[k % 3]}, W.SPLITS["pilot33"] + 60_000 + k)
        except ValueError:
            continue
        last += [(a["session_id"][-1], b["session_id"][-1])]
        if not a["plan"]["logical_campaigns"][0]["stop_command"]:
            continue
        stop += 1
        for x, y in zip(durations(a), durations(b)):
            total += 1
            close += x[:2] == y[:2] and abs(x[2] - y[2]) < .002
        ends = [m["start_s"] + m["duration_s"] for m in b["plan"]["independent_attacks"] if m["burst"] == 0]
        assert max(ends) - min(ends) > .5
    assert stop > 8 and close / total > .95 and len({x for x, _ in last}) > 6 and len({y for _, y in last}) > 6


def test_a_twin_never_repeats_attack_content_of_another_split():
    first = W.add_twins([], 1, W.SPLITS["T5"] + 70_000, 20)
    content = W.recipes_of(first[0])
    k = 0
    while not content:                                                                    # generic contents may repeat
        k += 1
        first = W.add_twins([], 1, W.SPLITS["T5"] + 70_000 + 50 * k, 20)
        content = W.recipes_of(first[0])
    other = {**first[0], "split": "trainA"}
    again = W.add_twins([other], 1, W.SPLITS["T5"] + 70_000 + 50 * k, 20)[1:]
    assert len(again) == 2 and not W.recipes_of(again[0]) & content and again[0]["seed"] != first[0]["seed"]


def test_replay_truth_names_no_internal_vehicle():
    for s in feasible({"group": "S1", "N": 20, "family": "replay"}, "pilot33", 4, 61_000):
        assert "vehicle_0" not in json.dumps([a["params"] for a in s["generator"]["attacks"] if a["type"] == "replay"])


# --- splits
@pytest.fixture(scope="module")
def small():
    plan = {"trainB": [{"group": "S0-plain", "N": 20}] * 2, "trainA": [{"group": "S3", "N": 20}] * 2, "validationA": [{"group": "S3", "N": 20}], "T1": [{"group": "S3", "N": 20}, {"group": "S1", "N": 20}],
            "T3": [{"group": "S3", "N": 20}]}
    return W.build_matrix(plan)


def test_small_matrix_is_isolated(small):
    assert W.check_split(small) == []


def test_each_leak_is_reported(small):
    i = {s["split"]: k for k, s in enumerate(small)}

    def bad(fn):
        S = copy.deepcopy(small)
        fn(S)
        return " | ".join(W.check_split(S))
    assert "seed" in bad(lambda S: S[i["T1"]].update(seed=S[i["trainA"]]["seed"]))
    assert "instance" in bad(lambda S: S[i["T1"]]["instances"].update({next(iter(S[i["T1"]]["instances"])): next(iter(S[i["trainA"]]["instances"].values()))}))
    assert "held-out network" in bad(lambda S: S[i["trainA"]].update(network="U3_mixed_town.net.xml"))
    assert "held-out family" in bad(lambda S: S[i["trainA"]]["fleet"].update({next(iter(S[i["trainA"]]["fleet"])): "profile_E"}))
    assert "attack in benign-only" in bad(lambda S: S[i["trainB"]].update(generator=S[i["trainA"]]["generator"]))

    def recipe(S):
        for k in ("trainA", "T1"):
            S[i[k]]["plan"]["logical_campaigns"] = [{"family": "flooding", "timing": {}, "members": [{"procedure_id": "Cabc"}]}]
            S[i[k]]["group"] = "S3"
    assert "recipe Cabc" in bad(recipe)


def test_benign_track_refuses_attacks():
    with pytest.raises(ValueError):
        W.resolve({"group": "S3", "N": 20}, W.SPLITS["trainB"], "trainB")


# --- one short session from end to end
@pytest.fixture(scope="module")
def release(tmp_path_factory):
    s = next(x for x in feasible({"group": "S3", "N": 20, "family": "malfunction"}, "pilot32", 12, 5000, families=list(W.COUNTERPART.values())) if x["T_obs_s"] < 240)
    out = tmp_path_factory.mktemp("v32")
    r = v31_run.run(s, str(out))
    assert r["status"] == "ok", r
    from src import v31_release
    v31_release.write_index(out / "release", [s])
    return out, s


def test_session_passes_every_check(release):
    out, s = release
    assert not any(v31_verify.check_release(out / "release").values())
    ids = {c["id"]: c["status"] for c in json.loads((out / "work/validation" / s["session_id"] / "validation_report.json").read_text())["checks"]}
    assert {ids[k] for k in ("V31", "V32", "V33", "V34", "V35")} == {"PASS"}


def test_checker_still_finds_planted_faults(release, tmp_path):
    import shutil
    import pandas as pd
    out, s = release
    sid = s["session_id"]

    def fails(change):
        d = tmp_path / str(len(list(tmp_path.iterdir())))
        shutil.copytree(out / "release", d)
        change(d / "truth" / sid)
        return " ".join(v31_verify.check_session(d, sid))

    def clock(t):
        A = pd.read_csv(t / "attacks.csv", keep_default_na=False)
        A["start_local_ns"] = [int(x) + 10**8 if x != "" else x for x in A.start_local_ns]
        A.to_csv(t / "attacks.csv", index=False)

    def offline(t):
        V_ = pd.read_csv(t / "vehicles.csv", keep_default_na=False)
        V_["online"] = "[]"
        V_.to_csv(t / "vehicles.csv", index=False)
    assert fails(lambda t: None) == ""
    assert "F3" in fails(clock)
    assert "released while offline" in fails(offline)


def test_checker_finds_forged_replay_but_accepts_sources_sent_offline(tmp_path):
    import pandas as pd
    import pyarrow as pa
    s = next(x for x in feasible({"group": "S3", "N": 20, "family": "replay"}, "pilot32", 12, 5000, families=list(W.COUNTERPART.values())) if x["T_obs_s"] < 240)
    r = v31_run.run(s, str(tmp_path))
    assert r["status"] == "ok", r
    R, sid = tmp_path / "release", s["session_id"]
    assert v31_verify.check_session(R, sid) == []
    A = pd.read_csv(R / "truth" / sid / "attacks.csv", keep_default_na=False)
    a = A[(A.family == "replay") & (A.status == "observed")].sort_values("frames_released").iloc[-1]
    path = R / "observable" / sid / f"{a.vehicle}.parquet"
    T = pq.read_table(path)
    L = pq.read_table(R / "labels" / sid / f"{a.vehicle}.parquet").to_pandas()
    rows = [i for i, x in enumerate(L.attack) if x == a.attack]

    def verdict(forge):
        d = T["data"].to_pylist()
        for i in rows[-max(1, len(rows) // 5):] if forge else ():
            d[i] = d[i][:-1] + bytes([d[i][-1] ^ 0x5A])
        pq.write_table(T.set_column(T.schema.get_field_index("data"), "data", pa.array(d, T.schema.field("data").type)), path)
        return " ".join(v31_verify.check_session(R, sid))
    assert f"F2 {a.attack}" in verdict(True)
    assert verdict(False) == ""
    # unseen originals are accepted only when the car was offline while they were sent
    V_ = pd.read_csv(R / "truth" / sid / "vehicles.csv", keep_default_na=False)
    V_.loc[V_.vehicle == a.vehicle, "online"] = json.dumps([[float(a.start_s) - 0.01, 1e6]])
    V_.to_csv(R / "truth" / sid / "vehicles.csv", index=False)
    assert f"F2 {a.attack}" not in verdict(True)


def test_warm_up_and_background_traffic_are_not_released(release):
    out, s = release
    V_ = list(csv.DictReader(open(out / "release/truth" / s["session_id"] / "vehicles.csv")))
    assert len(V_) == 20
    for f in (out / "release/labels" / s["session_id"]).glob("*.parquet"):
        t = pq.read_table(f, columns=["sim_time_ns"])["sim_time_ns"].to_pylist()
        assert min(t) >= 0 and max(t) <= (s["T_obs_s"] + 1) * 1e9


def test_physical_limits_can_fail():
    from src.validator import __file__ as f
    x = open(f).read()
    for k, lim in (("V33", "<= 9.0"), ("V34", "<= 3.0"), ("V35", "400 <=")):
        line = x[x.index(f'"{k}"'):][:400]
        assert lim in line, k


# --- generator 3.1 is unchanged
def test_31_levels_unchanged():
    ref = yaml.safe_load((ROOT / "tests/reference/v31_design_hashes.yaml").read_text())
    import hashlib
    for lv, want in ref.items():
        assert hashlib.sha256(json.dumps(V.pilot2(int(lv)), sort_keys=True, default=str).encode()).hexdigest() == want, lv


# --- 3.5 (Amendment 11): four kinds of flooding identifier
def _floods(s):
    g = s["generator"]
    for c in g["campaigns"]:
        if c["attack_type"] == "flooding":
            yield from ((c["campaign_id"].split("__")[0], v, p) for v, p in c["vehicle_params"].items())
    for a in g["attacks"]:
        if a["type"] == "flooding":
            yield a["attack_id"].split("__")[0], a["vehicle"], a["params"]


@pytest.mark.parametrize("mode", W.FLOOD_MODES)
def test_flooding_identifier_follows_its_mode(mode):
    for fams in (None, ["comprehensive_TL"]):
        s = None
        for k in range(60):
            try:
                s = W.resolve({"group": "S3", "N": 20, "family": "flooding", "flood_mode": mode}, W.SPLITS["pilot33"] + 70_000 + k, "pilot33", fams)
                break
            except ValueError:
                continue
        rows = [x for x in _floods(s) if not x[0].startswith("U")]
        assert rows
        with W.tables("pilot33", fams):
            for _, v, p in rows:
                own = {W.F2.frame_id(s["fleet"][v], m.name) for m in W.PROF32[s["fleet"][v]].messages}
                assert p["id_mode"] == mode and "target" not in p and bool(p.get("id_in_use")) == mode.startswith("own")
                assert {"zero": p["can_id"] == 0, "unused": 0 < p["can_id"] < min(own), "own_highest": p["can_id"] == min(own),
                        "own_target": p["can_id"] in own - {min(own)}}[mode]


def test_flooding_modes_are_balanced_and_shared_by_twins():
    import itertools
    m = list(itertools.islice(W.balanced_modes("x"), 40))
    assert all(set(m[i:i + 4]) == set(W.FLOOD_MODES) for i in range(0, 40, 4))
    for k in range(60):
        try:
            a, b = W.twins({"group": "S3", "N": 20, "family": "flooding"}, W.SPLITS["pilot33"] + 71_000 + k)
            break
        except ValueError:
            continue
    ids = lambda s: sorted((v, p["id_mode"], p["can_id"], str(p["payload"])) for g, v, p in _floods(s))  # noqa: E731
    assert ids(a) == ids(b)


def test_specific_flooding_content_is_told_apart_by_mode():
    p = {"family": "flooding", "params": {"can_id": 5, "dlc": 8, "payload": "AA" * 8, "rate_hz": 400}}
    c = [W.content(W.flood_identifier(p, m)) for m in W.FLOOD_MODES]
    assert len(set(c)) == 4
    q = {**p, "params": {**p["params"], "can_id": 9}}
    assert W.content(W.flood_identifier(q, "zero")) == c[W.FLOOD_MODES.index("zero")]          # the same frames are the same content, whatever was sampled
