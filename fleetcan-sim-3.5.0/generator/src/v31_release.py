"""Generator 3.1 release step, run after src/fcs3_export.py (unchanged). Corrects the metadata defects D12 to D19 in one place:
status and frame counts per attack, one split source, both clocks, text IDs with a letter prefix, dictionary written from the data."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .fcs3_export import LAB_WRITE, local_ns, opaque

PREFIX = {"session": "s_", "vehicle": "v_", "attack": "a_", "campaign": "c_", "event": "e_", "anomaly": "e_", "lookalike_set": "l_",
          "frame_tag": "e_", "matched_pair": "p_"}
MEANING = {
    "kind": {"benign": "normal traffic of the vehicle's own control units", "event": "harmless extra traffic (diagnostics, updates, fleet mode messages, load spikes). NOT an attack",
             "attack": "frame injected or changed by an attack"},
    "status": {"observed": "at least one attack frame is in the released files", "launched_unobserved": "attack frames were created but none was released (vehicle offline, or dropped on the bus)",
               "censored": "scheduled after the end of the observation, never launched"}}


def _prefix(d: pd.DataFrame) -> pd.DataFrame:
    for c in d.columns:
        if c in PREFIX:
            d[c] = d[c].fillna("").astype(str).map(lambda x: PREFIX[c] + x if x and not x.startswith(PREFIX[c]) else x)
    return d


def _csv(p: Path) -> pd.DataFrame:
    return pd.read_csv(p, dtype=str, keep_default_na=False) if p.stat().st_size > 2 else pd.DataFrame()


def finalize(design: dict, work: Path, release: Path) -> None:
    sid, plan = design["session_id"], design["plan"]
    T = release / "truth" / sid
    gen = {opaque(sid, "vehicle", v): v for v in design["fleet"]}
    n_rel: dict[str, int] = {}
    for f in sorted((release / "labels" / sid).glob("*.parquet")):
        L = pq.read_table(f).to_pandas()
        for a, n in L.attack[L.attack != ""].value_counts().items():
            n_rel[a] = n_rel.get(a, 0) + int(n)
        L = _prefix(L)
        pq.write_table(pa.Table.from_pandas(L, preserve_index=False), f, **LAB_WRITE)
    dropped = pq.read_table(work / "ground_truth" / sid / "dropped_frames.parquet").to_pandas()
    n_drop = dropped.attack_id.value_counts().to_dict() if len(dropped) else {}
    amap = json.loads((T / "design_plan.json").read_text())["attack_map"]
    n_drop = {amap[k]: int(v) for k, v in n_drop.items() if k in amap}
    A = _csv(T / "attacks.csv")
    if len(A):
        cap = pd.to_numeric(A.pop("frames_generated_captured")).astype(int)
        rel, drp = A.attack.map(n_rel).fillna(0).astype(int), A.attack.map(n_drop).fillna(0).astype(int)
        A["frames_generated"], A["frames_dropped_on_bus"], A["frames_removed_offline"], A["frames_released"] = cap + drp, drp, cap - rel, rel
        A["status"] = np.where(A.pop("beyond_horizon") == "True", "censored", np.where(rel > 0, "observed", "launched_unobserved"))
        A = A.rename(columns={"censored": "truncated_by_session_end"})
        for c in ("start", "end"):
            t = (A[f"{c}_s"].astype(float) * 1e9).round().astype("int64")
            A[f"{c}_local_ns"] = [int(local_ns(design["epoch_s"], plan["clocks"][gen[v]], np.array([x]))[0]) for v, x in zip(A.vehicle, t)]
        rr = {lc["logical_campaign"]: lc.get("recipe_relation", "") for lc in plan["logical_campaigns"]}
        cm = json.loads((T / "design_plan.json").read_text())["campaign_map"]
        rr = {cm[k]: v for k, v in rr.items()}
        ls = {opaque(sid, "lookalike_set", x["set"]): x.get("recipe_relation", "") for x in plan["lookalike_sets"]}
        A["recipe_relation"] = [rr.get(c, "") or ls.get(l_, "") for c, l_ in zip(A.campaign, A.lookalike_set)]
        if design.get("level", 0) >= 3:
            A = A.drop(columns=["homogeneity", "public_tool"])
        _prefix(A).to_csv(T / "attacks.csv", index=False)
    for n in ("campaigns", "lookalike_sets", "sync_events", "benign_anomalies", "vehicles"):
        X = _csv(T / f"{n}.csv")
        if n == "campaigns" and len(X):
            X["recipe_relation"] = [lc.get("recipe_relation", "") for lc in plan["logical_campaigns"]]
            if design.get("level", 0) >= 3:
                X = X.drop(columns=["homogeneity"])
        if n == "lookalike_sets" and len(X):
            X["recipe_relation"] = [x.get("recipe_relation", "") for x in plan["lookalike_sets"]]
            if design.get("level", 0) >= 3:
                X = X.drop(columns=["public_tool"])
        if len(X):
            _prefix(X).to_csv(T / f"{n}.csv", index=False)
    s = json.loads((T / "session.json").read_text())
    s.pop("split", None)                                                 # one source only: splits.csv
    s["clocks"] = "start_s and sim_time_ns: simulation time. *_local_ns and local_ts_ns: the vehicle's own clock (epoch + offset)."
    (T / "session.json").write_text(json.dumps(s, indent=1))


def write_index(release: Path, designs: list[dict]) -> None:
    """splits.csv (the only place a split is stated) and DICTIONARY.csv (every low-cardinality value found in the files)."""
    pd.DataFrame([{"session": "s_" + d["session_id"], "split": d["split"], "group": d["group"], "N": d["N"], "T_obs_s": d["T_obs_s"],
                   "network": d["network"]} for d in designs]).to_csv(release / "splits.csv", index=False)
    vals: dict[tuple, dict] = {}

    def add(table, col, counts):
        d = vals.setdefault((table, col), {})
        for k, n in counts.items():
            d[str(k)] = d.get(str(k), 0) + int(n)
    for f in release.glob("labels/*/*.parquet"):
        add("labels", "kind", pq.read_table(f, columns=["kind"]).to_pandas().kind.value_counts().to_dict())
    for n in ("attacks", "campaigns", "lookalike_sets", "sync_events", "benign_anomalies", "vehicles"):
        for f in release.glob(f"truth/*/{n}.csv"):
            X = _csv(f)
            for c in X.columns:
                add(n, c, X[c].value_counts().to_dict())
    rows = []
    for (t, c), d in sorted(vals.items()):
        if len(d) <= 25 and c not in PREFIX:
            rows += [{"table": t, "column": c, "value": k, "rows": n, "meaning": MEANING.get(c, {}).get(k, "")} for k, n in sorted(d.items())]
        else:
            rows.append({"table": t, "column": c, "value": f"({len(d)} distinct values)", "rows": sum(d.values()), "meaning": ""})
    pd.DataFrame(rows).to_csv(release / "DICTIONARY.csv", index=False)
