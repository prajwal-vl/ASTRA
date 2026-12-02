"""Real-vehicle presets for ASTRA (see reference_vehicles.md for sources).

Each preset is plain data: a `config` dict that is fed to `TouchdownConfig.from_dict` (module "touchdown")
or `RoverConfig.from_dict` (module "rover"), plus the published `specs` it was derived from and an explicit
list of `assumptions` for every value that is not public. Nothing here changes ASTRA's defaults: a preset
only takes effect when a caller applies it.

Custom presets (user-supplied JSON) are stored under <data_dir>/presets/<id>.json and use the same shape.
"""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

from simulation.touchdown.environment import G0
from simulation.worlds import WORLDS, get_world

ROVER_DEFAULT_MASS_KG = 64.0          # total mass of the default ASTRA rover URDF (simulation/rover/urdf.py)
ROVER_DEFAULT_WHEEL_TORQUE = 8.0      # N·m per wheel for the default mass (RoverConfig.wheel_torque)
ROVER_SIM_SPEED = 0.4                 # m/s, RoverConfig.max_speed used for runnable missions

BUILTIN: dict[str, dict] = {
    # ------------------------------------------------------------------ landers
    "astra_default_mars": {
        "id": "astra_default_mars", "module": "touchdown", "body": "mars",
        "name": "ASTRA reference lander (Mars)",
        "description": "The original generic ASTRA lander: the same lander, sensors and start as running with no preset.",
        "specs": {}, "assumptions": [], "sources": [],
        "config": {"environment": "mars"},
    },
    "vikram": {
        "id": "vikram", "module": "touchdown", "body": "moon",
        "name": "Chandrayaan-3 Vikram lander (Moon)",
        "description": "ISRO Vikram, terminal descent from ~1.5 km after fine braking, lunar gravity, no atmosphere.",
        "specs": {"total_mass_kg_incl_rover": 1752, "main_engines": "4 x 800 N throttleable", "attitude_thrusters": "8 x 58 N",
                  "propellant": "MMH + MON3", "power_w": 738, "size_m": [2.0, 2.0, 1.166],
                  "touchdown_limits": {"vertical_mps": 2.0, "horizontal_mps": 0.5, "slope_deg": 12},
                  "landing_sensors": ["LIRAP IMU", "KaRA Ka-band altimeter", "LASA laser altimeter", "LDV laser Doppler velocimeter",
                                      "LHVC horizontal velocity camera", "LPDC position detection camera",
                                      "LHDAC hazard detection camera", "micro star sensor", "touchdown sensors"],
                  "real_hover": "~800 m for ~12 s (2 engines), then 150 m for up to ~22 s while LHDAC selects a site"},
        "assumptions": [
            "Dry/propellant split is not public: 800 kg dry + 200 kg propellant at the start of terminal descent "
            "(hovering on 2 of 4 engines implies a mass below ~990 kg by then).",
            "Isp 300 s (typical 800 N bipropellant engine; not published).",
            "Lateral force and torque from the 8 x 58 N thrusters with ~1 m lever arm; inertia estimated from a 2 m box.",
            "Speed camera (LHVC): its performance isn't published. ASTRA assumes 5 readings a second below 1.2 km, 0.1 m/s noise "
            "plus 0.0003 m/s for each metre of height, and 2% missing readings. It needs sunlight.",
            "Hazard camera (LHDAC): its noise and resolution aren't published, so they're assumed. Sun height: 10 degrees (assumed).",
            "Start state (1.5 km, -30 m/s) is an ASTRA terminal-descent scenario, not the 30 km rough-braking start.",
        ],
        "sources": ["https://www.isro.gov.in/Chandrayaan3_Details.html", "https://www.eoportal.org/satellite-missions/chandrayaan-3",
                    "https://arxiv.org/html/2511.03594v2"],
        "config": {
            "environment": "moon",
            "initial_position": [-400.0, 200.0, 1500.0], "initial_velocity": [8.0, -4.0, -30.0],
            "lander": {"dry_mass": 800.0, "fuel_mass": 200.0, "max_thrust": 3200.0, "min_throttle": 0.15, "isp": 300.0,
                       "max_lateral_thrust": 116.0, "max_torque": [120.0, 120.0, 60.0], "rcs_arm": 1.0,
                       "inertia_full": [500.0, 500.0, 650.0], "ref_area": 4.0, "footprint_radius": 2.0, "leg_height": 1.0},
            "limits": {"max_vertical_speed": 2.0, "max_horizontal_speed": 0.5, "max_slope_deg": 12.0},
            "site": {"max_slope_deg": 12.0, "footprint_radius": 2.0},
            "hover_stages": [{"agl": 800.0, "duration": 12.0}, {"agl": 150.0, "duration": 22.0}],
            "sensors": {"laser_altimeter": True, "velocity_camera": True},      # KaRA radar, LASA laser and LHVC speed camera
            "health_aware_guidance": True,
            "lidar": {"sensor": "camera", "sun_elevation_deg": 10.0, "camera_evidence": True},    # LHDAC is a camera; low south-polar sun (assumption)
            "supervisor": {"approach_agl": 900.0},
        },
    },
    "insight": {
        "id": "insight", "module": "touchdown", "body": "mars",
        "name": "NASA InSight-class lander (Mars)",
        "description": "InSight-class legged lander from backshell separation (~1 km, 60 m/s). ASTRA adds the hazard "
                       "avoidance InSight did not have (InSight landed blind in a pre-chosen flat site).",
        "specs": {"entry_mass_kg": 608, "descent_engines": "12 x 302 N pulsed, hydrazine", "rcs": "4 x 4.4 N",
                  "radar_lock_altitude_m": 1000, "backshell_separation": "~1 km at ~60 m/s",
                  "constant_velocity_phase": "7.7 m/s at 50 m", "touchdown_speed_mps": 2.24,
                  "power_w": "600-700 (clear), 200-300 (dusty)", "landing_ellipse_km": [130, 27]},
        "assumptions": [
            "Landed (dry) mass ~360 kg and 80 kg hydrazine at powered descent (not stated together in the sources read).",
            "Isp 222 s (typical hydrazine monopropellant; not published). Pulsing is modelled as continuous throttle.",
            "PID flight settings came from ASTRA's automatic tuning, tested only in simulation. MPC uses only the braking, "
            "descent and turning settings.",
            "ASTRA adds TRN position and Doppler velocity sensors, but no second sideways sensor. If both fail, it can't replace "
            "that information and may crash.",
            "Lateral force/torque from engine off-pulsing approximated by small lateral thrust and torque limits.",
        ],
        "sources": ["https://www.jpl.nasa.gov/news/press_kits/insight/landing/mission/spacecraft/",
                    "https://www.jpl.nasa.gov/news/press_kits/insight/landing/mission/"],
        "config": {
            "environment": "mars",
            "initial_position": [-150.0, 80.0, 1000.0], "initial_velocity": [10.0, -5.0, -60.0],
            "supervisor": {"ignition_agl": 1000.0},
            "lander": {"dry_mass": 360.0, "fuel_mass": 80.0, "max_thrust": 3624.0, "min_throttle": 0.15, "isp": 222.0,
                       "max_lateral_thrust": 60.0, "max_torque": [150.0, 150.0, 80.0], "rcs_arm": 1.2,
                       "inertia_full": [250.0, 250.0, 350.0], "ref_area": 3.0, "footprint_radius": 1.6, "leg_height": 1.0},
            "limits": {"max_vertical_speed": 2.5},
            # from ASTRA's automatic tuning, checked on 16 other missions (docs/reports/insight_tuning_2026-12-02)
            "tuning": {"profile_accel": 2.1291, "profile_k_low": 0.14, "side_kp": 0.6384, "side_ki": 0.0531, "down_kp": 0.6399,
                       "down_ki": 0.0436, "attitude_wn": 1.4},
            "site": {"footprint_radius": 1.6},
        },
    },
    # ------------------------------------------------------------------ rovers
    "pragyan": {
        "id": "pragyan", "module": "rover", "body": "moon",
        "name": "Chandrayaan-3 Pragyan rover",
        "description": "ISRO Pragyan: 26 kg, six-wheel rocker-bogie, 1 cm/s, on generated Moon-style terrain.",
        "specs": {"mass_kg": 26, "power_w": 50, "size_m": [0.917, 0.75, 0.397], "real_max_speed_mps": 0.01,
                  "mobility": "6 wheels, rocker-bogie, one brushless motor per wheel, differential steering",
                  "distance_driven_m": 101.4, "comms": "via the Vikram lander only", "life": "~14 Earth days"},
        "assumptions": ["Published size is the overall size. Wheel size (0.09 m radius, 0.06 m wide), body shape, ground clearance and "
                        "climbing limit (0.12 m) aren't in the sources read, so they're assumed. Wheel torque is scaled.",
                        "The battery isn't published, so ASTRA's 20 Wh default is used. The solar panel gives its full 50 W "
                        "(always sunlit). Electronics use an assumed 22 W.",
                        "Sim drives at 0.4 m/s; time_scale converts sim time to real Pragyan time."],
        "sources": ["https://www.isro.gov.in/Chandrayaan3_Details.html", "https://en.wikipedia.org/wiki/Pragyan_(Chandrayaan-3)"],
        "real_max_speed": 0.01,
        "config": {"rover_mass": 26.0, "gravity": 1.625, "world": "moon", "power_source_w": 50.0,
                   "vehicle": {"length": 0.917, "width": 0.75, "wheel_radius": 0.09, "wheel_width": 0.06, "wheel_to_body": 0.22,
                               "chassis": [0.6, 0.42, 0.14], "climb_height": 0.12}},
    },
    "perseverance": {
        "id": "perseverance", "module": "rover", "body": "mars",
        "name": "NASA Perseverance rover",
        "description": "Mars 2020 Perseverance: ~1,025 kg, MMRTG-powered, ~152 m/h top speed, AutoNav.",
        "specs": {"mass_kg": 1025, "size_m": [3.0, 2.7, 2.2], "wheel_diameter_m": 0.525, "max_rock_height_m": 0.40,
                  "steering": "individual motors on the two front and two rear wheels",
                  "power_w": "~110 (MMRTG at the start) + 2 Li-ion batteries of about 43 Ah each", "real_max_speed_mps": 0.042,
                  "wheels": "6, 48 grousers each", "cameras_total": 23, "autonomy": "AutoNav"},
        "assumptions": ["Wheel width (0.35 m), body shape and ground clearance aren't in the sources read, so they're assumed. "
                        "The arm on the front isn't modelled. Wheel torque is scaled.",
                        "Battery voltage isn't published. 28 V is assumed, so 2 x 43 Ah is about 2,400 Wh. MMRTG power stays at "
                        "110 W. Electronics use an assumed 100 W (NASA: less than 200 W in total at its slow driving pace).",
                        "Sim drives at 0.4 m/s; time_scale converts sim time to real Perseverance time."],
        "sources": ["https://science.nasa.gov/mission/mars-2020-perseverance/rover-components/",
                    "https://www.jpl.nasa.gov/news/press_kits/mars_2020/landing/mission/spacecraft/power"],
        "real_max_speed": 0.042,
        "terrain_warnings": {"3": "The passes are too narrow for this rover's safety gaps. Even with a perfect map, it has no route "
                                  "to the simple-drive goal, so expect it to stop safely. Terrains 1 and 2 worked in our tests."},
        "config": {"rover_mass": 1025.0, "world": "mars", "battery_capacity_wh": 2400.0, "power_source_w": 110.0, "duration": 1200.0,
                   "electronics_w": 100.0,
                   "vehicle": {"length": 3.0, "width": 2.7, "wheel_radius": 0.2625, "wheel_width": 0.35, "wheel_to_body": 0.60,
                               "chassis": [1.7, 1.2, 0.4], "climb_height": 0.40, "steered": True}},
    },
}

_ID_RE = re.compile(r"^[a-z0-9_\-]{2,40}$")


def _finalise(p: dict) -> dict:
    """Fill derived fields (rover torque scaling, time scale) without mutating the stored preset."""
    p = copy.deepcopy(p)
    if p["module"] == "rover":
        cfg = p.setdefault("config", {})
        mass = float(cfg.get("rover_mass") or ROVER_DEFAULT_MASS_KG)
        wheel = float((cfg.get("vehicle") or {}).get("wheel_radius", 0.16)) / 0.16      # bigger wheels need more torque
        cfg.setdefault("wheel_torque", round(ROVER_DEFAULT_WHEEL_TORQUE * mass / ROVER_DEFAULT_MASS_KG * wheel, 2))
        real = p.get("real_max_speed")
        sim = float(cfg.get("max_speed", ROVER_SIM_SPEED))
        p["time_scale"] = round(sim / real, 2) if real else 1.0
        cfg.setdefault("time_scale", p["time_scale"])
    return p


def _custom_dir(data_dir: Path) -> Path:
    d = Path(data_dir) / "presets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_presets(data_dir: Path | None = None) -> list[dict]:
    out = [_finalise(p) for p in BUILTIN.values()]
    if data_dir is not None:
        for f in sorted(_custom_dir(data_dir).glob("*.json")):
            try:
                out.append(_finalise({**json.loads(f.read_text()), "custom": True}))
            except (ValueError, KeyError):
                continue
    return out


def get_preset(pid: str, data_dir: Path | None = None) -> dict | None:
    for p in list_presets(data_dir):
        if p["id"] == pid:
            return p
    return None


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


# Phase 1 sensor rules. Set this to True only after the development, final, full-suite and app checks all pass.
VIKRAM_RULES_READY = False
VIKRAM_RULES = {"robust": True, "direct_only": True}


def _is_tested_vikram(config: dict) -> bool:
    """True only for Vikram's exact PID, LiDAR and laser setup. Only the seed and planned faults may be different."""
    from simulation.touchdown.mission import TouchdownConfig

    def final(d: dict) -> dict:
        c = TouchdownConfig.from_dict(copy.deepcopy(d)).to_dict()
        for k in ("seed", "fault_schedule"):
            c.pop(k)
        return c
    tested = {**deep_merge(BUILTIN["vikram"]["config"], {"lidar": {"sensor": "lidar"}, "navigation": "ekf"}), "preset": "vikram"}
    try:
        return final(config) == final(tested)
    except (AttributeError, TypeError, ValueError):
        return False                          # check_config() explains what's wrong


def build_config_dict(pid: str, overrides: dict | None = None, data_dir: Path | None = None) -> tuple[str, dict]:
    """Return (module, config dict) for a preset with optional user overrides applied on top."""
    p = get_preset(pid, data_dir)
    if p is None:
        raise KeyError(pid)
    d = deep_merge(p["config"], overrides or {})
    if p["module"] == "touchdown":
        d["preset"] = pid
        d.setdefault("navigation", "bank")      # fault-tolerant navigation (the neural network keeps its own filter)
        # never replace rules chosen by the user
        if VIKRAM_RULES_READY and pid == "vikram" and "health_rules" not in (overrides or {}) and _is_tested_vikram(d):
            d["health_rules"] = dict(VIKRAM_RULES)
    return p["module"], d


# ---------------------------------------------------------------------- strict checks (imports and /apply only)
_LANDER_GROUPS = ("planet", "terrain", "lander", "supervisor", "lidar", "site", "diversion", "ekf", "limits",
                  "health_rules")
_ROVER_GROUPS = ("sensors", "safety", "detector")
MIN_ROVER_MASS_KG = 24.0              # fixed arms and wheels weigh 19 kg, and the body is at least 5 kg


def _unknown(given, allowed, prefix: str = "") -> None:
    bad = sorted(str(k) for k in set(given) - set(allowed))
    if bad:
        raise ValueError("unknown setting(s): " + ", ".join(prefix + k for k in bad))


def _group(d: dict, key: str) -> dict:
    v = d[key]
    if not isinstance(v, dict):
        raise ValueError(f"{key} must be a group of settings")
    return v


def _all_finite(v, where: str) -> None:
    if isinstance(v, dict):
        for k, x in v.items():
            _all_finite(x, f"{where}.{k}" if where else str(k))
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            _all_finite(x, f"{where}[{i}]")
    elif isinstance(v, float) and not math.isfinite(v):
        raise ValueError(f"{where} must be a real number")


def _number(v, where: str, lo: float | None = None, hi: float | None = None, above: float | None = None) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{where} must be a number")
    if above is not None and v <= above:
        raise ValueError(f"{where} must be greater than {above:g}")
    if lo is not None and v < lo:
        raise ValueError(f"{where} must be at least {lo:g}")
    if hi is not None and v > hi:
        raise ValueError(f"{where} must be at most {hi:g}")
    return float(v)


def _vector(v, where: str, n: int, **limits) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != n:
        raise ValueError(f"{where} must have {n} numbers")
    return [_number(x, f"{where}[{i}]", **limits) for i, x in enumerate(v)]


def _check_lander(d: dict) -> None:
    from simulation.touchdown.fault_schedule import FaultScheduler, schedule_conflict
    from simulation.touchdown.mission import TouchdownConfig
    from simulation.touchdown.sensors import DIMS, OPTIONAL
    from simulation.touchdown.tuning import check_tuning

    if "tuning" in d:
        check_tuning(d["tuning"])            # before from_dict() uses it
    base = TouchdownConfig()
    # from_dict() can't build nested pid/mpc settings from JSON, so don't accept them here
    _unknown(d, set(vars(base)) - {"pid", "mpc"})
    for key in _LANDER_GROUPS:
        if key in d:
            _unknown(_group(d, key), vars(getattr(base, key)), key + ".")
    if "sensors" in d:
        sensors = _group(d, "sensors")
        _unknown(sensors, set(DIMS) | {"laser_altimeter", "overrides", "disabled"}, "sensors.")
        off = sensors.get("disabled", [])
        if not isinstance(off, list) or any(not isinstance(x, str) or x not in OPTIONAL for x in off) or len(set(off)) != len(off):
            raise ValueError(f"sensors.disabled must be a list from {list(OPTIONAL)}, with no repeats")
        for k in ("laser_altimeter", "velocity_camera"):
            if k in sensors and not isinstance(sensors[k], bool):
                raise ValueError(f"sensors.{k} must be true or false")
        if "overrides" in sensors:
            _unknown(_group(sensors, "overrides"), DIMS, "sensors.overrides.")
    _all_finite(d, "")

    c = TouchdownConfig.from_dict(copy.deepcopy(d))
    if c.environment not in WORLDS:
        raise ValueError(f"environment must be one of {sorted(WORLDS)}")
    if c.controller not in ("pid", "mpc", "ppo"):
        raise ValueError("controller must be pid, mpc or ppo")
    if c.navigation not in ("ekf", "bank"):
        raise ValueError("navigation must be ekf or bank")
    if not isinstance(c.custom_environment, bool):
        raise ValueError("custom_environment must be true or false")
    off = set(c.sensors.disabled)
    if "altimeter" in off and not c.sensors.laser_altimeter:
        raise ValueError("sensors: a lander needs a radar or laser altimeter")
    if {"position", "velocimeter"} <= off:
        raise ValueError("sensors: a lander needs TRN or a velocimeter")
    if off and c.navigation != "bank":
        raise ValueError("removing sensors needs the fault-tolerant navigation (navigation: bank)")
    if (off or c.custom_environment) and c.controller == "ppo":
        raise ValueError("the neural network isn't trained for custom environments or sensors; use PID")
    if not isinstance(c.lidar.camera_evidence, bool):
        raise ValueError("lidar.camera_evidence must be true or false")
    if c.lidar.sensor not in ("lidar", "camera"):
        raise ValueError("lidar.sensor must be lidar or camera")

    L, w = c.lander, c.planet
    for k in ("dry_mass", "max_thrust", "isp", "max_lateral_thrust", "rcs_arm", "throttle_tau", "rcs_tau",
              "footprint_radius", "leg_height"):
        _number(getattr(L, k), f"lander.{k}", above=0.0)
    for k in ("fuel_mass", "drag_cd", "ref_area"):
        _number(getattr(L, k), f"lander.{k}", lo=0.0)
    _number(L.min_throttle, "lander.min_throttle", lo=0.0, hi=1.0)
    _number(L.thrust_efficiency, "lander.thrust_efficiency", above=0.0, hi=1.5)
    _vector(L.max_torque, "lander.max_torque", 3, above=0.0)
    for k in ("robust", "ekf_tiebreak", "direct_only"):
        if not isinstance(getattr(c.health_rules, k), bool):
            raise ValueError(f"health_rules.{k} must be true or false")
    for k, v in vars(c.health_rules).items():
        if k not in ("robust", "ekf_tiebreak", "direct_only"):
            _number(v, f"health_rules.{k}", above=0.0)
    if not isinstance(c.health_rules.min_samples, int) or c.health_rules.min_samples < 3:
        raise ValueError("health_rules.min_samples must be a whole number of at least 3")
    ixx, iyy, izz = _vector(L.inertia_full, "lander.inertia_full", 3, above=0.0)
    if 2.0 * max(ixx, iyy, izz) > (ixx + iyy + izz) * (1.0 + 1e-9):
        raise ValueError("lander.inertia_full isn't physically possible: one value is larger than the other two combined")

    _number(w.gravity, "planet.gravity", above=0.0)
    _number(w.rho0, "planet.rho0", lo=0.0)
    _number(w.scale_height, "planet.scale_height", above=0.0)
    _number(w.surface_elevation, "planet.surface_elevation")
    _number(w.gust_std, "planet.gust_std", lo=0.0)
    _number(w.gust_tau, "planet.gust_tau", above=0.0)
    _vector(w.wind, "planet.wind", 3)
    if c.custom_environment and w.rho0 == 0 and (any(w.wind) or w.gust_std):
        raise ValueError("planet: there's no air, so wind and gusts must be 0")

    position = _vector(c.initial_position, "initial_position", 3)
    _vector(c.initial_velocity, "initial_velocity", 3)
    _vector(c.initial_euler_deg, "initial_euler_deg", 3)
    _vector(c.target, "target", 2)
    if position[2] <= w.surface_elevation + L.leg_height:
        raise ValueError("initial_position height must put the landing legs above the ground")
    for k, v in vars(c.limits).items():
        _number(v, f"limits.{k}", above=0.0)
    _number(c.supervisor.ignition_agl, "supervisor.ignition_agl", above=0.0)
    _number(c.supervisor.max_mission_time, "supervisor.max_mission_time", above=0.0, hi=3600.0)

    if not isinstance(c.hover_stages, list):
        raise ValueError("hover_stages must be a list")
    for i, stage in enumerate(c.hover_stages):
        if not isinstance(stage, dict) or not {"agl", "duration"} <= set(stage):
            raise ValueError(f"hover_stages[{i}] needs agl and duration")
        _number(stage["agl"], f"hover_stages[{i}].agl", above=0.0)
        _number(stage["duration"], f"hover_stages[{i}].duration", above=0.0)

    if not isinstance(c.fault_schedule, list) or not all(isinstance(f, dict) for f in c.fault_schedule):
        raise ValueError("fault_schedule must be a list of faults")
    channels = set(DIMS) - off - (set() if c.sensors.laser_altimeter else {"altimeter_laser"}) \
        - (set() if c.sensors.velocity_camera else {"velocity_camera"})
    faults = FaultScheduler([], channels)
    for i, entry in enumerate(c.fault_schedule):
        added = faults.add(entry)
        problem = schedule_conflict(faults.entries[:-1], added)
        if problem:
            raise ValueError(f"fault_schedule[{i}]: {problem}")


def _check_vehicle(v) -> None:
    """Real rover sizes: every value is required, because none can be guessed, and the parts must fit together."""
    keys = {"length", "width", "wheel_radius", "wheel_width", "wheel_to_body", "chassis", "climb_height"}
    if not isinstance(v, dict):
        raise ValueError("vehicle must be an object")
    _unknown(v, keys | {"steered"}, "vehicle.")
    if not isinstance(v.get("steered", False), bool):
        raise ValueError("vehicle.steered must be true or false")
    missing = sorted(keys - set(v))
    if missing:
        raise ValueError("vehicle is missing: " + ", ".join(missing))
    for k in keys - {"chassis"}:
        _number(v[k], "vehicle." + k, above=0.0, hi=6.0)
    chassis = _vector(v["chassis"], "vehicle.chassis", 3, above=0.0, hi=6.0)
    if v["length"] <= 4 * v["wheel_radius"]:
        raise ValueError("vehicle.length is too short for three wheels on each side")
    if v["width"] <= 2 * v["wheel_width"] + chassis[1] * 0.5:
        raise ValueError("vehicle.width is too small for the body and wheels")
    if v["wheel_to_body"] + v["wheel_radius"] <= chassis[2] / 2:
        raise ValueError("the bottom of the body would touch the ground: increase vehicle.wheel_to_body")
    if v["climb_height"] > 2 * v["wheel_radius"]:
        raise ValueError("vehicle.climb_height can't be more than the wheel diameter")


def _check_rover(d: dict) -> None:
    from simulation.rover.mission import RoverConfig

    base = RoverConfig()
    _unknown(d, vars(base))
    for key in _ROVER_GROUPS:
        if d.get(key) is not None:
            _unknown(_group(d, key), vars(getattr(base, key)), key + ".")
    _all_finite(d, "")
    c = RoverConfig.from_dict(copy.deepcopy(d))
    get_world(c.world)
    if c.controller not in ("astra", "fsm"):
        raise ValueError("controller must be astra or fsm")
    if isinstance(c.terrain, bool) or not isinstance(c.terrain, int) or not 1 <= c.terrain <= 5:
        raise ValueError("terrain must be a whole number from 1 to 5")
    if c.rover_mass is not None:
        _number(c.rover_mass, "rover_mass", lo=5.0 if c.vehicle else MIN_ROVER_MASS_KG)
    if c.vehicle is not None:
        _check_vehicle(c.vehicle)
    _number(c.power_source_w, "power_source_w", lo=0.0)
    _number(c.electronics_w, "electronics_w", above=0.0)
    _number(c.initial_battery, "initial_battery", above=0.0, hi=1.0)
    for k in ("gravity", "time_scale", "wheel_torque", "max_speed", "duration", "battery_capacity_wh", "physics_hz"):
        _number(getattr(c, k), k, above=0.0)


def check_config(module: str, config: dict) -> None:
    """Reject spelling mistakes and impossible values. from_dict() itself stays lenient for older callers."""
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    if module == "touchdown":
        _check_lander(config)
    elif module == "rover":
        _check_rover(config)
    else:
        raise ValueError("module must be 'touchdown' or 'rover'")


def check_world(preset: dict, config: dict) -> None:
    """Keep a preset that names a body on that body, with that body's physics."""
    body = preset.get("body")
    if body is None:
        return
    w = get_world(body)
    if preset["module"] == "touchdown":
        actual = config.get("environment", "mars")
        planet = config.get("planet") or {}
        fixed = [("planet.gravity", planet.get("gravity"), w.gravity), ("planet.rho0", planet.get("rho0"), w.rho0),
                 ("planet.scale_height", planet.get("scale_height"), w.scale_height)]
        if w.airless and (any(planet.get("wind") or []) or planet.get("gust_std")):
            raise ValueError(f"{w.name} has no air, so wind and gusts must be 0")
    else:
        gravity = config.get("gravity")
        looks_lunar = gravity is not None and abs(gravity - WORLDS["moon"].gravity) < 1e-6
        actual = config.get("world") or ("moon" if looks_lunar else "mars")    # older presets have no "world"
        fixed = [("gravity", gravity, w.gravity)]
    if actual != w.id:
        raise ValueError(f"{preset.get('name', 'this preset')} must run on {w.name}, not {actual}")
    for where, value, expected in fixed:
        if value is not None and abs(float(value) - expected) > 1e-6:
            raise ValueError(f"{where} must be {expected:g} on {w.name}; use Custom for a different world")


def validate_preset(p: dict) -> dict:
    """Check a user-supplied preset; returns the normalised preset or raises ValueError."""
    for k in ("id", "module", "name", "config"):
        if k not in p:
            raise ValueError(f"missing field '{k}'")
    if not _ID_RE.match(str(p["id"])):
        raise ValueError("id must be 2-40 chars of a-z, 0-9, '_' or '-'")
    if p["id"] in BUILTIN:
        raise ValueError("id clashes with a built-in preset")
    if p["module"] not in ("touchdown", "rover"):
        raise ValueError("module must be 'touchdown' or 'rover'")
    if not isinstance(p["config"], dict):
        raise ValueError("config must be an object")
    try:
        check_config(p["module"], p["config"])
        check_world(p, p["config"])
    except TypeError as e:                 # wrong value type, such as text where a number is needed
        raise ValueError(f"a setting has the wrong type: {e}") from e
    clean = {k: p[k] for k in ("id", "module", "name", "config") if k in p}
    for k in ("body", "description", "specs", "assumptions", "sources", "real_max_speed", "mission"):
        if k in p:
            clean[k] = p[k]
    return clean


def save_custom(p: dict, data_dir: Path) -> dict:
    clean = validate_preset(p)
    (_custom_dir(data_dir) / f"{clean['id']}.json").write_text(json.dumps(clean, indent=2))
    return _finalise({**clean, "custom": True})


def delete_custom(pid: str, data_dir: Path) -> bool:
    f = _custom_dir(data_dir) / f"{pid}.json"
    if pid in BUILTIN or not f.exists():
        return False
    f.unlink()
    return True


def thrust_to_weight(cfg_dict: dict) -> float:
    """Initial thrust-to-weight ratio of a touchdown config dict (used by listings)."""
    from simulation.touchdown.mission import TouchdownConfig
    c = TouchdownConfig.from_dict(cfg_dict)
    return c.lander.max_thrust / (c.lander.wet_mass * c.planet.gravity)


__all__ = ["BUILTIN", "G0", "list_presets", "get_preset", "build_config_dict", "validate_preset", "save_custom",
           "delete_custom", "deep_merge", "thrust_to_weight"]
