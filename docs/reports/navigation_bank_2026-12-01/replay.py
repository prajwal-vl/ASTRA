"""Replay recorded flights through the navigation bank, with faults added to the readings. Truth is used only for scoring.

Usage: replay.py calib | faults [quick]
"""
import glob
import json
import os
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

import numpy as np

NAME = {0: "altimeter", 1: "altimeter_laser", 2: "position", 3: "velocimeter", 5: "velocity_camera"}
CODE = {v: k for k, v in NAME.items()}
SHORT = {"radar": "altimeter", "laser": "altimeter_laser", "trn": "position", "velo": "velocimeter", "cam": "velocity_camera"}
RATE = {"radar": 1.0, "laser": 1.0, "trn": 0.6, "velo": 0.05, "cam": 0.05}
IMU = {"imu": 0.02}


class Dem:
    def __init__(self, z):
        self.h, self.res, self.origin = z["dem"], float(z["dem_res"]), float(z["dem_origin"])


def replay(job):
    """faults: [(sensor, kind, start, value, axis)]"""
    path, faults, laser, cam = job if len(job) == 4 else (*job, True)
    from autonomy.estimation.navigation_bank import NavigationBank
    z = np.load(path)
    steps, meas, leg = z["steps"], z["meas"], float(z["leg"])
    laser = laser and bool(z["has_laser"])
    cam = cam and "vikram" in path and cam != "none"
    sensors = ("altimeter", "position", "velocimeter") + (("altimeter_laser",) if laser else ()) + (("velocity_camera",) if cam else ())
    x0 = z["x0"]
    bank = NavigationBank(x0[:6], (30.0, 2.0, 0.05), x0[6:9], float(z["g"]), Dem(z), sensors)
    by = {}
    for k, c, *v in meas:
        by.setdefault(int(k), []).append((int(c), np.array(v)))
    pos, vel = steps[:, 9:12], steps[:, 12:15]
    if cam:                                       # made from truth and noise, as the simulated sensor does (5 Hz, below 1200 m)
        cr = np.random.default_rng(len(steps) + 7)
        for k in range(0, len(steps), 20):
            if pos[k, 2] < 1200 and cr.random() > 0.02:
                by.setdefault(k, []).append((5, np.r_[vel[k, :2] + cr.normal(0, 0.1 + 0.0003 * max(pos[k, 2], 0), 2), 0.0]))
    fault = {CODE[s]: (kind, st, val, ax) for s, kind, st, val, ax in faults if s in CODE}
    rng = np.random.default_rng(99)
    clean_max, nis, err, hist = 0.0, [], [], {}
    n = len(steps)
    imu = next((f for f in faults if f[0] == "imu_accel"), None)
    for k in range(n):
        t = k * 0.01
        for c, v in by.get(k, ()):
            if c == 4:
                bank.update_attitude(v)
                continue
            if c not in NAME or NAME[c] not in sensors:
                continue
            if c in fault and t >= fault[c][1]:
                kind, st, val, ax = fault[c]
                if kind == "dropout":
                    continue
                v = v.copy()
                if kind == "drift":
                    v[(0 if c < 2 or c == 5 else 2) if ax is None else ax] += val * (t - st)
                elif kind == "noise":
                    base = {0: [0.6], 1: [0.3], 2: [4, 4, 6], 3: [0.12] * 3, 5: [0.1] * 2}[c]
                    v[:len(base)] += rng.normal(0, 1, len(base)) * np.array(base) * np.sqrt(val ** 2 - 1)
            s = NAME[c]
            if c < 2:
                bank.update(s, [v[0] + leg])
            else:
                bank.update(s, v[:2] if c == 5 else v, 0.1 if c == 2 else 0.0)
        acc = steps[k, 0:3].copy()
        if imu and t >= imu[2]:
            acc[2 if imu[4] is None else imu[4]] += imu[3] * (t - imu[2])
        bank.predict(acc, steps[k, 3:6], 0.01)
        bank.step()
        if bank.aligned and k % 50 == 0 and k + 1 < n:
            m = bank.main
            e = bank.x[m, :6] - np.r_[pos[k + 1], vel[k + 1]]
            sd = np.sqrt(np.diag(bank.P[m])[:6])
            err.append(np.r_[t, e, sd])
            hist[round(t, 1)] = float(bank.stat[bank.trusted_slot])
            clean_max = max(clean_max, float(bank.stat.max()))
    err = np.array(err)
    ev = [e for e in bank.events if e["status"] in ("ISOLATED", "IMU_FAULT")]
    start = {s: st for s, kind, st, *_ in faults}
    drift = {s: st for s, kind, st, *_ in faults if kind == "drift"}
    iso = {e["sensor"]: round(e["t"], 1) for e in ev}
    return {"file": os.path.basename(path)[:-4], "faults": [[s, k, st] for s, k, st, *_ in faults], "laser": laser, "isolated": iso,
            "wrong": sorted(s for s, t in iso.items() if s not in start or t < start[s]),
            "missed": sorted(s for s in drift if s not in iso),
            "delay": {s: round(iso[s] - drift[s], 1) for s in drift if s in iso},
            "unclear": sum(e["status"] == "CANNOT_IDENTIFY" for e in bank.events),
            "max_main": max(hist.values()), "max_any": clean_max,
            "pos_err_max": float(np.abs(err[:, 1:4]).max()), "z_err_max": float(np.abs(err[:, 3]).max()),
            "vel_err_max": float(np.abs(err[:, 4:7]).max()), "end_h": float(np.hypot(*err[-1, 1:3])),
            "end_z": float(abs(err[-1, 3])), "end_vh": float(np.hypot(*err[-1, 4:6])), "end_vz": float(abs(err[-1, 6])),
            "norm2": [float(np.mean((err[:, 1 + i] / err[:, 7 + i]) ** 2)) for i in range(6)],
            "events": [(round(e["t"], 1), e.get("sensor"), round(e.get("statistic", 0), 1), round(e.get("after", 0), 1),
                        round(e["next_best"], 1) if e.get("next_best") else None) for e in ev]}


def D(s, st, scale=1.0, axis=None):
    return (SHORT[s], "drift", st, RATE[s] * scale, axis)


def main():
    mode = sys.argv[1]
    files = sorted(glob.glob("/nav/data/*.npz"))
    vik = [f for f in files if "vikram" in f]
    with get_context("spawn").Pool(10) as pool:
        if mode == "calib":
            rows = pool.map(replay, [(f, [], True) for f in files] + [(f, [], False) for f in vik])
            for r in rows:
                print(f"{r['file']:24s} laser={int(r['laser'])} isolated={r['isolated']} max stat main={r['max_main']:.1f} any={r['max_any']:.1f} "
                      f"pos err {r['pos_err_max']:.2f} vel err {r['vel_err_max']:.3f} | end h={r['end_h']:.2f} vh={r['end_vh']:.3f} vz={r['end_vz']:.3f} "
                      f"| mean (err/sigma)^2 {np.round(r['norm2'], 1)}")
            return
        quick = len(sys.argv) > 2
        use = vik[:4] if quick else vik
        groups = {}
        for s in SHORT:
            for sg in (1.0, -1.0):
                groups[f"{s} {'+' if sg > 0 else '-'}"] = ([D(s, 20.0, sg)], True)
        for ax in (0, 1):
            groups[f"velo axis {ax}"] = ([D("velo", 20.0, 1.0, ax)], True)
            groups[f"trn axis {ax}"] = ([D("trn", 20.0, 1.0, ax)], True)
        for s in ("radar", "laser", "trn"):
            for gap in (0, 5, 10, 25, 60):
                groups[f"velo20+{s}{20 + gap}"] = ([D("velo", 20.0), D(s, 20.0 + gap)], True)
        groups["radar20+laser40"] = ([D("radar", 20.0), D("laser", 40.0)], True)
        groups["radar20+trn40"] = ([D("radar", 20.0), D("trn", 40.0)], True)
        for s in ("radar", "trn", "velo"):
            groups[f"no laser: {s}"] = ([D(s, 20.0)], False)
        for s in ("radar", "trn"):
            for gap in (10, 25, 60):
                groups[f"no laser: velo20+{s}{20 + gap}"] = ([D("velo", 20.0), D(s, 20.0 + gap)], False)
        groups["velo20+laser off45+radar80"] = ([D("velo", 20.0), (SHORT["laser"], "dropout", 45.0, 0, None), D("radar", 80.0)], True)
        groups["velo20+laser off45+trn80"] = ([D("velo", 20.0), (SHORT["laser"], "dropout", 45.0, 0, None), D("trn", 80.0)], True)
        groups["cam axis 0"] = ([D("cam", 20.0)], True)
        groups["cam20+velo45"] = ([D("cam", 20.0), D("velo", 45.0)], True)
        groups["cam20+trn45"] = ([D("cam", 20.0), D("trn", 45.0)], True)
        for s, sc in (("velo", 0.5), ("velo", 0.25), ("radar", 0.5), ("radar", 0.2), ("trn", 0.5)):
            groups[f"slow {s} x{sc}"] = ([D(s, 20.0, sc)], True)
        for s in SHORT:
            groups[f"noise x4 {s}"] = ([(SHORT[s], "noise", 20.0, 4.0, None)], True)
        for s in ("radar", "laser", "trn", "velo", "cam"):
            groups[f"off {s}"] = ([(SHORT[s], "dropout", 45.0, 0, None)], True)
        groups["off trn45+velo60"] = ([(SHORT["trn"], "dropout", 45.0, 0, None), D("velo", 60.0)], True)
        groups["velo20+trn45+cam80"] = ([D("velo", 20.0), D("trn", 45.0), D("cam", 80.0)], True)
        groups["late start velo120+radar140"] = ([D("velo", 120.0), D("radar", 140.0)], True)
        for v in (0.02, 0.005):
            for ax in (2, 0):
                groups[f"imu drift {v} axis {ax}"] = ([("imu_accel", "drift", 20.0, v, ax)], True)
        groups["no laser: imu drift"] = ([("imu_accel", "drift", 20.0, 0.02, 2)], False)
        groups["velo20+radar50+trn90"] = ([D("velo", 20.0), D("radar", 50.0), D("trn", 90.0)], True)
        jobs = [(f, fl, l) for fl, l in groups.values() for f in use]
        rows = pool.map(replay, jobs, chunksize=1)
        others = [f for f in files if "vikram" not in f]
        extra = {}
        for label, fs, cm in (("no camera Vikram", use, False), ("InSight + Mars lander", others, False)):
            las = "Vikram" in label
            # InSight lands after about 74 s, so its second fault starts early
            for name, fl in {"clean": [], "radar": [D("radar", 20.0)], "velo": [D("velo", 20.0)], "trn": [D("trn", 20.0)],
                             "imu": [("imu_accel", "drift", 20.0, 0.02, 2)], "velo20+radar30": [D("velo", 20.0), D("radar", 30.0)],
                             "velo20+trn35": [D("velo", 20.0), D("trn", 35.0)], "radar20+trn30": [D("radar", 20.0), D("trn", 30.0)]}.items():
                extra[f"{label}: {name}"[:40]] = (fl, las, fs, cm)
        more = pool.map(replay, [(f, fl, l, cm) for fl, l, fs, cm in extra.values() for f in fs], chunksize=1)
    json.dump(rows + more, open("/nav/out.json", "w"))
    print(f"{'case':30s} n | wrong | missed | mean delay (max) for each sensor | worst |z err| |vel err| | end: h, vh, vz (worst)")
    i = 0
    tw = tm = 0
    for name, (fl, l) in groups.items():
        g = rows[i:i + len(use)]
        i += len(use)
        dl = {}
        for r in g:
            for s, v in r["delay"].items():
                dl.setdefault(s, []).append(v)
        w, m, u = sum(bool(r["wrong"]) for r in g), sum(bool(r["missed"]) for r in g), sum(bool(r["unclear"]) for r in g)
        tw += w
        tm += m
        print(f"{name:30s} {len(g)} | {w} | {m} (unclear {u}) | " + ", ".join(f"{s[:9]} {np.mean(v):.1f} ({max(v):.1f})" for s, v in dl.items())
              + f" | {max(r['z_err_max'] for r in g):.1f} {max(r['vel_err_max'] for r in g):.2f} | {max(r['end_h'] for r in g):.1f} "
              f"{max(r['end_vh'] for r in g):.2f} {max(r['end_vz'] for r in g):.2f}")
    j = 0
    for name, (fl, l, fs, cm) in extra.items():
        g = more[j:j + len(fs)]
        j += len(fs)
        w, m, u = (sum(bool(r[k]) for r in g) for k in ("wrong", "missed", "unclear"))
        tw += w; tm += m
        rows = rows + g
        print(f"{name:40s} {len(g)} | {w} | {m} (unclear {u}) | " + ", ".join(f"{s[:9]} {v}" for r in g[:3] for s, v in r["delay"].items())
              + f" | {max(r['z_err_max'] for r in g):.1f} {max(r['vel_err_max'] for r in g):.2f} | {max(r['end_h'] for r in g):.1f} "
              f"{max(r['end_vh'] for r in g):.2f} {max(r['end_vz'] for r in g):.2f}")
    print(f"TOTAL replays {len(rows)}: with a wrong isolation {tw}, with a missed fault {tm}")


if __name__ == "__main__":
    main()
