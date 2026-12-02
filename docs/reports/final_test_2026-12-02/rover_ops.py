"""Rover missions with real sizes, on development terrains 1-3 only (4-5 are never used for tuning).

Usage: rover_ops.py drive|ops SEEDS [rovers]     ops = what the app's rover page runs: tasks, then return to the lander
"""
import os
import sys
from multiprocessing import get_context

os.environ["OMP_NUM_THREADS"] = "1"


def run(job):
    mode, pid, terrain, seed = job
    key = f"{mode} {pid:13s} terrain {terrain} seed {seed}"
    try:
        from simulation import presets as P
        from simulation.rover.mission import RoverConfig, RoverMission
        over = {"seed": seed, "terrain": terrain}
        if mode == "ops":                      # the rover page's own settings
            over.update(ground_ops=True, initial_battery=0.8, max_speed=0.6)
        d = over if pid == "default" else P.build_config_dict(pid, over)[1]
        m = RoverMission(RoverConfig.from_dict(d))
        r = m.run()
        why = [e["message"][:120] for e in m.events if any(w in e["message"] for w in ("SAFE-HALT", "no traversable", "Mission end"))][-1:]
        hits = [round(e["t"]) for e in m.events if "COLLISION" in e["message"]]
        extra = ""
        if m.ops is not None:
            tasks = m.ops.tasks
            extra = f" tasks done {sum(t['status'] == 'done' for t in tasks)}/{len(tasks)} mode {m.ops.mode}"
        out = (bool(r.get("success")), m.collisions, f"{r['outcome']} success={r.get('success')}{extra} t={m.t:.0f}s dist={r['final_distance_to_target_m']:.1f} "
               f"battery={r['remaining_battery_soc']:.2f} route={r['route_length_m']:.0f}m collisions={m.collisions} at {hits[:6]} "
               f"violations={sorted({v['type'] for v in m.violations})} {why}")
        m.close()
    except Exception as e:  # noqa: BLE001
        import traceback
        out = (False, -1, f"ERROR {e!r} {traceback.format_exc()[-500:]}")
    return key, out, pid


if __name__ == "__main__":
    mode, seeds = sys.argv[1], [int(s) for s in sys.argv[2].split(",")]
    rovers = (sys.argv[3] if len(sys.argv) > 3 else "pragyan,perseverance").split(",")
    jobs = [(mode, p, t, s) for p in rovers for t in (1, 2, 3) for s in seeds]
    with get_context("spawn").Pool(int(os.environ.get("WORKERS", "4"))) as pool:
        rows = sorted(pool.imap_unordered(run, jobs, chunksize=1))
    for key, out, _ in rows:
        print(key + ":", out[2], flush=True)
    for p in rovers:
        g = [o for _, o, q in rows if q == p]
        print(f"TOTAL {mode} {p}: success {sum(o[0] for o in g)}/{len(g)}, drives with collisions {sum(o[1] > 0 for o in g)}, errors {sum(o[1] < 0 for o in g)}")
