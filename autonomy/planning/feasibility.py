"""Pre-flight feasibility check for a touchdown configuration (warn, don't block).

These are *physics* limits of the vehicle in the chosen environment, independent of the controller:
  thrust-to-weight      can the engines out-push gravity at ignition (margin for braking and divert)?
  low-mass throttle     can the engine still throttle down to hover when the tanks are nearly empty?
  delta-v budget        rocket equation (Isp, wet/dry mass) vs an estimate of what the descent needs
  sensor coverage       do altimeter / velocimeter / lidar reach from the start altitude?
  stopping distance     can it stop in time from this height and speed? (landing_envelope.py)
  hazard sensing        can the selected sensor scan, and is it precise enough, at the hover heights?
  envelope consistency  are the site-selection rules no looser than the touchdown limits?
Each check returns green / amber / red with the numbers behind it. `verdict` covers only the flight checks:
impossible | risky | no_problem_found. None of these results guarantees a safe landing.
"""
from __future__ import annotations

import numpy as np

from autonomy.planning.landing_envelope import landing_envelope
from simulation.touchdown.environment import G0
from simulation.touchdown.sensors import MAX_RANGE

_RANK = {"green": 0, "amber": 1, "red": 2}
_FLIGHT_CHECKS = ("thrust_to_weight", "low_mass_throttle", "delta_v_budget")
_ENVELOPE_STATUS = {"impossible": "red", "risky": "amber", "unknown": "amber", "no_problem_found": "green"}


def _check(name: str, status: str, value, threshold, message: str) -> dict:
    return {"name": name, "status": status, "value": None if value is None else round(float(value), 3),
            "threshold": threshold, "message": message}


def descent_delta_v_need(cfg) -> dict:
    """Rough delta-v the descent needs: cancel the start velocity, pay gravity losses for the descent and any
    hovers, plus a divert margin. Deliberately simple and slightly conservative."""
    g = cfg.planet.gravity
    v0 = np.asarray(cfg.initial_velocity, float)
    h = max(float(cfg.initial_position[2]) - float(cfg.planet.surface_elevation), 1.0)
    v_avg = float(np.clip(abs(v0[2]) * 0.5, 5.0, 40.0))       # mean descent rate while braking
    t_descent = h / v_avg
    hover_t = 0.0
    if cfg.hover_scan and cfg.controller in ("pid", "mpc"):
        stages = getattr(cfg, "hover_stages", None) or [{"agl": cfg.hover_agl, "duration": cfg.hover_s}]
        hover_t = sum(float(s["duration"]) for s in stages)
    divert = 20.0 if cfg.enable_diversion else 0.0
    need = float(np.linalg.norm(v0)) + g * (t_descent + hover_t) + divert
    return {"delta_v_need": need, "t_descent_est": t_descent, "hover_time": hover_t, "divert_margin": divert}


def preflight(cfg) -> dict:
    L, g = cfg.lander, cfg.planet.gravity
    m0, md = L.wet_mass, L.dry_mass
    checks = []

    tw = L.max_thrust / (m0 * g)
    checks.append(_check("thrust_to_weight", "red" if tw < 1.0 else "amber" if tw < 1.3 else "green", tw, ">= 1.3",
                         f"engines give {tw:.2f}x the vehicle's weight at ignition"
                         + (" - cannot even hover: the lander will fall" if tw < 1.0 else
                            " - little margin for braking and diverts" if tw < 1.3 else "")))

    hover_dry = md * g / L.max_thrust
    st = "amber" if hover_dry < L.min_throttle else "green"
    checks.append(_check("low_mass_throttle", st, hover_dry, f">= min_throttle {L.min_throttle}",
                         f"hover needs {hover_dry:.0%} throttle when nearly empty"
                         + (" - below the engine's minimum: it will keep climbing/bouncing" if st == "amber" else "")))

    dv_avail = L.isp * G0 * float(np.log(m0 / md)) if md > 0 else float("inf")
    need = descent_delta_v_need(cfg)
    ratio = dv_avail / max(need["delta_v_need"], 1e-6)
    checks.append(_check("delta_v_budget", "red" if ratio < 1.0 else "amber" if ratio < 1.25 else "green", dv_avail,
                         f"need ~{need['delta_v_need']:.0f} m/s (x1.25 margin)",
                         f"propellant gives {dv_avail:.0f} m/s of delta-v vs ~{need['delta_v_need']:.0f} m/s estimated need"))

    h0 = float(cfg.initial_position[2]) - float(cfg.planet.surface_elevation)
    off, fitted = set(cfg.sensors.disabled), []
    if "altimeter" not in off:
        fitted.append("altimeter")
    elif cfg.sensors.laser_altimeter:
        fitted.append("altimeter_laser")
    if "velocimeter" not in off:
        fitted.append("velocimeter")
    for ch in fitted:
        rng = MAX_RANGE[ch]
        checks.append(_check(f"{ch}_range", "green" if rng >= h0 else "amber", rng, f">= start altitude {h0:.0f} m",
                             f"{ch} works below {rng:.0f} m" + ("" if rng >= h0 else
                             f" - blind for the first {h0 - rng:.0f} m of descent (inertial only)")))
    hover_agls = [s["agl"] for s in (getattr(cfg, "hover_stages", None) or [{"agl": cfg.hover_agl}])]
    scan_from = float(cfg.supervisor.assessment_agl)          # scanning doesn't start above this height
    scan_hovers = [a for a in hover_agls if a <= scan_from]
    camera = cfg.lidar.sensor == "camera"
    sensor = "camera" if camera else "LiDAR"
    reach = cfg.lidar.camera_max_range if camera else cfg.lidar.max_range
    if scan_hovers:
        top = max(scan_hovers)
        checks.append(_check("hazard_sensor_range", "green" if reach >= top else "red", reach,
                             f">= scanning hover height {top:.0f} m",
                             f"{sensor} reaches {reach:.0f} m" + ("" if reach >= top else " - it can't scan from the hover")))
        noise = (cfg.lidar.camera_height_noise_base + cfg.lidar.camera_height_noise_per_m * top if camera
                 else cfg.lidar.range_noise_base + cfg.lidar.range_noise_per_m * top)
        precise = noise <= cfg.site.max_relief
        checks.append(_check("hazard_sensor_noise", "green" if precise else "amber", noise,
                             f"<= relief limit {cfg.site.max_relief:g} m",
                             f"one {sensor} height reading at {top:.0f} m has about {noise:.2f} m of noise"
                             + ("" if precise else " - more than the roughness it needs to measure")))
    else:
        checks.append(_check("hazard_sensor_range", "amber", reach, f"a hover at or below {scan_from:.0f} m",
                             "no hover is low enough for a hazard scan"))
    high = [a for a in hover_agls if a > scan_from]
    if high:
        checks.append(_check("hover_scan_height", "amber", max(high), f"<= {scan_from:.0f} m to scan",
                             "hovers at " + ", ".join(f"{a:.0f} m" for a in high)
                             + f" only hold position; scanning starts below {scan_from:.0f} m"))

    lim = cfg.limits
    loose = cfg.site.max_slope_deg > lim.max_slope_deg
    checks.append(_check("site_vs_touchdown_slope", "amber" if loose else "green", cfg.site.max_slope_deg,
                         f"<= touchdown limit {lim.max_slope_deg} deg",
                         "site selection may accept slopes the legs cannot tolerate" if loose else
                         "site selection is at least as strict as the touchdown limits"))

    env = landing_envelope(cfg)
    checks.append(_check("stopping_distance", _ENVELOPE_STATUS[env["verdict"]], env["best_case_impact_mps"],
                         f"best-case impact <= {lim.max_vertical_speed:g} m/s (+0.5 tolerance)",
                         " ".join(env["reasons"]) or "this quick check found no stopping problem"))

    overall = max((c["status"] for c in checks), key=_RANK.__getitem__)
    flight_warning = any(c["name"] in _FLIGHT_CHECKS and c["status"] != "green" for c in checks)
    verdict = ("impossible" if env["verdict"] == "impossible" else
               "risky" if env["verdict"] != "no_problem_found" or flight_warning else "no_problem_found")
    return {"overall": overall, "verdict": verdict, "checks": checks, "landing_envelope": env,
            "derived": {"wet_mass": m0, "gravity": g, **need}}
