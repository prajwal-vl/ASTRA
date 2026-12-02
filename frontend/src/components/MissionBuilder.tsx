import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { usePoll } from "../hooks/useChannel";
import { api } from "../services/api";
import { downloadJson } from "../services/landerImport";
import type { PreflightResult, SessionConfig } from "../services/presets";
import { PreflightView } from "./PreflightCard";
import { ErrorNote, Field, fmt } from "./ui";

const CadImport = lazy(() => import("./CadImport"));
const MAX_BYTES = 1_000_000;
type Json = Record<string, any>;

interface FieldInfo { label: string; unit: string; min: number | null; max: number | null; above: number | null; size: number; whole: boolean; optional: boolean }
interface Options {
  environments: Record<string, Json>; sensors: Record<string, string>; hazard_sensors: Record<string, string>; blank: Json;
  landing_defaults: Json; fields: Record<string, Record<string, FieldInfo>>; starts: { id: string; name: string; custom: boolean; mission: boolean }[];
}
interface Problem { path: string; message: string; missing: boolean }
interface Check {
  problems: Problem[]; defaults: string[]; mission: Json | null; ready: boolean; preflight: PreflightResult | null; start_agl_m: number | null;
  coverage: { rows: { what: string; sensors: string[]; level: "good" | "limited" | "none"; text: string }[]; warnings: string[]; note: string } | null;
}

const STEPS = ["Start", "Spacecraft", "Environment", "Sensors and faults", "Landing", "Check and fly"] as const;
/** Which step shows each part of the mission file. */
const stepOf = (path: string) => (path.startsWith("spacecraft") ? 1 : path.startsWith("environment") ? 2 : /^(sensors|faults)/.test(path) ? 3 : path.startsWith("landing") ? 4 : 5);
const LEVEL = { good: ["Good", "var(--success)"], limited: ["Limited", "var(--warning)"], none: ["None", "var(--danger)"] } as const;
const FAULT_SENSORS: Record<string, string> = { imu_accel: "IMU accelerometer", imu_gyro: "IMU gyroscope" };
const AXIS: Record<string, string[]> = { speed_camera: ["East", "North"], trn: ["East", "North", "Up"], velocimeter: ["East", "North", "Up"],
  imu_accel: ["X", "Y", "Z"], imu_gyro: ["X", "Y", "Z"] };

const isGroup = (v: any): v is Json => typeof v === "object" && v !== null && !Array.isArray(v);
const copy = <T,>(v: T): T => JSON.parse(JSON.stringify(v));
const look = (o: any, path: string) => path.split(".").reduce((x, k) => (isGroup(x) ? x[k] : undefined), o);
function put(doc: Json, path: string, value: any): Json {
  const out = copy(doc), keys = path.split("."), last = keys.pop()!;
  let g = out;
  for (const k of keys) { if (!isGroup(g[k])) g[k] = {}; g = g[k]; }
  if (value === undefined) delete g[last]; else g[last] = value;
  return out;
}
/** Text from an input. Text that isn't a number is kept, so the backend can say what's wrong. An empty box is a missing value. */
function parse(text: string, size = 1): any {
  const one = (t: string) => (Number.isFinite(Number(t)) ? Number(t) : t);
  const t = text.trim();
  if (!t) return undefined;
  return size === 1 ? one(t) : t.split(/[\s,]+/).filter(Boolean).map(one);
}
const show = (v: any) => (v == null ? "" : Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : String(v));
const given = (p: Problem[], path: string) => p.filter((x) => x.path === path || x.path.startsWith(`${path}[`));

/** Keeps what the person types (such as "1." or "0.50") until another mission is loaded. */
function ValueInput({ value, size = 1, disabled, placeholder, onChange, label }: {
  value: any; size?: number; disabled?: boolean; placeholder?: string; label?: string; onChange: (v: any) => void;
}) {
  const [text, setText] = useState(show(value));
  const sent = useRef(JSON.stringify(value));
  useEffect(() => {
    const now = JSON.stringify(value);
    if (now !== sent.current) { sent.current = now; setText(show(value)); }
  }, [value]);
  return <input className="input num" inputMode={size === 1 ? "decimal" : "text"} aria-label={label} placeholder={placeholder} disabled={disabled} value={text}
    onChange={(e) => { const v = parse(e.target.value, size); sent.current = JSON.stringify(v); setText(e.target.value); onChange(v); }} />;
}

function Problems({ items }: { items: Problem[] }) {
  return <>{items.map((p) => <span key={p.path + p.message} className={`block text-[11px] mt-0.5 ${p.missing ? "text-warning" : "text-danger"}`}>
    {p.missing ? "Needed" : p.message}</span>)}</>;
}

/** Build, import, check, save and fly a custom mission. The backend does every check and never fills in a required spacecraft value. */
export default function MissionBuilder({ busy, refresh, onChanged, onSetup }: {
  busy: boolean; refresh: number; onChanged: () => void; onSetup: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const options = usePoll(() => (open ? api.get<Options>("/api/missions/options") : Promise.resolve(null)), 0, [open, refresh]);
  const o = options.data;
  const [doc, setDoc] = useState<Json | null>(null);
  const [step, setStep] = useState(0);
  const [check, setCheck] = useState<{ key: string; result: Check } | null>(null);
  const [note, setNote] = useState<string[]>([]);
  const [start, setStart] = useState("");
  const [cad, setCad] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [checkErr, setCheckErr] = useState<string | null>(null);
  const off = busy || working;

  const key = useMemo(() => (doc ? JSON.stringify(doc) : ""), [doc]);
  useEffect(() => {
    let current = true;
    setCheckErr(null);
    if (!key) return;
    const timer = window.setTimeout(() => {
      api.post<Check>("/api/missions/check", { mission: JSON.parse(key) })
        .then((result) => { if (current) setCheck({ key, result }); })
        .catch((e) => { if (current) setCheckErr(e.message); });
    }, 500);
    return () => { current = false; window.clearTimeout(timer); };
  }, [key, refresh]);
  const result = check?.result ?? null;
  const fresh = !!result && check!.key === key && !checkErr;       // false while newer values are being checked
  const problems = result?.problems ?? [];

  const run = async (job: () => Promise<void>) => {
    setWorking(true); setErr(null);
    try { await job(); } catch (e: any) { setErr(e.message); } finally { setWorking(false); }
  };
  const set = (path: string, value: any) => { setSaved(null); setDoc((d) => (d ? put(d, path, value) : d)); };
  const load = (mission: Json, notes: string[], next = 1) => {
    const m = copy(mission), used = new Set((o?.starts ?? []).map((s) => s.id));
    if (typeof m.id === "string" && used.has(m.id)) {          // a saved mission is never replaced
      const old = m.id;
      for (let i = 2; used.has(m.id); i++) m.id = `${old.slice(0, 36)}_${i}`;
      notes = [...notes, `"${old}" is already saved, so this copy's id is "${m.id}".`];
    }
    setCheck(null); setSaved(null); setNote(notes); setCad(false); setDoc(m); setStep(next);
  };
  const readIn = async (raw: unknown, what: string) => {
    const r = await api.post<{ mission: Json; kind: string; unused: string[] }>("/api/missions/read", { mission: raw });
    load(r.mission, [r.kind === "mission" ? `Opened ${what}.` : `Opened ${what}. It's a lander file, so add any values marked "Needed". They're never guessed.`,
      ...(r.unused.length ? [`Not used by ASTRA: ${r.unused.join(", ")}.`] : [])]);
  };
  const openFile = (f: File | undefined) => f && run(async () => {
    if (f.size > MAX_BYTES) throw new Error("This file is too large. The limit is 1 MB.");
    let raw: unknown;
    try { raw = JSON.parse(await f.text()); } catch { throw new Error("This file isn't valid JSON."); }
    await readIn(raw, f.name);
  });
  const startFrom = (id: string) => run(async () => load(await api.get<Json>(`/api/missions/from/${id}`),
    ["This is a copy, so the original won't change. Its earlier test results don't apply to your version."], 2));
  const environmentFrom = (id: string) => run(async () => {
    if (!o) return;
    set("environment", copy(o.environments[id] ?? (await api.get<Json>(`/api/missions/from/${id}`)).environment));
  });
  const save = (fly: boolean) => run(async () => {
    if (!result?.ready || !fresh) return;
    if (result.preflight?.verdict === "impossible"
      && !window.confirm(`${result.preflight.landing_envelope.reasons.join(" ")}\n\nSave it anyway as a crash demonstration?`)) return;
    const r = await api.post<{ id: string }>("/api/missions", { mission: JSON.parse(key) });
    setSaved(r.id); onChanged();
    if (fly) onSetup(r.id);
  });
  const remove = (id: string, name: string) => run(async () => {
    const c = await api.get<SessionConfig>("/api/touchdown/config");
    if (c.preset === id) throw new Error("This vehicle is loaded. Choose another one before deleting it.");
    if (!window.confirm(`Delete "${name}"? This can't be undone.`)) return;
    await api.del(`/api/presets/${id}`);
    if (saved === id) setSaved(null);
    onChanged();
  });

  const group = (where: string) => o && doc && (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 mt-2">{Object.entries(o.fields[where]).map(([k, f]) => {
      const path = `${where}.${k}`;
      const lo = f.above ?? f.min, range = lo != null && f.max != null ? `${lo} to ${f.max}` : f.above != null ? `more than ${f.above}` : "";
      const base = where === "environment" ? o.environments[look(doc, "environment.base")] : undefined;
      const noAir = base && Number(look(doc, "environment.air_density") ?? base.air_density) === 0;
      const fallback = where === "landing" && o.landing_defaults[k] !== undefined ? `${show(o.landing_defaults[k])} (default)`
        : base?.[k] !== undefined && !(noAir && ["wind", "gusts", "scale_height"].includes(k)) ? `${show(base[k])} (from ${base.base === "moon" ? "Moon" : "Mars"})` : "";
      const airOnly = ["drag_cd", "ref_area", "scale_height"].includes(k);
      return <div key={path}><Field label={`${f.label}${f.unit ? ` [${f.unit}]` : ""}${airOnly ? " (only with air)" : f.optional && !fallback ? " (optional)" : ""}`}>
        <ValueInput value={look(doc, path)} size={f.size} disabled={off} placeholder={fallback || (f.size > 1 ? `${f.size} numbers${range ? `, ${range}` : ""}` : range)}
          onChange={(v) => set(path, v)} /></Field><Problems items={given(problems, path)} /></div>;
    })}</div>);
  const hovers: any[] = Array.isArray(look(doc, "landing.hovers")) ? look(doc, "landing.hovers") : o?.landing_defaults.hovers ?? [];
  const faults: any[] = doc && Array.isArray(doc.faults) ? doc.faults : [];
  const setItem = (path: string, list: any[], i: number, patch: Json) => set(path, list.map((x, j) => {
    if (j !== i) return x;
    const y = { ...(isGroup(x) ? x : {}), ...patch };
    Object.keys(y).forEach((k) => { if (y[k] === undefined) delete y[k]; });
    return y;
  }));
  const drop = (path: string, list: any[], i: number) => set(path, list.filter((_, j) => j !== i));
  const fitted = o && doc ? Object.keys(o.sensors).filter((k) => look(doc, `sensors.${k}`) === true) : [];
  const canFault = [...fitted, ...Object.keys(FAULT_SENSORS)];
  const sensorName = (k: string) => o?.sensors[k] ?? FAULT_SENSORS[k] ?? k;
  const unknown = problems.filter((p) => p.message === "ASTRA doesn't use this setting" && !p.path.includes("["));
  const mine = (o?.starts ?? []).filter((s) => s.custom);

  return (
    <details className="rounded-[12px] border px-3 py-2.5 text-[13px] text-ink2" onToggle={(e) => { if (e.target === e.currentTarget) setOpen(e.currentTarget.open); }}>
      <summary className="cursor-pointer font-semibold text-ink">Customize mission (spacecraft, environment, sensors, faults and landing)</summary>
      <ErrorNote error={err || options.error} />
      {open && !o && !options.error && <p className="mt-2 text-muted">Loading…</p>}
      {o && <>
        <div className="flex flex-wrap gap-1.5 mt-3">{STEPS.map((name, i) => {
          const n = doc && i ? problems.filter((p) => stepOf(p.path) === i).length : 0;
          return <button key={name} className={`btn !py-1 ${step === i ? "btn-sage" : "btn-ghost"}`} aria-current={step === i ? "step" : undefined}
            disabled={i > 0 && !doc} onClick={() => setStep(i)}>{i + 1}. {name}{n ? ` (${n} to fix)` : ""}</button>;
        })}</div>
        {step > 0 && note.length > 0 && <ul className="mt-2 text-ink2">{note.map((x) => <li key={x}>{x}</li>)}</ul>}
        {checkErr && <div className="mt-2"><ErrorNote error={`The check didn't work: ${checkErr}`} /></div>}

        {step === 0 && <div className="mt-3">
          <p>Choose one way to start. Use SI units. ASTRA never guesses required spacecraft values.{doc ? " Starting again replaces the mission you're editing." : ""}</p>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-3">
            <div><Field label="Copy a spacecraft or saved mission"><select className="select" value={start} disabled={off} onChange={(e) => setStart(e.target.value)}>
              <option value="">Choose…</option>{o.starts.map((s) => <option key={s.id} value={s.id}>{s.name}{s.mission ? " (saved mission)" : s.custom ? " (yours)" : ""}</option>)}</select></Field>
              <button className="btn btn-sage mt-2" disabled={off || !start} onClick={() => startFrom(start)}>Copy and edit</button></div>
            <label className="block"><span className="label">Open JSON (a mission, lander or converter file)</span>
              <input className="input" type="file" accept=".json,application/json" disabled={off}
                onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; void openFile(f); }} /></label>
          </div>
          <div className="flex flex-wrap gap-2 mt-3">
            <button className="btn btn-ghost" disabled={off} onClick={() => load(o.blank, ["Every spacecraft value is empty. The environment starts with ASTRA's Moon values."])}>Start with a blank form</button>
            <button className="btn btn-ghost" disabled={off} onClick={() => setCad(!cad)} aria-expanded={cad}>Start from a CAD file</button>
            <button className="btn btn-ghost" disabled={off} onClick={() => run(async () =>
              downloadJson("astra_example_mission.json", await api.get(`/api/missions/from/vikram`)))}>Download an example mission</button>
          </div>
          {cad && <Suspense fallback={<p className="mt-2 text-muted">Loading…</p>}><CadImport disabled={off}
            onUse={(lander, name) => run(() => readIn(lander, name))} /></Suspense>}
          {mine.length > 0 && <div className="mt-4"><b>Saved missions and vehicles</b>{mine.map((s) => <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 mt-1">
            <span>{s.name} <span className="text-muted">({s.id}, unchecked)</span></span>
            <span className="flex gap-2">{s.mission && <button className="btn btn-ghost !py-1" disabled={off} onClick={() => run(async () =>
              downloadJson(`${s.id}.json`, await api.get(`/api/missions/from/${s.id}`)))}>Download JSON</button>}
              <button className="btn btn-ghost !py-1" disabled={off} onClick={() => remove(s.id, s.name)}>Delete</button></span></div>)}</div>}
        </div>}

        {doc && step === 1 && <div className="mt-3">
          <p>Use measured or published values. Separate lists of numbers with spaces or commas.{look(doc, "spacecraft.cad_total_mass_kg") != null
            && <> The CAD inertia is for <b>{show(look(doc, "spacecraft.cad_total_mass_kg"))} kg</b> in total, so the two masses must add up to that (within 1%).</>}</p>
          {group("spacecraft.lander")}
          <h4 className="font-semibold text-ink mt-4">Landing limits</h4>{group("spacecraft.limits")}
        </div>}

        {doc && step === 2 && <div className="mt-3">
          <Field label="Use the environment from"><select className="select" value="" disabled={off} onChange={(e) => e.target.value && void environmentFrom(e.target.value)}>
            <option value="">Choose to replace every value below…</option><option value="moon">Moon</option><option value="mars">Mars</option>
            {o.starts.filter((s) => s.mission).map((s) => <option key={s.id} value={s.id}>{s.name} (saved mission)</option>)}</select></Field>
          <div className="mt-3"><Field label="Surface look in 3D (empty values also come from this planet)"><select className="select" value={show(look(doc, "environment.base"))} disabled={off}
            onChange={(e) => set("environment.base", e.target.value || undefined)}>
            <option value="">Choose…</option><option value="moon">Moon</option><option value="mars">Mars</option></select></Field><Problems items={given(problems, "environment.base")} /></div>
          {group("environment")}
          <p className="mt-2 text-muted">Without air, wind and gusts must be 0. With air, the spacecraft needs its drag values. Extreme ground may have no safe place to land.</p>
        </div>}

        {doc && step === 3 && <div className="mt-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">{Object.entries(o.sensors).map(([k, name]) => { const v = look(doc, `sensors.${k}`); return (
            <div key={k}><Field label={name}><select className="select" value={v === true ? "yes" : v === false ? "no" : ""} disabled={off}
              onChange={(e) => set(`sensors.${k}`, e.target.value ? e.target.value === "yes" : undefined)}>
              <option value="">Choose…</option><option value="yes">Yes</option><option value="no">No</option></select></Field><Problems items={given(problems, `sensors.${k}`)} /></div>); })}
            <div><Field label="Hazard sensor"><select className="select" value={show(look(doc, "sensors.hazard"))} disabled={off}
              onChange={(e) => set("sensors.hazard", e.target.value || undefined)}>
              <option value="">Choose…</option>{Object.entries(o.hazard_sensors).map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select></Field>
              <Problems items={given(problems, "sensors.hazard")} /></div>
          </div>
          <p className="mt-2 text-muted">Every lander also has an IMU, star tracker and fuel gauge.</p>
          {result?.coverage && <div className="mt-3 rounded-[12px] border px-3 py-2.5" role="status"><b className="text-ink">Which faults can ASTRA find?</b>
            <ul className="mt-1 space-y-1">{result.coverage.rows.map((r) => <li key={r.what}><b style={{ color: LEVEL[r.level][1] }}>{LEVEL[r.level][0]}</b> · <b>{r.what}</b>
              {r.sensors.length ? ` (${r.sensors.join(", ")})` : ""}: {r.text}</li>)}</ul>
            {result.coverage.warnings.map((w) => <p key={w} className="text-warning mt-1">{w}</p>)}
            <p className="text-muted mt-1">{result.coverage.note}</p></div>}

          <h4 className="font-semibold text-ink mt-4">Faults in this mission</h4>
          <Problems items={problems.filter((p) => p.path === "faults")} />
          {!faults.length && <p className="mt-1">None. You can add one below. Landing software isn't told about it.</p>}
          {faults.map((f, i) => <div key={i} className="rounded-[12px] border px-3 py-2.5 mt-2">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
              <Field label="Sensor"><select className="select" value={show(f?.sensor)} disabled={off} onChange={(e) => setItem("faults", faults, i, { sensor: e.target.value, axis: undefined })}>
                {!canFault.includes(f?.sensor) && <option value={show(f?.sensor)}>{sensorName(show(f?.sensor))} (not available)</option>}
                {canFault.map((k) => <option key={k} value={k}>{sensorName(k)}</option>)}</select></Field>
              <Field label="Fault"><select className="select" value={show(f?.kind)} disabled={off} onChange={(e) => setItem("faults", faults, i, { kind: e.target.value, axis: undefined,
                value: e.target.value === "drift" ? 0.5 : e.target.value === "degradation" ? 3 : undefined })}>
                <option value="drift">Slow drift</option><option value="degradation">More noise</option><option value="dropout">No readings</option></select></Field>
              {f?.kind !== "dropout" && <Field label={f?.kind === "drift" ? "Drift (units per second)" : "Noise multiplier"}>
                <ValueInput value={f?.value} disabled={off} onChange={(value) => setItem("faults", faults, i, { value })} /></Field>}
              {f?.kind === "drift" && AXIS[f?.sensor] && <Field label="Direction"><select className="select" value={show(f.axis)} disabled={off}
                onChange={(e) => setItem("faults", faults, i, { axis: e.target.value === "" ? undefined : Number(e.target.value) })}>
                <option value="">Default ({AXIS[f.sensor].length === 3 ? AXIS[f.sensor][2] : AXIS[f.sensor][0]})</option>{AXIS[f.sensor].map((a, n) => <option key={a} value={n}>{a}</option>)}</select></Field>}
              <Field label="Start by"><select className="select" value={show(f?.trigger)} disabled={off} onChange={(e) => setItem("faults", faults, i, { trigger: e.target.value })}>
                <option value="time">Time</option><option value="agl">Height above ground</option></select></Field>
              <Field label={f?.trigger === "agl" ? "Start height [m]" : "Start time [s]"}><ValueInput value={f?.at} disabled={off} onChange={(at) => setItem("faults", faults, i, { at })} /></Field>
              <Field label="Length [s], blank = stays on"><ValueInput value={f?.duration} disabled={off} onChange={(duration) => setItem("faults", faults, i, { duration })} /></Field>
              <button className="btn btn-ghost self-end" disabled={off} onClick={() => drop("faults", faults, i)}>Remove fault</button>
            </div>
            {problems.filter((p) => p.path.startsWith(`faults[${i}]`)).map((p) => <p key={p.path + p.message} className="text-danger mt-1">{p.path.split(".")[1] ?? "fault"}: {p.message}</p>)}
          </div>)}
          <button className="btn btn-ghost mt-2" disabled={off || !fitted.length || faults.length >= 10}
            onClick={() => set("faults", [...faults, { sensor: fitted[0], kind: "drift", trigger: "time", at: 20, value: 0.5 }])}>+ Add a fault</button>
        </div>}

        {doc && step === 4 && <div className="mt-3">
          {group("landing")}
          <div className="mt-3"><Field label="Controller"><select className="select" value={show(look(doc, "landing.controller")) || "pid"} disabled={off}
            onChange={(e) => set("landing.controller", e.target.value)}><option value="pid">PID (recommended)</option><option value="mpc">MPC (experimental)</option></select></Field>
            <Problems items={given(problems, "landing.controller")} /></div>
          <h4 className="font-semibold text-ink mt-4">Hovers, highest first</h4>
          <p>The lander stops at each height. It looks for hazards from hovers at or below 450 m.</p>
          <Problems items={problems.filter((p) => p.path === "landing.hovers")} />
          {hovers.map((h, i) => <div key={i} className="grid grid-cols-1 sm:grid-cols-3 gap-2 mt-2 items-end">
            <Field label="Height [m]"><ValueInput value={h?.height} disabled={off} onChange={(height) => setItem("landing.hovers", hovers, i, { height })} /></Field>
            <Field label="Time [s]"><ValueInput value={h?.seconds} disabled={off} onChange={(seconds) => setItem("landing.hovers", hovers, i, { seconds })} /></Field>
            <button className="btn btn-ghost" disabled={off || hovers.length < 2} onClick={() => drop("landing.hovers", hovers, i)}>Remove hover</button>
            <div className="sm:col-span-3">{problems.filter((p) => p.path.startsWith(`landing.hovers[${i}]`)).map((p) => <p key={p.path + p.message} className="text-danger">{p.message}</p>)}</div>
          </div>)}
          <button className="btn btn-ghost mt-2" disabled={off || hovers.length >= 5} onClick={() => set("landing.hovers", [...hovers, {}])}>+ Add a lower hover</button>
        </div>}

        {doc && step === 5 && <div className="mt-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {[["name", "Mission name"], ["id", "Mission id (a-z, 0-9, _ or -)"], ["spacecraft.name", "Spacecraft name"]].map(([path, label]) => <div key={path}>
              <Field label={label}><input className="input" maxLength={path === "id" ? 40 : 80} disabled={off} value={show(look(doc, path))} onChange={(e) => set(path, e.target.value)} /></Field>
              <Problems items={given(problems, path)} /></div>)}
          </div>
          {!fresh && !checkErr && <p className="mt-3 text-muted" role="status">Checking…</p>}
          {fresh && problems.length > 0 && <div className="mt-3" role="status"><div className="font-semibold text-danger">{problems.length} thing{problems.length === 1 ? "" : "s"} to fix</div>
            <ul className="list-disc pl-4 mt-1 space-y-0.5">{problems.map((p) => <li key={p.path + p.message}>
              {stepOf(p.path) !== 5 ? <button className="underline" onClick={() => setStep(stepOf(p.path))}>{p.path}</button> : <b>{p.path}</b>}: {p.message}</li>)}</ul>
            {unknown.length > 0 && <button className="btn btn-ghost mt-2" disabled={off} onClick={() => { setSaved(null); setDoc((d) => (d ? unknown.reduce((x, p) => put(x, p.path, undefined), d) : d)); }}>
              Remove the settings ASTRA doesn't use</button>}</div>}
          {fresh && result?.preflight && <PreflightView result={result.preflight} />}
          {fresh && result?.ready && <>
            <div className="font-semibold text-warning mt-3">Unchecked mission. ASTRA hasn't compared these values with a real spacecraft or place, and can't promise a safe landing.</div>
            {result.start_agl_m != null && <p className="mt-1">With this seed, it starts {fmt(result.start_agl_m, 0)} m above the ground.</p>}
            {result.defaults.length > 0 && <details className="mt-2"><summary className="cursor-pointer">Values ASTRA filled in ({result.defaults.length})</summary>
              <ul className="list-disc pl-4 mt-1">{result.defaults.map((x) => <li key={x}>{x}</li>)}</ul></details>}
          </>}
          <div className="flex flex-wrap items-center gap-2 mt-3">
            <button className="btn btn-sage" disabled={off || !fresh || !result?.ready} onClick={() => save(true)}>Save and set up this mission</button>
            <button className="btn btn-ghost" disabled={off || !fresh || !result?.ready} onClick={() => save(false)}>Save only</button>
            <button className="btn btn-ghost" disabled={off} onClick={() => downloadJson(`${show(doc.id) || "mission"}.json`, fresh && result?.mission ? result.mission : doc)}>
              Download JSON{fresh && result?.mission ? "" : " (not finished)"}</button>
          </div>
          {saved && <p className="mt-2" role="status">Saved as <b>{saved}</b> (unchecked). It's in the vehicle list. <button className="underline" disabled={off} onClick={() => onSetup(saved)}>Set it up</button></p>}
        </div>}
        {doc && step > 0 && step < 5 && <button className="btn btn-sage mt-4" onClick={() => setStep(step + 1)}>Next: {STEPS[step + 1]}</button>}
      </>}
    </details>
  );
}
