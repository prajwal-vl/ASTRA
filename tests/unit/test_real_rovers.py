"""Real rover sizes, power, Moon ground, clearances, sloping ground and backing out. Terrains 1-3 only."""
import numpy as np
import pytest

pytest.importorskip("pybullet")

from autonomy.planning.rover_perception import RoverPerceivedMap, center_of  # noqa: E402
from simulation import presets as P  # noqa: E402
from simulation.rover.mission import RoverConfig, RoverMission  # noqa: E402
from simulation.rover.power import Battery, BatteryConfig  # noqa: E402
from simulation.rover.terrain import generate  # noqa: E402
from simulation.rover.urdf import RoverGeometry  # noqa: E402


def mission(pid, **over):
    _, d = P.build_config_dict(pid, {"seed": 1101, "terrain": 1, **over})
    P.check_config("rover", d)
    return RoverMission(RoverConfig.from_dict(d)), d


@pytest.mark.parametrize("pid,size", [("pragyan", (0.917, 0.75)), ("perseverance", (3.0, 2.7))])
def test_physics_uses_the_real_size_and_mass(pid, size):
    m, d = mission(pid)
    try:
        g, v = m.geom, d["vehicle"]
        assert g.total_mass == pytest.approx(d["rover_mass"])
        assert 1.12 * g.length_scale + 2 * g.wheel_radius == pytest.approx(size[0]) and 2 * g.half_width == pytest.approx(size[1])
        assert g.corner_reach == pytest.approx(np.hypot(*size) / 2)
        assert m.pp.cfg.wheel_radius == v["wheel_radius"] and m.terrain.climb_height == v["climb_height"]
        pos, _, _, _ = m.world.base_state()
        height = pos[2] - m.terrain.height(pos[0], pos[1])
        assert height == pytest.approx(v["wheel_to_body"] + v["wheel_radius"], abs=0.03)      # it stands on its wheels
        assert (m.world.wheel_contact_normals() > 0).sum() >= 4
        _, _, normal = m._costmap()
        _, _, narrow = m._costmap(tight=True)
        assert normal["inflation_cells"] >= g.corner_reach and narrow["inflation_cells"] >= g.half_width
        info = m.scene()
        assert info["vehicle"]["real_size"] and info["world"] == ("moon" if pid == "pragyan" else "mars")
    finally:
        m.close()


def test_reopening_a_saved_mission_gives_the_same_rover():
    m, _ = mission("perseverance")
    again = RoverMission(RoverConfig.from_dict(m.cfg.to_dict()))
    try:
        assert again.sensors.cfg == m.sensors.cfg and again.supervisor.cfg == m.supervisor.cfg
        assert again.supervisor.cfg.collision_stop_m > again.cfg.safety.collision_stop_m
        assert again.supervisor.cfg.max_tilt_deg == RoverConfig().safety.max_tilt_deg      # safety limits aren't weakened
    finally:
        m.close()
        again.close()


def test_default_rover_keeps_its_own_behaviour():
    m = RoverMission(RoverConfig.from_dict({"seed": 7, "terrain": 1}))
    try:
        assert m.geom == RoverGeometry() and not m.map.sloped_ground and m.map.step_m == 0.20
        assert m.battery.cfg.capacity_wh == 20.0 and m.battery.cfg.source_w == 0.0 and m.battery.cfg.copper_loss_k == 0.004
        assert m.ekf.q[0] == 0.01 and m.sensors.cfg.lidar_tilts_deg == (-3.0, -8.0, -18.0, -32.0)
    finally:
        m.close()


def test_power_source_charges_the_battery_up_to_full():
    def after(source, soc=0.5, seconds=3600):
        b = Battery(BatteryConfig(capacity_wh=100.0, initial_soc=soc, source_w=source))
        for _ in range(seconds):
            b.step(np.zeros(6), np.zeros(6), 1.0)
        return b
    assert after(0.0).soc == pytest.approx(0.5 - 0.22) and after(22.0).soc == pytest.approx(0.5)
    assert after(50.0).soc == pytest.approx(0.5 + 0.28) and after(50.0, 0.95).soc == 1.0
    assert after(50.0).energy_used_wh == pytest.approx(22.0) and after(50.0).current < 0


def test_moon_ground():
    for variant in (1, 2, 3):
        a, b, mars = generate(variant, "moon"), generate(variant, "moon"), generate(variant)
        assert np.array_equal(a.heights, b.heights) and not np.array_equal(a.heights, mars.heights)
        assert a.world == "moon" and mars.world == "mars" and len(a.craters) >= 5
        assert set(np.unique(a.classes)) <= {1, 2}                        # soil only: no bedrock
        assert (a.start, a.target) == (mars.start, mars.target)


def scan(ground, sloped, cells=range(-3, 4), rocks=()):
    pm = RoverPerceivedMap(np.zeros((60, 60)), sloped_ground=sloped)
    pts = [(i + 0.5 + dx, j + 0.5 + dy) for i in cells for j in range(-3, 4) for dx in (-.3, 0, .3) for dy in (-.3, 0, .3)]
    body = [(x, y, ground(x, y)) for x, y in pts] + [(x + dx, y, ground(x, y) + h) for x, y, h in rocks for dx in (-.1, 0, .1)]
    for _ in range(3):
        pm.integrate_lidar(0.0, np.array(body), np.array([0.0, 0.0, 0.0, 0.0]), (0.0, 0.0))
    return {center_of(*c) for c in np.argwhere(pm.obstacle) if max(abs(center_of(*c)[0]), abs(center_of(*c)[1])) < 2}


def test_slopes_are_not_rocks_but_steep_ground_and_rocks_are_obstacles():
    def slope(deg):
        return lambda x, y: float(np.tan(np.radians(deg)) * x)
    assert scan(slope(18), True) == set() and len(scan(slope(32), True)) > 8
    rock = [(0.5, 0.5, 0.6)]
    assert scan(slope(0), True, rocks=rock) == {(0.5, 0.5)} and (0.5, 0.5) in scan(slope(15), True, rocks=rock)
    # if the scanned ground is only on one side, it isn't enough to fit a surface
    assert scan(slope(18), True, cells=range(0, 1)) == set()


def test_rover_backs_out_along_its_own_tracks():
    m, _ = mission("pragyan")
    try:
        for _ in range(25 * 120):
            m.step()
        tracks = list(m._tracks)
        assert len(tracks) > 8
        start = m.world.base_state()[0][:2]
        m.path, m.no_path_since = {"found": False, "path": [], "cells": []}, m.t - 5.0
        m._update_back_up()
        assert m._back and m.back_ups == 1 and all(p in tracks for p in m._back)
        goal = m._back[-1]
        before = np.hypot(*(np.array(goal) - start))
        while m._back and not m.terminal:
            m.step()
            if m._back and m.ctrl_info.get("reverse"):
                assert m.wheel_cmd.mean() <= 0.0
        end = m.world.base_state()[0][:2]
        assert np.hypot(*(np.array(goal) - end)) < min(before, 1.2)       # it got there by reversing
        assert any("backing out" in e["message"] for e in m.events) and m.collisions == 0
    finally:
        m.close()


@pytest.mark.parametrize("change,text", [({"wheel_to_body": 0.01, "wheel_radius": 0.05, "climb_height": 0.05}, "touch the ground"),
                                         ({"climb_height": 0.5}, "climb_height"), ({"width": 0.2}, "width"), ({"length": 0.3}, "length"),
                                         ({"extra": 1}, "extra"), ({"length": float("nan")}, "length"), ({"chassis": [1, 2]}, "chassis")])
def test_impossible_rovers_are_refused(change, text):
    _, d = P.build_config_dict("pragyan", {})
    d["vehicle"] = {**d["vehicle"], **change}
    with pytest.raises(ValueError, match=text):
        P.check_config("rover", d)
    del d["vehicle"]["width"]
    with pytest.raises(ValueError):
        P.check_config("rover", d)


def test_the_safety_edge_allows_only_slow_movement_back_inside():
    m, _ = mission("perseverance")
    try:
        c = m.supervisor.cfg
        limit = c.geofence_half_m - c.geofence_margin_m
        edge = c.geofence_half_m - m.geom.corner_reach - 0.1
        assert limit < edge < c.geofence_half_m
        at = lambda x: {"x": x, "y": 0.0}
        m.path, m.pp.idx = {"found": True, "path": [(limit - 3.0, 0.0)] * 3}, 0
        assert m._heading_inside(at((limit + edge) / 2)) and not m._heading_inside(at(limit - 1)) and not m._heading_inside(at(edge + 0.1))
        m.path = {"found": True, "path": [(c.geofence_half_m, 0.0)] * 3}
        assert not m._heading_inside(at((limit + edge) / 2))              # never further out
        m.path = {"found": False, "path": []}
        assert not m._heading_inside(at((limit + edge) / 2))
        m._back = [(limit - 2.0, 0.0)]
        assert m._heading_inside(at(-(limit + edge) / 2))
        m.cfg.vehicle = None                                              # the default rover keeps its own rule
        assert not m._heading_inside(at((limit + edge) / 2))
    finally:
        m.close()


def test_corner_steering_turns_without_sliding():
    m, _ = mission("perseverance", terrain=3)
    other, _ = mission("pragyan")
    try:
        assert m.geom.steered and len(m.world.steer) == 4 and not other.geom.steered and not other.world.steer
        assert m.geom.total_mass == pytest.approx(1025.0)
        # a forward arc and a turn on the spot: no wheel may be asked to move sideways
        for v, w in ((0.4, 0.0), (0.3, 0.1), (-0.3, 0.1), (0.0, 0.2), (0.0, -0.2)):
            for _ in range(400):
                speeds = m._steer(v, w)
                m.world.set_wheels(np.zeros(6), np.full(6, m.cfg.wheel_torque))
                m.world.step()
            a = m.world.steering()
            for k, (x, y) in enumerate(m.geom.wheel_xy()):
                want = np.array([v - w * y, w * x])
                got = speeds[k] * m.geom.wheel_radius * np.array([np.cos(a[k]), np.sin(a[k])])
                if k in m.world.steer:
                    assert np.allclose(got, want, atol=0.03), (v, w, k)
        # a full turn on the spot on a sandy slope
        start, _, _, _ = m.world.base_state()
        heading, total = None, 0.0
        for i in range(int(2 * np.pi / 0.2 * 120) + 600):
            if i % 12 == 0:
                m.world.set_wheels(m._steer(0.0, 0.2), np.full(6, m.cfg.wheel_torque))
                m.world.set_wheel_friction(np.full(6, 0.45))
            m.world.step()
            x, y, z, w = m.world.base_state()[1]
            yaw = np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
            total += 0.0 if heading is None else (yaw - heading + np.pi) % (2 * np.pi) - np.pi
            heading = yaw
        end, _, _, _ = m.world.base_state()
        assert total > 4.5 and np.hypot(*(end - start)[:2]) < 1.0, (total, np.hypot(*(end - start)[:2]))
    finally:
        m.close()
        other.close()
