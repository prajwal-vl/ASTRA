"""Full missions for the accuracy report. Fixed seeds, every result printed, nothing tuned."""
import json
import os
import time
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

DRIFT = {"altimeter": 1.0, "altimeter_laser": 1.0, "position": 0.6, "velocimeter": 0.05}
JOBS = [("insight_clean", s, {}) for s in range(301, 306)]
JOBS += [("vikram_drift", s, {"channel": c}) for c in DRIFT for s in (301, 302, 303)]
JOBS += [("vikram_no_monitor", s, {"channel": "velocimeter"}) for s in (301, 302, 303)]
JOBS += [("vikram_late_hazard", s, {"agl": a}) for a in (120, 60) for s in (301, 302)]
JOBS += [("vikram_camera", s, {}) for s in (301, 302, 303)]
JOBS += [("rover_" + r, s, {}) for r in ("pragyan", "perseverance") for s in (301, 302)]


def lander(kind, seed, opt):
    from simulation import presets as P
    from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
    pid = "insight" if kind == "insight_clean" else "vikram"
    over = {"seed": seed}
    if pid == "vikram" and kind != "vikram_camera":
        over["lidar"] = {"sensor": "lidar"}
    if "channel" in opt:
        over["fault_schedule"] = [{"channel": opt["channel"], "kind": "drift", "trigger": "time", "at": 20.0,
                                   "value": DRIFT[opt["channel"]]}]
    if kind == "vikram_no_monitor":
        over["sensor_health"] = False
    _, d = P.build_config_dict(pid, over)
    P.check_config("touchdown", d)
    m = TouchdownMission(TouchdownConfig.from_dict(d))
    out = {}
    if kind == "vikram_late_hazard":
        while not m.supervisor.terminal and m._agl_true() > opt["agl"]:
            m.step()
        before = m.diversions
        hz = m.inject_hazard(float(m.target[0]), float(m.target[1]), 6.0)
        t_add = m.t
        m.run()
        div = [e["t"] for e in m.events if e["kind"] in ("diversion", "abort") and e["t"] >= t_add]
        out = {"hazard_on_target": hz.get("affects_target"), "changes_after": m.diversions - before,
               "reaction_s": round(div[0] - t_add, 2) if div else None}
    else:
        m.run()
    r = m.result or {}
    td = r.get("touchdown") or {}
    faults = r.get("sensor_faults") or {}
    if "channel" in opt:
        ch = opt["channel"]
        first = m.health.first if m.health else {}
        out = {"isolated": sorted(c for c, f in first.items() if "isolated" in f),
               "delay_s": (faults.get(ch) or {}).get("detection_delay_s"),
               "guidance_changes": len(m.guidance_adaptations),
               "nav_error_m": round(r.get("final_position_estimation_error_m") or -1, 1)}
    return {**out, "outcome": r.get("outcome"), "abort": td.get("aborted"), "changes": m.diversions,
            "error_m": None if r.get("landing_error_m") is None else round(r["landing_error_m"], 2),
            "vz": None if td.get("vertical_speed") is None else round(td["vertical_speed"], 2),
            "fuel_kg": None if r.get("fuel_remaining_kg") is None else round(r["fuel_remaining_kg"], 1),
            "failed_checks": [k for k, v in (td.get("checks") or {}).items() if not v]}


def rover(kind, seed):
    from simulation import presets as P
    from simulation.rover.mission import RoverConfig, RoverMission
    _, d = P.build_config_dict(kind[6:], {"seed": seed, "terrain": 1})      # terrain 1 is a development terrain
    P.check_config("rover", d)
    m = RoverMission(RoverConfig.from_dict(d))
    try:
        while not m.terminal:
            m.step()
        r = m.result or {}
        return {"outcome": r.get("outcome"), "success": r.get("success"), "to_goal_m": r.get("final_distance_to_target_m"),
                "collisions": r.get("collisions"), "time_s": r.get("mission_time_s")}
    finally:
        m.close()


def work(job):
    kind, seed, opt = job
    t0 = time.time()
    try:
        res = rover(kind, seed) if kind.startswith("rover_") else lander(kind, seed, opt)
    except Exception as e:  # noqa: BLE001 - report it, don't hide it
        res = {"outcome": "ERROR", "error": repr(e)[:200]}
    return {"kind": kind, "seed": seed, **opt, **res, "real_s": round(time.time() - t0)}


if __name__ == "__main__":
    print("jobs:", len(JOBS), flush=True)
    with get_context("spawn").Pool(5) as pool:
        for row in pool.imap_unordered(work, JOBS):
            print(json.dumps(row), flush=True)
    print("DONE")
