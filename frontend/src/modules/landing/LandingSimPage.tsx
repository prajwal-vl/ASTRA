import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import DemoScenarios from "../../components/DemoScenarios";
import MissionBuilder from "../../components/MissionBuilder";
import ReportCard from "../../components/ReportCard";
import TuningCard from "../../components/TuningCard";
import VehicleEditor from "../../components/VehicleEditor";
import { ErrorNote, Field, PageHeader } from "../../components/ui";
import VehiclePresetPicker from "../../components/VehiclePresetPicker";
import WorldCard from "../../components/WorldCard";
import { api } from "../../services/api";
import { DEMO_OVERRIDES, type Demo, type SessionConfig } from "../../services/presets";
import MoonPage from "../moon/MoonPage";
import TouchdownPage from "../touchdown/TouchdownPage";

export type LandingFeatures = { paths: boolean; scan: boolean; obstacles: boolean; labels: boolean; telemetry: boolean; sensors: boolean };
type Env = "mars" | "moon";
type LandingType = "autonomous" | "fixed" | "apollo";

const ENVS: [Env, string][] = [["mars", "Mars · Jezero-like plains"], ["moon", "Moon · cratered mare"]];
const TYPES: { id: LandingType; label: string; envs: Env[]; blurb: string }[] = [
  { id: "autonomous", label: "Autonomous precision landing (scan & re-plan)", envs: ["mars", "moon"],
    blurb: "ASTRA lander: fault-tolerant navigation (PPO keeps its original filter), PID/MPC/PPO guidance, LiDAR or camera scanning of the pad and its surroundings, and autonomous diversion to a safe site when an obstacle is found." },
  { id: "fixed", label: "Fixed-target landing (no diversion · baseline)", envs: ["mars", "moon"],
    blurb: "Same vehicle and sensors, but autonomous diversion is disabled: the lander still scans and reports hazards but always lands on the original pad. Use it to compare against autonomous re-planning." },
  { id: "apollo", label: "Apollo-style LM guidance (P64 / P66)", envs: ["moon"],
    blurb: "Lunar Module with Apollo P64 approach guidance and P66 rate-of-descent mode, landing radar and plume–regolith dust. Separate vehicle and physics; no autonomous hazard re-planning." },
];
const FEATURES: [keyof LandingFeatures, string, string, boolean][] = [
  ["paths", "Landing path guidance", "flown trail, target path, replanned path, forecast, pad beacons", true],
  ["scan", "Hazard scan", "scan footprint, sweep and perceived hazard rocks", false],
  ["obstacles", "Obstacle placement", "spawn at pad or click anywhere on the surface", false],
  ["sensors", "Sensor-health monitor (lying sensor)", "inject a slow drift and watch the evidence build up", false],
  ["labels", "Component labels", "annotate the vehicle's actuators and sensors", true],
  ["telemetry", "Telemetry charts", "truth vs estimate, propulsion and resources", true],
];

export default function LandingSimPage() {
  const [sp, setSp] = useSearchParams();
  const env: Env = sp.get("env") === "moon" ? "moon" : "mars";
  const reqType = (sp.get("type") as LandingType) || (sp.get("env") === "moon" && !sp.get("type") ? "autonomous" : "autonomous");
  const type: LandingType = TYPES.find((t) => t.id === reqType && t.envs.includes(env)) ? reqType : "autonomous";
  const [features, setFeatures] = useState<LandingFeatures>({ paths: true, scan: true, obstacles: true, labels: false, telemetry: true, sensors: true });
  const [open, setOpen] = useState(false);
  const pop = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const h = (e: MouseEvent) => { if (pop.current && !pop.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", h); return () => document.removeEventListener("mousedown", h);
  }, []);
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); n.set(k, v); setSp(n, { replace: true }); };
  // the backend session decides which vehicle and world are shown; the page is set up only after it has been read
  const [session, setSession] = useState<SessionConfig | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const [demo, setDemo] = useState<Demo | null>(null);
  const [vehicles, setVehicles] = useState(0);          // changes when a custom vehicle is saved or deleted
  const [err, setErr] = useState<string | null>(null);
  const preset = session?.preset ?? null;
  const locked = !!preset && type !== "apollo";

  const showSession = (c: SessionConfig) => {
    setSession(c);
    const s = c.resolved ?? c.active;
    if (s) setSp((prev) => {
      const n = new URLSearchParams(prev);
      n.set("env", s.environment === "moon" ? "moon" : "mars");
      n.set("type", s.enable_diversion === false ? "fixed" : "autonomous");
      return n;
    }, { replace: true });
    setRevision((r) => r + 1);
  };
  useEffect(() => {
    let alive = true;
    api.get<SessionConfig>("/api/touchdown/config").then((c) => {
      if (!alive) return;
      const inUse = !!c.preset || c.status === "running" || c.status === "paused";
      if (type !== "apollo" && c.active && (!sp.get("env") || inUse)) showSession(c);   // never replace a mission in use
      else setSession(c);
    }).catch((e) => { if (alive) setErr(e.message); }).finally(() => { if (alive) setReady(true); });
    return () => { alive = false; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const reload = async () => {
    setReady(false);
    try { showSession(await api.get<SessionConfig>("/api/touchdown/config")); }
    catch (e: any) { setErr(e.message); } finally { setReady(true); }
  };
  const chooseVehicle = async (id: string | null) => {
    if (busy || id === preset) return;
    if (!window.confirm(id ? "Use this vehicle? The current mission will be reset." : "Leave this preset and use a custom setup? The current mission will be reset.")) return;
    setBusy(true); setErr(null);
    try {
      if (id) await api.post(`/api/presets/${id}/apply`, { overrides: DEMO_OVERRIDES[id] ?? {} });
      else await api.post("/api/touchdown/config", { environment: env, enable_diversion: type !== "fixed" });
      setDemo(null);
      await reload();
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const loadDemo = async (d: Demo) => {
    if (busy || !ready) return;
    setBusy(true); setErr(null);
    try {
      const now = await api.get<SessionConfig>("/api/touchdown/config");
      if ((now.status === "running" || now.status === "paused")
        && !window.confirm("A mission is running or paused. Replace it with this demo?")) return;
      await api.post(`/api/presets/${d.preset ?? "vikram"}/apply`, { overrides: d.overrides });
      setDemo(d);
      await reload();
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const t = TYPES.find((x) => x.id === type)!;
  const supported = (k: keyof LandingFeatures) => type !== "apollo" || FEATURES.find((f) => f[0] === k)![3];
  const on = FEATURES.filter(([k]) => features[k] && supported(k));
  return (
    <div>
      <PageHeader eyebrow="Choose a demo or vehicle, then press Start. Faults and hazards can be added before or during the landing." title="Landing" />
      {type !== "apollo" && <section className="panel p-5 mb-4" aria-labelledby="demos">
        <h2 id="demos" className="text-[15px] font-semibold">Demos</h2>
        <p className="text-[13px] text-ink2 mt-0.5 mb-3">Each demo sets up a tested mission. Press Start below to fly it. They use Vikram with PID and its own sensors, except AI guard, which uses the Mars lander.</p>
        <DemoScenarios activeId={demo?.id ?? null} busy={busy || !ready} onLoad={loadDemo} />
      </section>}
      <section className="panel p-5 mb-4 grid grid-cols-1 md:grid-cols-3 gap-4 items-end" aria-labelledby="setup">
        <h2 id="setup" className="md:col-span-3 text-[15px] font-semibold -mb-1">Setup</h2>
        <Field label="Type of landing">
          <select className="select" value={type} disabled={locked || busy || !ready} onChange={(e) => {
            const fromApollo = type === "apollo"; set("type", e.target.value);
            if (fromApollo && preset) void reload();        // show the preset that is still loaded
          }}>
            {TYPES.filter((x) => x.envs.includes(env)).map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
          </select>
        </Field>
        <Field label="Environment">
          <select className="select" value={env} disabled={locked || busy || !ready} onChange={(e) => { const n = new URLSearchParams(sp); n.set("env", e.target.value);
            const leavingApollo = e.target.value === "mars" && type === "apollo";
            if (leavingApollo) n.set("type", "autonomous"); setSp(n, { replace: true });
            if (leavingApollo && preset) void reload(); }}>
            {ENVS.map(([id, l]) => <option key={id} value={id}>{l}</option>)}
          </select>
        </Field>
        <div className="relative" ref={pop}>
          <span className="label">Simulation features</span>
          <button className="select text-left w-full truncate" onClick={() => setOpen(!open)}>{on.length ? on.map((f) => f[1]).join(", ") : "None"}</button>
          {open && <div className="absolute z-30 mt-1 w-full min-w-[300px] panel p-2 shadow-lg">
            {FEATURES.map(([k, l, d]) => { const ok = supported(k); return (
              <label key={k} className={`flex gap-2.5 items-start rounded-[6px] px-2.5 py-2 ${ok ? "hover:bg-sage-soft cursor-pointer" : "opacity-45"}`}>
                <input type="checkbox" className="mt-0.5" disabled={!ok} checked={features[k] && ok} onChange={(e) => setFeatures({ ...features, [k]: e.target.checked })} />
                <span><span className="text-[13px] text-ink">{l}</span><span className="block text-[11px] text-muted">{ok ? d : "not available for Apollo-style guidance"}</span></span>
              </label>); })}
          </div>}
        </div>
        <p className="md:col-span-3 text-[13px] text-ink2 -mt-1 max-w-[100ch]">{t.blurb}</p>
        {type !== "apollo" && <div className="md:col-span-3 grid grid-cols-1 md:grid-cols-2 gap-6 items-start pt-4 border-t">
          <VehiclePresetPicker module="touchdown" activeId={preset} resolved={preset ? session?.resolved : null} busy={busy || !ready} onChoose={chooseVehicle} refresh={vehicles} />
          <WorldCard worldId={env} vehicle="lander" gravity={preset ? session?.resolved?.planet?.gravity : undefined}
            rho0={preset ? session?.resolved?.planet?.rho0 : undefined}
            mission={preset && session?.resolved?.custom_environment ? session.resolved : undefined} />
        </div>}
        {locked && <p className="md:col-span-3 text-[12.5px] text-muted">This vehicle sets the planet and landing type. Choose Custom to change them.</p>}
      </section>
      {type !== "apollo" && <section className="panel px-5 pt-4 pb-1 mb-5" aria-labelledby="tools">
        <h2 id="tools" className="text-[15px] font-semibold mb-2">More tools</h2>
        <div className="tool-list">
          <MissionBuilder busy={busy || !ready} refresh={vehicles} onChanged={() => setVehicles((n) => n + 1)} onSetup={chooseVehicle} />
          {preset && <ReportCard key={preset} presetId={preset} />}
          {preset && !session?.resolved?.custom_environment && <VehicleEditor key={`e-${preset}`} module="touchdown" presetId={preset} disabled={busy || !ready} onSaved={() => setVehicles((n) => n + 1)} />}
          {preset && <TuningCard key={`t-${preset}`} presetId={preset} disabled={busy || !ready} onSaved={() => setVehicles((n) => n + 1)} />}
        </div>
      </section>}
      <ErrorNote error={err} />
      {type === "apollo"
        ? <MoonPage features={{ ...features, scan: false, obstacles: false, sensors: false }} />
        : !ready ? <div className="panel p-6 eyebrow">Loading the active mission…</div>
          : <TouchdownPage key={`${env}-${preset ?? "custom"}-${revision}`} env={env} diversion={type === "autonomous"} features={features} presetId={preset}
              demo={demo} onSession={(c) => { setDemo(null); setSession(c); }} />}
    </div>
  );
}
