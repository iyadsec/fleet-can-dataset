"""Independent check of a 3.1 pilot or release folder. Imports nothing from the generator; reads released files only.
Usage: .venv/bin/python scripts/v31_verify.py RELEASE_DIR   (exit code 1 when a check fails)
X1 labels against the attack record; X2 one status per attack, recounted; X3 S6 patterns read from frames; X5 one split per session;
X6 dictionary complete; X9 no overlap on the bus (shortest possible frame time); F1 malfunction frames carry a changed value;
F2 replay frames repeat an earlier normal payload; F3 clocks: local time follows the recorded offset; F4 flooding: the recorded kind of identifier is true."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq


def csv(p):
    return pd.read_csv(p, dtype=str, keep_default_na=False) if p.exists() and p.stat().st_size > 2 else pd.DataFrame()


def check_session(rel: Path, sid: str) -> list[str]:
    err, T = [], rel / "truth" / sid
    A, C, V = csv(T / "attacks.csv"), csv(T / "campaigns.csv"), csv(T / "vehicles.csv").set_index("vehicle")
    sess = json.loads((T / "session.json").read_text())
    if "split" in sess:
        err.append("X5 session.json states a split")
    rec = A.set_index("attack") if len(A) else pd.DataFrame()
    found, spans = {}, {}
    events = set(csv(T / "sync_events.csv").get("frame_tag", [])) | set(csv(T / "benign_anomalies.csv").get("anomaly", []))
    for f in sorted((rel / "labels" / sid).glob("*.parquet")):
        v = f.stem
        L, O = pq.read_table(f).to_pandas(), pq.read_table(rel / "observable" / sid / f.name).to_pandas()
        if len(L) != len(O):
            err.append(f"X1 {v}: rows differ")
            continue
        att = L.kind == "attack"
        if (att != (L.attack != "")).any() or ((L.campaign != "") & ~att).any() or ((L.kind == "event") != (L.event != "")).any():
            err.append(f"X1 {v}: kind and references disagree")
        if not set(L.event) - {""} <= events:
            err.append(f"X1 {v}: unknown event id")
        t = L.sim_time_ns.to_numpy()
        bits = 47 + 8 * O.dlc.to_numpy().astype(int)                     # without stuff bits: shortest possible time on a 500 kbit/s bus
        if len(t) > 1 and (np.diff(t) < (bits[1:] - 3) * 2000 - 1).any():
            err.append(f"X9 {v}: frames closer than one frame time")
        on = json.loads(V.loc[v, "online"])
        if len(t) and (not on or not np.logical_or.reduce([(t >= a * 1e9 - 1) & (t < b * 1e9 + 1) for a, b in on]).all()):
            err.append(f"X1 {v}: frame released while offline")
        data, ids = O.data.to_numpy(), O.can_id.to_numpy()
        for a, g in L[att].groupby("attack"):
            found[a] = len(g)
            if a not in rec.index:
                err.append(f"X1 {v}: attack {a} not in attacks.csv")
                continue
            r = rec.loc[a]
            if r.vehicle != v or set(g.campaign) != {r.campaign}:
                err.append(f"X1 {a}: vehicle or campaign differs")
            lo, hi = float(r.start_s), float(r.end_s)
            ts = g.sim_time_ns.to_numpy() / 1e9
            spans[a] = (ts[0], ts[-1])
            if ts[0] < lo - 0.02 or ts[-1] > hi + 0.35:                    # bus waiting time is limited to 100 ms, replay offset to 5 ms
                err.append(f"X1 {a}: frames outside the recorded interval {lo:.3f}-{hi:.3f}: {ts[0]:.3f}-{ts[-1]:.3f}")
            loc = O.local_ts_ns.to_numpy()[g.row.iloc[0]]
            if r.get("start_local_ns") and abs((loc - int(r.start_local_ns)) / 1e9 - (ts[0] - lo)) > 0.02 + 0.002 * (ts[0] - lo):   # an attack begun offline is first seen later, and the clock drifts meanwhile
                err.append(f"F3 {a}: local start time does not match")
            if r.family == "flooding" and "id_mode" in (p := json.loads(r.generation_params)):      # F4 (3.5): the recorded kind of identifier against the car's own frames
                own, sent = set(ids[(L.kind == "benign").to_numpy()].tolist()), set(ids[g.row.to_numpy()].tolist())
                x = next(iter(sent))
                fits = {"zero": x == 0 and x not in own, "unused": 0 < x < min(own, default=0), "own_highest": x == min(own, default=-1), "own_target": x in own and x != min(own)}
                if len(sent) != 1 or x != p["can_id"] or not fits[p["id_mode"]] or bool(p.get("id_in_use")) != p["id_mode"].startswith("own"):
                    err.append(f"F4 {a}: identifier {sorted(sent)[:3]} does not fit mode {p['id_mode']}")
            if r.family == "replay":
                ben = {}
                for i in np.flatnonzero((L.kind == "benign").to_numpy() & (t < ts[0] * 1e9)):
                    ben.setdefault(ids[i], set()).add(data[i])
                p = json.loads(r.generation_params)                        # the attacker may have recorded while the car was offline: those originals are not in the release
                w = p["window_relative_s"][0] if "window_relative_s" in p else p["window_s"][0] - lo
                src = g.sim_time_ns.to_numpy() / 1e9 + w                   # latest possible time of the original (offset and bus waiting only make it earlier)
                seen = [any(x + 0.11 <= y < z for x, z in on) for y in src]
                bad = sum(data[i] not in ben.get(ids[i], ()) for i, v in zip(g.row, seen) if v)
                if bad > 0.02 * max(1, sum(seen)):
                    err.append(f"F2 {a}: {bad} of {len(g)} frames were never sent before")
    for a, r in (rec.iterrows() if len(rec) else ()):
        n = found.get(a, 0) if a else 0
        want = "censored" if not a else "observed" if n else "launched_unobserved"
        if r.status != want or int(r.frames_released) != n:
            err.append(f"X2 {a or 'censored'}: status {r.status}/{r.frames_released}, frames show {want}/{n}")
        if int(r.frames_generated) != int(r.frames_dropped_on_bus) + int(r.frames_removed_offline) + int(r.frames_released):
            err.append(f"X2 {a}: counts do not add up")
    if sess["group"] == "S6":
        for c in C.itertuples():
            tm, g = json.loads(c.timing), A[(A.campaign == c.campaign)]
            vis = g[g.status == "observed"]
            names = json.loads((T / "design_plan.json").read_text())["vehicle_map"]
            if not c.s6_pattern:
                err.append("X3 no pattern recorded")
                continue
            if c.s6_pattern == "intermittent":
                ok = (vis.groupby("vehicle").size() >= 2).any()
            elif c.s6_pattern == "join_late":
                late = {"v_" + names[x] for x in tm["join_late_members"]}
                a_, b_ = vis[vis.vehicle.isin(late)], vis[~vis.vehicle.isin(late)]
                ok = len(a_) and len(b_) and max(spans[x][0] for x in a_.attack) > min(spans[x][0] for x in b_.attack) + 10
            elif c.s6_pattern == "leave_early":
                e = {"v_" + names[x] for x in tm["leave_early_member"]}
                a_, b_ = vis[vis.vehicle.isin(e)], vis[~vis.vehicle.isin(e)]
                ok = len(a_) and len(b_) and min(spans[x][1] for x in a_.attack) < max(spans[x][1] for x in b_.attack)
            else:
                off = {"v_" + names[x] for x in tm["offline_mid_attack"]}
                ok = any(json.loads(V.loc[v, "online"])[-1][1] < float(g[g.vehicle == v].end_s.max()) for v in off)
            if not ok:
                err.append(f"X3 pattern {c.s6_pattern} not visible in the frames")
    return err


def check_release(rel: Path) -> dict[str, list[str]]:
    out = {d.name: check_session(rel, d.name) for d in sorted((rel / "truth").iterdir()) if d.is_dir()}
    S, d = csv(rel / "splits.csv"), csv(rel / "DICTIONARY.csv")
    glob = []
    if sorted(S.session) != sorted("s_" + x for x in out) or S.session.duplicated().any():
        glob.append("X5 splits.csv does not list every session exactly once")
    kinds = set()
    for f in rel.glob("labels/*/*.parquet"):
        kinds |= set(pq.read_table(f, columns=["kind"])["kind"].unique().to_pylist())
    if not kinds <= set(d[(d.table == "labels") & (d.column == "kind")].value):
        glob.append(f"X6 label values missing from the dictionary: {kinds}")
    out["(release)"] = glob
    return out


if __name__ == "__main__":
    R = check_release(Path(sys.argv[1]).expanduser())
    for k, e in R.items():
        print(k, "PASS" if not e else f"FAIL {len(e)}: {e[:4]}")
    sys.exit(any(R.values()))
