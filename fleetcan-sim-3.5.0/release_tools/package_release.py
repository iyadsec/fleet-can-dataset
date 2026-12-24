"""Build a public package (edition) from working releases of the generator.

The working release holds design files with internal names. Nothing of that kind may reach users, so this step writes every public file anew:
one frame file and one label file per session, one table per kind of ground truth, public names only.
Usage: package_release.py --from RELEASE [RELEASE ...] --generator DIR --sessions SESSIONS.txt --edition sample --version 3.4.0-dev --out DIR"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

KIT = Path(__file__).resolve().parent
TRUTH = ["sessions", "vehicles", "attacks", "campaigns", "lookalike_sets", "benign_events"]
DROP_PARAMETERS = {"source_vehicle", "procedure_id", "rng_group", "rng_scope", "draw_attempts", "s6_pattern", "member_pattern", "recipe_relation"}
FRAMES = {"compression": "zstd", "use_dictionary": ["vehicle", "can_id", "dlc"], "column_encoding": {"local_ts_ns": "DELTA_BINARY_PACKED"}}
LABELS = {"compression": "zstd", "use_dictionary": ["vehicle", "kind", "attack", "campaign", "event"], "column_encoding": {"row": "DELTA_BINARY_PACKED", "sim_time_ns": "DELTA_BINARY_PACKED"}}


def columns(kit: Path = KIT) -> pd.DataFrame:
    return pd.read_csv(kit / "columns.csv", keep_default_na=False)


def table(p: Path) -> pd.DataFrame:
    return pd.read_csv(p, dtype=str, keep_default_na=False) if p.exists() and p.stat().st_size > 2 else pd.DataFrame()


def public(x, names: dict):
    """Replace internal vehicle names in nested parameters and drop generator bookkeeping."""
    if isinstance(x, dict):
        return {names.get(k, k): public(v, names) for k, v in x.items() if k not in DROP_PARAMETERS}
    if isinstance(x, list):
        return [public(v, names) for v in x]
    return names.get(x, x) if isinstance(x, str) else x


def attack_mode(family: str, p: dict) -> str:
    if family == "flooding":
        return p["id_mode"]
    if family == "replay":
        return "some_messages" if p.get("can_ids") else "all_messages"
    return p["mode"]


def event_id(session: str, name: str) -> str:
    return "e_" + hashlib.sha256(f"public|{session}|event|{name}".encode()).hexdigest()[:12]


def frames_and_labels(rel: Path, sid: str, out: Path, split: str) -> None:
    F, L = out / "frames" / split / f"s_{sid}.parquet", out / "labels" / split / f"s_{sid}.parquet"
    F.parent.mkdir(parents=True, exist_ok=True), L.parent.mkdir(parents=True, exist_ok=True)
    wf = wl = None
    try:
        for f in sorted((rel / "observable" / sid).glob("*.parquet")):                        # sorted by hashed vehicle name; one row group or more per vehicle
            o, lab = pq.read_table(f), pq.read_table(rel / "labels" / sid / f.name).replace_schema_metadata(None)
            if o.num_rows != lab.num_rows:
                raise RuntimeError(f"{sid}/{f.name}: rows differ")
            v = pa.array([f.stem] * o.num_rows, pa.string())
            o = o.add_column(0, "vehicle", v).replace_schema_metadata(None)
            lab = lab.add_column(1, "vehicle", v)
            wf = wf or pq.ParquetWriter(F, o.schema, **FRAMES)
            wl = wl or pq.ParquetWriter(L, lab.schema, **LABELS)
            if o.num_rows:
                wf.write_table(o), wl.write_table(lab)
    finally:
        for w in (wf, wl):
            if w:
                w.close()


def own_recipes(design: dict, names: dict) -> dict[tuple, str]:
    """Recipe of each single attack, from the attack configuration. The working table repeats the campaign's base recipe for every member (corrected in Stage 6).
    The key is vehicle and planned start: repeats that were never launched carry burst 0 in the working table."""
    own = {}
    for m in [m for c in design["plan"]["logical_campaigns"] for m in c["members"]] + design["plan"]["independent_attacks"]:
        k = (names[m["vehicle"]], round(float(m["start_s"]), 3))
        if k in own:
            raise RuntimeError(f"two attacks at one vehicle and start: {k}")
        own[k] = m["procedure_id"]
    return own


def truth_rows(rel: Path, sid: str) -> tuple[dict[str, list[dict]], list[dict], pd.DataFrame]:
    T, s = rel / "truth" / sid, "s_" + sid
    design = json.loads((T / "design.json").read_text())
    names = {k: "v_" + v for k, v in json.loads((T / "design_plan.json").read_text())["vehicle_map"].items()}
    own = own_recipes(design, names)
    blob = lambda x: json.dumps(public(x, names), sort_keys=True)                                                                       # noqa: E731
    pair, out = design["plan"].get("matched_pair") or {}, {k: [] for k in TRUTH}
    out["sessions"].append({"session": s, "scenario": design["group"], "has_campaign": bool(design["plan"]["logical_campaigns"]), "vehicles": design["N"], "duration_s": design["T_obs_s"],
                            "road_network": design["network"].replace(".net.xml", ""), "clock_class": design["clock_class"], "dynamic_membership": design["dynamic_membership"],
                            "start_utc_s": design["epoch_s"], "pair": "p_" + pair["pair_id"] if pair else "", "pair_role": pair.get("role", ""), "seed": design["seed"]})
    for r in table(T / "vehicles.csv").to_dict("records"):
        out["vehicles"].append({**r, "profile": r["profile"].split("_")[-1], "car": r["instance"].replace("comprehensive_", "").replace("profile_", "").replace("__", "_")})
    for r in table(T / "attacks.csv").to_dict("records"):
        out["attacks"].append({**r, "recipe": own[r["vehicle"], round(float(r["start_s"]), 3)], "member_pattern": r["s6_pattern"], "parameters": blob(json.loads(r["generation_params"])), "mode": attack_mode(r["family"], json.loads(r["generation_params"])) if r["attack"] else ""})
    for r in table(T / "campaigns.csv").to_dict("records"):
        out["campaigns"].append({**r, "scenario": r["group"], "members": r["K"], "member_pattern": r["s6_pattern"], "recipe": r["procedure_id"], "timing": blob(json.loads(r["timing"]))})
    for r in table(T / "lookalike_sets.csv").to_dict("records"):
        out["lookalike_sets"].append({**r, "members": r["k"], "parameters": blob(json.loads(r["parameters"]))})
    for r in table(T / "sync_events.csv").to_dict("records"):
        out["benign_events"].append({**r, "event": event_id(s, r["event"]), "event_vehicle": r["frame_tag"], "scope": "fleet", "adds_traffic": True})
    for r in table(T / "benign_anomalies.csv").to_dict("records"):
        out["benign_events"].append({**r, "event": r["anomaly"], "event_vehicle": r["anomaly"], "scope": "vehicle"})
    prof = [{"session": s, "vehicle": names[v], "profile": p.split("_")[-1]} for v, p in design["fleet"].items()]
    up = pq.read_table(rel / "deployment_metadata" / sid / "uploads.parquet").to_pandas()
    if len(up):
        up["vehicle"] = "v_" + up.vehicle
    up.insert(0, "session", s)
    for k in ("vehicles", "attacks", "campaigns", "lookalike_sets", "benign_events"):
        for r in out[k]:
            r["session"] = s
    return out, prof, up


def definitions(gen: Path, profiles: set[str], out: Path) -> None:
    """DBC files and one message table for the vehicle models in this package."""
    import cantools
    import yaml
    out.mkdir(parents=True, exist_ok=True)
    raw = {**yaml.safe_load((gen / "config/v31/profiles.yaml").read_text())["profiles"], **yaml.safe_load((gen / "config/v32/comprehensive.yaml").read_text())["profiles"]}
    content = {(r["profile"], r["message"]): r["label"] for r in csv.DictReader(open(gen / "config/v32/message_catalogue.csv"))}
    rows = []
    for name, p in raw.items():
        short = name.split("_")[-1]
        if short not in profiles:
            continue
        shutil.copy2(gen / p["dbc"], out / f"{short}.dbc")
        db = cantools.database.load_file(str(gen / p["dbc"]))
        for m in p["messages"]:
            d = db.get_message_by_name(m["name"])
            rows.append({"profile": short, "message": m["name"], "can_id": f"0x{d.frame_id:03X}", "period_ms": "" if m.get("mode") in ("sporadic", "event") else m.get("period_ms_style", m["period_ms"]), "length": d.length,
                         "content": content.get((name, m["name"]), "simulated")})
    pd.DataFrame(rows).sort_values(["profile", "can_id"]).to_csv(out / "messages.csv", index=False)


def croissant(out: Path, edition: str, version: str, C: pd.DataFrame) -> dict:
    kind = {"text": "sc:Text", "JSON": "sc:Text", "binary": "sc:Text", "bool": "sc:Boolean", "float": "sc:Float"}
    files, sets, records = [], [], []
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()                                                                        # noqa: E731
    for f in C.file.unique():
        key = re.sub(r"\W+", "_", f.replace("/*/*", "")).strip("_")
        if "*" in f:
            sets.append({"@type": "cr:FileSet", "@id": key, "name": key, "containedIn": {"@id": "repository"}, "encodingFormat": "application/x-parquet", "includes": f})
            src = {"fileSet": {"@id": key}}
        else:
            files.append({"@type": "cr:FileObject", "@id": key, "name": f, "contentUrl": f, "containedIn": {"@id": "repository"}, "encodingFormat": "application/x-parquet" if f.endswith("parquet") else "text/csv", "sha256": sha(out / f)})
            src = {"fileObject": {"@id": key}}
        records.append({"@type": "cr:RecordSet", "@id": "rs_" + key, "name": "rs_" + key, "field": [
            {"@type": "cr:Field", "@id": f"rs_{key}/{r.column}", "name": r.column, "description": r.description + (f" [{r.unit}]" if r.unit else ""), "dataType": kind.get(r.type, "sc:Integer"),
             "source": {**src, "extract": {"column": r.column}}} for r in C[C.file == f].itertuples()]})
    return {"@context": {"@language": "en", "@vocab": "https://schema.org/", "sc": "https://schema.org/", "cr": "http://mlcommons.org/croissant/", "rai": "http://mlcommons.org/croissant/RAI/", "dct": "http://purl.org/dc/terms/",
                         "citeAs": "cr:citeAs", "column": "cr:column", "conformsTo": "dct:conformsTo", "data": {"@id": "cr:data", "@type": "@json"}, "dataType": {"@id": "cr:dataType", "@type": "@vocab"},
                         "examples": {"@id": "cr:examples", "@type": "@json"}, "extract": "cr:extract", "field": "cr:field", "fileProperty": "cr:fileProperty", "fileObject": "cr:fileObject", "fileSet": "cr:fileSet", "format": "cr:format",
                         "includes": "cr:includes", "isLiveDataset": "cr:isLiveDataset", "jsonPath": "cr:jsonPath", "key": "cr:key", "md5": "cr:md5", "parentField": "cr:parentField", "path": "cr:path", "recordSet": "cr:recordSet",
                         "references": "cr:references", "regex": "cr:regex", "repeated": "cr:repeated", "replace": "cr:replace", "separator": "cr:separator", "source": "cr:source", "subField": "cr:subField", "transform": "cr:transform"},
            "@type": "sc:Dataset", "conformsTo": "http://mlcommons.org/croissant/1.0", "name": f"FleetCAN-Sim {edition}", "version": version,
            "description": "Synthetic CAN traffic of vehicle fleets with exact labels for single, independent and coordinated attacks.", "license": "https://creativecommons.org/licenses/by/4.0/", "url": "TO BE ADDED ON PUBLICATION",
            "citeAs": "TO BE ADDED ON PUBLICATION", "datePublished": "TO BE ADDED ON PUBLICATION", "rai:dataCollection": "Simulation (SUMO traffic, synthetic vehicle and bus model). No recording of a real vehicle is contained.",
            "distribution": [{"@type": "cr:FileObject", "@id": "repository", "name": "repository", "contentUrl": ".", "encodingFormat": "git+https", "sha256": "TO BE ADDED ON PUBLICATION"}, *files, *sets], "recordSet": records}


def counts(out: Path) -> str:
    S = pd.read_csv(out / "splits.csv").merge(pd.read_csv(out / "ground_truth/sessions.csv"), on="session")
    A, C = pd.read_csv(out / "ground_truth/attacks.csv"), pd.read_csv(out / "ground_truth/campaigns.csv")
    A = A[A.status == "observed"].drop_duplicates(["session", "vehicle", "attack"])
    S["frames"] = [pq.ParquetFile(out / "frames" / r.split / f"{r.session}.parquet").metadata.num_rows for r in S.itertuples()]
    S["attacks"], S["campaigns"] = S.session.map(A.groupby("session").size()).fillna(0), S.session.map(C.groupby("session").size()).fillna(0)
    order = ["trainB", "validationB", "trainA", "validationA", "T1", "T2", "T3", "T4", "T5"]
    rows = ["| Fleet type | Split | Sessions | Vehicles | Frames (million) | Attack bursts observed | Campaigns |", "|---|---|---|---|---|---|---|"]
    g = S.groupby(["fleet_type", "split"]).agg(n=("session", "size"), v=("vehicles", "sum"), f=("frames", "sum"), a=("attacks", "sum"), c=("campaigns", "sum")).reset_index()
    for r in sorted(g.itertuples(), key=lambda r: (r.fleet_type != "lightweight", order.index(r.split))):
        rows.append(f"| {r.fleet_type} | {r.split} | {r.n} | {r.v} | {r.f / 1e6:.1f} | {int(r.a)} | {int(r.c)} |")
    return "\n".join([*rows, f"| **Total** | | {len(S)} | {S.vehicles.sum()} | {S.frames.sum() / 1e6:.1f} | {int(S.attacks.sum())} | {int(S.campaigns.sum())} |"])


def write_hashes(out: Path) -> None:
    lines = []
    for f in sorted(p for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS"):
        h = hashlib.sha256()
        with open(f, "rb") as fh:
            while b := fh.read(1 << 20):
                h.update(b)
        lines.append(f"{h.hexdigest()}  {f.relative_to(out)}")
    (out / "SHA256SUMS").write_text("\n".join(lines) + "\n")


def build(releases: list[Path], gen: Path, sessions: list[str], edition: str, version: str, out: Path) -> None:
    if out.exists():
        raise SystemExit(f"{out} exists; choose a new folder")
    C, cols = columns(), lambda f: C[C.file == f].column.tolist()                                                                     # noqa: E731
    home = {}
    for rel in releases:
        for r in table(rel / "splits.csv").to_dict("records"):
            home[r["session"][2:]] = (rel, r["split"])
    want = sorted({s.removeprefix("s_") for s in sessions} if sessions else home)
    miss = [s for s in want if s not in home]
    if miss:
        raise SystemExit(f"unknown sessions: {miss[:5]}")
    T, prof, ups, splits = {k: [] for k in TRUTH}, [], [], []
    for sid in want:                                                                          # sorted by a hash, so the order says nothing
        rel, split = home[sid]
        frames_and_labels(rel, sid, out, split)
        t, p, u = truth_rows(rel, sid)
        for k in TRUTH:
            T[k] += t[k]
        prof += p
        ups.append(u)
        splits.append({"session": "s_" + sid, "split": split, "fleet_type": "comprehensive_" + p[0]["profile"] if p[0]["profile"] in ("TL", "HL") else "lightweight"})
    pd.DataFrame(splits, columns=cols("splits.csv")).to_csv(out / "splits.csv", index=False)
    for d in ("ground_truth", "operator_metadata"):
        (out / d).mkdir()
    for k in TRUTH:
        order = ["session"] + [c for c in ("vehicle", "attack", "campaign", "lookalike_set", "event", "event_vehicle") if T[k] and c in T[k][0] and c in cols(f"ground_truth/{k}.csv")]
        X = pd.DataFrame(T[k], columns=cols(f"ground_truth/{k}.csv"))
        X.sort_values(order, kind="stable").to_csv(out / "ground_truth" / f"{k}.csv", index=False)
    pd.DataFrame(prof, columns=cols("operator_metadata/vehicle_profiles.csv")).sort_values(["session", "vehicle"]).to_csv(out / "operator_metadata/vehicle_profiles.csv", index=False)
    U = pd.concat([u for u in ups if len(u)], ignore_index=True)[cols("operator_metadata/uploads.parquet")].sort_values(["session", "server_receipt_ns", "vehicle"])
    pq.write_table(pa.Table.from_pandas(U, preserve_index=False).replace_schema_metadata(None), out / "operator_metadata/uploads.parquet", compression="zstd")
    definitions(gen, {p["profile"] for p in prof}, out / "vehicle_definitions")
    C.to_csv(out / "DATA_DICTIONARY.csv", index=False)
    shutil.copytree(KIT / "tools", out / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    for f in (KIT / "docs").glob("*"):
        (out / f.name).write_text(f.read_text().replace("{{EDITION}}", edition).replace("{{VERSION}}", version).replace("{{COUNTS}}", counts(out)))
    meta = {"edition": edition, "version": version, "generator_commit": sorted({json.loads((home[s][0] / "truth" / s / "generator_metadata.json").read_text())["git"]["commit"] for s in want})}
    (out / "VERSION.json").write_text(json.dumps(meta, indent=1))
    (out / "croissant.json").write_text(json.dumps(croissant(out, edition, version, C), indent=1))
    write_hashes(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="releases", nargs="+", required=True)
    for x in ("generator", "edition", "version", "out"):
        ap.add_argument("--" + x, required=True)
    ap.add_argument("--sessions")
    a = ap.parse_args()
    build([Path(p).expanduser() for p in a.releases], Path(a.generator).expanduser(), Path(a.sessions).read_text().split() if a.sessions else [], a.edition, a.version, Path(a.out).expanduser())
