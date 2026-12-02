"""Offline test of a third height estimate from motion sensors. It never affects a landing or changes ASTRA.

Idea: start from a saved height and speed, then keep updating the height from vertical speed. This gives a third height
to compare when only radar and TRN are left. It uses its own small filter, not ASTRA's EKF height or speed.

  state: height, vertical speed and IMU error
  V    the velocimeter is trusted: the IMU and velocimeter carry the height forward from the start point. An IMU-only
       estimate from the same start point must agree, or there is no decision.
  I    the velocimeter is in doubt: go back 30 s, recalculate without it (IMU, radar and TRN), then use only the IMU
       from the start point.
  When radar and TRN split, the start point is 10 s before the split began. Neither is used after that.

Deciding uses limits ASTRA already has: evidence 6.9, agreement 2.5 sigma, smallest gap 3 m, map error 1.5 m and the
CUSUM limits. It must get the same answer 3 times in a row. Otherwise the result is "can't identify".

PASS RULES, written before any missions were recorded. All use Vikram, PID, LiDAR, no laser and development seeds 401-405.
  1. 0 wrong decisions in all 50 missions. Blaming a sensor before its own fault starts is wrong too.
  2. Accuracy: for V (no faults) and I (no faults, and velocimeter drift), at least 95% of height errors are within
     2.5 sigma, for estimates carried forward 15, 30, 45 and 60 s.
  3. V is useful: velocimeter working, radar or TRN drifts at 45 s: correct in at least 8/10, each within 40 s.
  4. I is useful: velocimeter drifts at 20 s, radar at 45 s or 80 s (the failed Phase 1 case): correct in at least 7/10,
     each within 45 s of the radar fault.
  V passes if rules 1, 2 (V) and 3 pass. I passes if rules 1, 2 (I) and 4 pass.
  Velocimeter + TRN, and the overlapping faults at 30 s, have no minimum number of correct decisions, but rule 1 applies.
  Truth is used only to score results. Seeds 501-510 aren't used. No tuning after the results.

Modes: selftest | freeze | record OUT | analyse OUT
"""
import hashlib
import json
import math
import os
import pathlib
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "phase1_2026-12-01"))
DT = 0.01
QA, QB = 0.01, 0.001                 # IMU noise (3x its 0.003 spec, m/s^2/sqrt(Hz)) and bias walk (2x its spec)
MAP, VEL, TRN, TRN_DELAY = 1.5, 0.12, 6.0, 0.1
K, H, EVIDENCE, AGREE, GAP = 0.5, 14.0, 6.9, 2.5, 3.0
BACK_VELO, BACK_SPLIT, MIN_START, LOOK, WINDOW, REPEAT = 30.0, 10.0, 5.0, 60.0, 3.0, 3
SEEDS = (401, 402, 403, 404, 405)


def F(ch, at, v):
    return {"channel": ch, "kind": "drift", "trigger": "time", "at": at, "value": v}


def R(at):
    return F("altimeter", at, 1.0)


def T(at):
    return F("position", at, 0.6)


VD = F("velocimeter", 20.0, 0.05)
CASES = {"clean": [], "velo": [VD], "radar45": [R(45.0)], "trn45": [T(45.0)],
         "velo+radar45": [VD, R(45.0)], "velo+radar80": [VD, R(80.0)], "velo+trn45": [VD, T(45.0)],
         "velo+trn80": [VD, T(80.0)], "velo+radar30": [VD, R(30.0)], "velo+trn30": [VD, T(30.0)]}


# ------------------------------------------------------------------ record (onboard readings, plus truth for scoring only)
def record(job):
    case, seed, out = job
    try:
        from simulation import presets as P
        from simulation.common.math3d import euler_to_rotmat
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        _, d = P.build_config_dict("vikram", {
            "seed": seed, "controller": "pid", "lidar": {"sensor": "lidar"}, "sensors": {"laser_altimeter": False},
            "fault_schedule": [dict(f) for f in CASES[case]], "health_rules": {"robust": True, "ekf_tiebreak": True}})
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        start = [float(m.ekf.x[2]), float(m.ekf.x[5])]
        imu, meas, cross = [], [], []
        predict, nav, check, leg = m.ekf.predict, m._nav_update, m.health.cross_check, m.cfg.lander.leg_height

        def log_imu(a, w, dt):
            imu.append([float((euler_to_rotmat(m.ekf.x[6:9]) @ a)[2]) - m.g, m.lander.pos[2], m.lander.vel[2]])
            predict(a, w, dt)

        def log_nav(z):
            k = round(m.t / DT)
            if z.channel == "altimeter":
                h = float(z.value[0])
                meas.append([k, 0, h + leg + m.dem.height(m.ekf.x[0], m.ekf.x[1]), 1.0 + 0.002 * (h + leg)])
            elif z.channel == "position":
                meas.append([k, 1, float(z.value[2]), TRN])
            elif z.channel == "velocimeter":
                meas.append([k, 2, float(z.value[2]), VEL])
            nav(z)

        def log_cross(t, a, sa, b, sb):
            cross.append([round(t / DT), (a - b) / math.hypot(sa, sb)])
            check(t, a, sa, b, sb)
        m.ekf.predict, m._nav_update, m.health.cross_check = log_imu, log_nav, log_cross
        m.run()
        doubt = [e["t"] for e in m.health.events if e["channel"] == "velocimeter" and e["status"] in ("SUSPECT", "ISOLATED")]
        info = {"case": case, "seed": seed, "start": start, "velo_doubt": min(doubt) if doubt else None,
                "outcome": m.result["outcome"],
                "flight_isolated": {c: f["isolated"] for c, f in m.health.first.items() if "isolated" in f}}
        np.savez_compressed(pathlib.Path(out) / f"{case}_{seed}.npz", imu=np.array(imu), meas=np.array(meas),
                            cross=np.array(cross).reshape(-1, 2), info=json.dumps(info))
        return {**info, "steps": len(imu), "error": None}
    except Exception as e:  # noqa: BLE001 - report it, don't hide it
        return {"case": case, "seed": seed, "error": repr(e)[:300]}


# ------------------------------------------------------------------ the separate height filter
class Data:
    def __init__(self, imu, meas, cross, info):
        self.az, self.z, self.vz = imu[:, 0], imu[:, 1], imu[:, 2]
        self.n, self.info, self.cross = len(imu), info, cross
        self.at: dict[int, list] = {}
        last_radar = -1000
        self.radar, self.trn = [], []
        for k, kind, v, s in meas:
            k, kind = int(k), int(kind)
            if kind == 0:
                self.radar.append((k, v))
                if k - last_radar < 100:             # the map error is shared by nearby readings, so use one per second
                    continue
                last_radar, s = k, math.hypot(s, MAP)
            elif kind == 1:
                self.trn.append((k, v))
            self.at.setdefault(k, []).append((kind, v, s))
        self.radar, self.trn = np.array(self.radar), np.array(self.trn)


FM = np.array([[1.0, DT, -0.5 * DT * DT], [0.0, 1.0, -DT], [0.0, 0.0, 1.0]])
QM = np.diag([0.0, QA * QA * DT, QB * QB * DT])
ROWS = {0: np.array([1.0, 0, 0]), 1: np.array([1.0, -TRN_DELAY, 0]), 2: np.array([0, 1.0, 0])}


def first_state(d):
    return np.array([*d.info["start"], 0.0]), np.diag([30.0, 2.0, 0.05]) ** 2


def run(d, k0, state, k1, use, new=False):
    """Filter from step k0 to k1 with the sensors in `use`. Returns {step: (x, P)} every 0.1 s, plus k0."""
    x, P = state[0].copy(), state[1].copy()
    out = {}
    k1 = min(k1, d.n - 1)
    for k in range(k0, k1 + 1):
        if k > k0 or new:                            # a saved state already includes the readings at k0
            for kind, v, s in d.at.get(k, ()):
                if kind in use:
                    h = ROWS[kind]
                    Ph = P @ h
                    g = Ph / (h @ Ph + s * s)
                    x = x + g * (v - h @ x)
                    P = P - np.outer(g, Ph)
                    P = 0.5 * (P + P.T)
        if k % 10 == 0 or k == k0:
            out[k] = (x, P)
        if k < k1:
            x = FM @ x
            x[0] += 0.5 * d.az[k] * DT * DT
            x[1] += d.az[k] * DT
            P = FM @ P @ FM.T + QM
    return out


def grid(t):
    return int(round(t / 0.1)) * 10


class Tracks:
    """Filter runs that are reused for one mission."""

    def __init__(self, d):
        self.d = d
        self.with_velo = run(d, 0, first_state(d), d.n - 1, {0, 1, 2}, new=True)
        self._without = None

    def without_velo(self):
        if self._without is None:
            kr = grid(self.d.info["velo_doubt"] - BACK_VELO)
            if kr >= grid(MIN_START):
                self._without = {k: v for k, v in self.with_velo.items() if k <= kr}
                self._without.update(run(self.d, kr, self.with_velo[kr], self.d.n - 1, {0, 1}))
            else:
                self._without = run(self.d, 0, first_state(self.d), self.d.n - 1, {0, 1}, new=True)
        return self._without


def z_at(est, k):
    g = int(k // 10) * 10
    x = est[g][0]
    return x[0] + x[1] * (k - g) * DT


def decide(d):
    g_pos = g_neg = 0.0
    k_zero, k_cross = None, None
    for k, r in d.cross:
        g_pos, g_neg = max(0.0, g_pos + r - K), max(0.0, g_neg - r - K)
        if max(g_pos, g_neg) == 0.0:
            k_zero = int(k)
        if max(g_pos, g_neg) > H:
            k_cross = int(k)
            break
    out = {"split_detected": None if k_cross is None else round(k_cross * DT, 1), "blamed": None, "t": None, "mode": None}
    if k_cross is None:
        return out
    k_start = grid((k_zero if k_zero is not None else int(d.cross[0][0])) * DT - BACK_SPLIT)
    out["start_point"] = round(k_start * DT, 1)
    if k_start < grid(MIN_START):
        out["why_not"] = "no early enough start point"
        return out
    tracks, doubt, end = Tracks(d), d.info["velo_doubt"], k_cross + int(LOOK / DT)
    cache, last, count, blocked = {}, None, 0, 0
    best = 0.0
    for k in d.trn[:, 0].astype(int):
        if k < k_cross or k > end or k >= d.n:
            continue
        mode = "I" if doubt is not None and doubt <= k * DT else "V"
        if mode not in cache:
            base = tracks.without_velo() if mode == "I" else tracks.with_velo
            s0 = base[k_start]
            cache[mode] = (run(d, k_start, s0, end, set()), run(d, k_start, s0, end, {2}) if mode == "V" else None)
        imu_only, with_v = cache[mode]
        est = with_v if mode == "V" else imu_only
        g = k // 10 * 10
        blame = None
        w = int(WINDOW / DT)
        ra, tr = (a[(a[:, 0] > k - w) & (a[:, 0] <= k)] for a in (d.radar, d.trn))
        if k - w >= k_start and len(ra) >= 20 and len(tr) >= 5:
            dr = float(np.mean([v - z_at(est, q) for q, v in ra]))
            dt_ = float(np.mean([v - z_at(est, q - TRN_DELAY / DT) for q, v in tr]))
            # the estimate's error is shared by both comparisons; the map error and TRN noise aren't
            s2 = est[g][1][0, 0] + 2 * MAP ** 2 + TRN ** 2 / len(tr)
            llr = (dr ** 2 - dt_ ** 2) / (2 * s2)     # > 0: radar is wrong; < 0: TRN is wrong
            best = max(best, abs(llr))
            if abs(dr - dt_) >= GAP and abs(llr) >= EVIDENCE and min(abs(dr), abs(dt_)) <= AGREE * math.sqrt(s2):
                blame = "altimeter" if llr > 0 else "position"
                if mode == "V":
                    gap = abs(with_v[g][0][0] - imu_only[g][0][0])
                    if gap > AGREE * math.sqrt(with_v[g][1][0, 0] + imu_only[g][1][0, 0]):
                        blame, blocked = None, blocked + 1
        count = count + 1 if blame and (blame, mode) == last else (1 if blame else 0)
        last = (blame, mode)
        if count >= REPEAT:
            out.update(blamed=blame, t=round(k * DT, 1), mode=mode, radar_off=round(dr, 1), trn_off=round(dt_, 1),
                       sigma=round(math.sqrt(s2), 1), llr=round(llr, 1), error_truth=round(float(est[g][0][0] - d.z[g]), 1),
                       blocked=blocked)
            return out
    out.update(why_not="evidence never clear enough", best_llr=round(best, 1), blocked=blocked)
    return out


def coast_errors(d):
    """[(mode, seconds, error, sigma)] from many start points. Truth is used only here, for scoring."""
    tr, rows, case = Tracks(d), [], d.info["case"]
    if case == "clean":
        sets = [("V", tr.with_velo, 10.0, {2}), ("I", tr.with_velo, 10.0, set())]
    else:
        if d.info["velo_doubt"] is None:
            return rows
        sets = [("I", tr.without_velo(), max(d.info["velo_doubt"] - BACK_VELO, MIN_START), set())]
    for mode, base, t0, use in sets:
        for t in np.arange(t0, (d.n - 1) * DT - 15.0, 10.0):
            k0 = grid(t)
            if k0 not in base:
                continue
            est = run(d, k0, base[k0], k0 + 6000, use)
            for s in (15, 30, 45, 60):
                k = k0 + s * 100
                if k in est:
                    rows.append((mode, case, s, float(est[k][0][0] - d.z[k]), math.sqrt(est[k][1][0, 0] + MAP ** 2)))
    return rows


# ------------------------------------------------------------------ check the maths on made-up data, before any missions
def fake(radar=0.0, trn=0.0, velo=0.0, at=45.0, seed=1, seconds=150):
    rng = np.random.default_rng(seed)
    n = int(seconds / DT)
    t = np.arange(n) * DT
    acc = 0.15 * np.sin(t / 9.0) + 0.1
    vz = -10.0 + np.cumsum(acc) * DT
    z = 1500.0 + np.cumsum(vz) * DT
    imu = np.c_[acc + 0.01 + rng.normal(0, 0.03, n), z, vz]
    meas, cross, last = [], [], None
    for k in range(n):
        tt = t[k]
        if k % 5 == 0:
            last = z[k] + radar * max(tt - at, 0) + rng.normal(0, 0.6)
            meas.append([k, 0, last, 2.0])
        if k % 10 == 0:
            meas.append([k, 2, vz[k] + velo * max(tt - 20.0, 0) + rng.normal(0, VEL), VEL])
        if k % 50 == 10 and k >= 10:
            v = z[k - 10] + trn * max(tt - at, 0) + rng.normal(0, 6)
            meas.append([k, 1, v, TRN])
            if tt > 15:
                cross.append([k, (last - (v + 0.1 * vz[k])) / math.hypot(2.0, 6.0)])
    info = {"case": "clean" if not velo else "velo", "start": [z[0] + 10, vz[0] + 1], "velo_doubt": 40.0 if velo else None}
    return Data(imu, np.array(meas), np.array(cross), info)


def selftest():
    for seed in (1, 2, 3):
        assert decide(fake(seed=seed))["blamed"] is None
        for sign in (1.0, -1.0):
            r = decide(fake(radar=sign, seed=seed))
            assert r["blamed"] == "altimeter" and r["mode"] == "V", r
            r = decide(fake(trn=sign, seed=seed))
            assert r["blamed"] == "position", r
        assert decide(fake(radar=1.0, velo=0.05, at=80.0, seed=seed))["blamed"] in (None, "altimeter")
        assert decide(fake(trn=1.0, velo=0.05, at=80.0, seed=seed))["blamed"] in (None, "position")
    rows = coast_errors(fake())
    v60 = [abs(e) for m, _, s, e, _ in rows if m == "V" and s == 60]
    assert rows and max(v60) < 6.0, v60
    # the filter's own maths: with no readings, height sigma must grow as expected from speed and IMU-error sigma
    d = fake()
    P0 = np.diag([1.0, 0.1, 0.004]) ** 2
    P = run(d, 0, (np.zeros(3), P0), 3000, set())[3000][1]
    want = 1.0 + (0.1 * 30) ** 2 + (0.5 * 0.004 * 900) ** 2 + QA ** 2 * 30 ** 3 / 3 + QB ** 2 * 30 ** 5 / 20
    assert abs(P[0, 0] - want) / want < 0.02, (P[0, 0], want)
    print("selftest passed (made-up data only)")


# ------------------------------------------------------------------ results
def analyse_one(path):
    f = np.load(path, allow_pickle=False)
    d = Data(f["imu"], f["meas"], f["cross"], json.loads(str(f["info"])))
    coast = coast_errors(d) if d.info["case"] in ("clean", "velo") else []
    return {**d.info, **decide(d)}, coast


def analyse(out):
    paths = [pathlib.Path(out) / f"{c}_{s}.npz" for c in CASES for s in SEEDS]
    missing = [p.name for p in paths if not p.exists()]
    if missing:
        sys.exit(f"STOPPED, recordings missing: {missing}")
    rows, coast = [], []
    with get_context("spawn").Pool(8) as pool:
        for row, c in pool.imap(analyse_one, paths):
            fault = {f["channel"]: f["at"] for f in CASES[row["case"]] if f["channel"] != "velocimeter"}
            b = row["blamed"]
            row["wrong"] = b is not None and (b not in fault or row["t"] < fault[b])
            row["correct"] = b is not None and not row["wrong"]
            row["delay"] = round(row["t"] - fault[b], 1) if row["correct"] else None
            rows.append(row)
            coast += c
            print(json.dumps(row, default=lambda v: v.item()))
    ok = {}

    def need(name, passed, detail):
        ok[name] = bool(passed)
        print(f"{'PASS' if passed else 'FAIL'}  {name}: {detail}")

    def useful(cases, limit):
        g = [r for r in rows if r["case"] in cases]
        return sum(r["correct"] and r["delay"] <= limit for r in g), len(g)

    print("\nRULES")
    bad = [(r["case"], r["seed"], r["blamed"], r["mode"]) for r in rows if r["wrong"]]
    need("1. no wrong decisions", len(rows) == 50 and not bad, f"{len(bad)}/{len(rows)} wrong {bad}")
    for mode, cases in (("V", ("clean",)), ("I", ("clean", "velo"))):
        passed, text = True, []
        for case in cases:
            g = [c for c in coast if c[0] == mode and c[1] == case]
            for s in (15, 30, 45, 60):
                q = [c for c in g if c[2] == s]
                share = float(np.mean([abs(e) <= AGREE * sg for *_, e, sg in q])) if q else 0.0
                passed &= share >= 0.95
                text.append(f"{case} {s}s: {share:.0%} of {len(q)}, median error {np.median([abs(c[3]) for c in q]):.1f} m, "
                            f"95% below {np.percentile([abs(c[3]) for c in q], 95):.1f} m, "
                            f"mean sigma {np.mean([c[4] for c in q]):.1f} m" if q else f"{case} {s}s: no data")
        need(f"2. accuracy of {mode}", passed, "\n        " + "\n        ".join(text))
    n, total = useful(("radar45", "trn45"), 40.0)
    need("3. V is useful", n >= 8 and total == 10, f"{n}/{total} correct within 40 s")
    n, total = useful(("velo+radar45", "velo+radar80"), 45.0)
    need("4. I is useful (failed Phase 1 case)", n >= 7 and total == 10, f"{n}/{total} correct within 45 s")
    print("\nGROUPS")
    for case in CASES:
        g = [r for r in rows if r["case"] == case]
        dl = [r["delay"] for r in g if r["correct"]]
        print(f"{case:13s} n={len(g)} correct={len(dl)} wrong={sum(r['wrong'] for r in g)} "
              f"no_decision={sum(r['blamed'] is None for r in g)} modes={sorted({r['mode'] for r in g if r['mode']})} "
              f"delay={f'{np.mean(dl):.1f} (max {max(dl):.1f})' if dl else '-'} splits_found={sum(r['split_detected'] is not None for r in g)}")
    v = ok["1. no wrong decisions"] and ok["2. accuracy of V"] and ok["3. V is useful"]
    i = ok["1. no wrong decisions"] and ok["2. accuracy of I"] and ok["4. I is useful (failed Phase 1 case)"]
    print(f"\nV (velocimeter working): {'PASS' if v else 'FAIL'}\nI (velocimeter lost): {'PASS' if i else 'FAIL'}")


if __name__ == "__main__":
    import phase1_runs as P1
    mode = sys.argv[1]
    now = {"height_check.py": hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(), "astra": P1.hashes()}
    if mode == "selftest":
        selftest()
        sys.exit()
    if now["astra"] != json.loads((P1.HERE / "frozen.json").read_text(encoding="utf-8-sig")):
        sys.exit("STOPPED: ASTRA's code has changed since Phase 1")
    if mode == "freeze":
        print(json.dumps(now, indent=1))
        sys.exit()
    if now != json.loads((HERE / "frozen.json").read_text(encoding="utf-8-sig")):
        sys.exit("STOPPED: changed since the freeze")
    if mode == "record":
        jobs, errors = [(c, s, sys.argv[2]) for c in CASES for s in SEEDS], 0
        with get_context("spawn").Pool(8) as pool:
            for r in pool.imap_unordered(record, jobs):
                errors += r["error"] is not None
                print(json.dumps(r), flush=True)
        print("DONE", len(jobs), "errors", errors)
        sys.exit(1 if errors else 0)
    analyse(sys.argv[2])
