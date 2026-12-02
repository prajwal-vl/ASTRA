import pybullet as p

from simulation import presets as P
from simulation.rover.mission import RoverConfig, RoverMission


def test_defaults_unchanged():
    c = RoverConfig()
    assert c.gravity == 3.72076 and c.time_scale == 1.0


def test_pragyan_runs_under_lunar_gravity_with_real_time_equivalent():
    module, d = P.build_config_dict("pragyan")
    assert module == "rover" and d["gravity"] == 1.625 and d["time_scale"] == 40.0
    m = RoverMission(RoverConfig.from_dict(d))
    try:
        g = p.getPhysicsEngineParameters(physicsClientId=m.world.cid)["gravityAccelerationZ"]
        assert abs(g + 1.625) < 1e-6
        for _ in range(20):
            m.step()
        fr = m.frame()                                            # telemetry frame (also snapshot["frame"])
        assert fr["time_scale"] == 40.0 and fr["real_time_equivalent_s"] == round(m.t * 40.0, 1)
    finally:
        m.close()
