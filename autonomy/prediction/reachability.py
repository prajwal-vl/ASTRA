"""Reachable landing footprint ("where can I still land?") from onboard estimates only.

Two limits, the smaller wins:
  authority  the planner's accelerate-decelerate model: a target at horizontal offset d from the coast point
             p_h + v_h t_go/2 needs a_req = 4 |d| / t_go^2, so the reachable disc has radius a_lat_max t_go^2 / 4
  fuel       rocket-equation delta-v left above the reserve, minus the gravity loss for the rest of the descent
             (~g t_go), spent on a symmetric lateral manoeuvre: Δv_lat = 2 v_peak, d ≈ v_peak t_go / 2
             => radius Δv_lat t_go / 4
Both use the same assumptions as the diversion planner, so the disc is what a divert could actually achieve.
"""
from __future__ import annotations

import numpy as np

from simulation.touchdown.environment import G0


def reachable_footprint(p, v, fuel: float, dry_mass: float, isp: float, gravity: float, t_go: float,
                        a_lat_max: float, fuel_reserve: float = 0.0) -> dict:
    p, v = np.asarray(p, float), np.asarray(v, float)
    t = max(float(t_go), 0.0)
    centre = p[:2] + v[:2] * t / 2.0
    r_auth = a_lat_max * t * t / 4.0
    usable = max(float(fuel) - fuel_reserve, 0.0)
    m = dry_mass + float(fuel)
    dv = isp * G0 * float(np.log(m / max(m - usable, 1e-6)))
    dv_lat = max(dv - gravity * t, 0.0)
    r_fuel = dv_lat * t / 4.0
    radius = min(r_auth, r_fuel)
    return {"centre": [round(float(centre[0]), 2), round(float(centre[1]), 2)], "radius": round(float(radius), 2),
            "limited_by": "fuel" if r_fuel < r_auth else "authority",
            "radius_authority": round(float(r_auth), 2), "radius_fuel": round(float(r_fuel), 2),
            "delta_v_left": round(dv, 2), "t_go": round(t, 2)}
