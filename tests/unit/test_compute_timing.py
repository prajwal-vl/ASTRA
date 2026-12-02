from experiments.runners.batch import default_workers
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def test_mission_reports_per_module_timing():
    m = TouchdownMission(TouchdownConfig())
    for _ in range(2500):
        m.step()
    t = m.compute_timing()
    assert {"navigation_updates", "ekf_predict", "control"} <= set(t)
    assert t["control"]["calls"] > 0 and t["ekf_predict"]["mean_ms"] > 0
    assert "compute_timing" in m.snapshot()


def test_default_workers_positive():
    assert default_workers() >= 1
