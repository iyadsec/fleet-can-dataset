"""Baseline experiments of FleetCAN-Sim. Public packages only (requirements.txt). Default settings, no tuning.

    python tools/baseline.py PACKAGE [--out results.csv] [--workers 4] [--fleet lightweight|comprehensive_TL|all]

Task A  Is this vehicle under attack in this second? Unit: one vehicle, one second. Detectors see frame files and the vehicle model, never an ID value as such.
        Unsupervised methods learn from trainB, supervised ones from trainA. The alarm limit is set on validation data: 1 false alarm per 1,000 normal seconds.
        Reported with sample sizes; intervals (low, high) are 95% intervals from resampling whole sessions. Scores with few sessions are not a ranking.
Task B  Do two attacks of the same session belong to one campaign? Cue: how close their starts are, by the vehicles' own clocks, assuming every attack was found.
        Compared with independent attacks that were made to look alike, and with independent twins (T5).
"""
from __future__ import annotations

import argparse
import itertools
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleetcan import FleetCAN  # noqa: E402

FEATURES = ["frames", "new_id", "early", "very_early", "late", "odd_bits", "bad_length", "changed", "flips", "ids", "top_share", "entropy", "rate_max", "rate_min", "rate_dev", "gap_mean", "gap_p95"]
WARM_UP_S = 30                                        # a model without training data is learned from the first 30 s of the car itself, which are then not scored
MODES = {"flooding": ["zero", "unused", "own_target", "own_highest"], "fuzzy": ["id", "payload", "both"], "malfunction": ["inject", "replace"], "replay": ["all_messages", "some_messages"]}
GROUPS = {"T1 to T4 together": ["T1", "T2", "T3", "T4"], "T1 same distribution": ["T1"], "T2 all vehicles": ["T2"], "T2 new models only": ["T2"], "T3 new roads": ["T3"], "T4 new attack combinations": ["T4"]}
NEW_ONLY = "T2 new models only"                     # T2 sessions also hold known models; this group keeps only vehicles of models without training data


def arrays(ds, session, vehicle):
    f = ds.frames(session, vehicle, ["local_ts_ns", "can_id", "dlc", "data"])
    t = (f.local_ts_ns.to_numpy() - f.local_ts_ns.iloc[0]) / 1e9 if len(f) else np.empty(0)
    payload = np.frombuffer(b"".join(bytes(x).ljust(8, b"\0") for x in f.data), np.uint64)
    return t, f.can_id.to_numpy().astype(int), f.dlc.to_numpy().astype(int), payload


def reference(t, ids, dlc, data) -> dict:
    """What is normal for each CAN ID: usual gap, lengths and the bits that ever change."""
    out, order = {}, np.lexsort((t, ids))
    t, ids, dlc, data = t[order], ids[order], dlc[order], data[order]
    cut = np.flatnonzero(np.r_[True, ids[1:] != ids[:-1], True])
    for a, b in itertools.pairwise(cut):
        out[int(ids[a])] = {"gap": float(np.median(np.diff(t[a:b]))) if b - a > 2 else np.nan, "lengths": set(dlc[a:b].tolist()), "bits": int(np.bitwise_or.reduce(data[a:b] ^ data[a])), "cars": 1}
    return out


def merge(refs: list[dict]) -> dict:
    out = {}
    for i in sorted(set().union(*refs)):
        r = [x[i] for x in refs if i in x]
        g = [x["gap"] for x in r if x["gap"] == x["gap"]]
        bits = 0
        for x in r:                                                                           # joined as whole numbers: numpy turns masks on both sides of 2**63 into floats and stops
            bits |= x["bits"]
        out[i] = {"gap": float(np.median(g)) if g else np.nan, "lengths": set().union(*(x["lengths"] for x in r)), "bits": bits, "cars": len(r) / len(refs)}
    return out


def seconds(ds, session, vehicle, ref: dict | None) -> pd.DataFrame | None:
    """Feature rows of one vehicle. Labels are read only to add the target."""
    t, ids, dlc, data = arrays(ds, session, vehicle)
    if not len(t) or t[-1] < WARM_UP_S + 5:
        return None
    first = 1
    if ref is None:
        k, first = t < WARM_UP_S, WARM_UP_S
        ref = merge([reference(t[k], ids[k], dlc[k], data[k])])
    uniq, inv = np.unique(ids, return_inverse=True)
    known = np.array([i in ref for i in uniq])
    gap = np.array([ref[i]["gap"] if i in ref else np.nan for i in uniq])
    bits = np.array([ref[i]["bits"] if i in ref else 2**64 - 1 for i in uniq], np.uint64)
    order = np.lexsort((t, ids))
    same = ids[order][1:] == ids[order][:-1]
    since, xor = np.full(len(t), np.nan), np.zeros(len(t), np.uint64)
    since[order[1:]] = np.where(same, np.diff(t[order]), np.nan)
    xor[order[1:]] = np.where(same, data[order][1:] ^ data[order][:-1], 0)
    rel, sec = since / gap[inv], t.astype(int)
    lab = ds.labels(session, vehicle, ["kind", "attack"])
    odd = ((xor & ~bits[inv]) != 0) & known[inv]
    bad = np.array([i in ref and int(d) not in ref[i]["lengths"] for i, d in zip(ids, dlc)])
    g = pd.DataFrame({"sec": sec, "new_id": ~known[inv], "early": rel < .5, "very_early": rel < .1, "late": rel > 1.8, "odd_bits": odd, "bad_length": bad, "changed": xor != 0, "flips": np.bitwise_count(xor),
                      "gap_mean": np.r_[np.nan, np.diff(t)], "attack_frames": (lab.kind == "attack").to_numpy(), "event": (lab.kind == "event").to_numpy()}).groupby("sec")
    x = g[["new_id", "early", "very_early", "late", "odd_bits", "bad_length", "changed", "flips", "gap_mean"]].mean()
    x["frames"], x["gap_p95"] = g.size(), g.gap_mean.quantile(.95)
    count = pd.crosstab(sec, inv).to_numpy()
    p = count / count.sum(1, keepdims=True)
    x["ids"], x["top_share"], x["entropy"] = (count > 0).sum(1), p.max(1), -(p * np.log(np.where(p > 0, p, 1))).sum(1)
    use = known & (gap <= .2) & np.array([i in ref and ref[i]["cars"] > .95 for i in uniq])
    rate = count[:, use] * gap[use]
    x["rate_max"], x["rate_min"], x["rate_dev"] = (rate.max(1), rate.min(1), np.abs(rate - 1).mean(1)) if use.any() else (1., 1., 0.)
    x["attack_frames"], x["event"] = g.attack_frames.sum(), g.event.any()
    hit = pd.DataFrame({"sec": sec, "attack": lab.attack.astype(str)})[(lab.kind == "attack").to_numpy()]
    x["attack_id"] = hit.groupby("sec").attack.agg(lambda a: a.value_counts().index[0])
    x = x.iloc[1:-1]                                                                          # first and last second are incomplete
    return x[x.index >= first].reset_index().assign(session=session, vehicle=vehicle)


def _ref(a):
    root, session, vehicle = a
    return reference(*arrays(FleetCAN(root), session, vehicle))


def _sec(a):
    root, session, vehicle, ref = a
    return seconds(FleetCAN(root), session, vehicle, ref)


def build_features(ds: FleetCAN, fleet: str, workers: int) -> pd.DataFrame:
    S = ds.splits[(ds.splits.split != "T5") & (ds.splits.fleet_type == fleet)]
    cars = ds.profiles().merge(S, on="session")
    train = cars[cars.split == "trainB"]
    with ProcessPoolExecutor(workers) as ex:
        refs = {}
        for p, r in zip(train.profile, ex.map(_ref, [(ds.root, s, v) for s, v in zip(train.session, train.vehicle)], chunksize=4)):
            refs.setdefault(p, []).append(r)
        refs = {p: merge([x for x in r if x]) for p, r in refs.items()}
        rows = [x for x in ex.map(_sec, [(ds.root, s, v, refs.get(p)) for s, v, p in zip(cars.session, cars.vehicle, cars.profile)], chunksize=4) if x is not None and len(x)]
    X = pd.concat(rows, ignore_index=True).merge(S[["session", "split"]], on="session")
    X["new_model"] = X.merge(cars[["session", "vehicle", "profile"]], on=["session", "vehicle"], how="left").profile.map(lambda p: p not in refs).to_numpy()
    X["attack"] = X.attack_frames > 0
    attacks = ds.truth("attacks").dropna(subset=["attack"]).set_index("attack")
    X["family"], X["mode"] = X.attack_id.map(attacks.family), X.attack_id.map(attacks["mode"])
    X[FEATURES] = X[FEATURES].astype(float).replace([np.inf, -np.inf], np.nan)
    X[FEATURES] = X[FEATURES].fillna(X[X.split == "trainB"][FEATURES].median())
    return X


def detectors(X: pd.DataFrame) -> dict:
    B, A = X[X.split == "trainB"][FEATURES], X[X.split == "trainA"]
    forest = IsolationForest(random_state=0).fit(B)
    sup = {"logistic regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)), "random forest": RandomForestClassifier(random_state=0, n_jobs=-1),
           "gradient boosting": HistGradientBoostingClassifier(random_state=0)}
    out = {"timing and new-ID rule": lambda Z: (Z.new_id + Z.early).to_numpy(), "known-ID list alone": lambda Z: Z.new_id.to_numpy(), "timing alone": lambda Z: Z.early.to_numpy(),
           "isolation forest": lambda Z: -forest.score_samples(Z[FEATURES])}
    for n, m in sup.items():
        m.fit(A[FEATURES], A.attack)
        out[n] = lambda Z, m=m: m.predict_proba(Z[FEATURES])[:, 1]
    return out


def interval(y, z, session, stat, n=200, seed=0):
    rng, ix = np.random.default_rng(seed), [np.flatnonzero(session == s) for s in np.unique(session)]
    if stat is roc_auc_score:                         # same value as calling it on every resample, but sorted once: hours become minutes on the full edition
        who = np.empty(len(y), int)
        for i, k in enumerate(ix):
            who[k] = i
        code = np.unique(z, return_inverse=True)[1]
    v = []
    for _ in range(n):
        draw = rng.integers(0, len(ix), len(ix))
        if stat is roc_auc_score:
            w = np.bincount(draw, minlength=len(ix))[who]
            pos, neg = np.bincount(code, w * y), np.bincount(code, w * ~y)
            if pos.sum() and neg.sum():
                v.append((pos * (np.cumsum(neg) - neg / 2)).sum() / (pos.sum() * neg.sum()))
            continue
        k = np.concatenate([ix[i] for i in draw])
        if 0 < y[k].sum() < len(k):
            v.append(stat(y[k], z[k]))
    return np.quantile(v, [.025, .975]) if v else (np.nan, np.nan)


def task_a(X: pd.DataFrame, fleet: str) -> list[dict]:
    rows, V = [], X[X.split.isin(["validationA", "validationB"]) & ~X.attack]
    for name, f in detectors(X).items():
        limit = np.sort(f(V))[::-1][int(len(V) * .001)]
        for test, splits in GROUPS.items():
            Z = X[X.split.isin(splits) & (X.new_model if test == NEW_ONLY else True)]
            if not Z.attack.any() or Z.attack.all():
                continue
            y, z = Z.attack.to_numpy(), f(Z)

            def add(metric, value, lo=np.nan, hi=np.nan):
                rows.append({"task": "A", "fleet": fleet, "test": test, "method": name, "metric": metric, "value": value, "low": lo, "high": hi})
            add("AUROC", roc_auc_score(y, z), *interval(y, z, Z.session.to_numpy(), roc_auc_score))
            add("average precision", average_precision_score(y, z))
            s = Z.session.to_numpy()
            add("recall", (z[y] > limit).mean(), *interval(y, z, s, lambda a, b: (b[a] > limit).mean()))
            add("false alarms per 1000", 1000 * (z[~y] > limit).mean(), *(1000 * interval(y, z, s, lambda a, b: (b[~a] > limit).mean())))
            if name == "timing and new-ID rule":                                       # sample sizes, once per test group
                add("sessions", Z.session.nunique()), add("sessions with an attack", Z.session[y].nunique()), add("attacks", Z.attack_id[y].nunique())
                add("attacked seconds", int(y.sum())), add("normal seconds", int((~y).sum()))
            for fam in ("flooding", "fuzzy", "malfunction", "replay"):
                k = (Z.family == fam).to_numpy()
                if k.sum() >= 30:
                    add(f"AUROC {fam}", roc_auc_score(y[k | ~y], z[k | ~y]))
                    add(f"recall {fam}", (z[k] > limit).mean())
                for mode in MODES[fam]:
                    m = k & (Z["mode"] == mode).to_numpy()
                    if m.sum() >= 30:
                        add(f"AUROC {fam}/{mode}", roc_auc_score(y[m | ~y], z[m | ~y]))
                        add(f"recall {fam}/{mode}", (z[m] > limit).mean())
                        if name == "timing and new-ID rule":
                            add(f"sessions {fam}/{mode}", Z.session[m].nunique()), add(f"attacks {fam}/{mode}", Z.attack_id[m].nunique())
    return rows


def task_b(ds: FleetCAN) -> list[dict]:
    A = ds.truth("attacks").merge(ds.splits, on="session")
    A = A[(A.status == "observed") & (A.burst == 0)]
    rows = []
    for test, k in (("look-alike groups", A.split != "T5"), ("independent twins", A.split == "T5")):
        S = A[k]
        S = S.assign(group=np.where(S.coordinated, S.campaign, S.lookalike_set)).dropna(subset=["group"])
        y, z, s = [], [], []
        for (sess, _), g in S.groupby(["session", "group"]):
            t = g.start_local_ns.to_numpy() / 1e9
            for a, b in itertools.combinations(t, 2):
                y.append(bool(g.coordinated.iloc[0])), z.append(-abs(a - b)), s.append(sess)
        y, z, s = np.array(y), np.array(z), np.array(s)
        if len(y) and 0 < y.sum() < len(y):
            lo, hi = interval(y, z, s, roc_auc_score)
            rows.append({"task": "B", "fleet": "all", "test": test, "method": "closeness of starts", "metric": "AUROC", "value": roc_auc_score(y, z), "low": lo, "high": hi})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("package")
    ap.add_argument("--out", default="results.csv")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--fleet", default="all")
    a = ap.parse_args()
    ds, rows = FleetCAN(a.package), []
    for fleet in sorted(ds.splits.fleet_type.unique()) if a.fleet == "all" else [a.fleet]:
        have = set(ds.splits[ds.splits.fleet_type == fleet].split)
        if not {"trainA", "trainB"} <= have:
            print(f"{fleet}: no training data in this package; skipped")
            continue
        X = build_features(ds, fleet, a.workers)
        print(f"{fleet}: {len(X)} vehicle seconds, {int(X.attack.sum())} under attack")
        rows += task_a(X, fleet)
    R = pd.DataFrame(rows + task_b(ds))
    R.to_csv(a.out, index=False, float_format="%.6f")
    print(R[R.metric.isin(["AUROC", "recall", "false alarms per 1000"])].pivot_table(index=["task", "fleet", "test", "method"], columns="metric", values="value").round(3).to_string())


if __name__ == "__main__":
    main()
