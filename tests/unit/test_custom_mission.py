"""Custom missions: environments, spacecraft, sensor choices, faults, and saving and importing the JSON file."""
import copy
import json

import pytest

from autonomy.planning.feasibility import preflight
from simulation import custom_mission as M
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def mission(pid="vikram", **sections):
    doc = M.from_preset(P.BUILTIN[pid])
    for k, v in sections.items():
        doc[k] = {**doc[k], **v} if isinstance(v, dict) else v
    return doc


def paths(doc):
    return {p["path"] for p in M.check(doc)["problems"]}


def config(doc):
    r = M.check(doc)
    assert r["problems"] == []
    return TouchdownConfig.from_dict(copy.deepcopy(r["preset"]["config"]))


# ------------------------------------------------------------------ environments
def test_custom_values_reach_the_mission_and_survive_a_reload():
    env = {"gravity": 2.4, "wind": [0.0, 0.0], "craters": 5, "rocks_per_km2": 100.0, "slope_deg": 3.0, "sun_elevation_deg": 45.0}
    c = config(mission(environment=env))
    for again in (c, TouchdownConfig.from_dict(json.loads(json.dumps(c.to_dict())))):
        assert (again.planet.gravity, again.terrain.n_craters, again.terrain.regional_slope_deg) == (2.4, 5, 3.0)
        assert (again.terrain.rock_density_per_km2, again.lidar.sun_elevation_deg) == (100.0, 45.0)
    assert TouchdownMission(c).g == 2.4
    assert TouchdownConfig.from_dict({"environment": "moon", "planet": {"gravity": 9}}).planet.gravity == 1.625   # unchanged


def test_impossible_environments_are_blocked():
    bad = mission(environment={"gravity": -1.0, "wind": [3.0, 0.0], "craters": 2.5, "slope_deg": 80.0})
    assert paths(bad) == {"environment.gravity", "environment.wind", "environment.craters", "environment.slope_deg"}
    assert "environment.wind" in paths(mission(environment={"wind": [3.0, 0.0]}))       # the Moon has no air
    assert "environment.base" in paths(mission(environment={"base": "pluto"}))
    assert "environment.gravity" in paths(mission(environment={"gravity": 10 ** 400}))


# ------------------------------------------------------------------ one spacecraft anywhere
def test_air_needs_real_drag_values_and_the_checks_are_run_again():
    mars = M.environment_defaults()["mars"]
    doc = mission()
    doc["environment"] = mars
    assert paths(doc) == {"spacecraft.lander.drag_cd"}           # Vikram's drag coefficient isn't known, so it isn't filled in
    doc["spacecraft"]["lander"]["drag_cd"] = 1.1
    moon, there = preflight(config(mission())), preflight(config(doc))
    thrust = [next(c["value"] for c in x["checks"] if c["name"] == "thrust_to_weight") for x in (moon, there)]
    assert thrust[1] == pytest.approx(thrust[0] * 1.625 / mars["gravity"], abs=0.01)
    assert there["verdict"] != "no_problem_found"                # Vikram's engines are too weak for Mars
    insight = M.check(mission("insight"))["preset"]
    assert "tuning" not in insight["config"] and "body" not in insight


# ------------------------------------------------------------------ sensors and faults
def test_removed_sensors_are_really_gone():
    sensors = {"radar": False, "laser": True, "velocimeter": False, "speed_camera": True}
    c = config(mission(sensors=sensors))
    m = TouchdownMission(c)
    assert not {"altimeter", "velocimeter"} & set(m.sensors.channels)
    assert set(m.health.channels) == {"position", "altimeter_laser", "velocity_camera"}
    assert not {"altimeter", "velocimeter"} & set(m.ekf.bank.sensors)
    names = {x["name"] for x in preflight(c)["checks"]}
    assert "altimeter_laser_range" in names and not {"altimeter_range", "velocimeter_range"} & names
    for _ in range(1500):
        m.step()
    json.dumps(m.snapshot())
    fault = [{"sensor": "radar", "kind": "drift", "trigger": "time", "at": 20, "value": 1}]
    assert paths(mission(sensors=sensors, faults=fault)) == {"faults[0].sensor"}


def test_sensor_rules():
    assert "sensors.radar" in paths(mission(sensors={"radar": False, "laser": False}))
    assert "sensors.trn" in paths(mission(sensors={"trn": False, "velocimeter": False}))
    with pytest.raises(ValueError, match="navigation"):
        P.check_config("touchdown", {"sensors": {"disabled": ["position"]}})
    with pytest.raises(ValueError, match="neural network"):
        P.check_config("touchdown", {"custom_environment": True, "controller": "ppo"})


def test_coverage_is_honest():
    full = {k: True for k in M.SENSORS} | {"hazard": "lidar"}
    r = M.coverage(full)
    assert [x["level"] for x in r["rows"]] == ["good", "good", "limited"] and r["tested_set"]
    radar = {"sensor": "radar", "kind": "drift", "trigger": "time", "at": 20.0, "value": 1.0}
    for trn, text in ((True, "use TRN for height"), (False, "can crash")):
        warnings = M.coverage({**full, "laser": False, "trn": trn}, [radar])["warnings"]
        assert any("every altimeter" in w and text in w for w in warnings)
    few = {**full, "laser": False, "velocimeter": False, "speed_camera": False}
    r = M.coverage(few, [{"sensor": "trn", "kind": "drift", "trigger": "time", "at": 5.0, "value": 1.0}])
    assert [x["level"] for x in r["rows"]] == ["limited", "none", "none"] and not r["tested_set"]
    assert any("10 s" in w for w in r["warnings"]) and any("every sideways sensor" in w for w in r["warnings"])


def test_bad_faults_are_found():
    f = {"sensor": "laser", "kind": "drift", "trigger": "time", "at": 20, "value": 1}
    assert paths(mission(faults=[f])) == set()
    assert paths(mission(faults=[{**f, "value": 0}])) == {"faults[0].value"}
    assert paths(mission(faults=[{**f, "axis": 2}])) == {"faults[0].axis"}
    assert paths(mission(faults=[f, f])) == {"faults"}                                  # these overlap
    assert paths(mission(faults=[{**f, "sensor": ["laser"]}])) == {"faults[0].sensor"}


# ------------------------------------------------------------------ the file
def test_every_builtin_lander_can_be_saved_and_read_back_exactly(tmp_path):
    for pid in ("vikram", "insight", "astra_default_mars"):
        r = M.check(mission(pid))
        assert r["problems"] == []
        P.save_custom(r["preset"], tmp_path)
        saved = M.from_preset(P.get_preset(r["mission"]["id"], tmp_path))
        assert saved == r["mission"]
        again = M.check(M.read(json.loads(json.dumps(saved)))["mission"])
        assert again["mission"] == saved and again["preset"]["config"] == r["preset"]["config"]
        _, d = P.build_config_dict(saved["id"], {"seed": 7}, tmp_path)
        P.check_config("touchdown", d)


def test_missing_values_are_never_filled_in():
    got = M.read({"name": "From a converter", "dry_mass": 500, "isp": 310, "paint": "gold", "max_tilt_deg": None})
    assert got["kind"] == "values" and got["unused"] == ["paint"]
    doc = got["mission"]
    assert doc["spacecraft"]["lander"] == {"dry_mass": 500, "isp": 310} and doc["spacecraft"]["limits"] == {}
    missing = {p["path"] for p in M.check(doc)["problems"] if p["missing"]}
    assert {"spacecraft.lander.max_thrust", "spacecraft.limits.max_tilt_deg", "environment.base", "sensors.radar",
            "landing.start_position"} <= missing
    assert "spacecraft.lander.dry_mass" not in missing


def test_lander_files_and_the_cad_mass_check():
    v = P.BUILTIN["vikram"]
    raw = {"id": "cad_one", "name": "CAD lander", "body": "moon", "specs": {"cad_total_mass_kg": 1200},
           "config": {"lander": {**v["config"]["lander"], "drag_cd": None}, "pid": {"kp": 1},
                      "initial_position": [0, 0, 1000], "sensors": {"laser_altimeter": True}}}
    got = M.read(raw)
    doc = got["mission"]
    assert got["kind"] == "lander" and got["unused"] == ["config.pid"] and doc["environment"] == {"base": "moon"}
    assert doc["sensors"] == {"laser": True} and "drag_cd" not in doc["spacecraft"]["lander"]
    problems = {p["path"]: p["message"] for p in M.check(doc)["problems"]}
    assert "1200 kg" in problems["spacecraft.lander.dry_mass"]


@pytest.mark.parametrize("doc", [None, [], {}, {"format": "astra-mission", "version": 1, "spacecraft": [], "environment": 3,
                                                 "sensors": {"hazard": []}, "landing": {"hovers": [None], "controller": []},
                                                 "faults": [None, {"kind": []}], "id": 4}])
def test_broken_files_give_problems_not_crashes(doc):
    assert M.check(doc)["problems"] and M.check(doc)["preset"] is None
    with pytest.raises(ValueError):
        M.read(doc if not isinstance(doc, dict) or not doc else {"format": "other"})


def test_the_api_never_replaces_a_vehicle(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from backend.api import routes_missions as R
    monkeypatch.setattr(R.settings, "data_dir", tmp_path)
    doc = mission()
    r = R.check(R.MissionIn(mission=doc))
    assert r["ready"] and r["preflight"]["checks"] and r["start_agl_m"] > 1000
    assert R.save(R.MissionIn(mission=doc))["id"] == "my_vikram"
    assert R.from_preset("my_vikram")["name"] == doc["name"]
    assert any(s["mission"] for s in R.options()["starts"])
    with pytest.raises(HTTPException, match="already used"):
        R.save(R.MissionIn(mission=doc))
    doc["id"] = "too_low"
    monkeypatch.setattr(R.TouchdownMission, "_agl_true", lambda self: 5.0)
    r = R.check(R.MissionIn(mission=doc))
    assert not r["ready"] and {x["path"] for x in r["problems"]} == {"landing.start_position"}


def test_report_cards_skip_removed_sensors():
    from experiments.runners import report_card
    assert report_card.cases(True, ["position"]) == ["clean", "late_hazard", "radar", "laser", "velo"]
