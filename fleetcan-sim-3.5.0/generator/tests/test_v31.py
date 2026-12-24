"""Generator 3.1 corrections. Every test names the defect it covers (verification/stage0/06_defect_register.csv).
Tests marked `on30` also assert that the 3.0 behaviour FAILS the same check, so a test that cannot fail is noticed."""
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import fcs3_design as D                                                  # noqa: E402
import v31_design as V                                                   # noqa: E402
import v31_run                                                           # noqa: E402
import v31_verify                                                        # noqa: E402
from src import mobility31 as M                                          # noqa: E402
from src.can_generator import SyntheticVehicleModel, VehicleCanGenerator, load_dbc      # noqa: E402
from src.config import _load_profiles                                    # noqa: E402
from src.sumo_controller import VehicleState                             # noqa: E402
from src.v31_model import checksum, seal, set_bits                       # noqa: E402

PED = V.PAR["pedal"]


def drive(v, dt=0.01):
    t = np.arange(len(v)) * dt
    return t, v, np.gradient(v, dt)


def smooth_stop():
    """0 to 50 km/h, cruise, gentle stop, standstill."""
    t = np.arange(0, 60, 0.01)
    return drive(np.interp(t, [0, 10, 30, 40, 60], [0, 13.9, 13.9, 0, 0]))


# --- D1, D3: pedals
def test_no_flicker_on_noisy_drive_on30():
    rng = np.random.default_rng(0)
    t = np.arange(0, 60, 0.01)
    v = 13.9 + np.cumsum(rng.normal(0, 0.005, len(t)))                   # 0.5 m/s2 noise redrawn every 10 ms
    a = np.gradient(v, 0.01)
    old = np.abs(np.diff((a < -0.3).astype(int))).sum()
    new = np.abs(np.diff(M.PedalModel(PED, np.random.default_rng(1)).run(t, v, a)["brake_active"])).sum()
    assert old > 200 and new <= 4


def test_pedal_states_on30():
    t, v, a = smooth_stop()
    q = M.PedalModel({**PED, "stop_brake_p": 1.0, "hold_throughout_p": 1.0}, np.random.default_rng(1)).run(t, v, a)
    b, g = q["brake_active"] > 0, q["pedal_pct"] > 0
    assert b[4500:].all() and not g[4500:].any()                         # stationary: brake held
    assert not (b & g).any()                                             # never both pedals
    i = np.flatnonzero(b)[0]
    assert g[1500:2500].all() and not g[i - 20:i].any()                  # cruising needs the accelerator; a gap before the brake
    s = VehicleState(0, "v", 0.0, 0.0, 0, 0, 0, "", "", "")
    p = D.BASE_RAW["profile_A"]
    assert SyntheticVehicleModel(p["powertrain"], p["chassis"]).quantities(s)["brake_active"] == 0      # 3.0: not held


def test_interpolation_keeps_sumo_values_and_never_overshoots():
    rng = np.random.default_rng(3)
    tk = np.arange(0, 20, 0.1)
    vk = np.maximum(0, 8 + np.cumsum(rng.normal(0, 0.2, len(tk))))
    t = np.arange(0, 19.9, 0.01)
    v, a = M.pchip(tk, vk, t)
    assert np.abs(v[::10] - vk[:len(v[::10])]).max() < 1e-9
    assert v.min() >= vk.min() - 1e-9 and v.max() <= vk.max() + 1e-9
    assert np.abs(np.gradient(v, 0.01)[5:-5] - a[5:-5]).max() < 2.5


# --- D5: drivers
def test_every_vehicle_has_its_own_driver():
    p = M.driver_population([f"v{i}" for i in range(50)], 7, V.PAR["mobility"])
    assert len({json.dumps(x) for x in p.values()}) == 50 and p == M.driver_population([f"v{i}" for i in range(50)], 7, V.PAR["mobility"])


def test_turns_are_physical_and_the_check_can_fail(tmp_path):
    """D4 and Amendment 3: the selected model passes; EIDM, rejected in Pilot 1, must be caught."""
    from src import route_generator_v3 as rg
    bad = {"car_follow_model": "EIDM", "params": {"accel": 1.997, "decel": 2.361, "tau": 1.936}, "fixed": {"jerkmax": 1.43}, "mobility_step_s": 0.1}
    got = {}
    for name, model in (("M4", V.PAR["mobility"]), ("M5", bad)):
        ids = [f"v{i:02d}" for i in range(20)]
        cfg, _ = rg.write_scenario(tmp_path / name, ROOT / "sumo/network/v31/N6_grid6x5_300m_80.net.xml", ids, 41005, 120.0)
        rf = tmp_path / name / "routes/fleet.rou.xml"
        rf.write_text(M.patch_routes(rf.read_text(), ids, 41005, model)[0])
        m = M.MobilityV31(str(cfg), 0.01, 41005, 120.0, model, PED, 1, label=name)
        m.start()
        got[name] = m.checks["max_lateral_accel"]
    assert got["M4"] < 8.0 < got["M5"], got


# --- D6, D7: timing
def release_times(level, family="profile_H", n_s=60):
    name, ip = D.instance_profile(family, "pilot31", 3)
    db = load_dbc(ROOT / D.BASE_RAW[family]["dbc"])
    ip = V.correct_instance(name, ip, family, level, {m.name: m.senders[0] for m in db.messages})
    prof = _load_profiles({name: ip}, ROOT)[name]
    g = VehicleCanGenerator("v", "c", prof, jitter_seed=5, model_seed=6)
    out = {}
    for k in range(int(n_s * 100)):
        st = M.DrivenState(k * 10**7, "v", 10.0, 0.0, 0, 0, 0, "", "", "", 20.0, 0, 0.0, 0.0)
        for f in g.frames_for_step(st, 10**7):
            out.setdefault(f.message, []).append(f.sim_time_ns)
    return prof, {k: np.array(v) / 1e6 for k, v in out.items()}


def test_round_periods_and_ms_jitter_on30():
    grid = np.array([10, 20, 50, 100, 200, 500, 1000])
    for level, good in ((2, True), (0, False)):
        prof, T = release_times(level)
        per = {m.name: m for m in prof.messages if m.mode == "periodic"}
        dev, rel = [], {}
        for k, m in per.items():
            p = np.polyfit(np.arange(len(T[k])), T[k], 1)[0]
            if m.period_ms <= 200:
                dev.append(np.min(np.abs(grid - p) / grid))
            r = T[k] - np.polyval(np.polyfit(np.arange(len(T[k])), T[k], 1), np.arange(len(T[k])))
            rel[k] = np.median(np.abs(r))
        slow = max(v for k, v in rel.items() if per[k].period_ms >= 400)
        assert (max(dev) < 0.005) == good
        assert (slow < 5.0) == good                                      # 3.0: jitter grows with the period


# --- D8: payloads
def test_payload_types_on30():
    def share(raw, dbcs):
        q = [list(m["signals"].values()) for p in raw.values() for m in p["messages"]]
        ln = [m.length for p in raw.values() for m in load_dbc(ROOT / p["dbc"]).messages]
        return np.mean(["counter" in x for x in q]), np.mean([n == 8 for n in ln]), sum(all(y.startswith("const") for y in x) for x in q)
    new, old = share(V.RAW31, None), share(D.BASE_RAW, None)
    assert old[0] > 0.7 and old[2] == 0 and old[1] < 0.5
    assert new[0] < 0.6 and new[2] >= 3 and new[1] > 0.7


def test_profiles_are_reproducible(tmp_path):
    before = {p: p.read_bytes() for p in [ROOT / "config/v31/profiles.yaml", *sorted((ROOT / "dbc").glob("v31_*.dbc"))]}
    import v31_make_profiles
    v31_make_profiles.build()
    assert all(p.read_bytes() == b for p, b in before.items())


def test_checksum_detects_change_and_seal_is_stable():
    for kind, w in (("sum4", 4), ("sum8", 8), ("crc8", 8)):
        d = bytes([1, 2, 3, 4, 5, 6, 7, 0])
        assert checksum(kind, 0x123, d) != checksum(kind, 0x123, bytes([9]) + d[1:]) and checksum(kind, 0x123, d) < 2**w
    m = next(m for m in V.PROF31["profile_D"].messages if any(q.startswith("checksum") for q in m.signals.values()))
    msg = load_dbc(V.PROF31["profile_D"].dbc).get_message_by_name(m.name)
    x = seal(m, msg, bytes(range(msg.length)))
    assert seal(m, msg, x) == x and seal(m, msg, set_bits(x, 0, 1, (x[0] & 1) ^ 1)) != set_bits(x, 0, 1, (x[0] & 1) ^ 1)


# --- D24: related families; D21: rare messages
def test_related_family_overlap_on30():
    ids = lambda raw, f: {m.frame_id for m in load_dbc(ROOT / raw[f]["dbc"]).messages}      # noqa: E731
    j = lambda raw, a, b: len(ids(raw, a) & ids(raw, b)) / len(ids(raw, a) | ids(raw, b))   # noqa: E731
    assert 0.4 < j(V.RAW31, "profile_G", "profile_H") < 0.65 and j(D.BASE_RAW, "profile_G", "profile_H") < 0.1
    assert j(V.RAW31, "profile_A", "profile_E") < 0.1


def test_rare_message_rate():
    _, p = D.instance_profile("profile_A", "pilot31", 1)
    prof = V.PROF31["profile_A"]
    n, late = 0, 0
    for s in range(400):
        g = VehicleCanGenerator("v", "c", prof, jitter_seed=s, model_seed=s)
        t = next(x for x in g.tasks if x.spec.mode == "sporadic")
        first = t.event_rng.exponential(60 / t.spec.rate_per_min)
        n, late = n + 1, late + (30 < first < 60)
    assert 0.06 < late / n < 0.17                                        # real recordings: 0.11


# --- D10, D22, D25, D11: design
def test_s6_pattern_is_required_and_recorded_on30():
    with pytest.raises(ValueError):
        V.resolve({"group": "S6", "N": 20, "family": "fuzzy"}, 4_100_160)
    new = V.pilot2(3)
    assert {s["plan"]["logical_campaigns"][0]["timing"]["s6_pattern"] for s in new if s["group"] == "S6"} == set(V.S6_PATTERNS)
    assert all(not s["plan"]["logical_campaigns"][0]["timing"].get("s6_pattern") for s in V.pilot2(0) if s["group"] == "S6")


def test_no_vehicle_twice_on30():
    dup = lambda s: len(s["instances"]) - len(set(s["instances"].values()))                   # noqa: E731
    assert sum(dup(V.resolve({"group": "S0-plain", "N": 100}, 4_100_900, level=0)) for _ in (0,)) > 0
    assert dup(V.resolve({"group": "S0-plain", "N": 100}, 4_100_900, level=3)) == 0


def draw(split, spec, base):
    for k in range(60):
        try:
            return V.resolve(spec, V.SEED_BASE[split] + base + k, split)
        except ValueError:
            continue
    raise AssertionError(split)


def test_split_isolation():
    S = [draw(sp, {"group": g, "N": 50, "family": "flooding"}, 100 * i) for sp in ("train31", "validation31", "T1", "T2", "T3", "T4")
         for i, g in enumerate(("S0-plain", "S2-sep", "S4"))]
    assert V.check_split(S) == []
    assert any("profile_E" in s["fleet"].values() for s in S if s["split"] == "T2")
    bad = json.loads(json.dumps(S[:4]))
    bad[3]["instances"] = dict(bad[0]["instances"])                      # seeded fault D11
    assert any(e.startswith("instance") for e in V.check_split(bad))
    bad = json.loads(json.dumps(S[:1]))
    bad[0]["network"] = "N3_grid6x6_200m_50.net.xml"
    assert any("held-out network" in e for e in V.check_split(bad))


def test_lookalikes_and_campaigns_share_one_recipe_law_on30():
    f = {"c": [], "l": []}
    old = {"c": 0, "l": 0, "nc": 0, "nl": 0}
    for k in range(120):
        try:
            s, o = (V.resolve({"group": "S5", "N": 50, "family": "flooding"}, 4_105_000 + k, level=x) for x in (3, 0))
        except ValueError:
            continue
        f["c"] += [x["recipe_relation"] for x in s["plan"]["logical_campaigns"]]
        f["l"] += [x["recipe_relation"] for x in s["plan"]["lookalike_sets"]]
        old["c"] += len(o["plan"]["logical_campaigns"])                  # 3.0: campaign members always share one procedure
        old["nl"] += sum(x["public_tool"] for x in o["plan"]["lookalike_sets"])
    a, b = (np.mean([x == "same" for x in f[k]]) for k in "cl")
    assert abs(a - b) < 0.2 and old["nl"] / old["c"] < 0.5


# --- D20: register
def test_parameter_register():
    R = yaml.safe_load((ROOT / "config/v31/parameters.yaml").read_text())
    assert R and all(set(v) == {"value", "basis", "source"} and v["basis"] in ("fitted", "reference", "assumed", "design") and len(v["source"]) > 10
                     for v in R.values())


def test_never_writes_into_dataset_30():
    with pytest.raises(SystemExit):
        v31_run.guard(Path.home() / "fleetcan_data" / "x")


# --- D12 to D19, D26: one small session, then one seeded fault per defect
@pytest.fixture(scope="module")
def release(tmp_path_factory):
    out = tmp_path_factory.mktemp("v31")
    s = None
    for k in range(200):
        try:
            s = V.resolve({"group": "S6", "N": 20, "family": "replay", "s6_pattern": "join_late"}, 4_106_000 + k)
        except ValueError:
            continue
        if s["T_obs_s"] < 135:
            break
    r = v31_run.run(s, str(out))
    assert r["status"] == "ok", r
    from src import v31_release
    v31_release.write_index(out / "release", [s])
    return out / "release", s["session_id"]


def test_clean_release_passes(release):
    assert not any(v31_verify.check_release(release[0]).values())


def test_metadata_states_the_real_transport(release):
    m = json.loads((release[0] / "truth" / release[1] / "generator_metadata.json").read_text())
    assert "vCAN" not in m["data_provenance"]["can_frames"] and m["versions"]["generator_version"].startswith("3.1")


def edit_csv(p, fn):
    R = list(csv.DictReader(open(p)))
    fn(R)
    with open(p, "w", newline="") as fh:
        w = csv.DictWriter(fh, R[0].keys())
        w.writeheader()
        w.writerows(R)


def f_label(r, t):
    f = next(f for f in sorted((r / "labels" / t).glob("*.parquet")) if "attack" in pq.read_table(f)["kind"].to_pylist())
    d = pq.read_table(f).to_pandas()
    i = d.index[d.kind == "attack"][0]
    d.loc[i, "kind"] = "benign"
    pq.write_table(pa.Table.from_pandas(d, preserve_index=False), f)


def f_pattern(r, t):
    def fn(R):
        for x in R:
            x["s6_pattern"] = ""
    edit_csv(r / "truth" / t / "campaigns.csv", fn)


def f_split(r, t):
    p = r / "truth" / t / "session.json"
    p.write_text(json.dumps({**json.loads(p.read_text()), "split": "train"}))


def f_dictionary(r, t):
    p = r / "DICTIONARY.csv"
    p.write_text("\n".join(x for x in p.read_text().splitlines() if "labels,kind,benign" not in x))


def f_status(r, t):
    edit_csv(r / "truth" / t / "attacks.csv", lambda R: R[0].update(status="censored"))


def f_counts(r, t):
    edit_csv(r / "truth" / t / "attacks.csv", lambda R: R[0].update(frames_generated=str(int(R[0]["frames_generated"]) + 5)))


def f_clock(r, t):
    edit_csv(r / "truth" / t / "attacks.csv", lambda R: [x.update(start_local_ns=str(int(x["start_local_ns"]) + 2 * 10**9)) for x in R])


@pytest.mark.parametrize("fault,code", [(f_label, "X1"), (f_pattern, "X3"), (f_split, "X5"), (f_dictionary, "X6"), (f_status, "X2"), (f_counts, "X2"), (f_clock, "F3")])
def test_seeded_fault_is_reported(release, tmp_path, fault, code):
    r = tmp_path / "r"
    shutil.copytree(release[0], r)
    fault(r, release[1])
    e = sum(v31_verify.check_release(r).values(), [])
    assert any(x.startswith(code) for x in e), e


def test_same_seed_same_bytes(release, tmp_path):
    s = json.loads((release[0] / "truth" / release[1] / "design.json").read_text())
    assert v31_run.run(s, str(tmp_path))["status"] == "ok"
    for sub in ("observable", "labels"):
        for f in (release[0] / sub / release[1]).glob("*.parquet"):
            assert f.read_bytes() == (tmp_path / "release" / sub / release[1] / f.name).read_bytes()


def test_git_branch_is_not_main():
    b = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    assert b not in ("main", "main-matrix")


def test_replace_mode_malfunction_on_a_message_with_checksum(tmp_path):
    """Found in Pilot 2: the validator reported a recomputed checksum as a wrongly changed signal."""
    s = V.pilot2(3)[6]
    assert s["group"] == "S4"
    r = v31_run.run(s, str(tmp_path))
    assert r["status"] == "ok", r
