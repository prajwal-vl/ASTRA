"""Full closed-loop missions: the old filter (ekf) against the navigation bank, on the same seeds and faults.

Development seeds only (1101-1130). Usage: closed.py OUT.json FIRST_SEED LAST_SEED [controllers] [arms] [cases]

Rules, written before the first run. The bank passes on development seeds only if ALL of these hold:
  1. no errors, and every planned mission has a result
  2. no fault: the bank isolates nothing and lands at least as often as the old filter
  3. it isolates a working sensor in 0 missions ("cannot identify" isn't an isolation)
  4. for each lander and controller, over all fault cases, it lands at least as often as the old filter
  5. no case group (lander + controller + case) lands fewer missions than with the old filter
  6. it doesn't run out of fuel in more missions, or use ABORT in more missions, than the old filter
Every mission that the old filter landed and the bank didn't is listed, even if the totals pass.
An isolation is right only if that sensor had an active fault at that time. Truth is used only for scoring.
"""
import json
import os
import sys
import time
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

R, L, T, V, C = "altimeter", "altimeter_laser", "position", "velocimeter", "velocity_camera"


def drift(ch, at, value, axis=None):
    return {"channel": ch, "kind": "drift", "trigger": "time", "at": at, "value": value, "axis": axis}


def drop(ch, at):
    return {"channel": ch, "kind": "dropout", "trigger": "time", "at": at}


CASES = {
    "clean": [],
    "radar+": [drift(R, 20, 0.5)], "radar-": [drift(R, 20, -0.5)],
    "trn_z": [drift(T, 20, 0.8, 2)], "trn_x": [drift(T, 20, 0.8, 0)],
    "vel_z+": [drift(V, 20, 0.15, 2)], "vel_z-": [drift(V, 20, -0.15, 2)], "vel_x": [drift(V, 20, 0.15, 0)],
    "vel20_radar30": [drift(V, 20, 0.15, 2), drift(R, 30, 0.5)],
    "radar20_trn30": [drift(R, 20, 0.5), drift(T, 30, 0.8, 2)],
    "vel20_trnx40": [drift(V, 20, 0.15, 0), drift(T, 40, 0.8, 0)],
    "radar_trn_same": [drift(R, 20, 0.5), drift(T, 20, 0.8, 2)],
    "vel_out": [drop(V, 30)], "trn_out": [drop(T, 30)],
    "vel_noise": [{"channel": V, "kind": "degradation", "trigger": "time", "at": 20, "value": 4.0}],
    # laser cases: landers with a laser only
    "laser+": [drift(L, 20, 0.5)], "laser_out_vel": [drop(L, 20), drift(V, 30, 0.15, 2)],
    "vel_radar_laser_spread": [drift(V, 20, 0.15, 2), drift(R, 40, 0.5), drop(L, 60)],
    # camera cases: landers with the velocity camera only. The old filter can't use that camera.
    "cam_x": [drift(C, 20, 0.1, 0)], "vel_x_cam_out": [drift(V, 20, 0.15, 0), drop(C, 40)],
    # IMU fault: added directly, since the scheduler covers only navigation sensors
    "imu_z": [("imu_accel", 20, 0.01, 2)],
}
LANDERS = {
    "vikram": ("vikram", {"lidar": {"sensor": "lidar"}}, {"velocity_camera": True}),
    "vikram_nolaser": ("vikram", {"lidar": {"sensor": "lidar"}, "sensors": {"laser_altimeter": False}}, {"velocity_camera": True}),
    "insight": ("insight", {}, {}),
    "mars": ("astra_default_mars", {}, {}),
}


def run(job):
    lander, case, seed, controller, arm = job
    row = {"lander": lander, "case": case, "seed": seed, "controller": controller, "arm": arm}
    t0 = time.time()
    try:
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        pid, over, bank_sensors = LANDERS[lander]
        over = P.deep_merge({"seed": seed, "controller": controller}, over)
        # both arms carry the same sensors; the old filter simply ignores the velocity camera
        over = P.deep_merge(over, {"navigation": arm, "sensors": bank_sensors})
        faults = CASES[case]
        over["fault_schedule"] = [f for f in faults if isinstance(f, dict)]
        _, d = P.build_config_dict(pid, over)
        P.check_config("touchdown", d)
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        imu = [f for f in faults if not isinstance(f, dict)]
        wrong, isolated, unclear = [], [], 0
        seen = 0
        while m.result is None:
            for f in imu[:]:
                if m.t >= f[1]:
                    m.sensors.set_drift(f[0], f[2], m.t, f[3])
                    imu.remove(f)
            m.step()
            while seen < len(m.events):
                e = m.events[seen]
                seen += 1
                if e["kind"] != "sensor_health":
                    continue
                if e.get("status") == "ISOLATED":
                    ch = e["channel"]
                    active = ch in m.sensors.drift or any(f.channel == ch and f.state == "active" for f in m.faults.entries)
                    isolated.append([ch, round(m.t, 1)])
                    if not active:
                        wrong.append([ch, round(m.t, 1)])
                elif e.get("status") == "CANNOT_IDENTIFY":
                    unclear += 1
        r, td = m.result, m.result.get("touchdown") or {}
        row.update(outcome=r["outcome"], landed=r["success"], aborted=bool(td.get("aborted")), isolated=isolated, wrong=wrong,
                   unclear=unclear, fuel=round(r["fuel_remaining_kg"], 1), out_of_fuel=r["fuel_remaining_kg"] <= 0.05,
                   diversions=r["diversions"], time=r["mission_time_s"], vz=td.get("vertical_speed"), vh=td.get("horizontal_speed"),
                   tilt=td.get("tilt_deg"), failed=[k for k, v in (td.get("checks") or {}).items() if not v],
                   nav_err=round(r["final_position_estimation_error_m"], 2), max_err=round(r["max_position_estimation_error_m"], 1),
                   no_safe=sorted(m._no_safe), faults={k: {x: v.get(x) for x in ("t0", "isolated")} for k, v in r["sensor_faults"].items()})
    except Exception as e:  # noqa: BLE001
        import traceback
        row["error"] = repr(e) + " | " + traceback.format_exc()[-500:]
    row["wall"] = round(time.time() - t0, 1)
    return row


def main():
    out, a, b = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    assert 1101 <= a <= b <= 1130
    controllers = (sys.argv[4] if len(sys.argv) > 4 else "pid").split(",")
    arms = (sys.argv[5] if len(sys.argv) > 5 else "ekf,bank").split(",")
    only = sys.argv[6].split(",") if len(sys.argv) > 6 else list(CASES)
    workers = int(os.environ.get("WORKERS", "10"))
    jobs = []
    for lander in LANDERS:
        laser, cam = lander == "vikram", lander.startswith("vikram")
        for case in only:
            if ("laser" in case and not laser) or ("cam" in case and not cam):
                continue
            if lander == "insight" and case in ("vel20_trnx40",):
                pass
            for seed in range(a, b + 1):
                for c in controllers:
                    for arm in arms:
                        jobs.append((lander, case, seed, c, arm))
    print(f"{len(jobs)} missions", flush=True)
    rows = []
    with get_context("spawn").Pool(workers) as pool:
        for i, r in enumerate(pool.imap_unordered(run, jobs), 1):
            rows.append(r)
            if i % 100 == 0:
                print(i, "done", flush=True)
                json.dump(rows, open(out, "w"))
    json.dump(rows, open(out, "w"))
    report(rows, len(jobs))


def report(rows, planned):
    print(f"results {len(rows)}/{planned}, errors {sum('error' in r for r in rows)}")
    for r in [r for r in rows if "error" in r][:5]:
        print("ERROR", r["lander"], r["case"], r["seed"], r["arm"], r["error"])
    good = [r for r in rows if "error" not in r]
    keys = sorted({(r["lander"], r["controller"], r["case"]) for r in good})
    print(f"{'lander/controller/case':44s} | ekf land wrong abort fuel0 | bank land wrong abort fuel0 unclear")
    for k in keys:
        cells = []
        for arm in ("ekf", "bank"):
            g = [r for r in good if (r["lander"], r["controller"], r["case"]) == k and r["arm"] == arm]
            cells.append(f"{sum(r['landed'] for r in g)}/{len(g)} w{sum(bool(r['wrong']) for r in g)} "
                         f"a{sum(r['aborted'] for r in g)} f{sum(r['out_of_fuel'] for r in g)}"
                         + (f" u{sum(bool(r['unclear']) for r in g)}" if arm == "bank" else ""))
        print(f"{'/'.join(k):44s} | {cells[0]:20s} | {cells[1]}")
    for arm in ("ekf", "bank"):
        g = [r for r in good if r["arm"] == arm]
        print(arm, "landed", sum(r["landed"] for r in g), "of", len(g), "| wrong", sum(bool(r["wrong"]) for r in g),
              "| abort", sum(r["aborted"] for r in g), "| out of fuel", sum(r["out_of_fuel"] for r in g),
              "| slowest wall s", max((r["wall"] for r in g), default=0))
    old = {(r["lander"], r["controller"], r["case"], r["seed"]): r for r in good if r["arm"] == "ekf"}
    print("--- every bank mission that didn't land, or isolated a working sensor (* = the old filter landed it)")
    for r in good:
        if r["arm"] == "bank" and (not r["landed"] or r["wrong"]):
            o = old.get((r["lander"], r["controller"], r["case"], r["seed"]))
            print("*" if o and o["landed"] and not r["landed"] else " ", r["lander"], r["controller"], r["case"], r["seed"],
                  r["outcome"], r["failed"], "vz", r["vz"] and round(r["vz"], 2), "vh", r["vh"] and round(r["vh"], 2),
                  "tilt", r["tilt"] and round(r["tilt"], 1), "fuel", r["fuel"], "err", r["nav_err"], "div", r["diversions"],
                  "abort" if r["aborted"] else "", "iso", r["isolated"], "WRONG" if r["wrong"] else "", r["wrong"] or "")


if __name__ == "__main__":
    main()
