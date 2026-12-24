"""fleetcan-sim-3.0: batch generation (parallel, resumable, storage-guarded).

Per session: write the generator configuration -> run the orchestrator (loopback transport, Parquet, validation
on) -> require validation PASS -> export to the release layout (src/fcs3_export.py) -> verify the export ->
delete the session's raw intermediates (only after the export verified). Completed sessions are recorded in
<out>/session_status.csv and skipped on re-run; an interrupted session is regenerated from scratch.

Storage guard: free space on the output volume is sampled every 5 s (storage_log.csv). No session starts when free
space is below reserve + the session's estimated peak need; if free space falls below reserve + 2 GB all running
sessions are stopped and the run exits (status 'storage_stop'). Peak simultaneous use is recorded.

Usage: .venv/bin/python scripts/fcs3_run.py --matrix configs/fleetcan_sim_3_0_pilot.yaml --out ~/fleetcan_data/fleetcan-sim-3.0-pilot
       [--workers 8] [--reserve-gb 25] [--max-project-gb 155] [--sessions SID ...]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import multiprocessing
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PY = str(ROOT / ".venv" / "bin" / "python")
STATUS_COLS = ["session_id", "status", "validation", "frames_raw", "frames_kept", "wall_s", "raw_bytes_peak",
               "release_bytes", "export_max_rss_gb", "generator_max_rss_gb", "utc"]
BYTES_PER_RAW_FRAME = 120          # conservative estimate of raw + ground-truth bytes during generation


def du(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.exists() else 0


def free_gb(p: Path) -> float:
    return shutil.disk_usage(p).free / 1e9


def write_configs(s: dict, work: Path) -> Path:
    d = work / "configs" / s["session_id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "campaigns.yaml").write_text(yaml.safe_dump({"campaigns": s["generator"]["campaigns"]}, sort_keys=False))
    (d / "attacks.yaml").write_text(yaml.safe_dump({"attacks": s["generator"]["attacks"]}, sort_keys=False))
    fleet_cfg = f"config/fcs3/fleets/fleet_{s['N']}.yaml"
    if s.get("instances"):                       # D-15: explicit vehicles, each on its own profile instance
        fl = {"profiles_file": ["config/profiles/profiles_abc.yaml", "config/fcs2/profiles_d_h.yaml"],
              "profiles": s["instance_profiles"],
              "fleet": {"channel_pattern": "vcan{index}",
                        "vehicles": [{"id": v, "profile": s["instances"][v]} for v in s["fleet"]],
                        "switch_on": {"range_s": [0.0, 1.0], "resolution_s": 0.000001}, "ecu_jitter": {"fraction": 0.01}}}
        (d / "fleet.yaml").write_text(yaml.safe_dump(fl, sort_keys=False))
        fleet_cfg = str(d / "fleet.yaml")
    exp = {"experiment": {"experiment_id": s["session_id"], "dataset_version": "fleetcan-sim-3.0",
                          "scenario_id": s["scenario_id"], "description": "fleetcan-sim-3.0 session", "seed": s["seed"],
                          "tags": {"design_seed": s["seed"]}},
           "simulation": {"route_generation": {"method": "grid_rings_v3",
                                               "network": f"sumo/network/fcs3/{s['network']}"},
                          "step_length_s": 0.01, "duration_s": s["T_obs_s"], "realtime": False},
           "can": {"transport": "loopback", "bus_model": "logical", "frame_format": "classical", "capture_drain_s": 0.5},
           "output": {"root": str(work)}, "storage": {"format": "parquet"},
           "fleet_config": fleet_cfg,
           "attacks_config": str(d / "attacks.yaml"), "campaigns_config": str(d / "campaigns.yaml")}
    (d / "experiment.yaml").write_text(yaml.safe_dump(exp, sort_keys=False))
    return d / "experiment.yaml"


def view_designs(s: dict) -> list[dict]:
    """The design of each export view. Without views: the session itself. Long horizon: 'continuous' (all frames)
    and 'sparse' (every vehicle observed only inside the observation blocks), each with its own opaque sid."""
    if not s.get("views"):
        return [s]
    out = []
    for name, blocks in s["views"].items():
        d = json.loads(json.dumps(s))
        d["session_id"] = hashlib.sha256(f"{s['session_id']}|view|{name}".encode()).hexdigest()[:16]
        d["view"], d["source_session"] = name, s["session_id"]
        if blocks:
            d["plan"]["online"] = {v: blocks for v in d["fleet"]}
        out.append(d)
    return out


def est_bytes(s: dict) -> int:
    return int(s["N"] * s["T_obs_s"] * 330 * BYTES_PER_RAW_FRAME)


def est_mem_gb(s: dict) -> float:
    """G-15: conservative per-session peak memory (generator or exporter, whichever is larger), from the long-horizon
    feasibility sample: worker peaks <= 12.3 GB at 17-29 M frames, <= 5.5 GB at <= 4 M frames."""
    return 5.0 + 0.3 * s["N"] * s["T_obs_s"] * 330 / 1e6


def admissible(s: dict, running: list[dict], max_mframes: float, max_gb: float) -> bool:
    """Memory guard: s may start next to the running sessions (frame budget and G-15 estimated-peak budget)."""
    mf = lambda x: x["N"] * x["T_obs_s"] * 330 / 1e6                                  # noqa: E731
    return (sum(map(mf, running)) + mf(s) <= max_mframes
            and sum(map(est_mem_gb, running)) + est_mem_gb(s) <= max_gb)


def make_pool(workers: int) -> ProcessPoolExecutor:
    """G-14: one session per worker process, so ru_maxrss (self = exporter, children = generator) is that session's own
    peak rather than a running maximum over the worker's earlier sessions."""
    return ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"), max_tasks_per_child=1)


def run_session(s: dict, out: str) -> dict:
    """Worker: generate, validate, export, verify, clean up. Returns a status row."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from src import fcs3_export
    from fcs3_verify import verify_export
    out = Path(out)
    work, release = out / "work", out / "release"
    sid = s["session_id"]
    for sub in ("raw", "ground_truth", "validation", "metadata", "generated_sumo", ".incomplete"):
        p = work / sub / sid
        if p.exists():
            shutil.rmtree(p)
    views = view_designs(s)
    for sub in ("observable", "labels", "deployment_metadata", "truth"):
        for d_ in views:
            p = release / sub / d_["session_id"]
            if p.exists():
                shutil.rmtree(p)
    cfg = write_configs(s, work)
    logf = out / "logs" / f"{sid}.log"
    logf.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    peak = 0
    with open(logf, "w") as lf:
        proc = subprocess.Popen([PY, "-m", "src.orchestrator", "--config", str(cfg), "--session-id", sid], cwd=ROOT,
                                stdout=lf, stderr=subprocess.STDOUT)
        while proc.poll() is None:
            time.sleep(5)
            peak = max(peak, du(work / ".incomplete" / sid))
        rc = proc.returncode
    vr = work / "validation" / sid / "validation_report.json"
    verdict = json.loads(vr.read_text())["overall"] if vr.exists() else "MISSING"
    md = work / "metadata" / sid / "metadata.json"
    row = {"session_id": sid, "validation": verdict, "wall_s": None, "raw_bytes_peak": peak, "frames_raw": "",
           "frames_kept": "", "release_bytes": "", "utc": ""}
    if rc != 0 or verdict != "PASS" or not md.exists():
        row.update(status="generation_failed", wall_s=round(time.time() - t0, 1))
        return row
    meta = json.loads(md.read_text())
    row["frames_raw"] = meta["transport_stats"]["total"]["captured"]
    peak = max(peak, du(work / "raw" / sid) + du(work / "ground_truth" / sid))
    problems, kept = [], 0
    for d_ in views:                                  # one simulation, one or more export views (long horizon)
        stats = fcs3_export.export_session(d_, work, release, raw_sid=sid)
        problems += verify_export(d_, release, stats)
        kept += stats["kept"]
    row.update(frames_kept=kept, raw_bytes_peak=peak)
    if problems:
        row.update(status="export_failed", wall_s=round(time.time() - t0, 1))
        (out / "logs" / f"{sid}.export_problems.json").write_text(json.dumps(problems, indent=1))
        return row
    for d_ in views:
        tr = release / "truth" / d_["session_id"]
        shutil.copy2(vr, tr / "generator_validation_report.json")
        shutil.copy2(md, tr / "generator_metadata.json")
    for sub in ("raw", "ground_truth", "generated_sumo"):          # verified -> raw intermediates are removed
        shutil.rmtree(work / sub / sid, ignore_errors=True)
    import resource
    k = 1e9 if sys.platform == "darwin" else 1e6                     # ru_maxrss: bytes on macOS, KiB on Linux
    row.update(export_max_rss_gb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / k, 2),
               generator_max_rss_gb=round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / k, 2))
    row.update(status="ok", wall_s=round(time.time() - t0, 1),
               release_bytes=sum(du(release / sub / d_["session_id"]) for d_ in views
                                 for sub in ("observable", "labels", "deployment_metadata", "truth")))
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--reserve-gb", type=float, default=25.0)
    ap.add_argument("--max-project-gb", type=float, default=155.0)
    ap.add_argument("--sessions", nargs="*")
    ap.add_argument("--max-concurrent-mframes", type=float, default=float("inf"),
                    help="memory guard: at most this many million frames (N x T x 330) in running sessions")
    ap.add_argument("--max-concurrent-gb", type=float, default=float("inf"),
                    help="memory guard (G-15): at most this much estimated peak memory (est_mem_gb) in running sessions")
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    mpath = Path(a.matrix)
    msha = hashlib.sha256(mpath.read_bytes()).hexdigest()
    sessions = yaml.safe_load(mpath.read_text())["sessions"]
    if a.sessions:
        sessions = [s for s in sessions if s["session_id"] in set(a.sessions)]
    status_f = out / "session_status.csv"
    done = set()
    if status_f.exists():
        done = {r["session_id"] for r in csv.DictReader(open(status_f)) if r["status"] == "ok"}
    todo = sorted((s for s in sessions if s["session_id"] not in done), key=lambda s: -est_bytes(s))
    man = json.dumps({"matrix": str(mpath), "matrix_sha256": msha, "workers": a.workers, "reserve_gb": a.reserve_gb,
                      "max_project_gb": a.max_project_gb, "generator_root": str(ROOT)}, indent=1)
    (out / "run_manifest.json").write_text(man)
    (out / "run_manifests").mkdir(exist_ok=True)          # one record per matrix file (sharded main matrix)
    (out / "run_manifests" / f"{mpath.stem}.json").write_text(man)
    print(f"{len(sessions)} sessions, {len(todo)} to run, matrix {msha[:12]}, free {free_gb(out):.1f} GB", flush=True)

    stop = threading.Event()
    peak = {"min_free_gb": free_gb(out), "max_project_bytes": du(out)}

    def monitor():
        with open(out / "storage_log.csv", "a", newline="") as fh:
            w = csv.writer(fh)
            while not stop.is_set():
                fg, pb = free_gb(out), du(out)
                peak["min_free_gb"] = min(peak["min_free_gb"], fg)
                peak["max_project_bytes"] = max(peak["max_project_bytes"], pb)
                w.writerow([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), round(fg, 3), pb])
                fh.flush()
                if fg < a.reserve_gb + 2.0 or pb > a.max_project_gb * 1e9:
                    peak["storage_stop"] = True
                    stop.set()
                time.sleep(5)

    mon = threading.Thread(target=monitor, daemon=True)
    mon.start()
    new = not status_f.exists()
    fh = open(status_f, "a", newline="")
    sw = csv.DictWriter(fh, STATUS_COLS)
    if new:
        sw.writeheader()
    t_all = time.time()
    with make_pool(a.workers) as ex:
        running = {}
        queue = list(todo)
        while queue or running:
            while queue and len(running) < a.workers and not stop.is_set():
                s = queue[0]
                fits = lambda x: admissible(x, list(running.values()), a.max_concurrent_mframes,  # noqa: E731
                                            a.max_concurrent_gb)
                if running and not fits(s):
                    s = next((x for x in queue if fits(x)), None)
                    if s is None:
                        break
                    queue.remove(s)
                    queue.insert(0, s)
                need = sum(est_bytes(x) for x in [s] + [r for r in running.values()]) / 1e9
                if free_gb(out) - need < a.reserve_gb:
                    if not running:
                        print(f"STOP: {s['session_id']} needs ~{need:.1f} GB above the {a.reserve_gb} GB reserve", flush=True)
                        stop.set()
                    break
                queue.pop(0)
                running[ex.submit(run_session, s, str(out))] = s
            if not running:
                break
            fin, _ = wait(list(running), timeout=10, return_when=FIRST_COMPLETED)
            for fu in fin:
                s = running.pop(fu)
                try:
                    row = fu.result()
                except Exception as e:                                       # recorded, never silent
                    row = {"session_id": s["session_id"], "status": f"error:{type(e).__name__}:{e}"[:200]}
                row["utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                sw.writerow({k: row.get(k, "") for k in STATUS_COLS})
                fh.flush()
                print(f"{row['session_id']} {row['status']} frames={row.get('frames_kept')} {row.get('wall_s')}s "
                      f"elapsed={(time.time() - t_all) / 60:.1f}min free={free_gb(out):.1f}GB", flush=True)
            if stop.is_set() and peak.get("storage_stop"):
                for fu in running:
                    fu.cancel()
                ex.shutdown(wait=False, cancel_futures=True)
                subprocess.run(["pkill", "-f", f"src.orchestrator --config {out}"], check=False)
                print("STORAGE STOP: free space reached the reserve; running sessions stopped", flush=True)
                break
    stop.set()
    mon.join(timeout=10)
    peak.update({"wall_h": round((time.time() - t_all) / 3600, 3), "end_free_gb": free_gb(out),
                 "end_project_bytes": du(out)})
    (out / "storage_peak.json").write_text(json.dumps(peak, indent=1))
    print("storage", peak, flush=True)


if __name__ == "__main__":
    main()
