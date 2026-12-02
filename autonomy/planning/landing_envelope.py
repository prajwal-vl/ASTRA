"""Can a lander stop in time from its start height and speed? (used by pre-flight, never by flight guidance)

Two vertical models:
  best case   deliberately better than the real vehicle. If even this hits too fast, the start is "impossible" in
              ASTRA's simplified physics. Passing it doesn't mean the landing is safe.
  planning    rough estimate with 90 % thrust, a 1 s delay and no air drag. Used only for "risky" warnings.

With limited fuel, full thrust from the start isn't always best, so the best case tries many engine start times.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

G0 = 9.80665
DT = 0.05                       # s
MAX_START_TIMES = 60
REFINE_STEPS = 20

# best-case allowances (all of them help the lander)
THRUST_BONUS = 1.05
LOWER_GROUND_M = 60.0
# Lower ground gives more room to brake. Higher ground means less to fall when fuel is low. Try both and between.
GROUND_OFFSETS_M = (60.0, 30.0, 0.0, -30.0, -60.0)
EARLY_IGNITION = 1.05
EARLY_IGNITION_M = 90.0         # navigation and terrain error at the start of powered descent
EXTRA_SIDE_SPEED = 60.0         # m/s, adds helpful drag when there is air
GUST_SIGMAS = 4.0
UPDRAFT_FRACTION = 0.3          # vertical gusts are 30 % of horizontal gusts in Atmosphere.step
IMPACT_TOLERANCE = 0.5          # m/s above the touchdown limit

# planning-estimate settings
PLAN_THRUST = 0.90
PLAN_DELAY_S = 1.0
MIN_HEIGHT_MARGIN = 0.10
TILT_DEG = 30.0
LATERAL_MARGIN = 0.6
MAX_SIDE_TIME_FRACTION = 0.8


@dataclass
class _Vehicle:
    dry: float
    fuel: float
    thrust: float               # N, upward
    burn_fast: float            # kg/s, used for mass
    burn_slow: float            # kg/s, used for engine time
    g: float
    rho0: float
    scale: float
    cda: float                  # drag coefficient x area
    side_speed: float
    updraft: float
    ground: float               # altitude of the modelled ground, used for air density

    def mass(self, burn_time: float) -> float:
        return max(self.dry, self.dry + self.fuel - self.burn_fast * burn_time)

    def drag(self, h: float, v: float) -> float:
        """Upward drag [N] while falling (v < 0)."""
        if self.rho0 <= 0.0 or self.cda <= 0.0:
            return 0.0
        rho = self.rho0 * math.exp(-max(h + self.ground, 0.0) / self.scale)
        down = max(-v, 0.0) + self.updraft
        return 0.5 * rho * self.cda * math.hypot(self.side_speed, down) * down

    def engine_time(self) -> float:
        return self.fuel / self.burn_slow if self.burn_slow > 0.0 else 0.0


def _start_height(cfg) -> float:
    return float(cfg.initial_position[2]) - float(cfg.planet.surface_elevation) - float(cfg.lander.leg_height)


def _coast(veh: _Vehicle, h: float, v: float, t_max: float) -> tuple[list[tuple[float, float, float]], float | None]:
    """Fall with the engine off. Returns the (t, h, v) states and the impact speed (None = didn't reach the ground)."""
    states = [(0.0, h, v)]
    t = 0.0
    while t < t_max:
        a = -veh.g + veh.drag(h, v) / veh.mass(0.0)
        v2 = v + a * DT
        h2 = h + 0.5 * (v + v2) * DT
        if h2 <= 0.0:
            return states, math.sqrt(max(v * v - 2.0 * a * h, 0.0))     # exact for constant acceleration in this step
        t, h, v = t + DT, h2, v2
        states.append((t, h, v))
    return states, None


def _brake(veh: _Vehicle, h: float, v: float, t_max: float, delay: float = 0.0) -> dict | None:
    """Fall for `delay`, then use full thrust. Stops counting once the lander stops falling or reaches the ground."""
    t = burn = 0.0
    engine_time = veh.engine_time()
    while t < t_max:
        lit = t + 1e-9 >= delay and burn < engine_time
        m = veh.mass(burn)
        a = ((veh.thrust if lit else 0.0) + veh.drag(h, v)) / m - veh.g
        v2 = v + a * DT
        h2 = h + 0.5 * (v + v2) * DT
        if v2 >= 0.0 and a > 0.0:                       # stops during this step, unless it reaches the ground first
            stop = h - v * v / (2.0 * a)
            if stop >= 0.0:
                return {"stops": True, "height": stop, "impact": 0.0}
            return {"stops": False, "height": 0.0, "impact": math.sqrt(max(v * v - 2.0 * a * h, 0.0))}
        if h2 <= 0.0:
            return {"stops": False, "height": 0.0, "impact": math.sqrt(max(v * v - 2.0 * a * h, 0.0))}
        if lit:
            burn += DT
        t, h, v = t + DT, h2, v2
    return None


def _best_vehicle(cfg, offset: float = LOWER_GROUND_M) -> _Vehicle:
    L, w = cfg.lander, cfg.planet
    main = L.max_thrust * L.thrust_efficiency
    isp = L.isp * G0
    burn_slow = main / isp
    burn_fast = (main + 2.0 * L.max_lateral_thrust + sum(abs(x) for x in L.max_torque) / L.rcs_arm) / isp
    v = cfg.initial_velocity
    wind = w.wind
    side = (math.hypot(v[0], v[1]) + math.hypot(wind[0], wind[1]) + GUST_SIGMAS * w.gust_std + EXTRA_SIDE_SPEED)
    updraft = max(float(wind[2]), 0.0) + GUST_SIGMAS * UPDRAFT_FRACTION * w.gust_std
    return _Vehicle(dry=L.dry_mass, fuel=L.fuel_mass,
                    thrust=THRUST_BONUS * math.hypot(main, math.sqrt(2.0) * L.max_lateral_thrust),
                    burn_fast=burn_fast, burn_slow=burn_slow, g=w.gravity, rho0=w.rho0, scale=w.scale_height,
                    cda=L.drag_cd * L.ref_area, side_speed=side, updraft=updraft,
                    ground=w.surface_elevation - offset)


def _best_case(cfg) -> dict | None:
    """Lowest best-case impact speed [m/s] over the ground heights, or None if there is no clear answer."""
    limit = float(cfg.limits.max_vertical_speed) + IMPACT_TOLERANCE
    best = math.inf
    unresolved = False
    for offset in GROUND_OFFSETS_M:
        r = _best_case_at(cfg, offset)
        if r is None:
            unresolved = True
            continue
        best = min(best, r["impact"])
        if best <= limit:
            return {"impact": best}         # not impossible, so the other ground heights can't change the answer
    return None if unresolved else {"impact": best}


def _best_case_at(cfg, offset: float) -> dict | None:
    """Lowest best-case impact speed [m/s] with the ground `offset` metres lower (negative = higher)."""
    veh = _best_vehicle(cfg, offset)
    t_max = float(cfg.supervisor.max_mission_time)
    h0 = max(_start_height(cfg) + offset, 0.01)
    states, engine_off = _coast(veh, h0, float(cfg.initial_velocity[2]), t_max)
    earliest = EARLY_IGNITION * float(cfg.supervisor.ignition_agl) + EARLY_IGNITION_M
    allowed = [s for s in states if s[2] < 0.0 and s[1] - offset <= earliest]
    if engine_off is None:
        return None
    if not allowed or veh.engine_time() <= 0.0:
        return {"impact": engine_off}

    last = len(allowed) - 1
    unresolved = False

    def attempt(x: float) -> tuple[bool, float]:
        """Start the engine at fractional state index x. Returns (stopped above the ground, impact speed)."""
        nonlocal unresolved
        i = min(int(x), last)
        j, f = min(i + 1, last), x - i
        t, h, v = (p + f * (q - p) for p, q in zip(allowed[i], allowed[j]))
        r = _brake(veh, h, v, t_max - t)
        if r is None:
            unresolved = True
            return False, math.inf
        if not r["stops"]:
            return False, r["impact"]
        # Stopping high up isn't a landing: it must still get down. Splitting the burn wastes fuel, so count the
        # fall from here. Starting the engine later is tried separately below.
        _, fall = _coast(veh, r["height"], 0.0, t_max)
        if fall is None:
            unresolved = True
            return True, math.inf
        return True, fall

    n = min(MAX_START_TIMES, last + 1)
    xs = [last * k / (n - 1) for k in range(n)] if n > 1 else [0.0]
    tries = [attempt(x) for x in xs]
    best = min(engine_off, *(impact for _, impact in tries))

    # between "stops too high" and "hits the ground", look for a start time that stops at the ground
    for k in range(n - 1):
        if tries[k][0] != tries[k + 1][0]:
            lo, hi = xs[k], xs[k + 1]
            lo_stops = tries[k][0]
            for _ in range(REFINE_STEPS):
                mid = 0.5 * (lo + hi)
                stops, impact = attempt(mid)
                best = min(best, impact)
                if stops == lo_stops:
                    lo = mid
                else:
                    hi = mid

    # with limited fuel, the best start time can be between two tries
    k = min(range(n), key=lambda i: tries[i][1])
    lo, hi = xs[max(k - 1, 0)], xs[min(k + 1, n - 1)]
    for _ in range(REFINE_STEPS):
        a, b = lo + (hi - lo) / 3.0, hi - (hi - lo) / 3.0
        fa, fb = attempt(a)[1], attempt(b)[1]
        best = min(best, fa, fb)
        if fa <= fb:
            hi = b
        else:
            lo = a
    # a low impact speed already answers the question; a high one counts only if every try finished
    if unresolved and best > float(cfg.limits.max_vertical_speed) + IMPACT_TOLERANCE:
        return None
    return {"impact": best}


def _planning_estimate(cfg) -> dict | None:
    """Rough estimate: coast to the normal ignition height, wait 1 s, then use 90 % thrust without drag."""
    L, w = cfg.lander, cfg.planet
    thrust = PLAN_THRUST * L.max_thrust * L.thrust_efficiency
    burn = thrust / (L.isp * G0)
    veh = _Vehicle(dry=L.dry_mass, fuel=L.fuel_mass, thrust=thrust, burn_fast=burn, burn_slow=burn, g=w.gravity,
                   rho0=0.0, scale=1.0, cda=0.0, side_speed=0.0, updraft=0.0, ground=0.0)
    t_max = float(cfg.supervisor.max_mission_time)
    states, engine_off = _coast(veh, _start_height(cfg), float(cfg.initial_velocity[2]), t_max)
    start = next((s for s in states if s[2] < 0.0 and s[1] <= float(cfg.supervisor.ignition_agl)), None)
    if start is None:
        return None if engine_off is None else {"stops": False, "height": 0.0, "impact": engine_off, "brake_height": 0.0}
    t, h, v = start
    r = _brake(veh, h, v, t_max - t, PLAN_DELAY_S)
    return None if r is None else {**r, "brake_height": h}


def landing_envelope(cfg) -> dict:
    """Stopping check: verdict impossible | risky | no_problem_found | unknown, with the numbers behind it."""
    limit = float(cfg.limits.max_vertical_speed)
    h0 = _start_height(cfg)
    vx, vy, vz = (float(x) for x in cfg.initial_velocity)
    out = {"verdict": "unknown", "reasons": [], "start_height_m": round(h0, 1), "down_speed_mps": round(-vz, 2),
           "side_speed_mps": round(math.hypot(vx, vy), 2), "touchdown_limit_mps": limit,
           "best_case_impact_mps": None, "planning_stop_height_m": None, "planning_impact_mps": None,
           "assumptions": [
               "The best case is better than the real vehicle: 5% extra thrust, the best ground height within 60 m, perfect engine "
               "timing and no engine delay.",
               "The planning estimate uses 90% thrust, a 1 s delay and no air resistance. It doesn't run the controller.",
               "Hazards, sensor errors and steering can still cause a crash."]}
    if h0 <= 0.0:
        out["reasons"].append("The start height must put the landing legs above the ground.")
        return out

    best = _best_case(cfg)
    plan = _planning_estimate(cfg)
    if best is not None:
        out["best_case_impact_mps"] = round(best["impact"], 2)
    if plan is not None:
        out["planning_stop_height_m"] = round(plan["height"], 1) if plan["stops"] else None
        out["planning_impact_mps"] = None if plan["stops"] else round(plan["impact"], 2)

    if best is None:
        out["reasons"].append("The time limit ended before this check could give an answer.")
        return out
    if best["impact"] > limit + IMPACT_TOLERANCE:
        out["verdict"] = "impossible"
        out["reasons"].append(f"Even the best case hits at about {best['impact']:.1f} m/s. The limit is {limit:g} m/s.")
        return out

    reasons = out["reasons"]
    if plan is None:
        reasons.append("The planning estimate didn't finish within the mission time.")
    elif not plan["stops"]:
        reasons.append(f"With 90% thrust and a 1 s delay, it may hit at about {plan['impact']:.1f} m/s.")
    elif plan["height"] < MIN_HEIGHT_MARGIN * plan["brake_height"]:
        reasons.append(f"The planning estimate leaves only about {plan['height']:.0f} m to stop.")
    side = math.hypot(vx, vy)
    side_accel = cfg.planet.gravity * math.tan(math.radians(TILT_DEG)) * LATERAL_MARGIN
    time_available = 2.0 * h0 / max(-vz, 10.0)
    if side / side_accel > MAX_SIDE_TIME_FRACTION * time_available:
        reasons.append(f"There may not be enough time to stop the {side:.0f} m/s sideways speed.")
    out["verdict"] = "risky" if reasons else "no_problem_found"
    return out
