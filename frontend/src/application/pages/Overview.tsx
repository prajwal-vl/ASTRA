import { Link } from "react-router-dom";
import { ErrorNote, fmt, StatusPill } from "../../components/ui";
import { usePoll } from "../../hooks/useChannel";
import { api } from "../../services/api";

interface Landing {
  run_uid: string; finished_at: string | null; controller: string; environment: string; seed: number | null; outcome: string; success: boolean;
  landing_error_m: number | null; diversions: number | null; mission_time_s: number | null; sensor_faults: string[]; guard: boolean;
}
const SENSOR: Record<string, string> = { altimeter: "radar", altimeter_laser: "laser", position: "TRN", velocimeter: "velocimeter",
  velocity_camera: "speed camera", imu_accel: "IMU", imu_gyro: "gyroscope" };
const CONTROLLER: Record<string, string> = { pid: "PID", mpc: "MPC", ppo: "Neural network" };
const WORLD: Record<string, string> = { moon: "Moon", mars: "Mars" };
const SIMS: [string, string, string, string][] = [
  ["touchdown", "Landing", "Powered descent with sensor faults, hazard checks and custom missions.", "/app/landing"],
  ["moon", "Apollo-style landing", "Lunar Module approach and final descent, with dust from the engine.", "/app/landing?env=moon&type=apollo"],
  ["rover", "Rover", "Driving, sampling and returning to the lander, with obstacles, dust storms and lost contact.", "/app/rover"],
];

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
const faults = (l: Landing) => (l.sensor_faults.length ? l.sensor_faults.map((s) => SENSOR[s] ?? s).join(", ") : "None");
const result = (l: Landing) => (l.success ? "Landed" : l.outcome === "crash" ? "Crashed" : l.outcome.charAt(0).toUpperCase() + l.outcome.slice(1).replace(/_/g, " "));

function LastLanding({ l }: { l: Landing | undefined }) {
  if (!l) return (
    <section className="panel p-6 md:p-7">
      <h2 className="text-[20px] font-semibold">No landings yet</h2>
      <p className="text-ink2 mt-1 max-w-[60ch]">Open the landing simulation, choose a demo and press Start. The result will appear here.</p>
      <Link to="/app/landing" className="btn btn-primary mt-4">Open the landing simulation</Link>
    </section>);
  const facts: [string, string][] = [["Where", WORLD[l.environment] ?? l.environment], ["Controller", CONTROLLER[l.controller] ?? l.controller],
    ["Mission time", `${fmt(l.mission_time_s, 0)} s`], ["Sensor faults found", faults(l)], ["Site changes", `${l.diversions ?? 0}`]];
  return (
    <section className="panel p-6 md:p-7" aria-labelledby="last-landing">
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-6">
        <div>
          <div className="text-[13px] text-muted">Latest landing, {when(l.finished_at)}</div>
          <h2 id="last-landing" className={`text-[clamp(26px,3vw,36px)] font-semibold tracking-[-0.02em] mt-1 ${l.success ? "text-ink" : "text-danger"}`}>
            {l.success ? <>Landed <span className="num">{fmt(l.landing_error_m, 2)}</span> m from the target</> : result(l)}
          </h2>
        </div>
        <Link to="/app/landing" className="btn btn-primary self-start lg:self-auto">Open the landing simulation</Link>
      </div>
      <dl className="grid grid-cols-2 md:grid-cols-5 gap-x-6 gap-y-4 mt-6 pt-5 border-t">
        {facts.map(([k, v]) => <div key={k} className="min-w-0"><dt className="text-[12px] text-muted">{k}</dt><dd className="text-[15px] text-ink mt-0.5 truncate">{v}</dd></div>)}
      </dl>
    </section>
  );
}

export default function Overview() {
  const status = usePoll(() => api.get<any>("/api/platform/status"), 3000);
  const history = usePoll(() => api.get<{ runs: Landing[] }>("/api/touchdown/history?limit=8"), 5000);
  const data = status.data;
  const sess = data?.sessions || {};
  const landings = history.data?.runs ?? [];
  const services: [string, string, boolean][] = [
    ["Simulator", data ? "Running" : "Not reachable", !!data],
    ["Database", data?.database?.connected ? "Connected" : "Not connected", !!data?.database?.connected],
    ["Rover physics", data?.software?.pybullet_api ? "Available" : "Not available", !!data?.software?.pybullet_api],
    ["Neural network", data?.controllers?.touchdown?.ppo ? "Available" : "Not trained", !!data?.controllers?.touchdown?.ppo],
  ];
  const counts: [string, any][] = [["Missions saved", data?.counts?.runs], ["Decisions recorded", data?.counts?.decisions],
    ["Batch experiments", data?.counts?.experiments], ["Training runs", data?.counts?.training_runs]];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="h-display text-[26px]">Overview</h1>
        <p className="text-ink2 mt-1 max-w-[70ch]">Fly landers and rovers, add sensor faults and hazards, and see what ASTRA decided. Everything here is a simulation.</p>
      </div>
      <ErrorNote error={status.error && `ASTRA's simulator isn't reachable (${status.error}). Start ASTRA with Start ASTRA.bat, then refresh this page.`} />
      <LastLanding l={landings[0]} />

      <div className="grid lg:grid-cols-[1.6fr_1fr] gap-6 items-start">
        <section className="panel" aria-labelledby="sims">
          <h2 id="sims" className="text-[15px] font-semibold px-5 pt-4 pb-3">Simulations</h2>
          <ul>{SIMS.map(([id, name, desc, to]) => (
            <li key={id} className="border-t">
              <Link to={to} className="flex items-center gap-4 px-5 py-4 hover:bg-[var(--sage-soft)] transition-colors">
                <div className="min-w-0 flex-1"><div className="text-[14px] font-medium text-ink">{name}</div><div className="text-[13px] text-ink2 mt-0.5">{desc}</div></div>
                <StatusPill status={sess[id]?.status ?? "idle"} />
              </Link>
            </li>))}</ul>
        </section>
        <section className="panel p-5" aria-labelledby="system">
          <h2 id="system" className="text-[15px] font-semibold">System</h2>
          <ul className="mt-3 space-y-2.5 text-[13.5px]">{services.map(([k, v, ok]) => (
            <li key={k} className="flex items-center justify-between gap-3"><span className="text-ink2">{k}</span>
              <span className="flex items-center gap-2 text-ink"><span className="dot" style={{ background: ok ? "var(--success)" : "var(--warning)" }} />{v}</span></li>))}</ul>
          <dl className="grid grid-cols-2 gap-4 mt-5 pt-4 border-t">{counts.map(([k, v]) => (
            <div key={k}><dt className="text-[12px] text-muted">{k}</dt><dd className="num text-[18px] font-medium mt-0.5">{v ?? "—"}</dd></div>))}</dl>
        </section>
      </div>

      <section className="panel" aria-labelledby="recent">
        <div className="flex items-baseline justify-between gap-3 px-5 pt-4 pb-3">
          <h2 id="recent" className="text-[15px] font-semibold">Recent landings</h2>
          <span className="text-[12.5px] text-muted">Includes planned crashes and repeated demos, so don't use this as a success rate.</span>
        </div>
        {landings.length ? <div className="overflow-x-auto"><table className="table nowrap"><thead><tr>
          <th className="!pl-5">Finished</th><th>Where</th><th>Controller</th><th>Result</th><th className="text-right">Distance from target</th><th>Sensor faults found</th><th className="text-right !pr-5">Site changes</th>
        </tr></thead><tbody>{landings.map((l) => (
          <tr key={l.run_uid}><td className="!pl-5">{when(l.finished_at)}</td><td>{WORLD[l.environment] ?? l.environment}</td><td>{CONTROLLER[l.controller] ?? l.controller}</td>
            <td style={{ color: l.success ? "var(--success)" : "var(--danger)" }}>{result(l)}</td>
            <td className="num text-right">{l.landing_error_m == null ? "—" : `${fmt(l.landing_error_m, 2)} m`}</td><td>{faults(l)}</td>
            <td className="num text-right !pr-5">{l.diversions ?? 0}</td></tr>))}</tbody></table></div>
          : <p className="px-5 pb-5 text-[13px] text-ink2">{history.error ? `Saved landings can't be shown: ${history.error}` : "Finished landings will appear here."}</p>}
      </section>
    </div>
  );
}
