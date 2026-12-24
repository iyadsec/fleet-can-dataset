"""Run generator 3.1 sessions (pilots). Writes only below --out; refuses any folder that belongs to Dataset 3.0.
Usage: .venv/bin/python scripts/v31_run.py --level 3 --out DIR [--workers 4] [--sessions 0 5]"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
RESERVE_GB = 27.0


def guard(out: Path) -> None:
    p = str(out.resolve()).lower()
    if "fleetcan-sim-3.0" in p or "fleetcan_data" in p or "release-candidate" in p:
        raise SystemExit(f"refusing to write into a Dataset 3.0 location: {out}")


def configs(s: dict, work: Path) -> Path:
    import fcs3_run
    p = fcs3_run.write_configs(s, work)
    x = yaml.safe_load(p.read_text())
    x["experiment"].update(dataset_version=f"pilot-3.1-level{s['level']}", description="generator 3.1 pilot session; not part of any release")
    x["simulation"]["route_generation"]["network"] = f"{s['network_dir']}/{s['network']}"
    x["simulation"]["route_generation"].update(s.get("route") or {})                       # 3.2
    if s["mobility"]:
        x["simulation"]["mobility"] = s["mobility"]
    p.write_text(yaml.safe_dump(x, sort_keys=False))
    if s["level"] >= 3:
        f = p.parent / "fleet.yaml"
        y = yaml.safe_load(f.read_text())
        y["profiles_file"] = s.get("profiles_files") or ["config/v31/profiles.yaml"]
        f.write_text(yaml.safe_dump(y, sort_keys=False))
    return p


def run(s: dict, out: str) -> dict:
    from src import fcs3_export, v31_release
    from fcs3_verify import verify_export
    out = Path(out)
    work, rel, sid, t0 = out / "work", out / "release", s["session_id"], time.time()
    if shutil.disk_usage(out).free / 1e9 < RESERVE_GB:
        return dict(sid=sid, status="storage_stop")
    for sub in ("raw", "ground_truth", "validation", "metadata", "generated_sumo", ".incomplete"):
        shutil.rmtree(work / sub / sid, ignore_errors=True)
    for sub in ("observable", "labels", "deployment_metadata", "truth"):
        shutil.rmtree(rel / sub / sid, ignore_errors=True)
    cfg = configs(s, work)
    log = out / "logs" / f"{sid}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as fh:
        rc = subprocess.run([sys.executable, "-B", "-m", "src.orchestrator", "--config", str(cfg), "--session-id", sid], cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT).returncode
    vr = work / "validation" / sid / "validation_report.json"
    verdict = json.loads(vr.read_text())["overall"] if vr.exists() else "MISSING"
    row = dict(sid=sid, level=s["level"], group=s["group"], rc=rc, validation=verdict)
    if verdict != "PASS":
        fails = [c for c in json.loads(vr.read_text())["checks"] if c["status"] == "FAIL"] if vr.exists() else []
        return dict(row, status="failed", detail=[(c["id"], c["detail"][:200]) for c in fails], secs=round(time.time() - t0))
    st = fcs3_export.export_session(s, work, rel)
    prob = verify_export(s, rel, st)
    shutil.copy2(work / "metadata" / sid / "metadata.json", rel / "truth" / sid / "generator_metadata.json")
    v31_release.finalize(s, work, rel)
    (rel / "truth" / sid / "design.json").write_text(json.dumps(s))
    for sub in ("raw", "ground_truth", "generated_sumo"):
        shutil.rmtree(work / sub / sid, ignore_errors=True)
    return dict(row, status="ok" if not prob else "export_problem", detail=prob, frames=st["kept"], secs=round(time.time() - t0))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--level", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--sessions", type=int, nargs="*")
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    guard(out)
    out.mkdir(parents=True, exist_ok=True)
    import v31_design
    from src import v31_release
    S = v31_design.pilot2(a.level)
    S = [S[i] for i in a.sessions] if a.sessions else S
    with ProcessPoolExecutor(a.workers) as ex:
        for r in ex.map(run, S, [str(out)] * len(S)):
            print(json.dumps(r), flush=True)
    v31_release.write_index(out / "release", S)
