"""Phase 1: decisions with fewer sensors, navigation states, EKF uncertainty, responses and fuel (PHASE_1_PLAN.md)."""
import inspect
import json
from collections import deque

import numpy as np
import pytest

from autonomy.estimation.lander_ekf import EKFConfig, LanderEKF
from autonomy.fault_detection import robust_health as RH
from simulation import presets as P
from simulation.touchdown import mission as M
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
from tests.unit.test_robust_health import Feed, _drift

HEIGHT = RH.HEIGHT
RULES = {"robust": True, "ekf_tiebreak": True}


# ------------------------------------------------------------------ sensor decisions (tests 1-6)
@pytest.mark.parametrize("sign", [1.0, -1.0])
@pytest.mark.parametrize("missing, faulty", [(m, f) for m in HEIGHT for f in HEIGHT if f != m])
def test_two_sensors_need_the_comparison_and_the_ekf_to_agree(missing, faulty, sign):
    f = Feed(_drift(faulty, sign)).run(40, lean={faulty: 3.0 * sign}, silent=(missing,))
    assert f.isolated == [faulty]
    wrong_way = Feed(_drift(faulty, sign)).run(40, lean={faulty: -3.0 * sign}, silent=(missing,))
    assert wrong_way.isolated == [] and wrong_way.m.unclear


@pytest.mark.parametrize("missing, faulty", [(m, f) for m in HEIGHT for f in HEIGHT if f != m])
def test_two_sensors_without_the_velocimeter_cannot_identify(missing, faulty):
    f = Feed(_drift(faulty, 1.0))
    f.m.status["velocimeter"] = "ISOLATED"
    f.run(45, lean={faulty: 4.0}, silent=(missing,))
    assert f.isolated == ["velocimeter"]
    ev = [e for e in f.m.events if e["status"] == "CANNOT_IDENTIFY"]
    assert len(ev) == 1 and set(ev[0]["sensors"]) == set(HEIGHT) - {missing}


def test_old_velocimeter_readings_are_not_trusted():
    f = Feed(_drift("altimeter", 1.0)).run(40, lean={"altimeter": 4.0}, silent=("position", "velocimeter"))
    assert f.isolated == [] and f.m.unclear


@pytest.mark.parametrize("last", HEIGHT)
def test_the_last_working_height_sensor_is_never_isolated(last):
    f = Feed(_drift(last, 2.0)).run(30, lean={last: 8.0}, silent=tuple(c for c in HEIGHT if c != last))
    assert f.isolated == [] and f.m.fresh(f.t) == [last]
    assert f.m._isolate(f.t, last, "any rule", True) == []


def test_isolated_and_old_sensors_are_never_evidence():
    f = Feed(_drift("altimeter", 1.0)).run(45)
    assert f.isolated == ["altimeter"]
    f.run(60)                                         # the radar keeps drifting, but nothing may use it
    f.update("velocimeter")
    assert f.isolated == ["altimeter"] and f.m.cross.value == 0.0 and f.m.cross_alt.value == 0.0
    g = Feed().run(5)
    g.m.cross_alt.gp[:] = g.m.cross_laser.gp[:] = 50.0
    g.run(2, silent=("altimeter_laser",))
    assert g.m.cross_alt.value == 0.0 and g.m.cross_laser.value == 0.0


def test_a_disagreement_is_reported_once_then_resolved_and_a_new_one_still_works():
    def bias(s, t):
        return 8.0 if s == "altimeter" and (5 < t < 30 or t > 70) else 0.0
    f = Feed(bias)
    f.m.status["velocimeter"] = "ISOLATED"
    f.run(100, silent=("position",))
    kinds = [e["status"] for e in f.m.events if e["channel"] == "heights"]
    assert kinds == ["CANNOT_IDENTIFY", "RESOLVED", "CANNOT_IDENTIFY"]
    f.run(3, silent=("position", "altimeter"))        # a missing sensor also ends it
    assert f.m.events[-1]["status"] == "RESOLVED" and "stopped reporting" in f.m.events[-1]["confirmed_by"]
    assert f.m.cross_alt.value <= RH.CUSUM_CAP * f.m.cfg.h_cross


def test_states_keep_every_active_problem_in_order():
    f = Feed().run(2)
    assert f.m.nav_state() == "normal" and f.m.problems() == []
    f.m.status["altimeter"] = "ISOLATED"
    assert f.m.problems() == ["reduced"]
    f.m.status["velocimeter"] = "ISOLATED"
    assert f.m.problems() == ["speed_lost", "reduced"]
    f.m.unclear = True
    assert f.m.problems() == ["heights_unclear", "speed_lost", "reduced"]
    f.m.status["position"] = "ISOLATED"
    assert f.m.nav_state() == "sideways_lost"
    assert f.m.problems() == ["sideways_lost", "heights_unclear", "speed_lost", "reduced"]
    json.dumps(f.m.snapshot(), allow_nan=False)


# ------------------------------------------------------------------ EKF uncertainty (test 7)
def _ekf():
    class Flat:
        def height(self, x, y): return 0.0
        def gradient(self, x, y): return 0.0, 0.0
    e = LanderEKF(EKFConfig(), np.array([0, 0, 500.0] + [0] * 9, float), 1.625, dem=Flat())
    e.P[0, 2] = e.P[2, 0] = 200.0                     # sideways and height errors are linked
    return e


def test_ekf_uncertainty_is_exact_not_repeated_and_keeps_sideways_trn():
    for call in (lambda e: e.update_altimeter([505.0]), lambda e: e.update_position(np.array([5.0, 5.0, 505.0]), delay=0.1)):
        a, b = _ekf(), _ekf()
        b.noise_scale = {"altimeter": 1.0, "position": 1.0}
        call(a), call(b)
        assert np.array_equal(a.x, b.x) and np.array_equal(a.P, b.P)
    base = _ekf()
    base.update_altimeter([505.0], dry=True)
    s0 = base.last_innovation["altimeter"]["S_diag"][0]
    e = _ekf()
    e.noise_scale = {"altimeter": 2.0}
    for _ in range(3):
        e.update_altimeter([505.0], dry=True)
        assert e.last_innovation["altimeter"]["S_diag"][0] - s0 == pytest.approx(3.0 * (1.0 + 0.002 * 505.0) ** 2)
    t, u = _ekf(), _ekf()
    u.noise_scale = {"position": 2.0}
    for k in (t, u):
        k.update_position(np.array([5.0, 5.0, 505.0]), dry=True)
    st, su = (np.array(k.last_innovation["position"]["S_diag"]) for k in (t, u))
    assert np.allclose(st[:2], su[:2]) and su[2] - st[2] == pytest.approx(3.0 * 36.0)
    t.update_position(np.array([5.0, 5.0, 505.0]))
    u.update_position(np.array([5.0, 5.0, 505.0]))
    assert abs(u.x[1] - t.x[1]) < 1e-6 and u.x[1] > 4.0       # the independent sideways axis is unchanged
    assert u.P[2, 2] > t.P[2, 2] and np.linalg.eigvalsh(u.P).min() > 0


# ------------------------------------------------------------------ responses (tests 8-12)
def _mission(**over):
    # these responses were written for the old filter; test_navigation_bank.py covers the new navigation
    _, d = P.build_config_dict("vikram", {"seed": 401, "navigation": "ekf", "lidar": {"sensor": "lidar"}, "health_rules": dict(RULES), **over})
    m = TouchdownMission(TouchdownConfig.from_dict(d))
    m.t = 50.0
    if m.cfg.health_rules.robust:
        m.health.t = m.t
        m.health.seen.update({ch: m.t for ch in (*HEIGHT, "velocimeter")})
    return m


def _later(m, seconds):
    m.t += seconds
    m.health.seen.update({ch: m.t for ch in (*HEIGHT, "velocimeter")})


def _respond(m, *isolated, fuel=5.0):
    if fuel is not None:
        m._fuel_needed = lambda est, k_low, hover_scale, hovers: fuel
    for ch in isolated:
        m.health.status[ch] = "ISOLATED"
    est = m.estimate()
    m._update_navigation_response(est)
    return est, m._caution_settings()


def _dispute(m, **heights):
    """Make these sensors disagree, with these heights above ground now."""
    m.health.unclear, m.health.unclear_sensors = True, list(heights)
    ground = m.dem.height(m.ekf.x[0], m.ekf.x[1])
    m._height_log = {ch: deque([(m.t, h + ground)] * 5) for ch, h in heights.items()}


SITE = {"uncertainty_k": 3.0, "max_slope_deg": 10.0}


def test_height_sensor_lost_is_one_step_that_never_multiplies():
    m = _mission()
    base = dict(m._nav_base)
    _, s = _respond(m, "altimeter")
    want = {"k_low": base["k_low"] * 0.6, "hover_scale": 1.5, "max_rock_height": pytest.approx(base["max_rock_height"] * 0.8), **SITE}
    assert s == want
    _later(m, 5.0)
    _, s = _respond(m, "altimeter_laser")
    assert s == want and [a["channel"] for a in m.guidance_adaptations] == ["altimeter", "altimeter, altimeter_laser"]
    assert all(a["reason"] and a["fuel"]["fits"] for a in m.guidance_adaptations)


def test_speed_loss_never_slows_or_hovers_longer():
    for lost in (("velocimeter",), ("velocimeter", "altimeter"), ("velocimeter", "position")):
        m = _mission()
        _, s = _respond(m, *lost)
        assert s["k_low"] == m._nav_base["k_low"] and s["hover_scale"] == 1.0
        assert s["uncertainty_k"] == 3.0 and s["max_slope_deg"] == 10.0
    m = _mission()
    _respond(m, "altimeter")
    _, s = _respond(m, "velocimeter")                 # an earlier slow-down is removed
    assert s["k_low"] == m._nav_base["k_low"] and s["hover_scale"] == 1.0


def test_unclear_height_lowers_trust_once_and_normal_restores_everything():
    m = _mission()
    base = dict(m._nav_base)
    _dispute(m, altimeter=900.0, position=950.0)
    _, s = _respond(m)
    assert s["k_low"] == base["k_low"] * 0.6 and m.ekf.noise_scale == {"altimeter": 2.0, "position": 2.0}
    _later(m, 3.0)
    _respond(m)
    assert m.ekf.noise_scale == {"altimeter": 2.0, "position": 2.0} and len(m.guidance_adaptations) == 1
    m.health.unclear, m.health.unclear_sensors = False, []
    _, s = _respond(m)
    assert s == base and m.ekf.noise_scale == {} and m.navigation_status()["state"] == "normal"


@pytest.mark.parametrize("low, used", [(120.0, 120.0), (-40.0, 0.0)])
def test_unclear_height_near_landing_brakes_for_the_lower_one_only(low, used):
    m = _mission()
    m.hovering, m._hover_key, m._hover_stage = True, (0.0, 0.0), 1
    _dispute(m, altimeter=low, altimeter_laser=400.0)
    phase = m.supervisor.phase
    est, _ = _respond(m)
    assert m._skip_hover() and not m.hovering and ((0.0, 0.0), 1) in m._hovered
    guided, target = m._navigation_guidance(est)
    assert guided["agl"] == pytest.approx(used, abs=1e-6) and est["agl"] > 400.0
    assert np.array_equal(target[:2], m.target[:2]) and target[2] == pytest.approx(est["p"][2] - used)
    # a wrong low height isn't a landing: the phase, engine and result don't change
    assert m.supervisor.phase == phase and m.supervisor.engine_enabled and m.result is None
    cmd, _ = m.controller.compute(guided, target, 0.05, m.cfg.lander)
    assert cmd.throttle > 0.0


def test_one_bad_reading_and_old_readings_do_not_set_the_height():
    m = _mission()
    _dispute(m, altimeter=200.0, altimeter_laser=400.0)
    t, alt = m._height_log["altimeter"][0]
    m._height_log["altimeter"][2] = (t, alt - 190.0)
    assert m._disputed_heights(m.estimate())["altimeter"] == pytest.approx(200.0)
    m.health.seen["altimeter"] = m.t - 5.0
    assert "altimeter" not in m._disputed_heights(m.estimate())


def test_height_log_uses_leg_height_terrain_and_sensor_time():
    m = _mission()
    ground, leg = m.dem.height(m.ekf.x[0], m.ekf.x[1]), m.cfg.lander.leg_height
    m._log_height("altimeter", np.array([300.0 + leg]))
    m._log_height("position", np.array([0.0, 0.0, 640.0 + leg]))
    assert m._height_log["altimeter"][-1] == pytest.approx((m.t, 300.0 + ground))
    assert m._height_log["position"][-1] == pytest.approx((m.t - m.sensors.channels["position"].spec.delay_s, 640.0))


def test_sideways_loss_stops_chasing_hovering_and_site_changes_but_reports_hazards():
    m = _mission()
    m.hovering, m._hover_key, m._hover_stage = True, (0.0, 0.0), 0
    m.controller.pid_h.i[:] = 3.0
    est, _ = _respond(m, "velocimeter", "position")
    assert m._skip_hover() and not m.hovering
    _, target = m._navigation_guidance(est)
    assert np.allclose(target[:2], est["p"][:2]) and np.all(m.controller.pid_h.i == 0.0)
    v = M.desired_velocity(est["p"], target, 60.0, k_low=0.08)
    assert np.allclose(v[:2], 0.0) and v[2] == pytest.approx(M.desired_velocity(target, target, 60.0, k_low=0.08)[2])

    # a hazard at the landing site: no site change, reported once
    m.supervisor.phase = M.Ph.SITE_ASSESSMENT
    m.ekf.x[2] = m.dem.height(m.ekf.x[0], m.ekf.x[1]) + 101.0
    unsafe = type("A", (), {"verdict": None, "safe": False, "covered": True, "to_dict": lambda self: {"safe": False, "covered": True}})()
    m.assessor.assess = lambda *a: unsafe
    before = m.target.copy()
    m._perception_step()
    m._perception_step()
    assert m.diversions == 0 and np.array_equal(m.target, before)
    assert m.navigation_status()["no_safe_option"] == ["hazard"]
    assert sum("NO SAFE OPTION" in e["message"] for e in m.events) == 1


def test_problems_combine_safely():
    m = _mission()
    _dispute(m, altimeter=100.0, altimeter_laser=300.0)
    est, s = _respond(m, "velocimeter", "position")
    assert s["k_low"] == m._nav_base["k_low"] and s["hover_scale"] == 1.0
    guided, target = m._navigation_guidance(est)
    assert guided["agl"] == pytest.approx(100.0, abs=1e-6) and np.allclose(target[:2], est["p"][:2])


def test_last_8_m_hold_needs_a_safe_checked_area():
    m = _mission()
    est, _ = _respond(m, "velocimeter")
    m.ekf.P[0, 0] = m.ekf.P[1, 1] = 0.5               # about 1 m of sideways uncertainty
    m.site_status = {"safe": True, "covered": True, "margin_m": 3.0}

    def at(offset, agl):
        return {**est, "agl": agl, "p": np.array([m.target[0] + offset, m.target[1], 0.0])}
    assert not m._hold_sideways(at(1.0, 9.0))
    assert not m._hold_sideways(at(1.9, 7.0))         # too close to the limit to start
    assert m._hold_sideways(at(1.5, 7.0))
    assert m._hold_sideways(at(1.9, 5.0))             # already holding: no switching back and forth
    assert not m._hold_sideways(at(2.5, 4.0))         # outside the margin after uncertainty
    assert m._hold_sideways(at(1.0, 4.0))
    _, target = m._navigation_guidance(at(1.0, 4.0))
    assert target[0] == pytest.approx(m.target[0] + 1.0)
    m.site_status = {"safe": False, "covered": True, "margin_m": 3.0}      # a new hazard ends the hold
    assert not m._hold_sideways(at(1.0, 4.0))


def test_slow_descent_stops_if_the_speed_sensor_is_in_doubt_and_missing_sensors_are_recorded():
    m = _mission()
    _respond(m, "altimeter")
    _later(m, 5.0)
    m.health.seen["velocimeter"] = m.t - 2.0
    _, s = _respond(m)
    assert s["k_low"] == m._nav_base["k_low"] and s["uncertainty_k"] == 3.0
    _respond(m)
    assert m.navigation_status()["missing"] == ["velocimeter"]
    assert sum("stopped reporting" in e["message"] for e in m.events) == 1


def test_height_checks_continue_when_sideways_uncertainty_grows():
    for robust, checked in ((True, True), (False, False)):
        m = _mission(health_rules={"robust": robust})
        m.ekf.P[0, 0] = m.ekf.P[1, 1] = 1.0
        z = type("R", (), {"channel": "altimeter", "value": np.array([m.estimate()["agl"]])})()
        m._nav_update(z)
        m.ekf.P[0, 0] = m.ekf.P[1, 1] = 400.0             # 28 m: above the 12 m start limit
        n = m.health._n["altimeter"]
        m._nav_update(z)
        assert (m.health._n["altimeter"] == n + 1) is checked


def test_a_third_sensor_joins_the_same_disagreement():
    f = Feed().run(5)
    f.m.unclear, f.m.unclear_sensors = True, ["altimeter", "altimeter_laser"]
    f.m.cross_alt.gp[:] = f.m.cross.gp[:] = 50.0
    assert f.m._track_unclear(f.t) == [] and f.m.unclear_sensors == list(HEIGHT)


# ------------------------------------------------------------------ fuel (test 11)
def test_fuel_limits_never_weaken_site_rules_and_do_not_switch_back():
    m = _mission()
    m._fuel_needed = lambda est, k, scale, hovers: 500.0 if scale > 1.0 else 5.0
    _, s = _respond(m, "altimeter", fuel=None)
    assert s["k_low"] == m._nav_base["k_low"] and s["uncertainty_k"] == 3.0 and s["max_slope_deg"] == 10.0
    assert m._nav_fuel["fits"] and m.navigation_status()["no_safe_option"] == []
    m._fuel_needed = lambda *a: 5.0
    _later(m, 10.0)
    m.hovering = True                                 # a new hover starts: check again, but don't switch back
    _, s = _respond(m, fuel=None)
    assert s["k_low"] == m._nav_base["k_low"]

    m = _mission()
    _, s = _respond(m, "altimeter", fuel=float("inf"))
    assert s["uncertainty_k"] == 3.0 and m.navigation_status()["no_safe_option"] == ["fuel"]
    assert m._nav_fuel["needed_kg"] is None
    json.dumps(m.navigation_status(), allow_nan=False)


def test_fuel_includes_each_hover_once():
    m = _mission()
    est = {**m.estimate(), "agl": 1000.0}
    stages = [s["duration"] for s in m.hover_stages()]
    assert m._hover_seconds_left(est, 1.0) == sum(stages)
    assert m._hover_seconds_left(est, 1.5) == 1.5 * sum(stages)
    assert m._hover_seconds_left({**est, "agl": 790.0}, 1.0) == sum(stages)      # can still start just below its height
    assert m._hover_seconds_left({**est, "agl": 760.0}, 1.0) == stages[1]
    key = (round(float(m.target[0]), 1), round(float(m.target[1]), 1))
    m.hovering, m._hover_key, m._hover_stage, m._hover_t0 = True, key, 0, m.t - 5.0
    assert m._hover_seconds_left({**est, "agl": 803.0}, 1.0) == stages[0] - 5.0 + stages[1]
    m.hovering = False
    m._hovered.add((key, 0))
    assert m._hover_seconds_left({**est, "agl": 803.0}, 1.0) == stages[1]
    with_hover = m._fuel_needed(est, 0.08, 1.0, True)
    without = m._fuel_needed(est, 0.08, 1.0, False)
    assert with_hover - without == pytest.approx(est["mass"] * m.g * stages[1] / (m.cfg.lander.isp * M.G0))


def test_fuel_covers_landings_over_200_seconds_low_fuel_and_wide_disputes():
    m = _mission()
    ground = m.dem.height(*m.target[:2])
    est = {**m.estimate(), "agl": 600.0, "p": np.array([m.target[0], m.target[1], ground + 600.0]), "v": np.array([0.0, 0.0, -10.0])}
    short = m.predictor
    short.k_low = 0.01
    cut = short.predict(np.r_[est["p"], est["v"]], horizon_s=200.0, target=m.target, fuel=est["fuel"], gravity=m.g)
    full = m._fuel_needed(est, 0.01, 1.0, False)
    assert cut["time_to_go"] >= 200.0 and full > cut["fuel_used"] and np.isfinite(full)
    assert m.predictor.k_low == 0.01                  # restored
    assert m._fuel_needed({**est, "fuel": 3.0}, 0.08, 1.0, False) == float("inf")
    normal = m._fuel_needed(est, 0.08, 1.0, False)
    _dispute(m, altimeter=580.0, altimeter_laser=610.0)
    assert m._fuel_needed(est, 0.08, 1.0, False) > normal


# ------------------------------------------------------------------ safety of the old behaviour (tests 13-15)
def test_new_code_uses_only_onboard_data():
    names = ["_log_height", "_disputed_heights", "_hover_seconds_left", "_fuel_needed", "_report_no_safe",
             "_update_navigation_response", "_skip_hover", "_hold_sideways", "_navigation_guidance", "_compare_heights"]
    for n in names:
        src = inspect.getsource(getattr(TouchdownMission, n))
        for bad in ("self.lander", "_agl_true", "self.terrain", "sensors.drift", "self.faults"):
            assert bad not in src, (n, bad)


@pytest.mark.parametrize("over", [{}, {"health_aware_guidance": True}, {"health_rules": {"robust": True}},
                                  {"health_rules": {"robust": True}, "health_aware_guidance": True, "controller": "ppo"}])
def test_responses_are_off_unless_both_settings_are_on_for_pid_or_mpc(over):
    if over.get("controller") == "ppo":
        src = inspect.getsource(TouchdownMission.__init__)
        # PPO needs a trained model, so check the rules: it never uses the bank or these responses
        assert "self.health is not None and self.classic" in src and "cfg.health_rules.robust and cfg.health_aware_guidance" in src
        assert 'self.bank_nav = cfg.navigation == "bank" and cfg.controller != "ppo" and not fast' in src
        return
    m = TouchdownMission(TouchdownConfig.from_dict(over))
    assert not m._nav_rules and m.snapshot()["navigation"] is None and m.ekf.noise_scale == {}


def test_mpc_gets_the_same_height_target_and_settings():
    m = _mission(controller="mpc")
    base = m.controller.cfg.profile_k_low
    _, s = _respond(m, "altimeter")
    assert m._nav_rules and m.controller.cfg.profile_k_low == s["k_low"] == base * 0.6
    _dispute(m, altimeter_laser=90.0, position=200.0)
    est, _ = _respond(m)
    guided, _ = m._navigation_guidance(est)
    assert guided["agl"] == pytest.approx(90.0, abs=1e-6)


def test_the_same_seed_gives_the_same_decisions_with_several_problems():
    def run():
        _, d = P.build_config_dict("vikram", {"seed": 402, "navigation": "ekf", "lidar": {"sensor": "lidar"}, "health_rules": dict(RULES), "fault_schedule": [
            {"channel": "velocimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 0.05},
            {"channel": "altimeter", "kind": "drift", "trigger": "time", "at": 45.0, "value": 1.0}]})
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        while m.t < 75.0 and not m.supervisor.terminal:
            m.step()
        json.dumps(m.snapshot()["navigation"], allow_nan=False)
        decisions = [(e["t"], e["channel"], e["status"]) for e in m.health.events]
        return decisions, [(a["t"], a["reason"]) for a in m.guidance_adaptations], m.lander.x.tolist()
    first = run()
    assert first == run() and {"velocimeter"} <= {d[1] for d in first[0] if d[2] == "ISOLATED"}
