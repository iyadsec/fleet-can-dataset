"""fleetcan-sim-3.0: per-session export verification (run by scripts/fcs3_run.py before raw data are deleted).

Checks (any failure keeps the raw intermediates and marks the session export_failed):
  E1 observable layout: opaque session dir (16 hex), files v_<12 hex>.parquet, exactly the observable columns
  E2 every observable file has a row-aligned label file; total rows = exporter count
  E3 CAN validity: 11-bit IDs, DLC 0..8, payload length = DLC
  E4 local timestamps monotone per vehicle and inside [epoch - 3 s, epoch + T_obs + 3 s]
  E5 observed coverage: every logical campaign has >= 2 members with observed attack frames; an S2 look-alike set
     >= 2 observed independent attacks; an S1 session >= 1 observed attack
  E6 no scenario vocabulary in any observable or deployment-metadata path
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
OBS_COLUMNS = ["local_ts_ns", "can_id", "dlc", "data"]
VOCAB = re.compile(r"(S[0-6]|campaign|attack|flood|fuzz|malf|replay|indep|sync|benign|iso|sep|ovl|cc_|wave|seq)", re.I)


def verify_export(s: dict, release: Path, stats: dict) -> list[str]:
    sid = s["session_id"]
    p = []
    obs, lab = release / "observable" / sid, release / "labels" / sid
    if not re.fullmatch(r"[0-9a-f]{16}", sid):
        p.append(f"E1 session id not opaque: {sid}")
    files = sorted(obs.glob("*.parquet"))
    total, att_veh = 0, {}
    epoch_ns, T = int(round(s["epoch_s"] * 1e9)), s["T_obs_s"]
    for fpath in files:
        if not re.fullmatch(r"v_[0-9a-f]{12}\.parquet", fpath.name):
            p.append(f"E1 file name not opaque: {fpath.name}")
        t = pq.read_table(fpath)
        if t.column_names != OBS_COLUMNS:
            p.append(f"E1 {fpath.name}: columns {t.column_names}")
            continue
        lp = lab / fpath.name
        if not lp.exists():
            p.append(f"E2 no label file for {fpath.name}")
            continue
        l_ = pq.read_table(lp, columns=["kind", "attack", "campaign"])
        if l_.num_rows != t.num_rows:
            p.append(f"E2 {fpath.name}: {t.num_rows} rows vs {l_.num_rows} labels")
        total += t.num_rows
        ts = t.column("local_ts_ns").to_numpy()
        cid = t.column("can_id").to_numpy()
        dlc = t.column("dlc").to_numpy()
        ln = np.fromiter((len(x) for x in t.column("data").to_pylist()), int, t.num_rows)
        if (cid > 0x7FF).any() or (dlc > 8).any() or (ln != dlc).any():
            p.append(f"E3 {fpath.name}: invalid id/dlc/payload")
        if len(ts) and (not (np.diff(ts) >= 0).all() or ts.min() < epoch_ns - 3e9 or ts.max() > epoch_ns + (T + 3) * 1e9):
            p.append(f"E4 {fpath.name}: local timestamps out of order or range")
        ld = l_.to_pandas()
        for c_, a_ in ld.loc[ld.kind == "attack", ["campaign", "attack"]].drop_duplicates().itertuples(index=False):
            att_veh.setdefault(c_ or "_independent", set()).add((fpath.name, a_))
    if total != stats["kept"]:
        p.append(f"E2 {total} observable rows vs {stats['kept']} exported")
    g = s["group"]
    camps = {k: v for k, v in att_veh.items() if k != "_independent"}
    if g == "LH":                                     # long horizon: role C campaign / role I independent attacks
        g = "S3" if s["spec"]["role"] == "C" else "S2-lh"
    if g in ("S3", "S4", "S5", "S6"):
        if not camps or any(len({f for f, _ in v}) < 2 for v in camps.values()):
            p.append(f"E5 campaign with < 2 observed members: { {k: len(v) for k, v in camps.items()} }")
    if g.startswith("S2") and len(att_veh.get("_independent", ())) < 2:
        p.append("E5 S2 session with < 2 observed independent attacks")
    if g == "S1" and not att_veh.get("_independent"):
        p.append("E5 S1 session without observed attack")
    for d in (obs, release / "deployment_metadata" / sid):
        for x in d.rglob("*"):
            rel = str(x.relative_to(release))
            if VOCAB.search(rel.replace(sid, "")):
                p.append(f"E6 scenario vocabulary in observable path {rel}")
    return p
