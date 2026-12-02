"""Custom missions: one JSON file for the spacecraft, environment, sensors, landing and faults.

read()     turns a mission file, a lander file or a plain list of lander values into a (possibly incomplete) mission
check()    lists every problem and, if there are none, returns the saved-vehicle version that ASTRA can fly
coverage() explains which faults the chosen sensors can help find

Required spacecraft values are never filled in. Environment values left out come from the planet named in `base`. A few landing
choices and the engine and thruster delays have ASTRA defaults. Every value filled in this way is listed.
"""
from __future__ import annotations

import copy
import math
import re

from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig
from simulation.touchdown.sensors import OPTIONAL
from simulation.worlds import WORLDS

FORMAT, VERSION = "astra-mission", 1
SECTIONS = ("spacecraft", "environment", "sensors", "landing", "faults")


def _f(label, unit="", lo=None, hi=None, above=None, size=1, whole=False, optional=False):
    return {"label": label, "unit": unit, "min": lo, "max": hi, "above": above, "size": size, "whole": whole, "optional": optional}


LANDER = {
    "dry_mass": _f("Mass without fuel", "kg", above=0), "fuel_mass": _f("Fuel mass", "kg", above=0),
    "max_thrust": _f("Maximum engine thrust", "N", above=0), "min_throttle": _f("Minimum throttle", "0 to 1", 0, 1),
    "isp": _f("Engine Isp", "s", above=0, hi=1000), "max_lateral_thrust": _f("Maximum sideways thrust", "N", above=0),
    "max_torque": _f("Maximum torque (x, y, z)", "N m", above=0, size=3),
    "rcs_arm": _f("Thruster distance from centre", "m", above=0),
    "inertia_full": _f("Inertia at full mass (x, y, z)", "kg m²", above=0, size=3),
    "footprint_radius": _f("Footprint radius", "m", above=0, hi=30),
    "leg_height": _f("Centre-of-mass height above feet", "m", above=0, hi=30),
    "drag_cd": _f("Drag coefficient", "", 0, 10, optional=True), "ref_area": _f("Drag reference area", "m²", 0, 1000, optional=True),
    "throttle_tau": _f("Engine delay", "s", above=0, hi=5, optional=True),
    "rcs_tau": _f("Thruster delay", "s", above=0, hi=5, optional=True),
}
LIMITS = {
    "max_vertical_speed": _f("Maximum vertical landing speed", "m/s", above=0, hi=20),
    "max_horizontal_speed": _f("Maximum sideways landing speed", "m/s", above=0, hi=20),
    "max_tilt_deg": _f("Maximum landing tilt", "°", above=0, hi=45),
    "max_slope_deg": _f("Maximum ground slope", "°", above=0, hi=45),
    "max_rock_height": _f("Maximum rock height", "m", above=0, hi=5),
}
ENVIRONMENT = {
    "gravity": _f("Gravity", "m/s²", 0.5, 15), "air_density": _f("Air density at the ground (0 = no air)", "kg/m³", 0, 2),
    "scale_height": _f("Height where air is 63% thinner", "m", 1000, 30000, optional=True),
    "wind": _f("Wind (east, north)", "m/s", -40, 40, size=2), "gusts": _f("Gust strength", "m/s", 0, 10),
    "roughness": _f("Ground roughness", "m", 0, 12), "slope_deg": _f("Overall slope", "°", 0, 10),
    "craters": _f("Number of craters", "", 0, 120, whole=True), "rocks_per_km2": _f("Rocks per km²", "", 0, 3000),
    "sun_elevation_deg": _f("Sun height", "°", 5, 90), "sun_azimuth_deg": _f("Sun direction", "°", 0, 360),
}
LANDING = {
    "start_position": _f("Start position (east, north, height)", "m", size=3),
    "start_velocity": _f("Start velocity (east, north, up; falling is negative)", "m/s", -300, 300, size=3),
    "target": _f("Landing target (east, north)", "m", -700, 700, size=2, optional=True),
    "engine_start_height": _f("Engine start height", "m", above=0, hi=10000, optional=True),
    "seed": _f("Random seed", "", 0, 2**31 - 1, whole=True, optional=True),
}
LANDING_DEFAULTS = {"target": [0.0, 0.0], "engine_start_height": 2400.0, "seed": 42, "controller": "pid",
                    "hovers": [{"height": 80.0, "seconds": 4.0}]}
SENSORS = {"radar": "Radar altimeter", "laser": "Laser altimeter", "trn": "TRN position (map matching)",
           "velocimeter": "Doppler velocimeter", "speed_camera": "Sideways speed camera (needs sunlight)"}
CHANNEL = {"radar": "altimeter", "laser": "altimeter_laser", "trn": "position", "velocimeter": "velocimeter",
           "speed_camera": "velocity_camera"}
SENSOR_OF = {v: k for k, v in CHANNEL.items()}
IMU = ("imu_accel", "imu_gyro")
AXES = {"radar": 1, "laser": 1, "speed_camera": 2}             # the others have 3
HAZARD = ("lidar", "camera")
FAULT_KEYS = {"sensor", "kind", "trigger", "at", "value", "axis", "duration"}
SITE = {"max_slope_deg": 10.0, "max_rock_height": 0.35}        # ASTRA's strictest site checks: a file can't weaken them
TERRAIN = {"roughness": "roughness_m", "slope_deg": "regional_slope_deg", "craters": "n_craters", "rocks_per_km2": "rock_density_per_km2"}
TESTED = ({"radar", "trn", "velocimeter"}, {"radar", "trn", "velocimeter", "speed_camera"}, set(SENSORS))


def environment_defaults() -> dict[str, dict]:
    return {w: {"base": w, **_environment(TouchdownConfig.from_dict({"environment": w}))} for w in WORLDS}


def options() -> dict:
    return {"format": FORMAT, "version": VERSION, "environments": environment_defaults(), "sensors": SENSORS,
            "hazard_sensors": {"lidar": "LiDAR", "camera": "Camera (needs sunlight)"}, "landing_defaults": LANDING_DEFAULTS,
            "fields": {"spacecraft.lander": LANDER, "spacecraft.limits": LIMITS, "environment": ENVIRONMENT, "landing": LANDING}}


# ---------------------------------------------------------------------- reading other files
def _environment(c: TouchdownConfig) -> dict:
    p = c.planet
    out = {"gravity": p.gravity, "air_density": p.rho0, "scale_height": p.scale_height, "wind": [float(x) for x in p.wind[:2]],
           "gusts": p.gust_std, **{k: getattr(c.terrain, v) for k, v in TERRAIN.items()},
           "sun_elevation_deg": c.lidar.sun_elevation_deg, "sun_azimuth_deg": c.lidar.sun_azimuth_deg}
    if p.rho0 == 0:
        out.pop("scale_height")
    return out


def blank() -> dict:
    return {"format": FORMAT, "version": VERSION, "id": "my_mission", "name": "My mission",
            "spacecraft": {"name": "", "lander": {}, "limits": {}, "sources": [], "notes": []},
            "environment": environment_defaults()["moon"], "sensors": {}, "landing": {}, "faults": []}


def from_preset(p: dict) -> dict:
    """The mission for a saved vehicle. A vehicle that isn't a custom mission uses the values it already flies with."""
    if p.get("mission"):
        return copy.deepcopy(p["mission"])
    if p.get("module") != "touchdown":
        raise ValueError("only landers can be used in a custom mission")
    c = TouchdownConfig.from_dict(copy.deepcopy(p["config"]))
    given = p["config"].get("lander") or {}
    L = {k: copy.deepcopy(getattr(c.lander, k)) for k in LANDER}
    if c.planet.rho0 == 0:                       # drag did nothing in the original mission, so a default isn't a real value
        for k in ("drag_cd", "ref_area"):
            if k not in given:
                L.pop(k)
    notes = list(p.get("assumptions") or [])
    if p["config"].get("tuning"):
        notes.append("This vehicle's tuned flight settings weren't copied, because they were only tested with its original mission.")
    doc = blank()
    doc.update(id=f"my_{p['id']}"[:40], name=f"My {p['name']}"[:80])
    doc["spacecraft"] = {"name": p["name"][:80], "lander": L, "limits": {k: getattr(c.limits, k) for k in LIMITS},
                         "sources": list(p.get("sources") or []), "notes": notes}
    mass = (p.get("specs") or {}).get("cad_total_mass_kg")
    if mass is not None:
        doc["spacecraft"]["cad_total_mass_kg"] = mass
    doc["environment"] = {"base": c.environment, **_environment(c)}
    off = set(c.sensors.disabled)
    doc["sensors"] = {"radar": "altimeter" not in off, "laser": c.sensors.laser_altimeter, "trn": "position" not in off,
                      "velocimeter": "velocimeter" not in off, "speed_camera": c.sensors.velocity_camera, "hazard": c.lidar.sensor}
    stages = c.hover_stages or [{"agl": c.hover_agl, "duration": c.hover_s}]
    doc["landing"] = {"start_position": list(c.initial_position), "start_velocity": list(c.initial_velocity),
                      "target": list(c.target), "engine_start_height": c.supervisor.ignition_agl, "seed": c.seed, "controller": "pid",
                      "hovers": [{"height": s["agl"], "seconds": s["duration"]} for s in stages]}
    return doc


def read(raw) -> dict:
    """Returns {"mission", "kind", "unused"}. Missing values stay missing. Values that ASTRA doesn't use are listed."""
    if not isinstance(raw, dict):
        raise ValueError("The file must contain one object: { ... }")
    if raw.get("format") == FORMAT:
        return {"mission": copy.deepcopy(raw), "kind": "mission", "unused": []}
    if "format" in raw:
        raise ValueError(f'This file\'s format isn\'t supported. ASTRA missions use "format": "{FORMAT}".')
    if raw.get("module", "touchdown") != "touchdown":
        raise ValueError("Only landers can be used in a custom mission.")
    doc, unused = blank(), []
    doc["environment"] = {}                       # the file may not say where it lands
    craft = doc["spacecraft"]
    for k in ("id", "name"):
        if raw.get(k) is not None:
            doc[k] = raw[k]
    if isinstance(raw.get("name"), str):
        craft["name"] = raw["name"]
    if raw.get("cad_total_mass_kg") is not None:
        craft["cad_total_mass_kg"] = raw["cad_total_mass_kg"]

    def take(group: dict, names: dict, into: dict, where: str) -> None:
        for k, v in group.items():
            if v is None:                         # an empty value in a template is a missing value
                continue
            if k in names:
                into[names[k]] = copy.deepcopy(v)
            else:
                unused.append(where + k)

    same = lambda names: {k: k for k in names}  # noqa: E731
    nested = isinstance(raw.get("config"), dict)
    src, where = (raw["config"], "config.") if nested else (raw, "")
    for key, names in (("lander", LANDER), ("limits", LIMITS)):
        if isinstance(src.get(key), dict):
            take(src[key], same(names), craft[key], f"{where}{key}.")
        elif src.get(key) is not None:
            unused.append(where + key)
    if nested:
        place = {"initial_position": "start_position", "initial_velocity": "start_velocity", "target": "target"}
        take({k: src[k] for k in place if k in src}, place, doc["landing"], where)
        stages = src.get("hover_stages")
        if isinstance(stages, list) and stages:
            doc["landing"]["hovers"] = [{"height": s.get("agl"), "seconds": s.get("duration")} if isinstance(s, dict) else s for s in stages]
        if isinstance(src.get("sensors"), dict):
            take(src["sensors"], {"laser_altimeter": "laser", "velocity_camera": "speed_camera"}, doc["sensors"], "config.sensors.")
        base = raw.get("body") or src.get("environment")
        if base:
            doc["environment"] = {"base": base}
        used = {"lander", "limits", *place, "hover_stages", "sensors", "environment"}
        unused += [where + k for k, v in src.items() if k not in used and v is not None]
        specs = raw.get("specs")
        if isinstance(specs, dict) and specs.get("cad_total_mass_kg") is not None:
            craft["cad_total_mass_kg"] = specs["cad_total_mass_kg"]
        for old, new in (("sources", "sources"), ("assumptions", "notes")):
            if raw.get(old) is not None:
                craft[new] = copy.deepcopy(raw[old])
        unused += [k for k, v in raw.items() if v is not None and k not in
                   ("id", "name", "module", "body", "config", "sources", "assumptions", "description", "specs", "cad_total_mass_kg")]
    else:
        for k, v in raw.items():
            if v is None or k in ("id", "name", "module", "lander", "limits", "cad_total_mass_kg"):
                continue
            if k in LANDER:
                craft["lander"][k] = copy.deepcopy(v)
            elif k in LIMITS:
                craft["limits"][k] = copy.deepcopy(v)
            else:
                unused.append(k)
        if not craft["lander"] and not craft["limits"]:
            raise ValueError("ASTRA doesn't recognise any values in this file. Download a template to see the names it uses.")
    return {"mission": doc, "kind": "lander" if nested else "values", "unused": sorted(set(unused))}


# ---------------------------------------------------------------------- checks
class _Check:
    def __init__(self):
        self.problems: list[dict] = []
        self.defaults: list[str] = []

    def add(self, path: str, message: str, missing: bool = False) -> None:
        self.problems.append({"path": path, "message": message, "missing": missing})

    def group(self, d: dict, key: str, allowed, where: str = "") -> dict:
        v, path = d.get(key), where + key
        if v is None:
            v = {}
        if not isinstance(v, dict):
            self.add(path, "must be a group of values")
            v = {}
        self.unknown(v, allowed, path + ".")
        return v

    def unknown(self, d: dict, allowed, where: str = "") -> None:
        for k in d:
            if k not in allowed:
                self.add(f"{where}{k}", "ASTRA doesn't use this setting")

    def number(self, v, f: dict, path: str):
        unit = f" {f['unit']}" if f["unit"] not in ("", "0 to 1") else ""
        try:
            ok = not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)
        except OverflowError:                     # a whole number that's too large for a decimal number
            ok = False
        if not ok:
            self.add(path, "must be a number")
        elif f["whole"] and v != int(v):
            self.add(path, "must be a whole number")
        elif f["above"] is not None and v <= f["above"]:
            self.add(path, f"must be more than {f['above']:g}{unit}")
        elif f["min"] is not None and v < f["min"]:
            self.add(path, f"must be at least {f['min']:g}{unit}")
        elif f["max"] is not None and v > f["max"]:
            self.add(path, f"must be at most {f['max']:g}{unit}")
        else:
            return int(v) if f["whole"] else float(v)
        return None

    def values(self, d: dict, fields: dict, where: str, required=()) -> dict:
        """Only the valid values. `required` lists optional values that are needed this time."""
        out = {}
        for k, f in fields.items():
            path, v = f"{where}.{k}", d.get(k)
            if v is None:
                if not f["optional"] or k in required:
                    self.add(path, "missing", True)
            elif f["size"] == 1:
                x = self.number(v, f, path)
                if x is not None:
                    out[k] = x
            elif not isinstance(v, list) or len(v) != f["size"]:
                self.add(path, f"must be {f['size']} numbers")
            else:
                xs = [self.number(x, f, f"{path}[{i}]") for i, x in enumerate(v)]
                if None not in xs:
                    out[k] = xs
        return out


def check(doc) -> dict:
    """Returns problems, defaults, mission, preset and coverage. mission and preset are None if there are problems."""
    chk = _Check()
    if not isinstance(doc, dict):
        chk.add("", "the mission must be an object")
        return {"problems": chk.problems, "defaults": [], "mission": None, "preset": None, "coverage": None}
    chk.unknown(doc, {"format", "version", "id", "name", *SECTIONS})
    if doc.get("format") != FORMAT or isinstance(doc.get("version"), bool) or doc.get("version") != VERSION:
        chk.add("format", f'must be "{FORMAT}", version {VERSION}')
    if not isinstance(doc.get("id"), str) or not re.fullmatch(r"[a-z0-9_\-]{2,40}", doc["id"]):
        chk.add("id", "use 2-40 characters: a-z, 0-9, _ or -")
    if not isinstance(doc.get("name"), str) or not 1 <= len(doc["name"].strip()) <= 80:
        chk.add("name", "enter a name (80 characters or fewer)")

    env = _check_environment(chk, doc)
    craft = _check_spacecraft(chk, doc, env.get("air_density", 0) > 0)
    sensors = _check_sensors(chk, doc)
    landing = _check_landing(chk, doc)
    faults = _check_faults(chk, doc, sensors)
    mission = preset = None
    if not chk.problems:
        mission = {"format": FORMAT, "version": VERSION, "id": doc["id"], "name": doc["name"].strip(), "spacecraft": craft,
                   "environment": env, "sensors": sensors, "landing": landing, "faults": faults}
        try:
            preset = P.validate_preset(compile_preset(mission, chk.defaults))      # the same checks as every other vehicle
        except ValueError as e:
            text = str(e)
            chk.add("faults" if text.startswith("fault_schedule") else
                    "spacecraft.lander.inertia_full" if "inertia_full" in text else "mission", text)
            mission = None
    return {"problems": chk.problems, "defaults": chk.defaults, "mission": mission, "preset": preset,
            "coverage": coverage(sensors, faults) if sensors else None}


def _check_environment(chk: _Check, doc: dict) -> dict:
    e = chk.group(doc, "environment", {"base", *ENVIRONMENT})
    base, worlds = e.get("base"), environment_defaults()
    if not isinstance(base, str) or base not in worlds:
        chk.add("environment.base", "missing" if base is None else 'must be "moon" or "mars"', base is None)
        return {}
    start, full = worlds[base], dict(e)
    density = start["air_density"] if e.get("air_density") is None else e["air_density"]
    airless = not isinstance(density, bool) and density == 0
    for k in ENVIRONMENT:
        if full.get(k) is not None or k not in start or (k == "scale_height" and airless):
            continue
        if airless and k in ("wind", "gusts"):
            full[k] = [0.0, 0.0] if k == "wind" else 0.0
            chk.defaults.append(f"{ENVIRONMENT[k]['label']}: 0 (there's no air)")
        else:
            full[k] = copy.deepcopy(start[k])
            chk.defaults.append(f"{ENVIRONMENT[k]['label']}: {full[k]} {ENVIRONMENT[k]['unit']} (from {WORLDS[base].name})")
    out = chk.values(full, ENVIRONMENT, "environment", () if airless else ("scale_height",))
    if airless:
        out.pop("scale_height", None)
        if any(out.get("wind", [])):
            chk.add("environment.wind", "must be 0, because there's no air")
        if out.get("gusts"):
            chk.add("environment.gusts", "must be 0, because there's no air")
    return {"base": base, **out}


def _check_spacecraft(chk: _Check, doc: dict, air: bool) -> dict:
    s = chk.group(doc, "spacecraft", {"name", "lander", "limits", "cad_total_mass_kg", "sources", "notes"})
    out = {"name": s.get("name") or ""}
    if not isinstance(out["name"], str) or len(out["name"]) > 80:
        chk.add("spacecraft.name", "must be text (80 characters or fewer)")
    for key, fields, need in (("lander", LANDER, ("drag_cd", "ref_area") if air else ()), ("limits", LIMITS, ())):
        g = chk.group(s, key, fields, "spacecraft.")
        out[key] = chk.values(g, fields, f"spacecraft.{key}", need)
        if key == "lander":
            for k in ("throttle_tau", "rcs_tau"):
                if g.get(k) is None:
                    chk.defaults.append(f"{LANDER[k]['label']}: {getattr(TouchdownConfig().lander, k)} s "
                                        "(ASTRA's simulation default, not a measured value)")
    L, mass = out["lander"], s.get("cad_total_mass_kg")
    if mass is not None:
        mass = chk.number(mass, _f("", "kg", above=0), "spacecraft.cad_total_mass_kg")
        if mass is not None:
            out["cad_total_mass_kg"] = mass
            if {"dry_mass", "fuel_mass"} <= set(L) and abs(L["dry_mass"] + L["fuel_mass"] - mass) > 0.01 * mass:
                chk.add("spacecraft.lander.dry_mass", f"the mass without fuel plus the fuel mass is {L['dry_mass'] + L['fuel_mass']:g} kg, but "
                        f"the CAD inertia was worked out for {mass:g} kg. Make them match, or measure the model again")
    for key in ("sources", "notes"):
        v = s.get(key) or []
        if not isinstance(v, list) or len(v) > 50 or not all(isinstance(x, str) and len(x) <= 1000 for x in v):
            chk.add(f"spacecraft.{key}", "must be a list of up to 50 short texts")
            v = []
        out[key] = list(v)
    return out


def _check_sensors(chk: _Check, doc: dict) -> dict | None:
    s, before = chk.group(doc, "sensors", {*SENSORS, "hazard"}), len(chk.problems)
    for k in SENSORS:
        if not isinstance(s.get(k), bool):
            chk.add(f"sensors.{k}", "missing (choose yes or no)" if s.get(k) is None else "must be true or false", s.get(k) is None)
    if s.get("hazard") not in HAZARD:
        chk.add("sensors.hazard", "missing (choose lidar or camera)" if s.get("hazard") is None else 'must be "lidar" or "camera"',
                s.get("hazard") is None)
    if len(chk.problems) > before:
        return None
    if not (s["radar"] or s["laser"]):
        chk.add("sensors.radar", "choose a radar or laser altimeter")
    if not (s["trn"] or s["velocimeter"]):
        chk.add("sensors.trn", "choose TRN or the velocimeter")
    return {k: s[k] for k in (*SENSORS, "hazard")}


def _check_landing(chk: _Check, doc: dict) -> dict:
    full = dict(chk.group(doc, "landing", {*LANDING, "controller", "hovers"}))
    for k, v in LANDING_DEFAULTS.items():
        if full.get(k) is None:
            full[k] = copy.deepcopy(v)
            text = {"hovers": "one, for 4 s at 80 m", "controller": "PID"}.get(k, v)
            chk.defaults.append(f"{LANDING[k]['label'] if k in LANDING else k.capitalize()}: {text} (ASTRA's default)")
    out = chk.values(full, LANDING, "landing")
    if full["controller"] not in ("pid", "mpc"):
        chk.add("landing.controller", 'must be "pid" or "mpc"')
    out["controller"] = full["controller"]
    p = out.get("start_position")
    if p and (max(abs(p[0]), abs(p[1])) > 950 or not 20 <= p[2] <= 10000):
        chk.add("landing.start_position", "must be within 950 m east or north of the map's centre, and 20-10,000 m high")
    hovers = []
    if not isinstance(full["hovers"], list) or not 1 <= len(full["hovers"]) <= 5:
        chk.add("landing.hovers", "must be a list of 1-5 hovers")
        full["hovers"] = []
    for i, h in enumerate(full["hovers"]):
        path = f"landing.hovers[{i}]"
        if not isinstance(h, dict) or set(h) != {"height", "seconds"}:
            chk.add(path, "needs height and seconds")
            continue
        height = chk.number(h["height"], _f("", "m", 20, 3000), path + ".height")
        seconds = chk.number(h["seconds"], _f("", "s", above=0, hi=120), path + ".seconds")
        if height is None or seconds is None:
            continue
        if hovers and height >= hovers[-1]["height"]:
            chk.add(path + ".height", "must be lower than the hover before it")
        if height >= out.get("engine_start_height", math.inf):
            chk.add(path + ".height", "must be below the engine start height")
        hovers.append({"height": height, "seconds": seconds})
    out["hovers"] = hovers
    return out


def _check_faults(chk: _Check, doc: dict, sensors: dict | None) -> list[dict]:
    faults = doc.get("faults")
    if faults is None:
        return []
    if not isinstance(faults, list) or len(faults) > 10:
        chk.add("faults", "must be a list of up to 10 faults")
        return []
    out = []
    for i, f in enumerate(faults):
        path, before = f"faults[{i}]", len(chk.problems)
        if not isinstance(f, dict):
            chk.add(path, "must be a group of values")
            continue
        chk.unknown(f, FAULT_KEYS, path + ".")
        s, kind, trigger = f.get("sensor"), f.get("kind"), f.get("trigger")
        if not isinstance(s, str) or s not in (*SENSORS, *IMU):
            chk.add(path + ".sensor", f"must be one of: {', '.join((*SENSORS, *IMU))}")
            s = None
        elif sensors and not sensors.get(s, True):
            chk.add(path + ".sensor", f"this mission doesn't have this sensor ({SENSORS[s]})")
        if kind not in ("drift", "dropout", "degradation"):
            chk.add(path + ".kind", "must be drift, dropout or degradation")
        if trigger not in ("time", "agl"):
            chk.add(path + ".trigger", "must be time or agl (height above ground)")
        rules = {"at": _f("", "", 0, 10000)}
        if kind == "drift":
            rules.update(value=_f("", "", -100, 100), axis=_f("", "", 0, AXES.get(s, 3) - 1, whole=True, optional=True))
        elif kind == "degradation":
            rules["value"] = _f("", "", 1, 100)
        rules["duration"] = _f("", "s", above=0, hi=3600, optional=True)
        row = {"sensor": s, "kind": kind, "trigger": trigger, **chk.values(f, rules, path)}
        if kind == "drift" and row.get("value") == 0:
            chk.add(path + ".value", "can't be 0")
        if len(chk.problems) == before:
            out.append(row)
    return out


# ---------------------------------------------------------------------- the version ASTRA flies
def compile_preset(m: dict, defaults=()) -> dict:
    """Turn a checked mission into a saved vehicle. It has no fixed planet, tuned settings or test results."""
    craft, env, sen, land = m["spacecraft"], m["environment"], m["sensors"], m["landing"]
    L, lim = craft["lander"], craft["limits"]
    planet = {"gravity": env["gravity"], "rho0": env["air_density"], "wind": [*env["wind"], 0.0], "gust_std": env["gusts"]}
    if "scale_height" in env:
        planet["scale_height"] = env["scale_height"]
    site = {"footprint_radius": L["footprint_radius"], **{k: min(v, lim[k]) for k, v in SITE.items()}}
    start, top = land["engine_start_height"], land["hovers"][0]["height"]
    config = {
        "environment": env["base"], "custom_environment": True, "navigation": "bank", "controller": land["controller"],
        "seed": land["seed"], "enable_diversion": True, "health_aware_guidance": True,
        "planet": planet, "terrain": {v: env[k] for k, v in TERRAIN.items()}, "lander": copy.deepcopy(L), "limits": dict(lim),
        "site": site,
        # the approach must begin above the highest hover, but not before the engine starts
        "supervisor": {"ignition_agl": start, "approach_agl": min(max(700.0, top + 100.0), start)},
        "sensors": {"laser_altimeter": sen["laser"], "velocity_camera": sen["speed_camera"],
                    "disabled": [c for c in OPTIONAL if not sen[SENSOR_OF[c]]]},
        "lidar": {"sensor": sen["hazard"], "camera_evidence": sen["hazard"] == "camera",
                  "sun_elevation_deg": env["sun_elevation_deg"], "sun_azimuth_deg": env["sun_azimuth_deg"]},
        "initial_position": land["start_position"], "initial_velocity": land["start_velocity"], "target": land["target"],
        "hover_stages": [{"agl": h["height"], "duration": h["seconds"]} for h in land["hovers"]],
        "fault_schedule": [{**{k: v for k, v in f.items() if k != "sensor"}, "channel": CHANNEL.get(f["sensor"], f["sensor"])}
                           for f in m["faults"]],
    }
    assumptions = ["UNCHECKED custom mission: ASTRA hasn't compared these values with a real spacecraft or environment. Earlier test "
                   "results don't apply to it.",
                   f"Site checks: slope up to {site['max_slope_deg']:g}° and rocks up to {site['max_rock_height']:g} m (the stricter of "
                   "this spacecraft's limits and ASTRA's).",
                   "It uses ASTRA's standard control settings, which aren't tuned for this mission."]
    if land["controller"] == "mpc":
        assumptions.append("MPC is experimental. PID has been tested more.")
    return {"id": m["id"], "module": "touchdown", "name": m["name"], "config": config,
            "assumptions": [*assumptions, *defaults, *craft["notes"]], "sources": list(craft["sources"]),
            "description": f"Custom mission: {craft['name'] or 'custom spacecraft'}, {env['gravity']:g} m/s² gravity.",
            "mission": copy.deepcopy(m)}


# ---------------------------------------------------------------------- what the sensors can help find
def coverage(sensors: dict, faults=()) -> dict:
    """A rule of thumb, not a guarantee. It counts the sensors that measure each direction."""
    short = {"radar": "radar", "laser": "laser", "trn": "TRN", "velocimeter": "velocimeter", "speed_camera": "speed camera"}
    fitted = {k for k in SENSORS if sensors[k]}

    def rate(names, what: str) -> dict:
        have = [short[n] for n in names if n in fitted]
        level, text = (("good", "ASTRA can usually find one faulty sensor.") if len(have) >= 3 else
                       ("limited", "ASTRA can notice many faults. The IMU may help it find the faulty sensor, but not always.") if len(have) == 2 else
                       ("none", "There's no second sensor to compare with, so ASTRA may miss a fault.") if have else
                       ("none", "No sensor measures this directly."))
        return {"what": what, "sensors": have, "level": level, "text": text}

    velo = "velocimeter" in fitted
    rows = [rate(("radar", "laser", "trn", "velocimeter"), "Height and vertical speed"),
            rate(("trn", "velocimeter", "speed_camera"), "Sideways position and speed"),
            {"what": "IMU", "sensors": ["velocimeter"] if velo else [], "level": "limited" if velo else "none",
             "text": "ASTRA can identify some IMU faults, but only while the velocimeter works." if velo
             else "ASTRA can't identify an IMU fault without a velocimeter."}]
    warnings = []
    if "trn" not in fitted:
        warnings.append("Without TRN, nothing measures sideways position, so expect a less accurate landing.")
    if not velo:
        warnings.append("Without a velocimeter, ASTRA flies as if it has lost its speed sensor for the whole mission.")
    if "speed_camera" in fitted or sensors["hazard"] == "camera":
        warnings.append("Cameras need sunlight. The speed camera's simulation doesn't check the light, but the hazard camera's does.")
    faulty = {f["sensor"] for f in faults}
    if any(f["trigger"] == "time" and f["at"] < 10 for f in faults):
        warnings.append("ASTRA assumes its sensors work for the first 10 s, so it may not find a fault that starts earlier.")
    if faulty and fitted & {"trn", "velocimeter", "speed_camera"} <= faulty:
        warnings.append("The planned faults affect every sideways sensor. ASTRA can't replace that information, so it can crash.")
    if faulty and fitted & {"radar", "laser"} <= faulty:
        warnings.append("The planned faults affect every altimeter. " + (
            "ASTRA must use TRN for height, which is less precise." if "trn" in fitted - faulty
            else "No working sensor measures height, so it can crash."))
    if any(f["kind"] == "dropout" for f in faults):
        warnings.append("A sensor that stops reporting is recorded as missing, but isn't isolated like a drifting sensor.")
    tested = fitted in TESTED
    return {"rows": rows, "warnings": warnings, "tested_set": tested,
            "note": "This is a guide, not a guarantee. " + (
                "ASTRA's fault tests used this set of sensors, but not this mission." if tested
                else "ASTRA's fault tests haven't used this set of sensors.")}
