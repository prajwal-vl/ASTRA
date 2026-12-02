"""Landing-site assessment and autonomous diversion planning (perceived terrain only)."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.stats import chi2

from autonomy.framework import CandidateAction, DecisionEngine
from autonomy.planning.landing_perception import PerceivedHazardMap
from simulation.touchdown.environment import G0


@dataclass
class SiteCriteria:
    footprint_radius: float = 2.2
    max_slope_deg: float = 10.0
    max_rock_height: float = 0.35
    max_relief: float = 0.30           # plane-fit residual std [m]
    uncertainty_k: float = 2.0         # margin = k * sigma_pos_h


@dataclass
class SiteAssessment:
    x: float
    y: float
    covered: bool
    safe: bool
    score: float
    slope_deg: float | None = None
    max_rock_h: float = 0.0
    nearest_rock_m: float | None = None
    relief_m: float | None = None
    margin_m: float = 0.0
    reasons: list | None = None
    verdict: str | None = None         # camera evidence only: SAFE, UNSAFE or UNCERTAIN
    rock_evidence: bool = False

    def to_dict(self):
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


Z99 = 2.326                            # one-sided 99 % limit for each check (not for the whole decision)
ROCK_RATIO, ROCK_SPREAD = 1.0, 0.25    # usual rock height / radius, and its spread (assumption: about half as tall as it's wide)


@lru_cache(maxsize=256)
def _chi2(q: float, dof: int) -> float:
    return float(chi2.ppf(q, dof))


class LandingSiteAssessor:
    def __init__(self, criteria: SiteCriteria | None = None):
        self.c = criteria or SiteCriteria()

    def assess(self, x: float, y: float, hmap: PerceivedHazardMap, sigma_pos_h: float) -> SiteAssessment:
        c = self.c
        margin = c.uncertainty_k * sigma_pos_h
        r = c.footprint_radius + margin
        if hmap.evidence:
            return self._assess_evidence(x, y, hmap, margin, r)
        reasons = []
        if not hmap.covered(x, y, r):
            return SiteAssessment(x, y, False, False, 0.0, margin_m=margin, reasons=["not yet sensed"])
        pts = hmap.patch(x, y, max(r, 4.0))
        A = np.c_[pts[:, 0], pts[:, 1], np.ones(len(pts))]
        coef, *_ = np.linalg.lstsq(A, pts[:, 2], rcond=None)
        slope = float(np.degrees(np.arctan(np.hypot(coef[0], coef[1]))))
        # roughness corrected for known lidar height noise (otherwise the metric measures the sensor, not terrain)
        resid_var = float(np.mean((pts[:, 2] - A @ coef) ** 2))
        noise_var = float(np.mean(pts[:, 3] ** 2)) if pts.shape[1] > 3 else 0.0
        relief = float(np.sqrt(max(resid_var - noise_var, 0.0)))
        max_h, nearest = 0.0, None
        for rx, ry, rr, rh in hmap.rocks:
            d = np.hypot(rx - x, ry - y) - rr
            if nearest is None or d < nearest:
                nearest = float(d)
            if d < r and rh > max_h:
                max_h = float(rh)
        if slope > c.max_slope_deg: reasons.append(f"slope {slope:.1f}° > {c.max_slope_deg}°")
        if max_h > c.max_rock_height: reasons.append(f"rock {max_h:.2f} m in footprint+margin")
        if relief > c.max_relief: reasons.append(f"relief {relief:.2f} m")
        safe = not reasons
        prox = 0.0 if nearest is None else np.exp(-max(nearest, 0) / 4.0)
        score = 1.0 - 0.45 * min(slope / c.max_slope_deg, 1.5) - 0.35 * min(max_h / c.max_rock_height, 1.5) \
            - 0.1 * min(relief / c.max_relief, 1.5) - 0.1 * prox
        return SiteAssessment(x, y, True, safe, float(score), slope, max_h, nearest, relief, margin, reasons)


    def _assess_evidence(self, x: float, y: float, hmap: PerceivedHazardMap, margin: float, r: float) -> SiteAssessment:
        """UNSAFE: strong evidence that a limit is broken. SAFE: everything is visible, and even cautious estimates are
        within the limits. Anything else, including shadow, is UNCERTAIN."""
        c = self.c
        area = max(r, 4.0)
        pts, missing = hmap.fused_patch(x, y, area)
        unsafe, unsure = [], []
        if missing:
            unsure.append(f"{missing} cells not seen (shadow or not scanned)")
        slope = slope_hi = relief = relief_hi = None
        dof = len(pts) - 3
        if dof >= 3:
            A = np.c_[pts[:, 0] - x, pts[:, 1] - y, np.ones(len(pts))]
            s = pts[:, 3]
            cov = np.linalg.pinv((A / s[:, None] ** 2).T @ A)
            coef = cov @ (A / s[:, None] ** 2).T @ pts[:, 2]
            g = float(np.hypot(coef[0], coef[1]))
            sg = Z99 * float(np.sqrt(np.linalg.eigvalsh(cov[:2, :2]).max()))
            slope, slope_hi = (float(np.degrees(np.arctan(v))) for v in (g, g + sg))
            rss = float(np.sum((pts[:, 2] - A @ coef) ** 2))
            relief = float(np.sqrt(max(rss / dof - float(np.mean(s ** 2)), 0.0)))
            # with uneven noise, use the noise value that makes each limit more cautious
            relief_lo = float(np.sqrt(max(rss / _chi2(0.99, dof) - float(s.max()) ** 2, 0.0)))
            relief_hi = float(np.sqrt(max(rss / _chi2(0.01, dof) - float(s.min()) ** 2, 0.0)))
            if np.degrees(np.arctan(max(g - sg, 0.0))) > c.max_slope_deg:
                unsafe.append(f"slope {slope:.1f}\u00b0 > {c.max_slope_deg}\u00b0")
            elif slope_hi > c.max_slope_deg:
                unsure.append(f"slope could be up to {slope_hi:.1f}\u00b0")
            if relief_lo > c.max_relief:
                unsafe.append(f"relief {relief:.2f} m")
            elif relief_hi > c.max_relief:
                unsure.append(f"relief could be up to {relief_hi:.2f} m")
        else:
            unsure.append("too few heights")
        max_h, hi_h, nearest, rock = 0.0, 0.0, None, False
        for t in hmap.tracks:
            d = float(np.hypot(t["x"] - x, t["y"] - y)) - t["r"] - t["noise"]
            nearest = d if nearest is None else min(nearest, d)
            if d >= r:
                continue
            # combine the noisy height with what the rock's width suggests
            v0, v1 = (ROCK_SPREAD * t["r"]) ** 2, t["var"]
            h, sd = (ROCK_RATIO * t["r"] / v0 + t["h"] / v1) / (1 / v0 + 1 / v1), (1 / v0 + 1 / v1) ** -0.5
            max_h, hi_h = max(max_h, h), max(hi_h, h + Z99 * sd)
        if max_h > c.max_rock_height:
            rock = True
            unsafe.append(f"rock {max_h:.2f} m in footprint+margin")
        elif hi_h > c.max_rock_height:
            unsure.append(f"rock could be up to {hi_h:.2f} m")
        hidden = hmap.smallest_visible(x, y, r) * (ROCK_RATIO + Z99 * ROCK_SPREAD)
        if hidden > c.max_rock_height:
            unsure.append("images aren't detailed enough to show every dangerous rock")
        verdict = "UNSAFE" if unsafe else "UNCERTAIN" if unsure else "SAFE"
        prox = 0.0 if nearest is None else float(np.exp(-max(nearest, 0) / 4.0))
        score = -1.0 if slope is None else (1.0 - 0.45 * min(slope_hi / c.max_slope_deg, 1.5) - 0.35 * min(hi_h / c.max_rock_height, 1.5)
                                            - 0.1 * min(relief_hi / c.max_relief, 1.5) - 0.1 * prox)
        return SiteAssessment(x, y, dof >= 3 and not missing, verdict == "SAFE", float(score), slope, float(max_h), nearest, relief,
                              margin, unsafe + unsure, verdict, rock)


@dataclass
class DiversionConfig:
    max_divert_m: float = 180.0
    grid_spacing: float = 6.0
    fuel_reserve_kg: float = 25.0
    tilt_max_deg: float = 30.0
    lateral_accel_margin: float = 0.6
    max_touchdown_error: float = 4.0
    w_safety: float = 0.6
    w_distance: float = 0.25
    w_fuel: float = 0.15


class DiversionDecisionEngine(DecisionEngine):
    def __init__(self, cfg: DiversionConfig):
        self.cfg = cfg

    def evaluate(self, candidates: list[CandidateAction], context: dict) -> CandidateAction | None:
        feas = [c for c in candidates if c.feasible]
        if not feas:
            return None
        return max(feas, key=lambda c: c.score)


class DiversionPlanner:
    """Generate -> assess -> check fuel / authority -> predict -> select."""

    def __init__(self, cfg: DiversionConfig, assessor: LandingSiteAssessor, predictor, vehicle: dict):
        self.cfg = cfg
        self.assessor = assessor
        self.predictor = predictor
        self.vehicle = vehicle      # dry_mass, isp, max_thrust
        self.engine = DiversionDecisionEngine(cfg)

    def plan(self, est: dict, current_target: np.ndarray, hmap: PerceivedHazardMap, sigma_h: float,
             gravity: float) -> dict:
        cfg = self.cfg
        p, v = est["p"], est["v"]
        agl = est["agl"]
        fuel = est["fuel"]
        m = self.vehicle["dry_mass"] + fuel
        a_lat_max = gravity * np.tan(np.radians(cfg.tilt_max_deg)) * cfg.lateral_accel_margin
        # 1) candidate generation around the current target within the sensed region
        cands = []
        rng = np.arange(-cfg.max_divert_m, cfg.max_divert_m + 1e-9, cfg.grid_spacing)
        for dx in rng:
            for dy in rng:
                if dx * dx + dy * dy > cfg.max_divert_m ** 2:
                    continue
                cands.append((current_target[0] + dx, current_target[1] + dy))
        assessed = [self.assessor.assess(x, y, hmap, sigma_h) for x, y in cands]
        safe = sorted([a for a in assessed if a.safe], key=lambda a: -a.score)[:25]
        # time-to-go estimate from the nominal prediction (used for authority check)
        nominal = self.predictor.predict(np.r_[p, v], target=np.r_[current_target[:2], 0.0], fuel=fuel, gravity=gravity)
        t_go = max(nominal["time_to_go"], 1.0)
        actions = []
        for a in safe:
            tgt = np.array([a.x, a.y, 0.0])
            d_vec = tgt[:2] - p[:2]
            d = float(np.linalg.norm(d_vec))
            # control authority: accelerate-decelerate manoeuvre in t_go
            v_along = float(v[:2] @ (d_vec / max(d, 1e-6)))
            a_req = 4.0 * abs(d - v_along * t_go / 2.0) / t_go ** 2
            act = CandidateAction(name="divert", params={"x": a.x, "y": a.y})
            act.predicted["a_req"] = a_req
            act.predicted["assessment"] = a.to_dict()
            if a_req > a_lat_max:
                act.feasible = False
                act.reasons.append(f"lateral accel {a_req:.2f} > {a_lat_max:.2f} m/s²")
            else:
                pred = self.predictor.predict(np.r_[p, v], target=np.r_[a.x, a.y, 0.0], fuel=fuel, gravity=gravity)
                err = float(np.hypot(pred["touchdown_point"][0] - a.x, pred["touchdown_point"][1] - a.y))
                act.predicted.update({"touchdown_error": err, "fuel_used": pred["fuel_used"],
                                      "time_to_go": pred["time_to_go"],
                                      "touchdown_velocity": pred["touchdown_velocity"]})
                fuel_margin = fuel - pred["fuel_used"] - cfg.fuel_reserve_kg
                act.predicted["fuel_margin"] = fuel_margin
                if fuel_margin < 0:
                    act.feasible = False; act.reasons.append("insufficient fuel reserve")
                if err > cfg.max_touchdown_error:
                    act.feasible = False; act.reasons.append(f"predicted miss {err:.1f} m")
                act.score = (cfg.w_safety * a.score + cfg.w_distance * (1 - d / cfg.max_divert_m)
                             + cfg.w_fuel * np.clip(fuel_margin / max(fuel, 1), 0, 1))
            actions.append(act)
        chosen = self.engine.evaluate(actions, {})
        return {"candidates_total": len(cands), "candidates_sensed": sum(a.covered for a in assessed),
                "candidates_safe": len([a for a in assessed if a.safe]),
                "evaluated": [{"x": c.params["x"], "y": c.params["y"], "feasible": c.feasible,
                               "score": round(c.score, 3), "reasons": c.reasons,
                               "predicted": {k: v for k, v in c.predicted.items() if k != "assessment"}}
                              for c in actions[:15]],
                "selected": None if chosen is None else {"x": chosen.params["x"], "y": chosen.params["y"],
                                                         "score": chosen.score, "predicted": chosen.predicted},
                "a_lat_max": a_lat_max, "t_go_nominal": t_go}

    def least_bad(self, est: dict, current_target, hmap, sigma_h) -> dict | None:
        """Abort response: best-scoring sensed point within immediately reachable range."""
        p = est["p"]
        best = None
        for dx in np.arange(-40, 41, 4.0):
            for dy in np.arange(-40, 41, 4.0):
                x, y = p[0] + dx, p[1] + dy
                a = self.assessor.assess(x, y, hmap, sigma_h)
                if a.covered and (best is None or a.score > best.score):
                    best = a
        return None if best is None else best.to_dict()
