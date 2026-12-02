"""Shared planet profiles used by the lander and the rover.

A profile holds settings that belong to the planet. Mass, thrust, wheels and sensors belong to the vehicle.
`not_simulated` lists effects that ASTRA doesn't model, so the UI can show them.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from simulation.touchdown.environment import MARS_GRAVITY, MARS_RHO0, MARS_SCALE_HEIGHT

MOON_GRAVITY = 1.625            # m/s^2, the value ASTRA already used


@dataclass(frozen=True)
class WorldProfile:
    id: str
    name: str
    version: int
    gravity: float               # m/s^2
    rho0: float                  # surface air density, kg/m^3 (0 = no air)
    scale_height: float          # m, only used when there is air
    min_craters: int             # lander terrain only; 0 keeps the configured value
    lander: tuple[str, ...]
    rover: tuple[str, ...]
    not_simulated: tuple[str, ...]
    sun_elevation_deg: float = 30.0   # default for a camera (assumption). A vehicle's own value comes first.
    sun_azimuth_deg: float = 90.0

    @property
    def airless(self) -> bool:
        return self.rho0 <= 0.0

    def to_dict(self) -> dict:
        return {**asdict(self), "airless": self.airless}


WORLDS: dict[str, WorldProfile] = {
    "mars": WorldProfile(
        id="mars", name="Mars", version=1, gravity=MARS_GRAVITY, rho0=MARS_RHO0, scale_height=MARS_SCALE_HEIGHT,
        min_craters=0,
        lander=("gravity", "thin air and drag", "wind and gusts", "generated terrain", "dust effect on LiDAR",
                "sunlight for cameras"),
        rover=("gravity", "generated Mars-style terrain", "wheel grip by terrain type", "dust effect on sensors"),
        not_simulated=("real landing-site terrain", "temperature", "detailed wheel sinkage"),
    ),
    "moon": WorldProfile(
        id="moon", name="Moon", version=1, gravity=MOON_GRAVITY, rho0=0.0, scale_height=MARS_SCALE_HEIGHT,
        min_craters=40,
        lander=("gravity", "no air, drag or wind", "generated cratered terrain", "sunlight for cameras"),
        rover=("gravity", "no air or wind", "generated cratered Moon-style terrain", "loose soil on crater walls"),
        not_simulated=("detailed Moon soil and wheel sinkage", "real landing-site terrain", "temperature",
                       "shadows cast by distant hills"),
    ),
}


def get_world(world_id: str) -> WorldProfile:
    try:
        return WORLDS[world_id]
    except (KeyError, TypeError) as e:
        raise ValueError(f"unknown world {world_id!r}; use one of {sorted(WORLDS)}") from e


def apply_sunlight(cfg, given: dict) -> None:
    """Use the planet's sunlight for any setting that wasn't given (`given` is the requested "lidar" group)."""
    w = WORLDS.get(cfg.environment)
    if w is None:
        return
    for k in ("sun_elevation_deg", "sun_azimuth_deg"):
        if given.get(k) is None:
            setattr(cfg.lidar, k, getattr(w, k))


def apply_to_lander(cfg) -> None:
    """Apply an airless world to a TouchdownConfig. Mars keeps its configured values, as before."""
    w = WORLDS.get(cfg.environment)
    if cfg.custom_environment or w is None or not w.airless:      # a custom environment sets its own values
        return
    cfg.planet.gravity = w.gravity
    cfg.planet.rho0 = w.rho0
    cfg.planet.wind = [0.0, 0.0, 0.0]
    cfg.planet.gust_std = 0.0
    cfg.terrain.n_craters = max(cfg.terrain.n_craters, w.min_craters)
