"""fleetcan-sim-3.0 exporter: one generated (validated) session -> release layout (dataset3_design_proposal.md §8).

Applied here, after generation, from the session's privileged plan (scripts/fcs3_design.py):
  * observation: a vehicle's frames are kept only inside its online intervals (dynamic fleet membership);
  * benign anomalies that remove traffic: sensor dropout (one CAN ID) and ECU reset (all IDs of one ECU node);
  * clocks: bus time t (tx_end_ns, the 2.0.1 Timestamp) -> local time = epoch + t + o_v(t), o_v piecewise linear,
    continuous and monotone (resynchronisation is slewed);
  * opaque identifiers: session, vehicle, attack, campaign and event ids are hashes; no scenario word anywhere in
    observable paths or columns.
Layout under <release>/:
  observable/<sid>/v_<vid>.parquet        local_ts_ns int64, can_id uint16, dlc uint8, data binary (bus order)
  deployment_metadata/<sid>/uploads.parquet  per-vehicle upload batches (server receipt time); use is decision D-7
  deployment_metadata/<sid>/vehicle_profiles.csv  vehicle -> profile letter (local-IDS routing, G-13)
  deployment_metadata/<sid>/observation_schedule.json  long horizon only: session start and observation blocks
  labels/<sid>/v_<vid>.parquet            row-aligned with the observable file; privileged
  truth/<sid>/...                         ground-truth tables and the design plan; privileged
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

NS = 1_000_000_000
OBS_SCHEMA = pa.schema([("local_ts_ns", pa.int64()), ("can_id", pa.uint16()), ("dlc", pa.uint8()), ("data", pa.binary())])
OBSERVABLE_COLUMNS = [f.name for f in OBS_SCHEMA]
# Lossless encodings (pilot storage finding): monotone int64 times delta-packed, small-cardinality columns dictionary-coded
OBS_WRITE = {"compression": "zstd", "use_dictionary": ["can_id", "dlc"],
             "column_encoding": {"local_ts_ns": "DELTA_BINARY_PACKED"}}
LAB_WRITE = {"compression": "zstd", "use_dictionary": ["kind", "attack", "campaign", "event"],
             "column_encoding": {"row": "DELTA_BINARY_PACKED", "sim_time_ns": "DELTA_BINARY_PACKED"}}


def opaque(sid: str, kind: str, name: str, n: int = 12) -> str:
    return hashlib.sha256(f"fcs3|{sid}|{kind}|{name}".encode()).hexdigest()[:n]


def clock_offset_s(clock: dict, t_s: np.ndarray) -> np.ndarray:
    a = np.asarray(clock["anchors"], dtype=float)
    return np.interp(t_s, a[:, 0], a[:, 1])


def local_ns(epoch_s: float, clock: dict, t_ns: np.ndarray) -> np.ndarray:
    epoch_ns = int(round(epoch_s * NS))
    off = np.rint(clock_offset_s(clock, t_ns / NS) * NS).astype(np.int64)
    return epoch_ns + t_ns.astype(np.int64) + off


def keep_mask(t_ns, can_ids, online, removals) -> tuple[np.ndarray, int, int]:
    keep_online = np.zeros(len(t_ns), bool)
    for a, b in online:
        keep_online |= (t_ns >= round(a * NS)) & (t_ns < round(b * NS))
    rem = np.zeros(len(t_ns), bool)
    for r in removals:
        lo, hi = round(r["start_s"] * NS), round((r["start_s"] + r["duration_s"]) * NS)
        rem |= (t_ns >= lo) & (t_ns < hi) & np.isin(can_ids, r["can_ids"])
    return keep_online & ~rem, int((~keep_online).sum()), int((keep_online & rem).sum())


def upload_batches(sid, vehicle, vid, plan, online, epoch_s, clock, rng) -> list[dict]:
    """Batches close every B s of local time inside online intervals; server receipt = close (true time) + delay."""
    out = []
    B = plan["batch_period_s"]
    for a, b in online:
        t = a + plan["phase"] * B
        while t < b:
            d = float(plan["delay_median_s"] * math.exp(rng.normal(0.0, plan["delay_sigma_log"])))
            if rng.random() < plan["long_delay_p"]:
                d += float(math.exp(rng.uniform(math.log(plan["long_delay_s"][0]), math.log(plan["long_delay_s"][1]))))
            t_ns = np.array([round(t * NS)], dtype=np.int64)
            out.append({"vehicle": vid, "batch_close_local_ns": int(local_ns(epoch_s, clock, t_ns)[0]),
                        "server_receipt_ns": int(round(epoch_s * NS)) + int(t_ns[0]) + int(round(d * NS)),
                        "sync_status": clock["class"]})
            t += B
    return out


def export_session(design: dict, work: Path, release: Path, raw_sid: str | None = None) -> dict:
    """raw_sid: the generated session to read (an export VIEW of one simulation has its own sid; long horizon)."""
    sid = design["session_id"]
    plan, epoch = design["plan"], design["epoch_s"]
    raw = work / "raw" / (raw_sid or sid) / "can_frames.parquet"
    lab = work / "ground_truth" / (raw_sid or sid) / "frame_labels.parquet"
    frames = pq.read_table(raw, columns=["frame_uid", "vehicle_id", "tx_end_ns", "can_id", "dlc", "payload"]).to_pandas()
    labels = pq.read_table(lab, columns=["frame_uid", "frame_label", "attack_id", "campaign_id", "frame_source",
                                         "message_name"]).to_pandas()
    if len(frames) != len(labels):
        raise RuntimeError(f"{sid}: {len(frames)} frames vs {len(labels)} label rows")
    f = frames.merge(labels, on="frame_uid", how="left", validate="one_to_one")
    f["tx_end_ns"] = f.tx_end_ns.astype("int64")
    f["can_int"] = f.can_id.map(lambda s: int(s, 16)).astype("int64")
    f["dlc"] = f.dlc.astype("int64")

    vmap = {v: opaque(sid, "vehicle", v) for v in design["fleet"]}
    amap = {}                                                     # generator attack / campaign ids -> opaque
    for c in design["generator"]["campaigns"]:
        for v in c["targets"]:
            amap[f"{c['campaign_id']}_{v}"] = opaque(sid, "attack", f"{c['campaign_id']}_{v}")
    anomaly_ids = {an["anomaly_id"] for an in plan["anomalies"]}
    for a in design["generator"]["attacks"]:
        # One opaque id per object: benign anomalies that add traffic are hashed as "anomaly" (the same id as in
        # benign_anomalies.csv); synchronised-event frames as "event". (Pilot defect G-1: anomalies were hashed as
        # "event" here and as "anomaly" in the table, so label ids never joined.)
        kind = "attack" if a["type"] != "benign_event" else ("anomaly" if a["attack_id"] in anomaly_ids else "event")
        amap[a["attack_id"]] = opaque(sid, kind, a["attack_id"])
    lmap = {lc["logical_campaign"]: opaque(sid, "campaign", lc["logical_campaign"]) for lc in plan["logical_campaigns"]}
    removals = {}
    for an in plan["anomalies"]:
        if an["type"] in ("sensor_dropout", "ecu_reset"):
            removals.setdefault(an["vehicle"], []).append(an)

    out_obs, out_lab = release / "observable" / sid, release / "labels" / sid
    out_dep, out_truth = release / "deployment_metadata" / sid, release / "truth" / sid
    for d in (out_obs, out_lab, out_dep, out_truth):
        d.mkdir(parents=True, exist_ok=True)
    stats, uploads, obs_rows = {"removed_offline": 0, "removed_anomaly": 0, "kept": 0}, [], []
    ratios = {}                                   # G-5: realised attack-frame ratio per observable 100-frame window
    urng = np.random.default_rng(int(hashlib.sha256(f"{sid}|uploads".encode()).hexdigest()[:8], 16))
    for v, g in f.groupby("vehicle_id", sort=True):
        g = g.sort_values(["tx_end_ns", "frame_uid"])
        keep, off, rem = keep_mask(g.tx_end_ns.to_numpy(), g.can_int.to_numpy(), plan["online"][v], removals.get(v, []))
        stats["removed_offline"] += off
        stats["removed_anomaly"] += rem
        g = g[keep]
        stats["kept"] += len(g)
        starts = np.arange(0, len(g) - 100 + 1, 50) if len(g) >= 100 else np.empty(0, int)
        for aid in set(g.attack_id) - {"None"}:
            cs = np.concatenate([[0], np.cumsum((g.attack_id == aid).to_numpy())])
            cnt = cs[starts + 100] - cs[starts]
            w = cnt[cnt > 0] / 100.0
            ratios[aid] = (int(len(w)), float(np.median(w)) if len(w) else None, float(w.max()) if len(w) else None)
        ts = local_ns(epoch, plan["clocks"][v], g.tx_end_ns.to_numpy())
        if len(ts) > 1 and not (np.diff(ts) >= 0).all():
            raise RuntimeError(f"{sid}/{v}: local timestamps not monotone")
        vid = vmap[v]
        data = [bytes.fromhex(p) for p in g.payload]
        pq.write_table(pa.table({"local_ts_ns": pa.array(ts, pa.int64()), "can_id": pa.array(g.can_int, pa.uint16()),
                                 "dlc": pa.array(g.dlc, pa.uint8()), "data": pa.array(data, pa.binary())}, schema=OBS_SCHEMA),
                       out_obs / f"v_{vid}.parquet", **OBS_WRITE)
        kind = np.where(g.frame_source.isin(["attack_injection", "attack_modification"]), "attack",
                        np.where(g.frame_source == "benign_event", "event", "benign"))
        ev = g.message_name.where(g.frame_source == "benign_event", "").str.replace("EVT:", "", regex=False)
        gen_c = g.campaign_id.where(g.campaign_id != "None", "").str.split("__").str[0]
        pq.write_table(pa.table({
            "row": pa.array(np.arange(len(g)), pa.int64()), "kind": pa.array(kind),
            "attack": pa.array([amap.get(x, "") if x != "None" else "" for x in g.attack_id]),
            "campaign": pa.array([lmap.get(x, "") for x in gen_c]),
            "event": pa.array([amap.get(x, "") if x else "" for x in ev]),
            "sim_time_ns": pa.array(g.tx_end_ns, pa.int64())}), out_lab / f"v_{vid}.parquet", **LAB_WRITE)
        uploads += upload_batches(sid, v, vid, plan["uploads"][v], plan["online"][v], epoch, plan["clocks"][v], urng)
        obs_rows.append({"vehicle": vid, "frames": len(g)})
    pq.write_table(pa.Table.from_pylist(uploads), out_dep / "uploads.parquet", compression="zstd")
    # G-13: the operator knows each vehicle's profile (model line); routing to the per-profile local IDS is permitted
    # inference metadata. Only the profile letter is exposed, never the perturbed instance.
    pd.DataFrame([{"vehicle": vmap[v], "profile_routing": p.split("_")[-1]} for v, p in design["fleet"].items()]).to_csv(
        out_dep / "vehicle_profiles.csv", index=False)
    lh = plan.get("long_horizon")
    if lh:                                        # long horizon: the operator's observation schedule (same for C and I)
        (out_dep / "observation_schedule.json").write_text(json.dumps(
            {"session_start_local_ns": int(round(epoch * 1e9)), "blocks_s": lh["blocks"]}, indent=1))
    write_truth(design, f, vmap, amap, lmap, out_truth, stats, ratios)
    return stats


def _pattern(lc) -> str:
    t = lc["timing"]
    return t.get("pattern") or t.get("topology") or "simultaneous"


def write_truth(design, f, vmap, amap, lmap, out, stats, ratios=None) -> None:
    """Ground-truth tables (privileged). Times: sim (generation timeline) seconds and observed local ns."""
    sid, plan = design["session_id"], design["plan"]
    ratios = ratios or {}
    pair = plan.get("matched_pair") or {}
    gen_params = {f"{c['campaign_id']}_{v}": p for c in design["generator"]["campaigns"] for v, p in c["vehicle_params"].items()}
    gen_params.update({a["attack_id"]: a["params"] for a in design["generator"]["attacks"] if a["type"] != "benign_event"})
    lset = lambda t: opaque(sid, "lookalike_set", t) if t else ""                      # noqa: E731

    def extra(gen_aid, lc, m):
        """G-2 / G-3 / G-4 / G-5 / G-8 fields of one attack row."""
        n_w, r_med, r_max = ratios.get(gen_aid, (0, None, None))
        return {"procedure_id": lc["procedure_id"] if lc else m["procedure_id"],
                "homogeneity": lc["homogeneity"] if lc else "", "public_tool": (not lc) and bool(m.get("public_tool")),
                "pattern": _pattern(lc) if lc else "", "s6_pattern": lc["timing"].get("s6_pattern", "") if lc else "",
                "lookalike_set": "" if lc else lset(m.get("set")),
                "matched_pair": pair.get("pair_id", "") if (lc and lc["group"] in ("MP", "LH"))
                or (not lc and m.get("set") in ("M", "H")) else "",
                "block": m.get("block", ""), "delta_s": (plan.get("long_horizon") or {}).get("delta_s", ""),
                "attack_windows": n_w, "realised_ratio_median": r_med, "realised_ratio_max": r_max,
                "generation_params": json.dumps(gen_params.get(gen_aid, {}), sort_keys=True, default=str)}
    att = f[f.frame_source.isin(["attack_injection", "attack_modification"])]
    rows = []
    obs_window = {}
    for aid, g in att.groupby("attack_id"):
        obs_window[aid] = (int(g.tx_end_ns.min()), int(g.tx_end_ns.max()), len(g))
    member_of = {}
    for lc in plan["logical_campaigns"]:
        for m in lc["members"]:
            gid = lc["logical_campaign"] if m["burst"] == 0 else f"{lc['logical_campaign']}__b{m['burst'] + 1}"
            member_of[f"{gid}_{m['vehicle']}"] = (lc, m)
    for ind in plan["independent_attacks"]:
        member_of[f"{ind['attack']}_{ind['vehicle']}"] = (None, ind)
        member_of[ind["attack"]] = (None, ind)                    # isolated (S1) attacks keep their own id
    for gen_aid, oid in amap.items():
        if gen_aid not in member_of:
            continue
        lc, m = member_of[gen_aid]
        v = m["vehicle"]
        fam = lc["family"] if lc else m["family"]
        lo, hi, n = obs_window.get(gen_aid, (None, None, 0))
        rows.append({"session": sid, "attack": oid, "vehicle": vmap[v], "family": fam,
                     "campaign": lmap[lc["logical_campaign"]] if lc else "", "coordinated": bool(lc),
                     "variant": "" if lc else m["variant"], "burst": m.get("burst", 0),
                     "start_s": m["start_s"], "end_s": m["start_s"] + m["duration_s"], "duration_s": m["duration_s"],
                     "ratio_level": m.get("ratio_level", lc["ratio_level"] if lc else None),
                     "frames_generated_captured": n, "first_frame_s": lo / NS if lo else None,
                     "last_frame_s": hi / NS if hi else None, "censored": m["start_s"] + m["duration_s"] > design["T_obs_s"],
                     **extra(gen_aid, lc, m)})
    for lc in plan["logical_campaigns"]:             # scheduled after the observation horizon: never generated
        for m in lc["members"]:
            if m.get("beyond_horizon"):
                rows.append({"session": sid, "attack": "", "vehicle": vmap[m["vehicle"]], "family": lc["family"],
                             "campaign": lmap[lc["logical_campaign"]], "coordinated": True, "variant": "",
                             "burst": m["burst"], "start_s": m["start_s"], "end_s": m["start_s"] + m["duration_s"],
                             "duration_s": m["duration_s"], "ratio_level": m.get("ratio_level", lc["ratio_level"]),
                             "frames_generated_captured": 0, "censored": True, **extra("", lc, m)})
    for m in plan["independent_attacks"]:
        if m.get("beyond_horizon"):
            rows.append({"session": sid, "attack": "", "vehicle": vmap[m["vehicle"]], "family": m["family"],
                         "campaign": "", "coordinated": False, "variant": m["variant"], "burst": 0,
                         "start_s": m["start_s"], "end_s": m["start_s"] + m["duration_s"], "duration_s": m["duration_s"],
                         "ratio_level": m["ratio_level"], "frames_generated_captured": 0, "censored": True,
                         **extra("", None, m)})
    for r_ in rows:
        r_["beyond_horizon"] = r_["attack"] == ""
    pd.DataFrame(rows).to_csv(out / "attacks.csv", index=False)
    camps = []
    for lc in plan["logical_campaigns"]:
        camps.append({"session": sid, "campaign": lmap[lc["logical_campaign"]], "group": lc["group"], "family": lc["family"],
                      "K": lc["K"], "command_s": lc["command_s"], "homogeneity": lc["homogeneity"],
                      "ratio_level": lc["ratio_level"], "stop_command": lc["stop_command"],
                      "duration_median_s": lc["duration_law"]["median_s"], "duration_cv": lc["duration_law"]["cv"],
                      "pattern": _pattern(lc), "s6_pattern": lc["timing"].get("s6_pattern", ""),
                      "procedure_id": lc["procedure_id"],
                      "matched_pair": pair.get("pair_id", "") if lc["group"] in ("MP", "LH") else "",
                      "timing": json.dumps(lc["timing"], default=str)})
    pd.DataFrame(camps).to_csv(out / "campaigns.csv", index=False)
    ls = [{"session": sid, "lookalike_set": lset(x["set"]), "variant": x["variant"], "k": x["k"], "family": x["family"],
           "public_tool": x["public_tool"], "matched_pair": x.get("matched_pair", ""),
           "parameters": json.dumps({k: v for k, v in x.items() if k not in ("set", "variant", "k", "family", "public_tool",
                                                                              "matched_pair")}, default=str)}
          for x in plan.get("lookalike_sets", [])]
    pd.DataFrame(ls, columns=["session", "lookalike_set", "variant", "k", "family", "public_tool", "matched_pair",
                              "parameters"]).to_csv(out / "lookalike_sets.csv", index=False)
    evs = []
    for ev in plan["sync_events"]:
        for x in ev["per_vehicle"]:
            evs.append({"session": sid, "event": ev["event_id"], "type": ev["type"], "vehicle": vmap[x["vehicle"]],
                        "start_s": x["start_s"], "duration_s": x["duration_s"], "frame_tag": amap.get(x["event_frame_id"], "")})
    pd.DataFrame(evs, columns=["session", "event", "type", "vehicle", "start_s", "duration_s", "frame_tag"]).to_csv(
        out / "sync_events.csv", index=False)
    an = [{"session": sid, "anomaly": opaque(sid, "anomaly", a["anomaly_id"]), "vehicle": vmap[a["vehicle"]],
           "type": a["type"], "start_s": a["start_s"], "duration_s": a["duration_s"],
           "adds_traffic": a["type"] in ("diag_session", "bus_load_spike")} for a in plan["anomalies"]]
    pd.DataFrame(an, columns=["session", "anomaly", "type", "vehicle", "start_s", "duration_s", "adds_traffic"]).to_csv(
        out / "benign_anomalies.csv", index=False)
    inst = design.get("instances") or {}
    veh = [{"session": sid, "vehicle": vmap[v], "profile": p, "instance": inst.get(v, ""),
            "clock_class": plan["clocks"][v]["class"],
            "drift_ppm": plan["clocks"][v]["drift_ppm"], "offset0_s": plan["clocks"][v]["anchors"][0][1],
            "online": json.dumps(plan["online"][v])} for v, p in design["fleet"].items()]
    pd.DataFrame(veh).to_csv(out / "vehicles.csv", index=False)
    sess = {k: design[k] for k in ("session_id", "seed", "group", "scenario_id", "N", "T_obs_s", "network",
                                   "clock_class", "epoch_s", "dynamic_membership", "anomaly_rate_per_vehicle_h", "spec")}
    sess["split"] = design.get("split", "")                                            # G-12
    sess["matched_pair"] = pair or None
    sess["view"] = design.get("view", "")                                           # long horizon: continuous | sparse
    sess["source_session"] = design.get("source_session", "")
    sess["export_stats"] = stats
    (out / "session.json").write_text(json.dumps(sess, indent=1, default=str))
    (out / "design_plan.json").write_text(json.dumps({"generator": design["generator"], "plan": plan,
                                                     "vehicle_map": vmap, "attack_map": amap, "campaign_map": lmap},
                                                    default=str))
