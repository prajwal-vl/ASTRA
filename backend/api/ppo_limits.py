"""Limits for flying the neural network (the "ppo" controller).

The network was trained on ASTRA's default Mars lander and these starting conditions (machine_learning/environments/
touchdown_env.py). Outside them, it can fly only if the guard is set to hand control to PID. That doesn't make it safe.
"""
from __future__ import annotations

import math
from dataclasses import asdict

from simulation.touchdown.environment import PlanetConfig
from simulation.touchdown.lander import LanderParams
from simulation.touchdown.mission import TouchdownConfig

HEIGHT_M = (400.0, 1500.0)
SIDEWAYS_M = 300.0                  # east and north, from the target
SIDEWAYS_MPS = 20.0
DOWN_MPS = (15.0, 45.0)
TILT_DEG = 5.0
WIND_MPS = 6.0


def outside_training(cfg: TouchdownConfig) -> list[str]:
    """Every way this setup differs from the network's training."""
    out = []
    planet = PlanetConfig()
    if cfg.environment != "mars" or any(getattr(cfg.planet, k) != getattr(planet, k) for k in ("gravity", "rho0", "scale_height")):
        out.append("it isn't on standard Mars")
    if asdict(cfg.lander) != asdict(LanderParams()):
        out.append("it isn't ASTRA's default lander")
    if cfg.sensors.overrides:
        out.append("the sensors have been changed")
    x, y, z = cfg.initial_position
    vx, vy, vz = cfg.initial_velocity
    if not HEIGHT_M[0] <= z <= HEIGHT_M[1]:
        out.append(f"start height is {z:g} m (trained for {HEIGHT_M[0]:g}-{HEIGHT_M[1]:g} m)")
    if abs(x - cfg.target[0]) > SIDEWAYS_M or abs(y - cfg.target[1]) > SIDEWAYS_M:
        out.append(f"it starts more than {SIDEWAYS_M:g} m east, west, north or south of the target")
    if abs(vx) > SIDEWAYS_MPS or abs(vy) > SIDEWAYS_MPS or not DOWN_MPS[0] <= -vz <= DOWN_MPS[1]:
        out.append(f"start speed is outside its training range (sideways up to {SIDEWAYS_MPS:g} m/s, down {DOWN_MPS[0]:g}-{DOWN_MPS[1]:g} m/s)")
    if any(abs(a) > TILT_DEG for a in cfg.initial_euler_deg):
        out.append(f"start tilt is more than {TILT_DEG:g} degrees")
    if math.hypot(*cfg.planet.wind[:2]) > WIND_MPS:
        out.append(f"wind is more than {WIND_MPS:g} m/s")
    return out


def check_network(cfg: TouchdownConfig) -> None:
    """Raise ValueError if this mission can't use the neural network."""
    if cfg.controller != "ppo":
        return
    if cfg.ppo_guard not in ("monitor", "fallback"):
        raise ValueError("The neural network's guard can't be turned off.")
    problems = outside_training(cfg)
    if problems and cfg.ppo_guard != "fallback":
        raise ValueError("The neural network can't fly this setup on its own: " + "; ".join(problems)
                         + ". Use PID, or set the guard to hand control to PID.")
