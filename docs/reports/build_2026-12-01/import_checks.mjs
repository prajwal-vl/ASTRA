// Tests the real import checks and exports the exact demo settings. Usage: node import_checks.mjs BUNDLE API OUT
import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

globalThis.location = { protocol: "http:", hostname: "127.0.0.1" };
const [bundle, base, out] = process.argv.slice(2);
const { checkLander, blankLander, exampleLander, DEMOS } = await import(pathToFileURL(bundle).href);
const get = async (p) => (await fetch(base + p)).json();
const defaults = (await get("/api/touchdown/config")).full_defaults;
const example = exampleLander(await get("/api/presets/vikram"), defaults);
const copy = (x) => JSON.parse(JSON.stringify(x));
const set = (o, path, v) => { const k = path.split("."); const last = k.pop(); const t = k.reduce((x, y) => x[y], o); if (v === undefined) delete t[last]; else t[last] = v; return o; };
const rejects = (file, text) => { const r = checkLander(file, defaults); assert.equal(r.preset, null, text); assert.ok(r.problems.some((p) => p.includes(text)), `${text}: ${r.problems}`); };
let n = 0;
const test = (f) => { f(); n++; };

const moon = checkLander(example, defaults);
test(() => assert.deepEqual(moon.problems, []));
const marsFile = copy(example);
Object.assign(marsFile, { id: "mars_example", body: "mars" });
Object.assign(marsFile.config.lander, { drag_cd: 1.2, ref_area: 4 });
const mars = checkLander(marsFile, defaults);
test(() => assert.deepEqual(mars.problems, []));
test(() => assert.equal(mars.preset.config.environment, "mars"));

// every required value, missing and wrong
const required = ["id", "name", "body", "config.lander", "config.limits", "config.initial_position", "config.initial_velocity",
  ...["dry_mass", "fuel_mass", "max_thrust", "min_throttle", "isp", "max_lateral_thrust", "rcs_arm", "footprint_radius",
    "leg_height", "max_torque", "inertia_full"].map((k) => `config.lander.${k}`),
  ...["max_vertical_speed", "max_horizontal_speed", "max_tilt_deg", "max_slope_deg", "max_rock_height"].map((k) => `config.limits.${k}`)];
for (const path of required) for (const bad of [undefined, null, "text", true]) {
  if (path === "name" && bad === "text") continue;
  if (path === "id" && bad === "text") continue;
  test(() => rejects(set(copy(example), path, bad), path.startsWith("config.") ? path : `${path}:`));
}
for (const k of ["drag_cd", "ref_area"]) test(() => rejects(set(copy(marsFile), `config.lander.${k}`, undefined), `config.lander.${k}`));
test(() => rejects(set(copy(example), "config.lander.max_torque", [1, 2]), "config.lander.max_torque"));
test(() => rejects(set(copy(example), "config.initial_position", [0, 0, "1500"]), "config.initial_position"));
test(() => rejects(set(copy(example), "id", "Bad Id!"), "id:"));
test(() => rejects(set(copy(example), "body", "venus"), "body:"));
test(() => rejects(set(copy(example), "module", "rover"), "module:"));
test(() => rejects(set(copy(example), "config.environment", "mars"), "config.environment"));
for (const bad of [null, [], "x", 5]) test(() => assert.equal(checkLander(bad).preset, null));

// settings that could turn on failed rules or weaken safety
for (const [path, v] of [["config.health_rules", { robust: true }], ["config.controller", "mpc"], ["config.lidar", { sensor: "camera" }],
  ["config.site", { max_slope_deg: 90 }], ["config.terrain", {}], ["config.fault_schedule", []], ["config.ekf", {}],
  ["config.planet", { gravity: 1 }], ["config.sensor_health", false], ["config.enable_diversion", false], ["config.supervisor", {}],
  ["config.health_aware_guidance", true], ["config.lander.thrust_efficiency", 1.5]]) test(() => rejects(set(copy(example), path, v), path));
test(() => rejects(JSON.parse('{"__proto__":{"a":1},"id":"abc","name":"a","body":"moon","config":{}}'), "__proto__"));
test(() => rejects(set(copy(example), "config.sensors", { laser_altimeter: true, overrides: {} }), "config.sensors"));

// ASTRA chooses these, and a lander can only make the site limits stricter
test(() => assert.deepEqual([moon.preset.config.controller, moon.preset.config.lidar, moon.preset.config.enable_diversion],
  ["pid", { sensor: "lidar" }, true]));
test(() => {
  const loose = copy(example); Object.assign(loose.config.limits, { max_slope_deg: 40, max_rock_height: 3 });
  assert.deepEqual(checkLander(loose).preset.config.site, { footprint_radius: loose.config.lander.footprint_radius, max_slope_deg: 10, max_rock_height: 0.35 });
  const strict = copy(example); Object.assign(strict.config.limits, { max_slope_deg: 4, max_rock_height: 0.1 });
  const s = checkLander(strict).preset.config.site;
  assert.deepEqual([s.max_slope_deg, s.max_rock_height], [4, 0.1]);
});
test(() => assert.ok(moon.preset.assumptions[0].startsWith("Imported and unchecked")));
test(() => { const b = checkLander(blankLander()); assert.equal(b.preset, null); assert.ok(b.problems.length >= 18); });
test(() => assert.deepEqual(DEMOS.map((d) => d.id), ["normal", "radar", "hazard", "impossible"]));

writeFileSync(out, JSON.stringify({ demos: DEMOS, moon: moon.preset, mars: mars.preset }, null, 1));
console.log(`${n} import checks passed`);
