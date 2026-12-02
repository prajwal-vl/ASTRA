import numpy as np

from autonomy.planning.landing_perception import LidarConfig, PerceivedHazardMap
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
from simulation.touchdown.terrain import Terrain, TerrainConfig


def _scan(cfg):
    terrain = Terrain(TerrainConfig(), np.random.default_rng(1))
    hm = PerceivedHazardMap(cfg)
    p = np.array([0.0, 0.0, 150.0])
    return hm.scan(terrain, p, p, 150.0, np.array([0.0, 0.0]), np.random.default_rng(2))


def test_camera_misses_shadows_and_small_rocks_lidar_does_not():
    lid = _scan(LidarConfig())
    low = _scan(LidarConfig(sensor="camera", sun_elevation_deg=3.0))
    high = _scan(LidarConfig(sensor="camera", sun_elevation_deg=60.0))
    assert lid["sensor"] == "lidar" and "shadowed_fraction" not in lid
    assert low["shadowed_fraction"] > high["shadowed_fraction"] >= 0.0
    assert low["cells"] < lid["cells"]
    assert high["pixel_size_m"] > 0 and high["height_noise_m"] > lid["height_noise_m"]


def test_vikram_with_camera_hazard_sensor_lands():
    m = TouchdownMission(TouchdownConfig.from_dict(P.build_config_dict("vikram")[1]))
    assert m.cfg.lidar.sensor == "camera"
    for _ in range(80000):
        if m.supervisor.terminal:
            break
        m.step()
    assert m.result["outcome"] == "landed", m.result.get("touchdown")
