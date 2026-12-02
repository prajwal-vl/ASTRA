"""Model Predictive Control guidance for the lander.

Prediction model (translational, point mass with gravity), step dt_m:
  p_{k+1} = p_k + v_k dt + 0.5 (u_k + g) dt^2
  v_{k+1} = v_k + (u_k + g) dt
Decision variables: u_0..u_{Nc-1} (thrust acceleration, world); u_k = u_{Nc-1} for k >= Nc (move blocking).

Objective (documented in docs/TOUCHDOWN_CONTROL.md):
  J = sum_k  Qv ||v_k - v_ref_k||^2 + Qp ||p_k - p_ref_k||^2 + R ||u_k - u_hover||^2 + Rd ||u_k - u_{k-1}||^2
      + Wgs * sum_k max(0, tan(gs)·||p_xy - target_xy|| - (p_z - h_target))^2      (soft glide-slope)
Hard constraints per distinct input:
  ||u||^2 <= a_max^2,  u_z >= a_min,  ||u_xy|| <= tan(tilt_max) u_z
Reference: a kinematic roll-out of the shared descent-profile velocity field.

Every update: read estimate -> predict -> optimise (SLSQP, warm start) -> apply first input -> recompute next update.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize

from autonomy.control.descent_profile import desired_velocity
from autonomy.control.lander_allocation import AllocationConfig, allocate
from simulation.common.math3d import euler_to_rotmat


LEVEL_OFF_AGL = 6.0              # m: attitude_model reduces its sideways speed below this height


@dataclass
class LanderMPCConfig:
    horizon: int = 16               # prediction steps N
    control_horizon: int = 5        # distinct inputs Nc
    dt: float = 0.5                 # prediction step [s]
    update_period: float = 0.25     # re-optimisation period [s]
    q_v: float = 1.0
    q_p: float = 0.02
    r_u: float = 0.05
    r_du: float = 0.3
    w_glideslope: float = 2.0
    glideslope_deg: float = 15.0
    tilt_max_deg: float = 30.0
    profile_accel: float = 1.0
    profile_k_low: float = 0.08       # gentle final descent (same reference as the PID)
    attitude_model: bool = False      # plan for the time the lander takes to tilt, and tilt less near the ground
    allocation: AllocationConfig = field(default_factory=AllocationConfig)


class LanderMPCController:
    name = "mpc"

    def __init__(self, cfg: LanderMPCConfig | None = None):
        self.cfg = cfg or LanderMPCConfig()
        self.u_prev: np.ndarray | None = None
        self.t_since = 1e9
        self.u_apply = None
        self.last_solution: dict = {}
        self._tau = 0.0                  # time taken to tilt [s]
        self._side = np.zeros(2)         # sideways acceleration from the current tilt

    def reset(self):
        self.u_prev = None; self.t_since = 1e9; self.u_apply = None

    def _expand(self, U: np.ndarray) -> np.ndarray:
        c = self.cfg
        Uf = np.empty((c.horizon, 3))
        Uf[:c.control_horizon] = U
        Uf[c.control_horizon:] = U[-1]
        return Uf

    def rollout(self, p0, v0, Uf, g):
        c = self.cfg
        P = np.empty((c.horizon + 1, 3)); V = np.empty((c.horizon + 1, 3))
        P[0], V[0] = p0, v0
        gv = np.array([0, 0, -g])
        if c.attitude_model:             # the sideways push follows the command with a delay
            Uf = Uf.copy()
            keep, side = np.exp(-c.dt / self._tau), self._side
            for k in range(c.horizon):
                nxt = Uf[k, :2] + (side - Uf[k, :2]) * keep
                Uf[k, :2] = Uf[k, :2] + (side - Uf[k, :2]) * self._tau / c.dt * (1.0 - keep)      # average over the step
                side = nxt
        for k in range(c.horizon):
            a = Uf[k] + gv
            P[k + 1] = P[k] + V[k] * c.dt + 0.5 * a * c.dt ** 2
            V[k + 1] = V[k] + a * c.dt
        return P, V

    def reference(self, p0, target, ground_h, hold: bool = False, side_speed: float = 0.0):
        c = self.cfg
        P = np.empty((c.horizon + 1, 3)); V = np.empty((c.horizon + 1, 3))
        p = np.asarray(p0, float).copy()
        for k in range(c.horizon + 1):
            v = desired_velocity(p, target, p[2] - ground_h, a_prof=c.profile_accel, k_low=c.profile_k_low, hold=hold)
            if c.attitude_model and not hold:
                # Near the ground, stop moving sideways, and go down more slowly until it has. It never stops going
                # down, so it can't hover until the fuel runs out.
                h = p[2] - ground_h
                if h < LEVEL_OFF_AGL:
                    v[:2] *= np.clip(h / LEVEL_OFF_AGL, 0.0, 1.0)
                    v[2] *= np.clip(1.0 - (side_speed - 0.15) / 0.4, 0.3, 1.0)
            P[k], V[k] = p, v
            p = p + v * c.dt
            # The estimated ground can be slightly too high. With the new navigation, keep going down until real contact:
            # stopping at the estimate can leave the lander hovering just above the ground until its fuel runs out.
            if p[2] < ground_h and not c.attitude_model:
                p[2] = ground_h
        return P, V

    def solve(self, est: dict, target: np.ndarray) -> dict:
        c = self.cfg
        g, m = est["g"], est["mass"]
        a_max = est["max_thrust"] / m * 0.98
        a_min = est["min_thrust"] / m
        ground_h = est["p"][2] - est["agl"]
        Pref, Vref = self.reference(est["p"], target, ground_h, hold=bool(est.get("hover")),
                                    side_speed=float(np.hypot(*est["v"][:2])))
        u_hover = np.array([0, 0, g])
        tilt = c.tilt_max_deg
        if c.attitude_model:
            tilt = min(tilt, max(5.0 + 2.5 * float(est["agl"]), 5.0))      # 30 degrees at 10 m, 5 at the ground
            R = euler_to_rotmat(est["euler"])
            up = self.u_prev[0, 2] if self.u_prev is not None else g
            self._side = R[:2, 2] / max(R[2, 2], 0.3) * up
        tan_t = np.tan(np.radians(tilt))
        tan_gs = np.tan(np.radians(c.glideslope_deg))
        h_t = float(target[2]) if len(target) > 2 else ground_h

        def cost(x):
            U = x.reshape(c.control_horizon, 3)
            Uf = self._expand(U)
            P, V = self.rollout(est["p"], est["v"], Uf, g)
            J = c.q_v * np.sum((V[1:] - Vref[1:]) ** 2) + c.q_p * np.sum((P[1:] - Pref[1:]) ** 2)
            J += c.r_u * np.sum((Uf - u_hover) ** 2)
            prev = self.u_prev[0] if self.u_prev is not None else Uf[0]
            dU = np.diff(np.vstack([prev, U]), axis=0)
            J += c.r_du * np.sum(dU ** 2)
            above = P[1:, 2] - h_t
            if c.attitude_model:
                above = np.maximum(above, 0.0)         # don't push up just because the plan goes below the target's height
            viol = tan_gs * np.linalg.norm(P[1:, :2] - target[:2], axis=1) - above
            J += c.w_glideslope * np.sum(np.maximum(0.0, viol) ** 2)
            return float(J)

        cons = []
        for k in range(c.control_horizon):
            i = 3 * k
            cons.append({"type": "ineq", "fun": lambda x, i=i: a_max ** 2 - (x[i] ** 2 + x[i + 1] ** 2 + x[i + 2] ** 2)})
            cons.append({"type": "ineq", "fun": lambda x, i=i: x[i + 2] - a_min})
            cons.append({"type": "ineq", "fun": lambda x, i=i: tan_t * x[i + 2] - np.sqrt(x[i] ** 2 + x[i + 1] ** 2 + 1e-9)})
        if self.u_prev is not None:
            x0 = np.vstack([self.u_prev[1:], self.u_prev[-1:]]).ravel()
        else:
            x0 = np.tile(u_hover, c.control_horizon)
        t0 = time.perf_counter()
        res = minimize(cost, x0, method="SLSQP", constraints=cons, options={"maxiter": 60, "ftol": 1e-4})
        U = res.x.reshape(c.control_horizon, 3)
        # project onto constraints in case SLSQP returned a slightly infeasible iterate
        for k in range(c.control_horizon):
            U[k, 2] = max(U[k, 2], a_min)
            h = np.hypot(U[k, 0], U[k, 1])
            if h > tan_t * U[k, 2]:
                U[k, :2] *= tan_t * U[k, 2] / h
            n = np.linalg.norm(U[k])
            if n > a_max:
                U[k] *= a_max / n
        self.u_prev = U
        P, V = self.rollout(est["p"], est["v"], self._expand(U), g)
        self.last_solution = {"success": bool(res.success), "iterations": int(res.nit), "cost": float(res.fun),
                              "solve_ms": 1000 * (time.perf_counter() - t0), "predicted_positions": P.tolist(),
                              "reference_positions": Pref.tolist(), "u0": U[0].tolist(),
                              "horizon": c.horizon, "control_horizon": c.control_horizon, "message": str(res.message)}
        return self.last_solution

    def guidance(self, est: dict, target: np.ndarray, dt: float):
        self.t_since += dt
        hov = bool(est.get("hover"))
        if hov != getattr(self, "_hov", False):          # re-plan at once when a hover starts or ends
            self._hov = hov
            self.t_since = 1e9
        if self.u_apply is None or self.t_since >= self.cfg.update_period - 1e-9:
            self.solve(est, target)
            self.u_apply = self.u_prev[0].copy()
            self.t_since = 0.0
        sol = {k: v for k, v in self.last_solution.items() if k not in ("predicted_positions", "reference_positions")}
        return self.u_apply.copy(), {"mpc": sol}

    def _tilt_time(self, mass: float, params) -> float:
        """About how long the lander takes to tilt [s]: limited by the attitude control, or by its torque."""
        a = self.cfg.allocation
        accel = min(params.max_torque[0] / params.inertia_full[0], params.max_torque[1] / params.inertia_full[1]) * params.wet_mass / mass
        return float(max(2 * a.att_zeta / a.att_wn, np.sqrt(0.3 / max(accel, 1e-3))))

    def compute(self, est: dict, target: np.ndarray, dt: float, params):
        self._tau = self._tilt_time(est["mass"], params)
        a_cmd, info = self.guidance(est, target, dt)
        cmd, alloc = allocate(a_cmd, est["euler"], est["omega"], est["mass"], params, self.cfg.allocation)
        info.update(alloc)
        return cmd, info

    def predicted_trajectory(self) -> list:
        return self.last_solution.get("predicted_positions", [])
