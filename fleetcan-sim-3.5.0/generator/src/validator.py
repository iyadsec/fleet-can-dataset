"""Automatic dataset validator. Writes validation_report.json and validation_report.md.

Every check returns PASS, FAIL, WARN or NA (not applicable, e.g. attack checks in benign S0).
NA is never counted as a pass. The overall result is FAIL if any check FAILs.

Usage: python -m src.validator --session <session_id> [--data data]
"""

from __future__ import annotations

import argparse
import heapq
import json
from pathlib import Path

import cantools
import numpy as np
import pandas as pd

from .v31_model import seal
from .bus_model import frame_bits, utilization_bins
from . import session_groups, storage
from .session_groups import GROUP_VEHICLES
from .config import PROJECT_ROOT
from .campaign_scheduler import build_schedule, check_scenario, pair_overlaps
from .ground_truth import (ATTACK_COLUMNS, ATTACK_FRAME_COLUMNS, CAMPAIGN_COLUMNS, DROP_COLUMNS,
                           LABEL_COLUMNS, MEMBERSHIP_COLUMNS, OVERLAP_COLUMNS, REPLAY_COLUMNS)
from .metadata import sha256
from .recorder import FRAME_COLUMNS, STATE_COLUMNS, fmt_time

REQUIRED_METADATA = ["versions.schema_version", "versions.generator_version", "versions.dataset_version",
                     "experiment_id", "session_id", "scenario_id", "random_seed",
                     "simulation.sumo_version", "simulation.step_length_ns", "simulation.sim_start_ns",
                     "simulation.sim_end_ns", "software.python", "software.packages", "fleet.vehicle_count",
                     "fleet.profiles", "time_base.master_clock", "config_sha256", "can.bus_model"]
ECU_SOURCES = {"benign_generator", "attack_modification"}     # frames sent by the vehicle's own ECUs
LIT = dict(keep_default_na=False, na_filter=False)


class Report:
    def __init__(self):
        self.checks: list[dict] = []
        self.info: dict = {}

    def add(self, cid, name, status, detail=""):
        self.checks.append({"id": cid, "check": name, "status": status, "detail": str(detail)})

    def ok(self, cid, name, cond, detail_ok="", detail_fail=""):
        self.add(cid, name, "PASS" if cond else "FAIL", detail_ok if cond else detail_fail)

    def na(self, cid, name, why):
        self.add(cid, name, "NA", why)

    @property
    def overall(self):
        return "FAIL" if any(c["status"] == "FAIL" for c in self.checks) else "PASS"


class _Spec:
    """The two fields src.v31_model.seal needs, from a metadata message entry."""
    def __init__(self, signals):
        self.signals = signals


def _get(d, dotted):
    for k in dotted.split("."):
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def session_paths(data: Path, sid: str) -> dict[str, Path]:
    """Tables are base paths without suffix (CSV or Parquet, see src/storage.py)."""
    raw, gt, md = data / "raw" / sid, data / "ground_truth" / sid, data / "metadata" / sid
    return {"frames": raw / "can_frames", "states": raw / "vehicle_states",
            "unmatched": raw / "unmatched_captures", "labels": gt / "frame_labels",
            "drops": gt / "dropped_frames", "attacks": gt / "attacks",
            "attack_frames": gt / "attack_frames", "replay": gt / "replay_map",
            "campaigns": gt / "campaigns", "membership": gt / "campaign_membership",
            "overlap": gt / "campaign_overlap", "metadata": md / "metadata.json",
            "bus_stats": md / "bus_stats.json", "snapshot": md / "config_snapshot",
            "out_dir": data / "validation" / sid}


_DBC: dict[str, cantools.database.can.Database] = {}


def _dbc(rel):
    if rel not in _DBC:
        _DBC[rel] = cantools.database.load_file(str(PROJECT_ROOT / rel))
    return _DBC[rel]


def _q(s):
    s = pd.Series(s, dtype=float)
    if s.empty:
        return {"n": 0}
    return {"n": int(len(s)), "mean": round(float(s.mean()), 1), "std": round(float(s.std()), 1) if len(s) > 1 else 0.0,
            "p50": round(float(np.percentile(s, 50)), 1), "p95": round(float(np.percentile(s, 95)), 1),
            "p99": round(float(np.percentile(s, 99)), 1), "min": round(float(s.min()), 1), "max": round(float(s.max()), 1)}


def validate(sid: str, data: Path, group_size: int = GROUP_VEHICLES) -> Report:
    """All checks, computed one vehicle group at a time (generator 1.3.0): memory is bounded by the frames of
    `group_size` vehicles plus attack-bounded tables, never by the whole session. Every check, detail string
    and statistic equals the whole-session computation (tests/test_m81.py compares against frozen reports)."""
    r = Report()
    p = session_paths(data, sid)
    need = ["frames", "states", "unmatched", "labels", "drops", "attacks", "attack_frames", "replay",
            "campaigns", "membership", "overlap", "metadata", "bus_stats"]
    missing = [k for k in need if not (p[k].exists() if k in ("metadata", "bus_stats") else storage.exists(p[k]))]
    r.ok("V01", "required files exist", not missing, "all present", f"missing: {missing}")
    if missing:
        return r

    meta = json.loads(p["metadata"].read_text())
    bstats = json.loads(p["bus_stats"].read_text())
    rd = storage.read_table                                        # identical text for CSV and Parquet
    drops, att, afr, rep = rd(p["drops"]), rd(p["attacks"]), rd(p["attack_frames"]), rd(p["replay"])
    camp, memb, ovl, unm = rd(p["campaigns"]), rd(p["membership"]), rd(p["overlap"]), rd(p["unmatched"])
    fleet = {v["vehicle_id"]: v for v in meta["fleet"]["vehicles"]}
    profiles = meta["fleet"]["profiles"]
    step_ns = meta["simulation"]["step_length_ns"]
    # fleetcan-sim-3.0: benign events are configured with the attacks but are not attacks (no attack ground truth)
    attack_cfg = {a["attack_id"]: a for a in meta.get("attack_configuration") or [] if a.get("type") != "benign_event"}
    triggers = _trigger_checks(r, meta, p, attack_cfg)     # generator 2.0.0; empty dict for fixed-start attacks
    if len(drops):
        drops["sim_time_ns"] = drops.sim_time_ns.astype("int64")
    ecu_drops_all = drops[drops.frame_source.isin(ECU_SOURCES)] if len(drops) else drops
    logical = meta["can"]["bus_model"] == "logical"
    jf = float(((meta["fleet"].get("assignment") or {}).get("ecu_jitter") or {}).get("fraction", 0.0))
    lo, hi = meta["simulation"]["sim_start_ns"], meta["simulation"]["sim_end_ns"] + step_ns
    pol = {v: profiles[fleet[v]["profile"]]["bus"] for v in fleet}

    def msg_spec(vehicle, can_hex):
        prof = profiles[fleet[vehicle]["profile"]]
        name = _dbc(prof["dbc"]).get_message_by_frame_id(int(can_hex, 16)).name
        return next(m for m in prof["messages"] if m["name"] == name)

    # vehicles present in the frame file (including any not configured: they form their own group)
    seen = set(session_groups.distinct(p["frames"], "vehicle_id"))
    extra = (seen | set(session_groups.distinct(p["states"], "vehicle_id"))) - set(fleet)
    groups = session_groups.vehicle_groups(set(fleet), group_size) + ([sorted(extra)] if extra else [])
    st_cols = storage.read_columns(p["states"])

    # ---- accumulators -------------------------------------------------------------------------
    n_frames = nulls = 0
    sess_ids, scen_ids, can_ids = set(), set(), set()
    bad_ch = {}
    v07_ok = v08_ok = v09_ts = True
    align_err, period_viol, drift_viol = [], 0, 0
    mono_tx = mono_gen = True
    dup_key = 0
    frame_uids = _UidSet(sid)
    dur_ok, qd_neg, qd_ok, qd_min, qd_max = True, 0, True, None, None
    overlap, arb_viol = 0, 0
    util_ok, util_diff = True, 0.0
    exp_bad = 0
    dec_err = ctr_err = seal_err = n_streams = 0
    v17_err_max, v17_bad, v17_n, v17_any = None, 0, 0, False
    consistent, n_benign, n_mal, chain_bad = True, 0, 0, 0
    att_camp = dict(zip(att.attack_id, att.campaign_id))
    rep_orig = set(rep.original_frame_uid) if len(rep) else set()
    tagged_parts = []                          # frames carrying an attack id or a malicious label (attack-bounded)
    info_fpv, info_fbl, info_qd, info_cap = {}, {}, {}, {}
    cap_all_set = True
    speed_tol = None
    if fleet:
        speed_tol = max(_dbc(pp["dbc"]).get_message_by_name(((pp.get("roles") or {}).get("vehicle_speed") or ["VEHICLE_SPEED", "VehicleSpeed"])[0])
                        .get_signal_by_name(((pp.get("roles") or {}).get("vehicle_speed") or ["VEHICLE_SPEED", "VehicleSpeed"])[1]).scale
                        for pp in {fleet[v]["profile"]: profiles[fleet[v]["profile"]] for v in fleet}.values()) + 0.0002 * 3.6
    first_state_all = {}

    for grp in groups:
        f = session_groups.read_filtered(p["frames"], "vehicle_id", grp)
        for c in ("sim_time_ns", "tx_start_ns", "tx_end_ns", "frame_bits", "capture_time_ns", "dlc"):
            f[c] = f[c].astype("int64")
        lab = session_groups.read_filtered(p["labels"], "frame_uid", set(f.frame_uid))
        st = session_groups.read_filtered(p["states"], "vehicle_id", grp)
        if not len(st.columns):
            st = pd.DataFrame(columns=st_cols)
        st["sim_time_ns"] = st.sim_time_ns.astype("int64")
        st["speed_mps"] = st.speed_mps.astype(float)
        f = f.merge(lab[["frame_uid", "frame_label", "attack_type", "attack_id", "frame_source", "campaign_id"]],
                    on="frame_uid", how="left")
        frame_uids.add(f.frame_uid)
        gset = set(grp)
        ecu = f[f.frame_source.isin(ECU_SOURCES)]
        ecu_drops = ecu_drops_all[ecu_drops_all.vehicle_id.isin(gset)] if len(ecu_drops_all) else ecu_drops_all
        n_frames += len(f)

        req = [c for c in FRAME_COLUMNS if c not in ("capture_offset_us", "payload")]
        nulls += int((f[req].astype(str) == "").sum().sum()) + int(((f.payload == "") & (f.dlc != 0)).sum())
        sess_ids |= set(f.session_id)
        scen_ids |= set(f.scenario_id)
        for v, g in f.groupby("vehicle_id"):
            if set(g.channel) != {fleet[v]["channel"]}:
                bad_ch[v] = sorted(set(g.channel))
        ids = f.can_id.map(lambda s: int(s, 16))
        v07_ok &= bool(ids.between(0, 0x7FF).all())
        can_ids |= set(f.can_id)
        hex_ok = f.payload.str.fullmatch(r"[0-9A-F]*").all()
        v08_ok &= bool(hex_ok and f.dlc.between(0, 8).all() and (f.payload.str.len() == 2 * f.dlc).all())
        v09_ts &= bool((f.timestamp == f.sim_time_ns.map(fmt_time)).all() and (f.transmission_timestamp == f.tx_end_ns.map(fmt_time)).all()
                       and (st.timestamp == st.sim_time_ns.map(fmt_time)).all() and f.sim_time_ns.between(lo, hi).all())

        first_state = st.groupby("vehicle_id").sim_time_ns.min()
        first_state_all.update(first_state.to_dict())
        gen_all = pd.concat([ecu[["vehicle_id", "can_id", "sim_time_ns"]], ecu_drops[["vehicle_id", "can_id", "sim_time_ns"]]]) \
            if len(ecu_drops) else ecu[["vehicle_id", "can_id", "sim_time_ns"]]
        for (v, cid), g in gen_all.groupby(["vehicle_id", "can_id"]):
            spec = msg_spec(v, cid)
            P = round(spec["period_ms"] * 1e6 * (1 + (spec.get("clock_ppm") or 0.0) * 1e-6))
            pj = profiles[fleet[v]["profile"]].get("jitter_fraction")
            tol = round((jf if pj is None else float(pj)) * P)
            if spec.get("jitter_ms") is not None:                     # generator 3.1: absolute limit in ms
                tol = round(float(spec["jitter_max_ms"]) * 1e6) + 1
            if spec.get("mode") == "sporadic":                        # no period to check
                continue
            t = g.sim_time_ns.sort_values().to_numpy()
            expected = first_state[v] + int(fleet[v].get("switch_on_ns", 0)) + round(spec["offset_ms"] * 1e6)
            if not (max(first_state[v], expected - tol) <= t[0] <= expected + tol):
                align_err.append(f"{v}/{cid}")
            d = np.diff(t)
            mode = spec.get("mode", "periodic")
            if mode == "periodic":
                period_viol += int(((d < P - 2 * tol) | (d > P + 2 * tol)).sum())
                drift_viol += int(abs(t[-1] - expected - (len(t) - 1) * P) > tol)
            elif mode == "event":
                # heartbeat: no gap longer than one period (+ jitter); events never closer than min_interval
                mi = round(float(spec.get("min_interval_ms", 0.0)) * 1e6)
                period_viol += int(((d > P + 2 * tol) | (d < min(mi, P - 2 * tol))).sum())
            else:
                # mixed: every slot of the nominal periodic grid is present (+- jitter); extra frames are events
                slots = expected + P * np.arange(int((t[-1] - expected + tol) // P) + 1)
                idx = np.clip(np.searchsorted(t, slots), 1, len(t) - 1) if len(t) > 1 else np.zeros(len(slots), int)
                near = np.minimum(np.abs(t[idx] - slots), np.abs(t[idx - 1] - slots)) if len(t) > 1 else np.abs(t[0] - slots)
                period_viol += int((near > tol).sum())
        mono_tx &= all(g.tx_start_ns.is_monotonic_increasing and g.capture_time_ns.is_monotonic_increasing for _, g in f.groupby("vehicle_id"))
        mono_gen &= all(g.sim_time_ns.is_monotonic_increasing for _, g in ecu.groupby(["vehicle_id", "can_id"]))
        dup_key += int(f.duplicated(["vehicle_id", "sim_time_ns", "can_id", "frame_source", "payload"]).sum())

        exp_bits = [frame_bits(int(c, 16), bytes.fromhex(pl), profiles[fleet[v]["profile"]]["bus"]["stuffing"])
                    for c, pl, v in zip(f.can_id, f.payload, f.vehicle_id)]
        bit_ns = f.vehicle_id.map(lambda v: 1e9 / profiles[fleet[v]["profile"]]["bus"]["bitrate"])
        if len(f):
            dur_ok &= bool((f.frame_bits == exp_bits).all() and (
                (f.tx_end_ns - f.tx_start_ns - (f.frame_bits * bit_ns).round().astype("int64")).abs().max() == 0 if logical
                else (f.tx_end_ns == f.tx_start_ns).all()))
            qd = f.tx_start_ns - f.sim_time_ns
            qd_neg += int((qd < 0).sum())
            qd_ok &= bool((qd >= 0).all() and ((f.queue_delay_us.astype(float) * 1e3 - qd).abs() < 1).all())
            qd_min = qd.min() if qd_min is None else min(qd_min, qd.min())
            qd_max = qd.max() if qd_max is None else max(qd_max, qd.max())
            for v, c in pol.items():
                if v in gset and c.get("expiry_policy", "retain") == "deadline":
                    exp_bad += int((qd[f.vehicle_id == v] > round(c["max_frame_age_ms"] * 1e6)).sum())
        for _, g in f.sort_values("tx_start_ns").groupby("vehicle_id"):
            overlap += int((g.tx_start_ns.values[1:] < g.tx_end_ns.values[:-1]).sum()) if logical else 0
        if logical:
            for _, g in f.groupby("vehicle_id"):
                frames = sorted(zip(g.sim_time_ns, g.tx_start_ns, g.can_id.map(lambda s: int(s, 16))), key=lambda x: x[0])
                order = sorted(range(len(frames)), key=lambda i: frames[i][1])
                heap, j = [], 0
                for i in order:
                    ready_i, start_i, id_i = frames[i]
                    while j < len(frames) and frames[j][0] <= start_i:
                        heapq.heappush(heap, (frames[j][2], frames[j][1]))
                        j += 1
                    while heap and heap[0][1] < start_i:
                        heapq.heappop(heap)
                    if heap and heap[0][0] < id_i:
                        arb_viol += 1
        for v, g in f.groupby("vehicle_id"):
            ch = fleet[v]["channel"]
            cs = bstats["channels"][ch]
            bins = utilization_bins(list(zip(g.tx_start_ns, g.tx_end_ns)), 0, cs["span_ns"], bstats["bin_ns"])
            util_ok &= all(0.0 <= b <= 1.0 + 1e-12 for b in bins) and len(bins) == len(cs["utilization_bins"])
            util_diff = max(util_diff, max(abs(a - b) for a, b in zip(bins, cs["utilization_bins"])))

        streams = pd.concat([ecu[["vehicle_id", "can_id", "sim_time_ns", "payload", "frame_source"]],
                             ecu_drops[["vehicle_id", "can_id", "sim_time_ns", "payload", "frame_source"]]]) \
            if len(ecu_drops) else ecu[["vehicle_id", "can_id", "sim_time_ns", "payload", "frame_source"]]
        n_streams += len(streams)
        speed = []
        for (v, cid), g in streams.sort_values("sim_time_ns").groupby(["vehicle_id", "can_id"]):
            prof = profiles[fleet[v]["profile"]]
            msg = _dbc(prof["dbc"]).get_message_by_frame_id(int(cid, 16))
            spec = next(m for m in prof["messages"] if m["name"] == msg.name)
            ctr_sig = next((s for s, q in spec["signals"].items() if q == "counter"), None)
            speed_role = (prof.get("roles") or {}).get("vehicle_speed") or ["VEHICLE_SPEED", "VehicleSpeed"]
            ctr = []
            mod = 2 ** msg.get_signal_by_name(ctr_sig).length if ctr_sig else 16
            sealed = any(q.startswith("checksum:") for q in spec["signals"].values())
            for t_ns, pl, src in zip(g.sim_time_ns, g.payload, g.frame_source):
                try:
                    dd = msg.decode(bytes.fromhex(pl), decode_choices=False)
                except Exception:
                    dec_err += 1
                    continue
                if sealed:
                    raw_ = bytes.fromhex(pl)
                    seal_err += seal(_Spec(spec["signals"]), msg, raw_) != raw_
                if ctr_sig:
                    ctr.append(int(dd[ctr_sig]))
                if msg.name == speed_role[0] and src == "benign_generator":
                    speed.append((v, t_ns, dd[speed_role[1]]))
            ctr_err += int(sum((b - a) % mod != 1 for a, b in zip(ctr, ctr[1:])))
        if speed:
            v17_any = True
            ds = pd.DataFrame(speed, columns=["vehicle_id", "sim_time_ns", "can_kmh"]).sort_values("sim_time_ns")
            m = pd.merge_asof(ds, st[["vehicle_id", "sim_time_ns", "speed_mps"]].sort_values("sim_time_ns"),
                              on="sim_time_ns", by="vehicle_id", direction="backward")
            err = (m.can_kmh - m.speed_mps * 3.6).abs()
            v17_err_max = err.max() if v17_err_max is None else max(v17_err_max, err.max())
            v17_bad += int((err > speed_tol).sum())
            v17_n += len(m)

        consistent &= bool((((f.frame_source.isin(["benign_generator", "benign_event"])) & (f.frame_label == "benign")
                             & (f.attack_id == "None"))
                            | (f.frame_source.isin(["attack_injection", "attack_modification"]) & (f.frame_label == "malicious")
                               & (f.attack_id != "None"))).all())
        n_benign += int((f.frame_label == "benign").sum())
        n_mal += int((f.frame_label == "malicious").sum())
        chain_bad += int((f[f.frame_label == "benign"].campaign_id != "None").sum())
        mal_f = f[f.frame_label == "malicious"]
        chain_bad += int((mal_f.campaign_id != mal_f.attack_id.map(att_camp)).sum())
        keep = (f.attack_id != "None") | (f.frame_label == "malicious") | f.frame_uid.isin(rep_orig)
        if keep.any():
            tagged_parts.append(f[keep])

        info_fpv.update(f.groupby("vehicle_id").size().to_dict())
        info_fbl.update({f"{v}/{l}": int(n) for (v, l), n in f.groupby(["vehicle_id", "frame_label"]).size().items()})
        info_qd.update({v: _q((g.tx_start_ns - g.sim_time_ns) / 1e3) for v, g in f.groupby("vehicle_id")})
        if (f.capture_offset_us != "").all():
            off = f.capture_offset_us.astype(float)
            info_cap.update({v: _q(g) for v, g in off.groupby(f.vehicle_id)})
        else:
            cap_all_set = False
        del f, lab, st, ecu, streams
        session_groups.release_memory()

    # labels: one row per frame and vice versa (streamed over the whole label file)
    lab_sess, n_lab, lab_ok = set(), 0, True
    lab_uids = _UidSet(sid)
    for b in session_groups.iter_column_batches(p["labels"], ["frame_uid", "session_id"]):
        n_lab += len(b)
        lab_sess |= set(b.session_id)
        lab_uids.add(b.frame_uid)
    lab_ok = lab_uids.same_as(frame_uids) and not lab_uids.duplicates

    # ======================= structure ==========================================================
    schemas = {"frames": (storage.read_columns(p["frames"]), FRAME_COLUMNS),
               "labels": (storage.read_columns(p["labels"]), LABEL_COLUMNS), "drops": (drops.columns, DROP_COLUMNS),
               "attacks": (att.columns, ATTACK_COLUMNS), "attack_frames": (afr.columns, ATTACK_FRAME_COLUMNS),
               "replay_map": (rep.columns, REPLAY_COLUMNS), "campaigns": (camp.columns, CAMPAIGN_COLUMNS),
               "campaign_membership": (memb.columns, MEMBERSHIP_COLUMNS), "campaign_overlap": (ovl.columns, OVERLAP_COLUMNS),
               "states": (st_cols, STATE_COLUMNS)}
    bad_schema = [k for k, (got, want) in schemas.items() if list(got) != want]
    r.ok("V02", "schemas match", not bad_schema, "frames, labels, drops, attacks, attack_frames, replay_map, campaigns, states",
         f"mismatch: {bad_schema}")
    r.ok("V03", "no missing values in required frame fields", nulls == 0 and n_frames > 0,
         f"{n_frames} frames, 0 empty", f"{nulls} empty fields / {n_frames} rows")
    r.ok("V04", "session_id and scenario_id match metadata",
         sess_ids == {sid} and scen_ids == {meta["scenario_id"]} and lab_sess == {sid},
         f"session={sid}, scenario={meta['scenario_id']}", "foreign or missing IDs")

    # ======================= vehicles / frame content ===========================================
    r.ok("V05", "vehicle IDs valid and every configured vehicle present", seen == set(fleet), sorted(seen),
         f"seen={sorted(seen)} configured={sorted(fleet)}")
    r.ok("V06", "each vehicle captured only on its configured channel", not bad_ch,
         ", ".join(f"{v}->{fleet[v]['channel']}" for v in sorted(fleet)), dict(sorted(bad_ch.items())))
    r.ok("V07", "CAN IDs are valid 11-bit identifiers", v07_ok,
         f"{len(can_ids)} distinct IDs in 0x000..0x7FF", "ID outside 0x000..0x7FF")
    r.ok("V08", "DLC in 0..8 and equals payload length (Classical CAN)", v08_ok,
         "all rows consistent", "DLC/payload mismatch or invalid hex")

    # ======================= time base ===========================================================
    r.ok("V09", "timestamps = SUMO time; generation times inside simulated interval",
         v09_ts, f"generation in [{fmt_time(lo)}, {fmt_time(hi)}] s", "timestamp/sim_time mismatch or out of range")
    r.ok("V10", "ECU frames and SUMO states share one timeline (first generation = first SUMO state + switch-on + offset"
                + (f", +-{jf:.1%} jitter" if jf else "") + ")",
         not align_err, "all vehicle/message streams aligned", f"misaligned: {align_err}")
    r.ok("V11", "timestamps monotonic: per vehicle in transmission+capture order; per ECU stream in generation",
         mono_tx and mono_gen, "monotonic", f"tx/capture monotonic={mono_tx}, per-stream generation={mono_gen}")
    has_event = any(m.get("mode", "periodic") != "periodic" for pp in profiles.values() for m in pp["messages"])
    r.ok("V12", "every ECU message stream (transmitted + dropped) follows its configured period"
         + (" (event: heartbeat and minimum interval; mixed: periodic grid complete)" if has_event else "")
                + (f" within +-{2 * jf:.1%} per interval and with no drift from the nominal grid" if jf else " exactly"),
         period_viol == 0 and drift_viol == 0, "0 gaps, extra frames or drift",
         f"{period_viol} deviating intervals, {drift_viol} drifting streams")
    dup_uid = frame_uids.duplicates
    r.ok("V13", "no duplicate records", dup_uid == 0 and dup_key == 0, "0 duplicates",
         f"dup uid={dup_uid}, dup (vehicle,time,id,source,payload)={dup_key}")

    # ======================= transport ===========================================================
    t = meta["transport_stats"]["total"]
    clean = t["missing"] == 0 and t["unexpected"] == 0 and t["content_mismatch"] == 0 and t["send_errors"] == 0 and len(unm) == 0
    r.ok("V14", "every bus-transmitted frame captured on vCAN with identical ID+payload; nothing extra",
         clean and t["matched"] == n_frames, f"sent={t['sent']} captured={t['captured']} matched={t['matched']}",
         f"{t}, unmatched rows={len(unm)}")
    bt = meta["can"]["bus_totals"]
    acct = all(v["generated"] == v["transmitted"] + v["dropped"] for v in bt.values())
    acct &= sum(v["transmitted"] for v in bt.values()) == t["sent"] + t["send_errors"]
    acct &= sum(v["dropped"] for v in bt.values()) == len(drops)
    r.ok("V15", "frame accounting: generated = transmitted + dropped; transmitted = sent to vCAN",
         acct, f"generated={sum(v['generated'] for v in bt.values())} dropped={len(drops)}", f"{bt} vs drops file={len(drops)}")

    # ======================= bus timing model ====================================================
    r.ok("B01", "frame duration = exact bit count (from captured ID+payload) x bit time",
         bool(dur_ok and n_frames > 0), "all frames" if logical else "ideal bus: zero duration", "duration/bit-count mismatch")
    r.ok("B02", "queue delays non-negative and consistent (queue_delay_us = tx_start - generation)",
         bool(qd_ok), f"min={qd_min / 1e3:.1f} us, max={qd_max / 1e3:.1f} us" if qd_min is not None else "min=nan us, max=nan us",
         f"{qd_neg} negative")
    r.ok("B03", "no overlapping transmissions on any vehicle bus", overlap == 0, "bus carries one frame at a time",
         f"{overlap} overlaps")
    if logical:
        r.ok("B04", "arbitration: no frame waited while a lower-ID frame that was ready lost the bus",
             arb_viol == 0, "priority order respected for every transmission", f"{arb_viol} priority inversions")
    else:
        r.na("B04", "arbitration", "ideal bus (bus_model=ideal)")
    r.ok("B05", "bus utilization within [0, 1] and equal to recomputation from captured frames",
         util_ok and util_diff < 1e-9,
         "; ".join(f"{ch} overall={c['utilization_overall']:.4f} peak={max(c['utilization_bins']):.4f}"
                   for ch, c in bstats["channels"].items()), f"max diff {util_diff}")
    ql_ok = all(max(c["max_queue_len"].values() or [0]) <= c["config"]["queue_limit"] for c in bstats["channels"].values())
    r.ok("B06", "node queues never exceeded the configured limit", ql_ok, "within queue_limit", "queue limit exceeded")
    _expiry_checks(r, exp_bad, drops, fleet, profiles, bt)

    # ======================= DBC / counters / SUMO consistency (benign ECU frames) ===================
    r.ok("V16", "every ECU payload decodes with the vehicle DBC; rolling counters continuous (incl. dropped)",
         dec_err == 0 and ctr_err == 0, f"{n_streams} ECU frames", f"decode errors={dec_err}, counter gaps={ctr_err}")
    if any(q.startswith("checksum:") for pp in profiles.values() for m in pp["messages"] for q in m["signals"].values()):
        r.ok("V30", "every ECU payload carries a correct checksum", seal_err == 0, "all correct", f"{seal_err} wrong")
    mc = (meta["simulation"].get("mobility_checks"))
    if mc:
        bad = {k: mc.get(k) for k in ("collisions", "emergency_stops", "teleports") if mc.get(k)}
        r.ok("V31", "mobility: no collision, emergency stop or teleport; speed equals SUMO at every SUMO step",
             not bad and mc["max_speed_error_at_sumo_steps"] < 1e-9, "clean", f"{bad or mc}")
        r.ok("V32", "mobility: no turn beyond the grip of a passenger car (8 m/s2 sideways)", mc["max_lateral_accel"] <= 8.0,
             f"max {mc['max_lateral_accel']:.2f} m/s2", f"max {mc['max_lateral_accel']:.2f} m/s2")
        if "pedal_conflicts" in mc:                            # generator 3.2, Protocol Amendment 4, physical limits P3, P4, P6
            t = f"accel {mc['max_accel']:.2f}, decel {mc['max_decel']:.2f} m/s2"
            r.ok("V33", "mobility: acceleration at most 5 and braking at most 9 m/s2", mc["max_accel"] <= 5.0 and mc["max_decel"] <= 9.0, t, t)
            t = f"{mc['max_junction_overspeed']:.2f} m/s over"
            r.ok("V34", "mobility: slow junction lanes taken at most 3 m/s above their limit", mc["max_junction_overspeed"] <= 3.0, t, t)
            t = f"{mc['pedal_conflicts']} steps with both pedals, rpm {mc['rpm_min_running']:.0f} to {mc['rpm_max']:.0f}"
            r.ok("V35", "both pedals never pressed together; engine off or 400 to 7000 rpm",
                 mc["pedal_conflicts"] == 0 and 400 <= mc["rpm_min_running"] and mc["rpm_max"] <= 7000, t, t)
    if v17_any:
        r.ok("V17", "decoded benign vehicle speed (role vehicle_speed) equals SUMO speed (sample-and-hold)", v17_bad == 0,
             f"max |error| = {v17_err_max:.4f} km/h over {v17_n} frames", f"{v17_bad} frames exceed {speed_tol:.4f}")

    # ======================= labels / ground truth ================================================
    r.ok("V18", "every frame has exactly one ground-truth label row (and vice versa)",
         lab_ok, f"{n_lab} label rows", "label/frame sets differ")
    r.ok("V19", "labels follow provenance: no benign frame labelled malicious and vice versa", bool(consistent),
         f"benign={n_benign}, malicious={n_mal}", "label/provenance mismatch")
    if len(drops):
        chain_bad += int((drops[drops.frame_label == "benign"].campaign_id != "None").sum())
        md_ = drops[drops.frame_label == "malicious"]
        chain_bad += int((md_.campaign_id != md_.attack_id.map(att_camp)).sum())
    r.ok("V20", "frame -> attack -> campaign chain: benign frames/drops have no campaign; malicious ones carry their attack's campaign",
         chain_bad == 0, f"{n_mal} malicious frames traced", f"{chain_bad} broken links")

    tagged = pd.concat(tagged_parts, ignore_index=True) if tagged_parts else pd.DataFrame(
        columns=FRAME_COLUMNS + ["frame_label", "attack_type", "attack_id", "frame_source", "campaign_id"])
    if not attack_cfg and n_mal == 0:
        for cid, name in [("A01", "attack ground truth"), ("A02", "attack windows"), ("A03", "attack counts"),
                          ("A04", "flooding"), ("A05", "fuzzy"), ("A06", "malfunction"), ("A07", "replay")]:
            r.na(cid, name, "no attacks configured")
    else:
        _attack_checks(r, tagged, drops, att, afr, rep, attack_cfg, fleet, profiles)
    _campaign_checks(r, meta, tagged, drops, att, camp, memb, ovl, attack_cfg, triggers)

    # ======================= reproducibility ======================================================
    absent = [k for k in REQUIRED_METADATA if _get(meta, k) in (None, "", {}, [])]
    seeds_ok = (not attack_cfg) or (att.attack_seed.str.fullmatch(r"\d+").all() and len(att) == len(attack_cfg))
    r.ok("V23", "required metadata present; experiment and per-attack seeds saved", not absent and seeds_ok,
         f"seed={meta.get('random_seed')}, SUMO {meta['simulation']['sumo_version']}", f"missing: {absent}, seeds_ok={seeds_ok}")
    from .version import SCHEMA_VERSION
    r.ok("V27", f"schema version matches this validator ({SCHEMA_VERSION})",
         _get(meta, "versions.schema_version") == SCHEMA_VERSION,
         f"schema {SCHEMA_VERSION}, generator {_get(meta, 'versions.generator_version')}, dataset {_get(meta, 'versions.dataset_version')}",
         f"session schema {_get(meta, 'versions.schema_version')} is not {SCHEMA_VERSION}: validate with the matching code version")
    snap_bad = [n for n, h in meta["config_sha256"].items()
                if not (p["snapshot"] / n).exists() or sha256(p["snapshot"] / n) != h]
    r.ok("V24", "configuration snapshot saved and hashes match", not snap_bad, f"{len(meta['config_sha256'])} files", f"bad: {snap_bad}")
    if not _get(meta, "git.commit"):
        r.add("V25", "code version recorded (git commit)", "WARN", "no git commit recorded")
    elif _get(meta, "git.dirty"):
        r.add("V25", "code version recorded (git commit)", "WARN", f"{meta['git']['commit'][:10]} with uncommitted changes")
    else:
        r.add("V25", "code version recorded (git commit)", "PASS", meta["git"]["commit"][:10])

    # ======================= informational statistics ============================================
    r.info["frames_per_vehicle"] = dict(sorted(info_fpv.items()))
    r.info["frames_by_label"] = dict(sorted(info_fbl.items()))
    r.info["dropped_by_vehicle_label"] = ({f"{v}/{l}": int(n) for (v, l), n in drops.groupby(["vehicle_id", "frame_label"]).size().items()}
                                          if len(drops) else {})
    r.info["queue_delay_us"] = dict(sorted(info_qd.items()))
    r.info["bus_utilization"] = {ch: {"overall": round(c["utilization_overall"], 4), "peak_100ms": round(max(c["utilization_bins"]), 4)}
                                 for ch, c in bstats["channels"].items()}
    if cap_all_set and info_cap:
        r.info["capture_offset_us"] = dict(sorted(info_cap.items()))
        if max(v["p99"] for v in r.info["capture_offset_us"].values()) > 5000:
            r.add("V26", "capture jitter (p99 capture offset vs modelled transmission end)", "WARN", "> 5 ms; host load or VM scheduling")
        else:
            r.add("V26", "capture jitter (p99 capture offset vs modelled transmission end)", "PASS", "<= 5 ms for all vehicles")
    r.info["attack_windows"] = bstats.get("attack_windows", [])
    return r


class _UidSet:
    """Frame-UID multiset in compact form: UIDs of the form <session>-F<9 digits> are kept as an integer bitmap/counter,
    anything else in a small Python set (so duplicates and set equality are exact)."""

    def __init__(self, sid: str):
        self.prefix = f"{sid}-F"
        self.counts = np.zeros(0, dtype=np.uint8)
        self.other: dict[str, int] = {}
        self.duplicates = 0

    def add(self, uids) -> None:
        s = pd.Series(uids, dtype=object).astype(str)
        std = s.str.startswith(self.prefix) & (s.str.len() == len(self.prefix) + 9) & s.str[len(self.prefix):].str.isdigit()
        idx = s[std].str[len(self.prefix):].astype(np.int64).to_numpy()
        if idx.size:
            need = int(idx.max()) + 1
            if need > self.counts.size:
                grown = np.zeros(max(need, 2 * self.counts.size), dtype=np.uint8)
                grown[:self.counts.size] = self.counts
                self.counts = grown
            uniq, cnt = np.unique(idx, return_counts=True)
            prior = self.counts[uniq] > 0
            self.duplicates += int(np.where(prior, cnt, cnt - 1).sum())   # = pandas duplicated().sum()
            self.counts[uniq] = np.minimum(self.counts[uniq].astype(np.int64) + cnt, 2).astype(np.uint8)
        for u in s[~std]:
            self.duplicates += int(u in self.other)
            self.other[u] = self.other.get(u, 0) + 1

    def same_as(self, other: "_UidSet") -> bool:
        n = max(self.counts.size, other.counts.size)
        a = np.zeros(n, dtype=bool)
        b = np.zeros(n, dtype=bool)
        a[:self.counts.size] = self.counts > 0
        b[:other.counts.size] = other.counts > 0
        return bool((a == b).all()) and set(self.other) == set(other.other)


def _attack_checks(r, f, drops, att, afr, rep, attack_cfg, fleet, profiles):
    mal = f[f.frame_label == "malicious"]
    ids = set(att.attack_id)
    r.ok("A01", "every malicious frame/drop has an attack_id that exists in attacks.csv; every configured attack present",
         set(mal.attack_id) <= ids and set(drops[drops.frame_label == "malicious"].attack_id) <= ids
         and ids == set(attack_cfg) and set(afr.frame_uid) == set(mal.frame_uid),
         f"{len(ids)} attacks, {len(mal)} malicious frames", "dangling or missing attack ids")

    win_err = []
    for a in att.itertuples():
        c = attack_cfg[a.attack_id]
        start = _start_ns(c)
        if int(a.start_ns) != start:
            win_err.append(f"{a.attack_id} start")
        if "duration_ns" in c or c["type"] != "replay":
            dur = int(c["duration_ns"]) if "duration_ns" in c else round(float(c["duration_s"]) * 1e9)
            if int(a.end_ns) != start + dur:
                win_err.append(f"{a.attack_id} end")
        if a.campaign_id != (c.get("campaign_id") or "None"):
            win_err.append(f"{a.attack_id} campaign")
        gen = pd.concat([mal[mal.attack_id == a.attack_id].sim_time_ns,
                         drops[drops.attack_id == a.attack_id].sim_time_ns]) if len(drops) else mal[mal.attack_id == a.attack_id].sim_time_ns
        if len(gen) and not (gen.min() >= int(a.start_ns) and gen.max() < int(a.end_ns)):
            win_err.append(f"{a.attack_id} frames outside window")
        if f[f.attack_id == a.attack_id].vehicle_id.ne(a.vehicle_id).any():
            win_err.append(f"{a.attack_id} wrong vehicle")
    r.ok("A02", "attack start/end match configuration; every attack frame generated inside its window on its vehicle",
         not win_err, "all windows consistent", win_err)

    cnt_err = []
    for a in att.itertuples():
        n_cap = int((mal.attack_id == a.attack_id).sum())
        n_drop = int((drops.attack_id == a.attack_id).sum()) if len(drops) else 0
        if not (int(a.generated) == int(a.transmitted) + int(a.dropped) and int(a.captured) == n_cap
                and int(a.dropped) == n_drop and int(a.transmitted) == n_cap
                and int(a.queue_dropped) + int(a.expired_dropped) == int(a.dropped)):
            cnt_err.append(f"{a.attack_id}: gen={a.generated} tx={a.transmitted} drop={a.dropped}/{n_drop} cap={a.captured}/{n_cap}")
    silent = [a.attack_id for a in att.itertuples() if int(a.generated) == 0]
    r.ok("A08", "every configured attack generated at least one frame", not silent,
         f"{len(att)} attacks", f"no frames: {silent}")
    r.ok("A03", "per attack: generated = transmitted + dropped; transmitted = captured; matches frame files",
         not cnt_err, "; ".join(f"{a.attack_id}: gen={a.generated} tx={a.transmitted} drop={a.dropped}" for a in att.itertuples()),
         cnt_err)

    def frames_of(kind):
        return {a: c for a, c in attack_cfg.items() if c["type"] == kind}

    fl = frames_of("flooding")
    if fl:
        bad = 0
        for aid, c in fl.items():
            p = c["params"]
            g = mal[mal.attack_id == aid]
            want_id = int(p.get("can_id", 0))
            bad += int((g.can_id.map(lambda s: int(s, 16)) != want_id).sum())
            bad += int((g.dlc != int(p.get("dlc", 8))).sum())
            if p.get("payload", "zeros") == "zeros":
                bad += int((g.payload != "00" * int(p.get("dlc", 8))).sum())
            elif p.get("payload") != "random":
                bad += int((g.payload != str(p["payload"]).upper()).sum())
            gen_all = pd.concat([g.sim_time_ns, drops[drops.attack_id == aid].sim_time_ns]) if len(drops) else g.sim_time_ns
            period = round(1e9 / float(p["rate_hz"]))
            bad += int((gen_all.sort_values().diff().dropna() != period).sum())
        r.ok("A04", "flooding frames: configured ID, DLC, payload and exact generation period", bad == 0, f"{len(fl)} attack(s)", f"{bad} violations")
    else:
        r.na("A04", "flooding", "no flooding attack")

    fz = frames_of("fuzzy")
    if fz:
        bad = 0
        for aid, c in fz.items():
            p, g = c["params"], mal[mal.attack_id == aid]
            ids_ = g.can_id.map(lambda s: int(s, 16))
            lo, hi = p.get("id_range", [0, 0x7FF])
            if p["mode"] == "payload":
                bad += int((ids_ != int(p["can_id"])).sum())
            else:
                bad += int((~ids_.between(int(lo), int(hi))).sum())
            if p["mode"] == "id":
                dlc = 8 if p.get("dlc", 8) == "random" else int(p.get("dlc", 8))
                bad += int((g.payload != (bytes(dlc).hex().upper() if p.get("payload", "zeros") == "zeros" else str(p["payload"]).upper())).sum())
            if p.get("dlc", 8) != "random":
                bad += int((g.dlc != int(p.get("dlc", 8))).sum())
            bad += int((afr[afr.attack_id == aid].fuzzy_mode != p["mode"]).sum())
        r.ok("A05", "fuzzy frames respect the configured mode (what is randomised, ID range, DLC)", bad == 0,
             ", ".join(f"{a}:{c['params']['mode']}" for a, c in fz.items()), f"{bad} violations")
    else:
        r.na("A05", "fuzzy", "no fuzzy attack")

    mf = frames_of("malfunction")
    if mf:
        bad, n = 0, 0
        for aid, c in mf.items():
            p = c["params"]
            prof = profiles[fleet[c["vehicle"]]["profile"]]
            msg = _dbc(prof["dbc"]).get_message_by_name(p["message"])
            sig = msg.get_signal_by_name(p["signal"])
            spec_signals = next(m["signals"] for m in prof["messages"] if m["name"] == p["message"])
            g = mal[mal.attack_id == aid].merge(afr[["frame_uid", "expected_value", "malicious_value", "original_payload"]], on="frame_uid")
            s0 = _start_ns(c)
            dur = int(c["duration_ns"]) if "duration_ns" in c else round(float(c["duration_s"]) * 1e9)
            for row in g.itertuples():
                n += 1
                d = msg.decode(bytes.fromhex(row.payload), decode_choices=False)
                got, exp = float(d[p["signal"]]), float(row.expected_value)
                m = p["manipulation"]
                if m["strategy"] == "constant":
                    want = float(m["value"])
                elif m["strategy"] == "offset":
                    want = exp + float(m["offset"])
                elif m["strategy"] == "scale":
                    want = exp * float(m["factor"])
                else:
                    want = float(m["from"]) + (float(m["to"]) - float(m["from"])) * (row.sim_time_ns - s0) / dur
                if m["strategy"] in ("offset", "scale"):         # generator 2.0.0: saturation at the signal range
                    want = min(max(want, sig.minimum), sig.maximum)
                bad += int(abs(got - want) > sig.scale / 2 + 1e-9 or abs(got - float(row.malicious_value)) > 1e-9)
                bad += int(int(row.can_id, 16) != msg.frame_id)
                if p.get("mode", "inject") == "replace":
                    orig = msg.decode(bytes.fromhex(row.original_payload), decode_choices=False)
                    bad += int(abs(float(orig[p["signal"]]) - exp) > 1e-9)
                    chk = {s for s, q in spec_signals.items() if q.startswith("checksum:")}      # 3.1: recomputed by the attacker
                    bad += int(any(orig[k] != d[k] for k in orig if k != p["signal"] and k not in chk))
                    bad += int(bool(chk) and seal(_Spec(spec_signals), msg, bytes.fromhex(row.payload)) != bytes.fromhex(row.payload))
        r.ok("A06", "malfunction frames: target message ID; decoded signal = configured manipulation (within DBC resolution)",
             bad == 0, f"{n} frames checked", f"{bad} violations")
    else:
        r.na("A06", "malfunction", "no malfunction attack")

    if frames_of("replay"):
        bad = 0
        fi = f.set_index("frame_uid")
        rp = rep.copy()
        missing = int((~rp.original_frame_uid.isin(fi.index)).sum())
        ok = rp[rp.original_frame_uid.isin(fi.index)]
        for row in ok.itertuples():
            o, rpl = fi.loc[row.original_frame_uid], fi.loc[row.replay_frame_uid]
            c = attack_cfg[row.attack_id]["params"]
            w0, w1 = _window_ns(c)
            start = _start_ns(attack_cfg[row.attack_id])
            off = round(float(c.get("time_offset_ms", 0)) * 1e6)
            bad += int(o.frame_label != "benign" or o.vehicle_id != row.source_vehicle or rpl.vehicle_id != row.target_vehicle)
            bad += int(o.payload != rpl.payload or o.can_id != rpl.can_id or row.original_payload != row.replayed_payload)
            bad += int(not (w0 <= o.tx_end_ns < w1))
            bad += int(rpl.sim_time_ns != start + (o.tx_end_ns - w0) + off)
        n_replay = int((mal.attack_type == "replay").sum())
        r.ok("A07", "replay frames reference valid benign originals in the window; same ID+payload; exact time shift",
             bad == 0 and missing == 0 and len(rp) == n_replay, f"{len(rp)} replayed frames linked",
             f"{bad} violations, {missing} missing originals, map={len(rp)} vs frames={n_replay}")
    else:
        r.na("A07", "replay", "no replay attack")


TRIGGER_STATE = {"speed_kmh": lambda st: st.speed_mps.astype(float) * 3.6, "accel_mps2": lambda st: st.accel_mps2.astype(float)}


def _trigger_checks(r, meta, p, attack_cfg) -> dict:
    """V29 (generator 2.0.0): every condition-triggered attack started at a SUMO step >= its arm time, either at the
    first step whose state satisfied the condition or at arm + timeout. Returns {attack_id: trigger_ns} and rewrites
    attack_cfg so the remaining checks compare against the realised start (duration unchanged)."""
    runtime = {a["attack_id"]: a for a in meta.get("attacks_runtime") or [] if a.get("arm_ns") is not None}
    if not runtime:
        return {}
    step = meta["simulation"]["step_length_ns"]
    st = session_groups.read_filtered(p["states"], "vehicle_id", {a["vehicle_id"] for a in runtime.values()})
    st["sim_time_ns"] = st.sim_time_ns.astype("int64")
    bad, out = [], {}
    for aid, a in runtime.items():
        trig = attack_cfg[aid]["params"]["trigger"]
        arm, t = int(a["arm_ns"]), a.get("trigger_ns")
        if t is None:
            bad.append(f"{aid} never triggered")
            continue
        t = int(t)
        g = st[st.vehicle_id == a["vehicle_id"]].sort_values("sim_time_ns")
        x = TRIGGER_STATE[trig["quantity"]](g)
        met = x >= float(trig["value"]) if trig["op"] == ">=" else x <= float(trig["value"])
        cand = g.sim_time_ns[(g.sim_time_ns >= arm) & met.values]
        timeout_at = g.sim_time_ns[g.sim_time_ns >= arm + round(float(trig.get("timeout_s", 30.0)) * 1e9)]
        eligible = ([int(cand.iloc[0])] if len(cand) else []) + ([int(timeout_at.iloc[0])] if len(timeout_at) else [])
        first = min(eligible) if eligible else None
        if t != first or t < arm or t % step:
            bad.append(f"{aid} trigger {t} != first eligible step {first}")
        if bool(a.get("trigger_timeout")) != (not len(cand) or int(cand.iloc[0]) > t):
            bad.append(f"{aid} timeout flag")
        out[aid] = t
        c = attack_cfg[aid]
        dur = int(c["duration_ns"]) if "duration_ns" in c else round(float(c["duration_s"]) * 1e9)
        c["start_ns"], c["duration_ns"] = t, dur
    r.ok("V29", "condition-triggered attacks start at the first SUMO step >= arm time whose own vehicle state meets the "
         "condition (or at arm + timeout)", not bad, f"{len(out)} triggered attacks", bad)
    return out


def _start_ns(c: dict) -> int:
    return int(c["start_ns"]) if "start_ns" in c else round(float(c["start_s"]) * 1e9)


def _window_ns(p: dict) -> tuple[int, int]:
    if "window_ns" in p:
        return int(p["window_ns"][0]), int(p["window_ns"][1])
    return round(float(p["window_s"][0]) * 1e9), round(float(p["window_s"][1]) * 1e9)


def _expiry_checks(r, frame_violations, drops, fleet, profiles, bus_totals):
    """frame_violations: transmitted frames whose queue delay exceeded their vehicle's deadline (counted per group)."""
    bad, n_exp = int(frame_violations), 0
    pol = {v: profiles[fleet[v]["profile"]]["bus"] for v in fleet}
    if len(drops):
        for d in drops.itertuples():
            cfg = pol[d.vehicle_id]
            if d.drop_kind == "expired_drop":
                n_exp += 1
                bad += int(cfg.get("expiry_policy", "retain") != "deadline"
                           or int(d.drop_time_ns) != int(d.sim_time_ns) + round(cfg["max_frame_age_ms"] * 1e6)
                           or not d.reason.startswith("expired"))
            else:
                bad += int(d.drop_kind != "queue_drop" or not d.reason.startswith("queue_full"))
    totals_ok = all(v.get("queue_dropped", 0) + v.get("expired_dropped", 0) == v["dropped"] for v in bus_totals.values())
    policies = sorted({f"{c.get('expiry_policy', 'retain')}"
                       + (f"({c['max_frame_age_ms']} ms)" if c.get("expiry_policy") == "deadline" else "") for c in pol.values()})
    r.ok("B07", "frame expiry: no frame transmitted after its deadline; expired drops at generation + max age; "
                "queue_drop / expired_drop counted separately", bad == 0 and totals_ok,
         f"policy {policies}; expired drops={n_exp}, queue drops={len(drops) - n_exp}", f"{bad} violations, totals_ok={totals_ok}")


def _campaign_checks(r, meta, f, drops, att, camp, memb, ovl, attack_cfg, triggers=None):
    raw = meta.get("campaign_configuration") or []
    sched = build_schedule(raw, meta["random_seed"], list({v["vehicle_id"] for v in meta["fleet"]["vehicles"]}))
    for c in sched:                           # generator 2.0.0: triggered members start when their trigger fired
        for m in c.members:
            if triggers and m.attack_id in triggers:
                dur = m.end_ns - m.start_ns
                m.start_ns, m.end_ns = triggers[m.attack_id], triggers[m.attack_id] + dur
                m.relative_delay_ns = m.start_ns - c.start_ns
    iso = [a for a in attack_cfg.values() if not a.get("campaign_id")]
    probs = check_scenario(meta["scenario_id"], iso, sched)
    r.ok("C00", f"scenario {meta['scenario_id']} consistent with its definition", not probs,
         f"{len(sched)} campaigns ({sum(c.coordinated for c in sched)} coordinated), {len(iso)} isolated attacks", probs)
    if not raw:
        r.na("C01", "campaign checks", "no campaigns configured")
        r.ok("C02", "no campaign ground truth without campaign configuration",
             camp.empty and memb.empty and ovl.empty and set(att.campaign_id) <= {"None"}, "empty", "unexpected campaign rows")
        return
    want = {c.campaign_id: c for c in sched}
    r.ok("C01", "every configured campaign exists exactly once in campaigns.csv (and nothing else)",
         sorted(camp.campaign_id) == sorted(want), sorted(want), f"file={sorted(camp.campaign_id)}")

    # membership: exactly the configured targets, one attack each, attacks.csv agrees
    exp_m = {(m.campaign_id, m.vehicle_id, m.attack_id) for c in sched for m in c.members}
    got_m = set(zip(memb.campaign_id, memb.vehicle_id, memb.attack_id))
    att_m = {(a.campaign_id, a.vehicle_id, a.attack_id) for a in att.itertuples() if a.campaign_id != "None"}
    r.ok("C02", "membership = configured targets; every attack referencing a campaign is a member (no merging, no omission)",
         exp_m == got_m == att_m and not memb.duplicated(["campaign_id", "vehicle_id"]).any(),
         f"{len(exp_m)} memberships", f"config-only={exp_m - got_m}, file-only={got_m - exp_m}, attacks={att_m ^ exp_m}")

    # logical timing exactly as configured (independent of queueing / capture)
    t_err = []
    for c in sched:
        row = camp[camp.campaign_id == c.campaign_id].iloc[0]
        if int(row.campaign_start_ns) != c.start_ns or int(row.campaign_end_ns) != c.end_ns:
            t_err.append(f"{c.campaign_id} campaign start/end")
        if row.coordinated != str(c.coordinated).lower() or int(row.vehicle_count) != len(c.members):
            t_err.append(f"{c.campaign_id} attributes")
        for m in c.members:
            mr = memb[(memb.campaign_id == c.campaign_id) & (memb.vehicle_id == m.vehicle_id)].iloc[0]
            if (int(mr.vehicle_attack_start_ns), int(mr.vehicle_attack_end_ns), int(mr.relative_delay_ns)) != (m.start_ns, m.end_ns, m.relative_delay_ns):
                t_err.append(f"{c.campaign_id}/{m.vehicle_id}")
            a = att[att.attack_id == m.attack_id].iloc[0]
            if (int(a.start_ns), int(a.end_ns)) != (m.start_ns, m.end_ns):
                t_err.append(f"{m.attack_id} attack window")
        cfgc = c.raw
        if c.delay_pattern == "simultaneous" and any(m.relative_delay_ns for m in c.members):
            t_err.append(f"{c.campaign_id} simultaneous but non-zero delay")
        if c.delay_pattern == "fixed" and [m.relative_delay_ns for m in c.members] != [round(float(x) * 1e9) for x in cfgc["relative_delays_s"]]:
            t_err.append(f"{c.campaign_id} fixed delays differ from configuration")
    r.ok("C03", "campaign/member start, end and relative delays equal configuration exactly (ns), simultaneous => 0, fixed => configured",
         not t_err, "all exact", t_err)

    # the injected traffic really starts on the logical timeline at the configured time
    obs_err, layer = [], {}
    gen = pd.concat([f[["attack_id", "sim_time_ns"]], drops[["attack_id", "sim_time_ns"]]]) if len(drops) else f[["attack_id", "sim_time_ns"]]
    gen = gen[gen.attack_id != "None"]
    first_gen = gen.groupby("attack_id").sim_time_ns.min()
    last_gen = gen.groupby("attack_id").sim_time_ns.max()
    mal = f[f.attack_id != "None"]
    first_tx, first_cap = mal.groupby("attack_id").tx_start_ns.min(), mal.groupby("attack_id").capture_time_ns.min()
    for c in sched:
        rows = []
        for m in c.members:
            fg = first_gen.get(m.attack_id)
            if fg is None:
                obs_err.append(f"{m.attack_id} produced no frames")
                continue
            if c.attack_type in ("flooding", "fuzzy") or (c.attack_type == "malfunction" and m.params.get("mode", "inject") == "inject"):
                phase = round(float(m.params.get("phase_ms", 0)) * 1e6)
                if fg != m.start_ns + phase:
                    obs_err.append(f"{m.attack_id} first generation {fg} != start {m.start_ns}+{phase}")
            elif fg < m.start_ns:
                obs_err.append(f"{m.attack_id} generated before start")
            if last_gen[m.attack_id] >= m.end_ns:
                obs_err.append(f"{m.attack_id} generated after end")
            rows.append((m.vehicle_id, m.relative_delay_ns, fg, first_tx.get(m.attack_id), first_cap.get(m.attack_id)))
        if len(rows) > 1:
            g0, t0, c0 = rows[0][2], rows[0][3], rows[0][4]
            layer[c.campaign_id] = [{"vehicle_id": v, "configured_delay_s": rel / 1e9,
                                     "first_generation_delay_s": (g - g0) / 1e9,
                                     "first_transmission_delay_s": None if t is None or t0 is None else (t - t0) / 1e9,
                                     "first_capture_delay_s": None if cp is None or c0 is None else (cp - c0) / 1e9}
                                    for v, rel, g, t, cp in rows]
    r.ok("C04", "observed attack traffic lies inside each member's logical window; grid attacks start exactly at the configured time",
         not obs_err, f"{len(first_gen)} attacks checked", obs_err)
    r.info["campaign_delay_by_layer"] = layer
    # timing-layer independence: ground truth equals configuration even where transmission/capture delays differ
    diffs = [abs(x["first_capture_delay_s"] - x["configured_delay_s"]) for v in layer.values() for x in v
             if x["first_capture_delay_s"] is not None]
    r.ok("C05", "ground-truth delays come from the logical timeline only (unchanged by CAN queueing and capture jitter)",
         not t_err, f"GT delay == configured for all members; capture-layer delays deviate up to "
                    f"{max(diffs) * 1e3 if diffs else 0:.3f} ms and are NOT used", "see C03")

    indep_bad = [c.campaign_id for c in sched if not c.coordinated and len(c.members) != 1]
    shared = att[att.campaign_id != "None"].groupby("campaign_id").vehicle_id.nunique()
    merged = [cid for cid, n in shared.items() if n > 1 and not want[cid].coordinated]
    r.ok("C06", "independent campaigns are single-vehicle and never merged into a shared campaign",
         not indep_bad and not merged, f"{sum(not c.coordinated for c in sched)} independent campaigns",
         f"multi-vehicle independent={indep_bad}, merged={merged}")

    ov_bad = 0
    for c in sched:
        for o in pair_overlaps(c):
            g = ovl[(ovl.campaign_id == c.campaign_id) & (ovl.vehicle_a == o["vehicle_a"]) & (ovl.vehicle_b == o["vehicle_b"])]
            ov_bad += int(len(g) != 1 or int(g.iloc[0].start_delay_ns) != o["start_delay_ns"]
                          or abs(float(g.iloc[0].jaccard) - o["jaccard"]) > 1e-6)
    r.ok("C07", "pairwise start delays and interval overlaps (overlap, overlap/min duration, Jaccard) recomputed from configuration",
         ov_bad == 0 and len(ovl) == sum(len(pair_overlaps(c)) for c in sched), f"{len(ovl)} vehicle pairs", f"{ov_bad} mismatches")

    if len(drops):
        md_ = drops[drops.frame_label == "malicious"]
        ok = (md_.attack_id != "None").all() and md_.attack_id.isin(att.attack_id).all()
        r.ok("C08", "dropped/expired attack frames remain in ground truth with attack_id and campaign_id",
             bool(ok), f"{len(md_)} malicious drops ({int((md_.drop_kind == 'expired_drop').sum())} expired)", "unmapped drops")
    else:
        r.add("C08", "dropped/expired attack frames remain in ground truth", "PASS", "no drops occurred")


def write_report(r: Report, sid: str, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    j = out_dir / "validation_report.json"
    j.write_text(json.dumps({"session_id": sid, "overall": r.overall, "checks": r.checks, "info": r.info}, indent=2, default=str))
    lines = [f"# Validation report: {sid}", "", f"**Overall: {r.overall}**", "",
             "| ID | Check | Status | Detail |", "|---|---|---|---|"]
    lines += [f"| {c['id']} | {c['check']} | {c['status']} | {c['detail']} |" for c in r.checks]
    lines += ["", "## Statistics (informational)", "", "```json", json.dumps(r.info, indent=2, default=str), "```"]
    m = out_dir / "validation_report.md"
    m.write_text("\n".join(lines) + "\n")
    return j, m


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--session", required=True)
    ap.add_argument("--data", default=str(PROJECT_ROOT / "data"))
    a = ap.parse_args(argv)
    r = validate(a.session, Path(a.data))
    j, m = write_report(r, a.session, session_paths(Path(a.data), a.session)["out_dir"])
    for c in r.checks:
        print(f"[{c['status']:4s}] {c['id']} {c['check']}: {c['detail']}")
    print(f"OVERALL: {r.overall}\n{j}\n{m}")
    return 0 if r.overall == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
