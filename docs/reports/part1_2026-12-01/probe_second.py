"""In-memory experiments only: which change stops the working radar being isolated? No project file is changed."""
import inspect
import os
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

V = {"channel": "velocimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 0.05}
R_LATE = {"channel": "altimeter", "kind": "drift", "trigger": "time", "at": 45.0, "value": 1.0}
R = {"channel": "altimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 1.0}
T = {"channel": "position", "kind": "drift", "trigger": "time", "at": 20.0, "value": 0.6}

BASE = [("old_code" if "--old" in sys.argv else "current", "velo", s, True, True) for s in (301, 302, 303)]
JOBS = list(BASE)
if "--old" not in sys.argv:
    JOBS += [("current", "velo", s, False, True) for s in (301, 302, 303)]                  # same lander, no laser
    JOBS += [(v, "velo", s, True, True) for v in ("grace", "laser_vouch", "both") for s in (301, 302, 303)]
    JOBS += [("both", "velo", 301, True, False), ("current", "velo", 301, True, False)]      # cautious guidance off
    JOBS += [(v, f, 301, True, True) for v in ("current", "both") for f in ("radar", "trn", "velo+radar", "clean")]


def _f(ch, at, v): return {"channel": ch, "kind": "drift", "trigger": "time", "at": at, "value": v}
SECOND = {"v+radar@45": _f("altimeter", 45.0, 1.0), "v+laser@45": _f("altimeter_laser", 45.0, 1.0),
          "v+trn@45": _f("position", 45.0, 0.6), "v+radar@80": _f("altimeter", 80.0, 1.0)}
JOBS = [(v, f, 301, True, True) for f in SECOND for v in ("current", "grace", "laser_vouch", "both")]
JOBS += [(v, f, 301, False, True) for f in ("v+radar@45", "v+radar@80") for v in ("current", "grace")]


def patch(variant):
    import autonomy.fault_detection.sensor_health as H
    C = H.SensorHealthMonitor
    if variant in ("grace", "both"):
        original = C._common_cause

        def common_cause(self, t):
            ev = original(self, t)
            if ev:
                for ch in ("altimeter", "position", "altimeter_laser"):
                    if ch in self.cusum and self.status[ch] != "ISOLATED":
                        self.cusum[ch].gp[:] = 0
                        self.cusum[ch].gn[:] = 0
                        self.status[ch] = "OK"
                        self.grace[ch] = t + 25.0
            return ev
        C._common_cause = common_cause
    if variant in ("laser_vouch", "both"):
        src = inspect.getsource(C._evaluate)
        old = 'if channel in ("altimeter", "position") and not cross_ok:'
        assert src.count(old) == 1
        src = inspect.cleandoc("class _X:\n" + src) if False else "class _X:\n" + src
        src = src.replace(old, 'if channel in ("altimeter", "position") and not cross_ok and not self._laser_vouches(channel):')
        ns = dict(H.__dict__)
        exec(src, ns)
        C._evaluate = ns["_X"]._evaluate

        def vouches(self, channel):
            return (channel == "altimeter" and "altimeter_laser" in self.cusum
                    and self.status["altimeter_laser"] != "ISOLATED" and len(self.cross_alt_buf) >= 40
                    and self.cross_alt.value < 0.5 * self.cfg.h_cross)
        C._laser_vouches = vouches


def work(job):
    variant, fault, seed, laser, cautious = job
    try:
        patch(variant)
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        sched = {"velo": [V], "radar": [R], "trn": [T], "velo+radar": [V, R_LATE], "clean": [], **{k: [V, x] for k, x in SECOND.items()}}[fault]
        _, d = P.build_config_dict("vikram", {"seed": seed, "lidar": {"sensor": "lidar"}, "fault_schedule": [dict(x) for x in sched],
                                              "sensors": {"laser_altimeter": laser}, "health_aware_guidance": cautious})
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        trace, nxt = [], 0.0
        while not m.supervisor.terminal:
            m.step()
            iso = (m.health.first.get("velocimeter") or {}).get("isolated")
            if iso and m.t - iso < 30 and m.t >= nxt and job[:3] == ("current", "velo", 301) and laser and cautious:
                nxt = m.t + 2.0
                trace.append((round(m.t - iso, 1), "vel_err_z", round(float(m.ekf.x[5] - m.lander.vel[2]), 2),
                              "pos_err_z", round(float(m.ekf.x[2] - m.lander.pos[2]), 1),
                              "radar/laser/TRN cusum", round(m.health.cusum["altimeter"].value),
                              round(m.health.cusum["altimeter_laser"].value), round(m.health._vertical("position")[0], 1),
                              "signs", m.health._vertical("altimeter")[1], m.health._vertical("position")[1],
                              "radar-laser check", round(m.health.cross_alt.value, 1)))
        r = m.result
        iso = {c: round(f["isolated"], 1) for c, f in m.health.first.items() if "isolated" in f}
        line = (f"{variant:12s} {fault:10s} seed={seed} laser={int(laser)} cautious={int(cautious)} -> {r['outcome']}, isolated={iso}, "
                f"fuel={r['fuel_remaining_kg']:.1f} kg, mission={r['mission_time_s']:.0f} s, changes={len(m.guidance_adaptations)}")
        return line + ("".join("\n      +" + " ".join(map(str, x)) for x in trace))
    except Exception as e:  # noqa: BLE001
        return f"{job}: ERROR {e!r}"


if __name__ == "__main__":
    with get_context("spawn").Pool(6, maxtasksperchild=1) as pool:
        for line in sorted(pool.imap_unordered(work, JOBS)):
            print(line, flush=True)
