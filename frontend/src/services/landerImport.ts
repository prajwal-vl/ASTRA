// Names, an empty lander and JSON downloads. The backend checks every file (simulation/custom_mission.py).
type Json = Record<string, any>;

const LANDER_NUMBERS = ["dry_mass", "fuel_mass", "max_thrust", "min_throttle", "isp", "max_lateral_thrust", "rcs_arm",
  "footprint_radius", "leg_height"];
const LANDER_VECTORS = ["max_torque", "inertia_full"];
const AIR = ["drag_cd", "ref_area"];                       // needed only where there is air
const LIMITS = ["max_vertical_speed", "max_horizontal_speed", "max_tilt_deg", "max_slope_deg", "max_rock_height"];
const START = ["initial_position", "initial_velocity"];
/** Names and SI units. */
export const LABELS: Record<string, string> = {
  dry_mass: "Mass without fuel [kg]", fuel_mass: "Fuel mass [kg]", max_thrust: "Maximum engine thrust [N]",
  min_throttle: "Minimum throttle [0 to 1]", isp: "Engine Isp [s]", max_lateral_thrust: "Maximum sideways thrust [N]",
  rcs_arm: "Thruster distance from centre [m]", footprint_radius: "Footprint radius [m]", leg_height: "Centre-of-mass height above feet [m]",
  max_torque: "Maximum torque, x y z [N m]", inertia_full: "Inertia at full mass, x y z [kg m²]", drag_cd: "Drag coefficient",
  ref_area: "Drag reference area [m²]", max_vertical_speed: "Maximum vertical landing speed [m/s]",
  max_horizontal_speed: "Maximum sideways landing speed [m/s]", max_tilt_deg: "Maximum landing tilt [deg]",
  max_slope_deg: "Maximum ground slope [deg]", max_rock_height: "Maximum rock height [m]",
  initial_position: "Start position, east north height [m]", initial_velocity: "Start velocity, east north up [m/s]; use a negative up value when falling",
};
/** Every required setting, left empty. Empty values are reported as missing until they are filled in. */
export function blankLander(): Json {
  const empty = (keys: string[]) => Object.fromEntries(keys.map((k) => [k, null]));
  return { id: "my_lander", name: "My lander", body: "moon", sources: [],
    config: { lander: empty([...LANDER_NUMBERS, ...LANDER_VECTORS, ...AIR]), limits: empty(LIMITS), ...empty(START) } };
}

/** Save a JSON file from the browser. */
export function downloadJson(name: string, data: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
