from autonomy.prediction.reachability import reachable_footprint
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def test_footprint_shrinks_with_time_and_fuel():
    kw = dict(p=[0, 0, 500], v=[4, 0, -20], dry_mass=1100.0, isp=225.0, gravity=3.72, a_lat_max=1.2)
    big = reachable_footprint(fuel=300.0, t_go=40.0, **kw)
    late = reachable_footprint(fuel=300.0, t_go=10.0, **kw)
    dry = reachable_footprint(fuel=20.0, t_go=40.0, **kw)
    assert big["radius"] > late["radius"] > 0
    assert dry["radius"] < big["radius"] and dry["limited_by"] == "fuel"
    assert big["centre"][0] == 80.0                      # coast point p + v t/2


def test_mission_publishes_footprint():
    m = TouchdownMission(TouchdownConfig())
    for _ in range(3000):                               # 30 s: engine lit, 1 Hz updates
        m.step()
    r = m.snapshot()["reachable"]
    assert r is not None and r["radius"] >= 0 and r["t_go"] > 0
