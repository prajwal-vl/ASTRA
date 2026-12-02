import pytest

from autonomy.planning.feasibility import preflight
from autonomy.planning.landing_envelope import landing_envelope
from backend.orchestration.session import SimulationSession
from simulation import presets as P
from simulation.touchdown.fault_schedule import ScheduledFault, schedule_conflict
from simulation.touchdown.mission import TouchdownConfig
from simulation.worlds import WORLDS, get_world


def _vikram(height=1500.0, down=30.0, **overrides):
    _, d = P.build_config_dict("vikram", {"initial_position": [0.0, 0.0, height],
                                          "initial_velocity": [0.0, 0.0, -down], **overrides})
    return TouchdownConfig.from_dict(d)


def _check(result, name):
    return next(c for c in result["checks"] if c["name"] == name)


# ---------------------------------------------------------------- worlds
def test_world_defaults_match_the_old_behaviour():
    mars = TouchdownConfig.from_dict({})
    assert (mars.planet.gravity, mars.planet.rho0) == (WORLDS["mars"].gravity, WORLDS["mars"].rho0)
    moon = TouchdownConfig.from_dict({"environment": "moon", "planet": {"gravity": 9.0, "wind": [5.0, 0.0, 0.0]}})
    assert moon.planet.gravity == 1.625 and moon.planet.rho0 == 0.0
    assert moon.planet.wind == [0.0, 0.0, 0.0] and moon.planet.gust_std == 0.0 and moon.terrain.n_craters >= 40
    with pytest.raises(ValueError):
        get_world("pluto")


def test_rover_world_sets_gravity_only_when_it_is_missing():
    pytest.importorskip("pybullet")
    from simulation.rover.mission import RoverConfig
    assert RoverConfig.from_dict({}).gravity == 3.72076
    assert RoverConfig.from_dict({"world": "moon"}).gravity == 1.625
    assert RoverConfig.from_dict({"world": "moon", "gravity": 2.0}).gravity == 2.0


# ---------------------------------------------------------------- preset checks
def test_builtin_presets_pass_their_own_checks():
    for p in P.BUILTIN.values():
        if p["module"] == "rover":
            pytest.importorskip("pybullet")
        module, d = P.build_config_dict(p["id"])
        P.check_config(module, d)
        P.check_world(p, d)


@pytest.mark.parametrize("config, text", [
    ({"lander": {"max_trust": 3000.0}}, "lander.max_trust"),
    ({"made_up": 1}, "made_up"),
    ({"lander": {"dry_mass": "heavy"}}, "lander.dry_mass"),
    ({"lander": {"isp": float("nan")}}, "lander.isp"),
    ({"lander": {"min_throttle": 1.5}}, "lander.min_throttle"),
    ({"lander": {"inertia_full": [100.0, 100.0, 500.0]}}, "inertia_full"),
    ({"initial_velocity": [0.0, 0.0]}, "initial_velocity"),
    ({"pid": {}}, "pid"),
])
def test_bad_lander_settings_are_named(config, text):
    with pytest.raises(ValueError, match=text):
        P.check_config("touchdown", config)


def test_vehicle_cannot_be_applied_on_the_wrong_world():
    for overrides in ({"environment": "mars"}, {"planet": {"gravity": 3.7}}, {"planet": {"wind": [1.0, 0.0, 0.0]}}):
        _, d = P.build_config_dict("vikram", overrides)
        with pytest.raises(ValueError):
            P.check_world(P.BUILTIN["vikram"], d)


# ---------------------------------------------------------------- starting settings
class _Config:
    def __init__(self):
        self.values = {"limit": [1.0]}

    def to_dict(self):
        return self.values


class _Mission:
    def __init__(self):
        self.cfg, self.events, self.t = _Config(), [], 0.0


def test_session_keeps_a_copy_of_the_starting_settings():
    s = SimulationSession("touchdown", _Mission, {}, persist=False)
    s.mission.cfg.values["limit"][0] = 9.0            # guidance can change settings during a run
    assert s.starting_config == {"limit": [1.0]} and s.preset_id is None
    s._new_mission()
    assert s.starting_config == {"limit": [1.0]}


# ---------------------------------------------------------------- stopping check
@pytest.mark.parametrize("height, down", [(1500.0, 100.0), (800.0, 60.0), (300.0, 40.0)])
def test_unavoidable_vikram_crashes_are_red(height, down):
    r = preflight(_vikram(height, down))
    assert r["verdict"] == "impossible" and r["overall"] == "red"
    assert _check(r, "stopping_distance")["status"] == "red"
    assert r["landing_envelope"]["best_case_impact_mps"] > 2.5


def test_safe_start_and_default_mission_are_not_impossible():
    env = landing_envelope(_vikram(1500.0, 30.0))
    assert env["verdict"] != "impossible" and env["best_case_impact_mps"] < 0.5
    assert landing_envelope(TouchdownConfig())["verdict"] != "impossible"


def test_weak_engine_and_empty_tank_are_impossible():
    assert landing_envelope(_vikram(lander={"max_thrust": 400.0}))["verdict"] == "impossible"
    assert landing_envelope(_vikram(lander={"fuel_mass": 0.0}))["verdict"] == "impossible"


def test_limited_fuel_needs_a_late_burn_and_a_brief_stop_is_not_a_landing():
    # Both can stop at once near 3 km, but they still have to get down. A late burn needs about 35 kg of fuel.
    enough = landing_envelope(_vikram(3000.0, 1.0, lander={"fuel_mass": 60.0}))
    assert enough["verdict"] != "impossible" and enough["best_case_impact_mps"] < 0.5
    too_little = landing_envelope(_vikram(3000.0, 1.0, lander={"fuel_mass": 5.0}))
    assert too_little["verdict"] == "impossible"


def test_best_case_is_never_worse_than_a_plain_fall():
    # with no fuel, lower ground only means a longer fall, so the best case must not assume it
    env = landing_envelope(_vikram(100.0, 1.0, lander={"fuel_mass": 0.0}))
    plain_fall = (1.0 + 2.0 * 1.625 * (100.0 - 1.0)) ** 0.5
    assert env["best_case_impact_mps"] <= plain_fall + 0.01


def test_fast_sideways_start_is_risky():
    _, d = P.build_config_dict("vikram", {"initial_position": [0.0, 0.0, 1500.0], "initial_velocity": [150.0, 0.0, -30.0]})
    env = landing_envelope(TouchdownConfig.from_dict(d))
    assert env["verdict"] == "risky" and "sideways" in " ".join(env["reasons"])


# ---------------------------------------------------------------- hazard-sensor checks
def test_preflight_uses_the_selected_hazard_sensor():
    cam, lid = preflight(_vikram()), preflight(_vikram(lidar={"sensor": "lidar"}))
    assert _check(cam, "hazard_sensor_range")["value"] == 2000.0
    assert _check(lid, "hazard_sensor_range")["value"] == 900.0
    assert _check(cam, "hazard_sensor_noise")["status"] == "amber"
    assert _check(lid, "hazard_sensor_noise")["status"] == "green"
    assert _check(cam, "hover_scan_height")["value"] == 800.0


# ---------------------------------------------------------------- fault schedule
def test_schedule_conflicts():
    first = ScheduledFault("altimeter", at=10.0, duration=5.0)
    assert schedule_conflict([first], ScheduledFault("velocimeter", at=12.0)) is None
    assert schedule_conflict([first], ScheduledFault("altimeter", at=12.0))
    assert schedule_conflict([first], ScheduledFault("altimeter", at=15.0))              # touching counts
    assert schedule_conflict([first], ScheduledFault("altimeter", at=20.0)) is None
    assert schedule_conflict([first], ScheduledFault("altimeter", trigger="agl", at=500.0))
    first.state = "cleared"
    assert schedule_conflict([first], ScheduledFault("altimeter", at=12.0)) is None


def test_config_rejects_overlapping_faults():
    with pytest.raises(ValueError, match="overlap"):
        P.check_config("touchdown", {"fault_schedule": [{"channel": "altimeter", "at": 10.0},
                                                        {"channel": "altimeter", "at": 20.0}]})
