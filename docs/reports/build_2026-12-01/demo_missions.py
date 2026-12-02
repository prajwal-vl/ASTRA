"""Checks imported landers with the backend, then flies the exact demo settings. Usage: demo_missions.py SETTINGS"""
import copy
import json
import os
import pathlib
import sys
import tempfile
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"


def fly(job):
    name, kind, data, agl = job
    row = {"mission": name}
    try:
        from autonomy.planning.feasibility import preflight
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        if kind == "demo":
            _, d = P.build_config_dict("vikram", data["overrides"])
            P.check_config("touchdown", d)
            P.check_world(P.get_preset("vikram"), d)
        else:                                  # saved, then loaded as the app does, in a temporary folder
            with tempfile.TemporaryDirectory() as tmp:
                P.save_custom(copy.deepcopy(data), pathlib.Path(tmp))
                _, d = P.build_config_dict(data["id"], {}, pathlib.Path(tmp))
                P.check_config("touchdown", d)
                P.check_world(P.get_preset(data["id"], pathlib.Path(tmp)), d)
        row["warning"] = preflight(TouchdownConfig.from_dict(copy.deepcopy(d)))["verdict"]
        m = TouchdownMission(TouchdownConfig.from_dict(copy.deepcopy(d)))
        assert m.cfg.controller == "pid" and m.cfg.lidar.sensor == "lidar" and not m.cfg.health_rules.robust
        if agl:
            while not m.supervisor.terminal and m._agl_true() > agl:
                m.step()
            m.inject_hazard(float(m.target[0]), float(m.target[1]), 6.0)
        m.run()
        r = m.result
        row.update(outcome=r["outcome"], abort=any(h["to"] == "ABORT" for h in r["phase_history"]),
                   site_changes=r["diversions"], error_m=round(r["landing_error_m"], 2), fuel_kg=round(r["fuel_remaining_kg"], 1),
                   time_s=r["mission_time_s"],
                   isolated={c: round(f["isolated"], 1) for c, f in m.health.first.items() if "isolated" in f},
                   failed_checks=[c for c, ok in ((r.get("touchdown") or {}).get("checks") or {}).items() if not ok])
    except Exception as e:  # noqa: BLE001 - report it, don't hide it
        row.update(outcome="ERROR", error=repr(e)[:300])
    return row


if __name__ == "__main__":
    from simulation import presets as P
    s = json.load(open(sys.argv[1], encoding="utf-8"))
    for body in ("moon", "mars"):
        P.validate_preset(copy.deepcopy(s[body]))
        print(f"backend accepts the {body} example file")
    jobs = []
    for d in s["demos"]:
        if d["id"] == "hazard":
            jobs += [(f"{d['name']} at {a} m", "demo", d, a) for a in (120, 60)]
        else:
            jobs.append((d["name"], "demo", d, None))
    jobs.append(("Example lander (imported)", "import", s["moon"], None))
    with get_context("spawn").Pool(6) as pool:
        for row in pool.imap(fly, jobs):
            print(json.dumps(row), flush=True)
