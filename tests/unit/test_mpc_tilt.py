"""MPC plans for the time a lander takes to tilt, and doesn't swing past the angle it asked for."""
import numpy as np
import pytest

from autonomy.control.lander_allocation import AllocationConfig, allocate
from autonomy.control.lander_mpc import LanderMPCConfig, LanderMPCController
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def mission(**over):
    _, d = P.build_config_dict("vikram", {"seed": 1115, "controller": "mpc", "lidar": {"sensor": "lidar"}, **over})
    return TouchdownMission(TouchdownConfig.from_dict(d))


def test_only_used_with_the_new_navigation():
    m = mission()
    assert m.bank_nav and m.controller.cfg.attitude_model and m.controller.cfg.allocation.brake_limit
    old = mission(navigation="ekf")
    assert not old.controller.cfg.attitude_model and not old.controller.cfg.allocation.brake_limit
    assert not mission(controller="pid").controller.cfg.allocation.brake_limit


def test_small_errors_are_handled_exactly_as_before():
    m = mission()
    args = (np.array([0.02, -0.01, 1.7]), np.array([0.01, 0.0, 0.0]), np.array([0.001, 0.0, 0.0]), 950.0, m.cfg.lander)
    a, _ = allocate(*args, AllocationConfig())
    b, _ = allocate(*args, AllocationConfig(brake_limit=True))
    assert np.allclose(a.torque, b.torque)


def swing(brake):
    """Ask for 25 degrees, with Vikram's inertia and torque. Returns the largest angle reached."""
    m = mission()
    L, cfg = m.cfg.lander, AllocationConfig(brake_limit=brake)
    mass, angle, rate, worst = L.wet_mass, 0.0, 0.0, 0.0
    want = np.array([0.0, -np.sin(np.radians(25)), np.cos(np.radians(25))]) * 1.7
    for _ in range(1200):
        c, _ = allocate(want, np.array([angle, 0.0, 0.0]), np.array([rate, 0.0, 0.0]), mass, L, cfg)
        rate += c.torque[0] * L.max_torque[0] / L.inertia_full[0] * 0.01
        angle += rate * 0.01
        worst = max(worst, angle)
    return np.degrees(worst), np.degrees(angle)


def test_turning_stops_at_the_angle():
    (worst, end), (old_worst, _) = swing(True), swing(False)
    assert end == pytest.approx(25.0, abs=0.5) and worst < 27.0 and worst <= old_worst + 0.01


def test_the_plan_includes_the_delay():
    c = LanderMPCController(LanderMPCConfig(attitude_model=True))
    quick = LanderMPCController(LanderMPCConfig())
    c._tau, c._side = 1.0, np.zeros(2)
    U = np.tile([0.5, 0.0, 1.62], (c.cfg.horizon, 1))
    _, slow = c.rollout(np.zeros(3), np.zeros(3), U, 1.62)
    _, fast = quick.rollout(np.zeros(3), np.zeros(3), U, 1.62)
    assert np.allclose(U[:, 0], 0.5)                              # the commands themselves aren't changed
    t = c.cfg.horizon * c.cfg.dt
    assert fast[-1, 0] == pytest.approx(0.5 * t) and slow[-1, 0] == pytest.approx(0.5 * (t - (1 - np.exp(-t))), rel=1e-6)
    m = mission()
    assert 0.8 < m.controller._tilt_time(950.0, m.cfg.lander) < 1.5


def test_less_tilt_is_allowed_near_the_ground():
    m = mission()
    c = m.controller
    c._tau = 1.0
    for agl, limit in ((30.0, 30.0), (4.0, 15.0), (0.5, 6.25)):
        c.reset()
        est = {**m.estimate(), "p": np.array([0.0, 0.0, agl + 1.0]), "v": np.array([0.0, 0.0, -1.0]), "agl": agl, "euler": np.zeros(3), "hover": False}
        c.solve(est, np.array([40.0, 0.0, 0.0]))
        u = c.u_prev
        assert np.degrees(np.arctan2(np.hypot(u[:, 0], u[:, 1]), u[:, 2])).max() <= limit + 0.01

def test_it_keeps_descending_until_real_contact():
    """Near the ground (or just below the estimated ground), it must still ask to go down."""
    for model, slow in ((True, False), (False, True)):
        c = LanderMPCController(LanderMPCConfig(attitude_model=model))
        c._tau = 1.0
        m = mission()
        z, v = 1.3, -0.7
        est = {**m.estimate(), "v": np.array([0.0, 0.0, v]), "euler": np.zeros(3), "hover": False}
        for _ in range(16):                       # 4 s of the same point-mass motion that MPC plans with
            est = {**est, "p": np.array([0.0, 0.0, z]), "v": np.array([0.0, 0.0, v]), "agl": z - 1.0}
            c.solve(est, np.array([0.0, 0.0, 0.0]))
            a = c.u_prev[0, 2] - est["g"]
            z, v = z + v * 0.25 + 0.5 * a * 0.0625, v + a * 0.25
        assert (v > -0.4) == slow, (model, v)


def test_it_stops_moving_sideways_before_the_ground():
    far = np.array([10.0, 0.0, 0.0])
    new, old = LanderMPCController(LanderMPCConfig(attitude_model=True)), LanderMPCController(LanderMPCConfig())
    at = lambda c, h, **k: c.reference(np.array([0.0, 0.0, h]), far, 0.0, **k)[1][0]
    assert np.allclose(at(new, 10.0), at(old, 10.0))                     # unchanged higher up
    assert at(old, 0.0)[0] > 0.9 and at(new, 0.0)[0] == 0.0
    sideways = [at(new, h)[0] for h in (5.0, 3.0, 1.0, 0.0)]
    assert sideways == sorted(sideways, reverse=True)
    still, moving = at(new, 2.0)[2], at(new, 2.0, side_speed=1.0)[2]
    assert still < moving < -0.04                                        # slower, but always going down
    assert np.allclose(at(new, 2.0, hold=True), at(old, 2.0, hold=True))      # hovers are unchanged
