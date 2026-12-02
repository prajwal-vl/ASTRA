"""Record raw onboard readings (and truth, for scoring only) from fault-free flights. Faults are added later, in replay.

Development data only: seeds 1001-1012. Usage: record.py OUT
"""
import os
import pathlib
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

import numpy as np

JOBS = [("vikram", s, {"lidar": {"sensor": "lidar"}}) for s in range(1001, 1013)]
JOBS += [("insight", s, {}) for s in range(1001, 1005)] + [("astra_default_mars", s, {}) for s in range(1001, 1005)]


def record(job):
    pid, seed, over, out = job
    try:
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        _, d = P.build_config_dict(pid, {"seed": seed, "controller": "pid", **over})
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        x0 = m.ekf.x.copy()
        steps, meas = [], []
        sample = m.sensors.sample
        accel, gyro = np.zeros(3), np.zeros(3)

        def log(t, lander, agl):
            nonlocal accel, gyro
            got = sample(t, lander, agl)
            for z in got:
                if not z.valid:
                    continue
                if z.channel == "imu_accel":
                    accel = z.value.copy()
                elif z.channel == "imu_gyro":
                    gyro = z.value.copy()
                else:
                    code = {"altimeter": 0, "altimeter_laser": 1, "position": 2, "velocimeter": 3, "attitude": 4}.get(z.channel)
                    if code is not None:
                        v = np.zeros(3)
                        v[:len(z.value)] = z.value
                        meas.append([round(t / 0.01), code, *v])
            return got
        m.sensors.sample = log
        predict = m.ekf.predict

        def log_step(a, w, dt):
            L = m.lander
            steps.append([*accel, *gyro, *m.ekf.x[6:9], *L.pos, *L.vel, *L.euler()])
            predict(a, w, dt)
        m.ekf.predict = log_step
        m.run()
        np.savez_compressed(pathlib.Path(out) / f"{pid}_{seed}.npz", steps=np.array(steps), meas=np.array(meas), x0=x0,
                            g=m.g, leg=m.cfg.lander.leg_height, dem=m.dem.h, dem_res=m.dem.res, dem_origin=m.dem.origin,
                            has_laser=m.cfg.sensors.laser_altimeter, outcome=m.result["outcome"])
        return f"{pid} {seed}: {m.result['outcome']} {len(steps) / 100:.0f} s, fuel {m.result['fuel_remaining_kg']:.1f} kg"
    except Exception as e:  # noqa: BLE001
        return f"{pid} {seed}: ERROR {e!r}"


if __name__ == "__main__":
    with get_context("spawn").Pool(9) as pool:
        for line in pool.imap_unordered(record, [(*j, sys.argv[1]) for j in JOBS]):
            print(line, flush=True)
