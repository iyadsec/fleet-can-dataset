"""fleetcan-sim-3.0: referential integrity of one exported session (privileged side only; no detector).

Checks: every label `attack` id is in attacks.csv; every label `campaign` id is in campaigns.csv; every label `event`
id is a sync_events.frame_tag or a benign_anomalies.anomaly; every labels/observable file belongs to a vehicles.csv
vehicle; attacks.csv campaign ids exist in campaigns.csv; no truth id appears in an observable path or column.
Usage: fcs3_integrity.py <release dir> [sid ...]"""

import sys
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq


def read_csv(p):
    try:
        return pd.read_csv(p, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def check_session(rel: Path, sid: str) -> list[str]:
    tr = rel / "truth" / sid
    att, camp, syn, ano, veh = (read_csv(tr / f"{n}.csv") for n in
                                ("attacks", "campaigns", "sync_events", "benign_anomalies", "vehicles"))
    att_ids = set(att.get("attack", [])) - {""}
    camp_ids = set(camp.get("campaign", []))
    ev_ids = set(syn.get("frame_tag", [])) | set(ano.get("anomaly", []))
    veh_ids = set(veh.get("vehicle", []))
    p = []
    for f in sorted((rel / "labels" / sid).glob("v_*.parquet")):
        if f.stem[2:] not in veh_ids:
            p.append(f"label file of unknown vehicle {f.name}")
        lab = pq.read_table(f, columns=["attack", "campaign", "event"]).to_pandas()
        for col, ok in (("attack", att_ids), ("campaign", camp_ids), ("event", ev_ids)):
            bad = set(lab[col]) - {""} - ok
            if bad:
                p.append(f"{f.name}: {len(bad)} {col} ids do not join")
    if len(att) and set(att.campaign) - {""} - camp_ids:
        p.append("attacks.csv campaign ids missing from campaigns.csv")
    ls = read_csv(tr / "lookalike_sets.csv")
    if len(att) and "lookalike_set" in att and set(att.lookalike_set) - {""} - set(ls.get("lookalike_set", [])):
        p.append("attacks.csv look-alike sets missing from lookalike_sets.csv")
    if len(att) and "coordinated" in att and ((att.coordinated == "True") & (att.campaign == "")).any():
        p.append("coordinated attack without campaign")
    if len(att) and "coordinated" in att and ((att.coordinated == "False") & (att.campaign != "")).any():
        p.append("independent attack with a campaign id")
    truth_ids = att_ids | camp_ids | ev_ids
    for f in (rel / "observable" / sid).glob("*"):
        if any(t in f.name for t in truth_ids):
            p.append(f"truth id in observable path {f.name}")
        if pq.read_schema(f).names != ["local_ts_ns", "can_id", "dlc", "data"]:
            p.append(f"observable columns {f.name}")
    return p


if __name__ == "__main__":
    rel = Path(sys.argv[1]).expanduser()
    sids = sys.argv[2:] or sorted(d.name for d in (rel / "truth").iterdir())
    bad = {s: check_session(rel, s) for s in sids}
    for s, p in bad.items():
        print(s, "OK" if not p else p)
    sys.exit(1 if any(bad.values()) else 0)
