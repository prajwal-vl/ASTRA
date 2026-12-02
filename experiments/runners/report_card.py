"""Report card: flies one lander through a fixed set of simulated missions and reports every result.

The backend runs this as a separate process: python -m experiments.runners.report_card JOB_DIR
JOB_DIR/job.json has the checked settings. Progress and results are saved in JOB_DIR/status.json.
Passing means "passed these simulation checks". It isn't a certification.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
from multiprocessing import get_context
from pathlib import Path

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_k] = "1"

ROOT = Path(__file__).resolve().parents[2]
SEEDS = (901, 902, 903)               # only for report cards: never use them for tuning or a final test
DRIFT = {"radar": ("altimeter", 1.0, "Radar drift"), "laser": ("altimeter_laser", 1.0, "Laser drift"),
         "trn": ("position", 0.6, "TRN position drift"), "velo": ("velocimeter", 0.05, "Velocimeter drift")}
LABEL = {"clean": "Normal landing", "late_hazard": "Late hazard", **{k: v[2] for k, v in DRIFT.items()}}
DRIFT_START, HAZARD_AGL, HAZARD_RADIUS = 20.0, 120.0, 6.0
NOTICE = ("These are results from a small, fixed set of ASTRA simulations. They aren't a certification or proof of "
          "real-world safety.")


def cases(has_laser: bool, disabled=()) -> list[str]:
    return ["clean", "late_hazard", *(k for k in DRIFT if (k != "laser" or has_laser) and DRIFT[k][0] not in disabled)]


def passed(case: str, row: dict) -> bool:
    """What each mission must do. Any run error, ABORT or extra sensor isolation fails the check."""
    if row.get("error") or row.get("outcome") != "landed" or row.get("abort"):
        return False
    isolated = row.get("isolated") or {}
    if case in DRIFT:
        channel = DRIFT[case][0]
        return set(isolated) == {channel} and isolated[channel] >= DRIFT_START
    if isolated:
        return False
    return case != "late_hazard" or bool(row.get("hazard_on_target")) and row.get("site_changes_after_hazard", 0) >= 1


def run_case(job: tuple[str, int, dict]) -> dict:
    case, seed, config = job
    row = {"case": case, "label": LABEL[case], "seed": seed}
    try:
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        d = copy.deepcopy(config)
        d["seed"], d["fault_schedule"] = seed, []
        if case in DRIFT:
            channel, rate, _ = DRIFT[case]
            d["fault_schedule"] = [{"channel": channel, "kind": "drift", "trigger": "time", "at": DRIFT_START, "value": rate}]
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        if case == "late_hazard":
            while not m.supervisor.terminal and m._agl_true() > HAZARD_AGL and m.t <= m.cfg.supervisor.max_mission_time + 1:
                m.step()
            if m.supervisor.terminal:
                row["hazard_on_target"] = False
            else:
                before = m.diversions
                row["hazard_on_target"] = bool(m.inject_hazard(float(m.target[0]), float(m.target[1]), HAZARD_RADIUS)["affects_target"])
                m.run()
                row["site_changes_after_hazard"] = m.diversions - before
        m.run()
        r = m.result or {}
        row.update(
            outcome=r.get("outcome", "unfinished"), abort=any(h["to"] == "ABORT" for h in r.get("phase_history", [])),
            site_changes=r.get("diversions"), landing_error_m=_rounded(r.get("landing_error_m"), 2),
            fuel_kg=_rounded(r.get("fuel_remaining_kg"), 1), time_s=_rounded(r.get("mission_time_s"), 1),
            isolated={c: round(float(f["isolated"]), 1) for c, f in m.health.first.items() if "isolated" in f},
            failed_checks=[k for k, ok in ((r.get("touchdown") or {}).get("checks") or {}).items() if not ok])
    except Exception as e:  # noqa: BLE001 - show the error on the report card
        row["error"] = repr(e)[:300]
    row["passed"] = passed(case, row)
    return row


def _rounded(v, digits):
    return round(float(v), digits) if v is not None and float("-inf") < float(v) < float("inf") else None


def groups(rows: list[dict], order: list[str]) -> list[dict]:
    out = []
    for case in order:
        g = [r for r in rows if r["case"] == case]
        if g:
            out.append({"case": case, "label": LABEL[case], "passed": sum(r["passed"] for r in g), "runs": len(g)})
    return out


def code_fingerprint() -> str:
    h = hashlib.sha256()
    for p in sorted(p for d in ("simulation", "autonomy", "shared") for p in (ROOT / d).rglob("*.py")) + [Path(__file__).resolve()]:
        h.update(p.relative_to(ROOT).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def save(folder: Path, status: dict) -> None:
    """Replace the file in one step, so the app never reads a half-written result."""
    tmp = folder / "status.tmp"
    tmp.write_text(json.dumps(status, allow_nan=False))
    os.replace(tmp, folder / "status.json")


def run(folder: Path, workers: int | None = None) -> dict:
    job = json.loads((folder / "job.json").read_text())
    config = job["config"]
    sensors = config.get("sensors") or {}
    order = cases(bool(sensors.get("laser_altimeter")), sensors.get("disabled") or ())
    todo = [(c, s, config) for c in order for s in SEEDS[:job["seeds"]]]
    status = {**{k: job[k] for k in ("id", "preset", "name", "unchecked", "created")}, "status": "running", "notice": NOTICE,
              "seeds": list(SEEDS[:job["seeds"]]), "controller": config.get("controller"),
              "hazard_sensor": (config.get("lidar") or {}).get("sensor"),
              "settings_fingerprint": hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest(),
              "code_fingerprint": code_fingerprint(), "total": len(todo), "rows": [], "groups": [], "error": None}
    save(folder, status)
    try:
        rank = {c: i for i, c in enumerate(order)}
        with get_context("spawn").Pool(workers or min(4, max(1, (os.cpu_count() or 2) - 2))) as pool:
            for row in pool.imap_unordered(run_case, todo):
                status["rows"] = sorted([*status["rows"], row], key=lambda r: (rank[r["case"]], r["seed"]))
                status["groups"] = groups(status["rows"], order)
                save(folder, status)
        status["status"] = "completed"
    except Exception as e:  # noqa: BLE001
        status.update(status="failed", error=repr(e)[:300])
    save(folder, status)
    return status


if __name__ == "__main__":
    sys.exit(0 if run(Path(sys.argv[1]))["status"] == "completed" else 1)
