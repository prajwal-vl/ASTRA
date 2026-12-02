"""Flight settings that a lander preset may change, with fixed limits. Nothing here can weaken a safety check."""
from __future__ import annotations

TUNING_LIMITS: dict[str, tuple[float, float]] = {
    "profile_accel": (0.4, 2.5),        # planned braking [m/s^2]
    "profile_k_low": (0.06, 0.14),      # final descent speed per metre of height [1/s]
    "side_kp": (0.25, 0.9),             # PID, sideways speed
    "side_ki": (0.005, 0.10),
    "down_kp": (0.5, 1.8),              # PID, vertical speed
    "down_ki": (0.02, 0.20),
    "attitude_wn": (1.4, 3.2),          # how quickly it turns [rad/s]
}
DEFAULTS = {"profile_accel": 1.0, "profile_k_low": 0.08, "side_kp": 0.45, "side_ki": 0.04, "down_kp": 0.9, "down_ki": 0.08,
            "attitude_wn": 2.2}


def check_tuning(t) -> None:
    if not isinstance(t, dict):
        raise ValueError("tuning must be an object")
    for k, v in t.items():
        if k not in TUNING_LIMITS:
            raise ValueError(f"unknown setting tuning.{k}")
        lo, hi = TUNING_LIMITS[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError(f"tuning.{k} must be between {lo:g} and {hi:g}")


def apply_tuning(cfg) -> None:
    """Apply a TouchdownConfig's tuning. The descent and turning settings apply to PID and MPC; the gains only to PID."""
    t = cfg.tuning or {}
    for c in (cfg.pid, cfg.mpc):
        c.profile_accel = t.get("profile_accel", c.profile_accel)
        c.profile_k_low = t.get("profile_k_low", c.profile_k_low)
        c.allocation.att_wn = t.get("attitude_wn", c.allocation.att_wn)
    for group, prefix in ((cfg.pid.vel_h, "side"), (cfg.pid.vel_v, "down")):
        for gain in ("kp", "ki"):
            group[gain] = t.get(f"{prefix}_{gain}", group[gain])
