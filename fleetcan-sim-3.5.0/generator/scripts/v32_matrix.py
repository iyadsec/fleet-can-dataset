"""PROPOSED full matrix of generator 3.2: design only, nothing is generated. Prints counts, isolation checks and size estimates.
Two tracks: fleet (lightweight profiles) and, with --comprehensive, one comprehensive profile with 20- and 50-car fleets. T5: twins.
Usage: .venv/bin/python scripts/v32_matrix.py [SUMMARY.json] [--comprehensive comprehensive_TL]"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
import v32_design as W                                                                  # noqa: E402

MIX = {"S0-plain": 4, "S0-sync": 4, "S1": 3, "S2-sep": 3, "S2-ovl": 3, "S2-cc": 2, "S3": 6, "S4": 6, "S5": 5, "S6": 4}
# sessions = units x MIX; benign tracks list S0 sessions only
PLAN = {"trainB": {"S0-plain": 100, "S0-sync": 60}, "trainA": 4, "validationB": {"S0-plain": 20, "S0-sync": 12}, "validationA": 1,
        "T1": 4, "T2": 1, "T3": 2, "T4": 1}
PLAN_COMP = {"trainB": {"S0-plain": 25, "S0-sync": 15}, "trainA": 1, "validationB": {"S0-plain": 6, "S0-sync": 4}, "validationA": 1, "T1": 1, "T3": 1, "T4": 1}
TWINS, TWINS_COMP = 40, 16
HELD = [("flooding", "tree"), ("replay", "waves"), ("malfunction", "chain")]


def specs(split: str, plan: dict) -> list[dict]:
    p = plan[split]
    if isinstance(p, dict):
        return [{"group": g} for g, n in p.items() for _ in range(n)]
    if split == "T4":                                                                     # held-out combinations, and as many benign sessions
        return [{"group": "S4", "family": f, "topology": t} for f, t in HELD for _ in range(8)] + [{"group": "S0-sync"}] * 12
    out = []
    for g, n in MIX.items():
        for j in range(n * p):
            x = {"group": g}
            if not g.startswith("S0"):
                x["family"] = W.D.FAMILIES[j % 4]
            if g == "S6":
                x["s6_pattern"] = W.V.S6_PATTERNS[(j // 4 + j) % 4]
            out.append(x)
    return out


def main() -> None:
    arg = sys.argv[1:]
    fam = [arg.pop(arg.index("--comprehensive") + 1)] if "--comprehensive" in arg else None
    arg = [a for a in arg if a != "--comprehensive"]
    plan = PLAN_COMP if fam else PLAN
    jobs = {k: specs(k, plan) for k in plan}
    if fam:                                                                               # 64 vehicles of a family exist per split, so fleets of 20 and 50
        for v in jobs.values():
            for i, x in enumerate(v):
                x["N"] = (20, 50)[i % 2]
    S = W.build_matrix(jobs, {k: fam for k in plan} if fam else None, start=50_000 if fam else 0)
    S = W.add_twins(S, TWINS_COMP if fam else TWINS, W.SPLITS["T5"] + (50_000 if fam else 0), 50 if fam else None, fam)
    err = W.check_split(S)                                                                # after the twins: they are part of the release
    rows = {}
    for sp in [*plan, "T5"]:
        x = [s for s in S if s["split"] == sp]
        sec = sum(sum(b - a for a, b in iv) for s in x for iv in s["plan"]["online"].values())
        att = [m["procedure_id"] for s in x for lc in s["plan"]["logical_campaigns"] for m in lc["members"]] + [i["procedure_id"] for s in x for i in s["plan"]["independent_attacks"]]
        rows[sp] = {"sessions": len(x), "with_attacks": sum(not s["group"].startswith("S0") for s in x), "campaigns": sum(len(s["plan"]["logical_campaigns"]) for s in x),
                    "vehicles_unique": len({i for s in x for i in s["instances"].values()}), "vehicle_hours": round(sec / 3600, 1), "attacks": len(att),
                    "generic_recipe_share": round(sum(a[0] == "G" for a in att) / max(1, len(att)), 2), "networks": sorted({s["network"][:2] for s in x}),
                    "families": "".join(sorted({f[-1] for s in x for f in s["fleet"].values()})), "N": dict(sorted(Counter(s["N"] for s in x).items()))}
        print(sp, rows[sp])
    print("isolation:", err[:5] or "clean", "| problems:", len(err))
    if arg:
        Path(arg[0]).write_text(json.dumps({"splits": rows, "problems": err}, indent=1))
    sys.exit(bool(err))


if __name__ == "__main__":
    main()
