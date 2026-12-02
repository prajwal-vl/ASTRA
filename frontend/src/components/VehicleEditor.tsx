import { useState } from "react";
import { api } from "../services/api";
import { LABELS } from "../services/landerImport";
import type { PresetSummary, VehicleModule } from "../services/presets";
import { ErrorNote, Field } from "./ui";

type Json = Record<string, any>;
/** Only vehicle values can be edited. Safety rules, sensors, navigation and controllers can't. */
const EDITABLE: Record<VehicleModule, [string, RegExp][]> = {
  touchdown: [["Lander", /^lander\./], ["Landing limits", /^limits\./], ["Start", /^initial_(position|velocity)$/], ["Hovers", /^hover_stages\.\d+\.(agl|duration)$/]],
  rover: [["Size", /^vehicle\./], ["Mass and drive", /^(rover_mass|wheel_torque|max_speed|duration)$/], ["Power", /^(battery_capacity_wh|initial_battery|power_source_w|electronics_w)$/]],
};
const NAMES: Record<string, string> = {
  length: "Length [m]", width: "Width [m]", wheel_radius: "Wheel radius [m]", wheel_width: "Wheel width [m]",
  wheel_to_body: "Wheel centre to body centre, height [m]", chassis: "Body length, width, height [m]", climb_height: "Tallest rock it can drive over [m]",
  rover_mass: "Total mass [kg]", wheel_torque: "Torque for each wheel [N m]", max_speed: "Simulated top speed [m/s]", duration: "Time limit for simple drives [s]",
  battery_capacity_wh: "Battery capacity [Wh]", initial_battery: "Starting battery [0 to 1]", power_source_w: "Power source (solar panel or MMRTG) [W]",
  electronics_w: "Power used by electronics [W]", agl: "Hover height [m]", throttle_tau: "Engine delay [s]", rcs_tau: "Thruster delay [s]",
  thrust_efficiency: "Thrust compared with its rating [1 = full]",
};
/** The strictest landing-site limits. An edited lander can make them stricter, but not weaker. */
const SITE = { max_slope_deg: 10, max_rock_height: 0.35 };

/** Every editable number (or list of numbers) in a config, with its path. */
function values(config: Json, module: VehicleModule, prefix = ""): [string, number | number[]][] {
  return Object.entries(config).flatMap(([k, v]): [string, number | number[]][] => {
    const path = prefix + k;
    if (typeof v === "number" || (Array.isArray(v) && v.length > 0 && v.every((x) => typeof x === "number")))
      return EDITABLE[module].some(([, re]) => re.test(path)) ? [[path, v as number | number[]]] : [];
    return v && typeof v === "object" ? values(v, module, `${path}.`) : [];
  });
}
const label = (path: string) => {
  const key = path.split(".").pop()!;
  const stage = path.match(/^hover_stages\.(\d+)/);
  return `${stage ? `Hover ${+stage[1] + 1}: ` : ""}${key === "duration" && stage ? "time [s]" : NAMES[key] ?? LABELS[key] ?? key}`;
};

/** Copies a vehicle, changes its values, then saves the result as a new, unchecked vehicle. The original never changes. */
export default function VehicleEditor({ module, presetId, disabled, onSaved }: {
  module: VehicleModule; presetId: string; disabled: boolean; onSaved: (id: string) => void;
}) {
  const [source, setSource] = useState<Json | null>(null);
  const [text, setText] = useState<Record<string, string>>({});
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async (job: () => Promise<void>) => {
    setWorking(true); setErr(null);
    try { await job(); } catch (e: any) { setErr(e.message); } finally { setWorking(false); }
  };
  const load = () => run(async () => {
    const p = await api.get<Json>(`/api/presets/${presetId}`);
    if (module === "touchdown") {       // show every value the lander uses, including ASTRA's defaults
      const { full_defaults: d } = await api.get<any>("/api/touchdown/config");
      p.config = { initial_position: d.initial_position, initial_velocity: d.initial_velocity, ...p.config,
        lander: { ...d.lander, ...p.config.lander }, limits: { ...d.limits, ...p.config.limits } };
    }
    setSource(p); setSaved(null);
    setText(Object.fromEntries(values(p.config, module).map(([k, v]) => [k, Array.isArray(v) ? v.join(", ") : String(v)])));
    setId(`${p.id.slice(0, 33)}_edited`); setName(`${p.name} (edited)`.slice(0, 80));
  });
  const save = () => run(async () => {
    if (!source) return;
    if (!/^[a-z0-9_-]{2,40}$/.test(id)) throw new Error("Id: use 2-40 characters: a-z, 0-9, _ or -");
    if (!name.trim()) throw new Error("Enter a name.");
    const config = JSON.parse(JSON.stringify(source.config)) as Json;
    const changed: string[] = [];
    for (const [path, old] of values(source.config, module)) {
      const parts = (text[path] ?? "").trim().split(/[\s,]+/).map((x) => (x === "" ? NaN : Number(x)));
      const n = Array.isArray(old) ? old.length : 1;
      if (parts.length !== n || !parts.every(Number.isFinite)) throw new Error(`${label(path)}: enter ${n === 1 ? "a number" : `${n} numbers`}.`);
      if (parts.join() === [old].flat().join()) continue;
      changed.push(label(path));
      const keys = path.split("."), last = keys.pop()!;
      keys.reduce((o, k) => o[k], config)[last] = Array.isArray(old) ? parts : parts[0];
    }
    if (!changed.length) throw new Error("Change at least one value first.");
    if (module === "touchdown") {
      const s = config.site ?? {}, l = config.limits, f = config.lander.footprint_radius;
      config.site = { ...s, footprint_radius: Math.max(f, changed.includes(label("lander.footprint_radius")) ? f : s.footprint_radius ?? f),
        max_slope_deg: Math.min(s.max_slope_deg ?? SITE.max_slope_deg, l.max_slope_deg),
        max_rock_height: Math.min(s.max_rock_height ?? SITE.max_rock_height, l.max_rock_height) };
      delete config.tuning;              // settings tuned for the old values may not suit this lander
    }
    // check just before saving: the backend would replace a custom vehicle with the same id
    if ((await api.get<PresetSummary[]>("/api/presets")).some((p) => p.id === id)) throw new Error(`"${id}" is already used. Choose another id.`);
    const { body, description, specs, sources, real_max_speed } = source;
    await api.post("/api/presets/import", { id, module, name: name.trim(), config, body, description, specs, sources, real_max_speed,
      assumptions: [`Edited copy of ${source.name}, not checked by ASTRA. Changed: ${changed.join("; ")}.`, ...(source.assumptions ?? [])] });
    setSaved(id); setSource(null); onSaved(id);
  });

  const off = disabled || working;
  const fields = source ? values(source.config, module) : [];
  return (
    <details className="rounded-[12px] border px-3 py-2.5 text-[13px] text-ink2">
      <summary className="cursor-pointer font-semibold text-ink">Edit this vehicle (saves a copy)</summary>
      <p className="mt-2">The original vehicle won't change. The copy is marked unchecked, so test it before relying on it. You can't edit safety rules here.</p>
      {!source && <button className="btn btn-sage mt-2" disabled={off} onClick={load}>Load values</button>}
      <ErrorNote error={err} />
      {source && <>
        {EDITABLE[module].map(([title, re]) => {
          const group = fields.filter(([path]) => re.test(path));
          return group.length > 0 && <div key={title} className="mt-3"><b className="text-ink">{title}</b>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 mt-1">{group.map(([path]) => (
              <Field key={path} label={label(path)}><input className="input num" value={text[path] ?? ""} disabled={off}
                onChange={(e) => setText((t) => ({ ...t, [path]: e.target.value }))} /></Field>))}</div></div>;
        })}
        {module === "rover" && !source.config.vehicle && <p className="mt-2 text-warning">This rover has no real size values, so only its mass, drive and power can be changed.</p>}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-3">
          <Field label="New name"><input className="input" maxLength={80} value={name} disabled={off} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="New id"><input className="input num" maxLength={40} value={id} disabled={off} onChange={(e) => setId(e.target.value)} /></Field>
        </div>
        <div className="flex flex-wrap gap-2 mt-2">
          <button className="btn btn-sage" disabled={off} onClick={save}>{working ? "Saving…" : "Save as a new vehicle"}</button>
          <button className="btn btn-ghost" disabled={off} onClick={() => setSource(null)}>Cancel</button></div>
      </>}
      {saved && <p className="mt-2" role="status">Saved as <b>{saved}</b> (unchecked). Choose it from the vehicle list to use it.</p>}
    </details>
  );
}
