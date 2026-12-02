"""Smaller fixes: SQLite status and each planet's sunlight."""
import dataclasses

from backend.database import session
from simulation import worlds
from simulation.touchdown.mission import TouchdownConfig


def test_sqlite_status(tmp_path, monkeypatch):
    for name in ("_engine", "_Session"):
        monkeypatch.setattr(session, name, None)
    session.init_engine(f"sqlite:///{tmp_path / 'a.db'}")
    s = session.db_status()
    assert s["connected"] and s["server"].startswith("SQLite 3") and s["migration"] is None


def test_each_planet_has_its_own_sunlight(monkeypatch):
    moon = dataclasses.replace(worlds.WORLDS["moon"], sun_elevation_deg=12.0)
    monkeypatch.setitem(worlds.WORLDS, "moon", moon)
    sun = lambda **d: TouchdownConfig.from_dict(d).lidar.sun_elevation_deg
    assert sun(environment="moon") == 12.0 and sun(environment="mars") == 30.0
    assert sun(environment="moon", lidar={"sun_elevation_deg": 5.0}) == 5.0      # the vehicle's value comes first
    saved = TouchdownConfig.from_dict({"environment": "moon", "lidar": {"sun_elevation_deg": 5.0}}).to_dict()
    assert TouchdownConfig.from_dict(saved).lidar.sun_elevation_deg == 5.0
