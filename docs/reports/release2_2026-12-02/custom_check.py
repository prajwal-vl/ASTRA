"""One short check per customization feature (seed 1001, already used for development)."""
import copy
import os
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

RADAR = [{"sensor": "radar", "kind": "drift", "trigger": "time", "at": 20.0, "value": 1.0}]
VELO = [{"sensor": "velocimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 0.15, "axis": 2}]
CASES = {
    "Vikram, custom low gravity and rough ground": ("vikram", {"environment": {"gravity": 1.3, "slope_deg": 3.0, "craters": 60, "rocks_per_km2": 1200}}),
    "InSight on the Moon": ("insight", {"environment": "moon"}),
    "Mars lander, thicker air and 12 m/s wind": ("astra_default_mars", {"environment": {"air_density": 0.06, "wind": [12.0, 0.0], "gusts": 2.5}}),
    "Vikram, laser + TRN + velocimeter only": ("vikram", {"sensors": {"radar": False, "speed_camera": False}}),
    "Vikram, no laser or speed camera, radar fault": ("vikram", {"sensors": {"laser": False, "speed_camera": False}, "faults": RADAR}),
    "Vikram, custom gravity 2.0, velocimeter fault": ("vikram", {"environment": {"gravity": 2.0}, "faults": VELO}),
}


def run(name):
    from simulation import custom_mission as M
    from simulation import presets as P
    from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
    pid, change = CASES[name]
    doc = M.from_preset(P.BUILTIN[pid])
    for k, v in change.items():
        doc[k] = M.environment_defaults()[v] if k == "environment" and isinstance(v, str) else {**doc[k], **v} if isinstance(v, dict) else v
    doc["landing"]["seed"] = 1001
    r = M.check(doc)
    if r["problems"]:
        return f"{name}: PROBLEMS {r['problems']}"
    c = TouchdownConfig.from_dict(copy.deepcopy(r["preset"]["config"]))
    from autonomy.planning.feasibility import preflight
    verdict = preflight(c)["verdict"]
    m = TouchdownMission(c)
    m.run()
    q, td = m.result, m.result.get("touchdown") or {}
    iso = {k: round(v["isolated"], 1) for k, v in m.health.first.items() if "isolated" in v}
    return (f"{name}: {q['outcome']} | pre-flight {verdict} | error {q.get('landing_error_m')} m | fuel {q.get('fuel_remaining_kg')} kg | t {q.get('mission_time_s')} | "
            f"vz {td.get('vertical_speed')} vh {td.get('horizontal_speed')} | site changes {q.get('diversions')} | isolated {iso} | "
            f"abort {any(h['to'] == 'ABORT' for h in q['phase_history'])} | failed {[k for k, ok in (td.get('checks') or {}).items() if not ok]}")


if __name__ == "__main__":
    with get_context("spawn").Pool(6) as pool:
        for text in pool.imap_unordered(run, list(CASES)):
            print(text, flush=True)
