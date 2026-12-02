"""Try to prove the crash check wrong using ASTRA's own lander physics and full missions."""
import time

import numpy as np

import autonomy.planning.landing_envelope as E
from simulation import presets as P
from simulation.touchdown.environment import Atmosphere
from simulation.touchdown.lander import ActuatorCommand, Lander
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def cfg(pid, h, down, side=0.0, seed=101, pos=None, **extra):
    over = {"seed": seed, "initial_position": pos or [0.0, 0.0, float(h)], "initial_velocity": [side, 0.0, -float(down)],
            "initial_euler_deg": [0.0, 0.0, 0.0], "lidar": {"sensor": "lidar"}, **extra}
    return TouchdownConfig.from_dict(P.build_config_dict(pid, over)[1])


def boundary(pid, h, side=0.0):
    """Highest downward speed that isn't 'impossible'."""
    lo, hi = 1.0, 300.0
    for _ in range(14):
        mid = (lo + hi) / 2
        if E.landing_envelope(cfg(pid, h, mid, side))["verdict"] == "impossible":
            hi = mid
        else:
            lo = mid
    return lo


def physics_impact(c, ignite_at, seed=0):
    """Real lander model held level on flat ground at height 0: engine off, then full throttle from a given height."""
    atm = Atmosphere(c.planet, np.random.default_rng(seed))
    L = Lander(c.lander, np.array(c.initial_position, float), np.array(c.initial_velocity, float), np.array([1.0, 0, 0, 0]))
    off, full, dt, lit, stopped = ActuatorCommand(0.0), ActuatorCommand(1.0), 0.02, False, False
    for _ in range(int(400 / dt)):
        h = L.pos[2] - c.lander.leg_height
        if h <= 0:
            return -float(L.vel[2])
        lit = lit or (h <= ignite_at and h <= c.supervisor.ignition_agl)
        stopped = stopped or (lit and L.vel[2] >= 0)
        atm.step(dt)
        L.step(full if lit and not stopped else off, dt, atm, c.planet.gravity, 0.0)
    return float("inf")


def best_physics(c):
    top = min(c.initial_position[2], c.supervisor.ignition_agl) + 1
    hs = np.linspace(top, 5.0, 16)
    v = [physics_impact(c, x) for x in hs]
    k = int(np.argmin(v))
    fine = np.linspace(hs[max(k - 1, 0)], hs[min(k + 1, len(hs) - 1)], 12)
    return min(v + [physics_impact(c, x) for x in fine])


CASES = [("vikram", 1500, 0), ("vikram", 400, 0), ("insight", 1000, 0), ("insight", 400, 40), ("astra_default_mars", 2000, 0)]
wrong = []
print("=== 1+2: best case vs real physics, and smaller steps (best case must never hit faster than real physics)")
for pid, h, side in CASES:
    b = boundary(pid, h, side)
    for mult in (0.8, 1.02, 1.15):
        c = cfg(pid, h, b * mult, side)
        t0 = time.perf_counter(); env = E.landing_envelope(c); ms = 1000 * (time.perf_counter() - t0)
        base = env["best_case_impact_mps"]
        old = E.DT, E.MAX_START_TIMES, E.REFINE_STEPS
        E.DT, E.MAX_START_TIMES, E.REFINE_STEPS = 0.01, 150, 26
        fine = E.landing_envelope(c)["best_case_impact_mps"]
        E.DT, E.MAX_START_TIMES, E.REFINE_STEPS = old
        phys = best_physics(c)
        ok = base is not None and base <= phys + 0.05
        if not ok:
            wrong.append((pid, h, side, mult, base, phys))
        print(f"{pid:18s} h={h:4d} side={side:2d} down={b*mult:6.1f} ({mult:4.2f}x limit) {env['verdict']:17s} "
              f"best={base:6.2f} fine={fine:6.2f} real={phys:6.2f} {'ok' if ok else 'BOUND BROKEN'}  {ms:4.0f} ms", flush=True)

print("=== fuel-limited starts (slow start, little fuel)")
for pid, h, fuel in (("vikram", 3000, 5), ("vikram", 3000, 20), ("vikram", 3000, 60), ("insight", 1000, 5)):
    c = cfg(pid, h, 5, 0, lander={"fuel_mass": fuel})
    env = E.landing_envelope(c); phys = best_physics(c); base = env["best_case_impact_mps"]
    ok = base <= phys + 0.05
    if not ok:
        wrong.append((pid, h, "fuel", fuel, base, phys))
    print(f"{pid:18s} h={h} fuel={fuel:3d} {env['verdict']:17s} best={base:6.2f} real={phys:6.2f} {'ok' if ok else 'BOUND BROKEN'}", flush=True)

print("=== 3: full missions (PID, real autonomy). An 'impossible' start that lands is a serious bug")
bad = []
for pid, h in (("vikram", 1500), ("insight", 1000), ("astra_default_mars", 2000)):
    b = boundary(pid, h)
    for mult in (0.5, 0.8, 0.95, 1.02, 1.1):
        c = cfg(pid, h, b * mult)
        env = E.landing_envelope(c)
        t0 = time.perf_counter(); m = TouchdownMission(c); m.run(); wall = time.perf_counter() - t0
        r = m.result or {}
        td = r.get("touchdown") or {}
        if env["verdict"] == "impossible" and r.get("outcome") == "landed":
            bad.append((pid, h, mult))
        vz = td.get("vertical_speed")
        print(f"{pid:18s} h={h:4d} down={b*mult:6.1f} ({mult:4.2f}x) check={env['verdict']:17s} mission={r.get('outcome')} "
              f"vz={'-' if vz is None else round(vz, 1)} {wall:.0f} s", flush=True)
print("RESULT: bound broken:", wrong or "never", "| impossible but landed:", bad or "never")
