"""Independent check of a FleetCAN-Sim package. Reads the package only; shares no code with the generator or the packaging step.

    python tools/check_package.py PACKAGE [--skip-hashes]

H   every file matches SHA256SUMS, and no file is missing or extra
M1  no internal name, user name or folder path in any text file or table
M2  identifiers have one form; every reference resolves
M3  every table and column is described in DATA_DICTIONARY.csv, and nothing else is
M4  frames and labels have equal rows in equal order; counts in attacks.csv equal a recount; one status per attack
M5  pairs, campaigns and look-alike sets agree between tables
M6  the mode of every attack fits its family and parameters; for flooding it is compared with the frames the vehicle sends itself
L1  no car, seed or specific recipe in two splits; benign tracks hold no attack
L2  no payload sequence of a specific attack occurs in both training and test data
L3  session names and their order say nothing about coordination (T5 pairs)
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

INTERNAL = re.compile(r"vehicle_\d{2,}|\b(?:C\d{3}|I\d{2}|U00|E\d)_|/Users/|/home/|[A-Z]:\\\\Users|\"(?:C0|I\d\d|U00)\"|fleet.?guard", re.I)
FORM = {"session": r"s_[0-9a-f]{16}", "vehicle": r"v_[0-9a-f]{12}", "attack": r"a_[0-9a-f]{12}", "campaign": r"c_[0-9a-f]{12}", "lookalike_set": r"l_[0-9a-f]{12}", "event": r"e_[0-9a-f]{12}",
        "event_vehicle": r"e_[0-9a-f]{12}", "pair": r"p_[0-9a-f]{12}"}
TRAIN, TEST = {"trainA", "trainB"}, {"T1", "T2", "T3", "T4", "T5"}


def read(p: Path) -> pd.DataFrame:
    return pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p, dtype=str, keep_default_na=False)


def check(root: Path, hashes: bool = True) -> list[str]:
    err: list[str] = []
    bad = lambda code, text: err.append(f"{code} {text}")                                                                              # noqa: E731
    files = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    if hashes:
        want = dict(reversed(x.split("  ", 1)) for x in (root / "SHA256SUMS").read_text().splitlines())
        if set(want) != files - {"SHA256SUMS"}:
            bad("H", f"file list differs: {sorted(set(want) ^ (files - {'SHA256SUMS'}))[:3]}")
        for f in set(want) & files:
            if hashlib.sha256((root / f).read_bytes()).hexdigest() != want[f]:
                bad("H", f"{f} changed")
    for f in sorted(files):                                                                                    # the two tools below name the forbidden words themselves
        if f.endswith((".csv", ".json", ".md", ".dbc", ".py", ".txt", ".cff")) and not f.endswith("check_package.py"):
            m = INTERNAL.search((root / f).read_text())
            if m and not (f.endswith(".md") and m.group().lower().startswith("fleet")):
                bad("M1", f"{f}: {m.group()!r}")
        if INTERNAL.search(f):
            bad("M1", f"file name {f}")
    D = read(root / "DATA_DICTIONARY.csv")
    tables = {f: read(root / f) for f in D.file.unique() if "*" not in f and (root / f).exists()}
    for f in D.file.unique():
        got = None
        if f in tables:
            got = tables[f].columns.tolist()
        elif "*" in f:
            kinds = {tuple(pq.read_schema(p).names) for p in root.glob(f)}
            got = list(kinds.pop()) if len(kinds) == 1 else None
        if got != D[D.file == f].column.tolist():
            bad("M3", f"{f}: columns differ from the dictionary")
    if (D.description == "").any():
        bad("M3", "a column has no description")
    extra = {f for f in files if f.startswith(("ground_truth/", "operator_metadata/")) and f not in set(D.file)}
    if extra:
        bad("M3", f"undescribed files {sorted(extra)}")
    if any(e.startswith("M3") and "columns differ" in e for e in err):
        return err + ["M3 tables are unreadable; the remaining checks were not run"]
    T = {f.split("/")[-1].split(".")[0]: x for f, x in tables.items()}
    for f, x in tables.items():
        for c in set(FORM) & set(x.columns):
            v = x[c].astype(str)
            wrong = v[(v != "") & ~v.str.fullmatch(FORM[c])]
            if len(wrong):
                bad("M2", f"{f}.{c}: {wrong.iloc[0]!r}")
    S, A, C, K, E, Z, N = (T[k] for k in ("splits", "attacks", "campaigns", "lookalike_sets", "benign_events", "sessions", "vehicles"))
    if S.session.duplicated().any() or set(S.session) != set(Z.session):
        bad("M2", "splits.csv and sessions.csv differ")
    split = S.set_index("session").split
    cars = set(zip(N.session, N.vehicle))
    for name, x in (("attacks", A), ("benign_events", E), ("vehicle_profiles", T["vehicle_profiles"]), ("uploads", T["uploads"])):
        if not set(zip(x.session, x.vehicle)) <= cars:
            bad("M2", f"{name}: unknown vehicle")
    if not set(A.campaign) - {""} <= set(C.campaign) or not set(C.campaign) <= set(A.campaign):
        bad("M5", "campaigns.csv and attacks.csv differ")
    if not set(A.lookalike_set) - {""} <= set(K.lookalike_set) or not set(K.lookalike_set) <= set(A.lookalike_set):
        bad("M5", "lookalike_sets.csv and attacks.csv differ")
    if ((A.campaign != "") != (A.coordinated == "True")).any() or ((A.campaign != "") & (A.lookalike_set != "")).any():
        bad("M5", "coordinated and campaign disagree")
    for r in A[A.attack != ""].itertuples():
        q = json.loads(r.parameters)
        true = q.get("id_mode") if r.family == "flooding" else "some_messages" if q.get("can_ids") else "all_messages" if r.family == "replay" else q.get("mode")
        if getattr(r, "mode") != true or true is None:
            bad("M6", f"{r.attack}: mode {getattr(r, 'mode')!r}, parameters say {true!r}")
    if set(Z[Z.has_campaign == "True"].session) != set(C.session):
        bad("M5", "has_campaign differs from campaigns.csv")
    for x, key in ((C, "campaign"), (K, "lookalike_set")):
        n = A[A.burst == "0"].groupby(key).vehicle.nunique()
        for r in x.itertuples():
            if int(r.members) != n.get(getattr(r, key), 0):
                bad("M5", f"{getattr(r, key)}: members {r.members}, attacks.csv shows {n.get(getattr(r, key), 0)}")
    P = Z[Z.pair != ""]
    for p, g in P.groupby("pair"):
        if sorted(g.pair_role) != ["coordinated", "independent"] or g.vehicles.nunique() != 1 or g.road_network.nunique() != 1 or set(split[g.session]) != {"T5"}:
            bad("M5", f"pair {p} is incomplete or unequal")
    rec, seen, dead = A[A.attack != ""].set_index("attack"), Counter(), set()
    events, dig = set(E.event_vehicle), {}
    if rec.index.duplicated().any():
        bad("M2", "attack identifier used twice")
    for s, sp in split.items():
        pf, pl = root / "frames" / sp / f"{s}.parquet", root / "labels" / sp / f"{s}.parquet"
        if not pf.exists() or not pl.exists():
            bad("M4", f"{s}: file missing")
            continue
        f, y = pd.read_parquet(pf), pd.read_parquet(pl)
        if len(f) != len(y) or (f.vehicle.to_numpy() != y.vehicle.to_numpy()).any():
            bad("M4", f"{s}: frames and labels do not match")
            continue
        new = np.r_[True, f.vehicle.to_numpy()[1:] != f.vehicle.to_numpy()[:-1]]
        if f.vehicle[new].duplicated().any() or not {(s, v) for v in f.vehicle[new]} <= cars:
            bad("M4", f"{s}: vehicles mixed or unknown")
        start = np.flatnonzero(new)[np.cumsum(new) - 1]
        if (y.row.to_numpy() != np.arange(len(y)) - start).any():
            bad("M4", f"{s}: row numbers")
        back = (np.diff(f.local_ts_ns.to_numpy()) < 0) | (np.diff(y.sim_time_ns.to_numpy()) < 0)
        if (back & ~new[1:]).any():
            bad("M4", f"{s}: time runs backwards")
        size = f.data.map(len).to_numpy()
        if (size != f.dlc.to_numpy()).any() or (size > 8).any() or (f.can_id > 0x7FF).any():
            bad("M4", f"{s}: invalid frame")
        att = (y.kind == "attack").to_numpy()
        if (att != (y.attack != "").to_numpy()).any() or ((y.kind == "event") != (y.event != "")).any() or not set(y.event) - {""} <= events or not set(y.kind) <= {"benign", "event", "attack"}:
            bad("M4", f"{s}: kind and references disagree")
        if sp in ("trainB", "validationB") and att.any():
            bad("L1", f"{s}: attack in a benign-only split")
        for (a, v), g in y[att].groupby(["attack", "vehicle"], observed=True):
            seen[a] += len(g)
            if a not in rec.index or rec.loc[a].vehicle != v or rec.loc[a].session != s or set(g.campaign) != {rec.loc[a].campaign}:
                bad("M4", f"{a}: not as in attacks.csv")
                dead.add(a)
                continue
            if rec.loc[a].family == "flooding":
                own, sent = set(f.can_id[(y.vehicle == v) & (y.kind == "benign")]), set(f.can_id[g.index])
                i, low = next(iter(sent)), min(own, default=0x800)
                fits = {"zero": i == 0, "unused": 0 < i < low, "own_highest": i == low, "own_target": i in own and i != low}
                if len(sent) != 1 or not fits.get(rec.loc[a]["mode"], False):
                    bad("M6", f"{a}: identifier {i:#05x} does not fit mode {rec.loc[a]['mode']!r}")
            if rec.loc[a].recipe.startswith("C") and len(g) >= 20:
                q = f.loc[g.index[:20], ["can_id", "data"]]
                dig.setdefault(hashlib.sha256(b"".join(int(i).to_bytes(2, "big") + bytes(d) for i, d in zip(q.can_id, q.data))).hexdigest(), set()).add(sp)
    for r in A.itertuples():
        n = seen.get(r.attack, 0) if r.attack else 0
        state = "censored" if not r.attack else "observed" if n else "launched_unobserved"
        if r.status != state or int(r.frames_released) != n or int(r.frames_generated) != int(r.frames_dropped_on_bus) + int(r.frames_removed_offline) + n:
            bad("M4", f"{r.attack or 'censored attack'}: status {r.status}/{r.frames_released}, frames show {state}/{n}")
    for what, x, col in (("car", N, "car"), ("seed", Z, "seed"), ("specific recipe", A[A.recipe.str.startswith("C")], "recipe")):
        q = x.assign(split=x.session.map(split)).groupby(col).split.nunique()
        if (q > 1).any():
            bad("L1", f"{what} {q[q > 1].index[0]} occurs in several splits")
    for h, sp in dig.items():
        if sp & TRAIN and sp & TEST:
            bad("L2", f"attack payload sequence shared by {sorted(sp)}")
    if len(P) >= 20:                                                                           # fewer pairs cannot show anything
        y, name = (P.pair_role == "coordinated").to_numpy(), P.session.str[2:]
        for i in range(16):
            v = name.str[i].map(lambda c: int(c, 16)).to_numpy()
            auc = (np.sign(v[y][:, None] - v[~y][None, :]) / 2 + .5).mean()
            z = abs(auc - .5) / np.sqrt((len(y) + 1) / (12 * y.sum() * (~y).sum()))
            if z > 4:
                bad("L3", f"digit {i + 1} of the session name separates pair roles (AUC {auc:.2f})")
    same = [g.pair_role.iloc[0] == "coordinated" for _, g in P.sort_values("session").groupby("pair")]
    if len(same) >= 10 and abs(np.mean(same) - .5) > 2 / np.sqrt(len(same)):
        bad("L3", f"order inside pairs: coordinated first in {np.mean(same):.0%}")
    return err


if __name__ == "__main__":
    e = check(Path(sys.argv[1]), "--skip-hashes" not in sys.argv)
    for x in e[:40]:
        print("FAIL", x)
    print("PASS: every check" if not e else f"{len(e)} problems")
    sys.exit(bool(e))
